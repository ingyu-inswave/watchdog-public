"""화면 입구 빌더 — 브랜치 하나를 「지금 볼 수 있는 화면」 목록으로 바꾼다(이슈 #715, 바로가기 묶음 #1119).

**왜 따로 있나**: `ui.py` 는 tracker 를 모르고 `codeview.py` 는 `/code` 전용인데,
이 빌더는 넷을 동시에 알아야 한다 — tracker(어느 브랜치인가) · `codeopen.branch_map`
(그 브랜치를 잡은 워크트리가 살아 있나) · `codeview.url`(「코드」 URL 의 정본) ·
`codeopen.url`(code-server 열기 URL 의 정본) · `livediff.url`(관전 URL 의 정본). 이슈 #1119 부터는
바로가기 셋(코드 · code-server · 관전)의 라벨과 아이콘도 여기 한 벌이다(spec 1113 §4.7).
URL 조립 규칙을 여기 베끼지 않는 이유는 베끼면 조용히 갈리기 때문이다(`commits.py` 가 브랜치 링크를 걸 때 적어 둔 것과 같은 판단).

**계약은 하나다 — 없는 곳으로 보내는 링크는 만들지 않는다.** 저장소 키가 등록
목록(`config.MERGE_REPOS`) 밖이거나, 브랜치가 `/code` 가 받는 ref 형식 밖이거나,
관전할 워크트리가 하나로 안 정해지면 그 항목은 아예 안 나온다. 죽은 링크는
없느니만 못하다 — 누른 사람이 "기능이 고장났다" 로 읽는다.

읽기 전용이다. 이 모듈은 문자열만 만들고 아무것도 안 바꾼다.
"""
import collections
import os
import subprocess
import time

import codeopen
import codeview
import config
import gitlog
import livediff
import onelook
import tracker
import workledger
import wtread


def _ref(raw):
    """단일 ref 만 통과(아니면 빈 문자열). `codeview._single_ref` 와 같은 판정이다
    — 거기가 `/code` 가 실제로 받는 문턱이라, 여기서 더 넓게 잡으면 그만큼이
    404 링크가 된다. 범위(`a..b`)도 밖이다: `changes` 는 ref 하나를 받는다."""
    raw = (raw or "").strip()
    if not raw or not gitlog.REV_RE.match(raw) or gitlog.split_range(raw):
        return ""
    return raw


def worktree_index():
    """슬러그 → `livediff.WT` 허용목록. **화면이 페이지당 한 번 불러**
    `branch_entries(..., worktrees=)` 로 넘기는 자리다(리뷰 1차 Important).

    `livediff.worktrees()` 는 캐시가 없고 `config.CODE_OPEN_REPOS` 수만큼
    `git worktree list --porcelain` 을 띄운다. 행마다 풀면 그 수에 행 수가
    곱해진다 — 실측 `/merge?all=1` 12행에서 24회였고, `branch_map` 캐시가
    더운 동안엔 그게 `/merge` 렌더의 **유일한** git 이었다(이 배선 전 `/merge`
    는 git 을 아예 안 쳤다).

    조회 실패는 빈 목록이다 — 관전 항목이 안 나올 뿐 화면은 선다.

    다른 PC 의 것(`WT.pc`)도 든다(이슈 #20676). 이 PC 의 경로를 되찾는 데 쓰는 자리는 그것을 뺀다 — 같은 경로가 두 PC 에 있다."""
    try:
        here = livediff.worktrees()
    except OSError:
        here = {}
    return {**here, **far} if (far := workledger.far_trees().trees) else here


def _far_of(trees, repo_path, branch):
    """그 저장소의 그 브랜치를 편 다른 PC 의 워크트리들."""
    return [wt for wt in trees.values() if wt.pc and wt.branch == branch and wt.repo == repo_path]


def _real(path):
    """`os.path.realpath` — 행마다 모든 워크트리의 자리를 다시 풀었다. 한 화면을 짓는 동안은 한 번만 푼다(`onelook`)."""
    return onelook.once(("real", path), lambda: os.path.realpath(path))


def _watch_wt(spec, branch, branch_map, worktrees=None):
    """(저장소, 브랜치)를 잡은 워크트리가 다른 PC 까지 쳐서 **정확히 하나**일 때 그 `WT`, 아니면 None.

    슬러그를 `os.path.basename` 으로 지어 내지 않는다 — `livediff.worktrees()` 는
    저장소 간 이름이 겹친 슬러그를 통째로 빼므로(fail-closed), 지어 낸 이름은 그
    경우 404 다. `codeview._live_wt` 가 같은 자리에서 같은 판단을 한다.

    **저장소는 `WT.repo` 로 가른다.** 호출부가 저장소 횡단 branch_map 을 한 번만
    만들어 넘길 수 있는데(페이지당 git 1회), 같은 이름 브랜치는 두 저장소에
    동시에 산다 — 걸러내지 않으면 edge 의 머지 요청이 claude-home 워크트리
    관전으로 이어진다. 허용목록 밖(슬러그 겹침)이라 `WT` 를 못 찾은 경로도
    저장소 안이면 「하나인가」 판정엔 센다: 링크는 못 걸어도 그 브랜치를 둘이
    잡고 있다는 사실은 그대로다.
    """
    paths = [p for p in (branch_map.get(branch) or []) if p]
    if worktrees is None:
        worktrees = worktree_index() if paths else workledger.far_trees().trees
    far = _far_of(worktrees, spec.get("path"), branch)
    if not paths:
        return far[0] if len(far) == 1 else None
    root = _real(spec.get("path") or "")
    try:
        known = {_real(wt.path): wt for wt in worktrees.values() if not wt.pc}
    except OSError:
        return None
    held, hit = len(far), None
    for p in paths:
        real = _real(p)
        wt = known.get(real)
        if wt is not None:
            if _real(wt.repo) == root:
                held += 1
                hit = wt
        elif real == root or real.startswith(root + os.sep):
            held += 1
    if not held:
        return None
    return (hit or (far[0] if far else None)) if held == 1 else None


# 바로가기 셋의 라벨과 아이콘(이슈 #1119, spec 1113 §4.7) — 화면에 보이는 이름과 그림은 **여기 한 벌**이다.
# 호출부에 문자열을 베끼면 이름을 고치는 날 그 자리만 옛 이름으로 남는다. 「코드」는 메뉴 「코드」(`/code`)와
# 같은 이름·같은 아이콘이고, 관전도 메뉴 「관전」과 같은 아이콘이다(§4.5 규칙 4 — 아이콘 하나는 뜻 하나).
CHANGES_LABEL = "코드"
EDIT_LABEL = "code-server"
WATCH_LABEL = "관전"
ICON = {CHANGES_LABEL: "difference",       # 브랜치 diff(머지 전 범위 · 머지 뒤 머지 커밋)
        EDIT_LABEL: "open_in_new",         # 따로 열기 — 연필은 본문 편집 하나로 남긴다(이슈 #20621)
        WATCH_LABEL: "remove_red_eye"}


def new_tab(label):
    """바로가기 링크에 붙일 새 탭 속성 — code-server 는 관제소 밖 앱이라 새 탭으로 연다(편집↗ 과 같은 판단)."""
    return ' target="_blank" rel="noopener"' if label == EDIT_LABEL else ""


def merge_sha_of(req):
    """머지 요청 행 → 머지 커밋 sha, 아니면 "". merged 행 `detail` 의 첫 토큰이 머지 커밋 sha 다(`merge_worker`
    archive 갈래와 `merge_queue._detail_parts` 이 같은 규약을 읽는다). sha 꼴이 아니면(타임아웃 사유가 앞에 온 옛 행) 없다."""
    if not req or (req.get("state") or "") != "merged":
        return ""
    first = (req.get("detail") or "").partition(" ")[0]
    return first if gitlog.SHA_RE.fullmatch(first) else ""


def branch_entries(repo, branch, base=None, *, state="", merge_sha="",
                   branch_map=None, worktrees=None, pc=""):
    """브랜치 바로가기 묶음 [(라벨, href, 아이콘), ...](이슈 #715 → #1119). **그 순간 열리는 것만** 낸다 —
    대상이 하나로 안 정해지는 항목은 빠지고, 저장소·브랜치 자체가 형식 밖이면 빈 list 다.

    - 「코드」(`difference`) — 머지 전엔 `/code/<repo>/<ref>/changes[?base=]`(base 가 없거나 형식 밖이면 `?base=`
      없이 — 화면이 그 저장소 기본 base 로 연다). 머지 뒤(`state == "merged"`)엔 `base..branch` 가 비어 빈 화면이라
      머지 커밋 `/git/<repo>/<merge_sha>`(브랜치 전체 diff)로 간다. 머지됐는데 sha 를 모르면 없다.
    - 「code-server」(`open_in_new`) — `/o/<슬러그>`. 그 브랜치를 이 저장소 워크트리가 정확히 하나 잡고 있고 code-server
      주소(`config.CODE_SERVER_BASE`)가 있을 때만. 주소가 비면 `/o/` 가 404 다(이슈 #1050).
    - 「관전」(`remove_red_eye`) — `/live/<슬러그>`. 같은 워크트리 조건.

    워크트리 두 항목은 머지 뒤에도 그 워크트리가 살아 있으면 남는다 — 머지 큐가 지우면 맵에서 빠져 저절로
    없어지고, 슬롯이 떠 못 지운 워크트리(이슈 #280)는 그 자리가 정확히 관전 거리다(spec 1113 §12).

    **기준선 브랜치엔 입구가 하나도 없다** — 아래 주석 참조.

    `branch_map` 과 `worktrees` 는 호출부가 페이지당 git 을 한 번으로 끊는 자리다(행마다 부르면 행 수만큼
    `git worktree list` 가 뜬다 — `Probe` 가 그 한 벌이다). 둘 다 안 주면 이 함수가 스스로 묻되 **이 저장소만**
    묻는다 — 무인자 기본값(`codeopen.branch_map()`)은 저장소를 섞어 주므로, 여기서 저장소를 한 번 더 좁히는
    편이 호출부 실수에 안전하다.

    `pc` 는 이 브랜치가 어느 다른 PC 의 것인지 아는 때(머지 요청의 `pc`)의 그 PC 다. 그러면 그 PC 의 워크트리만 보고, 그것이 없어진 뒤에도
    「코드」가 그 PC 에서 받은 브랜치를 연다 — 관제소의 같은 이름은 딴 브랜치일 수 있다.
    """
    spec = config.merge_repo(repo)
    ref = _ref(branch)
    if spec is None or not ref:
        return []
    base_ref = _ref(base)
    # **기준선 브랜치엔 입구가 없다** — 저장소 기본 브랜치(`develop`·`main`)거나
    # 받은 base 와 같은 브랜치다.
    #
    # 「코드」가 없는 이유: `base..branch` 가 비어 빈 diff 화면이 열린다
    # (머지된 행에서 같은 링크를 머지 커밋으로 바꾼 것과 한 규칙이다 — 없는 곳으로
    # 보내는 링크는 없느니만 못하다). `branch_of_issue` 의 `issue_commit.branch`
    # 폴백이 실제로 닿는 자리다: 줄기에 바로 박은 커밋 하나면 `main` 이 그대로 온다.
    #
    # 「관전」·「code-server」가 없는 이유: 줄기 브랜치는 **루트 체크아웃이 늘 쥐고
    # 있고**, 거기에 상시 줄기 워크트리(`.worktrees/latest-develop` 같은 영구 슬롯)가
    # 겹친다 — 즉 이 브랜치는 어느 한 작업 워크트리의 것이 아니다. 두 화면이 답하는
    # 물음("이 워크트리가 지금 무엇을 바꾸고 있나")에 대상이 없다.
    if ref in ((spec.get("base") or "").strip(), base_ref):
        return []
    if pc:
        far = [w for w in _far_of(workledger.far_trees().trees, spec["path"], ref) if w.pc == pc]
        wt, name = far[0] if len(far) == 1 else None, f"refs/pc/{pc}/heads/{ref}"
    else:
        if branch_map is None:
            branch_map = codeopen.branch_map([spec["path"]])
        wt, name = _watch_wt(spec, ref, branch_map, worktrees), ref
    out = []
    if (state or "").strip() == "merged" or merge_sha:
        sha = merge_sha if gitlog.SHA_RE.fullmatch(merge_sha or "") else ""
        if sha:
            out.append((CHANGES_LABEL, f"/git/{repo}/{sha}", ICON[CHANGES_LABEL]))
    else:
        out.append((CHANGES_LABEL,
                    codeview.url(repo, codeview.far_name(wt) if wt and wt.pc else name, "changes", base=base_ref or None),
                    ICON[CHANGES_LABEL]))
    slug = wt.slug if wt else ""
    edit = _edit_slug(repo, ref, slug)
    if edit:
        out.append((EDIT_LABEL, codeopen.url(edit), ICON[EDIT_LABEL]))
    if slug:
        out.append((WATCH_LABEL, livediff.url(slug), ICON[WATCH_LABEL]))
    return out


def _edit_slug(repo, ref, slug):
    """「code-server」 바로가기의 슬러그, 없으면 "".

    관전과 같은 워크트리(`slug`)를 `local_base()` 가 있을 때만 연다. 다른 PC 의 것(`<PC>:<이름>`)은 code-server 의 주소가 하나라 못 연다."""
    return slug if slug and ":" not in slug and codeopen.local_base() else ""


def branch_map_for(repo):
    """저장소 키 → 브랜치 맵(`branch_entries` 의 `branch_map=` 에 넘길 값).

    화면은 이걸 **페이지당 한 번** 부른다 — 행마다 부르면 행 수만큼
    `git worktree list` 가 뜬다(머지 큐는 한 판에 수십 행이다).

    캐시를 여기서 새로 만들지 않고 `codeview._branch_map` 의 30초 캐시를 그대로
    쓴다: 같은 맵을 `/code` 가 이미 재고 있어, 한 벌 더 두면 두 캐시가 서로 다른
    시점을 본다(같은 워크트리가 한 화면엔 있고 다른 화면엔 없는 상태). 사설
    이름을 쓰는 값은 그 결속이다.

    등록 목록 밖 키는 물어볼 저장소가 없으니 빈 맵이다 — git 도 안 친다.
    """
    spec = config.merge_repo(repo)
    return codeview._branch_map(spec["path"]) if spec else {}


def folder_map_for(repo):
    """저장소 키 → 슬러그(폴더 이름) → 워크트리 경로 목록. detached 워크트리도 든다(`branch_map` 은 빠뜨린다).
    `branch_of_issue` 의 폴더 근거가 「폴더가 하나인가」를 세는 재료다 — #893 은 브랜치 워크트리 하나와 detached
    하나(`i893-before`)를 함께 가져, 브랜치 맵만 보면 하나로 잘못 센다.

    `codeview._worktree_map` 의 30초 캐시를 그대로 쓴다(`branch_map_for` 와 같은 결속). 등록 목록 밖 키는 빈 맵이다."""
    spec = config.merge_repo(repo)
    return codeview._worktree_map(spec["path"]) if spec else {}


class Probe:
    """화면 한 장의 워크트리 조회 한 벌(이슈 #1119). git 을 치는 세 조회 — 브랜치 맵(`branch_map_for`), 폴더 맵
    (`folder_map_for`), 관전 허용목록(`worktree_index`) — 를 **페이지당 한 번씩만** 부르고 기억한다. 화면은 하나를
    만들어 `branch_of_issue(probe=)` 와 `shortcuts(…, probe)` 에 같이 넘긴다. 행마다 새로 만들면 행 수만큼 git 이 뜬다.

    조회는 모듈 속성으로 부른다 — 테스트(conftest `_no_live_worktree_probe`)가 그 자리를 덮는다."""

    def __init__(self, worktrees=None):
        self._maps, self._folders, self._wts, self._by_issue = {}, {}, worktrees, None
        self._far_probes = self._lost = None

    def branch_map(self, repo):
        if repo not in self._maps:
            self._maps[repo] = branch_map_for(repo)
        return self._maps[repo]

    def folders(self, repo):
        if repo not in self._folders:
            self._folders[repo] = folder_map_for(repo)
        return self._folders[repo]

    def worktrees(self):
        if self._wts is None:
            self._wts = worktree_index()
        return self._wts

    def issue_folders(self, iid):
        """이슈 번호 → [(저장소 키, 워크트리 경로)] — 폴더 이름 규칙(`workledger.issue_of_folder`)으로 저장소 횡단. 다른 PC 의 것은 경로
        자리에 `WT` 가 든다 — 글자가 같은 이 PC 의 폴더로 읽히지 않게."""
        if self._by_issue is None:
            idx = {}
            for key in config.MERGE_REPOS:
                for slug, paths in (self.folders(key) or {}).items():
                    n = workledger.issue_of_folder(slug)
                    if n is not None:
                        idx.setdefault(n, []).extend((key, p) for p in paths if p)
            for wt in workledger.far_trees().trees.values():
                n = workledger.issue_of_folder(wt.path)
                if n is not None:
                    idx.setdefault(n, []).append((wt.repo_key, wt))
            self._by_issue = idx
        return self._by_issue.get(int(iid), [])


    def work_state(self, iid):
        """이슈 번호 폴더의 작업(이슈 #20145 r2 4절) — None 폴더 없음 · "?" 하나라도 못 읽음 · "code" 문서 아닌 파일을 고쳤다 ·
        "doc" 문서만 · "none" 아무것도. 폴더마다 커밋(`base...HEAD`)과 안 커밋한 것(`git status`)을 함께 본다(`folder_state`)."""
        hits = self.issue_folders(iid)
        got = [folder_state(key, at) if isinstance(at, str) else far_state(at, self.far_probe(at)) for key, at in hits]
        if int(iid) in self.lost_issues():
            got.append("?")
        if not got:
            return None
        for k in ("?", "code", "doc"):
            if k in got:
                return k
        return "none"

    def far_probe(self, wt):
        """다른 PC 의 워크트리의 마지막 셈. 창구는 뒤에서 묻는다. 화면 한 장에 한 번 전부를 받아 둔다."""
        if self._far_probes is None:
            self._far_probes = {p.wt.key: p for p in wtread.far_probes(workledger.far_trees().trees.values())}
        return self._far_probes.get(wt.key)

    def lost_issues(self):
        """워크트리 목록을 모르는 PC 에서 세션이 돈 이슈들 — 폴더가 안 보여도 「없다」고 못 한다."""
        if self._lost is None:
            lost = workledger.far_trees().lost
            self._lost = _issues_on(lost) if lost else frozenset()
        return self._lost


def _issues_on(pcs):
    """그 PC 들에서 세션이 돈 이슈 번호. 빈 이름이 들면(거울을 통째로 못 읽었다) 다른 PC 전부다."""
    conn = tracker.connect()
    try:
        rows = conn.execute("SELECT DISTINCT issue_id, pc FROM issue_session WHERE pc<>'' AND issue_id IS NOT NULL").fetchall()
    finally:
        conn.close()
    return frozenset(r["issue_id"] for r in rows if "" in pcs or r["pc"] in pcs)


# 작업 폴더 읽기의 기억(이슈 #20145 r2 16절) — 커밋 diff 는 (폴더, HEAD, base) sha 로, `git status` 는 30초. 화면마다 git 이 폴더 수만큼만 뜬다.
# 열쇠는 폴더(브랜치 요청은 저장소와 브랜치)마다 마지막 sha 하나만 남긴다 — 오래 떠 있는 콘솔에서 커밋마다 쌓이지 않게
_DIFF_MEMO, _STATUS_MEMO, _REQ_MEMO = {}, {}, {}
STATUS_TTL_S = 30.0
_GIT_TIMEOUT_S = 5


def _git(path, *args):
    # `--no-optional-locks` — `git status` 가 색인을 다시 쓰려고 잡는 index.lock 을 안 잡는다. 산 세션이 같은 워크트리에서
    # 커밋하는 동안 목록 갱신이 돈다(`changesrc.py` 머리와 같은 까닭)
    out = subprocess.run(["git", "--no-optional-locks", "-C", path, *args], capture_output=True, text=True, timeout=_GIT_TIMEOUT_S, check=False)
    if out.returncode != 0:
        raise OSError(out.stderr.strip() or f"git {args[0]} rc={out.returncode}")
    return out.stdout


def _porcelain_paths(text):
    out = []
    for line in text.splitlines():
        p = line[3:]
        out.append(p.split(" -> ", 1)[-1])
    return out


def folder_state(repo, path):
    """워크트리 하나 → `issuestage.classify` 꼴("code"·"doc"·"none"), 못 읽으면 "?"."""
    import issuestage
    spec = config.merge_repo(repo)
    base = (spec or {}).get("base") or ""
    if not base or not path or not os.path.isdir(path):
        return "?"
    try:
        head, bsha = _git(path, "rev-parse", "HEAD", base).split()[:2]
        real, shas = os.path.realpath(path), (head, bsha)
        old = _DIFF_MEMO.get(real)
        if not old or old[0] != shas:
            _DIFF_MEMO[real] = old = (shas, tuple(_git(path, "diff", "--name-only", f"{bsha}...{head}").split("\n")))
        now = time.monotonic()
        at, paths = _STATUS_MEMO.get(real, (None, ()))
        if at is None or now - at > STATUS_TTL_S:
            paths = tuple(_porcelain_paths(_git(path, "status", "--porcelain")))
            _STATUS_MEMO[real] = (now, paths)
    except (OSError, ValueError, subprocess.SubprocessError):
        return "?"
    return issuestage.classify(list(old[1]) + list(paths))


def far_state(wt, probe):
    """`folder_state` 의 다른 PC 판 — 커밋한 것은 관제소가 받은 커밋에서, 안 커밋한 것은 창구의 마지막 셈(`Probe.names`)에서 읽는다. 닿지 않으면
    마지막으로 본 것으로 답하고, 본 적이 없으면 "?" 다. 새 커밋을 아직 안 받았거나 이름이 잘려 왔으면 "code" 만 확실하다."""
    import issuestage
    base = (config.merge_repo(wt.repo_key) or {}).get("base") or ""
    if probe is not None and not probe.unknown:
        if not probe.head:
            return "?"
        _STATUS_MEMO[wt.key] = (probe.head, tuple(probe.names), len(probe.names) == probe.n_wt)
    seen = _STATUS_MEMO.get(wt.key)
    if not base or seen is None:
        return "?"
    head, paths, sure = seen
    old = _DIFF_MEMO.get(wt.key)
    try:
        shas = (head, _git(wt.repo, "rev-parse", "--verify", f"{base}^{{commit}}").strip())
        if not old or old[0] != shas:
            _DIFF_MEMO[wt.key] = old = (shas, tuple(_git(wt.repo, "diff", "--name-only", f"{shas[1]}...{head}").split("\n")))
    except (OSError, subprocess.SubprocessError):
        sure = False
    got = issuestage.classify([*(old[1] if old else ()), *paths])
    return got if sure or got == "code" else "?"


def req_paths(req):
    """머지 요청이 담은 파일 목록, 못 읽으면 None — 머지된 것은 머지 커밋의 첫 부모와의 diff, 아니면 `base...branch`. sha 로 기억한다
    (문서만 담은 요청을 가르는 재료, 이슈 #20145 r2 판단 3)."""
    key = merge_queue_repo(req)
    spec = config.merge_repo(key)
    path = (spec or {}).get("path") or ""
    if not path or not os.path.isdir(path):
        return None
    try:
        sha = merge_sha_of(req)
        if sha:
            memo = (key, sha)
            if memo not in _REQ_MEMO:
                _REQ_MEMO[memo] = tuple(_git(path, "diff", "--name-only", f"{sha}^1", sha).split("\n"))
            return list(_REQ_MEMO[memo])
        branch, base = _ref(req.get("branch")), _ref(req.get("base")) or (spec.get("base") or "")
        if not branch or not base:
            return None
        bsha, basesha = _git(path, "rev-parse", branch, base).split()[:2]
        memo, old = (key, branch), _REQ_MEMO.get((key, branch))
        if not old or old[0] != (bsha, basesha):
            _REQ_MEMO[memo] = old = ((bsha, basesha), tuple(_git(path, "diff", "--name-only", f"{basesha}...{bsha}").split("\n")))
        return list(old[1])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def merge_queue_repo(req):
    """요청 행의 저장소 키 — 빈 칸은 기본 저장소(`merge_queue._repo_of` 와 같은 규칙, 그 모듈이 이 모듈을 부르므로 여기서 다시 적는다)."""
    return ((req or {}).get("repo") or config.MERGE_REPO_DEFAULT or "").strip()


# 이슈 하나가 가리키는 브랜치. `state` 는 **그 브랜치를 연 머지 요청의 상태**다(요청이 아니라 커밋·폴더에서
# 찾았으면 빈 문자열) — 머지된 요청이면 「코드」가 머지 커밋으로 간다. 뒤 두 칸(이슈 #1119)은 워크트리 경로(그
# 브랜치를 잡은 워크트리가 하나일 때)와 머지 커밋 sha(머지된 요청일 때)이고 기본값이 빈 문자열이다 — 앞 넷의 자리
# 순서는 그대로라 인덱스로 읽거나 넷만 넘겨 만드는 자리는 안 움직인다. **워크트리 칸은 `branch_of_issue` 만
# 채운다** — 요청 행에서 바로 만드는 `of_request`(흐름 행)는 비워 둔다. 바로가기 묶음은 이 칸이 아니라 브랜치 맵으로
# 워크트리를 다시 재므로(`_watch_wt`) 칸이 비어도 링크는 같다.
class BranchOf(collections.namedtuple("BranchOf", "repo branch base state worktree merge_sha", defaults=("", ""))):
    __slots__ = ()
    pc = ""                                  # 다른 PC 의 것은 `FarBranchOf` 다


FarBranchOf = collections.namedtuple("FarBranchOf", (*BranchOf._fields, "pc"))


def of_request(row):
    """머지 요청 행 → `BranchOf`(워크트리 칸 빼고), 저장소·브랜치가 형식 밖이면 None. 흐름 행처럼 요청을 이미
    손에 든 화면이 `branch_of_issue` 를 다시 묻지 않고 같은 꼴을 얻는 자리다."""
    if not row:
        return None
    # 빈 저장소 칸은 기본 저장소다 — `repo` 컬럼 전 행은 전부 그 저장소였다(`merge_queue._repo_of` 와 같은 규칙,
    # 그 모듈이 이 모듈을 부르므로 여기서 다시 적는다)
    repo = (row.get("repo") or config.MERGE_REPO_DEFAULT or "").strip()
    branch = _ref(row.get("branch"))
    if not branch or config.merge_repo(repo) is None:
        return None
    got = BranchOf(repo, branch, _ref(row.get("base")) or None,
                   (row.get("state") or "").strip(), "", merge_sha_of(row))
    return FarBranchOf(*got, row["pc"]) if row.get("pc") else got


def _held_by(probe, repo, branch, pc=""):
    paths = [] if pc else [p for p in (probe.branch_map(repo).get(branch) or []) if p]
    paths += [wt.key for wt in _far_of(workledger.far_trees().trees, (config.merge_repo(repo) or {}).get("path"), branch) if pc in ("", wt.pc)]
    return paths[0] if len(paths) == 1 else ""


def _from_folder(probe, iid):
    """폴더 근거 — 이슈 번호 폴더가 **정확히 하나**일 때 그 워크트리의 브랜치. 둘 이상이면(#893) 이 근거를 버린다.
    detached 폴더는 브랜치가 없어 `/code` 를 못 가리키므로 근거가 못 된다(세기에는 든다)."""
    hits = probe.issue_folders(iid)
    if len(hits) != 1:
        return None
    repo, path = hits[0]
    if not isinstance(path, str):
        return FarBranchOf(repo, branch, None, "", path.key, "", path.pc) if (branch := _ref(path.branch)) else None
    real = os.path.realpath(path)
    names = [b for b, paths in probe.branch_map(repo).items()
             if any(os.path.realpath(p) == real for p in paths or [])]
    branch = _ref(names[0]) if len(names) == 1 else ""
    if not branch:
        return None
    return BranchOf(repo, branch, None, "", path, "")


def folder_watch(probe, iid):
    """이슈 번호 폴더가 저장소 횡단 **정확히 하나**일 때 그 워크트리의 관전 주소, 아니면 ""(이슈 #1119 리뷰 반영).

    세션 목록 조용한 회차의 관전 링크만 쓰는 보충 길이다. 그 회차가 지금 일하는 곳은 이슈 폴더인데, 브랜치 찾기
    (`branch_of_issue`)는 머지 요청을 먼저 보므로 가장 늦은 요청의 브랜치가 이미 머지돼 워크트리가 없으면(#1123 —
    claude 요청은 머지, EdgeSquare `i1123-…` 폴더는 산다) 묶음에 관전이 없다. 폴더가 둘 이상이면(#893) 아무것도 안
    낸다 — 폴더 근거와 같은 규칙이다. detached 폴더도 관전은 열린다(브랜치가 필요 없다). 슬러그는 허용목록
    (`probe.worktrees()`)에서 경로로 되찾는다 — 저장소 간 이름이 겹친 슬러그는 목록에 없어 "" 다."""
    hits = probe.issue_folders(iid)
    if len(hits) != 1:
        return ""
    if not isinstance(hits[0][1], str):
        return livediff.url(hits[0][1].slug)
    real = os.path.realpath(hits[0][1])
    try:
        for wt in probe.worktrees().values():
            if not wt.pc and os.path.realpath(wt.path) == real:
                return livediff.url(wt.slug)
    except OSError:
        return ""
    return ""


def branch_of_issue(conn, iid, *, probe=None):
    """이슈의 브랜치 → `BranchOf(저장소 키, 브랜치, base, 요청 상태, 워크트리, 머지 sha)` 또는 None.

    근거는 셋이고 이 순서다(이슈 #1119, spec 1113 §4.7).

    1. **머지 요청** — 저장소·브랜치·base 셋을 등록 게이트가 이미 검증해 담아 둔 유일한 자리다.
       `merge_reqs_for` 는 등록 순(id 오름차순)이라 **가장 최근은 마지막 행**이다. 상태와 머지 sha 를 함께 낸다
       — 머지된 요청의 범위 diff 는 빈 화면이라 「코드」가 머지 커밋으로 가야 한다(이슈 #715 최종 리뷰).
    2. **커밋 기록 한 쌍** — `issue_commit.branch` 가 정확히 하나일 때만. 그 표엔 저장소 키가 없어 GitHub 슬러그를
       `gitlog.GH_TO_KEY` 로 되접는다(커밋 카드가 브랜치 링크를 만드는 길과 같다). 한 이슈에 두 저장소의 커밋이
       섞이는 것이 이 표의 기본이라 저장소를 모르는 행은 기본값으로 눕히지 않는다 — 남의 저장소에서 브랜치를
       찾게 하느니 링크가 없는 편이 낫다.
    3. **워크트리 폴더 이름** — `i<이슈>…` 규칙(`workledger.issue_of_folder`, 세션 목록과 같은 규칙)으로 찾은
       폴더가 저장소 횡단 **정확히 하나**일 때만. 머지 요청도 커밋도 없는 진행 중 이슈가 여기 닿는다. 세션의
       cwd 는 발사 폴더라 근거가 못 된다(`workledger` 머리 주석).

    `probe` 는 화면 한 장의 워크트리 조회 한 벌(`Probe`)이다. 안 주면 새로 만든다 — 목록 화면은 꼭 하나를 만들어
    행마다 넘긴다. 1·2 로 찾았을 때 워크트리 칸은 그 브랜치를 잡은 워크트리가 하나일 때 채운다.
    """
    probe = probe if probe is not None else Probe()
    reqs = tracker.merge_reqs_for(conn, iid)
    if reqs:
        got = of_request(reqs[-1])
        if got is None:
            return None
    else:
        pairs = set()
        for c in tracker.commits_for(conn, iid):
            branch = _ref(c.get("branch"))
            if branch:
                pairs.add((gitlog.GH_TO_KEY.get((c.get("gh_repo") or "").strip(), ""),
                           branch))
        if len(pairs) > 1:
            return None
        if pairs:
            repo, branch = pairs.pop()
            if not repo:
                return None
            got = BranchOf(repo, branch, None, "")
        else:
            return _from_folder(probe, iid)
    return got._replace(worktree=_held_by(probe, got.repo, got.branch, got.pc))


def shortcuts(b, probe):
    """`BranchOf`(또는 None) → 바로가기 묶음 [(라벨, href, 아이콘)]. 화면 한 장의 `probe` 로 맵과 허용목록을 묻는다."""
    if b is None:
        return []
    return branch_entries(b.repo, b.branch, b.base, state=b.state, merge_sha=b.merge_sha,
                          branch_map=None if b.pc else probe.branch_map(b.repo), worktrees=probe.worktrees(), pc=b.pc)
