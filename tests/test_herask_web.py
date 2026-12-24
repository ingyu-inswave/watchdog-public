"""「여기서 묻기」의 화면 쪽(이슈 #20628) — 자산이 실리는 화면, 읽는 칸 표지, 설정, 서버 글을 HTML 로 넣지 않는 것.

판의 움직임(굴린 자리, 높이, Esc 층)은 브라우저가 있어야 재므로 `tests/live/herask.mjs` 가 본다."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import codeview  # noqa: E402
import defaults  # noqa: E402
import herask  # noqa: E402
import hotkeys  # noqa: E402
import issue_report  # noqa: E402
import issue_report_view  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402
from test_codeview import changes_wt, repo  # noqa: E402,F401 — 픽스처

pytestmark = pytest.mark.usefixtures("code_server_base")
JS = re.sub(r"/\*.*?\*/", "", ui.HERASK_JS, flags=re.S)


def _page(path, q=None):
    codeview._BRANCH_MAP_CACHE.clear()
    r = codeview.handle(path, q or {})
    assert r.code == 200, (r.code, str(r.body)[-600:])
    return r.body


def _tag(body):
    return re.search(r"<script[^>]*data-here-face[^>]*>", body)


@pytest.mark.parametrize("path,q", [("doc/r.md", None), ("doc/r.md", {"v": ["src"]}), ("src/A.java", None)])
def test_text_files_carry_the_panel(repo, path, q):
    body = _page("/code/edge/main/blob/" + path, q)
    assert 'data-ask="file"' in body and 'data-pact="ask"' in body and 'data-fab-pact="ask"' in body
    tag = _tag(body)[0]
    assert ui.addr(ui.HERASK_JS_URL) in tag and " defer" in tag and 'data-here-face="file"' in tag
    assert ui.addr(ui.HERASK_CSS_URL) in body


def test_binary_and_sub_screens_do_not(repo):
    for path in ("blob/img/x.png", "log/src/A.java", "blame/src/A.java", "diff/src/A.java"):
        body = _page("/code/edge/main/" + path)
        assert "data-ask=" not in body and 'data-pact="ask"' not in body and _tag(body) is None, path


def test_worktree_card_keeps_the_mark_when_it_is_swapped(changes_wt):
    """`web/wt.js` 는 이 카드를 통째로 갈아 끼운다 — 표지가 카드 자신에 있어야 갈아 끼운 뒤에도 묻기 단추가 선다."""
    assert '<div data-ask="file" class="card wtcode wtmd mdread">' in _page("/code/edge/feat/blob/doc/r.md")


def test_settings_reach_the_script(repo):
    assert 'data-here-chip="on" data-here-web="click"' in _tag(_page("/code/edge/main/blob/src/A.java"))[0]
    conn = tracker.connect()
    defaults.put(conn, "here.chip", "off")
    defaults.put(conn, "here.web", "off")
    conn.commit()
    conn.close()
    assert 'data-here-chip="off" data-here-web="off"' in _tag(_page("/code/edge/main/blob/src/A.java"))[0]


def test_the_shell_bundle_does_not_grow():
    assert ui.HERASK_JS not in ui.SHELL_JS_PARTS and ui.HERASK_CSS not in ui.SHELL_CSS


def test_server_text_never_becomes_html():
    """답은 읽던 글을 옮긴 것이라 태그가 들어 있을 수 있다. 글자를 HTML 로 읽는 길이 스크립트에 하나도 없어야 한다."""
    assert not re.findall(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|DOMParser|createContextualFragment|\beval\b|new Function", JS)


def test_stock_questions_and_limits_match_the_server():
    """화면이 미리 그리는 물음 글과 갈림 길이는 서버의 것과 같아야 한다 — 다르면 첫 물음이 제목 아래에 한 번 더 선다."""
    assert f"WORD = '{herask.Q_WORD}'" in JS and f"EASY = '{herask.Q_LONG}'" in JS
    assert int(re.search(r"\bLONG = (\d+)", JS)[1]) == herask.LONG
    # 서버가 시한을 안 알릴 때(옛 서버) 화면이 쓰는 값은 낮은 effort 의 것이다
    assert f"BASE_WAIT = {{ask: {herask.wait_ms('ask', 'low')}, web: {herask.wait_ms('web', 'low')}}}" in JS


def test_web_estimate_is_hidden_for_slow_efforts():
    """「8초쯤」은 평소 시한의 말이다 — 서버가 평소 시한이라고 알린 물음에만 붙인다(알리기 전에도 안 붙인다)."""
    assert "'찾는 중' + (t.slow === false ? ' · 8초쯤 걸린다' : '')" in JS
    assert "lastTurn(s).slow = ms > BASE_WAIT[kind];" in JS


def test_feel_values_have_one_source():
    """손맛 값은 `web/feel.js` 가 정본이다. 그 파일을 안 싣는 문서를 위해 적어 둔 값이 갈라지면 화면마다 손맛이 다르다."""
    here = dict(re.findall(r"(\w+): ([\d.]+)", re.search(r"var K = Object\.assign\(\{(.*?)\}", JS, re.S)[1]))
    feel = dict(re.findall(r"(\w+):([\d.]+)", re.search(r"var K=\{(.*?)\n\s*spring:", ui.FEEL_JS, re.S)[1]))
    assert len(here) == 12 and {k: feel.get(k) for k in here} == here


def test_phone_is_judged_by_the_one_query():
    q = "(max-width:1179px) and (pointer:coarse)"
    assert JS.count("max-width") == 1 and f"'{q}'" in JS and q in ui.SHEET_JS


def test_key_letter_hides_when_shortcuts_are_off():
    """단축키를 끄면 `q` 가 안 먹는다 — 단추의 글쇠 표시도 함께 없다(docs/dev-standards.md 1절)."""
    assert re.search(r"html:not\(\.hkon\) \.askopen kbd[^{]*\{display:none\}", ui.HERASK_CSS)
    assert re.search(r"window\._keyActs[^,\n]*h\('kbd'", JS)


def test_opening_is_told_to_the_shell_for_every_face():
    """하단 줄 비키기는 어댑터 몫이 아니다 — 화면이 `onOpen` 을 제 것으로 바꿔도 껍데기가 안다."""
    ad = JS[JS.index("var DOC = {"):JS.index("function register(")]
    assert "here-on" not in ad and "here-on" in JS and "wdStage.here(" in JS


# ── 결과 리포트 열람(셸 밖 문서) — 마킹과 같은 nonce 길로 싣고, 꾸밈은 섀도 뿌리 안에 가둔다 ─────────────────

REPORT = b"<!doctype html><html><head><title>R</title></head><body><p>BODY</p><script>evil()</script></body></html>"


@pytest.fixture
def report():
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "구동기 고르기", size="M")
        rid = issue_report.save(conn, iid, '1회차 "결과"', REPORT)
    finally:
        conn.close()
    return f"/issues/{iid}/report/{rid}"


def _get(url):
    with LiveConsole() as c:
        return c.request("GET", url)


def _here(body):
    """묻기 한 덩이 — 붙일 자리와 스크립트 하나."""
    return re.search(r'<div id="wd-here-host">.*?</div><script[^>]*>.*?</script>', body, re.S)[0]


def test_리포트에_nonce_로만_실린다(report):
    _st, h, body = _get(report)
    nonce = re.search(r"'nonce-([^']+)'", h["content-security-policy"])[1]
    part = _here(body)
    tag = re.search(r"<script[^>]*>", part)[0]
    assert f'nonce="{nonce}"' in tag and " src=" not in tag and 'data-here-face="report"' in tag
    assert part.count("<script") == 1 and ui.HERASK_JS in part and ui.HERASK_ICONS_JS in part
    assert re.findall(r"<script(?![^>]*nonce=)[^>]*>", body) == ["<script>"] and "<script>evil()</script>" in body
    assert "<style nonce" not in body                   # 끼우면 'unsafe-inline' 이 무시돼 리포트 꾸밈이 죽는다
    # 마킹 뒤, 본문 앞 — 본문이 읽히기 전에 돌아야 본문이 이름으로 가린 것(`<img name=body>`)에 안 걸린다
    assert body.index("markfloat") < body.index('id="wd-here-host"') < body.index("<p>BODY</p>")


def test_토큰을_따로_싣지_않는다(report, monkeypatch):
    """토큰은 마킹 단추의 `data-token` 하나로만 나간다 — 묻기는 그것을 읽는다."""
    tok = "tok-20628-only-here"
    monkeypatch.setattr(ui, "_page_token", lambda: tok)
    iid, rid = map(int, re.findall(r"\d+", report))
    conn = tracker.connect()
    try:
        body = issue_report_view.with_view_bar(conn, iid, rid, REPORT, "N").decode()
    finally:
        conn.close()
    assert body.count(tok) == 1 and tok not in _here(body)
    assert "data-token" not in re.search(r"<script[^>]*data-here-face[^>]*>", body)[0]


def test_내려받는_사본엔_없다(report):
    _st, h, body = _get(report + "?dl=1")
    assert body.encode() == REPORT and h["content-security-policy"] == issue_report.REPORT_CSP


def test_CSP_는_그대로():
    assert dict(issue_report_view.report_view_headers("N"))["Content-Security-Policy"] == (
        "default-src 'none'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; form-action 'none'; "
        "script-src 'nonce-N'; connect-src 'self'; base-uri 'none'")


def test_설정과_글쇠가_리포트에도_닿는다(report):
    conn = tracker.connect()
    defaults.put(conn, "here.chip", "off")
    conn.commit()
    conn.close()
    tag = lambda: re.search(r"<script[^>]*data-here-face[^>]*>", ui.ask_float("N", '「a"b」'))[0]  # noqa: E731
    try:
        ui.set_hotkeys(hotkeys.factory(), True)
        assert 'data-here-chip="off"' in tag() and 'data-here-key="q"' in tag() and "「a&quot;b」" in tag()
        ui.set_hotkeys(hotkeys.factory(), False)
        assert "data-here-key" not in tag()
    finally:
        ui.set_hotkeys(hotkeys.factory(), True)


def test_아이콘_표가_스크립트가_쓰는_이름을_다_든다():
    used = set(re.findall(r"\bicon\('([a-z_]+)'\)", JS))
    have = dict(re.findall(r"(\w+):'([^']*)'", ui.HERASK_ICONS_JS))
    assert len(re.findall(r"\bicon\((?!')", JS)) == 2      # 함수와 어댑터 부름뿐 — 변수로 부르면 이 그물이 이름을 못 본다
    assert used == set(have) and all(re.fullmatch(r"[MLQCHVZ0-9.\- ]+", d) for d in have.values())


def test_섀도_안_토큰은_셸_값이다():
    """값을 손으로 옮기지 않는다 — 셸 토큰을 고치면 리포트의 판도 따라온다. 쓰는 이름이 모두 있어야 한다."""
    css = ui.HERE_SHADOW_CSS
    used = set(re.findall(r"var\((--[\w-]+)\)", css))
    light, dark = re.search(r"\.hr\{([^}]*)\}", css)[1], re.search(r"\.hr\[data-scheme=dark\]\{([^}]*)\}", css)[1]
    have = set(re.findall(r"(--[\w-]+):", light))
    assert used <= have, used - have
    assert "--surface:#fff" in light and "--surface:#171b21" in dark and "--uz:1" in light
    assert ui.HERASK_CSS in css


def test_인라인_덩이가_제_태그를_안_닫는다():
    part = ui.ask_float("N", "글")
    assert part.count("</script") == 1 and part.count("</style") == 1 and "<!--" not in part
