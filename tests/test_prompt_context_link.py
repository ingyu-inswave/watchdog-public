"""발사 프롬프트의 프로젝트 맥락은 **링크**로 준다(이슈 #68 3항)."""
import issues
import tracker
from config import OPS_SVC_BASE

LONG = ("현재 상태: 1단 완료\n" + "중간 맥락 줄\n" * 40 + "다음 할 일: 2단")


def _row(brief=LONG, key="pj", sibs=0):
    c = tracker.connect()
    pid = tracker.project_create(c, key, "프젝")
    if brief:
        tracker.brief_set(c, pid, brief, "", "web")
    iid = tracker.create(c, "이번 일", size="M")
    tracker.set_issue_projects(c, iid, [pid])
    for i in range(sibs):
        sid = tracker.create(c, f"형제 {i}", size="M")
        tracker.set_issue_projects(c, sid, [pid])
    row = tracker.get(c, iid)
    c.close()
    return row


def test_brief_body_is_not_pasted_into_the_prompt():
    """전문을 통째로 실으면 발사할 때마다 프롬프트가 브리프 크기만큼 불어난다
    — 상한이 4000자라 이슈 본문보다 커지는 일이 잦았다."""
    p = issues.session_prompt(_row())
    assert "중간 맥락 줄" not in p
    assert "다음 할 일: 2단" not in p


def test_prompt_carries_the_brief_url_and_how_to_read_it():
    p = issues.session_prompt(_row())
    assert f"{OPS_SVC_BASE}/projects/pj/brief" in p
    assert "curl" in p                       # 읽는 법까지 줘야 실제로 읽는다


def test_prompt_keeps_the_first_line_as_a_handle():
    """링크만 주면 무슨 프로젝트인지 한 줄도 모르는 채 판단이 시작된다."""
    p = issues.session_prompt(_row())
    assert "현재 상태: 1단 완료" in p


def test_prompt_says_how_big_the_brief_is():
    p = issues.session_prompt(_row())
    assert f"{len(LONG.strip())}자" in p


def test_empty_brief_still_tells_the_session_to_fill_it():
    p = issues.session_prompt(_row(brief=""))
    assert "브리프 없음" in p
    assert "/projects/pj/brief" not in p     # 빈 것을 읽으라 시키지 않는다


def test_sibling_list_is_capped_with_a_link():
    p = issues.session_prompt(_row(sibs=9))
    assert p.count("- #") <= issues.PROMPT_SIBS_MAX
    assert "외 " in p and f"{OPS_SVC_BASE}/projects/pj" in p


def test_short_sibling_list_has_no_more_line():
    p = issues.session_prompt(_row(sibs=2))
    assert p.count("- #") == 2
    assert "외 " not in p


def test_update_instruction_survives():
    """브리프를 링크로 바꿔도 '마무리 때 갱신하라'는 꼬리는 남아야 한다."""
    assert "project-brief set pj" in issues.session_prompt(_row())
