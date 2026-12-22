"""「다음 처리」 카드 후보(이슈 #20421 §3.2)."""
import datetime as dt
import re

import flow
import flow_view as fv
import nextcard
from test_flow_view import _tpl

NOW = dt.datetime(2026, 10, 14, 15, 0, 0)


def _w(iid, **kw):
    kw.setdefault("created", "2026-10-01T09:00:00")
    kw.setdefault("age", 13)
    kw.setdefault("dg", "other")
    row = _tpl(iid, "wait", **kw)
    row["issue"] = dict(row["issue"] or {}, tags=kw.get("tags", ""), prio=kw.get("prio"), state="open")
    return row


def _relaunch(iid, wait_min=4320):
    r = _tpl(iid, "me", wait_min=wait_min, rerun=True)
    r["action"] = dict(r["action"], kind="relaunch", label="다시 띄우기", bg="abcdef0123456789")
    return r


def test_relaunch_first_then_wait_by_wait_key_capped():
    rows = [_w(10, dg="ready", created="2026-10-05T09:00:00"), _w(11, dg="tidy", created="2026-10-09T09:00:00"),
            _w(12, sess_n=1, created="2026-10-12T09:00:00"), _relaunch(1)]
    got = nextcard.picks(rows, flow.WAIT_DEFAULT)
    assert [(p["row"]["iid"], p["kind"]) for p in got] == [(1, "relaunch"), (12, "stall"), (11, "tidy")]
    assert [p["row"]["iid"] for p in nextcard.picks(rows, dict(flow.WAIT_DEFAULT, next_n=5))] == [1, 12, 11, 10]
    assert nextcard.picks(rows, dict(flow.WAIT_DEFAULT, next_n=0)) == []
    assert len(nextcard.picks(rows * 3, dict(flow.WAIT_DEFAULT, next_n=99))) <= flow.NEXT_MAX


def test_excluded_rows():
    """막힘·예약·hold:no-launch·대기열 몫·답할 결정 행은 카드에 안 선다."""
    ask = _tpl(2, "me")
    ask["action"] = dict(ask["action"], kind="answer")
    rows = [_w(20, blocked=True), _tpl(21, "resv"), _w(22, tags="hold:no-launch"), _w(23, dg="queue"), ask, _w(24)]
    assert [p["row"]["iid"] for p in nextcard.picks(rows, flow.WAIT_DEFAULT)] == [24]
    assert nextcard.asks(rows) == 1


def test_why_and_label_words():
    rows = [_relaunch(1, wait_min=4320), _w(12, sess_n=1, rerun=True), _w(11, dg="tidy", age=21), _w(10, dg="ready", age=0),
            _w(9, prio="high", age=12)]
    by = {p["row"]["iid"]: p for p in nextcard.picks(rows, dict(flow.WAIT_DEFAULT, next_n=5))}
    assert (by[1]["why"], by[1]["label"]) == ("진행하다 멈춘 지 3일", "다시 띄우기")
    assert by[12]["why"].startswith("띄운 적 있는 대기 · ") and by[12]["label"] == "다시 띄우기"
    assert (by[11]["why"], by[11]["label"]) == ("정리자가 사람 몫으로 넘김 · 21일째 · 판정하면 맡길 수 있다", "판정하기")
    assert (by[10]["why"], by[10]["label"]) == ("바로 맡길 수 있다 · 오늘 등록", "맡기기")
    assert (by[9]["why"], by[9]["label"]) == ("급함 · 12일째", "열기")


def test_launch_target_is_the_row_launch_path():
    r = _relaunch(1)
    assert fv.launch_target(r) == ("/sessions/launch", (("iid", "1"), ("s", "abcdef01")))
    assert fv.launch_target(_w(12, sess_n=1)) == ("/issues/12#launch", ())


def test_render_card_shape_and_forms():
    rows = [_relaunch(1393), _w(11, dg="tidy"), _w(10, dg="ready"), _w(9, title="<b>굵게</b>")]
    ask = _tpl(2, "me")
    ask["action"] = dict(ask["action"], kind="answer")
    h = nextcard.render(rows + [ask], dict(flow.WAIT_DEFAULT, next_n=5), token="T")
    assert h.startswith('<section class="wf-b wf-next" id="wf-g-next" aria-label="다음 처리">')
    assert "<span>다음 처리 4 · #1393 다시 띄우기 외 3</span>" in h and "답할 결정 1건은 내 차례에" in h
    assert 'data-sf="next" aria-expanded="false" aria-controls="wf-sf-next"' in h and '<div id="wf-sf-next" data-sfbox hidden>' in h
    assert 'action="/sessions/launch"' in h and 'name="s" value="abcdef01"' in h and 'name="back" value="flow"' in h
    assert 'href="/issues/11?edit=1"' in h and 'action="/delegate/give/10"' in h and 'href="/issues/9"' in h
    assert "&lt;b&gt;굵게&lt;/b&gt;" in h and "<b>굵게</b>" not in h
    assert len(re.findall(r'class="btn sm"', h)) == 1 and len(re.findall(r'class="btn sm ghost"', h)) == 3
    assert h.rstrip().endswith('<a class="wf-nx-all" href="/delegate">맡길 거리 모두</a></div></div></section>')


def test_render_card_empty_cases():
    assert nextcard.render([_w(1)], dict(flow.WAIT_DEFAULT, next_n=0), token="T") == ""
    assert nextcard.render([_w(1, blocked=True)], flow.WAIT_DEFAULT, token="T") == ""


def test_unmovable_wait_rows_are_not_candidates():
    """미완 선행을 기다리는 행(「선행 #N 기다림」, blocked 아님)과 wait 꼬리표 행은 손대도 안 굴러가니 카드에 안 선다(리뷰 반영 1)."""
    rows = [_w(30, blockers=[7]), _w(31, tag_word="머지 기다림", tags="wait:merge"), _w(32)]
    assert [p["row"]["iid"] for p in nextcard.picks(rows, flow.WAIT_DEFAULT)] == [32]


def test_give_only_when_delegate_would_take_it():
    """맡기기는 `/delegate` 모집단 규칙(`delegate_model.delegable`)을 통과한 행만 — 못 맡기면 열기(리뷰 반영 1)."""
    rows = [_w(40, dg="ready"), _w(41, dg="ready", tags="wait:other"), _w(42, dg="ready", parent_open=True),
            _w(43, dg="ready", tags="묶음")]
    by = {p["row"]["iid"]: p for p in nextcard.picks(rows, dict(flow.WAIT_DEFAULT, next_n=5))}
    assert by[40]["label"] == "맡기기" and by[40]["kind"] == "ready"
    assert [by[i]["label"] for i in (41, 42, 43)] == ["열기"] * 3
    h = nextcard.render(rows, dict(flow.WAIT_DEFAULT, next_n=5), token="T")
    assert "/delegate/give/40" in h and "/delegate/give/41" not in h and "/delegate/give/42" not in h


def test_launch_rows_must_pass_the_row_can_launch():
    """띄우는 단추는 행(`_session_lines`)과 같은 판정(`flow_view.can_launch`) — 끝난 이슈·산 세션·세션 목록을 모으는 중이면 후보가 아니다(리뷰 반영 2)."""
    done = _relaunch(50)
    done["issue"] = dict(done["issue"], state="done")
    live = _relaunch(51)
    live["session"] = {"live": True}
    pend = _relaunch(52)
    pend["pending"] = True
    stall_live = _w(53, sess_n=1)
    stall_live["session"] = {"live": True}
    ok = _relaunch(54)
    rows = [done, live, pend, stall_live, ok]
    assert [p["row"]["iid"] for p in nextcard.picks(rows, dict(flow.WAIT_DEFAULT, next_n=5))] == [54]
    assert fv.can_launch(ok) and not fv.can_launch(done) and not fv.can_launch(live) and not fv.can_launch(pend)


def test_launch_word_follows_the_row_rule():
    """세션을 띄운 적 있거나 돈 회차가 있으면 「다시 띄우기」 — 행 띄우기 줄과 같은 말(리뷰 반영 4)."""
    r = _w(60, sess_n=2)
    assert fv.launch_word(r) == "다시 띄우기" and nextcard.picks([r], flow.WAIT_DEFAULT)[0]["label"] == "다시 띄우기"
    assert fv.launch_word(_w(61)) == "띄우기"


def _ask(iid, **kw):
    r = _tpl(iid, "me", **kw)
    r["action"] = dict(r["action"], kind="answer")
    return r


def test_ask_count_matches_my_turn_section():
    """안내 줄의 수는 「내 차례」 구획 수와 같은 규칙 — 결정 몫 행(`other`)은 내 차례 수에 안 드니 안 센다(리뷰 반영 6). 고정 행은 내 차례 칸에 서니 센다(이슈 #20619)."""
    ask = _ask
    rows = [ask(70), ask(71, other="dec"), ask(72, pin=True)]
    assert nextcard.asks(rows) == 2
    h = nextcard.render(rows + [_w(73)], flow.WAIT_DEFAULT, token="T")
    assert "답할 결정 2건은 내 차례에" in h
    assert "건은 내 차례에" not in nextcard.render([ask(71, other="dec"), _w(73)], flow.WAIT_DEFAULT, token="T")


def test_title_and_reason_are_one_link():
    """제목과 까닭이 한 링크 — 왼쪽 칸 전체가 누르는 자리다(리뷰 반영 3, dev-standards §2)."""
    h = nextcard.render([_w(9, title="제목", dg="tidy")], flow.WAIT_DEFAULT, token="T")
    assert '<a class="wf-nx-t" href="/issues/9"><span class="wf-nx-ti">#9 제목</span><span class="wf-nx-why">' in h


def test_ask_count_follows_the_layout():
    """「고정 칸 따로」(`pins`) 짜임의 고정 행은 「고정」 칸에 서니 내 차례 안내 수에 안 든다. 다른 두 짜임은 내 차례 칸에 서니 든다(이슈 #20619)."""
    rows = [_ask(70), _ask(72, pin=True)]
    assert nextcard.asks(rows) == nextcard.asks(rows, "state") == nextcard.asks(rows, "under") == 2
    assert nextcard.asks(rows, "pins") == 1
    h = nextcard.render(rows + [_w(73)], flow.WAIT_DEFAULT, token="T", layout="pins")
    assert "답할 결정 1건은 내 차례에" in h and "답할 결정 2건" not in h


def test_top_card_carries_the_folded_mark():
    """`next_at == "top"` 이면 데스크톱도 접은 한 줄이라 표지 클래스를 단다. 대기 앞(공장값)과 열쇠가 없는 값은 지금 꼴 그대로다(이슈 #20619)."""
    rows = [_w(1)]
    mark = 'class="wf-b wf-next wf-nx-top" id="wf-g-next"'
    assert mark in nextcard.render(rows, dict(flow.WAIT_DEFAULT, next_at="top"), token="T")
    for prefs in (flow.WAIT_DEFAULT, {k: v for k, v in flow.WAIT_DEFAULT.items() if k != "next_at"}):
        assert "wf-nx-top" not in nextcard.render(rows, prefs, token="T")
