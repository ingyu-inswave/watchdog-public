"""팀 콘솔 P4 Task 14 고침 1 — 팀 모드 발사 자리는 고른 실행기의 저장소다(이슈 #1159 결함 D1).

팀 모드에서 발사 계열 일(`launch`·`session`·`oneshot`)을 넣는 자리는 갈 실행기를 먼저 고르고(`work.route`),
그 실행기에 묶인 저장소 경로를 `cwd` 로 싣는다(`repos.launch_cwd(executor_id=…)`). 콘솔 머신의 `local` 묶음을
보면 실행기 머신 경로가 아니고, 콘솔 머신에 묶음이 없으면 「이 실행기에 … 저장소가 없다」로 거절한다(끝에서 끝
확인 ① 이 그렇게 실패했다). 같은 실행기를 넣기에 넘겨 고르기가 두 번 따로 일어나지 않게 한다.

이 파일은 루트 conftest 의 발사 자리 대역(`_fake_launch_cwd`)을 걷고 진짜 판정을 쓴다 — 그 대역이 D1 을 가렸다.
격리: 진짜 세션 발사 없음(`dispatch.subprocess.run` 은 부르면 터진다), 임시 DB 만.
"""
import json
import os
import subprocess
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import batch
import config
import console
import dispatch
import helpers
import issues
import people
import repos
import sessowner
import sesstoken
import tracker
import work
from helpers import _REAL_RUN_CLAUDE

KEY = helpers.FAKE_MERGE_REPO_DEFAULT
EXEC_PATH = "/w/alice/work/repo"          # 실행기 머신의 경로 — 콘솔 머신에는 없다


@pytest.fixture(autouse=True)
def _real(monkeypatch):
    """진짜 발사 자리 판정과 진짜 `run_claude`(팀 모드는 일만 넣는다). subprocess 를 부르면 터진다."""
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    monkeypatch.setattr(dispatch, "run_claude", _REAL_RUN_CLAUDE)

    def _no_proc(*a, **kw):
        raise AssertionError(f"subprocess 금지: {a[:1]}")
    monkeypatch.setattr(dispatch, "subprocess",
                        types.SimpleNamespace(run=_no_proc, TimeoutExpired=subprocess.TimeoutExpired))
    yield
    auth.clear()


@pytest.fixture
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture
def team(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    tracker.connect().close()


def _executor(conn, login="alice", name="laptop", *, unattended=False, default=True):
    uid = people.add(conn, login, role="member")
    eid, _tok = people.executor_new(conn, uid, name)
    conn.execute("UPDATE executor SET hello=?, last_beat=?, unattended=? WHERE id=?",
                 (json.dumps({"max_sessions": 4, "wd_bin": "/opt/wd/bin"}), tracker._now(),
                  1 if unattended else 0, eid))
    if default:
        conn.execute("UPDATE user SET default_executor=? WHERE id=?", (eid, uid))
    conn.commit()
    return uid, eid


def _register(conn, eid, path=EXEC_PATH):
    """저장소를 등록하고 실행기 `eid` 에만 묶는다 — 콘솔 머신(`local`)에는 묶지 않는다(D1 의 조건)."""
    if repos.get(conn, KEY) is None:
        repos.add(conn, KEY, github=f"example-org/{KEY}", base="develop")
    repos.bind(conn, KEY, eid, path)


def _as(uid, via="cookie", **kw):
    auth.bind(auth.Principal(uid, "member", via, **kw))


def _works(conn, kind):
    rows = [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind=? ORDER BY id", (kind,))]
    for r in rows:
        r["payload"] = json.loads(r["payload"])
    return rows


# ── 사람이 누른 발사(끝에서 끝 확인 ① 의 자리) ────────────────────────────────────

def test_team_manual_launch_cwd_is_the_executors_binding(team, conn):
    uid, eid = _executor(conn)
    _register(conn, eid)
    iid = tracker.create(conn, "팀 발사", size="M")
    _as(uid)
    code, html, loc = issues.handle_session_launch(iid, {"pf_force": ["1"]})
    assert (code, html) == (200, "") and loc, html[:300]
    [w] = _works(conn, "launch")
    assert w["executor_id"] == eid
    assert w["payload"]["cwd"] == EXEC_PATH


def test_team_manual_launch_refuses_with_the_executors_reason(team, conn):
    """실행기에 저장소가 안 묶였으면 그 실행기의 사유로 거절한다 — 콘솔 머신에 묶여 있어도 그 경로로 넣지 않는다."""
    uid, eid = _executor(conn)
    repos.add(conn, KEY, github=f"example-org/{KEY}", base="develop")
    repos.bind(conn, KEY, "local", "/console/machine/repo")
    iid = tracker.create(conn, "팀 발사", size="M")
    _as(uid)
    code, html, loc = issues.handle_session_launch(iid, {"pf_force": ["1"]})
    assert code == 409 and not loc and f"실행기 {eid} 에 {KEY} 저장소 경로가 묶여 있지 않다" in html
    assert "그 실행기 머신에서" in html           # 고칠 자리는 실행기 머신이다(이슈 #1267 T2)
    assert _works(conn, "launch") == []


def _allow(conn, eid, allow):
    hello = json.loads(conn.execute("SELECT hello FROM executor WHERE id=?", (eid,)).fetchone()[0])
    conn.execute("UPDATE executor SET hello=? WHERE id=?", (json.dumps(dict(hello, allow_skip_perms=allow)), eid))
    conn.commit()


def test_team_manual_skip_perms_refused_before_enqueue_when_executor_disallows(team, conn):
    """이슈 #1315 — 권한 확인 생략 체크로 눌렀는데 갈 실행기가 무인 발사를 안 받으면(hello `allow_skip_perms` 거짓)
    일을 넣지 않고 사람 말로 거절한다 — 고칠 길 둘(체크 풀기·executor.toml)을 보인다."""
    uid, eid = _executor(conn)
    _register(conn, eid)
    _allow(conn, eid, False)
    iid = tracker.create(conn, "무인 발사", size="M")
    _as(uid)
    code, html, loc = issues.handle_session_launch(iid, {"pf_force": ["1"], "skip_perms": ["1"]})
    assert code == 409 and not loc
    assert "권한 확인 생략 발사를 받지 않는다" in html and "allow_skip_perms = true" in html and "체크를 풀고" in html
    assert _works(conn, "launch") == []
    # 체크를 풀면 그대로 넣는다
    code, html, loc = issues.handle_session_launch(iid, {"pf_force": ["1"]})
    assert (code, html) == (200, "") and loc
    [w] = _works(conn, "launch")
    assert w["payload"]["skip_perms"] is False


def test_team_manual_skip_perms_goes_through_when_executor_allows(team, conn):
    uid, eid = _executor(conn)
    _register(conn, eid)
    _allow(conn, eid, True)
    iid = tracker.create(conn, "무인 발사", size="M")
    _as(uid)
    code, html, loc = issues.handle_session_launch(iid, {"pf_force": ["1"], "skip_perms": ["1"]})
    assert (code, html) == (200, "") and loc
    [w] = _works(conn, "launch")
    assert w["payload"]["skip_perms"] is True


# ── 자동 이어발사 ─────────────────────────────────────────────────────────────────

def test_team_auto_launch_cwd_is_the_routed_executors_binding(team, conn, monkeypatch):
    uid, eid = _executor(conn)
    _register(conn, eid)
    iid = tracker.create(conn, "자동", size="M")
    monkeypatch.setattr(issues.preflight, "check_body", lambda body: ([], ""))
    _as(uid)
    line = issues._auto_launch(conn, iid, {"model": "opus", "ctx_max": 60}, why="시험")
    assert line.startswith("launched · queued #"), line
    [w] = _works(conn, "launch")
    assert (w["executor_id"], w["payload"]["cwd"]) == (eid, EXEC_PATH)


def test_team_auto_launch_follows_previous_executor_not_default(team, conn, monkeypatch):
    """사람 없는 이어지는 일은 앞 세션의 실행기로 간다(route ⑤) — 발사 자리도 그 실행기의 묶음이다."""
    _uid_a, ea = _executor(conn, "alice", "a-laptop")
    _uid_b, eb = _executor(conn, "bob", "b-laptop")
    _register(conn, ea, "/w/alice/repo")
    _register(conn, eb, "/w/bob/repo")
    iid = tracker.create(conn, "이어", size="M")
    tracker.add_session(conn, iid, "t", "", "0a0a0a0a", executor_id=eb)
    sessowner.claim(conn, "0a0a0a0a", eb)   # 기록 몫이 하는 귀속(R2-C1)
    monkeypatch.setattr(issues.preflight, "check_body", lambda body: ([], ""))
    line = issues._auto_launch(conn, iid, {"model": "opus", "ctx_max": 60}, why="시험")
    assert line.startswith("launched · queued #"), line
    [w] = _works(conn, "launch")
    assert (w["executor_id"], w["payload"]["cwd"]) == (eb, "/w/bob/repo")


# ── 1회성 발사(유지관리 실행기) ──────────────────────────────────────────────────

def test_team_oneshot_cwd_is_the_maint_executors_binding(team, conn):
    uid, eid = _executor(conn)
    _muid, mid = _executor(conn, "svc", "maint", unattended=True, default=False)
    _register(conn, eid, "/w/alice/repo")
    _register(conn, mid, "/srv/maint/repo")
    iid = tracker.create(conn, "재해석", size="M")
    _as(uid)
    assert issues._launch_reinterpret(conn, tracker.get(conn, iid)) is None
    [w] = _works(conn, "oneshot")
    assert (w["executor_id"], w["payload"]["cwd"]) == (mid, "/srv/maint/repo")


# ── 화면 /claude-run 과 배치 session 잡(연결 없는 자리) ───────────────────────────

def test_team_claude_run_cwd_is_the_executors_binding(team, conn, monkeypatch):
    uid, eid = _executor(conn)
    _register(conn, eid)
    monkeypatch.setattr(auth, "form_ok", lambda t: True)
    _as(uid)
    code, _html = console.handle_claude_run("t", "해 봐")
    assert code == 200
    [w] = _works(conn, "launch")
    assert (w["executor_id"], w["payload"]["cwd"]) == (eid, EXEC_PATH)


def test_team_batch_session_probe_and_launch_use_the_maint_binding(team, conn, monkeypatch):
    """배치 session 잡 — 사람이 「지금 실행」을 눌러도 저장소의 유지관리 실행기로 간다(route ②). 그 실행기를 그 사람이
    못 써도 고정한 실행기를 넣기에서 다시 거르지 않는다(고르기는 한 번)."""
    uid, eid = _executor(conn)
    _muid, mid = _executor(conn, "svc", "maint", unattended=True, default=False)
    _register(conn, mid, "/srv/maint/repo")
    _as(uid)
    assert dispatch.launch_place_open(kind="session") == ("/srv/maint/repo", mid)
    ok, line, _burn = batch._launch_session({"id": 7, "key": "k"}, {}, "p", "/srv/maint/repo", None, None,
                                            executor=mid)
    assert ok is not False, line
    [w] = _works(conn, "session")
    assert (w["executor_id"], w["payload"]["cwd"]) == (mid, "/srv/maint/repo")


# ── 고르기 자체 ───────────────────────────────────────────────────────────────────

def test_launch_place_team_without_executor_is_a_launch_refusal(team, conn):
    _register(conn, "local", "/console/machine/repo")
    iid = tracker.create(conn, "아무도", size="M")
    with pytest.raises(repos.NoLaunchRepo, match="갈 실행기가 없다"):
        dispatch.launch_place(conn, iid)


def test_launch_place_personal_is_the_local_binding(conn, tmp_path):
    """개인 모드는 지금처럼 이 머신(`local`)의 묶음이고 실행기는 고정하지 않는다(빈 값 — `run_claude` 가 안 본다)."""
    repos.add(conn, KEY, github=f"example-org/{KEY}", base="develop")
    repos.bind(conn, KEY, "local", str(tmp_path))
    assert dispatch.launch_place(conn, None) == (str(tmp_path), "")
    assert dispatch.launch_place_open() == (str(tmp_path), "")
