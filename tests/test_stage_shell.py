"""폰 단계 이동(이슈 #20200 판 2 작업 5) — 껍데기 문서(`stageshell.render_shell`, 주소 `stage=1`)·갈아타기 부트(`web/stageboot.js`)·
설정 「폰」 스위치(쿠키 `wd_stage`).

껍데기는 주소 표지 `stage=1` 인 문서 이동에만 서고, 쿠키·힌트는 보지 않는다. 부트는 사내 길이면 쿠키가 정확히 `wd_stage=0` 이 아닌 크롬 문서
이동에(기본 켬), 사외 길이면 쿠키가 안 닿아 모든 크롬 문서 이동에 싣는다. 끄면(쿠키 `0`) 사내 폰 화면은 판 2 장치를 한 글자도 갖지 않는다.
"""
import html as htmlmod
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import console  # noqa: E402,F401  (라우트 표를 싣는다)
import desk  # noqa: E402
import stages  # noqa: E402
import ui  # noqa: E402
from helpers import RELAY_PREFIX, LiveConsole, relay_request  # noqa: E402
from test_base_path import _plain_console, _settled as _settled_get  # noqa: E402

DOC = {"Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate"}
PHONE = {**DOC, "Sec-CH-UA-Mobile": "?1"}
ON = {**PHONE, "Cookie": "wd_stage=1"}


@pytest.fixture(autouse=True)
def _reset():
    ui.set_chrome(True)
    ui.set_slot(False)
    ui.set_stage_slot(False)
    ui.set_desk_boot(False)
    ui.set_stage_boot(False)
    ui.set_desk_window("tabs")          # 데스크톱 부트와의 차례를 잰다 — 시험의 기본은 셸 없음(루트 conftest `_plain_window`)
    desk.PLAIN = False                  # conftest 가 시험이 끝나면 되돌린다
    yield
    ui.set_chrome(True)
    ui.set_slot(False)
    ui.set_stage_slot(False)
    ui.set_desk_boot(False)
    ui.set_stage_boot(False)
    ui.set_request_path(None)


def _text(x):
    return x.decode() if isinstance(x, bytes) else x


def _body_tag(html):
    return re.search(r"<body[^>]*>", _text(html)).group(0)


def _attr(html, name):
    m = re.search(" " + name + r'="([^"]*)"', _body_tag(html))
    return None if m is None else htmlmod.unescape(m.group(1))


def _is_shell(html):
    return 'class="stage-shell"' in _body_tag(html)


# ── 순수 판정 ─────────────────────────────────────────────────────────────────

def _q(qs):
    import urllib.parse
    return urllib.parse.parse_qs(qs)


def test_wants_shell_gate():
    w = stageshell_mod().wants_shell
    assert w("GET", "/issues/12", _q("stage=1"), PHONE)
    assert w("GET", "/issues", _q("stage=1&view=list"), DOC)                     # 힌트·쿠키는 안 본다
    assert w("GET", "/merge/40/gate", _q("stage=1"), DOC)                        # 단계 지도의 고정 갈래
    assert w("GET", "/issues/12/report/3", _q("stage=1"), DOC)                   # 단계 3
    assert not w("GET", "/issues/12", {}, ON)                                    # 표지 없음
    assert not w("GET", "/issues/12", _q("stage=0"), ON)
    assert not w("POST", "/issues/12", _q("stage=1"), DOC)
    assert not w("GET", "/issues/12", _q("stage=1"), {**DOC, "Sec-Fetch-Dest": "iframe"})
    assert not w("GET", "/issues/12", _q("stage=1"), {})
    assert not w("GET", "/issues/12", _q("stage=1"), None)
    for extra in ("chrome=0", "wdslot=1", "wdstage=1", "desk=1"):
        assert not w("GET", "/issues/12", _q("stage=1&" + extra), DOC), extra
    # 크롬 화면만 싼다(R11) — 지도의 「모르는 주소」 갈래·격리 문서·자산은 싸지 않는다
    for path in ("/login", "/confirm", "/show/k1/p.html", "/assets/shell.0123.css", "/sw.js", "/offsite/x",
                 "/issues/12/report/3/a/x.html", "/code/edge/main/preview/a.html"):
        assert not w("GET", path, _q("stage=1"), DOC), path


def test_boot_wanted_gate():
    b = stageshell_mod().boot_wanted
    assert b("GET", "/issues", {}, ON, False)
    assert b("GET", "/issues", {}, PHONE, True)                                  # 사외 길은 쿠키가 안 와 늘 싣는다
    assert b("GET", "/issues", _q("desk=1"), ON, False)                          # 셸 주소의 질의는 부트를 막지 않는다
    assert b("GET", "/issues", {}, PHONE, False)                                 # 기본 켬(판 3 머지 B) — 쿠키 없음도 싣는다
    assert b("GET", "/issues", {}, {**PHONE, "Cookie": "wd_stage=yes"}, False)
    assert not b("GET", "/issues", {}, {**PHONE, "Cookie": "wd_stage=0"}, False)
    for qs in ("stage=1", "stage=0", "wdstage=1", "chrome=0", "wdslot=1"):
        assert not b("GET", "/issues", _q(qs), ON, False), qs
        assert not b("GET", "/issues", _q(qs), PHONE, True), qs
    assert not b("GET", "/issues", {}, {**ON, "Sec-Fetch-Dest": "iframe"}, False)
    assert not b("POST", "/issues", {}, ON, False)
    assert not b("GET", "/login", {}, ON, False) and not b("GET", "/show/k1/p.html", {}, PHONE, True)


def test_cookie_off_reads_exactly_zero():
    s = stageshell_mod()
    assert s.COOKIE == "wd_stage" and s.PARAM == ui.STAGE_SHELL_PARAM == "stage"
    assert not s.cookie_on({"Cookie": "a=1; wd_stage=0"})
    for raw in ("wd_stage=1", "wd_stage=", "wd_stage=00", "wd_stage=yes", "x=0", ""):
        assert s.cookie_on({"Cookie": raw}), raw
    assert s.cookie_on(None)


def stageshell_mod():
    import stageshell
    return stageshell


def test_menu_ver_follows_first_tier(monkeypatch):
    import hashlib
    monkeypatch.setattr(ui, "_MINE", ("/issues", "/merge"))
    a = ui.menu_ver()
    # 다시 누르기 설정(이슈 #20564)과 「검색」 칸 설정(이슈 #20619)이 판에 든다 — 바꾸면 열린 껍데기가 하단 줄을 다시 받는다
    assert a == hashlib.sha256(("\n".join(ui.first_tier()) + "\nretap=" + ui.nav_retap() + "\nfind=" + ui.nav_find()).encode()).hexdigest()[:8]
    monkeypatch.setattr(ui, "_MINE", ("/merge", "/issues"))
    assert ui.menu_ver() != a and len(ui.menu_ver()) == 8


# ── 단계 지도(R4) — 브라우저가 서버 왕복 없이 `info(url)` 을 짓는 재료 ─────────────

def _info(m, url):
    """`data-stage-map` 을 읽는 참조 해석기 — 작업 6 의 `info(url)` 이 따를 차례 그대로다(보고서에 적었다)."""
    p = url.split("?", 1)[0].split("#", 1)[0] or "/"
    if any(re.search(rx, p) for rx in m["apart"]):
        return {"level": 0, "parent": "", "tab": ""}
    if p in m["roots"]:
        return {"level": 1, "parent": "", "tab": m["roots"][p]}
    for rx, level, parent, tab in m["rules"]:
        hit = re.search(rx, p)
        if hit:
            return {"level": level, "parent": re.sub(r"\$(\d)", lambda g: hit.group(int(g.group(1))), parent), "tab": tab}
    best = None
    for r in m["roots"]:
        if r != "/" and p.startswith(r + "/") and (best is None or len(r) > len(best)):
            best = r
    if best:
        return {"level": 2, "parent": best, "tab": m["roots"][best]}
    level, parent, tab = m["other"]
    return {"level": level, "parent": parent, "tab": tab}


def test_stage_map_reproduces_stages_of():
    s = stageshell_mod()
    menu = desk.menu_rows()
    m = s.stage_map()
    assert set(m) == {"tabs", "roots", "rules", "apart", "raw", "other"}
    assert m["tabs"] == s.tab_roots() and m["tabs"]
    tabs = set(m["tabs"])
    probe = ([p for p, _l, _i in menu] + ["/", "/issues/12", "/issues/12/talk", "/issues/12/report/3", "/issues/12/file/9",
             "/issues/12/split", "/merge/40/gate", "/secretary/7", "/assist/chat", "/ai/s/ab12cd34", "/docs/console/x.md",
             "/code/edge/main/blob/a.py", "/projects/5", "/customers/3", "/customers/3/body", "/search", "/river", "/skyline", "/usage", "/confirm", "/login", "/nowhere/x",
             "/issues/12/report/3/a/x.html", "/code/edge/main/preview/a.html", "/show/k1/proto.html",
             "/screen/s/" + "0" * 40 + "/i.png", "/offsite/x"]
             + [p + "/child" for p, _l, _i in menu if p != "/"])
    for path in probe:
        st = stages.of(path, menu)
        got = _info(m, path + "?q=1#frag")
        assert (got["level"], got["parent"]) == (st.level, st.parent), path
        chain = stages.chain(path, menu)
        want = "" if not st.level else (chain[0] if chain[0] in tabs else "menu")
        assert got["tab"] == want, path


def test_stage_map_is_compact_json():
    raw = json.dumps(stageshell_mod().stage_map(), ensure_ascii=False, separators=(",", ":"))
    assert len(raw) < 6000                                                        # 껍데기 몸에 실리는 글이다


# ── 껍데기 문서 ──────────────────────────────────────────────────────────────

def test_shell_served_on_stage_marker():
    with LiveConsole() as c:
        s, h, html = c.request("GET", "/issues/12?stage=1", PHONE)
    assert s == 200 and _is_shell(html)
    assert h["cache-control"] == "no-store"
    assert _attr(html, "data-stage-target") == "/issues/12"
    assert json.loads(_attr(html, "data-stage-chain")) == ["/issues", "/issues/12"]
    assert json.loads(_attr(html, "data-stage-map")) == stageshell_mod().stage_map()
    assert _attr(html, "data-stage-home") == ui.home_path()
    assert _attr(html, "data-folded") in ("0", "1") and _attr(html, "data-menu-ver") == ui.menu_ver()
    assert _attr(html, "data-fresh-seq") is not None and _attr(html, "data-fresh-boot") is not None
    head = html[:html.index("<body")]
    assert ui.STAGE_JS_URL in head and ui.STAGE_CSS_URL in head and ui.shell_css_url() in head
    assert head.index(ui.NAVFOLD_BOOT_URL) < head.index(ui.shell_css_url()) < head.index(ui.STAGE_CSS_URL)
    # 손맛 상수는 실릴 때 한 번 읽는다 — `feel.js` 는 동기로 `stage.js` 앞, Motion 은 defer
    assert f'<script src="{ui.FEEL_JS_URL}"></script>' in head and head.index(ui.FEEL_JS_URL) < head.index(ui.STAGE_JS_URL)
    assert f'<script src="{ui.MOTION_JS_URL}" defer></script>' in head
    assert '<link rel="manifest"' in head and "theme-color" in head and '<link rel="icon"' in head
    body = html[html.index("<body"):]
    for mark in ('<header id="sg-head"', 'class="sg-back"', 'class="sg-bl"', 'class="sg-t"', 'class="sg-s"',
                 '<nav class="sg-faces" hidden', '<p id="sg-sum" hidden>', '<main id="sg-slots"', 'id="sg-edge"', 'id="sg-note" role="status"', "<nav>"):
        assert mark in body, mark
    # 머리 ⋮(이슈 #20420 ③) — 숨은 채 머리 끝에 서고, 맨 칸이 `data-stage-more` 를 달면 `drawHead` 가 켠다
    hd = body[body.index('<header id="sg-head"'):body.index("</header>")]
    assert re.search(r'<button type="button" class="sg-more" hidden [^>]*aria-haspopup="menu"', hd)
    assert hd.endswith(f'{ui.icon("more_horiz")}</button>') and hd.index('class="sg-s"') < hd.index('class="sg-more"')
    # 이슈 넘기기(이슈 #20651) — 숨은 채 면 줄 바로 뒤에 서고, 맨 칸이 `data-stage-step` 을 달면 켠다. 이름표는 단추마다
    st = re.search(r'</nav><div id="sg-step" hidden role="group"[^>]*>(.*?)</div>', body).group(1)
    assert re.findall(r'data-step="(\w+)"[^>]*aria-label="([^"]+)"', st) == [("prev", "이전 이슈"), ("next", "다음 이슈")]
    assert "#sg-step[hidden]{display:none}" in ui.STAGE_CSS and "body.stage-shell.sg-h #sg-step{top:calc(56px + var(--ls,0px))}" in ui.STAGE_CSS
    css = ui.STAGE_CSS
    assert "#sg-head .sg-more[hidden]{display:none}" in css and "body.stage-shell.sg-m #sg-head{padding-right:52px}" in css
    # 둘째 줄이 빈 머리는 제목이 가운데 선다 — 빈 줄은 칸에서 빠져 제목이 줄의 위에 붙었다(이슈 #20806)
    assert "#sg-head:has(.sg-s:empty) .sg-t{grid-row:1 / span 2;align-self:center}" in css and "#sg-head .sg-s:empty{display:none}" in css
    assert "body.stage #sessionchat.talk>.tk-menu[data-at=top]{top:8px" in css
    # 화면 몸통·화면 머리·셸 번들은 없다 — 화면은 칸 iframe 이 `wdstage=1` 로 싣는다
    for mark in ('class="top"', "tl-row", ui.SHEET_JS_URL, ui.STAGESLOT_JS_URL, ui.STAGEBOOT_URL, ui.DESK_JS_URL,
                 'class="fabmain"', '<aside class="drawer">'):
        assert mark not in html, mark


def test_shell_has_secbtn_beside_nav():
    """조수 단추는 껍데기 하단 줄 옆에 선다(판 3 정한 것 4) — `ui.sec_html()` 그대로 하나, 하단 탭(`ui.nav`) 뒤. 끈 폰과 같은 자리라
    shell.css 의 폰 꼴(`.secbtn` 오른쪽 아래 56x48)을 그대로 받는다. 누름과 표지는 껍데기 스크립트가 맨 칸 문서의 단추에 맡긴다."""
    for target in ("/issues/12", "/issues"):
        out = stageshell_mod().render_shell(target, stamp=("b", "3"))
        body = out[out.index("<body"):]
        btns = re.findall(r'<a class="secbtn"[^>]*>', body)
        assert len(btns) == 1 and " data-sec" in btns[0], btns
        assert ui.sec_html() in body
        nav_end = body.index("</nav>", body.index("<nav>"))                     # 하단 탭(면 줄 `nav.sg-faces` 아님)
        assert body.index('class="secbtn"') > nav_end


def test_shell_viewport_resizes_content():
    """자판이 껍데기 높이를 줄이게 한다(판 3 정한 것 6) — 껍데기 viewport 에 `interactive-widget=resizes-content`. 그래서 칸 iframe 도 줄어
    칸 문서의 `visualViewport` 가 맞는 높이를 갖는다. 자판 판정과 하단 줄 접기는 `stage.js`(`test_kbd_judgment`)·`stage.css`(아래)."""
    out = stageshell_mod().render_shell("/issues/12", stamp=("b", "3"))
    metas = re.findall(r'<meta name="viewport" content="([^"]*)">', out)
    assert len(metas) == 1, metas
    parts = [x.strip() for x in metas[0].split(",")]
    assert "interactive-widget=resizes-content" in parts and "width=device-width" in parts and "viewport-fit=cover" in parts, parts


def test_pane_iframe_allows_wake_lock():
    """칸 iframe 은 화면 켜 두기를 허용한다(판 3 작업 4) — 같은 출처여도 iframe 은 `allow` 없이 `screen-wake-lock` 이 막힌다. 칸을 세우는
    자리(`ensure`)가 `f.allow='screen-wake-lock'`. 실측은 장면 `wake`."""
    js = str(ui.STAGE_JS)
    i = js.index("function ensure(")
    part = js[i:js.index("f.src=", i)]
    assert "f.allow='screen-wake-lock';" in part, part


def test_shell_carries_the_load_strip_after_the_bottom_row():
    """부하 띠(이슈 #20769) — 껍데기에 띠 둘과 그 스크립트가 하단 줄과 조수 단추 바로 뒤에 선다. 스크립트가 하단 줄의 높이를 재므로 그 뒤여야 한다.
    자산은 판정을 든 fabload.js 와 loadstrip.js 를 이은 하나다(껍데기는 셸 번들을 안 싣는다)."""
    out = stageshell_mod().render_shell("/issues", stamp=("b", "3"))
    body = out[out.index("<body"):]
    assert ui.sec_html() + ui.loadstrip_html() + f'<script src="{ui.LOADSTRIP_JS_URL}"></script>' in body
    assert body.count('class="loadstrip"') == 2 and body.count(' id="sg-load"') == 1
    js = ui.shell_asset(ui.LOADSTRIP_JS_URL.rsplit("/", 1)[1])[0].decode()
    assert js.index("window.wdFabLoad={pure") < js.index("window.wdLoadStrip={pure")
    parts = ui.SHELL_JS_PARTS
    assert parts.index(ui.LOADSTRIP_JS) == parts.index(ui.FABLOAD_JS) + 1


def test_stage_css_moves_the_rows_for_the_load_strip():
    """위 띠가 선 큰 글자에서만 `--ls` 가 6px 이고, 화면 맨 위에 붙는 껍데기의 줄은 모두 그 값을 더한다. 집중 보기의 칸 자리는 뺀다. 불러오는 막대는
    칸이 화면 맨 위에서 시작할 때만 띠 아래로 내린다."""
    css = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "stage.css"), encoding="utf-8").read()
    rules = [(sel.strip(), body) for sel, body in re.findall(r"([^{}]*)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S))]
    assert [sel for sel, body in rules if re.search(r"--ls\s*:", body)] == ["html.ls-top[data-big] body.stage-shell"]
    for name in ("#sg-head", "nav.sg-faces", "#sg-step", "#sg-sum", "#sg-scope", "#sg-slots", ".appname[data-nm=head]"):
        tops = [(sel, body) for sel, body in rules if sel.endswith(name) and "sg-focus" not in sel and re.search(r"(?:^|;)\s*top:", body)]
        assert tops and all("var(--ls,0px)" in body for _sel, body in tops), (name, tops)
    assert ("body.stage-shell.sg-focus #sg-slots", "top:var(--sat);bottom:calc(var(--sab) + var(--wd-hold,0px))") in rules
    bars = [(sel, body) for sel, body in rules if sel.startswith("html.ls-top") and sel.endswith(".sg-slot>.sg-bar")]
    assert bars == [("html.ls-top body.stage-shell:not(.sg-h,.sg-f,.sg-sc) .sg-slot>.sg-bar", "top:calc(8px + var(--sat))"),
                    ("html.ls-top body.stage-shell.sg-focus .sg-slot>.sg-bar", "top:8px")]


def test_stage_head_title_centers_when_subtitle_empty():
    """부제가 비면(`p.sg-s:empty` 는 감춘다) 제목이 머리 두 줄을 다 써 가운데 서고, 부제가 있으면 윗줄 그대로다 — 뒤로 단추와 같은 높이."""
    css = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "stage.css"), encoding="utf-8").read()
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules = {sel.strip(): body for sel, body in re.findall(r"([^{}]*)\{([^{}]*)\}", css)}
    assert "#sg-head .sg-s:empty" in rules and "display:none" in rules["#sg-head .sg-s:empty"]
    body = rules["#sg-head:has(.sg-s:empty) .sg-t"]
    assert "grid-row:1 / span 2" in body and "align-self:center" in body
    assert "grid-row" not in rules["#sg-head .sg-t"] and "align-self" not in rules["#sg-head .sg-t"]   # 부제가 있으면 윗줄 그대로


def test_stage_css_lets_a_finger_move_the_face_strip_and_fades_the_hidden_side():
    """면 줄은 `<nav>` 라 shell.css 의 `nav{touch-action:none}`(하단 띠 몫)을 물려받는다. 풀지 않으면 넘친 탭(390 의 「최근 2주」)에 손가락이 못 간다
    (이슈 #20806). `pan-x` 만 주어 두 손가락 확대는 브라우저에 안 넘긴다(그 손짓은 `view.js` 의 글자 크기 몫). 더 밀 수 있는 쪽 끝은 흐려진다."""
    css = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "stage.css"), encoding="utf-8").read()
    rules = {sel.strip(): body for sel, body in re.findall(r"([^{}]*)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S))}
    assert re.findall(r"touch-action:\s*([^;}]+)", rules["body.stage-shell nav.sg-faces"]) == ["pan-x"]
    for side, stops in (("r", "black calc(100% - 28px),transparent"), ("l", "transparent,black 28px"),
                        ("lr", "transparent,black 28px,black calc(100% - 28px),transparent")):
        assert f"mask-image:linear-gradient(to right,{stops})" in rules[f"body.stage-shell nav.sg-faces[data-ov={side}]"], side
    js = str(ui.STAGE_JS)
    assert "facesEl.addEventListener('scroll', facesMark" in js and "new ResizeObserver(facesFit)" in js


def test_stage_css_folds_bottom_row_on_kbd():
    """자판이 뜨면(`body.sg-kbd`) 껍데기 하단 줄(하단 탭과 조수 단추)을 감추고 칸 자리 바닥을 0 으로, 알림 줄은 바닥 16px 로(판 3 정한 것 6).
    셸이 보낸 답을 들고 있으면(`--wd-hold`, 이슈 #20683) 그 줄 높이만큼 위다."""
    css = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "stage.css"), encoding="utf-8").read()
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules = re.findall(r"([^{}]*)\{([^{}]*)\}", css)
    hide = [sel for sel, body in rules if "sg-kbd" in sel and re.search(r"display\s*:\s*none", body)]
    sels = ",".join(hide)
    # 찾기 칸에 커서가 있으면(`findon`, 이슈 #20619) 하단 줄은 「검색」 칸만 남은 띠라 감추지 않고 칸 자리가 그 위까지다
    assert re.search(r"body\.stage-shell\.sg-kbd:not\(\.findon\)\s*>\s*nav:not\(\.sg-faces\)", sels), hide
    assert any(sel.strip() == "body.stage-shell.sg-kbd.findon #sg-slots" and body.strip() == "bottom:calc(45px + var(--wd-hold,0px))" for sel, body in rules), rules
    assert re.search(r"body\.stage-shell\.sg-kbd\s*>\s*a\.secbtn", sels), hide
    assert any("sg-kbd" in sel and "#sg-slots" in sel and body.strip() == "bottom:var(--wd-hold,0px)"
               for sel, body in rules), rules
    # 알림 줄도 하단 줄 없는 자리(바닥 16px + safe-area)로 — 하단 줄 위 자리(56 + 16)에 떠 있지 않게
    assert any("sg-kbd" in sel and "#sg-note" in sel and re.search(r"bottom\s*:\s*calc\(\s*16px\s*\+\s*var\(--sab\)\s*\+\s*var\(--wd-hold,0px\)\s*\)", body)
               for sel, body in rules), rules


def test_stage_css_folds_bottom_row_on_here():
    """여기서 묻기 판이 열리면(`body.sg-here`, 이슈 #20628) 자판과 같은 꼴로 접는다. 표지는 따로다 — 한쪽을 떼어도 다른 쪽이 서 있으면 접힌 채다.
    하단 「검색」이 화면 필터를 잡은 동안(`findon`, 이슈 #20619)은 자판만 하단 줄을 띠로 남기니 그 몫은 견주지 않는다."""
    css = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "stage.css"), encoding="utf-8").read()
    rules = re.findall(r"([^{}]*)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S))

    def of(mark):
        return sorted((x.strip().replace(mark, "@").replace(":not(.findon)", ""), re.sub(r"\s", "", body))
                      for sel, body in rules for x in sel.split(",") if mark in x and mark + ".findon" not in x)
    assert of("sg-here") and of("sg-here") == of("sg-kbd")


def test_stage_css_hides_pane_secbtn():
    """칸 문서의 조수 단추는 DOM 에 두고(`secretary.js` 가 점·수를 칠한다) 폰 판정에서 감춘다. 칸 바닥 여백은 ＋ 자리만큼 —
    하단 탭이 없는 칸에서 72px 를 버리지 않는다(판 3 정한 것 5)."""
    css = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "stage.css"), encoding="utf-8").read()
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    i = css.index("@media (max-width:1179px) and (pointer:coarse){")
    depth, j = 0, css.index("{", i)
    for j in range(j, len(css)):
        depth += {"{": 1, "}": -1}.get(css[j], 0)
        if depth == 0:
            break
    phone = css[i:j + 1]
    assert re.search(r"body\.stage \.secbtn\s*\{\s*display\s*:\s*none\s*\}", phone), phone
    # 칸 안 ＋ 는 iframe 바닥에서 4px, 펼친 판은 그 위(＋ 48 + 8)에서 연다 — 하단 탭 높이는 껍데기 몫이라 칸은 모른다(판 3 정한 것 5)
    assert re.search(r"body\.stage \.fab\s*,\s*body\.stage \.fabtog\s*\{\s*bottom\s*:\s*4px\s*;?\s*\}", phone), phone
    assert re.search(r"body\.stage \.fabacts\s*\{\s*bottom\s*:\s*60px\s*;\s*max-height\s*:\s*calc\(100% - 68px\)\s*;?\s*\}", phone), phone
    pads = re.findall(r"(body\.stage[^{,]*)\{[^}]*padding-bottom\s*:([^;}]*)", css)
    assert pads and all("72px" not in v for _s, v in pads), pads
    assert any(":has(.fab)" in s for s, _v in pads) and any(":has(.fab)" not in s for s, _v in pads), pads
    # 자판이 뜨면(viewport `interactive-widget=resizes-content`) 칸 iframe 이 줄어 바닥 4px 의 ＋ 가 자판 바로 위에 뜬다 — 글 칸에 초점이
    # 있는 동안 ＋ 셋을 감춘다(최종 리뷰 2). 자판을 안 올리는 체크박스·라디오·단추·파일 초점은 뺀다
    hide = [sel for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", phone) if re.search(r"display\s*:\s*none", body)
            and ":focus" in sel and ":has(" in sel]
    assert len(hide) == 1, hide
    sel = re.sub(r"\s+", "", hide[0])
    for bit in ("body.stage:has(", "textarea", "[contenteditable", "input:not(", "[type=checkbox]", "[type=radio]", "[type=button]",
                "[type=submit]", "[type=file]", ":focus)", ".fab", ".fabtog", ".fabacts"):
        assert bit in sel, (bit, sel)


def test_shell_back_link_points_at_the_lower_stage():
    out = stageshell_mod().render_shell("/issues/12/report/3", stamp=("b", "3"))
    back = re.search(r'<a class="sg-back"[^>]*>', out).group(0)
    assert f'href="{ui.addr("/issues/12")}"' in back and " hidden" not in back
    assert json.loads(_attr(out, "data-stage-chain")) == ["/issues", "/issues/12", "/issues/12/report/3"]
    assert 'data-fresh-seq="3"' in out and 'data-fresh-boot="b"' in out
    root = stageshell_mod().render_shell("/issues", stamp=("b", "3"))
    assert " hidden" in re.search(r'<a class="sg-back"[^>]*>', root).group(0)        # 단계 1 은 뒤로가 없다
    assert json.loads(_attr(root, "data-stage-chain")) == ["/issues"]


def test_shell_not_for_iframe_panel_slot_or_isolated():
    with LiveConsole() as c:
        _s, _h, frame = c.request("GET", "/issues?stage=1", {**PHONE, "Sec-Fetch-Dest": "iframe"})
        _s, _h, panel = c.request("GET", "/issues?stage=1&chrome=0", PHONE)
        _s, _h, slot = c.request("GET", "/issues?stage=1&wdslot=1", PHONE)
        _s, _h, stage_slot = c.request("GET", "/issues?stage=1&wdstage=1", PHONE)
        _s, _h, show = c.request("GET", "/show/k/p.html?stage=1", PHONE)
        _s, _h, login = c.request("GET", "/login?stage=1", PHONE)
        _s, _h, confirm = c.request("GET", "/confirm?name=zombie-kill&stage=1", PHONE)
        _s, _h, plain = c.request("GET", "/issues?stage=1", PHONE)
    assert _is_shell(plain)                                                       # 대조군
    for html in (frame, panel, slot, stage_slot, show, login, confirm):
        assert "stage-shell" not in _text(html)
    assert 'class="stage"' in _body_tag(stage_slot)                               # 칸 문서는 칸 문서다


def test_shell_target_drops_stage_keeps_query():
    with LiveConsole() as c:
        _s, _h, html = c.request("GET", "/issues?view=list&stage=1&x=a%20b", PHONE)
        _s, _h, hist = c.request("GET", "/issues?stage=1&stagehist=eager", PHONE)
    assert _attr(html, "data-stage-target") == "/issues?view=list&x=a%20b"
    assert _attr(hist, "data-stage-target") == "/issues"                          # 이력 칸 갈래는 껍데기 주소 몫이다
    assert json.loads(_attr(html, "data-stage-chain")) == ["/issues"]


def test_shell_under_relay_prefix(relay_srv):
    s, h, raw = relay_request(relay_srv, "GET", "/issues/12?stage=1", PHONE)
    html = raw.decode()
    assert s == 200 and _is_shell(html) and h["cache-control"] == "no-store"
    assert (RELAY_PREFIX + ui.STAGE_JS_URL) in html and (RELAY_PREFIX + ui.STAGE_CSS_URL) in html
    assert _attr(html, "data-stage-target") == "/issues/12"                       # 앱 주소 — 접두 없음
    assert json.loads(_attr(html, "data-stage-chain")) == ["/issues", "/issues/12"]
    assert f'href="{RELAY_PREFIX}/issues"' in re.search(r'<a class="sg-back"[^>]*>', html).group(0)
    assert re.search(r'<link rel="manifest" [^>]*crossorigin="use-credentials">', html)


# ── 끄면 지금과 같다(R7 · Review Focus 3) ────────────────────────────────────

_OFF_MARKS = (ui.STAGEBOOT_URL, ui.STAGE_JS_URL, ui.STAGESLOT_JS_URL, ui.STAGESCOPE_JS_URL, "sg-scope", "wdstage", "stage-shell")


def test_off_phone_bytes_carry_no_stage_parts(monkeypatch):
    """끈(`wd_stage=0`) 사내 폰(`Sec-CH-UA-Mobile: ?1`)의 `/issues` 에 부트·칸 장치·껍데기 글자가 없고, 쿠키 없음·`1` 은 같은 바이트에
    부트 한 줄만 더한 것이다 — 같은 트리에서 견준다(#20102). 기본 켬(판 3 머지 B)이라 부트가 없는 쪽은 정확히 `0` 뿐이다."""
    lc, _iid, tok = _plain_console(monkeypatch)
    with lc:
        got = {}
        for path in ("/issues", "/settings"):
            none = _settled_get(lambda: lc.request("GET", path, {**tok, **PHONE}))
            on = _settled_get(lambda: lc.request("GET", path, {**tok, **ON}))
            zero = _settled_get(lambda: lc.request("GET", path, {**tok, **PHONE, "Cookie": "wd_stage=0"}))
            assert none[0] == zero[0] == 200 and none == on, path
            got[path] = zero[1].decode()
            assert none[1].decode() == ui.add_stage_boot(got[path]), path           # 다른 것은 부트 한 줄뿐
    left = [m for m in _OFF_MARKS if m in got["/issues"]]
    assert not left, left
    assert got["/settings"].count('id="sec-stage"') == 1                         # 「폰」 카드는 늘 그린다(계획한 예외)


def test_boot_unless_cookie_zero_or_relay(relay_srv):
    with LiveConsole() as c:
        _s, _h, on = c.request("GET", "/issues", ON)
        _s, _h, none = c.request("GET", "/issues", PHONE)
        _s, _h, zero = c.request("GET", "/issues", {**PHONE, "Cookie": "wd_stage=0"})
        _s, _h, shell = c.request("GET", "/issues?stage=1", ON)
        _s, _h, slot = c.request("GET", "/issues?wdstage=1", ON)
        _s, _h, panel = c.request("GET", "/issues?chrome=0", ON)
        _s, _h, desk_on = c.request("GET", "/issues", {**DOC, "Sec-CH-UA-Mobile": "?0", "Cookie": "wd_stage=1"})
    _s, _h, relay = relay_request(relay_srv, "GET", "/issues", PHONE)
    _s, _h, relay_shell = relay_request(relay_srv, "GET", "/issues?stage=1", PHONE)
    head = on[:on.index("<body")]
    assert head.count(ui.STAGEBOOT_URL) == 1
    assert head.index(ui.STAGEBOOT_URL) < head.index(ui.NAVFOLD_BOOT_URL) < head.index(ui.SHELL_CSS_URL)
    assert none.count(ui.STAGEBOOT_URL) == 1                                      # 기본 켬 — 쿠키 없는 기기도 싣는다
    for html in (zero, shell, slot, panel):
        assert ui.STAGEBOOT_URL not in html
    assert _is_shell(shell)
    # 데스크톱 첫 진입 부트와 함께면 데스크톱 부트 뒤다
    dh = desk_on[:desk_on.index("<body")]
    assert dh.index(ui.DESKBOOT_URL) < dh.index(ui.STAGEBOOT_URL) < dh.index(ui.NAVFOLD_BOOT_URL)
    # 사외 길은 쿠키가 안 닿아 크롬 문서마다 싣는다 — 켬끔은 부트가 쿠키를 읽어 가른다
    assert relay.count(ui.STAGEBOOT_URL.encode()) == 1
    assert ui.STAGEBOOT_URL.encode() not in relay_shell


def test_added_stage_boot_is_byte_identical():
    """끼운 부트와 켜고 그린 부트가 같은 바이트다 — `page` 가 부트 자리를 옮기면 여기서 걸린다. 데스크톱 부트와 둘이어도 같다."""
    plain = ui.page("제목", "본문")
    ui.set_stage_boot(True)
    drawn = ui.page("제목", "본문")
    assert ui.STAGEBOOT_URL in drawn and ui.add_stage_boot(plain) == drawn
    ui.set_desk_boot(True)
    both = ui.page("제목", "본문")
    assert ui.add_stage_boot(ui.add_desk_boot(plain)) == both
    ui.set_desk_boot(False)
    ui.set_stage_slot(True)
    assert ui.STAGEBOOT_URL not in ui.page("제목", "본문")                         # 칸 문서에는 없다
    ui.set_stage_slot(False)
    ui.set_chrome(False)
    assert ui.STAGEBOOT_URL not in ui.page("제목", "본문")                         # 패널에도 없다


def test_prebuilt_page_gets_the_stage_boot(monkeypatch):
    class Store:
        def get(self, key, *a, **kw):
            assert not ui.stage_boot_on() and not ui.desk_boot_on()
            return 200, f'<!doctype html><script src="{ui.NAVFOLD_BOOT_URL}"></script><p>PREBUILT</p>'
    monkeypatch.setattr(console, "_PREBUILD", Store())
    with LiveConsole() as c:
        _s, _h, plain = c.request("GET", "/issues", {**PHONE, "Cookie": "wd_stage=0"})
        _s, _h, boot = c.request("GET", "/issues", PHONE)
    assert "PREBUILT" in plain and "PREBUILT" in boot
    assert boot.count(ui.STAGEBOOT_URL) == 1 and ui.STAGEBOOT_URL not in plain


# ── 갈아타기 부트(node 가짜 창) ──────────────────────────────────────────────

def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — stageboot.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_stageboot_switches_on_phone_unless_cookie_zero():
    """기본 켬(판 3 머지 B) — 폰 판정이면 쿠키 없음도 갈아탄다, 정확히 `0` 만 안 갈아탄다. 쿠키가 없는데 Navigation API 도 없거나 애플 브라우저(아이폰 — iOS 는
    판 밖)면 지금 화면 그대로다 — 껍데기가 칸 안 이동을 못 받아 하단 탭이 두 겹으로 선다(12-17 실측). `1` 로 직접 켠 기기는 켬."""
    cases = {
        "on": dict(phone=True, cookie="a=1; wd_stage=1", framed=False, search="?x=1"),
        "desktop": dict(phone=False, cookie="wd_stage=1", framed=False, search="?x=1"),
        "nocookie": dict(phone=True, cookie="a=1", framed=False, search="?x=1"),
        "nocookie_desktop": dict(phone=False, cookie="a=1", framed=False, search="?x=1"),
        "nocookie_nonav": dict(phone=True, cookie="a=1", framed=False, search="?x=1", nonav=True),
        "nocookie_apple": dict(phone=True, cookie="a=1", framed=False, search="?x=1", vendor="Apple Computer, Inc."),
        "nocookie_google": dict(phone=True, cookie="a=1", framed=False, search="?x=1", vendor="Google Inc."),
        "on_apple": dict(phone=True, cookie="wd_stage=1", framed=False, search="?x=1", vendor="Apple Computer, Inc."),
        "on_nonav": dict(phone=True, cookie="wd_stage=1", framed=False, search="?x=1", nonav=True),
        "off": dict(phone=True, cookie="wd_stage=0", framed=False, search="?x=1"),
        "framed": dict(phone=True, cookie="wd_stage=1", framed=True, search="?x=1"),
        "already": dict(phone=True, cookie="wd_stage=1", framed=False, search="?x=1&stage=1"),
        "desk": dict(phone=True, cookie="wd_stage=1", framed=False, search="?desk=1"),
        "desk_mid": dict(phone=True, cookie="wd_stage=1", framed=False, search="?x=1&desk=1&y=2"),
        "desk_end": dict(phone=True, cookie="wd_stage=1", framed=False, search="?x=1&desk=1"),
        "desk_head": dict(phone=True, cookie="wd_stage=1", framed=False, search="?desk=1&x=1"),
    }
    js = ("var SRC=" + json.dumps(ui.STAGEBOOT_JS) + ";var CASES=" + json.dumps(cases) + ";var out={};\n"
          "Object.keys(CASES).forEach(function(k){var c=CASES[k],calls=[],w=c.nonav?{}:{navigation:{}};w.navigator={vendor:c.vendor||''};w.top=c.framed?{}:w;\n"
          " var loc={pathname:'/issues',search:c.search,hash:'#d2',replace:function(u){calls.push(u);},reload:function(){calls.push('reload');}};\n"
          " var doc={cookie:c.cookie};\n"
          " function mm(q){return {matches:c.phone&&q==='(max-width:1179px) and (pointer:coarse)'};}\n"
          " new Function('window','matchMedia','document','location',SRC)(w,mm,doc,loc);\n"
          " out[k]={calls:calls,cookie:doc.cookie};});\n"
          "console.log(JSON.stringify(out));")
    out = _node(js)
    for k in ("on", "nocookie", "on_nonav", "nocookie_google", "on_apple"):
        assert out[k]["calls"] == ["/issues?x=1&stage=1#d2"], k
    # 데스크톱 셸 표지 `desk=1` 은 뗀다 — 남기면 껍데기도 부트도 없는 맨 화면에 선다(최종 리뷰 Minor). 남의 마디는 글자 그대로
    assert out["desk"]["calls"] == ["/issues?stage=1#d2"]
    assert out["desk_mid"]["calls"] == ["/issues?x=1&y=2&stage=1#d2"]
    assert out["desk_end"]["calls"] == ["/issues?x=1&stage=1#d2"]
    assert out["desk_head"]["calls"] == ["/issues?x=1&stage=1#d2"]
    for k in ("desktop", "nocookie_desktop", "nocookie_nonav", "nocookie_apple", "off", "framed", "already"):
        assert out[k]["calls"] == [], k
    assert all(out[k]["cookie"] == cases[k]["cookie"] for k in cases)            # 부트는 쿠키를 쓰지 않는다


def test_stageboot_with_empty_query():
    js = ("var SRC=" + json.dumps(ui.STAGEBOOT_JS) + ";var calls=[],w={};w.top=w;\n"
          "new Function('window','matchMedia','document','location',SRC)(w,function(){return {matches:true};},{cookie:'wd_stage=1'},"
          "{pathname:'/watchdog/c/a/issues/12',search:'',hash:'',replace:function(u){calls.push(u);}});\n"
          "console.log(JSON.stringify(calls));")
    assert _node(js) == ["/watchdog/c/a/issues/12?stage=1"]


# ── 설정 「폰」 스위치 ───────────────────────────────────────────────────────

def test_settings_card_writes_the_same_cookie():
    import settings_page
    js = settings_page._STAGE_JS
    sets = [ln for ln in js.splitlines() if "document.cookie='wd_stage=" in ln]
    assert sets and all(f"; {settings_page.STAGE_COOKIE_TAIL}'" in ln for ln in sets)
    assert "wdStageShell" in js and ".power(" in js                               # 껍데기 칸 안이면 껍데기에 맡긴다
    assert "location.replace(" in js and "stage=1" in js                          # 켜면 껍데기 주소로 갈아탄다
    assert "document.cookie=" not in ui.STAGEBOOT_JS                              # 부트는 읽기만 한다


def test_on_rule_is_the_same_in_boot_shell_and_card():
    """켬 판정 세 벌(`stageboot.js`·`stage.js` `P.stageOn`·설정 카드)이 같은 답을 낸다 — 갈리면 부트와 껍데기가 서로 떠넘기거나 카드가 거짓말한다."""
    import settings_page
    cases = [["", True], ["", False], ["a=1; wd_stage=1", True], ["wd_stage=1", False], ["wd_stage=0", True], ["wd_stage=0; a=1", False],
             ["wd_stage=yes", True], ["wd_stage=yes", False], ["xwd_stage=0", True],
             ["", True, "Apple Computer, Inc."], ["wd_stage=1", True, "Apple Computer, Inc."], ["", True, "Google Inc."]]
    js = ("var SHELL=" + json.dumps(str(ui.PANE_JS) + ";" + str(ui.STAGEBACK_JS) + ";" + str(ui.STAGE_JS)) + ",BOOT=" + json.dumps(ui.STAGEBOOT_JS)
          + ",CARD=" + json.dumps(settings_page._STAGE_JS) + ",CASES=" + json.dumps(cases) + ";\n"
          "var sw={};new Function('window','document',SHELL)(sw,undefined);\n"
          "console.log(JSON.stringify(CASES.map(function(c){var w=c[1]?{navigation:{}}:{},n=0;w.navigator={vendor:c[2]||''};var b={addEventListener:function(){}};w.top=w;\n"
          " new Function('window','matchMedia','document','location',BOOT)(w,function(){return {matches:true};},{cookie:c[0]},"
          "{pathname:'/issues',search:'',hash:'',replace:function(){n++;}});\n"
          " new Function('window','document',CARD)(w,{cookie:c[0],getElementById:function(){return b;}});\n"
          " return [n===1,sw.wdStageShell.pure.stageOn(c[0],c[1],c[2]),b.checked];})));")
    want = [True, False, True, True, False, False, True, False, True, False, True, True]
    assert _node(js) == [[v, v, v] for v in want]


def test_settings_stage_card_parts():
    import settings_page
    card = settings_page.stage_card()
    assert '<div class="card" id="sec-stage">' in card and ">폰<" in card
    box = re.search(r'<input type="checkbox" id="set-stage"[^>]*>', card).group(0)
    assert "data-fresh-ignore" in box and " checked" in box and "name=" not in box   # 처음은 켜짐(기본 켬) — 스크립트가 쿠키로 고친다
    assert "이 기기에서 폰 단계 이동" in card
    # 보임은 폰 판정뿐 — 설정 화면은 stage.css 를 싣지 않는다
    style = re.search(r"<style>(.*?)</style>", card, re.S).group(1)
    assert "(max-width:1179px) and (pointer:coarse)" in style and "#sec-stage" in style and 'href="#sec-stage"' in style
    html = settings_page.render_page("T")
    assert html.count('id="sec-stage"') == 1 and ui.STAGE_CSS_URL not in html
    form = html[html.index('action="/settings/save"'):]
    assert 'id="set-stage"' not in form[:form.index("</form>")]                  # 저장 폼 밖이다
    assert html.index('id="relay-card"') < html.index('id="sec-stage"') < html.index('id="sec-notify"')


# ── 판단 40 — 폰 머리 `*` 행의 일이 껍데기에 선다(R9) ────────────────────────

def test_star_rows_move_to_the_shell():
    """`PHONE_TOP["*"]` 네 행 — 서브탭 칩·단계 뒤로 단추는 껍데기에서 칸 `data-faces`(면 줄)와 껍데기 머리 `a.sg-back` 이 맡고, 보는 저장소
    이름표·「다른」 칩(이슈 #20179 판 4)은 칸 머리(`.top`)째 감춰져 메뉴 시트 맨 아래 「보는 저장소」 줄(`sheet.js` `.sscope`)이 맡는다."""
    rows = ui.PHONE_TOP["*"]
    # 다섯째 행 다시 붙이기(`button.topdock`, 이슈 #20297)는 따로 창(`chrome=0`) 머리에만 서서 껍데기로 옮길 일이 없다
    assert [r[0] for r in rows] == ["div.chips[data-subnav] > a.chip", "a.stg-back", "button.topscope", "button.topother",
                                    "button.topdock"]
    with LiveConsole() as c:
        _s, _h, plain_root = c.request("GET", "/inbox", PHONE)
        _s, _h, slot_root = c.request("GET", "/inbox?wdstage=1", PHONE)
        _s, _h, plain_deep = c.request("GET", "/merge/40/gate", PHONE)
        _s, _h, slot_deep = c.request("GET", "/merge/40/gate?wdstage=1", PHONE)
        _s, _h, shell = c.request("GET", "/merge/40/gate?stage=1", PHONE)
    # ① 서브탭 칩 → 칸 문서의 면 줄(`data-faces`)
    chips = re.findall(r'<a class="chip[^"]*" href="([^"]+)"', re.search(r'<div class="chips" data-subnav[^>]*>(.*?)</div>',
                                                                         plain_root, re.S).group(1))
    faces = json.loads(_attr(slot_root, "data-faces"))
    assert len(chips) >= 2 and [ui.addr(f[1]) for f in faces] == [htmlmod.unescape(h) for h in chips]
    # ② 단계 뒤로 단추 → 껍데기 머리 `a.sg-back`(칸 문서에는 없다)
    assert 'class="stg-back"' in plain_deep and 'class="stg-back"' not in slot_deep
    back = re.search(r'<header id="sg-head"[^>]*>.*?<a class="sg-back"([^>]*)>', shell, re.S).group(1)
    assert f'href="{ui.addr("/merge")}"' in back
    parent = stages.of("/merge/40/gate", desk.menu_rows()).parent_label
    assert re.search(r'<span class="sg-bl">' + re.escape(ui.esc(parent)) + "</span>", shell)
    # ③ 보는 저장소 이름표·「다른」 칩 → 칸 머리째 감추고(`stage.css`), 메뉴 시트 「보는 저장소」 줄이 칸 드로어 고르개의 이름을 읽어 선다
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
    with open(os.path.join(web, "stage.css"), encoding="utf-8") as f:
        stage_css = f.read()
    assert "body.stage>.top," in stage_css
    assert 'class="topscope"' in slot_root and re.search(r'<button type="button" class="dscope" data-scope-open[^>]*>.*?data-scope-name',
                                                         slot_root, re.S)
    assert f'<script src="{ui.SCOPE_JS_URL}"></script>' in slot_root
    with open(os.path.join(web, "sheet.js"), encoding="utf-8") as f:
        sheet_js = f.read()
    assert "'.dscope [data-scope-name]'" in sheet_js and 'class="sscope" data-scope-open' in sheet_js and "data-scope-otxt" in sheet_js



def test_shell_carries_the_scope_chip():
    """껍데기의 보는 저장소 이름표·「다른」 칩(이슈 #20283) — 칸 머리(`.top`)는 폰에서 감춰지니 껍데기가 `#sg-scope` 로 따로 세운다. 꼴은
    `ui.scope_chip` 과 같은 클래스(`topscope`·`topother`)지만 `data-scope-open` 은 없다(껍데기엔 `scope.js` 가 없다 — 누름은
    `stagescope.js` 가 맨 칸 문서의 고르개로 넘긴다). 감춘 채 서고, 면 줄·머리 밖이다(stage.js 가 면 줄 `a` 를 통째 다시 짓는다)."""
    with LiveConsole() as c:
        _s, _h, l1 = c.request("GET", "/decisions?stage=1", PHONE)
        _s, _h, l2 = c.request("GET", "/issues/12?stage=1", PHONE)
    for html in (l1, l2):
        body = html[html.index("<body"):]
        m = re.search(r'<div id="sg-scope" hidden>(.*?)</div>', body, re.S)
        assert m, "sg-scope"
        box = m.group(1)
        assert re.search(r'<button type="button" class="topscope sg-scope"[^>]*aria-label="보는 저장소: [^"]+"', box)
        assert re.search(r'<span class="tsn" data-scope-name>[^<]+</span>', box)
        assert '<button type="button" class="topother sg-other" aria-haspopup="dialog" hidden></button>' in box
        assert "data-scope-open" not in body and ui.SCOPE_JS_URL not in html
        # 머리 뒤·면 줄 앞, 면 줄과 머리 안이 아니다
        assert body.index("</header>") < body.index('<div id="sg-scope"') < body.index('<nav class="sg-faces"')
        assert f'<script src="{ui.STAGESCOPE_JS_URL}"></script>' in body
        assert body.index('<div id="sg-scope"') < body.index(ui.STAGESCOPE_JS_URL)
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
    with open(os.path.join(web, "stage.css"), encoding="utf-8") as f:
        css = f.read()
    assert "#sg-scope[hidden]{display:none}" in css
    assert "body.stage-shell.sg-sc:not(.sg-h):not(.sg-f){--sg-top:40px}" in css
    assert "body.stage-shell.sg-sc #sg-head{padding-right:var(--sg-scw" in css

# ── 작업 7 고침 1회차 — 메뉴 고침의 fetch 가 실제 문을 지난다 ───────────────────────────────

FETCH = {"Sec-Fetch-Dest": "empty", "Sec-Fetch-Mode": "cors", "Sec-CH-UA-Mobile": "?1"}


def test_menu_fetch_marker_opens_the_gate_only_for_itself():
    """껍데기의 메뉴 고침은 `fetch` 라 `Sec-Fetch-Dest: empty` 다 — 문서 이동만 받는 문(`_gate`)에 막혀 맨 화면을 받았다(리뷰 Important 1).
    질의 `stagemenu=1` 이 `stage=1` 과 함께 오면 그 요청만 `empty` 를 받는다. 표지 없는 fetch·iframe·부트·`stage` 없는 표지는 그대로 막힌다."""
    sm = stageshell_mod()
    w = sm.wants_shell
    assert sm.MENU_PARAM == "stagemenu"
    assert w("GET", "/issues/12", _q("stage=1&stagemenu=1"), FETCH)
    assert w("GET", "/issues/12", _q("stage=1&stagemenu=1"), PHONE)                # 문서 이동이어도 그대로
    assert not w("GET", "/issues/12", _q("stage=1"), FETCH)                        # 표지 없는 fetch 는 막힌다(종전)
    assert not w("GET", "/issues/12", _q("stagemenu=1"), FETCH)                    # 껍데기 표지 없이는 아니다
    assert not w("GET", "/issues/12", _q("stage=1&stagemenu=1"), {**FETCH, "Sec-Fetch-Dest": "iframe"})
    assert not w("GET", "/issues/12", _q("stage=1&stagemenu=1"), {})
    assert not w("POST", "/issues/12", _q("stage=1&stagemenu=1"), FETCH)
    assert not w("GET", "/login", _q("stage=1&stagemenu=1"), FETCH)               # 크롬 화면만(R11) 그대로
    assert not sm.boot_wanted("GET", "/issues", _q("stagemenu=1"), {**FETCH, "Cookie": "wd_stage=1"}, False)
    assert not sm.boot_wanted("GET", "/issues", {}, {**FETCH, "Cookie": "wd_stage=1"}, True)


def test_menu_fetch_gets_the_shell_from_the_real_console():
    """실제 콘솔 — 껍데기 주소에 `stagemenu=1` 을 붙인 fetch(`Sec-Fetch-Dest: empty`)가 껍데기를 받는다(하단 탭·판·지도). 표지는 칸 주소에
    넘기지 않는다. 표지 없는 같은 fetch 는 맨 화면이다."""
    with LiveConsole() as c:
        s, h, menu = c.request("GET", "/issues/12?stage=1&stagemenu=1", FETCH)
        _s, _h, bare = c.request("GET", "/issues/12?stage=1", FETCH)
    assert s == 200 and _is_shell(menu) and h["cache-control"] == "no-store"
    assert _attr(menu, "data-menu-ver") == ui.menu_ver() and _attr(menu, "data-stage-target") == "/issues/12"
    assert "<nav>" in _text(menu)
    assert not _is_shell(bare)
    # 살려 둔 칸의 메뉴 줄 몫(이슈 #20514) — 그 표지의 답에만 지금 드로어가 틀(template)로 실린다. 켜진 줄은 없다(칸마다 제 줄을 켠다)
    body = _text(menu)
    tpl = body[body.index('<template id="sg-menu">'):body.index("</template>")]
    assert '<aside class="drawer">' in tpl and 'class="drfeet"' in tpl and "ditem on" not in tpl and "ritem" not in tpl
    assert 'id="sg-menu"' not in stageshell_mod().render_shell("/issues/12", stamp=("b", 1))
