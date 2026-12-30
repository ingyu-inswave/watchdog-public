"""OpenCode 새 판 따라가기(`ar_follow`, 이슈 #20731 판 4) — 받기 명령은 대역 스크립트로, 알림은 모아서 잰다."""
import contextlib
import json
import os
import stat
import subprocess
import sys
import textwrap

import pytest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PLUGIN)

import ar_conf  # noqa: E402
import ar_follow  # noqa: E402
import ar_rest  # noqa: E402
import ar_set  # noqa: E402
import batch  # noqa: E402
import defaults  # noqa: E402
import tracker  # noqa: E402

DAY = 86400
SPAWN = ar_follow.spawn      # 고정 장치가 대역으로 갈기 전의 것
FAKE = textwrap.dedent("""\
    import json, os, signal, sys, time
    d = os.path.dirname(os.path.abspath(__file__))
    c = json.load(open(os.path.join(d, "ctl.json")))
    open(os.path.join(d, "calls"), "a").write(" ".join(sys.argv[1:]).removesuffix(" --probe-deadline 240") + "\\n")
    top = c["top"]
    if sys.argv[1] == "check":
        if c["check_rc"]:
            print("apirun-opencode: 못 닿았다 — 등록부", file=sys.stderr)
            raise SystemExit(c["check_rc"])
        print(c["latest"])
        raise SystemExit(0)
    if sys.argv[1] == "probe":
        raise SystemExit(c.get("probe", 0))
    ver = sys.argv[sys.argv.index("--version") + 1]
    if c.get("hang"):
        def stop(*a):
            open(os.path.join(d, "cleaned"), "w").write("1")
            raise SystemExit(143)
        signal.signal(signal.SIGTERM, stop)
        time.sleep(30)
    n = sum(1 for ln in open(os.path.join(d, "calls")) if ln.startswith("install"))
    rcs = c["install"]
    rc = rcs[min(n, len(rcs)) - 1]
    if rc == 0:
        os.makedirs(os.path.join(top, ver), exist_ok=True)
        open(os.path.join(top, ver, "opencode"), "w").write("x")
        tmp = os.path.join(top, ".t")
        os.symlink(ver, tmp)
        os.replace(tmp, os.path.join(top, "current"))
    elif rc == 3:
        print("통과  서버가 뜬다")
        print("실패  글을 보내면 답이 온다 — 답이 없다")
        print("점검 2개, 실패 1개")
    else:
        print("apirun-opencode: 받다가 끊겼다 — 시험", file=sys.stderr)
    raise SystemExit(rc)
""")


class Box:
    def __init__(self, tmp_path):
        self.dir = tmp_path / "fake"
        self.dir.mkdir()
        self.top = tmp_path / "wd" / "apirun" / "opencode"
        self.ctl = {"top": str(self.top), "check_rc": 0, "latest": "1.0.0", "install": [0]}
        self.now = 1_800_000_000.0
        self.told, self.spawned = [], []
        (self.dir / "fake.py").write_text(FAKE, encoding="utf-8")
        self.save()

    def save(self, **kw):
        self.ctl.update(kw)
        (self.dir / "ctl.json").write_text(json.dumps(self.ctl), encoding="utf-8")

    def have(self, *vers, current=None):
        for v in vers:
            (self.top / v).mkdir(parents=True, exist_ok=True)
            (self.top / v / "opencode").write_text("x")
        if current:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(self.top / "current")
            os.symlink(current, self.top / "current")

    def calls(self):
        p = self.dir / "calls"
        return p.read_text().splitlines() if p.exists() else []

    def round(self, latest=None, **kw):
        """배치 한 회차 — 확인하고, 새 판이 있으면 그 자리에서 마저 돈다. 이력에 남은 마지막 줄의 (성공, 글) 을 준다."""
        if latest:
            kw["latest"] = latest
        self.save(**kw)
        n = len(self.spawned)
        ok, detail = ar_follow.run()
        if len(self.spawned) > n:
            ar_follow.follow(self.spawned[-1])
            r = runs()[0]
            return bool(r["ok"]), r["detail"]
        return ok, detail


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    b = Box(tmp_path)
    monkeypatch.setattr(ar_set, "_LAST", {})
    monkeypatch.setattr(ar_follow, "INSTALLER", str(b.dir / "fake.py"))
    monkeypatch.setattr(ar_follow, "_now", lambda: b.now)
    monkeypatch.setattr(ar_follow, "spawn", lambda ver: b.spawned.append(ver) or (True, f"새 판 {ver} 받기 시작"))
    monkeypatch.setattr(ar_rest, "tell", lambda title, body, gist, dedup, path: b.told.append((title, body, dedup)) or True)
    with contextlib.closing(tracker.connect()) as conn:
        tracker.batch_job_create(conn, ar_follow.KEY, ar_follow.KEY, ar_follow.NAME)
    return b


def runs():
    """이 잡의 이력, 새 것부터."""
    with contextlib.closing(tracker.connect()) as conn:
        job = tracker.batch_job_by_key(conn, ar_follow.KEY)
        return tracker.batch_runs(conn, job_id=job["id"])


def issues():
    with contextlib.closing(tracker.connect()) as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM issue ORDER BY id")]


def logs(iid):
    with contextlib.closing(tracker.connect()) as conn:
        return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith(ar_follow.LOG_HEAD)]


def current(b):
    return os.readlink(b.top / "current")


# ---- 새 판이 없을 때

def test_nothing_is_done_before_the_first_install(box):
    ok, detail = ar_follow.run()
    assert ok and "손으로" in detail and box.calls() == [] and box.spawned == []


@pytest.mark.parametrize("latest", ["1.2.0", "1.1.9", "1.2.0-next.4"])
def test_same_or_older_latest_is_left_alone(box, latest):
    box.have("1.2.0", current="1.2.0")
    ok, detail = box.round(latest)
    assert ok and "가장 새 판" in detail and box.calls() == ["check"] and box.spawned == [] and current(box) == "1.2.0"


@pytest.mark.parametrize("older, newer", [("1.2.0", "1.10.0"), ("1.2.0-rc.1", "1.2.0"), ("1.2.0-next.9", "1.2.0-next.10"),
                                          ("0.0.0-next-15", "0.0.0-next-16"), ("1.9.9", "2.0.0-beta")])
def test_version_order(older, newer):
    assert ar_follow.newer(newer, older) and not ar_follow.newer(older, newer) and not ar_follow.newer(older, older)


# ---- 초록

def test_green_switches_and_drops_old_versions_only(box):
    box.have("0.8.0", "0.9.0", "1.0.0", current="1.0.0")
    (box.top / "notes").mkdir()
    ok, detail = box.round("1.1.0")
    assert ok and "1.1.0" in detail and current(box) == "1.1.0"
    assert box.calls() == ["check", "install --version 1.1.0"]
    have = {n for n in os.listdir(box.top) if (box.top / n).is_dir() and not (box.top / n).is_symlink()}
    assert have == {"1.0.0", "1.1.0", "notes"}
    assert issues() == [] and box.told == []


def test_a_version_still_running_is_kept(box):
    box.have("0.9.0", "1.0.0", current="1.0.0")
    held = box.top / "0.9.0" / "opencode"
    p = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()", str(held)], stdin=subprocess.PIPE)
    try:
        box.round("1.1.0")
        assert held.exists()
    finally:
        p.communicate()


def test_prune_waits_while_another_install_holds_the_lock(box):
    box.have("0.9.0", "1.0.0", current="1.0.0")
    with ar_follow.locked(".lock") as got:
        assert got
        ar_follow.prune("1.0.0")
    assert (box.top / "0.9.0").is_dir()


# ---- 빨강

def test_red_keeps_current_and_opens_one_issue(box):
    box.have("1.0.0", current="1.0.0")
    ok, detail = box.round("1.1.0", install=[3])
    assert not ok and "1.1.0" in detail and current(box) == "1.0.0"
    assert box.calls() == ["check", "install --version 1.1.0", "install --version 1.1.0", "probe"]     # 한 번 더 해 보고, 쓰던 판과 견준다
    (i,) = issues()
    assert f"#{i['id']}" in detail and "1.1.0" in i["title"] and ar_follow.TAG in i["tags"].split(",")
    assert i["owner"] == "me" and i["state"] == "open" and i["src_kind"] == "batch"
    for word in ("1.0.0", "실패  글을 보내면 답이 온다", "plugins/apirun/", "install --version 1.1.0"):
        assert word in i["body"]
    assert "통과  서버가 뜬다" not in i["body"]
    box.round("1.1.0")
    assert len(issues()) == 1 and logs(i["id"]) == []


def test_no_issue_when_the_version_in_use_fails_too(box):
    """상자가 안 뜨는 PC 에서는 어느 판이나 진다 — 새 판 탓으로 적지 않고, 이레를 넘기면 한 번 알린다."""
    box.have("1.0.0", current="1.0.0")
    ok, detail = box.round("1.1.0", install=[3], probe=3)
    assert not ok and "1.0.0 도 진다" in detail and issues() == [] and current(box) == "1.0.0" and box.told == []
    box.now += 8 * DAY
    box.round()
    assert len(box.told) == 1
    box.round(probe=0)                                          # 쓰던 판이 다시 통과하면 그때는 새 판 탓이다
    assert len(issues()) == 1


def test_a_closed_issue_is_not_reopened_for_the_same_version(box):
    box.have("1.0.0", current="1.0.0")
    box.round("1.1.0", install=[3])
    with contextlib.closing(tracker.connect()) as conn:
        assert tracker.update(conn, issues()[0]["id"], state="done")
    ok, detail = box.round("1.1.0")
    assert not ok and len(issues()) == 1
    box.round("1.2.0")                                          # 닫은 뒤의 더 새 판은 새 이슈다
    assert len(issues()) == 2


def test_a_newer_red_version_adds_one_line_to_the_open_issue(box):
    box.have("1.0.0", current="1.0.0")
    box.round("1.1.0", install=[3])
    box.round("1.2.0")
    box.round("1.2.0")
    (i,) = issues()
    assert len(logs(i["id"])) == 1 and "1.2.0" in logs(i["id"])[0]
    with contextlib.closing(tracker.connect()) as conn:
        tracker.update(conn, i["id"], state="done")
    box.round("1.2.0")                                          # 줄로 알린 판도 다시 열지 않는다
    assert len(issues()) == 1


def test_green_later_says_so_and_does_not_close(box):
    box.have("1.0.0", current="1.0.0")
    box.round("1.1.0", install=[3])
    ok, _ = box.round("1.2.0", install=[3, 3, 0])
    (i,) = issues()
    assert ok and current(box) == "1.2.0" and i["state"] == "open"
    assert len(logs(i["id"])) == 1 and "1.2.0" in logs(i["id"])[0] and "통과" in logs(i["id"])[0]


def test_passing_on_the_second_try_opens_nothing(box):
    box.have("1.0.0", current="1.0.0")
    ok, _ = box.round("1.1.0", install=[3, 0])
    assert ok and current(box) == "1.1.0" and issues() == []


@pytest.mark.parametrize("rcs", [[1], [3, 1]])
def test_a_failed_download_is_not_an_issue(box, rcs):
    box.have("1.0.0", current="1.0.0")
    ok, detail = box.round("1.1.0", install=rcs)
    assert not ok and "받다가 끊겼다" in detail and issues() == [] and len(box.calls()) == 1 + len(rcs)


@pytest.mark.parametrize("text", ["", "{", "[1]", '{"newer": "x", "unasked": [], "reported": 3}'])
def test_a_broken_state_file_neither_crashes_nor_repeats(box, text):
    box.have("1.0.0", current="1.0.0")
    box.round("1.1.0", install=[3])
    (box.top / ar_follow.STATE).write_text(text)
    ok, _ = box.round("1.1.0")
    assert not ok and len(issues()) == 1
    box.round(check_rc=1)
    assert stat.S_IMODE(os.stat(box.top / ar_follow.STATE).st_mode) == 0o600


def test_a_deleted_issue_is_not_opened_again(box):
    box.have("1.0.0", current="1.0.0")
    box.round("1.1.0", install=[3])
    with contextlib.closing(tracker.connect()) as conn:
        conn.execute("DELETE FROM issue")
        conn.commit()
    box.round("1.1.0")
    assert issues() == []


# ---- 너무 벌어지면

def test_one_alert_per_behind_streak(box):
    box.have("1.0.0", current="1.0.0")
    box.round("1.1.0", install=[1])
    box.now += 7 * DAY
    box.round()
    assert box.told == []                                       # 이레는 아직이다
    box.now += 100
    box.round()
    box.now += DAY
    box.round("1.2.0")
    assert len(box.told) == 1 and "1.0.0" in box.told[0][1] and "1.2.0" not in box.told[0][1]
    box.round(install=[0])                                      # 따라잡으면 다시 센다
    box.round("1.3.0", install=[1])
    box.now += 8 * DAY
    box.round()
    assert len(box.told) == 2 and box.told[0][2] != box.told[1][2]


def test_catching_up_by_hand_resets_the_streak(box):
    box.have("1.0.0", current="1.0.0")
    box.round("1.1.0", install=[1])
    box.now += 5 * DAY
    box.have("1.1.0", current="1.1.0")
    box.round()
    box.round("1.2.0")
    box.now += 5 * DAY
    box.round()
    assert box.told == []


def test_the_days_are_a_setting(box, monkeypatch):
    assert ar_set.factory()["api.follow_days"] == 7
    box.have("1.0.0", current="1.0.0")
    monkeypatch.setattr(ar_set, "values", lambda more=None: {**ar_set.factory(), "api.follow_days": 1})
    box.round("1.1.0", install=[1])
    box.now += DAY + 1
    box.round()
    assert len(box.told) == 1


def test_an_unreachable_registry_is_told_once_after_the_days(box):
    box.have("1.0.0", current="1.0.0")
    ok, detail = box.round(check_rc=1)
    assert not ok and "못 닿았다" in detail and box.spawned == []
    box.now += 8 * DAY
    box.round()
    box.round()
    assert len(box.told) == 1 and "못 닿았다" in box.told[0][1] and issues() == []
    box.round(check_rc=0)
    box.round(check_rc=1)
    box.now += 6 * DAY
    box.round()
    assert len(box.told) == 1


def test_an_alert_that_did_not_go_out_is_tried_again(box, monkeypatch):
    box.have("1.0.0", current="1.0.0")
    monkeypatch.setattr(ar_rest, "tell", lambda *a, **kw: False)
    box.round(check_rc=1)
    box.now += 8 * DAY
    box.round()
    monkeypatch.setattr(ar_rest, "tell", lambda title, body, gist, **kw: box.told.append(title) or True)
    box.round()
    assert len(box.told) == 1


# ---- 시간과 띄우기

def test_a_stuck_install_is_asked_to_stop(box, monkeypatch):
    box.have("1.0.0", current="1.0.0")
    monkeypatch.setattr(ar_follow, "INSTALL_SEC", 1)
    ok, detail = box.round("1.1.0", hang=True)
    assert not ok and "끊었다" in detail and (box.dir / "cleaned").exists() and issues() == []


def test_the_round_runs_in_its_own_unit(box, monkeypatch):
    import claude_run
    seen = []

    def fake_run(argv, **kw):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, "inactive\n" if "is-active" in argv else "", "")
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: True)
    monkeypatch.setattr(ar_follow.subprocess, "run", fake_run)
    ok, detail = SPAWN("1.1.0")
    argv = seen[-1]
    assert ok and "1.1.0" in detail and argv[:2] == ["systemd-run", "--user"] and f"--unit={ar_follow.UNIT}" in argv
    assert argv[-3:] == [os.path.join(PLUGIN, "ar_follow.py"), "follow", "1.1.0"]
    assert any(a.startswith("--setenv=WATCHDOG_HOME=") for a in argv)
    limit = next(int(a.rsplit("=", 1)[1]) for a in argv if a.startswith("--property=RuntimeMaxSec="))
    assert limit > 2 * (ar_follow.INSTALL_SEC + ar_follow.STOP_SEC)


def test_without_systemd_it_is_detached(box, monkeypatch):
    import claude_run
    import merge_queue
    got = []
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: False)
    monkeypatch.setattr(merge_queue, "_spawn_detached", lambda wd, argv, **kw: got.append(argv) or True)
    ok, _ = SPAWN("1.1.0")
    assert ok and got[0][-2:] == ["follow", "1.1.0"]


def test_the_child_runs_as_a_script(box, monkeypatch):
    """떼어 띄운 것은 `python3 ar_follow.py follow <판>` 이다 — 모듈 길이 그 꼴로도 선다. 이미 쓰는 판이라 받지 않는다."""
    box.have("1.1.0", current="1.1.0")
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", tracker.DB_PATH)
    p = subprocess.run([sys.executable, os.path.join(PLUGIN, "ar_follow.py"), "follow", "1.1.0"], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert "가장 새 판" in runs()[0]["detail"]


# ---- 배치 화면

def test_the_job_is_seeded_nightly_and_runs_by_hand(box, monkeypatch):
    import plugin
    import plugin_registry
    reg = plugin_registry.Reg("apirun")
    plugin.register(reg)
    (key, item, fns), = [b for b in reg.batches if b[0] == ar_follow.KEY]
    assert item["action"] == "command" and item["where"] == "console" and item["seed"] == [("*", "04:20")]
    monkeypatch.setitem(batch.CATALOG, key, item)
    monkeypatch.setitem(batch.RUNNERS, item["run"], fns["run"])
    box.have("1.0.0", current="1.0.0")
    with contextlib.closing(tracker.connect()) as conn:
        jid = tracker.batch_job_by_key(conn, key)["id"]
    ok, detail = batch.run_one(jid)
    assert ok and "가장 새 판" in detail and "가장 새 판" in runs()[0]["detail"]
