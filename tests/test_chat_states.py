"""보낸 글 상태 `hold`(넘기기 전에 관제소가 몇 초 들고 있는 글, 이슈 #20705)와 글끼리의 관계 칸 `fate`·`fate_row`."""
import pathlib
import re

import pytest

import chatsched
import console
import donefacts
import helpers
import myreq
import notify
import plainlist
import sessionacts
import sessionchat
import sessionchat_data as sd
import talkflow
import talklist
import talkview
import tracker
import transcript

ROOT = pathlib.Path(__file__).resolve().parents[1]
DUE = "2026-12-24T10:00:05"
# 보내기 전 상태를 글자로 나란히 적은 꼴(임시저장·예약, 또는 그 둘이나 `hold` 옆의 `stt`) — 따옴표·띄어쓰기·차례를 가리지 않는다
PAIR = re.compile(r"""(["'])kept\1\s*,\s*(["'])sched\2|(["'])sched\3\s*,\s*(["'])kept\4"""
                  r"""|(["'])(?:kept|sched|hold)\5\s*,\s*(["'])stt\6|(["'])stt\7\s*,\s*(["'])(?:kept|sched|hold)\8""")
# 못 받아쓴 음성(이슈 #20346)을 빼는 절도 `tracker.CHAT_NOT_PRE` 하나다
VOICE_FAIL = re.compile(r"voice_dur\s*>\s*0\s+AND\s+text\s*=\s*''")
ALLOWED = re.compile(r"^(CHAT_\w+ = |--)")          # `tracker.py` 의 상수 정의 줄과 SQL 주석 줄


def _hold(conn, iid, mid="c000000a1", sid=sd.SID, text="들고 있는 글은 열 글자를 넘긴다", **kw):
    return tracker.add_session_chat(conn, iid, sid, mid, "socket", text, [], state="hold", due=DUE, **kw)


def test_state_constants():
    assert tracker.CHAT_PRE_STATES == ("kept", "sched", "hold", "stt")
    assert tracker.CHAT_DRAFT_STATES == ("kept", "sched")
    for sql, states, neg in ((tracker.CHAT_PRE, tracker.CHAT_PRE_STATES, False),
                             (tracker.CHAT_NOT_PRE, tracker.CHAT_PRE_STATES, True),
                             (tracker.CHAT_DRAFT, tracker.CHAT_DRAFT_STATES, False)):
        inside = ",".join(f"'{s}'" for s in states)
        want = f"state {'NOT IN' if neg else 'IN'} ({inside})"
        assert sql == (f"({want} AND NOT (state='failed' AND voice_dur>0 AND text=''))" if neg else want)


def test_pair_pattern_catches_every_spelling():
    for s in ("('kept','sched')", '("kept", "sched")', "('sched' ,\n  'kept')", "('failed','kept',  'sched','hold')",
              "('sched','stt')", "('hold', 'stt')", '("stt","kept")'):
        assert PAIR.search(s), s
    for s in ('{"sched": 0, "kept": 1}', "('sched','held','after')", '("kept",)', "('held','after','stt')", '("stt", "failed")'):
        assert not PAIR.search(s), s


def test_no_literal_states():
    """상태들을 글자로 다시 적으면 `hold`·`stt` 를 빠뜨린다 — `tracker.py` 의 상수를 읽는다. 시험과 `specs/` 의 시안 재료는 밖이다."""
    found = []
    for path in helpers.tree_py(ROOT):
        rel = path.relative_to(ROOT)
        if "tests" in rel.parts or rel.parts[0] == "specs":
            continue
        src = path.read_text(encoding="utf-8")
        lines = src.split("\n")
        for m in PAIR.finditer(src):
            no = src.count("\n", 0, m.start())
            if rel.as_posix() == "tracker.py" and ALLOWED.match(lines[no]):
                continue
            found.append(f"{rel}:{no + 1}: {lines[no].strip()}")
        found += [f"{rel}: {m.group(0)}" for m in VOICE_FAIL.finditer(src) if rel.as_posix() != "tracker.py"]
    assert not found, "\n".join(found)


def test_hold_is_not_sent(conn):
    """보낸 글을 읽는 곳(`session_chats`·`talk_chats`·흐름·`_chat_row`)에 `hold` 행이 안 나온다. `talkmine`·`widefind`·
    `screensend._chats` 같은 나머지는 `test_chatsched_readers` 의 `_pair` 가 함께 잰다."""
    iid = sd.issue_with_session(conn)
    sent = tracker.add_session_chat(conn, iid, sd.SID, "c000000a0", "socket", "간 글", [])
    cid = _hold(conn, iid)
    assert [r["id"] for r in tracker.session_chats(conn, iid, sd.SID)] == [sent]
    assert [r["id"] for r in tracker.session_chats(conn, iid, sd.SID, limit=5)] == [sent]
    assert [r["id"] for r in tracker.talk_chats(conn, iid)] == [sent]
    assert sessionacts._chat_row(conn, iid, sd.SID, "c000000a1") is None
    flow = talkflow.build(conn, iid)
    assert "들고 있는 글" in repr(flow["items"])               # 흐름은 취소 단추와 함께 그린다 — 보내기 전 자리에는 안 둔다
    assert cid not in [c["id"] for c in flow["pre"] + flow["parked"]]


def test_hold_is_not_a_draft(conn):
    """임시저장·예약 화면의 셈·목록·조작은 `hold` 행을 보지 않는다."""
    iid = sd.issue_with_session(conn)
    cid = _hold(conn, iid)
    assert myreq.unsent(conn) == []
    assert tracker.pre_count(conn, iid) == 0 and tracker.pre_chats(conn, iid) == []
    assert tracker.set_session_chat_pre(conn, cid, iid, state="kept", due="", reason="", only_from="hold",
                                        only_due=DUE) == 0
    assert tracker.delete_pre_chat(conn, iid, cid) == 0
    for op in ("keep/delete", "keep/take", "keep/when", "keep/send"):
        code, obj = chatsched.act(conn, iid, op, {"id": [str(cid)], "due": [""]}, agents=sd.live(), agents_err="",
                                  agents_all=lambda: ([], ""), registry=[], resume=None, now=sd.NOW)
        assert (code, obj["late"]) == (409, "hold"), op
    assert tracker.session_chat_row(conn, iid, cid)["state"] == "hold"


def test_claim_takes_hold_once_and_can_undo(conn):
    iid = sd.issue_with_session(conn)
    cid = _hold(conn, iid, reason="after")
    row = tracker.session_chat_row(conn, iid, cid)
    kw = dict(state="sent", mode="socket", sid=sd.SID, via="", only_from="hold", only_due=DUE)
    assert tracker.claim_session_chat(conn, cid, **kw) == 1
    assert tracker.claim_session_chat(conn, cid, **kw) == 0
    assert tracker.unclaim_session_chat(conn, cid, row, only_from="sent") == 1
    back = tracker.session_chat_row(conn, iid, cid)
    assert (back["state"], back["reason"], back["due"]) == ("hold", "after", DUE)


def test_hold_chats_in_issue_then_id_order(conn):
    a, b = sd.issue_with_session(conn), tracker.create(conn, "다른 이슈", size="M")
    later = _hold(conn, b, mid="c000000b1")
    first = _hold(conn, a, mid="c000000b2")
    second = _hold(conn, a, mid="c000000b3")
    tracker.add_session_chat(conn, a, sd.SID, "c000000b4", "socket", "간 글", [])
    tracker.add_session_chat(conn, a, sd.SID, "c000000b5", "socket", "둔 글", [], state="kept")
    assert [r["id"] for r in tracker.hold_chats(conn)] == [first, second, later]
    assert [r["id"] for r in tracker.hold_chats(conn, b)] == [later]
    assert isinstance(tracker.hold_chats(conn)[0], dict)


def test_set_fate_writes_the_row_and_leaves_the_delivery_time(conn, monkeypatch):
    iid = sd.issue_with_session(conn)
    cid = tracker.add_session_chat(conn, iid, sd.SID, "c000000c1", "socket", "간 글", [])
    row = tracker.session_chat_row(conn, iid, cid)
    assert (row["fate"], row["fate_row"]) == ("", None)
    sent_at = row["updated"]
    monkeypatch.setattr(tracker, "_now", lambda: "2099-12-24T10:00:09")
    assert tracker.set_session_chat_fate(conn, cid, "swap", 7) == 1
    row = tracker.session_chat_row(conn, iid, cid)
    # `updated` 는 전달 시각으로 읽힌다(알림의 답 갈래, 조수의 새 말, 작업 중 꼬리 글, 받은 시각) — 관계만 적을 때는 그대로다
    assert (row["fate"], row["fate_row"], row["updated"], row["state"]) == ("swap", 7, sent_at, "sent")
    assert tracker.set_session_chat_fate(conn, cid, "stop") == 1
    assert tracker.session_chat_row(conn, iid, cid)["fate_row"] is None
    assert tracker.set_session_chat_fate(conn, cid + 100, "stop") == 0


def test_flow_stamp_sees_hold_and_fate_in_the_same_second(conn, monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-24T10:00:00")
    iid = sd.issue_with_session(conn)

    def stamp():
        return talkview.flow_stamp(conn, iid, sid="", frm="", before="", session="", registry=[], agents=None, memo={})
    seen = [stamp()]
    cid = _hold(conn, iid)
    seen.append(stamp())
    conn.execute("UPDATE issue_session_chat SET due='2026-12-24T10:00:08' WHERE id=?", (cid,))
    conn.commit()
    seen.append(stamp())
    for fate, row in (("swap", None), ("swap", 3), ("move", 3)):
        tracker.set_session_chat_fate(conn, cid, fate, row)
        seen.append(stamp())
    assert len(set(seen)) == len(seen), seen


def test_session_state_stamp_sees_hold(conn):
    iid = sd.issue_with_session(conn)

    def stamp():
        return sessionchat.fragment_stamp(conn, iid, sd.SID, path=None, reg=[], sids=[sd.SID])
    a = stamp()
    _hold(conn, iid)
    assert stamp() != a                     # 들고 있는 글의 말풍선이 서야 한다(`links_stamp`)


def _columns():
    c = tracker.connect()
    try:
        return [tuple(r)[1:5] for r in c.execute("PRAGMA table_info(issue_session_chat)")]
    finally:
        c.close()


def test_columns_same_order():
    """새 DB 와, 덧붙인 칸이 하나도 없던 옛 DB 를 올린 것의 칸 차례·꼴이 같다."""
    fresh = _columns()
    added = [name for name, _ddl in tracker._MIGRATE_COLS["issue_session_chat"]]
    assert added[-2:] == ["fate", "fate_row"]
    c = tracker.connect()
    c.execute("DROP INDEX idx_session_chat_once")
    for name in reversed(added):
        c.execute(f"ALTER TABLE issue_session_chat DROP COLUMN {name}")
    c.commit()
    c.close()
    assert _columns() == fresh


def test_fate_keeps_the_reply_alert_and_redraws_the_detail(conn, monkeypatch):
    iid = sd.issue_with_session(conn)
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-24T10:00:00")
    cid = tracker.add_session_chat(conn, iid, sd.SID, "c000000c2", "socket", "간 글", [])
    assert notify.is_reply(conn, iid, "2026-12-24T10:00:30")
    before = console._pb_own(iid)
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-24T10:05:00")
    tracker.set_session_chat_fate(conn, cid, "stop")
    assert notify.is_reply(conn, iid, "2026-12-24T10:00:30")
    assert before is not None and console._pb_own(iid) != before          # 같은 수, 같은 시각이어도 상세를 다시 짓는다


# ── 취소한 글은 「내 글」이 아니다 ────────────────────────────────────────────────────

def _last_mine(conn, iid):
    """대화 목록 셋이 읽는 마지막 내 글 — 이슈 목록·대화창 목록·끝난 일 줄."""
    return (talklist._latest(conn)[1][iid][1], plainlist._my_last(conn)[iid][1], donefacts.facts(conn, [iid])[iid]["mine"])


def _two(conn, **kw):
    iid = sd.issue_with_session(conn)
    conn.execute("INSERT INTO plain_chat(issue_id, created) VALUES(?, ?)", (iid, "2026-12-24T09:00:00"))
    first = tracker.add_session_chat(conn, iid, sd.SID, "c000000b1", "socket", "먼저 보낸 글", [])
    second = tracker.add_session_chat(conn, iid, sd.SID, "c000000b2", "socket", "뒤에 보낸 글", [], **kw)
    assert _last_mine(conn, iid) == ("뒤에 보낸 글",) * 3
    return iid, first, second


@pytest.mark.parametrize("why, fate", [("", ""), ("", "move"), ("killed", "")])
def test_withdrawn_message_is_not_my_last_one(conn, why, fate):
    """취소한 글, 다른 대화로 옮긴 글, 세션을 끄며 거둔 글."""
    iid, _first, second = _two(conn, state="held")
    reason = transcript.WHY_KILLED if why else ""
    assert tracker.set_session_chat_state(conn, second, "withdrawn", reason=reason, only_from="held") == 1
    tracker.set_session_chat_fate(conn, second, fate)
    assert _last_mine(conn, iid) == ("먼저 보낸 글",) * 3


@pytest.mark.parametrize("fate", ["stop", "drop"])
def test_stopped_or_dropped_message_is_still_mine(conn, fate):
    """세션에 간 글은 멈췄거나 빼라고 보냈어도 내가 쓴 글이다."""
    iid, _first, second = _two(conn)
    tracker.set_session_chat_fate(conn, second, fate)
    assert _last_mine(conn, iid) == ("뒤에 보낸 글",) * 3
