"""글 속 파일 경로 → 관제소 읽기 화면 주소(이슈 #1638) — 사람이 읽는 기록 자리의 경로를 새 창 링크로.

이슈 본문·기록·결정·알림에 적힌 경로를 복사해 다른 곳에 붙여 찾아가던 수고를 던다. 후보를 찾는 것은
`ui.esc_links(…, path_href)`·`ui.link_html` 이고(순수 계층이라 실재를 모른다), 이 모듈은 후보 하나가 **실제로 있는**
관제소 읽기 화면을 가리키는지 정한다. 행선지는 이 순서로 처음 맞는 것이다.

1. 살아 있는 워크트리 안 경로 — 그 워크트리 브랜치의 `/code`(작업 트리 모드라 미커밋 새 파일도 선다). 워크트리·브랜치는
   `livediff.worktrees()`·`codeview._branch_map` 허용목록에서만 얻는다(슬러그로 지어내지 않는다). 보이는 파일은
   `git ls-files --cached --others --exclude-standard` — `.gitignore` 된 파일은 `/code` 가 안 열므로 링크도 없다.
2. 등록 저장소 경로(절대, 또는 상대) — 그 저장소 base 판의 `ls-tree` 에 있으면 `blob`, 그 아래 파일이 있는 폴더면 `tree`.
   상대 경로는 **정확히 한 저장소**에만 있을 때만 링크한다. 어느 base 판에도 없는 상대 경로는 살아 있는 워크트리
   **정확히 하나**에만 있을 때 그 브랜치의 `/code` 로 보낸다(이슈 #1664 — 머지 전 문서 경로). 저장소 뿌리 기준으로
   적힌 `.worktrees/<이름>/…` 처럼 살아 있는 워크트리 안을 가리키는 경로도 그 브랜치로 보낸다(이슈 #1729). 루트 기준으로도,
   워크트리에서도 맞는 것이 없으면 base 판에서 **그 꼴로 끝나는** 파일·폴더(조각 경계, 두 조각 이상)가 정확히 하나일
   때 그것으로 보낸다(이슈 #1723 — `appplatform/…/Wem.java:45`·`config/Demo/…` 처럼 공통 머리를 줄여 적은 경로).
3. 허용 자리(`fileview.places()`) 아래 정규 파일 — `fileview.resolve` 가 200 일 때만 `/f/<자리>/<경로>`(비밀 그물 포함).

「/」 없는 파일 이름(`DeviceStateLogic.java:92-106`, 이슈 #1643)은 줄 번호가 붙은 것만 후보로 오고, 등록 저장소 base 판
전체에서 그 이름의 파일이 정확히 하나일 때만 그 `blob#L<줄>` 이다.

없는 곳으로 보내는 링크는 없느니만 못하다 — 맞는 행선지가 없으면 None 이고 글자로 남는다. git 오류·OSError 도 None 이다
(렌더가 서야 한다). 팀 모드는 등록 저장소(`config.code_repo`)가 없고 자리 표가 비어 자연히 링크가 없다.

한 화면이 경로 수십 개를 그려도 git 을 매번 띄우지 않게 base sha·워크트리 목록·워크트리에 물은 답을 짧은 시한(`TTL_SEC`)
으로 메모한다. base 판의 `ls-tree` 목록은 통합검색과 한 벌(`gitlog.tree_files`)이다.

**글 하나의 상한**(이슈 #20727) — 글은 이슈 로그와 API 세션의 상자로도 들어오고, 그리는 동안 콘솔의 다른 화면이 함께 기다린다. 글 하나를
그리는 동안(`one_text`) 같은 후보는 한 번만 풀고 저장소·자리 표도 한 번만 읽는다. base 판의 목록에 없어 디스크를 봐야 하는 서로 다른 후보는
`DISK_MAX` 개까지만 풀고, 그 뒤는 글자로 둔다(base 판에 있는 경로는 끝까지 링크가 선다). 워크트리의 git 에 묻는 것도 `ASK_MAX` 번까지다.

**순환 import**: `codeview` 가 `mdrender` 를 싣고 `mdrender` 가 이 모듈을 싣는다. 그래서 `codeview`·`fileview`·`livediff`·
`gitlog` 는 함수 안에서 늦게 싣는다.
"""
import concurrent.futures
import contextlib
import functools
import os
import threading
import time
import urllib.parse

import config
import ui

TTL_SEC = 30
DISK_MAX = 700             # 글 하나가 디스크까지 가서 찾는 서로 다른 후보 수 — 안전 막이라 설정으로 빼지 않는다
ASK_MAX = 30               # 글 하나가 워크트리의 git 에 묻고 기다리는 횟수(한 번에 3~10ms, 나란히 묻는 여덟은 한 번으로 센다) — 이것도 안전 막이
ASK_WORKERS = 8            # 경로 하나가 여러 워크트리에 있으면 나란히 묻는다
PATH_MAX = 4096            # 리눅스가 받는 경로 길이 — 더 긴 것은 있을 수 없고, 푸는 데 조각 수의 제곱이 든다
_MEMO = {}                 # 열쇠 → (만료 monotonic, 값) — base sha·워크트리 목록·워크트리에 물은 답
_NAMES = {}                # 저장소 자리 → (그 파일 집합, {파일 이름: [경로]}) — 맨 이름 풀기(이슈 #1643)
_DIRNAMES = {}             # 저장소 자리 → (그 폴더 집합, {폴더 이름: [경로]}) — 접미사 풀기(이슈 #1723)
_SETS = {}                 # 저장소 자리 → (sha, (파일 집합, 폴더 집합) 또는 None) — 저장소마다 최근 판 하나
_LOCK = threading.Lock()
_TEXT = threading.local()  # .now — 지금 그리는 글 하나의 메모 {열쇠: 값}(`one_text` 안에서만 있다)


def clear():
    """메모를 비운다 — 시험이 저장소를 바꾼 뒤 부른다."""
    with _LOCK:
        _MEMO.clear()
        _SETS.clear()
        _NAMES.clear()
        _DIRNAMES.clear()


@contextlib.contextmanager
def one_text():
    """이 안에서 푸는 후보들이 글 하나의 것이다 — 메모와 상한을 나눠 쓴다. 글 하나를 여러 조각으로 나눠 그리는 쪽(`mdrender.md_html`,
    결정 카드)이 겉에 두른다(데코레이터로도 쓴다). 겹치면 바깥 것을 그대로 쓴다."""
    if getattr(_TEXT, "now", None) is not None:
        yield
        return
    _TEXT.now = {}
    try:
        yield
    finally:
        _TEXT.now = None


def _in_text(key, load):
    """글 하나 안에서 한 번만 부른다. `one_text` 밖이면 그냥 부른다."""
    now = getattr(_TEXT, "now", None)
    if now is None:
        return load()
    if key not in now:
        now[key] = load()
    return now[key]


class _Spent(Exception):
    """글 하나의 몫을 다 썼다 — 이 후보는 글자로 둔다(`_resolve_within` 이 받는다). 덜 본 채로 「하나뿐」이라 정하지 않게 값 대신 던진다."""


def _spend(what, cap, n=1):
    """글 하나의 몫 `what` 을 `n` 만큼 쓴다. 합이 상한 `cap` 을 넘으면 `_Spent`. `one_text` 밖이면 세지 않는다."""
    now = getattr(_TEXT, "now", None)
    if now is None:
        return
    now[what] = used = now.get(what, 0) + n
    if used > cap:
        raise _Spent(what)


@one_text()
def esc(v):
    """`ui.esc` 대신 — 맨 URL 과 실재하는 경로를 새 창 링크로 감싼 글."""
    return ui.esc_links(v, path_href)


@one_text()
def html(escaped):
    """이미 이스케이프된 HTML(md 렌더 결과 등)의 글 조각에 같은 링크를 건다(`ui.link_html`)."""
    return ui.link_html(escaped, path_href)


def path_href(path, line=None):
    """경로 후보 → 관제소 읽기 화면 주소(접두 `ui.base()` 붙임) 또는 None. `line` 은 파일일 때만 `#L<n>` 으로 싣는다."""
    url = path_url(path, line)
    return None if url is None else ui.base() + url


def path_url(path, line=None):
    """`path_href` 와 같되 접두를 붙이지 않은 콘솔 안 경로 — 접두를 붙이는 쪽이 따로 있는 자리용(문서 화면 상대 링크,
    `mdrender.md_html(links=…)`, 이슈 #20234)."""
    try:
        got = _in_text(("path", path, bool(line)), lambda: _resolve_within(path, line))
    except Exception:  # noqa: BLE001 — 링크 판정 실패로 화면이 죽으면 안 된다(git·OSError·그 밖)
        return None
    if got is None:
        return None
    url, is_file = got
    if line and is_file:
        url += f"#L{int(line)}"
    return url


# ── 판정 ──────────────────────────────────────────────────────────────────

def _resolve_within(path, line):
    """`_resolve` — 글 하나의 몫이 다해 못 푼 것도 None 이라 같은 후보를 다시 묻지 않는다."""
    try:
        return _resolve(path, line)
    except _Spent:
        return None


def _resolve(path, line=None):
    raw = "" if path is None else str(path)
    if line and raw and "/" not in raw and raw not in (".", ".."):
        return _bare(raw)
    if raw.startswith("./"):
        # 맨 앞 `./` 하나만 뗀다(이슈 #1641, `./bin/esq-test`) — 남은 `.`·`..` 조각은 아래가 거절한다. 떼고 남은 것은
        # 상대 경로로만 푼다(`./~/x`·`.//etc` 를 집·절대 경로로 읽지 않는다).
        raw = raw[2:]
        if raw.startswith(("/", "~")):
            return None
    if not raw or "\0" in raw or len(raw) > PATH_MAX:
        return None
    parts = [p for p in raw.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        return None
    if raw.startswith("~/"):
        absp = os.path.expanduser(raw)
        if absp.startswith("~"):
            return None
    elif raw.startswith("/"):
        absp = raw
    else:
        return _relative("/".join(parts), raw.endswith("/"))
    return _absolute(os.path.normpath(absp))


def _relative(rel, trail):
    hits = []
    for key, rpath, base in _repos():
        sets = _base_sets(rpath, base)
        if sets is None:
            continue
        files, dirs = sets
        if not trail and rel in files:
            hits.append((key, base, "blob"))
        elif rel in dirs:
            hits.append((key, base, "tree"))
    if not hits:
        _spend("disk", DISK_MAX)
        hits = _relative_wt(rel, trail)
        if not hits:
            return _root_wt(rel, trail) or _suffix(rel, trail)
    if len(hits) != 1:
        return None
    key, ref, action = hits[0]
    return _code_url(key, ref, action, rel), action == "blob"


def _relative_wt(rel, trail):
    """base 판 어디에도 없는 상대 경로 — 그 경로가 있는 살아 있는 워크트리 [(키, 브랜치, blob|tree)](이슈 #1664).
    하나뿐일 때만 부르는 쪽이 링크한다. 둘이 보이면 거기서 멈춘다(더 셀 일이 없다). 결정·기록은 머지 전 워크트리에서 쓴
    문서 경로를 상대로 적는다. 첫 조각이 뿌리에 있는 워크트리만 stat 한 번으로 거르고(`_wt_tops`), 디스크에 있는 워크트리에만
    git 을 묻는다(`.gitignore` 된 것은 `/code` 가 못 여니 뺀다). 여덟씩 나란히 묻는다 — 무시된 폴더(`build/…`)는 모든 워크트리에
    있어 끝까지 물어야 한다."""
    hits = []
    there = [w for w in _wt_tops().get(rel.split("/", 1)[0], ()) if os.path.exists(f"{w[0]}/{rel}")]
    for i in range(0, len(there), ASK_WORKERS):
        batch = there[i:i + ASK_WORKERS]
        for (wpath, _wreal, key, branch), sets in zip(batch, _wt_ask([w[0] for w in batch], rel)):
            if sets is None:
                continue
            absp = f"{wpath}/{rel}"
            files, dirs = sets
            if not trail and rel in files and os.path.isfile(absp):
                hits.append((key, branch, "blob"))
            elif rel in dirs and os.path.isdir(absp):
                hits.append((key, branch, "tree"))
            if len(hits) > 1:
                return hits
    return hits


def _root_wt(rel, trail):
    """등록 저장소 뿌리 기준으로 적힌 경로가 살아 있는 워크트리 안을 가리킬 때 (주소, 파일인가) — 또는 None(이슈 #1729).
    맞는 것이 정확히 하나일 때만 링크한다.
    기록은 `.worktrees/<이름>/docs/…` 처럼 본 체크아웃 뿌리에서 본 꼴로 워크트리 파일을 적는다. 그 자리는 `.gitignore`
    라 base 판에 없고, `_relative_wt` 는 워크트리 **안** 상대 경로만 보니 둘 다 못 찾던 구멍이다. 뿌리마다 stat 한 번이고,
    워크트리 판정은 절대 경로 갈래와 같은 허용목록(`_worktrees`)·`ls-files` 답을 쓴다."""
    hits = []
    for _key, rpath, _base in _repos():
        absp = os.path.normpath(os.path.join(rpath, rel))
        if not os.path.exists(absp):
            continue
        real = os.path.realpath(absp)
        for wpath, wreal, key, branch in _worktrees():
            inner = _rel_under(absp, real, (wpath, wreal))
            if not inner:
                continue
            sets = _wt_ask([wpath], inner)[0]
            if sets is not None:
                files, dirs = sets
                if not trail and inner in files and os.path.isfile(absp):
                    hits.append((key, branch, "blob", inner))
                elif inner in dirs and os.path.isdir(absp):
                    hits.append((key, branch, "tree", inner))
            break                      # 깊은 워크트리 먼저 — 가장 안쪽이 답이다
    if len(hits) != 1:
        return None
    key, branch, action, inner = hits[0]
    return _code_url(key, branch, action, inner), action == "blob"


def _suffix(rel, trail):
    """루트 기준으로는 어디에도 없는 상대 경로 — 등록 저장소 base 판에서 `…/<rel>` 로 끝나는 파일·폴더가 **정확히
    하나**면 그것(이슈 #1723). 문서는 공통 머리(`webapp-manager/src/main/java/com/inswave/`)를 줄여 적는다. 맨 이름은
    줄 번호가 붙어야 찾는데(#1643) 그보다 정보가 많은 꼴을 못 찾던 구멍이다. 한 조각(`webtop/`)은 맨 이름과 같아 보지
    않는다. 마지막 조각의 이름 색인에서 후보를 고르니 저장소 전체를 훑지 않는다."""
    if "/" not in rel:
        return None
    leaf, tail = rel.rsplit("/", 1)[-1], "/" + rel
    hits = []
    for key, rpath, base in _repos():
        sets = _base_sets(rpath, base)
        if sets is None:
            continue
        files, dirs = sets
        if not trail:
            hits.extend((key, base, "blob", p) for p in _names(rpath, files).get(leaf, ()) if p.endswith(tail))
        hits.extend((key, base, "tree", p) for p in _dirnames(rpath, dirs).get(leaf, ()) if p.endswith(tail))
        if len(hits) > 1:
            return None
    if len(hits) != 1:
        return None
    key, base, action, path = hits[0]
    return _code_url(key, base, action, path), action == "blob"


def _bare(name):
    """「/」 없는 파일 이름(줄 번호가 붙은 것, 이슈 #1643) — 등록 저장소 base 판 전체에서 그 이름의 파일이 **정확히
    하나**일 때만 그 `blob`. 둘 이상이면 어느 것인지 모르니 None(글자로 둔다)."""
    hits = []
    for key, rpath, base in _repos():
        sets = _base_sets(rpath, base)
        if sets is None:
            continue
        hits.extend((key, base, rel) for rel in _names(rpath, sets[0]).get(name, ()))
        if len(hits) > 1:
            return None
    if len(hits) != 1:
        return None
    key, base, rel = hits[0]
    return _code_url(key, base, "blob", rel), True


def _names(path, files):
    """파일 집합 → {파일 이름: (경로, …)}. 그 저장소의 base 파일 집합이 바뀔 때만 다시 만든다(`_SETS` 와 같은 수명)."""
    hit = _NAMES.get(path)
    if hit is not None and hit[0] is files:
        return hit[1]
    out = {}
    for f in files:
        out.setdefault(f.rsplit("/", 1)[-1], []).append(f)
    with _LOCK:
        _NAMES[path] = (files, out)
    return out


def _dirnames(path, dirs):
    """폴더 집합 → {폴더 이름: (경로, …)} — `_names` 의 폴더판, 같은 수명."""
    hit = _DIRNAMES.get(path)
    if hit is not None and hit[0] is dirs:
        return hit[1]
    out = {}
    for d in dirs:
        out.setdefault(d.rsplit("/", 1)[-1], []).append(d)
    with _LOCK:
        _DIRNAMES[path] = (dirs, out)
    return out


def _absolute(absp):
    _spend("disk", DISK_MAX)
    real = os.path.realpath(absp)      # 후보 하나에 한 번 — 뿌리마다 다시 풀면 워크트리 50개에 50번이다
    pres = _in_text("wt-pre", lambda: tuple(r.rstrip("/") + "/" for w in _worktrees() for r in w[:2]))
    inside = (absp + "/").startswith(pres) or (real + "/").startswith(pres)      # 아니면 워크트리마다 물을 것이 없다
    for wpath, wreal, key, branch in _worktrees() if inside else ():
        rel = _rel_under(absp, real, (wpath, wreal))
        if not rel:
            continue
        sets = _wt_ask([wpath], rel)[0] if os.path.exists(absp) else None       # 없는 파일이면 묻지 않는다
        if sets is not None:
            files, dirs = sets
            if rel in files and os.path.isfile(absp):
                return _code_url(key, branch, "blob", rel), True
            if rel in dirs and os.path.isdir(absp):
                return _code_url(key, branch, "tree", rel), False
        break                          # 워크트리 안인데 /code 가 못 여는 것 — 아래 갈래가 마저 본다
    for key, rpath, base in _repos():
        rel = _rel_under(absp, real, (rpath, _in_text(("real", rpath), lambda: os.path.realpath(rpath))))
        if not rel:
            continue
        sets = _base_sets(rpath, base)
        if sets is not None:
            files, dirs = sets
            if rel in files:
                return _code_url(key, base, "blob", rel), True
            if rel in dirs:
                return _code_url(key, base, "tree", rel), False
        break
    import fileview
    for name, roots in _in_text("places", lambda: [
            (name, (os.path.normpath(root), os.path.realpath(root)) if root else ())
            for name, root in sorted(fileview.places().items(), key=lambda kv: -len(kv[1]))]):
        rel = _rel_under(absp, real, roots)
        if not rel:
            continue
        status, _real = fileview.resolve(name, rel)
        if status == 200:
            return "/f/" + urllib.parse.quote(name, safe="") + "/" + urllib.parse.quote(rel), True
        break                          # 가장 깊은 자리가 거절한 것(비밀·없음)을 얕은 자리로 다시 열지 않는다
    return None


def _rel_under(absp, real, roots):
    """`absp`(실제 경로 `real`)가 뿌리 `roots`(적은 꼴, 실제 경로) 아래면 그 상대 경로(뿌리 자체는 빈 글), 아니면 None.
    적은 꼴과 실제 경로(심링크 푼 것) 둘 다 본다. 실제 경로는 부르는 쪽이 미리 푼다(렌더당 realpath 수를 줄인다)."""
    for a in (absp, real):
        for r in roots:
            if not r:
                continue
            if a == r:
                return ""
            pre = r.rstrip("/") + "/"
            if a.startswith(pre):
                return a[len(pre):]
    return None


def _code_url(key, ref, action, rel):
    import codeview
    # `t=None` — 열어 둔 탭(`t=`)을 되싣지 않는다. 새 창으로 여는 링크라 지금 화면의 탭과 무관하다.
    return codeview.url(key, ref, action, rel, t=None)


# ── 재료(메모) ────────────────────────────────────────────────────────────

def _memo(key, load):
    now = time.monotonic()
    hit = _MEMO.get(key)
    if hit is not None and hit[0] > now:
        return hit[1]
    val = load()
    with _LOCK:
        # 쓸 때 시한 지난 것을 걷는다 — 머지돼 사라진 워크트리에 물은 답은 같은 열쇠로 다시
        # 묻지 않아 덮어써지지도 않는다. 안 걷으면 콘솔 재시작까지 쌓인다(#1638 리뷰).
        for k in [k for k, (exp, _v) in _MEMO.items() if exp <= now]:
            del _MEMO[k]
        _MEMO[key] = (now + TTL_SEC, val)
    return val


def _repos():
    """[(키, 자리, base)] — 등록 저장소 가운데 자리가 디스크에 있는 것, 깊은 자리 먼저(안긴 저장소가 이긴다). 명세를 통째로 베껴 오는
    일이라 글 하나에 한 번만 읽는다(이슈 #20727 — 후보마다 읽던 것이 링크 찾는 시간의 절반을 넘었다)."""
    return _in_text("repos", _load_repos)


def _load_repos():
    out = []
    for key in list(config.MERGE_REPOS):
        spec = config.code_repo(key)
        if not spec:
            continue
        path, base = spec.get("path") or "", spec.get("base") or ""
        if path and base and os.path.isdir(path):
            out.append((key, os.path.normpath(path), base))
    return sorted(out, key=lambda r: -len(r[1]))


def _base_sets(path, base):
    """`_base_sets_now` 를 글 하나에 한 번만 — 후보마다 저장소 수만큼 부르는 자리다."""
    return _in_text(("base", path, base), lambda: _base_sets_now(path, base))


def _base_sets_now(path, base):
    """base 판의 (파일 집합, 폴더 집합) 또는 None. sha 해석은 `TTL_SEC` 메모, 목록은 sha 가 바뀔 때만 다시 뜬다."""
    import gitlog

    def sha():
        try:
            return gitlog.resolve(path, base)
        except (gitlog.NotFound, gitlog.GitError, OSError):
            return None
    s = _memo(("sha", path, base), sha)
    if s is None:
        return None
    hit = _SETS.get(path)
    if hit is not None and hit[0] == s:
        return hit[1]
    files = gitlog.tree_files(path, s)
    if files is None:
        return None                    # 실패는 쥐지 않는다 — base 가 몇 시간 안 움직이면 그동안 링크가 0이 된다
    sets = (frozenset(files), _dirs(files))
    with _LOCK:
        _SETS[path] = (s, sets)
    return sets


def _dirs(files):
    """파일 경로들의 조상 폴더 전부."""
    out = set()
    for f in files:
        i = f.rfind("/")
        while i > 0:
            d = f[:i]
            if d in out:
                break                  # 그 위 조상은 이미 들어 있다
            out.add(d)
            i = f.rfind("/", 0, i)
    return frozenset(out)


def _wt_tops():
    """{뿌리에 있는 이름: (그 이름이 있는 워크트리, …)} — 상대 경로의 첫 조각이 없는 워크트리에는 stat 을 하지 않는다(이슈 #20727). 뿌리를
    못 읽는 워크트리는 빠진다(그 안의 `ls-files` 도 안 선다)."""
    def load():
        out = {}
        for w in wts:
            try:
                names = os.listdir(w[0])
            except OSError:
                continue
            for n in names:
                if n != ".git":        # `ls-files` 에 안 나온다 — 모든 워크트리의 목록을 뜨게 하지 않는다
                    out.setdefault(n, []).append(w)
        return out
    wts = _worktrees()
    return _in_text("tops", lambda: _memo(("tops", wts), load))


def _worktrees():
    """`_worktrees_now` 를 글 하나에 한 번만 — 메모가 살아 있어도 열쇠를 짓는 데 저장소 표를 읽는다."""
    return _in_text("wts", _worktrees_now)


def _worktrees_now():
    """[(워크트리 자리, 그 실제 경로, 저장소 키, 브랜치)] — 본 체크아웃은 빼고(2 갈래 몫), 깊은 자리 먼저.
    허용목록이 비면 git 0회. 목록을 못 읽으면 빈 목록을 같은 시한으로 쥔다 — 후보마다 `git worktree list` 를 다시 띄우지 않게."""
    repos = tuple(config.CODE_OPEN_REPOS)
    if not repos:
        return ()
    specs = _repos()

    def load():
        try:
            return _load_worktrees(specs)
        except Exception:  # noqa: BLE001 — 워크트리 갈래만 빠지고 저장소·자리 갈래는 선다
            return ()
    return _memo(("wts", repos, tuple(specs)), load)


def _load_worktrees(specs):
    import codeview
    import livediff
    real_of = functools.lru_cache(maxsize=None)(os.path.realpath)     # 같은 자리를 되풀이해 풀지 않는다 — 이 한 번 안에서만 쥔다
    by_root = {real_of(p): (k, p) for k, p, _b in specs}
    held = {}                          # 저장소 자리 → {워크트리 실제 경로: [브랜치]} — 저장소마다 한 번만 뒤집는다(이슈 #20668)
    rows = []
    for wt in livediff.worktrees().values():
        real = real_of(wt.path)
        owner = by_root.get(real_of(wt.repo))
        if owner is None or real == real_of(owner[1]):
            continue
        key, spec_path = owner
        if spec_path not in held:
            at = held[spec_path] = {}
            for name, paths in codeview._branch_map(spec_path).items():
                if len(paths) == 1:
                    at.setdefault(real_of(paths[0]), []).append(name)
        names = held[spec_path].get(real, ())
        if len(names) == 1:            # detached·같은 브랜치 둘은 `/code` 작업 트리 모드가 안 선다
            rows.append((os.path.normpath(wt.path), real, key, names[0]))
    return tuple(sorted(rows, key=lambda r: -len(r[0])))


def _scope(rel):
    """워크트리에 `rel` 을 물을 범위 — (경로, base 판에 있는 폴더인가). `rel` 을 품은 폴더 가운데 어느 base 판에도 없는 가장 얕은 것이고
    (`build`·`webapp-manager/build` 처럼 대개 무시된 폴더라, 그 아래 경로가 여럿이어도 한 번만 묻는다), 없으면 `rel` 자신이다."""
    known = [sets[1] for sets in (_base_sets(rpath, base) for _key, rpath, base in _repos()) if sets]
    parts = rel.split("/")
    for i in range(1, len(parts)):
        at = "/".join(parts[:i])
        if not any(at in dirs for dirs in known):
            return at, False
    return rel, any(rel in dirs for dirs in known)


def _wt_sets(wt_path, at, old_dir=False):
    """워크트리에서 `/code` 가 여는 파일(추적 + 무시 안 된 미추적)과 그 폴더 가운데 `at` 과 그 아래 것 — 또는 None(git 실패).
    저장소 전체를 뜨면 큰 저장소에서 100ms 인데 이렇게 물으면 몇 ms 다(이슈 #20727). `old_dir`(base 판에 있는 폴더)은 큰 폴더일 수 있고
    그 아래를 볼 일이 없어, 추적하는 파일이 있으면 폴더가 선다는 것만 답한다."""
    def load():
        import gitlog
        spec = ("-z", "--", ":(literal)" + at)
        try:
            if old_dir and gitlog._git(wt_path, "ls-files", "--cached", *spec).startswith(at + "/"):
                return frozenset(), frozenset((at,))
            raw = gitlog._git(wt_path, "ls-files", "--cached", "--others", "--exclude-standard", *spec)
        except (gitlog.GitError, OSError):
            return None
        files = [p for p in raw.split("\0") if p]
        return frozenset(files), _dirs(files)
    return _memo(("wtfiles", wt_path, at), load)


def _wt_ask(paths, rel):
    """워크트리마다 `rel` 을 판정할 `_wt_sets` — `paths` 와 같은 순서. 메모에 없는 것은 나란히 묻고, 그 한 번을 글 하나의 몫(`ASK_MAX`)에
    센다. 몫을 넘기면 `_Spent`."""
    at, old_dir = _scope(rel)
    now = time.monotonic()
    cold = [p for p in paths if (hit := _MEMO.get(("wtfiles", p, at))) is None or hit[0] <= now]
    if cold:
        _spend("ask", ASK_MAX)
    if len(cold) > 1:
        with concurrent.futures.ThreadPoolExecutor(ASK_WORKERS) as pool:
            list(pool.map(lambda p: _wt_sets(p, at, old_dir), cold))
    return [_wt_sets(p, at, old_dir) for p in paths]
