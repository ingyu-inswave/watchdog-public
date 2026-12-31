"""통화 기록 두 표와 통화 설정 여섯 칸(이슈 #20871)."""
import os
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


# ── 설정 여덟 칸 ─────────────────────────────────────────────────────────────

_VOICES = tuple(f"{sex}{n}" for sex in "FM" for n in range(1, 6))
SETTINGS = {"call.model": ("haiku", ("haiku", "sonnet")),
            "call.voice": ("F1", _VOICES),
            "call.pause": ("0.9", ("0.6", "0.9", "1.6")),
            "call.barge": ("voice", ("voice", "tap")),
            "call.result": ("say", ("say", "text")),
            "call.idle": ("5", ("3", "5", "10")),
            "call.miss": ("sound", ("sound", "text"))}


def test_call_settings_factory_and_choices(conn):
    for key, (factory, choices) in SETTINGS.items():
        spec = defaults.spec(key)
        assert (spec.group, spec.kind, spec.scope) == ("voice", "select", "person"), key
        assert tuple(v for v, _label in spec.options) == choices, key
        assert spec.default == factory, key
        assert defaults.get(conn, key) == factory, key
        assert defaults.coerce(key, "없는 값") == factory, key
        assert key in people.PERSON_KEYS, key


def test_the_name_is_short_free_text_and_may_be_empty(conn):
    spec = defaults.spec("call.name")
    assert (spec.group, spec.kind, spec.scope, spec.default) == ("voice", "text", "person", "보미") and "call.name" in people.PERSON_KEYS
    assert defaults.accepts("call.name", "") and defaults.accepts("call.name", "가" * 12)
    assert not defaults.accepts("call.name", "가" * 13) and not defaults.accepts("call.name", "가\n나") and not defaults.accepts("call.name", "가\t나")
    assert calllog.settings(conn, None)["call.name"] == "보미"
    people.pref_set(conn, "call.name", None, "  별   이 ")
    assert calllog.settings(conn, None)["call.name"] == "별 이"
    people.pref_set(conn, "call.name", None, "  ")
    assert calllog.settings(conn, None)["call.name"] == "", "비우면 이름이 없다 — 공장값으로 돌아가지 않는다"


def test_settings_reader_gives_the_person_values(conn):
    people.pref_set(conn, "call.pause", None, "1.6")
    got = calllog.settings(conn, None)
    assert set(got) == {*SETTINGS, "call.name", "talk.voice_rate", "talk.hold_s"}
    assert (got["call.pause"], got["call.idle"], got["talk.voice_rate"]) == ("1.6", "5", "1.0")
