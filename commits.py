"""커밋 기록(이슈 #139) — 이슈가 어떤 커밋으로 이뤄졌는지의 사본.

**정본은 git 이다.** 이 모듈이 만드는 표(`issue_commit`)는 그 사본이고, 존재
이유는 워크트리 브랜치가 **로컬 전용**이라는 사실 하나다 — origin 에 없는
브랜치는 GitHub 웹 링크도 diff 뷰어도 없어서, 워크트리를 지우고 나면 "그
이슈로 무엇이 들어갔나"를 되짚을 자리가 이슈 로그의 한 줄(`[머지 완료] …
(sha)`)뿐이다. 그 한 줄은 머지 커밋 하나만 말하지 브랜치 안의 커밋들을
말하지 않는다.

그래서 **텍스트가 표시의 정본이다**: sha(짧은 것) + 제목 + 시각. 다만
**sha 는 GitHub 커밋 permalink 로 링크한다** — 브랜치 ref 는 origin 에 없어도
머지된 커밋은 push 뒤 origin 에 있기 때문이다(그래서 브랜치가 아니라 커밋을
가리킨다). 슬러그를 못 얻으면 링크를 안 건다: 없는 곳으로 보내는 링크는
없느니만 못하다.

수집점은 둘이다:
- `merge_worker.process` — 머지가 성사되면 `git log base..branch` 를 박는다
  (**머지 전에** 걷는다: 머지 뒤엔 그 범위가 빈다).
- `bin/issue-commit` — 큐를 안 타는 커밋(다른 저장소·직커밋)용 CLI.

파싱은 **여기 한 벌**이다. 워커도 CLI 경로(`POST /issues/<id>/commits`)도
같은 `git log --format` 을 쓰고 같은 `parse_log` 를 지난다 — 형식을 두 벌로
두면 한쪽만 고쳐도 아무도 모른다.

그리고 **읽는 쪽에 셋째 길**이 있다(이슈 #477 2항, 아래 「자동 수집」절):
등록된 저장소를 직접 훑어 제목 접두 `[#N]` 으로 이 이슈의 커밋을 찾는다.
저 둘은 **박는(기록하는) 수집점**이고 이건 **읽을 때마다 다시 세는 조회**다 —
표에 안 쓴다. 그래서 큐를 안 탄 직커밋도, 아직 안 머지된 워크트리 브랜치의
커밋도 카드에 뜬다. 표(`issue_commit`)가 여전히 필요한 이유는 그대로다:
워크트리를 지우고 브랜치가 사라지면 git 에도 그 커밋이 없다.
"""
import collections
import os
import re
import sqlite3
import sys
import threading

import cache
import codeview
import config
import gitlog
import tracker
import ui
from config import OPS_SVC_BASE

# 필드 구분자는 유닛 세퍼레이터(0x1f)다. 커밋 제목에 들어갈 수 있는 글자를
# 구분자로 쓰면(탭·파이프) 제목이 잘린다 — 0x1f 는 사람이 타이핑할 수 없다.
# `%aI` 는 strict ISO 8601(오프셋 포함)이라 `ui.ts` 가 로컬로 옮겨 준다.
SEP = "\x1f"
LOG_FORMAT = "%H" + SEP + "%aI" + SEP + "%s"


def log_argv(rev_args):
    """`git log` argv 꼬리 — 호출자가 앞에 `git -C <repo>` 를 붙인다.

    `--no-color` 를 박는 이유: 사용자 설정(`color.ui=always`)이 켜져 있으면
    출력에 ANSI 이스케이프가 섞여 sha 가 형식 검사에서 통째로 떨어진다."""
    return ["log", "--no-color", f"--format={LOG_FORMAT}", *rev_args]


def parse_log(text):
    """`git log --format=LOG_FORMAT` 출력 → [{sha, at, subject}].

    형식 밖 줄은 **건너뛴다**(한 줄이 이상하다고 나머지를 버리지 않는다).
    제목 쪽 maxsplit 을 열어 두어 제목 안에 구분자가 있어도 뒤가 안 잘린다.
    sha 형식 검사는 여기서 하지 않는다 — 정본 게이트는 `tracker.commit_add`
    한 곳이다(두 곳에 두면 규칙이 갈린다)."""
    out = []
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        line = line.strip("\n").strip("\r")
        if not line.strip():
            continue
        parts = line.split(SEP, 2)
        if len(parts) < 2:
            continue
        sha, at = parts[0].strip(), parts[1].strip()
        subject = parts[2].strip() if len(parts) > 2 else ""
        if not sha:
            continue
        out.append({"sha": sha, "at": at, "subject": subject})
    return out


# ── GitHub 링크(이슈 #139 후속) ─────────────────────────────────────────
#
# **URL 이 아니라 슬러그(`org/repo`)만 저장한다.** 이 값은 화면에서 href 가
# 되므로 스킴·호스트를 입력에서 받으면 `javascript:` 가 링크로 살아난다.
# 슬러그만 받고 `https://github.com/` 는 코드가 붙이면 그 표면이 아예 없다.
#
# GitHub 만 다루는 이유는 **지금 등록된 머지 저장소가 모두 GitHub 이기 때문**이다
# (슬러그는 그 행의 `github` 키, 이슈 #1051). 다른 호스트는 슬러그가
# 빈 값이 되어 종전대로 글자만 나온다 — 링크가 없는 쪽이 없는 곳으로 보내는
# 링크보다 낫다는 원래 판단은 그대로다.
# 호스트는 대소문자를 안 가린다(`git@GitHub.com:…` 이 실제로 돌아다닌다).
# `:22` 처럼 포트가 붙은 ssh URL 도 받는다 — 둘 다 안 받으면 링크가 조용히
# 사라지고 "왜 이 이슈만 링크가 없지" 의 원인이 어디에도 안 남는다.
_REMOTE_RE = re.compile(
    r"^(?:(?:https?|ssh|git)://)?(?:[^@/]+@)?github\.com(?::\d+)?[:/]+"
    r"(?P<org>[A-Za-z0-9][A-Za-z0-9._-]*)"
    r"/(?P<repo>[A-Za-z0-9][A-Za-z0-9._-]*?)(?:\.git)?/?$",
    re.IGNORECASE)

# 형식의 정본은 저장 게이트(`tracker.GH_SLUG_RE`)다 — 여기서 다시 정의하면
# 두 곳의 규칙이 갈린다. 렌더가 이걸 **다시** 보는 것은 이중 방어다(손으로
# 넣은 행·옛 행이 href 로 새지 않게).
GH_SLUG_RE = tracker.GH_SLUG_RE

GH_BASE = "https://github.com"


def gh_slug(remote_url):
    """`git config --get remote.origin.url` 값 → `org/repo` 또는 "".

    받는 꼴(실측): `https://github.com/org/repo.git` ·
    `git@github.com:org/repo.git` · `ssh://git@github.com/org/repo` ·
    끝 슬래시·`.git` 유무 전부. github.com 이 아니거나 형식이 어긋나면 "" —
    **모르면 링크를 안 건다**(fail-closed)."""
    raw = (remote_url or "").strip()
    m = _REMOTE_RE.match(raw)
    if not m:
        return ""
    # 경로를 거스르는 조각(`..`)을 따로 막지 않는 이유: `GH_SLUG_RE` 가 두
    # 구획 모두 alnum 시작을 강제해 `..` 가 통째 구획이 될 수 없다. 이름
    # 가운데의 `a..b` 는 GitHub 이 안 받는 이름이라 링크가 404 일 뿐이고,
    # 그건 위험이 아니라 오타다.
    slug = m.group("org") + "/" + m.group("repo")
    return slug if GH_SLUG_RE.match(slug) else ""


def commit_url(slug, sha):
    """커밋 permalink 또는 "". 슬러그·sha 형식을 **여기서 한 번 더** 본다."""
    slug = (slug or "").strip()
    sha = (sha or "").strip()
    if not GH_SLUG_RE.match(slug) or not re.match(r"^[0-9a-f]{7,64}$", sha):
        return ""
    return f"{GH_BASE}/{slug}/commit/{sha}"


# ── 자동 수집(이슈 #477 2항) ────────────────────────────────────────────
#
# 표(`issue_commit`)가 놓치는 두 부류를 **읽을 때** 메운다: ① 큐를 안 타고
# 바로 base 에 들어간 직커밋 ② 아직 머지 안 된 워크트리 브랜치의 커밋.
# 둘 다 git 에는 있는데 표에는 없다 — 표를 채우는 두 수집점이 머지 워커와
# `bin/issue-commit` 뿐이기 때문이다.
#
# **표에 쓰지 않는다.** 여기서 찾은 것은 조회 결과지 기록이 아니다: 아직 안
# 머지된 커밋은 rebase 로 sha 가 갈리고 브랜치째 버려지기도 하는데, 그걸
# append-only 표에 박으면 되돌릴 길이 없는 거짓 기록이 남는다.

# 제목 접두의 근거 이슈. **정본은 EdgeSquare `.claude/commit-rule.md`** 이고
# 받는 꼴은 셋이다 — `[#97] 제목` · `[#90,#92] 제목` · `[#97][Matrix] 제목`.
#
# **제목 맨 앞만 본다.** 가운데의 `[#477]` 까지 세면 규칙이 명시적으로 면제한
# `Revert "[#477] …"` 가 되살아나고, "이 커밋의 근거 이슈" 라는 자리의 뜻이
# "이 이슈를 언급함" 으로 번진다. 접두는 근거를 적는 **자리**지 언급이 아니다.
#
# **번호는 통째로 맞춘다** — `[#4771]` 은 4771 이지 477 이 아니다(정규식이
# 숫자를 한 덩어리로 먹고 `int` 로 접으므로 접두 일치 사고가 안 난다).
# 옛 Jira 키(`[ESQ-477]`·`[ESQD-49]`)는 `#` 가 없어 애초에 안 걸린다 — 그건
# 이 체계가 아니다(2026-08-17 폐기, 팀원은 아직 쓴다).
ISSUE_PREFIX_RE = re.compile(r"^\s*\[#(\d{1,9}(?:\s*,\s*#?\d{1,9})*)\]")


def subject_issues(subject):
    """커밋 제목 → 근거 이슈 번호 집합(접두가 없으면 빈 집합)."""
    m = ISSUE_PREFIX_RE.match(subject or "")
    if not m:
        return set()
    return {int(n) for n in re.findall(r"\d{1,9}", m.group(1))}


# 훑는 범위·TTL — **추정이 아니라 실측이다**(2026-09-12 사무실타워, 두 저장소
# 모두 commit-graph 있음, best of 3 웜):
#   EdgeSquare  `--all` 전수 17,229 커밋 = git 172ms + 파이썬 파싱 13ms = 185ms
#   EdgeSquare  `--since=400 days ago` 11,320 커밋 = git 127ms + 파싱 9ms = 135ms
#   claude-home `--all` 6,451 커밋 = git 53ms + 파싱 5ms = 57ms
#   미머지 집합 `rev-list --all --not <base>` = 10~20ms · 브랜치 이름 = 10ms
#   → 두 저장소 한 판 **약 0.19초**.
#
# `--since=400 days ago` 를 고른 근거: `[#N]` 체계는 2026-08-19 전환이고 실제
# 가장 오래된 `[#N]` 커밋이 2026-08-20 이다. 400 일은 그 나이의 16 배라 지금
# 창을 자르지 않으면서, 저장소가 늙어도 스캔이 이력과 함께 무한히 자라지 않게
# 하는 천장이다.
#
# `SCAN_MAX` 를 **함께** 두는 이유는 `--since` 가 **커밋터 날짜**를 본다는
# 것이다 — 워크트리를 rebase 하면 옛 커밋이 오늘 날짜로 다시 찍힌다(이 판이
# 일상적으로 하는 일이다). 대량 rebase 한 번이면 `--since` 창이 통째로
# 무력해져 전수 스캔이 된다. 30,000 은 오늘 EdgeSquare 전수(17,229)의 1.7 배 —
# 그 최악에서도 위 실측대로 0.2초대다.
SCAN_SINCE = "400 days ago"
SCAN_MAX = 30000
# 한 호출의 상한. 스캔 실측이 0.2초라 100 배 여유다. `gitlog.GIT_TIMEOUT_SEC`
# (60초)를 그대로 쓰지 않는 이유는 **도는 자리가 다르기** 때문이다 — 저건
# 사람이 커밋 하나를 보려고 기다리는 화면이고 이건 이슈 상세를 그리는 길목이다.
SCAN_TIMEOUT_SEC = 20
# 저장소 하나를 훑은 결과를 이만큼 든다. 키가 **이슈가 아니라 저장소**라
# 이슈 203 개가 스캔 한 벌을 나눠 쓴다 — 목록에서 이슈를 연달아 열어도 git 은
# 한 번만 돈다. 120 초인 이유: 세션이 워크트리에서 커밋하고 사람이 이슈를
# 새로고침하는 간격이 그 정도다. `cache.cached` 는 만료 방문에 스테일을 즉시
# 내고 뒤에서 갱신하므로(SWR) 실제 체감 지연은 "만료 뒤 첫 새로고침 한 번"이다.
# 머지 큐의 `PUSH_PENDING_TTL`(60초)이 같은 종류(git 파생 값)의 선례고,
# 기본 180 초는 네트워크 왕복(IMAP·구글)용이라 여기 맞지 않는다.
SCAN_TTL = 120
# API 구동기(#20637)가 상자에서 가져온 브랜치 `api/<세션 id 앞 8자>/…`. 제목은 상자 안의 모델이 지은 글이라
# `[#N]` 을 믿지 않는다. 사람이 다른 브랜치로 머지하면 그 브랜치에서 잡힌다. 사람이 만든 `api/login` 은 안 걸린다.
BOX_REFS = "api/" + "[0-9a-f]" * 8 + "/*"
# 떠 둔 변경(`wipsnap`)과 다른 PC 의 브랜치 사본(#20676). 사람이 한 커밋이 아니거나 임자가 다른 PC 다.
COPY_REFS = ("refs/wip/*", "refs/pc/*")


def _err_line(rc, err):
    """git 실패를 화면에 낼 한 줄로 — 마지막 줄만, 길이 상한."""
    tail = (err or "").strip().splitlines()
    return (tail[-1] if tail else f"종료코드 {rc}")[:160]


def _branch_map(path, *bases):
    """미머지 커밋의 **로컬 브랜치 이름** {sha: branch}. 실패하면 빈 사전.

    `--branches` 로 `refs/heads/*` 만 훑는 이유: `--all` 로 훑으면 `%S` 가
    태그·원격 ref 를 먼저 집는다(실측 — EdgeSquare 미머지 2,755 건 중
    `refs/tags` 가 1,097, `refs/remotes` 가 1,581 이라 "브랜치" 칸에
    `refs/tags/v2026.08.21-SITEA` 이 앉는다). 사람이 찾는 것은 **지금 살아 있는
    워크트리 브랜치**다.

    이 한 건만 실패를 사유로 안 올리는 이유: 여기서 잃는 것은 **이름**이지
    사실이 아니다. 미머지라는 판정 자체는 아래 `rev-list` 가 따로 낸다 —
    이름이 비는 것과 "안 머지됐다"를 못 말하는 것은 무게가 다르다."""
    try:
        rc, out, _err = gitlog._run(path, "log", f"--exclude={BOX_REFS}",
                                    "--branches", "--no-color",
                                    "--source", "--not", *bases,
                                    f"--format=%H{SEP}%S",
                                    timeout=SCAN_TIMEOUT_SEC)
    except gitlog.GitError:
        return {}
    if rc != 0:
        return {}
    out_map = {}
    for line in out.splitlines():
        parts = line.split(SEP, 1)
        if len(parts) < 2 or not parts[0].strip():
            continue
        # 첫 ref 가 이긴다 — `git log` 가 새것부터 내므로 한 커밋이 여러
        # 브랜치에 있으면 먼저 닿은 쪽이다. 아무 쪽이나 하나면 충분하다.
        out_map.setdefault(parts[0].strip().lower(),
                           parts[1].strip()[len("refs/heads/"):]
                           if parts[1].strip().startswith("refs/heads/")
                           else parts[1].strip())
    return out_map


def _repo_rows(key, spec):
    """저장소 하나 → (rows, err). **예외를 안 던진다** — 못 읽은 저장소는 사유
    한 줄로 접힌다(fail-open: 등록분은 그대로 그려야 한다).

    git 을 세 번 부른다:
    ① `log --all` — 후보. `[#N]` 판정은 `--grep` 이 아니라 파이썬이 한다(세
       형식을 정규식 한 줄에 담으면 아무도 못 읽고, 접두 앵커도 못 건다).
    ② `rev-list --all --not <base>` — **미머지 집합의 정확한 정의** 그대로다.
       `--since` 로 자른 로그끼리 대조하는 방식은 날짜 필터가 순회를 일찍
       끊는 경우(git 의 slop 규칙)에 어긋나므로 안 쓴다. 커밋 하나씩
       `merge-base --is-ancestor` 를 치는 방식도 안 쓴다 — 후보가 저장소당
       845 건이라 subprocess 를 845 번 띄운다.
    ③ 브랜치 이름(`_branch_map`) — 실패해도 사유를 안 올린다(그 docstring).

    ①②는 사유를 올린다. 반쪽만 내지 않는 이유: 미머지 판정을 못 한 채 목록을
    내면 화면이 **모두 머지된 것처럼** 보인다 — 그건 빈 목록보다 나쁘다."""
    path = (spec or {}).get("path") or ""
    base = ((spec or {}).get("base") or "").strip()
    if not base:
        return [], "base 브랜치가 등록돼 있지 않다"
    if not os.path.isdir(path):
        # subprocess 를 띄우기 전에 접는다 — 없는 경로면 git 도 어차피 실패하고,
        # 이 검사 한 번이 렌더 길목의 프로세스 두 번을 아낀다.
        return [], "저장소 경로가 없다"
    hide = [f"--exclude={r}" for r in (f"refs/heads/{BOX_REFS}", *COPY_REFS)]    # git 은 바로 뒤의 `--all` 하나에만 건다
    import merge_worker    # 집이 다른 PC 면 관제소의 기준 브랜치는 뒤처질 수 있다 — 받아 둔 집의 것으로 잰다(이슈 #20676)
    far = merge_worker._home_base(key, path, base)
    bases = [base, far] if far else [base]          # 어느 쪽이든 들었으면 머지된 것이다 — 관제소의 것이 앞설 때도 있다
    try:
        # 착지의 머지 커밋은 집의 것(`refs/pc/`)에만 있을 수 있어 후보에 더한다
        rc, out, err = gitlog._run(path, "log", *hide, "--all", *([far] if far else []), "--no-color",
                                   f"--since={SCAN_SINCE}", "-n", str(SCAN_MAX),
                                   f"--format={LOG_FORMAT}",
                                   timeout=SCAN_TIMEOUT_SEC)
        if rc != 0:
            return [], _err_line(rc, err)
        rc2, unm, err2 = gitlog._run(path, "rev-list", *hide, "--all", "--not",
                                     *bases, "--", timeout=SCAN_TIMEOUT_SEC)
        if rc2 != 0:
            return [], _err_line(rc2, err2)
    except gitlog.GitError as e:
        return [], str(e)[:160]
    except OSError as e:
        return [], f"{e.__class__.__name__}: {e}"[:160]
    unmerged = {ln.strip().lower() for ln in unm.splitlines() if ln.strip()}
    branches = _branch_map(path, *bases) if unmerged else {}
    # `gh_repo` 는 저장소 키에서 낸다(`git config remote.origin.url` 을 또
    # 안 친다) — `render_card` 가 이 값을 `GH_TO_KEY` 로 되접어 관제소 뷰
    # 링크를 만들기 때문에, 왕복이 보장된 값이어야 링크가 산다.
    gh = gitlog.KEY_TO_GH.get(key, "")
    rows = []
    for e in parse_log(out):
        nums = subject_issues(e["subject"])
        if not nums:
            continue
        sha = e["sha"].strip().lower()
        rows.append({"sha": sha, "at": e["at"], "subject": e["subject"],
                     "issues": sorted(nums), "repo": key, "gh_repo": gh,
                     "source": "git", "unmerged": sha in unmerged,
                     "branch": branches.get(sha, "")})
    return rows, ""


def _cached_repo_rows(key, spec):
    """`_repo_rows` 에 120초 SWR 한 겹. **실패도 값으로 캐시된다** — 사유를
    예외가 아니라 반환값으로 들고 오기 때문이다(머지 큐 `push_pending_cached`
    와 같은 선택: 끊긴 저장소를 렌더마다 다시 두드리는 쪽이 더 비싸다)."""
    try:
        payload, _age, _err, _ref = cache.cached(
            f"issue-commits-{key}", lambda: list(_repo_rows(key, spec)),
            ttl=SCAN_TTL)
        rows, err = payload
        return list(rows or []), str(err or "")
    except Exception as e:                                  # noqa: BLE001
        # 캐시 층(디스크·JSON)이 무너져도 카드는 떠야 한다.
        return [], f"{e.__class__.__name__}: {e}"[:160]


def discover(iid):
    """(rows, note) — 등록된 저장소에서 접두가 이 이슈를 가리키는 커밋.

    rows 는 `render_card` 가 그대로 받는 꼴이고, note 는 **못 읽은 저장소가
    있을 때만** 채워지는 한 줄이다(fail-open: 조용히 적게 내지 않는다).

    **저장소 사이 같은 sha 는 한 줄이다**(이슈 #2420) — 포크는 원 저장소 커밋을 그대로 갖고 있어 접지 않으면 원
    저장소 커밋이 두 줄로 선다. 따라 받는 저장소(`[sync]` 선언)를 나중에 훑어 원 저장소 줄이 이긴다."""
    try:
        iid = int(iid)
    except (TypeError, ValueError):
        return [], ""
    found, bad, seen = [], [], set()
    for key in sorted(config.MERGE_REPOS, key=lambda k: (bool(config.MERGE_REPOS[k].get("sync")), k)):
        rows, err = _cached_repo_rows(key, config.MERGE_REPOS[key])
        if err:
            label = (config.MERGE_REPOS[key].get("label") or key)
            bad.append(f"{label}({err})")
            continue
        mine = [r for r in rows if iid in (r.get("issues") or []) and r["sha"] not in seen]
        seen.update(r["sha"] for r in mine)
        found += mine
    found.sort(key=lambda r: (r.get("at") or ""), reverse=True)
    note = ("자동 수집이 불완전하다 — 못 읽은 저장소: " + " · ".join(bad)
            if bad else "")
    return found, note


# 마지막 발견분 메모(이슈 #2245 설계 6.6) — 대화 면 흐름 조각 GET 은 `discover` 를 부르지 않고(캐시 파일을 쓰고 배경 git
# 스캔을 띄운다) 페이지 GET 이 남긴 이 값을 쓴다. 만료가 없다: 만료를 두면 git 스캔으로만 찾은 커밋 줄이 흐름에서
# 사라졌다 돌아온다. 이슈 REMEMBER_MAX 개 LRU, 콘솔 메모리에만 둔다.
REMEMBER_MAX = 256
_remembered = collections.OrderedDict()
_remember_lock = threading.Lock()


def remember(iid, rows):
    """그 이슈의 `discover` 발견분을 메모에 둔다 — 페이지 GET(정보 면 `timeline.section`·대화 면)이 부른다."""
    with _remember_lock:
        _remembered[int(iid)] = list(rows or ())
        _remembered.move_to_end(int(iid))
        while len(_remembered) > REMEMBER_MAX:
            _remembered.popitem(last=False)


def remembered(iid):
    """메모에 둔 그 이슈의 발견분(새 목록) — 없으면 `[]`. 읽은 이슈를 최근으로 옮긴다."""
    with _remember_lock:
        rows = _remembered.get(int(iid))
        if rows is None:
            return []
        _remembered.move_to_end(int(iid))
        return list(rows)


def rescan(iid, key):
    """대화가 방금 커밋했다(이슈 #20544, `plainlist.refresh`) — 그 저장소를 캐시(`SCAN_TTL`)를 건너 배경에서 다시 훑고 메모를 채운다. 사람이
    대화 창 앞에 앉아 있어 쪽을 다시 열지 않으므로, 이렇게 해야 다음 흐름 조각에 커밋 줄이 선다. 모르는 저장소 키면 하지 않는다."""
    spec = config.MERGE_REPOS.get(key or "")
    if not spec:
        return None
    t = threading.Thread(target=_rescan, args=(int(iid), key, spec), name="commits-rescan", daemon=True)
    t.start()
    return t


def _rescan(iid, key, spec):
    try:
        cache.cached(f"issue-commits-{key}", lambda: list(_repo_rows(key, spec)), fresh=True, ttl=SCAN_TTL)
        remember(iid, discover(iid)[0])
    except Exception as e:                                  # noqa: BLE001 — 못 훑으면 다음 쪽 GET 이 찾는다
        print(f"[commits] #{iid} 커밋을 다시 훑지 못했다: {e}", file=sys.stderr, flush=True)


def merge_rows(recorded, found):
    """등록분 + 발견분 합본. **같은 커밋은 등록분이 이긴다** — 출처(머지 큐·
    직접 등록)가 정본이고 발견분은 같은 사실을 다시 센 것뿐이라, 출처 표기가
    「git 스캔」으로 덮이면 "큐가 실제로 밀었다"를 읽을 자리가 사라진다.

    sha 대조가 **접두 대조**인 이유: 등록분 sha 는 7~64 자다(`tracker._SHA_RE`
    가 그 범위를 받는다 — CLI 로 짧은 sha 를 박은 행이 실제로 있다). 발견분은
    항상 40 자(`%H`)라, 글자 수가 다르다고 다른 커밋으로 세면 **같은 커밋이 두
    줄로 선다**. 중복을 접는 것이 이 함수의 존재 이유 그 자체다.

    정렬은 `at` 내림차순 — `tracker.commits_for` 와 같은 순서다. 파이썬 정렬은
    안정적이고 등록분을 앞에 넣으므로, 시각이 같으면 등록분이 위에 남는다."""
    seen = {}                       # 글자 수 → 등록분 sha 들. 커밋이 천 건인 이슈에서 하나씩 견주면 백만 번이다(이슈 #20853)
    for r in (recorded or []):
        x = str(r.get("sha") or "").strip().lower()
        if x:
            seen.setdefault(len(x), set()).add(x)
    out = list(recorded or [])
    for r in (found or []):
        sha = str(r.get("sha") or "").strip().lower()
        if not sha:
            continue
        if any(sha[:n] in xs if n <= len(sha) else any(x.startswith(sha) for x in xs) for n, xs in seen.items()):
            continue
        out.append(r)
    out.sort(key=lambda r: (r.get("at") or r.get("recorded") or ""),
             reverse=True)
    return out


def issue_cards(iid, recorded):
    """(합본 카드, 발견분만 담은 카드). **이슈 상세는 #1081 부터 이 함수를 안 부른다** — 시간순
    타임라인(`timeline.events`)이 등록분과 발견분을 `merge_rows` 로 합쳐 커밋 줄 하나씩 세운다(발견분은
    출처 라벨 「git 스캔」). 아래 규칙(경고할 대상이 있을 때만 사유를 싣는다)은 타임라인도 따른다.

    **왜 둘인가**: 이슈에 세션 회차가 있으면 `verdict.render_session_cards` 가
    등록분을 회차별로 갈라 보여주고 호출부가 합본 카드를 버린다. 그때도
    발견분은 **어느 회차 소속도 아니다**(세션에 붙은 기록이 아니라 git 을 방금
    훑은 결과다) — 그래서 회차 카드 뒤에 따로 붙일 카드를 함께 낸다. 안 그러면
    회차가 있는 이슈(=세션이 한 번이라도 뜬 거의 모든 이슈)에서 이 기능이
    통째로 안 보인다.

    스캔은 **한 번**만 돈다 — 두 카드가 같은 `discover` 결과를 나눠 쓴다."""
    found, note = discover(iid)
    merged = merge_rows(recorded or [], found)
    # **경고할 대상이 있을 때만 사유를 싣는다.** 커밋이 한 줄도 없는 이슈
    # (등록분 0 · 발견분 0)에 "자동 수집이 불완전하다" 를 띄우면, 저장소 하나가
    # 안 읽히는 날 **모든 이슈**에 같은 줄이 붙는다 — 그건 경고가 아니라 소음이고
    # 소음은 읽히지 않는다. 반대로 볼 것이 있는데 적게 보이는 상태는 반드시
    # 말해야 한다(그게 I1 이 잡은 자리다).
    warn = note if (recorded or found) else ""
    # 0 건이면 `render_card` 가 스스로 "" 를 낸다 — 여기서 또 재지 않는다
    # (두 곳에 두면 한쪽만 고쳐도 아무도 모른다).
    both = render_card(merged, note=warn)
    # 발견분 카드는 **등록분에 없는 것만** 담는다 — 회차 카드가 등록분을 이미
    # 그리고 있으므로 같은 줄을 두 번 내면 목록이 거짓으로 길어진다.
    only = [r for r in merged if (r.get("source") or "") == "git"]
    # **발견분이 0 건이어도 note 가 있으면 카드를 낸다**(독립 리뷰 I1).
    # `render_card` 는 행이 없으면 "" 를 내는데, 호출부(`issues.py`)는 회차
    # 카드가 있으면 note 를 든 `both` 를 버리고 이 카드만 쓴다. 그래서
    # "스캔 실패(발견 0) + 회차 있음" 이면 경고가 **어디에도 안 뜨고**,
    # 사람은 등록분만 보고 "이 이슈엔 이게 전부" 로 읽는다 — 그 오독을 막는
    # 것이 이 기능의 존재 이유다(모듈 머리말의 "조용히 적게 내지 않는다").
    if not only and not warn:
        return both, ""
    # 머리말은 카드가 실제로 든 것에 맞춘다 — 0 건인데 "찾은 커밋이다" 라고
    # 적으면 카드가 자기를 반박한다.
    lead = ('<p class="meta">제목 접두 <code>[#'
            f'{ui.esc(str(iid))}]</code> 로 저장소에서 찾은 커밋이다 — '
            '어느 회차 소속도 아니다.</p>' if only else
            '<p class="meta">제목 접두 <code>[#'
            f'{ui.esc(str(iid))}]</code> 로 저장소를 훑었는데 '
            '<b>다 훑지 못했다</b> — 아래 사유를 보라.</p>')
    found_only = render_card(only, note=warn, title="자동 수집한 커밋",
                             tail_lead=lead)
    return both, found_only


# 화면에 내는 sha 길이. git 기본 축약(7)보다 하나 길게 잡는다 — 저장소가
# 커질수록 7 자는 충돌 가능성이 생기고, 되짚을 때 쓰는 값이라 잘려서 못
# 찾는 쪽이 더 아프다. 전체 sha 는 title 속성으로 남긴다.
SHA_SHOW = 8
# 커밋 카드가 펴 두는 행 수(이슈 #802) — 나머지는 접는다.
ROWS_SHOW = 5

# 출처 표기. `git` 은 **표에 없는 값**이다 — 자동 수집(위 `discover`)이 메모리
# 에서 만든 행에만 붙는다. 저장 어휘(`SOURCES`)에 안 넣는 이유가 바로 그것이다:
# 넣으면 `handle_api` 가 `?source=git` 을 그대로 받아 표에 박히고, 그 순간
# "이건 방금 git 에서 본 것" 이라는 이 라벨의 뜻이 사라진다.
_SOURCE_LABEL = {"merge": "머지 큐", "cli": "직접 등록", "git": "git 스캔"}


def _listed(key, branch):
    import remotebranch
    spec = config.merge_repo(key)
    return bool(spec) and remotebranch.listed(spec, branch)


def row_parts(r):
    """커밋 한 행의 조각(html) — 카드(`render_card`)와 이슈 상세 타임라인의 커밋 줄(`timeline.py`, 이슈
    #1081)이 한 벌을 쓴다. sha 링크·브랜치 링크·출처 라벨을 고르는 규칙(아래 주석들)이 두 화면에서 갈리면
    같은 커밋이 화면마다 다른 곳으로 간다.

    키: cell(sha 링크), gh(GitHub 보조 링크), subject(이스케이프한 제목), branch(브랜치 칸), src(출처 라벨),
    at(시각 원문), view·url(링크가 섰나), unmerged(미머지)."""
    sha = str(r.get("sha") or "")
    src = _SOURCE_LABEL.get(r.get("source") or "", "")
    url = commit_url(r.get("gh_repo") or "", sha)
    key = gitlog.GH_TO_KEY.get((r.get("gh_repo") or "").strip())
    # 브랜치를 코드 탐색으로 건다(이슈 #690). 그전엔 평문이라, 이슈를 열어도
    # **그 브랜치의 코드로 가는 길이 이 화면에 없었다** — 실측하면 이슈
    # 페이지의 `/code` href 는 좌측 레일 칩뿐이고 ref 가 없다. sha 링크(`/git`)
    # 는 그 커밋 하나를 보여 줄 뿐 브랜치를 훑게 해 주지 않는다.
    # **`REV_RE` 를 통과할 때만 건다**: 그게 `codeview` 가 받는 ref 의 정본이고,
    # 밖이면 항상 404 인 죽은 링크가 된다(뷰의 fail-closed 와 같은 원칙).
    # 저장소를 모르면(`GH_TO_KEY` 밖) 평문으로 남는다 — 위 꼬리말이 세 갈래로
    # 가르는 "관제소 뷰가 없는 카드" 가 바로 그 상태다.
    # URL 조립은 `codeview.url` 이 정본이다 — 인코딩 규칙을 여기 베끼면 조용히 갈린다.
    # 괄호 든 이름(`origin/for-kabangcard(SpringBoot3)`)은 그 저장소 ref 목록에 정확히 있을 때만 건다
    # (이슈 #1374 결정 38 — `codeview._open_ref` 와 같은 대조). 함수 안 import 는 순환을 피한다.
    branch = (r.get("branch") or "").strip()
    if branch and key and (gitlog.REV_RE.fullmatch(branch) or _listed(key, branch)):
        bcell = (f'<a href="{ui.addr(codeview.url(key, branch))}" '
                 f'title="{ui.esc(branch)} — 이 브랜치를 코드 탐색으로">'
                 f'{ui.esc(branch)}</a>')
    else:
        bcell = ui.esc(branch)
    view = f"/git/{key}/{sha}" if key and gitlog.SHA_RE.fullmatch(sha) else ""
    short = ui.esc(sha[:SHA_SHOW])
    if view:
        cell = f'<a href="{ui.addr(view)}" title="{ui.esc(sha)} — 관제소 커밋 뷰">{short}</a>'
    elif url:
        cell = (f'<a href="{ui.addr(ui.esc(url))}" target="_blank" rel="noopener" '
                f'title="{ui.esc(sha)} — GitHub">{short}</a>')
    else:
        cell = f'<span title="{ui.esc(sha)}">{short}</span>'
    gh = (f' <a class="meta" href="{ui.addr(ui.esc(url))}" target="_blank" rel="noopener" '
          f'title="GitHub">GitHub</a>' if url and view else "")
    return {"cell": cell, "gh": gh, "subject": ui.esc(r.get("subject") or "(제목 없음)"),
            "branch": bcell, "src": ui.esc(src), "at": r.get("at") or r.get("recorded") or "",
            "view": bool(view), "url": bool(url), "unmerged": bool(r.get("unmerged"))}


def render_card(rows, note="", title="커밋", tail_lead=""):
    """이슈 상세의 커밋 카드. 없으면 **카드 자체를 안 그린다**(리포트 카드와
    같은 판단 — 빈 상자가 본문을 한 화면 밀어낸다).

    `note` 는 자동 수집이 불완전할 때의 사유 한 줄(fail-open) — 비어 있으면
    아무것도 안 붙는다. `title`·`tail_lead` 는 발견분 전용 카드가 제 이름과
    머리말을 갖게 하는 자리다(`issue_cards`).

    링크는 **sha 에만** 건다(제목까지 링크면 폰에서 목록을 훑다 오탭한다 —
    리포트 카드가 내려받기 링크를 제목과 떼어 둔 것과 같은 판단). sha 는
    `<code>` 로 내 폰에서도 글자가 안 흔들리게 하고, 전체 sha 는 title 에
    남긴다 — 화면에서 8 자만 보고 `git show` 에 붙여도 대개 통하지만, 안
    통할 때 돌아올 자리가 있어야 한다."""
    # 행이 없어도 **`note` 가 있으면 낸다**(독립 리뷰 I1) — 그 note 는 "스캔이
    # 실패해 적게 보이고 있다" 는 사유이고, 그걸 빈 카드 취급으로 접으면
    # 화면이 실패를 침묵으로 바꾼다. 행도 note 도 없을 때만 "" 다(빈 상자가
    # 본문을 한 화면 밀어내는 원래 이유는 그대로).
    if not rows and not note:
        return ""
    items = []
    has_view = has_gh = False
    unmerged_n = 0
    for r in rows:
        p = row_parts(r)
        meta = " · ".join(x for x in (ui.ts(p["at"]), p["branch"], p["src"]) if x)
        # sha 자체가 링크다 — 이 목록에서 되짚기의 손잡이가 sha 이고,
        # 제목까지 링크로 만들면 폰에서 목록을 훑다 오탭한다(리포트 카드가
        # 내려받기 링크를 제목과 떼어 둔 것과 같은 판단). 관제소 뷰가 주 —
        # 아는 저장소면 워크트리 없이도 되짚는다. GitHub 는 보조(push 이후에만
        # 산다).
        has_view = has_view or p["view"]
        has_gh = has_gh or p["url"]
        # 미머지 알약은 **줄 맨 앞**이다(`gitlog.render_files` 의 상태 알약과
        # 같은 자리). 제목 뒤에 두면 폰 폭에서 제목이 감기며 알약이 다음 줄로
        # 밀려, 훑을 때 "이건 아직 안 들어갔다"를 못 본다.
        flag = ""
        if p["unmerged"]:
            unmerged_n += 1
            flag = ui.pill("warn", "미머지") + " "
        items.append(
            '<div class="row"><div class="row-main"><div class="row-name">'
            f'{flag}<code>{p["cell"]}</code>{p["gh"]} {p["subject"]}</div>'
            f'<div class="row-detail">{meta}</div></div></div>')
    # 꼬리말은 **이 카드에 어떤 링크가 실제로 있는지**로 세 갈래로 가른다.
    # `gh_repo` 가 `GH_TO_KEY` 밖(예: 낯선 저장소)이면 관제소 뷰는 없고
    # GitHub 링크만 산다 — 그때 "관제소 커밋 뷰로 간다" 고 말하면 화면이
    # 자기를 반박한다(독립 리뷰 Minor, 옛 행만 있는 이슈가 정확히 이 상태).
    if has_view:
        tail = ('<p class="meta">sha 를 누르면 관제소 커밋 뷰로 간다'
                '(모르는 저장소면 GitHub — 배치 push 전엔 404).</p>')
    elif has_gh:
        tail = ('<p class="meta">sha 를 누르면 GitHub 커밋으로 간다. '
                '<b>배치 push 전이면 아직 없다</b>(로컬 머지 뒤 push 까지의 창) — '
                '그때는 <code>git show</code> 로 봐라.</p>')
    else:
        tail = ('<p class="meta">이 커밋들은 저장소를 몰라 링크가 없다'
                '(GitHub 아닌 origin·기록이 옛 형식) — <code>git show</code> 로 '
                '봐라. <code>bin/issue-commit</code> 으로 같은 범위를 한 번 더 '
                '등록하면 링크가 채워진다.</p>')
    if unmerged_n:
        tail += ('<p class="meta"><b>미머지</b>는 그 커밋이 저장소 base 에 아직 '
                 '없다는 뜻이다(워크트리 브랜치에만 있다) — 머지되면 이 알약은 '
                 '사라진다.</p>')
    # 못 읽은 저장소가 있으면 **말한다.** 조용히 적게 내면 "이 이슈엔 이게
    # 전부" 로 읽히고, 그 오독이 정확히 이 기능이 막으려던 것이다.
    if note:
        tail += f'<p class="meta">{ui.icon("warning")} {ui.esc(note)}</p>'
    pill = ui.pill("warn" if unmerged_n else "idle",
                   f"{len(rows)} · 미머지 {unmerged_n}" if unmerged_n
                   else str(len(rows)))
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("commit")} {ui.esc(title)}'
            f'</span>{pill}</div>'
            f'{tail_lead}<div class="rows">{"".join(items[:ROWS_SHOW])}</div>'
            + _more(items[ROWS_SHOW:]) + tail + '</div>')


def _more(items):
    """ROWS_SHOW 뒤 행을 「나머지 커밋 N건」으로 접는다(이슈 #802) — #789 는 발견분
    17행이 폰 2화면을 먹었다. 펼치면 같은 행이다."""
    if not items:
        return ""
    return ('<details class="fold-inline"><summary>'
            f'나머지 커밋 {len(items)}건</summary>'
            f'<div class="rows">{"".join(items)}</div></details>')


# 출처 어휘는 이 둘뿐이다. 쿼리 파라미터를 그대로 저장하면 토큰 보유자가
# `?source=merge` 로 출처를 위조해 카드에 "머지 큐" 로 띄울 수 있다(독립 리뷰
# Minor) — 사람이 목록에서 "큐가 실제로 밀었다" 로 읽는 값이라 접어야 한다.
SOURCES = ("cli", "merge")


def handle_api(iid, text, branch="", source="cli", gh_repo=""):
    """POST /issues/<id>/commits — `bin/issue-commit` 이 부르는 CLI 평문 경로
    (merge-request 와 같은 계약: 헤더 토큰·쿼리 파라미터·raw 본문·평문 응답).

    본문은 CLI 가 **자기 저장소에서** 돌린 `git log --format=LOG_FORMAT` 출력
    그대로다 — 서버가 남의 저장소를 열 수 없기 때문이다(워크트리는 세션마다
    다른 경로에 있고, 관제소가 그 경로를 알 이유가 없다). 그래서 서버가 하는
    일은 같은 파서로 읽고 같은 게이트(`tracker.commit_add`)로 거르는 것뿐이다.

    **한 건도 못 읽으면 400 이다** — 형식이 어긋난 붙여넣기를 200 으로 받으면
    세션이 '박았다' 고 믿고 손을 뗀다."""
    source = source if source in SOURCES else "cli"
    # CLI 가 보내는 값은 **원격 URL 원문**이다 — 슬러그로 접는 일은 서버가
    # 한다. 이미 접힌 슬러그를 받아 주지는 않는다: 받는 꼴이 하나여야 규칙이
    # 안 갈리고, 그 하나가 `gh_slug` 라는 fail-closed 게이트를 반드시 지난다.
    gh_repo = gh_slug(gh_repo)
    entries = parse_log(text)
    if not entries:
        return 400, ("커밋을 한 건도 못 읽었다 — 본문은 "
                     f"`git log --format={LOG_FORMAT!r}` 출력이어야 한다")
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                return 404, f"없는 이슈다: #{iid}"
            res = tracker.commit_add_many(conn, iid, entries,
                                          branch=branch, source=source,
                                          gh_repo=gh_repo)
            if res is None:
                return 400, (f"{len(entries)}건은 상한({tracker.COMMIT_MAX}건)을 "
                             "넘는다 — 범위를 좁혀서 다시 등록해라")
            added, skipped, filled = res
            if added:
                try:
                    tracker.add_log(conn, iid, f"[커밋 기록] {added}건")
                except sqlite3.Error:
                    # 커밋은 이미 박혔다 — 로그 한 줄이 실패했다고 500 을
                    # 내면 세션이 '저장 안 됐다'로 읽고 같은 범위를 다시
                    # 보낸다(멱등이라 해는 없지만, 사실과 다른 보고다).
                    pass
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장하지 못했다: {e}"
    # **보강을 따로 말한다**(독립 리뷰 I3) — 안 그러면 성공한 보강과 아무
    # 일도 안 한 재등록이 같은 문장이라, "한 번 더 돌려라" 라는 CLI 안내가
    # 검증 불가능한 지시가 된다.
    bits = []
    if filled:
        bits.append(f"링크 {filled}건 보강")
    rest = skipped - filled
    if rest:
        bits.append(f"중복·형식 밖 {rest}건 건너뜀")
    tail = f'({" · ".join(bits)}) ' if bits else ""
    return 200, (f"커밋 {added}건 등록 {tail}— "
                 f"{OPS_SVC_BASE}/issues/{iid}")
