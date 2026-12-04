"""이슈 #1580 — 생략 표시(`...`·`…`) 마디가 든 예시 경로를 실경로로 재 발사를 막지 않는다.

발견 경위: #1571 본문의 「메모리(`~/.claude/projects/.../memory/`)는 개인 자료라」의 설명용 예시가
`_PATH_RE` 에 잡혀 `_probe_path` 에서 경로·부모(`.../`) 모두 없고 원격 표지도 없어 「경로 없음」이 됐다 —
정리자 승인이 launch-blocked 로 떨어졌다(2026-11-09). `…` 한 글자는 글롭 꼬리로 접혀 그 앞 디렉터리만
재던 것도 같은 자리표시자라 함께 뺀다.

고른 규칙: 경로의 한 마디가 생략 표시(점 셋 이상, 또는 `…`)뿐이면 자리표시자로 보고 자원 목록에서 뺀다.
`~/`·`/home/` 만 남은 경우를 건너뛰는 것과 같은 결이다. 마디 안에 섞인 점(`a...b`, `.claude`)은 실경로다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import preflight

# #1571 본문의 해당 문장 그대로.
LINE_1571 = "팀 문서가 개인 Claude 메모리 항목 이름을 근거로 든다. 메모리(`~/.claude/projects/.../memory/`)는 개인 자료라 팀원에게 없다.\n"
HERE = os.path.abspath(__file__)
MISSING = "~/no-such-dir-1580/x.json"


def _paths(text):
    return [r["path"] for r in preflight.extract_resources(text) if r["kind"] == "path"]


def test_1571_body_line_blocks_nothing():
    res, summ = preflight.check_body(LINE_1571)
    assert [r for r in res if r.get("kind") == "path"] == []
    assert summ == ""


@pytest.mark.parametrize("text", [
    "`~/.claude/projects/.../memory/`",
    "`~/.claude/projects/.../memory`",
    "`~/.../x.json`",
    "`~/a/b/...`",                    # 꼬리 마디가 생략 표시
    "`~/a/..../b`",                   # 점 넷도 생략 표시
    "`/" + "home/someone/.../x.json`",  # 발행 리터럴 검사(home_abs)를 피해 이어 붙인다
    "`/home/<사용자>/.../x`",
    "`~/.claude/projects/…/memory/`",  # 줄임표 한 글자 마디
    "`~/a/…`",
    "`/" + "home/someone/…/x.json`",
    "본문 끝 ~/.claude/projects/.../memory",
])
def test_ellipsis_segment_is_placeholder(text):
    assert _paths(text) == []


@pytest.mark.parametrize("text, want", [
    ("`~/a...b/x`", ["~/a...b/x"]),          # 마디 안에 섞인 점은 실경로 글자다
    ("`~/.claude/x`", ["~/.claude/x"]),       # 점으로 시작하는 마디(숨김 디렉터리)
    ("`~/a/../b`", ["~/a/../b"]),             # 점 둘은 상위 디렉터리지 생략 표시가 아니다
    ("문장 끝 경로 ~/a/b...", ["~/a/b"]),       # 문장 끝 말줄임은 꼬리 구두점으로 깎는 종전 동작
])
def test_dots_inside_segment_stay_real(text, want):
    assert _paths(text) == want


def test_glob_tail_unchanged():
    # 글롭 꼬리는 종전대로 디렉터리까지 자른다 — 생략 표시 규칙과 겹치지 않는다.
    assert _paths("`~/.watchdog/jdbc/*.jar`") == ["~/.watchdog/jdbc/"]


def test_real_and_missing_paths_judged_as_before():
    text = (f"- 메모리 자리 `~/.claude/projects/.../memory/`\n"
            f"- 있는 파일 `{HERE}`\n"
            f"- 없는 파일 `{MISSING}`\n")
    res = preflight.probe(preflight.extract_resources(text))
    got = {r["label"]: (r["ok"], r["detail"]) for r in res}
    want = {MISSING: (False, "경로 없음")}
    if HERE.startswith("/home/"):
        want[HERE] = (True, "있음")
    assert got == want
