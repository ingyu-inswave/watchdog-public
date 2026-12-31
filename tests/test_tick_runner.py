"""핵심 tick 러너(판 C Task 2) — `tick.main()` 이 감시 timer 의 진입점이다.

순서 계약: ① 켠 플러그인의 화면 밖 자리 적재(실패는 한 줄로 삼킨다) ② 플러그인 tick(등록 순)
③ 핵심 열둘(자체 점검 `selfcheck.run` → `check_agents` → 막힌 자동 수리 `check_repairs` → 알림 거두기 `retract.sweep` → 답 없는 권한 요청 다시 알리기
`check_perm_asks` → 일 끝남 그물 `workspan.sweep` → 조용시간 digest → 인계 잠금 정리 → 멈춘 조각 감시 → 조정 사건 찌르기 →
새 버전 확인 `updateinfo.tick_check` → 새 버전 저절로 깔기 `autoupdate.tick`). 핵심 점검은 환경변수로 가짜를 꽂을 수 없어 같은 프로세스에서 스텁해 순서를 재고, 자식 프로세스는
종료코드와 stderr 만 잰다. 자식 env 에는 `HOME`·`WATCHDOG_TRACKER_DB` 를 임시 자리로 넣는다 —
conftest 격리는 자식에게 안 가서, 없으면 라이브 `~/.watchdog` 와 tracker.db 에 닿는다."""
import os
import subprocess
import sys
import textwrap

import pytest

import autoupdate
import coord
import plugin_registry
import retract
import selfcheck
import sessguard
import pcleave
import pcmove
import tick
import updateinfo
import workspan

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_SIX = ["selfcheck", "agents", "repairs", "retract", "perm", "workspan", "quiet", "leases", "stall", "poke", "update", "autoupdate"]


@pytest.fixture
def core_six(monkeypatch):
    """핵심 여섯을 기록기로 바꾼다 — 실 ssh·systemctl·콘솔 찌르기·세션 정지에 안 닿는다."""
    seen = []
    monkeypatch.setattr(selfcheck, "run", lambda now: seen.append("selfcheck"))
    monkeypatch.setattr(tick, "check_agents", lambda *a, **kw: seen.append("agents"))
    monkeypatch.setattr(tick, "check_repairs", lambda conn, **kw: seen.append("repairs") or [])
    monkeypatch.setattr(retract, "sweep", lambda conn, **kw: seen.append("retract") or [])
    monkeypatch.setattr(tick, "check_perm_asks", lambda conn, **kw: seen.append("perm") or [])
    monkeypatch.setattr(workspan, "sweep", lambda conn, **kw: seen.append("workspan") or [])
    monkeypatch.setattr(tick, "check_quiet_release", lambda conn, **kw: seen.append("quiet"))
    monkeypatch.setattr(sessguard, "resolve_leases", lambda conn: seen.append("leases") or [])
    monkeypatch.setattr(coord, "check_stalled", lambda conn: seen.append("stall") or [])
    monkeypatch.setattr(tick, "poke_coord_mail", lambda conn: seen.append("poke") or False)
    monkeypatch.setattr(updateinfo, "tick_check", lambda now=None: seen.append("update") or "skip:branch")
    monkeypatch.setattr(autoupdate, "tick", lambda now=None: seen.append("autoupdate") or "skip:branch")
    monkeypatch.setattr(tick, "TICKS", [])
    return seen


def test_tick_runner_runs_core_checks_without_any_plugin(core_six):
    """플러그인이 하나도 없어도 핵심 여섯이 정해진 순서로 한 번씩 돈다(같은 프로세스 쪽)."""
    tick.main(now=123)
    assert core_six == CORE_SIX


def test_auto_update_runs_after_everything_else(core_six, monkeypatch):
    """도는 일이 없나를 잴 때 제 프로세스는 빼므로, 이 회차의 다른 일이 설치와 겹치지 않으려면 맨 끝이어야 한다."""
    monkeypatch.setattr(tick, "voice_prune", lambda now: core_six.append("voice"))
    monkeypatch.setattr(pcmove, "tend", lambda *a: core_six.append("pcmove"))
    monkeypatch.setattr(pcleave, "tend", lambda *a: core_six.append("pcleave"))
    tick.main(now=123)
    assert core_six[-4:] == ["voice", "pcmove", "pcleave", "autoupdate"]


def test_tick_main_runs_plugin_ticks_before_core_six(core_six):
    tick.TICKS.extend([("p1", lambda now: core_six.append(("p1", now))),
                       ("p2", lambda now: core_six.append(("p2", now)))])
    tick.main(now=456)
    assert core_six == [("p1", 456), ("p2", 456)] + CORE_SIX


def test_tick_failure_prints_one_line(core_six, capsys):
    """플러그인 tick 실패는 stderr 한 줄이다 — `tick.run` 이 찍고 러너는 다시 찍지 않는다(판 D 미룬 지적 ②)."""
    tick.TICKS.append(("bad", lambda now: 1 / 0))
    tick.main(now=1)
    err = [ln for ln in capsys.readouterr().err.splitlines() if "bad" in ln]
    assert len(err) == 1 and "ZeroDivisionError" in err[0], err
    assert core_six == CORE_SIX


def test_tick_main_survives_headless_load_error(core_six, monkeypatch, capsys):
    """등록부 적재가 던져도 플러그인 tick 과 핵심 여섯은 돈다(판 D 미룬 지적 ①)."""
    def boom(kinds, *a, **kw):
        raise RuntimeError("적재 고장")
    monkeypatch.setattr(plugin_registry, "load_headless", boom)
    tick.TICKS.append(("p", lambda now: core_six.append("p")))
    tick.main(now=1)
    assert core_six == ["p"] + CORE_SIX
    err = [ln for ln in capsys.readouterr().err.splitlines() if "적재 고장" in ln]
    assert len(err) == 1, err


def test_tick_main_loads_ticks_sinks_and_ops(core_six, monkeypatch):
    """tick 프로세스가 싣는 화면 밖 종류 — 발송처(알림)와 동작 목록(인프라 tick 의 복구 티어), 알림 해소 판정(거두기
    쓸기가 이 프로세스에서 돈다, 이슈 #2355)을 함께 싣는다."""
    asked = []
    monkeypatch.setattr(plugin_registry, "load_headless", lambda kinds, *a, **kw: asked.append(kinds))
    tick.main(now=1)
    assert asked == [("ticks", "sinks", "ops", "resolvers")]


def _child_env(tmp_path, **extra):
    """자식 프로세스 env — 라이브 상태에 안 닿게 HOME·tracker DB·토큰·발송처·ssh 대상을 모두 돌린다."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = dict(os.environ, HOME=str(home), WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"),
               WATCHDOG_TOKEN_FILE=str(tmp_path / "no-token"), WATCHDOG_NOTIFY_SINKS="",
               WATCHDOG_CLAUDE_RUN_SSH="wd-tick-test.invalid", WATCHDOG_RELAY_SSH="",
               WATCHDOG_OPS="https://127.0.0.1:9")
    env.update(extra)
    return env


def _run_tick(tmp_path, env):
    return subprocess.run([sys.executable, os.path.join(WD, "tick.py")], capture_output=True,
                          text=True, timeout=120, cwd=str(tmp_path), env=env)


def test_tick_runner_exits_clean_without_any_plugin(tmp_path):
    """플러그인을 다 끈 `python3 tick.py` 가 0 으로 끝나고 플러그인 tick·등록 실패 줄이 없다(자식 프로세스 쪽)."""
    out = _run_tick(tmp_path, _child_env(tmp_path, WATCHDOG_PLUGINS="", WATCHDOG_PLUGIN_PATH=""))
    assert out.returncode == 0, out.stderr
    assert "[tick]" not in out.stderr and "등록 실패" not in out.stderr, out.stderr


def test_tick_main_as_dunder_main_sees_registered_ticks(tmp_path):
    """timer 는 tick.py 를 `__main__` 으로 돈다. 등록부가 `import tick` 으로 넣은 일이 그 `TICKS` 에
    보여야 한다 — 별칭이 없으면 표가 둘이 되어 플러그인 tick 이 조용히 영영 안 돈다."""
    root = tmp_path / "pl"
    d = root / "zz"
    d.mkdir(parents=True)
    out_file = tmp_path / "ran.txt"
    (d / "plugin.py").write_text(textwrap.dedent(f'''
        def _write(now):
            with open({str(out_file)!r}, "w") as f:
                f.write(str(now))
        def register(reg):
            reg.tick("zz_write", _write)
    '''), encoding="utf-8")
    out = _run_tick(tmp_path, _child_env(tmp_path, WATCHDOG_PLUGINS="zz",
                                         WATCHDOG_PLUGIN_PATH=str(root)))
    assert out.returncode == 0, out.stderr
    assert out_file.is_file() and out_file.read_text().isdigit(), out.stderr
    assert "[tick]" not in out.stderr, out.stderr


def test_tick_main_survives_selfcheck_failure(core_six, monkeypatch, capsys):
    """자체 점검이 던져도 나머지 핵심 다섯은 돈다 — 실패는 stderr 한 줄이다."""
    def boom(now):
        raise RuntimeError("자체 점검 고장")
    monkeypatch.setattr(selfcheck, "run", boom)
    tick.main(now=1)
    assert core_six == CORE_SIX[1:]
    err = [ln for ln in capsys.readouterr().err.splitlines() if "자체 점검 고장" in ln]
    assert len(err) == 1, err


def test_tick_main_survives_retract_failure(core_six, monkeypatch, capsys):
    """거두기(이슈 #2354)가 던져도 뒤따르는 핵심 점검은 돈다 — 실패는 stderr 한 줄이다. 막힘 판정이 이번 회차
    상태 맵을 읽도록 `check_agents` 바로 뒤에 돈다."""
    def boom(conn, **kw):
        raise RuntimeError("거두기 고장")
    monkeypatch.setattr(retract, "sweep", boom)
    tick.main(now=1)
    assert core_six == [s for s in CORE_SIX if s != "retract"]
    err = [ln for ln in capsys.readouterr().err.splitlines() if "거두기 고장" in ln]
    assert len(err) == 1, err


def test_tick_main_survives_work_sweep_failure(core_six, monkeypatch, capsys):
    """일 끝남 그물(이슈 #20134 판 B)이 던져도 조용시간 digest 부터는 돈다 — 실패는 stderr 한 줄이다."""
    def boom(conn, **kw):
        raise RuntimeError("그물 고장")
    monkeypatch.setattr(workspan, "sweep", boom)
    tick.main(now=1)
    assert core_six == [s for s in CORE_SIX if s != "workspan"]
    assert len([ln for ln in capsys.readouterr().err.splitlines() if "그물 고장" in ln]) == 1


def test_tick_main_survives_perm_ask_failure(core_six, monkeypatch, capsys):
    """권한 요청 다시 알리기(이슈 #20020)가 던져도 조용시간 digest 부터는 돈다."""
    def boom(conn, **kw):
        raise RuntimeError("다시 알리기 고장")
    monkeypatch.setattr(tick, "check_perm_asks", boom)
    tick.main(now=1)
    assert core_six == [s for s in CORE_SIX if s != "perm"]
    assert len([ln for ln in capsys.readouterr().err.splitlines() if "다시 알리기 고장" in ln]) == 1


def test_tick_main_survives_repair_check_failure(core_six, monkeypatch, capsys):
    """막힌 자동 수리 점검(이슈 #20277)이 던져도 거두기부터는 돈다."""
    def boom(conn, **kw):
        raise RuntimeError("막힘 점검 고장")
    monkeypatch.setattr(tick, "check_repairs", boom)
    tick.main(now=1)
    assert core_six == [s for s in CORE_SIX if s != "repairs"]
    assert len([ln for ln in capsys.readouterr().err.splitlines() if "막힘 점검 고장" in ln]) == 1


def test_tick_main_survives_update_check_failure(core_six, monkeypatch, capsys):
    """새 버전 확인(이슈 #20310)이 던져도 감시기는 끝까지 돈다 — 앞의 핵심은 이미 돌았고 저절로 깔기도 이어 돈다. 실패는 stderr 한 줄."""
    def boom(now=None):
        raise RuntimeError("확인 고장")
    monkeypatch.setattr(updateinfo, "tick_check", boom)
    tick.main(now=1)
    assert core_six == [s for s in CORE_SIX if s != "update"]
    assert len([ln for ln in capsys.readouterr().err.splitlines() if "확인 고장" in ln]) == 1


def test_tick_main_survives_auto_update_failure(core_six, monkeypatch, capsys):
    """새 버전 저절로 깔기(이슈 #20877)가 던져도 감시기는 끝까지 돈다."""
    def boom(now=None):
        raise RuntimeError("깔기 고장")
    monkeypatch.setattr(autoupdate, "tick", boom)
    tick.main(now=1)
    assert core_six == CORE_SIX[:-1]
    assert len([ln for ln in capsys.readouterr().err.splitlines() if "깔기 고장" in ln]) == 1
