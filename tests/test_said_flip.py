"""#20836 — 시킨 말과 다르게 한 것을 사람이 뒤집는 길과 그 결과, 세션이 고쳐 남겨 물러난 줄. 사람 글은 모두 지어낸 글이다."""
import datetime

import pytest

import batch
import decision_graph
import decisions
import defaults
import said
import settle
import settleflip
import tracker
from helpers import capture_notes, new_issue
from test_settle_flip import SID, _addr, _close, _issue, _kids, _live, _logs, _row, launches, posts  # noqa: F401

WORD = "c00000001"
WHY = "그쪽이 먼저 시작했다"


@pytest.fixture(autouse=True)
def notes(monkeypatch, conn):
    got = capture_notes(monkeypatch)
    tracker.setting_set(conn, said.SINCE, (datetime.datetime.now() - datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S"))
    return got


@pytest.fixture
def word(conn, launches, posts):  # noqa: F811
    """사람이 글을 보낸 이슈(산 세션이 있다)와 맡은 이슈."""
    iid, other = _issue(conn, "재는 이슈"), new_issue(conn, "맡은 이슈")
    tracker.add_session_chat(conn, iid, SID, WORD, "socket", "게이트를 줄여 달라", ())
    _live()
    return iid, other


def _off(conn, iid, *, mid=WORD, act="안함", what="게이트", now="안 한다", **kw):
    return said.mark(conn, iid, mid, act, what=what, now=now, why=WHY, **kw)["did"]


@pytest.fixture
def pair(conn, word):
    """세션이 같은 「무엇을」을 고쳐 남겨 앞 결정이 물러났다 → (이슈, 물러난 결정, 지금 결정)."""
    iid, other = word
    old = _off(conn, iid)
    return iid, old, _off(conn, iid, act="넘김", to=other)


# ---- 세션이 고쳐 남겨 물러난 줄 ----

def test_graph_does_not_say_a_person_flipped_it(conn, pair):
    iid, _old, new = pair
    [chain] = decision_graph.load(conn, iid)
    kinds = [decision_graph.outcome(d)[:2] for d in chain["decisions"]]
    assert kinds == [("session", f"세션이 고쳐 남겼다 → 결정 {_addr(conn, new)}"), ("session", "세션이 정했다")]
    assert "뒤집혔다" not in decision_graph.fragment(conn, iid)["html"]


def test_replaced_row_is_not_kept_from_the_session(conn, pair):
    _iid, old, new = pair
    tracker.set_src("cli", "issue-answer", SID[:8])
    try:
        assert not settleflip.kept_from_session(conn, old)
        settle.flip(conn, new, opt=2)
        assert settleflip.kept_from_session(conn, new)
    finally:
        tracker.clear_src()


def test_reopening_a_replaced_row_keeps_the_new_one(conn, pair):
    iid, old, new = pair
    was = _row(conn, new)
    code, text, _loc = decisions.handle_reopen(old, {})
    assert code == 409 and _addr(conn, new) in text and tracker.get_decision(conn, old)["state"] == "answered"
    settleflip.reopened(conn, old)                      # 문을 안 거쳐도 지금 줄은 그대로다
    assert _row(conn, new) == was
    assert _off(conn, iid) not in (None, new)           # 고쳐 남기기가 「이미 뒤집은 줄」로 안 막힌다


def test_flipping_a_replaced_row_points_to_the_new_one(conn, pair):
    iid, old, new = pair
    last = _off(conn, iid, act="미룸", now="내일 한다")
    with pytest.raises(settle.Refused) as e:
        settle.flip(conn, old, opt=2)
    assert e.value.code == 409 and _addr(conn, last) in str(e.value) and _addr(conn, new) not in str(e.value)
    assert settleflip.look(conn, old) == (None, None)
    assert _row(conn, old)["flip_did"] == new and settle.flip(conn, last, opt=2)["state"] == "session"


def test_replaced_pair_is_not_a_word(conn, pair):
    """물러난 줄의 `flip_did` 가 가리키는 결정은 사람 말이 아니다 — 그 결정을 사람이 다시 열어 보기로 답해도 그렇다."""
    iid, _old, new = pair
    assert [a.mid for a in said.asks(conn, iid)] == [WORD]
    assert decisions.handle_reopen(new, {})[0] == 200
    tracker.answer_decision(conn, new, answer=f"2) {said.AS_SAID}", answer_opt=2, by="user")
    assert [a.mid for a in said.asks(conn, iid)] == [WORD]


# ---- 뒤집기 ----

def _flip(conn, did, **kw):
    return settle.flip(conn, did, **kw)["did"]


def _bare(conn, iid):
    return [a.mid for a in said.bare(conn, iid)]


def _said(conn, iid, mid, act="그대로", line="지금 한다"):
    said.mark(conn, iid, mid, act, line=line if act == "그대로" else "")


def _result(conn, did):
    return said.result(conn, _row(conn, did))


def test_flip_does_not_brake(conn, word, capsys):
    iid = word[0]
    one, two = _off(conn, iid), _off(conn, iid, what="문서")
    was = [defaults.get(conn, settle.key_of(k)) for k in settle.KINDS]
    got = settle.flip(conn, one, opt=2)
    assert got["state"] == "session" and "적지 못했다" not in got["text"]
    settleflip.reopened(conn, two)
    assert [defaults.get(conn, settle.key_of(k)) for k in settle.KINDS] == was and settle.off_whys(conn) == {}
    assert "실패" not in capsys.readouterr().err


def test_flip_is_a_new_word(conn, word):
    iid = word[0]
    did = _off(conn, iid)
    was = [tuple(m) for m in said.marks(conn, iid)]
    assert _bare(conn, iid) == []
    new = _flip(conn, did, opt=2)
    assert _bare(conn, iid) == [f"dec-{new}"] and [tuple(m) for m in said.marks(conn, iid)] == was


def test_flip_closed_issue(conn, word):
    iid = word[0]
    did = _off(conn, iid)
    _close(conn, iid)
    new = _flip(conn, did, opt=2)
    [kid] = _kids(conn, iid)
    assert _bare(conn, kid) == [f"dec-{new}"] and _bare(conn, iid) == []
    assert WORD in tracker.get(conn, kid)["body"] and WORD in tracker.get_decision(conn, new)["body"]      # 산 세션 글을 못 받는 회차도 안다
    assert _result(conn, did)["state"] == "sent"
    _said(conn, kid, f"dec-{new}")
    assert _result(conn, did) == {"state": "started", "text": "말한 대로 시작함 — 지금 한다", "row": None}


@pytest.mark.parametrize("flips, act, state, text", [
    ([], None, "off", ""),
    ([], "그대로", "kept", "그 뒤 말한 대로 함 — 지금 한다"),
    ([{"opt": 2}], None, "sent", "세션이 받음"),
    ([{"opt": 2}], "그대로", "started", "말한 대로 시작함 — 지금 한다"),
    ([{"opt": 2}], "미룸", "again", "또 다르게 함"),
    ([{"text": "반만 해라"}], None, "sent", "세션이 받음"),
    ([{"text": "반만 해라"}], "그대로", "started", "적은 대로 시작함 — 지금 한다"),
    ([{"opt": 2, "text": "반만 해라"}], "그대로", "started", "적은 대로 시작함 — 지금 한다"),
    ([{"text": "반만 해라"}], "미룸", "again", "또 다르게 함"),
    ([{"opt": 2}, {"opt": 1}], None, "sent", "세션이 받음"),
    ([{"opt": 2}, {"opt": 1}], "그대로", "started", "세션이 한 대로 둠"),
    ([{"opt": 2}, {"opt": 1}], "요청아님", "started", "세션이 한 대로 둠"),
    ([{"opt": 2}, {"opt": 1}], "미룸", "again", "또 다르게 함"),
])
def test_result_table(conn, word, notes, flips, act, state, text):
    iid = word[0]
    did, mid, new = _off(conn, iid), WORD, None
    for kw in flips:
        mid = f"dec-{_flip(conn, did, **kw)}"
    rung = len(notes)
    if act in said.OFF:
        new = _off(conn, iid, mid=mid, act=act, now="내일 한다")
    elif act:
        _said(conn, iid, mid, act)
    assert _result(conn, did) == {"state": state, "text": text, "row": new}
    assert len(notes) - rung == (1 if new else 0)
    if new:                             # 또 다르게 한 것을 그 뒤 말한 대로 했으면 앞 줄도 풀린다
        _said(conn, iid, mid, line="결국 했다")
        assert _result(conn, new)["state"] == "kept" and _result(conn, did)["state"] == "started"


def test_result_of_a_replaced_row_points_to_the_new_one(conn, pair):
    """세션이 고쳐 남긴 것은 사람이 뒤집은 것이 아니다."""
    iid, old, _new = pair
    last = _off(conn, iid, act="미룸", now="내일 한다")
    assert _result(conn, old) == {"state": "off", "text": "", "row": last}


def test_result_says_where_it_went(conn, word, monkeypatch):
    did = _off(conn, word[0])
    monkeypatch.setattr(settleflip, "_send", lambda c, iid, d: ("failed", "못 갔다"))
    _flip(conn, did, opt=2)
    assert _result(conn, did)["text"] == "전하지 못함"


def test_reflip_keep(conn, word):
    iid = word[0]
    did = _off(conn, iid)
    first = _flip(conn, did, opt=2)
    last = _flip(conn, did, opt=1)
    assert first != last and [a.mid for a in said.asks(conn, iid)] == [WORD, f"dec-{last}"]
    assert said.origin(conn, last) == WORD and said.origin(conn, first) == ""


def test_moved_issue_gets_note(conn, word):
    iid, other = word
    did = _off(conn, iid, act="넘김", to=other)
    was, before = tracker.get(conn, other)["state"], len(_logs(conn, other))
    new = _flip(conn, did, text="비밀스러운 말이다")
    [line] = _logs(conn, other)[before:]
    assert line.startswith(f"[뒤집음] #{iid} 에서 사람이 ") and _addr(conn, new) in line and "비밀스러운" not in line
    assert tracker.get(conn, other)["state"] == was
    settle.flip(conn, did, text="비밀스러운 말이다")            # 같은 것을 다시 누르면 더 안 적는다
    assert len(_logs(conn, other)) == before + 1
    _flip(conn, did, opt=1)
    assert sum("그대로 두기로" in t for t in _logs(conn, other)) == 1 and len(_logs(conn, other)) == before + 2
    _flip(conn, _off(conn, iid, what="문서"), opt=2)            # 넘긴 것이 아니면 안 적는다
    assert len(_logs(conn, other)) == before + 2


def test_note_failure_does_not_stop_the_flip(conn, word, monkeypatch):
    iid, other = word
    did, real = _off(conn, iid, act="넘김", to=other), tracker.add_log

    def add_log(c, i, *a, **kw):
        if i == other:
            raise tracker.TeamRecordLocked("서버가 안 닿는다")
        return real(c, i, *a, **kw)
    monkeypatch.setattr(tracker, "add_log", add_log)
    assert settle.flip(conn, did, opt=2)["state"] == "session"


def test_origin_is_the_first_word(conn, word):
    """또 다르게 한 것을 다시 뒤집어도 맨 처음 시킨 말을 가리킨다."""
    iid = word[0]
    one = _flip(conn, _off(conn, iid), opt=2)
    two = _flip(conn, _off(conn, iid, mid=f"dec-{one}", act="미룸", now="내일 한다"), opt=2)
    assert said.origin(conn, one) == said.origin(conn, two) == WORD
    assert said.origin(conn, 99999) == ""


def test_first_word_survives_a_reflip(conn, word):
    """뒤집은 것에 또 다르게 한 뒤 사람이 원래 줄을 다시 뒤집으면 앞의 뒤집기는 물러난다 — 그 줄의 처음 시킨 말은 그대로다."""
    iid = word[0]
    did = _off(conn, iid)
    first = _flip(conn, did, opt=2)
    again = _off(conn, iid, mid=f"dec-{first}", act="미룸", now="내일 한다")
    for text in ("반만 해라", "다 해라"):                           # 두 번 물러나도 따라간다
        _flip(conn, did, text=text)
        assert said.first_word(conn, _row(conn, again)) == WORD
    assert said.origin(conn, first) == ""


def test_typing_the_option_text_is_not_taking_it_back(conn, word):
    """보기 글을 그대로 적은 답은 고른 번호가 없고 적은 글도 빈다 — 「세션이 한 대로 둔다」로 읽지 않는다."""
    iid = word[0]
    did = _off(conn, iid)
    new = _flip(conn, did, text=said.AS_SAID)
    row = tracker.get_decision(conn, new)
    assert not row["answer_opt"] and decisions.typed_text(row, decisions.mine_login(conn)) == ""
    _said(conn, iid, f"dec-{new}")
    assert _result(conn, did) == {"state": "started", "text": "말한 대로 시작함 — 지금 한다", "row": None}


@pytest.mark.parametrize("kw", [{"opt": 2}, {"text": "반만 해라"}, {"text": said.AS_SAID}])
def test_a_flip_cannot_be_waved_off(conn, word, kw):
    """뒤집은 것은 시킨 말이다. `요청아님` 으로 남기면 아무 자취 없이 묻힌다."""
    iid = word[0]
    did = _off(conn, iid)
    mid = f"dec-{_flip(conn, did, **kw)}"
    with pytest.raises(settle.Refused) as e:
        _said(conn, iid, mid, "요청아님")
    assert e.value.code == 409 and all(w in str(e.value) for w in ("그대로", *said.OFF))
    assert _bare(conn, iid) == [mid] and _result(conn, did)["state"] == "sent"


def test_a_person_flipping_the_row_is_the_persons_doing(conn, pair):
    """물러난 줄과 달리 사람이 뒤집은 줄은 흐름도와 다시 열기가 사람의 뒤집기로 본다."""
    iid, _old, now = pair
    new = _flip(conn, now, opt=2)
    [chain] = decision_graph.load(conn, iid)
    assert [d.get("flipped_to") for d in chain["decisions"]] == [None, _addr(conn, new), None]
    assert "뒤집혔다" in decision_graph.fragment(conn, iid)["html"]
    again = _off(conn, iid, mid=f"dec-{new}", act="미룸", now="내일 한다")
    settleflip.reopened(conn, now)                       # 줄의 결정을 다시 묻게 했다 — 뒤집은 결정은 물러난다
    assert _row(conn, new)["kind"] == "" and [a.mid for a in said.asks(conn, iid)] == [WORD]
    assert said.first_word(conn, _row(conn, again)) == WORD


def test_result_and_first_word_follow_the_new_numbers(conn, word):
    """서버가 결정 번호를 새로 매긴 뒤에도 줄과 뒤집은 결정이 이어진다."""
    iid = word[0]
    did = _off(conn, iid)
    first = _flip(conn, did, opt=2)
    again = _off(conn, iid, mid=f"dec-{first}", act="미룸", now="내일 한다")
    ids = {first: first + 500, again: again + 500}
    for old, new in ids.items():
        conn.execute("UPDATE issue_decision SET id=? WHERE id=?", (new, old))
        conn.execute("UPDATE settled SET did=? WHERE did=?", (new, old))
        conn.execute("UPDATE settled SET flip_did=? WHERE flip_did=?", (new, old))
    said.move(conn, iid, iid, ids)
    assert _result(conn, did) == {"state": "again", "text": "또 다르게 함", "row": ids[again]}
    assert said.first_word(conn, _row(conn, ids[again])) == WORD


# ---- 산 세션에 넣는 글 ----

MISMATCH = ("보기와 함께 적은 글이 있다. 글이 고른 보기나 카드의 「밖」과 어긋나면 글을 따른다. "
            "따르지 않는 것이 있으면 issue-said 로 남긴다.")
BUNDLE = (f"{tracker.DECISION_PREFIX} 설계 묶음 — 두 가지를 정한다 — 1) 자리: 위 — 먼저 든다 (권장) / 아래 — 손이 닿는다 · "
          "2) 이름: 짧게 — 한 줄에 선다 (권장) / 길게 — 뜻이 선다 · 기본값(답 없으면): 없음 — 기다린다")


def _answered(conn, iid, answer, opt=None, *, body="", options=("좁게", "넓게")):
    did = tracker.add_decision(conn, iid, title="줄 간격", body=body, options=list(options))
    tracker.answer_decision(conn, did, answer=answer, answer_opt=opt, by="user")
    return did


def test_answer_text(conn, word):
    iid = word[0]

    def text(*dids):
        return batch._decision_answer_text(conn, iid, 0, dids)
    plain, both, free = _answered(conn, iid, "1) 좁게", 1), _answered(conn, iid, "폰은 넓게", 1), _answered(conn, iid, "둘 다 싫다")
    assert "issue-said" not in text(plain)
    t = text(both)
    assert MISMATCH in t and f"`{{wd_bin}}/issue-said {iid} dec-{both} " in t and "처음 시킨 말" not in t and "\n" not in t
    assert MISMATCH not in text(free) and f"/issue-said {iid} dec-{free} " in text(free)
    t = text(plain, both, free)
    assert t.count(MISMATCH) == 1 and f"dec-{both} " in t and f"dec-{free} " in t and f"dec-{plain}" not in t
    new = _flip(conn, _off(conn, iid), opt=2)
    t = text(new)
    assert f"처음 시킨 말 {WORD}" in t and f"/issue-said {iid} dec-{new} " in t and MISMATCH not in t
    defaults.put(conn, "said.gate", "0")
    assert "issue-said" not in text(both) + text(new) and MISMATCH not in text(both)


def test_answer_text_of_a_bundle(conn, word):
    iid = word[0]
    did = _answered(conn, iid, "x", body=BUNDLE, options=())
    made = decisions.bundle_text(decisions.parse_bundle(tracker.get_decision(conn, did)), [0, 1])
    for answer, has in ((made, False), (made + " — 폰은 위로", True)):
        conn.execute("UPDATE issue_decision SET answer=? WHERE id=?", (answer, did))
        t = batch._decision_answer_text(conn, iid, 0, [did])
        assert (MISMATCH in t, f"dec-{did} " in t) == (has, has)


def test_flip_text_reaches_the_live_session(conn, word, posts):  # noqa: F811
    iid = word[0]
    new = _flip(conn, _off(conn, iid), opt=2)
    assert f"처음 시킨 말 {WORD}" in posts[-1] and f"issue-said {iid} dec-{new}" in posts[-1]
