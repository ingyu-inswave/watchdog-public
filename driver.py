"""구동기 자리(이슈 #20632, 설계서 `specs/2026-12-22-inhouse-llm-20627-design.md` 5.2) — 세션을 띄우고 읽는 일을 누가 하나.

구동기는 둘뿐이다(`NAMES`). `claude` 는 핵심이 들고(`ClaudeDriver`), `api` 는 플러그인이 `reg.driver(obj)` 로 넣는다. 세션 행과
발사 원장의 빈 값은 Claude 다. `dispatch`·`sessguard`·`transcript`·`permask` 의 공개 함수는 이름과 꼴을 그대로 두고 안에서 이
모듈로 가른다.

구동기 객체는 `NAME`, `FEATURES`(frozenset — 그 구동기에만 있는 기능 이름)와 아래 메서드(`METHODS`)를 갖는다.

걸리는 시간의 약속: `live`·`session_row`·`owns`·`rows`·`row_names`·`models` 는 이 머신의 파일만 읽고 곧바로 돌아온다(화면이 그릴
때마다 부른다). `send`·`stop`·`answer` 는 제 시간 제한을 갖는다. 지금 핵심은 이 약속을 코드로 막지 않는다.

- `start(prompt, seq, *, cwd, model, once, display, effort, skip_perms, perm_mode) -> Started` — 실패는 던지지 않고 `rc != 0` 과
  `out` 으로 말한다. Claude 만 몸통(`dispatch._launch_now`)의 예외를 그대로 올린다 — 지금 부르는 쪽이 그 예외를 읽는다.
  `once=True` 는 한 턴을 돌고 끝나는 발사라 `id8` 이 빈 글이다. 그 밖에 `rc` 0 이면 `id8` 을 반드시 준다.
- `send(sock, text, *, timeout)` — 못 넣으면 `DriverError`.
- `resume(sid, prompt, cwd) -> Resumed`
- `stop(id8) -> (멈췄나, 글)`
- `live(ended=False) -> [행]` — `sessguard.registry_rows` 의 칸에 `state`(`working`·`blocked`·`done`)를 더한다. 이 머신의 파일만
  읽고 네트워크에 나가지 않는다. 못 읽으면 던진다 — 빈 목록이 아니다. `ended=True` 면 끝난 세션도 싣고(`owns` 가 제 것이라고 하는
  것 모두) 그 행의 `pid` 는 0 이다. 끝난 행의 `state` 는 끝난 모양이다(`sessionlist.ended_shape`): `done` 은 턴을 마치고 끝남(쉬는
  서버를 구동기가 내린 것도 여기다), `stopped` 는 사람이나 세션이 일부러 세움, `working` 은 `stop` 밖에서 일하다 사라짐(끊김)이다.
- `session_row(id8) -> 행 | None` — 그 세션 하나의 `live(ended=True)` 행. 그 세션의 기록만 읽는다(목록이 회차마다 묻는다).
- `rows(sid) -> 기록 파일 경로 | None` — 줄의 꼴은 Claude 의 기록과 같다. `row_names() -> frozenset[sid]` 는 기록이 남은 세션.
  화면이 기대는 줄은 아래 「기록의 줄」에 있다.
- `answer(sid, rid, decision, reason, answers) -> bool` — 참이면 전했고, 거짓이면 기다리는 쪽이 스스로 읽어 간다. 못 전하면 `DriverError`.
  기다리는 쪽이 답을 이미 받은 뒤에는 던지지 않는다 — 던지면 쓰인 승인이 `expired` 로 적힌다.
  `answer` 는 사람이 답할 때만 불린다. 자동 승인(설정 `launch.perm_answer` 가 `auto`)이면 `permask.open_request` 가 행을 처음부터
  `allow` 로 넣고 `answer` 를 부르지 않는다. 그래서 구동기는 요청을 연 직후 그 행의 상태를 읽는다(`permask.get`) — `pending` 이
  아니면 그 상태가 답이다(`allow` 만 승인).
- `models() -> Models`
- `owns(x) -> bool` — sid·id8·sock 어느 것이든 받는다. 끝난 세션도 제 것이면 참이다.

산 행의 약속 셋: `kind` 는 `bg`, `sock` 은 글을 받을 수 있는 동안 있는 파일의 절대경로, `pid`·`proc_start` 는 그 세션 하나를 맡은
프로세스의 것이다(`forcerelay.terminate` 가 그 pid 에 신호를 보낸다 — `live_rows` 가 0 이하와 관제소 자신을 거른다). 턴을 마치고
쉬는 산 세션의 `state` 는 `done` 이 아니다 — 자동 정리(`claude_run.finished`)가 그 글자로 쓸어 간다. 쉬는 세션을 `working` 으로
적으면 산 세션으로 세고 발사 자리 하나를 차지한다.

산 행의 칸에서 부르는 쪽이 기대는 값: `status` 는 `busy`(턴이 도는 중 — 도는 중 화면과 한도 깨우기가 이 글자로 가른다)·`idle`·
`waiting` 이다. 권한 답을 기다리면 `waiting` 이고 `waiting_for` 는 `permission` 으로 시작한다. `status_at`(그 상태가 된 때)과
`started_at` 은 epoch 밀리초이고 `status_at` 은 `stop` 에도 옮겨 간다.

기록의 줄(`transcript.turns`·`now_line`·`block` 이 읽는 것). 모든 줄에 `type`, `uuid`, `timestamp`(`Z` 로 끝나는 UTC)가 있다.
- 받은 글: `type` 이 `user`, `message.content` 는 글, `origin.kind` 는 `human`. `promptId`·`turnPromptId` 는 턴마다 새 값이다 — 같으면 두
  턴이 하나로 묶인다. 관제소가 넣은 글의 머리 줄은 그대로 둔다(그 번호로 「읽음」과 「답함」을 가린다).
- 답: `type` 이 `assistant`, `message` 에 `id`, `model`, `content`(블록 목록), `usage`. 도구를 부르면 `tool_use` 블록이고 그 결과는
  `tool_use_id` 가 같은 `tool_result` 블록을 단 `user` 줄이다 — 결과 줄이 없으면 도는 도구로 보인다.
- 턴의 끝: `type` 이 `system`, `subtype` 이 `turn_duration`, `durationMs`. 턴마다 마지막에 하나를 쓴다. 없으면 다음 글이 올 때 그 턴이
  「턴이 끊겼다」로 서고 보낸 글이 「답함」이 되지 않는다. 권한 답을 기다리는 동안에는 아직 쓰지 않는다.
- 사람이 끊은 턴: 끝 줄 대신 `origin` 없는 `user` 줄이고 글이 `transcript.INTERRUPT_HEAD` 로 시작한다.

모든 세션 id 는 소문자 UUID 이고 여덟 글자 id 는 `sid[:8]` 이다. API 쪽 id 는 관제소가 짓는다(`new_sid`).

싣기: 콘솔에서는 `plugin_registry.load_all` 이 넣고, 콘솔 밖 프로세스(머지 워커·배치·CLI)에서는 `others()` 가 처음 불릴 때
`plugin_registry.load_drivers` 를 한 번 부른다.

`tracker` 처럼 아래층 모듈이 이 모듈을 싣으므로 최상위 import 는 표준 라이브러리와 `claude_run` 뿐이다. 나머지는 함수 안에서 싣는다.
"""
import datetime
import os
import sys
import time
import uuid
from collections import namedtuple

import claude_run

CLAUDE, API = "claude", "api"
NAMES = (CLAUDE, API)
LABELS = {CLAUDE: "Claude", API: "API"}
METHODS = ("start", "send", "resume", "stop", "live", "session_row", "rows", "answer", "models", "owns", "row_names")
Started = namedtuple("Started", "label rc out id8")
Resumed = namedtuple("Resumed", "ok out id8 stray")
Models = namedtuple("Models", "names efforts default")     # default 는 names 가운데 하나

_TABLE = {}                     # 이름 → 구동기 객체. claude 는 담지 않는다
_OWNER = {}                     # 이름 → 넣은 플러그인 — 같은 플러그인을 `load_all` 이 다시 실으면 제 것을 갈아 끼운다
_ready = False                  # 콘솔 밖 싣기를 마쳤나 — 마치기 전에는 다른 스레드가 빈 표를 「없다」로 읽지 않게 기다린다
_busy = False                   # 싣는 중(같은 스레드가 등록 도중 다시 물으면 지금 표를 준다)
_failed = None                  # 싣기가 던진 (시각, 사유) — `RETRY_SEC` 동안은 다시 싣지 않고 이 사유를 낸다
RETRY_SEC = 10
_SAID = set()                   # `say` 가 이미 낸 줄


def say(line):
    """stderr 한 줄 — 같은 글은 프로세스당 한 번만 낸다(화면이 다시 그려질 때마다 쌓이지 않게)."""
    if line not in _SAID:
        _SAID.add(line)
        print(line, file=sys.stderr, flush=True)


class DriverError(Exception):
    """구동기가 일을 못 했다. 글이 곧 사유다."""


class Refused(Exception):
    """띄우거나 이어 띄울 구동기가 없다. 글이 곧 사유다."""


class _LoadError(DriverError, Refused):
    """구동기를 싣는 일 자체가 졌다 — 읽는 쪽(`DriverError`)과 고르는 쪽(`Refused`)이 모두 제 갈래로 받는다."""


class ClaudeDriver:
    """Claude Code 구동기 — 지금 있는 몸통을 부를 때 이름으로 찾는다(시험이 `dispatch._launch_now` 따위를 갈아 끼운다).
    `dispatch.run_claude` 같은 공개 함수로 돌아가지 않는다 — 그쪽이 이 객체를 부른다."""
    NAME = CLAUDE
    FEATURES = frozenset({"swap_model", "rename", "attach"})

    def start(self, prompt, seq, *, cwd="~", model=None, once=False, display="", effort=None, skip_perms=False,
              perm_mode=None):
        import dispatch
        label, rc, out = dispatch._launch_now(prompt=prompt, seq=seq, cwd=cwd, model=model, once=once, display=display,
                                              effort=effort, skip_perms=skip_perms, perm_mode=perm_mode)
        return Started(label, rc, out, claude_run.parse_bg_id(out))

    def send(self, sock, text, *, timeout=None):
        import peersock
        try:
            peersock.post(sock, text, **({} if timeout is None else {"timeout": timeout}))
        except peersock.PeerError as e:
            raise DriverError(str(e)) from e

    def resume(self, sid, prompt, cwd):
        import dispatch
        return Resumed(*dispatch._resume_now(sid, prompt, cwd))

    def stop(self, id8):
        import dispatch
        return dispatch._stop_now(id8)

    def live(self, ended=False):
        """등록부의 산 세션. 끝난 세션은 등록부에 없어 `ended` 여도 더 싣지 않는다 — 그 목록은 `dispatch.agents_all` 이 낸다.
        쉬는 세션(`idle`)도 `working` 이다 — CLI 의 `state` 처럼 산 세션을 `done` 으로 적지 않는다."""
        import sessguard
        return [dict(r, state="blocked" if r["status"] == "waiting" else "working") for r in sessguard._claude_rows()]

    def session_row(self, id8):
        return next((r for r in self.live() if r["bg"] == id8), None)

    def rows(self, sid):
        import transcript
        return transcript._claude_path(sid)

    def row_names(self):
        import transcript
        return transcript._claude_names()

    def answer(self, sid, rid, decision, reason, answers):
        return False            # 권한 훅이 표를 스스로 읽어 간다

    def models(self):
        return Models(claude_run.MODELS, claude_run.EFFORT_LEVELS, claude_run.MODELS[0])

    def owns(self, x):
        return False            # Claude 는 「아무도 제 것이라고 하지 않은 나머지」다


_CLAUDE = ClaudeDriver()


def check(entries):
    """`[(플러그인, 구동기)]` 를 넣지 않고 검사만 한다 — 이름·메서드·겹침이 틀리면 ValueError. 같은 플러그인이 전에 넣은 것은
    겹침이 아니다 — 콘솔에서 `load_all` 보다 먼저 구동기를 물으면 그 플러그인을 두 번 싣는다."""
    seen = set()
    for plugin, obj in entries:
        name = getattr(obj, "NAME", None)
        if name not in NAMES:
            raise ValueError(f"{plugin}: 모르는 구동기 이름: {name!r} — {list(NAMES)}")
        if name == CLAUDE:
            raise ValueError(f"{plugin}: 구동기 {CLAUDE} 는 핵심이 든다")
        missing = [m for m in METHODS if not callable(getattr(obj, m, None))]
        if missing:
            raise ValueError(f"{plugin}: 구동기 {name} 에 메서드가 없다: {missing}")
        if name in seen or (name in _TABLE and _OWNER.get(name) != plugin):
            raise ValueError(f"{plugin}: 구동기 {name} 을 이미 누가 넣었다")
        seen.add(name)


def add(entries):
    entries = list(entries)
    check(entries)
    _TABLE.update({obj.NAME: obj for _plugin, obj in entries})
    _OWNER.update({obj.NAME: plugin for plugin, obj in entries})


def _ensure():
    """콘솔 밖 프로세스면 `DRIVER` 표식이 든 플러그인을 한 번 싣는다. 싣기가 던지면 `_LoadError` 다.

    잠금은 등록부의 것 하나만 쓴다 — 여기 따로 두면 싣는 중에 묻는 스레드와 물어서 싣는 스레드가 서로 기다린다. 플러그인을
    등록하는 도중에 물었으면 그 플러그인의 구동기가 아직 없으므로 마친 것으로 적지 않고, 다음에 물을 때 마저 넣는다."""
    global _ready, _busy
    if _ready:
        return
    _raise_recent()
    try:
        import plugin_registry
        with plugin_registry.LOAD_LOCK:
            if _ready or _busy:
                return
            _raise_recent()             # 기다리는 사이 앞 스레드가 졌다
            _busy = True
            try:
                plugin_registry.load_drivers()
                _ready = not plugin_registry.registering()
            except Exception as e:  # noqa: BLE001 — 잠금을 쥔 채 적어야 기다리던 스레드가 다시 다 싣지 않는다
                raise _note_failed(e) from e
            finally:
                _busy = False
    except _LoadError:
        raise
    except Exception as e:  # noqa: BLE001 — 못 실은 것을 「없다」로 접지 않는다
        raise _note_failed(e) from e


def _note_failed(e):
    global _failed
    _failed = (time.monotonic(), f"구동기 플러그인을 못 실었다 — {type(e).__name__}: {e}")
    return _LoadError(_failed[1])


def drop(plugins):
    """그 플러그인들이 넣은 구동기를 표에서 뺀다 — `plugin_registry.load_all` 이 지게 한 플러그인이 콘솔 밖 길로 먼저 넣은 것."""
    for name, plugin in list(_OWNER.items()):
        if plugin in plugins:
            _TABLE.pop(name, None)
            _OWNER.pop(name, None)


def _raise_recent():
    if _failed and time.monotonic() - _failed[0] < RETRY_SEC:
        raise _LoadError(_failed[1])


def others():
    """claude 밖의 실린 구동기 객체들."""
    _ensure()
    return tuple(_TABLE[n] for n in NAMES if n in _TABLE)


def loaded():
    """실린 구동기 이름. 맨 앞은 늘 claude 다."""
    return (CLAUDE, *(d.NAME for d in others()))


def get(name):
    """이름으로 구동기 객체. 없으면 `Refused` — Claude 로 넘기지 않는다."""
    if name == CLAUDE:
        return _CLAUDE
    _ensure()
    if name in _TABLE:
        return _TABLE[name]
    label = LABELS.get(name)
    if label is None:
        raise Refused(f"구동기 「{name}」 은 모르는 이름이다")
    import plugin_registry
    why = plugin_registry.driver_failures()
    raise Refused(f"구동기 「{label}」 가 실리지 못했다 — {why}" if why else
                  f"구동기 「{label}」 가 없다 — 그것을 넣는 플러그인이 켜져 있지 않다")


def _label(d):
    return f"구동기 「{LABELS[d.NAME]}」"


def owner(x):
    """sid·id8·sock 가운데 하나의 주인 구동기. 아무도 제 것이라고 하지 않으면 None(Claude 몫)이다.
    구동기가 답을 못 하면 `DriverError` 다 — 「모른다」를 Claude 로 접으면 남의 세션에 옛 몸통이 닿는다."""
    if not x:
        return None
    for d in others():
        try:
            mine = d.owns(x)
        except Exception as e:  # noqa: BLE001
            raise DriverError(f"{_label(d)}: 세션 주인을 못 물었다 — {e}") from e
        if mine:
            return d
    return None


def name_of(conn, sid):
    """sid·id8 의 세션을 맡은 구동기 이름 — 화면이 쓴다. 주인(`owner`)이 없으면 발사 원장이 적은 것(플러그인이 빠져도 남는다)이고
    둘 다 없으면 claude 다. 주인을 못 물으면 던지지 않고 사유를 남기고 원장을 본다. 실렸는지는 `missing` 이 답한다."""
    try:
        d = owner(sid)
        if d is not None:
            return d.NAME
    except DriverError as e:
        say(f"[driver] {e} — 발사 원장의 구동기로 그린다")
    import tracker
    return tracker.driver_of_bg(conn, str(sid or "")[:8]) or CLAUDE


def missing(name):
    """그 이름의 구동기가 실려 있지 않나 — 못 실은 것도 참이다."""
    try:
        return name not in loaded()
    except DriverError:
        return name != CLAUDE


# ── Claude 에만 있는 기능 ──────────────
# 세션마다 가리는 것은 그 세션의 구동기를 따르고(`can`·`shows`) 설정을 안 본다 — API 로 돌려도 도는 Claude 세션은 그대로다.
# 관제소 전체에서 가리는 것(계정·한도·Claude 전용 설정 칸)은 설정 「구동기」를 따른다(`uses_claude`).

def can(x, feature):
    """sid·id8 의 세션에 그 기능이 있나 — `swap_model`(뜬 세션의 모델 바꾸기)·`rename`(세션 이름 고치기)·`attach`(터미널에서 붙기).
    주인을 못 물으면 `DriverError` 다."""
    return feature in (owner(x) or _CLAUDE).FEATURES


def shows(x, feature, fallback):
    """화면이 쓰는 `can` — 주인을 못 물으면 사유를 남기고 `fallback` 이다."""
    try:
        return can(x, feature)
    except DriverError as e:
        say(f"[driver] {e} — 「{feature}」 는 {'있는' if fallback else '없는'} 것으로 그린다")
        return fallback


def uses_claude(conn=None):
    """관제소 전체에서 Claude 를 쓰나. 상태 표시줄처럼 자주 묻는 자리가 있어, 구동기 플러그인이 없으면 설정을 읽지 않고 참이다
    (못 실은 것도 참이다 — 있는 것을 감추지 않는다)."""
    try:
        if loaded() == (CLAUDE,):
            return True
    except DriverError:
        return True
    return CLAUDE in enabled(conn)


ENDED_STATES = ("done", "stopped", "working")     # 끝난 행의 `state` — 뜻은 머리말


def _check_pid(d, row, ended):
    pid = row.get("pid")
    if type(pid) is int and pid != os.getpid() and (pid > 0 or (pid == 0 and ended and row.get("state") in ENDED_STATES)):
        return
    raise DriverError(f"{_label(d)}: 세션 {row.get('bg')} 의 pid 가 세션 프로세스가 아니다({pid!r})")


def live_rows(ended=False):
    """claude 밖 구동기의 산 세션(등록부 행 꼴에 `state` 를 더한 것). `ended=True` 면 끝난 세션(pid 0, `state` 는 `ENDED_STATES`)도 싣는다.
    못 읽으면 `DriverError` 다. 산 행의 pid 가 0 이하이거나 이 프로세스면 거절한다 — 받은 쪽이 그 pid 에 신호를 보낸다."""
    out = []
    for d in others():
        try:
            rows = list(d.live(ended=ended))
        except DriverError:
            raise
        except Exception as e:  # noqa: BLE001 — 못 물어본 것을 「없다」로 접지 않는다
            raise DriverError(f"{_label(d)}: 산 세션을 못 읽었다 — {type(e).__name__}: {e}") from e
        for r in rows:
            _check_pid(d, r, ended)
        out += rows
    return out


def agent_row(row):
    """등록부 행 → `claude_run.parse_agents` 행 꼴. 끝난 세션(pid 0)의 `pid` 는 그쪽처럼 빈 글이다."""
    return {"id": row["bg"], "sid": row["sid"], "name": row.get("name") or "",
            "kind": claude_run.BG_KIND if row.get("kind") == "bg" else str(row.get("kind") or ""),
            "cwd": row.get("cwd") or "", "state": row.get("state") or "", "status": row.get("status") or "",
            "pid": str(row.get("pid") or ""), "startedAt": str(row.get("started_at") or "")}


def job_state(id8):
    """claude 밖 구동기 세션의 상태 — Claude 의 잡 `state.json` 에서 읽는 두 칸(`state`, `updatedAt` 은 `Z` 로 끝나는 UTC 글).
    어느 구동기의 것도 아니면 None 이고, 못 물으면 `DriverError` 다."""
    d = owner(id8)
    if d is None:
        return None
    try:
        row = d.session_row(id8)
    except DriverError:
        raise
    except Exception as e:  # noqa: BLE001 — `live_rows` 와 같다
        raise DriverError(f"{_label(d)}: 세션을 못 읽었다 — {type(e).__name__}: {e}") from e
    if row is None:
        return None
    _check_pid(d, row, True)
    at = datetime.datetime.fromtimestamp((row.get("status_at") or 0) / 1000, datetime.timezone.utc)
    return {"state": row.get("state") or "", "updatedAt": at.isoformat(timespec="milliseconds").replace("+00:00", "Z")}


def new_sid():
    """관제소가 짓는 세션 id — 소문자 UUID."""
    return str(uuid.uuid4())


# ── 고르는 규칙 — 설정 「구동기」 둘(`driver.on`·`driver.default`) ──────────────

def _settings(conn, *keys):
    """설정 값들. `conn` 이 None 이면 여기서 열고 닫는다. 못 읽으면 던진다."""
    import defaults
    if conn is not None:
        return [defaults.get(conn, k) for k in keys]
    import tracker
    conn = tracker.connect()
    try:
        return [defaults.get(conn, k) for k in keys]
    finally:
        conn.close()


def enabled(conn=None):
    """설정 `driver.on` 이 켠 구동기 이름 — 실렸는지는 안 본다. 설정을 못 읽으면 실린 것 모두다(읽는 쪽이 세션을 빠뜨리지 않게)."""
    try:
        on, = _settings(conn, "driver.on")
    except Exception:  # noqa: BLE001
        return loaded()
    return NAMES if on == "both" else (on,)


def pick(conn=None):
    """새 세션을 띄울 구동기 이름. 고른 것이 실려 있지 않으면 `Refused` — Claude 로 넘기지 않는다.
    `driver.on` 이 claude 면 무엇이 실렸는지 묻지 않는다 — 깨진 구동기 플러그인이 Claude 발사를 막지 않는다.
    설정을 못 읽으면 실린 것이 claude 하나이고 못 실은 구동기도 없을 때만 claude 이고, 아니면 `Refused` 다."""
    try:
        on, default = _settings(conn, "driver.on", "driver.default")
    except Exception as e:  # noqa: BLE001
        import plugin_registry
        if loaded() == (CLAUDE,) and not plugin_registry.driver_failures():
            return CLAUDE
        raise Refused(f"설정 「구동기」 를 못 읽어 띄우지 않았다 — {e}") from e
    if on == CLAUDE:
        return CLAUDE
    name = default if on == "both" else on
    if name not in loaded():
        raise Refused(f"구동기 「{LABELS[name]}」 가 실리지 않아 띄우지 않았다. 플러그인을 켜거나 설정 「구동기」 를 바꾼다")
    return name


def refusal(conn=None):
    """지금 새 세션을 띄우면 `dispatch.run_claude` 가 낼 구동기의 거절 까닭, 띄울 수 있으면 빈 글 — 쉬는 세션을 멈추고 띄우는 길이
    멈추기 앞에서 묻는다(뒤에서 거절하면 세션만 잃는다)."""
    try:
        name = pick(conn)
        if name != CLAUDE:
            fit(name, None, None)       # 모델 목록을 못 물으면 여기서도 거절이다
    except (DriverError, Refused) as e:
        return str(e)
    return ""


def launches_claude(conn=None):
    """자동 발사를 지금 하면 Claude 로 가나 — 계정 여유 브레이크(`launchgate`)와 폴더 신뢰(`repos.untrusted`)가 묻는다. 설정
    `driver.on` 이 claude 면 무엇이 실렸는지 묻지 않고 참이다(`pick`). 고를 수 없으면(`pick` 이 거절 — API 로 정했는데 플러그인이
    없거나 깨졌다) 거짓이다 — 발사가 제 사유를 말하게 둔다."""
    try:
        return pick(conn) == CLAUDE
    except (DriverError, Refused):
        return False


# ── 모델과 노력 목록 ──────────────
# 받는 값(`model_ok`·`effort_ok`)은 **실린** 구동기 어느 것의 목록에든 있으면 된다 — 옛 이슈의 저장값을 다시 저장할 수 있어야 한다.
# 보기 목록(`model_names`·`effort_names`)은 설정 「구동기」가 **켠** 것만 잇는다. 못 싣거나 목록을 못 내는 구동기는 뺀다 — 깨진 플러그인이
# 화면과 Claude 값 검사를 세우지 않는다(그 구동기의 값을 안 받을 뿐이다).

def _other_models():
    """claude 밖의 실린 구동기마다 (이름, `Models`)."""
    try:
        found = others()
    except DriverError as e:
        say(f"[driver] 구동기를 못 실어 그 모델 목록을 뺀다 — {e}")
        return []
    out = []
    for d in found:
        try:
            out.append((d.NAME, d.models()))
        except Exception as e:  # noqa: BLE001
            say(f"[driver] {_label(d)}: 모델 목록을 못 물어 뺀다 — {e!r}")
    return out


def _ok(field, value):
    if value in getattr(_CLAUDE.models(), field):       # Claude 의 값은 플러그인을 싣지 않고 답한다
        return True
    return any(value in getattr(m, field) for _name, m in _other_models())


def model_ok(value):
    return _ok("names", value)


def effort_ok(value):
    return _ok("efforts", value)


def _listed(field, conn):
    claude = tuple(getattr(_CLAUDE.models(), field))
    found = _other_models()
    if not found:
        return claude
    on = enabled(conn)
    lists = [(CLAUDE, claude)] + [(name, getattr(m, field)) for name, m in found]
    return tuple(dict.fromkeys(v for name, values in lists if name in on for v in values)) or claude


def model_names(conn=None):
    """고르는 칸에 낼 모델 — 켠 구동기들의 목록을 겹침 없이 이은 것(claude 가 앞)."""
    return _listed("names", conn)


def effort_names(conn=None):
    return _listed("efforts", conn)


def _claude_instead(own):
    """Claude 가 안 받는 다른 구동기의 모델 대신 쓸 것 — 설정 `launch.model` 이 Claude 의 것이면 그것, 아니면 Claude 의 기본."""
    try:
        value, = _settings(None, "launch.model")
    except Exception:  # noqa: BLE001
        return own.default
    return value if value in own.names else own.default


def fit(name, model, effort):
    """그 구동기가 받는 (model, effort). 모르는 모델은 기본 모델로, 모르는 노력은 None 으로 — 부르는 쪽의 값은 Claude 의
    목록에서 골라 온다. 목록을 못 물으면 `Refused` 다. claude 는 **다른 구동기의 값**만 갈아 끼우고(API 로 정해 둔 이슈를
    Claude 로 띄운다 — `_claude_instead`), 아무 구동기의 것도 아닌 값은 그대로 둔다(검증은 `claude_run.build_argv`)."""
    if name == CLAUDE:
        own = _CLAUDE.models()
        if model and model not in own.names and model_ok(model):
            model = _claude_instead(own)
        if effort and effort not in own.efforts and effort_ok(effort):
            effort = None
        return model, effort
    d = get(name)
    try:
        m = d.models()
    except Exception as e:  # noqa: BLE001
        raise Refused(f"{_label(d)}: 모델 목록을 못 물었다 — {e}") from e
    return (model if model in m.names else m.default), (effort if effort in m.efforts else None)


def launch_values(model, effort):
    """지금 띄우면 실제로 쓸 (model, effort) — 기본값을 보여 주는 자리가 쓴다. 빈 값과 「-」(지정 안 함)은 구동기가 채우지 않으면 그대로고,
    구동기를 못 고르거나 못 물으면 받은 값 그대로다. 실린 것이 claude 하나면 설정을 읽지 않는다."""
    blank = ("", "-", None)
    try:
        if loaded() == (CLAUDE,):
            return model, effort
        m, e = fit(pick(), None if model in blank else model, None if effort in blank else effort)
    except (DriverError, Refused):
        return model, effort
    return m or model, e or (effort if effort in blank else "")


def for_resume(sid):
    """끝난 세션을 이어 띄울 구동기 이름 — 주인(`owner`), 없으면 발사 원장. 원장이 가리키는 구동기가 실려 있지 않으면
    `Refused`, 주인을 못 물으면 `DriverError` 다. 원장(DB)을 못 읽으면 claude 로 본다."""
    d = owner(sid)
    if d is not None:
        return d.NAME
    try:
        import tracker
        conn = tracker.connect()
        try:
            name = tracker.driver_of_bg(conn, str(sid or "")[:8])
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return CLAUDE
    return get(name).NAME if name else CLAUDE


def visible(conn):
    """설정 「구동기」 카드를 보이나 — 둘이 실렸거나, 하나여도 `driver.on` 이 공장값이 아니면(되돌릴 자리) 선다."""
    return len(loaded()) > 1 or _settings(conn, "driver.on") != [CLAUDE]
