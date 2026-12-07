"""지금 화면·할 일 화면의 끊김·지난 예약·닫을 차례·예약(이슈 #20018, 판 1 작업 5, 시안 판단 13·16·17 · 9절 · 11절).

멈춤 갈래는 최근에 멈춘 것부터 셋이고, 행 글은 시각이 아니라 까닭과 차례를 말한다. 닫을 차례에는 띄우기를 내지 않는다.
예약은 「돌고 있음」 아래 제 절에 이른 때부터 셋이 서고, 누르면 이슈로 간다."""
import re

import pytest

import delegate_model
import flow
import next_action as na
import next_view
import now_list
import now_model
import now_view
import todos
from test_flow import NOW, _ago_iso, _done_round, _issue, _one, _rows, _sess
from test_flow_turn import B1, B2, CLOSE, PAST, RESV, WAIT, _t, _turn

CUT = _turn("broken", "띄울 차례", "회차가 끊김", code="B3", at=_ago_iso(hours=3))


def _part(rows):
    return now_model.partition(rows, now=NOW, last_sess={}, updated={})


def _stall_html(row):
    """손댈 것 절이 그린 멈춤 행 하나 — (여는 태그, 행 전체)."""
    (r,) = _part([row])["stall"]
    d = na.decide([na.stall_hit(r)])
    d["iid"] = r["iid"]
    h = now_list.row_html(d, {"chains": {}}, token="T")
    return re.match(r"<div[^>]*>", h).group(0), h


def _tail(h):
    return re.sub(r"<[^>]+>", "", re.search(r'<div class="rp-tail">(.*?)</div>', h, re.S).group(1))


# ── 재료 ────────────────────────────────────────────────────────────────────

def test_partition_puts_recent_stalls_first_and_collects_reservations():
    later = _turn("resv", "예약 10-30", "뜨면 먼저: x", day="2026-10-30")
    old = _turn("broken", "닫을지 정할 차례", "머지됨 09-25", code="B2", at="2026-09-25T09:00:00")
    rows = _rows([_t(1, old), _t(2, later), _t(3, RESV), _t(4, CUT), _issue(5, "doing")],
                 [_done_round(5, job_at=_ago_iso(hours=5))])
    got = _part(rows)
    assert [r["iid"] for r in got["stall"]] == [4, 5, 1]
    assert [r["iid"] for r in got["resv"]] == [3, 2]
    assert got["stall"][0]["stall_src"] == "turn" and got["stall"][0]["stall_min"] == 180


def test_unseen_report_comes_before_a_newly_standing_stall():
    """대기·보류 이슈의 끊김은 새로 선 멈춤이다 — 안 본 리포트를 먼저 보이고 「그 밖에 멈춤」으로 남는다."""
    (late,) = _part([_one([_t(1, B1, "open")])])["stall"]
    (early,) = _part([_one([_t(1, B1, "doing")])])["stall"]
    rep = {"kind": "rep", "iid": 1}
    d = na.decide([na.stall_hit(late), rep])
    assert (d["kind"], d["also"]) == ("rep", ["멈춤"])
    assert na.decide([na.stall_hit(early), rep])["kind"] == "stall"
    assert na.decide([na.stall_hit(late), {"kind": "fail", "iid": 1}])["kind"] == "fail"


def test_reserved_issue_is_not_offered_in_delegate():
    assert "resv" in delegate_model.BUSY


# ── 손댈 것의 멈춤 행 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("turn,tail", [
    (CUT, "멈춤 · 회차가 끊김 · 띄울 차례"), (B1, "멈춤 · 자동 발사가 막힘 · 띄울 차례"),
    (B2, "멈춤 · 머지됨 10-10 · 닫을지 정할 차례"), (CLOSE, "멈춤 · 3판 모두 끝남 · 닫을 차례"),
    (PAST, "지난 예약 10-10 · 그날 안 떴다")])
def test_stall_row_says_why_and_whose_turn_without_times(turn, tail):
    _tag, h = _stall_html(_one([_t(1, turn)]))
    assert _tail(h) == tail and "마지막 세션" not in h
    assert ("event" in h.split('class="rp-txt"')[0]) is (turn is PAST)         # 지난 예약은 빨간 날짜 아이콘
    assert "st-bad" in h.split('class="rp-txt"')[0]


@pytest.mark.parametrize("state", ["open", "doing", "hold"])
def test_close_row_offers_close_and_the_issue_only(state):
    tag, h = _stall_html(_one([_t(1, CLOSE, state)]))
    assert "data-swipe" not in tag
    for no in ("이어 실행", "/sessions/launch", "#launch", "발사 준비", "대기로", "보관"):
        assert no not in h, no
    primary = h.split("data-rp-primary>")[1]
    assert 'action="/issues/1/state"' in primary and 'name="state" value="done"' in primary and "닫기" in primary
    assert "이슈 열기" in h


def test_landed_row_does_not_launch_first():
    """머지가 들어간 뒤 열린 이슈 — 주 단추는 이슈 열기, 닫기는 줄로, 띄우기는 발사 준비 화면으로만 간다."""
    tag, h = _stall_html(_one([_t(1, B2)], [_done_round(1)]))
    assert "data-swipe-r" not in tag and 'data-swipe-l="archive"' in tag
    assert "/sessions/launch" not in h and "닫기" in h and "발사 준비 화면" in h
    assert "이슈 열기" in h.split("data-rp-primary>")[1] and h.count("이슈 열기") == 1


def test_cut_row_keeps_launch_and_archive_swipes():
    tag, h = _stall_html(_one([_t(1, CUT)], [_sess(1, "wait", "relaunch", wait_min=180)]))
    assert 'data-swipe-l="archive"' in tag and 'data-swipe-r="resume"' in tag
    assert "/sessions/launch" in h.split("data-rp-primary>")[1] and "대기로" not in h


def test_never_run_row_goes_to_the_launch_form():
    """#1736 — 보류에 한 번도 안 돈 이슈는 다음 회차가 없어 이슈의 띄우기로 간다."""
    tag, h = _stall_html(_one([_t(1, B1, "hold")]))
    assert "data-swipe-r" not in tag and 'data-swipe-l="archive"' in tag
    assert 'href="/issues/1#launch"' in h.split("data-rp-primary>")[1] and "이어 실행" not in h


def test_notification_head_row_for_close_opens_the_issue():
    (r,) = _part([_one([_t(1, CLOSE)])])["stall"]
    h = next_view.row_html(na.decide([na.stall_hit(r)]), token="T", back=flow.NOTIF_BACK)
    assert "3판 모두 끝남 · 닫을 차례" in re.sub(r"<[^>]+>", "", h) and "launch" not in h and 'href="/issues/1"' in h


def test_todos_row_leads_with_the_turn_word():
    (r,) = _part([_one([_t(1, CLOSE)])])["stall"]
    h = todos._stall_row(dict(na.decide([na.stall_hit(r)]), iid=1), "T")
    assert "닫을 차례" in h and "/sessions/launch" not in h and "#launch" not in h and "닫기" in h
    assert "data-swipe" not in re.match(r"<[^>]*>", h).group(0)


# ── 예약 절 ─────────────────────────────────────────────────────────────────

def _cards(**kw):
    m = {"ask": [], "stall": [], "run": [], "free": [], "resv": [], "sess": "ok", "note": "", "at": NOW, **kw}
    return now_view.render_cards(m, token="T")


def test_reserved_section_stands_below_running():
    rows = [r for r in _rows([_t(i, RESV, "hold") for i in (1, 2, 3, 4, 5)] + [_t(9, WAIT)])]
    h = _cards(resv=rows)
    assert h.startswith('<div class="nw-c" data-src="/now/cards"') and h.index("돌고 있음") < h.index(">예약 ")
    sect = h[h.index("<h2>예약"):]
    assert sect.startswith('<h2>예약 <span class="nw-cnt">6</span></h2>')
    links = re.findall(r'<a class="rp-row rp-2"[^>]*>', sect)
    assert len(links) == 6 and [("hidden" in x) for x in links] == [False] * 3 + [True] * 3
    assert 'href="/issues/1"' in links[0] and "data-swipe" not in sect and "rp-acts" not in sect and "<form" not in sect
    assert '<span class="nw-k st-acc">예약 10-20</span> · 뜨면 먼저: 조건' in sect
    assert 'data-more="resv"' in sect and "예약 3건 더 보기" in sect
    first, last = sect.split("<a ")[1], sect.split("<a ")[6]
    assert ">event<" in first and ">account_tree<" in last and "· #9 머지되면" in last


def test_no_reserved_section_when_there_is_none_or_sessions_are_unknown():
    assert "예약" not in _cards() and "예약" not in _cards(sess="pending", resv=[_one([_t(1, RESV)])])


def test_more_button_works_in_the_cards_fragment():
    js = open("web/next.js", encoding="utf-8").read()
    assert "'.nw-todo,.nw-c'" in js
