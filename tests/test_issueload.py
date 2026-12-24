"""프로세스를 이슈로 매기기(`issueload.py`, 이슈 #20268) — 열쇠 여섯 차례·본체 판정·읽기 캐시·묶기·가짜 /proc·라우트."""
import json
import os
import urllib.request

import pytest

import boxstat
import helpers
import issueload as il
import relayproto

P = boxstat.Proc
AT = 1796796674.0
JOB = "/var/x/.claude/jobs/abcd1234"


def _jobs(table):
    return lambda id8: table.get(id8)


def key(env=None, cwd="/", cmd="x", mine=True, jobs=None):
    return il.key_of({"PATH": "/bin"} if env is None else env, cwd, cmd, mine, _jobs(jobs or {}))


# ── 열쇠: 표의 차례마다 한 건 ────────────────────────────────────────────────

def test_row1_not_mine_or_unreadable_environ_is_other():
    assert key(mine=False, cwd="/w/.worktrees/i5-x") == ("other", None)
    assert key(env={}, cwd="/w/.worktrees/i5-x") == ("other", None)         # environ 을 못 읽은 것


def test_row2_gate_by_cwd_carries_issue_number():
    cwd = "/var/x/.watchdog/_gate-worktree-i123-abc/repo"
    assert key(cwd=cwd, jobs={"abcd1234": 9}, env={"CLAUDE_JOB_DIR": JOB}) == ("gate", 123)    # 세션 자식이어도 게이트가 먼저


@pytest.mark.parametrize("cwd, want", [
    ("/var/x/.watchdog/_gate-worktree-i20268-issue-load/repo", 20268),
    ("/w/u/edge/.worktrees/_gate-i2511-hold-extend", 2511),
    ("/w/u/edge/.worktrees/_gate-i2511-hold-extend/sub (deleted)", 2511),
    ("/var/x/_skip-worktree-i31-a", 31),
    ("/var/x/_base-i32-a/b", 32),
], ids=["관제소 게이트", "EdgeSquare 게이트", "EdgeSquare 지워진 cwd", "skip 꼴", "base 꼴"])
def test_row2_gate_worktree_forms(cwd, want):
    assert key(cwd=cwd) == ("gate", want)


def test_row2_gate_by_env_has_no_number():
    assert key(env={"WATCHDOG_GATE_RUN": "1"}, cwd="/tmp") == ("gate", None)
    assert key(env={"WATCHDOG_GATE_RUN": "0"}, cwd="/tmp") == ("other", None)


def test_row2_gate_env_inside_a_session_is_the_session_issue():
    """세션이 제 손으로 돌린 `bin/claude-test` 점검도 `WATCHDOG_GATE_RUN=1` 을 자식에 싣는다 — 잡 폴더가 있으면 그 세션 이슈 몫이다."""
    env = {"WATCHDOG_GATE_RUN": "1", "CLAUDE_JOB_DIR": JOB}
    assert key(env=env, cwd="/w/.worktrees/i7-x", jobs={"abcd1234": 42}) == ("issue", 42)
    assert key(env=env, cwd="/x/_gate-worktree-i5-a", jobs={"abcd1234": 42}) == ("gate", 5)     # cwd 게이트는 여전히 먼저


def test_row3_gradle_daemon_is_shared():
    cmd = "java -Xmx2g org.gradle.launcher.daemon.bootstrap.GradleDaemon 8.5"
    assert key(cmd=cmd, cwd="/w/.worktrees/i5-x") == ("shared", "gradle")


def test_row3_kotlin_daemon_is_shared():
    cmd = "java -cp kotlin-compiler-embeddable.jar org.jetbrains.kotlin.daemon.KotlinCompileDaemon --daemon-runFilesPath /x"
    assert key(cmd=cmd, cwd="/w/.worktrees/i5-x", env={"CLAUDE_JOB_DIR": JOB}, jobs={"abcd1234": 5}) == ("shared", "kotlin")


def test_row4_session_child_by_primary_issue():
    env = {"CLAUDE_JOB_DIR": JOB}
    assert key(env=env, cwd="/w/.worktrees/i7-x", jobs={"abcd1234": 42}) == ("issue", 42)    # 주 이슈가 cwd 보다 앞
    assert key(env=env, cwd="/w/.worktrees/i7-x", jobs={}) == ("free", None)
    assert key(env={"CLAUDE_JOB_DIR": JOB + "/"}, jobs={"abcd1234": 3}) == ("issue", 3)     # 끝 빗금


def test_row4_empty_job_dir_falls_through_to_worktree():
    assert key(env={"CLAUDE_JOB_DIR": ""}, cwd="/w/.worktrees/i7-x") == ("issue", 7)


@pytest.mark.parametrize("cwd", ["/g/.worktrees/i123-x", "/g/.claude/worktrees/i123-x/sub", "/g/worktrees/worktree-i123-x",
                                 "/g/.claude/worktrees/i123-x (deleted)"],
                         ids=["점 워크트리", "claude 워크트리", "worktree- 꼴", "지워진 cwd"])
def test_row5_worktree_cwd(cwd):
    assert key(cwd=cwd) == ("issue", 123)


def test_row5_deleted_gate_cwd_still_matches():
    assert key(cwd="/x/_gate-worktree-i77-q/y (deleted)") == ("gate", 77)


@pytest.mark.parametrize("cwd", ["/srv/u", "/g/worktrees/main-x", "/g/.worktrees/issue-5", "/g/.worktrees/ix5-a"])
def test_row6_everything_else_is_other(cwd):
    assert key(cwd=cwd) == ("other", None)


# ── 세션 본체 ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("comm,cmd,exe,want", [
    ("2.1.347", "claude", "", True),
    ("x", "claude bg-spare --x", "", True),
    ("x", "/opt/bin/claude bg-pty-host 1", "", True),
    ("claude", "node /opt/cli.js", "", True),
    ("x", "claude", "", True),
    ("x", "/w/u/.local/bin/claude --resume abc", "", True),
    ("x", "claude daemon run", "", True),
    ("MainThread", "x --y", "/w/u/.local/share/claude/versions/2.1.347", True),
    ("node", "node server.js", "/usr/bin/node", False),
    ("x", "claude-test --only precheck", "/usr/bin/python3", False),
    ("x", "/w/bin/claude-test", "", False),
    ("2.1", "x", "", False),
    ("", "", "", False),
], ids=["comm 판 번호", "bg-spare", "경로 bg-pty-host", "comm claude", "대화형", "경로 대화형", "daemon run", "exe 판 자리",
        "node", "claude-test", "경로 claude-test", "두 마디", "빈 값"])
def test_is_session_body(comm, cmd, exe, want):
    assert il.is_session_body(comm, cmd, exe) is want


def test_is_session_body_exe_is_optional():
    assert il.is_session_body("2.1.347", "x") is True and il.is_session_body("x", "y") is False


# ── read_proc: 가짜 /proc ──────────────────────────────────────────────────

def _fake(root, pid, *, env=b"A=1\0CLAUDE_JOB_DIR=/j/jobs/zz99\0JUNK\0=x\0", cmd=b"python3\0-m\0foo\0", cwd="/w/.worktrees/i8-a",
          comm="python3", exe=None):
    d = root / str(pid)
    d.mkdir(parents=True)
    if env is not None:
        (d / "environ").write_bytes(env)
    if cmd is not None:
        (d / "cmdline").write_bytes(cmd)
    (d / "comm").write_text(comm + "\n")
    os.symlink(cwd, d / "cwd")
    if exe is not None:
        os.symlink(exe, d / "exe")


def test_read_proc_reads_a_fake_tree(tmp_path):
    _fake(tmp_path, 5, exe="/usr/bin/python3.12")
    env, cwd, cmd, mine, comm, exe = il.read_proc(str(tmp_path), 5)
    assert env == {"A": "1", "CLAUDE_JOB_DIR": "/j/jobs/zz99"}          # `=` 없는 조각과 빈 이름은 버린다
    assert (cwd, cmd, mine, comm, exe) == ("/w/.worktrees/i8-a", "python3 -m foo", True, "python3", "/usr/bin/python3.12")


def test_read_proc_missing_pid_is_empty_and_not_mine(tmp_path):
    assert il.read_proc(str(tmp_path), 99) == ({}, "", "", False, "", "")


def test_read_proc_unreadable_pieces_are_empty(tmp_path):
    _fake(tmp_path, 6, env=None, cmd=None)
    env, cwd, cmd, mine, comm, exe = il.read_proc(str(tmp_path), 6)
    assert env == {} and cmd == "" and mine is True and cwd == "/w/.worktrees/i8-a" and exe == ""
    assert key_of_read(tmp_path, 6) == ("other", None)                  # environ 못 읽음 → 그 밖


def test_read_proc_not_mine_skips_environ(tmp_path, monkeypatch):
    _fake(tmp_path, 7, exe="/x/claude/versions/2.1.347")
    monkeypatch.setattr(os, "getuid", lambda: os.stat(tmp_path / "7").st_uid + 1)
    env, cwd, _cmd, mine, _comm, exe = il.read_proc(str(tmp_path), 7)
    assert mine is False and env == {} and cwd == "" and exe == ""


def key_of_read(root, pid):
    env, cwd, cmd, mine, _, _exe = il.read_proc(str(root), pid)
    return il.key_of(env, cwd, cmd, mine, _jobs({}))


# ── Attr: 캐시 ─────────────────────────────────────────────────────────────

class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def test_attr_reads_through_fake_proc_and_looks_up_job(tmp_path):
    _fake(tmp_path, 5)
    _fake(tmp_path, 6, env=b"X=1\0", cwd="/w/.worktrees/i31-z")
    _fake(tmp_path, 7, env=b"X=1\0", cmd=b"claude\0bg-spare\0", cwd="/w/.worktrees/i31-z", comm="2.1.347")
    a = il.Attr(str(tmp_path), Clock(), {"zz99": 55}.get)
    assert a.key(5, 1) == (("issue", 55), False)
    assert a.key(6, 1) == (("issue", 31), False)
    assert a.key(7, 1) == (("issue", 31), True)                         # 본체는 환경에 잡 폴더가 없어 cwd 로 매기고 본체 표지가 선다


def test_attr_marks_interactive_claude_by_exe(tmp_path):
    """대화형 `claude` 는 comm 이 판 번호가 아닐 수 있다 — 실행 파일 자리(`…/claude/versions/…`)로도 본체다."""
    _fake(tmp_path, 8, env=b"X=1\0", cmd=b"node\0x\0", cwd="/w/.worktrees/i31-z", comm="MainThread",
          exe="/w/u/.local/share/claude/versions/2.1.347")
    assert il.Attr(str(tmp_path), Clock(), _jobs({})).key(8, 1) == (("issue", 31), True)


def test_attr_cache_holds_until_ttl_then_rereads(tmp_path):
    _fake(tmp_path, 5, env=b"X=1\0", cwd="/w/.worktrees/i1-a")
    clock, seen = Clock(), []
    a = il.Attr(str(tmp_path), clock, lambda id8: seen.append(id8))
    assert a.key(5, 1)[0] == ("issue", 1)
    os.remove(tmp_path / "5" / "cwd")
    os.symlink("/w/.worktrees/i2-a", tmp_path / "5" / "cwd")
    clock.t += il.TTL_S - 1
    assert a.key(5, 1)[0] == ("issue", 1)                               # 아직 캐시
    assert a.key(5, 2)[0] == ("issue", 2)                               # 시작 틱이 다르면 다른 칸(pid 재사용)
    clock.t += 2
    assert a.key(5, 1)[0] == ("issue", 2)                               # 만료 뒤 다시 읽음


def test_attr_job_lookup_is_cached_per_id8(tmp_path):
    for pid in (5, 6, 7):
        _fake(tmp_path, pid)
    calls, clock = [], Clock()
    a = il.Attr(str(tmp_path), clock, lambda id8: calls.append(id8) or 9)
    for pid in (5, 6, 7):
        assert a.key(pid, 1)[0] == ("issue", 9)
    assert calls == ["zz99"]                                            # 같은 세션 id8 은 한 번만
    clock.t += il.TTL_S + 1
    a.key(5, 1)
    assert calls == ["zz99", "zz99"]


def test_attr_cache_is_cleared_over_the_cap(tmp_path, monkeypatch):
    _fake(tmp_path, 5, env=b"X=1\0")
    monkeypatch.setattr(il, "CACHE_MAX", 3)
    a = il.Attr(str(tmp_path), Clock(), _jobs({}))
    for start in range(3):
        a.key(5, start)
    assert len(a._keys) == 3
    a.key(5, 99)
    assert list(a._keys) == [(5, 99)]


def test_attr_default_lookup_uses_tracker_primary_issue(monkeypatch):
    import sessionlist
    import tracker
    closed = []

    class Conn:
        def close(self):
            closed.append(1)
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: Conn())
    monkeypatch.setattr(sessionlist, "primary_issue", lambda conn, bg: {"zz99": 12}.get(bg))
    assert il._db_issue("zz99") == 12 and il._db_issue("nope") is None
    assert closed == [1, 1]                                             # 연결은 늘 닫는다


def test_groups_reads_many_new_sessions_over_one_tracker_connection(tmp_path, monkeypatch):
    """한 요청에서 처음 보는 세션 id8 이 여럿이어도 트래커 연결은 하나다(`Attr.held`), 끝나면 닫는다."""
    import sessionlist
    import tracker
    opened, closed = [], []

    class Conn:
        def close(self):
            closed.append(1)

    def connect(*a, **k):
        opened.append(1)
        return Conn()
    monkeypatch.setattr(tracker, "connect", connect)
    monkeypatch.setattr(sessionlist, "primary_issue", lambda conn, bg: {"aa11": 1, "bb22": 2, "cc33": 3}.get(bg))
    for pid, id8 in ((5, "aa11"), (6, "bb22"), (7, "cc33")):
        _fake(tmp_path, pid, env=f"CLAUDE_JOB_DIR=/j/jobs/{id8}\0".encode())
    a = il.Attr(str(tmp_path), Clock())
    got = il.groups([P(5, 1, "a", 1.0, 1), P(6, 1, "b", 2.0, 1), P(7, 1, "c", 3.0, 1)], a)
    assert sorted(g["key"] for g in got) == ["i:1", "i:2", "i:3"]
    assert opened == [1] and closed == [1]
    il.groups([P(5, 1, "a", 1.0, 1)], a)                               # 캐시에 다 있으면 열지도 않는다
    assert opened == [1]


# ── 묶기 ───────────────────────────────────────────────────────────────────

def _attr(table):
    class A:
        def key(self, pid, start):
            return table[pid], False
    return A()


ROWS = (P(1, 1, "java", 150.0, 1000), P(2, 1, "node", 30.0, 500), P(3, 1, "gradle", 80.0, 700), P(4, 1, "sh", 10.0, 50),
        P(5, 1, "x", 5.0, 5), P(6, 1, "y", 40.0, 9), P(7, 1, "z", 0.0, 1))
TABLE = {1: ("issue", 7), 2: ("issue", 7), 3: ("gate", 7), 4: ("free", None), 5: ("other", None), 6: ("gate", None), 7: ("shared", "gradle")}


def test_groups_sums_and_keys():
    got = il.groups(ROWS, _attr(TABLE))
    by = {g["key"]: g for g in got}
    assert set(by) == {"i:7", "g:7", "f:", "o:", "g:", "s:gradle"}
    assert (by["i:7"]["n"], by["i:7"]["cpu"], by["i:7"]["rss"], by["i:7"]["kind"], by["i:7"]["iid"]) == (2, 180.0, 1500, "issue", 7)
    assert by["g:"]["iid"] is None and by["f:"]["iid"] is None and by["s:gradle"]["iid"] is None
    assert [p.pid for p in by["i:7"]["_ps"]] == [1, 2]
    assert [g["key"] for g in got][:2] == ["i:7", "g:7"]                # cpu 큰 순


def test_by_issue_gate_counts_in_total_and_in_gate_part():
    got = il.by_issue(ROWS, _attr(TABLE))
    assert got == {7: {"cpu": 2.6, "gate": 0.8, "n": 3}}               # 150+30+80 = 260 → 2.6 코어, 게이트 80 → 0.8


def test_by_issue_gate_alone_and_many_issues():
    rows = (P(1, 1, "a", 120.0, 1), P(2, 1, "b", 66.0, 1), P(3, 1, "c", 0.0, 1))
    got = il.by_issue(rows, _attr({1: ("gate", 5), 2: ("issue", 6), 3: ("issue", 6)}))
    assert got == {5: {"cpu": 1.2, "gate": 1.2, "n": 1}, 6: {"cpu": 0.7, "gate": 0.0, "n": 2}}


def test_by_issue_empty_when_nothing_matches():
    assert il.by_issue(ROWS[:1], _attr({1: ("other", None)})) == {}


# ── load_reply ─────────────────────────────────────────────────────────────

class Box:
    def __init__(self, state, rows=(), cpu=None, cores=None):
        self.state, self.rows = state, tuple(rows)
        self.cpu, self.cores = cpu, cores
        self.asked = 0

    def view(self):
        return {"procs": {"state": self.state, "by_cpu": []}, "cpu": self.cpu, "cores": self.cores}

    def proc_table(self):
        return {"at": AT if self.rows else None, "count": len(self.rows), "rows": self.rows}

    def procs_wanted(self):
        self.asked += 1


@pytest.mark.parametrize("state", ["off", "measuring"])
def test_load_reply_not_ready_has_no_issues(state):
    got = il.load_reply(Box(state, ROWS), _attr(TABLE), low=[9, 3])
    assert got == {"state": state, "at": None, "issues": {}, "low": [3, 9]}


def test_load_reply_ready():
    got = il.load_reply(Box("ready", ROWS), _attr(TABLE))
    assert got == {"state": "ready", "at": AT, "issues": {"7": {"cpu": 2.6, "gate": 0.8, "n": 3}}, "low": []}


# ── 라우트 ─────────────────────────────────────────────────────────────────

@pytest.fixture
def box(monkeypatch):
    b = Box("ready", ROWS)
    monkeypatch.setattr(boxstat, "SAMPLER", b)
    monkeypatch.setattr(il, "ATTR", _attr(TABLE))
    return b


def test_route_load_answers_json_and_is_not_shadowed_by_issue_paths(box, tmp_path, monkeypatch):
    import console
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    with helpers.LiveConsole() as c:
        with urllib.request.urlopen(c.base + il.DATA_PATH, timeout=10) as r:
            assert r.status == 200 and r.headers["Cache-Control"] == "no-store"
            assert r.headers["Content-Type"] == "application/json; charset=utf-8"
            got = json.load(r)
        c.get("/fresh")
        helpers.log_lines(str(log), 1)
    assert got["state"] == "ready" and got["issues"]["7"]["n"] == 3 and box.asked == 1
    assert il.DATA_PATH not in log.read_text()                          # 5초마다라 감사 줄을 남기지 않는다


@pytest.mark.parametrize("who", [{relayproto.H_TICKET: "0123456789abcdef" * 2},
                                 {relayproto.H_TICKET: "0123456789abcdef" * 2, relayproto.H_GUEST: "1"},
                                 {relayproto.H_GUEST: "1"}], ids=["표", "손님의 표", "표 없는 손님"])
def test_route_load_is_closed_to_tickets_and_guests(relay_srv, box, who):
    code, headers, body = helpers.relay_request(relay_srv, "GET", il.DATA_PATH, who)
    assert code == 404 and body == b"" and "application/json" not in headers.get("content-type", "")
    assert box.asked == 0


# ── 많이 쓰는 것(이슈 #20679) — `GET /issues/load?users=1` 의 `use`·`top` ──────

def _users(monkeypatch, rows, table, *, state="ready", cpu=50.0, cores=4, titles=None):
    import perf_view
    monkeypatch.setattr(perf_view, "_TITLES", {})
    return perf_view.load_users(Box(state, rows, cpu=cpu, cores=cores), _attr(table),
                                title_read=lambda ids: {n: t for n, t in (titles or {}).items() if n in ids})


def test_load_users_takes_the_two_biggest_and_drops_other(monkeypatch):
    rows = (P(1, 1, "a", 570.0, 1), P(2, 1, "pytest", 200.0, 1), P(3, 1, "c", 420.0, 1), P(4, 1, "d", 2000.0, 1))
    got = _users(monkeypatch, rows, {1: ("issue", 2636), 2: ("gate", 2636), 3: ("free", None), 4: ("other", None)},
                 cpu=97.9, cores=24, titles={2636: "관리 콘솔 화면"})
    assert got == {"use": 23.5, "top": [{"kind": "issue", "n": 2636, "t": "관리 콘솔 화면", "cpu": 7.7},
                                        {"kind": "free", "n": None, "t": "이슈 없는 세션", "cpu": 4.2}]}


def test_load_users_names_shared_and_unnumbered_gate_and_drops_small(monkeypatch):
    rows = (P(1, 1, "a", 20.0, 1), P(2, 1, "b", 30.0, 1), P(3, 1, "c", 90.0, 1))
    got = _users(monkeypatch, rows, {1: ("free", None), 2: ("shared", "gradle"), 3: ("gate", None)})
    assert got["top"] == [{"kind": "gate", "n": None, "t": "머지 게이트", "cpu": 0.9},
                          {"kind": "shared", "n": None, "t": "공유 — gradle 데몬", "cpu": 0.3}]
    assert got["use"] == 2.0


@pytest.mark.parametrize("state", ["off", "measuring"])
def test_load_users_not_ready_has_no_top(monkeypatch, state):
    assert _users(monkeypatch, ROWS, TABLE, state=state)["top"] == []


@pytest.mark.parametrize("over", [{"cpu": None}, {"cores": None}])
def test_load_users_unknown_cpu_has_no_use(monkeypatch, over):
    assert _users(monkeypatch, ROWS, TABLE, **over)["use"] is None


def test_route_load_users_adds_use_and_top_only_when_asked(box, monkeypatch):
    import perf_view
    monkeypatch.setattr(perf_view, "_TITLES", {})
    with helpers.LiveConsole() as c:
        plain = json.loads(c.get(il.DATA_PATH)[1])
        other = json.loads(c.get(il.DATA_PATH + "?users=2")[1])
        got = json.loads(c.get(il.DATA_PATH + "?users=1")[1])
    assert set(plain) == set(other) == {"state", "at", "issues", "low"}
    assert set(got) == set(plain) | {"use", "top"} and [t["kind"] for t in got["top"]] == ["issue", "gate"]   # free 0.1코어는 빠진다
    assert {k: got[k] for k in plain} == plain
