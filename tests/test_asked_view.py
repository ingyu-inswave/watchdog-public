"""이슈 화면 세 보기의 「내 요청」 칩, 서버 쪽(이슈 #20525 판 2 작업 2) — 칩이 꺼지면 `load_asked` 를 안 부르고, 켜지면 내 글이 간 이슈만 남는다.
글과는 교집합, 0건·못 읽음은 한 줄, 주소는 `asked=1` 을 잃지 않고, 보내기 전 묶음이 뿌리의 첫 자식이다. 이름은 모두 지어낸 것이다."""
import datetime as dt
import html as _html
import re
import sqlite3

import pytest

import flow_view as fv
import made_view as mv
import mine_view
import myreq_data as d
import tracker
import ui
import widefind
from helpers import LiveConsole, index_docs
from test_flow_page import _issue, _rows
from test_mine_view import _me, _mrows, NOW as MINE_NOW

NOW = dt.datetime.now().replace(microsecond=0)
VIEWS = ("turn", "made")
ROOT = {"turn": '<div class="wf-list', "made": '<div class="mv" '}


def _asked(v, on=True):
    return {"asked": ["1"]} if on else {}


def body(view, *, q="", asked=True, **qs):
    """그 보기의 목록 조각(뿌리 하나) — 스크립트가 받아 끼우는 것과 같은 길."""
    if view == "turn":
        return fv.render_list_fragment("TOK", q=q, asked=asked, t=qs.get("t", "work"))
    qd = {"view": ["made"], "q": [q], **_asked(view, asked), **{k: [v] for k, v in qs.items()}}
    code, h = mv.render_rows(qd)
    assert code == 200, h
    return h


def page(view, *, q="", asked=True, **qs):
    if view == "turn":
        return fv.render_page("TOK", q=q, asked=asked, **qs)
    return mv.render_page({"view": ["made"], "q": [q], **_asked(view, asked), **{k: [v] for k, v in qs.items()}}, token="TOK")


def keys(h):
    return {int(i) for i in re.findall(r'data-key="issue-(\d+)"', h)}


def root_tag(view, h):
    i = h.index(ROOT[view])
    return h[i:h.index(">", i) + 1]


@pytest.fixture()
def seed():
    """내 글이 간 이슈 a(열림)·b(끝남)·인계 사슬 old→new, 내 글이 안 간 이슈 x·y(끝남). 보낸 때는 번호 차례와 어긋난다: new 100분, a 10분, b 40분 앞."""
    conn = tracker.connect()
    ids = {"old": d.issue(conn, "옛 회차", at=d.stamp(NOW, 900), state="done", end_kind="인계")}
    ids["a"] = d.issue(conn, "가나 화면", at=d.stamp(NOW, 890))
    ids["x"] = d.issue(conn, "가나 남의 것", at=d.stamp(NOW, 880))
    ids["b"] = d.issue(conn, "다라 끝난 것", at=d.stamp(NOW, 870), state="done", end_kind="완료")
    ids["new"] = d.issue(conn, "새 회차", at=d.stamp(NOW, 860), parent_id=ids["old"])
    ids["y"] = d.issue(conn, "다라 남의 끝난 것", at=d.stamp(NOW, 850), state="done", end_kind="완료")
    d.chat(conn, ids["old"], d.stamp(NOW, 100), d.SID, "c0000a001", "하마 사진을 붙여 줘")
    d.chat(conn, ids["a"], d.stamp(NOW, 10), d.SID, "c0000a002", "기린 화면을 고쳐 줘")
    d.chat(conn, ids["b"], d.stamp(NOW, 40), d.SID, "c0000a003", "코끼리도 봐 줘")
    conn.close()
    return ids


def _unsent(iid, state="kept", mid="c0000u001", text="아직 안 보낸 <b>글</b>"):
    conn = tracker.connect()
    cid = d.chat(conn, iid, d.stamp(NOW, 5), d.SID, mid, text)
    conn.execute("UPDATE issue_session_chat SET state=?, due=? WHERE id=?",
                 (state, d.stamp(NOW, -600) if state == "sched" else "", cid))
    conn.commit(); conn.close()
    return cid


# ── 꺼짐 ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("view", VIEWS)
def test_off_never_reads_my_messages_and_leaves_no_mark(view, seed, monkeypatch):
    def boom(conn):
        raise AssertionError("칩이 꺼졌는데 읽었다")
    monkeypatch.setattr(widefind, "load_asked", boom)
    _unsent(seed["a"])
    for h in (body(view, asked=False), page(view, asked=False), body(view, q="가나", asked=False)):
        shown = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", h, flags=re.S).replace("data-asked-set", "")      # ⋯ 의 켜는 단추
        assert "asked=1" not in shown and "data-asked" not in shown and "data-unsent-box" not in shown
    h = body(view, asked=False)
    assert {seed["a"], seed["x"]} <= keys(h) and "data-asked" not in root_tag(view, h) and "data-wd-total" not in root_tag(view, h)


@pytest.mark.parametrize("val,on", [("1", True), ("0", False), ("true", False), ("", False)])
def test_only_one_turns_the_chip_on(val, on):
    assert fv.asked_param({"asked": [val]}) is on and mv.params({"asked": [val]})["asked"] is on
    assert fv.asked_param({}) is False and fv.asked_param(None) is False


# ── 켜짐 ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("view", VIEWS)
def test_on_keeps_only_issues_my_messages_reached(view, seed):
    h = body(view)
    got = keys(h)
    assert {seed["a"], seed["new"]} <= got and not {seed["x"], seed["y"]} & got
    assert 'data-asked="1"' in root_tag(view, h) and "data-q=" not in root_tag(view, h)
    if view == "turn":
        assert seed["b"] in got                                          # 다른 탭 층 「끝남 탭에서 n」
        assert "data-wd-total" not in root_tag(view, h)
    else:
        assert 'data-wd-total="4"' in root_tag(view, h)


@pytest.mark.parametrize("view", VIEWS)
def test_chip_and_text_are_an_intersection(view, seed):
    h = body(view, q="가나")
    assert keys(h) == {seed["a"]}
    assert 'data-asked="1"' in root_tag(view, h) and 'data-q="가나"' in root_tag(view, h)


@pytest.mark.parametrize("view", VIEWS)
def test_body_layer_stays_inside_the_intersection(view, seed):
    index_docs([dict(kind="issue", key=f"i:{seed[k]}", body="너구리 본문", label=str(seed[k]), href=f'/issues/{seed[k]}') for k in ("a", "x")])
    h = body(view, q="너구리")
    assert re.findall(r'data-key="xbody-(\d+)"', h) == [str(seed["a"])]
    assert str(seed["x"]) in re.findall(r'data-key="xbody-(\d+)"', body(view, q="너구리", asked=False))


@pytest.mark.parametrize("view", VIEWS)
def test_empty_says_so_with_a_way_out(view):
    conn = tracker.connect(); d.issue(conn, "가나", at=d.stamp(NOW, 900)); conn.close()
    h = body(view)
    assert fv.ASKED_NONE in h and not keys(h)
    off = _html.unescape(re.search(r'<a class="btn ghost sm" href="([^"]+)" data-keep-label="next" data-asked-off>.*?내 요청 필터 끄기</a>', h).group(1))
    assert "asked" not in off and off.endswith({"turn": "/issues", "made": "view=made"}[view])
    z = body(view, q="없는말")                                             # 글도 걸렸으면 지금 0건 줄이다
    assert fv.ASKED_NONE not in z and "「없는말」에 맞는 이슈가 없다" in z


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("q", ["", "가나"])
def test_unreadable_says_so_and_never_an_empty_list(view, q, seed, monkeypatch):
    def boom(conn):
        raise sqlite3.OperationalError("잠김")
    monkeypatch.setattr(widefind, "load_asked", boom)
    for h in (body(view, q=q), page(view, q=q)):
        assert h.count(fv.ASKED_OFF) == 1 and fv.ASKED_NONE not in h and not keys(h)
        tag = root_tag(view, h)
        assert 'data-asked="1"' in tag and "data-wd-nozero" in tag and tag.count("data-wd-nozero") == 1 and "data-wd-total" not in tag
        assert "에 맞는 이슈가 없다" not in re.sub(r"<script>.*?</script>", "", h, flags=re.S)
    assert _set_on(page(view, q=q)) == "true"                              # ⋯ 의 항목은 켠 채다
    if view == "made":
        assert mv.render_rows({"asked": ["1"], "offset": ["100"]})[0] == 500   # 빈 덩이로 「끝」이라 말하지 않는다


# ── 주소와 자산 ─────────────────────────────────────────────────────────────────────────────────────

def _set_on(h):
    return re.search(rf'<button type="button" class="mi" data-asked-set aria-pressed="(\w+)">{fv.ASKED_ITEM}', h).group(1)


@pytest.mark.parametrize("view", VIEWS)
def test_a_line_on_top_of_the_list_says_the_filter_is_on(view, seed):
    """⋯ 안의 항목은 닫으면 안 보인다 — 켜진 목록은 맨 위 한 줄이 말하고 거기서 끈다(이슈 #20762). 글과 함께 걸러 0건이어도 선다."""
    for q in ("", "가나", "없는말"):
        h = body(view, q=q)
        line = re.search(r'<p class="wf-askon" data-asked-on>.*?</p>', h).group(0)
        assert h.index("data-asked-on") - h.index(root_tag(view, h)) < len(root_tag(view, h)) + 40 and fv.ASKED_ON in line
        go = _html.unescape(re.search(r'href="([^"]+)" data-asked-off>필터 끄기</a>', line).group(1))
        assert "asked" not in go and ("q=" in go) is bool(q)
        assert "data-asked-on" not in body(view, q=q, asked=False)


@pytest.mark.parametrize("view", VIEWS)
def test_menu_and_links_carry_the_chip(view, seed):
    on, off = page(view, q="가나"), page(view, q="가나", asked=False)
    assert _set_on(on) == "true" and _set_on(off) == "false"
    for h, want in ((on, True), (off, False)):
        tabs = re.findall(r'<a role="tab"[^>]* href="([^"]+)"[^>]* data-keepq>', h)     # 작업 화면은 만든 순 탭, 그 밖은 작업·만든 순
        acts = re.findall(r'<a class="fabact" href="([^"]+)" data-fk="(?:turn|made)"', h)
        segs = tabs
        assert len(tabs) == (1 if view == "turn" else 2) and len(acts) == 2
        assert all(("asked=1" in x) is want and "q=" in x for x in segs + acts), (segs, acts)
    if view == "turn":
        assert [("asked=1" in x) for x in re.findall(r'<a role="tab"[^>]* href="([^"]+)"[^>]* data-wtab=', on)] == [True] * 3
        assert "asked=1" not in re.search(r'href="([^"]+)" data-sky-tab', on).group(1)      # 목록이 아닌 쪽에는 안 싣는다
        assert [("asked=1" in p) for _n, p, _o in fv.stage_head("work", True)[2][:5]] == [True, True, True, True, False]
        assert fv.stage_head("work") == fv.stage_head("work", False) and "asked" not in str(fv.stage_head("work"))


@pytest.mark.parametrize("view", VIEWS)
def test_page_always_loads_the_bundle_assets(view, seed):
    h = page(view, asked=False)
    assert h.index(ui.FILTERBOX_JS) < h.index(ui.ISSUEFIND_JS) and ui.FBOXMENU_JS not in h      # 칸의 필터 메뉴는 ⋯ 로 갔다(이슈 #20762)
    assert h.count(f"<script>{ui.TALKSCHED_JS}</script>") == 1
    root = h.index(ROOT[view])
    assert h.index(ui.UNSENT_CSS) < root and h.index(ui.TALKSCHED_CSS) < root


def test_turn_guide_goes_to_made_with_the_chip_and_counts_it(seed):
    h = body("turn")
    a = re.search(r'<a class="wf-guide" href="([^"]+)" data-keepq data-made>.*?</a>', h)
    assert "asked=1" in a.group(1) and "q=" not in a.group(1)
    assert '<span data-mn data-mq=""> — 4건</span>' in a.group(0)          # 누르면 서는 만든 순의 수
    assert 'data-wd-total="4"' in body("made")
    assert '<div class="wf-guides" data-guides>' in h
    assert re.search(r'data-search="[^"]*" hidden>', h)                    # 글이 없으면 검색 창 줄은 뜻이 없다
    assert '<div class="wf-guides" data-guides hidden>' in body("turn", asked=False)


# ── 차례별 ─────────────────────────────────────────────────────────────────────────────────────────

def _waits(n, **kw):
    return _rows([_issue(i, title=f"일 {i}") for i in range(1, n + 1)], **kw)


def test_turn_list_filters_by_chain_member_and_drops_free_sessions():
    from test_flow_page import _sess
    rows = _rows([_issue(1), _issue(2), _issue(3)], sess=[dict(_sess(None, "work", "working", bg="dddddddd"))])
    rows = [dict(r, member_ids=[9, 2]) if r["iid"] == 2 else r for r in rows]
    h = fv.render_list(rows, token="T", asked={9, 3})
    assert keys(h) == {2, 3} and "dddddddd" not in h
    assert "dddddddd" in fv.render_list(rows, token="T")


def test_turn_chip_is_a_filter_state_without_text():
    rows = _waits(30)
    plain = fv.render_list(rows, token="T", halts=[("저장소", "까닭")], sub="요약")
    h = fv.render_list(rows, token="T", halts=[("저장소", "까닭")], sub="요약", asked=set(range(1, 26)))
    assert "data-wmore" in plain and "data-sfbox" in plain and 'data-key="halt-' in plain and 'id="wf-g-me"' in plain
    # 거르는 중에는 접힌 것 없이 맞은 행만 선다 — 정지 줄, 비춘 묶음, 빈 묶음, 「대기 모두」 줄도 없다
    assert "data-wmore" not in h and "data-sfbox" not in h and 'data-key="halt-' not in h and re.findall(r'id="wf-g-([a-z]+)"', h) == ["fresh"]
    assert keys(h) == set(range(1, 26))
    cnt = re.compile(r"data-tabcount='[^']*'")
    assert cnt.search(h).group(0) == cnt.search(plain).group(0) and 'data-sub="요약"' in h      # 탭 수와 머리 줄은 거르기 전 그대로


def test_turn_shows_end_issue_of_a_handoff_chain(seed):
    assert seed["new"] in keys(body("turn"))


def test_turn_other_tab_layer_stands_without_text(seed):
    h = body("turn")
    sec = h[h.index('data-xtab="done"'):]
    assert "끝남 탭에서" in h and f'data-key="issue-{seed["b"]}"' in sec
    assert "data-xtab" not in body("turn", asked=False)


def test_mine_board_follows_the_filter_state():
    rows = _mrows([_me(1, title="견적"), _me(2, title="계약")], {1: {"project": "가나"}})
    h = fv.render_list(rows, token="T", now=MINE_NOW, tab="mine", asked={1})
    assert re.findall(r'data-nav-item data-key="issue-(\d+)"', h[h.index("data-mine-board"):]) == ["1"]
    assert mine_view.render_board([], token="T", now=MINE_NOW, filtering=True) == ""
    none = fv.render_list(rows, token="T", now=MINE_NOW, tab="mine", asked=set())
    assert fv.ASKED_NONE in none and "data-mol-open" not in none and 'href="/issues?t=mine" data-keep-label="next" data-asked-off' in none


# ── 만든 순 ────────────────────────────────────────────────────────────────────────────────────────

def _order(h):
    return [int(i) for i in re.findall(r'class="mv-row"[^>]*data-key="issue-(\d+)"', h)]


def test_made_default_order_is_last_sent_and_address_order_wins(seed):
    h = body("made")
    by_sent = [seed["a"], seed["b"], *sorted((seed["old"], seed["new"]), reverse=True)]
    assert _order(h) == by_sent
    assert "4건 · 보낸 날로 묶음" in h and '<span class="mv-dt">보낸 때</span>' in h and "그날 보낸 이슈부터" in h
    sent_at = d.stamp(NOW, 10)
    assert f"보냄 {sent_at[11:16]}" in h and f'data-mv-day="{sent_at[:10]}"' in h
    num = sorted((seed["a"], seed["b"], seed["old"], seed["new"]), reverse=True)
    assert _order(body("made", order="desc")) == num and _order(body("made", order="asc")) == num[::-1]
    assert "만든 날로 묶음" in body("made", order="desc") and "보냄" not in body("made", order="desc")
    assert "처리된 순" in body("made", order="done")
    assert set(_order(body("made", order="done"))) <= set(num)
    assert mv.params({})["order"] == "desc" and mv.params({"order": ["sent"]})["order"] == "desc"


def test_made_addresses_keep_the_chip_and_only_spell_a_non_default_order():
    on = mv.params({"asked": ["1"]})
    assert mv.query(on) == "view=made&asked=1"
    assert mv.query(mv.params({"asked": ["1"], "order": ["desc"]})) == "view=made&order=desc&asked=1"
    assert mv.query(mv.params({"order": ["desc"]})) == "view=made"
    assert mv.params({k: [v] for k, v in (x.split("=") for x in mv.query(on, order="desc").split("&"))})["order"] == "desc"
    assert mv.href(on, asked=False) == "/issues?view=made"


def test_made_order_items_offer_the_sent_order_while_on():
    names = lambda **qs: [n for n, _u in mv.order_items(mv.params({k: [v] for k, v in qs.items()}))]
    assert names() == ["만든 순을 오래된 번호부터", "처리된 순으로"] and names(order="done") == ["만든 순으로"]
    assert names(asked="1") == ["만든 순을 최신 번호부터", "만든 순을 오래된 번호부터", "처리된 순으로"]
    for o in ("desc", "asc", "done"):
        items = mv.order_items(mv.params({"asked": ["1"], "order": [o], "from": ["2026-12-01"]}))
        assert items[0] == ("보낸 순으로", "/issues?view=made&asked=1") and all("asked=1" in u for _n, u in items)


@pytest.mark.parametrize("asked,qs", [(False, {}), (True, {}), (True, {"order": "done"}), (False, {"order": "asc", "q": "가나"})])
def test_made_body_carries_the_order_items_of_the_toolbar_menu(asked, qs, seed):
    """⋯ 는 몸통 밖이라 조각으로 안 갈린다 — 몸통이 지금 거르기의 차례 항목을 실어 오고, 도구줄과 같은 글이다."""
    tpl = re.search(r"<template data-mv-order>(.*?)</template></div>$", body("made", asked=asked, **qs)).group(1)
    items = mv.order_items(mv.params({"view": ["made"], **({"asked": ["1"]} if asked else {}), **{k: [v] for k, v in qs.items()}}))
    assert tpl == fv.menu_links(items) and tpl.count(" data-keepq>") == len(items) >= 2
    assert f'<hr>{tpl}' in page("made", asked=asked, **qs)                  # 앞은 목록을 보는 일(「내 요청만 보기」)이다


def test_made_filters_pages_and_date_form_carry_the_chip(seed, monkeypatch):
    monkeypatch.setattr(mv, "PAGE", 2)
    h = body("made")
    assert all("asked=1" in u for u in re.findall(r'<a class="chip[^"]*"[^>]* href="([^"]+)"', h))
    assert all("asked=1" in u for u in re.findall(r'<option value="([^"]+)" data-keepq', h))
    assert '<input type="hidden" name="asked" value="1">' in h
    more = re.search(r'<a class="mv-more" href="([^"]+)" data-mv-more="2"', h).group(1)
    assert "asked=1" in more and "order=" not in more
    code, chunk = mv.render_rows({"asked": ["1"], "offset": ["2"]})
    assert code == 200 and _order(chunk) == sorted((seed["old"], seed["new"]), reverse=True)
    assert _order(h) == [seed["a"], seed["b"]]


def test_made_from_cuts_by_sent_day(seed):
    day = d.stamp(NOW, 40)[:10]
    frm = (dt.date.fromisoformat(day) - dt.timedelta(days=30)).isoformat()
    h = body("made", **{"from": frm})
    assert _order(h) == [] and "이 필터에 맞는 이슈가 없다" in h and fv.ASKED_NONE not in h   # 날짜도 걸렸으니 칩만 탓하지 않는다


# ── 보내기 전 묶음 ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("view", VIEWS)
def test_unsent_box_leads_the_list_and_only_without_text(view, seed):
    assert "<div data-unsent-box" not in body(view)                      # 0건이면 안 선다
    _unsent(seed["x"]); _unsent(seed["y"], "sched", "c0000u002", "예약 글")
    h = body(view)
    tag = root_tag(view, h)
    rest = re.sub(r'^\s*<p class="wf-askon".*?</p>', "", h[h.index(tag) + len(tag):])                # 켜졌다는 줄 바로 아래
    assert rest.startswith('<div data-unsent-box data-token="' ) and h.count("<div data-unsent-box") == 1
    box = rest[:rest.index("</section>")]
    assert "보내기 전 2" in box and box.count('class="rq-pre"') == 2 and "아직 안 보낸 &lt;b&gt;글" in box and "data-title" not in box
    assert keys(h) & {seed["x"], seed["y"]} == set()                      # 묶음은 세는 행이 아니고 예약 글은 「간 글」이 아니다
    assert "<div data-unsent-box" not in body(view, q="가나")
    assert page(view).count("<div data-unsent-box") == 1


def test_unsent_box_ignores_repo_scope_and_survives_a_broken_read(seed, monkeypatch):
    _unsent(seed["x"])
    monkeypatch.setattr(ui, "shown_scope", lambda: "zzz")
    assert "보내기 전 1" in body("made")
    import chatsched_view
    monkeypatch.setattr(chatsched_view, "unsent_html", lambda *a: 1 / 0)
    assert "<div data-unsent-box" not in body("made")


def test_made_chunk_has_no_unsent_box(seed, monkeypatch):
    _unsent(seed["x"]); monkeypatch.setattr(mv, "PAGE", 2)
    assert "data-unsent-box" not in mv.render_rows({"asked": ["1"], "offset": ["2"]})[1]


def test_bundle_css_sets_every_size_it_uses():
    css = ui.UNSENT_CSS
    box = re.search(r"\[data-unsent-box\]\{(.*?)\}", css, re.S).group(1)
    used = set(re.findall(r"var\((--rq-[a-z]+)", css))
    assert used == {"--rq-row", "--rq-ctl", "--rq-sel"} and all(k + ":" in box for k in used)


# ── 주소 갈래(console) ─────────────────────────────────────────────────────────────────────────────

def test_routes_keep_the_chip(seed):
    with LiveConsole() as c:
        _s, h = c.get("/issues?asked=1")
        assert 'data-pane="list"' in h and 'data-asked="1"' in root_tag("turn", h)          # 상태별이 아니라 차례별
        _s, h = c.get("/issues?asked=1&t=done&q=")
        assert 'data-tab="done"' in root_tag("turn", h) and 'data-asked="1"' in root_tag("turn", h)
        st, loc, _h = c.get_raw("/issues?t=zzz&asked=1")
        assert st == 302 and loc.endswith("/issues?asked=1")
        _s, h = c.get("/issues/flow?asked=1")
        assert h.startswith(ROOT["turn"]) and 'data-asked="1"' in root_tag("turn", h)
        for old in ("view=list&asked=1", "view=list&asked=1&frag=rows"):                  # 없앤 상태별(이슈 #20619) — 칩은 이어 싣는다
            assert c.get_raw("/issues?" + old)[:2] == (302, "/issues?t=work&asked=1")
        _s, h = c.get("/issues/made/rows?view=made&asked=1")
        assert h.startswith(ROOT["made"]) and 'data-asked="1"' in root_tag("made", h)
        st, loc, _h = c.get_raw(f'/issues?q=%23{seed["a"]}&asked=1')
        assert st == 302 and f'/issues/{seed["a"]}' in loc                # 번호 바로 가기는 그대로다
        _s, h = c.get("/issues?asked=0")
        assert 'data-asked="1"' not in root_tag("turn", h)
