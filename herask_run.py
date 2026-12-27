"""「여기서 묻기」(이슈 #20628) 돌리기 — 상한을 재고, 배경 스레드에서 `claude` 를 부르고, 받은 줄을 구독하는 쪽마다 흘린다.

부름 하나가 `Run` 하나다. 읽는 쪽이 떠나도 `Run` 은 끝까지 돌아 저장하고, 도는 중에 다시 붙은 쪽은 처음부터 다시 받는다. 끝난 `Run` 은
표에서 빠지고 그 뒤로는 DB 가 답한다. 흐름은 줄마다 JSON 하나이고 꼴은 계획서 「공통 계약」이다. `ask`·`follow` 는 부른 자리에서 준비를
마치고 이터레이터를 돌려주므로, 그 이터레이터를 안 읽거나 읽다 버려도 남는 것이 없다.

세션을 안 받는 관제소 PC 면 `claude` 는 세션 PC 에서 돌고 줄은 창구(`farside` 의 `here`)로 흘러온다. 어느 PC 였는지는 행의 `read["pc"]` 에 남고, 이어 묻기는 그
기록이 있는 그 PC 로만 간다. 다른 PC 로 넘기는 것은 이음이 안 열린 때뿐이다 — 글은 이음이 열린 뒤에 보내므로 그때는 안 물은 것이 확실하다. 도중에 끊기면
다시 묻지 않는다.

원문 읽기(`herask_src`)는 요청 스레드에서만 부른다 — 사외 길의 접두가 스레드에 매여 있다."""
import contextlib
import datetime as dt
import itertools
import json
import os
import re
import selectors
import shlex
import signal
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
import traceback
import uuid

import claude_run
import config
import defaults
import driver
import farside
import herask
import herask_db
import herask_src
import limitcase
import pcpick
import pcs
import tracker
import transcript
import usageprice
import wdhome

CTYPE = "application/x-ndjson; charset=utf-8"
MAX_RUNS = 2
GRACE_S = 2                 # 끊으라고 한 뒤 강제로 끊기까지
FAR_MAX = 4 << 20           # 다른 PC 가 받는 글 하나
LINGER_S = 5                # 답이 끝난 뒤 프로세스가 스스로 끝나기를 기다리는 때
POLL_S = 0.25               # 끊으라는 말과 시한을 살피는 틈
SAVE_S = 0.5                # 도는 중에 받은 데까지 저장하는 틈 — 콘솔이 다시 떠도 그만큼은 남는다
SAVE_BUSY_MS = 50           # 도는 중의 저장이 잠긴 DB 를 기다리는 때 — 넘으면 이번 틈은 거른다
SAVE_TRIES, SAVE_WAIT_S, LAST_BUSY_MS = 3, 1, 5000          # 마지막 저장은 다시 해 본다
RID = r"r[0-9a-f]{24}"      # 브라우저가 물음마다 붙이는 표
ID_RE = re.compile(rf"/here/(\d{{1,9}}|{RID})", re.ASCII)
STOP_RE = re.compile(r"/here/(\d{1,9})/stop", re.ASCII)

_HERE = {"file": "이 글", "docs": "이 글", "talk": "이 대화", "report": "이 리포트"}
_READ = ("face", "name", "here", "part", "items", "missing")
_BUSY = "앞 답이 끝나면 묻는다"
_NO_ANSWER = "답을 받지 못했다"
NO_CLAUDE = "이 관제소는 Claude 를 쓰지 않아(설정 「구동기」) 새로 묻지 못한다"       # 묻기는 아직 Claude 로만 돈다(이슈 #20643)

# 행을 넣고 여기 올리기 전에 다른 요청이 `close_lost` 나 상한을 재면 산 부름이 「끊김」이 되거나 셋이 돈다. 그래서 재고 넣고 올리는 것은
# `_GATE` 안에서 한 번에 한다. 닫을 때는 행을 먼저 닫고 뺀다. 그 사이에 읽는 쪽은 아직 도는 것으로 보고 흐름을 끝까지 받는다.
# `Run.cond` 를 쥔 채 `_GATE` 를 잡지 않는다.
_GATE = threading.RLock()
_RUNS = {}


class _No(Exception):
    """부르지 않고 거절한다 — `fail` 줄 하나로 나간다."""

    def __init__(self, why, text):
        super().__init__(text)
        self.why, self.text = why, text


class _Sent(Exception):
    """같은 표(`rid`)의 물음을 이미 받았다 — 또 부르지 않고 그 묶음에 붙인다."""

    def __init__(self, root):
        super().__init__(root)
        self.root = root


class Run:
    """도는 부름 하나. `why` 는 끊으라고 한 까닭(`stopped`·`cut`·`timeout`)이고 먼저 온 것이 이긴다."""

    def __init__(self, id, row, turn, argv, stdin, resend, effort, resume=False, pcs=None):
        self.id, self.root, self.kind, self.sid = id, row["root"] or id, row["kind"], row["sid"]
        self.face, self.key, self.qkey, self.q = row["face"], row["key"], herask_db.qkey(row["quote"]), row["q"]
        self.turn, self.argv, self.stdin = turn, argv, stdin
        self.resend, self.fixed = resend, {}        # 이어 부르기를 거절당했을 때 원문을 다시 싣는 함수, 그때 바뀐 행의 칸
        self.effort, self.model, self.read = effort, row["model"], row["read"]
        self.resume, self.pcs, self.pc = resume, pcs, ""        # `pcs` 가 None 이면 이 PC 에서 돈다. 아니면 물어볼 PC 의 차례이고 `pc` 는 받은 곳이다
        self.limit = herask.limit_s(self.kind, effort)
        self.deadline = time.monotonic() + self.limit
        self.cond, self.lines, self.over, self.why, self.p = threading.Condition(), [], False, "", None

    def push(self, rows, over=False):
        if rows or over:
            with self.cond:
                self.lines += map(_line, rows)
                self.over = self.over or over
                self.cond.notify_all()

    def signal(self, sig):
        """프로세스 무리 전체에. `p` 는 거두기 직전에 비우므로 남의 번호에 보내는 일이 없다."""
        with self.cond:
            if self.p is not None:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    self.p.signal(sig) if isinstance(self.p, _Far) else os.killpg(self.p.pid, sig)

    def stop(self, why):
        with self.cond:
            if self.over or self.why:
                return False
            self.why = why
            self.signal(signal.SIGTERM)
            return True

    def tail(self, i=0):
        while True:
            with self.cond:
                self.cond.wait_for(lambda: len(self.lines) > i or self.over)
                new, over = self.lines[i:], self.over
            i += len(new)
            yield from new
            if over:
                return


class _Far:
    """다른 PC 에서 도는 `claude` — 이음 하나가 표준 입력이자 출력이다. 쓰는 쪽을 닫으면 그 PC 의 껍데기가 제 무리를 끊는다(`_command`)."""

    def __init__(self, sock):
        self.stdout, self.stdin = sock, sock.dup()

    def signal(self, sig):
        with contextlib.suppress(OSError):          # 저쪽이 먼저 끊었다
            self.stdout.shutdown(socket.SHUT_RDWR if sig == signal.SIGKILL else socket.SHUT_WR)

    def wait(self):
        """거두는 것은 그 PC 다."""


# ── 줄 ────────────────────────────────────────────────────────────────

def _line(row):
    return json.dumps(row, ensure_ascii=False).encode() + b"\n"


def _fail(why, text, until=""):
    return {"t": "fail", "why": why, "text": text, "until": until}


def _turn(row):
    return {"id": row["id"], "kind": row["kind"], "q": row["q"], **{k: row[k] or "" for k in "mhxw"}, "none": bool(row["none"]),
            "state": row["state"], "src": row["src"], "at": row["at"], "why": row["why"] or ""}


def _public(read, **kw):
    return {k: read.get(k) for k in _READ} | kw


def _read_of(conn, model, *, face, name, here, part, items, missing):
    tail = [["간 곳", f"답만 하는 {model} 한 번. 일하는 세션에는 아무것도 안 갔다"],
            ["남는 것", f"이 문답은 지난 물음에 {defaults.get(conn, 'here.keep')}일 남는다"]]
    return {"face": face, "name": name, "here": here, "part": part, "items": [*items, *tail], "missing": missing}


# ── 묻기 ──────────────────────────────────────────────────────────────

def ask(body, *, now=None):
    """`POST /here/ask` 의 답 흐름. 준비(원문 읽기, 상한, 행 넣기, 띄우기)는 돌려주기 전에 끝난다."""
    return _guarded(lambda conn: _ask(conn, _checked(body), now or dt.datetime.now()))


def follow(ref, url=""):
    """`GET /here/<번호나 표>` 의 흐름 — 그 물음이 든 묶음 전체, 도는 물음이 있으면 이어서 그 줄. `url` 은 지금 읽는 화면이다. 그 글에서 물은 것이면
    `from` 이 비고, 다른 글이거나 `url` 이 없으면 물은 글의 이름이다."""
    def go(conn):
        if re.fullmatch(RID, str(ref)):
            row, none = herask_db.by_rid(conn, ref), "물음이 콘솔에 닿지 않았다"
        else:
            row, none = herask_db.get(conn, int(ref)), "지워진 문답이다"
        if row is None:
            raise _No("gone", none)
        return _thread(conn, row["root"], here=url)
    return _guarded(go)


def _guarded(fn):
    try:
        with contextlib.closing(tracker.connect()) as conn:
            return fn(conn)
    except _No as e:
        bad = _fail(e.why, e.text)
    except herask_src.SrcError as e:
        bad = _fail(e.why if e.why in ("gone", "binary") else "error", e.text)
    except Exception as e:  # noqa: BLE001 — 흐름을 읽는 쪽에는 늘 끝 줄이 간다
        traceback.print_exc()
        bad = _fail("error", f"묻지 못했다: {e.__class__.__name__}")
    return iter([_line(bad)])


def _checked(body):
    """몸 → 다듬은 dict. 브라우저가 이미 막는 것이라 여기서는 자르지 않고 거절한다(앞뒤 글만 자른다)."""
    a = {k: body.get(k) for k in ("url", "quote", "before", "after", "q", "web", "rid")}
    if any(v is not None and not isinstance(v, str) for v in a.values()) or not a["url"]:
        raise _No("error", "물음의 꼴이 아니다")
    a = {k: herask.whole(v or "") for k, v in a.items()}
    a["quote"], a["q"], a["web"] = a["quote"].strip(), a["q"].strip(), " ".join(a["web"].split())
    a["before"], a["after"] = a["before"][-herask.MAX_SIDE:], a["after"][:herask.MAX_SIDE]
    a["root"], a["again"] = body.get("root"), bool(body.get("again"))
    if (a["root"] is not None and type(a["root"]) is not int) or (a["rid"] and not re.fullmatch(RID, a["rid"])):
        raise _No("error", "물음의 꼴이 아니다")
    for k, most, name in (("quote", herask.MAX_QUOTE, "고른 글은"), ("q", herask.MAX_Q, "물음은"), ("web", herask.MAX_WEB, "검색어는")):
        if len(a[k]) > most:
            raise _No("error", f"{name} {most:,}자까지다")
    if a["web"] and a["root"] is None:
        raise _No("error", "웹에서 찾기는 받은 답에서만 한다")
    if not a["web"] and not a["q"] and (a["root"] is not None or not a["quote"]):
        raise _No("error", "물을 말이 없다")
    return a


def _ask(conn, a, now):
    try:
        if a["web"]:
            return _web(conn, a, now)
        return _fresh(conn, a, now) if a["root"] is None else _more(conn, a, now)
    except _Sent as e:
        return _thread(conn, e.root, here=a["url"])


def _once(conn, a):
    """같은 표를 이미 받았으면 거기 붙인다. 행을 넣는 `_GATE` 안에서 잰다."""
    row = herask_db.by_rid(conn, a["rid"])
    if row:
        raise _Sent(row["root"])


def _scope(conn):
    return "full" if defaults.get(conn, "here.scope") == "all" else "near"


def _load(conn, a):
    return herask_src.load(conn, a["url"], a["quote"], a["before"], a["after"], scope=_scope(conn))


def _fresh(conn, a, now):
    face, _key, keys, _label = herask_src.identity(conn, a["url"])
    q = a["q"] or (herask.Q_LONG if len(a["quote"]) > herask.LONG else herask.Q_WORD)

    def kept():
        """같은 물음이 돌고 있거나 받아 둔 답이 있으면 그 묶음 번호."""
        _once(conn, a)
        if a["again"]:
            return None
        for run in _RUNS.values():
            if (run.id == run.root and not run.why and run.face == face and run.key in keys and run.q == q
                    and run.qkey == herask_db.qkey(a["quote"])):
                return run.root
        # 물음을 적었으면 그 물음의 답만, 안 적었으면 그 말의 다른 물음도 받아 둔 답이다
        return herask_db.find_same(conn, face, keys, a["quote"], q) or (
            None if a["q"] else herask_db.find_same(conn, face, keys, a["quote"]))

    with _GATE:
        root = kept()
    if root:
        return _thread(conn, root, a=a)
    src = _load(conn, a)
    model = defaults.get_or_factory("here.model", conn)
    read = _read_of(conn, model, face=src.face, name=src.name, here=src.here, part=src.part, items=src.items, missing=src.missing)
    with _GATE:
        root = kept()           # 원문을 읽는 사이에 같은 것을 또 눌렀다
        if root is None:
            return _launch(conn, now, rid=a["rid"], root=None, kind="ask", src=src, quote=a["quote"], q=q, model=model, read=read,
                           sides=(a["before"], a["after"]), stdin=herask.ask_prompt(src, a["quote"], q))
    return _thread(conn, root, a=a)


def _rows_of(conn, a):
    """이어 물을 묶음의 행들. 그 묶음에 도는 것이 있으면 거절한다."""
    _once(conn, a)
    root = a["root"]
    rows = herask_db.thread(conn, root)
    if not rows or rows[0]["id"] != root:
        raise _No("gone", "이어 물을 문답이 지워졌다")
    if any(r.root == root for r in _RUNS.values()):
        raise _No("error", _BUSY)
    return rows


def _more(conn, a, now):
    root = a["root"]

    def ready():
        with _GATE:
            rows = _rows_of(conn, a)
            if herask_db.more_count(conn, root) >= herask.MAX_MORE:
                raise _No("error", "이어 묻기는 세 번까지다")
            return rows

    rows = ready()
    first, asks = rows[0], [r for r in rows if r["kind"] == "ask"]
    resend = None
    old, pc = _old(conn, asks)
    if old:
        # 잇는 세션은 묻던 모델 그대로 부른다 — 바꾸면 앞에서 읽은 글을 캐시로 못 쓴다
        src, model, sid, stdin = first, old["model"], old["sid"], herask.more_prompt(a["q"])
        read = _public(first["read"])

        def resend(conn):
            return _again(conn, first, asks, a["q"])
    else:
        sid, (src, model, read, stdin) = None, _again(conn, first, asks, a["q"])
    with _GATE:
        ready()
        return _launch(conn, now, rid=a["rid"], root=root, kind="ask", src=src, quote=first["quote"], q=a["q"], model=model, read=read,
                       sid=sid, stdin=stdin, resend=resend, pc=pc)


def _old(conn, asks):
    """→ (이을 세션의 행, 그 세션이 있는 PC(이 PC 면 빈 글)), 없으면 (None, "") — 원문부터 다시 싣는다. 세션을 안 받는 관제소 PC 의 기록은 잇지 않는다. 행에 적힌 PC 의
    이름은 지금의 등록 표로 읽는다: 관제소가 그 PC 로 돌아왔으면 이 PC 이고, 표에 없거나 세션을 더 안 받는 PC 는 돌아오지 않는다. 닿지 않을 뿐인 PC 는 그대로 답한다."""
    here = pcpick.short_pcs(conn) is None
    table = {r["name"]: r for r in pcs.rows(conn)} if any(r["read"].get("pc") for r in asks) else {}
    for r in reversed(asks):
        pc = r["read"].get("pc") or ""
        row = table.get(pc)
        if row and row["ssh"] == "local":
            pc = ""
        if (row is not None and row["jobs"] == "session") if pc else (here and _kept(r["sid"])):
            return r, pc
        if r["read"].get("pc") and _said(r):        # 앞의 세션을 이으면 이 답을 모른다
            break
    return None, ""


def _kept(sid):
    return os.path.isfile(os.path.join(herask_db.transcript_dir(), sid + ".jsonl"))


def _again(conn, first, asks, q):
    """이을 세션이 없을 때 — 처음 물은 글과 앞 문답을 다시 싣는다 → (원문, 모델, 읽은것, 물음). 돌리는 스레드에서도 부른다. 저장한 주소에는
    접두가 없어 원문 읽기가 스레드를 타지 않는다."""
    sides = first["read"].get("sides") or ("", "")
    src = _load(conn, {"url": first["url"], "quote": first["quote"], "before": sides[0], "after": sides[1]})
    model = defaults.get_or_factory("here.model", conn)
    said = [(r["q"], _said(r)) for r in asks if _said(r)]
    read = _read_of(conn, model, face=src.face, name=src.name, here=src.here, part=src.part, items=src.items, missing=src.missing)
    return src, model, read, herask.ask_prompt(src, first["quote"], q, history=said)


def _said(row):
    return "\n".join(mark + row[k] for mark, k in (("[뜻] ", "m"), ("[여기서] ", "h"), ("", "x")) if row[k])


def _web(conn, a, now):
    if defaults.get(conn, "here.web") == "off":
        raise _No("error", "웹에서 찾아보기를 꺼 두었다")
    model = defaults.get_or_factory("here.model", conn)
    with _GATE:
        first = _rows_of(conn, a)[0]
        read = _read_of(conn, model, face=first["face"], name="검색어만", here=_HERE.get(first["face"], ""), part=False, missing=False,
                        items=[["검색어", a["web"]], ["안 보낸 것", "읽던 글, 고른 자리, 앞 답"]])
        return _launch(conn, now, rid=a["rid"], root=first["id"], kind="web", src=first, quote=first["quote"], q=a["web"], model=model,
                       read=read, stdin=herask.web_prompt(a["web"]))


def _launch(conn, now, *, rid, root, kind, src, quote, q, model, read, stdin, sid=None, sides=None, resend=None, pc=""):
    """상한을 재고 행을 넣고 띄운다. `_GATE` 안에서 부른다. `src` 는 원문(`herask_src.Src`)이거나 묶음의 첫 행이다. `sid` 를 주면 그 세션을 잇고,
    `pc` 는 그 세션이 있는 PC 다(이 PC 면 빈 글)."""
    if driver.CLAUDE not in driver.enabled(conn):       # `uses_claude` 는 구동기 플러그인이 안 실리면 설정이 API 여도 참이다
        raise _No("error", NO_CLAUDE)
    if herask_db.over_cap(conn, now):
        raise _No("cap", f"오늘 물을 몫({herask_db.DAY_CALLS}번 또는 {herask_db.DAY_USD:g}달러)을 다 썼다. 내일 0시에 다시 열린다")
    far = None if sid and not pc else ([pc], "") if pc else pcpick.short_pcs(conn)
    if far and not far[0]:
        raise _No("error", far[1])
    src = src if isinstance(src, dict) else {**src._asdict(), "src_hash": src.hash}
    repo = herask_src.repo_of(conn, src["url"])         # 행을 넣고 `_RUNS` 에 올리기 전에 — 여기서 지면 끝나지 않는 부름이 남는다
    resume, sid, stdin = sid is not None, sid or str(uuid.uuid4()), stdin.encode("utf-8", "replace")
    effort = defaults.get_or_factory("here.effort", conn)
    argv = _command(herask.build_argv(model, sid=sid, resume=resume, web=kind == "web", effort=effort), len(stdin))
    live = [r for r in _RUNS.values() if not r.why]
    if len(live) >= MAX_RUNS:
        min(live, key=lambda r: r.id).stop("cut")
    # 앞뒤 글(`sides`)은 고른 자리를 다시 찾을 때 쓴다 — 같은 말이 여러 번 나오는 글에서 다른 자리를 짚지 않게
    row = {"root": root, "kind": kind, "quote": quote, "q": q, "model": model, "sid": sid, "rid": rid,
           "read": {**read, "sides": sides} if sides else read,
           **{k: src[k] for k in ("face", "key", "url", "label", "src_hash", "part")}}
    id = herask_db.add(conn, **row)
    turn = _turn(herask_db.get(conn, id))
    run = _RUNS[id] = Run(id, row, turn, argv, stdin, resend, effort, resume, far and far[0])
    run.push([{"t": "begin", "id": id, "root": run.root, "turn": turn, "read": _public(read), "wait": herask.wait_ms(kind, effort),
               "repo": repo}])
    try:
        herask_db.sweep(conn, now)
    except Exception:  # noqa: BLE001 — 치우기가 져도 묻기는 간다
        traceback.print_exc()
    try:
        threading.Thread(target=_work, args=(run,), name=f"here-{id}", daemon=True).start()
    except RuntimeError as e:
        _close(run, herask.Reader(), str(e))
    return run.tail()


# ── 다시 열기 ─────────────────────────────────────────────────────────

def _thread(conn, root, *, a=None, here=""):
    """`thread` 한 줄, 도는 물음이 있으면 이어서 그 줄들(`begin` 은 뺀다 — `turns` 에 그 물음이 `run` 으로 들어 있다). `a` 는 같은 말을 다시 물은 몸이다."""
    with _GATE:
        herask_db.close_lost(conn, list(_RUNS))
        rows = herask_db.thread(conn, root)
        run = next((r for r in _RUNS.values() if r.root == root), None)
    if not rows:
        raise _No("gone", "지워진 문답이다")
    first, sides = rows[0], rows[0]["read"].get("sides") or ("", "")
    old, missing = (False, bool(first["read"].get("missing"))) if run and run.id == root else _changed(conn, first, a)
    head = {"t": "thread", "root": root, "quote": first["quote"], "at": first["at"], "old": old,
            "from": "" if a or _same_text(conn, first, here) else first["label"],
            "url": first["url"], "near": sides,         # 첫 물음을 그 글의 그 자리로 다시 물을 것
            "repo": herask_src.repo_of(conn, first["url"]),         # 새 대화로 옮길 때 고를 폴더 — 지금 화면이 아니라 물은 글의 저장소다
            # 저장된 토막은 이어질 줄과 겹친다 — 도는 물음은 빈 채로 주고 처음부터 흘린다
            "turns": [run.turn if run and r["id"] == run.id else _turn(r) for r in _shown(rows)],
            "read": _public(first["read"], missing=missing)}
    if run:
        head["wait"] = herask.wait_ms(run.kind, run.effort)
    return itertools.chain([_line(head)], run.tail(1) if run else ())


def _shown(rows):
    """화면에 보일 물음들. 다시 물은 끊긴 물음과, 한 글자도 받기 전에 그만둔 물음은 뺀다. 첫 물음은 묶음의 머리라 늘 있다."""
    last = {(r["kind"], r["q"]): r["id"] for r in rows}
    return [r for r in rows if r["id"] == r["root"] or r["state"] in ("done", "run")
            or (r["id"] == last[r["kind"], r["q"]] and (r["state"] != "stopped" or any(r[k] for k in "mhxw")))]


def _same_text(conn, first, url):
    if not url:
        return False
    try:
        face, _key, keys, _label = herask_src.identity(conn, url)
    except herask_src.SrcError:
        return False
    return face == first["face"] and first["key"] in keys


def _changed(conn, first, a):
    """(물은 뒤 글이 바뀌었나, 고른 글이 지금 원문에 없나). 원문이 없어졌으면 바뀐 것이 아니라 없는 것이다."""
    sides = first["read"].get("sides") or ("", "")
    a = a or {"url": first["url"], "quote": first["quote"], "before": sides[0], "after": sides[1]}
    try:
        src = _load(conn, a)
    except herask_src.SrcError:
        return False, True
    return src.hash != first["src_hash"], src.missing


def stop(id):
    """그 물음을 끊으라고 한다. 도는 것이 아니면 False. 끝 줄은 흐름으로 간다."""
    run = _RUNS.get(id)
    return run is not None and run.stop("stopped")


def listing(url):
    """`GET /here/list` — 이 글에서 물은 것과 다른 글에서 물은 것. 묻는 화면이 아니면 `face` 가 비고 모두 다른 글이다."""
    with contextlib.closing(tracker.connect()) as conn:
        try:
            face, _key, keys, _label = herask_src.identity(conn, url)
        except herask_src.SrcError:
            face, keys = "", []
        with _GATE:
            herask_db.close_lost(conn, list(_RUNS))
        mine, other = herask_db.recent(conn, face, keys)
        return {"face": face, "here": _HERE.get(face, ""), "mine": mine, "other": other}


def names():
    with contextlib.closing(tracker.connect()) as conn:
        return {"names": herask_src.names(conn)}


# ── 돌리기 ────────────────────────────────────────────────────────────

def _command(argv, size):
    """`build_argv` 의 원격 한 줄을 빈 폴더에서 돌고 줄이 끊기면 스스로 죽는 셸로 감싼다.

    ssh 를 죽여도 원격 명령은 계속 돌고, 로컬 길도 콘솔 유닛과 떨어진 scope 에서 돌아 콘솔이 죽어도 남는다. 그래서 물음(`size` 바이트) 뒤에도
    입력을 열어 두고, 그것이 닫히면(끊김, 콘솔 종료) 껍데기가 제 프로세스 무리를 끊는다. sshd 와 `_drive` 가 둘 다 새 세션으로 띄우므로
    무리에는 이 부름뿐이다."""
    where = shlex.quote(wdhome.path("herask"))
    script = f"""mkdir -p {where} && cd {where} || exit 97
exec 3<&0
{argv[-1]} < <(exec 2>/dev/null; trap "" TERM; head -c {size} <&3; exec >&-; read -r _ <&3; kill -TERM 0; sleep {GRACE_S}; kill -KILL 0) 3<&-
rc=$?
kill -KILL $! 2>/dev/null
exit $rc"""
    return [*argv[:-1], f"exec bash -c {shlex.quote(script)}"]


def _env():
    """관제소 자리와 토큰을 가리키는 `WATCHDOG_*` 는 물려주지 않는다(`askdraft._child_env` 와 같다)."""
    return {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}


def _work(run):
    reader, err = herask.Reader(web=run.kind == "web"), ""
    try:
        with contextlib.closing(tracker.connect()) as conn:
            conn.execute(f"PRAGMA busy_timeout={SAVE_BUSY_MS}")
            err = _drive(run, reader, conn)
            if run.resend and _refused(run, reader):
                # 기록 파일은 있는데 CLI 가 못 이었다. 여기서 안 돌아가면 이 묶음은 다음에도 같은 데서 진다
                reader = herask.Reader()
                src, model, read, prompt = run.resend(conn)
                run.sid, run.stdin = str(uuid.uuid4()), prompt.encode("utf-8", "replace")
                run.model, run.resume, run.read = model, False, read
                run.argv = _command(herask.build_argv(model, sid=run.sid, effort=run.effort), len(run.stdin))
                run.fixed = {"sid": run.sid, "model": model, "read": read, "src_hash": src.hash, "part": src.part}
                err = _drive(run, reader, conn)
    except (herask_src.SrcError, _No) as e:
        err = e.text
    except Exception as e:  # noqa: BLE001 — 무엇이 져도 행과 흐름은 닫는다
        traceback.print_exc()
        err = f"{e.__class__.__name__}: {e}"
    _close(run, reader, err)


def _refused(run, reader):
    """답 한 글자 없이 오류로 끝났나. 한도와 끊기는 다시 불러도 같으니 빼고, 다른 PC 와 이어진 것이 끊겼으면 됐는지 몰라 뺀다."""
    return not run.why and not (run.pc and reader.far is None) and not reader.limited and (bool(reader.error) or not reader.done) and not any(_parts(reader).values())


def _drive(run, reader, conn):
    """띄워서 끝까지 읽는다 → 표준 오류의 마지막 줄."""
    if wdhome.in_pytest() and claude_run.CLAUDE_BIN == config.CLAUDE_BIN:
        raise RuntimeError("시험이 진짜 claude 를 부르려 했다")
    if run.pcs is not None:
        return _drive_far(run, reader, conn)
    with tempfile.TemporaryFile() as errs:
        with run.cond:
            if run.why:
                return ""
            p = run.p = subprocess.Popen(run.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errs, env=_env(),
                                         start_new_session=True, bufsize=0)
        try:
            _pump(run, p, reader, conn)
        finally:
            with run.cond:
                run.signal(signal.SIGKILL)          # 아직 거두지 않아 무리 번호가 남의 것이 아니다
                run.p = None
            p.stdin.close()
            p.stdout.close()
            p.wait()
        errs.seek(0)
        lines = errs.read()[-2000:].decode("utf-8", "replace").strip().splitlines()
        return lines[-1] if lines else ""


def _drive_far(run, reader, conn):
    """`_drive` 의 다른 PC 판 → 그 PC 가 말한 표준 오류의 마지막 줄. 어느 PC 도 안 받았으면 `_No`, 그 PC 에 이을 기록이 없으면 아무것도 안 하고 돌아온다 —
    `_refused` 가 원문을 다시 싣게 한다."""
    args = {"what": run.kind, "model": run.model, "effort": run.effort, "sid": run.sid, "resume": run.resume, "size": len(run.stdin)}
    sock = why = None
    run.pc = ""
    for pc in run.pcs:
        if run.why:
            return ""
        try:
            sock = farside.stream(pc, "here", args)
        except farside.Gone:
            return ""
        except farside.Trouble as e:
            why = f"{pc}: {e.why}"
            continue
        run.pc = pc
        break
    if sock is None:
        raise _No("error", f"앞 답을 낸 PC 에서만 이어 물을 수 있어 이어 묻지 못한다({why}). 새로 물으면 다른 PC 가 답한다" if run.resume else why)
    run.fixed["read"] = {**run.read, "pc": run.pc}
    p = _Far(sock)
    try:
        with run.cond:
            if run.why:
                return ""
            run.p = p
        _pump(run, p, reader, conn)
    finally:
        with run.cond:
            p.signal(signal.SIGKILL)
            run.p = None
        p.stdin.close()
        p.stdout.close()
    if reader.far is None and not run.why:
        return f"{run.pc} 와 이어진 것이 도중에 끊겼다"
    return reader.far[1] if reader.far else ""


def far_check(a):
    """창구의 `here` 가 받은 값(`farside.VERBS`) — 인자는 이 PC 가 짓는다."""
    ok = (a["what"] in ("ask", "web") and isinstance(a["model"], str) and isinstance(a["effort"], str) and type(a["resume"]) is bool
          and type(a["size"]) is int and 0 < a["size"] <= FAR_MAX)
    try:
        herask.build_argv(a["model"], sid=a["sid"], effort=a["effort"])
    except ValueError:
        ok = False
    if not ok:
        raise farside.Refused("here 의 값이 다르다")
    return a


def far_body(a, conn):
    """이 PC 에서 `claude` 하나를 이음에 물려 돌린다(작업자의 창구 서버가 부른다). 이음이 닫히면 `_command` 의 껍데기가 무리를 끊고, 시한을 넘겨도 부르는 쪽이 안
    끊으면 `farside._watch` 가 끊는다."""
    if wdhome.in_pytest() and claude_run.CLAUDE_BIN == config.CLAUDE_BIN:
        raise RuntimeError("시험이 진짜 claude 를 부르려 했다")
    if a["resume"] and not _kept(a["sid"]):
        raise farside.Gone("이어 물을 기록이 이 PC 에 없다")
    argv = _command(herask.build_argv(a["model"], sid=a["sid"], resume=a["resume"], web=a["what"] == "web", effort=a["effort"]), a["size"])
    sec = herask.limit_s(a["what"], a["effort"]) + herask.WAIT_SPARE_S
    with tempfile.TemporaryFile() as errs:
        conn.start()
        # 겹(`SHLVL`)을 안 밝히면 bash 가 표준 입력이 소켓인 것을 보고 `~/.bashrc` 를 읽는다
        p = subprocess.Popen(argv, stdin=conn.sock, stdout=conn.sock, stderr=errs, env={"SHLVL": "1", **_env()}, start_new_session=True)
        rc = farside._watch(p, conn.sock, lambda: conn.log(f"here 의 부름이 {sec}초를 넘겨 끝낸다"), sec)
        errs.seek(0)
        lines = errs.read()[-2000:].decode("utf-8", "replace").strip().splitlines()
    with contextlib.suppress(OSError):              # 부르는 쪽이 이미 떠났다
        conn.sock.settimeout(farside.SEND_SEC)
        conn.sock.sendall(b"\n" + _line({"type": herask.FAR_END, "rc": rc, "err": lines[-1] if lines else ""}))


def _pump(run, p, reader, conn):
    """물음을 넣고 답 줄을 읽어 흘린다. 시한과 끊기도 이 고리 하나가 본다."""
    todo, buf, kill_at, killed, saved_at, saved = memoryview(run.stdin), b"", None, False, 0, None
    for f in (p.stdin, p.stdout):
        os.set_blocking(f.fileno(), False)
    with selectors.DefaultSelector() as sel:
        sel.register(p.stdout, selectors.EVENT_READ)
        sel.register(p.stdin, selectors.EVENT_WRITE)
        while True:
            now = time.monotonic()
            if now >= run.deadline and not reader.done:
                run.stop("timeout")
            if kill_at is None and (run.why or reader.done):
                kill_at = now + (GRACE_S if run.why else LINGER_S)
            if kill_at is not None and now >= kill_at:
                if killed:
                    return                          # 무리 밖으로 나간 것이 출력을 쥐고 있다
                run.signal(signal.SIGKILL)
                killed, kill_at = True, now + GRACE_S
            for key, _ in sel.select(POLL_S):
                if key.fileobj is p.stdin:
                    try:
                        todo = todo[os.write(p.stdin.fileno(), todo[:65536]):]
                    except BlockingIOError:
                        continue
                    except (BrokenPipeError, ConnectionResetError):
                        todo = todo[:0]
                    if not todo:
                        sel.unregister(p.stdin)     # 닫지 않는다 — 닫힘은 끊으라는 뜻이다(`_command`)
                    continue
                try:
                    got = os.read(p.stdout.fileno(), 65536)
                except BlockingIOError:
                    continue
                except ConnectionResetError:        # 다른 PC 와 이어진 것이 끊겼다
                    got = b""
                *lines, buf = (buf + got).split(b"\n") if got else (buf, b"")
                for raw in lines:
                    run.push(reader.line(raw))
                if not got:
                    return
            now = time.monotonic()
            if now - saved_at < SAVE_S:
                continue
            got = {**_parts(reader), "est_usd": _estimate(reader)}
            if got != saved and any(got.values()):
                saved_at = now
                try:
                    herask_db.update(conn, run.id, **got)
                    saved = got
                except sqlite3.Error:               # 잠긴 DB 때문에 오던 답을 세우지 않는다. 다음 틈이나 끝에서 저장한다
                    conn.rollback()


def _parts(reader):
    p = reader.parts
    return {"m": p.m, "h": p.h, "x": p.x, "w": p.w, "none": p.none}


def _estimate(reader):
    """CLI 가 값을 못 알린 부름의 어림값(달러). 요청 머리의 토큰으로 세므로 끊길 때까지 쓴 출력은 거의 안 든다. 모르는 모델이거나
    단가를 못 읽으면 0 이다 — 어림 때문에 답을 버리지 않는다."""
    try:
        return _priced(reader.usages if reader.cost is None else ())
    except Exception:  # noqa: BLE001
        return 0.0


def _priced(usages):
    usd = 0.0
    for model, use in usages:
        def n(v):
            return v if isinstance(v, int) else 0
        made = use.get("cache_creation") if isinstance(use.get("cache_creation"), dict) else {}
        inp, cr, hour = n(use.get("input_tokens")), n(use.get("cache_read_input_tokens")), n(made.get("ephemeral_1h_input_tokens"))
        five = max(0, n(use.get("cache_creation_input_tokens")) - hour)
        usd += sum(usageprice.parts(model, tracker.today_str(), inp, five, hour, cr, n(use.get("output_tokens")),
                                    over100k=inp + five + hour + cr > 100_000, fast=use.get("speed") == "fast") or ())
    return usd


def _cost(conn, run, reader):
    """이번 부름의 값. CLI 는 세션 누적값을 알리므로 앞서 알린 만큼 뺀다. 끊긴 물음 뒤에 이으면 그 몫이 누적에 드는지는 CLI 가 정하고 여기서는
    모른다 — 들었으면 하루 몫에 어림값과 겹쳐 세는데, 몫을 넘기는 것보다 낫다. 앞의 합보다 작으면 CLI 가 처음부터 다시 센 것이다."""
    if reader.cost is None:
        return 0.0
    before = herask_db.spent(conn, run.root, run.sid)
    return reader.cost - before if reader.cost >= before else reader.cost


def _verdict(run, reader, err):
    """(상태, 까닭, 사람이 읽을 글, 풀리는 때)."""
    got = _parts(reader)
    text = any(got[k] for k in "mhxw")
    if reader.done and not reader.error:
        return ("done", "", "", "") if text or got["none"] else ("fail", "error", "빈 답이 왔다", "")
    if run.why in ("stopped", "cut"):
        return run.why, "", "", ""
    if run.why == "timeout":
        return ("cut", "timeout", "", "") if text else ("fail", "timeout", f"{run.limit}초 안에 답이 오지 않았다", "")
    if reader.limited:
        at = limitcase.resets_epoch(transcript.LIMIT_RE.match(reader.error.strip())[2], time.time())
        if at is None:
            return "fail", "limit", "계정 한도에 닿았다", ""
        return ("fail", "limit", f"계정 한도에 닿았다. {limitcase.when_text(at, time.time())}에 풀린다",
                dt.datetime.fromtimestamp(at).strftime("%H:%M"))
    if text:
        return "cut", "error", "", ""
    said = " ".join((reader.error or err).split())[:200]
    return "fail", "error", f"{_NO_ANSWER}: {said}" if said else _NO_ANSWER, ""


def _close(run, reader, err):
    """행을 닫고 표에서 뺀 다음 끝 줄을 낸다 — 끝 줄을 본 쪽이 바로 이어 물어도 「앞 답」에 걸리지 않는다."""
    rows = reader.parts.close(cut=not reader.done)
    state, why, text, until = _verdict(run, reader, err)
    ended, src = tracker._now(), list(reader.src)
    try:
        cols = {"state": state, "why": why, "src": src, "ended": ended, "est_usd": _estimate(reader), **run.fixed,
                **({} if reader.limited else _parts(reader))}
        _save(run, reader, cols)
    except Exception:  # noqa: BLE001 — 저장이 져도 흐름은 닫는다. 남은 행은 다음 읽기가 「끊김」으로 닫는다
        traceback.print_exc()
    finally:
        with _GATE:
            _RUNS.pop(run.id, None)
        rows.append(_fail(why, text, until) if state == "fail" else {"t": "end", "state": state, "src": src, "at": ended})
        run.push(rows, over=True)


def _save(run, reader, cols):
    """마지막 저장. 사람은 다 온 답을 봤으니 잠긴 DB 한 번에 버리지 않는다."""
    for left in reversed(range(SAVE_TRIES)):
        try:
            with contextlib.closing(tracker.connect()) as conn:
                conn.execute(f"PRAGMA busy_timeout={LAST_BUSY_MS}")
                herask_db.update(conn, run.id, **cols, cost_usd=_cost(conn, run, reader))
            return
        except sqlite3.Error:
            if not left:
                raise
            time.sleep(SAVE_WAIT_S)
