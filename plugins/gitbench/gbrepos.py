"""작업대가 여는 저장소 목록(설계 3절) — 입력에서 경로를 만들지 않고 키를 목록에서 찾는다.

두 갈래다. 등록 저장소 `r:<키>`(`config.MERGE_REPOS`)와 작업 폴더 `w:<이름>`(사이트 설정
`[plugins.gitbench] roots` 의 각 폴더 바로 아래에서 `.git` 이 있는 폴더). `scan`·`find` 는 순수 함수라
`config` 를 모르고, 실제 설정은 `configured()` 가 읽는다.
"""
import os
import re
from collections import namedtuple

# kind: "r" 등록 · "w" 작업 폴더. base: 등록 저장소의 기준 브랜치(작업 폴더는 ""). pc: 이 PC 의 것이면 빈 글 — 두 PC 의 같은 경로는 다른 폴더다.
Repo = namedtuple("Repo", "key name kind path base pc", defaults=("",))

_NAME_RE = re.compile(r"[A-Za-z0-9._-]+")


def _is_git_dir(path: str) -> bool:
    """`<path>/.git` 이 폴더(일반 저장소) 또는 파일(worktree)."""
    g = os.path.join(path, ".git")
    return os.path.isdir(g) or os.path.isfile(g)


def _workdirs(root: str) -> list[tuple[str, str]]:
    """root 바로 아래 작업 폴더 후보 `(이름, 경로)`. 이름순. 점으로 시작·형식 밖·root 밖으로 나가는 심링크는 뺀다."""
    try:
        base = os.path.realpath(root)
        names = sorted(os.listdir(root))
    except OSError:
        return []
    out = []
    for n in names:
        if n.startswith(".") or not _NAME_RE.fullmatch(n):
            continue
        p = os.path.join(root, n)
        if not os.path.isdir(p) or not _is_git_dir(p):
            continue
        if not os.path.realpath(p).startswith(base + os.sep):
            continue
        out.append((n, p))
    return out


def scan(merge_repos: dict, roots: list[str]) -> list[Repo]:
    """등록 저장소 → 작업 폴더 순. 각 갈래 안은 이름순.

    같은 이름이 두 root 에 있으면 겹친 이름 모두를 `<root 순번>-<이름>` 으로 가른다.
    등록 저장소와 realpath 가 같은 폴더는 작업 폴더에서 뺀다(한 저장소는 한 갈래). 작업 폴더끼리
    realpath 가 같으면 하나만 남긴다(심링크가 아닌 쪽, 둘 다 같으면 먼저 나온 쪽)."""
    out: list[Repo] = []
    reg_real = set()
    for k in sorted(merge_repos or {}):
        spec = merge_repos[k] or {}
        path = spec.get("path")
        if not isinstance(k, str) or not isinstance(path, str) or not path:
            continue
        out.append(Repo("r:" + k, k, "r", path, str(spec.get("base") or "")))
        reg_real.add(os.path.realpath(path))
    per_root = [[(n, p) for n, p in _workdirs(r) if os.path.realpath(p) not in reg_real]
                for r in (roots or [])]
    # 같은 실제 폴더(root 안 심링크 별칭·두 번 적은 root)는 한 키 — 심링크가 아닌 쪽을 남긴다
    keep: dict[str, tuple[int, str]] = {}
    for i, items in enumerate(per_root):
        for n, p in items:
            real = os.path.realpath(p)
            if real not in keep or (os.path.islink(keep[real][1]) and not os.path.islink(p)):
                keep[real] = (i, p)
    kept = set(keep.values())
    per_root = [[(n, p) for n, p in items if (i, p) in kept] for i, items in enumerate(per_root)]
    count: dict[str, int] = {}
    for items in per_root:
        for n, _ in items:
            count[n] = count.get(n, 0) + 1
    work = []
    for i, items in enumerate(per_root):
        for n, p in items:
            name = f"{i}-{n}" if count[n] > 1 else n
            work.append(Repo("w:" + name, name, "w", p, ""))
    work.sort(key=lambda r: r.name)
    return out + work


def find(key: str, merge_repos: dict, roots: list[str]) -> Repo | None:
    """키가 `scan` 결과에 정확히 있으면 그 행, 아니면 None."""
    if not isinstance(key, str):
        return None
    for r in scan(merge_repos, roots):
        if r.key == key:
            return r
    return None


def configured() -> tuple[dict, list[str]]:
    """실제 설정 — `config.MERGE_REPOS` 를 `{키: {"path", "base"}}` 로, 사이트 설정의 roots 를. 둘 다 `~` 를 편다."""
    import config
    import sitecfg
    merge = {}
    for k, spec in config.MERGE_REPOS.items():
        spec = spec or {}
        path = spec.get("path")
        merge[k] = {"path": os.path.expanduser(path) if isinstance(path, str) else path, "base": spec.get("base", "")}
    roots = sitecfg.section("gitbench").get("roots", [])
    if not isinstance(roots, list):
        roots = []
    return merge, [os.path.expanduser(r) for r in roots if isinstance(r, str) and r]
