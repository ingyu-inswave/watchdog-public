"""term_view — PC 에 붙기의 터미널 화면(이슈 #20898, 시안 `specs/2027-01-01-pc-attach-20898-mockups/decisions.md`).

`GET /term?pc=<이름>` 의 문서를 짓는다. 데스크톱은 PC 마다 따로 창 하나(창 이름 `wd-term-<이름>`), 폰은 화면 전체다. 여기서는 뼈대와 허락 전의 글만
그리고, 형편(잇는 중, 끊김, 끝남)과 글쇠와 xterm 은 `web/term.js` 가 맡는다. 채널과 암호는 `web/termwire.js` 다.

**`ui.page` 를 안 쓴다.** 셸 스크립트를 실으면 관제소 단축키와 검색 창이 PC 로 갈 글쇠를 먼저 먹는다(판단 9). 그래서 셸 CSS 의 색과 글꼴만 싣는다.

이 브라우저가 허락받은 기기인지는 서버가 모른다(기기 열쇠는 브라우저에만 있다). 그래서 이 길에 맞는 허락 글을 감춰 두고 브라우저가 편다.
`state` 는 `{"way", "keep", "idle", "others", "direct"}` 다 — `way` 는 `near`(등록한 기기로 연 직접 주소), `direct`(등록 안 한 직접 주소),
`domain`, `nodom`(도메인에서는 안 열기), `keep`·`idle` 은 분(`idle` 0 은 안 닫음), `others` 는 메뉴에 실을 다른 PC(`termhosts.places` 의 줄),
`direct` 는 직접 주소다."""
import json

import config
import door_view
import termhosts
import ui
import view

PATH = "/term"
SETTINGS = "/settings#sec-term"
DOORS = "/settings#sec-door"
LIMIT = ("화면 글과 친 글은 팀 서버가 못 읽게 잠근다. 팀 서버 운영자가 화면 코드를 바꾸거나 같은 도메인의 다른 앱이 관제소인 척하는 것은 "
         "막지 못한다.")
GONE = {"unknown": ("그런 PC 가 없다", "이름이 바뀌었거나 목록에서 지운 PC 다. 현황의 PC 에서 다시 고른다."),
        "windows": ("윈도우 PC 는 터미널로 붙지 않는다", "현황의 PC 나 검색 창에서 「원격 데스크톱」으로 연다.")}


def full(place):
    """두 이름 — `build(build-01)`. 호스트 이름을 모르거나 같으면 이름만."""
    name = place["name"]
    return f"{name}({place['host']})" if place["named"] and place["host"] != name else name


def _btn(act, text, cls="", icon=""):
    return (f'<button type="button" class="ptm-b{" " + cls if cls else ""}" data-act="{act}">'
            f'{ui.icon(icon) if icon else ""}{text}</button>')


def _link(href, text, cls="", icon="", desk=False):
    """다른 화면으로 가는 단추 — 데스크톱은 새 탭(쓰던 창을 잃지 않게), 폰은 그 화면에서 옮긴다(`web/term.js` 가 `target` 을 뗀다)."""
    return (f'<a class="ptm-b{" " + cls if cls else ""}" href="{ui.addr(href)}" target="_blank" rel="noopener"{" data-desk" if desk else ""} data-go-out>'
            f'{ui.icon(icon) if icon else ""}{text}</a>')


def _gate(name, body, hidden=True):
    return f'<section class="ptm-gate" tabindex="-1" data-gate="{name}"{" hidden" if hidden else ""}>{body}</section>'


def _off(hidden):
    return _gate("off", '<h2>PC 에 붙기가 꺼져 있다</h2><p>켜면 허락한 기기에서만 터미널이 열린다.</p><div class="ptm-acts">'
                 + _link(SETTINGS, "설정에서 켜기", "pri") + _btn("close", "창 닫기") + "</div>", hidden)


def _nodom(hidden):
    return _gate("nodom", "<h2>도메인으로 연 화면에서는 터미널을 안 연다</h2><p>설정에서 그렇게 골랐다. 직접 주소로 연 관제소에서는 열린다.</p>"
                 '<div class="ptm-acts">' + _link(SETTINGS, "설정 보기") + _btn("close", "창 닫기") + "</div>", hidden)


def _near():
    return _gate("pair", "<h2>이 기기에서 터미널을 처음 연다</h2><p>등록한 기기에서 직접 주소로 열었으니 여기서 바로 허락한다. 이 브라우저에서 이 "
                 "주소로 열 때만 듣고, 설정에서 언제든 끊는다.</p><div data-say></div>"
                 '<div class="ptm-acts">' + _btn("self", "이 기기 허락", "pri") + _btn("close", "그만") + "</div>")


def _ask(name, way, direct):
    if way == "direct":
        first = ("직접 주소의 문에 이 기기를 등록하고 다시 연다. 문을 안 쓰면 관제소 PC 의 터미널에서 <code>watchdog term allow</code> 를 친다")
        go = _link(DOORS, "등록한 기기 보기", "pri")
        far = ""
    else:
        first = ("직접 주소로 연 관제소의 「설정 › PC 에 붙기」에서 <b>기기 허락하기</b>를 누른다. 관제소 PC 의 터미널에서 "
                 "<code>watchdog term allow</code> 를 쳐도 된다")
        # 도메인 길은 본문의 `://` 를 제 주소로 바꿔 쓴다 — 그 글자를 숨겨 적는 것은 「등록한 기기」 카드와 같다
        go = _link(door_view.direct_href(direct.rstrip("/") + SETTINGS), "직접 주소의 설정 열기", "pri", "open_in_new", desk=True)
        far = '<p class="ptm-s">직접 주소는 사무실 망이나 VPN 에서만 열린다. 밖이라 안 열리면 사무실에서 허락해 둔다.</p>'
    ask = _gate("pair", "<h2>이 기기는 아직 터미널을 못 연다</h2>"
                f"<ol><li>{first}</li><li>여기서 <b>숫자 받기</b>를 누른다</li><li>뜬 여섯 자리를 1번 자리에 쳐 넣는다</li></ol>"
                '<div data-say></div><div data-wait></div>'
                f'<div class="ptm-acts"><span data-shut>{go}</span>'
                f'<span data-open hidden>{_btn("ask", "숫자 받기", "pri")}</span>{_btn("close", "그만")}</div>'
                f'{far}<p class="ptm-s">{LIMIT}</p>')
    code = _gate("code", '<h2>이 숫자를 1번 자리에 쳐 넣는다</h2><div class="ptm-code" role="text" data-code></div>'
                 f"<p>맞으면 이 화면이 저절로 {name} 에 이어진다.</p>"
                 '<p class="ptm-s ptm-n"><span data-left></span> 남았다</p><div class="ptm-acts">' + _btn("unask", "그만") + "</div>")
    return ask + code


def _head(place):
    name, label = ui.esc(place["name"]), ui.esc(termhosts.label(place))
    return ('<header class="ptm-h">'
            f'<button type="button" class="ptm-ib ptm-back" data-act="back" aria-label="뒤로">{ui.icon("arrow_back")}</button>'
            f'<div class="ptm-t"><span class="ptm-nm">{name}</span><span class="ptm-sub ptm-s"><span>{label}</span><span data-since></span></span></div>'
            '<div class="ptm-r"><span class="ptm-st" role="status" data-chip></span><span class="ptm-keys ptm-s" data-keys></span>'
            '<button type="button" class="ptm-ib ptm-more" data-act="menu" aria-label="관제소 메뉴" aria-haspopup="menu" aria-expanded="false" '
            f'title="관제소 메뉴 (Ctrl+Shift+K)">{ui.icon("more_horiz")}</button></div></header>')


def _doc(title, body, *, phone, scripts=""):
    vst = ui.request_view()
    return (f'<!doctype html><html lang="ko"{ui.relay_doc_attrs()}{view.root_attrs(vst)}><meta charset="utf-8">'
            # 자판이 문서 높이를 줄이게 한다 — 글 칸이 자판 바로 위에 선다
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover,interactive-widget=resizes-content">'
            f'{view.boot_script()}{ui.base_head()}<title>{ui.esc(title)}</title>'
            f'<link rel="manifest" href="{ui.addr(ui.manifest_url())}"{ui.manifest_cred(config.request_is_relay())}>'
            f'<link rel="icon" href="{ui.addr(ui.icons()[0])}">{view.theme_color(vst, ui.THEME_COLORS)}'
            f'<link rel="stylesheet" href="{ui.addr(ui.shell_css_url())}"><link rel="stylesheet" href="{ui.addr(ui.XTERM_CSS_URL)}">'
            f'<link rel="stylesheet" href="{ui.addr(ui.TERM_CSS_URL)}">'
            f'<body class="nochrome ptm-doc{" ph" if phone else ""}">{body}{scripts}</body></html>')


def _scripts():
    urls = (ui.FEEL_JS_URL, ui.BACKLAYER_JS_URL, ui.POPOUT_JS_URL, ui.XTERM_JS_URL, ui.XTERM_FIT_JS_URL, ui.TERMWIRE_JS_URL, ui.TERM_JS_URL)
    return "".join(f'<script src="{ui.addr(u)}"></script>' for u in urls)


def page(place, *, token, state, phone):
    """터미널 화면. `phone` 은 첫 그림의 꼴이고, 그 뒤는 브라우저가 폰 판정 하나(`view.PHONE_MQ`)로 맞춘다."""
    name, way = ui.esc(place["name"]), state["way"]
    others = [{"n": p["name"], "h": termhosts.label(p)} for p in state["others"] if p["name"] != place["name"] and p["kind"] != "windows"]
    cfg = {"pc": place["name"], "full": full(place), "way": way, "keep": state["keep"], "idle": state["idle"], "others": others, "mq": view.PHONE_MQ}
    gates = "" if way == "nodom" else _near() if way == "near" else _ask(name, way, state["direct"])
    body = (f'<main class="ptm" id="term" data-st="{"gate" if way == "nodom" else "connecting"}" role="region" aria-label="{name} 터미널" data-token="{ui.esc(token)}" data-popout-size="{ui.esc(ui.popout_size())}" '
            f"data-cfg=\"{ui.esc(json.dumps(cfg, ensure_ascii=False))}\">{_head(place)}"
            f'{gates}{_nodom(way != "nodom")}{_off(True)}'
            f'<div class="ptm-scr" data-scr{" hidden" if way == "nodom" else ""}><div class="ptm-host" data-host></div></div>'
            '<div class="ptm-dock" data-foot tabindex="-1"></div><div data-menu></div>'
            '<noscript><p class="ptm-gate">터미널은 스크립트가 켜져 있어야 열린다.</p></noscript></main>')
    return _doc(f"{full(place)} 터미널", body, phone=phone, scripts=_scripts())


def closed(why, *, phone):
    """터미널이 없는 자리의 화면(404 와 함께) — `off` 꺼짐, `unknown` 모르는 PC, `windows` 윈도우 PC. 스크립트는 닫기 단추 몫뿐이다."""
    if why == "off":
        body = _off(False)
    else:
        head, text = GONE[why]
        body = _gate("gone", f'<h2>{head}</h2><p>{text}</p><div class="ptm-acts">' + _btn("close", "창 닫기") + "</div>", False)
    return _doc("터미널", f'<main class="ptm" id="term" data-closed>{body}</main>', phone=phone, scripts=f'<script src="{ui.addr(ui.TERM_JS_URL)}"></script>')
