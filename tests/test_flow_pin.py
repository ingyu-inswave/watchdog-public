"""차례별 보기 고정 구획(이슈 #20011 판 1) — 행 재료(`flow.rows` 의 pin·pin_rank, bucket 은 그대로), 그리는 층의 맨 위
고정 구획(`flow_view.render_list`)과 정렬 손잡이, 길게 누르기 시트의 고정·고정 해제 줄, 끌기 스크립트(`web/pinsort.js`)와
밀기 엔진(`web/swipe.js`)의 손잡이 가드."""
import os
import re

import pytest
from helpers import new_issue

import flow
import flow_view as fv
import tracker
import ui
from test_flow_page import NOW, TODAY, _issue, _rows

WEB = os.path.join(os.path.dirname(fv.__file__), "web")


def _read(name):
    with open(os.path.join(WEB, name), encoding="utf-8") as f:
        return f.read()


def _pinned(iid, rank, state="open", **kw):
    return _issue(iid, state, pinned=1, pin_rank=rank, **kw)


def _section(h, key):
    m = re.search(rf'<section class="wf-b" id="wf-g-{key}"[^>]*>.*?</section>', h, re.S)
    return m.group(0) if m else ""


def _pin_box(h):
    """첫 고정 묶음(`div.wf-pins`, 칸마다 하나 — 이슈 #20619) — 묶음 머리부터 그 칸 끝까지(그 뒤는 고정 밖 행)."""
    m = re.search(r'<div class="wf-pins" data-pinsort.*?</section>', h, re.S)
    return m.group(0) if m else ""


def _keys(h):
    return re.findall(r'data-nav-item data-key="(issue-\d+)"', h)


# ── flow.rows ────────────────────────────────────────────────────────────────

def test_rows_carry_pin_and_rank_without_moving_the_bucket():
    got = {r["iid"]: r for r in _rows([_pinned(1, 2), _issue(2), _issue(3, _pinned=1, _pin_rank=1)])}
    assert got[1]["pin"] is True and got[1]["pin_rank"] == 2 and got[1]["bucket"] == "wait"
    assert got[2]["pin"] is False and got[2]["pin_rank"] is None
    assert got[3]["pin"] is True and got[3]["pin_rank"] == 1          # 접힌 사슬 — 구성원 any · 최솟값


def test_pinned_closed_row_survives_the_done_cap():
    closed = [_issue(i, "done", done_at=f"2026-10-{i:02d}T10:00:00") for i in range(2, 10)]
    old_pin = _pinned(1, 1, "done", done_at="2026-09-01T10:00:00")
    got = _rows(closed + [old_pin])
    ids = [r["iid"] for r in got]
    assert 1 in ids                                                      # 늦게 닫힌 5개 밖이어도 남는다
    assert len([r for r in got if r["bucket"] == "done" and not r.get("pin")]) == flow.DONE_CAP


@pytest.fixture
def cold_sessions(monkeypatch):
    import sessionlist as sl
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


def test_collect_brings_pinned_issues_only_for_the_turn_view(cold_sessions, monkeypatch):
    conn = tracker.connect()
    try:
        a = new_issue(conn, "고정한 옛 이슈")
        conn.execute("UPDATE issue SET state='done', done_at='2026-01-01T10:00:00' WHERE id=?", (a,))
        conn.commit()
        tracker.set_pinned(conn, a, 1)
        # 목록 상한·최근 끝남 밖에 있게 한다 — 둘 다 비게 만든다
        monkeypatch.setattr(tracker, "recent_done", lambda conn, limit: [])
        real = tracker.list_issues
        monkeypatch.setattr(tracker, "list_issues",
                            lambda conn, **kw: [r for r in real(conn, **kw) if r["id"] != a])
        turn = flow.collect(conn, now=NOW, done_facts=True, branches=False)
        now_ = flow.collect(conn, now=NOW, branches=False)
    finally:
        conn.close()
    assert a in [i["id"] for i in turn["issues"]]
    assert a not in [i["id"] for i in now_["issues"]]


def _hide_from_list(monkeypatch, *ids):
    """목록 상한·최근 끝남 밖에 있게 — 둘 다에서 뺀다."""
    monkeypatch.setattr(tracker, "recent_done", lambda conn, limit: [])
    real = tracker.list_issues
    monkeypatch.setattr(tracker, "list_issues",
                        lambda conn, **kw: [r for r in real(conn, **kw) if r["id"] not in ids])


def test_collect_pins_arg_brings_pinned_issues_without_done_facts(cold_sessions, monkeypatch):
    """판 2 D1 — `pins=True` 는 `done_facts` 없이도 고정 이슈를 모집단에 더한다(대화 목록 고정 자리·메뉴 숫자 배지)."""
    conn = tracker.connect()
    try:
        a = new_issue(conn, "고정한 닫힌 이슈")
        conn.execute("UPDATE issue SET state='done', done_at='2026-01-01T10:00:00' WHERE id=?", (a,))
        conn.commit()
        tracker.set_pinned(conn, a, 1)
        _hide_from_list(monkeypatch, a)
        on = flow.collect(conn, now=NOW, branches=False, pins=True)
        off = flow.collect(conn, now=NOW, branches=False)
    finally:
        conn.close()
    assert a in [i["id"] for i in on["issues"]]
    assert a not in [i["id"] for i in off["issues"]]
    assert "exceptions" not in on                                        # 끝난 행 재료는 여전히 done_facts 몫


def test_pin_rows_orders_by_pin_rank_null_first_and_skips_archived(cold_sessions, monkeypatch):
    conn = tracker.connect()
    try:
        a = new_issue(conn, "둘째 고정")
        b = new_issue(conn, "첫째 고정")
        c = new_issue(conn, "옛 고정(차례 없음)")
        d = new_issue(conn, "보관한 고정")
        e = new_issue(conn, "고정 아님")
        closed = new_issue(conn, "고정한 닫힌 이슈")
        conn.execute("UPDATE issue SET state='done', done_at='2026-01-01T10:00:00' WHERE id=?", (closed,))
        for iid in (b, a, d, closed):
            tracker.set_pinned(conn, iid, 1)
        conn.execute("UPDATE issue SET pinned=1, pin_rank=NULL WHERE id=?", (c,))
        conn.execute("UPDATE issue SET archived_until='2099-01-01' WHERE id=?", (d,))
        conn.commit()
        _hide_from_list(monkeypatch, closed, d)
        got = fv.pin_rows(conn, now=NOW)
    finally:
        conn.close()
    ids = [r["iid"] for r in got]
    assert ids == [c, b, a, closed]                                      # NULL 앞 → pin_rank 차례, 닫힌 고정도
    assert e not in ids and d not in ids
    assert all(r.get("pin") for r in got)


def test_pinned_repair_issue_is_not_a_pin_row_or_a_talk_top_line(cold_sessions):
    """자동 수리 이슈(`auto:repair`, 이슈 #20277)는 고정해도 대화 목록 고정 자리·`talk_top` 에 안 선다 — 그 잡 줄이 보인다."""
    conn = tracker.connect()
    try:
        a = new_issue(conn, "고정한 일반 이슈")
        r = new_issue(conn, "고정한 수리 이슈", tags=tracker.REPAIR_TAG)
        loose = new_issue(conn, "고정 안 한 수리 이슈", tags=tracker.REPAIR_TAG)
        tracker.add_decision(conn, loose, title="물음", body="")          # 내 차례라 자리가 남으면 서던 줄이다
        tracker.add_decision(conn, new_issue(conn, "답 기다리는 일반 이슈"), title="물음", body="")
        for iid in (a, r):
            tracker.set_pinned(conn, iid, 1)
        ids = [x["iid"] for x in fv.pin_rows(conn, now=NOW)]
    finally:
        conn.close()
    assert a in ids and r not in ids
    html = fv.talk_top(5, now=NOW)
    assert "고정한 일반 이슈" in html and "답 기다리는 일반 이슈" in html
    assert "고정한 수리 이슈" not in html and "고정 안 한 수리 이슈" not in html


def test_pin_rows_chain_shows_open_member_and_orders_by_min_pinned_rank(cold_sessions, monkeypatch):
    """사슬(머지 전 리뷰) — 고정한 닫힌 시작점 a(차례 3) → 고정한 닫힌 a2(차례 1) → 열린 a3(고정 아님, 표시 이슈). 행은 a3 으로
    서고 고정이며, 차례는 고정 구성원 최솟값(1)이라 단독 고정 b(차례 2)보다 앞이다. 일이 안 끝난 시작점 a 는 제 행으로 선다(이슈 #20657)."""
    conn = tracker.connect()
    try:
        a = new_issue(conn, "사슬 시작")
        a2 = new_issue(conn, "사슬 둘째")
        a3 = new_issue(conn, "사슬 셋째")
        b = new_issue(conn, "단독 고정")
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (a, a2))
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (a2, a3))
        conn.execute("UPDATE issue SET state='done', done_at='2026-01-01T10:00:00' WHERE id IN (?,?)", (a, a2))
        for iid, rank in ((a, 3), (a2, 1), (b, 2)):
            conn.execute("UPDATE issue SET pinned=1, pin_rank=? WHERE id=?", (rank, iid))
        conn.commit()
        got = fv.pin_rows(conn, now=NOW)
    finally:
        conn.close()
    assert [r["iid"] for r in got] == [a3, b, a]
    chain = got[0]
    assert chain["pin"] is True and chain["pin_rank"] == 1 and set(chain["member_ids"]) == {a2, a3}


# ── flow_view.render_list ───────────────────────────────────────────────────

def test_pin_order_subset_keeps_hidden_tab():
    """고정 넷(작업 A·B, 기술지원 C·D, 자리 1~4 를 A·C·B·D 가 나눠 가짐) — 이슈 목록은 보이는 A·B 만 `B,A` 로 보낸다(#20145 판 3).
    A·B 의 자리(1·3)만 서로 바뀌고 가려진 탭의 C·D 는 pin_rank 그대로다(숨은 고정을 다시 매기지 않는 계약)."""
    conn = tracker.connect()
    try:
        a, c, b, d = (new_issue(conn, t) for t in ("작업 A", "기술지원 C", "작업 B", "기술지원 D"))
        for i in (a, c, b, d):
            assert tracker.set_pinned(conn, i, 1)
        rank = lambda i: tracker.get(conn, i)["pin_rank"]            # noqa: E731
        assert [rank(i) for i in (a, c, b, d)] == [1, 2, 3, 4]
        assert tracker.pin_order(conn, [b, a])
        assert [rank(i) for i in (b, a)] == [1, 3]
        assert [rank(i) for i in (c, d)] == [2, 4]
    finally:
        conn.close()


def test_pins_head_their_own_section_in_pin_rank_order():
    rows = _rows([_issue(1), _pinned(2, 2), _pinned(3, 1), _pinned(4, None),
                  _pinned(5, 3, "done", done_at=TODAY + "T09:00:00")])
    h = fv.render_list(rows, token="TOK")
    assert re.findall(r'<section class="wf-b" id="wf-g-([a-z]+)"', h) == ["wait", "unseen"]     # 상태마다 칸(이슈 #20619) — 고정만의 칸은 없다
    assert _keys(_section(h, "wait")) == ["issue-4", "issue-3", "issue-2", "issue-1"]     # 옛 고정(NULL)은 앞 — 새 고정은 끝에 붙는다
    assert _keys(_section(h, "unseen")) == ["issue-5"]                    # 고정한 닫힌 이슈도 제 칸에
    assert not hasattr(fv, "_pin_order_key")                              # 자는 상태별 목록과 같은 tracker.pin_key 하나
    assert _pin_box(h).startswith('<div class="wf-pins" data-pinsort data-token="TOK">') and h.count("data-pinsort") == 2
    p = fv.render_list(rows, token="TOK", layout="pins")
    assert re.findall(r'<section class="wf-b" id="wf-g-([a-z]+)"', p) == ["pin", "wait"] and "wf-dot pin" in p
    assert _keys(_section(p, "pin")) == ["issue-4", "issue-3", "issue-2", "issue-5"] and _keys(_section(p, "wait")) == ["issue-1"]


def test_handle_only_on_pin_section_rows():
    rows = _rows([_issue(1), _pinned(2, 1)])
    h = fv.render_list(rows, token="TOK")
    pin = _section(h, "wait")
    pin, wait = pin[:pin.index('data-sf="new"')], pin[pin.index('data-sf="new"'):]
    assert pin.count('class="drag-h wf-pin-h"') == 1 and 'data-pin-iid="2"' in pin
    assert "wf-pin-h" not in wait and "data-pin-iid" not in wait
    # 손잡이는 본문 링크 밖(형제) — 링크 안이면 끌기가 누름이 된다. 차례: 펼침 칸(button.wf-xp 또는 span.wf-xs) · a.wf-go · 손잡이(오른쪽 끝, 이슈 #20361 A3)
    row = pin[pin.index('data-pin-iid="2"'):]
    go_at = row.index('<a class="wf-go"')
    assert go_at < row.index('class="drag-h wf-pin-h"')
    assert go_at < row.index('</a>', go_at) < row.index('class="drag-h wf-pin-h"')       # 링크가 닫힌 뒤(링크 밖)
    xp = [i for i in (row.find('class="wf-xp'), row.find('class="wf-xs')) if i >= 0]
    assert xp and min(xp) < go_at
    assert "drag_indicator" in ui.icon("drag_indicator")
    assert "drag_indicator" in open(os.path.join(os.path.dirname(fv.__file__), "assets", "msr-icons.txt"),
                                    encoding="utf-8").read().split()


def test_no_pin_section_without_pins():
    h = fv.render_list(_rows([_issue(1)]), token="TOK")
    assert 'id="wf-g-pin"' not in h and "data-pinsort" not in h


def test_pins_count_in_their_own_section():
    """고정 행은 제 칸에 센다(이슈 #20619). 짜임 `pins` 만 고정 칸으로 옮겨 센다."""
    rows = _rows([_issue(1), _pinned(2, 1), _pinned(3, 2, "done", done_at=TODAY + "T09:00:00")])
    n = fv.bucket_counts(rows)
    assert n["pin"] == 0 and n["wait"] == 2 and n["done"] == 1
    assert fv.subtitle(rows) == "내 차례 0 · 진행 중 0 · 기다림 0 · 최근 끝남 1 · 대기 2"
    p = fv.bucket_counts(rows, layout="pins")
    assert p["pin"] == 2 and p["wait"] == 1 and p["done"] == 0
    assert fv.subtitle(rows, layout="pins").startswith("고정 2 · 내 차례 0")
    assert not fv.subtitle(_rows([_issue(1)]), layout="pins").startswith("고정")
    assert 'id="wf-g-done"' not in fv.render_list(rows, token="TOK")


def test_filter_applies_inside_the_pin_section():
    rows = _rows([_pinned(1, 1, title="사과"), _pinned(2, 2, title="배")])
    h = fv.render_list(rows, token="TOK", q="사과")
    assert _keys(_pin_box(h)) == ["issue-1"]
    h = fv.render_list(rows, token="TOK", q="없는글")
    assert "data-pinsort" not in h


# ── 시트 줄 ─────────────────────────────────────────────────────────────────

def _pin_form(h):
    tail = h[h.index('<div class="rp-acts" hidden>'):]
    m = re.search(r'<form data-pl="pin" action="/issues/(\d+)/pin" method="post" data-wf-json="/issues/\1/talk/pin">(.*?)</form>', tail, re.S)
    return m


@pytest.mark.parametrize("pinned,word,fill", [(False, "고정", False), (True, "고정 해제", True)])
def test_sheet_offers_pin_toggle_returning_to_flow(pinned, word, fill):
    (r,) = _rows([_pinned(5, 1) if pinned else _issue(5)])
    h = fv.row_html(r, token="T")
    m = _pin_form(h)
    assert m and m.group(1) == "5"
    body = m.group(2)
    assert 'name="token" value="T"' in body and 'name="back" value="flow"' in body
    # 토글이 아니라 뜻 — 「고정 해제」는 사슬 전체를 푼다(issues.handle_pin on=0)
    assert f'name="on" value="{0 if pinned else 1}"' in body
    assert f'{ui.icon("push_pin", fill=fill)} {word}</button>' in body


def test_done_sheet_also_offers_pin_toggle():
    (r,) = _rows([_issue(5, "done", done_at=TODAY + "T09:00:00")])
    assert fv._recent_done(r)
    m = _pin_form(fv.row_html(r, token="T"))
    assert m and m.group(1) == "5" and "고정</button>" in m.group(2)


def test_issueless_row_has_no_pin_line():
    from test_flow_page import _sess
    (r,) = _rows([], sess=[_sess(None, "wait", "question", bg="dddddddd")])
    assert "/pin" not in fv.row_html(r, token="T")


# ── CSS · JS ────────────────────────────────────────────────────────────────

def test_handle_css_has_a_finger_target_and_no_touch_scroll():
    from helpers import css_rule
    rule = css_rule(ui.CSS, ".wf-pin-h")
    assert "touch-action:none" in rule and "min-width:44px" in rule and "cursor:grab" in rule
    assert css_rule(ui.CSS, ".wf-dot.pin")
    # 거르기(issuefind.js)가 숨긴 고정 행이 flex 로 되살아나지 않게 — `.wf-row[hidden]{display:none}` 를 이기면 안 된다
    assert "\n.wf-row[data-pin-iid]{" not in ui.CSS
    assert "display:flex" in css_rule(ui.CSS, ".wf-row[data-pin-iid]:not([hidden])")


def test_pinsort_saves_to_pin_order_and_not_on_cancel():
    js = _read("pinsort.js")
    assert "/issues/pin-order" in js and "window.WD_BASE" in js
    assert "[data-pinsort] [data-pin-iid]>.drag-h" in js
    assert "setPointerCapture" in js
    cancel = js[js.index("function cancel("):]
    cancel = cancel[:cancel.index("\n  }") + 4]
    assert "send(" not in cancel and "fetch(" not in cancel
    assert "addEventListener('pointercancel',cancel)" in js
    assert "location.reload()" in js
    # 캡처가 실패해 up/cancel 이 영영 안 온 끌기는 다음 pointerdown 이 먼저 거둔다(.dnd 가 30초 갱신을 영영 막지 않게)
    down = js[js.index("document.addEventListener('pointerdown'"):]
    down = down[:down.index("\n  });")]
    assert "if(drag)cancel(" in down and "if(drag||" not in down
    # 저장이 끝날 때까지 dnd 를 둔다 — 놓기 전에 떠난 30초 조각이 놓은 뒤 도착해 옛 차례를 그리지 않게
    send = js[js.index("function send("):]
    send = send[:send.index("\n  }\n")]
    assert "classList.remove('dnd')" in send


def test_pinsort_is_loaded_with_flow_page():
    assert "PINSORT_JS" in open(fv.__file__, encoding="utf-8").read()
    assert ui.PINSORT_JS == _read("pinsort.js")


def test_flow_refresh_waits_while_dragging_a_pin():
    js = _read("flow.js")
    busy = js[js.index("function busy(){"):]
    busy = busy[:busy.index("\n  }")]
    assert "[data-pinsort].dnd" in busy


def test_swipe_skips_owned_targets_on_both_row_gestures():
    js = _read("swipe.js")
    starts = [m.start() for m in re.finditer(r"document\.addEventListener\('pointerdown',function\(e\)\{", js)]
    # 행 밀기(첫째)와 길게 누르기(둘째) — 둘 다 손잡이(.drag-h, 시트의 OWNED)에서 시작하지 않는다
    for s in starts[:2]:
        head = js[s:js.index("\n  },", s)]
        assert "if(owned(e.target))return;" in head
    assert ".drag-h" in _read("sheet.js")


def test_collect_hides_personal_issue_promoted_to_team(cold_sessions):
    """팀으로 올려 봉한 개인 이슈(이슈 #20404)는 고정했어도 행으로 서지 않는다 — 같은 일이 새 번호 행 하나로 선다. 새 행은 옛 번호를 단다."""
    import json
    import migrate
    import teamrange
    conn = tracker.connect()
    try:
        old, new = new_issue(conn, "올린 일"), new_issue(conn, "팀 사본")
        tracker.set_pinned(conn, old, 1)
        migrate.seal_one(conn, old, new, f"/issues/{new}")
        conn.execute("UPDATE issue SET state='done', done_at=?, end_kind='완료' WHERE id=?", (f"{TODAY}T09:00:00", new))
        conn.execute("INSERT INTO setting(key, value, updated) VALUES (?,?,?)",
                     (teamrange.RANGES_KEY, json.dumps({"issue": [new, new]}), f"{TODAY}T09:00:00"))
        conn.commit()
        got = flow.collect(conn, now=NOW, done_facts=True, branches=False)
        ids = [i["id"] for i in got["issues"]]
        assert old not in ids and new in ids
        rows = flow.rows(**{k: v for k, v in got.items() if k not in ("notes", "stale")})
        assert old not in [r["iid"] for r in rows]
        assert next(r for r in rows if r["iid"] == new)["promoted_from"] == old
    finally:
        conn.close()
