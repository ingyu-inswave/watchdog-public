"""#20836 — 사람 말 목록(`said.asks`), 처리 표(`said_mark`), 처리 남기기(`said.mark`). 사람 글은 모두 지어낸 글이다.

시각은 지금 기준 상대값이다(`_at`) — 절대 날짜를 박지 않는다."""
import batch
import datetime

import launch_answer
import pytest

import decisions
import defaults
import issue_file
import migrate
import disposition
import notifications
import notify
import permask
import plainchat
import repos
import said
import secretary
import secretary_ledger
import sessionacts
import settle
import settled_page
import settleflip
import team_fixture
import teampromote
import teampush
import teamschema
import teamsync
import tracker
from helpers import capture_notes, new_issue
from sessionchat_data import PNG

SID = "0f0f0f0f-1111-4222-8333-444444444444"
OPTS = ["좁게 — 한 화면에 더 선다", "넓게 — 읽기 편하다"]
DID = ["#7 이 한다", "말한 대로 한다"]
BUNDLE = ("[결정 필요] 승인 묶음 — 배경 글이다 — 1) 승인: 이대로 승인 — 넘어간다 (권장) / 고칠 곳을 적는다 — 다시 묻는다 · "
          "2) 자리: 위 — 위에 선다 (권장) / 아래 — 아래에 선다 · 3) 이름: 짧게 — 두 자다 (권장) / 길게 — 네 자다"
          " · 기본값(답 없으면): 없음 — 기다린다")


def _at(sec):
    return (datetime.datetime.now() + datetime.timedelta(seconds=sec - 1000)).strftime("%Y-%m-%dT%H:%M:%S")


@pytest.fixture(autouse=True)
def _setup(monkeypatch, conn):
    capture_notes(monkeypatch)
    tracker.setting_set(conn, said.SINCE, _at(0))


def _chat(conn, iid, text="글자를 키워 줘", *, n=1, sec=10, state="sent", fids=(), **kw):
    cid = tracker.add_session_chat(conn, iid, SID, f"c{n:08x}", "socket", text, fids, state=state, **kw)
    conn.execute("UPDATE issue_session_chat SET created=? WHERE id=?", (_at(sec), cid))
    conn.commit()
    return cid


def _answer(conn, iid, answer, *, opt=None, sec=20, by="user", title="줄 간격", body="", options=OPTS):
    did = tracker.add_decision(conn, iid, title=title, body=body, options=list(options), at=_at(sec - 5))
    tracker.answer_decision(conn, did, answer=answer, answer_opt=opt, by=by, at=_at(sec))
    return did


def _off(conn, iid):
    """세션이 다르게 한 것 하나 — 결정과 종류 `said` 줄(뒤의 Task 가 남길 꼴)."""
    did, _seq = decisions.record_self_decision(conn, iid, title="시킨 말과 다르게: 게이트", chose=DID[0], over=DID[1:], why="그쪽 일이다")
    settle.record(conn, did, iid, "said", 1, "settled")
    return did


def _flip(conn, did, sec=40, **kw):
    """진짜 뒤집기 → 새 결정 번호."""
    new = settle.flip(conn, did, **kw)["did"]
    conn.execute("UPDATE issue_decision SET answered_at=? WHERE id=?", (_at(sec), new))
    conn.commit()
    return new


def _file(conn, iid, name="a.png", data=PNG):
    return issue_file.save(conn, iid, name, data)


def _mark(conn, iid, mid, act="그대로", **kw):
    cols = {"mid": mid, "issue_id": iid, "act": act, "at": _at(50), **kw}
    conn.execute(f"INSERT INTO said_mark({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})", tuple(cols.values()))
    conn.commit()


def _mids(conn, iid):
    return [a.mid for a in said.asks(conn, iid)]


@pytest.fixture
def pair(conn, monkeypatch):
    """이슈 둘 — 재는 것과, 그 글이 섞이면 안 되는 옆 이슈. 뒤집기가 세션을 띄우지 않게 막는다."""
    monkeypatch.setattr(settleflip, "_send", lambda c, iid, did: ("round", "다음 회차가 받는다"))
    iid, other = new_issue(conn, "재는 이슈"), new_issue(conn, "옆 이슈")
    _chat(conn, other, "옆 이슈의 글이다", n=0xffff)
    return iid, other


# ── 목록 ──────────────────────────────────────────────────────────────────────

def test_asks_four_sources(conn, pair):
    iid, other = pair
    did_off = _off(conn, iid)
    flip = _flip(conn, did_off, opt=2)
    tracker.add_log(conn, iid, "사용자가 폰에서도 보자고 했다", src_mid="c0000ffff", at=_at(30))
    did = _answer(conn, iid, "좁게 하되 폰은 빼자", opt=1)
    _chat(conn, iid)
    got = said.asks(conn, iid)
    assert [a.src for a in got] == ["chat", "answer", "relay", "flip"]
    assert [a.mid for a in got] == ["c00000001", f"dec-{did}", "c0000ffff", f"dec-{flip}"]
    assert [a.did for a in got] == [None, did, None, flip]
    assert [a.text for a in got] == ["글자를 키워 줘", "좁게 하되 폰은 빼자", "옆 이슈의 글이다", "2) 말한 대로 한다"]
    assert [a.at for a in got] == sorted(a.at for a in got)
    assert _mids(conn, other) == ["c0000ffff"]


@pytest.mark.parametrize("state", ["failed", "withdrawn", "held", "after", "hold", "sched", "kept", "stt", "temp", "given", "unsure"])
def test_asks_leaves_out_unreached(conn, pair, state):
    _chat(conn, pair[0], state=state)
    assert said.asks(conn, pair[0]) == []


def test_asks_leaves_out(conn, pair):
    iid, other = pair
    team_fixture.joined(conn, login="alice")
    _chat(conn, iid, "  ", n=2)                                                    # 빈 글
    for n, fate in enumerate(("drop", "swap", "move"), 3):                         # 읽힌 뒤에 거둔 글
        tracker.set_session_chat_fate(conn, _chat(conn, iid, n=n), fate, 1)
    _chat(conn, iid, "그 글은 빼라", n=6, via="drop")                                # 빼라는 글 자신
    _chat(conn, iid, "기능이 켜지기 전의 글", n=7, sec=-10)
    _answer(conn, iid, f"1) {OPTS[0]}", opt=1)                                     # 보기만 골랐다
    _answer(conn, iid, "세션이 옮겨 적은 글", by="user-via-session")
    _answer(conn, iid, "기능이 켜지기 전의 답", sec=-10)
    theirs = _answer(conn, iid, "동료가 쓴 답")
    conn.execute("UPDATE issue_decision SET answered_login='bob' WHERE id=?", (theirs,))
    tracker.add_log(conn, iid, "[요청으로 띄움] 대화 c0000ffff", src_mid="c0000ffff", at=_at(30))
    tracker.add_log(conn, iid, "기능이 켜지기 전에 옮긴 말", src_mid="c0000ffff", at=_at(-10))
    assert said.asks(conn, iid) == []
    old = _chat(conn, iid, "안 읽힌 글", n=8)                                        # 다시 보냈으면 새 글만
    _chat(conn, iid, "안 읽힌 글", n=9, resend_of=old)
    assert _mids(conn, iid) == ["c00000009"]


def test_flip_flipped_again_leaves_only_the_last(conn, pair):
    iid = pair[0]
    did = _off(conn, iid)
    first = _flip(conn, did, text="그쪽 말고 여기서 해라")
    assert [(a.mid, a.src, a.text) for a in said.asks(conn, iid)] == [(f"dec-{first}", "flip", "그쪽 말고 여기서 해라")]
    last = _flip(conn, did, opt=1)                     # 「세션이 한 대로 둔다」 — 앞의 것은 글이 있어도 물러난다
    assert [(a.mid, a.src) for a in said.asks(conn, iid)] == [(f"dec-{last}", "flip")]


def test_flip_of_other_kind_counts_only_when_typed(conn, pair):
    """묻지 않고 정한 것(`fork`)을 보기로 뒤집은 것은 고른 답이고, 글로 뒤집은 것은 글로 적은 답이다."""
    iid = pair[0]
    did, _seq = decisions.record_self_decision(conn, iid, title="줄 간격", chose=OPTS[0], over=OPTS[1:], why="빽빽하다")
    settle.record(conn, did, iid, "fork", 1, "settled")
    _flip(conn, did, opt=2)
    assert said.asks(conn, iid) == []
    new = _flip(conn, did, text="아예 없애라")
    assert [(a.mid, a.src) for a in said.asks(conn, iid)] == [(f"dec-{new}", "answer")]


def test_bundle_answer_once(conn, pair):
    did = _answer(conn, pair[0], "x", title="승인 묶음", body=BUNDLE, options=())
    b = decisions.parse_bundle(tracker.get_decision(conn, did))
    assert len(b["subs"]) == 3
    made = decisions.bundle_text(b, [0, 1, 0])
    conn.execute("UPDATE issue_decision SET answer=? WHERE id=?", (made, did))
    assert said.asks(conn, pair[0]) == []
    conn.execute("UPDATE issue_decision SET answer=? WHERE id=?", (made + " — 아래로 하되 폰은 위", did))
    assert [(a.mid, a.text) for a in said.asks(conn, pair[0])] == [(f"dec-{did}", "아래로 하되 폰은 위")]


def test_attachment_only_counts(conn, pair):
    iid = pair[0]
    img, pdf, csv = _file(conn, iid), _file(conn, iid, "b.pdf", b"%PDF-1.7"), _file(conn, iid, "c.csv", b"a,b")
    _chat(conn, iid, "", n=1, fids=[img])
    _chat(conn, iid, "", n=2, sec=11, fids=[pdf, csv])
    _chat(conn, iid, "", n=3, sec=12, fids=[img, pdf])
    tail = decisions.answer_files_suffix([("a.png", img, "/x/a.png")])
    _answer(conn, iid, decisions.IMAGE_ONLY_TEXT + tail)
    _answer(conn, iid, f"1) {OPTS[0]}{tail}", opt=1)            # 보기를 고르고 그림을 붙인 답은 고른 답이다
    assert [said.head(a) for a in said.asks(conn, iid)] == ["(그림 1장)", "(파일 2개)", "(그림 1장, 파일 1개)", "(그림 1장)"]


def test_head_is_one_short_line(conn, pair):
    ask = said.Ask("c00000001", _at(1), "chat", "첫 줄이다\n\n둘째   줄이다", None)
    assert said.head(ask) == "첫 줄이다 둘째 줄이다"
    assert said.head(ask, 4) == "첫 줄이…"
    tracker.add_log(conn, pair[0], "원문이 지워진 말", src_mid="c0badbad0", at=_at(30))
    (gone,) = said.asks(conn, pair[0])
    assert (gone.text, said.head(gone)) == ("", "(지워진 글)")


def test_attachment_only_word_stays_after_its_file_is_gone(conn, pair):
    """붙인 것만 보낸 글은 파일이 지워져도 사람 말이다 — 처음부터 글도 붙인 것도 없는 글과 갈린다."""
    iid, other = pair
    img = _file(conn, iid)
    _chat(conn, iid, "", n=1, fids=[img])
    _chat(conn, iid, "", n=2, sec=11)
    tracker.add_log(conn, other, "옮긴 말", src_mid="c00000001", at=_at(30))
    tracker.add_log(conn, other, "옮긴 말", src_mid="c00000002", at=_at(31))
    conn.execute("DELETE FROM issue_file WHERE id=?", (img,))
    conn.commit()
    assert [(a.mid, a.text, said.head(a)) for a in said.asks(conn, iid)] == [("c00000001", "", "(지워진 글)")]
    assert _mids(conn, other) == ["c0000ffff", "c00000001"]


CARD = [{"header": "방향", "question": "어느 쪽?", "options": [{"label": "왼쪽"}, {"label": "오른쪽, 아래"}]},
        {"header": "넣을 것", "question": "무엇을 넣나?", "multiSelect": True, "options": [{"label": "가"}, {"label": "나"}, {"label": "가, 나"}]}]


@pytest.mark.parametrize("answers, counts", [
    (("왼쪽", "나, 가"), False), (("오른쪽, 아래", ""), False), (("왼쪽", "가, 나"), False),
    (("위로 해라", "가"), True), (("왼쪽", "가, 다도 넣어라"), True)])
def test_card_answer_counts_only_when_typed(conn, pair, answers, counts):
    """마감 뒤 새 글로 간 질문 카드의 답 — 보기만 고른 것은 결정의 보기 답과 같이 목록에 없다."""
    iid = pair[0]
    got = {q["question"]: a for q, a in zip(CARD, answers)}
    row = permask.open_request(conn, {"session_id": SID, "tool_name": permask.ASK_TOOL, "tool_input": {"questions": CARD}, "can_answer": True})
    conn.execute("UPDATE perm_ask SET state='expired' WHERE session_id=?", (SID,))
    rid = conn.execute("SELECT MAX(id) FROM perm_ask").fetchone()[0]
    assert row and permask.claim_late(conn, rid, got)
    _chat(conn, iid, sessionacts.card_text(CARD, got))
    assert _mids(conn, iid) == (["c00000001"] if counts else [])


def test_card_answer_without_its_card_counts(conn, pair):
    """카드 행이 없으면(훅 없는 카드) 고른 것인지 쓴 것인지 몰라 센다 — 빠뜨리느니 되묻는다."""
    _chat(conn, pair[0], sessionacts.card_text(CARD, {"어느 쪽?": "왼쪽", "무엇을 넣나?": "가"}))
    assert _mids(conn, pair[0]) == ["c00000001"]


def test_relay_of_an_option_answer_counts(conn, pair):
    """옮긴 이슈에는 그 결정이 없다 — 보기만 고른 답도 거기서는 처음 듣는 말이다."""
    iid, other = pair
    did = _answer(conn, iid, f"2) {OPTS[1]}", opt=2)
    tracker.add_log(conn, other, "넓게 하라고 했다", src_mid=f"dec-{did}", at=_at(30))
    assert said.asks(conn, iid) == []
    assert [(a.mid, a.src, a.text) for a in said.asks(conn, other)][1:] == [(f"dec-{did}", "relay", f"2) {OPTS[1]}")]


def test_relay_of_own_words_is_not_twice(conn, pair):
    """세션이 제 이슈에서 받은 글의 번호를 달아 남긴 기록은 옮긴 말이 아니다 — 거둔 글을 되살리지도 않는다."""
    iid, other = pair
    _chat(conn, iid)
    _chat(conn, iid, n=2, state="withdrawn")
    did = _answer(conn, iid, f"1) {OPTS[0]}", opt=1)
    for mid in ("c00000001", "c00000002", f"dec-{did}"):
        tracker.add_log(conn, iid, "받은 말대로 고쳤다", src_mid=mid, at=_at(30))
    assert _mids(conn, iid) == ["c00000001"]
    for _ in range(2):                                          # 같은 말을 두 번 옮겨도 하나다
        tracker.add_log(conn, other, "옮긴 말", src_mid=f"dec-{did}", at=_at(30))
    assert [(a.mid, a.src, a.did) for a in said.asks(conn, other)] == [("c0000ffff", "chat", None), (f"dec-{did}", "relay", did)]


def test_my_answer_on_a_teammates_ask_is_not_an_order(conn, pair, monkeypatch):
    """팀원 요청의 답은 동료에게 한 말이고, 서버가 그 이슈의 보통 쓰기와 뒤집기를 거절해 그 세션에게 보낸 글도 받지 않는다."""
    iid = pair[0]
    _answer(conn, iid, "다음 주에 된다고 전한다")
    _chat(conn, iid, n=2)
    monkeypatch.setattr(tracker, "is_ask", lambda c, i: int(i) == iid)
    assert said.on(conn, iid) is False and _mids(conn, iid) == []
    with pytest.raises(said.Refused) as e:
        said.mark(conn, iid, "c00000002", "그대로", line="고쳤다")
    assert e.value.code == 409


# ── 켜짐 ──────────────────────────────────────────────────────────────────────

def test_plain_chat_is_off(conn):
    chat = plainchat.create(conn, "그냥 물어본다", repo="none", nonce="a" * 32)[0]
    _chat(conn, chat)
    assert said.on(conn, chat) is False and said.asks(conn, chat) == []
    sec = new_issue(conn, "조수", tags="조수")
    _chat(conn, sec, n=2)
    assert said.on(conn, sec) is True and _mids(conn, sec) == ["c00000002"]
    assert said.on(conn, 99999) is False


def test_words_before_a_chat_became_an_issue_do_not_count(conn):
    chat = plainchat.create(conn, "그냥 물어본다", repo="none", nonce="a" * 32)[0]
    _chat(conn, chat, n=1, sec=10)
    plainchat.promote(conn, chat, "고칠 것", now=datetime.datetime.fromisoformat(_at(15)))
    _chat(conn, chat, n=2, sec=20)
    assert _mids(conn, chat) == ["c00000002"]


def test_gate_off(conn, pair):
    _chat(conn, pair[0])
    assert said.on(conn, pair[0]) is True
    defaults.put(conn, "said.gate", "0")
    assert said.on(conn, pair[0]) is False and said.asks(conn, pair[0]) == [] and said.bare(conn, pair[0]) == []


def test_fresh_db_has_since(monkeypatch, tmp_path):
    """새 DB 를 `connect()` 로 열기만 해도 센 때가 찍힌다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "fresh.db"))
    before = tracker._now()
    c = tracker.connect()
    try:
        assert before <= tracker.setting_get(c, said.SINCE) <= tracker._now()
    finally:
        c.close()


def test_since_stamped_by_migrate(conn):
    conn.execute("DELETE FROM setting WHERE key=?", (said.SINCE,))
    conn.commit()
    tracker._migrate(conn)
    first = tracker.setting_get(conn, said.SINCE)
    assert first and first <= tracker._now()
    tracker.setting_set(conn, said.SINCE, "2020-01-02T03:04:05")
    c2 = tracker.connect()
    try:
        assert tracker.setting_get(c2, said.SINCE) == "2020-01-02T03:04:05"
    finally:
        c2.close()


# ── 처리 ──────────────────────────────────────────────────────────────────────

def test_bare_and_marks(conn, pair):
    iid, other = pair
    for n in (1, 2):
        _chat(conn, iid, n=n, sec=10 + n)
    _mark(conn, iid, "c00000001", "미룸", what="화면")
    _mark(conn, iid, "c00000001", "안함", what="문서")
    _mark(conn, other, "c00000002")                            # 옆 이슈의 처리는 이 이슈의 처리가 아니다
    assert [a.mid for a in said.bare(conn, iid)] == ["c00000002"]
    assert [m["what"] for m in said.marks(conn, iid)] == ["화면", "문서"]
    assert [m["what"] for m in said.marks(conn, iid, "c00000001")] == ["화면", "문서"] and said.marks(conn, iid, "c00000002") == []
    assert said.OFF == ("넘김", "일부", "미룸", "안함")


def test_queries_use_indexes(conn, pair):
    """턴이 끝날 때마다 도는 읽기라 큰 표(글·결정·기록)를 훑지 않는다."""
    iid = pair[0]
    _chat(conn, iid)
    _answer(conn, iid, "글로 적은 답")
    tracker.add_log(conn, iid, "옮긴 말", src_mid="c0000ffff", at=_at(30))
    seen = []
    conn.set_trace_callback(seen.append)
    assert len(said.asks(conn, iid)) == 3
    said.marks(conn, iid)
    conn.set_trace_callback(None)
    for sql in seen:
        if sql.lstrip().upper().startswith("SELECT"):
            plan = [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql)]
            assert not [p for p in plan if p.startswith("SCAN") and any(
                t in p for t in ("issue_session_chat", "issue_decision", "issue_log", "settled", "said_mark"))], (sql, plan)
            assert not [p for p in plan if "idx_decision_state" in p], (sql, plan)


# ── 번호 바꿈 ──────────────────────────────────────────────────────────────────

def _tuples(conn):
    return [tuple(r) for r in conn.execute("SELECT issue_id, mid, to_issue, did FROM said_mark ORDER BY id")]


def test_move_renumbers(conn):
    _mark(conn, 100, "dec-7", "넘김", what="게이트", to_issue=5, did=7)
    _mark(conn, 6, "dec-7", "넘김", what="시험", to_issue=100, did=8)
    want = [(2000100, "dec-2000007", 5, 2000007), (6, "dec-2000007", 2000100, 8)]
    for _ in range(2):
        said.move(conn, 100, 2000100, {7: 2000007})
        assert _tuples(conn) == want


def test_renumber_decision_follows(conn):
    team_fixture.joined(conn)
    iid = new_issue(conn, "번호가 바뀌는 이슈")
    did = tracker.add_decision(conn, iid, title="줄 간격", body="", options=OPTS)
    _mark(conn, iid, f"dec-{did}", "미룸", did=did)
    with teamschema.applying(conn, "t"):
        teampush.renumber_decision(conn, iid, did, dict(tracker.get_decision(conn, did), id=70001))
    assert _tuples(conn) == [(iid, "dec-70001", None, 70001)]


def test_promoted_issue_keeps_words_and_marks(conn, pair):
    """팀으로 올라가 번호가 바뀌어도 새 번호의 목록이 같다 — 글과 옮긴 말은 옛 번호에 남고 답은 새 결정 번호로 선다."""
    iid, other = pair
    new = new_issue(conn, "올라간 이슈")
    _chat(conn, iid)
    did = _answer(conn, iid, "좁게 하되 폰은 빼자")
    tracker.add_log(conn, iid, "옮긴 말", src_mid="c0000ffff", at=_at(30))
    tracker.add_log(conn, other, "이 답을 옮긴 말", src_mid=f"dec-{did}", at=_at(30))
    for mid in ("c00000001", f"dec-{did}"):
        _mark(conn, iid, mid)
    _mark(conn, other, f"dec-{did}")
    migrate.ensure_map(conn)
    tracker.add_decision(conn, new, title="먼저 있던 물음", body="", options=OPTS)
    to = _answer(conn, new, "좁게 하되 폰은 빼자")
    migrate.map_put(conn, "decision", did, to)
    migrate.seal_one(conn, iid, new, f"/issues/{new}")
    teampromote.settle_moved(conn, iid, new)
    assert _mids(conn, new) == ["c00000001", f"dec-{to}", "c0000ffff"]
    assert [a.mid for a in said.bare(conn, new)] == ["c0000ffff"]
    assert said.on(conn, iid) is False and said.bare(conn, iid) == []           # 옛 번호의 말은 새 번호가 맡는다
    assert f"dec-{to}" in _mids(conn, other) and [a.mid for a in said.bare(conn, other)] == ["c0000ffff"]


def test_log_replaced_by_the_pulled_row_keeps_the_pair(conn):
    """받기가 서버의 같은 기록을 먼저 넣으면 임시 행을 지운다 — 옮긴 말의 번호는 서버가 모르니 이어 준다."""
    team_fixture.joined(conn)
    iid = new_issue(conn, "팀 이슈")
    old = tracker.add_log(conn, iid, "옮긴 말", src_mid="c0000ffff")
    pulled = tracker.add_log(conn, iid, "옮긴 말")
    row = dict(conn.execute("SELECT * FROM issue_log WHERE id=?", (pulled,)).fetchone())
    migrate.ensure_map(conn)
    with teamschema.applying(conn, "t"):
        teampush.renumber_log(conn, iid, old, row)
    assert [(r["id"], r["src_mid"]) for r in tracker.logs(conn, iid) if r["text"] == "옮긴 말"] == [(pulled, "c0000ffff")]


def test_delete_and_leave_drop_marks(conn, pair):
    iid, other = pair
    _mark(conn, iid, "c00000001")
    _mark(conn, other, "c0000ffff", "넘김", to_issue=iid)
    tracker.delete(conn, iid)
    assert _tuples(conn) == [(other, "c0000ffff", None, None)]
    assert "said_mark" in teamsync.PURGE_ISSUE_TABLES


# ── 남기기 ────────────────────────────────────────────────────────────────────

WHY = "그쪽이 이미 고치는 중이다"


@pytest.fixture
def notes(monkeypatch):
    return capture_notes(monkeypatch)


@pytest.fixture
def word(conn, pair):
    """사람 말 하나를 받은 이슈 → (이슈, 옆 이슈). 말의 번호는 `c00000001`."""
    _chat(conn, pair[0], "게이트도 여기서 함께 고쳐 줘")
    return pair


def _put(conn, iid, act, *, mid="c00000001", **kw):
    if act in said.OFF:
        kw = {"what": "게이트", "why": WHY, **({} if act == "넘김" else {"now": "나중에"}), **kw}
    return said.mark(conn, iid, mid, act, **kw)


def _refused(conn, iid, act, **kw):
    """거절된 (코드, 글). 아무것도 안 남았는지도 본다."""
    was = conn.execute("SELECT (SELECT COUNT(*) FROM issue_decision), (SELECT group_concat(id||act||line||kept) FROM said_mark)").fetchone()
    with pytest.raises(said.Refused) as e:
        _put(conn, iid, act, **kw)
    assert tuple(was) == tuple(conn.execute(
        "SELECT (SELECT COUNT(*) FROM issue_decision), (SELECT group_concat(id||act||line||kept) FROM said_mark)").fetchone())
    return e.value.code, str(e.value)


def _line(conn, did):
    return dict(conn.execute("SELECT * FROM settled WHERE did=? AND q=0", (did,)).fetchone())


def test_title():
    assert said.moved_now(2684) == "#2684 가 한다" and said.moved_now(20816) == "#20816 이 한다"
    t = said.title("EdgeSquare 게이트", said.moved_now(2684))
    assert t == "EdgeSquare 게이트는 #2684 가 한다" and said.width(t) == 16.5
    assert said.title("야간 시험", "안 한다") == "야간 시험은 안 한다"
    assert said.title("web/shell.css", "안 고친다") == "web/shell.css — 안 고친다"
    assert said.title("판 3", "나중에 한다") == "판 3 — 나중에 한다"
    assert said.width("배치 게이트를 몰아서 돌리기는 하지 않는다") == 20.5


def test_moved_makes_decision(conn, word):
    iid, other = word
    got = _put(conn, iid, "넘김", what="EdgeSquare 게이트", to=other, sid="0a1b2c3d")
    d = tracker.get_decision(conn, got["did"])
    now = said.moved_now(other)
    assert d["title"] == "시킨 말과 다르게: EdgeSquare 게이트" and tracker.decision_options(d)[:2] == [now, "말한 대로 한다"]
    assert (d["answered_by"], d["answer_opt"], d["answer"], d["body"]) == ("session-decided", 1, now, WHY)
    assert "함께 고쳐" not in "".join(str(v) for v in tuple(d))
    line = _line(conn, got["did"])
    assert [line[k] for k in ("kind", "mode", "rec", "issue_id")] == ["said", "settled", 1, iid]
    (m,) = said.marks(conn, iid)
    assert [m[k] for k in ("mid", "act", "what", "line", "why", "to_issue", "did", "sid", "kept")] == [
        "c00000001", "넘김", "EdgeSquare 게이트", now, WHY, other, got["did"], "0a1b2c3d", ""]
    assert said.bare(conn, iid) == [] and f"{iid}.{d['seq']}" in got["text"]


def test_notification(conn, word, notes):
    iid, other = word
    notify.emit_detail("report_ask", "봐 달라", prio=5, issue_id=iid, conn=conn)          # 방금 온 같은 이슈의 알림
    got = _put(conn, iid, "넘김", what="EdgeSquare 게이트", to=other)
    assert got["notified"] is True and len(notes) == 2
    note, title = notes[1], f"EdgeSquare 게이트는 {said.moved_now(other)}"
    assert (note["title"], note["body"]) == (title, f"시킨 말과 다르게 · #{iid}\n{WHY}")
    day = settled_page.day_of(conn, tracker.get_decision(conn, got["did"])["answered_at"])
    assert note["url"].endswith(f"/decisions?f=revert&day={day}&row={got['did']}")
    assert (note["mode"], note["cls"]) == ("sound", "check") and "said_off" not in notify.TODO_KINDS
    # 결정과 같은 설정으로 울린다
    pref = notify.load_pref(conn)
    assert notify.deliver_of("said_off", pref) == notify.deliver_of("decision", pref)
    # 알림함도 같은 꼴 — 묶음 안에서도 제목과 까닭이 남는다
    row = dict(conn.execute("SELECT * FROM notification WHERE kind='said_off'").fetchone())
    assert notifications.shaped(row, {iid: "재는 이슈"}) == (title, WHY, "")
    assert notifications.shown_title(row, {iid: "재는 이슈"}, grouped=True) == title
    assert WHY in notifications._row(row, {iid}, grouped=True, titles={iid: "재는 이슈"})
    assert notifications.KIND_LABEL["said_off"] == "시킨 말과 다르게"


def test_it_does_not_swallow_the_next_decision(conn, word, notes):
    """누르면 뒤집는 화면이 열려, 곧이어 온 결정은 거기서 안 보인다."""
    _put(conn, word[0], "안함")
    assert notify.emit_detail("decision", "답해 달라", prio=4, issue_id=word[0], conn=conn) == (True, "") and len(notes) == 2


def test_two_parts_of_one_word_ring_twice(conn, word, notes):
    _put(conn, word[0], "미룸", what="화면")
    _put(conn, word[0], "안함", what="문서")
    assert len(notes) == 2 and len(said.marks(conn, word[0])) == 2


def test_a_flapping_session_stops_ringing_after_eight_a_day(conn, word, notes):
    """처리를 번갈아 바꾸면 결정이 새로 서 번번이 울린다 — 9번째부터는 알림함과 화면에만 선다."""
    iid = word[0]
    got = [_put(conn, iid, ("미룸", "안함")[n % 2]) for n in range(10)]
    assert [g["notified"] for g in got] == [True] * 8 + [False] * 2 and all(g["did"] for g in got) and len(notes) == 8
    assert all("알림함에 남겼다" in g["text"] for g in got[8:]) and "알렸다" in got[7]["text"]
    rows = conn.execute("SELECT sent, gate FROM notification WHERE kind='said_off' ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [(1, "")] * 8 + [(0, "many")] * 2
    assert "many" in notify.SUPPRESS_REASONS and notifications.GATE_LABEL["many"] == "하루 상한"
    assert len(said.marks(conn, iid)) == 1 and _line(conn, got[-1]["did"])["mode"] == "settled"


def test_the_daily_cap_is_per_issue_and_per_local_day(conn, word, notes):
    iid, other = word
    day = notify._now()[:10]
    for n in range(8):
        conn.execute("INSERT INTO notification(at, kind, title, issue_id, sent) VALUES(?, 'said_off', 't', ?, 1)",
                     (f"{day}T00:00:0{n}", iid))
        conn.execute("INSERT INTO notification(at, kind, title, issue_id, sent) VALUES(?, 'said_off', 't', ?, 0)", (f"{day}T00:00:0{n}", other))
    conn.commit()
    assert _put(conn, iid, "안함")["notified"] is False
    _chat(conn, other, "저것도 해 줘", n=2)
    assert _put(conn, other, "안함", mid="c00000002")["notified"] is True             # 다른 이슈의 것, 못 보낸 것은 안 센다
    conn.execute("UPDATE notification SET at='2000-01-01T23:59:59' WHERE issue_id=?", (iid,))
    conn.commit()
    assert _put(conn, iid, "안함", what="문서")["notified"] is True                   # 어제 것은 안 센다


ASKED = "게이트도 여기서 함께 고쳐 주고 시험까지 돌려 줘"      # 빈칸까지 28자


@pytest.mark.parametrize("field, copied", [
    (ASKED[:19], False),
    (ASKED[:20], True),
    ("그때 " + ASKED[5:] + " 라고 했다", True),
    (ASKED[:8] + "\n\n   " + ASKED[9:22], True),           # 줄바꿈과 빈칸 차이는 같은 글이다
    ("게이트", False),
    ("", False),
])
def test_copied_finds_twenty_characters_of_the_persons_words(field, copied):
    assert bool(said.copied(ASKED, "", field)) is copied
    assert bool(said.copied(ASKED.replace(" ", " \n "), field)) is copied


def test_copied_passes_when_the_words_are_gone_or_short():
    assert said.copied("", ASKED) == "" and said.copied("게이트 고쳐", "게이트 고쳐") == ""


def test_copied_lets_a_path_or_an_address_through():
    """사람이 짚은 파일 이름과 주소는 까닭에 적어도 된다. 그 옆의 말을 옮기면 걸리고 어디가 같은지 말한다."""
    asked = "docs/merge-and-deploy.md 의 표를 고치고 담당자 이름은 어디에도 남기지 말아 줘 https://192.0.2.1:8097/issues/20836"
    assert said.copied(asked, "docs/merge-and-deploy.md", "", "docs/merge-and-deploy.md 와 https://192.0.2.1:8097/issues/20836 이 같다") == ""
    assert said.copied(asked, "", "", "「담당자 이름은 어디에도 남기지 말아 줘」라고 했다") == "담당자 이름은 어디에도 남기지 말아 "


@pytest.mark.parametrize("field", ["what", "now", "why"])
@pytest.mark.parametrize("act", said.OFF)
def test_off_refuses_the_persons_own_words(conn, pair, notes, act, field):
    iid, other = pair
    text = "screen footer spacing please fix it"         # what 와 now 의 폭 상한(22)을 안 넘는 20자를 베낄 수 있게 영문
    _chat(conn, iid, text)
    kw = {field: text[:20], **({"to": other} if act == "넘김" else {})}
    code, why = _refused(conn, iid, act, **kw)
    assert code == 400 and "베끼지" in why and text[:20] in why and not notes


def test_the_line_of_done_as_told_may_echo_the_request(conn, word, notes):
    _chat(conn, word[0], ASKED, n=2)
    assert _put(conn, word[0], "그대로", mid="c00000002", line=ASKED)["did"] is None


def test_done_as_told_may_say_it_was_asked_back(conn, word, notes):
    """결정 카드로 되물은 말은 `그대로` 다 — 자기 이슈의 결정 주소는 넘긴 것으로 안 본다."""
    _put(conn, word[0], "그대로", line=f"{word[0]}.1 로 물었다")
    assert not notes and said.bare(conn, word[0]) == []


def test_plain_acts_are_silent(conn, word, notes):
    iid = word[0]
    _chat(conn, iid, "다 됐나", n=2, sec=11)
    assert _put(conn, iid, "그대로", line="고쳤다")["did"] is None
    assert _put(conn, iid, "요청아님", mid="c00000002")["notified"] is False
    assert notes == [] and tracker.decisions(conn, iid) == [] and said.bare(conn, iid) == []
    assert [(m["act"], m["line"]) for m in said.marks(conn, iid)] == [("그대로", "고쳤다"), ("요청아님", "")]
    _put(conn, iid, "그대로", line="다시 고쳤다")
    assert [m["line"] for m in said.marks(conn, iid, "c00000001")] == ["다시 고쳤다"]


@pytest.mark.parametrize("act,kw,code,has", [
    ("그대로", {"mid": "c0badbad0", "line": "고쳤다"}, 404, "c00000001 「게이트도"),
    ("그대로", {"mid": "딴 글", "line": "고쳤다"}, 404, "c00000001"),
    ("그대로", {"line": " \n"}, 400, "한 줄"),
    ("그대로", {"line": "고쳤다", "for_": "1.1"}, 409, "--for"),
    ("미룸", {"for_": "1.1"}, 400, "--for"),
    ("넘김", {}, 400, "--to"),
    ("넘김", {"to": 99999}, 400, "99999"),
    ("미룸", {"why": ""}, 400, "까닭"),
    ("미룸", {"now": ""}, 400, "--now"),
    ("일부", {"what": ""}, 400, "무엇을"),
    ("안함", {"what": "배치 게이트를 몰아서 돌리기", "now": "아예 하지 않는다"}, 422, "22"),
    ("몰라", {}, 400, "그대로"),
])
def test_refusals(conn, word, notes, act, kw, code, has):
    got = _refused(conn, word[0], act, **kw)
    assert got[0] == code and has in got[1], got
    assert notes == []


def test_refuses_too_long_with_both_numbers(conn, word):
    text = _refused(conn, word[0], "안함", what="배치 게이트를 몰아서 돌리기", now="아예 하지 않는다")[1]
    assert f"{said.width('배치 게이트를 몰아서 돌리기는 아예 하지 않는다'):g}" in text and "22" in text


def test_refuses_itself_and_teammates_words(conn, word):
    iid = word[0]
    assert _refused(conn, iid, "넘김", to=iid)[0] == 400
    team_fixture.joined(conn, login="alice")
    did = _answer(conn, iid, "동료가 쓴 답")
    conn.execute("UPDATE issue_decision SET answered_login='bob' WHERE id=?", (did,))
    conn.commit()
    code, text = _refused(conn, iid, "그대로", mid=f"dec-{did}", line="고쳤다")
    assert code == 409 and "동료" in text


def test_unknown_numbers_get_the_list(conn, word):
    """너무 긴 번호도, 남의 이슈에 달린 동료의 답도 「없는 번호」다."""
    iid, other = word
    team_fixture.joined(conn, login="alice")
    did = _answer(conn, other, "동료가 쓴 답")
    conn.execute("UPDATE issue_decision SET answered_login='bob' WHERE id=?", (did,))
    conn.commit()
    for mid in ("dec-" + "9" * 40, f"dec-{did}"):
        with pytest.raises(said.Refused) as e:
            said.mark(conn, iid, mid, "요청아님")
        assert e.value.code == 404 and "c00000001" in str(e.value)


def test_answers_without_words_say_nothing_to_record(conn, word):
    """보기만 고른 답과 세션이 정한 답 — 없는 번호라고 하면 세션이 맞는 번호를 찾아 헤맨다(배포 첫날 404 여섯 건 가운데 다섯)."""
    iid, _other = word
    picked = _answer(conn, iid, f"1) {OPTS[0]}", opt=1)
    own = _answer(conn, iid, OPTS[0], by="session-decided")
    seq = tracker.get_decision(conn, picked)["seq"]
    for mid in (f"dec-{picked}", f"{iid}.{seq}", f"dec-{own}"):
        code, text = _refused(conn, iid, "그대로", mid=mid, line="그렇게 한다")
        assert code == 409 and "안 남겨도 되는 답" in text and "있는 번호" not in text
    waits = tracker.add_decision(conn, iid, title="아직 안 답한 것", body="", options=list(OPTS), at=_at(30))
    assert _refused(conn, iid, "그대로", mid=f"dec-{waits}", line="그렇게 한다")[0] == 404


def test_kept_but_names_another_issue(conn, word):
    """#20816 에서 있었던 꼴 — 넘기면서 `그대로` 로 남기려 했다."""
    iid, other = word
    code, text = _refused(conn, iid, "그대로", line=f"#{other} 가 고치고 여기서는 결과까지 확인한다")
    assert code == 409 and f"--to {other}" in text and "--not-moved" in text
    _put(conn, iid, "그대로", line=f"#{iid} 에서 고쳤다")                                  # 자기 번호는 곁말이다
    tracker.update(conn, other, state="done")
    _put(conn, iid, "그대로", line=f"#{other} 가 고친 것 위에 고쳤다")                      # 끝난 이슈도
    tracker.update(conn, other, state="open")
    _put(conn, iid, "그대로", line=f"#{other} 와 같은 꼴로 고쳤다", not_moved=True)


def test_kept_but_an_issue_was_made_from_it(conn, word):
    iid = word[0]
    made = new_issue(conn, "그 말로 만든 이슈", src_mid="c00000001")
    code, text = _refused(conn, iid, "그대로", line="시작했다")
    assert code == 409 and f"#{made}" in text
    _put(conn, iid, "그대로", line="시작했다", not_moved=True)
    sec = new_issue(conn, "조수", tags="조수")                                           # 조수는 맡기는 것이 일이다
    _chat(conn, sec, n=3)
    new_issue(conn, "조수가 만든 이슈", src_mid="c00000003")
    _put(conn, sec, "그대로", mid="c00000003", line=f"#{made} 에 맡김")


def test_a_chat_made_from_it_is_not_a_taker(conn, word):
    """일반 대화는 맡은 이슈가 될 수 없다 — `넘김` 을 권하면 그 `넘김` 이 거절된다."""
    chat = plainchat.create(conn, "그냥 물어본다", repo="none", nonce="a" * 32)[0]
    conn.execute("UPDATE issue SET src_mid='c00000001' WHERE id=?", (chat,))
    conn.commit()
    assert _put(conn, word[0], "그대로", line="여기서 했다")["did"] is None


def test_flipped_row_is_closed(conn, word):
    iid = word[0]
    did = _put(conn, iid, "미룸")["did"]
    flip = _flip(conn, did, opt=2)
    for act, kw in (("미룸", {}), ("안함", {}), ("그대로", {"line": "지금 한다"})):
        code, text = _refused(conn, iid, act, **kw)
        assert code == 409 and f"dec-{flip}" in text
    _put(conn, iid, "그대로", mid=f"dec-{flip}", line="지금 한다")
    assert said.bare(conn, iid) == []


def test_again(conn, word, notes):
    iid, other = word
    third = new_issue(conn, "셋째 이슈")
    first = _put(conn, iid, "넘김", to=other)["did"]
    got = _put(conn, iid, "넘김", to=other, why="까닭을 고쳐 적었다")
    assert (got["did"], got["notified"], len(notes)) == (None, False, 1)
    (m,) = said.marks(conn, iid)
    assert (m["did"], m["why"]) == (first, "까닭을 고쳐 적었다") and len(tracker.decisions(conn, iid)) == 1
    new = _put(conn, iid, "넘김", to=third)["did"]
    assert new != first and len(notes) == 2
    (m,) = said.marks(conn, iid)
    assert (m["did"], m["to_issue"]) == (new, third)
    old = _line(conn, first)
    assert (old["kind"], old["mode"], old["flip_did"]) == ("said", "asked", new) and _line(conn, new)["mode"] == "settled"
    assert _put(conn, iid, "안함")["did"] not in (None, new) and len(notes) == 3          # 처리가 바뀌어도 다시 알린다
    assert _put(conn, iid, "안함", now="아예 안 한다")["did"] is None and len(notes) == 3


def test_kept_after(conn, word, notes):
    iid = word[0]
    one = _put(conn, iid, "미룸")["did"]
    got = _put(conn, iid, "그대로", line="다시 여기서 한다")
    (m,) = said.marks(conn, iid)
    assert (m["act"], m["kept"], got["did"], len(notes)) == ("미룸", "다시 여기서 한다", None, 1)
    assert _refused(conn, iid, "요청아님")[0] == 409
    two = _put(conn, iid, "안함", what="문서")["did"]
    addr = {d: said._addr(conn, d) for d in (one, two)}
    code, text = _refused(conn, iid, "그대로", line="문서도 고쳤다")
    assert code == 409 and all(a in text for a in addr.values())
    assert _refused(conn, iid, "그대로", line="문서도 고쳤다", for_=f"{iid}.99")[0] == 409
    _put(conn, iid, "그대로", line="문서도 고쳤다", for_=addr[two])
    assert [m["kept"] for m in said.marks(conn, iid)] == ["다시 여기서 한다", "문서도 고쳤다"] and len(notes) == 2
    assert _put(conn, iid, "안함", what="문서")["did"] not in (None, two) and len(notes) == 3     # 도로 안 하면 새로 알린다
    assert [m["kept"] for m in said.marks(conn, iid)] == ["다시 여기서 한다", ""]


def test_later_deviation_from_kept(conn, word, notes):
    """`그대로` 로 남긴 말이 나중에 `미룸` 이 되면 그때 줄이 서고 알림이 간다."""
    _put(conn, word[0], "그대로", line="시작했다")
    assert _put(conn, word[0], "미룸")["did"] and len(notes) == 1


def test_answer_by_address(conn, pair):
    iid = pair[0]
    did = _answer(conn, iid, "좁게 하되 폰은 빼자", opt=1)
    _put(conn, iid, "그대로", mid=said._addr(conn, did), line="폰을 뺐다")
    assert [m["mid"] for m in said.marks(conn, iid)] == [f"dec-{did}"]


def test_failed_mark_leaves_nothing(conn, word, notes, monkeypatch):
    iid, other = word
    first = _put(conn, iid, "넘김", to=other)["did"]
    monkeypatch.setattr(said, "_put", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        _put(conn, iid, "안함")
    assert [d["id"] for d in tracker.decisions(conn, iid)] == [first] and len(notes) == 1
    assert conn.execute("SELECT COUNT(*) FROM settled").fetchone()[0] == 1 and _line(conn, first)["mode"] == "settled"
    assert [(m["act"], m["did"]) for m in said.marks(conn, iid)] == [("넘김", first)]


def test_failed_notification_keeps_the_mark(conn, word, monkeypatch):
    monkeypatch.setattr(notify, "emit_detail", lambda *a, **k: 1 / 0)
    got = _put(conn, word[0], "미룸")
    assert got["did"] and got["notified"] is False and said.bare(conn, word[0]) == []
    capture_notes(monkeypatch, ok=False)
    assert _put(conn, word[0], "미룸", what="문서")["did"]


def test_caps_ignore_said(conn, word):
    iid, day = word[0], tracker.today_str()
    for n in range(settle.DAY_CAP):
        settle.record(conn, 900000 + n, iid, "said", 1, "settled")
    assert settle._over_cap(conn, iid, day) == ""
    _put(conn, iid, "미룸")
    assert disposition._settled_since(conn, "2000-01-01T00:00:00") == []
    for n in range(settle.ISSUE_CAP):
        settle.record(conn, 910000 + n, iid, "fork", 1, "settled")
    assert "상한" in settle._over_cap(conn, iid, day)


def test_day_is_the_page_that_holds_the_row(conn):
    """주소의 날이 그 줄이 서는 장이다 — `window` 와 어긋나면 누른 화면에 그 줄이 없다."""
    at = settled_page.evening(conn)
    for t, day in ((f"2026-05-04T{at}:00", "2026-05-04"), (f"2026-05-04T{at}:01", "2026-05-05"), ("2026-05-04T00:00:00", "2026-05-04")):
        got = settled_page.day_of(conn, t)
        lo, hi = settled_page.window(conn, got, "2026-06-01T00:00:00")
        assert str(got) == day and lo < t <= hi
    assert said.href(7, "2026-05-04") == "/decisions?f=revert&day=2026-05-04&row=7"


def test_mark_auto_only_for_the_secretary(conn, word):
    iid = word[0]
    sec = new_issue(conn, "조수", tags="조수")
    _chat(conn, sec, n=5)
    _chat(conn, sec, n=6, sec=11)
    _put(conn, sec, "요청아님", mid="c00000006")
    for mid in ("c00000001", "c00000005", "c00000006", "c0badbad0", "", "딴 글"):
        said.mark_auto(conn, mid, "#7 에 맡김")
    assert said.marks(conn, iid) == []
    assert [(m["mid"], m["act"], m["line"]) for m in said.marks(conn, sec)] == [
        ("c00000006", "요청아님", ""), ("c00000005", "그대로", "#7 에 맡김")]


# ---- 안 적힌 말(`said.late`) ----

@pytest.fixture
def alive(monkeypatch):
    """산 세션이 있는 이슈 — 넣은 것만 산다."""
    got = set()
    monkeypatch.setattr(said, "_live_issues", lambda conn, ids: got & set(ids))
    return got


def _late(conn, **kw):
    return [(i, a.mid) for i, a in said.late(conn, **kw)]


def _hours(n, base=0):
    return (datetime.datetime.now() + datetime.timedelta(hours=n, seconds=base)).strftime("%Y-%m-%dT%H:%M:%S")


def test_late_is_ended_or_twelve_hours(conn, alive):
    iid, other = new_issue(conn, "산 이슈"), new_issue(conn, "끝난 이슈")
    alive.add(iid)
    _chat(conn, iid, n=1)
    _chat(conn, other, n=2, sec=20)
    assert _late(conn) == [(other, "c00000002")]
    assert _late(conn, now=_hours(13)) == [(other, "c00000002"), (iid, "c00000001")]
    said.mark(conn, other, "c00000002", "그대로", line="키웠다")
    assert _late(conn) == []


def _relay(conn, iid, mid="c00000001", sec=20):
    """다른 대화의 글을 `sec` 때 옮겨 적었다."""
    tracker.add_log(conn, iid, "사람 말을 옮긴다", src_mid=mid)
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=? AND src_mid=?", (_at(sec), iid, mid))
    conn.commit()


def _round(conn, iid, sec, bg="0f0f0f0f"):
    """그 이슈에 `sec` 때 뜬 회차."""
    sid = tracker.add_session(conn, iid, "t", bg_id=bg)
    conn.execute("UPDATE issue_session SET created=? WHERE id=?", (_at(sec), sid))
    conn.commit()


def test_a_word_no_session_received_is_late_only_after_twelve_hours(conn, alive):
    """옮긴 말과 답은 그 뒤에 뜬 회차가 있어야 받은 것이다 — 세션이 없던 이슈나 말보다 먼저 끝난 세션은 「끝남」이 아니다."""
    src = new_issue(conn, "말이 간 이슈")
    never, before, after = (new_issue(conn, t) for t in ("세션이 없던 이슈", "먼저 끝난 이슈", "뒤에 뜬 이슈"))
    _round(conn, before, 1, "11111111")
    _chat(conn, src, n=1)
    for iid in (never, before, after):
        _relay(conn, iid)
    _round(conn, after, 30, "22222222")
    said.mark(conn, src, "c00000001", "그대로", line="옮겼다")
    assert [i for i, _m in _late(conn)] == [after]
    assert sorted(i for i, _m in _late(conn, now=_hours(13))) == sorted([never, before, after])
    assert {i: e for i, _a, e in said.late_rows(conn, now=_hours(13))} == {never: False, before: False, after: True}


def test_an_answer_put_into_a_live_session_counts_as_received(conn, alive):
    got, lost = new_issue(conn, "답이 들어간 이슈"), new_issue(conn, "답을 못 넣은 이슈")
    for iid, line in ((got, "[결정 재개] 답을 산 세션 0f0f0f0f에 전달했다 — 새 세션은 띄우지 않는다"),
                      (lost, "[결정 재개] 답을 산 세션 0f0f0f0f에 넣지 못했다 — 소켓이 없다")):
        _round(conn, iid, 1)
        _answer(conn, iid, "반만 해라")
        tracker.add_log(conn, iid, line)
    assert [i for i, _m in _late(conn)] == [got]


def test_late_within_counts_by_when_it_came(conn, alive):
    iid = new_issue(conn, "끝난 이슈")
    tracker.setting_set(conn, said.SINCE, _hours(-80))
    _chat(conn, iid, n=1, sec=-30 * 3600)
    _chat(conn, iid, n=2, sec=10)
    assert len(_late(conn)) == 2 and _late(conn, within=24) == [(iid, "c00000002")]


def test_late_waits_for_a_word_no_session_took_yet(conn, alive):
    """다음 회차를 기다리는 이슈의 답과 방금 온 글은 받은 세션이 끝난 것이 아니다."""
    iid = new_issue(conn, "기다리는 이슈")
    _answer(conn, iid, "반만 해라")
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    assert _late(conn) == [] and len(_late(conn, now=_hours(13))) == 1
    tracker.claim_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    _round(conn, iid, 30)                                       # 표식을 가져간 다음 회차
    assert len(_late(conn)) == 1
    fresh = new_issue(conn, "막 보낸 이슈")
    _chat(conn, fresh, n=7, sec=990)
    assert [i for i, _m in _late(conn)] == [iid]


def test_late_covers_every_kind_of_word(conn, alive):
    a, b, chosen = (new_issue(conn, t) for t in ("글로 답한 이슈", "옮겨 받은 이슈", "고르기만 한 이슈"))
    did = _answer(conn, a, "2) " + OPTS[1] + " 말고 셋째로", opt=None)
    _answer(conn, chosen, f"1) {OPTS[0]}", opt=1)
    _chat(conn, a, n=3)
    _relay(conn, b, "c00000003")
    _round(conn, a, 30, "11111111")
    _round(conn, b, 30, "22222222")
    assert sorted(_late(conn, now=_hours(1))) == sorted([(a, f"dec-{did}"), (a, "c00000003"), (b, "c00000003")])
    said.mark(conn, b, "c00000003", "그대로", line="했다")                 # 한 이슈의 처리는 그 이슈의 것이다
    assert (a, "c00000003") in _late(conn, now=_hours(1)) and (b, "c00000003") not in _late(conn, now=_hours(1))


def test_late_sees_a_bare_flip(conn, alive, monkeypatch):
    iid = new_issue(conn, "뒤집은 이슈")
    _chat(conn, iid, n=4)
    did = said.mark(conn, iid, "c00000004", "안함", what="게이트", now="안 한다", why="까닭")["did"]
    monkeypatch.setattr(settleflip, "_send", lambda c, i, d: ("session", "전했다"))
    new = settle.flip(conn, did, opt=2)["did"]
    _round(conn, iid, 1100)                                     # 뒤집은 것을 받을 다음 회차
    assert _late(conn, now=_hours(1)) == [(iid, f"dec-{new}")]


def test_late_does_not_call_a_session_ended_when_it_cannot_tell(conn, monkeypatch):
    import sessguard
    iid = new_issue(conn, "모르는 이슈")
    _chat(conn, iid, n=5)

    def broken():
        raise sessguard.RegistryError("못 읽었다")
    monkeypatch.setattr(sessguard, "shown_rows", broken)
    assert _late(conn) == [] and len(_late(conn, now=_hours(13))) == 1


def test_late_is_empty_when_off(conn, alive):
    _chat(conn, new_issue(conn, "끝난 이슈"), n=6)
    defaults.put(conn, said.GATE, "0")
    assert said.late(conn) == []


def test_late_asks_only_the_issues_with_unmarked_words(conn, alive, monkeypatch):
    """처리가 다 적힌 이슈와 보기만 고른 이슈를 다시 뒤지지 않고, 세 표를 색인으로만 읽는다."""
    marked, chosen, left = (new_issue(conn, t) for t in ("다 적은 이슈", "고르기만 한 이슈", "남은 이슈"))
    _chat(conn, marked, n=1)
    said.mark(conn, marked, "c00000001", "그대로", line="키웠다")
    _answer(conn, chosen, f"1) {OPTS[0]}", opt=1)
    _chat(conn, left, n=2)
    seen, real = [], said.bare
    monkeypatch.setattr(said, "bare", lambda c, i: seen.append(i) or real(c, i))
    ran = []
    conn.set_trace_callback(ran.append)
    said.late(conn)
    conn.set_trace_callback(None)
    assert seen == [left]
    for q in (q for q in ran if q.lstrip().upper().startswith("SELECT")):
        plan = " / ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + q))
        assert not any(f"SCAN {t}" in plan for t in ("issue_log", "issue_decision", "issue_session_chat", "c", "d", "l")), (q, plan)


def test_late_skips_a_teammates_issue(conn, alive, monkeypatch):
    """남의 팀 이슈에 쓴 내 답은 어느 관제소도 처리를 못 남긴다 — 세면 끝까지 안 지워진다. 목록(`asks`)은 그대로다."""
    mine, theirs = new_issue(conn, "내 이슈"), new_issue(conn, "동료 이슈")
    _answer(conn, mine, "반만 해라")
    _answer(conn, theirs, "크게 해라")
    for iid in (mine, theirs):
        _round(conn, iid, 30)
    monkeypatch.setattr(tracker, "is_mine", lambda c, i: i != theirs)
    assert [i for i, _m in _late(conn)] == [mine] and len(said.asks(conn, theirs)) == 1


def test_late_drops_week_old_words_of_done_issues(conn, alive):
    """닫힌 지 오래인 말은 적을 세션이 없다 — 목록이 늘기만 한다. 열린 이슈의 것은 남는다."""
    tracker.setting_set(conn, said.SINCE, _hours(-400))
    gone, recent, still = (new_issue(conn, t) for t in ("끝난 옛 말", "끝난 새 말", "열린 옛 말"))
    _chat(conn, gone, n=1, sec=-8 * 86400)
    _chat(conn, recent, n=2, sec=-6 * 86400)
    _chat(conn, still, n=3, sec=-8 * 86400)
    for iid in (gone, recent):
        tracker.update(conn, iid, state="done")
    assert sorted(_late(conn)) == [(recent, "c00000002"), (still, "c00000003")]


# ---- 세션이 정한 것은 사람의 답이 아니다 ----

def _deviated(conn, iid, mid="c00000001", what="줄 간격"):
    return said.mark(conn, iid, mid, "안함", what=what, now="그대로 둔다", why="그쪽 일이다")["did"]


def _person_then_self(conn, **kw):
    """사람의 답 뒤(같은 초 또는 그 뒤)에 `said` 로 스스로 정한 것이 선 이슈 → (이슈, 사람 답 결정)."""
    iid = new_issue(conn, "재는 이슈")
    _chat(conn, iid)
    did = _answer(conn, iid, "반만 해라", sec=1000)
    assert _deviated(conn, iid, **kw)
    return iid, did


def test_answer_text_and_last_answered_skip_self_decisions(conn):
    iid, did = _person_then_self(conn)
    assert batch._last_answered(conn, iid) == [did]
    text = batch._decision_answer_text(conn, iid)
    assert "반만 해라" in text and "시킨 말과 다르게" not in text


def test_repo_card_stays_the_last_answer_after_self_decisions(conn):
    """저장소 카드에 답한 뒤 세션이 스스로 남긴 것은 그보다 새 답이 아니다 — 그 답으로 멈춘 판을 그 답의 길로 다룬다."""
    iid, did = _person_then_self(conn)
    card = conn.execute("SELECT * FROM issue_decision WHERE id=?", (did,)).fetchone()
    assert repos.last_answer(conn, iid, card)


def test_last_answer_source_skips_self_decisions(conn):
    iid, _did = _person_then_self(conn)
    assert tracker.last_answer_source(conn, iid) == "user"


def test_newer_launch_answer_skips_self_decisions(conn):
    iid = new_issue(conn, "띄울 이슈")
    other = new_issue(conn, "물은 이슈")
    _chat(conn, other)
    d = tracker.get_decision(conn, _answer(conn, other, "띄운다", sec=1000, title=f"#{iid} 을 띄울까"))
    _deviated(conn, other, what=f"#{iid} 띄우기")
    assert launch_answer._newer(conn, d, iid) == ""


def test_self_decision_does_not_stale_the_ledger(conn):
    iid = new_issue(conn, "조수", tags="조수")
    cid = _chat(conn, iid)
    conn.execute("UPDATE issue_session_chat SET updated=created WHERE id=?", (cid,))
    conn.commit()
    _answer(conn, iid, "반만 해라", sec=20)
    tracker.add_log(conn, iid, f"{secretary_ledger.LOG_HEAD} 갱신")
    _deviated(conn, iid)
    assert secretary.ledger_stale(conn, iid, SID[:8]) == ""
