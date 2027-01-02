"""통화 기록 두 표와 통화 설정(이슈 #20871)."""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import calllog  # noqa: E402
import defaults  # noqa: E402
import migrate  # noqa: E402
import people  # noqa: E402
import tracker  # noqa: E402


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _issue(conn, title="통화 시험"):
    return tracker.create(conn, title, size="S")


def _call(conn, iid, *lines, why="user"):
    cid = calllog.open_call(conn, iid, None, "폰")
    ids = [calllog.add_line(conn, cid, who, text) for who, text in lines]
    calllog.close_call(conn, cid, why)
    return cid, ids


def _count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ── 통화와 줄 ────────────────────────────────────────────────────────────────

def test_calls_come_in_order_with_their_lines(conn):
    iid = _issue(conn)
    first, _ = _call(conn, iid, ("me", "하나"), ("call", "둘"), ("me", "셋"))
    second, _ = _call(conn, iid, ("me", "넷"), why="idle")
    got = calllog.calls(conn, iid)
    assert [c["id"] for c in got] == [first, second]
    assert set(got[0]) == {"id", "issue_id", "started", "ended", "why", "device", "lines"}
    assert (got[0]["issue_id"], got[0]["device"], got[0]["why"], got[1]["why"]) == (iid, "폰", "user", "idle")
    assert got[0]["started"] and got[0]["ended"]
    assert [(ln["who"], ln["text"]) for ln in got[0]["lines"]] == [("me", "하나"), ("call", "둘"), ("me", "셋")]
    line = got[0]["lines"][0]
    assert (line["heard"], line["hand"], line["mid"], line["call_id"]) == (None, "", "", first)


def test_other_issue_calls_are_not_mixed(conn):
    iid, other = _issue(conn), _issue(conn, "남")
    _call(conn, other, ("me", "남의 말"))
    assert calllog.calls(conn, iid) == []
    assert calllog.stamp(conn, iid) == (0, 0, "")


def test_empty_call_disappears_on_close(conn):
    iid = _issue(conn)
    calllog.close_call(conn, calllog.open_call(conn, iid, None, "폰"), "user")
    assert calllog.calls(conn, iid) == []
    assert _count(conn, "issue_call") == 0


def test_second_close_keeps_the_first_reason(conn):
    iid = _issue(conn)
    cid, _ = _call(conn, iid, ("me", "말"), why="moved")
    calllog.close_call(conn, cid, "net")
    assert calllog.calls(conn, iid)[0]["why"] == "moved"


def test_line_for_a_missing_call_is_not_recorded(conn):
    assert calllog.add_line(conn, 999, "me", "떠돌이") == 0
    assert _count(conn, "issue_call_line") == 0


def test_bad_speaker_and_hand_are_refused(conn):
    cid = calllog.open_call(conn, _issue(conn), None, "폰")
    with pytest.raises(ValueError):
        calllog.add_line(conn, cid, "session", "x")
    line = calllog.add_line(conn, cid, "me", "x")
    with pytest.raises(ValueError):
        calllog.set_line(conn, line, hand="done")


def test_set_line_changes_only_what_is_given(conn):
    iid = _issue(conn)
    cid = calllog.open_call(conn, iid, None, "폰")
    line = calllog.add_line(conn, cid, "call", "가나다라")
    calllog.set_line(conn, line, heard=0)
    calllog.set_line(conn, line, text="가나다라마", hand="hold")
    calllog.set_line(conn, line)
    got = calllog.calls(conn, iid)[0]["lines"][0]
    assert (got["text"], got["heard"], got["hand"], got["mid"]) == ("가나다라마", 0, "hold", "")


def test_stamp_moves_on_every_change_even_within_a_second(conn):
    iid = _issue(conn)
    cid = calllog.open_call(conn, iid, None, "폰")
    seen = [calllog.stamp(conn, iid)]
    line = calllog.add_line(conn, cid, "me", "말")
    seen.append(calllog.stamp(conn, iid))
    calllog.set_line(conn, line, hand="hold")
    seen.append(calllog.stamp(conn, iid))
    calllog.set_line(conn, line, hand="sent")
    seen.append(calllog.stamp(conn, iid))
    calllog.close_call(conn, cid, "user")
    seen.append(calllog.stamp(conn, iid))
    assert len(set(seen)) == len(seen)
    assert seen[-1][:2] == (1, 1)


# ── 세션에 싣기 ──────────────────────────────────────────────────────────────

def test_carry_takes_each_line_once(conn):
    iid = _issue(conn)
    _call(conn, iid, ("me", "하나"), ("call", "둘"))
    first = calllog.carry(conn, iid, "m1")
    assert [ln["text"] for ln in first] == ["하나", "둘"]
    assert [ln["mid"] for ln in first] == ["m1", "m1"]
    assert calllog.carry(conn, iid, "m2") == []
    assert [ln["text"] for ln in calllog.carried(conn, "m1")] == ["하나", "둘"]
    assert calllog.carried(conn, "m2") == []


def test_carry_without_a_message_number_marks_nothing(conn):
    iid = _issue(conn)
    _call(conn, iid, ("me", "하나"))
    assert calllog.carry(conn, iid, "") == []
    assert calllog.carried(conn, "") == []
    assert len(calllog.carry(conn, iid, "m1")) == 1


def test_carry_keeps_to_the_last_forty_lines(conn):
    iid = _issue(conn)
    _call(conn, iid, *[("me", f"옛 {i}") for i in range(10)])
    _call(conn, iid, *[("me", f"새 {i}") for i in range(40)])
    got = calllog.carry(conn, iid, "m1")
    assert [ln["text"] for ln in got] == [f"새 {i}" for i in range(40)]
    assert calllog.carry(conn, iid, "m2") == []


def test_carry_leaves_waiting_and_withdrawn_requests(conn):
    """맡기기를 기다리는 말은 제 때에 스스로 나가고, 거둔 말은 세션에 가면 안 된다. 못 나간 말은 함께 싣는다."""
    iid = _issue(conn)
    _, ids = _call(conn, iid, ("me", "기다림"), ("me", "거둠"), ("me", "실패"), ("me", "그냥"))
    for line, hand in zip(ids, ("hold", "dropped", "failed")):
        calllog.set_line(conn, line, hand=hand)
    assert [ln["text"] for ln in calllog.carry(conn, iid, "m1")] == ["실패", "그냥"]


def test_handed_line_is_not_carried_again(conn):
    iid = _issue(conn)
    _, ids = _call(conn, iid, ("me", "맡김"), ("me", "남음"))
    calllog.set_line(conn, ids[0], hand="sent", mid="h1")
    assert [ln["text"] for ln in calllog.carry(conn, iid, "m1")] == ["남음"]
    assert [ln["text"] for ln in calllog.carried(conn, "h1")] == ["맡김"]


# ── 다시 뜰 때 ───────────────────────────────────────────────────────────────

def test_sweep_closes_open_calls_and_fails_waiting_hands(conn):
    iid = _issue(conn)
    cid = calllog.open_call(conn, iid, None, "폰")
    line = calllog.add_line(conn, cid, "me", "해 줘")
    calllog.set_line(conn, line, hand="hold")
    _, ids = _call(conn, iid, ("me", "끊은 뒤 기다리던 것"))       # 닫힌 통화의 기다림도 다시 뜨면 사라진다
    calllog.set_line(conn, ids[0], hand="hold")
    calllog.open_call(conn, iid, None, "PC")                        # 줄 없는 열린 통화는 남기지 않는다
    assert calllog.sweep(conn) == 2
    got = calllog.calls(conn, iid)
    assert [c["why"] for c in got] == ["restart", "user"]
    assert all(c["ended"] for c in got)
    assert [c["lines"][0]["hand"] for c in got] == ["failed", "failed"]
    assert calllog.sweep(conn) == 0


def _hands(conn, iid):
    return [(ln["hand"], ln["way"]) for c in calllog.calls(conn, iid) for ln in c["lines"]]


@pytest.mark.parametrize("restart", [False, True])
def test_a_request_waiting_for_the_person_ends_unhanded_with_the_call(conn, restart):
    """`held` 는 통화가 끝나거나 콘솔이 다시 뜨면 「안 맡겼다」가 되고 다음 글에 실리지 않는다. 끝난 뒤에 `held` 가 된 말도 다시 뜨면 같다."""
    iid = _issue(conn)
    cid = calllog.open_call(conn, iid, None, "폰")
    ids = [calllog.add_line(conn, cid, "me", t) for t in ("기다림", "세는 중")]
    calllog.set_line(conn, ids[0], hand="held", way="held")
    calllog.set_line(conn, ids[1], hand="hold", way="hold")
    assert calllog.carry(conn, iid, "m0") == []
    if restart:
        calllog.close_call(conn, cid, "user")
        calllog.set_line(conn, ids[0], hand="held", way="held")
        calllog.sweep(conn)
        assert _hands(conn, iid) == [("dropped", "over"), ("failed", "fail")]
    else:
        calllog.close_call(conn, cid, "user")
        assert _hands(conn, iid) == [("dropped", "over"), ("hold", "hold")], "끝난 뒤에도 세던 말은 제 때에 나간다"
    assert "기다림" not in [ln["text"] for ln in calllog.carry(conn, iid, "m1")]


def test_words_still_being_understood_when_the_call_ends_do_not_ride_along(conn):
    iid = _issue(conn)
    cid = calllog.open_call(conn, iid, None, "폰")
    for text, way in (("알아듣는 중", "catch"), ("옛 기록", "")):
        calllog.set_line(conn, calllog.add_line(conn, cid, "me", text, "undecided"), way=way)
    calllog.close_call(conn, cid, "user")
    assert _hands(conn, iid) == [("", "over"), ("", "")]
    assert [ln["text"] for ln in calllog.carry(conn, iid, "m1")] == ["옛 기록"]


@pytest.mark.parametrize("way", ["drop", "keep", "swap", "over", "cancel"])
def test_words_shown_as_unhanded_never_ride_along(conn, way):
    iid = _issue(conn)
    _, ids = _call(conn, iid, ("me", "거둔 말"), ("me", "그냥"))
    calllog.set_line(conn, ids[0], hand="", way=way)
    assert [ln["text"] for ln in calllog.carry(conn, iid, "m1")] == ["그냥"]


def test_sweep_knows_a_request_that_already_went(conn):
    """보낸 뒤 적기 전에 콘솔이 죽었다. 「못 맡겼다」로 서면 사람이 같은 일을 또 맡긴다."""
    iid = _issue(conn)
    _, ids = _call(conn, iid, ("me", "간 말"), ("me", "못 간 말"), ("me", "번호만 적은 말"))
    for line, mid in zip(ids, ("c1", "c2", "c3")):
        calllog.set_line(conn, line, hand="hold", way="hold")
        calllog.bind(conn, [line], mid)
    tracker.add_session_chat(conn, iid, "s", "c1", "socket", "뜻", [])
    tracker.add_session_chat(conn, iid, "s", "c2", "socket", "뜻", [], state="failed")
    calllog.sweep(conn)
    assert _hands(conn, iid) == [("sent", "sent"), ("failed", "fail"), ("failed", "fail")]


# ── 뜻과 다시 들은 글 ────────────────────────────────────────────────────────

def test_meaning_way_and_exact_text_are_kept(conn):
    iid = _issue(conn)
    _, (line,) = _call(conn, iid, ("me", "100%로 배포해"))
    mean = [{"t": "백업한 뒤 배포한다", "was": "100%로 배포한다", "k": "card"}]
    calllog.set_line(conn, line, mean=mean, way="hold", exact="백업하고 배포해")
    calllog.set_line(conn, line, hand="sent")
    got = calllog.calls(conn, iid)[0]["lines"][0]
    assert (got["mean"], got["way"], got["exact"], got["text"], got["own"]) == (mean, "hold", "백업하고 배포해", "100%로 배포해", 0)
    assert got["typed"] == 0
    calllog.set_line(conn, line, typed=True)
    assert calllog.calls(conn, iid)[0]["lines"][0]["typed"] == 1
    calllog.set_line(conn, line, mean=[])
    assert calllog.calls(conn, iid)[0]["lines"][0]["mean"] == []
    with pytest.raises(ValueError):
        calllog.set_line(conn, line, way="done")


def test_bind_marks_only_what_the_person_said(conn):
    iid = _issue(conn)
    _, ids = _call(conn, iid, ("me", "하나"), ("call", "둘"), ("me", "셋"))
    calllog.bind(conn, ids[:2], "c1")
    calllog.bind(conn, [], "c1")
    assert [ln["text"] for ln in calllog.carried(conn, "c1")] == ["하나"] and calllog.bound(conn, ids) == {ids[0]: "c1"}
    calllog.carry(conn, iid, "c1")
    assert [ln["own"] for ln in calllog.carried(conn, "c1")] == [1, 0, 0]
    calllog.uncarry(conn, "c1", head=True)
    assert [ln["text"] for ln in calllog.carried(conn, "c1")] == ["하나"]
    calllog.uncarry(conn, "c1")
    assert calllog.carried(conn, "c1") == [] and calllog.bound(conn, ids) == {}
    calllog.set_line(conn, ids[2], hand="sent", mid="c2")
    assert calllog.bound(conn, ids) == {ids[2]: "c2"}
    calllog.set_line(conn, ids[2], mid="")
    assert calllog.bound(conn, ids) == {}


@pytest.mark.parametrize("lines,want", [
    ([("운영에", ""), ("배포해", "")], "운영에 배포해"),
    ([("운영에", ""), ("100% 배포해", "운영에 백업하고 배포해")], "운영에 백업하고 배포해"),
    ([("가", "나"), ("다", "")], "나 다"),
    ([("가", "나"), ("다", "나 라")], "나 라"),
    ([], "")])
def test_the_exact_text_stands_for_the_turn_up_to_its_line(lines, want):
    assert calllog.spoken([{"text": t, "exact": x} for t, x in lines]) == want


def test_old_and_new_databases_end_with_the_same_columns(tmp_path):
    cols = lambda c: [r["name"] for r in c.execute("PRAGMA table_info(issue_call_line)")]
    new = tracker.connect(str(tmp_path / "new.db"))
    want = cols(new)
    new.close()
    assert want[-5:] == ["mean", "way", "exact", "own", "typed"]
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE issue_call_line (id INTEGER PRIMARY KEY AUTOINCREMENT, call_id INTEGER NOT NULL, who TEXT NOT NULL,"
                " text TEXT NOT NULL DEFAULT '', at TEXT NOT NULL, heard INTEGER, hand TEXT NOT NULL DEFAULT '', mid TEXT NOT NULL DEFAULT '',"
                " updated TEXT NOT NULL)")
    for who, hand, mid in (("me", "sent", "c1"), ("me", "failed", "c2"), ("me", "failed", ""), ("me", "", "c1"), ("call", "", "c1")):
        old.execute("INSERT INTO issue_call_line(call_id, who, text, at, hand, mid, updated) VALUES(1, ?, '말', '', ?, ?, '')", (who, hand, mid))
    old.commit()
    old.close()
    for _ in range(2):
        c = tracker.connect(path)
        assert cols(c) == want
        assert [r["own"] for r in c.execute("SELECT own FROM issue_call_line ORDER BY id")] == [1, 1, 0, 0, 0]      # 옛 맡긴 말도 글 자체로 알아본다
        c.close()


# ── 번호와 지우기 ────────────────────────────────────────────────────────────

def test_promoted_issue_reads_the_old_calls(conn):
    old, new = _issue(conn, "옛"), _issue(conn, "새")
    _call(conn, old, ("me", "올리기 전"))
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, ?)", (old, new, tracker._now()))
    conn.commit()
    _call(conn, new, ("me", "올린 뒤"))
    assert [c["lines"][0]["text"] for c in calllog.calls(conn, new)] == ["올리기 전", "올린 뒤"]
    assert calllog.stamp(conn, new)[:2] == (2, 2)
    assert [ln["text"] for ln in calllog.carry(conn, new, "m1")] == ["올리기 전", "올린 뒤"]


def test_deleting_the_issue_removes_both_tables(conn):
    iid, other = _issue(conn), _issue(conn, "남")
    _call(conn, iid, ("me", "지울 말"))
    _call(conn, other, ("me", "남길 말"))
    tracker.delete(conn, iid)
    assert (_count(conn, "issue_call"), _count(conn, "issue_call_line")) == (1, 1)
    tracker.delete(conn, other)
    assert (_count(conn, "issue_call"), _count(conn, "issue_call_line")) == (0, 0)


# ── 아이디어 통화 (이슈 #20896) ──────────────────────────────────────────────

def _idea(conn, *lines, why="user", who=None, close=True):
    """`lines` 는 (누가, 글, {heard·way·exact})."""
    cid = calllog.open_call(conn, calllog.IDEA, who, "폰")
    for who_, text, *cells in lines:
        lid = calllog.add_line(conn, cid, who_, text)
        if cells:
            calllog.set_line(conn, lid, **cells[0])
    if close:
        calllog.close_call(conn, cid, why)
    return cid


def _said(call):
    return [(ln["who"], ln["text"]) for ln in call["lines"]]


def test_idea_rows_come_oldest_first_and_only_when_over(conn):
    first = _idea(conn, ("me", "하나"), ("call", "둘"), who=3)
    _idea(conn, ("me", "도는 중"), close=False)
    second = _idea(conn, ("me", "셋"), why="idle")
    _call(conn, _issue(conn), ("me", "이슈 통화"))
    got = calllog.idea_rows(conn)
    assert [c["id"] for c in got] == [first, second]
    assert set(got[0]) == {"id", "started", "ended", "why", "device", "who", "seed", "lines"}
    assert (got[0]["why"], got[0]["device"], got[0]["who"], got[1]["why"]) == ("user", "폰", 3, "idle")
    assert got[0]["started"] and got[0]["ended"]
    assert _said(got[0]) == [("me", "하나"), ("call", "둘")]


def test_idea_rows_keep_a_cut_answer_up_to_what_was_heard(conn):
    _idea(conn, ("me", "묻기"), ("call", "다 들은 대답"), ("call", "끊긴 대답이다", {"heard": 3}), ("call", "못 들은 대답", {"heard": 0}))
    (got,) = calllog.idea_rows(conn)
    assert _said(got) == [("me", "묻기"), ("call", "다 들은 대답"), ("call", "끊긴 …")]


def test_idea_rows_use_the_exact_text_of_each_turn_without_losing_the_others(conn):
    _idea(conn, ("me", "회의 록을", {}), ("me", "더 빨리", {"exact": "회의록을 더 빨리", "way": "answer"}),       # 한 차례 두 줄
          ("me", "외근 전에", {"exact": "외근 가기 전에", "way": "answer"}),                                  # 통화 쪽이 잠자코 있던 다음 차례
          ("call", "못 들은 대답", {"heard": 0}),
          ("me", "받아", {}), ("me", "쓴 글", {"way": "answer"}))
    (got,) = calllog.idea_rows(conn)
    assert _said(got) == [("me", "회의록을 더 빨리"), ("me", "외근 가기 전에"), ("me", "받아 쓴 글")]


def test_idea_rows_join_a_turn_across_an_unheard_answer_and_after_its_exact_text(conn):
    _idea(conn, ("me", "처음 말"), ("call", "못 들은 대답", {"heard": 0}), ("me", "이어 말", {"exact": "처음 말 이어 말", "way": "answer"}),
          ("me", " ", {}))
    (got,) = calllog.idea_rows(conn)
    assert _said(got) == [("me", "처음 말 이어 말")]


def test_drop_idea_takes_the_call_and_its_lines_only(conn):
    iid = _issue(conn)
    talk, _ = _call(conn, iid, ("me", "이슈 통화"))
    cid = _idea(conn, ("me", "아이디어"), ("call", "네"))
    assert calllog.drop_idea(conn, talk) is False
    assert (_count(conn, "issue_call"), _count(conn, "issue_call_line")) == (2, 3)
    assert calllog.drop_idea(conn, cid) is True
    assert (_count(conn, "issue_call"), _count(conn, "issue_call_line")) == (1, 1)
    assert calllog.drop_idea(conn, cid) is False and calllog.idea_rows(conn) == []


def test_idea_calls_never_mix_into_an_issue(conn):
    iid = _issue(conn)
    _idea(conn, ("me", "아이디어 말"))
    assert calllog.calls(conn, iid) == []
    assert calllog.stamp(conn, iid) == (0, 0, "")
    assert calllog.carry(conn, iid, "m1") == [] and calllog.carried(conn, "m1") == []


def test_a_silent_turn_splits_the_words_around_it(conn):
    """통화 쪽이 잠자코 있으면 두 차례가 붙어 선다. 앞 차례의 끝을 적어야 뒤의 다시 들은 글이 앞말을 안 지운다."""
    cid = calllog.open_call(conn, calllog.IDEA, "", "폰")
    one, _two = calllog.add_line(conn, cid, "me", "첫 말"), calllog.add_line(conn, cid, "me", "둘째 말")
    calllog.set_line(conn, one, way="quiet")
    calllog.set_line(conn, _two, way="quiet", exact="둘째 말입니다")
    calllog.close_call(conn, cid, "user")
    (got,) = calllog.idea_rows(conn)
    assert [ln["text"] for ln in got["lines"]] == ["첫 말", "둘째 말입니다"]


def test_a_call_cut_by_a_restart_ends_at_its_last_words(conn, monkeypatch):
    """밤새 꺼져 있던 시간을 통화 길이로 세지 않는다."""
    now = ["2027-01-01T22:00:00"]
    monkeypatch.setattr(tracker, "_now", lambda: now[0])
    cid = calllog.open_call(conn, calllog.IDEA, "", "폰")
    for now[0] in ("2027-01-01T22:00:05", "2027-01-01T22:03:00"):
        calllog.add_line(conn, cid, "me", "말")
    now[0] = "2027-01-02T08:00:00"
    calllog.sweep(conn)
    (got,) = calllog.idea_rows(conn)
    assert (got["started"], got["ended"]) == ("2027-01-01T22:00:00", "2027-01-01T22:03:00")


def test_what_the_call_goes_on_from_rides_to_the_move(conn):
    """이어 가는 통화가 무엇에서 왔나는 표에 적는다 — 관제소가 꺼져도 옮길 때 `from` 이 남는다. 다시 적어도, 빈 통화로 지워져 다시 열어도 같다."""
    ref, line = "u-20270101-120000-ab-0123456789", {"who": "me", "text": "이어서", "heard": None, "way": "", "exact": ""}
    cid = calllog.open_call(conn, calllog.IDEA, None, "폰", seed=ref)
    calllog.add_line(conn, cid, "me", "말")
    assert calllog.rewrite(conn, cid, None, "폰", "2027-01-01T10:00:00", [line])[0] == cid
    gone, _ids = calllog.rewrite(conn, 0, None, "폰", "2027-01-01T11:00:00", [line], seed="a" * 32)
    plain = _idea(conn, ("me", "그냥"))
    for c in (cid, gone):
        calllog.close_call(conn, c, "user")
    assert {r["id"]: r["seed"] for r in calllog.idea_rows(conn)} == {cid: ref, gone: "a" * 32, plain: ""}


def test_an_old_table_gets_the_seed_column(tmp_path):
    old = tracker.sqlite3.connect(tmp_path / "old.db")
    old.executescript("CREATE TABLE issue_call (id INTEGER PRIMARY KEY AUTOINCREMENT, issue_id INTEGER NOT NULL, who INTEGER, device TEXT NOT NULL DEFAULT '',"
                      " started TEXT NOT NULL, ended TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL);"
                      "INSERT INTO issue_call(issue_id, started, ended, updated) VALUES(0, '2027-01-01T10:00:00', '2027-01-01T10:01:00', '');")
    old.close()
    conn = tracker.connect(str(tmp_path / "old.db"))
    assert [r["seed"] for r in calllog.idea_rows(conn)] == [""]
    conn.close()


def test_sweep_leaves_an_open_idea_call_ready_to_move(conn):
    cid = _idea(conn, ("me", "꺼지기 전 말"), close=False)
    assert calllog.idea_rows(conn) == []
    assert calllog.sweep(conn) == 1
    (got,) = calllog.idea_rows(conn)
    assert (got["id"], got["why"], _said(got)) == (cid, "restart", [("me", "꺼지기 전 말")])


# ── 설정 ─────────────────────────────────────────────────────────────

_VOICES = tuple(f"{sex}{n}" for sex in "FM" for n in range(1, 6))
SETTINGS = {"call.model": ("opus", ("haiku", "sonnet", "opus")), "call.talk": ("normal", ("short", "normal", "long")),
            "call.voice": ("M3", _VOICES),
            "call.pause": ("0.9", ("0.6", "0.9", "1.6")),
            "call.barge": ("voice", ("voice", "tap")),
            "call.result": ("say", ("say", "text")),
            "call.idle": ("5", ("3", "5", "10")),
            "call.miss": ("sound", ("sound", "text")),
            "call.again": ("on", ("on", "off")),
            "call.wait": ("tone", ("tone", "quiet")), "call.mute_tone": ("8", ("8", "30", "off")),
            "call.hold_tone": ("drop", ("drop", "ring", "tick", "song", "off")), "call.hold_say": ("often", ("often", "rare", "off"))}


def test_call_settings_factory_and_choices(conn):
    for key, (factory, choices) in SETTINGS.items():
        spec = defaults.spec(key)
        assert (spec.group, spec.kind, spec.scope) == ("voice", "select", "person"), key
        assert tuple(v for v, _label in spec.options) == choices, key
        assert spec.default == factory, key
        assert defaults.get(conn, key) == factory, key
        assert defaults.coerce(key, "없는 값") == factory, key
        assert key in people.PERSON_KEYS, key


def test_call_settings_text_never_names_the_session():
    """사람이 아르고에게 시킨 것이다 — 통화 설정의 글에 「세션」이 없다."""
    for key in (*SETTINGS, "call.name"):
        spec = defaults.spec(key)
        assert "세션" not in " ".join((spec.label, spec.help, *(label for _v, label in spec.options))), key


def test_the_name_is_short_free_text_and_may_be_empty(conn):
    spec = defaults.spec("call.name")
    assert (spec.group, spec.kind, spec.scope, spec.default) == ("voice", "text", "person", "아르고") and "call.name" in people.PERSON_KEYS
    assert defaults.accepts("call.name", "") and defaults.accepts("call.name", "가" * 12)
    assert not defaults.accepts("call.name", "가" * 13) and not defaults.accepts("call.name", "가\n나") and not defaults.accepts("call.name", "가\t나")
    assert calllog.settings(conn, None)["call.name"] == "아르고"
    people.pref_set(conn, "call.name", None, "  별   이 ")
    assert calllog.settings(conn, None)["call.name"] == "별 이"
    people.pref_set(conn, "call.name", None, "  ")
    assert calllog.settings(conn, None)["call.name"] == "", "비우면 이름이 없다 — 공장값으로 돌아가지 않는다"


def test_settings_reader_gives_the_person_values(conn):
    people.pref_set(conn, "call.pause", None, "1.6")
    got = calllog.settings(conn, None)
    assert set(got) == {*SETTINGS, "call.name", "talk.voice_rate", "talk.hold_s"}
    assert (got["call.pause"], got["call.idle"], got["talk.voice_rate"]) == ("1.6", "5", "1.0")


def test_a_stored_hum_reads_as_the_waiting_sound(conn):
    people.pref_set(conn, "call.wait", None, "hum")
    assert calllog.settings(conn, None)["call.wait"] == "tone" == calllog.idea_settings(conn, None)["call.wait"]


# 아이디어 통화의 칸(이슈 #20896 시안 5.4) — 공장값과 저장하는 값
IDEA_SETTINGS = {"idea.talk": ("normal", ("less", "normal", "more")),
                 "idea.wait": ("2.5", ("1.5", "2.5", "4")),
                 "idea.long": ("wait", ("wait", "nudge")),
                 "idea.cue": ("every", ("every", "once", "off")),
                 "idea.model": ("opus", ("sonnet", "opus")),
                 "idea.find": ("code", ("code", "issues", "off")),
                 "idea.end": ("tidy", ("tidy", "keep"))}


def test_idea_call_settings_factory_and_choices(conn):
    for key, (factory, choices) in IDEA_SETTINGS.items():
        spec = defaults.spec(key)
        assert (spec.group, spec.kind, spec.scope) == ("voice", "select", "person"), key
        assert tuple(v for v, _label in spec.options) == choices, key
        assert spec.default == factory, key
        assert defaults.get(conn, key) == factory, key
        assert defaults.coerce(key, "없는 값") == factory, key
        assert key in people.PERSON_KEYS, key


def test_idea_call_reads_its_own_keys_and_the_shared_ones(conn):
    people.pref_set(conn, "idea.talk", None, "less")
    people.pref_set(conn, "call.name", None, "  별   이 ")
    got = calllog.idea_settings(conn, None)
    assert set(got) == {*IDEA_SETTINGS, "call.voice", "call.barge", "call.idle", "call.name", "call.again", "call.miss", "call.wait", "call.hold_tone", "call.mute_tone", "talk.voice_rate"}
    assert (got["idea.talk"], got["idea.wait"], got["call.name"]) == ("less", "2.5", "별 이")
