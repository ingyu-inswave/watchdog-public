"""DB 작업대 화면 셸(이슈 #20183 판 1 Task 8) — `GET /dbbench` 와 화면 스크립트 `GET /dbbench/dbbench.js`.

- 셸에는 연결 자료가 없다. 연결·엔진·저장소는 화면 스크립트(`web/dbbench.js`)가 토큰 POST API(`dbb_api`)로 읽는다.
  그래서 셸 GET 은 디스크(`WATCHDOG_DBBENCH_DIR`)도 프로세스도 건드리지 않는다 — 읽는 파일은 import 때 읽은 화면 스크립트·CSS 뿐이다.
- 사외 길로 온 요청이면 머리 아래에 「이 화면 내용은 팀 서버를 지난다」 한 줄을 보인다. 풀이는 `settings_page.RELAY_RISK` 를 읽어 쓴다(베끼지 않는다).
- 화면 스크립트 주소에는 내용 sha256 앞 10자를 `?v=` 로 붙이고 `no-cache` 로 낸다 — 스크립트를 바꾸면 주소가 바뀐다.
- 첫 저장소는 셸의 `data-repo-first`(`first_repo`, 판 3)다 — 화면 스크립트가 그것을 먼저, 비었으면 localStorage 를 본다.
- 반영 대기 띠 자리 `#dbb-band` 는 셸에서는 숨은 빈 자리다 — 화면 스크립트가 서버 `tx` 로 잡힌 연결마다 한 줄을 채운다(판 2).
"""
import hashlib
import os

import ui
import dbb_sql

PATH = "/dbbench"
JS_PATH = "/dbbench/dbbench.js"
JS_CTYPE = "text/javascript; charset=utf-8"
JS_HEADERS = (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-cache"))
TITLE = "DB"
RELAY_NOTE = "이 화면 내용은 팀 서버를 지난다"
_WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


def _read(name) -> bytes:
    with open(os.path.join(_WEB, name), "rb") as f:
        return f.read()


JS = _read("dbbench.js")
CSS = _read("dbbench.css").decode("utf-8")
JS_VER = hashlib.sha256(JS).hexdigest()[:10]


def _relay_note() -> str:
    import config
    if not config.request_is_relay():
        return ""
    import settings_page
    return (f'<p class="dbb-relay" role="note">{ui.icon("info")}'
            f'<span title="{ui.esc(settings_page.RELAY_RISK)}">{RELAY_NOTE}</span></p>')


# 폰 떠 있는 메뉴의 「이 화면」 칸(`ui.page(acts=…)`) — 연결 목록 머리의 「연결 추가」는 아이콘만이 되었다(이슈 #20278 규칙 1-7).
# 대상 `add` 는 그 단추의 `data-pact`. 아이콘 `add` 는 화면 스크립트·이 파일의 `ui.icon("add")` 리터럴이 폰트 이름 수집에 잡힌다
ACTS = (("add", "연결 추가", "add", "add"),)


def first_repo() -> str:
    """작업대가 처음 고를 저장소 낱말(판 3, 설계 8절) — 셸의 `data-repo-first` 에 실려 화면 스크립트가 읽는다.

    차례는 주소 `?repo=`(잠시 보기 `ui.peek`) → 보는 저장소(기기 쿠키 `ui.scope`) → 빈 글이다. 빈 글이면 화면 스크립트가 이 기기 localStorage 의
    마지막 고른 값을 쓴다. 쿠키가 없으면(「전체」로 골라 지운 기기 포함) 보는 저장소가 「전체」라 localStorage 로 내려간다.
    사외 길은 중계가 쿠키를 떼고 주소 `repo=` 가 그 탭의 기억이라(`scope.entry`) `ui.scope` 가 그 값이고, 없으면 「전체」(`all`)다 —
    localStorage 로 내려가지 않는다. 낱말은 `scope` 의 것(등록 키·`all`·`none`·`undecided`)이고, 작업대에 없는 범위는 화면 스크립트가 「전체」로 접는다."""
    import config
    import scope
    p = ui.peek()
    if p is not None:
        return ui.peek_word(p) or ""
    sc = ui.scope()
    if sc is not None:
        return scope.word_of(sc) or ""
    return scope.ALL if config.request_is_relay() else ""


def _body(token: str) -> str:
    import config
    relay = "1" if config.request_is_relay() else "0"
    head = ('<div class="dbb-head">'
            '<label class="dbb-repo"><span class="dbb-meta">보는 저장소</span>'
            '<select id="dbb-repo" class="dbb-f" aria-label="보는 저장소"><option value="*">전체</option></select></label>'
            '<button type="button" class="dbb-b quiet icon dbb-phone" data-dbb-act="reload" aria-label="다시 읽기"'
            f'{ui.tip("다시 읽기")}>{ui.icon("refresh")}</button>'
            '<span class="dbb-sp"></span>'
            '<button type="button" class="dbb-b quiet icon dbb-desk" data-dbb-act="keys" aria-haspopup="dialog" aria-label="이 화면 단축키"'
            f'{ui.tip("이 화면 단축키 (?)" if ui.hotkeys_on() else "이 화면 단축키")}>{ui.icon("keyboard")}</button>'
            '</div>')
    tree = ('<aside class="dbb-tree" aria-label="연결">'
            '<div class="dbb-tbar">'
            + ui.filter_box("연결·표", "건", keys=("f",), url=False, attrs="data-dbb-filter")
            + '<button type="button" class="dbb-b icon" data-dbb-act="add" data-pact="add" aria-label="연결 추가"'
            + f'{ui.tip("연결 추가 (n)" if ui.hotkeys_on() else "연결 추가")}>{ui.icon("add")}</button>'
            '</div>'
            '<div id="dbb-note" class="dbb-notes"></div>'
            '<ul id="dbb-list" class="dbb-tlist" role="tree" aria-label="연결" aria-busy="true">'
            '<li class="dbb-loading" role="presentation">연결을 읽는 중</li></ul>'
            '</aside>')
    work = '<section id="dbb-work" class="dbb-pane" aria-label="작업"></section>'
    return (f'<div id="dbb" class="dbb" data-token="{ui.esc(token)}" data-own-ptr data-relay="{relay}"'
            f' data-repo-first="{ui.esc(first_repo())}" data-depth="0"'
            f' data-cred-keys="{ui.esc(" ".join(dbb_sql.CRED_KEYS))}">'
            + head + _relay_note()
            + '<p id="dbb-msg" class="dbb-msg" role="status" aria-live="polite" hidden></p>'
            + '<div id="dbb-band" class="dbb-band" role="region" aria-label="반영 안 된 변경" hidden></div>'
            + f'<div class="dbb-wb">{tree}{work}</div></div>'
            + f"<style>{CSS}</style><script>{ui.FILTERBOX_JS}</script>"
            + f'<script src="{ui.esc(ui.addr(JS_PATH))}?v={JS_VER}"></script>')


def page(path, params, token=""):
    """`GET /dbbench` — 데이터 없는 셸. 토큰은 화면 스크립트의 POST 에 실을 값이다."""
    return 200, ui.page(TITLE, _body(token), active=PATH, acts=ACTS), None


def script(path, params, token=""):
    """`GET /dbbench/dbbench.js` — 화면 스크립트 바이트 그대로."""
    return 200, JS, JS_CTYPE, JS_HEADERS
