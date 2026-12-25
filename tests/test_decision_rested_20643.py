"""이슈 #20643 — 쉬어 내려간 API 세션에 온 사람 답은 그 세션을 이어 띄우며 들어간다.

API 구동기의 세션은 쉬면 프로세스가 내려간다. 산 세션만 찾던 답 길은 그 세션을 못 봐 답이 아무 데도 안 갔다. 여기서 재는 것은 셋이다.
누가 쉰 세션인가(`batch._rested_session`), 지거나 모를 때 무엇을 남기나, 콘솔이 뒤에서 전하는 도중 끊기면 알리나(`batch.aside_sweep`).

양 상태: 사람이 세웠거나 일하다 끊겼거나 다른 곳으로 간 세션은 깨우지 않는다. 머지 착지와 날짜 깨우기도 이 세션을 깨우지 않는다.
"""
import contextlib
import json
import os
import signal
import sqlite3
import threading
import time

import pytest

import batch
import console
import coord
import dispatch
import driver
import farwait
import helpers
import issues
import notify
import peersock
import repos
import secretary_ledger
import sessguard
import sessionchat
import tracker

TAG = "wait:decision"
SHA = "abc1234def5678"


@pytest.fixture()
def conn():
    with contextlib.closing(tracker.connect()) as c:
        yield c


@pytest.fixture(autouse=True)
def _claude_untouched(monkeypatch):
    """이어 띄우기는 진짜 길(`dispatch.resume_claude` → 구동기)을 지나고, Claude 의 소켓에 닿으면 진다."""
    monkeypatch.setattr(dispatch, "resume_claude", helpers._REAL_RESUME_CLAUDE)

    def boom(*a, **k):
        raise AssertionError(f"Claude 몫에 닿았다: {a}")
    monkeypatch.setattr(peersock, "post", boom)
    monkeypatch.setattr(batch, "_ASIDE", {})


@pytest.fixture()
def fake(monkeypatch, tmp_path):
    return helpers.fake_driver(monkeypatch, tmp_path)


@pytest.fixture(autouse=True)
def notes(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: got.append(title) or True)
    return got


@pytest.fixture(autouse=True)
def launches(monkeypatch):
    got = []
    monkeypatch.setattr(issues, "_auto_launch", lambda c, iid, last, **kw: got.append(iid) or "launched · stub1234 (재개)")
    return got


def _core():
    import fakedrv_core
    return fakedrv_core


def _poke(sid, **cells):
    """세션 파일의 칸을 바꾼다."""
    core = _core()
    with core._locked():
        s = core._read(sid)
        s.update(cells)
        core._write(s)


def _heard(sid):
    """그 세션이 받은 사람 글 — 처음 띄운 글은 뺀다."""
    with open(_core()._file(sid, ".jsonl"), encoding="utf-8") as f:
        rows = [json.loads(x) for x in f]
    return [r["message"]["content"] for r in rows if r["type"] == "user"][1:]


def _session(fake, *, rest=True, **kw):
    got = fake.start("처음 글", "i1x1", cwd="/tmp", **kw)
    assert got.rc == 0, got.out
    sid = next(r["sid"] for r in fake.live(ended=True) if r["bg"] == got.id8)
    if rest:
        assert fake.rest(got.id8)[0]
    return sid


def _issue(conn, sid, *, tags="", n=1, opts=True):
    """이슈와 그 회차(발사분이 있는 것, 또는 붙이기만 한 것), 열린 결정 n 건 → (이슈, 결정 번호들)."""
    iid = tracker.create(conn, "답 넣기 대상", state="open", tags=tags, size="M")
    if opts:
        tracker.add_session(conn, iid, "i1x1", claude_sid=sid, bg_id=sid[:8], skip_perms=1, notify=1)
    else:
        tracker.attach_session(conn, iid, sid[:8], {"name": "붙인 것", "sid": sid}, origin="attach")
    return iid, [tracker.add_decision(conn, iid, title=f"결정 {k}", body="본문", options=["가", "나"]) for k in range(n)]


def _answer(conn, iid, did, **kw):
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    return batch.resume_on_decision(conn, iid, by="user", source="answer", **kw)


def _logs(conn, iid):
    """옛것부터."""
    return [r["text"] for r in tracker.logs(conn, iid)][::-1]


def _tagged(conn, iid, tag=TAG):
    return tag in (tracker.get(conn, iid)["tags"] or "").split(",")


def _broken_resume(monkeypatch, fake, how):
    def lose(*a):
        if how == "unsure":
            raise driver.Unsure("답이 안 왔다")
        if how == "boom":
            raise RuntimeError("구동기가 부서졌다")
        return driver.Resumed(False, "상자가 안 뜬다", "", "")
    monkeypatch.setattr(fake, "resume", lose)


# ── 답이 들어간다 ─────────────────────────────────────────────────────────

def _recheck(conn, monkeypatch, iid):
    tracker.recheck_set(conn, iid, "2099-01-01", tracker.today_str(), "")


def _archive(conn, monkeypatch, iid):
    conn.execute("UPDATE issue SET archived_until='2099-01-01' WHERE id=?", (iid,))
    conn.commit()


def _kept_card(conn, monkeypatch, iid):
    """저장소 카드에 「현 상태 유지」로 답해 멈춘 이슈의 다른 결정."""
    monkeypatch.setattr(repos, "keep_stop", lambda *a, **k: None)
    monkeypatch.setattr(repos, "kept_card", lambda c, i: {"seq": 1})
    monkeypatch.setattr(repos, "last_answer", lambda c, i, kept: False)


# 이름: (표식, 결정 수, 발사분, 꾸미기, 상태, 뒤에 남는 표식, 알림 수, 전달 줄 끝)
ROADS = {
    "표식 없음": ("", 1, True, None, "delivered", False, 0, "표식이 없어"),
    "표식 있음": (TAG, 1, True, None, "delivered", False, 1, "산 세션이 있어"),
    "남은 결정": (TAG, 2, True, None, "waiting", True, 0, "남은 결정 1건"),
    "발사분 없음": (TAG, 1, False, None, "delivered", False, 1, "발사분이 없어"),
    "다시 챙길 날": (TAG, 1, True, _recheck, "delivered", False, 0, "다시 챙길 날"),
    "보관": (TAG, 1, True, _archive, "delivered", False, 0, "보관 중"),
    "저장소 안 고름": (TAG, 1, True, _kept_card, "delivered", False, 0, "저장소를 안 골라"),
}


@pytest.mark.parametrize("road", ROADS)
def test_answer_wakes_the_rested_session(conn, fake, launches, notes, monkeypatch, road):
    tags, n, opts, dress, want, tagged, told, tail = ROADS[road]
    sid = _session(fake)
    iid, dids = _issue(conn, sid, tags=tags, n=n, opts=opts)
    if dress:
        dress(conn, monkeypatch, iid)
    assert _answer(conn, iid, dids[0])[0] == want
    [text] = _heard(sid)
    assert f"{iid}.1 결정 0 → 1) 가" in text and f"(남은 결정 {n - 1}건)" in text and "{wd_bin}" not in text
    assert [r["sid"] for r in fake.live()] == [sid] and launches == []
    assert (_tagged(conn, iid), len(notes)) == (tagged, told)
    logs = "\n".join(_logs(conn, iid))
    assert f"답을 쉬어 내려간 세션 {sid[:8]} 을 이어 띄워 전달했다 — " in logs and tail in logs


# 이어 띄우기에 졌을 때: (표식, 발사분, 상태, 발사하나, 알림 제목 머리)
LOSSES = {
    "표식 없음": ("", True, None, "undelivered", False, "답을 못 전함"),
    "표식 있음": (TAG, True, None, "launched", True, "결정"),
    "발사분 없음": (TAG, False, None, "no-opts", False, "결정"),
    "다시 챙길 날": (TAG, True, _recheck, "skipped", False, "답을 못 전함"),
    "보관": (TAG, True, _archive, "skipped", False, "답을 못 전함"),
    "저장소 안 고름": (TAG, True, _kept_card, "skipped", False, "답을 못 전함"),
}


@pytest.mark.parametrize("how", ["refused", "boom"])
@pytest.mark.parametrize("road", LOSSES)
def test_lost_resume_is_told_once(conn, fake, launches, notes, monkeypatch, road, how):
    """못 이으면 새 세션이 뜨거나, 안 뜨는 자리면 사람이 안다. 어느 쪽이든 까닭이 로그에 남고 알림은 한 통이다."""
    tags, opts, dress, want, launched, title = LOSSES[road]
    sid = _session(fake)
    iid, [did] = _issue(conn, sid, tags=tags, opts=opts)
    if dress:
        dress(conn, monkeypatch, iid)
    _broken_resume(monkeypatch, fake, how)
    assert _answer(conn, iid, did)[0] == want
    why = "상자가 안 뜬다" if how == "refused" else "구동기가 부서졌다"
    assert [t for t in _logs(conn, iid) if f"세션 {sid[:8]} 을 이어 띄우지 못해 답을 못 전했다" in t and why in t]
    assert launches == ([iid] if launched else [])
    assert len(notes) == 1 and notes[0].startswith(title), notes


@pytest.mark.parametrize("tags,opts", [("", True), (TAG, True), (TAG, False)])
def test_unsure_resume_is_neither_resent_nor_replaced(conn, fake, launches, notes, monkeypatch, tags, opts):
    """들어갔는지 모르면 다시 보내지도 새로 띄우지도 않는다 — 사람이 대화를 보고 정한다."""
    sid = _session(fake)
    iid, [did] = _issue(conn, sid, tags=tags, opts=opts)
    _broken_resume(monkeypatch, fake, "unsure")
    st, line = _answer(conn, iid, did)
    assert st == "held" and batch.UNSURE_NOTE in line
    assert launches == [] and [t.split(":")[0] for t in notes] == ["들어갔는지 모름"]


def test_guard_of_the_chat_also_stops_the_resume(conn, fake, notes, monkeypatch):
    """대화 면의 깨우기를 막는 까닭(인계 중 같은 것)은 이 길도 막는다."""
    sid = _session(fake)
    iid, [did] = _issue(conn, sid)
    monkeypatch.setattr(coord, "check_wake", lambda c, bg, *, resume: "인계 중이다")
    st, line = _answer(conn, iid, did)
    assert st == "undelivered" and "인계 중이다" in line and _heard(sid) == [] and len(notes) == 1


def test_secretary_is_launched_when_its_rested_session_is_lost(conn, fake, launches, monkeypatch):
    """조수는 남은 결정이 있어도 답 하나에 뜬다. 못 이은 세션은 산 세션이 아니다 — 「산 세션이 있어」로 서면 아무도 답을 안 읽는다."""
    sid = _session(fake)
    iid, dids = _issue(conn, sid, tags=f"{TAG},{secretary_ledger.TAG}", n=2)
    _broken_resume(monkeypatch, fake, "refused")
    assert _answer(conn, iid, dids[0])[0] == "launched" and launches == [iid]


# ── 깨우지 않는다 ─────────────────────────────────────────────────────────

def _stopped(w, sid, iid):
    w.fake.stop(sid[:8])


def _cut(w, sid, iid):
    s = _core().session(sid)
    assert _core()._kill(s["pid"], s["proc_start"])


def _newer_round(w, sid, iid):
    tracker.add_session(w.conn, iid, "i1x2", claude_sid=driver.new_sid(), bg_id="c1aude00")


def _moved(w, sid, iid):
    other = tracker.create(w.conn, "옮겨 간 곳", size="S")
    tracker.add_session(w.conn, other, "i2x1", claude_sid=sid, bg_id=sid[:8])


def _stop_queued(w, sid, iid):
    dispatch.schedule_stop(w.conn, sid[:8], issue_id=iid)


def _others_issue(w, sid, iid):
    w.patch.setattr(tracker, "is_mine", lambda c, i: False)


def _broken_read(w, sid, iid):
    w.patch.setenv("FAKEDRV_FAIL", "live")


def _going_down(w, sid, iid):
    """떠 있는데 소켓이 없다 — 대화 면이 깨우는 중이 아니면 내려가는 중이다."""
    w.fake.resume(sid, "다시", "/tmp")
    real = w.fake.session_row
    w.patch.setattr(w.fake, "session_row", lambda x: {**real(x), "sock": ""})
    w.patch.setattr(batch, "_decision_live_session", lambda *a, **k: None)


# 이름: (쉬게 하나, 꾸미기)
OTHERS = {
    "세움": (False, _stopped),
    "일하다 끊김": (False, _cut),
    "새 회차가 있음": (True, _newer_round),
    "상자를 치움": (True, lambda w, sid, iid: _poke(sid, cleaned=True)),
    "한 번 도는 세션": (True, lambda w, sid, iid: _poke(sid, once=True)),
    "다른 이슈로 옮김": (True, _moved),
    "정지가 큐에 섬": (True, _stop_queued),
    "담당이 남": (True, _others_issue),
    "못 읽음": (True, _broken_read),
    "내려가는 중": (True, _going_down),
}


class World:
    def __init__(self, conn, fake, patch):
        self.conn, self.fake, self.patch = conn, fake, patch


@pytest.mark.parametrize("why", OTHERS)
def test_other_ended_sessions_are_left_alone(conn, fake, notes, monkeypatch, why):
    """표식 없는 답은 전처럼 무동작이다. 꾸미기 앞에서는 쉰 세션으로 읽혔으니 그 꾸미기가 까닭이다."""
    rests, dress = OTHERS[why]
    sid = _session(fake, rest=rests)
    iid, [did] = _issue(conn, sid)
    if rests:
        assert batch._rested_session(conn, iid)["sid"] == sid
    dress(World(conn, fake, monkeypatch), sid, iid)
    heard = _heard(sid)
    assert _answer(conn, iid, did) == ("", "")
    monkeypatch.delenv("FAKEDRV_FAIL", raising=False)
    assert _heard(sid) == heard and notes == []


def test_session_the_chat_is_waking_gets_the_answer(conn, fake, monkeypatch):
    """대화 면이 막 깨워 아직 소켓이 없는 세션 — 구동기가 기다렸다 넣는다. 둘째를 띄우지 않는다."""
    sid = _session(fake)
    iid, [did] = _issue(conn, sid)
    _going_down(World(conn, fake, monkeypatch), sid, iid)
    assert sessionchat._claim_wake(sid)
    assert _answer(conn, iid, did)[0] == "delivered"
    assert len(fake.live()) == 1 and len(_heard(sid)) == 2


def test_claude_session_is_not_a_rested_one(conn, fake):
    iid, [did] = _issue(conn, driver.new_sid())
    assert _answer(conn, iid, did) == ("", "")


def test_without_a_driver_nothing_is_asked(conn, monkeypatch):
    """구동기 플러그인이 없는 관제소의 답 길은 질의가 한 줄도 안 는다."""
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    iid, [did, again] = _issue(conn, driver.new_sid(), n=2)

    def asked(did):
        seen = []
        tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
        conn.set_trace_callback(seen.append)
        try:
            assert batch.resume_on_decision(conn, iid, by="user", source="answer") == ("", "")
        finally:
            conn.set_trace_callback(None)
        return seen
    now = asked(did)
    monkeypatch.setattr(batch, "_resume_aside", lambda *a, **k: False)
    monkeypatch.setattr(batch, "_rested_session", lambda *a: None)
    assert len(now) == len(asked(again)) > 0


# ── 팀원 요청, 머지 대기자, 같은 이슈 깨우기 ─────────────────────────────────

@pytest.mark.parametrize("how,want,launched", [("", "delivered", False), ("refused", "launched", True), ("unsure", "held", False)])
def test_teammate_answer(conn, fake, launches, notes, monkeypatch, how, want, launched):
    sid = _session(fake)
    iid, _ = _issue(conn, sid, n=0)
    if how:
        _broken_resume(monkeypatch, fake, how)
    st, _line, keep = batch._resume_one_ask(conn, iid, "[팀원 요청 #1]", "감싼 답", "감싼 답", ask_id=1, private=False)
    assert (st, keep) == (want, False) and _heard(sid) == (["감싼 답"] if not how else [])
    assert launches == ([iid] if launched else []) and len(notes) == (how == "unsure")


def _waiter(conn, sid):
    rival = tracker.create(conn, "상대 판", size="M")
    iid = tracker.create(conn, "기다리는 판", size="M", tags="wait:merge")
    assert tracker.add_dep(conn, iid, rival, allow_done=True) is None
    tracker.add_session(conn, iid, "t", bg_id=sid[:8], claude_sid=sid)
    return rival, iid


def test_merge_waiter_is_resumed(conn, fake, launches):
    sid = _session(fake)
    rival, iid = _waiter(conn, sid)
    assert batch.resume_on_merge(rival, SHA, branch="i-rival", conn=conn).delivered == 1
    [text] = _heard(sid)
    assert f"#{rival} 의 머지가 착지했다" in text and launches == [] and not _tagged(conn, iid, "wait:merge")


def test_lost_merge_waiter_is_launched(conn, fake, launches, monkeypatch):
    sid = _session(fake)
    rival, iid = _waiter(conn, sid)
    _broken_resume(monkeypatch, fake, "refused")
    batch.resume_on_merge(rival, SHA, conn=conn)
    assert launches == [iid]
    assert [t for t in _logs(conn, iid) if f"세션 {sid[:8]} 을 이어 띄우지 못했다" in t and "상자가 안 뜬다" in t]


def test_unsure_merge_wake_is_not_sent_again(conn, fake, launches, monkeypatch):
    """들어갔는지 모르는 깨우기 글은 다시 미는 차례에도 같은 세션에 안 넣는다 — 그 세션이 끝났으면 새로 띄운다."""
    sid = _session(fake)
    rival, iid = _waiter(conn, sid)
    with monkeypatch.context() as m:
        _broken_resume(m, fake, "unsure")
        batch.resume_on_merge(rival, SHA, conn=conn)
    assert launches == [] and _tagged(conn, iid, "wait:merge")
    assert batch.retry_missed_wakes(conn)["launched"] == 1
    assert launches == [iid] and _heard(sid) == []


def test_landing_starts_a_new_round_as_before(conn, fake, launches):
    """머지 착지와 날짜 깨우기(`_wake_same_issue`)는 며칠 전에 쉰 세션을 깨우지 않는다."""
    sid = _session(fake)
    iid, _ = _issue(conn, sid, n=0)
    assert batch._rested_session(conn, iid)
    assert batch._wake_same_issue(conn, iid, "이어라", why="머지 재개", by="own")[0] == "launched"
    assert launches == [iid] and _heard(sid) == []


# ── 콘솔: 답한 사람은 기다리지 않는다 ────────────────────────────────────────

@pytest.fixture()
def in_console(monkeypatch):
    monkeypatch.setattr(coord, "IN_CONSOLE", True)


@pytest.fixture()
def held_back(monkeypatch, in_console):
    """뒤 스레드가 할 일을 모아 두기만 한다."""
    got = []
    monkeypatch.setattr(batch, "_spawn_aside", got.append)
    return got


def _records(conn):
    return [json.loads(r[0]) for r in conn.execute("SELECT value FROM setting WHERE key LIKE 'resume.aside.%'")]


def _asides():
    return [t for t in threading.enumerate() if t.name == "answer-rested"]


@pytest.mark.parametrize("tags", ["", TAG])
def test_two_answers_do_not_wait_and_each_arrives_once(conn, fake, in_console, launches, monkeypatch, tags):
    """진짜 스레드. 세션이 뜨는 사이 온 둘째 답은 섰다가 뜬 세션에 들어간다."""
    sid = _session(fake)
    iid, dids = _issue(conn, sid, tags=tags, n=2)
    up, real, resumed = threading.Event(), fake.resume, []
    monkeypatch.setattr(fake, "resume", lambda *a: resumed.append(1) or up.wait(30) and real(*a))
    monkeypatch.setattr(peersock, "post", lambda sock, text, **k: pytest.fail("구동기의 소켓이 아니다"))
    assert [_answer(conn, iid, d) for d in dids] == [("waking", "")] * 2
    assert _heard(sid) == [] and len(_records(conn)) == 2 and batch.aside_sweep(conn) == 0
    ran = _asides()
    assert len(ran) == 2
    up.set()
    for t in ran:
        t.join(30)
        assert not t.is_alive()
    texts = _heard(sid)
    assert sorted(k for t in texts for k in (1, 2) if f"{iid}.{k} 결정" in t) == [1, 2] and len(texts) == 2
    assert resumed == [1]               # 둘째는 줄을 섰다가 산 세션에 들어갔다
    assert launches == [] and _records(conn) == [] and batch._ASIDE == {} and len(fake.live()) == 1


def test_each_queued_answer_keeps_its_own_number(conn, fake, held_back):
    """선 답은 저를 부른 결정을 들고 있다 — 도는 때의 마지막 답을 읽으면 앞 답이 사라지고 뒤 답이 두 번 간다."""
    sid = _session(fake)
    iid, dids = _issue(conn, sid, n=2)
    for d in dids:
        _answer(conn, iid, d)
    for go in list(held_back):
        go()
    assert [f"{iid}.{k + 1} 결정 {k} →" in t for k, t in enumerate(_heard(sid))] == [True, True]


def test_later_answer_does_not_overtake_the_waiting_one(conn, fake, held_back):
    """앞 답이 아직 서 있는데 세션이 먼저 떴다 — 둘째도 줄 뒤에 선다."""
    sid = _session(fake)
    iid, dids = _issue(conn, sid, n=2)
    _answer(conn, iid, dids[0])
    assert fake.resume(sid, "대화 면의 글", "/tmp").ok
    assert _answer(conn, iid, dids[1]) == ("waking", "") and len(held_back) == 2


def test_source_of_the_answer_follows_into_the_thread(conn, fake, held_back):
    """재개가 남기는 줄의 출처는 답한 요청의 것이다."""
    sid = _session(fake)
    iid, [did] = _issue(conn, sid)
    tracker.set_src("web", "폰")
    _answer(conn, iid, did)
    t = threading.Thread(target=held_back[0])
    t.start()
    t.join(30)
    tracker.clear_src()
    assert {(r["src_kind"], r["src_detail"]) for r in tracker.logs(conn, iid)} == {("web", "폰")}


@pytest.mark.parametrize("why", ["콘솔 밖", "산 세션", "세션 답"])
def test_nothing_goes_aside_otherwise(conn, fake, held_back, monkeypatch, why):
    sid = _session(fake, rest=why != "산 세션")
    iid, [did] = _issue(conn, sid)
    if why == "콘솔 밖":
        monkeypatch.setattr(coord, "IN_CONSOLE", False)
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    st, _line = batch.resume_on_decision(conn, iid, by="user", source="answer" if why != "세션 답" else "session")
    assert held_back == [] and _records(conn) == [] and st == ("" if why == "세션 답" else "delivered")


@pytest.mark.parametrize("what", ["record", "thread"])
def test_answer_is_delivered_in_place_when_it_cannot_go_aside(conn, fake, in_console, monkeypatch, what):
    def boom(*a):
        raise (sqlite3.OperationalError("database is locked") if what == "record" else RuntimeError("can't start new thread"))
    monkeypatch.setattr(*((tracker, "setting_set") if what == "record" else (batch, "_spawn_aside")), boom)
    sid = _session(fake)
    iid, [did] = _issue(conn, sid)
    assert _answer(conn, iid, did)[0] == "delivered"
    assert len(_heard(sid)) == 1 and _records(conn) == [] and batch._ASIDE == {}


# ── 전하는 도중 끊겼다 ──────────────────────────────────────────────────────

@pytest.mark.parametrize("when", ["스레드가 뜨기 전", "이어 띄우는 도중"])
def test_console_death_is_told_once(conn, fake, launches, notes, monkeypatch, when):
    """진짜 다른 프로세스가 「전하는 중」을 돌려준 뒤 죽는다. 살아 있는 동안은 조용하고, 죽은 뒤 한 번 알리고, 다시 보내지 않는다."""
    sid = _session(fake)
    iid, [did] = _issue(conn, sid, tags=TAG)
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    r, w = os.pipe()
    pid = os.fork()
    if not pid:
        try:
            coord.IN_CONSOLE = True

            def stuck(*a):
                os.write(w, b"x")
                time.sleep(60)
            fake.resume = stuck
            batch._spawn_aside = (lambda go: None) if when == "스레드가 뜨기 전" else (lambda go: go())
            with contextlib.closing(tracker.connect()) as own:
                if batch.resume_on_decision(own, iid, by="user", source="answer") == ("waking", ""):
                    stuck()
        finally:
            os._exit(1)
    try:
        os.close(w)
        assert os.read(r, 1) == b"x"
        assert batch.aside_sweep(conn) == 0 and notes == []
    finally:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        os.close(r)
    assert batch.aside_sweep(conn) == 1
    told = [t for t in _logs(conn, iid) if "관제소가 내려갔다" in t]
    assert len(told) == 1 and f"답({iid}.1)" in told[0] and "다시 보내지 않는다" in told[0]
    assert [t.split(":")[0] for t in notes] == ["답이 갔는지 모름"]
    assert batch.aside_sweep(conn) == 0 and len(notes) == 1 and _records(conn) == []
    assert _heard(sid) == [] and launches == []


def test_reused_pid_is_not_the_console(conn, notes):
    """적힌 pid 를 다른 프로세스가 쓰고 있으면 죽은 콘솔이다 — 시작 시각으로 가른다."""
    iid = tracker.create(conn, "이슈", size="S")
    pid = os.getppid()
    for start in (sessguard.proc_start(pid), "1"):
        tracker.setting_set(conn, batch.ASIDE_KEY + "x", json.dumps({"iid": iid, "dids": [], "pid": pid, "start": start}))
        assert batch.aside_sweep(conn) == len(notes) == (start == "1")


def test_waiting_and_finished_resumes_are_not_told(conn, fake, held_back, notes):
    sid = _session(fake)
    iid, [did] = _issue(conn, sid)
    _answer(conn, iid, did)
    assert batch.aside_sweep(conn) == 0 and len(_records(conn)) == 1
    held_back[0]()
    assert _records(conn) == [] and batch.aside_sweep(conn) == 0 and notes == [] and len(_heard(sid)) == 1


def test_error_in_the_thread_is_told_once(conn, fake, held_back, notes, monkeypatch):
    """콘솔은 살아 있는데 재개가 예외로 끝났다 — 저널 한 줄로는 답한 사람이 모른다."""
    iid, [did] = _issue(conn, _session(fake))
    _answer(conn, iid, did)
    monkeypatch.setattr(batch, "_decision_answer_text", lambda *a: 1 / 0)
    held_back[0]()
    assert len(notes) == 1 and "오류가 났다" in _logs(conn, iid)[-1]
    assert batch.aside_sweep(conn) == 0 and len(notes) == 1 and batch._ASIDE == {}


def test_record_left_by_a_dead_database_is_told_later(conn, fake, held_back, notes, monkeypatch):
    """스레드가 DB 를 못 열어 알리지도 못했다 — 콘솔이 다시 뜨기를 기다리지 않고 다음 쓸기가 알린다."""
    iid, [did] = _issue(conn, _session(fake))
    _answer(conn, iid, did)

    def boom():
        raise sqlite3.OperationalError("unable to open database file")
    with monkeypatch.context() as m:
        m.setattr(tracker, "connect", boom)
        held_back[0]()
    assert notes == [] and len(_records(conn)) == 1
    assert batch.aside_sweep(conn) == 1 and len(notes) == 1 and batch.aside_sweep(conn) == 0


def test_told_even_if_the_log_cannot_be_written(conn, notes, monkeypatch):
    def boom(*a, **k):
        raise sqlite3.IntegrityError("FOREIGN KEY constraint failed")
    monkeypatch.setattr(tracker, "add_log", boom)
    tracker.setting_set(conn, batch.ASIDE_KEY + "x", json.dumps({"iid": 987654, "dids": [], "pid": os.getppid(), "start": "1"}))
    assert batch.aside_sweep(conn) == 1 and len(notes) == 1


def test_console_loop_sweeps(monkeypatch):
    for mod, name in ((console.work, "run_queued"), (console.tempsec, "sweep"), (console.chatstt, "sweep"),
                      (console, "_plain_push_step")):
        monkeypatch.setattr(mod, name, lambda c: None)
    seen, turns = [], []
    monkeypatch.setattr(batch, "aside_sweep", lambda c: seen.append(1))

    def wait(_s):
        turns.append(1)
        if len(turns) > 1:
            raise SystemExit
    with pytest.raises(SystemExit):
        console._local_queue_loop(wait=wait, interval=0)
    assert seen == [1]


# ── 다른 PC 의 앞 회차와 함께 (이슈 #20676) ─────────────────────────────

def _dead_pc(monkeypatch):
    """산 세션을 찾다 닿지 않는 PC `w1` 의 회차를 만난다."""
    monkeypatch.setattr(sessguard, "has_far", lambda: True)
    monkeypatch.setattr(sessguard, "unlisted", lambda *a: False)
    monkeypatch.setattr(batch, "_answer_target", lambda *a, **k: (None, "w1"))


@pytest.mark.parametrize("opts", [True, False], ids=["발사분 있음", "발사분 없음"])
@pytest.mark.parametrize("tags", ["", TAG], ids=["표식 없음", "표식 있음"])
def test_rested_newest_round_comes_before_an_older_one_on_a_dead_pc(conn, fake, monkeypatch, tags, opts):
    """앞 회차가 닿지 않는 PC 에서 돌았어도 가장 새 회차가 여기 쉬고 있으면 답을 맡기지 않는다. 맡겨 둔 같은 답은 걷힌다."""
    sid = _session(fake)
    iid, [did] = _issue(conn, sid, tags=tags, opts=opts)
    why = sessguard.wait_why("w1")
    assert sessguard.waits(why)
    _dead_pc(monkeypatch)
    farwait.put(conn, iid, pc="w1", why=why, at="2026-12-25T10:00:00", dids=[did])
    assert _answer(conn, iid, did)[0] == "delivered" and len(_heard(sid)) == 1
    assert not _tagged(conn, iid, tracker.WAIT_PC_TAG)


def test_stopped_round_still_leaves_the_answer_to_the_dead_pc(conn, fake, monkeypatch):
    sid = _session(fake, rest=False)
    assert fake.stop(sid[:8])[0]
    iid, [did] = _issue(conn, sid)
    _dead_pc(monkeypatch)
    assert _answer(conn, iid, did)[0] == "parked" and not _heard(sid)
    assert _tagged(conn, iid, tracker.WAIT_PC_TAG)
