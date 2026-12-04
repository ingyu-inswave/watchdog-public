"""people 모듈 — 사람 행과 개인 사람 설정(이슈 #1157, 실행기·권한 표·팀 모드 사람 설정은 #2294 에서 걷었다).

사람 행 함수는 서버 모듈(`server/people_srv.py`·`server/webauth.py`)도 부른다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import people
import tracker



@pytest.fixture
def conn(tmp_path, monkeypatch):
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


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


# ── 사람 설정 ───────────────────────────────────────────────────────────────

def test_pref_uses_setting_table(conn):
    uid = people.add(conn, "alice")
    assert people.pref_get(conn, "k", None, "dflt") == "dflt"
    people.pref_set(conn, "k", None, "v1")
    assert tracker.setting_get(conn, "k") == "v1"
    assert people.pref_get(conn, "k", None) == "v1"
    assert people.pref_get(conn, "k", uid) == "v1"                     # 사람을 가리지 않는다
    assert conn.execute("SELECT COUNT(*) FROM user_setting").fetchone()[0] == 0


def _session(conn, uid, n=1):
    """옛 콘솔 로그인 세션 행을 심는다(쿠키 세션은 서버 모듈로 옮겼다 — 표와 끄기의 정리는 그대로다)."""
    for i in range(n):
        conn.execute("INSERT INTO login_session(id_hash, user_id, csrf, created, last_seen, ip, ua)"
                     " VALUES (?, ?, '', ?, ?, '', '')", (f"h{uid}-{i}", uid, tracker._now(), tracker._now()))
    conn.commit()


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
