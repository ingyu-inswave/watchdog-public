"""워크트리 슬러그 → code-server 열기 URL 리다이렉트(`/o/<슬러그>`).

**존재 이유**: statusline 이 낼 수 있는 폭은 한 줄 몇 칸인데, code-server 의 열기
URL 은 workspace + payload 가 URL-encode 돼 200자를 넘는다(`bin/esq-open` 계약).
그래서 짧은 것(슬러그)만 statusline 에 싣고 긴 URL 은 여기서 조립해 302 로 넘긴다.

**계약 — 경로는 입력에서 오지 않는다**: 슬러그는 `git worktree list` 로 얻은
허용목록의 *키*로만 쓰이고, `Location` 에 실리는 절대경로는 그 목록의 *값*이다.
입력을 경로에 이어 붙이면 그 헤더가 곧 open-redirect·traversal 표면이 된다
(슬러그 정규식이 `/`·`:`·공백·제어문자를 이미 떨어뜨리지만, 그건 두 번째 그물이다).

**이름조각으로도 푼다**: EdgeSquare 의 `bin/wt` 와 같은 규약 — 정확히 일치하는
슬러그가 없으면 접두가 유일할 때만 푼다. 둘 이상이면 열지 않고 후보를 보여 준다
(아무거나 열면 사람이 엉뚱한 워크트리를 자기 것으로 믿는다).
"""
import os
import re
import subprocess
import urllib.parse

import config

# 허용 문자 — `/`(traversal·URL 경계) · `:`(스킴) · 공백 · 제어문자를 전부 뺀다.
# 길이 상한은 워크트리 이름 관례(브랜치명)보다 넉넉하되 무한하지 않게.
# **점만으로 된 이름은 뺀다**: `.` 은 `.claude` 같은 실제 워크트리 이름 때문에
# 허용 문자인데, 그대로 두면 `..` 이 규약을 통과해 목록 조회까지 간다(그물이 잡은
# 자리). 지금은 키가 없어 안 열리지만, 경로 조립이 한 번이라도 늘면 그게 표면이다.
SLUG_RE = re.compile(r"^(?!\.+$)[A-Za-z0-9._+@-]{1,64}$")

GIT_TIMEOUT = 5


def _repos():
    # 없는 저장소를 여기서 걸러내지 않는다 — `git -C <없는 경로>` 가 0 아닌 코드로
    # 떨어져 `worktree_map` 이 이미 건너뛴다. 두 겹으로 두면 **뒤 겹이 그물에
    # 안 잡히는 가드**가 된다(isdir 을 지워도 35건이 전부 초록이었다, 리뷰 후 실측).
    return tuple(config.CODE_OPEN_REPOS)


def _porcelain(repo):
    """`git worktree list --porcelain` → [(경로, 브랜치 또는 "")] — git 이 낸 순서 그대로(첫 줄이 본체).
    git 실패는 빈 목록이다(실패한 git 의 부분 출력을 믿지 않는다)."""
    try:
        r = subprocess.run(
            ["git", "-C", repo, "worktree", "list", "--porcelain"],
            capture_output=True, text=True, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    out, path, branch = [], None, ""
    for line in r.stdout.splitlines() + [""]:
        if line.startswith("worktree "):
            if path:
                out.append((path, branch))
            path, branch = line[len("worktree "):].strip() or None, ""
        elif line.startswith("branch "):
            branch = line[len("branch "):].strip().removeprefix("refs/heads/")
        elif line == "" and path:
            out.append((path, branch))
            path = None
    return out


def _usable(path):
    """목록에 실을 워크트리면 그 슬러그, 아니면 None.

    **없어진 워크트리는 뺀다.** `git worktree list` 는 디렉터리가 사라져도(`git worktree remove` 없이 지운 경우)
    `prunable` 표식과 함께 항목을 계속 낸다 — 그대로 302 를 내면 "열렸다"는 착시만 주고 code-server 는 없는
    폴더를 연다. 자매 도구 `bin/wt` 가 같은 결함으로 지적받고 넣은 검사고(`bin/wt`: "없는 경로를 확정으로 내주지
    않는다"), `esq-open` 의 `[ -e "$ARG" ]` 도 같은 자리다.

    **이름이 규약을 벗어난 워크트리도 뺀다** — 애초에 URL 로 못 가리킨다. 목록에 넣으면 접두 해석에서만 이겨 404
    사유가 거짓말이 된다."""
    if not path or not os.path.isdir(path):
        return None
    slug = os.path.basename(path.rstrip("/"))
    return slug if SLUG_RE.match(slug) else None


def worktree_map(repos=None):
    """슬러그 → 절대경로 목록. 같은 슬러그에 둘 이상이면 그대로 여러 개 담는다
    (여기서 하나로 접으면 모호함이 조용히 사라져 엉뚱한 곳이 열린다)."""
    out = {}
    for repo in (repos if repos is not None else _repos()):
        for path, _branch in _porcelain(repo):
            slug = _usable(path)
            if slug:
                out.setdefault(slug, []).append(path)
    return out


def worktree_rows(repos):
    """실행기 맥박의 `worktrees` 칸(이슈 #1246) — `{저장소 키: 체크아웃 경로}` → [{slug, path, repo, branch, main}].

    `worktree_map` 과 같은 규칙으로 거른다(없어진 디렉터리·규약 밖 이름은 빠진다). 슬러그가 겹쳐도 모두 싣는다 —
    하나로 접으면 콘솔이 모호함을 모른 채 엉뚱한 것을 연다. `branch` 는 콘솔이 「code-server」 바로가기를 브랜치로
    찾는 데 쓴다(detached 는 빈 값). `main` 은 `git worktree list` 첫 줄(본체 체크아웃 — 선택 창의 ★). 같은 경로는 한 번만 싣는다(같은 저장소를 두 키로 묶은 경우)."""
    out, seen = [], set()
    for key, top in sorted((repos or {}).items()):
        if not isinstance(key, str) or not isinstance(top, str) or not top:
            continue
        for i, (path, branch) in enumerate(_porcelain(os.path.expanduser(top))):
            slug = _usable(path)
            if slug and path not in seen:
                seen.add(path)
                out.append({"slug": slug, "path": path, "repo": key, "branch": branch, "main": i == 0})
    return out


def branch_map(repos=None):
    """브랜치명 → 워크트리 절대경로 목록(이슈 #341). `worktree_map` 은 슬러그
    (디렉터리 basename)→경로라 브랜치를 모른다 — porcelain 의 `branch refs/heads/…`
    행을 `worktree` 행과 짝짓는다. detached 는 `branch` 행이 없어 빠진다.
    없어진 디렉터리는 `worktree_map` 과 같은 이유로 뺀다."""
    out = {}
    for repo in (repos if repos is not None else _repos()):
        try:
            r = subprocess.run(
                ["git", "-C", repo, "worktree", "list", "--porcelain"],
                capture_output=True, text=True, timeout=GIT_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode != 0:
            continue
        path = None
        for line in r.stdout.splitlines() + [""]:
            if line.startswith("worktree "):
                path = line[len("worktree "):].strip() or None
            elif line.startswith("branch ") and path:
                name = line[len("branch "):].strip()
                if name.startswith("refs/heads/"):
                    name = name[len("refs/heads/"):]
                if os.path.isdir(path):
                    out.setdefault(name, []).append(path)
            elif line == "":
                path = None
    return out


def resolve(slug, repos=None):
    """(경로, 후보 슬러그 목록). 못 풀면 경로는 None.

    정확 일치 → 접두 유일 순. 모호하거나 없으면 fail-closed."""
    if not slug or not SLUG_RE.match(slug):
        return None, []
    return _pick(slug, worktree_map(repos))


def _pick(slug, wt):
    """`resolve` 의 판정 — 슬러그 → 경로 목록 `wt` 에서 정확 일치, 없으면 접두 유일."""
    hit = wt.get(slug)
    if hit and len(hit) == 1:
        return hit[0], []
    if hit:                                   # 같은 이름의 워크트리가 여러 저장소에
        return None, [slug]                   # 있다 — 이름만으론 못 가른다
    pref = sorted(k for k in wt if k.startswith(slug))
    if len(pref) == 1 and len(wt[pref[0]]) == 1:
        return wt[pref[0]][0], []
    return None, pref


def url(slug):
    """슬러그 → 관제소 안 열기 주소 `/o/<슬러그>`(이슈 #1119 — 화면 입구가 code-server 바로가기를 단다).
    라우트(`console.py` 의 `/o/` 갈래)와 짝인 정본이다. 호출부는 슬러그를 허용목록(`livediff.worktrees`)에서
    얻은 값으로만 넘긴다 — 지어 낸 이름은 404 다."""
    return "/o/" + urllib.parse.quote(slug or "", safe="")


def local_base():
    """콘솔 장비 경로를 여는 code-server 주소 — `config.CODE_SERVER_BASE`. 빈 값이면 그 링크(「편집↗」·
    「code-server 그래프」)를 아예 안 그린다."""
    return config.CODE_SERVER_BASE


def url_for(path, base=None):
    """절대경로 → code-server 열기 URL. 인자는 허용목록의 값이어야 한다.

    `base` 를 안 주면 `local_base()`. 주소가 비면 None — 빈 base 로 상대 URL 을 지으면
    관제소 자기 경로(`/?folder=…`)로 가는 깨진 링크가 된다(이슈 #1050)."""
    base = local_base() if base is None else base
    if not base:
        return None
    q = urllib.parse.urlencode({"folder": path})
    return f"{base.rstrip('/')}/?{q}"


def open_url(slug, repos=None):
    """(URL, 후보 슬러그 목록). 못 풀면 URL 은 None."""
    path, cands = resolve(slug, repos)
    return (url_for(path) if path else None), cands
