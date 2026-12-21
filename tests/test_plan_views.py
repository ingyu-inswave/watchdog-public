"""일정 화면의 보기 층(이슈 #2348 판 3) — 나눔 단추, 첫 보기 기억, 폰 기억 스크립트, 보기 실패 격리.

진짜 달력 보기는 google 시험이 잰다.
"""
import re

import plan
import plugin_registry
import tracker

CAL = ("month", "week", "day")
_LAB = {"month": "월", "week": "주", "day": "일"}


def _views(*keys, boom=()):
    def mk(k):
        def render(token, q, today=None):
            if k in boom:
                raise RuntimeError("일부러")
            return f'<div class="fakeview" data-k="{k}" data-off="{(q.get("off") or [""])[0]}"></div>'
        return plugin_registry.View("fake", k, _LAB[k], render)
    return [mk(k) for k in keys]


def _setting(key):
    conn = tracker.connect()
    try:
        return tracker.setting_get(conn, key, "")
    finally:
        conn.close()


def test_no_views_is_gantt_only_without_segments():
    html = plan.render_page("tok", today="2026-08-16")
    assert "data-seg=" not in html and "wf-seg" not in html and "fakeview" not in html
    assert "/plan?tab=scan" in html                       # ⋯ 진단은 남는다
    assert "순서가 곧 계획" not in html                    # 부제는 없다


def test_segments_follow_registration_with_gantt_last():
    bar = plan.view_bar("week", _views(*CAL))
    assert re.findall(r'data-seg="(\w+)"', bar) == ["month", "week", "day", "gantt"]
    assert re.findall(r'aria-current="page">(?:<span class="msr" aria-hidden="true">check</span>)?([^<]+)<', bar) == ["주"]
    assert 'class="chips wf-seg" data-tabs data-viewbar role="navigation" aria-label="보기"' in bar
    assert "rowmenu" not in bar                           # ⋯ 은 간트 보기에만


def test_segment_desktop_href_remembers_and_phone_href_does_not():
    bar = plan.view_bar("month", _views(*CAL), keep="&amp;src=work%2Cissue")
    segs = re.findall(r'href="([^"]+)" data-seg="(\w+)" data-phone-href="([^"]+)"', bar)
    assert [k for _d, k, _p in segs] == ["month", "week", "day", "gantt"]
    for desk, k, phone in segs:
        assert desk == f"/plan?view={k}&amp;remember=1&amp;src=work%2Cissue"
        assert phone == f"/plan?view={k}&amp;src=work%2Cissue"


def test_default_is_week_and_tab_choice_is_remembered():
    v = _views(*CAL)
    assert 'data-k="week"' in plan.render_page("tok", views=v)
    plan.render_page("tok", view_raw="month", remember_raw="1", views=v)
    assert _setting(plan.VIEW_KEY) == "month"
    assert 'data-k="month"' in plan.render_page("tok", views=v)
    plan.render_page("tok", view_raw="day", views=v)      # remember 없는 주소는 기억을 안 덮는다
    assert _setting(plan.VIEW_KEY) == "month"


def test_legacy_calendar_memory_is_read():
    conn = tracker.connect()
    tracker.setting_set(conn, plan.LEGACY_VIEW_KEY, "day")
    conn.close()
    assert plan.view_pref("", CAL) == "day"


def test_remembered_calendar_view_with_no_views_is_gantt():
    conn = tracker.connect()
    tracker.setting_set(conn, plan.VIEW_KEY, "week")
    conn.close()
    assert plan.view_pref("", ()) == plan.GANTT
    assert plan.view_pref("week", ()) == plan.GANTT
    html = plan.render_page("tok", view_raw="week", q={"view": ["week"]})
    assert "data-seg=" not in html and "fakeview" not in html


def _seg(html):
    """나눔 단추 줄만 — 셸 서브탭도 `aria-current` 를 달아(`ui._subchip`, `ui.py:1107`) 화면 전체로 세면 섞인다."""
    s = html[html.index('class="chips wf-seg"'):]
    return s[:s.index("</div>")]


def test_scan_lights_gantt_and_links_back():
    html = plan.render_page("tok", tab="scan", views=_views(*CAL))
    assert re.findall(r'aria-current="page">(?:<span class="msr" aria-hidden="true">check</span>)?([^<]+)<', _seg(html)) == ["간트"]
    assert 'href="/plan?view=gantt">← 간트로</a>' in html and "fakeview" not in html


def test_off_reaches_the_view_and_gantt_ignores_it():
    html = plan.render_page("tok", view_raw="week", q={"off": ["2"]}, views=_views(*CAL))
    assert 'data-k="week" data-off="2"' in html
    assert "fakeview" not in plan.render_page("tok", view_raw="gantt", q={"off": ["2"]}, views=_views(*CAL))


def test_gantt_and_scan_have_box_calendar_not():
    """필터 칸(이슈 #20485 판단 56·59) — 간트·진단에만 서고, 월·주·일 달력 보기는 칸도 `q` 도 안 읽는다."""
    conn = tracker.connect()
    a = tracker.create(conn, "[분산DB] 클러스터 설정", size="M")
    b = tracker.create(conn, "[분산DB] 노드 합류", size="M")
    c = tracker.create(conn, "제외한 일", size="M")
    tracker.set_sched(conn, c, "off")
    x = tracker.create(conn, "웹탑 교육 액션 4건", size="M")
    y = tracker.create(conn, "웹탑 교육 액션 2건", size="M")
    conn.close()
    g = plan.render_page("tok", today="2026-08-16", q={"q": ["노드"]}, views=_views(*CAL), view_raw="gantt")
    assert 'placeholder="번호·제목 필터"' in g and 'value="노드"' in g and 'data-unit="이슈"' in g and 'data-pact="find"' in g
    assert 'data-wd-total-all="5"' in g and g.count('<div class="gantt" data-start=') == 1 and g.count(' data-wd-rows>') == 1 and "_wdRowFind" in g
    rows = re.findall(r'<div class="row[^"]*"[^>]*data-title="([^"]*)" data-ids="(\d+)" data-at="(\d+)"', g)
    assert sorted(int(r[2]) for r in rows) == sorted([a, b, c, x, y]) and all(r[1] == r[2] for r in rows)
    assert f'data-title="#{b} [분산DB] 노드 합류"' in g
    assert re.search(r'<details class="gsec"[^>]*data-wd-fgroup', g), "끝난 것 접이는 거르는 동안 열린다"
    # 폰 ＋ 「필터 칸」 — 달력은 오늘 칸이다
    assert re.search(r'data-pact="find"', g) and ("필터 칸" in g)
    for v in CAL:
        h = plan.render_page("tok", today="2026-08-16", q={"q": ["노드"]}, views=_views(*CAL), view_raw=v)
        assert "data-wd-fbox" not in h and "data-wd-rows" not in h and 'data-pact="find"' not in h and "필터 칸" not in h
        assert f'data-k="{v}"' in h
    sc = plan.render_page("tok", tab="scan", q={"q": ["분산"]}, views=_views(*CAL))
    assert 'placeholder="번호·제목 필터"' in sc and 'value="분산"' in sc and sc.count('<div data-wd-rows>') == 1
    assert re.search(r'data-title="#%d [^"]*" data-ids="%d %d" data-at="pair-%d-%d"' % (x, x, y, x, y), sc), "쌍 하나가 한 줄"
    assert 'data-at="grp-' in sc and sc.count('<div class="card" data-wd-fgroup>') == 3


def test_empty_gantt_has_no_box_and_no_find_act():
    h = plan.render_page("tok", today="2026-08-16")
    assert "data-wd-fbox" not in h and 'data-pact="find"' not in h


def test_view_render_failure_is_isolated():
    html = plan.render_page("tok", view_raw="week", views=_views(*CAL, boom=("week",)))
    assert "보기 조회 실패" in html and "일부러" in html
    assert 'data-seg="gantt"' in html


def test_phone_script_only_with_views_and_never_on_scan():
    js = plan._phone_view_js("week", CAL)
    assert "(max-width:1179px) and (pointer:coarse)" in js and plan.PHONE_VIEW_KEY in js
    assert "CUR='week'" in js and "q.has('tab')" in js and "q.has('view')" in js
    assert '"gantt"' in js and "v='day'" in js
    assert "a.setAttribute('href',a.getAttribute('data-phone-href'));" in js
    assert plan.PHONE_VIEW_KEY in plan.render_page("tok", views=_views(*CAL))
    assert plan.PHONE_VIEW_KEY not in plan.render_page("tok")
    assert plan.PHONE_VIEW_KEY not in plan.render_page("tok", tab="scan", views=_views(*CAL))


def test_phone_query_is_the_same_as_the_sheet_script():
    """폰 판정은 `web/sheet.js`·rowpanel 과 같은 질의여야 한다(판 3 에서 옛 달력 시험 `test_cal_2308` 에서 옮겨 왔다)."""
    import os
    q = "(max-width:1179px) and (pointer:coarse)"
    sheet = open(os.path.join(os.path.dirname(plan.__file__), "web", "sheet.js"), encoding="utf-8").read()
    assert q in sheet and q in plan._phone_view_js("week", CAL)


def test_console_route_passes_registry_views(monkeypatch):
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(plugin_registry, "SCREEN_VIEWS", {"/plan": _views(*CAL)})
    with LiveConsole() as c:
        code, html = c.get("/plan?view=day&off=1")
    assert code == 200 and 'data-k="day" data-off="1"' in html


# ── 간트·달력 보기에서 들어갔다 돌아오는 자리(판 3 최종 리뷰 Important 1) ─────────────────────
# 판 3 전에는 맨 `/plan` 이 늘 간트라 간트 폼의 `back=/plan` 이 같은 주소로 돌아왔다. 지금 맨 `/plan` 은 기억한 보기(없으면
# 데스크톱 「주」)라, 간트에서 「제외」를 누르면 달력으로 떨어지고 폰은 두 번 그리며 스크롤(`web/scroll_keep.js` — 경로+질의
# 열쇠)을 잃는다. 간트는 `view=gantt` 를 실은 주소로 돌아오고, 나눔 단추의 `remember=1` 은 적은 뒤 주소에서 빠진다.

def _gantt_issue(title="간트 행", days=2.0):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, title, size="M")
        conn.commit()
        if days:
            tracker.set_plan_days(conn, iid, days)
    finally:
        conn.close()
    return iid


def _sched_backs(html, iid):
    forms = re.findall(rf'<form(?: class="pdays")? method="post" action="/issues/{iid}/sched">(.*?)</form>', html, re.S)
    return [re.search(r'name="back" value="([^"]*)"', f).group(1) for f in forms]


def test_gantt_forms_and_issue_links_return_to_gantt_with_tails():
    import html as htmlmod
    import urllib.parse

    import issues
    iid = _gantt_issue()
    html = plan.render_page("tok", today="2026-08-16", cap_raw="1.5", view_raw="gantt",
                            q={"view": ["gantt"], "src": ["issue,done"], "cap": ["1.5"]}, views=_views(*CAL))
    want = "/plan?view=gantt&src=issue%2Cdone&cap=1.5"
    backs = [htmlmod.unescape(b) for b in _sched_backs(html, iid)]
    assert len(backs) == 3 and set(backs) == {want}          # 기간 칸·「제외」·「✋해제」
    assert issues.safe_back(want) == want                    # 허용목록이 그대로 통과시킨다
    hrefs = re.findall(rf'href="(/issues/{iid}\?back=[^"]*)"', html)
    assert len(hrefs) == 2                                    # 번호·제목
    for h in hrefs:
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(htmlmod.unescape(h)).query)
        assert q == {"back": [want]}                          # 꼬리의 `&` 가 상세 주소의 최상위 질의로 쪼개지지 않는다
    assert f"?back=/plan\"" not in html


def test_gantt_back_without_views_or_tails_is_plain_gantt():
    """플러그인을 끈 설치(보기 없음) — `view=gantt` 는 늘 유효한 보기라 그대로 간트로 돌아온다."""
    iid = _gantt_issue()
    html = plan.render_page("tok", today="2026-08-16")
    assert set(_sched_backs(html, iid)) == {"/plan?view=gantt"}
    assert f'href="/issues/{iid}?back=/plan%3Fview%3Dgantt">#{iid}</a>' in html
    assert plan.view_pref("gantt", ()) == plan.GANTT


def test_scan_page_keeps_its_own_back():
    """진단 쪽(`tab=scan`)은 이번 고침 밖이다 — 간트 행이 없고 「← 간트로」 한 줄만 간트를 가리킨다."""
    _gantt_issue(days=0)
    html = plan.render_page("tok", tab="scan", views=_views(*CAL))
    assert "back=/plan%3Fview%3Dgantt" not in html and 'name="back" value="/plan?view=gantt' not in html
    assert 'href="/plan?view=gantt">← 간트로</a>' in html


def test_remember_is_written_then_dropped_from_the_address(monkeypatch):
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(plugin_registry, "SCREEN_VIEWS", {"/plan": _views(*CAL)})
    with LiveConsole() as c:
        code, loc, _b = c.get_raw("/plan?view=gantt&remember=1&src=issue%2Cdone&cap=1.5")
        assert (code, loc) == (302, "/plan?view=gantt&src=issue%2Cdone&cap=1.5")   # 나머지는 원문 그대로·순서 그대로
        assert _setting(plan.VIEW_KEY) == "gantt"
        code, loc, _b = c.get_raw("/plan?view=day&remember=1")
        assert (code, loc) == (302, "/plan?view=day") and _setting(plan.VIEW_KEY) == "day"
        code, loc, _b = c.get_raw("/plan?remember=1")
        assert (code, loc) == (302, "/plan") and _setting(plan.VIEW_KEY) == "day"
        code, loc, _b = c.get_raw("/plan?tab=scan&remember=1")                 # 진단은 기억을 안 건드린다
        assert (code, loc) == (302, "/plan?tab=scan") and _setting(plan.VIEW_KEY) == "day"
        code, _loc, html = c.get_raw("/plan?view=week")                         # 표식 없는 주소는 그대로 그린다
        assert code == 200 and 'data-k="week"' in html and _setting(plan.VIEW_KEY) == "day"


def test_remember_with_no_views_drops_the_mark_and_keeps_gantt(monkeypatch):
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(plugin_registry, "SCREEN_VIEWS", {})
    with LiveConsole() as c:
        code, loc, _b = c.get_raw("/plan?view=week&remember=1")
    assert (code, loc) == (302, "/plan?view=week") and _setting(plan.VIEW_KEY) == ""


def test_desktop_week_memory_enters_gantt_and_a_form_returns_there(monkeypatch):
    """양 상태 — 기억이 「주」인 데스크톱이 나눔 단추로 간트에 들어가 「제외」를 누르면 같은 간트 주소로 돌아온다."""
    import html as htmlmod
    import urllib.parse

    import console
    import issues
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(plugin_registry, "SCREEN_VIEWS", {"/plan": _views(*CAL)})
    conn = tracker.connect()
    tracker.setting_set(conn, plan.VIEW_KEY, "week")
    conn.close()
    iid = _gantt_issue(days=0)
    with LiveConsole() as c:
        _code, html = c.get("/plan")
        seg = re.search(r'href="([^"]+)" data-seg="gantt"', html).group(1)
        code, loc, _b = c.get_raw(htmlmod.unescape(seg))
        assert code == 302 and loc == "/plan?view=gantt"
        _code, html = c.get(loc)
    off = [f for f in re.findall(rf'<form method="post" action="/issues/{iid}/sched">(.*?)</form>', html, re.S)
           if 'value="off"' in f][0]
    fields = urllib.parse.parse_qs(urllib.parse.urlencode(
        dict(re.findall(r'name="([^"]+)" value="([^"]*)"', htmlmod.unescape(off)))))
    code, _b, back = issues.handle_sched(iid, fields)
    assert (code, back) == (302, loc)


def test_phone_gantt_address_is_the_form_back():
    """양 상태(폰) — 폰 나눔 단추 주소(`data-phone-href`)와 간트 폼이 돌아올 주소가 글자까지 같다. 그 주소엔 `view` 가 있어
    폰 기억 스크립트가 다시 바꿔 열지 않고(두 번 그리기 없음), 스크롤 열쇠(경로+질의)도 맞는다."""
    import html as htmlmod
    import urllib.parse
    iid = _gantt_issue()
    html = plan.render_page("tok", today="2026-08-16", cap_raw="1.5", view_raw="gantt",
                            q={"view": ["gantt"], "src": ["issue,done"], "cap": ["1.5"]}, views=_views(*CAL))
    phone = htmlmod.unescape(re.search(r'data-seg="gantt" data-phone-href="([^"]+)"', html).group(1))
    assert {htmlmod.unescape(b) for b in _sched_backs(html, iid)} == {phone}
    assert "view" in urllib.parse.parse_qs(urllib.parse.urlsplit(phone).query)
    assert "if(q.has('view')||q.has('tab'))return;" in plan._PHONE_VIEW_JS


def test_scan_stale_checkboxes_sit_in_filterable_rows():
    """정체 재고의 체크 칸은 필터가 숨기는 행(`data-title`) 안에, 폼째 목록 뿌리(`data-wd-rows`) 안에 선다 — 그래야 web/rowfind.js 가 숨은 행의
    체크를 제출에서 뺀다(이슈 #20485 I2: 안 보이는 이슈가 「체크한 것 닫기」에 실려 나가던 결함)."""
    conn = tracker.connect()
    ids = [tracker.create(conn, t, size="M") for t in ("옛 일 가", "옛 일 나")]
    conn.execute("UPDATE issue SET updated='2020-01-01T00:00:00' WHERE id IN (%s)" % ",".join(str(i) for i in ids))
    conn.commit()
    conn.close()
    sc = plan.render_page("tok", tab="scan", q={"q": ["가"]}, views=_views(*CAL))
    root = sc[sc.index('<div data-wd-rows>'):]
    boxes = re.findall(r'<div class="row"([^>]*)><label[^>]*><input type="checkbox" name="sids" value="(\d+)"', root)
    assert sorted(int(v) for _a, v in boxes) == sorted(ids)
    assert all(f'data-title="#{v} ' in a and f'data-at="{v}"' in a for a, v in boxes), "체크 칸은 자기 행(제목·열쇠가 달린) 안에 선다"
