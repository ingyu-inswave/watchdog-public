"""받기·커서·세대·본문 내려받기(이슈 #2294 판 C 작업 5, spec 3.7) — `FakeApi` 로 `GET /changes` 페이지를 꾸며 한 페이지 =
한 트랜잭션, 커서는 올라가기만, 410·409 뒤 처음부터 다시 받기, 리포트·첨부 본문의 sha 대조를 잰다. 첫 따라잡기가
옛 이력으로 알림·재개를 내지 않는지(controller 판정 1)도 여기서 잰다."""
import datetime
import hashlib
import io
import json
import os
import tarfile

import pytest

import issue_file
import issue_report
import notify
import team_fixture
import teamapply
import teampull
import teampush
import teamschema
import teamsync
import tracker

TEAM = 150
TS = "%Y-%m-%dT%H:%M:%S"
NOW = datetime.datetime.now().strftime(TS)


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    team_fixture.team_issue(c, TEAM, title="팀", assignee="alice", size="S")
    yield c
    c.close()


@pytest.fixture
def notes(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: got.append((kind, title, kw)) or (True, ""))
    return got


def _issue_data(iid, **kw):
    base = {"id": iid, "title": f"서버 {iid}", "body": "", "state": "open", "prio": "normal", "kind": "normal",
            "size": "S", "tags": "", "due": None, "end_kind": "", "owner": "", "launch_model": "",
            "launch_effort": "", "parent_id": None, "assignee": "", "created_login": "bob", "closed_login": "",
            "created": NOW, "updated": NOW, "done_at": None, "src_kind": "web", "src_detail": "", "sync_seq": 1}
    return base | kw


def _decision_data(did, iid=TEAM, **kw):
    base = {"id": did, "issue_id": iid, "seq": 1, "log_id": None, "title": "고를 것", "body": "본문",
            "options": ["가", "나"], "default_opt": None, "default_note": "", "step": "", "state": "open",
            "answer": "", "answer_opt": None, "answered_at": None, "answered_by": None, "answered_login": "",
            "created": NOW, "carried_from": None, "carried_to": None}
    return base | kw


def _report_data(rid, sha, iid=TEAM, bundle_files=0):
    return {"id": rid, "issue_id": iid, "title": "리포트", "bytes": 10, "created": NOW, "verdict": "",
            "commit_sha": "", "no_change_reason": "", "sha256": sha, "bundle_files": bundle_files,
            "bundle_bytes": 0}


def _file_data(fid, sha, iid=TEAM):
    return {"id": fid, "issue_id": iid, "name": "a.txt", "bytes": 3, "created": NOW, "note": "", "evidence": 0,
            "sha256": sha}


def _ch(entity, op, data, *, fields=(), by="bob"):
    rid = data.get("id", data.get("issue_id"))
    iid = data.get("issue_id", data.get("id") if entity == "issue" else None)
    return {"seq": 1, "tx": 1, "at": NOW, "by": by, "via": "web", "entity": entity, "op": op, "id": str(rid),
            "issue_id": iid, "fields": list(fields), "data": data}


def _page(changes, nxt, *, more=False, head=None):
    return {"after": 0, "next": nxt, "head": head if head is not None else nxt, "more": more, "changes": changes}


def _issue_page(iid, nxt, **kw):
    return _page([_ch("issue", "create", _issue_data(iid))], nxt, **kw)


def _queries(api, path="/changes"):
    return [c[3] for c in api.calls if c[1] == path]


def _ids(conn):
    return [r[0] for r in conn.execute("SELECT id FROM issue ORDER BY id")]


def _sha(data):
    return hashlib.sha256(data).hexdigest()


# ── 페이지·커서 ───────────────────────────────────────────────────────

def test_pages_until_more_false(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, _issue_page(151, 10, more=True))
    api.on("GET", "/changes", 200, _issue_page(152, 20, more=True))
    api.on("GET", "/changes", 200, _issue_page(153, 30))
    assert teampull.pull_once(conn) == 3
    assert _queries(api) == [{"after": 0, "limit": teampull.PAGE}, {"after": 10, "limit": 200},
                             {"after": 20, "limit": 200}]
    assert teamsync.setting(conn, "team.cursor") == "30" and teamsync.setting(conn, "team.head") == "30"
    assert {151, 152, 153} <= set(_ids(conn))
    assert teamsync.setting(conn, "team.last_pull")
    assert api.calls[0][5] == teamsync.JSON_TIMEOUT and api.calls[0][4]["X-Watchdog-Epoch"] == "e0"


def test_page_is_atomic(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, _issue_page(151, 10, more=True))
    api.on("GET", "/changes", 200, _page([_ch("issue", "create", _issue_data(152)),
                                          _ch("issue", "create", _issue_data(153))], 20))
    real = teamapply.apply

    def boom(c, change, ctx):
        if change["data"]["id"] == 153:
            raise RuntimeError("넣기 도중 터짐")
        return real(c, change, ctx)
    monkeypatch.setattr(teamapply, "apply", boom)
    assert teampull.pull_once(conn) == 1          # 넣기 실패는 던지지 않고 끊김 표시로 접힌다(이월 결함 2)
    assert 151 in _ids(conn) and 152 not in _ids(conn)
    assert teamsync.setting(conn, "team.cursor") == "10"
    assert not conn.in_transaction
    assert conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0] == 0          # 넣기는 메아리가 없다


def test_cursor_never_goes_back(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    teamsync.set_setting(conn, "team.cursor", "50")
    api.on("GET", "/changes", 200, _issue_page(151, 40))
    teampull.pull_once(conn)
    assert _queries(api) == [{"after": 50, "limit": 200}]
    assert teamsync.setting(conn, "team.cursor") == "50"


def test_net_failure_marks_down_and_keeps_cursor(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch)
    teamsync.set_setting(conn, "team.cursor", "7")
    assert teampull.pull_once(conn) == 0
    assert teamsync.setting(conn, "team.cursor") == "7"
    assert teamsync.setting(conn, "team.down_until") and not teamsync.setting(conn, "team.last_pull")



# ── 넣기 실패(이월 결함 2) ────────────────────────────────────────────

T0 = datetime.datetime(2026, 12, 5, 10, 0, 0)


def _boom(c, change, ctx):
    raise RuntimeError("깨진 변경")


def _apply_fail_rows(conn, after):
    return conn.execute("SELECT COUNT(*) FROM notification WHERE kind='team' AND dedup=?",
                        (f"team_pull_apply:{after}",)).fetchone()[0]


def _broken_pull(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, _issue_page(151, 10))
    monkeypatch.setattr(teamapply, "apply", _boom)
    start = int(teamsync.setting(conn, "team.cursor") or 0)
    return api, start


def test_apply_failure_marks_down_and_notifies_once(conn, monkeypatch, capsys):
    api, start = _broken_pull(conn, monkeypatch)
    assert teampull.pull_once(conn, now=T0) == 0
    assert teamsync.setting(conn, "team.cursor") == str(start)
    assert teamsync.setting(conn, "team.down_until") == teamsync.plus(T0, teamsync.BACKOFF_FIRST)
    assert not teamsync.setting(conn, "team.last_pull")
    assert 151 not in _ids(conn) and not conn.in_transaction
    assert _apply_fail_rows(conn, start) == 1
    row = conn.execute("SELECT title, body, url FROM notification WHERE dedup=?",
                       (f"team_pull_apply:{start}",)).fetchone()
    assert "팀 받기가 멈췄다" in row["title"] and "RuntimeError: 깨진 변경" in row["body"]
    assert row["url"].endswith("/team")
    err = capsys.readouterr().err
    assert f"받기 넣기 실패(after={start})" in err and "Traceback" in err
    # 끊김 미루기가 지난 뒤 스레드 한 바퀴 — 또 실패해도 알림은 그대로 한 건이다
    before = len(_queries(api))
    teamsync.run_cycle(conn, now=teamsync.plus(T0, teamsync.BACKOFF_FIRST + 1))
    assert len(_queries(api)) == before + 1
    assert teamsync.setting(conn, "team.down_tries") == "2"
    assert _apply_fail_rows(conn, start) == 1


def test_apply_failure_turns_team_status_warn(conn, monkeypatch):
    _api, _start = _broken_pull(conn, monkeypatch)
    teampull.pull_once(conn, now=T0)
    teampull.pull_once(conn, now=teamsync.plus(T0, 600))           # 다시 실패 — 끊김 기한이 T0+610 까지 간다
    st = teamsync.status(conn, now=teamsync.plus(T0, 601))
    assert st["state"] == "down" and st["warn"] is True


def test_apply_lock_marks_down_without_notifying(conn, monkeypatch):
    """다른 연결이 쓰기 잠금을 쥔 것(`database is locked`)은 미루기로 풀린다 — 끊김 표시만, 알림은 없다."""
    import sqlite3
    _api, start = _broken_pull(conn, monkeypatch)

    def locked(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(teamapply, "apply", locked)
    assert teampull.pull_once(conn, now=T0) == 0
    assert teamsync.setting(conn, "team.down_until")
    assert teamsync.setting(conn, "team.cursor") == str(start)
    assert _apply_fail_rows(conn, start) == 0


def test_apply_recovers_and_clears_down(conn, monkeypatch):
    real = teamapply.apply
    api, start = _broken_pull(conn, monkeypatch)
    teampull.pull_once(conn, now=T0)
    assert teamsync.setting(conn, "team.down_until")
    # 진짜 넣기로 되돌린다 — `monkeypatch.undo()` 는 conftest 의 격리(DB 자리·발송처)까지 풀어 쓰지 않는다
    monkeypatch.setattr(teamapply, "apply", real)
    teamsync.run_cycle(conn, now=teamsync.plus(T0, teamsync.BACKOFF_FIRST + 1))
    assert int(teamsync.setting(conn, "team.cursor")) == 10 > start
    assert 151 in _ids(conn)
    assert not teamsync.setting(conn, "team.down_until") and not teamsync.setting(conn, "team.down_tries")
    assert teamsync.status(conn, now=teamsync.plus(T0, teamsync.BACKOFF_FIRST + 2))["state"] == "ok"
    assert not teamsync.setting(conn, "team.pull_fail")
    # 다른 커서에서 다시 깨지면 그 커서로 한 건 더 알린다
    monkeypatch.setattr(teamapply, "apply", _boom)
    api.on("GET", "/changes", 200, _issue_page(152, 20))
    teampull.pull_once(conn, now=teamsync.plus(T0, 100))
    assert _apply_fail_rows(conn, start) == 1 and _apply_fail_rows(conn, 10) == 1

# ── 세대 ──────────────────────────────────────────────────────────────

def test_410_epoch_resync_keeps_unsent_and_lists_orphans(conn, monkeypatch, notes):
    api = team_fixture.FakeApi(monkeypatch)
    team_fixture.team_issue(conn, 160, title="서버에 없다", assignee="alice", size="S")
    conn.execute("UPDATE issue SET title='내 고침' WHERE id=160")                   # 보낼 칸 한 줄(트리거)
    conn.commit()
    teamsync.set_setting(conn, "team.cursor", "5")
    api.on("GET", "/changes", 410, {"error": "epoch_changed", "message": "새 세대", "epoch": "e1"})
    api.on("GET", "/changes", 200, _page([_ch("issue", "update", _issue_data(TEAM, title="서버 제목"),
                                              fields=["title"])], 7))
    assert teampull.pull_once(conn) == 0
    assert teamsync.setting(conn, "team.resync") == "1" and teamsync.epoch(conn) == "e1"
    assert teampush.push_once(conn) == 0
    assert not [c for c in api.calls if c[0] == "POST"]                              # 보내기는 쉰다
    out = teampull.resync(conn)
    assert _queries(api)[-1] == {"after": 0, "limit": 200}
    assert api.calls[-1][4]["X-Watchdog-Epoch"] == "e1"
    assert tracker.get(conn, TEAM)["title"] == "서버 제목"                             # 사본을 덮었다
    assert out == {"issue": [160]}
    assert json.loads(teamsync.setting(conn, "team.orphans")) == {"issue": [160]}
    assert teamsync.setting(conn, "team.resync") == "" and teamsync.setting(conn, "team.cursor") == "7"
    assert tracker.get(conn, 160)["title"] == "내 고침"                               # 서버에 없는 행은 그대로 둔다
    lines = [dict(r) for r in conn.execute("SELECT * FROM sync_outbox")]
    assert [(ln["entity"], ln["row_id"], ln["state"]) for ln in lines] == [("issue", 160, "pending")]
    api.on("POST", "/issues/160", 404, {"error": "not_found", "message": "이슈가 없다"})
    teampush.push_once(conn)
    assert conn.execute("SELECT state FROM sync_outbox").fetchone()[0] == "held"


def test_409_cursor_ahead_same_path(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    team_fixture.team_issue(conn, 170, size="S")
    teamsync.set_setting(conn, "team.cursor", "99")
    api.on("GET", "/changes", 409, {"error": "cursor_ahead", "message": "되돌렸다", "head": 3})
    api.on("GET", "/changes", 200, _issue_page(151, 3))
    teampull.pull_once(conn)
    assert teamsync.setting(conn, "team.resync") == "1" and teamsync.epoch(conn) == "e0"
    teampull.resync(conn)
    assert _queries(api) == [{"after": 99, "limit": 200}, {"after": 0, "limit": 200}]
    assert teamsync.setting(conn, "team.cursor") == "3" and teamsync.setting(conn, "team.resync") == ""
    assert json.loads(teamsync.setting(conn, "team.orphans")) == {"issue": [TEAM, 170]}


def test_resync_interrupted_keeps_flag(conn, monkeypatch):
    """도중에 끊기면 표시가 남아 다음 바퀴가 커서 0 부터 다시 한다."""
    api = team_fixture.FakeApi(monkeypatch)
    teamsync.set_setting(conn, "team.resync", "1")
    teamsync.set_setting(conn, "team.cursor", "40")
    api.on("GET", "/changes", 200, _issue_page(151, 10, more=True))
    api.on("GET", "/changes", 503, {"error": "db_busy"})
    assert teampull.resync(conn) is None
    assert teamsync.setting(conn, "team.resync") == "1" and teamsync.setting(conn, "team.orphans") == ""
    assert _queries(api) == [{"after": 0, "limit": 200}, {"after": 10, "limit": 200}]


# ── 첫 따라잡기는 조용히(controller 판정 1) ───────────────────────────

def _old_history():
    """남(bob)이 내 담당 이슈에 결정을 만들고 답한 옛 이력 + 리포트 메타(본문 받기 줄이 생긴다)."""
    answered = _decision_data(300, state="answered", answer="가", answer_opt=0, answered_at=NOW,
                              answered_by="user", answered_login="bob")
    return [_ch("decision", "create", _decision_data(300)), _ch("decision", "answer", answered),
            _ch("report", "create", _report_data(400, "h400"))]


def _spy(monkeypatch):
    import batch
    seen = {"after": [], "resume": [], "notes": []}
    real = teamapply.run_after

    def run_after(c, ctx):
        seen["after"].append(list(ctx.after))
        return real(c, ctx)
    monkeypatch.setattr(teamapply, "run_after", run_after)
    monkeypatch.setattr(batch, "resume_on_decision", lambda c, iid, **kw: seen["resume"].append(iid) or ("", ""))
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: seen["notes"].append(kind) or (True, ""))
    return seen


def test_first_catchup_is_quiet(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    seen = _spy(monkeypatch)
    later = _decision_data(301, seq=2)
    api.on("GET", "/changes", 200, _page(_old_history(), 10, more=True))
    api.on("GET", "/changes", 0, {"error": "net"})                       # 둘째 페이지에서 끊긴다
    api.on("GET", "/changes", 200, _page([_ch("decision", "create", later)], 20))
    teampull.pull_once(conn)
    assert seen["after"] == [[("fetch", "report", 400)]]                 # fetch 만 남는다
    assert seen["resume"] == [] and seen["notes"] == []
    assert teamsync.setting(conn, "team.cursor") == "10" and teamsync.setting(conn, "team.caught_up") == ""
    # 커서가 0 보다 커졌어도 아직 따라잡기 중 — 다음 받기도 조용하다
    teamsync.mark_up(conn)
    teampull.pull_once(conn)
    assert seen["notes"] == [] and teamsync.setting(conn, "team.caught_up") == "1"


def test_after_catchup_notifies_and_resumes(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    seen = _spy(monkeypatch)
    teamsync.set_setting(conn, "team.caught_up", "1")
    api.on("GET", "/changes", 200, _page(_old_history(), 10))
    teampull.pull_once(conn)
    assert seen["resume"] == [TEAM] and seen["notes"] == ["decision"]


def test_resync_after_catchup_is_not_quiet(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    seen = _spy(monkeypatch)
    teamsync.set_setting(conn, "team.caught_up", "1")
    teamsync.set_setting(conn, "team.resync", "1")
    api.on("GET", "/changes", 200, _page(_old_history(), 10))
    teampull.resync(conn)
    assert seen["resume"] == [TEAM] and seen["notes"] == ["decision"]
    assert teamsync.setting(conn, "team.caught_up") == "1"


# ── 남의 PC 머지 완료로 내 대기자 깨우기(판 5 결함 1) ─────────────────

MERGED_X, WAIT_MINE, WAIT_OTHER = 160, 161, 162
# 머지 워커가 남기는 줄 꼴 그대로(`merge_worker.process` 성공 갈래·늦은 확인 갈래)
MERGED_TEXT = "[머지 완료] i160-x → develop --no-ff (abc1234) — push 는 배치 규칙대로"
LATE_TEXT = "[머지 완료(늦은 확인)] i160-x → develop (def5678) — 워커가 도중에 멈췄다. 커밋 기록·트리 대조는 건너뛰었다"


def _merge_scene(conn, monkeypatch):
    """남(bob) 담당 팀 이슈 X 와 그 자식 둘 — 내 담당 Y(`wait:merge`), carol 담당 Z(`wait:merge`). 발사·산 세션 조회·
    알림은 대역이고, 머지된 이슈 자신 깨우기(`_resume_self`)는 받기 길에서 불리면 안 된다."""
    import batch
    import issues
    team_fixture.team_issue(conn, MERGED_X, title="X", assignee="bob", size="S", state="doing")
    team_fixture.team_issue(conn, WAIT_MINE, title="Y", assignee="alice", size="S", parent_id=MERGED_X,
                            tags="wait:merge")
    team_fixture.team_issue(conn, WAIT_OTHER, title="Z", assignee="carol", size="S", parent_id=MERGED_X,
                            tags="wait:merge")
    launched = []
    monkeypatch.setattr(issues, "_auto_launch", lambda c, iid, opts, **kw: launched.append(iid) or "launched (가짜)")
    monkeypatch.setattr(batch, "_wake_waiter_live", lambda c, iid, text, **_kw: ("", "", ""))

    def no_self(*a, **kw):
        raise AssertionError("받기 길이 머지된 남의 이슈 자신을 깨웠다")
    monkeypatch.setattr(batch, "_resume_self", no_self)
    monkeypatch.setattr(notify, "emit", lambda *a, **kw: None)
    monkeypatch.setattr(notify, "emit_detail", lambda *a, **kw: (True, ""))
    return launched


def _log_data(lid, text, iid=MERGED_X, src_kind="batch"):
    """로그 행 — 머지 워커 줄의 출처는 `batch`(`merge_worker.LOG_SRC`, 라벨 `merge-worker` — 여기서는 갈래만 본다)."""
    return {"id": lid, "issue_id": iid, "at": NOW, "text": text, "src_kind": src_kind, "src_detail": ""}


def _tags(conn, iid):
    return conn.execute("SELECT tags FROM issue WHERE id=?", (iid,)).fetchone()[0] or ""


@pytest.mark.parametrize("text", [MERGED_TEXT, LATE_TEXT], ids=["merged", "late"])
def test_pulled_merge_from_other_pc_wakes_my_waiter(conn, monkeypatch, text):
    """X 가 남의 PC 에서 머지됐다는 로그 줄이 받기로 들어오면 내 담당 대기자 Y 만 깨운다 — 남 담당 Z 는 그 PC 몫이다."""
    api = team_fixture.FakeApi(monkeypatch)
    launched = _merge_scene(conn, monkeypatch)
    teamsync.set_setting(conn, "team.caught_up", "1")
    api.on("GET", "/changes", 200, _page([_ch("log", "create", _log_data(900, text))], 10))
    teampull.pull_once(conn)
    assert launched == [WAIT_MINE]
    assert "wait:merge" not in _tags(conn, WAIT_MINE).split(",")
    assert "wait:merge" in _tags(conn, WAIT_OTHER).split(",")


def test_pulled_merge_quiet_own_or_repeat_does_not_wake(conn, monkeypatch):
    """첫 따라잡기(옛 이력)·내 로그인이 낸 머지(그 PC 의 워커가 이미 깨웠다)·다시 받은 같은 줄은 깨우지 않는다."""
    api = team_fixture.FakeApi(monkeypatch)
    launched = _merge_scene(conn, monkeypatch)
    api.on("GET", "/changes", 200, _page([_ch("log", "create", _log_data(900, MERGED_TEXT))], 10))   # 따라잡기 중
    api.on("GET", "/changes", 200, _page([_ch("log", "create", _log_data(901, MERGED_TEXT), by="alice")], 20))
    api.on("GET", "/changes", 200, _page([_ch("log", "create", _log_data(900, MERGED_TEXT))], 30))   # 같은 줄 다시
    api.on("GET", "/changes", 200, _page([_ch("log", "create", _log_data(902, "[머지 실패] i160-x — 충돌"))], 40))
    for _ in range(4):
        teampull.pull_once(conn)
    assert teamsync.setting(conn, "team.caught_up") == "1" and teamsync.setting(conn, "team.cursor") == "40"
    assert launched == []
    assert "wait:merge" in _tags(conn, WAIT_MINE).split(",")


@pytest.mark.parametrize("src_kind", ["web", "cli", "session", "direct", ""])
def test_pulled_hand_written_merge_line_does_not_wake(conn, monkeypatch, src_kind):
    """팀원이 손으로 쓴 `[머지 완료] …` 줄(출처가 머지 워커의 `batch` 가 아니다)은 내 대기자를 깨우지 않는다(판 5 리뷰)."""
    api = team_fixture.FakeApi(monkeypatch)
    launched = _merge_scene(conn, monkeypatch)
    teamsync.set_setting(conn, "team.caught_up", "1")
    api.on("GET", "/changes", 200, _page([_ch("log", "create", _log_data(900, MERGED_TEXT, src_kind=src_kind))], 10))
    teampull.pull_once(conn)
    assert launched == []
    assert "wait:merge" in _tags(conn, WAIT_MINE).split(",")


def test_merge_worker_lines_are_batch_without_unit_env(conn, monkeypatch):
    """머지 워커 줄의 출처는 env 에 기대지 않고 `batch` 다 — 콘솔이 `systemd-run` 으로 띄우는 즉시 워커
    (`merge_queue.spawn_worker`)에는 `WATCHDOG_BATCH_JOB` 가 없어 유도에 맡기면 `direct` 가 된다(운영 DB 11월 이후
    `[머지 완료]` 줄 direct 618 · batch 286, 판 5 재리뷰). 그러면 받기가 남의 PC 의 머지를 알아보지 못한다."""
    import merge_worker
    monkeypatch.delenv("WATCHDOG_BATCH_JOB", raising=False)
    iid = tracker.create(conn, "머지 대상", size="S", src=("web", "", ""))
    merge_worker._log(conn, iid, MERGED_TEXT)
    row = conn.execute("SELECT src_kind, src_detail FROM issue_log WHERE issue_id=? AND text=?",
                       (iid, MERGED_TEXT)).fetchone()
    assert tuple(row) == (teamapply.MERGE_WORKER_SRC, "merge-worker")
    assert teamsync.wire_src("batch", "merge-worker") == {"kind": "batch", "detail": "merge-worker"}


@pytest.mark.parametrize("text, want", [
    (MERGED_TEXT, ("i160-x", "abc1234")),
    (LATE_TEXT, ("i160-x", "def5678")),
    (f"{tracker.MERGED_LOG_HEAD} feat/a → main 게이트한 머지 커밋으로 fast-forward (0a1b2c3) — merge 명령은 타임아웃했지만"
     " 커밋은 남았다", ("feat/a", "0a1b2c3")),
    (f"{tracker.MERGED_LOG_HEAD} b → develop --no-ff (?) — push 는 배치 규칙대로", ("b", "?")),
    ("[머지 재개] #160 i160-x 머지 완료(abc1234) — 세션 자동 발사", None),
    ("[머지 실패] i160-x — 충돌", None),
], ids=["merged", "late", "ff-timeout", "no-sha", "resume-line", "failed"])
def test_merged_log_reads_merge_worker_lines(text, want):
    """머지 워커가 남기는 머지 완료 줄의 꼴만 알아본다 — 재개·실패 줄은 아니다."""
    assert tracker.merged_log(text) == want


# ── 본문 내려받기 ─────────────────────────────────────────────────────

def _meta(conn, fn, row):
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="alice", after=[])
    with teamschema.applying(conn, "t"):
        fn(conn, row, ctx)


def _fetch_state(conn, kind, fid):
    r = conn.execute("SELECT state FROM team_fetch WHERE kind=? AND id=?", (kind, fid)).fetchone()
    return r[0] if r else None


def test_report_body_fetch_sha_checked(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    good, bad = b"<html>good</html>", b"<html>bad</html>"
    _meta(conn, teamapply.apply_report_meta, _report_data(400, _sha(good)))
    _meta(conn, teamapply.apply_report_meta, _report_data(401, _sha(b"other")))
    assert _fetch_state(conn, "report", 400) == "wait" and _fetch_state(conn, "report", 401) == "wait"
    api.on("GET", "/reports/400", 200, good, {"X-Report-Sha256": _sha(good)})
    api.on("GET", "/reports/401", 200, bad, {"X-Report-Sha256": _sha(b"other")})
    assert teampull.fetch_due(conn) == 1
    with open(issue_report.path_for(TEAM, 400), "rb") as f:
        assert f.read() == good
    assert _fetch_state(conn, "report", 400) == "done"
    assert _fetch_state(conn, "report", 401) == "bad"
    assert not os.path.exists(issue_report.path_for(TEAM, 401))
    assert all(c[5] == teamsync.BLOB_TIMEOUT for c in api.calls)
    n = len(api.calls)
    assert teampull.fetch_due(conn) == 0 and len(api.calls) == n                     # 끝난 줄·나쁜 줄은 다시 안 받는다


def test_fetch_due_skips_body_already_on_disk(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    data = b"<html>here</html>"
    _meta(conn, teamapply.apply_report_meta, _report_data(400, _sha(data)))
    os.makedirs(os.path.dirname(issue_report.path_for(TEAM, 400)), exist_ok=True)
    with open(issue_report.path_for(TEAM, 400), "wb") as f:
        f.write(data)
    assert teampull.fetch_due(conn) == 1                                             # 받지 않고 done
    assert api.calls == [] and _fetch_state(conn, "report", 400) == "done"


def test_fetch_due_stops_when_down(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _meta(conn, teamapply.apply_report_meta, _report_data(400, "h400"))
    _meta(conn, teamapply.apply_report_meta, _report_data(401, "h401"))
    assert teampull.fetch_due(conn) == 0
    assert len(api.calls) == 1 and teamsync.setting(conn, "team.down_until")
    assert _fetch_state(conn, "report", 400) == "wait" and _fetch_state(conn, "report", 401) == "wait"


def test_files_are_lazy_until_opened(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    data = b"abc"
    _meta(conn, teamapply.apply_file_meta, _file_data(500, _sha(data)))
    assert _fetch_state(conn, "file", 500) == "lazy"
    api.on("GET", "/files/500", 200, data, {"X-File-Sha256": _sha(data)})
    assert teampull.fetch_due(conn) == 0 and api.calls == []
    assert teampull.fetch_now(conn, "file", 500) is True
    with open(issue_file.path_for(TEAM, 500), "rb") as f:
        assert f.read() == data
    assert _fetch_state(conn, "file", 500) == "done"
    assert api.calls[0][5] == teamsync.BLOB_TIMEOUT
    assert teampull.fetch_now(conn, "file", 500) is True and len(api.calls) == 1     # 이미 있으면 다시 안 받는다


def test_fetch_now_refuses_bad_sha_and_skips_when_down(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _meta(conn, teamapply.apply_file_meta, _file_data(501, _sha(b"abc")))
    api.on("GET", "/files/501", 200, b"xyz", {"X-File-Sha256": _sha(b"xyz")})
    assert teampull.fetch_now(conn, "file", 501) is False
    assert _fetch_state(conn, "file", 501) == "bad" and not os.path.exists(issue_file.path_for(TEAM, 501))
    teamsync.mark_down(conn)
    n = len(api.calls)
    assert teampull.fetch_now(conn, "file", 501) is False and len(api.calls) == n    # 끊김 동안 기다리지 않는다


# ── 리포트 묶음 내려받기(판 5 결함 2) ────────────────────────────────

BUNDLE = {"proto.html": b"<html>proto</html>", "css/x.css": b"body{}"}
REPORT_HTML = '<html><a href="bundle:proto.html">시안</a></html>'.encode()


def _tar(members):
    """서버 `GET /reports/<rid>/bundle` 꼴 — `a/<경로>` 멤버만 든 tar. 값이 None 이면 심링크 멤버."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for name, data in members.items():
            ti = tarfile.TarInfo(name)
            if data is None:
                ti.type, ti.linkname = tarfile.SYMTYPE, "/etc/passwd"
            else:
                ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data) if data is not None else None)
    return buf.getvalue()


def _bundle_tar(files=BUNDLE):
    return _tar({"a/" + rel: data for rel, data in files.items()})


def _bundle_on_disk(rid=400):
    root = issue_report.bundle_dir(TEAM, rid)
    out = {}
    for base, _dirs, names in os.walk(root):
        for n in names:
            full = os.path.join(base, n)
            with open(full, "rb") as f:
                out[os.path.relpath(full, root).replace(os.sep, "/")] = f.read()
    return out


def _report_with_bundle(conn, api, rid=400):
    _meta(conn, teamapply.apply_report_meta, _report_data(rid, _sha(REPORT_HTML), bundle_files=len(BUNDLE)))
    api.on("GET", f"/reports/{rid}", 200, REPORT_HTML, {"X-Report-Sha256": _sha(REPORT_HTML)})


def test_report_bundle_fetched_with_body(conn, monkeypatch):
    """묶음이 있는 리포트는 본문과 함께 묶음 tar 도 받아 `bundle_dir` 에 푼다 — 팀원 콘솔의 `bundle:` 링크가 산다."""
    api = team_fixture.FakeApi(monkeypatch)
    _report_with_bundle(conn, api)
    api.on("GET", "/reports/400/bundle", 200, _bundle_tar(), {"Content-Type": issue_report.TAR_CTYPE})
    assert teampull.fetch_due(conn) == 1
    assert _bundle_on_disk() == BUNDLE
    assert _fetch_state(conn, "report", 400) == "done"
    assert [c[1] for c in api.calls] == ["/reports/400", "/reports/400/bundle"]
    assert all(c[5] == teamsync.BLOB_TIMEOUT for c in api.calls)


def test_report_without_bundle_does_not_ask_for_one(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _meta(conn, teamapply.apply_report_meta, _report_data(400, _sha(REPORT_HTML)))
    api.on("GET", "/reports/400", 200, REPORT_HTML, {"X-Report-Sha256": _sha(REPORT_HTML)})
    assert teampull.fetch_due(conn) == 1
    assert [c[1] for c in api.calls] == ["/reports/400"]


def test_report_bundle_arrives_after_body(conn, monkeypatch):
    """묶음 받기가 끊기면 본문은 산 채로 줄이 `wait` 에 남고, 다음 바퀴는 본문을 다시 받지 않고 묶음만 받는다."""
    api = team_fixture.FakeApi(monkeypatch)
    _report_with_bundle(conn, api)
    api.on("GET", "/reports/400/bundle", 0, {"error": "net"})
    api.on("GET", "/reports/400/bundle", 200, _bundle_tar(), {"Content-Type": issue_report.TAR_CTYPE})
    assert teampull.fetch_due(conn) == 0
    with open(issue_report.path_for(TEAM, 400), "rb") as f:
        assert f.read() == REPORT_HTML                                                # 본문은 이미 산다
    assert _fetch_state(conn, "report", 400) == "wait" and not os.path.exists(issue_report.bundle_dir(TEAM, 400))
    teamsync.mark_up(conn)
    assert teampull.fetch_due(conn) == 1
    assert _bundle_on_disk() == BUNDLE and _fetch_state(conn, "report", 400) == "done"
    assert [c[1] for c in api.calls] == ["/reports/400", "/reports/400/bundle", "/reports/400/bundle"]


@pytest.mark.parametrize("members", [
    {"a/../evil.html": b"x"},
    {"a/proto.html": None},
    {"report.html": b"<html></html>", "a/proto.html": b"x"},
    {"a/x.exe": b"MZ"},
], ids=["escape", "symlink", "report-member", "type"])
def test_report_bundle_unsafe_tar_is_refused(conn, monkeypatch, members):
    """서버 올리기와 같은 검사 — 정규형이 아닌 경로·정규 파일이 아닌 멤버·모르는 멤버·표 밖 형식이면 아무것도 풀지 않고
    줄을 `bad` 로 두고 한 번 알린다. 본문은 산다."""
    api = team_fixture.FakeApi(monkeypatch)
    got = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: got.append((kind, kw.get("dedup"))) or (True, ""))
    _report_with_bundle(conn, api)
    api.on("GET", "/reports/400/bundle", 200, _tar(members), {"Content-Type": issue_report.TAR_CTYPE})
    assert teampull.fetch_due(conn) == 0
    assert not os.path.exists(issue_report.bundle_dir(TEAM, 400))
    assert not os.path.exists(os.path.join(os.path.dirname(issue_report.bundle_dir(TEAM, 400)), "evil.html"))
    with open(issue_report.path_for(TEAM, 400), "rb") as f:
        assert f.read() == REPORT_HTML
    assert _fetch_state(conn, "report", 400) == "bad"
    assert len(got) == 1 and got[0][0] == "team"


def test_report_bundle_write_failure_keeps_body_and_retries(conn, monkeypatch):
    """묶음을 디스크에 못 쓰면 본문은 두고 줄을 `wait` 로 남겨 다음에 다시 받는다 — 알림은 한 번."""
    api = team_fixture.FakeApi(monkeypatch)
    got = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: got.append(kw.get("dedup")) or (True, ""))
    _report_with_bundle(conn, api)
    api.on("GET", "/reports/400/bundle", 200, _bundle_tar(), {"Content-Type": issue_report.TAR_CTYPE})
    real = issue_report._write_bundle

    def boom(iid, rid, files):
        raise OSError("디스크 가득")
    monkeypatch.setattr(issue_report, "_write_bundle", boom)
    assert teampull.fetch_due(conn) == 0
    assert teampull.fetch_due(conn) == 0
    assert os.path.exists(issue_report.path_for(TEAM, 400)) and _fetch_state(conn, "report", 400) == "wait"
    assert len(set(got)) == 1
    monkeypatch.setattr(issue_report, "_write_bundle", real)
    assert teampull.fetch_due(conn) == 1 and _bundle_on_disk() == BUNDLE
