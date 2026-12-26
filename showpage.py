"""showpage — 「보여 주는 화면」 `/show`(이슈 #20059 판 4). 세션이 `watchdog show` 로 등록한 폴더·파일·포트의 목록이다.

한 줄에 이름(누르면 새 탭으로 연다), 종류, 이슈, 등록한 때, 마지막으로 연 때, 「팀에 보여 주기」(포털 확인 화면, `showreg.share_url`),
「끄기」가 선다. 이 화면은 남에게 아무것도 켜지 않는다 — 공유는 사람이 포털에서 「허용」을 눌러야 켜지고, 무엇을 누구에게 보이는지는
팀 서버만 안다. 팀 서버가 없으면 포털로 가는 링크가 안 선다.

- `render_page(token)` — 화면 한 장. 대상이 지금 열리는지는 재지 않는다(줄마다 `/proc` 을 훑는다 — 열 때 `showroute` 가 잰다).
- `handle_off(form)` — `POST /show` 의 몸통. 토큰은 부르는 쪽(`console`)이 쟀다.

주소는 정확 경로 `/show` 하나다. `/show/` 아래는 `showroute` 가 라우트 표보다 먼저 받고, 손님은 `console.Handler._guest_refused` 가
이 화면에 닿기 전에 끊는다."""
import json
import sqlite3
import urllib.parse

import pcmark
import showreg
import tracker
import ui

PATH = "/show"
TITLE = "보여 주는 화면"

# 이름 링크 — 줄마다 첫 동작이라 터치에서는 단추와 같은 44px 로 세운다. 긴 이름은 줄 안에서 접는다.
_CSS = ('<style>.shw-n{display:flex;align-items:center;min-height:26px;overflow-wrap:anywhere}'
        '@media (pointer:coarse){.shw-n{min-height:44px}}</style>')


def _kind(row):
    if row["kind"] != "port":
        return "폴더" if row["kind"] == "folder" else "파일"
    try:
        port = urllib.parse.urlsplit(row["target"]).port
    except ValueError:
        port = None
    return f"포트 {port}" if port else "포트"


def _off_form(row, name, token):
    ask = ui.esc(json.dumps(f"「{name}」 — 끄면 지금까지 보낸 주소가 열리지 않는다. 끌까?", ensure_ascii=False))
    return (f'<form action="{ui.addr(PATH)}" method="post" onsubmit="return confirm({ask})">'
            + ui.hidden("token", token) + ui.hidden("key", row["key"])
            + '<button type="submit" class="btn sm danger">끄기</button></form>')


def _row_html(row, token):
    name = showreg.show_name(row)
    share = showreg.share_url(row)
    facts = [ui.esc(_kind(row))]
    if mark := pcmark.label(row["pc"]):
        facts.insert(0, mark)
    if row["issue"] is not None:
        facts.append(f'<a href="{ui.addr(ui.esc("/issues/%d" % int(row["issue"])))}">#{int(row["issue"])}</a>')
    facts.append("등록 " + ui.ts(row["created"]))
    facts.append("마지막으로 연 때 " + ui.ts(row["last_opened"]) if row["last_opened"] else "연 적 없음")
    team = (f'<a class="btn sm ghost" href="{ui.esc(ui.addr(share))}" target="_blank" rel="noopener"'
            f'{ui.tip("포털에서 받는 사람과 기한을 골라 허용한다")}>팀에 보여 주기</a>' if share else "")
    return ('<div class="row"><div class="row-main">'
            f'<div class="row-name"><a class="shw-n" href="{ui.esc(ui.addr(showreg.app_path(row)))}" target="_blank" rel="noopener">'
            f'{ui.esc(name)}</a></div>'
            f'<div class="row-detail">{" · ".join(facts)}</div>'
            f'<div class="btns end">{team}{_off_form(row, name, token)}</div></div></div>')


def _rows():
    conn = tracker.connect()
    try:
        return showreg.list_rows(conn, tracker._now())
    finally:
        conn.close()


def render_page(token):
    """`GET /show` — 화면 한 장. 목록을 못 읽으면 실패 상자다(빈 목록처럼 보이지 않게)."""
    portal = showreg.portal_share_url()
    link = (f'<p class="meta"><a href="{ui.esc(ui.addr(portal))}" target="_blank" rel="noopener">포털 「보여 주는 중」 열기</a></p>'
            if portal else "")
    head = f'<div class="card"><p class="meta">기본은 나만 본다. 남에게는 포털에서 허용한 것만 열린다</p>{link}</div>'
    try:
        rows = _rows()
    except sqlite3.Error as e:
        return ui.page(TITLE, head + ui.alert("목록을 읽지 못했다", str(e) or type(e).__name__), active=PATH)
    if rows:
        body = f'<div class="rows">{"".join(_row_html(r, token) for r in rows)}</div>'
    else:
        body = '<p class="empty">세션이 <code>watchdog show</code> 로 보여 준 것이 여기 선다</p>'
    return ui.page(TITLE, f'{_CSS}{head}<div class="card">{body}</div>', active=PATH)


def handle_off(form):
    """등록 하나를 끈다(칸 `key`). 없는 열쇠면 아무 일도 없다 — 이미 꺼졌다."""
    conn = tracker.connect()
    try:
        showreg.off(conn, (form.get("key") or [""])[0])
    finally:
        conn.close()
