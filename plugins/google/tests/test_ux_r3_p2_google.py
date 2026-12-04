"""UX 감사 3회차(이슈 #760) — P2 묶음 중 브리핑 저장 리포트(G6-1·G6-2) 그물. 판 G 가
`tests/test_ux_r3_p2.py` 에서 옮겼다 — 브리핑 생성기와 `/briefing/<날짜>/<슬롯>` 이 google 플러그인이다."""
import os
import re
import urllib.request

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import briefing  # noqa: E402
import briefing_paths  # noqa: E402
import issue_report  # noqa: E402
import issue_report_view  # noqa: E402
from helpers import LiveConsole  # noqa: E402

_OLD = (b'<!doctype html><meta charset="utf-8">\n<title>t</title>\n'
        b'<style>body{margin:0}</style>\n<h1>stored-marker</h1>\n<p>x</p>\n')
_VP = b'name="viewport"'


def _block(css, head):
    """`head{` 로 시작하는 블록 본문 — 중괄호 깊이로 끝을 찾는다."""
    i = css.index(head)
    j = css.index("{", i) + 1
    depth, k = 1, j
    while depth:
        depth += {"{": 1, "}": -1}.get(css[k], 0)
        k += 1
    return css[j:k - 1]


def test_g6_1_briefing_template_carries_the_injected_phone_rule():
    """옛 저장본에 끼우는 폰 규칙(`issue_report_view.inject_viewport`)은 새 템플릿이 가진 규칙과 같은 것이다 —
    한쪽만 바꾸면 옛 파일과 새 파일이 갈린다. 남은 생성기는 브리핑이다(야간·낡음 생성기는 143 으로 옮겨
    #742 에서 걷었다)."""
    body = issue_report_view.inject_viewport(_OLD)
    style = re.search(rb"<style>(@media \(max-width:40rem\)\{.*?\})</style>", body)
    assert style and b"overflow-wrap:anywhere" in style.group(1)
    assert b"overflow-wrap:anywhere" in _block(
        briefing._REPORT_CSS, "@media (max-width:40rem)").encode()


def _fetch(c, path):
    r = urllib.request.urlopen(c.base + path, timeout=10)
    try:
        return r.status, dict(r.headers), r.read()
    finally:
        r.close()


def _assert_injected(body, hrefs):
    assert body.count(_VP) == 1
    bar = re.search(rb'<div [^>]*data-stored-bar[^>]*>.*?</div>', body, re.S)
    assert bar, body[:400]
    for h in hrefs:
        assert b'href="%s"' % h.encode() in bar.group(0), h
    # 머리 요소 뒤 · 본문 앞 — doctype 앞이면 quirks 모드로 떨어진다.
    assert body.index(b"<!doctype") < body.index(_VP) < body.index(b"data-stored-bar") \
        < body.index(b"<h1>stored-marker")
    assert b"<script" not in bar.group(0)


def test_g6_1_g6_2_briefing_route_keeps_existing_viewport_single():
    day = "2026-09-14"
    os.makedirs(briefing_paths.slot_dir(day, "open"), exist_ok=True)
    new = _OLD.replace(b"\n<title>",
                       b'\n<meta name="viewport" content="width=device-width,'
                       b'initial-scale=1">\n<title>')
    with open(briefing_paths.report_path(day, "open"), "wb") as f:
        f.write(new)
    with LiveConsole() as c:
        st, hdrs, body = _fetch(c, f"/briefing/{day}/open")
    assert st == 200
    assert hdrs.get("Content-Security-Policy") == issue_report.REPORT_CSP
    _assert_injected(body, ["/briefing", "/batch", "/"])
