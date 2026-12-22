"""행 → 판 공용 부품(이슈 #2308 판 2, 판단 4·5·13·14·16) — 목록 한 건은 누르는 자리 하나고, 동작은 판에서 한다.

맡길 거리·할 일·비서·달력 폰 「일」 행이 쓰고, #2280 의 지금·이슈 화면이 같은 부품을 이어 쓴다. 서버는 행 하나를 이렇게 그린다.

- 뿌리 `.rp-row`(`data-nav-item` — j/k 가 걷는 항목, `data-key` — 조각이 다시 끼워져도 같은 행을 다시 찾는 열쇠).
- 보이는 것은 머리 아이콘(단추 꼴 없음) · 두 줄(제목 `.rp-t`, 꼬리 `.rp-tail`) · 끝 `chevron_right`(`--muted`, 누르는
  자리가 아니다 — 행 전체가 누르는 자리다). 행 안에 보이는 단추·폼은 0 이다. 행 안 링크(메일 제목·할 일 글의 `#N`)는 링크로
  남는다 — 링크 밖을 누르면 판이 열린다.
- 동작은 숨은 `.rp-acts` 안에 둔다. 자식 하나가 판의 줄 하나다(`details.rowmenu` 는 그 안 `.rmenu` 항목을 줄로 편다).
  주 동작 하나는 `data-rp-primary` 를 단 칸 안에 둔다 — 판 맨 아래 채운 단추 하나가 된다. 위험 동작은 `data-rp-danger`
  (`--danger` 글자), 한 번 더 눌러야 실행하는 동작은 `data-rp-confirm="<두 번째 글>"`.
- 판에만 보이는 덧정보(펼침에 있던 합격선·판정 같은 것)는 숨은 `.rp-info` 에 둔다.
- 폰 누름의 도착지(이슈 #20169) — 폰에서 행을 누르면 도착지로 바로 가고, 길게 누르면 시트다. 도착지는 `data-rp-go`(`GO`)를 단
  줄의 링크, 그런 줄이 없으면 주 동작 칸이 링크 하나일 때 그 링크다. 주 동작이 바꾸는 폼(했다·맡기기·이슈로 만들기)인 행은 그냥
  가는 「열기」 링크 줄에 `GO` 를 단다 — 바꾸는 동작에는 달지 않는다. 둘 다 없으면 누름도 시트다.

판을 여는 쪽은 `web/rowpanel.js` 다 — 폰 판정(`(max-width:1179px) and (pointer:coarse)`)이면 공통 밀기 엔진의 상세 시트
(`web/swipe.js` `detail`, `web/sheet.js` 껍데기), 아니면 오른쪽 판. 판의 줄은 행 동작의 복제이고 누르면 행의 원래 단추·링크를
누른다 — 화면 스크립트의 처리(맡기기 10초 유예, 했다 10초 유예)를 그대로 탄다."""
import ui

CUE = "chevron_right"
# 행이 판을 연다는 표식(접근성) — 판(`aside#rp-panel`, web/rowpanel.js 가 짓는다)을 가리키고, 열린 행은 스크립트가 true 로 바꾼다.
# `role="button"` 은 두지 않는다 — 행 안에 링크(메일 제목·`#N`)가 살아 있어 단추 안 링크(겹친 누름 요소)가 된다
ARIA = ' aria-controls="rp-panel" aria-expanded="false"'
# 행 표식(이슈 #2349) — `attrs` 로 붙인다. FULL: 폰 상세 시트를 92% 로 연다(결정 판). KEEP: 판이 열린 동안 조각이 다시 끼워져도
# 판 DOM(고른 값)을 지키고, 행이 사라지면 닫지 않고 「이미 답했다」를 띄운다(web/rowpanel.js `resync`)
FULL = " data-rp-full"
KEEP = " data-rp-keep"
# 폰 누름의 도착지 줄(이슈 #20169) — 판 줄 가운데 그냥 가는 링크(`a[href]`, 또는 그것을 품은 칸)에만 단다. 폰에서 행을 누르면 이
# 링크를 누른 것과 같다(web/rowpanel.js `dest`). 주 동작 칸이 이미 링크 하나면 달 필요가 없다. 폼·단추에는 달지 않는다
GO = " data-rp-go"


def primary(html):
    """주 동작 칸 — 판 맨 아래 채운 단추 하나가 된다. 행 하나에 하나만 둔다."""
    return f'<div class="rp-p" data-rp-primary>{html}</div>'


def acts(lines_html, primary_html):
    """숨은 동작 묶음 — 줄들 다음에 주 동작(문서 순서가 판의 순서다)."""
    return f'<div class="rp-acts" hidden>{lines_html}{primary(primary_html) if primary_html else ""}</div>'


def info(html):
    return f'<div class="rp-info" hidden>{html}</div>' if html else ""


def late(path, text, iid):
    """판 덧줄 가운데 눌렀을 때 받아 채울 자리(이슈 #20018 판 3, web/rowpanel.js `fetchLate`) — 이슈 진단 조각. `path` 는 접두 없는 콘솔 경로,
    `text` 는 받는 동안의 글이다. 조각의 바닥 단추(`.dg-foot`)가 이 행의 주 동작이 되므로 `acts` 에 주 동작을 두지 않는다. 판이 열린
    동안 목록이 다시 그려져도 판을 다시 짓지 않고, 행이 사라져도 닫지 않는다 — 닫은 자리의 「취소」가 거기 있다."""
    return (f'<div class="rp-late" data-rp-src="{ui.esc(ui.addr(path))}" data-rp-iid="{int(iid)}" aria-live="polite">'
            f'<p class="dgn-fail">{ui.esc(text)}</p></div>')


def row(*, key, icon, title_html, tail_html, acts_html="", info_html="", cls="", attrs="", icon_html=None, href="", end_html=""):
    """두 줄 행 하나. `title_html`·`tail_html`·`acts_html` 은 이미 이스케이프된 HTML 이다.
    `icon_html` 을 주면 그것이 머리 아이콘 자리에 선다(갈래 색을 품은 아이콘 등).
    `href` 를 주면(이슈 #20018) 행 요소가 `<a>` 라 판 없이 한 번 누름에 그 주소로 간다 — 규칙은 `row1` 의 `href` 와 같다.
    `end_html` 을 주면(이슈 #20619) 끝 화살표 대신 그것이 선다 — 행 링크·글의 형제인 단추(⋯, 「맡기기」)다."""
    ic = icon_html if icon_html is not None else ui.icon(icon)
    if href:
        return (f'<a class="rp-row rp-2{(" " + cls) if cls else ""}" href="{ui.addr(ui.esc(href))}" data-nav-item '
                f'data-key="{ui.esc(key)}"{attrs}><span class="rp-ic" aria-hidden="true">{ic}</span>'
                f'<div class="rp-txt"><div class="rp-t">{title_html}</div><div class="rp-tail">{tail_html}</div></div>'
                f'<span class="msr rp-cue" aria-hidden="true">{CUE}</span></a>')
    return (f'<div class="rp-row rp-2{(" " + cls) if cls else ""}" data-nav-item data-key="{ui.esc(key)}"{attrs}{ARIA}>'
            f'<span class="rp-ic" aria-hidden="true">{ic}</span>'
            f'<div class="rp-txt"><div class="rp-t">{title_html}</div><div class="rp-tail">{tail_html}</div></div>'
            + (end_html or f'<span class="msr rp-cue" aria-hidden="true">{CUE}</span>') + f'{acts_html}{info(info_html)}</div>')


def row1(*, key, icon_html, title_html, side_html="", acts_html="", info_html="", cls="", attrs="", href=""):
    """한 줄 행 하나(이슈 #2349, 폰 48px · 데스크톱 40px) — 머리 아이콘 · 제목 한 줄 · 오른쪽 꼬리(시각 등) · 끝 화살표.
    꼬리는 `.rp-tail` 이라 판·시트가 두 줄 행과 같게 읽는다. 행 안 보이는 단추·폼은 0 이다. HTML 인자는 이미 이스케이프된 것.

    `href` 를 주면(이슈 #2348 판 4) 행 요소가 `<a>` 다 — 판을 열지 않고 한 번 누름에 그 주소로 간다(`web/rowpanel.js` 는 누른
    자리의 가장 가까운 `a` 가 행 안이면 행 자신이어도 링크로 둔다). 판이 없으니 `acts_html`·`info_html` 과 판 표식(`ARIA`)은 안
    받는다. 비면 지금껏 그대로 `<div>` 다. `href` 는 접두 없는 콘솔 경로(`/briefing/…`)나 바깥 주소다 — 접두는 여기서 `ui.addr` 가 붙이니 호출 쪽은 붙이지 마라(이중 접두)."""
    if href:
        return (f'<a class="rp-row rp-1{(" " + cls) if cls else ""}" href="{ui.addr(ui.esc(href))}" data-nav-item '
                f'data-key="{ui.esc(key)}"{attrs}>'
                f'<span class="rp-ic" aria-hidden="true">{icon_html}</span>'
                f'<div class="rp-t">{title_html}</div><span class="rp-tail">{side_html}</span>'
                f'<span class="msr rp-cue" aria-hidden="true">{CUE}</span></a>')
    return (f'<div class="rp-row rp-1{(" " + cls) if cls else ""}" data-nav-item data-key="{ui.esc(key)}"{attrs}{ARIA}>'
            f'<span class="rp-ic" aria-hidden="true">{icon_html}</span>'
            f'<div class="rp-t">{title_html}</div><span class="rp-tail">{side_html}</span>'
            f'<span class="msr rp-cue" aria-hidden="true">{CUE}</span>{acts_html}{info(info_html)}</div>')


def hint(phone, desk):
    """절 머리 아래 한 줄 안내 — 폰 글과 데스크톱 글을 함께 싣고 CSS 가 하나를 보인다."""
    return (f'<p class="rp-hint"><span class="rp-hp">{ui.esc(phone)}</span>'
            f'<span class="rp-hd">{ui.esc(desk)}</span></p>')


DESK_HINT = "행을 누르면 오른쪽 판에 동작 · 판이 열린 동안 Enter 주 동작 · j·k 다음·앞 행 · Esc 닫기"
