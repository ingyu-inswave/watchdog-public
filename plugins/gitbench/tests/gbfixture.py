"""작업대 시험 고정물 — 로컬 bare 원격 + seed + clone + worktree.

`world` 는 판 1 의 작은 고정물, `scene` 은 판 2(쓰기) 시나리오 고정물이다. `ArgvLog` 는 실행기가 돌린
git 인자를 모두 적어 강제 표지·`update-ref`·`merge` 인자를 단언한다.
모든 git 호출은 사용자·시스템 설정을 읽지 않는다(`GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`).
시험 프로세스에도 같은 두 변수를 걸어 실행기(`gbgit`)가 사용자 설정을 읽지 않게 한다.
"""
import os
import re
import subprocess
import time
from collections import namedtuple
from pathlib import Path

import pytest

import gbstore

World = namedtuple("World", "remote seed clone wt env")

# 진짜 저장 폴더 함수 — 아래 자동 고정물이 바꾸기 전에 잡아 둔다(`test_gbstore` 가 경로만 잰다, 쓰지는 않는다)
REAL_STORE_DIR = gbstore.store_dir


@pytest.fixture(autouse=True)
def _isolated_gbstore(tmp_path, monkeypatch):
    """어떤 시험도 실제 `~/.watchdog/gitbench` 에 쓰지 않게 저장 폴더를 시험 `tmp_path` 로 돌린다.

    플러그인 tests/ 에는 conftest 를 두지 않는다(`tests/test_layer_boundary.py` — 핵심 시험의 `from conftest import` 를
    가로챈다). 그래서 시험 파일마다 머리에서 `from gbfixture import _isolated_gbstore` 로 이 이름을 모듈에 들인다 —
    pytest 는 모듈 이름공간에 있는 autouse 고정물을 그 모듈에 건다. 빠뜨린 파일은 `test_gbstore` 의 그물이 잡는다."""
    monkeypatch.setattr(gbstore, "store_dir", lambda: str(tmp_path / "gbstore"))

_ISOLATE = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def make_env() -> dict:
    return {**os.environ, **_ISOLATE,
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}


def git(env: dict, cwd, *args, check: bool = True) -> str:
    """고정물용 git 호출 — 출력(앞뒤 공백 뗀 것)을 돌려준다."""
    p = subprocess.run(["git", *args], cwd=str(cwd), env=env, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} 실패: {p.stderr or p.stdout}")
    return p.stdout.strip()


def make_world(tmp: Path) -> World:
    env = make_env()
    remote, seed, clone, wt = (tmp / n for n in ("remote.git", "seed", "clone", "wt"))
    git(env, tmp, "init", "--bare", "-b", "main", str(remote))
    seed.mkdir()
    git(env, seed, "init", "-b", "main")
    for i, name in enumerate(("one", "two"), 1):
        (seed / f"{name}.txt").write_text(f"{name}\n")
        git(env, seed, "add", ".")
        git(env, seed, "commit", "-m", f"c{i}")
    git(env, seed, "remote", "add", "origin", str(remote))
    git(env, seed, "push", "-u", "origin", "main")
    git(env, tmp, "clone", str(remote), str(clone))
    git(env, clone, "worktree", "add", "../wt", "-b", "feature")
    return World(remote, seed, clone, wt, env)


@pytest.fixture
def world(tmp_path, monkeypatch):
    for k, v in _ISOLATE.items():
        monkeypatch.setenv(k, v)
    return make_world(tmp_path)


# ---------------------------------------------------------------- 판 2 시나리오 고정물

Scene = namedtuple("Scene", "remote seed work wt env tmp")

_EPOCH = 1_700_000_000         # 고정 커밋 날짜의 시작(1초씩 늘린다)


def make_scene(tmp: Path) -> Scene:
    """bare `remote.git` + seed(init·side·conflict·main·feature, 태그 v0·v1) 전부 push,
    `repos/work` = clone + 추적 브랜치 셋, `repos/wt` = work 의 worktree(`wtbranch` @ main)."""
    env = {**make_env(), "GIT_AUTHOR_NAME": "Tester", "GIT_COMMITTER_NAME": "Tester"}
    tick = [0]

    def at(**more) -> dict:
        tick[0] += 1
        d = f"@{_EPOCH + tick[0]} +0000"
        return {**env, "GIT_AUTHOR_DATE": d, "GIT_COMMITTER_DATE": d, **more}

    def commit(msg: str, **more) -> None:
        git(env, seed, "add", "-A")
        git(at(**more), seed, "commit", "-q", "-m", msg)

    remote, seed = tmp / "remote.git", tmp / "seed"
    repos = tmp / "repos"
    work, wt = repos / "work", repos / "wt"
    git(env, tmp, "init", "-q", "--bare", "-b", "main", str(remote))
    seed.mkdir()
    git(env, seed, "init", "-q", "-b", "main")
    (seed / "f.txt").write_text("a\nb\nc\n")
    (seed / "old.txt").write_text("old\n")
    commit("init")
    git(env, seed, "tag", "v0")                                   # 경량 태그
    git(env, seed, "checkout", "-q", "-b", "side")
    (seed / "side.txt").write_text("side\n")
    commit("side")
    git(env, seed, "checkout", "-q", "-b", "conflict", "v0")
    (seed / "f.txt").write_text("a\nCONFLICT\nc\n")
    commit("conflict")
    git(env, seed, "checkout", "-q", "main")
    (seed / "f.txt").write_text("a\nB-main\nc\n")
    commit("second change", GIT_AUTHOR_NAME="alice", GIT_AUTHOR_EMAIL="alice@x")
    git(at(), seed, "tag", "-a", "v1", "-m", "v1")                # 주석 태그
    git(env, seed, "mv", "old.txt", "new.txt")
    (seed / "g.txt").write_text("g\n")
    commit("third rename", GIT_AUTHOR_NAME="bob", GIT_AUTHOR_EMAIL="bob@x")
    git(env, seed, "checkout", "-q", "-b", "feature")
    for n in ("one", "two"):
        with open(seed / "feat.txt", "a") as f:
            f.write(n + "\n")
        commit("feature " + n)
    git(env, seed, "checkout", "-q", "main")
    git(env, seed, "remote", "add", "origin", str(remote))
    git(env, seed, "push", "-q", "origin", "--all")
    git(env, seed, "push", "-q", "origin", "--tags")
    repos.mkdir()
    git(env, repos, "clone", "-q", str(remote), str(work))
    for b in ("feature", "side", "conflict"):
        git(env, work, "branch", "-q", "--track", b, "origin/" + b)
    git(env, work, "worktree", "add", "-q", "-b", "wtbranch", str(wt), "main")
    for d in (seed, work):                    # 실행기는 시험 프로세스 환경을 쓰므로 작성자를 저장소에 둔다
        git(env, d, "config", "user.name", "Tester")
        git(env, d, "config", "user.email", "t@x")
    return Scene(remote, seed, work, wt, env, tmp)


def commit_file(env: dict, cwd, name: str, msg: str) -> str:
    """파일 하나에 줄을 더해 커밋하고 sha 를 돌려준다(날짜는 지금 — 고정 날짜는 고정물 커밋만)."""
    with open(os.path.join(str(cwd), name), "a") as f:
        f.write(f"{msg} {time.time()}\n")
    git(env, cwd, "add", "-A")
    git(env, cwd, "commit", "-q", "-m", msg)
    return git(env, cwd, "rev-parse", "HEAD")


def sha_of(s: Scene, ref: str, cwd=None) -> str:
    """`cwd`(기본 work)의 ref sha."""
    return git(s.env, cwd or s.work, "rev-parse", ref)


def remote_commit(s: Scene, branch: str, name: str, msg: str) -> str:
    """seed 의 branch 에 커밋을 더해 원격으로 보낸다(work 는 가져오지 않는다)."""
    git(s.env, s.seed, "checkout", "-q", branch)
    sha = commit_file(s.env, s.seed, name, msg)
    git(s.env, s.seed, "push", "-q", "origin", branch)
    git(s.env, s.seed, "checkout", "-q", "main")
    return sha


def remote_sha(s: Scene, ref: str) -> str:
    """bare 원격의 ref sha. 없으면 빈 글자."""
    return git(s.env, s.remote, "rev-parse", "--verify", "--quiet", ref, check=False)


@pytest.fixture
def scene(tmp_path, monkeypatch):
    import gbgit
    for k, v in _ISOLATE.items():
        monkeypatch.setenv(k, v)
    yield make_scene(tmp_path)
    gbgit.set_hook(None)


# ---------------------------------------------------------------- 실행 기록

_FORCE_RE = re.compile(r"force|^\+|--mirror|--delete|^-d$|^-D$")
_PROBE = ["config", "--get", "core.sshCommand"]          # BatchMode 탐침 — 단언에서 거른다


def _sub(argv: list[str]) -> tuple[str, list[str]]:
    """`git -C <경로> [-c k=v | --전역옵션]… <하위 명령> <인자…>` → (하위 명령, 인자)."""
    rest = argv[3:]
    i = 0
    while i < len(rest) and rest[i].startswith("-"):
        i += 2 if rest[i] == "-c" else 1
    if i >= len(rest):
        return "", []
    return rest[i], rest[i + 1:]


class ArgvLog:
    """`gbgit.set_hook` 으로 실행기가 돌린 git argv 를 모두 적는다. 훅은 시험 끝 고정물이 푼다."""

    @staticmethod
    def start() -> list[list[str]]:
        import gbgit
        log: list[list[str]] = []
        gbgit.set_hook(lambda argv, env: log.append(list(argv)))
        return log

    @staticmethod
    def _cmds(log):
        return [a for a in log if a[3:] != _PROBE]

    @staticmethod
    def assert_no_force(log) -> None:
        """강제 표지가 어떤 argv 에도 없다. 예외는 정확히 `branch -d --end-of-options <이름>` 한 꼴(판 3 브랜치 지우기)."""
        for argv in ArgvLog._cmds(log):
            sub, args = _sub(argv)
            if sub == "branch" and len(args) == 3 and args[:2] == ["-d", "--end-of-options"]:
                continue
            bad = [a for a in argv[3:] if _FORCE_RE.search(a)]
            assert not bad, f"강제 표지 {bad}: {argv}"

    @staticmethod
    def merges(log) -> list[list[str]]:
        out = []
        for argv in ArgvLog._cmds(log):
            sub, args = _sub(argv)
            if sub == "merge" and "--abort" not in args:
                out.append(argv)
        return out

    @staticmethod
    def assert_no_update_ref(log) -> None:
        for argv in ArgvLog._cmds(log):
            assert _sub(argv)[0] != "update-ref", f"update-ref 를 씀: {argv}"

    @staticmethod
    def start_with(match, action) -> tuple[list[list[str]], list[int]]:
        """기록하면서, `match(하위 명령, 인자)` 가 처음 참인 실행 직전에 한 번 `action()` 을 부른다(경쟁 끼어들기).

        action 은 고정물 git(서브프로세스)으로 저장소를 바꾼다 — 실행기 기록에는 남지 않는다. 둘째 값은 불린 횟수."""
        import gbgit
        log: list[list[str]] = []
        fired: list[int] = []

        def hook(argv, env):
            log.append(list(argv))
            if not fired and match(*_sub(argv)):
                fired.append(1)
                action()
        gbgit.set_hook(hook)
        return log, fired


def sub_of(argv: list[str]) -> tuple[str, list[str]]:
    """실행 기록 한 줄의 (하위 명령, 인자)."""
    return _sub(argv)


def check_log(log) -> None:
    """쓰기 시험 공통 — 강제 표지 없음, `update-ref` 없음, `merge`(--abort 제외)는 늘 `--no-autostash`."""
    ArgvLog.assert_no_force(log)
    ArgvLog.assert_no_update_ref(log)
    for argv in ArgvLog.merges(log):
        assert "--no-autostash" in argv, argv


# ---------------------------------------------------------------- 선택 업데이트 고정물

UPDATE_MIX = ("feature", "side", "conflict", "dv", "nou", "localup", "wtf", "main")


def prepare_update_mix(s: Scene, *, unicode: bool = False) -> list[str]:
    """시나리오 5 준비 — 갈라짐(dv)·앞섬(conflict)·upstream 없음(nou)·로컬 upstream(localup)·다른 worktree
    체크아웃(wtf)·현재(main), 그리고 원격이 feature·main(·dv) 에 새 커밋을 올린다(work 는 아직 안 가져옴).
    `unicode` 면 `feat/한글`(원격에 새 커밋 하나)을 더한다. 고를 브랜치의 짧은 이름 목록을 돌려준다."""
    env, seed, work = s.env, s.seed, s.work
    names = list(UPDATE_MIX) + (["feat/한글"] if unicode else [])
    git(env, seed, "branch", "dv", "main")
    git(env, seed, "push", "-q", "origin", "dv")
    if unicode:
        git(env, seed, "branch", "feat/한글", "main")
        git(env, seed, "push", "-q", "origin", "feat/한글")
    git(env, work, "fetch", "-q", "origin")
    git(env, work, "branch", "-q", "--track", "dv", "origin/dv")
    if unicode:
        git(env, work, "branch", "-q", "--track", "feat/한글", "origin/feat/한글")
    for b, f in (("dv", "dvl.txt"), ("conflict", "cl.txt")):     # 로컬에만 있는 커밋
        git(env, work, "checkout", "-q", b)
        commit_file(env, work, f, b + " local")
    git(env, work, "checkout", "-q", "main")
    git(env, work, "branch", "-q", "nou")
    git(env, work, "branch", "-q", "--track", "localup", "main")
    git(env, s.wt, "checkout", "-q", "-b", "wtf", "origin/feature")
    for b, f in (("dv", "dvr.txt"), ("feature", "feat.txt")) + ((("feat/한글", "u.txt"),) if unicode else ()):
        git(env, seed, "checkout", "-q", b)
        commit_file(env, seed, f, b + " remote")
        git(env, seed, "push", "-q", "origin", b)
    git(env, seed, "checkout", "-q", "main")
    commit_file(env, seed, "mr.txt", "main remote")
    git(env, seed, "push", "-q", "origin", "main")
    return names


# ---------------------------------------------------------------- HTTP 층(gbpage) 고정물

REG_KEY = "edge"               # 등록 저장소 키 — `r:edge` = scene.work, 작업 폴더 `w:wt` = scene.wt


@pytest.fixture
def page_scene(scene, monkeypatch):
    """`scene` 을 작업대 목록에 물린다 — 등록 저장소 `r:edge`(work, 기준 main)와 작업 폴더 `w:wt`(work 의 worktree).
    work 는 등록 경로와 실제 폴더가 같아 작업 폴더 갈래에서 빠진다."""
    import gbrepos
    monkeypatch.setattr(gbrepos, "configured",
                        lambda: ({REG_KEY: {"path": str(scene.work), "base": "main"}}, [str(scene.tmp / "repos")]))
    return scene


SOLO_KEY = "w:solo-wt"          # 등록 저장소와 공통 폴더를 나누지 않는 작업 폴더(`solo_scene`)


@pytest.fixture
def solo_scene(page_scene):
    """지우기·되살리기 장면 — 등록 저장소와 git 공통 폴더를 나누지 않는 작업 폴더.

    `w:wt` 는 `r:edge` 의 linked worktree 라 브랜치 ref 를 함께 써서 등록 저장소로 친다(지우기 403). 그래서 같은 원격의 따로 된
    clone `repos/solo`(main 체크아웃, 추적 브랜치 셋)와 그 worktree `repos/solo-wt`(`wtbranch` @ main, 키 `w:solo-wt`)를 더 짓고,
    돌려주는 Scene 의 `work`·`wt` 를 그 둘로 바꾼다. 등록 저장소 `r:edge` 는 그대로 page_scene 의 work 다."""
    solo, swt = add_solo(page_scene)
    return page_scene._replace(work=solo, wt=swt)


def add_solo(s: Scene) -> tuple[Path, Path]:
    """`solo_scene` 의 두 폴더(`repos/solo`·`repos/solo-wt`)를 지어 (solo, solo-wt) 를 돌려준다. page_scene 을 그대로 쓰면서
    「등록 저장소와 상관없는 작업 폴더」가 하나 더 필요한 시험이 부른다."""
    repos = s.tmp / "repos"
    solo, swt = repos / "solo", repos / "solo-wt"
    git(s.env, repos, "clone", "-q", str(s.remote), str(solo))
    for b in ("feature", "side", "conflict"):
        git(s.env, solo, "branch", "-q", "--track", b, "origin/" + b)
    git(s.env, solo, "worktree", "add", "-q", "-b", "wtbranch", str(swt), "main")
    git(s.env, solo, "config", "user.name", "Tester")
    git(s.env, solo, "config", "user.email", "t@x")
    return solo, swt


def _as_lists(fields: dict) -> dict:
    """`parse_qs` 꼴 — 값은 늘 목록. None 은 빼고, 목록은 그대로 둔다."""
    return {k: (v if isinstance(v, list) else [v]) for k, v in fields.items() if v is not None}


def api_get(path: str, **q):
    """`gbpage.api_get` → (코드, JSON 본문)."""
    import json
    import gbpage
    code, body, ctype = gbpage.api_get(path, _as_lists(q))
    assert ctype == "application/json; charset=utf-8"
    return code, json.loads(body)


def api_post(path: str, fields: dict | None = None):
    """`gbpage.api_post` → (코드, JSON 본문). 폼 토큰 검사는 콘솔 어댑터 몫이라 자리만 싣는다."""
    import json
    import gbpage
    code, body, ctype = gbpage.api_post(path, {"token": ["T"], **_as_lists(fields or {})})
    assert ctype == "application/json; charset=utf-8"
    return code, json.loads(body)


def fake_sessions(monkeypatch, *cwds) -> None:
    """세션 등록부를 cwd 행들로 바꾼다(예비 아님)."""
    import sessguard
    import sessionlist
    rows = [{"bg": f"s{i}", "cwd": str(c), "spare": False} for i, c in enumerate(cwds)]
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: rows)
    monkeypatch.setattr(sessionlist, "job_state", lambda bg: None)
