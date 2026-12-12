"""이슈 #760 UX 감사 3회차 — 공통 CSS·셸 부품(ui.py) 그물.

감사 결과(`G1~G6-result.json`·`SYS.md`·흐름 리포트)의 항목 id 가 계약이다. 여기서
재는 것은 스타일시트 규칙·렌더 문자열·셸 스크립트 글자이고, 픽셀(44px·겹침·
넘침)은 controller 의 라이브 A/B 스윕이 잰다.

규칙을 찾을 때 **어느 미디어 블록 안인가**까지 본다 — 같은 선언이 블록 밖에
있으면 폰에도 걸리고, 같은 특이도의 기반 규칙보다 앞에 있으면 순서로 진다.
"""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import commits            # noqa: E402
import gitlog             # noqa: E402
import issues             # noqa: E402
import projects           # noqa: E402
import tracker            # noqa: E402
import ui                 # noqa: E402
from helpers import css_rule, known_other_repo, media_block  # noqa: E402

CSS = ui.CSS


# ── 도구 ────────────────────────────────────────────────────────────────────

def _block_end(css, head_at):
    """`head_at` 에서 여는 `{` 의 짝 `}` 바로 뒤 위치."""
    j = css.index("{", head_at) + 1
    depth = 1
    while depth:
        depth += {"{": 1, "}": -1}.get(css[j], 0)
        j += 1
    return j


def _media_of(css, needle):
    """`needle` 이 선 **미디어 블록의 머리**(`@media … {` 의 조건 글자). 최상위면 None.

    `rindex("@media")` 하나로 보면 앞 블록이 이미 닫힌 뒤의 최상위 규칙도 그
    블록 것으로 잘못 읽는다 — 괄호 짝으로 **안에 있는지**를 확인한다."""
    i = css.index(needle)
    h = i
    while True:
        h = css.rfind("@media", 0, h)
        if h < 0:
            return None
        if i < _block_end(css, h):
            return css[h:css.index("{", h)].strip()


def _decls(rule_body):
    """`a:b;c:d` → {a: b, c: d} (마지막 값이 이긴다). 규칙 안 주석은 걷고 센다."""
    out = {}
    for d in re.sub(r"/\*.*?\*/", "", rule_body, flags=re.S).split(";"):
        if ":" in d:
            k, v = d.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def _rule_body(css, selector, start=0):
    """정확히 `selector{` 로 시작하는(앞이 줄머리·`}`·`{`) 규칙의 본문."""
    m = re.compile(r"(?:^|[\n{};])\s*" + re.escape(selector) + r"\{([^{}]*)\}").search(css, start)
    assert m, f"규칙이 없다: {selector}"
    return m.group(1)


def _root_tokens(dark):
    """라이트(`:root{` 첫 블록) 또는 다크(뿌리 `data-scheme=dark` 블록 — 이슈 #20317) 토큰."""
    if dark:
        i = CSS.index(":root[data-scheme=dark]{")
        body = CSS[i + len(":root[data-scheme=dark]{"):CSS.index("}", i)]
    else:
        i = CSS.index(":root{")
        body = CSS[i + 6:CSS.index("}", i)]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    return {k: v for k, v in _decls(body).items() if k.startswith("--")}


def _lum(hexc):
    h = hexc.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    ch = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in ch]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# ── SYS-A · SYS-B · SYS-C 대비 ──────────────────────────────────────────────

def test_sys_a_ok_text_clears_aa_on_its_own_pill_and_the_card():
    """`span.pill.ok` 가 4.46:1 로 AA 4.5 밑이었다(폰 밝게 107곳+). 알약 바탕·흰 카드·
    옅은 면 셋 다에서 4.5 를 넘어야 한다. 다크 값은 이미 8.96 이라 그대로다."""
    light = _root_tokens(dark=False)
    for bg in ("--ok-bg", "--surface", "--surface-2"):
        assert _contrast(light["--ok"], light[bg]) >= 4.5, (bg, light["--ok"], light[bg])
    assert light["--ok"] == "#197a48"
    assert _root_tokens(dark=True)["--ok"] == "#5ddb9a"


def test_sys_b_log_source_badge_is_muted_colour_not_translucency():
    """opacity .75 로 흐리게 하면 바탕에 따라 3.43:1(라이트)까지 떨어진다 — 글자색
    토큰(--muted)으로 낸다. 두 테마 모두 카드 바탕에서 4.5 이상."""
    body = _rule_body(CSS, ".logsrc")
    assert "opacity" not in body
    assert _decls(body).get("color") == "var(--muted)"
    for dark in (False, True):
        t = _root_tokens(dark)
        assert _contrast(t["--muted"], t["--surface"]) >= 4.5, dark


def test_sys_c_stop_button_ink_is_a_token_that_reads_in_both_themes():
    """다크 `--danger` 가 연분홍(#ff8a80)이라 흰 글자가 2.28:1 이었다. 잉크를 토큰으로
    갈라 테마마다 제 값을 준다."""
    for dark in (False, True):
        t = _root_tokens(dark)
        assert "--danger-ink" in t, dark
        assert _contrast(t["--danger-ink"], t["--danger"]) >= 4.5, (dark, t["--danger-ink"])
    assert _root_tokens(False)["--danger-ink"] == "#fff"
    assert _decls(_rule_body(CSS, ".btn.stop")) == {"background": "var(--danger)",
                                                    "color": "var(--danger-ink)"}


# ── G3-3 전역 링크 색 ────────────────────────────────────────────────────────

def test_g3_3_bare_links_take_the_accent_not_the_ua_link_colour():
    """클래스 없는 `<a>` 가 UA 링크색(라이트 #0000EE · 다크 라벤더 · 방문 보라)이었다.
    최상위 한 줄이고 특이도 (0,0,1) 이라 제 색을 선언한 부품은 그대로 이긴다."""
    assert _media_of(CSS, "\na{color:var(--accent)}") is None
    # 제 색을 가진 부품들 — 이 선언들이 있어야 전역 규칙이 그들을 안 건드린다.
    for sel, body in (("nav a", css_rule(CSS, "nav a")), ("a.ditem", css_rule(CSS, "a.ditem")),
                      (".chip", _rule_body(CSS, ".chip")), ("a.row", css_rule(CSS, "a.row")),
                      (".btn", css_rule(CSS, ".btn")), (".toast a", css_rule(CSS, ".toast a"))):
        assert "color:" in body, sel


# ── G1-1 데스크톱 레일 머리 ──────────────────────────────────────────────────

def test_g1_1_desktop_rail_head_is_not_pushed_onto_the_first_item():
    """sticky `.dhead` 는 부모 콘텐츠 상자 밖으로 못 나간다 — 부모가 위 14px 을 갖고
    머리에 음수 margin 을 주면 흐름은 0 인데 렌더는 14 에 서서 첫 항목 위 8px 을
    덮었다(1280 데스크 17장). `.coderail`/`.railtop` 과 같은 처방: 부모 위 0 · 머리
    위 margin 0(위 여백은 머리 padding 이 갖는다). 접힘판도 같은 꼴이다."""
    blk = media_block(CSS, "@media (min-width:1180px){")
    drawer = _decls(_rule_body(blk, "aside.drawer"))
    assert drawer["padding"].split()[0] == "0", drawer["padding"]
    head = _decls(_rule_body(blk, ".dhead"))
    assert head["margin"].split()[0] == "0", head["margin"]
    assert head["padding"].split()[0] != "0"          # 위 여백은 머리가 갖는다
    fold_drawer = _decls(_rule_body(blk, "html.navfold aside.drawer"))
    assert fold_drawer["padding"].split()[0] == "0", fold_drawer["padding"]
    fold_head = _decls(_rule_body(blk, "html.navfold .dhead"))
    assert fold_head["margin"].split()[0] == "0", fold_head["margin"]
    assert "margin:-14px" not in blk


# ── G1-16 · G6-29 · G2-19 인라인 글자 링크 터치 여백 ─────────────────────────

_E324 = "display:inline-block;padding:6px 3px;margin:-4px -3px"


def test_g1_16_meta_and_commit_row_links_get_the_e3_24_touch_pad():
    """`.meta a`(카드 꼬리 「전체 보기」·오류 화면 다음 길) · 커밋 행 sha 링크
    (`.row-name code>a`) · GitHub 링크(`.row-name a.meta`) 가 폰에서 높이 14px 였다.
    E3-24 와 같은 절충(26px · 줄 +4px)을 받는다 — 터치 블록 안에서만."""
    m = re.search(r"([^{}\n]*\.meta a[^{}]*)\{" + re.escape(_E324) + r"\}", CSS)
    assert m, "E3-24 선언을 받는 .meta a 규칙이 없다"
    sels = {s.strip() for s in m.group(1).split(",")}
    assert {".meta a:not([class])", ".row-name code>a", ".row-name a.meta"} <= sels, sels
    assert "pointer:coarse" in _media_of(CSS, m.group(0).strip())
    # E3-24 원 규칙은 그대로다
    coarse = media_block(CSS, "@media (pointer:coarse){")
    assert ".row-detail a{" + _E324 + "}" in coarse


def test_g1_16_classed_parts_in_a_meta_line_keep_their_own_box():
    """`p.meta.cguide` 안의 `a.chip`(코드 기록·문자열 기록의 옵션 칩)은 제 상자
    (터치 44px · inline-flex 가운데)를 가진다 — E3-24 의 inline-block 이 그걸
    덮으면 44px 칩의 글자가 윗단에 붙는다. 그래서 클래스 없는 글자 링크만 잡는다."""
    assert ".meta a{" not in CSS and ".meta a," not in CSS


def test_g2_19_commit_rows_render_the_markup_the_rule_targets(monkeypatch):
    """선택자가 실제 마크업과 맞는지 — sha 는 `.row-name` 안 `<code>` 의 링크, GitHub 는
    같은 줄의 `a.meta`(관제소 뷰가 있는 저장소일 때 보조 링크로 붙는다). 저장소는 중립
    슬러그를 아는 저장소로 세운다 — 모르는 슬러그면 관제소 뷰가 없어 `a.meta` 도 안 붙는다."""
    sha = "d54759ab" + "0" * 32
    html = commits.render_card([{"sha": sha, "subject": "제목",
                                 "gh_repo": known_other_repo(monkeypatch),
                                 "at": "2026-09-24T10:00:00"}])
    name = re.search(r'<div class="row-name">(.*?)</div>', html).group(1)
    assert re.search(r"<code><a [^>]*>d54759ab</a></code>", name), name
    assert '<a class="meta" href="https://' in name, name


# ── G1-18 판정 칸 44px ──────────────────────────────────────────────────────

def test_g1_18_verdict_segments_and_confirm_are_44px_on_touch():
    """세그먼트 칸 31px · 「확정」 32px 가 틈 없이 붙어 옆 칸을 누르기 쉬웠다 —
    「확정」은 누르는 즉시 판정이 바뀐다. E3-12 블록 선택자에 `.vform` 이 없었다."""
    m = re.search(r"([^{}\n]*\.vform \.seg label[^{}]*)\{min-height:44px\}", CSS)
    assert m, "판정 칸 44px 규칙이 없다"
    sels = {s.strip() for s in m.group(1).split(",")}
    assert {".vform .seg label", ".row.rowform>form.vform button[type=submit]"} <= sels
    assert "pointer:coarse" in _media_of(CSS, m.group(0).strip())


# ── G2-7 · G3-2 링크 버튼 가운데 ─────────────────────────────────────────────

def test_g2_7_link_buttons_centre_their_label_like_real_buttons():
    """`<button>` 은 UA 가 내용을 가운데 세우지만 `<a class=btn>` 은 flex 항목이 되며
    위·왼쪽에 앉았다(전폭 「이 이슈로 돌아가기」, 달력 ◀ 위 6px·아래 19px)."""
    body = _rule_body(CSS, "a.btn,label.btn")
    assert _decls(body) == {"display": "inline-flex", "align-items": "center",
                            "justify-content": "center", "gap": "5px"}
    assert _media_of(CSS, "a.btn,label.btn{") is None
    # 전폭 버튼은 그대로 채운다(inline-flex 도 width 를 받는다)
    assert _decls(_rule_body(CSS, ".btn.wide")) == {"width": "100%", "flex": "none"}


# ── G6-8 터치 알약 아이콘 간격 ───────────────────────────────────────────────

def test_g6_8_touch_pills_keep_a_gap_between_icon_and_label():
    """inline-flex 가 되면 「{icon} 라벨」 의 공백이 익명 flex 항목 머리 공백으로
    사라진다(폰 「확인 필요」·「열기」·「전환」). gap 으로 되돌린다."""
    coarse = media_block(CSS, "@media (pointer:coarse){")
    body = _rule_body(coarse, ".chip,button.pill,a.pill")
    assert _decls(body).get("gap") == "4px"
    assert _decls(body).get("display") == "inline-flex"


# ── G2-8 공통 입력 규칙의 type ───────────────────────────────────────────────

_COMMON_HEAD = "textarea,input[type=text],input[type=search],input[type=number],"


def _common_input_types():
    i = CSS.index(_COMMON_HEAD)
    sel = CSS[i:CSS.index("{", i)]
    return set(re.findall(r"input\[type=(\w+)\]", sel))


def test_g2_8_url_email_tel_inputs_ride_the_common_input_rule():
    """「기술지원 등록 건 URL」 칸만 브라우저 기본 모양(13.3px · 21px · 카드 밖으로
    삐져나옴)이었다 — 공통 규칙에 url 이 없었다. 16px 미만은 iOS 가 포커스 때 확대한다."""
    assert {"url", "email", "tel"} <= _common_input_types()


_OWN_LOOK = {"hidden", "checkbox", "radio", "file", "submit", "button", "reset",
             "image", "range", "color"}


def test_g2_8_forms_emit_no_input_type_outside_the_common_rule():
    """이슈 편집 폼·프로젝트 폼이 내는 입력 type 이 전부 공통 규칙 안에 있다 —
    새 type 을 쓰는 폼이 생기면 여기서 빨개진다(제 모양을 가진 type 은 뺀다)."""
    conn = tracker.connect()
    iid = tracker.create(conn, "편집 표본", size="M")
    tracker.project_create(conn, "pjr3", "표본 프로젝트")
    conn.close()
    _code, detail = issues.render_issue_detail("tok", iid, edit=True)
    pages = [detail, projects.render_project_detail("tok", "pjr3")]
    types = set()
    for html in pages:
        types |= set(re.findall(r'<input[^>]*\btype="([a-z]+)"', html))
    assert "url" in types, types          # 표본이 실제로 url 칸을 낸다
    assert types - _OWN_LOOK <= _common_input_types(), types - _OWN_LOOK - _common_input_types()


# ── G2-13 판정 폼 폭 ────────────────────────────────────────────────────────

def test_g2_13_verdict_form_takes_its_content_width_on_wide_rows():
    """basis 260px 은 #712 세그먼트 전환 전 자연 폭(253px)의 값이다 — 지금 내용은
    약 200px 이라 「확정」 뒤 약 60px 이 비고, 제목 칸이 그만큼 좁아 1024 에서
    3줄로 감겼다. 701px 이상에선 내용 폭, 폰은 종전대로 줄을 통째로 쓴다."""
    body = _decls(_rule_body(CSS, ".row.rowform>form.vform"))
    assert body.get("flex-basis") == "auto", body
    assert "@media (max-width:700px){.row.rowform>form.vform{flex-basis:100%}}" in CSS
    # E3-8 간격 계약(✓ 가 앞 항목과 44px = gap 10 + margin 34)은 그대로다
    assert re.search(r"\.row form\.quickdone[^{}]*\{flex:none;margin-left:34px\}", CSS)


# ── G2-14 중간 폭 마우스 밴드의 밑줄 서브탭 ───────────────────────────────────

def test_g2_14_underline_subtabs_also_serve_the_mid_width_mouse_band():
    """768~1179 마우스 밴드는 서브탭 띠와 필터 칩이 같은 알약이라 켜진 알약이 두 개
    보였다. 밑줄 탭 규칙을 그 밴드까지 넓힌다 — 레일 규칙은 안 끌고 온다."""
    # 폰 밑줄 한 줄 블록(이슈 #2308)과 같은 선택자라 데스크톱 블록의 첫 선언까지 붙여 가른다
    for needle in ("body:not(.nochrome) > .top + .chips{\n    gap:2px",
                   "body:not(.nochrome) > .top + .chips .chip{\n    border:0;border-radius:8px 8px 0 0",
                   "body:not(.nochrome) > .top + .chips .chip.on{\n    background:transparent;color:var(--accent)"):
        head = _media_of(CSS, needle)
        assert head, needle
        conds = {c.strip() for c in head[len("@media"):].split(",")}
        assert conds == {"(min-width:1180px)", "(min-width:768px) and (pointer:fine)"}, (needle, conds)
    hover = _media_of(CSS, "body:not(.nochrome) > .top + .chips .chip:hover{")
    conds = {c.strip() for c in hover[len("@media"):].split(",")}
    # 좁은 마우스 창(767px 이하)도 폰 밑줄 한 줄을 받으므로 같은 hover 를 받는다(이슈 #2308)
    assert conds == {"(min-width:1180px) and (hover:hover)",
                     "(min-width:768px) and (pointer:fine)", "(max-width:767px) and (hover:hover)"}, conds
    # 레일(드로어 상시화)은 1180 블록에 그대로다
    assert "aside.drawer{" in media_block(CSS, "@media (min-width:1180px){")


def test_g2_14_panel_filter_chips_keep_the_chip_look():
    """패널(`chrome=0`)엔 서브탭이 없어 `.top` 바로 뒤가 본문 필터 칩이다 — 밑줄 탭
    규칙이 거기 걸리면 넓은 패널의 필터가 탭처럼 보인다. 규칙마다 패널을 뺀다."""
    for m in re.finditer(r"(?m)^[ \t]*body[^{}\n]*>\s*\.top\s*\+\s*\.chips[^{}\n]*\{", CSS):
        sel = m.group(0).strip()
        if "display:none" in CSS[m.end():m.end() + 20]:
            continue                      # 폰에서 서브탭 띠를 걷는 규칙(이미 :not 을 가짐)
        assert sel.startswith("body:not(.nochrome)"), sel


# ── 교차 계약: .card-title.wrap · .nw ───────────────────────────────────────

def test_contract_card_title_wrap_and_nw_utilities():
    """ISS(이슈 상세 머리)·CODE(/git 커밋 머리)가 쓰는 두 이름 — 글자 그대로 계약이다."""
    assert ("\n.card-title.wrap{white-space:normal;overflow:visible;text-overflow:clip;"
            "overflow-wrap:anywhere}") in CSS
    assert "\n.nw{white-space:nowrap}" in CSS
    # 한 줄 말줄임 기본은 그대로다 — 수식 클래스만 푼다
    base = _decls(css_rule(CSS, ".card-title")[len("\n.card-title{"):])
    assert base.get("white-space") == "nowrap" and base.get("text-overflow") == "ellipsis"
    assert CSS.index("\n.card-title{") < CSS.index("\n.card-title.wrap{")


# ── G5-1 커밋 본문 pre ──────────────────────────────────────────────────────

def test_g5_1_commit_body_pre_wraps_inside_the_card():
    """`<pre class=meta>` 는 UA white-space:pre 라 `.meta{overflow-wrap:anywhere}` 가
    안 먹고, 폰 문서가 207px 넘쳐 fixed 하단 탭·FAB 가 화면 밖으로 밀렸다."""
    assert _decls(_rule_body(CSS, ".card pre.meta")) == {"white-space": "pre-wrap"}
    assert _media_of(CSS, "\n.card pre.meta{") is None
    src = open(gitlog.__file__, encoding="utf-8").read()
    assert '<pre class="meta">' in src          # 규칙이 겨누는 마크업이 아직 그 모양이다


# ── G3-26 스키마 표 링크 ────────────────────────────────────────────────────

def test_g3_26_schema_table_links_are_block_targets_on_touch():
    m = re.search(r"table\.csv td>a\{display:block;padding:9px 0\}", CSS)
    assert m
    assert "pointer:coarse" in _media_of(CSS, m.group(0))


# ── G3-27 버튼 줄 숫자 칸 윗선 ───────────────────────────────────────────────

def test_g3_27_inputs_in_a_button_row_do_not_drop_7px():
    """전역 `form input{margin-top:7px}` 이 `.btns` 줄의 「행 상한」 칸에도 걸려 「실행」
    보다 7px 낮게 섰다."""
    body = _rule_body(CSS, ".btns input[type=number],.btns input[type=text],.btns input[type=search]")
    assert _decls(body).get("margin-top") == "0"


# ── G4-1 · G5-16 · F3-g 트리 레일 제자리 ─────────────────────────────────────

def test_g4_1_tree_rail_reveals_the_open_file_inside_the_rail_only():
    """레일 파일 링크는 페이지를 통째로 옮겨 새 레일이 늘 scrollTop 0 에서 섰다 — 켜진
    행이 38~84행 아래라 첫 화면에 없었다. 로드 때 한 번, **레일 상자만** 굴린다
    (scrollIntoView 는 창까지 굴린다). 사람이 이미 굴렸으면 손대지 않는다."""
    js = ui.TREE_JS
    assert "function reveal(){" in js
    body = js.split("function reveal(){", 1)[1].split("\n  }\n", 1)[0]
    assert "querySelector('.tfile.on')" in body
    assert "rail.scrollTop=" in body
    assert "scrollIntoView" not in body
    assert "rail.scrollTop)return" in body or "||rail.scrollTop)" in body   # 사람이 굴린 뒤엔 안 한다
    assert "location.pathname" in body            # 트리 화면: 주소와 같은 폴더 행
    assert "clientHeight" in body                 # 레일이 안 보이는 폭(<1180)은 no-op
    assert "\n  reveal();" in js


# 가짜 레일 위에서 TREE_JS 를 경우마다 새로 돌린다(로드 때 한 번 도는 IIFE 라 전역을
# 다시 세운다). 레일 상자 top 100 · 붙박이 머리 bottom 140 · 높이 ch.
_REVEAL_HARNESS = r"""
var SRC=%s;
function R(t,b){return {top:t,bottom:b,left:0,right:200,height:b-t};}
function run(c){
  var row={offsetParent:{},pathname:'/code/x/main/tree/src',
    getBoundingClientRect:function(){return R(c.at,c.at+20);}};
  var rail={clientHeight:c.ch,scrollTop:c.st||0,
    getBoundingClientRect:function(){return R(100,100+c.ch);},
    querySelector:function(s){
      if(s==='.tfile.on')return c.dir?null:row;
      return s==='.railtop'?{getBoundingClientRect:function(){return R(100,140);}}:null;},
    querySelectorAll:function(s){return s==='.railbody .tdir[href]'&&c.dir?[row]:[];}};
  global.window=global;window._codetree=0;
  global.location={pathname:'/code/x/main/tree/src',href:'https://h/code/x/main/tree/src'};
  global.document={addEventListener:function(){},querySelectorAll:function(){return [];},
    querySelector:function(s){return s==='.coderail'?rail:null;}};
  eval(SRC);
  return rail.scrollTop;
}
console.log(JSON.stringify({far:run({ch:600,at:2000}),seen:run({ch:600,at:600}),
  human:run({ch:600,st:50,at:2000}),hidden:run({ch:0,at:2000}),dir:run({ch:600,at:1500,dir:1})}));
"""


def test_g4_1_reveal_scrolls_the_rail_to_the_open_row(tmp_path):
    """문자열 그물은 `reveal()` 을 바로 return 해도 초록이었다(리뷰 1라운드 Minor) —
    굴린 결과를 잰다. 먼 행은 레일 가운데로, 이미 보이는 행·사람이 굴린 레일·안 서는
    레일(clientHeight 0)은 그대로, 트리 화면은 주소와 같은 폴더 행을 세운다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 셸 JS 동작 검사를 건너뛴다")
    f = tmp_path / "reveal.js"
    f.write_text(_REVEAL_HARNESS % json.dumps(ui.TREE_JS), encoding="utf-8")
    p = subprocess.run([node, str(f)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    # seen 은 레일 아래쪽(600~620, 바닥 700)이라 「보이면 안 굴림」 가드가 없으면 210 을 굴린다.
    mid = (600 - 20) / 2                              # 행을 레일 가운데에 세우는 몫
    assert got == {"far": 2000 - 100 - mid, "seen": 0, "human": 50, "hidden": 0,
                   "dir": 1500 - 100 - mid}, got


# ── G4-4 · G5-4 · G4-8 파일 머리·경로·접이 머리 터치 표적 ────────────────────

def test_g4_4_file_head_controls_are_touch_sized():
    """보기 토글 24px · 링크 줄 19px(두 줄 사이 5px) · 경로 조각 15px(루트 「/」 4px)
    · 접이 머리 29~35px 가 1회차 E3-12(44px) 목록 밖이었다(모두 그 뒤에 생긴 부품)."""
    # 기반 규칙 뒤의 터치 블록(순서 단언은 아래 테스트) — 그 블록 본문 안에서만 찾는다
    at = CSS.index(".acts,.acts .agrp{row-gap:")
    head = _media_of(CSS, ".acts,.acts .agrp{row-gap:")
    assert head and "pointer:coarse" in head
    h = CSS.rfind("@media", 0, at)
    blk = CSS[h:_block_end(CSS, h)]
    seg = re.search(r"\.acts \.seg a\{([^{}]*)\}", blk)
    assert seg
    d = _decls(seg.group(1))
    assert d.get("min-height") == "44px" and d.get("display") == "inline-flex"
    assert d.get("align-items") == "center"
    # 글자 링크 줄 — 줄이 겹치는 자리라 inline-block + 안쪽 여백 + 음수 margin(E3-24 꼴)
    txt = re.search(r"([^{}\n]*\.acts \.agrp a[^{}]*)\{([^{}]*)\}", blk)
    assert txt
    assert {".acts .agrp a", "p.acts>a"} <= {s.strip() for s in txt.group(1).split(",")}
    td = _decls(txt.group(2))
    assert td.get("display") == "inline-block"
    pad_v = int(td["padding"].split()[0].rstrip("px"))
    mar_v = -int(td["margin"].split()[0].rstrip("px"))
    # 줄 사이(row-gap)가 위아래로 번진 몫(margin 만큼)의 합보다 넓어야 두 줄의 표적이
    # 안 겹친다 — 무리 사이(.acts)와 한 무리 안에서 접힌 줄(.acts .agrp) 둘 다
    gap = re.search(r"\n\s*([^{}\n]*)\{row-gap:(\d+)px\}", CSS[CSS.index("\n.acts{"):])
    assert gap and {".acts", ".acts .agrp"} <= {s.strip() for s in gap.group(1).split(",")}
    assert "pointer:coarse" in _media_of(CSS, gap.group(0).strip())
    assert int(gap.group(2)) >= 2 * mar_v, (gap.group(2), mar_v)
    assert 19 + 2 * pad_v >= 40, pad_v                   # 19px 글자 줄 → 40px 이상
    # 경로 조각 — 바로 윗줄에 링크가 없어 음수 margin 없이 키운다
    assert re.search(r"\.crumbs a\{display:inline-block;padding:8px 2px\}", CSS)
    assert "pointer:coarse" in _media_of(CSS, ".crumbs a{display:inline-block")
    # 접이 머리(checkbox+label — details>summary 규칙에 안 걸린다)
    fh = re.search(r"\.f>\.fh\{min-height:44px\}", CSS)
    assert fh and "pointer:coarse" in _media_of(CSS, fh.group(0))


def test_g4_4_acts_row_gap_comes_after_the_base_gap_it_overrides():
    """`.acts{gap:6px 20px}` 과 같은 특이도라 **뒤에** 서야 이긴다 — 기반 규칙보다 앞선
    E3-12 블록에 넣으면 조용히 진다."""
    assert CSS.index("\n.acts{") < CSS.index(".acts,.acts .agrp{row-gap:")


# ── G4-5 코드 검색 폼 ───────────────────────────────────────────────────────

def test_g4_5_code_search_toggles_are_44px_and_the_case_select_is_16px():
    """토글 34×38 · 대소문자 select 12.5px(iOS 포커스 확대) — 1회차 S1 이 막은 증상이
    새 부품에서 되살아났다. 기반 규칙(`.codefind .tbtn{height:38px}`)과 같은 특이도라
    그보다 **뒤**의 터치 블록이어야 이긴다."""
    base = CSS.index("\n.codefind .tbtn{")
    i = CSS.index(".codefind .tbtn{height:44px;min-width:44px}")
    assert i > base and "pointer:coarse" in _media_of(CSS, ".codefind .tbtn{height:44px")
    sel = re.search(r"\.codefind select\.tbtn\{font-size:max\(16px, calc\(16px \* var\(--uz, 1\)\)\)\}", CSS)
    assert sel and "pointer:coarse" in _media_of(CSS, sel.group(0))


def test_g4_5_code_search_input_gets_its_own_line_on_phones():
    """입력칸이 토글 셋·단추와 한 줄을 나눠 177px 로 줄고 안내문이 글자 중간에서
    잘렸다. 700px 이하에선 입력칸이 한 줄을 통째로 쓰고 나머지가 아랫줄로 간다."""
    wrap = re.search(r"\.codefind \.cb-main\{flex-wrap:wrap\}", CSS)
    assert wrap and _media_of(CSS, wrap.group(0)) == "@media (max-width:700px)"
    full = re.search(r"\.codefind \.cb-main #codeq\{flex-basis:100%\}", CSS)
    assert full and _media_of(CSS, full.group(0)) == "@media (max-width:700px)"
    assert CSS.index("\n.codefind .cb-main #codeq{") < full.start()


# ── G4-6 접이 안 목록 ───────────────────────────────────────────────────────

def test_g4_6_rows_inside_a_fold_do_not_use_the_card_negative_margin():
    """`.rows{margin:6px -12px -11px}` 은 카드 padding 을 전제한 값이라 padding 0 인
    `.f>.fc` 안에선 행 글자가 테두리에 붙고 마지막 행이 12px 잘렸다(최근 검색)."""
    assert "\n.f>.fc>.rows{margin:0}" in CSS
    assert _media_of(CSS, "\n.f>.fc>.rows{margin:0}") is None


# ── G4-9 검색 히트 줄 ───────────────────────────────────────────────────────

def test_g4_9_touch_hit_rows_centre_their_text_without_flex():
    """a.row 44px 하한이 히트 줄에도 걸리는데 `.hit{display:block}` 이라 18px 글자가
    위에 붙고 26px 빈 띠가 생겼다. **flex 로 세우지 않는다** — flex 컨테이너는
    `white-space:pre` 에서도 요소 사이의 공백뿐인 글자 조각을 버린다(마크 둘 사이
    공백이 사라진다, headless Chromium 실측 7.2px → 0). 위아래 같은 여백으로 세운다."""
    m = re.search(r"#hits \.hit\.row\{([^{}]*)\}", CSS[CSS.index("@media (pointer:coarse){"):])
    assert m and "pointer:coarse" in _media_of(CSS, m.group(0))
    d = _decls(m.group(1))
    assert "display" not in d
    top, bottom = d["padding-top"], d["padding-bottom"]
    assert top == bottom == "13px"                      # 18px 줄 + 26 = 44


# ── G4-10 파일 안 찾기 칸 ───────────────────────────────────────────────────

def test_g4_10_file_find_checkboxes_drop_to_a_second_line_on_phones():
    """체크박스 라벨 둘과 단추가 입력칸과 한 줄을 나눠 칸이 131px 로 줄고 안내문이
    「파일 안 찾기 (」 에서 끊겼다. 700px 이하에서 입력칸 + 「찾기」 가 첫 줄, 옵션이
    둘째 줄이다. `.codebar` 맨 이름은 다른 넷이 함께 쓰므로 `#codef` 로 좁힌다."""
    basis = re.search(r"#codef\{flex-basis:calc\(100% - (\d+)px\)\}", CSS)
    assert basis and _media_of(CSS, basis.group(0)) == "@media (max-width:700px)"
    order = re.search(r"#codef~\.opt\{order:2\}", CSS)
    assert order and _media_of(CSS, order.group(0)) == "@media (max-width:700px)"
    # 남는 몫(칸 basis 뒤)이 단추 + gap 은 받고 첫 라벨 + gap 은 못 받는다
    left = int(basis.group(1))
    assert 8 + 58 <= left < 8 + 58 + 8 + 70, left


# ── G4-15 · G5-3 break-all ──────────────────────────────────────────────────

def test_g4_15_tokens_break_only_when_they_do_not_fit():
    """break-all 은 정상 줄바꿈 자리(공백)가 있어도 아무 글자에서나 끊는다 — sha
    「089973c」/「7」, 「compare.html」→「com」/「pare.html」. anywhere 는 넘칠 때만."""
    for sel in ("code", ".crumbs", ".hits-path"):
        d = _decls(css_rule(CSS, sel).split("{", 1)[1])
        assert d.get("overflow-wrap") == "anywhere", sel
        assert "word-break" not in d, sel
    assert "break-all" not in re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)   # 선언에서만 센다


# ── G4-16 부제 낱말 ─────────────────────────────────────────────────────────

def test_g4_16_subtitle_keeps_korean_words_whole():
    """폰 부제의 「변경」이 「변」/「경」 으로 갈렸다."""
    assert _decls(css_rule(CSS, ".sub").split("{", 1)[1]).get("word-break") == "keep-all"


# ── G5-5 · G5-6 blame 띠 ────────────────────────────────────────────────────

def test_g5_5_blame_bands_show_from_the_phone_breakpoint_up():
    """문턱이 레일 분기점(1180)이라 1024·가로 844 에서 blame 화면이 그냥 코드였다
    — 17ch 띠가 코드를 미는 건 700px 이하 이야기다."""
    # 뒤에 `\n}` 를 더 요구하지 않는다 — #780 리뷰로 이 블록에
    # `.blame>.tgl{display:none}` 규칙이 하나 더 들어와(유령 tab-stop 방지,
    # tests/test_kbd_repairs.py 가 그 규칙 자체를 잰다) 더 이상
    # `.blame>.fh{display:none}` 바로 뒤에서 블록이 안 닫힌다.
    on = "@media (min-width:701px){\n  .blame .bl{display:inline-block}\n  .blame>.fh{display:none}"
    assert on in CSS
    assert CSS.index(".blame .bl{display:none") < CSS.index(on)
    assert "@media (min-width:1180px){\n  .blame .bl" not in CSS


def test_g5_6_blame_toggle_shows_its_on_state():
    """폰 blame 의 유일한 스위치가 켜진 뒤에도 모양이 안 바뀌었다 — `.chip.on` 과
    같은 켜짐 색."""
    d = _decls(_rule_body(CSS, ".blame>.tgl:checked+.fh"))
    on = _decls(_rule_body(CSS, ".chip.on"))
    assert d == on, (d, on)


# ── G5-7 폰 좌우 diff ───────────────────────────────────────────────────────

def test_g5_7_phone_side_diff_shows_context_once():
    """좌우 두 칸을 한 칸으로 쌓기만 해서 맥락 줄이 전부 두 번씩 찍혔다."""
    for rule in (".diff.side .dr:has(>.l:not(.a)){display:none}",
                 ".diff.side .dl:has(>.l:not(.d)):has(+.dr>.l.a){display:none}"):
        assert rule in CSS, rule
        assert _media_of(CSS, rule) == "@media (max-width:700px)", rule


def test_g5_7_side_markup_still_matches_the_rule():
    """규칙이 기대는 마크업 — 맥락은 양쪽 같은 `.l`, 빈 짝은 클래스 없는 `.l`."""
    import diff_report
    body, _t, _n = diff_report.render_diff(
        "@@ -1,3 +1,3 @@\n ctx\n-old\n+new\n+only\n", 50, side=True)
    assert '<div class="drow"><div class="dl"><div class="l "> ctx</div></div>' \
           '<div class="dr"><div class="l "> ctx</div></div></div>' in body
    assert '<div class="dl"><div class="l ">&nbsp;</div></div><div class="dr"><div class="l a">+only' in body


# ── G5-8 diff 맥락 select ───────────────────────────────────────────────────

def test_g5_8_codebar_label_font_does_not_shrink_the_context_select():
    """`.codebar .opt{font-size:12px}`(0,2,0)가 전역 `select{font-size:16px}` 을 이겨
    diff 맥락 select 가 12px — iOS 포커스 확대가 되살아났다. 라벨용 규칙을 select 밖으로."""
    assert "\n.codebar .opt{" not in CSS
    body = _rule_body(CSS, ".codebar .opt:not(select)")
    assert _decls(body).get("font-size") == "calc(12px * var(--uz, 1))"


# ── G5-14 부제 마디 ─────────────────────────────────────────────────────────

def _sub(html):
    return re.search(r'<p class="sub">(.*?)</p>', html).group(1)


def test_g5_14_subtitle_segments_are_wrapped_one_by_one():
    """부제가 「claude-」/「home ·」 처럼 하이픈에서 갈려 「 · 」 로 나눈 마디마다 한 덩이로 쌌다. 한 줄
    말줄임(이슈 #2310)이 된 뒤에도 마크업은 그대로다. 글자(textContent)는 감싸기 전과 같다."""
    sub = _sub(ui.page("코드", "<p>x</p>", subtitle="claude-home · worktree-i760-ux-r3 · a<b>.py",
                       chrome=False))
    assert sub == ('<span class="subseg">claude-home ·</span> '
                   '<span class="subseg">worktree-i760-ux-r3 ·</span> '
                   '<span class="subseg">a&lt;b&gt;.py</span>')
    assert re.sub(r"<[^>]+>", "", sub) == "claude-home · worktree-i760-ux-r3 · a&lt;b&gt;.py"


def test_g5_14_single_segment_subtitle_is_unchanged():
    sub = _sub(ui.page("달력", "<p>x</p>", subtitle="칸이 곧 날짜 — 끌어서 옮긴다", chrome=False))
    assert sub == "칸이 곧 날짜 — 끌어서 옮긴다"
    assert _sub(ui.page("x", "", subtitle="5시간·7일 한도", chrome=False)) == "5시간·7일 한도"


def test_g5_14_segment_css_never_widens_the_head():
    """긴 마디 하나(긴 경로)가 부제의 최소 폭이 되면 폰 머리를 넘친다(C2 — fixed 하단 탭이 화면 밖으로). 부제가
    한 줄(nowrap)이 된 뒤로는(이슈 #2310) `min-width:0` 과 `overflow:hidden` 이 그것을 막고, 마디는 inline 이라
    글자 단위로 말줄임한다(inline-block 이면 넘친 마디가 통째로 사라진다). 실제 넘침은 tests/test_pagehead_2310.py 가 잰다."""
    d = _decls(_rule_body(CSS, ".sub>.subseg"))
    assert d == {"display": "inline"}, d
    head = _decls(_rule_body(CSS, ".top>.sub"))
    assert (head["min-width"], head["overflow"], head["text-overflow"]) == ("0", "hidden", "ellipsis"), head


# ── F1-b 토스트 링크 ────────────────────────────────────────────────────────

def test_f1_b_toast_link_covers_the_whole_pill():
    """알약은 135×40 인데 눌리는 곳은 글자 103×15 였다 — 3.5초 안에 한 번에 맞혀야 하는
    유일한 길이다. 링크가 토스트 padding 만큼 음수 margin 으로 번져 알약을 덮는다."""
    toast = _decls(_rule_body(CSS, ".toast"))
    link = _decls(_rule_body(CSS, ".toast a"))
    assert link.get("color") == "inherit"
    assert link.get("display") == "block"
    pad = toast["padding"].split()
    assert link.get("padding") == toast["padding"]
    assert link.get("margin") == " ".join("-" + p for p in pad)
    assert ui.toast("담았다", "/issues/1") == '<div class="toast"><a href="/issues/1">담았다</a></div>'


# ── F1-e select 셰브런 ──────────────────────────────────────────────────────

def test_f1_e_selects_show_a_theme_coloured_chevron():
    """appearance:none 으로 화살표를 지워 select 가 입력칸처럼 보였다. 셸엔 CSP 가
    없지만 data: SVG 는 테마 색을 못 따라가므로 그라디언트 두 겹으로 그린다."""
    body = _rule_body(CSS, "select")
    d = _decls(body)
    assert d.get("appearance") == "none"
    img = d.get("background-image", "")
    assert img.count("linear-gradient(") == 2 and "var(--muted)" in img
    assert d.get("background-repeat") == "no-repeat"
    assert "padding-right" in d
    # 공통 입력 규칙(`background:` shorthand)보다 뒤여야 그림이 안 지워진다
    assert CSS.index(_COMMON_HEAD) < CSS.index("\nselect{appearance:none")
    # 단추 모양 select(코드 검색 대소문자)는 제 background 로 셰브런을 지운다
    assert "background:var(--surface)" in css_rule(CSS, ".codefind .tbtn")


# ── F3-d 앵커 줄과 붙박이 찾기 띠 ─────────────────────────────────────────────

def test_f3_d_anchored_code_line_clears_the_sticky_find_bar():
    """연 줄 L3595 가 y=0 인데 sticky `.codebar`(0~67px)가 덮었다. 폰은 G4-10 으로
    옵션이 둘째 줄에 서서 띠가 더 높다."""
    d = _decls(css_rule(CSS, ".code .l").split("{", 1)[1])
    assert int(d["scroll-margin-top"].rstrip("px")) >= 72
    m = re.search(r"\.code \.l\{scroll-margin-top:(\d+)px\}", CSS)
    assert m and _media_of(CSS, m.group(0)) == "@media (max-width:700px)"
    assert int(m.group(1)) >= 100


# ── #764 로딩 자리 카드 깜빡임 ──────────────────────────────────────────────

def test_frag_wait_pulse_leaves_the_text_alone():
    """`ui.frag` 자리 카드의 깜빡임이 불투명도로 카드 전체를 흐리면 바닥(50%)에서
    「불러오는 중…」 글자가 라이트 2.36:1 · 다크 2.97:1 까지 내려간다(#764 실측).
    깜빡임은 카드 테두리·배경에만 건다 — 글자에 닿는 속성(opacity·color·filter)은
    키프레임에 없어야 한다."""
    assert "animation:fragpulse" in css_rule(CSS, ".frag-wait")
    i = CSS.index("@keyframes fragpulse{")
    frames = CSS[i:_block_end(CSS, i)]
    props = set(re.findall(r"([a-z-]+)\s*:", frames.split("{", 1)[1]))
    assert props <= {"background-color", "border-color"}, props
    assert {"background-color", "border-color"} <= props
