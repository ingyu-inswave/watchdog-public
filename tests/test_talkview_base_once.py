"""대화 면 링크의 접두는 한 번만(이슈 #20522) — `talkview._a` 는 `ui.addr` 로 접두를 붙이는데 부르는 자리도 `ui.base()` 로
주소를 지어, 사외 길(접두 `/watchdog/c/<이름>`)에서 결정 답 말풍선의 「결정 n.m 답」 링크가 접두 두 번 붙은 주소로 가
「없는 주소다」였다. 리포트·후속·첨부·인계·임시 조수 줄도 같은 함수를 지난다 — `_a` 에는 앱 경로를 넘긴다."""
import config
import talkview

BASE = "/watchdog/c/someone"


def _hrefs(html):
    import re
    return re.findall(r'href="([^"]*)"', html)


def test_decision_answer_link_has_base_once(monkeypatch):
    monkeypatch.setattr(config, "base_path", lambda: BASE)
    html = talkview.dec_mine_html(20515, {"id": 1001128, "issue_id": 20515, "seq": 3, "title": "고를 것",
                                          "answer": "", "answer_opt": None, "options": None, "body": "",
                                          "answered_at": "2026-12-18T13:07:08"},
                                  "글", key="k")
    assert f'href="{BASE}/decisions?f=all&d=1001128"' in html
    assert all(BASE + BASE not in h for h in _hrefs(html))


def test_a_prefixes_app_path_once(monkeypatch):
    monkeypatch.setattr(config, "base_path", lambda: BASE)
    assert talkview._a("/issues/1", "x") == f'<a href="{BASE}/issues/1">x</a>'


def test_no_caller_passes_prefixed_path():
    """`_a` 를 부르는 자리가 접두를 또 싣지 않는다 — 접두 붙은 주소를 든 변수(`base`·`ui.base()`)를 `_a` 인자에 넣지 않는다."""
    import ast
    import pathlib
    tree = ast.parse(pathlib.Path(talkview.__file__).read_text(encoding="utf-8"))
    bad = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_a" and n.args:
            src = ast.unparse(n.args[0])
            if "base" in src:
                bad.append((n.lineno, src))
    assert bad == []


def test_personal_mode_unchanged(monkeypatch):
    monkeypatch.setattr(config, "base_path", lambda: "")
    assert talkview._a("/issues/1", "x", blank=True) == '<a href="/issues/1" target="_blank" rel="noopener">x</a>'


def test_relay_talk_page_links_have_base_once(relay_srv, tmp_path, monkeypatch):
    """사용자가 밟은 길 — 사외 길로 연 대화 면 흐름에서 결정 답 말풍선 링크가 접두 한 번, 조각 어디에도 접두 두 번이 없다."""
    import urllib.parse
    import talk_data as tk
    import tracker
    from helpers import RELAY_PREFIX, relay_request
    from test_dec_mine import _dec, _issue_with_round
    conn = tracker.connect()
    iid, _sid = _issue_with_round(conn, tmp_path, monkeypatch)
    did = _dec(conn, iid, 100, answer="돌이켜 볼 글이다", opt=1, title="깨울까")["id"]
    conn.close()
    frm = urllib.parse.quote(tk.loc(0))
    st, _h, body = relay_request(relay_srv, "GET", f"/issues/{iid}/talk/flow?sid=&from={frm}")
    html = body.decode("utf-8", "replace").replace("&amp;", "&")
    assert st == 200
    got = [h for h in _hrefs(html) if h.endswith(f"/decisions?f=all&d={did}")]
    print(f"\n결정 답 링크(접두 {RELAY_PREFIX}): {got}")       # `-s` 로 돌리면 사람이 링크를 눈으로 본다
    assert got == [f"{RELAY_PREFIX}/decisions?f=all&d={did}"]
    assert RELAY_PREFIX + RELAY_PREFIX not in html
