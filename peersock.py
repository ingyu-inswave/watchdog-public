"""peersock — 같은 머신의 Claude 세션 수신 소켓에 글을 넣는다(이슈 #807).

CLI 가 세션마다 `~/.claude/sessions/<pid>.json` 을 두고(`sessionId`, `messagingSocketPath`,
`status`, `cwd`, `name`) 소켓 `/run/user/<uid>/cc-socks/<pid>.sock` 을 듣는다(공식 문서
cross-session-messaging 「The session's inbox socket」). 스크립트는 JSON 한 줄
`{"type":"user","message":{"role":"user","content":…}}` 을 쓰면 된다 — Linux 에서 auth 줄은
선택이라 보내지 않는다. 글은 세션 기록에 `user`(peer) 행으로 남고, 쉬는 세션은 새 턴을
바로 시작하며 도는 세션은 도구 결과 뒤에 붙여 읽는다(spec F2·F4·F5).

레지스트리 폴더는 **호출 때마다** 환경변수로 푼다(`codeinbox.root` 와 같은 이유 — 테스트가
라이브 폴더를 건드리지 않게)."""
import json
import os
import re
import socket

import claude_run
import claudedirs
import driver

SID_RE = claude_run.RESUME_SID_RE
DEFAULT_ROOT = "~/.claude/sessions"
TIMEOUT_S = 3.0


class RegistryError(Exception):
    """레지스트리 폴더를 읽을 수 없다 — "없다" 가 아니라 "못 물어봤다" 다."""


class Elsewhere(RegistryError):
    """닿지 않는 PC 의 세션이나 소켓이라 도는지도 모른다(이슈 #20676). 글은 `sessguard.away_why` 이고 `pc` 가 그 PC 다."""

    def __init__(self, pc, why):
        super().__init__(why)
        self.pc = pc


class PeerError(Exception):
    """소켓 연결·전송 실패."""


class Unsure(PeerError):
    """글이 떠났는데 세션에 들어갔는지 모른다(`driver.Unsure`). 받는 쪽은 저절로 다시 보내지 않는다 — 두 번 들어갈 수 있다."""


def root():
    return os.path.expanduser(os.environ.get("WATCHDOG_CLAUDE_SESSIONS")
                              or claudedirs.sub("sessions") or DEFAULT_ROOT)


_FAR = re.compile(r"([a-z0-9][a-z0-9-]*)!(/.*)", re.S)


def far(pc, sock):
    """다른 PC 의 소켓을 나르는 글 `<PC>!<그 PC 의 소켓 자리>`. 이 PC(빈 글)거나 자리가 없으면 `sock` 그대로다."""
    return f"{pc}!{sock}" if pc and sock else sock


def split(sock):
    """소켓 글 → `(PC, 그 PC 의 자리)`. 이 PC 의 소켓이면 PC 가 빈 글이다. 이 PC 의 자리는 절대경로라 그 안의 `!` 와 안 섞인다."""
    m = _FAR.fullmatch(sock or "")
    return m.groups() if m else ("", sock)


def there(sock):
    """그 소켓이 있나 — `os.path.exists` 의 자리에 쓴다. 다른 PC 의 것은 그 PC 가 잰 값(`sock_ok`)이고, 닿지 않는 PC 면 거짓이 아니라
    `Elsewhere` 다. 그 PC 도 못 쟀으면 있는 쪽이다 — 넣어 보면 거기서 답한다."""
    pc, at = split(sock)
    if not pc:
        return bool(at) and os.path.exists(at)
    import sessguard            # 함수 안 — `_claude_lookup` 과 같다
    if why := sessguard.away_why(pc):
        raise Elsewhere(pc, why)
    try:
        return any(r["sock"] == at and more["sock_ok"] is not False for r, more, _job in sessguard._mirrored([pc]))
    except sessguard.RegistryError as e:
        raise RegistryError(str(e)) from e


def lookup(sid):
    """sid → 행 dict 또는 None. Claude 등록부를 먼저 보고 없을 때만 그 세션의 구동기에 묻는다(이슈 #20632). 못 물었으면 RegistryError 다.

    닿는 PC 에서 도는 세션(이슈 #20676)은 `sock` 이 `far` 의 글이고 `pid` 가 0 인 행이다(소켓을 아직 안 적었으면 `sock` 이 빈 글). 닿지 않는
    PC 의 것은 RegistryError 의 하위인 Elsewhere 다 — None 을 내면 부르는 쪽이 「꺼졌다」로 읽고 같은 세션을 또 띄운다."""
    hit = _claude_lookup(sid) or _far_lookup(sid)
    return _driver_lookup(sid) if hit is None else hit


def _far_lookup(sid):
    import sessguard            # 함수 안 — `_claude_lookup` 과 같다
    try:
        if not sid or not sessguard.has_far():
            return None
        r, pc = next(((r, more["pc"]) for r, more, _job in sessguard._mirrored() if r["sid"] == sid), (None, ""))
        # 닿는 PC 에서 끝난 세션은 정말 꺼진 것이라 지나간다. 막 뜬 세션은 아직 거울에 없을 수 있고, 그때의 이어 띄우기는 그 PC 가 거절한다(`errand._runs`)
        home = pc or sessguard.home_pc(sid=sid)
        why = sessguard.away_why(pc) if pc else sessguard.lost_why(home)
    except sessguard.RegistryError as e:
        raise RegistryError(str(e)) from e
    if why:
        raise Elsewhere(home, why)
    return r and {"pid": 0, "sock": far(pc, r["sock"]), "status": r["status"], "cwd": r["cwd"], "name": r["name"]}


def _driver_lookup(sid):
    try:
        if driver.owner(sid) is None:
            return None
        rows = driver.live_rows()
    except driver.DriverError as e:
        raise RegistryError(str(e)) from e
    r = next((r for r in rows if r["sid"] == sid and r["sock"]), None)
    return None if r is None else {k: r[k] for k in ("pid", "sock", "status", "cwd", "name")}


def _claude_lookup(sid):
    """`lookup` 의 Claude 몫 — 깨진 파일·소켓 경로 없는 행은 건너뛴다.

    프로세스가 없는 행도 건너뛴다(이슈 #20544) — 강제로 끝났거나 PC 가 꺼진 세션은 등록부 파일과 소켓 파일이 남는다. 그 행을
    믿으면 없는 소켓에 글을 넣으려다 늘 실패하고 이어 띄우지 못한다. 산 판정은 `sessguard.registry_rows` 와 같다."""
    import sessguard            # 함수 안 — sessguard 가 싣는 dispatch 가 이 모듈을 싣는다
    d = root()
    if not os.path.exists(d):
        return None
    try:
        names = [n for n in os.listdir(d) if n.endswith(".json")]
    except OSError as e:
        raise RegistryError(str(e) or e.__class__.__name__) from e
    for n in sorted(names):
        try:
            with open(os.path.join(d, n), encoding="utf-8") as f:
                r = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(r, dict) or r.get("sessionId") != sid:
            continue
        sock = r.get("messagingSocketPath") or ""
        if not sock:
            continue
        try:
            pid = int(r.get("pid") or 0)
        except (TypeError, ValueError):
            pid = 0
        if pid > 0:
            start, want = sessguard.proc_start(pid), str(r.get("procStart") or "")
            if start is None or (start and want and start != want):
                continue
        return {"pid": pid, "sock": str(sock), "status": str(r.get("status") or ""),
                "cwd": str(r.get("cwd") or ""), "name": str(r.get("name") or "")}
    return None


def frame(text):
    return (json.dumps({"type": "user", "message": {"role": "user", "content": text}},
                       ensure_ascii=False) + "\n").encode("utf-8")


def post(sock, text, *, timeout=TIMEOUT_S):
    """소켓에 한 줄 쓴다. 답은 기다리지 않는다(세션은 응답을 쓰지 않는다 — 실측). 빈 소켓과 다른 PC 의 소켓 글(`far`)은 PeerError 다 —
    다른 PC 로는 `dispatch.post_chat` 이 부탁으로 보낸다."""
    if not sock or split(sock)[0]:
        raise PeerError("이 PC 에 그 세션의 소켓이 없다")
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(sock)
        s.sendall(frame(text))
    except OSError as e:
        raise PeerError(f"연결 실패({sock}): {e.strerror or e}") from e
    finally:
        s.close()
