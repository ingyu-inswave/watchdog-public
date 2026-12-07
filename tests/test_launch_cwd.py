"""팀 콘솔 P1(이슈 #1153) Task 7 · P2(이슈 #1155) Task 10 — `repos.launch_cwd`: 발사 자리는 등록 저장소다.

순서: 이슈에 연결된 프로젝트(연결 순서)의 `default_repo` → site `merge.default_repo` → `config.MERGE_REPO_DEFAULT`.
못 풀면 폴백 자리로 떨어지지 않고 `repos.NoLaunchRepo` 로 거절한다(하위 설계 3 의 6절 3·4, P1 잔여 ②) —
그 글이 곧 사람에게 보일 사유다."""
import ast
import os
import pathlib
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402
import helpers  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402

WD = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _real_launch_cwd(monkeypatch):
    """이 파일은 진짜 판정을 잰다 — 루트 conftest 의 발사 자리 대역(`_fake_launch_cwd`)을 걷는다. 폴더 신뢰는 있는 것으로 둔다
    (신뢰가 없을 때는 `tests/test_repo_pick.py`)."""
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: True)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _site(monkeypatch, value):
    real = config._site
    monkeypatch.setattr(config, "_site",
                        lambda d, default: value if d == "merge.default_repo" else real(d, default))


def _dir(tmp_path, name):
    p = tmp_path / name
    p.mkdir(exist_ok=True)
    return str(p)


def _reg(conn, key, path, *, executor="local", enable=True):
    repos.add(conn, key, github="o/" + key, base="develop")
    if path is not None:
        repos.bind(conn, key, executor, path)
    if not enable:
        repos.set_enabled(conn, key, False)


def _issue(conn, *project_keys):
    iid = tracker.create(conn, "발사 자리 시험", size="S")
    pids = [tracker.project_get(conn, k)["id"] for k in project_keys]
    assert tracker.set_issue_projects(conn, iid, pids) is True
    return iid


def _refused(fn, *a, **kw):
    with pytest.raises(repos.NoLaunchRepo) as ei:
        fn(*a, **kw)
    return str(ei.value)


# ------------------------------------------------------------------ 고르기

def test_project_default_repo_wins(conn, monkeypatch, tmp_path):
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    _reg(conn, "repo-a", _dir(tmp_path, "a"))
    _reg(conn, "repo-b", _dir(tmp_path, "b"))
    tracker.project_create(conn, "proj-a", "A")   # 이름순으로 앞
    tracker.project_create(conn, "proj-b", "B")
    repos.set_default(conn, "proj-a", "repo-a")
    repos.set_default(conn, "proj-b", "repo-b")
    iid = _issue(conn, "proj-b", "proj-a")        # 연결 순서 B, A
    assert repos.launch_cwd(conn, iid) == str(tmp_path / "b")


def test_project_without_default_is_skipped(conn, tmp_path):
    _reg(conn, "repo-a", _dir(tmp_path, "a"))
    tracker.project_create(conn, "proj-a", "A")
    tracker.project_create(conn, "proj-b", "B")
    repos.set_default(conn, "proj-b", "repo-a")
    iid = _issue(conn, "proj-a", "proj-b")        # 첫 프로젝트는 기본 저장소가 없다
    assert repos.launch_cwd(conn, iid) == str(tmp_path / "a")


def test_site_default_repo(conn, monkeypatch, tmp_path):
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    assert repos.launch_cwd(conn) == str(tmp_path / "site")
    iid = _issue(conn)                            # 프로젝트가 없어도 site 기본으로 간다
    assert repos.launch_cwd(conn, iid) == str(tmp_path / "site")


def test_tilde_path_is_checked_expanded_and_returned_as_bound(conn, monkeypatch, tmp_path):
    """`~` 는 대상 셸이 확장한다(`build_argv`) — 돌려주는 값은 묶인 글자 그대로, 있는지는 확장해 잰다."""
    monkeypatch.setenv("HOME", str(tmp_path))
    _dir(tmp_path, "proj")
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", "~/proj")
    assert repos.launch_cwd(conn) == "~/proj"


def test_repo_tag_beats_project_and_site(conn, monkeypatch, tmp_path):
    """이슈 태그 `repo:<키>` 가 프로젝트·site 기본값보다 먼저다(이슈 #1709) — 프로젝트 연결이 0건이라 claude-home
    이슈 세션도 site 기본값(edge)에서 떴다."""
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    _reg(conn, "repo-a", _dir(tmp_path, "a"))
    _reg(conn, "home", _dir(tmp_path, "home"))
    tracker.project_create(conn, "proj-a", "A")
    repos.set_default(conn, "proj-a", "repo-a")
    iid = _issue(conn, "proj-a")
    tracker.update(conn, iid, tags="관제소, repo: home ,repo:repo-a")   # 앞뒤 공백은 지우고 첫 번째가 이긴다
    assert repos.repo_key_for(conn, iid) == "home"
    assert repos.launch_cwd(conn, iid) == str(tmp_path / "home")


def test_blank_repo_tag_is_ignored(conn, monkeypatch, tmp_path):
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    iid = _issue(conn)
    tracker.update(conn, iid, tags="repo:,repo: ,wait:push")
    assert repos.repo_key_for(conn, iid) == "sitekey"


def test_no_repo_tag_keeps_the_old_order(conn, monkeypatch, tmp_path):
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    iid = _issue(conn)
    tracker.update(conn, iid, tags="관제소,repository")                   # `repo:` 꼴이 아니면 태그가 아니다
    assert repos.repo_key_for(conn, iid) == "sitekey"


def test_unknown_repo_tag_refuses_launch(conn, monkeypatch, tmp_path):
    """키가 등록됐는지는 `repo_key_for` 가 안 본다 — `launch_cwd` 가 fail-closed 로 거절한다(기본값으로 눕지 않는다)."""
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    iid = _issue(conn)
    tracker.update(conn, iid, tags="repo:ghost")
    msg = _refused(repos.launch_cwd, conn, iid)
    assert "ghost" in msg and "등록되지 않았다" in msg


# ------------------------------------------------------------------ 거절

def test_no_registry_refuses(conn):
    msg = _refused(repos.launch_cwd, conn)
    assert "등록된 저장소가 없다" in msg and "watchdog repo add" in msg
    assert "watchdog repo bind" in msg
    assert "watchdog repo add" in _refused(repos.launch_cwd, conn, _issue(conn))


def test_empty_key_refuses(conn, monkeypatch):
    """키를 하나도 못 풀어도(플러그인 행도 site 값도 없다) 같은 안내다."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "")
    msg = _refused(repos.launch_cwd, conn)
    assert "등록된 저장소가 없다" in msg and "watchdog repo add" in msg


def test_unregistered_key_with_other_repos_names_the_key(conn, monkeypatch, tmp_path):
    _reg(conn, "repo-a", _dir(tmp_path, "a"))
    _site(monkeypatch, "ghost")
    msg = _refused(repos.launch_cwd, conn)
    assert "ghost" in msg and "watchdog repo add" in msg


def test_disabled_repo_refuses(conn, monkeypatch, tmp_path):
    _reg(conn, "off-repo", _dir(tmp_path, "off"), enable=False)
    tracker.project_create(conn, "proj-a", "A")
    repos.set_default(conn, "proj-a", "off-repo")
    assert _refused(repos.launch_cwd, conn, _issue(conn, "proj-a")) == "저장소 off-repo 가 꺼져 있다"
    _site(monkeypatch, "off-repo")
    assert _refused(repos.launch_cwd, conn) == "저장소 off-repo 가 꺼져 있다"


def test_unbound_executor_refuses(conn, monkeypatch, tmp_path):
    _reg(conn, "unbound", None)
    tracker.project_create(conn, "proj-b", "B")
    repos.set_default(conn, "proj-b", "unbound")
    msg = _refused(repos.launch_cwd, conn, _issue(conn, "proj-b"))
    assert msg == "이 실행기에 unbound 저장소가 없다 — watchdog repo bind <경로>"
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    msg = _refused(repos.launch_cwd, conn, executor_id="other")    # 다른 실행기엔 묶지 않았다
    assert msg == "이 실행기에 sitekey 저장소가 없다 — watchdog repo bind <경로>"


def test_blank_local_path_refuses(conn, monkeypatch):
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", "")
    assert "이 실행기에 sitekey 저장소가 없다" in _refused(repos.launch_cwd, conn)


def test_launch_refused_when_bound_path_missing(conn, monkeypatch, tmp_path):
    """묶인 경로가 사라졌으면 없는 디렉터리에서 뜨지 않고 사유를 말하며 거절한다(P1 잔여 ②)."""
    _site(monkeypatch, "sitekey")
    path = _dir(tmp_path, "gone")
    _reg(conn, "sitekey", path)
    assert repos.launch_cwd(conn) == path
    os.rmdir(path)
    msg = _refused(repos.launch_cwd, conn)
    assert msg == f"묶인 경로가 없다: {path} — watchdog repo bind {path} 로 다시 묶어라"


def test_other_executor_path_is_not_checked_locally(conn, monkeypatch):
    """원격 실행기의 경로는 그 머신 것이다 — 이 머신에 없다고 거절하지 않는다."""
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", "/no/such/remote/path", executor="other")
    assert repos.launch_cwd(conn, executor_id="other") == "/no/such/remote/path"


def test_no_fallback_argument():
    import inspect
    for fn in (repos.launch_cwd, repos.launch_cwd_open):
        assert "fallback" not in inspect.signature(fn).parameters, fn.__name__


# ------------------------------------------------------------------ 연결 없는 자리

def test_open_variant_uses_registry_and_closes(monkeypatch, tmp_path):
    c = tracker.connect()
    try:
        _site(monkeypatch, "sitekey")
        _reg(c, "sitekey", _dir(tmp_path, "site"))
    finally:
        c.close()
    assert repos.launch_cwd_open() == str(tmp_path / "site")


def test_open_variant_refuses_without_registry():
    assert "watchdog repo add" in _refused(repos.launch_cwd_open)


def test_open_variant_refuses_when_db_unreadable(monkeypatch):
    import sqlite3

    def boom():
        raise sqlite3.OperationalError("unable to open database file")
    monkeypatch.setattr(tracker, "connect", boom)
    msg = _refused(repos.launch_cwd_open)
    assert msg.startswith("등록 표를 못 읽었다 — ") and "unable to open" in msg


# ------------------------------------------------------------------ 호출 자리

def test_call_site_gets_registered_path(conn, monkeypatch, tmp_path):
    """재해석 발사(`issues._launch_reinterpret`)가 이슈의 프로젝트 기본 저장소 경로로 뜬다."""
    import dispatch
    import issues
    _reg(conn, "repo-a", _dir(tmp_path, "a"))
    tracker.project_create(conn, "proj-a", "A")
    repos.set_default(conn, "proj-a", "repo-a")
    iid = _issue(conn, "proj-a")
    seen = {}

    def fake(prompt, seq, **kw):
        seen.update(kw)
        return ("n", 0, "ok")
    monkeypatch.setattr(dispatch, "run_claude", fake)
    issues._launch_reinterpret(conn, tracker.get(conn, iid))
    assert seen["cwd"] == str(tmp_path / "a")


def test_issue_launch_shows_refusal(conn, monkeypatch):
    """등록 0 에서 이슈 발사 — `run_claude` 를 부르지 않고 거절 사유를 화면 글로 낸다."""
    import dispatch
    import issues
    calls = []
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: calls.append(1) or ("n", 0, "ok"))
    iid = _issue(conn)
    msg = issues._launch_reinterpret(conn, tracker.get(conn, iid))
    assert calls == []
    assert msg.startswith("발사하지 못했다: 등록된 저장소가 없다") and "watchdog repo add" in msg
    line = issues._auto_launch(conn, iid, {}, auto_next=False, why="시험")
    assert calls == []
    # 아무것도 안 떴다는 확정이다 — `launch-blocked`(「떠 있을 수도 있다」가 아니다), 선점 되돌림 잣대도 그렇게 본다
    assert line.startswith("launch-blocked: 등록된 저장소가 없다"), line
    assert "떠 있을 수도" not in line
    assert issues._spawn_ruled_out(line) is True
    assert any(t.startswith("[발사 자리 거절] 등록된 저장소가 없다")
               for t in (e["text"] for e in tracker.logs(conn, iid)))


def test_manual_launch_refusal_says_nothing_launched(conn, monkeypatch):
    """수동 발사 화면 — 발사 자리 거절은 「세션이 떠 있을 수도 있다」가 아니라 「세션은 뜨지 않았다」다."""
    import dispatch
    import issues
    import preflight
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: pytest.fail("거절이면 run_claude 를 부르지 않는다"))
    iid = tracker.create(conn, "이슈", body=issues.apply_milestone("본문", "계획"), size="M")
    code, page, loc = issues.handle_session_launch(iid, {"token": ["T"]})
    assert code == 409 and loc == ""
    assert "발사를 거절했다" in page and "등록된 저장소가 없다" in page
    assert "세션은 뜨지 않았다" in page and "떠 있을 수도" not in page
    assert tracker.get(conn, iid)["state"] == "open", "거절이면 진행으로 안 넘어간다"


def test_coord_and_claude_run_refuse(conn, monkeypatch):
    """`try` 밖 두 자리 — 예외를 새지 않고 실패 줄·페이지를 낸다."""
    import console
    import coord
    import dispatch
    calls = []
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: calls.append(1) or ("n", 0, "ok"))
    iid = tracker.create(conn, "조정 시험", size="S")
    ok, line = coord._launch_new(conn, iid, who="me", text="t", model="", effort="", gen=1,
                                 why="시험", run=None, registry={})
    assert ok is False and line.startswith("launch-failed: 등록된 저장소가 없다"), line
    monkeypatch.setattr(console, "_read_token", lambda: "T")
    code, html = console.handle_claude_run("T", "do stuff")
    assert code == 200 and "실패: 등록된 저장소가 없다" in html
    assert calls == []


def test_batch_session_refusal_does_not_consume(monkeypatch):
    """배치 세션 잡 — 거절은 실패 한 줄이고 슬롯을 태우지 않는다(정의가 깨진 잡과 같은 계약)."""
    import batch
    calls = []
    monkeypatch.setattr(batch.dispatch, "run_claude", lambda *a, **kw: calls.append(1) or ("n", 0, "ok"))
    monkeypatch.setitem(batch.CATALOG, "fake-sess", {"action": "session", "payload": "p"})
    job = {"id": 7, "key": "fake-sess", "catalog_key": "fake-sess", "repo_key": "",
           "model": "", "effort": ""}
    ok, detail, consume = batch._launch(job, {"id": None, "dow": "*", "at": "18:00"})
    assert (ok, consume, calls) == (False, False, [])
    assert detail.startswith("등록된 저장소가 없다")


# ------------------------------------------------------------------ 걷기

CORE_FILES = sorted(p for p in WD.glob("*.py")) + sorted((WD / "plugins" / "meetings").glob("*.py"))


def test_no_unattended_cwd_left():
    """폴백 상수 `UNATTENDED_CWD` 가 핵심 파일과 회의록 플러그인 어디에도 이름으로 없고, 설정 `launch.cwd` 도 없다."""
    import defaults
    assert CORE_FILES, "훑을 파일이 0 이면 그물이 아니다"
    hits = []
    for p in CORE_FILES:
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            name = (n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute) else None)
            if name == "UNATTENDED_CWD":
                hits.append(f"{p.relative_to(WD)}:{n.lineno}")
    assert hits == []
    with pytest.raises(KeyError):
        defaults.spec("launch.cwd")
