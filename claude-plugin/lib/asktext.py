"""세션의 마지막 글이 사람에게 묻는 글인가, 그렇다면 무엇이라고 되돌리나 — `hooks/ask-card.py` 가 쓴다(이슈 #20153).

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

`wanted` 는 이미 막혔다고 갈린 세션에만 쓰는 넓은 규칙이다(이슈 #20698, 핵심의 `stuck.py`). 사람에게 바란 문장을 돌려주고, 폰 알림과 대화
화면이 그 문장을 보인다. 여기서는 놓치는 쪽이 비싸다 — 놓친 부탁은 소리 없는 알림이 된다. 그래서 `detect` 보다 넓고, 멈춤 훅은 쓰지 않는다.
"""
import re

_FENCE = re.compile(r"```.*?(?:```|\Z)", re.S)
_QUOTED = re.compile(r"「[^」]*」|`[^`]*`|\"[^\"]*\"|“[^”]*”")
_LIGHT = "[🟢🟡🔴]"
_CHOICE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?\d+[.):]\s*(?:\*\*)?\s*" + _LIGHT, re.M)
_NEEDS = re.compile(r"^\W*needs input:", re.M | re.I)
_BLOCKED = re.compile(r"^\W*blocked:(.*)$", re.M | re.I)
_HAND = re.compile(r"사람이|사람 손|수동|직접")
_CLOSE_MARK = re.compile(r"(?<=[.?!])[*_)]+(?=\s)")   # 「…할까요?** 그동안」 — 굵은 글씨를 닫는 표가 문장 끝을 가린다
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
    x = _CLOSE_MARK.sub("", _FENCE.sub("", text or ""))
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


# ── 멈춘 턴 되돌리기 ──────────────────────────────────────────────────────
# Claude 의 멈춤 훅(`hooks/ask-card.py`)과 제 세션의 턴 끝을 스스로 보는 구동기가 함께 쓴다(이슈 #20643). 어떤 때 묻는지는 훅의 머리말에 있다

def target(issues):
    """세션에 붙은 이슈 행들(`tracker.issues_of_session` 의 칸) → (셀 이슈 번호들, 카드를 올릴 이슈 행), 되돌릴 세션이 아니면 None."""
    issues = [i for i in issues if i.get("origin") != "commit"] or issues
    main = next((i for i in issues if i.get("state") != "done"), issues[0]) if issues else None
    return None if main is None or main.get("kind") == "chat" else ({i["id"] for i in issues}, main)


def covered(kind, rows, ids, start):
    """이 물음이 이미 카드로 서 있나 — `rows` 는 열린 결정 전부, `ids` 는 이 세션이 붙은 이슈."""
    mine = [r for r in rows if isinstance(r, dict) and r.get("issue_id") in ids]
    if start and any((r.get("created") or "") >= start for r in mine):
        return True
    return bool(mine) and (kind != "choices" or not start)


def reason(bin_, iid, closed):
    """세션에게 돌려줄 글. `bin_` 은 명령이 있는 폴더이고, 빈 글이면 명령을 이름으로만 적는다(PATH 에 있는 세션)."""
    bin_ = f"{bin_}/" if bin_ else ""
    ask, wait = f"{bin_}issue-ask", f"{bin_}issue-wait-decision"
    if closed:
        where = (f"Issue #{iid} is already closed and a card on a closed issue expires within the hour. First make an open issue for "
                 f'what is left: {bin_}issue-new "<what is left>" --size S --attach. It prints the new number; use it as '
                 "<new issue> below.")
        iid = "<new issue>"
        stop = f"- After posting, run {wait} {iid}: this session is about to be stopped, and the mark starts a new one when the user answers.\n"
    else:
        where = f"Put it on issue #{iid}."
        stop = (f"- If you cannot continue without the answer, run {wait} {iid} and end with "
                "`blocked: 관제소 결정 답 대기 — <issue address>`.\n")
    return (
        "[watchdog] Your last message asks the user something, but only as chat text. The user does not read session chat: they "
        "answer from decision cards, so this question would be missed. Post it as a card now.\n"
        f"- {where}\n"
        f'- Short question (an answer is all you need): {ask} {iid} --short "<question>" [--bg "<one line of context>"] '
        '[--opt "<choice>" --opt "<choice>"]. Keep the question to one sentence of at most 60 characters and each --bg to one sentence, '
        'without "·" or "—".\n'
        f'- A choice with consequences, an approval, or something only the user can do by hand: {ask} {iid} --title "<what is decided>" '
        '--bg "<why now>" --opt "<choice> => <what happens>" --opt "<choice> => <what happens>" --pick <n> --why "<reason>" --wait\n'
        "- One card per question. Write the card in Korean. Do not repeat the question in chat: end with one line that points to the card.\n"
        f"{stop}"
        "- If nothing in the message needs an answer (an optional offer, a report of finished work, or a pointer to a card that is "
        "already up), post nothing and end with one line saying so. This check runs once per user message.")


# ── 막힌 세션의 물음 문장(이슈 #20698) ──────────────────────────────────────
# 폰에 간 막힘 알림 13건과 2026-12-10 뒤 막혀 끝난 턴 130개로 맞췄다. 사람이 움직여야 넘어가는 말투 셋 — 부탁(「실행해 주세요」, 「답해
# 주시면」, 「띄우면 됩니다」), 사람 손(「직접 …하셔야」, 「사람이 …눌러야」), 할 일 머리(「하실 일」). 현장 기술지원 답의 정해진 칸
# (「더 찍어 올 것:」, 「현장 조치:」)은 낱말째 백틱에 싸여 와서 줄 머리로 따로 본다
_PLEASE = re.compile(r"주세요|주십시오|주시겠어요|주시면|주시기|주셔야|주실 (?:것|일|수)|(?:말씀|답|라고 )하(?:시면|셔야)"
                     r"|부탁(?:드[립려]|합니다|해요)|(?:고르|정하|선택하)시면|let me know (?:which|what|whether)|please (?:confirm|choose|pick|approve)", re.I)
_WAY = re.compile(r"(?<!보)시면 됩니다|(?<![보시])면 됩니다|시는 게 (?:가장 )?(?:빠|좋|낫)")
_BYHAND = re.compile(r"(?:직접|사람이|본인|손으로)[^.?!]{0,40}(?:[가-힣]야 [한합하된됩나움]|하는 일|할 일|필요)"
                     r"|(?:하실|사람이 할|답하실) 일|직접 하실|사람 몫|대화에서 답을 기다")
# 사람의 승인이나 앞서 물은 것의 답을 기다린다 — 옆 세션의 답은 `stuck` 이 가른다
_AWAIT = re.compile(r"(?:사용자|(?<!받는 )사람|승인|여쭌|여쭤|물은|물어본)[^.?!]{0,30}기다(?:리|립|린|려)|승인(?:이|을)? ?(?:필요|대기)|(?:사용자|(?<!받는 )사람)[^.?!]{0,20}필요")
_FIELD = re.compile(r"^\W*(더 찍어 올 것|현장 조치|(?:직접 )?하실 일|(?:사람이|직접) 할 일|정해 주실 것)(?:\W*:[\s`*]*(.*)|\W*)$")
_NOTHING = re.compile(r"(?:없습니다|없다|없어요|않아도 됩니다|안 하셔도 됩니다)\W*$")      # 「사람이 할 일은 없습니다」
# 결정 카드를 가리키는 문장 — 그 카드가 제 알림을 낸다
_CARD = re.compile(r"(?:결정|카드|승인 묶음)[^?!]{0,60}(?:답|골라|고르|눌러|누르|승인|기다|여쭙|올라)|(?:답하시면|답을 주시면) 관제소가")
_OPTIONAL = re.compile(r"려면(?=[\s,])")             # 「지우려면 …치시면 됩니다」는 하고 싶을 때의 길이다
# 인사말과 읽을거리 안내 — 답이 없어도 된다(「필요하면 언제든 말씀해 주세요」, 「리포트에서 확인하시면 됩니다」)
_COURTESY = re.compile(r"언제든|(?:필요|원|궁금)하(?:시)?면|(?:궁금하|더 (?:필요하|궁금하)|문제가 있|이상이 있)\S*면"
                       r"|(?:리포트|문서|화면|링크|로그|목록|안내서)[^.?!]{0,20}(?:확인하|보|읽으)시?면 됩니다")
_REPORT = re.compile(r"(?:넘겼|했|됐|막았)습니다\W*$|(?:아닙니다|않습니다|않는다|아니다)\W*$")      # 사람 손 이야기지만 끝난 일이거나 아니라는 말


_MARK = re.compile(r"(?:\?|까요|습니까|입니까)\W*(?:\([^)]*\)\W*)?$")        # 말끝을 안 가린다(「지울까?」, 「A 와 B 중 어느 쪽?」) — 놓치면 물음이 조용히 묻힌다
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_KEPT = re.compile("\ue000(\\d+)\ue001")


def wanted(text):
    """막혀 쉬는 세션의 마지막 글 → 사람에게 바란 문장(꾸밈 글자를 뗀 한 줄), 없으면 빈 글. 물음표로 끝나는 문장이 있으면 그 마지막, 아니면 첫
    부탁이다. 따옴표와 백틱 안은 규칙이 못 보게 가렸다가 돌려줄 때 되살린다(「`issue-launch 7` 로 띄우면 됩니다」)."""
    kept = []

    def hide(m):
        kept.append(m.group(0))
        return f"\ue000{len(kept) - 1}\ue001"

    def show(s):
        s = _KEPT.sub(lambda m: kept[int(m.group(1))], s)
        return " ".join(re.sub(r"[*`]+", "", _LINK.sub(r"\1", s)).split())

    raw = _CLOSE_MARK.sub("", _FENCE.sub("", text or "")).splitlines()
    asks, wants = [], []
    for i, line in enumerate(raw):
        m = _FIELD.match(line)
        if m:
            rest, after = m.group(2) or "", next((n.strip() for n in raw[i + 1:] if n.strip()), "")
            wants.append(f"{m.group(1)}: {f'{rest} {after}'.strip() if not rest or rest.startswith('(') else rest}")
            continue
        for s in _sentences(_QUOTED.sub(hide, line)):
            if _QUESTION.search(s) or _MARK.search(s):
                asks.append(s)
            elif _NEEDS.search(s) or _BLOCKED.search(s) and _HAND.search(s) or not _NOTHING.search(s) and not _CARD.search(s) and (
                    _AWAIT.search(s) or not _COURTESY.search(s) and (
                        _PLEASE.search(s) or not _OPTIONAL.search(s) and (_WAY.search(s) or _BYHAND.search(s) and not _REPORT.search(s)))):
                wants.append(s)
    pick = next((n for n in raw if _CHOICE.match(n)), "") if detect(text) == "choices" else ""
    return show(asks[-1] if asks else pick or (wants[0] if wants else ""))


def asks(want):
    """`wanted` 가 돌려준 문장이 물음인가(부탁이나 할 일이 아니라)."""
    return bool(want) and _MARK.search(want) is not None
