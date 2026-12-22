"""설계·머지 승인 카드와 머지 등록의 막이(이슈 #20611 작업 4) — 사람이 관제소 화면에서 고른 「승인한다」만 승인이다."""
import contextlib
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import urllib.parse

import pytest

import auth
import batch
import config
import console
import decision_panel
import decisions
import defaults
import issues
import launchmode
import merge_queue
import migrate
import team_fixture
import teampromote
import teampush
import teamschema
import tracker
from helpers import LiveConsole
from team_fixture import joined, team_issue

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "tok"
OLD = "2020-01-01T00:00:00"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
FIX = "고칠 곳을 적는다 — 적은 대로 고친 뒤 다시 묻는다. 그때까지 아무것도 합치지 않는다"
YES = {"design": "승인한다 — 이 이슈에서 이어서 만들고 원래 코드에 합친다(머지)",
       "merge": "승인한다 — 세션이 합치고 이슈를 닫는다. push 와 배포는 저장소 설정을 따른다"}


def _git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _commit(repo, branch, name):
    _git(repo, "checkout", "-q", branch)
    with open(os.path.join(repo, name), "w", encoding="utf-8") as f:
        f.write(name)
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", name)
    _git(repo, "checkout", "-q", "develop")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    """edge·claude 두 저장소(브랜치 `feat`·`other`)와 바깥 일 막기 — 워커 띄우기, 알림, 세션 재개."""
    out = {}
    for key in ("edge", "claude"):
        path = tmp_path / key
        path.mkdir()
        _git(path, "init", "-q", "-b", "develop")
        _git(path, "config", "user.email", "t@t")
        _git(path, "config", "user.name", "t")
        (path / "f").write_text("base\n", encoding="utf-8")
        _git(path, "add", ".")
        _git(path, "commit", "-qm", "base")
        for b in ("feat", "other"):
            _git(path, "branch", b)
        _commit(path, "feat", "one")
        monkeypatch.setitem(config.MERGE_REPOS[key], "path", str(path))
        monkeypatch.setitem(config.MERGE_REPOS[key], "base", "develop")
        out[key] = str(path)
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo: True)
    monkeypatch.setattr(merge_queue.notify, "emit", lambda *a, **kw: None)
    monkeypatch.setattr(batch, "push_new_decision", lambda *a, **kw: None)
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **kw: ("", ""))
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    return out


def _issue(conn, mode="", **kw):
    iid = tracker.create(conn, "이슈", size="M", **kw)
    if mode:
        conn.execute("UPDATE issue SET launch_mode=? WHERE id=?", (mode, iid))
        conn.commit()
    return iid


def _card(kind="merge", **kw):
    text, hints = decisions.compose_approve(kind, **{"bg": ["목록이 두 벌로 뜨던 것을 한 벌로 고쳤다"], "goal": "목록을 한 벌로 만든다", **kw})
    assert hints == [], hints
    return text


def _ask(conn, iid, kind="merge", repo="edge", branch="feat"):
    if kind == "design":
        repo = branch = ""
    return launchmode.ask(conn, iid, _card(kind), kind=kind, repo=repo, branch=branch)


def _answer(did, hdrs=None, **fields):
    body = urllib.parse.urlencode({"token": TOKEN, **fields}).encode()
    with LiveConsole() as c:
        code, _h, page = c.request("POST", f"/decisions/{did}/answer", headers={**FORM, **(hdrs or {})}, body=body)
    assert code == 302, page


def _approve(conn, iid, kind="merge", **kw):
    did = _ask(conn, iid, kind, **kw)
    _answer(did, opt="1")
    return did


def _request(iid, branch="feat", repo="edge", **kw):
    return merge_queue.handle_request_api(iid, branch, "초록", repo=repo, **kw)


def _reqs(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM merge_request ORDER BY id")]


def _oks(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM launch_ok ORDER BY id")]


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _landed_at(conn, rid, at):
    conn.execute("UPDATE merge_request SET state='merged', updated=? WHERE id=?", (at, rid))
    conn.commit()


# ---- 막이 ---------------------------------------------------------------------

@pytest.mark.parametrize("mode, needs", [("", None), ("do", None), ("approve", "design"), ("review", "merge"),
                                         ("design", "merge"), ("probe", "merge")])
def test_gate_by_mode(conn, mode, needs):
    iid = _issue(conn, mode)
    code, text = _request(iid)
    if needs is None:
        assert code == 200 and len(_reqs(conn)) == 1
        return
    before = _logs(conn, iid)
    assert code == 409 and _reqs(conn) == [] and before == []
    why, cmd = text.split("\n")
    name = {"approve": "설계 확인", "review": "머지 전 확인", "design": "설계까지", "probe": "조사만"}[mode]
    assert f"「{name}」" in why and {"design": "[설계 승인]", "merge": "[머지 승인]"}[needs] in why
    assert f"issue-ask {iid} --approve {needs}" in cmd
    assert ("--branch feat --repo edge" in cmd) == (needs == "merge")
    other = "merge" if needs == "design" else "design"
    _approve(conn, iid, other)                                   # 다른 종류의 승인은 안 통한다
    assert _request(iid)[0] == 409
    _approve(conn, iid, needs)
    code, text = _request(iid)
    assert code == 200, text
    assert len(_reqs(conn)) == 1


@pytest.mark.parametrize("mode", ["wait", "anyway"])
def test_other_request_modes_are_gated_and_check_is_not(conn, mode):
    iid = _issue(conn, "review")
    assert _request(iid, mode=mode)[0] == 409
    assert _request(iid, mode="check")[0] == 200
    assert _reqs(conn) == [] and _logs(conn, iid) == []


@pytest.mark.parametrize("mode", ["do", ""])
def test_open_modes_never_read_the_approval_tables(conn, mode):
    iid = _issue(conn, mode)
    seen = []
    conn.set_trace_callback(seen.append)
    assert launchmode.refusal(conn, iid, "edge", "feat") == ""
    assert launchmode.tip_note(conn, iid, "edge", "feat", "a" * 40) == ""
    conn.set_trace_callback(None)
    assert seen and not any("launch_ok" in s or "launch_ask" in s for s in seen)


def test_merge_approval_is_for_one_repo_and_branch(conn):
    iid, twin = _issue(conn, "review"), _issue(conn, "review")
    _approve(conn, iid)
    assert _request(iid, branch="other")[0] == 409
    assert _request(iid, repo="claude")[0] == 409
    assert _request(twin)[0] == 409                              # 다른 이슈의 승인
    assert _request(iid)[0] == 200


def test_design_approval_covers_every_branch(conn):
    iid = _issue(conn, "approve")
    _approve(conn, iid, "design")
    assert _request(iid)[0] == 200 and _request(iid, branch="other")[0] == 200


def test_failed_merge_registers_again_and_landed_one_asks_again(conn):
    iid = _issue(conn, "review")
    _approve(conn, iid)
    conn.execute("UPDATE launch_ok SET at=?", (OLD,))
    conn.commit()
    assert _request(iid)[0] == 200
    tracker.merge_req_mark(conn, _reqs(conn)[0]["id"], "failed", "충돌")
    assert _request(iid)[0] == 200                               # 다시 묻지 않는다
    tracker.merge_req_mark(conn, _reqs(conn)[1]["id"], "merged", "abc1234")
    assert _request(iid)[0] == 409 and len(_reqs(conn)) == 2
    _landed_at(conn, 2, "2020-01-02T00:00:00")
    _approve(conn, iid)
    assert _request(iid)[0] == 200


def test_commits_after_approval_are_logged_not_blocked(conn, world):
    iid = _issue(conn, "review")
    _approve(conn, iid)
    assert _oks(conn)[0]["tip"] == _git(world["edge"], "rev-parse", "feat")
    _commit(world["edge"], "feat", "two")
    _commit(world["edge"], "feat", "three")
    assert _request(iid)[0] == 200
    assert "[머지 승인] 승인 뒤 커밋 2개가 더 붙었다" in _logs(conn, iid)


def test_rewritten_branch_is_logged_without_a_count(conn, world):
    iid = _issue(conn, "review")
    _approve(conn, iid)
    _git(world["edge"], "branch", "-f", "feat", "develop")
    _commit(world["edge"], "feat", "again")
    assert _request(iid)[0] == 200
    assert "[머지 승인] 브랜치 끝이 바뀌었다" in _logs(conn, iid)


def test_same_tip_leaves_no_extra_line(conn):
    iid = _issue(conn, "review")
    _approve(conn, iid)
    _request(iid)
    assert not [t for t in _logs(conn, iid) if t.startswith("[머지 승인]")]


def test_landing_in_the_same_second_spends_the_approval(conn):
    iid = _issue(conn, "review")
    _approve(conn, iid)
    _request(iid)
    _landed_at(conn, 1, _oks(conn)[0]["at"])
    assert _request(iid)[0] == 409


# ---- 머지 화면의 단추 — 새로 합치기로 정하는 길도 같은 막이를 지난다 -----------------------

def _press(name, rid):
    code, body, loc = getattr(merge_queue, name)(rid, {})
    return tracker_state(rid), body, loc


def tracker_state(rid):
    c = tracker.connect()
    try:
        return tracker.merge_req(c, rid)["state"]
    finally:
        c.close()


def test_retry_after_another_row_landed_is_refused(conn):
    iid = _issue(conn, "review")
    _approve(conn, iid)
    conn.execute("UPDATE launch_ok SET at=?", (OLD,))
    conn.commit()
    _request(iid)
    tracker.merge_req_mark(conn, 1, "failed", "충돌")
    _request(iid)
    tracker.merge_req_mark(conn, 2, "merged", "abc1234")
    state, body, loc = _press("handle_retry", 1)
    assert state == "failed" and loc == ""
    assert "재시도하지 못했다" in body and "[머지 승인]" in body and f"issue-ask {iid} --approve merge --branch feat" in body
    _landed_at(conn, 2, "2020-01-02T00:00:00")
    _approve(conn, iid)
    assert _press("handle_retry", 1)[0] == "approved"


def test_retry_after_the_approval_was_taken_back(conn):
    iid = _issue(conn, "review")
    _approve(conn, iid)
    _request(iid)
    tracker.merge_req_mark(conn, 1, "failed", "충돌")
    _answer(_ask(conn, iid), opt="2", text="이름을 바꾼다")
    got, body, loc = _press("handle_retry", 1)
    assert got == "failed" and loc == "" and "--approve merge" in body
    _approve(conn, iid)
    assert _press("handle_retry", 1)[0] == "approved"


@pytest.mark.parametrize("press, state", [("handle_retry", "failed"), ("handle_approve", "waiting")])
def test_buttons_after_the_mode_became_gated(conn, press, state):
    iid = _issue(conn, "do")
    _request(iid)
    tracker.merge_req_mark(conn, 1, state, "충돌")
    conn.execute("UPDATE issue SET launch_mode='review' WHERE id=?", (iid,))
    conn.commit()
    got, body, loc = _press(press, 1)
    assert got == state and loc == "" and "--approve merge" in body
    _approve(conn, iid)
    assert _press(press, 1)[0] == "approved"


@pytest.mark.parametrize("mode", ["", "do"])
@pytest.mark.parametrize("press, state", [("handle_retry", "failed"), ("handle_approve", "waiting")])
def test_buttons_are_unchanged_for_open_modes(conn, mode, press, state):
    iid = _issue(conn, mode)
    _request(iid)
    tracker.merge_req_mark(conn, 1, state, "충돌")
    assert _press(press, 1)[0] == "approved"


# ---- 방향이 빈 이슈로 돌아가는 길 — 부른 세션이 뜬 이슈의 방향을 빌린다 ---------------------------

SID = "ab12cd34"


def _launched(conn, iid, bg=SID):
    tracker.add_session(conn, iid, f"s-{iid}", bg_id=bg)


@contextlib.contextmanager
def _as_session(sid=SID, name="merge-request"):
    tracker.set_src("cli", name, sid)
    try:
        yield
    finally:
        tracker.clear_src()


def _hole(conn, a_mode="review", b_mode=""):
    a, b = _issue(conn, a_mode), _issue(conn, b_mode)
    _launched(conn, a)
    return a, b


@pytest.mark.parametrize("a_mode", ["approve", "review"])
def test_session_of_a_gated_issue_cannot_merge_through_a_blank_one(conn, a_mode):
    a, b = _hole(conn, a_mode)
    _approve(conn, a)
    _approve(conn, a, "design")                                  # A 의 승인은 B 에 안 통한다
    with _as_session():
        code, text = _request(b)
    assert code == 409 and _reqs(conn) == [] and _logs(conn, b) == []
    why, cmd, after = text.split("\n")
    assert f"#{a}" in why and f"「{defaults.SESSION_MODE_WORD[a_mode]}」" in why and "[머지 승인]" in why
    assert f"issue-ask {b} --approve merge --branch feat --repo edge" in cmd
    assert f"issue-attach {b}" in after and f"issue-wait-decision {b}" in after
    assert "처리" not in text                                     # 세션에는 비켜 가는 길을 안 알린다
    _approve(conn, b, "design")
    with _as_session():
        assert _request(b)[0] == 409
    _approve(conn, b)
    with _as_session():
        assert _request(b)[0] == 200 and _request(b, branch="other")[0] == 409


@pytest.mark.parametrize("a_mode, b_mode", [("", ""), ("do", ""), ("design", ""), ("probe", ""), ("review", "do"),
                                            ("approve", "do")])
def test_only_gated_modes_are_borrowed_and_a_written_one_wins(conn, a_mode, b_mode):
    _a, b = _hole(conn, a_mode, b_mode)
    with _as_session():
        assert _request(b)[0] == 200


def test_who_calls_decides_the_borrowing(conn):
    a, b = _hole(conn)
    assert _request(b)[0] == 200                                 # 사람
    tracker.merge_req_mark(conn, 1, "failed", "충돌")
    tracker.attach_session(conn, a, "ff00ff00", {"name": "n", "sid": ""})
    for sid in ("", "0123abcd", "ff00ff00"):                     # 사람 터미널, 모르는 세션, 발사가 아니라 붙은 세션
        with _as_session(sid):
            assert _request(b)[0] == 200, sid
        tracker.merge_req_mark(conn, _reqs(conn)[-1]["id"], "failed", "충돌")
    with _as_session():
        assert _request(b)[0] == 409


def test_latest_launch_of_the_session_counts(conn):
    a, b = _hole(conn)
    _launched(conn, _issue(conn, "do"))
    with _as_session():
        assert _request(b)[0] == 200


def test_borrowed_mode_is_read_from_the_team_number(conn):
    old, b = _hole(conn)
    new = _issue(conn)
    _seal(conn, old, new)
    teampromote._move_launch(conn, old, new)
    team_fixture.joined(conn)
    with _as_session():
        assert f"#{new}" in launchmode.refusal(conn, b, "edge", "feat")


def test_commits_after_a_borrowed_approval_are_logged(conn, world):
    _a, b = _hole(conn)
    _approve(conn, b)
    _commit(world["edge"], "feat", "two")
    with _as_session():
        assert _request(b)[0] == 200
    assert "[머지 승인] 승인 뒤 커밋 1개가 더 붙었다" in _logs(conn, b)


def test_blank_issue_asks_and_registers_over_http(conn):
    """거절 → 그 명령(`issue-ask <B> --approve merge`) → 사람의 답 → 등록까지, 방향이 빈 채로."""
    _a, b = _hole(conn)
    hdrs = {"X-Watchdog-Token": TOKEN, "X-Watchdog-Src": "cli:merge-request", "X-Watchdog-Session": SID}
    q = urllib.parse.urlencode({"branch": "feat", "green": "초록", "repo": "edge"})

    def register():
        with LiveConsole() as c:
            return c.request("POST", f"/issues/{b}/merge-request?{q}", headers=hdrs, body=b"")[0]
    assert register() == 409
    code, page = _post(b, kind="merge", repo="edge", branch="feat", text=_card())
    assert code == 200, page
    _answer(tracker.decisions(conn, b)[-1]["id"], opt="1")
    assert tracker.get(conn, b)["launch_mode"] == "" and register() == 200


def test_answer_on_the_blank_issue_reaches_the_attached_session(conn, monkeypatch):
    """거절 글대로 붙은 세션이면 B 의 답이 그 세션에 간다 — B 에는 발사분이 없어 새 회차가 못 뜬다."""
    _a, b = _hole(conn)
    _ask(conn, b)
    monkeypatch.setattr(batch.peersock, "lookup", lambda sid: {"bg": SID, "sid": sid, "sock": "/s", "status": "idle"})
    assert batch._decision_live_session(conn, b) is None
    tracker.attach_session(conn, b, SID, {"name": "n", "sid": SID + "-1111"})
    assert batch._decision_live_session(conn, b)["bg"] == SID


@pytest.mark.parametrize("a_mode", ["approve", "review"])
def test_next_round_of_the_blank_issue_keeps_the_merge_approval(conn, a_mode):
    """B 가 그 뒤 회차(수리, 답 재개)로 떠 방향이 적혀도 받은 머지 승인이 선다 — 「설계 확인」을 물려받으면 설계 승인을 새로
    물을 뻔했다."""
    a = _issue(conn, a_mode)
    b = _issue(conn, parent_id=a)
    assert launchmode.auto(conn, tracker.get(conn, b)) == a_mode
    _approve(conn, b)
    mode = launchmode.auto(conn, tracker.get(conn, b))
    assert mode == "review"
    launchmode.record(conn, b, mode)
    assert _request(b)[0] == 200


@pytest.mark.parametrize("press, state", [("handle_retry", "failed"), ("handle_approve", "waiting")])
def test_buttons_on_a_blank_issue_borrow_only_for_a_session(conn, press, state):
    """머지 화면의 단추는 사람의 결정이라 빈 방향이면 그대로 지난다. 세션이 단추를 부르면 등록과 같다."""
    _a, b = _hole(conn)
    _request(b)
    tracker.merge_req_mark(conn, 1, state, "충돌")
    with _as_session():
        got, body, _loc = _press(press, 1)
    assert got == state and f"issue-ask {b} --approve merge" in body
    assert _press(press, 1)[0] == "approved"


# ---- 거둔 승인과 머지 큐 ------------------------------------------------------------

def _state(conn, rid):
    return tracker.merge_req(conn, rid)["state"]


def _taken(conn, iid):
    return [t for t in _logs(conn, iid) if "거뒀다" in t or "큐에서 내렸다" in t]


def _reopen(did, hdrs=None):
    with LiveConsole() as c:
        code, _h, page = c.request("POST", f"/decisions/{did}/reopen", headers={**FORM, **(hdrs or {})},
                                   body=urllib.parse.urlencode({"token": TOKEN}).encode())
    assert code == 302, page


@pytest.mark.parametrize("state", ["approved", "waiting"])
@pytest.mark.parametrize("how", ["answer", "reopen"])
def test_taking_back_pulls_the_queued_request(conn, how, state):
    iid = _issue(conn, "review")
    did = _approve(conn, iid)
    _request(iid)
    _approve(conn, iid, branch="other")
    _request(iid, branch="other")
    tracker.merge_req_mark(conn, 1, state, "자동 처리 대기")
    if how == "answer":
        did = _ask(conn, iid)
        _answer(did, opt="2", text="이름을 바꾼다")
    else:
        _reopen(did)
    assert (_state(conn, 1), _state(conn, 2)) == ("canceled", "approved")      # 다른 브랜치는 그대로
    assert tracker.merge_req(conn, 1)["detail"].startswith("승인을 거둬 내림")
    (line,) = _taken(conn, iid)
    seq = tracker.get_decision(conn, did)["seq"]
    assert f"결정 {iid}.{seq} " in line and "머지 큐에서 내렸다: 큐 1(edge feat)" in line and "큐 2" not in line
    assert _request(iid)[0] == 409
    _approve(conn, iid)
    assert _request(iid)[0] == 200                               # 다시 승인받으면 다시 오른다


@pytest.mark.parametrize("raced", [False, True])
def test_running_request_is_left_and_said(conn, monkeypatch, raced):
    iid = _issue(conn, "review")
    _approve(conn, iid)
    _request(iid)
    if raced:                                                    # 읽은 뒤 워커가 집었다
        real = tracker.merge_req_cancel
        monkeypatch.setattr(tracker, "merge_req_cancel",
                            lambda c, rid, d="": tracker.merge_req_claim(c, rid, "처리 중") and real(c, rid, d))
    else:
        tracker.merge_req_claim(conn, 1, "처리 중")
    _answer(_ask(conn, iid), opt="2")
    assert _state(conn, 1) == "running" and _oks(conn) == []
    (line,) = _taken(conn, iid)
    assert "이미 합치기 시작해 내리지 못했다: 큐 1(edge feat)" in line and "큐에서 내렸다" not in line


@pytest.mark.parametrize("hdrs", [{"X-Watchdog-Src": "cli:issue-answer", "X-Watchdog-Session": "ab12cd34"},
                                  {auth.CALLER_HEADER: "session"}])
def test_session_answer_leaves_the_queue(conn, hdrs):
    iid = _issue(conn, "review")
    _approve(conn, iid)
    _request(iid)
    _answer(_ask(conn, iid), hdrs, opt="2")
    assert _state(conn, 1) == "approved" and len(_oks(conn)) == 1 and _taken(conn, iid) == []


def test_reopening_one_of_two_approvals_keeps_the_request(conn):
    iid = _issue(conn, "review")
    first, _second = _approve(conn, iid), _approve(conn, iid)
    _request(iid)
    _reopen(first)
    assert _state(conn, 1) == "approved" and _taken(conn, iid) == [] and _request(iid, branch="other")[0] == 409


def test_session_reopen_leaves_no_request_without_its_approval(conn):
    iid = _issue(conn, "review")
    did = _approve(conn, iid)
    _request(iid)
    _reopen(did, {"X-Watchdog-Src": "cli:issue-answer", "X-Watchdog-Session": SID})
    assert _oks(conn) == [] and _state(conn, 1) == "canceled" and len(_taken(conn, iid)) == 1


def test_reopening_a_spent_approval_touches_nothing(conn):
    iid = _issue(conn, "review")
    did = _approve(conn, iid)
    _request(iid)
    _landed_at(conn, 1, _oks(conn)[0]["at"])
    conn.execute("UPDATE issue SET launch_mode='do' WHERE id=?", (iid,))
    conn.commit()
    assert _request(iid)[0] == 200
    _reopen(did)
    assert _state(conn, 2) == "approved" and _taken(conn, iid) == []


def test_other_issues_request_stays(conn):
    iid, free = _issue(conn, "review"), _issue(conn, "do")
    _approve(conn, iid)
    _request(free)
    _answer(_ask(conn, iid), opt="2")
    assert _state(conn, 1) == "approved"


def test_request_of_the_old_number_is_pulled_too(conn):
    old, new = _issue(conn, "review"), _issue(conn)
    _approve(conn, old)
    _request(old)
    _seal(conn, old, new)
    teampromote._move_launch(conn, old, new)
    _answer(_ask(conn, new), opt="2")
    assert _state(conn, 1) == "canceled" and "큐 1(edge feat)" in _taken(conn, new)[0]


@pytest.mark.parametrize("how", ["answer", "reopen"])
def test_design_approval_pulls_only_what_passed_by_it(conn, how):
    """설계 승인을 거두면 그것으로 오른 요청만 내린다. 그 승인 전에 오른 것과 따로 머지 승인을 받은 것은 두고 이름을 댄다."""
    iid = _issue(conn, "do")
    _request(iid, branch="other")
    conn.execute("UPDATE merge_request SET created=?", (OLD,))
    conn.execute("UPDATE issue SET launch_mode='approve' WHERE id=?", (iid,))
    conn.commit()
    did = _approve(conn, iid, "design")
    _request(iid)
    _approve(conn, iid, repo="claude")
    _request(iid, repo="claude")
    if how == "answer":
        _answer(_ask(conn, iid, "design"), opt="2")
    else:
        _reopen(did)
    assert [r["state"] for r in _reqs(conn)] == ["approved", "canceled", "approved"]
    (line,) = _taken(conn, iid)
    assert "머지 큐에서 내렸다: 큐 2(edge feat)" in line
    assert "그대로 간다: 큐 1(edge other), 큐 3(claude feat)" in line


def test_design_approval_covers_a_request_a_person_retried_by_it(conn):
    iid = _issue(conn, "do")
    _request(iid)
    tracker.merge_req_mark(conn, 1, "failed", "충돌")
    conn.execute("UPDATE merge_request SET created=?", (OLD,))
    conn.execute("UPDATE issue SET launch_mode='approve' WHERE id=?", (iid,))
    conn.commit()
    _approve(conn, iid, "design")
    assert _press("handle_retry", 1)[0] == "approved"
    _answer(_ask(conn, iid, "design"), opt="2")
    assert _state(conn, 1) == "canceled"


@pytest.mark.parametrize("mode", ["", "do"])
def test_design_approval_of_an_open_mode_pulls_nothing(conn, mode):
    iid = _issue(conn, "approve")
    _approve(conn, iid, "design")
    _request(iid)
    conn.execute("UPDATE issue SET launch_mode=? WHERE id=?", (mode, iid))
    conn.commit()
    _answer(_ask(conn, iid, "design"), opt="2")
    assert _state(conn, 1) == "approved" and "다시 승인받아야" not in _taken(conn, iid)[0]


# ---- 화면의 사람에게만 알리는 길 --------------------------------------------------------

@pytest.mark.parametrize("press, state", [("retry", "failed"), ("approve", "waiting")])
def test_refused_button_tells_a_person_how_to_go_without_a_card(conn, press, state):
    iid = _issue(conn, "review")
    _approve(conn, iid)
    _request(iid)
    tracker.merge_req_mark(conn, 1, state, "충돌")
    conn.execute("DELETE FROM launch_ok")
    conn.commit()

    def push(hdrs):
        with LiveConsole() as c:
            return c.request("POST", f"/merge/1/{press}", headers={**FORM, **hdrs},
                             body=urllib.parse.urlencode({"token": TOKEN}).encode())[2]
    page = push({})
    assert "「방향」" in page and "「처리」" in page and f"#{iid}" in page and "--approve merge" in page
    for hdrs in ({auth.CALLER_HEADER: "session"}, {"X-Watchdog-Src": "cli:x", "X-Watchdog-Session": SID}):
        page = push(hdrs)
        assert "--approve merge" in page and "「처리」" not in page
    assert _state(conn, 1) == state
    assert "처리" not in _request(iid)[1]                         # 세션이 읽는 등록 거절 글


# ---- 승인으로 치는 답 ------------------------------------------------------------

@pytest.mark.parametrize("hdrs, fields", [
    ({"X-Watchdog-Src": "cli:issue-answer", "X-Watchdog-Session": "ab12cd34"}, {"opt": "1"}),
    ({"X-Watchdog-Src": "cli:issue-answer"}, {"opt": "1"}),
    ({auth.CALLER_HEADER: "session"}, {"opt": "1"}),            # bin/console post 는 web 으로 온다
    ({}, {"opt": "1", "via": "session"}),
    ({}, {"opt": "2"}), ({}, {"opt": "2", "text": "머리글을 고친다"}), ({}, {"text": "승인한다"})])
def test_answers_that_are_not_an_approval(conn, hdrs, fields):
    iid = _issue(conn, "review")
    did = _ask(conn, iid)
    _answer(did, hdrs, **fields)
    row = tracker.get_decision(conn, did)
    assert row["state"] == "answered"
    assert _oks(conn) == [] and _request(iid)[0] == 409
    said = [t for t in _logs(conn, iid) if t.startswith("[머지 승인] 결정")]
    assert bool(said) == (fields.get("opt") == "1")              # 승인을 고른 답인데 안 쳤으면 까닭을 남긴다


def test_later_fix_answer_takes_the_approval_back(conn):
    iid = _issue(conn, "review")
    did = _approve(conn, iid)
    assert len(_oks(conn)) == 1
    _answer(_ask(conn, iid, branch="other"), opt="2")            # 다른 브랜치의 답은 상관없다
    assert len(_oks(conn)) == 1
    _answer(_ask(conn, iid), opt="2", text="이름을 바꾼다")
    assert _oks(conn) == [] and _request(iid)[0] == 409
    _answer(did, opt="1")
    assert _request(iid)[0] == 200


def test_taking_back_leaves_one_line(conn):
    iid = _issue(conn, "review")
    _approve(conn, iid)
    did = _ask(conn, iid)
    _answer(did, opt="2")
    _answer(did, opt="2")                                        # 거둘 것이 없으면 줄도 없다
    seq = tracker.get_decision(conn, did)["seq"]
    assert [t for t in _logs(conn, iid) if "거뒀다" in t] == [
        f"[머지 승인] 결정 {iid}.{seq} 의 답으로 먼저 받은 승인을 거뒀다 — 다시 승인받아야 합친다"]


@pytest.mark.parametrize("hdrs", [{"X-Watchdog-Src": "cli:issue-answer", "X-Watchdog-Session": "ab12cd34"},
                                  {auth.CALLER_HEADER: "session"}])
def test_session_answer_does_not_take_the_approval_back(conn, hdrs):
    iid = _issue(conn, "review")
    did = _approve(conn, iid)
    _answer(_ask(conn, iid), hdrs, opt="2")
    _answer(did, hdrs, text="고친다")
    assert len(_oks(conn)) == 1 and _request(iid)[0] == 200


def test_approval_without_its_record_says_so(conn):
    iid = _issue(conn, "review")
    did = _ask(conn, iid)
    conn.execute("DELETE FROM launch_ask")
    conn.commit()
    _answer(did, opt="1")
    assert [t for t in _logs(conn, iid) if "승인으로 적지 못했다" in t and t.startswith("[머지 승인]")]
    plain = tracker.add_decision(conn, iid, title="보통 결정", body="", options=["가", "나"])
    n = len(_logs(conn, iid))
    _answer(plain, opt="1")
    assert len(_logs(conn, iid)) == n + 1                        # `[결정]` 한 줄뿐


def test_reopened_answer_is_no_longer_an_approval(conn):
    iid = _issue(conn, "review")
    did = _approve(conn, iid)
    tracker.reopen_decision(conn, did)
    assert _oks(conn) == [] and _request(iid)[0] == 409


def test_ordinary_decision_grants_nothing(conn):
    iid = _issue(conn, "review")
    did = issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, _card()), _card())   # issue-log 로 흉내 낸 카드
    _answer(did, opt="1")
    assert _oks(conn) == [] and _request(iid)[0] == 409


def test_bulk_answers_grant_the_approval(conn):
    iid = _issue(conn, "review")
    did = _ask(conn, iid)
    other = tracker.add_decision(conn, iid, title="다른 것", body="", options=["가", "나"])
    form = {"token": TOKEN, "d": [did, other], f"d{did}_opt": "1", f"d{other}_opt": "2"}
    with LiveConsole() as c:
        code, _h, page = c.request("POST", f"/issues/{iid}/decisions/answers", headers={**FORM, "Accept": "application/json"},
                                   body=urllib.parse.urlencode(form, doseq=True).encode())
    assert code == 200 and json.loads(page)["ok"] == [did, other]
    (ok,) = _oks(conn)
    assert (ok["issue_id"], ok["kind"], ok["repo"], ok["branch"], ok["did"]) == (iid, "merge", "edge", "feat", did)
    assert _request(iid)[0] == 200


def test_as_suggested_bulk_and_timer_leave_the_card_open(conn):
    iid = _issue(conn, "review")
    did = _ask(conn, iid)
    form = {"token": TOKEN, "d": f"{did}:1"}
    with LiveConsole() as c:
        _c, _h, page = c.request("POST", f"/issues/{iid}/decisions/accept-proposals", body=urllib.parse.urlencode(form).encode(),
                                 headers={**FORM, "Accept": "application/json"})
    assert json.loads(page)["ok"] == []
    row = tracker.get_decision(conn, did)
    assert row["state"] == "open" and not decisions.auto_confirmable(row)
    assert not decisions.confirm_default(conn, row, by="default-auto")
    assert _oks(conn) == []


def test_approval_failure_keeps_the_answer(conn, monkeypatch, capsys):
    iid = _issue(conn, "review")
    did = _ask(conn, iid)

    def boom(*a, **kw):
        raise RuntimeError("뜻밖")
    monkeypatch.setattr(launchmode, "approve_on_answer", boom)
    _answer(did, opt="1")
    assert tracker.get_decision(conn, did)["state"] == "answered"
    assert len([t for t in _logs(conn, iid) if "승인으로 적지 못했다" in t and "RuntimeError" in t]) == 1
    plain = tracker.add_decision(conn, iid, title="보통 결정", body="", options=["가", "나"])
    _answer(plain, opt="1")
    assert len([t for t in _logs(conn, iid) if "적지 못했다" in t]) == 1
    assert "승인 기록 실패" in capsys.readouterr().err


# ---- 번호가 바뀌는 길 -------------------------------------------------------------

def test_card_carried_to_the_follow_up_still_grants(conn):
    iid = _issue(conn, "review")
    kid = _issue(conn, "review", parent_id=iid)
    _ask(conn, iid)
    assert issues._carry_decisions(conn, iid, kid, tracker.unanswered_decisions(conn, iid)) == 1
    (row,) = tracker.unanswered_decisions(conn, kid)
    _answer(row["id"], opt="1")
    assert _request(kid)[0] == 200


def test_carried_card_keeps_two_options_and_its_target(conn):
    iid = _issue(conn, "review")
    kid = _issue(conn, parent_id=iid)
    _ask(conn, iid)
    issues._carry_decisions(conn, iid, kid, tracker.unanswered_decisions(conn, iid))
    (row,) = tracker.unanswered_decisions(conn, kid)
    assert tracker.decision_options(row) == [YES["merge"], FIX] and TARGET in row["body"]


TEAM = 150


def _team(conn, mode="review"):
    joined(conn, login="me")
    team_issue(conn, TEAM, assignee="me", size="S")
    conn.execute("UPDATE issue SET launch_mode=? WHERE id=?", (mode, TEAM))
    conn.commit()
    return TEAM


def _renumber(conn, old, new):
    row = dict(tracker.get_decision(conn, old))
    row.update(id=new, seq=1, options=tracker.decision_options(row), log_id=None)
    with teamschema.applying(conn, "t"):
        teampush.renumber_decision(conn, TEAM, old, row)


def test_team_decision_renumbered_before_the_answer(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch)                            # 못 닿는다 — 임시 번호로 선다
    iid = _team(conn)
    did = _ask(conn, iid)
    _renumber(conn, did, 301)
    assert [r["did"] for r in conn.execute("SELECT did FROM launch_ask")] == [301]
    _answer(301, opt="1")
    assert [o["did"] for o in _oks(conn)] == [301]
    assert launchmode.refusal(conn, iid, "edge", "feat") == ""


def test_team_decision_renumbered_after_the_approval(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch)
    iid = _team(conn)
    did = _approve(conn, iid)
    _renumber(conn, did, 301)
    assert [o["did"] for o in _oks(conn)] == [301]
    assert launchmode.refusal(conn, iid, "edge", "feat") == ""
    assert f"결정 {iid}.1 로 승인됐다" in launchmode.stop_section(conn, iid, "review")


def test_ask_survives_a_renumber_between_making_and_noting(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch)
    iid = _team(conn)
    real = tracker.add_decision

    def raced(*a, **kw):
        did = real(*a, **kw)
        _renumber(conn, did, 301)
        return did
    monkeypatch.setattr(tracker, "add_decision", raced)
    assert _ask(conn, iid) == 301
    assert [r["did"] for r in conn.execute("SELECT did FROM launch_ask")] == [301]


def _seal(conn, old, new):
    """팀 올리기의 끝 상태 — 새 행, 결정 대응, 봉한 옛 번호."""
    migrate.ensure_map(conn)
    pairs = {}
    for d in tracker.decisions(conn, old):
        pairs[d["id"]] = real = tracker.add_decision(conn, new, title=d["title"], body=d["body"],
                                                     options=tracker.decision_options(d))
        migrate.map_put(conn, "decision", d["id"], real)
    conn.commit()
    migrate.seal_one(conn, old, new, f"/issues/{new}")
    return pairs


def test_open_card_and_mode_move_to_the_team_number(conn):
    old, new = _issue(conn, "review"), _issue(conn)
    did = _ask(conn, old)
    pairs = _seal(conn, old, new)
    teampromote._move_launch(conn, old, new)
    teampromote._move_launch(conn, old, new)                     # 여러 번 불러도 같다
    assert tracker.get(conn, new)["launch_mode"] == "review" and _request(new)[0] == 409
    _answer(did, opt="1")                                        # 옛 화면의 카드로 답해도 새 번호의 승인이다
    (ok,) = _oks(conn)
    assert (ok["issue_id"], ok["did"]) == (new, pairs[did])
    assert _request(new)[0] == 200


def test_failed_row_of_the_old_number_retries_on_the_moved_approval(conn):
    old, new = _issue(conn, "review"), _issue(conn)
    _approve(conn, old)
    _request(old)
    tracker.merge_req_mark(conn, 1, "failed", "충돌")
    _seal(conn, old, new)
    teampromote._move_launch(conn, old, new)
    team_fixture.joined(conn)
    assert _press("handle_retry", 1)[0] == "approved"
    tracker.merge_req_mark(conn, 1, "failed", "충돌")
    conn.execute("DELETE FROM launch_ok")
    conn.commit()
    state, body, _loc = _press("handle_retry", 1)
    assert state == "failed" and f"issue-ask {new} --approve merge" in body


def test_given_approval_moves_to_the_team_number(conn):
    old, new = _issue(conn, "review"), _issue(conn)
    did = _approve(conn, old)
    pairs = _seal(conn, old, new)
    teampromote._move_launch(conn, old, new)
    (ok,) = _oks(conn)
    assert (ok["issue_id"], ok["did"]) == (new, pairs[did]) and _request(new)[0] == 200


def test_move_keeps_a_mode_already_set_on_the_new_number(conn):
    old, new = _issue(conn, "do"), _issue(conn, "approve")
    launchmode.move(conn, old, new, {})
    assert tracker.get(conn, new)["launch_mode"] == "approve"


def test_moved_mode_does_not_come_back_after_a_person_clears_it(conn):
    old, new = _issue(conn, "review"), _issue(conn)
    launchmode.move(conn, old, new, {})
    conn.execute("UPDATE issue SET launch_mode='' WHERE id=?", (new,))      # 사람이 「정하지 않음」으로
    conn.commit()
    launchmode.move(conn, old, new, {})
    assert tracker.get(conn, new)["launch_mode"] == ""


def test_late_first_mode_still_moves(conn):
    old, new = _issue(conn), _issue(conn)
    launchmode.move(conn, old, new, {})
    conn.execute("UPDATE issue SET launch_mode='approve' WHERE id=?", (old,))
    conn.commit()
    launchmode.move(conn, old, new, {})
    assert tracker.get(conn, new)["launch_mode"] == "approve"


def test_move_to_a_row_that_is_not_there_yet_keeps_the_mode(conn):
    old = _issue(conn, "review")
    launchmode.move(conn, old, old + 500, {})
    assert tracker.get(conn, old)["launch_mode"] == "review"


def test_child_of_the_old_number_still_inherits(conn):
    old, new = _issue(conn, "review"), _issue(conn)
    kid = _issue(conn, parent_id=old)
    tracker.setting_set(conn, "launch.mode", "do")
    _seal(conn, old, new)
    teampromote._move_launch(conn, old, new)
    team_fixture.joined(conn)
    assert launchmode.auto(conn, tracker.get(conn, kid)) == "review"


def test_landing_under_the_old_number_spends_the_moved_approval(conn):
    old, new = _issue(conn, "review"), _issue(conn)
    _approve(conn, old)
    conn.execute("UPDATE launch_ok SET at=?", (OLD,))
    conn.commit()
    assert _request(old)[0] == 200
    _seal(conn, old, new)
    teampromote._move_launch(conn, old, new)
    assert launchmode.refusal(conn, new, "edge", "feat") == ""
    tracker.merge_req_mark(conn, _reqs(conn)[0]["id"], "merged", "abc1234")
    assert _request(new)[0] == 409


# ---- 카드의 꼴 ------------------------------------------------------------------

@pytest.mark.parametrize("kind, title", [("design", "[설계 승인] 이 방법으로 만들까"),
                                         ("merge", "[머지 승인] 만든 것을 원래 코드에 합칠까")])
def test_card_reads_as_two_fixed_options(conn, kind, title):
    d = tracker.parse_decision(_card(kind))
    assert (d["title"], d["options"], d["default_opt"]) == (title, [YES[kind], FIX], None)
    assert tracker.parse_decision(_card(kind, title="목록 고친 것을 합칠까"))["title"].endswith("] 목록 고친 것을 합칠까")
    row = tracker.get_decision(conn, _ask(conn, _issue(conn), kind))
    m = decision_panel.models([row])[0]
    assert m["suggest"] is None and m["proposal"] is None and not m["bulk"]
    assert not (m["has_prop"] or m["has_pre"] or m["sug"] or m["free"])
    heads = [o["head"] for q in m["qs"] for o in q["opts"]]
    assert len(heads) == 2 and heads[0].startswith("승인한다") and heads[1].startswith("고칠 곳을 적는다")
    assert not any(o["prop"] or o["pre"] or o["rec"] for q in m["qs"] for o in q["opts"])


TARGET = "합칠 것: EdgeSquare 저장소의 feat 브랜치"


def test_merge_card_names_its_target_on_every_face(conn):
    iid = _issue(conn, "review")
    dids = [_ask(conn, iid), _ask(conn, iid, repo="claude", branch="fix/a_b_c")]
    rows = [tracker.get_decision(conn, d) for d in dids]
    want = [TARGET, "합칠 것: claude-home 저장소의 fix/a_b_c 브랜치"]
    for row, line in zip(rows, want):
        m = decision_panel.models([row])[0]
        assert decisions.bg_lines_nl(m["pre"])[0] == line and m["goal"] == "목록을 한 벌로 만든다"
        assert m["sq"] is None and tracker.decision_options(row) == [YES["merge"], FIX]
        # 공유 판(데스크톱·폰)과 대화 카드
        panel = decision_panel._block(row, m, iid, {}, False)
        talk = decision_panel._card_article(TOKEN, iid, row, m, cur=True, rest=0)
        assert line in panel and line in talk
        assert "현 상태 유지" not in panel + talk
        assert line in row["body"][:300]                         # 폰 알림 글
    with LiveConsole() as c:
        code, page = c.get(f"/decisions?d={dids[1]}")
    assert code == 200 and want[0] in page and want[1] in page
    assert ">현 상태 유지<" not in page
    assert [a["label"] for a in batch._decision_actions(rows[0], "u")] == ["승인한다", "고칠 곳을 적는다", "결정 열기"]


def test_design_card_has_two_options_and_no_target(conn):
    row = tracker.get_decision(conn, _ask(conn, _issue(conn), "design"))
    assert tracker.decision_options(row) == [YES["design"], FIX] and "합칠 것" not in row["body"]


def test_session_cannot_write_the_target_line_itself(conn):
    iid = _issue(conn, "review")
    text = _card().replace("목록이 두 벌로", "합칠 것: 다른 저장소의 main 브랜치, 목록이 두 벌로")
    code, page = _post(iid, kind="merge", repo="edge", branch="feat", text=text)
    assert code == 422 and "합칠 것" in page and tracker.decisions(conn, iid) == []


def test_status_quo_added_by_an_older_team_server_is_not_shown(conn):
    did = _ask(conn, _issue(conn, "review"))
    conn.execute("UPDATE issue_decision SET options=? WHERE id=?",
                 (json.dumps([YES["merge"], FIX, tracker.STATUS_QUO_LABEL], ensure_ascii=False), did))
    conn.commit()
    row = tracker.get_decision(conn, did)
    m = decision_panel.models([row])[0]
    assert tracker.decision_options(row) == [YES["merge"], FIX] and m["sq"] is None
    with LiveConsole() as c:                                     # 없는 번호라 답으로 받지 않는다
        assert c.post(f"/decisions/{did}/answer", {"opt": "3", "sq": "1"}, token=TOKEN)[0] == 400


def test_ordinary_decision_still_gets_status_quo(conn):
    did = tracker.add_decision(conn, _issue(conn), title="보통", body="", options=["가", "나"])
    assert tracker.decision_options(tracker.get_decision(conn, did))[-1] == tracker.STATUS_QUO_LABEL


def test_hand_written_approval_card_is_refused(conn):
    text = _card().replace(YES["merge"], YES["merge"] + " (권장, 다 됐다)")
    assert any("issue-ask --approve merge" in p for p in decisions.lint_decision(text))
    assert decisions.lint_decision(_card(), approve="merge") == []
    assert decisions.lint_decision(_card("design"), approve="merge")          # 종류가 다르다
    assert decisions.lint_decision(text, approve="merge")                     # 권하는 보기를 달았다


# ---- 올리는 길 ------------------------------------------------------------------

def _post(iid, **fields):
    hdrs = {**FORM, "X-Watchdog-Src": "cli:issue-ask", "X-Watchdog-Session": "ab12cd34"}
    with LiveConsole() as c:
        code, _h, page = c.request("POST", f"/issues/{iid}/approve-ask", headers=hdrs,
                                   body=urllib.parse.urlencode({"token": TOKEN, **fields}).encode())
    return code, page


def test_route_records_what_the_card_asks(conn):
    iid = _issue(conn, "review")
    good = {"kind": "merge", "repo": "edge", "branch": "feat", "text": _card()}
    assert _post(iid, **good, check="1") == (200, "ok")
    assert tracker.decisions(conn, iid) == [] and _logs(conn, iid) == []
    code, page = _post(iid, **good)
    assert code == 200 and page.startswith(f"asked #{iid}.1")
    (a,) = conn.execute("SELECT * FROM launch_ask").fetchall()
    assert (a["issue_id"], a["kind"], a["repo"], a["branch"]) == (iid, "merge", "edge", "feat")
    assert _post(iid, kind="design", text=_card("design"))[0] == 200


@pytest.mark.parametrize("change, code", [
    ({"kind": "deploy"}, 400), ({"branch": ""}, 400), ({"repo": "nope"}, 400), ({"repo": ""}, 400), ({"branch": "gone"}, 400),
    ({"text": "[결정 필요] [머지 승인] 합칠까 — 목록을 고쳤으니 봐 달라 — 1) 승인한다 — 끝 2) 아니다 — 끝"}, 422)])
def test_route_refuses(conn, change, code):
    iid = _issue(conn, "review")
    assert _post(iid, **{"kind": "merge", "repo": "edge", "branch": "feat", "text": _card(), **change})[0] == code
    assert tracker.decisions(conn, iid) == [] and _logs(conn, iid) == []


def test_route_unknown_issue(conn):
    assert _post(999999, kind="design", text=_card("design"))[0] == 404


# ---- 명령 -----------------------------------------------------------------------

def _cli(name="issue-ask"):
    mod_name = name.replace("-", "_") + "_approve_t"
    spec = importlib.util.spec_from_loader(mod_name, importlib.machinery.SourceFileLoader(mod_name, os.path.join(ROOT, "bin", name)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BG = ["--goal", "목록을 한 벌로 만든다", "--bg", "목록이 두 벌로 뜨던 것을 한 벌로 고쳤다"]


def test_cli_dry_run_prints_the_card(monkeypatch, capsys):
    monkeypatch.delenv("WATCHDOG_TOKEN", raising=False)
    _cli().main(["issue-ask", "7", "--approve", "merge", "--branch", "feat", *BG, "--dry-run"])
    out = capsys.readouterr().out.strip()
    assert out == _card() and tracker.parse_decision(out)["options"] == [YES["merge"], FIX]


@pytest.mark.parametrize("args, said", [
    (["--approve", "merge", *BG], "--branch"), (["--approve", "design", "--branch", "x", *BG], "--approve merge 에만"),
    (["--approve", "deploy", *BG], "--approve"), (["--branch", "x", "--title", "가", "--pick", "1", "--why", "나"], "--approve merge"),
    (["--approve", "design", "--opt", "가 => 나", *BG], "--opt"), (["--approve", "design", "--pick", "1", *BG], "--pick"),
    (["--approve", "design", "--why", "가", *BG], "--why"), (["--approve", "design", "--wait", *BG], "--wait"),
    (["--approve", "design", "--short", "가", *BG], "--short"), (["--approve", "design", "--register", *BG], "--register")])
def test_cli_refuses_mixed_flags(args, said):
    with pytest.raises(SystemExit) as e:
        _cli().main(["issue-ask", "7", *args])
    assert said in str(e.value)


def test_cli_posts_with_the_same_repo_the_merge_would_use(conn, world, monkeypatch, capsys, tmp_path):
    iid = _issue(conn, "review")
    _git(world["claude"], "branch", "only")
    monkeypatch.chdir(tmp_path)
    with LiveConsole() as c:
        monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        _cli().main(["issue-ask", str(iid), "--approve", "merge", "--branch", "only", *BG, "--note", "알아 둘 것"])
        with pytest.raises(SystemExit) as e:                     # 두 저장소에 있는 이름은 고르지 않는다
            _cli().main(["issue-ask", str(iid), "--approve", "merge", "--branch", "feat", *BG])
    assert f"asked #{iid}.1" in capsys.readouterr().out and "--repo" in str(e.value)
    (a,) = conn.execute("SELECT * FROM launch_ask").fetchall()
    assert (a["repo"], a["branch"]) == ("claude", "only")
    logs = [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]
    assert logs[0] == "알아 둘 것" and logs[1].startswith("[결정 필요] [머지 승인]") and len(logs) == 2
