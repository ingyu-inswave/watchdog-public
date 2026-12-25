"""세션에 실을 글과 일꾼(`ar_rules`, 이슈 #20643). 훅과 같은 함수를 부르므로, 훅 쪽이 내는 것과 같은지를 잰다."""
import os
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import console  # noqa: E402
import tracker  # noqa: E402
import wdhome  # noqa: E402
from helpers import LiveConsole  # noqa: E402

import ar_rules  # noqa: E402

ROOT = os.path.dirname(os.path.realpath(wdhome.__file__))
ID8 = "abcdef12"


def two_issues():
    conn = tracker.connect()
    try:
        for i, title in enumerate(("먼저 붙인 일", "나중에 붙인 일")):
            iid = tracker.create(conn, title, size="M")
            tracker.attach_session(conn, iid, ID8, {"sid": "", "name": "x", "started": f"2026-12-25T0{i}:00:00"})
        conn.commit()
        return ar_rules.links(conn, ID8)
    finally:
        conn.close()


def test_links_reads_like_the_command_prints(monkeypatch, tmp_path):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    got = two_issues()
    with LiveConsole() as lc:
        env = {**os.environ, "WATCHDOG_TOKEN": "tok", "WATCHDOG_OPS": lc.base, "CLAUDE_CODE_SESSION_ID": ID8 + "-x"}
        p = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "issue-attach")], env=env, capture_output=True, text=True,
                           timeout=30)
    assert p.returncode == 0, p.stderr
    assert got == [ln for ln in p.stdout.splitlines() if ln.strip()]
    assert len(got) == 2 and got[0].startswith("★ #") and "먼저 붙인 일" in got[0]


def test_no_issue_no_lines_and_no_issue_text():
    conn = tracker.connect()
    try:
        assert ar_rules.links(conn, "00000000") == []
    finally:
        conn.close()
    assert "관제소 이슈에 붙어 있다" not in ar_rules.texts([])[ar_rules.MAIN]


def test_the_changing_part_is_last():
    """붙은 이슈가 바뀌어도 앞부분은 모델 서버의 캐시에 남아야 한다."""
    bare = ar_rules.texts([])[ar_rules.MAIN].rstrip("\n")
    with_issue = ar_rules.texts(["★ #5 [open] 일 (attach)"])[ar_rules.MAIN]
    assert with_issue.startswith(bare + "\n\n") and "#5 [open] 일" in with_issue[len(bare):]


def test_loading_the_hooks_leaves_sys_path_alone():
    ar_rules._hook.cache_clear()
    ar_rules._attach.cache_clear()
    was = list(sys.path)
    ar_rules._hook("team-rules")
    ar_rules._hook("session-issue-context")
    ar_rules._attach()
    assert sys.path == was


def test_the_reviewer_is_copied_without_the_claude_only_fields():
    (name, agent), = ar_rules.agents().items()
    assert name == "watchdog:code-reviewer" and sorted(agent) == ["description", "mode", "system"]
    assert len(agent["description"]) > 20 and "\n" not in agent["description"]
    assert not agent["system"].startswith("---") and len(agent["system"]) > 100


def test_a_reviewer_file_that_cannot_be_read_gives_no_agent(monkeypatch, tmp_path):
    monkeypatch.setattr(ar_rules, "PLUG", str(tmp_path))
    assert ar_rules.agents() == {}


# ------------------------------------------------- 턴 끝의 물음(이슈 #20643)

START = "2026-12-25T10:00:00"
PICK = "어느 쪽이 좋을까요\n1. 🟢 가\n2. 🟡 나"


def _attached(conn, title, *, state="open", origin="attach"):
    iid = tracker.create(conn, title, size="M", state=state)
    tracker.attach_session(conn, iid, ID8, {"sid": "", "name": "x", "started": ""})
    conn.execute("UPDATE issue_session SET origin=? WHERE issue_id=?", (origin, iid))
    return iid


@pytest.mark.parametrize("created, text, back", [
    ("2026-12-25T10:00:00", PICK, False), ("2026-12-25T09:59:59", PICK, True), ("2026-12-25T09:59:59", "이대로 할까요?", False), (None, "이대로 할까요?", True)])
def test_only_a_card_of_this_turn_covers_new_choices(created, text, back):
    conn = tracker.connect()
    iid = _attached(conn, "일")
    if created:
        did = tracker.add_decision(conn, iid, title="물음", body="본문")
        conn.execute("UPDATE issue_decision SET created=? WHERE id=?", (created, did if isinstance(did, int) else did["id"]))
    assert bool(ar_rules.unasked(conn, ID8, text, START)) is back


def test_an_issue_met_by_a_commit_does_not_get_the_card():
    conn = tracker.connect()
    _attached(conn, "우연히 붙은 것", origin="commit")
    mine = _attached(conn, "내 일")
    assert f"Put it on issue #{mine}." in ar_rules.unasked(conn, ID8, "이대로 할까요?", START)


def test_a_closed_issue_gets_steps_the_box_can_do():
    """상자의 세션은 새 이슈에 붙지도 거기 카드를 올리지도 못한다. 못 하는 일을 시키면 되돌린 턴이 거절로 끝나고 물음이 묻힌다."""
    conn = tracker.connect()
    iid = _attached(conn, "닫힌 일", state="done")
    got = ar_rules.unasked(conn, ID8, "이대로 할까요?", START)
    assert f"Issue #{iid} is already closed" in got and "issue-new " in got and "--size S" in got and "--body " in got
    for word in ("--attach", "issue-ask", "issue-wait-decision", "<new issue>", "card"):
        assert word not in got, word
    # 열린 이슈와 Claude 의 훅은 그대로다
    ask = ar_rules._hook("asktext", "lib")
    assert "--attach" in ask.reason("/b", iid, True) and "/b/issue-ask <new issue>" in ask.reason("/b", iid, True)
    mine = _attached(conn, "열린 일")
    assert ar_rules.unasked(conn, ID8, "이대로 할까요?", START) == ask.reason("", mine, False)


def test_a_plain_report_and_a_session_without_issues_are_left_alone():
    conn = tracker.connect()
    assert ar_rules.unasked(conn, ID8, "이대로 할까요?", START) == ""
    _attached(conn, "일")
    assert ar_rules.unasked(conn, ID8, "고쳤습니다.", START) == ""


def test_a_hostile_answer_does_not_hold_the_supervisor():
    conn, t0 = tracker.connect(), time.monotonic()
    _attached(conn, "일")
    for text in ("\n" * 200_000, "「" * 200_000):
        ar_rules.unasked(conn, ID8, text, START)
    assert time.monotonic() - t0 < 8
