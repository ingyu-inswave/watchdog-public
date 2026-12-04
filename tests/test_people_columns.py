"""팀 콘솔 P3 Task 8 — 사람 칸 채우기와 「내 것」 거르기(이슈 #1157).

- 팀 모드 요청은 만든 사람·담당 사람·답한 사람·로그를 남긴 사람·발사를 시킨 사람을 새 정수 칸에 적는다.
- 개인 모드는 새 칸이 모두 NULL 이고 기존 칸(`owner`·`requester`·`answered_by`)의 값은 지금과 같다.
- 「내 것」 거르기는 팀 모드에서 `owner_user` 까지 본다. 흐름 판 「내 차례」는 마지막 세션을 시킨 사람이나
  `owner_user` 가 보는 사람인 행만 `me` 에 담는다(`test_team_my_turn_bucket`).
"""
import os
import socket
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import flow
import issues
import people
import tracker
import work
from helpers import LiveConsole, launch_from_registry

TOKEN = "people-columns-shared-token"
FORM_CT = "application/x-www-form-urlencoded"


# ── 팀 모드 콘솔 ────────────────────────────────────────────────────────────

def _team_console(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(*a, **kw):
        raise OSError("people columns: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"people columns: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    c = tracker.connect()
    c.close()
    return lc


@pytest.fixture
def team_console(monkeypatch):
    with _team_console(monkeypatch) as lc:
        yield lc


@pytest.fixture
def personal_console(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    lc = LiveConsole()
    c = tracker.connect()
    c.close()
    with lc:
        yield lc


def _login(name, role="member"):
    c = tracker.connect()
    try:
        uid = people.add(c, name, role=role)
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    finally:
        c.close()
    return {"Cookie": f"{auth.COOKIE}={cookie}"}, csrf, uid


def _post(lc, path, who, **fields):
    headers, csrf, _uid = who
    body = "&".join(f"{k}={v}" for k, v in {"token": csrf, **fields}.items()).encode()
    return lc.request("POST", path, {**headers, "Content-Type": FORM_CT}, body)


def _row(sql, *args):
    c = tracker.connect()
    try:
        return c.execute(sql, args).fetchone()
    finally:
        c.close()


def _new_issue(title="사람 칸", **kw):
    c = tracker.connect()
    try:
        return tracker.create(c, title, size="M", **kw)
    finally:
        c.close()


def _decision(iid):
    c = tracker.connect()
    try:
        return tracker.add_decision(c, iid, title="가를래?", body="본문", options=["가", "나"])
    finally:
        c.close()


# ── 팀 모드: 칸이 사람으로 찬다 ─────────────────────────────────────────────

def test_team_create_stamps_created_by(team_console):
    alice = _login("alice")
    status, _h, _b = _post(team_console, "/issues/new", alice, title="팀에서 만든 이슈", size="M")
    assert status in (200, 302)
    row = _row("SELECT * FROM issue WHERE title=?", "팀에서 만든 이슈")
    assert row["created_by"] == alice[2]
    assert row["owner_user"] is None                    # 담당을 안 정했다
    assert row["owner"] == "" and row["requester"] == ""   # 기존 칸은 그대로


def test_team_direct_owner_stamps_owner_user(team_console):
    alice = _login("alice")
    iid = _new_issue()
    status, _h, _b = _post(team_console, f"/issues/{iid}/owner", alice, owner="me")
    assert status in (200, 302)
    row = _row("SELECT owner, owner_user FROM issue WHERE id=?", iid)
    assert (row["owner"], row["owner_user"]) == ("me", alice[2])


def test_team_owner_claude_leaves_owner_user_null(team_console):
    alice = _login("alice")
    iid = _new_issue()
    _post(team_console, f"/issues/{iid}/owner", alice, owner="claude")
    row = _row("SELECT owner, owner_user FROM issue WHERE id=?", iid)
    assert (row["owner"], row["owner_user"]) == ("claude", None)


def test_team_owner_resave_by_other_person_keeps_owner_user(team_console):
    """같은 담당 값을 남이 다시 저장해도(편집 폼은 현재 값을 그대로 보낸다) 담당 사람은 안 뒤바뀐다."""
    alice, bob = _login("alice"), _login("bob")
    iid = _new_issue()
    _post(team_console, f"/issues/{iid}/owner", alice, owner="me")
    c = tracker.connect()
    try:
        tracker.set_src("web", "t", user=bob[2])
        tracker.update(c, iid, owner="me", title="제목만 고침")
    finally:
        tracker.clear_src()
        c.close()
    row = _row("SELECT owner, owner_user, title FROM issue WHERE id=?", iid)
    assert (row["owner"], row["owner_user"], row["title"]) == ("me", alice[2], "제목만 고침")


def test_team_decision_answer_stamps_answered_user(team_console):
    alice = _login("alice")
    iid = _new_issue()
    did = _decision(iid)
    status, _h, _b = _post(team_console, f"/decisions/{did}/answer", alice, opt="1")
    assert status in (200, 302)
    row = _row("SELECT * FROM issue_decision WHERE id=?", did)
    assert row["answered_by"] == "user"                 # 출처 값은 그대로
    assert row["answered_user"] == alice[2]


def test_team_decision_via_session_keeps_origin_value(team_console):
    bob = _login("bob")
    iid = _new_issue()
    did = _decision(iid)
    _post(team_console, f"/decisions/{did}/answer", bob, opt="2", via="session")
    row = _row("SELECT answered_by, answered_user FROM issue_decision WHERE id=?", did)
    assert row["answered_by"] == "user-via-session" and row["answered_user"] == bob[2]


def test_team_reopen_decision_clears_answered_user(team_console):
    alice = _login("alice")
    iid = _new_issue()
    did = _decision(iid)
    _post(team_console, f"/decisions/{did}/answer", alice, opt="1")
    c = tracker.connect()
    try:
        tracker.reopen_decision(c, did)
    finally:
        c.close()
    row = _row("SELECT answered_by, answered_user FROM issue_decision WHERE id=?", did)
    assert row["answered_by"] is None and row["answered_user"] is None


def test_team_log_stamps_src_user(team_console):
    alice = _login("alice")
    iid = _new_issue()
    status, _h, _b = _post(team_console, f"/issues/{iid}/log", alice, text="사람이 남긴 줄")
    assert status in (200, 302)
    row = _row("SELECT * FROM issue_log WHERE issue_id=? AND text=?", iid, "사람이 남긴 줄")
    assert row["src_user"] == alice[2]
    assert row["src_kind"] == "web"                     # 출처 값은 그대로


def test_team_batch_issue_is_created_by_the_claude_row(monkeypatch):
    """사람이 없는 경로(배치)가 팀 모드에서 만든 이슈는 `claude` 행이 만든 것이다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    c = tracker.connect()
    try:
        claude = people.claude_user(c)
        tracker.set_src("batch", "점검")
        a = tracker.create(c, "배치가 만듦", size="S")
        tracker.clear_src()
        tracker.set_src("web", "폼")            # 사람 없는 웹 경로(시험 직접 호출)는 NULL 이다
        b = tracker.create(c, "사람 없는 웹", size="S")
        tracker.clear_src()
        assert tracker.get(c, a)["created_by"] == claude["id"]
        assert tracker.get(c, b)["created_by"] is None
    finally:
        tracker.clear_src()
        c.close()


def test_src_user_is_inherited_by_overrides_and_cleared(monkeypatch):
    """`set_src` 의 사람은 세션 id 처럼 덧쓰기에 물려지고 `clear_src` 가 지운다."""
    tracker.set_src("web", "진입", user=7)
    assert tracker.src_user_now() == 7
    tracker.set_src("cli", "덧쓰기")                    # 라우트 라벨 덧쓰기 — 사람을 잃으면 안 된다
    assert tracker.src_user_now() == 7
    tracker.clear_src()
    assert tracker.src_user_now() is None


def test_acting_user_is_none_in_personal_mode(personal_console, monkeypatch):
    """개인 모드의 사람 id(R10)가 새 칸으로 새지 않는다."""
    assert auth.acting_user() is None


# ── 개인 모드: 새 칸은 모두 NULL, 기존 칸은 지금과 같다 ───────────────────

def test_personal_mode_leaves_every_new_column_null(personal_console):
    lc = personal_console
    status, _loc, _b = lc.post("/issues/new", {"title": "개인에서 만든 이슈", "size": "M"}, TOKEN)
    assert status in (200, 302)
    iid = _row("SELECT id FROM issue WHERE title=?", "개인에서 만든 이슈")["id"]
    lc.post(f"/issues/{iid}/owner", {"owner": "me"}, TOKEN)
    lc.post(f"/issues/{iid}/log", {"text": "개인 로그"}, TOKEN)
    did = _decision(iid)
    lc.post(f"/decisions/{did}/answer", {"opt": "1"}, TOKEN)
    issue = _row("SELECT * FROM issue WHERE id=?", iid)
    assert (issue["owner"], issue["requester"]) == ("me", "")
    assert issue["created_by"] is None and issue["owner_user"] is None
    dec = _row("SELECT * FROM issue_decision WHERE id=?", did)
    assert dec["answered_by"] == "user" and dec["answered_user"] is None
    log = _row("SELECT * FROM issue_log WHERE issue_id=? AND text=?", iid, "개인 로그")
    assert log["src_user"] is None and log["src_kind"] == "web"


def test_personal_batch_issue_has_no_created_by(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    c = tracker.connect()
    try:
        tracker.set_src("batch", "점검")
        iid = tracker.create(c, "개인 배치", size="S")
        assert tracker.get(c, iid)["created_by"] is None
    finally:
        tracker.clear_src()
        c.close()


# ── 발사 기록 ───────────────────────────────────────────────────────────────

def _launch_fake(monkeypatch, tmp_path):
    seen = {}

    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False, display="",
                        effort=None, skip_perms=False, perm_mode=None, session_row=None):
        # 팀 모드 발사는 `session_row` 를 싣는다(이슈 #1159) — 이 가짜는 P3 처럼 그 자리에서 뜬 줄을 돌려주므로
        # 부른 쪽은 지금처럼 그 id8 로 세션 행을 짓는다.
        seen["requested_by"] = work.requested_by_default()
        return (f"subexec-{seq}-x", 0, "backgrounded · 0a1b2c34 · x")
    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run_claude)
    # 이 가짜는 그 자리에서 뜬다(P3 꼴) — 갈 실행기를 고르지 않으므로 발사 자리도 이 머신(`local`) 묶음으로 둔다. 팀 모드
    # 발사 자리가 고른 실행기의 묶음인지는 `tests/test_team_launch_place.py` 가 잰다(이슈 #1159 D1).
    monkeypatch.setattr(issues.dispatch, "launch_place",
                        lambda conn, issue_id=None, **kw: (issues.repos.launch_cwd(conn, issue_id), ""))
    monkeypatch.setattr(issues, "_launch_agents", lambda: [])
    c = tracker.connect()
    try:
        launch_from_registry(monkeypatch, c, tmp_path)
    finally:
        c.close()
    return seen


def test_team_manual_launch_stamps_session_user_and_executor(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    seen = _launch_fake(monkeypatch, tmp_path)
    iid = _new_issue()
    c = tracker.connect()
    try:
        alice = people.add(c, "alice", role="member")
    finally:
        c.close()
    tracker.set_src("web", "t", user=alice)
    try:
        issues.handle_session_launch(iid, {"token": ["t"], "pf_force": ["1"]})
    finally:
        tracker.clear_src()
    row = _row("SELECT * FROM issue_session WHERE issue_id=?", iid)
    assert row["user_id"] == alice
    assert row["executor_id"] == work.LOCAL_EXECUTOR
    assert seen["requested_by"] == str(alice)


def test_personal_launch_leaves_user_null(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    seen = _launch_fake(monkeypatch, tmp_path)
    iid = _new_issue()
    issues.handle_session_launch(iid, {"token": ["t"], "pf_force": ["1"]})
    row = _row("SELECT * FROM issue_session WHERE issue_id=?", iid)
    assert row["user_id"] is None and row["executor_id"] == ""
    assert seen["requested_by"] == ""


def test_explicit_requested_by_is_not_overwritten(monkeypatch):
    """배치·머지 큐가 적은 출처 글(`batch:…`)은 그대로다 — 사람 id 는 빈 값일 때만 채운다."""
    tracker.set_src("web", "t", user=5)
    try:
        assert work.requested_by_default() == "5"
    finally:
        tracker.clear_src()
    assert work.requested_by_default() == ""


def test_auto_continue_inherits_previous_session_user(monkeypatch, tmp_path):
    """자동 이어발사(`_auto_launch`)는 요청 없는 스레드에서도 앞 세션의 사람을 이어받는다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    seen = _launch_fake(monkeypatch, tmp_path)
    iid = _new_issue()
    c = tracker.connect()
    try:
        alice = people.add(c, "alice", role="member")
        line = issues._auto_launch(c, iid, {"ctx_max": 60, "model": "fable", "effort": "low",
                                            "skip_perms": 0, "notify": 0, "user_id": alice},
                                   auto_next=False)
    finally:
        c.close()
    assert line.startswith("launched"), line
    row = _row("SELECT * FROM issue_session WHERE issue_id=?", iid)
    assert row["user_id"] == alice and row["executor_id"] == work.LOCAL_EXECUTOR
    assert seen["requested_by"] == str(alice)
    assert tracker.src_user_now() is None                # 범위가 끝나면 스레드에 안 남는다


def test_auto_launch_request_person_beats_previous_session_person(monkeypatch, tmp_path):
    """사람이 누른 발사(요청 사람 B)는 앞 세션의 사람 A 가 아니라 B 로 적힌다 — 앞 세션의 사람은 요청 사람이 없을 때의 대체값이다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    seen = _launch_fake(monkeypatch, tmp_path)
    iid = _new_issue()
    c = tracker.connect()
    try:
        a = people.add(c, "alice", role="member")
        b = people.add(c, "bob", role="member")
        last = {"ctx_max": 60, "model": "fable", "effort": "low", "skip_perms": 0, "notify": 0, "user_id": a}
        tracker.set_src("web", "t", user=b)
        try:
            line = issues._auto_launch(c, iid, last, auto_next=False)
            assert tracker.src_user_now() == b           # 범위가 요청 사람을 지우지 않는다
        finally:
            tracker.clear_src()
    finally:
        c.close()
    assert line.startswith("launched"), line
    row = _row("SELECT * FROM issue_session WHERE issue_id=?", iid)
    assert row["user_id"] == b
    assert seen["requested_by"] == str(b)


# ── 「내 것」 거르기 ────────────────────────────────────────────────────────

def _owned_pair():
    c = tracker.connect()
    try:
        a = people.add(c, "alice", role="member")
        b = people.add(c, "bob", role="member")
        out = []
        for uid, title in ((a, "앨리스 몫"), (b, "밥 몫")):
            tracker.set_src("web", "t", user=uid)
            try:
                out.append(tracker.create(c, title, size="M", owner="me"))
            finally:
                tracker.clear_src()
        return a, b, out
    finally:
        c.close()


def test_create_with_owner_me_stamps_owner_user(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    a, b, (ia, ib) = _owned_pair()
    assert _row("SELECT owner_user FROM issue WHERE id=?", ia)["owner_user"] == a
    assert _row("SELECT owner_user FROM issue WHERE id=?", ib)["owner_user"] == b


def test_list_issues_owner_me_filters_by_person():
    a, b, (ia, ib) = _owned_pair()
    c = tracker.connect()
    try:
        mine = [r["id"] for r in tracker.list_issues(c, owner="me", owner_user=a)]
        assert mine == [ia]                                  # 남의 owner_user 는 빠진다
        both = {r["id"] for r in tracker.list_issues(c, owner="me")}
        assert both == {ia, ib}                              # 사람을 안 주면 지금 그대로
        assert tracker.list_issues(c, owner="none", owner_user=a) == []   # 사람은 「직접」 거르기에만 건다
    finally:
        c.close()


def test_team_owner_me_null_owner_user_belongs_to_the_personal_person():
    """NULL `owner_user` 는 「개인 모드의 그 사람」이다(룰링 R20) — 옛 `owner='me'` 행은 개인 사람 칩에만 남는다."""
    c = tracker.connect()
    try:
        personal = people.personal_user(c)["id"]
        other = people.add(c, "alice", role="member")
        old = tracker.create(c, "옛 직접 이슈", size="M", owner="me")     # 사람 없이 만든 옛 행 — owner_user NULL
        assert tracker.get(c, old)["owner_user"] is None
        assert [r["id"] for r in tracker.list_issues(c, owner="me", owner_user=personal)] == [old]
        assert tracker.list_issues(c, owner="me", owner_user=other) == []
    finally:
        c.close()


def test_team_owner_me_chip_hides_other_peoples_issues(team_console):
    alice = _login("alice")
    c = tracker.connect()
    try:
        bob = people.add(c, "bob", role="member")
        tracker.set_src("web", "t", user=alice[2])
        tracker.create(c, "앨리스의 직접 이슈", size="M", owner="me")
        tracker.set_src("web", "t", user=bob)
        tracker.create(c, "밥의 직접 이슈", size="M", owner="me")
    finally:
        tracker.clear_src()
        c.close()
    status, _h, body = team_console.request("GET", "/issues?owner=me", alice[0])
    assert status == 200
    assert "앨리스의 직접 이슈" in body
    assert "밥의 직접 이슈" not in body


def test_personal_owner_me_chip_shows_every_direct_issue(personal_console):
    _owned_pair()
    status, body = personal_console.get("/issues?owner=me")
    assert status == 200
    assert "앨리스 몫" in body and "밥 몫" in body


# ── 흐름 판 「내 차례」 ─────────────────────────────────────────────────────


def _flow_rows(issues_, viewer, last_users, dcounts):
    import datetime as dt
    return flow.rows(issues_, [], [], dcounts, today="2026-10-19", now=dt.datetime(2026, 10, 19, 12, 0),
                     viewer=viewer, sess_users=last_users)


def _issue(iid, owner_user=None):
    return {"id": iid, "title": f"이슈 {iid}", "state": "open", "owner": "", "owner_user": owner_user,
            "kind": "normal", "prio": "normal", "size": "M", "tags": "", "done_at": "", "parent_id": None}


def test_team_my_turn_bucket():
    """열린 결정이 있는 이슈 셋 — (1) 마지막 세션을 A 가 시킴 (2) owner_user=B (3) 둘 다 없음.
    A 가 보면 (1)(3) 만 `me`, (2) 는 `me` 가 아니다. 개인 모드는 셋 다 `me`."""
    A, B = 11, 22
    items = [_issue(1), _issue(2, owner_user=B), _issue(3)]
    last = {1: (100, A)}                                   # 이슈 1 의 마지막 세션(id 100)을 A 가 시켰다
    dcounts = {1: 1, 2: 1, 3: 1}
    team = {r["iid"]: r["bucket"] for r in _flow_rows(items, A, last, dcounts)}
    assert team == {1: "me", 2: "wait", 3: "me"}
    # B 가 보면: (2) 는 자기 몫, (1) 은 A 몫, (3) 은 둘 다 없어 B 에게도 `me`
    as_b = {r["iid"]: r["bucket"] for r in _flow_rows(items, B, last, dcounts)}
    assert as_b == {1: "wait", 2: "me", 3: "me"}
    # 개인 모드(viewer=None)는 거르지 않는다
    personal = {r["iid"]: r["bucket"] for r in _flow_rows(items, None, last, dcounts)}
    assert personal == {1: "me", 2: "me", 3: "me"}


def test_team_my_turn_uses_the_latest_session_of_the_chain():
    """마지막 세션은 세션 id 가 가장 큰 것이다 — 사슬 구성원 중 늦은 쪽이 이긴다."""
    A, B = 11, 22
    parent = _issue(1)
    parent["_members"] = [{"id": 1, "state": "open", "done_at": ""}, {"id": 2, "state": "open", "done_at": ""}]
    last = {1: (100, B), 2: (200, A)}
    rows = _flow_rows([parent], A, last, {2: 1})
    assert rows[0]["bucket"] == "me"
    rows = _flow_rows([parent], B, last, {2: 1})
    assert rows[0]["bucket"] != "me"


def test_flow_collect_reads_last_session_user_per_issue():
    c = tracker.connect()
    try:
        a = people.add(c, "alice", role="member")
        b = people.add(c, "bob", role="member")
        iid = tracker.create(c, "세션 둘", size="M")
        tracker.add_session(c, iid, "i1x1", "", "bg1", user=a)
        sid2 = tracker.add_session(c, iid, "i1x2", "", "bg2", user=b)
        assert flow.last_session_users(c) == {iid: (sid2, b)}
    finally:
        c.close()
