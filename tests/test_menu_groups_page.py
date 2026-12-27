"""묶음 고치기 화면의 서버 HTML 과 CSS(이슈 #20514 판 3 「3. 고치기 화면」) — 묶음 상자·머리·셈 글·빈 묶음·새 묶음·지운 묶음, 카드 바닥, 뿌리 값,
알림 조건, 좁은 폭 CSS 계약. 화면 스크립트(Task 3)가 읽는 DOM 계약만 재고 속성 차례는 못 박지 않는다."""
import json
import os
import re
from html import unescape

import pytest

import config
import menu_days
import mymenu
import mymenu_page
import ui

ST = {"state": "ok", "days": {}, "lo": "2026-11-11", "hi": "2026-12-10", "at": "2026-12-11 09:00", "err": None}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSS = open(os.path.join(ROOT, "web", "mymenu.css"), encoding="utf-8").read()


@pytest.fixture(autouse=True)
def _restore(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    for n in ("_MINE", "_HOME", "_TOOLS", "_NAMES", "_TABS", "MANIFEST", "MANIFEST_URL", "NAV", "HIDDEN", "_HIDDEN_ROWS"):
        monkeypatch.setattr(ui, n, getattr(ui, n))
    monkeypatch.setattr(mymenu, "_PREV", None)
    monkeypatch.setattr(menu_days, "state", lambda log_path, today=None: ST)
    ui.set_mine(("/issues", "/merge"))
    ui.set_names({}, {})
    ui.set_tools((), ())


def _page(**kw):
    return mymenu_page.render_page("T", {}, "/nonexistent-ops.log")


def _root(html):
    at = html.index('<section class="mm"')
    return html[at:html.index(">", at) + 1]


def _attr(tag, name):
    m = re.search(rf'\s{re.escape(name)}="([^"]*)"', tag)
    assert m, name
    return unescape(m.group(1))


def _json(html, name):
    return json.loads(_attr(_root(html), name))


def _rest(html):
    at = html.index('data-card="rest"')
    return html[at:html.index('data-card="hidden"')]


def _boxes(html):
    """묶음 상자 열쇠 → 상자 HTML(다음 상자 앞까지, 마지막은 카드 바닥 앞까지)."""
    rest = _rest(html)
    cut = rest.index('class="mm-cfoot mm-gfoot"')
    body = rest[:cut]
    parts = re.split(r'(?=<div class="mm-grp")', body)[1:]
    return {_attr(p, "data-group-box"): p for p in parts}


def _head(box):
    at = box.index('class="mm-ghead')
    return box[at:box.index('<ul class="mm-list"')]


def _text(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s)).strip()


def _tag(html, needle):
    at = html.index(needle)
    return html[html.rindex("<", 0, at):html.index(">", at) + 1]


FACTORY = [g for g, _l, _i in ui.NAV]


# ── 묶음 상자와 머리 ──────────────────────────────────────────────────────────

def test_every_standing_group_is_a_box_with_head_and_list():
    html = _page()
    boxes = _boxes(html)
    assert list(boxes) == FACTORY
    for key, label, _ic in ui.NAV:
        box = boxes[key]
        head = _head(box)
        assert f'data-g="{key}"' in head
        # 제목 구실은 이름 단추만 싼다 — 머리 전체면 읽는 이름에 셈과 메뉴가 붙는다. 이름을 되풀이하는 상자 읽기 이름은 없다
        h = re.search(r'<span class="mm-gh" role="heading" aria-level="3">(.*?</button>)</span>', head).group(1)
        assert 'data-act="grename"' in h and "mm-gbt" not in h and "rowmenu" not in h and "role=" not in box[:box.index('class="mm-ghead"')]
        # 이름 단추 — 글자 + 따로 선 낱말 「묶음」, 글자는 `.t`
        btn = re.search(r'<button[^>]*class="mm-lb"[^>]*data-act="grename"[^>]*>(.*?)</button>', head, re.S).group(1)
        assert f'<span class="t">{label}</span>' in btn and '<span class="gsx">묶음</span>' in btn
        ul = _tag(box, f'data-group="{key}"')
        assert f'data-gl="{label}"' in ul and f'aria-label="{label} 묶음"' in ul
        assert box.index("mm-ghead") < box.index("<ul") < box.index("mm-gempty")


def test_group_menu_buttons_carry_stable_acts():
    box = _boxes(_page())["/infra"]
    menu = box[box.index('class="rmenu"'):box.index("</details>")]
    acts = re.findall(r'data-act="([^"]+)"', menu)
    assert acts == ["grename", "gunname", "gup", "gdown", "gdel"]
    assert 'class="rowmenu"' in box and 'aria-label="시스템 묶음 메뉴"' in box
    assert "묶음 이름 바꾸기" in menu and "묶음 위로" in menu and "묶음 아래로" in menu and "묶음 지우기" in menu


def test_menu_off_states_at_the_ends_and_with_a_single_group():
    boxes = _boxes(_page())
    first, last, mid = (_head(boxes[k]) for k in (FACTORY[0], FACTORY[-1], FACTORY[1]))
    assert re.search(r'data-act="gup" aria-disabled="true"', first) and 'data-act="gdown" aria-disabled' not in first
    assert re.search(r'data-act="gdown" aria-disabled="true"', last) and 'data-act="gup" aria-disabled' not in last
    assert "aria-disabled" not in re.sub(r'data-act="gunname"[^>]*>', "", mid)
    # 설 묶음이 하나뿐이면 지울 수 없다
    ui.set_tools((), (), None, FACTORY[1:])
    one = _boxes(_page())
    assert list(one) == FACTORY[:1]
    head = _head(one[FACTORY[0]])
    assert re.search(r'data-act="gdel" aria-disabled="true"', head) and "묶음이 하나뿐이라 지울 수 없다" in _text(head)


def test_delete_line_names_where_the_screens_go():
    boxes = _boxes(_page())
    # 맨 위 묶음이면 아래 묶음 끝으로, 아니면 위 묶음 끝으로
    first = _text(_head(boxes["/issues"]))
    assert "든 화면" in first and "「기록」 묶음 끝으로 간다" in first
    n = len([p for _g, _l, _i, items in ui.menu_groups() if _g == "/infra" for p in items])
    infra = _text(_head(boxes["/infra"]))
    assert f"든 화면 {n}개는 「챙기기」 묶음 끝으로 간다" in infra
    assert "저장 전에는 「바꾼 것 버리기」로 돌린다" in infra


def test_delete_line_for_one_screen_uses_its_name_and_the_josa():
    ui.set_tools([("+1", ["/inbox"])], (), {"+1": "저장소 관리"})
    name = {p: lb for _g, _l, _i, items in ui.menu_groups() for p, lb, _ic in items}["/inbox"]
    why = _text(_head(_boxes(_page())["+1"]))
    assert f"든 화면 「{name}」{mymenu._iga(name, '은', '는')} 「" in why
    ui.set_tools([("+1", [])], (), {"+1": "빈것"})
    assert "든 화면이 없다" in _text(_head(_boxes(_page())["+1"]))


# ── 셈 글 ─────────────────────────────────────────────────────────────────────

def _count(box):
    return re.search(r'<span class="badge mm-gbt"[^>]*>([^<]*)</span>', box).group(1)


def test_count_text_counts_other_cards_and_omits_empty_parts():
    ui.set_mine(("/issues", "/merge"))
    ui.set_tools((), ["/rules"])
    boxes = _boxes(_page())
    work = {g: items for g, _l, _i, items in ui.menu_groups()}
    for key, items in work.items():
        paths = [p for p, _l, _i in items]
        mine = [p for p in paths if p in ("/issues", "/merge")]
        # 저절로 선 화면(앞 화면이 내 메뉴에 있는 것 — 기술지원·대화)은 내 메뉴 카드에 서니 내 메뉴로 센다
        auto = [p for p in paths if mymenu_page.AUTO_P.get(p) in ("/issues", "/merge")]
        hid = [p for p in paths if p == "/rules"]
        shown = len(paths) - len(mine) - len(auto) - len(hid)
        want = f"{shown}칸"
        extra = [t for t in ((f"내 메뉴 {len(mine) + len(auto)}" if mine or auto else ""), (f"숨김 {len(hid)}" if hid else "")) if t]
        if extra:
            want += " · 그 밖 " + " · ".join(extra)
        assert _count(boxes[key]) == want, key


def test_count_text_shape_matches_the_design_line():
    ui.set_mine(("/issues", "/decisions", "/merge", "/infra", "/sessions", "/dashboard"))
    ui.set_tools((), ["/rules", "/live"])
    boxes = _boxes(_page())
    assert re.fullmatch(r"\d+칸( · 그 밖 (내 메뉴 \d+( · 숨김 \d+)?|숨김 \d+))?", _count(boxes["/infra"]))


def test_zero_cells_are_written_and_a_screen_in_my_menu_and_hidden_counts_once():
    ps = [p for g, _l, _i, items in ui.menu_groups() if g == "/inbox" for p, _lb, _ic in items]
    ui.set_mine(tuple(ps[:2]))
    ui.set_tools((), [ps[2]])
    assert _count(_boxes(_page())["/inbox"]) == f"{len(ps) - 3}칸 · 그 밖 내 메뉴 2 · 숨김 1"
    ui.set_mine(tuple(ps))
    ui.set_tools((), [ps[0]])                                  # 숨겼어도 내 메뉴에 골랐으면 내 메뉴 카드에 선다
    assert _count(_boxes(_page())["/inbox"]) == f"0칸 · 그 밖 내 메뉴 {len(ps)}"


# ── 이름 단서 ─────────────────────────────────────────────────────────────────

def test_renamed_factory_group_shows_the_factory_name_and_unname():
    ui.set_tools((), (), {"/infra": "운영"})
    box = _boxes(_page())["/infra"]
    head = _head(box)
    assert '<span class="t">운영</span>' in head and 'data-gl="운영"' in box
    tag = re.search(r'<span class="mm-orig mm-gtag"[^>]*>([^<]*)</span>', head)
    assert tag and tag.group(1) == "공장 이름 시스템" and "hidden" not in tag.group(0)
    assert re.search(r'<span class="mi-head">공장 이름 시스템</span>', head)
    assert not re.search(r'<button[^>]*data-act="gunname"[^>]*hidden', head)
    assert "운영 묶음 — 공장 이름 시스템" in head or "운영 묶음, 공장 이름 시스템" in head          # 읽기 이름


def test_plain_factory_group_hides_the_unname_item():
    head = _head(_boxes(_page())["/infra"])
    assert re.search(r'data-act="gunname"[^>]*hidden|hidden[^>]*data-act="gunname"', head)
    assert re.search(r'<span class="mi-head"[^>]*hidden', head)
    assert re.search(r'class="mm-orig mm-gtag"[^>]*hidden', head)


def test_new_group_is_tagged_and_has_no_factory_name():
    ui.set_tools([("+1", ["/repos", "/rules"])], (), {"+1": "저장소 관리"})
    box = _boxes(_page())["+1"]
    head = _head(box)
    assert 'data-gfl=""' in box and '<span class="t">저장소 관리</span>' in head
    assert re.search(r'<span class="mm-orig mm-gtag"[^>]*>새 묶음</span>', head)
    assert re.search(r'data-act="gunname"[^>]*hidden|hidden[^>]*data-act="gunname"', head)      # 공장 이름이 없다
    assert box.count('data-p="/repos"') == 1 and box.count('data-p="/rules"') == 1


# ── 빈 묶음 ───────────────────────────────────────────────────────────────────

def test_empty_group_stands_with_head_and_a_drop_line():
    ui.set_tools([("+1", [])], (), {"+1": "빈것"})
    box = _boxes(_page())["+1"]
    assert "mm-ghead" in box and _count(box) == "0칸"
    ul = _tag(box, 'data-group="+1"')
    assert " hidden" in ul and "<li" not in box
    p = re.search(r'<p class="mm-gempty"[^>]*>(.*?)</p>', box, re.S)
    assert "hidden" not in p.group(0).split(">")[0]
    assert _text(p.group(1)) == mymenu_page.GEMPTY_NONE and "다른 묶음으로" in mymenu_page.GEMPTY_NONE


def test_group_whose_screens_all_sit_elsewhere_says_so_by_name():
    name = {p: lb for _g, _l, _i, items in ui.menu_groups() for p, lb, _ic in items}
    ui.set_tools([("+1", ["/todos"])], (), {"+1": "할일들"})
    ui.set_mine(("/issues", "/todos"))
    box = _boxes(_page())["+1"]
    assert "<li" not in box
    one = name["/todos"]
    assert _text(re.search(r'<p class="mm-gempty">(.*?)</p>', box).group(1)) == \
        f"든 화면 「{one}」{mymenu._iga(one, '은', '는')} 내 메뉴에 있다 — 이 묶음은 도구 모두에 안 선다."
    ui.set_tools([("+1", ["/todos"])], ["/todos"], {"+1": "할일들"})
    ui.set_mine(("/issues",))
    assert f"든 화면 「{one}」{mymenu._iga(one, '은', '는')} 숨긴 화면에 있다" in _text(_boxes(_page())["+1"])


def test_group_with_rows_has_an_empty_hidden_drop_line():
    box = _boxes(_page())["/issues"]
    p = re.search(r'<p class="mm-gempty"[^>]*>(.*?)</p>', box, re.S)
    assert p and "hidden" in p.group(0) and _text(p.group(1)) == ""
    assert " hidden" not in _tag(box, 'data-group="/issues"')


def test_two_hidden_and_mine_screens_use_one_josa_for_the_last_name():
    name = {p: lb for _g, _l, _i, items in ui.menu_groups() for p, lb, _ic in items}
    ui.set_tools([("+1", ["/repos", "/rules"])], ["/rules"], {"+1": "저장소 관리"})
    ui.set_mine(("/issues", "/repos"))
    box = _boxes(_page())["+1"]
    assert "<li" not in box
    a, b = name["/repos"], name["/rules"]
    assert f"든 화면 「{a}」·「{b}」{mymenu._iga(b, '은', '는')} 내 메뉴나 숨긴 화면에 있다 — 이 묶음은 도구 모두에 안 선다" in _text(box)


# ── 지운 묶음 ─────────────────────────────────────────────────────────────────

def test_deleted_group_has_no_box_and_is_carried_on_the_root():
    ui.set_tools((), (), None, ["/inbox", "/infra"])
    html = _page()
    assert list(_boxes(html)) == ["/issues", "/docs"]
    assert 'data-group="/inbox"' not in html and 'data-group-box="/infra"' not in html
    assert _json(html, "data-ggone") == ["/inbox", "/infra"]
    # 공장 묶음 이름표는 지운 것도 든다 — 화면이 되살릴 때 읽는다
    assert list(_json(html, "data-gfactory")) == FACTORY


# ── 뿌리 값 ───────────────────────────────────────────────────────────────────

def test_root_carries_names_gone_factory_keep_and_max():
    ui.set_tools([("+1", ["/repos"]), ("/infra", [])], (), {"+1": "저장소 관리", "/infra": "운영", "/zz-site-hidden": "숨긴"},
                 ["/inbox", "/zz-site-gone"])
    html = _page()
    assert _json(html, "data-gnames") == {"+1": "저장소 관리", "/infra": "운영"}
    assert _json(html, "data-ggone") == ["/inbox"]
    assert _json(html, "data-gfactory") == {g: lb for g, lb, _i in ui.NAV}
    assert list(_json(html, "data-gfactory")) == FACTORY
    keep = _json(html, "data-gkeep")
    assert keep["names"] == {"/zz-site-hidden": "숨긴"} and keep["gone"] == ["/zz-site-gone"]
    assert _attr(_root(html), "data-group-max") == str(mymenu.GROUP_MAX) == "8"


def test_root_keep_is_empty_for_a_plain_menu():
    html = _page()
    assert _json(html, "data-gkeep") == {"order": [], "names": {}, "gone": []}
    assert _json(html, "data-gnames") == {} and _json(html, "data-ggone") == []


def test_root_keep_holds_order_entries_that_have_no_box():
    ui.set_tools([("/infra", ["/batch"]), ("/zz-gone-group", ["/zz-off"])], ())
    keep = _json(_page(), "data-gkeep")
    assert keep["order"] == [["/zz-gone-group", ["/zz-off"]]]


# ── at_default·알림 ───────────────────────────────────────────────────────────

def _tfoot(html):
    return _tag(html, 'class="mm-tfoot"')


def test_reset_foot_hides_at_factory_form_and_shows_for_every_group_edit():
    assert " hidden" in _tfoot(_page())
    cases = {
        "이름": lambda: ui.set_tools((), (), {"/infra": "운영"}),
        "차례": lambda: ui.set_tools([("/infra", []), ("/issues", [])], ()),
        "새 묶음": lambda: ui.set_tools([("+1", [])], (), {"+1": "새것"}),
        "지운 묶음": lambda: ui.set_tools((), (), None, ["/inbox"]),
    }
    for what, setup in cases.items():
        setup()
        assert " hidden" not in _tfoot(_page()), what
        ui.set_tools((), ())


def test_restnote_shows_only_when_my_groups_differ_from_factory():
    ui.set_mine(("/issues", "/merge"))
    html = _page()
    notes = re.findall(r'<span class="mm-restnote"[^>]*>', html)
    assert len(notes) == 2 and all(" hidden" in n for n in notes)            # 카드 바닥 알림 + 빈 상태 글
    ui.set_tools((), (), {"/infra": "운영"})
    html = _page()
    notes = re.findall(r'<span class="mm-restnote"[^>]*>', html)
    assert len(notes) == 2 and all(" hidden" not in n for n in notes)
    assert "다 빼면 기본 모양이라 내 묶음은 쉰다(지우지 않는다)" in _text(html)


def test_restnote_also_shows_for_a_screen_moved_between_groups():
    ui.set_tools([("/issues", ["/repos"])], ())            # 공장 차례 밖의 소속 — 판단 47 이 화면 소속도 내 묶음으로 센다
    assert all(" hidden" not in n for n in re.findall(r'<span class="mm-restnote"[^>]*>', _page()))


# ── 카드 바닥 ─────────────────────────────────────────────────────────────────

def _foot(html):
    rest = _rest(html)
    return rest[rest.index('class="mm-cfoot mm-gfoot"'):]


def test_foot_has_add_button_and_reset_with_loss_line():
    ui.set_tools([("+1", []), ("/infra", [])], (), {"+1": "새것", "/infra": "운영", "/docs": "문서들"}, ["/inbox"])
    foot = _foot(_page())
    assert re.search(r'<button[^>]*data-act="gadd"[^>]*>묶음 더하기</button>', foot)
    assert 'aria-disabled' not in re.search(r'<button[^>]*data-act="gadd"[^>]*>', foot).group(0)
    assert re.search(r'<button[^>]*data-act="tools-reset"[^>]*>기본 차례로</button>', foot)
    loss = re.search(r'<span class="mm-tloss"[^>]*>(.*?)</span>', foot, re.S)
    assert _text(loss.group(1)) == "내가 만든 묶음 1 · 바꾼 이름 2 · 지운 묶음 1 — 공장 꼴로 돌아간다"


def test_loss_line_hides_zero_parts_and_itself():
    foot = _foot(_page())
    assert " hidden" in re.search(r'<span class="mm-tloss"[^>]*>', foot).group(0)
    ui.set_tools([("/infra", []), ("/issues", [])], ())                      # 차례만 바뀌었다 — 센 수로 말할 것이 없다
    foot = _foot(_page())
    assert " hidden" in re.search(r'<span class="mm-tloss"[^>]*>', foot).group(0)
    ui.set_tools((), (), {"/infra": "운영"})
    loss = re.search(r'<span class="mm-tloss"[^>]*>(.*?)</span>', _foot(_page()), re.S)
    assert _text(loss.group(1)) == "바꾼 이름 1 — 공장 꼴로 돌아간다"


def test_add_button_goes_off_at_the_limit_and_says_why():
    order = [(f"+{i}", []) for i in range(1, 5)]
    names = {f"+{i}": f"새{i}" for i in range(1, 5)}
    ui.set_tools(order, (), names)                            # 공장 넷 + 새 넷 = 여덟
    foot = _foot(_page())
    btn = re.search(r'<button[^>]*data-act="gadd"[^>]*>', foot).group(0)
    assert 'aria-disabled="true"' in btn and " disabled" not in btn
    why = re.search(r'<span class="mm-gwhy"[^>]*>(.*?)</span>', foot, re.S)
    assert _text(why.group(1)) == "묶음은 8개까지 둔다" and "hidden" not in why.group(0).split(">")[0]


def test_reason_line_is_hidden_below_the_limit():
    why = re.search(r'<span class="mm-gwhy"[^>]*>', _foot(_page())).group(0)
    assert " hidden" in why


# ── 새 묶음 틀·소개 ───────────────────────────────────────────────────────────

def test_template_for_a_new_box_reuses_the_server_markup():
    html = _page()
    tpl = re.search(r'<template class="mm-gtpl">(.*?)</template>', html, re.S).group(1)
    assert '<div class="mm-grp"' in tpl and 'data-group-box="{k}"' in tpl and 'data-g="{k}"' in tpl and 'data-group="{k}"' in tpl
    assert '<span class="t">{n}</span>' in tpl and 'data-gl="{n}"' in tpl and 'aria-label="{n} 묶음"' in tpl
    assert 'data-gfl=""' in tpl and re.search(r'class="mm-orig mm-gtag"[^>]*>새 묶음<', tpl)
    assert re.findall(r'data-act="([^"]+)"', tpl[tpl.index('class="rmenu"'):]) == ["grename", "gunname", "gup", "gdown", "gdel"]
    assert "<li" not in tpl and 'class="mm-gempty"' in tpl
    assert "{k}" not in html.replace(tpl, "")                 # 틀 밖에는 자리표시자가 새지 않는다


def test_rest_card_intro_and_badge():
    html = _page()
    assert "묶음은 이 관제소에 저장돼 폰과 데스크톱에 같이 선다" in _rest(html)
    assert 'id="mm-tools"' in html
    total = len(re.findall(r'<li class="mm-row[^"]*" data-p=', _rest(html).split("<template")[0]))
    assert re.search(rf'<span class="badge mm-badge">{total}칸 · 묶음 {len(ui.NAV)}</span>', _rest(html))


def test_no_forbidden_words_on_screen():
    html = _page()
    visible = re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.S)
    shown = _text(_rest(visible)) + _text(re.search(r'data-card="mine".*?data-card="rest"', visible, re.S).group(0))
    assert "그룹" not in shown and "원래 이름" not in shown


# ── 좁은 폭·터치 CSS 계약 ─────────────────────────────────────────────────────

def test_css_head_height_follows_pointer_and_layout_follows_width():
    assert re.search(r"\.mm-ghead\{[^}]*min-height:var\(--mm-row\)", CSS)           # 마우스 40 · 터치 48 은 --mm-row 가 든다
    assert "--mm-row:40px" in CSS and re.search(r"@media \(pointer:coarse\)\{\.mm\{--mm-row:48px", CSS)
    narrow = CSS[CSS.index("@media (max-width:599px)"):]
    assert ".mm-ghead" in narrow and re.search(r"\.mm-gbt\{[^}]*white-space:normal", narrow)         # 셈은 두 줄까지 접힌다
    assert re.search(r"-webkit-line-clamp:2", narrow[narrow.index(".mm-gbt"):narrow.index(".mm-gbt") + 300])


def test_css_has_group_box_empty_line_and_foot_rules():
    for sel in (".mm-grp{", ".mm-ghead{", ".mm-ghead .gsx{", ".mm-gempty{", ".mm-gfoot", ".mm-tloss", ".mm-restnote", ".mm-gwhy"):
        assert sel in CSS, sel
    assert ".mm-gsub" not in CSS                                                     # 옛 묶음 머리 줄은 걷었다
    assert "calc(" in CSS[CSS.index(".mm-gempty{"):CSS.index(".mm-gempty{") + 200]


def test_row_menu_moves_to_another_group_only_in_the_tools_card():
    """「다른 묶음으로」는 행 HTML 에 늘 들고, 내 메뉴에서는 CSS 가 감춘다(숨긴 화면 행은 메뉴 자체가 없다). 꺼진 행은 묶음이 없어 칸도 없다."""
    ui.set_mine(("/issues", "/zz-off"))
    rows = re.findall(r'<li class="mm-row[^"]*".*?</li>', _page().split("<template")[0], re.S)
    for r in rows:
        assert ('data-act="sub"' in r) == (' data-g="' in r), r[:120]
    assert ".mm .mm-list[data-list=mine] .mm-row .mm-submi{display:none}" in CSS
    assert ".mm .rmenu.mm-l2on>:not(.mm-l2),.mm .rmenu:not(.mm-l2on)>.mm-l2{display:none !important}" in CSS


def test_css_disabled_menu_items_look_disabled():
    """끝이라 못 누르는 「묶음 위로」 들은 흐린 글이고 올려도 바탕이 안 선다(`aria-disabled` — 초점은 받는다)."""
    assert ".mm .rmenu button.mi[aria-disabled=true]{color:var(--muted);cursor:not-allowed}" in CSS
    assert ".mm .rmenu button.mi[aria-disabled=true]:is(:hover,:active){background:none}" in CSS


def test_hostile_group_name_stays_text():
    """따옴표·꺾쇠·& 가 든 이름도 속성과 글에서 그대로 글이다 — 태그가 서지 않고 뿌리 JSON 도 되읽힌다."""
    bad = 'A"<b>&\''
    ui.set_tools((("+1", ("/docs",)), ("/infra", ())), (), {"+1": bad, "/infra": "x" + bad}, ())
    html = _page()
    box = _boxes(html)["+1"]
    esc = ui.esc(bad)
    assert "<b>&" not in _rest(html).split("<template")[0] and "<b>&" not in _root(html)
    assert f'<span class="t">{esc}</span>' in box and f'data-gl="{esc}"' in box and f'aria-label="{esc} 묶음"' in box
    assert _json(html, "data-gnames") == {"+1": bad, "/infra": "x" + bad}
    # 화면 스크립트도 이름을 글로만 넣는다 — 상자는 틀을 복제하고 이름은 textContent·setAttribute 로 쓴다
    js = open(os.path.join(ROOT, "web", "mymenu.js"), encoding="utf-8").read()
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", js)


def test_css_head_name_and_menu_use_pointer_sizes_not_width():
    assert re.search(r"@media \(pointer:coarse\)\{\.mm\{--mm-row:48px", CSS)
    # 폭 갈래에는 누르는 크기(44·48)를 두지 않는다
    narrow = CSS[CSS.index("@media (max-width:599px)"):CSS.index("@media (prefers-reduced-motion")]
    assert "min-height:44px" not in narrow and "min-height:48px" not in narrow


# ── 저장한 뒤에 생긴 묶음 이름 겹침(수정 파도 4) ────────────────────────────────

def _gbands(html):
    return [m for m in re.findall(r'<p class="mm-warn"[^>]*data-gclash="[^"]*"[^>]*>.*?</p>', html)]


def test_stored_overlap_of_group_and_screen_name_shows_a_band_and_marks_the_head():
    """저장 뒤에 화면(「일정」)이 생겨 내 묶음 이름과 겹쳤다 — 띠 하나와 머리 표지, 저장은 막지 않는다(계획 1절)."""
    ui.set_tools((), (), {"/infra": "일정"})
    html = _page()
    bands = _gbands(html)
    assert len(bands) == 1
    assert _text(bands[0]).endswith("이름 「일정」이 묶음과 화면에 함께 있다 — 헷갈리면 한쪽 이름을 바꾼다")
    assert "mm-dup" in _head(_boxes(html)["/infra"]).split(">")[0]
    assert "mm-dup" not in _head(_boxes(html)["/issues"]).split(">")[0]
    assert "바꿔야 저장된다" not in bands[0]


def test_stored_overlap_of_two_groups_shows_one_band_with_both_heads_marked():
    ui.set_tools((), (), {"/infra": "운영", "/docs": "운영"})
    html = _page()
    bands = _gbands(html)
    assert len(bands) == 1 and _text(bands[0]).endswith("이름 「운영」이 두 묶음에 있다 — 헷갈리면 한쪽 이름을 바꾼다")
    boxes = _boxes(html)
    assert all("mm-dup" in _head(boxes[g]).split(">")[0] for g in ("/infra", "/docs"))


def test_no_group_band_for_factory_names_or_no_overlap():
    ui.set_tools((), (), {"/infra": "운영"})
    assert _gbands(_page()) == []
    ui.set_tools((), ())
    html = _page()
    assert _gbands(html) == [] and "mm-dup" not in _rest(html).replace("mm-row", "")
