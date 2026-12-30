"""세션이 24시간 안에 다시 부르는 전체 시험을 묻는 `full-ask`(이슈 #20708) — 원장에서 세는 행, 판정, 까닭 적기."""
import time

import pytest
import config, defaults, deployhold, pcs, tracker
from helpers import git

NOW = time.mktime((2025, 12, 10, 12, 0, 0, 0, 0, -1))     # 이 머신 시각의 낮 12시 — 어느 시간대에서 돌려도 자정 경계가 같다
DAY = 86400


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def conn_api(conn, monkeypatch, tmp_path):
    monkeypatch.setitem(config.MERGE_REPOS, "watchdog", {**config.MERGE_REPOS["edge"], "path": str(tmp_path)})
    monkeypatch.setattr(tracker, "issue_of_sid", lambda c, sid: 7 if sid == "abcd1234" else None)
    return conn


def _row(conn, *, mins, ago=0, rc=0, state="done", caller="session", issue=7, kind="claude-test", repo="watchdog"):
    """`ago` 초 전에 끝난(또는 그 상태인) `mins` 분짜리 행 한 줄 → id."""
    rid = pcs.run_begin(conn, repo=repo, kind=kind, caller=caller, label="t", sha="a" * 40, issue_id=issue, now=NOW)
    end = NOW - ago
    conn.execute("UPDATE pc_run SET pc='pc-a', state=?, rc=?, started=?, ended=? WHERE id=?",
                 (state, rc, pcs._stamp(end - mins * 60), "" if state in ("queued", "running") else pcs._stamp(end), rid))
    conn.commit()
    return rid


def _ask(conn_api, tmp_path, session="abcd1234", **form):
    code, res = pcs.handle_api("full-ask", {"root": str(tmp_path), **form}, session, now=NOW)
    assert code == 200, res
    return res


def _note(conn, rid):
    return conn.execute("SELECT note FROM pc_run WHERE id=?", (rid,)).fetchone()[0]


def test_full_runs_recent_counts_only_long_finished_session_runs(conn):
    green = _row(conn, mins=30, ago=3600)
    red = _row(conn, mins=12, rc=1, ago=1800)
    _row(conn, mins=50, rc=124)                       # 시한 초과
    _row(conn, mins=20, state="cancelled")
    _row(conn, mins=3, rc=1)                          # 짧은 점검에서 멈춤
    _row(conn, mins=30, caller="merge")
    _row(conn, mins=30, issue=8)
    _row(conn, mins=30, state="running", rc=None)
    _row(conn, mins=30, kind="live")
    _row(conn, mins=30, ago=DAY + 60)                 # 24시간보다 앞서 끝남
    _row(conn, mins=30, repo="other")
    _row(conn, mins=30, rc=None)                      # rc 를 못 받은 끝
    got = pcs.full_runs_recent(conn, 7, "watchdog", NOW)
    assert [r["id"] for r in got] == [green, red]
    assert got[1] == {"id": red, "pc": "pc-a", "rc": 1, "ended": pcs._stamp(NOW - 1800), "mins": 12}


def test_midnight_does_not_reset_the_count(conn):
    """달력 날짜가 아니라 지난 24시간으로 센다(결정 20708.8) — 어제 23시대에 끝난 실행이 자정 뒤에도 세어진다."""
    late = _row(conn, mins=35, ago=12 * 3600 + 16 * 60)      # NOW 는 이 머신의 낮 12시 — 어제 23:44 에 끝났다
    assert pcs._stamp(NOW)[:10] != pcs._stamp(NOW - 12 * 3600 - 16 * 60)[:10]
    assert [r["id"] for r in pcs.full_runs_recent(conn, 7, "watchdog", NOW)] == [late]


def test_twenty_four_hours_is_the_edge(conn):
    inside = _row(conn, mins=30, ago=pcs.FULL_WINDOW_S - 60)
    _row(conn, mins=30, ago=pcs.FULL_WINDOW_S + 60)
    assert pcs.FULL_WINDOW_S == 86400
    assert [r["id"] for r in pcs.full_runs_recent(conn, 7, "watchdog", NOW)] == [inside]


def test_eight_minutes_is_the_edge(conn):
    at = _row(conn, mins=8)
    _row(conn, mins=7.9)
    assert [r["id"] for r in pcs.full_runs_recent(conn, 7, "watchdog", NOW)] == [at]


def test_ask_passes_without_a_finished_run(conn_api, tmp_path):
    assert _ask(conn_api, tmp_path) == {"verdict": "pass", "issue": 7, "runs": [], "gate": "", "noted": False}


def test_ask_blocks_a_run_the_merge_gate_will_repeat(conn_api, tmp_path, monkeypatch):
    """등록하면 게이트가 전체 시험을 도는 브랜치는 첫 번째 부름부터 묻는다. 짧은 점검만 받을 브랜치와 못 잰 브랜치는 지나간다."""
    monkeypatch.setitem(config.MERGE_REPOS["watchdog"], "base", "main")
    monkeypatch.setitem(config.MERGE_REPOS["watchdog"], "quick", {"full_paths": ["core.py"], "full_grep": "CREATE TABLE"})
    git(tmp_path, "init", "-q", "-b", "trunk")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "첫 커밋")
    assert _ask(conn_api, tmp_path)["verdict"] == "pass", "base 가 없어 못 쟀으면 막지 않는다"
    git(tmp_path, "branch", "main")
    (tmp_path / "side.py").write_text("x = 1\n")
    git(tmp_path, "add", "side.py")
    git(tmp_path, "commit", "-q", "-m", "곁가지")
    assert _ask(conn_api, tmp_path)["verdict"] == "pass"
    (tmp_path / "core.py").write_text("x = 1\n")
    git(tmp_path, "add", "core.py")
    git(tmp_path, "commit", "-q", "-m", "중심")
    got = _ask(conn_api, tmp_path)
    assert (got["verdict"], got["runs"], got["gate"]) == ("ask", [], "바꾼 파일 core.py")
    got = _ask(conn_api, tmp_path, why="등록 전에 꼭 봐야 한다")
    assert (got["verdict"], got["noted"]) == ("pass", False)
    defaults.put(conn_api, "test.session_full", "off")
    assert _ask(conn_api, tmp_path)["verdict"] == "pass"


@pytest.mark.parametrize("after", [True, False])
def test_ask_tells_whether_the_full_suite_runs_after_the_merge(conn_api, tmp_path, monkeypatch, after):
    """훅이 「게이트가 돈다」와 「머지 뒤 main 에서 돈다」를 가를 칸(이슈 #20816)."""
    seen = []
    monkeypatch.setattr(deployhold, "wanted", lambda conn, repo, spec: seen.append((repo, spec)) or after)
    monkeypatch.setattr(pcs, "_gate_runs_full", lambda repo, root: "바꾼 파일 core.py")
    got = _ask(conn_api, tmp_path)
    assert (got["verdict"], got["gate"], got.get("after", False)) == ("ask", "바꾼 파일 core.py", after)
    assert seen == [("watchdog", config.MERGE_REPOS["watchdog"])]


def test_ask_blocks_the_second_full_run(conn_api, tmp_path):
    rid = _row(conn_api, mins=30)
    got = _ask(conn_api, tmp_path)
    assert (got["verdict"], got["issue"], got["noted"], [r["id"] for r in got["runs"]]) == ("ask", 7, False, [rid])


def test_issue_field_wins_over_the_session(conn_api, tmp_path):
    _row(conn_api, mins=30, issue=8)
    assert _ask(conn_api, tmp_path)["verdict"] == "pass"
    got = _ask(conn_api, tmp_path, issue="8")
    assert (got["verdict"], got["issue"]) == ("ask", 8)


def test_tell_mode_and_off_mode(conn_api, tmp_path):
    _row(conn_api, mins=30)
    for mode, want in (("tell", "tell"), ("off", "pass"), ("ask", "ask")):
        defaults.put(conn_api, "test.session_full", mode)
        assert _ask(conn_api, tmp_path)["verdict"] == want


def test_unknown_repo_and_issueless_session_pass(conn_api, tmp_path):
    _row(conn_api, mins=30)
    assert _ask(conn_api, tmp_path / "nowhere")["verdict"] == "pass"
    other = tmp_path / "other"                                      # 등록 안 된 진짜 git 저장소
    other.mkdir()
    git(str(other), "init", "-q")
    assert _ask(conn_api, other)["verdict"] == "pass"
    assert _ask(conn_api, tmp_path, root="")["verdict"] == "pass"
    got = _ask(conn_api, tmp_path, session="zzzz0000")
    assert (got["verdict"], got["issue"]) == ("pass", None)
    assert _ask(conn_api, tmp_path, session="")["verdict"] == "pass"


def test_worktree_and_subdir_of_a_registered_repo_count(conn_api, tmp_path):
    """훅은 부른 자리(`cwd`)를 보낸다 — 워크트리와 그 안 경로도 등록된 그 저장소다."""
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "첫 커밋")
    git(tmp_path, "worktree", "add", "-q", ".claude/worktrees/w1")
    sub = tmp_path / ".claude" / "worktrees" / "w1" / "sub"
    sub.mkdir()
    _row(conn_api, mins=30)
    for root in (sub.parent, sub):
        assert _ask(conn_api, tmp_path, root=str(root))["verdict"] == "ask", root


def test_why_lets_it_pass_and_lands_in_the_note_once(conn_api, tmp_path):
    first = _row(conn_api, mins=30, ago=3600)
    last = _row(conn_api, mins=12, rc=1)
    why = "main 을 합친 뒤  셸을\n고쳤다"
    line = "다시 도는 까닭: main 을 합친 뒤 셸을 고쳤다"
    for _ in range(2):
        got = _ask(conn_api, tmp_path, why=why)
        assert (got["verdict"], got["noted"], len(got["runs"])) == ("pass", True, 2)
        assert _note(conn_api, last) == line
    assert _note(conn_api, first) == ""
    assert _ask(conn_api, tmp_path)["verdict"] == "ask"     # 까닭은 그 호출만 지나가게 한다
    long = "가" * 300
    _ask(conn_api, tmp_path, why=long)
    assert _note(conn_api, last) == f"{line} · 다시 도는 까닭: {'가' * pcs.WHY_MAX}"


def test_short_why_is_not_a_reason(conn_api, tmp_path):
    rid = _row(conn_api, mins=30)
    for why in ("다시", "a" * 9, "a \n \t  b c"):
        got = _ask(conn_api, tmp_path, why=why)
        assert (got["verdict"], got["noted"]) == ("ask", False), why
    assert _note(conn_api, rid) == ""
    got = _ask(conn_api, tmp_path, why="a" * 10)                    # 꼭 `WHY_MIN` 자면 까닭이다
    assert (got["verdict"], got["noted"]) == ("pass", True)


def test_handle_api_routes_full_ask_and_refuses_bad_issue(conn_api, tmp_path):
    assert pcs.handle_api("full-ask", {"root": [str(tmp_path)]}, "abcd1234", now=NOW)[0] == 200    # 폼은 값이 목록이다
    code, res = pcs.handle_api("full-ask", {"root": str(tmp_path), "issue": "x"}, "abcd1234", now=NOW)
    assert code == 400 and "issue" in res["error"]
