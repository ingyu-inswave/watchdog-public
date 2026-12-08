"""같은 사실 합치기 표(`talkflow.PAIRS`, 이슈 #2245 설계 6.2·판단 62) — 짝마다 1:1, 못 맞추면 두 줄 다 선다."""
import pytest

import fieldstart
import screensend
import talkflow
import talk_data as tk
import tracker


def _ctx(conn, iid, **kw):
    tags = (tracker.get(conn, iid).get("tags") or "").split(",")
    return {"logs": list(reversed(tracker.logs(conn, iid))), "events": kw.get("events", []),
            "chats": [dict(r) for r in conn.execute("SELECT * FROM issue_session_chat WHERE issue_id=? ORDER BY id",
                                                     (iid,))],
            "threads": kw.get("threads", []), "leases": kw.get("leases", []),
            "field": fieldstart.FIELD_TAG in tags}


@pytest.fixture
def one():
    conn = tracker.connect()
    iid = tracker.create(conn, "짝", size="S", tags=fieldstart.FIELD_TAG)
    sid, bg = tk.session(conn, iid, 0, n=1)
    return conn, iid, sid


def test_chat_log_pairs_by_mid_and_failure_lines_stay(one):
    conn, iid, sid = one
    tk.chat(conn, iid, 10, sid, "c1a2b3c4d", "글")
    ok = tk.log(conn, iid, 10, "[대화] 세션 x ← 글 1자, 이미지 0장 (c1a2b3c4d, socket)")
    bad = tk.log(conn, iid, 11, "[대화] 전달 실패 — 소켓")
    held = tk.log(conn, iid, 12, "[대화] 넘기지 않음 — 세션 y 은 관제소가 띄운 세션이 아니다")
    alien = tk.log(conn, iid, 13, "[대화] 세션 x ← 글 1자, 이미지 0장 (c99999999, socket)")   # 글 행이 없는 mid
    tk.chat(conn, iid, 14, sid, "c0000000a", "팀 글", mode="queued")
    queued = tk.log(conn, iid, 14, "[대화] 세션 x ← 글 2자, 이미지 0장 (c0000000a, queued #7)")   # 팀 모드 보내기
    got = talkflow.pair(_ctx(conn, iid))
    assert {ok, queued} <= got["drop_logs"]
    assert not {bad, held, alien} & got["drop_logs"]
    assert got["log_mid"] == {ok: "c1a2b3c4d", queued: "c0000000a"}       # 그 말풍선이 그려질 때만 지운다(`build`, 최종 리뷰 I2)


@pytest.mark.parametrize("gap, text_same, src, paired", [
    (0, True, "web", True), (4, True, "web", True), (5, True, "web", True), (6, True, "web", False),
    (0, False, "web", False), (0, True, "cli", False), (-1, True, "web", False)])
def test_field_forward_pair_cases(one, gap, text_same, src, paired):
    conn, iid, sid = one
    lid = tk.log(conn, iid, 100, "현장 메모 한 줄", src=src)
    tk.chat(conn, iid, 100 + gap, sid, "c0000000a", "현장 메모 한 줄" if text_same else "다른 글")
    got = talkflow.pair(_ctx(conn, iid))
    assert (lid in got["drop_logs"]) is paired
    assert got["log_mid"] == ({lid: "c0000000a"} if paired else {})
    assert got["who"]["c0000000a"] == "이슈 기록에 남긴 글"


def test_field_forward_same_text_twice_pairs_one_to_one(one):
    conn, iid, sid = one
    a = tk.log(conn, iid, 100, "같은 글", src="web")
    b = tk.log(conn, iid, 101, "같은 글", src="web")
    tk.chat(conn, iid, 101, sid, "c0000000b", "같은 글")
    got = talkflow.pair(_ctx(conn, iid))
    assert got["drop_logs"] & {a, b} == {a}


def test_field_forward_two_rows_take_two_logs_in_order(one):
    conn, iid, sid = one
    a = tk.log(conn, iid, 100, "같은 글", src="web")
    b = tk.log(conn, iid, 102, "같은 글", src="web")
    tk.chat(conn, iid, 102, sid, "c0000000b", "같은 글")
    tk.chat(conn, iid, 103, sid, "c0000000e", "같은 글")
    assert talkflow.pair(_ctx(conn, iid))["drop_logs"] & {a, b} == {a, b}


def test_file_only_forward_gets_the_card_head(one):
    conn, iid, sid = one
    tk.chat(conn, iid, 5, sid, "c0000000c", "", fids=(9,))
    assert talkflow.pair(_ctx(conn, iid))["who"]["c0000000c"] == "첨부 카드에 올린 파일"


def test_failed_socket_row_is_not_a_forward(one):
    """판정 C8 — 대화 면 보내기가 실패한 socket 행(`[대화]` 로그 없음)은 전달이 아니다."""
    conn, iid, sid = one
    lid = tk.log(conn, iid, 100, "같은 글", src="web")
    cid = tk.chat(conn, iid, 100, sid, "c0000000f", "같은 글")
    conn.execute("UPDATE issue_session_chat SET state='failed' WHERE id=?", (cid,))
    conn.commit()
    got = talkflow.pair(_ctx(conn, iid))
    assert "c0000000f" not in got["who"] and lid not in got["drop_logs"]


def test_chat_row_with_a_dialog_log_is_not_a_forward(one):
    """판정 C7 — 짝 5 는 `[대화]` 로그가 그 mid 를 든 행을 스스로 뺀다(짝 1 결과에 기대지 않는다)."""
    conn, iid, sid = one
    web = tk.log(conn, iid, 100, "같은 글", src="web")
    tk.chat(conn, iid, 100, sid, "c0000000d", "같은 글")
    tk.log(conn, iid, 100, "[대화] 세션 x ← 글 4자, 이미지 0장 (c0000000d, socket)")
    got = talkflow.pair(_ctx(conn, iid))
    assert "c0000000d" not in got["who"] and web not in got["drop_logs"]
    assert talkflow.PAIRS[4].match(_ctx(conn, iid))["who"] == {}


def test_field_forward_runs_only_on_a_field_issue():
    conn = tracker.connect()
    iid = tracker.create(conn, "보통 이슈", size="S")
    sid, _bg = tk.session(conn, iid, 0, n=1)
    lid = tk.log(conn, iid, 100, "같은 글", src="web")
    tk.chat(conn, iid, 100, sid, "c0000000a", "같은 글")
    got = talkflow.pair(_ctx(conn, iid))
    assert "c0000000a" not in got["who"] and lid not in got["drop_logs"]


@pytest.mark.parametrize("tag", sorted(talkflow.sessionchat.WHEN_TAG.values()))
@pytest.mark.parametrize("state", ["after", "sent"])
def test_after_send_log_pairs_and_is_not_a_field_forward(one, tag, state):
    """이슈 #2395 리뷰 I1 — 끝난 뒤 보내기·멈추고 보내기 로그(꼬리 `sessionchat.WHEN_TAG`)도 짝 1 의 열쇠다. 못 맞추면 말풍선 옆에
    로그가 한 번 더 서고, 기술지원 이슈에서는 짝 5 가 사람이 보낸 글을 「이슈 기록에 남긴 글」로 단다."""
    conn, iid, sid = one
    cid = tk.chat(conn, iid, 100, sid, "c0000000a", "끝나면 이것도")
    conn.execute("UPDATE issue_session_chat SET state=? WHERE id=?", (state, cid))
    conn.commit()
    lid = tk.log(conn, iid, 100, f"[대화] 세션 x ← 글 7자, 이미지 0장 (c0000000a, {tag})", src="web")
    got = talkflow.pair(_ctx(conn, iid))
    assert lid in got["drop_logs"] and got["log_mid"] == {lid: "c0000000a"}
    assert "c0000000a" not in got["who"]


def test_screen_mark_row_gets_its_head(one):
    conn, iid, sid = one
    tk.chat(conn, iid, 5, sid, "c0000000e", "[화면 마킹] 여기 이상", mode="resume")
    tk.log(conn, iid, 5, "[대화] 세션 x ← 글 12자, 이미지 1장 (c0000000e, resume)")
    assert talkflow.pair(_ctx(conn, iid))["who"]["c0000000e"] == "화면 마킹"


def test_screen_send_row_gets_its_head(one):
    conn, iid, sid = one
    tk.chat(conn, iid, 5, sid, "c0000000e", screensend.HEAD + " 목록이 밀린다\n\n화면: /issues (이슈) · 390×844", mode="resume")
    assert talkflow.pair(_ctx(conn, iid))["who"]["c0000000e"] == "화면 보내기"


def test_decision_answer_pair_same_title_twice(one):
    conn, iid, _sid = one
    a = tk.log(conn, iid, 200, "[결정] 고를 것 → 1")
    b = tk.log(conn, iid, 260, "[결정] 고를 것 → 2")
    decs = [{"id": 1, "title": "고를 것", "state": "answered", "answered_at": tk.loc(201), "answered_by": "user"},
            {"id": 2, "title": "고를 것", "state": "answered", "answered_at": tk.loc(262), "answered_by": "user"}]
    got = talkflow.pair(dict(_ctx(conn, iid), decisions=decs))
    assert {a, b} <= got["drop_logs"] and got["drop_dec"] == {1, 2}


def test_decision_answer_boundary_default_tag_and_backfill(one):
    conn, iid, _sid = one
    far = tk.log(conn, iid, 200, "[결정] 먼 것 → 1")
    dflt = tk.log(conn, iid, 300, "[기본값 적용] 기본 → 가 (세션 기본값)")
    old = tk.log(conn, iid, 400, "[결정] 옛 것 → 1")
    decs = [{"id": 1, "title": "먼 것", "state": "answered", "answered_at": tk.loc(206), "answered_by": "user"},
            {"id": 2, "title": "기본", "state": "answered", "answered_at": tk.loc(295), "answered_by": "session-default"},
            {"id": 3, "title": "옛 것", "state": "answered", "answered_at": tk.loc(400), "answered_by": "backfill"},
            {"id": 4, "title": "열린 것", "state": "open", "answered_at": None, "answered_by": None}]
    got = talkflow.pair(dict(_ctx(conn, iid), decisions=decs))
    assert far not in got["drop_logs"] and dflt in got["drop_logs"] and old not in got["drop_logs"]
    assert got["drop_dec"] == {1, 2}


def test_merge_wait_pairs_with_this_issue_merge_event(one):
    conn, iid, _sid = one
    mine = tk.log(conn, iid, 10, "[머지 대기] 큐 41 판 worktree-x — 앞 0건")
    other = tk.log(conn, iid, 11, "[머지 대기] 큐 42 판 worktree-y — 앞 0건")
    evs = [{"kind": "merge", "at": tk.loc(10), "round": 1, "row": {"id": 41}, "rows": []}]
    got = talkflow.pair(_ctx(conn, iid, events=evs))
    assert mine in got["drop_logs"] and other not in got["drop_logs"]


def test_remainder_goes_to_lease_thread_or_first_thread_after(one):
    conn, iid, _sid = one
    by_lease = tk.log(conn, iid, 100, "[잔여 본문] 넘길 것", session="00000001")
    by_time = tk.log(conn, iid, 500, "[잔여 본문] 배치가 남긴 것")
    lost = tk.log(conn, iid, 900, "[잔여 본문] 뒤에 선 실이 없다")
    ths = [{"bg": "00000001", "ms": tk.ms(0)}, {"bg": "00000002", "ms": tk.ms(110)},
           {"bg": "00000003", "ms": tk.ms(600)}]
    leases = [{"old_bg": "00000001", "new_bg": "00000002"}]
    got = talkflow.pair(_ctx(conn, iid, threads=ths, leases=leases))
    assert got["seam_text"] == {"00000002": by_lease, "00000003": by_time}
    assert {by_lease, by_time} <= got["drop_logs"] and lost not in got["drop_logs"]


def test_empty_context_pairs_nothing():
    assert talkflow.pair({}) == {"drop_logs": set(), "drop_dec": set(), "who": {}, "seam_text": {}, "log_mid": {}}


def test_remainder_first_thread_taken_leaves_the_second_log(one):
    """둘째 `[잔여 본문]` 은 처음 선 실을 앞 로그가 가져갔으면 짝이 없다 — 그 뒤 실로 넘어가 엉뚱한 이음매에 붙지 않는다."""
    conn, iid, _sid = one
    first = tk.log(conn, iid, 100, "[잔여 본문] 앞")
    second = tk.log(conn, iid, 101, "[잔여 본문] 뒤")
    ths = [{"bg": "00000002", "ms": tk.ms(110)}, {"bg": "00000003", "ms": tk.ms(600)}]
    got = talkflow.pair(_ctx(conn, iid, threads=ths))
    assert got["seam_text"] == {"00000002": first}
    assert first in got["drop_logs"] and second not in got["drop_logs"]


def test_remainder_lease_without_its_thread_stays(one):
    """잠금은 있는데 그 `new_bg` 실이 없으면 시각 길로 빠지지 않고 짝이 없다."""
    conn, iid, _sid = one
    lid = tk.log(conn, iid, 100, "[잔여 본문] 넘길 것", session="00000001")
    ths = [{"bg": "00000003", "ms": tk.ms(600)}]
    got = talkflow.pair(_ctx(conn, iid, threads=ths, leases=[{"old_bg": "00000001", "new_bg": "00000002"}]))
    assert got["seam_text"] == {} and lid not in got["drop_logs"]
