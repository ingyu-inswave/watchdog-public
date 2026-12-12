"""내 요청(이슈 #20161) — 일의 단계·띠·봤음 판정. 판정 손잡이는 가짜로 넘긴다. 시각은 「오늘 12:00」 기준 상대값이다."""
import datetime as dt

import pytest

import chain_state
import myreq
import myreq_data as d
import myreq_stage as st
import next_action
import tracker

NOW = dt.datetime.combine(dt.date.today(), dt.time(12, 0))
SID = d.SID


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def judge_of(kind="run", word="도는 중", short="", perm=False, live_known=True):
    return lambda iid: {"kind": kind, "word": word, "short": short, "perm": perm, "live_known": live_known}


def never(iid):
    raise AssertionError(f"판정 손잡이를 부르면 안 된다: #{iid}")


def blank_raw(**kw):
    raw = {"msgs": [], "issues": {}, "children": {}, "open_dec": {}, "reports": {}, "merged": {}, "deployed": {},
           "last_log": {}, "todo_open": {}, "seen": {}, "notes": {}, "rounds": {}, "dec_lead": {},
           "new_by_sid": {}, "fwd_by_sid": {}}
    raw.update(kw)
    return raw


def issue_row(iid, state="doing", **kw):
    row = {"id": iid, "title": f"일 {iid}", "state": state, "tags": "", "done_at": None, "created": d.stamp(NOW, 600),
           "end_kind": "", "parent_id": None, "src_session": "", "src_detail": ""}
    row.update(kw)
    return row


def unit_of(stage, iid, sent_last):
    return dict(stage, iid=iid, sent_last=sent_last, hand_at=None)


def test_report_result_is_new_until_seen(conn):
    iid = d.issue(conn, "끝난 일", at=d.stamp(NOW, 300), state="done", done_at=d.stamp(NOW, 30))
    rid = d.report(conn, iid, d.stamp(NOW, 30), verdict="합격선 통과")
    d.merged(conn, iid, d.stamp(NOW, 25))
    d.log(conn, iid, d.stamp(NOW, 20), "[배포] r99")
    since = d.stamp(NOW, 120)
    d.chat(conn, iid, since, SID, "c00000001", "끝난 일을 맡긴다 이렇게")
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    s = st.issue_stage(raw, iid, since, NOW, never)
    assert s["band"] == "res" and s["line"].startswith("배포됨") and s["line"].endswith("합격선 통과")
    assert s["result"] == {"src": "report", "text": "합격선 통과", "at": d.stamp(NOW, 30), "rid": rid, "verdict": True}
    u = unit_of(s, iid, since)
    st.settle(u, raw, NOW)
    assert u["band"] == "new" and u["seen_url"] == f"/issues/{iid}/seen" and u["changed"] == d.stamp(NOW, 30)
    who = next_action.reader(conn)
    assert who is not None
    tracker.seen_set(conn, iid, who, d.stamp(NOW, 10))
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    u = unit_of(st.issue_stage(raw, iid, since, NOW, never), iid, since)
    st.settle(u, raw, NOW)
    assert (u["band"], u["word"], u["seen_url"]) == ("done", "봤음", None)


def test_old_unseen_result_goes_done(conn):
    iid = d.issue(conn, "어제 끝난 일", at=d.stamp(NOW, 2000), state="done", done_at=d.stamp(NOW, 1500))
    d.report(conn, iid, d.stamp(NOW, 1500), verdict="통과")
    d.chat(conn, iid, d.stamp(NOW, 1600), SID, "c00000001", "어제 맡긴 일을 끝내 줘")
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    u = unit_of(st.issue_stage(raw, iid, d.stamp(NOW, 1600), NOW, never), iid, d.stamp(NOW, 1600))
    st.settle(u, raw, NOW)
    assert (u["band"], u["word"], u["seen_by"]) == ("done", "안 봄", "old")


def test_closed_without_report_and_marks(conn):
    """리포트가 없으면 「닫힘 — 리포트 없음」, 절단·머지·남은 사람 확인 표지가 차례로 붙는다."""
    iid = d.issue(conn, "자른 일", at=d.stamp(NOW, 300), state="done", end_kind="절단", done_at=d.stamp(NOW, 20))
    d.merged(conn, iid, d.stamp(NOW, 25))
    conn.execute("INSERT INTO human_todo(issue_id, report_id, text, created) VALUES (?, 0, '폰에서 본다', ?)",
                 (iid, d.stamp(NOW, 20)))
    conn.commit()
    d.chat(conn, iid, d.stamp(NOW, 120), SID, "c00000001", "자른 일을 맡긴다 이렇게")
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    s = st.issue_stage(raw, iid, d.stamp(NOW, 120), NOW, never)
    assert s["marks"] == ["일부(절단)", "머지됨", "사람 확인 남음"]
    assert s["line"] == "일부(절단) · 머지됨 · 사람 확인 남음 · 닫힘 — 리포트 없음"
    assert s["result"] is None and s["at"] == d.stamp(NOW, 20)


def test_handoff_chain_shows_rest_mark(conn):
    a = d.issue(conn, "앞 회차", at=d.stamp(NOW, 600), state="done", end_kind="인계", done_at=d.stamp(NOW, 200))
    b = d.issue(conn, "뒤 회차", at=d.stamp(NOW, 200), state="done", parent_id=a, done_at=d.stamp(NOW, 30))
    d.report(conn, b, d.stamp(NOW, 30), verdict="나머지 끝")
    d.chat(conn, a, d.stamp(NOW, 500), SID, "c00000001", "앞 회차에 맡긴 일을 끝내 줘")
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    s = st.issue_stage(raw, a, d.stamp(NOW, 500), NOW, never)
    assert s["path"] == [a, b] and s["marks"][0] == f"일부 — 나머지 #{b}"
    assert s["result"]["text"] == "나머지 끝"


def test_ask_and_quiet_and_waits():
    raw = blank_raw(issues={1: issue_row(1), 2: issue_row(2, state="open")},
                    open_dec={1: [{"id": 5, "seq": 1, "title": "고를 것", "created": d.stamp(NOW, 50)}]},
                    last_log={1: d.stamp(NOW, 180)})
    since = d.stamp(NOW, 30)
    s = st.issue_stage(raw, 1, since, NOW, judge_of("ask", "결정 기다림"))
    assert (s["band"], s["word"], s["line"], s["why"]) == ("me", "손 필요", "결정 1건 — 고를 것", "dec")
    s = st.issue_stage(raw, 1, since, NOW, judge_of("run"))
    assert (s["band"], s["line"], s["why"]) == ("me", "소식 없음 3시간", "quiet")
    s = st.issue_stage(raw, 1, since, NOW, judge_of("merge", "머지 큐"))
    assert (s["band"], s["word"], s["line"]) == ("run", "기다리는 중", "머지 큐")
    s = st.issue_stage(raw, 2, since, NOW, judge_of("idle", "대기"))
    assert (s["band"], s["line"]) == ("run", "아직 안 띄움")
    s = st.issue_stage(raw, 1, since, NOW, judge_of("idle", "띄울 차례", "1회차 끝남"))
    assert (s["band"], s["line"]) == ("me", "띄울 차례")
    s = st.issue_stage(raw, 1, since, NOW, judge_of("broken", "띄울 차례", "회차가 끊김"))
    assert (s["band"], s["line"]) == ("me", "띄울 차례 · 회차가 끊김")
    s = st.issue_stage(raw, 1, since, NOW, judge_of("wait", "예약", perm=True))
    assert (s["band"], s["line"]) == ("me", "권한 요청")
    raw["last_log"][1] = d.stamp(NOW, 10)
    s = st.issue_stage(raw, 1, since, NOW, judge_of("run"))
    assert (s["band"], s["word"], s["line"]) == ("run", "하는 중", "하는 중 · 30분")


def test_unknown_registry_never_raises_hand():
    raw = blank_raw(issues={1: issue_row(1, state="doing")})
    s = st.issue_stage(raw, 1, d.stamp(NOW, 30), NOW, judge_of("idle", "대기", live_known=False))
    assert (s["band"], s["word"], s["line"]) == ("run", "기다리는 중", "상태 모름")


def test_deleted_issue_goes_done():
    raw = blank_raw()
    s = st.issue_stage(raw, 7, d.stamp(NOW, 30), NOW, never)
    assert (s["band"], s["line"]) == ("done", "이슈 지워짐")
    u = unit_of(s, 7, d.stamp(NOW, 30))
    st.settle(u, raw, NOW)
    assert (u["band"], u["word"], u["seen_url"]) == ("done", "이슈 지워짐", None)


def test_field_answer_then_reply_is_seen(conn):
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 45), SID, "c00000001", "서버 디스크가 얼마나 남았는지 봐 줘")
    d.note(conn, f, d.stamp(NOW, 40), f"#{f} 디스크 40% 남음")
    d.chat(conn, f, d.stamp(NOW, 30), SID, "c00000002", "그러면 로그 폴더를 정리해 줘")
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    myreq.pair(raw)
    groups, _sent = myreq.group(raw)
    units = myreq.units_of(raw, groups)
    calls = []

    def ladder(iid, sid):
        calls.append((iid, sid))
        return {"c00000002": {"st": "read", "branch": ""}}
    s1 = st.field_stage(raw, units[0], NOW, ladder)
    assert (s1["band"], s1["line"], s1["seen_by"], s1["est"]) == ("done", "답 · 디스크 40% 남음", "reply", True)
    u = dict(units[0], **s1)
    st.settle(u, raw, NOW)
    assert (u["band"], u["word"]) == ("done", "봤음")
    s2 = st.field_stage(raw, units[1], NOW, ladder)
    assert (s2["band"], s2["word"], s2["line"]) == ("run", "하는 중", "하는 중 · 읽는 중")
    assert calls == [(f, SID)]


def test_field_answer_unseen_is_new(conn):
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 45), SID, "c00000001", "서버 디스크가 얼마나 남았는지 봐 줘")
    d.note(conn, f, d.stamp(NOW, 40), f"#{f} 디스크 40% 남음")
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    myreq.pair(raw)
    u = myreq.units_of(raw, myreq.group(raw)[0])[0]
    u.update(st.field_stage(raw, u, NOW, never))
    st.settle(u, raw, NOW)
    assert (u["band"], u["seen_url"], u["result"]["src"]) == ("new", None, "answer")


def _field_raw(mid="c00000009"):
    t = NOW - dt.timedelta(minutes=10)
    m = {"k": "c", "id": 9, "mid": mid, "iid": 1, "sid": SID, "sid8": SID[:8], "at": myreq.iso(t), "t": t, "tx": "글"}
    return blank_raw(issues={1: issue_row(1, tags="기술지원")}, msgs=[m]), {"iid": 1, "msgs": [m]}


def test_field_lost_message_needs_hand():
    raw, unit = _field_raw()
    lad = {"c00000009": {"st": "lost", "why": "세션이 이 글을 읽기 전에 멈췄다"}}
    s = st.field_stage(raw, unit, NOW, lambda iid, sid: lad)
    assert (s["band"], s["line"]) == ("me", "글이 세션에 닿지 않았다 — 세션이 이 글을 읽기 전에 멈췄다")


@pytest.mark.parametrize("lad, want", [
    ({"st": "read", "branch": "card"}, ("me", "질문 카드")),
    ({"st": "read", "branch": "cut"}, ("me", "턴이 끊김")),
    ({"st": "sent", "ctx": ""}, ("run", "안 읽음")),
    ({"st": "recv", "ctx": "waking"}, ("run", "깨우는 중")),
    ({"st": "sent", "ctx": "after"}, ("run", "끝난 뒤 보냄")),
    ({"st": "ans"}, ("done", "답함 — 대화에서 보기")),
    (None, ("done", "답함 — 대화에서 보기")),
])
def test_field_ladder_table(lad, want):
    raw, unit = _field_raw()
    s = st.field_stage(raw, unit, NOW, lambda iid, sid: {"c00000009": lad} if lad else {})
    assert (s["band"], s["line"]) == want


def test_make_judge_reads_kind_once(conn, monkeypatch):
    iid = d.issue(conn, "열린 일", at=d.stamp(NOW, 60))
    monkeypatch.setattr(chain_state, "live_ids", lambda c, ids: set())
    calls = []
    real = chain_state.kind_of
    monkeypatch.setattr(chain_state, "kind_of", lambda *a, **kw: calls.append(1) or real(*a, **kw))
    judge = st.make_judge(conn, {iid}, NOW.date().isoformat())
    j = judge(iid)
    assert (j["kind"], j["perm"], j["live_known"]) == ("idle", False, True)
    judge(iid)
    assert len(calls) == 1
    assert judge(99999)["kind"] is None
    monkeypatch.setattr(chain_state, "live_ids", lambda c, ids: None)
    assert st.make_judge(conn, {iid}, NOW.date().isoformat())(iid)["live_known"] is False


def test_ladder_of_without_transcript_is_empty(conn):
    iid = d.issue(conn, "현장", at=d.stamp(NOW, 60), tags="기술지원")
    assert st.ladder_of(conn, iid, "cccccccc-2222-4333-8444-555555555555") == {}
    assert st.ladder_of(conn, iid, "") == {}


def test_answer_record_beats_window(conn):
    """짝 기록(알림 `refs.src_mid`)이 있으면 그 답이다 — 다음 글 뒤에 온 알림이어도 그 덩이의 답이고 어림이 아니다."""
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 60), SID, "c00000001", "서버 디스크가 얼마나 남았는지 봐 줘")
    d.chat(conn, f, d.stamp(NOW, 40), SID, "c00000002", "그리고 로그 폴더 크기도 알려 줘")
    d.note(conn, f, d.stamp(NOW, 30), f"#{f} 디스크 40% 남음", src_mid="c00000001")
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    myreq.pair(raw)
    groups, _sent = myreq.group(raw)
    units = myreq.units_of(raw, groups)
    first = next(u for u in units if u["msgs"][0]["mid"] == "c00000001")
    s = st.field_stage(raw, first, NOW, never)
    assert (s["line"], s["est"], s["seen_by"]) == ("답 · 디스크 40% 남음", False, None)


def test_answer_estimate_without_record_keeps_label(conn):
    """기록 없는 덩이는 기록이 이미 생긴 뒤여도 창 안 답 알림을 답으로 어림한다(「짝 어림」)."""
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.note(conn, f, d.stamp(NOW, 300), f"#{f} 앞선 답", src_mid="c000000aa")
    d.chat(conn, f, d.stamp(NOW, 45), SID, "c00000001", "서버 디스크가 얼마나 남았는지 봐 줘")
    d.note(conn, f, d.stamp(NOW, 40), f"#{f} 디스크 40% 남음")
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    myreq.pair(raw)
    u = myreq.units_of(raw, myreq.group(raw)[0])[0]
    s = st.field_stage(raw, u, NOW, never)
    assert (s["line"], s["est"]) == ("답 · 디스크 40% 남음", True)


def test_answer_recorded_for_another_message_is_not_estimated(conn):
    """다른 글의 기록이 달린 답 알림은 기록 없는 덩이의 어림 답이 되지 않는다 — 답 없음으로 보고 사다리를 읽는다."""
    f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
    d.chat(conn, f, d.stamp(NOW, 45), SID, "c00000001", "서버 디스크가 얼마나 남았는지 봐 줘")
    d.note(conn, f, d.stamp(NOW, 40), f"#{f} 다른 글의 답", src_mid="c000000aa")
    raw = myreq.load(conn, NOW - dt.timedelta(days=7), NOW)
    myreq.pair(raw)
    u = myreq.units_of(raw, myreq.group(raw)[0])[0]
    s = st.field_stage(raw, u, NOW, lambda iid, sid: {"c00000001": {"st": "read", "branch": ""}})
    assert (s["band"], s["line"]) == ("run", "하는 중 · 읽는 중")
