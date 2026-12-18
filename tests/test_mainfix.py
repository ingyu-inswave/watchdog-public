"""수리 이슈 하나(`mainfix`, 이슈 #20121 설계서 6절).

그물의 축: ① 앞 수리 이슈의 처지(열림·줄에 있음·이번 커밋 뒤에 들어옴·들어왔는데 또 짐·머지 없이 닫힘)마다 설계서 표의 한 줄이 선다
② 같은 시험으로 세 번째면 띄우지 않고 사람을 부른다 ③ 만든 이슈는 띄우기가 어떻게 되든 기록에 남는다 ④ 두 프로세스가 한 기록에 써도
서로의 몫을 잃지 않는다. 관제소 명령은 부르지 않는다 — 가짜 `run` 이 받는다.
"""
import json
import os
import subprocess
import sys
import threading

import pytest

import autorepair
import config
import mainfix
import tracker

T1, T2 = "tests/test_a.py::test_a", "tests/test_b.py::test_b[x - y]"


def place():
    """머지 큐 화면의 「main 점검」 — tick 의 막힘 알림이 여는 주소와 글자까지 같아야 한 번만 간다."""
    return config.OPS_SVC_BASE + autorepair.place_href({"place": "", "repo": mainfix.REPO_KEY})


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


class Killed(BaseException):
    """그 자리에서 프로세스가 죽었다."""


class Cli:
    """`rc` 의 값이 수면 종료코드, 예외면 그 명령을 부르는 순간의 예외다. `after` 는 명령이 일을 마친 뒤의 예외다."""

    def __init__(self, conn):
        self.conn, self.calls, self.rc, self.after = conn, [], {}, {}

    def __call__(self, argv):
        name = os.path.basename(argv[0])
        assert os.path.dirname(argv[0]) == os.path.expanduser(config.CLI_BIN)
        self.calls.append((name, *argv[1:]))
        rc, out = self.rc.get(name, 0), ""
        if isinstance(rc, BaseException):
            raise rc
        if name == "issue-new" and rc == 0:
            opt = dict(zip(argv[2::2], argv[3::2]))
            out = f"#{tracker.create(self.conn, argv[1], body=opt['--body'], size=opt['--size'], tags=opt['--tags'])} http://x\n"
        if name in self.after:
            raise self.after[name]
        return subprocess.CompletedProcess(argv, rc, stdout=out, stderr="" if rc == 0 else f"{name} 가 거절했다")

    def named(self, name):
        return [c[1:] for c in self.calls if c[0] == name]

    def names(self):
        got, self.calls = [c[0] for c in self.calls], []
        return got


class World:
    def __init__(self, conn, cli, repo, state):
        self.conn, self.cli, self.repo, self.state = conn, cli, repo, str(state)
        self.shas = [self.commit() for _ in range(3)]

    def commit(self):
        _sh(self.repo, "commit", "-q", "--allow-empty", "-m", "c")
        return _sh(self.repo, "rev-parse", "HEAD")

    def open(self, tests=(T1,), kind="tests", sha=None, **kw):
        return mainfix.open_fix(kind, "main 전체 시험 빨강 — x", "본문", list(tests), sha or self.shas[-1],
                                state_path=self.state, run=self.cli, **kw)

    def slot(self, kind="tests"):
        return mainfix.slot(mainfix.load(self.state), kind)

    def close(self, issue, merged=None, state="merged"):
        """수리 이슈를 닫는다. `merged` 가 있으면 그 커밋으로 머지한 요청(`state` 가 다르면 그 상태의 요청)을 둔다."""
        if merged or state != "merged":
            rid = tracker.merge_req_create(self.conn, issue, f"fix-{issue}", "초록", repo="claude")
            tracker.merge_req_mark(self.conn, rid, state, (merged or "")[:9])
        tracker.update(self.conn, issue, state="done")
        assert tracker.get(self.conn, issue)["state"] == "done"


@pytest.fixture
def w(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _sh(repo, "init", "-q", "-b", "main")
    _sh(repo, "config", "user.email", "t@t")
    _sh(repo, "config", "user.name", "t")
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(repo))
    conn = tracker.connect()
    yield World(conn, Cli(conn), repo, tmp_path / "st" / "main-check.json")
    conn.close()


def test_first_red_makes_one_issue_and_launches_it(w):
    got = w.open([T1, T2, T1], blamed=(31, 32, 31))
    n = got["issue"]
    assert got == {"issue": n, "did": "new"}
    assert w.cli.calls[0] == ("issue-new", "main 전체 시험 빨강 — x", "--size", "S", "--tags", "repo:watchdog,auto:repair", "--body", "본문")
    row = tracker.get(w.conn, n)
    assert row["size"] == "S" and row["tags"] == "repo:watchdog,auto:repair"
    assert w.cli.named("issue-launch") == [(str(n),)] and w.cli.named("notify") == []
    logs = w.cli.named("issue-log")
    assert [i for i, _t in logs] == ["31", "32"] and all(f"#{n}" in t and "\n" not in t for _i, t in logs)
    assert (w.slot()["issue"], w.slot()["tests"], w.slot()["sha"]) == (n, [T1, T2], w.shas[-1])


# ── 설계서 6절의 표 ───────────────────────────────────────────────────

def test_open_issue_is_kept_and_new_tests_are_noted_once(w):
    n = w.open()["issue"]
    w.cli.names()
    assert w.open() == {"issue": n, "did": "kept"} and w.cli.names() == []
    assert w.open([T1, T2]) == {"issue": n, "did": "noted"}
    (who, text), = w.cli.named("issue-log")
    assert who == str(n) and T2 in text and T1 not in text and "\n" not in text
    assert w.cli.names() == ["issue-log"]
    assert w.open([T2]) == {"issue": n, "did": "kept"} and w.cli.names() == []      # 이미 적은 것은 다시 안 적는다


@pytest.mark.parametrize("state", tracker.MERGE_OPEN_STATES)
def test_closed_issue_whose_merge_is_in_line_is_kept(w, state):
    n = w.open()["issue"]
    w.close(n, state=state)
    assert w.open() == {"issue": n, "did": "kept"}


def test_closed_issue_whose_merge_landed_after_this_commit_is_kept(w):
    """이 전체 시험은 그 수리가 들어오기 전 커밋을 쟀다. 그 머지를 담은 커밋에서는 들어온 것이다."""
    n = w.open()["issue"]
    later = w.commit()
    w.close(n, merged=later)
    assert w.open(sha=w.shas[-1]) == {"issue": n, "did": "kept"}
    assert w.open(sha=later)["did"] == "new"


def test_same_test_red_after_the_fix_landed_makes_a_new_one_and_the_third_calls_a_person(w):
    first = w.open()["issue"]
    w.close(first, merged=w.shas[0])
    got = w.open([T1, T2])
    assert got["did"] == "new" and got["issue"] != first
    w.close(got["issue"], merged=w.shas[1])
    w.cli.names()
    third = w.open([T1])
    assert third["did"] == "stop" and third["issue"] not in (None, first, got["issue"])
    assert w.cli.named("issue-launch") == []
    (title, *opts), = w.cli.named("notify")
    assert "사람" in title + " ".join(opts) and opts[opts.index("--issue") + 1] == str(third["issue"])
    assert opts[opts.index("--kind") + 1] == "ask" and opts[opts.index("--url") + 1] == place()
    w.cli.names()
    assert w.open([T1]) == {"issue": third["issue"], "did": "kept"} and w.cli.names() == []   # 열어 둔 이슈가 다시 알리지 않게 한다


def test_closed_without_a_merge_makes_a_new_one_and_counts_too(w):
    for did in ("new", "new", "stop"):
        got = w.open()
        assert got["did"] == did
        w.close(got["issue"])
    n = w.open([T2])["issue"]
    w.close(n, state="failed")                                       # 빨강으로 끝난 요청은 줄에 없다
    assert w.open([T2])["did"] == "new"


def test_different_test_after_the_fix_landed_starts_its_own_count(w):
    w.close(w.open()["issue"], merged=w.shas[0])
    w.close(w.open()["issue"], merged=w.shas[0])
    got = w.open([T2])
    assert got["did"] == "new"
    w.close(got["issue"], merged=w.shas[0])
    assert w.open([T1])["did"] == "stop"                             # 사이에 다른 시험이 끼어도 앞의 셈은 남는다


def test_deleted_issue_counts_as_closed_without_a_merge(w):
    n = w.open()["issue"]
    w.conn.execute("DELETE FROM issue WHERE id=?", (n,))
    w.conn.commit()
    assert w.open()["did"] == "new"


# ── 두 종류, 실패, 비우기 ─────────────────────────────────────────────

def test_test_repair_and_deploy_repair_do_not_block_each_other(w):
    a, b = w.open()["issue"], w.open((), kind="deploy")["issue"]
    assert a != b and len(w.cli.named("issue-launch")) == 2
    assert w.open((), kind="deploy") == {"issue": b, "did": "kept"}  # 시험 이름이 없는 종류는 열려 있으면 그만이다
    assert w.open() == {"issue": a, "did": "kept"}
    for did in ("new", "stop"):
        w.close(b, merged=w.shas[0])
        got = w.open((), kind="deploy")
        assert got["did"] == did
        b = got["issue"]
    assert w.slot()["issue"] == a
    with pytest.raises(ValueError):
        w.open(kind="other")


def test_refused_launch_keeps_the_number_and_calls_a_person(w):
    w.cli.rc["issue-launch"] = 3
    got = w.open()
    assert got["did"] == "failed" and got["issue"] == w.slot()["issue"] is not None
    (title, *opts), = w.cli.named("notify")
    assert "issue-launch 가 거절했다" in " ".join(opts) and opts[opts.index("--issue") + 1] == str(got["issue"])
    assert opts[opts.index("--url") + 1] == place()
    assert w.open() == {"issue": got["issue"], "did": "kept"}


@pytest.mark.parametrize("rc", [1, FileNotFoundError("issue-new"), subprocess.TimeoutExpired(["issue-new"], 1)])
def test_issue_that_could_not_be_made_is_made_by_the_next_call(w, rc):
    first = w.open()["issue"]
    w.close(first)
    w.cli.names()
    w.cli.rc["issue-new"] = rc
    assert w.open(blamed=(31,)) == {"issue": None, "did": "failed"}
    assert w.slot()["issue"] is None and w.cli.names() == ["issue-new", "notify"]
    w.cli.rc.clear()
    got = w.open()
    assert got["did"] == "new" and got["issue"] != first             # 못 만든 것은 횟수에 안 든다


def test_unreadable_issue_table_does_not_open_a_second_issue(w, monkeypatch, tmp_path):
    """앞 이슈가 열려 있는지 모르면 새로 만들지 않는다."""
    n = w.open()["issue"]
    w.cli.names()
    broken = tmp_path / "broken.db"
    broken.write_text("이것은 DB 가 아니다" * 100)
    monkeypatch.setattr(tracker, "DB_PATH", str(broken))
    assert w.open() == {"issue": None, "did": "failed"} and w.cli.names() == ["notify"] and w.slot()["issue"] == n


def test_settle_tells_only_an_open_issue_and_clears_only_that_kind(w):
    assert mainfix.settle("tests", "초록", state_path=w.state, run=w.cli) is None and not os.path.exists(w.state)
    n, d = w.open()["issue"], w.open((), kind="deploy")["issue"]
    w.cli.names()
    assert mainfix.settle("tests", "main 전체 시험 초록", state_path=w.state, run=w.cli) == n
    assert w.cli.calls == [("issue-log", str(n), "main 전체 시험 초록")]
    assert w.slot() == {} and w.slot("deploy")["issue"] == d
    w.cli.names()
    w.close(d)
    assert mainfix.settle("deploy", "배포됐다", state_path=w.state, run=w.cli) == d and w.cli.names() == []
    assert w.open((), kind="deploy")["did"] == "new" and mainfix.load(w.state)["seen"]["deploy"]["deploy"][0] == 1


@pytest.mark.parametrize("kind,tests", [("tests", (T1,)), ("deploy", ())])
def test_killed_before_the_launch_is_launched_by_the_next_call(w, kind, tests):
    """칸에 번호를 적고 띄우기 전에 죽으면 열린 이슈만 남는다 — 「이미 고치는 중」이 아니다."""
    w.cli.rc["issue-launch"] = Killed()
    with pytest.raises(Killed):
        w.open(tests, kind=kind)
    n = w.slot(kind)["issue"]
    w.cli.rc.clear()
    w.cli.names()
    assert n and w.open(tests, kind=kind) == {"issue": n, "did": "new"} and w.cli.names() == ["issue-launch"]
    assert w.open(tests, kind=kind) == {"issue": n, "did": "kept"} and w.cli.names() == []


def test_killed_before_calling_a_person_calls_by_the_next_call(w):
    for _ in range(2):
        w.close(w.open()["issue"])
    w.cli.rc["notify"] = Killed()
    with pytest.raises(Killed):
        w.open()
    w.cli.rc.clear()
    w.cli.names()
    assert w.open()["did"] == "stop" and w.cli.names() == ["notify"]
    assert w.open()["did"] == "kept" and w.cli.names() == []


def test_killed_right_after_the_launch_is_not_launched_twice(w):
    """띄운 뒤 적기 전에 죽었거나, 그사이 사람이 띄웠다 — 그 이슈에 세션이 있다."""
    w.cli.after["issue-launch"] = Killed()
    with pytest.raises(Killed):
        w.open()
    n = w.slot()["issue"]
    tracker.add_session(w.conn, n, "t", "", "0bd1447f")
    w.cli.names()
    assert w.open() == {"issue": n, "did": "kept"} and w.cli.names() == [] and not w.slot()["todo"]


@pytest.mark.parametrize("lost", [Killed(), subprocess.TimeoutExpired(["issue-new"], 1)])
def test_made_issue_whose_number_was_lost_is_taken_up(w, lost):
    """만들어 놓고 답을 잃었다(만드는 도중에 죽음, 읽기 시한) — 다음 부름이 그 이슈를 찾아 띄운다. 하나 더 만들지 않는다."""
    first = w.open()["issue"]
    w.close(first)
    w.cli.after["issue-new"] = lost
    if isinstance(lost, Killed):
        with pytest.raises(Killed):
            w.open()
    else:
        assert w.open() == {"issue": None, "did": "failed"}
    w.cli.after.clear()
    w.cli.names()
    got = w.open([T1, T2])
    assert got["did"] == "new" and got["issue"] > first and w.cli.names() == ["issue-log", "issue-launch"]
    assert w.slot()["issue"] == got["issue"] and w.slot()["tests"] == [T1, T2]
    w.close(got["issue"])
    assert w.open()["did"] == "stop"                                 # 찾은 이슈도 횟수에 든다


def test_resume_finishes_what_a_dead_or_refused_call_left(w):
    """배포 수리는 다음 되돌림까지 아무도 다시 안 부른다 — 되돌린 직후라 콘솔에 못 닿은 때가 흔하다."""
    def resume():
        return mainfix.resume("deploy", state_path=w.state, run=w.cli)
    assert resume() is None and not os.path.exists(w.state)
    w.cli.rc["issue-new"] = 1
    assert w.open((), kind="deploy", blamed=(31,))["did"] == "failed" and resume() == "failed"
    w.cli.rc = {"issue-launch": Killed()}
    with pytest.raises(Killed):
        resume()
    w.cli.rc = {}
    w.cli.names()
    n = w.slot("deploy")["issue"]
    assert resume() == "new" and w.cli.calls[-1] == ("issue-launch", str(n)) and w.cli.calls[0][:2] == ("issue-log", "31")
    assert tracker.get(w.conn, n)["body"] == "본문"
    w.cli.names()
    assert resume() is None and w.cli.names() == []


def test_resume_leaves_a_closed_issue_alone(w):
    w.cli.rc["issue-launch"] = Killed()
    with pytest.raises(Killed):
        w.open((), kind="deploy")
    w.close(w.slot("deploy")["issue"])
    w.cli.names()
    assert mainfix.resume("deploy", state_path=w.state, run=w.cli) is None and w.cli.names() == []


@pytest.mark.parametrize("by", ["resume", "open"])
def test_leftover_launch_of_an_issue_a_person_put_on_hold_is_dropped(w, by):
    w.cli.rc["issue-launch"] = Killed()
    with pytest.raises(Killed):
        w.open((), kind="deploy", blamed=(31,))
    n = w.slot("deploy")["issue"]
    tracker.update(w.conn, n, state="hold")
    w.cli.rc = {}
    w.cli.names()
    if by == "resume":
        assert mainfix.resume("deploy", state_path=w.state, run=w.cli) is None
    else:
        assert w.open((), kind="deploy") == {"issue": n, "did": "kept"}
    assert w.cli.names() == [] and w.slot("deploy")["issue"] == n and not w.slot("deploy")["todo"]
    tracker.update(w.conn, n, state="open")                     # 보류를 푸는 것은 띄우라는 말이 아니다
    assert mainfix.resume("deploy", state_path=w.state, run=w.cli) is None and w.cli.names() == []


# ── 손으로 친 배포 ────────────────────────────────────────────────────

@pytest.fixture
def deployed(w, monkeypatch, tmp_path):
    """배포 자리에 표와 미완 표식을 두는 함수 — `bin/deploy-console` 이 남기는 꼴이다."""
    d = tmp_path / "deploy"
    d.mkdir()
    monkeypatch.setattr(config, "DEPLOY_DIR", str(d))
    monkeypatch.setitem(config.MERGE_REPOS, mainfix.REPO_KEY, {"label": "관제소", "path": str(w.repo), "base": "main"})

    def put(sha, dirty=False, pending=False):
        (d / "DEPLOYED_FROM").write_text(json.dumps({"sha": sha, "at": "2026-12-09T04:13:37+09:00", "dirty": dirty}))
        (d / "DEPLOYED_FROM.pending").unlink(missing_ok=True)
        if pending:
            (d / "DEPLOYED_FROM.pending").write_text("")
    return put


@pytest.mark.parametrize("launched", [True, False])
def test_hand_deploy_that_passed_settles_at_the_next_turn(w, deployed, launched):
    """머지 워커 밖의 배포는 `settle` 을 안 부른다 — 그대로 두면 이미 풀린 고장의 세션이 다음 차례에 뜬다."""
    if not launched:
        w.cli.rc["issue-launch"] = Killed()
        with pytest.raises(Killed):
            w.open((), kind="deploy")
        w.cli.rc = {}
    else:
        w.open((), kind="deploy")
    n = w.slot("deploy")["issue"]
    w.cli.names()
    deployed(w.commit())
    assert mainfix.resume("deploy", state_path=w.state, run=w.cli) is None
    assert [(c[0], c[1]) for c in w.cli.calls] == [("issue-log", str(n))]
    assert w.slot("deploy") == {} and "deploy" not in mainfix.load(w.state)["seen"]


def test_second_rollback_under_an_open_repair_needs_a_deploy_of_its_own_commit(w, deployed):
    n = w.open((), kind="deploy")["issue"]
    between, second = w.commit(), w.commit()
    assert w.open((), kind="deploy", sha=second) == {"issue": n, "did": "kept"}
    mainfix.open_fix("deploy", "되돌렸다", "본문", (), "", state_path=w.state, run=w.cli)
    assert w.slot("deploy")["sha"] == second                    # 못 읽은 커밋으로 덮지 않는다
    deployed(between)
    mainfix.resume("deploy", state_path=w.state, run=w.cli)
    assert w.slot("deploy")["issue"] == n
    deployed(second)
    mainfix.resume("deploy", state_path=w.state, run=w.cli)
    assert w.slot("deploy") == {}


def test_kept_test_repair_keeps_the_commit_it_was_opened_for(w):
    w.open()
    w.open(sha=w.commit())
    assert w.slot()["sha"] == w.shas[-1]


@pytest.mark.parametrize("mark", [
    lambda w: {"sha": w.shas[0]},                               # 고장 난 커밋 앞의 배포 — 되돌린 자리이거나 옛 체크아웃에서 쳤다
    lambda w: {"sha": w.shas[-1], "pending": True},             # 같은 커밋이 전에는 떴다(개인 플러그인 탓 등) — 지금은 되돌린 자리다
    lambda w: {"sha": w.shas[-1], "dirty": True},               # 커밋 안 한 손질로 떴다 — main 은 아직 안 뜬다
])
def test_deploy_place_that_does_not_prove_main_keeps_the_repair(w, deployed, mark):
    w.cli.rc["issue-launch"] = Killed()
    with pytest.raises(Killed):
        w.open((), kind="deploy")
    w.cli.rc = {}
    n = w.slot("deploy")["issue"]
    deployed(**mark(w))
    assert mainfix.resume("deploy", state_path=w.state, run=w.cli) == "new"
    assert w.cli.calls[-1] == ("issue-launch", str(n)) and w.slot("deploy")["issue"] == n


def test_a_good_deploy_says_nothing_about_red_tests(w, deployed):
    w.cli.rc["issue-launch"] = Killed()
    with pytest.raises(Killed):
        w.open()
    w.cli.rc = {}
    deployed(w.shas[-1])
    assert mainfix.resume("tests", state_path=w.state, run=w.cli) == "new" and w.slot()


def test_two_callers_at_once_launch_once(w):
    """같은 종류를 두 프로세스가 겹쳐 불러도 한 번만 만들고 한 번만 띄운다."""
    busy, go, got, calls = threading.Event(), threading.Event(), {}, []

    def run(argv):
        calls.append(os.path.basename(argv[0]))
        if calls[-1] == "issue-launch":
            busy.set()
            go.wait(0.5)                                             # 잠금이 없으면 이 사이에 둘째가 `todo` 를 보고 또 띄운다
        return subprocess.CompletedProcess(argv, 0, stdout=f"#{n} http://x\n" if calls[-1] == "issue-new" else "", stderr="")

    def call(who):
        got[who] = mainfix.open_fix("deploy", "되돌렸다", "본문", [], w.shas[-1], state_path=w.state, run=run)
    n = tracker.create(w.conn, "자리", size="S")
    a = threading.Thread(target=call, args=("a",))
    a.start()
    assert busy.wait(10)
    call("b")
    go.set()
    a.join()
    assert got == {"a": {"issue": n, "did": "new"}, "b": {"issue": n, "did": "kept"}}
    assert calls == ["issue-new", "issue-launch"]


def test_a_test_flapping_between_red_and_green_still_calls_a_person(w, monkeypatch):
    """초록이 칸은 비우고 횟수는 7일 남긴다. 지난 횟수는 없는 것이다."""
    now = [mainfix._now()]
    monkeypatch.setattr(mainfix, "_now", lambda: now[0])

    def turn(tests=(T1,)):
        got = w.open(tests)
        w.close(got["issue"], merged=w.shas[0])
        mainfix.settle("tests", "초록", state_path=w.state, run=w.cli)
        assert w.slot() == {}
        return got["did"]
    assert [turn(), turn([T2]), turn(), turn()] == ["new", "new", "new", "stop"]
    now[0] += mainfix.SEEN_SEC + 1
    assert turn() == "new"
    now[0] += mainfix.SEEN_SEC - 1
    assert [turn(), turn()] == ["new", "stop"]


# ── 인계한 수리 이슈 ──────────────────────────────────────────────────

def _hand_over(w, issue, end="인계", **kw):
    child = tracker.create(w.conn, "후속", size="S", parent_id=issue, **kw)
    tracker.update(w.conn, issue, state="done", end_kind=end)
    return child


def test_handed_over_repair_is_still_in_hand_down_the_chain(w):
    n = w.open()["issue"]
    second = _hand_over(w, n)
    third = _hand_over(w, second)
    w.cli.names()
    assert w.open() == {"issue": n, "did": "kept"} and w.cli.names() == []
    assert w.open([T1, T2]) == {"issue": n, "did": "noted"}
    assert [i for i, _t in w.cli.named("issue-log")] == [str(third)]             # 일을 쥔 이슈에 적는다
    later = w.commit()
    w.close(third, merged=later)
    assert w.open() == {"issue": n, "did": "kept"}                                # 후속의 머지가 이번 커밋 뒤에 들어왔다
    assert w.open(sha=later)["did"] == "new"


def test_settle_tells_the_follow_up(w):
    n = w.open()["issue"]
    child = _hand_over(w, n)
    w.cli.names()
    assert mainfix.settle("tests", "초록", state_path=w.state, run=w.cli) == n
    assert w.cli.calls == [("issue-log", str(child), "초록")]


def test_open_child_of_a_repair_that_did_not_hand_over_does_not_hold(w):
    """완료로 닫힌 이슈의 자식과 판 밖 후속은 이 고장의 일이 아니다."""
    _hand_over(w, w.open()["issue"], end="완료")
    got = w.open()
    assert got["did"] == "new"
    _hand_over(w, got["issue"], tags=tracker.OUTSIDE_TAG)
    assert w.open()["did"] == "stop"


def test_commands_do_not_carry_the_callers_session(monkeypatch, tmp_path):
    """세션이 손으로 돌려도 새 이슈가 그 세션의 이슈나 요건에 달리지 않는다."""
    exe = tmp_path / "x"
    exe.write_text(f"#!{sys.executable}\nimport os\nprint(os.environ.get('CLAUDE_CODE_SESSION_ID', '없음'))\n")
    exe.chmod(0o755)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "0bd1447f-7688")
    assert mainfix._run([str(exe)]).stdout.strip() == "없음"


# ── 기록 파일 ─────────────────────────────────────────────────────────

def test_concurrent_writers_do_not_lose_each_other(w):
    """머지 워커와 `main-check` 가 한 기록에 쓴다."""
    code = ("import sys\nsys.path.insert(0, %r)\nimport mainfix\n"
            "for i in range(60):\n    mainfix.update(sys.argv[1], lambda s: s.__setitem__(sys.argv[2], s.get(sys.argv[2], 0) + 1))\n"
            % os.path.dirname(os.path.abspath(mainfix.__file__)))
    ps = [subprocess.Popen([sys.executable, "-c", code, w.state, k]) for k in ("a", "b", "a")]
    seen = []

    def read():
        while any(p.poll() is None for p in ps):
            if os.path.exists(w.state):
                with open(w.state, encoding="utf-8") as f:
                    seen.append(json.load(f))                        # 읽는 쪽이 반쪽을 보지 않는다
    t = threading.Thread(target=read)
    t.start()
    assert [p.wait(60) for p in ps] == [0, 0, 0]
    t.join()
    assert mainfix.load(w.state) == {"a": 120, "b": 60} and seen
    assert not os.path.exists(w.state + ".tmp")


def test_a_write_waits_for_the_one_in_progress(w):
    """읽어서 고치는 도중에 남이 쓰면 그 몫이 사라진다."""
    reading, done = threading.Event(), threading.Event()

    def slow(s):
        reading.set()
        done.wait(0.5)                                               # 잠금이 없으면 아래 쓰기가 이 사이에 끝난다
        s["a"] = 1
    t = threading.Thread(target=mainfix.update, args=(w.state, slow))
    t.start()
    assert reading.wait(10)
    mainfix.update(w.state, lambda s: s.update(b=1))
    done.set()
    t.join()
    assert mainfix.load(w.state) == {"a": 1, "b": 1}


def test_failed_change_leaves_the_old_record(w):
    mainfix.update(w.state, lambda s: s.update(a=1))
    with pytest.raises(TypeError):
        mainfix.update(w.state, lambda s: s.update(a=object()))
    assert mainfix.load(w.state) == {"a": 1}
