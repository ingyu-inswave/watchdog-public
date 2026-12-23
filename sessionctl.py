"""sessionctl — 이슈 화면 세션 대화의 멈춤·끄기 서버 몫(이슈 #2112 판 2, 설계 5.7).

멈춤은 표식 파일 `<root>/<sid>/stop` 한 줄(「<요청 id> <턴 promptId 또는 -> <기록 offset>」)이다. 세션 쪽 문(플러그인
`session-stop-gate.sh`·`session-stop.py`)이 이 파일을 보고 다음 도구를 막는다. 문이 있는지는 SessionStart 훅이 쓰는
`<root>/<sid>/cap`(문 판 번호)으로 안다 — 없으면 멈춤 대신 끄기 확인으로 간다(결정 42). 요청 기록은 `session_ctl` 표.

풀림은 넷뿐이다: ① 사람 행동 라우트(`release`) ② 문이 본 「표식 뒤 사람이 친 글로 연 턴」(문 몫) ③ 멈춤 취소(`cancel`)
④ 세션 끝(`kill` 성공·세션 정리의 `sweep`). Stop 훅으로는 지우지 않는다. 끄기는 `dispatch.stop_session`(`claude stop`)
하나다 — SIGINT 는 쓰지 않는다(bg 세션이 죽는다).

다른 구동기의 세션(이슈 #20637)에는 문이 없다 — 멈춤은 그 구동기의 `interrupt` 가 그 자리에서 턴을 끊는다. 표식을 안 두므로 풀림도
멈춤 취소도 없고, 끊은 요청 행은 `done` 이다(대화 면이 그 턴을 「턴 멈춤」으로 그린다).

GET 경로에서 부르는 것은 `marker`·`has_gate`·`stoppable`·`stamp`·`killing` 뿐이고 이 다섯은 아무것도 쓰지 않는다. 표식 뿌리 찾기는
관제소 쪽에서 `root()` 하나다(플러그인 쪽 셋은 콘솔 코드를 못 가져와 따로 읽는다 — 같은 env·같은 기본값)."""
import json
import os
import shutil
import time

import dispatch
import driver
import peersock
import sessguard
import tracker
import transcript
import wdhome

GATE_VERSION = "1"            # 이 관제소가 아는 문 판 — cap 이 이 값 이상이면 문이 있다
STOP_HEAD = "[관제소 멈춤 "     # 문이 내는 stopReason 머리(`session-stop.py` STOP_HEAD 와 같은 글)
KILL_FAIL = "끄기 요청이 닿지 못했다 — 세션은 하던 대로 일한다"
MARKER_FAIL = "멈춤 표식을 못 썼다 — 세션은 하던 대로 일한다"
INTERRUPT_FAIL = "턴을 못 끊었다"
REG_FAIL = "세션 목록을 못 읽었다"
TERMINAL_NOSTOP = "터미널에서 연 세션이라 여기서 멈추지 못한다 — 그 터미널에서 Esc 로 멈춘다"
# 관제소가 들고 있는 글 상태 — 받아 둔 글(`held`)과 끝난 뒤 보내기(`after`, 이슈 #2395). 끄면 둘 다 거둔다(`kill`)
HELD_STATES = ("held", "after")


def root():
    """표식·cap 뿌리 — env `WATCHDOG_SESSION_CTL`, 없으면 `~/.watchdog/session-ctl`. 부를 때마다 읽는다(시험이 env 로 돌린다)."""
    return os.environ.get("WATCHDOG_SESSION_CTL") or wdhome.path("session-ctl")


def _dir(sid):
    """그 세션 디렉터리 — sid 가 uuid 꼴이 아니면 None(경로 밖으로 새지 않게)."""
    return os.path.join(root(), sid) if isinstance(sid, str) and peersock.SID_RE.match(sid) else None


def marker(sid):
    """멈춤 표식 → `{"id": int | None, "turn", "offset", "mtime_ns"}`, 없으면 None. 깨진 줄은 id None·turn ""·offset 0
    (표식은 있다 — 문은 그래도 막는다). 읽기만 한다."""
    d = _dir(sid)
    if d is None:
        return None
    path = os.path.join(d, "stop")
    try:
        st = os.stat(path)
        with open(path, encoding="utf-8") as f:
            parts = f.read().strip().split(" ")
    except (OSError, ValueError):
        return None
    if len(parts) == 3 and parts[0].isdigit() and parts[2].isdigit():
        return {"id": int(parts[0]), "turn": parts[1], "offset": int(parts[2]), "mtime_ns": st.st_mtime_ns}
    return {"id": None, "turn": "", "offset": 0, "mtime_ns": st.st_mtime_ns}


def has_gate(sid):
    """이 세션에 멈춤 문이 있나 — cap 파일의 판 번호(앞뒤 공백 무시, 훅은 `1\\n` 을 쓴다)가 `GATE_VERSION` 이상."""
    d = _dir(sid)
    if d is None:
        return False
    try:
        with open(os.path.join(d, "cap"), encoding="utf-8") as f:
            v = f.read().strip()
    except (OSError, ValueError):
        return False
    return v.isdigit() and int(v) >= int(GATE_VERSION)


def stoppable(conn, sid):
    """멈춤 단추가 듣나 — 문이 있는 Claude 세션이거나 다른 구동기의 세션이다. 문이 있으면 구동기에 안 묻는다."""
    return has_gate(sid) or driver.name_of(conn, sid) != driver.CLAUDE


def stamp(sid):
    """조각 도장 성분 — `(표식 mtime_ns 또는 0, has_gate)`."""
    m = marker(sid)
    return (m["mtime_ns"] if m else 0, has_gate(sid))


def put_marker(sid, rid, turn, offset):
    """표식을 쓴다 — 같은 디렉터리의 임시 파일에 쓰고 `os.replace`(문이 반쯤 쓴 줄을 읽지 않게)."""
    d = _dir(sid)
    if d is None:
        raise ValueError(f"sid 꼴이 아니다: {sid!r}")
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, f".stop.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(f"{int(rid)} {turn or '-'} {int(offset)}\n")
        os.replace(tmp, os.path.join(d, "stop"))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def drop_marker(sid):
    """표식을 지운다 → 지웠으면 True(없었으면 False)."""
    d = _dir(sid)
    if d is None:
        return False
    try:
        os.unlink(os.path.join(d, "stop"))
        return True
    except FileNotFoundError:
        return False


def release(conn, sid):
    """풀림 1(사람 행동 라우트) — 표식이 있으면 지우고 그 요청 행을 `cleared`. 지웠으면 True."""
    m = marker(sid)
    if m is None or not drop_marker(sid):
        return False
    if m["id"] is not None:
        tracker.set_session_ctl(conn, m["id"], "cleared", only_from="asked")
    return True


def _turn_now(rows):
    """지금 열린 턴의 key — 마지막 턴이 닫히지 않았고 꼬리 턴(`tail`)이 아닐 때만, 아니면 ""."""
    tns = transcript.turns(rows or [])
    last = tns[-1] if tns else None
    return last["key"] if last and last["end"] is None and last["key"] != "tail" else ""


def _hms(ts):
    """기록 시각(`…Z`) → 로컬 `HH:MM:SS`(F5). 못 풀면 ""."""
    e = transcript._epoch(ts)
    return time.strftime("%H:%M:%S", time.localtime(e)) if e is not None else ""


def stop(conn, iid, sid, *, reg_row, rows, path):
    """멈춤 → (코드, 응답). `reg_row` 는 등록부의 그 세션 행 — `{}` 면 없는 세션, None 이면 등록부를 못 읽은 것(판정
    안 함 → 502). 작업 중(busy)에만 표식을 둔다: idle·waiting·문 없음(결정 42)은 늦음·nogate 로 답한다. 이미 표식이
    있으면 새 행 없이 그 id. 다른 구동기의 세션이면 표식 대신 `interrupt` 다(`_interrupt`)."""
    if reg_row is None:
        return 502, {"error": REG_FAIL}
    if reg_row == {}:
        return 200, {"late": "gone"}
    status = reg_row.get("status")
    if status == "idle":
        return 200, {"late": "idle", "at": int(reg_row.get("status_at") or 0)}
    if status == "waiting":
        return 200, {"late": "waiting"}
    if not has_gate(sid):
        try:
            d = driver.owner(sid)
        except driver.DriverError as e:
            return 502, {"error": str(e)}
        if d is not None:
            return _interrupt(conn, iid, sid, d, reg_row.get("bg") or sid[:8], _turn_now(rows))
        if sessguard.in_terminal(reg_row):       # 문이 없을 때의 다음 길은 끄기 확인인데, 터미널 세션은 끄지 않는다(이슈 #20544)
            return 409, {"error": TERMINAL_NOSTOP}
        return 200, {"ok": False, "nogate": True}
    m = marker(sid)
    if m is not None:
        return 200, {"ok": True, "id": m["id"]}
    turn = _turn_now(rows)
    rid = tracker.add_session_ctl(conn, iid, sid, "stop", turn)
    try:
        offset = os.path.getsize(path) if path else 0
    except OSError:
        offset = 0
    try:
        put_marker(sid, rid, turn or "-", offset)
    except OSError as e:
        tracker.set_session_ctl(conn, rid, "failed", detail=str(e))
        return 502, {"error": MARKER_FAIL}
    return 200, {"ok": True, "id": rid}


def _interrupt(conn, iid, sid, d, bg, turn):
    """다른 구동기 `d` 의 세션을 멈춘다 → `stop` 의 (코드, 응답). 요청 행을 먼저 쓴다."""
    rid = tracker.add_session_ctl(conn, iid, sid, "stop", turn)
    try:
        ok, out = d.interrupt(bg)
    except Exception as e:  # noqa: BLE001 — 못 끊은 것은 행과 응답으로 말한다
        ok, out = False, (str(e) or e.__class__.__name__)
    if not ok:
        tracker.set_session_ctl(conn, rid, "failed", detail=out)
        return 502, {"error": f"{INTERRUPT_FAIL} — {out}"}
    tracker.set_session_ctl(conn, rid, "done")
    return 200, {"ok": True, "id": rid}


def _interrupt_now(id8):
    """Claude 구동기의 `interrupt`(`driver` 계약) — 멈춤 단추와 같은 `stop` 을 id8 만으로 부른다 → (멈췄나, 글). 표식을 걸 뿐이라
    턴은 다음 도구 앞에서 선다. 이슈에 안 붙은 세션의 요청 행은 이슈 번호가 0 이다."""
    try:
        row = next((r for r in sessguard._claude_rows() if r["bg"] == id8), None)
    except sessguard.RegistryError as e:
        return False, f"{REG_FAIL} — {e}"
    if row is None:
        return False, f"산 세션이 아니다: {id8}"
    sid = row["sid"]
    path = transcript.path_for(sid) or ""
    conn = tracker.connect()
    try:
        _code, got = stop(conn, tracker.issue_of_sid(conn, sid) or 0, sid, reg_row=row,
                          rows=transcript.tail_rows(path) if path else [], path=path)
    finally:
        conn.close()
    if got.get("ok"):
        return True, "멈춤을 걸었다 — 다음 도구 앞에서 선다"
    if got.get("late") == "idle":
        return True, "이미 쉬고 있다"
    return False, got.get("error") or ("이 세션은 멈춤 문이 없다" if got.get("nogate") else "세션이 답을 기다린다")


def cancel(conn, iid, sid, *, rows):
    """멈춤 취소(풀림 3) — 표식을 지우고 그 행을 `cancelled`. 기록에 그 요청 id 의 훅 멈춤 행이 이미 있으면 「늦음」과
    그 로컬 시각(결정 59), 표식이 없었으면 `{"late": "none"}`."""
    m = marker(sid)
    if m is None:
        return 200, {"late": "none"}
    drop_marker(sid)
    rid = m["id"]
    if rid is None:
        return 200, {"ok": True}
    tracker.set_session_ctl(conn, rid, "cancelled", only_from="asked")
    head = f"{STOP_HEAD}{rid}]"
    hit = next((h for h in transcript.hook_stops(rows or []) if h["msg"].startswith(head)), None)
    if hit is not None:
        return 200, {"ok": True, "late": "stopped", "at": _hms(hit["ts"])}
    return 200, {"ok": True}


def kill(conn, iid, sid, bg, *, reg_row, rows, held, stop_session=None):
    """세션 끄기 → (코드, 응답). 행(kind kill, 지금 턴, detail `{"pid", "unread"}`)을 먼저 쓰고 `stop_session(bg)`.
    사람 터미널에 켜져 있는 세션은 끄지 않고 409 다(이슈 #20544) —
    끄고 답 보내기와 모델 바꾸기도 이 길을 지난다. `unread` 는 큐에 남은 표지 든 글 mid 와 관제소가 들고 있는(`HELD_STATES`) 글 mid. 실패면 행 `failed` + 출력, 502.
    성공이면 들고 있던 글을 거두고(`withdrawn`, 끄면 거둠) 표식을 지운다(풀림 4).

    `stop_session` 이 None 이면 부를 때 `dispatch.stop_session` 을 찾는다 — 정의 때 묶으면 시험이 그 이름에 건 가짜를
    비켜 진짜 `claude stop` 이 돈다."""
    if reg_row is None:
        return 502, {"error": REG_FAIL}
    if reg_row == {}:
        return 200, {"late": "gone"}
    if sessguard.in_terminal(reg_row):
        return 409, {"error": dispatch.TERMINAL_KEEP, "terminal": True}
    stop_session = stop_session or dispatch.stop_session
    unread = [q["mid"] for q in transcript.unread_queue(rows or []) if q["mid"]]
    hold = [c for c in (held or []) if c.get("state") in HELD_STATES]
    unread += [c["mid"] for c in hold if c["mid"] not in unread]
    d = {"pid": reg_row.get("pid"), "unread": unread}
    rid = tracker.add_session_ctl(conn, iid, sid, "kill", _turn_now(rows), json.dumps(d, ensure_ascii=False))
    try:
        ok, out = stop_session(bg)
    except Exception as e:  # noqa: BLE001 — 끄기 실패는 행과 응답으로 말한다
        ok, out = False, (str(e) or e.__class__.__name__)
    if not ok:
        tracker.set_session_ctl(conn, rid, "failed", detail=json.dumps({**d, "out": out}, ensure_ascii=False))
        return 502, {"error": KILL_FAIL, "out": out}
    for c in hold:
        tracker.set_session_chat_state(conn, c["id"], "withdrawn", only_from=c["state"])
    drop_marker(sid)
    return 200, {"ok": True, "id": rid}


def wait_gone(sid, *, registry, every=0.5, limit=10.0, sleep=time.sleep, clock=time.monotonic):
    """끄고 답 보내기(설계 5.7) — `every` 초마다 최대 `limit` 초 등록부에서 그 sid 가 사라지는지 본다. 사라지면 True.
    `registry()` 가 `RegistryError` 면 그 회차는 건너뛴다(못 읽은 것은 「사라짐」이 아니다)."""
    t0 = clock()
    while True:
        try:
            if not any(r.get("sid") == sid for r in registry()):
                return True
        except sessguard.RegistryError:
            pass
        if clock() - t0 >= limit:
            return False
        sleep(every)


def killing(ctl_rows, reg_row):
    """「끄는 중」 — 마지막 kill 행이 `asked` 이고 그 detail `pid` 가 지금 등록부 행 pid 와 같다. 이어 띄운 새 프로세스는
    pid 가 달라 아니다(시각 비교 없음). 읽기만 한다."""
    kills = [r for r in (ctl_rows or []) if r.get("kind") == "kill"]
    if not kills or not reg_row or kills[-1].get("state") != "asked":
        return False
    try:
        pid = json.loads(kills[-1].get("detail") or "{}").get("pid")
    except (ValueError, AttributeError):
        return False
    return pid is not None and str(pid) == str(reg_row.get("pid"))


def sweep(keep):
    """세션 정리(풀림 4) — `root()` 아래 디렉터리 가운데 이름이 `keep`(sid 집합)에 없는 것을 지운다 → 지운 수.
    부르는 쪽이 등록부와 `agents --all` 을 둘 다 읽었을 때만 부른다(못 읽으면 쓸지 않는다)."""
    keep = set(keep)
    r = root()
    try:
        names = os.listdir(r)
    except OSError:
        return 0
    n = 0
    for name in names:
        p = os.path.join(r, name)
        if name in keep or not os.path.isdir(p) or os.path.islink(p):
            continue
        shutil.rmtree(p, ignore_errors=True)
        n += 1
    return n
