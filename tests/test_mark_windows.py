"""별도 창 화면 마킹(이슈 #1132) — 리포트 열람·/docs 문서 창의 토글, 단축키 m, 아이콘 ads_click.

지키는 것: 리포트 열람의 CSP 는 응답 nonce 하나만 열고(본문 스크립트는 계속 막힘), 내려받기(`?dl=1`)는
저장본 그대로다. 라우트는 LiveConsole 로 실제로 지나가며 잰다 — 순수 함수만 재면 배선이 죽어도 초록이다."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import docs_page          # noqa: E402
import hotkeys            # noqa: E402
import issue_report       # noqa: E402
import issue_report_view       # noqa: E402
import keys_page          # noqa: E402
import tracker            # noqa: E402
import ui                 # noqa: E402
from helpers import LiveConsole, inline_assets  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORT_BODY = (b"<!doctype html><html><head><title>R</title></head>"
               b"<body><p>BODY</p><script>evil()</script></body></html>")


def _csp_dirs(csp):
    return {d.split()[0]: d.split()[1:] for d in (x.strip() for x in csp.split(";")) if d}


def _save_report():
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "마킹 창", size="M")
        rid = issue_report.save(conn, iid, "1회차", REPORT_BODY)
    finally:
        conn.close()
    return iid, rid


# ── 리포트 열람: nonce CSP ───────────────────────────────────────────────

def test_report_view_headers_open_only_the_nonce():
    hdrs = dict(issue_report_view.report_view_headers("N0nce"))
    assert hdrs["X-Content-Type-Options"] == "nosniff"
    csp = hdrs["Content-Security-Policy"]
    assert csp.startswith(issue_report.REPORT_CSP.replace("img-src data:", "img-src data: blob:"))   # 마킹 목록 그림(이슈 #20442)
    d = _csp_dirs(csp)
    assert d["script-src"] == ["'nonce-N0nce'"]          # unsafe-inline·self 없음
    assert d["connect-src"] == ["'self'"]
    assert d["base-uri"] == ["'none'"]                   # 본문 <base> 가 마킹 주소를 못 돌린다
    # style-src 에 nonce 가 끼면 'unsafe-inline' 이 무시돼 리포트 본문 스타일이 죽는다
    assert d["style-src"] == ["'unsafe-inline'"]
    # 내려받기용 상수는 그대로다
    assert dict(issue_report.REPORT_VIEW_HEADERS)["Content-Security-Policy"] == issue_report.REPORT_CSP


def test_route_view_carries_matching_nonce_and_float_toggle():
    iid, rid = _save_report()
    with LiveConsole() as c:
        st, h, body = c.request("GET", f"/issues/{iid}/report/{rid}")
        st2, h2, body2 = c.request("GET", f"/issues/{iid}/report/{rid}")
    assert st == 200
    nonce = _csp_dirs(h["content-security-policy"])["script-src"][0][len("'nonce-"):-1]
    assert len(nonce) >= 16
    # 우리 스크립트만 nonce 를 들고, 본문 <script> 는 nonce 없이 남는다(그래서 막힌다)
    # (마킹 묶음, 여기서 묻기 — 이슈 #20628 —, 뒤로 단추 스크립트 — 이슈 #20200 — 셋)
    assert body.count(f'nonce="{nonce}"') == 3 and body.count("wd.stage.names") >= 1
    assert f'<script nonce="{nonce}">' in body and "<script>evil()</script>" in body
    assert 'class="topmark markfloat"' in body and ui.MARK_ICON_PATH[:40] in body
    # 바·토글이 본문 앞 — mark.js 가 집는 첫 .topmark 는 이것이다
    assert body.index("data-issue-bar") < body.index("markfloat") < body.index("<p>BODY</p>")
    assert body.index('class="topmark markfloat"') < body.index(f'<script nonce="{nonce}">')
    # 응답마다 새 nonce
    nonce2 = _csp_dirs(h2["content-security-policy"])["script-src"][0]
    assert st2 == 200 and nonce2 != f"'nonce-{nonce}'"


def test_route_download_is_stored_bytes_with_plain_csp():
    iid, rid = _save_report()
    with LiveConsole() as c:
        st, h, body = c.request("GET", f"/issues/{iid}/report/{rid}?dl=1")
    assert st == 200
    assert h["content-security-policy"] == issue_report.REPORT_CSP
    assert body.encode("utf-8") == REPORT_BODY
    assert "markfloat" not in body and "nonce" not in body


def test_with_view_bar_without_nonce_adds_no_toggle():
    iid, rid = _save_report()
    conn = tracker.connect()
    try:
        out = issue_report_view.with_view_bar(conn, iid, rid, REPORT_BODY).decode("utf-8")
        withn = issue_report_view.with_view_bar(conn, iid, rid, REPORT_BODY, "abc").decode("utf-8")
    finally:
        conn.close()
    assert "data-issue-bar" in out and "markfloat" not in out and "<script nonce" not in out
    assert "markfloat" in withn and '<script nonce="abc">' in withn
    assert '<style nonce' not in withn


# ── /docs 문서 창 ────────────────────────────────────────────────────────

def test_the_secret_notice_comes_first_and_brings_its_own_colors():
    """별도 창에는 셸 묶음이 없다(이슈 #20765) — 알림이 마킹보다 먼저 서야 그 `fetch` 를 감싸고, 셸 토큰을 부르는 이름마다 값이 있어야 한다."""
    js = ui.SECRETGATE_FLOAT_JS
    css = json.loads(js[len("window.wdSecretCss="):js.index(";\n")])
    used, light = set(re.findall(r"var\((--[\w-]+)\)", css)), re.search(r"\.sg\{([^}]*)\}", css)[1]
    assert used <= set(re.findall(r"(--[\w-]+):", light)), used
    assert "--surface:#fff" in light and "--surface:#171b21" in re.search(r"\.sg\[data-scheme=dark\]\{([^}]*)\}", css)[1]
    assert ui.SECRETGATE_CSS in css and js.endswith(ui.SECRETGATE_JS)
    assert not re.search(r"</?(script|style)\b|<!--", js)


def test_docs_html_gets_bar_then_float_toggle():
    out = docs_page.adapt_html(b"<html><body><p>D</p></body></html>",
                               docs_page.HTML_TYPE).decode("utf-8")
    assert out.index("<body>") < out.index('class="topmark markfloat"') < out.index("<p>D</p>")
    assert docs_page._bar().decode("utf-8") in out
    assert "<script>" + ui.SECRETGATE_FLOAT_JS + "\n;\n" + ui.MARK_STORE_JS + "\n;\n" + ui.MARK_JS in out          # 문서 CSP 는 inline 허용 — nonce 없음
    # 바 없는(속성 붙은 body) 문서는 종전대로 손대지 않는다
    raw = b'<html><body class="x">D</body></html>'
    assert docs_page.adapt_html(raw, docs_page.HTML_TYPE) == raw


# ── 묶음 자체 ─────────────────────────────────────────────────────────────

def test_mark_float_hotkey_attr_follows_setting():
    ui.set_hotkeys(hotkeys.factory(), True)
    on = ui.mark_float()
    ui.set_hotkeys(hotkeys.factory(), False)
    off = ui.mark_float()
    ui.set_hotkeys(hotkeys.factory(), True)
    btn = lambda h: re.search(r'<button type="button" class="topmark markfloat"[^>]*>', h).group(0)
    assert 'data-mkey="m"' in btn(on) and 'title="화면 마킹 (m)"' in btn(on)
    assert "data-mkey" not in btn(off) and 'title="화면 마킹"' in btn(off)


def test_mark_float_css_uses_only_its_own_vars():
    """호스트 문서(리포트·매뉴얼)는 셸 변수를 모른다 — var() 는 --mk-* 만."""
    used = set(re.findall(r"var\((--[\w-]+)", ui.MARK_FLOAT_CSS))
    assert used and all(v.startswith("--mk-") for v in used), used
    assert ".markui .btn{" in ui.MARK_FLOAT_CSS          # 호스트 .btn 과 안 섞이게 좁혔다
    assert "</" not in ui.MARK_FLOAT_CSS and "</" not in ui.MARK_JS


def test_icon_svg_is_ads_click_glyph():
    assert ui.MARK_ICON_SVG.startswith('<svg class="markico" viewBox="0 -960 960 960"')
    assert re.fullmatch(r"[MLQZ0-9.\- ]+", ui.MARK_ICON_PATH)


# ── 셸 토글·단축키 m ─────────────────────────────────────────────────────

def test_shell_toggle_uses_ads_click_and_shows_m_when_hotkeys_on():
    ui.set_hotkeys(hotkeys.factory(), True)
    html = ui.page("t", "<p>b</p>")
    top = re.search(r'<button type="button" class="topmark tipdown".*?</button>', html, re.S).group(0)
    assert ">ads_click</span>" in top and "sticky_note_2" not in top
    assert "(m)" in top and " hidden" in top            # 크롬 화면은 감춘다 — 머리 단추는 화면 보내기 하나(#20110)
    ui.set_hotkeys(hotkeys.factory(), False)
    top = re.search(r'<button type="button" class="topmark tipdown".*?</button>',
                    ui.page("t", "<p>b</p>"), re.S).group(0)
    ui.set_hotkeys(hotkeys.factory(), True)
    assert "(m)" not in top


def test_ads_click_is_in_icon_subset():
    names = open(os.path.join(ROOT, "assets", "msr-icons.txt"), encoding="utf-8").read().split()
    assert "ads_click" in names and "sticky_note_2" in names


def test_keys_js_m_presses_the_toggle_and_help_lists_it():
    js = ui.KEYS_JS
    assert "case 'm':e.preventDefault();toggleMark();break;" in js
    # `m` 이 제 것인 화면(현황 성능 탭, ui.page `markkey=False` → `data-nokey`)의 토글은 누르지 않는다(#20163)
    assert re.search(r"function toggleMark\(\)\{var t=document\.querySelector\('\.topmark:not\(\[data-nokey\]\)'\);if\(t\)t\.click\(\);\}", js)
    # ? 겹침은 키 표 하나에서 그린다(#2345 판단 18) — m 줄은 마킹 토글이 있는 화면에서만
    import keytable
    # 키 층 줄만 — Git 작업대의 `m`(머지, 이슈 #20292)은 그 화면 줄이다(`by`)
    assert [r.when for r in keytable.ROWS if r.keys == ("m",) and "web/keys.js" in (r.by or ("web/keys.js",))] \
        == [".topmark:not([data-nokey])"]
    assert any(k == keys_page._k("m") for k, _ in keys_page.FIXED)


def test_mark_js_float_hotkey_skips_inputs_and_modifiers():
    js = ui.MARK_JS
    blk = js[js.index("단축키 m(#1132)"):]
    assert "tog.dataset.mkey" in blk and "e.isComposing" in blk and "e.repeat" in blk
    assert "e.ctrlKey||e.metaKey||e.altKey||e.shiftKey" in blk
    assert "INPUT|TEXTAREA|SELECT" in blk and "isContentEditable" in blk
    assert "e.code==='KeyM'" in blk


def test_shell_page_toggle_has_no_mkey():
    """셸 화면 m 은 keys.js 몫 — 셸 토글에 data-mkey 가 붙으면 mark.js 도 받아 한 번 눌러 두 번 토글된다."""
    html = inline_assets(ui.page("t", "<p>b</p>"))
    top = re.search(r'<button type="button" class="topmark tipdown"[^>]*>', html).group(0)
    assert "data-mkey" not in top


def test_float_layers_sit_above_the_sticky_report_bar():
    """리포트 열람 복귀 바는 sticky·높은 z-index 다 — 마킹 띠가 그 밑에 깔리면 「화면 전체」·「끄기」를 못
    누른다(#1132 리뷰 실측: 띠 중앙 elementFromPoint 가 바였다). 숫자로 비교한다."""
    bar_z = int(re.search(r"z-index:(\d+)", issue_report_view._BAR_STYLE).group(1))
    css = ui.MARK_FLOAT_CSS
    z = {c: int(re.search(r"\." + c + r"\{[^}]*?z-index:(\d+)", css).group(1))
         for c in ("markfloat", "markpill", "markhl", "markbar", "markbox")}
    assert all(v > bar_z for v in z.values()), (bar_z, z)
    assert all(v <= 2147483647 for v in z.values()), z
    # 셸과 같은 쌓임 순서 — 토글·알약 < 강조 < 띠 < 메모 상자
    assert max(z["markfloat"], z["markpill"]) < z["markhl"] < z["markbar"] < z["markbox"], z


def test_mark_js_prefers_our_float_toggle():
    """본문이 `<html class="topmark">` 를 달아도 우리 토글을 집는다(#1132 리뷰 Minor 1)."""
    assert "var tog=document.querySelector('.topmark.markfloat')||document.querySelector('.topmark');" in ui.MARK_JS


# ── 담당자에게 가는 갈래(이슈 #20442) ─────────────────────────────────────

def test_float_window_carries_keeper_script_and_blob_images_only():
    """별도 창도 팀원 갈래의 스크립트를 싣는다. 목록의 작은 그림은 `fetch` 로 받아 `blob:` 로 보이므로 리포트 CSP 의 그림 칸에
    `blob:` 만 더한다 — `'self'` 를 열면 리포트 본문이 콘솔 주소의 그림을 불러 쓸 수 있다."""
    float_html = ui.mark_float("N0nce")
    assert '<script nonce="N0nce">' in float_html and ui.MARK_KEEPER_JS in float_html
    assert float_html.index(ui.MARK_JS) < float_html.index(ui.MARK_KEEPER_JS)
    d = _csp_dirs(dict(issue_report_view.report_view_headers("N0nce"))["Content-Security-Policy"])
    assert d["img-src"] == ["data:", "blob:"]
    assert "'self'" not in d["img-src"] and d["script-src"] == ["'nonce-N0nce'"]
    # 문서 창(인라인 허용 CSP)도 같은 길이다
    import console
    docs = _csp_dirs(console.DOCS_CSP)
    assert "blob:" in docs["img-src"]
    assert ui.MARK_KEEPER_JS in docs_page.adapt_html(b"<html><body><p>D</p></body></html>", docs_page.HTML_TYPE).decode("utf-8")
