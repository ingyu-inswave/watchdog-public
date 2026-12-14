"""timers.py — 허용 목록·파서·판정·캐시·끈 기록(이슈 #20223 판 2 Task 1). 순수 함수와 가짜 run 만 쓴다."""
import importlib.util
import json
import os
import pathlib
import sys
import time

import pytest

import config
import plugin_registry
import timers

SHOW_TWO_TIMERS = """\
Id=a.timer
LoadState=loaded
Description=타이머 A
ActiveState=active
UnitFileState=enabled
TimersMonotonic={ OnUnitActiveUSec=5min ; next_elapse=5min }
TimersMonotonic={ OnBootUSec=3min ; next_elapse=3min }

Id=a.service
LoadState=loaded
ActiveState=inactive
Result=success
ExecMainStatus=0
ExecMainExitTimestamp=Mon 2026-12-14 21:08:18 KST

Id=ghost.timer
LoadState=not-found
ActiveState=inactive
UnitFileState=

Id=ghost.service
LoadState=not-found
ActiveState=inactive
Result=success
ExecMainStatus=0
"""


def _blk(**kw):
    return {k: [v] for k, v in kw.items()}


def _snap(t="enabled", ta="active", sa="inactive", result="success", status="0", ts="Mon 2026-12-14 21:08:18 KST"):
    timer = _blk(LoadState="loaded", ActiveState=ta, UnitFileState=t)
    service = _blk(LoadState="loaded", ActiveState=sa, Result=result, ExecMainStatus=status, ExecMainExitTimestamp=ts)
    return {"timer": timer, "service": service}


# ── 허용 목록 ────────────────────────────────────────────────────────────

def test_core_timers_are_six_with_four_engines():
    assert [u for u, _n, _k in timers.CORE_TIMERS] == [
        "watchdog", "merge-worker", "batch", "talk-index", "issue-remind", "backup-state"]
    assert timers.ENGINE == {"watchdog", "merge-worker", "batch", "talk-index"}


def test_allowlist_has_core_with_no_owner_and_toggleable_only_for_user():
    al = timers.allowlist()
    assert al["watchdog"] == {"unit": "watchdog", "name": "관제소 점검", "kind": "engine", "owner": None, "plugin": None,
                              "note": ""}
    assert "다시 챙길 날" in al["issue-remind"]["note"]      # 끄기 확인 글 한 줄(T14)
    assert timers.toggleable("issue-remind") and timers.toggleable("backup-state")
    assert not timers.toggleable("watchdog") and not timers.toggleable("nope")


def test_allowlist_adds_plugin_rows_and_system_is_not_toggleable(monkeypatch):
    monkeypatch.setattr(plugin_registry, "TIMERS", [("pp", "pp-sync", "동기", "user", "pp"),
                                                    ("pp", "pp-self", "자체", "system", None)])
    al = timers.allowlist()
    assert al["pp-sync"]["plugin"] == "pp" and al["pp-sync"]["owner"] == "pp"
    assert timers.toggleable("pp-sync") and not timers.toggleable("pp-self")


def test_allowlist_rejects_plugin_clash_with_core_and_between_plugins(monkeypatch):
    monkeypatch.setattr(plugin_registry, "TIMERS", [("pp", "batch", "x", "user", None)])
    with pytest.raises(ValueError):
        timers.allowlist()
    monkeypatch.setattr(plugin_registry, "TIMERS", [("a", "zz", "x", "user", None), ("b", "zz", "y", "user", None)])
    with pytest.raises(ValueError):
        timers.allowlist()


@pytest.mark.parametrize("unit,name,kind,owner", [
    ("Bad", "이름", "user", None), ("a.timer", "이름", "user", None), ("1a", "이름", "user", None),
    ("ok", "  ", "user", None), ("ok", "이름", "weird", None),
    ("ok", "이름", "engine", None),          # 플러그인은 engine 을 못 쓴다
    ("ok", "이름", "user", "Bad_Owner"),
])
def test_check_entry_rejects_bad_shapes(unit, name, kind, owner):
    with pytest.raises(ValueError):
        timers.check_entry(unit, name, kind, owner)


def test_check_entry_accepts_good_shapes():
    timers.check_entry("pp-sync", "동기", "user", None)
    timers.check_entry("pp-sync", "동기", "system", "pp-1")


# ── 등록 자리(reg.timer) ─────────────────────────────────────────────────

def test_reg_timer_validates_and_rejects_duplicates():
    reg = plugin_registry.Reg("pp")
    reg.timer("pp-sync", "동기", owner="pp")
    reg.timer("pp-self", "자체", kind="system")
    with pytest.raises(ValueError):
        reg.timer("pp-sync", "또", kind="user")
    with pytest.raises(ValueError):
        reg.timer("pp-bad", "x", kind="engine")
    with pytest.raises(ValueError):
        reg.timer("Bad", "x")
    assert reg.timers == [("pp-sync", "동기", "user", "pp"), ("pp-self", "자체", "system", None)]


def test_timers_check_rejects_core_and_taken_units():
    with pytest.raises(ValueError):
        plugin_registry._timers_check([("batch", "x", "user", None)], [])
    with pytest.raises(ValueError):
        plugin_registry._timers_check([("zz", "x", "user", None)], [("other", "zz", "y", "user", None)])
    plugin_registry._timers_check([("zz", "x", "user", None)], [])


def test_timers_is_a_headless_kind():
    assert "timers" in plugin_registry.HEADLESS_KINDS


# ── parse_show · parse_list_timers ───────────────────────────────────────

def test_parse_show_splits_blocks_and_collects_repeated_keys():
    got = timers.parse_show(SHOW_TWO_TIMERS)
    assert set(got) == {"a.timer", "a.service", "ghost.timer", "ghost.service"}
    assert got["a.timer"]["TimersMonotonic"] == ["{ OnUnitActiveUSec=5min ; next_elapse=5min }",
                                                  "{ OnBootUSec=3min ; next_elapse=3min }"]
    assert got["a.service"]["ExecMainStatus"] == ["0"]
    assert got["ghost.timer"]["LoadState"] == ["not-found"] and got["ghost.timer"]["UnitFileState"] == [""]


def test_parse_show_ignores_garbage_and_blocks_without_id():
    assert timers.parse_show("") == {} and timers.parse_show(None) == {}
    assert timers.parse_show("no equals here\n\nActiveState=active\n") == {}


def test_parse_list_timers_converts_usec_and_zero_is_none():
    text = json.dumps([
        {"next": 1797250380071343, "left": 1, "last": 1797250320069853, "passed": 2,
         "unit": "esq-latest-reconcile.timer", "activates": "esq-latest-reconcile.service"},
        {"next": 0, "last": 0, "unit": "never.timer", "activates": "never.service"},
        {"unit": "bare.timer"},
        {"next": 5, "unit": "not-a-timer.service"},
    ])
    got = timers.parse_list_timers(text)
    assert got["esq-latest-reconcile"] == {"next": 1797250380, "last": 1797250320}
    assert got["never"] == {"next": None, "last": None}
    assert got["bare"] == {"next": None, "last": None}
    assert "not-a-timer" not in got and "not-a-timer.service" not in got


def test_parse_list_timers_bad_input_is_empty():
    assert timers.parse_list_timers("") == {} and timers.parse_list_timers("not json") == {}
    assert timers.parse_list_timers('{"a": 1}') == {}


# ── schedule_text ────────────────────────────────────────────────────────

@pytest.mark.parametrize("lines,want", [
    (["{ OnCalendar=*-*-* 04:00:00 ; next_elapse=Tue 2026-12-15 04:00:00 KST }"], "매일 04:00"),
    (["OnCalendar=*-*-* 04:00:00"], "매일 04:00"),
    (["{ OnCalendar=Thu *-*-* 08:20:00 ; next_elapse=x }"], "목 08:20"),
    (["{ OnCalendar=*-*-* *:00/10:00 ; next_elapse=x }"], "10분마다"),
    (["{ OnUnitActiveUSec=5min ; next_elapse=5min }", "{ OnBootUSec=3min ; next_elapse=3min }"], "5분마다"),
    (["{ OnUnitActiveUSec=1h ; next_elapse=1h }"], "1시간마다"),
    (["{ OnBootUSec=3min ; next_elapse=3min }"], ""),
    (["{ OnCalendar=Mon..Fri *-*-* 09:00:00 ; next_elapse=x }"], "Mon..Fri *-*-* 09:00:00"),
    (["{ OnCalendar=*-*-* 04:00:30 ; next_elapse=x }"], "매일 04:00:30"),
    ([], ""),
])
def test_schedule_text(lines, want):
    assert timers.schedule_text(lines) == want


# ── judge ────────────────────────────────────────────────────────────────

def test_judge_on_ok():
    assert timers.judge(_snap()) == {"kind": "on", "last": "ok", "why": ""}


def test_judge_esq_real_agent_shape_failed_exit_code_is_fail():
    j = timers.judge(_snap(sa="failed", result="exit-code", status="1"))
    assert j["kind"] == "fail" and j["last"] == "fail" and "exit-code" in j["why"]


def test_judge_nonzero_status_alone_or_bad_result_alone_is_fail():
    assert timers.judge(_snap(result="success", status="1"))["kind"] == "fail"
    assert timers.judge(_snap(result="timeout", status="0"))["kind"] == "fail"


def test_judge_off_keeps_last_failure_visible():
    j = timers.judge(_snap(t="disabled", ta="inactive", sa="failed", result="exit-code", status="1"))
    assert j["kind"] == "off" and j["last"] == "fail"
    assert timers.judge(_snap(t="enabled", ta="inactive"))["kind"] == "off"
    assert timers.judge(_snap(t="disabled", ta="inactive"))["last"] == "ok"


def test_judge_running_beats_failure_history():
    for state in ("active", "activating", "deactivating", "reloading"):
        assert timers.judge(_snap(sa=state))["kind"] == "running"


def test_judge_never_ran_is_none():
    assert timers.judge(_snap(ts=""))["last"] == "none"


def test_judge_missing_when_timer_not_found():
    snap = {"timer": _blk(LoadState="not-found", ActiveState="inactive", UnitFileState=""),
            "service": _blk(LoadState="not-found", ActiveState="inactive", Result="success", ExecMainStatus="0")}
    assert timers.judge(snap)["kind"] == "missing"


def test_judge_half_values_are_unknown_not_green():
    assert timers.judge({"timer": {}, "service": {}})["kind"] == "unknown"
    assert timers.judge({})["kind"] == "unknown"
    s = _snap()
    del s["timer"]["UnitFileState"]
    assert timers.judge(s)["kind"] == "unknown"
    s = _snap()
    del s["service"]["ActiveState"]
    assert timers.judge(s)["kind"] == "unknown"


# ── read_off · read_cache ────────────────────────────────────────────────

def test_read_off_ignores_engines_garbage_and_broken_file(tmp_path):
    p = tmp_path / "off.json"
    assert timers.read_off(str(p)) == set()
    p.write_text(json.dumps({"off": ["backup-state", "watchdog", "Bad Name", 5]}), encoding="utf-8")
    assert timers.read_off(str(p)) == {"backup-state"}
    p.write_text("{broken", encoding="utf-8")
    assert timers.read_off(str(p)) == set()
    p.write_text(json.dumps(["backup-state"]), encoding="utf-8")
    assert timers.read_off(str(p)) == set()


def test_read_cache_missing_or_broken_is_empty(tmp_path):
    p = tmp_path / "c.json"
    assert timers.read_cache(str(p)) == {"at": None, "units": {}}
    p.write_text("[]", encoding="utf-8")
    assert timers.read_cache(str(p)) == {"at": None, "units": {}}
    p.write_text("nope", encoding="utf-8")
    assert timers.read_cache(str(p)) == {"at": None, "units": {}}


# ── snapshot_all · refresh · act (가짜 run) ──────────────────────────────

class FakeSystemctl:
    """systemctl 대역 — show·list-timers 에 답하고 나머지는 argv 만 적는다. 실제 systemctl 은 안 부른다."""

    def __init__(self, units, rc=0, err=""):
        self.units = units          # {유닛: dict(t=UnitFileState, ta=ActiveState, sa=, result=, status=, ts=)}
        self.calls = []
        self.rc, self.err = rc, err

    def __call__(self, argv, timeout):
        self.calls.append(list(argv))
        if "show" in argv:
            blocks = []
            for a in argv:
                if not a.startswith("-") and a not in ("systemctl", "show"):
                    u, _, kind = a.rpartition(".")
                    d = self.units.get(u)
                    if d is None:
                        blocks.append(f"Id={a}\nLoadState=not-found\nActiveState=inactive\nUnitFileState=\n")
                    elif kind == "timer":
                        blocks.append(f"Id={a}\nLoadState=loaded\nDescription=설명 {u}\nActiveState={d['ta']}\n"
                                      f"UnitFileState={d['t']}\nTimersCalendar={{ OnCalendar=*-*-* 04:00:00 ; next_elapse=x }}\n")
                    else:
                        blocks.append(f"Id={a}\nLoadState=loaded\nActiveState={d['sa']}\nResult={d['result']}\n"
                                      f"ExecMainStatus={d['status']}\nExecMainExitTimestamp={d['ts']}\n")
            return 0, "\n".join(blocks), ""
        if "list-timers" in argv:
            rows = [{"next": 1797250380071343, "last": 1797250320069853, "unit": f"{u}.timer", "activates": f"{u}.service"}
                    for u in self.units]
            return 0, json.dumps(rows), ""
        return self.rc, "", self.err


def _ok(**kw):
    d = {"t": "enabled", "ta": "active", "sa": "inactive", "result": "success", "status": "0",
         "ts": "Mon 2026-12-14 21:08:18 KST"}
    d.update(kw)
    return d


def test_snapshot_all_asks_once_for_all_units_and_keys_blocks():
    fake = FakeSystemctl({"a": _ok()})
    got = timers.snapshot_all(["a", "b"], run=fake)
    shows = [c for c in fake.calls if "show" in c]
    assert len(shows) == 1 and shows[0][:3] == ["systemctl", "--user", "show"]
    assert {"a.timer", "a.service", "b.timer", "b.service"} <= set(shows[0])
    assert timers.judge(got["a"])["kind"] == "on" and timers.judge(got["b"])["kind"] == "missing"


def test_snapshot_all_system_scope_has_no_user_flag_and_failure_is_unknown():
    fake = FakeSystemctl({})
    timers.snapshot_all(["s"], system=True, run=fake)
    assert "--user" not in fake.calls[0]
    got = timers.snapshot_all(["a"], run=lambda argv, timeout: (None, "", "시간 초과"))
    assert timers.judge(got["a"])["kind"] == "unknown"
    assert timers.snapshot_all([], run=fake) == {}


def _two_core_fake(**extra):
    units = {u: _ok() for u, _n, _k in timers.CORE_TIMERS}
    units.update(extra)
    return FakeSystemctl(units)


def test_refresh_writes_cache_atomically_with_judged_cells(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin_registry, "TIMERS", [("pp", "pp-self", "자체", "system", None),
                                                    ("pp", "pp-job", "잡", "user", "pp")])
    fake = _two_core_fake(**{"pp-job": _ok(sa="failed", result="exit-code", status="1")})
    fake.units["pp-self"] = _ok()
    cache = timers.refresh(path=str(tmp_path / "c.json"), off_path=str(tmp_path / "o.json"), run=fake, now=1000.5)
    assert cache["at"] == 1000.5
    assert timers.read_cache(str(tmp_path / "c.json")) == cache
    cells = cache["units"]
    assert set(cells) == {"watchdog", "merge-worker", "batch", "talk-index", "issue-remind", "backup-state",
                          "pp-self", "pp-job"}
    assert cells["pp-job"]["state"] == "fail" and cells["pp-job"]["last"] == "fail" and cells["pp-job"]["owner"] == "pp"
    assert cells["issue-remind"]["state"] == "on" and cells["issue-remind"]["schedule"] == "매일 04:00"
    assert cells["issue-remind"]["next"] == 1797250380 and cells["issue-remind"]["last_at"] == 1797250320
    assert cells["watchdog"]["kind"] == "engine" and cells["issue-remind"]["name"] == "이슈 알림"
    # 시스템 범위는 --user 없이 따로 묻는다
    sys_shows = [c for c in fake.calls if "show" in c and "--user" not in c]
    assert len(sys_shows) == 1 and "pp-self.timer" in sys_shows[0]
    assert not [f for f in os.listdir(tmp_path) if f.endswith(".tmp")]


def test_refresh_leaves_off_record_alone_even_when_timer_is_enabled(tmp_path):
    # tick 이 기록을 고치면 화면 끄기(기록 먼저, 그다음 disable) 사이에 끼어 기록을 지울 수 있다 — refresh 는 기록을 건드리지 않는다
    off = tmp_path / "o.json"
    off.write_text(json.dumps({"off": ["issue-remind", "backup-state"]}), encoding="utf-8")
    fake = _two_core_fake(**{"issue-remind": _ok(t="disabled", ta="inactive")})   # backup-state 는 아직 enabled
    timers.refresh(path=str(tmp_path / "c.json"), off_path=str(off), run=fake, now=1)
    assert timers.read_off(str(off)) == {"issue-remind", "backup-state"}


def test_refresh_without_systemctl_marks_unknown_and_keeps_off_record(tmp_path):
    off = tmp_path / "o.json"
    off.write_text(json.dumps({"off": ["issue-remind"]}), encoding="utf-8")
    cache = timers.refresh(path=str(tmp_path / "c.json"), off_path=str(off),
                           run=lambda argv, timeout: (None, "", "실행 못 함"), now=1)
    assert {c["state"] for c in cache["units"].values()} == {"unknown"}
    assert timers.read_off(str(off)) == {"issue-remind"}


def test_act_rejects_engine_unknown_unit_and_bad_verb(tmp_path):
    fake = _two_core_fake()
    for unit in ("watchdog", "nope"):
        with pytest.raises(ValueError):
            timers.act(unit, "off", run=fake, path=str(tmp_path / "c.json"), off_path=str(tmp_path / "o.json"))
    with pytest.raises(ValueError):
        timers.act("issue-remind", "restart", run=fake, path=str(tmp_path / "c.json"), off_path=str(tmp_path / "o.json"))
    assert fake.calls == []


def test_act_off_records_first_then_disables_and_updates_only_that_cell(tmp_path):
    cp, op = str(tmp_path / "c.json"), str(tmp_path / "o.json")
    fake = _two_core_fake()
    timers.refresh(path=cp, off_path=op, run=fake, now=50)
    seen = {}

    def run(argv, timeout):
        if "disable" in argv:
            seen["off_at_call"] = timers.read_off(op)    # 끄기 명령이 나가는 순간 기록이 이미 있어야 한다
            fake.units["issue-remind"] = _ok(t="disabled", ta="inactive")
        return fake(argv, timeout)

    ok, text, rc = timers.act("issue-remind", "off", run=run, path=cp, off_path=op)
    assert (ok, rc) == (True, 0) and "껐다" in text
    assert seen["off_at_call"] == {"issue-remind"}
    assert ["systemctl", "--user", "disable", "--now", "issue-remind.timer"] in fake.calls
    assert timers.read_off(op) == {"issue-remind"}
    cache = timers.read_cache(cp)
    assert cache["at"] == 50 and cache["units"]["issue-remind"]["state"] == "off"
    assert cache["units"]["backup-state"]["state"] == "on"


def test_act_off_failure_restores_the_record(tmp_path):
    cp, op = str(tmp_path / "c.json"), str(tmp_path / "o.json")
    (tmp_path / "o.json").write_text(json.dumps({"off": ["backup-state"]}), encoding="utf-8")
    fake = _two_core_fake()
    fake.rc, fake.err = 1, "Failed to disable unit: boom\nmore"
    ok, text, rc = timers.act("issue-remind", "off", run=fake, path=cp, off_path=op)
    assert not ok and rc == 1 and "boom" in text
    assert timers.read_off(op) == {"backup-state"}


def test_act_on_enables_then_clears_the_record(tmp_path):
    cp, op = str(tmp_path / "c.json"), str(tmp_path / "o.json")
    (tmp_path / "o.json").write_text(json.dumps({"off": ["issue-remind", "backup-state"]}), encoding="utf-8")
    fake = _two_core_fake()
    ok, text, rc = timers.act("issue-remind", "on", run=fake, path=cp, off_path=op)
    assert ok and rc == 0 and "켰다" in text
    assert ["systemctl", "--user", "enable", "--now", "issue-remind.timer"] in fake.calls
    assert timers.read_off(op) == {"backup-state"}


def test_act_on_failure_keeps_the_record(tmp_path):
    cp, op = str(tmp_path / "c.json"), str(tmp_path / "o.json")
    (tmp_path / "o.json").write_text(json.dumps({"off": ["issue-remind"]}), encoding="utf-8")
    fake = _two_core_fake()
    fake.rc, fake.err = 1, "nope"
    ok, _text, rc = timers.act("issue-remind", "on", run=fake, path=cp, off_path=op)
    assert not ok and rc == 1 and timers.read_off(op) == {"issue-remind"}


def test_act_run_starts_the_service_without_blocking_and_leaves_the_record(tmp_path):
    cp, op = str(tmp_path / "c.json"), str(tmp_path / "o.json")
    fake = _two_core_fake()
    ok, _text, rc = timers.act("backup-state", "run", run=fake, path=cp, off_path=op)
    assert ok and rc == 0
    assert ["systemctl", "--user", "start", "--no-block", "backup-state.service"] in fake.calls
    assert not os.path.exists(op)
    assert timers.read_cache(cp)["units"]["backup-state"]["state"] == "on"


def test_act_timeout_returns_minus_one(tmp_path):
    def run(argv, timeout):
        return (None, "", "시간 초과") if "start" in argv else _two_core_fake()(argv, timeout)
    ok, text, rc = timers.act("backup-state", "run", run=run, path=str(tmp_path / "c.json"), off_path=str(tmp_path / "o.json"))
    assert not ok and rc == -1 and "시간 초과" in text


def test_act_keeps_last_cell_when_the_reread_fails(tmp_path):
    # 동작 뒤 다시 읽기가 실패하면 그 칸의 마지막 값을 지킨다(refresh 와 같은 규칙, 화면 결정서 T17) — 못 읽음으로 덮으면
    # 일정·지난 실행이 사라지고 켜져 있던 타이머에 「타이머 켜기」가 선다(독립 확인 회차 1, 사본 콘솔에서 본 꼴)
    cp, op = str(tmp_path / "c.json"), str(tmp_path / "o.json")
    timers.refresh(path=cp, off_path=op, run=_two_core_fake(), now=50)
    before = timers.read_cache(cp)["units"]["issue-remind"]
    ok, _text, rc = timers.act("issue-remind", "run", run=lambda argv, timeout: (None, "", "실행 못 함"), path=cp, off_path=op)
    assert not ok and rc == -1
    assert timers.read_cache(cp)["units"]["issue-remind"] == before


def test_act_writes_unknown_when_there_was_no_last_cell(tmp_path):
    # 지킬 앞 값이 없으면(처음 읽음) 못 읽음 그대로 쓴다 — 가짜 초록 금지
    cp, op = str(tmp_path / "c.json"), str(tmp_path / "o.json")
    timers.act("issue-remind", "run", run=lambda argv, timeout: (None, "", "실행 못 함"), path=cp, off_path=op)
    assert timers.read_cache(cp)["units"]["issue-remind"]["state"] == "unknown"


def test_default_paths_resolve_at_call_time(monkeypatch, tmp_path):
    import wdhome
    monkeypatch.setattr(timers, "CACHE_PATH", "")   # 루트 conftest 의 격리 자리를 비워 기본값 길을 잰다
    monkeypatch.setattr(timers, "OFF_PATH", "")
    monkeypatch.setattr(wdhome, "path", lambda *p: str(tmp_path.joinpath(*p)))
    assert timers._cache_path() == str(tmp_path / "timers-cache.json")
    assert timers._off_path() == str(tmp_path / "timers-off.json")


# ── 그물: 깐 타이머는 화면 허용 목록에 있다(이슈 #20223 판 2 Task 3) ─────────────────────────

_WD = pathlib.Path(__file__).resolve().parent.parent


def _plugin_timer_rows(plugin_dir):
    """실제 `plugins/<이름>/plugin.py` 의 `register` 를 새 `Reg` 로 돌려 `reg.timer` 등록을 모은다. 등록부 전역 표를
    건드리지 않고, 싣느라 들어온 평면 모듈·sys.path 는 끝에 되돌린다(다른 시험이 모듈 상태에 기대지 않게)."""
    path_before, mods_before = list(sys.path), set(sys.modules)
    sys.path.append(str(plugin_dir))
    try:
        spec = importlib.util.spec_from_file_location(f"wdplugin_net_{plugin_dir.name}", plugin_dir / "plugin.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        reg = plugin_registry.Reg(plugin_dir.name)
        mod.register(reg)
        return list(reg.timers)
    finally:
        sys.path[:] = path_before
        for name in set(sys.modules) - mods_before:
            sys.modules.pop(name, None)


def _timer_templates(directory):
    return {p.name[:-len(".timer.in")] for p in directory.glob("*.timer.in")}


def test_every_core_timer_template_is_in_the_core_allowlist():
    core = {u for u, _n, _k in timers.CORE_TIMERS}
    missing = _timer_templates(_WD / "systemd") - core
    assert not missing, f"systemd/*.timer.in 인데 timers.CORE_TIMERS 에 없다(화면 등록을 잊었다): {sorted(missing)}"


def test_every_team_plugin_timer_template_is_registered_by_that_plugin():
    checked = 0
    for d in sorted((_WD / "plugins").iterdir()):
        have = _timer_templates(d / "systemd")
        if not have or not (d / "plugin.py").is_file():
            continue
        registered = {u for u, _n, _k, _o in _plugin_timer_rows(d)}
        assert not (have - registered), (
            f"plugins/{d.name}/systemd/*.timer.in 인데 그 plugin.py 가 reg.timer 로 등록하지 않았다: "
            f"{sorted(have - registered)}")
        checked += 1
    assert checked >= 2   # google·meetings — 디렉터리 읽기가 빈손이면 그물이 헛돈다


def test_team_plugin_registrations_fit_the_allowlist_rules():
    """등록된 줄은 모두 꼴 검사를 통과하고, 핵심 유닛·다른 플러그인과 겹치지 않는다."""
    seen = {u for u, _n, _k in timers.CORE_TIMERS}
    for d in sorted((_WD / "plugins").iterdir()):
        if not (d / "plugin.py").is_file() or d.name == "edgesquare":   # edgesquare 는 자기 레인이 잰다
            continue
        for unit, name, kind, owner in _plugin_timer_rows(d):
            timers.check_entry(unit, name, kind, owner)
            assert unit not in seen, f"타이머 유닛이 겹친다: {unit} ({d.name})"
            seen.add(unit)


# ── 화면 몫 칸·읽기 실패·도는 중의 앞 실패(Task 4, 화면 결정서 T7·T10·T11·T17) ─────────────────────

def test_ts_to_s_reads_local_and_unix_forms():
    assert timers.ts_to_s("Mon 2026-12-14 21:08:18 KST") == int(time.mktime(time.strptime("2026-12-14 21:08:18",
                                                                                        "%Y-%m-%d %H:%M:%S")))
    assert timers.ts_to_s("@1765712345") == 1765712345
    assert timers.ts_to_s("") is None and timers.ts_to_s("n/a") is None and timers.ts_to_s(None) is None


def test_refresh_cells_carry_screen_fields(tmp_path):
    fake = _two_core_fake(**{"issue-remind": _ok(sa="failed", result="exit-code", status="1")})
    cells = timers.refresh(path=str(tmp_path / "c.json"), run=fake, now=1)["units"]
    c = cells["issue-remind"]
    assert (c["result"], c["status"], c["svc"]) == ("exit-code", "1", "failed")
    assert c["exit_at"] == timers.ts_to_s("Mon 2026-12-14 21:08:18 KST") and c["boot"] == "enabled"
    assert c["mono"] is False and c["persistent"] is False


def test_refresh_read_failure_keeps_last_values_and_says_so(tmp_path):
    p = str(tmp_path / "c.json")
    timers.refresh(path=p, run=_two_core_fake(), now=100)
    cache = timers.refresh(path=p, run=lambda argv, timeout: (1, "", "Failed to connect to bus\nmore"), now=200)
    assert cache["at"] == 100 and cache["fail"] == "Failed to connect to bus" and cache["fail_at"] == 200
    assert cache["units"]["issue-remind"]["state"] == "on"
    assert timers.read_cache(p)["fail"] == "Failed to connect to bus"
    cache = timers.refresh(path=p, run=_two_core_fake(), now=300)
    assert cache["at"] == 300 and "fail" not in cache and "fail" not in timers.read_cache(p)


def test_refresh_running_keeps_the_previous_failure_time(tmp_path):
    p = str(tmp_path / "c.json")
    timers.refresh(path=p, run=_two_core_fake(**{"issue-remind": _ok(sa="failed", result="exit-code", status="1")}), now=1)
    failed_at = timers.read_cache(p)["units"]["issue-remind"]["exit_at"]
    cells = timers.refresh(path=p, run=_two_core_fake(**{"issue-remind": _ok(sa="active")}), now=2)["units"]
    assert cells["issue-remind"]["state"] == "running" and cells["issue-remind"]["prev_fail_at"] == failed_at
    cells = timers.refresh(path=p, run=_two_core_fake(**{"issue-remind": _ok(sa="active")}), now=3)["units"]
    assert cells["issue-remind"]["prev_fail_at"] == failed_at       # 계속 도는 동안 이어 든다
    cells = timers.refresh(path=p, run=_two_core_fake(), now=4)["units"]
    assert "prev_fail_at" not in cells["issue-remind"]


def test_reg_timer_note_goes_to_the_notes_table(tmp_path, monkeypatch):
    reg = plugin_registry.Reg("pp")
    reg.timer("pp-job", "잡", owner="pp", note="  끄면 멈춘다.  ")
    reg.timer("pp-two", "둘")
    assert reg.timers == [("pp-job", "잡", "user", "pp"), ("pp-two", "둘", "user", None)]
    assert reg.timer_notes == {"pp-job": "끄면 멈춘다."}
    with pytest.raises(ValueError):
        reg.timer("pp-bad", "x", note=3)
    monkeypatch.setattr(plugin_registry, "TIMERS", [("pp", "pp-job", "잡", "user", "pp")])
    monkeypatch.setattr(plugin_registry, "TIMER_NOTES", {"pp-job": "끄면 멈춘다."})
    assert timers.allowlist()["pp-job"]["note"] == "끄면 멈춘다."


# ── 리뷰 반영(I-1·I-2·I-3) ───────────────────────────────────────────────

def test_judge_disabled_but_active_is_not_plain_off():
    # 부팅 뒤엔 꺼지지만 지금은 돈다 — 「꺼짐」(돌지 않는다)으로 감추지 않는다. 화면 타일이 boot 칸으로 「꺼진 채다」를 말한다
    j = timers.judge(_snap(t="disabled", ta="active"))
    assert j["kind"] == "on" and "부팅" in j["why"]
    assert timers.judge(_snap(t="disabled", ta="active", sa="active"))["kind"] == "running"
    assert timers.judge(_snap(t="disabled", ta="active", sa="failed", result="exit-code", status="1"))["kind"] == "fail"


def test_judge_enabled_but_inactive_stays_off():
    # 손으로 멈춘 타이머(부팅 뒤엔 켜진다) — 켜짐으로 뒤집지 않는다
    assert timers.judge(_snap(t="enabled", ta="inactive"))["kind"] == "off"
    assert timers.judge(_snap(t="disabled", ta="inactive"))["kind"] == "off"


def test_named_instance_queries_and_acts_on_suffixed_units(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "INSTANCE", "pub")
    units = {f"{u}-pub": _ok() for u, _n, _k in timers.CORE_TIMERS}
    fake = FakeSystemctl(units)
    cp, op = str(tmp_path / "c.json"), str(tmp_path / "o.json")
    cache = timers.refresh(path=cp, off_path=op, run=fake, now=9)
    shows = [c for c in fake.calls if "show" in c]
    assert "issue-remind-pub.timer" in shows[0] and "issue-remind-pub.service" in shows[0]
    assert "issue-remind.timer" not in shows[0] and "issue-remind.service" not in shows[0]
    cell = cache["units"]["issue-remind"]                      # 캐시 키는 맨 이름 그대로
    assert cell["state"] == "on" and cell["next"] == 1797250380   # list-timers 키(접미 이름)로 찾는다
    ok, _t, _rc = timers.act("issue-remind", "off", run=fake, path=cp, off_path=op)
    assert ok and ["systemctl", "--user", "disable", "--now", "issue-remind-pub.timer"] in fake.calls
    timers.act("issue-remind", "run", run=fake, path=cp, off_path=op)
    assert ["systemctl", "--user", "start", "--no-block", "issue-remind-pub.service"] in fake.calls
    timers.act("issue-remind", "on", run=fake, path=cp, off_path=op)
    assert ["systemctl", "--user", "enable", "--now", "issue-remind-pub.timer"] in fake.calls
    assert not any("issue-remind.timer" in c or "issue-remind.service" in c for c in fake.calls)


def test_named_instance_does_not_read_default_instance_units(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "INSTANCE", "pub")
    fake = FakeSystemctl({u: _ok() for u, _n, _k in timers.CORE_TIMERS})   # 기본 벌 유닛만 있다
    cells = timers.refresh(path=str(tmp_path / "c.json"), run=fake, now=1)["units"]
    assert cells["issue-remind"]["state"] == "missing"


def _cell(state, kind="user", **kw):
    return dict({"name": "n", "kind": kind, "state": state}, **kw)


def test_newly_failed_does_not_realert_a_still_failing_timer_caught_running():
    fail = {"units": {"a": _cell("fail")}}
    running = {"units": {"a": _cell("running", prev_fail_at=5)}}
    assert timers.newly_failed(fail, running) == []
    assert timers.newly_failed(running, fail) == []              # 같은 실패가 도는 중을 지나 다시 — 되풀이 없음


def test_newly_failed_alerts_once_for_on_running_fail_and_for_manual_run_of_failing_timer():
    on = {"units": {"a": _cell("on")}}
    running = {"units": {"a": _cell("running")}}
    fail = {"units": {"a": _cell("fail")}}
    assert timers.newly_failed(on, running) == []
    assert [u for u, _c in timers.newly_failed(running, fail)] == ["a"]
    # 실패하던 타이머를 「지금 실행」 — act 가 쓴 칸은 prev_fail_at 이 없다(앞 실패를 잇는 건 tick 의 refresh 몫) → 또 실패하면 알린다
    assert [u for u, _c in timers.newly_failed({"units": {"a": _cell("running", exit_at=3)}}, fail)] == ["a"]
