"""systemd 없는 자리의 주기 일(이슈 #20097) — 유닛 글 읽기·발화 시각·건너뛰기·켜는 조건."""
import datetime
import fcntl
import os
import subprocess
import sys
import threading

import pytest

import timerless
import units

D = datetime.datetime


def test_every_core_timer_template_is_readable():
    """핵심 타이머 템플릿은 하나도 빠짐없이 읽혀야 한다 — 새 타이머를 읽지 못하는 꼴로 쓰면 여기서 막힌다."""
    rendered = units.render()
    timers = sorted(n for n, (owner, _t) in rendered.items() if n.endswith(".timer") and owner == "core")
    found, skipped = timerless.jobs(rendered, home="/h")
    assert skipped == []
    assert sorted(j["name"] for j in found if j["owner"] == "core") == timers
    assert len(timers) >= 6


@pytest.mark.parametrize("spec,after,want", [
    ("*:0/10", D(2026, 12, 10, 9, 21, 5), D(2026, 12, 10, 9, 30)),
    ("*:0/10", D(2026, 12, 10, 9, 30, 0), D(2026, 12, 10, 9, 40)),
    ("*-*-* 04:00:00", D(2026, 12, 10, 9, 0), D(2026, 12, 11, 4, 0)),
    ("Mon 10:00", D(2026, 12, 10, 9, 0), D(2026, 12, 14, 10, 0)),          # 12-10 은 목요일
    ("Thu *-*-* 08:20:00", D(2026, 12, 10, 8, 0), D(2026, 12, 10, 8, 20)),
    ("Mon..Fri 08:10", D(2026, 12, 12, 0, 0), D(2026, 12, 14, 8, 10)),      # 토요일 → 월요일
    ("daily", D(2026, 12, 10, 23, 59, 30), D(2026, 12, 11, 0, 0)),
])
def test_next_calendar(spec, after, want):
    assert timerless.next_calendar(timerless.parse_calendar(spec), after) == want


@pytest.mark.parametrize("spec", ["2026-12-* 04:00", "*:*:30", "12", "*-*-* 25:00", "monthly"])
def test_unreadable_calendar_is_refused_not_guessed(spec):
    with pytest.raises(timerless.Unsupported):
        timerless.parse_calendar(spec)


def test_parse_timer_and_service():
    t = timerless.parse_timer("[Timer]\nOnBootSec=3min\nOnUnitActiveSec=5min\n[Install]\nWantedBy=timers.target\n")
    assert (t["boot"], t["every"], t["calendar"], t["unit"]) == (180, 300, [], None)
    s = timerless.parse_service(
        "[Service]\nEnvironment=A=1\nEnvironment=\"B=two words\"\nEnvironmentFile=-%h/.x/cred\n"
        "WorkingDirectory=%h/w\nExecStart=/usr/bin/python3 %h/w/a.py refresh\nExecStart=-%h/w/b.py once\n", "/h")
    assert s["cmds"] == [(["/usr/bin/python3", "/h/w/a.py", "refresh"], False), (["/h/w/b.py", "once"], True)]
    assert (s["cwd"], s["env"], s["env_files"]) == ("/h/w", {"A": "1", "B": "two words"}, [("/h/.x/cred", True)])
    assert timerless.parse_service("ExecStart=/x\n", "/h")["cwd"] == "/h"     # 사용자 매니저처럼 홈
    assert timerless.parse_service("ExecStart=/bin/date +%%T\n", "/h")["cmds"] == [(["/bin/date", "+%T"], False)]
    with pytest.raises(timerless.Unsupported):
        timerless.parse_service("ExecStart=%t/x\n", "/h")
    with pytest.raises(timerless.Unsupported):
        timerless.parse_timer("OnStartupSec=1min\n")


def test_jobs_skips_unreadable_and_orphan_timers():
    rendered = {
        "a.timer": ("core", "OnCalendar=*:0/10\n"), "a.service": ("core", "ExecStart=/a\n"),
        "b.timer": ("core", "OnCalendar=2026-01-01\n"), "b.service": ("core", "ExecStart=/b\n"),
        "c.timer": ("core", "OnUnitActiveSec=1min\n"),
        "d.timer": ("p", "OnUnitActiveSec=1min\nUnit=dd.service\n"), "dd.service": ("p", "ExecStart=/d\n"),
    }
    found, skipped = timerless.jobs(rendered, home="/h")
    assert [j["name"] for j in found] == ["a.timer", "d.timer"]
    assert [n for n, _w in skipped] == ["b.timer", "c.timer"]


class _Clock:
    def __init__(self):
        self.t, self.m = D(2026, 12, 10, 9, 0, 0), 1000.0

    def step(self, sec):
        self.t += datetime.timedelta(seconds=sec)
        self.m += sec


def _runner(rendered, clock, started):
    found, _ = timerless.jobs(rendered, home="/h")
    gates = {}

    def start(job):
        ev = threading.Event()
        gates.setdefault(job["name"], []).append(ev)
        started.append(job["name"])
        th = threading.Thread(target=ev.wait, daemon=True)
        th.start()
        return th
    return timerless.Runner(found, now=lambda: clock.t, mono=lambda: clock.m, start=start), gates


def test_runner_fires_on_schedule_and_skips_while_previous_run_is_alive():
    rendered = {"m.timer": ("core", "OnBootSec=2min\nOnUnitActiveSec=5min\n"), "m.service": ("core", "ExecStart=/m\n"),
                "c.timer": ("core", "OnCalendar=*:0/10\n"), "c.service": ("core", "ExecStart=/c\n")}
    clock, started = _Clock(), []
    r, gates = _runner(rendered, clock, started)
    assert r.tick() == []
    clock.step(120)                       # 기동 2분 뒤 — 부팅 대신 콘솔 기동이 기준
    assert r.tick() == ["m.timer"]
    clock.step(300)                       # 09:07 — 앞 회차가 아직 돈다
    assert r.tick() == []
    gates["m.timer"][0].set()
    r.running["m.timer"].join(1)
    clock.step(200)                       # 09:10:20 — 달력 잡 발화, 주기 잡은 건너뛴 회차 뒤 다음 5분을 기다린다
    assert r.tick() == ["c.timer"]
    clock.step(100)                       # 앞 회차 건너뛴 시각(09:07)+5분 지남
    assert r.tick() == ["m.timer"]
    assert started == ["m.timer", "c.timer", "m.timer"]
    for evs in gates.values():
        for ev in evs:
            ev.set()


def test_run_service_runs_lines_in_order_and_stops_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(timerless, "LOG_PATH", str(tmp_path / "t.log"))
    out = tmp_path / "order"
    svc = timerless.parse_service(
        f"Environment=TL_X=hi\nExecStart=-/bin/sh -c 'printenv TL_X >> {out}; exit 3'\n"
        f"ExecStart=/bin/sh -c 'echo two >> {out}; exit 4'\nExecStart=/bin/sh -c 'echo three >> {out}'\n",
        str(tmp_path))
    assert timerless.run_service("x", svc) == 4
    assert out.read_text().split("\n")[:3] == ["hi", "two", ""]      # 셋째 줄은 안 돌았다


def test_run_service_reports_missing_required_env_file(tmp_path, monkeypatch):
    monkeypatch.setattr(timerless, "LOG_PATH", str(tmp_path / "t.log"))
    svc = timerless.parse_service(f"EnvironmentFile={tmp_path}/nope\nExecStart=/bin/true\n", str(tmp_path))
    calls = []
    assert timerless.run_service("x", svc, popen=lambda *a, **k: calls.append(a)) == 1
    assert calls == []
    assert "환경 파일" in (tmp_path / "t.log").read_text()


def test_enabled_only_without_systemd_and_not_switched_off():
    assert timerless.enabled(systemd_ok=False, env={}) is True
    assert timerless.enabled(systemd_ok=True, env={}) is False
    assert timerless.enabled(systemd_ok=False, env={"WATCHDOG_TIMERLESS": "0"}) is False


def test_start_thread_does_nothing_where_systemd_runs(monkeypatch):
    monkeypatch.setattr(timerless, "enabled", lambda: False)
    monkeypatch.setattr(units, "render", lambda *a, **k: pytest.fail("렌더했다"))
    assert timerless.start_thread() is None


def test_console_starts_timerless_at_boot():
    src = open(__import__("console").__file__, encoding="utf-8").read()
    body = src[src.index("def main():"):]
    assert body.index("_timerless()") < body.index("serve_forever")


def test_children_get_their_own_session(tmp_path, monkeypatch):
    """자식은 콘솔 세션에서 떼어 띄운다 — 콘솔 종료 신호(Ctrl+C·SIGHUP)가 안 닿게."""
    monkeypatch.setattr(timerless, "LOG_PATH", str(tmp_path / "t.log"))
    seen = {}

    class P:
        def __init__(self, argv, **kw):
            seen.update(kw)

        def wait(self):
            return 0
    svc = timerless.parse_service("ExecStart=/bin/true\n", str(tmp_path))
    assert timerless.run_service("x", svc, popen=P) == 0
    assert seen["start_new_session"] is True and seen["stdin"] is subprocess.DEVNULL


# ── 독립 리뷰 반영(사본 콘솔·두 콘솔·기동 안전) ──
def test_copy_console_with_its_own_db_does_not_start(tmp_path):
    """XDG 를 떼어 띄운 사본 콘솔은 「없는 자리」로 보이지만 DB 가 사본이라 띄우지 않는다 — 진짜 배치를 돌리지 않게."""
    assert timerless.enabled(systemd_ok=False, env={"WATCHDOG_TRACKER_DB": str(tmp_path / "t.db")}) is False
    assert timerless.enabled(systemd_ok=False, env={"WATCHDOG_TRACKER_DB": timerless.LIVE_DB}) is True


def test_second_start_in_other_process_is_refused(tmp_path):
    """잠금을 쥔 프로세스가 살아 있는 동안 다른 프로세스의 start_thread 는 None 이고 로그에 까닭을 남긴다."""
    lock = tmp_path / "t.lock"
    held = open(lock, "a")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    code = ("import sys, timerless; timerless.LOG_PATH=sys.argv[1]; timerless.LOCK_PATH=sys.argv[2];"
            "timerless.enabled=lambda: True; print(timerless.start_thread())")
    try:
        p = subprocess.run([sys.executable, "-c", code, str(tmp_path / "t.log"), str(lock)],
                           capture_output=True, text=True, cwd=os.path.dirname(timerless.__file__), timeout=60)
    finally:
        held.close()
    assert p.stdout.strip() == "None", p.stderr
    assert "다른 콘솔이 주기 일을 돌린다" in (tmp_path / "t.log").read_text()


def test_first_console_takes_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(timerless, "LOG_PATH", str(tmp_path / "t.log"))
    monkeypatch.setattr(timerless, "LOCK_PATH", str(tmp_path / "t.lock"))
    monkeypatch.setattr(timerless, "enabled", lambda: True)
    monkeypatch.setattr(timerless, "TICK_SEC", 3600)
    monkeypatch.setattr(timerless, "_HELD", [])
    monkeypatch.setattr(units, "render", lambda *a, **k: {})
    assert timerless.start_thread() is not None
    other = open(tmp_path / "t.lock", "a")          # flock 은 열린 파일마다 따로다 — 다른 프로세스 흉내
    try:
        with pytest.raises(OSError):
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        other.close()
        timerless._HELD[0].close()


def test_reversed_weekday_range_skips_only_that_job():
    with pytest.raises(timerless.Unsupported):
        timerless.parse_calendar("Fri..Mon 10:00")
    found, skipped = timerless.jobs({"a.timer": ("core", "OnCalendar=Fri..Mon 10:00\n"),
                                     "a.service": ("core", "ExecStart=/a\n")}, home="/h")
    assert found == [] and [n for n, _ in skipped] == ["a.timer"]


def test_start_thread_never_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(timerless, "LOG_PATH", str(tmp_path / "t.log"))
    monkeypatch.setattr(timerless, "_start_thread", lambda: 1 / 0)
    assert timerless.start_thread() is None
    assert "ZeroDivisionError" in (tmp_path / "t.log").read_text()


def test_environment_file_overrides_environment(tmp_path):
    (tmp_path / "f").write_text("A=file\n")
    svc = timerless.parse_service(f"Environment=A=inline B=b\nEnvironmentFile={tmp_path}/f\nExecStart=/x\n", "/h")
    env = timerless.child_env(svc, base={"A": "base"})
    assert (env["A"], env["B"]) == ("file", "b")


def test_home_with_space_stays_one_argument_and_unread_forms_are_refused():
    assert timerless.parse_service("ExecStart=%h/bin/x --y\n", "/u/a b")["cmds"] == [(["/u/a b/bin/x", "--y"], False)]
    for text in ("ExecStart=/x ${HOME}\n", "ExecStartPre=/p\nExecStart=/x\n", "ConditionPathExists=/p\nExecStart=/x\n"):
        with pytest.raises(timerless.Unsupported):
            timerless.parse_service(text, "/h")


def test_log_rotates_past_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(timerless, "LOG_PATH", str(tmp_path / "t.log"))
    monkeypatch.setattr(timerless, "LOG_MAX", 10)
    (tmp_path / "t.log").write_text("x" * 20)
    timerless._log("새 줄")
    assert (tmp_path / "t.log.1").read_text() == "x" * 20
    assert "새 줄" in (tmp_path / "t.log").read_text()
