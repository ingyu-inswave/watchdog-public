"""usagerole — 하위 세션(subagent) 한 건이 무슨 일을 맡았는지 역할 이름으로 가른다(이슈 #20436 판 2, 설계서 3·4절).

입력은 세 가지다 — 하위 세션인지(`is_sub`), 에이전트 종류(`agent_type`), 발사문(`prompt`).
에이전트 종류가 이름으로 정해진 것은 이름대로 가르고, `general-purpose` 만 발사문 첫머리의 낱말로 근사한다
(#20337 `gprole` 과 같은 근사 분류 — 시안 `work/usage_ref.py` 의 `gp_role` 과 `work/build.py` 의 `role()` 을 규칙 그대로 옮겼다).
근사라서 틀릴 수 있다. 규칙을 바꾸면 `ROLE_V` 를 올려 이미 센 행을 다시 가르게 한다.

순수 함수만 둔다 — 파일·DB 를 읽지 않는다.
"""
import re

ROLE_V = 1                      # 가르는 규칙의 판 번호 — 규칙을 고치면 올린다

MAIN = "주 세션"
UNKNOWN = "모름"
IMPL = "구현"
TASK_REVIEW = "작업 리뷰"
DESIGN = "화면 설계"
MERGE_REVIEW = "머지 리뷰"
CHECK = "독립 확인"
RESEARCH = "조사"
OTHER = "그 밖 일꾼"
ROLES = (MAIN, IMPL, TASK_REVIEW, DESIGN, MERGE_REVIEW, CHECK, RESEARCH, OTHER, UNKNOWN)

# 이름으로 정해지는 에이전트 종류(`watchdog:` 머리는 뗀 이름)
_BY_AGENT_TYPE = {
    "ui-ux-expert": DESIGN,
    "independent-checker": CHECK,
    "recipient-checker": CHECK,
    "code-reviewer": MERGE_REVIEW,
    "Explore": RESEARCH,
}

# general-purpose 안의 안쪽 갈래(밖으로 나가지 않는다)
_G_REVIEW = "review"
_G_IMPL = "impl"
_G_RESEARCH = "research"
_G_OTHER = "other"

_GP_BY_KIND = {_G_IMPL: IMPL, _G_REVIEW: TASK_REVIEW, _G_RESEARCH: RESEARCH}

_HEAD = 300        # 갈래를 읽는 발사문 첫머리 글자 수
_WIDE = 700        # 지침 파일 이름까지 찾는 글자 수
_LEAD = 130        # 리뷰로 읽힌 것을 다시 가를 때 보는 맨 앞 글자 수

_DOC_READER = re.compile(r"reader|check the document|reading a product document|read-only pre-flight")
_IMPL_WORDS = re.compile(r"implement|impl-|fix-task|fix-prompt|fix round|you implement|rewriting the body")
_RESEARCH_WORDS = re.compile(r"benchmark|research")
_CAPTURE_WORDS = re.compile(r"screenshot|capture|evidence|harness|verif|report for|first-time user|auditing")
_FILE_POINTER = re.compile(r"instructions are in|full instructions|task instructions")

# 리뷰 낱말이 들었어도 실은 고치는 쪽인 발사문 / 그래도 리뷰인 발사문
_FIXER_WORDS = re.compile(
    r"\bimplementer\b|\bfixer\b|you are fixing"
    r"|appl(y|ying) (the |these |code-)?(code-?)?(review )?(fix|finding)"
    r"|fix(ing)? (the |final-|task-|these )?(review|finding)"
    r"|fix wave|fix round|fix implement|^fix |address(ing)? (the |these )?(review|finding)")
_REVIEWER_WORDS = re.compile(
    r"re-?review(er)? (the|of|for|pan|prompt)|scoped re-?review"
    r"|you are (a |the )?(task |scoped |code )*(re-?)?reviewer|you are (re-)?reviewing|reviewer\.md")

_LEAD_RESEARCH = re.compile(r"^(web )?research|research task")
_LEAD_IMPL = re.compile(
    r"you implement|^implement|fix agent|fix-task|you are implementing|you are an? (fix|implement)"
    r"|impl[-/]|you are drafting|rewriting")


def _file_pointer_kind(wide):
    """「지침은 X.md 에 있다」꼴이면 그 파일 이름으로 가른다."""
    found = re.search(r"(\S+\.md)", wide)
    name = found.group(1) if found else ""
    if "review" in name:
        return _G_REVIEW
    if "impl" in name or "task" in name or "fix" in name:
        return _G_IMPL
    return _G_OTHER


def _gp_kind(prompt):
    """general-purpose 발사문을 낱말로 가르는 첫 단(근사). 위에서부터 먼저 맞는 것이 이긴다."""
    wide = (prompt or "")[:_WIDE].lower()
    head = wide[:_HEAD]
    if "design reviewer" in head:
        return _G_OTHER                 # 화면 캡처 설계 리뷰 — 안쪽에선 따로였으나 밖 이름은 같다
    if "will implement this screen later" in head:
        return _G_OTHER                 # 구현 전 읽기 점검
    if "review" in head:
        return _G_REVIEW
    if _DOC_READER.search(head):
        return _G_OTHER
    if _IMPL_WORDS.search(head):
        return _G_IMPL
    if _RESEARCH_WORDS.search(head):
        return _G_RESEARCH
    if _CAPTURE_WORDS.search(head):
        return _G_OTHER
    if _FILE_POINTER.search(head):
        return _file_pointer_kind(wide)
    return _G_OTHER


def _gp_role(prompt):
    head = (prompt or "")[:_HEAD].lower()
    kind = _gp_kind(prompt)
    # 리뷰 낱말이 걸렸어도 고치는 발사문이면 구현
    if kind == _G_REVIEW and _FIXER_WORDS.search(head) and not _REVIEWER_WORDS.search(head):
        kind = _G_IMPL
    # 리뷰로 남은 것 가운데 맨 앞이 조사·구현인 것을 다시 가른다
    if kind == _G_REVIEW:
        lead = head[:_LEAD]
        if _LEAD_RESEARCH.search(lead):
            kind = _G_RESEARCH
        elif _LEAD_IMPL.search(lead):
            kind = _G_IMPL
    return _GP_BY_KIND.get(kind, OTHER)


def role(is_sub, agent_type, prompt):
    """역할 이름 하나(`ROLES` 안). 하위 세션이 아니면 주 세션, 이름을 모르는 종류는 그 밖 일꾼."""
    if not is_sub:
        return MAIN
    name = (agent_type or "").replace("watchdog:", "")
    if name == "general-purpose":
        return _gp_role(prompt)
    return _BY_AGENT_TYPE.get(name, OTHER)
