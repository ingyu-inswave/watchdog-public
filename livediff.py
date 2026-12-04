"""라이브 관전 `/live` — 워크트리가 **지금** 무엇을 바꾸고 있나를 내용으로 본다.

존재 이유: 사람은 AI 세션이 무엇을 고쳤는지 **커밋된 뒤에야** 알았다. 파일 이름
목록은 그 갈증을 못 푼다 — 코드면 **차이(diff)** 를, 이미지면 **그림 자체**를
봐야 한다. 그래서 이 화면은 목록이 아니라 내용이 본체다.

**기준선은 HEAD 가 아니라 브랜치 base 다**(2026-09-07 설계 수정). `git diff HEAD`
만 보면 세션이 커밋하는 순간 보고 있던 것이 화면에서 통째로 사라진다 — 그게 바로
고치려던 그 불편이다(실측: 이 저장소의 AI 세션은 15~25분마다 2~9 파일씩 커밋하고,
지금 도는 워크트리 두 곳은 `git status` 가 0건이었다). 그래서 기본 갈래는
`merge-base <trunk> HEAD` 대비 **한 ref diff** 다 — 인자가 하나면 git 이 그 ref 를
**작업 트리**와 비교하므로 커밋분과 미커밋분이 한 번에 잡힌다. `<trunk>` 는
`config.MERGE_REPOS[*]["base"]`(edge=develop · claude=main)가 정본이다.

**입력은 전부 닫혀 있다**(`codeopen.py`·`codeview.py`·`gitlog.py` 와 같은 계약):
경로는 입력에서 오지 않는다. `<슬러그>` 는 `codeopen.worktree_map()` 허용목록의
*키*이고 git 이 도는 경로는 그 *값*이다. `<경로>` 는 **지금 그 갈래의 변경 집합에
있는 것만** 통과한다 — 변경 집합 밖은 404 이고, 그 한 줄이 임의 파일 읽기를 막는다.

읽기 전용이다 — 이 모듈은 `git` 을 조회로만 부른다(status·diff·show·merge-base·
rev-parse). 쓰기 계열(`read-tree`·`checkout`·`stash`)은 하나도 없다.

밖(이번 판 아님): 커밋 이력 열람(`/code`·`/git` 이 한다) · 편집(code-server) ·
세션 제어(시작·정지·메시지 — 당시 `/verdict`, 그 화면이 접힌 뒤로는 이슈
상세가 한다). POST 라우트는 하나도 안 만든다.
"""
import dataclasses
import hashlib
import io
import csv
import json
import os
import posixpath
import subprocess
import threading
import time
import urllib.parse

import sessionref
import mdrender
import work
import codeopen
import codeview
import config
import gitlog
import ui

from concurrent.futures import ThreadPoolExecutor

NotFound = gitlog.NotFound
Resp = codeview.Resp

NAV_HOME = "/live"
ACTIONS = ("f", "raw", "v")

# ── 예산(규칙 15 — 자르면 잘랐다고 말한다) ────────────────────────────────
# 이 머신엔 OOM 이력이 있다(`codeview.py` PREVIEW_MAX_BYTES 주석). 목록·본문·
# 바이트 셋 다 상한을 둔다.
LIST_MAX = 300                  # 변경 파일 목록 한 화면 상한
DIFF_MAX_LINES = 600            # 파일 1개 diff 줄 상한(diff_report.MAX_FILE_LINES 와 같은 값)
TEXT_MAX_BYTES = codeview.CODE_VIEW_MAX_BYTES        # 2MB — 본문으로 읽는 상한
RAW_MAX_BYTES = 16 * 1024 * 1024                     # raw 한 응답 상한(413)
SNIFF = codeview.BLOB_SNIFF_BYTES                    # 유형 판정용 머리 바이트
CSV_MAX_ROWS = codeview.CSV_MAX_ROWS
PROBE_WORKERS = 8               # 목록 화면의 워크트리 병렬 조회(실측 19개 1,069ms → 314ms)

# ── 스트림 예산(2차 판 — 목록이 아니라 내용이 본체다) ─────────────────────
# 워크트리 화면은 이제 **대화창처럼 내용을 바로 펴 놓은 스트림**이다. 무엇을
# 펴 둘지는 예산으로 정한다 — 다 펴면 폰에서 못 읽고, 안 펴면 1차와 같아진다.
# 값은 **부를 때마다 모듈 속성으로 읽는다**(`_read_work` 의 상한과 같은 규약 —
# 기본 인자에 박으면 def 시점에 굳어 테스트가 monkeypatch 로 못 줄인다).
STREAM_BUDGET = 2000            # 위에서부터 펼치는 diff 줄 합계 상한
STREAM_PER_FILE = 300           # 한 파일이 스트림에서 차지할 수 있는 줄 상한
# **그림은 이 예산 밖에서 상위 N장을 편다.** 장식이 아니다: 최근순 + 줄 예산만
# 두면 위쪽 큰 텍스트 파일 몇 개가 예산을 다 먹어 **그림이 한 장도 안 보인다**
# (시안 실측: `code-find-in-files` 워크트리에서 그림 5장이 26~30번째라 전멸했다).
# 그림은 줄 비용이 사실상 0 인데 정보 밀도는 가장 높다 — 예산 루프 **밖의 별도
# 패스**로 골라야 이 성질이 지켜진다(루프 안 특례로 넣으면 예산이 다시 먹는다).
STREAM_IMAGES = 6

# `diff_report.render_diff` 가 **안 그리는** 머리줄. 「전문 보기 — N줄 더」가
# 거짓말을 안 하려면 남은 줄을 셀 때 같은 줄을 빼야 한다. 전문을 한 번 더
# 렌더해서 세지 않는 이유는 이 머신의 OOM 이력이다(`codeview.py`
# PREVIEW_MAX_BYTES 주석) — 큰 diff 를 세자고 HTML 로 다시 부풀릴 수는 없다.
# 두 곳이 갈리면 `test_diff_rest_count_agrees_with_the_renderer` 가 빨개진다.
DIFF_SKIP_PREFIXES = ("diff --git", "index ", "--- ", "+++ ", "new file",
                      "deleted file", "old mode", "new mode")

# 폴링 주기(ms). 목록은 워크트리 수만큼 git 을 도니 느리게, 상세는 촘촘히.
# **10초인 이유는 벽시계가 아니라 CPU 다**(리뷰 Important 6): 목록 한 번이 git
# 하위 프로세스 78개·CPU 1,732ms 다(벽시계 362ms 는 8스레드 뒤에 숨은 값이다).
# 5초 주기면 켜 둔 탭 하나가 코어의 ~35% 를 상시로 먹고, 이 머신엔 OOM 이력이
# 있다(`codeview.py` PREVIEW_MAX_BYTES 주석). 10초 + 아래 `_PROBE_TTL` 메모로
# 지문·조각 한 쌍이 조회를 한 번만 하게 해 ~17% 로 떨어뜨린다.
POLL_MS_INDEX = 10000
POLL_MS_DETAIL = 2000
# **스트림 화면은 파일 화면보다 느리게 돈다**(재리뷰 Important 3). 2차에서 몸통이
# 목록에서 내용으로 바뀌며 조각 한 장이 워크트리의 diff 를 통째로 뜨게 됐다 —
# 파일 화면 하나와 값이 같을 이유가 사라졌다. 실측(이 머신, CPU · git 자식 포함,
# 2026-09-07): 조각 한 장이 EdgeSquare 268ms · site-a-sse-leak-v3 381ms ·
# webtop-copy-feature 479ms · `.claude` **1,476ms**. 여기에 지문(`/v`)이 매 주기
# 480ms 를 더 쓴다 — 2초면 `.claude` 탭 하나가 코어의 98% 다. 목록을 5초→10초로
# 늘린 바로 그 셈이고(아래 `POLL_MS_INDEX` 주석), 이쪽이 그때 목록보다 무겁다.
# **절대값은 그 워크트리의 변경 집합 크기를 따라 움직인다**(같은 날 `.claude` 가
# 커밋으로 줄자 402ms 였다) — 그래서 최악을 기준으로 잡는다. 4.5초 + 아래 `_fp_of`
# 의 중복 제거로 98% → 33%. 파일 화면(`POLL_MS_DETAIL`)은 자기 파일 하나만 보므로 2초 그대로.
POLL_MS_STREAM = 4500
# 목록 조회 메모 수명(초). 지문(`?fp=1`)과 조각(`?frag=1`)은 **연달아** 오므로
# 이 창 안에서 한 번만 git 을 돈다. 값이 폴링 주기보다 훨씬 짧아 화면이 낡지 않는다.
PROBE_TTL_SEC = 2.0
# 변경 집합 메모 수명(초) — **`?sec=1` 절 조각 전용**이다(`changes_cached` 참조).
# 사람이 접힌 절 여럿을 편 뒤 스왑이 오면 조각 요청이 **동시에** 몰리는데, 그때
# 같은 워크트리를 N 번 훑던 것을 한 번으로 접는다. 폴링 주기보다 훨씬 짧다.
CHANGES_TTL_SEC = 1.5

# 지문 자리의 두 리터럴. **조각이 `data-lvfp` 로 광고하는 값과 `/v` 가 내는 값은
# 언제나 같아야 한다** — 다르면 클라이언트가 매 주기 "바뀌었다"로 읽어 서 있는
# 화면을 계속 다시 받는다. 16자리 hex 와 절대 안 겹치는 글자로 둔다.
GONE_FP = "gone"                # 이 갈래의 변경 집합에 없는 경로
ERR_FP = "err"                  # 지문조차 못 구했다(그때는 다시 받는 게 맞다)

VIEW_ALL = "all"                # 이 판 전체 — merge-base 대비(기본)
VIEW_WT = "wt"                  # 지금 편집 중 — HEAD 대비
VIEWS = ((VIEW_ALL, "이 판 전체"), (VIEW_WT, "지금 편집 중"))

# 변경 코드 → (알약 종류, 사람 말). git 의 XY·name-status 를 한 글자로 접은 뒤 쓴다.
CODE_LABEL = {"A": ("ok", "추가"), "M": ("warn", "수정"), "D": ("bad", "삭제"),
              "R": ("idle", "이름변경"), "C": ("idle", "복사"),
              "T": ("idle", "타입변경"), "?": ("ok", "새 파일"),
              "U": ("bad", "충돌")}
KIND_LABEL = {"image": "이미지", "binary": "이진", "md": "문서", "json": "JSON",
              "csv": "표", "html": "HTML", "code": "코드"}


# ── 워크트리 허용목록 ─────────────────────────────────────────────────────

@dataclasses.dataclass(frozen=True)
class WT:
    slug: str
    path: str
    repo: str          # 이 워크트리가 속한 저장소 루트
    trunk: str         # 이 저장소의 base 브랜치(`config.MERGE_REPOS[*]["base"]`)


def _trunk_map():
    """저장소 루트 → base 브랜치. **정본은 `config.MERGE_REPOS` 다** — 머지 큐가
    이미 저장소별 base 를 들고 있고(edge=develop · claude=main), 여기서 따로
    적으면 둘이 갈리는 날이 온다. 모르는 저장소는 빈 문자열(기준선 못 잡음)."""
    out = {}
    for spec in config.MERGE_REPOS.values():
        p = spec.get("path") or ""
        if p:
            out[os.path.realpath(p)] = str(spec.get("base") or "")
    return out


def worktrees():
    """허용목록 — (슬러그 → WT). `codeopen.worktree_map` 을 저장소별로 불러
    **어느 저장소의 워크트리인지**를 함께 든다(base 브랜치를 고르려면 필요하다).
    슬러그가 여러 저장소에 겹치면 그 슬러그는 통째로 뺀다(fail-closed — 아무거나
    열면 사람이 엉뚱한 워크트리를 자기 것으로 믿는다, `codeopen.resolve` 와 같은 판단).

    **원격 보기 워크트리는 뺀다**(이슈 #1374 C26) — 세션이 도는 워크트리가 아니다. `codeopen.worktree_map` 은
    그대로 두어 `/o/remote-view-<키>` 302 는 산다."""
    import remoteview
    trunks = _trunk_map()
    seen = {}
    for repo in config.CODE_OPEN_REPOS:
        base = trunks.get(os.path.realpath(repo), "")
        for slug, paths in codeopen.worktree_map([repo]).items():
            for p in paths:
                if remoteview.key_of_path(p):
                    continue
                seen.setdefault(slug, []).append(WT(slug, p, repo, base))
    return {slug: rows[0] for slug, rows in seen.items() if len(rows) == 1}


class NoWorktree(NotFound):
    """워크트리 **자체**가 허용목록에 없다(머지 뒤 정리 등) — 파일이 이 갈래에서 잠깐
    빠진 404 와 갈라야 한다(#760 G1-23): 그 404 의 나가는 길(이 워크트리 목록·다른
    갈래)은 여기선 전부 같은 404 로 되돈다."""


def resolve(slug):
    wt = worktrees().get(slug or "")
    if wt is None:
        raise NoWorktree("없는 워크트리: " + str(slug)[:60])
    return wt


# ── git(읽기 전용) ────────────────────────────────────────────────────────

def _git(wt_path, *args):
    """텍스트 조회. I/O 는 `gitlog._git`(60초·`GitError`) 한 곳으로 — diff-report 의
    `git()` 은 실패에 `SystemExit` 를 던져 핸들러 스레드를 죽인다(gitlog 머리 주석)."""
    return gitlog._git(wt_path, *args)


def _git_rc(wt_path, *args):
    """rc 를 그대로 받는 갈래. `git diff --no-index` 는 **다르면 rc 1** 이라
    `_git` 에 태우면 정상 결과가 GitError 가 된다 — 타임아웃 처리는 같다."""
    return gitlog._run(wt_path, *args)


# ── `diff` 일 처리기(하위 설계 2 의 4.4, 이슈 #1159) ────────────────────────
# 실행기가 세션 `cwd` 에서 `git diff` 를 떠 결과에 싣는다. 결과가 콘솔 DB(`work.result`)와 응답으로 가므로
# 상한을 두고, 넘치면 `--stat` 만 싣는다. DB 를 열지 않는다(실행기 머신에서 돈다).
DIFF_JOB_MAX_BYTES = 512 * 1024
DIFF_JOB_TIMEOUT = 30


def run_diff(payload):
    """`work` 처리기 `diff` — `(결과, 끝 상태, 결과)`. 페이로드 `{"cwd"}`. 결과 `{"diff", "stat_only"}` —
    `git -C cwd diff` 가 `DIFF_JOB_MAX_BYTES` 를 넘으면 `git diff --stat` 만(같은 상한에서 자른다) 싣고
    `stat_only` 가 참이다.
    git 이 실패하거나 시간을 넘기면 `failed`(`{"error"}`). `cwd` 가 없으면 `work.Refused`."""
    cwd = payload.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        raise work.Refused("diff 페이로드에 cwd 가 없다")

    def git(*args):
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True,
                              timeout=DIFF_JOB_TIMEOUT)

    try:
        p = git("diff")
        stat_only = p.returncode == 0 and len(p.stdout) > DIFF_JOB_MAX_BYTES
        if stat_only:
            p = git("diff", "--stat")
    except (OSError, subprocess.TimeoutExpired) as e:
        result = {"error": f"{e.__class__.__name__}: {e}"[:300]}
        return result, "failed", result
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip()
        result = {"error": (err or f"git diff rc={p.returncode}")[:300]}
        return result, "failed", result
    # `--stat` 도 파일 수천 개면 커진다 — 같은 상한에서 자른다.
    out = p.stdout[:DIFF_JOB_MAX_BYTES] if stat_only else p.stdout
    result = {"diff": out.decode("utf-8", "replace"), "stat_only": stat_only}
    return result, "done", result


work.register("diff", run_diff)


def _show_bytes(wt_path, rev, path):
    """`git show <rev>:<path>` 바이트. `_git` 은 텍스트 디코드라 이미지에 못 쓴다 —
    `codeview.read_blob` 이 같은 이유로 자체 subprocess 를 쓴다(그 선례를 따른다)."""
    try:
        p = subprocess.run(["git", "-C", wt_path, "show", f"{rev}:{path}"],
                           capture_output=True, timeout=gitlog.GIT_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        raise gitlog.GitError(f"git show 가 {gitlog.GIT_TIMEOUT_SEC}초 안에 안 끝났다")
    if p.returncode != 0:
        raise NotFound("기준 시점에 없는 경로: " + path[:60])
    return p.stdout


def head_info(wt_path):
    """(HEAD sha, 브랜치 이름 또는 ""). 한 번의 rev-parse 로 둘 다 — detached 는
    `--abbrev-ref` 가 `HEAD` 를 내므로 빈 이름으로 접는다."""
    out = _git(wt_path, "rev-parse", "HEAD", "--abbrev-ref", "HEAD").split()
    sha = out[0] if out else ""
    name = out[1] if len(out) > 1 else ""
    return sha, ("" if name == "HEAD" else name)


def baseline(wt, view):
    """(기준 ref, 사람 말, 사유). 못 잡으면 ref 는 빈 문자열 — 화면이 그 사유를
    말하고 `지금 편집 중` 갈래로 안내한다(조용히 HEAD 로 눕히지 않는다)."""
    if view == VIEW_WT:
        return "HEAD", "HEAD(미커밋만)", ""
    if not wt.trunk:
        return "", "", f"이 저장소({wt.repo})의 base 브랜치를 모른다"
    try:
        base = _git(wt.path, "merge-base", wt.trunk, "HEAD").strip()
    except gitlog.GitError as e:
        return "", "", f"merge-base {wt.trunk} HEAD 실패: {e}"
    if not base:
        return "", "", f"merge-base {wt.trunk} HEAD 가 비었다"
    return base, f"{wt.trunk} 갈림점 {base[:10]}", ""


# ── 변경 집합 ─────────────────────────────────────────────────────────────

@dataclasses.dataclass
class Change:
    code: str          # A M D R C T ? U
    path: str
    orig: str = ""     # 이름변경·복사의 옛 경로
    raw: str = ""      # git 원문 코드(XY 또는 R100) — 접기 전 값을 title 로 낸다
    add: str = ""      # numstat +
    dele: str = ""     # numstat -


@dataclasses.dataclass
class Changes:
    view: str
    base: str
    base_label: str
    base_err: str
    head: str
    branch: str
    rows: list
    total: int
    truncated: bool
    by_path: dict
    # `git status` 가 낸 경로 전부 = 「지금 편집 중」 갈래의 집합. 두 갈래 모두
    # status 를 부르므로 공짜로 들고 다닌다 — 파일 화면의 갈래 알약이 "저쪽에도
    # 이 파일이 있나"를 git 재호출 없이 판정하는 자리다(리뷰 Important 2).
    status_paths: set = dataclasses.field(default_factory=set)


def _fold_xy(xy):
    """porcelain 의 XY 두 글자 → 한 글자. `??` 는 미추적, 그 밖은 index(X)를
    우선하되 비었으면 worktree(Y). `MM`(스테이지 뒤 재수정)은 M 이다."""
    xy = (xy or "  ")[:2]
    if xy[0] == "?":
        return "?"
    if "U" in xy or xy in ("AA", "DD"):
        return "U"
    return (xy[0] if xy[0] not in (" ", "?") else xy[1]).strip() or "M"


def parse_status_z(raw):
    """`git status --porcelain -z -uall` → [Change]. `-z` 는 경로를 인용하지
    않는다(따옴표 파싱이 필요 없다). 이름변경 항목은 `XY <새경로>\\0<옛경로>\\0`
    로 **새 경로가 먼저** 온다 — `--name-status -z` 와 순서가 반대다."""
    parts = (raw or "").split("\0")
    out, i = [], 0
    while i < len(parts):
        rec = parts[i]
        i += 1
        if len(rec) < 4 or rec[2] != " ":
            continue
        xy, path = rec[:2], rec[3:]
        code, orig = _fold_xy(xy), ""
        if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
            orig = parts[i] if i < len(parts) else ""
            i += 1
        out.append(Change(code=code, path=path, orig=orig, raw=xy))
    return out


def parse_name_status_z(raw):
    """`git diff --name-status -z <base>` → [Change]. 레코드는 `상태\\0경로\\0`,
    이름·복사는 `R100\\0옛경로\\0새경로\\0`(**옛 경로가 먼저**)."""
    parts = [p for p in (raw or "").split("\0")]
    out, i = [], 0
    while i < len(parts):
        st = parts[i]
        i += 1
        if not st:
            continue
        code = st[0]
        if code in ("R", "C"):
            orig = parts[i] if i < len(parts) else ""
            path = parts[i + 1] if i + 1 < len(parts) else ""
            i += 2
            if not path:
                continue
            out.append(Change(code=code, path=path, orig=orig, raw=st))
            continue
        path = parts[i] if i < len(parts) else ""
        i += 1
        if not path:
            continue
        out.append(Change(code=code, path=path, raw=st))
    return out


def parse_numstat_z(raw):
    """`git diff --numstat -z <base>` → {경로: (+, -)}. 이진은 `-\\t-` 로 온다.
    이름변경은 경로 자리가 비고 옛·새 경로가 별도 NUL 필드로 따라온다."""
    parts = (raw or "").split("\0")
    out, i = {}, 0
    while i < len(parts):
        rec = parts[i]
        i += 1
        if not rec:
            continue
        f = rec.split("\t")
        if len(f) < 3:
            continue
        add, dele, path = f[0], f[1], f[2]
        if path == "":
            frm = parts[i] if i < len(parts) else ""
            i += 1
            to = parts[i] if i < len(parts) else ""
            i += 1
            path = to or frm
        if path:
            out[path] = (add, dele)
    return out


def view_of(raw):
    v = (raw or "").strip()
    return v if v in (VIEW_ALL, VIEW_WT) else VIEW_ALL


def changes(wt, view):
    """이 갈래의 변경 집합 — **경로 허용목록의 값**이다.

    `이 판 전체`: `git diff --name-status -z <base>`(커밋분+미커밋분) **더하기**
    미추적 파일. 미추적은 `git diff` 에 절대 안 나오므로 status 로 따로 걷는다.
    `지금 편집 중`: `git status --porcelain -z -uall` 하나로 끝난다(스테이지·
    작업트리·미추적을 전부 든다)."""
    head, branch = head_info(wt.path)
    base, base_label, base_err = baseline(wt, view)
    rows = []
    if base_err:
        return Changes(view, "", "", base_err, head, branch, [], 0, False, {}, set())
    if view == VIEW_WT:
        rows = parse_status_z(_git(wt.path, "status", "--porcelain", "-z", "-uall"))
        st_paths = {c.path for c in rows}
        numstat = parse_numstat_z(_git(wt.path, "diff", "--numstat", "-z", "HEAD"))
    else:
        rows = parse_name_status_z(
            _git(wt.path, "diff", "--name-status", "-z", base))
        seen = {r.path for r in rows}
        st = parse_status_z(_git(wt.path, "status", "--porcelain", "-z", "-uall"))
        st_paths = {c.path for c in st}
        # 미추적은 `git diff` 관할 밖이다 — 여기서 안 얹으면 방금 만든 파일이
        # 「이 판 전체」에서 통째로 안 보인다.
        rows += [c for c in st if c.code == "?" and c.path not in seen]
        numstat = parse_numstat_z(_git(wt.path, "diff", "--numstat", "-z", base))
    for c in rows:
        n = numstat.get(c.path)
        if n:
            c.add, c.dele = n
    rows.sort(key=lambda c: c.path)
    by_path = {c.path: c for c in rows}
    total = len(rows)
    shown = rows[:LIST_MAX]
    return Changes(view, base, base_label, "", head, branch, shown, total,
                   total > LIST_MAX, by_path, st_paths)


_changes_cache = {}                  # (슬러그, 절대경로, 갈래) → (잰 시각, Changes)
_changes_lock = threading.Lock()     # 캐시 dict 보호
_changes_keylock = {}                # 키별 계산 잠금 — 같은 키 동시 요청은 한 번만 돈다


def _copy_changes(ch):
    """메모가 내보낼 **사본**. `Change` 까지 새로 뜬다 — 소비자가 한 글자라도 고치면
    그 뒤 모든 화면이 그 값을 물려받는다. `probe_all_cached` 가 사본을 내는 이유와
    같은 계열이되, 여기 재료는 **가변 dataclass** 라 얕은 사본으로는 부족하다.
    `rows` 는 `by_path` 의 사본을 그대로 가리켜 둘의 동일성이 원본과 같게 선다."""
    by_path = {p: dataclasses.replace(c) for p, c in ch.by_path.items()}
    rows = [by_path[c.path] for c in ch.rows]
    return dataclasses.replace(ch, rows=rows, by_path=by_path,
                               status_paths=set(ch.status_paths))


def changes_cached(wt, view, *, fresh=False):
    """`changes()` 의 짧은 TTL 메모 — **`render_section`(`?sec=1`) 한 곳만 쓴다.**

    왜 필요한가(재리뷰 Critical): 절 조각은 요청마다 변경 집합을 처음부터 다시
    세웠다(이 머신 실측 2026-09-07 · CPU: EdgeSquare 131ms · site-a-sse-leak-v3 139ms ·
    webtop-copy-feature 143ms · `.claude` **480ms**). 사람이 접힌 절 여럿을 펴 두면
    스왑 뒤 복원 요청이 **동시에** 몰려 그 값을 그대로 곱한다 — 여기서 한 번으로 접는다.

    **왜 이 한 곳만인가.** 조각이 광고하는 `data-lvfp` 와 `/v` 가 서로 **다른 나이의
    집합**을 보면 두 값이 갈려 서 있는 화면을 매 주기 통째로 다시 받는다 — 이 모듈이
    이미 두 번 겪은 계열이다(`file_fp`·`index_fingerprint` 주석). 절 조각은
    `#livebody` 도 `data-lvfp` 도 **안 낸다** — 그 사고가 구조적으로 불가능한 유일한
    입구다. 워크트리 화면의 중복 조회는 메모가 아니라 `_fp_of` 로 걷었다(한 요청 안에서
    같은 집합을 두 번 안 센다). 이 경계를 넓히지 마라.

    `fresh=True` 는 메모를 건너뛴다 — 허용목록 판정이 **낡은 집합 때문에 "없다"고
    말하지 않게** 하는 자리다(`render_section`). 눌러도 아무 일이 안 나는 손잡이는
    거짓말이라는 `_diff_body` 주석의 규칙이 여기에도 선다.

    같은 키를 동시에 물으면 하나만 git 을 돌고 나머지는 그 결과를 받는다(키별 잠금이라
    다른 워크트리끼리는 안 기다린다). 계산을 잠금 밖에 두면 동시에 몰린 N 개가 전부
    빗나가 메모가 있으나 마나 해진다."""
    key = (wt.slug, wt.path, view)
    if not fresh:
        hit = _changes_fresh_hit(key)
        if hit is not None:
            return hit
    with _changes_lock:
        lock = _changes_keylock.setdefault(key, threading.Lock())
    with lock:
        if not fresh:
            # 잠금을 기다리는 사이 앞선 요청이 이미 채웠을 수 있다.
            hit = _changes_fresh_hit(key)
            if hit is not None:
                return hit
        got = changes(wt, view)
        now = time.monotonic()
        with _changes_lock:
            _changes_cache[key] = (now, got)
            # 안 보는 워크트리를 영원히 들고 있지 않는다(이 머신엔 OOM 이력이 있다).
            for k, (at, _v) in list(_changes_cache.items()):
                if now - at > 10 * CHANGES_TTL_SEC:
                    del _changes_cache[k]
    return _copy_changes(got)


def _changes_fresh_hit(key):
    """TTL 안이면 사본, 아니면 None."""
    with _changes_lock:
        hit = _changes_cache.get(key)
    if hit is None or time.monotonic() - hit[0] >= CHANGES_TTL_SEC:
        return None
    return _copy_changes(hit[1])


def alt_has(wt, ch, path):
    """**다른 갈래에도 이 경로가 있나** — 파일 화면의 갈래 알약이 죽은 링크를
    내지 않게 하는 판정(리뷰 Important 2: 방금 커밋한 워크트리는 `git status` 가
    0건이라 「지금 편집 중」 링크가 404 였다).

    `이 판 전체` → `지금 편집 중` 은 **공짜**다(`ch.status_paths` 가 그 집합).
    반대 방향만 git 두 번(merge-base·name-only)을 더 쓴다 — 파일 화면 렌더에서만
    돌고 목록·지문 경로는 안 탄다. 못 물어보면 **True** 로 접는다: 링크가 살아
    있다가 404 를 만나면 그 404 도 폴링을 잇고 목록으로 가는 길을 내므로
    (`handle` 의 NotFound 갈래), 여기서 fail-closed 로 굴면 멀쩡한 링크만 죽는다."""
    if ch.view == VIEW_ALL:
        return path in ch.status_paths
    try:
        base, _label, err = baseline(wt, VIEW_ALL)
        if err:
            return True
        names = {x for x in _git(wt.path, "diff", "--name-only", "-z", base).split("\0") if x}
    except Exception:  # noqa: BLE001 — 못 물어봤으면 링크를 죽이지 않는다
        return True
    c = ch.by_path.get(path)
    return path in names or (c is not None and c.code == "?")


# ── 작업트리 파일 읽기(심링크 방어) ───────────────────────────────────────

def work_file(wt, path):
    """워크트리 안 실체 경로 — realpath 가 워크트리 아래일 때만. 없거나 밖을
    가리키면 None(`codeview._snap_file` 과 같은 방어). 실측 근거: `?? CLAUDE.md`
    는 `~/.claude/project-configs/…` 로 나가는 심링크다.

    **심링크는 그 자신을 받아들인다**(P25, 이슈 #746 I1 재리뷰) — 가리키는
    대상이 존재하는지·파일인지는 안 본다(`os.path.isfile` 만 보면 대상이 없거나
    디렉터리인 심링크가 조용히 빠지고, 대상이 있으면 **그 대상을 연 것**과
    다를 게 없어져 버린다 — 정확히 이게 뚫린 자리였다: `.gitignore` 된 파일을
    가리키는 심링크가 `git status` 엔 심링크 자신(`??`)만 미추적으로 찍히므로,
    대상을 그대로 열면 gitignore 관문을 심링크 하나로 우회한다).

    **판정은 여전히 대상(realpath)이 결정한다**(재리뷰로 정정 — 이전 문구가
    "자기 자신이 워크트리 경계 안에 있으면"이라 적어 심링크 파일 자신의 위치가
    기준인 것처럼 읽혔다. 심링크 파일은 `path`(관문을 지난 상대 경로)로 만들어져
    **늘** 워크트리 안이라 그 조건은 항상 참이고 아무것도 안 가른다). 아래
    `real == root or real.startswith(root + os.sep)` 판정 그대로 — 대상이 안을
    가리키면(realpath 가 워크트리 아래로 풀리면) 이 함수는 **심링크 경로 자체**
    를 낸다 — 호출부(`_read_work`·`_row_kind`·`render_raw`)가 `os.path.islink`
    로 다시 갈라 **따라가지 않고** 그 글자(`os.readlink`)를 낸다(git 의 심링크
    blob 과 같은 뜻). 대상이 밖을 가리키면(realpath 가 워크트리 밖으로 풀리면)
    **심링크 파일 자신은 안에 있어도** 여전히 거부한다 — 이 판정 자체는
    그대로다(기존 테스트 불변, `test_symlink_pointing_outside_the_worktree_is_
    not_read`)."""
    full = os.path.join(wt.path, path)
    root = os.path.realpath(wt.path)
    try:
        if not (os.path.islink(full) or os.path.isfile(full)):
            return None
        real = os.path.realpath(full)
    except OSError:
        return None
    return full if real == root or real.startswith(root + os.sep) else None


def _stat_sig(wt, path):
    """지문 재료 — `lstat`(심링크를 따라가지 않는다: 링크가 다른 곳을 가리키게
    바뀐 것도 변경이다 — 이미 P25 와 같은 정책이다, 이슈 #746 I1 재리뷰로 재확인).
    없으면 `-`."""
    try:
        st = os.lstat(os.path.join(wt.path, path))
        return f"{int(st.st_mtime_ns)}:{st.st_size}"
    except OSError:
        return "-"


def _mtime_ns(wt, path):
    """정렬용 수정 시각(ns). **`_stat_sig` 를 다시 쓴다** — 따로 stat 하면 두 곳이
    심링크 정책(lstat)에서 갈릴 수 있다. 사라진 파일(`-`)은 -1 이라 맨 뒤로 간다."""
    sig = _stat_sig(wt, path)
    head = sig.split(":", 1)[0]
    return int(head) if head.isdigit() else -1


def stream_order(wt, ch):
    """**최근 수정 순**(방금 고친 것이 맨 위) 변경 목록.

    `changes()` 의 `rows` 는 경로순이고 이미 `LIST_MAX` 로 잘려 있다 — 그걸 다시
    세우면 **방금 고친 파일이 경로순 상한 밖이라는 이유로 통째로 안 보인다**.
    그래서 전수(`ch.by_path`)에서 세운 뒤 자른다. 대화창처럼 "방금 뭘 했나"가
    맨 위에 오는 것이 이 화면의 존재 이유라, 자르기보다 순서가 먼저다."""
    rows = list(ch.by_path.values())
    rows.sort(key=lambda c: (-_mtime_ns(wt, c.path), c.path))
    return rows


def _sec_sig(wt, c):
    """절 지문 — `상태:추가:삭제:<stat>`. 클라이언트가 갱신 전후를 대조해 **새로 온
    절**과 **내용이 바뀐 절**을 가른다(전자는 슬라이드 인, 후자는 배경 플래시).

    **개수가 아니라 값이다.** 시안 서버가 주입 목록을 `len()` 으로 셌더니 기존
    절을 고쳐도 값이 안 갈려 폴링이 그 변경을 통째로 놓쳤다 — 재료는 언제나
    값으로 해시한다(모듈 전체 지문 `fingerprint` 가 `_stat_sig` 를 파일마다
    넣는 것과 같은 이유)."""
    return f"{c.code}:{c.add or '0'}:{c.dele or '0'}:{_stat_sig(wt, c.path)}"


# ── 지문(폴링) ────────────────────────────────────────────────────────────

def file_fp(wt, ch, path):
    """**한 파일만의 지문**(리뷰 Important 7). 파일 화면이 워크트리 전체 지문을
    보면 남의 파일이 바뀔 때마다 `#livebody` 가 통째로 갈리고, 새 요소라
    `.diff{overflow-x:auto}`·`.tablewrap`·`.lvshot` 의 **가로 스크롤이 0 으로
    되돌아간다** — 옆으로 밀어 읽던 자리를 2초마다 잃는다.

    **HEAD sha 는 여기에도 들어간다**: 세션이 커밋하면 그 파일은 디스크에서
    한 글자도 안 바뀌는데 화면은 바뀌어야 한다(기준선이 base 라 커밋분이 이
    파일의 차이에 그대로 남는다). 빼면 커밋 순간 갱신이 멈춘다.

    집합에서 사라진 경로는 **`GONE` 글자 그대로**를 낸다 — 안정된 값인 것만으로는
    부족하고, **조각이 광고하는 값과 글자까지 같아야 한다**. 해시를 내면 조각의
    `data-lvfp="gone"` 과 영원히 안 맞아(`String(j.fp)===was` 가 늘 거짓) 서 있는
    화면을 2초마다 통째로 다시 받는다 — 알약은 "방금 바뀌었다"를 켜고, 지문 장치가
    막으려던 바로 그 "읽던 자리를 잃는" 일이 그 화면에서만 상시로 일어난다.
    `fails` 가 0 이라 백오프도 안 걸린다(2026-09-07 재리뷰 실측, 8197 배포본에서
    `data-lvfp="gone"` vs `{"fp":"2184f8f02aed0958"}`).

    이 값이 **되살아남을 막지 않는다**: 파일이 돌아오면 해시로 바뀌므로 조각이
    한 번 다시 받아 정상 화면으로 복귀한다."""
    c = ch.by_path.get(path)
    if c is None:
        return GONE_FP
    h = hashlib.sha1()
    h.update(f"{ch.head}|{ch.base}|{ch.view}|{path}|{ch.base_err}".encode())
    h.update(f"|{c.code}|{c.orig}|{c.add}|{c.dele}|"
             f"{_stat_sig(wt, path)}".encode())
    return h.hexdigest()[:16]


def fingerprint(wt, view, path=None):
    """싼 지문 — 바뀌었을 때만 본문을 다시 받게 하는 값. `path` 를 주면 그 파일
    하나의 지문(`file_fp`)이다.

    **HEAD sha 가 들어간다**: 세션이 커밋하면 작업트리는 오히려 깨끗해지는데
    화면은 바뀌어야 한다(기준선이 base 라 커밋분도 보인다)."""
    return _fp_of(wt, changes(wt, view), view, path)


def _fp_of(wt, ch, view, path=None):
    """**이미 손에 든 변경 집합**으로 지문을 센다(재리뷰 Important 3).

    화면을 그리는 쪽이 `changes()` 를 이미 한 번 돌았으면 지문을 세자고 또 돌 이유가
    없다 — 실측(2026-09-07 · CPU · git 자식 포함): 이 중복이 워크트리 조각 한 장의
    **1/3** 이었다(`.claude` 480ms/1,476ms · 같은 날 집합이 준 뒤 재측 132ms/402ms ·
    webtop-copy-feature 144ms/501ms). 값은 `fingerprint` 와 **글자까지 같다**(같은
    함수다) — 광고 지문과 `/v` 가 갈리면 서 있는 화면을 매 주기 다시 받는다."""
    if path is not None:
        # `path` 는 사용자 입력이지만 **허용목록의 키로만** 쓴다 — 집합에 없으면
        # `file_fp` 가 파일시스템을 아예 안 만진다(`_stat_sig` 는 c 가 있을 때만).
        return {"fp": file_fp(wt, ch, path), "n": ch.total,
                "head": ch.head[:10], "at": int(time.time())}
    h = hashlib.sha1()
    h.update(f"{ch.head}|{ch.base}|{view}|{ch.total}|{ch.base_err}".encode())
    for c in sorted(ch.by_path.values(), key=lambda c: c.path):
        h.update(f"\n{c.code}|{c.path}|{_stat_sig(wt, c.path)}".encode())
    return {"fp": h.hexdigest()[:16], "n": ch.total, "head": ch.head[:10],
            "at": int(time.time())}


def index_fingerprint(wt_list, sess):
    """목록 화면의 지문. **순서에 안 흔들린다** — 재료를 정렬해 놓고 셈한다.

    그러지 않았을 때 실제로 난 일(2026-09-07 재분류): `/live?fp=1` 은 `probe_all_cached`
    가 준 **원래 순서**로 셈하고, 뒤이어 오는 `?frag=1` 은 `render_index` 가 그 목록을
    **제자리 정렬한 뒤** 셈했다. 같은 내용인데 두 입구가 다른 값을 냈고, 클라이언트는
    매 주기 "바뀌었다"로 읽어 서 있는 목록을 통째로 다시 받으며 「방금 바뀌었다」를
    켰다 — 방금 고친 파일 화면 결함과 같은 해악이, 사람이 가장 먼저 보는 화면에서.

    **연달아 부르면 멀쩡해 보이는 게 함정이었다**: 한 번 제자리 정렬되고 나면 그 뒤
    `fp=1` 은 이미 정렬된 캐시를 봐서 값이 맞는다. 그런데 폴링 주기(10초)가 메모
    수명(2초)보다 기니 **실사용에선 늘 식은 캐시**다 — 간헐이 아니라 상시였다.
    실측(8197 배포본): 연속 호출 `139d56…` 일치 · 3.5초 쉰 뒤 `1edda6…` vs `139d56…`.

    순서를 빼도 잃는 게 없다: 화면의 정렬 키(세션 유무·변경 수·슬러그)가 전부 이미
    해시 재료 안에 있어, 순서가 바뀌면 재료도 바뀐다.

    세션 목록도 정렬한다 — `claude agents --json` 이 같은 세션을 다른 차례로 주면
    내용이 같은데 지문만 흔들린다(같은 계열의 사각)."""
    rows = []
    for p in wt_list:
        sig = "?" if p.err else f"{p.head}|{p.n_all}|{p.n_wt}"
        rows.append(f"{p.wt.slug}|{sig}")
    h = hashlib.sha1()
    for line in sorted(rows):
        h.update(("\n" + line).encode())
    if sess is None:
        h.update(b"\nsess:unknown")
    else:
        for path in sorted(sess):
            for a in sorted(sess[path], key=lambda a: (str(a.get("id")),
                                                       str(a.get("state")))):
                h.update(f"\ns|{path}|{a.get('id')}|{a.get('state')}".encode())
    return {"fp": h.hexdigest()[:16], "n": len(wt_list), "at": int(time.time())}


# ── 라이브 세션 ───────────────────────────────────────────────────────────

def sessions_by_worktree(agents, wt_map):
    """{워크트리 절대경로: [세션 행]}. `claude agents --json` 의 `cwd` 를 허용목록
    경로에 맞춘다 — cwd 는 워크트리 루트일 수도, 그 **하위 디렉터리**일 수도 있다.
    어디에도 안 맞는 cwd 는 버린다.

    **가장 긴 일치를 고른다**: `.worktrees/` 가 저장소 루트 아래라 루트도 접두로
    걸린다 — 짧은 쪽을 고르면 모든 워크트리 세션이 메인 체크아웃에 붙는다."""
    out = {}
    if not agents:
        return out
    roots = sorted({os.path.realpath(w.path): w.path for w in wt_map.values()}.items(),
                   key=lambda kv: -len(kv[0]))
    for a in (agents.values() if isinstance(agents, dict) else agents):
        cwd = str((a or {}).get("cwd") or "")
        if not cwd:
            continue
        try:
            real = os.path.realpath(cwd)
        except OSError:
            continue
        for root, orig in roots:
            if real == root or real.startswith(root + os.sep):
                out.setdefault(orig, []).append(a)
                break
    return out


def _session_href(sid):
    """세션 대화 링크 — 세션 제공자에 그 세션이 **있을 때만**(`exists`).

    mangru 수집기는 시간마다 돌아서 갓 뜬 세션은 아직 없다. 없는 채로 링크를
    내면 대화 화면이 200 + "세션을 못 불러왔다" 페이지를 낸다(404 마스킹,
    2026-08-14 실측) — 죽은 링크보다 **링크 없음**이 정직하다. 제공자가 없어도
    링크 없음이다."""
    if not sid:
        return ""
    provider = sessionref.get()
    return provider.href(sid) if provider.exists(sid) else ""


# 세션 상태 → (알약 종류, 아이콘). `claude agents --json` 의 state 값(working·blocked·done,
# `issues.SESSION_STATE_PILL` 과 같은 색). **blocked 는 사람 차례**라 done 과 같은 회색·
# 모래시계로 두면 폰에서 이름이 잘릴 때 둘이 똑같아 보인다(#760 G5-11). 모르는 값은 종전 기본값.
# 아이콘 이름은 폰트 부분집합에 있어야 한다 — `icon_scan` 은 이 표의 칸을 못 본다(셋 다 다른
# 화면이 `icon("…")` 리터럴로 써서 재생성에 남는다, docs/icons.md).
_SESSION_BADGE = {"working": ("ok", "play_circle"), "busy": ("ok", "play_circle"),
                  "blocked": ("warn", "hourglass_top"), "done": ("idle", "check_circle")}


def session_badges(rows):
    """세션 배지 HTML — 상태 + 이름. **표시 전용**이다(정지·메시지 없음).

    상태가 **앞**이다(#760 G5-11) — 알약은 끝부터 말줄임하므로 뒤에 두면 폰에서 이름에
    밀려 상태부터 잘렸다. 이름은 길이 상한이 없어 잘려도 되는 쪽이다(전문은 `title`)."""
    out = []
    for a in rows or ():
        state = str(a.get("state") or a.get("status") or "").strip()
        name = str(a.get("name") or "").strip() or str(a.get("id") or "")[:8]
        txt = f"{state} · {name}" if state else name
        kind, icon = _SESSION_BADGE.get(state, ("idle", "hourglass_top"))
        badge = ui.pill(kind, txt, icon)
        href = _session_href(str(a.get("sid") or ""))
        # 감싸개(`.sessb`)가 알약의 **폭 상한**을 연다 — 세션 이름은 길이 상한이
        # 없어 nowrap 알약이 폰 390 에서 문서를 408 로 밀었다(이슈 #395 · main
        # 선병합 실측). 잘린 글자는 `title` 이 그대로 갖는다.
        tip = ui.esc(txt)
        out.append(f'<a class="sessb" href="{ui.addr(ui.esc(href))}" title="{tip}">{badge}</a>'
                   if href else f'<span class="sessb" title="{tip}">{badge}</span>')
    return " ".join(out)


# ── URL ───────────────────────────────────────────────────────────────────

def url(slug="", action="", path="", **params):
    parts = ["/live"]
    if slug:
        parts.append(urllib.parse.quote(slug, safe=""))
        if action:
            parts.append(action)
            if path:
                parts.append(urllib.parse.quote(path))
    u = "/".join(parts)
    params = {k: v for k, v in params.items() if v not in (None, "", False)}
    return u + ("?" + urllib.parse.urlencode(params) if params else "")


def parse(raw_path):
    """`/live[/<슬러그>[/<동작>[/<경로>]]]` → 3-튜플."""
    segs = raw_path.split("/")            # ["", "live", slug, action, ...]
    if len(segs) < 2 or segs[1] != "live":
        return "", "", ""
    slug = urllib.parse.unquote(segs[2]) if len(segs) > 2 else ""
    action = segs[3] if len(segs) > 3 else ""
    sub = urllib.parse.unquote("/".join(segs[4:])) if len(segs) > 4 else ""
    return slug, action, sub


def norm_path(sub):
    """`codeview.norm_path` 와 같은 fail-closed 정규화 — 정규화하면 달라지는
    경로는 받지 않는다(같은 파일에 URL 이 여럿 생기면 그 다름이 검증 우회로가 된다)."""
    sub = sub or ""
    if not sub:
        raise NotFound("경로가 없다")
    if "\0" in sub or sub.startswith("/"):
        raise NotFound("허용되지 않는 경로")
    p = posixpath.normpath(sub)
    if p != sub.rstrip("/") or p in ("..", ".") or p.startswith("../"):
        raise NotFound("허용되지 않는 경로: " + sub[:60])
    return p


def check_path(ch, sub):
    """**이 판정이 임의 파일 읽기를 막는 유일한 관문이다** — 지금 그 갈래의 변경
    집합 안에 없는 경로는 404. 목록에서 잘려 안 보이는 파일도 집합에는 있으므로
    (`by_path` 는 전수) 상한이 열람을 막지는 않는다."""
    p = norm_path(sub)
    c = ch.by_path.get(p)
    if c is None:
        raise NotFound("이 갈래의 변경 목록에 없는 경로: " + p[:60])
    return c


# ── 폴링 스크립트 ─────────────────────────────────────────────────────────
#
# 화면의 존재 이유가 자동 갱신이라 **끝나지 않는다** — `ui.FRAG_JS`(4회)·
# `ui.CODE_JS`(15회)는 상한이 있고, 관전 화면에 그 상한을 쓰면 사람이 자리를
# 비운 사이 조용히 죽는다. 대신 실패가 이어지면 주기를 늘리고(최대 30초) 그
# 사실을 알약으로 말한다 — 조용한 실패 금지는 JS 에도 적용된다.
#
# **타이머로 통째로 갈아 끼우지 않는다**: 지문(`data-v`)이 바뀐 뒤에만 본문을
# 받아 `#livebody` 하나를 바꾼다(`ai_sessions._TAIL_JS` 가 전체 reload 를 버린
# 이유와 같다 — "스크롤·읽던 자리를 날려서"). 앵커 요소가 없으면 no-op 이고,
# innerHTML 앞에는 자기 `esc()` 를 둔다.
#
# **`document.hidden` 과 `offsetParent===null` 둘 다 본다**(리뷰 Important 6):
# 옛 `/dev` 셸(#748 에서 걷음)이 폰 폭에서 패널을 `display:none` 으로 감췄는데 그건
# `hidden` 을 안 켠다 — 안 보이는 패널이 영원히 목록을 폴링했다. 후자가 그 구멍을
# 막았고, 셸이 없어진 뒤에도 안 보이는 컨테이너 안의 폴링을 거르는 가드로 남긴다.
#
# **설명은 전부 여기(파이썬 주석)에 둔다 — JS 문자열 안에 `//` 한국어 주석을 넣지
# 마라.** `tests/test_css_hygiene.py` 는 CSS 처럼 생긴 본문을 골라 "셀렉터 자리에
# 한국어가 있나"를 보는데, 이 문자열은 `{cache:'no-store'}` 같은 꼴이 이미 다섯이라
# 그 스캐너에 걷힌다. 그 상태에서 `;` 나 `}` 뒤에 한국어 주석을 두면 그 줄이 통째로
# "죽은 셀렉터"로 잡혀 빨개진다(2026-09-07 실측).
LIVE_JS = """
(function(){
  var box=document.getElementById('livebody');
  if(!box||!window.fetch)return;
  var fails=0,busy=false,timer=null;
  function esc(s){return String(s).replace(/[&<>"]/g,function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function say(cls,txt){
    var p=document.getElementById('livepill');
    if(!p)return;
    p.className='pill '+cls;
    p.innerHTML='<span class="msr" aria-hidden="true">refresh</span> '+esc(txt);
  }
  function wait(){
    var b=parseInt(box.dataset.lvpoll||'2000',10)||2000;
    return fails?Math.min(b*Math.pow(2,fails),30000):b;
  }
  function arm(){clearTimeout(timer);timer=setTimeout(tick,wait());}
  function swap(h){
    var t=document.createElement('template');t.innerHTML=h;
    var n=t.content.firstElementChild;
    if(!n||n.id!=='livebody')throw new Error('조각 형식이 아니다');
    box.replaceWith(n);box=n;
  }
  function tick(){
    if(busy)return;
    if(document.hidden||box.offsetParent===null){arm();return;}
    busy=true;
    var was=box.dataset.lvfp;
    fetch(box.dataset.lvv,{cache:'no-store'})
      .then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.json();})
      .then(function(j){
        fails=0;
        if(!j||String(j.fp)===was){say('ok','자동 갱신 중');return null;}
        var hk=window.LVSTREAM||null;
        if(hk&&!hk.want(String(j.fp))){say('ok','새 변경이 쌓였다');return null;}
        if(hk)hk.pre(box);
        return fetch(box.dataset.lvfrag,{cache:'no-store'})
          .then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.text();})
          .then(function(h){swap(h);if(hk)hk.post(box);say('ok','방금 바뀌었다');});
      })
      .catch(function(e){
        fails++;
        say('warn',(fails<3?'갱신 재시도 중':'갱신이 안 된다 — 화면이 낡았다')
            +' · '+esc(e&&e.message||e));
      })
      .then(function(){busy=false;arm();});
  }
  window.LVPOLL={soon:function(){clearTimeout(timer);timer=setTimeout(tick,60);}};
  document.addEventListener('visibilitychange',function(){
    if(!document.hidden){clearTimeout(timer);timer=setTimeout(tick,200);}
  });
  arm();
})();
"""

# ── 스트림 스크립트(2차 판) ───────────────────────────────────────────────
#
# **`LIVE_JS` 와 이 스크립트의 분업**: 폴링·지문 대조·스왑은 `LIVE_JS` 몫이고,
# 여기는 스트림 화면의 **상호작용**(펼침·집중·이동·따라가기·강조)만 얹는다.
# 둘은 `window.LVSTREAM`(스트림이 거는 갈고리)과 `window.LVPOLL`(폴링이 내주는
# 즉시 재조회) 두 이름으로만 만난다.
#
# **함정 ①(스왑이 상태를 지운다).** `LIVE_JS.swap` 은 `#livebody` 를 통째로
# `replaceWith` 한다 — 펼침·집중·읽던 자리가 전부 날아간다. 1차 방어는
# **따라가기가 꺼져 있으면 아예 안 갈아엎는 것**(`want()` 가 false 를 낸다)이고,
# 갈아엎을 때는 `pre()` 가 모은 경로를 `post()` 가 되살린다.
#
# **그 되살림은 「사람이 편 절」만이다**(재리뷰 Critical). 처음엔 DOM 에서 펴져
# 있는 절을 전부 모았는데, 거기엔 **직전 `post()` 가 되살린 것**이 이미 들어 있다 —
# 되살릴 집합은 스왑마다 커지는데 서버가 예산 안에서 펴 주는 집합은 그대로라,
# 그 차이만큼 `?sec=1` 이 매 스왑 새로 나간다. 리뷰어 재현(60파일·스텝마다 5개
# 수정): 스텝 2 에 0건 · 스텝 5 에 14건 · 스텝 8 에 29건 · 스텝 11 에 **44건**,
# 천장은 `LIST_MAX` 다. 조각 한 건이 `.claude` 에서 CPU 480ms 니 2초 주기에서
# 코어 3개를 넘긴다 — 서버가 접힌 절에 git 을 안 부르려고 아낀 것을 클라이언트가
# 한 장씩 더 비싸게 도로 사는 꼴이다. 그래서 `expand()` 와 「전문 보기」가
# `data-lvopen` 표를 달고 `pre()` 는 **그 표가 붙은 절만** 모은다. 서버가 편 절은
# 서버가 다시 펴 주므로 되살릴 필요가 없다.
#
# **함정 ①-b(스트림이 나중에 붙는다).** 워크트리 화면은 변경 0건이거나 기준선을
# 못 잡으면 표식(`data-lvstream`) 없이 뜬다 — 그런데 갓 만든 워크트리도, 세션이
# 방금 커밋한 `?view=wt` 도 정확히 그 상태다(이 화면이 존재하는 이유가 그 순간이다).
# 첫 줄에서 표식을 보고 영영 물러나면, 잠시 뒤 세션이 첫 파일을 쓰고 스트림이
# 스왑으로 들어와도 **스크립트가 안 붙는다**(조각엔 `<script>` 가 없고 있어도
# `template.innerHTML` 은 실행하지 않는다) — 알약은 「따라가는 중」이라 적혀 있는데
# `◀ ▶`·단위 칩·배지·집중이 전부 죽은 손잡이고, 따라가기 방어가 없어 스왑이
# 읽던 자리를 매번 지운다. 그래서 이 스크립트는 **물러나지 않고 매 호출 `box()`
# 로 표식을 다시 찾는다** — 표식이 없으면 갈고리 셋이 없는 것처럼 군다
# (`want()` 는 true 를 내 목록·파일 화면의 1차 동작을 그대로 두고, `pre`·`post`
# 는 아무 일도 안 한다 — 특히 `post()` 의 `scrollTo(0,0)` 이 파일 화면의 읽던
# 자리를 지우면 안 된다).
#
# **함정 ②(배지가 폴링 횟수를 센다).** 지문이 갈렸는데 화면을 안 갈면 다음
# 주기에도 `data-lvfp` 는 옛 값이라 또 "다르다"가 된다 — 한 번 고쳤는데 3건·
# 5건으로 불어난다. 그래서 **마지막으로 센 지문(`S.seen`)을 따로 들고 같은
# 지문은 두 번 안 센다**.
#
# **함정 ②-b(배지가 집중 중엔 거짓말이 된다).** 집중(`focus`)은 `.lvsec` 만 감출
# 뿐 `.lvbar` 는 그대로라 배지가 뜬다. 그런데 `want()` 는 집중 중엔 언제나 false 라,
# 배지를 눌러 따라가기만 켜면 60ms 뒤 다시 false 가 되고 배지가 되돌아온다 —
# **눌러도 그 변경이 영원히 안 온다**. 따라잡기는 곧 집중에서 나오는 것이라,
# 배지 손잡이가 `unfocus()` 를 먼저 부른다. 같은 계열로 `unfocus()` 는 맨 위에
# 있으면 따라가기를 되켠다 — `scrollY=0` 에서 나오면 scroll 이벤트가 안 나서
# 화면이 「따라가기 멈춤」에 영영 앉아 있었다.
#
# **함정 ③(전역 키 층과 겹친다).** `ui.KEYS_JS` 가 이미 `j`·`k`(행 커서)·`n`
# (새 이슈)을 문서에 걸고 있다. 이 스크립트는 `page()` 안에서 **먼저** 실려
# 먼저 듣고, 스트림 화면에서만 `preventDefault()` 로 가져간다(그쪽은 첫 줄에서
# `defaultPrevented` 를 보고 물러난다). 다만 `g` 코드가 무장 중이면(`body.hk-g`)
# 손대지 않는다 — `g p`(/plan)·`g n`(/inbox) 가 우리 키와 글자가 겹친다.
#
# **한국어 `//` 주석 금지는 여기도 같다**(`LIVE_JS` 머리 주석의 이유 그대로).
# 화면에 나갈 한국어는 맨 위 `T` 표에 모아 둔다 — 조건식·선택자 자리에 한국어가
# 서면 `tests/test_css_hygiene.py` 가 그 줄을 죽은 셀렉터로 잡는다.
STREAM_JS = """
(function(){
  if(!window.fetch)return;
  var T={uf:'단위: 파일',uh:'단위: 변경',fon:'따라가는 중',foff:'따라가기 멈춤',
    nb1:'새 변경 ',nb2:'건 ↑',just:'방금',jp:'방금 ',many:'개 파일',
    uft:'파일 ',uht:'변경 ',op:'펼친 ',sep:' / ',foc:'집중 — 이 파일 전문',
    bad:'못 폈다: '};
  var S={follow:true,seen:'',pend:0,unit:'file',mi:0,marks:[],focus:'',prev:null,
    wt:0,ct:0};
  function box(){return document.querySelector('#livebody[data-lvstream]');}
  function id(n){return document.getElementById(n);}
  function all(sel){
    var b=box();
    return b?[].slice.call(b.querySelectorAll(sel)):[];
  }
  function live(){
    return all('.lvsec').filter(function(e){return !e.hidden;});
  }
  function pos(txt){var e=id('lvpos');if(e)e.textContent=txt;}
  function sigmap(){
    var m={};
    all('.lvsec').forEach(function(e){m[e.dataset.lvpath]=e.dataset.lvsig||'';});
    return m;
  }
  function opened(){
    return all('.lvsec').filter(function(e){return !e.dataset.lvlazy;})
      .map(function(e){return e.dataset.lvpath;});
  }
  function stamp(n){
    if(n&&n.setAttribute)n.setAttribute('data-lvopen','1');
    return n;
  }
  function mine(){
    return all('.lvsec[data-lvopen]').map(function(e){return e.dataset.lvpath;});
  }
  function count(){
    var n=all('.lvsec').length,o=opened().length;
    pos(T.op+o+T.sep+n);
  }
  function setFollow(on){
    S.follow=!!on;
    var e=id('lvfoll');
    if(e){e.className='lvfollow'+(on?' on':'');e.textContent=on?T.fon:T.foff;}
    if(on)badge(0);
  }
  function badge(n){
    S.pend=n;
    var b=id('lvbadge');
    if(!b)return;
    b.hidden=!n;
    b.textContent=T.nb1+n+T.nb2;
  }
  function fetchSec(sec,u){
    return fetch(u,{cache:'no-store'})
      .then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.text();})
      .then(function(h){
        var t=document.createElement('template');t.innerHTML=h;
        var n=t.content.firstElementChild;
        if(!n)throw new Error('empty');
        ['lvflash','lventer','lvcur','lvfocus'].forEach(function(c){
          if(sec.classList.contains(c))n.classList.add(c);});
        sec.replaceWith(n);
        return n;
      })
      .catch(function(e){
        var b=sec.querySelector('.lvbody');
        if(!b){b=document.createElement('div');b.className='lvbody';sec.appendChild(b);}
        b.textContent=T.bad+(e&&e.message||e);
        return sec;
      });
  }
  function expand(sec){
    if(!sec||!sec.dataset.lvlazy||sec.dataset.lvbusy)return Promise.resolve(sec);
    sec.dataset.lvbusy='1';
    return fetchSec(sec,sec.dataset.lvsec).then(function(n){
      if(n===sec)n.removeAttribute('data-lvbusy');
      stamp(n);marks();count();return n;});
  }
  function marks(){
    S.marks=S.unit==='file'?live()
      :live().reduce(function(a,s){
        return a.concat([].slice.call(s.querySelectorAll('.diff .l.h')));},[]);
    if(S.mi>=S.marks.length)S.mi=Math.max(0,S.marks.length-1);
  }
  function land(el){
    if(!el)return;
    el.scrollIntoView({block:'start',behavior:'smooth'});
    all('.lvsec').forEach(function(s){s.classList.remove('lvcur');});
    var sec=el.classList&&el.classList.contains('lvsec')?el:el.closest('.lvsec');
    if(sec)sec.classList.add('lvcur');
    pos((S.unit==='file'?T.uft:T.uht)+(S.mi+1)+T.sep+S.marks.length);
  }
  function jump(d){
    marks();
    if(!S.marks.length)return;
    S.mi=Math.min(S.marks.length-1,Math.max(0,S.mi+d));
    setFollow(false);
    var el=S.marks[S.mi];
    var sec=el.classList&&el.classList.contains('lvsec')?el:el.closest('.lvsec');
    if(sec&&sec.dataset.lvlazy){
      expand(sec).then(function(n){
        marks();
        var i=S.marks.indexOf(n);
        if(i<0){
          var hs=n.querySelectorAll('.diff .l.h');
          if(hs.length)i=S.marks.indexOf(hs[0]);
        }
        if(i>=0)S.mi=i;
        land(S.marks[S.mi]||n);
      });
      return;
    }
    land(el);
  }
  function setUnit(u){
    S.unit=u;S.mi=0;
    var e=id('lvunit');
    if(e)e.textContent=u==='file'?T.uf:T.uh;
    marks();
  }
  function unfocus(){
    S.focus='';
    all('.lvsec').forEach(function(s){s.hidden=false;s.classList.remove('lvfocus');});
    var u=id('lvunfocus');if(u)u.hidden=true;
    if(scrollY<40)setFollow(true);
    marks();count();
  }
  function focus(sec){
    S.focus=sec.dataset.lvpath;
    setFollow(false);
    all('.lvsec').forEach(function(s){
      s.hidden=s!==sec;s.classList.toggle('lvfocus',s===sec);});
    var u=id('lvunfocus');if(u)u.hidden=false;
    pos(T.foc);
    fetchSec(sec,sec.dataset.lvfull).then(function(n){
      n.hidden=false;n.classList.add('lvfocus');
      all('.lvsec').forEach(function(s){if(s!==n)s.hidden=true;});
      marks();window.scrollTo(0,0);
    });
  }
  function tagJust(sec){
    var h=sec.querySelector('.row-name');
    if(!h||h.querySelector('.lvjust'))return;
    var s=document.createElement('span');
    s.className='lvjust';s.textContent=T.just;
    h.appendChild(s);
  }
  function mark(was){
    if(!was)return;
    var hit=[];
    all('.lvsec').forEach(function(s){
      var p=s.dataset.lvpath,old=was[p];
      if(old===undefined){s.classList.add('lventer');tagJust(s);hit.push(p);}
      else if(old!==(s.dataset.lvsig||'')){s.classList.add('lvflash');tagJust(s);hit.push(p);}
    });
    if(!hit.length)return;
    var w=id('lvnew');
    if(w){
      w.textContent=T.jp+(hit.length===1?hit[0].split('/').pop():hit.length+T.many);
      clearTimeout(S.wt);
      S.wt=setTimeout(function(){var x=id('lvnew');if(x)x.textContent='';},4500);
    }
    clearTimeout(S.ct);
    S.ct=setTimeout(function(){
      all('.lvsec').forEach(function(s){s.classList.remove('lvflash','lventer');});
      all('.lvjust').forEach(function(s){s.remove();});},2600);
  }
  window.LVSTREAM={
    want:function(fp){
      if(!box())return true;
      if(S.follow&&!S.focus)return true;
      if(fp!==S.seen){S.seen=fp;badge(S.pend+1);}
      return false;
    },
    pre:function(){if(!box())return;S.prev={sig:sigmap(),open:mine()};},
    post:function(){
      if(!box())return;
      var st=S.prev||{sig:null,open:[]};
      S.prev=null;S.seen='';
      setFollow(true);badge(0);
      mark(st.sig);
      var want={};
      st.open.forEach(function(p){want[p]=1;});
      all('.lvsec').forEach(function(s){
        if(!want[s.dataset.lvpath])return;
        if(s.dataset.lvlazy)expand(s);else stamp(s);});
      setUnit(S.unit);count();
      window.scrollTo(0,0);
    }};
  addEventListener('scroll',function(){
    if(!box()||S.focus)return;
    if(S.follow!==(scrollY<40))setFollow(scrollY<40);
  },{passive:true});
  document.addEventListener('click',function(e){
    var t=e.target;
    if(!t||!t.closest||!box())return;
    if(t.closest('#lvbadge')){
      e.preventDefault();unfocus();setFollow(true);S.seen='';
      window.scrollTo(0,0);
      if(window.LVPOLL)window.LVPOLL.soon();
      return;
    }
    if(t.closest('#lvunfocus')){e.preventDefault();unfocus();return;}
    if(t.closest('#lvunit')){
      e.preventDefault();setUnit(S.unit==='file'?'hunk':'file');return;}
    if(t.closest('#lvnext')){e.preventDefault();jump(1);return;}
    if(t.closest('#lvprev')){e.preventDefault();jump(-1);return;}
    var mo=t.closest('.lvmore');
    if(mo){
      e.preventDefault();
      var sec=mo.closest('.lvsec');
      if(sec)fetchSec(sec,sec.dataset.lvfull).then(function(n){stamp(n);marks();});
      return;
    }
    var h=t.closest('.lvhead');
    if(!h)return;
    if(t.closest('a'))return;
    e.preventDefault();
    var s2=h.closest('.lvsec');
    if(!s2)return;
    if(s2.dataset.lvlazy){expand(s2);return;}
    if(S.focus)unfocus();else focus(s2);
  });
  document.addEventListener('keydown',function(e){
    if(e.defaultPrevented||e.repeat||e.isComposing)return;
    if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;
    if(document.body.classList.contains('hk-g'))return;
    var el=e.target;
    if(el&&el.closest&&el.closest('input,textarea,select,[contenteditable]'))return;
    if(!box())return;
    var k=e.key;
    if(k==='j'||k==='k'){e.preventDefault();setUnit('file');jump(k==='j'?1:-1);return;}
    if(k==='n'||k==='p'){e.preventDefault();setUnit('hunk');jump(k==='n'?1:-1);}
  });
  setUnit('file');count();
})();
"""

# 화면 전용 CSS — `ui.CSS` 에 넣지 않는다(205개 화면이 함께 무는 값이다).
# 바둑판 배경은 투명 PNG 를 흰 배경과 구분하려고 둔다(관전 대상이 캡처라 잦다).
CSS = """
<style>
.lvpair{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px}
.lvpane{min-width:0}
.lvpane h4{margin:0 0 6px;font-size:12px;color:var(--muted);font-weight:600}
.lvshot{background:#fff;background-image:linear-gradient(45deg,#e6e6e6 25%,transparent 25%),
  linear-gradient(-45deg,#e6e6e6 25%,transparent 25%),linear-gradient(45deg,transparent 75%,#e6e6e6 75%),
  linear-gradient(-45deg,transparent 75%,#e6e6e6 75%);
  background-size:16px 16px;background-position:0 0,0 8px,8px -8px,-8px 0;
  border:1px solid var(--border);border-radius:6px;padding:4px;overflow:auto}
.lvshot img{display:block;max-width:100%;height:auto;margin:0 auto}
.lvnum{font:12px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:nowrap}
.lvnum .a{color:#137333}
.lvnum .d{color:#c5221f}
@media (prefers-color-scheme:dark){.lvnum .a{color:#7ee787}.lvnum .d{color:#ff7b72}}
.lvkind{color:var(--muted)}
/* 스트림(2차 판) — 한 절이 파일 하나다. 머리는 눌러서 펴고/집중하는 표적이라
   `.row` 를 다시 쓰되(같은 손가락 표적·같은 밀도) 절 안이라 윗선만 지운다. */
.lvbar{position:sticky;top:0;z-index:6;display:flex;gap:6px;align-items:center;
  flex-wrap:wrap;padding:6px 0;background:var(--bg)}
/* 글자는 낱개 속성으로 — shorthand `font:` 에 inherit 를 섞으면 선언이 통째로 무효라
   전역 button 16px 가 먹는다(#760 G5-9, 1회차 E3-10 과 같은 함정). */
.lvchip{font-size:12px;font-family:inherit;border:1px solid var(--border);background:var(--surface-2);
  color:var(--text);border-radius:999px;padding:4px 11px;cursor:pointer}
.lvchip.on{background:var(--accent);color:var(--accent-ink);border-color:var(--accent)}
.lvbadge{border:0;border-radius:999px;padding:4px 11px;font-size:12px;font-family:inherit;cursor:pointer;
  background:var(--accent);color:var(--accent-ink);animation:lvpop .25s}
/* 터치 표적(#760 G5-4·G5-10) — 붙박이 띠의 ◀ ▶ 단위 칩이 스트림을 오가는 유일한 손잡이인데
   34px 였고, 목록의 세션 배지 링크는 15px 높이로 5px 틈을 두고 쌓였다. 버튼이라 min-height 만
   주면 글자는 가운데 선다 — **display 를 주지 마라**: `hidden` 으로 숨긴 「집중 나가기」·새 변경
   배지가 되살아난다(`.lvsec[hidden]` 과 같은 함정). 배지는 inline-block 으로 세워 위아래 틈을
   벌리고, max-width 로 알약 폭 상한(ui.CSS 의 `.sessb>.pill`, 이슈 #395)을 그대로 잇는다. */
@media (pointer:coarse){
  .lvchip,.lvbadge{min-height:44px;min-width:44px}
  .sessb{display:inline-block;max-width:100%;margin:4px 0;vertical-align:middle}
  .sessb>.pill{padding:6px 10px}
}
@keyframes lvpop{from{transform:scale(.85);opacity:.4}}
.lvfollow{font-size:11.5px;color:var(--muted);white-space:nowrap}
.lvfollow.on{color:var(--ok)}
.lvpos{font-size:11.5px;color:var(--muted);white-space:nowrap}
.lvnew{font-size:11.5px;color:var(--accent);white-space:nowrap;
  max-width:46vw;overflow:hidden;text-overflow:ellipsis}
.lvhint{font-size:11px;color:var(--muted);margin:0 0 8px}
.lvhint kbd{font:11px ui-monospace,SFMono-Regular,Menlo,monospace;
  border:1px solid var(--border);border-bottom-width:2px;border-radius:4px;
  padding:1px 5px;background:var(--surface-2)}
.lvstream{margin:0}
.lvsec{border:1px solid var(--border);border-radius:8px;margin:0 0 10px;
  background:var(--surface);overflow:hidden}
.lvsec[hidden]{display:none}
.lvsec>.lvhead{border-top:0;cursor:pointer;background:var(--surface-2)}
.lvsec.lvcur{border-color:var(--accent)}
.lvsec.lvfocus{border-color:var(--accent)}
.lvbody{padding:0}
.lvbody .diff{padding:2px 0}
.lvbody .lvpair{padding:8px}
.lvmore{padding:7px 12px;font-size:12px;color:var(--accent);cursor:pointer;
  border-top:1px dashed var(--border);background:var(--surface)}
.lvcut{margin:14px 0 8px;font-size:12px;color:var(--muted);text-align:center;
  border-top:1px dashed var(--border);padding-top:8px}
.lvjust{display:inline-block;font-size:10.5px;padding:1px 6px;border-radius:999px;
  background:var(--accent);color:var(--accent-ink);margin-left:6px}
/* 변경 강조 — 툭 갈리면 눈이 못 따라간다. 무엇이 바뀌었는지 자리로 말한다. */
@keyframes lvflash{
  0%{background:color-mix(in srgb,var(--accent) 22%,transparent);
     box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 30%,transparent)}
  70%{background:color-mix(in srgb,var(--accent) 9%,transparent);box-shadow:none}
  100%{background:transparent;box-shadow:none}}
@keyframes lventer{
  from{opacity:0;transform:translateY(-14px)}
  to{opacity:1;transform:none}}
.lvsec.lvflash{animation:lvflash 2.2s ease-out}
.lvsec.lventer{animation:lventer .38s cubic-bezier(.2,.8,.3,1),lvflash 2.2s ease-out}
/* 움직임을 줄여 달라고 한 사람에겐 애니메이션 대신 테두리로 말한다 —
   "무엇이 바뀌었나"를 못 보는 것이 아니라 다른 방법으로 보는 것이다. */
@media (prefers-reduced-motion:reduce){
  .lvsec.lvflash,.lvsec.lventer,.lvbadge{animation:none}
  .lvsec.lvflash,.lvsec.lventer{outline:2px solid var(--accent);outline-offset:-2px}}
</style>
"""


# ── 껍데기 ────────────────────────────────────────────────────────────────

def _wrap(inner, *, fp, v_url, frag_url, poll, stream=False):
    """폴링 앵커. **조각 응답은 이 요소 하나가 뿌리여야 한다** — `template.
    innerHTML` 이 전체 문서를 삼키면 `firstElementChild` 가 `<meta>` 를 집어
    조용히 빈 스왑이 된다(`codeview.handle` 의 AJAX 계약 주석과 같은 함정).

    **속성 이름에 `lv` 접두를 붙이는 이유**(라이브에서 잡힌 결함): 처음엔
    `data-frag` 이라고 지었는데 그 이름은 이미 **`ui.FRAG_JS` 의 것**이다 —
    모든 화면에 실리는 그 스크립트가 `[data-frag]` 를 전수로 훑어 자기 방식대로
    `replaceWith` 해 버렸고, 우리 스크립트가 붙잡고 있던 `box` 는 문서에서 떨어진
    노드(`isConnected=false`)가 됐다. 그 뒤 스왑은 **아무 데도 안 그려진다** —
    fetch 도 200 이고 예외도 없어서 조용히 안 바뀐다. 전역 스크립트가 도는
    저장소에서 `data-*` 이름은 전역 이름공간이다(`tests/test_keys.py` 의 키 배지
    속성 유일성 검사와 같은 계열 — 그 검사는 소스 전문을 정규식으로 훑으므로
    **주석에 그 이름을 적기만 해도 빨개진다**. 여기 이름을 안 적은 이유다).

    `stream` 은 **스트림 화면에만** 서는 표식이다 — `STREAM_JS` 가 이 표식을 보고
    자기를 켠다. 목록·파일 화면은 표식이 없어 1차에서 검증된 동작 그대로다."""
    mark = ' data-lvstream="1"' if stream else ""
    return (f'<div id="livebody" data-lvfp="{ui.esc(fp)}" data-lvv="{ui.addr(ui.esc(v_url))}" '
            f'data-lvfrag="{ui.addr(ui.esc(frag_url))}" data-lvpoll="{int(poll)}"{mark}>'
            f'{inner}</div>')


def _shell(title, inner, *, subtitle=""):
    # `STREAM_JS` 는 `ui.KEYS_JS` 보다 **먼저** 실려야 한다 — `page()` 가 키 층을
    # 문서 맨 끝에 싣고, 먼저 등록된 listener 가 먼저 듣는다(그쪽은 첫 줄에서
    # `defaultPrevented` 를 보고 물러난다). 여기 순서가 곧 `j`·`k`·`n` 의 임자다.
    return ui.page(title, CSS + inner + f"<script>{LIVE_JS}</script>"
                   f"<script>{STREAM_JS}</script>",
                   active=NAV_HOME, subtitle=subtitle)


def _live_pill():
    """폴링 상태 알약 — JS 가 글자를 갈아 낀다(id 로 찾는다)."""
    return ('<span id="livepill" class="pill idle">'
            f'{ui.icon("refresh")} 자동 갱신 준비</span>')


def _view_chips(slug, view, path="", alt_ok=True):
    """갈래 알약. 파일 화면에서 **저쪽 갈래에 이 파일이 없으면 파일이 아니라
    목록을 가리킨다**(리뷰 Important 2) — 방금 커밋한 워크트리는 `git status` 가
    0건이라 그 링크가 404 였고, 그 404 화면엔 폴링 앵커가 없어 관전이 그 자리에서
    멈췄다. 자리를 비운 사람 눈엔 죽은 화면과 구분되지 않는다."""
    out = []
    for key, label in VIEWS:
        cls = "chip on" if key == view else "chip"
        v = None if key == VIEW_ALL else key
        to_file = bool(path) and (key == view or alt_ok)
        href = url(slug, "f", path, view=v) if to_file else url(slug, view=v)
        # 목록으로 떨어지는 칩은 **글자로** 말한다(#760 G5-12) — 종전 「↗」+hover 툴팁은
        # 터치에서 외부 링크로 읽혔다. 화면 글의 「갈래」는 브랜치로 읽혀 「보기」로 쓴다.
        hint = "" if to_file or not path else ui.tip("이 보기엔 이 파일이 없다 — 목록으로")
        out.append(f'<a class="{cls}" href="{ui.addr(ui.esc(href))}"{hint}>{ui.esc(label)}'
                   f'{"" if to_file or not path else " (목록)"}</a>')
    return f'<div class="chips" data-tabs>{"".join(out)}</div>'   # 본문 ← → 로 보기 전환(#1179)


# ── 목록 화면 `/live` ─────────────────────────────────────────────────────

@dataclasses.dataclass
class Probe:
    wt: WT
    head: str = ""
    branch: str = ""
    base: str = ""
    n_all: int = 0
    n_wt: int = 0
    err: str = ""


def probe(wt):
    p = Probe(wt=wt)
    try:
        p.head, p.branch = head_info(wt.path)
        st = parse_status_z(_git(wt.path, "status", "--porcelain", "-z", "-uall"))
        p.n_wt = len(st)
        base, _label, err = baseline(wt, VIEW_ALL)
        if err:
            p.base, p.n_all = "", p.n_wt
            p.err = err
            return p
        p.base = base
        names = [x for x in _git(wt.path, "diff", "--name-only", "-z", base).split("\0") if x]
        untracked = {c.path for c in st if c.code == "?"}
        p.n_all = len(set(names) | untracked)
    except Exception as e:  # noqa: BLE001 — 워크트리 하나의 실패가 목록을 막지 않는다
        p.err = str(e) or e.__class__.__name__
    return p


def probe_all(wts):
    """워크트리별 조회를 병렬로 — 19개 순차 1,069ms · 8워커 314ms(2026-09-07 실측).
    subprocess 대기라 스레드로 겹친다(GIL 밖)."""
    rows = list(wts)
    if not rows:
        return []
    with ThreadPoolExecutor(max_workers=min(PROBE_WORKERS, len(rows))) as ex:
        return list(ex.map(probe, rows))


_probe_cache = {"at": 0.0, "key": None, "rows": None}
_probe_lock = threading.Lock()


def probe_all_cached(wts):
    """`probe_all` 의 짧은 TTL 메모(리뷰 Important 6). 지문 폴링과 그 뒤에 오는
    조각 요청이 **같은 조회를 두 번** 돌던 것을 한 번으로 접는다.

    캐시 키는 (슬러그, **절대경로**) 쌍의 목록이다 — 워크트리가 생기거나 사라지면
    바로 다시 돈다. **경로를 키에 넣는 것이 핵심이다**: 슬러그만 쓰면 이름이 같고
    실체가 다른 워크트리 묶음이 남의 조회 결과를 물려받는다(그물이 잡았다 — 임시
    저장소 두 벌이 같은 이름을 쓰자 세션 배지가 통째로 사라졌다).
    `codeview._branch_map` 의 30초 캐시와 같은 판단이되 수명이 훨씬 짧다: 여기
    값은 화면 본문 그 자체라 낡으면 곧 거짓말이 된다(2초는 폴링 10초의 1/5).

    **언제나 사본을 준다.** 캐시의 목록을 그대로 넘기면 소비자가 그것을 제자리 정렬해
    (`render_index.probes.sort`) 캐시 안 순서를 바꿔 놓는다 — 그게 목록 지문 어긋남을
    "가끔 그러다 저절로 낫는" 것처럼 보이게 만든 장본인이다(한 번 정렬되고 나면 그 뒤
    호출은 값이 맞는다). 지문을 순서 무관으로 만든 것과 **둘 다** 해야 이 계열이 닫힌다:
    하나만 하면 증상만 가려진다. 얕은 사본이면 충분하다 — 흔들리는 건 목록의 순서지
    `Probe` 자신이 아니다(아무도 안 고친다)."""
    rows = list(wts)
    key = tuple(sorted((w.slug, w.path) for w in rows))
    now = time.monotonic()
    with _probe_lock:
        if (_probe_cache["rows"] is not None and _probe_cache["key"] == key
                and now - _probe_cache["at"] < PROBE_TTL_SEC):
            return list(_probe_cache["rows"])
    got = probe_all(rows)
    with _probe_lock:
        _probe_cache.update(at=time.monotonic(), key=key, rows=got)
    return list(got)


def _wt_row(p, sess_rows):
    wt = p.wt
    where = os.path.basename(wt.repo.rstrip("/")) or wt.repo
    badges = session_badges(sess_rows)
    bits = []
    if p.branch:
        bits.append(f'{ui.icon("call_split")} <code>{ui.esc(p.branch)}</code>')
    else:
        bits.append(f'<code>detached {ui.esc(p.head[:10])}</code>')
    if p.err:
        bits.append(f'<b>조회 실패: {ui.esc(p.err)}</b>')
    else:
        bits.append(f'이 판 <b>{p.n_all:,}</b>개')
        bits.append(f'미커밋 {p.n_wt:,}개')
    bits.append(ui.esc(where))
    return (f'<div class="row"><div class="row-main"><div class="row-name">'
            f'<a href="{ui.addr(ui.esc(url(wt.slug)))}">{ui.esc(wt.slug)}</a> {badges}</div>'
            f'<div class="row-detail">{" · ".join(bits)}</div></div></div>')


def render_index(q, agents, agents_error):
    wts = worktrees()
    probes = probe_all_cached(wts.values())
    sess = sessions_by_worktree(agents, wts) if agents is not None else {}
    sess_known = agents is not None
    probes.sort(key=lambda p: (0 if sess.get(p.wt.path) else 1,
                               0 if (p.err or p.n_all) else 1,
                               -p.n_all, p.wt.slug.lower()))
    note = ""
    if not sess_known:
        note = ui.alert(
            "라이브 세션을 못 물어봤다",
            agents_error or "claude agents 조회 실패",
            "아래 목록에 세션 배지가 빠져 있다 — '세션 없음'이 아니라 '모른다'다.")
    rows = "".join(_wt_row(p, sess.get(p.wt.path)) for p in probes)
    body = (f'<div class="card"><p class="meta">{_live_pill()} · '
            f'워크트리 {len(probes):,}개 · 세션이 도는 곳이 위</p></div>'
            + note
            # `.rows` 는 **카드 안**에 사는 관용구다 — 음수 가로여백(-12px)이
            # 카드 안쪽여백 12px 을 되받아 행을 카드 끝까지 펴는 값이라,
            # 카드 없이 두면 본문(body padding 10px) 바깥으로 2px 씩 삐져나가
            # 폰 390 에서 문서 폭이 392 가 된다(이슈 #395 · main 선병합 실측).
            # 저장소의 다른 `.rows` 열아홉 곳은 전부 카드 안이다.
            + (f'<div class="card"><div class="rows">{rows}</div></div>' if rows
               else ui.empty("워크트리가 없다")))
    return _wrap(body, fp=index_fingerprint(probes, sess if sess_known else None)["fp"],
                 v_url=url(fp="1"), frag_url=url(frag="1"), poll=POLL_MS_INDEX)


# ── 워크트리 화면 `/live/<슬러그>` — 최근순 스트림 ────────────────────────
#
# 1차는 **목록**이었다: 파일 이름을 주고 눌러야 내용이 열렸다. 사람이 원한 건
# 그게 아니라 "대화창처럼 지금 뭘 하고 있는지가 바로 보이는" 화면이라, 2차에서
# 몸통을 **내용이 펴져 있는 스트림**으로 바꿨다. 목록의 성질은 다 살아 있다 —
# 절 머리가 옛 행이고(같은 `.row`·`.row-name` 링크), 예산 밖은 접힌 행이다.

def _row_kind(wt, c):
    """뷰어 유형 — 확장자로 먼저 갈고, 못 가르면 작업 파일 머리 바이트로 판정.
    git 을 안 부른다(접힌 절도 이 값이 필요하다). **심링크는 안 따라간다**(P25,
    이슈 #746 I1 재리뷰) — 대상 내용을 sniff 하면 판정에 그 바이트가 새 나간다."""
    ext = c.path.rsplit("/", 1)[-1]
    ext = ext.rsplit(".", 1)[-1].lower() if "." in ext else ""
    if ext in codeview.IMAGE_TYPES:
        return "image"
    if ext in codeview.BINARY_EXT:
        return "binary"
    full = work_file(wt, c.path)
    head = b""
    if full:
        try:
            if os.path.islink(full):
                head = os.readlink(os.fsencode(full))  # P25 — 따라가지 않는다,
                # bytes 로 받는다(재리뷰 회귀) — os.readlink(str) 는 대상 글자를
                # UTF-8 로 디코드하다 실패하면 surrogateescape 로 얼버무린 str 을
                # 내는데, 뒤이은 .encode() 가 그 얼버무린 자리에서 다시 터진다
                # (UnicodeEncodeError, OSError 가 아니라 그물을 피해 간다).
            else:
                with open(full, "rb") as f:
                    head = f.read(SNIFF)
        except OSError:
            head = b""
    return codeview.viewer_kind(c.path, head)


def _sec_head(wt, ch, c, kind):
    """절 머리 = 1차의 변경 행 그대로다. **`.row` · `.row-name` 안 링크를 지킨다** —
    JS 가 꺼져 있어도 파일 화면으로 가는 길이 남고, 목록을 재는 그물(pytest 의
    `_paths`·라이브 게이트의 `.rows .row`)이 같은 자리를 계속 잰다."""
    tone, label = CODE_LABEL.get(c.code, ("idle", c.code or "?"))
    nums = ""
    if c.add and c.add != "-":
        nums = (f'<span class="lvnum"><span class="a">+{ui.esc(c.add)}</span> '
                f'<span class="d">-{ui.esc(c.dele)}</span></span> · ')
    elif c.add == "-" and kind != "image":
        # numstat 의 `-\t-` 는 "줄로 못 센다" 는 뜻이다. 이미지 행에선 안 낸다 —
        # 바로 뒤 유형 칸이 이미 "이미지" 라 「이진 · 이미지」로 겹쳐 읽힌다(눈 확인).
        nums = '<span class="lvnum">줄 셈 없음</span> · '
    orig = f' · <span class="lvkind">← {ui.esc(c.orig)}</span>' if c.orig else ""
    href = url(wt.slug, "f", c.path, view=(None if ch.view == VIEW_ALL else ch.view))
    return (f'<div class="row lvhead"><div class="row-main"><div class="row-name">'
            f'<a href="{ui.addr(ui.esc(href))}">{ui.esc(c.path)}</a></div>'
            f'<div class="row-detail">'
            f'<span title="{ui.esc(c.raw)}">{ui.pill(tone, label)}</span> · {nums}'
            f'<span class="lvkind">{ui.esc(KIND_LABEL.get(kind, kind))}</span>{orig}'
            f'</div></div></div>')


def _diff_lines(text):
    """`diff_report.render_diff` 가 실제로 그릴 줄 수. 「N줄 더」의 셈이다 —
    `DIFF_SKIP_PREFIXES` 머리 주석이 왜 다시 렌더하지 않는지의 SOT."""
    return sum(1 for ln in (text or "").splitlines()
               if not ln.startswith(DIFF_SKIP_PREFIXES))


def _diff_body(wt, ch, c, *, full=False):
    """(HTML, 그린 줄, **눌러서 더 볼 수 있는 줄**, 그마저 넘는 줄). 상한은 부를
    때마다 모듈 속성으로 읽는다.

    `full` 은 **스트림의 파일당 상한만** 걷는다 — 모듈의 하드 상한
    (`DIFF_MAX_LINES`)은 그대로 선다. 이 머신엔 OOM 이력이 있어서(`codeview.py`
    PREVIEW_MAX_BYTES 주석), '전문'이 무한을 뜻하게 두지 않는다. 하드 상한에
    걸리면 「전문」 손잡이 대신 raw 로 안내한다 — 눌러도 더 안 나오는 손잡이는
    거짓말이다.

    **그래서 남은 줄도 하드 상한에 걸러 센다**(재리뷰 Important 4). 셋째 값은
    `_diff_lines` 가 센 진짜 나머지가 아니라 **`full=1` 이 실제로 더 내줄 수 있는
    양**(`DIFF_MAX_LINES - 그린 줄`)이다. 안 그러면 기본값(300/600)에서 2,000줄짜리
    파일이 「3,701줄 더」라 적고 눌러 봐야 300줄만 나온다 — 같은 거짓말의 다른 얼굴이다
    (이 저장소에서 600줄 넘는 diff 는 흔하다: 이 파일이 그렇다). 넷째 값이 0 이 아니면
    그 뒤는 raw 로만 볼 수 있고, 절이 그 사실을 라벨에 적는다."""
    if gitlog.dr is None:
        return (ui.alert("diff 를 못 그린다", "diff-report 모듈을 못 찾았다",
                         "raw 로는 볼 수 있다."), 0, 0, 0)
    try:
        text = _diff_text(wt, ch, c)
    except (gitlog.GitError, NotFound) as e:
        return (ui.alert("diff 조회 실패", str(e) or e.__class__.__name__, ""), 0, 0, 0)
    cap = DIFF_MAX_LINES if full else min(STREAM_PER_FILE, DIFF_MAX_LINES)
    body, trunc, shown = gitlog.dr.render_diff(text, cap)
    html = f'<div class="diff">{body or ui.empty("차이 없음")}</div>'
    if not trunc:
        return html, shown, 0, 0
    rest = max(0, _diff_lines(text) - shown)
    if full:
        v = None if ch.view == VIEW_ALL else ch.view
        fp = file_fp(wt, ch, c.path)
        html += (f'<p class="meta">{DIFF_MAX_LINES:,}줄에서 잘랐다 · '
                 f'<a href="{ui.addr(ui.esc(url(wt.slug, "raw", c.path, view=v, fp=fp)))}">'
                 f'raw 로 전체</a></p>')
        return html, shown, 0, rest
    gain = max(0, DIFF_MAX_LINES - shown)
    return html, shown, min(rest, gain), max(0, rest - gain)


def _sec_urls(wt, ch, c):
    """(절 조각 URL, 전문 절 조각 URL). **URL 은 서버가 만들어 절에 실어 준다** —
    JS 가 슬러그·경로·갈래를 다시 조립하면 이스케이프 규칙이 두 벌이 된다."""
    v = None if ch.view == VIEW_ALL else ch.view
    return (url(wt.slug, "f", c.path, view=v, sec="1"),
            url(wt.slug, "f", c.path, view=v, sec="1", full="1"))


def section(wt, ch, c, *, kind=None, full=False, collapsed=False):
    """스트림 한 절 — (HTML, 그린 diff 줄 수).

    **첫 렌더와 `?sec=1` 조각이 이 함수 하나를 쓴다.** 갈라 두면 눌러서 편 절만
    모양이 달라지는데, 그 다름은 브라우저에서만 보인다(pytest 가 못 보는 자리다).

    `collapsed` 면 머리만 낸다 — **git 을 아예 안 부른다**. 예산 밖 파일까지
    diff 를 뜨면 화면 한 장에 워크트리 전체를 그리는 셈이 된다."""
    kind = _row_kind(wt, c) if kind is None else kind
    sec_url, full_url = _sec_urls(wt, ch, c)
    attrs = (f' data-lvpath="{ui.esc(c.path)}"'
             f' data-lvsig="{ui.esc(_sec_sig(wt, c))}"'
             f' data-lvsec="{ui.addr(ui.esc(sec_url))}" data-lvfull="{ui.addr(ui.esc(full_url))}"')
    head = _sec_head(wt, ch, c, kind)
    if collapsed:
        return f'<div class="lvsec" data-lvlazy="1"{attrs}>{head}</div>', 0
    if kind == "image":
        inner = _img_body(wt, ch, c, file_fp(wt, ch, c.path))
        return f'<div class="lvsec"{attrs}>{head}<div class="lvbody">{inner}</div></div>', 0
    body, shown, rest, beyond = _diff_body(wt, ch, c, full=full)
    more = ""
    if rest > 0:
        # 「N줄 더」는 **눌러서 실제로 나오는 양**이다. 그 뒤가 더 있으면 여기서
        # 말한다 — 어디까지 볼 수 있는지를 누르기 전에 알아야 한다.
        tail = f' · 그 뒤 {beyond:,}줄은 raw 로만' if beyond > 0 else ""
        more = f'<div class="lvmore">전문 보기 — {rest:,}줄 더{tail}</div>'
    return (f'<div class="lvsec"{attrs}>{head}'
            f'<div class="lvbody">{body}</div>{more}</div>', shown)


def render_stream(wt, ch):
    """(HTML, 펼친 절 수, 쓴 줄 수, 편 그림 수).

    두 패스다. ① **그림 패스** — 최근순으로 앞선 `STREAM_IMAGES` 장을 고른다.
    ② **예산 패스** — 나머지를 위에서부터 펴다가 `STREAM_BUDGET` 을 넘기면 거기서
    끊고 아래는 전부 접힌 절이다.

    **그림을 예산 루프 안의 특례로 넣지 마라.** 넣으면 위쪽 큰 텍스트 파일이
    예산을 다 먹은 뒤에 그림 차례가 와서 **한 장도 안 보인다**(시안 실측: 그림 5장이
    26~30번째라 전멸했다). 그림은 줄 비용이 0 이고 정보 밀도는 가장 높다 — 예산
    바깥이 제자리다."""
    rows = stream_order(wt, ch)[:LIST_MAX]
    kinds = {c.path: _row_kind(wt, c) for c in rows}
    imgs = []
    for c in rows:
        if kinds[c.path] == "image" and len(imgs) < STREAM_IMAGES:
            imgs.append(c.path)
    open_imgs = set(imgs)
    out, used, opened, cut = [], 0, 0, False
    for c in rows:
        kind = kinds[c.path]
        if kind == "image":
            shut = c.path not in open_imgs
            out.append(section(wt, ch, c, kind=kind, collapsed=shut)[0])
            opened += 0 if shut else 1
            continue
        if cut:
            out.append(section(wt, ch, c, kind=kind, collapsed=True)[0])
            continue
        html, n = section(wt, ch, c, kind=kind)
        if used + n > STREAM_BUDGET:
            cut = True
            out.append(f'<div class="lvcut">예산 {STREAM_BUDGET:,}줄을 다 썼다 · '
                       f'아래는 눌러서 편다</div>')
            out.append(section(wt, ch, c, kind=kind, collapsed=True)[0])
            continue
        used += n
        opened += 1
        out.append(html)
    return "".join(out), opened, used, len(open_imgs)


def _stream_bar():
    """이동·집중·따라가기 줄. **`#livebody` 안**이라 폴링 스왑 때 통째로 새로
    그려진다 — 그래서 `STREAM_JS` 는 요소를 붙들지 않고 매번 id 로 찾고, 클릭은
    document 위임이다. 「새 변경 N건」 배지는 여기 서 있다가 JS 가 켠다(서버가
    미리 그려 두면 스왑 뒤에 저절로 꺼진다 — 스왑은 곧 따라잡았다는 뜻이다)."""
    return ('<div class="lvbar">'
            '<button type="button" class="lvchip" id="lvprev">◀</button>'
            '<button type="button" class="lvchip" id="lvnext">▶</button>'
            '<button type="button" class="lvchip on" id="lvunit">단위: 파일</button>'
            '<span class="lvpos" id="lvpos"></span>'
            '<button type="button" class="lvchip" id="lvunfocus" hidden>'
            '집중 나가기 ×</button>'
            '<span class="lvfollow on" id="lvfoll">따라가는 중</span>'
            '<button type="button" class="lvbadge" id="lvbadge" hidden></button>'
            '<span class="lvnew" id="lvnew"></span>'
            '</div>')


def _stream_hint():
    # 키보드 마디는 터치에서 숨긴다(`ui.CSS` 의 `.fine-only`, #760 G5-15) — 폰에서 안 되는
    # 조작을 가르치면 안내 줄 전체를 못 믿게 된다. 누르는 안내는 어디서나 산다.
    return ('<p class="lvhint"><span class="fine-only">키보드 — <kbd>j</kbd>/<kbd>k</kbd> 파일 · '
            '<kbd>n</kbd>/<kbd>p</kbd> 변경 · </span>파일 머리를 누르면 그 파일만 전문</p>')


def render_worktree(wt, view, q):
    ch = changes(wt, view)
    head = (f'<div class="card"><p class="meta">{_live_pill()} · '
            f'<code>{ui.esc(ch.branch or ("detached " + ch.head[:10]))}</code> · '
            f'HEAD <code>{ui.esc(ch.head[:10])}</code>'
            f'{" · 기준 " + ui.esc(ch.base_label) if ch.base_label else ""}</p>'
            f'{_view_chips(wt.slug, view)}</div>')
    stream = False
    if ch.base_err:
        body = head + ui.alert(
            "기준선을 못 잡았다", ch.base_err,
            "「지금 편집 중」 갈래는 HEAD 만 보므로 기준선 없이도 뜬다.")
    elif not ch.rows:
        # 보기마다 문장을 가른다(#760 G5-12) — 한 문장이면 막 커밋한 세션의 「지금 편집 중」이
        # 「브랜치에 바뀐 게 없다」로 읽히고, 커밋된 변경으로 가는 길도 안 보였다.
        if view == VIEW_WT:
            empty = (f'<p class="empty">미커밋 변경이 없다 — 커밋된 변경은 「이 판 전체」에서 본다<br>'
                     f'<a class="chip" href="{ui.addr(ui.esc(url(wt.slug)))}">이 판 전체 보기</a></p>')
        else:
            empty = ui.empty("기준(갈림점) 대비 바뀐 파일이 없다")
        body = head + f'<div class="card">{empty}</div>'
    else:
        stream = True
        secs, opened, used, n_img = render_stream(wt, ch)
        cut = ""
        if ch.truncated:
            cut = ui.alert(
                "목록을 잘랐다",
                f"{ch.total:,}개 중 {LIST_MAX:,}개만 보인다.",
                "나머지 파일도 열람은 된다 — 경로를 알면 주소로 바로 갈 수 있다.")
        body = (head + _stream_bar() + _stream_hint()
                + f'<p class="meta">변경 {ch.total:,}개 · 펼친 {opened:,}개 · '
                f'{used:,}줄 / 예산 {STREAM_BUDGET:,} · 그림 {n_img:,}장</p>'
                + f'<div class="rows lvstream">{secs}</div>' + cut)
    v = None if view == VIEW_ALL else view
    # 지문은 **위에서 이미 센 집합**으로 센다 — 다시 세면 조각 한 장이 같은 워크트리를
    # 두 번 훑는다(실측: 그 중복이 조각 한 장의 1/3 — `_fp_of` 주석).
    return _wrap(body, fp=_fp_of(wt, ch, view)["fp"],
                 v_url=url(wt.slug, "v", view=v),
                 frag_url=url(wt.slug, view=v, frag="1"), poll=POLL_MS_STREAM,
                 stream=stream)


def render_section(wt, view, sub, q):
    """`?sec=1` — **절 하나만**. `#livebody` 껍데기도 파일 머리(`_file_head`)도 없다:
    클라이언트가 접힌 절을 이 응답으로 그 자리에서 갈아 끼운다(페이지 이동 없음).

    새 동작(`ACTIONS`)을 안 만든 것은 검증 관문을 하나로 두기 위해서다 — 경로는
    여기서도 `check_path` 를 지난다.

    **집합은 짧은 메모로 받는다**(`changes_cached` — 재리뷰 Critical). 사람이 접힌 절
    여럿을 펴 두면 스왑마다 복원 요청이 동시에 몰리는데, 그때마다 워크트리를 처음부터
    훑으면 탭 하나가 코어 여럿을 먹는다. **다만 집합에 없다고 말하기 전엔 한 번 더
    센다** — 방금 들어온 파일을 낡은 메모 때문에 「못 폈다」로 돌려주면, 눌러도 아무
    일이 안 나는 손잡이가 된다."""
    ch = changes_cached(wt, view)
    if ch.base_err:
        raise gitlog.GitError(ch.base_err)
    if norm_path(sub) not in ch.by_path:
        ch = changes_cached(wt, view, fresh=True)
        if ch.base_err:
            raise gitlog.GitError(ch.base_err)
    c = check_path(ch, sub)
    full = (q.get("full") or [""])[0] == "1"
    return section(wt, ch, c, full=full)[0]


def _lost_section(msg):
    """절 조각의 실패 — **절 모양으로, 200 으로** 돌려준다. 클라이언트가 이걸 누른
    자리에 그대로 끼우므로 사유가 그 자리에 뜬다. 404 를 내면 fetch 가 예외로
    떨어져 **아무 일도 안 일어난 것처럼** 보인다(조용한 실패 금지 — 조각 실패를
    살아 있는 앵커로 돌려주는 `handle` 의 판단과 같은 계열)."""
    return f'<div class="lvsec">{ui.alert("이 절을 못 폈다", msg, "")}</div>'


# ── 파일 화면 `/live/<슬러그>/f/<경로>` ───────────────────────────────────

def _diff_text(wt, ch, c):
    """이 파일 하나의 unified diff 원문."""
    if c.code == "?":
        # 미추적은 HEAD 블롭이 없다. **`--no-index` 를 쓴다** — 통째로 "추가"로
        # 손수 그리는 대신 git 이 같은 unified diff 를 내주므로 추적/미추적이
        # `dr.render_diff` 한 갈래로 렌더된다(두 번째 렌더러를 안 만든다). 덤으로
        # 이진 판정도 git 이 한다("Binary files … differ"). **rc 1 은 정상**(다르다)
        # 이라 `_git` 이 아니라 `_git_rc` 로 부른다.
        rc, out, err = _git_rc(wt.path, "diff", "--no-index", "--", os.devnull, c.path)
        if rc not in (0, 1):
            raise gitlog.GitError(err.strip().splitlines()[-1] if err.strip()
                                  else f"종료코드 {rc}")
        if rc == 1 and not out and err.strip():
            # **rc 1 은 두 가지 뜻을 겸한다** — "다르다"(정상)와 진짜 실패
            # (`error: Could not access …`). 후자를 그냥 돌려주면 빈 stdout 이
            # `_diff_card` 에서 「차이 없음」으로 그려져 **못 읽은 것과 같은 게
            # 구분이 안 된다**(규칙 5). 실측 재현: 디렉터리 심링크는 `git status
            # -uall` 이 미추적으로 내고 목록에 서는데 여기서 rc 1 + 빈 출력 +
            # stderr 가 나온다. 목록을 뜬 뒤 세션이 파일을 지우는 경합도 같은 자리다.
            raise gitlog.GitError(err.strip().splitlines()[-1])
        return out
    args = ["diff", ch.base, "--", f":(literal){c.path}"]
    if c.orig:
        # 이름변경은 옛 경로까지 함께 넘겨야 git 이 rename 으로 짝짓는다 —
        # 새 경로만 주면 "새 파일 전체 추가"로 보인다.
        args.append(f":(literal){c.orig}")
    return _git(wt.path, *args)


def _read_work(wt, c, limit=None):
    """(bytes, 사유, 잘림). 워크트리 실체 파일 — 없거나 밖을 가리키면 사유를 준다.

    **심링크는 따라가지 않는다**(P25, 이슈 #746 I1 재리뷰) — 안을 가리켜도 그
    글자(대상 경로 문자열, `os.readlink`)를 낸다. git 이 심링크를 저장하는 방식
    (blob = 링크 글자, mode 120000)과 같은 뜻이고, `work_file` 이 이미 "따라가지
    않는다" 는 전제로 그 경로를 건넨다 — 여기서 `open()` 으로 따라가면 그 전제가
    깨진다(실측: `.gitignore` 된 파일을 가리키는 심링크의 대상 내용이 그대로 샜다).

    **`limit + 1` 을 읽어 넘침을 판정한다**(리뷰 Important 5). 딱 `limit` 만 읽으면
    "예산에 걸려 잘렸다"와 "원래 이만큼이다"가 구분되지 않아, md·csv 뷰어가 반쪽
    문서를 **온전한 것처럼** 낸다(실측: 4,356,600 B·121행 csv 가 59행만 뜨고
    200행 상한은 발화하지 않아 아무 표시도 없었다). 목록·diff 줄·csv 행 상한이
    전부 잘렸다고 말하는데 여기만 조용했다(규칙 6)."""
    # 상한은 **호출 때마다 모듈 속성으로 다시 읽는다** — 기본 인자에 박으면 def
    # 시점에 굳어 테스트가 monkeypatch 로 못 줄인다(`gitlog.MAX_FILES` 와 같은 규약).
    limit = TEXT_MAX_BYTES if limit is None else limit
    if c.code == "D":
        return b"", "이 갈래에서 지워진 파일이다", False
    full = work_file(wt, c.path)
    if full is None:
        return b"", "워크트리 안 실체 파일이 아니다(심링크가 밖을 가리키거나 사라졌다)", False
    try:
        if os.path.islink(full):
            data = os.readlink(os.fsencode(full))   # P25 — 따라가지 않는다, bytes 로(위 주석)
        else:
            with open(full, "rb") as f:
                data = f.read(limit + 1)
    except OSError as e:
        return b"", str(e), False
    return (data[:limit], "", True) if len(data) > limit else (data, "", False)


def _kind_of(wt, ch, c):
    data, why, over = _read_work(wt, c)
    if data or not why:
        return codeview.viewer_kind(c.path, data[:SNIFF]), data, why, over
    # 삭제된 파일은 기준 시점 블롭 머리로 유형을 판정한다(확장자만으로는 못 가른다).
    head = b""
    if c.code != "?" and ch.base:
        try:
            head = _show_bytes(wt.path, ch.base, c.orig or c.path)[:SNIFF]
        except (gitlog.GitError, NotFound):
            head = b""
    return codeview.viewer_kind(c.path, head), b"", why, False


def _img_pane(title, src):
    return (f'<div class="lvpane"><h4>{ui.esc(title)}</h4>'
            # **`loading="lazy"` 를 붙이지 마라** — 이 화면에서 그림은 곁다리가
            # 아니라 본문이다. 지연 로드를 걸면 `load` 이벤트가 그림을 안 기다려
            # 라이브 게이트의 `naturalWidth` 가 0 으로 읽힌다(실측).
            f'<div class="lvshot"><img src="{ui.addr(ui.esc(src))}" alt="{ui.esc(title)}">'
            f'</div></div>')


def _img_body(wt, ch, c, fp):
    """그림 칸 — 새 그림은 한 장, 고친 그림은 이전/지금 두 칸.

    **이미지는 diff 가 무의미하다** — 전후 두 장을 나란히 놓는 것이 그 대응물이다.
    기준 시점 블롭이 없는 갈래(추가·미추적)는 '지금'만 낸다.

    **URL 에 지문을 싣는다**(리뷰 Critical). 같은 문서 안에서 `<img>` 는 URL 이
    같으면 메모리 캐시를 다시 쓴다 — 조각을 갈아 끼워도, `Cache-Control: no-store`
    를 붙여도 **그림은 옛것 그대로**다(실측: 같은 URL 40x40 → 40x40 · 서버 재요청
    0회 / 쿼리를 바꾸면 40x40 → 90x90 · 1회). 조각의 `cache:'no-store'` 는 그 안의
    하위 리소스에 안 미친다. 그러면 알약은 "방금 바뀌었다"를 켜는데 그림만 옛것인
    **화면이 거짓말하는** 상태가 된다. `render_raw` 는 `a` 만 읽으므로 이 파라미터는
    서버에 무해하다. 파일 화면과 스트림이 같은 이 함수를 쓰므로 한쪽만 지문을
    잃는 일이 안 생긴다."""
    v = None if ch.view == VIEW_ALL else ch.view
    panes = []
    if c.code not in ("A", "?") and ch.base:
        panes.append(_img_pane(
            "이전(기준)", url(wt.slug, "raw", c.path, view=v, a="1", fp=fp)))
    if c.code != "D":
        panes.append(_img_pane("지금", url(wt.slug, "raw", c.path, view=v, fp=fp)))
    if not panes:
        return ui.empty("보여줄 그림이 없다")
    return f'<div class="lvpair">{"".join(panes)}</div>'


def _file_head(wt, ch, c, view, fp, alt_ok):
    tone, label = CODE_LABEL.get(c.code, ("idle", c.code or "?"))
    v = None if view == VIEW_ALL else view
    acts = [f'<a href="{ui.addr(ui.esc(url(wt.slug, view=v)))}">'
            f'{ui.icon("folder_open")} 목록</a>',
            f'<a href="{ui.addr(ui.esc(url(wt.slug, "raw", c.path, view=v, fp=fp)))}">raw</a>']
    return (f'<div class="card"><div class="crumbs"><b>{ui.esc(c.path)}</b></div>'
            f'<p class="meta">{_live_pill()} · {ui.pill(tone, label)} · '
            f'{ui.esc(wt.slug)} · HEAD <code>{ui.esc(ch.head[:10])}</code>'
            f'{" · 기준 " + ui.esc(ch.base_label) if ch.base_label else ""}</p>'
            f'{_view_chips(wt.slug, view, c.path, alt_ok)}'
            f'<p class="acts">{" · ".join(acts)}</p></div>')


def _diff_card(wt, ch, c, *, title="차이"):
    if gitlog.dr is None:
        return ui.alert("diff 를 못 그린다", "diff-report 모듈을 못 찾았다",
                        "raw 로는 볼 수 있다.")
    try:
        text = _diff_text(wt, ch, c)
    except (gitlog.GitError, NotFound) as e:
        return ui.alert("diff 조회 실패", str(e) or e.__class__.__name__, "")
    body, trunc, shown = gitlog.dr.render_diff(text, DIFF_MAX_LINES)
    tail = f'{shown:,}줄{" · 잘림 — 전체는 raw 로" if trunc else ""}'
    return (f'<div class="card"><p class="meta">{ui.esc(title)} · {tail}</p>'
            f'<div class="diff">{body or ui.empty("차이 없음")}</div></div>')


def _over_note(wt, c, view, fp, what):
    return ui.alert(
        f"{what} 을(를) 잘랐다", f"{TEXT_MAX_BYTES:,} B 까지만 읽는다 — 뒷부분은 안 보인다.",
        "전체는 raw 로 받아라.") + (
        f'<p class="meta"><a href="'
        f'{ui.addr(ui.esc(url(wt.slug, "raw", c.path, view=(None if view == VIEW_ALL else view), fp=fp)))}"'
        f'>raw 로 전체</a></p>')


def render_file(wt, view, sub, q):
    ch = changes(wt, view)
    if ch.base_err:
        raise gitlog.GitError(ch.base_err)
    c = check_path(ch, sub)
    kind, data, why, over = _kind_of(wt, ch, c)
    v = None if view == VIEW_ALL else view
    # **지문은 여기서 한 번만 센다** — 앵커(폴링)·이미지 URL·raw 링크가 같은 값을
    # 써야 한다. 파일 단위 지문이라 남의 파일이 바뀌어도 이 화면은 안 갈린다.
    fp = file_fp(wt, ch, c.path)
    body = _file_head(wt, ch, c, view, fp, alt_has(wt, ch, c.path))
    if kind == "image":
        # 그림 칸의 규칙(전후 두 장 · URL 지문)은 `_img_body` 가 SOT 다 — 스트림의
        # 절과 **같은 함수**를 써야 한 쪽만 지문을 잃는 일이 안 생긴다.
        body += f'<div class="card">{_img_body(wt, ch, c, fp)}</div>'
        if why and c.code != "D":
            body += ui.alert("지금 파일을 못 읽었다", why, "")
    elif kind == "binary":
        body += (f'<div class="card">{ui.empty("이진 파일 — 내용은 안 편다")}'
                 f'<p class="meta"><a href="{ui.addr(ui.esc(url(wt.slug, "raw", c.path, view=v, fp=fp)))}">'
                 f'raw 내려받기</a></p></div>')
        body += _diff_card(wt, ch, c, title="git 판정")
        # 다른 갈래는 전부 사유를 내는데 여기만 빠져 있었다(리뷰 Important 4) —
        # 못 읽은 이진 파일이 「새 파일 · 이진 · 차이 없음」으로만 보였다.
        if why and c.code != "D":
            body += ui.alert("지금 파일을 못 읽었다", why, "")
    elif kind == "md":
        text = data.decode("utf-8", "replace")
        if text:
            body += f'<div class="card">{mdrender.md_html(text)}</div>'
            if over:
                body += _over_note(wt, c, view, fp, "본문")
        elif why:
            body += ui.alert("본문을 못 읽었다", why, "차이는 아래에 그대로 있다.")
        body += _diff_card(wt, ch, c)
    elif kind == "csv":
        text = data.decode("utf-8", "replace")
        if text:
            rows = list(csv.reader(io.StringIO(text)))
            shown = rows[:CSV_MAX_ROWS + 1]
            trs = "".join("<tr>" + "".join(f"<td>{ui.esc(x)}</td>" for x in r)
                          + "</tr>" for r in shown)
            tail = (f'<p class="meta">{CSV_MAX_ROWS}행까지 — 전체는 raw</p>'
                    if len(rows) > CSV_MAX_ROWS + 1 else "")
            body += (f'<div class="card"><div class="tablewrap">'
                     f'<table class="csv">{trs}</table></div>{tail}</div>')
            if over:
                # 바이트 상한이 행 상한보다 먼저 걸리면 **행 상한 문구가 안 뜬다** —
                # 그 조합이 반쪽 표를 온전한 표처럼 보이게 했다(리뷰 Important 5).
                body += _over_note(wt, c, view, fp, "표")
        elif why:
            body += ui.alert("표를 못 읽었다", why, "차이는 아래에 그대로 있다.")
        body += _diff_card(wt, ch, c)
    else:
        body += _diff_card(wt, ch, c)
        if why and c.code != "D":
            body += ui.alert("지금 파일을 못 읽었다", why, "")
    return _wrap(body, fp=fp,
                 v_url=url(wt.slug, "v", view=v, p=c.path),
                 frag_url=url(wt.slug, "f", c.path, view=v, frag="1"),
                 poll=POLL_MS_DETAIL)


# ── raw ───────────────────────────────────────────────────────────────────

def render_raw(wt, view, sub, q):
    ch = changes(wt, view)
    c = check_path(ch, sub)
    want_base = (q.get("a") or [""])[0] == "1"
    if want_base:
        if c.code in ("A", "?") or not ch.base:
            raise NotFound("기준 시점에 없던 파일이다: " + c.path[:60])
        data = _show_bytes(wt.path, ch.base, c.orig or c.path)
    else:
        if c.code == "D":
            raise NotFound("이 갈래에서 지워진 파일이다: " + c.path[:60])
        full = work_file(wt, c.path)
        if full is None:
            raise NotFound("워크트리 안 실체 파일이 아니다: " + c.path[:60])
        if os.path.islink(full):
            data = os.readlink(os.fsencode(full))   # P25 — 따라가지 않는다, bytes 로(work_file 주석)
        else:
            if os.stat(full).st_size > RAW_MAX_BYTES:
                return Resp(413, f"{RAW_MAX_BYTES:,} B 를 넘는다\n".encode(),
                            "text/plain; charset=utf-8")
            with open(full, "rb") as f:
                data = f.read(RAW_MAX_BYTES + 1)
    if len(data) > RAW_MAX_BYTES:
        return Resp(413, f"{RAW_MAX_BYTES:,} B 를 넘는다\n".encode(),
                    "text/plain; charset=utf-8")
    name = c.path.rsplit("/", 1)[-1]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in codeview.IMAGE_TYPES:
        headers = ()
        if ext == "svg":
            # `codeview.render_raw` 와 같은 정책 — svg 안 스크립트를 원천 차단한다.
            headers = (("Content-Security-Policy",
                        "default-src 'none'; style-src 'unsafe-inline'"),)
        return Resp(200, data, codeview.IMAGE_TYPES[ext], headers)
    return Resp(200, data, "application/octet-stream",
                (("Content-Disposition",
                  f'attachment; filename="{urllib.parse.quote(name)}"'),))


# ── 진입점 ────────────────────────────────────────────────────────────────

def _anchor_urls(slug, action, sub, view):
    """요청이 이미 쓰고 있던 폴링 URL 한 쌍을 되돌려준다.

    **404 도 폴링을 이어야 한다**(리뷰 Important 2). 파일이 이 갈래에서 잠깐
    사라지는 일은 정상이고(세션이 커밋하면 「지금 편집 중」에서 빠진다), 그때
    앵커 없는 404 를 내면 관전이 그 자리에서 **영구히** 멈춘다 — 자리를 비운
    사람 눈엔 죽은 화면과 같다. 같은 URL 을 계속 두드리므로 파일이 돌아오면
    스스로 되살아나고, 안 돌아오면 같은 안내가 안정적으로 유지된다."""
    v = None if view == VIEW_ALL else view
    if slug and action == "f" and sub:
        return (url(slug, "v", view=v, p=sub),
                url(slug, "f", sub, view=v, frag="1"))
    if slug:
        return url(slug, "v", view=v), url(slug, view=v, frag="1")
    return url(fp="1"), url(frag="1")


def advertised_fp(slug, action, sub, view):
    """조각·404 화면이 `data-lvfp` 로 광고할 값 — **`/v` 가 낼 값과 같아야 한다**.

    같은 재료(`resolve` → `fingerprint`)로 다시 셈해서 그 동일성을 코드로 보장한다.
    셈조차 못 하면 `ERR_FP` 인데, 그때는 `/v` 도 못 셈해서 JSON 이 아닌 응답을 내고
    클라이언트가 파싱 실패로 백오프에 든다 — **다시 받는 게 맞는** 상태다."""
    try:
        wt = resolve(slug)
        path = norm_path(sub) if (action == "f" and sub) else None
        return fingerprint(wt, view, path)["fp"]
    except Exception:  # noqa: BLE001 — 광고값을 못 구한 것도 화면을 죽이지 않는다
        return ERR_FP


def _lost_body(msg, slug, view, gone=False):
    """이 갈래에서 못 찾은 화면의 본문 — 사유 + 나가는 길 둘.

    `gone` 은 워크트리 자체가 없는 경우(`NoWorktree`, #760 G1-23) — 파일용 설명과
    「이 워크트리 목록」·「다른 갈래」 링크는 둘 다 같은 404 로 되돌아가므로 내지 않고,
    나가는 길은 워크트리 전체(/live) 하나만 둔다."""
    if gone:
        return (ui.alert("이 워크트리는 지금 없다", msg,
                         "머지 뒤 정리됐을 수 있다 — 워크트리 전체에서 다시 고른다.")
                + f'<div class="card"><p class="meta">{_live_pill()} · '
                f'<a href="{ui.base()}/live">{ui.icon("visibility")} 워크트리 전체</a></p></div>')
    v = None if view == VIEW_ALL else view
    other = VIEW_WT if view == VIEW_ALL else VIEW_ALL
    links = []
    if slug:
        links.append(f'<a href="{ui.addr(ui.esc(url(slug, view=v)))}">'
                     f'{ui.icon("folder_open")} 이 워크트리 목록</a>')
        links.append(f'<a href="{ui.addr(ui.esc(url(slug, view=(None if other == VIEW_ALL else other))))}">'
                     f'{ui.esc(dict(VIEWS)[other])} 갈래로</a>')
    links.append(f'<a href="{ui.base()}/live">{ui.icon("visibility")} 워크트리 전체</a>')
    return (ui.alert("이 갈래엔 지금 없다", msg,
                     "커밋되면 「지금 편집 중」에서 빠진다 — 계속 지켜보다가 "
                     "다시 나타나면 저절로 돌아온다.")
            + f'<div class="card"><p class="meta">{_live_pill()} · '
            + " · ".join(links) + "</p></div>")


def _not_found(msg, slug="", action="", sub="", view=VIEW_ALL, gone=False):
    v_url, frag_url = _anchor_urls(slug, action, sub, view)
    body = _wrap(_lost_body(msg, slug, view, gone),
                 fp=advertised_fp(slug, action, sub, view),
                 v_url=v_url, frag_url=frag_url, poll=POLL_MS_DETAIL)
    return Resp(404, _shell("관전", body))


def _page(msg):
    return Resp(200, ui.page("관전", f'<div class="card">{ui.esc(msg)}</div>',
                             active=NAV_HOME))


# ── 팀 모드: diff 를 일로(이슈 #1159, 하위 설계 2 의 4.4) ─────────────────────────
# 팀 모드 세션은 실행기 머신의 워크트리에서 돈다 — 콘솔 머신에는 그 워크트리가 없다. 그래서 `/live` 는 세션(id8)
# 마다 실행기가 뜬 마지막 `diff` 일의 결과를 보이고, 화면이 열려 있는 동안(요청이 오는 동안) 마지막 일이
# `DIFF_EVERY_SEC` 보다 오래됐으면 새 `diff` 일을 넣는다. 기준은 정본 4.4 그대로 `git diff`(작업 트리 대 인덱스)다 —
# 개인 모드 화면의 기준(merge-base 대비, 커밋분 포함)과 다르므로 화면에 그 기준을 적는다(Task 7 carry, 결정).
DIFF_EVERY_SEC = 30
TEAM_BASIS = "작업 트리 대 인덱스(git diff) — 커밋한 것과 스테이지한 것은 안 보인다"


def _team_sessions(conn):
    """맥박이 올린 세션 가운데 끝나지 않은(`live` 가 false 가 아닌) 것 — 폐기된 실행기는 뺀다."""
    out = []
    for r in conn.execute("SELECT s.sid, s.id8, s.executor_id, s.issue_id, s.work_id, s.data, s.received"
                          " FROM session_status s"
                          " JOIN executor e ON e.id = s.executor_id WHERE e.revoked_at=''"
                          " ORDER BY s.received DESC").fetchall():
        try:
            d = json.loads(r["data"] or "{}")
        except ValueError:
            d = {}
        if isinstance(d, dict) and d.get("live") is not False and r["id8"]:
            out.append((dict(r), d))
    return out


def _team_cwd(d):
    """diff 를 뜰 폴더 — 세션이 지금 있는 폴더(맥박 `inbox.where.cwd`), 없으면 시작 폴더(`cwd`)."""
    where = ((d.get("inbox") or {}).get("where") or {}) if isinstance(d.get("inbox"), dict) else {}
    cwd = where.get("cwd") if isinstance(where, dict) else ""
    return cwd if isinstance(cwd, str) and cwd else str(d.get("cwd") or "")


def _last_diff(conn, eid, id8):
    for r in conn.execute("SELECT id, state, payload, result, created, updated FROM work WHERE kind='diff'"
                          " AND executor_id=? ORDER BY id DESC LIMIT 50", (eid,)).fetchall():
        try:
            p = json.loads(r["payload"] or "{}")
        except ValueError:
            p = {}
        if isinstance(p, dict) and p.get("id8") == id8:
            return dict(r)
    return None


def team_diff(conn, id8, now=None):
    """세션 하나의 (세션 행, 마지막 diff 일, 이번에 새로 넣은 일 번호). 그 세션이 맥박에 없으면 `NotFound`.
    마지막 일이 없거나 `DIFF_EVERY_SEC` 보다 오래됐고 도는 일(queued·leased·started)이 없으면 새 `diff` 일을 넣는다."""
    # 그 id8 의 귀속 실행기(`sessowner` — 처음 보고한 실행기)의 행만 — 다른 실행기가 같은 id8 을 실은 행은 일 번호가
    # 작아도 고르지 않는다(머지 전 리뷰 2회차 R2-I1, `dispatch._session_target` 과 같은 자리).
    import sessowner
    owner = sessowner.owner(conn, id8)
    hits = [(r, d) for r, d in _team_sessions(conn) if r["id8"] == id8 and owner and r["executor_id"] == owner]
    hit = max(hits, key=lambda h: h[0]["received"] or "") if hits else None
    if hit is None:
        raise NotFound("그 세션이 맥박에 없다: " + id8[:16])
    row, d = hit
    last = _last_diff(conn, row["executor_id"], id8)
    now_s = now or work._now()
    fresh = last is not None and (
        last["state"] in ("queued", "leased", "started")
        or work._plus(last["created"], DIFF_EVERY_SEC) > now_s)
    new_id = None
    cwd = _team_cwd(d)
    if not fresh and cwd:
        new_id = work.enqueue(conn, "diff", {"cwd": cwd, "id8": id8}, executor_id=row["executor_id"],
                              issue_id=row["issue_id"], requested_by=work.requested_by_default())
    return row, last, new_id


def _team_card(title, body):
    return (f'<div class="card"><div class="card-head"><span class="card-title">{ui.esc(title)}</span></div>'
            f'{body}</div>')


def _team_index(conn):
    rows = _team_sessions(conn)
    if not rows:
        return _team_card("관전", ui.empty("도는 세션이 없다(실행기 맥박 기준)"))
    lines = "".join(
        f'<div class="row"><div class="row-main"><a href="{ui.addr(ui.esc(url(r["id8"])))}">'
        f'{ui.esc(r["id8"])}</a> <span class="meta">#{r["issue_id"] or "-"} · 실행기 {ui.esc(r["executor_id"])}'
        f' · {ui.esc(_team_cwd(d))}</span></div></div>' for r, d in rows)
    return _team_card("관전 — 실행기 세션", lines)


def _team_page(conn, id8):
    row, last, new_id = team_diff(conn, id8)
    head = (f'<p class="meta">세션 {ui.esc(id8)} · 실행기 {ui.esc(row["executor_id"])} · '
            f'{ui.esc(TEAM_BASIS)}</p>')
    if last is None:
        body = ui.empty("diff 를 실행기에 맡겼다 — 곧 보인다" if new_id else "세션 폴더를 모른다")
    elif last["state"] in ("queued", "leased", "started"):
        body = ui.empty(f"diff 일 #{last['id']} 을 실행기가 뜨는 중이다")
    else:
        try:
            res = json.loads(last["result"] or "{}")
        except ValueError:
            res = {}
        when = (last["updated"] or "")[11:16]
        if last["state"] != "done":
            body = ui.alert("diff 를 못 떴다", str(res.get("error") or res.get("reason") or last["state"]),
                            f"일 #{last['id']} · {when}")
        else:
            note = " · 너무 커서 --stat 만" if res.get("stat_only") else ""
            text = str(res.get("diff") or "")
            body = (f'<p class="meta">{ui.esc(when)} 기준{ui.esc(note)}</p>'
                    + (f'<pre class="diff">{ui.esc(text)}</pre>' if text else ui.empty("바뀐 것이 없다")))
    return _team_card(f"관전 {id8}", head + body)


def _handle_team(raw_path, q):
    """팀 모드 `/live` — 목록은 맥박의 세션, 세션 화면은 마지막 diff 일 결과(하위 설계 2 의 4.4)."""
    import tracker
    slug, _action, _sub = parse(raw_path)
    frag = (q.get("frag") or [""])[0] == "1"
    try:
        conn = tracker.connect()
        try:
            if not slug:
                inner = _team_index(conn)
                return Resp(200, inner if frag else _shell("관전", inner))
            inner = _team_page(conn, slug)
            return Resp(200, inner if frag else _shell(slug, inner, subtitle="라이브 관전"))
        finally:
            conn.close()
    except NotFound as e:
        return _page(str(e))
    except Exception as e:  # noqa: BLE001 — 핸들러 스레드를 죽이지 않는다
        return _page(f"조회 실패: {str(e) or e.__class__.__name__}")


def handle(raw_path, q, agents=None, agents_error=""):
    """console 진입점. **어떤 예외도 이 함수 밖으로 안 나간다**(핸들러 스레드를
    죽이지 않는다) — `NotFound` 만 404, 그 밖은 전부 200 페이지로 접는다
    (`codeview.handle` 과 같은 계약). 조각(`frag=1`) 요청이면 조각으로 접는다 —
    전체 문서를 내면 스왑이 조용히 빈다. 팀 모드는 실행기의 `diff` 일 결과를 보인다(`_handle_team`)."""
    if config.is_team():
        return _handle_team(raw_path, q)
    slug, action, sub = parse(raw_path)
    frag = (q.get("frag") or [""])[0] == "1"
    # 절 조각(`sec=1`)은 **조각보다 더 작은 응답**이다 — `#livebody` 껍데기가
    # 없으니 `frag` 갈래로 접으면 클라이언트가 절 자리에 앵커를 통째로 끼운다.
    # `frag` 와 같은 자리에서 정하는 이유도 같다: 두 except 절이 이 값을 본다.
    sec = action == "f" and (q.get("sec") or [""])[0] == "1"
    # `view` 는 **try 밖**에서 정한다 — 두 except 절이 이 값으로 앵커 URL 을
    # 만들기 때문이다. 안에 두면 그 앞에서 무엇이 터지는 날 이름이 안 묶여
    # 예외 처리기 자신이 예외를 던진다(= 핸들러 스레드가 죽는다).
    view = view_of((q.get("view") or [""])[0])
    try:
        if not slug:
            if (q.get("fp") or [""])[0] == "1":
                wts = worktrees()
                probes = probe_all_cached(wts.values())
                sess = sessions_by_worktree(agents, wts) if agents is not None else {}
                fp = index_fingerprint(probes, sess if agents is not None else None)
                return Resp(200, json.dumps(fp), "application/json; charset=utf-8")
            inner = render_index(q, agents, agents_error)
            return Resp(200, inner if frag else _shell("관전", inner))
        if action and action not in ACTIONS:
            raise NotFound("없는 동작: " + action[:40])
        wt = resolve(slug)
        if action == "v":
            # `p=` 는 **파일 단위 지문**(리뷰 Important 7). 사용자 입력이지만
            # 형식 검사 뒤 `by_path` 의 *키* 로만 쓰인다 — 집합 밖이면 파일시스템을
            # 아예 안 만지고 안정된 "gone" 값을 낸다.
            raw_p = (q.get("p") or [""])[0]
            fp_path = norm_path(raw_p) if raw_p else None
            return Resp(200, json.dumps(fingerprint(wt, view, fp_path)),
                        "application/json; charset=utf-8")
        if action == "raw":
            return render_raw(wt, view, sub, q)
        if action == "f":
            if sec:
                return Resp(200, render_section(wt, view, sub, q))
            inner = render_file(wt, view, sub, q)
            title = norm_path(sub).rsplit("/", 1)[-1]
            return Resp(200, inner if frag
                        else _shell(title, inner, subtitle=f"{wt.slug} · 관전"))
        inner = render_worktree(wt, view, q)
        return Resp(200, inner if frag
                    else _shell(wt.slug, inner, subtitle="라이브 관전"))
    except NotFound as e:
        if sec:
            return Resp(200, _lost_section(str(e)))
        gone = isinstance(e, NoWorktree)
        v_url, frag_url = _anchor_urls(slug, action, sub, view)
        if frag:
            # 조각 실패도 **살아 있는 앵커**로 돌려준다 — 빈 URL 을 실으면 다음
            # 폴링이 자기 페이지를 받아 스왑이 터지고 거기서 관전이 끝난다.
            return Resp(200, _wrap(_lost_body(str(e), slug, view, gone),
                                   fp=advertised_fp(slug, action, sub, view),
                                   v_url=v_url, frag_url=frag_url,
                                   poll=POLL_MS_DETAIL))
        return _not_found(str(e), slug, action, sub, view, gone)
    except Exception as e:  # noqa: BLE001 — GitError 도 그 밖의 결함도 페이지로
        msg = str(e) or e.__class__.__name__
        if sec:
            return Resp(200, _lost_section(msg))
        v_url, frag_url = _anchor_urls(slug, action, sub, view)
        if frag:
            # 여기도 같은 계열이다 — 광고값을 `ERR_FP` 로 박아 두면 `/v` 가 멀쩡히
            # 해시를 낼 때(렌더만 터진 결정론적 결함) 서 있는 실패 화면을 2초마다
            # 다시 받는다. 셈해 보고 **못 셈할 때만** 리터럴로 떨어진다.
            return Resp(200, _wrap(ui.alert("조회 실패", msg)
                                   + f'<div class="card"><p class="meta">{_live_pill()}</p></div>',
                                   fp=advertised_fp(slug, action, sub, view),
                                   v_url=v_url, frag_url=frag_url,
                                   poll=POLL_MS_DETAIL))
        return _page(f"조회 실패: {msg}")
