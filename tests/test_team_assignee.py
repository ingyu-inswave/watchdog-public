"""담당 규칙(이슈 #2294 판 C 작업 8, spec 3.9) — 발사 문턱·사람 발사 표지·맡는 방식→담당·`--assignee`·자동 일은 내 담당만.

팀 이슈(번호대 101~20,000)는 담당(`issue.assignee`)이 이 콘솔의 사람(`team.login`)일 때만 자동 발사·이어 깨우기가 지나고,
사람이 누른 발사(입구 다섯이 세운 표지 안)는 담당을 넘겨받는다. 사람이 결정에 답한 요청 안에서 도는 자동 재개는 출처가
`web` 이어도 사람 발사가 아니다. 배치·tick 의 자동 일은 팀 이슈 가운데 담당이 나인 것만 고른다. 발사는 진짜
`dispatch.run_claude` 를 지나고 `work.run` 만 대역으로 막는다(문턱이 그 앞에 있다)."""
import datetime
import json
import os
import threading
import urllib.parse

import pytest

import batch
import chain_state
import claude_run
import console
import delegate_model
import delegate_view
import dispatch
import disposition
import hold_review
import issue_triage
import issues
import launchgate
import merge_worker
import next_view
import pan_ledger
import preflight
import sessguard
import stalesweep
import steward
import team_fixture
import teamsync
import tracker
import work
from helpers import _REAL_RESUME_CLAUDE, _REAL_RUN_CLAUDE, LiveConsole, capture_notes

NOW = "2026-12-05T10:00:00"
TEAM = 150
BG = "def45678"
TOKEN = "tok"


@pytest.fixture
def conn(monkeypatch):
    c = tracker.connect()
    team_fixture.joined(c)
    c.execute("INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
              " VALUES('edge', 'edge', 'org/edge', 'develop', 1, 1, ?, ?)", (NOW, NOW))
    for login, off in (("alice", 0), ("bob", 0), ("carol", 1)):
        c.execute("INSERT INTO team_person(login, disabled, updated) VALUES(?, ?, ?)", (login, off, NOW))
    c.commit()
    team_fixture.team_issue(c, TEAM, title="팀 일", size="S", tags="repo:edge", assignee="bob")
    monkeypatch.setattr(preflight, "check_body", lambda body: ([], ""))
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    capture_notes(monkeypatch)
    yield c
    c.close()


@pytest.fixture
def launched(monkeypatch):
    """진짜 `dispatch.run_claude`(문턱 포함) — `work.run` 만 막아 (일 종류, 이슈, 그 순간의 사람 표지)를 모은다."""
    calls = []

    def run(kind, payload, *, issue_id=None, **kw):
        manual = getattr(teamsync, "in_manual", lambda: None)()   # 표지 함수가 없는 옛 코드에서도 발사는 적는다
        calls.append((kind, issue_id, manual, threading.current_thread().name))
        return ("nm", 0, f"backgrounded · {BG} · stub")
    monkeypatch.setattr(dispatch, "run_claude", _REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch, "resume_claude", _REAL_RESUME_CLAUDE)
    monkeypatch.setattr(work, "run", run)
    return calls


def _assignee(conn, iid):
    return conn.execute("SELECT assignee FROM issue WHERE id=?", (iid,)).fetchone()[0]


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _outbox(conn, iid):
    return [dict(r) for r in conn.execute("SELECT * FROM sync_outbox WHERE issue_id=? ORDER BY id", (iid,))]


def _form_body(**kw):
    return urllib.parse.urlencode({"token": TOKEN, **kw}).encode()


@pytest.fixture
def web():
    """사람의 콘솔 요청처럼 출처 `web` 을 심는다(세션 머리 없음)."""
    tracker.set_src("web", "POST /시험", session="")
    yield
    tracker.clear_src()


# ── 발사 문턱 ─────────────────────────────────────────────────────────

def test_auto_launch_refused_for_others_and_empty(conn, launched):
    team_fixture.team_issue(conn, 151, size="S", tags="repo:edge", assignee="")
    team_fixture.team_issue(conn, 152, size="S", tags="repo:edge", assignee="alice")
    assert dispatch.run_claude("p", f"i{TEAM}x1")[1:] == (2, "refused: 담당이 아니다(담당 bob)")
    assert dispatch.run_claude("p", "i151x1")[1:] == (2, "refused: 담당이 아니다(담당 없음)")
    assert launched == []                                          # 발사는 일어나지 않았다
    assert _assignee(conn, TEAM) == "bob" and _assignee(conn, 151) == ""
    assert dispatch.run_claude("p", "i152x1")[1] == 0              # 내 담당은 지난다
    mine = tracker.create(conn, "개인 일", size="S")                # 개인 번호대는 담당을 보지 않는다
    assert dispatch.run_claude("p", f"i{mine}x1")[1] == 0
    assert [c[1] for c in launched] == [152, mine]
    assert dispatch.resume_claude("s" * 36, "hi", "/srv/x", issue_id=TEAM) == (False, "refused: 담당이 아니다(담당 bob)")


def test_manual_launch_takes_over_and_logs(conn, launched):
    with LiveConsole() as c:
        st, loc, _b = c.post(f"/issues/{TEAM}/session", {"pf_force": "1"}, token=TOKEN)
    assert st == 302 and loc.endswith(f"/issues/{TEAM}"), (st, loc)
    assert [(k, i, m) for k, i, m, _t in launched] == [("launch", TEAM, True)]
    assert _assignee(conn, TEAM) == "alice"
    assert "담당을 bob 에서 넘겨받았다" in _logs(conn, TEAM)
    assert any(r["entity"] == "issue" and r["fields"] == "assignee" for r in _outbox(conn, TEAM)), _outbox(conn, TEAM)


def test_session_cli_launch_is_not_manual(conn, launched):
    with LiveConsole() as c:
        st, _h, _b = c.request("POST", f"/issues/{TEAM}/session", headers={
            "Content-Type": "application/x-www-form-urlencoded", "X-Watchdog-Src": "cli:issue-launch",
            "X-Watchdog-Session": "abcd1234"}, body=_form_body(pf_force="1"))
    assert st != 302
    assert launched == [] and _assignee(conn, TEAM) == "bob"
    assert not any("넘겨받았다" in t for t in _logs(conn, TEAM))


def _decision(conn, iid, *, seq=1, title="고를 것", default_opt=None, notified=None, state="open", **cols):
    """결정 한 행을 서버에서 받은 것처럼 넣는다(표지 안 — 보낼 칸 0줄)."""
    row = {"issue_id": iid, "seq": seq, "title": title, "body": "본문", "options": json.dumps(["가", "나"]),
           "default_opt": default_opt, "state": state, "notified_at": notified, "created": NOW, **cols}
    conn.execute("INSERT INTO sync_applying(tx) VALUES('t8')")
    try:
        cur = conn.execute(f"INSERT INTO issue_decision({', '.join(row)}) VALUES({', '.join('?' for _ in row)})",
                           tuple(row.values()))
    finally:
        conn.execute("DELETE FROM sync_applying WHERE tx='t8'")
    conn.commit()
    return cur.lastrowid


def test_resume_inside_answer_request_does_not_take_over(conn, launched):
    """사람이 결정에 답한 요청(`web`) 안의 자동 재개는 사람 발사가 아니다 — 담당을 넘겨받지 않는다(spec 3.9 갈림 F2).
    남이 담당인 팀 이슈면 재개 판정 자체를 담당 PC 에 맡긴다(작업 12 고침) — 발사분이 있어도 표식을 떼고 붙이는 일이
    없고 「[결정 재개 …]」 로그도 남기지 않는다(그 둘이 보낼 칸으로 담당 PC 에 가 거기 재개를 흔든다)."""
    tracker.add_issue_tag(conn, TEAM, tracker.WAIT_DECISION_TAG)
    tracker.add_session(conn, TEAM, "i150x1", bg_id="aaaa1111", skip_perms=1, notify=1)
    did = _decision(conn, TEAM)
    outbox = conn.execute("SELECT COUNT(*) FROM sync_outbox WHERE entity='issue'").fetchone()[0]
    with LiveConsole() as c:
        st, _loc, _b = c.post(f"/decisions/{did}/answer", {"opt": "1"}, token=TOKEN)
    assert st in (200, 302), st
    assert tracker.get_decision(conn, did)["state"] == "answered"
    assert launched == []
    assert _assignee(conn, TEAM) == "bob"
    assert tracker.WAIT_DECISION_TAG in tracker.get(conn, TEAM)["tags"].split(",")
    assert conn.execute("SELECT COUNT(*) FROM sync_outbox WHERE entity='issue'").fetchone()[0] == outbox
    assert not [t for t in _logs(conn, TEAM) if t.startswith("[결정 재개")], _logs(conn, TEAM)


def test_merge_repair_reinterpret_milestone_pass_gate(conn, launched, monkeypatch):
    # 머지 수리 — seq 가 머지 요청 번호라 `issue_id=row["issue_id"]` 가 문턱에 닿는다
    row = tracker.merge_req(conn, tracker.merge_req_create(conn, TEAM, "feature", "초록"))
    said = []
    monkeypatch.setattr(merge_worker, "_spec", lambda r: {"path": "/tmp/repo-x"})
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: "/tmp/wt-x")
    monkeypatch.setattr(merge_worker, "_notify", lambda *a, **kw: said.append(a[-1]))
    merge_worker.launch_repair(row, "conflict", "충돌 상세")
    assert any("refused: 담당이 아니다(담당 bob)" in s for s in said), said
    # 재해석·이정표 한 번 발사 — `i<번호>re…`·`i<번호>ms…`
    r = tracker.get(conn, TEAM)
    assert "refused: 담당이 아니다(담당 bob)" in issues._launch_reinterpret(conn, r)
    assert "refused: 담당이 아니다(담당 bob)" in issues._launch_milestone(conn, r)
    assert launched == [] and _assignee(conn, TEAM) == "bob"
    assert dispatch._issue_of(f"i{TEAM}re1733") == TEAM == dispatch._issue_of(f"i{TEAM}ms1733")


def test_conflict_n_refuses_even_manual(conn, web):
    conn.execute("UPDATE repo SET team=0, github='me/edge' WHERE key='edge'")
    conn.execute("INSERT INTO team_conflict(kind, key, rule, detail, at) VALUES('repo', 'edge', 'ㄴ', '', ?)", (NOW,))
    conn.commit()
    with teamsync.manual_launch():
        assert teamsync.in_manual()
        why = teamsync.launch_gate(TEAM)
    assert why == "팀 레포 edge 가 이 PC 의 개인 레포 me/edge 와 키가 같다"
    conn.execute("UPDATE issue SET assignee='alice' WHERE id=?", (TEAM,))
    conn.commit()
    assert teamsync.launch_gate(TEAM) == why                         # 내 담당이어도 자동·손 모두 거절


def test_child_inherits_assignee(conn):
    """짓는 것은 작업 6(`teamsync.inherit`·`create(assignee=)`) — 여기서는 끊긴 동안 만든 자식이 부모 담당을 잇는지만 잰다."""
    teamsync.mark_down(conn)
    child = tracker.create(conn, "자식", size="S", parent_id=TEAM)
    assert _assignee(conn, child) == "bob"
    assert tracker.create(conn, "따로 준 담당", size="S", parent_id=TEAM, assignee="alice") is not None
    assert conn.execute("SELECT assignee FROM issue WHERE title='따로 준 담당'").fetchone()[0] == "alice"


def test_launch_and_resume_local_while_down(conn, launched, monkeypatch):
    """끊긴 동안(spec 3.8) 내 담당 팀 이슈의 세션 발사와 결정 답→재개는 로컬 DB 만 보고 돈다 — 망 0번."""
    api = team_fixture.FakeApi(monkeypatch)
    team_fixture.team_issue(conn, 152, size="S", tags="repo:edge", assignee="alice")
    teamsync.mark_down(conn)
    code, _html, loc = issues.handle_session_launch(152, {"token": [TOKEN], "pf_force": ["1"]})
    assert loc.endswith("/issues/152"), (code, _html[:300])
    tracker.add_issue_tag(conn, 152, tracker.WAIT_DECISION_TAG)
    did = tracker.add_decision(conn, 152, title="고를 것", body="b", options=["가", "나"])
    import decisions
    decisions.handle_answer(did, {"opt": ["1"]})
    assert [(k, i) for k, i, _m, _t in launched] == [("launch", 152), ("launch", 152)]
    assert api.calls == []


def test_answer_on_others_team_issue_leaves_resume_to_assignee(conn, launched, monkeypatch):
    """남(bob)이 담당인 팀 이슈의 결정에 이 PC(alice)가 답해도 재개 판정은 하지 않는다 — 표식 `wait:decision` 을 떼지도,
    「[결정 재개 …]」 로그를 남기지도 않는다. 재개는 받기가 담당 PC 에서 부른다(spec 3.7·3.9). 여기서 떼면 그 태그 변경이
    답과 함께 담당 PC 에 닿아 담당 PC 의 재개가 표식을 못 보고 발사하지 않는다(작업 12 끝에서 끝이 찾았다)."""
    team_fixture.FakeApi(monkeypatch)
    teamsync.mark_down(conn)
    tracker.add_issue_tag(conn, TEAM, tracker.WAIT_DECISION_TAG)
    did = tracker.add_decision(conn, TEAM, title="고를 것", body="b", options=["가", "나"])
    import decisions
    assert decisions.handle_answer(did, {"opt": ["1"]})[0] == 200
    assert tracker.get_decision(conn, did)["state"] == "answered"
    assert tracker.WAIT_DECISION_TAG in tracker.get(conn, TEAM)["tags"].split(",")
    assert not [t for t in _logs(conn, TEAM) if t.startswith("[결정 재개")]
    assert launched == []


def test_gate_with_caller_conn_does_not_commit(conn, web):
    with teamsync.manual_launch():
        conn.execute("BEGIN")
        assert teamsync.launch_gate(TEAM, conn=conn) == ""
    assert conn.in_transaction
    other = tracker.connect()
    try:
        assert _assignee(other, TEAM) == "bob"                       # 부르는 쪽이 아직 커밋하지 않았다
    finally:
        other.close()
    conn.commit()
    assert _assignee(conn, TEAM) == "alice"
    assert "담당을 bob 에서 넘겨받았다" in _logs(conn, TEAM)


def test_coord_gate_refusal_is_failed_not_retry(conn, launched):
    """조정 이슈의 담당 문턱 거절은 `launch-failed:` 다(최종 리뷰 Q5c) — `launch-blocked:` 면 `coord.retry_later` 가 일시
    상태로 읽어 알림 없이 영영 다시 부른다. 담당은 다음 호출이 바꿔 주지 않는다."""
    import coord
    team_fixture.team_issue(conn, 151, title="팀 조정", size="S", tags="조정", assignee="bob")
    ok, line = coord.call(conn, 151, who="test")
    assert not ok and line == "launch-failed: 담당이 아니다(담당 bob)", line
    assert not coord.retry_later(line)
    assert launched == []


def test_owner_me_sets_assignee_only_manual(conn):
    for iid in (151, 153, 154):
        team_fixture.team_issue(conn, iid, size="S", tags="repo:edge", assignee="")
    with LiveConsole() as c:
        st, _loc, _b = c.post("/issues/151/set", {"set": "owner", "owner": "me"}, token=TOKEN)        # 화면 폼
        assert st in (200, 302), st
        cli = {"Content-Type": "application/x-www-form-urlencoded", "X-Watchdog-Token": TOKEN,
               "X-Watchdog-Src": "cli:issue"}
        st2, _h, b2 = c.request("POST", "/api/issues/153", headers={**cli, "X-Watchdog-Session": "abcd1234"},
                                body=urllib.parse.urlencode({"owner": "me"}).encode())          # 세션이 친 issue set
        st3, _h, b3 = c.request("POST", "/api/issues/154", headers=cli,
                                body=urllib.parse.urlencode({"owner": "me"}).encode())          # 사람 터미널
    assert (st2, st3) == (200, 200), (b2, b3)
    assert tracker.get(conn, 151)["owner"] == "me" and _assignee(conn, 151) == "alice"
    assert tracker.get(conn, 153)["owner"] == "me" and _assignee(conn, 153) == ""
    assert _assignee(conn, 154) == "alice"
    tracker.update(conn, 153, owner="claude")                         # 표지 밖 — 담당은 그대로
    assert _assignee(conn, 153) == ""


def test_assignee_cli_validates(conn, monkeypatch):
    def api(iid, value):
        code, text = issues.handle_api_update(iid, {"assignee": [value]})
        return code, json.loads(text)
    assert api(TEAM, "carol") == (400, {"error": "팀 사람이 아니다: carol"})      # 꺼진 사람
    assert api(TEAM, "zed") == (400, {"error": "팀 사람이 아니다: zed"})
    assert _assignee(conn, TEAM) == "bob"
    assert api(TEAM, "alice")[0] == 200 and _assignee(conn, TEAM) == "alice"
    assert api(TEAM, "")[0] == 200 and _assignee(conn, TEAM) == ""
    mine = tracker.create(conn, "개인 일", size="S")
    assert api(mine, "alice") == (400, {"error": "개인 이슈는 담당을 두지 않는다"})
    # CLI — `bin/issue set --assignee` 가 `assignee` 칸으로 싣는다
    import importlib.machinery
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue")
    spec = importlib.util.spec_from_loader("issue_cli_t8", importlib.machinery.SourceFileLoader("issue_cli_t8", path))
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    seen = []

    class _R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"id": TEAM, "state": "open"}).encode("utf-8")

    def fake(name, path, *, data=None, method=None, **kw):
        seen.append((method, path, urllib.parse.parse_qs(data.decode("utf-8"), keep_blank_values=True)))
        return _R()
    monkeypatch.setattr(cli, "cli_request", fake)
    monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
    cli.main(["issue", "set", str(TEAM), "--assignee", "bob"])
    assert seen == [("POST", f"/api/issues/{TEAM}", {"assignee": ["bob"]})]


# ── 넘겨받기는 발사가 성공한 뒤(이월 결함 7)·세션은 남의 담당을 못 가져온다(Q5b) ─────────

def _real_launch(monkeypatch, run):
    """진짜 `dispatch.run_claude`·`resume_claude`(문턱 포함)에 `work.run` 만 `run` 으로 바꾼다."""
    monkeypatch.setattr(dispatch, "run_claude", _REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch, "resume_claude", _REAL_RESUME_CLAUDE)
    monkeypatch.setattr(work, "run", run)


def _kept_bob(conn):
    """담당이 그대로 bob 이고 넘겨받기 로그도, 보낼 칸의 담당 줄도 없다."""
    assert _assignee(conn, TEAM) == "bob"
    assert not any("넘겨받았다" in t for t in _logs(conn, TEAM)), _logs(conn, TEAM)
    assert not any(r["entity"] == "issue" and r["fields"] == "assignee" for r in _outbox(conn, TEAM)), _outbox(conn, TEAM)


def _post_launch():
    with LiveConsole() as c:
        st, _loc, _b = c.post(f"/issues/{TEAM}/session", {"pf_force": "1"}, token=TOKEN)
    return st


def test_manual_launch_failure_keeps_assignee(conn, monkeypatch):
    calls = []

    def run(kind, payload, *, issue_id=None, **kw):
        calls.append((kind, issue_id))
        return ("nm", 1, "boom")
    _real_launch(monkeypatch, run)
    _post_launch()
    assert calls == [("launch", TEAM)]                                # 발사는 시도됐고 실패했다
    _kept_bob(conn)


def test_manual_launch_refused_by_worker_keeps_assignee(conn, monkeypatch):
    calls = []

    def run(kind, payload, *, issue_id=None, **kw):
        calls.append((kind, issue_id))
        raise work.Refused("x")
    _real_launch(monkeypatch, run)
    _post_launch()
    assert calls == [("launch", TEAM)]
    _kept_bob(conn)


def test_resume_failure_keeps_assignee(conn, monkeypatch, web):
    _real_launch(monkeypatch, lambda kind, payload, **kw: (False, "x"))
    with teamsync.manual_launch():
        assert teamsync.in_manual()
        got = dispatch.resume_claude("s" * 36, "hi", "/srv/x", issue_id=TEAM)
    assert got == (False, "x")
    _kept_bob(conn)


def test_manual_resume_success_takes_over(conn, monkeypatch, web):
    _real_launch(monkeypatch, lambda kind, payload, **kw: (True, "ok"))
    with teamsync.manual_launch():
        got = dispatch.resume_claude("s" * 36, "hi", "/srv/x", issue_id=TEAM)
    assert got == (True, "ok")
    assert _assignee(conn, TEAM) == "alice"
    assert "담당을 bob 에서 넘겨받았다" in _logs(conn, TEAM)


def test_take_over_writes_only_if_assignee_unchanged(conn):
    """넘겨받기 쓰기는 지금 담당이 판정 때의 옛 담당일 때만 — 그 사이 누가 바꿨으면 손대지 않는다."""
    conn.execute("UPDATE issue SET assignee='carol' WHERE id=?", (TEAM,))
    conn.commit()
    assert teamsync.take_over(TEAM, "bob") is False
    assert _assignee(conn, TEAM) == "carol"
    assert teamsync.take_over(TEAM, "carol") is True
    assert _assignee(conn, TEAM) == "alice"
    assert "담당을 carol 에서 넘겨받았다" in _logs(conn, TEAM)


def test_launch_check_writes_nothing(conn, web):
    with teamsync.manual_launch():
        assert teamsync.launch_check(TEAM) == ("", "bob")             # 넘겨받을 옛 담당만 알려 준다
    assert teamsync.launch_check(TEAM) == ("담당이 아니다(담당 bob)", None)   # 표지 밖은 거절
    _kept_bob(conn)
    conn.execute("UPDATE issue SET assignee='alice' WHERE id=?", (TEAM,))
    conn.commit()
    assert teamsync.launch_check(TEAM) == ("", None)                  # 내 담당 — 넘겨받을 것이 없다


def test_session_cannot_take_others_assignee(conn):
    def api(iid, value):
        code, text = issues.handle_api_update(iid, {"assignee": [value]})
        return code, json.loads(text)
    team_fixture.team_issue(conn, 151, size="S", tags="repo:edge", assignee="")
    try:
        tracker.set_src("cli", "issue set", session="abcd1234")
        assert api(TEAM, "alice") == (400, {"error": "세션은 남의 담당을 가져오지 못한다(담당 bob) — 사람이 콘솔에서 바꾼다"})
        assert _assignee(conn, TEAM) == "bob"
        assert api(151, "alice")[0] == 200 and _assignee(conn, 151) == "alice"      # 빈 값 → 나 는 받는다
        tracker.clear_src()
        assert api(TEAM, "alice")[0] == 200 and _assignee(conn, TEAM) == "alice"    # 사람은 바꾼다
    finally:
        tracker.clear_src()


# ── 사람 발사 표지가 입구의 발사까지 가는가(Review Focus 1) ───────────────

def test_carry_manual(web):
    seen = []

    def probe():
        seen.append(teamsync.in_manual())
    with teamsync.manual_launch():
        assert teamsync.in_manual()
        bare = threading.Thread(target=probe)
        carried = threading.Thread(target=teamsync.carry_manual(probe))
        bare.start(), bare.join()
        carried.start(), carried.join()
    assert seen == [False, True]
    assert not teamsync.in_manual()                                   # 문맥을 나오면 내려간다


def _ended_round(conn, iid, bg="a0000001"):
    tracker.add_session(conn, iid, "s1", "", bg)
    conn.execute("UPDATE issue_session SET created='2026-10-12T09:00:00' WHERE bg_id=?", (bg,))
    conn.commit()
    d = os.path.join(claude_run.JOBS_DIR, bg)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "state.json"), "w", encoding="utf-8") as f:
        json.dump({"state": "done", "updatedAt": "2026-10-12T03:00:00.000Z"}, f)


def _entry_session(conn, monkeypatch):
    iid = tracker.create(conn, "상세 발사", size="M")
    return f"/issues/{iid}/session", {"pf_force": "1"}


def _entry_inbox(conn, monkeypatch):
    iid = tracker.create(conn, "인박스 조각", kind="idea")
    return f"/inbox/{iid}/launch", {"pf_force": "1"}


def _entry_sessions(conn, monkeypatch):
    monkeypatch.setattr(sessguard, "proc_start", {}.get)
    iid = tracker.create(conn, "다음 회차", size="M")
    _ended_round(conn, iid)
    return "/sessions/launch", {"iid": str(iid), "s": "a0000001"}


def _entry_bundle(conn, monkeypatch):
    a = tracker.create(conn, "원래 하나", size="S")
    b = tracker.create(conn, "원래 둘", size="S")
    bid = tracker.create(conn, "묶음 조각", kind="idea", tags=delegate_model.BUNDLE_TAG, body=f"- #{a}\n- #{b}\n")
    monkeypatch.setattr(delegate_view, "_population_now", lambda c: ({a, b}, "ok"))
    return f"/delegate/bundle/{bid}/launch", {}


@pytest.mark.parametrize("entry", [_entry_session, _entry_inbox, _entry_sessions, _entry_bundle],
                         ids=["issues.handle_session_launch", "inbox.handle_launch", "sessionlist.handle_launch",
                              "delegate_view.handle_bundle_launch"])
def test_manual_flag_survives_entry_thread(conn, launched, monkeypatch, entry):
    """입구 넷(다섯째 `bin/issue-launch` 는 `handle_session_launch` 를 지난다)이 발사를 사람 표지가 선 채로 부르는가 —
    발사 순간(`work.run`)의 `in_manual()` 을 잰다. 거짓이면 그 입구가 발사를 다른 스레드로 넘긴 것이다
    (`teamsync.carry_manual` 로 실어 넘긴다)."""
    path, fields = entry(conn, monkeypatch)
    with LiveConsole() as c:
        st, loc, body = c.post(path, fields, token=TOKEN)
    assert launched, (st, loc, body[:400])
    assert all(m for _k, _i, m, _t in launched), launched


# ── 자동 일은 내 담당만(spec 3.9 열 자리) ───────────────────────────────

ME, OTHER, NOBODY, SOLO = 160, 161, 162, 20500
WORLD = (ME, OTHER, NOBODY, SOLO)
OLD = "2000-01-01T00:00:00"
MINE = {ME, SOLO}
UNASSIGNED = batch.UNASSIGNED_HOLD_WHY     # 빈 담당 대기자의 보류 사유(이슈 #20113) — 깨우지 않고 남기기만 한다


def _world(conn, **cols):
    """팀 이슈 셋(담당 나·남·없음)과 개인 이슈 하나 — 같은 칸으로."""
    for iid, who in ((ME, "alice"), (OTHER, "bob"), (NOBODY, ""), (SOLO, "")):
        team_fixture.team_issue(conn, iid, **{"size": "S", "assignee": who, **cols})


def _ago(minutes):
    return (datetime.datetime.now() - datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")


def _decided(conn, before):
    return {r["issue_id"] for r in conn.execute("SELECT issue_id, state FROM issue_decision")
            if r["state"] != before}


def _site_triage(conn, mp):
    _world(conn)
    return {r["id"] for r in issue_triage.candidates(conn)}


def _site_hold_review_candidates(conn, mp):
    _world(conn, state="hold", updated=OLD)
    return {r["id"] for r, _d, _t in hold_review.candidates(conn)}


def _site_hold_review_withdraw(conn, mp):
    _world(conn)
    for iid in WORLD:
        _decision(conn, iid, title=hold_review.REVIEW_TITLE)
    hold_review.apply_answers()
    return _decided(conn, "open")


def _site_hold_review_apply(conn, mp):
    _world(conn, state="hold", updated=OLD)
    for iid in WORLD:
        _decision(conn, iid, title=hold_review.REVIEW_TITLE, state="answered",
                  answer_opt=hold_review.OPT_REOPEN, answered_at=NOW)
    hold_review.apply_answers()
    return {i for i in WORLD if tracker.get(conn, i)["state"] == "open"}


def _site_dispose_release(conn, mp):
    _world(conn, tags=disposition.HOLD_TAG)
    for iid in WORLD:
        tracker.add_log(conn, iid, f"{disposition.REPORT_HEAD} 실었다", src=(disposition.BATCH_SRC, ""), at=OLD)
    return set(disposition.release(conn, NOW))


def _site_dispose_digest(conn, mp):
    _world(conn, tags=disposition.HOLD_TAG)
    return set(disposition._held_unreported(conn))


def _site_dispose_sample(conn, mp):
    _world(conn)
    for iid in WORLD:
        tracker.add_log(conn, iid, f"{disposition.HEAD} 기록만 「요지」", src=(disposition.SRC_KIND, ""))
    picked = {origin for _lid, origin, _k, _g in disposition._population(conn, tracker._now())}
    return picked & {i for i in WORLD if disposition._target_ok(conn, i, [])}


def _site_pan_wake(conn, mp):
    _world(conn)
    for iid in WORLD:
        conn.execute("UPDATE issue SET body=? WHERE id=?", (f"{pan_ledger.BEGIN}\n#{iid}", iid))
    conn.commit()
    seen = set()

    def parse(body):
        seen.add(int(body.rsplit("#", 1)[1]))
        return []
    mp.setattr(pan_ledger, "parse_ledger", parse)
    batch.wake_waiting_pans(NOW, conn=conn)
    return seen


def _site_steward(conn, mp):
    _world(conn)
    return {r["id"] for r in steward.candidates(conn)}


def _site_wake_quiet(conn, mp):
    _world(conn)
    for iid in WORLD:
        _decision(conn, iid)
    got = []
    batch.wake_quiet_decisions(now=datetime.datetime.now().replace(hour=12),
                               emit_fn=lambda *a, **kw: got.append(kw["issue_id"]) or (True, ""))
    return set(got)


def _site_warn_defaults(conn, mp):
    _world(conn)
    for iid in WORLD:
        _decision(conn, iid, default_opt=1, notified=_ago(batch.DECISION_WARN_MINUTES + 1))
    got = []
    batch.warn_decision_defaults(emit_fn=lambda *a, **kw: got.append(kw["issue_id"]) or (True, ""))
    return set(got)


def _site_apply_defaults(conn, mp):
    _world(conn)
    for iid in WORLD:
        _decision(conn, iid, default_opt=1, notified=_ago(batch.DECISION_AUTO_MINUTES + 1))
    batch.apply_decision_defaults()
    return _decided(conn, "open")


def _site_hold_undecided(conn, mp):
    _world(conn)
    for iid in WORLD:
        _decision(conn, iid, notified=_ago(batch.DECISION_AUTO_MINUTES + 1))
    batch.hold_undecided_issues(emit_fn=lambda *a, **kw: (True, ""))
    return {i for i in WORLD if launchgate.decision_blocked(conn, tracker.get(conn, i))}


def _site_settle_closed(conn, mp):
    _world(conn, state="done")
    for iid in WORLD:
        _decision(conn, iid, default_opt=1, notified=_ago(batch.DECISION_AUTO_MINUTES + 1))
    batch.settle_closed_issue_decisions()
    return _decided(conn, "open")


def _site_push_waiters(conn, mp):
    _world(conn, tags=batch.WAIT_PUSH_TAG)
    waiting, held = batch.push_waiters(conn)
    return {r["id"] for r in waiting + held if r.get("hold_why") != UNASSIGNED}


def _site_slot_waiters(conn, mp):
    _world(conn, tags=f"{tracker.SPAWN_TAG},{tracker.WAIT_SLOT_TAG}")
    return {r["id"] for r in batch.slot_waiters(conn)}


def _site_merge_waiters(conn, mp):
    team_fixture.team_issue(conn, 20900, size="S")
    _world(conn, tags=batch.WAIT_MERGE_TAG, parent_id=20900)
    waiting, held = batch.merge_waiters(conn, 20900)
    return {r["id"] for r in waiting + held if r.get("hold_why") != UNASSIGNED}


def _site_launch_queue(conn, mp):
    """`batch.fill_launch_queue` 의 고르는 조회 — `tracker.launch_queue`(승인 발사의 순번도 같은 조회를 센다)."""
    _world(conn, owner="claude")
    return {r["id"] for r in tracker.launch_queue(conn, limit=None)}


def _site_stale_sweep(conn, mp):
    """묵은 이슈 정리 카드의 대상(이슈 #20259) — 오래 안 움직인 열린 이슈."""
    _world(conn, updated=OLD)
    return {r["id"] for r in stalesweep.candidates(conn, NOW)}


SITES = [_site_triage, _site_hold_review_candidates, _site_hold_review_withdraw, _site_hold_review_apply,
         _site_dispose_release, _site_dispose_digest, _site_dispose_sample, _site_pan_wake, _site_steward,
         _site_wake_quiet, _site_warn_defaults, _site_apply_defaults, _site_hold_undecided, _site_settle_closed,
         _site_push_waiters, _site_slot_waiters, _site_merge_waiters, _site_launch_queue, _site_stale_sweep]


@pytest.mark.parametrize("site", SITES, ids=[s.__name__[6:] for s in SITES])
def test_auto_jobs_skip_others_issues(conn, monkeypatch, site):
    """팀 이슈 셋(담당 나·남·없음)과 개인 이슈 하나 — 자동 일은 나와 개인만 건드린다. 조건을 끄면 넷 다 건드리는 것은
    아래 짝(`test_auto_jobs_see_all_when_rule_is_off`)이 잰다(양 상태)."""
    assert site(conn, monkeypatch) == MINE


@pytest.mark.parametrize("site", [_site_triage, _site_push_waiters, _site_launch_queue, _site_apply_defaults],
                         ids=["triage", "push_waiters", "launch_queue", "apply_defaults"])
def test_auto_jobs_see_all_when_rule_is_off(conn, monkeypatch, site):
    """짝 — 담당 조건을 끄면(합류 전 콘솔의 `"1"`) 같은 꾸밈에서 넷 다 고른다. 위 시험이 꾸밈 탓에 우연히 둘만
    고른 것이 아님을 보인다."""
    monkeypatch.setattr(teamsync, "mine_clause", lambda c, col: "1")
    monkeypatch.setattr(teamsync, "is_mine", lambda c, iid: True)
    assert site(conn, monkeypatch) - {TEAM} == set(WORLD)              # 꾸밈 밖의 #150(담당 bob)은 뺀다


# ── 담당이 빈 팀 대기자(이슈 #20113) — 물려받기와 「조용히 빠지지 않기」 ──────────────

def _past(conn, *iids):
    """갓 만든 이슈의 유예(`chain_state.SETTLE_MIN`)를 지난 꼴로."""
    for i in iids:
        conn.execute("UPDATE issue SET updated=?, done_at=CASE WHEN state='done' THEN ? END WHERE id=?",
                     (_ago(180), _ago(180), i))
    conn.commit()


def _turn(conn, iid):
    return chain_state.kind_of(conn, tracker.get(conn, iid), live=set())


@pytest.mark.parametrize("tag", [batch.WAIT_MERGE_TAG, batch.WAIT_PUSH_TAG])
def test_unassigned_waiter_is_held_not_dropped(conn, tag):
    """담당이 빈 팀 대기자만 보류로 남는다 — 남의 담당은 그 사람 PC 의 몫이라 여전히 안 보이고, 깨울 목록은 그대로다."""
    team_fixture.team_issue(conn, 170, size="S", assignee="alice")
    _world(conn, tags=tag, parent_id=170)
    waiting, held = batch.merge_waiters(conn, 170) if tag == batch.WAIT_MERGE_TAG else batch.push_waiters(conn)
    assert {r["id"] for r in waiting} == MINE
    assert {r["id"]: r["hold_why"] for r in held} == {NOBODY: UNASSIGNED}


def test_left_console_does_not_pick_unassigned(conn, monkeypatch):
    """떠난 콘솔은 팀 이슈에 로그를 못 쓴다 — 빈 담당 대기자도 고르지 않는다."""
    _world(conn, tags=batch.WAIT_PUSH_TAG)
    monkeypatch.setattr(teamsync, "is_left", lambda c: True)
    assert batch.push_waiters(conn)[1] == []
    assert not tracker.unassigned_team(conn, NOBODY)


def test_merge_resume_logs_unassigned_waiter(conn, launched):
    team_fixture.team_issue(conn, 170, size="S", assignee="alice")
    team_fixture.team_issue(conn, NOBODY, size="S", tags=batch.WAIT_MERGE_TAG)
    assert tracker.add_dep(conn, NOBODY, 170) in (None, "")
    batch.resume_on_merge(170, "abcdef1234", "br", conn=conn, wake_self=False)     # 남의 PC 의 머지 — 그 PC 가 남긴다
    assert not any(UNASSIGNED in t for t in _logs(conn, NOBODY))
    n, summary = batch.resume_on_merge(170, "abcdef1234", "br", conn=conn)
    assert n == 0 and launched == [] and f"#{NOBODY} {UNASSIGNED}" in summary
    assert any(t.startswith("[머지 재개 보류]") and UNASSIGNED in t for t in _logs(conn, NOBODY))
    assert batch.WAIT_MERGE_TAG in tracker.get(conn, NOBODY)["tags"].split(",")


def test_diagnosis_says_unassigned_not_merge_missing(conn):
    """선행이 머지되고 닫힌 뒤 — 담당이 비었으면 그 까닭을, 담당이 있으면 종전대로 「머지가 안 옴」을 말한다."""
    team_fixture.team_issue(conn, 170, size="S", assignee="alice")
    for iid, who in ((NOBODY, ""), (ME, "alice")):
        team_fixture.team_issue(conn, iid, size="S", tags=batch.WAIT_MERGE_TAG, assignee=who)
        assert tracker.add_dep(conn, iid, 170) in (None, "")
    conn.execute("UPDATE issue SET state='done' WHERE id=170")
    _past(conn, 170, NOBODY, ME)
    k = _turn(conn, NOBODY)
    assert k["broken"]["code"] == "B4"
    assert chain_state.row_text(k) == "띄울 차례 · 담당이 비어 자동으로 안 뜬다"
    assert chain_state.B4_MERGE in chain_state.row_text(_turn(conn, ME))


@pytest.mark.parametrize("tags, dep", [(batch.WAIT_MERGE_TAG, True), (batch.WAIT_PUSH_TAG, False)], ids=["merge", "push"])
def test_unassigned_wait_that_can_still_come_stays_reserved(conn, tags, dep):
    """머지 요청이 아직 큐에 있거나 push 를 기다리면 예약인 채 「담당이 비어」를 단다 — 머지 전에 띄우라고 하지 않고, 할 일이 없다고도
    하지 않는다."""
    team_fixture.team_issue(conn, 170, size="S", assignee="alice")
    team_fixture.team_issue(conn, NOBODY, size="S", tags=tags)
    if dep:
        assert tracker.add_dep(conn, NOBODY, 170) in (None, "")
        assert tracker.merge_req_create(conn, 170, "br", "초록")
        conn.execute("UPDATE issue SET state='done' WHERE id=170")
    _past(conn, 170, NOBODY)
    k = _turn(conn, NOBODY)
    assert k["kind"] == "wait" and k["unassigned"] and chain_state.row_text(k).endswith(chain_state.B4_UNASSIGNED)
    head, todo = next_view.turn_text({"turn": k, "rounds": []})
    assert head == chain_state.B4_UNASSIGNED and "담당을 넣어야 한다" in todo and "할 일은 없다" not in todo
    conn.execute("UPDATE issue SET assignee='alice' WHERE id=?", (NOBODY,))
    assert "unassigned" not in _turn(conn, NOBODY)


def test_unassigned_waiter_behind_open_merged_dep_says_so(conn):
    """선행이 머지됐지만 아직 열려 있다(판이 남았다) — 「선행 기다림」 뒤에 빈 담당이 숨지 않는다."""
    team_fixture.team_issue(conn, 170, size="S", assignee="alice")
    for iid, who in ((NOBODY, ""), (ME, "alice")):
        team_fixture.team_issue(conn, iid, size="S", tags=batch.WAIT_MERGE_TAG, assignee=who)
        assert tracker.add_dep(conn, iid, 170) in (None, "")
    k, mine = _turn(conn, NOBODY), _turn(conn, ME)
    assert k["kind"] == mine["kind"] == "dep"
    assert chain_state.B4_UNASSIGNED in k["why"] and chain_state.B4_UNASSIGNED not in mine["why"]
    assert "--assignee" in chain_state.restart_text(k, NOBODY, had_session=False, handoff="")
    assert chain_state.restart_text(mine, ME, had_session=False, handoff="") == "선행 #170 끝내기"


def test_push_hold_line_once_a_day_and_only_for_carrying_push(conn, monkeypatch):
    team_fixture.team_issue(conn, NOBODY, size="S", tags=batch.WAIT_PUSH_TAG)
    carries = [False]
    monkeypatch.setattr(batch, "_push_carries_merge", lambda c, i, tip: carries[0])
    assert not batch._push_unassigned_due(conn, NOBODY, "a" * 40)          # 확인할 머지가 안 실린 push
    carries[0] = True
    assert batch._push_unassigned_due(conn, NOBODY, "a" * 40)
    tracker.add_log(conn, NOBODY, batch._push_held_text("a" * 40, UNASSIGNED))
    assert not batch._push_unassigned_due(conn, NOBODY, "b" * 40)          # 다른 tip 이어도 하루 안에는 한 줄
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=?", (_ago(60 * 25), NOBODY))
    assert batch._push_unassigned_due(conn, NOBODY, "c" * 40)


def test_attached_session_issue_new_takes_assignee(conn):
    tracker.attach_session(conn, TEAM, BG, {"sid": BG + "-2222-3333", "name": "x", "started": NOW}, origin="attach")
    assert issues._bound_assignee(conn, BG) == "bob"


@pytest.mark.parametrize("bound, want", [((TEAM,), "bob"), ((TEAM, 171), "zoe"), ((171,), "alice"), ((20501,), "zoe"),
                                         ((), "zoe")],
                         ids=["one", "split", "mine", "personal", "unbound"])
def test_session_issue_new_takes_bound_issue_assignee(conn, bound, want):
    """세션이 부모 없이 `issue-new` 로 만든 이슈 — 묶인 팀 이슈의 담당을 잇는다. 갈리거나 개인 이슈뿐이거나 묶인 이슈가
    없으면 이 콘솔의 사람(`team.login`)이다(이슈 #20177 — 빈 담당이면 머지 뒤 자동 발사가 멈춘다)."""
    teamsync.mark_down(conn)                       # 서버에 못 닿는 동안에도 올라갈 값으로 남는다
    tracker.setting_set(conn, "team.login", "zoe")  # 묶인 팀 이슈의 담당(alice·bob)과 가른다
    team_fixture.team_issue(conn, 171, size="S", tags="repo:edge", assignee="alice")
    team_fixture.team_issue(conn, 20501, size="S", tags="repo:edge")
    for i in bound:
        tracker.attach_session(conn, i, BG, {"sid": BG + "-2222-3333", "name": "x", "started": NOW},
                               origin="launch" if len(bound) == 1 else "inherit")      # 여럿은 이어달리기 세대뿐이다
    prev = tracker.src_planted()
    tracker.set_src("cli", "issue-new", BG)
    try:
        iid, why, _hint = issues.create_core(conn, {"title": ["판 밖 발견"], "size": ["S"], "tags": ["repo:edge"],
                                                    **({} if bound else {"req": ["none"]})})
    finally:
        tracker.set_src(*prev)
    assert iid and not why, why
    row = tracker.get(conn, iid)
    assert (row["parent_id"], row["assignee"]) == (None, want)


def test_register_only_disposition_takes_origin_assignee(conn):
    """`issue-dispose 등록만` 은 부모를 잇지 않는다 — 담당은 발견처의 것이다."""
    teamsync.mark_down(conn)                       # 서버에 못 닿는 동안에도 올라갈 값으로 남는다
    tracker.attach_session(conn, TEAM, BG, {"sid": BG + "-2222-3333", "name": "x", "started": NOW}, origin="launch")
    code, text = disposition.act(conn, "등록만", TEAM, {"title": "로그 줄 오타", "body": "재현: 로그 한 줄", "why": "판 밖",
                                                     "size": "S"}, BG, agents={BG: {"state": "working", "pid": "1"}})
    assert code == 200, text
    row = conn.execute("SELECT parent_id, assignee FROM issue WHERE title LIKE '%로그 줄 오타%'").fetchone()
    assert tuple(row) == (None, "bob")


def test_register_only_from_personal_origin_takes_console_login(conn):
    """개인 번호대 발견처의 `등록만` 이 팀 번호대에 연 이슈 — 담당은 이 콘솔의 사람이다(이슈 #20177)."""
    teamsync.mark_down(conn)
    tracker.setting_set(conn, "team.login", "zoe")
    team_fixture.team_issue(conn, 20501, size="S", tags="repo:edge")
    assert tracker.teamsync_for_issue(conn, 20501) is None
    tracker.attach_session(conn, 20501, BG, {"sid": BG + "-2222-3333", "name": "x", "started": NOW}, origin="launch")
    code, text = disposition.act(conn, "등록만", 20501, {"title": "로그 줄 오타", "body": "재현: 로그 한 줄", "why": "판 밖",
                                                       "size": "S"}, BG, agents={BG: {"state": "working", "pid": "1"}})
    assert code == 200, text
    row = conn.execute("SELECT id, assignee FROM issue WHERE title LIKE '%로그 줄 오타%'").fetchone()
    # 서버에 못 닿는 동안이라 개인 번호로 서고 올라갈 차례(`team_pending`)에 담당이 실린다
    assert conn.execute("SELECT 1 FROM team_pending WHERE issue_id=?", (row["id"],)).fetchone()
    assert row["assignee"] == "zoe"
