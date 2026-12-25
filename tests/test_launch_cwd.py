"""팀 콘솔 P1(이슈 #1153) Task 7 · P2(이슈 #1155) Task 10 — `repos.launch_cwd`: 발사 자리는 등록 저장소다.

순서: 이슈 태그 `repo:<키>` → 이슈에 연결된 프로젝트(연결 순서)의 `default_repo` → 그 밖은 「안 정함」(빈 키 — 사이트 기본으로
떨어지지 않는다, 이슈 #20179 판 2).
못 풀면 폴백 자리로 떨어지지 않고 `repos.NoLaunchRepo` 로 거절한다(하위 설계 3 의 6절 3·4, P1 잔여 ②) —
그 글이 곧 사람에게 보일 사유다. 이슈 없는 발사는 사이트 기본이 아니라 부른 쪽이 준 저장소(`repo=`)나 「저장소 없음」의
중립 작업 폴더(`config.NEUTRAL_DIR`)에서 뜬다(이슈 #20179) — 등록 표의 판정을 재는 시험은 그래서 이슈를 지나 부른다."""
import ast
import inspect
import json
import os
import pathlib
import socket
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402
import helpers  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402

WD = pathlib.Path(__file__).resolve().parent.parent
_REAL_TRUSTED = repos.trusted          # 아래 autouse 가 덮기 전 — 신뢰 판정 자체를 재는 시험이 되돌린다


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


def _tagged(conn, key):
    """`repo:<key>` 꼬리표를 단 이슈 — 프로젝트 없이 그 저장소로 풀린다."""
    iid = _issue(conn)
    tracker.update(conn, iid, tags=repos.REPO_TAG_PREFIX + key)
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


def test_tilde_path_is_checked_expanded_and_returned_as_bound(conn, monkeypatch, tmp_path):
    """`~` 는 대상 셸이 확장한다(`build_argv`) — 돌려주는 값은 묶인 글자 그대로, 있는지는 확장해 잰다."""
    monkeypatch.setenv("HOME", str(tmp_path))
    _dir(tmp_path, "proj")
    _reg(conn, "sitekey", "~/proj")
    assert repos.launch_cwd(conn, _tagged(conn, "sitekey")) == "~/proj"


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
    assert repos.repo_key_for(conn, iid) == ""                            # 「안 정함」 — site 기본이 아니다


def test_non_repo_tag_is_undecided(conn, monkeypatch, tmp_path):
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    iid = _issue(conn)
    tracker.update(conn, iid, tags="관제소,repository")                   # `repo:` 꼴이 아니면 태그가 아니다
    assert repos.repo_key_for(conn, iid) == ""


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
    msg = _refused(repos.launch_cwd, conn, _tagged(conn, "edge"))
    assert "등록된 저장소가 없다" in msg and "watchdog repo add" in msg
    assert "watchdog repo bind" in msg


def test_undecided_issue_refuses_with_undecided_repo(conn, monkeypatch, tmp_path):
    """꼬리표·프로젝트 기본이 없는 이슈는 「안 정함」이다 — 사이트 기본이 등록·묶여 있어도 거기서 뜨지 않고 `UndecidedRepo` 로
    거절한다(이슈 #20179 판 2). 그 글이 사람에게 보일 사유이고 `why` 는 저장소 이름을 따로 말하는 화면의 짧은 까닭이다."""
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    iid = _issue(conn)
    assert repos.repo_key_for(conn, iid) == ""
    with pytest.raises(repos.UndecidedRepo) as e:
        repos.launch_cwd(conn, iid)
    assert isinstance(e.value, repos.NoLaunchRepo)
    assert str(e.value) == repos.UNDECIDED_TEXT == "저장소를 안 정한 이슈다 — 이슈 정보에서 저장소를 고른다"
    assert e.value.why == repos.UNDECIDED == "저장소를 안 정했다"


def test_empty_key_is_undecided_even_without_registry(conn, monkeypatch):
    """등록이 0 이고 사이트 기본도 없어도 빈 키는 「안 정함」이다 — 「저장소 없음」(`repo:none`)을 고를 길이 늘 있다."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "")
    with pytest.raises(repos.UndecidedRepo):
        repos.launch_cwd(conn, _issue(conn))
    with pytest.raises(repos.UndecidedRepo):
        repos.launch_path(conn, "")


def test_unregistered_key_with_other_repos_names_the_key(conn, monkeypatch, tmp_path):
    _reg(conn, "repo-a", _dir(tmp_path, "a"))
    msg = _refused(repos.launch_cwd, conn, _tagged(conn, "ghost"))
    assert "ghost" in msg and "watchdog repo add" in msg


def test_disabled_repo_refuses(conn, monkeypatch, tmp_path):
    _reg(conn, "off-repo", _dir(tmp_path, "off"), enable=False)
    tracker.project_create(conn, "proj-a", "A")
    repos.set_default(conn, "proj-a", "off-repo")
    assert _refused(repos.launch_cwd, conn, _issue(conn, "proj-a")) == "저장소 off-repo 가 꺼져 있다"
    assert _refused(repos.launch_cwd, conn, _tagged(conn, "off-repo")) == "저장소 off-repo 가 꺼져 있다"


def test_unbound_executor_refuses(conn, monkeypatch, tmp_path):
    _reg(conn, "unbound", None)
    tracker.project_create(conn, "proj-b", "B")
    repos.set_default(conn, "proj-b", "unbound")
    msg = _refused(repos.launch_cwd, conn, _issue(conn, "proj-b"))
    assert msg == f"이 실행기({socket.gethostname()})에 unbound 저장소가 없다 — watchdog repo bind <경로>"
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    msg = _refused(repos.launch_cwd, conn, _tagged(conn, "unbound"), executor_id="other")    # 두 PC 어디에도 묶지 않았다
    assert msg == "other 에 unbound 저장소가 없다 — watchdog repo bind <경로>"


def test_blank_local_path_refuses(conn, monkeypatch):
    _reg(conn, "sitekey", "")
    assert "에 sitekey 저장소가 없다" in _refused(repos.launch_cwd, conn, _tagged(conn, "sitekey"))


def test_launch_refused_when_bound_path_missing(conn, monkeypatch, tmp_path):
    """묶인 경로가 사라졌으면 없는 디렉터리에서 뜨지 않고 사유를 말하며 거절한다(P1 잔여 ②)."""
    path = _dir(tmp_path, "gone")
    _reg(conn, "sitekey", path)
    iid = _tagged(conn, "sitekey")
    assert repos.launch_cwd(conn, iid) == path
    os.rmdir(path)
    msg = _refused(repos.launch_cwd, conn, iid)
    assert msg == f"묶인 경로가 없다({socket.gethostname()}): {path} — watchdog repo bind {path} 로 다시 묶어라"


def test_refusal_names_the_pc(conn, monkeypatch):
    """거절 글은 어느 PC 가 거절했는지 싣는다(이슈 #20468) — 「이 PC」는 어디서나 id 가 `local` 이라 호스트 이름이다.
    같은 계정으로 붙은 PC 둘의 거절 줄이 팀 이슈 기록으로 섞여도 갈린다."""
    monkeypatch.setattr(repos.socket, "gethostname", lambda: "laptop-b")
    _reg(conn, "edge", "")
    assert _refused(repos.launch_cwd, conn, _tagged(conn, "edge")) == \
        "이 실행기(laptop-b)에 edge 저장소가 없다 — watchdog repo bind <경로>"
    assert repos.executor_label("pc-lg") == "pc-lg"
    monkeypatch.setattr(repos.socket, "gethostname", lambda: "")
    assert repos.executor_label("local") == "local"


def test_other_executor_path_is_not_checked_locally(conn, monkeypatch):
    """다른 PC 의 경로는 그 PC 가 알려 온 것으로 본다(이슈 #20676) — 이 머신에 없다고 거절하지 않고, 못 들었으면 「없다」가 아니라 기다린다."""
    _reg(conn, "sitekey", "/no/such/remote/path", executor="other")
    with pytest.raises(repos.FarUnready):
        repos.launch_cwd(conn, _tagged(conn, "sitekey"), executor_id="other")
    monkeypatch.setattr(repos.mirror, "places", lambda pc: (frozenset({"/no/such/remote/path"}),) * 2)
    assert repos.launch_cwd(conn, _tagged(conn, "sitekey"), executor_id="other") == "/no/such/remote/path"


def test_no_fallback_argument():
    import inspect
    for fn in (repos.launch_cwd, repos.launch_cwd_open):
        assert "fallback" not in inspect.signature(fn).parameters, fn.__name__


# ------------------------------------------------------------------ 연결 없는 자리

def test_open_variant_uses_registry_and_closes(monkeypatch, tmp_path):
    c = tracker.connect()
    try:
        _reg(c, "sitekey", _dir(tmp_path, "site"))
        iid = _tagged(c, "sitekey")
    finally:
        c.close()
    assert repos.launch_cwd_open(iid) == str(tmp_path / "site")
    assert repos.launch_cwd_open(repo="sitekey") == str(tmp_path / "site")
    assert repos.launch_cwd_open() == config.NEUTRAL_DIR       # 이슈도 저장소도 없으면 사이트 기본이 아니다


def test_open_variant_refuses_without_registry():
    assert "watchdog repo add" in _refused(repos.launch_cwd_open, repo="ghost")


def test_open_variant_refuses_when_db_unreadable(monkeypatch):
    import sqlite3

    def boom():
        raise sqlite3.OperationalError("unable to open database file")
    monkeypatch.setattr(tracker, "connect", boom)
    msg = _refused(repos.launch_cwd_open)
    assert msg.startswith("등록 표를 못 읽었다 — ") and "unable to open" in msg
    assert _refused(repos.launch_cwd_open, repo="sitekey").startswith("등록 표를 못 읽었다 — ")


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
    iid = _tagged(conn, "edge")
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
    iid = tracker.create(conn, "이슈", body=issues.apply_milestone("본문", "계획"), size="M", tags="repo:edge")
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
    iid = tracker.create(conn, "조정 시험", size="S", tags="repo:edge")
    ok, line = coord._launch_new(conn, iid, who="me", text="t", model="", effort="", gen=1,
                                 why="시험", run=None, registry={})
    assert ok is False and line.startswith("launch-failed: 등록된 저장소가 없다"), line
    monkeypatch.setattr(console, "_read_token", lambda: "T")
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)
    code, html = console.handle_claude_run("T", "do stuff")         # 이슈 없는 발사 — 중립 작업 폴더의 거절
    assert code == 200 and "실패: 중립 작업 폴더의 폴더 신뢰가 없다" in html
    assert calls == []


def test_batch_session_refusal_does_not_consume(monkeypatch):
    """배치 세션 잡 — 거절은 실패 한 줄이고 슬롯을 태우지 않는다(정의가 깨진 잡과 같은 계약)."""
    import batch
    calls = []
    monkeypatch.setattr(batch.dispatch, "run_claude", lambda *a, **kw: calls.append(1) or ("n", 0, "ok"))
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)
    monkeypatch.setitem(batch.CATALOG, "fake-sess", {"action": "session", "payload": "p"})
    job = {"id": 7, "key": "fake-sess", "catalog_key": "fake-sess", "repo_key": "",
           "model": "", "effort": ""}
    ok, detail, consume = batch._launch(job, {"id": None, "dow": "*", "at": "18:00"})
    assert (ok, consume, calls) == (False, False, [])
    assert detail.startswith("중립 작업 폴더의 폴더 신뢰가 없다")


# ------------------------------------------------------------------ 저장소 없음(이슈 #20179)

def _neutral(monkeypatch, tmp_path):
    """중립 작업 폴더를 아직 없는 임시 자리로 — 진짜 `~/.watchdog/no-repo` 를 건드리지 않는다."""
    p = str(tmp_path / "neutral" / "no-repo")
    monkeypatch.setattr(config, "NEUTRAL_DIR", p)
    return p


def test_no_repo_marker_is_none_and_reserved(conn):
    """표지는 `repo:none` 이고 `none` 은 예약어다 — 등록 키로 받으면 「저장소 없음」 태그가 그 저장소로 읽힌다.
    대소문자만 다른 키도 막는다(태그 거르기가 대소문자를 안 가린다)."""
    import repo_add
    assert repos.NO_REPO == "none" and repos.REPO_TAG_PREFIX + repos.NO_REPO == "repo:none"
    assert repos.KEY_RE.match("none"), "정규식은 통과한다 — 그래서 예약어로 따로 막는다"
    for key in ("none", "None", "NONE"):
        with pytest.raises(ValueError):
            repos.add(conn, key, github="o/" + key, base="main")
        assert "저장소 없음" in repo_add._key_refusal(key, [])
    assert repos.rows(conn) == []
    assert repo_add._key_refusal("nonesuch", []) == ""


def test_no_repo_launches_in_the_neutral_folder_without_the_registry(conn, monkeypatch, tmp_path):
    """등록 표를 보지 않는다(등록 0 이어도 뜬다). 폴더가 없으면 만든다."""
    path = _neutral(monkeypatch, tmp_path)
    assert not os.path.exists(path)
    assert repos.launch_path(conn, repos.NO_REPO) == path
    assert os.path.isdir(path)
    assert repos.launch_path(conn, repos.NO_REPO) == path       # 있어도 그대로


def test_no_repo_read_path_does_not_create_the_folder(conn, monkeypatch, tmp_path):
    """뜰 수 있나만 재는 읽기 길(`make=False` — 이슈 화면의 판정 `repo_pick.neutral`, 카드 보기)은 폴더를 만들지 않는다(이슈 #20332).
    폴더 신뢰는 경로로 재니 없는 폴더여도 답이 같고, 실제로 띄우는 길이 그때 만든다."""
    path = _neutral(monkeypatch, tmp_path)
    assert repos.launch_path(conn, repos.NO_REPO, make=False) == path
    assert not os.path.exists(path)
    import repo_pick
    assert repo_pick.neutral(conn)["can_launch"] is True and not os.path.exists(path)
    monkeypatch.setattr(repos, "trusted", _REAL_TRUSTED)
    cj = tmp_path / "claude.json"
    cj.write_text(json.dumps({"projects": {}}), encoding="utf-8")
    with pytest.raises(repos.NoLaunchRepo) as e:
        repos.launch_path(conn, repos.NO_REPO, claude_json=str(cj), make=False)
    assert e.value.why == "폴더 신뢰가 없다" and not os.path.exists(path)


def test_no_repo_refuses_without_folder_trust(conn, monkeypatch, tmp_path):
    path = _neutral(monkeypatch, tmp_path)
    monkeypatch.setattr(repos, "trusted", _REAL_TRUSTED)
    cj = tmp_path / "claude.json"
    cj.write_text(json.dumps({"projects": {}}), encoding="utf-8")
    with pytest.raises(repos.NoLaunchRepo) as e:
        repos.launch_path(conn, repos.NO_REPO, claude_json=str(cj))
    assert str(e.value) == (f"중립 작업 폴더의 폴더 신뢰가 없다: {path} — "
                            "PC 의 그 폴더에서 claude 를 한 번 실행해 신뢰를 골라라")
    assert e.value.why == "폴더 신뢰가 없다"
    cj.write_text(json.dumps({"projects": {os.path.realpath(path): {"hasTrustDialogAccepted": True}}}),
                  encoding="utf-8")
    assert repos.launch_path(conn, repos.NO_REPO, claude_json=str(cj)) == path


def test_no_repo_refuses_on_a_remote_executor(conn, monkeypatch, tmp_path):
    """중립 폴더는 이 PC 에만 있다 — 원격 실행기면 거절하고 이 PC 에 폴더도 만들지 않는다."""
    path = _neutral(monkeypatch, tmp_path)
    with pytest.raises(repos.NoLaunchRepo) as e:
        repos.launch_path(conn, repos.NO_REPO, executor_id="other")
    assert e.value.why == "중립 폴더는 이 PC 에만 있다"
    assert not os.path.exists(path)


def test_issueless_launch_goes_to_the_neutral_folder_not_the_site_default(conn, monkeypatch, tmp_path):
    """이슈 없는 발사는 사이트 기본(`merge.default_repo`)으로 떨어지지 않는다 — 부른 쪽이 `repo=` 로 저장소를
    밝히지 않으면 중립 작업 폴더다. 꼬리표 없는 이슈도 사이트 기본이 아니라 「안 정함」이다(판 2)."""
    path = _neutral(monkeypatch, tmp_path)
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    assert repos.launch_cwd(conn) == path
    assert repos.launch_cwd(conn, None) == path
    assert repos.launch_cwd(conn, repo=repos.NO_REPO) == path
    assert repos.launch_cwd(conn, repo="sitekey") == str(tmp_path / "site")
    with pytest.raises(repos.UndecidedRepo):
        repos.launch_cwd(conn, _issue(conn))
    assert repos.launch_cwd(conn, _tagged(conn, "sitekey")) == str(tmp_path / "site")
    assert "등록되지 않았다" in _refused(repos.launch_cwd, conn, repo="ghost")


def test_issue_and_repo_together_is_a_caller_bug(conn, monkeypatch, tmp_path):
    """이슈의 저장소는 이슈가 정한다 — 둘을 함께 주면 조용히 하나를 버리지 않고 ValueError."""
    _neutral(monkeypatch, tmp_path)
    with pytest.raises(ValueError):
        repos.launch_cwd(conn, _issue(conn), repo="sitekey")
    with pytest.raises(ValueError):
        repos.launch_cwd_open(1, repo="sitekey")


def test_no_repo_tag_launches_the_issue_in_the_neutral_folder(conn, monkeypatch, tmp_path):
    path = _neutral(monkeypatch, tmp_path)
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    iid = _issue(conn)
    tracker.update(conn, iid, tags="관제소,repo:none")
    assert repos.repo_key_for(conn, iid) == repos.NO_REPO
    assert repos.launch_cwd(conn, iid) == path


def test_launch_place_passes_repo_through(conn, monkeypatch, tmp_path):
    import dispatch
    path = _neutral(monkeypatch, tmp_path)
    _site(monkeypatch, "sitekey")
    _reg(conn, "sitekey", _dir(tmp_path, "site"))
    site = str(tmp_path / "site")
    assert dispatch.launch_place(conn, None, kind="oneshot") == (path, "")
    assert dispatch.launch_place(conn, None, repo="sitekey", kind="session") == (site, "")
    assert dispatch.launch_place_open(kind="oneshot") == (path, "")
    assert dispatch.launch_place_open(None, repo="sitekey", kind="session") == (site, "")


def test_repo_is_keyword_only_everywhere():
    import dispatch
    for fn in (repos.launch_cwd, repos.launch_cwd_open, dispatch.launch_place, dispatch.launch_place_open):
        p = inspect.signature(fn).parameters.get("repo")
        assert p is not None and p.kind is p.KEYWORD_ONLY and p.default is None, fn.__name__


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
