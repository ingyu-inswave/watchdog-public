"""plainoutside — 관제소 밖(터미널이나 `claude agents`)에서 연 세션을 찾고 대화 번호를 준다(이슈 #20544 판 2). 화면에서는 「대화」다.

- 찾기(`found`): 기록 파일의 수정 시각이 `DAYS` 일 안이고 머리에서 읽은 `entrypoint` 가 `cli` 인 세션 가운데 관제소가 모르는 것이다.
  작업 폴더에서 뜬 것, 다른 세션이 띄운 것, 이어달리기, 다른 관제소가 띄운 것, 사람 글이 없는 것, 예비 프로세스는 뺀다. 설정 `chat.outside` 로 거른다.
- 번호 주기(`adopt`): 사람이 행을 눌렀을 때만 부른다. 화면이 보낸 세션 번호를 믿지 않고 같은 규칙을 다시 잰다. 같은 세션은 한 번만이고
  표지는 `plain_chat.nonce = 'out:<세션>'` 이다. 화면이 보내는 열쇠(`plainchat.NONCE_RE`)에는 쌍점이 없어 부딪치지 않는다.
- 목록을 그릴 때마다 불리므로 머리에서 읽은 사실(`_HEADS`)과 마지막 답(`_LAST`)은 프로세스 메모리에 기억한다. 원장에 아무것도 적지 않는다.

`plainlist` 는 이 모듈을 부르는 쪽이라 함수 안에서 싣는다."""
import datetime as dt
import os
import re
import sqlite3
import sys
import tempfile
from typing import NamedTuple

import claude_run
import defaults
import plainchat
import repos
import sessguard
import talk
import tracker
import transcript
import wdhome

OPEN_PATH = plainchat.PATH + "/open"
KEY_HEAD = "out:"                      # 번호를 준 세션의 `plain_chat.nonce` 머리
DAYS = 30
SID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
HEAD_BYTES = 64 * 1024
DEEP_BYTES = 512 * 1024                # 스킬 목록 첨부 한 줄이 64KB 를 넘기도 한다 — 머리에서 사람 글을 못 만났을 때만 여기까지 읽는다
LAST_KEPT = 500
_HEADS_MAX = 8000

# 사람이 대화를 여는 폴더가 아니다 — 세션과 시험이 쓰는 작업 폴더다.
_WORK_IN = ("/.claude/worktrees/", "/.worktrees/")
_RELAY_RE = re.compile(r"\s*(?:이 세션은 bg 세션 \S.*에서 이어달리기로|You were launched by the previous session)")
# 관제소의 발사문 머리(`issues.session_prompt`·`secretary.build_prompt`)와 대화 꼬리. 「관제소 이슈 #12 봐 줘」는 사람 글이라 「 까지 본다.
_LAUNCHED_RE = re.compile(r"\A\s*\[?관제소 이슈 #\d+ (?:「|(?:대화|기록) c)|^" + re.escape(plainchat.TAIL_HEAD) + "$", re.M)
_COMMAND_RE = re.compile(r"<command-name>(.*?)</command-name>(?:\s*<command-args>(.*?)</command-args>)?", re.S)
_NOT_TALK = ("<command-name>", "<local-command", "<bash-", "<task-notification>", transcript.INTERRUPT_HEAD, transcript.PEER_HEAD)


class Out(NamedTuple):
    sid: str
    path: str            # 기록 파일
    cwd: str             # 세션이 시작한 폴더, 모르면 빈 글
    title: str
    text: str            # 사람의 첫 글
    kind: str            # `term`(터미널) · `bg`(백그라운드)
    at: str              # 기록 수정 시각(`plainchat._FMT`)
    live: bool           # 터미널에 켜져 있다
    busy: bool           # 일하는 중이다
    started: str         # 세션이 시작한 때(`plainchat._FMT`)


class _Head(NamedTuple):
    ok: bool             # 대화로 실을 세션인가 — 등록부와 원장은 보지 않은 답이다
    settled: bool        # 기록이 더 자라도 안 바뀌는 답인가
    size: int
    kind: str = ""
    cwd: str = ""
    text: str = ""
    started: str = ""


_HEADS = {}                            # 기록 파일 → `_Head`
_TALKED = set()                        # 사람 글이 있다고 읽은 기록 파일 — 한 번 있으면 안 없어진다
_LAST = {}                             # 기록 파일 → (수정 시각, 마지막 답)


# ── 기록 머리 ───────────────────────────────────────────────────────────────


def _under(path, root):
    root = os.path.abspath(os.path.expanduser(root))
    return path == root or path.startswith(root.rstrip("/") + "/")


def _is_work_dir(cwd):
    """세션이 일하려고 만든 폴더인가. 폴더를 모르면 아니라고 한다."""
    if not cwd:
        return False
    cwd = os.path.normpath(cwd)
    roots = (claude_run.jobs_dir(), "~/.claude/jobs", "/tmp", tempfile.gettempdir(), "~/.cache", wdhome.default_root(), wdhome.root())
    return any(_under(cwd, r) for r in roots) or any(p in cwd + "/" for p in _WORK_IN)


def _human(row):
    """기록 한 줄에서 사람이 쓴 글, 없으면 빈 글. 스킬을 부른 줄은 「/이름 인자」로 읽고, 터미널만의 명령(`/model` 등)과 `!` 명령은 글이 아니다."""
    if row.get("type") != "user" or row.get("isMeta") or row.get("isSidechain") or row.get("isCompactSummary"):
        return ""
    if transcript._kind_of(row) not in ("", "human"):
        return ""
    text = "\n".join(talk.texts(row, keep_lines=True)).strip()
    if text.startswith("<command-message>"):
        m = _COMMAND_RE.search(text)
        return " ".join(x.strip() for x in m.groups() if x and x.strip()) if m else ""
    return "" if text.startswith(_NOT_TALK) else text


def _launched(row):
    """다른 세션이 `claude --bg` 로 띄웠다는 줄인가 — 첫 글에는 사람이 친 글과 같은 표지(`origin.kind=human`)가 붙어 글로는 못 가른다.
    `subprocess`·`fork` 는 뺀다 — 세션이 연 tmux 안에서 사람이 연 터미널과, 사람이 갈라 낸 대화도 그 값을 단다."""
    src = row.get("sessions") if row.get("type") == "derived-from" else None
    return isinstance(src, list) and any(isinstance(x, dict) and x.get("via") == "launch" for x in src)


def _read_head(path, limit):
    """머리 `limit` 바이트 → `(entrypoint, 낱말, 폴더, 사람의 첫 글, 시작한 때)`. 폴더는 `transcript.home_cwd` 와 같은 규칙이다. 다른 세션이
    띄운 것이면 `entrypoint` 자리가 `launch` 다."""
    try:
        with open(path, "rb") as f:
            lines = f.read(limit).split(b"\n")
    except OSError:
        return "", "term", "", "", ""
    slug = os.path.basename(os.path.dirname(path))
    entry = kind = home = first = started = ""
    for line in lines:                                 # 첫 글을 만나면 그만 읽는다 — 그 줄에 나머지가 다 있다
        row = next(iter(transcript._rows((line,))), None)
        if row is None:
            continue
        if _launched(row):
            return "launch", "", "", "", ""
        entry = entry or str(row.get("entrypoint") or "")
        kind = kind or ("bg" if row.get("sessionKind") == "bg" else "")
        cwd = row.get("cwd")
        if isinstance(cwd, str) and cwd:
            first = first or cwd
            if not home and re.sub(r"[^A-Za-z0-9]", "-", cwd) == slug:
                home = cwd
        if not started:
            at = transcript._epoch(row.get("timestamp"))
            started = dt.datetime.fromtimestamp(at).strftime(plainchat._FMT) if at is not None else ""
        if entry and entry != "cli":
            return entry, "", "", "", ""
        text = _human(row)
        if text:
            return entry, kind or "term", home or first, text, started
    return entry, kind or "term", home or first, "", started


def _spoke(line):
    row = next(iter(transcript._rows((line,))), None)
    return row is not None and (row.get("type") == "assistant" or bool(row.get("isCompactSummary")) or bool(_human(row)))


def talked(path):
    """그 기록에 나눈 대화가 있나(이슈 #20729) — 사람이 쓴 글이나 Claude 의 답이 한 줄이라도 있다. 사람 글만 세면 다른 세션의 글로 일한
    세션과 그림만 보낸 세션이 빈 세션이 된다. 못 읽었거나 머리에서 못 찾았는데 뒤가 더 남았으면 있다고 한다 — 없다고 잘못 말하면 사람이
    대화를 빈 세션으로 알고 끈다."""
    if path in _TALKED:
        return True
    try:
        with open(path, "rb") as f:
            head = f.read(DEEP_BYTES + 1)
    except OSError:
        return True
    if len(head) <= DEEP_BYTES and not any(map(_spoke, head.split(b"\n"))):
        return False
    if len(_TALKED) >= _HEADS_MAX:
        _TALKED.clear()
    _TALKED.add(path)
    return True


def _head(path, size):
    hit = _HEADS.get(path)
    if hit is not None and (hit.settled or hit.size == size):
        return hit
    got = _read_head(path, HEAD_BYTES)
    if got[0] == "cli" and not got[3] and size > HEAD_BYTES:
        got = _read_head(path, DEEP_BYTES)
    entry, kind, cwd, text, started = got
    if entry == "cli" and text and not (_is_work_dir(cwd) or _RELAY_RE.match(text) or _LAUNCHED_RE.search(text)):
        head = _Head(True, True, size, kind, cwd, text, started)
    else:
        head = _Head(False, bool(text) or entry not in ("", "cli"), size)
    if len(_HEADS) >= _HEADS_MAX:
        _HEADS.clear()
    _HEADS[path] = head
    return head


# ── 찾기 ────────────────────────────────────────────────────────────────────


def _files():
    """`(sid, 경로, stat)` — 기록 폴더 바로 아래의 세션 기록 전부. 같은 세션이 두 폴더에 있으면 `transcript.path_for` 가 고르는 쪽이다."""
    try:
        dirs = sorted(e.path for e in os.scandir(transcript.projects_root()) if e.is_dir())
    except OSError:
        return
    seen = set()
    for d in dirs:
        try:
            with os.scandir(d) as it:
                for e in it:
                    sid = e.name[:-len(".jsonl")] if e.name.endswith(".jsonl") else ""
                    if not SID_RE.fullmatch(sid) or sid in seen:
                        continue
                    seen.add(sid)
                    try:
                        yield sid, e.path, e.stat()
                    except OSError:                    # 훑는 사이 지워졌다
                        continue
        except OSError:
            continue


def _known(conn):
    """관제소가 아는 세션 → `(세션 번호 집합, bg id 집합)`."""
    sids, bgs = set(), {r[0] for r in conn.execute("SELECT bg_id FROM bg_launch")}
    for sid, bg in conn.execute("SELECT claude_sid, bg_id FROM issue_session"):
        sids.add(sid)
        bgs.add(bg)
    return sids, bgs


def _registry(read):
    """`({sid: 산 행}, 예비 프로세스의 sid 집합)`. 등록부를 못 읽으면 `(None, 빈 집합)` 이다 — 켜져 있는지 모를 뿐 목록은 낸다."""
    import sessionlist                 # 함수 안 — 세션 목록 화면의 재료를 끌고 온다
    live, spare = {}, set()
    try:
        rows = (read or sessguard.registry_rows)()
    except sessguard.RegistryError as e:
        print(f"[plainoutside] 세션 등록부를 못 읽었다: {e}", file=sys.stderr, flush=True)
        return None, spare
    for r in rows:
        if sessionlist._is_spare(r):
            spare.add(r["sid"])
        elif live.get(r["sid"], {}).get("kind") != "interactive":
            live[r["sid"]] = r
    return live, spare


def _rules():
    """이름의 비밀값 규칙 — 행마다 읽지 않게 한 번만 읽는다. 못 읽으면 None 이고 `name_of` 가 다시 읽어 보고 글 없는 이름을 낸다."""
    try:
        return plainchat._rules()
    except Exception:  # noqa: BLE001 — 까닭은 `name_of` 가 적는다
        return None


def _out(sid, path, mtime, head, reg, rules):
    """`started` 로 이름을 짓는다 — 글을 못 싣는 이름에 드는 시각이 볼 때마다 바뀌지 않고, 번호를 줄 때의 이름과도 같다."""
    at = dt.datetime.fromtimestamp(mtime)
    began = min(plainchat._parse(head.started) or at, at)
    return Out(sid, path, head.cwd, plainchat.name_of(head.text, [], began, rules=rules), head.text, head.kind, at.strftime(plainchat._FMT),
               (reg or {}).get("kind") == "interactive", (reg or {}).get("status") == "busy", began.strftime(plainchat._FMT))


def _cut(now):
    return (now or dt.datetime.now()).timestamp() - DAYS * 86400


def found(conn, registry=None, now=None):
    """관제소 밖에서 연 세션 `[Out]` — 기록이 새것부터. 설정이 `off` 면 기록을 읽지 않고 빈 목록이다. `registry` 는 등록부를 읽는 함수
    (기본 `sessguard.registry_rows`)다."""
    mode = defaults.get(conn, "chat.outside")
    if mode == "off":
        return []
    (sids, bgs), cut, rows = _known(conn), _cut(now), []
    for sid, path, st in _files():
        if st.st_mtime < cut or sid in sids or sid[:8] in bgs:
            continue
        head = _head(path, st.st_size)
        if head.ok and (mode != "term" or head.kind == "term"):
            rows.append((st.st_mtime, sid, path, head))
    if not rows:
        return []
    live, spare = _registry(registry)
    rules = _rules()
    rows.sort(key=lambda r: r[:2], reverse=True)
    return [_out(sid, path, mtime, head, (live or {}).get(sid), rules) for mtime, sid, path, head in rows if sid not in spare]


def _one(conn, sid, registry=None, now=None):
    """그 세션 하나를 `found` 와 같은 규칙으로 잰다(설정은 안 본다) → `Out`, 후보가 아니면 None."""
    path = transcript.path_sure(sid)
    known = conn.execute("SELECT EXISTS(SELECT 1 FROM issue_session WHERE claude_sid=? OR bg_id=?) OR EXISTS(SELECT 1 FROM bg_launch"
                         " WHERE bg_id=?)", (sid, sid[:8], sid[:8])).fetchone()[0]
    if not path or known:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    if st.st_mtime < _cut(now):
        return None
    head = _head(path, st.st_size)
    if not head.ok:
        return None
    live, spare = _registry(registry)
    return None if sid in spare else _out(sid, path, st.st_mtime, head, (live or {}).get(sid), _rules())


def last(out):
    """마지막 답의 글(`plainlist._last` 와 같은 자), 없으면 빈 글. 기록 꼬리를 읽으므로 화면에 실을 행에만 부른다."""
    import plainlist
    try:
        mtime = os.stat(out.path).st_mtime_ns
    except OSError:
        return ""
    hit = _LAST.get(out.path)
    if hit is not None and hit[0] == mtime:
        return hit[1]
    text = plainlist._last(transcript.tail_rows(out.path, plainlist.TAIL_BYTES), {"last_at": "", "last_who": "", "last_text": ""})[2]
    while len(_LAST) >= LAST_KEPT:
        _LAST.pop(next(iter(_LAST), None), None)
    _LAST[out.path] = (mtime, text)
    return text


# ── 번호 주기 ───────────────────────────────────────────────────────────────


def _number(conn, sid):
    """그 세션이 이미 붙은 번호, 없으면 None. 커밋 제목으로 우연히 붙은 이슈는 다른 것이 없을 때만이다(`tracker.issues_of_session` 의
    차례에 그것만 더했다)."""
    r = conn.execute("SELECT s.issue_id FROM issue_session s JOIN issue_live t ON t.id=s.issue_id WHERE s.claude_sid=? OR s.bg_id=?"
                     " ORDER BY s.origin='commit', s.attached_at, s.id LIMIT 1", (sid, sid[:8])).fetchone()
    return r[0] if r else None


def can(conn, sid, registry=None, now=None):
    """`adopt` 가 번호를 내줄 세션인가 — 「대화로 열기」를 세우는 자다."""
    return bool(SID_RE.fullmatch(sid or "")) and (_number(conn, sid) is not None or _one(conn, sid, registry, now) is not None)


def adopt(conn, sid, registry=None, now=None):
    """그 세션의 대화 번호 — 이미 있으면 그 번호, 없으면 만들어 붙인다. 실을 수 없는 세션이면 `plainchat.Refused`.

    대화와 세션 행의 `created` 는 둘 다 세션이 시작한 때다. 붙인 때로 두면 누르자마자 목록 맨 위로 뛰고 「앞 대화는 지워졌다」
    (`plainchat.restarted`)로 읽힌다."""
    if not isinstance(sid, str) or not SID_RE.fullmatch(sid):
        raise plainchat.Refused("세션 번호 꼴이 아니다 — 아무것도 만들지 않았다", 400)
    key = KEY_HEAD + sid
    with plainchat._lock("n", key):
        iid = _number(conn, sid)
        if iid is not None:
            return iid
        out = _one(conn, sid, registry, now)
        if out is None:
            raise plainchat.Refused("대화로 열 수 없는 세션이다. 기록이 지워졌거나 관제소나 다른 세션이 일하려고 띄운 것이다", 404)
        repo = repos.dir_scope(conn, out.cwd)
        iid, _new = plainchat.create(conn, out.text, repo=repo if repos.KEY_RE.fullmatch(repo) else repos.NO_REPO, nonce=key,
                                     now=plainchat._parse(out.started), rules=_rules())
        try:
            row = tracker.attach_session(conn, iid, sid[:8], {"sid": sid, "name": plainchat.session_name(out.title), "started": out.started},
                                         origin="attach", pc=sessguard.row_pc(sid))
        except sqlite3.Error:
            conn.rollback()
            tracker.delete(conn, iid)
            raise
        if row is None:
            tracker.delete(conn, iid)
            raise plainchat.Refused("세션을 대화에 붙이지 못했다 — 아무것도 만들지 않았다", 500)
        _fill(conn, iid, out, registry)
        return iid


def _fill(conn, iid, out, registry):
    """목록이 쓰는 값(마지막 답과 턴)을 기록에서 채운다. 열기 전의 일은 본 것이자 알린 것이다 — 누른 사람의 폰을 울리지 않는다."""
    import plainlist
    import plainpush
    try:
        mtime = os.stat(out.path).st_mtime
    except OSError:
        return
    live = _registry(registry)[0]
    reg = (live or {}).get(out.sid)
    tail, row = transcript.tail_rows(out.path, plainlist.TAIL_BYTES), plainchat.get(conn, iid)
    state = {"busy": "working", "waiting": "blocked", "idle": "done"}.get((reg or {}).get("status"), "")
    age = dt.datetime.now().timestamp() - mtime
    turn, turn_at = plainlist._judge(conn, tail, row, plainlist._Live(live is not None, reg is not None, state, age))
    _at, who, text = plainlist._last(tail, row)
    event = plainpush._event({**row, "turn": turn, "turn_at": turn_at})
    # 만들고 붙이는 사이 10초 점검이 세션 없는 묵은 행으로 보고 「못 띄움」을 적었을 수 있다
    plainchat._set(conn, iid, read_at=plainchat._ts(), last_at=out.at, last_who=who, last_text=text, turn=turn, turn_at=turn_at,
                   src_mtime=mtime, pushed_at=event[1] if event else "", fail_kind="", fail_text="")


def handle_open(fields):
    """`POST /talk/open` 의 몸통(토큰은 콘솔이 쟀다) → (code, 답). 칸은 `sid` 하나이고 됐으면 200 `{"ok": true, "id", "loc"}` 다."""
    import sessionchat
    try:
        conn = tracker.connect()
        try:
            iid = adopt(conn, sessionchat._one(fields, "sid"))
        finally:
            conn.close()
    except plainchat.Refused as e:
        return e.code, {"ok": False, "error": str(e)}
    except (sqlite3.Error, OSError) as e:
        return 500, {"ok": False, "error": f"저장소 오류 — {str(e) or e.__class__.__name__}"}
    return 200, {"ok": True, "id": iid, "loc": f"{plainchat.PATH}/{iid}"}
