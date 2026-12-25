"""설정 값의 차례 — 잠금 > 내 값 > 팀 기본값 > 공장값, 그리고 쓰는 길 하나(이슈 #20575 Task 2, 설계 7.2·7.4).

팀 사본 `team.srv.cs.<키>` 는 다음 task 가 쓴다. 여기서는 행을 손으로 깔아 읽는 쪽만 잰다."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import defaults  # noqa: E402
import tracker  # noqa: E402

SEL = "launch.model"        # select, 공장값 opus
BOOL = "merge.auto"         # bool, 공장값 "1"
PERSON = "ask.draft_mode"   # person select, 공장값 manual


def _team(conn, key, value, mode="default", **extra):
    body = {"value": value, "mode": mode, "by": "admin", "at": "2026-12-21 10:00:00", "seq": 7}
    body.update(extra)
    tracker.setting_set(conn, defaults.TEAM_PREFIX + key, json.dumps(body, ensure_ascii=False))


def _row(conn, key):
    r = conn.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
    return r["value"] if r else None


def _rows(conn):
    return sorted((r["key"], r["value"]) for r in conn.execute("SELECT key,value FROM setting"))


# ---- 차례 ---------------------------------------------------------------------

def test_no_team_is_todays_get(conn):
    assert defaults.get(conn, SEL) == "opus"
    tracker.setting_set(conn, SEL, "sonnet")
    r = defaults.resolve(conn, SEL)
    assert (r.value, r.raw, r.src, r.team) == ("sonnet", "sonnet", "own", None)
    assert defaults.get(conn, SEL) == "sonnet"


# (팀 사본, 내 행, 내 표지) → (값, 출처) — 표 하나로 차례를 잰다
ORDER = [
    ("잠금이 내 값을 이긴다", ("fable", "lock"), "sonnet", True, "fable", "lock"),
    ("잠금이 공장값 내 행도 이긴다", ("fable", "lock"), "opus", True, "fable", "lock"),
    ("내 값이 팀 기본값을 이긴다", ("fable", "default"), "sonnet", True, "sonnet", "own"),
    ("팀 기본값이 공장값을 이긴다", ("fable", "default"), None, False, "fable", "team"),
    ("공장값과 같은 옛 행은 팀 기본값을 받는다", ("fable", "default"), "opus", False, "fable", "team"),
    ("공장값과 다른 옛 행은 내 값", ("fable", "default"), "sonnet", False, "sonnet", "own"),
    ("표지가 있으면 공장값과 같아도 내 값", ("fable", "default"), "opus", True, "opus", "own"),
    ("꼴 밖 사본은 없는 것", ("gpt", "default"), None, False, "opus", "factory"),
    ("꼴 밖 잠금은 내 값을 안 누른다", ("gpt", "lock"), "sonnet", False, "sonnet", "own"),
    ("mode 가 비면 없는 것", ("fable", ""), None, False, "opus", "factory"),
    ("모르는 mode 는 없는 것", ("fable", "force"), None, False, "opus", "factory"),
    ("사본이 없으면 공장값", None, None, False, "opus", "factory"),
]


@pytest.mark.parametrize("name,team,own,mark,value,src", ORDER, ids=[o[0] for o in ORDER])
def test_order(conn, name, team, own, mark, value, src):
    if team:
        _team(conn, SEL, *team)
    if own is not None:
        tracker.setting_set(conn, SEL, own)
    if mark:
        tracker.setting_set(conn, defaults.OWN_PREFIX + SEL, "1")
    r = defaults.resolve(conn, SEL)
    assert (r.value, r.src) == (value, src), name
    assert defaults.get(conn, SEL) == value
    assert defaults.load(conn)[SEL] == value
    assert defaults.raw(conn, SEL) == r.raw
    assert defaults.is_locked(conn, SEL) is (src == "lock")


def test_resolved_fields(conn):
    _team(conn, SEL, "fable", "lock")
    tracker.setting_set(conn, SEL, "sonnet")
    r = defaults.resolve(conn, SEL)
    assert r.raw == "fable" and r.own == "sonnet"            # 잠겨도 내 행은 준다
    assert r.team == {"value": "fable", "mode": "lock", "by": "admin", "at": "2026-12-21 10:00:00"}
    _team(conn, SEL, "fable", "")
    assert defaults.resolve(conn, SEL).team is None           # 풀린 자리 표지는 없는 것
    assert defaults.resolve(conn, SEL).src == "own"


def test_team_value_that_is_not_a_string_or_broken_json_is_absent(conn):
    for body in ("{not json", "[]", "null", '"fable"', json.dumps({"value": 3, "mode": "default"}),
                 json.dumps({"mode": "default"})):
        tracker.setting_set(conn, defaults.TEAM_PREFIX + SEL, body)
        assert defaults.resolve(conn, SEL).src == "factory", body
        assert defaults.resolve(conn, SEL).team is None
        assert defaults.is_locked(conn, SEL) is False


def test_bool_copy_takes_only_zero_one(conn):
    for bad in ("true", "", "false", "on", " 1"):
        _team(conn, BOOL, bad, "lock")
        r = defaults.resolve(conn, BOOL)
        assert (r.src, r.value) == ("factory", True), bad       # 「끔」으로 잠기지 않는다
        assert defaults.is_locked(conn, BOOL) is False
    _team(conn, BOOL, "0", "lock")
    assert defaults.get(conn, BOOL) is False and defaults.is_locked(conn, BOOL)
    _team(conn, BOOL, "1", "default")
    assert defaults.get(conn, BOOL) is True


def test_team_accepts():
    sb, ss = defaults.spec(BOOL), defaults.spec(SEL)
    assert defaults.team_accepts(sb, "0") and defaults.team_accepts(sb, "1")
    assert not defaults.team_accepts(sb, "true") and not defaults.team_accepts(sb, "")
    assert defaults.team_accepts(ss, "fable") and not defaults.team_accepts(ss, "gpt")
    sec = defaults.Spec("x.token", "ui", "t", "h", "secret", (), "", __import__("re").compile(r".*"))
    assert not defaults.team_accepts(sec, "abc")
    # PC 이름은 관제소마다 다르다 — 「없음」도 못 내려 준다(이슈 #20676)
    pc = defaults._BY_KEY["copy.pc"]
    assert not defaults.team_accepts(pc, "lg") and not defaults.team_accepts(pc, "")
    # 받을 폴더는 관제소마다 따로 정한다(이슈 #20704)
    scope = defaults._BY_KEY["app.files_scope"]
    assert defaults.per_console(scope)
    assert not defaults.team_accepts(scope, "all") and not defaults.team_accepts(scope, "test")


def test_secret_never_takes_team_value(conn):
    sec = defaults.Spec("x.token", "ui", "t", "h", "secret", (), "", __import__("re").compile(r"[a-z]*"))
    tracker.setting_set(conn, defaults.TEAM_PREFIX + "x.token",
                        json.dumps({"value": "abc", "mode": "lock", "by": "a", "at": "t"}))
    r = defaults.resolve_spec(conn, sec)
    assert (r.value, r.src, r.team) == ("", "factory", None)
    tracker.setting_set(conn, "x.token", "mine")
    assert defaults.resolve_spec(conn, sec).value == "mine"


def test_person_key_follows_the_same_order(conn):
    _team(conn, PERSON, "auto", "default")
    assert defaults.get(conn, PERSON, user=3) == "auto"
    tracker.setting_set(conn, PERSON, "picked")
    assert defaults.get(conn, PERSON, user=3) == "picked"
    _team(conn, PERSON, "auto", "lock")
    assert defaults.get(conn, PERSON, user=3) == "auto"
    assert defaults.load(conn, "ask", user=3)[PERSON] == "auto"


def test_load_equals_get_for_every_spec(conn):
    # 칸마다 갈래를 하나씩 — 잠금·내 값·팀 기본값·꼴 밖·표지
    keys = [s.key for s in defaults.SPECS]
    for i, k in enumerate(keys):
        s = defaults.spec(k)
        good = None
        if s.kind == "select":
            good = [o for o, _l in s.options if o != s.default]
            good = good[0] if good else None
        elif s.kind == "bool":
            good = "0" if str(s.default) != "0" else "1"
        elif s.kind == "int":
            alt = [o for o, _l in s.options if o != s.default] if s.options else []
            good = str(alt[0]) if alt else None
        if good is None:
            continue
        r = i % 5
        if r == 0:
            _team(conn, k, good, "lock")
        elif r == 1:
            _team(conn, k, good, "default")
        elif r == 2:
            _team(conn, k, good, "default")
            tracker.setting_set(conn, k, str(s.default))
            tracker.setting_set(conn, defaults.OWN_PREFIX + k, "1")
        elif r == 3:
            _team(conn, k, "@@", "lock")
        else:
            tracker.setting_set(conn, k, good)
    loaded = defaults.load(conn)
    assert set(loaded) == set(keys)
    for k in keys:
        assert loaded[k] == defaults.get(conn, k), k
    for g, _t in defaults.GROUPS:
        for k, v in defaults.load(conn, g).items():
            assert v == defaults.get(conn, k), k


def test_load_is_one_statement(conn):
    _team(conn, SEL, "fable", "lock")
    seen = []
    conn.set_trace_callback(seen.append)
    defaults.load(conn)
    conn.set_trace_callback(None)
    assert len([q for q in seen if q.lstrip().upper().startswith("SELECT")]) == 1
    assert not any("LIKE" in q.upper() for q in seen)


def test_get_is_one_statement(conn):
    seen = []
    conn.set_trace_callback(seen.append)
    defaults.get(conn, SEL)
    defaults.get(conn, PERSON, user=1)
    conn.set_trace_callback(None)
    assert len(seen) == 2


# ---- 쓰는 길 ------------------------------------------------------------------

def test_put_marks_own_even_with_factory_value(conn):
    _team(conn, SEL, "fable", "default")
    assert defaults.get(conn, SEL) == "fable"
    defaults.put(conn, SEL, "opus")                          # 공장값을 손으로 고름
    assert defaults.get(conn, SEL) == "opus"
    assert _row(conn, SEL) == "opus" and _row(conn, defaults.OWN_PREFIX + SEL) == "1"
    r = defaults.resolve(conn, SEL)
    assert (r.src, r.own) == ("own", "opus")


def test_follow_team_returns_to_team_default(conn):
    _team(conn, SEL, "fable", "default")
    defaults.put(conn, SEL, "sonnet")
    defaults.follow_team(conn, SEL)
    assert _row(conn, SEL) is None and _row(conn, defaults.OWN_PREFIX + SEL) is None
    assert defaults.get(conn, SEL) == "fable"
    defaults.follow_team(conn, SEL)                          # 두 번째도 탈 없다
    assert defaults.resolve(conn, SEL).own is None


def test_locked_put_and_follow_change_nothing(conn):
    _team(conn, SEL, "fable", "lock")
    tracker.setting_set(conn, SEL, "sonnet")
    before = _rows(conn)
    with pytest.raises(defaults.Locked) as e:
        defaults.put(conn, SEL, "opus")
    assert e.value.key == SEL and str(e.value) == f"팀이 잠근 칸이다: {SEL}"
    with pytest.raises(defaults.Locked):
        defaults.follow_team(conn, SEL)
    assert _rows(conn) == before


def test_put_is_one_commit(conn):
    seen = []
    conn.set_trace_callback(seen.append)
    defaults.put(conn, SEL, "sonnet")
    conn.set_trace_callback(None)
    assert len([q for q in seen if q.strip().upper() == "COMMIT"]) == 1


def test_put_person_key(conn):
    defaults.put(conn, PERSON, "auto", user=2)
    assert defaults.get(conn, PERSON, user=2) == "auto"
    assert _row(conn, defaults.OWN_PREFIX + PERSON) == "1"


def test_unregistered_key_still_raises_keyerror(conn):
    with pytest.raises(KeyError):
        defaults.resolve(conn, "no.such.key")
