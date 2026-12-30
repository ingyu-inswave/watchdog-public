"""비밀값을 청하는 카드와 값의 출입(이슈 #20726) — `secretask`. 값은 모두 `FAKE-` 로 시작하는 가짜다."""
import glob
import json
import os
import sqlite3
import threading
import urllib.parse

import pytest

import auth
import batch
import console
import decisions
import defaults
import issues
import migrate
import plainchat
import secretask
import secretstore
import team_fixture
import teampromote
import teampush
import teamschema
import tracker
from helpers import LiveConsole
from server_api_fixture import Running
from team_fixture import team_issue

TOKEN = "tok"
VALUE = "FAKE-pw-1234"
TYPED = "FAKE-typed-in-the-wrong-box"
WHY = "시험 DB 에 붙어 표를 센다"
OPTS = [tracker.SECRET_PUT_LABEL, tracker.SECRET_NO_LABEL]


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def woke(monkeypatch):
    """바깥 일을 막고 사람 화면에서 온 요청으로 심는다 → 재개를 부른 이슈 번호들."""
    out = []
    monkeypatch.setattr(batch, "push_new_decision", lambda *a, **kw: None)
    monkeypatch.setattr(batch, "resume_on_decision", lambda _c, iid, **kw: (out.append(iid), ("", ""))[1])
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    tracker.set_src("web", "POST /secret")
    yield out
    tracker.clear_src()


def _issue(conn, title="이슈"):
    return tracker.create(conn, title, size="S")


def _ask(conn, iid, name="DB_PW"):
    return secretask.ask(conn, iid, name, WHY)


def _slots():
    return secretstore.slots(secretask.root())


def _kind(conn, did):
    return secretask.state(conn, did)["kind"]


def _done(conn, iid):
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()


def _post(path, fields, hdrs=None):
    body = urllib.parse.urlencode({"token": TOKEN, **fields}, doseq=True).encode()
    with LiveConsole() as c:
        code, _h, page = c.request("POST", path, body=body,
                                   headers={"Content-Type": "application/x-www-form-urlencoded", **(hdrs or {})})
    return code, page


def _dump(conn):
    """DB 의 모든 표를 글로 — 온 글이 어디에도 안 남았는지 본다."""
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    return "\n".join(repr(tuple(r)) for n in names for r in conn.execute(f"SELECT * FROM \"{n}\""))


# ---- 카드 ------------------------------------------------------------------------

def test_card_has_two_options_and_no_status_quo(conn):
    iid = _issue(conn)
    did = _ask(conn, iid)
    row = tracker.get_decision(conn, did)
    assert row["title"] == "비밀값 넣기: DB_PW" and row["default_opt"] is None and not row["default_note"]
    assert json.loads(row["options"]) == OPTS and WHY in row["body"]
    conn.execute("UPDATE issue_decision SET options=? WHERE id=?",        # 옛 팀 서버가 붙여 돌려준 꼴
                 (json.dumps(OPTS + [tracker.STATUS_QUO_LABEL], ensure_ascii=False), did))
    conn.commit()
    assert tracker.decision_options(tracker.get_decision(conn, did)) == OPTS
    st = secretask.state(conn, did)
    assert (st["kind"], st["name"], st["why"], st["issue_id"], st["did"], st["info"]) == ("wait", "DB_PW", WHY, iid, did, None)
    assert [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith(tracker.DECISION_PREFIX)] == [row["body"]]


def test_state_of_other_decisions_is_none(conn):
    plain = tracker.add_decision(conn, _issue(conn), title="보통", body="", options=["가", "나"])
    assert secretask.state(conn, plain) is None and secretask.state(conn, 987654) is None
    assert secretask.fill(conn, plain, VALUE)[0] == secretask.decline(conn, plain)[0] == secretask.drop(conn, plain)[0] == 404
    assert _slots() == []


@pytest.mark.parametrize("why", ["고른다 1) 가 2) 나", "쓴다 기본값(답 없으면): 1", "가 — 나"])
def test_words_in_why_do_not_change_the_card(conn, why):
    did = secretask.ask(conn, _issue(conn), "DB_PW", why)
    row = tracker.get_decision(conn, did)
    assert tracker.decision_options(row) == OPTS and row["default_opt"] is None
    assert secretask.state(conn, did)["why"] == why and decisions.decision_model(row)["suggest"] is None


def test_same_name_open_card_is_reused(conn):
    iid = _issue(conn)
    did = _ask(conn, iid)
    assert _ask(conn, iid) == did and _ask(conn, iid, "OTHER") != did
    assert secretask.decline(conn, did)[0] == 200
    assert _ask(conn, iid) != did                                    # 답이 온 카드는 다시 쓰지 않는다


def test_route_asks_and_refuses(conn):
    iid = _issue(conn)
    hdrs = {"X-Watchdog-Src": "cli:issue-secret", "X-Watchdog-Session": "ab12cd34"}
    path = f"/issues/{iid}/secret-ask"
    code, page = _post(path, {"name": "DB_PW", "why": WHY}, hdrs)
    assert code == 200 and page.startswith(f"asked #{iid}.1")
    assert _post(path, {"name": "DB_PW", "why": WHY}, hdrs)[1].startswith(f"asked #{iid}.1")
    assert len(tracker.decisions(conn, iid)) == 1
    for bad in ({"name": "db_pw", "why": WHY}, {"name": "A" * 41, "why": WHY}, {"name": "A", "why": ""},
                {"name": "A", "why": "가" * 201}, {"name": "A", "why": "한 줄\n두 줄"}, {"name": TYPED, "why": WHY}):
        code, page = _post(path, bad, hdrs)
        assert code == 400 and TYPED not in page
    assert _post("/issues/999999/secret-ask", {"name": "A", "why": WHY}, hdrs)[0] == 404
    _done(conn, iid)
    assert _post(path, {"name": "A", "why": WHY}, hdrs)[0] == 409
    assert len(tracker.decisions(conn, iid)) == 1


def test_hand_written_card_is_refused(conn):
    text = f"[결정 필요] 비밀값 넣기: X — {WHY} — 1) {OPTS[0]} 2) {OPTS[1]}"
    assert any("issue-secret" in p for p in decisions.lint_decision(text))


# ---- 글로 온 답 --------------------------------------------------------------------

def test_answer_paths_refuse_and_store_nothing(conn):
    iid = _issue(conn)
    did = _ask(conn, iid)
    before = _dump(conn)
    for path, fields in ((f"/decisions/{did}/answer", {"text": TYPED}),
                         (f"/decisions/{did}/answer", {"opt": "1", "text": TYPED}),
                         (f"/issues/{iid}/decisions/answers", {"d": did, f"d{did}_text": TYPED}),
                         (f"/decisions/{did}/reopen", {"text": TYPED})):
        code, page = _post(path, fields)
        assert code == 409 and f"/secret/{did}" in page and TYPED not in page, path
    boundary = "x7"
    body = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{n}"{f}\r\n\r\n{v}\r\n' for n, f, v in (
        ("token", "", TOKEN), ("img", '; filename="a.txt"', TYPED))) + f"--{boundary}--\r\n"
    with LiveConsole() as c:
        assert c.request("POST", f"/decisions/{did}/answer", body=body.encode(),
                         headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})[0] == 409
    after = _dump(conn)
    assert TYPED not in after and tracker.get_decision(conn, did)["state"] == "open"
    assert len(tracker.logs(conn, iid)) == 1 and "issue_file" in before + "issue_file"
    assert conn.execute("SELECT COUNT(*) FROM issue_file").fetchone()[0] == 0


def test_mixed_bulk_answer_takes_the_others(conn):
    iid = _issue(conn)
    did = _ask(conn, iid)
    plain = tracker.add_decision(conn, iid, title="보통", body="", options=["가", "나"])
    code, obj, _loc = decisions.handle_answers(iid, {"d": [str(did), str(plain)], f"d{did}_text": TYPED, f"d{plain}_opt": "1"})
    assert code == 200 and obj["ok"] == [plain] and [f["id"] for f in obj["fail"]] == [did]
    code, obj, _loc = decisions.handle_accept_proposals(iid, {"d": [f"{did}:1"]})
    assert obj["ok"] == [] and tracker.get_decision(conn, did)["state"] == "open"


def test_reopen_of_an_answered_card_is_refused(conn):
    did = _ask(conn, _issue(conn))
    assert secretask.fill(conn, did, VALUE) == (200, "")
    assert decisions.handle_reopen(did, {})[0] == 409
    assert tracker.get_decision(conn, did)["state"] == "answered"


# ---- 넣기 ------------------------------------------------------------------------

def test_fill_answers_and_resumes(conn, woke):
    iid = _issue(conn)
    did = _ask(conn, iid)
    assert secretask.fill(conn, did, VALUE + "\r\n") == (200, "")
    row = tracker.get_decision(conn, did)
    assert row["state"] == "answered" and row["answer_opt"] == 1 and row["answered_by"] == "user"
    assert row["answer"] == f"값이 들어왔다 — watchdog secret-run {iid} DB_PW -- <명령> 으로 쓴다"
    assert tracker.page_answer_ok(tracker.decision_options(row), row["answer_opt"], row["answer"])
    assert woke == [iid]
    st = secretask.state(conn, did)
    assert st["kind"] == "in" and st["info"]["keep"] == "8h"
    assert secretask.take(conn, iid, "DB_PW", "psql -h x") == (200, {"value": VALUE})
    assert [u["cmd"] for u in secretask.state(conn, did)["info"]["uses"]] == ["psql"]


def test_keep_setting_is_fixed_when_filled(conn):
    assert [v for v, _l in defaults.spec("secret.keep").options] == list(secretstore.KEEP_SEC)
    iid = _issue(conn)
    did = _ask(conn, iid)
    tracker.setting_set(conn, "secret.keep", "once")
    secretask.fill(conn, did, VALUE)
    tracker.setting_set(conn, "secret.keep", "24h")
    assert secretask.take(conn, iid, "DB_PW", "psql")[0] == 200
    code, out = secretask.take(conn, iid, "DB_PW", "psql")
    assert code == 409 and "지워졌다" in out["error"] and _kind(conn, did) == "gone"


@pytest.mark.parametrize("raw", ["", "abc", "FAKE-\0-nul", "FAKE-" + "x" * 8192])
def test_bad_value_is_not_stored(conn, woke, raw):
    did = _ask(conn, _issue(conn))
    code, why = secretask.fill(conn, did, raw)
    assert code == 400 and "FAKE-" not in why
    assert _kind(conn, did) == "wait" and _slots() == [] and woke == []


def test_fill_on_closed_issue_stores_nothing(conn, woke):
    iid = _issue(conn)
    did = _ask(conn, iid)
    _done(conn, iid)
    assert _kind(conn, did) == "closed"
    assert secretask.fill(conn, did, VALUE)[0] == 409 and secretask.decline(conn, did)[0] == 409
    assert _slots() == [] and tracker.get_decision(conn, did)["state"] == "open" and woke == []


def test_issue_closed_between_check_and_store(conn, woke, monkeypatch):
    """값을 다듬는 사이 이슈가 닫혔다 — 답을 쓰는 거래 안에서 한 번 더 본다."""
    iid = _issue(conn)
    did = _ask(conn, iid)
    real = secretstore.clean

    def closing(raw):
        other = tracker.connect()
        _done(other, iid)
        other.close()
        return real(raw)
    monkeypatch.setattr(secretstore, "clean", closing)
    assert secretask.fill(conn, did, VALUE)[0] == 409
    assert _slots() == [] and tracker.get_decision(conn, did)["state"] == "open" and woke == []


def test_log_failure_after_the_answer_keeps_the_value(conn, woke, monkeypatch):
    iid = _issue(conn)
    did = _ask(conn, iid)

    def fail(*a, **kw):
        raise OSError("팀 서버에 못 닿았다")
    monkeypatch.setattr(decisions, "_answer_log", fail)
    assert secretask.fill(conn, did, VALUE) == (200, "") and woke == [iid] and _kind(conn, did) == "in"


@pytest.mark.parametrize("broken", ["answer", "put"])
def test_failure_leaves_neither_value_nor_answer(conn, woke, monkeypatch, broken):
    did = _ask(conn, _issue(conn))
    if broken == "answer":
        def fail(*a, **kw):
            raise tracker.sqlite3.OperationalError("disk I/O error")
        monkeypatch.setattr(tracker, "answer_decision", fail)
    else:
        def fail(*a, **kw):
            raise OSError("No space left")
        monkeypatch.setattr(secretstore, "put", fail)
    code, why = secretask.fill(conn, did, VALUE)
    assert code == 500 and VALUE not in why
    assert _slots() == [] and _kind(conn, did) == "wait" and woke == [] and not conn.in_transaction


def test_fill_twice_replaces_value_once_answered(conn, woke):
    iid = _issue(conn)
    did = _ask(conn, iid)
    secretask.fill(conn, did, VALUE)
    row = dict(tracker.get_decision(conn, did))
    assert secretask.fill(conn, did, "FAKE-second") == (200, "")
    assert dict(tracker.get_decision(conn, did)) == row and woke == [iid]
    assert secretask.take(conn, iid, "DB_PW", "psql")[1] == {"value": "FAKE-second"}


def test_two_people_fill_at_once(conn, woke):
    iid = _issue(conn)
    did = _ask(conn, iid)
    gate, out = threading.Barrier(2), []

    def one(v):
        c = tracker.connect()
        tracker.set_src("web", "t")
        gate.wait()
        out.append(secretask.fill(c, did, v))
        c.close()
    ts = [threading.Thread(target=one, args=(v,)) for v in ("FAKE-aaaa", "FAKE-bbbb")]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert out == [(200, ""), (200, "")] and woke == [iid]
    assert secretask.take(conn, iid, "DB_PW", "psql")[0] == 200


def test_gone_card_can_be_filled_again(conn, woke):
    iid = _issue(conn)
    did = _ask(conn, iid)
    secretask.fill(conn, did, VALUE)
    assert secretask.drop(conn, did) == (200, "") and _kind(conn, did) == "gone"
    code, out = secretask.take(conn, iid, "DB_PW", "psql")
    assert code == 409 and "지워졌다 — issue-secret 으로 다시 청한다" in out["error"]
    assert secretask.fill(conn, did, "FAKE-again") == (200, "") and woke == [iid]
    assert secretask.take(conn, iid, "DB_PW", "psql")[1] == {"value": "FAKE-again"}


def test_older_card_points_to_the_newer_one(conn):
    """꺼내기는 가장 최근 카드를 읽는다 — 옛 카드에 넣은 값은 아무도 못 쓴다."""
    iid = _issue(conn)
    old = _ask(conn, iid)
    secretask.fill(conn, old, VALUE)
    secretask.drop(conn, old)
    new = _ask(conn, iid)
    code, why = secretask.fill(conn, old, VALUE)
    assert code == 409 and f"/secret/{new}" in why and _slots() == []
    assert "아직 안 들어왔다" in secretask.take(conn, iid, "DB_PW", "psql")[1]["error"]


@pytest.mark.parametrize("kind, caller", [("cli", ""), ("web", "session"), ("direct", "")])
def test_session_cannot_fill(conn, woke, monkeypatch, kind, caller):
    did = _ask(conn, _issue(conn))
    secretask.fill(conn, did, VALUE)
    waiting = _ask(conn, _issue(conn))
    tracker.set_src(kind, "x")
    monkeypatch.setattr(auth._REQ, "caller", caller, raising=False)
    assert [secretask.fill(conn, waiting, VALUE)[0], secretask.decline(conn, waiting)[0], secretask.drop(conn, did)[0]] == [403] * 3
    assert len(_slots()) == 1 and _kind(conn, waiting) == "wait" and len(woke) == 1


# ---- 안 넣는다·꺼내기 ----------------------------------------------------------------

def test_decline_then_take_says_so(conn, woke):
    iid = _issue(conn)
    did = _ask(conn, iid)
    assert "아직 안 들어왔다" in secretask.take(conn, iid, "DB_PW", "psql")[1]["error"]
    assert secretask.decline(conn, did) == (200, "") and woke == [iid]
    row = tracker.get_decision(conn, did)
    assert _kind(conn, did) == "no" and tracker.page_answer_ok(tracker.decision_options(row), row["answer_opt"], row["answer"])
    code, out = secretask.take(conn, iid, "DB_PW", "psql")
    assert code == 409 and "사람이 안 넣기로 했다" in out["error"]
    code, why = secretask.fill(conn, did, VALUE)
    assert code == 409 and "다시 청" in why and _slots() == []
    assert secretask.decline(conn, did)[0] == 200 and woke == [iid]          # 두 번 눌러도 한 번이다


def test_decline_after_fill_is_refused(conn):
    did = _ask(conn, _issue(conn))
    secretask.fill(conn, did, VALUE)
    assert secretask.decline(conn, did)[0] == 409 and _kind(conn, did) == "in"


def test_take_unknown_name(conn):
    iid = _issue(conn)
    code, out = secretask.take(conn, iid, TYPED, "psql")
    assert code == 404 and TYPED not in out["error"]


def test_take_after_close_deletes(conn):
    iid = _issue(conn)
    did = _ask(conn, iid)
    secretask.fill(conn, did, VALUE)
    _done(conn, iid)
    assert secretask.take(conn, iid, "DB_PW", "psql")[0] == 409 and _slots() == []


def test_take_after_expiry(conn, monkeypatch):
    iid = _issue(conn)
    did = _ask(conn, iid)
    secretask.fill(conn, did, VALUE)
    now = secretstore.time.time()
    monkeypatch.setattr(secretstore.time, "time", lambda: now + 8 * 3600 + 1)
    assert "지워졌다" in secretask.take(conn, iid, "DB_PW", "psql")[1]["error"] and _slots() == []


# ---- 쓸어 지우기 --------------------------------------------------------------------

def test_sweep(conn, monkeypatch):
    kept, shut, old, gone = (_issue(conn) for _ in range(4))
    root = secretask.root()
    for i in (kept, shut, gone):
        secretask.fill(conn, _ask(conn, i), VALUE)
    tracker.setting_set(conn, "secret.keep", "1h")
    secretask.fill(conn, _ask(conn, old), VALUE)
    waiting = _ask(conn, kept, "WAITING")                             # 답이 안 적힌 채 남은 값(넣다가 콘솔이 죽었다)
    secretstore.put(root, secretask.row(conn, waiting)["slot"], VALUE, "8h")
    secretstore.put(root, secretstore.new_slot(), VALUE, "8h")        # 표에 없는 자리
    os.mkdir(os.path.join(root, "run-999999999-x"))
    _done(conn, shut)
    tracker.delete(conn, gone)
    assert conn.execute("SELECT 1 FROM secret_ask WHERE issue_id=?", (gone,)).fetchone() is None
    now = secretstore.time.time()
    monkeypatch.setattr(secretstore.time, "time", lambda: now + 3601)
    assert secretask.sweep(conn) == 6 and not conn.in_transaction
    assert len(_slots()) == 1 and secretask.take(conn, kept, "DB_PW", "psql")[0] == 200
    assert secretask.sweep(conn) == 0


def test_tick_sweeps():
    """tick 이 부른다 — 이슈를 닫는 길마다 걸지 않는 대신 여기 하나가 지운다."""
    src = open(os.path.join(os.path.dirname(secretask.__file__), "tick.py"), encoding="utf-8").read()
    assert "secretask.sweep(" in src


# ---- 번호가 바뀔 때 ------------------------------------------------------------------

def _seal(conn, old, new):
    """팀 올리기의 끝 상태 — 새 행, 결정 대응, 봉한 옛 번호, 옮긴 답."""
    migrate.ensure_map(conn)
    pairs = {}
    for d in tracker.decisions(conn, old):
        pairs[d["id"]] = real = tracker.add_decision(conn, new, title=d["title"], body=d["body"],
                                                     options=tracker.decision_options(d))
        migrate.map_put(conn, "decision", d["id"], real)
    conn.commit()
    migrate.seal_one(conn, old, new, f"/issues/{new}")
    teampromote.settle_moved(conn, old, new)
    return pairs


@pytest.mark.parametrize("moved", [True, False])
def test_moves_with_promote_and_renumber(conn, moved):
    """올린 뒤 옛 번호와 새 번호 어느 쪽으로 불러도 같다. 표 옮기기가 늦어도(`moved=False`) 값은 산다."""
    old, new = _issue(conn), _issue(conn)
    did, waits = _ask(conn, old), _ask(conn, old, "OTHER")
    secretask.fill(conn, did, VALUE)
    pairs = _seal(conn, old, new)
    if moved:
        teampromote._move_launch(conn, old, new)
        teampromote._move_launch(conn, old, new)                       # 여러 번 불러도 같다
        assert sorted(tuple(r) for r in conn.execute("SELECT did, issue_id FROM secret_ask")) == sorted(
            [(pairs[did], new), (pairs[waits], new)])
    assert secretask.sweep(conn) == 0
    for d in (did, pairs[did]) if moved else (did,):
        st = secretask.state(conn, d)
        assert (st["kind"], st["did"], st["issue_id"]) == ("in", pairs[did], new)
    assert secretask.fill(conn, waits, "FAKE-other") == (200, "")       # 옛 알림에서 연 화면
    row = tracker.get_decision(conn, pairs[waits])
    assert row["state"] == "answered" and f"secret-run {new} OTHER" in row["answer"]
    for i in (old, new):
        assert secretask.take(conn, i, "DB_PW", "psql")[0] == secretask.take(conn, i, "OTHER", "psql")[0] == 200


def test_temporary_number_becomes_the_server_number(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch)                                   # 못 닿는다 — 임시 번호로 선다
    team_fixture.joined(conn)
    team_issue(conn, 150, assignee="me", size="S")
    did = _ask(conn, 150)
    secretask.fill(conn, did, VALUE)
    r = dict(tracker.get_decision(conn, did))
    r.update(id=301, seq=1, options=tracker.decision_options(r), log_id=None)
    with teamschema.applying(conn, "t"):
        teampush.renumber_decision(conn, 150, did, r)
    assert [r["did"] for r in conn.execute("SELECT did FROM secret_ask")] == [301]
    assert secretask.row(conn, did)["did"] == 301 and _kind(conn, did) == "in"
    assert secretask.take(conn, 150, "DB_PW", "psql")[0] == 200


def test_carried_card_waits_in_the_followup(conn):
    old, kid = _issue(conn), _issue(conn)
    did = _ask(conn, old)
    assert issues._carry_decisions(conn, old, kid, tracker.unanswered_decisions(conn, old)) == 1
    (new,) = tracker.unanswered_decisions(conn, kid)
    assert _kind(conn, did) == "closed" and _kind(conn, new["id"]) == "wait"
    assert secretask.fill(conn, new["id"], VALUE) == (200, "")
    assert secretask.take(conn, kid, "DB_PW", "psql")[0] == 200


# ---- 새는 곳 ----------------------------------------------------------------------

def test_value_never_in_db(conn, monkeypatch, capfd):
    team_fixture.FakeApi(monkeypatch)
    team_fixture.joined(conn)
    team_issue(conn, 150, assignee="me", size="S")
    did = _ask(conn, 150)
    assert secretask.fill(conn, did, VALUE)[0] == 200 and secretask.take(conn, 150, "DB_PW", f"psql -p{VALUE}")[0] == 200
    assert not any("secret_ask" in r["entity"] for r in conn.execute("SELECT entity FROM sync_outbox"))
    paths = glob.glob(tracker.DB_PATH + "*")
    assert len(paths) >= 2                                               # 본 파일과 WAL
    for p in paths:
        with open(p, "rb") as f:
            assert VALUE.encode() not in f.read(), p
    assert VALUE not in "".join(capfd.readouterr())


# ---- 다른 관제소·팀 서버 ---------------------------------------------------------------

def test_elsewhere_without_local_row(conn):
    """다른 팀원의 관제소가 청한 카드 — 보기 글만 보고 알아보고, 글도 값도 안 받는다."""
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="비밀값 넣기: DB_PW", body="", options=OPTS)
    st = secretask.state(conn, did)
    assert (st["kind"], st["name"]) == ("elsewhere", "DB_PW")
    assert [secretask.fill(conn, did, VALUE)[0], secretask.drop(conn, did)[0]] == [409] * 2
    assert decisions.handle_answer(did, {"text": TYPED})[0] == 409
    assert _slots() == [] and tracker.get_decision(conn, did)["state"] == "open"
    assert secretask.take(conn, iid, "DB_PW", "psql")[0] == 404


def test_elsewhere_card_can_be_declined(conn, woke):
    """값이 오가지 않는 「안 넣는다」는 받는다 — 막으면 다른 관제소에서 옮겨 온 카드를 닫을 길이 없다."""
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="비밀값 넣기: DB_PW", body="", options=OPTS)
    assert secretask.state(conn, did)["declinable"]
    assert secretask.decline(conn, did) == (200, "") and woke == [iid]
    row = tracker.get_decision(conn, did)
    assert (row["state"], row["answer_opt"], row["answer"]) == ("answered", 2, tracker.SECRET_OUT)
    assert secretask.decline(conn, did) == (200, "") and woke == [iid]
    assert _kind(conn, did) == "no" and not secretask.state(conn, did)["declinable"]


def test_elsewhere_card_that_is_over_is_not_declined(conn, woke):
    closed = _issue(conn)
    did = tracker.add_decision(conn, closed, title="비밀값 넣기: DB_PW", body="", options=OPTS)
    _done(conn, closed)
    assert secretask.decline(conn, did)[0] == 409 and not secretask.state(conn, did)["declinable"]
    filled = tracker.add_decision(conn, _issue(conn), title="비밀값 넣기: DB_PW", body="", options=OPTS)
    conn.execute("UPDATE issue_decision SET state='answered', answer_opt=1, answer=? WHERE id=?", (tracker.SECRET_IN, filled))
    conn.commit()                                                     # 청한 관제소에서 값을 넣고 동기화된 꼴
    assert secretask.decline(conn, filled)[0] == 409 and not secretask.state(conn, filled)["declinable"] and woke == []


# ---- 다시 청하기 ------------------------------------------------------------------------

_ASK_HDRS = {"X-Watchdog-Src": "cli:issue-secret", "X-Watchdog-Session": "ab12cd34"}


def test_asking_again_keeps_a_usable_value_unless_told(conn):
    iid = _issue(conn)
    did = _ask(conn, iid)
    secretask.fill(conn, did, VALUE)
    path = f"/issues/{iid}/secret-ask"
    code, page = _post(path, {"name": "DB_PW", "why": WHY}, _ASK_HDRS)
    assert (code, page.strip()) == (200, f"asked #{iid}.1 — 이미 값이 들어 있다. 값이 틀렸으면 --again 으로 다시 청한다")
    assert len(tracker.decisions(conn, iid)) == 1 and secretask.take(conn, iid, "DB_PW", "psql")[1] == {"value": VALUE}
    code, page = _post(path, {"name": "DB_PW", "why": WHY, "again": "1"}, _ASK_HDRS)
    assert code == 200 and page.startswith(f"asked #{iid}.2") and "/secret/" in page
    assert _slots() == [] and _kind(conn, did) == "gone"             # 옛 값은 아무도 못 꺼내니 남기지 않는다
    assert _post(path, {"name": "DB_PW", "why": WHY, "again": "1"}, _ASK_HDRS)[1].startswith(f"asked #{iid}.2")
    assert len(tracker.decisions(conn, iid)) == 2                    # 값을 기다리는 카드는 --again 이어도 다시 쓴다


def _break_secret_ask(conn):
    conn.execute("CREATE TRIGGER boom BEFORE INSERT ON secret_ask BEGIN SELECT RAISE(ABORT, 'boom'); END")
    conn.commit()


def test_failed_new_card_keeps_the_old_value(conn):
    iid = _issue(conn)
    did = _ask(conn, iid)
    secretask.fill(conn, did, VALUE)
    _break_secret_ask(conn)
    with pytest.raises(sqlite3.Error):
        _ask(conn, iid)
    assert secretask.take(conn, iid, "DB_PW", "psql")[1] == {"value": VALUE}


def test_card_is_withdrawn_when_it_cannot_be_recorded(conn):
    """표에 없는 카드는 「다른 관제소가 청했다」로 읽혀 아무도 값을 못 넣는다 — 결정도 기록도 남기지 않는다."""
    iid = _issue(conn)
    _break_secret_ask(conn)
    with pytest.raises(sqlite3.Error):
        _ask(conn, iid)
    assert tracker.decisions(conn, iid) == [] and tracker.logs(conn, iid) == []


# ---- 닫기 거절문 ----------------------------------------------------------------------

def _fragment(conn):
    return tracker.create(conn, "조각", size="S", parent_id=tracker.create(conn, "큰 일", size="L", tags="조정"))


def _scoped(conn):
    return tracker.create(conn, "판", size="M", body=issues.apply_scope("본문", "- 한다\n- 안 한다: 밖"))


@pytest.mark.parametrize("make", [_fragment, _scoped], ids=["fragment", "scoped"])
def test_close_refusal_does_not_ask_to_type_a_secret(conn, make):
    """비밀값 카드만 남았으면 답을 명령줄에 옮겨 적는 길을 권하지 않는다 — 거기에 값을 붙이게 된다."""
    iid = make(conn)
    _ask(conn, iid)
    code, text = issues.handle_close_api(iid, "요약", no_report="시험")
    assert code == 409 and "issue-answer" not in text and "--via-session" not in text
    assert "① 결정이 아직" in text and "② 결정이 더는" in text and "③" not in text
    tracker.add_decision(conn, iid, title="보통", body="", options=["가", "나"])
    code, text = issues.handle_close_api(iid, "요약", no_report="시험")
    assert code == 409 and "--via-session" in text and "③ 결정이 더는" in text


def test_talk_carry_refusal_does_not_ask_to_type_a_secret(conn, monkeypatch):
    monkeypatch.setattr(plainchat, "kept_from", lambda c, kid, pending: list(pending))
    iid = _issue(conn)
    _ask(conn, iid)
    text = issues._talk_carry_refusal(conn, iid, 99, tracker.unanswered_decisions(conn, iid), "bin")
    assert "issue-answer" not in text and "issue-wait-decision" in text and "② 더는 필요 없으면" in text and "③" not in text
    tracker.add_decision(conn, iid, title="보통", body="", options=["가", "나"])
    assert "--via-session" in issues._talk_carry_refusal(conn, iid, 99, tracker.unanswered_decisions(conn, iid), "bin")


def test_server_refuses_free_answer():
    run = Running()
    try:
        a = run.api
        iid = a.new_issue()
        _c, _h, out = a.post(f"/issues/{iid}/decisions", {"title": "비밀값 넣기: X", "body": "", "options": OPTS})
        assert out["decision"]["options"] == OPTS or json.loads(out["decision"]["options"]) == OPTS
        path = f"/issues/{iid}/decisions/{out['decision']['seq']}/answer"
        for opt, text in ((None, TYPED), (1, OPTS[0]), (2, tracker.SECRET_IN), (1, tracker.SECRET_OUT), (3, tracker.SECRET_IN)):
            code, _h, bad = a.post(path, {"answer": text, "answer_opt": opt, "answered_by": "user"})
            assert (code, bad["error"]) == (422, "rejected") and TYPED not in json.dumps(bad, ensure_ascii=False)
        assert a.post(path, {"answer": f"{tracker.SECRET_IN} — 쓴다", "answer_opt": 1, "answered_by": "user"})[0] == 200
    finally:
        run.close()
