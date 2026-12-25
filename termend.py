"""termend — 사람이 터미널에서 연 Claude 세션을 화면에서 끄는 길(이슈 #20729).

터미널에서 연 세션은 보통 끄지 않는다(이슈 #20544) — 사람이 그 앞에 앉아 있을 수 있어서다. 막이는 `dispatch._stop_now`·`sessionctl.kill`·
`forcerelay` 에 그대로 있고, 이 모듈은 그 막이를 풀지 않는다. 사람이 확인 글을 읽고 누른 `POST /sessions/stop`
(`console.handle_sessions_stop`) 하나만 `end` 를 부른다(그물 `tests/test_termend.py`). 배치·정리·인계·다른 세션이 부르게 하지 마라.

`claude stop` 은 이런 세션에 듣지 않아(rc 1 「No session matching」) 프로세스에 SIGTERM 을 보낸다. 2.1.358 에서 잰 것:

- 쉬는 중, 일하는 중(명령이 도는 중), 고르는 창이 떠 있는 중 모두 1초 안에 끝난다. 돌던 명령도 함께 끝나고 셸은 남는다.
- Ctrl+Z 로 멈춰 둔 것은 SIGTERM 과 SIGCONT 를 받아도 터미널을 만지다 다시 멈춘다. 그때만 SIGKILL 이다 — 터미널은 멈출 때 이미 셸에
  돌려준 뒤라 어질러지지 않는다. 도는 프로세스에는 SIGKILL 을 보내지 않는다. 터미널이 깨진 채 남는다."""
import datetime as dt
import os
import select
import signal
import sys

import sessguard
import transcript

WAIT_S = 10                 # SIGTERM 뒤 끝나기를 기다리는 초
HALTED_S = 1.5              # 신호를 보낸 뒤 멈춰(Ctrl+Z) 있는지 보기까지의 초
FRESH_MIN = 10              # 이 안에 움직였으면 「방금까지 쓰던 세션」이다
WHO, WHO_EMPTY = "터미널에서 연 세션", "터미널에서 연 빈 세션"
GONE = "이미 끝난 세션이다"
MOVED = "그새 세션이 움직였다. 목록을 새로 열어 지금 상태를 보고 정한다"
NOT_HERE = "다른 PC 의 터미널에서 연 세션은 그 PC 에서 끈다"
NOT_YOU = "터미널에서 연 세션은 사람이 관제소 화면에서만 끈다"
UNSEEN = "터미널에서 연 세션이다. 목록을 새로 열어 확인 글을 보고 끈다"


def facts(reg, talked, wrote=None):
    """등록부 행 → 화면과 확인 글의 재료. `talked` 는 나눈 대화가 있나, `wrote` 는 기록 파일의 수정 시각(epoch 초, 없으면 None)이다. 쉬는 세션은
    그 상태가 된 때가 마지막 움직임이고, 일하는 세션은 기록에 쓴 때가 더 늦으면 그때다.
    `state` 는 `rest`(쉰다 — 빈 세션에 창이 떠 있는 것도) · `wait`(그 터미널의 답을 기다린다) · `busy` · ``(모른다)다."""
    st = reg.get("status") or ""
    asks = talked or transcript.perm_wait(st, reg.get("waiting_for") or "")
    state = {"idle": "rest", "waiting": "wait" if asks else "rest", "busy": "busy", "shell": "busy"}.get(st, "")
    moved = (reg.get("status_at") or 0) / 1000
    if state != "rest":
        moved = max(moved, wrote or 0)
    return {"state": state, "talked": bool(talked), "start": reg.get("proc_start") or "", "at": int(reg.get("status_at") or 0),
            "opened": _iso(reg.get("started_at")), "moved": _iso(moved * 1000), "cwd": reg.get("cwd") or "",
            "name": reg.get("name") or (reg.get("sid") or "")[:8]}


def _iso(ms):
    return dt.datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%dT%H:%M:%S") if ms else ""


def _mins(iso, now):
    return max(0, int((now - dt.datetime.fromisoformat(iso)).total_seconds() // 60)) if iso else None


def _span(m):
    """분 → 「12분째」·「3시간째」·「하루째」·「이틀째」·「5일째」."""
    if m < 60:
        return f"{m}분째"
    if m < 1440:
        return f"{m // 60}시간째"
    d = m // 1440
    return {1: "하루째", 2: "이틀째"}.get(d, f"{d}일째")


def who(f):
    return WHO if f["talked"] else WHO_EMPTY


def rest_text(f, now):
    """쉬는 세션의 목록 한 줄 — 「터미널에서 연 빈 세션 · 이틀째 쉼」."""
    m = _mins(f["moved"], now)
    return who(f) + ("" if m is None else " · 방금까지 씀" if m < 1 else f" · {_span(m)} 쉼")


def _when(iso, now):
    d, m = dt.datetime.fromisoformat(iso), _mins(iso, now)
    ago = "방금" if m < 1 else f"{m}분 전" if m < 60 else f"{m // 60}시간 전" if m < 1440 else f"{m // 1440}일 전"
    return f"{d.month}월 {d.day}일 {d:%H:%M} ({ago})"


def ask(f, now):
    """끄기 전에 묻는 글. 일하는 중이거나 방금까지 쓰던 세션이면 그 말이 먼저다."""
    m = _mins(f["moved"], now)
    if f["state"] == "busy":
        head = "지금 일하는 중이다. 끄면 하던 일이 여기서 멈춘다."
    elif f["state"] == "wait":
        head = "그 터미널에서 답을 기다리는 중이다. 끄면 하던 일이 여기서 멈춘다."
    elif f["state"] != "rest" or m is None:
        head = "일하는 중인지 확인하지 못했다. 일하는 중이면 하던 일이 멈춘다."
    elif m < FRESH_MIN:
        head = "방금까지 쓰던 세션이다. 그 터미널 앞에 사람이 있을 수 있다."
    else:
        head = f"{_span(m)} 쉬고 있다."
    home = os.path.expanduser("~")
    cwd = f["cwd"]
    cwd = "~" + cwd[len(home):] if cwd == home or cwd.startswith(home + "/") else cwd
    rows = [("연 때", _when(f["opened"], now) if f["opened"] else "모른다"),
            ("마지막 움직임", _when(f["moved"], now) if f["moved"] else "모른다"),
            ("폴더", cwd or "모른다"),
            ("나눈 대화", "있다. 기록은 남는다" if f["talked"] else "없다")]
    return "\n".join([head, "", f"터미널에서 연 세션 「{f['name']}」", *(f"{k}: {v}" for k, v in rows), "",
                      "Claude 만 끝나고 그 터미널의 셸은 남는다. 끌까?"])


def find(bg, start=""):
    """이 PC 의 등록부에 지금 산, 터미널에서 연 세션 행. `start`(프로세스 시작 시각)를 주면 그 프로세스의 것만이다 — 같은 대화를 두
    터미널에서 열면 번호가 같은 행이 둘이다. 등록부를 못 읽으면 `RegistryError`."""
    return next((r for r in sessguard._claude_rows()
                 if bg in (r["bg"], r["sid"][:8]) and sessguard.in_terminal(r) and start in ("", r["proc_start"])), None)


def _halted(pid):
    """Ctrl+Z 로 멈춰 있나 — `/proc/<pid>/stat` 의 상태 칸이 `T` 다."""
    try:
        with open(f"/proc/{int(pid)}/stat", "rb") as f:
            st = f.read()
        return st[st.rindex(b")") + 2:st.rindex(b")") + 3] == b"T"
    except (OSError, ValueError):
        return False


def _exited(fd, sec):
    return bool(select.select([fd], [], [], sec)[0])


def end(bg, sid, start):
    """터미널에서 연 세션 하나를 끈다 → (끝났나, 까닭). 화면에서 확인한 사람의 요청에만 부른다.

    pid 는 다시 쓰인다. pidfd 를 먼저 잡고, 잡은 뒤에 등록부의 세션 번호와 시작 시각이 화면에서 본 것과 같은지 다시 읽어 그 pidfd 로 보낸다 —
    읽고 보내는 사이에 프로세스가 바뀌어도 신호가 남에게 가지 않는다."""
    row = find(bg, start) if start else None
    if row is None:
        return False, GONE
    pid = row["pid"]
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return True, ""
    except OSError as e:
        return False, f"프로세스를 잡지 못했다(pid {pid}): {e.strerror or e}"
    try:
        now = find(bg, start)
        if now is None or (now["pid"], now["sid"]) != (pid, sid) or sessguard.proc_start(pid) != start:
            return False, MOVED
        signal.pidfd_send_signal(fd, signal.SIGTERM)
        if not _exited(fd, HALTED_S) and _halted(pid):      # 보낸 뒤에 잰다 — 막 멈추는 중이던 것도 잡는다
            signal.pidfd_send_signal(fd, signal.SIGCONT)
            if not _exited(fd, HALTED_S) and _halted(pid):
                signal.pidfd_send_signal(fd, signal.SIGKILL)
        if not _exited(fd, WAIT_S):
            return False, f"끝내라고 했지만 {WAIT_S}초 안에 안 끝났다(pid {pid})"
    except ProcessLookupError:
        pass
    except OSError as e:
        return False, f"신호를 보내지 못했다(pid {pid}): {e.strerror or e}"
    finally:
        os.close(fd)
    print(f"[termend] 사람이 화면에서 터미널 세션 {bg} 을 껐다(pid {pid})", file=sys.stderr, flush=True)
    return True, ""
