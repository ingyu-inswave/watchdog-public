"""고치기 화면 서버 그림(이슈 #20485 판 3 4-5 판 A) — 이름 단추·공장 이름 줄·저절로 행·꺼진 넣기·겹침 띠·저장 줄 틀."""
import json
import re

import pytest

import console  # noqa: F401
import mymenu
import mymenu_page
import ui

MINE = ["/issues", "/decisions", "/merge", "/infra", "/batch", "/plan", "/code", "/live", "/repos", "/rules"]


@pytest.fixture
def page(monkeypatch, tmp_path):
    for n in ("_MINE", "_HOME", "_TOOLS", "_NAMES", "_TABS", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, n, getattr(ui, n))
    monkeypatch.setattr(ui, "TAB_LABELS", dict(ui.TAB_LABELS))

    def render(name=None, tab=None, mine=MINE, hide=()):
        ui.set_mine(list(mine))
        ui.set_tools((), list(hide))
        ui.set_names(name or {}, tab or {})
        return mymenu_page.render_page("T", {}, str(tmp_path / "ops.log"))
    return render


def _row(html, p):
    return re.search(r'<li class="mm-row[^"]*" data-p="%s".*?</li>' % re.escape(p), html, re.S).group(0)


def test_name_button_and_factory_line(page):
    html = page({"/batch": "배치 작업"})
    r = _row(html, "/batch")
    assert 'class="mm-lb" data-act="rename"' in r and 'data-fl="배치"' in r and 'data-label="배치 작업"' in r
    assert 'aria-label="배치 작업, 공장 이름 배치 — 이름 바꾸기"' in r and '<span class="mm-orig">공장 이름 배치</span>' in r
    assert 'data-act="unname">공장 이름으로' in r and 'data-act="unname" hidden' not in r
    assert 'data-act="unname" hidden' in _row(html, "/plan")


def test_tab_slot_line_shows_the_tab_name(page):
    ui.TAB_LABELS["/merge"] = "큐"
    assert '<span class="mm-orig">하단 탭 「큐」</span>' in _row(page(), "/merge")
    assert '<span class="mm-orig">하단 탭 「머지」</span>' in _row(page(tab={"/merge": "머지"}), "/merge")
    assert "하단 탭 「" not in _row(page(), "/plan")                    # 다섯째부터는 하단 탭 칸이 아니다
    # 결정 20485.23 — 앞 넷 밖으로 밀린 짧은 이름은 남고, 행이 「하단 탭에 들면」으로 말한다(사전 점검 P7)
    r = _row(page(tab={"/plan": "일"}), "/plan")
    assert '<span class="mm-orig">하단 탭에 들면 「일」</span>' in r and 'data-tab="일"' in r


def test_auto_field_row_stands_once_after_issues(page):
    html = page()
    mine = re.search(r'<ol class="mm-list" data-list="mine".*?</ol>', html, re.S).group(0)
    paths = re.findall(r'<li class="mm-row[^"]*" data-p="([^"]+)"', mine)
    assert paths[:3] == ["/issues", "/talk", "/field"] and all('data-auto="1"' in _row(mine, p) for p in ("/talk", "/field"))
    rest = re.search(r'data-card="rest".*?data-card="hidden"', html, re.S).group(0)
    assert 'data-p="/field"' not in rest and 'data-p="/talk"' not in rest        # 대화(이슈 #20544 판단 2)도 레일과 같은 자리다
    assert re.search(r"\d+칸 · 저절로 2", html)
    assert "보여서다(#20544)" in _row(mine, "/talk") and "보여서다(#20243)" in _row(mine, "/field")
    one = page(hide=["/talk"])                     # 숨긴 쪽만 풀린다
    assert re.search(r"\d+칸 · 저절로 1", one) and 'data-auto="1"' not in _row(one, "/talk")
    assert 'data-p="/field"' in re.search(r'data-card="rest".*?data-card="hidden"', page(mine=MINE[1:]), re.S).group(0)


def test_no_first_tier_rows_have_a_disabled_in(page):
    r = _row(page(), "/sessions")
    assert 'data-nofirst="1"' in r and 'data-act="why" aria-disabled="true" aria-expanded="false"' in r
    assert 'data-act="in"' not in r


def test_hidden_secretary_says_the_button_stays(page):
    r = _row(page(hide=[ui.SECRETARY_PATH]), ui.SECRETARY_PATH)
    assert '<span class="mm-orig">조수 단추는 남는다</span>' in r and 'data-act="rename"' in r


def test_clash_band_after_save(page):
    html = page({"/batch": "결정"})                       # 저장 뒤 생긴 겹침과 같은 꼴(캐시에 바로 넣었다)
    assert "이름 「결정」이 두 화면에 있다 — 하나는 내가 지은 이름, 하나는 공장 이름이다. 한쪽 이름을 바꿔야 저장된다" in html
    assert "mm-dup" in _row(html, "/batch") and '<span class="mm-orig">공장 이름 그대로</span>' in _row(html, "/decisions")


def test_root_preview_cuts_lead_and_bar(page):
    html = page({"/settings": "환경"}, {"/merge": "머지"})
    assert json.loads(re.search(r'data-names="([^"]*)"', html).group(1).replace("&quot;", '"')) == {
        "name": {"/settings": "환경"}, "tab": {"/merge": "머지"}}
    assert 'data-auto-after="/issues" data-auto-p="/talk /field"' in html
    pv = re.search(r'<div class="mm-tabpv".*?</ol>', html, re.S).group(0)
    # 칸 글은 `.ntl` — 셸 `.tl`(시간순 기록 세로선)과 겹치지 않게(사전 점검 P8)
    assert re.findall(r'<span class="ntl">([^<]*)</span>', pv)[:4] == ["이슈", "결정", "머지", "현황"]
    assert "검색" in pv and "메뉴" in pv
    assert "여기부터 메뉴 시트 맨 위 「아홉째부터」" in html
    assert "바꾼 이름은 업데이트 뒤에도 남는다" in html
    assert '<div class="crumbs"><a href="/settings">환경</a></div>' in html
    assert '<div class="mm-bar" data-idle>' in html and '<details class="mm-chg" hidden>' in html


def test_narrow_css_contract():
    css = ui.MYMENU_CSS
    narrow = css[css.index("@media (max-width:599px)"):]
    assert "--mm-act:60px" in narrow and " 36px " in narrow
    stat = re.search(r"\.mm-stat\{[^}]*\}", css).group(0)
    assert "ellipsis" not in stat and "nowrap" not in stat


# ── 서버와 화면 스크립트의 짝(Task 5) — 정규화·겹침·이름 자리 글이 두 곳에서 같다 ──
from test_mymenu_js import _node  # noqa: E402

# 공백 갈래가 갈리는 글자들 — U+FEFF 는 파이썬 `str.split()` 이 공백으로 안 보고 JS `\s` 는 본다(Task 2 리뷰)
NORM_CASES = ["  배치\u3000  작업 ", "\u1112\u1161\u11ab", "a\ufeffb", "\ufeff머지\ufeff", "a\u00a0\u2003b", "a\u200bb",
              "a\u202f\u205fb", "a\u1680b", "Claude 계정", "", "   ", "a\u2028b", "a\u0085b", "a\tb", "a\u001fb"]


def _server_norm(s):
    try:
        return {"v": mymenu.norm_name(s), "err": ""}
    except ValueError as e:
        return {"err": str(e)}


def test_norm_name_agrees_with_server():
    got = _node("console.log(JSON.stringify(%s.map(M.normName)))" % json.dumps(NORM_CASES))
    want = [_server_norm(s) for s in NORM_CASES]
    for s, g, w in zip(NORM_CASES, got, want):
        if w["err"]:
            assert g["err"] == w["err"], repr(s)
        else:
            assert g == w, repr(s)


def test_clash_list_agrees_with_server(monkeypatch):
    """화면이 초안 이름으로 다시 재는 겹침(`clashList`)이 서버 `mymenu.clashes` 와 같다 — 하단 탭에 늘 서는 「검색」·「메뉴」는
    다른 쪽 경로가 빈 글이다(Task 2 꼴), 앞 넷 밖 짧은 이름은 견주지 않는다(결정 20485.23)."""
    fac = {"/issues": "이슈", "/decisions": "결정", "/merge": "머지 큐", "/infra": "현황", "/batch": "배치", "/plan": "일정",
           "/acct": "Claude 계정", "/code": "코드"}
    monkeypatch.setattr(ui, "factory_names", lambda: dict(fac))
    monkeypatch.setattr(ui, "TAB_LABELS", {"/acct": "계정"})
    cases = [
        ({"/batch": "결정"}, {}, ["/issues", "/decisions", "/merge", "/infra"]),
        ({"/batch": "검색"}, {"/merge": "메뉴"}, ["/issues", "/merge"]),
        ({}, {"/plan": "현황", "/merge": "배치"}, ["/issues", "/merge", "/infra", "/plan", "/batch"]),
        ({"/code": "계정"}, {}, ["/acct", "/issues"]),
        ({"/code": "계정"}, {}, ["/issues", "/merge", "/infra", "/decisions", "/acct"]),
        ({"/merge": "Git", "/code": "git"}, {"/issues": "GIT"}, ["/issues", "/merge"]),
        ({"/batch": "배치"}, {"/issues": "이슈"}, ["/issues"]),
        # 서버는 casefold 로 견준다 — ß 와 ss, 끝 시그마와 가운데 시그마가 같은 글이다(Task 6)
        ({"/merge": "Straße", "/code": "STRASSE"}, {}, ["/issues", "/merge"]),
        ({"/batch": "ΟΔΟΣ", "/plan": "οδοσ"}, {"/issues": "ΣΤ"}, ["/issues", "/merge"]),
    ]
    for name, tab, paths in cases:
        want = [list(x) for x in mymenu.clashes(name, tab, paths)]
        slots = mymenu.tab_slots(paths)
        rows = [{"p": p, "fl": f, "name": name.get(p, ""), "tab": tab.get(p, ""), "tl": ui.TAB_LABELS.get(p, "")}
                for p, f in fac.items()]
        got = _node(f"console.log(JSON.stringify(M.clashList({json.dumps(rows)}, {json.dumps(slots)})))")
        assert got == want, (name, tab, paths)
    assert any(q == "" for _v, _p, q in mymenu.clashes({"/batch": "검색"}, {}, []))


def test_name_line_copy_agrees_with_server():
    """행 아래 줄·행 메뉴 머리는 서버가 처음 그리고 화면 스크립트가 초안대로 다시 그린다 — 같은 글이다."""
    js = ui.MYMENU_JS
    for text in (mymenu_page.NAME_FAC, mymenu_page.NAME_SAME, mymenu_page.NAME_AUTO, mymenu_page.NAME_SEC):
        assert text in js, text
    assert "하단 탭 「" in js and "하단 탭에 들면 「" in js and "하단 탭에서는 " in js and " — 이름 바꾸기" in js
