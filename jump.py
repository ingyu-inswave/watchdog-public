"""jump — 번호 주소 해석기(이슈 #835, spec specs/2026-10-01-number-jump-design.md).

번호 하나로 그 대상 화면에 간다. 문법의 정본은 `PATTERNS` 표 하나이고 화면 문구와
팔레트는 여기서 파생한다 — 팔레트 스크립트는 `palette_patterns()` 가 준 원문을
그대로 컴파일하므로, 원문은 파이썬과 자바스크립트가 같이 읽는 꼴만 쓴다(`[0-9]`,
`\\s*`, 글자 그대로의 한글, 비캡처 묶음. 이름 붙은 묶음과 lookbehind 금지).

곧장 이동의 판정은 `_direct` 한 식이다. 화면은 `lookup` 으로, 연결을 쥔 호출부는
`unique` 로 그 식에 닿는다 — 자리마다 따로 재면 같은 입력이 한 곳에서는 가고 한
곳에서는 안 간다. DB 와 회의록은 읽기만 한다.
"""
import collections
import re
import sqlite3
import traceback
import urllib.parse

import plugin_registry
import reserve
import tracker
import ui
import workspan

Target = collections.namedtuple("Target", "kind label title detail href")

_N = "([0-9]{1,9})"
# (종류, 정규식 원문, 표기 틀). 순서가 곧 맞춰 보는 순서다 — 결정(`N.M`)이 이슈보다 먼저.
PATTERNS = (
    ("decision", "^#?" + _N + r"\." + _N + "$", "{0}.{1}"),
    ("issue", "^#" + _N + "$", "#{0}"),
    ("report", r"^(?:r|리포트)\s*" + _N + "$", "리포트 {0}"),
    ("merge", r"^(?:q|큐|머지\s*큐|머지)\s*" + _N + "$", "큐 {0}"),
    ("meeting", r"^(?:m|회의록|회의)\s*" + _N + "$", "M{0}"),
)
BARE = "^" + _N + "$"
# 맨숫자의 후보 순서. 결정은 주소가 두 칸이라 맨숫자 후보에 들지 않는다.
BARE_KINDS = ("issue", "report", "merge", "meeting")

_LABEL = {k: lab for k, _src, lab in PATTERNS}
_RX = tuple((k, re.compile(src, re.IGNORECASE)) for k, src, _lab in PATTERNS)
_BARE_RX = re.compile(BARE)

# 상태 라벨 — 정본은 tracker.DECISION_STATES·decisions._DECISION_STATE_KO 와
# merge_queue._STATE_PILL 이다. 그 모듈들을 싣지 않으려고 사본을 두고
# tests/test_jump.py 가 정본과 대조한다.
DECISION_STATE = {"open": "대기", "answered": "답함", "expired": "만료",
                  "dropped": "폐기", "carried": "이월"}
MERGE_STATE = {"waiting": "승인 대기", "approved": "등록, 자동 차례", "running": "진행 중",
               "merged": "머지됨", "failed": "실패", "canceled": "취소"}


def parse(text):
    """글자 → [(kind, 숫자 튜플)]. DB 를 안 본다. 주소가 아니면 []."""
    t = (text or "").strip()
    for kind, rx in _RX:
        m = rx.match(t)
        if m:
            return [(kind, tuple(int(g) for g in m.groups()))]
    m = _BARE_RX.match(t)
    if m:
        return [(k, (int(m.group(1)),)) for k in BARE_KINDS]
    return []


def is_explicit(text):
    """명시 주소 꼴인가(맨숫자는 False). DB 를 안 본다."""
    t = (text or "").strip()
    return any(rx.match(t) for _k, rx in _RX)


def _issue(conn, n):
    # 인박스 조각(kind='idea')은 뷰에 없어 대상이 아니다. 보관분은 가리지 않는다 —
    # 번호를 알고 가는 길이다.
    r = conn.execute("SELECT id, title, state, assignee, body, resv_at FROM issue_task WHERE id=?",
                     (n,)).fetchone()
    if r is None:
        return None
    # 팀·개인 표지(이슈 #2294 판 C 3.9) — 합류하지 않은 콘솔은 빈 글이라 꼬리가 붙지 않는다.
    mark, _kind = tracker.team_mark(conn, r["id"], r["assignee"])
    word = (workspan.pending_word(conn, r["id"]) if r["state"] == "done" else None) or reserve.state_word(r)
    return (r["title"], "이슈 · " + word + (f" · {mark}" if mark else ""),
            f"/issues/{int(r['id'])}")


def _decision(conn, n, m):
    r = conn.execute("SELECT id, title, state FROM issue_decision"
                     " WHERE issue_id=? AND seq=?", (n, m)).fetchone()
    if r is None:
        return None
    # 대기함은 기본이 열린 결정만이라, 답이 끝난 결정은 f=all 이어야 카드가 있다.
    href = (f"/decisions?d={int(r['id'])}" if r["state"] == "open"
            else f"/decisions?f=all&d={int(r['id'])}")
    return (r["title"], "결정 · " + DECISION_STATE.get(r["state"], r["state"]), href)


def _report(conn, n):
    r = conn.execute("SELECT id, issue_id, title FROM issue_report WHERE id=?",
                     (n,)).fetchone()
    if r is None:
        return None
    return (r["title"], f"리포트 · #{int(r['issue_id'])}",
            f"/issues/{int(r['issue_id'])}/report/{int(r['id'])}")


def _merge(conn, n):
    r = conn.execute("SELECT id, branch, base, state FROM merge_request WHERE id=?",
                     (n,)).fetchone()
    if r is None:
        return None
    # 닫힌 카드는 15장까지만 실리므로 all=1 로 전부 낸 화면의 그 카드로 간다 — 전부 보기는 쪽으로 나뉘어 `at=` 이
    # 그 카드가 든 쪽을 고른다(이슈 #20252).
    return (f"{r['branch']} → {r['base']}",
            "머지 큐 · " + MERGE_STATE.get(r["state"], r["state"]),
            f"/merge?all=1&at={int(r['id'])}#mq{int(r['id'])}")


def _meeting(_conn, n):
    """회의록 번호는 meetings 플러그인의 제공자(`meeting_jump`)가 찾는다(판 E). 플러그인이 꺼져
    있으면 회의록 후보는 없다."""
    provider = plugin_registry.PROVIDERS.get("meeting_jump")
    return provider.find(n) if provider is not None else None


_FIND = {"issue": _issue, "decision": _decision, "report": _report,
         "merge": _merge, "meeting": _meeting}


def resolve(conn, text):
    """글자 → 실제로 있는 대상의 Target 목록. 없으면 [].

    한 종류의 조회가 실패하면 그 종류만 빠진다 — 회의록 디렉터리가 없다고 이슈
    후보까지 못 내면 안 된다(`search.search_all` 과 같은 계약)."""
    out = []
    for kind, nums in parse(text):
        try:
            got = _FIND[kind](conn, *nums)
        except Exception:  # noqa: BLE001 — 종류 하나의 실패가 나머지 후보를 지우지 않게
            traceback.print_exc()   # 진짜 결함이 「없는 번호」로 보이지 않게 흔적은 남긴다
            got = None
        if got is not None:
            title, detail, href = got
            out.append(Target(kind, _LABEL[kind].format(*nums), title, detail, href))
    return out


def _direct(targets, text):
    """곧장 갈 Target 또는 None — 명시 주소이고 대상이 있을 때만. 판정은 이 식 하나다."""
    return targets[0] if targets and is_explicit(text) else None


def unique(conn, text):
    """명시 주소이고 대상이 있으면 그 Target, 아니면 None. 판정은 `_direct` 다."""
    return _direct(resolve(conn, text), text)


def lookup(text):
    """(후보 목록, 곧장 갈 Target 또는 None) — 연결을 스스로 열고 닫는다.

    화면 쪽 호출부용이다. 주소 꼴이 아니면 DB 를 열지도 않는다. 연결 실패는
    ([], None) 이다 — 카드 하나 못 그린다고 화면이 죽으면 안 된다."""
    if not parse(text):
        return [], None
    try:
        conn = tracker.connect()
    except (sqlite3.Error, OSError):
        return [], None
    try:
        targets = resolve(conn, text)
    finally:
        conn.close()
    return targets, _direct(targets, text)


def card_html(targets):
    """「바로 가기」 카드 HTML. 빈 목록이면 빈 글."""
    if not targets:
        return ""
    rows = "".join(
        f'<a class="row" href="{ui.addr(ui.esc(t.href))}"><div class="row-main">'
        f'<div class="row-name">{ui.esc(t.label)} {ui.esc(t.title)}</div>'
        f'<div class="row-detail">{ui.esc(t.detail)}</div></div></a>'
        for t in targets)
    return ('<div class="card" id="jump"><div class="card-head">'
            f'<span class="card-title">{ui.icon("open_in_new")} 바로 가기</span></div>'
            f'<div class="rows">{rows}</div></div>')


def palette_patterns():
    """팔레트가 쓸 [{"re": 정규식 원문, "name": 행 이름 틀}].

    이슈 꼴(`#N`)은 뺀다 — 팔레트의 기존 빠른 길이 데이터 없이도 닿아야 한다는
    #780 계약으로 스크립트에 따로 있다. 끝 항목은 맨숫자다."""
    out = [{"re": src, "name": lab + " 열기"} for k, src, lab in PATTERNS if k != "issue"]
    out.append({"re": BARE, "name": "{0} 번호로 가기"})
    return out


def go(text):
    """`/go?q=` 의 네 경우 → (상태 코드, 본문 HTML, Location).

    대상 하나면 302(맨숫자라도 — 가려고 들어오는 길이다). 여럿이면 후보 카드,
    주소 꼴인데 없으면 404, 주소 꼴이 아니면 검색으로 넘긴다."""
    t = (text or "").strip()
    if not parse(t):
        return 302, "", "/search?q=" + urllib.parse.quote(t)
    targets, _uniq = lookup(t)
    if len(targets) == 1:
        return 302, "", targets[0].href
    if targets:
        return 200, ui.page("바로 가기", card_html(targets), subtitle=t), None
    body = ('<div class="card">'
            f'<p>없는 번호다 — <code>{ui.esc(t)}</code></p><div class="btns">'
            f'<a class="btn ghost" href="{ui.base()}/search?q={ui.esc(urllib.parse.quote(t))}">'
            f'{ui.icon("search")} 검색으로</a></div></div>')
    return 404, ui.page("바로 가기", body), None
