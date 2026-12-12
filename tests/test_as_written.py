"""쓴 대로 보이는 글(이슈 #20149 설계 2.3) — 도메인으로 연 화면에서 코드와 명령에 든 관제소 주소는 바꾸지 않고, 누르는 링크와 보통 글은
바꾼다. 위쪽은 `config.outside_rewrite` 의 구간 규칙, 아래는 코드 화면·diff·검색 줄·게이트 로그·이슈 편집의 실제 출력이다."""
import html as _html
import json
import os
import re
import sys
import time
import urllib.parse

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "diff-report"))

import codeview  # noqa: E402
import config  # noqa: E402
import diff_report  # noqa: E402
import gitlog  # noqa: E402
import livediff  # noqa: E402
import merge_gate_view  # noqa: E402
import searchstream  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LEGACY_TEST_BASE, TEST_CODE_SERVER_BASE, TEST_OPS_BASE as IN  # noqa: E402
from test_base_path import FORM_CT, RELAY_PREFIX, TOKEN, _relay  # noqa: E402
from test_codecache import _commit  # noqa: E402
from test_codeview import repo  # noqa: E402,F401
from test_relay_rewrite import HTML, ORIGIN, OUT, _edit_form_body, bases, relay_req, relay_srv, rw, seeded  # noqa: E402,F401

JS = "application/json; charset=utf-8"
CURL = f"curl -k {IN}/api/x"


# ── 구간 규칙 ─────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("tag", ["code", "pre", "PRE", "textarea"])
def test_text_inside_is_as_written_and_prose_is_not(relay_req, tag):
    s = f'<p>{IN}/a <{tag} class="x">{CURL}</{tag}> {IN}/b</p>'
    assert rw(s) == f'<p>{OUT}/a <{tag} class="x">{CURL}</{tag}> {OUT}/b</p>'


def test_open_tags_inside_are_rewritten(relay_req):
    s = (f'<pre><code>a {IN}/1 <a class="k" href="{IN}/2" title="{IN}/3">{IN}/4</a> {IN}/5</code> {IN}/6</pre> '
         f'<a href="{IN}/7"><code>{IN}/8</code></a>')
    assert rw(s) == (f'<pre><code>a {IN}/1 <a class="k" href="{OUT}/2" title="{OUT}/3">{IN}/4</a> {IN}/5</code> {IN}/6</pre> '
                     f'<a href="{OUT}/7"><code>{IN}/8</code></a>')


def test_all_address_kinds_are_left_in_code(relay_req):
    """관제소 주소, 옛 주소, 사내 전용 origin, 이 머신 포트 — 넷 다 코드 안에서는 그대로다."""
    addrs = f"{IN}/a {LEGACY_TEST_BASE}/b https://192.0.2.8:8100/p http://192.0.2.8:8104/q"
    out = rw(f"<code>{addrs}</code><p>{addrs}</p>")
    assert out.startswith(f"<code>{addrs}</code>") and "192.0.2.8:8097" not in out.split("</code>")[1]
    assert out.count("/offsite/") == 2


@pytest.mark.parametrize("s", [f"<code>{IN}/a", f"<pre><p>{IN}/a</p>", f"</code>{IN}/a</code>", f"<codex>{IN}/a</codex>",
                               f"<preview>{IN}/a</preview>", f"<!--as-written-->{IN}/a", f"&lt;code&gt;{IN}/a&lt;/code&gt;"])
def test_unclosed_or_other_element_is_not_a_region(relay_req, s):
    assert rw(s) == s.replace(IN, OUT)


def test_unclosed_open_does_not_swallow_prose(relay_req):
    """앞에 안 닫힌 여는 태그가 있어도 닫는 태그는 가장 가까운 짝과 맞고, 스크립트 글 속 조각은 화면 글과 짝이 되지 않는다."""
    assert rw(f"<code>x <p>{IN}/a</p> <code>{IN}/b</code> {IN}/c") == f"<code>x <p>{OUT}/a</p> <code>{IN}/b</code> {OUT}/c"
    s = f"<script>h='<pre>'</script><p>{IN}/a</p><script>h='</pre>'</script>"
    assert rw(s) == s.replace(IN, OUT)
    assert rw(f"<pre><code>{IN}/a</pre>{IN}/b</code>") == f"<pre><code>{IN}/a</pre>{OUT}/b</code>"


@pytest.mark.parametrize("dump", [lambda o: json.dumps(o, ensure_ascii=False), json.dumps,
                                  lambda o: json.dumps(o).replace("</", "<\\/"),
                                  lambda o: json.dumps(o).replace("<", "\\u003c"),
                                  lambda o: json.dumps(o).replace("<", "\\u003c").replace(">", "\\u003e")])
def test_html_in_json(relay_req, dump):
    frag = f'<p>글 "{IN}/a"</p>\n<pre class="hl">x "{IN}/b" <a href="{IN}/c">\\{IN}/d</a></pre><a href="{IN}/e">e</a>'
    want = f'<p>글 "{OUT}/a"</p>\n<pre class="hl">x "{IN}/b" <a href="{OUT}/c">\\{IN}/d</a></pre><a href="{OUT}/e">e</a>'
    assert json.loads(rw(dump({"html": frag, "url": f"{IN}/x"}), JS)) == {"html": want, "url": f"{OUT}/x"}


def test_json_region_does_not_cross_strings(relay_req):
    """맨글 값에 태그 조각이 적혀 있어도 다른 값과 짝이 되지 않는다."""
    o = {"a": "<pre>", "b": f"{IN}/x", "c": "</pre>", "d": "끝 \\", "e": f"<code>{IN}/y</code>"}
    assert json.loads(rw(json.dumps(o), JS)) == {**o, "b": f"{OUT}/x"}


def test_copy_attribute_is_as_written(relay_req):
    """「명령 복사」가 읽는 속성은 쓴 대로, 링크 속성은 도메인 — HTML 과 JSON 조각 모두."""
    s = f'<button data-copy="{_html.escape(chr(34) + CURL)}" data-href="{IN}/a" title="{IN}/b">복사</button>{IN}/c'
    want = f'<button data-copy="{_html.escape(chr(34) + CURL)}" data-href="{OUT}/a" title="{OUT}/b">복사</button>{OUT}/c'
    assert rw(s) == want and json.loads(rw(json.dumps({"h": s}), JS)) == {"h": want}
    assert rw(f'<code><button data-copy="{CURL}">x</button></code>') == f'<code><button data-copy="{CURL}">x</button></code>'


def test_script_and_style_files_have_no_regions(relay_req):
    s = f"var h='<code>{IN}/a</code>';"
    assert rw(s, "application/javascript") == s.replace(IN, OUT)
    assert config.outside_rewrite_url(f"{IN}/issues?q=<code>{IN}</code>") == f"{OUT}/issues?q=<code>{OUT}</code>"


def test_originals_are_as_written(relay_req):
    """원문 형식과 내려받기(`Content-Disposition: attachment`)는 바이트 그대로 — 같은 객체를 돌려준다."""
    raw = f"<a href='{IN}/a'>{IN}</a>".encode()
    for ct in ("text/plain; charset=utf-8", "TEXT/PLAIN", "text/csv", "text/markdown; charset=utf-8"):
        assert config.outside_rewrite(raw, ct) is raw, ct
    assert config.outside_rewrite(raw, HTML, (("Content-Disposition", "attachment; filename=r.html"),)) is raw
    assert config.outside_rewrite(raw, HTML, (("content-disposition", "inline"),)) == raw.replace(IN.encode(), OUT.encode())


def test_large_body_is_linear(relay_req):
    """짝 없는 태그와 주소가 가득한 본문도 크기에 비례한다 — 네 배 본문이 열 배를 넘지 않는다."""
    def took(n):
        data = (f"<pre>{IN}/x</code>" * n).encode()
        best = 9e9
        for _ in range(3):
            t = time.perf_counter()
            config.outside_rewrite(data, HTML)
            best = min(best, time.perf_counter() - t)
        return best
    assert took(20000) < 10 * took(5000) + 0.05


def test_json_as_written_decodes_to_the_same(relay_req):
    o = {"t": f'{CURL} "\\ 한글'}
    text = config.json_as_written(json.dumps(o))
    assert json.loads(text) == o and json.loads(rw(text, JS)) == o


# ── 표지를 내는 화면 ───────────────────────────────────────────────────────────────────────────────

FORGED = "<!--/as-written--></code></pre>"
SRC = f"def zqx():\n    # {FORGED} {IN}/issues/1\n    run('{CURL}')\n"


def _frag(r):
    body = r.body if isinstance(r.body, str) else r.body.decode()
    assert r.code == 200, body[:300]
    return body


@pytest.fixture
def src_repo(repo, bases):
    path, _shas = repo
    a = _commit(path, "src", **{"src/cmd.py": SRC})
    b = _commit(path, "src2", **{"src/cmd.py": SRC.replace("/api/x", "/api/y")})
    return path, a, b


@pytest.mark.parametrize("action,q", [
    ("blob/src/cmd.py", {}), ("blob/src/cmd.py", {"q": ["curl"]}), ("blob/src/cmd.py", {"f": ["curl"]}), ("blame/src/cmd.py", {}),
    ("peek/src/cmd.py", {"l": ["3"]}), ("diff/src/cmd.py", {}), ("diff/src/cmd.py", {"side": ["1"]}),
    ("diff/src/cmd.py", {"frag": ["1"]}),
    ("hits", {"q": ["api"]}), ("hits", {"q": ["as-written"]})])
def test_code_screens_show_source_as_written(src_repo, action, q):
    """소스 줄·blame·펼치기·diff·검색 줄 — 소스에 표지와 닫는 태그 글자가 있어도 끝까지 쓴 대로다."""
    page = _frag(codeview.handle(f"/code/edge/main/{action}", q))
    text = _html.unescape(re.sub(r"<[^>]*>", "", page))
    assert IN in text
    config.set_request_base(RELAY_PREFIX, ORIGIN)
    try:
        sent = rw(f"{page}<p>{IN}/z</p>")
    finally:
        config.set_request_base(None)
    cs = TEST_CODE_SERVER_BASE
    off = f"{OUT}/offsite/{cs.split('://')[1]}"
    # 소스 밖의 주소는 머리의 「편집」 링크(code-server)뿐이고 그것은 지금처럼 바뀐다. 구간은 화면 끝까지 새지 않는다
    assert sent.count(f'href="{off}') == page.count(f'href="{cs}')
    assert sent.replace(off, cs) == f"{page}<p>{OUT}/z</p>"


def test_trace_rows_as_written(src_repo, monkeypatch):
    """추적 목록의 줄 글 — 찾은 줄에 주소가 들어 있어도 쓴 대로."""
    path, _a, _b = src_repo
    _commit(path, "ref", **{"src/use.py": f"zqx()  # {IN}/t\n"})
    page = _frag(codeview.handle("/code/edge/main/trace/src/cmd.py", {"op": ["ref"], "w": ["zqx"], "l": ["1"]}))
    assert f"{IN}/t" in page
    config.set_request_base(RELAY_PREFIX, ORIGIN)
    try:
        assert rw(page) == page
    finally:
        config.set_request_base(None)


def test_marker_is_emitted_for_direct_requests_too(src_repo):
    """그린 조각은 캐시돼 두 길이 나눠 쓴다 — 직접 주소로 그린 것에도 표지가 있다."""
    assert not config.request_is_relay()
    page = _frag(codeview.handle("/code/edge/main/blob/src/cmd.py", {}))
    assert page.count(config.AS_WRITTEN[0]) == page.count(config.AS_WRITTEN[1]) == 1
    assert _html.escape(FORGED) in page


def test_other_diff_views_are_marked(relay_req):
    body = gitlog.dr.render_diff(f"@@ -1 +1 @@\n-x\n+{CURL} {FORGED} {IN}/q\n", 50)[0]
    assert IN in body
    card = gitlog.render_diff_cards([("a.sh", body, False, 2, 1)])
    assert rw(card) == card
    assert diff_report.AS_WRITTEN == config.AS_WRITTEN


def test_live_diff_is_marked(relay_req, monkeypatch):
    monkeypatch.setattr(livediff, "_diff_text", lambda *a: f"@@ -1 +1 @@\n-x\n+{CURL}\n")
    for page in (livediff._diff_body(None, None, None)[0], livediff._diff_card(None, None, None)):
        assert IN in page and rw(page) == page


def test_search_stream_code_rows_as_written(relay_req):
    """소스 줄 발췌는 쓴 대로, 그 밖 갈래의 글은 지금처럼 바뀐다."""
    def sent(name):
        row = searchstream.row(kind=name, key="k", title="t", loc=CURL, href="/code/x")
        return json.loads(rw(searchstream._line(name, 1, None, None, [row]).decode(), searchstream.CTYPE))["items"][0]["loc"]
    assert sent("code") == sent("branch") == CURL
    assert sent("text") == CURL.replace(IN, OUT)


def test_gate_log_poll_lines_as_written(relay_req, monkeypatch):
    monkeypatch.setattr(merge_gate_view, "poll", lambda *a, **k: {
        "band_html": f'<a href="{IN}/merge">x</a>', "parts": [{"key": "a", "text": f"$ {CURL}\n"}], "end": 3, "_view": 1})
    code, text = merge_gate_view.poll_json(None, 1, {})
    assert code == 200 and json.loads(rw(text, JS)) == {
        "band_html": f'<a href="{OUT}/merge">x</a>', "parts": [{"key": "a", "text": f"$ {CURL}\n"}], "end": 3}


def test_background_task_command_and_output_as_written(relay_req, monkeypatch):
    """백그라운드 작업 상세(이슈 #20124)의 명령과 출력은 쓴 대로, 에이전트 글은 지금처럼 바뀐다."""
    import talkview
    d = {"v": "1", "cmd": CURL, "out": {"text": f"$ {CURL}\n"}, "agent": f"보라 {IN}/issues/1"}
    monkeypatch.setattr(talkview, "_tool_thread", lambda *a, **k: {"bg": "b", "path": "p"})
    monkeypatch.setattr(talkview.sessionchat, "_reg_of", lambda *a: {"started_at": 0})
    monkeypatch.setattr(talkview.bgtasks, "find", lambda *a: {"id": "t"})
    monkeypatch.setattr(talkview.bgtasks, "detail", lambda t: d)

    def ask(v):
        return talkview.render_task(None, 1, sid="s", tid="t", v=v, agents=[], registry={})
    code, text = ask("")
    assert code == 200 and json.loads(text) == d
    assert json.loads(rw(text, JS)) == {**d, "agent": f"보라 {OUT}/issues/1"}
    assert ask("1") == (304, "")


def test_ui_as_written_wraps():
    assert ui.as_written("x") == "<!--as-written-->x<!--/as-written-->"


# ── 이슈 본문: 보기와 편집 ─────────────────────────────────────────────────────────────────────────

def test_issue_body_shows_code_as_written_and_edit_keeps_bytes(seeded, relay_srv):
    """글 속 링크는 도메인, 인라인 코드와 울타리는 쓴 대로. 편집 칸 값을 그대로 저장하면 본문이 바이트까지 같다(옛 주소·포트 포함)."""
    _lc, iid, cookie, _nid, _rid = seeded
    original = (f"링크 {IN}/issues/{iid} 인라인 `curl -k {IN}/inline`\n\n```\ncurl -k {IN}/fence\n"
                f"curl {LEGACY_TEST_BASE}/old http://192.0.2.8:8104/app\n```\n")
    conn = tracker.connect()
    try:
        tracker.update(conn, iid, body=original)
    finally:
        conn.close()
    status, _h, body = _relay(relay_srv, "GET", f"/issues/{iid}", cookie, origin=ORIGIN)
    page = body.decode()
    assert status == 200 and f'href="{OUT}/issues/{iid}"' in page
    plain = _html.unescape(re.sub(r"<[^>]*>", "", re.sub(r"<textarea.*?</textarea>", "", page, flags=re.S)))
    for cmd in (f"curl -k {IN}/inline", f"curl -k {IN}/fence", f"curl {LEGACY_TEST_BASE}/old http://192.0.2.8:8104/app"):
        assert cmd in plain, cmd
    assert f"링크 {OUT}/issues/{iid}" in plain
    shown = _edit_form_body(page)
    form = urllib.parse.urlencode({"token": TOKEN, "title": "접두 이슈", "body": shown, "state": "doing",
                                   "back": f"/issues/{iid}"}).encode()
    status, _h, _b = _relay(relay_srv, "POST", f"/issues/{iid}", {**cookie, "Content-Type": FORM_CT}, form, origin=ORIGIN)
    assert status in (200, 302, 303), status
    conn = tracker.connect()
    try:
        assert tracker.get(conn, iid)["body"] == original
    finally:
        conn.close()
