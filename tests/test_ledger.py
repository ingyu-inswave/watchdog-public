"""계획 원장(이슈 #841 spec 11.1·11.2)과 issue-new --parent(11.4)."""
import importlib.machinery
import importlib.util
import io
import os
import socket
import subprocess
import sys
import urllib.error
import urllib.request

import pytest

import console
import issues
import ledger
import tracker
from helpers import LiveConsole

GOOD = """| 조각 | 합격선 요약 | 의존 | 파일 영역 | 모델 | 상태 |
|---|---|---|---|---|---|
| #901 | 원장 헬퍼와 CLI | — | claude-home:tools/watchdog/issues.py | opus·high | 머지 |
| #902 | 발사 가드 | #901 | claude-home:tools/watchdog/sessionchat.py | opus·max | 대기 |
| 안3 | 문서 | #902, 안4 | claude-home:tools/watchdog/docs/coordinator.md | opus·medium | 계획 |
| 안4 | 조사 | — | EdgeSquare:src | opus·medium | 계획 |"""


def test_parse_good_table():
    rows, errs = ledger.parse(GOOD)
    assert errs == []
    assert [r.frag for r in rows] == ["#901", "#902", "안3", "안4"]
    assert rows[1].issue == 902 and rows[1].deps == ("#901",)
    assert rows[2].issue is None and rows[2].deps == ("#902", "안4")
    assert (rows[0].model, rows[0].effort) == ("opus", "high")
    assert ledger.counts_line(rows) == "하위 이슈 4개(계획 2 · 대기 1 · 머지 1)"
    assert ledger.row_of(rows, 902).state == "대기"


@pytest.mark.parametrize("cell_from, cell_to, why", [
    ("opus·high", "opus·기본", "모델 칸"),
    ("opus·high", "gpt·high", "모델 칸"),
    ("| 머지 |", "| 끝남 |", "상태는"),
    ("claude-home:tools/watchdog/issues.py", "~/repo/issues.py", "파일 영역"),
    ("claude-home:tools/watchdog/issues.py", "claude-home:/srv/u/x", "파일 영역"),
    ("| — | claude-home:tools/watchdog/issues.py", "| 901 | claude-home:tools/watchdog/issues.py", "의존 칸"),
])
def test_each_format_rule_names_the_row(cell_from, cell_to, why):
    rows, errs = ledger.parse(GOOD.replace(cell_from, cell_to, 1))
    assert errs and errs[0][0] == 3 and why in errs[0][1]


def test_draft_rows_may_only_be_planned_or_dropped():
    _rows, errs = ledger.parse(GOOD.replace("| 안4 | 조사 | — | EdgeSquare:src | opus·medium | 계획 |",
                                            "| 안4 | 조사 | — | EdgeSquare:src | opus·medium | 대기 |"))
    assert errs and "안번호" in errs[0][1]


def test_unknown_draft_dependency_and_duplicate_are_errors():
    _r, errs = ledger.parse(GOOD.replace("#902, 안4", "#902, 안9"))
    assert any("안9" in e[1] for e in errs)
    _r, errs = ledger.parse(GOOD + "\n| #901 | 또 | — | claude-home:a | opus·low | 대기 |")
    assert any("두 번" in e[1] for e in errs)


def test_header_and_size_limits():
    assert ledger.parse("| 조각 | 요약 |\n|---|---|")[1]
    many = "\n".join(f"| #{1000 + i} | x | — | claude-home:a | opus·low | 대기 |" for i in range(41))
    _r, errs = ledger.validate(GOOD.split("\n| #901")[0] + "\n" + many)
    assert any("40개까지" in e[1] for e in errs)
    _r, errs = ledger.validate(GOOD + "\n" + "<!-- " + "가" * 6000 + " -->")
    assert any("6,000자" in e[1] for e in errs)


def test_section_and_marker_pairs():
    body = f"앞\n{ledger.BEGIN}\n{ledger.HEAD}\n\n{GOOD}\n{ledger.END}\n뒤"
    assert ledger.section(body) == GOOD
    assert ledger.markers_ok(body) and ledger.markers_ok("본문만")
    assert not ledger.markers_ok(f"앞\n{ledger.BEGIN}\n뒤")
    assert not ledger.markers_ok(f"{ledger.END}\n{ledger.BEGIN}")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def test_api_writes_the_section_and_logs_counts(conn):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정", body="설명")
    code, text = issues.handle_ledger_api(iid, f"{ledger.HEAD}\n\n{GOOD}")
    assert code == 200 and "하위 이슈 4개" in text
    body = tracker.get(conn, iid)["body"]
    assert body.startswith("설명") and ledger.section(body) == GOOD
    assert tracker.log_last_at(conn, iid, "[계획 원장]")
    code, _t = issues.handle_ledger_api(iid, GOOD.replace("머지", "대기", 1))   # 재호출은 덮어쓴다
    assert code == 200 and tracker.get(conn, iid)["body"].count(ledger.BEGIN) == 1


def test_api_refuses_non_coord_issue_bad_format_and_broken_markers(conn):
    plain = tracker.create(conn, "일반", size="M")
    assert issues.handle_ledger_api(plain, GOOD)[0] == 400
    iid = tracker.create(conn, "큰 일", size="L", tags="조정")
    code, text = issues.handle_ledger_api(iid, GOOD.replace("opus·high", "opus·기본"))
    assert code == 400 and "3행" in text
    tracker.update(conn, iid, body=f"앞\n{ledger.BEGIN}\n잘린 구획")
    assert issues.handle_ledger_api(iid, GOOD)[0] == 409
    assert issues.handle_ledger_api(iid, f"{ledger.BEGIN}\n{GOOD}")[0] == 400   # 마커는 싣지 않는다


def test_create_with_parent(conn):
    parent = tracker.create(conn, "큰 일", size="L", tags="조정")
    code, _b, loc = issues.handle_create({"title": ["하위 이슈"], "size": ["S"], "parent": [str(parent)]})
    kid = int(loc.split("added=")[1])
    assert tracker.get(conn, kid)["parent_id"] == parent
    tracker.update(conn, parent, state="done")
    code, body, loc = issues.handle_create({"title": ["하위 이슈2"], "size": ["S"], "parent": [str(parent)]})
    assert code == 400 and loc == "" and "닫혔다" in body
    code, body, loc = issues.handle_create({"title": ["하위 이슈3"], "size": ["S"], "parent": ["99999"]})
    assert code == 400 and "없다" in body


# ── 표 파서의 경계 · 핸들러의 거절 · 라우트 배선 · 두 CLI ─────────────────────────────

def test_tableless_text_is_one_error_not_a_crash():
    for text in ("", None, "   \n\n"):
        rows, errs = ledger.parse(text)
        assert rows == [] and len(errs) == 1 and errs[0][0] == 0 and "표가 없다" in errs[0][1]
    rows, errs = ledger.parse(f"\n{ledger.HEAD}\n\n")                    # 머리만 있는 글 — 머리는 표 밖 줄이 아니다
    assert rows == [] and len(errs) == 1 and errs[0][0] == 0 and "표가 없다" in errs[0][1]
    # 글만 있으면 줄마다 표 밖 줄이고, 표가 없다는 말이 맨 끝에 한 번 더 붙는다
    rows, errs = ledger.parse("그냥 글\n표가 없다")
    assert rows == [] and [e[0] for e in errs] == [1, 2, 0]
    assert all("표 밖 줄이다" in e[1] for e in errs[:2]) and errs[2][1].startswith("표가 없다")


def test_header_only_text_is_one_error_not_a_crash():
    rows, errs = ledger.parse("| 조각 | 합격선 요약 | 의존 | 파일 영역 | 모델 | 상태 |")
    assert rows == [] and len(errs) == 1 and errs[0][0] == 0 and "표가 없다" in errs[0][1]


def test_header_and_separator_lines_are_checked_on_their_own():
    _r, errs = ledger.parse(GOOD.replace("| 합격선 요약 |", "| 요약 |", 1))          # 머리 칸 이름이 다르다
    assert errs and errs[0][0] == 1 and "머리 줄" in errs[0][1]
    _r, errs = ledger.parse(GOOD.replace("| 의존 | 파일 영역 |", "| 파일 영역 | 의존 |", 1))   # 순서가 다르다
    assert errs and errs[0][0] == 1 and "머리 줄" in errs[0][1]
    _r, errs = ledger.parse(GOOD.replace("|---|---|---|---|---|---|", "|---|---|---|", 1))
    assert errs and errs[0][0] == 2 and "구분 줄" in errs[0][1]
    _r, errs = ledger.parse(GOOD.replace("|---|---|---|---|---|---|", "| a | b | c | d | e | f |", 1))
    assert errs and errs[0][0] == 2 and "구분 줄" in errs[0][1]
    aligned = GOOD.replace("|---|---|---|---|---|---|", "|:---|---:|:---:|---|---|---|", 1)
    assert ledger.parse(aligned)[1] == []                                              # 정렬 표식은 받는다


def test_row_with_the_wrong_cell_count_is_named():
    _r, errs = ledger.parse(GOOD.replace("| 머지 |", "| 머지 | 덤 |", 1))
    assert errs[0][0] == 3 and "칸이 6개" in errs[0][1]
    _r, errs = ledger.parse(GOOD.replace("| 머지 |", "| 머지", 1))      # 닫는 | 가 없다
    assert errs[0][0] == 3 and "칸이 6개" in errs[0][1]


def test_dependency_on_itself_and_empty_cells_are_errors():
    _r, errs = ledger.parse(GOOD.replace("| #901 | 원장 헬퍼와 CLI | — |", "| #901 | 원장 헬퍼와 CLI | #901 |"))
    assert any("자기 자신" in e[1] for e in errs)
    _r, errs = ledger.parse(GOOD.replace("| #901 | 원장 헬퍼와 CLI | — |", "| #901 | 원장 헬퍼와 CLI |  |"))
    assert errs[0][0] == 3 and "의존 칸" in errs[0][1]         # 비워 두지 않고 — 를 쓴다
    _r, errs = ledger.parse(GOOD.replace("| #901 | 원장 헬퍼와 CLI |", "| #901 |  |"))
    assert errs[0][0] == 3 and "요약" in errs[0][1]
    _r, errs = ledger.parse(GOOD.replace("claude-home:tools/watchdog/issues.py", " ", 1))
    assert errs[0][0] == 3 and "파일 영역" in errs[0][1]


def test_several_areas_in_one_cell_and_repo_names_with_dots():
    rows, errs = ledger.parse(GOOD.replace("claude-home:tools/watchdog/issues.py",
                                           "claude-home:a/b.py, EdgeSquare:src, my.repo_2:x", 1))
    assert errs == [] and rows[0].areas == ("claude-home:a/b.py", "EdgeSquare:src", "my.repo_2:x")
    for bad in ("tools/watchdog/issues.py", "claude-home:", "claude-home:~/x", "~:x/y"):
        _r, errs = ledger.parse(GOOD.replace("claude-home:tools/watchdog/issues.py", bad, 1))
        assert errs and errs[0][0] == 3 and "파일 영역" in errs[0][1], bad


def _with_area(area):
    """GOOD 의 첫 행(3행) 파일 영역 칸만 갈아 끼운 표."""
    return GOOD.replace("claude-home:tools/watchdog/issues.py", area, 1)


@pytest.mark.parametrize("area", [
    "claude-home:../x", "repo:a/../../b", "claude-home:..", "claude-home:a/..",
    "repo:a/b/../c", "repo:./../x",
])
def test_an_area_with_a_dotdot_segment_is_refused_and_named(area):
    """`..` 구간(`/` 로 쪼갠 한 조각이 정확히 `..`)은 저장소 밖으로 나가는 길이다 — 안으로 되돌아와도 거절한다."""
    _r, errs = ledger.parse(_with_area(area))
    assert errs and errs[0][0] == 3 and "「..」 구간" in errs[0][1] and area in errs[0][1]


@pytest.mark.parametrize("area", [
    "repo:a..b/c", "repo:.github/x", "repo:..a/b", "repo:a/b../c", "repo:a/.../b", "repo:.gitignore",
])
def test_dots_inside_a_name_stay_valid(area):
    rows, errs = ledger.parse(_with_area(area))
    assert errs == [] and rows[0].areas == (area,)


@pytest.mark.parametrize("area", [
    "repo:/etc/passwd", "repo:/", "repo://x", "claude-home:/srv/u/x", "/etc/passwd",
    "/srv/u/x", "~/x", "~", "repo:~/x",
])
def test_an_absolute_or_home_area_is_refused_and_named(area):
    _r, errs = ledger.parse(_with_area(area))
    assert errs and errs[0][0] == 3 and "파일 영역" in errs[0][1] and area in errs[0][1]
    assert "절대 경로" in errs[0][1]                     # 왜 거절인지도 말한다


def test_only_the_offending_areas_of_a_cell_are_named():
    _r, errs = ledger.parse(_with_area("claude-home:ok/a, repo:a/../../b, EdgeSquare:src"))
    assert len(errs) == 1 and errs[0][0] == 3 and "repo:a/../../b" in errs[0][1]
    assert "claude-home:ok/a" not in errs[0][1] and "EdgeSquare:src" not in errs[0][1]
    # 형식이 어긋난 칸과 .. 칸이 한 행에 같이 있으면 둘 다 말한다
    _r, errs = ledger.parse(_with_area("~/x, repo:../y"))
    msgs = " | ".join(e[1] for e in errs)
    assert [e[0] for e in errs] == [3, 3] and "~/x" in msgs and "repo:../y" in msgs


ROW902 = "| #902 | 발사 가드 | #901 | claude-home:tools/watchdog/sessionchat.py | opus·max | 대기 |"
FULL902 = "｜ #902 ｜ 발사 가드 ｜ #901 ｜ claude-home:tools/watchdog/sessionchat.py ｜ opus·max ｜ 대기 ｜"
MARKERS = ["<!-- 합격선:시작 -->", "<!-- 합격선:끝 -->", "<!-- 이정표:시작 -->", "<!-- 이정표:끝 -->"]


def _outside(errs):
    return [e for e in errs if "표 밖 줄이다" in e[1]]


def test_a_row_that_lost_its_leading_pipe_is_refused_not_dropped():
    """줄 머리 파이프가 빠진 행을 말없이 건너뛰면 행이 사라진 채 쓰기가 통과한다 — 본문엔 보이는데
    `counts_line`·`row_of` 는 못 보는 행이 된다."""
    rows, errs = ledger.parse(GOOD.replace("| #902 |", "#902 |", 1))
    assert [e[0] for e in _outside(errs)] == [4] and "#902 | 발사 가드" in _outside(errs)[0][1]
    assert [r.frag for r in rows] == ["#901", "안3", "안4"]          # 행으로는 못 읽는다 — 그래서 오류여야 한다


def test_a_row_with_full_width_pipes_is_refused_not_dropped():
    _r, errs = ledger.parse(GOOD.replace(ROW902, FULL902))
    assert [e[0] for e in _outside(errs)] == [4] and "｜" in _outside(errs)[0][1]


@pytest.mark.parametrize("marker", MARKERS, ids=["scope-begin", "scope-end", "milestone-begin", "milestone-end"])
def test_another_sections_marker_line_is_refused(marker):
    """합격선·이정표 마커 줄이 원장 안에 남으면 뒤의 `issue-scope` 쓰기가 거기서 잘라 원장 끝 마커를 지운다."""
    _r, errs = ledger.parse(GOOD.replace("| 안3 |", f"{marker}\n| 안3 |", 1))
    assert [e[0] for e in _outside(errs)] == [5] and marker in _outside(errs)[0][1]


def test_a_marker_inside_a_cell_is_refused_too():
    _r, errs = ledger.parse(GOOD.replace("| 발사 가드 |", "| 발사 가드 <!-- 합격선:시작 --> |", 1))
    assert [e[0] for e in errs] == [4] and "<!--" in errs[0][1]
    assert ledger.parse(GOOD.replace("| 발사 가드 |", "| 발사 가드 --> 해결 |", 1))[1] == []      # 화살표 `-->` 는 글이다


def test_the_header_line_is_part_of_the_text_and_counted():
    """머리 처리는 parse 안이다 — 오류의 줄 번호는 받은 글(파일)의 줄 번호다."""
    text = f"{ledger.HEAD}\n\n" + GOOD.replace("opus·high", "opus·기본")
    rows, errs = ledger.parse(text)
    assert errs and errs[0][0] == 5 and "모델 칸" in errs[0][1]          # 머리 1 · 빈 줄 2 · 표 머리 3 · 구분 4 · 첫 행 5
    assert [r.frag for r in rows] == ["#901", "#902", "안3", "안4"]
    assert ledger.parse("\n\n" + text)[1][0][0] == 7                    # 앞 빈 줄도 센다
    assert ledger.parse(f"  {ledger.HEAD}  \n{GOOD}")[1] == []            # 머리 줄의 앞뒤 공백은 봐준다


@pytest.mark.parametrize("text, line", [
    (f"{ledger.HEAD}\n{ledger.HEAD}\n{GOOD}", 2),          # 둘째 머리는 표 밖 줄이다
    (f"## 다른 머리\n{GOOD}", 1),
    (f"{GOOD}\n{ledger.HEAD}", 7),                         # 표 뒤의 머리도 표 밖 줄이다
    (f"{ledger.HEAD} 둘\n{GOOD}", 1),
], ids=["second-header", "other-header", "header-after-table", "header-with-suffix"])
def test_only_one_exact_leading_header_line_is_allowed(text, line):
    _r, errs = ledger.parse(text)
    assert [e[0] for e in _outside(errs)] == [line]


def test_errors_are_listed_in_line_order_with_whole_table_ones_last():
    t = GOOD.replace("opus·high", "opus·기본", 1)                              # 3행
    t = t.replace("| 안4 |", "메모 한 줄\n| 안4 |", 1)                          # 6행 표 밖 줄(안4 는 7행으로 밀린다)
    t = t.replace("EdgeSquare:src | opus·medium", "EdgeSquare:src | gpt·medium", 1)   # 7행
    t = t.replace("#902, 안4", "#902, 안9", 1)                                # 표 전체 오류
    _r, errs = ledger.parse(t)
    assert [e[0] for e in errs] == [3, 6, 7, 0]


def test_table_text_drops_the_leading_header_and_surrounding_blank_lines():
    assert ledger.table_text(f"\n\n{ledger.HEAD}\n\n{GOOD}\n\n") == GOOD
    assert ledger.table_text(f"  {ledger.HEAD}  \r\n{GOOD}") == GOOD         # 앞뒤 공백·CRLF
    assert ledger.table_text(GOOD) == GOOD and ledger.table_text("") == "" and ledger.table_text(None) == ""
    assert ledger.table_text(f"앞 글\n{ledger.HEAD}\n{GOOD}").startswith("앞 글")   # 첫 줄이 아닌 머리는 안 뗀다


@pytest.mark.parametrize("frag", ["#0901", "#0", "안0", "안03", "#00", "#1000000", "안1000"],
                         ids=["hash-0901", "hash-0", "draft-0", "draft-03", "hash-00", "hash-7digits", "draft-4digits"])
def test_fragment_numbers_have_no_leading_zero_and_are_not_zero(frag):
    _r, errs = ledger.parse(GOOD.replace("| #901 |", f"| {frag} |", 1))
    assert errs and errs[0][0] == 3 and "조각 칸" in errs[0][1]


def test_a_zero_padded_twin_cannot_hide_behind_the_duplicate_check():
    rows, errs = ledger.parse(GOOD + "\n| #0901 | 쌍둥이 | — | claude-home:a | opus·low | 대기 |")
    assert [e[0] for e in errs] == [7] and "조각 칸" in errs[0][1]
    assert ledger.row_of(rows, 901).summary == "원장 헬퍼와 CLI"
    _r, errs = ledger.parse(GOOD.replace("#902, 안4", "#0902, 안4", 1))           # 의존 칸도 같은 문법이다
    assert errs and errs[0][0] == 5 and "의존 칸" in errs[0][1]
    assert ledger.parse(GOOD.replace("| #901 |", "| #999999 |", 1))[1] == []
    assert ledger.parse(GOOD.replace("| 안3 |", "| 안999 |", 1))[1] == []


@pytest.mark.parametrize("area", ["..:x/y", ".:x", ".github:x", "-a:x", "_a:x"])
def test_a_repo_name_must_start_with_a_letter_or_digit(area):
    _r, errs = ledger.parse(_with_area(area))
    assert errs and errs[0][0] == 3 and "파일 영역" in errs[0][1] and area in errs[0][1]


@pytest.mark.parametrize("area", ["a.b:x", "a-b_c:x", "A1:x", "9repo:x", "claude-home:x"])
def test_repo_names_with_inner_dots_dashes_and_digits_stay_valid(area):
    assert ledger.parse(_with_area(area))[1] == []


def test_fragment_numbers_are_ascii_digits_only():
    _r, errs = ledger.parse(GOOD.replace("| #901 |", "| #٩٠١ |", 1))
    assert errs and errs[0][0] == 3 and "조각 칸" in errs[0][1]
    _r, errs = ledger.parse(GOOD.replace("| #901 |", "| 901 |", 1))
    assert errs and "조각 칸" in errs[0][1]


def test_size_limits_are_inclusive():
    """6,000자 상한은 표 글에서 잰다 — 칸을 채워 경계에 닿는다(HTML 주석 줄은 표 밖 줄이라 오류다)."""
    head = GOOD.split("\n| #901")[0]
    forty = "\n".join(f"| #{1000 + i} | x | — | claude-home:a | opus·low | 대기 |" for i in range(40))
    rows, errs = ledger.validate(head + "\n" + forty)
    assert errs == [] and len(rows) == 40
    pad = 6000 - len(GOOD)
    exact = GOOD.replace("원장 헬퍼와 CLI", "원장 헬퍼와 CLI" + "가" * pad, 1)
    over = GOOD.replace("원장 헬퍼와 CLI", "원장 헬퍼와 CLI" + "가" * (pad + 1), 1)
    assert len(exact) == 6000 and ledger.validate(exact)[1] == []
    assert len(over) == 6001 and any("6,000자" in e[1] for e in ledger.validate(over)[1])     # 6,001자부터 거절
    # 머리 줄과 앞뒤 빈 줄은 세지 않는다 — 같은 표는 머리가 있든 없든 같은 판정이다
    assert ledger.validate(f"\n{ledger.HEAD}\n\n{exact}\n\n")[1] == []
    assert any("6,000자" in e[1] for e in ledger.validate(f"{ledger.HEAD}\n\n{over}")[1])


def test_section_is_empty_unless_the_pair_is_whole():
    assert ledger.section("본문만") == "" and ledger.section(None) == ""
    assert ledger.section(f"앞\n{ledger.BEGIN}\n{ledger.HEAD}\n\n{GOOD}") == ""          # 끝 마커가 없다
    assert ledger.section(f"{ledger.END}\n{ledger.BEGIN}\n{GOOD}") == ""                 # 순서가 뒤집혔다
    assert ledger.section(f"{ledger.BEGIN}\n{GOOD}\n{ledger.END}") == GOOD              # 머리 없이도 읽는다
    assert ledger.section(f"{ledger.BEGIN}\n{ledger.HEAD}\n{ledger.END}") == ""         # 머리만 있는 빈 구획
    assert not ledger.markers_ok(f"{ledger.BEGIN}{ledger.END}\n{ledger.BEGIN}{ledger.END}")   # 둘째 구획


def test_counts_line_and_row_of_edges():
    assert ledger.counts_line([]) == "하위 이슈 0개"
    rows, _e = ledger.parse(GOOD)
    assert ledger.row_of(rows, "901").frag == "#901"             # 문자열 번호도 받는다
    assert ledger.row_of(rows, 4) is None                        # 안4 는 번호가 아니다
    assert ledger.row_of(rows, 999) is None


def test_api_unknown_issue_is_404(conn):
    assert issues.handle_ledger_api(999999, GOOD)[0] == 404


def test_api_empty_or_marker_text_writes_nothing(conn):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정", body="설명")
    for text in ("", "  \n ", None):
        code, msg = issues.handle_ledger_api(iid, text)
        assert code == 400 and "비었다" in msg
    for text in (f"{ledger.BEGIN}\n{GOOD}", f"{GOOD}\n{ledger.END}"):
        code, msg = issues.handle_ledger_api(iid, text)
        assert code == 400 and "마커" in msg
    assert tracker.get(conn, iid)["body"] == "설명"
    assert tracker.log_last_at(conn, iid, "[계획 원장]") is None


def test_api_refusals_change_nothing(conn):
    """거절 셋(비조정 400 · 형식 400 · 마커 짝 409)이 본문도 로그도 안 건드린다."""
    plain = tracker.create(conn, "일반", size="M", body="그대로")
    assert issues.handle_ledger_api(plain, GOOD)[0] == 400
    coord = tracker.create(conn, "큰 일", size="L", tags="조정", body="그대로")
    assert issues.handle_ledger_api(coord, GOOD.replace("opus·high", "opus·기본"))[0] == 400
    broken = f"앞\n{ledger.BEGIN}\n잘린 구획"
    tracker.update(conn, coord, body=broken)
    assert issues.handle_ledger_api(coord, GOOD)[0] == 409
    assert tracker.get(conn, plain)["body"] == "그대로"
    assert tracker.get(conn, coord)["body"] == broken
    for iid in (plain, coord):
        assert tracker.log_last_at(conn, iid, "[계획 원장]") is None


def test_api_non_coord_message_names_the_tag(conn):
    plain = tracker.create(conn, "일반", size="M")
    code, text = issues.handle_ledger_api(plain, GOOD)
    assert code == 400 and f"#{plain}" in text and "조정" in text
    # 태그를 쪼개서 본다 — 부분 문자열(「조정자」)은 조정 이슈가 아니다
    other = tracker.create(conn, "비슷한 태그", size="M", tags="조정자,x")
    assert issues.handle_ledger_api(other, GOOD)[0] == 400


def test_api_head_is_written_once_and_text_outside_the_markers_survives(conn):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정", body="앞 글")
    assert issues.handle_ledger_api(iid, f"\n\n{ledger.HEAD}\n\n{GOOD}\n")[0] == 200
    body = tracker.get(conn, iid)["body"]
    assert body.count(ledger.HEAD) == 1 and body.count(ledger.BEGIN) == 1
    tracker.update(conn, iid, body=body + "\n뒤에 사람이 단 글")
    assert issues.handle_ledger_api(iid, GOOD.replace("머지", "발사", 1))[0] == 200
    body2 = tracker.get(conn, iid)["body"]
    assert body2.startswith("앞 글") and body2.endswith("뒤에 사람이 단 글")
    assert ledger.section(body2) == GOOD.replace("머지", "발사", 1)


def test_api_log_line_carries_the_counts(conn):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정")
    issues.handle_ledger_api(iid, GOOD)
    texts = [x["text"] for x in tracker.logs(conn, iid)]
    assert "[계획 원장] 갱신 — 하위 이슈 4개(계획 2 · 대기 1 · 머지 1)" in texts


def test_api_error_list_is_capped_and_says_so(conn):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정")
    rows = "\n".join(f"| #{1000 + i} | x | — | claude-home:a | opus·기본 | 대기 |" for i in range(30))
    code, text = issues.handle_ledger_api(iid, GOOD.split("\n| #901")[0] + "\n" + rows)
    lines = text.splitlines()
    assert code == 400 and lines[0].startswith("원장 형식이 어긋났다")
    assert len(lines) - 1 == 20 and lines[-1].strip() == "… 외 11건"      # 오류 줄은 20줄 안에서 끝난다
    assert lines[1].startswith("  3행: ")
    one = issues.handle_ledger_api(iid, GOOD.replace("opus·high", "opus·기본"))[1].splitlines()
    assert len(one) == 2 and "…" not in one[-1]                        # 20건 아래면 말줄임이 없다


def test_api_whole_table_errors_have_no_row_number(conn):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정")
    code, text = issues.handle_ledger_api(iid, GOOD.replace("#902, 안4", "#902, 안9"))
    assert code == 400 and "  안3 의 의존 안9 가 표에 없다" in text.splitlines()


def test_api_refuses_an_area_that_leaves_the_repo(conn):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정", body="원래 본문")
    code, text = issues.handle_ledger_api(iid, _with_area("claude-home:../x"))
    assert code == 400 and "  3행: " in text and "claude-home:../x" in text
    assert tracker.get(conn, iid)["body"] == "원래 본문"
    assert issues.handle_ledger_api(iid, _with_area("claude-home:a..b/c"))[0] == 200     # 점이 이름에 있을 뿐이면 된다


@pytest.mark.parametrize("name, text", [
    ("no leading pipe", GOOD.replace("| #902 |", "#902 |", 1)),
    ("full-width pipes", GOOD.replace(ROW902, FULL902)),
    ("stray scope marker line", GOOD.replace("| 안3 |", "<!-- 합격선:시작 -->\n| 안3 |", 1)),
], ids=["no-leading-pipe", "full-width-pipes", "stray-marker-line"])
def test_api_refuses_a_line_outside_the_table_and_writes_nothing(conn, name, text):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정", body="원래 본문")
    code, msg = issues.handle_ledger_api(iid, text)
    assert code == 400 and "표 밖 줄이다" in msg and "  " in msg
    assert tracker.get(conn, iid)["body"] == "원래 본문"
    assert tracker.log_last_at(conn, iid, "[계획 원장]") is None


def test_api_refuses_a_foreign_marker_inside_a_cell(conn):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정", body="원래 본문")
    code, msg = issues.handle_ledger_api(iid, GOOD.replace("| 발사 가드 |", "| 발사 가드 <!-- 이정표:끝 --> |", 1))
    assert code == 400 and "  4행: " in msg and tracker.get(conn, iid)["body"] == "원래 본문"


def test_api_error_numbers_are_the_files_line_numbers(conn):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정")
    text = f"{ledger.HEAD}\n\n" + GOOD.replace("opus·high", "opus·기본")
    code, msg = issues.handle_ledger_api(iid, text)
    assert code == 400 and "  5행: " in msg and "  3행: " not in msg          # 머리가 있는 파일의 5째 줄이 5행이다
    code, msg = issues.handle_ledger_api(iid, "\n\n" + text)                 # 앞 빈 줄도 파일의 줄이다
    assert code == 400 and "  7행: " in msg


def test_a_written_ledger_reads_back_clean(conn):
    """쓸 수 있었다면 읽을 수도 있어야 한다 — 소비자(`parse(section(본문))`)가 오류 없이 같은 행을 본다."""
    iid = tracker.create(conn, "큰 일", size="L", tags="조정")
    assert issues.handle_ledger_api(iid, f"\n{ledger.HEAD}\n\n{GOOD}\n")[0] == 200
    rows, errs = ledger.parse(ledger.section(tracker.get(conn, iid)["body"]))
    assert errs == [] and [r.frag for r in rows] == ["#901", "#902", "안3", "안4"]


# ── 라우트 배선(POST /issues/<id>/ledger) ───────────────────────────────

@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


def _raw_post(c, path, body, tok="tok"):
    """헤더 토큰 + raw 본문 POST — (status, 평문). 4xx 도 예외 없이 돌려준다."""
    req = urllib.request.Request(c.base + path, data=body.encode("utf-8"), method="POST",
                                 headers={"X-Watchdog-Token": tok})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def test_route_is_allowlisted_and_reaches_no_form_action():
    assert console.parse_issue_path("/issues/12/ledger") == (12, "ledger")
    assert console.is_ledger_call("/issues/12/ledger") is True
    assert console.is_ledger_call("/issues/12/scope") is False
    assert console.is_ledger_call("/issues/12/ledger/x") is False
    assert console.is_ledger_call("/issues/x/ledger") is False
    assert "ledger" not in console.ISSUE_FORM_ACTIONS
    r = console.POST_ROUTES.resolve("POST", "/issues/12/ledger")
    assert (r.auth, r.body, r.resp, r.label) == ("header", "raw", "plain", "/issues/<id>/ledger")


def test_route_writes_the_ledger_through_the_live_console(token, conn):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정", body="원래 본문")
    with LiveConsole() as c:
        status, headers, text = c.request(
            "POST", f"/issues/{iid}/ledger", {"X-Watchdog-Token": "tok"},
            f"{ledger.HEAD}\n\n{GOOD}".encode("utf-8"))
    assert status == 200 and headers["content-type"].startswith("text/plain")
    assert text == f"ledger #{iid} — 하위 이슈 4개(계획 2 · 대기 1 · 머지 1)"
    body = tracker.get(conn, iid)["body"]
    assert ledger.section(body) == GOOD and body.startswith("원래 본문")


def test_route_refuses_a_wrong_token_and_writes_nothing(token, conn):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정", body="원래 본문")
    with LiveConsole() as c:
        code, _text = _raw_post(c, f"/issues/{iid}/ledger", GOOD, tok="wrong-tok")
    assert code == 403
    assert tracker.get(conn, iid)["body"] == "원래 본문"


def test_route_relays_the_handler_refusal_as_plain_text(token, conn):
    plain = tracker.create(conn, "일반", size="M")
    with LiveConsole() as c:
        code, text = _raw_post(c, f"/issues/{plain}/ledger", GOOD)
        code_get, _t = c.get(f"/issues/{plain}/ledger")
    assert code == 400 and "조정 이슈" in text
    assert code_get == 404                                         # GET 은 모르는 동작이다


def test_route_short_read_is_400_and_writes_nothing(token, conn):
    """행 경계에서 잘린 표는 그 자체로 형식이 맞다 — 짧은 읽기 검사가 없으면 조각 둘이 말없이
    빠진 채 「갱신됨」이 된다. 선언한 Content-Length 보다 적게 보내고 끊는다."""
    iid = tracker.create(conn, "큰 일", size="L", tags="조정", body="원래 본문")
    data = GOOD.encode("utf-8")
    cut = data.index("\n| 안3".encode("utf-8"))
    assert ledger.validate(data[:cut].decode("utf-8"))[1] == []     # 이 테스트의 전제
    with LiveConsole() as c:
        host, port = c.base.replace("http://", "").split(":")
        s = socket.create_connection((host, int(port)), timeout=5)
        s.sendall((f"POST /issues/{iid}/ledger HTTP/1.1\r\nHost: x\r\nX-Watchdog-Token: tok\r\n"
                   f"Content-Length: {len(data)}\r\n\r\n").encode() + data[:cut])
        s.shutdown(socket.SHUT_WR)                                  # 본문을 다 안 보내고 끊는다
        chunks = []
        while True:
            b = s.recv(65536)
            if not b:
                break
            chunks.append(b)
        s.close()
    resp = b"".join(chunks).decode("utf-8", "replace")
    assert " 400 " in resp.splitlines()[0]
    assert f"본문이 끊겼다: {cut}/{len(data)}B" in resp
    assert tracker.get(conn, iid)["body"] == "원래 본문"
    assert tracker.log_last_at(conn, iid, "[계획 원장]") is None


# ── create 의 parent 보강 ───────────────────────────────────────────────

def _kid(loc):
    return int(loc.split("added=")[1])


def test_create_parent_takes_a_hash_prefix_and_ignores_a_blank_field(conn):
    parent = tracker.create(conn, "큰 일", size="L", tags="조정")
    _c, _b, loc = issues.handle_create({"title": ["하위 이슈H"], "size": ["S"], "parent": [f"#{parent}"]})
    assert tracker.get(conn, _kid(loc))["parent_id"] == parent
    for blank in ("", "  "):
        _c, _b, loc = issues.handle_create({"title": [f"하위 이슈빈칸{len(blank)}"], "size": ["S"], "parent": [blank]})
        assert tracker.get(conn, _kid(loc))["parent_id"] is None
    _c, _b, loc = issues.handle_create({"title": ["부모 없음"], "size": ["S"]})
    assert tracker.get(conn, _kid(loc))["parent_id"] is None


def test_create_parent_refusals_create_nothing(conn):
    parent = tracker.create(conn, "큰 일", size="L", tags="조정")
    n = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    for bad in ("x", "1.5", "-3", "0x1", "#", f"##{parent}", f"#{parent}x", f"{parent} 2"):
        code, body, loc = issues.handle_create({"title": [f"하위 이슈{bad}"], "size": ["S"], "parent": [bad]})
        assert code == 400 and loc == "" and "부모" in body, bad
    tracker.update(conn, parent, state="done")
    code, body, loc = issues.handle_create({"title": ["닫힌 밑"], "size": ["S"], "parent": [str(parent)]})
    assert code == 400 and "닫힌 이슈 밑에 하위 이슈를 만들지 않는다" in body
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == n


def test_create_dedup_hit_keeps_the_first_parent(conn):
    """같은 제목 10초 가드에 걸려 기존 id 를 돌려주는 갈래는 부모를 바꾸지 않는다(종전 동작)."""
    p1 = tracker.create(conn, "큰 일 하나", size="L", tags="조정")
    p2 = tracker.create(conn, "큰 일 둘", size="L", tags="조정")
    _c, _b, loc1 = issues.handle_create({"title": ["같은 제목"], "size": ["S"], "parent": [str(p1)]})
    _c, _b, loc2 = issues.handle_create({"title": ["같은 제목"], "size": ["S"], "parent": [str(p2)]})
    assert _kid(loc1) == _kid(loc2) and tracker.get(conn, _kid(loc1))["parent_id"] == p1


def test_create_parent_is_checked_even_when_the_title_guard_would_hit(conn):
    """검사는 10초 가드 앞이다 — 같은 제목이 방금 담겼어도 어긋난 부모가 「담겼다」로 덮이지 않는다."""
    p1 = tracker.create(conn, "큰 일", size="L", tags="조정")
    issues.handle_create({"title": ["같은 제목"], "size": ["S"], "parent": [str(p1)]})
    code, body, loc = issues.handle_create({"title": ["같은 제목"], "size": ["S"], "parent": ["99999"]})
    assert code == 400 and loc == "" and "없다" in body


PARENT_NOW = "조정 하위 이슈는 coord-launch 로 띄운다 — --now 를 빼라"


def _traces(conn):
    """만들기가 남기는 흔적 — 이슈 행·이슈 로그 행·생성 이벤트(session_event) 행의 수."""
    return tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                 for t in ("issue", "issue_log", "session_event"))


def test_create_refuses_a_fragment_that_asks_for_an_immediate_launch(conn):
    """조각은 coord-launch 로만 띄운다 — parent 와 now 를 같이 달라는 요청은 아무것도 만들기 전에 400 이다."""
    parent = tracker.create(conn, "큰 일", size="L", tags="조정")
    before = _traces(conn)
    code, body, loc = issues.handle_create(
        {"title": ["하위 이슈"], "size": ["S"], "parent": [str(parent)], "now": ["1"]})
    assert code == 400 and loc == "" and PARENT_NOW in body
    assert _traces(conn) == before                       # 이슈 행도 로그도 생성 이벤트도 안 남았다


def test_create_parent_with_now_is_refused_before_the_parent_is_looked_at(conn):
    before = _traces(conn)
    for bad in ("99999", "x", "#"):
        code, body, loc = issues.handle_create(
            {"title": [f"하위 이슈{bad}"], "size": ["S"], "parent": [bad], "now": ["1"]})
        assert code == 400 and loc == "" and PARENT_NOW in body, bad
    assert _traces(conn) == before


def test_create_parent_with_now_is_refused_even_when_the_title_guard_would_hit(conn):
    parent = tracker.create(conn, "큰 일", size="L", tags="조정")
    issues.handle_create({"title": ["같은 제목 둘"], "size": ["S"], "parent": [str(parent)]})
    before = _traces(conn)
    code, body, loc = issues.handle_create(
        {"title": ["같은 제목 둘"], "size": ["S"], "parent": [str(parent)], "now": ["1"]})
    assert code == 400 and loc == "" and PARENT_NOW in body and _traces(conn) == before


@pytest.mark.parametrize("now", ["", "0"])
def test_create_parent_without_an_immediate_launch_request_still_creates(conn, now):
    parent = tracker.create(conn, "큰 일", size="L", tags="조정")
    code, _b, loc = issues.handle_create(
        {"title": [f"하위 이슈{now or 'x'}"], "size": ["S"], "parent": [str(parent)], "now": [now]})
    assert code == 200 and tracker.get(conn, _kid(loc))["parent_id"] == parent


def test_create_now_without_a_parent_is_not_refused(conn):
    """즉시 발사 자체는 조각이 아닌 이슈의 길이다(`issue-new --now`) — parent 가 없으면 now 는 이 함수에서 아무 일도 안 한다."""
    code, _b, loc = issues.handle_create({"title": ["판 밖 발견"], "size": ["S"], "now": ["1"]})
    assert code == 200 and tracker.get(conn, _kid(loc))["parent_id"] is None


# ── bin/issue-ledger ────────────────────────────────────────────────────

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_cli():
    path = os.path.join(ROOT, "bin", "issue-ledger")
    spec = importlib.util.spec_from_loader(
        "issue_ledger_cli", importlib.machinery.SourceFileLoader("issue_ledger_cli", path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["issue_ledger_cli"] = mod
    spec.loader.exec_module(mod)
    return mod


class _Reply:
    def __init__(self, data):
        self._data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._data


@pytest.fixture
def cli(monkeypatch):
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    return _load_cli()


def test_cli_posts_the_file_raw_with_token_and_source_headers(cli, monkeypatch, capsys, tmp_path):
    f = tmp_path / "원장.md"
    f.write_text(f"{ledger.HEAD}\n\n{GOOD}\n", encoding="utf-8")
    sent = []

    def fake_urlopen(req, timeout=None):
        sent.append((req.full_url, req.get_method(), dict(req.header_items()), req.data))
        return _Reply("ledger #7 — 하위 이슈 4개(계획 2 · 대기 1 · 머지 1)\n".encode())
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    cli.main(["issue-ledger", "7", "--file", str(f)])                 # 예외 없음 = 종료 0
    assert capsys.readouterr().out == "ledger #7 — 하위 이슈 4개(계획 2 · 대기 1 · 머지 1)\n"
    (url, method, headers, data), = sent
    assert (url, method) == ("http://ops.example/issues/7/ledger", "POST")
    assert data == f.read_bytes()
    assert headers["X-watchdog-token"] == "tok" and headers["X-watchdog-src"] == "cli:issue-ledger"


def test_cli_http_refusal_exits_1_with_every_reason_line(cli, monkeypatch, tmp_path):
    f = tmp_path / "원장.md"
    f.write_text(GOOD, encoding="utf-8")
    reasons = "원장 형식이 어긋났다 — 아무것도 바꾸지 않았다\n" + "\n".join(
        f"  {n}행: 모델 칸은 「모델·effort」(opus/sonnet/fable · low/medium/high/xhigh/max)다 — 기본은 안 받는다: 'x'"
        for n in range(3, 13))

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(reasons.encode()))
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-ledger", "7", "--file", str(f)])
    msg = str(e.value.code)
    assert e.value.code != 0 and msg.startswith("기록하지 못했다 400: 원장 형식이 어긋났다")
    assert "  12행: " in msg                       # 고칠 곳을 한 번에 다 본다 — 300자에서 안 자른다


def test_cli_unreachable_console_exits_nonzero(cli, monkeypatch, tmp_path):
    f = tmp_path / "원장.md"
    f.write_text(GOOD, encoding="utf-8")

    def fake_urlopen(req, timeout=None):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-ledger", "7", "--file", str(f)])
    assert "관제소에 닿지 못했다" in str(e.value.code)


def test_cli_reads_a_bom_prefixed_file_and_sends_it_without_the_bom(cli, monkeypatch, tmp_path):
    """BOM 이 붙은 파일은 첫 줄이 `\\ufeff## 계획 원장` 이라 서버가 엉뚱한 사유로 거절한다 — utf-8-sig 로 읽는다."""
    f = tmp_path / "원장.md"
    f.write_bytes(b"\xef\xbb\xbf" + f"{ledger.HEAD}\n\n{GOOD}\n".encode())
    sent = []

    def fake_urlopen(req, timeout=None):
        sent.append(req.data)
        return _Reply(b"ok\n")
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    cli.main(["issue-ledger", "7", "--file", str(f)])
    assert sent == [f"{ledger.HEAD}\n\n{GOOD}\n".encode()]


@pytest.mark.parametrize("argv", [
    ["issue-ledger"], ["issue-ledger", "7"], ["issue-ledger", "x", "--file", "a.md"],
    ["issue-ledger", "7", "--file"], ["issue-ledger", "7", "--out", "a.md"],
    ["issue-ledger", "7", "--file", "a.md", "extra"],
])
def test_cli_bad_usage_sends_nothing(cli, monkeypatch, argv):
    def boom(*a, **k):
        raise AssertionError("요청을 보냈다")
    monkeypatch.setattr(cli.urllib.request, "urlopen", boom)
    with pytest.raises(SystemExit) as e:
        cli.main(argv)
    assert "usage: issue-ledger" in str(e.value.code)


def test_cli_unreadable_file_and_missing_token_send_nothing(cli, monkeypatch, tmp_path):
    def boom(*a, **k):
        raise AssertionError("요청을 보냈다")
    monkeypatch.setattr(cli.urllib.request, "urlopen", boom)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-ledger", "7", "--file", str(tmp_path / "없음.md")])
    assert "못 읽었다" in str(e.value.code)
    bad = tmp_path / "깨짐.md"
    bad.write_bytes(b"\xff\xfe\x00 not utf-8")
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-ledger", "7", "--file", str(bad)])
    assert "못 읽었다" in str(e.value.code)
    ok = tmp_path / "원장.md"
    ok.write_text(GOOD, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_TOKEN", "")
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-ledger", "7", "--file", str(ok)])
    assert "토큰이 없다" in str(e.value.code)


# ── 실제 스크립트 ↔ 실제 콘솔(서브프로세스) ────────────────────────────

BIN = os.path.join(ROOT, "bin")


def _run_bin(name, argv, base, tmp_path):
    """`bin/<name>` 을 **직접 실행**(셔뱅·실행 비트 포함)해 테스트 콘솔에 붙인다. 토큰을 env 로 줘서
    `~/.watchdog/token` 을 읽지 않고, 주소는 테스트 콘솔이며, tracker DB 는 임시 경로로 돌려 운영
    DB 를 가리킬 길을 막는다(이 CLI 들은 DB 를 안 연다 — 그래도 수동 실행 규칙과 같은 접두다)."""
    env = dict(os.environ, WATCHDOG_TOKEN="tok", WATCHDOG_OPS=base,
               WATCHDOG_TRACKER_DB=str(tmp_path / "cli-never-opened.db"))
    return subprocess.run([os.path.join(BIN, name), *argv], env=env,
                          capture_output=True, text=True, timeout=60)


def test_issue_ledger_script_writes_the_ledger_through_the_real_console(token, conn, tmp_path):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정", body="원래 본문")
    f = tmp_path / "원장.md"
    f.write_text(f"{ledger.HEAD}\n\n{GOOD}\n", encoding="utf-8")
    with LiveConsole() as c:
        p = _run_bin("issue-ledger", [str(iid), "--file", str(f)], c.base, tmp_path)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == f"ledger #{iid} — 하위 이슈 4개(계획 2 · 대기 1 · 머지 1)"
    body = tracker.get(conn, iid)["body"]
    assert ledger.section(body) == GOOD and body.startswith("원래 본문")
    src = [r for r in tracker.logs(conn, iid) if r["text"].startswith("[계획 원장]")]
    assert src and src[0]["src_kind"] == "cli"                      # 출처 헤더가 서버까지 닿았다


def test_issue_ledger_script_shows_every_row_error_and_exits_nonzero(token, conn, tmp_path):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정", body="원래 본문")
    f = tmp_path / "원장.md"
    f.write_text(GOOD.replace("opus·high", "opus·기본").replace("opus·max", "gpt·max"), encoding="utf-8")
    with LiveConsole() as c:
        p = _run_bin("issue-ledger", [str(iid), "--file", str(f)], c.base, tmp_path)
    assert p.returncode == 1 and p.stdout == ""
    assert p.stderr.startswith("기록하지 못했다 400: 원장 형식이 어긋났다")
    assert "  3행: " in p.stderr and "  4행: " in p.stderr          # 고칠 곳을 한 번에 다 본다
    assert tracker.get(conn, iid)["body"] == "원래 본문"


def test_issue_new_script_creates_the_fragment_under_its_parent(token, conn, tmp_path):
    parent = tracker.create(conn, "큰 일", size="L", tags="조정")
    with LiveConsole() as c:
        p = _run_bin("issue-new", ["하위 이슈 하나", "--size", "S", "--parent", f"#{parent}"], c.base, tmp_path)
        assert p.returncode == 0, p.stderr
        kid = int(p.stdout.split()[0].lstrip("#"))
        assert p.stdout.split()[1] == f"{c.base}/issues/{kid}"
    row = tracker.get(conn, kid)
    assert row["parent_id"] == parent and row["title"] == "하위 이슈 하나" and row["src_kind"] == "cli"


def test_issue_new_script_registers_nothing_under_a_closed_or_missing_parent(token, conn, tmp_path):
    parent = tracker.create(conn, "큰 일", size="L", tags="조정")
    tracker.update(conn, parent, state="done")
    n = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    with LiveConsole() as c:
        closed = _run_bin("issue-new", ["하위 이슈", "--size", "S", "--parent", str(parent)], c.base, tmp_path)
        missing = _run_bin("issue-new", ["하위 이슈", "--size", "S", "--parent", "99999"], c.base, tmp_path)
    assert closed.returncode == 1 and f"부모 #{parent} 은 닫혔다" in closed.stderr
    assert missing.returncode == 1 and "부모 #99999 이 없다" in missing.stderr
    assert closed.stdout == missing.stdout == ""
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == n


def test_form_route_refuses_a_missing_or_closed_parent_with_400(token, conn):
    """CLI 가 미리 보고 막지만 최종선은 서버다 — 폼 경로를 바로 두드려도 400 이고 아무것도 안 만든다."""
    parent = tracker.create(conn, "큰 일", size="L", tags="조정")
    tracker.update(conn, parent, state="done")
    n = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    with LiveConsole() as c:
        missing = c.post("/issues/new", {"title": "하위 이슈", "size": "S", "parent": "99999"}, token="tok")
        closed = c.post("/issues/new", {"title": "하위 이슈", "size": "S", "parent": str(parent)}, token="tok")
    assert missing[0] == 400 and missing[1] == "" and "부모 #99999 이 없다" in missing[2]
    assert closed[0] == 400 and closed[1] == "" and f"부모 #{parent} 은 닫혔다" in closed[2]
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == n


def test_form_route_refuses_a_fragment_with_now_and_writes_nothing(token, conn):
    parent = tracker.create(conn, "큰 일", size="L", tags="조정")
    before = _traces(conn)
    with LiveConsole() as c:
        status, loc, body = c.post(
            "/issues/new", {"title": "하위 이슈", "size": "S", "parent": str(parent), "now": "1"}, token="tok")
    assert status == 400 and loc == "" and PARENT_NOW in body
    assert _traces(conn) == before


def test_issue_new_script_refuses_a_fragment_with_now_and_writes_nothing(token, conn, tmp_path):
    parent = tracker.create(conn, "큰 일", size="L", tags="조정")
    before = _traces(conn)
    with LiveConsole() as c:
        p = _run_bin("issue-new", ["하위 이슈", "--size", "S", "--parent", str(parent), "--now"], c.base, tmp_path)
    assert p.returncode == 1 and p.stdout == "" and PARENT_NOW in p.stderr
    assert _traces(conn) == before


def test_issue_new_script_gives_the_same_reason_when_the_console_is_unreachable(tmp_path):
    """클라이언트가 먼저 거절한다 — 죽은 주소(`WATCHDOG_OPS=http://127.0.0.1:9`)여도 사유가 「닿지 못했다」에 가려지지 않는다."""
    p = _run_bin("issue-new", ["하위 이슈", "--size", "S", "--parent", "5", "--now"], "http://127.0.0.1:9", tmp_path)
    assert p.returncode == 1 and p.stdout == "" and PARENT_NOW in p.stderr and "닿지 못했다" not in p.stderr


def test_issue_ledger_script_accepts_a_bom_prefixed_file(token, conn, tmp_path):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정", body="원래 본문")
    f = tmp_path / "원장.md"
    f.write_bytes(b"\xef\xbb\xbf" + f"{ledger.HEAD}\n\n{GOOD}\n".encode())
    with LiveConsole() as c:
        p = _run_bin("issue-ledger", [str(iid), "--file", str(f)], c.base, tmp_path)
    assert p.returncode == 0, p.stderr
    assert ledger.section(tracker.get(conn, iid)["body"]) == GOOD
