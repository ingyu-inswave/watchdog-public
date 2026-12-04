"""이슈 #240 UX 알파 — 달력 칸 토글 건(#285 스모크), google 플러그인 몫(판 G #1022).

`tests/test_issue240_ux_alpha.py` 의 달력 절을 옮겼다."""
import re

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import calendar_page  # noqa: E402


# ── #285 스모크 발견 — 칸 토글은 폭이 아니라 '손가락' 으로 숨는다 ────────────

def test_i285_cell_toggles_hidden_on_coarse_pointer_at_any_width():
    """월 칸 토글(⊘ 마감해제·✓ 완료)의 숨김 조건은 **폭 OR 포인터**다.
    폭(≤560px)뿐이면 768px 터치 태블릿에서 15×17px 로 서서 위 E3-12 의 44px
    하한 밖으로 샌다(#285 배포 스모크 실측). 44px 확대가 아니라 숨김을 고른
    근거는 CSS 주석.

    조건을 통짜 문자열이 아니라 **쪼개서** 재는 이유는 이 파일의 관용구다
    (`_block`) — 순서·공백에 false-red 를 내지 않으면서, 두 갈래 중 하나를
    지우는 변이와 `,`(OR)를 ` and`(AND)로 바꾸는 변이를 모두 잡는다. AND 는
    '좁고 동시에 터치' 라서 태블릿이 도로 샌다."""
    m = re.search(r"@media ([^{]+)\{\.evwrap \.evtog\{display:none\}\}",
                  calendar_page._CSS)
    assert m, "칸 토글 숨김 규칙 자체가 없다"
    cond = {c.strip() for c in m.group(1).split(",")}
    assert cond == {"(max-width:560px)", "(pointer:coarse)"}, cond
