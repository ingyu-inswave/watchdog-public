"""되살아난 옛 관제소가 물러난다(`ownerask`, 이슈 #20676 판 8)."""
import json
import os
import subprocess
import sys
import threading
import time

import pytest

import farjobs
import homefiles
import owner
import ownerask
import pclink
import tmpsweep

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_TELL = ownerask._tell


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    (tmp_path / "run").mkdir(mode=0o700)
    did = []
    monkeypatch.setattr(ownerask, "_stop", lambda names: did.append(("stop", names)))
    monkeypatch.setattr(ownerask, "_tell", lambda text: did.append(("tell", text)))
    monkeypatch.setattr(ownerask, "HOLD_SEC", 0.05)
    monkeypatch.setattr(ownerask, "HOLD_LONG_SEC", 0.05)
    home = type("Home", (), {"at": tmp_path, "did": did})()
    owner.write(True, 1, "tower")
    return home


def _want(home, *names):
    (home.at / "run" / ownerask.WANT).write_text(json.dumps([{"name": n, "target": n} for n in names]), encoding="utf-8")


def _answers(monkeypatch, verb=None, conf=None, named=None):
    """짝과 창구의 대역. 부른 것을 적는다."""
    calls = []

    def call(link, words, sec):
        calls.append((link.name, words[0]))
        got = verb if words[0] == "owner" else conf
        return got(link.name) if callable(got) else got or {"ok": False, "code": "bad-request", "reason": "모르는 동사: owner"}
    monkeypatch.setattr(ownerask, "_call", call)
    monkeypatch.setattr(pclink.Link, "_ask_name", lambda self: named() if callable(named) else named)
    return calls


STALE = {"ok": False, "code": "stale-gen", "reason": "이 PC 가 아는 번호는 2 이고 받은 번호는 1 다 — 옛 관제소다"}
OURS = owner.Owner(False, 0, "tower", "")


def test_no_workers_asks_nothing(home, monkeypatch):
    monkeypatch.setattr(ownerask, "at_boot", lambda: pytest.fail("작업자가 없는데 물었다"))
    before = sorted(os.listdir(home.at / "run"))
    owner.require("시험")
    assert sorted(os.listdir(home.at / "run")) == before


def test_the_new_console_itself_answers_and_the_old_one_steps_down(home, monkeypatch, capsys):
    """PC 가 둘뿐이면 물을 곳이 새 관제소 하나다."""
    _want(home, "lg")
    calls = _answers(monkeypatch, verb={"ok": True, "here": True, "gen": 2, "owner": "tower", "seen": 1})
    with pytest.raises(SystemExit) as e:
        owner.require("콘솔")
    assert e.value.code == 3 and owner.state()[:3] == (False, 2, "tower") and calls == [("lg", "owner")]
    assert [k for k, _ in home.did] == ["stop", "tell"]
    with pytest.raises(SystemExit):
        owner.require("배치")
    assert len(home.did) == 2 and len(calls) == 1


def test_a_worker_linked_to_the_new_console_is_enough_with_an_old_pcagent(home, monkeypatch):
    _want(home, "w1")
    _answers(monkeypatch, conf=STALE, named=OURS)
    ownerask.at_boot()
    assert owner.state()[:2] == (False, 2)


@pytest.mark.parametrize("verb,conf,named", [
    ({"ok": True, "here": True, "gen": 9, "owner": "other", "seen": 0}, None, None),            # 이름이 다른 관제소
    ({"ok": True, "here": True, "gen": 1, "owner": "tower", "seen": 0}, None, None),            # 번호가 같다
    ({"ok": True, "gen": "9", "owner": "tower"}, None, None),                                    # 꼴이 다른 답
    (None, STALE, owner.Owner(False, 5, "other", "")),                                           # 남의 작업자가 우리 번호를 거절한다
    (None, STALE, None),                                                                         # 이어진 다리가 없다 — 번호의 임자를 모른다
    (None, STALE, pclink.MUTE),
    (None, STALE, ()),
    (None, {"ok": False, "code": "stale-gen", "reason": "글이 바뀌었다"}, OURS),
    (None, {"ok": False, "code": "is-owner", "reason": "x"}, OURS),
    (None, {}, OURS),
])
def test_nothing_less_than_proof_demotes(home, monkeypatch, verb, conf, named):
    _want(home, "w1")
    calls = _answers(monkeypatch, verb=verb, conf=conf, named=named)
    owner.require("콘솔")
    assert owner.state().here and home.did == []
    n = len(calls)
    owner.require("배치")
    assert len(calls) == n, "부팅마다 한 번이다"


def test_a_foreign_link_that_lets_go_on_hearing_the_name_proves_nothing(home, monkeypatch):
    """이름을 못 들은 채 이은 남의 관제소가 작업자의 번호를 올려놓고 놓았다."""
    _want(home, "w1")
    said = iter([OURS, None])
    _answers(monkeypatch, conf=STALE, named=lambda: next(said))
    ownerask.at_boot()
    assert owner.state().here


def test_a_new_boot_asks_again(home, monkeypatch, tmp_path):
    _want(home, "w1")
    calls = _answers(monkeypatch, conf={})
    ownerask.at_boot()
    n = len(calls)
    (tmp_path / "boot").write_text("other\n")
    monkeypatch.setattr(ownerask, "BOOT_ID", str(tmp_path / "boot"))
    ownerask.at_boot()
    assert len(calls) == 2 * n


def test_a_silent_worker_does_not_hold_the_console(home, monkeypatch):
    _want(home, "w1", "w2")
    monkeypatch.setattr(ownerask, "ASK_SEC", 0.3)
    monkeypatch.setattr(ownerask, "look", lambda *a: time.sleep(5))
    at = time.monotonic()
    owner.require("콘솔")
    assert time.monotonic() - at < 2 and owner.state().here


def test_a_boot_that_heard_nobody_asks_again_later(home, monkeypatch):
    """부팅 순간에는 망이 아직 안 섰을 수 있다. 그때 못 들은 것을 「물었다」로 적으면 두 관제소가 함께 돈다."""
    _want(home, "lg")
    said = {}
    calls = []

    def call(_link, words, _sec):
        calls.append(words[0])
        return said if words[0] == "owner" else {}
    monkeypatch.setattr(ownerask, "_call", call)
    monkeypatch.setattr(pclink.Link, "_ask_name", lambda self: None)
    owner.require("콘솔")
    n = len(calls)
    owner.require("배치")
    assert owner.state().here and len(calls) == n, "바로는 다시 안 묻는다"
    said.update({"ok": True, "here": True, "gen": 2, "owner": "tower", "seen": 1})
    at = time.time() - ownerask.AGAIN_SEC - 1
    os.utime(home.at / "run" / ownerask.ASKED, (at, at))
    with pytest.raises(SystemExit) as e:
        owner.require("배치")
    assert e.value.code == 3 and not owner.state().here


def test_a_worker_that_stays_off_is_asked_less_and_less(home, monkeypatch):
    """꺼 둔 작업자가 있는 관제소에서 분마다 뜨는 프로그램이 5초씩 기다리지 않게."""
    _want(home, "w1")
    calls = _answers(monkeypatch)
    monkeypatch.setattr(ownerask, "_call", lambda link, words, sec: calls.append(words[0]) or {})
    path, gaps = home.at / "run" / ownerask.ASKED, []
    ownerask.at_boot()
    for _ in range(9):
        gap = ownerask.AGAIN_SEC
        while True:
            n, at = len(calls), time.time() - gap - 1
            os.utime(path, (at, at))
            ownerask.at_boot()
            if len(calls) > n:
                break
            gap *= 2
        gaps.append(gap)
    assert gaps[:4] == [60, 120, 240, 480] and gaps[-1] == gaps[-2] <= 2 * ownerask.AGAIN_MAX_SEC
    monkeypatch.setattr(ownerask, "BOOT_ID", str(home.at / "boot"))
    (home.at / "boot").write_text("other\n")
    ownerask.at_boot()
    assert json.loads(path.read_text())["misses"] == 1, "새 부팅은 처음부터 센다"


def test_what_could_not_be_stopped_is_told(home, monkeypatch):
    monkeypatch.setattr(ownerask, "_stop", lambda names: (1, "", "Failed to stop console.service"))
    assert ownerask.step_down(2, "lg")
    assert "못 멈춘 것이 있다" in home.did[-1][1] and "console.service" in home.did[-1][1]


def test_several_programs_at_boot_ask_once_and_all_hear(home, monkeypatch):
    _want(home, "w1")
    calls, ends = [], []

    def look(*a):
        calls.append(a)
        time.sleep(0.4)
        return 2
    monkeypatch.setattr(ownerask, "look", look)

    def enter():
        try:
            owner.require("시험")
            ends.append(0)
        except SystemExit as e:
            ends.append(e.code)
    ts = [threading.Thread(target=enter) for _ in range(5)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    assert ends == [3] * 5 and len(calls) == 1


def test_a_waiter_goes_on_when_the_asker_never_ends(home, monkeypatch):
    _want(home, "w1")
    monkeypatch.setattr(ownerask, "WAIT_SEC", 0.2)
    monkeypatch.setattr(ownerask, "look", lambda *a: pytest.fail("차례가 아닌데 물었다"))
    with ownerask._turn(0) as mine:
        assert mine
        ownerask.at_boot()
    assert owner.state().here


def test_units_are_exact_names_and_another_root_touches_only_its_own(home, monkeypatch):
    names = ownerask._units()
    assert names and all(n.startswith(("watchdog-link-", "watchdog-dbdoor-")) for n in names)       # 임시 뿌리는 벌 이름이 없다
    monkeypatch.setattr(ownerask.wdhome, "is_default", lambda: True)
    names = ownerask._units()
    assert "console.service" in names and names.index("batch.timer") < names.index("batch.service")
    assert not any("*" in n or "-api" in n for n in names)
    have = {f[:-3] for f in os.listdir(os.path.join(WD, "systemd")) if f.endswith(".in")}
    assert have == set(homefiles.UNITS), "핵심 유닛을 더했으면 homefiles.UNITS 에도"


def test_the_units_of_the_enabled_plugins_stop_too_but_not_the_ones_of_the_pc(home, monkeypatch, tmp_path):
    import config
    (tmp_path / "p").mkdir()
    (tmp_path / "p/homefiles.toml").write_text('[units]\n"a.timer" = "hub"\n"a.service" = "hub"\n"b.timer" = "pc"\n')
    monkeypatch.setattr(config, "enabled_plugin_dirs", lambda *a: {"p": str(tmp_path / "p")})
    monkeypatch.setattr(ownerask.wdhome, "is_default", lambda: True)
    names = ownerask._units()
    assert names.index("a.timer") < names.index("a.service") < names.index("console.service") and "b.timer" not in names
    (tmp_path / "p/homefiles.toml").write_text("[units")
    assert "console.service" in ownerask._units()


def test_the_own_unit_stops_last_after_the_alert(home, monkeypatch):
    mine = ownerask._units()[0]
    monkeypatch.setattr(ownerask, "_self_unit", lambda: mine)
    assert ownerask.step_down(2, "w1") and mine not in home.did[0][1]
    assert [k for k, _ in home.did] == ["stop", "tell", "stop"] and home.did[2][1] == [mine]


def test_the_alert_goes_out_without_the_db(home, monkeypatch):
    import notify
    import tracker
    monkeypatch.setattr(ownerask, "_tell", REAL_TELL)
    monkeypatch.setattr(ownerask, "_stop", lambda names: (_ for _ in ()).throw(OSError("x")))
    monkeypatch.setattr(tracker, "DB_PATH", str(home.at / "tracker.db"))
    got = []
    monkeypatch.setattr(notify, "emit_detail", lambda *a, **k: got.append((a, k)))
    assert ownerask.step_down(2, "w1")
    assert len(got) == 1 and "번호 2" in got[0][1]["body"] and not (home.at / "tracker.db").exists()


# ── 진짜 다리와 짝 ───────────────────────────────────────────────────────

def test_the_real_pcagent_refuses_an_old_number_and_writes_nothing_for_a_good_one(tmp_path):
    far, env = tmp_path / "far", {k: v for k, v in os.environ.items() if not k.startswith(("SSH_", "WATCHDOG_"))}
    (far / "run").mkdir(parents=True, mode=0o700)
    (far / "owner.json").write_text(json.dumps({"here": False, "gen": 0, "owner": "tower"}), encoding="utf-8")

    def ask():
        p = subprocess.run([sys.executable, os.path.join(WD, "pcagent.py")], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
                           env={**env, "HOME": str(tmp_path), "WATCHDOG_HOME": str(far), "SSH_ORIGINAL_COMMAND": "code-conf 1"})
        return json.loads(p.stdout)
    before = sorted(os.listdir(far))
    assert ask()["code"] == "bad-request" and sorted(os.listdir(far)) == before
    (far / "run" / "link-gen").write_text("2\n")
    said = ask()
    assert said["code"] == "stale-gen" and ownerask._KNOWN.search(said["reason"])[1] == "2"


def test_a_running_link_steps_down_on_stale_gen(home, monkeypatch):
    link = pclink.Link("w1", "w1")

    def once(bare=False):
        raise pclink._End("옛 관제소다", "stale-gen", refused=True)
    monkeypatch.setattr(link, "once", once)
    monkeypatch.setattr(ownerask, "look", lambda *a: 2)
    monkeypatch.setattr(pclink.time, "sleep", lambda s: pytest.fail("물러났는데 기다렸다"))
    assert link._keep() == owner.EXIT_NOT_OWNER and [k for k, _ in home.did] == ["stop", "tell"]


def test_stepping_down_also_disables_so_nothing_loops(monkeypatch):
    """콘솔 유닛은 `Restart=always` 다. 멈추라고 시키고 켜짐까지 풀어야 종료 코드 3 으로 되풀이하지 않는다."""
    monkeypatch.setattr(pclink, "_call", lambda argv, *a, **k: said.append(argv))
    said = []
    ownerask._stop(["console.service", "batch.timer"])
    assert said == [["systemctl", "--user", "disable", "console.service"], ["systemctl", "--user", "disable", "batch.timer"],
                    ["systemctl", "--user", "stop", "--no-block", "console.service", "batch.timer"]]


def test_every_entry_program_imports_owner_cheaply():
    code = "import sys, owner; print('ownerask' in sys.modules, 'pclink' in sys.modules)"
    p = subprocess.run([sys.executable, "-c", code], cwd=WD, capture_output=True, text=True, timeout=30)
    assert p.stdout.split() == ["False", "False"], p.stderr


# ── 옮겨 온 관제소 PC 의 첫 정리 ─────────────────────────────────────────

def test_the_first_sweep_lists_only_where_the_console_moved_in(home, monkeypatch):
    monkeypatch.setattr(farjobs, "_machine", lambda: "m1")
    monkeypatch.setattr(tmpsweep, "load_rule", lambda: None)
    applied = []

    def sweep(root, rule, *, apply=False, **k):
        applied.append(apply)
        return {"blocked": "", "removed": [], "left": 0, "failed": []}
    monkeypatch.setattr(tmpsweep, "sweep", sweep)
    monkeypatch.setattr(tmpsweep, "_told", lambda rec, applied=True: (True, "x"))
    assert "목록만" in tmpsweep.run_batch()[1] and applied == [False]
    tmpsweep.run_batch()
    assert applied == [False, True]
    os.unlink(home.at / "run" / "far-jobs" / f"{tmpsweep.JOB_KEY}.listed")
    os.unlink(home.at / "owner.json")
    tmpsweep.run_batch()
    assert applied == [False, True, True], "옮긴 적이 없으면 지금 그대로다"


def test_a_test_never_reaches_the_units_of_this_pc(monkeypatch, tmp_path):
    """뿌리를 임시로 돌려도 사용자 systemd 는 하나다. 자식 프로세스도 같다."""
    import wdhome
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    for argv in (["systemctl", "--user", "stop", "x.service"], ["systemctl", "--user", "disable", "x.service"]):
        with pytest.raises(wdhome.LiveStateInTest):
            wdhome.own_units_in_test(argv)
    assert wdhome.own_units_in_test(["systemctl", "--user", "is-active", "x"]) and wdhome.own_units_in_test(["ssh", "stop"])
    (tmp_path / "systemctl").write_text("#!/bin/sh\n")
    (tmp_path / "systemctl").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    assert wdhome.own_units_in_test(["systemctl", "--user", "stop", "x.service"])


@pytest.mark.parametrize("code", ["stale-gen", "is-owner", "unnamed"])
def test_a_running_link_steps_down_whatever_the_refusal_is_called(home, monkeypatch, code):
    """PC 가 둘뿐이면 새 관제소 자신이 `is-owner` 로 거절하고, 그 PC 의 창구가 살아 있으면 `unnamed` 에서 끝난다."""
    _answers(monkeypatch, verb={"ok": True, "here": True, "gen": 2, "owner": "tower", "seen": 1})
    link = pclink.Link("lg", "lg")
    monkeypatch.setattr(link, "_ahead", lambda: False)
    tries = []

    def once(_bare):
        tries.append(1)
        assert len(tries) < 5
        raise pclink._End("거절", code)
    monkeypatch.setattr(link, "once", once)
    assert link._keep() == owner.EXIT_NOT_OWNER and not owner.state().here and len(tries) == 1


def test_a_link_refused_by_another_console_stays_and_asks_once_a_minute(home, monkeypatch):
    calls = _answers(monkeypatch, verb={"ok": True, "here": True, "gen": 9, "owner": "other", "seen": 0})
    link, tries = pclink.Link("lg", "lg"), []
    monkeypatch.setattr(link, "_ahead", lambda: False)
    monkeypatch.setattr(pclink, "RETRY_MIN_SEC", 0)

    class Enough(Exception):
        pass

    def once(_bare):
        tries.append(1)
        if len(tries) == 4:
            raise Enough
        raise pclink._End("거절", "unnamed")
    monkeypatch.setattr(link, "once", once)
    monkeypatch.setattr(pclink.time, "sleep", lambda _s: None)
    with pytest.raises(Enough):
        link._keep()
    assert owner.state().here and calls.count(("lg", "owner")) == 1
