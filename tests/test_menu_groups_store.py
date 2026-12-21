"""묶음 고치기의 저장 꼴(이슈 #20514) — `menu.tools` 행의 `names`·`gone`·새 묶음 열쇠. 적재는 관대, 저장은 엄격, 옛 행과 글자가 같다."""
import json
import os

import pytest

import console  # noqa: F401 — 플러그인 메뉴까지 실린 모집단으로 잰다
import mymenu
import people
import tracker
import ui

MINE = ["/issues", "/decisions", "/merge", "/infra", "/batch"]
ORDER = [["/infra", ["/infra", "/update"]], ["+1", ["/repos", "/rules"]], ["/issues", ["/inbox"]]]
FULL = {"order": ORDER, "hide": ["/live"], "names": {"/infra": "운영", "+1": "저장소 관리"}, "gone": ["/inbox"]}
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "group_name_cases.json"), encoding="utf-8") as _f:
    CASES = json.load(_f)["cases"]


@pytest.fixture
def conn(monkeypatch):
    for n in ("_MINE", "_HOME", "_TOOLS", "_NAMES", "_TABS", "MANIFEST", "MANIFEST_URL", "NAV", "HIDDEN", "_HIDDEN_ROWS"):
        monkeypatch.setattr(ui, n, getattr(ui, n))
    monkeypatch.setattr(ui, "SUBNAV", dict(ui.SUBNAV))
    monkeypatch.setattr(ui, "DRAWER_EXTRA", dict(ui.DRAWER_EXTRA))
    for n, v in (("_PREV", None), ("_PREV_HOME", ""), ("_PREV_TOOLS", mymenu.KEEP), ("_PREV_NAMES", mymenu.KEEP)):
        monkeypatch.setattr(mymenu, n, v)
    c = tracker.connect()
    yield c
    c.close()


def _save(conn, tools=mymenu.KEEP, names=mymenu.KEEP):
    return mymenu.save(conn, list(MINE), None, tools, names)


def _raw(conn):
    return people.pref_get(conn, mymenu.TOOLS_KEY, None, None)


# ── 왕복·옛 꼴 ────────────────────────────────────────────────────────────────

def test_round_trip(conn):
    _save(conn, FULL)
    assert json.loads(_raw(conn)) == FULL
    order, hide, names, gone = mymenu.load_tools(conn)
    assert order == [(g, ps) for g, ps in ORDER] and hide == ["/live"]
    assert names == FULL["names"] and gone == ["/inbox"]
    shell = ui.tools_shell()
    ui.set_tools((), ())
    assert mymenu.warm(conn) and ui.tools_shell() == shell
    assert shell["names"] == FULL["names"] and shell["gone"] == ["/inbox"]


def test_old_row_reads_as_no_group_edit_and_saves_back_to_the_same_bytes(conn):
    old = json.dumps({"order": [[g, [p for p, _l, _i in items]] for g, _gl, _gi, items in ui.menu_groups()], "hide": ["/live"]},
                     ensure_ascii=False)
    people.pref_set(conn, mymenu.TOOLS_KEY, None, old)
    order, hide, names, gone = mymenu.load_tools(conn)
    assert [g for g, _ps in order] == [g for g, _l, _i in ui.NAV] and hide == ["/live"] and (names, gone) == ({}, [])
    _save(conn, json.loads(old))
    assert _raw(conn) == old
    _save(conn, {**json.loads(old), "names": {}, "gone": []})               # 빈 칸은 싣지 않는다
    assert _raw(conn) == old


def test_rename_only_save_writes_a_row(conn):
    _save(conn, {"order": [], "hide": [], "names": {"/infra": " 운영  "}, "gone": []})
    assert json.loads(_raw(conn)) == {"order": [], "hide": [], "names": {"/infra": "운영"}}
    assert [lb for _g, lb, _i, _x in ui.tools_groups()][-1] == "운영"


def test_factory_name_is_not_stored(conn):
    _save(conn, {"order": [], "hide": [], "names": {"/infra": "시스템", "/docs": ""}})
    assert json.loads(_raw(conn)) == {"order": [], "hide": []}


@pytest.mark.parametrize("raw, want", [
    ('{"order": [["+1", ["/repos"]], ["/docs", []]]}', ([("/docs", [])], [], {}, [])),                 # 이름 없는 새 묶음
    ('{"order": [["+0", []], ["+1x", []], ["+1", []]], "names": {"+1": "가", "+01": "나", "+0": "다"}}', ([("+1", [])], [], {"+1": "가"}, [])),
    ('{"names": {"/docs": 3, "/infra": "", "/issues": "일"}, "gone": "x"}', ([], [], {"/issues": "일"}, [])),
    ('{"names": ["x"], "gone": [3, "+1", "/inbox", "/inbox"]}', ([], [], {}, ["/inbox"])),
    ('{"order": [["/inbox", []]], "gone": ["/inbox"]}', ([("/inbox", [])], [], {}, [])),              # 차례와 겹친 지움은 차례가 이긴다
    ('{"names": {"+3": "떠돌이", "/inbox": "함"}, "gone": ["/inbox"]}', ([], [], {}, ["/inbox"])),       # 자리 없는 새 묶음·지운 묶음의 이름
])
def test_load_is_lenient(conn, raw, want):
    people.pref_set(conn, mymenu.TOOLS_KEY, None, raw)
    assert mymenu.load_tools(conn) == want


# ── 거절 갈래 ─────────────────────────────────────────────────────────────────

def _t(order=(), names=None, gone=()):
    return {"order": [list(e) for e in order], "hide": [], "names": names or {}, "gone": list(gone)}


ALL = [g for g, _l, _i in ui.NAV]


@pytest.mark.parametrize("tools, why", [
    ({"order": [], "hide": [], "label": {}}, "꼴이 아니다"),
    ({"order": [], "hide": [], "names": []}, "꼴이 아니다"),
    ({"order": [], "hide": [], "gone": {}}, "꼴이 아니다"),
    (_t(names={"/infra": 3}), "꼴이 아니다"),
    (_t(gone=[["/inbox"]]), "꼴이 아니다"),
    (_t(gone=["/inbox", "/inbox"]), "겹친 묶음"),
    (_t([["+0", []]], {"+0": "가"}), "모르는 묶음"),
    (_t([["+1234567", []]], {"+1234567": "가"}), "모르는 묶음"),
    (_t([["+1\n", []]], {"+1\n": "가"}), "모르는 묶음"),
    (_t(names={"/nope": "가"}), "모르는 묶음"),
    (_t(names={"+1": "가"}), "모르는 묶음"),                                  # 차례에 없는 새 묶음
    (_t(gone=["/nope"]), "모르는 묶음"),
    (_t([["+1", []]], {"+1": "가"}, ["+1"]), "공장 묶음"),
    (_t([["/inbox", []]], gone=["/inbox"]), "지운 묶음"),
    (_t(names={"/inbox": "함"}, gone=["/inbox"]), "지운 묶음"),
    (_t([["+1", []]]), "이름이 있어야"),
    (_t([["+1", []]], {"+1": "  "}), "이름이 있어야"),
    (_t(gone=ALL), "하나는"),
    (_t([[f"+{i}", []] for i in range(1, 6)], {f"+{i}": f"새{i}" for i in range(1, 6)}), "8개까지"),
    (_t(names={"/infra": "가" * 13}), "12자까지"),
    (_t(names={"/infra": "가\n나"}), "제어 글자"),
    (_t(names={"/infra": "운영 묶음"}), "저절로 붙는다"),
    (_t(names={"/infra": "기록"}), "묶음이 이미 있다"),
    (_t([["+1", []], ["+2", []]], {"+1": "Ops", "+2": "ops"}), "묶음이 이미 있다"),
    (_t(names={"/infra": "알림"}), "화면 이름이다"),
])
def test_save_refuses_and_writes_nothing(conn, tools, why):
    with pytest.raises(ValueError, match=why):
        _save(conn, tools)
    assert _raw(conn) is None and people.pref_get(conn, mymenu.KEY, None, None) is None


def test_group_max_is_reachable(conn):
    n = mymenu.GROUP_MAX
    assert n == 8
    new = [f"+{i}" for i in range(1, n - len(ALL) + 2)]                     # 공장 하나를 지우고 하나를 더 둔다
    _save(conn, _t([[k, []] for k in new], {k: f"새{k[1:]}" for k in new}, ["/inbox"]))
    assert len(ui.tools_groups()) == n


def test_only_a_save_that_adds_groups_is_refused_above_the_max(conn, monkeypatch):
    """사이트가 숨겼던 묶음이 돌아와 저장값이 이미 상한을 넘었다 — 늘리는 저장만 거절하고 그대로거나 줄이는 저장은 받는다(되돌리기 포함)."""
    n = mymenu.GROUP_MAX
    new = [f"+{i}" for i in range(1, n - len(ALL) + 2)]
    names = {k: f"새{k[1:]}" for k in new}
    over = _t([[k, []] for k in new], names)                                # 공장 넷 + 새 다섯 = 아홉
    with pytest.raises(ValueError, match=f"{n}개까지"):
        _save(conn, over)                                                   # 여덟 밑에서 넘기는 저장은 거절
    monkeypatch.setattr(mymenu, "GROUP_MAX", n + 1)
    _save(conn, over)
    monkeypatch.setattr(mymenu, "GROUP_MAX", n)
    _save(conn, _t([[k, []] for k in new], {**names, "/infra": "운영"}))      # 이름만 고친 저장
    assert len(ui.tools_groups()) == n + 1
    more = [*new, "+9"]
    with pytest.raises(ValueError, match=f"{n}개까지"):
        _save(conn, _t([[k, []] for k in more], {**names, "+9": "아홉"}))
    _save(conn, _t([[k, []] for k in new], names, ["/inbox"]))              # 줄이는 저장
    _save(conn, _t([[k, []] for k in new], names))                          # 그 저장의 되돌리기 — 직전 저장값의 수까지는 받는다
    assert len(ui.tools_groups()) == n + 1


def test_all_factory_groups_may_go_when_a_new_one_stands(conn):
    _save(conn, _t([["+1", ["/issues"]]], {"+1": "하나"}, ALL))
    assert [g for g, _l, _i, _x in ui.tools_groups()] == ["+1"]


def test_gone_group_name_is_free(conn):
    _save(conn, _t(names={"/infra": "기록"}, gone=["/docs"]))                # 견주는 것은 서는 묶음뿐이다
    assert mymenu.load_tools(conn)[2] == {"/infra": "기록"}


# ── 이름 판정 표 ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("c", CASES, ids=[c["why"] for c in CASES])
def test_name_case_table(c):
    try:
        v, err = mymenu.norm_group(c["raw"], c["own"]), ""
        groups = [("@", v or c["own"], c["own"])] + [(f"+{i}", n, n) for i, n in enumerate(c["groups"], 1)]
        hit = [x for x in mymenu.group_clashes(groups, {f"/s{i}": n for i, n in enumerate(c["screens"])}) if x[1] == "@"]
        if hit:
            v, err = None, mymenu.group_clash_text(hit[0])
    except ValueError as e:
        v, err = None, str(e)
    assert (v, err) == (c["value"], c["error"])


# ── 화면 이름과 묶음 이름의 겹침은 두 몸을 다 읽고 잰다 ───────────────────────

def test_overlap_uses_the_screen_names_of_the_same_request(conn):
    _save(conn, _t(names={"/infra": "배치"}), {"name": {"/batch": "예약 일"}, "tab": {}})          # 화면이 비킨 이름은 받는다
    assert ui.tools_shell()["names"] == {"/infra": "배치"}
    with pytest.raises(ValueError, match="화면 이름이다|이미 메뉴에 있다"):
        _save(conn, names=None)                                                                  # 화면 이름을 돌리면 다시 겹친다
    assert ui.screen_name("/batch", "배치") == "예약 일"


def test_renaming_a_screen_to_my_group_name_is_refused(conn):
    _save(conn, _t(names={"/infra": "운영"}))
    before = _raw(conn)
    with pytest.raises(ValueError, match="「운영」이 이미 메뉴에 있다"):
        _save(conn, names={"name": {"/batch": "운영"}, "tab": {}})
    assert _raw(conn) == before and people.pref_get(conn, mymenu.NAMES_KEY, None, None) is None
    with pytest.raises(ValueError, match="화면 이름이다"):                                         # 둘을 함께 고치면 묶음 쪽 글이다
        _save(conn, _t(names={"/docs": "모음"}), {"name": {"/batch": "모음"}, "tab": {}})


def test_stored_overlap_is_tolerated_but_a_new_one_is_not(conn):
    # 업데이트로 같은 이름의 화면이 생긴 꼴 — 행을 손으로 넣는다
    people.pref_set(conn, mymenu.TOOLS_KEY, None, json.dumps(_t(names={"/infra": "알림"}), ensure_ascii=False))
    _save(conn)
    _save(conn, _t(names={"/infra": "알림", "/docs": "모음"}))
    _save(conn, names={"name": {"/batch": "예약 일"}, "tab": {}})
    with pytest.raises(ValueError, match="「할 일」은 화면 이름이다"):
        _save(conn, _t(names={"/infra": "알림", "/docs": "할 일"}))
    # 겹침을 푼 저장도 되돌릴 수 있다 — 직전 저장값의 겹침은 새로 만든 것이 아니다
    _save(conn, _t(names={"/infra": "운영"}))
    _save(conn, json.loads(mymenu._PREV_TOOLS))
    assert mymenu.load_tools(conn)[2]["/infra"] == "알림"


# ── 되돌리기 ──────────────────────────────────────────────────────────────────

def test_undo_brings_the_group_edit_back(conn):
    _save(conn, FULL)
    assert mymenu._PREV_TOOLS == ""
    _save(conn, None)                                                       # 「기본 차례로」
    assert _raw(conn) is None and ui.tools_groups() == ui.menu_groups()
    _save(conn, json.loads(mymenu._PREV_TOOLS))
    assert json.loads(_raw(conn)) == FULL
    _save(conn, {"order": [], "hide": []})                                  # `names`·`gone` 없는 몸은 「묶음 고침 없음」
    assert mymenu.load_tools(conn)[2:] == ({}, []) and json.loads(mymenu._PREV_TOOLS) == FULL


def test_undo_accepts_a_group_the_site_has_hidden_since(conn):
    _save(conn, _t(names={"/docs": "모음"}, gone=["/inbox"]))
    row = json.loads(_raw(conn))
    ui.apply_hidden([p for g in ("/docs", "/inbox") for p, _l, _i in ui.drawer_items(g, "")])
    assert {"/docs", "/inbox"}.isdisjoint(g for g, _l, _i in ui.NAV)
    _save(conn, None)
    _save(conn, row)
    assert json.loads(_raw(conn)) == row
