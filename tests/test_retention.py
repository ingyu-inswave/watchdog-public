"""보관 정책 대장(이슈 #2325) — 대장 병합·du 파서·대장 밖 계산·주간 증가·판정·전이 알림·측정 기록·화면.

네트워크와 진짜 `~/.watchdog` 은 건드리지 않는다. 자리 크기는 주입한 가짜 `du` 로, 디스크는 `tmp_path` 로 잰다.
"""
import datetime as dt
import json
import os
import re
import time

import pytest

import batch
import config
import plugin_registry
import retention
import retention_page
import selfcheck
import sitecfg
import state
import state_backup
import tmpsweep
import ui
import worktree_archive

GB = 10 ** 9
DAY = 86400
# 루트 conftest 가 테스트마다 「못 읽음」 스텁으로 덮는다 — 수집 때 진짜 구현을 붙잡는다(test_selfcheck 와 같은 꼴).
_REAL_UNIT_TIMESTAMP = retention.unit_timestamp


def _place(key="p", **kw):
    spec = {"label": kw.pop("label", key), "path": kw.pop("path", f"/x/{key}")}
    spec.update(kw)
    return retention.make_place(key, spec, source="test")


def _site(tmp_path, monkeypatch, text):
    p = tmp_path / "site.toml"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()


# ── 대장 항목 ────────────────────────────────────────────────────────────

def test_make_place_fills_defaults_and_expands_home():
    p = retention.make_place("abc", {"label": "에이", "path": "~/zz"}, source="test")
    assert p["path"] == os.path.expanduser("~/zz")
    assert p["owner"] == "" and p["disposal"] == "알림만" and p["runner"] == ""
    assert p["max_age_days"] is None and p["max_gb"] is None
    assert p["stale_days"] == retention.DEFAULT_STALE_DAYS == 3
    assert p["consts"] == [] and p["note"] == "" and p["source"] == "test"


@pytest.mark.parametrize("key,spec", [
    ("Bad", {"label": "x", "path": "/a"}),
    ("ok", {"label": "", "path": "/a"}),
    ("ok", {"label": "x", "path": ""}),
    ("ok", {"label": "x", "path": "/a", "disposal": "지우기"}),
    ("ok", {"label": "x", "path": "/a", "runner": "cron:x"}),
    ("ok", {"label": "x", "path": "/a", "max_gb": -1}),
    ("ok", {"label": "x", "path": "/a", "max_age_days": "7"}),
    ("ok", {"label": "x", "path": "/a", "stale_days": 0}),
    ("ok", {"label": "x", "path": "/a", "consts": [("a",)]}),
    ("ok", {"label": "x", "path": "/a", "nope": 1}),
])
def test_make_place_rejects_bad_specs(key, spec):
    with pytest.raises(ValueError):
        retention.make_place(key, spec, source="test")


def test_make_place_accepts_runner_forms_and_path_function():
    p = retention.make_place("a", {"label": "x", "path": lambda: "/q", "runner": "batch:jobs-sweep",
                                   "consts": [("m.K", 3)]}, source="t")
    assert p["path"] == "/q" and p["runner"] == "batch:jobs-sweep" and p["consts"] == [("m.K", 3)]
    assert retention.make_place("b", {"label": "x", "path": "/q", "runner": "unit:a.service"},
                                source="t")["runner"] == "unit:a.service"


def test_core_places_read_runner_constants_in_place(monkeypatch, tmp_path):
    monkeypatch.setattr(state_backup, "BACKUP_DIR", str(tmp_path / "bk"))
    monkeypatch.setattr(state_backup, "KEEP_DAYS", 9)
    monkeypatch.setattr(worktree_archive, "PRUNE_DAYS", 4)
    monkeypatch.setattr(config, "MERGE_REPOS", {"r1": {"path": str(tmp_path / "repo")}})
    import merge_worker
    monkeypatch.setattr(merge_worker, "LEFTOVER_DAYS", 11)
    by = {p["key"]: p for p in retention.core_places()}
    assert by["state-backup"]["max_age_days"] == 9
    assert ("state_backup.KEEP_DAYS", 9) in by["state-backup"]["consts"]
    assert by["worktree-archive"]["max_age_days"] == 4
    assert by["worktree-archive"]["path"] == worktree_archive.ARCHIVE_DIR
    lo = by["merge-leftover-r1"]
    assert lo["path"] == str(tmp_path / "repo" / ".claude" / "worktrees")
    assert ("merge_worker.LEFTOVER_DAYS", 11) in lo["consts"]
    rec = by["retention-record"]
    assert rec["path"] == config.RETENTION_DIR and rec["disposal"] == "알림만"
    assert rec["runner"] == "batch:retention-measure" and rec["owner"] == "관제소 보관 대장"
    assert all(retention.is_core_key(k) for k in by)


def test_core_places_skip_backup_without_dir(monkeypatch):
    monkeypatch.setattr(state_backup, "BACKUP_DIR", "")
    assert "state-backup" not in {p["key"] for p in retention.core_places()}


def test_merge_site_overrides_only_limit_cells_and_adds_new_places():
    core = [_place("a", max_gb=5, owner="o", runner="batch:x", consts=[("m.K", 1)])]
    plug = [_place("b", max_age_days=3)]
    errors = []
    site = {"a": {"max_gb": 9, "path": "/elsewhere", "stale_days": 8, "note": "주"},
            "c": {"label": "새 자리", "path": "/srv/c", "max_gb": 1}}
    got = {p["key"]: p for p in retention.merge_places(core, plug, site, errors)}
    a = got["a"]
    assert (a["max_gb"], a["stale_days"], a["note"]) == (9, 8, "주")
    assert a["path"] == "/x/a" and a["owner"] == "o" and a["consts"] == [("m.K", 1)]
    assert a["site_ignored"] == ["path"]
    assert got["b"]["max_age_days"] == 3
    assert got["c"]["source"] == "site" and got["c"]["disposal"] == "알림만"
    assert errors == []


def test_merge_reports_bad_site_entries_without_raising():
    errors = []
    got = retention.merge_places([], [], {"zz": {"label": "x"}, "Bad": {"label": "x", "path": "/a"},
                                          "yy": "문자열"}, errors)
    assert got == [] and len(errors) == 3


def test_places_reads_site_section(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, '[retention.places.vm]\nlabel = "VM 이미지"\npath = "/var/lib/x"\nmax_gb = 100\n')
    by = {p["key"]: p for p in retention.places()}
    assert by["vm"]["max_gb"] == 100 and by["vm"]["source"] == "site"


def test_scan_settings_defaults_and_site(tmp_path, monkeypatch):
    s = retention.scan_settings()
    assert s["roots"] == [os.path.expanduser("~"), "/var/lib/libvirt", "/srv"]
    assert (s["depth"], s["min_bytes"], s["timeout"]) == (3, 20 * GB, 1800)
    _site(tmp_path, monkeypatch, '[retention]\nscan_roots = ["/a"]\nscan_depth = 2\nunlisted_min_gb = 5\n'
                                 'measure_timeout_sec = 60\n')
    s = retention.scan_settings()
    assert (s["roots"], s["depth"], s["min_bytes"], s["timeout"]) == (["/a"], 2, 5 * GB, 60)


# ── du 파서 ────────────────────────────────────────────────────────────

def test_parse_du_total_takes_the_last_line_number():
    assert retention.parse_du_total("1234\t/a\n") == 1234
    assert retention.parse_du_total("") is None
    assert retention.parse_du_total("x\t/a\n") is None


def test_parse_du_tree_maps_paths():
    out = "10\t/r/a/b\n30\t/r/a\n5\t/r/c d\n40\t/r\n"
    assert retention.parse_du_tree(out) == {"/r/a/b": 10, "/r/a": 30, "/r/c d": 5, "/r": 40}


# ── 대장 밖 큰 자리 ──────────────────────────────────────────────────────

def test_unlisted_subtracts_ledger_and_reports_each_byte_once():
    tree = {"/r": 100 * GB, "/r/a": 60 * GB, "/r/a/b": 30 * GB, "/r/a/b/c": 25 * GB,
            "/r/l": 25 * GB, "/r/l/x": 20 * GB, "/r/s": 5 * GB}
    got = retention.unlisted(tree, {"/r/l": 25 * GB}, 20 * GB)
    # 깊은 쪽부터: /r/a/b/c 잔여 25 보고 → /r/a/b 잔여 30-25=5(미달) → /r/a 잔여 60-30=... 가 아니라
    # 60-25(이미 보고한 바이트)=35 보고 → /r 잔여 100-60-25(대장)-0=15(미달). 대장 자리와 그 아래는 후보가 아니다.
    assert got == [("/r/a", 35 * GB), ("/r/a/b/c", 25 * GB)]
    assert sum(b for _p, b in got) <= tree["/r"] - 25 * GB


def test_unlisted_ledger_deeper_than_scan_is_subtracted_from_its_ancestor():
    tree = {"/r": 50 * GB, "/r/a": 45 * GB}
    # /r/a 잔여 45-30=15, /r 잔여 50-30=20 — 문턱 21 이면 아무것도 안 넘는다
    assert retention.unlisted(tree, {"/r/a/deep/x": 30 * GB}, 21 * GB) == []
    assert retention.unlisted(tree, {}, 20 * GB) == [("/r/a", 45 * GB)]


def test_unlisted_nested_ledger_places_count_once():
    tree = {"/r": 60 * GB, "/r/l": 50 * GB, "/r/l/m": 40 * GB}
    assert retention.unlisted(tree, {"/r/l": 50 * GB, "/r/l/m": 40 * GB}, 5 * GB) == [("/r", 10 * GB)]


# ── 주간 증가 ──────────────────────────────────────────────────────────

def _rnd(ts, **sizes):
    return {"ts": ts, "places": {k: {"bytes": v} for k, v in sizes.items()}}


def test_weekly_growth_needs_a_round_a_week_old():
    now = 100 * DAY
    assert retention.weekly_growth([_rnd(now - 3 * DAY, a=1), _rnd(now, a=5)], "a") is None
    rounds = [_rnd(now - 9 * DAY, a=1), _rnd(now - 8 * DAY, a=2), _rnd(now - 6 * DAY, a=3), _rnd(now, a=10)]
    assert retention.weekly_growth(rounds, "a") == 8
    assert retention.weekly_growth(rounds, "zz") is None
    assert retention.weekly_growth([], "a") is None


# ── 판정 ──────────────────────────────────────────────────────────────

def _m(bytes_=1, oldest=0.0, exists=True, partial=False):
    return {"bytes": bytes_, "oldest_days": oldest, "exists": exists, "partial": partial, "err": ""}


def test_judge_over_by_size_and_age():
    p = _place(max_gb=10, max_age_days=5)
    assert retention.judge(p, _m(11 * GB), None, 0)["status"] == "over"
    assert retention.judge(p, _m(1, oldest=6.5), None, 0)["status"] == "over"
    v = retention.judge(p, _m(1, oldest=5.9), None, 0)
    assert v["status"] == "ok" and v["size_ok"] is True
    assert retention.judge(p, _m(None), None, 0)["size_ok"] is None
    assert retention.judge(p, _m(None, exists=False), None, 0)["size_ok"] is True


def test_judge_job_states():
    now = 1000 * DAY
    p = _place(runner="batch:j", stale_days=3)
    job = {"enabled": True, "last_at": now - DAY, "last_ok": True, "detail": ""}
    assert retention.judge(p, _m(), job, now)["status"] == "ok"
    assert retention.judge(p, _m(), dict(job, enabled=False), now)["status"] == "job_off"
    assert retention.judge(p, _m(), dict(job, last_ok=False), now)["status"] == "job_failed"
    assert retention.judge(p, _m(), dict(job, last_at=now - 4 * DAY), now)["status"] == "job_stale"
    assert retention.judge(p, _m(), dict(job, last_at=None, last_ok=None), now)["status"] == "job_stale"
    assert retention.judge(p, _m(), None, now)["status"] == "job_off"
    # 크기 초과가 잡 상태보다 앞선다
    p2 = _place(runner="batch:j", max_gb=1)
    assert retention.judge(p2, _m(2 * GB), dict(job, enabled=False), now)["status"] == "over"


def test_judge_without_runner_has_no_job_verdict():
    v = retention.judge(_place(), _m(), None, 0)
    assert v["job_ok"] is None and v["status"] == "ok"


def test_batch_brief_becomes_job_view():
    j = retention.brief_job_view({"id": 7, "name": "잡", "enabled": True, "last_at": "2026-12-01T03:50:00",
                                  "last_ok": True, "last_detail": "측정 시작"})
    assert j["href"] == "/batch" and j["enabled"] is True and j["name"] == "잡"
    assert isinstance(j["last_at"], (int, float))


def _stamps(table):
    """{(유닛, 속성): epoch|None} 대역."""
    return lambda unit, prop: table.get((unit, prop))


def test_unit_job_view_reads_timer_result_and_last_run(monkeypatch):
    seen = {}

    def status(unit):
        seen[unit] = 1
        return {"active_state": "active", "result": "success", "exit_status": 0}
    j = retention.unit_job_view("backup-state.service", status=status, stamp=_stamps({
        ("backup-state.service", "ExecMainExitTimestamp"): 1234,
        ("backup-state.timer", "LastTriggerUSec"): 1000}))
    assert seen == {"backup-state.service": 1, "backup-state.timer": 1}
    assert (j["enabled"], j["last_ok"], j["last_at"], j["href"]) == (True, True, 1234, "/infra/check")
    assert j["last_unknown"] is False
    j = retention.unit_job_view("x.service", status=lambda u: None if u.endswith(".timer") else
                                {"active_state": "failed", "result": "exit-code", "exit_status": 1},
                                stamp=_stamps({}))
    assert j["enabled"] is True and j["last_ok"] is False
    assert retention.unit_job_view("x.service", status=lambda u: None, stamp=_stamps({})) is None


_ACTIVE = {"active_state": "active", "result": "success", "exit_status": 0}


def _unit_verdict(stamps, timer_state="active", now=1000 * DAY):
    def status(unit):
        return dict(_ACTIVE, active_state=timer_state) if unit.endswith(".timer") else dict(_ACTIVE)
    job = retention.unit_job_view("u.service", status=status, stamp=_stamps(stamps))
    return retention.judge(_place(runner="unit:u.service", stale_days=3), _m(), job, now), job


def test_unit_after_reboot_uses_the_timer_trigger():
    """재부팅이 서비스의 `ExecMainExitTimestamp` 를 지운다 — Persistent 타이머의 마지막 발동이 남는다."""
    now = 1000 * DAY
    v, job = _unit_verdict({("u.timer", "LastTriggerUSec"): now - DAY}, now=now)
    assert v["status"] == "ok" and job["last_at"] == now - DAY


def test_unit_with_no_readable_last_run_is_unknown_not_stale():
    v, job = _unit_verdict({})
    assert job["last_unknown"] is True and v["status"] == "ok" and v["job_ok"] is True
    assert "마지막 실행 모름" in v["job_why"]


def test_unit_with_an_old_readable_run_is_still_stale():
    now = 1000 * DAY
    v, _job = _unit_verdict({("u.timer", "LastTriggerUSec"): now - 5 * DAY,
                             ("u.service", "ExecMainExitTimestamp"): None}, now=now)
    assert v["status"] == "job_stale"


def test_unit_with_inactive_timer_is_off_even_when_last_run_unknown():
    v, _job = _unit_verdict({}, timer_state="inactive")
    assert v["status"] == "job_off"


def test_unit_timestamp_parses_unix_timestamp():
    calls = []

    def run(argv, timeout):
        calls.append(argv)
        return 0, "ExecMainExitTimestamp=@1796324432\n", ""
    assert _REAL_UNIT_TIMESTAMP("a.service", "ExecMainExitTimestamp", run=run) == 1796324432
    assert "--timestamp=unix" in calls[0] and "--property=ExecMainExitTimestamp" in calls[0]
    assert _REAL_UNIT_TIMESTAMP("a.timer", "LastTriggerUSec",
                                run=lambda a, timeout: (0, "LastTriggerUSec=@77\n", "")) == 77
    for out in ((0, "ExecMainExitTimestamp=\n", ""), (1, "", "Unknown option --timestamp"),
                (None, "", "시간 초과"), (0, "ExecMainExitTimestamp=Thu 2026-12-03 04:00:00 KST\n", "")):
        assert _REAL_UNIT_TIMESTAMP("a.service", "ExecMainExitTimestamp", run=lambda a, timeout, o=out: o) is None
    assert retention.unit_timestamp("a.service", "ExecMainExitTimestamp") is None  # conftest 스텁


# ── 측정 ──────────────────────────────────────────────────────────────

class FakeDu:
    """`du` 대역 — 경로별 (rc, stdout, stderr). 부른 argv 를 남긴다."""

    def __init__(self, table):
        self.table = table
        self.calls = []

    def __call__(self, argv, timeout):
        self.calls.append(argv)
        return self.table.get(argv[-1], (0, "", ""))


def test_measure_place_sizes_entries_age_and_partial(tmp_path):
    a = tmp_path / "a"
    a.mkdir()
    (a / "old").write_text("x")
    (a / "new").write_text("y")
    now = time.time()
    os.utime(a / "old", (now - 10 * DAY, now - 10 * DAY))
    b = tmp_path / "b"
    b.mkdir()
    du = FakeDu({str(a): (0, f"2000\t{a}\n", ""),
                 str(b): (1, f"500\t{b}\n", f"du: cannot read directory '{b}/s': Permission denied\n")})
    pl = [_place("a", path=str(a)), _place("b", path=str(b)), _place("c", path=str(tmp_path / "없음"))]
    rec = retention.measure(pl, {"roots": [], "depth": 3, "min_bytes": GB, "timeout": 60}, now=now, run=du)
    pa, pb, pc = rec["places"]["a"], rec["places"]["b"], rec["places"]["c"]
    assert (pa["bytes"], pa["entries"], pa["exists"], pa["partial"]) == (2000, 2, True, False)
    assert 9.9 < pa["oldest_days"] < 10.1
    assert pb["bytes"] == 500 and pb["partial"] is True and "Permission denied" in pb["err"]
    assert pc["exists"] is False and pc["bytes"] is None
    assert ["du", "-sx", "--block-size=1", str(a)] in du.calls
    assert rec["ts"] == int(now) and rec["at"] and "took_sec" in rec
    assert isinstance(rec["df"], list) and rec["df"] and {"path", "pct", "used", "size"} <= set(rec["df"][0])


def test_measure_timeout_marks_place_partial(tmp_path):
    def du(argv, timeout):
        return None, "", "시간 초과"
    rec = retention.measure([_place("a", path=str(tmp_path))], {"roots": [], "depth": 3, "min_bytes": GB,
                                                                "timeout": 60}, now=time.time(), run=du)
    assert rec["places"]["a"]["bytes"] is None and rec["places"]["a"]["partial"] is True


def test_measure_scans_roots_for_unlisted_and_marks_partial_roots(tmp_path):
    r = tmp_path / "r"
    (r / "big").mkdir(parents=True)
    (r / "led").mkdir()
    tree = f"{30 * GB}\t{r}/big\n{25 * GB}\t{r}/led\n{56 * GB}\t{r}\n"
    du = FakeDu({str(r / "led"): (0, f"{25 * GB}\t{r}/led\n", ""),
                 str(r): (1, tree, "du: cannot read directory 'x': Permission denied\n")})
    rec = retention.measure([_place("led", path=str(r / "led"))],
                            {"roots": [str(r)], "depth": 3, "min_bytes": 20 * GB, "timeout": 60},
                            now=time.time(), run=du)
    assert rec["unlisted"] == [{"path": f"{r}/big", "bytes": 30 * GB}]
    assert rec["scan"] == [{"root": str(r), "partial": True, "err": "du: cannot read directory 'x': Permission denied"}]
    assert ["du", "-x", "--block-size=1", "--max-depth=3", str(r)] in du.calls
    assert rec["roots"] == [str(r)]


def test_measure_never_reports_a_scan_root_and_skips_nested_roots(tmp_path):
    r = tmp_path / "r"
    (r / "in").mkdir(parents=True)
    tree = f"{5 * GB}\t{r}/in\n{80 * GB}\t{r}\n"
    du = FakeDu({str(r): (0, tree, "")})
    rec = retention.measure([], {"roots": [str(r), str(r / "in")], "depth": 3, "min_bytes": 20 * GB,
                                 "timeout": 60}, now=time.time(), run=du)
    assert rec["unlisted"] == []                                # 뿌리 자신(잔여 75GB)은 자리가 아니다
    assert [c[-1] for c in du.calls] == [str(r)]                # 안에 든 뿌리는 따로 안 훑는다
    assert rec["roots"] == [str(r)]


def _members_place(parent, fn, **kw):
    return retention.make_place("m", {"label": "m", "path": str(parent), "members": fn, **kw}, source="core")


def test_members_measured_as_one_place(tmp_path):
    for n in ("i1", "i2", "other"):
        (tmp_path / n).mkdir()
    now = time.time()
    os.utime(tmp_path / "i1", (now - 9 * DAY, now - 9 * DAY))
    os.utime(tmp_path / "i2", (now - 2 * DAY, now - 2 * DAY))
    os.utime(tmp_path / "other", (now - 90 * DAY, now - 90 * DAY))       # 항목이 아니라 나이에 안 든다
    m = [str(tmp_path / "i1"), str(tmp_path / "i2")]
    argv = ["du", "-sxc", "--block-size=1", "--", *m]
    du = FakeDu({m[-1]: (0, f"300\t{m[0]}\n700\t{m[1]}\n1000\ttotal\n", "")})
    rec = retention.measure([_members_place(tmp_path, lambda: m)], {"roots": [], "timeout": 60}, now=now, run=du)
    row = rec["places"]["m"]
    assert du.calls == [argv]
    assert row["bytes"] == 1000 and row["entries"] == 2 and row["err"] == "" and row["exists"] is True
    assert row["oldest_days"] == 9.0


def test_members_do_not_hide_siblings_from_unlisted(tmp_path):
    for n in ("i1", "other"):
        (tmp_path / n).mkdir()
    m = [str(tmp_path / "i1")]
    tree = f"{25 * GB}\t{tmp_path}/i1\n{30 * GB}\t{tmp_path}/other\n{56 * GB}\t{tmp_path}\n"
    du = FakeDu({m[0]: (0, f"{25 * GB}\t{m[0]}\n{25 * GB}\ttotal\n", ""), str(tmp_path): (0, tree, "")})
    rec = retention.measure([_members_place(tmp_path, lambda: m)],
                            {"roots": [str(tmp_path)], "depth": 3, "min_bytes": 20 * GB, "timeout": 60},
                            now=time.time(), run=du)
    assert rec["unlisted"] == [{"path": f"{tmp_path}/other", "bytes": 30 * GB}]


def test_members_deeper_than_scan_are_subtracted_from_their_ancestor(tmp_path):
    for n in ("i1", "i2"):
        (tmp_path / "c" / n).mkdir(parents=True)
    m = [str(tmp_path / "c" / "i1"), str(tmp_path / "c" / "i2")]
    tree = f"{40 * GB}\t{tmp_path}/c\n{40 * GB}\t{tmp_path}\n"
    du = FakeDu({m[-1]: (0, f"{40 * GB}\ttotal\n", ""), str(tmp_path): (0, tree, "")})
    rec = retention.measure([_members_place(tmp_path / "c", lambda: m)],
                            {"roots": [str(tmp_path)], "depth": 1, "min_bytes": 20 * GB, "timeout": 60},
                            now=time.time(), run=du)
    assert rec["unlisted"] == []


def test_members_beside_a_separately_registered_place(tmp_path):
    """한 부모 밑에 훑기에 잡힌 항목·훑기보다 깊은 항목·따로 올린 자리·대장 밖 폴더가 함께 있을 때 대장 밖 폴더만 남는다."""
    for n in ("i1", "sub/i2", "foo", "other"):
        (tmp_path / n).mkdir(parents=True)
    r = str(tmp_path)
    m = [f"{r}/i1", f"{r}/sub/i2"]
    tree = (f"{25 * GB}\t{r}/i1\n{40 * GB}\t{r}/sub\n{50 * GB}\t{r}/foo\n{30 * GB}\t{r}/other\n{145 * GB}\t{r}\n")
    du = FakeDu({m[-1]: (0, f"{25 * GB}\t{m[0]}\n{40 * GB}\t{m[1]}\n{65 * GB}\ttotal\n", ""),
                 f"{r}/foo/": (0, f"{50 * GB}\t{r}/foo\n", ""), r: (0, tree, "")})
    rec = retention.measure([_members_place(tmp_path, lambda: m), _place("foo", path=f"{r}/foo/")],
                            {"roots": [r], "depth": 1, "min_bytes": 20 * GB, "timeout": 60}, now=time.time(), run=du)
    assert rec["unlisted"] == [{"path": f"{r}/other", "bytes": 30 * GB}]


def test_live_members_trailing_slash_is_the_same_folder(tmp_path):
    (tmp_path / "i1").mkdir()
    (tmp_path / "i2").symlink_to(tmp_path / "i1")
    p = _members_place(tmp_path, lambda: [f"{tmp_path}/i1", f"{tmp_path}/i1/", f"{tmp_path}/i2/"])
    assert retention.live_members(p) == [f"{tmp_path}/i1"]


def test_members_empty(tmp_path):
    du = FakeDu({})
    rec = retention.measure([_members_place(tmp_path, lambda: [])], {"roots": [], "timeout": 60},
                            now=time.time(), run=du)
    row = rec["places"]["m"]
    assert du.calls == [] and row["bytes"] == 0 and row["entries"] == 0 and row["err"] == ""
    assert row["oldest_days"] is None


def test_members_symlink_skipped(tmp_path):
    (tmp_path / "i1").mkdir()
    (tmp_path / "real").mkdir()
    (tmp_path / "i2").symlink_to(tmp_path / "real")
    m = [str(tmp_path / "i1"), str(tmp_path / "i2"), str(tmp_path / "i3-gone")]
    du = FakeDu({m[0]: (0, f"5\t{m[0]}\n5\ttotal\n", "")})
    rec = retention.measure([_members_place(tmp_path, lambda: m)], {"roots": [], "timeout": 60},
                            now=time.time(), run=du)
    assert du.calls == [["du", "-sxc", "--block-size=1", "--", m[0]]]
    assert rec["places"]["m"]["entries"] == 1 and rec["places"]["m"]["bytes"] == 5


def test_members_raising_breaks_only_that_place(tmp_path):
    (tmp_path / "ok").mkdir()

    def boom():
        raise RuntimeError("glob 실패")

    du = FakeDu({str(tmp_path / "ok"): (0, f"7\t{tmp_path}/ok\n", "")})
    pl = [_members_place(tmp_path, boom), _place("ok", path=str(tmp_path / "ok"))]
    rec = retention.measure(pl, {"roots": [], "timeout": 60}, now=time.time(), run=du)
    assert "glob 실패" in rec["places"]["m"]["err"] and rec["places"]["m"]["bytes"] is None
    assert rec["places"]["ok"]["bytes"] == 7 and rec["places"]["ok"]["err"] == ""


def test_members_row_carries_the_fact_and_the_member_count(tmp_path):
    """부모 경로만 남으면 읽는 쪽이 부모 전체의 크기로 오해한다 — 기록 줄이 「항목 자리」라는 사실과 개수·이름을 든다."""
    for n in ("i1", "i2"):
        (tmp_path / n).mkdir()
    m = [str(tmp_path / "i1"), str(tmp_path / "i2")]
    du = FakeDu({m[-1]: (0, f"1\t{m[0]}\n2\t{m[1]}\n3\ttotal\n", ""), str(tmp_path / "w"): (0, "4\t/x\n", "")})
    (tmp_path / "w").mkdir()
    rec = retention.measure([_members_place(tmp_path, lambda: m), _place("w", path=str(tmp_path / "w"))],
                            {"roots": [], "timeout": 60}, now=time.time(), run=du)
    assert rec["places"]["m"]["members"] == 2 and rec["places"]["m"]["label"] == "m"
    assert "members" not in rec["places"]["w"]                  # 보통 자리 줄은 그대로다
    empty = retention.measure([_members_place(tmp_path, lambda: [])], {"roots": [], "timeout": 60},
                              now=time.time(), run=FakeDu({}))
    assert empty["places"]["m"]["members"] == 0


def test_top_places_marks_members_rows_and_tolerates_old_rows():
    last = {"ts": 100, "places": {
        "m": {"path": "/h/.cache", "bytes": 300, "members": 4, "label": "캐시 항목"},
        "old": {"path": "/h/.cache", "bytes": 200},               # 필드가 없던 때의 줄
        "w": {"path": "/h/w", "bytes": 100}}, "unlisted": []}
    _last, items = retention.top_places([last], 5)
    by = {it["key"]: it for it in items}
    assert by["m"]["members"] == 4 and by["m"]["label"] == "캐시 항목" and by["m"]["path"] == "/h/.cache"
    assert "members" not in by["old"] and "members" not in by["w"]


def test_members_place_alert_bodies_do_not_present_the_parent_as_the_owner():
    st, out = {}, []
    pl = [_members_place("/h/.cache", lambda: [], max_gb=1, runner="batch:j")]
    rec = {"places": {"m": dict(_m(2 * GB), members=3, label="m")}, "unlisted": [], "scan": []}
    jobs = {"m": {"enabled": False, "last_at": None, "last_ok": None, "detail": ""}}
    retention.apply_alerts(rec, pl, jobs, st, 10, publish=lambda *a: out.append(a))
    assert len(out) == 2
    for _e, _t, body, _a in out:
        assert body.splitlines()[-1] == "/h/.cache 안 3개"


def test_members_place_page_row_says_how_many_inside_the_parent(monkeypatch, tmp_path):
    now = int(time.time())
    (tmp_path / "i1").mkdir()
    pl = [_members_place(tmp_path, lambda: [str(tmp_path / "i1")])]
    monkeypatch.setattr(retention, "_mount_of", lambda p: "/")
    monkeypatch.setattr(retention, "df_row", lambda p: {"path": "/", "pct": 1, "used": 1, "size": 100, "avail": 99})
    monkeypatch.setattr(retention, "places", lambda errors=None: pl)
    monkeypatch.setattr(retention, "job_views", lambda p: {})
    _write_rounds({"ts": now, "at": "2026-12-04T03:50:00+09:00", "took_sec": 1.0,
                   "places": {"m": {"path": str(tmp_path), "bytes": 5, "entries": 1, "oldest_days": 1.0, "exists": True,
                                    "err": "", "partial": False, "members": 1, "label": "m"}},
                   "unlisted": [], "scan": [], "df": []})
    html = retention_page.render(now=now)
    assert f'<span class="sub">{tmp_path} 안 1개</span>' in html
    assert f'<span class="sub">{tmp_path}</span>' not in html


def _tree_under_unreadable_members(tmp_path):
    c = tmp_path / "c"
    for n in ("a", "b"):
        (c / n).mkdir(parents=True)
    (tmp_path / "other").mkdir()
    r = str(tmp_path)
    tree = f"{30 * GB}\t{r}/c/a\n{30 * GB}\t{r}/c/b\n{60 * GB}\t{r}/c\n{30 * GB}\t{r}/other\n{90 * GB}\t{r}\n"
    return c, {r: (0, tree, "")}, {"roots": [r], "depth": 2, "min_bytes": 20 * GB, "timeout": 60}


def test_unreadable_members_do_not_become_unlisted_alerts(tmp_path):
    """항목 목록을 못 읽은 회차엔 그 부모 안 폴더가 대장 밖으로 쏟아져 거짓 알림이 된다 — 그 회차만 뺀다."""
    c, table, scan = _tree_under_unreadable_members(tmp_path)

    def boom():
        raise RuntimeError("glob 실패")

    rec = retention.measure([_members_place(c, boom)], scan, now=time.time(), run=FakeDu(table))
    assert "glob 실패" in rec["places"]["m"]["err"]
    assert rec["unlisted"] == [{"path": f"{tmp_path}/other", "bytes": 30 * GB}]      # 부모 밖 폴더는 그대로 알린다
    r = str(tmp_path)                                           # 작은 항목 여럿이면 부모 자신의 잔여가 그 바이트를 먹는다
    small = {r: (0, f"{5 * GB}\t{r}/c/a\n{5 * GB}\t{r}/c/b\n{40 * GB}\t{r}/c\n{40 * GB}\t{r}\n", "")}
    rec = retention.measure([_members_place(c, boom)], scan, now=time.time(), run=FakeDu(small))
    assert rec["unlisted"] == []
    ok = retention.measure([_members_place(c, lambda: [str(c / "a"), str(c / "b")])], scan,
                           now=time.time(), run=FakeDu(table | {str(c / "b"): (0, f"{60 * GB}\ttotal\n", "")}))
    assert ok["unlisted"] == [{"path": f"{tmp_path}/other", "bytes": 30 * GB}]


def test_site_cannot_set_members(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, '[retention.places.mine]\nlabel = "x"\npath = "/a"\nmembers = "i*"\n')
    errors = []
    pl = retention.merge_places([], [], sitecfg.get("retention.places"), errors)
    assert pl == [] and len(errors) == 1 and "members" in errors[0] and "mine" in errors[0]


def test_members_must_be_callable():
    with pytest.raises(ValueError, match="members"):
        retention.make_place("m", {"label": "m", "path": "/a", "members": ["/a/i1"]}, source="plugin:x")


MOVE_TO = {"name": "HDD", "root": "/mnt/hdd/x", "days": 14, "min_days": 7}


def test_clean_verb_defaults_to_delete_and_move_needs_clean_to():
    base = {"label": "x", "path": "/a"}
    p = retention.make_place("p", base, source="plugin:x")
    assert (p["clean_verb"], p["clean_to"]) == ("지우기", None)
    p = retention.make_place("p", {**base, "clean_verb": "옮기기", "clean_to": MOVE_TO}, source="plugin:x")
    assert (p["clean_verb"], p["clean_to"]) == ("옮기기", MOVE_TO)
    for bad in ({"clean_verb": "보관"}, {"clean_verb": None}, {"clean_verb": "옮기기"}, {"clean_to": MOVE_TO},
                {"clean_verb": "지우기", "clean_to": MOVE_TO}):
        with pytest.raises(ValueError, match="clean_(verb|to)"):
            retention.make_place("p", {**base, **bad}, source="plugin:x")


@pytest.mark.parametrize("bad", [
    "HDD", {}, {**MOVE_TO, "more": 1}, {k: v for k, v in MOVE_TO.items() if k != "min_days"}, {**MOVE_TO, "name": " "},
    {**MOVE_TO, "root": "mnt/hdd"}, {**MOVE_TO, "root": None}, {**MOVE_TO, "days": 14.0}, {**MOVE_TO, "days": True, "min_days": 1},
    {**MOVE_TO, "min_days": 0}, {**MOVE_TO, "min_days": 15}])
def test_clean_to_shape(bad):
    with pytest.raises(ValueError, match="clean_to"):
        retention.make_place("p", {"label": "x", "path": "/a", "clean_verb": "옮기기", "clean_to": bad}, source="plugin:x")


def test_site_cannot_set_clean_verb_or_to():
    errors = []
    pl = retention.merge_places([], [], {"mine": {"label": "x", "path": "/a", "clean_verb": "옮기기", "clean_to": MOVE_TO},
                                         "deleting": {"label": "x", "path": "/a", "clean_verb": "지우기"}}, errors)
    assert pl == [] and len(errors) == 2 and "clean_verb" in errors[0] and "clean_verb" in errors[1]
    core = retention.make_place("p", {"label": "x", "path": "/a"}, source="core")
    got = retention.merge_places([core], [], {"p": {"clean_verb": "옮기기", "clean_to": MOVE_TO}}, errors)
    assert got[0]["clean_verb"] == "지우기" and got[0]["site_ignored"] == ["clean_to", "clean_verb"]


def test_disk_groups_members_place_follows_its_members_not_the_parent(tmp_path):
    (tmp_path / "i1").mkdir()
    full = _members_place(tmp_path, lambda: [str(tmp_path / "i1")])
    empty = retention.make_place("e", {"label": "e", "path": str(tmp_path), "members": lambda: []}, source="core")
    groups = retention_page.disk_groups([full, empty], time.time())
    assert [(g["mount"] is None, [p["key"] for p in g["places"]]) for g in groups] == [(False, ["m"]), (True, ["e"])]


def test_age_filter_measures_only_entries_the_runner_ages_and_counts_the_rest(tmp_path):
    a = tmp_path / "arc"
    a.mkdir()
    now = time.time()
    for name, age, meta in (("aged", 3, True), ("nometa", 50, False)):
        d = a / name
        d.mkdir()
        if meta:
            (d / "meta.json").write_text("{}")
        os.utime(d, (now - age * DAY, now - age * DAY))
    p = retention.make_place("arc", {"label": "x", "path": str(a), "max_age_days": 5,
                                     "age_filter": lambda q: os.path.isfile(os.path.join(q, "meta.json")),
                                     "age_filter_why": "meta.json 없음"}, source="core")
    rec = retention.measure([p], {"roots": [], "depth": 3, "min_bytes": GB, "timeout": 60}, now=now,
                            run=FakeDu({str(a): (0, f"10\t{a}\n", "")}))
    m = rec["places"]["arc"]
    assert 2.9 < m["oldest_days"] < 3.1 and m["entries"] == 2 and m["age_skipped"] == 1
    assert retention.judge(p, m, None, now)["status"] == "ok"
    line = "\n".join(retention.summary(rec, [p], {}, now))
    assert "나이 판정 밖 1개 — meta.json 없음" in line


def test_age_filter_is_core_only():
    for src in ("site", "plugin:x"):
        with pytest.raises(ValueError):
            retention.make_place("a", {"label": "x", "path": "/a", "age_filter": lambda q: True}, source=src)


def test_hand_made_archive_folders_without_meta_stay_out_of_the_age_verdict(tmp_path, monkeypatch):
    """6-3 — 손으로 만든 보관 폴더(meta.json 없음, 실제로 셋 있다)는 `worktree_archive.prune` 이 영영 안 지우니 나이 셈과 상한
    판정에서 빠지고 「나이 판정 밖 N개」로 센다. 핵심 `worktree-archive` 줄과 실제 거르개로 끝까지 잰다."""
    import worktree_archive
    a = tmp_path / "arc"
    a.mkdir()
    now = time.time()
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(a))
    for name, age, meta in (("2026-12-13-fresh", 1, True), ("2026-10-06-hand", 72, False),
                            ("2026-11-21-hand", 26, False), ("2026-12-08-hand", 9, False)):
        d = a / name
        d.mkdir()
        if meta:
            # 오늘 기준 — 날짜를 박으면 보존 기간(`PRUNE_DAYS`)이 지난 날부터 아래 prune 이 이 폴더를 지워 진다(이슈 #20578)
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - age * DAY))
            (d / "meta.json").write_text(json.dumps({"archived_at": stamp}))
        os.utime(d, (now - age * DAY, now - age * DAY))
    p = {x["key"]: x for x in retention.core_places()}["worktree-archive"]
    rec = retention.measure([p], {"roots": [], "depth": 3, "min_bytes": GB, "timeout": 60}, now=now,
                            run=FakeDu({str(a): (0, f"10\t{a}\n", "")}))
    m = rec["places"]["worktree-archive"]
    assert m["entries"] == 4 and m["age_skipped"] == 3 and 0.9 < m["oldest_days"] < 1.1
    assert retention.judge(p, m, None, now)["size_ok"] is True
    assert "나이 판정 밖 3개 — meta.json 없음" in "\n".join(retention.summary(rec, [p], {}, now))
    assert worktree_archive.prune() == 0 and len(list(a.iterdir())) == 4      # 지우지도 않는다


def test_worktree_archive_place_ages_only_dirs_with_readable_meta(tmp_path):
    """핵심 `worktree-archive` 줄의 거르개는 실행기(`worktree_archive.prune`)와 같은 판정 — archived_at 을 읽을
    수 있는 백업만 나이로 지운다."""
    p = {x["key"]: x for x in retention.core_places()}["worktree-archive"]
    good = tmp_path / "g"
    good.mkdir()
    (good / "meta.json").write_text(json.dumps({"archived_at": "2026-12-01T03:00:00"}))
    bad = tmp_path / "b"
    bad.mkdir()
    (bad / "meta.json").write_text("{")
    none = tmp_path / "n"
    none.mkdir()
    assert p["age_filter"](str(good)) is True
    assert p["age_filter"](str(bad)) is False and p["age_filter"](str(none)) is False
    assert "meta.json" in p["age_filter_why"]


def test_df_lists_each_filesystem_once(tmp_path):
    rows = retention.df_rows([str(tmp_path), str(tmp_path / "x"), "/"])
    paths = [r["path"] for r in rows]
    assert len(paths) == len(set(paths)) and "/" in paths
    assert all(0 <= r["pct"] <= 100 for r in rows)


# ── 기록·알림 ──────────────────────────────────────────────────────────

def test_run_measure_writes_jsonl_and_dry_run_writes_nothing(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(retention, "_publish", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(retention, "places", lambda errors=None: [_place("a", path=str(tmp_path), max_gb=1)])
    monkeypatch.setattr(retention, "scan_settings", lambda: {"roots": [], "depth": 3, "min_bytes": GB, "timeout": 9})
    monkeypatch.setattr(retention, "job_views", lambda pl: {})
    du = FakeDu({str(tmp_path): (0, f"{2 * GB}\t{tmp_path}\n", "")})
    rec = retention.run_measure(dry_run=True, now=1000, run=du)
    assert rec["places"]["a"]["bytes"] == 2 * GB
    assert not os.path.exists(config.RETENTION_LOG_PATH) and not os.path.exists(config.RETENTION_STATE_PATH)
    assert sent == []
    retention.run_measure(now=2000, run=du)
    retention.run_measure(now=3000, run=du)
    lines = open(config.RETENTION_LOG_PATH, encoding="utf-8").read().splitlines()
    assert [json.loads(x)["ts"] for x in lines] == [2000, 3000]
    assert len(sent) == 1        # 첫 회차의 초과만 — 같은 상태 반복은 조용하다
    assert retention.last_round()["ts"] == 3000
    assert [r["ts"] for r in retention.read_rounds()] == [2000, 3000]


def test_run_measure_failure_still_leaves_one_line(tmp_path, monkeypatch):
    monkeypatch.setattr(retention, "places", lambda errors=None: (_ for _ in ()).throw(RuntimeError("부서짐")))
    with pytest.raises(RuntimeError):
        retention.run_measure(now=5)
    rec = json.loads(open(config.RETENTION_LOG_PATH, encoding="utf-8").read().splitlines()[-1])
    assert rec["ts"] == 5 and "부서짐" in rec["err"]


def test_apply_alerts_publishes_place_transitions_with_anchor():
    st, out = {}, []
    pl = [_place("a", label="에이", max_gb=1, runner="batch:j")]
    rec = {"places": {"a": _m(2 * GB)}, "unlisted": [], "scan": []}
    jobs = {"a": {"enabled": False, "last_at": None, "last_ok": None, "detail": ""}}
    retention.apply_alerts(rec, pl, jobs, st, 10, publish=lambda *a: out.append(a))
    evs = [(e, anchor) for e, _t, _b, anchor in out]
    assert evs == [("to_fail", "a"), ("to_fail", "a")]
    assert "retention:a:size" in st and "retention:job:batch:j" in st
    assert all(t.startswith("🔴 보관:") for _e, t, _b, _a in out)
    out.clear()
    rec["places"]["a"] = _m(1)
    jobs["a"] = {"enabled": True, "last_at": 10, "last_ok": True, "detail": ""}
    retention.apply_alerts(rec, pl, jobs, st, 20, publish=lambda *a: out.append(a))
    assert [e for e, *_r in out] == ["to_ok", "to_ok"] and out[0][1].startswith("✅ 보관:")


def _job(ok=True, at=10, name="작업 폴더 정리"):
    return {"enabled": True, "name": name, "last_at": at, "last_ok": ok, "detail": "rc 1"}


def _alerts(pl, job, st, now, sizes=None):
    out = []
    rec = {"places": {p["key"]: _m((sizes or {}).get(p["key"], 1)) for p in pl}, "unlisted": [], "scan": []}
    retention.apply_alerts(rec, pl, {p["key"]: job for p in pl}, st, now, publish=lambda *a: out.append(a))
    return out


def test_places_sharing_a_job_get_one_failure_and_one_recovery_notice():
    """이슈 #20601 — 자리 셋이 같은 잡을 쓰면 실패도 복구도 한 통이고 자리 이름은 본문에 선다. 상한 알림은 자리마다 그대로다."""
    pl = [_place(k, label=f"자리{k}", max_gb=1, runner="batch:j") for k in "abc"]
    pl.append(_place("z", label="자리z", runner="unit:z.service"))
    st = {}
    assert _alerts(pl, _job(), st, 10) == []
    out = _alerts(pl, _job(ok=False), st, 20, sizes={"b": 2 * GB, "c": 2 * GB})
    assert [(e, t, a) for e, t, _b, a in out] == [
        ("to_fail", "🔴 보관: 자리b 상한 넘음", "b"), ("to_fail", "🔴 보관: 자리c 상한 넘음", "c"),
        ("to_fail", "🔴 보관: 「작업 폴더 정리」 정리 잡 실패", "a"),
        ("to_fail", "🔴 보관: 자리z 정리 잡 실패", "z")]
    assert out[2][2] == "정리 잡 마지막 실행이 실패했다 — rc 1\n걸린 자리 3곳: 자리a, 자리b, 자리c"
    assert _alerts(pl, _job(ok=False), st, 30, sizes={"b": 2 * GB, "c": 2 * GB}) == []
    out = _alerts(pl, _job(at=40), st, 40, sizes={"b": 2 * GB, "c": 2 * GB})
    assert [(e, t, a) for e, t, _b, a in out] == [
        ("to_ok", "✅ 보관: 「작업 폴더 정리」 정리 잡 정상", "a"), ("to_ok", "✅ 보관: 자리z 정리 잡 정상", "z")]
    assert out[0][2] == "걸렸던 자리 3곳: 자리a, 자리b, 자리c"


def test_shared_job_names_only_the_stale_places_and_recovers_once():
    """`stale_days` 가 자리마다 다르면 걸리는 날이 갈린다 — 먼저 걸린 자리로 한 통, 뒤늦게 걸린 자리는 복구 글에만 더한다."""
    pl = [_place("a", label="가", stale_days=5, runner="batch:j"), _place("b", label="나", stale_days=1, runner="batch:j"),
          _place("c", label="다", stale_days=99, runner="batch:j")]
    st = {}
    out = _alerts(pl, _job(at=0), st, 2 * DAY)
    assert len(out) == 1 and out[0][1].endswith("정리 잡 오래 안 돎") and out[0][3] == "b"
    assert out[0][2].splitlines()[-1] == "걸린 자리 1곳: 나"
    assert _alerts(pl, _job(at=0), st, 6 * DAY) == []
    out = _alerts(pl, _job(at=7 * DAY), st, 7 * DAY)
    assert [(e, a) for e, _t, _b, a in out] == [("to_ok", "b")]         # 실패 알림과 같은 주소 — retract 가 짝짓는다
    assert out[0][2] == "걸렸던 자리 2곳: 나, 가"


def test_missing_shared_job_is_one_notice_named_by_its_key():
    pl = [_place(k, runner="batch:j") for k in "ab"]
    out = _alerts(pl, None, {}, 10)
    assert len(out) == 1 and out[0][1] == "🔴 보관: 「j」 정리 잡 꺼짐"


def test_old_per_place_job_state_moves_to_the_job_without_a_second_notice():
    pl = [_place(k, label=k, runner="batch:j") for k in "ab"]
    st = {"retention:a:job": {"status": "ok", "since": 1}, "retention:b:job": {"status": "fail", "since": 2}}
    assert _alerts(pl, _job(ok=False), st, 10) == []
    assert "retention:a:job" not in st and "retention:b:job" not in st
    out = _alerts(pl, _job(), st, 20)
    assert [(e, a) for e, _t, _b, a in out] == [("to_ok", "b")]


def test_apply_alerts_groups_unlisted_into_one_notice_each_way():
    st, out = {}, []
    rec = {"places": {}, "unlisted": [{"path": "/r/a", "bytes": 30 * GB}, {"path": "/r/b", "bytes": 21 * GB}],
           "scan": [{"root": "/r", "partial": False, "err": ""}]}
    retention.apply_alerts(rec, [], {}, st, 1, publish=lambda *a: out.append(a))
    assert len(out) == 1 and out[0][0] == "to_fail" and out[0][3] == "unlisted"
    assert "/r/a" in out[0][2] and "/r/b" in out[0][2] and "2곳" in out[0][1]
    out.clear()
    retention.apply_alerts(rec, [], {}, st, 2, publish=lambda *a: out.append(a))
    assert out == []
    rec["unlisted"] = [{"path": "/r/a", "bytes": 30 * GB}]
    retention.apply_alerts(rec, [], {}, st, 3, publish=lambda *a: out.append(a))
    assert len(out) == 1 and out[0][0] == "to_ok" and "/r/b" in out[0][2]
    assert "retention:unlisted:/r/b" not in st and "retention:unlisted:/r/a" in st


def test_apply_alerts_keeps_unlisted_keys_of_roots_that_were_not_scanned():
    st = {"retention:unlisted:/q/a": {"status": "fail", "since": 1}}
    out = []
    retention.apply_alerts({"places": {}, "unlisted": [], "scan": [{"root": "/q", "partial": True,
                                                                     "err": "시간 초과", "timeout": True}]},
                           [], {}, st, 2, publish=lambda *a: out.append(a))
    assert out == [] and "retention:unlisted:/q/a" in st


def test_apply_alerts_drops_unlisted_keys_outside_configured_roots_silently():
    st = {"retention:unlisted:/gone/a": {"status": "fail", "since": 1}}
    out = []
    retention.apply_alerts({"places": {}, "unlisted": [], "scan": [], "roots": ["/r"]}, [], {}, st, 2,
                           publish=lambda *a: out.append(a))
    assert out == [] and st == {}


def test_run_measure_still_alerts_when_the_record_cannot_be_written(tmp_path, monkeypatch, capsys):
    sent = []
    monkeypatch.setattr(retention, "_publish", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(retention, "places", lambda errors=None: [_place("a", path=str(tmp_path), max_gb=1)])
    monkeypatch.setattr(retention, "scan_settings", lambda: {"roots": [], "depth": 3, "min_bytes": GB, "timeout": 9})
    monkeypatch.setattr(retention, "job_views", lambda pl: {})

    def boom(rec):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(retention, "_append", boom)
    retention.run_measure(now=10, run=FakeDu({str(tmp_path): (0, f"{2 * GB}\t{tmp_path}\n", "")}))
    assert len(sent) == 1 and "기록을 못 썼다" in capsys.readouterr().err


def test_publish_shape(monkeypatch):
    got = []
    monkeypatch.setattr(retention.notify, "emit_detail", lambda kind, title, **k: got.append((kind, title, k)) or (True, ""))
    retention._publish("to_fail", "🔴 보관: x", "본문", "a")
    kind, _t, k = got[0]
    assert kind == "watch_fail" and k["url"] == f"{config.OPS_SVC_BASE}/retention#a"
    assert (k["prio"], k["tags"], k["actions"]) == (4, ["warning"], [])
    retention._publish("to_ok", "✅ 보관: x", "본문", "a")
    assert got[1][0] == "watch_ok"


def test_anchor_for_paths_is_safe():
    a = retention.anchor_for_path("/srv/u/.cache/큰 자리")
    assert a.startswith("u-") and all(c.isalnum() or c in "-_" for c in a)


# ── 배치 ──────────────────────────────────────────────────────────────

def test_catalog_has_the_measure_job_seeded_enabled_at_a_free_slot():
    item = batch.CATALOG["retention-measure"]
    assert (item["action"], item["run"], item["name"]) == ("command", "retention_measure", "보관 자리 크기 재기")
    assert item.get("seed_enabled", True) is True
    assert item["seed"] == [("*", "03:50")]
    assert batch.RUNNERS["retention_measure"] is retention.run_batch


def test_run_batch_spawns_a_detached_unit_and_returns(monkeypatch):
    calls = []

    def run(argv, **k):
        calls.append(argv)

        class P:
            returncode = 0
            stdout = "inactive\n" if "is-active" in argv else ""
            stderr = ""
        return P()
    monkeypatch.setattr(retention.subprocess, "run", run)
    ok, line = retention.run_batch()
    assert ok and "측정" in line
    spawn = [a for a in calls if a[0] == "systemd-run"][0]
    assert f"--unit={retention.UNIT}" in spawn and "--collect" in spawn
    assert spawn[-2:] == ["retention.py", "measure"] or spawn[-2].endswith("retention.py")
    assert spawn[-1] == "measure"


def test_job_briefs_reads_job_rows_and_last_run(tmp_path):
    import tracker
    conn = tracker.connect()
    try:
        batch.ensure_catalog_jobs(conn)
        jid = tracker.batch_job_by_key(conn, "retention-measure")["id"]
        tracker.batch_mark_run(conn, jid, None, "2026-12-04 03:50", True, "측정 시작")
    finally:
        conn.close()
    got = batch.job_briefs(["retention-measure", "없는-잡"])
    assert set(got) == {"retention-measure"}
    b = got["retention-measure"]
    assert b["enabled"] is True and b["last_ok"] is True and b["last_detail"] == "측정 시작" and b["last_at"]
    assert b["name"] == "보관 자리 크기 재기" and b["id"] == jid


# ── 자체 점검 ──────────────────────────────────────────────────────────

def test_selfcheck_measure_check_pure():
    now = 100 * DAY
    assert selfcheck.check_retention_measure(None, False, now, 2 * DAY) is None
    # 잡이 아직 안 돌았거나 막 돌았으면 첫 회차를 기다린다 — 배포 당일에 울지 않는다
    assert selfcheck.check_retention_measure(None, True, now, 2 * DAY) is None
    assert selfcheck.check_retention_measure(None, True, now, 2 * DAY, job_last_at=now - 3600) is None
    assert selfcheck.check_retention_measure(None, True, now, 2 * DAY, job_last_at=now - 7 * 3600)["ok"] is False
    assert selfcheck.check_retention_measure(None, False, now, 2 * DAY, job_last_at=now - 7 * 3600) is None
    assert selfcheck.check_retention_measure(now - 3 * DAY, True, now, 2 * DAY)["ok"] is False
    r = selfcheck.check_retention_measure(now - DAY, False, now, 2 * DAY)
    assert r["ok"] is True and r["name"] == "retention_measure"


def test_selfcheck_gather_includes_measure_check_once_records_exist(monkeypatch):
    now = int(time.time())
    monkeypatch.setattr(state_backup, "latest", lambda *a, **k: None)
    names = [c["name"] for c in selfcheck.gather(now)]
    assert "retention_measure" not in names           # 기록도 켜진 잡도 없다 — 점검이 서지 않는다
    os.makedirs(config.RETENTION_DIR, exist_ok=True)
    with open(config.RETENTION_LOG_PATH, "w", encoding="utf-8") as f:
        f.write(json.dumps({"ts": now - 3 * DAY, "places": {}}) + "\n")
    res = [c for c in selfcheck.gather(now) if c["name"] == "retention_measure"]
    assert res and res[0]["ok"] is False


def test_selfcheck_inputs_do_not_rebuild_the_ledger(monkeypatch):
    monkeypatch.setattr(retention, "places", lambda errors=None: (_ for _ in ()).throw(AssertionError("대장")))
    monkeypatch.setattr(retention, "core_places", lambda: (_ for _ in ()).throw(AssertionError("대장")))
    assert retention.selfcheck_inputs() == (None, False, None)


def test_run_batch_keeps_one_old_log_when_it_grows(monkeypatch):
    os.makedirs(config.RETENTION_DIR, exist_ok=True)
    log = os.path.join(config.RETENTION_DIR, "measure.log")
    with open(log, "w") as f:
        f.write("x" * (retention.LOG_MAX_BYTES + 1))

    def run(argv, **k):
        class P:
            returncode = 0
            stdout = "inactive\n"
            stderr = ""
        return P()
    monkeypatch.setattr(retention.subprocess, "run", run)
    retention.run_batch()
    assert not os.path.exists(log) and os.path.getsize(log + ".1") > retention.LOG_MAX_BYTES


def test_conftest_isolates_retention_paths():
    home = os.path.expanduser("~/.watchdog")
    assert not config.RETENTION_DIR.startswith(home)
    assert not config.RETENTION_STATE_PATH.startswith(home)


# ── 등록부 ──────────────────────────────────────────────────────────────

def test_reg_retention_validates_and_rejects_duplicates():
    reg = plugin_registry.Reg("pp")
    reg.retention("jobs-tmp", {"label": "잡 임시", "path": "/a", "runner": "batch:jobs-tmp-sweep"})
    with pytest.raises(ValueError):
        reg.retention("jobs-tmp", {"label": "x", "path": "/b"})
    with pytest.raises(ValueError):
        reg.retention("x", {"label": "x"})
    assert [k for k, _s in reg.retentions] == ["jobs-tmp"]


def test_retention_check_rejects_core_keys_and_taken_keys():
    with pytest.raises(ValueError):
        plugin_registry._retention_check([("worktree-archive", {"label": "x", "path": "/a"})], [])
    with pytest.raises(ValueError):
        plugin_registry._retention_check([("merge-leftover-z", {"label": "x", "path": "/a"})], [])
    with pytest.raises(ValueError):
        plugin_registry._retention_check([("a", {"label": "x", "path": "/a"})], [("other", "a", {})])
    plugin_registry._retention_check([("a", {"label": "x", "path": "/a"})], [])


def test_load_all_collects_plugin_places_into_the_ledger(tmp_path):
    d = tmp_path / "plugins" / "pp"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(
        "def register(reg):\n"
        "    reg.retention('pp-cache', {'label': '캐시', 'path': '/tmp/pp-cache', 'max_gb': 2})\n",
        encoding="utf-8")
    import routes
    host = plugin_registry.Host(route=lambda p, n: None, tables={"GET": routes.Registry(), "POST": routes.Registry()},
                                check_menu=lambda i: None, add_menu=lambda i: None,
                                register_sinks=lambda p: None, providers={})
    res = plugin_registry.load_all(host, plugins_dir=str(tmp_path / "plugins"), env={}, configured=None)
    assert [r.state for r in res] == ["loaded"]
    by = {p["key"]: p for p in retention.places()}
    assert by["pp-cache"]["source"] == "plugin:pp" and by["pp-cache"]["max_gb"] == 2


def test_a_bad_place_is_caught_when_the_console_loads_and_when_the_ledger_is_built(tmp_path):
    """콘솔 밖 싣기는 자리 검사를 `retention` 종류를 넣을 때까지 미룬다 — 다른 종류만 읽는 프로세스는 걸리지 않는다."""
    d = tmp_path / "plugins" / "badplace"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(
        "def register(reg):\n"
        "    reg.retention('bad-cache', {'label': '캐시', 'path': '/tmp/bad-cache', 'disposal': '버리기'})\n",
        encoding="utf-8")
    at = str(tmp_path / "plugins")
    assert ("badplace", "ticks") in plugin_registry.load_headless(("ticks",), env={}, plugins_dir=at)
    assert plugin_registry.load_headless(("retention",), env={}, plugins_dir=at) == []
    assert "disposal" in plugin_registry.HEADLESS_FAILED[("badplace", "retention")]
    assert not [k for _p, k, _s in plugin_registry.RETENTIONS if k == "bad-cache"]
    console = tmp_path / "console" / "badconsole"          # 콘솔의 싣기는 지금처럼 등록 때 재서 그 플러그인을 끈다
    console.mkdir(parents=True)
    (console / "plugin.py").write_text((d / "plugin.py").read_text(encoding="utf-8"), encoding="utf-8")
    import routes
    host = plugin_registry.Host(route=lambda p, n: None, tables={"GET": routes.Registry(), "POST": routes.Registry()},
                                check_menu=lambda i: None, add_menu=lambda i: None,
                                register_sinks=lambda p: None, providers={})
    res = plugin_registry.load_all(host, plugins_dir=str(tmp_path / "console"), env={}, configured=None)
    assert [r.state for r in res] == ["failed"] and "disposal" in res[0].reason


def test_retention_is_a_headless_kind():
    assert "retention" in plugin_registry.HEADLESS_KINDS


# ── 화면 ──────────────────────────────────────────────────────────────

def _write_rounds(*recs):
    os.makedirs(config.RETENTION_DIR, exist_ok=True)
    with open(config.RETENTION_LOG_PATH, "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def test_page_without_records_says_so(monkeypatch):
    monkeypatch.setattr(retention, "job_views", lambda pl: {})
    html = retention_page.render(now=1000)
    assert "측정 기록이 아직 없다" in html


def test_page_rows_have_anchors_chips_and_constants(monkeypatch, tmp_path):
    now = int(time.time())
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    pa, pb = str(tmp_path / "a"), str(tmp_path / "b")
    pl = [retention.make_place("a", {"label": "에이", "path": pa, "max_gb": 1, "consts": [("m.K", 14)],
                                     "note": "sudo 가 필요하다", "runner": "batch:j", "age_filter": lambda q: True,
                                     "age_filter_why": "거른 까닭"}, source="core"),
          _place("b", label="비", path=pb, runner="unit:x.service")]
    # 디스크는 측정 기록이 아니라 화면을 열 때 읽는다(GET 의 df_row) — 두 자리 모두 `/` 위다
    monkeypatch.setattr(retention, "_mount_of", lambda p: "/")
    monkeypatch.setattr(retention, "df_row", lambda p: {"path": "/", "pct": 61, "used": 61 * GB, "size": 100 * GB,
                                                        "avail": 39 * GB})
    monkeypatch.setattr(retention, "places", lambda errors=None: pl)
    monkeypatch.setattr(retention, "job_views", lambda p: {
        "a": {"enabled": True, "last_at": now - 60, "last_ok": True, "detail": "됨", "href": "/batch", "name": "잡"},
        "b": {"enabled": True, "last_at": now - 60, "last_ok": True, "detail": "", "href": "/infra",
              "name": "x.service"}})
    _write_rounds({"ts": now - 3 * DAY, "places": {"a": {"bytes": GB}}},
                  {"ts": now, "at": "2026-12-04T03:50:00+09:00", "took_sec": 3.0,
                   "places": {"a": {"path": pa, "bytes": 2 * GB, "entries": 3, "oldest_days": 1.0,
                                    "exists": True, "err": "", "partial": False, "age_skipped": 2},
                              "b": {"path": pb, "bytes": 5, "entries": 1, "oldest_days": 0.1,
                                    "exists": True, "err": "du: 권한 없음", "partial": True}},
                   "unlisted": [{"path": "/srv/u/큰", "bytes": 30 * GB}],
                   "scan": [{"root": "/var/lib/libvirt", "partial": True, "err": "du: 권한 없음"}],
                   "df": [{"path": "/", "pct": 61, "used": 1, "size": 2}, {"path": "/mnt/z", "pct": 12,
                                                                         "used": 1, "size": 9}]})
    html = retention_page.render(now=now)
    assert 'id="a"' in html and 'id="b"' in html and f'id="{retention.anchor_for_path("/srv/u/큰")}"' in html
    assert 'id="unlisted"' in html
    assert "상한 넘음" in html and "일부만 잼" in html and "du: 권한 없음" in html
    assert "m.K = 14" in html and "실행기 상수" in html and "sudo 가 필요하다" in html
    assert "기록 7일 미만" in html
    assert 'href="/batch"' in html and 'href="/infra"' in html
    assert "디스크 / 사용 61% · 39.0GB 남음" in html and 'href="#disk-root"' in html and "/mnt/z" not in html
    assert "/var/lib/libvirt" in html                       # 일부만 읽은 훑기 뿌리
    assert "나이 판정 밖 2개 — 거른 까닭" in html
    assert html.index('id="a"') < html.index('id="b"')    # 큰 순
    # 긴 글(메모·실행기 상수·오류 줄)은 본 줄 칸이 아니라 그 밑 전폭 상세 줄에 선다 — 한 칸에 넣으면 칸이 글자 폭으로 눌린다
    row_a = html[html.index('id="a"'):]
    main_a, rest = row_a.split("</tr>", 1)
    assert "m.K = 14" not in main_a and "sudo 가 필요하다" not in main_a and "du: 권한 없음" not in html[html.index('id="b"'):].split("</tr>", 1)[0]
    assert rest.startswith('<tr class="ret-detail"><td colspan="8">') and "m.K = 14" in rest.split("</tr>", 1)[0]
    assert "권한이 없어 못 읽은 폴더 1곳은 크기에서 빠졌다 — 실제는 이보다 크다" in html


def test_page_shows_stale_chip_when_last_round_is_old(monkeypatch):
    monkeypatch.setattr(retention, "job_views", lambda pl: {})
    now = int(time.time())
    _write_rounds({"ts": now - 3 * DAY, "places": {}, "unlisted": [], "df": []})
    assert "stalechip" in retention_page.render(now=now)


def test_render_page_wraps_in_shell(monkeypatch):
    monkeypatch.setattr(retention, "job_views", lambda pl: {})
    html = retention_page.render_page("")
    assert "보관 현황" in html and "<html" in html.lower()


def test_menu_places_retention_after_batch_with_hotkey():
    items = [p for p, _l, _i in ui.SUBNAV["/infra"]]
    assert items[items.index("/batch") + 1] == "/retention"
    assert ui.HOTKEY_DEFAULTS["/retention"]
    icon = dict((p, i) for p, _l, i in ui.SUBNAV["/infra"])["/retention"]
    names = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets",
                              "msr-icons.txt"), encoding="utf-8").read().split()
    assert icon in names


def test_console_serves_the_page(monkeypatch):
    from helpers import LiveConsole
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(retention, "job_views", lambda pl: {})
    with LiveConsole() as c:
        code, page = c.get(retention_page.PATH)
    assert code == 200 and "보관 현황" in page


def _hooks():
    return {"plan": lambda *a, **k: {}, "apply": lambda *a, **k: {}, "lock": lambda: "/x/lock"}


def test_make_place_takes_clean_hooks_only_with_a_batch_runner():
    spec = {"label": "에이", "path": "/x/a", "runner": "batch:j", "clean": _hooks()}
    p = retention.make_place("a", spec, source="plugin:t")
    assert callable(p["clean"]["apply"]) and p["clean_why"] is None and retention.CLEAN_API >= 1
    assert retention.make_place("b", {"label": "비", "path": "/x/b"}, source="core")["clean"] is None
    for bad in ({**_hooks(), "plan": 1}, {"plan": _hooks()["plan"]}, "글"):
        with pytest.raises(ValueError):
            retention.make_place("a", {**spec, "clean": bad}, source="core")
    with pytest.raises(ValueError, match="batch"):
        retention.make_place("a", {**spec, "runner": "unit:x.service"}, source="core")
    with pytest.raises(ValueError):
        retention.make_place("a", spec, source="site")


def test_clean_why_needs_a_short_text():
    p = retention.make_place("a", {"label": "에이", "path": "/x/a", "clean_why": {"short": "옮기기만", "long": "긴 글"}},
                             source="core")
    assert p["clean_why"] == {"short": "옮기기만", "long": "긴 글"}
    with pytest.raises(ValueError):
        retention.make_place("a", {"label": "에이", "path": "/x/a", "clean_why": {"short": ""}}, source="core")


def test_core_places_say_why_they_have_no_clean():
    by = {p["key"]: p for p in retention.core_places()}
    assert by["worktree-archive"]["clean_why"]["short"] == "5분마다 돎"
    assert all(p["clean_why"]["short"] == "5분마다 돎" for k, p in by.items() if k.startswith("merge-leftover-"))
    if "state-backup" in by:
        assert by["state-backup"]["clean_why"]["short"] == "백업 때 지움"


def test_disk_text_is_one_form_and_after_moves_both_numbers():
    row = {"path": "/", "pct": 85, "used": 1700 * GB, "size": 2100 * GB, "avail": 300 * GB}
    assert retention.disk_text(row) == "사용 85% · 300.0GB 남음"
    after = retention.disk_after(row, 20 * GB)
    assert (after["used"], after["avail"], after["pct"]) == (1680 * GB, 320 * GB, 84)
    assert retention.disk_change_text(row, after, estimate=True) == \
        "사용 85% · 300.0GB 남음에서 사용 84% · 320.0GB 남음으로(예상)"
    assert retention.disk_text(None) == "디스크를 모른다"


def test_when_text_says_day_time_and_how_long():
    now = dt.datetime(2026, 12, 18, 7, 52)
    assert retention.when_text(dt.datetime(2026, 12, 19, 4, 10), now) == "내일 04:10(약 20시간 뒤)"
    assert retention.when_text(dt.datetime(2026, 12, 18, 8, 10), now) == "오늘 08:10(약 18분 뒤)"
    assert retention.when_text(dt.datetime(2026, 12, 22, 7, 52), now) == "12-22 07:52(약 4일 뒤)"
    assert retention.when_text(None, now) == ""


def test_next_at_reads_batch_schedule_or_timer(monkeypatch):
    import batch
    at = dt.datetime(2026, 12, 19, 4, 10)
    monkeypatch.setattr(batch, "next_run_at", lambda conn, key, now: at if key == "j" else None)
    assert retention.next_at({"runner": "batch:j"}, dt.datetime(2026, 12, 18, 8, 0)) == at
    monkeypatch.setattr(retention, "unit_timestamp", lambda unit, prop, run=None: 1_800_000_000
                        if (unit, prop) == ("x.timer", "NextElapseUSecRealtime") else None)
    assert retention.next_at({"runner": "unit:x.service"}, at) == dt.datetime.fromtimestamp(1_800_000_000)
    assert retention.next_at({"runner": ""}, at) is None


def test_tmp_place_has_clean_hooks_only_when_the_job_is_on(monkeypatch):
    monkeypatch.setattr(tmpsweep, "job_on", lambda: True)
    p = {q["key"]: q for q in retention.core_places()}["tmp"]
    assert p["clean"]["plan"] is tmpsweep.clean_plan and p["clean"]["lock"]() == config.TMP_SWEEP_LOCK
    monkeypatch.setattr(tmpsweep, "job_on", lambda: False)
    assert {q["key"]: q for q in retention.core_places()}["tmp"]["clean"] is None


# ── 화면: 디스크 묶음 표·비우기 칸·손으로 지운 기록(이슈 #20485 6-2) ─────────────────

@pytest.fixture
def two_disks(monkeypatch, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    mounts = {str(a): "/", str(b): "/mnt/z"}
    rows = {"/": {"path": "/", "pct": 85, "used": 1700 * GB, "size": 2100 * GB, "avail": 300 * GB},
            "/mnt/z": {"path": "/mnt/z", "pct": 12, "used": 1 * GB, "size": 9 * GB, "avail": 8 * GB}}
    monkeypatch.setattr(retention, "_mount_of", lambda p: mounts.get(str(p), "/"))
    monkeypatch.setattr(retention, "df_row", lambda p: rows.get(p) or rows.get(mounts.get(str(p), "/")))
    hooks = {"plan": lambda *x, **k: {}, "apply": lambda *x, **k: {}, "lock": lambda: str(tmp_path / "l")}
    pl = [retention.make_place("cja", {"label": "보관 자리", "path": str(a), "runner": "batch:jts", "clean": hooks},
                               source="core"),
          retention.make_place("cj", {"label": "잡 폴더", "path": str(a), "runner": "batch:ja",
                                      "clean_why": {"short": "옮기기만", "long": "긴 글"}}, source="core"),
          retention.make_place("sb", {"label": "백업", "path": str(b)}, source="core"),
          retention.make_place("gone", {"label": "옛 자리", "path": str(tmp_path / "없음")}, source="core")]
    monkeypatch.setattr(retention, "places", lambda errors=None: pl)
    monkeypatch.setattr(retention, "job_views", lambda p: {
        "cja": {"enabled": True, "name": "끝난 잡 임시 폴더 비우기", "last_at": time.time() - 3600, "last_ok": True,
                "detail": "tmp 170개 비움 · 디스크 46.5G 늘어남 · 남김: 인계 참조 1 · 브랜치 워크트리 8", "href": "/batch"},
        "cj": {"enabled": True, "name": "옮기기", "last_at": None, "last_ok": None, "detail": "", "href": "/batch"}})
    return pl


DISK_HEAD = re.compile(r'<tr id="disk-([^"]+)"')


def test_page_groups_places_by_disk_fullest_first(two_disks):
    html = retention_page.render(now=time.time(), token="tok")
    # 묶음 머리 줄의 차례로 잰다 — 머리 알약에도 「/mnt/z」가 있어 글자 위치로는 못 잰다(사전 판정 F4)
    assert DISK_HEAD.findall(html) == ["root", "mnt-z", "none"]
    first, second = html.index('<tr id="disk-root"'), html.index('<tr id="disk-mnt-z"')
    assert first < html.index('id="cja"') < second < html.index('id="sb"') < html.index('<tr id="disk-none"') < html.index('id="gone"')
    assert "경로 없는 자리" in html.split('<tr id="disk-none"', 1)[1].split("</tr>", 1)[0]
    assert "디스크 / 사용 85% · 300.0GB 남음" in html and "사용 12% · 8.0GB 남음" in html
    assert 'class="rc-disk"' in html and 'id="unlisted"' in html and 'id="cleaned"' in html


def test_disk_groups_contract(two_disks):
    groups = retention_page.disk_groups(two_disks, time.time())
    assert [g["mount"] for g in groups] == ["/", "/mnt/z", None]
    assert [p["key"] for p in groups[0]["places"]] == ["cja", "cj"] and groups[2]["row"] is None
    assert groups[0]["row"]["pct"] == 85 and [p["key"] for p in groups[2]["places"]] == ["gone"]


PLAN_FORM = re.compile(r'<form[^>]*class="rc-plan"')


def test_clean_cell_offers_plan_only_with_clean_and_job_on(two_disks, monkeypatch):
    html = retention_page.render(now=time.time(), token="tok")
    assert 'action="/op?name=retention-plan&amp;key=cja"' in html and "재 보기만 한다" in html
    assert len(PLAN_FORM.findall(html)) == 1 and "옮기기만" in html and "경로 없음" in html and "정리 잡 없음" in html
    form = html[html.index('class="rc-plan"'):].split("</form>", 1)[0]
    assert 'name="token" value="tok"' in form and "지울 것 보기" in form and 'class="btn sm' in form
    monkeypatch.setattr(retention, "job_views", lambda p: {"cja": {"enabled": False, "name": "x"}})
    html = retention_page.render(now=time.time(), token="tok")
    assert not PLAN_FORM.search(html) and "정리 잡 꺼짐" in html


def test_job_cell_says_next_and_last_in_one_form(two_disks, monkeypatch):
    now = dt.datetime(2026, 12, 18, 7, 52)
    monkeypatch.setattr(retention, "next_at", lambda p, n: dt.datetime(2026, 12, 19, 4, 10) if p["key"] == "cja" else None)
    html = retention_page.render(now=now.timestamp(), token="tok")
    assert "다음 내일 04:10(약 20시간 뒤)" in html and "tmp 170개 비움 · 디스크 46.5G 늘어남" in html
    assert "남김: 인계 참조 1" not in html.split('id="cja"')[1].split("</tr>")[0]


def test_unit_job_cell_says_count_is_outside_the_record(two_disks, monkeypatch):
    pl = two_disks + [retention.make_place("u", {"label": "유닛 자리", "path": two_disks[0]["path"],
                                                 "runner": "unit:x.service"}, source="core")]
    monkeypatch.setattr(retention, "places", lambda errors=None: pl)
    monkeypatch.setattr(retention, "next_at", lambda p, n: None)
    monkeypatch.setattr(retention, "job_views", lambda p: {"u": {"kind": "unit", "enabled": True, "name": "x.service",
                                                                 "last_at": time.time() - 60, "last_ok": True,
                                                                 "detail": "result=success", "href": "/infra/check"}})
    html = retention_page.render(now=time.time(), token="tok")
    assert "성공 · 지운 수 기록 밖" in html.split('id="u"')[1].split("</tr>")[0]


def test_manual_records_show_in_disk_head_and_section(two_disks, monkeypatch):
    import retention_clean
    rec = {"no": 7, "start": {"at": time.strftime("%Y-%m-%dT08:03:00"), "key": "cja", "label": "보관 자리",
                              "mount": "/", "before": {"avail": 295 * GB, "pct": 85}, "items": [{}] * 24,
                              "skipped": []},
           "end": {"after": {"avail": 303 * GB, "pct": 84}}, "state": "done",
           "counts": {"removed": 24, "removed_bytes": 8_100_000_000, "kept": 1, "kept_names": ["이름"], "gone": 0,
                      "failed": 0, "unknown": 0, "skipped": 0}}
    monkeypatch.setattr(retention_clean, "recent_records", lambda n=20: [rec])
    monkeypatch.setattr(retention_clean, "today_by_mount", lambda now: {"/": rec})
    html = retention_page.render(now=time.time(), token="tok")
    assert "오늘 08:03 손으로 24개 · 8.1GB 지움" in html and 'href="/retention/cleaned/7"' in html
    assert "사용 85% · 295.0GB 남음에서 사용 84% · 303.0GB 남음으로" in html and "남김 1 — 이름" in html
    head = html.split('<tr id="disk-root"', 1)[1].split("</tr>", 1)[0]
    assert "손으로 24개" in head and 'href="/retention/cleaned/7"' in head


def test_record_that_removed_nothing_shows_neutral_pill_not_green(monkeypatch):
    base = {"no": 8, "start": {"key": "cja", "label": "보관 자리"}, "end": {}, "state": "done"}
    none = dict(base, counts={"removed": 0, "failed": 0, "kept": 3, "gone": 0})
    some = dict(base, counts={"removed": 2, "failed": 0, "kept": 0, "gone": 0})
    assert "지운 것 없음" in retention_page._rec_state(none) and "pill ok" not in retention_page._rec_state(none)
    assert "pill ok" in retention_page._rec_state(some)


def test_manual_records_section_is_empty_shape_without_records(two_disks):
    html = retention_page.render(now=time.time(), token="tok")
    sect = html.split('id="cleaned"', 1)[1].split('id="unlisted"', 1)[0]
    assert "receipt_long" in sect


def test_page_css_uses_14px_and_900px_cards():
    assert "calc(14px * var(--uz, 1))" in retention_page.CSS and "max-width:900px" in retention_page.CSS


def test_phone_top_and_dev_standards_record_the_exception():
    sels = [s for s, _n, _w in ui.PHONE_TOP["/retention"]]
    assert sels == [".wf-seg > a.chip", "a.rc-disk", "form.rc-plan button"]
    text = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "dev-standards.md"),
                encoding="utf-8").read()
    assert "결정 20485.14" in text and "지우기 확인으로" in text


def test_tmp_row_with_job_off_says_job_off_not_no_job(monkeypatch, tmp_path):
    """판단 43 — 정리 잡이 꺼진 임시 폴더 줄은 「정리 잡 없음」이 아니라 「정리 잡 꺼짐」(단추 없음)과 배치 화면 링크다.
    「정리 잡 없음」은 정리 잡이 처음부터 없는 자리만이다."""
    monkeypatch.setattr(tmpsweep, "job_on", lambda: False)
    monkeypatch.setattr(tmpsweep, "ROOT", str(tmp_path))
    tmp = {q["key"]: q for q in retention.core_places()}["tmp"]
    assert tmp["clean"] is None and tmp["runner"] == "" and tmp["clean_off"] is True
    never = retention.make_place("none", {"label": "없는 자리", "path": str(tmp_path)}, source="core")
    assert never["clean_off"] is False
    monkeypatch.setattr(retention, "places", lambda errors=None: [tmp, never])
    monkeypatch.setattr(retention, "job_views", lambda pl: {})
    html = retention_page.render(now=time.time(), token="tok")
    row, rest = html.split('id="tmp"', 1)[1].split("</tr>", 1)
    detail = rest.split("</tr>", 1)[0]
    assert "정리 잡 꺼짐" in row and "정리 잡 없음" not in row and not PLAN_FORM.search(html)
    # 정리 잡 칸도 「없음」이 아니라 「꺼짐」이다 — 비우기 칸 「정리 잡 꺼짐」과 한 줄에서 엇갈리지 않게(Task 8 사본 캡처 판정)
    job = row.split('data-k="정리 잡"', 1)[1].split("</td>", 1)[0]
    assert "꺼짐" in job and "없음" not in job
    assert 'href="/batch"' in detail and "배치 화면" in detail
    assert "정리 잡 없음" in html.split('id="none"', 1)[1].split("</tr>", 1)[0]


def test_clean_off_is_core_only():
    with pytest.raises(ValueError):
        retention.make_place("p", {"label": "x", "path": "/x", "clean_off": True}, source="plugin")


# ── 작업자 PC 의 몫(이슈 #20676) ──────────────────────────────────────

def test_worker_measures_and_leaves_the_judging_to_the_console(monkeypatch, tmp_path):
    import farjobs
    import tracker
    home = tmp_path / "h"
    (home / "git" / "x" / ".claude" / "worktrees" / "one").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(config, "MERGE_REPOS", {"x": {"path": f"{home}/git/x"}, "far": {"path": "/srv/far"}, "none": {}})
    monkeypatch.setattr(retention, "_tmp_swept", lambda: True)
    given = json.loads(json.dumps(farjobs.job("retention-measure").carry()))
    assert given == {"tmp_swept": True, "repos": {"x": "~/git/x", "far": "/srv/far", "none": ""}}

    monkeypatch.setattr(config, "RETENTION_DIR", str(tmp_path / "rec"))
    monkeypatch.setattr(config, "MERGE_REPOS", {})
    monkeypatch.setattr(retention, "_tmp_swept", lambda: pytest.fail("작업자가 DB 를 물었다"))
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("작업자의 몸통이 DB 를 열었다"))
    monkeypatch.setattr(retention, "_load_plugins", lambda: None)
    monkeypatch.setattr(retention, "_step_aside", lambda: None)
    monkeypatch.setattr(retention, "_run", lambda argv, timeout: (0, "0\ttotal\n", ""))
    monkeypatch.setattr(retention, "apply_alerts", lambda *a, **k: pytest.fail("작업자가 알렸다"))
    monkeypatch.setattr(retention, "scan_settings", lambda: {"roots": [], "depth": 1, "min_bytes": 1, "timeout": 60})
    ok, line = farjobs.job("retention-measure").far(given)
    [rec] = retention.read_rounds()
    assert ok and line.startswith("자리 "), line
    assert {"merge-leftover-x", "merge-leftover-far", "tmp", "retention-record"} <= set(rec["places"])
    assert rec["places"]["merge-leftover-x"]["path"] == f"{home}/git/x/.claude/worktrees" and not [k for k in rec if k[0] == "_"]


@pytest.mark.parametrize("given", [None, {}, {"repos": {}}, {"tmp_swept": True, "repos": []}])
def test_worker_does_not_measure_a_ledger_it_was_not_told(monkeypatch, given):
    monkeypatch.setattr(retention, "measure", lambda *a, **k: pytest.fail("쟀다"))
    assert retention._far(given)[0] is False


def test_the_console_judges_what_the_workers_measured(monkeypatch):
    """PC 마다 따로 판정하고, 같은 기록은 두 번 안 보고, 못 읽거나 묵은 PC 는 정상으로도 탈로도 안 센다."""
    import farside
    import mirror
    now, out, st = 1_000_000, [], {}
    pl = [retention.make_place("tmp", {"label": "임시 폴더", "path": "/t", "owner": "x", "disposal": "비우기", "max_gb": 1, "runner": "batch:x"}, source="t")]
    said = {}

    def rec(ts, gb):
        return {"ts": ts, "places": {"tmp": {"path": "/t", "exists": True, "bytes": int(gb * 1e9)}}, "unlisted": [], "scan": [], "roots": []}

    def ask(pc, do, args, *, timeout):
        if said[pc] is None:
            raise farside.Away("끊겼다")
        return {}, json.dumps({"rounds": said[pc]}).encode()
    monkeypatch.setattr(mirror, "pcs", lambda: ["w1", "w2", "w3", "w4", mirror.LOOP])
    monkeypatch.setattr(farside, "ask", ask)

    def go():
        out.clear()
        retention.far_alerts(pl, st, now, publish=lambda *a: out.append(a))
        return [(ev, title, pc) for ev, title, _b, _a, pc in out]
    said.update(w1=[rec(now - 90, 5), {"ts": now, "err": "x"}], w2=None, w3=[rec(now - 90 * 86400, 5)], w4=[rec(now - 90, 0.1)])
    assert go() == [("to_fail", "🔴 보관: w1 의 임시 폴더 상한 넘음", "w1")]
    assert go() == []
    said.update(w1=None, w2=[rec(now - 5, 5)])
    assert go() == [("to_fail", "🔴 보관: w2 의 임시 폴더 상한 넘음", "w2")]
    said["w1"] = [rec(now - 1, 0.1)]
    assert go() == [("to_ok", "✅ 보관: w1 의 임시 폴더 크기 정상", "w1")]


def test_a_workers_alert_opens_that_pcs_page(monkeypatch):
    seen = {}
    monkeypatch.setattr(retention.notify, "emit_detail", lambda kind, title, **k: seen.update(k) or (True, ""))
    retention._publish("to_fail", "🔴 보관: w1 의 임시 폴더 상한 넘음", "b", "tmp", "w1")
    assert seen["url"].endswith("/retention?pc=w1#tmp")
