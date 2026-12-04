"""설정 화면(/settings, 이슈 #189 3항 → #240 C3) — 흩어진 설정을 한 자리에.

**무엇을 그릴지·어떻게 판정할지는 `defaults.SPECS` 가 정한다** — 이 화면은
레지스트리를 그룹 순서로 순회해 렌더하고, 저장도 같은 표를 순회한다. 키를
새로 열려면 여기가 아니라 `defaults.SPECS` 에 한 줄이다(그 키의 독자가
있어야 한다 — `tests/test_defaults.py` 의 grep 그물).

기존 키의 **판정은 원래 주인이 한다** — `merge.auto` 는 merge_queue, 달력 칸
(`cal.view`·`cal.overlay_personal`)은 google 플러그인(판 G 의 설정 자리).
`defaults.coerce` 는 그 판정과 동치일 뿐 대신하지 않는다(overlay 의 '명시 "0"
이어야 꺼짐' 이 그 예 — tracker.setting_get 주석이 SOT). 알림 게이트(notify.*)
는 /notifications 폼이 정본이라 링크 카드만 둔다.

**폼은 하나다.** 카드별로 쪼개면 체크박스 "항상 쓴다" 규칙(풀린 박스는 폼에
안 실리므로 "0" 으로 쓴다 — 안 쓰면 영영 못 끈다)이 다른 카드의 체크박스를
전부 "0" 으로 덮는다.

**팀 모드의 저장은 칸의 `scope` 가 가른다**(이슈 #1157 P3, 룰링 R21). 사람 설정(`scope="person"`)은 누구든
`people.pref_set` 으로 자기 몫에 쓰고, 팀 설정(`scope="team"`)은 **저장값과 다른 값이 실린 칸이 있을 때만**
`settings.team`(관리자)을 요구한다 — 전체 폼은 모든 칸을 싣기 때문에 멤버의 평범한 저장이 막히지 않게
「바뀐 칸」만 본다. 못 하면 `auth.Forbidden`(403)이고 **아무것도 쓰지 않는다**. 개인 모드는 이 길을 안 탄다 —
모든 칸이 `setting` 표 그대로다. `team_only` 칸(알림 받는 사람·내 웹훅)은 개인 모드에 화면도 저장도 없다.

**전체 폼과 부분 POST 를 표식으로 가른다.** 화면 폼은 `_form=settings`
(`FORM_MARKER`)를 싣고, 그 표식이 있을 때만 "안 실린 bool = 0" 규칙이 돈다.
표식 없는 POST(`bin/console post /settings/save launch_model=sonnet`, 이슈
#240 E3-23)는 **보낸 키만** 쓴다 — 안 가르면 키 하나를 바꾸는 CLI 한 줄이
merge.auto·cal.overlay_personal 을 "0" 으로, cal.work_id 를 "" 로 조용히
덮는다(독립 리뷰 Important 2 실측). 부분 POST 의 bool 은 "1"/"0" 명시값만
받는다. 빈 값(`issue_tags=`)은 콘솔 `parse_qs` 가 버리므로 부분 POST 로는
text 를 비울 수 없다 — 비우기는 화면 폼(전체)으로.
"""
import re
import sqlite3

import auth
import config
import defaults
import people
import tracker
import ui

# 화면 폼의 표식(name=value). 있으면 전체 폼 의미(안 실린 bool → "0"), 없으면
# 부분 POST(보낸 키만) — 모듈 머리말.
FORM_MARKER = ("_form", "settings")

# 도움말 안의 `코드` 조각(#760 SYS-F). 줄바꿈은 안 건넌다 — 한 조각이 한 줄이다.
_HELP_CODE_RE = re.compile(r"`([^`\n]+)`")


def _field(s, val):
    """스펙 하나 → 필드 한 칸. 입력 이름은 `defaults.form_name`.

    **라벨과 설명은 블록으로 세운다**(이슈 #395 I1). 종전엔 한 칸이
    `<label>라벨 <select>…<span class="meta">설명</span></label>` 인라인 한
    덩이라, 설명 끝과 **다음 칸의 라벨**이 같은 줄에 붙어 읽혔다 — 폰에서는
    공백조차 없이 「…승계되지 않는다컨텍스트 상한」이었고, 체크박스 셋은
    설명과 함께 한 문단으로 뭉개져 어느 설명이 어느 체크박스 것인지 가를 수
    없었다. `.flabel`(display:block)·`.meta`(블록)·`label.cbline`(flex) 로 한
    칸이 라벨/입력/설명 세 줄로 선다. 이 관용구는 `issues.py`·`batch.py` 가
    이미 쓰고 있었고 이 화면만 안 쓰고 있었다(web/shell.css `.flabel` 주석이 SOT).

    라벨이 더는 입력을 감싸지 않으므로 **`for`/`id` 로 잇는다** — 안 이으면
    라벨 탭이 입력으로 안 가고 스크린리더가 이름을 잃는다(그물:
    `tests/test_settings_page.py::test_field_labels_are_wired_to_their_controls`).

    설명은 `aria-describedby` 로 **따로** 잇는다(독립 리뷰 Minor). 인라인
    시절엔 설명이 라벨 안에 있어 접근명에 통째로 빨려 들어갔다 — 실측
    접근명이 「달력 기본 뷰 월주일 — 빈 주소(/calendar)로 …」였다. 블록으로
    떼면 이름은 깨끗해지지만(「달력 기본 뷰」) 설명이 프로그램적으로 끊긴다.
    이름은 라벨, 설명은 describedby — 둘을 나눠 잇는 게 제 모양이다."""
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

    if s.kind == "secret":
        # 비밀값은 값을 되돌려 싣지 않는다 — 끝 4자만 보이고, 빈 제출은 「그대로」다(`handle_save`).
        cur_txt = f"저장됨 …{ui.esc(val[-4:])}" if val else "아직 없다"
        return (f'<div class="field"><label class="flabel" for="{fid}">'
                f'{ui.esc(s.label)}</label>'
                f'<input type="password" id="{fid}"{desc} name="{name}" value="" '
                f'placeholder="새 주소(비우면 그대로)" autocomplete="off">'
                f'<div class="meta">현재: {cur_txt}</div>{help_}</div>')
    if s.kind == "bool":
        # 체크박스만은 라벨이 상자 **오른쪽**에 붙는 게 관용구라 감싼 채 둔다
        # (그래서 for/id 가 필요 없다). 설명만 아래 줄로 뺀다.
        return ('<div class="field">'
                f'<label class="cbline"><input type="checkbox"{desc} '
                f'name="{name}" value="1"' + (" checked" if val else "")
                + f'> {ui.esc(s.label)}</label>{help_}</div>')
    if s.kind in ("select", "int"):
        cur = str(val)
        opts = "".join(
            f'<option value="{ui.esc(str(v))}"'
            f'{" selected" if str(v) == cur else ""}>{ui.esc(label)}</option>'
            for v, label in s.options)
        return (f'<div class="field"><label class="flabel" for="{fid}">'
                f'{ui.esc(s.label)}</label>'
                f'<select id="{fid}"{desc} name="{name}">{opts}</select>'
                f'{help_}</div>')
    return (f'<div class="field"><label class="flabel" for="{fid}">'
            f'{ui.esc(s.label)}</label>'
            f'<input type="text" id="{fid}"{desc} name="{name}" '
            f'value="{ui.esc(val)}" autocomplete="off">{help_}</div>')


def _shown(s):
    """이 칸이 이 모드에서 뜻이 있나 — `team_only` 칸은 팀 모드에만 있다."""
    return config.is_team() or not s.team_only


def _my_menu_card():
    """「내 메뉴」 입구 카드(이슈 #1647 판단 9 ①, 설계 6.8) — 꼴은 끝의 「단축키」 카드에 머리 아이콘 하나를 더한 것이다.
    팀 모드엔 없다(고치기 화면이 404 다). 설명은 서는 고른 칸(`ui.fold_layout()[0]`)의 이름이고 0칸이면 기본 모양 안내다."""
    if config.is_team():
        return ""
    standing = ui.fold_layout()[0]
    if standing:
        desc = f'고른 화면 {len(standing)}칸 — {" · ".join(ui.esc(lb) for _p, lb, _i in standing)}'
    else:
        desc = "고른 화면이 없다 — 메뉴는 기본 모양이다"
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("edit")} 내 메뉴</span></div>'
            f'<p class="meta">{desc}</p>'
            f'<p class="meta"><a href="{ui.base()}/settings/menu">내 메뉴 고치기</a></p></div>')


def render_page(token):
    try:
        conn = tracker.connect()
        try:
            vals = defaults.load(conn, user=auth.acting_user())
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ui.page("설정", ui.alert("조회 실패", str(e), ""),
                       active="/settings")
    cards = ""
    for gid, title in defaults.GROUPS:
        fields = "".join(_field(defaults.spec(k), vals[k])
                         for k in defaults.keys(gid) if _shown(defaults.spec(k)))
        if not fields:
            continue               # 개인 모드에서 팀 전용 칸뿐인 그룹은 카드째 없다
        cards += ('<div class="card"><div class="card-head">'
                  f'<span class="card-title">{ui.esc(title)}</span></div>'
                  f'{fields}</div>')
    body = (
        # 내 메뉴(이슈 #1647 판단 9 ①) — 고른 것이 없어도 늘 선다. 꼴은 끝의 「단축키」 카드에 머리 아이콘 하나를 더한 것이다(설계 6.8).
        # 폼 밖이다 — 「폼은 하나다」 규칙과 안 부딪힌다.
        _my_menu_card()
        + f'<form method="post" action="{ui.base()}/settings/save">'
        f'{ui.hidden("token", token)}{ui.hidden(*FORM_MARKER)}'
        + cards
        + '<div class="card"><div class="btns">'
        f'<button type="submit" class="btn wide">{ui.icon("save")} 저장'
        '</button></div></div></form>'
        '<div class="card"><div class="card-head">'
        '<span class="card-title">알림 게이트</span></div>'
        '<p class="meta">조용시간·최소 중요도·음소거는 알림 화면의 폼이 '
        '정본이다.</p>'
        # 이동은 단추가 아니라 글 링크다(단추 꼴 규칙 3, #1180) — 옛 `.btns` 줄의 `a.btn ghost`
        # 는 #760 G6-10 의 인라인 `a.btn` 겹침을 피하려던 자리였다. 글 링크엔 그 겹침이 없다.
        f'<p class="meta"><a href="{ui.base()}/notifications">알림 설정으로</a></p></div>'
        # 단축키(이슈 #349) — g 코드 글자·사용 여부는 /keys 가 정본이다.
        # 21칸 교차 검증이 SPECS 모양에 안 맞아 여기 폼엔 안 싣는다(스펙 D4).
        '<div class="card"><div class="card-head">'
        '<span class="card-title">단축키</span></div>'
        '<p class="meta">화면 이동 글자와 사용 여부는 단축키 화면이 정본이다.</p>'
        f'<p class="meta"><a href="{ui.base()}/keys">단축키 설정으로</a></p></div>')
    return ui.page("설정", body, active="/settings",
                   subtitle="판정은 각 화면, 저장은 여기서도")


def _differs(s, value, current):
    """보낸 값이 지금 값과 다른가 — bool 은 「1」/「0」 으로 접어 대조하고, 그 밖은 글자 대조."""
    if s.kind == "bool":
        return value != ("1" if current else "0")
    return value != str(current)


def handle_save(form):
    """레지스트리 순회 저장. 두 의미다(모듈 머리말) —

    - **전체 폼**(`_form=settings` 표식 있음): bool 은 **항상 쓴다**("1"/"0" —
      풀린 박스는 폼에 안 실린다), 나머지는 보낸 값.
    - **부분 POST**(표식 없음): **보낸 키만** 쓴다. bool 은 "1"/"0" 명시값만.

    둘 다 select 밖·int 밖·text 부적합은 **버리고 옛 값을 유지**한다 — 저장
    실패로 화면을 막지 않는다(발사 폼의 값 폴백과 같은 계약). 비밀값(secret)은
    빈 제출이면 그대로 둔다.

    팀 모드: 사람 설정은 `people.pref_set` 으로 자기 몫에, 팀 설정은 **바뀐 칸만** 쓴다. 바뀐 팀 설정
    칸이 있는데 `settings.team` 이 없으면 `auth.Forbidden`(403) — 쓰기 전에 가르므로 아무것도 안 쓴다.
    `Forbidden` 은 이 함수가 삼키지 않는다(받는 `except` 는 `sqlite3.Error` 뿐)."""
    def _f(key):
        return (form.get(key) or [""])[0].strip()

    full = _f(FORM_MARKER[0]) == FORM_MARKER[1]
    team = config.is_team()
    viewer = auth.acting_user()
    try:
        conn = tracker.connect()
        try:
            plan = []
            for s in defaults.SPECS:
                if s.team_only and not team:
                    continue
                name = defaults.form_name(s.key)
                if not full and not form.get(name):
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
            if team:
                cur = defaults.load(conn, user=viewer)
                plan = [(s, v) for s, v in plan
                        if s.scope == "person" or _differs(s, v, cur[s.key])]
                if any(s.scope == "team" for s, _v in plan):
                    auth.require("settings.team")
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
