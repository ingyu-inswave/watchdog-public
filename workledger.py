"""workledger — 회차의 태스크 원장 읽기(이슈 #1024 spec 5.4·5.5). 세션 목록(`sessionsteps`)이 쓴다.

원장은 셋이다. ① SDD 진척 파일 `.superpowers/sdd/*/progress.md` — 도는 세션은 워크트리에서, 머지된
회차는 머지 일꾼이 뜬 사본(`ledger_copy`)에서 ② 인계 문서 `HANDOFF.md` 의 `| # | 태스크 | 상태 |` 표 —
도는 세션은 워크트리에서, 지난 회차는 git 기록에서 — 인계 스냅숏 ref `refs/handoff/<브랜치>` 사슬이 먼저고,
옛 방식(브랜치에 커밋한 HANDOFF.md, `--full-history`)도 함께 읽는다(이슈 #1136) ③ 조정 이슈 계획 원장(`ledger.py`).
**짐작으로 채우지 않는다** — 못 읽은 줄은 `bad` 로 돌려주고 화면이 「원장 N줄을 못 읽었다」로 낸다.

워크트리는 잡 `state.json` 의 `cwd` 로 못 찾는다(발사 디렉터리다 — 2026-10-12 실측). 저장소마다
`git worktree list --porcelain` 에서 폴더 이름이 `i<이슈>-…`·`i<이슈>x…` 인 것을 찾는다."""
import codecs
import collections
import contextlib
import fnmatch
import glob
import hashlib
import os
import re
import sqlite3
import subprocess
import threading
import time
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
FAR_HANDOFF_REFS = "refs/pc/*/handoff/**"  # 다른 PC 에서 받은 것(이슈 #20676). 브랜치 이름에 `/` 가 든다
SNAPSHOT_WALK_MAX = 500                   # ref 하나에서 거슬러 오르는 판 수 상한
SNAPSHOT_CHUNK = 20                       # 사슬을 한 번의 log 로 읽는 판 수
# API 구동기가 상자에서 가져온 인계문(이슈 #20643)은 `refs/handoff/api/<세션 id 앞 8자>/<브랜치>` 다. `<id8>` 은 관제소가 정한 자리이고
# 그 아래 커밋(제목·날짜·글)은 모두 상자가 지었다. 그래서 어느 이슈의 것인지는 부른 쪽이 준 「붙은 세션」으로만 정한다.
BOX_HANDOFF_PREFIX = HANDOFF_REF_PREFIX + "api/"
BOX_HANDOFF_MAX = 64 * 1024               # 바이트. 상자의 판은 앞의 이만큼만 읽는다
BOX_WALK_MAX = 20                         # 상자의 ref 하나에서 거슬러 오르는 판 수
BOX_REFS_MAX = 10                         # 세션 하나에서 거슬러 오르는 상자의 ref 수(이름 차례)


def _snapshot_lines(repo_path, tip, most=0):
    """`refs/handoff/<브랜치>` 사슬의 판 → [(sha, %cI, 제목)] 옛것부터(끝에서 `most` 판까지, 안 주면 `SNAPSHOT_WALK_MAX`).
    판 S 의 부모는 첫 판이면 하나(그때 브랜치 HEAD), 그 뒤 판이면 둘(앞 판, 그때 브랜치 HEAD)이다 — 부모 1 을
    따라가되 부모가 하나인 판(첫 판)에서 멈춘다. 그냥 `git log <ref>` 는 부모 2 로 브랜치 이력에 들어간다.
    ref 는 영구 보존이라 수가 계속 는다 — 사슬은 끝 sha 에 대해 불변이므로 **끝 sha 를 키로 영구 캐시**하고,
    거슬러 오르다 캐시된 판을 만나면 거기서 잇는다(새 판 하나면 log 한 번). log 는 `SNAPSHOT_CHUNK` 판씩
    끊어 읽는다 — 한 번에 상한만큼 뽑으면 첫 판 아래 브랜치 커밋까지 출력돼 그 비용을 그대로 낸다(리뷰 Important 3)."""
    most = most or SNAPSHOT_WALK_MAX
    newest, sha = [], tip
    while sha and len(newest) < most:
        hit = cache.load(f"wl-snapchain-{most}-{sha}", ttl=float("inf"))
        if hit is not None:
            newest += [tuple(x) for x in reversed(hit[0])]
            break
        out = _git(repo_path, "log", "--first-parent", f"-n{min(SNAPSHOT_CHUNK, most - len(newest))}",
                   "--format=%H%x09%P%x09%cI%x09%s", "--end-of-options", sha, "--")
        start, sha = sha, ""
        for line in out.splitlines():
            cur, parents, at, subj = (line.split("\t", 3) + ["", "", ""])[:4]
            if cur != start:                  # 조각 중간에서도 캐시된 판을 만나면 거기서 잇는다
                hit = cache.load(f"wl-snapchain-{most}-{cur}", ttl=float("inf"))
                if hit is not None:
                    newest += [tuple(x) for x in reversed(hit[0])]
                    sha = ""
                    break
            newest.append((cur, at, subj))
            ps = parents.split()
            sha = ps[0] if len(ps) == 2 else ""
            if not sha:
                break                         # 첫 판 — 그 아래는 브랜치 커밋이다
    got = newest[:most][::-1]
    cache.save(f"wl-snapchain-{most}-{tip}", [list(x) for x in got])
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
    """(base 가 가리키는 커밋 SHA, 인계 ref 의 `이름 끝SHA` 줄들, 그 가운데 상자에서 가져온 줄들) — `shared_heads` 안이면 저장소마다
    한 번만 묻는다. 상자의 줄은 둘째에 안 든다(이슈 #20643) — 제목의 `[#N]` 으로 고르면 남의 이슈에 설 수 있고, 끼면 상자가 판을 가져올
    때마다 log 기억이 버려진다."""
    import commits                            # 화면 모듈까지 딸려 온다
    memo = getattr(_SHARE, "heads", None)
    if memo is not None and (repo_path, base) in memo:
        return memo[repo_path, base]
    far = (FAR_HANDOFF_REFS,) if _far()[0] else ()
    head = _git(repo_path, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip()
    refs, box = [], []
    for ln in _git(repo_path, "for-each-ref", "--format=%(refname) %(objectname)", HANDOFF_REF_PREFIX, *far).splitlines(True):
        name = ln.partition(" ")[0]
        if not fnmatch.fnmatchcase(name, "refs/pc/*/handoff/" + commits.BOX_REFS):      # 다른 PC 에서 받은 상자의 줄은 어느 세션의 것인지 못 가른다
            (box if fnmatch.fnmatchcase(name, HANDOFF_REF_PREFIX + commits.BOX_REFS) else refs).append(ln)
    got = (head, "".join(refs), "".join(box))
    if memo is not None:
        memo[repo_path, base] = got
    return got


def _blob_head(repo_path, oid):
    """그 파일의 앞 `BOX_HANDOFF_MAX` 바이트 — 상자가 큰 파일을 커밋해도 다 받지 않는다."""
    try:
        p = subprocess.Popen(["git", "-C", repo_path, "cat-file", "blob", oid], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL)
    except OSError as e:
        raise GitError(f"{e.__class__.__name__}: {e}") from e
    stop = threading.Timer(GIT_TIMEOUT_S, p.kill)
    stop.start()
    try:
        with p:
            data = p.stdout.read(BOX_HANDOFF_MAX)
            if len(data) == BOX_HANDOFF_MAX:
                p.kill()                      # 뒤가 더 있어도 안 읽는다
                return data
        if p.returncode != 0:
            raise GitError(f"rc={p.returncode}")
        return data
    finally:
        stop.cancel()


def box_head(repo_path, sha):
    """상자의 판 하나의 `HANDOFF.md` → (앞 `BOX_HANDOFF_MAX` 바이트의 글, 전체 바이트). 없거나 안 읽을 것(파일 아님·UTF-8 아님)이거나 git 이
    지면 None — 상자가 지은 판 하나가 화면 전체를 죽이지 않게 한다. 읽은 결과는 SHA 를 키로 영구 캐시한다."""
    key = f"wl-boxhead-{BOX_HANDOFF_MAX}-{sha}"
    hit = cache.load(key, ttl=float("inf"))
    if hit is not None:
        return tuple(hit[0]) if hit[0] else None
    got = None
    try:
        row = _git(repo_path, "ls-tree", "-l", sha, "--", "HANDOFF.md").split()       # mode 종류 oid 크기 이름
        if len(row) >= 5 and row[0] in ("100644", "100755"):
            data, size = _blob_head(repo_path, row[2]), int(row[3])
            # 자른 자리가 글자 한가운데일 수 있다 — 잘랐으면 끝의 덜 온 글자만 버린다
            got = codecs.getincrementaldecoder("utf-8")().decode(data, final=size <= len(data)), size
    except GitError:
        return None
    except ValueError:                        # UTF-8 이 아니다
        pass
    cache.save(key, got)
    return got


def _box_at(at):
    """상자가 지은 커밋 날짜 → KST 시각, 이상한 날짜면 빈 글."""
    try:
        return _kst_of_offset(at)
    except (ValueError, OverflowError):
        return ""


def box_tips(repo_path, boxed):
    """`boxed`(세션 id 앞 8자들)가 상자에서 저장한 인계문의 ref 마다 끝 판 → [(id8, 브랜치, sha, KST 시각)] 새것부터. 글은 `box_head` 가 읽는다.
    `boxed` 가 비면 git 을 부르지 않는다."""
    if not boxed:
        return []
    out = _git(repo_path, "for-each-ref", "--format=%(refname:lstrip=3)%09%(objectname)%09%(committerdate:iso-strict)",
               *(BOX_HANDOFF_PREFIX + bg for bg in sorted(boxed)))
    got = []
    for line in out.splitlines():
        name, sha, at = (line.split("\t") + ["", ""])[:3]
        bg, _sl, branch = name.partition("/")
        if at := _box_at(at):
            got.append((bg, branch, sha, at))
    return sorted(got, key=lambda v: v[3], reverse=True)


def handoff_versions(repo_path, base, iid, boxed=()):
    """제목에 `[#iid]` 가 든 인계 판 → [(sha, 커밋 시각 KST, 글)] 시각 순. 원천은 둘이다(이슈 #1136).
    ① 인계 스냅숏 ref `refs/handoff/*` — ref 마다 사슬을 거슬러(`_snapshot_lines`) 판 커밋의 `HANDOFF.md` 를 읽는다.
    ② 옛 방식 — `git log --full-history <base> -- HANDOFF.md`. `--full-history` 가 꼭 있어야 한다 — 기본 단순화는
    브랜치에서 만들었다 지운 파일의 가지를 숨긴다(실측 356→7건). 둘을 합쳐 SHA 로 겹침을 지우고 커밋 시각으로 줄 세운다.
    커밋은 바뀌지 않으므로 판 글은 SHA 를 키로 영구 캐시한다. 지운 커밋(판 없음)은 조용히 건너뛴다.
    두 원천의 판 줄은 base 가 가리키는 커밋 SHA 와 `for-each-ref` 출력(ref 와 끝 SHA)을 키로 기억한다(저장소마다
    마지막 하나) — 이슈 번호는 출력을 읽은 뒤에 거르므로 회차마다 같은 log 를 다시 돌릴 까닭이 없다(목록 첫 조립의
    log 90회·4.7초, #1024 실측). 새 판이 저장되면 ref 끝이 바뀌어 다시 읽는다. 실패(GitError)는 기억하지 않는다.
    `boxed` 는 `iid` 에 붙은 API 세션의 id 앞 8자들이다(`tracker.box_bgs`, 이슈 #20643). 그 세션의 상자 판은 제목과 상관없이 싣되,
    세션마다 ref `BOX_REFS_MAX` 개에서 `BOX_WALK_MAX` 판씩만 거슬러 오르고 글은 앞부분(`box_head`)이다."""
    head, refs, box = _heads(repo_path, base)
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
    walked = collections.Counter()
    for row in box.splitlines() if boxed else ():
        name, _sp, tip = row.rpartition(" ")
        bg = name[len(BOX_HANDOFF_PREFIX):].partition("/")[0]
        if bg not in boxed or walked[bg] >= BOX_REFS_MAX:
            continue
        walked[bg] += 1
        try:
            chain = _snapshot_lines(repo_path, tip, BOX_WALK_MAX)
        except (GitError, ValueError):
            continue
        for sha, at, _subj in chain:
            if sha in seen:
                continue
            seen.add(sha)
            at = _box_at(at)
            head = box_head(repo_path, sha) if at else None
            if head:
                got.append((sha, at, head[0]))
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


_FAR = {}                                 # (거울 자리, DB 파일) → (읽은 때, 다른 PC 가 있나, `wtread.Far`)
FAR_TTL_S = 1.0


def _far():
    """다른 PC 가 있나(`sessguard.has_far`)와 그 워크트리. 답을 잠깐 쥔다 — 이슈마다 묻는 화면에서도 `mirror/` 를 한 번만 본다."""
    import mirror
    import sessguard
    import tracker
    import wtread
    key, now = (mirror.root(), tracker.DB_PATH), time.monotonic()
    hit = _FAR.get(key)
    if hit is None or now - hit[0] >= FAR_TTL_S:
        try:
            on = sessguard.has_far()
            got = wtread.far_trees() if on else wtread.Far({}, {})
        except sessguard.RegistryError as e:
            on, got = True, wtread.Far({}, {"": str(e)})
        hit = _FAR[key] = (now, on, got)
    return hit[1:]


def far_trees():
    """다른 PC 의 워크트리 `wtread.Far`(이슈 #20676) — 이슈 화면들이 함께 쓴다. 창구에 안 묻고 안 던진다: 목록을 모르는 PC 는 `lost` 에 까닭과 함께
    든다."""
    return _far()[1]


def far_lost(pc):
    """그 PC 의 워크트리 목록을 모르는 까닭, 알면 ''."""
    import mirror
    lost = far_trees().lost
    return lost.get(pc) or lost.get("") or ("" if os.path.isdir(os.path.join(mirror.root(), pc)) else f"{pc} 의 거울이 없다")


def far_folders(iid, pc=None):
    """다른 PC 에 있는 이 이슈의 워크트리 `[WT]`, 슬러그 순. `pc` 를 주면 그 PC 의 것만."""
    return [wt for _slug, wt in sorted(far_trees().trees.items()) if issue_of_folder(wt.path) == int(iid) and pc in (None, wt.pc)]


def sdd_live(wt_path):
    out = []
    for p in sorted(glob.glob(os.path.join(wt_path, *SDD_GLOB))):
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                out.append((os.path.relpath(p, wt_path), f.read()))
        except OSError:
            continue
    return out


_READ = {}                                # `WT.key` → (읽은 시각, `wtread.ledger` 의 사전)


def ledger_of(wt, wait=0.0):
    """다른 PC 의 워크트리의 원장과 인계문 → (`wtread.ledger` 의 사전, 못 읽어 앞서 읽은 것을 낼 때만 그 시각과 까닭, 그 까닭이 안 닿은 것인가). 읽은 적이 없으면
    `livediff.Unknown`. 닿았는데 그 워크트리가 없으면 앞서 읽은 것도 버리고 빈 사전이다."""
    import livediff
    import wtread
    try:
        got = wtread.ledger(wt, wait)
    except livediff.NoWorktree:
        _READ.pop(wt.key, None)
        return {"sdd": [], "handoff": None, "bad": []}, "", False
    except livediff.Unknown as e:
        if wt.key not in _READ:
            raise
        at, got = _READ[wt.key]
        return got, f"{time.strftime('%m-%d %H:%M', time.localtime(at))} 에 읽은 것이다 — {e}", e.away
    keep = {w.key for w in far_trees().trees.values()}
    for k in [k for k in list(_READ) if k not in keep]:
        _READ.pop(k, None)
    _READ[wt.key] = (time.time(), got)
    return got, "", False


def far_ledger(iid, pc):
    """다른 PC 에서 도는 회차의 원장 → (`("sdd", 자리, 글, WT)` 나 `("handoff", 자리, 글, WT)`, 없으면 None · 못 읽은 까닭들). 마지막으로 읽은
    것이고 기다리지 않는다. 까닭이 있으면 None 은 「원장이 없다」가 아니다."""
    import livediff
    whys = [why] if (why := far_lost(pc)) else []
    for wt in far_folders(iid, pc):
        try:
            got, old, away = ledger_of(wt)
        except livediff.Unknown as e:
            whys.append(f"{wt.slug}: {e}")
            continue
        if old and not away:                     # 닿지 않는 PC 의 회차인 것은 행이 말한다
            whys.append(f"{wt.slug}: {old}")
        whys += [f"{wt.slug}: {rel} 를 못 읽었다" for rel in got["bad"]]
        if got["sdd"]:
            rel, text = got["sdd"][-1]
            return ("sdd", rel, text, wt), whys
        if got["handoff"] is not None:
            return ("handoff", "HANDOFF.md", got["handoff"], wt), whys
    return None, whys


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
