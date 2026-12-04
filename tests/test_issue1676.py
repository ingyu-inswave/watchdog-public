"""이슈 #1676 — 합격선 표지는 줄 머리에 단독으로 선 줄만 인정한다.

#1674 본문이 표지를 백틱 안에 인용했더니 `scope_section` 이 그 인용을 구획 시작으로 읽어
발사문 꼬리 합격선이 엉뚱한 3,425자로 실렸고, `issue-scope` 재호출(`apply_scope`)은 인용~진짜
끝 표지 사이의 사람 본문을 덮어쓸 판이었다. 세 함수(has_scope·scope_section·apply_scope)가
한 판정을 쓴다.
"""
import issues

REAL = "진짜 합격선 — 표지 판정만 고친다."
HUMAN = "사람이 쓴 발견 4 설명 문장."
QUOTED = (
    "## 발견\n\n"
    f"4. 합격선 시작 표지 `{issues.SCOPE_BEGIN}` 를 본문에 인용했다.\n"
    f"{HUMAN}\n\n"
    f"{issues.SCOPE_BEGIN}\n{issues.SCOPE_HEAD}\n\n{REAL}\n{issues.SCOPE_END}\n"
)


def test_quoted_marker_before_real_block_reads_only_real_block():
    assert issues.scope_section(QUOTED) == REAL


def test_apply_scope_keeps_body_between_quote_and_real_block():
    new = issues.apply_scope(QUOTED, "새 합격선")
    assert issues.scope_section(new) == "새 합격선"
    # 인용 줄과 사람 문장은 바이트 그대로 남는다 — 구획만 갈렸다.
    assert new.startswith(QUOTED.split(issues.SCOPE_BEGIN + "\n", 1)[0])
    assert HUMAN in new
    assert REAL not in new
    lines = new.splitlines()
    assert lines.count(issues.SCOPE_BEGIN) == 1 and lines.count(issues.SCOPE_END) == 1


def test_quote_only_is_not_a_section():
    body = f"표지는 `{issues.SCOPE_BEGIN}` 와 `{issues.SCOPE_END}` 다.\n"
    assert issues.has_scope(body) is False
    assert issues.scope_section(body) == ""
    # 구획이 없으니 끝에 새로 붙고, 인용 문장은 그대로다.
    new = issues.apply_scope(body, "A")
    assert new.startswith(body.rstrip())
    assert issues.scope_section(new) == "A"


def test_quoted_end_marker_inside_real_block_does_not_cut_it():
    """구획 안 문장이 끝 표지를 인용해도 진짜 끝 줄까지 읽는다."""
    inner = f"끝 표지는 `{issues.SCOPE_END}` 다.\n둘째 줄"
    body = f"앞\n{issues.SCOPE_BEGIN}\n{issues.SCOPE_HEAD}\n\n{inner}\n{issues.SCOPE_END}\n뒤\n"
    assert issues.scope_section(body) == inner
    new = issues.apply_scope(body, "B")
    assert new == f"앞\n{issues.SCOPE_BEGIN}\n{issues.SCOPE_HEAD}\n\nB\n{issues.SCOPE_END}\n뒤\n"


def test_marker_line_tolerates_trailing_space_and_crlf():
    body = f"앞\r\n{issues.SCOPE_BEGIN}  \r\n{issues.SCOPE_HEAD}\r\n\r\n{REAL}\r\n{issues.SCOPE_END}\r\n"
    assert issues.has_scope(body)
    assert issues.scope_section(body) == REAL


def test_indented_marker_is_not_a_section():
    body = f"    {issues.SCOPE_BEGIN}\n내용\n    {issues.SCOPE_END}\n"
    assert issues.has_scope(body) is False
    assert issues.scope_section(body) == ""


def test_milestone_shares_the_same_rule():
    """이정표 구획도 같은 헬퍼를 쓴다 — 한쪽만 고쳐지는 드리프트가 없다."""
    body = (f"`{issues.MILESTONE_BEGIN}` 를 인용한다.\n사람 글\n\n"
            f"{issues.MILESTONE_BEGIN}\n{issues.MILESTONE_HEAD}\n\n판 1\n{issues.MILESTONE_END}\n")
    assert issues.milestone_section(body) == "판 1"
    new = issues.apply_milestone(body, "판 2")
    assert "사람 글" in new and issues.milestone_section(new) == "판 2"
    assert issues.has_milestone(f"`{issues.MILESTONE_BEGIN}`") is False


def test_end_marker_line_before_begin_is_ignored():
    """시작 표지 앞에 홀로 선 끝 표지 줄은 짝이 아니다 — 끝은 시작 뒤에서 찾는다."""
    head = f"옛 구획 잔재\n{issues.SCOPE_END}\n사람 글\n"
    body = head + f"{issues.SCOPE_BEGIN}\n{issues.SCOPE_HEAD}\n\n{REAL}\n{issues.SCOPE_END}\n"
    assert issues.scope_section(body) == REAL
    new = issues.apply_scope(body, "C")
    assert new.startswith(head) and issues.scope_section(new) == "C"
