"""단계 지도(이슈 #20200 판 1) — 화면 주소가 폰의 어느 단계에 있는지, 뒤로 가면 어디인지 판정하는 순수 모듈.

단계 1 은 메뉴 화면(뿌리), 2 는 그 아래 한 칸, 3 은 이슈 안의 문서다. 0 은 칸 밖 문서(미리보기·보여 주는 화면 등)라
`ui.page()` 가 속성을 싣지 않는다. 표의 정본은 `specs/2026-12-10-stage-nav-mockups/index.src.html` 의 `MAP` 이다.
`ui`·`desk` 를 import 하지 않는다 — 메뉴는 부르는 쪽이 `desk.menu_rows()` 꼴로 넘긴다.
"""
import re
from typing import NamedTuple, Sequence

import relayproto


class Stage(NamedTuple):
    level: int          # 0 칸 밖 · 1 뿌리 · 2 · 3
    parent: str         # 접두 없는 앱 주소(단계 0·1 은 "")
    parent_label: str   # 뒤로 단추 기본 이름(단계 0·1 은 "")
    name: str           # 이 화면의 짧은 이름 — 정하지 못하면 "" (부르는 쪽이 화면 제목을 쓴다)
    kind: str           # 머리 둘째 줄 꼴의 열쇠


_ISSUE = re.compile(r"/issues/(\d+)(/talk)?")
_ISSUE_DOC = re.compile(r"/issues/(\d+)/(.+)")
_REPORT = re.compile(r"report/\d+")
# (패턴, 부모, 꼴) — 메뉴 접두보다 먼저 맞춘다
_FIXED = (
    (re.compile(r"/merge/\d+/gate"), "/merge", "gate"),
    (re.compile(r"/secretary/\d+"), "/secretary", "secretary"),
    (re.compile(r"/assist/chat"), "/assist", "assist-chat"),
    (re.compile(r"/assist/meet(/.+)?"), "/assist", "assist-meet"),
    (re.compile(r"/ai/s/[^/]+"), "/sessions", "session"),
    (re.compile(r"/docs/.+"), "/docs", "doc"),
    (re.compile(r"/code/.+"), "/code", "code"),
    (re.compile(r"/projects/(?!new$)[A-Za-z0-9-]+"), "/issues", "project"),      # `new` 는 만드는 폼이 보내는 곳이다
    (re.compile(r"/search"), "/issues", "search"),
    (re.compile(r"/river"), "/issues", "river"),        # 최근 2주(이슈 #20806) — 여기 없으면 새로 고치거나 주소로 연 폰에 껍데기가 안 선다
    (re.compile(r"/map"), "/issues", "map"),            # 전체 지도 — 까닭은 최근 2주와 같다
    (re.compile(r"/skyline"), "/issues", "skyline"),    # 스카이라인 — 까닭은 최근 2주와 같다(결정 20806.13)
    (re.compile(r"/issues/stuck"), "/issues", "stuck"),
    (re.compile(r"/secret/\d+"), "/decisions", "secret"),
    (re.compile(r"/proof-ask/\d+"), "/decisions", "proof"),
    (re.compile(r"/photos/[0-9a-f]{32}"), "/meetings", "photo"),      # 사진 메모(이슈 #20792)와 음성 메모 — 회의록 목록에 함께 서는데 주소가 그 아래가 아니다
    (re.compile(r"/memos/[^/]+"), "/meetings", "memo"),
)
_NAMES = {"stuck": "막힌 이슈"}          # 꼴 → 이 화면의 이름(이슈 #20795). 없으면 부르는 쪽이 화면 제목을 쓴다
_HOME = "/issues"
# 고객 하나의 화면(이슈 #20796) — 부모인 `/projects` 도 메뉴에 칸이 없는 단계 2 라 이쪽이 단계 3 이고, 이름도 여기서 정한다
_CUSTOMER = re.compile(r"/customers/[0-9]+")
_CUSTOMER_UP = ("/projects", "고객과 프로젝트")
# 토큰 사용량(이슈 #20436) — 메뉴 밖 화면이라 부모를 메뉴 등록으로 정한다. Claude 계정 칸이 메뉴에 있으면 그 칸, 없으면 대시보드
USAGE = "/usage"
_USAGE_PARENTS = ("/infra/claude", "/dashboard")
# 메뉴의 「대신」 짝(이슈 #20686) — 안 서는 쪽 경로 → 서는 쪽 경로(`ui.STANDS`). 메뉴(`desk.menu_rows()`)는 숨은 화면도 내므로 이 짝이 없으면
# 자리를 내준 화면이 뿌리(단계 1)로 보인다. `ui` 를 import 하지 않아 `ui.settle_instead` 가 값으로 넘긴다
_STANDS = {}


def set_stands(d):
    global _STANDS
    _STANDS = dict(d)


def usage_parent(menu: Sequence[tuple]) -> tuple:
    """`/usage` 의 부모 `(앱 경로, 이름)` — 메뉴(`desk.menu_rows()` 꼴)에 등록된 `/infra/claude` 가 있으면 그것, 없으면 `/dashboard`.
    그 칸이 자리를 내줬으면 대신 선 화면이다(`_STANDS`).
    플러그인 이름이 아니라 메뉴 등록으로 본다(공개판에는 계정 메뉴가 없다). `of`·`table`·`usage_page.home` 이 함께 쓴다."""
    names = {row[0]: row[1] for row in menu}
    for path in (_STANDS.get(p, p) for p in _USAGE_PARENTS):
        if path in names:
            return path, names[path]
    return "/dashboard", "대시보드"


def _label(path: str, names: dict) -> str:
    m = _ISSUE.fullmatch(path)
    if m and not m.group(2):
        return f"#{m.group(1)} 정보"
    return names.get(path) or path


def of(path: str, menu: Sequence[tuple]) -> Stage:
    path = (path or "").split("?", 1)[0].split("#", 1)[0] or "/"
    names = {row[0]: row[1] for row in menu}
    if relayproto.isolated_prefix(path) is not None or path.startswith("/offsite/"):
        return Stage(0, "", "", "", "apart")
    own = names.get(path, "")
    names = {p: label for p, label in names.items() if p not in _STANDS}        # 자리를 내준 화면은 뿌리가 아니다
    if path in names or path == "/":
        return Stage(1, "", "", names.get(path, ""), "root")
    m = _ISSUE.fullmatch(path)
    if m:
        if m.group(2):
            return Stage(2, _HOME, _label(_HOME, names), f"#{m.group(1)} 대화", "talk")
        return Stage(2, _HOME, _label(_HOME, names), f"#{m.group(1)} 정보", "issue")
    m = _ISSUE_DOC.fullmatch(path)
    if m:
        rest = m.group(2)
        kind = "report" if _REPORT.fullmatch(rest) else "file" if re.fullmatch(r"file/.+", rest) else "issue-doc"
        parent = f"/issues/{m.group(1)}"
        return Stage(3, parent, _label(parent, names), "", kind)
    if _CUSTOMER.fullmatch(path):
        return Stage(3, *_CUSTOMER_UP, "", "customer")
    for pat, parent, kind in _FIXED:
        if pat.fullmatch(path):
            return Stage(2, parent, _label(parent, names), _NAMES.get(kind, ""), kind)
    if path == USAGE:
        parent, label = usage_parent(menu)
        return Stage(2, parent, label, "", "usage")
    for gone, stand in _STANDS.items():
        if path == gone or path.startswith(gone + "/"):
            return Stage(2, stand, _label(stand, names), own, "menu-child")
    best = None
    for p in names:
        if p == "/" or not p:
            continue
        if (path.startswith(p + "/")) and (best is None or len(p) > len(best)):
            best = p
    if best:
        return Stage(2, best, _label(best, names), "", "menu-child")
    return Stage(2, _HOME, _label(_HOME, names), "", "other")


def chain(path: str, menu: Sequence[tuple]) -> tuple:
    """깊은 진입 사슬(이슈 #20200 판 2) — 뿌리부터 이 화면까지의 앱 주소, 많아야 셋. 단계 0 은 `()`, 1 은 `(path,)`, 2 는
    `(부모, path)`, 3 은 `(뿌리, 부모, path)`(뿌리는 부모의 부모). `/code/…` 는 단계 2 라 뿌리와 자신만이다. 판정은 질의·조각을 안 본다."""
    s = of(path, menu)
    if not s.level:
        return ()
    if s.level == 1:
        return (path,)
    if s.level == 2:
        return (s.parent, path)
    return (of(s.parent, menu).parent, s.parent, path)


# 칸 밖 문서(단계 0)의 브라우저 판정 — `relayproto.isolated_prefix` 넷과 `/offsite/` 의 앞부분 꼴이다(마디 검사는 서버 몫이라 꼴만 본다).
# 끝 `/` 까지만 본다 — 뿌리 주소(`/show/<열쇠>/`)도 칸 밖이다(이슈 #20827).
_APART_JS = (r"^/code/[^/]+/[^/]+/preview/", r"^/issues/\d+/report/\d+/a/", r"^/show/[^/]+/",
             r"^/screen/[^/]+/[0-9a-f]{40}/", r"^/offsite/")
# 단계는 있지만 화면이 아닌 응답(이슈 #20682) — 그림·음성·파일 원본과 내려받기, 평문 로그, 미리보기, 문서에 딸린 자산. 폰 껍데기가 새 창 링크를 앱 안
# 단계로 열지 가를 때 뺀다(`web/stage.js` `inApp`). 바이트를 내는 갈래를 새로 만들면 여기에 더한다(그물 `tests/test_stages.py`).
_RAW_JS = (r"^/issues/\d+/file/.", r"^/issues/\d+/talk/img$", r"^/projects/[^/]+/file/.", r"^/merge/\d+/log$",
           r"^/code/[^/]+/[^/]+/(?:raw|preview)/.", r"^/live/[^/]+/raw/.", r"^/meetings/[^/]+/clip/.", r"^/photos/[^/]+/\d+s?\.jpg$",
           r"^/docs/.+\.(?!html?$|md$)[A-Za-z0-9]+$")


def table(menu: Sequence[tuple], tabs: Sequence[str]) -> dict:
    """단계 지도를 브라우저가 읽는 꼴로(이슈 #20200 판 2) — 폰 단계 껍데기가 몸 `data-stage-map` 에 싣고, 껍데기 스크립트가 서버 왕복 없이
    `info(url) -> {level, parent, tab}` 을 짓는다. `of` 와 같은 차례다: ① `apart`(정규식) → 단계 0 · tab "" ② `roots`(메뉴 경로와 `/` →
    탭) → 단계 1 ③ `rules`([정규식, 단계, 부모 틀, 탭] — 부모 틀의 `$1` 은 첫 묶음) ④ `roots` 가운데 `/` 를 뺀 최장 접두(`경로/`) → 단계 2,
    부모는 그 경로, 탭은 그 경로의 탭 ⑤ `other`([단계, 부모, 탭]). 탭은 그 화면 사슬(`chain`)의 뿌리가 하단 탭 뿌리(`tabs`)면 그것,
    아니면 `"menu"` 다. `raw` 는 단계는 있지만 화면이 아닌 응답의 정규식이다(단계 판정에는 안 쓴다). 정규식은 파이썬·JS 가 같게 읽는 꼴만 쓴다."""
    tabset = set(tabs)

    def tab_of(root):
        return root if root in tabset else "menu"
    roots = {row[0]: tab_of(row[0]) for row in menu if row[0] and row[0] not in _STANDS}
    roots.setdefault("/", tab_of("/"))
    home = tab_of(_HOME)
    rules = [[r"^/issues/\d+(?:/talk)?$", 2, _HOME, home], [r"^/issues/(\d+)/.+$", 3, "/issues/$1", home],
             ["^" + _CUSTOMER.pattern + "$", 3, _CUSTOMER_UP[0], home]]
    rules += [["^(?:" + pat.pattern + ")$", 2, parent, tab_of(parent)] for pat, parent, _kind in _FIXED]
    usage = usage_parent(menu)[0]
    rules.append(["^" + re.escape(USAGE) + "$", 2, usage, tab_of(usage)])
    rules += [["^" + re.escape(gone) + "(?:/.*)?$", 2, stand, tab_of(stand)] for gone, stand in _STANDS.items()]
    return {"tabs": list(tabs), "roots": roots, "rules": rules, "apart": list(_APART_JS), "raw": list(_RAW_JS), "other": [2, _HOME, home]}
