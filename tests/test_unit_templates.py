"""저장소의 유닛 템플릿(이슈 #1053, 3단계 판 D) — 핵심 `systemd/*.in` 과 플러그인 `<플러그인>/systemd/*.in`.

`test_units.py` 가 렌더 엔진을 임시 트리에서 잰다면 여기는 진짜 템플릿을 잰다. 사용자 site.toml 로 렌더한
결과가 설치본과 글자 단위로 같은지는 pytest 가 아니라 라이브 대조다(계획 판 D ⑬ — 사용자 경로 글자를
tests 에 적으면 그물에 걸리고, 노트북 게이트에는 사용자 site.toml 이 없다).

자식 프로세스는 관제소 설정 이름(`WATCHDOG_*` 등)을 지운 깨끗한 env 에서 시작한다(`test_site.py` 와 같은 꼴)."""
import glob
import json
import os
import re
import subprocess
import sys

import test_personal_literals as net
import units

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PERSONAL = os.path.join(os.path.dirname(WD), "watchdog-personal")
SCRUB_PREFIXES = ("WATCHDOG_", "OPS_SVC_", "ESQ_CS_", "PYTEST_")

# 핵심이 소유하는 유닛(계획 판 D ⑤) — 감시 tick, 배치, 머지 워커, 백업, 이슈 리마인더, 대화 색인, 콘솔.
CORE_UNITS = sorted([
    "backup-state.service", "backup-state.timer", "batch.service", "batch.timer", "console.service",
    "issue-remind.service", "issue-remind.timer", "merge-worker.service", "merge-worker.timer",
    "talk-index.service", "talk-index.timer", "watchdog.service", "watchdog.timer"])

# 핵심·팀 플러그인 템플릿에 글자로 남는 홈 아래 경로 — {(상대경로, 글자): 이유}. 상태 뿌리는 `@WD_HOME@` 이다(이슈 #20204).
UNIT_HOME_PATHS = {
    ("plugins/meetings/systemd/stt-ingest.path.in", "%h/stt-inbox"):
        "받은 편지함 자리 — 같은 글자를 bin/stt-ingest(`$HOME/stt-inbox`)가 쓴다",
}


def _clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(SCRUB_PREFIXES)}
    env.update(extra)
    return env


def _child_render(tmp_path, **extra):
    """사이트 설정 없이(없는 파일) 자식 프로세스에서 렌더 → {유닛 이름: [소유자, 글]}."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    code = "import json, units; print(json.dumps(units.render()))"
    p = subprocess.run([sys.executable, "-c", code], cwd=WD, capture_output=True, text=True, timeout=120,
                       env=_clean_env(HOME=str(home), WATCHDOG_SITE=str(tmp_path / "nosite.toml"), **extra))
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def _team_templates():
    return sorted(glob.glob(os.path.join(WD, "systemd", "*.in"))
                  + glob.glob(os.path.join(WD, "plugins", "*", "systemd", "*.in")))


def test_unit_templates_have_no_literal_path():
    paths = _team_templates()
    assert len(paths) >= len(CORE_UNITS)
    bad = []
    for p in paths:
        rel = os.path.relpath(p, WD)
        with open(p, encoding="utf-8") as f:
            text = f.read()
        for name, rx in net.RULES.items():
            bad += [f"{rel} [{name}] {m.group(0)}" for m in rx.finditer(text)]
        if "/" + "home" + "/" in text:
            bad.append(f"{rel} [/home/]")
        for m in re.finditer(r"%h/[^\s)`'\"]*", text):
            if (rel, m.group(0)) in UNIT_HOME_PATHS:
                continue
            bad.append(f"{rel} [%h] {m.group(0)}")
    assert bad == [], "템플릿에 사이트 값이 글자로 남았다 — 자리표시자(units.NAMES)로:\n" + "\n".join(bad)


def test_units_follow_enabled_plugins_in_real_tree(tmp_path):
    names = sorted(d for d in os.listdir(os.path.join(WD, "plugins"))
                   if os.path.isfile(os.path.join(WD, "plugins", d, "plugin.py")))
    assert "google" in names
    on = _child_render(tmp_path, WATCHDOG_PLUGIN_PATH="", WATCHDOG_PLUGINS=",".join(names))
    assert {"calsync.service", "calsync.timer", "weekly-report.service", "weekly-report.timer"} <= set(on)
    off = _child_render(tmp_path, WATCHDOG_PLUGIN_PATH="",
                        WATCHDOG_PLUGINS=",".join(n for n in names if n != "google"))
    assert not [n for n in off if n.startswith(("calsync.", "weekly-report."))], sorted(off)
    assert set(CORE_UNITS) <= set(off)
    assert set(on) - set(off) == {"calsync.service", "calsync.timer", "weekly-report.service",
                                  "weekly-report.timer"}


def test_every_template_renders_without_site(tmp_path):
    extra = PERSONAL if os.path.isdir(PERSONAL) else ""
    got = _child_render(tmp_path, WATCHDOG_PLUGIN_PATH=extra)
    want = {os.path.basename(p)[:-len(units.SUFFIX)] for p in _team_templates()}
    if extra:
        want |= {os.path.basename(p)[:-len(units.SUFFIX)]
                 for p in glob.glob(os.path.join(PERSONAL, "*", "systemd", "*.in"))}
    assert set(got) == want
    left = [n for n, (_o, text) in got.items() if "@" in text]
    assert left == [], left


def test_core_owns_thirteen_units():
    got = units.templates(env={"WATCHDOG_PLUGIN_PATH": ""})
    assert sorted(n for o, n, _p in got if o == "core") == CORE_UNITS


def test_talk_index_runs_the_search_indexer_after_the_cache(tmp_path):
    """talk-index 유닛은 캐시를 갱신한 뒤 본문 색인을 한 번 맞춘다(이슈 #1382 결정 2) — 실패는 `-` 로 삼킨다
    (원천 하나의 실패는 색인 원천 상태에 남고, 유닛 failed 는 캐시 갱신 실패만 뜻한다)."""
    got = _child_render(tmp_path, WATCHDOG_PLUGIN_PATH="")
    starts = [ln for ln in got["talk-index.service"][1].splitlines() if ln.startswith("ExecStart=")]
    assert len(starts) == 2 and starts[0].endswith("/talk.py refresh"), starts
    assert starts[1].startswith("ExecStart=-") and starts[1].endswith("/indexer.py once"), starts


def test_unit_templates_leave_site_values_to_site():
    """알림 발송처와 개인 플러그인 경로는 사이트 설정(`[notify] sinks`·`[plugins] path`)이 준다(결정 1049.f3).
    유닛 env 에 다시 박으면 사이트 설정과 두 벌이 되고, 한쪽만 고친 날 유닛마다 다른 값을 본다."""
    paths = _team_templates()
    if os.path.isdir(PERSONAL):
        paths += sorted(glob.glob(os.path.join(PERSONAL, "*", "systemd", "*.in")))
    bad = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                if line.startswith(("Environment=WATCHDOG_NOTIFY_SINKS", "Environment=WATCHDOG_PLUGIN_PATH")):
                    bad.append(f"{os.path.relpath(p, os.path.dirname(WD))}:{i}: {line.strip()}")
    assert bad == [], bad


def test_jira_cred_comes_from_state_root_placeholder():
    """세 서비스의 Jira 자격 파일은 상태 뿌리 자리표시자로 읽는다(이슈 #20204 판 2) — 이름 있는 벌은 제 뿌리를 본다."""
    for rel in ("systemd/console.service.in", "systemd/batch.service.in", "systemd/merge-worker.service.in"):
        with open(os.path.join(WD, rel), encoding="utf-8") as f:
            assert "EnvironmentFile=-@WD_HOME@/jira-cred\n" in f.read(), rel
