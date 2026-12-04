"""console 라우팅 계층 — 경로별 상한·nav·타일. 핸들러 본체는 test_meetings.py 가 든다."""
import os
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))   # 핵심 — 플러그인→핵심 import 는 허용

import console
import ui


def test_upload_path_gets_2mb_others_keep_64kb():
    assert console.post_max_bytes("/meetings/upload") == 2 * 1024 * 1024
    # 변이 가드: 상한 일반화가 기존 라우트를 함께 풀면 안 된다
    for p in ("/memo", "/op", "/claude-run", "/pending", "/meetings/x/rerun"):
        assert console.post_max_bytes(p) == 64 * 1024


def test_parse_post_length_respects_max_override():
    length, too_big = console.parse_post_length(str(100 * 1024))
    assert too_big                                     # 기본 64KB 초과
    length, too_big = console.parse_post_length(
        str(100 * 1024), console.post_max_bytes("/meetings/upload"))
    assert not too_big and length == 100 * 1024        # 업로드 상한 안
    _, too_big = console.parse_post_length(
        str(3 * 1024 * 1024), console.post_max_bytes("/meetings/upload"))
    assert too_big                                     # 2MB 초과는 여전히 거절


def test_meetings_is_a_top_level_tab():
    """회의록은 가장 자주 여는 화면 중 하나라 하단 탭 「기록」이 곧장 데려간다. 서브탭 안으로
    밀려나면 한 탭 더 눌러야 한다. 그룹 키는 `/docs` 이고(판 E, 결정 947.29) 하단 탭은 그 그룹
    서브탭의 첫 칸(`ui.group_root`)으로 간다 — 회의록이 맨 앞 칸이다.
    타일과의 순서 가드는 2026-08-11 재편으로 타일에서 내부 링크가 빠지며
    test_console.py 의 중복-나열 금지 가드로 대체됐다."""
    assert ui.SUBNAV["/docs"][0][0] == "/meetings"
    assert ui.group_root("/docs") == "/meetings"
    assert '<span class="ic msr">mic</span>기록</a>' in ui.nav("/")
    assert '<a href="/meetings" class="">' in ui.nav("/")
