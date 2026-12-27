"""프로세스를 이슈로 매긴다(이슈 #20268) — 수집기(`boxstat`)의 프로세스 표 한 줄을 「어느 이슈 몫인가」 열쇠 하나로 바꾼다.

**왜 있나**: 이슈 목록 행과 현황 성능 화면이 이슈별 CPU 를 보이고, 낮추기·되돌리기가 이슈 하나의 프로세스 묶음을 고른다.
셋이 같은 판정을 써야 화면마다 값이 어긋나지 않는다.

**열쇠**(`key_of` — 차례대로 보고 첫 것이 답이다. 근거는 `specs/2026-12-15-issue-load-20268-plan.md` §2.1):
`("other", None)` 내 것이 아니거나 environ 을 못 읽음 · `("gate", N | None)` 머지 게이트 · `("shared", "gradle" | "kotlin")` 공유 데몬 ·
`("issue", N)` 세션이나 워크트리가 이슈에 매임 · `("free", None)` 이슈 없는 세션.

- 세션의 자식은 환경에 `CLAUDE_JOB_DIR=…/jobs/<id8>` 가 있고, id8 의 주 이슈는 `sessionlist.primary_issue` 다.
  세션 본체(`claude bg-spare`·`bg-pty-host`·대화형 `claude`·`claude daemon run`)는 환경에 그 값이 없어 cwd(EnterWorktree 뒤 워크트리)로 매긴다.
- 머지 게이트는 cwd 의 게이트 워크트리(`_gate-`·`_skip-`·`_base-` 다음 `worktree-iN-`(관제소) 또는 `iN-`(EdgeSquare))가 먼저다. env
  `WATCHDOG_GATE_RUN=1` 은 `CLAUDE_JOB_DIR` 가 없을 때만 게이트다 — 세션이 제 손으로 돌린 `bin/claude-test` 점검도 그 값을 자식에 싣는데,
  그 부하는 세션의 이슈 몫이다.
- 트래커는 묶기 한 번(`groups`) 동안 연결 하나로 읽는다(`Attr.held`) — 처음 보는 세션이 여럿이어도 연결은 하나다.
- 프로세스 읽기(environ·cwd·cmdline)는 비싸서 `(pid, 시작 틱)` 으로 `TTL_S` 동안 들고 있는다. 시작 틱이 같이 열쇠라
  pid 가 다시 쓰이면 다른 칸이다.
- 이 모듈은 `console` 을 import 하지 않는다(콘솔은 `__main__` 이라 두 벌이 실린다). 트래커 DB 는 쓸 때만 늦게 import 한다.

**다른 PC 의 몫**(이슈 #20676). 창구의 동사 `load` 가 그 PC 에서 `far_reply` 를 부른다. 그 PC 는 DB 가 없어 세션은 `s:<id8>` 로 묶어 주고, 이슈로 바꾸는 것은
관제소다(`Far.add`). 화면은 창구를 기다리지 않는다 — 들고 있는 마지막 값을 쓰고 뒤에서 새로 묻는다. 마지막 값이 `FAR_KEEP_S` 를 넘긴 PC 의 이슈는
`unknown` 에 선다(빈칸이면 「안 쓴다」로 읽힌다)."""
import contextlib
import os
import re
import sqlite3
import threading
import time

DATA_PATH = "/issues/load"
TTL_S = 60.0            # 읽은 열쇠·id8 → 주 이슈를 이만큼 들고 있는다
FAR_ASK_S, FAR_KEEP_S = 5.0, 20.0       # 다른 PC 에 다시 묻는 사이 · 마지막 값을 지금 값으로 치는 동안
FAR_WAIT_S = 8
CACHE_MAX = 4096        # 들고 있는 것이 이보다 많으면 비운다

_GATE_CWD = re.compile(r"_(?:gate|skip|base)-(?:worktree-)?i(\d+)-")      # 관제소 `_gate-worktree-i20268-…` · EdgeSquare `_gate-i2511-…`
_WORKTREE_CWD = re.compile(r"/\.?(?:claude/)?worktrees/(?:worktree-)?i(\d+)-")      # `.worktrees`·`.claude/worktrees`·`worktrees/worktree-iN-`
_BODY_COMM = re.compile(r"^\d+\.\d+\.\d+$")     # 세션 본체의 comm 은 판 번호(`2.1.347`)다
_BODY_CMD = re.compile(r"^(?:\S*/)?claude bg-")
_BODY_EXE = "/claude/versions/"                  # 설치된 claude 실행 파일 자리(`~/.local/share/claude/versions/2.1.347`)
_SHARED = (("GradleDaemon", "gradle"), ("KotlinCompileDaemon", "kotlin"))     # 여러 이슈가 같이 쓰는 데몬 — 어느 한 이슈 몫이 아니다


def key_of(env, cwd, cmd, mine, issue_of_job):
    """프로세스 하나의 열쇠(순수). `issue_of_job(id8) -> int | None` 은 세션 id8 의 주 이슈를 준다."""
    if not mine or not env:
        return ("other", None)
    m = _GATE_CWD.search(cwd)
    if m:
        return ("gate", int(m.group(1)))
    if env.get("WATCHDOG_GATE_RUN") == "1" and not env.get("CLAUDE_JOB_DIR"):
        return ("gate", None)
    for mark, name in _SHARED:
        if mark in cmd:
            return ("shared", name)
    id8 = os.path.basename((env.get("CLAUDE_JOB_DIR") or "").rstrip("/"))
    if id8:
        iid = issue_of_job(id8)
        return ("issue", iid) if iid is not None else ("free", None)
    m = _WORKTREE_CWD.search(cwd)
    if m:
        return ("issue", int(m.group(1)))
    return ("other", None)


def is_session_body(comm, cmd, exe=""):
    """Claude 세션 본체인가(순수) — 보이기에는 들어가고 낮추기 대상에서는 빠진다(본체를 늦추면 세션이 굳는다).

    comm 이 판 번호(`2.1.347`)이거나 `claude`, 명령줄 첫 낱말의 이름이 `claude`(대화형·`claude daemon run`·`claude bg-…`),
    실행 파일(`/proc/<pid>/exe`)이 `…/claude/versions/…` 이면 본체다."""
    comm, cmd = comm or "", cmd or ""
    argv0 = os.path.basename(cmd.split(" ", 1)[0])
    return bool(_BODY_COMM.match(comm) or comm == "claude" or argv0 == "claude" or _BODY_CMD.match(cmd)
                or _BODY_EXE in (exe or ""))


def _text(raw):
    return raw.decode("utf-8", "replace")


def read_proc(proc_root, pid):
    """`(env, cwd, cmd, mine, comm, exe)` — 못 읽은 칸은 빈 값이고, 내 것이 아니면 environ·cwd·exe 는 읽지 않는다(어차피 거절된다).

    cmd 는 NUL 을 공백으로 바꾼 명령줄(가리지 않는다 — 판정에만 쓰고 밖으로 내지 않는다)."""
    base = f"{proc_root}/{pid}"
    try:
        mine = os.stat(base).st_uid == os.getuid()
    except OSError:
        return {}, "", "", False, "", ""
    env, cwd, cmd, comm, exe = {}, "", "", "", ""
    if mine:
        try:
            with open(f"{base}/environ", "rb") as f:
                for part in f.read().split(b"\0"):
                    k, sep, v = part.partition(b"=")
                    if sep and k:
                        env[_text(k)] = _text(v)
        except OSError:
            env = {}
        try:
            cwd = os.readlink(f"{base}/cwd")
        except OSError:
            pass
        try:
            exe = os.readlink(f"{base}/exe")
        except OSError:
            pass
    try:
        with open(f"{base}/cmdline", "rb") as f:
            cmd = _text(f.read()).replace("\0", " ").strip()
    except OSError:
        pass
    try:
        with open(f"{base}/comm", "rb") as f:
            comm = _text(f.read()).strip()
    except OSError:
        pass
    return env, cwd, cmd, mine, comm, exe


class _Held:
    """id8 → 주 이슈를 트래커 연결 하나로 읽는 이 — 처음 물을 때 열고 `close` 에서 닫는다. 못 열면 그 뒤로 None 만 준다."""

    def __init__(self):
        self.conn, self._failed = None, False

    def __call__(self, id8):
        import sessionlist
        import tracker
        if self.conn is None and not self._failed:
            try:
                self.conn = tracker.connect()
            except (sqlite3.Error, OSError):
                self._failed = True
        if self.conn is None:
            return None
        try:
            return sessionlist.primary_issue(self.conn, id8)
        except sqlite3.Error:
            return None

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None


def _db_issue(id8):
    """id8 의 주 이슈 — 트래커 DB 를 짧게 열어 읽는다. 못 읽으면 None(그 세션은 「이슈 없는 세션」으로 묶인다)."""
    h = _Held()
    try:
        return h(id8)
    finally:
        h.close()


class Attr:
    """매기는 이 — 읽은 열쇠를 `(pid, 시작 틱)` 으로, id8 → 주 이슈를 `TTL_S` 동안 들고 있는다. 여러 요청 스레드가 같이 쓴다.

    `issue_of_job` 은 시험이 갈아 끼우는 자리다(기본은 트래커 DB). 읽기는 잠금 밖에서 하고 같은 칸을 두 스레드가 읽으면 나중 것이 이긴다.
    `with attr.held():` 안에서는 그 스레드의 캐시 밖 id8 을 트래커 연결 하나로 읽는다(기본 읽기일 때만)."""

    def __init__(self, proc_root="/proc", clock=time.monotonic, issue_of_job=None):
        self._root, self._clock = proc_root, clock
        self._lookup = issue_of_job or _db_issue
        self._lock = threading.Lock()
        self._keys = {}         # (pid, 시작 틱) → (읽은 시각, 열쇠, 본체인가)
        self._jobs = {}         # id8 → (읽은 시각, 주 이슈 | None)
        self._tls = threading.local()

    @contextlib.contextmanager
    def held(self):
        """이 스레드가 이 안에서 묻는 id8 을 트래커 연결 하나로 읽는다. 겹쳐 부르면 바깥 것을 쓴다."""
        if self._lookup is not _db_issue or getattr(self._tls, "held", None) is not None:
            yield
            return
        h = self._tls.held = _Held()
        try:
            yield
        finally:
            self._tls.held = None
            h.close()

    def issue(self, id8):
        """세션 id8 → 주 이슈, 없으면 None."""
        now = self._clock()
        with self._lock:
            hit = self._jobs.get(id8)
        if hit and now - hit[0] < TTL_S:
            return hit[1]
        iid = (getattr(self._tls, "held", None) or self._lookup)(id8)
        with self._lock:
            if len(self._jobs) >= CACHE_MAX:
                self._jobs.clear()
            self._jobs[id8] = (now, iid)
        return iid

    def key(self, pid, start):
        """`((종류, 값), 본체인가)` — 종류는 `key_of` 의 다섯."""
        ck, now = (pid, start), self._clock()
        with self._lock:
            hit = self._keys.get(ck)
        if hit and now - hit[0] < TTL_S:
            return hit[1], hit[2]
        env, cwd, cmd, mine, comm, exe = read_proc(self._root, pid)
        got = key_of(env, cwd, cmd, mine, self.issue), is_session_body(comm, cmd, exe)
        with self._lock:
            if len(self._keys) >= CACHE_MAX:
                self._keys.clear()
            self._keys[ck] = (now, got[0], got[1])
        return got


ATTR = Attr()       # 콘솔이 쓰는 하나


def _gkey(k):
    kind, val = k
    return {"issue": f"i:{val}", "gate": f"g:{val if val is not None else ''}", "shared": f"s:{val}",
            "free": "f:", "other": "o:"}[kind]


def groups(rows, attr):
    """`rows`(`boxstat.Proc` — cpu 는 코어 하나 = 100)를 열쇠로 묶는다 → `[{"key", "kind", "iid", "n", "cpu", "rss", "_ps"}]`, cpu 큰 순.

    `key` 는 `i:N`·`g:N`·`g:`(번호 모르는 게이트)·`f:`·`s:gradle`·`s:kotlin`·`o:`, `iid` 는 이슈 번호(이슈·번호 아는 게이트만, 아니면 None)다.
    `_ps` 는 그 묶음의 프로세스 표 줄들 — 부르는 쪽이 대표나 구성원을 고른 뒤 떼어 낸다."""
    out = {}
    held = getattr(attr, "held", None)
    with held() if held else contextlib.nullcontext():
        keys = [(p, attr.key(p.pid, p.start)[0]) for p in rows]
    for p, k in keys:
        g = out.get(k)
        if g is None:
            g = out[k] = {"key": _gkey(k), "kind": k[0], "iid": k[1] if k[0] in ("issue", "gate") else None,
                          "n": 0, "cpu": 0.0, "rss": 0, "_ps": []}
        g["n"] += 1
        g["cpu"] += p.cpu
        g["rss"] += p.rss
        g["_ps"].append(p)
    return sorted(out.values(), key=lambda g: (-g["cpu"], -g["rss"], g["key"]))


def by_issue(rows, attr):
    """`{N: {"cpu": 코어, "gate": 코어, "n": 프로세스 수}}` — 프로세스가 있는 이슈만. `cpu` 는 머지 게이트 몫을 **포함한** 이슈 합이고
    `gate` 는 그 게이트 몫만이다(이슈 행 툴팁이 둘 다 보인다). 코어 수는 소수 한 자리."""
    acc = {}
    for g in groups(rows, attr):
        if g["iid"] is None or g["kind"] not in ("issue", "gate"):
            continue
        a = acc.setdefault(g["iid"], {"cpu": 0.0, "gate": 0.0, "n": 0})
        a["cpu"] += g["cpu"]
        a["n"] += g["n"]
        if g["kind"] == "gate":
            a["gate"] += g["cpu"]
    return {n: {"cpu": round(a["cpu"] / 100, 1), "gate": round(a["gate"] / 100, 1), "n": a["n"]}
            for n, a in acc.items() if a["n"] > 0}


def load_reply(sampler, attr, low=()):
    """`GET /issues/load` 의 몸 — `{"state", "at", "issues": {"<N>": {cpu, gate, n}}, "low": [N, …]}`.
    `state` 는 수집기의 프로세스 훑기 상태(`off`·`measuring`·`ready`)를 그대로 따르고, 준비되기 전에는 `issues` 가 빈 값이다.
    작업자에서는 열쇠에 번호와 `s:<id8>` 이 섞인다(`far_reply`)."""
    state = sampler.view()["procs"]["state"]
    ptab = sampler.proc_table() if state == "ready" else {"at": None, "rows": ()}
    got = by_issue(ptab["rows"], attr)
    return {"state": state, "at": ptab["at"], "issues": {str(n): got[n] for n in sorted(got, key=lambda n: (isinstance(n, str), n))}, "low": sorted(low)}


# ── 다른 PC ─────────────────────────────────────────────────────────────────

FAR_ATTR = Attr(issue_of_job=lambda id8: f"s:{id8}")        # 작업자의 매기는 이 — 세션 번호까지만 안다


def far_reply(sampler=None):
    """작업자: 동사 `load` 의 답 — `load_reply` 와 같은 꼴이고 `issues` 의 열쇠가 이슈 번호(워크트리·게이트)이거나 `s:<id8>`(세션)이다."""
    import boxstat
    import issuelow
    if sampler is None:
        sampler = boxstat.SAMPLER
        boxstat.start_thread()
    sampler.procs_wanted()
    return load_reply(sampler, FAR_ATTR, issuelow.lowered())


def _known_pcs():
    """거울을 못 훑을 때 세션 행에 적힌 다른 PC — DB 도 못 읽으면 빈 목록."""
    import tracker
    try:
        conn = tracker.connect()
        try:
            return [r[0] for r in conn.execute("SELECT DISTINCT pc FROM issue_session WHERE pc<>'' ORDER BY pc")]
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return []


class Far:
    """관제소: 다른 PC 마다의 마지막 `load` 답. `ask(pc) -> dict` 는 시험이 갈아 끼운다. 묻는 스레드는 PC 마다 많아야 하나다."""

    def __init__(self, ask=None, clock=time.monotonic):
        self._ask, self._clock, self._lock = ask or self._far, clock, threading.Lock()
        self._got, self._asked, self._busy = {}, {}, set()       # pc → (받은 때, 답) · 물은 때 · 묻는 중

    @staticmethod
    def _far(pc):
        import farside
        return farside.ask(pc, "load", {}, timeout=FAR_WAIT_S)[0]

    def _pull(self, pc):
        try:
            got = self._ask(pc)
            if got.get("state") == "ready" and isinstance(got.get("issues"), dict):
                with self._lock:
                    self._got[pc] = self._clock(), got
        except Exception:  # noqa: BLE001 — 못 읽은 것은 묵은 값이 말한다(`view`)
            pass
        finally:
            with self._lock:
                self._busy.discard(pc)

    def view(self, pc):
        """`(지금 쓸 답 | None, 모르나)` — 기다리지 않는다. 보기 시작한 지 `FAR_KEEP_S` 안에는 모르는 것이 아니라
        재는 중이다. 그동안 줄 값은 `FAR_KEEP_S` 안에 받은 것뿐이다 — 한참 뒤에 다시 연 목록에 옛 값이 지금 값으로 서지 않게."""
        now = self._clock()
        with self._lock:
            hit, last = self._got.get(pc), self._asked.get(pc)
            first = last is None or now - last[1] > FAR_KEEP_S          # 아무도 안 보던 동안은 안 물었다 — 「모름」이 아니다
            start = now if first else last[0]
            go = pc not in self._busy and (first or now - last[2] >= FAR_ASK_S)
            self._asked[pc] = start, now, now if go else last[2] if last else now
            if go:
                self._busy.add(pc)
        if go:
            threading.Thread(target=self._pull, args=(pc,), name=f"far-load-{pc}", daemon=True).start()
        if now - max(start, hit[0] if hit else start) > FAR_KEEP_S:
            return None, True
        return hit[1] if hit and now - hit[0] <= FAR_KEEP_S else None, False

    def add(self, got, attr=ATTR):
        """`load_reply` 의 답에 다른 PC 의 몫을 더한다 — 이슈마다 `pcs`(PC → 코어), 못 읽은 PC 의 산 세션이 붙은 이슈는 `unknown` `{"<N>": "<PC>"}`.
        산 목록을 못 읽은 PC 의 세션은 DB 의 세션 행으로 안다. 다른 PC 가 없으면 받은 것 그대로다."""
        import mirror
        import pcmark
        import sessguard
        if not pcmark.far():
            return got
        try:
            pcs = [pc for pc in mirror.pcs() if pc != mirror.LOOP]
        except mirror.Unreadable:
            pcs = _known_pcs()
        issues, unknown, lost = got["issues"], {}, set()
        with attr.held():
            for pc in pcs:
                far, dark = (None, True) if sessguard.away_why(pc) else self.view(pc)
                if dark:
                    lost.add(pc)
                for k, v in (far or {}).get("issues", {}).items():
                    n = attr.issue(k[2:]) if k.startswith("s:") else int(k)
                    if n is None:
                        continue
                    a = issues.setdefault(str(n), {"cpu": 0.0, "gate": 0.0, "n": 0})
                    for c in ("cpu", "gate", "n"):
                        a[c] = round(a[c] + v[c], 1)
                    at = a.setdefault("pcs", {})
                    at[pc] = round(at.get(pc, 0) + v["cpu"], 1)
            for pc in sorted(lost):
                rows = mirror.live(pc).rows
                if rows is None:
                    try:
                        rows = sessguard._maybe_shown(pc)
                    except sessguard.RegistryError:         # DB 도 못 읽는다 — 이름 댈 이슈가 없다
                        rows = ()
                for r in rows:
                    n = attr.issue(r.get("bg") or str(r.get("sid"))[:8])
                    if n is not None:
                        unknown[str(n)] = pc
        return {**got, "unknown": unknown}


FAR = Far()
