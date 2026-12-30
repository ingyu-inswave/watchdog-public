"""#20836 Task 8 — 합격선의 「밖」이 열린 이슈가 이미 하는 일이면 번호를 적거나 `--not-same` 으로 지나기 전에는 거절한다."""
import importlib.machinery
import importlib.util
import os
import urllib.error

import pytest

import console
import decisions
import issues
import migrate
import scopeout
import tracker
from helpers import LiveConsole, new_issue

TOKEN = "tok-20836"
WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = "EdgeSquare 머지 게이트를 15분 안으로 줄인다"
OUT = "EdgeSquare 게이트는 이번 일에 넣지 않는다"


def _load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_") + "_20836", os.path.join(WD, "bin", name))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def _card(title="합격선 승인", bg=OUT):
    text, hints = decisions.compose_decision(
        title=title, goal="배포를 짧게 한다", bg=[bg], see=["시안 => /issues/1"],
        opts=["이대로 승인 => 착수한다", "고칠 곳을 적는다 => 고쳐 다시 묻는다"], pick=1, why="범위가 분명하다", wait=True)
    assert not hints
    return text


def _as_cli():
    """세션 CLI 가 보낸 요청의 출처. 이슈를 만든 뒤에 심는다 — `new_issue` 가 출처를 지운다."""
    tracker.set_src("cli", "issue-ask", "aaaa1111")


@pytest.fixture
def cli():
    yield
    tracker.clear_src()


@pytest.fixture
def pair(conn):
    """(카드를 올리는 이슈, 그 일을 이미 하는 이슈)."""
    return new_issue(conn, "배포 시간 줄이기"), new_issue(conn, GATE)


def _refusal(iid, text, **kw):
    return issues._cli_decision_refusal(iid, text, **kw)


# ── 낱말 맞추기 ──────────────────────────────────────────────────────────

def test_same_work_finds_the_open_issue_named_by_the_out_clause():
    assert scopeout.same_work(OUT, [(2684, GATE)]) == [(2684, GATE)]


def test_same_work_skips_a_number_already_in_the_text_and_unrelated_out():
    assert scopeout.same_work(OUT + " (#2684)", [(2684, GATE)]) == []
    assert scopeout.same_work("밖: 결제 화면", [(2684, GATE)]) == []


def test_same_work_reads_only_the_out_clause():
    assert scopeout.same_work("EdgeSquare 머지 게이트를 줄인다", [(2684, GATE)]) == []
    assert scopeout.same_work("EdgeSquare 머지 게이트", [(2684, GATE)], every=True) == [(2684, GATE)]


def test_same_work_finds_every_hit():
    many = [(i, GATE) for i in range(1, 6)]
    assert [i for i, _t in scopeout.same_work(OUT, many)] == [1, 2, 3, 4, 5]


# 보통 카드 — 「밖」을 말해도 열린 이슈와 겹치지 않는다. 걸리면 세션이 헛되이 다시 올린다.
ORDINARY = [
    "이번 판은 목록 화면의 줄 간격까지이고 폰 화면은 밖이다",
    "메일 초안을 만드는 것까지 한다 — 직접 발송은 넣지 않는다",
    "설계서까지만 쓴다 — 구현은 다음 판, 이번 일에서 빼고 간다",
    "배포 스크립트의 실패 알림을 고친다 — DB 스키마 변경은 제외",
    "회의록 요약 화면을 고친다. 화자 식별은 손대지 않는다 — 밖이다",
    "알림 소리를 고친다 — 다른 알림 종류는 밖",
    "이슈 화면의 링크가 안 열리는 것까지 고친다 — 리포트 화면은 넣지 않는다",
]
OPEN = [
    GATE,
    "PC 여러 대의 부하 띠",
    "아이디어 화면을 이슈로 잇는다",
    "담당자 피드백 초안 자동 보내기",
    "회의록 할 일 고르기",
    "결정 알림에서 바로 답하기",
    "이슈 목록·상세 덜 기다리기",
    "폰 녹음 작업의 멈춤 표지",
    "전체 시험 게이트 15분",
]


@pytest.mark.parametrize("line", ORDINARY)
def test_ordinary_cards_do_not_hit_open_issues(line):
    assert scopeout.same_work(line, list(enumerate(OPEN, start=100))) == []


# ── 거절 ─────────────────────────────────────────────────────────────────

def test_card_is_refused_until_the_number_is_named_or_waved_through(cli, pair):
    _as_cli()
    iid, gate = pair
    got = _refusal(iid, _card())
    assert f"#{gate}" in got and GATE in got and f"--not-same {gate}" in got
    assert _refusal(iid, _card(), not_same=(gate,)) == ""
    assert _refusal(iid, _card(bg=f"{OUT}(#{gate} 가 한다)")) == ""


def test_only_acceptance_line_cards_are_checked(cli, pair):
    _as_cli()
    iid, _gate = pair
    assert _refusal(iid, _card(title="배포 방식")) == ""
    assert _refusal(iid, _card(title="이번 판 합격선")) != ""


def test_a_person_web_form_is_never_refused(pair):
    iid, _gate = pair
    tracker.set_src("web", "t")
    try:
        assert _refusal(iid, _card()) == ""
    finally:
        tracker.clear_src()


def test_closed_self_chat_and_secretary_issues_are_not_compared(cli, conn):
    iid = new_issue(conn, GATE)                                  # 자기 자신
    done = new_issue(conn, GATE)
    tracker.update(conn, done, state="done")
    new_issue(conn, GATE, kind=tracker.CHAT_KIND)
    new_issue(conn, GATE, tags="조수")
    _as_cli()
    assert _refusal(iid, _card()) == ""


def test_teammate_team_issue_is_compared(cli, conn, pair):
    iid, _gate = pair
    mate = new_issue(conn, GATE)
    conn.execute("UPDATE issue SET owner='teammate' WHERE id=?", (mate,))     # 동료가 든 팀 이슈의 거울
    conn.commit()
    _as_cli()
    assert f"#{mate}" in _refusal(iid, _card())


def test_old_and_promoted_numbers_of_the_issue_itself_and_named_issues(cli, conn):
    old = new_issue(conn, GATE)
    new = new_issue(conn, GATE)
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, '2026-01-01T00:00:00')",
                 (old, new))
    conn.commit()
    other = new_issue(conn, "배포 시간 줄이기")
    _as_cli()
    assert _refusal(new, _card()) == ""                          # 올리기 전 번호는 자기 자신이다
    assert f"#{new}" in _refusal(other, _card())
    assert _refusal(other, _card(bg=f"{OUT}(#{old} 가 한다)")) == ""  # 옛 번호로 적어도 적은 것이다
    assert _refusal(other, _card(), not_same=(old, )) == ""


def test_log_and_log_check_give_the_same_answer(cli, conn, pair, monkeypatch):
    monkeypatch.setattr(issues, "_notify_new_decision", lambda *a: None)
    iid, gate = pair
    _as_cli()
    form = {"text": [_card()]}
    check = issues.handle_log_check(iid, form)
    real = issues.handle_log(iid, form)
    assert check[0] == real[0] == 422 and check[1] == real[1]
    assert not tracker.decisions(conn, iid)
    passed = {**form, "not_same": [f"{gate}"]}
    assert issues.handle_log_check(iid, passed) == (200, "ok")
    assert issues.handle_log(iid, passed)[0] == 200
    assert len(tracker.decisions(conn, iid)) == 1


def test_more_than_three_hits_are_all_numbered_at_once(cli, conn, monkeypatch):
    """셋까지만 제목을 보이되 번호는 다 센다 — 나눠 알려 주면 넷째부터는 다시 거절당한다."""
    monkeypatch.setattr(issues, "_notify_new_decision", lambda *a: None)
    iid = new_issue(conn, "배포 시간 줄이기")
    gates = [new_issue(conn, GATE) for _ in range(5)]
    _as_cli()
    code, got = issues.handle_log(iid, {"text": [_card()]})[:2]
    assert code == 422 and not tracker.decisions(conn, iid)
    assert got.count(GATE) == 3 and "외 2건" in got and "한 번에" in got
    assert all(f"--not-same {g}" in got and f"#{g}" in got for g in gates)
    got = issues.handle_log(iid, {"text": [_card()], "not_same": [",".join(map(str, gates))]})
    assert got[0] == 200, got


def test_three_hits_have_no_rest_line(cli, conn):
    iid = new_issue(conn, "배포 시간 줄이기")
    for _ in range(3):
        new_issue(conn, GATE)
    _as_cli()
    assert "외 " not in _refusal(iid, _card())


def test_approve_ask_check_reads_not_same(cli, pair):
    _as_cli()
    iid, gate = pair
    text, hints = decisions.compose_approve("design", title="합격선 승인", bg=[OUT], goal="배포를 짧게 한다")
    assert not hints
    form = {"kind": ["design"], "text": [text], "check": ["1"]}
    code, got, _loc = issues.handle_approve_ask(iid, form)
    assert code == 422 and f"--not-same {gate}" in got
    assert issues.handle_approve_ask(iid, {**form, "not_same": [str(gate)]})[:2] == (200, "ok")


def test_settle_reads_not_same(origin_bound, conn, monkeypatch):
    monkeypatch.setattr(issues, "_notify_new_decision", lambda *a: None)
    gate = new_issue(conn, GATE)
    tracker.set_src("cli", "issue-ask", origin_bound.sid)
    try:
        form = {"text": [_card()], "kind": ["screen"]}
        got = issues.handle_settle(origin_bound.iid, form, origin_bound.sid, agents=origin_bound.agents)
        assert got[0] == 422
        passed = {**form, "not_same": [str(gate)]}
        assert issues.handle_settle(origin_bound.iid, passed, origin_bound.sid, agents=origin_bound.agents)[0] == 200
    finally:
        tracker.clear_src()


def test_scope_out_is_refused_and_passes_with_not_same(conn, pair):
    iid, gate = pair
    text = "배포를 줄인다\n- 밖: EdgeSquare 게이트"
    code, got = issues.handle_scope_api(iid, text)
    assert code == 422 and f"--not-same {gate}" in got and GATE in got
    assert tracker.get(conn, iid)["body"] == ""
    assert issues.handle_scope_api(iid, text, not_same=str(gate))[0] == 200
    assert issues.handle_scope_api(iid, f"배포를 줄인다(#{gate} 는 따로)\n- 밖: EdgeSquare 게이트")[0] == 200


def test_scope_reads_the_out_field_only(pair):
    iid, _gate = pair
    assert issues.handle_scope_api(iid, "EdgeSquare 게이트를 줄인다")[0] == 200
    assert issues.handle_scope_api(
        iid, "배포를 줄인다\n- 밖: 영문판\n- 고객 실행 조건: EdgeSquare 머지 게이트")[0] == 200


# ── CLI 가 진짜 콘솔을 지난다 ─────────────────────────────────────────────

@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(issues, "_notify_new_decision", lambda *a: None)
    monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
    monkeypatch.delenv("WATCHDOG_LINK", raising=False)
    with LiveConsole() as lc:
        monkeypatch.setenv("WATCHDOG_OPS", lc.base)
        yield lc


ASK = ["--title", "합격선 승인", "--goal", "배포를 짧게 한다", "--bg", OUT, "--opt", "이대로 승인 => 착수한다",
       "--opt", "고칠 곳을 적는다 => 고쳐 다시 묻는다", "--pick", "1", "--why", "범위가 분명하다"]


@pytest.mark.parametrize("extra", [[], ["--note", "만들 것은 그대로다"]])
def test_issue_ask_is_refused_then_passes_with_not_same(conn, pair, live, extra):
    iid, gate = pair
    ask = _load("issue-ask")
    with pytest.raises(SystemExit) as e:
        ask.main(["issue-ask", str(iid), *ASK, *extra])
    assert f"--not-same {gate}" in str(e.value) and GATE in str(e.value)
    assert not tracker.logs(conn, iid)                           # 알릴 말도 안 남는다
    ask.main(["issue-ask", str(iid), *ASK, *extra, "--not-same", str(gate), "--not-same", "999999"])
    assert len(tracker.decisions(conn, iid)) == 1


def test_issue_scope_is_refused_then_passes_with_not_same(conn, pair, live, capsys):
    iid, gate = pair
    scope = _load("issue-scope")
    argv = ["issue-scope", str(iid), "배포를 줄인다", "--out", "EdgeSquare 게이트"]
    with pytest.raises(SystemExit) as e:
        scope.main(argv)
    assert f"--not-same {gate}" in str(e.value) and GATE in str(e.value)
    scope.main([*argv, "--not-same", str(gate)])
    assert capsys.readouterr().out.startswith(f"scope #{iid}")
    assert "- 밖: EdgeSquare 게이트" in tracker.get(conn, iid)["body"]


def test_issue_scope_not_same_needs_a_number():
    scope = _load("issue-scope")
    for bad in (["--not-same"], ["--not-same", "abc"]):
        with pytest.raises(SystemExit):
            scope.main(["issue-scope", "12", "한 줄", *bad])
