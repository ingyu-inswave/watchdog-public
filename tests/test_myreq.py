"""내 요청(이슈 #20161) — 글 모으기·짝 어림·묶기·조립. 시각은 「오늘 12:00」 기준 상대값이다."""
import datetime as dt
import json

import pytest

import myreq_data as d
import myreq
import tracker

NOW = dt.datetime.combine(dt.date.today(), dt.time(12, 0))
SID = d.SID
SID2 = d.SID2


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def test_weak_and_clean():
    assert myreq.weak("1.") and myreq.weak("고쳐줘.") and myreq.weak("  지워줘. ")
    assert not myreq.weak("상태 표시줄 차트를 CPU 순으로 바꿔 줘")
    assert myreq.clean('「1) 이렇게 해') == "이렇게 해"


def test_strip_tail():
    assert myreq.strip_tail("화면 깨짐 (#2319 현장)") == "화면 깨짐"
    assert myreq.strip_tail("화면 깨짐 (#2319 현장에서)") == "화면 깨짐"


def test_typed_answer_drops_picked_options():
    opts = json.dumps(["그대로 둔다", "새로 짓는다"])
    assert not myreq.typed_answer("1) 그대로 둔다", opts)
    assert myreq.typed_answer("둘 다 아니고 화면 머리만 고쳐 줘 — 이유는 폰에서 잘려서", opts)


def test_load_reads_chat_and_typed_decisions(conn):
    f = d.issue(conn, "현장", at=d.stamp(NOW, 600), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 30), SID, "c0000aaaa", "hdd 에 뭐가 있는지 알려 줘")
    d.chat(conn, f, d.stamp(NOW, 20), SID, "c0000bbbb", "거둔 글")
    conn.execute("UPDATE issue_session_chat SET state='withdrawn' WHERE mid='c0000bbbb'"); conn.commit()
    did = d.decision_answer(conn, f, d.stamp(NOW, 10), "둘 다 아니고 화면 머리만 고쳐 줘 — 폰에서 잘려서")
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    assert [m["k"] for m in raw["msgs"]] == ["c", "d"]
    assert raw["msgs"][0]["href"] == f"/issues/{f}/talk#m-c0000aaaa"
    # 사람이 쓴 글이 있는 답은 흐름의 내 말풍선으로 데려간다(이슈 #20260)
    assert raw["msgs"][1]["href"] == f"/issues/{f}/talk#m-dec-{did}"


def test_load_skips_picked_decision_and_groups_lead(conn):
    """보기를 고른 답은 빠지고, 같은 분에 답한 결정 둘의 묶음 첫 결정(흐름 답 줄 열쇠)을 잰다. 손으로 쓴 답은 제 말풍선으로 간다."""
    f = d.issue(conn, "작업", at=d.stamp(NOW, 600))
    d.decision_answer(conn, f, d.stamp(NOW, 50), "1) 가")
    at = d.stamp(NOW, 10)
    first = d.decision_answer(conn, f, at, "첫 결정은 둘 다 아니고 다른 길로 가 줘 — 까닭은 따로 적었다")
    second = d.decision_answer(conn, f, at, "둘째 결정도 손으로 적은 답이다 — 화면 머리를 고쳐 줘")
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    assert [m["did"] for m in raw["msgs"]] == [first, second]
    assert raw["dec_lead"][second] == first
    assert raw["msgs"][1]["href"] == f"/issues/{f}/talk#m-dec-{second}"       # 묶음이 아니라 제 말풍선(이슈 #20260)


def test_load_reads_issue_facts_and_chain(conn):
    a = d.issue(conn, "앞 회차", at=d.stamp(NOW, 900), state="done", end_kind="인계")
    b = d.issue(conn, "뒤 회차", at=d.stamp(NOW, 100), parent_id=a)
    d.chat(conn, a, d.stamp(NOW, 800), SID, "c00000001", "앞 회차에 보낸 긴 글이다 이것은")
    rid = d.report(conn, b, d.stamp(NOW, 50), verdict="통과")
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    assert set(raw["issues"]) == {a, b}
    assert [c["id"] for c in raw["children"][a]] == [b]
    assert raw["reports"][b][0]["id"] == rid


# ------------------------------------------------------------ 작업 2 — 짝 어림과 두 묶기

def _shape(conn, days=7):
    raw = myreq.load(conn, NOW - dt.timedelta(days=days), NOW)
    myreq.pair(raw)
    groups, sent = myreq.group(raw)
    units = myreq.units_of(raw, groups)
    return raw, groups, sent, units


def test_one_message_two_issues_and_two_messages_one_issue(conn):
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 100), SID, "c00000001", "1.")
    b = d.issue(conn, "끊긴 회차 정리", at=d.stamp(NOW, 98), src_session=SID[:8], src_detail="issue-new")
    c = d.issue(conn, "빈 담당 막기", at=d.stamp(NOW, 97), src_session=SID[:8], src_detail="issue-new")
    d.chat(conn, f, d.stamp(NOW, 60), SID, "c00000002", "메뉴 숫자가 겹쳐 보여")
    d.chat(conn, f, d.stamp(NOW, 55), SID, "c00000003", "같이 하나로 묶어서 고쳐 줘")
    e = d.issue(conn, "메뉴 숫자 겹침", at=d.stamp(NOW, 54), src_session=SID[:8], src_detail="issue-new")
    raw, groups, sent, units = _shape(conn)
    by = {u["iid"]: u for u in units}
    assert by[b]["group"] == by[c]["group"] and by[b]["kind"] == "hand" and by[b]["est"]
    assert by[b]["group"] is not None and by[e]["group"] is None
    assert [m["mid"] for m in by[e]["msgs"]] == ["c00000002", "c00000003"]
    sents = myreq.sents_of(raw, sent, units)
    assert [len(s["units"]) for s in sents] == [1, 2]          # 새것 먼저: (-60·-55 → #e), (-100 → #b·#c)


def test_forward_log_pairs_existing_issue(conn):
    """창 글 뒤 그 창 세션이 있던 이슈에 남긴 `[#N 현장에서]` 기록은 「있던 이슈」 넘김이다."""
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    a = d.issue(conn, "있던 일", at=d.stamp(NOW, 800))
    d.chat(conn, f, d.stamp(NOW, 30), SID, "c00000001", "이건 있던 일에 붙여서 고쳐 줘")
    d.fwd_log(conn, a, d.stamp(NOW, 28), SID[:8], f"[#{f} 현장에서] 붙인다")
    raw, _g, _s, units = _shape(conn)
    assert raw["msgs"][0]["hand"] == [{"iid": a, "how": "있던 이슈", "at": d.stamp(NOW, 28), "est": True}]
    assert [(u["kind"], u["iid"]) for u in units] == [("hand", a)]


def test_weak_message_attaches_to_previous_chunk(conn):
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 200), SID, "c00000001", "상태 표시줄 차트를 CPU 순으로 바꿔 줘")
    d.chat(conn, f, d.stamp(NOW, 20), SID, "c00000002", "고쳐줘.")
    raw, groups, sent, units = _shape(conn)
    assert len(groups) == 1 and len(sent) == 1
    assert [m["mid"] for m in units[0]["msgs"]] == ["c00000001", "c00000002"]
    assert units[0]["title"] == "상태 표시줄 차트를 CPU 순으로 바꿔 줘"
    sents = myreq.sents_of(raw, sent, units)
    assert len(sents) == 1 and sents[0]["title"] == "상태 표시줄 차트를 CPU 순으로 바꿔 줘"


def test_working_issue_chunks_split_by_report(conn):
    w = d.issue(conn, "작업 이슈", at=d.stamp(NOW, 900), state="doing")
    w1 = d.chat(conn, w, d.stamp(NOW, 500), SID, "c00000001", "첫 요청으로 화면 머리를 고쳐 줘")
    d.report(conn, w, d.stamp(NOW, 450), verdict="고쳤다")
    w2 = d.chat(conn, w, d.stamp(NOW, 400), SID2, "c00000002", "둘째 요청으로 목록 줄 높이를 바꿔 줘")
    w3 = d.chat(conn, w, d.stamp(NOW, 380), SID, "c00000003", "셋째 요청으로 아이콘 색도 맞춰 줘")
    _raw, groups, sent, units = _shape(conn)
    assert [[m["id"] for m in g] for g in groups] == [[w1], [w2, w3]]
    assert len(sent) == 3                                       # 보낸 요청은 창(세션)마다 따로다
    assert [u["kind"] for u in units] == ["chunk", "chunk"]


def test_answer_note_cuts_chunk(conn):
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 45), SID, "c00000001", "서버 디스크가 얼마나 남았는지 봐 줘")
    d.note(conn, f, d.stamp(NOW, 40), f"#{f} 디스크 40% 남음")
    d.chat(conn, f, d.stamp(NOW, 38), SID, "c00000002", "그러면 로그 폴더를 정리해 줘")
    _raw, groups, sent, units = _shape(conn)
    assert len(groups) == 2 and len(sent) == 2 and len(units) == 2


def test_picked_answer_title_uses_question(conn):
    """고른 답만 친 덩이 — 결과 단위 제목은 세션이 물은 것, 보낸 요청 제목은 물음 + 「글」 고름. 물음이 없으면 이슈 제목 + 「글」."""
    f = d.issue(conn, "현장 (#2319 현장)", at=d.stamp(NOW, 900), tags="기술지원")
    d.note(conn, f, d.stamp(NOW, 50), f"#{f} 어느 쪽으로 갈까")
    d.chat(conn, f, d.stamp(NOW, 40), SID, "c00000001", "1")
    raw, _g, sent, units = _shape(conn)
    assert units[0]["title"] == "어느 쪽으로 갈까" and units[0]["question"] == "어느 쪽으로 갈까"
    assert myreq.sents_of(raw, sent, units)[0]["title"] == "어느 쪽으로 갈까 — 「1」 고름"
    d.chat(conn, f, d.stamp(NOW, 5), SID2, "c00000002", "2")     # 다른 창 글 — 아래에서 답 알림을 지워 물음이 없다
    conn.execute("DELETE FROM notification"); conn.commit()
    _raw, _g, _s, units = _shape(conn)
    assert [u["title"] for u in units] == ["현장 — 「1」", "현장 — 「2」"]


# ------------------------------------------------------------ 작업 4 — 조립·두 보기·찾기·판 하나

def judge_by(kinds, default="idle"):
    """이슈별 가짜 판정 — `kinds` 는 {iid: kind}."""
    words = {"ask": "결정 기다림", "run": "도는 중", "idle": "대기", "merge": "머지 큐"}
    return lambda iid: {"kind": kinds.get(iid, default), "word": words.get(kinds.get(iid, default), ""), "short": "",
                        "perm": False, "live_known": True}


def no_ladder(iid, sid):
    return {}


def days_ago(n, minutes=0):
    return d.stamp(NOW, n * 1440 + minutes)


def test_result_view_bands_and_order(conn):
    m = d.issue(conn, "손 필요한 일", at=d.stamp(NOW, 600), state="doing")
    d.chat(conn, m, d.stamp(NOW, 200), SID, "c00000001", "손 필요한 일을 맡긴다 이렇게")
    did = d.open_decision(conn, m, d.stamp(NOW, 100), title="어느 쪽")
    n1 = d.issue(conn, "첫 결과", at=d.stamp(NOW, 600), state="done", done_at=d.stamp(NOW, 30))
    d.chat(conn, n1, d.stamp(NOW, 300), SID, "c00000002", "첫 결과가 날 일을 맡긴다")
    r1 = d.report(conn, n1, d.stamp(NOW, 30), verdict="첫 결과 통과")
    n2 = d.issue(conn, "둘째 결과", at=d.stamp(NOW, 600), state="done", done_at=d.stamp(NOW, 60))
    d.chat(conn, n2, d.stamp(NOW, 280), SID2, "c00000003", "둘째 결과가 날 일을 맡긴다")
    d.report(conn, n2, d.stamp(NOW, 60), verdict="둘째 결과 통과")
    r = d.issue(conn, "아직 안 띄운 일", at=d.stamp(NOW, 600))
    d.chat(conn, r, d.stamp(NOW, 250), SID, "c00000004", "아직 안 띄운 일을 맡긴다")
    o = d.issue(conn, "오래된 일", at=days_ago(9), state="done", done_at=days_ago(8))
    d.chat(conn, o, days_ago(8, 60), SID, "c00000005", "오래전에 맡긴 일을 끝내 줘")
    d.report(conn, o, days_ago(8), verdict="옛 결과")
    v = myreq.result_view(conn, NOW, judge=judge_by({m: "ask"}), ladder=no_ladder)
    assert v["counts"] == {"me": 1, "new": 2, "run": 1, "done": 0}
    assert [u["iid"] for u in v["bands"]["new"]] == [n1, n2]
    me = v["bands"]["me"][0]
    assert (me["line"], me["open"], me["no"]) == ("결정 1건 — 어느 쪽", f"/issues/{m}/talk#dec-{did}", m)
    new = v["bands"]["new"][0]
    assert (new["open"], new["talk"], new["seen_url"]) == (f"/issues/{n1}/report/{r1}", f"/issues/{n1}/talk",
                                                           f"/issues/{n1}/seen")
    assert v["bands"]["run"][0]["line"] == "아직 안 띄움"
    only = myreq.result_view(conn, NOW, band="new", judge=judge_by({m: "ask"}), ladder=no_ladder)
    assert only["bands"]["me"] == [] and len(only["bands"]["new"]) == 2 and only["counts"]["me"] == 1


def test_empty_console_views(conn):
    v = myreq.result_view(conn, NOW, judge=judge_by({}), ladder=no_ladder)
    assert v["counts"] == {"me": 0, "new": 0, "run": 0, "done": 0} and v["done_today"] == 0
    assert myreq.sent_view(conn, NOW, judge=judge_by({}), ladder=no_ladder) == {"days": [], "more": 0, "next_before": None}


def _daily(conn, ns):
    w = d.issue(conn, "작업", at=days_ago(30), state="doing")
    for n in ns:
        d.chat(conn, w, days_ago(n, 10), SID, f"c{n:08d}", f"{n}일 전에 보낸 요청 글이다 이렇게")
    return w


def test_sent_view_first_page_is_three_days(conn):
    _daily(conn, [0, 1, 2, 3])
    v = myreq.sent_view(conn, NOW, judge=judge_by({}), ladder=no_ladder)
    today = NOW.date()
    assert [day for day, _ in v["days"]] == [today - dt.timedelta(days=k) for k in (0, 1, 2)]
    assert v["more"] == 1 and v["next_before"] == today - dt.timedelta(days=2)
    s = v["days"][0][1][0]
    assert s["title"] == "0일 전에 보낸 요청 글이다 이렇게" and len(s["dests"]) == 1
    assert s["dests"][0]["key"] == s["units"][0]


def test_sent_view_before_pages_by_seven_days(conn):
    _daily(conn, [0, 3, 9, 10])
    before = NOW.date() - dt.timedelta(days=2)
    v = myreq.sent_view(conn, NOW, before=before, judge=judge_by({}), ladder=no_ladder)
    assert [day for day, _ in v["days"]] == [NOW.date() - dt.timedelta(days=k) for k in (3, 9)]
    assert v["more"] == 1 and v["next_before"] == before - dt.timedelta(days=7)
    v = myreq.sent_view(conn, NOW, before=before - dt.timedelta(days=7), judge=judge_by({}), ladder=no_ladder)
    assert [day for day, _ in v["days"]] == [NOW.date() - dt.timedelta(days=10)]
    assert (v["more"], v["next_before"]) == (0, None)


def test_sent_view_before_skips_empty_weeks(conn):
    """「더 앞」은 앞에 글이 실제로 있는 가장 늦은 날을 가리킨다 — 빈 주가 끼어도 더 앞 글에 닿고, 첫 쪽이 비어도 단추가 선다."""
    _daily(conn, [0, 12])
    kw = {"judge": judge_by({}), "ladder": no_ladder}
    v = myreq.sent_view(conn, NOW, **kw)
    assert [day for day, _ in v["days"]] == [NOW.date()]
    assert (v["more"], v["next_before"]) == (1, NOW.date() - dt.timedelta(days=11))
    v = myreq.sent_view(conn, NOW, before=v["next_before"], **kw)
    assert [day for day, _ in v["days"]] == [NOW.date() - dt.timedelta(days=12)]
    assert (v["more"], v["next_before"]) == (0, None)


def test_sent_view_empty_first_page_still_reaches_older(conn):
    _daily(conn, [20])
    v = myreq.sent_view(conn, NOW, judge=judge_by({}), ladder=no_ladder)
    assert v["days"] == [] and (v["more"], v["next_before"]) == (1, NOW.date() - dt.timedelta(days=19))


def test_search_ignores_dates_and_hash(conn):
    f = d.issue(conn, "현장", at=days_ago(41), tags="기술지원")
    d.chat(conn, f, days_ago(40), SID, "c00000001", "이 화면 머리 글자를 키워 줘")
    x = d.issue(conn, "머리 글자 키우기", at=days_ago(40, -2), src_session=SID[:8], src_detail="issue-new")
    d.chat(conn, f, d.stamp(NOW, 30), SID, "c00000002", "오늘은 다른 것을 물어본다 디스크")
    kw = {"judge": judge_by({}), "ladder": no_ladder}
    assert myreq.result_view(conn, NOW, **kw)["counts"]["run"] == 0          # 40일 전 넘김은 결과 기준에 안 실린다
    for q in (f"#{x}", str(x), "화면 키워"):
        v = myreq.search(conn, NOW, q, "result", **kw)
        rows = [u for b in v["bands"].values() for u in b]
        assert [u["iid"] for u in rows] == [x], q
        assert v["capped"] is False
    v = myreq.search(conn, NOW, "화면 디스크", "result", **kw)
    assert sum(v["counts"].values()) == 0
    v = myreq.search(conn, NOW, f"#{x}", "sent", **kw)
    assert [s["title"] for _day, ss in v["days"] for s in ss] == ["이 화면 머리 글자를 키워 줘"]
    assert v["days"][0][1][0]["dests"][0]["iid"] == x


def test_search_window_answer_stays_with_its_question(conn):
    """기술지원 창의 뒤 답 알림이 같은 창의 앞 요청까지 맞히지 않는다(독립 확인 2회차 — 「자바」가 일곱 줄을 남겼다)."""
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 300), SID, "c00000001", "알림 묶어 보내는 일을 이슈로 올려 줘")
    a = d.issue(conn, "알림 묶어 보내기", at=d.stamp(NOW, 298), src_session=SID[:8], src_detail="issue-new")
    d.chat(conn, f, d.stamp(NOW, 100), SID, "c00000002", "고객사 서버에 깔린 자바 버전을 알려 줘")
    d.note(conn, f, d.stamp(NOW, 95), "자바 17 이 깔려 있다")
    kw = {"judge": judge_by({a: "run"}), "ladder": no_ladder}
    v = myreq.search(conn, NOW, "자바", "sent", **kw)
    assert [s["title"] for _day, ss in v["days"] for s in ss] == ["고객사 서버에 깔린 자바 버전을 알려 줘"]
    v = myreq.search(conn, NOW, "자바", "result", **kw)
    rows = [u for b in v["bands"].values() for u in b]
    assert [u["key"] for u in rows] == ["u:chunk:%d:%s" % (f, rows[0]["key"].split(":")[-1])] and len(rows) == 1


def test_search_caps_newest_first(conn, monkeypatch):
    w = d.issue(conn, "작업", at=days_ago(5), state="doing")
    for n in range(3):
        d.chat(conn, w, d.stamp(NOW, 300 - n * 100), SID, f"c{n:08d}", f"찾을 낱말 {n}번째 글이다")
        d.report(conn, w, d.stamp(NOW, 250 - n * 100), verdict=f"결과 {n}")
    monkeypatch.setattr(myreq, "SEARCH_MAX", 2)
    v = myreq.search(conn, NOW, "찾을", "result", judge=judge_by({w: "run"}), ladder=no_ladder)
    rows = [u for b in v["bands"].values() for u in b]
    assert v["capped"] is True and len(rows) == 2


def test_item_by_key(conn):
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 100), SID, "c00000001", "두 가지를 이슈로 나눠서 올려 줘")
    b = d.issue(conn, "끊긴 회차 정리", at=d.stamp(NOW, 98), src_session=SID[:8], src_detail="issue-new")
    c = d.issue(conn, "빈 담당 막기", at=d.stamp(NOW, 97), src_session=SID[:8], src_detail="issue-new")
    kw = {"judge": judge_by({}), "ladder": no_ladder}
    built = myreq.build(conn, NOW, since=NOW - dt.timedelta(days=30), **kw)
    key = next(u["key"] for u in built["units"] if u["iid"] == b)
    assert myreq.item(conn, NOW, key, **kw)["iid"] == b
    s = myreq.item(conn, NOW, built["sents"][0]["key"], **kw)
    assert sorted(u["iid"] for u in s["dests"]) == sorted([b, c])
    assert myreq.item(conn, NOW, "u:hand:0:0", **kw) is None
    assert myreq.item(conn, NOW, "zz", **kw) is None


def test_issue_number_only_on_issue_rows(conn):
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 200), SID, "c00000001", "서버에 무엇이 깔려 있는지 알려 줘")
    d.chat(conn, f, d.stamp(NOW, 100), SID, "c00000002", "이건 이슈로 올려서 고쳐 줘")
    x = d.issue(conn, "올린 일", at=d.stamp(NOW, 98), src_session=SID[:8], src_detail="issue-new")
    units = myreq.build(conn, NOW, since=NOW - dt.timedelta(days=30), judge=judge_by({}), ladder=no_ladder)["units"]
    by = {u["kind"]: u for u in units}
    ask = by["chunk"]
    assert (ask["no"], ask["talk"], ask["go"]) == (None, f"/issues/{f}/talk#m-c00000001", f"/issues/{f}/talk#m-c00000001")
    assert (by["hand"]["no"], by["hand"]["talk"]) == (x, f"/issues/{x}/talk")


def test_hand_and_direct_chunk_merge(conn):
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    a = d.issue(conn, "있던 일", at=d.stamp(NOW, 800), state="doing")
    d.chat(conn, f, d.stamp(NOW, 100), SID, "c00000001", "이건 있던 일에 붙여서 고쳐 줘")
    d.fwd_log(conn, a, d.stamp(NOW, 98), SID[:8], f"[#{f} 현장에서] 붙인다")
    d.chat(conn, a, d.stamp(NOW, 60), SID2, "c00000002", "있던 일 세션에 직접 보낸 글이다 이렇게")
    units = myreq.build(conn, NOW, since=NOW - dt.timedelta(days=30), judge=judge_by({a: "run"}), ladder=no_ladder)["units"]
    assert len(units) == 1
    u = units[0]
    assert (u["kind"], u["iid"], u["band"]) == ("hand", a, "run")
    assert [m["mid"] for m in u["msgs"]] == ["c00000001", "c00000002"]
    assert u["key"] == f"u:hand:{a}:{u['msgs'][0]['id']}"


def test_build_memo_follows_data(conn, monkeypatch):
    """판정 손잡이 없이 부르면 같은 자료로는 메모를 돌려주고, 자료가 바뀌면 다시 짓는다."""
    import chain_state
    monkeypatch.setattr(chain_state, "live_ids", lambda c, ids: set())
    myreq._MEMO.clear()
    w = d.issue(conn, "작업", at=d.stamp(NOW, 600))
    d.chat(conn, w, d.stamp(NOW, 100), SID, "c00000001", "첫 글로 일을 맡긴다 이렇게")
    since = NOW - dt.timedelta(days=30)
    one = myreq.build(conn, NOW, since=since)
    assert myreq.build(conn, NOW, since=since) is one
    d.chat(conn, w, d.stamp(NOW, 50), SID, "c00000002", "둘째 글로 일을 더 맡긴다")
    two = myreq.build(conn, NOW, since=since)
    assert two is not one and len(two["units"][0]["msgs"]) == 2


def test_deleted_hand_issue_links_back_to_sent_message(conn):
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 100), SID, "c00000001", "이건 이슈로 올려서 고쳐 줘")
    x = d.issue(conn, "올린 일", at=d.stamp(NOW, 98), src_session=SID[:8], src_detail="issue-new")
    conn.execute("DELETE FROM issue WHERE id=?", (x,)); conn.commit()
    conn.execute("INSERT INTO issue_log(issue_id, at, text, src_session, src_detail) VALUES (?,?,?,?, 'issue-log')",
                 (x, d.stamp(NOW, 97), f"[#{f} 현장에서] 붙인다", SID[:8]))
    conn.commit()
    v = myreq.result_view(conn, NOW, judge=judge_by({}), ladder=no_ladder)
    u = v["bands"]["done"][0]
    assert (u["iid"], u["line"], u["word"], u["no"]) == (x, "이슈 지워짐", "이슈 지워짐", None)
    assert u["talk"] == u["open"] == u["go"] == f"/issues/{f}/talk#m-c00000001"


# ------------------------------------------------------------ 판 2 — 짝 기록이 먼저, 기록 없으면 어림

def test_records_one_to_two_and_two_to_one(conn):
    """한 글이 이슈 둘을 만들고(어림 창 밖이어도 잇는다), 글 둘이 이슈 하나로 묶인다(`issue-log --src-mid`)."""
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 400), SID, "c0000000a", "끊긴 회차와 빈 담당을 각각 이슈로 올려 줘")
    a = d.issue(conn, "끊긴 회차 정리", at=d.stamp(NOW, 280), src_mid="c0000000a")
    b = d.issue(conn, "빈 담당 막기", at=d.stamp(NOW, 279), src_mid="c0000000a")
    d.chat(conn, f, d.stamp(NOW, 100), SID, "c0000000b", "메뉴 숫자가 겹쳐 보여")
    d.chat(conn, f, d.stamp(NOW, 70), SID, "c0000000c", "그 겹침과 같이 배지 색도 고쳐 줘")
    c = d.issue(conn, "메뉴 숫자 겹침", at=d.stamp(NOW, 68), src_mid="c0000000b")
    d.fwd_log(conn, c, d.stamp(NOW, 67), SID[:8], "같은 이슈로 묶음", src_mid="c0000000c")
    raw, _g, _s, _u = _shape(conn)
    m1 = next(m for m in raw["msgs"] if m["mid"] == "c0000000a")
    assert [(h["iid"], h["how"], h["est"]) for h in m1["hand"]] == [(a, "새 이슈", False), (b, "새 이슈", False)]
    units = myreq.build(conn, NOW, since=NOW - dt.timedelta(days=30), judge=judge_by({}), ladder=no_ladder)["units"]
    by = {u["iid"]: u for u in units}
    assert set(by) == {a, b, c} and not any(u["est"] for u in units)
    assert [m["mid"] for m in by[c]["msgs"]] == ["c0000000b", "c0000000c"]


def test_estimate_without_record_even_after_records_exist(conn):
    """기록이 없는 글은 기록이 이미 생긴 뒤여도 시각으로 어림하고 「짝 어림」 표지를 단다(넘김을 잃지 않는다)."""
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.issue(conn, "앞서 기록된 일", at=d.stamp(NOW, 300), src_mid="c000000aa")
    d.chat(conn, f, d.stamp(NOW, 100), SID, "c00000001", "이건 이슈로 올려서 고쳐 줘")
    x = d.issue(conn, "기록 없는 새 이슈", at=d.stamp(NOW, 98), src_session=SID[:8], src_detail="issue-new")
    raw, _g, _s, units = _shape(conn)
    assert "enabled_at" not in raw
    assert [(h["iid"], h["est"]) for h in raw["msgs"][0]["hand"]] == [(x, True)]
    assert [(u["kind"], u["iid"], u["est"]) for u in units] == [("hand", x, True)]


def test_estimate_keeps_label(conn):
    """기록 없는 글은 판 1 그대로 시각으로 어림하고 「짝 어림」 표지를 단다."""
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 600), SID, "c00000001", "이건 이슈로 올려서 고쳐 줘")
    x = d.issue(conn, "어림으로 잇는 이슈", at=d.stamp(NOW, 598), src_session=SID[:8], src_detail="issue-new")
    d.issue(conn, "나중 기록", at=d.stamp(NOW, 300), src_mid="c000000aa")
    raw, _g, _s, units = _shape(conn)
    assert [(h["iid"], h["est"]) for h in raw["msgs"][0]["hand"]] == [(x, True)]
    assert [(u["iid"], u["est"]) for u in units] == [(x, True)]


def test_recorded_issue_is_not_estimated_for_another_message(conn):
    """다른 글의 기록이 달린 새 이슈·넘김 기록은 기록 없는 글의 어림 후보에서 빠진다 — 한 이슈가 두 글로 갈라지지 않는다."""
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    a = d.issue(conn, "있던 일", at=d.stamp(NOW, 800))
    d.chat(conn, f, d.stamp(NOW, 100), SID, "c00000001", "이건 이슈로 올려서 고쳐 줘")
    did = d.decision_answer(conn, f, d.stamp(NOW, 99), "둘 다 아니고 따로 이슈로 떼서 화면 머리만 고쳐 줘")
    x = d.issue(conn, "결정 답이 만든 일", at=d.stamp(NOW, 98), src_session=SID[:8], src_detail="issue-new",
                src_mid=f"dec-{did}")
    d.fwd_log(conn, a, d.stamp(NOW, 97), SID[:8], f"[#{f} 현장에서] 붙인다", src_mid=f"dec-{did}")
    raw, _g, _s, _u = _shape(conn)
    by = {m["k"]: m for m in raw["msgs"]}
    assert by["c"]["hand"] == []
    assert [(h["iid"], h["est"]) for h in by["d"]["hand"]] == [(x, False), (a, False)]


def test_decision_answer_record_pairs(conn):
    """결정 답의 짝 값은 `dec-<결정 id>` 다."""
    w = d.issue(conn, "작업", at=d.stamp(NOW, 600))
    did = d.decision_answer(conn, w, d.stamp(NOW, 100), "둘 다 아니고 따로 이슈로 떼서 화면 머리만 고쳐 줘")
    y = d.issue(conn, "뗀 일", at=d.stamp(NOW, 95), src_mid=f"dec-{did}")
    raw, _g, _s, units = _shape(conn)
    assert [(h["iid"], h["how"], h["est"]) for h in raw["msgs"][0]["hand"]] == [(y, "새 이슈", False)]
    assert [(u["kind"], u["iid"]) for u in units] == [("hand", y)]


def test_resend_chain_shows_once(conn):
    """다시 보내기 사슬(`resend_of`)은 한 글이다 — 못 간 옛 행은 빠지고 새 행만 남는다."""
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    old = d.chat(conn, f, d.stamp(NOW, 30), SID, "c00000001", "서버 디스크가 얼마나 남았는지 봐 줘")
    conn.execute("UPDATE issue_session_chat SET state='failed' WHERE id=?", (old,)); conn.commit()
    new = tracker.add_session_chat(conn, f, SID, "c00000002", "socket", "서버 디스크가 얼마나 남았는지 봐 줘", (),
                                   resend_of=old)
    conn.execute("UPDATE issue_session_chat SET created=?, updated=? WHERE id=?", (d.stamp(NOW, 29),) * 2 + (new,))
    conn.commit()
    raw, groups, _s, _u = _shape(conn)
    assert [m["id"] for m in raw["msgs"]] == [new]
    assert [[m["id"] for m in g] for g in groups] == [[new]]


def test_first_page_dest_keys_match_result_view(conn):
    """보낸 순서 첫 쪽의 간 곳 열쇠는 결과 기준 줄 열쇠와 같다 — 결과 기준은 같은 이슈의 넘김 없는 덩이를 날짜 없이 합친다."""
    w = d.issue(conn, "작업", at=days_ago(25), state="doing")
    d.chat(conn, w, days_ago(20), SID, "c00000001", "스무 날 전에 맡긴 첫 요청 글이다 이렇게")
    d.chat(conn, w, d.stamp(NOW, 30), SID, "c00000002", "오늘 같은 이슈에 더 맡기는 요청 글이다")
    kw = {"judge": judge_by({w: "run"}), "ladder": no_ladder}
    rv = myreq.result_view(conn, NOW, **kw)
    res_keys = {u["key"] for b in rv["bands"].values() for u in b}
    sv = myreq.sent_view(conn, NOW, **kw)
    dests = [k for _day, ss in sv["days"] for s in ss for k in s["units"]]
    assert dests and set(dests) <= res_keys


def test_item_finds_older_page_dest_by_message(conn):
    """더 앞 쪽은 그 쪽 범위로 묶어 열쇠가 모든 글로 묶은 열쇠와 다를 수 있다 — `item` 은 열쇠의 이슈·첫 글로도 찾는다."""
    w = d.issue(conn, "작업", at=days_ago(70), state="doing")
    d.chat(conn, w, days_ago(60), SID, "c00000001", "예순 날 전에 맡긴 첫 요청 글이다 이렇게")
    d.chat(conn, w, days_ago(35), SID, "c00000002", "서른다섯 날 전에 같은 이슈에 더 맡긴 글이다")
    kw = {"judge": judge_by({w: "run"}), "ladder": no_ladder}
    v = myreq.sent_view(conn, NOW, before=NOW.date() - dt.timedelta(days=34), **kw)
    key = v["days"][0][1][0]["units"][0]
    hit = myreq.item(conn, NOW, key, **kw)
    assert hit is not None and hit["iid"] == w and "c00000002" in [m["mid"] for m in hit["msgs"]]
