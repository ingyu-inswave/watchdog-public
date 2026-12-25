"""같은 워크트리의 같은 시험에 붙는다(이슈 #20701, 설계 2.3 「세션의 전체 시험」) — 원장 쪽(`pcs.run_fix`·`run_turn`)과 `pc-run` 쪽, 끝에 둘을 이은 시험."""
import io
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

import defaults
import heavyline
import lineshadow
import pcrun
import pcs
import pcsnap
import tracker
import wdhome
from test_pcrun import SHA, _go, repo  # noqa: F401 — repo 는 fixture
from test_pcrun_e2e import CLI, FAST_CLI, WD, _exe, _rows, world  # noqa: F401 — world 는 fixture
from test_pcrun_line import Line, far, tower, turn

NOW = 1_765_335_600.0
KEY = "a" * 32
BOARD = [{"name": n, "ssh": ssh, "takes": True, "reasons": []} for n, ssh in (("tower", "local"), ("lg", "u@lg"))]
AHEAD = "같은 시험이 앞에서 기다린다"


# ── 원장 ─────────────────────────────────────────────────────────────────────

class Ledger:
    """줄이 켜진 원장. `now` 를 옮겨 가며 부른다."""
    def __init__(self, conn):
        self.conn, self.now = conn, NOW

    def begin(self, same=KEY, *, caller="session", ago=0):
        return pcs.run_begin(self.conn, repo="demo", kind="claude-test", caller=caller, label="t", sha="", issue_id=None, now=self.now,
                             came=self.now - ago, same=same)

    def ask(self, rid, **kw):
        return pcs.run_turn(self.conn, rid, now=self.now, board=BOARD, tower=True, remote=True, skip=kw.pop("skip", ()), **kw)

    def fix(self, rid):
        return pcs.run_fix(self.conn, rid, now=self.now)

    def put(self, rid, **kw):
        assert pcs.run_update(self.conn, rid, now=self.now, **kw)

    def row(self, rid):
        return dict(self.conn.execute("SELECT * FROM pc_run WHERE id=?", (rid,)).fetchone())

    def set(self, key, value):
        tracker.setting_set(self.conn, key, value)

    def tied(self):
        """앞 호출이 불려 코드를 읽기 시작했고 뒤 호출이 매였다 → (앞, 뒤)."""
        a, b = self.begin(ago=60), self.begin(ago=30)
        assert self.ask(a)["pc"] and self.ask(b)["why"] == AHEAD
        assert self.fix(a) == 1
        return a, b


@pytest.fixture
def led():
    conn = tracker.connect()
    tracker.setting_set(conn, "line.on", "1")
    yield Ledger(conn)
    conn.close()


def test_the_later_one_waits_behind_the_first_and_gets_its_result(led):
    a, b = led.begin(), led.begin()
    assert led.ask(a)["pc"] == "tower"
    assert led.ask(b) == {"pc": "", "ahead": 0, "why": AHEAD}                # lg 가 비어 있어도 안 불린다
    assert led.fix(a) == 1
    assert led.ask(b) == {"pc": "", "rides": a, "state": "queued", "rc": None}
    led.put(a, pc="tower", state="running")
    assert led.ask(b) == {"pc": "", "rides": a, "state": "running", "rc": None}
    led.put(a, state="done", rc=1)                                            # 빨강도 함께 받는 결과다
    assert led.ask(b) == {"pc": "", "rides": a, "state": "done", "rc": 1}
    led.now += 3600                                                           # 결과는 늦게 물어도 그대로다
    assert led.ask(b)["rc"] == 1


@pytest.mark.parametrize("later", ["b" * 32, ""])
def test_another_test_or_an_unkeyed_one_goes_its_own_way(led, later):
    a, b = led.begin(), led.begin(later)
    assert led.ask(a)["pc"] == "tower" and led.ask(b)["pc"] == "lg"
    assert led.fix(a) == 0


def test_two_unkeyed_rows_are_not_the_same_test(led):
    a, b = led.begin(""), led.begin("")
    assert led.ask(a)["pc"] == "tower" and led.fix(a) == 0 and led.ask(b)["pc"] == "lg"


def test_a_call_after_the_code_was_read_is_not_tied(led):
    """코드를 읽기 시작한 뒤에 온 호출 — 싣는 동안은 기다리고, 앞이 돌기 시작하면 제 차례로 불린다."""
    a = led.begin()
    assert led.ask(a)["pc"] == "tower" and led.fix(a) == 0
    b = led.begin()
    assert led.ask(b)["why"] == AHEAD
    led.put(a, pc="tower", state="running")
    assert led.ask(b)["pc"] == "lg" and led.row(b)["rides"] == 0


@pytest.mark.parametrize("gone", [lambda w, a: w.put(a, state="cancelled"), lambda w, a: w.put(a, state="failed"),
                                  lambda w, a: setattr(w, "now", w.now + pcs.RUN_STALE_S + 5)])
def test_the_waiting_one_becomes_callable_when_the_front_leaves(led, gone):
    a, b = led.begin(), led.begin()
    assert led.ask(a)["pc"] and led.ask(b)["why"] == AHEAD
    gone(led, a)
    assert led.ask(b)["pc"] == "tower"


@pytest.mark.parametrize("started", [False, True])
@pytest.mark.parametrize("end", [{"state": "cancelled"}, {"state": "failed"}, {"state": "queued", "pc": ""}, {"state": "done", "rc": 69},
                                 {"state": "done", "rc": 75}, {"state": "done"}, {"state": "done", "rc": -15}, {"state": "done", "rc": 2},
                                 {"state": "done", "rc": 124}, {"state": "done", "rc": 137}, None])
def test_a_front_without_a_verdict_lets_go(led, started, end):
    """앞 호출이 판정 없이 끝나거나 줄로 돌아가거나 소식이 끊기면 매인 호출은 제 온 때로 선다."""
    a, b = led.tied()
    came = led.row(b)["came"]
    if started:
        led.put(a, pc="tower", state="running")
    if end is None:
        led.now += pcs.RUN_STALE_S + 5
    else:
        led.put(a, **end)
    got = led.ask(b)
    assert "rides" not in got and led.row(b)["rides"] == 0 and led.row(b)["came"] == came
    if end == {"state": "queued", "pc": ""}:
        assert got["why"] == AHEAD              # 앞 호출이 아직 줄에 있다 — 다시 불릴 때 다시 매인다
        assert led.ask(a)["pc"] and led.fix(a) == 1
    else:
        assert got["pc"]


def test_a_front_that_came_back_and_was_called_again_lets_go_before_it_reads(led):
    """줄로 돌아온 앞 호출이 뒤 호출보다 먼저 물어 다시 불려도, 매는 것은 코드를 다시 읽을 때다."""
    a, b = led.tied()
    led.put(a, state="queued", pc="")
    assert led.ask(a, skip=["tower"])["pc"] == "lg"
    assert led.row(b)["rides"] == 0
    c = led.begin()
    assert led.ask(c)["why"] == AHEAD
    assert led.fix(a) == 2 and led.row(c)["rides"] == a


def test_a_front_that_comes_back_waits_for_the_one_already_called(led):
    """앞 호출이 도는 중에 끊겨 줄로 돌아왔는데 뒤 호출이 이미 불려 채비하고 있다 — 앞 호출이 그 결과를 받는다."""
    a = led.begin()
    led.ask(a), led.fix(a)
    led.put(a, pc="tower", state="running")
    b = led.begin()
    assert led.ask(b)["pc"] == "lg"
    led.put(a, state="queued", pc="")
    assert led.ask(a)["why"] == AHEAD
    assert led.fix(b) == 1 and led.ask(a)["rides"] == b and led.ask(b)["pc"] == "lg"


def test_the_one_that_asked_first_is_the_front(led):
    """거의 함께 온 둘 가운데 늦게 온 쪽이 먼저 물어 불렸다 — 먼저 온 쪽이 다른 PC 를 받지 않고 그 결과를 함께 받는다."""
    a, b = led.begin(ago=1), led.begin()
    assert led.ask(b)["pc"] == "tower" and led.ask(a)["why"] == AHEAD
    assert led.fix(b) == 1 and led.ask(a)["rides"] == b


def test_a_dead_waiter_is_not_tied(led):
    a, b = led.begin(), led.begin()
    led.ask(b)
    led.now += pcs.RUN_STALE_S + 5
    led.ask(a)
    assert led.fix(a) == 0 and led.row(b)["rides"] == 0


def test_a_tied_row_holds_no_pc_and_blocks_nobody(led, monkeypatch):
    """매인 행은 PC 를 안 쥐고, 뒤의 다른 시험을 막지 않고, 「줄이 멈췄다」의 맨 앞으로 안 세어진다."""
    import linepump
    a, b = led.begin(ago=linepump.STUCK_S + 60), led.begin(ago=linepump.STUCK_S + 30)
    led.ask(a), led.ask(b), led.fix(a)
    led.put(a, pc="tower", state="running")
    led.ask(b)
    rows = pcs.line_rows(pcs.live_runs(led.conn, led.now), BOARD, led.now, hot_wait=0, join=True)
    assert [r["id"] for r in rows] == [a]
    said = []
    linepump._tell_stuck(led.conn, led.now, BOARD, "batch", 0, lambda *x, **k: said.append(x))
    assert not said
    c = led.begin("c" * 32)
    assert led.ask(c)["pc"] == "lg"


def test_turning_the_setting_off_lets_the_tied_one_go(led):
    a, b = led.tied()
    led.put(a, pc="tower", state="running")
    led.set("line.join", "0")
    assert led.ask(b)["pc"] == "lg" and led.row(b)["rides"] == 0


def test_with_the_setting_off_nobody_is_tied(led):
    led.set("line.join", "0")
    a, b = led.begin(), led.begin()
    assert led.ask(a)["pc"] == "tower" and led.ask(b)["pc"] == "lg" and led.fix(a) == 0


def test_with_the_line_off_nobody_is_tied_and_a_tied_one_leaves(led, monkeypatch):
    a, b = led.tied()
    led.set("line.on", "0")
    code, got = pcs.handle_api("run-turn", {"id": str(b), "tower": "1", "remote": "1", "skip": ""}, "", now=led.now)
    assert code == 200 and got["off"] and led.row(b)["rides"] == 0
    assert led.fix(a) == 0


def test_a_tied_row_that_ran_by_itself_is_no_longer_tied(led):
    """콘솔에 못 닿아 차례 없이 돈 매인 호출 — 돈 행이니 겹침과 빠르기에 센다."""
    _a, b = led.tied()
    led.put(b, pc="tower", state="running")
    assert led.row(b)["rides"] == 0 and led.row(b)["started"]


def test_an_unread_result_puts_it_back_in_line(led):
    a, b = led.tied()
    led.put(a, pc="tower", state="running")
    led.put(a, state="done", rc=0)
    assert led.ask(b, unread=a + 100)["rides"] == a         # 다른 앞 행 이야기다
    assert led.ask(b, unread=a)["pc"] and led.row(b)["rides"] == 0


def test_a_shared_result_is_not_a_run(led):
    """결과만 받은 행은 겹쳐 돈 것도, 그 PC 의 빠르기도, 하루의 전체 시험도 아니다."""
    a, b = led.tied()
    led.put(a, pc="tower", state="running")
    led.now += 1200
    led.put(a)
    led.ask(b)
    led.put(a, state="done", rc=0)
    led.put(b, state="done", rc=0)
    assert led.row(b)["pc"] == "" and led.row(b)["rides"] == a
    rows, here = lineshadow.ledger_rows(led.conn)
    assert [r["id"] for r in rows] == [a] and lineshadow.overlaps(rows, here, led.now) == []
    assert pcs.line_speed(led.conn, led.now) == {("claude-test", "tower"): 20}


def test_a_riding_row_is_not_counted_as_running(led):
    a, b = led.tied()
    led.put(a, pc="tower", state="running")
    led.now += 60
    led.ask(b)
    rows, here = lineshadow.ledger_rows(led.conn)
    assert lineshadow.overlaps(rows, here, led.now) == [] and [r["id"] for r in rows] == [a]


def test_fix_api(led):
    a, b = led.begin(), led.begin()
    led.ask(a), led.ask(b)

    def fix(rid):
        return pcs.handle_api("run-fix", {"id": str(rid)}, "", now=NOW)
    assert fix(a) == (200, {"ok": True, "riders": 1})
    assert fix("x")[0] == 400 and fix(999)[0] == 404
    led.put(a, pc="tower", state="running")
    assert fix(a)[0] == 404                     # 늦게 닿은 알림 — 이미 도는 행은 아무도 못 맨다


def test_begin_api_takes_the_key(led, monkeypatch, tmp_path):
    import config
    monkeypatch.setitem(config.MERGE_REPOS, "demo", {**config.MERGE_REPOS["edge"], "path": str(tmp_path)})
    form = {"repo": "demo", "kind": "k", "caller": "session"}
    code, got = pcs.handle_api("run-begin", {**form, "same": KEY}, "", now=NOW)
    assert code == 200 and led.row(got["id"])["same"] == KEY
    assert pcs.handle_api("run-begin", {**form, "same": "xyz"}, "", now=NOW)[0] == 400


def test_a_blocked_row_is_skipped_even_when_the_line_does_not_skip():
    """`line.skip` 이 「기다린다」여도 같은 시험이라 못 불리는 행이 뒤의 다른 시험을 막지는 않는다."""
    def row(rid, same, **kw):
        return {"id": rid, "cls": "session", "repo": "demo", "kind": "k", "came": rid, "pc": "", "called": 0, "running": False,
                "can": ("a", "b", "c"), "same": same, **kw}
    rows = [row(1, KEY), row(2, KEY), row(3, "")]
    assert heavyline.next_calls(rows, ["a", "b", "c"], 100, skip_ahead=False) == {1: "a", 3: "b"}
    assert heavyline.place(2, rows, 100) == (1, AHEAD)


# ── `pc-run` ─────────────────────────────────────────────────────────────────

def ride(rid=5, state="running", rc=None):
    return {"pc": "", "rides": rid, "state": state, "rc": rc}


class Join(Line):
    """`run-fix` 에 `riders` 로 답하는 콘솔. `order` 에 코드를 읽는 일과 콘솔에 알린 일이 온 차례로 쌓인다."""
    def __init__(self, board, turns=(), riders=0):
        super().__init__(board, turns)
        self.riders, self.order, self.files, self.cut = riders, [], [], False

    def api(self, action, form):
        got = super().api(action, form)
        if action == "run-fix":
            self.order.append("fix")
            if isinstance(self.riders, Exception):
                raise self.riders
            return {"ok": True, "riders": self.riders}
        if action == "run-update" and form.get("state"):
            self.order.append(form["state"])
            self.files.append((form["state"], _saved(self.lid)))
        return got

    def local(self, argv, cwd, env, *, low_prio, sink=None):
        self.order.append("local")
        if sink:
            sink(b"job out\n")
            if self.cut:
                sink(None)
        return super().local(argv, cwd, env, low_prio=low_prio)


def _saved(rid):
    try:
        with open(pcrun.copy_path(rid), "rb") as f:
            return f.read().decode()
    except FileNotFoundError:
        return None


@pytest.fixture
def snaps(monkeypatch):
    """스냅숏을 뜰 때마다 `order` 에 남기는 `(잇기 함수, 뜬 커밋들)`."""
    def on(w):
        def make(_top):
            w.order.append("snap")
            return {"sha": SHA, "tree": "b" * 40, "fallback": None, "warnings": []}
        monkeypatch.setattr(pcsnap, "make", make)
        return w
    return on


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))


def test_the_console_hears_before_the_code_is_read(repo, snaps):
    w = snaps(Join([far()], [turn("pc-b")]))
    assert _go(w, repo)[0] == 0 and w.order == ["fix", "snap", "running", "done"]
    w = Join([tower()], [turn("t")])
    assert _go(w, repo)[0] == 0 and w.order == ["fix", "running", "local", "done"]


@pytest.mark.parametrize("riders, again", [(1, True), (0, False)])
def test_a_second_attempt_reads_the_code_again_only_with_riders(repo, snaps, monkeypatch, riders, again):
    """거절당해 줄로 돌아갔다 다시 불렸다 — 매인 호출이 있으면 그사이 온 호출도 있을 수 있어 스냅숏을 다시 뜨고, 없으면 앞서 뜬 것을 그대로 보낸다."""
    w = snaps(Join([far(), far("pc-c")], [turn("pc-b"), turn("pc-c")], riders=riders))
    monkeypatch.setattr(pcsnap, "make", lambda _top: w.order.append("snap") or {
        "sha": f"{w.order.count('snap')}" * 40, "tree": "b" * 40, "fallback": None, "warnings": []})
    w.answers = {"pc-b": [{"ok": False, "code": "busy", "reason": ""}]}
    assert _go(w, repo)[0] == 0
    assert w.order == ["fix", "snap", "queued", "fix", *(["snap"] if again else []), "running", "done"]
    assert [r["sha"][0] for r in w.reqs] == ["1", "2" if again else "1"]


def test_a_run_that_is_not_keyed_keeps_its_snapshot(repo, snaps):
    w = snaps(Join([far(), far("pc-c")], [turn("pc-b"), turn("pc-c")]))
    w.answers = {"pc-b": [{"ok": False, "code": "busy", "reason": ""}]}
    assert _go(w, repo, "batch")[0] == 0 and w.order.count("snap") == 1 and "fix" not in w.order


def _same(repo, priority="session", **kw):
    w = Join([tower()], [turn("t")])
    _go(w, repo, priority, **kw)
    return w.forms("run-begin")[0].get("same")


def test_the_key_is_the_worktree_the_kind_the_args_and_the_pc(repo, tmp_path):
    key = _same(repo)
    assert len(key) == 32 and _same(repo) == key
    (tmp_path / "link").symlink_to(repo)
    assert _same(tmp_path / "link") == key                       # 같은 자리를 다른 이름으로 불렀다
    others = [_same(repo, extra=["-x"]), _same(repo, extra=["-x", "y"]), _same(repo, pick="t"), _same(repo, extra=["t"])]
    assert len({key, *others}) == 5
    two = tmp_path / "two"
    subprocess.run(["cp", "-r", str(repo), str(two)], check=True)
    assert _same(two) not in (None, key)


@pytest.mark.parametrize("priority, kw", [("batch", {}), ("merge", {}), ("session", {"ref": "HEAD"})])
def test_only_a_sessions_working_tree_run_is_keyed(repo, monkeypatch, priority, kw):
    if kw:
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "c", "--allow-empty"], cwd=repo, check=True)
        kw = {"ref": subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()}
    w = Join([far()], [turn("pc-b")])
    assert _go(w, repo, priority, **kw)[0] == 0
    assert "same" not in w.forms("run-begin")[0] and not w.forms("run-fix")


def test_with_the_line_off_nothing_is_keyed(repo):
    w = Join([tower()])
    w.on = False
    assert _go(w, repo)[0] == 0
    assert "same" not in w.forms("run-begin")[0] and not w.forms("run-fix") and not os.path.exists(wdhome.path("pcrun-out"))


@pytest.mark.parametrize("board, name", [([tower()], "t"), ([far()], "pc-b")])
def test_the_copy_is_what_went_to_stdout_and_is_whole_before_done(repo, board, name):
    w = Join(board, [turn(name)], riders=1)
    rc, out = _go(w, repo)
    copy = _saved(1)
    assert rc == 0 and out.endswith(copy) and f"PC-RUN 끝 — {name} rc=0" in copy.splitlines()[-1]
    assert ("job out\n" if name == "t" else "line\n") in copy
    assert dict(w.files)["running"] is None and dict(w.files)["done"] == copy


@pytest.mark.parametrize("riders", [0, pcrun.ApiDown("닿지 않는다")])
def test_no_copy_when_nobody_is_known_to_ride(repo, riders):
    """맸는지 모르면 출력을 안 남긴다 — 늦게 처리된 알림이 스냅숏 뒤에 온 호출을 맸을 수 있고, 파일이 없으면 그 호출은 제 차례로 돈다."""
    w = Join([tower()], [turn("t")], riders=riders)
    rc, _out = _go(w, repo)
    assert rc == 0 and w.ran() == ["t"] and _saved(1) is None


def test_after_a_lost_answer_no_later_attempt_leaves_a_copy(repo, snaps):
    """답을 못 받은 알림은 다음 시도의 스냅숏 뒤에 처리될 수도 있다 — 그 뒤로는 다시 알리지도, 사본을 남기지도 않는다."""
    w = snaps(Join([far(), far("pc-c")], [turn("pc-b"), turn("pc-c")], riders=pcrun.ApiDown("시한")))
    w.answers = {"pc-b": [{"ok": False, "code": "busy", "reason": ""}]}
    assert _go(w, repo)[0] == 0 and w.order == ["fix", "snap", "queued", "running", "done"] and _saved(1) is None


def test_the_copy_of_a_cut_attempt_never_shows(repo):
    """앞 시도가 흘린 출력은 남지 않고, 다시 돈 시도의 것만 처음부터 적힌다."""
    w = Join([far(), far("pc-c")], [turn("pc-b"), turn("pc-c")], riders=1)
    w.polls = {"pc-b": [{"state": "failed", "end_reason": "oom"}]}
    rc, out = _go(w, repo)
    copy = _saved(1)
    assert rc == 0 and out.endswith(copy) and "pc-b" not in copy and out.count("line\n") == 2 and copy.count("line\n") == 1
    assert dict(w.files[:-1])["queued"] is None


@pytest.mark.parametrize("cut", ["half", "interrupt"])
def test_a_half_output_is_never_handed_over(repo, cut):
    w = Join([far()], [turn("pc-b")], riders=1)
    real = w.ssh

    def ssh(target, words, input=None, raw=False):
        if words[0] == "log" and cut == "half":
            return 255, b"", "끊김"
        if words[0] == "poll" and cut == "interrupt":
            raise SystemExit(69)
        return real(target, words, input=input, raw=raw)
    w.ssh = ssh
    if cut == "half":
        assert _go(w, repo)[0] == 0
    else:
        with pytest.raises(SystemExit):
            _go(w, repo)
    assert os.listdir(wdhome.path("pcrun-out")) == []


def test_an_output_cut_on_this_machine_is_not_handed_over(repo):
    w = Join([tower()], [turn("t")], riders=1)
    w.cut = True
    rc, out = _go(w, repo)
    assert rc == 0 and "job out" in out and os.listdir(wdhome.path("pcrun-out")) == []


def test_a_full_disk_does_not_stop_the_run(repo, monkeypatch):
    w = Join([tower()], [turn("t")], riders=1)
    real = open

    class Full(io.BytesIO):
        def write(self, _data):
            raise OSError(28, "No space left on device")
    monkeypatch.setattr(pcrun, "open", lambda p, *a, **k: Full() if str(p).endswith(".part") else real(p, *a, **k), raising=False)
    rc, out = _go(w, repo)
    assert rc == 0 and "job out" in out and _saved(1) is None


def test_old_copies_are_swept_when_a_new_one_is_made(repo):
    os.makedirs(wdhome.path("pcrun-out"))
    for rid, days in ((90, 4), (91, 2)):
        with open(pcrun.copy_path(rid), "w") as f:
            f.write("x")
        os.utime(pcrun.copy_path(rid), (time.time() - days * 86400,) * 2)
    _go(Join([tower()], [turn("t")], riders=1), repo)
    assert _saved(90) is None and _saved(91) == "x" and _saved(1)


def _leave(rid, text="앞 출력\nPC-RUN 끝 — lg rc=1 3.0분\n"):
    os.makedirs(wdhome.path("pcrun-out"), exist_ok=True)
    with open(pcrun.copy_path(rid), "w") as f:
        f.write(text)
    return text


@pytest.mark.parametrize("rc", [0, 1])
def test_a_tied_call_prints_the_fronts_output_and_ends_with_its_rc(repo, rc):
    text = _leave(5)
    w = Join([tower()], [ride()] * 30 + [ride(state="done", rc=rc)])
    got, out = _go(w, repo, deadline=100)                       # 매여 기다린 300초는 제 마감에서 빠진다
    assert got == rc and w.ran() == [] and w.t >= 300
    assert out.endswith(text + "PC-RUN 앞 호출(#5)의 결과를 받았다\n") and out.count("PC-RUN 앞 호출(#5)과 같은 시험이다") == 1
    assert w.forms("run-update")[-1] == {"id": "1", "state": "done", "rc": str(rc)} and not w.forms("run-fix")


def test_a_missing_output_sends_the_call_back_to_the_line(repo):
    w = Join([tower()], [ride(state="done", rc=0), turn("t")])
    rc, out = _go(w, repo)
    asks = w.forms("run-turn")
    assert rc == 0 and w.ran() == ["t"] and "결과를 받았다" not in out
    assert "unread" not in asks[0] and asks[1]["unread"] == "5"


def test_a_tied_call_that_is_let_go_runs_itself(repo):
    w = Join([tower()], [ride(), {"pc": "", "ahead": 0, "why": "t 가 비면 시작한다"}, turn("t")])
    rc, out = _go(w, repo)
    assert rc == 0 and w.ran() == ["t"] and "결과를 받았다" not in out


# ── 끝에서 끝까지 ── 진짜 `bin/pc-run` 둘이 진짜 콘솔에 묻는다. PC 는 `pc-a` 하나다.

class Procs:
    """`bin/pc-run` 을 띄우고 원장이 바라는 모습이 되기를 기다린다. 시험의 명령은 `go` 파일이 생길 때까지 돈다."""
    def __init__(self, w, tmp):
        self.w, self.count, self.go, self.ps = w, tmp / "count", tmp / "go", []
        _exe(w["repo"] / "bin" / "job", f"#!/bin/sh\necho x >> {self.count}\necho \"job $(cat {w['repo']}/note)\"\n"
             f"while [ ! -e {self.go} ]; do sleep 0.05; done\necho end\nexit 1\n")
        (w["repo"] / "note").write_text("one")

    def start(self, *args):
        p = subprocess.Popen([sys.executable, "-c", FAST_CLI, WD, CLI, "demo-test", *args], cwd=self.w["repo"], env=self.w["env"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.ps.append(p)
        return p

    def until(self, what, limit=60):
        end = time.time() + limit
        while time.time() < end:
            rows = _rows()
            if what(rows):
                return rows
            time.sleep(0.05)
        raise AssertionError(_rows())

    def ran(self):
        return len(self.count.read_text().split()) if self.count.exists() else 0


@pytest.fixture
def procs(world, tmp_path):
    c = tracker.connect()
    tracker.setting_set(c, "line.on", "1")
    c.close()
    p = Procs(world, tmp_path)
    yield p
    for x in p.ps:
        x.kill()
        x.stdout.close()
        x.wait()


def _behind_a_batch(p):
    """배치 하나가 PC 를 쥔 사이 같은 세션 시험 둘이 줄에 선다 → (배치, 앞, 뒤)."""
    batch = p.start("--priority", "batch")
    p.until(lambda rows: rows and rows[0]["state"] == "running" and p.ran() == 1)
    a = p.start()
    p.until(lambda rows: len(rows) == 2 and rows[1]["line"])
    b = p.start()
    p.until(lambda rows: len(rows) == 3 and rows[2]["line"])
    return batch, a, b


def test_two_same_calls_run_once_and_end_alike(procs):
    batch, a, b = _behind_a_batch(procs)
    (procs.w["repo"] / "note").write_text("two")            # 기다리는 사이 고친 코드 — 시작할 때의 것을 잰다
    procs.go.write_text("")
    outs = [p.communicate(timeout=100)[0] for p in (batch, a, b)]
    rows = _rows()
    assert [p.returncode for p in (batch, a, b)] == [1, 1, 1], "\n----\n".join(outs)
    assert procs.ran() == 2, "\n----\n".join(outs)
    head, mark, tail = outs[2].partition(f"PC-RUN 앞 호출(#{rows[1]['id']})의 결과를 받았다\n")
    assert mark and not tail and "job two\nend\n" in outs[1]
    shared = outs[1][outs[1].index("PC-RUN pc-a 에서 돈다"):]
    assert head.endswith(shared)
    assert [(r["pc"], r["state"], r["rc"], r["rides"]) for r in rows[1:]] == [("pc-a", "done", 1, 0), ("", "done", 1, rows[1]["id"])]


def test_the_tied_one_runs_itself_when_the_front_is_killed(procs):
    batch, a, b = _behind_a_batch(procs)
    batch.send_signal(signal.SIGTERM)
    rows = procs.until(lambda rows: rows[1]["state"] == "running" and rows[2]["rides"] == rows[1]["id"] and procs.ran() == 2)
    a.send_signal(signal.SIGTERM)
    assert a.wait(timeout=60) == 69
    procs.until(lambda rows: rows[2]["state"] == "running" and procs.ran() == 3)
    procs.go.write_text("")
    out = b.communicate(timeout=60)[0]
    assert b.returncode == 1 and "job one\nend\n" in out and "결과를 받았다" not in out
    done = _rows()[2]
    assert (done["pc"], done["state"], done["rides"], done["came"]) == ("pc-a", "done", 0, rows[2]["came"])


def test_local_hands_the_output_to_the_sink(monkeypatch):
    """`bin/pc-run` 의 `local` — 받는 이가 있으면 표준 출력을 그대로 넘기고, 명령이 끝나면 손자가 관을 쥐고 있어도 돌아온다."""
    from test_pcrun_e2e import _load_cli
    mod, got = _load_cli(), []
    start = time.time()
    rc = mod.local(["/bin/sh", "-c", "printf 'a\\000b'; sleep 8 & printf end; exit 3"], "/", dict(os.environ), low_prio=False, sink=got.append)
    assert rc == 3 and b"".join(got) == b"a\0bend" and time.time() - start < 6


def test_local_does_not_follow_a_grandchild_that_keeps_writing():
    """명령이 끝난 뒤에도 쉬지 않고 쓰는 손자가 있어도 돌아온다. 관이 잠깐이라도 비면 거기서, 끝내 안 비면 `TAIL_MAX` 에서 잘렸다고(`None`) 알리며 멈춘다."""
    from test_pcrun_e2e import _load_cli
    mod, got = _load_cli(), []
    start = time.time()
    rc = mod.local(["/bin/sh", "-c", "echo head; timeout 20 yes & exit 1"], "/", dict(os.environ), low_prio=False, sink=got.append)
    assert rc == 1 and time.time() - start < 10

    class Over:                                     # 끝난 명령, 늘 읽을 것이 있는 관
        stdout = open("/dev/zero", "rb")

        def poll(self):
            return 0
    got.clear()
    with Over.stdout:
        mod._pour(Over(), got.append)
    assert got[-1] is None and sum(map(len, got[:-1])) == mod.TAIL_MAX


def test_local_keeps_what_the_child_says_while_it_is_stopped():
    """끊기면 자식이 뒷정리하며 쓴 글까지 받은 뒤에 관을 닫는다 — 관을 먼저 닫으면 자식은 EPIPE 로 뒷정리를 못 마친다."""
    from test_pcrun_e2e import _load_cli
    mod, got = _load_cli(), []

    def sink(data):
        got.append(data)
        if len(got) == 1:
            raise SystemExit(69)
    code = ("import signal, sys, time\n"
            "def bye(*_):\n    print('x' * 200000); print('bye', flush=True); sys.exit(0)\n"
            "signal.signal(signal.SIGTERM, bye); print('up', flush=True)\nwhile True: time.sleep(0.05)\n")
    start = time.time()
    with pytest.raises(SystemExit):
        mod.local([sys.executable, "-c", code], "/", dict(os.environ), low_prio=False, sink=sink)
    assert b"".join(got).endswith(b"x\nbye\n") and time.time() - start < mod.STOP_GRACE_S
