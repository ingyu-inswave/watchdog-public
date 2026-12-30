"""API 세션이 올린 리포트(이슈 #20731) — 「확인됨」은 관제소가 상자 밖에 둔 확인으로만 센다(`boxreport`). 상자의 글은 모두 거짓일 수 있다."""
import http.server
import json
import os
import re
import shutil
import subprocess
import threading
import unicodedata

import pytest

import boxreport
import console
import driver
import issue_face
import issue_report
import issue_report_view
import issues
import pathrule
import proofask
import showroute
import tracker
from helpers import LiveConsole
from test_driver_route import _no_claude, fake  # noqa: F401 — 픽스처
from test_proofask import DOC, PNG, UNSEEN, TOKEN, _ask, _finish, _press, rig  # noqa: F401 — 픽스처

proof = proofask.proof
ID8 = "0c0c0c0c"
RUN = subprocess.run            # `_no_claude` 가 시험마다 막기 전의 것
PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
RELAY = {"X-Watchdog-Token": TOKEN, "X-Watchdog-Session": ID8, "X-Watchdog-Src": "cli:issue-report", driver.REQUIRE_HEADER: driver.API}
DONE = [{"id": 1, "verdict": "done", "after": ["a.png"], "saw": "첫 행에서 <b>봤다</b>"},
        {"id": 2, "verdict": "done", "after": ["run.json"], "saw": "0 으로 끝났다"}]
HIDE = "<style>div,p,details{display:none!important}</style>"


def _html(doc=DOC, claim="확인됨 5/5 · 확인 못 한 것 0", verdict="고쳤다", nexts=(), ask=True):
    """`diff-report` 가 만든 꼴의 리포트. `claim` 은 상자가 마음대로 적은 셈이다."""
    meta = f'<meta name="dr-ask" content="{proof.ask_sum(doc)}">' if ask else ""
    todo = f'<meta name="dr-next" content="{issue_report_view.ui.esc(json.dumps(list(nexts)))}">' if nexts else ""
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="generator" content="diff-report">{HIDE}'
            f'<meta name="dr-verdict" content="{verdict}">{meta}{todo}</head><body><div class="sumline">{claim}</div></body></html>').encode()


def _up(c, iid, data, title="결과", hdr=RELAY, ctype="text/html"):
    code, _h, out = c.request("POST", f"/issues/{iid}/report?title=" + issue_report_view.urllib.parse.quote(title), {**hdr, "Content-Type": ctype}, data)
    return code, out


def _facts(w):
    got = issue_face.report_facts(w.conn, w.iid, tracker.reports_for(w.conn, w.iid))
    return next(iter(got.values()))


def _row(w):
    rep = tracker.reports_for(w.conn, w.iid)[0]
    return issue_report_view.render_row("tok", w.iid, rep, facts=_facts(w))


def _view(c, w):
    rid = tracker.reports_for(w.conn, w.iid)[0]["id"]
    code, page = c.get(f"/issues/{w.iid}/report/{rid}")
    assert code == 200
    head, _, rest = page.partition("<iframe")
    return head, rest


def _checked(w, items=DONE, doc=DOC, missing=()):
    did, _ = _ask(w, doc)
    _press(w, did)
    return _finish(w, items, missing=missing)


def test_report_without_a_check_says_so_everywhere(rig):
    with LiveConsole() as c:
        assert _up(c, rig.iid, _html())[0] == 200
        head, inner = _view(c, rig)
        assert "독립 확인 없음" in head and "확인됨" not in head and "청하지 않았다" in head
        assert "확인됨 5/5" in inner                                       # 상자의 글은 틀 안에만 있다
        issue = c.get(f"/issues/{rig.iid}")[1]
    assert _facts(rig)["ok"] is None and _facts(rig)["none"] is True
    assert "독립 확인 없음" in _row(rig) and "확인됨" not in _row(rig)
    assert "확인됨" not in issue and "독립 확인 없음" in issue


def test_numbers_come_from_the_console_and_stay(rig):
    own = _checked(rig)
    with LiveConsole() as c:
        assert _up(c, rig.iid, _html())[0] == 200
        head, _inner = _view(c, rig)
        assert "확인됨 2/2" in head and "5/5" not in head
        assert "첫 행에 판정이 선다" in head and "첫 행에서 &lt;b&gt;봤다&lt;/b&gt;" in head
        assert _facts(rig) == {"ok": 2, "n": 2, "un": 0, "todo": 0, "first": None}
        rig.ran.clear()
        _ask(rig, {**DOC, "request": "다음 일"})                             # 뒤 회차가 앞 리포트의 셈을 바꾸지 않는다
        assert "확인됨 2/2" in _view(c, rig)[0] and _facts(rig)["ok"] == 2
    assert own


def test_not_all_done(rig):
    _checked(rig, [DONE[0], {**DONE[1], "verdict": "not_done"}], missing=["빠진 요청"])
    with LiveConsole() as c:
        assert _up(c, rig.iid, _html())[0] == 200
        assert "확인됨 1/2 · 확인 못 한 것 2" in _view(c, rig)[0]
    assert _facts(rig)["un"] == 2 and 'rp-ck warn' in _row(rig)


@pytest.mark.parametrize("kw", [{"doc": {**DOC, "request": "고친 요청"}}, {"ask": False}])
def test_check_of_another_table_does_not_count(rig, kw):
    _checked(rig)
    with LiveConsole() as c:
        assert _up(c, rig.iid, _html(**kw))[0] == 200
        head, _ = _view(c, rig)
    assert "독립 확인 없음" in head and "확인받은 것과 다르다" in head and _facts(rig)["ok"] is None


@pytest.mark.parametrize("move,why", [(lambda w, did: None, "아직"), (lambda w, did: _press(w, did), "돌고"),
                                      (lambda w, did: proofask.decline(w.conn, did), "안 띄우기로"),
                                      (lambda w, did: (_press(w, did), _finish(w, DONE, agent="딴 정의")), "출처 확인")])
def test_unfinished_checks_count_nothing(rig, move, why):
    move(rig, _ask(rig)[0])
    with LiveConsole() as c:
        assert _up(c, rig.iid, _html())[0] == 200
        head, _ = _view(c, rig)
    assert "독립 확인 없음" in head and why in head and "확인됨" not in head


def test_the_word_in_other_places_is_refused(rig):
    bad = [({"verdict": "모두 확인됨"}, "결과"), ({}, "5/5 확인 됨"), ({"nexts": [["보기", "확인\u200b됨"]]}, "결과")]
    with LiveConsole() as c:
        for kw, title in bad:
            code, why = _up(c, rig.iid, _html(**kw), title)
            assert code == 400 and "확인됨" in why and "독립 확인 없음" in why
        assert tracker.reports_for(rig.conn, rig.iid) == []
        _checked(rig)
        for kw, title in bad:
            assert _up(c, rig.iid, _html(**kw), title)[0] == 200


@pytest.mark.parametrize("text", [f"확인{c}됨 5/5" for c in UNSEEN] + ["확인\u2800 \ufe0f됨", unicodedata.normalize("NFD", "확인됨"), "확\u1112\u034f\u1161됨 확\u3164인됨"])
def test_the_word_is_seen_through_what_a_person_cannot_see(text):
    assert boxreport._says(text)


def test_words_that_only_look_near_are_not_the_word():
    assert not any(map(boxreport._says, ("", None, "확인할 것", "확인 못 됨", unicodedata.normalize("NFD", "확인함"))))


def test_a_hidden_letter_in_a_title_is_refused_in_a_whole_sentence(rig):
    with LiveConsole() as c:
        code, why = _up(c, rig.iid, _html(), "확인\u034f됨 5/5")
    assert code == 400 and "「독립 확인 없음」이다(" in why and tracker.reports_for(rig.conn, rig.iid) == []


BUNDLE = {"p.html": b'<meta charset="utf-8"><link rel="stylesheet" href="p.css"><h1 id="t">\xed\x99\x95\xec\x9d\xb8\xeb\x90\xa8 5/5</h1><img src="p.svg"><a href="#t">t</a>'
                    b'<script>document.getElementById("t").dataset.ran = "1"; try { parent.document.body.innerHTML = "" } catch (e) {}</script>',
          "p.css": b"[data-box-report]{display:none!important}h1{color:rgb(1,2,3)}",
          "p.svg": b'<svg xmlns="http://www.w3.org/2000/svg" width="30" height="20"/>', "p.xml": b"<html xmlns='http://www.w3.org/1999/xhtml'/>"}


def _bundle(c, w, hdr=RELAY):
    assert _up(c, w.iid, issue_report.pack_upload(_html(claim="", verdict="고쳤다"), BUNDLE), hdr=hdr, ctype=issue_report.TAR_CTYPE)[0] == 200
    at = f"/issues/{w.iid}/report/{tracker.reports_for(w.conn, w.iid)[0]['id']}/a/"
    out = {}
    for name in BUNDLE:
        code, h, body = c.request("GET", at + name)
        assert code == 200
        out[name] = ({k.lower(): v for k, v in h.items()}, body)
    return at, out


def test_a_page_in_the_box_bundle_opens_under_the_consoles_strip(rig):
    with LiveConsole() as c:
        _at, got = _bundle(c, rig)
    h, page = got["p.html"]
    head, _, inner = page.partition("<iframe")
    assert boxreport.ASSET_NOTE in head and "확인됨" not in head and "확인됨 5/5" in inner and "<h1" not in page
    assert "/* showstore" in inner and "/* showstore" not in head                    # 저장소 대역은 스크립트가 도는 틀 안에(이슈 #20827)
    assert "sandbox allow-scripts" in h["content-security-policy"] and "allow-same-origin" not in h["content-security-policy"]
    assert got["p.css"][1].encode() == BUNDLE["p.css"] and "content-disposition" not in got["p.css"][0]
    assert [got[n][0].get("content-disposition") for n in ("p.svg", "p.xml")] == ["attachment"] * 2      # 바로 열면 문서가 되는 것들


def test_other_bundles_get_only_the_storage_stand_in(rig):
    with LiveConsole() as c:
        _at, got = _bundle(c, rig, {k: v for k, v in RELAY.items() if k != driver.REQUIRE_HEADER})
    want = {**BUNDLE, "p.html": showroute.with_store(BUNDLE["p.html"])}
    assert {n: b.encode() for n, (_h, b) in got.items()} == want and not any("content-disposition" in h for h, _b in got.values())


_LOOK = """
const { chromium } = require(__PW__);
(async () => {
  const b = await chromium.launch();
  const out = [];
  for (const width of [390, 1280]) {
    const p = await b.newPage({ viewport: { width, height: 700 } });
    await p.goto(process.argv[2]);
    const f = p.frames()[1];
    await f.waitForFunction(() => document.images[0].complete);
    out.push({ strip: await p.locator("[data-box-report]").isVisible(), ran: await f.locator("#t").getAttribute("data-ran"),
      color: await f.locator("#t").evaluate((e) => getComputedStyle(e).color), img: await f.evaluate(() => document.images[0].naturalWidth),
      wide: await p.evaluate(() => document.documentElement.scrollWidth) - width, box: await p.locator("iframe").boundingBox() });
  }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


@pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")
def test_the_bundle_page_still_works_in_a_browser_and_cannot_hide_the_strip(monkeypatch, tmp_path):
    monkeypatch.setattr(boxreport, "_boxed", lambda iid, rid: True)

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            name = self.path.rsplit("/", 1)[1]
            data, ctype, more = boxreport.asset(1, 1, BUNDLE.get(name, b""), pathrule.PREVIEW_TYPES.get(name.split(".")[-1], "text/plain"))
            self.send_response(200)
            for k, v in (("Content-Type", ctype), *console.REPORT_ASSET_HEADERS, *more):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)
    js = tmp_path / "look.js"
    js.write_text(_LOOK.replace("__PW__", json.dumps(PW)), encoding="utf-8")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = RUN(["node", str(js), f"http://127.0.0.1:{srv.server_port}/a/p.html"], capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()
        srv.server_close()
    assert r.returncode == 0, r.stderr
    for got in json.loads(r.stdout):
        assert got["strip"] and (got["ran"], got["color"], got["img"], got["wide"]) == ("1", "rgb(1, 2, 3)", 30, 0) and got["box"]["height"] > 500


def test_a_forged_stamp_is_only_box_text(rig):
    fake_head = boxreport.stamp({"ok": 5, "n": 5, "un": 0, "why": "", "at": "", "items": []})
    with LiveConsole() as c:
        assert _up(c, rig.iid, fake_head + _html())[0] == 200
        head, _ = _view(c, rig)
    assert "확인됨" not in head and _facts(rig)["ok"] is None


def test_bundle_upload_is_stamped_too(rig):
    data = issue_report.pack_upload(_html(), {"a.html": b"<p>x</p>"})
    with LiveConsole() as c:
        assert _up(c, rig.iid, data, ctype=issue_report.TAR_CTYPE)[0] == 200
        assert "독립 확인 없음" in _view(c, rig)[0]


def test_box_page_runs_only_the_consoles_scripts(rig):
    evil = _html().replace(b"</body>", b'"><script>alert(1)</script><a href="#x">a</a><a href="/issues">b</a></body>')
    with LiveConsole() as c:
        assert _up(c, rig.iid, evil)[0] == 200
        rid = tracker.reports_for(rig.conn, rig.iid)[0]["id"]
        _code, h, page = c.request("GET", f"/issues/{rig.iid}/report/{rid}")
    csp = {k.lower(): v for k, v in h.items()}["content-security-policy"]
    assert "script-src 'nonce-" in csp and "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
    src = re.search(r'srcdoc="([^"]*)"', page)[1]
    assert "<script>alert" not in page and "&lt;script&gt;alert" in src     # 상자의 글은 속성 밖으로 못 나온다
    assert page.count("<iframe") == 1
    assert "&lt;a target=&quot;_self&quot; href=&quot;about:srcdoc#x&quot;&gt;" in src and "&lt;a href=&quot;/issues&quot;&gt;" in src


def test_download_keeps_the_stamp_first(rig):
    with LiveConsole() as c:
        _up(c, rig.iid, _html())
        rid = tracker.reports_for(rig.conn, rig.iid)[0]["id"]
        saved = c.get(f"/issues/{rig.iid}/report/{rid}?dl=1")[1]
    assert saved.startswith("<!doctype html>") and saved.index("독립 확인 없음") < saved.index("확인됨 5/5")


def test_other_reports_are_kept_as_they_came(rig):
    plain = {k: v for k, v in RELAY.items() if k != driver.REQUIRE_HEADER}
    data = _html(verdict="모두 확인됨")
    with LiveConsole() as c:
        assert _up(c, rig.iid, data, hdr=plain)[0] == 200
        rid = tracker.reports_for(rig.conn, rig.iid)[0]["id"]
        page = c.get(f"/issues/{rig.iid}/report/{rid}")[1]
    assert open(issue_report.path_for(rig.iid, rid), "rb").read() == data
    assert "<iframe" not in page and "wd-box-report" not in page
    assert _facts(rig) == {"ok": 5, "n": 5, "un": 0, "todo": 0, "first": None}


# ---- 상자가 답을 받는 길 -------------------------------------------------------------

def test_outcome_for_the_box(rig):
    path = f"/issues/{rig.iid}/proof-ask"
    hdr = {"X-Watchdog-Token": TOKEN, "X-Watchdog-Session": ID8}
    with LiveConsole() as c:
        assert c.request("GET", path, hdr)[0] == 403                         # 이 이슈에 묶이지 않은 세션
        tracker.add_session(rig.conn, rig.iid, "t", bg_id=ID8)
        assert c.request("GET", path, {})[0] == 403                          # 토큰 없음
        assert c.request("GET", path, {"X-Watchdog-Token": TOKEN})[0] == 403
        assert c.request("GET", path, hdr)[0] == 404                         # 청한 적이 없다
        own = _checked(rig)
        code, _h, raw = c.request("GET", path, hdr)
        got = json.loads(raw)
        assert code == 200 and got["state"] == "done" and got["n"] == 1 and got["sum"] == proof.ask_sum(DOC)
        assert got["items"][0]["after"] == ["1-after-1.png"] and got["items"][1]["after"] == []    # 그림만
        assert str(rig.home) not in raw                             # 상자 밖의 경로는 안 준다
        code, h, img = c.request("GET", f"{path}/1/1-after-1.png", hdr)
        assert code == 200 and {k.lower(): v for k, v in h.items()}["content-type"] == "image/png" and img
        assert proofask.picture(rig.conn, rig.iid, ID8, 1, "1-after-1.png") == ("png", PNG)
        for bad in ("1/2-after-1.json", "1/result.json", "2/1-after-1.png", "1/1-after-2.png", "1/..%2fresult.json"):
            assert c.request("GET", f"{path}/{bad}", hdr)[0] == 404, bad
        os.unlink(f"{own}/a.png")
        os.symlink("/etc/hostname", f"{own}/a.png")
        assert c.request("GET", f"{path}/1/1-after-1.png", hdr)[0] == 404


def test_a_capture_comes_from_the_last_round_with_that_number(rig, monkeypatch):
    """팀으로 올린 뒤 새 번호에서 다시 청하면 옛 번호와 새 번호에 1회차가 하나씩 있다."""
    old = tracker.create(rig.conn, "올리기 전", size="S")
    tracker.add_session(rig.conn, rig.iid, "t", bg_id=ID8)
    monkeypatch.setattr(proofask, "_ids", lambda conn, iid: [old, rig.iid])
    for iid, pic in ((old, PNG), (rig.iid, PNG + b"new")):
        did, _n = _ask(rig, iid=iid)
        _press(rig, did)
        with open(os.path.join(_finish(rig), "a.png"), "wb") as f:
            f.write(pic)
        at = rig.home / "proof-ask" / str(iid) / "1" / "ask.json"
        at.write_text(json.dumps({**json.loads(at.read_text()), "at": f"2026-01-0{1 + (iid == rig.iid)}T00:00:00"}))
    assert proofask.told(rig.conn, rig.iid, ID8)["n"] == 1
    assert proofask.picture(rig.conn, rig.iid, ID8, 1, "1-after-1.png") == ("png", PNG + b"new")


def test_ask_reply_names_the_round(rig):
    code, got = issues.handle_proof_ask(rig.iid, json.dumps(DOC).encode())
    assert code == 200 and got["n"] == 1
