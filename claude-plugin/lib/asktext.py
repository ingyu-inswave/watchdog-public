"""세션의 마지막 글이 사람에게 묻는 글인가 — `hooks/ask-card.py` 가 쓴다(이슈 #20153).

관제소 이슈에 붙은 세션이 대화 글로만 물으면 그 물음은 세션을 열어 봐야 보인다. 이 모듈은 글만 보고(네트워크 없이) 물음 꼴을 가른다.
2026-11-25 12시 ~ 12-09 이슈 세션의 턴 끝 글 가운데 446개를 가려 놓고 맞춘 낱말 규칙이다. 놓치는 쪽보다 잘못 잡는 쪽이 비싸다 — 잘못
잡으면 세션이 한 번 더 돌고, 없어도 될 카드가 설 수 있다. 그래서 확실한 꼴만 잡는다.

- `choices`: 신호등 붙은 번호 보기가 둘 이상(`1. 🟢 …`)
- `needs`: `needs input:` 줄, 또는 사람 손을 기다린다고 적은 `blocked:` 줄
- `question`: 존댓말 물음표로 끝나는 문장
- `request`: 「정해 주세요·골라 주세요·알려 주세요」로 끝나는 조건 없는 문장(「문제가 있으면 알려 주세요」는 물음이 아니다).
  「풀어·넣어·보내 주세요」는 넣지 않는다 — 실제 글에서는 거의 다 끝난 일의 보고가 적은 사람 몫이고, 그것은 리포트의 「당신이 할 일」이 맡는다

인용(`>`), 코드 울타리, 낫표·백틱·따옴표 안은 보지 않는다 — 세션이 남의 글을 옮긴 것이다. 이미 올린 결정을 가리키는 문장(「결정 12.3 에
답해 주세요」)도 물음이 아니다.
"""
import re

_FENCE = re.compile(r"```.*?(?:```|\Z)", re.S)
_QUOTED = re.compile(r"「[^」]*」|`[^`]*`|\"[^\"]*\"|“[^”]*”")
_LIGHT = "[🟢🟡🔴]"
_CHOICE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?\d+[.):]\s*(?:\*\*)?\s*" + _LIGHT, re.M)
_NEEDS = re.compile(r"^\W*needs input:", re.M | re.I)
_BLOCKED = re.compile(r"^\W*blocked:(.*)$", re.M | re.I)
_HAND = re.compile(r"사람이|사람 손|수동|직접")
_SENT = re.compile(r"(?<=[.?!])\s+")
_QUESTION = re.compile(r"(?:까요|나요|가요|[은는할될을일]지요|세요|겠어요|습니까|입니까|됩니까)\s*\?\W*(?:\([^)]*\)\W*)?$")
_REQUEST = re.compile(r"(?:정해|골라|선택해|답해|말씀해|알려|눌러|띄워|붙여|적어|승인해|허락해)\s*(?:주세요|주십시오|주시겠어요)")
# 조건절 — 「…면 」 앞이 이름씨(화면·장면 …)면 조건이 아니다
_IF = re.compile(r"(?<![화장측표정전국])면(?=[\s,])|거든(?=[\s,])|때는?(?=[\s,])")
_POINTS = re.compile(r"(?:결정|카드|승인 묶음)[^?!]{0,40}답해\s*(?:주세요|주십시오)")


def _sentences(text):
    for line in text.splitlines():
        if line.lstrip().startswith(">"):
            continue
        for s in _SENT.split(_QUOTED.sub("", line)):
            s = s.strip(" *_")
            if s:
                yield s


def detect(text):
    """세션의 마지막 글 → `choices`·`needs`·`question`·`request` 또는 빈 글(물음이 아니다)."""
    x = _FENCE.sub("", text or "")
    if len(_CHOICE.findall(x)) >= 2:
        return "choices"
    if _NEEDS.search(x) or any(_HAND.search(m.group(1)) for m in _BLOCKED.finditer(x)):
        return "needs"
    for s in _sentences(x):
        if _QUESTION.search(s):
            return "question"
        if _REQUEST.search(s) and not _IF.search(s) and not _POINTS.search(s):
            return "request"
    return ""
