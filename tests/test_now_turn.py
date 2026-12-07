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
import tracker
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


def _lines(h):
    acts = h[h.index('<div class="rp-acts" hidden>'):h.index('<div class="rp-info" hidden>')]
    return re.findall(r"</span> ([^<]+)</(?:button|a)>", acts.split("<div hidden>")[0])


@pytest.mark.parametrize("turn,state", [(CLOSE, "open"), (CLOSE, "doing"), (CLOSE, "hold"), (B2, "open")])
def test_rows_to_close_swipe_left_only_and_leave_the_buttons_to_the_diagnosis(turn, state):
    """결론이 닫기인 행 — 오른쪽 밀기(띄우기)가 없고 왼쪽 「보관」만 있다. 닫기와 띄우기는 누를 때 받는 진단의 바닥 단추다."""
    tag, h = _stall_html(_one([_t(1, turn, state)], [_done_round(1)]))
    assert 'data-swipe-l="archive"' in tag and "data-swipe-r" not in tag and "data-rp-full" in tag
    assert _lines(h) == ["보관", *(["보류로"] if state != "hold" else []), "이슈 열기"]
    assert 'data-rp-src="/issues/1/diag?on=now"' in h and "data-rp-primary" not in h
    for no in ("/sessions/launch", "#launch", "닫기", 'value="done"'):
        assert no not in h, no


def test_hold_line_carries_the_state_it_was_drawn_with():
    _tag, h = _stall_html(_one([_t(1, B2, "open")]))
    f = re.search(r'<form[^>]*action="/issues/1/state".*?</form>', h, re.S).group(0)
    assert 'name="state" value="hold"' in f and 'name="was" value="open"' in f and "data-sw" not in f


def test_cut_row_keeps_launch_and_archive_swipes():
    tag, h = _stall_html(_one([_t(1, CUT)], [_sess(1, "wait", "relaunch", wait_min=180)]))
    assert 'data-swipe-l="archive"' in tag and 'data-swipe-r="resume"' in tag
    assert h.count('data-sw="resume"') == 1 and _lines(h) == ["보관", "보류로", "이슈 열기"]      # 밀기 폼은 판의 줄이 아니다


def test_never_run_row_has_no_round_to_swipe():
    """#1736 — 한 번도 안 돈 이슈는 다음 회차가 없어 밀어 띄우지 않는다. 띄우기는 진단의 바닥 단추다."""
    tag, h = _stall_html(_one([_t(1, B1, "open")]))
    assert "data-swipe-r" not in tag and 'data-swipe-l="archive"' in tag and "다시 띄우기" not in h


@pytest.mark.parametrize("turn,state,sess,word", [
    (B1, "open", [], "띄우기"), (B1, "open", [_done_round(1)], "다시 띄우기"), (PAST, "doing", [], "띄우기"), (CUT, "doing", [], "다시 띄우기"),
    (CUT, "doing", [_sess(1, "wait", "relaunch", wait_min=9)], "다시 띄우기"), (dict(_turn("idle", "대기", ""), ran=2), "doing", [], "다시 띄우기"),
    (dict(_turn("idle", "대기", ""), ran=0), "doing", [], "띄우기")])
def test_launch_button_is_named_like_the_head_line(turn, state, sess, word):
    """돈 회차가 있으면 「다시 띄우기」, 없으면 「띄우기」 — 폼이든 상세로 가는 링크든 같다."""
    (r,) = _part([_one([_t(1, turn, state)], sess)])["stall"]
    assert na.decide([na.stall_hit(r)])["action"]["label"] == word
    assert re.sub(r"<[^>]+>", "", next_view._stall_main(r, "T")).split("play_arrow")[-1].strip() == word


# ── 회차가 보통으로 끝난 진행 이슈(결정 20018.5) ─────────────────────────────────

def _idle(ran):
    return dict(_turn("idle", "대기", ""), ran=ran)


@pytest.mark.parametrize("sess", [[_done_round(1)], [_sess(1, "ended", "stopped")], [_sess(1, "wait", "relaunch", wait_min=9)], []])
def test_round_that_ended_is_called_the_same_word_as_the_detail(sess):
    """멈춤이 아니라 「띄울 차례 · N회차 끝남」 — 끊겼는지는 사슬 판정만 본다(끊김이면 idle 이 아니다)."""
    r = _one([_t(1, _idle(4), "doing")], sess)
    assert (r["now"], r["ran"]) == ("stall", 4)
    _tag, h = _stall_html(r)
    assert _tail(h) == "띄울 차례 · 4회차 끝남" and "멈춤" not in h and "st-warn" in h.split('class="rp-txt"')[0]
    (p,) = _part([r])["stall"]
    assert re.sub(r"<[^>]+>", "", now_view._stall_meta(p)) == "띄울 차례 · 4회차 끝남"
    assert "띄울 차례" in todos._stall_row(dict(na.decide([na.stall_hit(p)]), iid=1), "T")


@pytest.mark.parametrize("sess,bucket", [(_done_round(1), "done"), (_sess(1, "wait", "relaunch", wait_min=9), "me")])
def test_list_row_says_the_same_word(sess, bucket):
    """목록의 행 글도 「띄울 차례 · N회차 끝남」이다 — 최근 끝남의 「회차 끝」도, 잡 폴더가 지워져 세션 목록이 센 「끊김」도 아니다."""
    import flow_view
    said = dict(_turn("idle", "띄울 차례", "4회차 끝남"), ran=4)
    r = _one([_t(1, said, "doing")], [sess])
    assert r["bucket"] == bucket and r["status"].startswith("띄울 차례 · 4회차 끝남") and "끊김" not in r["status"]
    assert flow_view.word_rest(r, "최근 끝남")[0] == "띄울 차례"                       # 고정 행과 대화 목록
    code = {"k": "me", "word": "머지 요청 전", "det": "닫거나 다음 회차를 정할 차례", "none": True}
    tail = re.sub(r"<[^>]+>", "", flow_view.tail(dict(r, code=code)))
    assert tail.startswith("띄울 차례 · 4회차 끝남") and "정할 차례" not in tail
    cut = _one([_t(1, _idle(0), "doing")], [sess])                                    # 세션을 못 읽었거나 안 돌았으면 종전 글
    assert not cut["status"].startswith("띄울 차례") and not cut["round_said"]


def test_by_state_row_and_panel_chip_say_the_same_word():
    """상태별 보기의 행 글과 차례별 오른쪽 판의 상태 칩도 저장된 「진행」이 아니라 「띄울 차례」다. 안 돌았거나 세션을 못 읽으면 저장된 상태다."""
    import issues
    said = dict(_turn("idle", "띄울 차례", "4회차 끝남"), ran=4)
    for state in ("doing", "open"):
        assert issues._turn_text({"state": state, "_turn": said}) == "띄울 차례 · 4회차 끝남"
    assert issues._turn_text({"state": "doing", "_turn": _idle(0)}) == ""
    assert issues._turn_text({"state": "done", "_turn": said}) == ""
    for sess in ([_done_round(1)], [_sess(1, "wait", "relaunch", wait_min=9)], []):
        assert _one([_t(1, said, "doing")], sess)["ended_word"] == "띄울 차례"
    assert _one([_t(1, _idle(0), "doing")], [_done_round(1)])["ended_word"] == ""


def test_fold_of_old_rows_says_the_same_word():
    """하루 넘은 행의 접이 이름도 행과 같은 낱말이다 — 안은 「띄울 차례」인데 접이만 「끊긴 회차」라고 하지 않는다."""
    import flow_view
    import sessionlist as sl
    said = dict(_turn("idle", "띄울 차례", "4회차 끝남"), ran=4)
    old = sl.OLD_RELAUNCH_MIN + 5
    rows = [_one([_t(1, said, "doing")], [_sess(1, "wait", "relaunch", wait_min=old)]),
            _one([_t(2, _idle(0), "doing")], [_sess(2, "wait", "relaunch", wait_min=old)])]
    assert [(r["old_relaunch"], r["round_said"]) for r in rows] == [(True, True), (True, False)]
    folds = re.findall(r'<summary[^>]*>([^<]+)<span class="ids"> — ([^<]+)</span>', flow_view.render_list(rows, token="T"))
    assert folds == [("1일 넘은 띄울 차례 1건", "#1"), ("오래 끊긴 회차 1건(1일 넘게)", "#2")]


def test_doing_issue_that_never_ran_stays_stalled():
    r = _one([_t(1, _idle(0), "doing")])
    assert r["ran"] == 0 and _tail(_stall_html(r)[1]).startswith("멈춤 · 세션 기록 없음")


def test_list_layer_detail_and_now_share_one_word(conn):
    import chain_state
    import diagnose
    i = tracker.create(conn, "회차 둘", size="S")
    tracker.update(conn, i, state="doing")
    for n in (1, 2):
        tracker.add_session(conn, i, "t", bg_id=f"b000000{n}")
    k = chain_state.kind_of(conn, tracker.get(conn, i), live=set())
    assert (k["kind"], k["ran"], k["word"]) == ("idle", 2, "띄울 차례")
    unknown = chain_state.kind_of(conn, tracker.get(conn, i), live=None)      # 세션을 못 읽으면 어느 화면도 끝났다고 하지 않는다
    assert (unknown["kind"], unknown["ran"], unknown["word"]) == ("idle", 0, "대기")
    assert diagnose._idle_first(2) == " · ".join(chain_state.round_end(2)) == "띄울 차례 · 2회차 끝남"
    assert flow.VERDICTS[0][:2] == ("launch", chain_state.round_end(2)[0])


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
    got = re.findall(r'<div class="rp-row rp-2"[^>]*>', sect)
    assert len(got) == 6 and [(" hidden" in x) for x in got] == [False] * 3 + [True] * 3
    # 누르면 판이 열리고 진단은 그때 받는다 — 밀기와 폼은 없고 줄은 「이슈 열기」 하나다(#20018 판 4)
    assert 'data-rp-src="/issues/1/diag?on=now"' in sect and "data-swipe" not in sect and "<form" not in sect and sect.count('class="mi"') == 6
    assert '<span class="nw-k st-acc">예약 10-20</span> · 뜨면 먼저: 조건' in sect
    assert 'data-more="resv"' in sect and "예약 3건 더 보기" in sect
    first, last = sect.split('<div class="rp-row')[1], sect.split('<div class="rp-row')[6]
    assert ">event<" in first and ">account_tree<" in last and "· #9 머지되면" in last


def test_no_reserved_section_when_there_is_none_or_sessions_are_unknown():
    assert "예약" not in _cards() and "예약" not in _cards(sess="pending", resv=[_one([_t(1, RESV)])])


def test_more_button_works_in_the_cards_fragment():
    js = open("web/next.js", encoding="utf-8").read()
    assert "'.nw-todo,.nw-c'" in js
