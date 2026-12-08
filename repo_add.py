"""repo_add — 저장소 더하기·폴더 묶기·다시 켜기·끄기의 서버 몫(이슈 #20028 판 3): 폴더를 찾고, 더하면 사람 없이 돌 일을 미리
보이고, 사람이 확인한 그대로 쓴다. 그리지 않는다 — 화면은 이 모듈의 사전을 옮긴다.

걸음은 셋이다. `find`·`look` 이 폴더가 되는지 안 되면 왜인지 말하고(8.3절 표), `preview` 가 원격에서 한 번 받은 뒤 확인 화면의 재료를
내고, `commit` 이 쓴다. 끄기는 `off_facts` 와 `turn_off` 다. 결정 번호와 8.n절은
`specs/2026-12-07-repos-screen-mockups/decisions.md` 다.

불변식:
- 등록은 선언 속 명령이 사람 없이 돌기 시작하는 자리다. 폼에서 믿는 것은 폴더 경로와 키뿐이고 GitHub 주소, 기본 브랜치, 선언은 쓰기
  직전에 그 폴더에서 다시 읽는다. 다시 읽은 것의 `seal`(실제 경로·GitHub·브랜치·선언 원문의 해시)이 사람이 본 것과 다르면 아무것도
  쓰지 않는다(결정 53). 커밋만 다르고 선언 글이 같으면 같은 것이다. 적는 선언도 그 해시를 낸 글이다 — 또 읽지 않는다.
- 무엇이 도는지, 무엇이 남는지는 여기서 정하지 않는다. 마친 모습의 등록 짝을 지어 `repo_state.judge` 에 묻는다(결정 5).
- 느린 일(git, 원격)은 모두 트랜잭션 밖이다. 쓰기는 `BEGIN IMMEDIATE` 하나이고 겹침 검사를 그 안에서 다시 한다. `find`·`look`·`preview`
  는 등록부에 쓰지 않는다.
- 표는 `repos` 의 함수로만 쓴다. 특정 저장소 키나 개인 경로를 적지 않는다(새 핵심 파일 그물).
"""
import hashlib
import os
import re
import stat
import sys

import config
import fetchstate
import merge_queue
import repo_state
import repos
import tracker

_EXECUTOR = "local"
_USUAL = ("main", "master", "develop")             # `origin/HEAD` 가 없을 때 찾아보는 기본 브랜치(결정 50)
KEY_TEXT = "키는 영문이나 숫자로 시작하고 영문, 숫자, 하이픈으로 2~32자다"
AGREE_TEXT = "사람 없이 도는 일을 보고 확인 칸을 켜야 한다"
OFF_AGREE_TEXT = "전체 기본 저장소다. 안 고른 이슈와 배치 세션이 어떻게 되는지 확인해야 끈다"
NO_BASE = "기본 브랜치를 모른다. PC 에서 git remote set-head origin -a 를 한 번 실행한다"
OUT_OF_HOME = "내 홈 폴더 안의 폴더만 더한다"
NO_FOLDER = "그 폴더가 없다"
MOVED = "그새 선언이 바뀌었다"
MOVED_ROW = "그새 등록이 바뀌었다"
NO_ORIGIN = "origin 원격이 없다"
ODD_ORIGIN = "origin 주소의 꼴을 모른다"


class Refused(ValueError):
    """못 한다 — 글이 곧 화면의 까닭이다. `raw` 는 선언 검사 원문(없으면 빈 글, 화면이 접어 둔다)."""

    def __init__(self, why, raw=""):
        super().__init__(why)
        self.raw = raw


class _Unread(Refused):
    """부분 복제라 선언의 내용이 아직 이 PC 에 없다 — 고를 수는 있고, 읽는 것은 원격에 가도 되는 `preview` 다."""

    def __init__(self, base):
        super().__init__(f"{repos.NOT_HERE}. 다시 읽는다")
        self.base = base


class _RowMoved(Exception):
    """미리 본 뒤 그 저장소의 등록 행이 바뀌었다."""


# ------------------------------------------------------------------ 등록부 한 벌

class _Reg:
    """등록부를 한 번 읽은 것. `own` 은 묶거나 켜거나 끌 저장소의 `(등록 행, 실행기 행)` 이고 더하기면 `(None, None)` 이다."""

    def __init__(self, conn, own=None):
        self.pairs = repos.pairs(conn, _EXECUTOR)
        self.names = repos.display_names([(row, repos.declared_label(er)) for row, er in self.pairs])
        self.keys = [row["key"] for row, _er in self.pairs]
        self.bound = {_real(er["local_path"]): row["key"] for row, er in self.pairs if er and er["local_path"].strip()}
        self.own = next((p for p in self.pairs if p[0]["key"] == own), (None, None))
        if own is not None and self.own[0] is None:
            raise Refused(f"등록되지 않은 저장소: {own}")

    def with_own(self, after):
        """제 자리의 짝을 `after` 로 바꾼 등록 전부 — 더하기면 끝에 붙인다."""
        row = self.own[0]
        return self.pairs + [after] if row is None else [after if p[0] is row else p for p in self.pairs]

    def check_folder(self, real):
        if real in self.bound:
            raise Refused(f"이미 {repo_state.josa(self.names[self.bound[real]], '으로', '로')} 등록돼 있다")

    def check_github(self, github):
        """더할 때는 등록된 어느 저장소와도 달라야 하고, 묶을 때는 그 저장소와 같아야 한다. 대소문자는 안 가린다.
        `github` 는 `repos.origin_id` 의 정체성이다 — GitHub 가 아니어도 같은 잣대다(이슈 #20089)."""
        row = self.own[0]
        if row is None:
            same = next((r["key"] for r, _er in self.pairs if _gh(r) == github.lower()), "")
            if same:
                raise Refused(f"이미 등록된 {self.names[same]}의 다른 폴더다")
        elif not _gh(row):
            raise Refused("이 저장소에 등록된 GitHub 주소가 없어 맞는 폴더인지 모른다")
        elif _gh(row) != github.lower():
            word = "GitHub 주소" if repos.is_github(row["github"]) else "origin 주소"
            raise Refused(f"이 저장소의 {word}({row['github']})와 다르다")


def _gh(row):
    return (row["github"] or "").strip().lower()


def _real(path):
    return os.path.realpath(os.path.expanduser(path.strip()))


def _in_home(real):
    return real.startswith(_real("~").rstrip("/") + "/")


def _shown(real):
    """홈은 `~` 로 — 그대로 다시 `path` 로 받을 수 있는 글이다."""
    return "~" + real[len(_real("~")):] if _in_home(real) else real


# ------------------------------------------------------------------ 폴더 하나 보기(8.3절)

def _folder(reg, typed, got):
    """적은 경로 → 저장소 뿌리의 실제 경로. `got` 의 `dir`·`path`·`github` 를 아는 만큼 채운다. 안 되면 `Refused`."""
    if not typed:
        raise Refused("경로를 적는다")
    if not typed.startswith(("~", "/")):
        raise Refused("~ 나 / 로 시작하는 경로를 적는다")
    full = os.path.expanduser(typed)
    if not full.startswith("/") or "\0" in full:            # 모르는 사용자의 `~이름` 은 안 풀린다
        raise Refused(NO_FOLDER)
    real = os.path.realpath(full)
    if not _in_home(real):
        raise Refused(OUT_OF_HOME)
    try:
        isdir, readable = stat.S_ISDIR(os.stat(real).st_mode), os.access(real, os.R_OK | os.X_OK)
    except PermissionError:
        isdir, readable = True, False
    except OSError:
        isdir, readable = False, False
    if not isdir:
        raise Refused(NO_FOLDER)
    if not readable:
        raise Refused("폴더를 읽을 권한이 없다")
    rc, out, _err = repos._git(real, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir",
                               "--git-common-dir")
    lines = out.splitlines()
    if rc != 0 or len(lines) != 3:
        raise Refused("git 저장소가 아니다")
    top, git_dir, common = (os.path.realpath(x) for x in lines)
    if not _in_home(top):                                   # 홈이 통째로 git 저장소면 뿌리가 홈이다
        raise Refused(OUT_OF_HOME)
    got["dir"], got["path"] = os.path.basename(top), _shown(top)
    if git_dir != common:
        main = os.path.dirname(common) if os.path.basename(common) == ".git" else common
        raise Refused(f"작업용 사본이다. 원래 폴더 {repo_state.josa(_shown(main), '을', '를')} 고른다")
    reg.check_folder(top)
    url = _origin(top)
    if not url:
        raise Refused(NO_ORIGIN)
    got["github"] = repos.origin_id(url, top)          # GitHub 가 아니어도 된다 — 정체성은 접은 origin(이슈 #20089)
    if not got["github"]:
        raise Refused(ODD_ORIGIN)
    reg.check_github(got["github"])
    return top


def _origin(top):
    rc, url, _err = repos._git(top, "remote", "get-url", "origin")
    return url.strip() if rc == 0 else ""


def _default_branch(top):
    """받아 둔 것으로 아는 기본 브랜치(결정 50) — 모르면 빈 글."""
    rc, out, _err = repos._git(top, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    head = out.strip().removeprefix("refs/remotes/origin/")
    if rc == 0 and repos._BASE_RE.match(head) and repos._base_sha(top, head, offline=True)[0]:
        return head
    _rc, out, _err = repos._git(top, "for-each-ref", "--format=%(refname:lstrip=3)",
                                *(f"refs/remotes/origin/{b}" for b in _USUAL))
    there = [b for b in out.split() if b in _USUAL]
    return there[0] if len(there) == 1 else ""


def _declared_base(text):
    tbl = (repos.loose_manifest(text) or {}).get("repo")
    base = tbl.get("base") if isinstance(tbl, dict) else ""
    return base if isinstance(base, str) else ""


def _declared(top, row, offline=True):
    """그 폴더의 선언 `(기본 브랜치, 커밋, 원문, 없음 글)` — 로컬 `origin/<브랜치>` 에서 읽어 검증한다. 브랜치는 등록된 것이 있으면
    (`row`) 그것, 없으면 기본 브랜치다. 선언이 다른 브랜치를 적었으면 그 브랜치의 선언도 저라고 할 때만 그쪽을 쓴다(결정 50).
    `offline` 이면 원격에 안 가고, 내용이 없으면 `_Unread` 다. 선언 파일이 아예 없으면 거절하지 않는다 — 게이트 없이 도는
    저장소다(이슈 #20089 작업 5). 그때 원문은 빈 글이고 넷째 값이 `repos.ABSENT` 머리 글이다(아니면 빈 글)."""
    base = row["base"] if row else ""
    where = row["manifest_path"] if row else repos.DEFAULT_MANIFEST
    if base:
        sha, text, err = repos.read_manifest(top, base, where, offline=offline)
    else:
        base = _default_branch(top)
        if not base:
            raise Refused(NO_BASE)
        sha, text, err = repos.read_manifest(top, base, where, offline=offline)
        want = "" if err else _declared_base(text)
        if want and want != base:
            if repos._BASE_RE.match(want):
                sha, text, err = repos.read_manifest(top, want, where, offline=offline)
            if err == repos.NOT_HERE:
                raise _Unread(want)
            if err or not repos._BASE_RE.match(want) or _declared_base(text) != want:
                raise Refused(f"기본 브랜치가 GitHub 는 {base}, 선언은 {want} 이다")
            base = want
    if err == repos.NOT_HERE:
        raise _Unread(base)
    if repos.manifest_absent({"local_path": top, "manifest_error": err}):
        return base, sha, "", err
    if not err:
        _m, err = repos.validate_manifest(text, base=base)
    if err:
        raise Refused(repos.human_error(err), err)
    return base, sha, text, ""


def _look(reg, path):
    typed = (path or "").strip()
    got = {"dir": typed, "path": typed, "github": "", "base": "", "ok": False, "why": "", "raw": ""}
    try:
        got["base"] = _declared(_folder(reg, typed, got), reg.own[0])[0]
        got["ok"] = True
    except _Unread as e:
        got["base"], got["ok"] = e.base, True
    except Refused as e:
        got["why"], got["raw"] = str(e), e.raw
    return got


def look(conn, path, bind=""):
    """경로 하나를 본다 → `{dir, path, github, base, ok, why, raw}`. 원격에 안 간다.

    `dir` 폴더 이름(저장소 뿌리를 못 찾았으면 적은 글), `path` 뿌리의 경로(홈은 `~`, 그대로 `preview` 에 넘긴다), `github` 주소의
    대소문자 그대로(모르면 빈 글). `ok` 가 거짓이면 `why` 가 화면 글이고 `raw` 는 선언 검사 원문이다. `bind` 는 묶을 저장소 키다 —
    모르는 키면 `Refused`."""
    return _look(_Reg(conn, bind or None), path)


def _parents(reg):
    """묶인 폴더들의 부모(결정 49) — 홈 안의 것만이다. 홈과 `/` 가 그래서 빠지고, 홈 밖은 어차피 못 더한다. 사라진 폴더의 부모도
    든다: 옮긴 폴더가 그 옆에 있기 쉽다."""
    return sorted(p for p in {os.path.dirname(real) for real in reg.bound} if _in_home(p) and os.path.isdir(p))


def parents(conn):
    """폴더를 찾아보는 자리들(홈은 `~`) — 비면 화면은 경로 칸만 낸다."""
    return [_shown(p) for p in _parents(_Reg(conn))]


def _git_dirs(parent):
    """`parent` 바로 아래의 git 폴더들 — 숨은 폴더, 심볼릭 링크, 워크트리(`.git` 이 파일), 글자로 못 옮기는 이름은 뺀다."""
    try:
        with os.scandir(parent) as it:
            return [e.path for e in it if not e.name.startswith(".") and e.is_dir(follow_symlinks=False)
                    and e.name.encode("utf-8", "replace").decode() == e.name and os.path.isdir(os.path.join(e.path, ".git"))]
    except OSError:
        return []


def find(conn, bind=""):
    """`parents` 바로 아래 한 단의 git 폴더들을 `look` 꼴의 목록으로, 이름순. 이미 묶인 폴더는 건너뛴다. `bind` 를 주면 그 저장소와
    GitHub 주소가 같은 폴더만이고 모르는 키면 `Refused`. 원격에 안 간다."""
    reg, out = _Reg(conn, bind or None), []
    for d in (d for parent in _parents(reg) for d in _git_dirs(parent) if d not in reg.bound):
        try:
            got = _look(reg, _shown(d))
        except Exception as e:  # noqa: BLE001 — 폴더 하나가 목록을 못 막는다
            print(f"[repo_add] 찾기 {d}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            got = {"path": _shown(d), "github": "", "base": "", "ok": False, "why": "폴더를 못 읽었다", "raw": ""}
        got["dir"] = os.path.basename(d)
        if not bind or got["github"] and got["github"].lower() == _gh(reg.own[0]):
            out.append(got)
    return sorted(out, key=lambda g: (g["dir"].casefold(), g["path"]))


# ------------------------------------------------------------------ 키(결정 54)

def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:32].strip("-")


def suggest_key(github, keys):
    """`소유자/이름` 의 이름에서 만든 키. 겹치면 `-2`, `-3` … 이름이 한 글자면 소유자까지 쓴다(키는 두 글자부터다)."""
    key = _slug(github.rsplit("/", 1)[-1])
    key = key if len(key) > 1 else _slug(github)
    used, out, n = {k.lower() for k in keys}, key, 1
    while out in used:
        n += 1
        tail = f"-{n}"
        out = key[:32 - len(tail)].rstrip("-") + tail
    return out


def _key_refusal(key, keys):
    """새 저장소에 못 쓰는 키인 까닭, 되면 빈 글. 대소문자만 다른 키도 막는다 — 태그 거르기가 대소문자를 안 가린다."""
    if not repos.KEY_RE.match(key):
        return KEY_TEXT
    same = next((k for k in keys if k.lower() == key.lower()), "")
    return f"이미 있는 키다: {same}" if same else ""


# ------------------------------------------------------------------ 미리 보기

def _bound_folder(reg, got):
    """다시 켤 저장소에 묶인 폴더(결정 57) — 적힌 글자 그대로 돌려준다."""
    row, er = reg.own
    path = (er or {}).get("local_path") or ""
    if row["enabled"]:
        raise Refused("이미 켜져 있다")
    if not path.strip():
        raise Refused("이 PC 에 묶은 폴더가 없다")
    real = _real(path)
    got["dir"], got["path"] = os.path.basename(real), _shown(real)
    if not os.path.isdir(real):
        raise Refused("폴더가 없다")
    got["github"] = repos.origin_id(_origin(real), real) or row["github"]
    return path


def _fetch(name, real, runner):
    """원격에서 한 번 받는다(결정 52). 못 받아도 받아 둔 선언으로 보이므로 던지지 않는다 — 못 받은 것은 `fetchstate.miss` 가 안다."""
    try:
        fetchstate.fetch(name, real, runner or repos._fetch_runner(repos.CHECK_FETCH_SEC), wait=repos.CHECK_FETCH_SEC)
    except Exception as e:  # noqa: BLE001
        print(f"[repo_add] 받기 {name}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def _fixed(row, er):
    """미리 본 뒤 바뀌면 안 되는 등록 칸 — 점검이 고쳐 적는 칸(잰 시각, 선언 사본)은 뺀다. 더하기면 None."""
    return row and (row["github"], row["base"], row["manifest_path"], row["enabled"], (er or {}).get("local_path") or "")


def _plan(conn_factory, kind, path, key, *, fetch, runner=None):
    """`(미리 보기 사전, 쓸 값)` — 안 되면 사전의 `ok` 가 거짓이고 쓸 값은 None. 사전의 꼴은 `preview` 가 말한다."""
    typed, key = (path or "").strip(), (key or "").strip()
    got = {"ok": False, "why": "", "raw": "", "kind": kind, "key": key, "dir": typed, "path": typed, "github": "", "base": ""}
    try:
        if kind not in ("add", "bind", "enable"):
            raise Refused(f"모르는 동작: {kind}")
        conn = conn_factory()
        try:
            reg = _Reg(conn, None if kind == "add" else key)
        finally:
            conn.close()
        row, er = reg.own
        local = _bound_folder(reg, got) if kind == "enable" else _folder(reg, typed, got)
        real = _real(local)
        name = key if row else real                        # 아직 키가 없는 폴더는 경로가 받기 기록의 이름이다
        if fetch:
            _fetch(name, real, runner)
        miss_at, held_at = fetchstate.miss(name)
        base, sha, text, absent = _declared(real, row, offline=not fetch)
        got["base"] = base
        if row:
            new = dict(row, base=base, enabled=1)          # 꺼진 저장소를 묶을 때도 켜면 돌 일을 보인다
        else:
            hint = suggest_key(got["github"], reg.keys)
            got["key"] = key or hint
            got["key_why"] = _key_refusal(got["key"], reg.keys)
            new = {"key": hint if got["key_why"] else got["key"], "github": got["github"], "base": base, "enabled": 1,
                   "label": "" if _has_label(text) else got["github"].rsplit("/", 1)[-1]}
        after = new, dict(er or {}, local_path=local, manifest_sha="" if absent else sha, manifest_ok=0 if absent else 1,
                          manifest_text=text, manifest_error=absent, reported_at=tracker._now())
        conn = conn_factory()
        try:
            conn.execute("PRAGMA query_only=1")
            facts = repo_state.collect(conn, pairs=reg.with_own(after))
        finally:
            conn.close()
        item = facts["repos"][new["key"]]
        if item["spec"] is None:                           # 선언은 멀쩡한데 사이트 설정 덮기가 틀렸다 — 무엇이 돌지 못 보인다
            raise Refused(repos.human_error(item["why"]), repos.raw_error(item["why"]))
    except Refused as e:
        got["why"], got["raw"] = str(e), e.raw
        return got, None
    judged = repo_state.judge(new["key"], facts)
    got.update(ok=True, default=judged["default"] or not facts["default"], seal=hashlib.sha256("\0".join((real, got["github"], base, text)).encode()).hexdigest(), sha=sha,
               net=not miss_at, held_at=held_at, off=bool(row) and not row["enabled"],
               judged=judged, absent=bool(absent))
    return got, {"local": local, "real": real, "github": got["github"], "base": base, "label": new["label"],
                 "was": _fixed(row, er),
                 "measured": {"sha": "" if absent else sha, "text": text, "error": absent, "trusted": item["trusted"]}}


def _has_label(text):
    return bool(repos.declared_label({"manifest_text": text}))


def preview(conn_factory, *, kind, path="", key="", runner=None):
    """확인 화면의 재료. `kind` 는 `add`(고른 폴더 `path`, 사람이 고친 `key` 가 있으면 함께)·`bind`(`key` 저장소에 `path`)·
    `enable`(`key`)이다. 폴더가 되면 원격에서 한 번 받고(20초 상한) 읽는다. 등록부에 쓰지 않는다. 늘 있는 열쇠:

    - `ok`, 거짓이면 `why`(화면 글)·`raw`(선언 검사 원문 또는 빈 글). `kind`·`key`(더하기는 적은 키, 안 적었으면 제안한 키)
    - `dir`·`path`(홈은 `~`)·`github`·`base` — 아는 만큼. 주소와 브랜치는 지금 그 폴더의 것이다

    `ok` 일 때만:

    - `judged` 마친 모습의 판정(`repo_state.judge`) — 도는 일 `auto`, 남는 일 `fixes`, 화면 이름 `name`, 소속 `team`
    - `seal` 본 것의 해시(그대로 `commit` 에 넘긴다), `sha` 선언을 읽은 커밋(선언이 없으면 기본 브랜치 끝 커밋)
    - `absent` 선언 파일이 없어 게이트 없이 도는가(이슈 #20089 작업 5)
    - `net` 이 거짓이면 원격에 못 닿아 받아 둔 선언이고 `held_at` 이 그것을 받은 시각이다(모르면 빈 글)
    - `off` 지금 꺼진 저장소인가 — 묶기에서 참이면 묶어도 아직 안 돌고 `auto` 는 켜면 돌 일이다
    - `default` 마치면 전체 기본 저장소인가 — 안 고른 이슈와 배치 세션도 여기서 뜬다. 기본이 아직 없으면 첫 저장소가 기본이 된다
    - `key_why`(더하기만) `key` 를 못 쓰는 까닭, 되면 빈 글"""
    return _plan(conn_factory, kind, path, key, fetch=True, runner=runner)[0]


# ------------------------------------------------------------------ 쓰기

def _write(conn, kind, key, w):
    """열린 트랜잭션 안에서 거절 검사를 다시 하고 쓴다. 던지면 부른 쪽이 통째로 되돌린다."""
    reg = _Reg(conn, None if kind == "add" else key)
    if _fixed(*reg.own) != w["was"]:
        raise _RowMoved
    if kind != "enable":
        reg.check_folder(w["real"])
        reg.check_github(w["github"])
    if kind == "add":
        if why := _key_refusal(key, reg.keys):
            raise Refused(why)
        repos.add(conn, key, github=w["github"], base=w["base"], label=w["label"], commit=False)
    repos.bind(conn, key, _EXECUTOR, w["local"], base=w["base"], commit=False)
    repos.store_probe(conn, _EXECUTOR, key, w["measured"], commit=False)
    if kind == "enable":
        repos.set_enabled(conn, key, True, commit=False)


def commit(conn_factory, *, kind, path="", key="", seal="", agree=False):
    """사람이 확인한 것을 쓴다 → `(HTTP 코드, 사전)`. 인자는 `preview` 와 같고 `seal` 은 그 값, `agree` 는 확인 칸(`True`·`"1"`)이다.
    원격에 안 간다. 등록, 묶기, 잰 값 적기는 한 트랜잭션이라 중간에 던지면 아무것도 안 남는다.

    - 200 `{"ok": True, "key", "name"}`
    - 400 `{"ok": False, "why", "preview"}` 거절 — `preview` 는 지금 다시 읽은 것이고 그 `ok` 도 거짓일 수 있다
    - 409 같은 꼴 — 본 뒤 선언·origin·브랜치나 등록 행이 바뀌었다. `preview` 를 다시 보이고 확인 칸을 끈다
    - 403 같은 꼴이고 `preview` 는 None — 사외 길이다"""
    if outside := repos.outside_refusal(kind):
        return 403, {"ok": False, "why": outside, "preview": None}
    view, w = _plan(conn_factory, kind, path, key, fetch=False)

    def no(code, why):
        return code, {"ok": False, "why": why, "preview": view}
    if w is None:
        return no(400, view["why"])
    if seal != view["seal"]:
        return no(409, MOVED)
    if agree not in (True, "1"):
        return no(400, AGREE_TEXT)
    key = (key or "").strip()                              # 빈 키를 제안한 키로 대신 정하지 않는다 — `_write` 가 거절한다
    conn = conn_factory()
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            _write(conn, kind, key, w)
    except _RowMoved:
        view, w = _plan(conn_factory, kind, path, key, fetch=False)
        return no(409, MOVED_ROW) if w else no(400, view["why"])
    except Refused as e:
        return no(400, str(e))
    finally:
        conn.close()
    config.repos_reload()
    return 200, {"ok": True, "key": key, "name": view["judged"]["name"]}


# ------------------------------------------------------------------ 끄기(8.4절)

def off_facts(conn, key):
    """끄기 확인 글의 재료. 모르는 키면 `Refused`.

    `key`·`name`·`enabled`(지금)·`team`·`default`(전체 기본인가), `open` 이 저장소를 고른 열린 이슈 수, `unpicked` 저장소를 안 골라
    여기로 오는 열린 이슈 수(전체 기본이 아니면 0), `waiting` 기다리는 머지 요청 수, `running` 시험 중인 요청 수, `batch` 꺼도 이
    저장소의 배치 push 가 그대로 도나 — 끈 모습을 같은 판정에 물은 답이라 전체 기본이면 거짓이다. `next` 는 전체 기본을 끄면 대신
    기본이 될 저장소 이름이다: 사이트 설정에 기본을 안 적었으면 새로 뜨는 프로세스(배치는 늘 그렇다)가 켜진 첫 저장소를 기본으로 안다
    (`config._first_registry_key`). 설정에 적었거나 다른 켜진 저장소가 없으면 빈 글."""
    reg = _Reg(conn, key)
    row, er = reg.own
    facts = repo_state.collect(conn, pairs=reg.with_own((dict(row, enabled=0), er)))
    j = repo_state.judge(key, facts)
    mine = [r["state"] for r in facts["rows"] if merge_queue._repo_of(r) == key]
    running = mine.count("running")
    left = [r["key"] for r, _er in reg.pairs if r["enabled"] and r["key"] != key]
    heir = reg.names[left[0]] if j["default"] and left and not config._site("merge.default_repo", "") else ""
    return {"key": key, "name": j["name"], "enabled": bool(row["enabled"]), "team": j["team"], "default": j["default"],
            "open": j["open_issues"], "unpicked": j["unpicked"], "waiting": len(mine) - running, "running": running, "next": heir,
            "batch": j["caps"]["push"]["s"] == "ok"}


def turn_off(conn, key, agree=False):
    """끈다(`enabled=0`, 행은 남는다) → `(200, {"ok": True, "key", "name"})` 또는 `(400, {"ok": False, "why"})`. 전체 기본 저장소는
    `agree`(`True`·`"1"`)가 있어야 한다. 사외에서도 된다(결정 39)."""
    try:
        name = _Reg(conn, key).names[key]
        if key == repos.repo_key_for(conn) and agree not in (True, "1"):
            raise Refused(OFF_AGREE_TEXT)
        repos.set_enabled(conn, key, False)
    except Refused as e:
        return 400, {"ok": False, "why": str(e)}
    config.repos_reload()
    return 200, {"ok": True, "key": key, "name": name}
