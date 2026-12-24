"""subagent 모델 채우기(이슈 #20339) — 플러그인 훅 `claude-plugin/hooks/subagent-model.py`, 설정 여섯, 정의의 모델.

판단 함수(`decide`)는 순수라 입력 dict 와 설정값으로 잰다. 설정 읽기는 이 시험의 임시 DB(루트 conftest 가 `tracker.DB_PATH`
를 tmp 로 돌린다)로, 끝에서 끝은 서브프로세스로 잰다 — 어느 쪽도 운영 `~/.watchdog` 를 읽지 않는다."""
import importlib.util
import json
import os
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import defaults  # noqa: E402
import tracker  # noqa: E402

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(WD, "claude-plugin")
HOOK = os.path.join(PLUGIN, "hooks", "subagent-model.py")
KEYS = ("subagent.model_default", "subagent.model_review", "subagent.model_check",
        "subagent.model_recipient", "subagent.model_uiux", "subagent.model_qa")
WANT_FACTORY = {"subagent.model_default": "sonnet", "subagent.model_review": "opus", "subagent.model_check": "opus",
                "subagent.model_recipient": "sonnet", "subagent.model_uiux": "opus", "subagent.model_qa": "opus"}

EFFORT_KEYS = tuple(k.replace("model_", "effort_") for k in KEYS)
ALL_FACTORY = dict(WANT_FACTORY, **{k: "inherit" for k in EFFORT_KEYS})

_spec = importlib.util.spec_from_file_location("subagent_model_hook", HOOK)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


def _data(subagent_type=None, model=None, mode="default", tool="Agent", effort=None, **extra):
    ti = {"description": "일", "prompt": "해라"}
    if subagent_type is not None:
        ti["subagent_type"] = subagent_type
    if model is not None:
        ti["model"] = model
    if effort is not None:
        ti["effort"] = effort
    d = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti, "permission_mode": mode,
         "session_id": "s-1", "tool_use_id": "toolu_1"}
    d.update(extra)
    return d


FACT = dict(WANT_FACTORY)
FULL = dict(ALL_FACTORY)


def _all_outputs():
    """여러 갈래의 출력 — `allow` 가 어디에도 없음을 재는 표본."""
    outs = []
    for st in (None, "", "general-purpose", "claude", "code-reviewer", "watchdog:code-reviewer",
               "watchdog:independent-checker", "watchdog:recipient-checker", "ui-ux-expert", "qa-expert",
               "Explore", "fork"):
        for mode in ("default", "auto", "bypassPermissions", "acceptEdits", "plan", None):
            for model in (None, "", "opus"):
                for effort in (None, "low"):
                    for settings in (FACT, dict(FULL, **{k: "max" for k in EFFORT_KEYS})):
                        out, _rec = hook.decide(_data(st, model, mode, effort=effort), settings)
                        outs.append(out)
    return outs


# ── 판단 함수 ────────────────────────────────────────────────────────────────

def test_named_model_is_untouched():
    for mode in ("default", "auto"):
        assert hook.decide(_data("general-purpose", "opus", mode), FACT) == (None, None)
        assert hook.decide(_data("watchdog:code-reviewer", "haiku", mode), FACT) == (None, None)


def test_general_purpose_fills_sonnet_without_permission_decision():
    for st in (None, "", "general-purpose", "claude"):
        out, rec = hook.decide(_data(st), FACT)
        hso = out["hookSpecificOutput"]
        assert hso["hookEventName"] == "PreToolUse"
        assert "permissionDecision" not in hso and "permissionDecisionReason" not in hso
        assert hso["updatedInput"]["model"] == "sonnet"
        # 나머지 입력은 그대로 실린다
        assert hso["updatedInput"]["prompt"] == "해라" and hso["updatedInput"]["description"] == "일"
        assert rec == {"subagent_type": st or "general-purpose", "model": "sonnet", "action": "fill"}


def test_empty_model_string_counts_as_unnamed():
    out, _rec = hook.decide(_data("general-purpose", "  "), FACT)
    assert out["hookSpecificOutput"]["updatedInput"]["model"] == "sonnet"


@pytest.mark.parametrize("st,want", [
    ("code-reviewer", "opus"), ("watchdog:code-reviewer", "opus"), ("watchdog:independent-checker", "opus"),
    ("watchdog:recipient-checker", "sonnet"), ("ui-ux-expert", "opus"), ("qa-expert", "opus")])
def test_named_roles_fill_their_setting(st, want):
    out, rec = hook.decide(_data(st), FACT)
    assert out["hookSpecificOutput"]["updatedInput"]["model"] == want
    assert rec["action"] == "fill" and rec["subagent_type"] == st


def test_task_tool_name_is_handled_too():
    out, _rec = hook.decide(_data("general-purpose", tool="Task"), FACT)
    assert out["hookSpecificOutput"]["updatedInput"]["model"] == "sonnet"


@pytest.mark.parametrize("st", ["Explore", "Plan", "fork", "statusline-setup", "hookify:conversation-analyzer",
                                "watchdog:other"])
def test_unknown_types_are_untouched(st):
    assert hook.decide(_data(st), FACT) == (None, None)


def test_other_events_and_tools_are_untouched():
    assert hook.decide(_data(tool="Bash"), FACT) == (None, None)
    assert hook.decide(dict(_data(), hook_event_name="PostToolUse"), FACT) == (None, None)
    assert hook.decide(dict(_data(), tool_input="x"), FACT) == (None, None)
    assert hook.decide("x", FACT) == (None, None)


def test_inherit_or_unreadable_value_is_untouched():
    assert hook.decide(_data("general-purpose"), dict(FACT, **{"subagent.model_default": "inherit"})) == (None, None)
    assert hook.decide(_data("general-purpose"), dict(FACT, **{"subagent.model_default": "gpt"})) == (None, None)
    assert hook.decide(_data("general-purpose"), None) == (None, None)
    # 다른 역할은 제 값대로
    out, _rec = hook.decide(_data("code-reviewer"), dict(FACT, **{"subagent.model_default": "inherit"}))
    assert out["hookSpecificOutput"]["updatedInput"]["model"] == "opus"


def test_setting_value_wins_over_factory():
    out, _rec = hook.decide(_data("general-purpose"), dict(FACT, **{"subagent.model_default": "haiku"}))
    assert out["hookSpecificOutput"]["updatedInput"]["model"] == "haiku"


def test_auto_mode_denies_with_the_model_and_no_updated_input():
    out, rec = hook.decide(_data("general-purpose", mode="auto"), FACT)
    hso = out["hookSpecificOutput"]
    assert hso["permissionDecision"] == "deny"
    assert "updatedInput" not in hso
    reason = hso["permissionDecisionReason"]
    assert 'model "sonnet"' in reason and "subagent 모델" in reason and "opus" in reason
    assert rec == {"subagent_type": "general-purpose", "model": "sonnet", "action": "ask"}
    out, _rec = hook.decide(_data("code-reviewer", mode="auto"), dict(FACT, **{"subagent.model_review": "sonnet"}))
    assert 'model "sonnet"' in out["hookSpecificOutput"]["permissionDecisionReason"]


def test_never_allow():
    outs = _all_outputs()
    assert any(outs)
    for out in outs:
        if out is None:
            continue
        assert out["hookSpecificOutput"].get("permissionDecision") in (None, "deny")
        assert "allow" not in json.dumps(out)


# ── effort ──────────────────────────────────────────────────────────────────

def test_effort_only_when_model_given():
    s = dict(FULL, **{"subagent.effort_default": "max"})
    out, rec = hook.decide(_data("general-purpose", model="haiku"), s)
    got = out["hookSpecificOutput"]["updatedInput"]
    assert (got["model"], got["effort"]) == ("haiku", "max")
    assert rec == {"subagent_type": "general-purpose", "effort": "max", "action": "fill-effort"}


def test_caller_effort_wins():
    s = dict(FULL, **{"subagent.effort_default": "max"})
    out, rec = hook.decide(_data("general-purpose", effort="low"), s)
    assert out["hookSpecificOutput"]["updatedInput"]["effort"] == "low"
    assert rec == {"subagent_type": "general-purpose", "model": "sonnet", "action": "fill"}
    # 둘 다 적은 호출은 손대지 않는다
    for mode in ("default", "auto"):
        assert hook.decide(_data("general-purpose", "opus", mode, effort="low"), s) == (None, None)


def test_factory_leaves_effort_out():
    out, rec = hook.decide(_data("general-purpose"), FULL)
    assert "effort" not in out["hookSpecificOutput"]["updatedInput"] and "effort" not in rec
    assert hook.decide(_data("general-purpose", "opus"), FULL) == (None, None)


def test_model_and_effort_fill_one_line():
    s = dict(FULL, **{"subagent.effort_review": "max"})
    out, rec = hook.decide(_data("code-reviewer"), s)
    got = out["hookSpecificOutput"]["updatedInput"]
    assert (got["model"], got["effort"]) == ("opus", "max") and "permissionDecision" not in out["hookSpecificOutput"]
    assert rec == {"subagent_type": "code-reviewer", "model": "opus", "effort": "max", "action": "fill"}


def test_effort_fills_when_model_is_inherit():
    s = dict(FULL, **{"subagent.model_default": "inherit", "subagent.effort_default": "low"})
    out, rec = hook.decide(_data("general-purpose"), s)
    got = out["hookSpecificOutput"]["updatedInput"]
    assert "model" not in got and got["effort"] == "low" and rec["action"] == "fill-effort"


def test_unreadable_effort_is_left_out():
    out, rec = hook.decide(_data("general-purpose"), dict(FULL, **{"subagent.effort_default": "ultra"}))
    assert "effort" not in out["hookSpecificOutput"]["updatedInput"] and "effort" not in rec


def test_auto_mode_asks_for_effort_that_differs_from_the_definition():
    s = dict(FULL, **{"subagent.effort_review": "max"})
    for st in ("code-reviewer", "watchdog:code-reviewer"):
        out, rec = hook.decide(_data(st, mode="auto"), s)
        hso = out["hookSpecificOutput"]
        assert hso["permissionDecision"] == "deny" and "updatedInput" not in hso
        reason = hso["permissionDecisionReason"]
        assert 'effort "max"' in reason and 'model "' not in reason and "subagent 모델" in reason
        assert rec == {"subagent_type": st, "effort": "max", "action": "ask"}
    # 정의와 같은 effort 는 훅 없이도 그 값이라 조용하다
    assert hook.decide(_data("code-reviewer", mode="auto"), dict(FULL, **{"subagent.effort_review": "high"})) == (None, None)
    # 정의 없는 기본 역할의 effort 는 세션 값이라 모른다 — 모델이 env 와 같아도 effort 는 되돌린다
    out, rec = hook.decide(_data("general-purpose", mode="auto"), dict(FULL, **{"subagent.effort_default": "high"}),
                           "sonnet")
    assert rec == {"subagent_type": "general-purpose", "effort": "high", "action": "ask"}


def test_auto_mode_asks_for_both_at_once():
    s = dict(FULL, **{"subagent.model_review": "sonnet", "subagent.effort_review": "max"})
    out, rec = hook.decide(_data("code-reviewer", mode="auto"), s)
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert 'model "sonnet"' in reason and 'effort "max"' in reason
    assert rec == {"subagent_type": "code-reviewer", "model": "sonnet", "effort": "max", "action": "ask"}


def test_auto_mode_sentence_for_one_missing_argument():
    """빠진 인자가 하나면 그 인자만 말한다. 모델만 빠진 문장은 모델만 채우던 때와 글자 그대로 같다."""
    out, _rec = hook.decide(_data("code-reviewer", mode="auto"), dict(FACT, **{"subagent.model_review": "sonnet"}))
    assert out["hookSpecificOutput"]["permissionDecisionReason"] == (
        "이 Agent 호출에 model 이 없다. 관제소 설정 「subagent 모델」의 머지 리뷰(`code-reviewer`) 값은 sonnet 이다. "
        "같은 호출을 model \"sonnet\" 을 넣어 다시 불러라(계획서 task 가 opus 를 정했으면 그 값을 넣는다).")
    out, rec = hook.decide(_data("code-reviewer", "opus", "auto"), dict(FULL, **{"subagent.effort_review": "max"}))
    assert out["hookSpecificOutput"]["permissionDecisionReason"] == (
        "이 Agent 호출에 effort 가 없다. 관제소 설정 「subagent 모델」의 머지 리뷰 effort(`code-reviewer`) 값은 max 이다. "
        "같은 호출을 effort \"max\" 를 넣어 다시 불러라(계획서 task 가 다른 값을 정했으면 그 값을 넣는다).")
    assert list(rec) == ["subagent_type", "effort", "action"]
    out, _rec = hook.decide(_data("code-reviewer", "opus", "auto"), dict(FULL, **{"subagent.effort_review": "medium"}))
    assert 'effort "medium" 을 넣어' in out["hookSpecificOutput"]["permissionDecisionReason"]


def test_without_hook_knows_fable():
    for env in ("fable", "claude-fable-5-2"):
        assert hook.without_hook("general-purpose", "subagent.model_default", env) == "fable", env


# ── 설정 읽기 ────────────────────────────────────────────────────────────────

def test_read_settings_factory_then_saved_values():
    conn = tracker.connect()
    conn.close()
    assert hook.read_settings(tracker.DB_PATH) == ALL_FACTORY
    conn = tracker.connect()
    tracker.setting_set(conn, "subagent.model_default", "haiku")
    tracker.setting_set(conn, "subagent.model_review", "inherit")
    tracker.setting_set(conn, "subagent.model_qa", "엉뚱")          # 고를 수 없는 값은 공장값
    tracker.setting_set(conn, "subagent.effort_review", "max")
    tracker.setting_set(conn, "subagent.effort_qa", "엉뚱")
    conn.close()
    got = hook.read_settings(tracker.DB_PATH)
    assert got == dict(ALL_FACTORY, **{"subagent.model_default": "haiku", "subagent.model_review": "inherit",
                                       "subagent.effort_review": "max"})
    # 훅의 판정이 설정 화면의 판정(`defaults.get`)과 같다
    conn = tracker.connect()
    try:
        assert got == {k: defaults.get(conn, k) for k in KEYS + EFFORT_KEYS}
    finally:
        conn.close()


def _team_text(kind, value):
    if kind == "none":
        return None
    if kind == "broken":
        return "{깨진"
    if kind == "list":
        return "[]"
    d = {"value": value, "mode": "default", "by": "a", "at": "t", "seq": 1}
    d.update({"default": {}, "lock": {"mode": "lock"}, "released": {"value": "", "mode": ""},
              "bad_value": {"value": "엉뚱"}, "bad_mode": {"mode": "force"}, "int_value": {"value": 3},
              "lock_inherit": {"mode": "lock", "value": "inherit"}}[kind])
    return json.dumps(d)


@pytest.mark.parametrize("team", ["none", "default", "lock", "released", "bad_value", "bad_mode", "int_value",
                                  "broken", "list", "lock_inherit"])
@pytest.mark.parametrize("marked", [False, True])
@pytest.mark.parametrize("key,team_value,row", [
    *(("subagent.model_review", "haiku", r) for r in (None, "opus", "sonnet", "haiku", "fable", "inherit", "엉뚱")),
    *(("subagent.effort_review", "low", r) for r in (None, "inherit", "low", "high", "max", "엉뚱")),
])
def test_read_settings_matches_defaults_resolve_for_every_row_combination(key, team_value, row, marked, team):
    """훅이 따로 든 값의 차례가 `defaults.resolve` 와 행 조합 전수(내 행 없음·공장값·다른 값 × 표지 × 사본 없음·기본·잠금·꼴 밖)에서
    같다. 갈리면 화면이 보인 값과 훅이 채운 모델이 다르다."""
    conn = tracker.connect()
    try:
        conn.execute("DELETE FROM setting WHERE key IN (?,?,?)",
                     (key, defaults.TEAM_PREFIX + key, defaults.OWN_PREFIX + key))
        if row is not None:
            conn.execute("INSERT INTO setting(key,value,updated) VALUES(?,?,'t')", (key, row))
        if marked:
            conn.execute("INSERT INTO setting(key,value,updated) VALUES(?,'1','t')", (defaults.OWN_PREFIX + key,))
        text = _team_text(team, team_value)
        if text is not None:
            conn.execute("INSERT INTO setting(key,value,updated) VALUES(?,?,'t')", (defaults.TEAM_PREFIX + key, text))
        conn.commit()
        want = defaults.get(conn, key)
    finally:
        conn.close()
    assert hook.read_settings(tracker.DB_PATH)[key] == want


def test_read_settings_missing_db_is_none(tmp_path):
    assert hook.read_settings(str(tmp_path / "없음.db")) is None
    assert not (tmp_path / "없음.db").exists()


# ── 설정 여섯(모델 칸)과 훅 표의 짝 ─────────────────────────────────────────────────────

def test_six_specs_with_factory_values():
    assert tuple(k for k in defaults.keys("subagent") if k.startswith("subagent.model_")) == KEYS
    assert {k: v for k, v in defaults.factory("subagent").items() if k in KEYS} == WANT_FACTORY
    assert dict(defaults.GROUPS)["subagent"] == "subagent 모델"
    for k in KEYS:
        s = defaults.spec(k)
        assert s.kind == "select" and s.scope == "team" and s.help
        assert defaults.choices(k) == ("haiku", "sonnet", "opus", "fable", "inherit")
        assert dict(s.options)["inherit"] == "채우지 않음"


def test_hook_tables_match_specs():
    """훅이 트리 모듈을 싣지 않고 든 표 셋이 설정 레지스트리와 같다 — 갈리면 화면과 훅이 다른 값을 쓴다."""
    assert hook.FACTORY == defaults.factory("subagent")
    assert set(hook.ROLES.values()) == set(KEYS)
    assert hook.EFFORT_KEYS == {k: defaults.effort_key(k) for k in KEYS}
    for k in KEYS:
        assert hook.CHOICES == defaults.choices(k)
        assert hook.EFFORTS == defaults.choices(defaults.effort_key(k))
    assert hook.LABELS == {k: defaults.spec(k).label for k in KEYS + EFFORT_KEYS}


def test_settings_page_shows_the_card():
    import settings_page
    html = settings_page.render_page("TOK")
    if isinstance(html, tuple):
        html = html[-1]
    assert 'id="sec-g-subagent"' in html and "subagent 모델" in html
    for k in KEYS:
        assert f'name="{defaults.form_name(k)}"' in html, k
    assert "채우지 않음" in html


# ── 등록·정의·규칙 ───────────────────────────────────────────────────────────

def test_hooks_json_registers_for_agent_and_task():
    with open(os.path.join(PLUGIN, "hooks", "hooks.json"), encoding="utf-8") as f:
        groups = json.load(f)["hooks"]["PreToolUse"]
    hits = [(g.get("matcher"), h) for g in groups for h in g["hooks"] if "subagent-model.py" in h["command"]]
    assert len(hits) == 1
    matcher, h = hits[0]
    assert matcher == "Agent|Task" and h["timeout"] == 5
    assert os.access(HOOK, os.X_OK)


def _front_model(name):
    with open(os.path.join(PLUGIN, "agents", name), encoding="utf-8") as f:
        head = f.read().split("---", 2)[1]
    return re.search(r"^model:\s*(\S+)\s*$", head, re.M).group(1)


def test_plugin_agent_models():
    assert _front_model("code-reviewer.md") == "opus"
    assert _front_model("independent-checker.md") == "opus"
    assert _front_model("recipient-checker.md") == "sonnet"


def test_plugin_defs_efforts_match_agent_frontmatter():
    """auto 모드 건너뛰기 표의 effort 가 플러그인 정의의 `effort:` 와 같다."""
    assert set(hook.PLUGIN_EFFORTS) == set(hook.PLUGIN_DEFS)
    assert set(hook.USER_EFFORTS) == set(hook.USER_DEFS)
    for st, effort in hook.PLUGIN_EFFORTS.items():
        with open(os.path.join(PLUGIN, "agents", st.split(":", 1)[1] + ".md"), encoding="utf-8") as f:
            head = f.read().split("---", 2)[1]
        assert re.search(r"^effort:\s*(\S+)\s*$", head, re.M).group(1) == effort, st


def test_team_rules_name_the_model_line():
    with open(os.path.join(PLUGIN, "rules", "team-rules.md"), encoding="utf-8") as f:
        text = f.read()
    assert "모델: sonnet" in text and "subagent 모델" in text


# ── 끝에서 끝(서브프로세스) ─────────────────────────────────────────────────────

def _run(stdin, **env_over):
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update(env_over)
    return subprocess.run([sys.executable, HOOK], input=stdin, env=env, capture_output=True, text=True, timeout=30)


def test_script_without_console_is_silent(tmp_path):
    p = _run(json.dumps(_data("general-purpose")), WATCHDOG_TREE="", WATCHDOG_HOME=str(tmp_path / "wd"),
             HOME=str(tmp_path))
    assert (p.returncode, p.stdout, p.stderr) == (0, "", "")
    assert not (tmp_path / "wd").exists()


def test_script_fills_and_logs_with_console(tmp_path):
    conn = tracker.connect()
    tracker.setting_set(conn, "subagent.model_default", "haiku")
    conn.close()
    home = tmp_path / "wd"
    home.mkdir()
    base = dict(WATCHDOG_TREE=WD, WATCHDOG_HOME=str(home), WATCHDOG_TRACKER_DB=tracker.DB_PATH, HOME=str(tmp_path),
                CLAUDE_CODE_SUBAGENT_MODEL="")  # 세션 env 기본이 auto 판정에 섞이지 않게
    p = _run(json.dumps(_data("general-purpose")), **base)
    assert (p.returncode, p.stderr) == (0, "")
    hso = json.loads(p.stdout)["hookSpecificOutput"]
    assert hso["updatedInput"]["model"] == "haiku" and "permissionDecision" not in hso
    p = _run(json.dumps(_data("general-purpose", mode="auto")), **base)
    assert json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    # env 기본이 설정값과 같으면 auto 에서도 출력·기록이 없다
    p = _run(json.dumps(_data("general-purpose", mode="auto")), **dict(base, CLAUDE_CODE_SUBAGENT_MODEL="haiku"))
    assert (p.returncode, p.stdout, p.stderr) == (0, "", "")
    lines = [json.loads(ln) for ln in (home / hook.LOG_NAME).read_text(encoding="utf-8").splitlines()]
    assert [(r["subagent_type"], r["model"], r["action"]) for r in lines] == [
        ("general-purpose", "haiku", "fill"), ("general-purpose", "haiku", "ask")]
    for r in lines:
        assert set(r) == {"at", "session_id", "tool_use_id", "subagent_type", "model", "action"}
        assert r["session_id"] == "s-1" and r["tool_use_id"] == "toolu_1" and r["at"]
    # 이름 있는 모델·끄기 스위치·DB 없음은 출력도 기록도 없다
    for stdin, extra in ((json.dumps(_data("general-purpose", "opus")), {}),
                         (json.dumps(_data("general-purpose")), {"WATCHDOG_SUBAGENT_MODEL": "off"}),
                         (json.dumps(_data("general-purpose")), {"WATCHDOG_TRACKER_DB": str(tmp_path / "없음.db")}),
                         ("not json", {})):
        p = _run(stdin, **dict(base, **extra))
        assert (p.returncode, p.stdout, p.stderr) == (0, "", "")
    assert len((home / hook.LOG_NAME).read_text(encoding="utf-8").splitlines()) == 2
    # 모델을 적은 호출에 effort 만 채운 줄
    conn = tracker.connect()
    tracker.setting_set(conn, "subagent.effort_default", "max")
    conn.close()
    p = _run(json.dumps(_data("general-purpose", "opus")), **base)
    got = json.loads(p.stdout)["hookSpecificOutput"]["updatedInput"]
    assert (p.returncode, p.stderr, got["model"], got["effort"]) == (0, "", "opus", "max")
    last = json.loads((home / hook.LOG_NAME).read_text(encoding="utf-8").splitlines()[-1])
    assert set(last) == {"at", "session_id", "tool_use_id", "subagent_type", "effort", "action"}
    assert (last["effort"], last["action"]) == ("max", "fill-effort")


def test_log_failure_keeps_output(tmp_path):
    """기록 자리가 없어도(홈이 없음) 출력은 그대로다."""
    conn = tracker.connect()
    conn.close()
    p = _run(json.dumps(_data("general-purpose")), WATCHDOG_TREE=WD, WATCHDOG_HOME=str(tmp_path / "없는홈"),
             WATCHDOG_TRACKER_DB=tracker.DB_PATH, HOME=str(tmp_path))
    assert p.returncode == 0 and json.loads(p.stdout)["hookSpecificOutput"]["updatedInput"]["model"] == "sonnet"


def test_plugin_defs_match_agent_frontmatter():
    """auto 모드 건너뛰기 표가 플러그인 정의의 `model:` 과 같다 — 어긋나면 되돌려야 할 호출을 건너뛴다."""
    import re
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "claude-plugin", "agents")
    for st, model in hook.PLUGIN_DEFS.items():
        text = open(os.path.join(root, st.split(":", 1)[1] + ".md"), encoding="utf-8").read()
        assert re.search(r"^model:\s*(\S+)", text, re.M).group(1) == model


def test_auto_skips_when_setting_equals_plugin_definition():
    """auto 모드에서 설정값이 정의 모델과 같으면 되돌리지 않는다(턴만 버린다). 다르면 되돌린다."""
    data = {"hook_event_name": "PreToolUse", "tool_name": "Agent", "permission_mode": "auto",
            "tool_input": {"subagent_type": "watchdog:code-reviewer", "prompt": "p", "description": "d"}}
    assert hook.decide(data, dict(hook.FACTORY)) == (None, None)
    out, rec = hook.decide(data, dict(hook.FACTORY, **{"subagent.model_review": "sonnet"}))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny" and rec["action"] == "ask"



def test_auto_skips_when_the_call_would_get_the_model_anyway():
    """auto 모드에서 훅 없이도 설정값으로 돌 호출(사용자 정의 고정값, env 기본)은 되돌리지 않는다 — 12-12 실측: 정의가 opus 인
    code-reviewer·ui-ux-expert·qa-expert 와 env 가 sonnet 인 general-purpose 가 매번 한 턴씩 되돌려졌다."""
    for st in ("code-reviewer", "ui-ux-expert", "qa-expert"):
        assert hook.decide(_data(st, mode="auto"), FACT) == (None, None), st
    out, rec = hook.decide(_data("qa-expert", mode="auto"), dict(FACT, **{"subagent.model_qa": "sonnet"}))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny" and rec["model"] == "sonnet"
    # general-purpose 는 env 기본이 설정값과 같을 때만 건너뛴다(별칭·전체 id 둘 다)
    for env in ("sonnet", "claude-sonnet-5-5", " Sonnet "):
        assert hook.decide(_data("general-purpose", mode="auto"), FACT, env) == (None, None), env
    for env in (None, "", "opus", "claude-opus-5-5"):
        out, _rec = hook.decide(_data("general-purpose", mode="auto"), FACT, env)
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny", env
    # env 는 정의 있는 역할에 안 먹는다 — 정의 없는 기본 역할만 본다
    assert hook.without_hook("watchdog:code-reviewer", "subagent.model_review", "sonnet") == "opus"
    # auto 가 아니면 같은 값이라도 채운다(무해)
    out, rec = hook.decide(_data("code-reviewer"), FACT, "sonnet")
    assert out["hookSpecificOutput"]["updatedInput"]["model"] == "opus" and rec["action"] == "fill"


def test_user_defs_are_named_roles_not_in_plugin():
    """`USER_DEFS` 는 저장소 밖 정의라 파일을 못 잰다 — 플러그인 정의와 겹치지 않고 설정 공장값과 같은지만 잰다."""
    assert not set(hook.USER_DEFS) & set(hook.PLUGIN_DEFS)
    for st, model in hook.USER_DEFS.items():
        assert hook.FACTORY[hook.ROLES[st]] == model, st
