"""팀 콘솔 P4 Task 6 — 맥박 받기, 세션 기록 거울, 꺼짐 판정, 일 취소 라우트(이슈 #1159).

맥박 끝점과 취소 라우트는 진짜 소켓의 콘솔(`LiveConsole`)로 찌르고, 거울 잇기·꺼짐 판정·1분 검사는 함수를 직접
부른다(시각을 정해 줄 수 있어야 문턱을 잰다). 개인 모드에는 두 길 모두 없다(404, 지금과 같은 응답).
"""
import datetime
import json
import os
import socket
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import executor_api
import people
import sessowner
import sesstoken
import tracker
import work
from helpers import LiveConsole

TOKEN = "executor-beat-token"
# 맥박 답의 `pool` 칸 — 팀원 실행기·설정 없음의 기본(#1163)
POOL = {"five_hour_max": 80.0, "seven_day_max": 90.0, "off": [], "unattended": False}


def _guard(monkeypatch, lc):
    """밖으로 나가는 길(자식 프로세스·남의 소켓)을 막는다 — `test_executor_api` 의 픽스처와 같다."""
    def _no_proc(*a, **kw):
        raise OSError("executor beat: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"executor beat: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)


@pytest.fixture
def team_mode(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    tracker.connect().close()


@pytest.fixture
def team(monkeypatch, team_mode):
    lc = LiveConsole()
    _guard(monkeypatch, lc)
    with lc:
        yield lc


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    tracker.connect().close()
    lc = LiveConsole()
    _guard(monkeypatch, lc)
    with lc:
        yield lc


@pytest.fixture
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _executor(login="alice", name="laptop", role="member"):
    c = tracker.connect()
    try:
        uid = people.add(c, login, role=role)
        eid, tok = people.executor_new(c, uid, name)
    finally:
        c.close()
    return uid, eid, tok


def _call(lc, method, path, tok, body=None, headers=None):
    hdrs = dict(headers or {})
    if tok:
        hdrs["X-Watchdog-Token"] = tok
    raw = b""
    if body is not None:
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    status, _h, text = lc.request(method, path, headers=hdrs, body=raw)
    try:
        obj = json.loads(text)
    except ValueError:
        obj = text
    return status, obj


def _rows(sql, args=()):
    c = tracker.connect()
    try:
        return [dict(r) for r in c.execute(sql, args).fetchall()]
    finally:
        c.close()


def _sess(sid, id8, *, issue=7, work_id=None, live=True, **kw):
    return {"sid": sid, "id8": id8, "issue": issue, "work": work_id, "live": live,
            "state": "working", **kw}


def _done(eid, id8, issue=7, kind="launch"):
    """그 실행기가 그 세션(id8)을 띄웠다는 콘솔 장부 — `done` 이고 결과에 id8 인 일. 맥박의 id8·이슈는 이 일과 맞을 때만
    적힌다(머지 전 리뷰 C1). 기록 몫이 하듯 그 id8 을 그 실행기에 귀속한다(`sessowner`, 2회차 R2-C1). 일 번호를 돌려준다."""
    c = tracker.connect()
    try:
        wid = work.enqueue(c, kind, {"prompt": "p"}, executor_id=eid, issue_id=issue, requested_by="1")
        c.execute("UPDATE work SET state='done', result=? WHERE id=?", (json.dumps({"id8": id8}), wid))
        c.commit()
        sessowner.claim(c, id8, eid, work_id=wid)
    finally:
        c.close()
    return wid


def _stamp(base, sec):
    return (datetime.datetime.fromisoformat(base)
            + datetime.timedelta(seconds=sec)).isoformat(timespec="seconds")


BASE = "2026-10-20T12:00:00"


# ── 맥박 끝점 ─────────────────────────────────────────────────────────────

def test_beat_overwrites_session_status(team):
    _uid, eid, tok = _executor()
    wa, wb = _done(eid, "aaaa1111"), _done(eid, "bbbb2222")
    status, obj = _call(team, "POST", "/api/executor/beat", tok,
                        {"proto": 1, "sessions": [_sess("s-a", "aaaa1111", work_id=wa),
                                                  _sess("s-b", "bbbb2222", work_id=wb)]})
    assert status == 200 and obj == {"ok": True, "cancel": [], "pool": POOL}
    rows = _rows("SELECT sid, id8, executor_id, issue_id, data, received FROM session_status ORDER BY sid")
    assert [r["sid"] for r in rows] == ["s-a", "s-b"]
    assert all(r["executor_id"] == eid and r["issue_id"] == 7 and r["received"] for r in rows)
    assert json.loads(rows[0]["data"])["state"] == "working"
    assert _rows("SELECT last_beat FROM executor WHERE id=?", (eid,))[0]["last_beat"]

    status, obj = _call(team, "POST", "/api/executor/beat", tok,
                        {"proto": 1, "sessions": [_sess("s-b", "bbbb2222", work_id=wb, state="idle")]})
    assert status == 200
    rows = _rows("SELECT sid, data FROM session_status")
    assert [r["sid"] for r in rows] == ["s-b"]
    assert json.loads(rows[0]["data"])["state"] == "idle"


def test_beat_leaves_other_executors_rows(team):
    _u1, e1, t1 = _executor("alice", "one")
    _u2, _e2, t2 = _executor("bob", "two")
    assert _call(team, "POST", "/api/executor/beat", t1, {"sessions": [_sess("s-a", "aaaa1111")]})[0] == 200
    assert _call(team, "POST", "/api/executor/beat", t2, {"sessions": []})[0] == 200
    rows = _rows("SELECT sid, executor_id FROM session_status")
    assert rows == [{"sid": "s-a", "executor_id": e1}]


def test_beat_cannot_take_over_another_executors_session(team):
    """남의 실행기가 같은 sid 를 올려도 그 세션 행과 거울은 그대로다(리뷰 I1 의 탐침 재현).
    그 sid 만 건너뛰고 맥박의 나머지(자기 세션·자기 거울)는 받는다."""
    _u1, e1, t1 = _executor("alice", "one")
    _u2, e2, t2 = _executor("bob", "two")
    assert _call(team, "POST", "/api/executor/beat", t1,
                 {"sessions": [_sess("S1", "aaaa1111", issue=7)],
                  "transcripts": [{"sid": "S1", "offset": 0, "data": "alice-line\n"}]})[0] == 200
    before_row = _rows("SELECT * FROM session_status WHERE sid='S1'")
    before_mirror = _rows("SELECT * FROM transcript_mirror WHERE sid='S1'")
    assert before_row[0]["executor_id"] == e1 and before_mirror[0]["data"] == "alice-line\n"

    status, obj = _call(team, "POST", "/api/executor/beat", t2,
                        {"sessions": [_sess("S1", "bbbb2222", issue=9, live=False),
                                      _sess("S2", "bbbb3333", issue=9, work_id=_done(e2, "bbbb3333", issue=9))],
                         "transcripts": [{"sid": "S1", "offset": 11, "data": "forged\n"},
                                         {"sid": "S1", "offset": 999, "data": "forged\n"},
                                         {"sid": "S2", "offset": 0, "data": "bob-line\n"}]})
    assert status == 200 and obj == {"ok": True, "cancel": [], "pool": POOL}
    assert _rows("SELECT * FROM session_status WHERE sid='S1'") == before_row
    assert _rows("SELECT * FROM transcript_mirror WHERE sid='S1'") == before_mirror
    assert _rows("SELECT executor_id, issue_id FROM session_status WHERE sid='S2'") == [{"executor_id": e2, "issue_id": 9}]
    assert _rows("SELECT data FROM transcript_mirror WHERE sid='S2'") == [{"data": "bob-line\n"}]

    # 남의 실행기의 빈 목록은 alice 의 행을 지우지 않고, alice 는 제 행을 계속 고친다
    assert _call(team, "POST", "/api/executor/beat", t2, {"sessions": []})[0] == 200
    assert _rows("SELECT sid FROM session_status ORDER BY sid") == [{"sid": "S1"}]
    assert _call(team, "POST", "/api/executor/beat", t1,
                 {"sessions": [_sess("S1", "aaaa1111", issue=7, state="idle")],
                  "transcripts": [{"sid": "S1", "offset": 11, "data": "two\n"}]})[0] == 200
    (row,) = _rows("SELECT executor_id, data FROM session_status WHERE sid='S1'")
    assert row["executor_id"] == e1 and json.loads(row["data"])["state"] == "idle"
    assert _rows("SELECT data FROM transcript_mirror WHERE sid='S1'") == [{"data": "alice-line\ntwo\n"}]


def test_mirror_refuses_foreign_sid(conn, capsys):
    """거울 행이 아직 없어도 세션 행이 남의 것이면 거울을 만들지 않는다. 건너뛴 것은 stderr 한 줄."""
    conn.execute("INSERT INTO session_status(sid, id8, executor_id, issue_id, work_id, data, received)"
                 " VALUES ('S3', 'a', 'ex-a', 7, NULL, '{}', ?)", (BASE,))
    conn.commit()
    executor_api.mirror(conn, "ex-b", "S3", 0, "forged\n")
    assert _mirror(conn, "S3") is None
    executor_api.mirror(conn, "ex-a", "S3", 0, "mine\n")
    executor_api.mirror(conn, "ex-b", "S3", 5, "forged\n")
    m = _mirror(conn, "S3")
    assert m["data"] == "mine\n" and m["executor_id"] == "ex-a" and m["end_offset"] == 5
    err = capsys.readouterr().err
    assert err.count("S3") == 2 and "ex-b" in err


def test_beat_without_sessions_key_keeps_rows(team):
    """`sessions` 칸이 아예 없는 맥박은 세션 행과 토큰을 건드리지 않는다 — 빈 목록 `[]` 만이 「다 끝났다」다."""
    _uid, _eid, tok = _executor()
    assert _call(team, "POST", "/api/executor/beat", tok, {"sessions": [_sess("s-a", "aaaa1111")]})[0] == 200
    assert _call(team, "POST", "/api/executor/beat", tok, {"proto": 1})[0] == 200
    assert [r["sid"] for r in _rows("SELECT sid FROM session_status")] == ["s-a"]


def test_beat_413_over_1mb(team):
    _uid, _eid, tok = _executor()
    status, _h, body = team.request("POST", "/api/executor/beat",
                                    headers={"X-Watchdog-Token": tok,
                                             "Content-Length": str(1024 * 1024 + 1)})
    assert status == 413 and "error" in json.loads(body)
    # 64KB(기본 상한)를 넘고 1MB 안이면 받는다.
    big = {"transcripts": [{"sid": "s-big", "offset": 0, "data": "x" * 70000 + "\n"}] * 10}
    raw = json.dumps(big).encode()
    assert 64 * 1024 < len(raw) < 1024 * 1024
    status, obj = _call(team, "POST", "/api/executor/beat", tok, raw)
    assert status == 200, obj
    assert executor_api.max_bytes("/api/executor/beat") == 1024 * 1024
    assert executor_api.max_bytes("/api/executor/hello") == 64 * 1024


def test_beat_bad_shape_400_writes_nothing(team):
    _uid, eid, tok = _executor()
    for bad in ({"sessions": "x"}, {"sessions": [{"id8": "no-sid"}]},
                {"transcripts": [{"sid": "s", "offset": -1, "data": ""}]},
                {"transcripts": [{"sid": "s", "offset": 0, "data": 3}]},
                {"journal": [1]}, {"inbox": {"sid": "s"}}):
        status, obj = _call(team, "POST", "/api/executor/beat", tok, bad)
        assert status == 400, (bad, status, obj)
    assert _rows("SELECT * FROM session_status") == []
    assert _rows("SELECT last_beat FROM executor WHERE id=?", (eid,))[0]["last_beat"] == ""
    status, _obj = _call(team, "POST", "/api/executor/beat", tok, {"proto": 2})
    assert status == 409


def test_beat_marks_tokens_live(team):
    _uid, eid, tok = _executor()
    c = tracker.connect()
    try:
        sesstoken.issue(c, work_id=1, issue_id=7, user_id=None, executor_id=eid)
        sesstoken.issue(c, work_id=2, issue_id=8, user_id=None, executor_id=eid)
        sesstoken.bind_id8(c, 1, "aaaa1111")
        sesstoken.bind_id8(c, 2, "bbbb2222")
    finally:
        c.close()
    assert _call(team, "POST", "/api/executor/beat", tok,
                 {"sessions": [_sess("s-a", "aaaa1111", work_id=_done(eid, "aaaa1111")),
                               _sess("s-b", "bbbb2222", work_id=_done(eid, "bbbb2222"), live=False)]})[0] == 200
    rows = {r["id8"]: r["dies_at"] for r in _rows("SELECT id8, dies_at FROM session_token")}
    assert rows["aaaa1111"] == "" and rows["bbbb2222"] != ""


def test_beat_live_list_for_tokens_is_the_verified_one(team):
    """`mark_live` 는 걸러진 id8 으로 정산한다 — 장부로 확인 못 한 id8 은 「산 세션」이 아니라 토큰 유예가 풀리지
    않는다(머지 전 리뷰 C1 의 양 상태)."""
    _uid, eid, tok = _executor()
    c = tracker.connect()
    try:
        sesstoken.issue(c, work_id=1, issue_id=7, user_id=None, executor_id=eid)
        sesstoken.bind_id8(c, 1, "aaaa1111")
    finally:
        c.close()
    assert _call(team, "POST", "/api/executor/beat", tok, {"sessions": [_sess("s-a", "aaaa1111")]})[0] == 200
    assert _rows("SELECT dies_at FROM session_token")[0]["dies_at"] != ""


def test_beat_inbox_into_status(team):
    _uid, _eid, tok = _executor()
    assert _call(team, "POST", "/api/executor/beat", tok,
                 {"sessions": [_sess("s-a", "aaaa1111")],
                  "inbox": [{"sid": "s-a", "delivered": ["m1", "m2"], "where": {"cwd": "/w"}},
                            {"sid": "s-unknown", "delivered": ["m9"]}]})[0] == 200
    (row,) = _rows("SELECT data FROM session_status")
    assert json.loads(row["data"])["inbox"] == {"delivered": ["m1", "m2"], "where": {"cwd": "/w"}}


def test_beat_accepts_accounts_without_storing(team):
    _uid, _eid, tok = _executor()
    status, obj = _call(team, "POST", "/api/executor/beat", tok, {"accounts": [{"a": 1}]})
    assert status == 200 and obj == {"ok": True, "cancel": [], "pool": POOL}


# ── 맥박 `slots`(팀 콘솔 P5, 하위 설계 4 의 9.4) ──────────────────────────────────

def test_beat_slots_stored(team):
    """맥박의 `slots` 는 `executor.slots`(JSON)·`slots_at`(콘솔이 받은 시각)에 덮어쓴다. 빈 목록도 덮어쓰고(팀원 실행기),
    칸이 없는 맥박은 건드리지 않는다. 목록이 아니면 400 이고 아무것도 안 쓴다."""
    _uid, eid, tok = _executor()
    rows = [{"line": "slot1  8181  feat/a  alice"}, {"line": "slot2  8182  feat/b  bob"}]
    assert _call(team, "POST", "/api/executor/beat", tok, {"slots": rows})[0] == 200
    (got,) = _rows("SELECT slots, slots_at, last_beat FROM executor WHERE id=?", (eid,))
    assert json.loads(got["slots"]) == rows and got["slots_at"] == got["last_beat"] != ""
    assert _call(team, "POST", "/api/executor/beat", tok, {"proto": 1})[0] == 200
    assert json.loads(_rows("SELECT slots FROM executor WHERE id=?", (eid,))[0]["slots"]) == rows
    assert _call(team, "POST", "/api/executor/beat", tok, {"slots": []})[0] == 200
    assert json.loads(_rows("SELECT slots FROM executor WHERE id=?", (eid,))[0]["slots"]) == []
    for bad in ({"slots": "x"}, {"slots": [1]}):
        assert _call(team, "POST", "/api/executor/beat", tok, bad)[0] == 400
    assert json.loads(_rows("SELECT slots FROM executor WHERE id=?", (eid,))[0]["slots"]) == []


class _NoClient:
    def beat(self, body):
        raise AssertionError("맥박을 보내지 않는다")


def test_member_executor_sends_empty_slots(tmp_path, monkeypatch):
    """`executor.toml` 에 `slots_cmd` 가 없으면(팀원 실행기, 기본) 맥박 `slots` 는 빈 목록이고 명령을 안 돈다."""
    import executor
    import executor_beat

    def _no_run(*a, **kw):
        raise AssertionError("슬롯 명령을 돌리면 안 된다")
    monkeypatch.setattr(executor_beat.subprocess, "run", _no_run)
    monkeypatch.setattr(executor_beat, "tmux_attached", lambda run=None: None)
    conf = {"console": "https://h.example/watchdog", "token": "wde_x", "max_sessions": 2, "repos": {}}
    conf.update({k: v for k, v in config.executor_conf(text="").items() if k not in conf})
    assert conf["slots_cmd"] == ""
    d = executor.Daemon(conf, client=_NoClient(), journal=executor.Journal(str(tmp_path / "j.jsonl")))
    assert d.beat_body()["slots"] == []


def test_malformed_slots_cmd_keeps_the_rest_of_the_beat(tmp_path, monkeypatch):
    """짝이 안 맞는 따옴표 같은 깨진 `slots_cmd` 는 슬롯만 비운다 — 맥박의 `sessions` 등은 그대로 싣는다(대체 본문 아님)."""
    import executor
    import executor_beat
    monkeypatch.setattr(executor_beat, "_SLOTS_MEMO", {})
    monkeypatch.setattr(executor_beat, "tmux_attached", lambda run=None: None)
    assert executor_beat.slots('bin/dev-ls "unbalanced', now=1.0) == []
    conf = {"console": "https://h.example/watchdog", "token": "wde_x", "max_sessions": 2, "repos": {}}
    conf.update({k: v for k, v in config.executor_conf(text="").items() if k not in conf})
    conf["slots_cmd"] = 'bin/dev-ls "unbalanced'
    d = executor.Daemon(conf, client=_NoClient(), journal=executor.Journal(str(tmp_path / "j.jsonl")))
    body = d.beat_body()
    assert body["sessions"] == [] and body["slots"] == [] and "transcripts" in body and "inbox" in body


def test_shared_executor_slots_once_a_minute(monkeypatch):
    """`slots_cmd` 가 있으면(공용 실행기) 그 출력을 슬롯 칸으로 — 줄마다 `{"line"}`, JSON 객체 목록이면 그대로. 1분에
    한 번만 다시 잰다(그 사이 맥박은 앞 값). 실패하면 앞 값을 둔다."""
    import executor_beat
    monkeypatch.setattr(executor_beat, "_SLOTS_MEMO", {})
    runs = []

    def fake(argv, **kw):
        runs.append(argv)
        out = "" if len(runs) < 3 else '[{"slot": "s1", "port": 8181}]'
        if len(runs) == 1:
            out = "NAME PORT BRANCH OWNER\nslot1 8181 feat/a alice\n\n"
        if len(runs) == 2:
            raise OSError("없는 명령")
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")
    monkeypatch.setattr(executor_beat.subprocess, "run", fake)
    first = executor_beat.slots("bin/dev-ls --running", now=100.0)
    assert first == [{"line": "NAME PORT BRANCH OWNER"}, {"line": "slot1 8181 feat/a alice"}]
    assert runs == [["bin/dev-ls", "--running"]]
    assert executor_beat.slots("bin/dev-ls --running", now=159.0) == first and len(runs) == 1
    assert executor_beat.slots("bin/dev-ls --running", now=160.0) == first and len(runs) == 2   # 실패 — 앞 값
    assert executor_beat.slots("bin/dev-ls --running", now=200.0) == first and len(runs) == 2   # 실패도 1분 쉰다
    assert executor_beat.slots("bin/dev-ls --running", now=221.0) == [{"slot": "s1", "port": 8181}]
    assert executor_beat.slots("", now=999.0) == [] and len(runs) == 3


def test_journal_settles_uncertain(team):
    uid, eid, tok = _executor()
    c = tracker.connect()
    try:
        wid = work.enqueue(c, "stop", {"sid": "s"}, executor_id=eid, requested_by=str(uid))
        work.lease(c, eid, free=1)
        work.expire(c, executor_id=eid, now="2999-01-01T00:00:00")
    finally:
        c.close()
    assert _rows("SELECT state FROM work WHERE id=?", (wid,))[0]["state"] == "uncertain"
    status, obj = _call(team, "POST", "/api/executor/beat", tok,
                        {"journal": [{"work": wid, "state": "done", "result": {"out": "stopped"}}]})
    assert status == 200 and obj == {"ok": True, "cancel": [], "pool": POOL}
    row = _rows("SELECT state, result FROM work WHERE id=?", (wid,))[0]
    assert row["state"] == "done"
    assert json.loads(row["result"]) == {"out": "stopped", "settled": "journal"}


def test_journal_bad_entries_skipped_and_cancelled_listed(team):
    uid, eid, tok = _executor()
    _u2, e2, _t2 = _executor("bob", "other")
    c = tracker.connect()
    try:
        cancelled = work.enqueue(c, "stop", {"sid": "s"}, executor_id=eid, requested_by=str(uid))
        work.lease(c, eid, free=1)
        work.expire(c, executor_id=eid, now="2999-01-01T00:00:00")
        work.cancel(c, cancelled, by=str(uid))
        theirs = work.enqueue(c, "stop", {"sid": "t"}, executor_id=e2, requested_by=str(uid))
    finally:
        c.close()
    status, obj = _call(team, "POST", "/api/executor/beat", tok,
                        {"journal": [{"work": cancelled, "state": "uncertain", "result": {}},
                                     {"work": theirs, "state": "done", "result": {}},
                                     {"work": 99999, "state": "done", "result": {}},
                                     {"work": cancelled, "state": "bogus", "result": {}}]})
    assert status == 200 and obj == {"ok": True, "cancel": [cancelled], "pool": POOL}
    assert _rows("SELECT state FROM work WHERE id=?", (cancelled,))[0]["state"] == "cancelled"
    assert _rows("SELECT state FROM work WHERE id=?", (theirs,))[0]["state"] == "queued"
    # 「시작」만 적힌 줄(uncertain)은 취소를 뒤집지 않아 `cancel` 에 실린다. 실제 끝(done)이 오면 그 결과로 푼다
    # (`work._settle_cancelled`, 하위 설계 2 의 3.4 — Task 11) — 그때는 `cancel` 에 싣지 않는다(장부가 세션을 지킨다).
    status, obj = _call(team, "POST", "/api/executor/beat", tok,
                        {"journal": [{"work": cancelled, "state": "done", "result": {}}]})
    assert status == 200 and obj == {"ok": True, "cancel": [], "pool": POOL}
    assert _rows("SELECT state FROM work WHERE id=?", (cancelled,))[0]["state"] == "done"


# ── 세션 기록 거울 ────────────────────────────────────────────────────────

def _mirror(conn, sid):
    r = conn.execute("SELECT * FROM transcript_mirror WHERE sid=?", (sid,)).fetchone()
    return dict(r) if r is not None else None


def test_mirror_append_and_trim(conn):
    eid = "ex-1"
    parts = ['{"a":1}\n', '{"b":"가나"}\n', '{"c":3}\n']
    off = 0
    for p in parts:
        executor_api.mirror(conn, eid, "s-1", off, p)
        off += len(p.encode("utf-8"))
    m = _mirror(conn, "s-1")
    assert m["data"] == "".join(parts) and m["end_offset"] == off and m["gap"] == 0
    assert m["executor_id"] == eid and m["updated"]

    line = "y" * 99 + "\n"                          # 100바이트 줄 6144개 = 600KB
    big = line * 6144
    executor_api.mirror(conn, eid, "s-1", off, big)
    full = "".join(parts) + big
    m = _mirror(conn, "s-1")
    assert len(m["data"].encode("utf-8")) <= 512 * 1024
    assert full.endswith(m["data"])
    assert full[len(full) - len(m["data"]) - 1] == "\n"      # 첫 글자가 줄의 시작이다
    assert m["end_offset"] == off + len(big.encode("utf-8")) and m["gap"] == 0


def test_mirror_trim_on_odd_boundary(conn):
    """잘린 자리가 줄 한가운데면 다음 줄 시작까지 버린다 — 반쪽 줄은 거울에 없다."""
    text = "".join(f"{i:07d}" + "z" * 1000 + "\n" for i in range(600))
    executor_api.mirror(conn, "ex-1", "s-2", 0, text)
    data = _mirror(conn, "s-2")["data"]
    assert len(data.encode()) <= 512 * 1024
    assert text.endswith(data) and text[len(text) - len(data) - 1] == "\n"
    assert data[:7].isdigit()


def test_mirror_gap_on_offset_mismatch(conn):
    executor_api.mirror(conn, "ex-1", "s-1", 0, "one\n")
    executor_api.mirror(conn, "ex-1", "s-1", 100, "far\n")     # 4 를 기대했는데 100 — 중간이 비었다
    m = _mirror(conn, "s-1")
    assert m["gap"] == 1 and m["data"] == "far\n" and m["end_offset"] == 104
    executor_api.mirror(conn, "ex-1", "s-1", 104, "next\n")
    m = _mirror(conn, "s-1")
    assert m["gap"] == 1 and m["data"] == "far\nnext\n" and m["end_offset"] == 109
    executor_api.mirror(conn, "ex-1", "s-new", 50, "mid\n")    # 첫 증분이 0 이 아니면 앞이 빈 것이다
    assert _mirror(conn, "s-new")["gap"] == 1


def test_mirror_resend_is_idempotent(conn):
    """응답을 못 받은 실행기가 같은 증분을 다시 보내도 거울은 그대로다(겹친 앞부분은 버리고 뒤만 잇는다)."""
    executor_api.mirror(conn, "ex-1", "s-1", 0, "a\n")
    executor_api.mirror(conn, "ex-1", "s-1", 2, "b\n")
    executor_api.mirror(conn, "ex-1", "s-1", 2, "b\n")          # 같은 것을 또
    m = _mirror(conn, "s-1")
    assert m["data"] == "a\nb\n" and m["end_offset"] == 4 and m["gap"] == 0
    executor_api.mirror(conn, "ex-1", "s-1", 0, "a\n")          # 더 앞의 것을 또 — 끝 자리가 뒤로 가지 않는다
    m = _mirror(conn, "s-1")
    assert m["data"] == "a\nb\n" and m["end_offset"] == 4 and m["gap"] == 0
    executor_api.mirror(conn, "ex-1", "s-1", 2, "b\nc\n")       # 앞 증분과 겹치고 더 길다
    m = _mirror(conn, "s-1")
    assert m["data"] == "a\nb\nc\n" and m["end_offset"] == 6 and m["gap"] == 0


def test_mirror_line_longer_than_window_sets_gap(conn):
    """남길 512KB 안에 줄바꿈이 없으면(한 줄이 512KB 보다 길다) 거울 앞이 줄 시작이 아니다 — gap=1 로 알린다."""
    executor_api.mirror(conn, "ex-1", "s-1", 0, "a\n")
    long = "x" * (600 * 1024)
    executor_api.mirror(conn, "ex-1", "s-1", 2, long)
    m = _mirror(conn, "s-1")
    assert m["gap"] == 1 and m["end_offset"] == 2 + len(long)
    executor_api.mirror(conn, "ex-1", "s-1", 2 + len(long), "tail\nnext\n")
    m = _mirror(conn, "s-1")
    assert m["gap"] == 1 and m["data"].endswith("next\n")


def test_mirror_resend_with_different_bytes_is_gap(conn):
    """재전송 자리의 겹친 바이트가 저장된 것과 다르면(파일이 바뀌었다) 잇지 않고 gap 으로 다시 시작한다."""
    executor_api.mirror(conn, "ex-1", "s-1", 0, "a\n")
    executor_api.mirror(conn, "ex-1", "s-1", 2, "b\n")
    executor_api.mirror(conn, "ex-1", "s-1", 2, "X\nc\n")      # 2..4 가 "b\n" 이 아니다
    m = _mirror(conn, "s-1")
    assert m["gap"] == 1 and m["data"] == "X\nc\n" and m["end_offset"] == 6

    executor_api.mirror(conn, "ex-1", "s-2", 0, "a\n")
    executor_api.mirror(conn, "ex-1", "s-2", 2, "b\n")
    executor_api.mirror(conn, "ex-1", "s-2", 0, "Z\n")          # 다 겹치는데 다르다
    m = _mirror(conn, "s-2")
    assert m["gap"] == 1 and m["data"] == "Z\n" and m["end_offset"] == 2


def test_mirror_resend_matching_tail_after_trim_splices(conn):
    """잘려 나간 앞쪽과 겹치는 재전송은 남은 부분만 대조한다 — 맞으면 잇는다."""
    line = "y" * 99 + "\n"
    big = line * 6144                                   # 600KB, 거울은 뒤 512KB 만
    executor_api.mirror(conn, "ex-1", "s-1", 0, big)
    end = len(big)
    resend = big + "z\n"                                # 처음부터 다시 + 새 줄 하나
    executor_api.mirror(conn, "ex-1", "s-1", 0, resend)
    m = _mirror(conn, "s-1")
    assert m["gap"] == 0 and m["end_offset"] == end + 2 and m["data"].endswith(line + "z\n")


def test_beat_transcripts_reach_mirror(team):
    _uid, eid, tok = _executor()
    assert _call(team, "POST", "/api/executor/beat", tok,
                 {"transcripts": [{"sid": "s-a", "offset": 0, "data": "l1\n"}]})[0] == 200
    assert _call(team, "POST", "/api/executor/beat", tok,
                 {"transcripts": [{"sid": "s-a", "offset": 3, "data": "l2\n"}]})[0] == 200
    (m,) = _rows("SELECT * FROM transcript_mirror")
    assert m["data"] == "l1\nl2\n" and m["executor_id"] == eid and m["end_offset"] == 6


# ── 꺼짐 판정 ─────────────────────────────────────────────────────────────

def test_state_thresholds():
    row = {"last_beat": BASE, "bye_at": ""}
    assert executor_api.state_of(row, _stamp(BASE, 44)) == "online"
    assert executor_api.state_of(row, _stamp(BASE, 45)) == "online"
    assert executor_api.state_of(row, _stamp(BASE, 46)) == "suspect"
    assert executor_api.state_of(row, _stamp(BASE, 180)) == "suspect"
    assert executor_api.state_of(row, _stamp(BASE, 181)) == "offline"
    assert executor_api.state_of({"last_beat": BASE, "bye_at": _stamp(BASE, 5)}, _stamp(BASE, 6)) == "offline"
    assert executor_api.state_of({"last_beat": BASE, "bye_at": BASE}, _stamp(BASE, 1)) == "offline"
    # bye 뒤에 맥박이 다시 오면(재기동) 그 맥박이 이긴다.
    assert executor_api.state_of({"last_beat": _stamp(BASE, 10), "bye_at": BASE}, _stamp(BASE, 11)) == "online"
    assert executor_api.state_of({"last_beat": "", "bye_at": ""}, BASE) == "offline"


def _set_beat(conn, eid, at):
    conn.execute("UPDATE executor SET last_beat=?, bye_at='' WHERE id=?", (at, eid))
    conn.commit()


def _status_row(conn, eid, sid="s-a", live=True):
    conn.execute("INSERT OR REPLACE INTO session_status(sid,id8,executor_id,issue_id,work_id,data,received)"
                 " VALUES(?,?,?,?,?,?,?)", (sid, "aaaa1111", eid, 7, None,
                                            json.dumps({"sid": sid, "live": live}), BASE))
    conn.commit()


def _watch_fail(conn):
    return [dict(r) for r in conn.execute(
        "SELECT title, user_id FROM notification WHERE kind='watch_fail' ORDER BY id").fetchall()]


def test_offline_notifies_once(team_mode, conn):
    uid, eid, _tok = _executor()
    _set_beat(conn, eid, BASE)
    _status_row(conn, eid)
    assert executor_api.sweep(conn, now=_stamp(BASE, 100)) == []         # 의심일 뿐
    assert executor_api.sweep(conn, now=_stamp(BASE, 200)) == [eid]
    assert executor_api.sweep(conn, now=_stamp(BASE, 260)) == []
    notes = _watch_fail(conn)
    assert len(notes) == 1 and notes[0]["user_id"] == uid and eid in notes[0]["title"]
    assert conn.execute("SELECT offline_noted FROM executor WHERE id=?", (eid,)).fetchone()[0] == BASE

    _set_beat(conn, eid, _stamp(BASE, 300))                              # 다시 붙었다
    assert executor_api.sweep(conn, now=_stamp(BASE, 310)) == []
    assert executor_api.sweep(conn, now=_stamp(BASE, 500)) == [eid]      # 또 꺼졌다
    assert executor_api.sweep(conn, now=_stamp(BASE, 560)) == []
    assert len(_watch_fail(conn)) == 2


def test_offline_without_sessions_or_queue_is_silent(team_mode, conn):
    _uid, eid, _tok = _executor()
    _set_beat(conn, eid, BASE)
    _status_row(conn, eid, live=False)                                   # 끝난 세션뿐
    assert executor_api.sweep(conn, now=_stamp(BASE, 200)) == []
    assert _watch_fail(conn) == []
    work.enqueue(conn, "stop", {"sid": "s"}, executor_id=eid, requested_by="1")
    assert executor_api.sweep(conn, now=_stamp(BASE, 260)) == [eid]      # 대기 일이 있으면 알린다


def test_offline_with_work_in_flight_notifies(team_mode, conn):
    """임대된 채 꺼진 일(배치 plugin_job·command 따위)은 기록 몫이 안 불려 배치 화면에 「queued #N」 이 남는다 —
    그 실행기의 꺼짐 알림이 「확인 불가 일」로 세어 사람에게 닿는다(Task 7 carry). 같은 검사에서 그 일은
    `uncertain` 으로 내려간다."""
    _uid, eid, _tok = _executor()
    _set_beat(conn, eid, BASE)
    wid = work.enqueue(conn, "plugin_job", {"plugin": "p", "job": "j"}, executor_id=eid, requested_by="1")
    work.lease(conn, eid, free=0, now=BASE)
    assert executor_api.sweep(conn, now=_stamp(BASE, 200)) == [eid]
    (body,) = [r[0] for r in conn.execute("SELECT body FROM notification WHERE kind='watch_fail'")]
    assert "확인 불가 일 1" in body and "대기 일 0" in body
    assert conn.execute("SELECT state FROM work WHERE id=?", (wid,)).fetchone()[0] == "uncertain"


def test_offline_counts_work_already_dropped_to_uncertain(team_mode, conn):
    """운영의 보통 순서 — 1분 검사 ③ 이 임대 만료(60~120초)로 먼저 `uncertain` 으로 내리고, 3분 뒤 ① 이 보는
    것은 `uncertain` 이다. 그래도 이번 꺼짐에 걸린 일이라 「확인 불가 일」로 센다."""
    _uid, eid, _tok = _executor()
    _set_beat(conn, eid, BASE)
    wid = work.enqueue(conn, "plugin_job", {"plugin": "p", "job": "j"}, executor_id=eid, requested_by="1")
    work.lease(conn, eid, free=0, now=BASE)
    assert executor_api.sweep(conn, now=_stamp(BASE, 90)) == []              # suspect — 아직 꺼짐이 아니다
    assert conn.execute("SELECT state FROM work WHERE id=?", (wid,)).fetchone()[0] == "uncertain"
    assert executor_api.sweep(conn, now=_stamp(BASE, 200)) == [eid]
    (body,) = [r[0] for r in conn.execute("SELECT body FROM notification WHERE kind='watch_fail'")]
    assert "확인 불가 일 1" in body


def test_offline_ignores_stale_uncertain_work(team_mode, conn):
    """끝내 풀리지 않은 몇 주 묵은 확인 불가 일은 이번 꺼짐에 걸린 일이 아니다 — 마지막 맥박 때 임대가 이미
    지났으면 세지 않는다. 그런 일 하나만 있는 실행기는 꺼질 때마다 알리지 않는다."""
    _uid, eid, _tok = _executor()
    old = _stamp(BASE, -21 * 86400)
    work.enqueue(conn, "plugin_job", {"plugin": "p", "job": "j"}, executor_id=eid, requested_by="1")
    work.lease(conn, eid, free=0, now=old)
    work.expire(conn, executor_id=eid, now=_stamp(old, 120))
    assert conn.execute("SELECT state FROM work WHERE executor_id=?", (eid,)).fetchone()[0] == "uncertain"
    _set_beat(conn, eid, BASE)
    assert executor_api.sweep(conn, now=_stamp(BASE, 200)) == []
    assert _watch_fail(conn) == []


def test_offline_shared_executor_notifies_admins(team_mode, conn):
    _uid, eid, _tok = _executor("bot", "shared")
    admin = people.add(conn, "root", role="admin")
    conn.execute("UPDATE executor SET unattended=1 WHERE id=?", (eid,))
    conn.commit()
    _set_beat(conn, eid, BASE)
    _status_row(conn, eid)
    assert executor_api.sweep(conn, now=_stamp(BASE, 200)) == [eid]
    (note,) = _watch_fail(conn)
    assert note["user_id"] == admin


def test_offline_executor_keeps_sessions_unknown(team_mode, conn):
    _uid, eid, _tok = _executor()
    _set_beat(conn, eid, BASE)
    _status_row(conn, eid)
    tok_hash = sesstoken._hash(sesstoken.issue(conn, work_id=1, issue_id=7, user_id=None, executor_id=eid))
    sesstoken.bind_id8(conn, 1, "aaaa1111")
    executor_api.sweep(conn, now=_stamp(BASE, 400))
    executor_api.sweep(conn, now=_stamp(BASE, 4000))
    assert executor_api.state_of(dict(conn.execute("SELECT * FROM executor WHERE id=?", (eid,)).fetchone()),
                                 _stamp(BASE, 4000)) == "offline"
    (row,) = conn.execute("SELECT sid, data FROM session_status").fetchall()
    assert row["sid"] == "s-a" and json.loads(row["data"])["live"] is True
    assert conn.execute("SELECT dies_at FROM session_token WHERE hash=?", (tok_hash,)).fetchone()[0] == ""


def test_chat_cancelled_after_30min(team_mode, conn):
    _uid, eid, _tok = _executor()
    _set_beat(conn, eid, BASE)
    old = work.enqueue(conn, "chat", {"text": "hi"}, executor_id=eid, requested_by="1")
    fresh = work.enqueue(conn, "chat", {"text": "yo"}, executor_id=eid, requested_by="1")
    stop = work.enqueue(conn, "stop", {"sid": "s"}, executor_id=eid, requested_by="1")
    conn.execute("UPDATE work SET created=? WHERE id IN (?, ?)", (BASE, old, stop))
    conn.execute("UPDATE work SET created=? WHERE id=?", (_stamp(BASE, 1000), fresh))
    conn.commit()
    executor_api.sweep(conn, now=_stamp(BASE, 1801))
    states = {r["id"]: (r["state"], r["result"]) for r in conn.execute("SELECT id, state, result FROM work")}
    assert states[old][0] == "cancelled" and json.loads(states[old][1]) == {"reason": "undelivered"}
    assert states[fresh][0] == "queued"
    assert states[stop][0] == "queued"                                   # 대기열은 기한 없이 기다린다


def test_sweep_expires_remote_leases_only(team_mode, conn):
    _uid, eid, _tok = _executor()
    remote = work.enqueue(conn, "stop", {"sid": "s"}, executor_id=eid, requested_by="1")
    work.lease(conn, eid, free=1, now=BASE)
    conn.execute("INSERT INTO work(executor_id,kind,payload,state,priority,lease_until,created,updated)"
                 " VALUES('local','diff','{}','started',0,?,?,?)", (BASE, BASE, BASE))
    conn.commit()
    executor_api.sweep(conn, now=_stamp(BASE, 120))
    states = dict(conn.execute("SELECT executor_id, state FROM work").fetchall())
    assert states == {eid: "uncertain", "local": "started"}
    assert remote


# ── 일 취소(확인 불가 풀기·대기 취소) ─────────────────────────────────────

def _login(conn, login, role):
    uid = people.add(conn, login, role=role)
    cookie, csrf = auth.login_start(conn, uid, ip="127.0.0.1", ua="t")
    return uid, {"Cookie": f"{auth.COOKIE}={cookie}", "X-Watchdog-Token": csrf}


def test_cancel_route_requester_or_admin(team):
    c = tracker.connect()
    try:
        mia, mia_h = _login(c, "mia", "member")
        _bob, bob_h = _login(c, "bob", "member")
        _ada, ada_h = _login(c, "ada", "admin")
        eid, _t = people.executor_new(c, mia, "box")
        w1 = work.enqueue(c, "launch", {"prompt": "p"}, executor_id=eid, requested_by=str(mia))
        w2 = work.enqueue(c, "launch", {"prompt": "q"}, executor_id=eid, requested_by=str(mia))
        w3 = work.enqueue(c, "stop", {"sid": "s"}, executor_id=eid, requested_by=str(mia))
    finally:
        c.close()
    status, obj = _call(team, "POST", f"/api/work/{w1}/cancel", "", headers=bob_h)
    assert status == 403 and "error" in obj
    assert _rows("SELECT state FROM work WHERE id=?", (w1,))[0]["state"] == "queued"
    status, obj = _call(team, "POST", f"/api/work/{w1}/cancel", "", headers=mia_h)
    assert status == 200 and obj == {"ok": True, "state": "cancelled"}
    row = _rows("SELECT state, result FROM work WHERE id=?", (w1,))[0]
    assert row["state"] == "cancelled" and json.loads(row["result"]) == {"cancelled_by": str(mia)}
    status, obj = _call(team, "POST", f"/api/work/{w2}/cancel", "", headers=ada_h)
    assert status == 200
    # 끝났거나 도는 일은 못 돌린다.
    c = tracker.connect()
    try:
        work.lease(c, eid, free=1)
    finally:
        c.close()
    status, obj = _call(team, "POST", f"/api/work/{w3}/cancel", "", headers=mia_h)
    assert status == 409 and "error" in obj
    status, obj = _call(team, "POST", f"/api/work/{w1}/cancel", "", headers=mia_h)
    assert status == 409
    status, obj = _call(team, "POST", "/api/work/99999/cancel", "", headers=ada_h)
    assert status == 404


def test_cancel_route_uncertain_and_csrf(team):
    c = tracker.connect()
    try:
        mia, mia_h = _login(c, "mia", "member")
        eid, etok = people.executor_new(c, mia, "box")
        wid = work.enqueue(c, "launch", {"prompt": "p"}, executor_id=eid, requested_by=str(mia))
        work.lease(c, eid, free=1)
        work.expire(c, executor_id=eid, now="2999-01-01T00:00:00")
    finally:
        c.close()
    bad = dict(mia_h, **{"X-Watchdog-Token": "wrong"})
    assert _call(team, "POST", f"/api/work/{wid}/cancel", "", headers=bad)[0] == 403
    assert _call(team, "POST", f"/api/work/{wid}/cancel", etok)[0] == 401       # 실행기 토큰은 닿지 않는다
    assert _call(team, "POST", f"/api/work/{wid}/cancel", "")[0] == 401         # 아무도 아님
    status, obj = _call(team, "POST", f"/api/work/{wid}/cancel", "", headers=mia_h)
    assert status == 200 and obj["state"] == "cancelled"


def test_cancel_route_session_token_of_requester(team):
    c = tracker.connect()
    try:
        mia, _h = _login(c, "mia", "member")
        bob, _h2 = _login(c, "bob", "member")
        eid, _t = people.executor_new(c, mia, "box")
        mine = work.enqueue(c, "launch", {"prompt": "p"}, executor_id=eid, requested_by=str(mia))
        theirs = work.enqueue(c, "launch", {"prompt": "q"}, executor_id=eid, requested_by=str(bob))
        stok = sesstoken.issue(c, work_id=mine, issue_id=7, user_id=mia, executor_id=eid)
    finally:
        c.close()
    assert _call(team, "POST", f"/api/work/{theirs}/cancel", stok)[0] == 403
    assert _call(team, "POST", f"/api/work/{mine}/cancel", stok)[0] == 200


def test_personal_mode_cancel_and_beat_404(personal):
    for path in ("/api/work/1/cancel", "/api/executor/beat"):
        for tok in ("", TOKEN):
            status, _h, body = personal.request("POST", path,
                                                headers={"X-Watchdog-Token": tok} if tok else {},
                                                body=b"{}")
            assert status == 404, (path, tok, status)
            assert "없는 주소다" in body


# ── 1분 검사 스레드 ───────────────────────────────────────────────────────

def test_sweeper_starts_in_team_mode_only(monkeypatch):
    started = []
    monkeypatch.setattr(executor_api, "start_sweeper", lambda *a, **kw: started.append(1) or "thread")
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    assert console._team_sweeper() is None and started == []
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert console._team_sweeper() == "thread" and started == [1]


def test_sweeper_loop_runs_sweep_and_survives_errors(monkeypatch):
    calls = []

    def fake_sweep(conn, now=None):
        calls.append(conn)
        if len(calls) == 1:
            raise RuntimeError("boom")
        if len(calls) >= 3:
            raise SystemExit                                             # 고리를 끝낸다
        return []
    monkeypatch.setattr(executor_api, "sweep", fake_sweep)
    waits = []
    with pytest.raises(SystemExit):
        executor_api._sweep_loop(wait=lambda sec: waits.append(sec), first_delay=7, interval=3)
    assert len(calls) == 3 and waits[:3] == [7, 3, 3]
