"""#1963 판 2 Task 6 — 판 밖 판정 규칙을 위임 처분으로 바꾼 글들.

판 밖 발견을 만난 세션이 결정으로 묻기 전에 위임 처분(`issue-dispose`)부터 고르도록 가르치는 자리가 여럿이다 —
발사문(`_SPAWN_RULE`·`_SPAWN_FORBID`·`_REGISTER_HANDLING`), session-report SKILL.md ⑤, diff-report `--next` 거절문,
룰 SOT(`notes/task-boundary.md`)와 글로벌 `CLAUDE.md` 의 작업 경계 줄. 한 자리만 바뀌면 같은 발견이 읽은 글에 따라
다른 규칙을 탄다. 조각 세션 글(`_FRAG_SPAWN`)은 위임 처분을 가르치지 않는다 — 조각의 발견은 이슈 조정자가 다룬다.
"""
import importlib.util
import os

import pytest

import issues
from helpers import skip_without_claude_home

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 룰 SOT 2 항목의 근거 문장 — 설계 6.6 이 #768 과 같은 꼴로 정한 글자 그대로다.
REASON = ("확정을 건너뛰어도 되는 것은 위임 처분 요약이 하루 안에 사용자에게 보여 이 룰이 막는 사고가 나지 않아서다. "
          "상한·위험 표지·띄움 막기는 서버가 막는다.")


def _read(*parts):
    with open(os.path.join(WD, *parts), encoding="utf-8") as f:
        return f.read()


def _diff_report_refusal():
    spec = importlib.util.spec_from_file_location("diff_report_1963", os.path.join(WD, "diff-report", "diff_report.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with pytest.raises(SystemExit) as e:
        mod.check_next_register_asks([("판 밖", "[판 밖 등록] 끊기 API 등록 여부")])
    return str(e.value.code)


def test_spawn_rule_teaches_dispose_before_asking():
    t = issues._SPAWN_RULE
    assert t.index("issue-dispose") < t.index("issue-ask <이슈> --register")   # 묻는 길은 issue-ask(#2373)
    for kind in ("이어서", "등록만", "기록만"):
        assert f"issue-dispose <이슈> {kind}" in t
    assert "위임 처분 요약이 하루 한 번" in t             # 등록만·기록만을 묻지 않아도 되는 근거(설계 6.1)
    assert "{wd_bin}/issue-dispose" in t                  # 관제소 위치 글자 대신 자리표시자(#1052)


def test_spawned_sessions_may_dispose_but_not_now():
    t = issues._SPAWN_FORBID
    assert "issue-dispose" in t and "`--now` 는 쓰지 마라" in t
    assert t.index("issue-dispose") < t.index("issue-ask <이슈> --register")


def test_fragment_text_does_not_teach_dispose():
    assert "issue-dispose" not in issues._FRAG_SPAWN


def test_register_handling_names_the_dispose_continue_line():
    assert "issue-dispose 가 찍는다" in issues._REGISTER_HANDLING


def test_skill_and_diff_report_name_dispose():
    skill = _read("claude-plugin", "skills", "session-report", "SKILL.md")
    assert "**판 밖 발견은 먼저 위임 처분으로 정한다**(이슈 #1963)" in skill
    assert "**위임 못 한 판 밖 발견은 이 자리에서 묻는다**(이슈 #1473)" not in skill
    assert "**위임 처분을 못 한 판 밖 발견은 이 자리에서 묻는다**(이슈 #1473)" in skill
    # 새 문단은 묻는 자리(⑤ 판 밖 등록 절) 앞이다 — 위임이 먼저, 묻기가 나중이다.
    assert skill.index("**판 밖 발견은 먼저 위임 처분으로 정한다**") < skill.index(
        "**위임 처분을 못 한 판 밖 발견은 이 자리에서 묻는다**")
    for kind in ("이어서", "등록만", "기록만"):
        assert f"watchdog issue-dispose <이슈> {kind}" in skill, kind
    assert "watchdog issue-dispose <이슈> 이어서|등록만|기록만" in _diff_report_refusal()


def test_task_boundary_rule_has_dispose_step_and_reason():
    t = skip_without_claude_home("notes", "task-boundary.md").read_text(encoding="utf-8")
    sec = t[t.index("## 판 안·판 밖 판정"):t.index("## 종료는 완료·절단·인계 셋뿐이다")]
    step2 = sec[sec.index("\n2. "):sec.index("\n3. ")]
    assert "**위임 처분**" in step2 and "`watchdog issue-dispose`" in step2
    assert REASON in step2
    assert "\n4. " in sec and "**확정 뒤 등록**" in sec[sec.index("\n3. "):sec.index("\n4. ")]
    assert "앞의 셋은 사용자와 함께 확정하고" not in t
    assert "위임 처분도 확정이다" in t


def test_global_claude_md_exception_names_dispose_and_fits():
    t = skip_without_claude_home("CLAUDE.md").read_text(encoding="utf-8")
    assert "판 밖 발사와 서버 정책 아래의 위임 처분" in t and len(t) < 12000
