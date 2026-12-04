"""머지 게이트 flaky 누적(이슈 #1322) — 재실행으로 넘긴 테스트를 적고, 문턱에서 이슈를 한 번 올리고, `/merge` 에 낸다.

그물의 축: ① 게이트 출력의 flaky 줄을 읽고 초록 요약에 그 수를 붙인다(머리는 그대로) ② 초록 게이트 하나에 한 번씩
적는다 — 같은 요청의 재게이트는 두 번 세지 않는다 ③ 한 테스트가 30일 안에 3번이면 이슈를 정확히 한 번 올린다
④ 기록이 터져도 머지는 그대로 간다 ⑤ 팀 모드 실행기는 걸음으로 모으고 콘솔이 다시 쓴다
⑥ 화면 표는 글을 이스케이프하고 큐 번호를 게이트 로그로 잇는다.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import gatelog  # noqa: E402
import merge_queue  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import (  # noqa: E402,F401 — fixture·헬퍼 재사용
    CLAUDE_GREEN, GREEN_OUT, _sh, conn, repo, spec_of,
)

FLAKY = "[claude-test] laptop-run flaky · tests/test_session.py::test_reconnect_after_fallback_attaches_local\n"


def _req(conn, branch="feature"):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    return tracker.merge_req(conn, rid)


def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM merge_flaky").fetchone()[0]


def _flaky_issues(conn):
    return conn.execute("SELECT id, title, tags, body, src_kind FROM issue WHERE source LIKE 'merge-flaky:%'"
                        ).fetchall()


# ── 줄 읽기·요약 ─────────────────────────────────────────────────────

def test_flaky_lines_reads_lane_and_test_and_ignores_red_lines():
    text = (CLAUDE_GREEN + FLAKY + FLAKY
            + "[claude-test] pytest flaky · tests/test_a.py::test_x[1 - 2]  \n"
            + "[claude-test] pytest 진 테스트 · FAILED tests/test_b.py::t - boom\n"
            + "[other-gate] lane-1 flaky · t.py::y\n")
    assert merge_worker.flaky_lines(text) == [
        ("laptop-run", "tests/test_session.py::test_reconnect_after_fallback_attaches_local"),
        ("pytest", "tests/test_a.py::test_x[1 - 2]"),
        ("lane-1", "t.py::y")]
    assert merge_worker.flaky_lines(CLAUDE_GREEN) == []


def test_flaky_lines_strips_the_first_reason_tail():
    """이슈 #1973 — 줄 끝 ` · 처음 사유: <한 줄>` 은 사람이 읽는 단서지 테스트 이름이 아니다. 사유가 판마다 달라도
    같은 테스트로 센다(안 떼면 다른 이름으로 쌓여 문턱에 영영 안 닿는다). 꼬리 없는 옛 꼴도 그대로 읽는다."""
    text = (CLAUDE_GREEN
            + "[claude-test] pytest flaky · tests/t.py::a · 처음 사유: assert 43.99 >= 44\n"
            + "[claude-test] pytest flaky · tests/t.py::a · 처음 사유: TimeoutError: 5000ms · 다시\n"
            + "[claude-test] laptop-run flaky · tests/t.py::b[1 - 2] · 처음 사유: \n"
            + "[claude-test] pytest flaky · tests/t.py::c\n")
    assert merge_worker.flaky_lines(text) == [
        ("pytest", "tests/t.py::a"), ("laptop-run", "tests/t.py::b[1 - 2]"), ("pytest", "tests/t.py::c")]
    ok, summary = merge_worker.gate_verdict(spec_of("claude"), text, 0)
    assert ok and summary.endswith(" · flaky 3건 재실행 통과")


def test_gate_verdict_appends_flaky_count_only_when_green():
    spec = spec_of("claude")
    ok, summary = merge_worker.gate_verdict(spec, CLAUDE_GREEN + FLAKY, 0)
    assert ok and summary.startswith("게이트 초록(종료코드 0 · ")
    assert summary.endswith(") · flaky 1건 재실행 통과")
    assert merge_worker.gate_verdict(spec, CLAUDE_GREEN, 0)[1].endswith(")"), "flaky 가 없으면 요약은 옛 그대로다"
    assert merge_worker.gate_verdict(spec, CLAUDE_GREEN + FLAKY, 1) == (False, "게이트 종료코드 1")


def test_run_gate_carries_flaky_in_the_gate_record(repo, monkeypatch):
    out = GREEN_OUT + "[esq-test] test flaky · com.x.FooTest > bar()\n"
    monkeypatch.setattr(merge_worker, "_run_gate_cmd",
                        lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout=out, stderr=""))
    ok, summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop")
    assert ok, summary
    assert gated["flaky"] == [("test", "com.x.FooTest > bar()")]
    assert "flaky 1건 재실행 통과" in summary


def test_red_gate_carries_no_flaky(repo, monkeypatch):
    monkeypatch.setattr(merge_worker, "_run_gate_cmd",
                        lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, stdout=GREEN_OUT + FLAKY, stderr=""))
    ok, _summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop")
    assert ok is False and gated is None


# ── 적기 ─────────────────────────────────────────────────────────────

def _move_base(repo):
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", ".")
    _sh(repo, "commit", "-m", "base moves")


def test_process_records_flaky_from_a_green_gate(conn, repo, monkeypatch):
    _move_base(repo)
    out = GREEN_OUT + "[esq-test] test flaky · com.x.FooTest > bar()\n"
    monkeypatch.setattr(merge_worker, "_run_gate_cmd",
                        lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout=out, stderr=""))
    row = _req(conn)
    tracker.merge_req_mark(conn, row["id"], "approved", "")
    ok, summary, verdict = merge_worker.process(row["id"])
    assert (ok, verdict) == (True, "ok"), summary
    got = conn.execute("SELECT mr_id, repo, lane, test FROM merge_flaky").fetchall()
    assert [tuple(r) for r in got] == [(row["id"], "edge", "test", "com.x.FooTest > bar()")]


def test_recording_error_does_not_fail_the_merge(conn, repo, monkeypatch, capsys):
    _move_base(repo)
    monkeypatch.setattr(merge_worker, "_run_gate_cmd",
                        lambda cmd, **k: subprocess.CompletedProcess(
                            cmd, 0, stdout=GREEN_OUT + "[esq-test] test flaky · T > t()\n", stderr=""))

    def boom(*a, **k):
        raise RuntimeError("표가 없다")
    monkeypatch.setattr(tracker, "merge_flaky_add", boom)
    row = _req(conn)
    tracker.merge_req_mark(conn, row["id"], "approved", "")
    ok, summary, verdict = merge_worker.process(row["id"])
    assert (ok, verdict) == (True, "ok"), summary
    assert tracker.merge_req(conn, row["id"])["state"] == "merged"
    assert "flaky 기록 실패" in capsys.readouterr().err


def test_same_request_regated_counts_once(conn):
    row = _req(conn)
    pair = [("pytest", "tests/t.py::a")]
    merge_worker._record_flaky(conn, row, pair)
    merge_worker._record_flaky(conn, row, pair)
    assert _count(conn) == 1


def test_issue_is_raised_once_at_the_third_occurrence(conn):
    test = "tests/test_session.py::test_reconnect"
    rows = [_req(conn, f"b{i}") for i in range(4)]
    for r in rows[:2]:
        assert merge_worker._record_flaky(conn, r, [("laptop-run", test)]) == []
    assert _flaky_issues(conn) == []
    raised = merge_worker._record_flaky(conn, rows[2], [("laptop-run", test)])
    assert len(raised) == 1
    assert merge_worker._record_flaky(conn, rows[3], [("laptop-run", test)]) == [], "한 테스트에 이슈는 한 번이다"
    (iid, title, tags, body, src_kind), = _flaky_issues(conn)
    assert iid == raised[0]
    assert title == f"flaky 테스트 반복 — {test}"
    assert set(tags.split(",")) >= {"관제소", "머지큐", "flaky"}
    assert src_kind == "batch"
    ids = ", ".join(str(r["id"]) for r in reversed(rows[:3]))
    for want in ("laptop-run", "edge", "횟수: 3", f"머지 큐 번호: {ids}("):
        assert want in body, want
    import re
    assert not re.search(rf"#{rows[0]['id']}\b", body), "큐 번호에 # 를 붙이면 이슈 번호로 이어진다"
    assert tracker.merge_flaky_issue(conn, "edge", test) == iid
    log = [r[0] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (rows[2]["issue_id"],))]
    assert any(f"이슈 #{iid}" in t for t in log)


def test_flaky_issue_carries_the_repo_of_the_gate_that_saw_it(conn):
    """flaky 이슈는 그 흔들림을 본 머지 게이트의 저장소 태그를 단다(이슈 #2005) — 고칠 세션이 그 저장소에서 뜬다."""
    import repos
    for repo in ("edge", "claude"):
        test = f"tests/t.py::{repo}"
        iid = None
        for i in range(merge_worker.FLAKY_ISSUE_AT):
            iid = tracker.create(conn, "이슈", size="M")
            row = tracker.merge_req(conn, tracker.merge_req_create(conn, iid, f"{repo}{i}", "초록", repo=repo))
            got = merge_worker._record_flaky(conn, row, [("pytest", test)])
        new, = got
        tags = tracker.get(conn, new)["tags"].split(",")
        assert f"repo:{repo}" in tags and {"관제소", "머지큐", "flaky"} <= set(tags), tags
        assert repos.repo_key_for(conn, new) == repo


def test_occurrences_outside_the_window_do_not_count(conn):
    test = "tests/t.py::old"
    for i in range(2):
        tracker.merge_flaky_add(conn, 9000 + i, "edge", "pytest", test, at="2020-01-01T00:00:00")
    assert merge_worker._record_flaky(conn, _req(conn), [("pytest", test)]) == []
    assert _flaky_issues(conn) == []


def test_other_repo_counts_separately(conn, monkeypatch):
    test = "tests/t.py::x"
    for i in range(2):
        tracker.merge_flaky_add(conn, 8000 + i, "claude", "pytest", test)
    assert merge_worker._record_flaky(conn, _req(conn), [("pytest", test)]) == []


# ── 팀 모드: 실행기는 모으고 콘솔이 다시 쓴다 ───────────────────────────

def test_collect_mode_adds_a_step_and_replay_writes_it(conn):
    row = _req(conn)
    col = merge_worker._Collect()
    token = merge_worker._COLLECT.set(col)
    try:
        merge_worker._record_flaky(None, row, [("pytest", "tests/t.py::a")])
    finally:
        merge_worker._COLLECT.reset(token)
    assert col.effects == [["flaky", [["pytest", "tests/t.py::a"]]]]
    assert _count(conn) == 0
    merge_worker._replay(conn, row, col.effects + [["flaky", "꼴 밖"]], {})
    assert [tuple(r) for r in conn.execute("SELECT mr_id, lane, test FROM merge_flaky")] == [
        (row["id"], "pytest", "tests/t.py::a")]


# ── /merge 화면 ──────────────────────────────────────────────────────

def test_merge_page_shows_cumulative_flaky_table_escaped(conn):
    test = "tests/t.py::test_<b>x</b>"
    rows = [_req(conn, f"c{i}") for i in range(3)]
    for r in rows:
        merge_worker._record_flaky(conn, r, [("pytest", test)])
    merge_worker._record_flaky(conn, _req(conn, "d0"), [("diff-report", "tests/other.py::y")])
    iid = tracker.merge_flaky_issue(conn, "edge", test)
    for r in rows[1:]:
        gatelog.write(r["id"], "게이트 출력\n")         # rows[0] 의 로그는 없다(최신 500장 밖으로 밀렸다)
    html = merge_queue.render_page("T")
    card = [c for c in html.split('<div class="card"') if "flaky 누적" in c][0]
    assert "최근 30일" in card
    assert "test_&lt;b&gt;x&lt;/b&gt;" in card and "<b>x</b>" not in card
    for r in rows[1:]:
        assert f'/merge/{r["id"]}/gate">{r["id"]}</a>' in card      # 게이트 로그 보기(이슈 #1328 결정 20)
    assert f'/merge/{rows[0]["id"]}/gate"' not in card, "로그가 없는 번호는 링크하지 않는다"
    assert f', {rows[0]["id"]}</td>' in card, "로그가 없어도 번호는 글자로 남는다"
    assert f'/issues/{iid}">#{iid}</a>' in card
    # 많은 순 — 3번인 테스트가 1번인 테스트보다 먼저다
    assert card.index("test_&lt;b&gt;x") < card.index("tests/other.py::y")
    assert "<td>3</td>" in card


def test_merge_page_has_no_flaky_card_when_none(conn):
    assert "flaky 누적" not in merge_queue.render_page("T")


def test_flaky_table_is_capped(conn, monkeypatch):
    monkeypatch.setattr(merge_queue, "FLAKY_SHOWN", 2)
    for i in range(3):
        merge_worker._record_flaky(conn, _req(conn, f"e{i}"), [("pytest", f"tests/t.py::t{i}")])
    card = merge_queue._flaky_card(merge_queue.flaky_rows(conn))
    assert card.count("<tr>") == 3, "머리 한 줄 + 2줄"
    assert "1건 더 있다" in card


def test_queue_ids_per_row_are_capped(conn, monkeypatch):
    monkeypatch.setattr(merge_queue, "FLAKY_IDS_SHOWN", 2)
    rows = [_req(conn, f"g{i}") for i in range(4)]
    for r in rows:
        merge_worker._record_flaky(conn, r, [("pytest", "tests/t.py::cap")])
    card = merge_queue._flaky_card(merge_queue.flaky_rows(conn))
    assert f"<td>{rows[3]['id']}, {rows[2]['id']} 외 2</td>" in card, "최근 둘 + 「외 N」"


def test_existing_issue_with_same_source_is_linked_not_lost(conn):
    """출처가 같은 이슈가 이미 있으면(동시 부름이 먼저 올렸거나 표 기록 전에 죽었다) create 는 None 이다 — 그 이슈를
    표에 이어야 화면의 이슈 칸이 영영 비지 않는다. 새 이슈는 올리지 않는다."""
    test = "tests/t.py::dup"
    pre = tracker.create(conn, "먼저 올라간 이슈", size="S",
                         source=merge_worker.FLAKY_SOURCE.format(repo="edge", test=test))
    for i in range(3):
        assert merge_worker._record_flaky(conn, _req(conn, f"h{i}"), [("pytest", test)]) == []
    assert tracker.merge_flaky_issue(conn, "edge", test) == pre
    assert len(_flaky_issues(conn)) == 1


def test_malformed_flaky_input_does_not_raise(conn, capsys):
    assert merge_worker._record_flaky(conn, _req(conn), [("홀로",)]) == []
    assert "flaky 기록 실패" in capsys.readouterr().err


@pytest.mark.parametrize("bad", [[], None])
def test_record_flaky_with_nothing_is_a_noop(conn, bad):
    assert merge_worker._record_flaky(conn, _req(conn), bad) == []
    assert _count(conn) == 0


# ── 원격 게이트와 원격 뒤 로컬 폴백(이슈 #803 경로) ───────────────────

from test_merge_worker_remote import (  # noqa: E402,F401 — 원격 대역 재사용
    HEADER, _fake_local_gate, _infra_out, _remote, rr,
)

ESQ_FLAKY = "[esq-test] test flaky · com.x.FooTest > bar()\n"


def test_remote_green_carries_flaky(rr, monkeypatch):
    _remote(rr, HEADER + GREEN_OUT + ESQ_FLAKY, 0)
    local = _fake_local_gate(monkeypatch)
    ok, summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop", 31)
    assert ok and local == []
    assert gated["flaky"] == [("test", "com.x.FooTest > bar()")]
    assert summary.endswith(" · flaky 1건 재실행 통과")


def test_local_fallback_after_remote_infra_failure_carries_only_the_local_flaky(rr, monkeypatch):
    """원격 출력에 flaky 줄이 있어도 판정은 로컬 출력만 본다 — 폴백 한 번이 한 번만 센다."""
    _remote(rr, HEADER + ESQ_FLAKY + _infra_out("143 에 닿지 않음"), 69)
    local = _fake_local_gate(monkeypatch, out=GREEN_OUT + "[esq-test] test flaky · L > l()\n")
    ok, summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop", 32)
    assert ok and len(local) == 1, summary
    assert gated["flaky"] == [("test", "L > l()")]
    assert "로컬 폴백 게이트" in summary
