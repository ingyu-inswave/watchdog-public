"""발사 길마다 방향을 정하고 이슈에 적는다(이슈 #20611 작업 3).

길을 진짜로 돌리고 `dispatch.run_claude` 대역이 받은 발사문과 이슈의 `launch_mode` 칸으로 잰다. 고르는 차례 자체는
`tests/test_launchmode.py`, 발사문의 글은 `tests/test_issue660.py` 몫이다."""
import importlib.machinery
import importlib.util
import os
import sqlite3

import pytest

import batch
import config
import connectstart
import console
import dispatch
import fieldstart
import forcerelay
import issues
import launchmode
import next_view
import preflight
import repos
import secretary
import secretary_ledger
import sessguard
import sessionlist
import tracker
from helpers import LiveConsole


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))


@pytest.fixture
def fired(monkeypatch):
    """`run_claude` 대역 — [(이슈, 발사문)]."""
    seen = []

    def run(prompt, seq, *a, issue_id=None, **k):
        seen.append((issue_id, prompt))
        return f"lbl-{seq}", 0, f"backgrounded · {len(seen):08x} · x"
    monkeypatch.setattr(dispatch, "run_claude", run)
    return seen


SID = "5e551011-1111-4222-8333-944455556666"


def _console_cli():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "console")
    loader = importlib.machinery.SourceFileLoader("console_cli_20611", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


@pytest.fixture
def post(monkeypatch):
    """`post(누가, 경로, 칸)` — 진짜 콘솔에 그 부름이 싣는 머리 그대로 보낸다 → (상태, 본문).

    `issue-launch` 는 `config.cli_src_headers`, `console` 은 `bin/console` 의 `build_request` 가 지은 머리다. 끝이 `@session` 이면
    클로드 세션 안의 환경이다. `web` 은 브라우저라 머리가 없다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        def go(who, path, fields=None):
            who, _at, inside = who.partition("@")
            for k in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID"):
                monkeypatch.delenv(k, raising=False)
            if inside:
                monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
            _url, heads, body = _console_cli().build_request(c.base, path, list((fields or {}).items()), "tok")
            if who != "console":
                heads = {"Content-Type": heads["Content-Type"],
                         **(config.cli_src_headers("issue-launch") if who == "issue-launch" else {})}
            code, _h, text = c.request("POST", path, heads, body)
            return code, text
        yield go


SESSIONS = ["issue-launch@session", "console@session"]


def _set(conn, **kv):
    for k, v in kv.items():
        tracker.setting_set(conn, f"launch.{k}", v)


def _issue(conn, mode="", *, rounds=0, **kw):
    iid = tracker.create(conn, kw.pop("title", "이슈"), size="S", **kw)
    if mode:
        launchmode.record(conn, iid, mode)
    for n in range(rounds):
        tracker.add_session(conn, iid, f"old{n}", "", f"a{iid:03x}{n:04x}", model="opus", effort="high")
    return iid


def _mode(conn, iid):
    return tracker.get(conn, iid)["launch_mode"]


def _dir(prompt):
    """발사문이 말하는 방향 — 본문 머리와 꼬리를 함께 본다. 둘이 어긋나면 진다."""
    head = prompt.split("\n", 1)[0]
    gate = [m for m, name in (("approve", "설계 확인"), ("review", "머지 전 확인")) if f"(방향 「{name}」" in prompt]
    if head.endswith("설계 검토."):
        assert not gate and "bin}/issue-close" not in prompt
        return "design"
    if head.endswith("조사."):
        assert not gate and "bin}/issue-close" not in prompt
        return "probe"
    assert head.endswith("처리.") and len(gate) < 2, head
    return gate[0] if gate else "do"


def _check(conn, fired, iid, mode):
    assert [i for i, _p in fired][-1] == iid
    assert (_dir(fired[-1][1]), _mode(conn, iid)) == (mode, mode)


def _auto(conn, iid, **kw):
    line = issues._auto_launch(conn, iid, {}, **kw)
    assert line.startswith("launched"), line


# ── 자동 길 ──────────────────────────────────────────────────────────────

AUTO_FIRST = [({"by": "queue"}, "design"), ({"kind": issues.ROUND_ASKED}, "design"), ({"kind": issues.ROUND_SPAWN}, "probe")]
AUTO_REST = [{}, {"kind": issues.ROUND_NEXT, "by": "own"}, {"kind": issues.ROUND_RESUME}, {"kind": issues.ROUND_RESUME, "by": "answer"},
             {"by": "hand"}, {"by": "own"}]


@pytest.mark.parametrize("kw, want", AUTO_FIRST)
def test_first_auto_rounds_read_their_own_setting(conn, fired, kw, want):
    _set(conn, mode="review", auto_mode="design", spawn_mode="probe")
    iid = _issue(conn)
    _auto(conn, iid, **kw)
    _check(conn, fired, iid, want)


@pytest.mark.parametrize("kw", AUTO_REST)
def test_other_auto_rounds_skip_the_first_round_settings(conn, fired, kw):
    _set(conn, mode="review", auto_mode="design", spawn_mode="probe")
    iid = _issue(conn)
    _auto(conn, iid, **kw)
    _check(conn, fired, iid, "review")


@pytest.mark.parametrize("kw", [k for k, _w in AUTO_FIRST] + AUTO_REST)
@pytest.mark.parametrize("mode", ["probe", "design", "approve", "review", "do"])
def test_recorded_direction_wins_on_every_auto_path(conn, fired, kw, mode):
    _set(conn, mode="review" if mode != "review" else "do", auto_mode="probe", spawn_mode="probe")
    iid = _issue(conn, mode)
    _auto(conn, iid, **kw)
    _check(conn, fired, iid, mode)


@pytest.mark.parametrize("kw", [k for k, _w in AUTO_FIRST] + AUTO_REST)
def test_do_console_auto_prompts_are_byte_identical(conn, fired, monkeypatch, kw):
    _set(conn, mode="do")
    iid = _issue(conn, body="본문\n\n## 이번 판 합격선\n- 하나")
    _auto_is_unchanged(conn, fired, monkeypatch, iid, **kw)


def _auto_is_unchanged(conn, fired, monkeypatch, iid, **kw):
    """다음 자동 회차의 발사문이 방향이 생기기 전과 같다 — 본문은 `session_prompt(row)`, 꼬리는 방향을 안 준 `followup_block`."""
    real, tails = issues.followup_block, []

    def spy(*a, **k):
        tails.append(real(*a, **{n: v for n, v in k.items() if n != "mode"}))
        return real(*a, **k)
    monkeypatch.setattr(issues, "followup_block", spy)
    body = issues.session_prompt(tracker.get(conn, iid))
    _auto(conn, iid, **kw)
    assert fired[-1] == (iid, body + tails[0]) and _mode(conn, iid) == "do"


def test_edited_prompt_still_gets_the_direction_tail(conn, fired):
    iid = _issue(conn, "review")
    _auto(conn, iid, prompt_override="사람이 고친 글")
    assert fired[0][1].startswith("사람이 고친 글") and "(방향 「머지 전 확인」" in fired[0][1]


def test_plan_perm_lowers_only_the_auto_prompt(conn, fired):
    iid = _issue(conn, "review")
    _auto(conn, iid, perm_mode="plan")
    assert fired[0][1].split("\n", 1)[0].endswith("설계 검토.") and _mode(conn, iid) == "review"


def test_queue_launch_uses_the_auto_setting(conn, fired, monkeypatch):
    _set(conn, mode="do", auto_mode="approve", queue_cap="2")
    tracker.set_src("web", "판정 칸")       # 사람이 누른 판정이어야 담당이 선다
    iid = _issue(conn)
    tracker.update(conn, iid, owner="claude")
    tracker.clear_src()
    assert issues.launch_ready_now(conn, iid, "승인 대기열 자동 발사", live=0).startswith("launched")
    _check(conn, fired, iid, "approve")


@pytest.mark.parametrize("tag, want", [(issues.SPAWN_TAG, "probe"), (f"{issues.SPAWN_TAG},{issues.ASKED_TAG}", "approve")])
def test_spawn_fire_tells_found_from_asked(conn, fired, tag, want):
    _set(conn, mode="do", auto_mode="approve", spawn_mode="probe")
    iid = _issue(conn, tags=tag)
    assert issues._spawn_fire(conn, tracker.get(conn, iid), "판 밖 발사").startswith("launched")
    _check(conn, fired, iid, want)


def test_decision_resume_of_a_design_round_stays_design(conn, fired):
    """「설계까지」로 띄운 이슈가 결정 답으로 다시 떠도 설계 꼬리다."""
    _set(conn, mode="do")
    iid = _issue(conn)
    code, _h, _l = issues.handle_session_launch(iid, {"prompt": [""], "mode": ["design"], "pf_force": ["1"]})
    assert code == 200
    _check(conn, fired, iid, "design")
    status, *_ = batch._launch_round(conn, iid, tracker.get(conn, iid), {}, "발사분", why="결정 재개")
    assert status == "launched" and len(fired) == 2
    _check(conn, fired, iid, "design")


def test_outside_followup_of_a_review_issue_starts_as_review(conn, fired):
    _set(conn, mode="do")
    iid = _issue(conn, "review", rounds=1, body="b\n\n## 이번 판 합격선\n- 하나")
    code, text = issues.handle_handoff_api(iid, "판 밖 후속", "본문", outside="다른 화면이다")
    assert code == 200, text
    child = fired[-1][0]
    assert child != iid
    _check(conn, fired, child, "review")


def test_opened_by_the_session_of_a_gated_issue_starts_gated(conn, fired):
    _set(conn, mode="do")
    parent = _issue(conn, "approve", rounds=1)
    iid = _issue(conn)
    conn.execute("UPDATE issue SET src_session=? WHERE id=?", (tracker.sessions_for(conn, parent)[0]["bg_id"], iid))
    conn.commit()
    _auto(conn, iid, kind=issues.ROUND_SPAWN)
    _check(conn, fired, iid, "approve")


@pytest.mark.parametrize("out", [("n", 1, "ssh: no route"), ("n", 0, "알 수 없는 출력"), RuntimeError("끊김")])
def test_failed_launch_leaves_the_column(conn, monkeypatch, out):
    def run(*a, **k):
        if isinstance(out, Exception):
            raise out
        return out
    monkeypatch.setattr(dispatch, "run_claude", run)
    _set(conn, mode="review")
    a, b = _issue(conn), _issue(conn, "approve")
    for iid, was in ((a, ""), (b, "approve")):
        assert issues._auto_launch(conn, iid, {}).startswith("launch-failed")
        issues.handle_session_launch(iid, {"mode": ["do"], "pf_force": ["1"]})
        assert _mode(conn, iid) == was


def test_direction_is_recorded_before_the_session_row(conn, fired, monkeypatch):
    """세션이 곧 머지를 올려도 방향이 이미 있다 — 기록 행보다 앞이고, 행 기록이 깨져도 남는다."""
    seen = []

    def boom(c, iid, *a, **k):
        seen.append(_mode(c, iid))
        raise sqlite3.OperationalError("locked")
    monkeypatch.setattr(tracker, "add_session", boom)
    _set(conn, mode="review")
    a, b = _issue(conn), _issue(conn)
    issues._auto_launch(conn, a, {})
    issues.handle_session_launch(b, {"pf_force": ["1"]})
    assert seen == ["review", "review"] and (_mode(conn, a), _mode(conn, b)) == ("review", "review")


def test_record_failure_does_not_turn_a_live_session_into_a_failure(conn, fired, monkeypatch):
    def boom(*a, **k):
        raise sqlite3.OperationalError("locked")
    monkeypatch.setattr(launchmode, "record", boom)
    iid = _issue(conn)
    _auto(conn, iid)
    assert len(tracker.sessions_for(conn, iid)) == 1
    assert [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith("[방향 기록 실패]")]


# ── 방향이 없는 이슈 ─────────────────────────────────────────────────────

def test_secretary_launch_ignores_and_never_records_a_direction(conn, fired):
    _set(conn, mode="review", auto_mode="design")
    iid = _issue(conn, tags=secretary_ledger.TAG)
    want = secretary.build_prompt(conn, tracker.get(conn, iid), gen=secretary.generation(conn, iid))
    _auto(conn, iid, by="queue")
    assert fired[0][1].startswith(want) and "멈추는 자리" not in fired[0][1]
    assert _mode(conn, iid) == ""


def test_modeless_issues_keep_todays_option_values(conn):
    _set(conn, mode="review", auto_mode="design")
    for tags in (secretary_ledger.TAG, tracker.COORD_TAG):
        iid = _issue(conn, tags=tags)
        conn.execute("UPDATE issue SET launch_mode='probe' WHERE id=?", (iid,))
        assert issues.manual_launch_opts(conn, iid)["mode"] == "review"
        assert issues.manual_launch_opts(conn, iid, carry=True)["mode"] == "review"
        assert issues.manual_launch_opts(conn, iid, auto=True)["mode"] == "do"


# ── 손 길 ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("mode, rounds, want", [
    ("", 0, "do"), ("design", 0, "design"), ("design", 1, "do"), ("probe", 1, "do"), ("review", 1, "review"),
    ("approve", 0, "approve")])
@pytest.mark.parametrize("quick", [False, True])
def test_form_values_and_an_empty_direction_follow_manual(conn, fired, mode, rounds, want, quick):
    _set(conn, mode="do", auto_mode="probe")
    iid = _issue(conn, mode, rounds=rounds)
    assert issues.manual_launch_opts(conn, iid)["mode"] == want
    form = {"prompt": [""], "pf_force": ["1"], **({"quick": ["1"]} if quick else {})}
    issues.handle_session_launch(iid, form)
    _check(conn, fired, iid, want)


@pytest.mark.parametrize("mode, rounds", [("", 0), ("", 1), ("review", 0), ("design", 1)])
def test_reservation_window_shows_what_the_wake_launches(conn, fired, mode, rounds):
    _set(conn, mode="do", auto_mode="approve", spawn_mode="probe")
    iid = _issue(conn, mode, rounds=rounds)
    shown = issues.manual_launch_opts(conn, iid, auto=True)["mode"]
    batch._wake_same_issue(conn, iid, "날짜가 됐다", why="날짜 깨우기", by="event")
    _check(conn, fired, iid, shown)
    assert shown == (mode or "do")


@pytest.mark.parametrize("sent, want", [("do", "do"), ("probe", "probe"), ("nonsense", "review")])
def test_a_person_sends_the_direction(conn, fired, sent, want):
    _set(conn, mode="do")
    iid = _issue(conn, "review")
    issues.handle_session_launch(iid, {"mode": [sent], "pf_force": ["1"]})
    _check(conn, fired, iid, want)


@pytest.mark.parametrize("mode", ["approve", "review", "do"])
def test_plan_permission_lowers_the_prompt_but_not_the_record(conn, fired, mode):
    iid = _issue(conn, mode)
    issues.handle_session_launch(iid, {"mode": [mode], "perm_mode": ["plan"], "pf_force": ["1"]})
    assert fired[0][1].split("\n", 1)[0].endswith("설계 검토.") and _mode(conn, iid) == mode
    _set(conn, perm_mode="plan")
    jid = _issue(conn, mode)
    assert [issues.manual_launch_opts(conn, jid, carry=c)["mode"] for c in (False, True)] == ["design", "design"]
    assert issues.launch_opts_default(conn, tracker.get(conn, jid))["mode"] == "design"


def test_a_person_choosing_design_under_plan_is_recorded(conn, fired):
    _set(conn, mode="do", perm_mode="plan")
    iid = _issue(conn)
    issues.handle_session_launch(iid, {"mode": ["design"], "pf_force": ["1"]})
    assert _mode(conn, iid) == "design"


def test_launch_screens_post_the_direction_before_plan_lowers_it(conn):
    """머리 줄 단추와 접이가 내린 값을 실으면 사람이 「설계까지」를 고른 것으로 적힌다."""
    _set(conn, mode="do", perm_mode="plan")
    iid = _issue(conn)
    row, o = tracker.get(conn, iid), issues.manual_launch_opts(conn, iid)
    btn = next_view._launch_btn({"iid": iid, "opts": o, "rounds": [], "mark": False}, "T", "띄우기")
    assert 'name="mode" value="do"' in btn
    fold = issues.launch_fold("T", row, o)
    assert '<option value="do" selected>' in fold.split('name="mode"')[1].split("</select>")[0]


# ── 코드가 방향을 못박은 발사와 권한 모드 plan — 사람이 안 고른 값은 안 적힌다 ──────────

def _field(conn):
    return fieldstart.start(conn, "한빛", "2026-11-24", repo="edge", guard=lambda c, i: sessguard.Verdict(True))["issue"]


def _rule_check(conn):
    iid = _issue(conn, title="규칙 점검: 시험")
    assert issues.launch_new(conn, iid, mode="probe").launched
    return iid


def _connect(conn):
    return connectstart.start(conn, os.path.dirname(os.path.abspath(__file__)),
                              guard=lambda c, i: sessguard.Verdict(True))["issue"]


def _plan(conn):
    iid = _issue(conn)
    issues.handle_session_launch(iid, {"perm_mode": ["plan"], "pf_force": ["1"]})
    return iid


FIXED = [(_field, "probe"), (_rule_check, "probe"), (_connect, None), (_plan, "design")]


@pytest.fixture
def anywhere(monkeypatch, tmp_path):
    monkeypatch.setattr(dispatch, "launch_place", lambda *a, **k: (str(tmp_path), None))
    monkeypatch.setattr(repos, "check_pick", lambda *a, **k: None)
    monkeypatch.setattr(connectstart, "clean_folder", lambda f: f)


@pytest.mark.parametrize("go, told", FIXED)
def test_code_fixed_launches_leave_a_do_console_as_it_was(conn, fired, anywhere, monkeypatch, go, told):
    _set(conn, mode="do")
    iid = go(conn)
    assert fired[0][0] == iid and _mode(conn, iid) == "do"
    assert fired[0][1].split("\n", 1)[0].endswith({"probe": "조사.", "design": "설계 검토.", None: "처리."}[told])
    assert "멈추는 자리" not in fired[0][1]
    _auto_is_unchanged(conn, fired, monkeypatch, iid, kind=issues.ROUND_RESUME)


@pytest.mark.parametrize("go, told", FIXED)
def test_code_fixed_launches_end_at_review_on_a_review_console(conn, fired, anywhere, go, told):
    _set(conn, mode="review")
    iid = go(conn)
    assert _mode(conn, iid) == "review" and ("(방향 「머지 전 확인」" in fired[0][1]) == (told is None)
    _auto(conn, iid, kind=issues.ROUND_RESUME)
    _check(conn, fired, iid, "review")


def test_a_code_fixed_launch_keeps_the_recorded_direction(conn, fired):
    _set(conn, mode="do")
    iid = _issue(conn, "approve")
    assert issues.launch_new(conn, iid, mode="probe").launched
    assert _dir(fired[0][1]) == "probe" and _mode(conn, iid) == "approve"


def test_launch_new_uses_recorded_then_setting_then_the_argument(conn, fired):
    _set(conn, mode="approve")
    a, b, c = _issue(conn), _issue(conn, "review"), _issue(conn, "review")
    assert issues.launch_new(conn, a).launched
    _check(conn, fired, a, "approve")
    assert issues.launch_new(conn, b).launched
    _check(conn, fired, b, "review")
    assert issues.launch_new(conn, c, mode="probe").launched
    assert _dir(fired[-1][1]) == "probe" and _mode(conn, c) == "review"


# ── 세션이 부른 발사 ─────────────────────────────────────────────────────

def _launch(post, who, iid, **fields):
    code, text = post(who, f"/issues/{iid}/session", {"pf_force": "1", **fields})
    assert code in (200, 302), (code, text[:300])


@pytest.mark.parametrize("who", SESSIONS)
@pytest.mark.parametrize("fields", [{}, {"mode": "do"}, {"mode": "do", "quick": "1"}, {"fmt": "json"}])
def test_a_session_launches_the_child_of_a_gated_issue_gated(conn, fired, post, who, fields):
    _set(conn, mode="do")
    iid = _issue(conn, parent_id=_issue(conn, "review", rounds=1))
    _launch(post, who, iid, **fields)
    _check(conn, fired, iid, "review")


@pytest.mark.parametrize("who", SESSIONS)
@pytest.mark.parametrize("mode", ["design", "review"])
@pytest.mark.parametrize("fields", [{}, {"mode": "do"}, {"fmt": "json"}])
def test_a_session_keeps_the_recorded_direction(conn, fired, post, who, mode, fields):
    _set(conn, mode="do")
    iid = _issue(conn, mode, rounds=1)
    _launch(post, who, iid, **fields)
    _check(conn, fired, iid, mode)


@pytest.mark.parametrize("who", SESSIONS + ["issue-launch"])
@pytest.mark.parametrize("fields", [{}, {"fmt": "json"}])
def test_called_launches_read_the_auto_setting_only_on_the_first_round(conn, fired, post, who, fields):
    """세션 안이든, 세션 없는 `issue-launch`(사람 터미널, 배치 `mainfix`)든 같다."""
    _set(conn, mode="do", auto_mode="approve")
    a, b = _issue(conn), _issue(conn, rounds=1)
    for iid, want in ((a, "approve"), (b, "do")):
        _launch(post, who, iid, **fields)
        _check(conn, fired, iid, want)


def test_issue_launch_outside_a_session_may_send_the_direction(conn, fired, post):
    _set(conn, mode="do")
    a, b = _issue(conn, "review", rounds=1), _issue(conn, "design", rounds=1)
    _launch(post, "issue-launch", a, mode="do")
    _check(conn, fired, a, "do")
    _launch(post, "issue-launch", b)
    _check(conn, fired, b, "design")


@pytest.mark.parametrize("who", ["web", "console"])
def test_a_person_on_the_screen_keeps_the_form_rules(conn, fired, post, who):
    _set(conn, mode="do", auto_mode="approve")
    kid = _issue(conn, parent_id=_issue(conn, "review", rounds=1))
    for iid, fields, want in ((_issue(conn), {}, "do"), (_issue(conn, "design", rounds=1), {}, "do"),
                              (_issue(conn, "review"), {"mode": "do"}, "do"), (kid, {}, "do"),
                              (_issue(conn), {"fmt": "json"}, "do"), (_issue(conn, "review"), {"fmt": "json"}, "review")):
        _launch(post, who, iid, **fields)
        _check(conn, fired, iid, want)


def test_rule_check_called_by_a_session_keeps_its_prompt(conn, fired):
    _set(conn, mode="do", auto_mode="approve")
    tracker.set_src("web", "POST /rules/fix", session=SID)
    try:
        iid = _rule_check(conn)
    finally:
        tracker.clear_src()
    assert _dir(fired[0][1]) == "probe" and _mode(conn, iid) == "do"


@pytest.mark.parametrize("who", SESSIONS)
def test_session_calls_cannot_edit_the_column(conn, post, who):
    iid = _issue(conn, "review")
    row = dict(tracker.get(conn, iid))
    full = {k: str(row[k] or "") for k in ("body", "state", "prio", "kind", "tags", "size", "owner")}
    post(who, f"/api/issues/{iid}", {"launch_mode": "do"})
    post(who, f"/issues/{iid}/set", {"set": "launch_mode", "launch_mode": "do", "fmt": "json"})
    post(who, f"/issues/{iid}/set", {"set": "launch_mode,prio", "launch_mode": "do", "prio": "high", "fmt": "json"})
    assert tracker.get(conn, iid)["prio"] == "high"
    post(who, f"/issues/{iid}", {**full, "title": "새 제목", issues.PRESET_FORM_MARK: "1", "launch_mode": "do"})
    assert _mode(conn, iid) == "review"


# ── 같은 일을 잇는 길 ────────────────────────────────────────────────────

@pytest.mark.parametrize("who", SESSIONS + ["web"])
def test_the_session_list_launches_the_child_of_a_gated_issue_gated(conn, fired, post, who):
    _set(conn, mode="do")
    iid = _issue(conn, parent_id=_issue(conn, "review", rounds=1))
    post(who, "/sessions/launch", {"token": "tok", "iid": str(iid), "back": "talk"})
    _check(conn, fired, iid, "review")


@pytest.mark.parametrize("mode, want", [("", "do"), ("design", "design"), ("probe", "probe"), ("review", "review")])
def test_relaunch_from_the_session_list_carries_the_direction(conn, fired, mode, want):
    _set(conn, mode="do", auto_mode="approve")
    iid = _issue(conn, mode)
    tracker.attach_session(conn, iid, "a0000001", {"sid": ""}, origin="attach")
    code, msg, _loc = sessionlist.handle_launch({"iid": [str(iid)], "s": ["a0000001"]})
    assert code == 200, msg
    _check(conn, fired, iid, want)


@pytest.mark.parametrize("mode, want", [("", "do"), ("design", "design"), ("approve", "approve")])
def test_moving_to_a_new_session_carries_the_direction(conn, fired, mode, want):
    _set(conn, mode="do", auto_mode="probe")
    iid = _issue(conn, mode, rounds=1)
    row = tracker.get(conn, iid)
    bg, _brief = forcerelay._launch(conn, iid, row, {}, "인계문", forcerelay.Deps(), lambda s: None)
    assert bg
    _check(conn, fired, iid, want)
