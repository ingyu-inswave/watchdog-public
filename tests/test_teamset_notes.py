"""팀 설정 확인받는 칸의 결과 문장(이슈 #20575 Task 5) — 핵심 칸이 두 묶음에 빠짐없이, 겹침 없이 서고 문장이 모든 값에 난다."""
from types import SimpleNamespace

import defaults
import teamset_notes as tn

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _core_keys():
    """핵심 칸의 키 — 플러그인이 전역 `defaults.SPECS` 에 칸을 더하는 환경(WATCHDOG_PERSONAL_SRC)과 상관없이 같게, 플러그인 없는 새 프로세스에서 읽는다."""
    env = {k: v for k, v in os.environ.items() if k != "WATCHDOG_PERSONAL_SRC"}
    out = subprocess.run([sys.executable, "-c", "import json,defaults;print(json.dumps([s.key for s in defaults.SPECS]))"],
                         cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout
    return json.loads(out.splitlines()[-1])


CORE_KEYS = _core_keys()
CORE = {s.key: s for s in defaults.SPECS if s.key in set(CORE_KEYS)}


def test_every_core_spec_is_in_exactly_one_group():
    for k in CORE_KEYS:
        assert (k in tn.ASK) != (k in tn.PLAIN), f"새 설정 칸 {k} 를 teamset_notes 의 ASK 나 PLAIN 에 넣어라"
    assert not set(tn.ASK) - set(CORE_KEYS) and not set(tn.PLAIN) - set(CORE_KEYS)
    assert not set(tn.ASK) & set(tn.PLAIN)


def test_asked_count():
    """시안의 33칸에 조수 낮 교체 둘(이슈 #20568)과 단계마다의 동시 수 다섯(이슈 #20610), 방향 셋(이슈 #20611), 구동기 둘(이슈 #20632)과
    일꾼의 구동기 둘(이슈 #20731),
    녹음 소리를 지우는 날 하나(이슈 #20346) — 사람이 안 눌러도 관제소가 세션에 일을 시키거나 팀원의 것을 지우는 칸이다.
    폰에서 받을 폴더 하나(이슈 #20704)는 받아 적는 자료를 정한다. 묻지 않고 정하기 여섯(이슈 #20794)은 세션이 승인 없이 정하는 폭이다.
    새 버전 저절로 깔기 하나(이슈 #20877)는 팀원의 관제소를 스스로 다시 켠다. PC 에 붙기를 켜는 둘(이슈 #20898)은 셸 접근이다."""
    assert len(tn.ASK) == 59
    assert {"secretary.swap_at", "secretary.swap_idle"} <= set(tn.ASK)
    assert {"launch.queue_low", "launch.queue_high", "launch.spawn_low", "launch.spawn_high", "launch.high_open"} <= set(tn.ASK)
    assert {"launch.mode", "launch.auto_mode", "launch.spawn_mode"} <= set(tn.ASK)
    assert {"desk.code_open", "nav.retap"} <= tn.PLAIN


def _values(s):
    if s.kind == "bool":
        return ["1", "0"]
    if s.kind == "text":
        return ["", "글"]
    vals = [str(v) for v, _l in s.options]
    if s.kind == "int" and defaults.spec_bounds(s):
        lo, hi, _st = defaults.spec_bounds(s)
        vals += [str(lo), str(hi), str((lo + hi) // 2)]
    return vals


def test_every_value_has_a_sentence():
    for k in tn.ASK:
        s = CORE[k]
        assert tn.asks(s)
        for raw in _values(s):
            n = tn.note(s, raw)
            assert n and "{" not in n and "}" not in n, (k, raw, n)


def test_choice_and_onoff_have_per_option_sentence_without_fallback():
    for k, tbl in tn.ASK.items():
        s = CORE[k]
        if s.kind == "bool":
            assert {"1", "0"} <= set(tbl), k
        elif s.kind == "select" and "*" not in tbl:
            assert {str(v) for v, _l in s.options} <= set(tbl), k


def test_plain_gives_empty_note():
    s = CORE["nav.retap"]
    assert not tn.asks(s) and tn.note(s, "x") == ""


def test_shown_and_unit():
    assert tn.shown(CORE["tmpsweep.days"], "3") == "3일"
    assert tn.shown(CORE["tmpsweep.days"], "9") == "9일"
    assert tn.shown(CORE["launch.queue_cap"], "0") == "0 (끔)"
    assert tn.shown(CORE["merge.auto"], "1") == "켬"
    assert tn.shown(CORE["merge.auto"], "0") == "끔"
    assert tn.shown(CORE["steward.focus"], "") == "빈 값"
    assert tn.shown(CORE["mark.to"], "inbox") == "내 인박스에 담는다"


def test_unit_matches_settings_page():
    import settings_page
    s = CORE["tmpsweep.pytest_hours"]
    assert tn._unit(s) == settings_page._unit(s) == "시간"


def test_note_text():
    assert tn.note(CORE["launch.spawn_cap"], "3") == "팀원 PC 마다 세션이 한꺼번에 3개까지 돈다."
    assert tn.note(CORE["launch.queue_cap"], "0").startswith("승인된 이슈를 팀원이 손으로")
    assert tn.note(CORE["launch.queue_cap"], "2") == "팀원 PC 마다 이슈가 저절로 2개까지 뜬다."
    assert tn.note(CORE["issue.channel"], "메일") == "새 이슈의 전달 채널이 「메일」로 적힌다."
    assert tn.note(CORE["merge.auto"], "0") == "머지마다 사람이 승인해야 한다."


def _plugin(team_ask, kind="bool", label="알림 켜기"):
    return SimpleNamespace(key="x.plug", label=label, kind=kind, options=(), default="1",
                           validate=lambda r: r == "1", team_ask=team_ask)


def test_plugin_rule_and_fallback_sentence():
    assert tn.asks(_plugin(None)) and tn.asks(_plugin(True)) and not tn.asks(_plugin(False))
    assert tn.note(_plugin(False), "1") == ""
    assert tn.note(_plugin(None), "1") == "팀원 관제소의 「알림 켜기」가 켬이 된다"
    assert tn.note(_plugin(None, label="알림"), "0") == "팀원 관제소의 「알림」이 끔이 된다"
