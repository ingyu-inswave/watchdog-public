"""폰·데스크톱에 가는 알림의 꼴 하나(이슈 #20415 판 3) — 순수 함수 모듈.

표준 꼴::

    제목  <갈래 머리 말> · <무엇이·어디서(about, 40자)>
    본문  <한 줄 요지(gist, 60자)>
          → <갈 곳 이름>

`notify.emit_detail` 이 note 를 지을 때 `notify.shape_note` 로 한 번 부른다. 원장 행의 제목·본문은 호출부가 준 그대로고
손질은 발송 note 에만 닿는다. 코어 파일이라 플러그인을 import 하지 않는다(`tests/test_layer_boundary.py`) — 갈래 머리 말
(`notify.LANE_HEAD`)은 `heads` 인자나 지연 import 로 받는다(`notify` 가 이 모듈을 import 해 순환을 피한다).

**여러 줄 예외**(이슈 #20795): `gist` 를 줄 묶음(tuple·list)으로 주면 다섯 줄까지 줄마다 60자로 세운다. 쓰는 곳은 아침의 「내가 풀 이슈」 하나다
(사람이 이슈마다 한 줄인 글을 결정 20795.3 으로 골랐다). 글로 주면 늘 한 줄이다.

**제 꼴**(이슈 #20836): `OWN_SHAPE` 의 종류는 원장의 제목과 본문이 곧 꼴이다. 폰 제목은 한 줄이라 머리 말을 앞에 두면 읽을 것이 잘린다.
"""
import re
import unicodedata
import urllib.parse

HEAD_SEP = " · "
ABOUT_MAX = 40
GIST_MAX = 60
GIST_LINES_MAX = 5          # 요지를 줄 묶음으로 준 알림의 줄 수
GIST_JOIN_MAX = 12          # 제목 남은 말이 이 길이 이하이고 본문 첫 줄이 있으면 「남은 말 — 본문 첫 줄」
OWN_SHAPE = ("said_off",)   # 호출부가 지은 제목과 본문 두 줄을 그대로 쓰는 종류
TODO_HEAD = "할 일 · "
ARROW = "→ "

# 갈 곳 이름 — (경로 머리 정규식, 이름), 앞에서부터 처음 맞는 것. 그 밖은 `OTHER_PLACE`.
PLACES = (
    (r"^/decisions(?:/|$)", "결정 카드"),
    (r"^/perm(?:/|$)", "권한 요청"),
    (r"^/merge(?:/|$)", "머지 요청"),
    (r"^/infra/check(?:/|$)", "점검"),
    (r"^/infra(?:/|$)", "인프라"),
    (r"^/batch(?:/|$)", "배치"),
    (r"^/issues/\d+/report(?:/|$)", "리포트"),
    (r"^/issues/\d+/talk(?:/|$)", "대화"),
    (r"^/talk(?:/|$)", "대화"),            # 일반 대화(이슈 #20544) — 이슈 아닌 대화 화면
    (r"^/issues/\d+(?:/|$)", "이슈"),
    (r"^/issues/stuck(?:/|$)", "막힌 이슈"),
    (r"^/issues(?:/|$)", "이슈 목록"),     # 위 `/issues/<N>…` 줄들 뒤 — 처음 맞는 것이 이긴다
    (r"^/notifications(?:/|$)", "알림함"),
    (r"^/retention(?:/|$)", "보존"),
    (r"^/todos(?:/|$)", "할 일"),
    (r"^/meetings(?:/|$)", "회의록"),
    (r"^/photos(?:/|$)", "사진 메모"),
    (r"^/webpush(?:/|$)", "웹 푸시"),
    (r"^/assist/meet(?:/|$)", "지난번 이야기"),
    (r"^/team(?:/|$)", "팀 연결"),
    (r"^/settings(?:/|$)", "설정"),
    (r"^/update(?:/|$)", "업데이트"),
)
OTHER_PLACE = "관제소"
LINK_PLACE = "링크"

# 내부 id — 낱말로 선 소문자 16진 8자리이고 a~f 글자가 하나 이상(숫자만 8자리는 날짜 `20261215` 같은 사람 글이라 남긴다)
_HEX8 = re.compile(r"(?<![0-9A-Za-z])(?=[0-9]{0,7}[a-f])[0-9a-f]{8}(?![0-9A-Za-z])")
_SLOT = re.compile(r"\bn\d{3,}\b")
_ISSUE_REF = re.compile(r"(?<![0-9A-Za-z_&])#(\d+)")
# 바로 앞 낱말이 이것이면 `#N` 은 이슈가 아니다(리포트·머지 요청·큐 번호) — `issue_ref` 가 건너뛴다.
# 「결정」은 넣지 않는다 — 결정 번호 `#20007.3` 의 앞 수가 이슈 번호다.
NOT_ISSUE_HEADS = ("리포트", "요청", "큐", "PR")
_SPACES = re.compile(r"[ \t]{2,}")
# id 를 지운 자리 표지 — 지운 뒤 괄호 안에 이 표지와 앞 이름표 낱말 하나만 남으면 괄호째 걷는다(「세션(잡 41e2043d)이」 → 「세션이」)
_GONE = "\x00"
_EMPTY_PAREN = re.compile(r"[ \t]*\([ \t]*(?:[^\s()\x00]+[ \t]*)?\x00[ \t]*\)")
_EDGE = " \t:·—,;/-"
_MIN_TITLE_PREFIX = 2


def issue_ref(t):
    """제목 안 첫 이슈 `#N` 의 match, 없으면 None — 앞 낱말이 `NOT_ISSUE_HEADS` 인 번호(「리포트 #2000480」)는 건너뛴다."""
    t = str(t or "")
    for m in _ISSUE_REF.finditer(t):
        if not t[:m.start()].rstrip().endswith(NOT_ISSUE_HEADS):
            return m
    return None


def one_line(s):
    """여러 줄 글을 한 줄로 — 빈 줄을 빼고 ` · ` 로 잇는다(본문 첫 줄이 요지라 둘째 줄부터가 갈 곳 줄 앞에 끼지 않게)."""
    return HEAD_SEP.join(x.strip() for x in str(s or "").splitlines() if x.strip())


def strip_lead(s):
    """맨 앞의 기호(`S*`)·서식(`Cf`)·결합(`Mn`)·공백(`Zs`) 글자를 뗀다(고정 글자 목록 없음)."""
    s = str(s or "")
    i = 0
    while i < len(s):
        cat = unicodedata.category(s[i])
        if not (cat.startswith("S") or cat in ("Cf", "Mn", "Zs")):
            break
        i += 1
    return s[i:]


def _trim(s):
    return _SPACES.sub(" ", str(s or "")).strip(_EDGE + "\n")


def scrub(s):
    """내부 id 지우기 — 낱말로 선 8자리 소문자 16진과 표지 꼴(`n12345`)을 지우고 겹 공백·앞뒤 구두점을 다듬는다.

    지운 뒤 괄호 안에 id 앞 이름표 낱말만 남으면(「(잡 41e2043d)」·「(41e2043d)」) 괄호째 걷는다.
    괄호 안에 다른 사람 글이 함께 있으면 괄호는 두고 id 만 지운다."""
    s = str(s or "").replace(_GONE, "")
    s = _SLOT.sub(_GONE, _HEX8.sub(_GONE, s))
    s = _EMPTY_PAREN.sub("", s).replace(_GONE, "")
    return _trim(s)


def cut(s, n):
    """`n` 자를 넘으면 앞 `n` 자 + `…`."""
    s = str(s or "")
    return s if len(s) <= n else s[:n] + "…"


def place_of(url, base=""):
    """주소 → 갈 곳 이름. 관제소 주소(`base` 의 호스트, 비면 `config.OPS_SVC_BASE`)나 상대 경로는 `PLACES` 로, 다른 호스트는 `링크`."""
    url = str(url or "").strip()
    if not url:
        return OTHER_PLACE
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return OTHER_PLACE
    if u.netloc:
        if not base:
            try:
                import config
                base = config.OPS_SVC_BASE
            except Exception:  # noqa: BLE001 — 설정을 못 읽어도 갈 곳은 나와야 한다
                base = ""
        host = urllib.parse.urlsplit(str(base or "")).hostname or ""
        if not host or (u.hostname or "") != host:
            return LINK_PLACE
    for pat, name in PLACES:
        if re.match(pat, u.path or ""):
            return name
    return OTHER_PLACE


def _drop_issue_title(rest, issue_title):
    """`#N` 뒤 글 앞에서 이슈 제목(잘렸을 수도 있어 앞부분)을 뗀다."""
    rest = rest.lstrip(_EDGE + " ")
    it = (issue_title or "").strip()
    if it and rest.startswith(it):
        return rest[len(it):]
    # 앞부분만 맞으면 잘린 이슈 제목일 때만 뗀다 — 뒤가 끝·「…」·구두점(`:`·`—`·`·` 등)이어야 한다.
    # 낱말 가운데서 끊으면 「시안 고르기」 이슈의 「시안이 나왔다」가 「이 나왔다」가 된다.
    for k in range(len(it) - 1, _MIN_TITLE_PREFIX - 1, -1):
        if rest.startswith(it[:k]):
            tail = rest[k:].lstrip(" ")
            if not tail or tail[0] == "…" or tail[0] in _EDGE.strip():
                return tail.lstrip("…")
    return rest


def _remainder(t, issue_id_in_title, issue_title, about):
    """제목에서 about 에 쓴 부분을 뗀 나머지(`rem`)."""
    if issue_id_in_title:
        m = issue_ref(t)
        before, rest = t[:m.start()], t[m.end():]
        return _trim(before + " " + _drop_issue_title(rest, issue_title))
    it = (issue_title or "").strip()
    if it and it in t:
        return _trim(t.replace(it, " ", 1))
    if about and about in t:
        return _trim(t.replace(about, " ", 1))
    return _trim(t)         # 이슈 번호는 칸으로만 왔다 — 제목 글은 통째로 요지 몫


def shape(lane, kind, title, body, url, *, about="", gist="", issue_id=None, issue_title="", heads=None, base=""):
    """표준 꼴의 `(제목, 본문)` — 머리 말은 `heads[lane]`(기본 `notify.LANE_HEAD`). 규칙은 이 모듈 머리말과 계획 「꼴 규칙」."""
    if kind in OWN_SHAPE:
        return one_line(title), "\n".join([cut(x.strip(), GIST_MAX) for x in str(body or "").splitlines() if x.strip()][:2])
    if heads is None:
        import notify
        heads = notify.LANE_HEAD
    t = strip_lead(title).strip()
    if t.startswith(TODO_HEAD):
        t = t[len(TODO_HEAD):].strip()
    m = issue_ref(t)
    in_title = bool(m)
    iid = int(issue_id) if issue_id else (int(m.group(1)) if m else 0)
    issue_title = str(issue_title or "").strip()

    if about:      # 호출부가 준 칸은 지우지 않는다 — 명령(`claude attach <id>`)처럼 id 가 사람 할 일일 수 있다
        a = str(about).strip()
    elif iid:
        a = f"#{iid} {issue_title}".strip()
        in_title = in_title and int(m.group(1)) == iid
    else:
        a = scrub(t)
    a = cut(a or scrub(t) or t or place_of(url, base), ABOUT_MAX)       # 제목이 비거나 기호뿐이면 갈 곳 이름이 대상이다

    if gist and isinstance(gist, (list, tuple)):    # 줄 묶음을 준 호출부만 여러 줄이다(머리말 「여러 줄 예외」)
        g = "\n".join([x for x in (cut(one_line(s), GIST_MAX) for s in gist) if x][:GIST_LINES_MAX])
    elif gist:
        g = cut(one_line(gist), GIST_MAX)   # 호출부 요지가 여러 줄이면 한 줄로 — 본문은 「요지 한 줄 + 갈 곳 줄」 두 줄이다
    else:
        first = str(body or "").strip().split("\n", 1)[0]
        b1 = "" if first.strip() == t or first.strip() == str(title or "").strip() else scrub(first)
        if about or iid:
            rem = scrub(_remainder(t, in_title and bool(iid), issue_title, a if about else ""))
        else:
            rem = ""            # 제목 전체가 about 이라 남은 말이 없다
        if rem and b1:
            g = f"{rem} — {b1}" if len(rem) <= GIST_JOIN_MAX else rem
        else:
            g = rem or b1
        g = cut(g, GIST_MAX)

    place = place_of(url, base)
    line = ARROW + place
    return f"{heads[lane]}{HEAD_SEP}{a}", (f"{g}\n{line}" if g else line)
