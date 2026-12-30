"""회차 성격 갈래 모델·effort(이슈 #20336, 설계 `specs/2026-12-12-launch-model-rules-design.md`).

재는 것:
1. 고르는 차례 — 칸마다 판에 정한 값 → 갈래 설정 → 앞 세션 값(`last`) → 설정 기본. 「물려받기」·성격 없음·조정 이슈는
   갈래를 안 본다. 성격 없는 호출은 이 기능 전과 같은 dict 다.
2. 부르는 자리마다 밝힌 성격 — `tests/test_launchgate.py` 의 자리 세기와 같은 AST 표.
3. 계정 대기 — 맡긴 사건에 성격이 실리고, 재개가 그것을 넘기고, 칸 없는 옛 사건은 성격 없음.
4. 발사 로그 한 줄의 꼴과 진짜 `_auto_launch` 가 `run_claude` 에 넘기는 값.
"""
import ast
import glob
import json
import os

import pytest

import acctroom
import batch
import defaults
import dispatch
import issues
import sessguard
import tracker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _d(**kv):
    """설정 dict — 공장값 위에 `launch.` 를 뺀 이름으로 덮는다(`next_effort="medium"`)."""
    d = defaults.factory("launch")
    d.update({f"launch.{k}": v for k, v in kv.items()})
    return d


PRESET = {"launch_model": "fable", "launch_effort": "max"}
LAST = {"model": "opus", "effort": "high"}


# ── 1. 고르는 차례 ───────────────────────────────────────────────────────

def test_preset_beats_round_setting():
    got = issues._launch_opts_from(PRESET, LAST, _d(resume_model="sonnet", resume_effort="low"), issues.ROUND_RESUME)
    assert got == {"model": "fable", "effort": "max", "src": issues.PRESET_SRC,
                   "srcs": {"model": issues.PRESET_SRC, "effort": issues.PRESET_SRC}}


def test_round_setting_beats_last():
    got = issues._launch_opts_from({}, LAST, _d(resume_model="sonnet", resume_effort="medium"), issues.ROUND_RESUME)
    assert got == {"model": "sonnet", "effort": "medium", "src": issues.RESUME_SRC,
                   "srcs": {"model": issues.RESUME_SRC, "effort": issues.RESUME_SRC}}
    got = issues._launch_opts_from({}, LAST, _d(next_model="-", next_effort="low"), issues.ROUND_NEXT)
    assert (got["model"], got["effort"], got["src"]) == ("-", "low", issues.NEXT_SRC)


def test_fields_are_picked_separately():
    """effort 만 갈래로 낮추면 모델은 앞 세션 값 그대로 — 칸마다 따로다. `src` 는 가장 앞인 출처."""
    got = issues._launch_opts_from({"launch_model": "sonnet"}, LAST, _d(next_effort="medium"), issues.ROUND_NEXT)
    assert got == {"model": "sonnet", "effort": "medium", "src": issues.PRESET_SRC,
                   "srcs": {"model": issues.PRESET_SRC, "effort": issues.NEXT_SRC}}
    got = issues._launch_opts_from({}, LAST, _d(next_effort="medium"), issues.ROUND_NEXT)
    assert got["srcs"] == {"model": issues.LAUNCHED_SRC, "effort": issues.NEXT_SRC} and got["src"] == issues.NEXT_SRC


def test_inherit_falls_through_to_last_then_settings():
    d = _d(model="sonnet", effort="xhigh")                 # 갈래 칸은 공장값 「물려받기」
    got = issues._launch_opts_from({}, LAST, d, issues.ROUND_RESUME)
    assert got == {"model": "opus", "effort": "high", "src": issues.LAUNCHED_SRC,
                   "srcs": {"model": issues.LAUNCHED_SRC, "effort": issues.LAUNCHED_SRC}}
    got = issues._launch_opts_from({}, None, d, issues.ROUND_RESUME)
    assert got == {"model": "sonnet", "effort": "xhigh", "src": issues.SETTINGS_SRC,
                   "srcs": {"model": issues.SETTINGS_SRC, "effort": issues.SETTINGS_SRC}}


def test_no_kind_ignores_round_settings_and_keeps_the_old_shape():
    d = _d(next_model="sonnet", next_effort="low", resume_model="sonnet", resume_effort="low")
    assert issues._launch_opts_from({}, LAST, d) == {"model": "opus", "effort": "high", "src": issues.LAUNCHED_SRC}
    assert issues._launch_opts_from(PRESET, LAST, d) == {"model": "fable", "effort": "max", "src": issues.PRESET_SRC}
    assert issues._launch_opts_from({}, {}, d) == {"model": "opus", "effort": "-", "src": issues.SETTINGS_SRC}
    assert issues._launch_opts_from({}, LAST, d, "bogus") == {"model": "opus", "effort": "high",
                                                               "src": issues.LAUNCHED_SRC}


def test_coord_issue_ignores_round_settings():
    got = issues._launch_opts_from({"tags": "조정", **PRESET}, LAST, _d(resume_model="sonnet", resume_effort="low"),
                                   issues.ROUND_RESUME)
    assert (got["model"], got["effort"], got["src"]) == ("opus", "high", issues.LAUNCHED_SRC)


def test_round_value_outside_the_list_is_skipped():
    d = _d(next_model="gpt-9", next_effort="turbo")
    got = issues._launch_opts_from({}, LAST, d, issues.ROUND_NEXT)
    assert (got["model"], got["effort"], got["src"]) == ("opus", "high", issues.LAUNCHED_SRC)


def test_effective_launch_opts_reads_saved_round_settings(conn):
    tracker.setting_set(conn, "launch.resume_effort", "medium")
    iid = tracker.create(conn, "재개", size="M")
    assert issues.effective_launch_opts(conn, iid, LAST)["effort"] == "high"
    got = issues.effective_launch_opts(conn, iid, LAST, kind=issues.ROUND_RESUME)
    assert (got["model"], got["effort"], got["src"]) == ("opus", "medium", issues.RESUME_SRC)


# ── 2. 부르는 자리 ───────────────────────────────────────────────────────

def _kind_sites():
    """`_auto_launch(` 를 부르는 자리 — {(모듈, 함수): `kind` 식(없으면 None)}."""
    out = {}
    for path in sorted(glob.glob(f"{ROOT}/*.py") + glob.glob(f"{ROOT}/plugins/*/*.py")):
        with open(path, encoding="utf-8") as f:
            src = f.read()
        if "_auto_launch(" not in src:
            continue
        for fn in [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)]:
            for c in [n for n in ast.walk(fn) if isinstance(n, ast.Call)]:
                if "_auto_launch" in (getattr(c.func, "attr", ""), getattr(c.func, "id", "")):
                    kind = next((k.value for k in c.keywords if k.arg == "kind"), None)
                    out[os.path.basename(path)[:-3], fn.name] = kind and ast.unparse(kind)
    return out


def test_every_call_site_states_its_round_kind():
    """설계 3절 표 — 이어 회차 셋, 재개 회차 다섯(선행 해제 발사 `issues._wake_unblocked`, 이슈 #1763), 계정 대기 재개는 맡긴 성격, 바로 띄우기(`_spawn_fire`)는 누가
    바랐나로 고른 성격(이슈 #20432), 나머지 다섯은 성격 없음(기본값) — 뒤집기와 아침 발사(이슈 #20794)는 한 번도 안 뜬 이슈의 첫 회차다.
    자리가 늘면 설계서 표와 이 표를 함께 고친다(`tests/test_launchgate.py::test_every_call_site_names_its_path` 와 같은 자리)."""
    assert _kind_sites() == {
        ("issues", "_continue_round"): "kind or ROUND_NEXT", ("issues", "handle_handoff_api"): "landed_kind",
        ("issues", "handle_close_api"): "ROUND_NEXT",
        ("batch", "resume_on_push"): "issues.ROUND_RESUME", ("batch", "_launch_waiter"): "issues.ROUND_RESUME",
        ("batch", "_launch_round"): "issues.ROUND_RESUME", ("batch", "_wake_same_issue"): "kind",
        ("issues", "_wake_unblocked"): "ROUND_RESUME",
        ("batch", "_launch_parked"): "d.get('kind') or issues.ROUND_NONE",
        ("issues", "launch_ready_now"): None, ("issues", "_spawn_fire"): "kind",
        ("issues", "handle_coord_launch_api"): None, ("console", "_launch_for_comment"): None,
        ("settleflip", "_launch"): None, ("disposition", "_launch_one"): None}


def _calls_in(fn_name, callee):
    """issues.py 의 `fn_name` 안에서 `callee(` 를 부르는 자리마다 (위치 인자 수, kind 식) — 키워드든 위치든."""
    with open(f"{ROOT}/issues.py", encoding="utf-8") as f:
        tree = ast.parse(f.read())
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == fn_name)
    out = []
    for c in [n for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == callee]:
        kw = next((ast.unparse(k.value) for k in c.keywords if k.arg == "kind"), None)
        out.append(kw or (ast.unparse(c.args[3]) if callee == "_continue_round" and len(c.args) > 3 else None))
    return out


def test_already_landed_branches_launch_as_resume():
    """머지가 이미 착지해 기다리지 않고 바로 뜨는 갈래는 재개 회차다(리뷰 I1) — 기다렸으면 착지 깨우기·머지 대기
    깨우기가 재개로 띄웠을 회차라, 착지 속도에 따라 성격이 갈리지 않는다. 보통 이어달리기는 이어 회차 그대로다."""
    assert sorted(map(str, _calls_in("_handoff_wait_merge", "_continue_round"))) == ["ROUND_RESUME"]
    assert _calls_in("_handoff_wait_merge", "_handoff_continue") == ["ROUND_RESUME"]
    assert _calls_in("_handoff_continue", "_continue_round") == ["kind"]
    with open(f"{ROOT}/issues.py", encoding="utf-8") as f:
        src = f.read()
    seg = src[src.index("def handle_handoff_api("):]
    seg = seg[:seg.index("\ndef ")]
    assert "landed_kind = ROUND_NEXT" in seg and seg.index("_merge_already_landed(conn, iid)") < seg.index(
        "landed_kind = ROUND_RESUME")


def test_continue_round_passes_its_kind(conn, monkeypatch):
    seen = []
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: seen.append(k["kind"]) or "launched · 0a1b2c3d (x)")
    iid = tracker.create(conn, "이어", size="M")
    issues._continue_round(conn, iid, "")
    issues._continue_round(conn, iid, "", issues.ROUND_RESUME)
    assert seen == [issues.ROUND_NEXT, issues.ROUND_RESUME]


def test_date_wake_of_a_never_launched_issue_is_a_first_round(conn, fired, monkeypatch):
    """새 이슈에 건 날짜 예약 깨우기는 첫 회차라 성격이 없다(리뷰 I2) — 세션 기록이 생긴 뒤의 깨우기는 재개다."""
    tracker.setting_set(conn, "launch.resume_effort", "low")
    iid = tracker.create(conn, "날짜 예약", size="M")
    batch._wake_same_issue(conn, iid, "날짜가 됐다", why="날짜 깨우기", by="event")
    assert fired == [(iid, "opus", None)] and _opt_logs(conn, iid) == []     # 설정 기본(effort `-`), 재개 칸 low 아님
    jid = tracker.create(conn, "한 번 뜬 이슈", size="M")
    issues._auto_launch(conn, jid, dict(LAST))
    real = issues._auto_launch
    seen = []
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: seen.append(k["kind"]) or real(*a, **k))
    batch._wake_same_issue(conn, jid, "날짜가 됐다", why="날짜 깨우기", by="event")
    assert seen == [issues.ROUND_RESUME]


def test_round_constants():
    assert (issues.ROUND_NONE, issues.ROUND_NEXT, issues.ROUND_RESUME) == ("", "next", "resume")
    assert issues.ROUND_KEYS == {
        "next": {"model": "launch.next_model", "effort": "launch.next_effort"},
        "resume": {"model": "launch.resume_model", "effort": "launch.resume_effort"},
        "spawn": {"model": "launch.spawn_model", "effort": "launch.spawn_effort"}}
    # 사람이 바란 즉시 발사는 제 설정 칸이 없다 — 세션 발사 기본값으로 떨어진다(이슈 #20432)
    assert (issues.ROUND_SPAWN, issues.ROUND_ASKED) == ("spawn", "asked") and "asked" not in issues.ROUND_KEYS


# ── 3·4. 진짜 `_auto_launch` — 계정 대기·로그·발사 인자 ──────────────────────

@pytest.fixture
def fired(monkeypatch):
    seen = []

    def _run(prompt, seq, *a, issue_id=None, model=None, effort=None, **k):
        seen.append((issue_id, model, effort))
        return f"lbl-{seq}", 0, f"backgrounded · {len(seen):08x} · x"
    monkeypatch.setattr(dispatch, "run_claude", _run)
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    return seen


def _room(pct):
    acctroom.publish([{"name": "a1", "weekly_pct": pct, "resets_at": None, "active": True}])


def _opt_logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith("[발사 옵션]")]


def _acct_events(conn, iid):
    return [json.loads(r["detail"]) for r in conn.execute(
        "SELECT detail FROM session_event WHERE issue_id=? AND kind=? ORDER BY id", (iid, issues.ACCT_WAIT_EV))]


def test_resume_setting_reaches_run_claude_and_logs_one_line(conn, fired):
    tracker.setting_set(conn, "launch.resume_model", "sonnet")
    tracker.setting_set(conn, "launch.resume_effort", "medium")
    iid = tracker.create(conn, "재개", size="M")
    line = issues._auto_launch(conn, iid, dict(LAST), why="push 재개", kind=issues.ROUND_RESUME)
    assert line == "launched · 00000001 (push 재개) (재개 회차 설정 sonnet·medium)", line
    assert fired == [(iid, "sonnet", "medium")]
    assert tracker.sessions_for(conn, iid)[0]["effort"] == "medium"
    assert _opt_logs(conn, iid) == ["[발사 옵션] sonnet·medium — 재개 회차 · 모델 재개 회차 설정, effort 재개 회차 설정"]


def test_inherit_round_launch_still_logs_its_line(conn, fired):
    """「물려받기」여도 성격 있는 발사는 한 줄을 남긴다 — 낮추기 전후를 같은 꼴로 센다. 발사 줄 꼬리는 종전 그대로."""
    iid = tracker.create(conn, "이어", size="M")
    line = issues._auto_launch(conn, iid, dict(LAST), why="합격선 안 이어달리기", by="own", kind=issues.ROUND_NEXT)
    assert line == "launched · 00000001 (합격선 안 이어달리기)", line
    assert fired == [(iid, "opus", "high")]
    assert _opt_logs(conn, iid) == ["[발사 옵션] opus·high — 이어 회차 · 모델 발사분, effort 발사분"]


def test_no_kind_launch_keeps_todays_log(conn, fired):
    tracker.setting_set(conn, "launch.next_effort", "low")
    iid = tracker.create(conn, "성격 없음", size="M")
    assert issues._auto_launch(conn, iid, dict(LAST)) == "launched · 00000001 (자동 이어발사)"
    assert fired == [(iid, "opus", "high")] and _opt_logs(conn, iid) == []
    jid = tracker.create(conn, "판에 정함", size="M")
    tracker.set_launch_preset(conn, jid, model="fable", effort="max")
    issues._auto_launch(conn, jid, dict(LAST))
    assert _opt_logs(conn, jid) == [
        f"[발사 옵션] ({issues.PRESET_SRC} fable·max) — 조상·이 이슈 발사분 대신 이 판에 정한 값으로 띄웠다"]


def test_park_keeps_the_round_kind(conn, fired):
    _room(95)
    iid = tracker.create(conn, "맡김", size="M")
    issues._auto_launch(conn, iid, {}, why="push 재개", kind=issues.ROUND_RESUME)
    (ev,) = _acct_events(conn, iid)
    assert ev["kind"] == "resume" and fired == []


def test_acct_resume_passes_the_parked_kind(conn, fired, monkeypatch):
    _room(95)
    iid = tracker.create(conn, "맡김", size="M")
    issues._auto_launch(conn, iid, {}, why="push 재개", kind=issues.ROUND_RESUME)
    _room(40)
    seen = []
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: seen.append(k) or "launched · 0a1b2c3d (x)")
    assert batch.resume_on_acct()[0] == 1
    assert seen[0]["kind"] == "resume"


def test_old_parked_event_without_kind_resumes_with_no_kind(conn, fired):
    """이 기능 전에 맡긴 사건(칸 없음)은 성격 없음 — 갈래 설정이 있어도 종전 규칙으로 뜬다."""
    tracker.setting_set(conn, "launch.resume_effort", "low")
    _room(95)
    iid = tracker.create(conn, "옛 사건", size="M")
    issues._auto_launch(conn, iid, dict(LAST), why="push 재개", kind=issues.ROUND_RESUME)
    conn.execute("UPDATE session_event SET detail=? WHERE issue_id=? AND kind=?",
                 (json.dumps({k: v for k, v in _acct_events(conn, iid)[0].items() if k != "kind"}),
                  iid, issues.ACCT_WAIT_EV))
    conn.commit()
    _room(40)
    assert batch.resume_on_acct()[0] == 1
    assert fired == [(iid, "opus", "high")] and _opt_logs(conn, iid) == []
