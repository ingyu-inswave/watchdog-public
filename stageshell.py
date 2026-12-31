"""폰 단계 껍데기(이슈 #20200 판 2) — 폰의 위층 문서와 그 문서를 낼지, 갈아타기 부트를 실을지 가르는 서버 몫.

껍데기는 머리(`header#sg-head`)·면 줄·칸 자리(`main#sg-slots`)·하단 탭만 그리고, 화면은 단계마다 같은 출처 iframe 하나가 칸 문서 표지
(`wdstage=1`, `ui.stage_slot_on`)로 싣는다. 껍데기는 **주소 표지 `stage=1`** 인 문서 이동에만 낸다(`wants_shell`) — 쿠키·힌트는 보지 않는다.
켬끔은 이 출처의 쿠키 `wd_stage` 이고 기본은 켬이다(판 3 머지 B). 사내 길은 쿠키가 정확히 `0` 이 아닌 크롬 문서에 갈아타기 부트(`web/stageboot.js`)를 싣고, 사외 길은
중계가 쿠키를 떼어 크롬 문서마다 싣는다(`boot_wanted` — `desk.boot_wanted` 꼴). 부트가 위층 창·폰 판정·쿠키를 보고 `stage=1` 주소로
갈아탄다. 쿠키는 설정 「폰」 카드(`settings_page.stage_card`)가 쓰고 서버는 읽기만 한다. 끈(`0`) 사내 화면은 판 2 장치가 한 글자도 없다.
"""
import json

import changes
import config
import desk
import relayproto
import stages
import ui
import view

COOKIE = "wd_stage"
PARAM = ui.STAGE_SHELL_PARAM
# 이력 칸 갈래 재기(계획 「이 계획이 정한 것」 9) — 껍데기 주소 몫이라 칸 주소(`data-stage-target`)에 넘기지 않는다
HIST_PARAM = "stagehist"
# 메뉴 고침(판단 41) — 껍데기 스크립트가 메뉴 판이 바뀐 것을 보고 제 주소를 `fetch` 로 다시 받을 때 붙이는 표지. `fetch` 는
# `Sec-Fetch-Dest: empty` 라 문서 이동만 받는 문을 못 지난다 — 이 표지가 `stage=1` 과 함께 온 요청만 `empty` 를 받는다
MENU_PARAM = "stagemenu"


def cookie(headers, name):
    """요청 `Cookie` 머리에서 `name` 의 값 — 없으면 None. 머리가 여러 줄이어도 차례로 본다(데스크톱 켬 쿠키를 걷은 #20219 가
    `desk.cookie` 를 지워 여기로 옮겼다)."""
    if headers is None:
        return None
    raws = headers.get_all("Cookie") if hasattr(headers, "get_all") else [headers.get("Cookie")]
    for raw in raws or ():
        for part in (raw or "").split(";"):
            key, sep, val = part.strip().partition("=")
            if sep and key == name:
                return val.strip()
    return None


def cookie_on(headers):
    """켬인가 — 쿠키 `wd_stage` 가 정확히 `0` 일 때만 끔이다(기본 켬, 판 3 머지 B). 폰인지와 쿠키 없는 옛 브라우저는 부트가 가른다."""
    return cookie(headers, COOKIE) != "0"


def _has(query, name):
    return (query or {}).get(name) is not None


def _gate(method, path, query, headers, dests=("document",)):
    """껍데기와 부트가 같이 보는 조건 — `GET` · 문서 이동 · 패널(`chrome=0`)·데스크톱 칸(`wdslot=1`)·단계 칸(`wdstage=1`)·이슈 창 안 문서
    (`wdiw=1`, 이슈 #20445) 아님 · 격리 문서
    아님 · 단계 지도가 아는 크롬 화면(메뉴 경로와 그 아래, 지도의 고정 갈래 — 「모르는 주소」 갈래는 빼서 `/login`·`/confirm`·자산은 싸지
    않는다, 판 2 R11). `dests` 는 받는 `Sec-Fetch-Dest` — 껍데기 메뉴 고침의 fetch 만 `empty` 를 더한다(`wants_shell`)."""
    if method != "GET" or headers is None:
        return False
    if (headers.get("Sec-Fetch-Dest") or "").strip().lower() not in dests:
        return False
    if (desk._flag(query, "chrome", "0") or desk._flag(query, ui.SLOT_PARAM, "1")
            or desk._flag(query, ui.STAGE_PARAM, "1") or desk._flag(query, ui.IWIN_PARAM, "1")):
        return False
    if relayproto.isolated_prefix(path or "") is not None:
        return False
    s = stages.of(path, desk.menu_rows())
    return s.level >= 1 and s.kind != "other"


def wants_shell(method, path, query, headers):
    """이 요청에 껍데기 문서를 낼까 — 질의 `stage=1` · 셸 표지 `desk=1` 없음 · `_gate`. 쿠키·힌트는 안 본다(주소가 표지다).
    `path` 는 접두 뗀 앱 경로, `query` 는 `parse_qs` 꼴(값 목록) 또는 값 하나짜리 dict. 메뉴 고침 표지(`stagemenu=1`)가 함께 오면
    `fetch`(`Sec-Fetch-Dest: empty`)도 받는다 — 표지 없는 fetch·iframe·부트는 종전대로다."""
    dests = ("document", "empty") if desk._flag(query, MENU_PARAM, "1") else ("document",)
    return (desk._flag(query, PARAM, "1") and not desk._flag(query, desk.OFF_PARAM, "1")
            and _gate(method, path, query, headers, dests))


def boot_wanted(method, path, query, headers, relay):
    """갈아타기 부트를 실을까 — 사외 길이거나 쿠키가 `0` 이 아니고, `stage` 질의가 없고, `_gate`. 데스크톱 셸 주소 표지(`desk=1`)는 막지 않는다 —
    데스크톱 셸이 서지 않은 그 주소는 맨 화면과 같은 바이트여야 한다(`tests/test_desk.py` 사외 폰 견주기)."""
    return (relay or cookie_on(headers)) and not _has(query, PARAM) and _gate(method, path, query, headers)


def tab_roots():
    """하단 탭 뿌리(앱 주소) — `ui.nav` 가 그리는 칸의 주소 그대로다. 접힌 메뉴는 고른 칸의 앞 넷, 아니면 `NAV` 묶음마다 `group_root`."""
    if ui.folded():
        return [p for p, _l, _i in ui.fold_layout()[0][:4]]
    return [ui.group_root(p) for p, _l, _i in ui.NAV]


def stage_map():
    """껍데기 몸 `data-stage-map` 의 값 — `stages.table(desk.menu_rows(), tab_roots())`(꼴은 그 함수 머리말)."""
    return stages.table(desk.menu_rows(), tab_roots())


def _js(value):
    return ui.esc(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def scope_chip():
    """껍데기의 보는 저장소 이름표와 「다른」 칩(이슈 #20283) — `ui.scope_chip` 과 같은 꼴·클래스(`shell.css` 의 `.topscope`·`.topother`)지만
    `data-scope-open` 은 없다(껍데기에는 `scope.js` 가 없다 — 사외 길만 머리가 싣는다, 링크·묻기에 탭의 `repo=` 를 잇는 몫이다). 감춘 채 서고, `web/stagescope.js` 가 맨 칸 문서의 머리 칩을 베껴 그려 연다 —
    누르면 맨 칸 문서의 고르개(`wdScope.open`)다. 단계 1 은 면 줄 오른쪽 끝(면 줄이 없으면 이름표만의 40px 줄), 2 이상은 머리 오른쪽."""
    name = ui._scope.name(ui.scope())
    return (f'<div id="sg-scope" hidden><button type="button" class="topscope sg-scope" aria-haspopup="dialog"'
            f' aria-label="보는 저장소: {ui.esc(name)}">{ui.icon("source")}<span class="tsn" data-scope-name>{ui.esc(name)}</span>'
            f'{ui.icon("expand_more")}</button>'
            '<button type="button" class="topother sg-other" aria-haspopup="dialog" hidden></button></div>')


def render_shell(target, *, stamp=None, menu_rows=False):
    """껍데기 문서 — 머리(manifest·아이콘·테마색·내비 접기 부트·`shell.css`·`stage.css`·손맛 `feel.js`(동기 — `stage.js` 가 실릴 때 `esqFeel.K`
    를 한 번 읽는다)·Motion(defer)·`stage.js`)와 몸(머리 줄·면 줄·빈 칸 자리·하단 탭·가장자리 표지·알림 줄). 화면 몸통은 없다 — 첫 칸은
    껍데기 스크립트가 `target`(접두 뗀 앱 주소, 질의 포함, `stage` 뗌)을 칸 문서 표지로 연다. 깊은 진입 사슬(`data-stage-chain`)은 서버가
    `stages.chain` 으로 싣는다(질의·조각 없는 앱 경로 — 맨 끝 칸의 주소는 `target` 이다). `stamp` 는 (기동 id, 변경 번호).
    조수 단추(`ui.sec_html()`)는 하단 탭 옆, 끈 폰과 같은 자리다(판 3 정한 것 4) — 누름과 점·수는 껍데기 스크립트가 맨 칸 문서의 단추에
    맡기고 베낀다(`stage.js` `onSecClick`·`secSync`). `menu_rows` 는 메뉴 고침의 `fetch`(`stagemenu=1`) 몫이다 — 지금 메뉴 드로어를
    `<template id="sg-menu">` 에 싣고, 껍데기가 살려 둔 칸 문서마다 그 줄로 간다(이슈 #20514 — 껍데기에는 드로어가 서지 않는다)."""
    f_boot, f_seq = stamp if stamp is not None else changes.stamp()
    light, dark = ui.THEME_COLORS
    mine = ui.folded()
    menu = desk.menu_rows()
    path = target.split("?", 1)[0].split("#", 1)[0]
    chain = list(stages.chain(path, menu)) or [path]
    st = stages.of(path, menu)
    vst = ui.request_view()            # 보기 설정 뿌리 값(이슈 #20317) — `ui.page` 와 같다
    va = view.root_attrs(vst)
    relay = ui.relay_doc_attrs()        # 사외 길 표지(이슈 #20179 판 6 작업 2) — 하단 탭 링크·껍데기 묻기에도 탭의 `repo=` 를 잇는다
    html_tag = f'<html lang="ko" class="mine"{relay}{va}>' if mine else f'<html lang="ko"{relay}{va}>'
    team_boot = f'<script src="{ui.addr(ui.TEAM_BOOT_URL)}"></script>' if mine else ""
    team_css = f'<link rel="stylesheet" href="{ui.addr(ui.TEAM_CSS_URL)}">' if mine else ""
    cred = ui.manifest_cred(config.request_is_relay())
    # 뒤로 단추 — 단계 2 이상이면 아래 단계(사슬 앞 칸)로 가는 링크, 이름은 지도의 부모 이름(껍데기 스크립트가 아래 칸 `data-stage-name` 으로
    # 고친다). 단계 1 은 감춘다.
    back_to = chain[-2] if len(chain) > 1 else ""
    back = (f'<a class="sg-back" href="{ui.addr(back_to or ui.home_path())}" aria-label="뒤로"'
            + ("" if back_to else " hidden") + f'>{ui.icon("chevron_left")}'
            f'<span class="sg-bl">{ui.esc(st.parent_label if back_to else "")}</span></a>')
    body_attr = (f' data-stage-target="{ui.esc(target)}" data-stage-chain="{_js(chain)}" data-stage-map="{_js(stage_map())}"'
                 f' data-stage-home="{ui.esc(ui.home_path())}" data-folded="{1 if mine else 0}" data-menu-ver="{ui.menu_ver()}"'
                 f' data-fresh-seq="{int(f_seq)}" data-fresh-boot="{ui.esc(f_boot)}"'
                 # 폼 토큰(이슈 #20317 작업 3) — 껍데기엔 폼·마킹 단추가 없어 보기 값을 남길 토큰을 몸에 단다(`web/view.js` 가 읽는다)
                 + ui._token_attr())
    menu_tpl = f'<template id="sg-menu">{ui.drawer("")}</template>' if menu_rows else ""
    return (f'<!doctype html>{html_tag}<meta charset="utf-8">'
            # 자판이 껍데기 높이를 줄이게 한다(판 3 정한 것 6) — 칸 iframe 도 줄어 칸 문서의 visualViewport 가 맞는 높이를 갖는다
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover,interactive-widget=resizes-content">'
            f'{view.boot_script()}'
            f'{ui.base_head()}<title>{ui.esc(ui.brand())}</title>'
            f'<link rel="manifest" href="{ui.addr(ui.manifest_url())}"{cred}>'
            f'<link rel="icon" href="{ui.addr(ui.icons()[0])}">'
            f'{view.theme_color(vst, (light, dark))}'
            f'<script src="{ui.addr(ui.NAVFOLD_BOOT_URL)}"></script>{team_boot}'
            f'<link rel="stylesheet" href="{ui.addr(ui.shell_css_url())}">{team_css}'
            f'<link rel="stylesheet" href="{ui.addr(ui.STAGE_CSS_URL)}">'
            f'<script src="{ui.addr(ui.FEEL_JS_URL)}"></script><script src="{ui.addr(ui.MOTION_JS_URL)}" defer></script>'
            # 글 쓰는 중 신호(이슈 #20877) — 통화는 실릴 때 앞 통화를 이어받으니 그보다 앞이다
            f'<script src="{ui.addr(ui.TYPING_JS_URL)}"></script>'
            f'{ui.call_tag()}<script src="{ui.addr(ui.STAGE_JS_URL)}"></script>'
            # 하단 줄의 고르개, 칸으로 보기 바꾸기, 끝 단추(이슈 #20544·#20564) — 단추가 선 문서 하나가 받는다. 칸 문서의 단추는 감춰져 있다
            f'<script src="{ui.addr(ui.NAVPICK_JS_URL)}"></script>'
            f'<script src="{ui.addr(ui.NAVVIEWS_JS_URL)}"></script>'
            f'<script src="{ui.addr(ui.FINDPRESS_JS_URL)}"></script>'      # 하단 「검색」 칸의 꼴(이슈 #20619)
            f'<script src="{ui.addr(ui.PHONESLOT_JS_URL)}"></script>'
            f'<script src="{ui.addr(ui.HOLD_JS_URL)}"></script>'
            f'<body class="stage-shell"{body_attr}>'
            # 머리 ⋯(이슈 #20420 ③, 그림은 가로 점 셋 `more_horiz` — 이슈 #20278 규칙 3-1) — 맨 칸이 `data-stage-more` 를 달면 `web/stage.js` `drawHead` 가 켠다(저장소 칩이 있던 오른쪽 자리)
            f'<header id="sg-head">{back}<h1 class="sg-t"></h1><p class="sg-s"></p>'
            f'<button type="button" class="sg-more" hidden title="더 보기" aria-label="더 보기" aria-haspopup="menu">'
            f'{ui.icon("more_horiz")}</button></header>'
            # 어느 관제소인가(이슈 #20594 판 2) — 머리 밖 몸 직속이다: 첫 단계는 머리가 안 서서(`display:none`) 머리 안에 두면 안 보인다. 자리는 web/appbridge.js 가 잰다
            f'{ui.app_name_html()}'
            f'{scope_chip()}<script src="{ui.addr(ui.STAGESCOPE_JS_URL)}"></script>'
            '<nav class="sg-faces" hidden aria-label="면"></nav>'
            # 이슈 넘기기(이슈 #20651) — 맨 칸이 `data-stage-step` 을 달면 `web/stage.js` `drawHead` 가 면 줄 오른쪽 끝에 켠다. 면 줄 밖인 까닭은 그 줄의 `a` 를 통째 다시 짓기 때문이다
            '<div id="sg-step" hidden role="group" aria-label="이슈 넘기기"><span class="n" role="status"></span>'
            f'<button type="button" data-step="prev" title="이전 이슈" aria-label="이전 이슈">{ui.icon("arrow_upward")}</button>'
            f'<button type="button" data-step="next" title="다음 이슈" aria-label="다음 이슈">{ui.icon("arrow_downward")}</button></div>'
            # 단계 1 의 부제(구획 수 줄) — 감춘 칸 머리 대신 `web/stage.js` `cntSync` 가 맨 칸 `.top>.sub` 를 베낀다(계획 작업 9)
            '<p id="sg-sum" hidden></p>'
            '<main id="sg-slots"></main>'
            f'{ui.nav(chain[0])}{ui.sec_html()}'
            # 부하 띠(이슈 #20769) — 칸을 옮겨도 이 요소가 그대로 선다. 하단 줄의 높이를 재므로 그 뒤다
            f'{ui.loadstrip_html()}<script src="{ui.addr(ui.LOADSTRIP_JS_URL)}"></script>'
            f'{menu_tpl}<div id="sg-edge" aria-hidden="true">{ui.icon("chevron_left")}</div>'
            '<div id="sg-note" role="status" aria-live="polite"></div>'
            # 보기 값 저장소(이슈 #20317 작업 3) — 몸 끝이라 토큰 자리가 선 뒤다
            f'<script src="{ui.addr(ui.VIEW_JS_URL)}"></script>'
            # 앱 다리(이슈 #20594) — 앱은 맨 위 문서인 이 껍데기에만 심고 `wdAppLink` 를 부른다. 「앱 설정」 칸은 칸 문서가 그린다
            f'<script src="{ui.addr(ui.APPBRIDGE_JS_URL)}"></script></body></html>')
