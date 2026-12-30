"""할 일 화면 손짓 스크립트(`web/todos.js`, 이슈 #2145 Task 5)의 정적 그물.

동작(띠 채우기·펼침·시트·10초 유예·밀기·누름 막기)은 사본 콘솔에서 Playwright 로 잰다 — 여기는 문법·싣는 순서·
주기 새로고침 없음, 그리고 스크립트가 읽는 서버 표식(띠의 갈래 이름·아이콘, 골격 수, 시트 메타 줄)만 본다."""
import html
import json
import os
import re
import shutil
import subprocess

import pytest

import todos
import todos_model
import tracker
import ui

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(HERE, "web", "todos.js")


def _src():
    with open(JS, encoding="utf-8") as f:
        return f.read()


def test_todos_js_parses():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — web/todos.js 문법 검사를 건너뛴다")
    p = subprocess.run([node, "--check", JS], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


def test_page_loads_engine_first(conn):
    page = todos.render_page("tok")
    engine = page.index("esqSwipe=")
    assert ui.TODOS_JS in page
    assert engine < page.index(ui.TODOS_JS)


def test_todos_js_no_interval():
    """주기 새로고침은 없다(시안 12절 3) — 조각은 열 때·bfcache 복귀·유예가 끝난 뒤에만 다시 받는다."""
    assert "setInterval" not in _src()


def test_todos_js_uses_engine_not_own_copy():
    """밀기·유예는 공통 엔진 몫이다 — 이 화면 스크립트는 `esqSwipe` 를 부르기만 한다. 행 → 시트·판은 공용 부품(web/rowpanel.js,
    이슈 #2308)이 알리므로 이 파일은 시트를 따로 알리지 않는다(두 번 알리면 먼저 알린 쪽이 행을 가져간다)."""
    src = _src()
    for name in ("S.bind(", "S.defer(", "S.fold("):
        assert name in src, name
    assert "S.detail(" not in src and "S.detail('body','.rp-row'" in ui.ROWPANEL_JS
    assert "sendBeacon" not in src and "new MutationObserver" in src


def test_band_carries_kind_names_and_base_counts():
    """띠는 스크립트가 다시 그릴 재료를 든다 — 갈래 순서·이름·아이콘(`data-k`)과 골격 수(`data-base`)."""
    band = todos.band_html({"todo": 3, "mine": todos._FAILED}, None)
    k = json.loads(html.unescape(re.search(r"data-k='([^']*)'", band).group(1)))
    assert [x[0] for x in k] == list(todos_model.KINDS)
    assert {x[0]: x[1] for x in k} == todos_model.NAMES
    assert {x[0]: x[2] for x in k} == todos._KIND_ICON
    base = json.loads(html.unescape(re.search(r"data-base='([^']*)'", band).group(1)))
    assert base == {"todo": 3, "mine": "failed"}


def test_row_sheet_meta_line(conn):
    """꼬리 줄(시안 「#N · 기다린 시간 · 주소 없음」) — 행에 보이는 `.rp-tail` 이 시트·판의 메타 줄이기도 하다(이슈 #2308)."""
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "메타 이슈", size="M")
    finally:
        tracker.clear_src()
    tracker.add_todos(conn, iid, 1, [("", "보낼 것")])
    page = todos.render_page("tok")
    m = re.search(r'<div class="rp-tail">(.*?)</div>', page)
    assert m and re.sub(r"<[^>]+>", "", m.group(1)).startswith(f"#{iid} · ")
    row = todos.hub_row(kind="todo", key="todo-1", lead="", text_html="x", iid=7, wait="3일째", wait_title="",
                        main_html="", title="닫힌 이슈 (닫힘)")
    tail = re.search(r'<div class="rp-tail">(.*?)</div>', row).group(1)
    assert re.sub(r"<[^>]+>", "", tail) == "#7 닫힘 · 3일째" and 'href="/issues/7?back=/todos"' in tail
    row = todos.hub_row(kind="ask", key="ask-ab", lead="", text_html="x", iid=None, wait="", wait_title="",
                        main_html="", iss_html='<a href="/sessions?s=ab">ab</a>')
    assert '<div class="rp-tail"><a href="/sessions?s=ab">ab</a></div>' in row


def _block(page):
    at = page.index('<div class="td-empty"')
    return page[at:page.index("</div>", at) + 6]


def test_empty_block_rendered_hidden(conn):
    """빈 화면(판단 20)은 골격에 숨긴 채 선다 — 여덟 갈래 0·세션 ok·조각 성공은 조각이 와야 알아서 스크립트가 편다."""
    page = todos.render_page("tok")
    block = _block(page)
    assert block.startswith('<div class="td-empty" hidden><p>지금 손댈 것이 없다 — 여덟 갈래 모두 0건이다.<span data-fold> 접어 둔 것은')
    assert 'href="/delegate"' in block and "outbox" in block and "맡길 거리 고르기" in block
    assert '남아 있다: <a data-give href="/delegate"' in block      # 수는 위 조각이 채우고, 0 이면 이 말째 걷는다(이슈 #20619)
    assert page.index('class="td-band"') < page.index('class="td-empty"') < page.index("part=top")
    src = _src()
    assert ".td-empty" in src and "frag.got.top&&frag.got.rep" in src     # 두 조각을 다 읽었을 때만


def test_empty_block_names_folded(conn):
    """접어 둔 것이 남으면 빈 화면 문장이 그 수와 링크를 잇는다(띠의 접어 둠과 같은 링크)."""
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "보류한 일", size="S")
    finally:
        tracker.clear_src()
    tracker.update(conn, iid, state="hold")
    block = _block(todos.render_page("tok"))
    assert "여덟 갈래 모두 0건이다.<span data-fold> 접어 둔 것은 남아 있다: " in block
    assert 'href="/issues?view=made&amp;state=hold"' in block and '보류 <span class="num">1</span>' in block


HARNESS = os.path.join(HERE, "tests", "todos_js_harness.js")


def _run_harness(scenario, **kw):
    """web/todos.js 를 DOM 흉내 위에서 돌린다(진짜 브라우저 아님 — 스크립트 안 판정만 본다). node 가 없으면 건너뛴다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — todos.js 실행 시험을 건너뛴다")
    band = todos.band_html({"own": 0, "todo": 0, "mine": 0}, None)     # 서버가 싣는 갈래 표(`data-k`)를 그대로 쓴다
    k = json.loads(html.unescape(re.search(r"data-k='([^']*)'", band).group(1)))
    cfg = dict(scenario=scenario, k=k, base={"own": 0, "todo": 0, "mine": 0}, **kw)
    p = subprocess.run([node, HARNESS, json.dumps(cfg)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_empty_screen_opens_when_all_zero_and_queue_running():
    """여덟 갈래 0 · 두 조각 성공 · 머지 큐 정상이면 빈 화면 문장이 펴진다(짝 시험 — 아래 정지 시험의 기준선)."""
    out = _run_harness("empty", halt="")
    assert out["emptyHidden"] is False and out["isEmpty"] is True


def test_empty_screen_stays_closed_while_a_count_is_unknown():
    """답 기다림이 「세는 중」(null)이면 나머지가 모두 0 이어도 빈 화면은 안 열린다 — 모르는 수는 0 이 아니다(판단 20)."""
    out = _run_harness("empty", halt="", counts={"ask": None})
    assert out["emptyHidden"] is True and out["isEmpty"] is False
    assert "답 기다림 세는 중" in out["band"]


def _folded_li(deferred, hold_n=0):
    band = todos.band_html({"own": 0, "todo": 0, "mine": 0}, {"hold_n": hold_n, "deferred": deferred})
    m = re.search(r"<li data-folded>.*?</li>", band)
    return m.group(0)


FOLD_COUNTS = {"ask": 1, "fail": 0, "stall": 0, "acct": 0, "rep": 0}


def test_fold_drops_deferred_link_when_all_its_issues_stand_as_ask_rows():
    """위 조각이 빈 `data-dfr` 를 실으면(밀어 둔 결정의 이슈가 모두 답 기다림 행이다) 골격의 「밀어 둔 결정」 링크를 걷는다 —
    다른 접어 둔 것(보류)은 남는다. 끝 줄과 같은 목록이다(서버 `todos._deferred_left`)."""
    li = _folded_li([{"id": 4, "iid": 1}], hold_n=2)
    out = _run_harness("fold", folded=li, counts=FOLD_COUNTS, dfr=[], give=[])
    assert "밀어 둔 결정" in li and "data-dfr" in li
    assert "밀어 둔 결정" not in out["band"] and "data-dfr" not in out["band"]
    assert '보류 <span class="num">2</span></a></span></li>' in out["band"] and " · </span>" not in out["band"]
    out = _run_harness("fold", folded=_folded_li([{"id": 4, "iid": 1}]), counts=FOLD_COUNTS, dfr=[], give=[])
    assert "data-folded" not in out["band"] and "접어 둠" not in out["band"]     # 남는 링크가 없으면 덩어리째 걷는다


def test_fragment_fills_the_delegate_count_everywhere(conn):
    """위 조각의 `data-give`(맡길 거리에 선 이슈)로 접어 둠, 빈 화면 문장, 내 차례 묶음 끝 줄의 수와 「판정할 차례」 행의 단추를 채운다(이슈 #20619)."""
    tail = re.search(r"<span data-fold>(.*?)</span></p>", todos._empty_block({"hold_n": 0, "deferred": []})).group(1)
    kw = dict(folded=_folded_li([{"id": 4, "iid": 1}]), tail=tail, counts=FOLD_COUNTS, dfr=[4], rows=[7, 8])
    out = _run_harness("fold", give=[7, 9], **kw)
    n = '맡길 거리 <span class="num">2</span></a>'
    assert n + " · <a data-dfr" in out["band"] and out["tail"].endswith(n + ".") and "남아 있다" in out["tail"]
    assert out["foot"] == '맡길 거리 <span class="num">2</span>건'
    assert out["rows"] == [["/delegate?q=7", " 맡길 거리"], ["/issues/8", " 열기"]]
    # 0 이면 접어 둠 링크와 빈 화면 말은 걷고(앞에 선 링크라 뒤 「 · 」도 함께) 묶음 끝 줄은 0 으로 선다
    out = _run_harness("fold", give=[], **kw)
    assert "접어 둠 <a data-dfr" in out["band"] and "맡길 거리" not in out["band"] and out["tail"] == ""
    assert out["foot"] == '맡길 거리 <span class="num">0</span>건' and out["rows"][0] == ["/issues/7", " 열기"]
    # 못 셌으면(목록이 없다) 수 없는 링크가 그대로다
    out = _run_harness("fold", **kw)
    assert "맡길 거리</a>" in out["band"] and out["tail"] == tail and out["foot"] == "맡길 거리"
    # 다시 받은 조각에서 빠진 이슈의 단추는 이슈로 되돌아간다
    assert _run_harness("fold", give=[7], again=[8], **kw)["rows"] == [["/issues/7", " 열기"], ["/delegate?q=8", " 맡길 거리"]]


def test_fold_narrows_deferred_link_to_fragment_list():
    li = _folded_li([{"id": 4, "iid": 1}, {"id": 5, "iid": 2}], hold_n=2)
    out = _run_harness("fold", folded=li, counts=FOLD_COUNTS, dfr=[5])
    assert 'href="/decisions?d=5"' in out["band"] and "d=4" not in out["band"]
    assert '밀어 둔 결정 <span class="num">1</span></a>' in out["band"] and '보류 <span class="num">2</span>' in out["band"]
    out = _run_harness("fold", folded=li, counts=FOLD_COUNTS)                 # 목록이 없으면(옛 조각) 골격 그대로
    assert '밀어 둔 결정 <span class="num">2</span></a>' in out["band"] and 'href="/decisions?d=4"' in out["band"]


def test_empty_screen_stays_closed_while_merge_queue_halted():
    """수가 모두 0 이어도 머지 큐가 멈췄으면(`data-halt`) 조각이 「머지 큐 정지」 묶음·행을 그리므로 빈 화면은 안 열린다 —
    띠는 「0 · 정지」 칩을 그대로 둔다. (DOM 흉내 위에서 todos.js 를 돌린 시험 — 서버 조각은 test_todos_fragment 가 잰다.)"""
    out = _run_harness("empty", halt="claude")
    assert out["emptyHidden"] is True and out["isEmpty"] is False
    assert "· 정지" in out["band"]


def test_undo_opens_section_hidden_by_another_actions_refold():
    """다시 끼워진 조각의 유일한 보이는 행들을 차례로 다시 접어 묶음이 숨은 뒤(동작 2 의 secs), 앞선 동작 1 을 되돌리면
    되돌린 행과 그 묶음이 함께 보인다(되돌린 행의 `.td-sec` 를 직접 편다)."""
    out = _run_harness("undo")
    assert out["defers"] == 2
    assert out["before"] == {"secHidden": True, "x": True, "y": True}
    assert out["after"] == {"secHidden": False, "x": False, "y": True}
