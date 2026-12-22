"""고치기 화면의 팀 몫(이슈 #20622 작업 4) — 이름 곁 표지, ⋯ 의 이름·팀 구획, 겹침 띠, 화면 스크립트가 읽는 속성.

글과 자리의 정본은 시안 `specs/2026-12-22-team-menu-names-20622-mockups/decisions.md` 2·3·6절이다."""
import html as H
import json
import re
import sqlite3

import pytest

import console  # noqa: F401 — 플러그인 메뉴까지 실린 모집단으로 잰다
import factory_basket
import menu_days
import mymenu
import mymenu_page
import people
import team_fixture
import teamjobs
import teamnames
import teamnames_view
import teamset
import teamset_view
import tracker
import ui
import updateinfo

MINE = ["/issues", "/decisions", "/merge", "/batch", "/plan"]
BY = "팀 관리자 team-admin · 12-22 10:05"
TEAM_WORDS = ("data-team", "data-own", "data-tn", "data-tmode", "data-tby", "data-tk", "data-tclash", "data-ts=", "mm-tm ", "tm-mi",
              "tm-mh", "tname", "mm-ofac", "mm-otab", teamset_view.REACH, "내 관제소 · 저장하면", "팀이 잠갔다")


@pytest.fixture
def conn(monkeypatch):
    for n in ("_MINE", "_HOME", "_TOOLS", "_NAMES", "_TABS", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, n, getattr(ui, n))
    monkeypatch.setattr(ui, "TAB_LABELS", {})
    for n, v in (("_PREV", None), ("_PREV_HOME", ""), ("_PREV_TOOLS", mymenu.KEEP), ("_PREV_NAMES", mymenu.KEEP),
                 ("_TEAM", {"name": {}, "group": {}})):
        monkeypatch.setattr(mymenu, n, v)
    monkeypatch.setattr(teamset_view, "_year", lambda: "2026")
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: "")
    monkeypatch.setattr(menu_days, "state", lambda log_path, today=None: {
        "state": "ok", "days": {}, "lo": "2026-10-29", "hi": "2026-11-27", "at": "2026-11-28 09:32", "err": None})
    teamset._LAST_PRINT[0] = None
    c = tracker.connect()
    yield c
    c.close()
    teamset._LAST_PRINT[0] = None


@pytest.fixture
def member(conn):
    return team_fixture.joined(conn)


@pytest.fixture
def admin(member, monkeypatch):
    teamset._set_api(member, "ok")
    member.commit()
    monkeypatch.setattr(teamjobs, "i_am_admin", lambda c: True)
    assert teamset.can_set(member)
    return member


def _team(conn, kind, ident, value, mode="default"):
    tracker.setting_set(conn, teamset.PREFIX + teamnames.key_of(kind, ident),
                        json.dumps({"value": value, "mode": mode, "by": "team-admin", "at": "2026-12-22T10:05:00", "seq": 1}))


def _own(conn, name=None, tab=None, groups=None, order=(), hide=(), gone=()):
    people.pref_set(conn, mymenu.NAMES_KEY, None, json.dumps({"name": name or {}, "tab": tab or {}}))
    people.pref_set(conn, mymenu.TOOLS_KEY, None, json.dumps(
        {"order": [list(x) for x in order], "hide": list(hide), "names": groups or {}, "gone": list(gone)}))


def _page(conn, mine=MINE):
    people.pref_set(conn, mymenu.KEY, None, json.dumps(list(mine)))
    assert mymenu.warm(conn)
    return mymenu_page.render_page("T", {}, "/nonexistent/ops.log")


def _row(html, p):
    return re.search(r'<li class="mm-row[^"]*" data-p="%s".*?</li>' % re.escape(p), html, re.S).group(0)


def _head(html, g):
    return re.search(r'<div class="mm-ghead[^"]*" data-g="%s".*?</details></div>' % re.escape(g), html, re.S).group(0)


def _open(part):
    return part[:part.index(">") + 1]


def _attr(part, name):
    m = re.search(r'\s%s="([^"]*)"' % re.escape(name), _open(part))
    return H.unescape(m.group(1)) if m else None


def _root(html, name):
    return _attr(html[html.index('<section class="mm"'):], name)


def _mark(part):
    """표지 `(갈래, 아이콘, 글, 풍선)` — 없으면 None."""
    m = re.search(r'<span class="mm-tm (\w+)" title="([^"]*)"><span class="msr"[^>]*>(\w+)</span><span>([^<]*)</span></span>', part)
    return m and (m.group(1), m.group(3), m.group(4), m.group(2))


def _aria(part):
    return re.search(r'class="mm-lb" data-act="g?rename"[^>]*aria-label="([^"]*)"', part).group(1)


def _btn(part, act):
    return re.search(r'<button[^>]*%s[^>]*>[^<]*</button>' % act, part)


def _shown(part, act):
    """⋯ 의 항목 — 서면 글, 숨었거나 없으면 None."""
    m = _btn(part, act)
    return None if m is None or " hidden" in m.group(0) else re.search(r">([^<]*)<", m.group(0)).group(1)


def _lays(part):
    m = re.search(r'<span class="mi-head"( hidden)?>([^<]*)</span>', part)
    return None if m.group(1) else m.group(2)


def _bands(html):
    return [(json.loads(H.unescape(m.group(1))), re.sub(r"<[^>]+>", "", re.search(r'class="txt">(.*?)</span>', m.group(2)).group(1)),
             re.search(r'<a class="mm-fix"[^>]*>([^<]*)</a>', m.group(2)).group(0))
            for m in re.finditer(r'<p class="mm-warn" role="status" data-tclash="([^"]*)">(.*?)</p>', html, re.S)]


# ── 팀 밖 ─────────────────────────────────────────────────────────────────────

def _no_style(html):
    return re.sub(r"<(style|script)\b.*?</\1>", "", html, flags=re.S)


def test_outside_a_team_the_page_has_no_team_marks(conn):
    _own(conn, {"/merge": "합치기"}, {"/issues": "일감"}, {"/infra": "운영"}, hide=["/rules"])
    body = _no_style(_page(conn))
    assert "합치기" in body and not [w for w in TEAM_WORDS if w in body]


def test_context_is_none_outside_left_or_broken(conn, monkeypatch):
    assert teamnames_view.context() is None
    team_fixture.joined(conn)
    assert teamnames_view.context()["admin"] is False
    tracker.setting_set(conn, "team.state", "left")
    assert teamnames_view.context() is None
    tracker.setting_set(conn, "team.state", "ok")

    def broken():
        raise sqlite3.OperationalError("locked")
    monkeypatch.setattr(tracker, "connect", broken)
    assert teamnames_view.context() is None


def test_standing_team_names_stay_marked_when_the_db_is_busy(member, monkeypatch):
    """못 읽었다고 표지를 걷으면 화면 스크립트가 서 있는 팀 이름을 내 이름으로 읽어 저장한다 — 관리자 몫만 빠진다."""
    _team(member, "name", "/merge", "머지")
    assert mymenu.warm(member)
    monkeypatch.setattr(tracker, "connect", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("locked")))
    assert teamnames_view.context()["admin"] is False
    r = _row(mymenu_page.render_page("T", {}, "/nonexistent/ops.log"), "/merge")
    assert _attr(r, "data-own") == "" and _attr(r, "data-tn") == "머지"


# ── 이름 곁의 표지 ────────────────────────────────────────────────────────────

def test_five_states_of_a_screen_name(member):
    for p, v, mode in (("/merge", "머지", "default"), ("/batch", "작업", "lock"), ("/decisions", "결정함", "default"), ("/plan", "일정표", "default")):
        _team(member, "name", p, v, mode)
    _own(member, {"/decisions": "정할 것", "/plan": "일정표", "/batch": "내 배치"}, {"/batch": "내것"})
    html = _page(member)
    r = _row(html, "/issues")
    assert _mark(r) is None and _attr(r, "data-own") == "" and _attr(r, "data-tn") is None and _attr(r, "data-tk") == "menu.name.issues"
    r = _row(html, "/merge")
    assert _mark(r) == ("def", "group", "팀 기본값", BY) and _attr(r, "data-label") == "머지"
    assert (_attr(r, "data-own"), _attr(r, "data-tn"), _attr(r, "data-tmode"), _attr(r, "data-tby")) == ("", "머지", "default", BY)
    assert _aria(r) == "머지, 팀 기본값, 공장 이름 머지 큐 — 이름 바꾸기"
    assert '<span class="mm-orig mm-ofac">공장 이름 머지 큐</span>' in r and r.index("mm-tm") < r.index("mm-ofac")
    r = _row(html, "/batch")
    assert _mark(r) == ("lock", "lock", "팀이 잠갔다", BY) and _attr(r, "data-label") == "작업"
    assert (_attr(r, "data-own"), _attr(r, "data-tmode"), _attr(r, "data-tab")) == ("내 배치", "lock", "내것")
    assert _aria(r) == "작업, 팀이 잠갔다, 공장 이름 배치 — 까닭 보기" and "내것」" not in r
    assert re.search(r'class="mm-lb"[^>]*aria-expanded="false"', r)
    r = _row(html, "/decisions")
    assert _mark(r) == ("own", "group", "팀 이름 결정함", BY) and "mm-ofac" not in r
    assert _aria(r) == "정할 것, 팀 이름 결정함 — 이름 바꾸기" and _attr(r, "data-own") == "정할 것"
    r = _row(html, "/plan")
    assert _mark(r) == ("own", "group", "팀 이름과 같다", BY) and _aria(r) == "일정표, 팀 이름과 같다 — 이름 바꾸기"
    assert _root(html, "data-team") == "1" and _root(html, "data-team-admin") is None


def test_factory_line_is_not_repeated_when_the_team_name_is_the_factory_name(member):
    _team(member, "name", "/merge", "머지 큐", "lock")
    r = _row(_page(member), "/merge")
    assert _mark(r)[0] == "lock" and "mm-ofac" not in r and _aria(r) == "머지 큐, 팀이 잠갔다 — 까닭 보기"


def test_tab_line_carries_its_class_beside_a_mark(member):
    _team(member, "name", "/merge", "머지")
    _own(member, tab={"/merge": "큐", "/issues": "일감"})
    html = _page(member)
    assert '<span class="mm-orig mm-otab">하단 탭 「큐」</span>' in _row(html, "/merge")
    assert '<span class="mm-orig">하단 탭 「일감」</span>' in _row(html, "/issues")      # 표지가 없는 행은 전과 같다


def test_hidden_card_rows_carry_the_mark(member):
    _team(member, "name", "/rules", "약속")
    _own(member, hide=["/rules"])
    html = _page(member)
    card = html[html.index('data-card="hidden"'):]
    assert _mark(_row(card, "/rules"))[2] == "팀 기본값"


def test_off_rows_and_new_groups_have_no_team_part(admin):
    _team(admin, "name", "/zz-off", "꺼진 화면")
    _own(admin, groups={"+1": "모음"}, order=[["+1", ["/repos"]]])
    html = _page(admin, [*MINE, "/zz-off"])
    for part in (_row(html, "/zz-off"), _head(html, "+1"), html[html.index('<template class="mm-gtpl">'):html.index("</template>")]):
        assert not [w for w in TEAM_WORDS if w in part]


def test_group_head_states(member):
    _team(member, "group", "/inbox", "받은 일")
    _team(member, "group", "/infra", "운영", "lock")
    _team(member, "group", "/docs", "서재")
    _own(member, groups={"/infra": "기계", "/docs": "자료실"})
    html = _page(member)
    h = _head(html, "/inbox")
    assert _mark(h) == ("def", "group", "팀 기본값", BY) and _attr(h, "data-tk") == "menu.group.inbox"
    assert _aria(h) == "받은 일 묶음, 팀 기본값, 공장 이름 챙기기 — 이름 바꾸기"
    assert '<span class="mm-orig mm-gtag mm-ofac">공장 이름 챙기기</span>' in h
    assert h.index("</button></span>") < h.index("mm-tm") < h.index("mm-gtag")         # 이름 단추 밖, 공장 이름 앞
    h = _head(html, "/infra")
    assert _mark(h)[:3] == ("lock", "lock", "팀이 잠갔다") and (_attr(h, "data-own"), _attr(h, "data-tn")) == ("기계", "운영")
    assert _aria(h) == "운영 묶음, 팀이 잠갔다, 공장 이름 시스템 — 까닭 보기"
    h = _head(html, "/docs")
    assert _mark(h)[2] == "팀 이름 서재" and re.search(r'mm-gtag" hidden></span>', h) and _attr(h, "data-own") == "자료실"
    h = _head(html, "/issues")
    assert _mark(h) is None and _attr(h, "data-own") == "" and _attr(h, "data-tmode") is None
    assert 'data-gl="받은 일"' in html


# ── ⋯ 메뉴 ───────────────────────────────────────────────────────────────────

def test_member_menu_has_no_team_section(member):
    _team(member, "name", "/merge", "머지")
    _team(member, "group", "/inbox", "받은 일")
    html = _no_style(_page(member))
    assert "tm-mi" not in html and teamset_view.REACH not in html and "tm-mh" not in html and "data-ts=" not in html


def test_team_name_item_stands_only_while_my_name_wins(member):
    _team(member, "name", "/merge", "머지")
    _team(member, "name", "/decisions", "결정함")
    _team(member, "name", "/plan", "일정")
    _team(member, "group", "/docs", "서재")
    _own(member, {"/decisions": "정할 것", "/plan": "내 일정"}, groups={"/docs": "자료실"})
    html = _page(member)
    r = _row(html, "/merge")
    assert _shown(r, 'data-act="tname"') is None and _shown(r, 'data-act="unname"') == "공장 이름으로" and _lays(r) == "공장 이름 머지 큐"
    r = _row(html, "/decisions")
    assert _shown(r, 'data-act="tname"') == "팀 이름으로" and _shown(r, 'data-act="unname"') == "공장 이름으로"
    assert _lays(r) == "팀 이름 결정함 · 공장 이름 결정"
    # 팀 이름이 공장 이름과 같으면 「팀 이름으로」 하나만 선다
    r = _row(html, "/plan")
    assert ui.factory_name("/plan") == "일정"
    assert _shown(r, 'data-act="tname"') == "팀 이름으로" and _shown(r, 'data-act="unname"') is None and _lays(r) == "팀 이름 일정"
    h = _head(html, "/docs")
    assert _shown(h, 'data-act="gtname"') == "팀 이름으로" and _shown(h, 'data-act="gunname"') == "공장 이름으로"
    assert _lays(h) == "팀 이름 서재 · 공장 이름 기록"


def test_choosing_the_factory_name_leaves_only_the_way_back(member):
    _team(member, "name", "/merge", "머지")
    _own(member, {"/merge": "머지 큐"})
    r = _row(_page(member), "/merge")
    assert _mark(r)[2] == "팀 이름 머지" and _shown(r, 'data-act="tname"') and _shown(r, 'data-act="unname"') is None
    assert _lays(r) == "팀 이름 머지"


def test_locked_name_turns_the_rename_item_off(member):
    _team(member, "name", "/merge", "머지", "lock")
    _team(member, "group", "/infra", "운영", "lock")
    _own(member, {"/merge": "내 머지"}, groups={"/infra": "기계"})
    html = _page(member)
    for part, pre in ((_row(html, "/merge"), ""), (_head(html, "/infra"), "g")):
        assert f'data-act="{pre}rename" aria-disabled="true">' in part and '<span class="mi-why mm-lockwhy">팀이 잠갔다</span>' in part
        assert _shown(part, f'data-act="{pre}tname"') is None and _shown(part, f'data-act="{pre}unname"') is None


def test_admin_section_for_unset_default_and_lock(admin):
    _team(admin, "name", "/merge", "머지")
    _team(admin, "name", "/batch", "작업", "lock")
    _team(admin, "group", "/inbox", "받은 일")
    _own(admin, {"/merge": "합치기"})
    html = _page(admin)
    assert _root(html, "data-team-admin") == "1"

    def sec(part):
        x = re.search(r'<hr><div class="tm-mi">(.*?)</div>', part, re.S).group(1)
        assert x.startswith(f'<p class="tm-mh">{teamset_view.REACH}</p>')
        st = re.search(r'<span class="tm-st"( hidden)?>([^<]*)</span>', x)
        return None if st.group(1) else st.group(2), _shown(x, 'data-ts="set"'), _shown(x, 'data-ts="clear"')
    r = _row(html, "/issues")
    assert sec(r) == (None, "팀에 걸기", None) and 'data-act="rename">' in r
    r = _row(html, "/merge")
    assert sec(r) == ("팀 기본값 「머지」", "팀 값 바꾸기", "팀에서 풀기")
    assert _lays(r) == "공장 이름 머지 큐"                                  # 팀 이름은 팀 구획이 말한다
    assert r.index("내 관제소 · 저장하면") < r.index('data-act="rename">이름') < r.index(teamset_view.REACH)
    assert sec(_row(html, "/batch")) == ("잠금 「작업」", "팀 값 바꾸기", "팀에서 풀기")
    h = _head(html, "/inbox")
    assert sec(h) == ("팀 기본값 「받은 일」", "팀 값 바꾸기", "팀에서 풀기")
    assert h.index('data-act="gdel"') < h.index("tm-mi") and h.index("내 관제소 · 저장하면") < h.index('data-act="grename">묶음')


def test_a_screen_with_too_long_a_key_cannot_be_set(admin, monkeypatch):
    real = teamnames.key_of
    monkeypatch.setattr(teamnames, "key_of", lambda kind, i: None if i == "/plan" else real(kind, i))
    r = _row(_page(admin), "/plan")
    assert _attr(r, "data-tk") is None and _attr(r, "data-own") == ""
    assert '<button type="button" class="mi" data-ts="set" aria-disabled="true">팀에 걸기</button>' in r
    assert '<span class="mi-why">주소가 길어 걸 수 없다</span>' in r


def test_publisher_member_gets_the_name_head_beside_the_factory_section(member, monkeypatch, tmp_path):
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: str(tmp_path))
    assert factory_basket.publisher()
    _own(member, {"/merge": "합치기"})
    html = _page(member)
    assert '<p class="tm-mh mm-meh">내 관제소 · 저장하면</p>' in _row(html, "/merge")
    assert '<p class="tm-mh mm-meh" hidden>' in _row(html, "/plan")          # 공장값 구획이 접혀 있으면 머리도 접힌다
    r = _row(html, "/merge")
    assert re.search(r'<hr><div class="fac-mi"', r)                          # 화면 스크립트가 구획 앞 가름선을 함께 접는다


# ── 겹침 띠 ───────────────────────────────────────────────────────────────────

def test_band_between_two_screens(member):
    _team(member, "name", "/merge", "머지")
    _own(member, {"/batch": "머지"})
    html = _page(member)
    (ids, text, link), = _bands(html)
    assert ids == ["머지", "name", "/merge", "name", "/batch"]
    assert text == "이름 「머지」가 둘이다 — 팀이 「머지 큐」에, 내가 「배치」에 붙였다"
    assert "내 이름 바꾸기" in link and "rename=%2Fbatch" in link
    assert "바꿔야 저장된다" not in html[html.index("<section"):html.index("<script")]
    assert "mm-dup" in _open(_row(html, "/merge")) and "mm-dup" in _open(_row(html, "/batch")) and "mm-dup" not in _open(_row(html, "/plan"))


def test_bands_across_groups_and_screens(member):
    _team(member, "group", "/inbox", "받은 일")
    _team(member, "name", "/merge", "머지")
    _own(member, {"/batch": "받은 일"}, groups={"/docs": "머지"})
    html = _page(member)
    got = {tuple(ids): text for ids, text, _l in _bands(html)}
    assert got == {
        ("받은 일", "group", "/inbox", "name", "/batch"): "이름 「받은 일」이 둘이다 — 팀이 「챙기기」 묶음에, 내가 「배치」에 붙였다",
        ("머지", "name", "/merge", "group", "/docs"): "이름 「머지」가 둘이다 — 팀이 「머지 큐」에, 내가 「기록」 묶음에 붙였다"}
    assert "data-gclash=\"" not in html[html.index("<section"):html.index("<script")]
    assert "mm-dup" in _open(_head(html, "/inbox")) and "mm-dup" in _open(_head(html, "/docs"))
    assert "mm-dup" in _open(_row(html, "/batch")) and "mm-dup" in _open(_row(html, "/merge"))


def test_band_with_a_new_group_of_mine(member):
    _team(member, "group", "/inbox", "받은 일")
    _own(member, groups={"+1": "받은 일"}, order=[["+1", ["/repos"]]])
    (ids, text, _l), = _bands(_page(member))
    assert ids == ["받은 일", "group", "/inbox", "group", "+1"]
    assert text == "이름 「받은 일」이 둘이다 — 팀이 「챙기기」 묶음에, 나는 내가 더한 묶음에 붙였다"


def test_factory_and_team_clashes_are_for_the_admin(member, monkeypatch):
    _team(member, "name", "/merge", "배치")
    _team(member, "name", "/decisions", "모음")
    _team(member, "group", "/docs", "모음")
    assert not _bands(_page(member))
    teamset._set_api(member, "ok")
    member.commit()
    monkeypatch.setattr(teamjobs, "i_am_admin", lambda c: True)
    html = _page(member)
    got = {ids[0]: (ids[1:], text, link) for ids, text, link in _bands(html)}
    ids, text, link = got["배치"]
    assert ids == ["name", "/merge", "name", "/batch"]
    assert text == "이름 「배치」가 둘이다 — 팀이 「머지 큐」에 붙였고 「배치」의 공장 이름도 같다"
    assert "팀 값 바꾸기" in link and 'data-ts="set"' in link and "at=menu.name.merge" in link
    ids, text, _l = got["모음"]
    assert ids == ["name", "/decisions", "group", "/docs"] and text == "이름 「모음」이 둘이다 — 팀이 「결정」과 「기록」 묶음에 붙였다"
    assert "mm-dup" in _open(_row(html, "/merge")) and "mm-dup" in _open(_head(html, "/docs"))


def test_my_clash_is_said_once_even_to_the_admin(admin):
    _team(admin, "name", "/merge", "배치")
    _team(admin, "name", "/batch", "작업")
    _own(admin, {"/batch": "배치"})
    (ids, text, _l), = _bands(_page(admin))
    assert ids == ["배치", "name", "/merge", "name", "/batch"] and "내가 「배치」에 붙였다" in text


def test_ordinary_clash_band_stays_as_it_was(member):
    _team(member, "name", "/merge", "머지")
    _own(member, {"/plan": "배치"})
    html = _page(member)
    assert not _bands(html) and "두 화면에 있다 — 하나는 내가 지은 이름, 하나는 공장 이름이다. 한쪽 이름을 바꿔야 저장된다" in html
    assert "공장 이름 그대로" in _row(html, "/batch")


# ── 뿌리가 드는 저장값 ────────────────────────────────────────────────────────

def test_root_carries_only_my_names(member):
    for kind, i, v, mode in (("name", "/merge", "머지", "default"), ("name", "/batch", "작업", "lock"), ("name", "/plan", "일정표", "default"),
                             ("group", "/inbox", "받은 일", "default"), ("group", "/infra", "운영", "lock")):
        _team(member, kind, i, v, mode)
    _own(member, {"/batch": "내 배치", "/plan": "내 일정", "/issues": "일감"}, {"/batch": "내것"}, {"/infra": "기계", "/docs": "자료실"})
    html = _page(member)
    assert json.loads(_root(html, "data-names")) == {"name": {"/batch": "내 배치", "/issues": "일감", "/plan": "내 일정"}, "tab": {"/batch": "내것"}}
    assert json.loads(_root(html, "data-gnames")) == {"/docs": "자료실", "/infra": "기계"}
    assert json.loads(_root(html, "data-gkeep"))["names"] == {}


def _reset_shown(html):
    return not re.search(r'<div class="mm-tfoot" hidden', html)


def test_default_shape_is_judged_by_my_names(member):
    _team(member, "group", "/inbox", "받은 일")
    _team(member, "group", "/infra", "운영", "lock")
    _own(member, groups={"/infra": "기계"})
    html = _page(member)
    assert not _reset_shown(html)                       # 팀 이름과 잠겨 쉬는 내 이름은 내가 고친 꼴이 아니다
    _own(member, groups={"/inbox": "챙기기"})            # 팀 기본값 대신 고른 공장 이름은 내가 고친 것이다
    html = _page(member)
    assert _reset_shown(html) and "바꾼 이름 1" in html


def test_empty_menu_text_names_the_tabs_that_will_stand(member):
    _team(member, "group", "/inbox", "받은 일")
    assert re.search(r"폰 하단 탭은 [^<]*·받은 일·", _page(member, []))
