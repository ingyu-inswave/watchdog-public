"""이슈 목록 거르기 칸의 내 글 맞춤(이슈 #20525 판 1) — `widefind`. 시각은 지금 기준 상대값이다."""
import datetime as dt

import pytest

import myreq_data as d
import tracker
import widefind
from helpers import index_docs, new_issue

NOW = dt.datetime.now().replace(microsecond=0)


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def test_said_reads_sent_chat_and_typed_answer_only(conn):
    a = d.issue(conn, "화면 고치기", at=d.stamp(NOW, 600)); b = d.issue(conn, "다른 일", at=d.stamp(NOW, 600))
    d.chat(conn, a, d.stamp(NOW, 30), d.SID, "c0000aaaa", "폰에서 머리가 잘린다. 코끼리 그림도 봐 줘")
    d.chat(conn, b, d.stamp(NOW, 20), d.SID, "c0000bbbb", "코끼리 거둔 글")
    conn.execute("UPDATE issue_session_chat SET state='withdrawn' WHERE mid='c0000bbbb'"); conn.commit()
    d.decision_answer(conn, b, d.stamp(NOW, 10), "둘 다 아니고 기린 화면 머리만 고쳐 줘 — 폰에서 잘려서")
    d.decision_answer(conn, a, d.stamp(NOW, 5), "하늘색", options=("하늘색", "보라색"))   # 보기 글 그대로 — 친 글이 아니다
    s = widefind.load_said(conn, "코끼리 기린 12 #12 하늘색")
    assert s.words == {"코끼리": frozenset({a}), "기린": frozenset({b}), "하늘색": frozenset()}   # 번호꼴은 안 본다
    assert [m.kind for m in s.by_issue[b]] == ["dec"] and s.by_issue[a][0].key.startswith("c")
    assert widefind.load_said(conn, "") == widefind.EMPTY_SAID


def test_said_follows_handoff_chain_and_issue_made_from_my_message(conn):
    old = d.issue(conn, "옛 회차", at=d.stamp(NOW, 900), state="done", end_kind="인계")
    new = d.issue(conn, "새 회차", at=d.stamp(NOW, 800), parent_id=old)
    w = d.issue(conn, "조수 창", at=d.stamp(NOW, 900), tags="조수")
    d.chat(conn, old, d.stamp(NOW, 850), d.SID, "c0000cccc", "하마 사진을 붙여 줘")
    d.chat(conn, w, d.stamp(NOW, 60), d.SID, "c0000dddd", "얼룩말 이슈 하나 만들어 줘")
    made = d.issue(conn, "만든 이슈", at=d.stamp(NOW, 59), src_mid="c0000dddd")
    assert widefind.load_said(conn, "하마").words["하마"] == frozenset({old, new})
    assert widefind.load_said(conn, "얼룩말").words["얼룩말"] == frozenset({w, made})


def test_said_ignores_case_and_keeps_like_wildcards_literal(conn):
    a = d.issue(conn, "무관", at=d.stamp(NOW, 600))
    d.chat(conn, a, d.stamp(NOW, 30), d.SID, "c0000eeee", "ABC 화면 50%_할인")
    assert widefind.load_said(conn, "abc").words["abc"] == frozenset({a})
    assert widefind.load_said(conn, "50%_").words["50%_"] == frozenset({a})
    assert widefind.load_said(conn, "5_%").words["5_%"] == frozenset()


def test_line_only_when_my_message_was_needed(conn):
    a = d.issue(conn, "필터 칸 넓히기", at=d.stamp(NOW, 600))
    d.chat(conn, a, d.stamp(NOW, 30), d.SID, "c0000ffff", "첫 문장이다. 폰에서 필터 칩이 잘린다! 셋째 문장")
    s = widefind.load_said(conn, "필터 잘린다")
    assert s.words_for([a, 999]) == frozenset({"필터", "잘린다"})
    line = s.line_for("필터 잘린다", [a], "필터 칸 넓히기")
    assert line.text == "폰에서 필터 칩이 잘린다!" and line.kind == "chat"
    assert widefind.load_said(conn, "필터").line_for("필터", [a], "필터 칸 넓히기") is None   # 제목만으로 맞는다
    assert widefind.load_said(conn, "필터 없는말").line_for("필터 없는말", [a], "필터 칸 넓히기") is None   # 안 맞는 행


def test_sentence_cuts_around_the_word():
    assert widefind.sentence("첫 문장이다. 폰에서 칩이 잘린다! 셋째", ["잘린다"]) == "폰에서 칩이 잘린다!"
    got = widefind.sentence("가" * 200 + " 코끼리 " + "나" * 200, ["코끼리"])
    assert "코끼리" in got and got.startswith("…") and got.endswith("…") and len(got) <= widefind.SAID_CUT + 2
    assert widefind.sentence("줄\n<b>\"따옴\"</b>", ["따옴"]) == "<b>\"따옴\"</b>"   # 줄 하나, 이스케이프는 그리는 쪽 몫


def test_filter_match_takes_said_words_but_not_for_numbers():
    m = tracker.filter_match
    assert m("필터 잘린다", "필터 칸", [1], said={"잘린다"}) and not m("필터 잘린다", "필터 칸", [1])
    assert not m("필터 없는말", "필터 칸", [1], said={"잘린다"})
    assert not m("77", "무관", [1], said={"77"})                       # 번호꼴은 내 글로 안 맞는다


def test_filter_sql_widens_title_words_with_said_ids(conn):
    a = new_issue(conn, "필터 칸 넓히기"); b = new_issue(conn, "다른 일")
    said = {"잘린다": frozenset({a, b})}
    ids = lambda q: sorted(r["id"] for r in tracker.list_issues(conn, q=q, said=said))   # noqa: E731
    assert ids("필터 잘린다") == [a] and ids("잘린다") == sorted([a, b]) and ids("필터 없는말") == []
    assert tracker._filter_sql("12", said={"12": frozenset({5})}) == tracker._filter_sql("12")
    assert tracker.made_count(conn, "필터 잘린다", said=said) == tracker.made_rows(conn, q="필터 잘린다", said=said)["total"] == 1
    assert tracker.made_rows(conn, q="잘린다", said=said, order="done")["total"] == 0    # 처리된 순 조인에서도 조각이 선다


def test_filter_sql_with_thousands_of_said_ids(conn):
    a = new_issue(conn, "흔한 일")
    said = {"화면": frozenset(range(100000, 103000)) | {a}}
    assert [r["id"] for r in tracker.list_issues(conn, q="화면", said=said)] == [a]


def test_body_hits_map_kinds_to_issues_and_skip_list_matches(conn):
    t = new_issue(conn, "코뿔소 제목"); b = new_issue(conn, "본문 이슈"); r = new_issue(conn, "리포트 이슈")
    talk = new_issue(conn, "대화 이슈"); gone = 999999
    tracker.add_session(conn, talk, "t", claude_sid="aaaaaaaa-1111-2222-3333-444444444444", bg_id="aaaaaaaa")
    index_docs([dict(kind="issue", key=f"i:{t}", title="코뿔소 제목", label="t", href=f"/issues/{t}"),
                dict(kind="issue", key=f"i:{b}", body="코뿔소 본문", label="b", href=f"/issues/{b}"),
                dict(kind="issue", key=f"i:{gone}", body="코뿔소 지워짐", label="g", href=f"/issues/{gone}"),
                dict(kind="report", key=f"r:{r}:1", body="코뿔소 결론", label="r", href=f"/issues/{r}", meta={"iid": r}),
                dict(kind="talk", key="t:x", body="코뿔소 대화 줄", label="x",
                     meta={"sid": "aaaaaaaa-1111-2222-3333-444444444444", "role": "user"})])
    got = widefind.body_hits(conn, "코뿔소", widefind.EMPTY_SAID)
    assert got.state == "ok" and not got.more
    assert sorted((x.iid, x.kind) for x in got.rows) == sorted([(b, "issue"), (r, "report"), (talk, "talk")])
    assert {x.href for x in got.rows if x.kind == "talk"} == {f"/issues/{talk}/talk"}
    assert widefind.body_hits(conn, "코뿔소", widefind.EMPTY_SAID, ids={b}).rows[0].iid == b
    said = widefind.Said({"코뿔소": frozenset({b})}, {})
    assert b not in {x.iid for x in widefind.body_hits(conn, "코뿔소", said).rows}   # 내 글로 목록에 선다


def test_body_hits_number_words_narrow_the_layer_too(conn):
    new_issue(conn, "채움 하나"); new_issue(conn, "채움 둘")
    b = new_issue(conn, "본문 이슈"); r = new_issue(conn, "리포트 이슈")
    index_docs([dict(kind="issue", key=f"i:{b}", body="코뿔소 본문", label="b", href=f"/issues/{b}"),
                dict(kind="report", key=f"r:{r}:1", body="코뿔소 결론", label="r", href=f"/issues/{r}", meta={"iid": r})])
    said = widefind.EMPTY_SAID
    assert sorted(x.iid for x in widefind.body_hits(conn, "코뿔소", said).rows) == sorted([b, r])   # 번호 없음 — 그대로
    assert widefind.body_hits(conn, "9999 코뿔소", said).rows == ()                                  # 안 맞는 번호
    assert [x.iid for x in widefind.body_hits(conn, f"코뿔소 {b}", said).rows] == [b]                # 맞는 번호
    assert [x.iid for x in widefind.body_hits(conn, f"#{r} 코뿔소", said).rows] == [r]               # `#N` 꼴도


def test_body_hits_names_a_decision_card_line_as_decision(conn):
    a = new_issue(conn, "그림 자리"); b = new_issue(conn, "그냥 기록")
    card = tracker.add_log(conn, a, "[결정 필요] 기린 그림을 어디에 둘까 — 1) 위 2) 아래")
    plain = tracker.add_log(conn, b, "기린 그림을 옮겼다. [결정 필요] 는 글 가운데")
    assert card and plain
    lids = {r["issue_id"]: r["id"] for r in conn.execute(
        "SELECT id, issue_id FROM issue_log WHERE text LIKE '%기린%'")}
    index_docs([dict(kind="log", key=f"l:{lids[i]}", body="기린 그림", label=str(i), href=f"/issues/{i}", meta={"iid": i})
                for i in (a, b)])
    got = widefind.body_hits(conn, "기린", widefind.EMPTY_SAID)
    assert {x.iid: (x.kind, x.href) for x in got.rows} == {a: ("decision", f"/issues/{a}"), b: ("log", f"/issues/{b}")}


def test_body_hits_off_skip_and_cap(conn, monkeypatch):
    assert widefind.body_hits(conn, "코뿔소", widefind.EMPTY_SAID).state == "off"     # 색인 파일 없음
    assert widefind.body_hits(conn, "12 #3", widefind.EMPTY_SAID).state == "skip"    # 번호꼴뿐
    assert widefind.body_hits(conn, "가", widefind.EMPTY_SAID).state == "skip"       # 2자 미만
    monkeypatch.setattr(widefind, "BODY_CAP", 3)                                   # 부를 때 읽는다
    ids = [new_issue(conn, f"이슈 {k}") for k in range(5)]
    index_docs([dict(kind="issue", key=f"i:{i}", body="하마 본문", label=str(i), href=f"/issues/{i}") for i in ids])
    got = widefind.body_hits(conn, "하마", widefind.EMPTY_SAID)
    assert len(got.rows) == 3 and got.more


# ── 내 글이 간 이슈(`load_asked`, 이슈 #20525 판 2) ──────────────────────────────────────────────────────────

def test_asked_maps_issue_to_latest_message_time(conn):
    a = d.issue(conn, "글 둘", at=d.stamp(NOW, 900)); b = d.issue(conn, "답만", at=d.stamp(NOW, 900))
    c = d.issue(conn, "글 없음", at=d.stamp(NOW, 900))
    d.chat(conn, a, d.stamp(NOW, 100), d.SID, "c0000a001", "먼저 보낸 글")
    d.chat(conn, a, d.stamp(NOW, 40), d.SID, "c0000a002", "나중에 보낸 글")
    d.decision_answer(conn, b, d.stamp(NOW, 30), "둘 다 아니고 기린 화면 머리만 고쳐 줘 — 폰에서 잘려서")
    got = widefind.load_asked(conn)
    assert got[a] == d.stamp(NOW, 40) and got[b] == d.stamp(NOW, 30) and c not in got
    assert all(len(v) == 19 and v[10] == "T" for v in got.values())     # 결정 시각도 채팅과 같은 꼴


def test_asked_skips_picked_option_withdrawn_sched_and_resent(conn):
    a = d.issue(conn, "보기만", at=d.stamp(NOW, 900)); b = d.issue(conn, "거둠", at=d.stamp(NOW, 900))
    s = d.issue(conn, "예약", at=d.stamp(NOW, 900)); r = d.issue(conn, "다시 보냄", at=d.stamp(NOW, 900))
    d.decision_answer(conn, a, d.stamp(NOW, 5), "하늘색", options=("하늘색", "보라색"))
    d.chat(conn, b, d.stamp(NOW, 20), d.SID, "c0000b001", "거둔 글")
    d.chat(conn, s, d.stamp(NOW, 20), d.SID, "c0000s001", "예약 글")
    old = d.chat(conn, r, d.stamp(NOW, 60), d.SID, "c0000r001", "옛 글")
    new = d.chat(conn, r, d.stamp(NOW, 10), d.SID, "c0000r002", "새 글")
    conn.execute("UPDATE issue_session_chat SET state='withdrawn' WHERE mid='c0000b001'")
    conn.execute("UPDATE issue_session_chat SET state='sched' WHERE mid='c0000s001'")
    conn.execute("UPDATE issue_session_chat SET resend_of=? WHERE id=?", (old, new)); conn.commit()
    got = widefind.load_asked(conn)
    assert set(got) == {r} and got[r] == d.stamp(NOW, 10)               # 다시 보낸 글은 새 행만


def test_asked_follows_made_issue_log_issue_and_handoff_chain(conn):
    old = d.issue(conn, "옛 회차", at=d.stamp(NOW, 900), state="done", end_kind="인계")
    new = d.issue(conn, "새 회차", at=d.stamp(NOW, 800), parent_id=old)
    w = d.issue(conn, "조수 창", at=d.stamp(NOW, 900), tags="조수")
    d.chat(conn, old, d.stamp(NOW, 70), d.SID, "c0000c001", "하마 사진을 붙여 줘")
    d.chat(conn, w, d.stamp(NOW, 60), d.SID, "c0000c002", "얼룩말 이슈 하나 만들어 줘")
    made = d.issue(conn, "만든 이슈", at=d.stamp(NOW, 59), src_mid="c0000c002")
    other = d.issue(conn, "로그 이슈", at=d.stamp(NOW, 900))
    d.chat(conn, w, d.stamp(NOW, 50), d.SID, "c0000c003", "저기에 남겨 줘")
    d.fwd_log(conn, other, d.stamp(NOW, 49), "aaaaaaaa", "넘김", src_mid="c0000c003")
    got = widefind.load_asked(conn)
    assert {old, new, w, made, other} <= set(got)
    assert got[old] == got[new] == d.stamp(NOW, 70)                      # 인계로 닫힌 이슈의 사슬 끝도 같은 때
    assert got[made] == d.stamp(NOW, 60) and got[other] == d.stamp(NOW, 50)
    assert got[w] == d.stamp(NOW, 50)                                    # 같은 이슈의 글 둘 — 늦은 때


def test_asked_keys_cover_said_words(conn):
    """두 함수의 모집단이 갈리지 않는다 — 낱말로 고른 이슈 집합은 `load_asked` 열쇠의 부분집합이다."""
    old = d.issue(conn, "옛", at=d.stamp(NOW, 900), state="done", end_kind="인계")
    new = d.issue(conn, "새", at=d.stamp(NOW, 800), parent_id=old)
    w = d.issue(conn, "창", at=d.stamp(NOW, 900))
    d.chat(conn, old, d.stamp(NOW, 70), d.SID, "c0000e001", "하마 사진")
    d.chat(conn, w, d.stamp(NOW, 60), d.SID, "c0000e002", "하마 이슈 만들어 줘")
    made = d.issue(conn, "만듦", at=d.stamp(NOW, 59), src_mid="c0000e002")
    d.decision_answer(conn, made, d.stamp(NOW, 5), "하마 말고 기린 화면 머리만 고쳐 줘 — 폰에서 잘려서")
    said = widefind.load_said(conn, "하마 기린")
    asked = widefind.load_asked(conn)
    assert said.words["하마"] and said.words["기린"]
    for ids in said.words.values():
        assert ids <= set(asked)
    assert {old, new, w, made} <= set(asked)


def test_asked_typed_memo_is_bounded(conn, monkeypatch):
    a = d.issue(conn, "메모", at=d.stamp(NOW, 900))
    d.decision_answer(conn, a, d.stamp(NOW, 5), "둘 다 아니고 기린 화면 머리만 고쳐 줘 — 폰에서 잘려서")
    monkeypatch.setattr(widefind, "_TYPED_CAP", 1)
    widefind._TYPED.clear(); widefind._TYPED[(0, "x")] = True
    assert a in widefind.load_asked(conn) and len(widefind._TYPED) == 1 and (0, "x") not in widefind._TYPED
