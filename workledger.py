"""workledger — 회차의 태스크 원장 읽기(이슈 #1024 spec 5.4·5.5). 세션 목록(`sessionsteps`)이 쓴다.

원장은 셋이다. ① SDD 진척 파일 `.superpowers/sdd/*/progress.md` — 도는 세션은 워크트리에서, 머지된
회차는 머지 일꾼이 뜬 사본(`ledger_copy`)에서 ② 인계 문서 `HANDOFF.md` 의 `| # | 태스크 | 상태 |` 표 —
도는 세션은 워크트리에서, 지난 회차는 git 기록에서 — 인계 스냅숏 ref `refs/handoff/<브랜치>` 사슬이 먼저고,
옛 방식(브랜치에 커밋한 HANDOFF.md, `--full-history`)도 함께 읽는다(이슈 #1136) ③ 조정 이슈 계획 원장(`ledger.py`).
**짐작으로 채우지 않는다** — 못 읽은 줄은 `bad` 로 돌려주고 화면이 「원장 N줄을 못 읽었다」로 낸다.

워크트리는 잡 `state.json` 의 `cwd` 로 못 찾는다(발사 디렉터리다 — 2026-10-12 실측). 저장소마다
`git worktree list --porcelain` 에서 폴더 이름이 `i<이슈>-…`·`i<이슈>x…` 인 것을 찾는다."""
import contextlib
import glob
import hashlib
import os
import re
import sqlite3
import subprocess
import threading
from typing import NamedTuple

import cache
import config
import ledger
import mdrender

# hooks/context-budget-guard.py:91-100 에서 옮겼다 — relay.LEDGER_LINE 은 재시도 줄을 완료로 세서 쓰지 않는다.
_LEAD = r"[ \t]*(?:[-*+>][ \t]*)*\**[ \t]*"
TASK_DONE_RE = re.compile(r"^" + _LEAD + r"Task (\d+)\**[ \t]*:[ \t]*complete", re.M)
TASK_MENTION_RE = re.compile(r"^" + _LEAD + r"Task (\d+)\**[ \t]*:", re.M)
PLAN_TASK_RE = re.compile(r"^#{1,6}[ \t]+Task (\d+)\b", re.M)
PLAN_REF_RE = re.compile(r"plan:\s*(\S+\.md)")
# 옛 재시도 줄 `Task 8 fix round 1: complete` — 태스크 8 의 언급이다(완료가 아니다, spec 5.4).
FIX_RE = re.compile(r"^" + _LEAD + r"Task (\d+) fix round \d+\**[ \t]*:", re.M)
_TASK_LINE_RE = re.compile(r"^" + _LEAD + r"Task \d+")
_PLAN_NAME_RE = re.compile(r"^#{1,6}[ \t]+Task (\d+)\b[ \t]*[:.]?[ \t]*(.*)$", re.M)
_COMMITS_RE = re.compile(r"commits\s+[0-9a-f]{7,40}\.\.([0-9a-f]{7,40})")
HANDOFF_HEAD = ("#", "태스크", "상태")
_HANDOFF_STATE = {"✅": "d", "🔶": "c", "⬜": "t"}
_COORD_STATE = {"닫힘": "d", "머지": "d", "발사": "c", "막힘": "c", "대기": "t", "계획": "t", "버림": "s"}
_ISSUE_TAG_RE = re.compile(r"\[#(\d+)\]")
SDD_GLOB = (".superpowers", "sdd", "*", "progress.md")
GIT_TIMEOUT_S = 10
WORKTREE_TTL_S = 30


class GitError(Exception):
    """git 을 못 읽었다(시간 초과 포함) — 「인계 기록 없음」이 아니다."""


class Task(NamedTuple):
    key: str
    name: str
    state: str
    src: str
    mid: bool = False
    commit: str = ""


class Ledger(NamedTuple):
    tasks: tuple
    bad: tuple
    src: str
    plan: str = ""


def parse_sdd(text, plan_text="", file=""):
    names = {m.group(1): m.group(2).strip() for m in _PLAN_NAME_RE.finditer(plan_text or "")}
    order = list(names)
    state, commit, bad = {}, {}, []
    for no, line in enumerate((text or "").splitlines(), 1):
        m = TASK_DONE_RE.match(line)
        if m:
            k = m.group(1)
            state[k] = "d"
            c = _COMMITS_RE.search(line)
            if c:
                commit[k] = c.group(1)
        else:
            m = TASK_MENTION_RE.match(line) or FIX_RE.match(line)
            if m:
                state.setdefault(m.group(1), "c")
            elif _TASK_LINE_RE.match(line):
                bad.append((file, no, line.strip()))
                continue
            else:
                continue
        if m.group(1) not in order:
            order.append(m.group(1))
    ref = PLAN_REF_RE.search((text or "").split("\n", 1)[0])
    tasks = tuple(Task(k, names.get(k) or f"Task {k}", state.get(k, "t"), "sdd", False, commit.get(k, ""))
                  for k in sorted(order, key=lambda k: int(k)))
    return Ledger(tasks, tuple(bad), "sdd", ref.group(1) if ref else "")


def parse_handoff(text, file=""):
    lines = (text or "").splitlines()
    for i, ln in enumerate(lines[:-1]):
        if ln.lstrip().startswith("|") and tuple(mdrender.md_cells(ln)[:3]) == HANDOFF_HEAD \
                and mdrender.md_is_sep(lines[i + 1]):
            break
    else:
        return Ledger((), (), "handoff")
    tasks, bad = [], []
    for no in range(i + 3, len(lines) + 1):
        ln = lines[no - 1]
        if not ln.lstrip().startswith("|"):
            break
        cells = mdrender.md_cells(ln)
        st = _HANDOFF_STATE.get((cells[2].strip()[:1] if len(cells) >= 3 else ""), "")
        if len(cells) < 3 or not cells[0] or not st:
            bad.append((file, no, ln.strip()))
            continue
        tasks.append(Task(cells[0].replace("**", "").strip(), cells[1].replace("**", "").strip(),
                          st, "handoff"))
    return Ledger(tuple(tasks), tuple(bad), "handoff")


def mark_mid(first, last):
    """같은 회차의 첫 판에 없고 마지막 판에만 있는 태스크에 「중간에 생김」(spec 5.4)."""
    seen = {t.key for t in first.tasks}
    return last._replace(tasks=tuple(t._replace(mid=t.key not in seen) for t in last.tasks))


def coord_tasks(body):
    rows, errs = ledger.parse(ledger.section(body))
    tasks = tuple(Task(r.frag, r.summary, _COORD_STATE.get(r.state, "t"), "coord") for r in rows)
    return Ledger(tasks, tuple(("이슈 본문 계획 원장", n, why) for n, why in errs), "coord")


def _git(repo_path, *args):
    try:
        p = subprocess.run(["git", "-C", repo_path, *args], capture_output=True, text=True,
                           timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GitError(f"{e.__class__.__name__}: {e}") from e
    if p.returncode != 0:
        raise GitError((p.stderr or "").strip()[:200] or f"rc={p.returncode}")
    return p.stdout


def _show(repo_path, rev, rel):
    """`git show <rev>:<rel>` 글. 그 커밋에 그 경로가 없으면 None(정상 — 지운 판·없는 계획서).
    그 밖의 실패(시간 초과·저장소 손상)는 GitError 로 올린다 — 「없음」과 섞으면 실패가 영구 캐시된다(spec 7).
    없음 판정은 오류 문구가 아니라 `ls-tree` 로 한다(로캘에 따라 문구가 바뀐다)."""
    try:
        return _git(repo_path, "show", f"{rev}:{rel}")
    except GitError:
        if not _git(repo_path, "ls-tree", "--name-only", "--end-of-options", rev, "--", rel).strip():
            return None
        raise


_LOG_MEMO = {}                            # 저장소 경로 → ((base 커밋 SHA, refs/handoff/* 목록), 판 줄들)
HANDOFF_REF_PREFIX = "refs/handoff/"
SNAPSHOT_WALK_MAX = 500                   # ref 하나에서 거슬러 오르는 판 수 상한
SNAPSHOT_CHUNK = 20                       # 사슬을 한 번의 log 로 읽는 판 수


def _snapshot_lines(repo_path, tip):
    """`refs/handoff/<브랜치>` 사슬의 판 → [(sha, %cI, 제목)] 옛것부터(끝에서 `SNAPSHOT_WALK_MAX` 판까지).
    판 S 의 부모는 첫 판이면 하나(그때 브랜치 HEAD), 그 뒤 판이면 둘(앞 판, 그때 브랜치 HEAD)이다 — 부모 1 을
    따라가되 부모가 하나인 판(첫 판)에서 멈춘다. 그냥 `git log <ref>` 는 부모 2 로 브랜치 이력에 들어간다.
    ref 는 영구 보존이라 수가 계속 는다 — 사슬은 끝 sha 에 대해 불변이므로 **끝 sha 를 키로 영구 캐시**하고,
    거슬러 오르다 캐시된 판을 만나면 거기서 잇는다(새 판 하나면 log 한 번). log 는 `SNAPSHOT_CHUNK` 판씩
    끊어 읽는다 — 한 번에 상한만큼 뽑으면 첫 판 아래 브랜치 커밋까지 출력돼 그 비용을 그대로 낸다(리뷰 Important 3)."""
    newest, sha = [], tip
    while sha and len(newest) < SNAPSHOT_WALK_MAX:
        hit = cache.load(f"wl-snapchain-{SNAPSHOT_WALK_MAX}-{sha}", ttl=float("inf"))
        if hit is not None:
            newest += [tuple(x) for x in reversed(hit[0])]
            break
        out = _git(repo_path, "log", "--first-parent", f"-n{min(SNAPSHOT_CHUNK, SNAPSHOT_WALK_MAX - len(newest))}",
                   "--format=%H%x09%P%x09%cI%x09%s", "--end-of-options", sha, "--")
        start, sha = sha, ""
        for line in out.splitlines():
            cur, parents, at, subj = (line.split("\t", 3) + ["", "", ""])[:4]
            if cur != start:                  # 조각 중간에서도 캐시된 판을 만나면 거기서 잇는다
                hit = cache.load(f"wl-snapchain-{SNAPSHOT_WALK_MAX}-{cur}", ttl=float("inf"))
                if hit is not None:
                    newest += [tuple(x) for x in reversed(hit[0])]
                    sha = ""
                    break
            newest.append((cur, at, subj))
            ps = parents.split()
            sha = ps[0] if len(ps) == 2 else ""
            if not sha:
                break                         # 첫 판 — 그 아래는 브랜치 커밋이다
    got = newest[:SNAPSHOT_WALK_MAX][::-1]
    cache.save(f"wl-snapchain-{SNAPSHOT_WALK_MAX}-{tip}", [list(x) for x in got])
    return got


_SHARE = threading.local()


@contextlib.contextmanager
def shared_heads():
    """이 블록 안(같은 스레드)에서는 저장소의 지금 커밋과 인계 ref 표(`_heads`)를 저장소마다 한 번만 묻는다(이슈 #20668).

    세션 목록이 한 번 지을 때 쓴다 — 회차마다 물으면 같은 두 명령을 3천 번 가까이 부른다. 시간으로 묶지 않는 까닭은 방금 저장한
    인계문이 다음 목록에 바로 서야 해서다. 겹쳐 부르면 바깥 블록의 것을 함께 쓴다. 실패는 기억하지 않는다."""
    if getattr(_SHARE, "heads", None) is not None:
        yield
        return
    _SHARE.heads = {}
    try:
        yield
    finally:
        _SHARE.heads = None


def _heads(repo_path, base):
    """(base 가 가리키는 커밋 SHA, `refs/handoff/*` 의 `이름 끝SHA` 줄들) — `shared_heads` 안이면 저장소마다 한 번만 묻는다."""
    memo = getattr(_SHARE, "heads", None)
    if memo is not None and (repo_path, base) in memo:
        return memo[repo_path, base]
    got = (_git(repo_path, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip(),
           _git(repo_path, "for-each-ref", "--format=%(refname) %(objectname)", HANDOFF_REF_PREFIX))
    if memo is not None:
        memo[repo_path, base] = got
    return got


def handoff_versions(repo_path, base, iid):
    """제목에 `[#iid]` 가 든 인계 판 → [(sha, 커밋 시각 KST, 글)] 시각 순. 원천은 둘이다(이슈 #1136).
    ① 인계 스냅숏 ref `refs/handoff/*` — ref 마다 사슬을 거슬러(`_snapshot_lines`) 판 커밋의 `HANDOFF.md` 를 읽는다.
    ② 옛 방식 — `git log --full-history <base> -- HANDOFF.md`. `--full-history` 가 꼭 있어야 한다 — 기본 단순화는
    브랜치에서 만들었다 지운 파일의 가지를 숨긴다(실측 356→7건). 둘을 합쳐 SHA 로 겹침을 지우고 커밋 시각으로 줄 세운다.
    커밋은 바뀌지 않으므로 판 글은 SHA 를 키로 영구 캐시한다. 지운 커밋(판 없음)은 조용히 건너뛴다.
    두 원천의 판 줄은 base 가 가리키는 커밋 SHA 와 `for-each-ref` 출력(ref 와 끝 SHA)을 키로 기억한다(저장소마다
    마지막 하나) — 이슈 번호는 출력을 읽은 뒤에 거르므로 회차마다 같은 log 를 다시 돌릴 까닭이 없다(목록 첫 조립의
    log 90회·4.7초, #1024 실측). 새 판이 저장되면 ref 끝이 바뀌어 다시 읽는다. 실패(GitError)는 기억하지 않는다."""
    head, refs = _heads(repo_path, base)
    memo = _LOG_MEMO.get(repo_path)
    if memo is not None and memo[0] == (head, refs):
        lines = memo[1]
    else:
        lines, broken = [], False
        for row in refs.splitlines():
            _name, _sp, tip = row.rpartition(" ")
            if not tip:
                continue
            try:
                lines += _snapshot_lines(repo_path, tip)
            except GitError:                  # ref 하나가 깨져도 나머지 판과 옛 경로는 읽는다 — 대신 기억하지 않는다
                broken = True
        out = _git(repo_path, "log", "--full-history", "--reverse", "--format=%H%x09%cI%x09%s",
                   head, "--", "HANDOFF.md")
        lines += [tuple((line.split("\t", 2) + ["", ""])[:3]) for line in out.splitlines()]
        if not broken:
            _LOG_MEMO[repo_path] = ((head, refs), lines)
    got, seen = [], set()
    for sha, at, subj in lines:
        if sha in seen or str(iid) not in _ISSUE_TAG_RE.findall(subj):
            continue
        seen.add(sha)
        key = f"wl-handoff-{sha}"
        hit = cache.load(key, ttl=float("inf"))
        if hit is not None:
            text = hit[0]
        else:
            text = _show(repo_path, sha, "HANDOFF.md")
            if text is None:
                continue                      # 그 커밋이 판을 지웠다
            cache.save(key, text)
        got.append((sha, _kst_of_offset(at), text))
    got.sort(key=lambda v: v[1])              # 안정 정렬 — 같은 초면 읽은 순서(ref 판 → 옛 커밋)를 지킨다
    return got


def _kst_of_offset(iso):
    import datetime as dt
    d = dt.datetime.fromisoformat(iso)
    return d.astimezone(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%dT%H:%M:%S")


def _porcelain(repo_path):
    out, path = [], None
    for line in _git(repo_path, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree "):]
            out.append(path)
    return out


# 이슈의 워크트리 폴더 이름 — `i<이슈>`·`i<이슈>-…`·`i<이슈>x…`·`i<이슈>_…`. 세션 목록과 화면 입구(`links.branch_of_issue`
# 의 폴더 근거, 이슈 #1119)가 이 한 벌을 쓴다. `\d+` 뒤가 숫자가 아니라서 `i11190-…` 은 1119 가 아니라 11190 이다.
FOLDER_RE = re.compile(r"^i(\d+)(?:[-x_].*)?$")


def issue_of_folder(path):
    """워크트리 경로(또는 폴더 이름) → 이슈 번호, 규칙 밖이면 None."""
    m = FOLDER_RE.match(os.path.basename((path or "").rstrip("/")))
    return int(m.group(1)) if m else None


def worktrees_for(iid):
    found, errs = [], []
    for key in sorted(config.MERGE_REPOS):
        repo = config.MERGE_REPOS[key].get("path") or ""
        try:
            got = cache.cached(f"wl-worktrees-{hashlib.sha1(repo.encode()).hexdigest()[:12]}",
                               lambda r=repo: _porcelain(r), ttl=WORKTREE_TTL_S)[0]
        except GitError as e:
            errs.append(f"{key}: {e}")
            continue
        found += [(key, p) for p in got if issue_of_folder(p) == int(iid)]
    return found, errs


def sdd_live(wt_path):
    out = []
    for p in sorted(glob.glob(os.path.join(wt_path, *SDD_GLOB))):
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                out.append((os.path.relpath(p, wt_path), f.read()))
        except OSError:
            continue
    return out


def sdd_copies(conn, iid):
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM ledger_copy WHERE issue_id=? ORDER BY id", (int(iid),))]
    except sqlite3.OperationalError:
        return []                             # 표가 아직 없는 DB(배포 전 라이브 사본·읽기 전용 대조)
    latest = {}
    for r in rows:
        latest[(r["wt_path"], r["file_path"])] = r
    return list(latest.values())


def plan_text(repo_path, base, rel):
    """base 의 계획서 글. 그 경로가 없으면 ""(이름 없이 번호로 그린다), git 실패는 GitError."""
    return _show(repo_path, base, rel) or ""
