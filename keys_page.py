"""단축키 화면(/keys, 이슈 #349 → #2345 판단 19) — 설명이 곧 설정.

`?` 는 이 화면에서 먹는 키만 겹쳐 보인다(겹침, #1077 → #2345 판단 17) — 그 겹침 바닥의 링크가 여기(전체 목록과 글자
바꾸기)로 온다. 키 설명의 정본은 키 표 하나 `keytable`(판단 18)이다 — 겹침·툴팁 끝 키·이 화면이 같은 표를 읽는다.
폼 하나: 맨 위 거르기 칸(`f`) · 켜고 끄기(단축키 사용·익히기 알림) · 화면 이동 표(`g` 다음 글자, 2단 — 내 메뉴 먼저) ·
저장/공장값 · 고정 키(키 표 묶음별 2단 + 접이 둘, 읽기 전용) · 알아 둘 것(받는 사람 점검 물음 일곱의 답, 합격선 (5)).
저장 계약은 hotkeys.save — 부적합은 한 행도 안 쓰고 알림 카드로 어느 칸이 왜 안 되는지 말한다(스펙 D6, 판단 41). 설정 화면의
"부적합은 버리고 옛 값 유지" 는 여기선 안 쓴다 — 글자 하나 바꾼 사람이 조용히 무시당하면 자기 손을 의심한다. 저장하면
`/keys?saved=…` 로 돌아와 맨 위 한 줄이 무엇이 바뀌었는지 말한다(판단 42 — 쿼리는 `toast_url.js` 가 지운다).

전체 폼(`_form=keys`)과 부분 POST(`bin/console post /keys/save hk_issues=x`)
를 표식으로 가른다(settings_page 와 같은 규칙): 전체 폼은 안 실린 스위치 =
끔, 안 실린 칸 = 미배정(콘솔 parse_qs 가 빈 값을 버리므로 비운 칸은 안 실려
온다). 부분 POST 는 보낸 칸만 현재 값 위에 덮고 스위치는 "1"/"0" 명시값만."""
import datetime as _dt
import re
import sqlite3
import urllib.parse

import auth
import hotkeys
import keytable
import tracker
import ui

FORM_MARKER = ("_form", "keys")


def _k(*keys):
    return " ".join(f"<kbd>{ui.esc(k)}</kbd>" for k in keys)


# 고정 키(스펙 D9 — 재배정 없음). 정본은 키 표 하나 `keytable`(이슈 #2345 판단 18) — `?` 겹침·툴팁 끝 키와 같은 표다.
# 키 설명을 고치려면 여기가 아니라 `keytable.py` 를 고친다.
FIXED = keytable.fixed_rows()

# 받는 사람 점검(2026-12-04) 물음 일곱의 답 — 합격선 (5). 답은 판단 표와 지금 코드에서 옮겼다(새로 정하지 않는다):
# 숫자 키 판단 32·`keys.js` answerRow(포커스를 품은 행) · r 판단 24~26·`kbdbase.js` back(포커스만 옮긴다) · 글자 바꾸기 판단 19 ·
# 저장 자리 판단 49·`hotkeys.save`(people.pref — 개인 모드 setting 표, 팀 모드 사람마다)·`keys.js` wd.hkpromo(localStorage) ·
# 표지 판단 11~13·33·`keys.js` labels · f 판단 51·`keys.js` focusFind · 칸 안 `keys.js` keydown 의 editing(`kbdbase.isEdit`).
NOTES = (
    "결정이 여럿이면 숫자 키·d·u 는 포커스가 있는 행(j·k 로 옮겨 간 결정 행)의 결정에 답한다. 결정 행에 포커스가 없으면 "
    "숫자 키는 먹지 않는다. 숫자 키로 친 답만 10초 뒤 보낸다 — 그동안 Esc 는 되돌리고 Enter 는 지금 보낸다. d·u 는 바로 보낸다.",
    "r 로 들어간 글 칸은 Ctrl Enter 로 보낸다(댓글·결정 칸은 기록, 대화 면은 세션에 보내기). Esc 는 칸에서 나와 들어오기 전 "
    "자리로 포커스만 옮기므로 쓰던 글은 칸에 그대로 남는다.",
    "g 다음 글자는 이 화면의 「화면 이동 — g 다음 글자」 표에서 바꾸고 「저장」으로 저장한다. 고정 키의 글쇠는 바꿀 수 없다.",
    "단축키 사용·익히기 알림(알림 줄의 「그만 보기」도 이 스위치를 끈다)·바꾼 글자는 관제소에 사람 설정으로 저장된다 — 브라우저나 "
    "기기를 바꿔도 같고, 팀 모드에서는 사람마다 따로다. 같은 키 알림을 오늘 이미 보였는지만 이 브라우저가 기억한다.",
    "; 표지 글자는 s a d f j k l e w c m p g h 로 짓는다 — 한 글자와 두 글자가 섞이고, 두 글자 표지의 앞 글자는 한 글자 표지로 "
    "쓰지 않는다(대상이 40개 이상이면 마흔째부터 세 글자, 쉰셋째부터 네 글자로 잇는다 — 앞 대상의 글자는 대상 수가 바뀌어도 그대로다). 링크·고르기 칸 같은 나머지는 "
    "u i o n t r v b x z y q 로 시작하는 두 글자이고, 창 왼쪽 메뉴와 탭 줄에도 함께 선다. 표지가 떠 있는 동안은 글자를 표지만 읽는다 — j·k·g 같은 맨 글쇠도 "
    "표지 글자로 읽히고 표지에 없는 글자는 버린다. Esc 로 거둔다.",
    "f 는 이 화면의 필터 칸으로 간다. 필터 칸이 없는 화면이면 코드 화면의 「파일 안 찾기」, 코드 첫 화면의 찾기 칸 차례로 "
    "찾고, 셋 다 없으면 아무 일도 하지 않는다.",
    "글 칸·검색 칸·고르기 칸 안에서는 글자 하나 키가 먹지 않고 친 글자가 칸에 들어간다. 칸 안에서도 되는 것은 Esc(칸에서 "
    "나오기)·Ctrl Enter(글 칸 보내기)·Ctrl K·Shift 두 번, 필터 칸의 아래 화살표·Enter 다.",
)

_TITLE_REJECT = "저장 안 됨 — 저장된 글자는 그대로다"
_DUP = re.compile(r"^'(.)' 가 ")
_HHMM = re.compile(r"\d\d:\d\d")


def _batchim(word):
    """끝 글자에 받침이 있나 — 한글 음절만 본다(영문·숫자는 받침 없음으로 읽는다: 「DB를」)."""
    c = (word or " ")[-1]
    return "가" <= c <= "힣" and (ord(c) - 0xAC00) % 28 != 0


def _ga(w):
    return "이" if _batchim(w) else "가"


def _eul(w):
    return "을" if _batchim(w) else "를"


def _gwa(w):
    return "과" if _batchim(w) else "와"


def _labels():
    return {p: l for p, l, _g in hotkeys.slots()}


def why_empty(path, mapping):
    """글자 없는 칸 옆 한 줄(판단 48) — 공장값과 그 글자를 지금 쓰는 칸. 날짜는 뺀다. 공장값이 없거나 아무도 안 쓰면 「글자 없음」."""
    fac = hotkeys.factory().get(path, "")
    if not fac:
        return "글자 없음"
    label = _labels()
    holders = [label.get(q, q) for q, ch in mapping.items() if ch == fac and q != path]
    if not holders:
        return "글자 없음"
    who = "·".join(holders)
    return f"글자 없음 — 공장값 「{fac}」 를 {who}{_ga(who)} 쓴다"


def reject_text(errors, label, changed=()):
    """(제목, 본문 HTML) — 저장 거절 알림(판단 41). 겹침이면 두 칸 이름과 글자 + 「겹친 칸으로」 링크(고친 칸이 있으면 그 칸,
    없으면 오류 차례의 첫 칸), 그 밖 오류는 지금처럼 「이름: 까닭」. 겹침은 `hotkeys.validate` 의 「'c' 가 … 와 겹친다」 꼴로 읽는다."""
    groups, other = {}, []
    for p, why in errors:
        m = _DUP.match(why)
        if m:
            groups.setdefault(m.group(1), []).append(p)
        else:
            other.append((p, why))
    parts = []
    if groups:
        pick = next(((c, ps) for c, ps in groups.items() if any(p in changed for p in ps)), next(iter(groups.items())))
        c, ps = pick
        a = next((p for p in ps if p in changed), ps[0])
        rest = [p for p in ps if p != a]
        lb = lambda p: label.get(p, p)  # noqa: E731
        parts.append(ui.esc(f"고친 칸 하나가 다른 칸과 겹친다: {lb(a)} 「{c}」 와 {'·'.join(lb(p) for p in rest)} 「{c}」. "
                            "표에 친 글자는 남겨 두었다.")
                     + f' <a class="kjump" href="#{hotkeys.form_name(a)}">겹친 칸으로</a>')
        # 다른 글자의 겹침이 더 있으면 그 칸들은 「이름: 까닭」 꼴로 뒤에 잇는다
        other = [(p, why) for p, why in errors if _DUP.match(why) and p not in ps] + other
    if other:
        parts.append(ui.esc(" · ".join(f"{label.get(p, p)}: {why}" for p, why in other)))
    return _TITLE_REJECT, " · ".join(parts)


def _q1(query, key):
    v = (query or {}).get(key, "")
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    return v if isinstance(v, str) else ""


def saved_line(query):
    """저장한 뒤 맨 위 한 줄(판단 42) — `/keys?saved=HH:MM&n=N&chg=칸:옛:새` 에서. 꼴이 아니면 빈 글(그리지 않는다)."""
    t, n = _q1(query, "saved"), _q1(query, "n")
    if not _HHMM.fullmatch(t) or not n.isdigit():
        return ""
    if int(n) == 0:
        return f"저장했다 — {t}. 바뀐 칸 없음"
    out = f"저장했다 — {t}. 바뀐 칸 {int(n)}"
    chg = _q1(query, "chg").split(":")
    names = {hotkeys.form_name(p): l for p, l, _g in hotkeys.slots()}
    if len(chg) == 3 and chg[0] in names and all(c == "" or hotkeys.HK_RE.match(c) for c in chg[1:]):
        name, old, new = names[chg[0]], chg[1], chg[2]
        frm = f"「{old}」 에서" if old else "글자 없음에서"
        to = f"「{new}」 로" if new else "글자 없음으로"
        out += f" — {name}{_eul(name)} {frm} {to}"
    return out


def _current():
    conn = tracker.connect()
    try:
        return hotkeys.load(conn, auth.acting_user())
    finally:
        conn.close()


def _group_head(g):
    return g if g == "바로가기" else f"{g} 묶음"


def _fixed_card(today, at=""):
    """고정 키 카드(판단 19) — 키 표 묶음별 2단, 줄은 글쇠 · 하는 일(d) · 흐린 긴 설명(more) · 「새」/「바뀜」. 접이 둘은 닫혀 선다.
    줄마다 `data-kr`(키 표의 줄 열쇠 — 검색 창이 가리키는 바로 그 줄, 이슈 #20485 6-1 판단 31·58), 뿌리에 `data-kr-at`(주소 `at`)."""
    rk = {id(r): k for k, r, _fold in keytable.row_keys()}

    def line(r, fold=""):
        more = r.more
        if fold == "코드 화면에서만":
            # 접이 머리가 이미 「코드 화면에서만」이다 — 옛 글 머리의 「코드 화면에서 …」 를 되풀이하지 않는다
            more = re.sub(r"^코드 화면(에서|의) ", "", more)
        tag = keytable.fresh(r, today)
        return (f'<p data-kr="{ui.esc(rk.get(id(r), keytable.row_key(r, fold)))}">'
                f"<span>{keytable.key_html(r.keys, r.alt)}</span><span>{ui.esc(r.d)}"
                + (f" · {ui.esc(r.where)}" if r.where else "")
                + (f"<em>{tag}{' — ' + ui.esc(r.chg) if tag == '바뀜' else ''}</em>" if tag else "")
                + (f"<small>{ui.esc(more)}</small>" if more else "") + "</span></p>")

    body = ""
    for g in keytable.GROUPS:
        rows = [r for r in keytable.ROWS if r.grp == g]
        if rows:
            body += f"<section><h3>{ui.esc(g)}</h3>" + "".join(line(r) for r in rows) + "</section>"
    for t, rows in keytable.FOLDS:
        body += (f'<details><summary>{ui.icon("expand_more")}<span>{ui.esc(t)}</span> — {len(rows)}개</summary>'
                 + "".join(line(r, t) for r in rows) + "</details>")
    return ('<div class="card"><h2>고정 키</h2>'
            '<p class="meta">입력란 밖에서 듣는다. 한글 모드에서도 자판 자리로 '
            '판정한다. Ctrl·Alt 가 붙은 키는 브라우저 몫이다(표에 적힌 것은 예외, '
            'Ctrl+K 는 입력란 안에서도 듣는다).</p>'
            f'<div data-kr-at="{ui.esc(at)}">{body}{ui.filter_zero("키가")}</div></div>')


def render_page(token, *, errors=(), values=None, enabled=None, promo=None, changed=(), query=None, today=None):
    """values/enabled/promo 는 저장 실패 때 제출값을 그대로 되돌려 그리기 위한 것 —
    없으면 DB 값(hotkeys.load)·캐시(익히기 알림). `changed` 는 거절 때 사람이 고친 칸(「겹친 칸으로」 링크가 그 칸으로),
    `query` 는 GET 쿼리(parse_qs 꼴 — 저장한 뒤 한 줄), `today` 는 「새」·「바뀜」 30일 셈의 오늘(시험용)."""
    if values is None or enabled is None:
        try:
            cur, on = _current()
        except sqlite3.Error as e:
            return ui.page("단축키", ui.alert("조회 실패", str(e), act=ui.reread()),
                           active="/keys")
        values = cur if values is None else values
        enabled = on if enabled is None else enabled
    if promo is None:
        promo = ui.hotkeys_promo()
    label = _labels()
    bad = {p for p, _why in errors}
    body = ""
    # 맨 위 거르기 칸(판단 19·21) — 고정 키 줄을 치는 대로 거른다(keys_page.js). 공용 거르기 칸(`ui.filter_box`, 이슈 #20007
    # 판 3) — 칸 안 f 와 읽는 이의 키 알림(aria-keyshortcuts)은 단축키 켬일 때만(판단 28 — 끄면 f 가 먹지 않는다), 친 글은
    # 주소 `q` 에 남는다(4절). 거르는 동안 「켜고 끄기」와 고칠 수 있는 키 카드는 접힌다(`data-wd-fhide`).
    q = ((query or {}).get("q") or [""])[0][:200]
    body += '<div class="fbox-bar">' + ui.filter_box("키·하는 일", "키", q=q, keys=("f",)) + '</div>'
    if errors:
        title, detail = reject_text(errors, label, changed)
        body += f'<div class="alert" role="alert"><b>{ui.icon("report_problem")}{ui.esc(title)}</b>{detail}</div>'
    done = saved_line(query)
    if done and not errors:
        body += f'<p role="status">{ui.icon("check_circle")}<span>{ui.esc(done)}</span></p>'
    body += ('<div class="card" data-wd-fhide><h2>켜고 끄기</h2>'
             '<label><input type="checkbox" name="hk_enabled" value="1"' + (" checked" if enabled else "")
             + '><span>단축키 사용<span class="meta">끄면 글자 하나짜리 키가 모두 쉬고 레일 글자·칸 안 안내·툴팁의 키가 '
             '사라진다. 레일 맨 아래 「단축키 꺼짐 — 켜기」가 이 화면으로 돌아오는 길이다. Ctrl+K·Shift 두 번·행 메뉴의 화살표는 '
             '그대로다. 글 칸에서 Esc 로 들어오기 전 자리로 가기·필터 칸의 아래 화살표·Enter 도 살고, 행 메뉴·접기 같은 기본 조작은 그대로다'
             '</span></span></label>'
             '<label><input type="checkbox" name="hk_promo" value="1"' + (" checked" if promo else "")
             + '><span>익히기 알림<span class="meta">단축키가 있는 단추를 마우스로 누르면 왼쪽 아래에 「다음엔 키로」 한 줄 — '
             '같은 키는 하루 한 번</span></span></label></div>')
    # 바로가기 줄(이슈 #1015)은 경로 자리에 「새 탭」을 적는다 — `ext:code` 는 사람이 읽을 이름이 아니다.
    ext_url = {ui.ext_key(lid): url for lid, _l, url in ui.EXT_LINKS}

    def note(p, v):
        """칸 옆 한 줄 — 거절된 칸은 까닭(겹침이면 상대 칸), 글자 없는 칸은 「글자 없음」 까닭(판단 41·48). 이름 밑 한 줄에 서서
        행 높이를 안 바꾼다(12항 7 — 넘치면 말줄임, 온 글은 title). 글은 span 에 — 말줄임은 flex 의 이름 없는 글 상자에 안 먹는다."""
        if p in bad:
            others = [label.get(q, q) for q in bad if q != p and v and values.get(q, "") == v]
            if others:
                who = "·".join(others)
                why = f"「{v}」 가 {who}{_gwa(who)} 겹친다"
            else:
                why = next(w for q, w in errors if q == p)
            return f'<small title="{ui.esc(why)}">{ui.icon("report_problem")}<span>{ui.esc(why)}</span></small>'
        if not v:
            why = why_empty(p, values)
            return f'<small title="{ui.esc(why)}">{ui.icon("warning_amber")}<span>{ui.esc(why)}</span></small>'
        return ""

    def row(p, l, rid=True):
        v = values.get(p, "")
        cls = " bad" if p in bad else ""
        # 입력에 id 를 단다 — 주소 조각(`/keys#hk_plan`)이 「도구 모두」 안 칸을 가리키면 펼치고(결정 45), 거절 알림의
        # 「겹친 칸으로」(a.kjump, 판단 41)가 그 칸으로 뛴다.
        idattr = f'id="{hotkeys.form_name(p)}" ' if rid else ""
        where = "새 탭" if p in ext_url else p
        return (f'<div class="row{cls}"><span class="hkin"><kbd>g</kbd>'
                f'<input type="text" maxlength="1" {idattr}'
                f'name="{hotkeys.form_name(p)}" value="{ui.esc(v)}" '
                f'autocomplete="off" autocapitalize="off" spellcheck="false" '
                f'aria-label="{ui.esc(l)} 글자"></span>'
                f'<div class="row-main"><span class="row-name">{ui.esc(l)}</span>'
                f'<span class="row-detail">{ui.esc(where)}</span></div>{note(p, v)}</div>')

    if ui.folded():
        rows = _team_rows(row, bad)
    else:
        rows, group = "", None
        for p, l, g in hotkeys.slots():
            if g != group:
                group = g
                rows += f'<div class="sect">{ui.esc(_group_head(g))}</div>'
            rows += row(p, l)
        rows = f'<div class="rows">{rows}</div>'
    # 단추는 고칠 수 있는 카드 끝이다(#760 G6-11) — 읽기 전용 고정 키 표 뒤(문서 맨 끝)에 있어 폰에서 글자 하나 고치고
    # 1,900px 을 내려가야 했다. 채운 단추는 「저장」 하나(판단 19), 「공장값으로」는 테두리(ghost)이고 바꾼 글자를 전부
    # 덮어쓰므로 누르기 전에 한 번 묻는다. 짝에 `.wide` 를 주지 않는다(이슈 #395 C2 — 한쪽이 줄 전체 폭을 요구해 폰 문서가 넘쳤다).
    body += ('<div class="card" data-wd-fhide><h2>화면 이동 — <kbd>g</kbd> 다음 글자</h2>'
             '<p class="meta">영문 소문자(g 제외)·숫자·, . ; 한 글자. '
             '화면·바로가기끼리 겹치면 저장되지 않는다. 비우면 글자 없음. '
             '바로가기는 새 탭으로 연다.</p>'
             f'{rows}{fixed_rows()}'
             '<div class="btns">'
             f'<button type="submit" class="btn pri">{ui.icon("save")} 저장'
             '</button><button type="submit" class="btn ghost" name="reset" '
             'value="1" onclick="return confirm(\'바꾼 글자가 모두 공장값으로 '
             f'돌아간다. 되돌릴까요?\')">{ui.icon("undo")} 공장값으로</button>'
             '</div></div>')
    body += _fixed_card(today or _dt.date.today(), ((query or {}).get("at") or [""])[0][:200])
    body += ('<div class="card"><h2>알아 둘 것</h2><ul>'
             + "".join(f"<li>{ui.esc(n)}</li>" for n in NOTES) + "</ul></div>")
    body = (f'<form method="post" action="{ui.base()}/keys/save" data-draft="keys"{" data-draft-redrawn" if errors else ""}>'
            f'{ui.hidden("token", token)}{ui.hidden(*FORM_MARKER)}'
            + body + f'</form><script>{ui.FILTERBOX_JS}</script><script>{ui.LANDING_JS}</script><script>{ui.KEYS_PAGE_JS}</script>')
    return ui.page("단축키", body, active="/keys",
                   subtitle="입력란 밖에서 듣는다(Ctrl+K 는 안에서도) · ? 로 언제든")


def fixed_rows():
    """고정 `g` 글자(`ui.HOTKEY_FIXED`, 이슈 #20179 판 4 작업 7 — r1 판단 33·50)의 읽기만 하는 줄 — 글자 칸 자리에 글쇠 둘이 서고 폼 칸이
    없다(저장에 안 실린다). 다른 칸이 이 글자를 고르면 `hotkeys.validate` 가 거절한다."""
    out = "".join(f'<div class="row ro" data-keyfix="{ui.esc(ch)}"><span class="hkin"><kbd>g</kbd><kbd>{ui.esc(ch)}</kbd></span>'
                  f'<div class="row-main"><span class="row-name">{ui.esc(what)}</span>'
                  '<span class="row-detail">고정 — 바꾸지 않는다. 어느 화면에서나 고르개 판을 연다</span></div></div>'
                  for ch, what in ui.HOTKEY_FIXED.items())
    return f'<div class="sect">고정</div><div class="rows">{out}</div>' if out else ""


def _team_rows(row, bad):
    """팀 모드와 개인 접힌 메뉴(#1647)의 등재표(이슈 #1346 결정 7·45) — 첫 단계(내 메뉴)를 머리 없이 맨 위에, 나머지는
    「도구 모두」 `<details>` 하나 안에(맡길 거리가 머리 없이 맨 앞, 그 뒤 지금 묶음 머리·순서, 끝에 바로가기). 처음은 닫힘이고 레일의 펼침
    기억과는 따로다. 저장 오류가 그 안 칸에 있으면 펼친 채 그린다. 모든 칸(`hotkeys.slots()`)이 한 번씩 선다."""
    screens = ui.fold_screens()
    top = "".join(row(p, l, True) for p, l, _g, first in screens if first)
    inner, group, folded = "", None, []
    for p, l, g, first in screens:
        if first:
            continue
        if g and g != group:
            inner += f'<div class="sect">{ui.esc(_group_head(g))}</div>'
        group = g
        inner += row(p, l, True)
        folded.append(p)
    ext = [(p, l) for p, l, g in hotkeys.slots() if g == "바로가기" and p.startswith("ext:")]
    if ext:
        inner += '<div class="sect">바로가기</div>' + "".join(row(p, l, True) for p, l in ext)
        folded += [p for p, _l in ext]
    opened = " open" if any(p in bad for p in folded) else ""
    return (f'<div class="rows">{top}</div>'
            f'<details class="kfold"{opened}><summary>도구 모두</summary>'
            f'<div class="rows">{inner}</div></details>')


def handle_save(form):
    """(code, body, loc) — settings_page.handle_save 와 같은 반환 계약.
    loc 가 비면 body 가 화면(거절·실패)이다. 성공 loc 는 `/keys?saved=HH:MM&n=바뀐 칸 수[&chg=칸:옛:새]`(판단 42 — 첫 바뀐 칸 하나)."""
    def _f(key):
        return (form.get(key) or [""])[0].strip()

    full = _f(FORM_MARKER[0]) == FORM_MARKER[1]
    try:
        conn = tracker.connect()
        try:
            me = auth.acting_user()
            cur, on = hotkeys.load(conn, me)
            if _f("reset") == "1":
                mapping = hotkeys.factory()
            else:
                mapping = dict(cur)
                for p, _l, _g in hotkeys.slots():
                    name = hotkeys.form_name(p)
                    if full or name in form:
                        mapping[p] = _f(name)
            if full:
                enabled = _f("hk_enabled") == "1"
            elif _f("hk_enabled") in ("0", "1"):
                enabled = _f("hk_enabled") == "1"
            else:
                enabled = on
            # 익히기 알림(판단 49) — 전체 폼은 스위치 규칙(안 실리면 끔), 부분 POST(알림 줄의 「그만 보기」)는 "0"/"1" 명시값만.
            if full:
                promo = _f("hk_promo") == "1"
            elif _f("hk_promo") in ("0", "1"):
                promo = _f("hk_promo") == "1"
            else:
                promo = None
            changed = [p for p, _l, _g in hotkeys.slots() if mapping.get(p, "") != cur.get(p, "")]
            # 적재가 이미 비워 둔 칸은 빈 채로 저장된다(#1434) — 사람이 지운 칸만 미배정으로 거절한다(D6).
            keep_empty = frozenset(p for p, ch in cur.items() if ch == "")
            try:
                hotkeys.save(conn, mapping, enabled, me, keep_empty, promo=promo)
            except ValueError as e:
                return 400, render_page(_f("token"), errors=e.args[0], values=mapping, enabled=enabled,
                                        promo=promo, changed=changed), ""
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 200, ui.page("단축키", ui.alert("저장 실패", str(e), ""),
                            active="/keys"), ""
    q = {"saved": _dt.datetime.now().strftime("%H:%M"), "n": str(len(changed))}
    if changed:
        p = changed[0]
        q["chg"] = f"{hotkeys.form_name(p)}:{cur.get(p, '')}:{mapping.get(p, '')}"
    return 200, "", "/keys?" + urllib.parse.urlencode(q, safe=":")
