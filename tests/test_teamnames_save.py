"""팀에 건 이름 곁에서 내 이름을 저장하는 규칙(이슈 #20622 작업 2) — 잠긴 칸, 공장 이름 고르기, 겹침."""
import json

import pytest

import console  # noqa: F401 — 플러그인 메뉴까지 실린 모집단으로 잰다
import mymenu
import mymenu_page
import people
import teamnames
import teamset
import tracker
import ui

MINE = ["/issues", "/decisions", "/merge", "/infra", "/batch"]


@pytest.fixture
def conn(monkeypatch):
    for n in ("_MINE", "_HOME", "_TOOLS", "_NAMES", "_TABS", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, n, getattr(ui, n))
    monkeypatch.setattr(ui, "TAB_LABELS", {})
    for n, v in (("_PREV", None), ("_PREV_HOME", ""), ("_PREV_TOOLS", mymenu.KEEP), ("_PREV_NAMES", mymenu.KEEP),
                 ("_TEAM", {"name": {}, "group": {}})):
        monkeypatch.setattr(mymenu, n, v)
    teamset._LAST_PRINT[0] = None
    c = tracker.connect()
    yield c
    c.close()


def _team(conn, kind, path, value, mode="default"):
    tracker.setting_set(conn, teamset.PREFIX + teamnames.key_of(kind, path),
                        json.dumps({"value": value, "mode": mode, "by": "boss", "at": "2026-12-22", "seq": 1}))


def _save(conn, name=None, tab=None, groups=mymenu.KEEP, mine=MINE, skipped=None):
    tools = groups if groups is mymenu.KEEP or groups is None else {"order": [], "hide": [], "names": groups}
    names = mymenu.KEEP if name is None and tab is None else {"name": name or {}, "tab": tab or {}}
    return mymenu.save(conn, list(mine), None, tools, names, skipped=skipped)


def _already(v, josa="가"):
    return f"「{v}」{josa} 이미 메뉴에 있다 — 다른 이름을 적는다"


# ── 공장 이름 고르기 ──────────────────────────────────────────────────────────

def test_factory_name_is_stored_under_team_row(conn):
    _team(conn, "name", "/merge", "머지")
    _team(conn, "group", "/docs", "서재")
    _save(conn, {"/merge": "머지 큐"}, {"/merge": "머지 큐"}, {"/docs": "기록"})
    # 짧은 이름이 제 메뉴 이름과 같으면 팀 칸에서도 담지 않는다
    assert mymenu.load_names(conn) == ({"/merge": "머지 큐"}, {})
    assert mymenu.load_tools(conn)[2] == {"/docs": "기록"}
    assert ui.screen_name("/merge", "머지 큐") == "머지 큐" and ui.group_label_of("/docs") == "기록"


def test_factory_tab_is_stored_when_team_name_would_stand(conn):
    _team(conn, "name", "/merge", "머지")
    _save(conn, tab={"/merge": "머지 큐"})
    assert mymenu.load_names(conn) == ({}, {"/merge": "머지 큐"})


def test_factory_name_is_not_stored_without_team_row(conn):
    _team(conn, "name", "/batch", "작업")
    _save(conn, {"/merge": "머지 큐"}, {"/merge": "머지 큐"}, {"/docs": "기록"})
    assert mymenu.load_names(conn) == ({}, {}) and mymenu.load_tools(conn)[2] == {}


def test_factory_choice_that_meets_a_team_name_is_refused(conn):
    _team(conn, "name", "/decisions", "정할 것")
    _team(conn, "name", "/batch", "결정")
    with pytest.raises(ValueError, match=_already("결정", "이")):
        _save(conn, {"/decisions": "결정"})


# ── 잠긴 칸 ───────────────────────────────────────────────────────────────────

def test_locked_names_are_skipped_and_the_rest_is_saved(conn):
    _save(conn, {"/merge": "내 머지"}, {"/merge": "내탭"}, {"/docs": "내 서재"})
    _team(conn, "name", "/merge", "머지", "lock")
    _team(conn, "group", "/docs", "서재", "lock")
    order = list(reversed(MINE))
    skipped = []
    _save(conn, {"/merge": "합치는 곳", "/batch": "배치 작업"}, {"/merge": "내탭"}, {"/docs": "책장", "/infra": "운영"},
          mine=order, skipped=skipped)
    assert skipped == [("name", "/merge", "합치는 곳"), ("group", "/docs", "책장")]
    assert mymenu.load(conn) == order
    assert mymenu.load_names(conn) == ({"/merge": "내 머지", "/batch": "배치 작업"}, {"/merge": "내탭"})
    assert mymenu.load_tools(conn)[2] == {"/docs": "내 서재", "/infra": "운영"}


def test_locked_cell_sent_as_stored_is_not_skipped(conn):
    _save(conn, {"/merge": "내 머지"}, {}, {"/docs": "내 서재"})
    _team(conn, "name", "/merge", "머지", "lock")
    _team(conn, "group", "/docs", "서재", "lock")
    skipped = []
    _save(conn, {"/merge": "내 머지"}, {}, {"/docs": "내 서재"}, skipped=skipped)
    assert skipped == []


def test_locked_cell_without_own_name_stays_empty(conn):
    _team(conn, "name", "/merge", "머지", "lock")
    skipped = []
    _save(conn, {}, {"/merge": "합침"}, {}, skipped=skipped)
    assert skipped == [("name", "/merge", "합침")] and mymenu.load_names(conn) == ({}, {})


def test_deleting_rows_keeps_locked_names(conn):
    _save(conn, {"/merge": "내 머지", "/batch": "배치 작업"}, {"/merge": "내탭"}, {"/docs": "내 서재", "/infra": "운영"})
    _team(conn, "name", "/merge", "머지", "lock")
    _team(conn, "group", "/docs", "서재", "lock")
    skipped = []
    mymenu.save(conn, list(MINE), None, None, None, skipped=skipped)
    assert skipped == []
    assert mymenu.load_names(conn) == ({"/merge": "내 머지"}, {"/merge": "내탭"})
    assert mymenu.load_tools(conn) == ([], [], {"/docs": "내 서재"}, [])


# ── 겹침 ──────────────────────────────────────────────────────────────────────

def test_old_team_clash_does_not_block_other_edits(conn):
    _save(conn, {"/batch": "머지"})
    _team(conn, "name", "/merge", "머지")
    order = ["/batch", "/issues", "/decisions", "/merge", "/infra"]
    assert _save(conn, mine=order) == order                                   # 차례만
    _save(conn, {"/batch": "머지", "/decisions": "정할 것"})                   # 다른 이름만
    assert mymenu.load_names(conn)[0] == {"/batch": "머지", "/decisions": "정할 것"}


def test_undo_brings_back_an_old_team_clash(conn):
    _save(conn, {"/batch": "머지"})
    _team(conn, "name", "/merge", "머지")
    _save(conn, {"/batch": "배치 작업"})
    _save(conn, {"/batch": "머지"})
    assert mymenu.load_names(conn)[0] == {"/batch": "머지"}


@pytest.mark.parametrize("mode", ["default", "lock"])
def test_new_name_meeting_a_team_name_is_refused(conn, mode):
    _team(conn, "name", "/merge", "머지", mode)
    with pytest.raises(ValueError) as e:
        _save(conn, {"/batch": "머지"})
    assert str(e.value) == _already("머지")
    assert mymenu.load_names(conn) == ({}, {})


def test_new_clash_between_own_names_is_still_refused(conn):
    _save(conn, {"/batch": "머지"})
    _team(conn, "name", "/merge", "머지")
    with pytest.raises(ValueError, match="이미 메뉴에 있다"):
        _save(conn, {"/batch": "머지", "/decisions": "머지"})


def test_group_named_like_a_team_screen_is_refused(conn):
    _team(conn, "name", "/merge", "머지")
    with pytest.raises(ValueError) as e:
        _save(conn, groups={"/docs": "머지"})
    assert str(e.value) == "「머지」는 화면 이름이다 — 묶음 이름은 화면 이름과 다르게 적는다"


def test_group_named_like_a_team_group_is_refused(conn):
    _team(conn, "group", "/infra", "서가")
    with pytest.raises(ValueError, match="「서가」 묶음이 이미 있다"):
        _save(conn, groups={"/docs": "서가"})


def test_screen_named_like_a_team_group_is_refused(conn):
    _team(conn, "group", "/docs", "서가")
    with pytest.raises(ValueError) as e:
        _save(conn, {"/batch": "서가"})
    assert str(e.value) == _already("서가")


def test_old_cross_clash_with_team_does_not_block(conn):
    _save(conn, {"/batch": "서가"}, groups={"/inbox": "머지"})
    _team(conn, "group", "/docs", "서가")
    _team(conn, "name", "/merge", "머지")
    order = list(reversed(MINE))
    assert _save(conn, mine=order) == order
    _save(conn, {"/batch": "서가", "/decisions": "정할 것"}, groups={"/inbox": "머지"})
    assert mymenu.load_names(conn)[0]["/decisions"] == "정할 것"


def test_resting_locked_own_names_make_no_clash(conn):
    _save(conn, {"/merge": "합치기"}, {"/merge": "합침"}, {"/docs": "서가"})
    _team(conn, "name", "/merge", "머지", "lock")
    _team(conn, "group", "/docs", "서재", "lock")
    _save(conn, {"/merge": "합치기", "/batch": "합치기", "/decisions": "합침"}, {"/merge": "합침"}, {"/docs": "서가", "/inbox": "서가"})
    assert mymenu.load_names(conn)[0]["/batch"] == "합치기"


def test_clashes_read_heard_names():
    row = {"value": "머지", "mode": "default", "by": "", "at": ""}
    assert mymenu.clashes({"/batch": "머지"}, {}, MINE, {"/merge": row}) == [("머지", "/batch", "/merge")]
    assert mymenu.clashes({"/batch": "머지"}, {}, MINE) == []
    assert mymenu.clashes({}, {}, MINE, {"/merge": row}) == []                # 팀 이름은 지은 것이 아니다


# ── 캐시와 답 ─────────────────────────────────────────────────────────────────

def test_cache_holds_heard_names_after_save(conn):
    _team(conn, "name", "/merge", "머지")
    _team(conn, "name", "/batch", "작업", "lock")
    _save(conn, {"/decisions": "정할 것"})
    assert ui.screen_name("/merge", "머지 큐") == "머지"
    assert ui.screen_name("/batch", "배치") == "작업"
    assert ui.screen_name("/decisions", "결정") == "정할 것"


def test_handle_save_answers(conn):
    def post(name):
        form = {"p": list(MINE), "n": [str(len(MINE))], "names": [json.dumps({"name": name, "tab": {}}, ensure_ascii=False)]}
        return mymenu_page.handle_save(form)

    assert post({"/batch": "배치 작업"}) == (200, "ok")
    _team(conn, "name", "/merge", "머지", "lock")
    code, body = post({"/batch": "배치 작업", "/merge": "합치는 곳"})
    assert code == 200 and json.loads(body) == {"skipped": [["name", "/merge", "합치는 곳"]]}
    assert people.pref_get(conn, mymenu.NAMES_KEY, None, "") and mymenu.load_names(conn)[0] == {"/batch": "배치 작업"}


def test_emptied_only_name_is_reported_when_locked(conn):
    """내 이름이 하나뿐인데 비우는 사이 팀이 잠갔다 — 팀 콘솔의 화면이 보내는 빈 몸에는 적은 글이 빈 채로 `skipped` 에 든다(이슈 #20622)."""
    _save(conn, {"/merge": "내 머지"}, {}, {"/docs": "내 서재"})
    _team(conn, "name", "/merge", "머지", "lock")
    _team(conn, "group", "/docs", "자료", "lock")
    code, body = mymenu_page.handle_save({"n": [str(len(MINE))], "p": list(MINE), "names": ['{"name":{},"tab":{}}'],
                                          "tools": ['{"order":[],"hide":[]}']})
    assert code == 200 and json.loads(body) == {"skipped": [["name", "/merge", ""], ["group", "/docs", ""]]}
    assert mymenu.load_names(conn) == ({"/merge": "내 머지"}, {}) and mymenu.load_tools(conn)[2] == {"/docs": "내 서재"}
