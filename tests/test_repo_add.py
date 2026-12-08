"""저장소 더하기·묶기·켜기·끄기의 서버 몫(이슈 #20028 판 3 작업 1) — `repo_add` 와 `repos.outside_refusal`.

폴더는 임시 홈 아래의 진짜 git 이고 GitHub 는 `hub/` 의 맨 저장소다. 주소는 `git@github.com:…` 그대로 두고 ssh 대역(`GIT_SSH`)이
`hub/` 로 잇는다 — 받기가 진짜로 돈다. 결정 번호와 8.n절은 `specs/2026-12-07-repos-screen-mockups/decisions.md`."""
import json
import os
import sqlite3
import threading

import pytest

import batch
import config
import fetchstate
import helpers
import repo_add
import repo_state
import repos
import sitecfg
import tracker

GOOD = '\n'.join(['schema = 1', '[repo]', 'label = "{label}"', 'base = "{base}"', '[gate]', 'cmd = ["bin/t", "--all"]', ''])
NO_NAME = 'schema = 1\n[repo]\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'
JOBS = '[[jobs]]\nkey = "warm"\naction = "command"\nrun = ["bin/w"]\nwhen = [{dow = "mon-fri", at = "06:00"}]\n'
ADD = {"kind": "add", "path": "~/git/New"}


class World:
    def __init__(self, tmp):
        self.tmp, self.home, self.hub = tmp, tmp / "home", tmp / "hub"
        (self.home / "git").mkdir(parents=True)
        self.hub.mkdir()

    def folder(self, name="New", github=None, *, text=None, base="main", where=None):
        """GitHub 에 저장소를 만들고 홈에 내려받는다. `text` 는 선언 원문(빈 글이면 선언 없음)."""
        github = github or f"Own/{name}"
        bare = self.hub / f"{github}.git"
        if not bare.exists():
            bare.parent.mkdir(exist_ok=True)
            helpers.git(self.hub, "init", "-q", "--bare", "-b", base, str(bare))
            seed = self.tmp / "seed" / github
            seed.parent.mkdir(parents=True, exist_ok=True)
            helpers.git(self.tmp, "clone", "-q", str(bare), str(seed))
            helpers.git(seed, "checkout", "-q", "-b", base)
            helpers.git(seed, "commit", "-q", "--allow-empty", "-m", "처음")
            self.put(github, GOOD.format(label=f"이름-{name}", base=base) if text is None else text, base)
        path = where or self.home / "git" / name
        helpers.git(self.tmp, "clone", "-q", f"git@github.com:{github}.git", str(path))
        return path

    def put(self, github, text, base="main"):
        """선언을 바꿔 GitHub 에 올린다 — 내려받은 폴더는 아직 모른다."""
        seed = self.tmp / "seed" / github
        helpers.git(seed, "checkout", "-q", *([] if helpers.git(seed, "branch", "--list", base) else ["-b"]), base)
        if text:
            (seed / ".watchdog").mkdir(exist_ok=True)
            (seed / ".watchdog" / "repo.toml").write_text(text, encoding="utf-8")
            helpers.git(seed, "add", "--", ".watchdog/repo.toml")
        helpers.git(seed, "commit", "-q", "--allow-empty", "-m", "선언")
        helpers.git(seed, "push", "-q", "origin", f"HEAD:{base}")

    def registered(self, key="old", name="Old", **kw):
        """더하기를 거치지 않고 등록하고 묶은 저장소."""
        path = self.folder(name, **kw)
        with_conn(lambda c: (repos.add(c, key, github=f"Own/{name}", base="main"),
                             repos.bind(c, key, "local", str(path)), repos.probe(c, key)))
        return path

    def trust(self, *paths):
        (self.home / ".claude.json").write_text(json.dumps(
            {"projects": {str(p): {"hasTrustDialogAccepted": True} for p in paths}}), encoding="utf-8")


def with_conn(fn):
    conn = tracker.connect()
    try:
        return fn(conn)
    finally:
        conn.close()


def look(path, bind=""):
    return with_conn(lambda c: repo_add.look(c, str(path), bind))


def why(path, bind=""):
    got = look(path, bind)
    assert got["ok"] is False and set(got) == {"dir", "path", "github", "base", "ok", "why", "raw"}
    return got["why"]


def find(bind=""):
    return with_conn(lambda c: repo_add.find(c, bind))


def preview(**kw):
    return repo_add.preview(tracker.connect, **(kw or ADD))


def commit(seen=None, **kw):
    kw = {**ADD, "agree": True, **kw}
    if seen:
        kw = {"key": seen["key"], "seal": seen["seal"], **kw}
    return repo_add.commit(tracker.connect, **kw)


def table(name):
    return with_conn(lambda c: [dict(r) for r in c.execute(f"SELECT * FROM {name} ORDER BY rowid")])


def registry():
    return table("repo"), table("executor_repo")


def git(path, *args):
    return helpers.git(path, *args)


@pytest.fixture
def w(tmp_path, monkeypatch):
    ssh = tmp_path / "ssh"
    ssh.write_text(f'#!/bin/sh\nfor last; do :; done\ncd "{tmp_path}/hub" && eval "$last"\n')
    ssh.chmod(0o755)
    monkeypatch.setenv("GIT_SSH", str(ssh))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    world = World(tmp_path)
    monkeypatch.setenv("HOME", str(world.home))
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "old")
    return world


@pytest.fixture
def relay():
    config.set_request_base("/wd/c/abc")
    yield
    config.set_request_base(None)


# ── 폴더 하나 보기 — 8.3절 표의 줄마다 ────────────────────────────────────────

def test_되는_폴더는_읽은_값을_준다(w):
    w.folder()
    (w.home / "git" / "New" / "src").mkdir()
    want = {"dir": "New", "path": "~/git/New", "github": "Own/New", "base": "main", "ok": True, "why": "", "raw": ""}
    for typed in ("~/git/New", " ~/git/New/ ", w.home / "git" / "New", "~/git/New/src"):    # 하위 폴더는 뿌리로 올린다
        assert look(typed) == want


@pytest.mark.parametrize("typed, text", [
    ("", "경로를 적는다"), ("  ", "경로를 적는다"), ("git/New", "~ 나 / 로 시작하는 경로를 적는다"),
    ("~", "내 홈 폴더 안의 폴더만 더한다"), ("/", "내 홈 폴더 안의 폴더만 더한다"), ("~/../hub", "내 홈 폴더 안의 폴더만 더한다"),
    ("~/git/none", "그 폴더가 없다"), ("~nobody-here/x", "그 폴더가 없다"), ("~/a\0b", "그 폴더가 없다"),
    ("~/file", "그 폴더가 없다"), ("~/git", "git 저장소가 아니다")])
def test_경로의_까닭(w, typed, text):
    (w.home / "file").write_text("x")
    assert why(typed) == text


def test_홈_밖으로_풀리는_링크는_받지_않는다(w):
    w.folder(where=w.tmp / "outside")
    (w.home / "git" / "link").symlink_to(w.tmp / "outside")
    assert why("~/git/link") == "내 홈 폴더 안의 폴더만 더한다"


def test_홈이_통째로_저장소면_그_안의_폴더도_받지_않는다(w):
    git(w.home, "init", "-q")
    assert why("~/git") == "내 홈 폴더 안의 폴더만 더한다"


@pytest.mark.skipif(os.geteuid() == 0, reason="root 는 다 읽는다")
def test_읽을_권한이_없는_폴더(w):
    w.folder()
    d = w.home / "git" / "New"
    for shut, typed in ((d, "~/git/New"), (w.home / "git", "~/git/New")):
        shut.chmod(0)
        try:
            assert why(typed) == "폴더를 읽을 권한이 없다"
        finally:
            shut.chmod(0o755)


def test_작업용_사본은_원래_폴더를_알려_준다(w):
    path = w.folder()
    git(path, "worktree", "add", "-q", str(w.home / "git" / "wt"), "-b", "x")
    assert why("~/git/wt") == "작업용 사본이다. 원래 폴더 ~/git/New 를 고른다"


def test_이미_등록된_폴더와_같은_GitHub_의_다른_폴더(w):
    w.registered()
    assert why("~/git/Old") == "이미 이름-Old 로 등록돼 있다"
    w.folder("Second", "Own/Old")
    got = look("~/git/Second")
    assert (got["why"], got["github"]) == ("이미 등록된 이름-Old의 다른 폴더다", "Own/Old")
    git(w.home / "git" / "Second", "remote", "set-url", "origin", "git@github.com:OWN/old.git")     # 대소문자만 다르다
    assert why("~/git/Second") == "이미 등록된 이름-Old의 다른 폴더다"


def test_origin_이_없거나_GitHub_가_아니거나_별칭이다(w):
    path = w.folder()
    # GitHub 가 아니어도 된다(이슈 #20089 작업 2) — 정체성은 접은 origin 이다
    for url, ident in (("https://gitlab.com/own/new.git", "//gitlab.com/own/new"), (str(w.hub), str(w.hub))):
        git(path, "remote", "set-url", "origin", url)
        got = look(path)
        assert (got["ok"], got["github"], got["why"]) == (True, ident, "")
    git(path, "remote", "set-url", "origin", "git@github-team:Own/New.git")
    assert look(path)["github"] == "Own/New"
    git(path, "remote", "remove", "origin")
    assert why(path) == "origin 원격이 없다"


def test_GitHub_아닌_origin_도_더하고_같은_정체성으로_맞춘다(w):
    """로컬 맨 저장소·ssh 의 GitHub 아닌 주소도 더한다. 같은 저장소의 다른 꼴 주소는 같은 저장소로 본다(이슈 #20089 작업 2)."""
    path = w.folder()
    bare = w.hub / "Own" / "New.git"
    git(path, "remote", "set-url", "origin", str(bare))
    w.trust(path)
    seen = preview()
    assert (seen["ok"], seen["github"], seen["key"]) == (True, str(w.hub / "Own" / "New"), "new")
    assert commit(seen)[0] == 200
    (r,), (er,) = registry()
    assert (r["key"], r["github"], r["label"], er["local_path"]) == ("new", str(w.hub / "Own" / "New"), "", str(path))
    assert config.merge_repo("new")["github"] == r["github"]
    second = w.folder("Second", "Own/New")
    git(second, "remote", "set-url", "origin", f"file://{bare}")          # 같은 맨 저장소의 다른 꼴
    assert why(second) == "이미 등록된 이름-New의 다른 폴더다"
    git(second, "remote", "set-url", "origin", "git@gitlab.example.com:Own/Second.git")
    got = look(second)
    assert (got["ok"], got["github"]) == (True, "//gitlab.example.com/Own/Second")


def test_GitHub_아닌_origin_에_묶을_때도_같은_잣대다(w):
    path = w.folder()
    with_conn(lambda c: repos.add(c, "lab", github="//gitlab.example.com/Own/New", base="main"))
    git(path, "remote", "set-url", "origin", "https://gitlab.example.com/own/new.git")
    assert look(path, "lab")["ok"] is True
    git(path, "remote", "set-url", "origin", "git@gitlab.example.com:Own/Other.git")
    assert why(path, "lab") == "이 저장소의 origin 주소(//gitlab.example.com/Own/New)와 다르다"


def test_선언이_없거나_깨졌다(w):
    # 없으면 깨짐이 아니다(이슈 #20089 작업 5) — 기본 브랜치로 게이트 없이 선다
    w.folder(text="")
    got = look("~/git/New")
    assert (got["ok"], got["base"], got["why"]) == (True, "main", "")
    w.folder("Bad", text=GOOD.format(label="x", base="main") + "timeouts = 3\n")
    got = look("~/git/Bad")
    assert (got["why"], got["raw"]) == ("선언 파일에 모르는 항목 「gate.timeouts」이 있다", "schema 밖 키: gate.timeouts")
    w.folder("Toml", text="x = = 1")
    assert why("~/git/Toml") == "선언 파일의 문법이 틀렸다"


def test_선언_없는_폴더도_더하고_게이트_없이_머지할_수_있다(w):
    """결정 20089.2 — 기준 브랜치는 origin 기본 브랜치, 게이트 없음. 남는 일에 「게이트 없음 · 선언 쓰는 법」이 선다."""
    path = w.folder(base="trunk", text="")
    w.trust(path)
    seen = preview()
    assert (seen["ok"], seen["base"], seen["absent"]) == (True, "trunk", True)
    assert seen["judged"]["word"] == "게이트 없음" and seen["judged"]["tail"] == "선언 쓰는 법"
    assert commit(seen)[0] == 200
    (r,), (er,) = registry()
    assert (r["base"], er["manifest_ok"], er["manifest_text"]) == ("trunk", 0, "")
    assert er["manifest_error"].startswith("선언 파일이 없다")
    spec = config.merge_repo("new", fresh=True)
    assert (spec["gate"], spec["base"], spec["no_manifest"]) == ([], "trunk", True)


def test_작업본의_선언은_읽지_않는다(w):
    path = w.folder()
    (path / ".watchdog" / "repo.toml").write_text("x = = 1")
    git(path, "commit", "-q", "-am", "안 올린 커밋")
    assert look(path)["ok"] is True


# ── 기본 브랜치(결정 50) ──────────────────────────────────────────────────────

def test_기본_브랜치는_origin_HEAD(w):
    path = w.folder(base="trunk", text=GOOD.format(label="가", base="trunk"))
    git(path, "push", "-q", "origin", "HEAD:main")
    git(path, "fetch", "-q", "origin")
    assert look(path)["base"] == "trunk"


def test_HEAD_가_없으면_하나뿐인_것을_쓰고_둘이면_모른다(w):
    path = w.folder(base="master", text=GOOD.format(label="가", base="master"))
    git(path, "remote", "set-head", "origin", "-d")
    assert look(path)["base"] == "master"
    git(path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/gone")               # 가리키는 브랜치가 없다
    assert look(path)["base"] == "master"
    git(path, "update-ref", "refs/remotes/origin/develop", "HEAD")
    assert why(path) == "기본 브랜치를 모른다. PC 에서 git remote set-head origin -a 를 한 번 실행한다"
    git(path, "update-ref", "-d", "refs/remotes/origin/develop")
    git(path, "update-ref", "-d", "refs/remotes/origin/master")
    assert why(path).startswith("기본 브랜치를 모른다")


def test_선언이_다른_브랜치를_적었으면_그쪽도_저라고_할_때만(w):
    w.folder(text=GOOD.format(label="가", base="develop"))
    assert why("~/git/New") == "기본 브랜치가 GitHub 는 main, 선언은 develop 이다"                  # 그 브랜치가 없다
    w.put("Own/New", GOOD.format(label="가", base="main"), "develop")
    git(w.home / "git" / "New", "fetch", "-q", "origin")
    assert why("~/git/New") == "기본 브랜치가 GitHub 는 main, 선언은 develop 이다"                  # 저는 main 이라고 한다
    w.put("Own/New", GOOD.format(label="develop 의 이름", base="develop"), "develop")
    seen = preview()
    assert (seen["base"], seen["judged"]["name"]) == ("develop", "develop 의 이름")
    assert commit(seen)[0] == 200 and table("repo")[0]["base"] == "develop"
    w.folder("Odd", text=GOOD.format(label="가", base="--all"))
    assert why("~/git/Odd") == "기본 브랜치가 GitHub 는 main, 선언은 --all 이다"


# ── 찾기(결정 49) ─────────────────────────────────────────────────────────────

def test_등록된_폴더_옆에서_찾는다(w):
    w.registered()
    for n in ("zeta", "Alpha"):
        w.folder(n)
    w.folder("none", text="")
    w.folder(".hidden")
    w.folder("deep", where=w.home / "git" / "box" / "deep")
    git(w.home / "git" / "zeta", "worktree", "add", "-q", str(w.home / "git" / "wt"), "-b", "x")
    (w.home / "git" / "plain").mkdir()
    (w.home / "git" / "link").symlink_to(w.home / "git" / "zeta")
    got = find()
    assert [(g["dir"], g["ok"], g["why"]) for g in got] == [
        ("Alpha", True, ""), ("none", True, ""), ("zeta", True, "")]   # 선언 없음도 된다(이슈 #20089)
    assert got[0] == look("~/git/Alpha")
    assert with_conn(repo_add.parents) == ["~/git"]


def test_홈과_뿌리와_홈_밖은_찾는_자리가_아니다(w):
    w.folder("InHome", where=w.home / "InHome")
    w.folder("side", where=w.tmp / "side")
    for key, path in (("k1", w.home / "Old"), ("k2", "/opt-none"), ("k3", w.tmp / "bound")):
        with_conn(lambda c: (repos.add(c, key, github=f"o/{key}", base="main"), repos.bind(c, key, "local", str(path))))
    assert with_conn(repo_add.parents) == [] and find() == []
    with_conn(lambda c: repos.bind(c, "k1", "local", str(w.home / "git" / "gone")))                 # 사라진 폴더의 옆은 찾는다
    assert with_conn(repo_add.parents) == ["~/git"]


def test_등록이_없으면_찾지_않는다(w):
    w.folder()
    assert with_conn(repo_add.parents) == [] and find() == []


def test_묶을_폴더는_GitHub_주소가_같은_것만(w):
    w.registered()
    w.folder("Other")
    w.folder("Copy", "Own/Old")
    assert [(g["dir"], g["ok"]) for g in find("old")] == [("Copy", True)]
    assert [(g["dir"], g["ok"], g["why"]) for g in find()] == [("Copy", False, "이미 등록된 이름-Old의 다른 폴더다"), ("Other", True, "")]
    with pytest.raises(repo_add.Refused, match="등록되지 않은 저장소: zz"):
        find("zz")


def test_한_폴더가_던져도_나머지는_선다(w, monkeypatch):
    w.registered()
    w.folder("bad")
    w.folder("good")
    real = repos._git
    monkeypatch.setattr(repos, "_git", lambda p, *a, **k: (_ for _ in ()).throw(RuntimeError("x")) if p.endswith("/bad")
                        else real(p, *a, **k))
    assert [(g["dir"], g["ok"], g["why"]) for g in find()] == [("bad", False, "폴더를 못 읽었다"), ("good", True, "")]
    assert set(find()[0]) == set(find()[1])


def test_찾기와_보기는_원격에_안_간다(w, monkeypatch):
    w.registered()
    w.folder()
    monkeypatch.setenv("GIT_SSH", "/bin/false")
    monkeypatch.setattr(fetchstate, "fetch", lambda *a, **k: pytest.fail("받았다"))
    assert [g["ok"] for g in find()] == [True] and look("~/git/New")["ok"] is True


def partial(w, name="New"):
    """부분 복제한 폴더에 선언이 바뀐 커밋만 받아 둔다 — 선언의 이름은 알고 내용은 없다. 원격 길은 부르면 자국을 남긴다."""
    w.registered()
    w.folder()
    path = w.home / "git" / "Part"
    git(w.hub / "Own/New.git", "config", "uploadpack.allowFilter", "true")
    git(w.tmp, "clone", "-q", "--filter=blob:none", "--no-checkout", "git@github.com:Own/New.git", str(path))
    git(w.tmp, "-C", str(w.home / "git" / "New"), "remote", "remove", "origin")
    spy = w.tmp / "spy"
    spy.write_text(f'#!/bin/sh\ntouch "{w.tmp}/called"\nexit 1\n')
    spy.chmod(0o755)
    return path, spy


def test_부분_복제_폴더도_찾기만_해서는_원격에_안_간다(w, monkeypatch):
    _path, spy = partial(w)
    ssh = os.environ["GIT_SSH"]
    monkeypatch.setenv("GIT_SSH", str(spy))
    got = {g["dir"]: g for g in find()}["Part"]
    assert (got["ok"], got["base"]) == (True, "main") and look("~/git/Part")["ok"] is True
    assert not (w.tmp / "called").exists()
    monkeypatch.setenv("GIT_SSH", ssh)                                       # 확인 화면은 원격에서 읽는다
    seen = preview(kind="add", path="~/git/Part")
    assert seen["ok"] is True and seen["judged"]["name"] == "이름-New"
    assert commit(seen, path="~/git/Part")[0] == 200


def test_부분_복제_폴더에_선언이_없으면_없는_것으로_안다(w, monkeypatch):
    """나무는 받아 두어 원격에 안 가도 「없다」를 안다 — 없음은 깨짐이 아니라 게이트 없이 된다(이슈 #20089 작업 5)."""
    w.registered()
    w.folder("Bare", text="")
    path = w.home / "git" / "Part"
    git(w.hub / "Own/Bare.git", "config", "uploadpack.allowFilter", "true")
    git(w.tmp, "clone", "-q", "--filter=blob:none", "--no-checkout", "git@github.com:Own/Bare.git", str(path))
    got = look("~/git/Part")
    assert (got["ok"], got["base"], got["why"]) == (True, "main", "")


# ── 키와 이름(결정 54·10) ─────────────────────────────────────────────────────

@pytest.mark.parametrize("github, keys, want", [
    ("Own/EdgeSquare-vapid", [], "edgesquare-vapid"), ("o/a__b..C", [], "a-b-c"), ("o/.dot", [], "dot"),
    ("o/new", ["NEW"], "new-2"), ("o/new", ["new", "new-2"], "new-3"), ("own/x", [], "own-x"),
    ("o/" + "a" * 40, [], "a" * 32), ("o/" + "a" * 40, ["a" * 32], "a" * 30 + "-2"), ("o/" + "a" * 31 + "-b", [], "a" * 31)])
def test_키_제안(github, keys, want):
    got = repo_add.suggest_key(github, keys)
    assert got == want and repos.KEY_RE.match(got)


@pytest.mark.parametrize("key, text", [
    ("", repo_add.KEY_TEXT), ("a", repo_add.KEY_TEXT), ("-ab", repo_add.KEY_TEXT), ("a b", repo_add.KEY_TEXT),
    ("가나", repo_add.KEY_TEXT), ("a" * 33, repo_add.KEY_TEXT), ("old", "이미 있는 키다: old"), ("OLD", "이미 있는 키다: old")])
def test_못_쓰는_키는_아무것도_안_쓴다(w, key, text):
    w.registered()
    w.folder()
    seen, was = preview(), registry()
    code, got = commit(seen, key=key)
    assert (code, got["why"]) == (400, text) and registry() == was
    assert got["preview"]["ok"] is True and got["preview"]["seal"] == seen["seal"]          # 화면이 그 걸음을 다시 그린다
    if key:
        again = preview(**ADD, key=key)
        assert (again["key"], again["key_why"], again["judged"]["key"]) == (key, text, "new")


def test_사람이_고친_키로_더한다(w):
    w.folder()
    assert preview()["key"] == "new"
    seen = preview(**ADD, key="my-Key")
    assert (seen["key"], seen["key_why"]) == ("my-Key", "")
    assert commit(seen) == (200, {"ok": True, "key": "my-Key", "name": "이름-New"})
    assert [r["key"] for r in table("repo")] == ["my-Key"]


def test_이름이_겹치면_GitHub_이름으로_부르고_대소문자를_살린다(w):
    w.registered(text=GOOD.format(label="같은 이름", base="main"))
    w.folder("EdgeVapid", text=GOOD.format(label="같은 이름", base="main"))
    seen = preview(kind="add", path="~/git/EdgeVapid")
    assert seen["judged"]["name"] == "EdgeVapid" and seen["github"] == "Own/EdgeVapid"
    assert commit(seen, path="~/git/EdgeVapid")[1]["name"] == "EdgeVapid"
    assert with_conn(repos.names) == {"old": "Old", "edgevapid": "EdgeVapid"}
    assert table("repo")[1]["label"] == ""


def test_선언에_이름이_없으면_GitHub_이름을_적는다(w):
    w.folder(text=NO_NAME)
    seen = preview()
    assert seen["judged"]["name"] == "New" and commit(seen)[0] == 200
    assert table("repo")[0]["label"] == "New" and with_conn(repos.names) == {"new": "New"}


# ── 미리 보기 ─────────────────────────────────────────────────────────────────

def test_미리_보기는_마친_모습의_판정이고_등록부를_안_바꾼다(w):
    w.registered()
    path = w.folder(text=GOOD.format(label="새것", base="main") + JOBS)
    was = registry()
    seen = preview()
    assert registry() == was
    assert set(seen) == {"ok", "why", "raw", "kind", "key", "dir", "path", "github", "base", "judged", "default", "seal", "sha", "net",
                         "held_at", "off", "key_why", "absent"}
    assert (seen["ok"], seen["key"], seen["path"], seen["net"], seen["held_at"], seen["off"], seen["absent"]) == (
        True, "new", "~/git/New", True, "", False, False)
    assert seen["sha"] == git(path, "rev-parse", "origin/main")
    j = seen["judged"]
    assert [(a["when"], a["cmd"]) for a in j["auto"] if a["cmd"]] == [
        (repo_state.GATE_WHEN, "bin/t --all"), ("평일 06:00 · 꺼진 채 생긴다", "bin/w")]
    assert [f["title"] for f in j["fixes"]] == ["세션을 못 띄운다"] and j["team"] is False         # 폴더 신뢰가 남는다
    code, _got = commit(seen)
    assert code == 200
    facts = with_conn(repo_state.collect)
    after = repo_state.judge("new", facts)
    assert {k: after[k] for k in after if k not in ("auto", "probed_at")} == {k: j[k] for k in j if k not in ("auto", "probed_at")}
    assert after["auto"][-1]["when"] == "평일 06:00 · 꺼짐"                                          # 등록된 저장소의 글은 그대로다


def test_미리_보기가_원격에서_받는다(w):
    w.folder()
    w.put("Own/New", GOOD.format(label="방금 머지한 이름", base="main"))
    assert preview()["judged"]["name"] == "방금 머지한 이름"


def test_포크가_물려받은_push_는_남는_일이다(w, monkeypatch):
    w.registered()
    monkeypatch.setitem(batch.CATALOG, "fake-push", {"name": "p", "action": "session", "payload": "p",
                                                     "push_path": str(w.home / "git" / "Old")})
    path = w.folder(text=GOOD.format(label="포크", base="main") + '[push]\nhow = "batch"\njob = "fake-push"\n')
    w.trust(path)
    f, = preview()["judged"]["fixes"]
    assert f["title"] == "머지한 코드가 GitHub 에 올라가지 않는다" and "이름-Old 원본을" in f["lines"][0]


def test_못_더하는_폴더는_받지_않고_까닭을_준다(w, monkeypatch):
    w.registered()
    monkeypatch.setattr(fetchstate, "fetch", lambda *a, **k: pytest.fail("받았다"))
    seen = preview(kind="add", path="~/git/Old")
    assert (seen["ok"], seen["why"], seen["dir"]) == (False, "이미 이름-Old 로 등록돼 있다", "Old") and "seal" not in seen
    assert preview(kind="drop", path="~/git/Old")["why"] == "모르는 동작: drop"
    assert preview(kind="bind", path="~/git/Old")["why"].startswith("등록되지 않은 저장소")


def test_사이트_설정이_틀려_명세를_못_만들면_더하지_않는다(w, monkeypatch):
    w.folder()
    seen = preview()
    monkeypatch.setattr(config, "_repo_overrides", lambda key: {"gate": {"cmd": ["x"]}})
    assert "사이트 설정" in preview()["why"]
    assert commit(seen)[0] == 400 and registry() == ([], [])


def test_원격에_못_닿아도_받아_둔_선언으로_더한다(w, monkeypatch):
    path = w.folder()
    git(path, "fetch", "-q", "origin")
    old = fetchstate.datetime.datetime(2026, 1, 2, 9, 10).timestamp()
    os.utime(path / ".git" / "FETCH_HEAD", (old, old))
    monkeypatch.setenv("GIT_SSH", "/bin/false")
    for _ in range(2):                                  # 실패한 받기가 FETCH_HEAD 를 비워도 다시 물으면 같은 시각이다
        seen = preview()
        assert (seen["ok"], seen["net"], seen["held_at"]) == (True, False, "2026-01-02T09:10:00")
    code, got = commit(seen, seal="x")
    assert code == 409 and (got["preview"]["net"], got["preview"]["held_at"]) == (False, "2026-01-02T09:10:00")
    assert commit(seen)[0] == 200


def test_받기는_시한이_있고_등록된_키의_잠금을_쓴다(w, monkeypatch):
    w.registered()
    with_conn(lambda c: repos.set_enabled(c, "old", False))
    calls = []
    real = fetchstate.fetch
    monkeypatch.setattr(fetchstate, "fetch", lambda *a, **k: calls.append((a[0], k)) or real(*a, **k))
    w.folder()
    assert preview()["ok"] and preview(kind="enable", key="old")["ok"]
    assert calls == [(str(w.home / "git" / "New"), {"wait": repos.CHECK_FETCH_SEC}), ("old", {"wait": repos.CHECK_FETCH_SEC})]


# ── 더하기 ────────────────────────────────────────────────────────────────────

def test_더하면_등록과_묶기와_잰_값이_함께_선다(w, monkeypatch):
    path = w.folder()
    w.trust(path)
    reloads = []
    real = config.repos_reload
    monkeypatch.setattr(config, "repos_reload", lambda: reloads.append(len(table("repo"))) or real())
    seen = preview()
    assert reloads == [] and commit(seen, agree="1") == (200, {"ok": True, "key": "new", "name": "이름-New"})
    assert reloads == [1]                               # 커밋한 뒤에 부른다 — 다른 연결에도 행이 보인다
    (r,), (er,) = registry()
    assert (r["key"], r["github"], r["base"], r["label"], r["enabled"], r["team"], r["project_id"]) == (
        "new", "Own/New", "main", "", 1, 0, None)
    assert (er["executor_id"], er["local_path"], er["trusted"], er["manifest_ok"], er["manifest_sha"]) == (
        "local", str(path), 1, 1, seen["sha"]) and er["reported_at"]
    assert config.merge_repo("new")["gate"] == ["bin/t", "--all"]


@pytest.mark.parametrize("agree", [False, None, "", "0", "on"])
def test_확인하지_않으면_쓰지_않는다(w, agree):
    w.folder()
    code, got = commit(preview(), agree=agree)
    assert (code, got["why"]) == (400, repo_add.AGREE_TEXT) and registry() == ([], [])


@pytest.mark.parametrize("at", ["bind", "store_probe"])
def test_중간에_던지면_행이_하나도_안_남는다(w, monkeypatch, at):
    w.folder()
    seen, reloads = preview(), []
    monkeypatch.setattr(config, "repos_reload", lambda: reloads.append(1))

    def boom(conn, *a, **k):
        assert conn.in_transaction and conn.execute("SELECT COUNT(*) FROM repo").fetchone()[0] == 1       # 앞 쓰기는 이미 했다
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(repos, at, boom)
    with pytest.raises(sqlite3.OperationalError):
        commit(seen)
    assert registry() == ([], []) and reloads == []


def moved_manifest(w, path):
    w.put("Own/New", GOOD.format(label="바뀐 이름", base="main"))
    git(path, "fetch", "-q", "origin")


def moved_origin(w, path):
    git(path, "remote", "set-url", "origin", "git@github.com:Evil/New.git")


def moved_branch(w, path):
    git(path, "update-ref", "refs/remotes/origin/develop", git(path, "rev-parse", "origin/main"))
    w.put("Own/New", GOOD.format(label="이름-New", base="develop"), "develop")
    git(path, "fetch", "-q", "origin")
    git(path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")


def moved_folder(w, path):
    path.rename(w.home / "git" / "Was")
    other = w.folder("Copy", "Own/New", where=w.home / "elsewhere")
    path.symlink_to(other)


@pytest.mark.parametrize("move, want", [
    (moved_manifest, ("Own/New", "main")), (moved_origin, ("Evil/New", "main")), (moved_branch, ("Own/New", "develop")),
    (moved_folder, ("Own/New", "main"))])
def test_본_뒤_바뀌었으면_쓰지_않고_새로_읽은_것을_준다(w, move, want):
    path = w.folder()
    seen = preview()
    move(w, path)
    code, got = commit(seen)
    assert (code, got["ok"], got["why"]) == (409, False, "그새 선언이 바뀌었다") and registry() == ([], [])
    new = got["preview"]
    assert new["ok"] and new["seal"] != seen["seal"] and (new["github"], new["base"]) == want
    assert new["judged"]["name"] == ("바뀐 이름" if move is moved_manifest else "이름-New")
    assert commit(new)[0] == 200                        # 새로 본 것으로 다시 확인하면 된다


def test_본_뒤_선언이_깨졌으면_까닭을_말한다(w):
    path = w.folder()
    seen = preview()
    w.put("Own/New", "x = = 1")
    git(path, "fetch", "-q", "origin")
    code, got = commit(seen)
    assert (code, got["why"], got["preview"]["ok"]) == (400, "선언 파일의 문법이 틀렸다", False) and registry() == ([], [])


def test_커밋만_다르고_선언_글이_같으면_더한다(w):
    path = w.folder()
    seen = preview()
    seed = w.tmp / "seed" / "Own" / "New"
    git(seed, "commit", "-q", "--allow-empty", "-m", "딴 일")
    git(seed, "push", "-q", "origin", "HEAD:main")
    git(path, "fetch", "-q", "origin")
    assert git(path, "rev-parse", "origin/main") != seen["sha"] and commit(seen)[0] == 200
    assert table("executor_repo")[0]["manifest_sha"] == git(path, "rev-parse", "origin/main")


def test_쓰기는_원격에_안_간다(w, monkeypatch):
    w.folder()
    seen = preview()
    w.put("Own/New", GOOD.format(label="아직 안 받은 이름", base="main"))
    monkeypatch.setattr(fetchstate, "fetch", lambda *a, **k: pytest.fail("받았다"))
    assert commit(seen)[0] == 200 and "이름-New" in table("executor_repo")[0]["manifest_text"]


def test_적는_선언은_확인받은_글이다(w, monkeypatch):
    """대조한 뒤 쓰기 직전에 선언이 또 바뀌어도, 적히는 것은 본 글이다."""
    path = w.folder()
    seen = preview()
    real = repo_add._write

    def late(*a):
        moved_manifest(w, path)
        real(*a)
    monkeypatch.setattr(repo_add, "_write", late)
    assert commit(seen)[0] == 200
    er, = table("executor_repo")
    assert "이름-New" in er["manifest_text"] and er["manifest_sha"] == seen["sha"]


def together(monkeypatch, *calls):
    """`calls` 를 함께 돌린다 — 모두 미리 검사를 지난 뒤에 쓰기로 들어간다."""
    gate, real, out = threading.Barrier(len(calls)), repo_add._plan, [None] * len(calls)

    def plan(*a, **k):
        got = real(*a, **k)
        gate.wait(20)
        return got
    monkeypatch.setattr(repo_add, "_plan", plan)

    def run(i, kw):
        out[i] = commit(**kw)
    ths = [threading.Thread(target=run, args=(i, kw)) for i, kw in enumerate(calls)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(30)
    return out


@pytest.mark.parametrize("second, text", [
    ({"key": "k2"}, "이미 이름-New 로 등록돼 있다"),                                                 # 같은 폴더, 다른 키
    ({"key": "k2", "path": "~/git/Copy"}, "이미 등록된 이름-New의 다른 폴더다"),                      # 같은 GitHub
    ({"key": "K1", "path": "~/git/Other"}, "이미 있는 키다: ")])                                     # 대소문자만 다른 키
def test_함께_더하면_하나만_선다(w, monkeypatch, second, text):
    w.folder()
    w.folder("Copy", "Own/New")
    w.folder("Other")
    second = {**ADD, **second}
    one = {**ADD, "key": "k1", "seal": preview(**ADD)["seal"]}
    two = {**second, "seal": preview(kind="add", path=second["path"])["seal"]}
    out = together(monkeypatch, one, two)
    assert sorted(c for c, _o in out) == [200, 400]
    assert next(o for c, o in out if c == 400)["why"].startswith(text)
    assert [len(t) for t in registry()] == [1, 1]


def test_겹침_검사는_쓰기_잠금을_쥔_뒤에_한다(w, monkeypatch):
    """검사와 쓰기 사이에 다른 요청이 같은 폴더를 적을 틈이 없어야 한다 — 위 시험은 때에 기대므로 잠금을 바로 잰다."""
    w.folder()
    real, locked = repo_add._write, []

    def write(conn, *a):
        other = sqlite3.connect(conn.execute("PRAGMA database_list").fetchone()[2], timeout=0)
        try:
            other.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as e:
            locked.append(str(e))
        finally:
            other.close()
        return real(conn, *a)
    monkeypatch.setattr(repo_add, "_write", write)
    assert commit(preview())[0] == 200
    assert locked == ["database is locked"]


# ── 폴더 묶기(결정 55) ────────────────────────────────────────────────────────

def bare_row(key="team", github="Own/New", base="main", enabled=1):
    """팀 서버가 보낸 꼴의 행 — 묶은 폴더가 없고 `base` 가 빌 수 있다(`teamapply._insert_team_repo`)."""
    import teamapply
    with_conn(lambda c: (teamapply._insert_team_repo(c, {"key": key, "github": github, "base": base, "enabled": enabled}), c.commit()))


BIND = {"kind": "bind", "path": "~/git/New", "key": "team"}


def test_묶으면_빈_기본_브랜치도_채운다(w):
    path = w.folder(base="trunk", text=GOOD.format(label="팀 것", base="trunk"))
    bare_row(github="own/new", base="")
    seen = preview(**BIND)
    assert (seen["ok"], seen["base"], seen["off"], seen["judged"]["team"], seen["judged"]["name"]) == (True, "trunk", False, True, "팀 것")
    assert "key_why" not in seen and table("executor_repo") == []
    assert commit(seen, **BIND) == (200, {"ok": True, "key": "team", "name": "팀 것"})
    (r,), (er,) = registry()
    assert (r["base"], r["github"], er["local_path"], er["manifest_ok"]) == ("trunk", "own/new", str(path), 1)


def test_등록된_기본_브랜치가_있으면_그것이다(w):
    path = w.folder()
    bare_row(base="develop")
    assert look(path, "team")["why"] == "기본 브랜치를 못 읽었다"
    git(path, "update-ref", "refs/remotes/origin/develop", "refs/remotes/origin/main")
    assert look(path, "team")["why"] == "선언은 기본 브랜치가 main 인데 등록은 develop 다"


def test_다른_GitHub_의_폴더는_묶지_않는다(w):
    w.folder()
    w.folder("Other")
    bare_row()
    seen = preview(**BIND)
    other = {**BIND, "path": "~/git/Other"}
    assert preview(**other)["why"] == "이 저장소의 GitHub 주소(Own/New)와 다르다"
    assert commit(seen, **other)[0] == 400 and table("executor_repo") == []
    bare_row("empty", github="")
    assert look("~/git/New", "empty")["why"] == "이 저장소에 등록된 GitHub 주소가 없어 맞는 폴더인지 모른다" and find("empty") == []


def test_사라진_폴더를_옮긴_자리로_다시_묶는다(w):
    path = w.registered()
    path.rename(w.home / "git" / "Moved")
    assert [(g["dir"], g["ok"]) for g in find("old")] == [("Moved", True)]
    req = {"kind": "bind", "key": "old", "path": "~/git/Moved"}
    assert commit(preview(**req), **req)[0] == 200
    er, = table("executor_repo")
    assert er["local_path"] == str(w.home / "git" / "Moved") and er["manifest_ok"] == 1


def test_꺼진_저장소도_묶고_켜면_돌_일을_보인다(w):
    w.folder(text=GOOD.format(label="가", base="main") + JOBS)
    bare_row(enabled=0)
    seen = preview(**BIND)
    assert seen["off"] is True and [a["cmd"] for a in seen["judged"]["auto"]] == ["bin/t --all", "", "bin/w"]
    assert commit(seen, **BIND)[0] == 200 and table("repo")[0]["enabled"] == 0                      # 묶기가 켜지 않는다


def test_본_뒤_등록_행이_바뀌었으면_쓰지_않는다(w, monkeypatch):
    """대조와 쓰기 사이에 팀 서버가 다른 주소를 보냈다 — 트랜잭션 안에서 다시 본다."""
    w.folder()
    bare_row()
    seen, real, sql = preview(**BIND), repo_add._write, ["UPDATE repo SET enabled=0"]

    def late(conn, *a):
        if sql:
            conn.execute(sql.pop())
        real(conn, *a)
    monkeypatch.setattr(repo_add, "_write", late)
    code, got = commit(seen, **BIND)
    assert (code, got["why"], got["preview"]["ok"]) == (409, "그새 등록이 바뀌었다", True) and table("executor_repo") == []


# ── 다시 켜기(결정 57) ────────────────────────────────────────────────────────

ON = {"kind": "enable", "key": "old", "path": ""}


def test_켜면_확인에_쓴_선언도_함께_적는다(w):
    path = w.registered()
    with_conn(lambda c: repos.set_enabled(c, "old", False))
    w.put("Own/Old", GOOD.format(label="꺼진 동안 바뀐 이름", base="main"))
    seen = preview(**ON)
    assert (seen["ok"], seen["off"], seen["path"], seen["github"]) == (True, True, "~/git/Old", "Own/Old")
    assert seen["judged"]["name"] == "꺼진 동안 바뀐 이름" and seen["judged"]["enabled"] and seen["judged"]["auto"]
    assert table("repo")[0]["enabled"] == 0
    assert commit(seen, **ON, agree=False)[0] == 400 and commit(seen, **ON, seal="")[0] == 409 and table("repo")[0]["enabled"] == 0
    assert commit(seen, **ON) == (200, {"ok": True, "key": "old", "name": "꺼진 동안 바뀐 이름"})
    (r,), (er,) = registry()
    assert r["enabled"] == 1 and "꺼진 동안" in er["manifest_text"] and er["local_path"] == str(path)
    assert commit(seen, **ON)[1]["why"] == "이미 켜져 있다"


def test_켜기도_잰_값과_한_거래다(w, monkeypatch):
    w.registered()
    with_conn(lambda c: repos.set_enabled(c, "old", False))
    w.put("Own/Old", GOOD.format(label="새 이름", base="main"))
    seen, was = preview(**ON), registry()
    monkeypatch.setattr(repos, "set_enabled", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        commit(seen, **ON)
    assert registry() == was


def test_무엇이_돌지_못_보이면_켜지_않는다(w):
    path = w.registered()
    with_conn(lambda c: repos.set_enabled(c, "old", False))
    seen = preview(**ON)
    w.put("Own/Old", GOOD.format(label="x", base="main") + "timeouts = 3\n")
    assert preview(**ON)["why"] == "선언 파일에 모르는 항목 「gate.timeouts」이 있다" and commit(seen, **ON)[0] == 400
    path.rename(w.home / "git" / "Moved")
    assert preview(**ON)["why"] == "폴더가 없다" and commit(seen, **ON)[0] == 400
    bare_row(enabled=0)
    assert preview(kind="enable", key="team")["why"] == "이 PC 에 묶은 폴더가 없다"
    assert [r["enabled"] for r in table("repo")] == [0, 0]


# ── 끄기(8.4절) ───────────────────────────────────────────────────────────────

def off(key, agree=False):
    return with_conn(lambda c: repo_add.turn_off(c, key, agree))


def test_끄기는_행을_남기고_전체_기본은_확인을_받는다(w):
    w.registered()
    w.registered("two", "Two")
    assert off("two") == (200, {"ok": True, "key": "two", "name": "이름-Two"})
    assert [(r["key"], r["enabled"]) for r in table("repo")] == [("old", 1), ("two", 0)] and len(table("executor_repo")) == 2
    assert config.merge_repo("two") is None
    for agree in (False, "", "0"):
        code, got = off("old", agree)
        assert (code, got) == (400, {"ok": False, "why": repo_add.OFF_AGREE_TEXT}) and table("repo")[0]["enabled"] == 1
    assert off("old", "1")[0] == 200 and table("repo")[0]["enabled"] == 0
    assert off("zz") == (400, {"ok": False, "why": "등록되지 않은 저장소: zz"}) and off("")[0] == 400


def test_끄기_글의_재료(w, monkeypatch):
    monkeypatch.setattr(tracker, "_now", lambda _at=tracker._now(): _at)            # 끄고 켠 뒤 `updated` 까지 견준다 — 초가 넘어가면 흔들렸다
    push = '[push]\nhow = "batch"\njob = "fake-push"\n'
    w.registered()
    path = w.registered("two", "Two", text=GOOD.format(label="둘", base="main") + push)
    monkeypatch.setitem(batch.CATALOG, "fake-push", {"name": "p", "action": "session", "payload": "p", "push_path": str(path)})

    def seed(c):
        tracker.batch_sched_add(c, tracker.batch_job_create(c, "fake-push", "fake-push", "p", enabled=True), "*", "07:00")
        for tags in ("repo:two", "repo:two", "", "", ""):
            iid = tracker.create(c, "이슈", size="M", tags=tags)
        for key, state in (("two", "waiting"), ("two", "approved"), ("two", "running"), ("two", "merged"), ("old", "approved")):
            c.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated)"
                      " VALUES(?,?,?,'main','초록',?,'','2026-12-07T10:00:00','2026-12-07T10:00:00')", (iid, key, state, state))
        c.execute("UPDATE repo SET team=1 WHERE key='two'")
        c.commit()
    with_conn(seed)
    was = registry()
    assert with_conn(lambda c: repo_add.off_facts(c, "two")) == {
        "key": "two", "name": "둘", "enabled": True, "team": True, "default": False, "open": 2, "unpicked": 0, "waiting": 2,
        "running": 1, "batch": True, "next": ""}
    got = with_conn(lambda c: repo_add.off_facts(c, "old"))
    assert (got["default"], got["unpicked"], got["waiting"], got["running"], got["batch"]) == (True, 3, 1, 0, False)
    assert got["next"] == "둘" and config._first_registry_key() == "old"                             # 설정에 기본이 없으면 옮겨 간다
    with_conn(lambda c: repos.set_enabled(c, "old", False))
    assert config._first_registry_key() == "two"
    with_conn(lambda c: repos.set_enabled(c, "old", True))
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "two")                                        # 전체 기본이면 배치 세션도 선다
    assert with_conn(lambda c: repo_add.off_facts(c, "two"))["batch"] is False
    assert registry() == was
    with pytest.raises(repo_add.Refused):
        with_conn(lambda c: repo_add.off_facts(c, "zz"))
    monkeypatch.setattr(sitecfg, "get", lambda k, _real=sitecfg.get: "old" if k == "merge.default_repo" else _real(k))
    got = with_conn(lambda c: repo_add.off_facts(c, "old"))
    assert (got["default"], got["next"]) == (True, "")                                               # 적었으면 안 옮겨 간다


# ── 사외 길(결정 48) ──────────────────────────────────────────────────────────

def test_사외에서는_늘리는_동작을_막고_나머지는_된다(w, relay, monkeypatch):
    w.registered()
    was, real = registry(), tracker.connect
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("연결을 열었다"))
    for action in ("add", "bind", "enable"):
        assert repos.handle_api(action, {"key": "old", "github": "o/n", "base": "main"}) == (
            403, {"error": "저장소 더하기·묶기·켜기는 사내 화면에서만 된다"})
        assert repo_add.commit(tracker.connect, kind=action, key="old", agree=True) == (
            403, {"ok": False, "why": repos.OUTSIDE_TEXT, "preview": None})
    monkeypatch.setattr(tracker, "connect", real)
    assert registry() == was and repos.handle_api("drop", {})[0] == 404
    for action in ("list", "show", "check", "disable", "redirect"):
        assert repos.outside_refusal(action) == "" and repos.handle_api(action, {"key": "old"})[0] == 200
    assert table("repo")[0]["enabled"] == 0
    assert off("old", True)[0] == 200


def test_사내의_API_는_확인_없이_그대로다(w):
    path = w.folder()
    assert repos.handle_api("add", {"key": "aa", "github": "Own/New", "base": "main"})[0] == 200
    assert repos.handle_api("bind", {"key": "aa", "local_path": str(path)})[0] == 200
    assert repos.handle_api("disable", {"key": "aa"})[0] == 200 and repos.handle_api("enable", {"key": "aa"})[0] == 200
    assert table("repo")[0]["enabled"] == 1 and table("executor_repo")[0]["local_path"] == str(path)


# ── 첫 등록 뒤 재시작 없이(이슈 #20089 작업 6) ─────────────────────────────────

def test_등록_0_에서_첫_저장소를_더하면_같은_프로세스의_이슈_화면이_바로_띄운다(w, monkeypatch):
    """등록 0 으로 뜬 콘솔(기본 저장소 키가 빈 값)에서 화면 길로 첫 저장소를 더하면, 다시 켜지 않아도 안 고른 이슈가 그 저장소에서
    뜬다고 해야 한다(발견 #6 — 재시작 전까지 「뜰 저장소가 없다」·단추 없음)."""
    import repo_pick
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "")
    config.repos_reload()
    iid = with_conn(lambda c: tracker.create(c, "안 고른 이슈", size="S"))
    st = with_conn(lambda c: repo_pick.state(c, tracker.get(c, iid), repo_state.judge_all(c)))
    assert (st["key"], repo_pick.blocked(st)) == ("", "세션 못 띄움 · 전체 기본 저장소가 없다")
    path = w.folder()
    w.trust(path)
    seen = preview()
    assert commit(seen)[0] == 200
    st = with_conn(lambda c: repo_pick.state(c, tracker.get(c, iid), repo_state.judge_all(c)))
    assert (st["key"], st["source"], repo_pick.blocked(st)) == ("new", "default", "")
