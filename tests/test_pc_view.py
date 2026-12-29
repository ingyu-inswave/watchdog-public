"""현황 PC 탭(`/infra/pc`, 이슈 #20228 판 2 작업 8) — 카드·까닭·빼 두기 폼·탭 표지·빈 화면·값 멈춤 띠.

화면 꼴은 시안 2회차 결정표(카드 값 줄 10·상태 여섯 3·까닭 색 4·빼 두기 메뉴 5·6·위 요약 12·한눈 줄 28·다음 할 일 30)를 따른다.
「안 받는다」는 요약 줄·한눈 줄에도 나오므로 있음·없음은 카드의 까닭 칸(`ul.why`)으로 좁혀 잰다(Rulings P12)."""
import re
import time

import pytest

import pc_view
import pcs
import helpers
from test_linewords import NOW as LINE_NOW, line_of, merge, row, run
from test_pcs_judge import ROW, _st, NOW


def _board(**over):
    return pcs.board([{**ROW, **over}], {"lap": _st()}, NOW)


def _card(h, name):
    m = re.search(r'<section class="card pc-card[^"]*" data-pc-name="%s".*?</section>' % re.escape(name), h, re.S)
    assert m, name
    return m.group(0)


def _why(card):
    m = re.search(r'<ul class="why[^"]*">.*?</ul>', card, re.S)
    return m.group(0) if m else ""


def _page(board, **kw):
    return pc_view.render_page(board, bad=None, warn="", now=NOW, token="T", **kw)


def test_card_per_pc_with_reason_and_off_form():
    h = _page(pcs.board([{**ROW, "off_until": -1}], {"lap": _st()}, NOW))
    assert h.count('data-pc-name="lap"') == 1
    card = _card(h, "lap")
    assert "빼 둠 — 다시 켤 때까지" in _why(card) and "다시 쓰기 전까지 안 받는다" in _why(card)
    assert 'action="/settings/pc/on"' in card and 'name="back" value="/infra/pc"' in card and 'name="token" value="T"' in card
    assert "기한 바꾸기" in card and 'action="/settings/pc/off"' in card
    h = _lined(_line())
    card = _card(h, "lap")
    assert 'action="/settings/pc/off"' in card and 'name="for"' in card and 'action="/settings/pc/on"' not in card
    assert _why(card) == "" and "받는다" in card                      # 받는 PC 는 까닭 칸이 없다


def test_off_menu_four_durations_with_release_times():
    h = _page(_board())
    vals = re.findall(r'<button class="mi"[^>]*name="for" value="([^"]+)"', h)
    assert vals == ["1h", "3h", "today", "until_on"]
    for v in ("1h", "3h", "today"):
        until = pcs.parse_for(v, NOW)
        same = time.localtime(until)[:3] == time.localtime(NOW)[:3]
        assert time.strftime("%H:%M" if same else "%m-%d %H:%M", time.localtime(until)) + " 까지" in h, v
    assert "기한 없음" in h and "lap 에 새 일을 보내지 않는다 — 풀리는 시각" in h
    assert '<details class="rowmenu pmenu"' in h                     # 제품 행 메뉴 꼴 — 바깥 누름·Esc·화살표는 rowmenu.js


def test_card_values_and_threshold_marks():
    h = _page(pcs.board([ROW], {"lap": _st(load5_core=0.3, load15_core=1.8, psi_cpu60=3.4, psi_mem60=0.7,
                                             mem_total=64 << 30, mem_avail=24 << 30, mem_avail_pct=37.5)}, NOW))
    card = _card(h, "lap")
    assert "무거운 시험" in card and "CPU 기다림" in card and "쓸 수 있는 메모리" in card and "메모리 기다림" in card
    assert "<b>0.30</b>" in card and '<span class="over">1.80</span>' in card    # 15분 부하가 문턱(1.5)을 넘었다
    assert "<b>24.0</b> / 64.0" in card and "<b>3.4%</b>" in card and "<b>0.7%</b>" in card
    assert "과부하" in _why(card) and "15분 부하 코어당 1.80 — 1.5 를 넘었다" in _why(card)


def test_states_icons_and_colors():
    rows = [{**ROW, "name": "a", "on_mode": "always"}, {**ROW, "name": "b"}, {**ROW, "name": "c", "on_mode": "always"},
            {**ROW, "name": "d"}, {**ROW, "name": "e"}]
    states = {"a": _st("conn"), "b": _st("conn"), "c": _st("hostkey"), "d": _st(accepting=False)}
    h = _page(pcs.board(rows, states, NOW))
    a, b, c, d, e = (_card(h, n) for n in "abcde")
    assert '<span class="st dg">' in a and "priority_high" in a and "닿지 않음" in a and 'class="why dg"' in a
    assert "5분 점검에서 두 번 이어지면 알린다" in a
    assert '<span class="st mut">' in b and "닿지 않음" in b and 'class="why"' in b and "알리지 않는다" in b
    assert "handyman" in c and "손볼 것" in c and "이 PC 의 호스트 키를 모른다 — bin/pc check c" in c and "10분 뒤" in c
    assert '<span class="st dg">' in c                               # 늘 켜 둔 PC 의 손볼 것은 알릴 PC 다
    assert "pause_circle" in d and "안 받는다</span>" in d and "PC 에서 닫음" in _why(d) and "pcagent.py open" in _why(d)
    assert "progress_activity" in e and "재는 중" in e and "30초 안에 잰다" in _why(e)
    assert "값 없음 — 닿으면 다음에 잴 때 찬다" in a and "값 없음" not in e


def test_summary_names_pcs_not_taking():
    rows = [{**ROW, "name": "a"}, {**ROW, "name": "b", "slots": 4}]
    h = _lined(_line(), pcs.board(rows, {"a": _st(accepting=False), "b": _st()}, NOW))
    assert re.search(r"일을 받는 PC <b[^>]*>1</b> / 2 · 비어 있는 PC <b[^>]*>1</b>", h)
    assert re.search(r'안 받는 PC — <a href="#pc-a"[^>]*>a</a> 안 받는다', h)
    assert 'class="glance"' in h and h.count('<li><a href="#pc-') == 2       # 폰 한눈 줄 — PC 마다 한 줄


def test_empty_board_points_to_settings():
    h = _page([])
    assert "등록한 PC 가 없다" in h and 'href="/settings#sec-pc"' in h and "<section" not in h


def test_unreadable_board_shows_error_band():
    h = _page(None, error="OperationalError")
    assert "PC 값을 못 읽었다" in h and "OperationalError" in h and 'href="/settings#sec-pc"' in h


def test_stale_band_reads_console_clock_of_reachable_pcs():
    """K1 — 닿은 PC 의 보드 항목 `at`(콘솔 쪽 회차 벽시계)이 모두 120초 넘게 묵었으면 띠 하나. 모두 안 닿으면 띠를 안 낸다.
    PC 시계(`sample.at`)는 보지 않는다 — 어긋난 PC 시계가 띠를 움직이면 안 된다."""
    h = _page(pcs.board([ROW], {"lap": {**_st(), "at": NOW - 200}}, NOW))
    assert "값이 2분 넘게 안 바뀌었다" in h
    assert "값이 2분 넘게" not in _page(_board())
    assert "값이 2분 넘게" not in _page(pcs.board([ROW], {"lap": {**_st("conn"), "at": NOW - 900}}, NOW))
    skewed = _st()
    skewed["sample"]["at"] = NOW - 86400          # PC 시계가 하루 늦다 — 콘솔은 방금 쟀다
    assert "값이 2분 넘게" not in _page(pcs.board([ROW], {"lap": skewed}, NOW))
    ahead = {**_st(), "at": NOW - 200}
    ahead["sample"]["at"] = NOW                   # PC 시계는 지금이라 해도 콘솔이 200초째 못 쟀으면 띠
    assert "값이 2분 넘게 안 바뀌었다" in _page(pcs.board([ROW], {"lap": ahead}, NOW))


def test_card_says_when_measured_even_unreached():
    st = {**_st("conn"), "at": NOW - 30}
    h = _page(pcs.board([ROW], {"lap": st}, NOW))
    assert time.strftime("%H:%M:%S", time.localtime(NOW - 30)) + " 잼" in _card(h, "lap")


def test_trouble_splits_unreached_and_setup():
    b = pcs.board([{**ROW, "on_mode": "always"}, {**ROW, "name": "b", "on_mode": "always", "off_until": -1},
                   {**ROW, "name": "c"}, {**ROW, "name": "d", "on_mode": "always"}],
                  {"lap": _st("conn"), "b": _st("conn"), "c": _st("conn"), "d": _st("auth")}, NOW)
    assert pc_view.trouble(b) == {"down": 1, "fix": 1}
    assert pc_view.trouble(pcs.board([{**ROW, "on_mode": "always"}], {}, NOW)) == {"down": 0, "fix": 0}
    assert pc_view.trouble(None) is None


def test_tab_badge_and_keys_hook():
    b = pcs.board([{**ROW, "on_mode": "always"}], {"lap": _st("conn")}, NOW)
    h = _page(b)
    tab = re.search(r'<a class="tab" href="/infra/pc"[^>]*>.*?</a>', h).group(0)
    assert 'aria-current="page"' in tab and 'aria-label="PC — 닿지 않음 1대"' in tab
    assert '<i class="mk dg" aria-hidden="true"></i><span class="tc">1</span>' in tab
    assert "data-pcs" in h and "data-rows" in h and "wd-refresh" in h       # 30초마다 쪽 전체(결정 42)


def test_cards_do_not_carry_the_phone_hide_marker():
    """셸의 `data-pc` 는 「폰에서 걷는 손잡이」 표식이다(web/shell.css `body:not(.nochrome,.slot) [data-pc]{display:none}`).
    카드에 그 이름을 달면 폰에서 카드가 통째로 사라진다(사본 콘솔 390 실측) — PC 이름은 `data-pc-name` 이다."""
    body = _page(_board()).split('<div class="pcs" data-pcs>', 1)[1]
    assert not re.search(r"\sdata-pc[\s=>]", body)


def test_route_pc_tab(monkeypatch):
    import console
    monkeypatch.setattr(console, "_load_snapshot", lambda: None)
    with helpers.LiveConsole() as c:
        code, body = c.get(pc_view.PATH)
    assert code == 200 and "<h1>현황</h1>" in body and 'aria-current="page"' in body.split('href="/infra/pc"')[1][:40]


def test_route_survives_board_failure(monkeypatch):
    import console

    def boom(now=None):
        raise RuntimeError("db")
    monkeypatch.setattr(console, "_load_snapshot", lambda: None)
    monkeypatch.setattr(pcs, "current_board", boom)
    with helpers.LiveConsole() as c:
        code, body = c.get(pc_view.PATH)
        code2, body2 = c.get("/infra")
    assert code == 200 and "PC 값을 못 읽었다" in body
    bar = body2.split('<div class="itabs"', 1)[1].split("</div>", 1)[0]      # 쪽에 실린 `web/perf.js` 에도 그 글이 있다
    assert code2 == 200 and 'href="/infra/pc"' in bar and "닿지 않음" not in bar


def test_card_links_to_its_performance():
    c = _card(_page(_board()), "lap")
    assert '<a class="perf-go" href="/infra?pc=lap">성능 보기</a>' in c


def test_check_and_pc_tabs_carry_the_wait_mark_of_any_pc(monkeypatch):
    """성능 탭 표지는 세 탭이 같은 도우미를 읽는다 — 다른 PC 하나가 모자라도 선다(이슈 #20559 판단 18)."""
    import boxstat
    import console
    monkeypatch.setattr(console, "_load_snapshot", lambda: None)
    monkeypatch.setattr(boxstat, "SAMPLER", boxstat.Sampler())
    st = _st()
    monkeypatch.setattr(pcs, "current_board", lambda now=None: pcs.board([ROW], {"lap": st}, NOW))

    def perf_tabs():
        with helpers.LiveConsole() as c:
            return [re.search(r'<a class="tab" href="/infra"[^>]*>.*?</a>', c.get(a)[1]).group(0) for a in ("/infra", "/infra/pc", "/infra/check")]
    assert not [t for t in perf_tabs() if "mk wr" in t]
    st["sample"]["psi_cpu10"] = 55.0
    assert all("mk wr" in t for t in perf_tabs())


# ── 설정 화면 「PC」 카드(작업 9) ─────────────────────────────────────────────────

def _panel(h, name):
    start = h.index(f'<div class="pc-ed" id="pc-edit-{name}"')
    nxt = h.find('<div class="pc-ed" id="pc-', start + 1)
    return h[start:nxt if nxt > 0 else len(h)]


def _new_panel(h):
    start = h.index('<div class="pc-ed" id="pc-new"')           # 새 PC 판은 늘 맨 뒤다
    return h[start:]


def test_settings_card_forms_and_fields():
    h = pc_view.settings_card("T", _board())
    assert h.startswith('<div class="card" id="sec-pc">')
    for p in ("/settings/pc/update", "/settings/pc/delete", "/settings/pc/add", "/settings/pc/off"):
        assert f'action="{p}"' in h
    for name in ("ssh", "slots", "jobs", "session_slots", "on_mode", "rank", "only_on_power", "only_on_net", "wd_dir",
                 "net_cap_gb", "net_hour_gb", "net_over", "net_max_mbps"):
        assert f'name="{name}"' in h
    assert 'value="sometimes"' in h and "bin/pc check" in h and 'name="token" value="T"' in h
    assert "key" not in re.findall(r'name="([^"]+)"', h)
    forms = re.findall(r"<form\b.*?</form>", h, re.S)
    assert len(forms) >= 4
    for f in forms:                                               # 모든 폼에 토큰과 돌아갈 곳
        assert 'name="token" value="T"' in f and 'name="back" value="/settings"' in f, f[:120]


def test_settings_card_escapes_values():
    h = pc_view.settings_card("T", pcs.board([{**ROW, "wd_dir": '/x"><b>', "only_on_net": "<i>", "ssh": 'a"b'}], {}, NOW))
    assert '/x"><b>' not in h and "/x&quot;&gt;&lt;b&gt;" in h and "<i>" not in h and 'a"b' not in h
    assert '"><u>' not in pc_view.settings_card('t"><u>', _board())


def test_settings_card_panel_per_pc_and_new():
    """판은 서버가 PC 마다(+ 새 PC) 다 그려 두고 `:target` 으로 하나만 보인다(결정 18) — 이름 있는 판에만 지우기·빼 두기가 있다."""
    h = pc_view.settings_card("T", _board(), now=NOW)
    assert h.count('class="pc-ed"') == 2 and 'id="pc-edit-lap"' in h and 'id="pc-new"' in h
    new = _new_panel(h)
    assert 'action="/settings/pc/add"' in new and 'name="name"' in new and 'type="hidden" name="name"' not in new
    assert "지우기" not in new and "pc-now" not in new and "폰에서는 등록 값까지만" in new        # 새 PC 판은 칸만(결정 20·35)
    lap = _panel(h, "lap")
    assert 'action="/settings/pc/update"' in lap and 'type="hidden" name="name" value="lap"' in lap
    assert lap.count('name="name"') == 4                                 # 고치기·빼 두기·다시 점검·지우기 폼
    assert '<details class="pc-del"' in lap and "lap 를 지운다" in lap and "이 PC 저장" in lap and "그만" in lap
    assert 'href="#sec-pc"' in lap and 'href="#pc-edit-lap"' in h and 'href="#pc-new"' in h


def test_settings_card_edit_panel_shows_status_reason_and_off_menu():
    h = pc_view.settings_card("T", pcs.board([{**ROW, "off_until": -1}], {"lap": _st()}, NOW), now=NOW)
    lap = _panel(h, "lap")
    assert "다시 쓰기 전까지 안 받는다" in lap and 'action="/settings/pc/on"' in lap and "기한 바꾸기" in lap
    assert 'name="back" value="/infra/pc"' not in h
    lap = _panel(pc_view.settings_card("T", _board(), now=NOW), "lap")
    assert re.findall(r'<button class="mi"[^>]*name="for" value="([^"]+)"', lap) == ["1h", "3h", "today", "until_on"]
    assert 'action="/settings/pc/on"' not in lap


@pytest.mark.parametrize("far, name", [([], "이 머신은"), (["w1"], "관제소 PC 는"), (None, "관제소 PC 는")])
def test_the_local_pc_is_called_by_its_part_only_when_there_is_another(monkeypatch, far, name):
    def pcs_():
        if far is None:
            raise pc_view.mirror.Unreadable("x")
        return [pc_view.mirror.LOOP, *far]
    monkeypatch.setattr(pc_view.mirror, "pcs", pcs_)
    h = pc_view.settings_card("T", [], now=NOW)
    assert f"등록한 PC 가 없다. {name} ssh 대상" in h and f"{name} <code>local</code>" in h


def test_settings_card_list_and_table_rows():
    b = pcs.board([{**ROW, "name": "tower", "ssh": "local", "jobs": "run", "on_mode": "always", "only_on_power": 1,
                    "only_on_net": "192.0.2.0/24", "rank": 1}, ROW], {}, NOW)
    h = pc_view.settings_card("T", b, now=NOW)
    assert re.search(r"\sdata-pc[\s=>]", h) is None                       # 셸이 폰에서 걷는 표식(T8-a)
    assert h.count('data-pc-name="lap"') >= 1 and h.index('data-pc-name="tower"') < h.index('data-pc-name="lap"')
    assert "이 머신 · local" in h and "전원에 꽂혔을 때만" in h and "사내망 192.0.2.0/24" in h and "무거운 실행만" in h
    assert h.count("data-rows") == 2                                      # 표 몸과 폰 목록 — `j`/`k` 가 걷는다
    assert 'href="#pc-edit-tower"' in h


def test_settings_card_new_pc_defaults():
    new = pc_view.settings_card("T", pcs.board([{**ROW, "rank": 7}, {**ROW, "name": "x", "rank": 998}], {}, NOW))
    new = _new_panel(new)
    assert re.search(r'name="rank"[^>]*value="999"', new) and re.search(r'name="slots" value="1" checked', new)
    assert re.search(r'name="session_slots"[^>]*value="2"', new)              # 0 이면 켜도 세션이 안 온다. 못 잰 PC 라 어림한 수다
    assert re.search(r'value="run" checked', new) and re.search(r'value="always" checked', new)
    top = pc_view.settings_card("T", pcs.board([{**ROW, "rank": 999}], {}, NOW))
    assert re.search(r'name="rank"[^>]*value="999"', _new_panel(top))        # 1000 으로 넘지 않는다
    one = pc_view.settings_card("T", [])
    assert re.search(r'name="rank"[^>]*value="1"', one) and "등록한 PC 가 없다" in one and "local" in one


def test_the_hub_alone_keeps_its_old_seat_limit():
    """다른 PC 가 없는 관제소의 폼은 앞과 같다. 다른 PC 가 있거나 이미 더 큰 수를 적었으면 64 까지다."""
    def top(seats, far):
        return re.search(r'name="session_slots"[^>]*max="(\d+)"', "".join(pc_view._session_fields("p", {**ROW, "ssh": "local", "session_slots": seats}, far)))[1]
    assert (top(0, False), top(0, True), top(40, False)) == ("16", "64", "64")


def test_settings_card_browser_rules_match_validate():
    """칸마다 브라우저가 먼저 막는다(결정 39) — 범위가 `pcs.validate` 와 같다."""
    new = _new_panel(pc_view.settings_card("T", _board()))
    assert re.search(r'<input[^>]*name="name"[^>]*required', new) and re.search(r'<input[^>]*name="ssh"[^>]*required', new)
    assert re.findall(r'name="slots" value="(\d+)"', new) == ["1", "0"] and re.search(r'name="session_slots"[^>]*min="0"[^>]*max="64"', new)
    up = _panel(pc_view.settings_card("T", pcs.board([{**ROW, "jobs": "session"}], {}, NOW, session_up={"lap"})), "lap")
    assert re.search(r'name="session_slots"[^>]*min="0"[^>]*max="64"', up)
    assert re.search(r'name="rank"[^>]*min="1"[^>]*max="999"', new)


def test_settings_card_words():
    """화면 낱말(결정 32·21) — 쓰지 않는 말이 없고, 칸 이름이 결정과 같다."""
    h = pc_view.settings_card("T", pcs.board([{**ROW, "off_until": -1}], {"lap": _st()}, NOW), now=NOW)
    text = re.sub(r"<[^>]+>", " ", h)
    for bad in ("쉬는 중", "받는 중", "머지 몫", "표본", "순번", "꺼짐"):
        assert bad not in text, bad
    for word in ("받는 일", "무거운 시험", "세션 자리", "켜 두는 방식", "쓸 조건", "차례", "ssh 대상", "PC 쪽 관제소 디렉터리",
                 "무거운 실행만", "세션까지", "늘 켜 둠", "가끔 켬", "전원에 꽂혔을 때만"):
        assert word in text, word


def test_settings_card_icons_are_owned():
    h = pc_view.settings_card("T", pcs.board([{**ROW, "off_until": -1}], {"lap": _st()}, NOW), now=NOW)
    owned = set(open("assets/msr-icons.txt", encoding="utf-8").read().split())
    names = set(re.findall(r'<span class="msr[^"]*" aria-hidden="true">([^<]+)</span>', h))
    assert {"add", "edit", "save", "delete", "expand_more", "play_arrow"} <= names
    assert names <= owned, names - owned


def test_settings_card_unreadable_board():
    h = pc_view.settings_card("T", None, error="OperationalError")
    assert h.startswith('<div class="card" id="sec-pc">') and "못 읽었다: OperationalError" in h and "<form" not in h


def test_settings_page_has_pc_card_outside_the_save_form():
    import settings_page
    h = settings_page.render_page("T")
    assert h.index("</form>", h.index('class="set-form"')) < h.index('id="sec-pc"')
    assert h.index('id="relay-card"') < h.index('id="sec-pc"') < h.index('id="sec-notify"')


def test_settings_page_survives_pc_card_failure(monkeypatch):
    import settings_page

    def boom(now=None):
        raise RuntimeError("db")
    monkeypatch.setattr(pcs, "current_board", boom)
    h = settings_page.render_page("T")
    assert '<div class="card" id="sec-pc">' in h and "못 읽었다: RuntimeError" in h and 'id="sec-notify"' in h


def test_stale_band_has_no_forbidden_word():
    """결정 32 — 화면에 「표본」을 쓰지 않는다. 값이 묵었다는 뜻은 그대로다."""
    h = _page(pcs.board([ROW], {"lap": {**_st(), "at": NOW - 600}}, NOW))
    text = re.sub(r"<[^>]+>", " ", h)
    assert "값이 2분 넘게 안 바뀌었다" in text and "표본" not in text


def test_new_pc_panel_cannot_collide_with_a_pc_named_new():
    """PC 이름 `new` 는 규칙을 지나는 이름이다 — 그 PC 의 판·칸 아이디가 새 PC 판과 겹치면 더하기 폼에 닿을 수 없다."""
    h = pc_view.settings_card("T", pcs.board([{**ROW, "name": "new"}, {**ROW, "name": "add", "rank": 4}], {}, NOW), now=NOW)
    ids = re.findall(r'\sid="([^"]+)"', h)
    assert len(ids) == len(set(ids)), sorted(i for i in ids if ids.count(i) > 1)
    assert 'id="pc-edit-new"' in h and 'id="pc-new"' in h and 'id="pc-edit-add"' in h
    assert h.count('href="#pc-new"') == 1                                          # 「PC 더하기」 만 새 판으로 간다
    new = _new_panel(h)
    assert 'action="/settings/pc/add"' in new and 'name="name"' in new and 'type="hidden" name="name"' not in new


def test_settings_take_out_summary_advertises_o_not_dot(monkeypatch):
    """결정 25 — 설정 판의 빼 두기 요약은 `.` 가 아니라 `o`(web/pcs.js)를 알린다. `.` 는 `[data-rows]` 줄 안 메뉴만 열어(web/keys.js menu)
    판 안 메뉴에는 안 돈다. 알림 표는 위에서 먼저 맞는 줄이 이긴다."""
    import keytable
    acts = [(sel, key) for sel, key, _ in keytable.ACTS]
    pc = acts.index(("#sec-pc details.pmenu>summary", "o"))
    assert pc < acts.index(("details.rowmenu>summary", "."))
    h = pc_view.settings_card("T", _board(), now=NOW)
    assert 'title="빼 두기 (o)"' in _panel(h, "lap") and "(.)" not in h
    # 알림 줄의 선택자 `#sec-pc details.pmenu>summary` 가 실제 쪽에서 판 안 요약에 맞아야 한다 — 맞지 않으면 일반 `.` 줄이 이긴다.
    # 쪽 전체에서 `details.pmenu` 요약이 모두 `#sec-pc` 카드 안(알림 게이트 카드 앞)에 있다.
    import settings_page
    monkeypatch.setattr(pcs, "current_board", lambda now=None: _board())
    page = settings_page.render_page("T")
    lo, hi = page.index('<div class="card" id="sec-pc" '), page.index('id="sec-notify"')
    at = [m.start() for m in re.finditer(r'<details class="rowmenu pmenu"><summary', page)]
    assert at and all(lo < i < hi for i in at), (lo, hi, at)
    assert re.search(r'<summary class="pbtn" aria-haspopup="menu" title="빼 두기 \(o\)">', page[lo:hi])


def test_pcs_js_roots_on_both_screens():
    """한 파일이 현황 탭(`[data-pcs]`)과 설정 카드(`#sec-pc`)를 다 맡는다 — 설정은 열린 판(`.pc-ed:target`)에서 `o`·`Esc`."""
    import ui
    js = ui.PCS_JS
    assert "document.querySelector('[data-pcs]')" in js and "getElementById('sec-pc')" in js and ".pc-ed:target" in js
    assert "!cls.contains('hk-g') && !cls.contains('hinting')" in js and "location.replace('#sec-pc')" in js      # 셸의 Esc 를 안 뺏고 기록을 안 더한다
    assert "a.pc-end" in js and "a[href=\"#sec-pc\"]" in js            # 「그만」도 기록을 안 더한다(Minor 4)
    assert "'.pc-card'" in js and "location.hash" in js                 # 빼 둔 뒤 다시 그린 쪽에서 그 카드로(관찰 20228.17)
    import settings_page
    h = settings_page.render_page("T")
    assert js in h and h.index(js) > h.index('id="sec-pc"')


def test_card_lists_running_runs_and_menu_says_they_move():
    b = pcs.board([ROW], {"lap": _st()}, NOW, runs=[
        {"id": 1, "pc": "lap", "state": "running", "caller": "merge", "repo": "claude", "kind": "claude-test",
         "issue_id": 20228, "started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - 600))}])
    h = _card(_page(b), "lap")
    assert '<ul class="pruns">' in h and "claude claude-test · #20228 · 10분째" in h
    assert "도는 실행 1건은 다른 PC 로 옮긴다" in h


def test_card_runs_oldest_first_capped_at_three_and_no_runs_no_list():
    def run(i, age, issue):
        return {"id": i, "pc": "lap", "state": "running", "caller": "session", "repo": "r", "kind": "k", "issue_id": issue,
                "started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - age))}
    b = pcs.board([{**ROW, "slots": 6}], {"lap": _st()}, NOW, runs=[run(1, 60, 1), run(2, 900, None), run(3, 300, 3), run(4, 120, 4)])
    h = _card(_page(b), "lap")
    assert h.index("r k · 15분째") < h.index("r k · #3 · 5분째") < h.index("r k · #4 · 2분째")
    assert "#1 · 1분째" not in h and "… 그리고 1건" in h
    assert "pruns" not in _card(_page(_board()), "lap") and "도는 실행" not in _card(_page(_board()), "lap")


# ── 카드의 시험 줄(이슈 #2669) ─────────────────────────────────────────────

HEAVY = "<dt>무거운 시험</dt><dd><b>{}</b></dd>"


def _line(waiting=(), running=(), **kw):
    """`linestate.read` 꼴 — PC 이름은 이 파일의 `lap`."""
    return line_of(waiting=waiting, running=running, **kw)


def _run(**kw):
    kw.setdefault("pc", "lap")
    return run(**kw)


def _wait(**kw):
    kw.setdefault("can", ["lap"])
    kw.setdefault("cands", ["lap"])
    return row(**kw)


def _lined(line, board=None, **kw):
    return _page(_board() if board is None else board, line=line, **kw)


def test_running_pc_says_so():
    card = _card(_lined(_line(running=[_run()])), "lap")
    assert '<span class="st mut">' in card and "시험 도는 중" in card and "받는다</span>" not in card
    assert '<span class="msr" aria-hidden="true">progress_activity</span>시험 도는 중</span>' in card      # 멈춘 그림
    assert HEAVY.format("도는 중") in card


def test_idle_pc_keeps_the_word_and_is_empty():
    card = _card(_lined(_line()), "lap")
    assert "받는다" in card and HEAVY.format("비었다") in card and "pruns" not in card and "줄에서 보기" not in card


@pytest.mark.parametrize("running,word,free", [(False, "비었다", 1), (True, "도는 중", 0)])
def test_overloaded_pc_counts_as_empty_because_the_line_still_sends_work(running, word, free):
    board = pcs.board([ROW], {"lap": _st(load5_core=0.3, load15_core=1.8)}, NOW)
    assert {r["code"] for r in board[0]["reasons"]} == {"busy"}
    h = _lined(_line(running=[_run()] if running else []), board)
    card = _card(h, "lap")
    assert "과부하" in card and HEAVY.format(word) in card
    assert f'비어 있는 PC <b class="num">{free}</b>' in h, "요약의 합은 카드와 같은 PC 를 센다"
    assert f'<span class="fr">무거운 시험 {word}</span>' in h


def test_a_taken_out_pc_is_not_an_empty_one():
    board = pcs.board([{**ROW, "off_until": -1}], {"lap": _st()}, NOW)
    h = _lined(_line(), board)
    assert HEAVY.format("안 받는다") in _card(h, "lap") and '비어 있는 PC <b class="num">0</b>' in h
    assert '<span class="fr"></span>' in h                          # 앞의 상태 낱말이 이미 같은 말을 한다


@pytest.mark.parametrize("slots", [1, 2, 3, 4])
def test_a_pc_takes_one_whatever_number_was_saved(slots):
    """자리 수로 저장한 행도 하나로 센다 — 화면 어디에도 그 수가 안 나온다."""
    board = pcs.board([{**ROW, "slots": slots}], {"lap": _st()}, NOW)
    h = _lined(_line(), board)
    assert HEAVY.format("비었다") in _card(h, "lap") and '비어 있는 PC <b class="num">1</b>' in h
    card = pc_view.settings_card("T", board, now=NOW)
    assert 'name="slots" value="1" checked' in _panel(card, "lap") and not re.search(r"실행 \d", card)


def test_a_pc_that_does_not_take_heavy_tests_says_so():
    board = pcs.board([{**ROW, "slots": 0}], {"lap": _st()}, NOW)
    h = _lined(_line(), board)
    assert HEAVY.format("안 받는다") in _card(h, "lap") and '비어 있는 PC <b class="num">0</b>' in h
    assert '<span class="fr">무거운 시험 안 받는다</span>' in h
    card = pc_view.settings_card("T", board, now=NOW)
    assert 'name="slots" value="0" checked' in _panel(card, "lap") and card.count("무거운 시험 안 받는다") == 2      # 표의 행과 폰 목록


def test_a_pc_that_takes_nothing_says_so_in_every_place():
    board = pcs.board([{**ROW, "slots": 0, "jobs": "run", "session_slots": 0}], {"lap": _st()}, NOW)
    h = _lined(_line(), board)
    card = _card(h, "lap")
    assert pc_view.status(board[0]) == ("안 받는다", "pause_circle", "mut") and "받는다</span></div>" in card and "check_circle" not in card
    assert "무거운 시험을 안 받게 해 뒀다" in card and pc_view.hint("noheavy", board[0], NOW) in card
    assert '일을 받는 PC <b class="num">0</b> / 1' in h and "안 받는 PC — " in h and '<span class="fr"></span>' in h
    assert "무거운 시험을 안 받게 해 뒀다" in pc_view.settings_card("T", board, now=NOW)
    assert pc_view.trouble(board) == {"down": 0, "fix": 0}


def test_unread_line_leaves_the_total_unread_even_when_no_pc_takes():
    board = pcs.board([{**ROW, "off_until": -1}], {"lap": _st()}, NOW)
    assert '비어 있는 PC <b class="num">못 읽음</b>' in _lined({"unread": True}, board)


def test_running_lines_name_the_caller_issues_and_time():
    reqs = [{"id": q, "issue_id": i, "title": ""} for q, i in ((3247, 2645), (3248, 2647), (3249, 2644))]
    lead = merge(pc="lap", reqs=reqs, issue_ids=[2645, 2647, 2644], started=LINE_NOW - 9 * 60)
    called = _run(cls="batch", label="batch-gate develop", state="called", called=LINE_NOW - 20)
    card = _card(_lined(_line(running=[lead, called])), "lap")
    assert "<li>EdgeSquare 머지 3건 함께 · #2645 #2647 #2644 · 9분째</li>" in card
    assert "<li>EdgeSquare 배치 · 배치 게이트 · 시작하는 중</li>" in card


def test_waits_are_the_rows_this_pc_can_take_three_and_the_rest():
    rows = [_wait(issue_ids=[2650 + n], came=LINE_NOW - 240) for n in range(5)]
    rows.insert(0, _wait(issue_ids=[2600], can=["x1"]))
    card = _card(_lined(_line(waiting=rows)), "lap")
    assert '<li class="h">기다림 5건</li>' in card
    assert "<li><b>2번째</b> #2650 · 4분째</li>" in card and card.count("번째</b>") == 3 and "<li>외 2건</li>" in card
    assert '<a class="ln-go" href="/merge#line">줄에서 보기</a>' in card


def test_off_pc_counts_what_it_would_take_again():
    board = pcs.board([{**ROW, "off_until": -1}], {"lap": _st()}, NOW)
    rows = [_wait(can=["x1"], cands=["lap", "x1"]) for _ in range(5)] + [_wait(can=["x1"], cands=["x1"])]
    card = _card(_lined(_line(waiting=rows), board), "lap")
    assert '<li class="h">다시 쓰면 받을 기다림 5건</li>' in card and "번째</b>" not in card
    assert HEAVY.format("안 받는다") in card and "줄에서 보기" in card


def test_halted_line_drops_the_wait_list():
    card = _card(_lined(_line(waiting=[_wait()], halted=LINE_NOW - 600)), "lap")
    assert "<li>줄이 멈춰 있다</li>" in card and "번째</b>" not in card and "기다림 1건" not in card


def test_unread_line_says_so_instead_of_taking():
    h = _lined({"unread": True})
    card = _card(h, "lap")
    assert "못 읽음</span>" in card and ">sync</span>" in card and "받는다</span>" not in card
    assert "<b>못 읽음</b></dd>" in card and "CPU 기다림" in card and "비어 있는 PC <b class=\"num\">못 읽음</b>" in h
    off = _card(_lined({"unread": True}, pcs.board([{**ROW, "off_until": -1}], {"lap": _st()}, NOW)), "lap")
    assert "안 받는다" in off and "빼 둠" in _why(off)


def test_glance_and_summary_follow_the_line():
    h = _lined(_line(running=[_run()]))
    glance = h.split('<ul class="glance"', 1)[1].split("</ul>", 1)[0]
    assert "시험 도는 중" in glance and '<span class="fr"></span>' in glance and "spin" not in glance
    assert '비어 있는 PC <b class="num">0</b>' in h


def test_line_link_carries_the_address_prefix(monkeypatch):
    import config
    monkeypatch.setattr(config, "BASE_PATH", "/u/x")
    assert 'href="/u/x/merge#line"' in _lined(_line(running=[_run()]))


def test_route_hands_the_line_to_the_pc_tab(monkeypatch):
    import console
    monkeypatch.setattr(console, "_load_snapshot", lambda: None)
    monkeypatch.setattr(pcs, "current_board", lambda now=None: _board())
    with helpers.LiveConsole() as c:
        _code, body = c.get(pc_view.PATH)
    assert HEAVY.format("비었다") in _card(body, "lap")


# ── 트래픽 한도(이슈 #20768) ─────────────────────────────────────────────────

GB = 1 << 30
CAPS = {"net_cap_gb": 20, "net_hour_gb": 5}


def _traffic(day=21.3, hour=0.8, **kw):
    return {"day": int(day * GB), "hour": int(hour * GB), "since": None, "at": NOW, "top_day": None, "top_hour": None, **kw}


def _net_board(traffic, **over):
    return pcs.board([{**ROW, **over}], {"lap": {**_st(), "traffic": traffic}}, NOW)


def _kv(card, dt):
    m = re.search(r'<div class="kv"><dt>%s</dt><dd>(.*?)</dd></div>' % dt, card)
    assert m, dt
    return m.group(1)


def _net_lines(traffic, **over):
    card = _card(_page(_net_board(traffic, **over)), "lap")
    return _kv(card, "오늘 주고받은 양"), _kv(card, "최근 1시간")


def test_card_shows_the_traffic_against_its_caps():
    day, hour = _net_lines(_traffic(), **CAPS)
    assert day == '<b class="over">21.3</b> / 20 <span class="u">GB · 넘음</span>'       # 색만으로 말하지 않는다
    assert hour == '<b>0.8</b> / 5 <span class="u">GB</span>'
    day, hour = _net_lines(_traffic(day=1.5, hour=10.4), net_cap_gb=20, net_hour_gb=10, net_over="alert")
    assert day == '<b>1.5</b> / 20 <span class="u">GB</span>'
    assert hour == '<b class="over">10.4</b> / 10 <span class="u">GB · 넘음</span>'       # 알리기만이어도 넘은 것은 넘은 것이다


def test_card_traffic_without_a_cap_or_without_a_reading():
    assert _net_lines(_traffic(day=26.6, hour=0.8)) == ('<b>26.6</b> <span class="u">GB · 한도 없음</span>',
                                                        '<b>0.8</b> <span class="u">GB · 한도 없음</span>')
    for caps in ({}, CAPS):
        assert _net_lines(None, **caps) == ("<b>안 쟀음</b>", "<b>안 쟀음</b>")


def test_card_traffic_says_from_when_and_until_when():
    since, last = NOW - 3600, NOW - 700                        # 10분 넘게 묵었다
    day, hour = _net_lines(_traffic(day=1.5, since=since, at=last), **CAPS)
    assert f'{time.strftime("%H:%M", time.localtime(since))} 부터' in day
    assert f'{time.strftime("%H:%M", time.localtime(last))} 까지' in day
    assert "부터" not in hour and "까지" not in hour
    day, _hour = _net_lines(_traffic(day=1.5, at=NOW - 600), **CAPS)
    assert "까지" not in day and "부터" not in day


@pytest.mark.parametrize("ssh, tail", [("user@pc-a.example", ""), ("local", " · 세션은 계속 뜬다")])
def test_traffic_cap_reasons_say_what_comes_next(ssh, tail):
    why = _why(_card(_page(_net_board(_traffic(hour=10.4), ssh=ssh, net_cap_gb=20, net_hour_gb=10)), "lap"))
    assert "오늘 트래픽 한도를 넘었다 — 21.3 / 20 GB" in why and "1시간 트래픽 한도를 넘었다 — 10.4 / 10 GB" in why
    assert f'<span class="h">자정에 다시 받는다 · 도는 시험은 끝까지 간다 · 한도는 설정에서 바꾼다{tail}</span>' in why
    assert f'<span class="h">최근 1시간의 양이 한도 아래로 내려오면 다시 받는다 · 도는 시험은 끝까지 간다{tail}</span>' in why


def _inp(panel, name):
    m = re.search(r'<input[^>]*name="%s"[^>]*>' % name, panel)
    assert m, name
    return m.group(0)


def test_cap_fields_are_blank_for_an_old_pc_and_a_new_one():
    h = pc_view.settings_card("T", _board())
    for panel in (_panel(h, "lap"), _new_panel(h)):
        for name in ("net_cap_gb", "net_hour_gb"):
            got = _inp(panel, name)
            assert 'value=""' in got and 'placeholder="제한 없음"' in got and "required" not in got
            assert 'type="number"' in got and 'min="1"' in got and 'max="100000"' in got
        assert re.search(r'name="net_over" value="hold" checked', panel)
        assert panel.index('name="rank"') < panel.index('name="net_cap_gb"') < panel.index('name="net_hour_gb"') < panel.index(
            'name="net_over"') < panel.index('name="only_on_power"')
        for word in ("하루 트래픽 한도(GB)", "1시간 트래픽 한도(GB)", "한도를 넘으면", "알리고 새 일을 안 보낸다", "알리기만",
                     "받은 것과 보낸 것을 더한 양이다. 비우면 제한이 없다.", "최근 60분 동안 오간 양이다. 비우면 제한이 없다.",
                     "하루 한도와 1시간 한도에 함께 듣는다. 알림은 한도마다 하루 한 번이다. 도는 시험은 끝까지 가고, 하던 이슈는 다음 회차도 이 PC 에 뜬다"):
            assert word in panel, word
        assert "가장 많이 쓴" not in panel
        got = _inp(panel, "net_max_mbps")
        assert 'value=""' in got and 'placeholder="제한 없음"' in got and 'min="1"' in got and 'max="100000"' in got and "required" not in got
        assert panel.index('name="net_hour_gb"') < panel.index('name="net_max_mbps"') < panel.index('name="net_over"')
        assert "최대 속도(Mbps)" in panel and "그 PC 에서 관리자 명령을 한 번 쳐야 듣는다" in panel
    assert "required" in _inp(_new_panel(h), "rank")


def test_cap_fields_keep_the_saved_value_and_show_the_week_top():
    traffic = _traffic(top_day=["2026-12-24", 71 * GB], top_hour=["2026-12-24", int(33.2 * GB)])
    h = _panel(pc_view.settings_card("T", _net_board(traffic, net_cap_gb=20, net_hour_gb=5, net_over="alert")), "lap")
    assert 'value="20"' in _inp(h, "net_cap_gb") and 'value="5"' in _inp(h, "net_hour_gb")
    assert re.search(r'name="net_over" value="alert" checked', h)
    assert "비우면 제한이 없다. 최근 7일 가운데 가장 많이 쓴 날은 12-24 의 71.0 GB 다" in h
    assert "비우면 제한이 없다. 최근 7일 가운데 가장 많이 쓴 1시간은 12-24 의 33.2 GB 다" in h


def test_settings_list_says_the_caps():
    assert pc_view._on_cells(ROW) == pc_view._on_cells({**ROW, "net_cap_gb": 0, "net_over": "alert"}) == ["가끔 켬"]
    assert pc_view._on_cells({**ROW, **CAPS, "net_over": "hold"}) == ["가끔 켬", "하루 20 GB", "1시간 5 GB"]
    assert pc_view._on_cells({**ROW, "net_hour_gb": 5, "net_over": "alert"}) == ["가끔 켬", "1시간 5 GB", "넘으면 알리기만"]


# ── 최대 속도(이슈 #20768) ─────────────────────────────────────────────────

def _top(net, want=20, version=12, st=None, **over):
    st = {**_st(), "traffic": None} if st is None else st
    if st.get("sample") is not None:
        st = {**st, "sample": {**st["sample"], "version": version, "net_max": net}}
    return _card(_page(pcs.board([{**ROW, "net_max_mbps": want, **over}], {"lap": st}, NOW)), "lap")


def _nm(**kw):
    return {"set": 20, "by": "tower", "unit": True, "ver": 1, "on": 20, "why": "", "what": "", **kw}


def test_card_shows_the_max_speed_that_is_applied():
    card = _top(_nm())
    assert _kv(card, "최대 속도") == "<b>20 Mbps</b>"
    assert card.index("<dt>최근 1시간</dt>") < card.index("<dt>최대 속도</dt>") and 'class="ck"' not in card


def test_card_shows_why_the_max_speed_is_not_applied_and_the_command():
    card = _top(_nm(unit=False, on=0))
    assert _kv(card, "최대 속도") == '<b class="over">20 Mbps</b> <span class="u">아직 안 걸림</span>'
    assert ('<ul class="ck"><li class="no"><p>속도를 묶는 관리자 프로그램이 이 PC 에 없다. 이 PC 에서 아래 명령을 한 번 친다</p>'
            '<code class="cmd">sudo python3 ~/.local/share/watchdog-pc/pcagent.py net-max-install</code></li></ul>') in card
    card = _top(_nm(why="error", what="<b>x", on=0))
    assert '<li class="no"><p>거는 데 실패했다: &lt;b&gt;x. 30초마다' in card and "journalctl -u watchdog-netmax" in card


def test_card_max_speed_without_a_reading():
    for card in (_top(None), _top("garbage"), _top(_nm(), st={"kind": "conn", "err": "", "at": NOW, "last_ok_at": None,
                                                              "sample": None, "hist": [], "traffic": None})):
        assert _kv(card, "최대 속도") == '<b>20 Mbps</b> <span class="u">안 쟀음</span>'
    assert "<dt>최대 속도</dt>" not in _top(_nm(on=0, set=0), want=0) and "<dt>최대 속도</dt>" not in _top(None, want=0)


def test_delete_box_says_the_max_speed_stays_on_a_pc_that_is_off():
    h = _panel(pc_view.settings_card("T", pcs.board([{**ROW, "net_max_mbps": 35}], {}, NOW)), "lap")
    assert "최대 속도(35 Mbps)도 함께 푼다" in h and "sudo python3 /usr/local/sbin/watchdog-netmax net-max-remove" in h
    assert "net-max-remove" not in _panel(pc_view.settings_card("T", pcs.board([ROW], {}, NOW)), "lap")


def test_card_shows_a_limit_left_after_clearing(monkeypatch):
    monkeypatch.setattr(pcs, "net_max_owner", lambda: _nm()["by"])
    assert _kv(_top(_nm(), want=0), "최대 속도") == '<b class="over">20 Mbps</b> <span class="u">비웠는데 아직 걸려 있음</span>'


def test_settings_list_and_form_say_the_max_speed():
    assert pc_view._on_cells({**ROW, "net_max_mbps": 20}) == ["가끔 켬", "최대 20 Mbps"]
    assert pc_view._on_cells({**ROW, **CAPS, "net_max_mbps": 20, "net_over": "alert"}) == ["가끔 켬", "하루 20 GB", "1시간 5 GB", "넘으면 알리기만", "최대 20 Mbps"]
    h = _panel(pc_view.settings_card("T", pcs.board([{**ROW, "net_max_mbps": 35}], {}, NOW)), "lap")
    assert 'value="35"' in _inp(h, "net_max_mbps")
