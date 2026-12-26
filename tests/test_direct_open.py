"""이 기기에서 바로 열기와 도메인 화면의 글(이슈 #20149).

지키는 것: 안내 화면 둘과 등록된 서버의 갈림 화면이 원래 주소를 응답 바꾸기 뒤에도 그대로 스크립트에 준다 · 갈림 화면은 도메인으로 온 문서
이동에만 선다(그림·스크립트·직접 주소·표는 전과 같다) · 못 여는 까닭이 있으면 튀지 않는다 · 켬끔은 도메인으로 연 설정에만 있다 · 설정과 안내
화면의 보이는 글에 「사외」가 없다. 튀는 일 자체는 진짜 브라우저로 잰다.
"""
import html
import json
import os
import re
import shutil
import subprocess

import pytest

import console
import relay_client
import relayproto
import settings_page
import teamapi
import tlsserve
import view
from helpers import RELAY_PREFIX, LiveConsole, relay_request

ORIGIN = "https://out.example"
OUT = ORIGIN + RELAY_PREFIX
EDITOR = "https://192.0.2.8:8100"
APP = "http://192.0.2.8:8104"
KEY = "a" * 32
DOC = {"Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate"}
TEAM = "https://h/watchdog"


@pytest.fixture
def reg(https_console_base, monkeypatch):
    """등록부 대역 — `rows` 에 든 대상만 등록된 것이고 `live` 가 빈 값이면 열린다."""
    import showreg
    st = {"rows": {APP: KEY}, "live": ""}
    monkeypatch.setattr(showreg, "check_live", lambda row: st["live"])
    monkeypatch.setattr(showreg, "find_target",
                        lambda conn, t, pc="": {"key": st["rows"][t], "kind": "port", "target": t} if t in st["rows"] else None)
    return st


@pytest.fixture
def srv():
    s = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    try:
        yield s
    finally:
        s.server_close()


def _get(srv, path, headers=DOC):
    code, h, body = relay_request(srv, "GET", path, headers, origin=ORIGIN)
    return code, h, body.decode()


def _attrs(page):
    """바로 열기 스크립트가 읽는 두 주소 (원래, 관제소) — 브라우저처럼 글자 참조를 푼다."""
    m = re.search(r'<script data-direct="([^"]*)"(?: data-show="([^"]*)")?>', page)
    return m and (html.unescape(m[1]), html.unescape(m[2] or ""))


def seen(page):
    """보이는 글 — 스크립트·스타일·주석을 걷은 HTML(속성의 이름과 툴팁은 남는다)."""
    return re.sub(r"<!--.*?-->|<(script|style)\b.*?</\1>", "", page, flags=re.S)


# ── 안내 화면 ───────────────────────────────────────────────────────────────────

def test_guide_gives_the_original_address_before_first_paint(reg, srv):
    code, _h, page = _get(srv, "/offsite/192.0.2.8:8100/p/a?u=http://192.0.2.8:8104/x&b=2")
    assert code == 200 and _attrs(page) == (f"{EDITOR}/p/a?u=http://192.0.2.8:8104/x&b=2", "")
    assert page.index("data-direct=") < page.index('<link rel="stylesheet"')       # 첫 그림 전에 가린다
    assert 'id="direct-open"' in page and "이 기기에서는 다음부터 바로 열기" in page
    reg["rows"].clear()
    code, _h, page = _get(srv, "/offsite/http/192.0.2.8:8104/a?q=1")                # 등록 안 된 서버
    assert code == 200 and _attrs(page) == (f"{APP}/a?q=1", "") and 'id="direct-open"' in page


def test_guide_with_a_reason_stays(reg, srv):
    reg["live"] = "down"
    code, _h, page = _get(srv, "/offsite/http/192.0.2.8:8104/a")
    assert code == 200 and "꺼져 있다" in page and _attrs(page) is None and 'id="direct-open"' in page


def test_address_cannot_leave_the_attribute(reg, srv):
    _c, _h, page = _get(srv, '/offsite/192.0.2.8:8100/p?x="><script>alert(1)</script>')
    assert "<script>alert(1)" not in page and _attrs(page)[0].startswith(EDITOR + "/p?x=")


# ── 등록된 서버의 갈림 화면 ──────────────────────────────────────────────────────────

def test_registered_server_forks_only_for_documents(reg, srv):
    path = "/offsite/http/192.0.2.8:8104/a/b?q=1"
    code, h, page = _get(srv, path)
    assert code == 200 and "location" not in h
    assert _attrs(page) == (f"{APP}/a/b?q=1", f"{RELAY_PREFIX}/show/{KEY}/a/b?q=1")
    assert f'<noscript><meta http-equiv="refresh" content="0;url={RELAY_PREFIX}/show/{KEY}/a/b?q=1"></noscript>' in page
    # 셸 없는 작은 문서 — 보기 설정 머리 인라인(이슈 #20317)은 모든 문서에 같은 한 줄이라 빼고 잰다
    assert len(page.replace(view.boot_script(), "")) < 3000 and "data-token" not in page
    assert _get(srv, path, {"Accept": "text/html,*/*"})[0] == 200                   # 머리를 안 보내는 브라우저의 이동
    for hdrs in ({"Sec-Fetch-Dest": "image"}, {"Sec-Fetch-Dest": "empty", "Accept": "text/html"}, {"Sec-Fetch-Dest": "iframe"}, {}):
        code, h, _p = _get(srv, path, hdrs)
        assert code == 302 and h["location"].endswith(f"{RELAY_PREFIX}/show/{KEY}/a/b?q=1"), hdrs


def test_slot_frames_count_as_documents(reg, srv):
    """칸 iframe(`Sec-Fetch-Dest: iframe`)의 문서 — 데스크톱 칸(`wdslot=1`)과 폰 단계 칸(`wdstage=1`, 이슈 #20200 판 2)은 화면 하나라
    문서 이동처럼 갈림 화면을 받는다. 표지 없는 iframe 은 그대로 302."""
    base = "/offsite/http/192.0.2.8:8104/a/b?q=1"
    for mark in ("wdslot", "wdstage"):
        code, h, page = _get(srv, f"{base}&{mark}=1", {"Sec-Fetch-Dest": "iframe"})
        assert code == 200 and "location" not in h, mark
        assert _attrs(page)[0] == f"{APP}/a/b?q=1", mark
    assert _get(srv, base, {"Sec-Fetch-Dest": "iframe"})[0] == 302


def test_direct_address_keeps_the_redirect(reg):
    with LiveConsole() as lc:
        code, h, _t = lc.request("GET", "/offsite/http/192.0.2.8:8104/a", DOC)
        assert code == 302 and h["location"].endswith(f"/show/{KEY}/a")
        _c, page = lc.get("/offsite/192.0.2.8:8100/p")
        assert _attrs(page) is None and 'id="direct-open"' not in page
        assert 'id="direct-open"' not in lc.get("/settings")[1]


def test_ticket_and_guest_never_see_it(reg, srv):
    for extra in ({relayproto.H_TICKET: KEY}, {relayproto.H_TICKET: KEY, relayproto.H_GUEST: "1"}):
        for path in ("/offsite/http/192.0.2.8:8104/a", "/offsite/192.0.2.8:8100/p"):
            code, _h, page = _get(srv, path, {**DOC, **extra})
            assert "data-direct" not in page and APP not in html.unescape(page), (path, code)


# ── 보이는 글 ─────────────────────────────────────────────────────────────────────

class _Client:
    def __init__(self, state):
        self.state = state

    def status(self):
        return {"state": self.state, "since": 0, "outside_url": f"{TEAM}/c/alice" if self.state == "up" else "", "reason": "",
                "next_try": None, "holder": ""}


@pytest.mark.parametrize("state,on", [("off", False)] + [(s, True) for s in relay_client.STATES if s != "off"])
def test_settings_say_domain(reg, srv, monkeypatch, state, on):
    monkeypatch.setattr(relay_client, "CLIENT", _Client(state))
    monkeypatch.setattr(relay_client, "_read_switch", lambda: (on, "alice" if on else ""))
    monkeypatch.setattr(teamapi, "url", lambda: TEAM)
    with LiveConsole() as lc:
        direct = lc.get("/settings")[1]
    code, _h, domain = _get(srv, "/settings")
    assert code == 200 and settings_page.direct_row() in domain and settings_page.direct_row() not in direct
    for page in (direct, domain):
        card = seen(page)[seen(page).index('id="relay-card"'):]
        card = card[:card.index('id="sec-notify"')]
        assert "도메인으로 열기" in card and "사외" not in card and "사내 화면에서만" not in card


def test_guides_do_not_say_outside(reg, srv):
    for live, rows, path in (("", {}, "/offsite/192.0.2.8:8100/p"), ("", {}, "/offsite/http/192.0.2.8:8104/a"),
                             ("down", {APP: KEY}, "/offsite/http/192.0.2.8:8104/a"), ("", {APP: KEY}, "/offsite/http/192.0.2.8:8104/a")):
        reg.update(live=live, rows=rows)
        code, _h, page = _get(srv, path)
        assert code == 200 and "사외" not in seen(page), path


# ── 진짜 브라우저 ─────────────────────────────────────────────────────────────────

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
_JUMP_MJS = """
import { chromium } from '__PW__/index.mjs';
import fs from 'fs';
const docs = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), O = 'https://out.example';
const b = await chromium.launch(), out = {}; let dead = false;
const html = s => ({ status: 200, contentType: 'text/html; charset=utf-8', body: s });
async function ctx(init) {
  const c = await b.newContext();
  await c.route('**/*', r => {
    const u = new URL(r.request().url());
    if (u.origin !== O) return r.fulfill(dead ? { status: 204 } : html('<h1>원래</h1>'));
    if (docs[u.pathname]) return r.fulfill(html(docs[u.pathname]));
    if (u.pathname === '/top') return r.fulfill(html('<iframe src=/from width=600 height=300></iframe>'));
    return r.fulfill(html(u.pathname === '/from' ? Object.keys(docs).map((d, n) => `<a id=a${n} href="${d}?q=1#part">x</a>`).join('') : '<h1>관제소</h1>'));
  });
  if (init) await c.addInitScript(init);
  return c;
}
async function walk(c, n) {
  const p = await c.newPage(); await p.goto(O + '/from');
  await p.click('#a' + n); await p.waitForTimeout(400);
  const at = p.url(); await p.goBack(); await p.waitForTimeout(400);
  const r = [at, p.url()]; await p.close(); return r;
}
let c = await ctx();
out.off = [await walk(c, 0), await walk(c, 1)];
let p = await c.newPage(); await p.goto(O + Object.keys(docs)[0]); await p.check('#direct-open');
out.stay = p.url(); out.on = [await walk(c, 0), await walk(c, 1)];
out.slot = [];                                                          /* 칸(iframe) 안 — 새 창으로 열고 칸은 남는다. */
for (const n of [0, 1]) {
  const q = await c.newPage(), opened = []; await q.goto(O + '/top');
  c.on('page', w => opened.push(w)); await q.frames()[1].click('#a' + n); await q.waitForTimeout(700);
  out.slot.push([opened.map(w => w.url()), q.frames()[1].url()]);
  for (const w of opened) await w.close(); c.removeAllListeners('page'); await q.close();
}
dead = true; out.dead = [];                                             /* 원래 주소로 못 떠났다 — 가린 화면이 도로 보인다 */
for (const [d, id] of [[0, '#direct-open'], [1, '#offsite-show']]) {
  const q = await c.newPage(); await q.goto(O + Object.keys(docs)[d], { waitUntil: 'commit' }); await q.waitForTimeout(1300);
  out.dead.push(await q.isVisible(id)); await q.close();
}
dead = false;
await p.close(); await c.close();
c = await ctx(() => Object.defineProperty(window, 'localStorage', { get() { throw new Error('막힘'); } }));
out.blocked = [await walk(c, 0), await walk(c, 1)];
p = await c.newPage(); await p.goto(O + Object.keys(docs)[0]); await p.click('#direct-open'); out.ticked = await p.isChecked('#direct-open');
console.log(JSON.stringify(out)); await b.close();
"""


@pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")
def test_jump_in_a_real_browser(reg, srv, tmp_path):
    """켠 기기는 원래 주소로, 끈 기기는 안내 화면이나 관제소 주소로 — 조각이 남고 뒤로 가면 누르기 전 화면이다. 원래 주소로 못
    떠나면 가린 화면이 다 그려진 채 보인다(읽는 중에 떠나면 Chrome 이 나머지를 안 읽어 빈 화면이다). 칸 안이면
    새 창으로 연다. 저장소를 막으면 끔과 같다."""
    guide, fork = "/offsite/192.0.2.8:8100/p", "/offsite/http/192.0.2.8:8104/a"
    docs = {RELAY_PREFIX + p: _get(srv, p + "?q=1")[2] for p in (guide, fork)}
    (tmp_path / "docs.json").write_text(json.dumps(docs), encoding="utf-8")
    js = tmp_path / "jump.mjs"
    js.write_text(_JUMP_MJS.replace("__PW__", PW), encoding="utf-8")
    r = subprocess.run(["node", str(js), str(tmp_path / "docs.json")], capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr[-2000:]
    got, back = json.loads(r.stdout), f"{ORIGIN}/from"
    off = [[f"{OUT}{guide}?q=1#part", back], [f"{OUT}/show/{KEY}/a?q=1#part", back]]
    assert got["off"] == off and got["blocked"] == off and got["ticked"] is False
    assert got["stay"] == OUT + guide                                               # 켜도 이번 화면은 머문다
    assert got["on"] == [[f"{EDITOR}/p?q=1#part", back], [f"{APP}/a?q=1#part", back]]
    assert got["dead"] == [True, True]
    assert got["slot"] == [[[f"{EDITOR}/p?q=1#part"], f"{OUT}{guide}?q=1#part"], [[f"{APP}/a?q=1#part"], f"{OUT}{fork}?q=1#part"]]
