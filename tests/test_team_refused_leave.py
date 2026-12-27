"""끊김과 떠나기(이슈 #2294 판 C 작업 11, spec 3.2·3.8·3.12) — 401·426 뒤 10분 `me` 확인, `team check` 의 곧바로
다시 보기, `join`(첫 합류·거절·다시 합류), `leave`(읽기 전용·`--purge`·`--drop-unsent`).

`test_401_and_426_pause_but_local_work_continues` 는 판 D 작업 4 가 기댄다 — 이름을 바꾸지 마라. 426 은 판 D 가 서버
규칙을 짓기 전이라 `FakeApi` 로 흉내 낸다."""
import datetime
import json
import os
import re
import sqlite3

import pytest

import issue_file
import issue_report
import notify
import team_fixture
import teamapply
import teampull
import teamrange
import teamschema
import teamapi
import teamsync
import teamver
import tracker
import helpers
from helpers import LiveConsole
from team_server import ServerProc, console_site

TEAM = 150
TS = "%Y-%m-%dT%H:%M:%S"
T0 = datetime.datetime(2026, 12, 5, 10, 0, 0)
EMPTY = {"after": 0, "next": 0, "head": 0, "more": False, "changes": []}


def _t(sec):
    return T0 + datetime.timedelta(seconds=sec)


def _at(sec=0):
    return _t(sec).strftime(TS)


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    team_fixture.team_issue(c, TEAM, title="팀", assignee="alice", size="S")
    tracker.setting_set(c, "team.caught_up", "1")
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _events():
    teamsync._SYNC_NOW.clear()
    teamsync._WAKE.clear()
    yield
    teamsync._SYNC_NOW.clear()
    teamsync._WAKE.clear()


def _me(login="alice", epoch="e0", head=0, ranges=None):
    return {"login": login, "name": login.title(), "head": head, "epoch": epoch,
            "ranges": ranges or team_fixture.RANGES, "version": {"ok": True}}


def _issue_data(iid=TEAM, **kw):
    base = {"id": iid, "title": "팀", "body": "", "state": "open", "prio": "normal", "kind": "normal",
            "size": "S", "tags": "", "due": None, "end_kind": "", "owner": "", "launch_model": "",
            "launch_effort": "", "parent_id": None, "assignee": "alice", "created_login": "bob", "closed_login": "",
            "created": _at(), "updated": _at(), "done_at": None, "src_kind": "web", "src_detail": "", "sync_seq": 3}
    return base | kw


def _log_data(lid, text, iid=TEAM):
    return {"id": lid, "issue_id": iid, "at": _at(), "text": text, "by": "alice", "src_kind": "direct",
            "src_detail": ""}


def _decision_data(did, iid=TEAM, **kw):
    base = {"id": did, "issue_id": iid, "seq": 1, "log_id": None, "title": "고를 것", "body": "본문",
            "options": ["가", "나"], "default_opt": None, "default_note": "", "step": "", "state": "open",
            "answer": "", "answer_opt": None, "answered_at": None, "answered_by": None, "answered_login": "",
            "created": _at(), "carried_from": None, "carried_to": None}
    return base | kw


def _ch(entity, op, data, *, by="bob"):
    rid = data.get("id", data.get("issue_id"))
    iid = data.get("issue_id", data.get("id") if entity == "issue" else None)
    return {"seq": 1, "tx": 1, "at": _at(), "by": by, "via": "web", "entity": entity, "op": op, "id": str(rid),
            "issue_id": iid, "fields": [], "data": data}


def _paths(calls):
    return [(c[0], c[1]) for c in calls]


def _lines(conn):
    return [(r["entity"], r["state"]) for r in conn.execute("SELECT entity, state FROM sync_outbox ORDER BY id")]


def _settings(conn):
    return sorted(tuple(r) for r in conn.execute("SELECT key, value FROM setting"))


def _schema(conn):
    return sorted(tuple(r) for r in conn.execute("SELECT type, name FROM sqlite_master"))


def _team_link_notes(conn):
    return conn.execute("SELECT COUNT(*) FROM notification WHERE kind='team_link'").fetchone()[0]


def _triggers(conn):
    return sorted(r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'team%'"))


# ── 401·426: 쉬되 로컬 일은 그대로(spec 3.8·3.12) ──────────────────────

@pytest.mark.parametrize("code, state", [(401, "refused"), (426, "upgrade")])
def test_401_and_426_pause_but_local_work_continues(conn, monkeypatch, code, state):
    api = team_fixture.FakeApi(monkeypatch, observe=True)
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.test")
    monkeypatch.setattr(teamapi, "LIVE_DB", tracker.DB_PATH)         # 운영 자리 — 사본이면 바깥 서버를 부르지 않는다(#20029)
    err = {"error": "bad_token" if code == 401 else "upgrade_required"}
    api.on("POST", f"/issues/{TEAM}", code, err)
    api.on("POST", f"/issues/{TEAM}", 200, {"issue": _issue_data(title="둘"), "fields": ["title"]})
    api.on("POST", f"/issues/{TEAM}/logs", 201, {"log": _log_data(501, "거절 동안 쓴 로그")})
    api.on("GET", "/me", code, err)                                  # 10분 뒤 첫 확인 — 아직 거절
    api.on("GET", "/me", 200, _me())                                 # 20분 뒤 — 풀렸다
    api.on("GET", "/changes", 200, EMPTY)
    conn.execute("UPDATE issue SET title='하나' WHERE id=?", (TEAM,))
    conn.commit()
    assert teamsync.run_cycle(conn, now=T0) == "stopped"
    assert teamsync.setting(conn, "team.state") == state
    # 판 상태(판 D 작업 4) — 같은 응답을 `teamver.observe` 가 보고 짙은 띠와 알림 한 건
    assert teamver.state(conn)["state"] == ("token" if code == 401 else "blocked")
    assert _team_link_notes(conn) == 1
    assert 'class="sinkband"' in teamver.band("/issues")
    # 거절 동안에도 로컬 쓰기와 세션 발사(담당 나)는 된다 — 보낼 칸에 쌓인다
    assert tracker.update(conn, TEAM, title="둘")
    assert tracker.add_log(conn, TEAM, "거절 동안 쓴 로그")
    assert teamsync.launch_gate(TEAM, conn=conn) == ""
    assert {e for e, _s in _lines(conn)} == {"issue", "log"} and all(s != "done" for _e, s in _lines(conn))
    sent = len(api.calls)
    # 10분 안에는 망을 한 번도 부르지 않는다
    assert teamsync.run_cycle(conn, now=_t(10)) == state
    assert teamsync.run_cycle(conn, now=_t(300)) == state
    assert len(api.calls) == sent
    # 10분 뒤 `GET /me` 한 번 — 아직 거절이면 다음 확인을 10분 뒤로 옮긴다
    assert teamsync.run_cycle(conn, now=_t(teamsync.RECHECK_SEC)) == state
    assert _paths(api.calls[sent:]) == [("GET", "/me")]
    assert teamsync.setting(conn, "team.recheck_at") == _at(2 * teamsync.RECHECK_SEC)
    assert _team_link_notes(conn) == 1                                # 아직 거절 — 알림은 들어설 때 한 건뿐
    assert teamsync.run_cycle(conn, now=_t(teamsync.RECHECK_SEC + 2)) == state     # 둘째 바퀴도 망 0번
    assert len(api.calls) == sent + 1
    # 풀리면 그 바퀴에 쌓인 줄을 보낸다
    assert teamsync.run_cycle(conn, now=_t(2 * teamsync.RECHECK_SEC)) == "ok"
    assert teamver.state(conn)["state"] == "ok" and teamver.band("/issues") == ""
    got = _paths(api.calls[sent + 1:])
    assert got[0] == ("GET", "/me")
    assert ("POST", f"/issues/{TEAM}") in got and ("POST", f"/issues/{TEAM}/logs") in got
    assert teamsync.run_cycle(conn, now=_t(2 * teamsync.RECHECK_SEC + 2)) == "ok"   # 접기 뒤 줄은 다음 회차(작업 4)
    assert all(s == "done" for _e, s in _lines(conn))
    assert teamsync.setting(conn, "team.state") == "ok"


def test_probe_keeps_upgrade_when_me_version_not_ok(conn, monkeypatch):
    """`me` 는 판 문 밖이라 426 뒤에도 200 이다 — `version.ok` 가 거짓이면 풀지 않는다(판 D 작업 4, spec 3.4).
    풀면 10분마다 `upgrade → ok → (보내기) 426 → upgrade` 로 돈다."""
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/me", 200, _me() | {"version": {"ok": False, "server": "5.40", "min": 3, "console": "1.0"}})
    teamsync.set_setting(conn, "team.state", "upgrade")
    assert teamsync.run_cycle(conn, now=T0) == "upgrade"
    assert _paths(api.calls) == [("GET", "/me")]
    assert teamsync.setting(conn, "team.state") == "upgrade"
    assert teamsync.setting(conn, "team.recheck_at") == _at(teamsync.RECHECK_SEC)


def test_probe_keeps_refused_for_another_login(conn, monkeypatch):
    """토큰 파일에 남의 토큰을 두었다 — 풀지 않는다(이 PC 의 보낼 칸이 남의 이름으로 가지 않게)."""
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/me", 200, _me(login="bob"))
    teamsync.on_refused(conn, 401, now=T0)
    assert teamsync.probe_me(conn, now=_t(teamsync.RECHECK_SEC)) is False
    assert teamsync.setting(conn, "team.state") == "refused"
    assert teamsync.setting(conn, "team.recheck_at") == _at(2 * teamsync.RECHECK_SEC)


def test_probe_moves_recheck_even_when_unreachable(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)                          # 답 없음 = 못 닿음
    teamsync.on_refused(conn, 426, now=T0)
    assert teamsync.probe_me(conn, now=_t(teamsync.RECHECK_SEC)) is False
    assert teamsync.setting(conn, "team.state") == "upgrade"
    assert teamsync.setting(conn, "team.recheck_at") == _at(2 * teamsync.RECHECK_SEC)
    assert teamsync.setting(conn, "team.down_until") == ""           # 거절 동안의 못 닿음은 끊김 표시를 세우지 않는다
    assert _paths(api.calls) == [("GET", "/me")]


def test_check_triggers_immediate_recheck(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/me", 200, _me())
    api.on("GET", "/changes", 200, EMPTY)
    teamsync.on_refused(conn, 401, now=T0)
    assert teamsync.run_cycle(conn, now=_t(10)) == "refused" and api.calls == []
    teamsync.recheck_now(conn)                                       # `team check`·`join` 이 부른다
    assert teamsync.setting(conn, "team.recheck_at") == ""
    assert teamsync.run_cycle(conn, now=_t(11)) == "ok"
    assert _paths(api.calls)[0] == ("GET", "/me")
    assert teamsync.setting(conn, "team.state") == "ok"


# ── join ──────────────────────────────────────────────────────────────

def test_join_refuses_and_changes_nothing(monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/me", 200, _me())
    c = tracker.connect()
    try:
        helpers.new_issue(c, "개인")                                 # reserve 전 — 다음 번호가 상한 아래
        settings, schema = _settings(c), _schema(c)
        rc, lines = teamsync.join(c)
        assert rc == 1
        assert any("reserve 를 먼저" in ln for ln in lines)
        assert _settings(c) == settings and _schema(c) == schema    # 설정·표·트리거 0
        assert not teamrange.joined(c)
        assert _paths(api.calls) == [("GET", "/me")]                 # 받기도 안 돈다
    finally:
        c.close()


def test_join_refuses_when_server_unreachable(monkeypatch):
    team_fixture.FakeApi(monkeypatch)
    c = tracker.connect()
    try:
        teamrange.reserve(c)
        settings, schema = _settings(c), _schema(c)
        rc, lines = teamsync.join(c)
        assert rc == 1 and "watchdog team check" in lines[-1]
        assert _settings(c) == settings and _schema(c) == schema
    finally:
        c.close()


def test_join_first_catchup_is_quiet(monkeypatch):
    """서버에 옛 결정·답이 있는 채 합류해도 알림·재개 0(controller 판정 6 — 첫 받기는 `pull_once` 를 지난다)."""
    import batch
    seen = {"resume": [], "notes": []}
    monkeypatch.setattr(batch, "resume_on_decision", lambda c, iid, **kw: seen["resume"].append(iid) or ("", ""))
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: seen["notes"].append(kind) or (True, ""))
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/me", 200, _me(head=3))
    answered = _decision_data(300, state="answered", answer="가", answer_opt=0, answered_at=_at(),
                              answered_by="user", answered_login="bob")
    api.on("GET", "/changes", 200, {"after": 0, "next": 3, "head": 3, "more": False, "changes": [
        _ch("issue", "create", _issue_data()), _ch("decision", "create", _decision_data(300)),
        _ch("decision", "answer", answered)]})
    c = tracker.connect()
    try:
        teamrange.reserve(c)
        rc, lines = teamsync.join(c)
        assert rc == 0, lines
        assert re.fullmatch(r"합류: 서버 .*, 나 alice, 세대 e0, 받은 변경 3", lines[0])
        assert seen == {"resume": [], "notes": []}
        assert teamsync.setting(c, "team.caught_up") == "1" and teamsync.setting(c, "team.cursor") == "3"
        assert len(teamsync.pc(c)) == 8 and teamsync.setting(c, "team.state") == "ok"
        assert teamrange.ranges_of(c) == {t: tuple(v) for t, v in team_fixture.RANGES.items()}
        assert tracker.get(c, TEAM)["title"] == "팀"
        # 트리거가 깔렸다 — 팀 이슈 고치기가 보낼 칸 한 줄
        tracker.update(c, TEAM, title="고침")
        assert _lines(c) == [("issue", "pending")]
    finally:
        c.close()


@pytest.fixture
def srv(tmp_path):
    s = ServerProc(tmp_path)
    yield s
    s.close()


def test_rejoin_keeps_cursor_and_outbox(srv, tmp_path, monkeypatch):
    token = console_site(tmp_path, monkeypatch, srv)
    import teamapi
    code, body, _h = teamapi.call("POST", "/issues", json={"op_id": "t-rejoin", "fields": {
        "title": "팀 일", "size": "S", "assignee": "alice"}, "projects": ["team"], "src": {"kind": "cli", "detail": "t"}})
    assert code == 201, body
    iid = body["issue"]["id"]
    c = tracker.connect()
    try:
        teamrange.reserve(c)
        rc, lines = teamsync.join(c)
        assert rc == 0, lines
        assert tracker.get(c, iid)["title"] == "팀 일"
        pc0, cursor0 = teamsync.pc(c), teamsync.setting(c, "team.cursor")
        assert int(cursor0) > 0
        # 토큰이 폐기됐다 — 보내기가 401 을 받아 거절, 보낼 칸은 남는다
        token.write_text("wdc_revokedtoken0000\n", encoding="utf-8")
        tracker.update(c, iid, title="거절 동안 고침")
        assert teamsync.run_cycle(c) == "stopped" and teamsync.setting(c, "team.state") == "refused"
        tracker.add_log(c, iid, "거절 동안 로그")
        before = [tuple(r) for r in c.execute("SELECT id, entity, state FROM sync_outbox ORDER BY id")]
        assert before and all(s != "done" for _i, _e, s in before)
        # 새 토큰을 받아 두고 다시 합류 — check_join 을 건너뛰고 커서·보낼 칸·pc 를 잇는다
        token.write_text(srv.tokens["alice"] + "\n", encoding="utf-8")
        rc, lines = teamsync.join(c)
        assert rc == 0, lines
        assert lines[0].startswith("합류: 서버 ")
        assert teamsync.setting(c, "team.cursor") == cursor0 and teamsync.pc(c) == pc0
        assert teamsync.setting(c, "team.caught_up") == "1"           # 재합류는 이어 받는다
        assert [tuple(r) for r in c.execute("SELECT id, entity, state FROM sync_outbox ORDER BY id")] == before
        assert teamsync.setting(c, "team.state") == "ok"
        # 보낸다
        assert teamsync.run_cycle(c) == "ok"
        teamsync.run_cycle(c)                                        # 접기 뒤 줄은 다음 회차(작업 4)
        assert all(s == "done" for _i, _e, s in (tuple(r) for r in c.execute(
            "SELECT id, entity, state FROM sync_outbox")))
        s = srv.db()
        try:
            assert s.execute("SELECT title FROM issue WHERE id=?", (iid,)).fetchone()[0] == "거절 동안 고침"
            assert s.execute("SELECT COUNT(*) FROM issue_log WHERE issue_id=? AND text='거절 동안 로그'",
                             (iid,)).fetchone()[0] == 1
        finally:
            s.close()
    finally:
        c.close()


def test_joining_another_team_drops_the_old_teams_settings(srv, tmp_path, monkeypatch):
    """팀 설정의 사본(`team.srv.*`)은 그 팀의 것이다 — 남으면 떠난 팀의 사람이 관제소 담당자가 된다(이슈 #20110). 다시 합류는 잇는다."""
    console_site(tmp_path, monkeypatch, srv)
    old = "team.srv.team.console_keeper"
    c = tracker.connect()
    try:
        teamrange.reserve(c)
        tracker.setting_set(c, old, "옛담당")
        tracker.setting_set(c, "teamXsrv.mine", "내 것")
        seen = []
        real = teampull.pull_once
        monkeypatch.setattr(teampull, "pull_once", lambda conn: seen.append(teamsync.setting(conn, old)) or real(conn))
        assert teamsync.join(c)[0] == 0
        assert seen == [""] and teamsync.setting(c, old) == "" and teamsync.setting(c, "teamXsrv.mine") == "내 것"
        tracker.setting_set(c, old, "지금담당")
        assert teamsync.join(c)[0] == 0                              # 같은 사람·같은 번호대 — 커서를 이으니 다시 안 온다
        assert teamsync.setting(c, old) == "지금담당"
    finally:
        c.close()


def test_personal_screens_unchanged_after_join(monkeypatch):
    """개인 이슈만 있는 DB 에서 `/issues`(`/` 는 이슈로 302 한다, #20145 판 2)·`/decisions` 가 합류 앞뒤로 같다(8절 갈림 ⑦). 이슈 목록 머리의 팀 한 줄(spec 3.8, 작업 10)은 합류가 일부러 더하는 것이라 견주기 전에
    걷는다."""
    c = tracker.connect()
    try:
        teamrange.reserve(c)                                         # 설치(판 D)가 부른다 — 합류 전에 선다
        a = helpers.new_issue(c, "개인 하나", tags="repo:edge")
        helpers.new_issue(c, "개인 둘", prio="high")
        tracker.add_decision(c, a, title="개인 결정", body="본문", options=["가", "나"])
    finally:
        c.close()

    def pages():
        with LiveConsole() as lc:
            out = {}
            for path in ("/issues", "/decisions"):
                code, text = lc.get(path)
                assert code == 200, (path, text[:300])
                out[path] = _norm(text)
            return out

    pages()                                                          # 첫 렌더는 세션·머지 캐시를 데운다 — 버린다
    before = pages()
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/me", 200, _me())
    api.on("GET", "/changes", 200, EMPTY)
    c = tracker.connect()
    try:
        rc, lines = teamsync.join(c)
        assert rc == 0, lines
    finally:
        c.close()
    after = pages()
    for path in before:
        assert after[path] == before[path], path


_VOLATILE = [re.compile(p) for p in (
    r'<a class="teamline[^"]*"[^>]*>.*?</a>',                # 합류가 더하는 팀 한 줄(spec 3.8)
    r'<a class="mi" href="/team">[^<]*</a>', r" · 팀 서버(?= · )",   # 같은 줄이 이슈 목록 ⋯ 에 선다(#20145 판 2 작업 5) — 칸과 풍선
    r'name="token" value="[^"]*"', r'data-token="[^"]*"', r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\b",
    r"\b\d{2}:\d{2}(:\d{2})?\b", r"[?&]v=[0-9a-f]+", r'nonce="[^"]*"',
    r'(?<=data-mpnow=")\d+(?=")')]                         # 머지 띠의 렌더 시각(epoch 초, merge_band) — 초 경계에서 바뀐다


def _norm(text):
    for p in _VOLATILE:
        text = p.sub("", text)
    return text


# ── leave ─────────────────────────────────────────────────────────────

def test_leave_makes_copy_readonly(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    tracker.update(conn, TEAM, title="떠나기 전 고침")               # 안 보낸 줄 하나 — 떠나도 남는다
    rc, lines = teamsync.leave(conn)
    assert rc == 0 and "읽기 전용" in lines[-1]
    assert teamsync.setting(conn, "team.state") == "left"
    assert teamsync.run_cycle(conn) == "left" and api.calls == []
    assert all(n.startswith("team_ro_") for n in _triggers(conn))
    with pytest.raises(sqlite3.IntegrityError, match=re.escape(teamschema.READONLY_MSG)):
        tracker.update(conn, TEAM, title="못 고친다")
    conn.rollback()
    with pytest.raises(sqlite3.IntegrityError, match=re.escape(teamschema.READONLY_MSG)):
        tracker.add_log(conn, TEAM, "못 쓴다")
    conn.rollback()
    mine = helpers.new_issue(conn, "개인")                           # 개인 이슈는 그대로
    assert tracker.add_log(conn, mine, "개인 로그")
    assert _lines(conn) == [("issue", "pending")]
    assert teamsync.remote_first(conn, "POST", "/issues", op_id="x").reason == "refused"


# 떠난 콘솔은 팀 이슈의 담당이 아니다(최종 리뷰 I3) — 번호대(`team.ranges`)는 남아 팀 번호대를 알아보지만, 사본이 읽기 전용이라
# 자동 일이 팀 이슈를 고르면 트리거가 IntegrityError 로 그 회차를 통째로 끊는다(팀 번호가 개인 번호보다 앞이라 개인 일까지 멈춘다).
NOTIFIED = "2026-12-05T08:00:00"          # 기한(60분)이 한참 지났다


def _expired_decision(conn, iid, seq=1):
    cols = {"issue_id": iid, "seq": seq, "title": "고를 것", "body": "", "options": json.dumps(["가", "나"]),
            "default_opt": 1, "state": "open", "created": NOTIFIED, "notified_at": NOTIFIED}
    sql = f"INSERT INTO issue_decision({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})"
    if teamrange.is_team_id(conn, "issue", iid):
        with teamschema.applying(conn, "fixture"):             # 서버에서 받은 결정
            did = conn.execute(sql, tuple(cols.values())).lastrowid
    else:
        did = conn.execute(sql, tuple(cols.values())).lastrowid
    conn.commit()
    return did


def _dstate(conn, did):
    return conn.execute("SELECT state FROM issue_decision WHERE id=?", (did,)).fetchone()[0]


def test_left_console_skips_team_decision_defaults(conn, monkeypatch):
    import batch
    team_fixture.FakeApi(monkeypatch)
    team_did = _expired_decision(conn, TEAM)                         # 내 담당(alice) 팀 이슈
    mine = helpers.new_issue(conn, "개인")
    my_did = _expired_decision(conn, mine)
    assert teamsync.leave(conn)[0] == 0
    assert not tracker.is_mine(conn, TEAM) and tracker.is_mine(conn, mine)
    assert batch.apply_decision_defaults(now=_at(0)) == 1            # 예외 없이 개인 결정만
    assert _dstate(conn, my_did) != "open"
    assert _dstate(conn, team_did) == "open"


def test_left_console_skips_closed_team_decisions(conn, monkeypatch):
    import batch
    team_fixture.FakeApi(monkeypatch)
    with teamschema.applying(conn, "fixture"):
        conn.execute("UPDATE issue SET state='done' WHERE id=?", (TEAM,))
    conn.commit()
    team_did = _expired_decision(conn, TEAM)
    mine = helpers.new_issue(conn, "개인 닫힘")
    my_did = _expired_decision(conn, mine)
    tracker.update(conn, mine, state="done")
    assert teamsync.leave(conn)[0] == 0
    confirmed, expired = batch.settle_closed_issue_decisions(now=_at(0))
    assert confirmed + expired == 1
    assert _dstate(conn, my_did) != "open" and _dstate(conn, team_did) == "open"


def test_left_console_mine_clause_and_launch_gate(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch)
    mine = helpers.new_issue(conn, "개인")
    sql = "SELECT id FROM issue_task WHERE " + tracker.mine_clause(conn, "issue_task.id") + " ORDER BY id"
    assert [r[0] for r in conn.execute(sql)] == [TEAM, mine]
    assert teamsync.launch_gate(TEAM, conn=conn) == ""
    assert teamsync.leave(conn)[0] == 0
    sql = "SELECT id FROM issue_task WHERE " + tracker.mine_clause(conn, "issue_task.id") + " ORDER BY id"
    assert [r[0] for r in conn.execute(sql)] == [mine]
    assert teamsync.launch_gate(TEAM, conn=conn) == teamschema.READONLY_MSG
    with teamsync.manual_launch():                                   # 사람 발사도 넘겨받지 못한다(사본이 읽기 전용)
        assert teamsync.launch_gate(TEAM, conn=conn) == teamschema.READONLY_MSG
    assert teamsync.launch_gate(mine, conn=conn) == ""


def _team_report_and_file(conn):
    """팀 이슈에 서버에서 받은 리포트·첨부 하나씩 + 본문 파일. → (rid, fid)."""
    ctx = teamsync._apply_ctx(conn)
    with teamschema.applying(conn, "fixture"):
        teamapply.apply_report_meta(conn, {"id": 401, "issue_id": TEAM, "title": "리포트", "bytes": 5, "created": _at(),
                                           "verdict": "", "commit_sha": "", "no_change_reason": "",
                                           "sha256": "h", "bundle_files": 0, "bundle_bytes": 0}, ctx)
        teamapply.apply_file_meta(conn, {"id": 402, "issue_id": TEAM, "name": "a.txt", "bytes": 3, "created": _at(),
                                         "note": "", "evidence": 0, "sha256": "h"}, ctx)
    for path, data in ((issue_report.path_for(TEAM, 401), b"<p>1</p>"), (issue_file.path_for(TEAM, 402), b"abc")):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    return 401, 402


def test_leave_purge_shows_counts_and_refuses_unsent(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch)
    _team_report_and_file(conn)
    team_fixture.team_issue(conn, TEAM + 1, kind="idea")             # 뷰(issue_task)가 가리는 꼴도 센다
    tracker.update(conn, TEAM, title="안 보낸 고침")
    settings, triggers = _settings(conn), _triggers(conn)
    rc, lines = teamsync.leave(conn, purge=True, drop_unsent=True, dry_run=True)
    assert rc == 0 and lines[-1] == "미리 보기 — 아무것도 바꾸지 않았다"
    assert any("팀 이슈 2개" in ln and "리포트 1개(8바이트)" in ln and "첨부 1개(3바이트)" in ln for ln in lines)
    for dry in (True, False):
        rc, lines = teamsync.leave(conn, purge=True, dry_run=dry)
        assert rc == 1 and lines[-1] == "안 보낸 줄 1개 — --drop-unsent 없이는 지우지 않는다"
        assert any("팀 이슈 2개" in ln for ln in lines)
    # 아무것도 바뀌지 않았다
    assert _settings(conn) == settings and _triggers(conn) == triggers
    assert tracker.get(conn, TEAM) is not None and os.path.exists(issue_report.path_for(TEAM, 401))


def test_leave_purge_drop_unsent_deletes_rows_and_files(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch)
    _team_report_and_file(conn)
    team_fixture.team_issue(conn, TEAM + 1, kind="idea")             # 뷰(issue_task)가 가리는 꼴도 지운다
    tracker.update(conn, TEAM, title="안 보낸 고침")
    tracker.add_log(conn, TEAM, "팀 로그")
    mine = helpers.new_issue(conn, "개인")
    mine_rid = issue_report.save(conn, mine, "개인 리포트", b"<p>me</p>")
    child = helpers.new_issue(conn, "개인 자식", parent_id=TEAM)
    conn.execute("INSERT INTO issue_dep(issue_id, dep_id, created) VALUES(?, ?, ?)", (mine, TEAM, _at()))
    conn.commit()
    tracker.setting_set(conn, "team.cursor", "42")
    rc, lines = teamsync.leave(conn, purge=True, drop_unsent=True)
    assert rc == 0, lines
    a, b = team_fixture.RANGES["issue"]
    for t in ("issue_log", "issue_decision", "issue_report", "issue_file", "human_todo", "issue_commit",
              "issue_project"):
        assert conn.execute(f"SELECT COUNT(*) FROM {t} WHERE issue_id BETWEEN ? AND ?", (a, b)).fetchone()[0] == 0, t
    assert conn.execute("SELECT COUNT(*) FROM issue WHERE id BETWEEN ? AND ?", (a, b)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM issue_dep WHERE dep_id BETWEEN ? AND ?", (a, b)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0] == 0
    assert not os.path.exists(os.path.dirname(issue_report.path_for(TEAM, 401)))
    assert not os.path.exists(os.path.dirname(issue_file.path_for(TEAM, 402)))
    # 개인 것은 그대로
    assert tracker.get(conn, mine) is not None and os.path.exists(issue_report.path_for(mine, mine_rid))
    assert tracker.get(conn, child)["parent_id"] is None
    # 떠났고 읽기 전용, 다시 합류하면 처음부터 받는다
    assert teamsync.setting(conn, "team.state") == "left"
    assert all(n.startswith("team_ro_") for n in _triggers(conn))
    assert teamsync.setting(conn, "team.cursor") == "" and teamsync.setting(conn, "team.caught_up") == ""
    assert teamrange.joined(conn)


# ── 떠나며 지우기의 잔여·삭제 훅·받기 경합(판 5 결함 3) ─────────────────

# 이슈 번호에 매인 로컬 표 — 떠나며 지우지 않으면 다시 합류할 때 같은 번호에 다시 붙는다.
_LOCAL_ROWS = (
    ("issue_session", "INSERT INTO issue_session(issue_id, tmux, created) VALUES(?, 't', '2026-12-05T10:00:00')"),
    ("launch_sched", "INSERT INTO launch_sched(issue_id, at, created) VALUES(?, '2099-01-01T00:00', '2026-12-05')"),
    ("issue_session_chat", "INSERT INTO issue_session_chat(issue_id, sid, mid, mode, created)"
                           " VALUES(?, 's', 'm', 'session', '2026-12-05T10:00:00')"),
    ("issue_summary", "INSERT INTO issue_summary(issue_id, state, model, started) VALUES(?, 'done', 'm', '2026')"),
    ("notification", "INSERT INTO notification(at, kind, title, issue_id) VALUES('2026-12-05', 'k', 't', ?)"),
    ("pc_move", "INSERT INTO pc_move(pc, issue_id, choice) VALUES('w1', ?, 'wait')"),
)


def _local_rows(conn, iid, other):
    for _t, sql in _LOCAL_ROWS:
        conn.execute(sql, (iid,))
    conn.execute("INSERT INTO notification_read(notification_id, user_id, at)"
                 " SELECT id, 1, '2026-12-05' FROM notification WHERE issue_id=?", (iid,))
    conn.execute("INSERT INTO scan_dismiss(a, b, created) VALUES(?, ?, '2026-12-05')", (other, iid))
    mid = conn.execute("INSERT INTO issue_merge(new_issue_id, at) VALUES(?, '2026-12-05')", (iid,)).lastrowid
    conn.execute("INSERT INTO issue_merge_src(merge_id, issue_id, prev_state) VALUES(?, ?, 'open')", (mid, other))
    conn.commit()


def test_leave_purge_clears_issue_bound_local_tables_and_runs_delete_hooks(conn, monkeypatch):
    """결함 3 ① — `tracker.delete` 처럼 이슈 번호에 매인 표를 모두 걷고, 플러그인 삭제 훅을 이슈 행이 보일 때 부른다.
    개인 이슈의 행은 그대로다."""
    team_fixture.FakeApi(monkeypatch)
    mine = helpers.new_issue(conn, "개인")
    _local_rows(conn, TEAM, mine)
    _local_rows(conn, mine, mine + 1)
    seen = []

    def hook(c, iid):
        seen.append((iid, c.execute("SELECT 1 FROM issue WHERE id=?", (iid,)).fetchone() is not None))
        c.execute("DELETE FROM issue_seen WHERE issue_id=?", (iid,))   # 훅은 커밋하지 않는 쓰기만 한다

    monkeypatch.setattr(tracker, "ISSUE_DELETE_HOOKS", [("fake", hook)])
    rc, lines = teamsync.leave(conn, purge=True, drop_unsent=True)
    assert rc == 0, lines
    a, b = team_fixture.RANGES["issue"]
    for t, _sql in _LOCAL_ROWS:
        assert conn.execute(f"SELECT COUNT(*) FROM {t} WHERE issue_id BETWEEN ? AND ?", (a, b)).fetchone()[0] == 0, t
        assert conn.execute(f"SELECT COUNT(*) FROM {t} WHERE issue_id=?", (mine,)).fetchone()[0] == 1, t
    assert conn.execute("SELECT COUNT(*) FROM notification_read").fetchone()[0] == 1          # 개인 알림의 읽음만
    assert conn.execute("SELECT COUNT(*) FROM scan_dismiss WHERE b BETWEEN ? AND ?", (a, b)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM scan_dismiss WHERE b=?", (mine,)).fetchone()[0] == 1
    assert [r[0] for r in conn.execute("SELECT new_issue_id FROM issue_merge")] == [mine]
    assert conn.execute("SELECT COUNT(*) FROM issue_merge_src").fetchone()[0] == 1
    assert seen == [(TEAM, True)]


def test_leave_purge_clears_from_id_pointing_into_team_range(conn, monkeypatch):
    """이슈 #20134 판 2 — 지운 팀 번호대 이슈를 가리키는 개인 이슈의 `from_id` 는 NULL 로 풀린다(허공을 가리키지 않게).
    팀 번호대 밖을 가리키는 것은 그대로다."""
    team_fixture.FakeApi(monkeypatch)
    mine = helpers.new_issue(conn, "개인")
    keep = helpers.new_issue(conn, "처음 개인")
    conn.execute("UPDATE issue SET from_id=? WHERE id=?", (TEAM, mine))
    other = helpers.new_issue(conn, "이어 개인")
    conn.execute("UPDATE issue SET from_id=? WHERE id=?", (keep, other))
    conn.commit()
    rc, lines = teamsync.leave(conn, purge=True, drop_unsent=True)
    assert rc == 0, lines
    assert conn.execute("SELECT from_id FROM issue WHERE id=?", (mine,)).fetchone()[0] is None
    assert conn.execute("SELECT from_id FROM issue WHERE id=?", (other,)).fetchone()[0] == keep


def test_pull_page_after_leave_does_not_resurrect_rows(conn, monkeypatch):
    """결함 3 ② — 받기 페이지가 날아가는 동안 `leave --purge` 가 끝나면, 그 페이지는 `applying` 안에서 `team.state` 를
    다시 읽어 `left` 면 아무것도 넣지 않는다(지운 행을 되살리지 않는다)."""
    import teampull
    page = {"after": 0, "next": 5, "head": 5, "more": False,
            "changes": [_ch("issue", "add", _issue_data(TEAM + 2, title="되살아난 이슈")),
                        _ch("log", "add", _log_data(901, "되살아난 로그"))]}

    def call(method, path, **kw):
        if method == "GET" and path == "/changes":
            other = tracker.connect()                       # 다른 연결 — 떠나기가 이 페이지가 오는 사이 끝난다
            try:
                assert teamsync.leave(other, purge=True, drop_unsent=True)[0] == 0
            finally:
                other.close()
            return 200, page, {}
        return 0, {"error": "net"}, {}

    monkeypatch.setattr(teamapi, "call", call)
    teampull.pull_once(conn)
    a, b = team_fixture.RANGES["issue"]
    assert conn.execute("SELECT COUNT(*) FROM issue WHERE id BETWEEN ? AND ?", (a, b)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM issue_log WHERE id=901").fetchone()[0] == 0
    assert teamsync.setting(conn, "team.cursor") == ""                # 커서도 되살리지 않는다


# ── 팀 기본값·잠금 사본(이슈 #20575) — 다른 팀 합류가 지우고, 떠나기가 지우고, 다시 합류가 되살린다 ──────────

def _cs_post(key, value, mode):
    import teamapi
    code, body, _h = teamapi.call("POST", f"/console-settings/{key}", json={"op_id": f"t-cs-{value}", "value": value, "mode": mode})
    assert code == 200, body
    return body


def test_joining_another_team_drops_team_values_copy(srv, tmp_path, monkeypatch):
    console_site(tmp_path, monkeypatch, srv)
    c = tracker.connect()
    try:
        teamrange.reserve(c)
        tracker.setting_set(c, "team.srv.cs.launch.pace", json.dumps({"value": "high", "mode": "lock", "by": "x", "at": "t", "seq": 99}))
        tracker.setting_set(c, "team.srv.cs_api", "ok")
        tracker.setting_set(c, "launch.pace", "low")                                  # 내 값은 팀 것이 아니다 — 남는다
        assert teamsync.join(c)[0] == 0                                               # 다른 팀(첫 합류) — 옛 팀의 사본이 지워진다
        assert tracker.setting_get(c, "team.srv.cs.launch.pace", "") == ""
        assert tracker.setting_get(c, "team.srv.cs_api", "") == "ok" and int(tracker.setting_get(c, "team.srv.cs_head")) < 99     # 새 팀의 목록으로 채웠다
        assert tracker.setting_get(c, "launch.pace") == "low"
    finally:
        c.close()


def test_leave_forgets_team_values_and_rejoin_fills_them_back(srv, tmp_path, monkeypatch):
    import defaults
    console_site(tmp_path, monkeypatch, srv)
    _cs_post("launch.pace", "high", "lock")
    c = tracker.connect()
    try:
        teamrange.reserve(c)
        tracker.setting_set(c, "launch.pace", "low")                                  # 잠기기 전 내 값
        assert teamsync.join(c)[0] == 0
        assert defaults.get(c, "launch.pace") == "high" and defaults.resolve(c, "launch.pace").src == "lock"
        cursor = teamsync.setting(c, "team.cursor")
        assert teamsync.leave(c, dry_run=True)[0] == 0 and defaults.get(c, "launch.pace") == "high"
        assert teamsync.leave(c)[0] == 0
        assert defaults.get(c, "launch.pace") == "low"                                # 떠나면 잠그기 전 내 값으로 돌아간다
        assert tracker.setting_get(c, "team.srv.cs_api", "") == ""
        assert teamsync.run_cycle(c) == "left" and defaults.get(c, "launch.pace") == "low"
        rc, _lines = teamsync.join(c)                                                 # 같은 사람·같은 번호대 — 커서를 잇는다
        assert rc == 0 and teamsync.setting(c, "team.cursor") == cursor
        assert defaults.get(c, "launch.pace") == "high" and tracker.setting_get(c, "team.srv.cs_api") == "ok"
    finally:
        c.close()


def test_join_records_my_role_at_once(srv, tmp_path, monkeypatch):
    """합류가 `GET /me` 의 역할을 적는다 — 안 적으면 새로 합류한 관리자의 설정에 배치 tick(10분)까지 「팀에 걸기」가 없다(이슈 #20575).
    옛 팀에서 남은 역할은 새 팀의 것으로 바뀐다."""
    import teamapi
    import teamjobs
    console_site(tmp_path, monkeypatch, srv)
    role = teamapi.call("GET", "/me")[1]["role"]
    c = tracker.connect()
    try:
        teamrange.reserve(c)
        tracker.setting_set(c, teamjobs.ROLE_KEY, "member" if role == "admin" else "admin")
        assert teamsync.join(c)[0] == 0
        assert teamjobs.my_role(c) == role
    finally:
        c.close()
