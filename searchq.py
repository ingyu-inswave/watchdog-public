"""searchq — 통합검색 접두 문법(이슈 #346).

한 곳에서만 판다. 화면(탭 알약)과 조각(갈래 실행)이 같은 결과를 봐야 하기
때문이다 — 두 벌로 두면 탭이 고른 갈래와 실제로 돈 갈래가 어긋난다.
"""
import collections
import functools
import re
import unicodedata

# `anno`: `@` 뒤가 대문자로 시작하는 Java 이름 꼴(애너테이션일 수 있다, 이슈 #1435 D5). 화면 이름 접두(`SX`)는 그대로 두고
# 코드 본문 갈래만 `@` 를 붙여 더 돈다 — 대문자로 시작하는 화면 ID 도 많아(실측 152개, `ProcessId`·`APP_NAME`) 옮기면 그 검색이 끊긴다.
Query = collections.namedtuple("Query", "text kinds exact path line raw anno", defaults=(False,))

# 접두 → (종류 글자, 경로 전용인가)
_PREFIX = {
    "#": ("TMFD", False),
    "@": ("SX", False),
    "?": ("console", False),
    "~": ("talk", False),      # 지난 대화(이슈 #619) — 위 넷과 안 겹친다
    "/": (None, True),
    ">": ("act", False),       # 관제소 동작·화면(이슈 #1409, UX 결정 29)
}
# 탭 슬러그 → 종류. `all` 은 전체.
KIND_TABS = {
    "all": None, "file": None, "type": "T", "symbol": "MFD",
    "screen": "SX", "text": None, "console": "console", "talk": "talk", "act": "act",
}
# 종류 글자가 아니라 **갈래 이름 그대로**인 값들. 실행부(`search.NAME_KINDS`)가
# 이름 갈래를 추릴 때 여기 있는 것을 빼야 한다 — 이름 갈래 판정이
# `set(kinds) & set(only)` 라는 **글자 단위** 교집합이라, 이름이 종류 글자와 한
# 글자라도 겹치면 엉뚱한 탭이 켜지기 때문이다. 지금은 종류 글자가 대문자고
# 이름이 소문자라 겹치지 않지만(`set("talk") & set("TMFD")` = 공집합, 실측),
# **그건 우연이지 설계가 아니다** — 소문자 종류 글자가 하나 생기는 날 조용히
# 깨진다. 새 이름 갈래를 만들면 여기 등재해라.
NAMED_KINDS = ("console", "talk", "act")
# 질의를 정규식으로 컴파일하지 않는다 — 이 패턴은 고정이고 입력만 갈아 끼운다.
# 줄 꼬리는 `이름:줄` 과 `이름#L줄`(이슈 #1409, UX 결정 51) 둘이다.
_LINE = re.compile(r"^(.*[^:])(?::|#L)(\d{1,7})$")
# `@` 뒤가 대문자로 시작하는 Java 이름(점으로 이은 꼴까지)이면 애너테이션일 수 있다(이슈 #1435 D5). 판정은 **통째로** —
# `@Scheduled(fixed` 는 화면 이름 접두만이다. 글자는 ASCII 로 묶는다 — 창의 접두 칩(`web/search.js` `prefix()`)에 같은 판정의
# 사본이 있고 JS 의 `\w` 는 ASCII 라, 여기서 `\w`(유니코드)를 쓰면 두 판정이 갈린다. 고치면 둘을 같이 고쳐라.
_ANNOTATION = re.compile(r"[A-Z][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")


def parse(raw):
    s = (raw or "").strip()
    if not s:
        return Query("", None, False, False, None, raw or "")
    if s[0] == '"' and s.endswith('"') and len(s) >= 2:
        return Query(s[1:-1], None, True, False, None, raw)
    kinds, path = None, False
    if s[0] in _PREFIX:
        kinds, path = _PREFIX[s[0]]
        s = s[1:].strip()
    line = None
    m = _LINE.match(s)
    if m:
        s, line = m.group(1), int(m.group(2))
    if kinds == _PREFIX["@"][0] and _ANNOTATION.fullmatch(s):
        # 판정은 줄 꼬리를 뗀 뒤라 `@Scheduled:12` 도 애너테이션 꼴이다.
        return Query(s, kinds, False, path, line, raw, True)
    return Query(s, kinds, False, path, line, raw)


# ── 검색 정규화(판 B Task 6: ai_sessions 에서 올렸다 — 핵심 search 와 mangru 가 같이 쓴다) ──

@functools.lru_cache(maxsize=8192)
def _normalize_search(q):
    q = unicodedata.normalize("NFKC", q.lower())
    q = re.sub(r"[_./\\-]+", " ", q)
    # \w 는 유니코드 글자·숫자·_ — _ 는 윗줄에서 이미 공백이 됐다
    q = re.sub(r"[^\w]+", " ", q)
    return re.sub(r"\s+", " ", q).strip()


def normalize_search(q):
    """엔진 normalizeSearchText 와 동치 — 소문자·NFKC·구분자→공백.

    순수 함수라 입력 문자열로 메모한다. 옛 관제소 검색(이슈 #1382 에서 본문 색인으로
    옮기며 지운 이슈·로그 전수 훑기)은 질의마다 이슈 본문 498KB + 로그 304KB 를
    통째로 정규화했는데, 그 값이 매번 같았다 — 2026-09-05 배포본 실측 `/search/hits?tab=all` 255ms(예산 §6-1 200ms
    초과) 가 캐시로 93ms(같은 질의)·133ms(다른 질의)가 됐다. 키는 정규화 **전**
    원문이라 값이 바뀌면 키도 바뀐다(무효화가 필요 없다). 상한을 넘으면 옛 동작
    으로 되돌아갈 뿐이다 — 2026-09-05 코퍼스는 3,100 항목."""
    return _normalize_search(str(q or ""))


def parse_search_terms(q):
    n = normalize_search(q)
    if not n:
        return []
    out = []
    for t in n.split(" "):
        if t and t not in out:
            out.append(t)
    return out[:12]


# ── 관제소 쪽 정규화(이슈 #1381, 설계 v2 0단계 ⑤⑥) ──────────────────────────
#
# 위의 세 이름(`_normalize_search`·`normalize_search`·`parse_search_terms`)은 mangru 가
# import 하고 색인 쪽 TypeScript 와 같은 규칙이라 **그대로 둔다**. 관제소 통합검색만
# 아래 두 함수로 옮긴다 — 질의와 말뭉치 필드 **양쪽**에 같은 함수를 써야 한다
# (`search.score` 가 필드도 정규화하므로 질의에만 걸면 `issue_log` 가 0건이 된다).
#
# 다른 점 둘:
#   ⑤ 호환 자모(U+3131~318E)는 NFKC 를 건너뛴다. NFKC 는 `ㅇㄷㅍ` 를 첫소리 결합 자모
#      (U+110B…)로 바꿔 원문과 영영 맞지 않게 만든다.
#   ⑥ `-` `.` `_` `/` 는 낱말을 쪼개지 않는다. `issue_log`·`kit-roundtrip.mp4` 가 한
#      덩어리로 남아 그대로 부분문자열로 맞는다. 구분자로만 된 덩어리(`_`, `__`, `-`)는
#      버린다 — 남기면 밑줄이 든 모든 행이 걸린다(`%` 와 같은 사고).

_COMPAT_JAMO = re.compile(r"[\u3131-\u318e]")
_COMPAT_JAMO_OUT = re.compile(r"[^\u3131-\u318e]+")
_NOT_ID_CHAR = re.compile(r"[^\w\-./]+")
_ONLY_SEP = re.compile(r"^[\-._/]+$")


def _nfkc_keep_jamo(s):
    """NFKC 를 호환 자모 밖 토막에만 건다."""
    if not _COMPAT_JAMO.search(s):
        return unicodedata.normalize("NFKC", s)
    return _COMPAT_JAMO_OUT.sub(lambda m: unicodedata.normalize("NFKC", m.group()), s)


def nfkc_keep_jamo(s):
    """`_nfkc_keep_jamo` 의 공개 이름 — 본문 색인(이슈 #1382)의 쓰는 쪽(색인기의 `clean_text`)과 읽는 쪽
    (`textindex.parse_chunks`)이 같은 정규화를 쓴다. 대소문자는 그대로 둔다(색인의 토크나이저가 접는다)."""
    return _nfkc_keep_jamo(str(s or ""))


def normalize_console(q):
    """관제소 통합검색의 정규화 — 소문자 → NFKC(호환 자모 제외) → `\\w`·`-._/` 밖 글자는
    공백 → 구분자로만 된 덩어리는 버린다. 질의 항과 말뭉치 필드에 같이 쓴다.

    메모하지 않는다 — 말뭉치 쪽은 `search` 의 미리 정규화한 말뭉치가 한 번만 부르고,
    질의 쪽은 짧다(옛 LRU 가 말뭉치보다 작아 적중률 0% 였던 자리를 되풀이하지 않는다)."""
    s = str(q or "").lower()
    if not s:
        return ""
    s = _nfkc_keep_jamo(s)
    s = _NOT_ID_CHAR.sub(" ", s)
    return " ".join(t for t in s.split() if not _ONLY_SEP.match(t))


def console_terms(q):
    """질의 → 항 목록(중복 제거, 12개 상한 — `parse_search_terms` 와 같은 꼴)."""
    out = []
    for t in normalize_console(q).split(" "):
        if t and t not in out:
            out.append(t)
    return out[:12]


# ── 문장 꼴 질의(이슈 #1720) ─────────────────────────────────────────────────
#
# 사람은 화면에서 본 문장을 마침표·따옴표째 붙여 넣는다(「"주변기기 공유가 꺼져 있다."」). 코드 본문은 rg 글자 그대로라
# 끝 `.` 하나로 0줄이 된다 — 코드 갈래가 0줄일 때만 떼고 다시 찾는다(`search.code_retry`). 같은 다듬기로 「구」
# (질의 전체가 글자 그대로 든 행 — 창의 전체 탭이 맨 위로 올린다)를 잰다.
_TAIL_PUNCT = ".,!?。\"'”’"
_HEAD_QUOTE = "\"'“‘"


def strip_punct(q):
    """끝의 문장부호·따옴표와 앞의 따옴표를 뗀 질의(앞뒤 공백도). 뗄 것이 없으면 다듬은 원문 그대로다."""
    s = str(q or "").strip()
    while True:
        t = s.rstrip(_TAIL_PUNCT).rstrip().lstrip(_HEAD_QUOTE).lstrip()
        if t == s:
            return s
        s = t


def phrase(q):
    """질의 → 「구」 비교 꼴(문장부호를 떼고, 안 공백은 하나로, 소문자) — 낱말이 둘 이상일 때만, 아니면 None.
    한 낱말 질의는 지금 순위를 그대로 둔다(이슈 #1720 합의)."""
    s = " ".join(strip_punct(q).split()).lower()
    return s if " " in s else None


def has_phrase(text, ph):
    """`text` 에 구 `ph`(`phrase` 의 값)가 글자 그대로 드나 — 공백 덩어리는 하나로 보고 대소문자는 가리지 않는다."""
    return bool(ph) and ph in " ".join(str(text or "").split()).lower()
