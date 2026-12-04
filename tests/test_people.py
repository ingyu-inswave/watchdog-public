"""팀 콘솔 P3 Task 3 — people 모듈: 사람·실행기·권한 표·사람 설정(이슈 #1157).

아직 아무도 부르지 않는다. `Principal`(auth.py, Task 4)은 이 시점에 없으므로 `user_id`·`role` 만 가진
작은 대역으로 시험한다(people 은 auth 를 import 하지 않는다).
"""
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import people
import tracker

P = collections.namedtuple("P", "user_id role via executor_id csrf", defaults=("", "", ""))


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


@pytest.fixture
def team(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")


# ── 사람 ────────────────────────────────────────────────────────────────────

def test_personal_and_claude_rows_are_found_by_kind(conn):
    me, cl = people.personal_user(conn), people.claude_user(conn)
    assert me["kind"] == "person" and cl["kind"] == "claude"
    assert people.get(conn, me["id"])["id"] == me["id"]
    assert people.get(conn, 99999) is None


def test_personal_user_is_smallest_person_id(conn):
    uid = people.add(conn, "alice")
    assert people.personal_user(conn)["id"] < uid


def test_add_rejects_bad_login_and_role(conn):
    for bad in ("", "-a", "a b", "a_b", "x" * 40, "한글", "a/b"):
        with pytest.raises(ValueError):
            people.add(conn, bad)
    with pytest.raises(ValueError):
        people.add(conn, "bob", role="owner")
    with pytest.raises(ValueError):
        people.add(conn, "bob", role="")
    assert people.add(conn, "x" * 39) > 0       # 39자까지는 통과(첫 글자 + 38자)


def test_add_rejects_duplicate_login_case_insensitive(conn):
    people.add(conn, "Alice")
    with pytest.raises(ValueError):
        people.add(conn, "Alice")
    with pytest.raises(ValueError):
        people.add(conn, "alice")


def test_add_stores_role_name_and_enabled(conn):
    uid = people.add(conn, "carol", role="admin", name="캐롤")
    row = people.get(conn, uid)
    assert (row["kind"], row["github_login"], row["role"], row["name"], row["disabled"]) == (
        "person", "carol", "admin", "캐롤", 0)
    assert row["github_id"] is None
    assert people.get(conn, people.add(conn, "dave"))["name"] == "dave"    # 이름을 안 주면 아이디


def test_by_github_prefers_numeric_id_then_unbound_login(conn):
    uid = people.add(conn, "alice")
    assert people.by_github(conn, 11, "alice")["id"] == uid          # 아직 안 묶임 -> 아이디로
    people.bind_github(conn, uid, 11, "alice")
    assert people.by_github(conn, 11, "whatever")["id"] == uid       # 숫자 id 가 먼저
    assert people.by_github(conn, 11, "alice")["github_id"] == 11
    assert people.by_github(conn, 12, "alice") is None               # 묶인 아이디는 남의 숫자 id 에 안 내준다
    assert people.by_github(conn, 12, "nobody") is None


def test_by_github_is_case_insensitive_on_login(conn):
    uid = people.add(conn, "Alice")
    assert people.by_github(conn, 5, "alice")["id"] == uid


def test_by_github_ignores_claude_and_personal_rows(conn):
    assert people.by_github(conn, 1, "") is None
    assert people.by_github(conn, 1, "클로드") is None


def test_bind_github_updates_changed_login(conn):
    uid = people.add(conn, "alice")
    people.bind_github(conn, uid, 11, "alice")
    people.bind_github(conn, uid, 11, "alice2")                       # 아이디 바뀜
    row = people.get(conn, uid)
    assert row["github_login"] == "alice2" and row["github_id"] == 11
    assert people.by_github(conn, 11, "alice2")["id"] == uid


def test_bind_github_refuses_stealing_another_binding(conn):
    a, b = people.add(conn, "alice"), people.add(conn, "bob")
    people.bind_github(conn, a, 11, "alice")
    with pytest.raises(ValueError):
        people.bind_github(conn, b, 11, "bob")                        # 숫자 id 가 남의 것
    with pytest.raises(ValueError):
        people.bind_github(conn, b, 12, "alice")                      # 아이디가 남의 것
    assert people.get(conn, b)["github_id"] is None


def test_bind_github_refuses_rebinding_a_bound_row_to_another_number(conn):
    """R16 — 이미 숫자 id 가 묶인 행을 다른 숫자 id 로 조용히 갈아 끼우지 않는다."""
    uid = people.add(conn, "alice")
    people.bind_github(conn, uid, 11, "alice")
    with pytest.raises(ValueError):
        people.bind_github(conn, uid, 12, "alice")
    row = people.get(conn, uid)
    assert row["github_id"] == 11 and row["github_login"] == "alice"
    people.bind_github(conn, uid, 11, "alice")                        # 같은 숫자 id 는 그대로 통과


def test_set_role_and_disabled(conn):
    uid = people.add(conn, "alice")
    people.add(conn, "ada", role="admin")       # 마지막 관리자 보호(R23)에 걸리지 않게 다른 관리자를 둔다
    people.set_role(conn, uid, "admin")
    assert people.get(conn, uid)["role"] == "admin"
    with pytest.raises(ValueError):
        people.set_role(conn, uid, "root")
    with pytest.raises(ValueError):
        people.set_role(conn, 99999, "admin")
    people.set_disabled(conn, uid, True)
    assert people.get(conn, uid)["disabled"] == 1
    people.set_disabled(conn, uid, False)
    assert people.get(conn, uid)["disabled"] == 0
    with pytest.raises(ValueError):
        people.set_disabled(conn, 99999, True)


def test_set_role_never_touches_the_claude_row(conn):
    with pytest.raises(ValueError):
        people.set_role(conn, people.claude_user(conn)["id"], "admin")


def test_list_people(conn):
    a = people.add(conn, "alice")
    b = people.add(conn, "bob")
    people.set_disabled(conn, b, True)
    ids = [r["id"] for r in people.list_people(conn)]
    assert ids == sorted(ids) and {a, b} <= set(ids)
    assert people.claude_user(conn)["id"] not in ids                   # 사람만 — 클로드 행은 안 든다
    live = [r["id"] for r in people.list_people(conn, include_disabled=False)]
    assert a in live and b not in live


# ── 실행기 ──────────────────────────────────────────────────────────────────

def test_executor_new_token_shape_and_id_folding(conn):
    uid = people.add(conn, "Alice-Dev")
    eid, token = people.executor_new(conn, uid, "My Laptop!")
    assert eid == "alice-dev-my-laptop"
    assert token.startswith("wde_") and len(token) > 40
    assert not token.startswith("wds_")
    row = conn.execute("SELECT * FROM executor WHERE id=?", (eid,)).fetchone()
    assert row["user_id"] == uid and row["name"] == "My Laptop!" and row["revoked_at"] == ""


def test_executor_id_collision_gets_numeric_suffix(conn):
    uid = people.add(conn, "alice")
    ids = [people.executor_new(conn, uid, "box")[0] for _ in range(3)]
    assert ids == ["alice-box", "alice-box-2", "alice-box-3"]
    assert people.executor_new(conn, uid, "Box")[0] == "alice-box-4"    # 접으면 같은 값


def test_executor_id_never_collides_with_local_seed(conn):
    # 씨앗 실행기 local 은 개인 사람(이름 '나', 아이디 없음) 것이다. 아이디 없는 사람의 접은 값이 비면 대체 값.
    me = people.personal_user(conn)["id"]
    eid, _ = people.executor_new(conn, me, "local")
    assert eid != "local" and eid.startswith("user")
    eid2, _ = people.executor_new(conn, me, "!!!")
    assert eid2 and set(eid2) <= set("abcdefghijklmnopqrstuvwxyz0123456789-")


def test_executor_new_rejects_unknown_owner(conn):
    with pytest.raises(ValueError):
        people.executor_new(conn, 99999, "x")


def test_plain_token_is_nowhere_in_the_db(conn):
    uid = people.add(conn, "alice")
    eid, token = people.executor_new(conn, uid, "box")
    body = token[len("wde_"):]
    for row in conn.execute("SELECT * FROM executor"):
        for v in tuple(row):
            assert body not in str(v) and token not in str(v)
    h = conn.execute("SELECT token_hash FROM executor WHERE id=?", (eid,)).fetchone()[0]
    import hashlib
    assert h == hashlib.sha256(token.encode()).hexdigest()


def test_executor_by_token(conn):
    uid = people.add(conn, "alice")
    eid, token = people.executor_new(conn, uid, "box")
    assert people.executor_by_token(conn, token)["id"] == eid
    assert people.executor_by_token(conn, token + "x") is None
    assert people.executor_by_token(conn, "wde_" + "A" * 43) is None


def test_executor_by_token_fails_closed_on_empty_and_wrong_prefix(conn):
    uid = people.add(conn, "alice")
    _, token = people.executor_new(conn, uid, "box")
    for bad in ("", None, "wde_", "x", token[len("wde_"):], "wds_" + token[len("wde_"):]):
        assert people.executor_by_token(conn, bad) is None
    # 씨앗 실행기는 토큰 해시가 비었다 — 빈 값이 그걸 열면 안 된다.
    assert conn.execute("SELECT token_hash FROM executor WHERE id='local'").fetchone()[0] == ""
    assert people.executor_by_token(conn, "") is None


def test_revoke_then_token_is_dead(conn):
    uid = people.add(conn, "alice")
    eid, token = people.executor_new(conn, uid, "box")
    assert people.executor_revoke(conn, eid, by=uid) is True
    assert people.executor_by_token(conn, token) is None
    stamp = conn.execute("SELECT revoked_at FROM executor WHERE id=?", (eid,)).fetchone()[0]
    assert stamp
    assert people.executor_revoke(conn, eid, by=uid) is False          # 두 번째는 시각을 덮지 않는다
    assert conn.execute("SELECT revoked_at FROM executor WHERE id=?", (eid,)).fetchone()[0] == stamp
    assert people.executor_revoke(conn, "nope", by=uid) is False


def test_disabled_owner_kills_the_token(conn):
    uid = people.add(conn, "alice")
    _, token = people.executor_new(conn, uid, "box")
    people.set_disabled(conn, uid, True)
    assert people.executor_by_token(conn, token) is None
    people.set_disabled(conn, uid, False)
    assert people.executor_by_token(conn, token) is not None


def test_can_use_executor_owner_only_even_for_admin(conn):
    a = people.add(conn, "alice", role="admin")
    b = people.add(conn, "bob")
    eid, _ = people.executor_new(conn, b, "box")
    row = conn.execute("SELECT * FROM executor WHERE id=?", (eid,)).fetchone()
    assert people.can_use_executor(P(b, "member"), row) is True
    assert people.can_use_executor(P(a, "admin"), row) is False        # 관리자도 남의 것 X
    assert people.can_use_executor(P(None, ""), row) is False
    assert people.can_use_executor(None, row) is False
    assert people.can_use_executor(P(b, "member"), None) is False
    people.executor_revoke(conn, eid, by=a)
    row = conn.execute("SELECT * FROM executor WHERE id=?", (eid,)).fetchone()
    assert people.can_use_executor(P(b, "member"), row) is False       # 폐기된 것도 못 쓴다


def test_set_default_executor(conn):
    a, b = people.add(conn, "alice"), people.add(conn, "bob")
    ea, _ = people.executor_new(conn, a, "box")
    eb, _ = people.executor_new(conn, b, "box")
    people.set_default_executor(conn, a, ea)
    assert people.get(conn, a)["default_executor"] == ea
    with pytest.raises(ValueError):
        people.set_default_executor(conn, a, eb)                       # 남의 실행기는 기본이 못 된다
    with pytest.raises(ValueError):
        people.set_default_executor(conn, a, "nope")
    people.executor_revoke(conn, ea, by=a)
    with pytest.raises(ValueError):
        people.set_default_executor(conn, a, ea)                       # 폐기된 것도 못 고른다
    people.set_default_executor(conn, a, "")                           # 비우기는 된다
    assert people.get(conn, a)["default_executor"] == ""


# ── 권한 표 ─────────────────────────────────────────────────────────────────

def test_perms_table_is_the_spec_table():
    member = {"view", "issue.write", "decision.answer", "log.write", "launch.own",
              "merge.request", "executor.own", "settings.own", "merge.own"}
    admin = {"repo.admin", "project.admin", "maint.toggle", "merge.halt", "batch.admin",
             "settings.team", "people.admin", "executor.any", "team_merge.admin", "pool.admin"}
    assert {k for k, v in people.PERMS.items() if v == "member"} == member
    assert {k for k, v in people.PERMS.items() if v == "admin"} == admin
    assert len(people.PERMS) == len(member) + len(admin)


def test_can_in_team_mode(team):
    member, admin, anon = P(2, "member"), P(1, "admin"), P(None, "")
    assert people.can(member, "issue.write") and people.can(admin, "issue.write")
    assert not people.can(member, "people.admin")
    assert people.can(admin, "people.admin")
    assert not people.can(anon, "view")
    assert not people.can(None, "view")
    for action, need in people.PERMS.items():
        assert people.can(admin, action) is True
        assert people.can(member, action) is (need == "member")
        assert people.can(anon, action) is False


def test_can_unknown_role_is_denied(team):
    assert people.can(P(3, "superuser"), "view") is False


def test_can_in_personal_mode_is_always_true(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    for action in people.PERMS:
        assert people.can(P(None, ""), action) is True
        assert people.can(None, action) is True


def test_can_unknown_action_is_keyerror_in_both_modes(monkeypatch):
    for mode in ("personal", "team"):
        monkeypatch.setattr(config, "CONSOLE_MODE", mode)
        with pytest.raises(KeyError):
            people.can(P(1, "admin"), "nope")


# ── 사람 설정 ───────────────────────────────────────────────────────────────

def test_pref_personal_mode_uses_setting_table(conn):
    uid = people.add(conn, "alice")
    assert people.pref_get(conn, "k", None, "dflt") == "dflt"
    people.pref_set(conn, "k", None, "v1")
    assert tracker.setting_get(conn, "k") == "v1"
    assert people.pref_get(conn, "k", None) == "v1"
    assert people.pref_get(conn, "k", uid) == "v1"                     # 개인 모드는 사람을 가리지 않는다
    assert conn.execute("SELECT COUNT(*) FROM user_setting").fetchone()[0] == 0


def test_pref_team_mode_uses_user_setting_table(conn, team):
    a, b = people.add(conn, "alice"), people.add(conn, "bob")
    assert people.pref_get(conn, "k", a, "dflt") == "dflt"
    people.pref_set(conn, "k", a, "va")
    people.pref_set(conn, "k", b, "vb")
    people.pref_set(conn, "k", a, "va2")                               # 덮어쓰기
    assert people.pref_get(conn, "k", a) == "va2"
    assert people.pref_get(conn, "k", b) == "vb"
    assert tracker.setting_get(conn, "k") == ""                        # 공용 setting 표는 안 건드린다
    assert conn.execute("SELECT COUNT(*) FROM user_setting").fetchone()[0] == 2


def test_pref_team_mode_accepts_principal_and_refuses_no_user(conn, team):
    a = people.add(conn, "alice")
    people.pref_set(conn, "k", P(a, "member"), "v")
    assert people.pref_get(conn, "k", a) == "v"
    assert people.pref_get(conn, "k", P(a, "member")) == "v"
    assert people.pref_get(conn, "k", None, "d") == "d"
    with pytest.raises(ValueError):
        people.pref_set(conn, "k", None, "v")
    with pytest.raises(ValueError):
        people.pref_set(conn, "k", P(None, ""), "v")


# ── 팀 콘솔 P3 Task 10: R15 세션 삭제 · R23 마지막 관리자 · 실행기 목록 ────────────

def _session(conn, uid, n=1):
    import auth
    return [auth.login_start(conn, uid, ip="", ua="")[0] for _ in range(n)]


def test_disable_deletes_the_persons_login_sessions_only(conn):
    """R15 — 끄면 그 사람의 세션 행이 지워진다(다시 켜도 옛 쿠키가 안 산다). 남의 세션은 그대로."""
    a, b = people.add(conn, "alice"), people.add(conn, "bob")
    _session(conn, a, 2)
    _session(conn, b, 1)
    people.set_disabled(conn, a, True)
    left = [r["user_id"] for r in conn.execute("SELECT user_id FROM login_session")]
    assert left == [b]
    people.set_disabled(conn, a, False)                  # 켜기는 세션을 만들지도 되살리지도 않는다
    assert conn.execute("SELECT COUNT(*) FROM login_session WHERE user_id=?", (a,)).fetchone()[0] == 0


def test_enable_does_not_delete_sessions(conn):
    a = people.add(conn, "alice")
    _session(conn, a)
    people.set_disabled(conn, a, False)                  # 이미 켜진 사람을 켜도 세션은 그대로
    assert conn.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 1


def test_last_login_admin_cannot_be_demoted_or_disabled(conn):
    """R23 — 로그인할 수 있는 마지막 관리자는 멤버로 못 내리고 못 끈다. 거절하면 아무것도 안 바뀐다."""
    ada = people.add(conn, "ada", role="admin")
    _session(conn, ada)
    with pytest.raises(people.LastAdminError):
        people.set_role(conn, ada, "member")
    with pytest.raises(people.LastAdminError):
        people.set_disabled(conn, ada, True)
    row = people.get(conn, ada)
    assert (row["role"], row["disabled"]) == ("admin", 0)
    assert conn.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 1     # 세션도 안 지워졌다
    assert isinstance(people.LastAdminError("x"), ValueError)


def test_with_a_second_login_admin_either_can_step_down(conn):
    ada, bob = people.add(conn, "ada", role="admin"), people.add(conn, "bob", role="admin")
    people.set_role(conn, ada, "member")                 # bob 이 남는다
    with pytest.raises(people.LastAdminError):
        people.set_disabled(conn, bob, True)             # 이제 bob 이 마지막
    people.set_role(conn, ada, "admin")
    people.set_disabled(conn, bob, True)                 # ada 가 다시 관리자 -> bob 은 꺼도 된다
    assert people.login_admin_count(conn) == 1


def test_admin_without_github_login_does_not_count_as_a_login_admin(conn):
    """개인 모드 씨앗 「나」는 켜진 관리자지만 GitHub 아이디가 없어 팀 모드에서 로그인하지 못한다 — 세지 않는다."""
    me = people.personal_user(conn)
    assert (me["role"], me["disabled"], me["github_login"]) == ("admin", 0, "")
    assert people.login_admin_count(conn) == 0
    ada = people.add(conn, "ada", role="admin")
    assert people.login_admin_count(conn) == 1
    with pytest.raises(people.LastAdminError):           # 「나」가 남아 있어도 ada 는 마지막 로그인 관리자다
        people.set_disabled(conn, ada, True)
    people.set_disabled(conn, me["id"], True)            # 로그인 못 하는 「나」는 언제든 끌 수 있다
    people.set_role(conn, me["id"], "member")


def test_demoting_or_disabling_a_non_admin_never_trips_the_guard(conn):
    bob = people.add(conn, "bob")
    people.set_role(conn, bob, "member")
    people.set_disabled(conn, bob, True)
    people.set_disabled(conn, bob, False)


def test_add_duplicate_raises_the_duplicate_subclass(conn):
    people.add(conn, "alice")
    with pytest.raises(people.DuplicateError):
        people.add(conn, "ALICE")
    with pytest.raises(ValueError) as bad:
        people.add(conn, "-x")
    assert not isinstance(bad.value, people.DuplicateError)


def test_by_login_is_case_insensitive_and_person_only(conn):
    uid = people.add(conn, "Alice")
    assert people.by_login(conn, "aLiCe")["id"] == uid
    assert people.by_login(conn, "") is None and people.by_login(conn, None) is None
    assert people.by_login(conn, "nobody") is None


def test_list_executors_has_no_token_columns_and_filters_by_owner(conn):
    a, b = people.add(conn, "alice"), people.add(conn, "bob")
    ea, ta = people.executor_new(conn, a, "laptop")
    eb, tb = people.executor_new(conn, b, "tower")
    people.set_default_executor(conn, a, ea)
    rows = people.list_executors(conn)
    assert {r["id"] for r in rows} >= {ea, eb, "local"}
    for r in rows:
        assert "token_hash" not in r.keys()
        assert ta not in repr(tuple(r)) and tb not in repr(tuple(r))
    mine = people.list_executors(conn, owner=a)
    assert [r["id"] for r in mine] == [ea] and mine[0]["is_default"] == 1 and mine[0]["owner_login"] == "alice"
    assert people.list_executors(conn, owner=b)[0]["is_default"] == 0


def test_revoking_an_executor_clears_it_as_default(conn):
    a = people.add(conn, "alice")
    ea, _ = people.executor_new(conn, a, "laptop")
    people.set_default_executor(conn, a, ea)
    assert people.executor_revoke(conn, ea, by=a) is True
    assert people.get(conn, a)["default_executor"] == ""
