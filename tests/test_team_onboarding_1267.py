"""팀 콘솔 첫 로그인 설정 안내(이슈 #1267) — T1·T2·T3·T4·T9.

- T1 실행기의 첫 맥박(데몬)이 주인의 빈(또는 폐기된) 기본 실행기를 그 실행기로 채운다. hello(설치 전 확인·`hello`
  명령)는 채우지 않는다. 공용 실행기는 안 채운다.
- T8 `POST /api/executor/default` 는 기본이 비었거나 폐기됐거나 한 번도 닿지 않은 실행기일 때만 바꾼다(409).
- T2 발사 거절 글이 빠진 것 하나를 말하고 고칠 자리 `/setup` 을 가리킨다. 개인 모드 글자는 그대로다.
- T3 저장소를 처음 등록한 뒤 `config.repos_reload()` 가 빈 기본 저장소 키를 다시 채운다.
- T4 ssh 별칭 origin(`<별칭>:<owner>/<name>.git`)도 `owner/name` 으로 푼다.
- T9 실패한 팀 발사 일이 이슈 로그 한 줄과 이슈 화면 경고 카드로 보인다.

격리: 임시 DB 만, 진짜 세션 발사 없음.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import dispatch
import executor_api
import helpers
import issues
import merge_worker
import people
import repos
import sesstoken
import tracker
import ui
import work

KEY = helpers.FAKE_MERGE_REPO_DEFAULT
SETUP = f"{config.OPS_SVC_BASE}/setup"


@pytest.fixture(autouse=True)
def _clear_auth():
    yield
    auth.clear()


@pytest.fixture
def team(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    tracker.connect().close()


@pytest.fixture
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _person(conn, login="alice", role="member"):
    return people.add(conn, login, role=role)


def _default(conn, uid):
    return conn.execute("SELECT default_executor FROM user WHERE id=?", (uid,)).fetchone()[0]


def _hello(eid):
    return executor_api.hello(eid, {"proto": executor_api.PROTO, "max_sessions": 2})


def _beat(eid, **extra):
    """데몬 맥박 하나 — 데몬은 `slots` 칸을 늘 싣는다(`executor_beat.collect`)."""
    return executor_api.beat(eid, {"proto": executor_api.PROTO, "journal": [], "slots": [], **extra})


# ── T1 첫 맥박 자동 기본 지정 ─────────────────────────────────────────────────

def test_token_issue_alone_does_not_set_default(team, conn):
    uid = _person(conn)
    people.executor_new(conn, uid, "laptop")
    assert _default(conn, uid) == ""


def test_probe_hello_does_not_set_default(team, conn):
    """설치 전 확인(`hello_once`)·`bin/executor hello` 의 hello 는 데몬이 아니다 — 기본을 채우지 않는다."""
    uid = _person(conn)
    eid, _tok = people.executor_new(conn, uid, "laptop")
    _hello(eid)
    _hello(eid)
    assert _default(conn, uid) == ""


def test_first_beat_sets_empty_default(team, conn):
    uid = _person(conn)
    eid, _tok = people.executor_new(conn, uid, "laptop")
    _hello(eid)
    _beat(eid)
    assert _default(conn, uid) == eid


def test_first_beat_replaces_revoked_default(team, conn):
    uid = _person(conn)
    old, _ = people.executor_new(conn, uid, "old")
    people.set_default_executor(conn, uid, old)
    _revoke_keeping_default(conn, old)
    new, _ = people.executor_new(conn, uid, "new")
    _beat(new)
    assert _default(conn, uid) == new


def test_first_beat_keeps_live_default(team, conn):
    uid = _person(conn)
    a, _ = people.executor_new(conn, uid, "a")
    people.set_default_executor(conn, uid, a)
    b, _ = people.executor_new(conn, uid, "b")
    _beat(b)
    assert _default(conn, uid) == a


def test_later_beat_does_not_set_default(team, conn):
    """첫 맥박만 채운다 — 사람이 기본을 비운 뒤 이어지는 맥박이 다시 채우지 않는다."""
    uid = _person(conn)
    eid, _ = people.executor_new(conn, uid, "laptop")
    _beat(eid)
    people.set_default_executor(conn, uid, "")
    _beat(eid)
    assert _default(conn, uid) == ""


def test_beat_without_slots_is_not_counted_first(team, conn):
    """표지는 맥박만 쓰는 `slots_at` 이다 — 세션 칸을 못 모은 맥박(`slots` 없음)은 첫 맥박으로 치지 않고, 다음 맥박이 친다."""
    uid = _person(conn)
    eid, _ = people.executor_new(conn, uid, "laptop")
    executor_api.beat(eid, {"proto": executor_api.PROTO, "journal": []})
    assert _default(conn, uid) == ""
    _beat(eid)
    assert _default(conn, uid) == eid


def test_unattended_executor_first_beat_does_not_set_default(team, conn):
    uid = _person(conn, "svc")
    eid, _ = people.executor_new(conn, uid, "shared")
    conn.execute("UPDATE executor SET unattended=1 WHERE id=?", (eid,))
    conn.commit()
    _beat(eid)
    assert _default(conn, uid) == ""


def test_first_beat_default_failure_does_not_fail_beat(team, conn, monkeypatch, capsys):
    uid = _person(conn)
    eid, _ = people.executor_new(conn, uid, "laptop")

    def boom(*a, **kw):
        raise RuntimeError("터졌다")
    monkeypatch.setattr(people, "set_default_executor", boom)
    out = _beat(eid)
    assert out["ok"] is True
    assert "기본 실행기 지정 실패" in capsys.readouterr().err
    assert conn.execute("SELECT last_beat FROM executor WHERE id=?", (eid,)).fetchone()[0]


# ── T8 `POST /api/executor/default` 의 좁힘(리뷰 반영) ──────────────────────────

def _connected(conn, eid):
    """닿은 실행기 — hello 를 받은 행."""
    conn.execute("UPDATE executor SET hello='{}', last_beat=? WHERE id=?", (tracker._now(), eid))
    conn.commit()


def test_make_default_fills_empty(team, conn):
    uid = _person(conn)
    eid, _ = people.executor_new(conn, uid, "laptop")
    assert executor_api.make_default(eid) == {"ok": True, "executor": eid}
    assert _default(conn, uid) == eid


def test_make_default_replaces_revoked_or_never_connected(team, conn):
    uid = _person(conn)
    old, _ = people.executor_new(conn, uid, "old")
    people.set_default_executor(conn, uid, old)
    new, _ = people.executor_new(conn, uid, "new")
    executor_api.make_default(new)                          # 기본이 한 번도 닿지 않은 실행기 — 바꾼다
    assert _default(conn, uid) == new
    _revoke_keeping_default(conn, new)
    third, _ = people.executor_new(conn, uid, "third")
    executor_api.make_default(third)                        # 기본이 폐기된 실행기 — 바꾼다
    assert _default(conn, uid) == third


def test_make_default_refuses_over_live_connected_default(team, conn):
    """실행기 토큰 하나가 새면 그 주인의 발사를 통째로 돌릴 수 있었다 — 닿은 살아 있는 기본은 화면에서만 바꾼다."""
    uid = _person(conn)
    a, _ = people.executor_new(conn, uid, "a")
    people.set_default_executor(conn, uid, a)
    _connected(conn, a)
    b, _ = people.executor_new(conn, uid, "b")
    with pytest.raises(executor_api.ApiError) as e:
        executor_api.make_default(b)
    assert e.value.code == 409
    msg = str(e.value)
    assert a in msg and "/setup" in msg and "기본으로" in msg
    assert _default(conn, uid) == a


def test_make_default_is_idempotent_for_self(team, conn):
    uid = _person(conn)
    eid, _ = people.executor_new(conn, uid, "laptop")
    people.set_default_executor(conn, uid, eid)
    _connected(conn, eid)
    assert executor_api.make_default(eid) == {"ok": True, "executor": eid}


def test_make_default_refuses_unattended(team, conn):
    uid = _person(conn, "svc")
    eid, _ = people.executor_new(conn, uid, "shared")
    conn.execute("UPDATE executor SET unattended=1 WHERE id=?", (eid,))
    conn.commit()
    with pytest.raises(executor_api.ApiError) as e:
        executor_api.make_default(eid)
    assert e.value.code == 409 and "공용" in str(e.value)
    assert _default(conn, uid) == ""


def test_make_default_409_fits_install_read_limit():
    """설치는 오류 본문 앞 300바이트만 읽어 JSON 으로 푼다(`executor.Client._open`) — 가장 긴 id 로도 그 안이다."""
    longest = "a" * 39 + "-" + "b" * 64 + "-99"
    for msg in (executor_api.DEFAULT_TAKEN.format(id=longest), executor_api.DEFAULT_UNATTENDED):
        assert len(json.dumps({"error": msg}, ensure_ascii=False).encode()) <= 300


# ── T2 발사 거절 글 ───────────────────────────────────────────────────────────

def _route_refusal(conn, uid, iid):
    with pytest.raises(LookupError) as e:
        work.route(conn, "launch", issue_id=iid, principal=auth.Principal(uid, "member", "cookie"))
    return str(e.value)


def test_route_refusal_no_executor(team, conn):
    uid = _person(conn)
    iid = tracker.create(conn, "t", size="M")
    msg = _route_refusal(conn, uid, iid)
    assert msg == f"내 실행기가 없다 — {SETUP} 에서 실행기 토큰을 발급해 내 머신에 실행기를 설치해라"


def test_route_refusal_no_default(team, conn):
    uid = _person(conn)
    people.executor_new(conn, uid, "laptop")
    iid = tracker.create(conn, "t", size="M")
    msg = _route_refusal(conn, uid, iid)
    assert msg == f"기본 실행기가 정해지지 않았다 — {SETUP} 에서 내 실행기 하나를 기본으로 골라라"


def _revoke_keeping_default(conn, eid):
    """`executor_revoke` 는 기본 칸을 비운다 — 기본 칸이 폐기된 실행기를 가리킨 채 남은 옛 행을 손으로 짓는다."""
    conn.execute("UPDATE executor SET revoked_at=? WHERE id=?", (tracker._now(), eid))
    conn.commit()


def test_route_refusal_after_revoke_is_no_executor(team, conn):
    """폐기는 기본 칸을 비우므로 하나뿐인 실행기를 폐기한 사람은 「내 실행기가 없다」를 받는다."""
    uid = _person(conn)
    eid, _ = people.executor_new(conn, uid, "laptop")
    people.set_default_executor(conn, uid, eid)
    people.executor_revoke(conn, eid, by=uid)
    iid = tracker.create(conn, "t", size="M")
    assert _route_refusal(conn, uid, iid).startswith("내 실행기가 없다 — ")


def test_route_refusal_revoked_default(team, conn):
    uid = _person(conn)
    eid, _ = people.executor_new(conn, uid, "laptop")
    people.set_default_executor(conn, uid, eid)
    _revoke_keeping_default(conn, eid)
    iid = tracker.create(conn, "t", size="M")
    msg = _route_refusal(conn, uid, iid)
    assert msg == (f"기본 실행기 {eid} 가 폐기됐다 — {SETUP} 에서 실행기 토큰을 새로 발급해 설치해라")


def test_route_refusal_revoked_default_with_other_live(team, conn):
    uid = _person(conn)
    eid, _ = people.executor_new(conn, uid, "laptop")
    people.set_default_executor(conn, uid, eid)
    _revoke_keeping_default(conn, eid)
    people.executor_new(conn, uid, "desk")
    iid = tracker.create(conn, "t", size="M")
    msg = _route_refusal(conn, uid, iid)
    assert msg == f"기본 실행기 {eid} 가 폐기됐다 — {SETUP} 에서 다른 실행기를 기본으로 골라라"


def test_route_refusal_without_person_is_unchanged(team, conn):
    iid = tracker.create(conn, "t", size="M")
    with pytest.raises(LookupError, match=rf"^갈 실행기가 없다: launch \(이슈 {iid}\)$"):
        work.route(conn, "launch", issue_id=iid)


def test_route_refusal_personal_mode_is_unchanged(conn):
    uid = _person(conn)
    iid = tracker.create(conn, "t", size="M")
    msg = _route_refusal(conn, uid, iid)
    assert msg == f"갈 실행기가 없다: launch (이슈 {iid})"


def test_launch_cwd_team_no_registry_points_admin_to_setup(team, conn):
    with pytest.raises(repos.NoLaunchRepo) as e:
        helpers._REAL_LAUNCH_CWD(conn, None, executor_id="alice-laptop")
    assert str(e.value) == f"등록된 저장소가 없다 — 관리자가 {SETUP} 에서 저장소를 등록해야 한다"


def test_launch_cwd_team_unknown_key_points_admin_to_setup(team, conn, monkeypatch):
    repos.add(conn, "other", github="example-org/other", base="develop")
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "nokey")
    with pytest.raises(repos.NoLaunchRepo) as e:
        helpers._REAL_LAUNCH_CWD(conn, None, executor_id="alice-laptop")
    assert str(e.value) == f"저장소 nokey 가 등록되지 않았다 — 관리자가 {SETUP} 에서 저장소를 등록해야 한다"


def test_launch_cwd_team_unbound_executor_names_the_machine_command(team, conn):
    repos.add(conn, KEY, github=f"example-org/{KEY}", base="develop")
    with pytest.raises(repos.NoLaunchRepo) as e:
        helpers._REAL_LAUNCH_CWD(conn, None, executor_id="alice-laptop")
    assert str(e.value) == (f"실행기 alice-laptop 에 {KEY} 저장소 경로가 묶여 있지 않다 — 그 실행기 머신에서 "
                            "watchdog executor repo <체크아웃 경로> 를 쳐라")


def test_launch_cwd_personal_texts_are_unchanged(conn):
    with pytest.raises(repos.NoLaunchRepo) as e:
        helpers._REAL_LAUNCH_CWD(conn, None)
    assert str(e.value) == "등록된 저장소가 없다 — watchdog repo add … 뒤 watchdog executor repo <경로>"
    repos.add(conn, KEY, github=f"example-org/{KEY}", base="develop")
    with pytest.raises(repos.NoLaunchRepo) as e:
        helpers._REAL_LAUNCH_CWD(conn, None)
    assert str(e.value) == f"이 실행기에 {KEY} 저장소가 없다 — watchdog executor repo <경로>"


def test_team_rejection_card_links_setup(team, conn):
    uid = _person(conn)
    iid = tracker.create(conn, "실행기 없음", size="M")
    auth.bind(auth.Principal(uid, "member", "cookie"))
    code, html, loc = issues.handle_session_launch(iid, {"pf_force": ["1"]})
    assert code == 409 and not loc and "발사를 거절했다" in html
    assert "내 실행기가 없다" in html
    assert f'href="{ui.base()}/setup"' in html
    assert "기본 실행기를 정하거나 그 실행기에 저장소를 등록한 뒤" not in html
    assert not hasattr(issues, "_NO_PLACE_HINT_TEAM")


def test_personal_rejection_card_has_no_setup_link(conn, monkeypatch):
    def _refuse(c, issue_id=None, **kw):
        raise repos.NoLaunchRepo("등록된 저장소가 없다 — x")
    monkeypatch.setattr(dispatch, "launch_place", _refuse)
    iid = tracker.create(conn, "개인", size="M")
    code, html, _loc = issues.handle_session_launch(iid, {"pf_force": ["1"]})
    assert code == 409 and issues._NO_PLACE_HINT in html
    assert "/setup" not in html


# ── T3 첫 등록 뒤 기본 키 ─────────────────────────────────────────────────────

def test_repos_reload_fills_empty_default(conn, monkeypatch):
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "")
    monkeypatch.setattr(config, "_site", lambda dotted, default: default)
    repos.add(conn, "first", github="example-org/first", base="develop")
    config.repos_reload()
    assert config.MERGE_REPO_DEFAULT == "first"
    assert merge_worker.halt_key("first") == merge_worker.HALT_KEY


def test_repos_reload_keeps_set_default(conn, monkeypatch):
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "edge")
    repos.add(conn, "first", github="example-org/first", base="develop")
    config.repos_reload()
    assert config.MERGE_REPO_DEFAULT == "edge"


def test_repos_reload_leaves_site_default_alone(conn, monkeypatch):
    """site `merge.default_repo` 가 있으면 그 값이 기본이다 — 다시 읽기가 등록 첫 키로 덮지 않는다."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "")
    monkeypatch.setattr(config, "_site", lambda dotted, default: "sitekey" if dotted == "merge.default_repo"
                        else default)
    repos.add(conn, "first", github="example-org/first", base="develop")
    config.repos_reload()
    assert config.MERGE_REPO_DEFAULT == ""


# ── T4 ssh 별칭 origin ────────────────────────────────────────────────────────

@pytest.mark.parametrize("url", [
    "github-team-merge:Org/Name.git", "github-team-merge:Org/Name", "git@github-team-merge:Org/Name.git",
    "gh_alias:Org/Name.git"])
def test_github_of_ssh_alias(url):
    assert repos.github_of(url) == "org/name"


@pytest.mark.parametrize("url", [
    "git@gitlab.com:o/n.git", "C:/work/n", "github-team-merge:onlyone", "/srv/git/x.git",
    "https://gitlab.com/o/n.git"])
def test_github_of_rejects_other_hosts_and_paths(url):
    assert repos.github_of(url) == ""


def test_by_origin_matches_alias(conn):
    repos.add(conn, "edge", github="inswave/EdgeSquare", base="develop")
    row, why = repos.by_origin(conn, "github-team-merge:inswave/EdgeSquare.git")
    assert row is not None and row["key"] == "edge", why


# ── T9 실패한 발사 일 ─────────────────────────────────────────────────────────

def _failed_launch(conn, iid, eid="alice-laptop", state="failed", result=None):
    wid = work.enqueue(conn, "launch", {"prompt": "p"}, executor_id=eid, issue_id=iid)
    result = result if result is not None else {"rc": 1, "out": "--bg with bypassPermissions requires accepting"
                                                                 " the disclaimer first"}
    conn.execute("UPDATE work SET state=?, result=?, updated=? WHERE id=?",
                 (state, json.dumps(result), tracker._now(), wid))
    conn.commit()
    return wid


def _fail_logs(conn, iid):
    return [r[0] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? AND text LIKE '[발사 실패]%'",
                                       (iid,))]


def test_failed_team_launch_logs_once(team, conn):
    iid = tracker.create(conn, "실패", size="M")
    wid = _failed_launch(conn, iid)
    row = work._get(conn, wid)
    res = work._result_of(row)
    dispatch._rec_launch(conn, row, "failed", res)
    dispatch._rec_launch(conn, row, "failed", res)
    logs = _fail_logs(conn, iid)
    assert logs == [f"[발사 실패] 일 #{wid} · 실행기 alice-laptop — --bg with bypassPermissions requires"
                    " accepting the disclaimer first"]


def test_refused_team_launch_logs_reason(team, conn):
    iid = tracker.create(conn, "거절", size="M")
    wid = _failed_launch(conn, iid, state="refused", result={"reason": "산 세션이 있다"})
    row = work._get(conn, wid)
    dispatch._rec_launch(conn, row, "refused", {"reason": "산 세션이 있다"})
    assert _fail_logs(conn, iid) == [f"[발사 실패] 일 #{wid} · 실행기 alice-laptop — 산 세션이 있다"]


def test_refused_unattended_off_logs_the_fix(team, conn):
    """이슈 #1315 — 실행기 거절 코드는 사람 말과 고칠 길로 풀고 원시 코드는 괄호로 남긴다(로그·카드 같은 글)."""
    iid = tracker.create(conn, "무인 거절", size="M")
    wid = _failed_launch(conn, iid, state="refused", result={"reason": "unattended-off"})
    row = work._get(conn, wid)
    dispatch._rec_launch(conn, row, "refused", {"reason": "unattended-off"})
    [log] = _fail_logs(conn, iid)
    assert "권한 확인 생략" in log and "allow_skip_perms = true" in log and log.endswith("(unattended-off)")
    html = _detail(iid)
    assert "allow_skip_perms = true" in html and "(unattended-off)" in html


@pytest.mark.parametrize("reason,word", [
    ("cwd-not-registered", "watchdog executor repo"),
    ("live-session:0a1b2c3d", "0a1b2c3d 이 실행기 머신에서 아직 돈다"),
    ("live-session:?", "등록부를 못 읽어"),
    ("bad-option:evil", "발사 옵션(evil)"),
    ("kind-not-in-this-executor", "실행기를 갱신"),
])
def test_refusal_codes_read_as_words(reason, word):
    why = dispatch.launch_failure_reason({"reason": reason})
    assert word in why and why.endswith(f"({reason})")


def test_unknown_refusal_reason_stays_as_is():
    assert dispatch.launch_failure_reason({"reason": "산 세션이 있다"}) == "산 세션이 있다"


def test_local_launch_failure_does_not_log(conn):
    iid = tracker.create(conn, "개인", size="M")
    wid = _failed_launch(conn, iid, eid=work.LOCAL_EXECUTOR)
    row = work._get(conn, wid)
    dispatch._rec_launch(conn, row, "failed", work._result_of(row))
    assert _fail_logs(conn, iid) == []


def _detail(iid):
    code, html = issues.render_issue_detail("tok", iid)
    assert code == 200
    return html


def test_detail_shows_failed_launch_card(team, conn):
    iid = tracker.create(conn, "실패", size="M")
    _failed_launch(conn, iid, result={"rc": 1, "out": "x" * 300})
    html = _detail(iid)
    assert "발사가 실패했다" in html and "alice-laptop" in html
    assert "x" * 200 in html and "x" * 201 not in html
    assert "다시 발사" in html


def test_detail_hides_card_when_session_came_later(team, conn, monkeypatch):
    iid = tracker.create(conn, "뒤에 뜸", size="M")
    wid = _failed_launch(conn, iid)
    conn.execute("UPDATE work SET created=?, updated=? WHERE id=?", (work._now(-60), work._now(-60), wid))
    conn.commit()
    tracker.add_session(conn, iid, "t", bg_id="abcd1234", executor_id="alice-laptop")
    assert "발사가 실패했다" not in _detail(iid)


def test_detail_hides_card_when_latest_launch_succeeded(team, conn):
    iid = tracker.create(conn, "다시 됨", size="M")
    _failed_launch(conn, iid)
    _failed_launch(conn, iid, state="done", result={"rc": 0})
    assert "발사가 실패했다" not in _detail(iid)


def test_detail_personal_mode_has_no_card(conn):
    iid = tracker.create(conn, "개인", size="M")
    _failed_launch(conn, iid)
    assert "발사가 실패했다" not in _detail(iid)
