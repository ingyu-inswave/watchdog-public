"""#20794 Task 3 — 뒤집는 길: `settle.flip` 과 `POST /decisions/<did>/flip`, 다시 열기, 닫기 게이트, 흐름도."""
import json
import os
import sqlite3
import threading
import types
import urllib.error
import urllib.parse
import urllib.request

import pytest

import console
import decision_graph
import decisions
import defaults
import disposition
import issues
import peersock
import settle
import team_fixture
import tracker
from helpers import LiveConsole, capture_notes, new_issue

TAG = tracker.WAIT_DECISION_TAG
SID = "0f0f0f0f-1111-4222-8333-444444444444"
SOCK = "/run/test/peer.sock"
OPTS = ["좁게 — 한 화면에 더 선다", "넓게 — 읽기 편하다", "그대로 — 안 바꾼다"]
REG = ["등록만 — 이슈로 남긴다", "등록하고 바로 띄운다 — 세션이 고친다", "기록만 남긴다 — 이슈를 안 만든다",
       "이 판에서 이어서 고친다 — 함께 끝낸다"]


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    capture_notes(monkeypatch)


@pytest.fixture
def launches(monkeypatch):
    """발사 대역 — `[(이슈, by)]`. `got.line` 을 바꾸면 그 줄이 돌아간다."""
    got = types.SimpleNamespace(calls=[], line="launched · stub1234 (시험)")

    def stub(c, iid, last, **kw):
        got.calls.append((iid, kw.get("by")))
        return got.line
    monkeypatch.setattr(issues, "_auto_launch", stub)
    return got


@pytest.fixture
def posts(monkeypatch):
    got = []
    monkeypatch.setattr(peersock, "post", lambda sock, text, **kw: got.append(text))
    return got


def _live(sid=SID):
    d = os.environ["WATCHDOG_CLAUDE_SESSIONS"]
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{sid[:8]}.json"), "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "sessionId": sid, "messagingSocketPath": SOCK, "status": "idle"}, f)


def _issue(conn, title="줄 간격 고치기", *, launched=True, **kw):
    iid = new_issue(conn, title, **kw)
    if launched:
        tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=SID, bg_id=SID[:8], skip_perms=1, notify=1)
    return iid


def _decide(conn, iid, *, title="줄 간격", opts=OPTS, opt=1, kind="fork", why="목록이 빽빽하다"):
    """세션이 묻지 않고 정한 결정 하나. `kind=None` 이면 기록 줄이 없다(위임 처분, `issue-decided`)."""
    did, _seq = decisions.record_self_decision(conn, iid, title=title, chose=opts[opt - 1],
                                               over=opts[:opt - 1] + opts[opt:], why=why, opt=opt)
    if kind is not None:
        settle.record(conn, did, iid, kind, opt, "settled")
    return did


def _register(conn, origin, *, opt=1, tags="", linked="row", **kw):
    """「등록만」으로 정해 이슈까지 생긴 판 밖 발견 → (결정, 생긴 이슈). `linked="log"` 는 위임 처분이 남긴 처리 줄로만 이어진 것이다."""
    did = _decide(conn, origin, title="[판 밖 등록] 버튼 겹침", opts=REG, opt=opt, kind="outside" if linked == "row" else None)
    made = new_issue(conn, "버튼 겹침", tags=tags, src=("dispose", "등록만"), **kw)
    if linked == "row":
        conn.execute("UPDATE settled SET made_issue=? WHERE did=?", (made, did))
        conn.commit()
    tracker.add_log(conn, origin, f"{tracker.REGISTER_DONE_TAG} {_addr(conn, did)} → #{made} (위임 처분)")
    return did, made


HELD = f"{tracker.NO_LAUNCH_TAG},{tracker.DISPOSE_HOLD_TAG}"


def _promoted(conn, old, new):
    """팀 올리기의 끝 상태 — 기록과 결정을 새 번호로 베끼고, 진짜 `seal_one`·`_move_launch`·`rebind_after_promote` 로 봉하고 잇는다."""
    import migrate
    import teampromote
    migrate.ensure_map(conn)
    tracker.add_decision(conn, new, title="먼저 있던 물음", body="", options=OPTS)       # 새 번호의 차례는 옛 번호와 다르다
    for r in tracker.logs(conn, old):
        tracker.add_log(conn, new, r["text"])
    pairs = {}
    for d in tracker.decisions(conn, old):
        got = tracker.add_decision(conn, new, title=d["title"], body=d["body"], options=tracker.decision_options(d))
        tracker.answer_decision(conn, got, answer=d["answer"], answer_opt=d["answer_opt"], by=d["answered_by"])
        migrate.map_put(conn, "decision", d["id"], got)
        pairs[d["id"]] = got
    conn.commit()
    migrate.seal_one(conn, old, new, f"/issues/{new}")
    teampromote.settle_moved(conn, old, new)
    teampromote._move_launch(conn, old, new)
    teampromote.rebind_after_promote(conn, old, new)
    return pairs


def _addr(conn, did):
    d = tracker.get_decision(conn, did)
    return f"{d['issue_id']}.{d['seq']}"


def _row(conn, did, q=0):
    r = conn.execute("SELECT * FROM settled WHERE did=? AND q=?", (did, q)).fetchone()
    return dict(r) if r else None


def _flips(conn, iid=None):
    return [d for d in tracker.decisions(conn, iid) if d["title"].startswith("[뒤집음]")]


def _tags(conn, iid):
    return [t for t in (tracker.get(conn, iid)["tags"] or "").split(",") if t]


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _kids(conn, iid):
    return [r["id"] for r in conn.execute("SELECT id FROM issue WHERE parent_id=? ORDER BY id", (iid,))]


def _close(conn, iid):
    assert tracker.update(conn, iid, state="done", end_kind="완료")


# ---- 산 세션과 열린 이슈 ----

def test_flip_reaches_live_session(conn, launches, posts):
    iid = _issue(conn)
    _live()
    did = _decide(conn, iid)
    before = dict(tracker.get_decision(conn, did))
    got = settle.flip(conn, did, opt=2)
    assert got["state"] == "session" and got["href"] == f"/issues/{iid}"
    assert dict(tracker.get_decision(conn, did)) == before
    [new] = _flips(conn)
    assert (new["id"], new["title"], new["state"], new["answered_by"], new["answer_opt"]) == (
        got["did"], "[뒤집음] 줄 간격", "answered", "user", 2)
    assert [o for o in tracker.decision_options(new)[:3]] == OPTS
    assert "좁게" in new["body"] and _addr(conn, did) in new["body"]      # 무엇을 뒤집었는지 세션이 읽는다
    assert len(posts) == 1 and _addr(conn, new["id"]) in posts[0]
    assert launches.calls == [] and TAG not in _tags(conn, iid)
    row = _row(conn, did)
    assert (row["pick"], row["flip_did"], row["flip_state"]) == (2, new["id"], "session") and row["seen_at"]


def test_flip_with_words(conn, launches, posts):
    iid = _issue(conn)
    _live()
    did = _decide(conn, iid)
    got = settle.flip(conn, did, text="둘 사이로")
    assert tracker.get_decision(conn, got["did"])["answer"] == "둘 사이로"
    assert _row(conn, did)["pick"] == 0
    settle.flip(conn, did, text="조금 더 좁게")         # 글이 다르면 다른 뒤집기다
    assert len(_flips(conn)) == 2 and len(posts) == 2


def test_live_session_gets_it_while_other_decisions_wait(conn, launches, posts):
    """표식이 있고 다른 결정이 열려 있어도 산 세션은 받는다 — 재개는 「대기」라 말하지만 글은 갔다."""
    iid = _issue(conn, tags=TAG)
    _live()
    tracker.add_decision(conn, iid, title="다른 물음", body="", options=["가", "나"])
    assert settle.flip(conn, _decide(conn, iid), opt=2)["state"] == "session"
    assert len(posts) == 1 and launches.calls == []


def test_flip_open_issue_without_session_launches(conn, launches, posts):
    iid = _issue(conn)
    did = _decide(conn, iid)
    assert TAG not in _tags(conn, iid)
    got = settle.flip(conn, did, opt=2)
    assert got["state"] == "round"
    assert launches.calls == [(iid, "answer")] and posts == []


def test_session_dies_between_check_and_push(conn, launches, monkeypatch):
    """Review Focus 1 — 산 세션으로 보고 넣는 순간 죽었다. 다음 회차로 가고 뒤집은 결정은 하나다."""
    iid = _issue(conn)
    _live()

    def dead(sock, text, **kw):
        raise peersock.PeerError("소켓이 닫혔다")
    monkeypatch.setattr(peersock, "post", dead)
    got = settle.flip(conn, _decide(conn, iid), opt=2)
    assert got["state"] == "round"
    assert launches.calls == [(iid, "answer")] and len(_flips(conn)) == 1


def test_issue_closes_between_check_and_push(conn, launches, posts, monkeypatch):
    """전하는 사이 이슈가 닫혔다 — 전했다고 하지 않고, 다시 누르면 후속이 받는다."""
    iid = _issue(conn)
    did = _decide(conn, iid)
    import batch
    real = batch.resume_on_decision

    def closing(c, i, **kw):
        if i == iid:
            _close(c, iid)
        return real(c, i, **kw)
    monkeypatch.setattr(batch, "resume_on_decision", closing)
    assert settle.flip(conn, did, opt=2)["state"] == "failed" and launches.calls == []
    got = settle.flip(conn, did, opt=2)
    [kid] = _kids(conn, iid)
    assert got["state"] == "followup" and launches.calls == [(kid, "answer")]
    assert _row(conn, did)["flip_did"] == got["did"] and tracker.get_decision(conn, got["did"])["issue_id"] == kid


def _other_open(conn, iid):
    tracker.add_decision(conn, iid, title="다른 물음", body="", options=["가", "나"])


@pytest.mark.parametrize("block,word", [
    (_other_open, "남은 결정"),
    (lambda c, i: tracker.add_issue_tag(c, i, "wait:push"), "push"),
    (lambda c, i: (tracker.add_issue_tag(c, i, "wait:merge"),
                   c.execute("UPDATE issue SET parent_id=? WHERE id=?", (new_issue(c, "먼저 갈 것"), i)), c.commit()), "머지"),
    (lambda c, i: (c.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (i,)), c.commit()), "보관"),
    (lambda c, i: tracker.update(c, i, state="hold"), "보류"),
    (lambda c, i: (c.execute("UPDATE issue SET archived_until='2999-01-01', wait_since='2026-12-01' WHERE id=?", (i,)),
                   c.commit()), "다시 챙길 날"),
], ids=["decision", "push", "merge", "archive", "hold", "recheck"])
def test_flip_waiting_issue_says_why(conn, launches, posts, block, word):
    iid = _issue(conn)
    did = _decide(conn, iid)
    block(conn, iid)
    got = settle.flip(conn, did, opt=2)
    assert got["state"] == "wait" and word in got["text"] and not got["text"].startswith("[")
    assert launches.calls == [] and len(_flips(conn)) == 1


# ---- 닫힌 이슈 ----

def test_flip_closed_issue_makes_one_followup(conn, launches, posts):
    iid = _issue(conn, tags=f"repo:claude,{HELD},{tracker.DISPOSE_LAUNCH_TAG}")
    a, b = _decide(conn, iid), _decide(conn, iid, title="글자 크기", opts=["작게", "크게"], why="폰에서 읽는다")
    _close(conn, iid)
    got = settle.flip(conn, a, opt=2)
    [kid] = _kids(conn, iid)
    row = tracker.get(conn, kid)
    assert got["state"] == "followup" and got["href"] == f"/issues/{kid}" and f"#{kid}" in got["text"]
    assert launches.calls == [(kid, "answer")]
    for part in ("줄 간격", "목록이 빽빽하다", *OPTS, _addr(conn, a)):
        assert part in row["body"]
    assert row["body"].index("정한 것") < row["body"].index("바꿀 것")
    assert _tags(conn, kid)[:1] == ["repo:claude"] and not {tracker.DISPOSE_HOLD_TAG, tracker.DISPOSE_LAUNCH_TAG} & set(_tags(conn, kid))
    assert any(f"#{kid}" in t for t in _logs(conn, iid))
    # 또 뒤집으면 그 후속이 받는다
    assert settle.flip(conn, b, opt=2)["state"] == "followup"
    assert _kids(conn, iid) == [kid]
    assert [d["title"] for d in _flips(conn, kid)] == ["[뒤집음] 줄 간격", "[뒤집음] 글자 크기"]


def test_followup_already_closed_makes_another(conn, launches, posts):
    iid = _issue(conn)
    a, b = _decide(conn, iid), _decide(conn, iid, title="글자 크기")
    _close(conn, iid)
    settle.flip(conn, a, opt=2)
    _close(conn, _kids(conn, iid)[0])
    settle.flip(conn, b, opt=2)
    assert len(_kids(conn, iid)) == 2


def test_followup_without_launch_options_still_launches(conn, launches, posts):
    """터미널에서 하던 이슈라 물려받을 발사 옵션이 없어도 후속은 뜬다."""
    iid = _issue(conn, launched=False)
    did = _decide(conn, iid)
    _close(conn, iid)
    assert settle.flip(conn, did, opt=2)["state"] == "followup"
    assert launches.calls == [(_kids(conn, iid)[0], "answer")]


def test_followup_that_cannot_launch_says_so(conn, launches, posts):
    iid = _issue(conn, launched=False)
    did = _decide(conn, iid)
    _close(conn, iid)
    launches.line = "launch-blocked: 자리가 없다"
    got = settle.flip(conn, did, opt=2)
    assert got["state"] == "failed" and "자리가 없다" in got["text"]
    launches.line = "launched · x"
    assert settle.flip(conn, did, opt=2)["state"] == "followup"
    assert len(_kids(conn, iid)) == 1 and len(_flips(conn)) == 1


# ---- 두 번 누르기와 실패 ----

@pytest.mark.parametrize("closed", [False, True])
def test_double_flip_is_one(conn, launches, posts, monkeypatch, closed):
    """Review Focus 2 — 같은 뒤집기 둘이 겹쳐도 뒤집은 결정, 후속, 전하기가 하나다."""
    iid = _issue(conn)
    did = _decide(conn, iid)
    if closed:
        _close(conn, iid)
    real, gate, got = tracker.add_decision, threading.Event(), []

    def slow(*a, **kw):
        gate.wait(1)            # 둘째가 먼저 읽고 들어올 틈
        return real(*a, **kw)
    monkeypatch.setattr(tracker, "add_decision", slow)

    def press():
        c = tracker.connect()
        try:
            got.append(settle.flip(c, did, opt=2))
        finally:
            c.close()
    two = [threading.Thread(target=press) for _ in range(2)]
    for t in two:
        t.start()
    for t in two:
        t.join(30)
    want = "followup" if closed else "round"
    assert [g["state"] for g in got] == [want] * 2 and got[0]["did"] == got[1]["did"]
    assert len(_flips(conn)) == 1 and len(launches.calls) == 1 and len(_kids(conn, iid)) == closed


def test_two_decisions_at_once_share_one_followup(conn, launches, posts, monkeypatch):
    iid = _issue(conn)
    dids = [_decide(conn, iid), _decide(conn, iid, title="글자 크기")]
    _close(conn, iid)
    real, start = tracker.create, threading.Barrier(2)

    def slow(*a, **kw):
        threading.Event().wait(0.3)
        return real(*a, **kw)
    monkeypatch.setattr(tracker, "create", slow)

    def press(did):
        c = tracker.connect()
        try:
            start.wait(10)
            settle.flip(c, did, opt=2)
        finally:
            c.close()
    two = [threading.Thread(target=press, args=(d,)) for d in dids]
    for t in two:
        t.start()
    for t in two:
        t.join(30)
    assert len(_kids(conn, iid)) == 1 and len(_flips(conn)) == 2


def test_failure_redelivers_without_a_new_decision(conn, launches, posts, monkeypatch):
    iid = _issue(conn)
    did = _decide(conn, iid)
    import batch
    real = batch.resume_on_decision

    def boom(*a, **kw):
        raise RuntimeError("깨졌다")
    monkeypatch.setattr(batch, "resume_on_decision", boom)
    got = settle.flip(conn, did, opt=2)
    assert got["state"] == "failed" and got["did"] == _flips(conn)[0]["id"]
    monkeypatch.setattr(batch, "resume_on_decision", real)
    again = settle.flip(conn, did, opt=2)
    assert (again["state"], again["did"]) == ("round", got["did"]) and len(_flips(conn)) == 1
    # 전해진 뒤에 또 누르면 아무 일도 없다
    assert settle.flip(conn, did, opt=2)["state"] == "round" and len(launches.calls) == 1


def test_failure_before_the_new_decision_leaves_nothing_counted(conn, launches, monkeypatch):
    iid = _issue(conn)
    did = _decide(conn, iid)
    real = tracker.answer_decision

    def boom(*a, **kw):
        raise RuntimeError("깨졌다")
    monkeypatch.setattr(tracker, "answer_decision", boom)
    got = settle.flip(conn, did, opt=2)
    assert (got["state"], got["did"]) == ("failed", None)
    assert _flips(conn) == [] and _row(conn, did)["pick"] is None      # 열린 채 남은 결정도 없다
    monkeypatch.setattr(tracker, "answer_decision", real)
    assert settle.flip(conn, did, opt=2)["state"] == "round"


def _refuse_state(conn, state):
    """`flip_state` 를 그 값으로 쓰는 순간 지는 DB."""
    conn.execute(f"CREATE TRIGGER t_refuse BEFORE UPDATE OF flip_state ON settled WHEN NEW.flip_state='{state}'"
                 " BEGIN SELECT RAISE(ABORT, 'database is locked'); END")
    conn.commit()


@pytest.fixture
def dying(monkeypatch):
    """전하다 콘솔이 내려간 것 — `_Run.go` 가 `at` 에서 끊기고 결과도 못 적는다."""
    import coord
    import settleflip

    def run(conn, did, at, left="going", **kw):
        with monkeypatch.context() as m:
            def die(*_a, **_k):
                raise KeyboardInterrupt
            m.setattr(*at, die)
            with pytest.raises(KeyboardInterrupt):
                settle.flip(conn, did, **kw)
        assert _row(conn, did)["flip_state"] == left
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    return types.SimpleNamespace(run=run, coord=coord, mod=settleflip)


def test_console_start_turns_a_cut_flip_into_a_failed_one(conn, launches, posts, dying):
    iid = _issue(conn)
    did, early, fine = _decide(conn, iid), _decide(conn, iid, title="칸 너비"), _decide(conn, iid, title="글자 크기")
    dying.run(conn, did, (dying.mod, "_send"), opt=2)
    dying.run(conn, early, (dying.mod._Run, "_decide"), opt=2)
    settle.flip(conn, fine, opt=2)
    made = _row(conn, did)["flip_did"]
    assert made and _row(conn, early)["flip_did"] is None
    assert console._flip_recover() == 2
    assert [(_row(conn, d)["flip_state"], _row(conn, d)["flip_did"]) for d in (did, early)] == [("failed", made), ("", None)]
    assert _row(conn, fine)["flip_state"] == "round"
    assert console._flip_recover() == 0
    # 다시 보내면 그 결정으로 전하고, 안 만든 것은 처음처럼 뒤집힌다
    assert settle.flip(conn, did, opt=2)["did"] == made and _row(conn, did)["flip_state"] == "round"
    assert settle.flip(conn, early, opt=2)["state"] == "round"


def test_second_flip_cut_before_its_decision_goes_back_to_the_first(conn, launches, posts, dying):
    """새로 고른 것은 아무 데도 안 남았다 — 「전하지 못함」으로 두면 「다시 보내기」가 앞서 고른 것을 또 보낸다."""
    did = _decide(conn, _issue(conn))
    first = settle.flip(conn, did, opt=2)["did"]
    dying.run(conn, did, (dying.mod._Run, "_decide"), left="round", opt=3)
    console._flip_recover()
    assert (_row(conn, did)["flip_state"], _row(conn, did)["flip_did"], _row(conn, did)["pick"]) == ("round", first, 2)
    # 새 결정까지 만든 뒤 끊겼으면 그것이 「전하지 못함」으로 선다
    dying.run(conn, did, (dying.mod, "_send"), opt=3)
    second = _row(conn, did)["flip_did"]
    assert second != first and console._flip_recover() == 1
    assert _row(conn, did)["flip_state"] == "failed" and settle.flip(conn, did, opt=3)["did"] == second


def test_second_flip_that_fails_before_its_decision_keeps_the_first(conn, launches, posts, monkeypatch):
    did = _decide(conn, _issue(conn))
    first = settle.flip(conn, did, opt=2)["did"]

    def boom(*a, **kw):
        raise RuntimeError("깨졌다")
    with monkeypatch.context() as m:
        m.setattr(tracker, "answer_decision", boom)
        got = settle.flip(conn, did, opt=3)
    assert (got["state"], got["did"]) == ("failed", None)
    assert (_row(conn, did)["flip_state"], _row(conn, did)["flip_did"]) == ("round", first)
    assert settle.flip(conn, did, opt=3)["did"] not in (None, first)


def test_only_the_console_process_recovers(conn, launches, posts, dying, monkeypatch):
    did = _decide(conn, _issue(conn))
    dying.run(conn, did, (dying.mod, "_send"), opt=2)
    monkeypatch.setattr(dying.coord, "IN_CONSOLE", False)      # 명령, 미리 짓기 자식, 모듈만 실은 프로세스
    assert dying.mod.recover(conn) == 0 and _row(conn, did)["flip_state"] == "going"


def test_recover_leaves_a_flip_in_progress(conn, launches, posts, dying, monkeypatch):
    """콘솔이 하나 더 떠도 도는 콘솔이 전하는 중인 것은 안 건드린다."""
    did, seen = _decide(conn, _issue(conn)), []
    real = dying.mod._send

    def send(c, *a):
        other = tracker.connect()
        try:
            seen.append((_row(other, did)["flip_state"], dying.mod.recover(other), _row(other, did)["flip_state"]))
        finally:
            other.close()
        return real(c, *a)
    monkeypatch.setattr(dying.mod, "_send", send)
    assert settle.flip(conn, did, opt=2)["state"] == "round"
    assert seen == [("going", 0, "going")] and _row(conn, did)["flip_state"] == "round"


def test_console_recovers_before_it_takes_requests():
    import inspect
    src = inspect.getsource(console.main)
    assert src.index("coord.IN_CONSOLE = True") < src.index("_flip_recover()") < src.index("_local_queue()") < src.index("serve_forever")


@pytest.mark.parametrize("shut", [False, True], ids=["open", "closed"])
@pytest.mark.parametrize("asked", ["old", "new"])
def test_promoted_origin_still_finds_the_issue_a_delegation_made(conn, launches, posts, shut, asked):
    """위임 처분의 처리 줄은 옛 주소를 든다 — 올라간 뒤에도 생긴 이슈를 닫고, 후속을 새로 띄우지 않는다."""
    old, new = _issue(conn), _issue(conn, "팀 이슈", launched=False)
    did, made = _register(conn, old, linked="log")
    now = _promoted(conn, old, new)[did]
    if shut:
        assert tracker.update(conn, new, state="done", end_kind="완료")
    assert tracker.get_decision(conn, now)["seq"] != tracker.get_decision(conn, did)["seq"]
    before = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    got = settle.flip(conn, did if asked == "old" else now, opt=3)
    assert got["state"] == "issue" and got["href"] == f"/issues/{made}"
    assert (tracker.get(conn, made)["state"], tracker.get(conn, made)["end_kind"]) == ("done", "절단")
    assert launches.calls == [] and conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == before


def test_promoted_line_without_the_delegation_tail_is_not_trusted(conn, launches, posts):
    old, new, other = _issue(conn), _issue(conn, "팀 이슈", launched=False), new_issue(conn, "남의 이슈")
    did = _decide(conn, old, title="[판 밖 등록] 버튼 겹침", opts=REG, kind=None)
    tracker.add_log(conn, old, f"{tracker.REGISTER_DONE_TAG} {_addr(conn, did)} → #{other}")
    now = _promoted(conn, old, new)[did]
    settle.flip(conn, now, opt=3)
    assert tracker.get(conn, other)["state"] == "open"


def test_line_written_under_a_temporary_number_is_found(conn, launches, posts):
    """서버가 번호를 새로 매기기 전에 적은 줄 — 옛 행은 없고 대응표가 옛 주소를 든다."""
    import migrate
    iid = _issue(conn)
    did, made = _register(conn, iid, linked="log")
    conn.execute("UPDATE issue_log SET text=replace(text, ?, ?) WHERE issue_id=?", (f"{_addr(conn, did)} →", f"{iid}.1001 →", iid))
    migrate.map_put(conn, "decision", 990001, did, {"issue_id": iid, "seq_old": 1001, "seq_new": 1})
    conn.commit()
    assert settle.flip(conn, did, opt=3)["state"] == "issue" and tracker.get(conn, made)["state"] == "done"


@pytest.mark.parametrize("renumbered", [False, True], ids=["second-still-temporary", "both-renumbered"])
@pytest.mark.parametrize("maker", ["first", "second"])
def test_reused_temporary_number_never_points_at_the_other_decision(conn, launches, posts, monkeypatch, maker, renumbered):
    """임시 번호는 이슈마다 1001 부터 되쓴다 — 두 결정이 옛 주소 `150.1001` 을 나눠 가지면 어느 쪽 이슈인지 모른다."""
    import settleflip
    import teampush
    import teamschema
    iid = 150
    team_fixture.joined(conn, login="me")
    team_fixture.team_issue(conn, iid, assignee="me", size="S")
    team_fixture.FakeApi(monkeypatch)                    # 못 닿는다 — 임시 번호로 선다
    dids, made = {}, None
    for n, who in enumerate(("first", "second"), 1):
        if who == maker:
            did, made = _register(conn, iid, linked="log")
        else:
            did = _decide(conn, iid, title="[판 밖 등록] 줄 오타", opts=REG, kind=None)
        assert _addr(conn, did) == f"{iid}.1001"
        if who == "first" or renumbered:
            row = dict(tracker.get_decision(conn, did), id=300 + n, seq=n, log_id=None)
            row["options"] = tracker.decision_options(row)
            with teamschema.applying(conn, "t"):
                teampush.renumber_decision(conn, iid, did, row)
            did = 300 + n
        dids[who] = did
    other = dids["second" if maker == "first" else "first"]
    assert settleflip._made_issue(conn, settleflip._ask(conn, other, 0)) is None
    settle.flip(conn, other, opt=3)
    assert tracker.get(conn, made)["state"] == "open"


def test_claim_that_cannot_be_written_answers_json(conn, launches, posts):
    did = _decide(conn, _issue(conn))
    _refuse_state(conn, "going")
    code, got = decisions.handle_flip(did, {"opt": ["2"]})
    assert (code, got["state"], got["did"]) == (200, "failed", None) and "다시" in got["text"]
    conn.execute("DROP TRIGGER t_refuse")
    conn.commit()
    assert _flips(conn) == [] and decisions.handle_flip(did, {"opt": ["2"]})[1]["state"] == "round"


def test_bookkeeping_failure_after_delivery_is_not_a_failed_delivery(conn, launches, posts, monkeypatch):
    iid = _issue(conn)
    _live()
    did = _decide(conn, iid)
    _refuse_state(conn, "session")

    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(settle, "brake", boom)
    code, got = decisions.handle_flip(did, {"opt": ["2"]})
    assert (code, got["state"], got["did"]) == (200, "session", _flips(conn)[0]["id"]) and len(posts) == 1


# ---- 세는 법 ----

def test_flip_back_is_not_counted(conn, launches, posts):
    iid = _issue(conn)
    _live()
    did = _decide(conn, iid)
    settle.flip(conn, did, opt=3)
    first = _row(conn, did)["flip_did"]
    assert settle.rates(conn, "fork")["flipped"] == (1, 1)
    settle.flip(conn, did, opt=1)
    row = _row(conn, did)
    assert row["pick"] == row["rec"] == 1 and settle.rates(conn, "fork")["flipped"] == (0, 1)
    assert len(posts) == 2                                              # 되뒤집기도 전한다
    assert _row(conn, first)["flip_did"] == row["flip_did"] and _row(conn, first)["kind"] == ""     # 앞의 뒤집기도 뒤집혔다


def test_flip_runs_brake(conn, launches, posts):
    iid = _issue(conn)
    _live()
    dids = [_decide(conn, iid, title=f"물음 {n}") for n in range(settle.BRAKE_MIN + 1)]
    settle.mark_seen(conn, dids[1:])                  # 첫 것은 안 본 채다 — 뒤집는 것이 곧 본 것이라 여섯이 된다
    assert settle.flip(conn, dids[1], opt=2)["text"].count("껐다") == 0
    got = settle.flip(conn, dids[0], opt=2)
    assert got["state"] == "session" and "「설계 갈림길」 종류를 껐다" in got["text"]
    assert not defaults.get(conn, "settle.fork")


@pytest.mark.parametrize("by", ["session-default", "default-auto"])
def test_defaulted_answers_flip_without_touching_rates(conn, launches, posts, by):
    """답이 없어 제안대로 된 것 — 물은 줄은 물은 채로 두고 고른 보기를 안 적는다(말없이 둔 답은 안 세므로 뒤집은 것만 세면 비율이 기운다)."""
    iid = _issue(conn)
    _live()
    a, b = (tracker.add_decision(conn, iid, title=t, body="", options=OPTS, default_opt=1) for t in ("물음 가", "물음 나"))
    settle.record(conn, a, iid, "screen", 1, "asked")
    for d in (a, b):
        tracker.answer_decision(conn, d, answer=f"1) {OPTS[0]}", answer_opt=1, by=by)
        assert settle.flip(conn, d, opt=2)["state"] == "session"
    assert [(r["kind"], r["mode"], r["pick"], bool(r["flip_did"]), bool(r["seen_at"])) for r in (_row(conn, a), _row(conn, b))] == [
        ("screen", "asked", None, True, True), ("", "asked", None, True, True)]
    assert settle.rates(conn, "screen") == {"asked": (0, 0), "flipped": (0, 0)}


def test_self_decided_without_kind_flips(conn, launches, posts):
    iid = _issue(conn)
    _live()
    did = _decide(conn, iid, kind=None)
    assert settle.flip(conn, did, opt=2)["state"] == "session"
    assert [_row(conn, did)[k] for k in ("kind", "mode", "rec", "pick")] == ["", "settled", 1, 2]


# ---- 승인 묶음 속 갈림길 ----

BUNDLE = (f"{tracker.DECISION_PREFIX} 설계 묶음 — 설계서가 갈리는 방법 두 가지를 함께 정한다 — "
          "1) 자리: 위 — 눈에 먼저 든다 (권장) / 아래 — 손이 닿는다 · "
          "2) 이름: 짧게 — 한 줄에 선다 (권장) / 길게 — 뜻이 선다 · 기본값(답 없으면): 없음 — 기다린다")


def _bundle(conn, iid, *, folded, second=1):
    p = tracker.parse_decision(BUNDLE)
    did = tracker.add_decision(conn, iid, title=p["title"], body=BUNDLE, options=p["options"],
                               default_opt=p["default_opt"], default_note=p["default_note"])
    for q in (1, 2):
        settle.record(conn, did, iid, "fork", 1, "asked", q=q)
    assert decisions.handle_answer(did, {"b0": ["0"], "b1": [str(second - 1)]})[0] == 200
    settle.note_answer(conn, did, {1: 1, 2: second}, folded=folded)
    return did


def test_folded_fork_flips_by_question(conn, launches, posts):
    iid = _issue(conn)
    _live()
    did = _bundle(conn, iid, folded=(2,))
    posts.clear()
    got = settle.flip(conn, did, q=2, opt=2)
    new = tracker.get_decision(conn, got["did"])
    assert new["title"] == "[뒤집음] 이름" and new["answer"].startswith("2) 길게") and len(posts) == 1
    assert (_row(conn, did, 2)["pick"], _row(conn, did, 2)["flip_did"]) == (2, new["id"])
    assert settle.rates(conn, "fork")["flipped"] == (1, 1)
    for q in (0, 1):                                 # 사람이 펴서 답한 물음과 승인 자체는 뒤집을 것이 아니다
        with pytest.raises(settle.Refused) as e:
            settle.flip(conn, did, q=q, opt=2, text="" if q else "고쳐라")
        assert e.value.code == 409
    assert "결정 2" in decision_graph.fragment(conn, iid)["html"] and "이름" in decision_graph.fragment(conn, iid)["html"]


def test_folded_fork_names_what_was_in_force(conn, launches, posts):
    """승인 카드에서 권한 것 말고 다른 보기를 골랐던 갈림길 — 몇 번을 뒤집어도 「정한 것」은 카드에서 고른 그것이다."""
    iid = _issue(conn)
    _live()
    did = _bundle(conn, iid, folded=(2,), second=2)
    for form in ({"opt": 1}, {"text": "줄여서 쓴다"}):
        new = tracker.get_decision(conn, settle.flip(conn, did, q=2, **form)["did"])
        assert "정한 것: 길게" in new["body"]


# ---- 이슈가 이미 생긴 등록 ----

@pytest.mark.parametrize("linked", ["row", "log"])
def test_flip_registered_issue(conn, launches, posts, linked):
    iid = _issue(conn)
    _live()
    did, made = _register(conn, iid, linked=linked)
    got = settle.flip(conn, did, opt=2)
    assert got["state"] == "issue" and got["href"] == f"/issues/{made}" and launches.calls == [(made, "answer")]
    got = settle.flip(conn, did, opt=3)
    assert got["state"] == "issue"
    row = tracker.get(conn, made)
    assert (row["state"], row["end_kind"]) == ("done", "절단")
    assert _kids(conn, iid) == [] and posts == []
    # 처리 줄까지 남아 닫기가 안 막힌다
    assert tracker.unregistered_register_answers(conn, iid) == []


def test_flip_registered_issue_of_a_closed_issue(conn, launches, posts):
    iid = _issue(conn)
    did, made = _register(conn, iid)
    _close(conn, iid)
    assert settle.flip(conn, did, opt=2)["state"] == "issue"
    assert launches.calls == [(made, "answer")] and _kids(conn, iid) == []
    assert _flips(conn, iid) == [] and len(_flips(conn, made)) == 1 and any(f"→ #{made}" in t for t in _logs(conn, iid))
    assert tracker.unregistered_register_answers(conn, made) == []     # 생긴 이슈가 이 결정 때문에 못 닫히지 않는다


def test_held_issue_changes_in_place(conn, launches, posts):
    """아직 안 뜬 「위임대기」 — 고른 보기대로 바뀌고 세션은 안 뜬다."""
    iid = _issue(conn)
    did, made = _register(conn, iid, tags=HELD)
    launch = tracker.DISPOSE_LAUNCH_TAG
    assert settle.flip(conn, did, opt=2)["state"] == "issue" and launch in _tags(conn, made)
    assert settle.flip(conn, did, opt=1)["state"] == "issue" and launch not in _tags(conn, made)
    assert settle.flip(conn, did, opt=3)["state"] == "issue" and tracker.get(conn, made)["state"] == "done"
    # 닫은 것을 다시 등록으로 — 같은 이슈가 사람이 띄울 판으로 되살아난다
    assert settle.flip(conn, did, opt=1)["state"] == "issue"
    assert tracker.get(conn, made)["state"] == "open"
    assert tracker.NO_LAUNCH_TAG in _tags(conn, made) and tracker.DISPOSE_HOLD_TAG not in _tags(conn, made)
    assert launches.calls == [] and posts == []


@pytest.mark.parametrize("tags", [f"{HELD},{tracker.DISPOSE_LAUNCH_TAG}", tracker.DISPOSE_LAUNCH_TAG, ""], ids=["held", "released", "plain"])
def test_flipped_to_register_is_never_launched_unattended(conn, launches, posts, tags):
    """사람이 「띄우지 않고 남긴다」로 뒤집은 이슈는 아침 풀기가 지나도 사람이 띄울 때만 뜬다."""
    import launchgate
    iid = _issue(conn)
    did, made = _register(conn, iid, opt=2, tags=tags)
    assert settle.flip(conn, did, opt=1)["state"] == "issue"
    tracker.set_src("batch", "dispose-digest")
    try:
        tracker.add_log(conn, made, f"{disposition.REPORT_HEAD} 저녁 알림")
        disposition.run_release(conn, "2999-01-01T09:10:00")
    finally:
        tracker.clear_src()
    row = tracker.get(conn, made)
    assert row["state"] == "open" and launches.calls == [] and not disposition.is_held(row)
    for by in ("queue", "date", "event", "own", "daily"):
        assert "사람이 띄울 판" in (launchgate.block(conn, row, by=by) or ""), by
    assert not launchgate.block(conn, row, by="hand") and not launchgate.block(conn, row, by="answer")
    assert settle.flip(conn, did, opt=2)["state"] == "issue" and launches.calls == [(made, "answer")]      # 도로 띄우라면 뜬다


def test_register_to_fix_here_goes_to_the_session(conn, launches, posts):
    iid = _issue(conn)
    _live()
    did, made = _register(conn, iid, tags=HELD)
    got = settle.flip(conn, did, opt=4)
    assert got["state"] == "session" and len(posts) == 1
    assert tracker.get(conn, made)["state"] == "done"
    assert [r["id"] for r in tracker.unregistered_register_answers(conn, iid)] == [got["did"]]


def test_words_on_a_registered_issue_of_a_closed_issue(conn, launches, posts):
    """글은 서버가 못 읽는다 — 새 후속 없이 생긴 이슈의 세션이 읽게 한다."""
    iid = _issue(conn)
    did, made = _register(conn, iid)
    _close(conn, iid)
    got = settle.flip(conn, did, text="폰에서만 고쳐라")
    assert got["state"] == "issue" and launches.calls == [(made, "answer")]
    assert tracker.get_decision(conn, got["did"])["issue_id"] == made and _kids(conn, iid) == []


def test_fix_here_after_the_origin_closed_goes_to_the_held_issue(conn, launches, posts):
    """고칠 판이 닫혔다 — 이미 생긴 이슈가 맡고, 「위임대기」라 지금은 안 뜬다."""
    iid = _issue(conn)
    did, made = _register(conn, iid, tags=HELD)
    _close(conn, iid)
    got = settle.flip(conn, did, opt=4)
    assert got["state"] == "issue" and tracker.DISPOSE_LAUNCH_TAG in _tags(conn, made) and launches.calls == []
    assert tracker.get_decision(conn, got["did"])["issue_id"] == made and _kids(conn, iid) == []


def test_registered_issue_that_already_finished(conn, launches, posts):
    """생긴 이슈가 이미 끝났다 — 보기로는 바꿀 것이 없고, 글은 그 이슈의 후속이 받는다."""
    iid = _issue(conn)
    did, made = _register(conn, iid)
    _close(conn, made)
    got = settle.flip(conn, did, opt=2)
    assert got["state"] == "issue" and "이미 닫혀" in got["text"] and launches.calls == []
    assert tracker.get(conn, made)["end_kind"] == "완료"
    got = settle.flip(conn, did, text="폰에서도 고쳐라")
    [kid] = _kids(conn, made)
    assert got["state"] == "followup" and launches.calls == [(kid, "answer")]


@pytest.mark.parametrize("option", ["다음 주에 본다", "승인 후 띄운다", "닫지 말고 기록만 남긴다"])
@pytest.mark.parametrize("closed", [False, True])
def test_unreadable_option_never_launches(conn, launches, posts, closed, option):
    """뜻을 못 읽은 보기는 생긴 이슈를 건드리지 않고 까닭을 말한다 — 세션이 읽게 하는 것은 글뿐이다."""
    iid = _issue(conn)
    _old, made = _register(conn, iid)
    did = _decide(conn, iid, title="[판 밖 등록] 버튼 겹침", opts=[*REG, option], opt=1, kind="outside")
    conn.execute("UPDATE settled SET made_issue=? WHERE did=?", (made, did))
    conn.commit()
    if closed:
        _close(conn, iid)
    tags = _tags(conn, made)
    got = settle.flip(conn, did, opt=5)
    assert (got["state"], got["href"]) == ("wait", f"/issues/{made}") and option in got["text"]
    assert launches.calls == [] and posts == [] and tracker.get(conn, made)["state"] == "open" and _tags(conn, made) == tags
    assert settle.flip(conn, did, text="폰에서만 고쳐라")["state"] == "issue" and launches.calls == [(made, "answer")]


def test_held_back_issue_can_be_pressed_again(conn, launches, posts):
    """보류나 보관에 막힌 것은 풀고 다시 누르면 뜬다 — 새 결정은 안 생기고 까닭과 갈 곳은 그대로다."""
    iid = _issue(conn)
    did, made = _register(conn, iid)
    launches.line = "launch-held: 보류 중이다"
    for _ in range(2):
        got = settle.flip(conn, did, opt=2)
        assert (got["state"], got["href"]) == ("wait", f"/issues/{made}") and "보류" in got["text"]
    launches.line = "launched · x"
    assert settle.flip(conn, did, opt=2)["state"] == "issue" and len(_flips(conn)) == 1


def test_running_issue_is_not_closed(conn, launches, posts):
    iid = _issue(conn)
    did, made = _register(conn, iid)
    tracker.add_session(conn, made, "i9x1", claude_sid=SID, bg_id=SID[:8], at="2999-01-01T00:00:00")
    _live()
    got = settle.flip(conn, did, opt=3)
    assert got["state"] == "failed" and "돌고 있" in got["text"] and tracker.get(conn, made)["state"] != "done"


@pytest.mark.parametrize("option,want", [
    # 발사문이 적으라는 보기 넷(`issues._SPAWN_RULE`), 위임 처분이 남기는 머리, 어느 결정에나 붙는 보기
    ("이 판에서 이어서 고친다", "here"), ("후속 이슈로 등록하고 이 판 머지 뒤 바로 띄운다", "launch"),
    ("후속 이슈로 등록만 해 둔다", "register"), ("기록만 남긴다", "drop"),
    ("등록만 — #7 을 띄우지 않고 저녁 알림에 싣는다", "register"), (tracker.STATUS_QUO_LABEL, "drop"),
    # 나머지 허용 꼴
    ("띄운다", "launch"), ("바로 띄운다", "launch"), ("머지 뒤 띄운다", "launch"), ("등록하고 바로 띄운다 — 세션이 고친다", "launch"),
    ("새 이슈로 만들고 머지 뒤 바로 띄운다.", "launch"),
    ("등록만", "register"), ("등록만 한다", "register"), ("새 이슈로 등록만 남긴다", "register"),
    ("등록만 하고 띄우지 않는다 — 나중에", "register"), ("띄우지 않는다", "register"),
    ("이 판에서 고친다", "here"), ("이 판에서 바로 고친다 (한 줄이다)", "here"),
    ("기록만", "drop"), ("만들지 않는다", "drop"), ("등록하지 않는다", "drop"),
    ("  후속 이슈로  등록만 해둔다 . ", "register"), ("이판에서 이어서 고친다", "here"),
])
def test_what_an_option_asks_of_the_issue(option, want):
    assert settle._want(option) == want


@pytest.mark.parametrize("option", [
    "", ".", "다음 주에 본다", "보류", "그대로 둔다", "안 한다", "개선 제안 등록", "머지 큐에 등록한다",
    # 조건, 때, 누가 하나가 붙었다
    "승인 후 띄운다", "금요일에 띄운다", "필요하면 띄운다", "내가 직접 띄운다", "나중에 띄운다", "확인 후 바로 띄운다", "보류가 풀릴 때 띄운다",
    "이번 판 밖에서 고친다", "이 판이 끝난 뒤 고친다", "이번 판에서 고친다", "이 판 밖에서 고친다", "지금 고치고 등록은 안 한다",
    # 부정과 바꿈
    "닫지 말고 기록만 남긴다", "아직 안 만든다", "안 띄운다", "안띄운다", "못 띄운다", "띄우지 마라", "바로 띄우는 대신 등록만 한다",
    "이 판에서 안 고친다", "이 판에서 고치지 않는다", "기록만 남기지 않는다", "등록하지 않는 것은 아니다", "만들지 않는다는 뜻은 아니다",
    "현 상태 유지하지 않는다", "현 상태 유지하고 띄운다",
    # 둘을 섞었다
    "등록만 하고 띄운다", "등록하지 않고 띄운다", "이 판에서 고치고 등록도 한다", "기록만 남기고 띄운다", "등록하고 띄우고 알린다",
    # 띄우라는 말이 맞지만 정해 둔 꼴이 아니다 — 못 읽는 쪽이 안전하다
    "이슈로 만들어 띄운다", "바로 발사한다", "바로 띄워", "즉시고침", "주말 배치 이슈로 등록하고 바로 띄운다", "#7 을 바로 띄운다",
])
def test_free_wording_asks_nothing_of_the_issue(option):
    """허용 꼴 밖의 글은 뜻을 짐작하지 않는다 — 잘못 읽으면 사람이 청하지 않은 세션이 뜨거나 이슈가 닫힌다."""
    assert settle._want(option) == ""


@pytest.mark.parametrize("head", ["띄운다", "등록하고 바로 띄운다", "등록만", "띄우지 않는다", "이 판에서 고친다", "기록만", "만들지 않는다",
                                  tracker.STATUS_QUO_PREFIX, *settle.OPTION_HEADS.values()])
@pytest.mark.parametrize("before,after", [
    ("승인 후 ", ""), ("금요일에 ", ""), ("필요하면 ", ""), ("내가 직접 ", ""), ("안 ", ""), ("아직 ", ""), ("닫지 말고 ", ""), ("1) ", ""),
    ("", " 말고 둔다"), ("", " 전에 묻는다"), ("", "는 건 아니다"), ("", ", 내일"), ("", " 아니면 보류"), ("", "?"), ("", ".."),
])
def test_a_word_around_a_permitted_head_makes_it_unreadable(head, before, after):
    assert settle._want(head) and settle._want(before + head + after) == ""


def test_the_heads_sessions_are_told_to_write_are_permitted():
    """발사문과 위임 처분이 쓰는 보기 머리가 허용 꼴과 갈리면 정한 것이 모두 묻는 것이 된다."""
    assert {w: settle._want(h) for w, h in settle.OPTION_HEADS.items()} == {w: w for w in settle.OPTION_FORMS}
    for rule in (issues._SPAWN_RULE, issues._SPAWN_FORBID):
        assert all(f"「{h}」" in rule for h in settle.OPTION_HEADS.values())
    assert {k: settle._want(h) for k, h in disposition.CHOICE_HEADS.items()} == {"이어서": "here", "등록만": "register", "기록만": "drop"}


# ---- 닫기 게이트와 흐름도 ----

def test_gate_wants_line_only_for_the_flip(conn, launches, posts):
    iid = _issue(conn)
    _live()
    did = _decide(conn, iid, title="[판 밖 등록] 버튼 겹침", opts=REG, opt=4, kind=None)
    assert [r["id"] for r in tracker.unregistered_register_answers(conn, iid)] == [did]
    settle.flip(conn, did, opt=3)
    assert tracker.unregistered_register_answers(conn, iid) == []
    got = settle.flip(conn, did, opt=1)
    assert [r["id"] for r in tracker.unregistered_register_answers(conn, iid)] == [got["did"]]
    settle.flip(conn, did, opt=3)              # 앞서 뒤집은 「등록만」도 더는 안 막는다
    assert tracker.unregistered_register_answers(conn, iid) == []


def test_graph_shows_flipped(conn, launches, posts):
    iid = _issue(conn)
    did = _decide(conn, iid)
    [chain] = decision_graph.load(conn, iid)
    assert decision_graph.outcome(chain["decisions"][0])[0] == "session"
    got = settle.flip(conn, did, opt=2)
    [chain] = decision_graph.load(conn, iid)
    kind, why, _mark = decision_graph.outcome(chain["decisions"][0])
    assert kind == "flipped" and why == f"뒤집혔다 → 결정 {_addr(conn, got['did'])}"
    frag = decision_graph.fragment(conn, iid)
    assert why in frag["html"] and "dg-flipped" in frag["html"] and ".dg-dot.dg-flipped" in frag["css"]


# ---- 다시 열기 ----

def test_reopen_counts_as_flip(conn, launches, posts):
    iid = _issue(conn)
    did = _decide(conn, iid)
    assert decisions.handle_reopen(did, {})[0] == 200
    row = _row(conn, did)
    assert row["pick"] == 0 and row["seen_at"] and settle.rates(conn, "fork")["flipped"] == (1, 1)


def test_reopen_runs_brake(conn, launches):
    iid = _issue(conn)
    dids = [_decide(conn, iid, title=f"물음 {n}") for n in range(settle.BRAKE_MIN + 1)]
    settle.mark_seen(conn, dids)
    for d in dids[:2]:
        decisions.handle_reopen(d, {})
    assert not defaults.get(conn, "settle.fork")


def test_reopen_of_an_asked_row_forgets_the_pick(conn, launches):
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="줄 간격", body="", options=OPTS)
    settle.record(conn, did, iid, "screen", 1, "asked")
    settle.note_answer(conn, did, {0: 2})
    tracker.answer_decision(conn, did, answer="넓게", answer_opt=2, by="user")
    assert decisions.handle_reopen(did, {})[0] == 200
    assert _row(conn, did)["pick"] is None and settle.rates(conn, "screen")["asked"] == (0, 0)


def test_reopen_by_a_session_is_not_a_flip(conn, launches):
    iid = _issue(conn)
    did = _decide(conn, iid)
    tracker.set_src("cli", "console", SID[:8])
    try:
        decisions.handle_reopen(did, {})
    finally:
        tracker.clear_src()
    assert settle.rates(conn, "fork")["flipped"] == (0, 0)


@pytest.mark.parametrize("folded", [False, True])
def test_session_cannot_undo_a_persons_flip(conn, launches, posts, folded):
    """세션이 다시 열면 사람이 뒤집은 것이 지워진다 — 사람만 연다."""
    iid = _issue(conn)
    did, q = (_bundle(conn, iid, folded=(2,)), 2) if folded else (_decide(conn, iid), 0)
    settle.flip(conn, did, opt=2, q=q)
    before = _row(conn, did, q)
    tracker.set_src("cli", "issue-answer", SID[:8])
    try:
        assert decisions.handle_reopen(did, {})[0] == 409
    finally:
        tracker.clear_src()
    assert _row(conn, did, q) == before and tracker.get_decision(conn, did)["state"] == "answered"
    assert decisions.handle_reopen(did, {})[0] == 200


def test_reopened_flip_starts_over(conn, launches, posts):
    """뒤집은 뒤 다시 열면 원래 결정이 다시 묻는 것이라, 닫기 게이트가 그 답을 다시 본다."""
    iid = _issue(conn)
    did = _decide(conn, iid, title="[판 밖 등록] 버튼 겹침", opts=REG, opt=4, kind="outside")
    settle.flip(conn, did, opt=1)
    decisions.handle_reopen(did, {})
    assert tracker.unregistered_register_answers(conn, iid) == []      # 앞서 뒤집은 「등록만」은 물러났다
    assert (_row(conn, did)["flip_did"], _row(conn, did)["flip_state"]) == (None, "")
    tracker.answer_decision(conn, did, answer="등록만", answer_opt=1, by="user")
    assert [r["id"] for r in tracker.unregistered_register_answers(conn, iid)] == [did]


# ---- 팀 ----

TEAM = 150


@pytest.fixture
def team(conn):
    team_fixture.joined(conn)
    team_fixture.team_issue(conn, TEAM, title="팀")
    import teamschema
    with teamschema.applying(conn, "seed"):
        conn.execute("INSERT INTO issue_decision(id, issue_id, seq, title, body, options, state, answer, answer_opt, answered_by,"
                     " answered_at, created) VALUES(200, ?, 1, '줄 간격', '', ?, 'answered', ?, 1, 'session-decided', ?, ?)",
                     (TEAM, json.dumps(OPTS, ensure_ascii=False), OPTS[0], tracker._now(), tracker._now()))
    conn.commit()
    tracker.add_session(conn, TEAM, "i150x1", claude_sid=SID, bg_id=SID[:8])
    settle.record(conn, 200, TEAM, "fork", 1, "settled")
    return conn


def _assign(conn, who):
    import teamschema
    with teamschema.applying(conn, "seed"):
        conn.execute("UPDATE issue SET assignee=? WHERE id=?", (who, TEAM))
    conn.commit()


def test_team_locked_decision_flips(team, launches, posts):
    assert tracker.team_locked(team, "issue_decision", TEAM, 200)
    _assign(team, "alice")
    _live()
    before = dict(tracker.get_decision(team, 200))
    got = settle.flip(team, 200, opt=2)
    assert got["state"] == "session" and dict(tracker.get_decision(team, 200)) == before
    assert tracker.get_decision(team, got["did"])["issue_id"] == TEAM


@pytest.mark.parametrize("closed", [False, True])
@pytest.mark.parametrize("form", [{"opt": 2}, {"opt": 3}, {"opt": 4}, {"text": "폰에서만 고쳐라"}])
def test_made_issue_of_someone_else_is_left_alone(team, launches, posts, form, closed):
    """생긴 이슈가 동료 담당이다 — 뒤집은 것만 적고 띄우지도 닫지도 표식을 달지도 않는다."""
    _assign(team, "bob")
    iid = _issue(team)
    did = _decide(team, iid, title="[판 밖 등록] 버튼 겹침", opts=REG, kind="outside")
    team.execute("UPDATE settled SET made_issue=? WHERE did=?", (TEAM, did))
    team.commit()
    if closed:
        _close(team, iid)
    before = (tracker.get(team, TEAM)["state"], _tags(team, TEAM))
    for _ in range(2):
        got = settle.flip(team, did, **form)
        assert (got["state"], got["href"]) == ("wait", f"/issues/{TEAM}") and "담당이 다른 사람" in got["text"]
        assert "담당자에게 직접 알려야 한다" in got["text"] and "알린다" not in got["text"]      # 보내는 알림은 없다
    assert (tracker.get(team, TEAM)["state"], _tags(team, TEAM)) == before and len(_flips(team)) == 1
    assert launches.calls == [] and posts == [] and _kids(team, iid) == []


def test_team_issue_of_someone_else_is_left_to_their_pc(team, launches, posts):
    _assign(team, "bob")
    got = settle.flip(team, 200, opt=2)
    assert got["state"] == "wait" and "담당" in got["text"] and launches.calls == []
    assert TAG in _tags(team, TEAM)                    # 담당 PC 의 재개가 이 표식을 본다
    sent = [r["entity"] for r in team.execute("SELECT * FROM sync_outbox ORDER BY id")]
    assert sent.index("issue") < sent.index("decision_answer")        # 답보다 먼저 닿아야 답이 회차를 띄운다


# ---- 거절과 라우트 ----

def test_refusals(conn, launches):
    iid = _issue(conn)
    did = _decide(conn, iid)

    def code(d, **form):
        return decisions.handle_flip(d, {k: [str(v)] for k, v in form.items()})[0]
    assert code(did) == 400 and code(did, opt="넷") == 400 and code(did, opt=9) == 400 and code(did, opt="9" * 5000) == 400
    assert code(did, opt=2, q=3) == 404 and code(999999, opt=2) == 404
    assert code(did, opt=1) == 409                     # 이미 그 보기다
    person = tracker.add_decision(conn, iid, title="사람이 답한 것", body="", options=OPTS)
    assert code(person, opt=2) == 409                  # 아직 열려 있다
    tracker.answer_decision(conn, person, answer="1) 좁게", answer_opt=1, by="user")
    assert code(person, opt=2) == 409
    tracker.set_src("cli", "console", SID[:8])
    try:
        assert code(did, opt=2) == 403
    finally:
        tracker.clear_src()
    assert _flips(conn) == [] and launches.calls == []


def _post(lc, path, data):
    req = urllib.request.Request(lc.base + path, data=urllib.parse.urlencode(data).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.headers.get_content_type(), json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get_content_type(), json.loads(e.read())


def test_route_answers_json(conn, launches, posts, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok-20794")
    iid = _issue(conn)
    did = _decide(conn, iid)
    with LiveConsole() as lc:
        code, ctype, obj = _post(lc, f"/decisions/{did}/flip", {"token": "tok-20794", "opt": "2"})
        assert (code, ctype, obj["state"]) == (200, "application/json", "round") and set(obj) == {"state", "text", "href", "did"}
        code, ctype, obj = _post(lc, f"/decisions/{did}/flip", {"token": "틀림", "opt": "2"})
        assert (code, ctype) == (403, "application/json") and obj["error"]
        assert _post(lc, f"/decisions/{did}/flip", {"token": "tok-20794"})[0] == 400
    assert len(_flips(conn)) == 1
