"""팀에 메뉴 이름을 걸고 푸는 길(이슈 #20622 작업 3) — `POST /settings/team` 의 `kind=name·group`, 겹침 거절, 포털 「바꾸기」의 넘기기."""
import json

import pytest

import config
import console
import team_fixture
import teamjobs
import teamnames
import teamnames_view
import teamset
import teamset_view
import tracker
import ui
from helpers import LiveConsole

AT = "2026-12-22T10:05:00"


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(teamset_view, "_year", lambda: "2026")
    teamset._LAST_PRINT[0] = None
    c = tracker.connect()
    team_fixture.joined(c)
    yield c
    c.close()
    teamset._LAST_PRINT[0] = None


@pytest.fixture
def sent(monkeypatch):
    """`set_team`·`clear_team`·`warm` 을 가로챈다 — 부른 차례를 돌려준다. 답은 늘 성공이다."""
    calls = []

    def set_team(conn, key, value, mode, **kw):
        calls.append(("set", key, value, mode, kw))
        return {"ok": True, "msg": "", "code": 200, "row": {}, "prev": {"value": "전", "mode": "default"}}

    def clear_team(conn, key):
        calls.append(("clear", key))
        return {"ok": True, "msg": "", "code": 200, "row": None, "prev": {"value": "전", "mode": "lock"}}

    monkeypatch.setattr(teamset, "set_team", set_team)
    monkeypatch.setattr(teamset, "clear_team", clear_team)
    monkeypatch.setattr(teamset, "warm", lambda *a, **kw: calls.append(("warm",)))
    return calls


def _team(conn, kind, ident, value, mode="default"):
    tracker.setting_set(conn, teamset.PREFIX + teamnames.key_of(kind, ident),
                        json.dumps({"value": value, "mode": mode, "by": "boss", "at": AT, "seq": 1}, ensure_ascii=False))


def _post(**form):
    return teamset_view.handle({k: [v] for k, v in form.items()})


def _set(kind, ident, value, mode="default", **kw):
    return _post(kind=kind, key=ident, act="set", value=value, mode=mode, **kw)


def _clear(kind, ident, **kw):
    return _post(kind=kind, key=ident, act="clear", **kw)


def test_by_text(conn):
    assert teamnames_view.by_text({"by": "team-admin", "at": AT}) == "팀 관리자 team-admin · 12-22 10:05"


def test_set_lock_clear_pass_to_teamset(conn, sent):
    code, out = _set("name", "/merge", " 머지  ")
    assert code == 200 and out == {"ok": True, "msg": "", "prev": {"value": "전", "mode": "default"}, "seat": None}
    assert sent == [("set", "menu.name.merge", "머지", "default",
                     {"label": "메뉴 이름 · 머지 큐", "shown": "머지", "note": ""}), ("warm",)]
    del sent[:]
    assert _set("group", "/inbox", "살피기", "lock")[0] == 200
    assert sent[0] == ("set", "menu.group.inbox", "살피기", "lock",
                       {"label": "묶음 이름 · 챙기기", "shown": "살피기", "note": ""})
    del sent[:]
    code, out = _clear("name", "/merge")
    assert code == 200 and out["ok"] and out["prev"] == {"value": "전", "mode": "lock"}
    assert sent == [("clear", "menu.name.merge"), ("warm",)]


def test_seat_is_the_team_row_after_the_press(conn, monkeypatch):
    new = {"key": "menu.name.merge", "value": "머지", "mode": "lock", "label": "", "shown": "", "note": "",
           "by": "team-admin", "updated": AT}
    team_fixture.FakeApi(monkeypatch).on("POST", "/console-settings/menu.name.merge", 200,
                                         {"setting": new, "prev": None, "epoch": "e0", "seq": 9})
    monkeypatch.setattr(teamset, "warm", lambda *a, **kw: None)
    code, out = _set("name", "/merge", "머지", "lock")
    assert code == 200 and out["ok"] and out["prev"] is None
    assert out["seat"] == {"value": "머지", "mode": "lock", "by": "팀 관리자 team-admin · 12-22 10:05"}


@pytest.mark.parametrize("team,kind,ident,value,why", [
    ([("name", "/decisions", "결정함")], "name", "/merge", "결정함",
     "「결정함」은 팀이 「결정」 화면에 건 이름이다 — 다른 이름을 적는다"),
    ([("group", "/inbox", "살피기")], "name", "/merge", "살피기",
     "「살피기」는 팀이 「챙기기」 묶음에 건 이름이다 — 다른 이름을 적는다"),
    ([], "name", "/merge", "결정", "「결정」은 이미 화면 이름이다 — 다른 이름을 적는다"),
    ([], "name", "/merge", "챙기기", "「챙기기」는 이미 묶음 이름이다 — 다른 이름을 적는다"),
    ([], "name", "/merge", "검색", "「검색」은 하단 탭에 늘 서는 이름이다 — 다른 이름을 적는다"),
    ([], "group", "/inbox", "메뉴", "「메뉴」는 하단 탭에 늘 서는 이름이다 — 다른 이름을 적는다"),
    ([], "name", "/merge", "  ", "이름을 적는다"),
    ([("name", "/merge", "머지")], "name", "/merge", "", "이름을 적는다 — 없애려면 「팀에서 풀기」를 쓴다"),
    ([], "name", "/merge", "가" * 13, "12자까지 적는다"),
    ([], "group", "/inbox", "운영 묶음", "끝의 「묶음」은 저절로 붙는다 — 빼고 적는다"),
    ([], "name", "/merge", "가\n나", "줄바꿈·제어 글자는 넣지 않는다"),
])
def test_refusals(conn, sent, team, kind, ident, value, why):
    for row in team:
        _team(conn, *row)
    code, out = _set(kind, ident, value)
    assert code == 400 and out["ok"] is False and out["bad"] == why and out["msg"] == why
    assert sent == []


def test_admin_own_names_do_not_count(conn, sent):
    import mymenu
    import people
    people.pref_set(conn, mymenu.NAMES_KEY, None, json.dumps({"name": {"/code": "내 합치기"}, "tab": {}}, ensure_ascii=False))
    assert _set("name", "/merge", "내 합치기")[1]["ok"]


def test_name_freed_by_a_team_name_can_be_taken(conn, sent):
    """「결정」 화면에 팀 이름이 걸리면 공장 이름 「결정」은 비어 다른 화면에 걸 수 있다."""
    _team(conn, "name", "/decisions", "결정함")
    assert _set("name", "/code", "결정")[1]["ok"]


def test_own_factory_name_can_be_hung(conn, sent):
    code, out = _set("name", "/merge", "머지 큐")
    assert code == 200 and out["ok"] and sent[0][2] == "머지 큐"


def test_same_row_is_not_a_clash_with_itself(conn, sent):
    _team(conn, "name", "/merge", "머지")
    assert _set("name", "/merge", "머지", "lock")[1]["ok"]


def test_clear_that_would_clash_is_refused(conn, sent):
    _team(conn, "name", "/decisions", "결정함")
    _team(conn, "name", "/code", "결정")
    code, out = _clear("name", "/decisions")
    assert code == 200 and out["ok"] is False and out["clash"] is True and "bad" not in out
    assert out["msg"] == "공장 이름 「결정」은 팀이 「코드」 화면에 건 이름이다"
    assert out["seat"]["value"] == "결정함" and out["prev"] is None
    assert sent == []
    assert _clear("name", "/decisions", undo="1")[1]["clash"] is True      # 건 것을 되돌려 푸는 길도 같다


def test_undo_that_would_clash_is_refused(conn, sent):
    _team(conn, "name", "/merge", "머지")
    _team(conn, "name", "/code", "합치기")
    code, out = _set("name", "/merge", "합치기", undo="1")
    assert code == 200 and out["ok"] is False and out["clash"] is True and "bad" not in out
    assert out["msg"] == "전 팀 이름 「합치기」는 팀이 「코드」 화면에 건 이름이다"
    code, out = _set("name", "/merge", "결정", undo="1")
    assert out["msg"] == "전 팀 이름 「결정」은 이미 화면 이름이다" and sent == []
    assert _set("name", "/merge", "머지함", "lock", undo="1")[1]["ok"]


@pytest.mark.parametrize("form", [
    {"kind": "other", "key": "/merge", "act": "set"},
    {"kind": "name", "key": "/merge", "act": "own"},
    {"kind": "name", "key": "/merge", "act": "follow"},
    {"kind": "name", "key": "/never-seen", "act": "see"},
    {"kind": "name", "key": "launch.pace", "act": "see"},
    {"kind": "group", "key": "+1", "act": "see"},
    {"kind": "group", "key": "/merge", "act": "see"},
    {"kind": "name", "key": "/merge", "act": "set", "value": "머지", "mode": ""},
])
def test_bad_requests(conn, sent, form):
    code, out = _post(**form)
    assert code == 400 and out["ok"] is False and out["msg"] and sent == []


def test_key_over_64_is_refused(conn, sent, monkeypatch):
    long = "/" + "a" * 60
    monkeypatch.setattr(ui, "factory_name", lambda p: "긴 화면" if p == long else None)
    code, out = _post(kind="name", key=long, act="set", value="긴", mode="default")
    assert code == 400 and out["msg"] == "주소가 길어 걸 수 없다" and sent == []


@pytest.mark.parametrize("code,msg", [(0, "팀 서버가 답하지 않는다"), (403, "이제 팀 관리자가 아니다")])
def test_server_failures_say_why(conn, monkeypatch, code, msg):
    api = team_fixture.FakeApi(monkeypatch)
    if code:
        api.on("POST", "/console-settings/", code, {"error": "forbidden"})
    for act in (lambda: _set("name", "/merge", "머지"), lambda: _clear("name", "/merge")):
        got_code, out = act()
        assert got_code == 200 and out == {"ok": False, "msg": msg, "prev": None, "seat": None}
    if code == 403:
        assert teamjobs.my_role(conn) == "member"


def test_see_changes_nothing(conn, sent):
    _team(conn, "group", "/inbox", "살피기", "lock")
    code, out = _post(kind="group", key="/inbox", act="see")
    assert code == 200 and out == {"ok": True, "msg": "", "prev": None,
                                   "seat": {"value": "살피기", "mode": "lock", "by": "팀 관리자 boss · 12-22 10:05"}}
    assert _post(kind="name", key="/merge", act="see")[1]["seat"] is None and sent == []


@pytest.mark.parametrize("kind", ["", "spec"])
def test_spec_path_is_unchanged(conn, sent, kind):
    form = {"key": "launch.pace", "act": "set", "value": "low", "mode": "default", "confirm": "1"}
    code, out = _post(**({**form, "kind": kind} if kind else form))
    assert code == 200 and out["ok"] and "row" in out and "seat" not in out
    assert sent[0][1] == "launch.pace"


def test_settings_at_menu_key_goes_to_the_menu_row(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        for key in ("menu.name.merge", "menu.group.inbox", "menu.name.a_2d_b.c"):
            code, loc, _body = c.get_raw(f"/settings?at={key}")
            assert (code, loc) == (302, f"/settings/menu?at={key}"), key
        for q in ("?at=launch.pace", "?at=menu.name.a_zz_b", "?at=menu.home", ""):
            code, loc, _body = c.get_raw("/settings" + q)
            assert code == 200 and not loc, q
