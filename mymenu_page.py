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
묶음 끝을 넘으면 옆 묶음으로 간다. ⋯ 의 「도구 모두에서 숨기기」는 행을 「숨긴 화면」 카드로 옮기고
그 카드의 「되살리기」가 제 묶음 자리로 돌려놓는다. 행의 `data-g`·`data-i` 는 사람 차례의 묶음과 자리, `data-dg`·`data-di` 는
기본 자리다(「기본 차례로」). 저장은 내 메뉴와 같은 요청의 `tools` 칸(JSON — 바뀌었을 때만 싣고, 기본 차례에 숨김이 없으면 빈 글로
행을 지운다). 사이트가 숨긴 화면(`[menu] hide`)은 모집단에 없어 이 화면에 서지 않는다.

묶음 고치기(이슈 #20514)는 같은 카드의 묶음 머리에서 한다. 묶음 하나는 상자 `div.mm-grp[data-group-box=<열쇠>]` 이고 머리(`.mm-ghead` — 이름 단추
「X 묶음」, 공장 이름·「새 묶음」 단서, 셈 「n칸 · 그 밖 내 메뉴 m · 숨김 h」, 묶음 메뉴 ⋯)와 목록 `ul[data-group]` 과 놓을 자리 줄 `.mm-gempty` 를 든다.
빈 묶음도 머리와 줄로 선다(`ul` 만 숨는다). 지운 묶음은 상자가 없고 뿌리 `data-ggone` 이 든다. 뿌리는 저장된 묶음 이름(`data-gnames`)·지운 묶음·공장 묶음
(`data-gfactory`, 열쇠 → 이름, 공장 차례)·상자가 없는 저장값(`data-gkeep` — 사이트가 숨긴 묶음의 이름·지움·차례, `data-hide-keep` 과 같은 뜻)·상한
(`data-group-max`)을 싣는다. 팀에 이어진 화면은 지운 공장 묶음의 팀 속성(`data-gteam`, 열쇠 → 속성)도 실어 되살린 상자에 단다. 새 묶음 상자는 `<template class="mm-gtpl">`(같은 그리는 함수, `{k}` 열쇠·`{n}` 이름 자리표시자)를 화면 스크립트가 복제한다. `at_default`
(「기본 차례로」와 「내 묶음은 쉰다」 알림의 조건)는 묶음 열쇠 차례·이름이 공장 꼴이고 화면 자리가 기본일 때만 참이다.

화면 스크립트 쪽(이슈 #20514): 행 메뉴 「다른 묶음으로」는 같은 팝오버 안에서 둘째 층(`.rmenu.mm-l2on`)으로 갈아 끼우고 Esc 는 한 층씩이다. 빈 묶음은 상자 전체가
끌어 놓을 자리라 끄는 동안 아래가 밀리지 않는다. 터치는 묶음 머리를 500ms 눌러도 묶음 메뉴가 열린다(8px 넘게 움직이면 취소). 이름 규칙은 `tests/group_name_cases.json` 표를
서버(`mymenu.norm_group`)와 함께 읽고, 브라우저로만 보이는 것은 `tests/live/menu-groups.mjs` 가 잰다.

30일 연 날은 `menu_days.state` 의 세 상태(`ok`·`counting`·`failed`)를 그대로 그린다 — 요청 길에서 로그를 훑지 않는다."""
import json
import sqlite3

import factory_basket
import factory_view
import menu_days
import mymenu
import teamnames_view
import tracker
import ui

PATH = "/settings/menu"
SAVE_PATH = "/settings/menu/save"
DAYS_PATH = "/settings/menu/days"
SUGGEST_MIN = 23        # 시작 제안 문턱 — 30일 중 23일 이상(판단 16·61, #1213 설계 3.2). JS 는 뿌리 `data-sug-min` 으로 읽는다
TAB_SLOTS = 4           # 폰 하단 탭에 서는 고른 칸 수(판단 26) — 넷째 뒤 점선·미리보기 줄

LEAD_LONG = "고른 화면이 고른 순서대로 메뉴 맨 위에 선다. 나머지는 「도구 모두」 아래에 묶음별로 접힌다 — 그 차례와 숨김과 <a href=\"#mm-tools\">묶음</a>도 여기서 고친다. "
LEAD_SHORT = "빼도 지워지지 않는다 — 주소·g 단축키·검색 창으로 그대로 열린다."
# 이름 바꾸기(이슈 #20485 판단 2·23) — 소개 글 맨 앞. 좁은 폭에서도 서는 첫 문장이다
LEAD_NAMES = "<b>화면 이름은 누르면 바꾼다.</b> 바꾼 이름은 업데이트 뒤에도 남는다. "
NOSCRIPT = "이 화면은 JavaScript 가 있어야 고칠 수 있다 — 메뉴는 저장한 그대로 선다."
NOTE = {"counting": ("progress_activity", "30일 연 날을 세는 중이다 — 고르기와 저장은 된다"),
        "failed": ("report_problem", "30일 연 날을 세지 못했다 — 숫자 없이도 고르기와 저장은 된다")}
DAYS_SR = {"counting": "세는 중", "failed": "못 셌다"}
# 끊는 줄 둘(이슈 #20485 판단 58) — 첫째는 하단 탭 넷 뒤(뒤에 시트 바닥 넷의 이름이 붙는다), 둘째는 시트 바닥 넷 뒤.
# `web/mymenu.js` 가 같은 글을 쓴다(시험이 짝을 잰다)
CUT = "폰 하단 탭은 여기까지 · 메뉴 시트 맨 아래 줄: "
CUT_TOP = "여기부터 메뉴 시트에서 그 위 줄"
# 이름 자리 글(이슈 #20485) — `.mm-orig` 줄과 행 메뉴
NAME_FAC = "공장 이름 "
NAME_SAME = "공장 이름 그대로"
NAME_AUTO = "저절로 · 이슈 뒤"
NAME_SEC = "조수 단추는 남는다"
RENAME_MI = "이름 바꾸기"
UNNAME_MI = "공장 이름으로"
TNAME_MI = "팀 이름으로"
AUTO_IN = "내 메뉴 끝에 넣기"
AUTO_HIDE = "숨기기"
NOFIRST_TITLE = "첫 단(내 메뉴)에 못 넣는다 — 눌러서 까닭 보기"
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
TOOLS_RESET_TITLE = "묶음 차례·이름·새 묶음·지운 묶음과 화면 소속·묶음 안 차례를 공장 꼴로 돌린다 — 화면 이름과 숨긴 화면은 그대로"
# 묶음 고치기(이슈 #20514) — 서버와 `web/mymenu.js` 가 같은 글을 쓴다(시험이 짝을 잰다). 이름 낱말은 「묶음」·「공장 이름」이다
GROUP_WORD = "묶음"
GINTRO = "묶음은 이 관제소에 저장돼 폰과 데스크톱에 같이 선다. 묶음 이름은 누르면 바꾸고, 차례·지우기는 묶음 ⋯ 메뉴에서 한다."
GNEW_TAG = "새 묶음"
GROUP_MI = (("grename", "묶음 이름 바꾸기"), ("gunname", UNNAME_MI), ("gup", "묶음 위로"), ("gdown", "묶음 아래로"), ("gdel", "묶음 지우기"))
GADD = "묶음 더하기"
SUB_MI = "다른 묶음으로"
GFULL = "묶음은 {max}개까지 둔다"
GONE_ONE = "묶음이 하나뿐이라 지울 수 없다"
GONE_NONE = "든 화면이 없다"
GONE_UNDO = " — 저장 전에는 「바꾼 것 버리기」로 돌린다"
GEMPTY_NONE = "빈 묶음 — 행 메뉴의 「다른 묶음으로」나 끌기로 화면을 넣는다. 빈 묶음은 메뉴에 안 선다."
GEMPTY_AWAY = "이 묶음은 도구 모두에 안 선다"
RESTNOTE = "다 빼면 기본 모양이라 내 묶음은 쉰다(지우지 않는다)"
RESTNOTE_EMPTY = "내 묶음은 쉰다(지우지 않는다) — 화면 이름은 내 이름 그대로 선다."
LOSS_NEW, LOSS_REN, LOSS_GONE, LOSS_TAIL = "내가 만든 묶음", "바꾼 이름", "지운 묶음", "공장 꼴로 돌아간다"


def _hidden(flag):
    return " hidden" if flag else ""


def _j(value):
    return json.dumps(value, ensure_ascii=False)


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


class _Names:
    """한 장을 그리는 동안의 이름 사정(이슈 #20485) — 행마다 다시 셈하지 않는다. `fac` 공장 이름(경로 → 이름), `tabs` 내 짧은 이름,
    `slots` 하단 탭 칸(서는 내 메뉴 앞 넷), `dup` 겹침 띠에 든 행, `plain` 그 가운데 내 이름이 없는 쪽(「공장 이름 그대로」),
    `keep` 공장값으로 담기 몫(`_keeping`, 경로 → (구획, 이름 곁 글)). `team` 은 팀 사정(`teamnames_view.context`), `own` 은 내 이름(경로 → 이름)이다 —
    행에 서는 이름은 팀 이름일 수 있다(이슈 #20622)."""

    def __init__(self, fac=None, tabs=None, slots=(), dup=(), plain=(), keep=None, team=None, own=None):
        self.fac, self.tabs, self.keep = fac or {}, tabs or {}, keep or {}
        self.slots, self.dup, self.plain = set(slots), set(dup), set(plain)
        self.team, self.own = team, own or {}

    def seat(self, p):
        return teamnames_view.seat(self.team, "name", p, self.own.get(p, ""))


_NO_NAMES = _Names()


def _orig(text, more=""):
    return f'<span class="mm-orig{more}">{ui.esc(text)}</span>'


def _keeping(names, groups):
    """공장값으로 담기 몫(이슈 #20509) — `({경로: (⋯ 구획, 이름 곁 글)}, {묶음 열쇠: 같은 꼴})`. 발행하는 관제소에만 있고, DB 오류면 이 몫 없이
    화면이 선다. 새 묶음은 공장 이름이 없어 구획이 빈 글이고 그런 것은 싣지 않는다."""
    if not factory_basket.publisher():
        return {}, {}
    try:
        conn = tracker.connect()
        try:
            ctx = factory_view.context(conn, {})
            out = [{k: (factory_view.part(ctx, conn, kind, k), factory_view.mark(ctx, conn, kind, k)) for k in keys}
                   for kind, keys in (("name", names), ("group", groups))]
        finally:
            conn.close()
    except sqlite3.Error:
        return {}, {}
    return tuple({k: v for k, v in x.items() if v[0]} for x in out)


def _keep_mi(sec):
    """⋯ 끝의 가름선과 공장값 구획 — 접힌 구획이면 가름선도 접힌다(화면 스크립트 `facFold` 가 함께 편다)."""
    same = _hidden(sec.startswith('<div class="fac-mi" data-same'))
    return f"<hr{same}>{sec}" if sec else ""


def _keep_attr(fb):
    return f' data-fb="{ui.esc(fb)}"' if fb else ""


AUTO_P = {p: after for after, p in ui.AUTO_ROWS}             # 저절로 서는 화면 → 그 앞 화면(대화는 이슈 #20544 판단 2)
_AUTO_UNSEEN = "접힌 「도구 모두」 안에서는 수와 경고 표지가 안 보여서다"
AUTO_WHY = {ui.FIELD_AFTER[1]: f"{_AUTO_UNSEEN}(#20243)", ui.TALK_AFTER[1]: f"{_AUTO_UNSEEN}(#20544)",
            ui.THOUGHTS_AFTER[1]: "접힌 「도구 모두」 안에 두면 잊기 쉬워서다(#20744)"}


def _after_word(path):
    """저절로 서는 `path` 의 앞 화면을 부르는 짧은 말 — 행 아래 줄과 읽어 주는 글. 화면 스크립트에는 `data-auto-at` 으로 넘긴다."""
    return "회의록" if AUTO_P[path] == ui.THOUGHTS_AFTER[0] else "이슈"


def _auto_why(nx, path):
    """저절로 행 메뉴 머리의 까닭(판단 63) — 앞 화면과 저절로 선 화면은 지금 메뉴 이름으로 말한다."""
    after = AUTO_P[path]
    a = ui.screen_name(after, nx.fac.get(after, after))
    n = ui.screen_name(path, nx.fac.get(path, path))
    return (f"저절로 선 자리 — 내 메뉴에 「{a}」{mymenu._iga(a)} 있으면 「{n}」{mymenu._iga(n)} 그 바로 뒤에 선다. "
            f"{AUTO_WHY[path]}")


def _does(locked):
    """이름 단추의 읽기 이름 끝과 닫는 따옴표 — 잠긴 이름은 칸 대신 까닭 줄을 여닫는다."""
    return '까닭 보기" aria-expanded="false"' if locked else '이름 바꾸기"'


def _name_mi(label, f, s, sec, pre="", word=RENAME_MI):
    """⋯ 의 이름 구획 — 머리, 「공장 이름 X」, 이름 바꾸기, (팀 이름으로), 공장 이름으로. `f` 는 공장 이름(새 묶음은 빈 글), `s` 는 팀 사정
    (`teamnames_view.Seat`, 팀 밖이면 None), `sec` 는 공장값 구획, `pre` 는 묶음 머리의 `g` 다. 「~ 이름으로」는 누르면 설 이름을 단다 — 팀 이름이 공장
    이름과 같으면 「팀 이름으로」 하나만 서고, 잠긴 이름은 바꾸기가 꺼지고 까닭이 선다(이슈 #20622). 팀 값이 있거나 관리자인 행은 이 항목들을
    늘 그리고 `hidden` 으로 가른다 — 걸고 푼 뒤 화면 스크립트가 바꿔 세운다."""
    ren = bool(f) and label != f
    locked, wins = s is not None and s.locked, s is not None and s.wins
    back = ren and not (wins and s.team == f)                  # 「공장 이름」이 「팀 이름」과 다른 말일 때
    head = me = why = tname = ""
    if s is not None:
        lays = [f"팀 이름 {s.team}"] if wins and not s.admin and s.team != label else []
        head = " · ".join(lays + [NAME_FAC + f] * back)
        if s.admin or sec:                                     # 닿는 곳이 다른 구획이 밑에 설 때만 — 공장값 구획이 접혀 있으면 머리도 접힌다
            me = f'<p class="tm-mh mm-meh"{_hidden(not s.admin and " data-same" in sec[:40])}>{teamnames_view.ME}</p>'
        if s.row or s.admin:
            why = f'<span class="mi-why mm-lockwhy"{_hidden(not locked)}>{teamnames_view.LOCKED}</span>'
            tname = f'<button type="button" class="mi" data-act="{pre}tname"{_hidden(not wins)}>{TNAME_MI}</button>'
    off = ' aria-disabled="true"' if locked else ""
    return (f'{me}<span class="mi-head"{_hidden(not (head if s is not None else ren))}>{ui.esc(head or NAME_FAC + f)}</span>'
            f'<button type="button" class="mi" data-act="{pre}rename"{off}>{word}</button>{why}{tname}'
            f'<button type="button" class="mi" data-act="{pre}unname"{_hidden(locked or not back)}>{UNNAME_MI}</button>')


def _name_parts(p, label, nx, auto):
    """이름 단추 한 개와 행 메뉴 끝 이름 칸(이슈 #20485). 아래 줄(`.mm-orig`)은 지금 자리로 정해지는 것만 서고, 기술지원·조수의 줄은
    늘 그려 두고 CSS 가 저절로 행·숨긴 화면 카드에서만 보인다 — 화면 스크립트가 행을 옮겨도 줄이 따라간다. 팀 값이 있으면 줄 맨 앞에 표지가 서고
    (이슈 #20622), 내 이름이 이기는 동안 공장 이름은 ⋯ 가 든다."""
    f = nx.fac.get(p) or label
    ren = label != f
    tab = nx.tabs.get(p, "")
    sec, fb = nx.keep.get(p, ("", ""))
    s = nx.seat(p)
    locked = s is not None and s.locked
    tm, said = s.mark() if s is not None else ("", "")
    subs, aria = [tm] * bool(tm), [label] + [said] * bool(tm)
    if ren and not (tm and s.wins):
        subs.append(_orig(NAME_FAC + f, " mm-ofac" * bool(tm)))
        aria.append(NAME_FAC + f)
    if fb:                                          # 담았다·올렸다(이슈 #20509) — 단추 안이라 링크 없이 글만
        subs.append(f'<span class="mm-orig mm-fb">{ui.esc(fb)}</span>')
        aria.append(fb)
    if p in nx.slots:
        t = ui.tab_name(p, f)
        if t != label:
            subs.append(_orig(f"하단 탭 「{t}」", " mm-otab" * bool(tm)))
            aria.append(f"하단 탭에서는 {t}")
    elif tab and not locked:                        # 잠긴 화면의 짧은 이름은 쉰다. 결정 20485.23 — 앞 넷 밖으로 밀린 짧은 이름은 남아 있다
        subs.append(_orig(f"하단 탭에 들면 「{tab}」", " mm-otab" * bool(tm)))
        aria.append(f"하단 탭에 들면 {tab}")
    if p in AUTO_P:
        subs.append(f'<span class="mm-autol">{_orig(NAME_AUTO.replace("이슈", _after_word(p)))}</span>')
    if auto:
        aria.append(f"저절로 {_after_word(p)} 뒤에 선다")
    if p == ui.SECRETARY_PATH:
        subs.append(f'<span class="mm-secn">{_orig(NAME_SEC)}</span>')
    if p in nx.plain:
        subs.append(_orig(NAME_SAME))
    btn = (f'<button type="button" class="mm-lb" data-act="rename" aria-label="{ui.esc(", ".join(aria))} — {_does(locked)} data-nav-main>'
           f'<span class="t">{ui.esc(label)}</span><span class="pen">{ui.icon("edit")}</span>'
           f'<span class="sub">{"".join(subs)}</span></button>')
    return f, btn, "<hr>" + _name_mi(label, f, s, sec) + (s.section() if s is not None else "") + _keep_mi(sec), s.attrs() if s is not None else ""


def _row(p, info, st, home_p="", dflt=None, hid=False, nx=_NO_NAMES, auto=False):
    """한 화면 행 — 세 목록(내 메뉴·「도구 모두 안」 묶음·숨긴 화면) 어디서든 같은 HTML. `info` 가 None 이면 꺼진 행(콘솔이 모르는
    경로 — 이름 자리에 경로 글자, 단추가 아니다). `home_p` 는 저장된 첫 화면 경로 — 그 행에 「첫 화면」 표지가 서고 행 메뉴 끝 칸이
    「첫 화면 풀기」다(이슈 #20010). `dflt` 는 기본 자리 `(묶음 경로, 차례)` 다(이슈 #20252 「기본 차례로」). `hid` 면 「도구 모두」에서
    숨긴 화면 표지(`data-hid`)가 선다 — 숨긴 화면 카드의 행과, 숨긴 채 내 메뉴에 고른 행(빼면 숨긴 화면 카드로 간다).

    이름(이슈 #20485): 이름 글자는 단추(`.mm-lb`, 판단 2)이고 `data-label`(지금 이름)·`data-fl`(공장 이름)·`data-tab`(내 짧은 이름)·
    `data-tl`(공장 짧은 이름)을 단다. 첫 단에 못 넣는 화면(`ui.NO_FIRST_TIER`)은 `data-nofirst` 와 꺼진 「넣기」(판단 65), `auto` 면
    저절로 선 기술지원·대화 행(`mm-auto`, 판단 63)이다. 그 두 행은 어디서든 저절로 행 몫(까닭·「내 메뉴 끝에 넣기」·「숨기기」)을
    `.mm-am` 으로 함께 그려 두고 CSS 가 `.mm-auto` 일 때만 보인다 — 저절로 서고 풀리는 것은 화면 스크립트가 클래스로 가른다."""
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
    # 「다른 묶음으로」(이슈 #20514 판단 44) — 화면 스크립트가 같은 메뉴 안의 둘째 층(묶음 목록)을 연다. 「도구 모두 안」 행에서만 보인다(CSS)
    sub_mi = "" if off else f'<button type="button" class="mi mm-submi" data-act="sub">{SUB_MI}<span class="mi-end">{ui.icon("chevron_right")}</span></button>'
    letter = ui.hotkeys().get(p) if ui.hotkeys_on() else None
    lb = ui.esc(label)
    status = ('' if not off else
              f'<span class="mm-st" title="플러그인을 다시 켜면 이 자리로 돌아온다">{ui.icon("pause_circle_outline")}플러그인 꺼짐'
              '<span class="mm-stx"> — 메뉴에 안 선다</span></span>')
    nofirst = not off and p in ui.NO_FIRST_TIER
    names = f' data-tab="{ui.esc(nx.tabs.get(p, ""))}" data-tl="{ui.esc(ui.tab_label(p, ""))}"'
    if off:
        name_btn, name_mi = f'<span class="mm-lb">{lb}</span>', ""
    else:
        f, name_btn, name_mi, tattrs = _name_parts(p, label, nx, auto)
        names = f' data-fl="{ui.esc(f)}"' + names + _keep_attr(nx.keep.get(p, ("", ""))[1]) + tattrs
    if nofirst:
        names += ' data-nofirst="1"'
    if auto:
        names += ' data-auto="1"'
    am = ""
    if not off and p in AUTO_P:
        am = (f'<button type="button" class="btn sm ghost mm-am" data-act="fhide" aria-label="{lb} 숨기기 — 메뉴 어디에도 안 선다" '
              f'title="숨기면 레일·메뉴 시트·도구 모두 어디에도 안 선다 — 숨긴 화면에서 되살린다">{AUTO_HIDE}</button>')
        am_mi = (f'<span class="mi-why mm-am">{ui.esc(_auto_why(nx, p))}</span><hr class="mm-am">'
                 f'<button type="button" class="mi mm-am" data-act="fin">{AUTO_IN}</button>'
                 f'<button type="button" class="mi mm-am" data-act="fhide">{AUTO_HIDE}</button>')
    else:
        am_mi = ""
    cls = "mm-row" + (" off" if off else "") + (" mm-auto" if auto else "") + (" mm-dup" if p in nx.dup else "")
    put_in = (f'<button type="button" class="btn sm ghost" data-act="why" aria-disabled="true" aria-expanded="false" '
              f'aria-label="{lb} 내 메뉴에 넣기 — 못 넣는다, 까닭 보기" title="{NOFIRST_TITLE}">넣기</button>' if nofirst else
              f'<button type="button" class="btn sm ghost" data-act="in" aria-label="{lb} 내 메뉴에 넣기">넣기</button>')
    return (f'<li class="{cls}" data-p="{ui.esc(p)}" data-label="{lb}"{names} data-days="{days}"{home} data-nav-item>'
            f'<span class="mm-hdl" aria-hidden="true" title="끌어서 순서 바꾸기">{ui.icon("drag_indicator")}</span>'
            f'<span class="mm-ic">{ui.icon(icon_name) if icon_name else ""}</span>'
            f'<span class="mm-nm">{name_btn}{status}'
            f'<span class="mm-homeb"{_hidden(p != home_p)}>{ui.icon("home")}{HOME_BADGE}</span></span>'
            f'<kbd class="mm-hk">{"g " + ui.esc(letter) if letter else ""}</kbd>'
            + _days_cell(st, p)
            + f'<button type="button" class="btn sm ghost" data-act="out" aria-label="{lb} 내 메뉴에서 빼기">빼기</button>{am}'
            f'<details class="rowmenu"><summary aria-label="{lb} 옮기기"{ui.tip("옮기기 — 위로·아래로·맨 위로·맨 아래로")}>'
            f'{ui.icon("more_horiz")}</summary><div class="rmenu">{am_mi}{ui.MOVE_ITEMS}'
            f'<button type="button" class="mi mm-homemi" data-act="home">{HOME_OFF if p == home_p else HOME_ON}</button>'
            f'{sub_mi}{hide_mi}{name_mi}</div></details>'
            + put_in
            + f'<button type="button" class="btn sm ghost" data-act="show" aria-label="{lb} 도구 모두에 되살리기">{SHOW_BTN}</button></li>')


def _home_line(saved, by_path, home_p):
    """첫 화면 줄(이슈 #20010) — 고른 화면이 서 있으면 그 이름, 아니면 `HOME_NONE`. JS 가 초안대로 다시 쓴다."""
    on = home_p and home_p in saved and home_p in by_path
    name = ui.esc(by_path[home_p][0]) if on else HOME_NONE
    tail = HOME_TAIL_ON if on else HOME_TAIL_OFF
    return (f'<p class="mm-home" data-home-none="{ui.esc(HOME_NONE)}">{ui.icon("home")}<span>첫 화면 <b class="mm-homen">{name}</b>'
            f'<span class="mm-homet"> — {tail}</span></span></p>')


def _mine_card(saved, by_path, st, home_p="", dflt=None, hide=frozenset(), nx=_NO_NAMES, auto=(), at_default=True):
    """「내 메뉴」 카드. `auto` 는 저절로 서는 화면들(`ui.AUTO_ROWS`, 서는 차례) — 제 앞 화면 행 바로 뒤에 저절로 행으로 선다(판단 63). 셈·하단 탭
    미리보기에 들지 않고 배지가 「n칸 · 저절로 2」처럼 수를 말한다. 끊는 줄 둘(판단 58)은 하단 탭 넷 뒤(시트 바닥 넷의 이름)와 시트 바닥 넷 뒤다 — 시트 바닥 넷은 하단 탭 넷을 뺀
    시트 차례 앞 넷이고 저절로 행도 든다(`web/sheet.js` `menuHtml` 과 같은 셈). `at_default` 가 거짓이면(내 묶음이 공장 꼴과 다르다) 「모두 빼기」
    옆과 빈 상태 글에 「내 묶음은 쉰다」 알림이 선다(이슈 #20514 판단 47 — 결과에서야 알게 하지 않는다)."""
    standing = [p for p in saved if p in by_path]
    n_off = len(saved) - len(standing)
    empty = not saved
    seq = []                                        # (경로, 저절로 행인가) — 그리는 차례
    for p in saved:
        seq.append((p, False))
        seq += [(x, True) for x in auto if AUTO_P[x] == p]
    picks = [p for p, a in seq if a or p in by_path]
    front = standing[:TAB_SLOTS]
    rest = [p for p in picks if p not in front]
    foot, top = rest[:TAB_SLOTS], rest[TAB_SLOTS:]
    note = ""
    if st["state"] in NOTE:
        ic, text = NOTE[st["state"]]
        note = f'<div class="mm-note{" mm-fail" if st["state"] == "failed" else ""}">{ui.icon(ic)}{text}</div>'
    badge_title = f' title="{OFF_TITLE}"' if n_off else ""
    badge = f'{len(standing)}칸' + (f' · 꺼짐 {n_off}' if n_off else "") + (f" · 저절로 {len(auto)}" if auto else "")
    head = (f'<div class="mm-head"><b tabindex="-1">내 메뉴 <span class="badge mm-badge"{badge_title}{_hidden(empty)}>{badge}</span></b>'
            f'{_colh(empty)}</div>')                # 빈 상태 머리는 제목만(시안 render.js) — 열 머리도 배지와 함께 숨는다
    # 하단 탭 미리보기(판단 27) — 제품 여섯 칸(앞 넷·검색·메뉴)을 360 폭 기하로. 칸 글은 `.ntl`(셸 `.tl` 과 다른 이름)
    tabs = "".join(f'<li data-pv="{ui.esc(p)}">{ui.icon(by_path[p][1])}'
                   f'<span class="ntl">{ui.esc(ui.tab_name(p, nx.fac.get(p) or by_path[p][0]))}</span></li>'
                   for p in front)
    preview = (f'<div class="mm-tabpv"{_hidden(empty)}><span class="mm-pvl">폰 하단 탭<span class="mm-pvs"> · 가장 좁은 360 폭</span></span>'
               f'<ol aria-label="폰 하단 탭 — 저장하면 이렇게 선다">{tabs}'
               f'<li class="mm-sr">{ui.icon("search")}<span class="ntl">검색</span></li>'
               f'<li class="mm-mn">{ui.icon("menu")}<span class="ntl">메뉴</span></li></ol>'
               '<p class="mm-pvw" aria-live="polite" hidden></p></div>')
    rows, shown = [], 0
    for p, a in seq:
        on = not a and p in by_path
        rows.append(_row(p, by_path.get(p), st, home_p, (dflt or {}).get(p),
                         (p in hide and p in by_path) and not a, nx, a))
        shown += on
        # 첫 줄은 하단 탭 넷째 행 바로 뒤, 시트 바닥 칸(저절로 행 포함)이 있을 때만(판단 58 — `web/mymenu.js` `cuts` 와 같은 자리).
        # 이슈가 앞 셋 안이면 저절로 행은 그 위에 서고, 시트 바닥 칸이라는 것은 줄 글이 이름으로 말한다
        if on and shown == TAB_SLOTS and foot:
            names = "·".join(ui.esc(by_path[q][0]) for q in foot)
            rows.append(f'<li class="mm-cut" aria-hidden="true">{ui.esc(CUT)}{names}</li>')
        if top and p == foot[-1]:
            rows.append(f'<li class="mm-cut mm-cut2" aria-hidden="true">{ui.esc(CUT_TOP)}</li>')
    lst = f'<ol class="mm-list" data-list="mine" aria-label="내 메뉴 — 순서대로"{_hidden(empty)}>{"".join(rows)}</ol>'
    nav = "·".join(ui.nav_label(g, label) for g, label, _i in ui.NAV)
    blank = (f'<div class="mm-empty"{_hidden(not empty)}>'
             f'<p data-when="fresh"{_hidden(bool(saved))}>아직 고른 화면이 없다. 메뉴는 기본 모양 그대로다.</p>'
             f'<p data-when="cleared"{_hidden(not saved)}>고른 화면이 없다. 이대로 저장하면 메뉴가 기본 모양으로 돌아간다 — '
             f'폰 하단 탭은 {ui.esc(nav)}이 된다. <span class="mm-restnote"{_hidden(at_default)}>{RESTNOTE_EMPTY}</span></p>'
             '<div class="mm-sug"></div></div>')
    foot_html = (f'<div class="mm-cfoot"{_hidden(empty)}>'
                 f'<span class="mm-restnote"{_hidden(at_default)}>{ui.icon("info")}{RESTNOTE}</span>'
                 '<button type="button" class="btn sm ghost mm-quiet" data-act="clear">모두 빼기</button></div>')
    return (f'<div class="card mm-card" data-card="mine">{note}{head}{preview}{_home_line(saved, by_path, home_p)}'
            f'{lst}{blank}{foot_html}</div>')


class _Groups:
    """한 장을 그리는 동안의 묶음 사정(이슈 #20514) — `fac` 공장 묶음 열쇠 → 공장 이름(`ui.NAV` 차례), `gone` 지운 공장 묶음(상자가 없는 것),
    `max` 서는 묶음 상한, `keep` 공장값으로 담기 몫(`_keeping`), `ren` 내가 이름을 고친 공장 묶음, `team`·`own` 은 `_Names` 와 같다(묶음 열쇠 → 이름).
    공장 열쇠가 아닌 묶음은 새 묶음이고 팀 몫이 없다."""

    def __init__(self, fac=None, gone=(), gmax=mymenu.GROUP_MAX, dup=(), keep=None, ren=(), team=None, own=None):
        self.fac, self.gone, self.max, self.dup, self.keep = fac or {}, list(gone), gmax, set(dup), keep or {}
        self.ren, self.team, self.own = set(ren), team, own or {}

    def seat(self, g):
        return teamnames_view.seat(self.team, "group", g, self.own.get(g, "")) if g in self.fac else None


_NO_GROUPS = _Groups()


def _gcount(shown, mine, hid):
    """묶음 머리 셈 글 「n칸 · 그 밖 내 메뉴 m · 숨김 h」 — 칸 수는 0이어도 적고 「그 밖」 몫이 둘 다 0이면 그 대목을 뺀다. `mine` 은 이 묶음 화면 가운데
    내 메뉴 카드(저절로 선 행 포함)에 선 것, `hid` 는 숨긴 화면 카드에 선 것(내 메뉴에도 골랐으면 내 메뉴로만 센다 — 한 화면은 한 번 센다)."""
    extra = " · ".join(t for t in (f"내 메뉴 {mine}" if mine else "", f"숨김 {hid}" if hid else "") if t)
    return f"{shown}칸" + (f" · 그 밖 {extra}" if extra else "")


def _gwhy(names, dest):
    """묶음 메뉴 「묶음 지우기」 아래 글 — 든 화면(내 메뉴·숨김에 있는 것 포함)이 어디로 가는지. `dest` 는 가는 묶음의 지금 이름(없으면 하나뿐)."""
    if dest is None:
        return GONE_ONE
    if not names:
        return GONE_NONE
    who = f"「{names[0]}」{mymenu._iga(names[0], '은', '는')}" if len(names) == 1 else f"{len(names)}개는"
    return f"든 화면 {who} 「{dest}」 {GROUP_WORD} 끝으로 간다{GONE_UNDO}"


def _gempty(names, in_mine, in_hid):
    """빈 묶음 줄 글(판단 45) — 든 화면이 하나도 없으면 넣는 법, 모두 내 메뉴·숨김에 있으면 그 이름들과 「도구 모두에 안 선다」."""
    if not names:
        return GEMPTY_NONE
    place = "내 메뉴" + ("나 숨긴 화면" if in_hid else "") if in_mine else "숨긴 화면"
    last = names[-1]
    return f"든 화면 {'·'.join(f'「{x}」' for x in names)}{mymenu._iga(last, '은', '는')} {place}에 있다 — {GEMPTY_AWAY}."


def _group_box(key, name, fac, fresh, rows, count, why, empty, can_up, can_down, can_del, dup=False, keep=("", ""), seat=None):
    """묶음 상자 하나 — 머리(`.mm-ghead`)와 목록(`ul[data-group]`)과 놓을 자리 줄(`.mm-gempty`). 묶음을 옮기고 지우는 단위다. `key` 는 묶음 열쇠
    (공장 묶음은 `NAV` 경로, 새 묶음은 `+n`), `fac` 는 공장 이름(새 묶음은 빈 글), `rows` 는 행 HTML 몫, `empty` 는 행이 없을 때의 줄 글,
    `keep` 은 공장값으로 담기 몫 `(⋯ 구획, 이름 곁 글)`, `seat` 는 팀 사정(`_Groups.seat`)이다. 팀 표지는 이름 단추 밖, 공장 이름 앞에 선다.
    제목 구실(`role=heading`)은 이름 단추를 싼 `.mm-gh` 만 든다 — 머리 전체에 달면 읽는 이름에 셈과 메뉴가 함께 붙는다. 묶음 이름의 읽기 이름은 목록이 든다.
    새 묶음 틀(`<template>`)도 이 함수로 그린다 — `key` 에 `{k}`, `name` 에 `{n}` 을 넘기고 화면 스크립트가 바꿔 끼운다."""
    k, n = ui.esc(key), ui.esc(name)
    ren = bool(fac) and name != fac
    sec, fb = keep
    locked = seat is not None and seat.locked
    tm, said = seat.mark() if seat is not None else ("", "")
    ren = ren and not (tm and seat.wins)
    tag = GNEW_TAG if fresh else " · ".join(t for t in (NAME_FAC + fac if ren else "", fb) if t)
    ofac = " mm-ofac" if tm and ren and not fb else ""          # 폰에서 접히는 줄 — 담았다는 글이 함께 있으면 안 접는다
    aria = (f"{n} {GROUP_WORD}" + (f", {ui.esc(said)}" if tm else "") + (f", {NAME_FAC}{ui.esc(fac)}" if ren else "")
            + (f", {ui.esc(fb)}" if fb else ""))
    title = "도구 모두에 서는 칸" + (" — 그 밖은 이 묶음 화면 가운데 내 메뉴·숨긴 화면 카드에 선 것" if "그 밖" in count else "")

    def dis(on):
        return "" if on else ' aria-disabled="true"'
    menu = (f'{_name_mi(name, fac, seat, sec, "g", GROUP_MI[0][1])}<hr>'
            f'<button type="button" class="mi" data-act="gup"{dis(can_up)}>{GROUP_MI[2][1]}</button>'
            f'<button type="button" class="mi" data-act="gdown"{dis(can_down)}>{GROUP_MI[3][1]}</button><hr>'
            f'<button type="button" class="mi" data-act="gdel"{dis(can_del)}>{GROUP_MI[4][1]}</button>'
            f'<span class="mi-why">{ui.esc(why)}</span>{seat.section() if seat is not None else ""}{_keep_mi(sec)}')
    head = (f'<div class="mm-ghead{" mm-dup" if dup else ""}" data-g="{k}"{_keep_attr(fb)}{seat.attrs() if seat is not None else ""} data-nav-item><span class="mm-gnm"><span class="mm-gh" role="heading" aria-level="3">'
            f'<button type="button" class="mm-lb" data-act="grename" aria-label="{aria} — {_does(locked)} data-nav-main>'
            f'<span class="t">{n}</span><span class="gsx">{GROUP_WORD}</span><span class="pen">{ui.icon("edit")}</span></button></span>'
            f'{tm}<span class="mm-orig mm-gtag{ofac}"{_hidden(not tag)}>{ui.esc(tag)}</span></span>'
            f'<span class="badge mm-gbt" title="{title}">{ui.esc(count)}</span>'
            f'<details class="rowmenu"><summary aria-label="{n} {GROUP_WORD} 메뉴"{ui.tip("묶음 이름·차례·지우기")}>{ui.icon("more_horiz")}</summary>'
            f'<div class="rmenu">{menu}</div></details></div>')
    return (f'<div class="mm-grp" data-group-box="{k}" data-gfl="{ui.esc(fac)}">{head}'
            f'<ul class="mm-list" data-group="{k}" data-gl="{n}" aria-label="{n} {GROUP_WORD}"{_hidden(not rows)}>{rows}</ul>'
            f'<p class="mm-gempty"{_hidden(bool(rows))}>{ui.esc("" if rows else empty)}</p></div>')


def _rest_card(saved, groups, st, hide=frozenset(), dflt=None, at_default=True, nx=_NO_NAMES, auto=(), gx=_NO_GROUPS):
    """「도구 모두 안」 — 사람 차례의 묶음마다 상자 하나(이슈 #20252 — 끌기·⋯ 옮기기·숨기기, #20514 — 묶음 머리에서 이름·차례·더하기·지우기).
    숨긴 화면은 `_hidden_card` 로 간다. `dflt` 는 경로 → 기본 자리, `at_default` 면 「기본 차례로」가 숨는다(JS 가 초안대로 다시 켠다). 첫 단에
    못 넣는 화면도 선다(판단 54 — 꺼진 「넣기」). `auto` 의 화면(대화·기술지원)은 내 메뉴 카드의 저절로 행으로 섰으니 여기 없다(판단 63).
    빈 묶음도 머리와 놓을 자리 줄로 선다(판단 45) — 목록 `ul` 만 숨는다."""
    chosen = set(saved) | set(auto)
    dflt = dflt or {}
    body, total = [], 0
    names_of = [lb for _g, lb, _ic, _items in groups]
    for at, (gpath, glabel, _gic, items) in enumerate(groups):
        every = [(p, lb) for _i, (p, lb, _ic) in items]
        rest = [(p, (lb, ic, gpath, glabel, i)) for i, (p, lb, ic) in items if p not in chosen and p not in hide]
        total += len(rest)
        mine = [lb for p, lb in every if p in chosen]
        hid = [lb for p, lb in every if p in hide and p not in chosen]
        dest = (names_of[at - 1] if at else names_of[1]) if len(groups) > 1 else None
        body.append(_group_box(
            gpath, glabel, gx.fac.get(gpath, ""), gpath not in gx.fac,
            "".join(_row(p, info, st, dflt=dflt.get(p), nx=nx) for p, info in rest),
            _gcount(len(rest), len(mine), len(hid)), _gwhy([lb for _p, lb in every], dest),
            _gempty([lb for p, lb in every], bool(mine), bool(hid)), at > 0, at < len(groups) - 1, dest is not None,
            gpath in gx.dup, gx.keep.get(gpath, ("", "")), gx.seat(gpath)))
    n_new = sum(1 for g, *_ in groups if g not in gx.fac)
    n_ren = len(gx.ren)
    loss = [f"{w} {c}" for w, c in ((LOSS_NEW, n_new), (LOSS_REN, n_ren), (LOSS_GONE, len(gx.gone))) if c]
    full = len(groups) >= gx.max
    gadd_off = ' aria-disabled="true"' if full else ""
    head = (f'<div class="mm-head"><b>도구 모두 안 <span class="badge mm-badge">{total}칸 · 묶음 {len(groups)}</span></b>'
            f'{_colh()}</div>')
    tpl = ('<template class="mm-gtpl">'
           + _group_box("{k}", "{n}", "", True, "", _gcount(0, 0, 0), GONE_NONE, GEMPTY_NONE, True, True, True) + "</template>")
    foot = (f'<div class="mm-cfoot mm-gfoot"><span class="mm-gwhy"{_hidden(not full)}>{GFULL.format(max=gx.max)}</span>'
            f'<button type="button" class="btn sm ghost" data-act="gadd"{gadd_off}>{GADD}</button>'
            f'<div class="mm-tfoot"{_hidden(at_default)}><span class="mm-tloss"{_hidden(not loss)}>{" · ".join(loss)} — {LOSS_TAIL}</span>'
            f'<button type="button" class="btn sm ghost mm-quiet" data-act="tools-reset"{ui.tip(TOOLS_RESET_TITLE)}>{TOOLS_RESET}</button></div></div>')
    return (f'<div class="card mm-card" id="mm-tools" data-card="rest">{head}<p class="mm-gintro">{GINTRO}</p>{"".join(body)}{foot}{tpl}</div>')


def _hidden_card(saved, groups, st, hide, dflt, nx=_NO_NAMES):
    """「숨긴 화면」(이슈 #20252) — 사람이 「도구 모두」에서 숨긴 화면. 행의 「되살리기」가 제 묶음 자리로 돌려놓는다. 숨겼어도
    내 메뉴에 고른 화면은 내 메뉴에 선다(여기 안 선다). 이름은 여기서도 단추다(판단 70 — 행 메뉴가 없으니 칸을 비워 공장 이름으로)."""
    chosen = set(saved)
    rows = [(p, (lb, ic, gpath, glabel, i)) for gpath, glabel, _gic, items in groups
            for i, (p, lb, ic) in items if p in hide and p not in chosen]
    n = len(rows)
    head = f'<div class="mm-head"><b>숨긴 화면 <span class="badge mm-hbadge">{n}칸</span></b></div>'
    return (f'<div class="card mm-card" data-card="hidden">{head}<p class="mm-hnote">{HIDDEN_NOTE}</p>'
            f'<p class="mm-hempty"{_hidden(bool(n))}>{HIDDEN_EMPTY}</p>'
            f'<ul class="mm-list" data-list="hidden" aria-label="숨긴 화면"{_hidden(not n)}>'
            + "".join(_row(p, info, st, dflt=dflt.get(p), hid=True, nx=nx) for p, info in rows) + "</ul></div>")


def _clash_bands(name, tab, saved, team):
    """저장한 뒤에 생긴 겹침(판단 60) — 업데이트·다시 켠 플러그인·사이트가 되살린 화면으로 내 이름이 다른 화면 이름과 같아졌다.
    `(띠 HTML, 겹친 행, 내 이름이 없는 쪽 행)`. 같은 두 화면의 같은 글은 띠 하나다.
    `name`·`tab` 은 내 이름, `team` 은 화면의 팀 행이다. 상대가 팀 이름이면 저장을 막지 않아 여기 없다(`_team_mine`, 이슈 #20622)."""
    bands, dup, plain, seen = [], set(), set(), set()
    for v, p, q in mymenu.clashes(name, tab, saved, team):
        if q and mymenu._from_team((v, p, q), name, team):
            continue
        key = (v.casefold(), frozenset((p, q)))
        if key in seen:
            continue
        seen.add(key)
        dup.add(p)
        head = f"이름 「{v}」{mymenu._iga(v)} "
        if not q:                                   # 하단 탭에 늘 서는 「검색」·「메뉴」
            text = head + f"하단 탭에 늘 서는 「{v}」 칸과 같다 — 이름을 바꿔야 저장된다"
        else:
            dup.add(q)
            k = v.casefold()
            both = name.get(q, "").casefold() == k or tab.get(q, "").casefold() == k
            if not name.get(q) and q not in team:
                plain.add(q)
            text = head + ("두 화면에 있다 — 둘 다 내가 지은 이름이다. 한쪽 이름을 바꿔야 저장된다" if both else
                           "두 화면에 있다 — 하나는 내가 지은 이름, 하나는 공장 이름이다. 한쪽 이름을 바꿔야 저장된다")
        bands.append(f'<p class="mm-warn" role="status">{ui.icon("warning")}<span>{ui.esc(text)}</span></p>')
    return "".join(bands), dup, plain


def _team_mine(name, tab, saved, tools, held):
    """팀 이름과 내가 지은 이름의 겹침 `[(글, 팀 쪽, 내 쪽)]` — 화면끼리 먼저, 묶음이 든 것이 뒤다. 판정은 저장 검사와 같은 함수다."""
    out = [(v, ("name", q), ("name", p)) for v, p, q in mymenu.clashes(name, tab, saved, held["name"])
           if q and mymenu._from_team((v, p, q), name, held["name"])]
    for c in mymenu._tools_clashes(tools, name, held):
        sides = mymenu._tools_team_side(c, tools[2], name, held)
        if sides:
            out.append((c[0], *sides))
    return out


def _group_bands(tools, name, held):
    """저장한 뒤에 생긴 묶음 이름 겹침 띠(수정 파도 4) — 내가 지은 묶음 이름이 서는 다른 묶음이나 화면 이름과 같다(업데이트가 같은 이름의
    화면을 더했다). `(띠 HTML, 겹친 묶음 열쇠 모음)`. 화면 이름 겹침(`_clash_bands`)과 달리 저장을 막지 않는다(승인 계획 1절) — 그래서 따로 센
    표지 `data-gclash`(겹침 하나의 `clashId`)를 달아 화면 스크립트의 「막는 띠」 걷기와 섞이지 않게 한다. 한 겹침은 띠 하나(두 묶음은 한 띠).
    `tools` 는 `(차례, 숨김, 내 묶음 이름, 지운 묶음)`, `name` 은 내 화면 이름, `held` 는 팀 행이고 팀 이름이 든 겹침은 뺀다(`_team_mine`)."""
    bands, dup, seen = [], set(), set()
    for c in mymenu._tools_clashes(tools, name, held):
        if mymenu._tools_team_side(c, tools[2], name, held):
            continue
        v, key, kind, other = c
        dup.add(key)
        if kind == "group":
            dup.add(other)
        sig = (v.casefold(), kind, frozenset((key, other)) if kind == "group" else (key, other))
        if sig in seen:
            continue
        seen.add(sig)
        text = f"이름 「{v}」{mymenu._iga(v)} " + ("두 묶음에" if kind == "group" else "묶음과 화면에 함께") + " 있다 — 헷갈리면 한쪽 이름을 바꾼다"
        cid = json.dumps([v.casefold(), key, kind, other], ensure_ascii=False, separators=(",", ":"))
        bands.append(f'<p class="mm-warn" role="status" data-gclash="{ui.esc(cid)}">{ui.icon("warning")}<span>{ui.esc(text)}</span></p>')
    return "".join(bands), dup


def _save_bar(token):
    """저장 줄(판단 30) — 바뀐 것 없고 고치는 중이 아니면 `data-idle` 로 카드 끝 제자리에 선다(화면 스크립트가 바뀌면 지운다).
    600 밑 폭의 「바꾼 것 n」 펼침(`details.mm-chg`)은 스크립트가 채우고 켠다."""
    return ('<div class="mm-bar" data-idle>'
            f'<div class="mm-err" role="alert" hidden>{ui.icon("report_problem")}<span class="mm-errt"></span></div>'
            f'<details class="mm-chg" hidden><summary>{ui.icon("expand_less")}<span class="mm-chgn"></span></summary>'
            '<ol class="mm-chgl"></ol></details>'
            '<span class="mm-stat" aria-live="polite">저장한 그대로</span>'
            '<span class="srlive mm-say" aria-live="polite"></span>'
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
        # 메뉴 이름(이슈 #20485)도 같다 — 직전 저장이 바꿨을 때만 그 전 행 글(빈 글은 「행이 없었다」)을 싣는다
        names = ("" if mymenu._PREV_NAMES is mymenu.KEEP
                 else f' data-prev-names="{ui.esc(mymenu._PREV_NAMES)}"')
        return (f'<div class="toast mm-toast" role="status" data-prev="{prev}" data-prev-home="{ui.esc(mymenu._PREV_HOME)}"{tools}{names}>'
                '<span>내 메뉴를 저장했다</span>'
                '<button type="button" data-act="undo">되돌리기</button></div>')
    if saved == "undo":
        return '<div class="toast mm-toast" role="status" data-ms="4000"><span>되돌렸다 — 저장 전 메뉴</span></div>'
    return ""


def _swap(shown, held, part):
    """듣는 이름 캐시(`shown`) → 내 이름. 팀 행이 있는 칸만 저장된 내 이름(`held` 의 `part`)으로 바꾼다 — 팀 이름이 저장 몸에 새면 다음 저장이 그것을 내
    이름으로 담는다."""
    out = {k: v for k, v in shown.items() if k not in held}
    out.update({k: row[part] for k, row in held.items() if row[part]})
    return dict(sorted(out.items()))


def render_page(token, query, log_path):
    """고치기 화면 한 장. `query` 는 `parse_qs` 꼴. 팀 모드에서는 부르지 않는다(콘솔이 404 로 가른다)."""
    st = menu_days.state(log_path)
    saved = list(ui.first_tier())
    # 첫 화면 규칙은 `ui.home_path` 와 같다 — 걷힌 화면(옛 「지금」 `/`)은 첫 화면이 아니다(#20145 판 2)
    home_p = ui.seat_of(ui._HOME)
    home_p = home_p if home_p in saved and home_p not in mymenu.RETIRED else ""
    # 모집단 차례 `i` 는 묶음을 건너 이어 센다 — 빼기가 행을 제 묶음 안 제자리로 돌려놓는 열쇠다. 차례는 사람이 고친 「도구 모두」
    # 차례(`ui.tools_groups`, 이슈 #20252)이고, 기본 자리(`data-dg`·`data-di`)는 지금 묶음 차례(`ui.menu_groups`)다.
    # 첫 단계로 못 고르는 화면(`ui.NO_FIRST_TIER`, 이슈 #2417 판단 3)도 「도구 모두 안」에 선다 — 넣기만 꺼진다(이슈 #20485 판단 54).
    def number(groups):
        out, n = [], 0
        for gpath, glabel, gic, items in groups:
            out.append((gpath, glabel, gic, list(enumerate(items, start=n))))
            n += len(items)
        return out
    flat, base = number(ui.tools_groups()), number(ui.menu_groups())
    by_path = {p: (lb, ic, gpath, glabel, i) for gpath, glabel, _gic, items in flat for i, (p, lb, ic) in items}
    dflt = {p: (gpath, i) for gpath, _gl, _gic, items in base for i, (p, _lb, _ic) in items}
    hide = set(ui.tools_hidden()) & set(by_path)
    # 행이 없는 저장된 숨김(사이트가 숨긴 화면·꺼진 플러그인 화면) — 다음 저장이 떨어뜨리지 않게 뿌리에 싣는다
    keep = sorted(set(ui.tools_hidden()) - set(by_path))
    # 묶음 꼴(이슈 #20514) — 서는 묶음의 열쇠 차례와 이름이 공장 꼴이고(새 묶음·지운 묶음·고친 차례·고친 이름이 하나라도 있으면 거짓) 화면 자리도 기본이다
    fac = {g: lb for g, lb, _ic in ui.NAV}
    tshell = ui.tools_shell()
    boxes = {g for g, *_ in flat}
    # 이름은 두 벌이다(이슈 #20622) — 행과 머리에 서는 것은 듣는 이름(`ui` 캐시)이고, 저장 몸과 「내가 고친 꼴인가」는 내 이름으로 잰다
    held, tn, shell = mymenu.team_seats(), teamnames_view.context(), ui.names_shell()
    own = {"name": _swap(shell["name"], held["name"], "own"), "tab": _swap(shell["tab"], held["name"], "tab")}
    gown = _swap(tshell.get("names", {}), held["group"], "own")

    def renamed(g, lb):
        """내가 이름을 고친 묶음인가 — 잠겨 쉬는 내 이름은 아니고, 팀 기본값 대신 고른 공장 이름은 그렇다(지우면 팀 이름이 선다)."""
        row = held["group"].get(g)
        return lb != fac.get(g) if row is None else row["mode"] != "lock" and bool(row["own"])
    ren = {g for g, lb, *_ in flat if g in fac and renamed(g, lb)}
    at_default = (all(by_path[p][2] == g and by_path[p][4] == i for p, (g, i) in dflt.items() if p in by_path)
                  and [g for g, *_ in flat] == [g for g, *_ in base] and not ren and boxes <= set(fac))
    # 상자가 없는 저장값 — 사이트가 숨긴·모르는 묶음의 이름·지움·차례 칸은 다음 저장이 떨어뜨리지 않게 뿌리에 싣는다(`data-hide-keep` 과 같은 뜻).
    # 지운 공장 묶음(`NAV` 에 있고 상자가 없는 것)은 따로 `data-ggone` 이 든다 — 화면이 새로 지운 것과 함께 보낸다
    gone = [g for g in tshell.get("gone", []) if g in fac and g not in boxes]
    gkeep = {"order": [[g, [p for p in ps if p not in by_path]] for g, ps in tshell["order"] if g not in boxes],
             "names": {g: v for g, v in gown.items() if g not in boxes},
             "gone": [g for g in tshell.get("gone", []) if g not in fac]}
    tools = (tshell["order"], [], gown, tshell.get("gone", []))
    gbands, gdup = _group_bands(tools, own["name"], held)
    tbands, tdup = teamnames_view.bands(tn, _team_mine(own["name"], own["tab"], saved, tools, held),
                                        {("name", p) for p in by_path} | {("group", g) for g in boxes})
    keep_n, keep_g = _keeping(by_path, [g for g, *_ in flat])
    gx = _Groups(fac, gone, dup=gdup | {k for kind, k in tdup if kind == "group"}, keep=keep_g, ren=ren, team=tn, own=gown)
    # 메뉴 이름(이슈 #20485) — 저장값·하단 탭 칸·저장 뒤 생긴 겹침, 저절로 선 대화·기술지원(판단 63)
    bands, dup, plain = _clash_bands(own["name"], own["tab"], saved, held["name"])
    nx = _Names(ui.factory_names(), own["tab"], [p for p in saved if p in by_path][:TAB_SLOTS],
                dup | {k for kind, k in tdup if kind == "name"}, plain, keep_n, tn, own["name"])
    auto = tuple(pair[1] for pair in ui.AUTO_ROWS if ui.field_auto(saved, saved, hide, pair) and pair[1] in by_path)
    # 저절로 서는 화면과 앞 화면 — 앞 화면이 「이슈」가 아닌 것은 `data-auto-at` 에 따로 싣고, 그 화면이 없는 관제소에는 싣지 않는다
    auto_ps = " ".join(p for p, a in AUTO_P.items() if a == ui.FIELD_AFTER[0])
    auto_at = " ".join(f"{p}:{a}:{_after_word(p)}" for p, a in AUTO_P.items() if a != ui.FIELD_AFTER[0] and p in by_path)
    auto_at = f'data-auto-at="{ui.esc(auto_at)}" ' if auto_at else ""
    team = "" if tn is None else 'data-team="1" ' + 'data-team-admin="1" ' * tn["admin"]
    # 지운 공장 묶음은 상자가 없어 팀 속성을 실을 머리가 없다 — 「기본 차례로」가 되살릴 때 달게 뿌리에 싣는다(팀에 이어진 화면만)
    gteam = f'data-gteam="{ui.esc(_j({g: gx.seat(g).data() for g in gone}))}" ' if tn is not None and gone else ""
    root = (f'<section class="mm" {team}data-state="{ui.esc(st["state"])}" '
            f'data-saved="{ui.esc(json.dumps(saved, ensure_ascii=False))}" data-home="{ui.esc(home_p)}" '
            f'data-sug-min="{SUGGEST_MIN}" data-hide-keep="{ui.esc(json.dumps(keep, ensure_ascii=False))}" '
            f'data-days-url="{ui.base()}{DAYS_PATH}" '
            f'data-names="{ui.esc(json.dumps(own, ensure_ascii=False))}" '
            f'data-auto-after="{ui.esc(ui.FIELD_AFTER[0])}" data-auto-p="{ui.esc(auto_ps)}" {auto_at}'
            f'data-name-max="{mymenu.NAME_MAX}" data-tab-max="{mymenu.TAB_MAX}" data-sec-p="{ui.esc(ui.SECRETARY_PATH)}" '
            f'data-group-max="{mymenu.GROUP_MAX}" data-gnames="{ui.esc(_j({g: v for g, v in gown.items() if g in boxes}))}" '
            f'{gteam}data-ggone="{ui.esc(_j(gone))}" data-gfactory="{ui.esc(_j(fac))}" data-gkeep="{ui.esc(_j(gkeep))}">')
    # 공장값으로 담기의 꾸밈과 스크립트는 그 구획이 선 화면에만 싣는다 — 발행하지 않는 관제소의 화면은 이 몫이 생기기 전과 같다
    fcss, fjs = (f"<style>{ui.FACTORY_CSS}</style>", f"<script>{ui.FACTORY_JS}</script>") if keep_n or keep_g else ("", "")
    # 이름을 팀에 거는 판과 스크립트(이슈 #20622)는 팀 관리자 화면에만 — 팀원 화면과 팀 밖 화면은 전과 같다
    pcss, pjs = ((f"<style>{ui.TEAMPANEL_CSS}</style>", f"<script>{ui.TEAMPANEL_JS}</script><script>{ui.TEAMNAMES_JS}</script>")
                 if tn is not None and tn["admin"] else ("", ""))
    body = (f'<style>{ui.MYMENU_CSS}</style>{pcss}{fcss}' + root
            + f'<div class="crumbs"><a href="{ui.base()}/settings">{ui.esc(ui.screen_name("/settings", "설정"))}</a></div>'
            f'<p class="mm-lead">{LEAD_NAMES}<span class="mm-long">{LEAD_LONG}</span>{LEAD_SHORT}</p>'
            f'<noscript><p class="mm-nojs">{NOSCRIPT}</p></noscript>'
            + _period(st)
            + bands + gbands + tbands
            + _mine_card(saved, by_path, st, home_p, dflt, hide, nx, auto, at_default)
            + _rest_card(saved, flat, st, hide, dflt, at_default, nx, auto, gx)
            + _hidden_card(saved, flat, st, hide, dflt, nx)
            + _save_bar(token)
            # 숨은 재기 칸 — 메뉴 시트 두 칸 줄·레일 이름 자리에서 이름이 몇 줄로 서는지 화면 스크립트가 잰다
            + '<div class="mm-meas" aria-hidden="true"><span data-k="sheet"></span><span data-k="rail"></span></div>'
            + "</section>" + _toast(query)
            # 행 메뉴 스크립트가 먼저 — 화면 스크립트가 그 `window._reorder.sync` 고리를 심는다(토스트 뒤라 토스트도 집는다)
            # 팀 이름·공장값 스크립트는 그 뒤 — `window.wdMyMenu`(이름 다시 그리기)를 화면 스크립트가 먼저 낸다
            + f"<script>{ui.ROWMENU_JS}</script><script>{ui.MYMENU_JS}</script>{pjs}{fjs}")
    return ui.page("내 메뉴", body, active=PATH if ui.folded() else "/settings")


def handle_save(form):
    """저장 요청 한 건 → `(상태, 글)`. `form` 은 `parse_qs` 꼴(값은 목록). `p` 는 차례 있는 반복 필드, `n` 은 그 수다 —
    `n` 이 없거나 숫자가 아니거나 `len(p)` 와 다르면 목록 꼴이 깨진 것이라 한 행도 안 쓰고 400 이다(설계 6.8).
    `home` 은 첫 화면 한 칸(빈 값은 고르지 않음, 이슈 #20010). `tools` 는 「도구 모두」 차례와 숨김 JSON 한 칸(이슈 #20252) — 칸이 없으면
    그대로, 빈 글이면 행을 지워 기본 차례로, 깨진 JSON 은 400. `names` 는 메뉴 이름 JSON 한 칸(이슈 #20485, `{"name", "tab"}`) — 같은 규칙이고
    깨진 JSON 은 400 「이름 꼴이 깨졌다」. 두 탭이 이름을 따로 고치면 나중 저장이 이긴다(결정 20485.24).
    저장 규칙은 `mymenu.save` 가 쥔다: 거절은 `ValueError`(400 + 이유 한 줄), DB 오류는 500 「DB 오류」.
    다 썼으면 `"ok"`, 팀이 잠가 안 쓴 이름이 있으면 200 에 `{"skipped": [[갈래, 열쇠, 적은 글]…]}`(이슈 #20622)."""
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
    nraw = (form.get("names") or [None])[0]
    if nraw is None:
        names = mymenu.KEEP
    elif not nraw:
        names = None
    else:
        try:
            names = json.loads(nraw)
        except ValueError:
            return 400, "이름 꼴이 깨졌다"
    # 길이 상한 먼저 — 4300 자리를 넘는 숫자 글은 int() 가 ValueError 를 낸다(try 밖이라 500)
    if not n.isascii() or not n.isdigit() or len(n) > 6 or int(n) != len(p):
        return 400, "목록 수가 맞지 않는다"
    skipped = []
    try:
        conn = tracker.connect()
        try:
            mymenu.save(conn, p, home, tools, names, skipped)
        finally:
            conn.close()
    except ValueError as e:
        return 400, str(e)
    except sqlite3.Error:
        return 500, "DB 오류"
    return 200, json.dumps({"skipped": skipped}, ensure_ascii=False) if skipped else "ok"


def days_json(log_path):
    """30일 연 날 셈 JSON 몸 — `menu_days.state` 에서 `err` 를 뺀다(오류 글을 밖에 내지 않는다)."""
    st = menu_days.state(log_path)
    return {k: st[k] for k in ("state", "days", "lo", "hi", "at")}
