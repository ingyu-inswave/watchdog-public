"""sessionctl — 이슈 화면 세션 대화의 멈춤·끄기 서버 몫(이슈 #2112 판 2, 설계 5.7).

멈춤은 표식 파일 `<root>/<sid>/stop` 한 줄(「<요청 id> <턴 promptId 또는 -> <기록 offset>」)이다. 세션 쪽 문(플러그인
`session-stop-gate.sh`·`session-stop.py`)이 이 파일을 보고 다음 도구를 막는다. 문이 있는지는 SessionStart 훅이 쓰는
`<root>/<sid>/cap`(문 판 번호)으로 안다 — 없으면 멈춤 대신 끄기 확인으로 간다(결정 42). 요청 기록은 `session_ctl` 표.

풀림은 넷뿐이다: ① 사람 행동 라우트(`release`) ② 문이 본 「표식 뒤 사람이 친 글로 연 턴」(문 몫) ③ 멈춤 취소(`cancel`)
④ 세션 끝(`kill` 성공·세션 정리의 `sweep`). Stop 훅으로는 지우지 않는다. 끄기는 `dispatch.stop_session`(`claude stop`)
하나다 — SIGINT 는 쓰지 않는다(bg 세션이 죽는다).

다른 구동기의 세션(이슈 #20637)에는 문이 없다 — 멈춤은 그 구동기의 `interrupt` 가 그 자리에서 턴을 끊는다. 표식을 안 두므로 풀림도
멈춤 취소도 없고, 끊은 요청 행은 `done` 이다(대화 면이 그 턴을 「턴 멈춤」으로 그린다).

GET 경로에서 부르는 것은 `marker`·`has_gate`·`stoppable`·`stamp`·`killing` 뿐이고 이 다섯은 아무것도 쓰지 않는다. 앞의 넷은 이 PC 에
파일이 없으면 다른 PC 의 거울을 본다(이슈 #20676). 표식 뿌리 찾기는 관제소 쪽에서 `root()` 하나다(플러그인 쪽 셋은 콘솔 코드를 못 가져와 따로
읽는다 — 같은 env·같은 기본값).

다른 PC 의 세션이면 표식을 그 PC 에 시켜 놓고 지운다(`errand` 의 `mark`). 거울은 1초쯤 늦어 「지금 서 있나」는 그 PC 의 답이 말하고, 기록 크기도
거기서 잰다. 들은 답은 `_HEARD` 가 든다. 지운 것을 아는 때만 지웠다고 답하고, 답을 못 들었으면 「모른다」고 말한다."""
import json
import os
import re
import shutil
import sqlite3
import sys
import threading
import time

import dispatch
import driver
import mirror
import peersock
import sessguard
import tracker
import transcript
import wdhome

_NUM = re.compile(r"[0-9]{1,18}")      # 다른 PC 가 올린 표식일 수 있다 — 아주 긴 수는 `int` 가 던진다
GATE_VERSION = "1"            # 이 관제소가 아는 문 판 — cap 이 이 값 이상이면 문이 있다
STOP_HEAD = "[관제소 멈춤 "     # 문이 내는 stopReason 머리(`session-stop.py` STOP_HEAD 와 같은 글)
KILL_FAIL = "끄기 요청이 닿지 못했다 — 세션은 하던 대로 일한다"
MARKER_FAIL = "멈춤 표식을 못 썼다 — 세션은 하던 대로 일한다"
INTERRUPT_FAIL = "턴을 못 끊었다"
REG_FAIL = "세션 목록을 못 읽었다"
STOP_UNSURE = "멈춤을 보냈는데 답을 못 들었다 — 걸렸는지 모른다"
CANCEL_FAIL = "멈춤을 못 풀었다"
CANCEL_UNSURE = "멈춤을 풀라고 보냈는데 답을 못 들었다 — 풀렸는지 모른다"
LOOK_FAIL = "멈춤이 서 있는지 못 읽었다 — 서 있으면 다음 도구에서 멈춘다"
KILL_UNSURE = "끄라고 보냈는데 답을 못 들었다 — 꺼졌는지 모른다"
TERMINAL_NOSTOP = "터미널에서 연 세션이라 여기서 멈추지 못한다 — 그 터미널에서 Esc 로 멈춘다"
# 관제소가 들고 있는 글 상태 — 받아 둔 글(`held`)과 끝난 뒤 보내기(`after`, 이슈 #2395). 끄면 둘 다 거둔다(`kill`)
HELD_STATES = ("held", "after")
KILL_STATES = (*HELD_STATES, "hold")      # 끄면 거두는 글 — 몇 초 들고 있는 글(이슈 #20705)도 든다. 두면 방금 끈 세션을 깨운다


def root():
    """표식·cap 뿌리 — env `WATCHDOG_SESSION_CTL`, 없으면 `~/.watchdog/session-ctl`. 부를 때마다 읽는다(시험이 env 로 돌린다)."""
    return os.environ.get("WATCHDOG_SESSION_CTL") or wdhome.path("session-ctl")


def _dir(sid):
    """그 세션 디렉터리 — sid 가 uuid 꼴이 아니면 None(경로 밖으로 새지 않게)."""
    return os.path.join(root(), sid) if isinstance(sid, str) and peersock.SID_RE.match(sid) else None


def _read(sid, name, here, pc=""):
    """`<sid>/<name>` → (글, mtime_ns), 없거나 못 읽으면 None. `here` 가 거짓이면 이 PC 에 없을 때 다른 PC 의 거울을 본다. `pc` 를 주면 그 PC 의
    거울만 본다 — 여기서 일하다 옮겨 간 세션은 이 PC 에 옛 파일이 있다."""
    d = _dir(sid)
    if d is None:
        return None
    path, here = os.path.join(mirror.root(), pc, "session-ctl", sid, name) if pc else os.path.join(d, name), here or bool(pc)
    while True:
        try:
            st = os.stat(path)
            with open(path, encoding="utf-8") as f:
                return f.read().strip(), st.st_mtime_ns
        except FileNotFoundError:
            hit = None if here else mirror.find("session-ctl", sid, name, loop=False)
            if hit is None or sessguard.alive_here(sid):     # 자기 자신의 거울에만 남은 것은 여기서 지운 것이다
                return None
            path, here = hit[1], True
        except (OSError, ValueError):
            return None


def marker(sid, here=False, pc=""):
    """멈춤 표식 → `{"id": int | None, "turn", "offset", "mtime_ns"}`, 없으면 None. 깨진 줄은 id None·turn ""·offset 0
    (표식은 있다 — 문은 그래도 막는다). 읽기만 한다. `here` 면 이 PC 의 표식만, `pc` 면 그 PC 의 거울만 본다. 거울은 `_heard` 로 고쳐 낸다."""
    m = _mark(_read(sid, "stop", here, pc))
    return m if here and not pc else _heard(sid, m)


def _mark(got):
    if got is None:
        return None
    parts, at = got[0].split(" "), got[1]
    if len(parts) == 3 and _NUM.fullmatch(parts[0]) and _NUM.fullmatch(parts[2]):
        return {"id": int(parts[0]), "turn": parts[1], "offset": int(parts[2]), "mtime_ns": at}
    return {"id": None, "turn": "", "offset": 0, "mtime_ns": at}


def has_gate(sid, here=False, pc=""):
    """이 세션에 멈춤 문이 있나 — cap 파일의 판 번호(앞뒤 공백 무시, 훅은 `2\\n` 을, 배포 앞에 뜬 세션은 `1\\n` 을 쓴다)가 `GATE_VERSION` 이상. `here`·`pc` 는 `marker` 와 같다."""
    got = _read(sid, "cap", here, pc)
    v = got[0] if got is not None else ""
    return bool(_NUM.fullmatch(v)) and int(v) >= int(GATE_VERSION)


PERMIT_VERSION = 2              # 훅이 작업 허가를 보기 시작한 판(`claude-plugin/lib/permit.py`, 이슈 #20676)


def heeds_permit(sid, pc):
    """`pc` 의 세션이 허가가 묵으면 스스로 멈추는 훅으로 떴나. 판 번호를 못 받았으면 None 이다."""
    v = (_read(sid, "cap", True, pc) or ("",))[0]
    return int(v) >= PERMIT_VERSION if _NUM.fullmatch(v) else None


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


ANY = object()                # `release` 에 — 어떤 멈춤이든 푼다
MAYBE = object()              # `seen` 이 못 읽었다 — 서 있을 수 있다
_LOCK = threading.Lock()      # 표식을 쓰고, 다시 누르고, 본 것만 푸는 일을 가른다
_PRESSED = {}                 # sid → 이미 선 표식을 다시 누른 횟수. 요청 번호가 같아도 새로 누른 멈춤임을 안다
_FAR = {}                     # 다른 PC 의 sid → 그 세션의 부탁을 온 차례대로 보내는 잠금. `_LOCK` 을 쥐고 기다리면 이 PC 의 멈춤까지 선다
HEARD_S = 5                   # 들은 답이 거울을 이기는 가장 긴 때(초). 거울은 보통 1초, 늦으면 3초쯤 늦다
# 다른 PC 의 sid → 그 PC 가 마지막으로 답한 것(`_learn`·`_heard`). 이 프로세스의 메모리라 다른 프로세스(배치)나 다시 뜬 콘솔은 못 본다. 거기서 처음
# 물으면 요청 행이 대신 말하고(`_recall`), 그 뒤 남이 푼 것은 거울이 따라올 때까지 서 있는 것으로 보인다: 글은 줄을 서고, 작업자는 제 번호가 아니면
# 안 지운다. 배치가 부르는 `release(ANY)` 는 이것도 거울도 안 보고 작업자에게 바로 묻는다.
_HEARD = {}


class Stuck(Exception):
    """멈춤을 놓거나 풀지 못했거나, 됐는지 모른다. 글은 사람에게 보일 한 줄이고 `answer` 는 화면 처리기의 (코드, 응답)이다."""

    def __init__(self, line, answer=None):
        super().__init__(line)
        self.answer = answer or (502, {"error": line})


def _pc(sid):
    """그 세션이 있는 다른 PC, 이 PC 면 빈 글, 못 읽었으면 None."""
    try:
        return sessguard.elsewhere(sid)
    except sessguard.RegistryError:
        return None


def _far_lock(sid):
    return _FAR.setdefault(sid, threading.Lock())


def _num(m):
    """표식의 번호를 견줄 값 — 표식이 없는 것(None)과 번호가 깨진 것(`(None,)`)이 다르다."""
    return None if m is None else (m["id"],)


def _learn(pc, sid, mark, gone=None):
    """그 PC 의 표식에 대해 방금 들은 것을 적는다. `mark` 는 거기 선 표식(None 이면 없다), `gone` 은 지웠다고 들은 번호다. `_far_lock` 을 쥐고 부른다."""
    was = _HEARD.get(sid)
    _HEARD[sid] = {"mark": mark, "at": time.monotonic(), "old": _num(_mark(_read(sid, "stop", True, pc))),
                   "gone": (was["gone"] if was else set()) | (set() if gone is None else {gone})}


def _heard(sid, m):
    """거울에서 읽은 표식 `m` → 들은 답으로 고친 것. 지웠다고 들은 번호는 언제 보여도 옛 거울이다. 마지막으로 들은 답은 거울이 그 답으로 **바뀔**
    때까지, 늦어도 `HEARD_S` 까지 거울을 이긴다. 다시 놓은 같은 번호는 들은 때의 거울과 이미 같아 따라왔는지 모르니 시간으로만 버린다."""
    h = _HEARD.get(sid)
    if h is None:
        return m
    raw, m = _num(m), None if m is not None and m["id"] in h["gone"] else m
    if h["at"] is None or time.monotonic() - h["at"] >= HEARD_S:
        return m
    if raw != _num(h["mark"]):
        return h["mark"]
    if raw != h["old"]:
        h["at"] = None
    return m


def _recall(pc, sid):
    """들은 것이 없는 세션이면 요청 행으로 채운다 — 콘솔이 막 다시 떴거나 다른 프로세스다. `HEARD_S` 안에 누른 멈춤은 거울에 아직 없어도 서 있는
    것으로, 끝난 행의 번호는 지운 것으로 친다. DB 를 못 읽으면 `sqlite3.Error`·`OSError` 다."""
    if sid in _HEARD:
        return
    conn = tracker.connect()
    try:
        rows = [r for r in tracker.session_ctls(conn, sid) if r["kind"] == "stop"]
    finally:
        conn.close()
    _learn(pc, sid, None)
    _HEARD[sid].update(at=None, gone={r["id"] for r in rows if r["state"] != "asked"})
    last = next((r for r in reversed(rows) if r["state"] == "asked"), None)
    if last:
        age = max(0, time.time() - (transcript._local_epoch(last["created"]) or 0))
        _HEARD[sid].update(mark=_stood(last["id"], last["turn_prompt_id"]), at=time.monotonic() - age)


def _stood(rid, turn="-"):
    """거울에 아직 없는 표식."""
    return {"id": rid, "turn": turn or "-", "offset": 0, "mtime_ns": time.time_ns()}


def _put_far(pc, sid, rid, turn):
    """그 PC 에 표식을 놓는다 → 그 PC 의 답. `id` 가 지금 선 표식의 번호이고(이미 서 있으면 그것), 세션이 일하는 중이 아니라 안 놓았으면 None 과
    `late` 다. `_far_lock` 을 쥐고 부른다. 누른 횟수를 먼저 올린다 — 앞서 본 `seen` 으로 풀 수 없게. 답을 못 들었으면 서 있는 것으로 적어 둔다."""
    _PRESSED[sid] = _PRESSED.get(sid, 0) + 1
    try:
        got = dispatch.errand.call(pc, "mark", {"op": "put", "sid": sid, "rid": rid, "turn": turn or "-"})
    except dispatch.errand.Unsure:
        _learn(pc, sid, _stood(rid, turn))
        raise
    now = got["id"]
    _learn(pc, sid, None if now is None else _stood(now, turn if now == rid else "-"))
    return got


def _drop_far(pc, sid, only=None):
    """그 PC 의 표식을 지운다 → `{"ok": 지웠나, "id": 서 있던 번호}`. `only` 는 `seen` 의 값이고 그새 다시 눌렀으면 안 보낸다."""
    with _far_lock(sid):
        if only and only[1] != _PRESSED.get(sid, 0):
            return {"ok": False, "id": None}
        got = dispatch.errand.call(pc, "mark", {"op": "drop", "sid": sid, **({"only": only[0]["id"]} if only else {})})
        if got["ok"]:
            _learn(pc, sid, None, gone=got["id"])
        elif got["id"] is not None:
            _learn(pc, sid, _stood(got["id"]))
        elif not only:
            _learn(pc, sid, None)
        elif sid in _HEARD:             # 없는지, 번호가 깨진 것이 서 있는지 이 답으로는 안 갈린다 — 거울이 말한다
            _HEARD[sid]["at"] = None
        return got


def _no(e, pc, head):
    """그 PC 가 안 했다는 답(`errand.Refused`) → (코드, 응답)."""
    return (409, {"error": str(e), "elsewhere": pc}) if e.code == "away" else (502, {"error": f"{head} — {e}"})


def seen(sid):
    """지금 선 멈춤 — `release` 에 줄 값, 없으면 None, 못 읽었으면 `MAYBE`(서 있을 수 있다). 글을 넣기 **전에** 읽는다(이슈 #20705). 다른 PC 의
    세션이면 들은 답(`_HEARD`)이 거울보다 먼저이고, 답을 기다리는 부탁이 있으면 끝나기를 기다린다."""
    pc = _pc(sid)
    if pc is None:
        return MAYBE
    if pc:
        with _far_lock(sid):
            try:
                _recall(pc, sid)
            except (sqlite3.Error, OSError):
                return MAYBE
            m = marker(sid, pc=pc)
            return m and (m, _PRESSED.get(sid, 0))
    with _LOCK:
        m = marker(sid, here=True)
        return m and (m, _PRESSED.get(sid, 0))


def press(sid):
    """이미 선 표식을 한 번 더 누른다 → 그 표식, 없으면 None. 앞서 본 `seen` 으로는 이제 안 풀린다. 다른 PC 의 표식은 같은 번호로 다시 놓는다 —
    그새 그 PC 의 문이 풀었어도 이 답 뒤에는 서 있다. 지웠다고 들은 번호는 다시 놓지 않는다: 그 요청 행은 끝났고 기록에 옛 멈춤 줄이 남아 있다.
    못 놓았거나 모르면 `Stuck` 이다 — None 이면 부르는 쪽이 새 번호로 또 보낸다."""
    pc = _pc(sid)
    if pc is None:
        raise Stuck(LOOK_FAIL)
    if pc:
        with _far_lock(sid):
            try:
                _recall(pc, sid)
            except (sqlite3.Error, OSError) as e:
                raise Stuck(LOOK_FAIL) from e
            m = marker(sid, pc=pc)
            if m is None:
                return None
            if m["id"] is None:         # 깨진 줄도 문은 막는다 — 번호가 없어 다시 놓지 못한다
                _PRESSED[sid] = _PRESSED.get(sid, 0) + 1
                return m
            try:
                now = _put_far(pc, sid, m["id"], m["turn"])["id"]
                return None if now is None else {**m, "id": now}       # 문이 이미 풀었고 세션은 쉰다
            except dispatch.errand.Unsure as e:
                raise Stuck(STOP_UNSURE) from e
            except dispatch.errand.Refused as e:
                raise Stuck(f"{MARKER_FAIL} — {e}", _no(e, pc, MARKER_FAIL)) from e
    with _LOCK:
        m = marker(sid, here=True)
        if m is not None:
            _PRESSED[sid] = _PRESSED.get(sid, 0) + 1
        return m


def release(conn, sid, only=ANY):
    """풀림 1(사람 행동 라우트) — 표식이 있으면 지우고 그 요청 행을 `cleared`. 지웠으면 True, 풀 것이 없었으면 False. `only` 에 `seen` 의 값을 주면
    그때 본 멈춤일 때만 지운다 — 글을 넣는 사이 사람이 누른 멈춤을 소리 없이 풀지 않는다(이슈 #20705). None(없었다)이면 안 지운다.
    **못 풀었거나 풀렸는지 모르면 `Stuck`** 이다 — 글이 가도 첫 도구에서 막히니 부르는 쪽이 그 한 줄을 사람에게 전한다."""
    if only is None:
        return False
    if only is MAYBE:                   # 앞에서 못 읽었다. 지금 보이는 멈춤이 그때의 것인지 모르니 풀지 않는다
        if seen(sid) is None:
            return False
        raise Stuck(LOOK_FAIL)
    pc = _pc(sid)
    if pc is None:
        raise Stuck(LOOK_FAIL)
    if pc:
        try:
            m = _drop_far(pc, sid, None if only is ANY else only)
        except dispatch.errand.Unsure as e:
            raise Stuck(CANCEL_UNSURE) from e
        except dispatch.errand.Refused as e:
            raise Stuck(f"{CANCEL_FAIL} — {e}") from e
        if not m["ok"]:
            return False
    else:
        with _LOCK:
            m = marker(sid, here=True)
            if m is None or (only is not ANY and only != (m, _PRESSED.get(sid, 0))) or not drop_marker(sid):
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


def idle_why(row):
    """멈출 일이 없는 까닭을 화면에 낼 꼴로 — 등록부의 행이 일하는 중이면 None. 빈 행은 산 목록에 없는 세션이다. 쉬는 세션에 표식을 두면 나중에
    저절로 열린 딴 턴이 막힌다."""
    if not row:
        return {"late": "gone"}
    if row.get("status") == "idle":
        return {"late": "idle", "at": int(row.get("status_at") or 0)}
    return {"late": "waiting"} if row.get("status") == "waiting" else None


def stop(conn, iid, sid, *, reg_row, rows, path):
    """멈춤 → (코드, 응답). 닿지 않는 PC 의 세션이면 끝났어도 아무것도 안 쓰고 409 다(`sessguard.where`, `cancel`·`kill` 도 같다).
    `reg_row` 는 등록부의 그 세션 행 — `{}` 면 없는 세션, None 이면 등록부를 못 읽은 것(판정
    안 함 → 502). 작업 중(busy)에만 표식을 둔다: idle·waiting·문 없음(결정 42)은 늦음·nogate 로 답한다. 이미 표식이
    있으면 새 행 없이 그 id. 다른 구동기의 세션이면 표식 대신 `interrupt` 다(`_interrupt`). 다른 PC 의 세션이면 거기에 놓고(`_stop_far`), 쉬는지도
    거기서 잰다 — 거울은 1초쯤 늦어 방금 글을 받은 세션을 쉰다고 한다."""
    pc, away = sessguard.where(sid)
    if away:
        return away
    if reg_row is None:
        return 502, {"error": REG_FAIL}
    late, gate = idle_why(reg_row), has_gate(sid, here=True, pc=pc)
    if late and not (pc and gate and reg_row):
        return 200, late
    if not gate:
        try:
            d = driver.owner(sid)
        except driver.DriverError as e:
            return 502, {"error": str(e)}
        if d is not None:
            return _interrupt(conn, iid, sid, d, reg_row.get("bg") or sid[:8], _turn_now(rows))
        if sessguard.in_terminal(reg_row):       # 문이 없을 때의 다음 길은 끄기 확인인데, 터미널 세션은 끄지 않는다(이슈 #20544)
            return 409, {"error": TERMINAL_NOSTOP}
        return 200, {"ok": False, "nogate": True}
    try:
        m = press(sid)
    except Stuck as e:
        return e.answer
    if m is not None:
        return 200, {"ok": True, "id": m["id"]}
    turn = _turn_now(rows)
    rid = tracker.add_session_ctl(conn, iid, sid, "stop", turn)
    if pc:
        return _stop_far(conn, pc, sid, rid, turn)
    try:
        offset = os.path.getsize(path) if path else 0
    except OSError:
        offset = 0
    try:
        with _LOCK:
            put_marker(sid, rid, turn or "-", offset)
    except OSError as e:
        tracker.set_session_ctl(conn, rid, "failed", detail=str(e))
        return 502, {"error": MARKER_FAIL}
    return 200, {"ok": True, "id": rid}


def _stop_far(conn, pc, sid, rid, turn):
    """다른 PC 에 멈춤을 놓는다 → `stop` 의 (코드, 응답). 거울이 아직 못 보인 표식이 거기 서 있었으면 방금 쓴 행을 거두고 그 번호로 답한다. 답을 못
    들었으면 행은 `asked` 로 둔다 — 걸렸으면 그 번호의 표식이 거울에 선다. 거기서 쉬고 있어 안 놓았으면 행을 지우고 그 까닭으로 답한다."""
    try:
        with _far_lock(sid):
            got = _put_far(pc, sid, rid, turn)
    except dispatch.errand.Unsure:
        return 502, {"error": STOP_UNSURE}
    except dispatch.errand.Refused as e:
        tracker.set_session_ctl(conn, rid, "failed", detail=str(e))
        return _no(e, pc, MARKER_FAIL)
    if got["id"] is None:       # 걸어 둔 멈춤(`sessionwake._stop_first`)이 0.5초마다 다시 부른다 — 행을 남기면 그때마다 쌓인다
        tracker.drop_session_ctl(conn, rid)
        return 200, {k: got[k] for k in ("late", "at") if k in got}
    if got["id"] != rid:
        tracker.set_session_ctl(conn, rid, "cancelled")
    return 200, {"ok": True, "id": got["id"]}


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
    path = transcript.path_sure(sid) or ""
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
    pc, away = sessguard.where(sid)
    if away:
        return away
    if pc:
        try:
            m = _drop_far(pc, sid)
        except dispatch.errand.Unsure:
            return 502, {"error": CANCEL_UNSURE}
        except dispatch.errand.Refused as e:
            return _no(e, pc, CANCEL_FAIL)
        m = m if m["ok"] else None
    else:
        m = marker(sid, here=True)
    if m is None:
        return 200, {"late": "none"}
    if not pc:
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
    끄고 답 보내기와 모델 바꾸기도 이 길을 지난다. `unread` 는 큐에 남은 표지 든 글 mid 와 관제소가 들고 있는(`KILL_STATES`) 글 mid. 실패면 행 `failed` + 출력, 502.
    성공이면 들고 있던 글을 거두고(`withdrawn`, 까닭 `transcript.WHY_KILLED` — 화면이 「전달 안 됨」으로 남긴다) 표식을 지운다(풀림 4).

    `stop_session` 이 None 이면 부를 때 `dispatch.stop_session` 을 찾는다 — 정의 때 묶으면 시험이 그 이름에 건 가짜를
    비켜 진짜 `claude stop` 이 돈다. 다른 PC 의 세션이면 껐는지 모를 수 있다 — 그때도 행은 `failed` 이고 글이 `KILL_UNSURE` 다."""
    pc, away = sessguard.where(sid, bg)
    if away:
        return away
    if reg_row is None:
        return 502, {"error": REG_FAIL}
    if reg_row == {}:
        return 200, {"late": "gone"}
    if sessguard.in_terminal(reg_row):
        return 409, {"error": dispatch.TERMINAL_KEEP, "terminal": True}
    stop_session = stop_session or dispatch.stop_session
    unread = [q["mid"] for q in transcript.unread_queue(rows or []) if q["mid"]]
    hold = [c for c in (held or []) if c.get("state") in KILL_STATES]
    unread += [c["mid"] for c in hold if c["mid"] not in unread]
    d = {"pid": _proc(reg_row), "unread": unread}
    rid = tracker.add_session_ctl(conn, iid, sid, "kill", _turn_now(rows), json.dumps(d, ensure_ascii=False))
    said = KILL_FAIL
    try:
        ok, out = stop_session(bg)
    except Exception as e:  # noqa: BLE001 — 끄기 실패는 행과 응답으로 말한다
        ok, out = False, (str(e) or e.__class__.__name__)
        said = KILL_UNSURE if isinstance(e, dispatch.errand.Unsure) else said
    if not ok:
        tracker.set_session_ctl(conn, rid, "failed", detail=json.dumps({**d, "out": out}, ensure_ascii=False))
        return 502, {"error": said, "out": out}
    withdraw_killed(conn, hold)
    clear(sid, pc)
    return 200, {"ok": True, "id": rid}


def clear(sid, pc):
    """끈 세션의 표식을 치운다 — `pc` 는 그 세션이 있는 PC 다(`sessguard.where`, 이 PC 면 빈 글). 다른 PC 에서 못 치운 것은 거울에 남아 보이고
    다시 깨우며 보내는 사람 글이 푼다. 저절로 깨우는 길은 안 풀어 첫 도구가 막히니 한 줄을 남긴다."""
    if not pc:
        drop_marker(sid)
        return
    try:
        _drop_far(pc, sid)
    except (dispatch.errand.Refused, dispatch.errand.Unsure) as e:
        print(f"[sessionctl] {sid[:8]} 끈 세션의 멈춤 표식을 못 치웠다 — {e}", file=sys.stderr, flush=True)


def _proc(reg_row):
    """등록부 행의 프로세스를 가리키는 값 — pid 이고, 다른 PC 의 것이면 `<PC>:<그 PC 의 pid>` 다(그 행의 `pid` 는 늘 0 이다)."""
    return f"{reg_row['pc']}:{(reg_row.get('proc') or {}).get('pid')}" if reg_row.get("pc") else reg_row.get("pid")


def held_chats(conn, iid, sid):
    """그 세션에 가려고 관제소가 들고 있는 글 — 받아 둔 글, 끝난 뒤 보내기, 몇 초 들고 있는 글. 팀으로 올리기 전후 번호(`tracker.talk_ids`)의
    글을 함께 본다. 끄는 쪽이 `chathold.locks` 로 그 번호들을 잡고 읽는다."""
    return ([c for c in tracker.talk_chats(conn, iid, sid) if c.get("state") in HELD_STATES]
            + [c for n in tracker.talk_ids(conn, iid) for c in tracker.hold_chats(conn, n, sid)])


def withdraw_killed(conn, held):
    """끈 세션으로 갈 글을 거둔다 — 두면 방금 끈 세션을 깨운다."""
    for c in held:
        tracker.set_session_chat_state(conn, c["id"], "withdrawn", reason=transcript.WHY_KILLED, only_from=c["state"])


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
    """「끄는 중」 — 마지막 kill 행이 `asked` 이고 그 detail `pid` 가 지금 등록부 행의 것(`_proc`)과 같다. 이어 띄운 새 프로세스는
    pid 가 달라 아니다(시각 비교 없음). 읽기만 한다."""
    kills = [r for r in (ctl_rows or []) if r.get("kind") == "kill"]
    if not kills or not reg_row or kills[-1].get("state") != "asked":
        return False
    try:
        pid = json.loads(kills[-1].get("detail") or "{}").get("pid")
    except (ValueError, AttributeError):
        return False
    return pid is not None and str(pid) == str(_proc(reg_row))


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
