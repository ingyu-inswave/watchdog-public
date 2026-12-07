"""폰 메뉴 하단 시트(이슈 #522) — 브라우저 없이 잴 수 있는 것만 잰다.

손짓의 *결과*(끌면 닫히나, 훑으면 옆 그룹으로 가나)는 원리적으로 여기서 못 본다 —
그 자리는 `tests/live/phone-sheet.mjs` 다. 여기서 재는 것은 **계약**이다:
목록의 출처가 하나인가 · 닫기 문턱 식이 손가락이 갈 수 있는 거리를 보는가 ·
CSS 와 JS 가 같은 문턱을 보는가 · 패널(chrome=False)에서 통째로 빠지는가.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import icon_scan  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole, css_rule, inline_assets  # noqa: E402


# ── 목록의 출처는 하나다(ESQD-141) ────────────────────────────────────────

# 화면 경로처럼 생긴 문자열 리터럴. `'/'` 한 글자(접두 검사)는 안 잡는다 —
# 그건 목록이 아니라 "내부 경로인가" 가드다.
PATH_LITERAL = re.compile(r"""['"]/[a-z][a-z0-9/_-]*['"]""")


def test_sheet_holds_no_screen_list_of_its_own():
    """시트가 제 목록을 들면 드로어와 순서가 갈린다(ESQD-141).

    드로어·홈 타일·등재표가 `drawer_items()` 하나를 도는 것과 같은 계약을,
    시트에서는 **DOM 을 읽는 것**으로 지킨다. 그래서 `SHEET_JS` 안에는 화면
    경로가 한 개도 있으면 안 된다 — 하나라도 적는 순간 그게 두 번째 목록의
    씨앗이다."""
    found = PATH_LITERAL.findall(ui.SHEET_JS)
    assert not found, f"SHEET_JS 가 화면 경로를 들고 있다: {found}"


def test_sheet_reads_the_drawer_and_the_tab_bar():
    """읽는 자리를 못 박는다 — 이 둘이 바뀌면 시트가 조용히 빈다."""
    assert "aside.drawer" in ui.SHEET_JS
    assert "getAttribute('data-g')" in ui.SHEET_JS
    assert "querySelectorAll('a[href]')" in ui.SHEET_JS


def test_drawer_renders_what_the_sheet_reads():
    """시트가 읽는 표식이 드로어에 실제로 실린다 — 위 테스트의 뒷면.

    문자열이 `SHEET_JS` 에 있다는 것만으로는 초록이 거짓말을 한다: 드로어가
    `data-g` 를 안 내면 시트의 그룹 목록이 통째로 빈다."""
    html = ui.drawer("/issues")
    for gpath, glabel, gic in ui.NAV:
        items = ui.drawer_items(gpath, glabel, gic)
        if not items:
            continue
        # 절 머리의 `data-g` 는 하단 탭의 href(`group_root`)와 같아야 한다 — 시트는 하단 탭
        # href 로 그룹을 세우고 이 속성으로 절을 그 그룹에 잇는다(판 E: 그룹 키 `/docs` 와
        # 하단 탭 도착지 `/meetings` 가 갈라졌다).
        assert f'data-g="{ui.group_root(gpath)}"' in html, gpath
        assert f'<a href="{ui.group_root(gpath)}"' in ui.nav("/issues"), gpath
        for path, label, icname in items:
            # 하위 항목마다 아이콘 span 이 붙는다 — 시트의 2열 목록이 이걸 쓴다.
            assert (f'<a class="ditem sub" href="{path}"' in html
                    or f'<a class="ditem sub on" href="{path}"' in html), path
            assert f'<span class="msr" aria-hidden="true">{icname}</span>' in html, (path, icname)


def test_external_links_stay_out_of_the_sheet(site_code_link):
    """바로가기 절은 `data-g` 가 없다 — 시트가 그 아래 항목을 그룹으로 삼으면
    콘솔 밖 URL 이 화면 목록에 선다. 바로가기는 사이트 `[[links]]` 줄로 세운다(관제소 레인엔 플러그인
    바로가기가 없다)."""
    html = ui.drawer("/")
    i = html.index("바로가기")
    sect = html[html.rindex('<div class="dsect', 0, i):i]
    assert "data-g=" not in sect
    for _id, _label, url in ui.EXT_LINKS:
        assert url in html          # 드로어엔 있고
    assert "data-g" in html         # 진짜 그룹 절은 따로 있다


# ── 아이콘 열이 폰트 그물에 잡히는가(함정 7) ──────────────────────────────

def test_subnav_icon_column_is_seen_by_the_icon_gate(monkeypatch):
    """`SUBNAV` 셋째 열은 튜플 원소라 `icon_scan` 의 정규식 셋 중 어느 것도
    못 본다 — 상수 테이블 목록에 들어 있어야 폰트 대조를 받는다. 결함을 심어
    그물이 그걸 정말 세는지 본다."""
    fake = dict(ui.SUBNAV)
    fake["/inbox"] = (("/inbox", "인박스", "zz_not_a_real_icon"),)
    monkeypatch.setattr(ui, "SUBNAV", fake)
    assert "zz_not_a_real_icon" in icon_scan._constant_icons()

    extra = dict(ui.DRAWER_EXTRA)
    extra["/issues"] = (("/x-extra", "엑스트라", "zz_extra_icon"),)
    monkeypatch.setattr(ui, "DRAWER_EXTRA", extra)
    assert "zz_extra_icon" in icon_scan._constant_icons()


def test_every_subnav_item_is_a_triple_with_an_icon():
    for group, items in ui.SUBNAV.items():
        for item in items:
            assert len(item) == 3, (group, item)
            assert item[2], (group, item)
    for group, items in ui.DRAWER_EXTRA.items():
        for item in items:
            assert len(item) == 3, (group, item)
            assert item[2], (group, item)


# ── 닫기 문턱 ────────────────────────────────────────────────────────────

NEED = re.compile(
    r"var room = window\.innerHeight - sd\.y0;\s*"
    r"var need = Math\.max\((\d+), Math\.min\((\d+), room \* ([0-9.]+)\)\);")


def _need():
    m = NEED.search(ui.SHEET_JS)
    assert m, "닫기 문턱 식을 못 찾았다 — 식의 꼴이 바뀌었으면 이 그물도 같이 고쳐라"
    lo, hi, k = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return lo, hi, (lambda room: max(lo, min(hi, room * k)))


def test_close_threshold_is_measured_from_the_room_below_the_finger():
    """**문턱은 시트 높이가 아니라 손가락이 아래로 갈 수 있는 거리로 잰다.**

    시트는 `bottom:0` 고정이라 바닥 그룹 바가 늘 화면 아래쪽(실측 y=811, 852
    화면)에 선다 — 거기서 화면 끝까지는 41px 뿐이다. 「높이의 절반」으로 재면
    543px 짜리 작업 시트가 272px 을 요구해 **물리적으로 못 닫는다**(시안 실측:
    40px 끌기 실패). 시작점이 아래일수록 문턱이 낮아져야 한다."""
    lo, hi, need = _need()
    room = 852 - 811                       # 엄지가 닿는 바닥 그룹 바
    assert need(room) == lo                # 하한으로 떨어지고
    assert need(room) < room               # 그 거리 안에서 실제로 닫힌다
    # 종전 규칙(높이의 절반)은 같은 자리에서 닫을 수 없었다 — 회귀 표식.
    assert 543 / 2 > room

    assert need(0) == lo                   # 화면 맨 아래에서 시작해도 닫힌다
    assert need(10000) == hi               # 위쪽에서 시작하면 상한까지만
    assert lo < hi
    # 가운데 구간은 시작 위치에 따라 움직인다 — 상수 하나로 굳으면 안 된다.
    assert need(100) != need(200)


def test_close_threshold_is_not_a_share_of_the_sheet_height():
    """되돌림 방지 — 높이를 보는 식으로 돌아가면 위 사고가 그대로 재발한다."""
    i = ui.SHEET_JS.index("if (sd.kind === 'close')")
    block = ui.SHEET_JS[i:i + 600]
    assert "offsetHeight" not in block
    assert "window.innerHeight" in block


# ── CSS 와 JS 가 같은 문턱을 본다 ────────────────────────────────────────

def _sheet_media_query():
    """시트 규칙이 **실제로 사는** `@media` 블록의 질의 전체.

    "CSS 어딘가에 그 폭의 블록이 있나"로 재면 안 된다 — 이 파일엔 다른 이유로
    선 `@media (max-width:1023px)`(FAB 자리) 블록이 이미 있어서, JS 문턱을 거기로
    바꿔 놓아도 그 그물은 초록이다(변이 주입 실측). 시트 규칙이 든 블록을 찾아
    **질의 문자열 그대로** 읽는다 — 폭만 재면 `and (pointer:coarse)` 가 한쪽에서만
    빠져도 못 본다(독립 리뷰 I8 이 고친 자리)."""
    i = ui.CSS.index(".sheet{position:fixed")
    head = ui.CSS.rindex("@media ", 0, i)
    m = re.match(r"@media ([^{]+)\{", ui.CSS[head:])
    assert m, f"시트 규칙이 든 블록을 못 읽었다: {ui.CSS[head:head + 60]!r}"
    return m.group(1).strip()


def test_css_and_js_share_one_media_query():
    """갈라 두면 CSS 가 숨긴 것을 JS 가 여는 조합이 생긴다. 폭만이 아니라
    **질의 전체**가 같아야 한다."""
    js = re.search(r"matchMedia\('([^']+)'\)", ui.SHEET_JS)
    assert js, "SHEET_JS 의 문턱 질의를 못 찾았다"
    assert js.group(1) == _sheet_media_query()


def test_the_query_asks_for_a_finger_not_just_a_narrow_window():
    """폭만 보면 1024~1179 의 **노트북 창**이 폰으로 취급된다 — 실측(독립 리뷰
    I8): 1100px 마우스에서 켜진 탭 클릭이 이동 대신 시트를 띄웠고, 600ms 짜리
    느린 클릭은 롱프레스로 먹혀 이동이 통째로 삼켜졌다."""
    assert "pointer:coarse" in _sheet_media_query()
    # 서브탭은 폰에서도 걷지 않는다(이슈 #2308 판단 15 — 밑줄 탭 한 줄). 걷는 규칙이 되살아나면 시트가 안 서는
    # 입력장치에서 2단 이동 수단이 통째로 사라지던 #522 의 함정도 함께 돌아온다.
    assert "body:not(.nochrome) > .top + .chips{display:none}" not in ui.CSS


def test_sheet_parts_are_hidden_unless_that_block_applies():
    """기본이 숨김이고 그 블록만 켠다 — 블록이 안 걸리는 폭·입력장치에서
    `.sheet` 는 position 도 없는 맨 div 라 본문 흐름에 끼어 화면이 한 줄씩 밀린다."""
    base = css_rule(ui.CSS, ".sheetscrim,.sheet,.edgeband,.ptr")
    assert "display:none" in base
    i = ui.CSS.index(".sheet{position:fixed")
    head = ui.CSS.rindex("@media ", 0, i)
    on = ui.CSS[head:i]
    assert ".sheetscrim,.sheet{display:block}" in on
    assert ".ptr{display:flex}" in on


PHONE_SUBTAB = "@media (max-width:767px),(max-width:1179px) and (pointer:coarse){"


def _phone_subtab_block():
    """같은 질의 블록이 여럿이다(머리 최근 칩 감추기도 같은 폰 질의) — 서브탭 규칙이 든 블록을 고른다."""
    i = ui.CSS.index(PHONE_SUBTAB)
    while "body:not(.nochrome) > .top + .chips{" not in ui.CSS[i:ui.CSS.index("\n}", i)]:
        i = ui.CSS.index(PHONE_SUBTAB, i + 1)
    return ui.CSS[i:ui.CSS.index("\n}", i)]


def test_phone_subnav_is_one_line_and_targets_only_the_subnav():
    """폰 서브탭은 밑줄 탭 한 줄이다(이슈 #2308 판단 15). 선택자는 인접 형제 하나뿐이다 — 넓게 잡으면 본문 필터 칩이
    서브탭 꼴로 칠해진다."""
    block = _phone_subtab_block()
    assert "body:not(.nochrome) > .top + .chips{" in block and "flex-wrap:nowrap" in block
    assert "\n  .chips{" not in block and "\n  .chip{" not in block


def test_panel_renders_keep_their_filter_chips():
    """**`:not(.nochrome)` 이 계약이다**(독립 리뷰 I1, 실측).

    `chrome=False`(iframe 패널)면 `subnav()` 가 안 나가므로 `.top` 의 인접 형제가
    **본문 첫 요소**가 된다 — `/decisions?chrome=0` 이 실제로 그랬다. 옛 `/dev` 패널
    칸(#748 에서 걷음)은 폭이 ~459px 이라 데스크톱에서도 1023 블록이 걸려, 그 화면의 열림/전체
    필터 줄이 사라졌다. 합격선이 "데스크톱은 그대로"라고 못 박은 자리다."""
    block = _phone_subtab_block()
    sels = [ln.split("{")[0].strip() for ln in block.split("\n") if "{" in ln and "@media" not in ln]
    assert sels and all(s.startswith("body:not(.nochrome) > .top + .chips") for s in sels), sels


def test_sheet_sits_above_the_drawer():
    """층: 하단 탭 40 · FAB 47 · 토스트 50 · 드로어 스크림 55 · 드로어 60.
    시트가 그 아래로 내려가면 드로어가 열린 채일 때 앞뒤가 뒤집힌다."""
    def z(sel):
        return int(re.search(r"z-index:(\d+)", css_rule(ui.CSS, sel)).group(1))

    drawer = z(".drawer")
    assert z("  .sheetscrim") > drawer
    assert z("  .sheet") > z("  .sheetscrim")
    assert z("nav") < drawer


def test_pull_to_refresh_follows_the_screens_go_address():
    """당겨서 새로고침(이슈 #2348 판단 32) — 화면이 `[data-ptr-go]` 를 두면 그 주소로 가고(비서는 `?fresh=1` 로 조각을 새로
    받는다), 없으면 종전처럼 다시 읽는다. 주소는 화면이 DOM 에 두므로 시트 스크립트는 경로를 들지 않는다."""
    assert "[data-ptr-go]" in ui.SHEET_JS and "location.reload()" in ui.SHEET_JS
    fire = ui.SHEET_JS[ui.SHEET_JS.index("function ptrFire"):]
    fire = fire[:fire.index("\n  }\n")]
    assert fire.index("[data-ptr-go]") < fire.index("location.reload()")


def test_pull_can_press_a_screen_button_instead_of_reloading():
    """당기면 화면이 단 단추를 누른다(`[data-ptr-press]`, 저장소 화면의 「모두 점검」 — 이슈 #20028). 그 화면만 당기는 터치를 먹는다:
    안 먹으면 브라우저가 스크롤로 가져가 pointercancel 이 오고, 모든 화면에서 먹으면 스크롤이 이 처리기를 기다린다."""
    fire = ui.SHEET_JS[ui.SHEET_JS.index("function ptrFire"):]
    assert fire.index("[data-ptr-press]") < fire.index("[data-ptr-go]") and "press.click(); return;" in fire
    eat = ui.SHEET_JS[ui.SHEET_JS.index("if (document.querySelector('[data-ptr-press]')) {"):][:260]
    assert "if (pd && e.cancelable) e.preventDefault()" in eat and "passive: false" in eat


# ── 패널(chrome=False)에서는 통째로 빠진다 ───────────────────────────────

SHEET_MARKS = ('class="sheetscrim"', 'class="sheet"', 'class="edgeband"',
               'class="ptr"')


def test_chrome_true_carries_the_sheet():
    html = ui.page("x", "<p>x</p>", active="/issues", chrome=True)
    for m in SHEET_MARKS:
        assert m in html, m
    assert ui.SHEET_JS in inline_assets(html)


def test_chrome_false_drops_the_sheet():
    """패널 안엔 드로어도 하단 탭도 없다 — 읽을 목록도 여는 손짓도 없으므로
    빈 껍데기와 배선을 같이 걷는다."""
    html = ui.page("x", "<p>x</p>", active="/issues", chrome=False)
    for m in SHEET_MARKS:
        assert m not in html, m
    # 자산을 펼쳐서 본다 — 안 펼치면 sheet.js 가 무조건 실리는 변이도 초록이다.
    assert ui.SHEET_JS not in inline_assets(html)


# ── 인접 형제 선택자가 진짜 서브탭만 잡는가 ──────────────────────────────

TOP_END = '<span class="tslbl">검색</span><kbd>/</kbd></a></div>'   # 머리 검색 단추 끝(#1409 — 칸 꼴 「검색」·`/`)


def _after_top(html):
    i = html.index(TOP_END) + len(TOP_END)
    return html[i:]


def test_the_chips_row_right_after_the_top_is_always_the_subnav():
    """폰에서 걷는 선택자(`body > .top + .chips`)의 유일한 구분 근거가 **인접**
    이다. 서브탭이 없는 화면의 본문이 `.chips` 로 시작하면 그 필터 띠가 대신
    걷힌다 — 1180px+ 블록도 같은 자리에서 그걸 탭 띠로 칠한다.

    라우트를 지나가며 전 화면을 훑는다. 여기 선 `.chips` 는 반드시 한 그룹의
    서브탭이어야 한다."""
    groups = {g: [p for p, _l, _i in items] for g, items in ui.SUBNAV.items()}
    checked = 0
    panel_with_chips = 0
    with LiveConsole() as con:
        for path in sorted(set(ui.GROUP) | {"/search"}):
            for query in ("", "?chrome=0"):
                status, html = con.get(path + query)
                if status != 200 or TOP_END not in html:
                    continue
                checked += 1
                rest = _after_top(html)
                if not re.match(r'<div class="chips"(?: data-subnav="[^"]*")?>', rest):
                    continue
                if query:
                    # 패널엔 서브탭이 없다 — 여기 선 칩 띠는 **본문 필터**이고,
                    # 그래서 `:not(.nochrome)` 이 그걸 안 걷어야 한다(I1).
                    assert 'class="nochrome"' in html, path
                    panel_with_chips += 1
                    continue
                chips = rest[:rest.index("</div>")]
                hrefs = re.findall(r'href="([^"]+)"', chips)
                assert hrefs in groups.values(), (path, hrefs)
    assert checked >= 20, f"훑은 화면이 {checked}개뿐이다 — 그물이 비었다"
    assert panel_with_chips >= 1, (
        "패널 렌더에서 `.top` 인접 칩 띠를 한 건도 못 봤다 — 이 그물이 I1 을 "
        "다시 잡을 수 있는지 확인해라(실측 당시 `/decisions?chrome=0` 이 그랬다)")


def test_sheet_js_icon_names_reach_the_font_gate():
    """`SHEET_JS` 는 아이콘을 `ic('이름')` 로 조립한다 — `icon_scan` 의 정규식 셋은
    전부 못 본다. 상수 테이블에 안 들면 `bin/regen-msr-subset` 이 그 이름을 빼고
    폰트를 다시 만들고, 매니페스트는 그 출력에서 다시 읽으므로 **대조 그물까지
    함께 초록**이 된다 — 화면에만 글자가 찍힌다(독립 리뷰 I3, 실측: `clear`)."""
    used = set(re.findall(r"\bic\('([a-z_][a-z_0-9]*)'\)", ui.SHEET_JS))
    assert used, "SHEET_JS 에서 아이콘 이름을 못 뽑았다 — 헬퍼 이름이 바뀌었나"
    scanned = icon_scan.scan_sources()
    for name in sorted(used):
        assert name in scanned, name


# ── 시트 부품 이름은 화면 CSS 와 안 겹친다(#792) ─────────────────────────

# 여러 화면이 함께 쓰는 상태·아이콘 이름 — 이름이 겹쳐도 앞 선택자와 엮여서만 쓴다.
_SHARED_CLASSES = {"on", "msr"}


def test_sheet_class_names_stay_out_of_the_gantt_css():
    """시트 부품은 `web/shell.css` 에 사는데 그 파일은 **모든 화면**에 실린다.
    `/plan` 간트 막대도 `.gbar` 였을 때 두 규칙이 서로에게 새었다 — 간트 막대가
    시트의 `touch-action:none`·윗선을 먹어 막대 몸통에서 세로 쓸기가 안 굴렀고
    (실측: 막대 위 0px · 빈 트랙 354px), `/plan` 에서 연 시트의 그룹 바는 간트의
    `position:absolute;height:16px` 를 먹어 목록 위 파란 알약으로 찌그러졌다.
    시트가 내는 클래스 이름이 간트 CSS 선택자에 하나라도 있으면 같은 일이 난다."""
    import plan
    emitted = set()
    for m in re.finditer(r'class="([^"\']+)', ui.SHEET_JS):
        emitted.update(m.group(1).split())
    assert {"sgbar", "gb", "shead"} <= emitted, sorted(emitted)
    css = re.sub(r"/\*.*?\*/", "", plan._CSS, flags=re.S)
    used = set(re.findall(r"\.([A-Za-z][\w-]*)", css))
    assert "gbar" in used, "간트 막대 선택자를 못 뽑았다 — 이 그물이 비었다"
    assert (emitted & used) - _SHARED_CLASSES == set()


# ── 막(바깥) 탭이 밑 요소까지 누르지 않는다(이슈 #2418) ──────────────────────

def _fn_body(src, name):
    i = src.index("function " + name + "(")
    return src[i:src.index("\n  }", i)]


def test_scrim_pointerup_close_eats_that_pointers_click():
    """pointerup 으로 막을 닫으면 막이 비켜 뒤따르는 click 이 막 밑 요소에 떨어진다 — 머지 큐 줄 위를 탭해 닫으면
    다른 줄 시트가 열렸다. pointerup 닫기 두 자리(막 리스너·`endAll` 의 막 갈래)가 모두 click 삼키기를 거는 닫기를
    부르고, click 캡처가 그 삼키기를 억제 플래그보다 먼저 본다. 실행 결과는 `tests/live/sheet-scrim-tap.mjs`."""
    js = ui.SHEET_JS
    assert "scrim.addEventListener('pointerup', function(e){ if (!sd && !held(e)) closeByUp(e); });" in js
    assert "pend.kind === 'scrim') closeByUp(e);" in js
    assert "pend.kind === 'scrim') closeSheet();" not in js
    up = _fn_body(js, "closeByUp")
    assert "closeSheet()" in up and "e.pointerId" in up
    eat = _fn_body(js, "eaten")
    # 같은 손가락만 — 다른 pointerId 의 탭은 삼키지 않는다(닫자마자 다시 누른 탭이 사라지지 않게)
    assert "e.pointerId !== eatClick.pid) return false" in eat
    assert "> 400" in eat
    i = js.index("document.addEventListener('click', function(e){")
    head = js[i:i + 200]
    eat_line = "    if (eaten(e)) { e.preventDefault(); e.stopPropagation(); return; }"
    assert eat_line in head and head.index(eat_line) < head.index("suppressClick")


def test_scrim_takes_touch_drags_itself():
    """막에 touch-action 이 없으면 손가락 쓸기를 브라우저가 스크롤로 가져가 pointercancel 을 내고, pointerup 닫기
    (닫는 길 8)가 안 돈다 — 마우스로 재면 초록이라 라이브 하네스가 CDP 터치로 잰다."""
    rule = css_rule(ui.CSS, "  .sheetscrim")
    assert "touch-action:none" in rule
