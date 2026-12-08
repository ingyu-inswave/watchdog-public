"""한 창 여러 칸(이슈 #20088) — 데스크톱 앱 창의 셸 문서와 그 문서를 낼지 가르는 서버 몫.

셸은 레일(드로어)·FAB·칸 줄·칸 자리·상태 표시줄 뼈대(`bar_html`)만 그리고, 화면은 칸마다 같은 출처 iframe 이 칸 모드(`wdslot=1`, `ui.slot_on`)로 싣는다.
셸 문서는 **기기 표지 쿠키 `wd_desk=1` 과 데스크톱 힌트(`Sec-CH-UA-Mobile: ?0`)가 함께 선 문서 이동**에만 낸다
(`wants_shell`). 폰·사외 길·힌트 없는 요청에는 쿠키도 힌트도 닿지 않아 지금 바이트 그대로다.

쿠키는 콘솔의 첫 쿠키다 — 화면 JS(`web/deskboot.js`·`web/desk.js`·설정 한 줄)가 `document.cookie` 로 쓰고 서버는 읽기만 한다. 읽는 함수는
팀 서버(`server/webauth.py`)에도 있지만 서버 모듈 경계(`tests/test_server_boundary.py`) 때문에 여기 따로 둔다.
"""
import json
import re

import changes
import ui

COOKIE = "wd_desk"
# 쿠키를 쓰는 자리 셋(`web/deskboot.js`·`web/desk.js`·설정 한 줄)이 같은 꼬리를 쓴다 — 다르면 같은 이름의 쿠키가 둘 선다.
COOKIE_TAIL = "path=/; max-age=315360000; SameSite=Strict; Secure"
# 「이 창은 셸 아님」 질의 이름 — 셸이 앱 창이 아님을 알고 `?desk=0` 으로 갈아탄다. console 들머리가 판정 뒤 떼어 낸다.
OFF_PARAM = "desk"

# 이슈 상세 갈래 — 셸을 내는 것은 상세와 대화 면 둘뿐이다. 그 밖의 하위 주소(첨부·리포트·동작)는 열쇠가 없다:
# 바깥에서 문서로 연 첨부·리포트가 셸에 싸이면 안 된다(작업 1 발견, 계획 b604ba3).
_ISSUE_RE = re.compile(r"/issues/\d+(?:/talk)?")
_ISSUE_ANY_RE = re.compile(r"/issues/\d+/")


def cookie(headers, name):
    """요청 `Cookie` 머리에서 `name` 의 값 — 없으면 None. 머리가 여러 줄이어도 차례로 본다."""
    if headers is None:
        return None
    raws = headers.get_all("Cookie") if hasattr(headers, "get_all") else [headers.get("Cookie")]
    for raw in raws or ():
        for part in (raw or "").split(";"):
            key, sep, val = part.strip().partition("=")
            if sep and key == name:
                return val.strip()
    return None


def device(headers):
    """기기 표지 — `"1"`(켬)·`"0"`(끔)·None(아직 모름 — 쿠키 없음이나 그 밖의 값)."""
    v = cookie(headers, COOKIE)
    return v if v in ("1", "0") else None


def desktop_hint(headers):
    """`Sec-CH-UA-Mobile` 가 정확히 `?0` 인가 — https 의 Chrome 이 기본으로 싣는다(안드로이드는 `?1`, 없으면 모름)."""
    return headers is not None and (headers.get("Sec-CH-UA-Mobile") or "").strip() == "?0"


def settings_row(headers, relay):
    """설정 화면의 「이 기기에서 한 창 여러 칸」 한 줄(판단 31) — 켬이면 True, 끔이면 False, 줄을 세우지 않으면 None.
    데스크톱 힌트가 있고 사외 길이 아닐 때만 세운다. 쿠키가 아직 없으면 기본 켬이다."""
    if relay or not desktop_hint(headers):
        return None
    return device(headers) != "0"


def menu_rows():
    """레일 모집단 [(경로, 이름, 아이콘)] — 드로어와 같은 `ui.NAV` × `ui.drawer_items`(SUBNAV + DRAWER_EXTRA + 플러그인 메뉴).
    서브탭 없는 그룹은 그룹 자신이 한 줄이다. 같은 경로는 처음 것만 둔다."""
    out, seen = [], set()
    for gpath, glabel, gic in ui.NAV:
        items = ui.drawer_items(gpath, glabel, gic) or [(gpath, glabel, gic)]
        for p, label, ic in items:
            if p not in seen:
                seen.add(p)
                out.append((p, label, ic))
    return out


def screen_key(path, menu):
    """화면 열쇠(판단 4·27) — 칸 하나가 맡는 화면의 이름. 이슈 상세(`/issues/<번호>`)와 대화 면(`/issues/<번호>/talk`)은
    `"issue"`, 그 밖의 `/issues/<번호>/…`(첨부·리포트 등)는 None, 정확히 `/` 는 `"/"`, 그 밖은 메뉴 경로 가운데 최장 접두
    (경로와 같거나 `경로/` 로 시작, `/` 는 빼고)다. 없으면 None — **셸 허용 목록**이라 열쇠가 없는 주소에는 셸을 내지 않는다."""
    path = path or ""
    if _ISSUE_RE.fullmatch(path):
        return "issue"
    if _ISSUE_ANY_RE.match(path):
        return None
    if path == "/":
        return "/"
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
    """질의에 셸 끔 표시 — 패널(`chrome=0`)·칸(`wdslot=1`)·이 창은 셸 아님(`desk=0`, 셸이 앱 창이 아님을 알고 갈아탈 때)."""
    return _flag(query, "chrome", "0") or _flag(query, ui.SLOT_PARAM, "1") or _flag(query, OFF_PARAM, "0")


def _gate(method, path, query, headers, relay, own=False):
    """셸과 부트가 같이 보는 조건 — `GET` · 문서 이동 · 데스크톱 힌트 · 사외 길 아님 · 끔 질의 없음 · 화면 열쇠 있음(`own` 이면 안 본다)."""
    if method != "GET" or relay or headers is None:
        return False
    if (headers.get("Sec-Fetch-Dest") or "").strip().lower() != "document" or not desktop_hint(headers):
        return False
    if _query_off(query):
        return False
    return own or screen_key(path, [p for p, _l, _i in menu_rows()]) is not None


def wants_shell(method, path, query, headers, relay):
    """이 요청에 셸 문서를 낼까(2절 「켜지는 곳」의 서버 몫) — `GET` · `Sec-Fetch-Dest: document` · 쿠키 `wd_desk=1` ·
    `Sec-CH-UA-Mobile: ?0` · 사외 길 아님 · 질의에 `chrome=0`·`wdslot=1`·`desk=0` 없음 · 경로가 화면 열쇠를 가질 때만.
    질의 `desk=1` 은 셸이 위층에 적은 자기 주소(`web/desk.js` `topOf`)다 — 앞 칸이 커밋·세션 상세처럼 화면 열쇠 없는 화면이어도
    새로 읽을 때(F5, 배포 뒤 셸이 스스로) 셸이 돌아온다. 그 밖의 조건은 똑같이 본다.
    `path` 는 접두 뗀 앱 경로, `query` 는 `parse_qs` 꼴(값 목록) 또는 값 하나짜리 dict."""
    return device(headers) == "1" and _gate(method, path, query, headers, relay, own=_flag(query, OFF_PARAM, "1"))


def boot_wanted(method, path, query, headers, relay):
    """첫 진입 갈아타기 부트(`web/deskboot.js`)를 실을까(판단 35) — 셸 조건 가운데 쿠키만 아직 없는 요청: 쿠키 없음 ·
    `?0` · 문서 이동 · 사외 길 아님 · 패널·칸·끔 질의 없음 · 화면 열쇠 있음. 부트가 창 꼴을 보고 쿠키를 쓴 뒤 다시 열면
    `wants_shell` 이 선다. 쿠키가 `0`(끔)이거나 다른 값이면 싣지 않는다 — 사람이 끈 기기를 다시 켜지 않는다."""
    return cookie(headers, COOKIE) is None and _gate(method, path, query, headers, relay)


# 상태 표시줄의 갈래 → (탭 이름, 줄의 칸). 칸과 판의 글은 `statusbar.py` 가 짓고 셸이 받아 끼운다(`web/statusbar.js`).
BAR = {"me": ("내 몫", ("dec", "turn", "perm", "sink")),
       "ops": ("관제소", ("merge", "sess", "batch", "acct", "infra", "conn")),
       "box": ("", ("cpu", "load", "temp", "mem", "disk"))}          # 이름은 이 머신의 이름(`statusbar.box_name`)
_BAR_LATER = {"sink", "acct", "infra", "conn", "temp", "mem"}          # 말할 것이 있을 때나 넓을 때만 서는 칸 — 첫 답 전에는 자리를 안 잡는다


def bar_html():
    """상태 표시줄의 뼈대(이슈 #20109) — 값은 없다. 첫 답 전에는 칸마다 ○, 판의 상자마다 머리와 「갱신 --:--」(시안 10절 「받는 중」)."""
    import statusbar        # 함수 안 — statusbar 가 싣는 settings_page 가 이 모듈을 싣는다
    off, arrow = '<i class="sb-mk sb-off"></i>', ui.icon("expand_less")
    keys = ui.hotkeys_on()          # 끈 콘솔에서는 `s` 가 안 먹는다 — 글쇠도 안 그린다
    names = {g: name or statusbar.box_name() for g, (name, _cells) in BAR.items()}

    def cell(key):
        path, icon, label = statusbar.CELLS[key]
        return (f'<a class="sb-c" data-c="{key}" href="{ui.esc(ui.addr(path))}" aria-label="{ui.esc(label)} — 받는 중">'
                f'{icon}<span class="sb-lb">{ui.esc(label)}</span>{off}</a>')

    def group(g, cells):
        name = ui.esc(names[g])
        return (f'<div class="sb-g" data-g="{g}" data-cells="{" ".join(cells)}">'
                f'<button type="button" class="sb-tab" id="sb-t-{g}" data-k="{g}" role="tab" aria-selected="false" aria-controls="sb-p-{g}"'
                f' popovertarget="sb-p-{g}" title="{name} 펼치기 — 다시 누르거나 Esc, 바깥을 누르면 닫힌다{". 키 s 다음 ←·→" if keys else ""}">'
                f'{arrow}<span>{name}</span></button>{"".join(cell(c) for c in cells if c not in _BAR_LATER)}</div>')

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

    return ('<footer class="sb" aria-label="관제소 상태"><div class="sb-line"><div class="sb-tabs" role="tablist" aria-label="상태 표시줄 펼침">'
            + "".join(group(g, cells) for g, (_name, cells) in BAR.items())
            + f'</div><i class="sb-sp"></i><div class="sb-g">{hint}'
            '<span class="sb-clock"><b class="sb-time">--:--</b><span class="sb-date"></span>'
            '<span class="sb-asof"><span class="sb-lb">갱신</span><i class="sb-mk sb-wr"></i><span class="sb-n">--:--</span></span></span></div></div>'
            + "".join(map(panel, BAR)) + "</footer>")


def render_shell(target, *, stamp=None):
    """셸 문서 — 머리(manifest·`shell.css`·`desk.css`·`desk.js`·내비 접기 부트)와 몸(레일·FAB·빈 칸 줄·빈 칸 자리·값 없는 상태 표시줄).
    화면 몸통은 그리지 않는다 — 첫 칸은 셸 JS 가 `target`(접두 뗀 앱 주소, 질의 포함)을 칸 모드로 연다.
    `stamp` 는 그릴 때의 (기동 id, 변경 번호) — 안 주면 `changes.stamp()`."""
    f_boot, f_seq = stamp if stamp is not None else changes.stamp()
    light, dark = ui.THEME_COLORS
    mine = ui.folded()
    menu = json.dumps([list(r) for r in menu_rows()], ensure_ascii=False, separators=(",", ":"))
    html_tag = '<html lang="ko" class="mine">' if mine else '<html lang="ko">'
    team_boot = f'<script src="{ui.addr(ui.TEAM_BOOT_URL)}"></script>' if mine else ""
    team_css = f'<link rel="stylesheet" href="{ui.addr(ui.TEAM_CSS_URL)}">' if mine else ""
    team_js = f'<script src="{ui.addr(ui.TEAM_MENU_JS_URL)}"></script>' if mine else ""
    body_attr = (f' data-desk-target="{ui.esc(target)}" data-desk-menu="{ui.esc(menu)}"'
                 f' data-fresh-seq="{int(f_seq)}" data-fresh-boot="{ui.esc(f_boot)}"')
    return (f'<!doctype html>{html_tag}<meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'{ui.base_head()}<title>{ui.esc(ui.brand())}</title>'
            f'<link rel="manifest" href="{ui.addr(ui.manifest_url())}">'
            f'<link rel="icon" href="{ui.addr(ui.icons()[0])}">'
            f'<meta name="theme-color" content="{light}" media="(prefers-color-scheme:light)">'
            f'<meta name="theme-color" content="{dark}" media="(prefers-color-scheme:dark)">'
            f'<script src="{ui.addr(ui.NAVFOLD_BOOT_URL)}"></script>{team_boot}'
            f'<link rel="stylesheet" href="{ui.addr(ui.shell_css_url())}">{team_css}'
            f'<link rel="stylesheet" href="{ui.addr(ui.DESK_CSS_URL)}">'
            f'<link rel="stylesheet" href="{ui.addr(ui.STATUSBAR_CSS_URL)}">'
            # 표시줄 스크립트는 desk.js 뒤다 — `wdDesk.front()` 가 선 뒤에 뜬다
            f'<script src="{ui.addr(ui.DESK_JS_URL)}"></script><script src="{ui.addr(ui.STATUSBAR_JS_URL)}"></script>'
            # 레일·FAB 는 화면(`ui.page`)과 같은 마크업 — 토글 체크박스가 형제들 맨 앞이라야 `~` 계약이 선다.
            # body 직계는 grid 감싸개 `#desk-app` 하나다: `shell.css` 의 데스크톱 칼럼 규칙(`body > *:not(nav):not(aside)…`)이
            # body 직계를 읽기 폭에 가두므로 `desk.css` 가 감싸개 하나만 푼다. 좁은 창(768 밑)은 레일 대신 메뉴 단추(`.deskmenu`)가
            # 지금 드로어를 연다(판단 18).
            f'<body class="desk"{body_attr}><div class="deskapp" id="desk-app">{ui.TOGGLES}{ui.fab_html()}{ui.drawer("")}'
            f'<label class="deskmenu" for="mtog" aria-label="메뉴" title="메뉴">{ui.icon("menu")}</label>'
            '<div role="tablist" id="desk-strip" aria-label="칸"></div>'
            f'<main id="desk-slots"></main>{bar_html()}</div>'
            f'{team_js}</body></html>')

