"""없앤 상태별 목록(`/issues?view=list`)의 옛 주소를 새 자리로 옮기는 순수 표(이슈 #20619 작업 7, `absorb-decisions.md` 6절).

`GET /issues` 의 302 와 `issues.safe_back` 이 같은 함수 `new_loc` 을 쓴다 — 돌아올 주소가 두 번 튀지 않게.
표는 앞에서부터 처음 맞는 줄 하나이고, 빈 값은 없는 것으로 본다."""
import urllib.parse

import scope

DELEGATE = "/delegate"
WRITE_GONE = "이 단추가 있던 화면은 없어졌다. 아무것도 바꾸지 않았다"   # 걷은 쓰기 주소의 410 과 순서 저장의 400
WRITE_PATHS = ("/issues/merge-launch", "/issues/owner-propose-launch")  # 여기에 `/issues/<N>/verdict` 가 더해 셋
STATES = ("open", "doing", "resv", "hold", "pend", "done")      # 만든 순 칩의 값(`tracker.MADE_STATES`)에서 보관(`arch`)만 뺀 것
HUMAN_TAGS = ("위임대기", "정리자:사람", "정리자:제안")           # 폰 알림과 할 일이 쓰던 거르기 — 이제 맡길 거리다
# 늘 이어 싣는 것 — 앞 넷은 거르기와 보기, `added` 는 담기 뒤 토스트, 나머지는 칸·껍데기·조수 창·넘긴 요청의 표지다
MARKS = ("chrome", "secwin", "desk", "stage", "stagehist", "stagemenu", "wdslot", "wdstage", "wdiw", "fwd")
CARRY = ("q", "asked", "repo", "added") + MARKS
KNOWN = frozenset(CARRY) | {"t", "nx", "pc", "pick"}                        # 작업 목록이 스스로 읽는 이름 — 이것뿐이면 옛 주소가 아니다
VIEWS = ("made", "chains")                                      # 살아 있는 보기
# 없앤 거르기 → 작업 탭의 알림 낱말(`nx=`)과 글. 주소의 값은 되울리지 않고 이 고정 글만 선다(`flow_view.NX_TOAST` 가 싣는다)
GONE = (("tag", "gone-tag", "태그 필터는 없앴다 — 거르지 않은 목록이다"),
        ("kind", "gone-kind", "분류 필터는 없앴다 — 거르지 않은 목록이다"),
        ("project", "gone-project", "프로젝트 필터는 없앴다 — 거르지 않은 목록이다"),
        ("team", "gone-team", "팀 필터는 없앴다 — 거르지 않은 목록이다"),
        ("req", "gone-req", "요건 필터는 없앴다 — 거르지 않은 목록이다"),
        ("merge", "gone-merge", "병합 모드는 없앴다 — 거르지 않은 목록이다"))


def _dest(g):
    """(경로, 새 질의 목록) — 표의 처음 맞는 줄. 옛 주소가 아니면 None."""
    state, tag, owner = g.get("state"), g.get("tag") or "", g.get("owner")
    if g.get("archived") == "1":
        return "/issues", [("view", "made"), ("archived", "1")]
    if owner == "none":
        return DELEGATE, []
    if owner == "me":
        return "/issues", [("t", "mine")]
    if owner == "claude":
        return "/issues", [("t", "work")]
    if tag in HUMAN_TAGS:
        return DELEGATE, []
    made = [("view", "made"), ("state", state)] if state in STATES else None
    if tag.startswith("repo:"):
        word = scope.word_of(tag[len("repo:"):])
        return "/issues", (made or [("t", "work")]) + ([("repo", word)] if word else [])
    if made:
        return "/issues", made
    for key, word, _text in GONE:
        if g.get(key):
            return "/issues", [("t", "work"), ("nx", word)]
    if set(g) - KNOWN:                                          # `view=list`, `expand=1`, 모르는 `view`·질의
        return "/issues", [("t", "work")]
    return None


def new_loc(query):
    """`/issues` 의 질의 글 → 가야 할 콘솔 앱 주소. 옛 상태별 꼴이 아니면(작업 목록·만든 순·사슬) None 이다.

    값은 `quote` 로 싣는다 — 공백이 `+` 가 되면 `issues.safe_back` 의 문자 집합을 못 지난다."""
    pairs = [(k, v) for k, v in urllib.parse.parse_qsl(query or "", keep_blank_values=True) if v]
    g = {}
    for k, v in pairs:
        g.setdefault(k, v)
    if g.get("view") in VIEWS:
        return None
    hit = _dest(g)
    if hit is None:
        return None
    path, new = hit
    have = {k for k, _v in new}
    new += [(k, g[k]) for k in CARRY if k in g and k not in have]
    return path + ("?" + urllib.parse.urlencode(new, quote_via=urllib.parse.quote, safe="") if new else "")
