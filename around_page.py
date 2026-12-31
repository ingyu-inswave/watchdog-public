"""이슈 둘레 화면(이슈 #20806) — `/issues/<번호>/around` 의 쪽과 JSON.

자료는 `issuegraph` 가 뽑고 그림은 화면 스크립트가 그린다(설계 `specs/2026-12-29-issue-around-20806-design.md` 3·4절). 여기는
트래커를 읽어 두는 일, 쪽의 뼈대, 답의 꼴(계획서 「응답 꼴」)만 맡는다. 쓰지 않는다 — DB 는 읽기 전용 연결이다.
"""
import json
import sqlite3
import sys
import threading
import time

import dash_collect
import issuegraph
import repos
import scope
import tracker
import ui

# 화면은 옮길 때마다(미리 받기까지) 잇달아 묻는다 — 그 사이는 한 번 읽은 그림을 나눠 쓴다
KEEP_S = 3.0
clock = time.monotonic

ACTS = (("find", "이슈 찾기", "search", "ar-find"),
        ("fit", "전체 보기", "crop_original", "ar-fit"),
        ("all", "모두 펼치기", "unfold_more", "ar-all"))

_lock = threading.Lock()
_held = None                # (DB 파일, 읽은 때, Graph)
_failed = (0, "")           # (못 읽은 횟수, 마지막 까닭) — 예외 객체는 두지 않는다(역추적이 읽던 프레임을 붙든다)


class Unread(RuntimeError):
    """앞선 요청의 읽기를 기다리던 요청이 함께 받는 실패."""


def open_db():
    """tracker 읽기 전용 연결 — `issuegraph` 는 이름으로 읽는 행을 쓴다. 「최근 2주」(`river_page`)도 쓴다."""
    conn = dash_collect.open_ro()
    conn.row_factory = sqlite3.Row
    return conn


def viewed(conn):
    """`(보는 저장소의 이름, 그 저장소의 이슈 번호 집합)` — 저장소를 안 골랐으면 `("", None)`. 「최근 2주」와 「전체 지도」가 쓴다."""
    shown = ui.shown_scope()
    return ("", None) if shown is None else (scope.name(shown), repos.scope_ids(conn, shown))


def graph(older=None):
    """이슈 그림(`issuegraph.Graph`) — 세 화면이 함께 쓴다: 이슈 둘레(이 모듈), 「최근 2주」(`river_page`), 「전체 지도」(`map_page`).

    `KEEP_S` 초 안에 읽은 그림, 없으면 새로 읽는다. 함께 온 요청은 락 앞에서 기다려 한 번의 읽기를 나눠 쓴다(운영은 GIL 없는
    파이썬이다). 읽기가 실패하면 기다리던 요청은 그 실패를 함께 받고(차례로 다시 읽으면 실패에 걸리는 시간이 줄 선 만큼 쌓인다), 실패는
    남기지 않아 그 뒤에 온 요청은 새로 읽는다. `older` 를 주면 그 그림은 쓰지 않는다."""
    global _held, _failed
    before = _failed[0]                 # 락 앞에서 기다리기 전의 값 — 달라졌으면 기다리는 동안 실패한 것이다
    with _lock:
        if _held and _held[0] == tracker.DB_PATH and clock() - _held[1] < KEEP_S and _held[2] is not older:
            return _held[2]
        if _failed[0] != before:
            raise Unread(_failed[1])
        try:
            conn = open_db()
            try:
                read = issuegraph.load(conn)
            finally:
                conn.close()
        except Exception as e:
            _failed = (before + 1, f"{type(e).__name__}: {e}")
            raise
        _held = (tracker.DB_PATH, clock(), read)
        return read


def _exists(iid):
    """`iid` 행이 지금 트래커에 있는가(조각 빼고). 기본 키로 한 줄만 묻는다."""
    if not 0 < iid < 2 ** 63:           # 주소의 긴 숫자는 sqlite 정수에 안 든다
        return False
    conn = open_db()
    try:
        return conn.execute("SELECT 1 FROM issue_live WHERE id=?", (iid,)).fetchone() is not None
    finally:
        conn.close()


def forget():
    """읽어 둔 그림을 버린다(시험용)."""
    global _held
    with _lock:
        _held = None


def _said(e):
    print(f"[around] 트래커를 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr)


def from_graph(take, iid):
    """`take(graph())` — `iid` 를 뽑는다. 못 뽑았는데 읽어 둔 그림에 없는 번호에 행이 있으면, 읽어 둔 뒤에 난 이슈라 한 번 새로 읽어
    다시 뽑는다(그 이슈 쪽에는 벌써 링크가 있다). 없는 번호와, 그림에 있는데 안 뽑히는 번호는 되풀이해 물어도 다시 읽지 않는다."""
    held = graph()
    got = take(held)
    if got is None and iid not in held.rows and _exists(iid):
        got = take(graph(older=held))
    return got


def reply(iid):
    """`iid` 둘레의 답(`{"ok": True, …}`), 없는 이슈면 None. 봉한 옛 번호는 새 번호의 둘레라 `id` 가 다르다."""
    got = from_graph(lambda g: issuegraph.around(g, iid), iid)
    return None if got is None else {"ok": True, **got}


def find_reply(q):
    return {"ok": True, "hits": issuegraph.find(graph(), q)}


def json_reply(iid, find=None):
    """`GET /issues/<번호>/around.json` 의 `(상태 코드, 답)`. `find` 가 None 이 아니면 찾기(빈 글도 찾기다)."""
    try:
        got = reply(iid)
        if got is None:
            return 404, {"ok": False, "why": "없는 이슈"}
        return 200, got if find is None else find_reply(find)
    except Exception as e:  # noqa: BLE001 — 화면이 「다시 읽기」를 낸다
        _said(e)
        return 500, {"ok": False, "why": "이슈를 못 읽었다"}


def page_reply(iid):
    """`GET /issues/<번호>/around` 의 답 — `(200, HTML)`, 봉한 옛 번호면 `(302, 새 번호)`, 없는 이슈면 `(404, None)`.
    트래커를 못 읽어도 쪽은 선다(화면이 다시 묻는다)."""
    try:
        first = reply(iid)
    except Exception as e:  # noqa: BLE001 — 다음 요청은 될 수 있다
        _said(e)
        return 200, render_page(iid, None)
    if first is None:
        return 404, None
    if first["id"] != iid:
        return 302, first["id"]
    return 200, render_page(iid, first)


def _cfg(iid):
    """화면 스크립트가 쓰는 주소(접두 포함)와 상태 낱말. `{id}` 는 화면이 번호로 바꾼다."""
    return {"id": iid, "page": ui.url("/issues/{id}/around"), "data": ui.url("/issues/{id}/around.json"),
            "find": ui.url(f"/issues/{iid}/around.json?find="), "issue": ui.url("/issues/{id}"), "words": tracker.STATE_LABEL}


def render_page(iid, first):
    """쪽 한 장. `first` 는 첫 둘레의 답이고, 못 읽었으면 None(`null` 로 싣는다)."""
    # `<` 를 모두 \u003c 로 — `</script>` 닫기와 `<!--<script>` 이중 이스케이프 상태 둘 다 막는다(저장소 관례 `fieldstart.py`)
    blob = json.dumps(first, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    title = f"#{iid} 둘레"
    # 데스크톱은 화면 스크립트가 이 단추들을 그림 위의 줄로 옮긴다. 폰은 ＋ 메뉴의 「이 화면」이 대신 누른다(`around.css` 가 감춘다)
    buttons = "".join(f'<button type="button" class="gk-tool" data-pact="{target}">{ui.icon(icon)}{name}</button>' for _key, name, icon, target in ACTS)
    # 폰 껍데기의 머리는 두 줄이다 — 둘째 줄에 가운데 이슈의 제목. 가운데가 옮겨 가면 화면 스크립트가 `wdStage.restage` 로 고친다
    name = next((node["t"] for node in first["nodes"] if node["id"] == iid), "") if first else ""
    body = (f'<link rel="stylesheet" href="{ui.addr(ui.GRAPHKIT_CSS_URL)}"><link rel="stylesheet" href="{ui.addr(ui.AROUND_CSS_URL)}">'
            f'<div id="ar-root" class="ar" data-ar data-cfg="{ui.esc(json.dumps(_cfg(iid), ensure_ascii=False))}">'
            f'<p class="ar-msg">{ui.icon("progress_activity")} #{iid} 둘레를 읽는 중</p>{buttons}</div>'
            f'<script type="application/json" id="ar-first">{blob}</script>'
            + (ui.issuewin_tags() if ui.iwin_on() else "")          # 이슈 창 안의 키(Esc)와 따로 창의 머리 줄
            + "".join(f'<script src="{ui.addr(url)}" defer></script>' for url in (ui.GRAPHKIT_JS_URL, ui.AROUND_LAYOUT_JS_URL, ui.AROUND_JS_URL)))
    return ui.page(title, body, active="/issues", back=(f"/issues/{iid}", f"#{iid} 정보"), stage_name=title, head=(title, name, None), acts=ACTS)
