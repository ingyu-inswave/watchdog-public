"""구현 단계 이후 회차의 effort 상한(이슈 #20356, 설계 `specs/2026-12-12-launch-model-rules-design.md` 8절).

재는 것:
1. `_stage_cap` — 설계 단계 max 는 그대로, 구현·머지 단계 max 는 상한(공장값 high)으로, 상한 `-` 면 그대로, 단계 기록이 없으면 그대로,
   판에 정한 effort 는 그대로, 상한 이하·`-` effort 는 그대로.
2. 진짜 `_auto_launch` — `run_claude` 에 깎은 값이 가고, 발사 줄과 이슈 로그에 「단계 상한으로 max→high」가 남는다. 조정자 조각
   (`use_preset=False`)은 안 깎는다. 사람이 한 번 눌러 띄우는 값(`manual_launch_opts`)은 안 깎는다.
"""
import pytest

import defaults
import dispatch
import issues
import sessguard
import tracker

MAX = {"model": "opus", "effort": "max"}


def _stage(conn, iid, stage):
    conn.execute("INSERT INTO issue_stage_log(issue_id, at, from_stage, to_stage, kind, ref, acc, pans_left, by, noted)"
                 " VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (iid, "2026-12-12T10:00:00", None, stage, "snap", "", "approx", None, "sweep", "2026-12-12T10:00:00"))
    conn.commit()


def _issue(conn, stage=None, title="이슈"):
    iid = tracker.create(conn, title, size="M")
    if stage:
        _stage(conn, iid, stage)
    return iid


def _eff(conn, iid, last=MAX, kind=issues.ROUND_NEXT):
    return issues.effective_launch_opts(conn, iid, dict(last), kind=kind)


# ── 1. 고르기 ──────────────────────────────────────────────────────────────

def test_factory_cap_is_high():
    assert defaults.factory("launch")["launch.impl_effort_cap"] == "high"


def test_design_stage_keeps_max(conn):
    got = _eff(conn, _issue(conn, "설계"))
    assert (got["effort"], got.get("capped")) == ("max", None)


@pytest.mark.parametrize("stage", ["구현", "머지", "내보내기", "쓸 수 있음"])
def test_impl_and_later_stages_cap_max_to_high(conn, stage):
    got = _eff(conn, _issue(conn, stage))
    assert got["model"] == "opus"                        # 모델은 건드리지 않는다
    assert (got["effort"], got["capped"]) == ("high", ("max", "high"))
    assert got["srcs"]["effort"] == issues.CAP_SRC


@pytest.mark.parametrize("stage", [None, "시작 전", "단계 모름", "끝남"])
def test_unknown_or_other_stage_keeps_max(conn, stage):
    assert _eff(conn, _issue(conn, stage))["effort"] == "max"


def test_cap_dash_keeps_max(conn):
    tracker.setting_set(conn, "launch.impl_effort_cap", "-")
    assert _eff(conn, _issue(conn, "구현"))["effort"] == "max"


def test_cap_setting_value_is_used(conn):
    tracker.setting_set(conn, "launch.impl_effort_cap", "medium")
    assert _eff(conn, _issue(conn, "구현"), last={"model": "opus", "effort": "xhigh"})["effort"] == "medium"


@pytest.mark.parametrize("effort", ["high", "low", "-"])
def test_at_or_below_cap_and_cli_default_untouched(conn, effort):
    got = _eff(conn, _issue(conn, "구현"), last={"model": "opus", "effort": effort})
    assert (got["effort"], got.get("capped")) == (effort, None)


def test_preset_effort_beats_cap(conn):
    """이 이슈에 사람이 직접 박은 effort 는 상한보다 앞선다(설계 8.3)."""
    iid = _issue(conn, "구현")
    tracker.set_launch_preset(conn, iid, model="opus", effort="max")
    assert _eff(conn, iid)["effort"] == "max"


def test_preset_model_only_still_caps_inherited_effort(conn):
    iid = _issue(conn, "구현")
    tracker.set_launch_preset(conn, iid, model="fable", effort="")
    got = _eff(conn, iid)
    assert (got["model"], got["effort"]) == ("fable", "high")


def test_round_setting_max_is_capped_too(conn):
    """이어 회차 설정이 max 여도 구현 단계면 깎는다 — 상한 위에 서는 것은 판에 정한 값뿐이다."""
    tracker.setting_set(conn, "launch.next_effort", "max")
    assert _eff(conn, _issue(conn, "구현"), last={"model": "opus", "effort": "low"})["effort"] == "high"


def test_no_kind_call_is_capped(conn):
    assert _eff(conn, _issue(conn, "구현"), kind=issues.ROUND_NONE)["effort"] == "high"


# ── 2. 진짜 발사 ───────────────────────────────────────────────────────────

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


def _opt_logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith("[발사 옵션]")]


def test_impl_round_launch_runs_high_and_logs(conn, fired):
    iid = _issue(conn, "구현")
    line = issues._auto_launch(conn, iid, dict(MAX), why="합격선 안 이어달리기", by="own", kind=issues.ROUND_NEXT)
    assert line == "launched · 00000001 (합격선 안 이어달리기) (단계 상한으로 max→high)", line
    assert fired == [(iid, "opus", "high")]
    assert tracker.sessions_for(conn, iid)[0]["effort"] == "high"
    assert _opt_logs(conn, iid) == ["[발사 옵션] opus·high — 이어 회차 · 모델 발사분, effort 단계 상한 · 단계 상한으로 max→high"]


def test_design_round_launch_keeps_max(conn, fired):
    iid = _issue(conn, "설계")
    line = issues._auto_launch(conn, iid, dict(MAX), why="합격선 안 이어달리기", by="own", kind=issues.ROUND_NEXT)
    assert line == "launched · 00000001 (합격선 안 이어달리기)", line
    assert fired == [(iid, "opus", "max")]
    assert _opt_logs(conn, iid) == ["[발사 옵션] opus·max — 이어 회차 · 모델 발사분, effort 발사분"]


def test_no_kind_capped_launch_logs_one_line(conn, fired):
    iid = _issue(conn, "머지")
    issues._auto_launch(conn, iid, dict(MAX))
    assert fired == [(iid, "opus", "high")]
    assert _opt_logs(conn, iid) == ["[발사 옵션] opus·high — 단계 상한으로 max→high"]


def test_coord_fragment_launch_not_capped(conn, fired):
    """조정자 조각은 원장의 명시 선택(`use_preset=False`)이라 안 깎는다."""
    iid = _issue(conn, "구현")
    issues._auto_launch(conn, iid, dict(MAX), auto_next=False, why="조정 발사", use_preset=False, by="own")
    assert fired == [(iid, "opus", "max")]


def test_manual_one_click_not_capped(conn):
    """사람이 한 번 눌러 띄우는 값은 상한 밖이다 — 폼과 한 번 누름은 사람의 선택이다."""
    iid = _issue(conn, "구현")
    tracker.add_session(conn, iid, "i1x1", "s1", "b1", model="opus", effort="max")
    assert issues.manual_launch_opts(conn, iid)["effort"] == "max"


# ── 3. 판 장부가 있는 설계 단계(결정 20356.1) ─────────────────────────────

LEDGER = "<!-- 이정표:시작 -->\n## 판 장부\n### 판 1/2 — 하나\n크기: S\n### 판 2/2 — 둘\n크기: S\n<!-- 이정표:끝 -->\n"
DROPPED = "<!-- 이정표:시작 -->\n## 판 장부\n### 판 1/1 — 하나\n상태: 안 함 20356.1\n크기: S\n<!-- 이정표:끝 -->\n"


def _with_body(conn, stage, body):
    iid = _issue(conn, stage)
    conn.execute("UPDATE issue SET body=? WHERE id=?", (body, iid))
    conn.commit()
    return iid


def test_design_stage_with_ledger_is_capped(conn):
    """계획이 승인돼 판 장부가 선 이슈는 코드 커밋 전(단계 「설계」)이라도 첫 구현 회차부터 깎는다."""
    got = _eff(conn, _with_body(conn, "설계", LEDGER))
    assert (got["effort"], got["capped"]) == ("high", ("max", "high"))


def test_design_stage_without_ledger_keeps_max(conn):
    assert _eff(conn, _with_body(conn, "설계", "설계 중인 본문"))["effort"] == "max"


def test_ledger_of_only_dropped_pans_keeps_max(conn):
    assert _eff(conn, _with_body(conn, "설계", DROPPED))["effort"] == "max"


@pytest.mark.parametrize("stage", [None, "시작 전", "단계 모름"])
def test_ledger_does_not_cap_other_unknown_stages(conn, stage):
    """판 장부로 넓히는 것은 「설계」 하나다 — 단계를 모르면 여전히 안 깎는다."""
    assert _eff(conn, _with_body(conn, stage, LEDGER))["effort"] == "max"
