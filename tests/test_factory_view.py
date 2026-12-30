"""설정 화면의 공장값 몫(이슈 #20509 작업 5, 시안 `specs/2026-12-21-20509-factory-values-mockups/decisions.md` 2~4절·15절) — 칸의 공장값 줄,
⋯ 의 공장값 구획, 「공장값 바꾸기」 카드, `POST /settings/factory`."""
import html as _html
import json
import re

import pytest

import console
import defaults
import factory_basket as fb
import factory_view as fv
import findlist
import icon_scan
import pace
import plugin_registry
import settings_page
import team_fixture
import teamset
import teamset_notes
import teamset_view
import tracker
import ui
import updateinfo
from helpers import LiveConsole

TOKEN = "TOK"
EFFORT, SIZE, CTX, CHECK, WINDOW = "launch.effort", "issue.size", "launch.ctx_max", "update.auto_check", "desk.window"
REACH_T, REACH_F = "팀에 이어진 관제소 · 곧바로", "모든 관제소 · 다음 업데이트부터"
NULLS = {"row": None, "prev": None, "card": None, "n": None, "cell": None}


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _plain(monkeypatch):
    """발행하지 않는 관제소, 고친 메뉴 이름 없음, 캐시 데우기는 적기만 한다."""
    monkeypatch.setattr(ui, "_NAMES", {})
    monkeypatch.setattr(ui, "_TOOLS", ((), frozenset(), {}, frozenset(), {}))
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: "")
    monkeypatch.setattr(teamset_view, "_year", lambda: "2026")


@pytest.fixture
def warmed(monkeypatch):
    out = []
    monkeypatch.setattr(teamset, "warm", lambda conn=None, *, find=False: out.append(find))
    return out


@pytest.fixture
def pub(monkeypatch, tmp_path):
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: str(tmp_path))
    return tmp_path


@pytest.fixture
def team(conn, monkeypatch):
    def make(admin=False):
        team_fixture.joined(conn, login="me")
        monkeypatch.setattr(teamset, "can_set", lambda c: admin)
        return conn
    return make


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def _copy(conn, key, value, mode="default"):
    tracker.setting_set(conn, defaults.TEAM_PREFIX + key,
                        json.dumps({"value": value, "mode": mode, "by": "minsu", "at": "2026-12-18T10:05:00", "seq": 1}))


def _name(monkeypatch, path, name):
    monkeypatch.setattr(ui, "_NAMES", {path: name})


def _secret(monkeypatch):
    """비밀값 칸 하나를 더한다(핵심 표에는 없다)."""
    monkeypatch.setattr(defaults, "SPECS", defaults.SPECS)
    monkeypatch.setattr(defaults, "_BY_KEY", dict(defaults._BY_KEY))
    monkeypatch.setattr(defaults, "GROUPS", defaults.GROUPS)
    defaults.add_specs([(defaults.Spec("zz.hook", "ui", "비밀 주소", "", "secret", (), "", re.compile(r".*"), "team", False), None)])
    return "zz.hook"


def _page(**kw):
    return settings_page.render_page(TOKEN, **kw)


def _block(html, start):
    """`start` 자리의 여는 `div` 부터 짝이 맞는 닫는 `div` 까지."""
    depth = 0
    for t in re.finditer(r"<(/?)div\b", html[start:]):
        depth += -1 if t.group(1) else 1
        if not depth:
            return html[start:start + t.end() + 1]
    raise AssertionError("안 닫혔다")


def _row(html, key):
    m = re.search(r'<div class="field set-row[^>]*data-at="%s"' % re.escape(key), html)
    assert m, f"칸 줄이 없다: {key}"
    return _block(html, m.start())


def _card(html):
    i = html.find('<div class="card" id="sec-factory"')
    return "" if i < 0 else _block(html, i)


def _text(html):
    html = re.sub(r'<span class="msr[^"]*"[^>]*>[^<]*</span>', "", html)
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _line(row):
    """공장값 줄 — `(글, 단추 동작들)`. 줄이 없으면 None."""
    m = re.search(r'<(p|div) class="meta set-fac[^"]*">.*?</\1>', row, re.S)
    return None if not m else (_text(m.group(0)), re.findall(r'data-fa="(\w+)"', m.group(0)))


def _menu(row):
    m = re.search(r'<details class="rowmenu set-tm".*?</details>', row, re.S)
    return m.group(0) if m else ""


def _sec(menu):
    i = menu.find('<div class="fac-mi"')
    return "" if i < 0 else _block(menu, i)


def _noscript(html):
    return re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)


def _iid(conn, state="open"):
    iid = tracker.create(conn, "공장값", size="S")
    if state == "done":
        conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
        conn.commit()
    return iid


def _file(conn, key, state="open"):
    """칸 하나를 담아 올린 벌로 만든다."""
    item = fb.put(conn, "spec", key)
    iid = _iid(conn, state)
    fb.file(conn, iid, [["spec", key, item["new"]]])
    return iid


# ── 1. 공장값 줄 ──────────────────────────────────────────────────────

def test_line_own_value_offers_follow_on_any_console(conn):
    assert _line(_row(_page(), EFFORT)) is None
    defaults.put(conn, EFFORT, "high")
    row = _row(_page(), EFFORT)
    assert _line(row) == ("공장값 effort 기본 공장값 따르기", ["follow"])
    assert '<div class="meta set-fac">' in row and '<span class="fac-t">공장값 effort 기본</span>' in row
    assert '<button type="button" class="tm-x" data-fa="follow" data-own="high">공장값 따르기</button>' in row


def test_line_without_a_button_is_the_old_paragraph(team):
    c = team()
    _copy(c, EFFORT, "low")                          # 팀 기본값을 쓴다
    old = '<p class="meta set-fac">공장값 effort 기본</p>'
    assert old in _row(_page(), EFFORT)
    defaults.put(c, EFFORT, "high")                  # 팀 기본값이 있고 내 값이 이긴다
    assert old in _row(_page(), EFFORT)
    _copy(c, EFFORT, "low", "lock")
    assert old in _row(_page(), EFFORT)
    assert "data-fa=" not in _noscript(_page())


def test_line_of_the_field_without_factory_data_is_unchanged(conn):
    s = defaults.spec(EFFORT)
    html = settings_page._field(s, "high")
    assert '<p class="meta set-fac">공장값 effort 기본</p>' in html and "data-fa" not in html


def test_line_followed_wins_over_everything(conn, pub):
    defaults.put(conn, EFFORT, "high")
    fb.put(conn, "spec", EFFORT)
    row = settings_page.row_html(conn, EFFORT, followed=True)
    assert _line(row) == ("공장값을 따른다 되돌리기", ["unfollow"])
    assert '<div class="meta set-fac done">' in row and 'role="status"' in row and "check_circle" in row


def test_line_basket_and_filed(conn, pub):
    defaults.put(conn, EFFORT, "high")
    fb.put(conn, "spec", EFFORT)
    assert _line(_row(_page(), EFFORT)) == ("공장값 effort 기본 · 담았다 담기 취소", ["cancel"])
    defaults.put(conn, EFFORT, "medium")
    assert _line(_row(_page(), EFFORT)) == ("공장값 effort 기본 · 「effort high」를 담았다 담기 취소", ["cancel"])
    defaults.put(conn, EFFORT, "-")                  # 지금 값이 공장값이어도 담은 것은 말한다
    row = _row(_page(), EFFORT)
    assert _line(row) == ("공장값 effort 기본 · 「effort high」를 담았다 담기 취소", ["cancel"]) and " data-fd" not in row
    iid = _iid(conn)
    fb.file(conn, iid, [["spec", EFFORT, "high"]])
    row = _row(_page(), EFFORT)
    assert _line(row) == (f"공장값 effort 기본 · 이슈로 올렸다 #{iid}", [])
    assert f'<a href="/issues/{iid}">#{iid}</a>' in row


def test_basket_is_not_shown_on_a_console_that_does_not_publish(conn, pub, monkeypatch):
    defaults.put(conn, EFFORT, "high")
    fb.put(conn, "spec", EFFORT)
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: "")
    assert _line(_row(_page(), EFFORT)) == ("공장값 effort 기본 공장값 따르기", ["follow"])


def test_secret_cell_has_no_line_and_no_menu(conn, pub, monkeypatch):
    key = _secret(monkeypatch)
    defaults.put(conn, key, "https://hooks.example/T0SECRETVALUE")
    row = settings_page.row_html(conn, key)
    assert _line(row) is None and _menu(row) == ""
    ctx = fv.context(conn)
    s = defaults.spec(key)
    assert fv.line(ctx, s, "") == "" and fv.line(ctx, s, "", followed=True) == ""
    assert fv.section(ctx, conn, "spec", key, force=True) == ""


def test_texts_are_escaped(conn, pub):
    key = "resv.default_time"
    s = defaults.spec(key)
    tracker.setting_set(conn, fb.BASKET_KEY, '[{"kind":"spec","key":"%s","old":"08:00","new":"<b>x</b>","at":""}]' % key)
    ctx = fv.context(conn)
    assert "<b>x" not in fv.line(ctx, s, "") and "&lt;b&gt;x" in fv.line(ctx, s, "")
    assert "<b>x" not in fv.card(ctx, conn, 0) and "&lt;b&gt;x" in fv.card(ctx, conn, 0)


# ── 2. ⋯ 메뉴 ─────────────────────────────────────────────────────────

def _menus(html):
    return [m for m in re.findall(r'<details class="rowmenu set-tm".*?</details>', _noscript(html), re.S)]


def test_menu_admin_and_publisher_has_both_sections_everywhere(team, pub):
    c = team(admin=True)
    defaults.put(c, EFFORT, "high")
    html = _page()
    rows = len(re.findall(r'<div class="field set-row[^>]* data-fk="', html))
    # 팀이 못 내려 주는 칸에는 ⋯ 가 없다(`defaults.per_console`). 플러그인의 칸(`meetings.me`)은 켠 때만 선다
    local = [k for k in re.findall(r'<div class="field set-row[^>]*data-at="([^"]+)"', html)
             if k == "copy.pc" or k in defaults.LOCAL_ONLY]
    assert {"copy.pc", "app.files_scope"} <= set(local)
    assert len(_menus(html)) == rows - len(local) > 100
    assert all("<summary" not in _row(html, k) for k in local)
    menu = _menu(_row(html, EFFORT))
    assert 'aria-label="effort — 팀에 걸기 · 공장값으로 담기 메뉴"' in menu
    assert ui.tip("팀에 걸기 · 공장값으로 담기") in menu
    assert _text(menu) == (f"effort {REACH_T} 팀에 걸기 {REACH_F} 공장값으로 담기 「effort 기본」을 「effort high」로")
    assert menu.index(REACH_T) < menu.index('data-ts="set"') < menu.index("<hr>") < menu.index(REACH_F)
    same = _menu(_row(html, SIZE))                   # 공장값과 같은 칸에도 구획이 선다
    assert "지금 값이 공장값과 같다" in same and 'aria-disabled="true"' in same and "data-lock" not in same


def test_menu_publisher_without_a_team_only_on_changed_or_kept_cells(conn, pub):
    assert _menus(_page()) == []
    defaults.put(conn, EFFORT, "high")
    defaults.put(conn, SIZE, "S")
    fb.put(conn, "spec", SIZE)
    defaults.put(conn, SIZE, "M")                    # 담은 뒤 공장값으로 돌아갔다
    html = _page()
    assert len(_menus(html)) == 2
    menu = _menu(_row(html, EFFORT))
    assert 'aria-label="effort — 공장값으로 담기 메뉴"' in menu
    assert _text(menu) == f"effort {REACH_F} 공장값으로 담기 「effort 기본」을 「effort high」로"
    assert "data-ts=" not in menu and "<hr>" not in menu and REACH_T not in menu
    assert "지금 값이 공장값과 같다" in _menu(_row(html, SIZE))


def test_menu_admin_who_does_not_publish_is_letter_for_letter_the_team_menu(team):
    c = team(admin=True)
    _copy(c, EFFORT, "low")
    defaults.put(c, EFFORT, "high")
    html, ctx = _page(), teamset_view.context(c)
    s = defaults.spec(EFFORT)
    want = ('<details class="rowmenu set-tm" data-up><summary aria-label="effort — 팀에 걸기 메뉴"' + ui.tip("팀에 걸기") + ">"
            + ui.icon("more_horiz") + '</summary><div class="rmenu" role="menu"><p class="tm-mh"><b>effort</b><br>팀 기본값 「effort low」</p>'
            '<button type="button" class="mi" role="menuitem" data-ts="set">팀 값 바꾸기</button>'
            '<button type="button" class="mi" role="menuitem" data-ts="clear">팀에서 풀기</button></div></details>')
    assert _menu(_row(html, EFFORT)) == want == teamset_view.menu(s, teamset_view.row(ctx, EFFORT))
    assert "fac-mi" not in _noscript(html)


def test_member_and_public_install_have_no_menu(team, conn):
    defaults.put(conn, EFFORT, "high")
    assert _menus(_page()) == []
    team()
    assert _menus(_page()) == []


def test_section_hooks_and_states(conn, pub):
    defaults.put(conn, EFFORT, "high")
    sec = _sec(_menu(_row(_page(), EFFORT)))
    assert sec.startswith('<div class="fac-mi" data-kind="spec" data-k="launch.effort" data-cur="high">')
    assert 'data-fa="put"' in sec and "aria-disabled" not in sec
    fb.put(conn, "spec", EFFORT)
    sec = _sec(_menu(_row(_page(), EFFORT)))
    assert _text(sec) == f"{REACH_F} 담기 취소" and 'data-fa="cancel"' in sec
    defaults.put(conn, EFFORT, "medium")
    sec = _sec(_menu(_row(_page(), EFFORT)))
    assert _text(sec) == f"{REACH_F} 공장값으로 담기 담은 「effort high」를 「effort medium」으로" and 'data-cur="medium"' in sec
    fb.drop(conn, "spec", EFFORT)
    iid = _file(conn, EFFORT)
    sec = _sec(_menu(_row(_page(), EFFORT)))
    assert _text(sec).endswith(f"이슈로 올렸다 #{iid}") and 'aria-disabled="true"' in sec


def test_every_asked_cell_is_off_with_its_reason(conn, pub):
    ctx = fv.context(conn)
    assert len(teamset_notes.ASK) == 56
    for key in teamset_notes.ASK:
        sec = fv.section(ctx, conn, "spec", key, force=True)
        btn = re.search(r'<button[^>]*data-fa="put"[^>]*>', sec).group(0)
        assert 'aria-disabled="true" data-lock' in btn, key
        wid = re.search(r'aria-describedby="([^"]+)"', btn).group(1)
        why = re.search(r'<p class="mi-sub" id="%s">([^<]*)</p>' % re.escape(wid), sec)
        assert why and _html.unescape(why.group(1)) == fb.locked_why("spec", key), key


def test_section_and_mark_of_names_and_groups(conn, pub, monkeypatch):
    fac = ui.factory_name("/code")
    ctx = fv.context(conn)
    assert fv.section(ctx, conn, "name", "/code") == "" and fv.mark(ctx, conn, "name", "/code") == ""
    _name(monkeypatch, "/code", "내 코드")
    sec = fv.section(ctx, conn, "name", "/code")
    assert 'data-kind="name" data-k="/code" data-cur="내 코드"' in sec and f"「{fac}」" in sec
    fb.put(conn, "name", "/code")
    ctx = fv.context(conn)
    assert fv.mark(ctx, conn, "name", "/code") == "담았다"
    _name(monkeypatch, "/code", "코드방")
    assert fv.mark(ctx, conn, "name", "/code") == "「내 코드」를 담았다"
    iid = _iid(conn)
    fb.file(conn, iid, [["name", "/code", "내 코드"]])
    assert fv.mark(fv.context(conn), conn, "name", "/code") == f"이슈로 올렸다 #{iid}"
    assert fv.section(ctx, conn, "group", "+1", force=True) == ""           # 내가 더한 묶음에는 공장값이 없다


# ── 3. 카드 ───────────────────────────────────────────────────────────

LEAD = "올리면 이슈가 생긴다. 고쳐서 발행한 뒤 업데이트한 관제소부터 처음 값이 된다. 직접 고른 값은 안 바뀐다."


def test_card_and_its_doors_stand_only_on_a_publishing_console(conn, monkeypatch, tmp_path):
    html = _noscript(_page())
    for mark in ('id="sec-factory"', 'data-toc="sec-factory"', 'data-pact="fac"', "담은 공장값", "공장값 바꾸기", "set-tb"):
        assert mark not in html, mark
    src = findlist.SOURCES["settings"]
    before = src.version(conn)
    assert "sec-factory" not in {e.at for e in src.items(conn)}
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: str(tmp_path))
    html = _noscript(_page())
    assert html.index('id="sec-menu"') < html.index('id="sec-factory"') < html.index('id="sec-links"')
    assert 'data-toc="sec-factory"' in html and '<button type="button" data-pact="fac" hidden></button>' in html
    assert "sec-factory" in {e.at for e in src.items(conn)} and src.version(conn) != before


def test_empty_card_counts_the_same_cells_as_the_filter_menu(conn, pub):
    defaults.put(conn, EFFORT, "high")
    defaults.put(conn, SIZE, "S")
    defaults.put(conn, WINDOW, "single")
    defaults.put(conn, CHECK, "0")
    html = _page()
    card = _card(html)
    assert _text(card) == "공장값 바꾸기 담은 공장값이 없다 공장값과 다른 칸 4개 보기"
    assert '<button type="button" class="btn ghost" data-fa="diff">' in card and "data-fkeep" in card
    assert LEAD not in card and "<table" not in card and 'data-item data-fn=' in card and "set-hn" in card
    assert len(re.findall(r"\sdata-fd[\s>]", html)) == 4
    assert re.search(r"공장값과 다름.{0,200}?4", _text(_noscript(html)))


def test_card_rows_and_file_button(conn, pub, monkeypatch):
    defaults.put(conn, EFFORT, "high")
    fb.put(conn, "spec", EFFORT)
    _name(monkeypatch, "/code", "내 코드")
    fb.put(conn, "name", "/code")
    card = _card(_page())
    assert _text(card) == (f"공장값 바꾸기 {LEAD} 칸 지금 공장값 새 공장값 하는 일 "
                           "세션 발사 기본값 · effort effort 기본 effort high 담기 취소 "
                           f"메뉴 이름 · {ui.factory_name('/code')} {ui.factory_name('/code')} 내 코드 담기 취소 이슈로 올리기 2건")
    assert 'href="/settings?at=launch.effort"' in card and 'href="/settings/menu"' in card
    assert '<tr data-kind="spec" data-k="launch.effort">' in card and card.count('data-fa="cancel"') == 2
    assert '<button type="button" class="btn ghost" data-fa="file">' in card


def test_card_rows_that_changed_after_keeping(conn, pub, monkeypatch):
    defaults.put(conn, EFFORT, "high")
    fb.put(conn, "spec", EFFORT)
    defaults.put(conn, EFFORT, "medium")
    card = _card(_page())
    assert "지금 값은 「effort medium」" in card and "warning_amber" in card
    why = re.search(r'<tr class="why" data-kind="spec" data-k="launch.effort">.*?</tr>', card, re.S).group(0)
    assert '<button type="button" class="tm-x" data-fa="put">지금 값으로 바꾸기</button>' in why
    monkeypatch.setattr(defaults, "_BY_KEY", dict(defaults._BY_KEY, **{EFFORT: defaults.spec(EFFORT)._replace(default="high")}))
    card = fv.card(fv.context(conn), conn, 0)
    assert "이미 공장값이다 · 안 올린다" in card and "report_problem" in card and "off" in card
    assert "올릴 것이 없다</button>" in card and re.search(r'data-fa="file"[^>]* disabled', card)


def test_card_row_of_a_cell_that_is_gone(conn, pub):
    tracker.setting_set(conn, fb.BASKET_KEY, '[{"kind":"spec","key":"no.such","old":"1","new":"2","at":""}]')
    card = _card(_page())
    assert "이 칸은 없어졌다 · 안 올린다" in card and "?at=no.such" not in card and 'data-fa="cancel"' in card
    code, out = fv.handle(_f(act="cancel", kind="spec", key="no.such"))
    assert code == 200 and out["ok"] and out["row"] is None and "담은 공장값이 없다" in out["card"]


def test_card_filed_and_closed_batches(conn, pub):
    defaults.put(conn, EFFORT, "high")
    iid = _file(conn, EFFORT)
    tracker.setting_set(conn, fb.FILED_KEY, json.dumps([dict(fb.load_filed(conn)[0], at="2026-12-21T23:40:00")]))
    card = _card(_page())
    assert f"이슈로 올렸다 #{iid} · 1건 · 12-21 23:40 · 아직 공장값이 아니다" in _text(card).replace("# ", "#")
    assert f'<a href="/issues/{iid}">#{iid}</a>' in card and 'data-fa="forget"' not in card and "담은 공장값이 없다" in card
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    card = _card(_page())
    assert f"이슈가 닫혔다 #{iid} · 아직 공장값이 아니다 지우기" in _text(card)
    assert f'data-iid="{iid}"' in card and 'data-fa="forget"' in card


def test_card_without_the_publish_folder_still_keeps_and_files(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: str(tmp_path / "없음"))
    defaults.put(conn, EFFORT, "high")
    fb.put(conn, "spec", EFFORT)
    card = _card(_page())
    assert _text(card).startswith("공장값 바꾸기 발행 자리가 없다 — site.toml [publish] repo_dir")
    assert "warning_amber" in card and "이슈로 올리기 1건" in card


def test_toc_count_and_phone_act(conn, pub):
    html = _noscript(_page())
    link = re.search(r'<a href="#sec-factory"[^>]*>.*?</a>', html, re.S).group(0)
    assert re.search(r'<span class="set-tb num" hidden>', link) and link.count("<span") == 3
    assert "담은 공장값" in html
    defaults.put(conn, EFFORT, "high")
    fb.put(conn, "spec", EFFORT)
    html = _noscript(_page())
    link = re.search(r'<a href="#sec-factory"[^>]*>.*?</a>', html, re.S).group(0)
    assert '<span class="set-tb num">1</span>' in link and "담은 공장값 1" in html
    assert fv.act(0) == ("fac", "담은 공장값", "factory", "fac") and fv.act(9)[1] == "담은 공장값 9"
    assert fv.act(10)[1] == "담은 공장값" and max(len(fv.act(n)[1]) for n in (0, 9, 10, 88)) <= ui.ACT_NAME_MAX
    assert "factory" in icon_scan._constant_icons(nav=False)


def test_assets_are_on_every_console(conn):
    html = _page()
    assert ui.FACTORY_CSS in html and html.index(ui.SETROW_JS) < html.index(ui.FACTORY_JS)


def test_issue_link_padding_beats_the_shell_rule_on_narrow_screens():
    """이슈 번호 링크의 누르는 자리(32·44px)는 여백이 만든다. 셸의 좁은 폭 규칙(`.meta a:not([class])`)이 칸의 줄에서 그 여백을 덮으면
    19x30 으로 준다 — 그래서 고르개의 클래스·속성 수가 셸 것보다 많아야 한다(태그는 둘 다 `a` 하나)."""
    weight = lambda sel: len(re.findall(r"\.[\w-]+|\[", re.sub(r":is\(([^,)]*)[^)]*\)", r"\1", sel)))
    shell = ".meta a:not([class])"
    assert re.search(r"^\s*" + re.escape(shell) + r",[^{]*\{[^}]*padding:", ui.CSS, re.M)      # 셸 규칙이 사라지면 이 시험도 걷는다
    both, line = ":is(.meta.set-fac,.fc-p.fc-filed) a:not([class])", ".meta.set-fac a:not([class])"
    assert min(weight(both), weight(line)) > weight(shell)
    base, coarse = ui.FACTORY_CSS.split("@media (pointer:coarse){")
    for css in (base, coarse):
        for sel in (both, line):
            assert re.search(r"^\s*" + re.escape(sel) + r"\{[^}]*padding", css, re.M), sel
    assert re.search(re.escape(both) + r"\{[^}]*position:relative", base)      # 뒤에 오는 글이 넓힌 자리를 덮지 않는다
    assert ".fc-filed+.fc-filed:not(.shut){padding-top:16px}" in coarse        # 이어진 올린 줄의 44px 자리끼리 안 겹친다


# ── 4. POST /settings/factory ─────────────────────────────────────────

def test_follow_then_unfollow_restores_value_and_mark(conn, warmed):
    defaults.put(conn, EFFORT, "high")
    code, out = fv.handle(_f(act="follow", key=EFFORT))
    assert code == 200 and out["ok"] and out["prev"] == {"value": "high"} and out["card"] is None and out["n"] is None
    assert set(out) == {"ok", "msg", "row", "prev", "card", "n", "cell"}
    assert _line(out["row"]) == ("공장값을 따른다 되돌리기", ["unfollow"])
    assert defaults.resolve(conn, EFFORT).own is None
    assert tracker.setting_get(conn, defaults.OWN_PREFIX + EFFORT, "") == ""
    code, out = fv.handle(_f(act="unfollow", key=EFFORT, value="high"))
    assert code == 200 and out["ok"] and out["row"] == settings_page.row_html(conn, EFFORT) == _row(_page(), EFFORT)
    r = defaults.resolve(conn, EFFORT)
    assert (r.src, r.own) == ("own", "high") and tracker.setting_get(conn, defaults.OWN_PREFIX + EFFORT, "") == "1"
    assert warmed == [False, False]


def test_unfollow_gives_back_empty_text_and_switches(conn, warmed):
    defaults.put(conn, "steward.focus", "")          # 빈 글도 고른 값이다(공장값과 같아도 표지가 있다)
    assert fv.handle(_f(act="follow", key="steward.focus"))[1]["prev"] == {"value": ""}
    assert fv.handle(_f(act="unfollow", key="steward.focus", value=""))[1]["ok"]
    assert defaults.resolve(conn, "steward.focus").own == ""
    defaults.put(conn, CHECK, "0")
    prev = fv.handle(_f(act="follow", key=CHECK))[1]["prev"]
    assert prev == {"value": "0"} and fv.handle(_f(act="unfollow", key=CHECK, **prev))[1]["ok"]
    assert defaults.get(conn, CHECK) is False


def test_follow_with_nothing_of_mine_changes_nothing(conn, warmed):
    before = [tuple(r) for r in conn.execute("SELECT * FROM setting ORDER BY key")]
    code, out = fv.handle(_f(act="follow", key=EFFORT))
    assert code == 200 and out["ok"] and out["prev"] is None and _line(out["row"]) is None
    assert [tuple(r) for r in conn.execute("SELECT * FROM setting ORDER BY key")] == before


def test_follow_button_carries_the_stored_value(conn):
    """화면이 누른 순간의 값을 쥐는 자리 — 따옴표까지 저장한 글 그대로다."""
    text = 'a "b" <c> &amp; 끝'
    defaults.put(conn, "steward.focus", text)
    own = re.search(r'data-fa="follow" data-own="([^"]*)"', _row(_page(), "steward.focus")).group(1)
    assert _html.unescape(own) == text


def test_follow_sent_again_gives_the_undo_back(conn, warmed):
    """첫 답이 끊겼다 — 서버는 이미 지웠으니, 화면이 쥔 값으로 되돌리기를 다시 세운다."""
    text = "길게 적은 글 " * 40
    defaults.put(conn, "steward.focus", text)
    first, again = (fv.handle(_f(act="follow", key="steward.focus", value=text)) for _ in range(2))
    assert again == first and again[1]["prev"] == {"value": text} and _line(again[1]["row"])[1] == ["unfollow"]
    assert defaults.resolve(conn, "steward.focus").own is None
    assert fv.handle(_f(act="unfollow", key="steward.focus", **again[1]["prev"]))[1]["ok"]
    assert defaults.resolve(conn, "steward.focus").own == text


def test_follow_sent_again_with_a_value_the_cell_cannot_hold_has_no_undo(conn, warmed):
    code, out = fv.handle(_f(act="follow", key=EFFORT, value="없는 값"))
    assert code == 200 and out["ok"] and out["prev"] is None and _line(out["row"]) is None


def test_a_newer_value_wins_over_follow_and_unfollow(conn, warmed):
    """그새 다른 창에서 새 값을 저장했다 — 지우지도 덮지도 않고 그 값이 선 줄을 준다."""
    defaults.put(conn, EFFORT, "low")
    for do in ("follow", "unfollow"):
        code, out = fv.handle(_f(act=do, key=EFFORT, value="high"))
        assert code == 409 and out["msg"] == "그새 내 값이 바뀌었다" and out["prev"] is None
        assert out["row"] == settings_page.row_html(conn, EFFORT) and defaults.resolve(conn, EFFORT).own == "low"
    assert warmed == []
    assert fv.handle(_f(act="unfollow", key=EFFORT, value="low"))[1]["ok"]          # 끊긴 되돌리기를 다시 보냈다


def test_follow_refuses_when_a_team_value_arrived(team, warmed):
    c = team()
    defaults.put(c, EFFORT, "high")
    for mode, msg in (("default", "팀 기본값"), ("lock", teamset_view.LOCKED)):
        _copy(c, EFFORT, "low", mode)
        code, out = fv.handle(_f(act="follow", key=EFFORT))
        assert code == 409 and not out["ok"] and msg in out["msg"] and out["prev"] is None
        assert out["row"] == settings_page.row_html(c, EFFORT)
        assert defaults.resolve(c, EFFORT).own == "high"
    code, out = fv.handle(_f(act="unfollow", key=EFFORT, value="medium"))
    assert code == 409 and out["msg"] == teamset_view.LOCKED and defaults.resolve(c, EFFORT).own == "high"
    assert warmed == []


def test_follow_on_the_pace_leaves_a_hand_line(conn, warmed, monkeypatch):
    seen = []
    monkeypatch.setattr(pace, "note_hand", lambda conn, old, new, **kw: seen.append((old, new, kw["why"])))
    defaults.put(conn, "launch.pace", "high")
    fac = defaults.spec("launch.pace").default
    assert fv.handle(_f(act="follow", key="launch.pace"))[0] == 200
    assert fv.handle(_f(act="unfollow", key="launch.pace", value="high"))[0] == 200
    assert seen == [("high", fac, pace.SETTINGS_WHY), (fac, "high", pace.SETTINGS_WHY)]


def test_view_cells_leave_a_time_when_followed(conn, warmed):
    defaults.put(conn, "view.theme", "dark")
    before = conn.execute("SELECT MAX(updated) FROM setting").fetchone()[0]
    assert fv.handle(_f(act="follow", key="view.theme"))[0] == 200
    assert conn.execute("SELECT MAX(updated) FROM setting").fetchone()[0] > before


def test_see_draws_the_row_as_the_page_does(conn, pub, warmed):
    defaults.put(conn, EFFORT, "high")
    fb.put(conn, "spec", EFFORT)
    before = [tuple(r) for r in conn.execute("SELECT * FROM setting ORDER BY key")]
    page = _page()
    for key in (EFFORT, SIZE, CTX, WINDOW, "launch.pace", "search.find.keys"):
        code, out = fv.handle(_f(act="see", key=key))
        assert code == 200 and out["row"] == _row(page, key), key
    assert out["card"] == _card(page) and out["n"] == 1 and out["prev"] is None and warmed == []
    assert [tuple(r) for r in conn.execute("SELECT * FROM setting ORDER BY key")] == before


def test_see_draws_the_admin_row_as_the_page_does(team, pub):
    c = team(admin=True)
    defaults.put(c, EFFORT, "high")
    page = _page()
    for key in (EFFORT, SIZE, "merge.auto"):
        assert fv.handle(_f(act="see", key=key))[1]["row"] == _row(page, key)


def test_put_and_cancel(conn, pub, warmed):
    defaults.put(conn, EFFORT, "high")
    code, out = fv.handle(_f(act="put", kind="spec", key=EFFORT))
    assert code == 200 and out["ok"] and out["n"] == 1 and out["cell"] is None
    assert "· 담았다" in out["row"] and "이슈로 올리기 1건" in out["card"] and fb.load(conn)[0]["new"] == "high"
    code, out = fv.handle(_f(act="cancel", kind="spec", key=EFFORT))
    assert code == 200 and out["ok"] and out["n"] == 0 and fb.load(conn) == [] and "공장값과 다른 칸 1개 보기" in out["card"]
    assert fv.handle(_f(act="cancel", kind="spec", key=EFFORT))[1]["ok"]          # 다른 창에서 이미 거뒀다
    assert warmed == []


def test_put_a_menu_name_answers_with_the_cell(conn, pub, monkeypatch):
    _name(monkeypatch, "/code", "<코드>")
    code, out = fv.handle(_f(act="put", kind="name", key="/code"))
    assert code == 200 and out["row"] is None and out["cell"]["fb"] == "담았다"
    assert 'data-fa="cancel"' in out["cell"]["mi"] and "<코드>" not in out["cell"]["mi"] + out["card"]
    code, out = fv.handle(_f(act="cancel", kind="name", key="/code"))
    assert code == 200 and out["cell"]["fb"] == "" and 'data-fa="put"' in out["cell"]["mi"]


def test_put_a_name_this_tab_has_not_seen_is_refused(conn, pub, monkeypatch):
    """다른 창에서 이름을 또 바꿨다 — 이 창이 보여 준 이름이 아니면 담지 않는다."""
    _name(monkeypatch, "/code", "둘째")
    code, out = fv.handle(_f(act="put", kind="name", key="/code", seen="첫째"))
    assert code == 409 and out == fv.refused("그새 다른 창에서 이름을 바꿨다. 화면을 새로 열고 담는다") and fb.load(conn) == []
    assert fv.handle(_f(act="put", kind="name", key="/code", seen="둘째"))[1]["ok"] and fb.load(conn)[0]["new"] == "둘째"


def test_put_refuses_with_the_reason(conn, pub, monkeypatch):
    defaults.put(conn, "merge.auto", "1")
    code, out = fv.handle(_f(act="put", kind="spec", key="merge.auto"))
    assert code == 409 and out["msg"] == fb.locked_why("spec", "merge.auto") and out["row"] and out["card"] and fb.load(conn) == []
    code, out = fv.handle(_f(act="put", kind="spec", key=SIZE))
    assert code == 409 and out["msg"] == fb.SAME


def test_unknown_things_are_refused(conn, pub):
    bad = [_f(act="nope", key=EFFORT), _f(act="follow", key="no.such"), _f(act="see"), {}, _f(act="put", kind="x", key=EFFORT),
           _f(act="put", key=EFFORT), _f(act="put", kind="spec", key="no.such"), _f(act="put", kind="name", key="/no-such"),
           _f(act="cancel", kind="spec", key="no.such"), _f(act="unfollow", key=EFFORT), _f(act="unfollow", key=EFFORT, value="없는 값"),
           _f(act="unfollow", key=CHECK, value="x"), _f(act="forget"), _f(act="forget", iid="x"), _f(act="forget", iid="9" * 40)]
    for form in bad:
        code, out = fv.handle(form)
        assert code == 400 and out["ok"] is False and out["msg"] and {k: out[k] for k in NULLS} == NULLS, form


def test_only_a_publishing_console_keeps_files_and_forgets(conn, monkeypatch, tmp_path):
    defaults.put(conn, EFFORT, "high")
    iid = _iid(conn, "done")
    tracker.setting_set(conn, fb.FILED_KEY, json.dumps([{"iid": iid, "at": "", "items": [{"kind": "spec", "key": SIZE, "old": "M", "new": "S"}]}]))
    before = [tuple(r) for r in conn.execute("SELECT * FROM setting ORDER BY key")]
    for form in (_f(act="put", kind="spec", key=EFFORT), _f(act="cancel", kind="spec", key=EFFORT), _f(act="forget", iid=str(iid)), _f(act="card")):
        code, out = fv.handle(form)
        assert code == 400 and not out["ok"] and {k: out[k] for k in NULLS} == NULLS
    assert [tuple(r) for r in conn.execute("SELECT * FROM setting ORDER BY key")] == before


def test_forget_only_a_closed_batch(conn, pub):
    defaults.put(conn, EFFORT, "high")
    iid = _file(conn, EFFORT)
    code, out = fv.handle(_f(act="forget", iid=str(iid)))
    assert code == 409 and fb.load_filed(conn) and out["msg"]
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    code, out = fv.handle(_f(act="forget", iid=str(iid)))
    assert code == 200 and out["ok"] and fb.load_filed(conn) == [] and "닫혔다" not in out["card"] and out["row"] is None
    assert fv.handle(_f(act="card"))[1]["card"] == out["card"] == _card(_page())


def test_secret_never_leaves(conn, pub, monkeypatch, warmed):
    key, value = _secret(monkeypatch), "https://hooks.example/T0SECRETVALUE"
    defaults.put(conn, key, value)
    for act in ("follow", "see", "put", "cancel", "unfollow"):
        code, out = fv.handle(_f(act=act, kind="spec", key=key, value="other"))
        assert code in (400, 409) and not out["ok"] and out["row"] is None
        assert "SECRET" not in json.dumps(out) and value[-4:] not in json.dumps(out)
    assert defaults.resolve(conn, key).own == value and warmed == []
    tracker.setting_set(conn, fb.BASKET_KEY, json.dumps([{"kind": "spec", "key": key, "old": "", "new": value, "at": ""}]))
    assert "SECRET" not in _card(_page()) and "안 올린다" in _card(_page())


def test_db_error_is_503(conn, monkeypatch):
    import sqlite3

    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(defaults, "follow_team", boom)
    defaults.put(conn, EFFORT, "high")
    code, out = fv.handle(_f(act="follow", key=EFFORT))
    assert code == 503 and not out["ok"] and {k: out[k] for k in NULLS} == NULLS


def test_route_checks_the_token(conn, monkeypatch, warmed):
    r = console.POST_ROUTES.resolve("POST", fv.PATH)
    assert r is not None and r.auth == "field" and r.body == "form" and r.resp == "json"
    assert console.GET_ROUTES.resolve("GET", fv.PATH) is None
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    defaults.put(conn, EFFORT, "high")
    with LiveConsole() as live:
        for kw in ({}, {"token": "wrong"}):
            code, _loc, body = live.post(fv.PATH, {"act": "follow", "key": EFFORT}, **kw)
            out = json.loads(body)
            assert code == 403 and out["ok"] is False and {k: out[k] for k in NULLS} == NULLS
        assert defaults.resolve(conn, EFFORT).own == "high"
        code, _loc, body = live.post(fv.PATH, {"act": "follow", "key": EFFORT}, token=TOKEN)
        assert code == 200 and json.loads(body)["prev"] == {"value": "high"}
    assert defaults.resolve(conn, EFFORT).own is None
