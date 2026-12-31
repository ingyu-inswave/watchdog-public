"""플러그인을 모두 끈 관제소(판 H, #1023) — 핵심만으로 콘솔·감시 tick·배치 timer 가 선다.

팀 선택 넷과 개인 묶음을 다 끈 설치(`WATCHDOG_PLUGINS=""`, `WATCHDOG_PLUGIN_PATH=""`)가 2단계의 종착점이다.
켠 실행은 플러그인 디렉터리가 이미 sys.path 에 있어 핵심이 몰래 플러그인 모듈에 기대도 초록이므로, 끈 꼴은
자식 프로세스에서만 잴 수 있다(`HOME`·`WATCHDOG_TRACKER_DB` 임시 — 운영 상태를 안 건드린다).

`claude`·`tmux`·`ssh` 는 실패하는 가짜를 PATH 앞에 둔다 — 배치 timer 의 세션 정리가 진짜 세션 목록을
묻지 않게 한다(조회 실패는 「정리 건너뜀」으로 접힌다).

하단 탭 첫 칸은 꺼진 설치에서도 숨기지 않는다 — 옛 「지금」(`/`) 칸은 이슈 화면으로 합쳐져 첫 칸은 `/issues` 다(이슈 #1214·#20145,
이 파일이 그 짝을 박는다)."""
import json
import os
import re
import sqlite3
import subprocess
import sys

import pytest

_WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 플러그인이 하나도 없을 때 배치 카탈로그 — 핵심 다섯(`test_plugin_slots_g.test_catalog_has_core_jobs_when_only_core`,
# 판 깨우기는 이슈 #1779).
_CORE_JOBS = {"cut-gate-effect", "hold-review", "issue-steward", "issue-triage", "pan-wake", "dispose-digest", "dispose-release", "dispose-sample", "retention-measure",
              "secretary-renew", "secretary-swap", "console-copy", "stale-sweep", "stray-procs", "tmp-sweep", "usage-scan", "usage-share", "map-layout",
              "map-names"}
_PAGES = ("/issues", "/merge", "/batch", "/settings", "/notifications")


def _off_env(tmp):
    """다 끈 실행의 환경. 부모의 켤 목록·경로는 지우고 빈 값으로 다시 건다. `PYTHONPATH` 도 지운다 —
    물려받으면 플러그인 디렉터리가 sys.path 에 남아 끈 꼴이 아니게 된다
    (`watchdog-personal/claude_accounts/tests/test_claude_accounts_plugin.py` 선례)."""
    home = tmp / "home"
    home.mkdir()
    fake = tmp / "fakebin"
    fake.mkdir()
    for name in ("claude", "tmux", "ssh"):
        p = fake / name
        p.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        p.chmod(0o755)
    env = {k: v for k, v in os.environ.items()
           if k not in ("WATCHDOG_PLUGINS", "WATCHDOG_PLUGIN_PATH", "PYTHONPATH")}
    env.update({"HOME": str(home), "WATCHDOG_TRACKER_DB": str(tmp / "t.db"),
                "WATCHDOG_PLUGINS": "", "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_RELAY_SSH": "",
                "XDG_RUNTIME_DIR": str(home),        # 사용자 systemd 없음 — 세션 조회가 진짜 scope 를 안 띄운다(이슈 #20710)
                "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}"})
    return env


def _run(args, env):
    return subprocess.run([sys.executable, *args], cwd=_WD, env=env,
                          capture_output=True, text=True, timeout=180)


# ── 콘솔(자식 프로세스) ─────────────────────────────────────────────────────

_CONSOLE_PROBE = r'''
import json, os, re, sys
sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
import console, ui
from helpers import LiveConsole
with LiveConsole() as lc:
    root_status, root_loc, _body = lc.get_raw("/")
    pages = {p: lc.get_raw(p)[0] for p in PAGES}
nav = ui.nav("/issues")
print(json.dumps({
    "root": [root_status, root_loc], "pages": pages,
    "plugins": sorted([r.name, r.state] for r in console.PLUGINS),
    "tabs": re.findall(r'<a href="([^"]*)"', nav),
}))
'''.replace("PAGES", repr(_PAGES))


@pytest.fixture(scope="module")
def off_console(tmp_path_factory):
    """다 끈 콘솔의 상태와 stderr. 콘솔 import 가 무거워 모듈에서 한 번만 띄운다."""
    p = _run(["-c", _CONSOLE_PROBE], _off_env(tmp_path_factory.mktemp("all-off")))
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1]), p.stderr


def test_root_is_now_when_all_off(off_console):
    """`/` 는 이슈 화면으로 302 한다(이슈 #1214 → #20145 판 2) — 플러그인을 다 꺼도 같다."""
    st, _err = off_console
    assert st["root"] == [302, "/issues"]


def test_core_pages_render_when_all_off(off_console):
    st, _err = off_console
    assert st["pages"] == {p: 200 for p in _PAGES}


def test_no_plugin_loaded_and_none_reported_off(off_console):
    """켠 플러그인 0 — 다 꺼진 것은 「꺼짐 알림」(적재 실패) 이 아니라 설정이다."""
    st, err = off_console
    assert st["plugins"] and not [n for n, s in st["plugins"] if s == "loaded"], st["plugins"]
    assert "플러그인 꺼짐" not in err, err[-2000:]


def test_first_tab_is_issues_when_all_off(off_console):
    """「지금」은 이슈 화면으로 합쳐 하단 탭에서 빠졌다(#20145 판 2) — 다 끈 설치도 첫 칸은 「작업」(`/issues`)이고 `/` 칸은 없다."""
    st, _err = off_console
    assert st["tabs"][0] == "/issues" and "/" not in st["tabs"]


# ── 감시 tick·배치 timer(자식 프로세스) ─────────────────────────────────────

_TICK_PROBE = r'''
import json, plugin_registry, tick
plugin_registry.load_headless(tick.HEADLESS)
tick.run(1760500000)
print(json.dumps({"ticks": [n for n, _ in tick.TICKS],
                  "failed": sorted(map(list, plugin_registry.HEADLESS_FAILED))}))
'''


def test_tick_headless_load_runs_when_all_off(tmp_path):
    """감시 timer 가 싣는 화면 밖 자리(`tick.HEADLESS`)는 빈 켤 목록에서 아무것도 안 싣고 끝난다.
    `tick.main` 전체가 아니라 적재와 플러그인 일 러너까지다 — 뒤의 핵심 다섯은 세션·조정자 상태를 본다."""
    p = _run(["-c", _TICK_PROBE], _off_env(tmp_path))
    assert p.returncode == 0, p.stderr[-2000:]
    assert "적재 실패" not in p.stderr, p.stderr[-2000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out == {"ticks": [], "failed": []}


def test_batch_timer_runs_when_all_off(tmp_path):
    """배치 timer 의 길(`python3 batch.py <시각>`) — 플러그인 잡 적재가 빈 목록으로 끝나고 exit 0 이다.
    새 설치라 카탈로그 핵심 셋이 이 회차에 심기기만 하고 뜨지는 않는다(`run_due` 문서). 심긴 잡 키가 핵심
    셋 안이어야 이 시험이 「끈」 실행을 잰다 — 켠 실행이면 google 잡이 함께 심겨 빨강이다."""
    p = _run(["batch.py", "2026-10-15T08:00:00"], _off_env(tmp_path))
    assert p.returncode == 0, p.stderr[-2000:]
    assert "적재 실패" not in p.stderr, p.stderr[-2000:]
    assert not re.search(r"\[batch\] \S+: ok", p.stderr), p.stderr[-2000:]
    conn = sqlite3.connect(tmp_path / "t.db")
    try:
        keys = {k for (k,) in conn.execute("SELECT key FROM batch_job")}
    finally:
        conn.close()
    assert keys and keys <= _CORE_JOBS, sorted(keys)
