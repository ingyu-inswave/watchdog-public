"""날짜 깨우기 머리의 인계문 되살리기 줄(이슈 #2006 판 2 리뷰) — 착지 깨우기(`_self_resume_head`)와 같은 잣대다:
마지막 머지가 판을 닫았으면(pan > 0) 그 브랜치의 refs/handoff 는 닫힌 판의 인계문이라 싣지 않는다."""
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import batch

P = types.SimpleNamespace(k=2, date="2026-12-01", cond="한 주 돈 뒤")


def test_date_wake_head_drops_restore_line_after_a_pan_closing_merge():
    head = batch._pan_wake_head(9, P, {"branch": "i9-p1", "base": "main", "pan": 1})
    assert "handoff-relay restore" not in head and "refs/handoff/" not in head
    assert head == batch._pan_wake_sentence(9, P)


def test_date_wake_head_keeps_restore_line_after_a_merge_without_pan():
    head = batch._pan_wake_head(9, P, {"branch": "i9-p1", "base": "main", "pan": 0})
    assert head.endswith("\n" + batch._restore_line("i9-p1", "main"))
    legacy = batch._pan_wake_head(9, P, {"branch": "i9-p1", "base": "main"})      # pan 칸이 없는 옛 행
    assert legacy.endswith("\n" + batch._restore_line("i9-p1", "main"))
