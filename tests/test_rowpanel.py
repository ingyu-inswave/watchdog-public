"""행 → 판 공용 부품(이슈 #2308 판 2, 판단 4·5·13·14·16) — 서버 HTML 의 행 꼴과 `web/rowpanel.js` 의 계약.

손짓(판 열기·Enter 주 동작·j/k·폰 시트·밀기)은 사본 콘솔에서 `tests/live/rowpanel.mjs` 가 잰다. 여기는 행에 보이는 단추·폼이
0 이고 숨은 동작 묶음에 주 동작이 정확히 하나인지, 맡길 거리 묶음마다 주 동작이 지금껏 그 행이 가진 단추인지, 스크립트가
키를 셸 단축키보다 먼저 받고 처리하면 막는지를 본다."""
import datetime as dt
import re

import delegate_view as dv
import rowpanel
import todos
import tracker
import ui

AT = dt.datetime(2026, 12, 4, 9, 0)


def _row(iid, title="제목", *, size="S", hint="", prio="normal", age=1):
    return {"id": iid, "title": title, "size": size, "owner_hint": hint, "prio": prio, "age": age,
            "owner": "", "tags": "", "created": "2026-12-01T00:00:00"}


def _m(**kw):
    base = {"queue": [], "chunks": [], "singles": [], "tidy": [], "other": [], "bundles": [],
            "counts": {"ready": 0, "tidy": 0, "other": 0, "total": 0}, "queue_n": 0, "active_n": 0,
            "archived_n": 0, "sess": "ok", "note": "", "at": AT}
    base.update(kw)
    return base


def _rows(html):
    """`.rp-row` 행 하나하나의 HTML — 여는 태그부터 다음 행(또는 문서 끝) 앞까지. 표 행(`tr`)은 `</tr>` 까지."""
    out = []
    for m in re.finditer(r'<(div|tr) class="[^"]*\brp-row\b[^"]*"[^>]*>', html):
        if m.group(1) == "tr":
            out.append(html[m.start():html.index("</tr>", m.end()) + 5])
        else:
            nxt = re.search(r'<(div|tr) class="[^"]*\brp-row\b', html[m.end():])
            out.append(html[m.start():m.end() + nxt.start()] if nxt else html[m.start():])
    return out


def _split(row):
    """행 → (보이는 몸, 숨은 동작 묶음). 동작 묶음은 `<div class="rp-acts" hidden>` 부터 짝 맞는 `</div>` 까지."""
    i = row.index('<div class="rp-acts" hidden>')
    depth, j = 0, i
    for m in re.finditer(r"<(/?)div\b[^>]*>", row[i:]):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            j = i + m.end()
            break
    return row[:i] + row[j:], row[i:j]


def _body(row):
    """보이는 몸 — 숨은 덧줄(`.rp-info`)도 뗀다."""
    body, _ = _split(row)
    return re.sub(r'<div class="rp-info" hidden>.*</div>', "", body, flags=re.S)


def _check_rows(html, n, *, cue=True):
    """행에 보이는 단추가 없다. cue: 끝에 화살표가 선다 — 맡길 거리는 그 자리에 ⋯ 나 「맡기기」가 서서 화살표가 없다(이슈 #20619)."""
    rows = _rows(html)
    assert len(rows) == n, len(rows)
    for r in rows:
        body, acts = _split(r)
        body = _body(r)
        assert "<button" not in body and "<form" not in body and "<details" not in body, body[:300]
        assert ("chevron_right" in body and 'class="msr rp-cue" aria-hidden="true"' in body) is cue
        assert cue or "rp-cue" not in body
        assert acts.count("data-rp-primary") <= 1
    return rows


# ── 부품 ─────────────────────────────────────────────────────────────────────

def test_row_shape_is_icon_two_lines_cue_and_hidden_acts():
    h = rowpanel.row(key="k-1", icon="outbox", title_html="제목 <a href=\"/x\">#1</a>", tail_html="#1 · 3일",
                     acts_html=rowpanel.acts('<a class="mi" href="/o">열기</a>', '<form><button>맡기기</button></form>'),
                     info_html="<dl><dt>a</dt><dd>b</dd></dl>")
    assert h.startswith('<div class="rp-row rp-2" data-nav-item data-key="k-1" aria-controls="rp-panel" aria-expanded="false">')
    assert '<span class="rp-ic" aria-hidden="true"><span class="msr" aria-hidden="true">outbox</span></span>' in h
    assert '<div class="rp-t">제목 <a href="/x">#1</a></div><div class="rp-tail">#1 · 3일</div>' in h
    body, acts = _split(h)
    assert "<button" not in body and "<form" not in body
    assert acts.count("data-rp-primary") == 1 and acts.index("열기") < acts.index("data-rp-primary")   # 줄 먼저, 주 동작 끝
    assert '<div class="rp-info" hidden><dl>' in h
    assert rowpanel.acts("x", "") == '<div class="rp-acts" hidden>x</div>'            # 주 동작이 없는 판(비서 일정)


def test_hint_carries_phone_and_desk_text():
    h = rowpanel.hint("폰 글", "데스크 글")
    assert h == '<p class="rp-hint"><span class="rp-hp">폰 글</span><span class="rp-hd">데스크 글</span></p>'


# ── 맡길 거리 ─────────────────────────────────────────────────────────────────

_END = re.compile(r'<button type="button" class="ra-g" .*?</button>|<details class="rowmenu ra" .*?</details>', re.S)


def test_delegate_rows_show_only_give_or_menu_and_one_primary_each():
    """행에 보이는 것은 「맡기기」(바로 묶음)와 ⋯ 뿐이다(이슈 #20619) — 폰의 바로 묶음은 「맡기기」만, 나머지 묶음은 ⋯ 만."""
    m = _m(singles=[_row(1, "바로")], tidy=[_row(2, "정리", size="L")], other=[_row(3, "그밖", size="M")],
           counts={"ready": 1, "tidy": 1, "other": 1, "total": 3})
    h = dv.render_list(m, token="T")
    got = {("d" if r.startswith("<tr") else "p") + re.search(r'data-id="(\d+)"', r).group(1):
           ("give" * ("data-ra-give" in r) + " menu" * ('class="rowmenu ra"' in r)).strip() for r in _rows(h)}
    assert got == {"d1": "give menu", "d2": "menu", "d3": "menu", "p1": "give", "p2": "menu", "p3": "menu"}
    rows = _check_rows(_END.sub("", h), 6, cue=False)                 # 데스크톱 표 3 + 폰 줄 3 — 그 둘을 빼면 보이는 단추가 없다
    for r in rows:
        assert _split(r)[1].count("data-rp-primary") == 1


def _primary(row):
    acts = _split(row)[1]
    return acts[acts.index("data-rp-primary"):]


def test_delegate_primary_per_section_is_the_button_the_row_had():
    """바로 → 맡기기(10초 안에 되돌릴 수 있다), 정리 → 정리하러, 그 밖 → 열기. 다른 동작은 줄이다."""
    m = _m(singles=[_row(1)], tidy=[_row(2, size="L")], other=[_row(3, size="M")])
    h = dv.render_list(m, token="T")
    by = {int(re.search(r'data-id="(\d+)"', r).group(1)): r for r in _rows(h) if r.startswith("<div")}
    p1, p2, p3 = (_primary(by[i]) for i in (1, 2, 3))
    assert 'action="/delegate/give/1"' in p1 and "맡기기 — 10초 안에 되돌릴 수 있다" in p1
    assert 'href="/issues/2?back=/delegate&amp;edit=1"' in p2 and "정리하러" in p2 and "<form" not in p2
    assert 'href="/issues/3?back=/delegate"' in p3 and "</span>열기</a>" in p3
    acts1 = _split(by[1])[1]
    # 폰의 이 묶음에는 ⋯ 가 없다 — 완료로 · 고정 · 다시 챙길 날이 지금 줄 앞에 선다(이슈 #20619)
    assert acts1.index("완료로") < acts1.index('data-ra-f="pin"') < acts1.index("data-resv") < acts1.index("정리하러")
    assert acts1.index("정리하러") < acts1.index("나중에") < acts1.index("이슈 열기") < acts1.index("data-rp-primary")
    acts3 = _split(by[3])[1]
    assert "그래도 맡기기 — 크기 M" in acts3[:acts3.index("data-rp-primary")]          # 그 밖의 맡기기는 줄
    assert "data-swipe-r" not in h                                                   # 오른쪽 밀기 맡기기는 없다


def test_delegate_row_icons_and_title_is_plain_text():
    m = _m(singles=[_row(1)], tidy=[_row(2, size="L")], other=[_row(3, size="M")])
    h = dv.render_list(m, token="T")
    phone = [r for r in _rows(h) if r.startswith("<div")]
    icons = [re.search(r'<span class="rp-ic" aria-hidden="true"><span class="msr" aria-hidden="true">(\w+)', r).group(1)
             for r in phone]
    assert icons == ["outbox", "edit_note", "description"]
    for r in _rows(h):
        t = re.search(r'class="rp-t"[^>]*>(.*?)</(span|div)>', r).group(1)
        assert "<a " not in t                       # 제목은 글이다 — 행 전체가 판을 여는 자리(이슈 열기는 판의 줄)


def test_delegate_hint_line_once_under_first_section_with_rows():
    h = dv.render_list(_m(tidy=[_row(2, size="L")], counts={"ready": 0, "tidy": 1, "other": 0, "total": 1}), token="T")
    assert h.count('class="rp-hint"') == 1
    sec = h[h.index('id="dlg-tidy"'):]
    assert sec.index('class="rp-hint"') < sec.index("dlg-desk")
    assert "길게 누르면 동작 · 왼쪽으로 밀면 나중에" in h and rowpanel.DESK_HINT in h


def test_delegate_desktop_rows_are_table_rows_with_give_and_menu():
    h = dv.render_list(_m(singles=[_row(7)]), token="T")
    desk = h.split('<div class="dlg-phone')[0]
    tr = _rows(desk)[0]
    assert tr.startswith('<tr class="dlg-row rp-row" data-nav-item data-key="dlg-d-7" data-id="7" aria-controls="rp-panel" aria-expanded="false" data-title="#7 제목" data-ids="7" data-at="7">')
    assert '<td class="cue"><span class="ra-end"><button type="button" class="ra-g" data-ra-give aria-label="#7 맡기기"' in tr
    assert 'data-ra="done pin resv later all" data-iid="7"' in tr and "rp-cue" not in tr      # 단추가 보이는 행의 메뉴에는 맡기기 줄이 없다
    assert '<span class="rp-tail" hidden>#7 · 크기 S · 1일 대기 · 분류 제안 제안 없음</span>' in tr
    assert '<col class="c-cue">' in desk and "c-act" not in desk


def test_delegate_empty_screen_is_one_line_without_table_head():
    h = dv.render_list(_m(), token="T")
    assert dv.EMPTY_ALL in h and "<table" not in h and "<thead" not in h and 'class="dlg-sec"' not in h
    assert 'href="/issues?view=made&amp;archived=1"' in h                 # 보관 목록(나중에 되살리는 길)은 남는다


# ── 할 일 ────────────────────────────────────────────────────────────────────

def test_todo_rows_have_no_buttons_and_done_is_primary(conn):
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "이슈", size="M")
    finally:
        tracker.clear_src()
    tracker.add_todos(conn, iid, 1, [("", "첫째 #1 보기"), ("", "둘째")])
    page = todos.render_page("tok")
    sec = page[page.index('id="td-todo"'):page.index("part=rep")]
    rows = _check_rows(sec, 2)
    for r in rows:
        p = _primary(r)
        assert 'action="/todos/done"' in p and "했다" in p and 'data-sw="done"' in p
    assert "이 이슈 할 일 <span data-wd-n>2</span>건 모두 했다" in _split(rows[0])[1].split("data-rp-primary")[0]   # 「모두 했다」는 줄
    assert "<dt>합격선</dt>" in rows[0] and 'class="rp-info" hidden' in rows[0]
    assert sec.count('class="rp-hint td-hint"') == 1 and todos.TODO_HINT_PHONE in sec


# ── 스크립트 계약 ─────────────────────────────────────────────────────────────

def test_rowpanel_js_is_loaded_after_engine_on_three_screens(conn):
    d = dv.render_page("T", m=_m())
    assert d.index(ui.SWIPE_JS) < d.index(ui.ROWPANEL_JS) < d.index(ui.DELEGATE_JS)
    t = todos.render_page("tok")
    assert t.index(ui.SWIPE_JS) < t.index(ui.ROWPANEL_JS) < t.index(ui.TODOS_JS)


def test_rowpanel_js_keys_take_priority_over_shell_keys_only_while_open():
    """결정 2308.1 — 판이 열린 동안 Enter = 주 동작, j/k = 다음·앞 보이는 행(판이 따라간다), Esc 닫기. 잡기 단계에서 받고
    처리한 키는 막는다(keys.js 는 `defaultPrevented` 를 보고 비킨다). 판이 닫혀 있으면 j/k 는 셸 몫 — 행 포커스의 Enter 만 판을 연다."""
    js = ui.ROWPANEL_JS
    assert "document.addEventListener('keydown',function(e){" in js and "},true);" in js
    assert "if(e.defaultPrevented||e.isComposing||e.ctrlKey||e.metaKey||e.altKey)return;" in js
    assert "if((c==='j'||c==='k')&&live&&shown(cur.row)){e.preventDefault();e.stopPropagation();step(c==='j'?1:-1);}" in js
    assert "if(!inPanel&&!onRow&&!body)return;" in js and "if(editable(t)||modal())return;" in js   # 리뷰 C1 — 판 밖 컨트롤·겹창은 비킨다
    assert "if(e.repeat)" in js and "Date.now()-lastRun>=GUARD_MS" in js                               # 리뷰 C2 — 반복·연타
    # 행동은 사본 콘솔 하네스 tests/live/rowpanel.mjs 가 잰다(되돌리기 Enter·도움말 위 키·반복 Enter·낡은 판)
    assert "if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close(true);return;}" in js
    assert "t.matches('.rp-row:not(a)')&&!sheetMode()" in js
    # keys.js 쪽은 막힌 키를 보지 않는다 — 판 키가 셸 단축키와 둘로 먹지 않는 근거
    assert "if(e.defaultPrevented||e.isComposing)return;" in ui.KEYS_JS


def test_rowpanel_js_phone_uses_the_engine_sheet_and_links_stay_links():
    js = ui.ROWPANEL_JS
    assert "var PHONE='(max-width:1179px) and (pointer:coarse)';" in js
    assert "(max-width:1179px) and (pointer:coarse)" in ui.SHEET_JS
    assert "var c=t.closest(CTL);if(c&&row.contains(c))return;" in js          # 행 안 링크·단추는 제 일
    assert "if(sheetMode())return;" in js                                       # 폰 판정은 엔진 시트가 연다
    assert "primary:'[data-rp-primary]',lines:true" in js


def test_rowpanel_js_confirm_once_and_forwards_to_the_original():
    js = ui.ROWPANEL_JS
    assert "k.hasAttribute('data-rp-confirm')&&!k.classList.contains('rp-armed')" in js
    assert "t.closest('.sheet [data-sd][data-rp-confirm]')" in js                # 시트에서도 확인 한 번
    assert "to.click();" in js and "hits(u)[hits(k).indexOf(hit)]" in js          # 원래 단추를 누른다(화면 처리 그대로)


def test_rowpanel_css_tokens_only_and_selected_bar():
    a = ui.CSS.index("/* 행 → 판(이슈 #2308 판 2")
    css = ui.CSS[a:ui.CSS.index("세션 목록(이슈 #1024)", a)]
    assert not re.search(r":\s*#[0-9a-fA-F]{3,8}\b", css)                       # 규칙 안 직접 hex 0
    assert ".rp-2.rp-sel{box-shadow:inset 4px 0 0 var(--accent)" in css and "var(--sel-bg)" in css
    assert "tr.rp-row>td{height:40px}" in css
    for px in re.findall(r"(?:margin|padding|gap)[^:;{}]*:([^;}]*)", css):
        for v in re.findall(r"(-?\d+)px", px):
            assert int(v) % 4 == 0, px


# ── 한 줄 행·표식·판 API(이슈 #2349 Task 1) ────────────────────────────────────

def test_row1_one_line_shape():
    h = rowpanel.row1(key="k1", icon_html=ui.icon("check"), title_html="제목", side_html="22:06",
                      acts_html=rowpanel.acts('<a href="/x">x</a>', ""))
    assert 'class="rp-row rp-1"' in h and "data-nav-item" in h and 'data-key="k1"' in h
    assert 'aria-controls="rp-panel"' in h
    assert '<span class="rp-tail">22:06</span>' in h and "chevron_right" in h
    head = h[:h.index('<div class="rp-acts"')]
    assert not re.search(r"<button|<form", head)                                    # 행 안 보이는 단추 0
    assert 'class="rp-txt"' not in h                                                # 한 줄 — 두 줄 상자 없음


def test_full_keep_marks():
    assert rowpanel.FULL == " data-rp-full"
    assert rowpanel.KEEP == " data-rp-keep"
    h = rowpanel.row1(key="k", icon_html="", title_html="t", attrs=rowpanel.FULL + rowpanel.KEEP)
    assert 'data-key="k" data-rp-full data-rp-keep aria-controls' in h


def test_rowpanel_js_keep_resync_and_note():
    js = ui.ROWPANEL_JS
    for s in ("data-rp-keep", "이미 답했다 — 다른 곳에서", "note:note", "open:function(row,keep)",
              "full:'[data-rp-full]'", "button[disabled]"):
        assert s in js, s


def test_rowpanel_js_body_enter_follows_enter_is_primary():
    """Enter 주 동작 판정은 `enterIsPrimary` 하나 — 판 키의 Enter 갈래와 decpanel.js 의 그림 판 가로채기가 같이 쓴다(#2403 판 3).
    화면이 스스로 연 판(`open(row,keep,true)` 의 quiet — 리뷰 I3)은 그 판을 열던 「지금」 쪽과 함께 걷었다(#20145 판 2)."""
    js = ui.ROWPANEL_JS
    assert "function open(row,keep){" in js and "quiet" not in js
    f = js[js.index("function enterIsPrimary(t){"):js.index("/* 판 키(결정 2308.1)")]
    assert "if(inPanel&&t.closest(HIT+',summary'))return false;" in f
    assert "if(!isOpen()||editable(t)||modal())return false;" in f
    a = js.index("if(e.key==='Enter'){\n        if(!enterIsPrimary(t))return;")
    assert a < js.index("primary();", a)                                             # 주 동작보다 먼저 거른다
    assert "enterIsPrimary:enterIsPrimary" in js
    assert "if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close(true);return;}" in js   # Esc 는 그대로
    body = js[js.index("function resync(){"):js.index("if(window.MutationObserver)")]
    assert body.count("open(n,true)") == 2
    assert "open:function(row,keep){return open(row,keep);}" in js
    assert "esqRowPanel.open(n,true)" in ui.DECPANEL_JS                             # 답한 뒤 다음 행은 사람이 이어 가는 판


def test_rp1_css():
    css = ui.CSS
    assert ".rp-1{" in css and "min-height:48px" in css and ".rp-1.rp-sel" in css
    assert "@media (min-width:1180px){.rp-1{min-height:40px}" in css
    assert ".rp-gone{" in css and ".rp-pnote{" in css


def test_row1_href_renders_anchor_row():
    """`href` 를 주면 행 요소가 `<a>` — 한 번 누름에 바로 간다(`web/rowpanel.js` 는 행 자신인 `a` 앞에서 판을 안 연다)."""
    html = rowpanel.row1(key="b", icon_html="I", title_html="T", href="/x")
    assert html.startswith('<a class="rp-row rp-1"') and 'href="/x"' in html and "rp-acts" not in html
    assert html.endswith("</a>") and "aria-controls" not in html     # 판을 여는 행이 아니니 판 표식도 없다
    assert rowpanel.row1(key="b", icon_html="I", title_html="T").startswith('<div class="rp-row rp-1"')


def test_link_row_is_not_a_panel_row_for_keys_and_long_press():
    """링크 행(`<a class="rp-row">`)은 판이 없다 — Enter·`.`·j/k(판 안)·폰 길게 누름이 빈 판·시트를 열지 않는다(이슈 #2348 판 4 리뷰)."""
    assert "t.matches('.rp-row:not(a)')&&!sheetMode()" in ui.ROWPANEL_JS                       # 잡기 단계 Enter 가 링크 따라가기를 막지 않는다
    assert "document.querySelectorAll('.rp-row:not(a)')" in ui.ROWPANEL_JS                      # 판 안 j/k 가 링크 행으로 옮겨 가지 않는다
    assert "r.row.matches('.rp-row:not(a)')" in ui.KEYS_JS and "r.row.matches('.rp-row')" not in ui.KEYS_JS   # `.` 키
    assert "if(hit.row.matches('a.rp-row'))return;" in ui.SWIPE_JS                              # 폰 길게 누름
    # Enter 는 셸 키 `enter()` 로 떨어진다 — 행이 `[data-nav-item]` 이고 `linkOf(a)` 가 행 자신(`a[href]`)이라 `m.click()` 이 제 주소로 간다
    html = rowpanel.row1(key="b", icon_html="I", title_html="T", href="/x")
    assert " data-nav-item " in html and 'href="/x"' in html
