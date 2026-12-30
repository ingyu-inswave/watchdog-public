"""보관 현황 비우기(이슈 #20485 6-2) — 목록 파일·기록 파일·자식 유닛·ops 두 동작. 자리는 tmp_path, 유닛은 대역이다."""
import fcntl
import json
import os
import time

import pytest

import config
import console
import ops
import retention
import retention_clean as rc
import retention_hand_place as hand_place
import wdhome

GB = 10 ** 9


@pytest.fixture
def place(monkeypatch, tmp_path):
    calls = {"apply": [], "spawn": []}

    def plan(now, horizon=None, budget_sec=None, progress=None):
        todo = [{"key": f"k{i}", "path": f"/p/k{i}", "label": f"이름{i}", "bytes": (200 - i) * 10 ** 6,
                 "age_days": 8.0, "kind": "보통"} for i in range(105)]
        return {"criteria": ["기준 한 줄"], "exact": [("K", 7)], "todo": todo, "over": {"n": 0, "bytes": 0},
                "kept": [], "kept_counts": {}, "early": {"n": 0, "bytes": None, "by_horizon": {"n": 0, "bytes": 0}},
                "unseen": 0, "blocked": ""}

    def apply(items, *, on_item):
        calls["apply"].append(list(items))
        for k in items[:-1]:
            on_item(k, "removed", "", 10 ** 6)
        on_item(items[-1], "gone", "", 0)
        return {"blocked": "", "busy": False}

    p = retention.make_place("cj", {"label": "보관 자리", "path": str(tmp_path), "runner": "batch:cj-sweep",
                                    "clean": {"plan": plan, "apply": apply, "lock": lambda: str(tmp_path / "cj.lock")}},
                             source="core")
    monkeypatch.setattr(retention, "places", lambda errors=None: [p])
    monkeypatch.setattr(retention, "job_views", lambda pl: {"cj": {"enabled": True, "name": "비우기 잡"}})
    monkeypatch.setattr(retention, "next_at", lambda place, now: None)
    monkeypatch.setattr(retention, "_load_plugins", lambda: None)
    monkeypatch.setattr(rc, "SPAWN", lambda argv, unit: calls["spawn"].append((argv, unit)) or (True, ""))
    return p, calls


def _ready(place):
    path, rc_ = rc.op_plan("cj")
    lid = path.rsplit("/", 1)[1]
    rc.run_plan("cj", lid)
    return lid


def test_plan_op_writes_planning_list_and_spawns_a_child(place):
    path, code = rc.op_plan("cj")
    lid = path.rsplit("/", 1)[1]
    assert code == 0 and path == f"/retention/clean/cj/{lid}" and rc.LIST_ID_RE.fullmatch(lid)
    assert rc.read_list(lid)["status"] == "planning"
    argv, unit = place[1]["spawn"][0]
    assert argv[-3:] == ["plan", "cj", lid] and unit == rc.plan_unit("cj")


def test_run_plan_cuts_at_100_in_one_place(place):
    doc = rc.read_list(_ready(place))
    todo = doc["plan"]["todo"]
    assert doc["status"] == "ready" and len(todo) == rc.CLEAN_LIST_MAX == 100 and todo[0]["key"] == "k0"
    assert doc["plan"]["over"] == {"n": 5, "bytes": sum((200 - i) * 10 ** 6 for i in range(100, 105))}


def test_list_view_expires_and_dead_planning_reads_as_failed():
    t = 1_800_000_000.0
    assert rc.list_view({"status": "ready", "ready_at": t}, t + 599) == "ready"
    assert rc.list_view({"status": "ready", "ready_at": t}, t + 601) == "expired"
    assert rc.list_view({"status": "planning", "started_at": t}, t + rc.PLAN_BUDGET_SEC + rc.PLAN_GRACE_SEC + 1) == "failed"
    assert rc.list_view({"status": "used", "ready_at": t}, t + 1) == "used"


def test_precheck_apply_reasons(place, monkeypatch):
    lid = _ready(place)
    assert rc.precheck_apply("cj", lid, (1,)) == ""
    assert rc.precheck_apply("cj", lid, (999,)).startswith("뺀 줄 번호가 목록 밖이다")
    assert rc.precheck_apply("cj", lid, tuple(range(100))).startswith("뺀 뒤 지울 것이 없다")
    with open(place[0]["clean"]["lock"](), "a") as f:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert rc.precheck_apply("cj", lid, ()).startswith("정리 잡이 도는 중이다")
    monkeypatch.setattr(retention, "job_views", lambda pl: {"cj": {"enabled": False}})
    assert rc.precheck_apply("cj", lid, ()).startswith("정리 잡이 꺼져 있다")
    monkeypatch.setattr(retention, "places", lambda errors=None: [])
    assert rc.precheck_apply("cj", lid, ()).startswith("이 자리는 지금 대장에 없다")
    doc = rc.read_list(lid)
    rc.write_list({**doc, "ready_at": time.time() - 601})
    monkeypatch.setattr(retention, "places", lambda errors=None: [place[0]])
    monkeypatch.setattr(retention, "job_views", lambda pl: {"cj": {"enabled": True}})
    assert rc.precheck_apply("cj", lid, ()).startswith("목록을 잰 지 10분이 지났다")


def test_second_apply_goes_to_the_same_record(place):
    lid = _ready(place)
    assert rc.op_apply("cj", lid, (1,)) == ("/retention/cleaned/1", 0)
    doc = rc.read_list(lid)
    assert doc["status"] == "used" and doc["record_no"] == 1
    assert rc.op_apply("cj", lid, (1,)) == ("/retention/cleaned/1", 0)
    starts = [json.loads(ln) for ln in open(rc.log_path(), encoding="utf-8") if '"start"' in ln]
    assert len(starts) == 1 and len(starts[0]["items"]) == 99 and starts[0]["skipped"] == [{"key": "k1", "label": "이름1"}]
    assert rc.precheck_apply("cj", lid, ()).startswith("이 목록은 이미 썼다")
    assert len(place[1]["spawn"]) == 2 and place[1]["spawn"][1][0][-2:] == ["apply", "1"]


def test_run_apply_writes_items_and_end_counts(place):
    lid = _ready(place)
    rc.op_apply("cj", lid, (1,))
    rc.run_apply(1)
    rec = rc.read_record(1)
    assert rec["state"] == "done" and rec["end"]["counts"]["removed"] == 98 and rec["counts"]["gone"] == 1
    assert rec["counts"]["skipped"] == 1 and rec["counts"]["removed_bytes"] == 98 * 10 ** 6


def test_cut_record_counts_unknown(place, monkeypatch):
    lid = _ready(place)
    rc.op_apply("cj", lid, ())
    for k in ("k0", "k1", "k2"):
        rc.append({"no": 1, "kind": "item", "key": k, "result": "removed", "why": "", "bytes": 1})
    monkeypatch.setattr(rc, "unit_alive", lambda unit: True)
    assert rc.read_record(1)["state"] == "running"
    monkeypatch.setattr(rc, "unit_alive", lambda unit: False)
    rec = rc.read_record(1)
    assert rec["state"] == "cut" and rec["counts"]["removed"] == 3 and rec["counts"]["unknown"] == 97


def test_numbers_continue_across_rotation_and_old_ones_fall_off(place, monkeypatch):
    monkeypatch.setattr(rc, "LOG_MAX_BYTES", 10)
    for _ in range(2):
        rc.op_apply("cj", _ready(place), ())
    assert os.path.exists(rc.log_path() + ".1") and rc.read_record(1)["start"]["key"] == "cj"
    assert rc.op_apply("cj", _ready(place), ()) == ("/retention/cleaned/3", 0)
    assert rc.read_record(1) is None and rc.read_record(2) is not None        # 두 벌 밖으로 밀렸다


def test_today_by_mount_keeps_the_last_record_with_removals(place):
    for _ in range(2):
        rc.op_apply("cj", _ready(place), ())
    rc.run_apply(1)
    rc.run_apply(2)
    got = rc.today_by_mount(time.time())
    assert list(got.values())[0]["no"] == 2 and len(rc.recent_records()) == 2


def test_spawn_refuses_inside_pytest():
    with pytest.raises(wdhome.LiveStateInTest):
        rc._systemd_run(["true"], "u")


def test_ops_validate_params():
    assert ops.tier_of("retention-plan") == "soft" and ops.tier_of("retention-clean") == "hard"
    for bad in ({"key": "cj", "list": "x", "skip": ""}, {"key": "cj", "list": "cj-20261218-075200-ab12", "skip": "1,1"},
                {"key": "Cj", "list": "cj-20261218-075200-ab12", "skip": ""}):
        with pytest.raises(ValueError):
            ops.get("retention-clean", bad)


def test_console_plan_post_redirects_and_is_audited(place, monkeypatch):
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, loc, _ = c.post("/op?name=retention-plan&key=cj", {}, token="tok")
        code2, _l, _b = c.post("/op?name=retention-clean&key=cj&list=cj-20261218-075200-ab12", {"skip": ""}, token="tok")
    assert code == 303 and "/retention/clean/cj/" in loc and code2 == 400
    log = open(console.OPS_LOG, encoding="utf-8").read()
    assert "POST /op?name=retention-plan&key=cj " in log


def test_run_plan_failure_is_written_and_old_lists_swept_only_inside(place, tmp_path):
    def boom(now, horizon=None, budget_sec=None, progress=None):
        raise RuntimeError("보호 목록을 못 떴다")
    place[0]["clean"]["plan"] = boom
    path, _ = rc.op_plan("cj")
    lid = path.rsplit("/", 1)[1]
    old = os.path.join(rc.list_dir(), "cj-20200101-000000-abcd.json")
    stray = os.path.join(rc.list_dir(), "notes.json")
    outside = tmp_path / "cj-20200101-000000-abcd.json"
    for p in (old, stray, str(outside)):
        with open(p, "w") as f:
            f.write("{}")
        os.utime(p, (1, 1))
    rc.run_plan("cj", lid)
    doc = rc.read_list(lid)
    assert doc["status"] == "failed" and "보호 목록을 못 떴다" in doc["err"]
    assert rc.list_view(doc, time.time()) == "failed" and rc.precheck_apply("cj", lid, ()).startswith("재기가 끝나지 않고 멈췄다")
    assert not os.path.exists(old) and os.path.exists(stray) and outside.exists()


def test_spawn_failure_writes_an_end_line(place, monkeypatch):
    lid = _ready(place)
    monkeypatch.setattr(rc, "SPAWN", lambda argv, unit: (False, "자원 없음"))
    assert rc.op_apply("cj", lid, ()) == ("/retention/cleaned/1", 0)
    rec = rc.read_record(1)
    assert rec["state"] == "blocked" and rec["end"]["blocked"] == "지우기 유닛을 못 띄웠다: 자원 없음"
    assert rec["counts"]["removed"] == 0


def test_systemd_run_forwards_only_listed_env(monkeypatch):
    import subprocess
    seen = []
    monkeypatch.setattr(wdhome, "in_pytest", lambda: False)
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: seen.append(argv) or subprocess.CompletedProcess(argv, 0, "", ""))
    monkeypatch.setenv("WATCHDOG_TMP_SWEEP_ROOT", "/x/tmp")
    monkeypatch.setenv("WATCHDOG_NOT_FORWARDED", "1")
    assert rc._systemd_run(["py", "rc.py", "apply", "3"], "u3") == (True, "")
    cmd = seen[-1]
    assert cmd[:4] == ["systemd-run", "--user", "--unit=u3", "--collect"] and cmd[-5:] == ["--", "py", "rc.py", "apply", "3"]
    assert "--setenv=WATCHDOG_TMP_SWEEP_ROOT=/x/tmp" in cmd and not any("NOT_FORWARDED" in a for a in cmd)
    assert any(a.startswith("--setenv=WATCHDOG_TRACKER_DB=") for a in cmd) and "--property=IOSchedulingClass=idle" in cmd


def test_a_start_that_times_out_is_not_called_undone(place, monkeypatch):
    import subprocess
    lid = _ready(place)

    def run(argv, **_kw):
        if argv[0] == "systemd-run":
            raise subprocess.TimeoutExpired(argv, 30)
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(wdhome, "in_pytest", lambda: False)
    monkeypatch.setattr(subprocess, "run", run)
    assert rc._systemd_run(["true"], "u")[0] is None
    monkeypatch.setattr(rc, "SPAWN", lambda argv, unit: (None, "timed out"))
    assert rc.op_apply("cj", lid, ()) == ("/retention/cleaned/1", 0)
    assert rc.read_record(1)["end"] is None, "떴을 수 있다"


def _raise(argv, unit):
    raise FileNotFoundError("systemctl")


def test_plan_spawn_that_raises_marks_the_list_failed(place, monkeypatch):
    monkeypatch.setattr(rc, "SPAWN", _raise)
    path, code = rc.op_plan("cj")
    doc = rc.read_list(path.rsplit("/", 1)[1])
    assert code == 0 and doc["status"] == "failed" and "systemctl" in doc["err"]


def test_apply_spawn_that_raises_writes_a_blocked_end_line(place, monkeypatch):
    lid = _ready(place)
    monkeypatch.setattr(rc, "SPAWN", _raise)
    assert rc.op_apply("cj", lid, ()) == ("/retention/cleaned/1", 0)
    rec = rc.read_record(1)
    assert rec["state"] == "blocked" and rec["end"]["blocked"].startswith("지우기 유닛을 못 띄웠다")
    assert rec["counts"]["unknown"] == 0


def test_old_unfinished_record_reads_cut_without_asking_systemd(place, monkeypatch):
    rc.append({"no": 1, "kind": "start", "at": "2020-01-01T00:00:00", "key": "cj", "items": [{"key": "k0"}],
               "skipped": [], "apply_unit": "u1"})
    monkeypatch.setattr(rc, "unit_alive", lambda unit: pytest.fail("옛 기록에 systemctl 을 물었다"))
    assert rc.read_record(1)["state"] == "cut" and rc.recent_records()[0]["counts"]["unknown"] == 1


def test_precheck_does_not_create_the_record_file(place):
    lid = _ready(place)
    assert rc.precheck_apply("cj", lid, ()) == "" and not os.path.exists(rc.log_path())


# ── 사람이 고를 때만 지우는 자리(이슈 #20846) ──────────────────────────────────

@pytest.fixture
def hand(monkeypatch, tmp_path):
    return hand_place.setup(monkeypatch, tmp_path)


def test_hand_place_needs_no_job(hand):
    p, calls, _s = hand
    assert retention.CLEAN_API == 4 and p["runner"] == "" and p["clean_hand"] == hand_place.HAND
    assert rc.precheck_plan("vm") == ""
    path, code = rc.op_plan("vm")
    assert code == 0 and path.startswith("/retention/clean/vm/") and len(calls["spawn"]) == 1


def test_hand_place_rejects_bad_specs(tmp_path):
    good = hand_place.spec(tmp_path)
    make = lambda **kw: retention.make_place("vm", {**good, **kw}, source="core")  # noqa: E731
    assert make(clean_hand={"lost": " 사라진다. "})["clean_hand"] == {"lost": "사라진다.", "age": ""}
    assert retention.make_place("j", {"label": "잡", "path": "/x"}, source="core")["clean_hand"] == {}
    far = {**good["clean"], "far": lambda given: {}}
    to = {"name": "HDD", "root": "/mnt/hdd/x", "days": 14, "min_days": 7}
    for bad in (dict(clean=None), dict(runner="batch:cj-sweep"), dict(runner="unit:a.service"), dict(clean=far),
                dict(clean_hand=True), dict(clean_hand={}), dict(clean_hand={"lost": " "}), dict(clean_hand={"lost": 3}),
                dict(clean_hand={"lost": "x", "age": 3}), dict(clean_hand={"lost": "x", "gone": "y"}),
                dict(clean_verb="옮기기", clean_to=to)):
        with pytest.raises(ValueError):
            make(**bad)
    for spec_ in (good, {"label": "비", "path": "/x", "clean_hand": {"lost": "x"}}):
        with pytest.raises(ValueError):
            retention.make_place("vm", spec_, source="site")
    with pytest.raises(ValueError):          # 손 자리가 아니면 여전히 배치 잡이 있어야 한다
        retention.make_place("vm", {**{k: v for k, v in good.items() if k != "clean_hand"}}, source="core")


def test_hand_list_has_no_next_time(hand):
    doc = rc.read_list(hand_place.ready())
    assert doc["status"] == "ready" and doc["next_at"] is None and doc["job_name"] == ""
    assert doc["clean_hand"] == hand_place.HAND


def test_hand_picks_decide_what_is_removed(hand):
    lid = hand_place.ready()
    doc = rc.read_list(lid)
    for skip in ((), rc.parse_skip(""), (0, 1)):                    # 칸이 없거나 비었으면 아무것도 안 고른 것이다
        assert rc.precheck_apply("vm", lid, skip) == rc.HAND_NONE
        assert rc.op_apply("vm", lid, skip) == (rc.HAND_NONE, 1)
    assert rc.precheck_apply("vm", lid, (0,)) == rc.HAND_NEEDS        # 위의 것을 남기고 밑의 것만
    assert rc.op_apply("vm", lid, (0,)) == (rc.HAND_NEEDS, 1)
    with pytest.raises(ValueError):
        rc.start_record(doc, (0,), time.time())
    assert hand[1]["apply"] == [] and rc.read_list(lid)["status"] == "ready"
    assert rc.precheck_apply("vm", lid, rc.parse_skip("none")) == ""
    assert rc.precheck_apply("vm", lid, (1,)) == ""
    assert rc.op_apply("vm", lid, (1,)) == ("/retention/cleaned/1", 0)
    start = rc.read_record(1)["start"]
    assert [i["key"] for i in start["items"]] == ["t2003"] and start["items"][0]["parts"] == hand_place.TODO[0]["parts"]
    assert [i["key"] for i in start["skipped"]] == ["t1866"] and start["clean_hand"] == hand_place.HAND
    rc.run_apply(1)
    assert hand[1]["apply"] == [["t2003"]]


def test_hand_pick_with_unknown_need_is_never_allowed(hand):
    plan = hand_place.plan_of()
    plan["todo"][0]["needs"] = ["목록에 없는 것"]                      # #1866 은 그 #2003 을 함께 골라야 한다
    hand[2]["plan"] = plan
    lid = hand_place.ready()
    for skip in (rc.parse_skip("none"), (1,), (0,)):
        assert rc.precheck_apply("vm", lid, skip) == rc.HAND_NEEDS
    for bad in ("t2003", 1, {"t2003": 1}, [["t2003"]]):
        plan = hand_place.plan_of()
        plan["todo"][1]["needs"] = bad
        hand[2]["plan"] = plan
        assert rc.precheck_apply("vm", hand_place.ready(), (0,)) == rc.HAND_NEEDS, bad


def test_way_changed_sees_hand(hand, monkeypatch):
    p, calls, _s = hand
    lid = hand_place.ready()
    changed = {**p, "clean_hand": {**p["clean_hand"], "lost": "다른 말"}}
    monkeypatch.setattr(retention, "places", lambda errors=None: [changed])
    assert rc.precheck_apply("vm", lid, (1,)) == rc.CHANGED_WHY
    job = {**p, "clean_hand": {}, "runner": "batch:vm-sweep"}
    monkeypatch.setattr(retention, "places", lambda errors=None: [job])
    monkeypatch.setattr(retention, "job_views", lambda pl: {"vm": {"enabled": True}})
    assert rc.precheck_apply("vm", lid, (1,)) == rc.CHANGED_WHY
    monkeypatch.setattr(retention, "places", lambda errors=None: [p])
    assert rc.op_apply("vm", lid, (1,))[1] == 0
    monkeypatch.setattr(retention, "places", lambda errors=None: [job])
    rc.run_apply(1)
    assert calls["apply"] == [] and rc.read_record(1)["end"]["blocked"] == rc.CHANGED_WHY


def test_hand_lock_and_record_overlap_speak_without_the_job(hand, tmp_path):
    lid = hand_place.ready()
    with open(tmp_path / "vm.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert rc.precheck_apply("vm", lid, (1,)) == rc.HAND_BUSY == "이 자리를 지우는 일이 이미 돌고 있어 아무것도 지우지 않았다"


def test_old_record_without_the_field_reads_as_before(place):
    """`clean_hand` 칸이 생기기 전에 쓴 목록과 시작 줄."""
    lid = _ready(place)
    rc.write_list({k: v for k, v in rc.read_list(lid).items() if k != "clean_hand"})
    assert rc.precheck_apply("cj", lid, ()) == ""
    assert rc.op_apply("cj", lid, ())[1] == 0
    lines = [json.loads(ln) for ln in open(rc.log_path(), encoding="utf-8")]
    with open(rc.log_path(), "w", encoding="utf-8") as f:
        f.writelines(json.dumps({k: v for k, v in ln.items() if k != "clean_hand"}, ensure_ascii=False) + "\n" for ln in lines)
    rc.run_apply(1)
    assert len(place[1]["apply"]) == 1 and rc.read_record(1)["state"] == "done"
    assert not rc.read_record(1)["end"]["blocked"]


def test_nothing_skipped_has_its_own_word(place):
    assert rc.parse_skip("none") == () == rc.parse_skip("")
    op = ops.get("retention-clean", {"key": "cj", "list": "cj-20261218-075200-ab12", "skip": "none"})
    assert op["tier"] == "hard"
    for bad in ("none,1", "None", "all"):
        with pytest.raises(ValueError):
            rc.parse_skip(bad)
