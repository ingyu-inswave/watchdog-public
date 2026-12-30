"""#20806 「최근 2주」 화면 — `/river` 의 쪽과 `/river/data` 의 JSON.

두 주 동안 난 이슈는 `issuegraph` 가 뽑고(읽어 둔 그림은 이슈 둘레와 나눠 쓴다 — `around_page.graph`) 그림은 화면 스크립트가 그린다
(설계 `specs/2026-12-30-issue-river-20806-design.md`). 여기는 주소의 인자, 보는 저장소, 답의 꼴(계획서 「응답 꼴」), 쪽의 뼈대만 맡는다.
쓰지 않는다 — DB 는 읽기 전용 연결이다.
"""
import datetime
import json
import sys

import around_page
import defaults
import flow_view
import issuegraph
import repos
import scope
import tracker
import ui

PATH = "/river"
DATA_PATH = "/river/data"

# 한 두 주에 그려 보내는 이슈의 상한. 가장 많던 두 주가 684개다 — 그보다 한참 커지면 폰의 자리 셈과 그리기가 손을 못 따라간다. 사람마다
# 고를 값이 아니라 그것을 막는 값이라 설정이 아니다. 잘린 수는 답의 `cut` 이 말한다
MOST = issuegraph.RIVER_MAX

# 폰 ＋ 메뉴의 「이 화면」 — `(열쇠, 이름, 아이콘, 누를 단추)`
ACTS = (("find", "이슈 찾기", "search", "rv-find"),
        ("fit", "전체 보기", "crop_original", "rv-fit"))

clock = datetime.datetime.now           # 「오늘」은 콘솔이 도는 곳의 날이다. 시험이 바꾼다


def _viewed(conn):
    """`(보는 저장소의 이름, 그 저장소의 이슈 번호 집합)` — 저장소를 안 골랐으면 `("", None)`."""
    shown = ui.shown_scope()
    return ("", None) if shown is None else (scope.name(shown), repos.scope_ids(conn, shown))


def _date(text):
    """주소의 `from` 글 → 날. 없거나 못 읽으면 None(지금의 두 주)."""
    try:
        return datetime.date.fromisoformat(text or "")
    except ValueError:
        return None


def _number(text):
    """주소의 `with` 글 → 이슈 번호. 번호가 아니면 None."""
    if not (text.isascii() and text.isdigit()):
        return None
    try:
        return int(text)
    except ValueError:                  # 파이썬이 정수로 안 바꾸는 긴 숫자
        return None


def _window(today, start, number, ids):
    """`(그림, 두 주)` — `number` 를 주면 그 이슈가 난 두 주이고, 그런 이슈가 없거나 세지 않는 이슈면 None."""
    def take(g):
        span = issuegraph.span(g, today, start=start, holding=number, ids=ids)
        return None if span is None else (g, span)

    return take(around_page.graph()) if number is None else around_page.from_graph(take, number)


def _later(span, today):
    """뒤 두 주의 `from` — 뒤가 지금의 두 주면 `"now"`(지금의 두 주는 날이 가면 첫날이 달라진다), 없으면 None."""
    if span.next is None:
        return None
    current = today - datetime.timedelta(days=issuegraph.DAYS)
    return "now" if span.next == current else span.next.isoformat()


def reply(start=None, holding=None):
    """두 주 하나의 답(`{"ok": True, …}`). `start` 는 주소 `from` 의 글, `holding` 은 `with` 의 글이다. `holding` 을 주었는데 그런
    이슈가 없거나 세지 않는 이슈면 None."""
    number = None
    if holding is not None:
        number = _number(holding)
        if number is None:
            return None
    now = clock()                       # 한 번만 읽는다 — 자정을 걸친 답이 두 날을 섞지 않게
    conn = around_page.open_db()
    try:
        name, ids = _viewed(conn)
        big = int(defaults.get(conn, "river.big_min"))
    finally:
        conn.close()
    got = _window(now.date(), _date(start), number, ids)
    if got is None:
        return None
    g, span = got
    return {"ok": True, "at": now.isoformat(timespec="seconds"), "from": span.first.isoformat(), "to": span.last.isoformat(),
            "now": span.now, "prev": None if span.prev is None else span.prev.isoformat(), "next": _later(span, now.date()),
            "scope": name, "big": big, **issuegraph.river(g, span.first, span.last, ids=ids, most=MOST)}


def find_reply(text):
    """찾기 — 보는 저장소에서 「최근 2주」가 세는 이슈 전부(두 주 밖도)."""
    conn = around_page.open_db()
    try:
        _name, ids = _viewed(conn)
    finally:
        conn.close()
    g = around_page.graph()
    return {"ok": True, "hits": issuegraph.find(g, text, among=issuegraph.counted(g, ids))}


def _said(e):
    print(f"[river] 트래커를 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr)


def _one(q, key):
    return (q.get(key) or [None])[0]


def json_reply(q):
    """`GET /river/data` 의 `(상태 코드, 답)`. `q` 는 빈 값까지 든 `parse_qs` 다 — 빈 `find=` 도 찾기다."""
    try:
        text = _one(q, "find")
        if text is not None:
            return 200, find_reply(text)
        got = reply(_one(q, "from"), _one(q, "with"))
        if got is None:
            return 404, {"ok": False, "why": "없는 이슈"}
        return 200, got
    except Exception as e:  # noqa: BLE001 — 화면이 「다시 읽기」를 낸다
        _said(e)
        return 500, {"ok": False, "why": "최근 2주를 못 읽었다"}


def page_reply(q):
    """`GET /river` 의 HTML. 트래커를 못 읽어도 쪽은 선다(화면이 다시 묻는다)."""
    try:
        first = reply(_one(q, "from"))
    except Exception as e:  # noqa: BLE001 — 다음 요청은 될 수 있다
        _said(e)
        first = None
    return render_page(first)


def _cfg():
    """화면 스크립트가 쓰는 주소(접두 포함)와 상태 낱말. `{id}` 는 화면이 번호로 바꾼다. `data` 에는 잠시 보기(`repo=`)가 실릴 수
    있어 화면은 인자를 글로 잇지 않고 `URL` 로 더한다."""
    return {"data": ui.with_peek(ui.url(DATA_PATH)), "issue": ui.url("/issues/{id}"),
            "around": ui.url("/issues/{id}/around"), "words": tracker.STATE_LABEL}


def render_page(first):
    """쪽 한 장. `first` 는 첫 두 주의 답이고, 못 읽었으면 None(`null` 로 싣는다)."""
    # `<` 를 모두 \u003c 로 — `</script>` 닫기와 `<!--<script>` 이중 이스케이프 상태 둘 다 막는다(저장소 관례 `fieldstart.py`)
    blob = json.dumps(first, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    # 데스크톱은 화면 스크립트가 이 단추들을 그림 위의 줄로 옮긴다. 폰은 ＋ 메뉴의 「이 화면」이 대신 누른다(`river.css` 가 감춘다)
    buttons = "".join(f'<button type="button" class="gk-tool" data-pact="{target}">{ui.icon(icon)}{name}</button>' for _key, name, icon, target in ACTS)
    body = (f'<link rel="stylesheet" href="{ui.addr(ui.GRAPHKIT_CSS_URL)}"><link rel="stylesheet" href="{ui.addr(ui.RIVER_CSS_URL)}">'
            f'<div id="rv-root" class="rv" data-rv data-cfg="{ui.esc(json.dumps(_cfg(), ensure_ascii=False))}">'
            f'<p class="rv-msg">{ui.icon("progress_activity")} 최근 2주를 읽는 중</p>{buttons}</div>'
            f'<script type="application/json" id="rv-first">{blob}</script>'
            + (ui.issuewin_tags() if ui.iwin_on() else "")          # 이슈 창 안의 키(Esc)와 따로 창의 머리 줄
            # 탭 줄은 좁은 폭에서 옆으로 밀린다 — 켜진 여섯째 탭을 보이는 자리로 옮긴다(`web/tabrow.js`)
            + f"<script>{ui.TABROW_JS}</script>"
            + "".join(f'<script src="{ui.addr(url)}" defer></script>' for url in (ui.GRAPHKIT_JS_URL, ui.RIVER_LAYOUT_JS_URL, ui.RIVER_JS_URL)))
    # 이슈 화면의 탭이다(스카이라인과 같다) — 제목은 「이슈」, 메뉴 칸은 없고 레일·서브탭은 이슈 자리가 켜진다(`active="/issues"`)
    return ui.page("이슈", body, active="/issues", acts=ACTS, stage_name=flow_view.RIVER_NAME, head=(flow_view.RIVER_NAME, None, None), head_tabs=flow_view.tabs_html({}, flow_view.RIVER))
