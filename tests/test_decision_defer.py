"""결정 밀어두기(이슈 #1936) — 밀어 둔 열린 결정은 `/decisions` 목록 맨 아래로 가고(3건까지 행으로, 4건부터 접이 — 이슈 #2309),
메뉴 배지·첫 화면 합계·재알림에서 빠지며, 사람이 되올릴 때까지 머문다. 이슈별 열린 결정 수는 그대로 센다."""
import datetime
import re

import pytest

import batch
import decisions as dmod
import tracker
from helpers import capture_notes


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _noon():
    # 절대 날짜를 박지 않는다 — 조용시간 밖 오늘 낮 시각
    return datetime.datetime.now().replace(hour=12, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def _two(conn):
    """오래된 결정(밀어 둘 것) 하나와 새 결정 하나 — 등록 시각을 갈라 최근순 정렬을 확정한다."""
    old_i = tracker.create(conn, "오래 미룬 이슈", size="M")
    new_i = tracker.create(conn, "새 결정 이슈", size="M")
    old_d = tracker.add_decision(conn, old_i, title="미룰 결정", body="b", options=["가", "나"])
    new_d = tracker.add_decision(conn, new_i, title="지금 결정", body="b", options=["다", "라"])
    conn.execute("UPDATE issue_decision SET created='2026-01-01T00:00:00' WHERE id=?", (old_d,))
    conn.commit()
    return old_i, old_d, new_i, new_d


DAY = "2026-11-19"
FOLD = '<details class="dfr" data-wd-fgroup data-keep-tab="parked">'
SUBHEAD = '<h3 class="meta dl-h">'
HINT = "새로 온 결정은 없다. 밀어 둔 결정은 배지와 재알림에서 빠지므로 여기서만 보인다."


def _park(conn, *days, iid=None):
    """민 날마다 밀어 둔 결정 하나 — `iid` 를 주면 그 이슈에 모으고, 안 주면 결정마다 새 이슈다. [(이슈, 결정)]"""
    out = []
    for n, day in enumerate(days, 1):
        i = iid or tracker.create(conn, f"민 이슈 {n}", size="M")
        d = tracker.add_decision(conn, i, title=f"민 결정 {n}", body="b", options=["가", "나"])
        tracker.defer_decision(conn, d, True, at=f"{day}T09:19:00")
        out.append((i, d))
    return out


def _fresh(conn, n=1):
    iid = tracker.create(conn, "새 이슈", size="M")
    for k in range(n):
        tracker.add_decision(conn, iid, title=f"새 결정 {k + 1}", body="b", options=["가", "나"])
    return iid


def _card():
    """(카드 머리 제목, 알약 수 또는 None, 카드 몸통) — 열림 보기의 「답할 결정」 카드."""
    h = dmod.render_page("tok", {})
    m = re.search(r'<div class="card dlist"(?: data-wd-fgroup)?><div class="card-head"><span class="card-title[^"]*">([^<]*)</span>'
                  r'(?:<span class="pill idle num">(\d+)</span>)?</div>(.*)', h, re.S)
    assert m, "답할 결정 카드가 없다"
    return m.group(1), int(m.group(2)) if m.group(2) else None, m.group(3)


def _parked_rows(html):
    return re.findall(r'<a class="row dl-row"[^>]* data-key="park-\d+".*?</a>', html, re.S)


def test_defer_moves_decision_below_the_new_ones(conn):
    old_i, old_d, _new_i, _new_d = _two(conn)
    code, _b, loc = dmod.handle_defer(old_d, _form(on="1"))
    assert code == 200 and loc == f"/decisions?d={old_d}"
    _t, _n, body = _card()
    assert body.index("지금 결정") < body.index(SUBHEAD) < body.index("미룰 결정")
    # 목록 줄은 대화 결정 카드로 간다 — 되올리기 단추는 그 카드 아래 줄에 있다(이슈 #2403 판단 19·31)
    assert f'href="/issues/{old_i}/talk#dec-{old_d}"' in body[body.index(SUBHEAD):]
    assert "/defer" not in body


@pytest.mark.parametrize("n", [1, 3])
def test_only_parked_up_to_three_stand_as_rows(conn, n):
    """이슈 #2309 판단 5·6 — 남은 것이 있으면 「없음」이라 하지 않고, 누르지 않고 본다."""
    _park(conn, *[DAY] * n)
    title, pill, body = _card()
    assert title == f"답할 결정 {n}건 — 11-19 에 밀어 둔 것" and pill is None
    assert body.index(HINT) < body.index("data-key=\"park-") and len(_parked_rows(body)) == n
    assert FOLD not in body and SUBHEAD not in body
    assert "지금 답할 결정 없음" not in body and "_wdDecide" not in body     # 목록만이라 답 폼 스크립트가 없다(이슈 #2403)


def test_only_parked_from_four_fold(conn):
    _park(conn, *[DAY] * 4)
    title, pill, body = _card()
    assert title == "답할 결정 4건 — 11-19 에 밀어 둔 것" and pill is None
    assert body.index(HINT) < body.index(FOLD)                        # 접힌 채(open 없음)
    fold = body[body.index(FOLD):body.index("</details>")]
    assert "밀어 둔 결정 4건 — 배지·재알림에서 빠짐" in fold and len(_parked_rows(fold)) == 4 == len(_parked_rows(body))
    # 접이는 필터 칸의 접이다(이슈 #20485) — 거르는 동안 맞은 행이 들었으면 열려야 하고, 접이 안 행은 필터 속성을 단다
    assert FOLD.startswith('<details class="dfr" data-wd-fgroup') and fold.count(" data-title=") >= 4


@pytest.mark.parametrize("n", [1, 3])
def test_new_and_up_to_three_parked_stand_under_a_subhead(conn, n):
    """머리마다 자기 아래 행의 결정 수를 적는다 — 카드 머리 알약은 메뉴 배지와 같은 수라 밀어 둔 것을 빼고 센다(이슈 #20115)."""
    _fresh(conn, 2)
    _park(conn, *[DAY] * n)
    title, pill, body = _card()
    assert title == "답할 결정" and pill == 2
    sub = body.index(SUBHEAD)
    assert body.index("새 결정 1") < sub and f"밀어 둔 결정 {n}건 — 배지·재알림에서 빠짐</h3>" in body[sub:]
    assert len(_parked_rows(body[sub:])) == n == len(_parked_rows(body))
    assert FOLD not in body and HINT not in body


def test_new_and_four_parked_fold(conn):
    _fresh(conn)
    _park(conn, *[DAY] * 4)
    title, pill, body = _card()
    assert title == "답할 결정" and pill == 1
    assert body.index("새 결정 1") < body.index(FOLD) < body.index('data-key="park-')
    assert "밀어 둔 결정 4건 — 배지·재알림에서 빠짐" in body and SUBHEAD not in body and HINT not in body


def test_no_open_decision_at_all_stays_empty():
    h = dmod.render_page("tok", {})
    assert "대기 중인 결정 없음" in h and "card dlist" not in h


def test_days_differ_says_since_the_earliest(conn):
    """해를 넘겨도 이른 날이 먼저다 — 보이는 MM-DD 가 아니라 날짜 전체로 견준다."""
    _park(conn, "2026-01-03", "2025-12-30")
    title, _n, body = _card()
    assert title == "답할 결정 2건 — 12-30 부터 밀어 둔 것"
    assert [re.search(r'<span class="dl-k mute">([^<]*)</span>', r).group(1) for r in _parked_rows(body)] \
        == ["12-30 밀어 둠", "01-03 밀어 둠"]                          # 줄 차례는 물은 때 최근순 그대로다


def test_two_parked_in_one_issue_count_as_two_in_one_row(conn):
    """N 과 경계는 결정 수다 — 한 이슈에 넷이면 줄은 하나여도 접는다. 줄의 날은 그 줄에서 가장 이른 날."""
    iid = tracker.create(conn, "한 이슈", size="M")
    first = _park(conn, "2026-11-20", "2026-11-19", iid=iid)[0][1]
    title, _n, body = _card()
    assert title == "답할 결정 2건 — 11-19 부터 밀어 둔 것"
    row, = _parked_rows(body)
    assert f'href="/issues/{iid}/talk#dec-{first}"' in row and "외 1건" in row
    assert f'<span class="dl-k mute">11-19 밀어 둠</span> · <span class="num">#{iid}</span> · ' in row
    _park(conn, DAY, DAY, iid=iid)
    body = _card()[2]
    assert FOLD in body and len(_parked_rows(body)) == 1


@pytest.mark.parametrize("bad", ["어제", "2026-13-40T09:00:00", "20261119T091900"])
def test_odd_defer_time_drops_the_day(conn, bad):
    (_i, d), = _park(conn, DAY)
    conn.execute("UPDATE issue_decision SET deferred_at=? WHERE id=?", (bad, d))
    conn.commit()
    title, _n, body = _card()
    assert title == "답할 결정 1건 — 밀어 둔 것" and '<span class="dl-k mute">밀어 둔 결정</span>' in body


def test_deep_link_to_parked_decision_goes_to_talk_card(conn):
    """이슈 #2403 판단 7·31 — `?d=` 가 밀어 둔 결정을 가리켜도 열린 결정이라 그 결정에서 대화 결정 카드로 넘긴다."""
    old_i, old_d, _new_i, _new_d = _two(conn)
    tracker.defer_decision(conn, old_d, True)
    assert dmod.focus_redirect({"d": [str(old_d)]}) == f"/issues/{old_i}/talk#dec-{old_d}"


def test_undefer_returns_decision_to_list(conn):
    _old_i, old_d, _new_i, _new_d = _two(conn)
    dmod.handle_defer(old_d, _form(on="1"))
    code, _b, _loc = dmod.handle_defer(old_d, _form(on="0"))
    assert code == 200
    html = dmod.render_page("tok", {})
    assert 'class="dfr"' not in html and SUBHEAD not in html and "미룰 결정" in html
    assert tracker.get_decision(conn, old_d)["deferred_at"] is None


def test_all_view_keeps_single_list_and_no_defer_button(conn):
    _old_i, old_d, _new_i, _new_d = _two(conn)
    tracker.defer_decision(conn, old_d, True)
    html = dmod.render_page("tok", {"f": ["all"]})
    assert 'class="dfr"' not in html and SUBHEAD not in html and "/defer" not in html and "미룰 결정" in html


def test_wake_skips_parked_decision(conn, monkeypatch):
    _old_i, old_d, _new_i, new_d = _two(conn)
    tracker.defer_decision(conn, old_d, True)
    sent = capture_notes(monkeypatch)
    assert batch.wake_quiet_decisions(now=_noon()) == 1
    assert len(sent) == 1 and f"d={new_d}" in str(sent[0])
    assert tracker.get_decision(conn, old_d)["notified_at"] is None


def test_defer_rejects_answered_and_bad_on(conn):
    iid = tracker.create(conn, "이슈", size="M")
    did = tracker.add_decision(conn, iid, title="t", body="b")
    assert dmod.handle_defer(did, _form(on="x"))[0] == 400
    assert dmod.handle_defer(999999, _form(on="1"))[0] == 404
    tracker.answer_decision(conn, did, answer="그렇게", by="user")
    assert dmod.handle_defer(did, _form(on="1"))[0] == 409


def test_defer_logs_once_and_reopen_clears(conn):
    iid = tracker.create(conn, "이슈", size="M")
    did = tracker.add_decision(conn, iid, title="t", body="b")
    dmod.handle_defer(did, _form(on="1"))
    dmod.handle_defer(did, _form(on="1"))                             # 되누름은 로그를 늘리지 않는다
    assert sum("[결정 밀어둠]" in e["text"] for e in tracker.logs(conn, iid)) == 1
    tracker.answer_decision(conn, did, answer="a", by="user")
    tracker.reopen_decision(conn, did)
    assert tracker.get_decision(conn, did)["deferred_at"] is None     # 되돌린 결정은 새 물음처럼 위로 선다


def test_parse_decision_path_accepts_defer():
    assert dmod.parse_decision_path("/decisions/12/defer") == (12, "defer")


def test_carry_keeps_parked_flag(conn):
    """리뷰 Important 1 — 이슈를 닫으며 후속으로 이월해도 밀어 둔 채다. 안 이으면 기계 경로가 되올리고 재알림한다."""
    import issues
    parent = tracker.create(conn, "닫힐 이슈", size="M")
    child = tracker.create(conn, "후속 이슈", size="M")
    did = tracker.add_decision(conn, parent, title="넘어갈 결정", body="b", options=["가", "나"])
    tracker.defer_decision(conn, did, True)
    assert issues._carry_decisions(conn, parent, child, tracker.unanswered_decisions(conn, parent)) == 1
    copy = tracker.unanswered_decisions(conn, child)[0]
    assert copy["deferred_at"] == tracker.get_decision(conn, did)["deferred_at"]
    assert conn.execute("SELECT COUNT(*) FROM issue_decision WHERE state='open' AND deferred_at IS NULL").fetchone()[0] == 0
