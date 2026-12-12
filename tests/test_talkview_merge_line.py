"""대화 면 머지 등록 줄(이슈 #20306) — 「초록: …」 꼬리가 기준 브랜치 뒤에 붙지 않고 아랫줄(`.sub`)에 선다.

정보 면은 `.tli>.tx .tsub{display:block}` 로 꼬리를 내리지만 대화 면 줄에는 그 규칙이 없어 「→ main초록: …」으로 붙어 보였다."""
import talkview


def _ev(green):
    row = {"id": 3, "repo": "app", "branch": "i7-toc-links", "base": "main", "green": green, "state": "waiting"}
    return {"kind": "merge", "at": "2026-12-11T13:34:00", "row": row}


def test_green_tail_is_own_line():
    _icon, _tone, html = talkview._hist_parts(7, _ev("바꾼 문서의 링크 시험 통과"))
    assert "→ main<div class=\"sub\">" in html
    assert "초록: 바꾼 문서의 링크 시험 통과" in html
    assert "main<span" not in html and "main초록" not in html


def test_no_green_no_empty_sub():
    _icon, _tone, html = talkview._hist_parts(7, _ev(""))
    assert html.endswith("→ main") and 'class="sub"' not in html
