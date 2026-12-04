"""단축키 화면(/keys, 이슈 #349) — 설명이 곧 설정.

`?` 키가 여기로 온다(오버레이 없음 — 설명이 두 벌이면 두 SOT, 스펙 D3).
폼 하나: 사용 스위치 · 화면 이동 표(화면 이름 옆 한 글자 입력) · 저장/공장값 ·
고정 키 표(읽기 전용). 저장 계약은 hotkeys.save — 부적합은 한 행도 안
쓰고 알림 카드로 어느 행이 왜 안 되는지 말한다(스펙 D6). 설정 화면의
"부적합은 버리고 옛 값 유지" 는 여기선 안 쓴다 — 글자 하나 바꾼 사람이
조용히 무시당하면 자기 손을 의심한다.

전체 폼(`_form=keys`)과 부분 POST(`bin/console post /keys/save hk_issues=x`)
를 표식으로 가른다(settings_page 와 같은 규칙): 전체 폼은 안 실린 스위치 =
끔, 안 실린 칸 = 미배정(콘솔 parse_qs 가 빈 값을 버리므로 비운 칸은 안 실려
온다). 부분 POST 는 보낸 칸만 현재 값 위에 덮고 스위치는 "1"/"0" 명시값만."""
import sqlite3

import auth
import hotkeys
import tracker
import ui

FORM_MARKER = ("_form", "keys")


def _k(*keys):
    return " ".join(f"<kbd>{ui.esc(k)}</kbd>" for k in keys)


# 고정 키(스펙 D9 — 재배정 없음). 렌더 문자열에 이모지·특수기호를 넣지 않는다.
FIXED = (
    (_k("g") + " 글자", "화면 이동 — 1.5초 안에 다음 글자. 그동안 레일 항목 옆에 글자 배지"),
    (_k("j") + " / " + _k("k"), "다음·이전 행으로 포커스(목록이 있는 모든 화면)"),
    (_k("Enter"), "행 열기"),
    (_k("x"), "그 행 완료·되돌리기(이슈 목록의 완료 버튼)"),
    (_k("."), "그 행의 행 메뉴 열기(상태 전환·다음으로·고정)"),
    (_k("n"), "새 이슈 — 제목 입력으로, 없으면 이슈 화면으로"),
    (_k("/"), "검색 입력으로, 없으면 검색 화면으로"),
    (_k("t"), "코드 화면의 트리 필터로(레일이 보이는 폭에서만)"),
    (_k("f"), "코드 화면의 「파일 안 찾기」 칸으로 — 칸 안에서 ↓/↑ 는 걸린 줄 사이 이동, Esc 는 필터를 풀고 그 줄에 커서를 남긴다"),
    (_k("c"), "코드 화면에서 고른 줄(없으면 커서 줄)을 코멘트 바구니에 담기 — 바구니에서 메모를 달아 세션에 보낸다"),
    (_k("↓") + " / " + _k("↑"), "코드 화면에서 커서 줄이 있으면 한 줄씩 이동(끝에서 멈춤, 줄 blame이 연 diff 안의 행도 걷는다) — PgDn/PgUp 은 한 화면씩, Shift 를 더하면 범위 선택"),
    (_k("←") + " / " + _k("→"), "코드 화면에서 캐럿을 한 글자(Ctrl 은 한 낱말) 옮김 — Home/End 는 줄 처음·끝, Shift 를 더하면 범위 선택, Esc 는 선택을 접음"),
    (_k("Ctrl") + "+" + _k("C"), "코드 화면에서 선택이 없으면 커서 줄을 복사"),
    (_k("e"), "코드 화면에서 커서 줄로 code-server 열기(그 브랜치의 워크트리가 하나일 때)"),
    (_k("b"), "코드 화면에서 줄 blame 띠 켜기·끄기(띠를 누르면 그 줄 둘레 diff가 제자리에 — 위·아래로 더 넓힌다)"),
    (_k("Enter"), "코드 화면에서 줄 blame이 켜져 있으면 커서 줄의 diff 열기·접기(그 줄 띠를 누른 것과 같다 — diff 안의 행에서는 그 diff 접기)"),
    (_k("[") + " / " + _k("]"), "코드 화면에서 줄 blame이 켜져 있으면 커서 줄에 열린 diff를 위·아래로 더 넓힘(누른 줄은 화면 제자리)"),
    (_k("Esc"), "코드 화면에서 줄 blame이 켜져 있으면 커서 줄에 열린 diff 닫기(선택이 있으면 선택 접기가 먼저, 커서는 그 줄로)"),
    (_k("o"), "코드 화면에서 커서 줄의 커밋 전체를 새 탭에(줄 blame이 켜져 있으면 찾기 띠 오른쪽 끝의 커밋 정보, 꺼져 있으면 커서 줄 오른쪽에 흐리게 뜬 커밋)"),
    (_k(".") + " / " + _k(","), "코드 화면에서 줄 blame이 켜져 있으면 다음·이전 커밋 경계 줄로(띠에 날짜·작성자가 적힌 줄)"),
    (_k("w") + " / " + _k("Shift") + "+" + _k("W"), "코드 화면에서 선택 확장·축소(낱말→따옴표→괄호→줄→블록→파일; Alt+Shift+→/← 도 같다) — Ctrl+W 는 브라우저가 탭 닫기로 쓴다"),
    # 코드 추적(이슈 #749) — 코드 화면에서만. g 를 누른 뒤 1.5초 동안은 전역 화면 이동이 먼저다.
    (_k("d"), "코드 화면에서 커서 낱말의 정의로 — 하나면 바로 가고, 여럿이면 커서 아래 목록(↓↑ 고르기 · Enter 열기 · Esc 닫기)"),
    (_k("r"), "코드 화면에서 커서 낱말의 사용처 목록(스냅샷 전체 글자 일치 100줄까지, 넘치면 끝에 검색 화면 링크)"),
    (_k("i"), "코드 화면에서 커서 낱말의 구현 — Java 타입이면 그 타입을 잇는 타입, 메서드면 그 타입들의 같은 이름 메서드"),
    (_k("u"), "코드 화면에서 커서 낱말의 상위 — Java 타입이면 부모 타입, 메서드면 부모 타입들의 같은 이름 메서드"),
    (_k("Ctrl") + "+클릭", "코드 화면에서 누른 낱말로 커서를 옮기고 정의로(맥은 Cmd+클릭) — 낱말 위 우클릭은 네 동작 메뉴, Shift+우클릭은 브라우저 메뉴"),
    (_k("e"), "편집 펴기(이슈 상세)"),
    # 마우스 없이 쓰기(이슈 #780) — 팔레트·순서 키는 단축키 켬일 때만, 나머지는 늘 켜져 있다.
    # 끝의 켜짐 조건은 화면 글이다(spec D2 의 가름 — 끈 뒤 안 되는 키를 고장으로 읽지 않게).
    (_k("Ctrl") + "+" + _k("K"), "명령 팔레트 — 화면·이슈·이 화면 버튼(포커스한 행의 동작 포함)을 이름으로 찾아 실행. # 로 시작하면 이슈만, > 는 이 화면만, ? 는 도움말. 입력칸 안에서도 된다(맥은 Cmd+K). 단축키를 켰을 때만 된다"),
    (_k("Alt") + "+" + _k("↑") + " / " + _k("↓"), "포커스한 행을 구획 안에서 한 칸 위·아래로(이슈 목록·계획) — Shift 를 더하면 구획 맨 위·맨 아래. 행 메뉴의 옮기기 버튼도 같다. 이 키는 단축키를 켰을 때만 되고, 옮기기 버튼은 단축키를 꺼도 된다"),
    (_k("↑") + " / " + _k("↓"), "행 메뉴 안에서 항목 사이 이동(끝에서 돈다) — Home/End 는 처음·끝, Esc 는 닫고 ⋯ 로, Tab 은 닫고 다음으로(보관 기간 칸은 예외). 단축키를 꺼도 된다"),
    (_k("Space"), "코드 검색 결과 행에서 그 줄 둘레 문맥 펼치기·접기(Enter 는 지금처럼 파일 열기). 단축키를 꺼도 된다"),
    (_k("Space") + " / " + _k("Enter"), "접기(▶) 열고 닫기 — 커밋·코드 화면의 접힌 파일, 결과 리포트는 Space. 단축키를 꺼도 된다"),
    # 공통 키 층(이슈 #1077) — 단축키 켬일 때 모든 화면
    (_k("↑") + " / " + _k("↓") + " 목록", "j / k 와 같다 — 다음·이전 항목(포커스가 본문이나 항목 안일 때. 화면 밖 행으로 점프하지 않는다. 작업 흐름처럼 고른 행이 있으면 그 행 다음부터). 단축키를 켰을 때만"),
    (_k("←") + " / " + _k("→"), "타일 격자에서 옆 칸, 위 하위 탭 줄에 포커스가 있으면 옆 탭"),
    # 화면 안 걷기(이슈 #1179)
    (_k("←") + " / " + _k("→") + " 보기", "보기 전환 — 포커스가 본문이면 보기 칩(차례별·상태별, 간트·진단, 최근 활동 기간 등) 앞·뒤 화면으로 바로 간다. 끝에서 감지 않는다. 간트·DB 결과·diff 처럼 가로로 굴리는 상자 안에서는 가로 스크롤이 먼저, 2단 화면의 목록·상세 안에서는 위의 목록과 상세 오가기가 먼저. 단축키를 켰을 때만"),
    (_k("b") + " 메뉴", "메뉴 접기·펴기(1180px 이상 — 왼쪽 손잡이와 같고 접힘은 기억된다). 코드 화면에서는 위의 줄 blame 띠가 먼저. 단축키를 켰을 때만"),
    (_k("z"), "집중 보기 켜기·끄기 — 메뉴를 접고 머리 줄·하위 탭을 숨기고 본문을 넓힌다(1180px 이상. 기억하지 않는다 — 다른 화면으로 가거나 새로 열면 풀린다). Esc 로도 푼다. 단축키를 켰을 때만"),
    (_k("o") + " 대화 면", "대화 면의 도구 보기를 묶음 → 줄마다 → 전부 펼침 순으로 바꾼다. 기기마다 기억한다. 단축키를 켰을 때만"),
    (_k("Enter") + " · " + _k("Space"), "스스로 포커스를 받는 항목(타일)은 Enter 로 열기, 항목 안 접이는 Space 로 열고 닫기"),
    (_k("[") + " / " + _k("]"), "하위 탭 이전·다음(코드 화면에서는 위의 diff 넓히기가 먼저)"),
    (_k("?"), "이 화면에서 먹는 키만 겹쳐 보기 — 여기(전체 목록)는 그 안의 링크"),
    (_k("m"), "화면 마킹 켜기·끄기 — 결과 리포트·문서 창에서도 된다. Esc 로도 끈다. 단축키를 켰을 때만"),
    (_k("Esc"), "입력 벗어나기 · 열린 메뉴 닫기 · 대기 중인 g 취소"),
    (_k("Ctrl") + "+" + _k("Enter"), "글상자 안에서 그 폼 제출"),
    # 결정 행 전용(이슈 #404 Ruling R14) — /decisions 대기함과 이슈 상세의
    # 결정 카드 둘 다 같은 행을 재사용해 여기서도 한 벌로 문서화한다.
    (_k("1") + "~" + _k("9"),
     "결정 행의 그 번호 선택지로 답(결정 대기함 · 이슈 상세의 결정 카드)"),
    (_k("d"), "결정 행의 기본값으로 확정"),
    (_k("u"), "자동 확정된 결정 되돌림(되돌릴 수 있음 구역)"),
)


def _current():
    conn = tracker.connect()
    try:
        return hotkeys.load(conn, auth.acting_user())
    finally:
        conn.close()


def render_page(token, *, errors=(), values=None, enabled=None):
    """values/enabled 는 저장 실패 때 제출값을 그대로 되돌려 그리기 위한 것 —
    없으면 DB 값(hotkeys.load)."""
    if values is None or enabled is None:
        try:
            cur, on = _current()
        except sqlite3.Error as e:
            return ui.page("단축키", ui.alert("조회 실패", str(e), ""),
                           active="/keys")
        values = cur if values is None else values
        enabled = on if enabled is None else enabled
    label = {p: l for p, l, _g in hotkeys.slots()}
    bad = {p for p, _why in errors}
    body = ""
    if errors:
        body += ui.alert("저장 안 됨 — 한 글자도 바뀌지 않았다",
                         " · ".join(f"{label.get(p, p)}: {why}" for p, why in errors),
                         "")
    body += ('<div class="card"><div class="card-head">'
             '<span class="card-title">단축키 사용</span></div>'
             '<label><input type="checkbox" name="hk_enabled" value="1"'
             + (" checked" if enabled else "")
             + '> 켬<span class="meta"> — 끄면 키 처리 스크립트 자체를 싣지 '
             '않는다. 레일 배지도 사라진다. 행 메뉴·접기 같은 기본 조작은 그대로다'
             '</span></label></div>')
    # 바로가기 줄(이슈 #1015)은 경로 자리에 열리는 곳을 적는다 — `ext:code` 는 사람이
    # 읽을 이름이 아니다.
    ext_url = {ui.ext_key(lid): url for lid, _l, url in ui.EXT_LINKS}

    def row(p, l, rid=False):
        v = values.get(p, "")
        cls = " bad" if p in bad else ""
        unassigned = "" if v else '<span class="meta"> 미배정</span>'
        # 팀 모드는 입력에 id 를 단다 — 주소 조각(`/keys#hk_plan`)이 「도구 모두」 안 칸을 가리키면 펼친다(결정 45)
        idattr = f'id="{hotkeys.form_name(p)}" ' if rid else ""
        return (f'<div class="row{cls}"><div class="row-main">'
                f'<div class="row-name">{ui.esc(l)}{unassigned}</div>'
                f'<div class="row-detail">{ui.esc(ext_url.get(p, p))}'
                f'{" · 새 탭" if p in ext_url else ""}</div></div>'
                f'<span class="hkin"><kbd>g</kbd> + '
                f'<input type="text" maxlength="1" {idattr}'
                f'name="{hotkeys.form_name(p)}" value="{ui.esc(v)}" '
                f'autocomplete="off" autocapitalize="off" spellcheck="false" '
                f'aria-label="{ui.esc(l)} 글자"></span></div>')

    if ui.folded():
        rows = _team_rows(row, bad)
    else:
        rows, group = "", None
        for p, l, g in hotkeys.slots():
            if g != group:
                group = g
                rows += f'<div class="sect">{ui.esc(g)}</div>'
            rows += row(p, l)
        rows = f'<div class="rows">{rows}</div>'
    body += ('<div class="card"><div class="card-head">'
             '<span class="card-title">화면 이동·바로가기 — <kbd>g</kbd> 다음 글자</span>'
             '</div><p class="meta">영문 소문자(g 제외)·숫자·, . ; 한 글자. '
             '화면·바로가기끼리 겹치면 저장되지 않는다. 비우면 미배정. '
             '바로가기는 새 탭으로 연다.</p>'
             f'{rows}</div>')
    # `.wide`(width:100%)는 **폼 안 단독 버튼용**이다(이슈 #395 C2). 짝인데
    # 한쪽에 주면 그 하나가 줄 전체 폭을 요구해 옆 버튼이 44px(coarse 최소
    # 표적)까지 눌리고, 둘의 합이 줄을 30px 넘겨 문서가 넘쳤다 — 폰 390 에서
    # 그 30px 가 fixed 하단 탭을 layout viewport(420) 기준으로 세워 다섯 칸 중
    # 마지막이 화면 밖으로 나갔다(실측). 짝은 평범한 `.btn`(flex:1) 로 폭을
    # 나눠 갖는다 — verdict.py 의 됐다/다시 짝과 같은 관용구다.
    #
    # 자리는 **고칠 수 있는 카드 바로 뒤**다(#760 G6-11) — 읽기 전용 고정 키 표
    # 뒤(문서 맨 끝)에 있어 폰에서 글자 하나 고치고 1,900px 을 내려가야 했다.
    # 「공장값으로」는 바꾼 글자를 전부 덮어쓰므로 누르기 전에 한 번 묻는다
    # (「저장」 옆 9px 이라 잘못 누르기 쉽다).
    body += ('<div class="card"><div class="btns">'
             f'<button type="submit" class="btn">{ui.icon("save")} 저장'
             '</button><button type="submit" class="btn ghost" name="reset" '
             'value="1" onclick="return confirm(\'바꾼 글자가 모두 공장값으로 '
             f'돌아간다. 되돌릴까요?\')">{ui.icon("undo")} 공장값으로</button>'
             '</div></div>')
    fixed = "".join(
        f'<div class="row"><div class="row-main"><div class="row-name">{k}</div>'
        f'<div class="row-detail">{ui.esc(d)}</div></div></div>' for k, d in FIXED)
    body += ('<div class="card"><div class="card-head">'
             '<span class="card-title">목록·폼 키(고정)</span></div>'
             '<p class="meta">입력란 밖에서 듣는다. 한글 모드에서도 자판 자리로 '
             '판정한다. Ctrl·Alt 가 붙은 키는 브라우저 몫이다(표에 적힌 것은 예외, '
             'Ctrl+K 는 입력란 안에서도 듣는다).</p>'
             f'<div class="rows">{fixed}</div></div>')
    body = (f'<form method="post" action="{ui.base()}/keys/save">'
            f'{ui.hidden("token", token)}{ui.hidden(*FORM_MARKER)}'
            + body + '</form>')
    return ui.page("단축키", body, active="/keys",
                   subtitle="입력란 밖에서 듣는다(Ctrl+K 는 안에서도) · ? 로 언제든")


def _team_rows(row, bad):
    """팀 모드와 개인 접힌 메뉴(#1647)의 등재표(이슈 #1346 결정 7·45) — 첫 단계를 머리 없이 맨 위에, 나머지는
    「도구 모두」 `<details>` 하나 안에(맡길 거리가 머리 없이 맨 앞, 그 뒤 지금 묶음 머리·순서, 끝에 바로가기). 처음은 닫힘이고 레일의 펼침
    기억과는 따로다. 저장 오류가 그 안 칸에 있으면 펼친 채 그린다. 모든 칸(`hotkeys.slots()`)이 한 번씩 선다."""
    screens = ui.fold_screens()
    top = "".join(row(p, l, True) for p, l, _g, first in screens if first)
    inner, group, folded = "", None, []
    for p, l, g, first in screens:
        if first:
            continue
        if g and g != group:
            inner += f'<div class="sect">{ui.esc(g)}</div>'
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
    loc 가 비면 body 가 화면(거절·실패)이다."""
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
            # 적재가 이미 비워 둔 칸은 빈 채로 저장된다(#1434) — 사람이 지운 칸만 미배정으로 거절한다(D6).
            keep_empty = frozenset(p for p, ch in cur.items() if ch == "")
            try:
                hotkeys.save(conn, mapping, enabled, me, keep_empty)
            except ValueError as e:
                return 400, render_page(_f("token"), errors=e.args[0],
                                        values=mapping, enabled=enabled), ""
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 200, ui.page("단축키", ui.alert("저장 실패", str(e), ""),
                            active="/keys"), ""
    return 200, "", "/keys"
