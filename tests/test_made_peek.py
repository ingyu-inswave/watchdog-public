"""만든 순의 가벼운 판과 이전·다음(이슈 #2344 판 2, 판단 18·19·20·21·36·42, r1 점검 문항 6·8·9·14·28·29).

- 재료(`tracker.peek`·`recent_reports`): 최근 리포트 셋 + 리포트 수, 열린 결정과 밀어 둔 것, 보관 경계, 앞 이슈.
- 조각(`made_view.render_peek`, `GET /issues/<id>/peek`): 상태 줄(「밀어 둔 결정 n」·「결정 답 기다림 n」), 결정 덩이, 리포트 덩이
  (셋 · 넷 이상이면 「모두」 줄 · 리포트 없이 끝남), 이슈 덩이(대화 보기 · 이슈 열기 · 앞 이슈), 없는 이슈 404.
- 차례별 패널(`/issues/<id>/panel`)의 리포트 덩이 — 같은 그리는 함수, 상태 글 아래.
- 화면 스크립트(`web/made.js`)는 글 그물만 — 행동은 진짜 브라우저(Playwright)로 쟀다.
"""
import datetime as dt
import html
import re

import pytest
from helpers import LiveConsole, new_issue

import flow_view as fv
import made_view as mv
import sessionlist as sl
import tracker
import ui

TODAY = "2026-12-04"


def _issue(conn, title, *, state="open", reports=0, end="", parent=None, archived=None, created="2026-12-01T09:00:00"):
    iid = new_issue(conn, title)
    conn.execute("UPDATE issue SET state=?, created=?, end_kind=?, parent_id=?, archived_until=? WHERE id=?",
                 (state, created, end, parent, archived, iid))
    if state == "done":
        conn.execute("UPDATE issue SET done_at=? WHERE id=?", ("2026-12-03T10:30:00", iid))
    if state == "doing":
        conn.execute("UPDATE issue SET started_at=? WHERE id=?", ("2026-12-04T08:15:00", iid))
    for k in range(reports):
        conn.execute("INSERT INTO issue_report(issue_id, title, created) VALUES (?,?,?)",
                     (iid, f"리포트 {k + 1}", f"2026-12-0{k % 3 + 1}T1{k % 10}:00:00"))
    conn.commit()
    return iid


def _decision(conn, iid, title, *, deferred=False):
    did = tracker.add_decision(conn, iid, title=title, body="")
    if deferred:
        tracker.defer_decision(conn, did, True)
    conn.commit()
    return did


def _peek(iid):
    code, h = mv.render_peek(iid, today=TODAY)
    assert code == 200
    return h


def _lines(h):
    """판 줄 — (href, 아이콘, 글, 오른쪽 작은 글)."""
    return [(html.unescape(a), ic, html.unescape(t), html.unescape(tm or "")) for a, ic, t, tm in re.findall(
        r'<a class="pk-line[^"]*" href="([^"]+)"><span class="msr" aria-hidden="true">([a-z_0-9]+)</span>'
        r'<span class="pk-lt">([^<]*)</span>(?:<span class="pk-tm">([^<]*)</span>)?</a>', h)]


# ── 재료 ─────────────────────────────────────────────────────────────────────

def test_recent_reports_and_count():
    conn = tracker.connect()
    try:
        a = _issue(conn, "다섯", reports=5)
        b = _issue(conn, "없음")
        rows, n = tracker.recent_reports(conn, a)
        assert n == 5 and [r["title"] for r in rows] == ["리포트 5", "리포트 4", "리포트 3"]
        assert set(rows[0]) == {"id", "title", "created"}
        assert tracker.recent_reports(conn, b) == ([], 0)
    finally:
        conn.close()


def test_peek_data_decisions_parent_and_archive_edge():
    conn = tracker.connect()
    try:
        par = _issue(conn, "앞 이슈 <원>")
        iid = _issue(conn, "판 견본", state="doing", reports=1, parent=par)
        _decision(conn, iid, "A 로 갈까")
        _decision(conn, iid, "밀어 둔 물음", deferred=True)
        answered = _decision(conn, iid, "답한 물음")
        conn.execute("UPDATE issue_decision SET state='answered' WHERE id=?", (answered,))
        conn.commit()
        d = tracker.peek(conn, iid, today=TODAY)
        assert d["st"] == "doing" and d["report_count"] == 1 and d["parent"] == {"id": par, "title": "앞 이슈 <원>"}
        assert [(x["title"], x["deferred"]) for x in d["decisions"]] == [("A 로 갈까", False), ("밀어 둔 물음", True)]
        # 보관 경계 — `archived_until > 오늘` 이면 보관, 오늘이면 대기(made_rows 와 같다)
        arch = _issue(conn, "보관", archived="2026-12-05")
        back = _issue(conn, "오늘 돌아옴", archived=TODAY)
        assert tracker.peek(conn, arch, today=TODAY)["st"] == "arch"
        assert tracker.peek(conn, back, today=TODAY)["st"] == "open"
        assert tracker.peek(conn, 999999, today=TODAY) is None
    finally:
        conn.close()


# ── 조각 ─────────────────────────────────────────────────────────────────────

def test_peek_status_line_and_decision_lines():
    conn = tracker.connect()
    try:
        iid = _issue(conn, "결정 둘", state="doing")
        _decision(conn, iid, "밀어 둔 <물음>", deferred=True)
        _decision(conn, iid, "답 기다리는 물음")
        _decision(conn, iid, "또 하나")
    finally:
        conn.close()
    h = _peek(iid)
    assert h.startswith(f'<div class="pk" data-pk="{iid}" data-title="결정 둘">')
    t2 = re.search(r'<div class="pk-t2">(.*?)</div>', h).group(1)
    assert t2 == ('<b class="mv-acc">진행</b> · <b class="mv-mut">밀어 둔 결정 1</b> · <b class="mv-wrn">결정 답 기다림 2</b>'
                  ' · 08:15 시작 · 12-01 09:00 만듦')
    assert '<h3 class="pk-sh">결정 <span class="pk-c">3</span></h3>' in h
    decs = [x for x in _lines(h) if x[0].endswith("#idec")]
    assert decs == [(f"/issues/{iid}#idec", "snooze", "밀어 둔 <물음>", "밀어 둠 · 답하기"),
                    (f"/issues/{iid}#idec", "contact_support", "답 기다리는 물음", "답하기"),
                    (f"/issues/{iid}#idec", "contact_support", "또 하나", "답하기")]
    assert "<물음>" not in h                                                 # 제목은 이스케이프
    assert '<div class="pk-navs" data-pk-navs></div>' in h                   # 꺾쇠·닫기 자리(web/made.js 가 채운다)


def test_peek_three_reports_then_all_line_and_issue_lines():
    conn = tracker.connect()
    try:
        par = _issue(conn, "앞서 한 일")
        three = _issue(conn, "셋", state="done", reports=3, end="완료", parent=par)
        five = _issue(conn, "다섯", state="done", reports=5)
    finally:
        conn.close()
    h = _peek(three)
    reps = [x for x in _lines(h) if "/report/" in x[0]]
    assert [(x[1], x[2]) for x in reps] == [("description", "리포트 3"), ("description", "리포트 2"),
                                            ("description", "리포트 1")]
    assert all(re.fullmatch(rf"/issues/{three}/report/\d+", x[0]) for x in reps)
    assert reps[0][3] == "12-03 12:00"                                       # 시각 — 올해면 MM-DD HH:MM
    assert "모두 — 이슈 상세" not in h and "리포트 없이" not in h
    assert '<h3 class="pk-sh">리포트 <span class="pk-c">3</span></h3>' in h
    tail = _lines(h)[-3:]
    assert tail == [(f"/issues/{three}/talk", "forum", "대화 보기", ""), (f"/issues/{three}#info", "article", "이슈 열기", ""),
                    (f"/issues/{par}", "article", f"앞 이슈 #{par} 앞서 한 일", "")]
    # 끝난 까닭 「완료」는 머리 줄에 안 쓴다(문항 12)
    assert re.search(r'<div class="pk-t2"><b class="mv-ok">끝남</b> · 12-03 10:30 끝남 · 12-01 09:00 만듦</div>', h)
    h5 = _peek(five)
    assert len([x for x in _lines(h5) if "/report/" in x[0]]) == 3
    allx = [x for x in _lines(h5) if x[2].startswith("리포트 5개")]
    assert allx == [(f"/issues/{five}#docs", "format_list_bulleted", "리포트 5개 모두 — 이슈 상세", "")]
    assert 'class="pk-line pk-acc" href="/issues/%d#docs"' % five in h5
    assert "앞 이슈" not in h5


def test_peek_done_without_report_says_why():
    conn = tracker.connect()
    try:
        a = _issue(conn, "인계로 끝", state="done", end="인계")
        b = _issue(conn, "까닭 없이 끝", state="done")
        c = _issue(conn, "대기", state="open")
        d = _issue(conn, "보관", archived="2026-12-20")
    finally:
        conn.close()
    assert '<p class="pk-note">리포트 없이 끝났다 — 끝난 까닭 「인계」</p>' in _peek(a)
    assert "끝남 · 인계" in _peek(a)
    assert '<p class="pk-note">리포트 없이 끝났다</p>' in _peek(b)
    assert "pk-rb" not in _peek(c) and "리포트" not in _peek(c)
    hd = _peek(d)
    assert '<b class="mv-mut">보관</b> · 12-20 까지 보관' in hd and "inventory_2" in hd


def test_reports_block_is_one_function():
    assert mv.reports_block(5, [], 0, "open", "", TODAY) == ""
    got = mv.reports_block(5, [{"id": 9, "title": "t", "created": TODAY + "T10:00:00"}], 1, "done", "", TODAY)
    assert got.startswith('<div class="pk-rb"><h3 class="pk-sh">리포트') and 'href="/issues/5/report/9"' in got
    assert '<span class="pk-tm">10:00</span>' in got                         # 오늘이면 시각만


def test_peek_unknown_is_404_same_root():
    code, h = mv.render_peek(987654, today=TODAY)
    assert code == 404 and h.startswith('<div class="pk" data-pk="987654" data-missing>')
    assert "#987654 를 찾지 못했다" in h and "data-pk-navs" in h


def test_peek_route():
    conn = tracker.connect()
    try:
        iid = _issue(conn, "라우트", state="done", reports=1)
    finally:
        conn.close()
    with LiveConsole() as con:
        s, body = con.get(f"/issues/{iid}/peek")
        assert s == 200 and body.startswith(f'<div class="pk" data-pk="{iid}"') and "<html" not in body
        s, body = con.get("/issues/987654/peek")
        assert s == 404 and 'data-missing' in body
        s, body = con.get("/issues/made/rows?offset=0")                     # 조각 길은 그대로
        assert s == 200 and 'data-pane="made"' in body


# ── 쪽: 판 자리 ───────────────────────────────────────────────────────────────

def test_page_has_side_slot_outside_the_pane_root_and_made_js():
    conn = tracker.connect()
    try:
        _issue(conn, "쪽")
    finally:
        conn.close()
    h = mv.render_page({"view": ["made"], "sel": ["12"]}, today=TODAY)
    cols = h.index('<div class="mv-cols" data-mv-cols>')
    root = h.index('<div class="mv" data-pane="made"')
    side = h.index('<aside class="mv-side" data-mv-side hidden')
    assert cols < root < side and 'data-sel="12"' in h
    assert h.index(ui.MADELIST_JS[:60]) < h.index(ui.ISSUEFIND_JS[:60]) < h.index(ui.MADE_JS[:60])


# ── 차례별 패널 ───────────────────────────────────────────────────────────────

@pytest.fixture
def no_sessions(monkeypatch):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


def test_flow_panel_has_report_block_under_status(no_sessions):
    conn = tracker.connect()
    try:
        iid = _issue(conn, "패널 리포트", state="doing", reports=4)
        quiet = _issue(conn, "리포트 없는 진행", state="doing")
    finally:
        conn.close()
    _code, h = fv.render_panel("TOK", iid, now=dt.datetime(2026, 12, 4, 15, 0))
    stage, block = h.index('<div class="wf-stage'), h.index('<div class="pk-rb">')
    assert stage < block and h.index("</div>", stage) < block                # 상태 글 아래
    rb = h[block:]
    assert len([x for x in _lines(rb) if "/report/" in x[0]]) == 3 and "리포트 4개 모두 — 이슈 상세" in rb
    _code, hq = fv.render_panel("TOK", quiet, now=dt.datetime(2026, 12, 4, 15, 0))
    assert "pk-rb" not in hq


# ── 화면 스크립트 글 그물 ──────────────────────────────────────────────────────

def test_made_js_contract():
    js = ui.MADE_JS
    # 넓으면 오른쪽 판, 좁으면 상세 시트(web/sheet.js) — 시트 가로 밀기가 같은 넘김을 부른다
    assert "matchMedia('(min-width:1180px)')" in js
    assert "s.open(h, {onSide: function(d){ step(d); }" in js and "s.swap(h)" in js
    # 조각 주소는 경로 접두(window.WD_BASE) + /issues/<번호>/peek
    assert "window.WD_BASE || ''" in js and "fetch(WDB + '/issues/' + encodeURIComponent(id) + '/peek'" in js
    # 고른 번호는 주소 sel 에 replaceState — 시트일 때는 안 둔다
    assert "history.replaceState" in js and "'sel'" in js and "if (mode === 'side')" in js
    # 받은 끝을 넘으면 madelist 의 다음 100건, 못 받으면 단추가 말한다
    assert "window._mvMore()" in js and "다음 100건을 받지 못했다" in js and "못 받음 — 다시 받기" in js
    # 이전·다음 이름, 꺾쇠·닫기 아이콘
    for s in ("' #' + row.getAttribute('data-id')", "ic('chevron_left')", "ic('chevron_right')", "ic('close')",
              "'이전'", "'다음'", "판 닫기 (Esc)"):
        assert s in js, s
    # j/k·↑↓ 는 셸 키보다 먼저(잡기 단계) 받고 막는다 — 새 글자는 없다
    assert "}, true);" in js and "c === 'j' || k === 'ArrowDown'" in js and "c === 'k' || k === 'ArrowUp'" in js
    assert "e.preventDefault(); close(true)" in js
    # 새 탭·창 누름은 링크 그대로
    assert "if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;" in js
    # 보이는 행만(화면 거르기가 숨긴 행은 건너뛴다)
    assert "getClientRects().length > 0" in js
    assert "'mv:rows'" in js and "mv:rows" in ui.MADELIST_JS
    assert "window._mvMore = function()" in ui.MADELIST_JS and "window._mvParam = setParam" in ui.MADELIST_JS


def test_made_css_side_and_sheet_shapes():
    css = ui.CSS
    assert ".mv-cols[data-two]{display:grid;grid-template-columns:minmax(0,1fr) 400px" in css
    assert ".mv-row.sel{background:var(--sel-bg);box-shadow:inset 3px 0 0 var(--accent)}" in css
    assert "html.mv-on .sheet.sdet:has(>.pk){position:fixed" in css and "height:58vh" in css
    assert ".wf-panel .pk-rb" in css
