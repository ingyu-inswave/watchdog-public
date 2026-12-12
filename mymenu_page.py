"""mymenu_page — 개인 모드 「내 메뉴」 고치기 화면 `/settings/menu`(이슈 #1647 설계 6.6·6.8).

- 두 목록을 서버가 다 그린다. 위는 「내 메뉴」(저장값 차례, 꺼진 플러그인 화면 같은 모르는 경로 포함, 「폰 하단 탭」 미리보기
  줄), 아래는 「도구 모두 안」(지금 묶음 차례, 「~ 묶음」 머리). 한 화면의 행은 두 목록 가운데 한 곳에 한 번만 서고, 넣기·빼기는
  JS(`web/mymenu.js`)가 그 요소를 옮긴다 — 행 HTML 은 두 목록에서 같고 무엇이 보일지는 CSS(`web/mymenu.css`)가 목록별로 가른다.
- JS 가 없으면 이 화면은 고칠 수 없다(판단 63) — `<noscript>` 한 줄로 그렇게 말한다. 레일·하단 탭은 서버 HTML 이라 JS 없이도
  저장값대로 선다.
- 저장은 화면 안 요청(fetch POST)이고 성공하면 같은 주소를 `?saved=1` 로 다시 연다. 판단 63 이 페이지를 다시 그리지 않으려던
  까닭은 실패 때 초안을 지키는 것이라, 성공 뒤에는 지킬 초안이 없어 그 판단을 좁혔다 — 0칸에서 처음 고르면 `<html>` 표식과
  팀 자산이 새로 붙어야 해서 제자리에서 레일만 바꿔 끼워서는 메뉴가 바르게 서지 않는다(설계 6.6).
- 저장 뒤 토스트는 서버가 그리고(직전 저장값 `mymenu._PREV` 가 있을 때만 — 콘솔을 다시 띄우면 되돌릴 값이 없다), 한 번 쓰는
  쿼리는 이 화면 JS 가 주소에서 지운다.
- 팀 모드는 이 화면이 없다 — 콘솔이 세 주소를 404 로 닫으므로 `render_page` 는 팀 모드에서 불리지 않는다(설계 6.8·6.9).

「도구 모두 안」도 고친다(이슈 #20252). 행은 내 메뉴와 같은 손잡이 끌기와 ⋯ 옮기기로 묶음 안 차례를 바꾸고, 끌어서나 ↑·↓ 로
묶음 끝을 넘으면 옆 묶음으로 간다(묶음 차례 자체는 지금 그대로). ⋯ 의 「도구 모두에서 숨기기」는 행을 「숨긴 화면」 카드로 옮기고
그 카드의 「되살리기」가 제 묶음 자리로 돌려놓는다. 행의 `data-g`·`data-i` 는 사람 차례의 묶음과 자리, `data-dg`·`data-di` 는
기본 자리다(「기본 차례로」). 저장은 내 메뉴와 같은 요청의 `tools` 칸(JSON — 바뀌었을 때만 싣고, 기본 차례에 숨김이 없으면 빈 글로
행을 지운다). 사이트가 숨긴 화면(`[menu] hide`)은 모집단에 없어 이 화면에 서지 않는다.

30일 연 날은 `menu_days.state` 의 세 상태(`ok`·`counting`·`failed`)를 그대로 그린다 — 요청 길에서 로그를 훑지 않는다."""
import json
import sqlite3

import menu_days
import mymenu
import tracker
import ui

PATH = "/settings/menu"
SAVE_PATH = "/settings/menu/save"
DAYS_PATH = "/settings/menu/days"
SUGGEST_MIN = 23        # 시작 제안 문턱 — 30일 중 23일 이상(판단 16·61, #1213 설계 3.2). JS 는 뿌리 `data-sug-min` 으로 읽는다
TAB_SLOTS = 4           # 폰 하단 탭에 서는 고른 칸 수(판단 26) — 넷째 뒤 점선·미리보기 줄

LEAD_LONG = "고른 화면이 고른 순서대로 메뉴 맨 위에 선다. 나머지는 「도구 모두」 아래에 묶음별로 접힌다 — 그 차례와 숨김도 여기서 고친다. "
LEAD_SHORT = "빼도 지워지지 않는다 — 주소·g 단축키·검색 창으로 그대로 열린다."
NOSCRIPT = "이 화면은 JavaScript 가 있어야 고칠 수 있다 — 메뉴는 저장한 그대로 선다."
NOTE = {"counting": ("progress_activity", "30일 연 날을 세는 중이다 — 고르기와 저장은 된다"),
        "failed": ("report_problem", "30일 연 날을 세지 못했다 — 숫자 없이도 고르기와 저장은 된다")}
DAYS_SR = {"counting": "세는 중", "failed": "못 셌다"}
CUT = "폰 하단 탭은 여기까지 · 아래는 폰 메뉴 시트 바닥"
OFF_TITLE = "꺼진 화면은 칸 수와 폰 하단 탭에서 세지 않는다"
# 첫 화면(이슈 #20010) — 서버와 `web/mymenu.js` 가 같은 글을 쓴다(시험이 짝을 잰다)
HOME_ON = "첫 화면으로"
HOME_OFF = "첫 화면 풀기"
HOME_BADGE = "첫 화면"
HOME_TAIL_ON = "관제소 주소와 홈 화면 앱을 열면 이 화면이 뜬다"
HOME_TAIL_OFF = "행 ⋯ 메뉴의 「첫 화면으로」로 고른다"
# 고르지 않은 첫 화면의 이름 — 「지금」은 이슈 화면으로 합쳤다(#20145 판 2 판단 23). 첫 화면 줄의 `data-home-none` 으로 내려
# `web/mymenu.js` 가 같은 글을 쓴다(글자를 두 곳에 두지 않는다).
HOME_NONE = "이슈(고르지 않음)"
# 「도구 모두」 숨김(이슈 #20252) — 서버와 `web/mymenu.js` 가 같은 글을 쓴다
HIDE_MI = "도구 모두에서 숨기기"
SHOW_BTN = "되살리기"
HIDDEN_NOTE = "「도구 모두」에 안 선다 — 주소·g 단축키·검색 창으로는 그대로 열린다."
HIDDEN_EMPTY = "숨긴 화면이 없다 — 「도구 모두 안」 행의 ⋯ 메뉴에서 「도구 모두에서 숨기기」로 뺀다."
TOOLS_RESET = "기본 차례로"


def _hidden(flag):
    return " hidden" if flag else ""


def _period(st):
    """「연 날: {lo}~{hi′}(30일) 가운데 그 화면을 연 날 수」 — 해가 같으면 hi 는 MM-DD. 셈 시각 칸은 늘 두고 값이 있을 때만 채운다
    (세는 중이 끝나면 JS 가 채운다)."""
    lo, hi = st["lo"], st["hi"]
    hi_s = hi[5:] if lo[:4] == hi[:4] else hi
    at = f" · {ui.esc(st['at'])} 셈" if st["state"] == "ok" and st.get("at") else ""
    return (f'<p class="mm-per">연 날: {ui.esc(lo)}~{ui.esc(hi_s)}({menu_days.WINDOW_DAYS}일) 가운데 그 화면을 연 날 수'
            f'<span class="mm-at">{at}</span></p>')


def _colh(hide=False):
    return f'<span class="mm-colh"{_hidden(hide)}><span class="mm-long">30일 중 연 날</span><span class="mm-short">연 날</span></span>'


def _days_cell(st, p):
    if st["state"] != "ok":
        return f'<span class="mm-days lo">—<span class="srlive">{DAYS_SR[st["state"]]}</span></span>'
    n = st["days"].get(p, 0)
    return f'<span class="mm-days{" lo" if not n else ""}">{n}일</span>'


def _row(p, info, st, home_p="", dflt=None, hid=False):
    """한 화면 행 — 세 목록(내 메뉴·「도구 모두 안」 묶음·숨긴 화면) 어디서든 같은 HTML. `info` 가 None 이면 꺼진 행(콘솔이 모르는
    경로 — 이름 자리에 경로 글자). `home_p` 는 저장된 첫 화면 경로 — 그 행에 「첫 화면」 표지가 서고 행 메뉴 끝 칸이 「첫 화면 풀기」다
    (이슈 #20010). `dflt` 는 기본 자리 `(묶음 경로, 차례)` 다(이슈 #20252 「기본 차례로」). `hid` 면 「도구 모두」에서 숨긴 화면
    표지(`data-hid`)가 선다 — 숨긴 화면 카드의 행과, 숨긴 채 내 메뉴에 고른 행(빼면 숨긴 화면 카드로 간다)."""
    off = info is None
    label, icon_name, gpath, glabel, i = (p, "", None, None, None) if off else info
    days = str(st["days"].get(p, 0)) if st["state"] == "ok" else ""
    home = "" if off else f' data-i="{i}" data-g="{ui.esc(gpath)}" data-gl="{ui.esc(glabel)}"'
    if dflt is not None:
        home += f' data-dg="{ui.esc(dflt[0])}" data-di="{dflt[1]}"'
    if hid:
        home += ' data-hid="1"'
    hide_mi = ("" if off or p in ui.NEVER_HIDE else
               f'<button type="button" class="mi mm-hidemi" data-act="hide">{HIDE_MI}</button>')
    letter = ui.hotkeys().get(p) if ui.hotkeys_on() else None
    lb = ui.esc(label)
    status = ('' if not off else
              f'<span class="mm-st" title="플러그인을 다시 켜면 이 자리로 돌아온다">{ui.icon("pause_circle_outline")}플러그인 꺼짐'
              '<span class="mm-stx"> — 메뉴에 안 선다</span></span>')
    return (f'<li class="mm-row{" off" if off else ""}" data-p="{ui.esc(p)}" data-label="{lb}" data-days="{days}"{home}>'
            f'<span class="mm-hdl" aria-hidden="true" title="끌어서 순서 바꾸기">{ui.icon("drag_indicator")}</span>'
            f'<span class="mm-ic">{ui.icon(icon_name) if icon_name else ""}</span>'
            f'<span class="mm-nm"><span class="mm-lb">{lb}</span>{status}'
            f'<span class="mm-homeb"{_hidden(p != home_p)}>{ui.icon("flag")}{HOME_BADGE}</span></span>'
            f'<kbd class="mm-hk">{"g " + ui.esc(letter) if letter else ""}</kbd>'
            + _days_cell(st, p)
            + f'<button type="button" class="btn sm ghost" data-act="out" aria-label="{lb} 내 메뉴에서 빼기">빼기</button>'
            f'<details class="rowmenu"><summary aria-label="{lb} 옮기기"{ui.tip("옮기기 — 위로·아래로·맨 위로·맨 아래로")}>'
            f'{ui.icon("more_horiz")}</summary><div class="rmenu">{ui.MOVE_ITEMS}'
            f'<button type="button" class="mi mm-homemi" data-act="home">{HOME_OFF if p == home_p else HOME_ON}</button>'
            f'{hide_mi}</div></details>'
            f'<button type="button" class="btn sm ghost" data-act="in" aria-label="{lb} 내 메뉴에 넣기">넣기</button>'
            f'<button type="button" class="btn sm ghost" data-act="show" aria-label="{lb} 도구 모두에 되살리기">{SHOW_BTN}</button></li>')


def _home_line(saved, by_path, home_p):
    """첫 화면 줄(이슈 #20010) — 고른 화면이 서 있으면 그 이름, 아니면 `HOME_NONE`. JS 가 초안대로 다시 쓴다."""
    on = home_p and home_p in saved and home_p in by_path
    name = ui.esc(by_path[home_p][0]) if on else HOME_NONE
    tail = HOME_TAIL_ON if on else HOME_TAIL_OFF
    return (f'<p class="mm-home" data-home-none="{ui.esc(HOME_NONE)}">{ui.icon("flag")}<span>첫 화면 <b class="mm-homen">{name}</b>'
            f'<span class="mm-homet"> — {tail}</span></span></p>')


def _mine_card(saved, by_path, st, home_p="", dflt=None, hide=frozenset()):
    standing = [p for p in saved if p in by_path]
    n_off = len(saved) - len(standing)
    empty = not saved
    note = ""
    if st["state"] in NOTE:
        ic, text = NOTE[st["state"]]
        note = f'<div class="mm-note{" mm-fail" if st["state"] == "failed" else ""}">{ui.icon(ic)}{text}</div>'
    badge_title = f' title="{OFF_TITLE}"' if n_off else ""
    badge = f'{len(standing)}칸' + (f' · 꺼짐 {n_off}' if n_off else "")
    head = (f'<div class="mm-head"><b tabindex="-1">내 메뉴 <span class="badge mm-badge"{badge_title}{_hidden(empty)}>{badge}</span></b>'
            f'{_colh(empty)}</div>')                # 빈 상태 머리는 제목만(시안 render.js) — 열 머리도 배지와 함께 숨는다
    tabs = "".join(f'<li data-pv="{ui.esc(p)}">{ui.icon(by_path[p][1])}<span>{ui.esc(by_path[p][0])}</span></li>'
                   for p in standing[:TAB_SLOTS])
    preview = (f'<div class="mm-tabpv"{_hidden(empty)}><span class="mm-pvl">폰 하단 탭</span>'
               f'<ol aria-label="폰 하단 탭 — 저장하면 이렇게 선다">{tabs}'
               f'<li class="mm-mn">{ui.icon("menu")}<span>메뉴</span></li></ol></div>')
    rows, shown = [], 0
    for p in saved:
        on = p in by_path
        if on and shown == TAB_SLOTS and len(standing) > TAB_SLOTS:     # 다섯째 서는 행 바로 앞(꺼진 행은 세지 않는다)
            rows.append(f'<li class="mm-cut" aria-hidden="true">{CUT}</li>')
        shown += on
        rows.append(_row(p, by_path.get(p), st, home_p, (dflt or {}).get(p), p in hide and p in by_path))
    lst = f'<ol class="mm-list" data-list="mine" aria-label="내 메뉴 — 순서대로"{_hidden(empty)}>{"".join(rows)}</ol>'
    nav = "·".join(label for _p, label, _i in ui.NAV)
    blank = (f'<div class="mm-empty"{_hidden(not empty)}>'
             f'<p data-when="fresh"{_hidden(bool(saved))}>아직 고른 화면이 없다. 메뉴는 기본 모양 그대로다.</p>'
             f'<p data-when="cleared"{_hidden(not saved)}>고른 화면이 없다. 이대로 저장하면 메뉴가 기본 모양으로 돌아간다 — '
             f'폰 하단 탭은 {ui.esc(nav)}이 된다.</p><div class="mm-sug"></div></div>')
    foot = (f'<div class="mm-cfoot"{_hidden(empty)}>'
            '<button type="button" class="btn sm ghost mm-quiet" data-act="clear">모두 빼기</button></div>')
    return (f'<div class="card mm-card" data-card="mine">{note}{head}{preview}{_home_line(saved, by_path, home_p)}'
            f'{lst}{blank}{foot}</div>')


def _rest_card(saved, groups, st, hide=frozenset(), dflt=None, at_default=True):
    """「도구 모두 안」 — 사람 차례의 묶음마다 목록 하나(이슈 #20252 — 끌기·⋯ 옮기기·숨기기). 숨긴 화면은 `_hidden_card` 로 간다.
    `dflt` 는 경로 → 기본 자리, `at_default` 면 「기본 차례로」 단추가 숨는다(JS 가 초안대로 다시 켠다)."""
    chosen = set(saved)
    dflt = dflt or {}
    body, total = [], 0
    for gpath, glabel, _gic, items in groups:
        rest = [(p, (lb, ic, gpath, glabel, i)) for i, (p, lb, ic) in items if p not in chosen and p not in hide]
        total += len(rest)
        name = ui.esc(f"{glabel} 묶음")
        body.append(f'<div class="mm-gsub"{_hidden(not rest)}>{name}</div>'
                    f'<ul class="mm-list" data-group="{ui.esc(gpath)}" data-gl="{ui.esc(glabel)}" aria-label="{name}"{_hidden(not rest)}>'
                    + "".join(_row(p, info, st, dflt=dflt.get(p)) for p, info in rest) + "</ul>")
    head = f'<div class="mm-head"><b>도구 모두 안 <span class="badge mm-badge">{total}칸</span></b>{_colh()}</div>'
    foot = (f'<div class="mm-cfoot mm-tfoot"{_hidden(at_default)}>'
            f'<button type="button" class="btn sm ghost mm-quiet" data-act="tools-reset">{TOOLS_RESET}</button></div>')
    return f'<div class="card mm-card" data-card="rest">{head}{"".join(body)}{foot}</div>'


def _hidden_card(saved, groups, st, hide, dflt):
    """「숨긴 화면」(이슈 #20252) — 사람이 「도구 모두」에서 숨긴 화면. 행의 「되살리기」가 제 묶음 자리로 돌려놓는다. 숨겼어도
    내 메뉴에 고른 화면은 내 메뉴에 선다(여기 안 선다)."""
    chosen = set(saved)
    rows = [(p, (lb, ic, gpath, glabel, i)) for gpath, glabel, _gic, items in groups
            for i, (p, lb, ic) in items if p in hide and p not in chosen]
    n = len(rows)
    head = f'<div class="mm-head"><b>숨긴 화면 <span class="badge mm-hbadge">{n}칸</span></b></div>'
    return (f'<div class="card mm-card" data-card="hidden">{head}<p class="mm-hnote">{HIDDEN_NOTE}</p>'
            f'<p class="mm-hempty"{_hidden(bool(n))}>{HIDDEN_EMPTY}</p>'
            f'<ul class="mm-list" data-list="hidden" aria-label="숨긴 화면"{_hidden(not n)}>'
            + "".join(_row(p, info, st, dflt=dflt.get(p), hid=True) for p, info in rows) + "</ul></div>")


def _save_bar(token):
    return ('<div class="mm-bar">'
            f'<div class="mm-err" role="alert" hidden>{ui.icon("report_problem")}<span class="mm-errt"></span></div>'
            '<span class="mm-stat" aria-live="polite">저장한 그대로</span>'
            '<button type="button" class="btn sm ghost" data-act="revert" hidden>바꾼 것 버리기</button>'
            f'<form class="mm-save" method="post" action="{ui.base()}{SAVE_PATH}">{ui.hidden("token", token)}'
            '<button type="submit" class="btn sm" data-act="save" disabled>저장</button></form></div>')


def _toast(query):
    saved = (query.get("saved") or [""])[0]
    if saved == "1" and mymenu._PREV is not None:
        prev = ui.esc(json.dumps(list(mymenu._PREV), ensure_ascii=False))
        # 직전 저장이 「도구 모두」를 바꿨을 때만 그 전 값을 싣는다(이슈 #20252 — 빈 글은 「행이 없었다」, 되돌리기가 지운다)
        tools = ("" if mymenu._PREV_TOOLS is mymenu.KEEP
                 else f' data-prev-tools="{ui.esc(mymenu._PREV_TOOLS)}"')
        return (f'<div class="toast mm-toast" role="status" data-prev="{prev}" data-prev-home="{ui.esc(mymenu._PREV_HOME)}"{tools}>'
                '<span>내 메뉴를 저장했다</span>'
                '<button type="button" data-act="undo">되돌리기</button></div>')
    if saved == "undo":
        return '<div class="toast mm-toast" role="status" data-ms="4000"><span>되돌렸다 — 저장 전 메뉴</span></div>'
    return ""


def render_page(token, query, log_path):
    """고치기 화면 한 장. `query` 는 `parse_qs` 꼴. 팀 모드에서는 부르지 않는다(콘솔이 404 로 가른다)."""
    st = menu_days.state(log_path)
    saved = list(ui.first_tier())
    # 첫 화면 규칙은 `ui.home_path` 와 같다 — 걷힌 화면(옛 「지금」 `/`)은 첫 화면이 아니다(#20145 판 2)
    home_p = ui._HOME if ui._HOME in saved and ui._HOME not in mymenu.RETIRED else ""
    # 모집단 차례 `i` 는 묶음을 건너 이어 센다 — 빼기가 행을 제 묶음 안 제자리로 돌려놓는 열쇠다. 차례는 사람이 고친 「도구 모두」
    # 차례(`ui.tools_groups`, 이슈 #20252)이고, 기본 자리(`data-dg`·`data-di`)는 지금 묶음 차례(`ui.menu_groups`)다.
    # 첫 단계로 못 고르는 화면(`ui.NO_FIRST_TIER`, 이슈 #2417 판단 3)은 후보에서 뺀다 — 「도구 모두」 전용이다.
    def number(groups):
        out, n = [], 0
        for gpath, glabel, gic, items in groups:
            items = [x for x in items if x[0] not in ui.NO_FIRST_TIER]
            out.append((gpath, glabel, gic, list(enumerate(items, start=n))))
            n += len(items)
        return out
    flat, base = number(ui.tools_groups()), number(ui.menu_groups())
    by_path = {p: (lb, ic, gpath, glabel, i) for gpath, glabel, _gic, items in flat for i, (p, lb, ic) in items}
    dflt = {p: (gpath, i) for gpath, _gl, _gic, items in base for i, (p, _lb, _ic) in items}
    hide = set(ui.tools_hidden()) & set(by_path)
    # 행이 없는 저장된 숨김(사이트가 숨긴 화면·꺼진 플러그인 화면) — 다음 저장이 떨어뜨리지 않게 뿌리에 싣는다
    keep = sorted(set(ui.tools_hidden()) - set(by_path))
    at_default = all(by_path[p][2] == g and by_path[p][4] == i for p, (g, i) in dflt.items() if p in by_path)
    root = (f'<section class="mm" data-state="{ui.esc(st["state"])}" '
            f'data-saved="{ui.esc(json.dumps(saved, ensure_ascii=False))}" data-home="{ui.esc(home_p)}" '
            f'data-sug-min="{SUGGEST_MIN}" data-hide-keep="{ui.esc(json.dumps(keep, ensure_ascii=False))}" '
            f'data-days-url="{ui.base()}{DAYS_PATH}">')
    body = (f'<style>{ui.MYMENU_CSS}</style>' + root
            + f'<div class="crumbs"><a href="{ui.base()}/settings">설정</a></div>'
            f'<p class="mm-lead"><span class="mm-long">{LEAD_LONG}</span>{LEAD_SHORT}</p>'
            f'<noscript><p class="mm-nojs">{NOSCRIPT}</p></noscript>'
            + _period(st)
            + _mine_card(saved, by_path, st, home_p, dflt, hide)
            + _rest_card(saved, flat, st, hide, dflt, at_default)
            + _hidden_card(saved, flat, st, hide, dflt)
            + _save_bar(token)
            + "</section>" + _toast(query)
            # 행 메뉴 스크립트가 먼저 — 화면 스크립트가 그 `window._reorder.sync` 고리를 심는다(토스트 뒤라 토스트도 집는다)
            + f"<script>{ui.ROWMENU_JS}</script><script>{ui.MYMENU_JS}</script>")
    return ui.page("내 메뉴", body, active=PATH if ui.folded() else "/settings")


def handle_save(form):
    """저장 요청 한 건 → `(상태, 글)`. `form` 은 `parse_qs` 꼴(값은 목록). `p` 는 차례 있는 반복 필드, `n` 은 그 수다 —
    `n` 이 없거나 숫자가 아니거나 `len(p)` 와 다르면 목록 꼴이 깨진 것이라 한 행도 안 쓰고 400 이다(설계 6.8).
    `home` 은 첫 화면 한 칸(빈 값은 고르지 않음, 이슈 #20010). `tools` 는 「도구 모두」 차례와 숨김 JSON 한 칸(이슈 #20252) — 칸이 없으면
    그대로, 빈 글이면 행을 지워 기본 차례로, 깨진 JSON 은 400.
    저장 규칙은 `mymenu.save` 가 쥔다: 거절은 `ValueError`(400 + 이유 한 줄), DB 오류는 500 「DB 오류」."""
    p = list(form.get("p") or [])
    n = (form.get("n") or [""])[0]
    home = (form.get("home") or [None])[0]      # 첫 화면(이슈 #20010) — 칸이 없으면 None(지금 첫 화면을 남는 대로 둔다)
    traw = (form.get("tools") or [None])[0]
    if traw is None:
        tools = mymenu.KEEP
    elif not traw:
        tools = None
    else:
        try:
            tools = json.loads(traw)
        except ValueError:
            return 400, "「도구 모두」 꼴이 깨졌다"
    # 길이 상한 먼저 — 4300 자리를 넘는 숫자 글은 int() 가 ValueError 를 낸다(try 밖이라 500)
    if not n.isascii() or not n.isdigit() or len(n) > 6 or int(n) != len(p):
        return 400, "목록 수가 맞지 않는다"
    try:
        conn = tracker.connect()
        try:
            mymenu.save(conn, p, home, tools)
        finally:
            conn.close()
    except ValueError as e:
        return 400, str(e)
    except sqlite3.Error:
        return 500, "DB 오류"
    return 200, "ok"


def days_json(log_path):
    """30일 연 날 셈 JSON 몸 — `menu_days.state` 에서 `err` 를 뺀다(오류 글을 밖에 내지 않는다)."""
    st = menu_days.state(log_path)
    return {k: st[k] for k in ("state", "days", "lo", "hi", "at")}
