"""관련 이슈 재료와 펼친 자리(이슈 #20284 2회차 R1 · R2-2·3·4·5·8·13·15) — 서버 쪽.

`flow.collect`·`flow.one` 이 하위 이슈(부모 칸 후속 + 부모 칸 없는 이어 생긴 이슈)를 질의 한 번으로 읽어 `rows(kids=)` 로 넘기고,
`flow_view` 가 행 끝 펼침 칸(`a.wf-go` 밖 형제)·숨긴 펼친 자리(`.wf-rel`)·자식 행(`.wf-row.kid`)·시트와 판 값 표 뒤 「관련 이슈 n건」
묶음을 그린다. 펼치고 접는 손짓·키는 화면 스크립트 몫이라 여기서는 마크업만 잰다."""
import re

import pytest
from helpers import new_issue

import flow
import flow_view as fv
import issues
import sessionlist as sl
import tracker
import ui
from test_flow_page import NOW, _issue, _rows, _sess


@pytest.fixture
def no_sessions(monkeypatch):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


def _by(rows_, iid):
    return next(r for r in rows_ if r["iid"] == iid and not r.get("exc"))


def _kid(iid, state="open", sess_n=0, title=None):
    return {"id": iid, "state": state, "title": title or f"하위 {iid}", "sess_n": sess_n}


def _brief(first, *, blocking=(), left=(), state="open", end=""):
    """`workspan.index` 값 꼴(평범한 dict)."""
    ids = sorted({first, *blocking, *left})
    return {"first": first, "first_state": state, "first_closed": None, "start": "2026-12-01T09:00:00", "end": end,
            "blocking": list(blocking), "left": list(left), "size": len(ids), "ids": ids, "first_title": f"처음 {first}",
            "last_closer": first, "blocks": first in blocking, "reopen": None}


def _row_block(h, key):
    """`data-key` 가 key 인 `.wf-row` 의 여는 태그부터 그 행의 `</a>` 까지."""
    at = h.index(f'data-key="{key}"')
    start = h.rindex("<div ", 0, at)
    return h[start:h.index("</a>", at) + 4]


# ── 재료: 하위 이슈 질의 ────────────────────────────────────────────────────

def test_kids_one_query(no_sessions):
    """부모 칸 자식 둘, 이어 생긴 자식 하나, 부모 칸과 from 이 둘 다 있는 자식 하나 — 마지막은 부모 칸 쪽에만 선다. 목록 재료는 하위 이슈를
    질의 한 번으로 읽는다(행 수와 상관없이)."""
    conn = tracker.connect()
    try:
        p = new_issue(conn, "부모")
        q = new_issue(conn, "다른 부모")
        a = new_issue(conn, "부모 칸 자식 가", parent_id=p)
        b = new_issue(conn, "부모 칸 자식 나", parent_id=p)
        c = new_issue(conn, "이어 생긴 자식")
        d = new_issue(conn, "둘 다 있는 자식", parent_id=q)
        conn.execute("UPDATE issue SET from_id=? WHERE id IN (?, ?)", (p, c, d))
        conn.commit()
        seen = []
        conn.set_trace_callback(seen.append)
        got = flow.collect(conn, now=NOW, branches=False, done_facts=True)
        conn.set_trace_callback(None)
        rows = flow.rows(**{k: v for k, v in got.items() if k not in ("notes", "stale")})
    finally:
        conn.close()
    # 하위 이슈 질의는 부모 칸과 from 칸을 한 문장에서 본다(후속 재료 `donefacts` 의 부모 칸 질의와 가른다)
    assert sum(1 for s in seen if "parent_id IN" in s and "from_id IN" in s) == 1
    assert [k["id"] for k in _by(rows, p)["kids"]] == [a, b, c]
    assert [k["id"] for k in _by(rows, q)["kids"]] == [d]
    k = _by(rows, p)["kids"][0]
    assert k == {"id": a, "state": "open", "title": "부모 칸 자식 가", "sess_n": 0}


def test_one_carries_kids(no_sessions):
    conn = tracker.connect()
    try:
        p = new_issue(conn, "부모")
        a = new_issue(conn, "자식", parent_id=p)
        tracker.add_session(conn, a, "t", bg_id="11110000aaaa")
        row = flow.one(conn, p, now=NOW, exc=True)
    finally:
        conn.close()
    assert row["kids"] == [{"id": a, "state": "open", "title": "자식", "sess_n": 1}]


# ── 관련 이슈 목록 ──────────────────────────────────────────────────────────

def test_rel_items_order_dedup():
    """막는 것 › 처음 이슈 › 하위 이슈(열린 것) › 남겨 둔 것 › 끝난 하위 이슈 — 같은 번호는 앞 갈래 한 번, 자기 자신은 뺀다."""
    row = {"iid": 20181, "free": False, "title": "처음", "work": _brief(20181, blocking=(20181, 20182, 20190), left=(20300,)),
           "kids": [_kid(20190), _kid(20195, "done")]}
    items = fv.rel_items(row, {})
    assert [(it["kind"], it["id"]) for it in items] == [("block", 20182), ("block", 20190), ("left", 20300),
                                                         ("kid_done", 20195)]
    assert all(it["row"] is None for it in items)
    assert fv.rel_count(items) == 4
    # 구성원 행은 처음 이슈가 앞에 선다 — 막는 것·남겨 둔 것은 처음 이슈 행의 몫이다(꼬리와 같다)
    member = dict(row, iid=20190, kids=[_kid(20400)])
    assert [(it["kind"], it["id"]) for it in fv.rel_items(member, {})] == [("first", 20181), ("kid", 20400)]
    assert fv.rel_items({"iid": None, "free": True, "title": "x"}, {}) == []


def test_rel_items_use_the_list_row():
    (r5, r7) = _rows([_issue(5), _issue(7, title="목록의 하위")], kids={5: [_kid(7, title="옛 제목")]})
    items = fv.rel_items(r5, {7: r7})
    assert items[0]["row"] is r7 and items[0]["title"] == "목록의 하위"


# ── 행: 펼침 칸과 펼친 자리 ──────────────────────────────────────────────────

def test_row_has_expand_cell_outside_link():
    (r,) = _rows([_issue(5)], kids={5: [_kid(7), _kid(8, "done")]})
    h = fv.row_html(r, token="T")
    at = h.index('class="wf-xp"')
    assert h.index("</a>") < at < h.index('<div class="rp-acts"')        # 본문 링크 밖 다음 형제(겹친 링크 금지, R2-15)
    cell = h[h.rindex("<button", 0, at):h.index("</button>", at)]
    assert 'aria-controls="rel-5"' in cell and 'aria-expanded="false"' in cell and 'type="button"' in cell
    assert 'aria-label="관련 이슈 2건 펼치기"' in cell and ui.icon("expand_more") in cell and "<span>2</span>" in cell
    assert re.search(r'<div class="wf-row[^"]*"[^>]* data-rel[ >]', h)
    # 펼친 자리는 행 div 뒤 형제로 숨긴 채 선다
    rel = h[h.index('<div class="wf-rel"'):]
    assert h.index('<div class="wf-rel"') > h.rindex("</div>", 0, h.index('<div class="wf-rel"')) > 0
    assert rel.startswith('<div class="wf-rel" id="rel-5" hidden data-rel-of="5">')
    (bare,) = _rows([_issue(6)])
    hb = fv.row_html(bare, token="T")
    assert "wf-xp" not in hb and "data-rel" not in hb and "wf-rel" not in hb


def test_pinned_row_puts_expand_cell_left_and_handle_right():
    """고정 행 옆 칸 차례(이슈 #20361 판단 5) — [펼침 칸][본문 링크][손잡이]. 고정 밖 행은 [본문 링크][펼침 칸] 그대로."""
    (r,) = _rows([_issue(5)], kids={5: [_kid(7)]})
    h = fv.row_html(r, token="T", pin=True)
    assert h.index('class="wf-xp"') < h.index("wf-go") < h.index("</a>") < h.index("wf-pin-h") and "wf-xs" not in h
    assert re.match(r'<div class="[^"]*\bpin\b', h) and 'data-pin-iid="5"' in h
    assert h.index("wf-pin-h") < h.index('<div class="rp-acts"')
    off = fv.row_html(r, token="T")
    assert off.index("</a>") < off.index('class="wf-xp"') and "wf-pin-h" not in off and not re.match(r'<div class="[^"]*\bpin\b', off)
    (bare,) = _rows([_issue(6)])
    hb = fv.row_html(bare, token="T", pin=True)
    assert hb.index('class="wf-xs" aria-hidden="true"') < hb.index("wf-go") < hb.index("wf-pin-h") and "wf-xp" not in hb


def test_rel_html_folds_left_and_counts_done_kids():
    row = {"iid": 20181, "free": False, "title": "처음", "work": _brief(20181, blocking=(20182,), left=(20300, 20301)),
           "kids": [_kid(20195, "done"), _kid(20196, "done")]}
    items = fv.rel_items(row, {})
    h = fv.rel_html(row, items)
    assert h.count('class="wf-row kid"') == 5
    fold = h.index('class="wf-rel-fold"')
    assert 'aria-expanded="false"' in h[fold - 40:fold + 80] and "남겨 둔 것 2건" in h
    after = h[h.index("</button>", fold):]
    assert after.startswith('</button><div class="wf-rel-l" hidden>')                             # 남겨 둔 것은 숨긴 둘째 층
    assert after.index('data-key="kid-20181-20300"') < after.index('data-fold="done"')
    assert h.index('data-key="kid-20181-20182"') < fold
    # 끝난 하위 이슈도 제자리에서 펴지는 둘째 층이다(이슈 #20564) — 다른 화면으로 가는 링크가 아니다
    done = h[h.index('data-fold="done"'):]
    assert 'aria-expanded="false"' in done[:60] and "끝난 하위 이슈 2건" in done and "#lineage" not in h
    assert '<div class="wf-rel-l" hidden><div class="wf-row kid"' in done
    assert done.index('data-key="kid-20181-20195"') < done.index('data-key="kid-20181-20196"') and "닫힘" in done


def test_rel_html_opens_done_kids_when_alone():
    """펼칠 것이 끝난 하위 이슈뿐이면 처음부터 편다 — 행을 폈는데 접힌 줄 하나만 서지 않게(이슈 #20564)."""
    row = {"iid": 5, "free": False, "title": "부모", "kids": [_kid(8, "done")]}
    h = fv.rel_html(row, fv.rel_items(row, {}))
    assert 'data-fold="done" aria-expanded="true"' in h and '<div class="wf-rel-l"><div class="wf-row kid"' in h
    g = fv.rel_group(row, fv.rel_items(row, {}))
    # 시트·판의 묶음은 접지 않고 줄로 — 목록 안에 열린 <details> 가 있으면 30초 갱신이 멈춘다(web/flow.js busy)
    assert "<details" not in g and f'href="{ui.addr("/issues/8")}"' in g and "끝난 하위 이슈" in g


def test_kid_row_href_matches_row():
    """목록에 있는 자식의 자식 행은 그 목록 행을 누른 것과 같은 곳(대화면 대화), 목록에 없는 닫힌 자식은 정보와 단계 낱말 「닫힘」."""
    rows = _rows([_issue(5), _issue(7, "doing")], sess=[_sess(7, "work", "working")],
                 kids={5: [_kid(7, sess_n=1), _kid(9, "done", sess_n=1)]})
    r7 = _by(rows, 7)
    assert "/talk" in fv.row_href(r7)
    h = fv.render_list(rows, token="T")
    k7 = _row_block(h, "kid-5-7")
    assert k7.startswith('<div class="wf-row kid"') and 'data-panel-iid="7"' in k7 and " data-lp" in k7
    assert f'href="{ui.esc(ui.addr(fv.row_href(r7)))}"' in k7
    assert fv.stage_col(r7) in k7 and fv.row_tail(r7) in k7
    # 끝난 하위 이슈의 자식 행은 접이 줄 뒤에 선다
    assert h.index("끝난 하위 이슈 1건") < h.index('data-key="kid-5-9"')
    lone = fv.kid_html(5, {"id": 9, "kind": "first", "row": None, "title": "닫힌 처음", "state": "done"})
    assert f'href="{ui.addr("/issues/9")}"' in lone and ">닫힘</b>" in lone
    fresh = fv.kid_html(5, {"id": 10, "kind": "kid", "row": None, "title": "새", "state": "open", "sess_n": 0})
    assert ">시작 전</b>" in fresh
    odd = fv.kid_html(5, {"id": 11, "kind": "block", "row": None, "title": "", "state": "open"})
    assert ">단계 모름</b>" in odd and '<span class="id">#11</span>' in odd


def test_kid_row_sheet_is_short():
    """자식 행 길게 누름은 짧은 시트 — 「대화 열기」·「정보 열기」 줄만. 목록 행의 시트(결정 뿌리·폼)를 복제하지 않는다."""
    rows = _rows([_issue(5), _issue(7, "doing")], sess=[_sess(7, "work", "working")], kids={5: [_kid(7, sess_n=1)]},
                 dcounts={7: 1})
    h = fv.render_list(rows, token="T")
    at = h.index('data-key="kid-5-7"')
    kid = h[h.rindex("<div ", 0, at):h.index('</div></div>', h.index('<div class="rp-acts"', at)) + 12]
    assert fv.TALK_OPEN in kid and fv.INFO_OPEN in kid
    assert "data-dp-root" not in kid and "<form" not in kid and "data-rp-full" not in kid
    assert kid.count("data-pl=") == 2


# ── 시트·판 값 표 뒤 「관련 이슈 n건」(R2-13) ─────────────────────────────────

def test_sheet_rel_group():
    # 세션이 도는 행 — 값 표(「지금」 줄)가 서야 그 뒤 자리를 잰다
    (r,) = _rows([_issue(5, "doing")], sess=[_sess(5, "work", "working")], kids={5: [_kid(7, title="하위 <b>")], 8: []})
    h = fv.row_html(r, token="T")
    info = h[h.index('<div class="rp-info" hidden>'):]
    assert "</dl>" in info and info.index("관련 이슈 1건") > info.index("</dl>")
    grp = info[info.index('<div class="wf-vrel">'):]
    assert re.search(rf'<a [^>]*href="{re.escape(ui.addr("/issues/7"))}"[^>]*><span class="id">#7</span> 하위 &lt;b&gt;', grp)


def test_panel_rel_group(no_sessions):
    conn = tracker.connect()
    try:
        p = new_issue(conn, "판 부모")
        a = new_issue(conn, "판 자식", parent_id=p)
    finally:
        conn.close()
    code, h = fv.render_panel("TOK", p, now=NOW)
    assert code == 200 and "data-fail" not in h
    assert h.index('<h2 class="wf-dt">') < h.index('<dl class="wf-vt">') < h.index("관련 이슈 1건")
    assert f'href="{ui.addr(f"/issues/{a}")}"' in h[h.index('<div class="wf-vrel">'):]


# ── CSS ─────────────────────────────────────────────────────────────────────

def test_css_expand_cell_and_kid_rows():
    css = open(fv.__file__.rsplit("/", 1)[0] + "/web/shell.css", encoding="utf-8").read()
    assert ".wf-row[data-rel]:not([hidden]){display:flex" in css
    assert re.search(r"\.wf-xp\{[^}]*flex:0 0 44px[^}]*border-left:1px solid var\(--border\)", css)
    assert re.search(r"\.wf-xp\[aria-expanded=true\] \.msr\{transform:rotate\(180deg\)\}", css)
    assert re.search(r"@media \(prefers-reduced-motion:reduce\)\{\.wf-xp \.msr\{transition:none\}\}", css)
    assert re.search(r"\.wf-xp\{order:-1;flex:0 0 32px", css)
    assert re.search(r"\.wf-rel\{[^}]*margin-left:16px[^}]*border-left:2px solid var\(--border\)", css)


def test_kid_panel_is_the_issue_itself(no_sessions):
    """자식 행이 연 판(`own`)은 사슬에 접힌 열린 구성원이어도 그 이슈 자신이다 — 받아들임 측정 1280 j(이슈 #20284). own 없이는 지금처럼
    접힌 사슬 대표를 낸다(검색·주소로 연 판은 목록 행과 맞물린다)."""
    conn = tracker.connect()
    try:
        p = new_issue(conn, "부모")
        a = new_issue(conn, "자식 가", parent_id=p)
        b = new_issue(conn, "자식 나", parent_id=p)
        rep = flow.one(conn, a, now=NOW, exc=True)["iid"]
        folded = next(i for i in (p, a, b) if i != rep and flow.one(conn, i, now=NOW, exc=True)["iid"] == rep)
        assert flow.one(conn, folded, now=NOW, exc=True, own=True)["iid"] == folded
        text = f"{tracker.DECISION_PREFIX} 대표의 물음 — 1) 예 2) 아니오"
        issues.decision_from_log(conn, rep, tracker.add_log(conn, rep, text), text)
        conn.commit()
    finally:
        conn.close()
    _code, h = fv.render_panel("T", folded, now=NOW, own=True)
    assert h.startswith(f'<div class="wf-panel" data-panel="{folded}"')
    assert f'data-iid="{rep}"' not in h                # 결정 자리도 그 이슈 몫 — 형제 구성원의 결정 폼이 서지 않는다
    _code, h = fv.render_panel("T", folded, now=NOW)
    assert h.startswith(f'<div class="wf-panel" data-panel="{rep}"') and f'data-iid="{rep}"' in h


def test_one_carries_repo(no_sessions):
    """판 행도 목록처럼 범위(`repo`)를 싣는다 — 「전체」 보기 판 값 표의 「저장소」 줄 재료(이슈 #20284 2.3절)."""
    import repos
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "범위 견본", tags="repo:watchdog")
        row = flow.one(conn, iid, now=NOW, exc=True)
        want = repos.scope_of(conn, iid)
    finally:
        conn.close()
    assert row["repo"] == want and want is not None
