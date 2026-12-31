"""묻지 않고 정하기(이슈 #20794) — 되돌릴 수 있는 물음은 세션이 권한 쪽으로 정하고, 사람은 저녁에 모아 보고 틀린 것을 뒤집는다.

세션은 물음에 종류(`KINDS`)를 달 뿐이고, 정할지 물을지는 여기(`why_ask`)가 서버에서 고른다. 종류가 달린 물음은 정한 것만이
아니라 물은 것도 표 `settled` 에 적는다(`record`) — 그래야 꺼진 종류의 「권한 대로 고른」 비율이 쌓인다(`rates`). 사람이 본
것에서 뒤집힌 비율이 높으면 그 종류를 끈다(`brake`). 다시 켜는 것은 사람이고 켠 때부터 새로 센다(`stamp_on`).
사람이 정한 것을 뒤집는 길은 `flip` 이고 몸은 `settleflip` 이다.

표의 `q` 는 묶음 속 물음 번호(보통 결정은 0), `rec`·`pick` 은 1부터 세는 보기 번호이고 `pick=0` 은 글 답이다. 뒤집혔다는
`mode='settled' AND pick IS NOT NULL AND pick<>rec` 다. `kind` 가 빈 줄은 어느 비율에도 안 든다. 이 표는 이 PC 에만 있고
팀 서버로 보내지 않는다 — 결정 번호가 바뀌는 자리(`teampush.renumber_decision`, `move`, `carry`)가 따라 고친다.

`decisions`·`disposition` 은 함수 안에서만 import 한다 — 그 둘이 이 모듈을 부른다(`disposition` 과 같은 까닭, 순환 금지)."""
import datetime
import json
import re
import shlex

import defaults
import tracker

KINDS = {"fork": "설계 갈림길", "outside": "판 밖 등록", "launch": "이슈 띄우기", "screen": "화면 세부", "method": "동작 방식"}
DAY_CAP, ISSUE_CAP = 60, 8          # 하루에 묻지 않고 정하는 상한(관제소, 이슈 하나) — 안전 막이라 설정이 아니다
BRAKE_LAST, BRAKE_MIN = 20, 5       # 브레이크는 사람이 본 최근 `BRAKE_LAST` 건을 보고, `BRAKE_MIN` 건이 넘어야 건다
RATE_DAYS = 30
ON_AT, OFF_WHY = "settle.on_at.", "settle.off_why."      # `setting` 열쇠 머리, 뒤는 종류
# 승인 카드 전체에 글로 답하면 어느 갈림길을 고쳤는지 모르고, 「고칠 곳」으로 돌려보내면 그대로 둔 것이 동의가 아니다 — 묶음 속 물음(`q>0`)의 그 `pick=0` 은 어느 비율에도 안 든다.
# 그 물음 하나를 뒤에 뒤집은 것(`flip_did`)은 글로 적었어도 뒤집힘이다(설계 5·7)
_COUNTED = "NOT (q>0 AND IFNULL(pick,-1)=0 AND flip_did IS NULL)"
_LABEL_END_RE = re.compile(r"\s+—\s+|\s*\(")       # 보기 머리의 끝
# 승인 물음(`approvals`)은 고칠 것을 적는 보기로 알아본다 — 보기 머리가 그 말로 끝나야 하고, 「고칠」 뒤의 낱말은 가리지 않는다(앞에 「고칠 것이
# 있으면」 도 온다). 「고칠 곳을 적는 칸을 둔다」·「고칠 곳을 목록에 적는다」는 만들 것을 고르는 갈림길이다. 승인하는 말(「이대로 승인」·「시안대로」)은
# 자유 글이라 어느 보기가 승인인지 고를 때만 본다
_APPROVE_RE = re.compile(r"승인(?:한다)?$|^(?:이대로 )?승인(?=\s|$)")
_MEND = r"(?:고칠|고쳐야 할|바꿀|수정할|손볼|되돌릴|뺄)"
_NOUN = r"(?:곳|점|것|게|값|꼴|글|데|부분|내용|사항|문구|문장|경계|경로)"
# 조사가 없거나 「만」 이면 늘 쓰는 낱말만 — 「고칠 곳에」 는 딴말이고, 「바꿀 칸만 적는다」 는 만들 범위를 고르는 갈림길이다
_WHAT = rf"(?:[가-힣]+?(?:을|를)|{_NOUN}만?)"
_HOW = r"(?:(?:답에|글로|여기에|직접) )?"
_FIX_RE = re.compile(rf"(?:^|[,.]\s*){_MEND} (?:(?:[가-힣]+?[이가]|{_NOUN}) (?:있으면|있다면) {_HOW}(?:{_MEND} {_WHAT} )?|{_WHAT} {_HOW})"
                     r"(?:적(?:는다|겠다|기|음|어 (?:보낸다|보내겠다|준다|주겠다|답한다))|알려 준다|말한다)\.?$")

# 따로 올린 물음(`why_ask`)에서만 본다 — 승인 카드에 접힌 갈림길은 사람이 승인하며 보니 위험 낱말까지만 본다(`foldable`). 의심되면 묻는다
_APPROVE_HEAD_RE = re.compile(r"^승인(?=\s*[:,.])|승인(?:한다|하고)|^이대로(?! ?(?:둔|두))|^(?:시안|설계|제안|계획)(?:서)?대로"
                              r"|^(?:고칠|고쳐야 할|바꿀|수정할) ?(?:곳|것|점|데|번호)"
                              # 머리가 이 말뿐이거나 앞이 안을 가리킬 때만 — 「서버가 확정한다」·「한 번에 진행한다」 는 만들 것이다
                              r"|(?:^|^그대로 |(?:^|\s)(?:(?:(?:[이그위] ?|권장 ?|[0-9A-Za-z] ?)?안|시안|설계|제안|계획|합격선)(?:서)?(?:으로|로|대로|을|를|에(?= 동의))? ))"
                              r"(?:(?:확정|통과)(?:한다)?|진행한다|동의한다|(?i:ok))(?=\s*(?:$|[.,:!]))")
_ENDS = r"(?:(?=\s*(?:$|[\n,.:;?!)」]|—|=>|여부))|만\s|로 (?:한|정))"        # 「메일 보내기」 는 하는 일이고 「보내기 단추」 는 이름이다


def _acts(stem, now, will, noun):
    """동사 하나가 「한다」·「할까」·「하고」·「하기」 로 쓰인 꼴. 이미 한 것과 설명(「보낸 글」·「보낼 때」·「보내면」·「보내는 방법」)은 뺀다."""
    return rf"(?:{now}다|{will}(?:까|지|게| 건)|{stem}(?!지|는|기|면|던|려|개)|{stem}는 (?:쪽|것|게|편)|{noun}{_ENDS})"


_UP = f"(?:{_acts('올리', '올린', '올릴', '올리기')}|올려)"
# 남에게 나가거나 되돌리기 어려운 일. 위임 처분의 위험 낱말(`disposition.RISK_WORDS_RE` — 넓이는 사람이 정했다)에 더해 본다
_OUT_ACTS = (
    rf"(?<!려){_acts('보내', '보낸', '보낼', '보내기')}|발송(?!처)|전송(?:한|할|하)|회신(?!\s*초안)|답장(?!\s*초안)|제출(?:한|할|하)|초대(?:한|할|하)",
    r"(?:에게|께)[^\n,.]{0,12}(?:알린|알릴|알려|전한다|전할|전달|묻는|물어|말한)|공지(?:한|할|하|를)|공유(?:한다|할까|하고)|(?:채널|슬랙|디스코드)에 [^\n,.]{0,12}(?:알린|알릴|쓴다|쓸|적는|적을|남긴|남길)|(?:메일|메시지|문자)[이가은는도]? (?:나간|나갈)",
    r"(?:댓글|답글|코멘트)[을를]? ?(?:단다|달|남긴|남길|쓴다|쓸)",
    r"발행|공개|게시(?!판)|출시|내놓는다|내놓을|(?<![a-z])(?:github|gh )|(?<![a-z])pr ?[을를]? ?(?:연다|열까|만든|만들)|업로드(?:한|할|하)|publish|deploy",
    # 「올린다」 는 어디에(위에·위 줄로는 자리다) 나 무엇을 이 있을 때만 — 「44KB 로 올린다」 는 값이다
    rf"(?<![위줄칸])에 [^\n,.]{{0,12}}{_UP}|팀(?:으로|에)? ?{_UP}",
    rf"(?:서버|앱|war|(?<![a-z])pr|파일|판|버전|패키지|꾸러미|이미지|태그|커밋|브랜치|가지|첨부) ?[을를만]? (?:(?:다시|바로|새로|먼저|직접|함께|따로|지금) )?{_UP}",
    r"원격|(?<![a-z])(?:origin|remote)(?![a-z])|(?<!web )(?<![a-z])push(?![a-z])|강제 ?푸시|푸시(?:한|할|하|해)",
    rf"(?:머지|병합)(?:한|할|하|해|{_ENDS}|\s*(?:시점|때))|머지 ?큐에|(?<![a-z-])merge(?![a-z-])",
    r"(?<![a-z])(?:main|master|develop)[에을를로]? ?[^\n,.]{0,8}(?:합친|합칠|합쳐|넣는|넣을)",
    rf"(?<!미){_acts('지우', '지운', '지울', '지우기')}|지워|폐기|파기|덮어(?:쓴|쓸|써|쓰)|초기화(?:한|할|하)|되돌릴 수 없",
    r"(?:계정|파일|폴더|디렉터리|기록|로그|데이터|자료|사본|커밋|브랜치|가지|워크트리|이슈|메일|태그|저장소|레포|녹음|휴지통|표|테이블|키|원본)[을를]"
    r" [^\n,.]{0,8}(?:버린|버릴|버리고|없앤|없앨|없애|날린|날릴|비운다|비울|비우|밀어 |치운|치울|정리한|정리할)",
    r"(?<![a-z])(?:rm -|delete|truncate|purge|reset --hard|branch -d)",
    r"결제|구매|구입|송금|입금|과금|유료|(?:돈|비용|요금)[을를]? ?(?:낸다|낼|내고)",
)
_OUT_RE = re.compile("|".join(_OUT_ACTS), re.IGNORECASE | re.MULTILINE)

# 판 밖 등록과 이슈 띄우기의 보기 머리로 쓸 수 있는 꼴 — `[ ]` 는 있어도 없어도 되는 말, `|` 는 그 가운데 하나다. 띄어쓰기와 끝 마침표는
# 안 가린다. 이 밖의 글은 뜻을 짐작하지 않는다(`_want` 가 ""). 막을 말을 늘려 가며 자유 글을 읽으면 「승인 후 띄운다」가 띄움으로 샌다
OPTION_FORMS = {
    "here": ("이 판에서 [이어서|바로] 고친다",),
    "launch": ("[후속 이슈로|새 이슈로] [등록하고|만들고] [이 판 머지 뒤|머지 뒤] [바로] 띄운다",),
    "register": ("[후속 이슈로|새 이슈로] 등록만 [해 둔다|한다|남긴다|하고 띄우지 않는다]", "띄우지 않는다"),
    "drop": ("기록만 [남긴다]", "만들지 않는다", "등록하지 않는다", tracker.STATUS_QUO_PREFIX),
}
# 뜻마다 보기 하나 — 발사문(`issues._SPAWN_RULE`)이 적으라는 넷이다
OPTION_HEADS = {"here": "이 판에서 이어서 고친다", "launch": "후속 이슈로 등록하고 이 판 머지 뒤 바로 띄운다",
                "register": "후속 이슈로 등록만 해 둔다", "drop": "기록만 남긴다"}
_FORM_RES = {want: re.compile("|".join(forms).replace(" ", "").replace("[", "(?:").replace("]", ")?"))
             for want, forms in OPTION_FORMS.items()}


def key_of(kind):
    return f"settle.{kind}"


def kind_of(key):
    """설정 키가 종류의 켬·끔이면 그 종류, 아니면 ""."""
    head, _, kind = key.partition(".")
    return kind if head == "settle" and kind in KINDS else ""


# ---- 정할지 물을지 --------------------------------------------------------------

def _question(row):
    """결정 행이든 만들기 전의 파싱 dict 든 판정이 읽는 다섯 칸으로 맞춘다. 기본값 칸이 없으면 본문에서 읽는다."""
    have = row.keys()
    body = (row["body"] if "body" in have else "") or ""
    options = row["options"] if "options" in have else []
    if isinstance(options, (list, tuple)):
        options = json.dumps(list(options), ensure_ascii=False)
    missing = "default_opt" not in have or "default_note" not in have
    parsed = tracker.parse_decision(body) if missing else {}
    out = {k: row[k] if k in have else parsed.get(k) for k in ("default_opt", "default_note")}
    return {**out, "title": row["title"] or "", "body": body, "options": options}


def _suggested(q):
    import decisions
    sug = decisions.decision_model(q)["suggest"]
    return sug["opt"] if sug and sug["kind"] == "opt" else None


def recommended(row):
    """세션이 권한 보기 번호(1부터). 하나로 정해지지 않으면 None — 여러 물음 묶음도 번호 하나가 없어 None 이다."""
    return _suggested(_question(row))


def label(option):
    """보기 머리 — 첫 「 — 」·「(」 앞."""
    return _LABEL_END_RE.split(option, maxsplit=1)[0]


def _want(option):
    """판 밖 발견이나 이미 생긴 이슈에 그 보기가 바라는 것 — `register`(띄우지 않고 남긴다)·`launch`·`drop`(이슈 없이 둔다)·`here`(원래
    이슈가 고친다). 보기 머리 전체가 `OPTION_FORMS` 의 꼴일 때만 읽고 나머지는 "" 다."""
    head = re.sub(r"\s+", "", label(option)).removesuffix(".")
    return next((want for want, form in _FORM_RES.items() if form.fullmatch(head)), "")


def _names_other(conn, iid, text):
    """글이 짚은 다른 이슈의 번호, 없으면 None — 있는 이슈만 센다."""
    return next((n for n in map(int, re.findall(r"#(\d{1,9})(?!\d)", text)) if n != iid and tracker.get(conn, n)), None)


def _full_title(q):
    """저장된 제목은 첫 「·」 에서 잘린다 — 그 뒤(「화면 정리 · 원격 가지 지우기」)까지 본다."""
    import decisions
    return f"{q['title']}\n{decisions._ask_head(q)}"


def asks_approval(row):
    """승인을 받는 물음인가 — 제목에 승인이 있거나, 보기 머리가 승인하는 말이거나 고칠 것을 적는 말이다."""
    q = _question(row)
    return "승인" in _full_title(q) or any(r.search(label(o)) for o in tracker.decision_options(q)
                                         for r in (_APPROVE_HEAD_RE, _APPROVE_RE, _FIX_RE))


def _goes_out(issue, kind, q, want):
    """남에게 나가거나 되돌리기 어려운 일이 걸린 까닭 한 줄, 아니면 "". `want` 는 권하는 보기가 바라는 것이다(`_want`)."""
    import disposition
    if kind == "outside" and want in ("register", "drop"):       # 남기기만 하는 것은 언제든 되돌린다(설계 4.3)
        return ""
    text = [_full_title(q), *tracker.decision_options(q)]
    if m := _OUT_RE.search("\n".join(text)):
        return f"남에게 나가거나 되돌리기 어려운 일이 물음에 있다 — 「{m[0].strip()}」"
    if kind == "outside":
        text.append(q["body"])          # 이어서 고치려는 발견은 배경까지 본다(위임 처분의 잣대)
    return disposition._check_risk(issue, issue["id"], "\n".join(text), where="이 이슈", writing="물음") or ""


# ---- 사람 답을 기다릴 물음(이슈 #20817) --------------------------------------------

def waits(issue, kind, row):
    """종류를 달고 온 물음이 승인이나 바깥 일이라 기한 뒤 기본값으로 닫히면 안 되나. `why_ask` 의 까닭 글로 가르지 않는다 — 꺼진 종류나
    상한처럼 앞에서 걸린 까닭이 승인 물음을 가린다."""
    q = _question(row)
    if asks_approval(q):
        return True
    opts, rec = tracker.decision_options(q), _suggested(q)
    want = _want(opts[rec - 1]) if rec and kind in ("outside", "launch") else ""
    return bool(_goes_out(issue, kind, q, want))


def drop_default(text):
    """결정 글의 숫자 기본값을 떼어 `issue-ask --wait` 로 올린 꼴로 바꾼다 — 권하는 보기는 끝의 「(권장, <까닭>)」 으로 남는다. 숫자 기본값이
    없으면 그대로, 되읽어 보기나 권하는 번호가 달라지면 None 이다."""
    import decisions
    q = tracker.parse_decision(text)
    n = q["default_opt"]
    if not n:
        return text
    head, note = decisions._cut_default(text)
    marks = tracker._option_marks(head)
    why = re.sub(r"\s+", " ", re.sub(r"^\s*\d+\)?\s*[·,.:—-]*\s*", "", note).replace("(", ", ").replace(")", " ")).strip(" ,")
    rec = recommended(q)
    for tag in ([f" (권장, {why})"] if why else []) + [" (권장)"]:
        out = head
        if len(marks) >= n and not any(decisions._REC_RE.search(o) for o in q["options"]):
            at = marks[n].start() if len(marks) > n else len(head)
            out = f"{head[:at].rstrip()}{tag}{' ' if at < len(head) else ''}{head[at:]}"
        out += " · 기본값(답 없으면): 없음 — 기다린다"
        got = tracker.parse_decision(out)
        bare = [[decisions._REC_RE.sub("", o).strip() for o in x["options"]] for x in (got, q)]
        if not got["default_opt"] and got["title"] == q["title"] and bare[0] == bare[1] and recommended(got) == rec:
            return out
    return None


def default_refusal(text):
    """종류 없이 숫자 기본값을 달고 온 승인 물음의 거절문, 받을 글이면 "". 판 밖 등록은 제목의 승인이 발견의 이름이라 뺀다. 바깥 일은 안 본다 — 종류 없는 물음에서 그 낱말에 걸린 기본값은
    「보류」·「그대로 둔다」 처럼 아무것도 안 하는 쪽이 대부분이었다(이슈 #20817 실측)."""
    import decisions
    q = tracker.parse_decision(text)
    if (not text.startswith(tracker.DECISION_PREFIX) or not decisions.auto_confirmable(q)       # 경계 결정은 이미 사람 답을 기다린다
            or tracker.REGISTER_ASK_RE.search(q["title"]) or not asks_approval(q)):
        return ""
    return decisions.lint_message(["기본값: 승인을 받는 물음은 숫자 기본값을 두지 않는다 — 기한 뒤 사람 없이 승인으로 확정된다. issue-ask 는 --wait 를 달고, "
                                   "issue-log 로 직접 쓰면 「기본값(답 없으면): 없음 — 기다린다」 로 두고 권하는 보기 끝에 「(권장, <이유>)」 를 단다."])


def why_ask(conn, iid, kind, row, sid, *, agents=None, now=None):
    """물어야 할 까닭 한 줄, 정해도 되면 "". 아무것도 쓰지 않는다.

    `row` 는 `title`·`body`·`options` 를 가진 결정 행이나 파싱 dict, `sid` 는 부른 세션의 id8(비면 모르는 세션),
    `agents` 는 지금 산 세션 표다(None 이면 산 세션이 없는 것으로 본다). 차례는 설계 4.1 — 앞에서 걸리면 뒤는 안 본다."""
    import decisions
    import disposition
    if kind not in KINDS:
        return f"모르는 종류다: {kind}"
    if not defaults.get(conn, key_of(kind)):
        return f"「{KINDS[kind]}」 종류는 꺼져 있다"
    makes = kind in ("outside", "launch")
    if makes and not defaults.get(conn, "dispose.on"):      # 정한 뒤의 할 일(`next_step`)이 `issue-dispose` 를 거친다
        return "위임 처분이 꺼져 있어 정해도 이슈를 만들지 못한다(/settings 「위임 처분」)"
    q = _question(row)
    opts = tracker.decision_options(q)
    if tracker.is_approve_opts(opts):
        return "승인 카드는 사람이 정한다"
    if tracker.is_page_opts(opts):
        return ("비밀값" if tracker.is_secret_opts(opts) else "확인자") + " 카드는 사람이 정한다"
    if (q["default_note"] or "").startswith("없음"):
        return "답을 기다리겠다고 올린 물음이다"
    rec = _suggested(q)
    if rec is None:
        return "권하는 보기가 하나로 정해지지 않았다"
    if decisions.is_boundary(q):
        return f"제목에 {'·'.join(decisions.BOUNDARY_WORDS)} 가운데 하나가 있다"
    issue = tracker.get(conn, iid)
    if issue is None:
        return f"이슈 #{iid} 이 없다"
    if kind == "launch" and (n := _names_other(conn, iid, f"{q['title']} {opts[rec - 1]}")):
        return f"이미 있는 이슈 #{n} 을 띄우는 물음이다 — 새로 만들 이슈만 묻지 않고 정한다"
    want = _want(opts[rec - 1]) if makes else ""
    if makes and not want:
        return (f"권하는 보기 「{label(opts[rec - 1])}」 이 정해 둔 꼴이 아니라 뜻을 못 읽는다 — 보기 머리를 "
                + "·".join(f"「{h}」" for h in OPTION_HEADS.values()) + " 가운데 하나로 적으면 묻지 않고 정한다")
    if asks_approval(q):
        return "승인을 받는 물음이다 — 승인은 사람이 한다"
    if kind != "outside" and tracker.REGISTER_ASK_RE.search(_full_title(q)):
        return f"판 밖 등록을 묻는 물음이다 — 종류가 「{KINDS['outside']}」 이어야 한다"
    why = _goes_out(issue, kind, q, want)
    if why:
        return why
    why = disposition._check_caller(conn, iid, (sid or "").strip(), agents)
    if why:
        return why
    return _over_cap(conn, iid, disposition._day(now))


# ---- 승인 카드에 접는 갈림길(설계 4.2) ---------------------------------------------

def approvals(bundle):
    """묶음(`decisions.parse_bundle`)의 승인 물음 → `{물음 차례(0부터): (승인 보기, 고칠 곳 보기)}`, 보기도 0부터다. 고칠 것을 적는 보기
    (`_FIX_RE`)가 있으면 승인하는 말이 무엇이든 승인 물음이다. 이름에 승인이 든 갈림길(「승인 권한」)은 그 보기가 없어 갈린다."""
    out = {}
    for i, s in enumerate(bundle["subs"] if bundle else ()):
        heads = [o["head"] for o in s["opts"]]
        fix = next((k for k, h in enumerate(heads) if _FIX_RE.search(h)), None)
        yes = [k for k, h in enumerate(heads) if _APPROVE_RE.search(h)]
        if fix is not None:
            out[i] = (yes[0] if len(yes) == 1 else next((k for k in range(len(heads)) if k != fix), 0), fix)
    return out


def forks(bundle):
    """승인 묶음의 승인 아닌 물음 → `[(물음 차례, 물음 번호, 권한 보기 번호(1부터))]`. 승인 물음이 없는 묶음이면 [], 권하는 보기가 하나로 안
    정해진 물음은 뺀다."""
    import decisions
    asks = approvals(bundle)
    if not asks:
        return []
    recs = bundle["picks"] or decisions._rec_picks(bundle)
    return [(i, s["n"], recs[i] + 1) for i, s in enumerate(bundle["subs"]) if i not in asks and recs[i] >= 0]


def foldable(conn, row, model):
    """승인 카드에 「세션이 정한 것」으로 접을 물음의 번호들. `model` 은 `decisions.decision_model` 의 것이다(`bundle` 만 본다). 설계 갈림길 종류가
    꺼졌거나 승인 물음이 없는 묶음이면 []. 경계 낱말이 이름에 있거나 위험 낱말이 이름과 보기에 있는 물음은 펴 둔다. `conn` 이 None 이면
    접을 것이 있을 때만 설정을 읽으려고 연다 — 그리는 쪽은 커넥션이 없다."""
    import decisions
    import disposition

    def plain(s):
        text = "\n".join([s["label"], *(f"{o['text']} {o['note']}" for o in s["opts"])])
        return not decisions.is_boundary({"title": s["label"], "body": ""}) and not disposition.RISK_WORDS_RE.search(text)
    got = [n for i, n, _rec in forks(model["bundle"]) if plain(model["bundle"]["subs"][i])]
    return got if got and defaults.get_or_factory(key_of("fork"), conn) else []


def sent_back(bundle, sel):
    """고른 보기들(`sel`, 물음마다 0부터)이 승인 물음 하나라도 「고칠 곳」으로 답했나."""
    return any(sel[i] == fix for i, (_yes, fix) in approvals(bundle).items())


def record_forks(conn, did, iid, row):
    """승인 묶음을 올린 때 — 갈림길마다 물은 기록 한 줄(`asked`). 종류가 꺼져 있어도 적어야 켤지 정할 비율이 쌓인다(설계 4.4)."""
    import decisions
    for _i, n, rec in forks(decisions.parse_bundle(row)):
        record(conn, did, iid, "fork", rec, "asked", q=n)


def _over_cap(conn, iid, day):
    sql = "SELECT COUNT(*) FROM settled WHERE mode='settled' AND q=0 AND kind IN ({}) AND substr(at,1,10)=?".format(
        ",".join(f"'{k}'" for k in KINDS))         # 시킨 말과 다르게 한 것(`said`)은 묻지 않고 정한 것이 아니다
    if conn.execute(sql, (day,)).fetchone()[0] >= DAY_CAP:
        return f"오늘 묻지 않고 정한 것이 관제소 상한 {DAY_CAP}건에 닿았다"
    if conn.execute(sql + " AND issue_id=?", (day, iid)).fetchone()[0] >= ISSUE_CAP:
        return f"오늘 #{iid} 에서 묻지 않고 정한 것이 이슈당 상한 {ISSUE_CAP}건에 닿았다"
    return ""


# ---- 뒤집기 ---------------------------------------------------------------------

class Refused(Exception):
    """뒤집을 수 없다 — `code` 는 HTTP 코드, 글은 사람이 읽을 까닭. 아무것도 안 바꾸고 던진다."""

    def __init__(self, code, why):
        super().__init__(why)
        self.code = code


def replaced(line):
    """세션이 고쳐 남겨 물러난 「시킨 말과 다르게」 줄인가(`said._off`) — `flip_did` 가 사람이 뒤집은 결정이 아니라 그 줄을 이은 새 결정이다.
    `flip_did` 를 사람의 뒤집기로 읽는 곳은 이것부터 본다. `line` 은 `kind`·`mode`·`flip_did` 를 가진 `settled` 줄이다."""
    return line["kind"] == "said" and line["mode"] == "asked" and line["flip_did"] is not None


def replaced_dids(conn):
    """물러난 줄(`replaced`)의 결정 번호들 — 그 줄을 이은 새 결정이 따로 있어, 정한 것을 셀 때 빼야 두 번 안 센다."""
    return {r["did"] for r in conn.execute("SELECT did, kind, mode, flip_did FROM settled WHERE flip_did IS NOT NULL AND q=0") if replaced(r)}


def newest(conn, line):
    """물러난 줄(`replaced`)을 이은 지금 결정의 번호 — 여러 번 고쳐 남겼으면 끝까지 따라간다. 안 물러났으면 그 줄의 결정이다."""
    did, seen = line["did"], set()
    while line is not None and replaced(line) and did not in seen:
        seen.add(did)
        did = line["flip_did"]
        line = conn.execute("SELECT * FROM settled WHERE did=? AND q=0", (did,)).fetchone()
    return did


def flip(conn, did, *, opt=0, text="", q=0):
    """정한 것을 사람이 뒤집는다 — 보기 번호 `opt` 나 글 `text`, `q` 는 승인 묶음 속 물음 번호. 못 하면 `Refused`.

    `{"state", "text", "href", "did"}` — 상태는 `session`(산 세션에 전했다)·`round`(다음 회차)·`followup`(후속 이슈)·`issue`(이미 생긴
    이슈를 바꿨다)·`wait`(까닭이 있어 안 뜬다)·`failed`(다시 누르면 다시 전한다), `did` 는 새 결정(못 만들었으면 None)이다."""
    import settleflip
    return settleflip.flip(conn, did, opt=opt, text=text, q=q)


def next_step(kind, title, option, addr, bin_):
    """정한 뒤 세션이 할 일 한 줄(「정했다」 답의 둘째 줄), 없으면 "". `outside`·`launch` 만 있다 — 정한 이슈는 세션이 만들고, 판 밖 등록은
    처리 줄이 없으면 닫기가 막힌다(`tracker.unregistered_register_answers`). `bin_` 은 관제소 명령의 디렉터리다."""
    if kind not in ("outside", "launch"):
        return ""
    iid, want = addr.partition(".")[0], _want(option)
    if want in ("register", "launch"):
        name = shlex.quote(re.sub(r"^\s*\[판\s*밖\s*등록\]\s*", "", title) or title)
        return (f'다음: {bin_}/issue-dispose {iid} 등록만 {name} --size <S|M|L> --body-file <본문.md> --why "<근거>" --settled {addr}'
                + (" — 저녁 알림에 실린 다음 날 아침에 뜬다" if want == "launch" else ""))
    if not tracker.REGISTER_ASK_RE.search(title):
        return ""
    done = {"here": "이 판: <커밋>", "drop": "안 함: 기록만 — <근거>"}.get(want)
    lead = "고친 뒤 " if want == "here" else ""
    return f'다음: {lead}{bin_}/issue-log {iid} "{tracker.REGISTER_DONE_TAG} {addr} → {done}"' if done else ""


# ---- 기록 ----------------------------------------------------------------------

def record(conn, did, iid, kind, rec, mode, *, q=0, now=None):
    """종류가 달린 물음 하나 — `mode` 는 `settled`(묻지 않고 정했다)나 `asked`(물었다). 커밋한다."""
    with conn:
        put(conn, did, iid, kind, rec, mode, q=q, now=now)


def put(conn, did, iid, kind, rec, mode, *, q=0, now=None):
    """`record` 의 쓰기만 — 커밋은 부른 쪽 몫이다(다른 표와 함께 남기는 `said._off` 가 쓴다)."""
    conn.execute("INSERT OR REPLACE INTO settled(did, q, issue_id, kind, rec, mode, at) VALUES(?, ?, ?, ?, ?, ?, ?)",
                 (did, q, iid, kind, rec, mode, now or tracker._now()))


def note_answer(conn, did, picks, *, folded=(), back=False, now=None):
    """사람의 답을 적는다 — `picks` 는 `{물음 번호: 보기 번호(0=글)}`. 줄이 있는 물음만 채운다. `folded` 의 물음(승인 카드에
    접혔던 갈림길)은 답하는 것이 곧 본 것이라 `settled` 로 바꾸고 빈 `seen_at` 을 채운다(설계 7). `back` 은 「고칠 곳」으로 돌려보낸
    답이다(`sent_back`) — 접힌 갈림길을 그대로 둔 것은 동의가 아니라서 `pick=0` 으로 적어 어느 비율에도 저녁 한 장에도 안 들고, 사람이 바꾼 것만
    뒤집힘으로 남는다. 커밋한다."""
    with conn:
        for q, pick in picks.items():
            conn.execute("UPDATE settled SET pick=CASE WHEN ? AND rec=? THEN 0 ELSE ? END WHERE did=? AND q=?",
                         (back and q in folded, pick, pick, did, q))
            if q in folded:
                conn.execute("UPDATE settled SET mode='settled', seen_at=CASE WHEN seen_at='' THEN ? ELSE seen_at END"
                             " WHERE did=? AND q=?", (now or tracker._now(), did, q))


def mark_seen(conn, dids, now=None):
    """사람이 본 시각 — 처음 본 때만 남긴다. 커밋한다."""
    at = now or tracker._now()
    with conn:
        conn.executemany("UPDATE settled SET seen_at=? WHERE did=? AND seen_at=''", [(at, d) for d in dids])


def rates_all(conn, now=None):
    """종류마다 최근 30일의 두 비율 — `{종류: {"asked": (권한 대로, 답 온 수), "flipped": (뒤집힘, 본 것)}}`. 한 문장으로 읽는다."""
    import disposition
    since = (datetime.date.fromisoformat(disposition._day(now)) - datetime.timedelta(days=RATE_DAYS)).isoformat()
    got = {r["kind"]: r for r in conn.execute(
        "SELECT kind, IFNULL(SUM(mode='asked' AND pick=rec),0) agreed, COUNT(CASE WHEN mode='asked' THEN pick END) answered,"
        " IFNULL(SUM(mode='settled' AND seen_at<>'' AND pick<>rec),0) flipped, IFNULL(SUM(mode='settled' AND seen_at<>''),0) seen"
        f" FROM settled WHERE {_COUNTED} AND at>=? GROUP BY kind", (since,))}
    return {k: {"asked": (got[k]["agreed"], got[k]["answered"]), "flipped": (got[k]["flipped"], got[k]["seen"])} if k in got
            else {"asked": (0, 0), "flipped": (0, 0)} for k in KINDS}


def rates(conn, kind, now=None):
    """한 종류의 두 비율(`rates_all`)."""
    return rates_all(conn, now)[kind]


# ---- 브레이크 ------------------------------------------------------------------

def turned_on(conn, kind):
    """그 종류를 마지막으로 켠 시각. 한 번도 바꾼 적이 없으면 ""(처음부터 센다)."""
    return tracker.setting_get(conn, ON_AT + kind)


def stamp_on(conn, kind, was):
    """설정을 쓰는 길(`defaults.put`·`follow_team`)이 쓴 뒤 부른다 — 꺼져 있던 것(`was`)이 켜졌으면 켠 시각을 적고 브레이크의
    까닭을 지운다. 이미 켜진 것을 다시 저장한 것은 켠 것이 아니다. 커밋은 부른 쪽 몫이다."""
    if was or not defaults.get(conn, key_of(kind)):
        return
    now = tracker._now()
    conn.execute(tracker._SETTING_PUT, (ON_AT + kind, now, now))
    conn.execute("DELETE FROM setting WHERE key=?", (OFF_WHY + kind,))


def off_whys(conn):
    """브레이크가 꺼 둔 종류마다 끈 때와 까닭 — `{종류: {"at", "text"}}`. 안 껐거나 다시 켰거나 못 읽는 값인 종류는 없다. 한 문장으로 읽는다."""
    keys = {OFF_WHY + k: k for k in KINDS}
    vals = {keys[r["key"]]: r["value"] for r in conn.execute(
        f"SELECT key, value FROM setting WHERE key IN ({','.join('?' * len(keys))})", list(keys))}
    out = {}
    for kind in KINDS:
        try:
            got = json.loads(vals.get(kind) or "{}")
            if got.get("text"):
                out[kind] = {"at": str(got.get("at") or ""), "text": str(got["text"])}
        except (ValueError, AttributeError, TypeError):
            pass
    return out


def off_why(conn, kind):
    """한 종류의 끈 때와 까닭(`off_whys`), 없으면 None."""
    return off_whys(conn).get(kind)


def off_counts(text):
    """`brake` 가 적는 까닭 글 → `(본 것, 뒤집힌 것, 다시 묻는 비율)`, 그 꼴이 아니면 None. 글과 읽는 꼴을 함께 고친다."""
    m = _OFF_TEXT_RE.search(text)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


_OFF_TEXT_RE = re.compile(r"본 (\d+)건 가운데 (\d+)건.*?(\d+)%")          # 아래 `brake` 의 글을 `off_counts` 가 읽는다


def brake(conn, kind, now=None):
    """뒤집은 뒤에 부른다 — 켠 뒤에 정한 것 가운데 사람이 본 최근 20건에서 뒤집힌 비율이 「다시 묻는 비율」을 넘으면 그 종류를
    끄고 까닭 한 줄을 돌려준다. 안 끄면 "". 안 본 것은 세지 않는다 — 넣으면 화면을 안 여는 날마다 비율이 낮아진다.
    접힌 갈림길(`q>0`)은 올린 때(`at`)가 아니라 답한 때(`seen_at`)가 정한 때다."""
    if not defaults.get(conn, key_of(kind)):
        return ""
    when = "CASE WHEN q>0 THEN seen_at ELSE at END"
    rows = conn.execute(f"SELECT rec, pick FROM settled WHERE kind=? AND {_COUNTED} AND mode='settled' AND seen_at<>''"
                        f" AND {when}>=? ORDER BY {when} DESC, did DESC, q DESC LIMIT ?",
                        (kind, turned_on(conn, kind), BRAKE_LAST)).fetchall()
    flipped = sum(1 for r in rows if r["pick"] is not None and r["pick"] != r["rec"])
    pct = int(defaults.get(conn, "settle.brake_pct"))
    if len(rows) <= BRAKE_MIN or flipped * 100 <= pct * len(rows):
        return ""
    text = f"「{KINDS[kind]}」 종류를 껐다 — 본 {len(rows)}건 가운데 {flipped}건이 뒤집혔다(다시 묻는 비율 {pct}%)"
    defaults.put(conn, key_of(kind), "0")
    tracker.setting_set(conn, OFF_WHY + kind,
                        json.dumps({"at": now or tracker._now(), "text": text}, ensure_ascii=False))
    return text


# ---- 번호 바꿈 ------------------------------------------------------------------

def move(conn, old, new, did_map):
    """팀으로 올라간 이슈의 줄을 새 번호로 옮긴다(`did_map` 은 옛 결정 번호 → 새 번호). 만든 이슈(`made_issue`) 자신이 올라간
    줄도 따라 고친다. 여러 번 불러도 같고, 새 번호를 아직 모르는 줄은 다음 부름이 옮긴다. 커밋한다."""
    with conn:
        for r in conn.execute("SELECT did, q FROM settled WHERE issue_id=?", (old,)).fetchall():
            if r["did"] in did_map:
                conn.execute("UPDATE OR REPLACE settled SET did=?, issue_id=? WHERE did=? AND q=?",
                             (did_map[r["did"]], new, r["did"], r["q"]))
        conn.executemany("UPDATE settled SET flip_did=? WHERE flip_did=?", [(n, o) for o, n in did_map.items()])
        conn.execute("UPDATE settled SET made_issue=? WHERE made_issue=?", (new, old))


def carry(conn, did, to_did, kid):
    """열린 결정 `did` 가 후속 이슈 `kid` 의 `to_did` 로 이월됐다 — 줄이 카드를 따라가 뒤의 답이 그 줄에 적힌다. 커밋한다."""
    with conn:
        conn.execute("UPDATE OR REPLACE settled SET did=?, issue_id=? WHERE did=?", (to_did, kid, did))
