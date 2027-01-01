"""화면 문 `ui.page(acts=…)` 와 폰 떠 있는 메뉴(이슈 #20111 판 3 작업 4, 시안 4.0·8·9·10절).

폰 위쪽은 보는 자리다 — 화면마다의 일은 `acts` 한 문으로만 들어가 떠 있는 메뉴의 「이 화면」에 서고, 머리(`.top`)에 새로 서는
누르는 것은 글자 시험이 막는다. 판의 꼴·누른 채 밀기는 브라우저가 재는 자리(`tests/live/`)이고 여기서는 마크업과 규칙의 자리를
본다."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import codeview  # noqa: E402
import secretary_ledger  # noqa: E402
import ui  # noqa: E402
from test_codeview import changes_wt, repo  # noqa: E402,F401 — 픽스처
from test_shell_2308 import PHONE_TOUCH, _blocks, _decls  # noqa: E402


# ── 문 ─────────────────────────────────────────────────────────────────

def test_acts_validation():
    with pytest.raises(ValueError):
        ui.page("t", "", acts=tuple(("k%d" % i, "n", "i%d" % i, "/x") for i in range(9)))
    with pytest.raises(ValueError):
        ui.page("t", "", acts=(("k", "아홉글자이름이다요", "edit", "/x"),))
    with pytest.raises(ValueError):
        ui.page("t", "", acts=(("a", "가", "edit", "/x"), ("b", "나", "edit", "/y")))
    with pytest.raises(ValueError):                         # 같은 이름의 갈래라도 열쇠가 다른 일이면 겹치지 못한다
        ui.page("t", "", acts=(("pc:a", "가", "edit", "/x"), ("b", "나", "edit", "/y")))
    ui.page("t", "", acts=(("pc:a", "가", "edit", "/x"), ("pc:b", "나", "edit", "/y")))      # 한 일을 대상만 바꾼 칸들(이슈 #20559)
    ui.page("t", "", acts=tuple(("k%d" % i, "여덟글자이름이다", "i%d" % i, "/x") for i in range(8)))   # 여덟까지는 선다


def test_more_argument_is_gone():
    with pytest.raises(TypeError):
        ui.page("t", "", more="파일 동작")


def test_seat_rule():
    """자리는 칸 수와 상관없이 첫째가 오른쪽 아래(엄지 쪽)이고 왼쪽으로, 넷이 차면 윗줄 오른쪽부터다(이슈 #20679, 설계 7절)."""
    a = [("k%d" % i, str(i), "i%d" % i, "/x") for i in range(6)]
    assert ui.seat(a[:1]) == [[None, None, None, a[0]]]
    assert ui.seat(a[:3]) == [[None, a[2], a[1], a[0]]]
    assert ui.seat(a[:4]) == [[a[3], a[2], a[1], a[0]]]
    assert ui.seat(a[:5]) == [[None, None, None, a[4]], [a[3], a[2], a[1], a[0]]]
    assert ui.seat(a) == [[None, None, a[5], a[4]], [a[3], a[2], a[1], a[0]]]
    b = [("k%d" % i, str(i), "i%d" % i, "/x") for i in range(8)]
    assert ui.seat(b) == [[b[7], b[6], b[5], b[4]], [b[3], b[2], b[1], b[0]]]
    assert ui.seat(()) == []


def test_fab_rare_buttons_follow_the_cells_in_their_own_box():
    """맨위로·관제소 바꾸기·앱 설정은 「어디서나」 칸 뒤 `.fabrare` 에 따로 선다(이슈 #20679, 설계 7절). 데스크톱은 `display:contents` 라 알약 차례가 그대로다."""
    h = ui.fab_html(search=True)
    m = re.search(r'<div class="fabsec fabany".*?<div class="fabcells">(.*?)</div><div class="fabrare">(.*?)</div></div>', h, re.S)
    assert m
    cells, rare = m.groups()
    for hook in ("data-wd-new", "data-newtalk", "data-ss-open", "data-swopen", "data-app-rec", "data-app-photo"):
        assert hook in cells and hook not in rare, hook
    assert rare.index('class="fabact fabtop"') < rare.index("data-app-consoles") < rare.index("data-app-settings")
    assert re.search(r'data-app-consoles hidden aria-label="관제소 바꾸기">.*?<span class="fabn">관제소<span class="fabpc"> 바꾸기</span></span>', rare, re.S)
    assert ".fabsec,.fabcells,.fabrare{display:contents}" in ui.SHELL_CSS
    phone = "".join(_blocks(ui.CSS, PHONE_TOUCH))
    assert _decls(phone, ".fabany>.fabcells")["flex-flow"] == "row-reverse wrap-reverse"
    # 「사진 찍기」는 「폰 녹음」 바로 다음이다(이슈 #20792) — 같은 order 라 DOM 차례를 따른다. order 가 없으면 맨 앞(오른쪽 아래)에 선다
    assert _decls(phone, ".fabany [data-app-photo]")["order"] == _decls(phone, ".fabany [data-app-rec]")["order"]


def test_issue_view_cells_drop_only_when_the_bottom_issue_cell_carries_views(monkeypatch):
    """하단 줄에 「이슈」 칸(`data-views`)이 있는 콘솔은 작업·만든 순이 「이 화면」에서 빠진다(이슈 #20679). 다른 콘솔은 그대로다."""
    import flow_view as fv
    full = ["turn", "made", "delegate", "stuck", "find", "foldall", "more", "scope"]
    monkeypatch.setattr(ui, "_MINE", ("/decisions", "/issues"))
    work = fv.view_acts("turn", "")
    assert [a[0] for a in work] == full[2:] and fv.view_on("turn", work) == fv.view_on("made", work) == ""
    assert [a[0] for a in fv.view_acts("turn", "", tab="mine")] == ["oneline", "delegate", "stuck", "find", "more", "scope"]
    pages = _issue_pages(monkeypatch)
    for html in pages.values():
        here = _sec(_fab(html), "fabhere")[2]
        assert "data-fk=\"turn\"" not in here and "data-fk=\"made\"" not in here and "aria-current" not in here
    for mine in ((), ("/decisions",), ("/decisions", "/merge", "/plan", "/talk", "/issues")):      # 안 고름, 이슈 칸 없음, 다섯째(하단 줄 밖)
        monkeypatch.setattr(ui, "_MINE", mine)
        acts = fv.view_acts("turn", "")
        assert [a[0] for a in acts] == full and fv.view_on("turn", acts) == "turn", mine


# ── 머리 글자 시험 ──────────────────────────────────────────────────────

_TAG = re.compile(r"<(a|button|input)\b([^>]*)>")
_HEAD_ROW = re.compile(r"(a|button|input)\.[a-z][a-z0-9-]*")


def _top(html):
    i = html.index('<div class="top')
    return html[i:html.index("</div>", i)]


def _allowed(tag, attrs):
    cls = (re.search(r'\bclass="([^"]*)"', attrs) or [None, ""])[1].split()
    for sel, _n, _why in ui.PHONE_TOP["*"]:
        if not _HEAD_ROW.fullmatch(sel):      # 서브탭처럼 머리 줄 밖의 `"*"` 행 — 브라우저 시험(tests/test_phone_top.py)이 잰다
            continue
        t, c = sel.split(".", 1)
        if t == tag and c in cls:
            return sel
    return None


def _head_variants():
    yield "기본", ui.page("t", "<p>x</p>", subtitle="가 · 나")
    yield "찾기 칸", ui.page("t", "", findbox=True, sendkey=False)
    yield "패널", ui.page("t", "", chrome=False)
    yield "acts", ui.page("t", "", acts=(("a", "가", "edit", "/x"),), recent="r")
    ui.set_slot(True)
    try:
        yield "칸", ui.page("t", "")
    finally:
        ui.set_slot(False)


def test_phone_head_text_guard():
    """ui.page 가 내는 .top 안의 a·button·input 은 data-pc 를 달았거나 PHONE_TOP["*"] 에 있다."""
    assert set(ui.PHONE_TOP) == {"*"} or "*" in ui.PHONE_TOP
    for name, html in _head_variants():
        seen = {}
        for tag, attrs in _TAG.findall(_top(html)):
            if re.search(r"\sdata-pc\b", attrs):
                continue
            sel = _allowed(tag, attrs)
            assert sel, (f"{name}: <{tag}{attrs}> — 폰 머리에는 단추를 두지 않는다. "
                         "ui.page(acts=…) 로 넣으면 떠 있는 메뉴의 「이 화면」에 선다")
            seen[sel] = seen.get(sel, 0) + 1
        for sel, n, _why in ui.PHONE_TOP["*"]:
            assert seen.get(sel, 0) <= n, (name, sel)


def test_phone_top_rows_say_why():
    """행마다 CSS 선택자 하나(쉼표 없음)·수·까닭. 머리 줄 행(`"*"` 의 `태그.클래스`)은 글자 시험이 읽는 꼴이다."""
    for key, rows in ui.PHONE_TOP.items():
        assert key == "*" or key.startswith("/"), key
        sels = [sel for sel, _n, _w in rows]
        assert len(sels) == len(set(sels)), key
        for sel, n, why in rows:
            assert sel.strip() == sel and sel and "," not in sel and n >= 1 and why.strip(), (key, sel)
    # 머리 줄 손잡이(화면 보내기·검색·화면 마킹)는 판 4 가 걷었다(시안 결정 45·58) — `"*"` 에는 서브탭 줄만 남는다
    # 남은 머리 줄 행은 단계 뒤로 단추 하나다(이슈 #20200 판 1 — 지금 어디인지 말하는 길잡이라 남는다)
    # 보는 저장소 이름표와 「다른」 칩(이슈 #20179 판 4 작업 7, r2 판단 58)도 지금 범위를 말해 남는다
    # 다시 붙이기(이슈 #20297)는 따로 창(`chrome=0`) 머리에만 서고 좁은 따로 창에서도 남아야 해 `data-pc` 없이 표에 든다
    assert [s for s, _n, _w in ui.PHONE_TOP["*"] if _HEAD_ROW.fullmatch(s)] == ["a.stg-back", "button.topscope", "button.topother",
                                                                                 "button.topdock"]
    assert [s for s, _n, _w in ui.PHONE_TOP["*"]] == ["div.chips[data-subnav] > a.chip", "a.stg-back",
                                                      "button.topscope", "button.topother", "button.topdock"]


def test_phone_hidden_head_marks_are_hidden_in_the_phone_query():
    assert '<label class="topmenu" for="mtog" aria-label="메뉴" data-pc>' in ui.page("t", "")
    phone = "".join(_blocks(ui.CSS, PHONE_TOUCH))
    assert _decls(phone, ".top [data-pc]")["display"] == "none"


@pytest.mark.parametrize("kw", [{}, {"chrome": False}, {"findbox": True, "sendkey": False}])
def test_phone_head_hides_send_search_and_mark(kw):
    """머리의 화면 보내기·검색·화면 마킹은 폰에서 걷는다(시안 결정 45·58) — 화면 보내기는 떠 있는 메뉴 「어디서나」, 검색은 하단 줄
    「검색」(내 메뉴를 안 고른 콘솔은 「어디서나」의 「검색」), 마킹을 끄는 일은 마킹 띠의 「끄기」. DOM 은 남아 `p`·`m` 이 그대로 누른다."""
    top = _top(ui.page("t", "", **kw))
    heads = {c: re.search(r'<(?:a|button)[^>]*\sclass="%s\b[^>]*>' % c, top) for c in ("topsend", "topsearch", "topmark")}
    for c, m in heads.items():
        if c == "topsend" and kw.get("chrome") is False:
            assert m is None                                              # 패널에는 화면 보내기가 없다
            continue
        assert m and re.search(r"\sdata-pc\b", m.group(0)), (kw, c)
    # 머리 오른쪽 단추 자리(`--tr`)도 폰에서는 비운다 — 걷은 단추의 빈자리가 제목을 줄이지 않게
    phone = "".join(_blocks(ui.CSS, PHONE_TOUCH))
    assert "\n  .top{--tl:0px;--tr:0px}" in phone and "\n  .top:has(>.topsec){--tr:0px}" in phone
    assert "\n  .top:has(>.topsec .sx:not([hidden])){--tr:0px}" in phone       # 임시 조수 펼침 표시(`--tr:196px`, 마우스 몫)가 폰 머리 폭을 줄이지 않게


# ── 떠 있는 메뉴 ────────────────────────────────────────────────────────

def _fab(html):
    i = html.index('<div class="fab" ')
    return html[i:html.index('<label class="fabmain"', i)]


def _sec(fab, kind):
    m = re.search(r'<div class="fabsec %s" role="group" aria-label="([^"]+)">'
                  r'<span class="fabsech" aria-hidden="true">([^<]+)</span><div class="fabcells">(.*?)</div>(?:<div class="fabrare">.*?</div>)?</div>' % kind, fab, re.S)
    return m and m.groups()


def _names(cells):
    return re.findall(r'<span class="fabn">([^<]+)</span>', cells)


def test_fab_sections_and_secbtn_in_page(monkeypatch):
    monkeypatch.setattr(ui, "folded", lambda: True)
    html = ui.page("t", "")
    fab = _fab(html)
    any_ = _sec(fab, "fabany")
    assert any_[:2] == ("어디서나", "어디서나")
    assert _names(any_[2]) == ["새 이슈", "새 대화", "인박스에 던지기", "화면 보내기", "폰 녹음", "사진 찍기"]
    assert 'data-app-rec hidden>' in any_[2]                            # 앱이 녹음을 쓸 때만 서는 칸(판 4) — 처음엔 감춰 둔다
    assert 'data-app-photo hidden>' in any_[2]                          # 앱이 카메라를 쓸 때만 서는 칸(이슈 #20792) — 처음엔 감춰 둔다
    rare = fab[fab.index('<div class="fabrare">'):]                       # 드문 셋은 칸 뒤 작은 단추(이슈 #20679)
    assert 'data-app-settings hidden>' in rare                           # 앱 안에서만 서는 칸(이슈 #20594) — 처음엔 감춰 둔다
    assert 'data-app-consoles hidden' in rare                            # 이은 관제소가 둘 이상일 때만 서는 칸(판 2) — 처음엔 감춰 둔다
    assert '<p class="fabhint" hidden><span data-h="slide" hidden>누른 채 밀어서 떼도 된다.</span><span data-h="ring" hidden></span>' in fab
    assert '<div class="fabload" hidden></div>' in fab                  # 부하 줄의 자리(이슈 #20679) — 폰에서 펼 때 채운다
    assert "fabhere" not in fab                                         # 절이 비면 서지 않는다

    acts = (("up", "STT 업로드", "mic", "/meetings?upload=1"), ("log", "기록", "history", "log"))
    fab = _fab(ui.page("t", "", acts=acts))
    here = _sec(fab, "fabhere")
    assert here[:2] == ("이 화면", "이 화면") and _names(here[2]) == ["기록", "STT 업로드"]      # 첫째가 오른쪽 끝이다(이슈 #20679)
    assert f'<a class="fabact" href="/meetings?upload=1" data-fk="up">{ui.icon("mic")}' in here[2]
    assert f'<button type="button" class="fabact" data-fab-pact="log" data-fk="log">{ui.icon("history")}' in here[2]
    assert fab.index("fabany") < fab.index("fabhere")                   # 바닥(엄지 쪽)이 이 화면이다

    six = tuple((f"k{i}", f"칸{i}", f"i{i}", f"/x{i}") for i in range(6))
    cells = _sec(_fab(ui.page("t", "", acts=six)), "fabhere")[2]
    assert re.findall(r'<span class="fabgap" aria-hidden="true"></span>|<span class="fabn">([^<]+)</span>', cells) == \
        ["", "", "칸5", "칸4", "칸3", "칸2", "칸1", "칸0"]

    nav_end = html.index("</nav>")
    sec = re.search(r'<a class="secbtn" href="/secretary" role="button" data-sec data-slot="secretary" aria-label="([^"]+)" aria-pressed="false"', html)
    assert sec and sec.group(1) == secretary_ledger.NAME and sec.start() > nav_end   # nav 밖, 하단 줄 오른쪽 끝
    assert ui.icon("room_service") in html[sec.start():html.index("</a>", sec.start())]
    assert "secbtn" not in ui.page("t", "", chrome=False) and "secbtn" not in ui.page("t", "", acts=acts, chrome=False)
    assert 'class="fab"' not in ui.page("t", "", acts=acts, chrome=False)


def test_unfolded_console_gets_search_cell(monkeypatch):
    monkeypatch.setattr(ui, "folded", lambda: False)
    cells = _sec(_fab(ui.page("t", "")), "fabany")[2]
    assert _names(cells) == ["새 이슈", "새 대화", "인박스에 던지기", "화면 보내기", "통합 검색", "폰 녹음", "사진 찍기"]
    assert f'<a class="fabact fabsrch" href="/search" data-swopen>{ui.icon("search")}' in cells
    monkeypatch.setattr(ui, "folded", lambda: True)
    assert "fabsrch" not in ui.page("t", "")


def test_phone_panel_rules_live_in_the_phone_query():
    phone = "".join(_blocks(ui.CSS, PHONE_TOUCH))
    acts = _decls(phone, ".fabacts")
    assert acts["border-radius"] == "20px" and "328px" in acts["width"] and acts["right"] == "8px"
    assert "cubic-bezier(0.05,0.7,0.1,1)" in acts["transition"] and "300ms" in acts["transition"]
    assert _decls(phone, ".fabcells")["grid-template-columns"] == "repeat(4,minmax(0,1fr))"
    assert _decls(phone, ".fabact")["min-height"] == "60px"
    main = _decls(phone, ".fabmain")
    assert (main["width"], main["height"]) == ("48px", "48px")
    sec = _decls(phone, ".secbtn")
    assert (sec["width"], sec["height"], sec["display"]) == ("56px", "48px", "flex")
    assert "128px" in _decls(phone, "body:not(.nochrome)")["padding-bottom"]
    assert _decls(phone, "body.navhide .fabmain")["opacity"] == "0"
    # 데스크톱·좁은 마우스 창은 알약 꼴 그대로 — 새 절의 꾸밈은 폰 밖에서 안 선다
    for sel in (".secbtn", ".fabhere", ".fabsech", ".fabsrch"):
        assert re.search(r"(^|[},])\s*" + re.escape(sel) + r"(,[^{]*)?\{[^}]*display:none", ui.CSS, re.M), sel
    assert ".fabsec,.fabcells,.fabrare{display:contents}" in ui.CSS
    # 대화 화면에는 ＋ 도 조수 단추도 없다
    assert "body:has(#sessionchat.talk) .secbtn" in ui.TALK_CSS


# ── 파일 화면 ───────────────────────────────────────────────────────────

pytestmark_code = pytest.mark.usefixtures("code_server_base")


def _page(path, q=None):
    codeview._BRANCH_MAP_CACHE.clear()
    r = codeview.handle(path, q or {})
    assert r.code == 200, (r.code, str(r.body)[-600:])
    return r.body


@pytestmark_code
def test_file_head_acts_and_noscript(repo):
    body = _page("/code/edge/main/blob/src/A.java")
    here = _sec(_fab(body), "fabhere")
    keys = re.findall(r'data-fab-pact="([^"]+)"', here[2])
    names = dict(zip(keys, _names(here[2])))
    assert names == {"ask": "여기서 묻기", "log": "기록", "pick": "문자열 기록", "diff": "직전 diff", "raw": "원문", "dir": "이 폴더 검색", "edit": "편집"}
    for k in keys:                                                      # 칸마다 본문에 대신 누를 것이 하나
        assert body.count(f'data-pact="{k}"') == 1, k
    assert "data-more-src" not in body and "topmore" not in body
    flat = [a for row in ui.seat(codeview.file_acts(body)) for a in row if a]
    assert [a[0] for a in flat] == keys
    ns = [x for x in re.findall(r"<noscript>.*?</noscript>", body) if "filehead" in x]
    assert len(ns) == 1 and PHONE_TOUCH in ns[0] and ".agrp{display:" in ns[0] and ".fabhere{display:none" in ns[0]

    bin_keys = [a[0] for a in codeview.file_acts(_page("/code/edge/main/blob/img/x.png"))]
    assert "pick" not in bin_keys and "log" in bin_keys               # 바이너리는 문자열 기록 없음


@pytestmark_code
def test_file_acts_are_one_table():
    assert [k for k, _n, _i in codeview.FILE_ACTS] == ["ask", "log", "pick", "diff", "raw", "dir", "edit", "rv"]
    html = '<a data-pact="raw">원문</a><a data-pact="log">기록</a><a data-pact="nope">x</a>'
    assert codeview.file_acts(html) == (("log", "기록", "history", "log"), ("raw", "원문", "description", "raw"))


# ── 이슈 목록 보기 칸(판 4 결정 48) ──────────────────────────────────────

def _issue_pages(monkeypatch):
    import flow
    import flow_view as fv
    import made_view as mv
    from test_flow_page import _issue, _rows
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1)]), [], ""))
    return {"turn": fv.render_page("TOK", q="대화"), "made": mv.render_page({"view": ["made"], "q": ["대화"]})}


def test_issue_list_views_get_view_cells_and_more(monkeypatch):
    """이슈 화면 쪽은 「이 화면」에 작업·만든 순·맡길 거리·더 보기 — 작업·만든 순 칸 주소는 거르기 글을 싣고 지금 보기 칸이 켜진다. 「더 보기」는 도구줄 ⋯ 를 대신 누르고 ⋯ 는 폰에서 걷는다. 스크립트가 없으면 ⋯ 가 위에 되살아난다."""
    import flow_view as fv
    import icon_scan
    q = "q=%EB%8C%80%ED%99%94"
    hrefs = {"turn": "/issues?t=work&amp;" + q, "made": "/issues?view=made&amp;" + q, "delegate": "/delegate"}
    lit = {"turn": ["turn"], "made": ["made"]}
    for view, html in _issue_pages(monkeypatch).items():
        here = _sec(_fab(html), "fabhere")
        # 「보는 저장소」 칸(이슈 #20179 판 4 판단 58)은 「어디서나」 맨 앞 칸으로 옮겼다(이슈 #20420 ①) — 「이 화면」은 셋과 필터 칸·더 보기, 작업 탭은 모두 펼치기(이슈 #20681)까지다. 넷이 넘으면 `ui.seat` 대로 첫 칸이 아랫줄 오른쪽 끝(엄지 자리)이다
        assert here and _names(here[2]) == ["더 보기"] + ["모두 펼치기"] * (view == "turn") + ["필터 칸", "막힌 이슈", "맡길 거리", "만든 순", "작업"], view
        assert 'data-fk="scope"' not in here[2]
        assert html.count('data-pact="scope"') == 1                      # 폰 머리 이름표 하나를 대신 누른다
        cells = re.findall(r'<(a|button) (?:type="button" )?class="fabact"([^>]*)>', here[2])
        on = [re.search(r'data-fk="([^"]+)"', a).group(1) for _t, a in cells if 'aria-current="page"' in a]
        assert on == lit[view], (view, on)
        for key, ic in (("turn", "flag"), ("made", "format_list_numbered"), ("delegate", "outbox")):
            assert f'<a class="fabact" href="{hrefs[key]}" data-fk="{key}"' in here[2], (view, key)
            assert ui.icon(ic) in here[2]
        assert f'data-fab-pact="viewmore" data-fk="more">{ui.icon("more_horiz")}' in here[2]
        summ = re.search(r'<details class="rowmenu wf-tools"><summary([^>]*)>', html).group(1)
        assert ' data-pc data-pact="viewmore"' in summ and html.count('data-pact="viewmore"') == 1
        ns = [x for x in re.findall(r"<noscript>.*?</noscript>", html, re.S) if "wf-tools" in x]
        assert len(ns) == 1 and PHONE_TOUCH in ns[0] and ".fabhere{display:none" in ns[0]
        assert 'class="chips wf-seg"' not in html          # 보기 칩 줄은 걷었다 — 보기는 제목 줄 탭이 고른다
    # 사슬 보기는 이 판 밖 — ⋯ 를 위에 그대로 둔다
    assert "data-pc" not in fv.toolbar("chains") and "<noscript>" not in fv.toolbar("chains")
    assert set(fv.VIEW_ICONS.values()) | {fv.MORE_ACT[2]} <= icon_scan._constant_icons()


def test_mine_tab_acts_lead_with_oneline():
    """「내가 할 일」 탭은 「이 화면」 맨 앞이 한 줄 담기(이슈 #20152 판 2 계획이 정한 것 2) — 아랫줄 오른쪽 끝(엄지 자리)."""
    import flow_view as fv
    import icon_scan
    acts = fv.view_acts("turn", "", tab="mine")
    assert acts[0] == fv.ONELINE_ACT == ("oneline", "할 일 담기", "add", "oneline")
    work = fv.view_acts("turn", "", tab="work")
    assert fv.view_acts("turn", "") == work and tuple(a for a in work if a != fv.FOLDALL_ACT) == acts[1:]
    assert fv.FOLDALL_ACT in fv.view_acts("turn", "", tab="done")          # 「내가 할 일」 보드에는 펼칠 행이 없다
    assert len(ui._check_acts(acts)) == 8
    rows = ui.seat(acts)
    assert rows[-1][-1] == fv.ONELINE_ACT
    assert [a[1] for a in rows[-1]] == ["맡길 거리", "만든 순", "작업", "할 일 담기"]
    assert [a[1] if a else None for a in rows[0]] == ["보는 저장소", "더 보기", "필터 칸", "막힌 이슈"]
    assert fv.ONELINE_ACT[2] in icon_scan._constant_icons()


def test_act_on_names_a_cell():
    acts = (("a", "가", "edit", "/x"), ("b", "나", "flag", "/y"))
    here = _sec(_fab(ui.page("t", "", acts=acts, act_on="b")), "fabhere")[2]
    assert '<a class="fabact" href="/y" data-fk="b" aria-current="page">' in here and here.count("aria-current") == 1
    assert "aria-current" not in _sec(_fab(ui.page("t", "", acts=acts)), "fabhere")[2]
    with pytest.raises(ValueError):
        ui.page("t", "", acts=acts, act_on="c")


def test_issue_list_table_rows_after_pan4():
    rows = {sel: why for sel, _n, why in ui._ISSUES_TOP}
    assert ".wf-tools > summary" not in rows
    assert ".wf-seg > a.chip" not in rows          # 보기 칩 줄은 걷었다(이슈 #20619) — 남는 것은 제목 줄 탭이다
    assert "만든 순" in rows[".wf-tabs a"] and "판 4 가" not in rows[".wf-tabs a"]


def test_phone_hides_body_handles_and_lifts_the_hidden_menu():
    """폰 블록은 본문의 걷은 손잡이(`data-pc`)도 감추고(셸이 있는 쪽만 — 패널·칸에는 「이 화면」이 없다), 감춘 ⋯ 의 판은 아래쪽
    엄지 자리에 떠서 굴린 자리에서도 보인다. 켜진 칸은 고른 칩과 같은 바탕이다."""
    phone = "".join(_blocks(ui.CSS, PHONE_TOUCH))
    assert _decls(phone, "body:not(.nochrome,.slot) [data-pc]")["display"] == "none"
    menu = _decls(phone, "body:not(.nochrome,.slot) .wf-tools[open]:has(>summary[data-pc])>.rmenu")
    assert menu["position"] == "fixed" and menu["top"] == "auto" and "121px" in menu["bottom"]
    assert _decls(phone, ".fabact[aria-current]")["background"] == "var(--sel-bg)"


def test_phone_fab_cell_names_wrap_at_spaces():
    """폰 ＋ 메뉴 칸 이름은 띄어쓰기 자리에서 꺾는다 — 「인박스에 던지 / 기」(#20206).
    keep-all 이 낱말 안 꺾임을 막고, 칸(75px)보다 긴 낱말만 anywhere 가 글자 사이에서 꺾는다."""
    phone = "".join(_blocks(ui.CSS, PHONE_TOUCH))
    d = _decls(phone, ".fabact .fabn")
    assert d["word-break"] == "keep-all"
    assert d["overflow-wrap"] == "anywhere"


# ── 저장소·인박스 칸은 메뉴 시트가 맡는다(이슈 #20679) ───────────────────────────────────────────────────────────

def test_fab_has_no_scope_cell_and_still_drops_scope_act():
    h = ui.fab_html(acts=(ui.SCOPE_ACT, ("pin", "고정", "push_pin", "pin")))
    assert "fabscope" not in h and "data-scope-open" not in h and "보는 저장소" not in h
    here = re.search(r'<div class="fabsec fabhere".*', h, re.S).group(0)
    assert 'data-fk="scope"' not in here and 'data-fk="pin"' in here
    assert 'fabhere' not in ui.fab_html(acts=(ui.SCOPE_ACT,))


def test_fab_keeps_the_scope_cell_only_without_a_menu_cell():
    """내 메뉴를 안 고른 콘솔(`search`)은 하단에 「메뉴」 칸이 없어 저장소 칸이 ＋ 판에 남는다 — 폰 판에서만 서고 레일과 좁은 마우스 창에는 안 선다."""
    assert ui.fab_html(search=True).count('class="fabact fabscope" data-scope-open') == 1
    phone, css = "".join(_blocks(ui.CSS, PHONE_TOUCH)), ui.SHELL_CSS
    assert _decls(phone, ".fabany .fabscope")["display"] == "flex" and "\n.fabscope{display:none}\n" in css


def test_inbox_cell_is_desktop_only_and_the_sheet_row_takes_the_red_mark():
    """인박스 칸은 폰에서만 감추고(데스크톱 알약에는 남는다), 다른 저장소의 빨간 표지는 메뉴 시트의 「보는 저장소」 줄이 받는다."""
    phone = "".join(_blocks(ui.CSS, PHONE_TOUCH))
    assert _decls(phone, ".fabany:not(:has(.fabscope)) .fabinbox")["display"] == "none"
    assert ":is(.fabscope,.sheet [data-scope-open]).hot>.msr:first-child{color:var(--danger)}" in ui.SHELL_CSS
    assert 'class="fabact fabinbox" href="/inbox"' in ui.fab_html()

