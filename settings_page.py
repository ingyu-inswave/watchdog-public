"""설정 화면(/settings, 이슈 #189 3항 → #240 C3) — 흩어진 설정을 한 자리에.

**무엇을 그릴지·어떻게 판정할지는 `defaults.SPECS` 가 정한다** — 이 화면은
레지스트리를 그룹 순서로 순회해 렌더하고, 저장도 같은 표를 순회한다. 키를
새로 열려면 여기가 아니라 `defaults.SPECS` 에 한 줄이다(그 키의 독자가
있어야 한다 — `tests/test_defaults.py` 의 grep 그물).

기존 키의 **판정은 원래 주인이 한다** — `merge.auto` 는 merge_queue, 달력 칸
(`cal.overlay_personal`·`cal.work_id`)은 google 플러그인(판 G 의 설정 자리, `cal.view` 는 판 3 에서 걷혔다).
`defaults.coerce` 는 그 판정과 동치일 뿐 대신하지 않는다(overlay 의 '명시 "0"
이어야 꺼짐' 이 그 예 — tracker.setting_get 주석이 SOT). 알림 게이트(notify.*)
는 /notifications 폼이 정본이라 링크 카드만 둔다.

**폼은 하나다.** 카드별로 쪼개면 체크박스 "항상 쓴다" 규칙(풀린 박스는 폼에
안 실리므로 "0" 으로 쓴다 — 안 쓰면 영영 못 끈다)이 다른 카드의 체크박스를
전부 "0" 으로 덮는다.

**저장은 칸의 `scope` 가 가른다**(이슈 #1157 P3). 사람 설정(`scope="person"`)은 `people.pref_set` 으로,
나머지는 `setting` 표에 쓴다 — 개인 콘솔에서는 둘 다 같은 `setting` 표다.

**전체 폼과 부분 POST 를 표식으로 가른다.** 화면 폼은 `_form=settings`
(`FORM_MARKER`)를 싣고, 그 표식이 있을 때만 "안 실린 bool = 0" 규칙이 돈다.
표식 없는 POST(`bin/console post /settings/save launch_model=sonnet`, 이슈
#240 E3-23)는 **보낸 키만** 쓴다 — 안 가르면 키 하나를 바꾸는 CLI 한 줄이
merge.auto·cal.overlay_personal 을 "0" 으로, cal.work_id 를 "" 로 조용히
덮는다(독립 리뷰 Important 2 실측). 부분 POST 의 bool 은 "1"/"0" 명시값만
받는다. 빈 값(`issue_tags=`)은 콘솔 `parse_qs` 가 버리므로 부분 POST 로는
text 를 비울 수 없다 — 비우기는 화면 폼(전체)으로.

**화면 폼도 바뀐 칸만 쓴다**(이슈 #2310 판 2). `web/settings.js` 가 제출 직전에 바뀐 칸 이름을 `_changed`
(`CHANGED`)에 쉼표로 실으면 그 이름의 칸만 쓴다 — 폼에 실린 나머지 값은 화면을 열 때의 것이라, 그대로 쓰면
다른 탭이나 CLI 가 그새 바꾼 값을 옛 값으로 되돌린다. 스크립트가 없으면 `_changed` 도 없고 전체 폼 뜻 그대로다.
"""
import re
import sqlite3
import time

import auth
import defaults
import desk
import people
import tracker
import ui

# 화면 폼의 표식(name=value). 있으면 전체 폼 의미(안 실린 bool → "0"), 없으면
# 부분 POST(보낸 키만) — 모듈 머리말.
FORM_MARKER = ("_form", "settings")
# 바뀐 칸 이름(쉼표로 나눈 `defaults.form_name`) — 스크립트가 싣는다. 바뀐 것이 없으면 「,」 하나(빈 값은 폼에서 사라진다).
CHANGED = "_changed"

# 도움말 안의 `코드` 조각(#760 SYS-F). 줄바꿈은 안 건넌다 — 한 조각이 한 줄이다.
_HELP_CODE_RE = re.compile(r"`([^`\n]+)`")


def _field(s, val):
    """스펙 하나 → 한 줄(이름·값·설명 세 칸, 이슈 #2310 판단 14). 입력 이름은 `defaults.form_name`.

    네 종류가 같은 뼈대다. 720px 이상은 나란히, 그 아래는 쌓는다(`web/settings.css`). 이름은 모든 종류에서
    `label for`/`id` 로 잇는다 — 안 이으면 이름을 눌러도 칸으로 안 가고 스크린리더가 이름을 잃는다(그물:
    `tests/test_settings_page.py::test_field_labels_are_wired_to_their_controls`). 설명은 `aria-describedby` 로
    **따로** 잇는다 — 라벨 안에 두면 접근명에 통째로 빨려 들어간다(이슈 #395 I1 실측).

    `.set-was` 는 「바뀜 — 전 값 …」 자리다(`web/settings.js` 가 채운다)."""
    name = defaults.form_name(s.key)
    fid = f"set-{name}"
    hid = f"{fid}-help"
    # 도움말의 `x` 는 코드 조각이다(#760 SYS-F) — 백틱째 보이던 자리. **이스케이프
    # 뒤에** 바꾼다: 앞에서 바꾸면 우리가 넣은 <code> 까지 글자로 이스케이프되고,
    # 도움말 원문의 꺾쇠가 태그로 살아난다.
    help_html = _HELP_CODE_RE.sub(r"<code>\1</code>", ui.esc(s.help or ""))
    help_ = (f'<div class="meta" id="{hid}">{help_html}</div>'
             if s.help else "")
    desc = f' aria-describedby="{hid}"' if s.help else ""
    attrs = f'id="{fid}"{desc} name="{name}"'

    if s.kind == "secret":
        # 비밀값은 값을 되돌려 싣지 않는다 — 끝 4자만 보이고, 빈 제출은 「그대로」다(`handle_save`).
        cur_txt = f"저장됨 …{ui.esc(val[-4:])}" if val else "아직 없다"
        ctl = (f'<input type="password" {attrs} value="" placeholder="새 주소(비우면 그대로)" autocomplete="off">'
               f'<div class="meta">현재: {cur_txt}</div>')
    elif s.kind == "bool":
        # 상자를 감싼 빈 라벨은 누르는 자리(폰 44px)다 — 이름은 첫 칸의 `label for` 가 준다.
        ctl = (f'<label class="set-cb"><input type="checkbox" {attrs} value="1"' + (" checked" if val else "") + '></label>')
    elif s.kind in ("select", "int"):
        cur = str(val)
        opts = "".join(
            f'<option value="{ui.esc(str(v))}"'
            f'{" selected" if str(v) == cur else ""}>{ui.esc(label)}</option>'
            for v, label in s.options)
        ctl = f'<select {attrs}>{opts}</select>'
    else:
        ctl = f'<input type="text" {attrs} value="{ui.esc(val)}" autocomplete="off">'
    return (f'<div class="field set-row" data-set="{name}"><label class="flabel" for="{fid}">{ui.esc(s.label)}</label>'
            f'<div class="set-v">{ctl}</div><div class="set-h"><p class="set-was" hidden></p>{help_}</div></div>')


def _jump(cards):
    """절 이동 칩(이슈 #2310 판단 14) — `cards` 는 화면에 선 카드의 `(id, 이름)`, 화면 차례 그대로다. 폰에는 안 선다(CSS).
    `<nav>` 요소가 아닌 까닭은 셸이 맨 `nav` 를 화면 바닥에 붙는 하단 탭으로 칠해서다(`web/shell.css` `nav{position:fixed}`)."""
    return ('<div class="set-jump" role="navigation" aria-label="절 이동">'
            + "".join(f'<a href="#{cid}">{ui.esc(name)}</a>' for cid, name in cards) + '</div>')


def _save_bar():
    """저장 줄 — 폼 끝의 제출 단추 자리다. 바뀐 것이 있으면 `web/settings.js` 가 `.on` 을 달아 바닥에 붙인다(CSS).
    셈 글과 되돌리기는 스크립트가 켠다 — 없으면 저장 단추만 선다."""
    return ('<div class="set-bar" tabindex="-1"><div class="set-msg" hidden>'
            '<div class="set-chg"><span class="set-n" role="status"></span><ul class="set-list" hidden></ul>'
            '<button type="button" class="set-more" aria-expanded="false" hidden></button></div>'
            '<p class="set-note" hidden>저장하면 이 값만 바뀐다. 다른 절은 지금 값 그대로.</p></div>'
            '<div class="set-acts"><button type="button" class="btn ghost set-undo" hidden>바꾼 것 되돌리기</button>'
            f'<button type="submit" class="btn">{ui.icon("save")} 저장</button></div></div>')


def _my_menu_card():
    """「내 메뉴」 입구 카드(이슈 #1647 판단 9 ①, 설계 6.8) — 꼴은 끝의 「단축키」 카드에 머리 아이콘 하나를 더한 것이다.
    설명은 서는 고른 칸(`ui.fold_layout()[0]`)의 이름이고 0칸이면 기본 모양 안내다."""
    standing = ui.fold_layout()[0]
    if standing:
        desc = f'고른 화면 {len(standing)}칸 — {" · ".join(ui.esc(lb) for _p, lb, _i in standing)}'
    else:
        desc = "고른 화면이 없다 — 메뉴는 기본 모양이다"
    return ('<div class="card" id="sec-menu"><div class="card-head">'
            f'<span class="card-title">{ui.icon("edit")} 내 메뉴</span></div>'
            f'<p class="meta">{desc}</p>'
            f'<p class="meta"><a href="{ui.base()}/settings/menu">내 메뉴 고치기</a></p></div>')


# 이 기기 켬끔(이슈 #20088 판단 31) — 서버 설정이 아니라 쿠키 `desk.COOKIE` 다. 셸의 칸 안이면 셸에 맡긴다(`web/desk.js` 의
# `wdDesk.power`): 쓰던 글을 묻고 푸는 것은 셸의 일이고, 물렀으면 셸이 켬끔 자리를 되돌려 준다. 셸 밖이면 쿠키만 쓴다.
_DESK_JS = """(function(){
  var b=document.getElementById('set-desk'), D=null;
  function say(on){ b.checked=on; }
  try{ D=window.top.wdDesk; }catch(e){}
  b.addEventListener('change', function(){
    if(D&&D.power){ D.power(b.checked, say); return; }
    var v=b.checked?'1':'0';
    document.cookie='%s='+v+'; %s';
    if(!new RegExp('(^|; )%s='+v+'(;|$)').test(document.cookie))say(!b.checked);   /* 쿠키를 막은 브라우저 */
  });
})();""" % (desk.COOKIE, desk.COOKIE_TAIL, desk.COOKIE)


def desk_card(on):
    """「데스크톱」 묶음 — 저장 폼 밖이다(폼에 실을 값이 아니다). `data-fresh-ignore` 가 없으면 누른 것만으로 설정 칸이 「쓰는 중」이 된다."""
    return ('<div class="card" id="sec-desk"><div class="card-head"><span class="card-title">데스크톱</span></div>'
            '<div class="field"><label class="cbline"><input type="checkbox" id="set-desk" data-fresh-ignore autocomplete="off"'
            + (" checked" if on else "")
            + f'> 이 기기에서 한 창 여러 칸</label></div></div><script>{_DESK_JS}</script>')


# 사외 길 칸(이슈 #2294 판 F 작업 8) — 상태마다 한 줄. 이 글이 화면의 정본이고 `tests/test_relay_switch.py` 가 아홉 줄을 골든으로 잰다.
RELAY_RISK = "켜면 서버가 사외 요청을 평문으로 본다 — 서버를 운영하는 사람이 사외에서 오가는 화면 내용을 볼 수 있다."
RELAY_STATE_WORDS = {
    "off": "꺼져 있다 — 사외에서는 이 콘솔에 들어올 수 없다.",
    "connecting": "서버에 잇는 중이다.",
    "up": "열려 있다 — 사외 브라우저·폰이 팀 서버를 거쳐 이 콘솔에 들어온다.",
    "down": "끊겼다 — 곧 다시 잇는다.",
    "taken": "다른 콘솔이 이 아이디의 사외 길을 쥐고 있다.",
    "waiting_grant": "포털 허용을 기다린다 — 포털 「내 연결 토큰」에서 이 토큰의 사외 길을 허용해야 열린다.",
    "token_refused": "서버가 이 연결 토큰을 받지 않는다 — 포털에서 새 토큰을 받아 토큰 파일을 바꿔라.",
    "upgrade": "이 콘솔의 판이 서버가 받는 폭 밖이다 — 콘솔을 올리고 다시 띄워라.",
    "unsupported": "서버가 사외 길을 모른다(옛 판) — 서버를 올려야 한다.",
}


def relay_state():
    """사외 길 칸이 그릴 사실 넷 — `(상태 사전, 켜짐, 주인 아이디, 서버 주소)`. 콘솔 설정은 읽기 전용으로 읽고, 상태는 중계 스레드의
    메모리다(스레드가 없으면 꺼짐)."""
    import relay_client
    import teamapi
    on, owner = relay_client._read_switch()
    cl = relay_client.CLIENT
    st = cl.status() if cl is not None else {"state": "off", "since": 0, "outside_url": "", "reason": "",
                                              "next_try": None, "holder": ""}
    return st, on, owner, teamapi.url()


def relay_card(token, st, *, enabled, owner, team_url, now=None):
    """「사외 길」 카드 — 상태 글, 서버 주소, 위험 한 줄, 켜기(꺼짐일 때) 또는 끄기 단추. 순수 함수(시계는 `now`)."""
    state = st.get("state") or "off"
    word = RELAY_STATE_WORDS.get(state, state)
    lines = [f'<p class="meta" data-relay-state="{ui.esc(state)}">{ui.esc(word)}</p>']
    reason = st.get("reason") or ""
    if reason and state not in ("off", "up"):
        lines.append(f'<p class="meta">까닭: {ui.esc(reason)}</p>')
    holder = st.get("holder") or ""
    if state == "taken" and holder:
        lines.append(f'<p class="meta">쥔 콘솔: {ui.esc(holder)}</p>')
    nt = st.get("next_try")
    if nt and state in ("down", "taken", "waiting_grant", "unsupported"):
        left = max(0, int(nt - (time.time() if now is None else now)))
        lines.append(f'<p class="meta">다음 시도: 약 {left}초 뒤</p>')
    if team_url:
        lines.append(f'<p class="meta">서버: {ui.esc(team_url)}</p>')
    else:
        lines.append('<p class="meta">팀 서버 주소가 없다 — 사이트 설정의 <code>[team] url</code> 을 적어야 쓸 수 있다.</p>')
    if state == "up" and st.get("outside_url"):
        lines.append(f'<p class="meta">사외 주소: {ui.esc(st["outside_url"])}/</p>')
    if state == "waiting_grant" and team_url:
        portal = team_url.rstrip("/") + "/token"
        lines.append(f'<p class="meta"><a href="{ui.addr(ui.esc(portal))}">포털 「내 연결 토큰」 열기</a></p>')
    if enabled:
        if owner:
            lines.append(f'<p class="meta">주인: {ui.esc(owner)}</p>')
        lines.append(f'<form method="post" action="{ui.base()}/relay/off">{ui.hidden("token", token)}'
                     '<div class="btns end"><button type="submit" class="btn sm">사외 길 끄기</button></div></form>')
    elif team_url:
        lines.append(f'<p class="meta">{ui.esc(RELAY_RISK)}</p>')
        lines.append(f'<form method="post" action="{ui.base()}/relay/on">{ui.hidden("token", token)}'
                     '<div class="btns end"><button type="submit" class="btn sm">사외 길 켜기</button></div></form>')
    return ('<div class="card" id="relay-card"><div class="card-head">'
            '<span class="card-title">사외 길</span></div>' + "".join(lines) + '</div>')


def _relay_card_live(token):
    try:
        st, on, owner, team_url = relay_state()
        return relay_card(token, st, enabled=on, owner=owner, team_url=team_url)
    except Exception as e:  # noqa: BLE001 — 사외 길 칸이 설정 화면 전체를 죽이지 않는다
        return ('<div class="card" id="relay-card"><div class="card-head"><span class="card-title">사외 길</span></div>'
                f'<p class="meta">상태를 못 읽었다: {ui.esc(e.__class__.__name__)}</p></div>')


def render_page(token, desk_on=None):
    """`desk_on` 은 이 기기의 한 창 여러 칸 켬끔(`desk.settings_row`) — None 이면 그 묶음이 없다(폰·사외 길·힌트 없는 요청)."""
    try:
        conn = tracker.connect()
        try:
            vals = defaults.load(conn, user=auth.acting_user())
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ui.page("설정", ui.alert("조회 실패", str(e), ""),
                       active="/settings")
    cards, jump = "", [("sec-menu", "내 메뉴")]
    for gid, title in defaults.GROUPS:
        fields = "".join(_field(defaults.spec(k), vals[k])
                         for k in defaults.keys(gid))
        if not fields:
            continue               # 칸이 없는 그룹은 카드째 없다
        jump.append((f"sec-g-{gid}", title.removesuffix(" 기본값")))
        cards += (f'<div class="card set-sec" id="sec-g-{gid}"><div class="card-head">'
                  f'<span class="card-title">{ui.esc(title)}</span></div>'
                  f'{fields}</div>')
    jump += [("relay-card", "사외 길")] + ([("sec-desk", "데스크톱")] if desk_on is not None else [])
    jump += [("sec-notify", "알림 게이트"), ("sec-keys", "단축키")]
    body = (
        f'<style>{ui.SETTINGS_CSS}</style><div class="set">{_jump(jump)}'
        # 내 메뉴(이슈 #1647 판단 9 ①) — 고른 것이 없어도 늘 선다. 꼴은 끝의 「단축키」 카드에 머리 아이콘 하나를 더한 것이다(설계 6.8).
        # 폼 밖이다 — 「폼은 하나다」 규칙과 안 부딪힌다.
        + _my_menu_card()
        + f'<form class="set-form" method="post" action="{ui.base()}/settings/save">'
        f'{ui.hidden("token", token)}{ui.hidden(*FORM_MARKER)}'
        + cards
        + _save_bar() + '</form>'
        # 사외 길(이슈 #2294 판 F) — 저장 폼 밖이다(폼 안에 폼을 못 둔다). 켜기·끄기는 제 폼으로 `/relay/on`·`/relay/off`.
        + _relay_card_live(token)
        + (desk_card(desk_on) if desk_on is not None else "")
        + '<div class="card" id="sec-notify"><div class="card-head">'
        '<span class="card-title">알림 게이트</span></div>'
        '<p class="meta">조용시간·최소 중요도·음소거는 알림 화면의 폼이 '
        '정본이다.</p>'
        # 이동은 단추가 아니라 글 링크다(단추 꼴 규칙 3, #1180) — 옛 `.btns` 줄의 `a.btn ghost`
        # 는 #760 G6-10 의 인라인 `a.btn` 겹침을 피하려던 자리였다. 글 링크엔 그 겹침이 없다.
        f'<p class="meta"><a href="{ui.base()}/notifications">알림 설정으로</a></p></div>'
        # 단축키(이슈 #349) — g 코드 글자·사용 여부는 /keys 가 정본이다.
        # 21칸 교차 검증이 SPECS 모양에 안 맞아 여기 폼엔 안 싣는다(스펙 D4).
        '<div class="card" id="sec-keys"><div class="card-head">'
        '<span class="card-title">단축키</span></div>'
        '<p class="meta">화면 이동 글자와 사용 여부는 단축키 화면이 정본이다.</p>'
        f'<p class="meta"><a href="{ui.base()}/keys">단축키 설정으로</a></p></div>'
        f'</div><script>{ui.SETTINGS_JS}</script>')
    return ui.page("설정", body, active="/settings",
                   subtitle="판정은 각 화면, 저장은 여기서도")


def handle_save(form):
    """레지스트리 순회 저장. 두 의미다(모듈 머리말) —

    - **전체 폼**(`_form=settings` 표식 있음): bool 은 **항상 쓴다**("1"/"0" —
      풀린 박스는 폼에 안 실린다), 나머지는 보낸 값. `_changed` 가 함께 오면 같은
      규칙을 거기 적힌 이름의 칸에만 쓴다(모르는 이름은 버린다).
    - **부분 POST**(표식 없음): **보낸 키만** 쓴다. bool 은 "1"/"0" 명시값만.

    둘 다 select 밖·int 밖·text 부적합은 **버리고 옛 값을 유지**한다 — 저장
    실패로 화면을 막지 않는다(발사 폼의 값 폴백과 같은 계약). 비밀값(secret)은
    빈 제출이면 그대로 둔다."""
    def _f(key):
        return (form.get(key) or [""])[0].strip()

    full = _f(FORM_MARKER[0]) == FORM_MARKER[1]
    only = set(_f(CHANGED).split(",")) if full and _f(CHANGED) else None
    viewer = auth.acting_user()
    try:
        conn = tracker.connect()
        try:
            plan = []
            for s in defaults.SPECS:
                name = defaults.form_name(s.key)
                if (not full and not form.get(name)) or (only is not None and name not in only):
                    continue
                raw = _f(name)
                if s.kind == "bool":
                    if full or raw in ("0", "1"):
                        plan.append((s, "1" if raw == "1" else "0"))
                elif s.kind == "secret":
                    if raw and defaults.accepts(s.key, raw):
                        plan.append((s, raw))
                elif defaults.accepts(s.key, raw):
                    plan.append((s, raw))
            for s, v in plan:
                if s.scope == "person":
                    people.pref_set(conn, s.key, viewer, v)
                else:
                    tracker.setting_set(conn, s.key, v)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 200, ui.page("설정", ui.alert("저장 실패", str(e), ""),
                            active="/settings"), ""
    return 200, "", "/settings"
