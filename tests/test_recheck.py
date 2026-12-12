"""다시 챙길 날(이슈 #20147) — 순수 핵심 `recheck`.

판정과 글은 이 모듈 하나가 짓는다. 자동 발사 문(`launchgate`)이 싣기 때문에 표준 라이브러리만 싣는다.
"""
import os
import subprocess
import sys

import diagnose
import recheck


def test_day_word_matches_diagnose():
    assert recheck.day("2026-12-16") == "12-16(수)" == diagnose._day("2026-12-16")


def test_held_is_future_archive_or_any_recheck():
    T = "2026-12-09"
    assert recheck.held({"archived_until": "2026-12-10", "wait_since": ""}, T)
    assert not recheck.held({"archived_until": "2026-12-09", "wait_since": ""}, T)       # 당일은 돌아왔다
    assert recheck.held({"archived_until": "2026-12-01", "wait_since": "2026-10-20"}, T)  # 지나도 잡혀 있다
    assert not recheck.held({"archived_until": None, "wait_since": ""}, T)
    assert not recheck.held({}, T)


def test_held_why_words():
    assert recheck.held_why({"archived_until": "2026-12-16", "wait_since": "2026-12-09"}, "2026-12-09") \
        == "다시 챙길 날 12-16(수)이 걸려 있다"
    assert recheck.held_why({"archived_until": "2026-12-16", "wait_since": ""}, "2026-12-09") == "12-16 까지 보관 중이다"
    assert recheck.held_why({"archived_until": "2026-12-09", "wait_since": ""}, "2026-12-09") == ""


def test_due_counts_by_subtraction():
    rc = recheck.due({"state": "open", "archived_until": "2026-12-01", "wait_since": "2026-10-20",
                      "wait_note": "제품 담당 확인"}, "2026-12-09")
    assert (rc["late"], rc["days"], rc["note"]) == (8, 50, "제품 담당 확인")
    assert (rc["at"], rc["since"]) == ("2026-12-01", "2026-10-20")
    assert recheck.late_word(rc) == "8일 지남"
    today = recheck.due({"state": "open", "archived_until": "2026-12-09", "wait_since": "2026-12-01",
                         "wait_note": ""}, "2026-12-09")
    assert recheck.late_word(today) == "오늘"
    assert recheck.due({"state": "open", "archived_until": "2026-12-10", "wait_since": "2026-12-01",
                        "wait_note": ""}, "2026-12-09") is None
    assert recheck.due({"state": "done", "archived_until": "2026-12-01", "wait_since": "2026-10-20",
                        "wait_note": ""}, "2026-12-09") is None
    assert recheck.due({"state": "open", "archived_until": "2026-12-01", "wait_since": "",
                        "wait_note": ""}, "2026-12-09") is None


def test_clean_note_is_one_line_60():
    assert recheck.clean_note("  제품\n담당\t확인 ") == "제품 담당 확인"
    assert len(recheck.clean_note("가" * 80)) == 60
    assert recheck.clean_note(None) == ""


def test_constants():
    assert recheck.NOTE_MAX == 60
    assert recheck.OPEN_PAST == 3
    assert recheck.QUICK == (("내일", 1), ("한 주 뒤", 7), ("두 주 뒤", 14), ("4주 뒤", 28))


def test_imports_stay_light():
    """`launchgate` 가 싣는다 — 무거운 모듈을 끌고 오면 문이 무거워진다."""
    out = subprocess.run([sys.executable, "-c", "import sys, recheck; print([m for m in "
                          "('issues','batch','flow','chain_state','console','next_view','diagnose','tracker')"
                          " if m in sys.modules])"],
                         capture_output=True, text=True, check=True,
                         cwd=os.path.dirname(os.path.abspath(recheck.__file__)))
    assert out.stdout.strip() == "[]"
