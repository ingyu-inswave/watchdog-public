"""한 창 여러 칸(이슈 #20088) — 데스크톱 창(앱 창·브라우저 탭)의 셸 문서와 그 문서를 낼지 가르는 서버 몫.

셸은 레일(드로어)·FAB·칸 줄·칸 자리·상태 표시줄 뼈대(`bar_html`)만 그리고, 화면은 칸마다 같은 출처 iframe 이 칸 모드(`wdslot=1`, `ui.slot_on`)로 싣는다.
셸 문서는 **주소의 `desk=1` 과 데스크톱 힌트(`Sec-CH-UA-Mobile: ?0`)가 함께 선 문서 이동**에만 낸다(`wants_shell`). 폰과 힌트 없는
요청은 지금 바이트 그대로다.

표지는 직접 주소와 사외 길 모두 주소의 `desk=1` 하나다(이슈 #20219 — 옛 쿠키 `wd_desk` 는 읽지 않는다). 부트(`web/deskboot.js`)가 창 꼴을 보고
그 주소로 갈아타고, 셸은 위층 주소에 `desk=1` 을 늘 달아 새로 읽어도 돌아온다.

켬끔은 DB 의 설정 하나다(`desk.window`, 이슈 #20433) — 셸과 부트는 두 값 모두 같은 조건으로 내고, 설정은 셸의 꼴만 가른다:
`tabs` 는 탭 줄이 있는 셸, `single`(한 화면씩)은 보이는 칸 하나만 있는 셸(`render_shell(solo=True)`, 몸의 `data-desk-solo`)이다. 아래 상태 표시줄은 둘 다 선다(폭 768 미만의 칸 하나 셸만 감춘다, 이슈 #20485).
"""
import json
import re

import changes
import relayproto
import ui
import view

# 「이 창은 셸 아님」 질의 이름 — 셸이 설 수 없는 창(터치·좁은 폭)임을 알고 `?desk=0` 으로 갈아탄다. console 들머리가 판정 뒤 떼어 낸다.
OFF_PARAM = "desk"

# 이슈 상세 갈래 — 셸을 내는 것은 상세와 대화 면 둘뿐이다. 그 밖의 하위 주소(첨부·리포트·동작)는 열쇠가 없다:
# 바깥에서 문서로 연 첨부·리포트가 셸에 싸이면 안 된다(작업 1 발견, 계획 b604ba3).
_ISSUE_RE = re.compile(r"/issues/\d+(?:/talk|/around)?")
_ISSUE_ANY_RE = re.compile(r"/issues/\d+/")
# 이슈 화면의 탭인데 주소가 `/issues` 밖이고 메뉴 칸도 없는 셋(이슈 #20906) — 여기 없으면 주소로 열거나 새로 고친 데스크톱에 셸이 안 선다.
# 셸 쪽 짝은 `web/desk.js` 의 `ISSUE_TABS`, 폰 쪽 짝은 `stages._FIXED` 다.
_ISSUE_TABS = ("/skyline", "/river", "/map")


def desktop_hint(headers):
    """`Sec-CH-UA-Mobile` 가 정확히 `?0` 인가 — https 의 Chrome 이 기본으로 싣는다(안드로이드는 `?1`, 없으면 모름)."""
    return headers is not None and (headers.get("Sec-CH-UA-Mobile") or "").strip() == "?0"


def menu_rows():
    """레일 모집단 [(경로, 이름, 아이콘)] — 드로어와 같은 `ui.NAV` × `ui.drawer_items`(SUBNAV + DRAWER_EXTRA + 플러그인 메뉴).
    서브탭 없는 그룹은 그룹 자신이 한 줄이다. 같은 경로는 처음 것만 둔다. 사이트가 숨긴 화면(`ui.hidden_rows()`, 이슈 #20203)은
    끝에 붙는다 — 레일(`ui.drawer`)에는 안 서도 주소로 열면 셸 안 칸이 되고 칸 이름·아이콘이 선다."""
    out, seen = [], set()
    groups = [ui.drawer_items(gpath, glabel, gic) or [(gpath, ui.screen_name(gpath, ui.nav_label(gpath, glabel)), gic)]
              for gpath, glabel, gic in ui.NAV]
    for items in groups + [ui.hidden_rows()]:
        for p, label, ic in items:
            if p not in seen:
                seen.add(p)
                out.append((p, label, ic))
    return out


def screen_key(path, menu):
    """화면 열쇠(판단 4·27) — 칸 하나가 맡는 화면의 이름. 이슈 상세(`/issues/<번호>`), 대화 면(`…/talk`), 이슈 둘레(`…/around`, #20806)는
    `"issue"`, 그 밖의 `/issues/<번호>/…`(첨부·리포트 등)는 None, 정확히 `/` 는 `"/issues"`(들머리 302 의 갈 곳, #20145 판 2), 이슈 화면의
    다른 주소 탭(`_ISSUE_TABS`)은 그 경로 그대로, 그 밖은 메뉴 경로 가운데 최장 접두
    (경로와 같거나 `경로/` 로 시작, `/` 는 빼고)다. 없으면 None — **셸 허용 목록**이라 열쇠가 없는 주소에는 셸을 내지 않는다."""
    path = path or ""
    if _ISSUE_RE.fullmatch(path):
        return "issue"
    if _ISSUE_ANY_RE.match(path):
        return None
    if path == "/":
        return "/issues"            # 들머리 302 가 이슈로 보낸다(#20145 판 2) — 옛 `/` 칸이 이슈 칸과 갈리지 않게
    if path in _ISSUE_TABS:
        return path
    best = None
    for p in menu:
        if p == "/" or not p:
            continue
        if (path == p or path.startswith(p + "/")) and (best is None or len(p) > len(best)):
            best = p
    return best


def _flag(query, name, value):
    v = (query or {}).get(name)
    if v is None:
        return False
    return value in (v if isinstance(v, (list, tuple)) else [v])


def _query_off(query):
    """질의에 셸 끔 표시 — 패널(`chrome=0`)·칸(`wdslot=1`)·이 창은 셸 아님(`desk=0`, 셸이 설 수 없는 창임을 알고 갈아탈 때)·
    이슈 창·따로 창 안 이슈 문서(`wdiw=1`, 이슈 #20445)."""
    return (_flag(query, "chrome", "0") or _flag(query, ui.SLOT_PARAM, "1") or _flag(query, OFF_PARAM, "0")
            or _flag(query, ui.IWIN_PARAM, "1"))


def _gate(method, path, query, headers, own=False):
    """셸과 부트가 같이 보는 조건 — `GET` · 문서 이동 · 데스크톱 힌트 · 끔 질의 없음 · 격리 문서 아님 · 화면 열쇠 있음(`own` 이면 안 본다).
    격리 문서(시안 `/show/<열쇠>/…`, 코드 미리보기 등)는 메뉴 경로 아래라 열쇠가 서지만, 출처를 끊어 내므로 셸이 칸에서 읽지 못한다."""
    if method != "GET" or headers is None:
        return False
    if (headers.get("Sec-Fetch-Dest") or "").strip().lower() != "document" or not desktop_hint(headers):
        return False
    if _query_off(query) or relayproto.isolated_prefix(path or ""):
        return False
    return own or screen_key(path, [p for p, _l, _i in menu_rows()]) is not None


# 셸을 아예 안 내는 모듈 값 — 시험(루트 `conftest.py`)과 사본 콘솔(`tests/live/flow_copy_console.py` 의 `plain`)만 세우고 제품 코드는 세우지 않는다.
# 셸이 두 설정 모두에 서므로 설정값만으로는 화면을 맨몸으로 받는 시험을 못 지키기 때문이다.
PLAIN = False


def wants_shell(method, path, query, headers):
    """이 요청에 셸 문서를 낼까(2절 「켜지는 곳」의 서버 몫) — `GET` · `Sec-Fetch-Dest: document` · 질의 `desk=1`(켬 표지, 두 길 모두) ·
    `Sec-CH-UA-Mobile: ?0` · 질의에 `chrome=0`·`wdslot=1`·`desk=0` 없음 · 격리 문서 아님.
    질의 `desk=1` 은 셸이 위층에 적은 자기 주소(`web/desk.js` `topOf`)다 — 앞 칸이 커밋·세션 상세처럼 화면 열쇠 없는 화면이어도
    새로 읽을 때(F5, 배포 뒤 셸이 스스로) 셸이 돌아오므로 화면 열쇠는 보지 않는다.
    표 주소로 온 사외 요청(격리 문서·손님)은 부르는 쪽(`console._do_get`)이 여기까지 보내지 않는다.
    `path` 는 접두 뗀 앱 경로, `query` 는 `parse_qs` 꼴(값 목록) 또는 값 하나짜리 dict.
    설정 「창을 여는 꼴」(`desk.window`)은 보지 않는다 — 두 값 모두 셸이 서고 꼴만 갈린다. `PLAIN` 이 참이면 늘 거짓이다."""
    return not PLAIN and _flag(query, OFF_PARAM, "1") and _gate(method, path, query, headers, own=True)


def boot_wanted(method, path, query, headers):
    """첫 진입 갈아타기 부트(`web/deskboot.js`)를 실을까(판단 35) — 셸 조건 가운데 주소의 `desk=1` 만 아직 없는 요청: 문서 이동 · `?0` ·
    패널·칸·끔 질의 없음 · 화면 열쇠 있음. 부트가 창 꼴을 보고 `desk=1` 주소로 갈아타면 `wants_shell` 이 선다. 질의에 `desk=1` 이 이미 있는
    문서(셸이 섰거나 `_gate` 가 막았다)에는 싣지 않는다 — 끝없는 갈아타기를 막는다. 설정은 보지 않고, `PLAIN` 이 참이면 싣지 않는다."""
    return not PLAIN and _gate(method, path, query, headers) and not _flag(query, OFF_PARAM, "1")


# 상태 표시줄의 갈래 → (탭 이름, 줄의 칸). 칸과 판의 글은 `statusbar.py` 가 짓고 셸이 받아 끼운다(`web/statusbar.js`).
BAR = {"me": ("내 몫", ("scope", "dec", "turn", "perm", "sink", "sec")),  # `sec` 조수 칸(이슈 #20111 판 3), `scope` 보는 저장소(이슈 #20179 판 4)
       "ops": ("관제소", ("merge", "sess", "batch", "acct", "infra", "conn", "ver")),     # `ver` 이 관제소의 버전(이슈 #20310) — 늘 선다
       "box": ("", ("cpu", "load", "temp", "mem", "disk"))}          # 이름은 `statusbar.group_name`
_BAR_LATER = {"sink", "acct", "infra", "conn", "temp", "mem"}          # 말할 것이 있을 때나 넓을 때만 서는 칸 — 첫 답 전에는 자리를 안 잡는다
_BAR_FRONT = {"scope"}          # 탭 단추 앞에 서는 칸 — 보는 저장소는 줄의 맨 앞이다(판단 61). 늘 말할 것이 있어 처음부터 자리를 잡는다


def bar_html():
    """상태 표시줄의 뼈대(이슈 #20109) — 값은 없다. 첫 답 전에는 칸마다 ○, 판의 상자마다 머리와 「갱신 --:--」(시안 10절 「받는 중」)."""
    import statusbar        # 함수 안 — statusbar 가 싣는 settings_page 가 이 모듈을 싣는다
    off, arrow = '<i class="sb-mk sb-off"></i>', ui.icon("expand_less")
    keys = ui.hotkeys_on()          # 끈 콘솔에서는 `s` 가 안 먹는다 — 글쇠도 안 그린다
    names = {g: name or statusbar.group_name() for g, (name, _cells) in BAR.items()}

    def cell(key):
        path, icon, label = statusbar.CELLS[key]
        return (f'<a class="sb-c" data-c="{key}" href="{ui.esc(ui.addr(path))}" aria-label="{ui.esc(label)} — 받는 중">'
                f'{icon}<span class="sb-lb">{ui.esc(label)}</span>{off}</a>')

    def group(g, cells):
        name = ui.esc(names[g])
        return (f'<div class="sb-g" data-g="{g}" data-cells="{" ".join(cells)}">{"".join(cell(c) for c in cells if c in _BAR_FRONT)}'
                f'<button type="button" class="sb-tab" id="sb-t-{g}" data-k="{g}" role="tab" aria-selected="false" aria-controls="sb-p-{g}"'
                f' popovertarget="sb-p-{g}" title="{name} 펼치기 — 다시 누르거나 Esc, 바깥을 누르면 닫힌다{". 키 s 다음 ←·→" if keys else ""}">'
                f'{arrow}<span>{name}</span></button>{"".join(cell(c) for c in cells if c not in _BAR_LATER | _BAR_FRONT)}</div>')

    legend = "".join(f'<span class="sb-lgi">{mark}<span class="sb-sub">{word}</span></span>' for mark, word in (
        ('<i class="sb-mk sb-wr"></i>', "주의"), ('<i class="sb-mk sb-dg"></i>', "멈춤"), ('<i class="sb-mk sb-ok"></i>', "정상"),
        *([('<kbd class="sb-kbd">s</kbd>', "펼침")] if keys else ())))
    hint = ('<span class="sb-keyhint" title="키 s 로 마지막 탭을 연다. ←·→ 로 탭을 옮기고 Esc 로 닫는다"><kbd class="sb-kbd">s</kbd></span>'
            if keys else "")

    def panel(g):
        wait = f'<span class="sb-kv sb-wide"><span class="sb-k"></span><span class="sb-v">{off}<span class="sb-sub">갱신 --:--</span></span></span>'
        boxes = "".join(f'<section class="sb-bx"><span class="sb-bxh">{ui.esc(name)}</span>{wait}</section>' for name, _draw in statusbar.BOXES[g])
        return (f'<div popover id="sb-p-{g}" class="sb-pnl" role="tabpanel" aria-labelledby="sb-t-{g}" tabindex="-1">'
                f'<div class="sb-body"><div class="sb-cols">{boxes}</div></div><div class="sb-side">'
                f'<button type="button" class="sb-x" title="닫기 (Esc)" aria-label="펼침 닫기">{ui.icon("close")}</button>'
                f'<span class="sb-lg">{legend}</span></div></div>')

    return (f'<footer class="sb" aria-label="관제소 상태"><div class="sb-line"><div class="sb-tabs" role="tablist" aria-label="상태 표시줄 펼침">'
            + "".join(group(g, cells) for g, (_name, cells) in BAR.items())
            # 줄 끝의 통화 자리(이슈 #20871) — 통화를 걸 수 있는 관제소만. 비면 안 선다(web/callbar.css). 칸 `call` 은 통화가 있을 때만 답에 온다
            + '</div><i class="sb-sp"></i>' + ('<div class="sb-g sb-callg" data-g="call"></div>' if ui.call_on() else "")
            + f'<div class="sb-g">{hint}'
            '<span class="sb-clock"><b class="sb-time">--:--</b><span class="sb-date"></span>'
            '<span class="sb-asof"><span class="sb-lb">갱신</span><i class="sb-mk sb-wr"></i><span class="sb-n">--:--</span></span></span></div></div>'
            + "".join(map(panel, BAR)) + "</footer>")


def _load(conn, *keys_):
    """설정 값 몇 개를 DB 에서 읽는다(`conn` 이 없으면 제 연결) — DB 실패면 None. 콘솔 기동이 설정 하나 때문에 서지 않는다."""
    import sqlite3

    import defaults        # 함수 안 — defaults 가 싣는 모듈들이 이 모듈을 싣는다
    import tracker
    own = conn is None
    try:
        if own:
            conn = tracker.connect()
        try:
            return [defaults.get(conn, k) for k in keys_]
        finally:
            if own:
                conn.close()
    except sqlite3.Error:
        return None


def warm_popout(conn=None):
    """따로 창 설정 네 키(이슈 #20297·#20581·#20665) DB → `ui` 캐시(`hotkeys.warm` 꼴). DB 실패면 캐시를 종전대로 둔다. 성공이면 True."""
    vals = _load(conn, "desk.popout_btn", "desk.popout_size", "desk.code_open", "desk.link_open")
    if vals is None:
        return False
    ui.set_popout(*vals)
    return True


def warm_window(conn=None):
    """창을 여는 꼴(`desk.window`, 이슈 #20433) DB → `ui` 캐시. `warm_popout` 과 같은 약속이다."""
    vals = _load(conn, "desk.window")
    if vals is None:
        return False
    ui.set_desk_window(*vals)
    return True


def render_shell(target, *, stamp=None, keep=False, solo=None):
    """셸 문서 — 머리(manifest·`shell.css`·`desk.css`·`desk.js`·내비 접기 부트)와 몸(레일·FAB·빈 칸 줄·빈 칸 자리·값 없는 상태 표시줄).
    화면 몸통은 그리지 않는다 — 첫 칸은 셸 JS 가 `target`(접두 뗀 앱 주소, 질의 포함)을 칸 모드로 연다.
    `stamp` 는 그릴 때의 (기동 id, 변경 번호) — 안 주면 `changes.stamp()`. `keep` 은 도메인 길(사외 길)이다 — 로그인 풀림 감시와
    manifest 쿠키 싣기를 한다.
    `solo` 는 칸 하나 꼴(설정 「한 화면씩」)이다 — 안 주면 설정을 따른다(`ui.desk_window() == "single"`). 몸에 `data-desk-solo` 를 달고, 탭 줄은 감춘 채 세우며
    칸 줄 끝 조수 단추는 그리지 않는다. 상태 표시줄(뼈대·스크립트·CSS)은 탭 꼴과 같게 그린다 — 폭 768 미만에서 감추는 것은 `desk.css` 다. 조수 창과 그 스크립트, 따로 창 부품은 그대로 싣는다.
    `solo=False` 의 글자는 탭 꼴 그대로다."""
    if solo is None:
        solo = ui.desk_window() == "single"
    f_boot, f_seq = stamp if stamp is not None else changes.stamp()
    light, dark = ui.THEME_COLORS
    mine = ui.folded()
    menu = json.dumps([list(r) for r in menu_rows()], ensure_ascii=False, separators=(",", ":"))
    vst = ui.request_view()            # 보기 설정 뿌리 값(이슈 #20317) — `ui.page` 와 같다
    va = view.root_attrs(vst)
    relay = ui.relay_doc_attrs()        # 사외 길 표지(이슈 #20179 판 6 작업 2) — 셸 문서의 표시줄 묻기·레일 링크에도 탭의 `repo=` 를 잇는다
    html_tag = f'<html lang="ko" class="mine"{relay}{va}>' if mine else f'<html lang="ko"{relay}{va}>'
    team_boot = f'<script src="{ui.addr(ui.TEAM_BOOT_URL)}"></script>' if mine else ""
    team_css = f'<link rel="stylesheet" href="{ui.addr(ui.TEAM_CSS_URL)}">' if mine else ""
    team_js = f'<script src="{ui.addr(ui.TEAM_MENU_JS_URL)}"></script>' if mine else ""
    # 직접 주소로 연 셸의 한 줄(이슈 #20149) — 칸 줄 밑 줄들의 자리(`#desk-bars`)에 먼저 서고 `desk.js` 가 그 자리를 이어 쓴다.
    # 셸 질의(`desk=`)는 도메인 주소에 싣지 않는다 — 그 창이 셸인지는 거기서 다시 정한다.
    path, _q, query = target.partition("?")
    query = "&".join(p for p in query.split("&") if p and p.partition("=")[0] != OFF_PARAM)
    note_js, note_css, note = ui.domain_note(path + (f"?{query}" if query else ""), "dbar domnote")
    bars = f'<div id="desk-bars">{note}</div>' if note else ""
    body_attr = (f' data-desk-target="{ui.esc(target)}" data-desk-menu="{ui.esc(menu)}"'
                 f' data-fresh-seq="{int(f_seq)}" data-fresh-boot="{ui.esc(f_boot)}"'
                 # 따로 창 크기(이슈 #20297) — 탭 메뉴 「창으로 떼기」가 `web/popout.js` 로 여는 창의 크기
                 f' data-popout-size="{ui.esc(ui.popout_size())}"' + (f' data-linkwin="{ui.esc(ui.popout_size())}"' if ui.link_window_on() else "") + (" data-desk-keep" if keep else "") + (" data-desk-solo" if solo else "")
                 # 폼 토큰(이슈 #20594) — 앱 다리(`web/appbridge.js`)가 읽는다. 칸 하나 꼴에는 토큰을 든 조수 단추가 없어 몸에 단다
                 + ui._token_attr())
    bar_css = f'<link rel="stylesheet" href="{ui.addr(ui.STATUSBAR_CSS_URL)}">'
    bar_js = f'<script src="{ui.addr(ui.STATUSBAR_JS_URL)}"></script>'
    # 칸 하나 꼴은 지금 화면처럼 서랍·빠른 액션이 Esc 로 닫히고 접힌 레일에 이름이 뜬다 — 그 둘은 셸 문서의 것이라 칸의 스크립트가 못 한다
    rail_js = f'<script src="{ui.addr(ui.RAILKEYS_JS_URL)}"></script>' if solo else ""
    return (f'<!doctype html>{html_tag}<meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">{view.boot_script()}'
            f'{ui.base_head()}<title>{ui.esc(ui.brand())}</title>'
            # 사외 길(`keep`)의 manifest 는 로그인 뒤에 있다 — `ui.page` 와 같이 쿠키를 실어 가져온다
            f'<link rel="manifest" href="{ui.addr(ui.manifest_url())}"{ui.manifest_cred(keep)}>'
            f'<link rel="icon" href="{ui.addr(ui.icons()[0])}">'
            f'{view.theme_color(vst, (light, dark))}'
            f'<script src="{ui.addr(ui.NAVFOLD_BOOT_URL)}"></script>{team_boot}{note_js}'
            f'<link rel="stylesheet" href="{ui.addr(ui.shell_css_url())}">{team_css}'
            f'<link rel="stylesheet" href="{ui.addr(ui.DESK_CSS_URL)}">'
            f'{bar_css}{note_css}'
            # 표시줄 스크립트는 desk.js 뒤다 — `wdDesk.front()` 가 선 뒤에 뜬다
            # 글 쓰는 중 신호(이슈 #20877) — 새 이슈 창과 통화가 이 문서에 선다. 통화는 실릴 때 앞 통화를 이어받으니 그보다 앞이다
            f'<script src="{ui.addr(ui.TYPING_JS_URL)}"></script>'
            f'{ui.call_tag()}<script src="{ui.addr(ui.DESK_JS_URL)}"></script>{bar_js}<script src="{ui.addr(ui.HOLD_JS_URL)}"></script>'
            # 조수(이슈 #20111 판 3) — 상태·누름 공용 스크립트. 셸 문서에서는 누름이 조수 창을 여닫고, 칸 문서의 누름은 셸(`wdDesk.sec`)로 넘어온다
            f'<script src="{ui.addr(ui.SECRETARY_JS_URL)}"></script>'
            # 조수 창(이슈 #20243 작업 7) — 공용 스크립트 뒤. 창 뼈대(`#secwin`)는 아래 격자 여섯째 열에 감춘 채 선다
            # 새 이슈 창 속 자산 주소(이슈 #20485 판 2) — 창 틀이 처음 열 때 싣는다. 셸 문서는 번들을 안 실어 따로 적는다
            # 새 이슈 창의 쓰던 글은 기기 저장소(`wdKeep`)에 산다(이슈 #20683)
            # 비밀값으로 보여 막히면 뜨는 알림(이슈 #20765) — 새 이슈 창이 이 문서에서 보낸다
            f'<script src="{ui.addr(ui.SECRETGATE_JS_URL)}"></script>'
            f'<script src="{ui.addr(ui.KEEP_JS_URL)}"></script><script>{ui.NEWISSUE_URL_PART}</script>'
            f'<script src="{ui.addr(ui.SECWIN_JS_URL)}"></script>'
            # 따로 창 공용 부품(이슈 #20297) — 창으로 떼기·다시 붙이기 답
            f'<script src="{ui.addr(ui.POPOUT_JS_URL)}" defer></script>'
            # 레일·FAB 는 화면(`ui.page`)과 같은 마크업 — 토글 체크박스가 형제들 맨 앞이라야 `~` 계약이 선다.
            # body 직계는 grid 감싸개 `#desk-app` 하나다: `shell.css` 의 데스크톱 칼럼 규칙(`body > *:not(nav):not(aside)…`)이
            # body 직계를 읽기 폭에 가두므로 `desk.css` 가 감싸개 하나만 푼다. 좁은 창(768 밑)은 레일 대신 메뉴 단추(`.deskmenu`)가
            # 지금 드로어를 연다(판단 18).
            f'<body class="desk"{body_attr}><div class="deskapp" id="desk-app">{ui.TOGGLES}{ui.fab_html()}{ui.drawer("")}'
            f'<label class="deskmenu" for="mtog" aria-label="메뉴" title="메뉴">{ui.icon("menu")}</label>'
            f'<div role="tablist" id="desk-strip" aria-label="칸"{" hidden" if solo else ""}></div>{"" if solo else sec_button()}'
            f'{bars}<main id="desk-slots"></main><aside id="secwin" class="secwin" hidden></aside>{bar_html()}</div>'
            # 보기 값 저장소(이슈 #20317 작업 3) — 셸 문서의 뿌리도 다른 창(칸·따로 창)이 바꾼 값을 따른다. 몸 끝이라 토큰 자리가 다 선 뒤다
            f'<script src="{ui.addr(ui.VIEW_JS_URL)}"></script>{team_js}{rail_js}'
            # 앱 다리(이슈 #20594) — 화면이 넓은 폰·태블릿의 앱은 이 문서가 맨 위다. 셸이 그린 빠른 액션 뒤라 「앱 설정」 칸이 바로 선다
            f'<script src="{ui.addr(ui.APPBRIDGE_JS_URL)}"></script></body></html>')


def sec_button():
    """칸 줄 끝 조수 단추(이슈 #20111 판 3 → 이슈 #20243 판단 14·20·54·56) — 조수 창을 여닫는다(열린 동안 `aria-pressed="true"`·채운 종은
    `web/desk.js` `secDraw` 가 칠한다). 뼈대만 그린다: 종, 이름, 툴팁 「<이름> 창 — 단축키 g 다음 <글자>」. 단추 안에는 단축키 글쇠를 그리지 않는다(이슈 #20278 어긋남 1 — 키는 툴팁 글과 `?` 목록이 싣는다).
    글자를 남기는 단추라 `data-keep-label="clash"`(뜻 사전 1-4 (다))다.
    낱말·볼 것 알약(`.pill`), 좁은 꼴의 점·수(`.sd`·`.sn`)는 감춘 채 서서 `secDraw` 가 칠한다. 값 없는 `data-sec` 는 공용 스크립트(`web/secretary.js`)가 조수 자리로 알아보는 표지다 —
    칠할 자리 이름을 달리 둬 그 스크립트는 이 단추를 칠하지 않는다. `data-token` 은 고르기 판의 맡기는 칸이 읽는다(셸 문서에는 폼이 없다)."""
    import secretary_ledger        # 함수 안 — 맨 위 import 줄은 이슈 #20088 판 3 이 고치는 자리다
    name = ui.esc(secretary_ledger.NAME)
    hk = ui.hotkeys().get(ui.SECRETARY_PATH, "") if ui.hotkeys_on() else ""
    # 툴팁은 공용 상자(`ui.tip` — 키보드 초점·길게 누르기에도 뜬다, 이슈 #20278 독립 확인). 줄 맨 위라 아래로 편다
    return (f'<button type="button" id="desk-sec" class="dsec tipdown" data-sec data-keep-label="clash"{ui._token_attr()} aria-pressed="false" aria-label="{name}"'
            f'{ui.tip(ui.sec_tip(hk))}>{ui.icon("room_service")}<span class="lbl">{name}</span>'
            '<i class="sd" aria-hidden="true" hidden></i><b class="sn" aria-hidden="true" hidden></b><span class="pill" hidden></span></button>')

