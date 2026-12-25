"""usagescan — 대화 기록(`~/.claude/projects/**/*.jsonl`)을 이어 읽어 토큰 사용량을 시간 칸 합계로 `usage.db` 에 쌓는다
(이슈 #20436 판 2, 설계서 3절).

- **읽기**(`scan_file`)는 순수하다 — 파일만 읽고 줄바꿈으로 끝난 줄만 먹어 `off` 를 그 뒤에 둔다. Pool 일꾼이 부른다.
- **넣기**(`_apply`)는 파일 하나를 한 트랜잭션으로 DB 에 쓴다. 요청 하나는 열쇠(`requestId`, 없으면 `message.id`)로 한 번만 센다.
- 크기·mtime 이 같으면 열지 않고, 자랐으면 `off` 부터 이어 읽는다. 앞 4KB 해시가 달라지거나 줄었으면 그 파일을 지우고 처음부터 읽는다.
- 이어 읽은 첫 요청이 `file.tail`(마지막 요청 한 행)과 같은 열쇠면 옛 값을 빼고 새 값을 넣는다 — 한 요청이 두 번에 걸쳐 읽힌 경우.
- 발사문 글은 저장하지 않는다. 역할(`usagerole`)만 남긴다. 금액도 저장하지 않는다(읽을 때 곱한다).
- 파일이 디스크에서 사라져도 행은 그대로 둔다(기록은 한 달쯤 뒤 지워진다).

아래쪽은 배치 진입점(`run_batch`, 카탈로그 `usage-scan` 이 매시 :50 에 부른다 — 별개 유닛을 띄우고 돌아온다)과
CLI(`usagescan.py scan [--json]`, 자식 유닛이 돌리는 길이자 손으로 돌리는 길)다. `scan` 은 `lock_path()` 를 쥔 동안만 돈다.
"""
import contextlib
import datetime
import fcntl
import hashlib
import json
import multiprocessing
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.parse

import claude_run
import config
import mirror
import transcript
import usagerole

BANDS = (100_000, 200_000, 400_000)      # band 0: ≤10만, 1: ≤20만, 2: ≤40만, 3: 그 위
RUN_MAX_SEC = 600                        # 안전 막이(코드 상수) — 넘으면 멈추고 partial=1, 나머지는 다음 회차가 읽는다
POOL_MIN_BYTES = 64 * 1024 * 1024        # 읽을 양이 이 밑이면 Pool 없이 돈다
HEAD_BYTES = 4096
PROMPT_MAX = 3000                        # 역할을 가르는 데 쓰는 첫 발사문 글자 수(저장하지 않는다)
PROMPT_SCAN_MAX = 32 * 1024 * 1024       # 첫 발사문을 찾아 앞에서부터 읽는 한도
PROMPT_GIVE_UP = 64 * 1024               # 이만큼 읽고도 발사문이 없으면(isMeta 로만 열린 기록) 없는 채로 역할을 확정한다
SCHEMA = 1
UNIT = config.unit_name("watchdog-usage-scan")   # 자식 유닛 이름(이름 있는 벌은 접미, 이슈 #20204)
LOG_MAX_BYTES = 1_000_000
_CHILD_ENV = ("WATCHDOG_HOME", "WATCHDOG_SITE", "WATCHDOG_USAGE_DB", "WATCHDOG_CLAUDE_PROJECTS")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS file(id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL,
  sid TEXT NOT NULL, agent TEXT NOT NULL DEFAULT '', agent_type TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL, role_v INTEGER NOT NULL, entry TEXT NOT NULL DEFAULT '',
  first_at TEXT NOT NULL DEFAULT '', last_at TEXT NOT NULL DEFAULT '',
  first_ctx INTEGER NOT NULL DEFAULT 0, max_ctx INTEGER NOT NULL DEFAULT 0, n INTEGER NOT NULL DEFAULT 0,
  size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, off INTEGER NOT NULL, head TEXT NOT NULL, tail TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS file_sid ON file(sid);
CREATE TABLE IF NOT EXISTS use(file INTEGER NOT NULL, hour TEXT NOT NULL, model TEXT NOT NULL, effort TEXT NOT NULL,
  band INTEGER NOT NULL, fast INTEGER NOT NULL, n INTEGER NOT NULL,
  inp INTEGER NOT NULL, cw5 INTEGER NOT NULL, cw1h INTEGER NOT NULL, cr INTEGER NOT NULL, out INTEGER NOT NULL,
  PRIMARY KEY(file, hour, model, effort, band, fast)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS use_hour ON use(hour);
CREATE TABLE IF NOT EXISTS seen(h INTEGER PRIMARY KEY, file INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS old(sid TEXT PRIMARY KEY, at TEXT NOT NULL, model TEXT NOT NULL DEFAULT '',
  main_usd REAL, sub_usd REAL, main_tok TEXT NOT NULL, sub_tok TEXT NOT NULL, basis TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""

_TS_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")
_KST = datetime.timedelta(hours=9)
_HOUR_MEMO = {}                          # UTC 시간 앞 13자 → 한국 시간 앞 13자(분·초는 그대로)


def band(ctx):
    """맥락(입력+캐시 쓰기+캐시 읽기) 토큰 → 칸 번호. 경계값은 아래 칸에 든다."""
    for i, top in enumerate(BANDS):
        if ctx <= top:
            return i
    return len(BANDS)


# ── DB 열기 ──────────────────────────────────────────────

def connect(path=None):
    """쓰기용 연결. 표를 만들고 WAL, row_factory=Row. 자동 커밋이라 묶음은 `BEGIN` 으로 직접 연다."""
    path = path or config.USAGE_DB_PATH
    if path != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, timeout=60, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(_SCHEMA_SQL)
    conn.execute("INSERT OR IGNORE INTO meta(k, v) VALUES ('schema', ?)", (str(SCHEMA),))
    return conn


def open_ro(path=None):
    """읽기 전용 연결. 파일이 없으면 None(아직 한 번도 안 모은 관제소)."""
    path = path or config.USAGE_DB_PATH
    if not os.path.exists(path):
        return None
    conn = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(os.path.abspath(path)), uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


# ── 읽기(순수) ───────────────────────────────────────────

class Scan:
    """파일 하나를 `offset` 부터 읽은 결과. `reqs` 는 열쇠 → 요청 값, 처음 나온 순서이고 값은 마지막 줄의 것이다."""

    def __init__(self, path):
        self.path = path
        self.size = 0
        self.mtime_ns = 0
        self.off = 0                     # 줄바꿈으로 끝난 데까지
        self.head = ""                   # 앞 min(4096, off) 바이트의 해시
        self.reset = False               # 처음부터 다시 읽었다(옛 행은 지워야 한다)
        self.entry = ""
        self.reqs = {}
        self.role = None                 # 첫 발사문을 읽었을 때만 값이 있다
        self.role_ok = False             # 역할이 확정인가(발사문이 필요한데 못 찾았거나 meta 가 없으면 False)
        parts = path.split(os.sep)
        self.is_sub = len(parts) >= 3 and parts[-2] == "subagents"
        base = parts[-1][:-6] if parts[-1].endswith(".jsonl") else parts[-1]
        self.sid = parts[-3] if self.is_sub else base
        self.agent = base if self.is_sub else ""
        self.agent_type = ""


def _hour_kst(ts):
    """UTC 시각 글자 → 한국 시간 `YYYY-MM-DDTHH:MM:SS`. 꼴이 다르면 None."""
    if not _TS_RE.match(ts):
        return None
    pre = ts[:13]
    got = _HOUR_MEMO.get(pre)
    if got is None:
        dt = datetime.datetime.strptime(pre, "%Y-%m-%dT%H") + _KST
        got = _HOUR_MEMO[pre] = dt.strftime("%Y-%m-%dT%H")
    return got + ts[13:19]


def _head_hash(f, off):
    f.seek(0)
    return hashlib.sha1(f.read(min(HEAD_BYTES, off))).hexdigest()


def _text_of(content):
    if isinstance(content, str):
        return content
    return "\n".join(x.get("text", "") for x in content or [] if isinstance(x, dict) and x.get("type") == "text")


def _prompt_of(d):
    """첫 사람 발사문 글 — 명령 줄·도구 결과·isMeta 는 뺀다(시안 `work/extract.py` 의 규칙). 없으면 None."""
    if d.get("type") != "user" or d.get("isMeta") or d.get("toolUseResult"):
        return None
    content = (d.get("message") or {}).get("content")
    text = _text_of(content)
    if text and not text.startswith(("<local-command", "<command-name>")) and "tool_result" not in str(content)[:200]:
        return text[:PROMPT_MAX]
    return None


def _find_prompt(f, end):
    """앞에서부터 첫 발사문을 찾는다(`end` 바이트까지, 한도 안에서)."""
    f.seek(0)
    pos = 0
    for raw in f:
        pos += len(raw)
        if pos > end or pos > PROMPT_SCAN_MAX or not raw.endswith(b"\n"):
            break
        if b'"type":"user"' not in raw:
            continue
        try:
            got = _prompt_of(json.loads(raw))
        except ValueError:
            continue
        if got:
            return got
    return None


def _request(d, m, u):
    """assistant 한 줄 → (열쇠, 값) 또는 None. 값 = (한국 시각, 모델, 노력, 빠름, 맥락, 입력, 캐시 쓰기 5분, 1시간, 읽기, 출력)."""
    key = d.get("requestId") or m.get("id")
    model = m.get("model", "")
    if not key or model == "<synthetic>":
        return None
    at = _hour_kst(d.get("timestamp") or "")
    if at is None:
        return None
    cc = u.get("cache_creation") or {}
    cw1h = cc.get("ephemeral_1h_input_tokens", 0) or 0
    cw5 = max(0, (u.get("cache_creation_input_tokens", 0) or 0) - cw1h)
    inp = u.get("input_tokens", 0) or 0
    cr = u.get("cache_read_input_tokens", 0) or 0
    out = u.get("output_tokens", 0) or 0
    fast = 1 if u.get("speed") == "fast" else 0
    return key, (at, model, d.get("effort") or "", fast, inp + cw5 + cw1h + cr, inp, cw5, cw1h, cr, out)


def scan_file(path, offset=0, want_role=None):
    """`path` 를 `offset` 부터 읽는다(파일만 읽는다). `want_role`(기본 `offset == 0`)이면 앞에서부터 첫 발사문도 찾아 역할을 낸다."""
    sc = Scan(path)
    if want_role is None:
        want_role = offset == 0
    with open(path, "rb") as f:
        st = os.fstat(f.fileno())
        sc.size, sc.mtime_ns = st.st_size, st.st_mtime_ns
        prompt = None
        if want_role and offset > 0:
            prompt = _find_prompt(f, offset)
        f.seek(offset)
        pos = offset
        need_prompt = want_role and prompt is None and offset == 0
        for raw in f:
            if not raw.endswith(b"\n"):              # 쓰는 중인 줄 — 다음 회차가 읽는다
                break
            pos += len(raw)
            usage_line = b'"usage"' in raw
            if not usage_line and not (need_prompt and b'"type":"user"' in raw):
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            kind = d.get("type")
            if kind == "assistant":
                m = d.get("message") or {}
                u = m.get("usage")
                if not isinstance(m, dict) or not isinstance(u, dict):
                    continue
                if not sc.entry:
                    sc.entry = d.get("entrypoint") or ""
                got = _request(d, m, u)
                if got:
                    sc.reqs[got[0]] = got[1]
            elif kind == "user" and need_prompt:
                prompt = _prompt_of(d)
                if prompt is not None:
                    need_prompt = False
                    sc.entry = sc.entry or d.get("entrypoint") or ""
        sc.off = pos
        sc.head = _head_hash(f, pos)
    if sc.is_sub:
        try:
            with open(path[:-6] + ".meta.json", encoding="utf-8") as mf:
                sc.agent_type = (json.load(mf) or {}).get("agentType", "") or ""
        except (OSError, ValueError, AttributeError):
            sc.agent_type = None                     # meta 가 아직 없다 — 역할을 확정하지 않는다
    if want_role:
        sc.role = usagerole.role(sc.is_sub, sc.agent_type or "", prompt or "")
        needs_prompt = sc.is_sub and (sc.agent_type or "").replace("watchdog:", "") == "general-purpose"
        sc.role_ok = sc.agent_type is not None and (prompt is not None or not needs_prompt or sc.off >= PROMPT_GIVE_UP)
    if sc.agent_type is None:
        sc.agent_type = ""
    return sc


def _work(task):
    """Pool 일꾼 — 앞이 달라졌으면 처음부터 읽는다. 예외는 삼켜 `(경로, None, 까닭)` 으로 돌려준다(한 파일이 나머지를 막지 않게)."""
    path, off, head, want_role = task
    try:
        reset = False
        if off:
            with open(path, "rb") as f:
                size = os.fstat(f.fileno()).st_size
                if size < off or _head_hash(f, off) != head:
                    off, reset, want_role = 0, True, True
        sc = scan_file(path, off, want_role=want_role)
        sc.reset = reset
        return path, sc, None
    except FileNotFoundError:
        return path, None, ""
    except Exception as e:
        return path, None, "%s: %s" % (type(e).__name__, e)


# ── 넣기 ─────────────────────────────────────────────────

def _h(key):
    return int.from_bytes(hashlib.sha1(key.encode("utf-8", "replace")).digest()[:8], "big", signed=True)


def _cell(r):
    """요청 값 → (use 열쇠 칸, 토큰 다섯)."""
    at, model, effort, fast, ctx, inp, cw5, cw1h, cr, out = r
    return (at[:13], model, effort, band(ctx), fast), (inp, cw5, cw1h, cr, out)


_UPSERT = ("INSERT INTO use(file, hour, model, effort, band, fast, n, inp, cw5, cw1h, cr, out) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
           " ON CONFLICT(file, hour, model, effort, band, fast) DO UPDATE SET n=n+excluded.n, inp=inp+excluded.inp,"
           " cw5=cw5+excluded.cw5, cw1h=cw1h+excluded.cw1h, cr=cr+excluded.cr, out=out+excluded.out")


def _apply(conn, rel, sc, far_pc=None):
    """파일 하나의 읽은 결과를 한 트랜잭션으로 넣는다. 새로 센 요청 수를 돌려준다. `far_pc` 는 그 행을 어느 PC 의 것으로 적나 — 이름이면 `far`
    에 적고, 빈 글이면 표시를 지우고(이 PC), None 이면 그대로 둔다."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT * FROM file WHERE path = ?", (rel,)).fetchone()
        if row is None:
            cur = conn.execute(
                "INSERT INTO file(path, sid, agent, agent_type, role, role_v, size, mtime_ns, off, head)"
                " VALUES (?,?,?,?,?,0,0,0,0,'')", (rel, sc.sid, sc.agent, sc.agent_type, usagerole.UNKNOWN))
            fid = cur.lastrowid
            row = conn.execute("SELECT * FROM file WHERE id = ?", (fid,)).fetchone()
        fid = row["id"]
        n, first_ctx, max_ctx = row["n"], row["first_ctx"], row["max_ctx"]
        first_at, last_at, tail = row["first_at"], row["last_at"], row["tail"]
        if sc.reset:
            conn.execute("DELETE FROM use WHERE file = ?", (fid,))
            conn.execute("DELETE FROM seen WHERE file = ?", (fid,))
            n = first_ctx = max_ctx = 0
            first_at = last_at = tail = ""
        old_tail = json.loads(tail) if tail else None

        acc = {}                                     # use 열쇠 칸 → [n, 토큰 다섯]
        added = 0
        last = None
        for i, (key, r) in enumerate(sc.reqs.items()):
            cellkey, tok = _cell(r)
            counted = 0
            if i == 0 and old_tail and old_tail["k"] == key:
                if old_tail["c"]:                    # 같은 요청의 새 값 — 옛 값을 빼고 새 값을 넣는다
                    ocell, otok = tuple(old_tail["cell"]), old_tail["t"]
                    slot = acc.setdefault(ocell, [0, [0] * 5])
                    slot[0] -= 1
                    slot[1] = [a - b for a, b in zip(slot[1], otok)]
                    counted = 2
            else:
                h = _h(key)
                if conn.execute("SELECT 1 FROM seen WHERE h = ?", (h,)).fetchone() is None:
                    conn.execute("INSERT INTO seen(h, file) VALUES (?,?)", (h, fid))
                    counted = 1
            if counted:
                slot = acc.setdefault(cellkey, [0, [0] * 5])
                slot[0] += 1
                slot[1] = [a + b for a, b in zip(slot[1], tok)]
                if counted == 1:
                    added += 1
                    n += 1
                    if n == 1:
                        first_ctx = r[4]
                        first_at = r[0]
                elif n == 1:
                    first_ctx = r[4]
                max_ctx = max(max_ctx, r[4])
                last_at = max(last_at, r[0])
            last = (key, counted, cellkey, tok)
        if last is not None:
            tail = json.dumps({"k": last[0], "c": 1 if last[1] else 0, "cell": list(last[2]), "t": list(last[3])})
        for (hour, model, effort, bnd, fast), (cnt, tok) in acc.items():
            conn.execute(_UPSERT, (fid, hour, model, effort, bnd, fast, cnt, *tok))
        conn.execute("DELETE FROM use WHERE file = ? AND n <= 0", (fid,))
        sets = dict(sid=sc.sid, agent=sc.agent, size=sc.size, mtime_ns=sc.mtime_ns, off=sc.off, head=sc.head,
                    n=n, first_ctx=first_ctx, max_ctx=max_ctx, first_at=first_at, last_at=last_at, tail=tail)
        if sc.entry and not row["entry"]:
            sets["entry"] = sc.entry
        if sc.role is not None:
            sets.update(role=sc.role, role_v=usagerole.ROLE_V if sc.role_ok else 0, agent_type=sc.agent_type)
        conn.execute("UPDATE file SET %s WHERE id = ?" % ", ".join("%s = ?" % k for k in sets), (*sets.values(), fid))
        if far_pc:
            conn.execute("INSERT OR REPLACE INTO far(file, pc) VALUES (?,?)", (fid, far_pc))
        elif far_pc == "":
            with contextlib.suppress(sqlite3.OperationalError):     # 표가 없다 — 다른 PC 의 것을 센 적이 없다
                conn.execute("DELETE FROM far WHERE file = ?", (fid,))
        conn.execute("COMMIT")
        return added
    except BaseException:
        conn.execute("ROLLBACK")
        raise


# ── 한 회차 ──────────────────────────────────────────────

def _far_rows(conn):
    """`{파일 id: 그 수를 센 다른 PC}` — 여기 없는 행은 이 PC 의 기록에서 셌다. 다른 PC 의 거울이 있을 때만 표를 만든다."""
    conn.execute("CREATE TABLE IF NOT EXISTS far(file INTEGER PRIMARY KEY, pc TEXT NOT NULL)")
    return {r["file"]: r["pc"] for r in conn.execute("SELECT file, pc FROM far")}


def _far_from(path, r, pc, far):
    """다른 PC(`pc`)의 거울에서 이 행을 어디부터 읽나 → None(안 읽는다), 0(처음부터 읽어 못 센 요청만 더한다), `r["off"]`(여느 때처럼).
    거울이 더 짧으면(다시 받는 중) 안 읽는다. 앞이 다른데 그 PC 에서 센 행이 아니면 갈아 끼우지 않는다."""
    try:
        with open(path, "rb") as f:
            if os.fstat(f.fileno()).st_size < r["off"]:
                return None
            if far.get(r["id"]) != pc and r["off"] and _head_hash(f, r["off"]) != r["head"]:
                return 0
            return r["off"]
    except OSError:
        return None


def _list_files(root):
    """(mtime_ns, 상대경로, 절대경로, 크기) — 주 세션 `<프로젝트>/<sid>.jsonl` 과 하위 `<프로젝트>/<sid>/subagents/*.jsonl`."""
    out = []

    def add(path):
        try:
            st = os.stat(path)
        except OSError:
            return
        out.append((st.st_mtime_ns, os.path.relpath(path, root), path, st.st_size))

    try:
        projects = [e for e in os.scandir(root) if e.is_dir()]
    except OSError:
        return out
    for proj in projects:
        try:
            entries = list(os.scandir(proj.path))
        except OSError:
            continue
        for e in entries:
            if e.name.endswith(".jsonl") and e.is_file():
                add(e.path)
            elif e.is_dir():
                sub = os.path.join(e.path, "subagents")
                try:
                    names = os.listdir(sub)
                except OSError:
                    continue
                for name in names:
                    if name.endswith(".jsonl"):
                        add(os.path.join(sub, name))
    return out


def _work_chunk(chunk):
    return [_work(t) for t in chunk]


def _results(tasks, workers, total_bytes, deadline=None):
    """읽은 결과를 tasks 차례대로 낸다. 적으면 이 프로세스에서, 많으면 Pool 로.
    Pool 갈래는 `deadline`(time.monotonic 기준)까지만 기다린다 — 일꾼이 SIGKILL 로 죽으면 그 결과는 영영 안 오니
    기다림에 끝이 있어야 한다. 넘으면 `multiprocessing.TimeoutError` 를 내고 Pool 은 거둔다."""
    if total_bytes < POOL_MIN_BYTES or workers <= 1:
        for t in tasks:
            yield _work(t)
        return
    ctx = multiprocessing.get_context("forkserver")
    with ctx.Pool(workers) as pool:
        # imap 의 chunksize>1 은 timeout 을 못 거는 제너레이터를 주니 묶음은 우리가 짓는다
        it = pool.imap(_work_chunk, [tasks[i:i + 4] for i in range(0, len(tasks), 4)])
        while True:
            wait = None if deadline is None else max(0.05, deadline - time.monotonic())
            try:
                res = it.next(timeout=wait)
            except StopIteration:
                return
            yield from res


def _kst_now(now):
    dt = datetime.datetime.fromtimestamp(now if now is not None else time.time(), datetime.timezone.utc) + _KST
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def scan_once(conn, root=None, *, workers=None, max_sec=RUN_MAX_SEC, now=None):
    """기록 뿌리 아래를 한 번 훑어 바뀐 파일만 읽어 넣는다. `root` 를 안 주면 다른 PC 의 거울(이슈 #20676)까지다 — 같은 세션이 여러 곳에
    있으면 하나만 읽는다(`transcript.one_copy`). 파일의 열쇠는 어느 PC 의 것이든 뿌리 아래 상대경로다. 거울의 것은 이 PC 나 딴 PC 에서 센 수를
    갈아 끼우지 않는다(`_far_from`).
    {"files": 디스크의 파일 수, "read": 연 파일 수, "requests": 새로 센 요청 수, "partial": 시간 안에 못 끝냈으면 1,
    "errors": 읽거나 넣다 실패한 파일 수, "took_s"}."""
    t0 = time.monotonic()
    roots = [("", root or transcript.projects_root()), *((mirror.pc_at(d), d) for d in (() if root else mirror.walk_roots()))]
    workers = workers or min(8, os.cpu_count() or 1)
    found = transcript.one_copy([(pc, [(x[1].partition(os.sep)[2], x[3], x) for x in _list_files(r)]) for pc, r in roots])
    found.sort(key=lambda x: (x[0], x[1]))           # 오래된 것부터 — 같은 요청은 먼저 읽은 파일이 임자다
    known = {r["path"]: r for r in conn.execute("SELECT id, path, size, mtime_ns, off, head, role_v FROM file")}
    far = _far_rows(conn) if len(roots) > 1 else {}
    tasks, rels, total = [], [], 0
    for mtime_ns, rel, path, size in found:
        r = known.get(rel)
        if r is None:
            tasks.append((path, 0, "", True))
            total += size
        elif r["size"] == size and r["mtime_ns"] == mtime_ns and r["role_v"] >= usagerole.ROLE_V:
            continue
        elif mirror.pc_at(path) and (start := _far_from(path, r, mirror.pc_at(path), far)) != r["off"]:
            if start is None:
                continue
            tasks.append((path, 0, "", False))       # `seen` 이 겹침을 거른다
            total += size
        else:
            same = r["size"] == size and r["mtime_ns"] == mtime_ns
            tasks.append((path, r["off"], r["head"], r["role_v"] < usagerole.ROLE_V))
            total += min(size, 2 * HEAD_BYTES) if same else max(0, size - r["off"])
        rels.append(rel)

    read = requests = errors = 0
    partial = 0
    results = _results(tasks, workers, total, t0 + max_sec)
    try:
        for rel, (path, sc, err) in zip(rels, results):
            if sc is None:
                if err:
                    errors += 1
                    print("usagescan: %s 읽기 실패 — %s" % (rel, err), file=sys.stderr)
                continue
            read += 1
            try:
                pc, r = mirror.pc_at(path), known.get(rel)
                marked = r is not None and r["id"] in far
                if pc:                       # 이 PC 에서 센 행은 다른 PC 것을 이어 읽어도 이 PC 것이다
                    far_pc = pc if r is None or marked else None
                else:
                    far_pc = "" if sc.reset or marked else None
                requests += _apply(conn, rel, sc, far_pc)
            except Exception as e:
                errors += 1
                print("usagescan: %s 넣기 실패 — %s: %s" % (rel, type(e).__name__, e), file=sys.stderr)
            if time.monotonic() - t0 > max_sec:
                partial = 1
                break
    except multiprocessing.TimeoutError:
        partial = 1                                      # 일꾼이 죽었거나 너무 느리다 — 넣은 파일은 두고 나머지는 다음 회차가 읽는다
        print("usagescan: 일꾼 결과가 시간 안에 안 왔다(일꾼이 죽었을 수 있다) — 일부만 하고 멈춘다", file=sys.stderr)
    finally:
        close = getattr(results, "close", None)
        if close:
            close()
    took = round(time.monotonic() - t0, 2)
    conn.execute("BEGIN IMMEDIATE")
    for k, v in (("scanned_at", _kst_now(now)), ("took_s", str(took)), ("partial", str(partial)), ("errors", str(errors))):
        conn.execute("INSERT INTO meta(k, v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", (k, v))
    conn.execute("COMMIT")
    return {"files": len(found), "read": read, "requests": requests, "partial": partial, "errors": errors, "took_s": took}


def import_old(conn, rows):
    """옛 회차 합계(`old`)를 넣는다 — 같은 sid 는 덮어쓴다. `main_tok`·`sub_tok` 은 [입력, 캐시 쓰기, 캐시 읽기, 출력]. 넣은 줄 수."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        for r in rows:
            tok = [r["main_tok"], r["sub_tok"]]
            tok = [t if isinstance(t, str) else json.dumps(list(t)) for t in tok]
            conn.execute(
                "INSERT INTO old(sid, at, model, main_usd, sub_usd, main_tok, sub_tok, basis) VALUES (?,?,?,?,?,?,?,?)"
                " ON CONFLICT(sid) DO UPDATE SET at=excluded.at, model=excluded.model, main_usd=excluded.main_usd,"
                " sub_usd=excluded.sub_usd, main_tok=excluded.main_tok, sub_tok=excluded.sub_tok, basis=excluded.basis",
                (r["sid"], r["at"], r.get("model", ""), r.get("main_usd"), r.get("sub_usd"), tok[0], tok[1], r.get("basis", "")))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return len(rows)


# ── 배치 진입점 ─────────────────────────────────────────────────────────

def lock_path():
    """돌고 있는 회차가 쥐는 잠금 — DB 옆이다(시험이 DB 자리를 돌리면 함께 돈다)."""
    return config.USAGE_DB_PATH + ".lock"


def _log_path():
    return os.path.join(os.path.dirname(os.path.abspath(config.USAGE_DB_PATH)), "usage-scan.log")


def _try_lock():
    """`lock_path()` 의 배타 잠금을 기다리지 않고 잡는다 → 열린 파일(쥔 동안 연 채로 둔다) 또는 None(남이 쥐었다)."""
    os.makedirs(os.path.dirname(os.path.abspath(lock_path())), exist_ok=True)
    f = open(lock_path(), "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def _is_active(unit):
    p = subprocess.run(["systemctl", "--user", "is-active", unit], capture_output=True, text=True, timeout=30)
    return (p.stdout or "").strip().splitlines()[-1:] == ["active"]


def run_batch():
    """카탈로그 진입점(`batch.RUNNERS["usage_scan"]`) — 모으기 자식 유닛을 띄우고 즉시 돌아온다.

    `retention.run_batch` 와 같은 처방이다: `batch.service` 는 tick 이 끝나면 자식을 함께 거두니 `systemd-run --user
    --collect` 로 별개 유닛을 판다. 기록 수십 GB 를 읽을 수 있어 `Nice=10`·`IOSchedulingClass=idle` 로 돈다.
    systemd 사용자 인스턴스가 없는 자리는 `issue_triage._spawn_detached` 와 같은 길(`merge_queue._spawn_detached`)로
    떼어 띄우고, 「이미 도는 중」은 유닛 상태 대신 `lock_path()` 잠금으로 잰다. `(ok, 한 줄)` — ok 는 「띄웠다」다."""
    log = _log_path()
    os.makedirs(os.path.dirname(log), exist_ok=True)
    try:
        if os.path.getsize(log) > LOG_MAX_BYTES:
            os.replace(log, log + ".1")                     # 한 벌만 남긴다
    except OSError:
        pass
    workdir = os.path.dirname(os.path.abspath(__file__))
    child = [sys.executable, os.path.abspath(__file__), "scan"]
    if not claude_run.systemd_user_ok():
        import merge_queue  # 지연 import — merge_queue 가 batch 를 거쳐 이 모듈에 닿는다
        held = _try_lock()
        if held is None:
            return True, f"이미 도는 중 — 잠금 {lock_path()}(이번 기동은 건너뛴다)"
        held.close()                                        # 살펴보기만 했다 — 자식이 다시 쥔다
        if not merge_queue._spawn_detached(workdir, child, log_path=log, who="usagescan.run_batch"):
            return False, "떼어 띄우기 실패(systemd 사용자 인스턴스 없음) — 사유는 콘솔 stderr"
        return True, "모으기 시작 — 떼어 띄움(systemd 사용자 인스턴스 없음)"
    try:
        subprocess.run(["systemctl", "--user", "reset-failed", UNIT], capture_output=True, timeout=30)
        if _is_active(UNIT):
            return True, f"이미 도는 중 — 유닛 {UNIT}(이번 기동은 건너뛴다)"
        argv = ["systemd-run", "--user", f"--unit={UNIT}", "--collect",
                f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}",
                "--property=Nice=10", "--property=IOSchedulingClass=idle",
                f"--property=RuntimeMaxSec={RUN_MAX_SEC + 120}",
                f"--setenv=WATCHDOG_USAGE_DB={config.USAGE_DB_PATH}"]
        for name in _CHILD_ENV:
            if name in os.environ and name != "WATCHDOG_USAGE_DB":
                argv.append(f"--setenv={name}={os.environ[name]}")
        argv += [f"--working-directory={workdir}", "--", *child]
        p = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    except Exception as e:  # noqa: BLE001 — 자원 고갈 등 유닛 기동 실패
        return False, f"모으기 유닛을 못 띄웠다: {e}"
    if p.returncode != 0:
        return False, f"모으기 유닛 기동 실패(rc={p.returncode}): {(p.stderr or p.stdout or '').strip()[:150]}"
    return True, f"모으기 시작 — 유닛 {UNIT}"


# ── CLI ─────────────────────────────────────────────────────────────────

def main(argv=None):
    """`usagescan.py scan [--json]` — 잠금을 쥐고 한 번 모은다. 남이 쥐었으면 한 줄 찍고 0 으로 끝난다(DB 는 안 만진다).
    모르는 인자는 2."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] != "scan" or any(a != "--json" for a in args[1:]):
        print("사용법: usagescan.py scan [--json]", file=sys.stderr)
        return 2
    as_json = "--json" in args[1:]
    held = _try_lock()
    if held is None:
        print(json.dumps({"skipped": "lock"}) if as_json else "usagescan: 이미 도는 회차가 있다 — 끝낸다")
        return 0
    try:
        conn = connect()
        try:
            res = scan_once(conn)
        finally:
            conn.close()
    finally:
        held.close()
    if as_json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print("사용량 모으기 — 파일 %d · 읽음 %d · 새 요청 %d · 오류 %d · %s초%s" % (
            res["files"], res["read"], res["requests"], res["errors"], res["took_s"],
            " · 일부만(다음 회차가 잇는다)" if res["partial"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
