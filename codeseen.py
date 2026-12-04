"""본 기록과 본 뒤 범위(이슈 #1374 — spec 5.4, 결정 30·31·32·48~54·56·81·83·89·90·95, C40).

「봤다」는 원격 브랜치 변경 화면 GET 이 그린 끝 커밋 sha 하나다(결정 48). 기록은 트래커 표 둘에 둔다 —
`code_seen`(브랜치마다 이력, 최근 `SEEN_HISTORY` 줄)과 `code_seen_hold`(브랜치마다 한 줄, 「되돌리기」 뒤 그 끝까지
적지 않는 보류 — 결정 89). **저장소에는 아무것도 쓰지 않는다**(ref 를 만들지 않는다, 결정 49). 여기의 git 은
모두 읽기(`rev-list`·`diff`·`log`·`merge-base`·`rev-parse`)다.

범위 계산의 명령은 spec 5.4 그대로다. 「develop」 자리는 늘 `origin/<base>` 이다 — 원격 브랜치를 원격 기준과
견준다. 셈(`Counts`)만 (저장소, 본 sha, 끝 sha) 키 캐시에 둔다(결정 81 — 두 sha 가 같으면 값도 같아 만료가
없다). 파일 목록은 담지 않는다 — 화면이 주소의 from·to 로 다시 세운다(결정 85).

이 모듈은 `codeview` 를 import 하지 않는다 — `codeview` 가 이것을 쓴다.
"""
import contextlib
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field

import config
import gitlog
import remotebranch
import tracker
import ui

MODES = ("since", "again", "last", "base")
COUNTS_BUDGET_SEC = 1.0     # `/code/seen-counts` 한 번의 셈 시간 예산 — 넘긴 브랜치는 빼고 낸다
FIRST_PARENT_MAX = 5000     # 「따라잡았다」 판정이 훑는 develop 첫 부모 줄 길이(결정 53)

_SHA40 = re.compile(r"^[0-9a-f]{40}$")
_SHA_ANY = re.compile(r"^[0-9a-f]{4,40}$")

NOTE_FROM = "본 커밋 {sha} 를 이 저장소에서 찾지 못했다 — 처음 보는 브랜치처럼 보인다"
NOTE_TO = "그린 끝 커밋 {sha} 를 찾지 못했다"


# ── 표 읽고 쓰기 ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Seen:
    id: int
    sha: str
    at: str


@contextlib.contextmanager
def _tx(conn):
    """쓰기 한 묶음을 한 거래로 — 부른 쪽이 이미 거래 안이면 그 거래에 얹는다(커밋은 부른 쪽 몫)."""
    own = not conn.in_transaction
    if own:
        conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        if own:
            conn.rollback()
        raise
    if own:
        conn.commit()


def _check_sha(sha):
    if not _SHA40.match(sha or ""):
        raise ValueError(f"sha 는 40자 소문자 16진이어야 한다: {str(sha)[:60]!r}")


def history(conn, repo, branch):
    """그 브랜치의 본 기록 — 오래된 것 → 새것."""
    rows = conn.execute("SELECT id, sha, at FROM code_seen WHERE repo=? AND branch=? ORDER BY id",
                        (repo, branch)).fetchall()
    return [Seen(int(r[0]), r[1], r[2]) for r in rows]


def latest(conn, repo):
    """그 저장소 브랜치마다 맨 끝 본 기록 — {브랜치: Seen}. /o·랜딩 줄이 브랜치 수백 개를 한 질의로 읽는다."""
    rows = conn.execute("SELECT c.branch, c.id, c.sha, c.at FROM code_seen c JOIN "
                        "(SELECT branch, MAX(id) AS m FROM code_seen WHERE repo=? GROUP BY branch) t "
                        "ON c.branch = t.branch AND c.id = t.m WHERE c.repo=?", (repo, repo)).fetchall()
    return {r[0]: Seen(int(r[1]), r[2], r[3]) for r in rows}


def held(conn, repo, branch):
    """보류 sha 또는 ""."""
    row = conn.execute("SELECT sha FROM code_seen_hold WHERE repo=? AND branch=?", (repo, branch)).fetchone()
    return row[0] if row else ""


def _last(conn, repo, branch):
    row = conn.execute("SELECT id, sha, at FROM code_seen WHERE repo=? AND branch=? ORDER BY id DESC LIMIT 1",
                       (repo, branch)).fetchone()
    return Seen(int(row[0]), row[1], row[2]) if row else None


def _append(conn, repo, branch, sha):
    """(거래 안) 맨 끝이 같은 sha 면 그 id, 아니면 한 줄 더하고 `SEEN_HISTORY` 넘는 오래된 줄을 지운다."""
    last = _last(conn, repo, branch)
    if last is not None and last.sha == sha:
        return last.id
    cur = conn.execute("INSERT INTO code_seen(repo, branch, sha, at) VALUES(?,?,?,?)",
                       (repo, branch, sha, tracker._now()))
    conn.execute("DELETE FROM code_seen WHERE repo=? AND branch=? AND id NOT IN "
                 "(SELECT id FROM code_seen WHERE repo=? AND branch=? ORDER BY id DESC LIMIT ?)",
                 (repo, branch, repo, branch, remotebranch.SEEN_HISTORY))
    return int(cur.lastrowid)


def _behind(path, sha, last):
    """`sha` 가 맨 끝 본 기록 `last` 의 조상인가 — 못 재면(커밋 없음 등) False(적는 쪽으로 둔다)."""
    if not path or last is None or last.sha == sha:
        return False
    try:
        rc, _out, _err = gitlog._run(path, "merge-base", "--is-ancestor", sha, last.sha)
    except gitlog.GitError:
        return False
    return rc == 0


def record(conn, repo, branch, sha, *, path=None):
    """변경 화면 GET 이 그린 끝 `sha` 를 적는다(결정 49·50). 보류 sha 와 같으면 안 적고 None. 보류가 있고
    다르면(끝이 움직였다) 보류를 지우고 적는다. 맨 끝 줄과 같은 sha 면 줄을 더하지 않고 그 id.

    `path`(저장소 경로)를 주면 `sha` 가 맨 끝 본 기록의 조상일 때 적지 않고 맨 끝 줄 id 를 낸다 — 옛 탭·되살린
    탭·옛 `to` 를 실은 「변경」 칩이 본 기록을 뒤로 돌려 이미 본 커밋이 「본 뒤 올라온 것」으로 되살아나지 않게
    (머지 전 리뷰). 보류도 그대로 둔다(끝이 움직인 것이 아니다). 강제로 덮어쓴 끝은 조상이 아니라 적는다.

    조상 판정 git 은 쓰기 거래 밖에서 돈다(머지 전 재리뷰 — 안에서 돌면 최대 60초 트래커 쓰기 잠금을 쥔다). 거래
    안에서 맨 끝 줄이 판정 때와 같은지 다시 보고, 그사이 바뀌었으면 바뀐 줄로 다시 판정한다(세 번째에도 바뀌면
    판정 없이 적는다)."""
    _check_sha(sha)
    for left in (2, 1, 0):
        seen_last = _last(conn, repo, branch)
        behind = _behind(path, sha, seen_last)
        with _tx(conn):
            hold = held(conn, repo, branch)
            if hold == sha:
                return None
            last = _last(conn, repo, branch)
            if last != seen_last and left:
                continue
            if behind and last == seen_last:
                return last.id
            if hold:
                conn.execute("DELETE FROM code_seen_hold WHERE repo=? AND branch=?", (repo, branch))
            return _append(conn, repo, branch, sha)


def undo(conn, repo, branch, row_id, to):
    """「되돌리기」(결정 89) — `row_id` 가 그 브랜치 맨 끝 줄이고 sha 가 `to` 일 때만 그 줄을 지우고 보류(`to`)를
    적는다. 아니면 아무것도 안 바꾸고 False."""
    with _tx(conn):
        last = _last(conn, repo, branch)
        if last is None or last.id != row_id or last.sha != to:
            return False
        conn.execute("DELETE FROM code_seen WHERE id=?", (row_id,))
        conn.execute("INSERT INTO code_seen_hold(repo, branch, sha, at) VALUES(?,?,?,?) "
                     "ON CONFLICT(repo, branch) DO UPDATE SET sha=excluded.sha, at=excluded.at",
                     (repo, branch, to, tracker._now()))
        return True


def mark(conn, repo, branch, to):
    """「지금 본 것으로 적기」 — 보류를 지우고 `to` 를 이력에 더한다(같으면 그 줄 id)."""
    _check_sha(to)
    with _tx(conn):
        conn.execute("DELETE FROM code_seen_hold WHERE repo=? AND branch=?", (repo, branch))
        return _append(conn, repo, branch, to)


# ── 범위 ────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Range:
    mode: str       # since · again · last · base
    frm: str
    to: str
    note: str = ""  # 결정 51 의 못 찾음 문장(둘이면 줄바꿈으로 잇는다) 또는 ""


def _first(q, k):
    v = (q or {}).get(k) or [""]
    return (v[0] if isinstance(v, list) else v) or ""


def _find(path, raw):
    """주소·기록의 sha 를 이 저장소 커밋 전체 sha 로. 16진 모양이 아니거나 없으면 "" — 모양이 아니면 git 0회."""
    if not _SHA_ANY.match(raw or ""):
        return ""
    try:
        return gitlog.resolve(path, raw)
    except gitlog.NotFound:
        return ""


def _base_ref(spec):
    return f"origin/{spec['base']}"


def _first_parent(path, sha):
    """첫 부모 sha — 뿌리 커밋이면 자기 자신(빈 범위)."""
    rc, out, _err = gitlog._run(path, "rev-parse", "--verify", "--quiet", f"{sha}^1")
    return out.strip() if rc == 0 and out.strip() else sha


def _names(out):
    return [p for p in out.replace("\n", "\0").split("\0") if p]


def _diff_names(path, frm, to):
    return _names(gitlog._git(path, "diff", "--name-only", "-z", frm, to, "--"))


def _start(spec, mode, to):
    """처음 규칙의 두 칸 — `base` 면 갈라진 곳, `last` 면 첫 부모."""
    path = spec["path"]
    if mode == "base":
        return gitlog._git(path, "merge-base", _base_ref(spec), to).strip()
    return _first_parent(path, to)


def _first_visit(spec, to):
    """결정 30 — 갈라진 뒤 파일 수가 1~`FILES_MAX` 면 `base`, 아니면(0·넘침·갈라진 곳 없음) `last`."""
    try:
        mb = _start(spec, "base", to)
        n = len(_diff_names(spec["path"], mb, to)) if mb else 0
    except gitlog.GitError:
        n = 0
    if 1 <= n <= remotebranch.FILES_MAX:
        return "base", mb
    return "last", _start(spec, "last", to)


def resolve_range(spec, branch, tip, q, hist):
    """결정 30·51 — 변경 화면이 그릴 범위. `tip` 은 지금 `origin/<브랜치>` 전체 sha, `hist` 는 `history()`.

    주소 `to` 가 있으면 그 끝(못 찾으면 문장을 달고 `tip`), 없으면 `tip`. 주소 `mode` 가 `last`·`base` 면 그 칸,
    `from` 이 있으면 그 sha 에서(`mode` 가 `again` 이 아니면 `since`, 못 찾으면 문장을 달고 처음 규칙). 주소가
    비었으면 이력 맨 끝 줄 → `since`, 맨 끝이 그 끝과 같으면 `again`(끝 앞 줄 → 끝 줄). 이력이 없거나 `again`
    의 앞 줄이 없으면 처음 규칙(`_first_visit`)이다."""
    path = spec["path"]
    notes = []
    raw_to = _first(q, "to")
    to = tip
    if raw_to:
        found = _find(path, raw_to)
        if found:
            to = found
        else:
            notes.append(NOTE_TO.format(sha=raw_to[:10]))
    mode = _first(q, "mode")
    mode = mode if mode in MODES else ""
    note = "\n".join(notes)

    def fallback(extra=""):
        m, frm = _first_visit(spec, to)
        return Range(m, frm, to, "\n".join(n for n in (note, extra) if n))

    if mode in ("last", "base"):
        try:
            return Range(mode, _start(spec, mode, to), to, note)
        except gitlog.GitError:
            return fallback()
    raw_from = _first(q, "from")
    if raw_from:
        frm = _find(path, raw_from)
        if not frm:
            return fallback(NOTE_FROM.format(sha=raw_from[:10]))
        return Range("again" if mode == "again" else "since", frm, to, note)
    if not hist:
        return fallback()
    last = hist[-1]
    if last.sha != to:
        frm = _find(path, last.sha)
        if not frm:
            return fallback(NOTE_FROM.format(sha=last.sha[:10]))
        return Range("since", frm, to, note)
    if len(hist) < 2:
        return fallback()
    frm = _find(path, hist[-2].sha)
    if not frm:
        return fallback(NOTE_FROM.format(sha=hist[-2].sha[:10]))
    return Range("again", frm, to, note)


# ── 나누기 · 까닭 ────────────────────────────────────────────────────────────

REASON_MOVED = "브랜치를 {base} 의 커밋으로 옮겼다"
REASON_CAUGHT_UP = "브랜치가 {base} 을 따라잡았다"
REASON_MERGED = "이 브랜치가 {base} 에 합쳐졌다"
REASON_DEV_MERGED_IN = "{base} 을 이 브랜치로 머지했다"


@dataclass(frozen=True)
class Split:
    forced: bool                # 본 커밋이 끝의 조상이 아니다(결정 52)
    missing: list               # 강제로 빠진 커밋 sha(`rev-list <to>..<frm>`), `FILES_MAX` 까지
    only: list                  # 이 브랜치에만 있는 커밋이 바꾼 파일, `FILES_MAX` 까지
    dev: list                   # 나머지 파일(develop 에도 있는 커밋이 바꾼 것), `FILES_MAX` 까지
    commits: list               # 이 브랜치에만 있는 커밋 sha(머지 커밋 뺌), `FILES_MAX` 까지
    reason: str                 # `only` 가 비고 범위에 커밋이 있을 때 결정 53 의 까닭 문장, 아니면 ""
    missing_total: int = 0
    only_total: int = 0
    dev_total: int = 0
    commits_total: int = 0
    total: int = 0              # 범위의 커밋 전부(`rev-list --count <frm>..<to>`, 머지 포함 — 결정 54)


def _is_ancestor(path, a, b):
    rc, _out, err = gitlog._run(path, "merge-base", "--is-ancestor", a, b)
    if rc in (0, 1):
        return rc == 0
    raise gitlog.GitError(err.strip().splitlines()[-1] if err.strip() else f"종료코드 {rc}")


def _rev_list(path, *args):
    return gitlog._git(path, "rev-list", *args).split()


def _reason(path, base, base_ref, forced, to, total):
    in_dev = _is_ancestor(path, to, base_ref)
    if forced and in_dev:
        return REASON_MOVED.format(base=base)
    if not total:
        return ""
    if in_dev:
        line = _rev_list(path, "--first-parent", f"--max-count={FIRST_PARENT_MAX}", base_ref)
        if not forced and to in line:
            return REASON_CAUGHT_UP.format(base=base)
        return REASON_MERGED.format(base=base)
    return REASON_DEV_MERGED_IN.format(base=base)


def split(spec, frm, to, base):
    """결정 52·53 — 본 커밋 `frm` 에서 끝 `to` 까지를 나눈다. `base` 는 기준 브랜치 이름(`develop`)이고
    git 자리는 `origin/<base>` 다. 파일은 `diff --name-only <frm> <to>`(강제면 본 커밋 대 지금 끝)이고, 그중
    「이 브랜치에만 있는 커밋」(`rev-list --no-merges <frm>..<to> --not origin/<base>`)이 `log --name-only` 로
    건드린 것이 `only`, 나머지가 `dev` 다 — 두 목록의 합이 늘 파일 전부다(결정 31)."""
    _check_sha(frm)
    _check_sha(to)
    path = spec["path"]
    base_ref = f"origin/{base}"
    forced = not _is_ancestor(path, frm, to)
    missing = _rev_list(path, f"{to}..{frm}") if forced else []
    own = _rev_list(path, "--no-merges", f"{frm}..{to}", "--not", base_ref)
    total = int(gitlog._git(path, "rev-list", "--count", f"{frm}..{to}").strip() or 0)
    files = _diff_names(path, frm, to)
    touched = set()
    if own:
        touched = set(_names(gitlog._git(path, "log", "--no-merges", "--name-only", "-z", "--format=",
                                         f"{frm}..{to}", "--not", base_ref, "--")))
    only = [p for p in files if p in touched]
    dev = [p for p in files if p not in touched]
    reason = "" if only else _reason(path, base, base_ref, forced, to, total)
    cap = remotebranch.FILES_MAX
    return Split(forced=forced, missing=missing[:cap], only=only[:cap], dev=dev[:cap], commits=own[:cap],
                 reason=reason, missing_total=len(missing), only_total=len(only), dev_total=len(dev),
                 commits_total=len(own), total=total)


# ── 셈 · 셈 캐시 ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Counts:
    commits: int        # 범위의 커밋 전부(머지 포함) — 변경 화면 「커밋 N개」와 같은 수(결정 54)
    files: int          # 범위의 파일 전부 = 두 목록의 합(결정 31)
    own_files: int      # 이 브랜치에만 있는 커밋이 바꾼 파일
    k: str              # forced · new(이 브랜치 몫 ≥ 1) · dev(커밋은 있으나 모두 develop 것) · none(커밋 0)
    missing: int = field(default=0)     # 강제로 빠진 커밋 수 — 상태 글이 말한다


_MU = threading.Lock()
_COUNTS = OrderedDict()     # (저장소, frm, to) → Counts — 가장 오래 안 쓴 것이 앞


def _reset():
    """셈 캐시 비우기 — 콘솔 재시작과 같다(시험용)."""
    with _MU:
        _COUNTS.clear()


def _ckey(spec, frm, to):
    return (spec.get("key") or spec["path"], frm, to)


def cached_counts(spec, frm, to):
    """캐시에 있으면 그 셈(쓴 것으로 앞당긴다), 없으면 None — git 0회."""
    key = _ckey(spec, frm, to)
    with _MU:
        hit = _COUNTS.get(key)
        if hit is not None:
            _COUNTS.move_to_end(key)
        return hit


def _kind(s):
    if s.forced:
        return "forced"
    if s.commits_total:
        return "new"
    return "dev" if s.total else "none"


def compute_counts(spec, frm, to):
    """셈을 캐시에서, 없으면 `split` 으로 세어 넣는다(결정 81 — `COUNTS_MAX` 넘으면 가장 오래 안 쓴 것부터,
    만료 없음)."""
    hit = cached_counts(spec, frm, to)
    if hit is not None:
        return hit
    s = split(spec, frm, to, spec["base"])
    c = Counts(commits=s.total, files=s.only_total + s.dev_total, own_files=s.only_total, k=_kind(s),
               missing=s.missing_total)
    key = _ckey(spec, frm, to)
    with _MU:
        _COUNTS[key] = c
        _COUNTS.move_to_end(key)
        while len(_COUNTS) > remotebranch.COUNTS_MAX:
            _COUNTS.popitem(last=False)
    return c


def counts_text(c):
    """/o·랜딩 원격 줄 둘째 줄의 상태 글(결정 56·31 꼴)."""
    if c.k == "none":
        return "본 뒤 새 커밋 없음"
    if c.k == "dev":
        return f"본 뒤 develop 커밋만 들어옴({c.commits:,}개)"
    if c.k == "forced":
        return f"강제로 바뀜 · 빠진 커밋 {c.missing:,}개" + (f" · 본 뒤 {c.commits:,}커밋" if c.commits else "")
    tail = f"(이 브랜치 {c.own_files:,})" if c.own_files != c.files else ""
    return f"본 뒤 {c.commits:,}커밋 · {c.files:,}파일{tail}"


def counts_html(c):
    return f'<span class="seenc">{ui.esc(counts_text(c))}</span>'


def _row(c):
    return {"html": counts_html(c), "k": c.k, "commits": c.commits, "files": c.files, "own_files": c.own_files}


def counts_json(q):
    """GET `/code/seen-counts?repo=<키>&b=<origin/x>&b=…` 몸 — (code, dict). 값은 브랜치 이름 → `{"html", "k",
    "commits", "files", "own_files"}`. 본 기록 맨 끝 sha 와 지금 `origin/<b>` 로 센다. 캐시에 있는 것을 먼저
    모두 싣고, 없는 것은 예산(`COUNTS_BUDGET_SEC`, 단조 시계) 안에서 차례로 센다 — 센 뒤 예산을 넘겼으면 그
    브랜치는 빼고(값은 캐시에 남아 다음 물음에 실린다) 남은 것은 세지 않는다. 목록에 없는 원격 이름·본 기록이
    없는 브랜치·끝이나 본 커밋을 못 찾는 브랜치는 늘 빠진다. 모르는 저장소 404, 팀 모드 404."""
    if config.is_team():
        return 404, {"error": "없는 주소"}
    key = _first(q, "repo")
    spec = config.merge_repo(key)
    if spec is None:
        return 404, {"error": "모르는 저장소"}
    spec = dict(spec, key=key)
    path = spec["path"]
    want = []
    for b in (q or {}).get("b") or []:
        if b and b not in want and b.startswith("origin/") and remotebranch.listed(spec, b):
            want.append(b)
    pairs = []
    conn = tracker.connect()
    try:
        for b in want:
            hist = history(conn, key, b)
            if hist:
                pairs.append((b, hist[-1].sha))
    finally:
        conn.close()
    out, todo = {}, []
    for b, seen in pairs:
        try:
            to = gitlog.resolve(path, b)
        except (gitlog.NotFound, gitlog.GitError):
            continue
        frm = _find(path, seen)
        if not frm:
            continue
        hit = cached_counts(spec, frm, to)
        if hit is not None:
            out[b] = _row(hit)
        else:
            todo.append((b, frm, to))
    t0 = time.monotonic()
    for b, frm, to in todo:
        if time.monotonic() - t0 >= COUNTS_BUDGET_SEC:
            break
        try:
            c = compute_counts(spec, frm, to)
        except gitlog.GitError:
            continue
        if time.monotonic() - t0 > COUNTS_BUDGET_SEC:
            break
        out[b] = _row(c)
    return 200, out


# ── 되돌리기 · 적기 POST ─────────────────────────────────────────────────────

def handle_post(action, form):
    """POST `/code/seen/undo`·`/code/seen/mark` 몸(결정 89) — (code, 돌아갈 앱 경로 또는 글). `action` 은 `undo`·`mark`.
    칸: `repo`·`branch`(`origin/<x>`)·`to`(40자 sha)·`back`(+ undo 는 `row` = 그 브랜치 맨 끝 이력 줄 id). 모르는 저장소
    404, 칸 꼴이 틀리면 400. `back` 은 `auth.safe_next` 를 그대로 지나는 값만이고, 아니면 그 브랜치 변경 화면이다.
    undo 의 줄이 맨 끝이 아니거나 sha 가 `to` 가 아니면 아무것도 안 바꾸고 그대로 303 이다(다른 탭이 먼저 바꿨다).
    팀 모드 판정은 부르는 쪽(console) 몫이다. 토큰도 부르는 쪽이 잰다."""
    import urllib.parse

    import auth
    first = lambda k: (form.get(k) or [""])[0]  # noqa: E731
    key, branch, to = first("repo"), first("branch"), first("to")
    if action not in ("undo", "mark"):
        return 404, "없는 주소다"
    if config.merge_repo(key) is None:
        return 404, "모르는 저장소다"
    if not branch.startswith("origin/") or len(branch) > 200 or not _SHA40.match(to):
        return 400, "브랜치(origin/…)와 끝 커밋(40자 sha)이 있어야 한다"
    row = first("row")
    if action == "undo" and not row.isdigit():
        return 400, "되돌릴 이력 줄 번호가 없다"
    raw_back = first("back")
    back = (raw_back if raw_back and auth.safe_next(raw_back) == raw_back
            else f"/code/{urllib.parse.quote(key, safe='')}/{urllib.parse.quote(branch, safe='')}/changes")
    conn = tracker.connect()
    try:
        if action == "undo":
            undo(conn, key, branch, int(row), to)
        else:
            mark(conn, key, branch, to)
    finally:
        conn.close()
    return 303, back
