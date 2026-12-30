"""가짜 구동기(이슈 #20632) — 계약(`driver` 머리말)을 모델 없이 지킨다. 받은 글에 `받았다: <글>` 로 답할 뿐이다.

상태는 `wdhome.path("fakedrv")` 아래 파일이라 여러 프로세스(콘솔·CLI·시험)가 같은 세션을 본다.
- `<sid>.json` 세션 하나. 임시 이름으로 쓴 뒤 바꿔 끼우고, 읽고 고치는 일은 `.lock` 아래에서 한다.
- `<sid>.jsonl` 대화 기록(줄의 꼴은 `driver` 머리말 「기록의 줄」), `<id8>.sock` 글을 받을 수 있는 동안 있는 빈 파일.

칸 `cleaned` 는 상자를 치운 세션이다(이어 띄우기를 거절한다). 시험이 적는다.

세션마다 `sleep` 프로세스 하나가 산 세션을 대신한다. 셸을 거쳐 띄워 부모를 끊는다 — 직접 자식이면 다른 프로세스가 껐을 때 좀비로
남아 산 것으로 보인다. 끄는 것을 잊어도 `SLEEP_S` 뒤에는 스스로 끝난다.

글에 `권한` 이 들면 권한 요청을 하나 열고 답이 올 때까지 `blocked` 로 선다. 발사문에 드는 「권한 쪽」·「권한 대로」는 권하다의
꼴이라 뺀다(이슈 #20794). 글에 `바쁘게` 가 들면 다음 글이 올 때까지 일하는 중(`status` 가 `busy`)으로 남는다. `once` 발사는
한 턴을 적고 곧바로 끝난 세션이다. 환경변수 `FAKEDRV_FAIL`(쉼표 목록)에 `live`·`answer`·`interrupt` 가 들면 그 메서드가 던진다. 운영 상태 뿌리에서는 돌지 않는다.

짧은 부름(`short`)은 `FAKEDRV_SHORT` 의 글로, 없으면 `받았다: <글>` 로 답한다. 던지지 않으므로 `FAKEDRV_FAIL` 의 `short` 는 그 부름만 진
답이고 `short-stop` 은 다음 부름도 질 답이다. 받은 것은 `shorts` 에 쌓인다.
"""
import contextlib
import datetime
import fcntl
import json
import os
import pwd
import re
import signal
import subprocess
import tempfile
import time
import uuid

import claude_run
import driver
import wdhome

SLEEP_S = 4 * 3600
KILL_WAIT_S = 2
ASK_RE = re.compile("권한(?! 쪽| 대로)")
BUSY_WORD = "바쁘게"
_SID_RE = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_SPAWNED = []                   # 이 프로세스가 띄운 (pid, 시작 시각) — `reap` 이 거둔다


# ------------------------------------------------- 파일

def _root():
    d = wdhome.path("fakedrv")
    live = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".watchdog")
    if os.path.realpath(wdhome.root()) == os.path.realpath(live):
        raise driver.DriverError("가짜 구동기는 운영 상태 뿌리에서 돌지 않는다 — WATCHDOG_HOME 을 사본 자리로 준다")
    return d


def _file(sid, ext):
    return os.path.join(_root(), sid + ext)


def _sock(sid):
    return os.path.join(_root(), sid[:8] + ".sock")


@contextlib.contextmanager
def _locked():
    os.makedirs(_root(), mode=0o700, exist_ok=True)
    with open(os.path.join(_root(), ".lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)       # 닫히면 풀린다
        yield


def _read(sid):
    """세션 하나(dict), 없으면 None. 바꿔 끼우며 쓰므로 반쯤 쓴 파일은 없다 — 깨졌으면 그대로 던진다."""
    try:
        with open(_file(sid, ".json"), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def _write(s):
    fd, tmp = tempfile.mkstemp(dir=_root(), prefix=".new-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False)
        os.replace(tmp, _file(s["sid"], ".json"))
    except BaseException:
        os.unlink(tmp)
        raise


def _stems(ext):
    try:
        names = os.listdir(_root())
    except FileNotFoundError:
        return []
    return sorted(n[:-len(ext)] for n in names if n.endswith(ext) and _SID_RE.fullmatch(n[:-len(ext)]))


def _sid_of(x):
    """sid·id8·sock → 내 세션의 sid, 아니면 빈 글."""
    x = str(x or "")
    if _SID_RE.fullmatch(x):
        return x if os.path.isfile(_file(x, ".json")) else ""
    if x.endswith(".sock") and os.path.dirname(x) == _root():
        x = os.path.basename(x)[:-len(".sock")]
    if not re.fullmatch(r"[0-9a-f]{8}", x):
        return ""
    return next((s for s in _stems(".json") if s.startswith(x)), "")


def _append(s, *rows):
    """대화 기록에 줄을 덧붙인다 — `(종류, 글)`. 답 줄의 모델은 받은 값, 없으면 기본 모델이다. 종류 `system` 은 턴의 끝,
    `cut` 은 사람이 끊은 턴이다."""
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    prompt, out = str(uuid.uuid4()), ""
    for kind, text in rows:
        r = {"type": kind, "uuid": str(uuid.uuid4()), "timestamp": now, "sessionId": s["sid"], "cwd": s["cwd"],
             "turnPromptId": prompt}
        if kind == "cut":
            r.update(type="user", message={"role": "user", "content": [{"type": "text", "text": text}]})
        elif kind == "user":
            r.update(promptId=prompt, origin={"kind": "human"}, message={"role": "user", "content": text})
        elif kind == "system":
            r.update(subtype="turn_duration", durationMs=100)
        else:
            r["message"] = {"id": "msg_" + uuid.uuid4().hex, "role": "assistant", "model": s["model"] or MODELS.default,
                            "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                            "usage": {"input_tokens": len(text), "output_tokens": len(text)}}
        out += json.dumps(r, ensure_ascii=False) + "\n"
    with open(_file(s["sid"], ".jsonl"), "a", encoding="utf-8") as f:
        f.write(out)


END = ("system", "")            # 턴의 끝 줄
CUT = ("cut", "[Request interrupted by user]")


def _ended(sid):
    """기록의 마지막 줄이 턴의 끝인가."""
    with open(_file(sid, ".jsonl"), encoding="utf-8") as f:
        return json.loads(f.readlines()[-1])["type"] == "system"


# ------------------------------------------------- 프로세스

def _proc(pid):
    """산 프로세스의 시작 시각 글(`/proc/<pid>/stat` 22번째 칸). 없거나 좀비면 빈 글."""
    try:
        with open(f"/proc/{int(pid)}/stat", encoding="ascii", errors="replace") as f:
            st = f.read()
    except (FileNotFoundError, ProcessLookupError):
        return ""
    cells = st[st.rindex(")") + 2:].split()
    return "" if cells[0] in "ZX" else cells[19]


def _alive(s):
    return s["pid"] > 0 and _proc(s["pid"]) == s["proc_start"]


def _drop_sock(sid):
    """밖에서 죽은 세션이 남긴 소켓 파일을 치운다. 그사이 이어 띄웠으면 두고 온다."""
    with _locked(), contextlib.suppress(FileNotFoundError):
        if not _alive(_read(sid)):
            os.unlink(_sock(sid))


def _spawn():
    p = subprocess.Popen(["sh", "-c", f"sleep {SLEEP_S} >/dev/null 2>&1 & echo $!"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    pid = int(p.communicate(timeout=5)[0])
    start = _proc(pid)
    if not start:
        raise OSError("sleep 이 뜨자마자 끝났다")
    _SPAWNED.append((pid, start))
    return pid, start


def _kill(pid, start):
    """그 프로세스를 끝내고 사라질 때까지 기다린다. 사라졌으면 참."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        if _proc(pid) != start:
            return True
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, sig)
        end = time.monotonic() + KILL_WAIT_S
        while _proc(pid) == start and time.monotonic() < end:
            time.sleep(0.01)
    return _proc(pid) != start


def reap():
    """이 프로세스가 띄운 `sleep` 을 모두 끝낸다 — 시험이 져도 남지 않게 루트 conftest 가 시험마다 부른다."""
    while _SPAWNED:
        _kill(*_SPAWNED.pop())


# ------------------------------------------------- 권한 요청

def _open_ask(sid, text):
    """권한 요청을 하나 열고 세션을 세운다. 자동 승인이 켜져 있으면 답을 받은 것으로 적는다."""
    import permask
    import tracker
    s = _read(sid)
    conn = tracker.connect()
    try:
        rid = permask.open_request(conn, {"session_id": sid, "session_name": s["name"], "cwd": s["cwd"], "watch": True,
                                          "tool_name": "Bash", "tool_input": {"command": f"echo {text}"}})[0]
        # 맥박을 마감까지 미리 적는다 — 훅처럼 3초마다 물어 오는 쪽이 없어 그냥 두면 60초 뒤 닫힌 것으로 읽힌다
        conn.execute("UPDATE perm_ask SET seen_at=expires_at WHERE id=? AND state='pending'", (rid,))
        conn.commit()
        state = permask.get(conn, rid)["state"]
    finally:
        conn.close()
    with _locked():
        s = _read(sid)
        if state != "pending":
            s["answers"].append({"rid": rid, "decision": state, "reason": "", "answers": None})
        elif rid not in [a["rid"] for a in s["answers"]]:       # 그사이 온 답이 먼저 적혔으면 기다리지 않는다
            s["asks"].append(rid)
        _write(s)


def _close_asks(rids):
    if not rids:
        return
    import permask
    import tracker
    conn = tracker.connect()
    try:
        for rid in rids:
            permask.close_terminal(conn, rid, "gone")
    finally:
        conn.close()


# ------------------------------------------------- 구동기

MODELS = driver.Models(("fake-small", "fake-big"), ("low", "high"), "fake-small", by_model={"fake-small": ("low",)})


def _ms():
    return int(time.time() * 1000)


def _failing(name):
    if name in os.environ.get("FAKEDRV_FAIL", "").split(","):
        raise driver.DriverError(f"FAKEDRV_FAIL={name}")


def session(sid):
    """세션 하나의 적힌 값(dict) — 시험이 구동기가 받은 값(`model`·`effort`·`answers` …)을 본다."""
    return _read(sid)


class FakeDriver:
    NAME = driver.API
    FEATURES = frozenset()

    def start(self, prompt, seq, *, cwd="~", model=None, once=False, display="", effort=None, skip_perms=False,
              perm_mode=None, heir=None):
        label = display or claude_run.session_name(seq, prompt)
        sid = driver.new_sid()
        try:
            s = {"sid": sid, "name": label, "cwd": os.path.expanduser(cwd), "model": model, "effort": effort,
                 "once": once, "skip_perms": skip_perms, "perm_mode": perm_mode, "asks": [], "answers": [], "end": "done",
                 **({"heir": list(heir)} if heir else {})}
            with _locked():
                twin = heir and next((x for x in map(_read, _stems(".json")) if x.get("heir", [""])[0] == heir[0] and _alive(x)), None)
                if twin:                # 답을 못 들은 쪽이 다시 부른 것이다
                    return driver.Started(label, 0, "이미 이어받은 세션이 떠 있다", twin["sid"][:8])
                if once:                # 한 턴을 돌고 끝난다 — 프로세스도 소켓도 없다
                    s.update(pid=0, proc_start="", started_at=_ms(), status_at=_ms())
                    self._turn(s, prompt)
                else:
                    self._up(s, prompt)
        except Exception as e:  # noqa: BLE001 — 실패는 rc 와 글로 말한다
            return driver.Started(label, 1, f"가짜 구동기가 못 띄웠다 — {type(e).__name__}: {e}", "")
        if once:
            return driver.Started(label, 0, "가짜 구동기가 한 번 돌았다", "")
        try:
            self._ask(sid, prompt)
        except Exception as e:  # noqa: BLE001
            self.stop(sid[:8])
            return driver.Started(label, 1, f"권한 요청을 못 열었다 — {type(e).__name__}: {e}", "")
        return driver.Started(label, 0, "가짜 구동기가 띄웠다", sid[:8])

    def _up(self, s, prompt):
        """프로세스를 띄우고 첫 글을 적는다(`_locked` 안). 파일을 못 쓰면 띄운 것을 거둔다."""
        pid, start = _spawn()
        try:
            s.update(pid=pid, proc_start=start, started_at=_ms(), status_at=_ms())
            with open(_sock(s["sid"]), "w"):
                pass
            self._turn(s, prompt)
        except BaseException:
            _kill(pid, start)
            raise

    def _turn(self, s, text):
        """한 턴을 적는다. 권한을 물을 글과 「바쁘게」 는 턴이 안 끝났으므로 끝 줄을 안 쓴다 — 답이나 다음 글이 올 때 쓴다."""
        was = [END] if s.get("busy") else []
        s["busy"] = BUSY_WORD in text and not s["once"]
        open_ = s["busy"] or (ASK_RE.search(text) and not s["once"])
        _append(s, *was, ("user", text), ("assistant", f"받았다: {text}"), *(() if open_ else [END]))
        s["status_at"] = _ms()
        _write(s)

    def _ask(self, sid, text):
        if ASK_RE.search(text):
            _open_ask(sid, text)
            with _locked():
                s = _read(sid)
                if not (s["asks"] or s["busy"] or _ended(sid)):       # 자동 승인이라 기다리지 않는다
                    _append(s, END)

    def send(self, sock, text, *, timeout=None):
        sid = _sid_of(sock)
        if not sid:
            raise driver.DriverError(f"모르는 세션이다: {sock}")
        with _locked():
            s = _read(sid)
            if not _alive(s):
                raise driver.DriverError(f"세션 {sid[:8]} 은 끝났다")
            self._turn(s, text)
        self._ask(sid, text)

    def resume(self, sid, prompt, cwd):
        if not _sid_of(sid):
            return driver.Resumed(False, f"모르는 세션이다: {sid}", "", "")
        gone = []
        try:
            with _locked():
                s = _read(sid)
                if s.get("cleaned"):
                    return driver.Resumed(False, "상자를 치운 세션이라 이어 띄울 수 없다", "", "")
                if _alive(s):
                    self._turn(s, prompt)
                else:                   # 밖에서 죽었으면 `stop` 이 비우지 못한 권한 요청이 남아 있다
                    gone, s["asks"], s["cwd"] = s["asks"], [], os.path.expanduser(cwd)
                    self._up(s, prompt)
            _close_asks(gone)
            self._ask(sid, prompt)
        except Exception as e:  # noqa: BLE001
            return driver.Resumed(False, f"가짜 구동기가 못 이었다 — {type(e).__name__}: {e}", "", "")
        return driver.Resumed(True, "가짜 구동기가 이어 띄웠다", sid[:8], "")

    def rest(self, id8):
        """쉬어 스스로 내려간 꼴(`done`)로 만든다 — 계약에는 없고 시험이 부른다."""
        return self.stop(id8, "done")

    def stop(self, id8, end="stopped"):
        sid = _sid_of(id8)
        if not sid:
            return False, f"모르는 세션이다: {id8}"
        with _locked():
            s = _read(sid)
            if _alive(s) and not _kill(s["pid"], s["proc_start"]):
                return False, f"세션 {id8} 의 프로세스 {s['pid']} 이 안 끝난다"
            asks = s["asks"]
            s.update(pid=0, proc_start="", asks=[], busy=False, end=end, status_at=_ms())
            _write(s)
            with contextlib.suppress(FileNotFoundError):
                os.unlink(_sock(sid))
        _close_asks(asks)
        return True, f"멈췄다: {id8}"

    def interrupt(self, id8):
        _failing("interrupt")
        sid = _sid_of(id8)
        if not sid:
            return False, f"모르는 세션이다: {id8}"
        with _locked():
            s = _read(sid)
            if not _alive(s):
                return False, f"세션 {id8} 은 끝났다"
            asks = s["asks"]
            if not (s["busy"] or asks):
                return True, "도는 턴이 없다"
            _append(s, CUT)
            s.update(asks=[], busy=False, status_at=_ms())
            _write(s)
        _close_asks(asks)
        return True, f"턴을 끊었다: {id8}"

    def live(self, ended=False):
        _failing("live")
        out = [r for sid in _stems(".json") if (r := self._row(sid, ended))]
        return sorted(out, key=lambda r: r["started_at"])

    def session_row(self, id8):
        _failing("live")
        sid = _sid_of(id8)
        return self._row(sid, True) if sid else None

    def _row(self, sid, ended):
        """세션 하나의 `live` 행, 없거나 산 것만 묻는데 끝났으면 None. `stop` 은 pid 를 0 으로 적으므로, pid 가 남았는데 프로세스가
        없으면 밖에서 죽은 것(끊김, `working`)이다."""
        s = _read(sid)
        if s is None:
            return None
        up = _alive(s)
        if not up and os.path.exists(_sock(sid)):
            _drop_sock(sid)
        if not (up or ended):
            return None
        wait = up and bool(s["asks"])
        status = "waiting" if wait else "busy" if s.get("busy") else "idle"
        state = ("blocked" if wait else "working") if up else "working" if s["pid"] > 0 else s["end"]
        return {"sid": sid, "bg": sid[:8], "pid": s["pid"] if up else 0, "proc_start": s["proc_start"] if up else "",
                "status": status if up else "", "status_at": s["status_at"], "started_at": s["started_at"],
                "waiting_for": "permission prompt" if wait else "", "sock": _sock(sid) if up else "", "cwd": s["cwd"],
                "kind": "bg", "spare": False, "name": s["name"], "state": state,
                "resumable": not (s["once"] or s.get("cleaned")),
                "heir_of": s["heir"][0] if s.get("heir") else "", "heir_head": s["heir"][2] if s.get("heir") else ""}

    def rows(self, sid):
        p = _file(sid, ".jsonl") if _SID_RE.fullmatch(str(sid or "")) else ""
        return p if p and os.path.isfile(p) else None

    def row_names(self):
        return frozenset(_stems(".jsonl"))

    def answer(self, sid, rid, decision, reason, answers):
        _failing("answer")
        if not _sid_of(sid):
            raise driver.DriverError(f"모르는 세션이다: {sid}")
        with _locked():
            s = _read(sid)
            if not _alive(s):
                raise driver.DriverError(f"세션 {sid[:8]} 은 끝났다")
            s["answers"].append({"rid": rid, "decision": decision, "reason": reason, "answers": answers})
            s["asks"] = [r for r in s["asks"] if r != rid]
            s["status_at"] = _ms()
            _append(s, ("assistant", f"답을 받았다: {decision}"), *(() if s["asks"] or s["busy"] else [END]))
            _write(s)
        return True

    shorts = ()

    def short(self, system, text, *, what, model, effort, timeout):
        self.shorts += ({"system": system, "text": text, "what": what, "model": model, "effort": effort, "timeout": timeout},)
        fails = os.environ.get("FAKEDRV_FAIL", "").split(",")
        if "short-stop" in fails:
            return driver.Short("", "잔액이 없다(402)", "잔액이 없다", None, 3)
        if "short" in fails:
            return driver.Short("", "답이 길어 잘렸다", "", 0.002, 5)
        return driver.Short(os.environ.get("FAKEDRV_SHORT") or f"받았다: {text}", "", "", 0.001, 7)

    def models(self):
        return MODELS

    def owns(self, x):
        return bool(_sid_of(x))
