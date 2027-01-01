"""터미널과 원격 데스크톱을 여는 자리(이슈 #20898 작업 7) — 현황 PC 탭, 검색 창, `web/termopen.js`.

꺼져 있으면 두 화면의 바이트가 전과 같다(현황에 켜는 링크 한 줄만 는다). 켜면 어디에 무엇이 서는지와, 진짜 브라우저에서 `t`·누름·검색의 첫 줄을 잰다.
폰에서 화면 전체로 여는 것과 뒤로 한 번은 칸(iframe) 안에서 누른다. 브라우저 시험의 쪽은 진짜 콘솔이 낸 HTML 과 자산을 그대로 받아 길만 대신 내준다."""
import contextlib
import json
import re
import subprocess
import time

import pytest

import config
import defaults
import palette
import pc_view
import pcs
import termdoor
import termhosts
import termkeys
import termopen
import tracker
import ui
from helpers import relay_request
from test_decpanel_js import PW, needs_browser
from test_pcs_judge import NOW, ROW, _st
from test_search_js import _node
from test_termkeys import GUEST, _db, clock, door, gate, stand, term  # noqa: F401 — 켜진 콘솔과 등록한 브라우저

OFF_LINE = re.compile(r'<p class="foot">터미널과 원격 데스크톱으로 붙는 기능은 꺼져 있다 — <a href="[^"]*/settings#sec-term">설정에서 켠다</a>\.</p>')
BOARD = [{"name": "lap", "ssh": "me@lap.invalid", "sample": {"host": "box-tower"}}, {"name": "tower", "ssh": "local", "sample": {"host": "box-hp"}}]


def _board():
    """판정까지 든 판 — 카드가 그려지는 꼴."""
    listed = [{**ROW, "name": "lap", "ssh": "me@lap.invalid"}, {**ROW, "name": "tower", "ssh": "local", "rank": 2}]
    got = pcs.board(listed, {"lap": _st(host="box-tower"), "tower": _st(host="box-hp")}, NOW)
    for p, host in zip(got, ("box-tower", "box-hp")):
        p["sample"]["host"] = host
    return got


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(termkeys.ENV, "1")
    monkeypatch.setattr(termdoor, "shells", lambda: [{"pc": "lap", "since": time.mktime((2026, 12, 11, 9, 5, 0, 0, 0, -1))}])
    monkeypatch.setattr(pcs, "current_board", lambda now=None: BOARD)
    with contextlib.closing(tracker.connect()) as c:
        defaults.put(c, "term.on", "1")
        termhosts.save(c, {"name": "srv", "kind": "linux", "host": "srv.invalid", "user": "me"}, NOW)
        termhosts.save(c, {"name": "win11", "kind": "windows", "host": "win11.invalid"}, NOW)
        yield c


def _facts(c, **kw):
    return termopen.facts(c, kw.pop("board", BOARD), NOW)


def _page(board, **kw):
    return pc_view.render_page(board, bad=None, warn="", now=NOW, token="T", **kw)


def _card(h, name):
    return re.search(r'<section class="card pc-card[^"]*" data-pc-name="%s".*?</section>' % name, h, re.S).group(0)


# ── 꺼져 있을 때 ──

def test_off_adds_one_line_and_nothing_else():
    h = _page(_board(), term=None)
    assert len(OFF_LINE.findall(h)) == 1
    assert OFF_LINE.sub("", h) == _page(_board(), term=False)          # 손님과 보는 사람에게는 그 줄도 없다
    assert not re.search(r"data-term|data-t[ >]|class=\"(?:att|need|tbtn)|터미널 고르기", h)
    assert ui.TERMOPEN_CSS not in h


def test_off_has_no_places():
    with contextlib.closing(tracker.connect()) as c:
        got = palette.items(c)
        assert set(got) == {"screens", "issues", "jump"}
        assert termopen.facts(c, BOARD, NOW) is None


def test_off_hides_what_was_opened_before(on):
    """끈 뒤에는 「최근 연 것」과 자주 고른 것에도 안 선다 — 누르면 404 다."""
    import searchrecent
    for n in range(3):
        searchrecent.record_open(None, {"key": "pc:lap", "kind": "pc", "title": "lap 터미널 열기", "href": "/term?pc=lap"}, "lap", 0, sid=f"s{n}")
    had = palette.layer0(on, None)
    assert [r["key"] for r in had["recent"]] == ["pc:lap"] and {p["key"] for p in had["picks"]} == {"pc:lap"}
    defaults.put(on, "term.on", "0")
    got = palette.layer0(on, None)
    assert got["recent"] == [] and got["picks"] == [] and "places" not in got


def test_removed_pc_leaves_the_recent_list(on):
    import searchrecent
    searchrecent.record_open(None, {"key": "pc:srv", "kind": "pc", "title": "srv 터미널 열기", "href": "/term?pc=srv"}, "")
    termhosts.delete(on, "srv")
    assert palette.layer0(on, None)["recent"] == []


# ── 재료 ──

def test_places_shape(on):
    got = {p["name"]: p for p in palette.items(on)["places"]}
    assert list(got) == ["lap", "tower", "srv", "win11"]
    assert got["lap"] == {"name": "lap", "kind": "pc", "label": "호스트 box-tower · tower 아님", "state": got["lap"]["state"], "lock": True}
    assert got["lap"]["state"].endswith("09:05 에 연 셸이 돈다") and got["tower"]["state"] == ""
    assert got["srv"]["kind"] == "linux" and got["srv"]["label"] == "me@srv.invalid"
    assert got["win11"]["lock"] is False and got["win11"]["rdp"] == {
        "remmina": "rdp://win11.invalid:3389", "ms": "rdp://full%20address=s%3Awin11.invalid%3A3389", "addr": "win11.invalid:3389"}


def test_lock_follows_the_way(on, monkeypatch):
    """허락은 길마다다. 그 길로 허락한 기기가 있으면 이 브라우저가 그 기기인지는 브라우저만 안다(None)."""
    def lock():
        return {p["name"]: p["lock"] for p in termopen.facts(on, BOARD, NOW)["rows"]}["lap"]
    monkeypatch.setattr(termkeys, "devices", lambda: [{"id": "a", "label": "x", "way": "direct", "created": ""}])
    assert lock() is None
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    assert lock() is True
    defaults.put(on, "term.domain", "0")          # 도메인에서는 안 연다 — 허락의 문제가 아니다
    assert lock() is False


def test_a_dead_list_does_not_break_the_screen(on, monkeypatch):
    def boom():
        raise OSError("소켓")
    monkeypatch.setattr(termdoor, "shells", boom)
    assert [p["state"] for p in termopen.facts(on, BOARD, NOW)["rows"]] == ["", "", "", ""]


DEVICE = [{"id": "a", "label": "x", "way": "direct", "created": ""}]


def _dead(*a, **k):
    raise ValueError("비밀 글")


def test_dead_device_file_is_unknown_not_locked(on, monkeypatch, capsys):
    """기기 파일을 못 읽으면 허락 전이라고 말하지 않는다(None). 까닭은 한 번만, 글 없이 적는다."""
    monkeypatch.setattr(termkeys, "devices", _dead)
    for _ in range(2):
        got = termopen.facts(on, BOARD, NOW)
        assert got["lock"] is None and [r["lock"] for r in got["rows"]] == [None, None, None, False]
    err = capsys.readouterr().err
    assert err.count("termopen: ") == 1 and "비밀" not in err


@pytest.mark.parametrize("mod, name", [(pcs, "current_board"), (termhosts, "places"), (termkeys, "devices")])
def test_dead_terminal_part_leaves_the_rest(term, monkeypatch, capsys, mod, name):  # noqa: F811
    """터미널 몫이 깨져도 검색과 PC 탭은 선다. 꺼졌다고도 하지 않는다."""
    board = _board()
    monkeypatch.setattr(pcs, "current_board", lambda now=None: board)
    monkeypatch.setattr(mod, name, _dead)
    got = {p: term.door.ask("GET", p, {"Cookie": term.cookie}) for p in ("/infra/pc", "/palette/items", "/search/layer0", "/search/pcs") * 2}
    assert {p: g.code for p, g in got.items()} == dict.fromkeys(got, 200)
    l0, small = json.loads(got["/search/layer0"].text), json.loads(got["/search/pcs"].text)
    assert l0["screens"] and "recent" in l0 and "꺼져 있다 — " not in got["/infra/pc"].text
    assert bool(l0.get("places_unknown")) is bool(small.get("places_unknown")) is (name != "devices") and "places" in l0
    if name == "places":
        assert 'data-pc-name="lap"' in got["/infra/pc"].text and "터미널을 여는 자리를 못 읽었다" in got["/infra/pc"].text
    assert capsys.readouterr().err.count("termopen: ") <= 1


def test_small_reply_has_places_and_recent_only(on):
    import searchrecent
    searchrecent.record_open(None, {"key": "pc:lap", "kind": "pc", "title": "lap 터미널 열기", "href": "/term?pc=lap"}, "")
    big, (code, text) = palette.layer0(on, None), palette.pcs_response(None)
    assert code == 200 and json.loads(text) == {"places": big["places"], "recent": big["recent"]} and big["recent"]
    assert palette.pcs_response(None, term=False) == (200, "{}")
    defaults.put(on, "term.on", "0")
    assert palette.pcs_response(None) == (200, "{}")


# ── 현황 PC 탭 ──

def test_card_first_row_and_list_and_glance(on, monkeypatch):
    monkeypatch.setattr(pc_view, "_heavy", lambda p, line: "비었다")
    on.execute("INSERT INTO term_log(pc, dev, dev_label, way, opened) VALUES ('tower','d','x','direct','2026-12-11T09:00:00')")
    b = _board()
    h = _page(b, term=_facts(on, board=b))
    card = _card(h, "lap")
    first = re.search(r'<dl class="vals">(<div class="kv tr">.*?</div>)', card, re.S).group(1)
    assert "호스트 box-tower · tower 아님" in first and "09:05 에 연 셸이 돈다" in first
    assert re.search(r'<a class="tbtn" data-t data-term="lap" href="[^"]*/term\?pc=lap" aria-label="lap 터미널">터미널</a>', first)
    gl = re.search(r'<ul class="glance".*?</ul>', h, re.S).group(0)
    assert gl.count("data-t ") == 2 and "호스트 box-tower" in gl and "쓸 수 있음" not in gl and "무거운 시험" not in gl and "시험 비었다 · 부하" in gl
    att = re.search(r'<ul class="att".*?</ul>', h, re.S).group(0)
    assert re.findall(r'data-term="([^"]+)"', att) == ["srv", "win11"]
    assert h.index('class="glance"') < h.index('class="att"') < h.index('class="pgrid"')
    assert "일은 안 보내고, 켜졌는지도 안 잰다" in h and "터미널 고르기 <kbd>t</kbd>" in h
    assert 'data-last="tower"' in h
    assert "설정 › PC 에 붙기</a>에서 더한다" in h and "꺼져 있다" not in h


def test_unreached_and_taken_out_pcs_keep_the_button(on):
    listed = [{**ROW, "name": "lap", "ssh": "me@lap.invalid", "enabled": 0}]
    b = pcs.board(listed, {}, NOW)
    h = _page(b, term=_facts(on, board=b))
    assert 'data-term="lap"' in _card(h, "lap")
    b = pcs.board([{**ROW, "name": "lap", "ssh": "me@lap.invalid"}], {"lap": _st("timeout")}, NOW)
    card = _card(_page(b, term=_facts(on, board=b)), "lap")
    assert card.index('<dl class="vals trs">') < card.index("값 없음 — ") and card.count("data-term=") == 1          # 안 닿아도 첫 줄이다


def test_no_list_when_nothing_was_added(on):
    for n in ("srv", "win11"):
        termhosts.delete(on, n)
    h = _page(_board(), term=_facts(on, board=_board()))
    assert ">붙기만 하는 PC<" not in h and 'class="att"' not in h


def test_links_show_even_without_registered_pcs(on):
    h = _page([], term=_facts(on, board=[]))
    assert re.findall(r'data-term="([^"]+)"', h) == ["srv", "win11"] and "등록한 PC 가 없다" in h


def test_need_line_without_registered_pcs(on):
    """등록한 PC 가 없어도 더한 리눅스가 있으면 허락 줄이 선다. 윈도우뿐이거나 아무것도 없으면 허락할 일이 없다."""
    assert 'class="need"' in _page([], term=_facts(on, board=[]))
    termhosts.delete(on, "srv")
    assert 'class="need"' not in _page([], term=_facts(on, board=[]))
    termhosts.delete(on, "win11")
    assert 'class="need"' not in _page([], term=_facts(on, board=[]))


def test_need_line(on, monkeypatch):
    h = _page(_board(), term=_facts(on, board=_board()))
    need = re.search(r'<p class="need"[^>]*>.*?</p>', h, re.S).group(0)
    assert " hidden>" not in need and "밖에서 쓸 기기는 사무실에 있을 때 허락해 둔다." in need
    monkeypatch.setattr(termkeys, "devices", lambda: [{"id": "a", "label": "x", "way": "direct", "created": ""}])
    assert '<p class="need" data-need hidden>' in _page(_board(), term=_facts(on, board=_board()))      # 브라우저가 제 열쇠를 보고 세운다
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    defaults.put(on, "term.domain", "0")
    assert 'class="need"' not in _page(_board(), term=_facts(on, board=_board()))


def test_names_are_escaped():
    row = {"name": '한"<글', "kind": "windows", "label": "<b>", "state": "", "lock": False, "rdp": {"addr": '"><i>', "ms": "", "remmina": ""}}
    h = _page(_board(), term={"rows": [row], "last": "", "lock": False})
    att = re.search(r'<ul class="att".*?</ul>', h, re.S).group(0)
    assert att.count("<b>") == 1 and "<b>한&quot;&lt;글</b>" in att and "&lt;b&gt;" in att and "<i>" not in att


def test_routes_hide_it_from_strangers(term, monkeypatch):  # noqa: F811
    """켜져 있어도 손님에게는 자리도 켜는 줄도 없다."""
    monkeypatch.setattr(pcs, "current_board", lambda now=None: _board())
    mine = term.door.ask("GET", "/infra/pc", {"Cookie": term.cookie})
    assert mine.code == 200 and 'data-term="lap"' in mine.text
    assert "places" in json.loads(term.door.ask("GET", "/palette/items", {"Cookie": term.cookie}).text)
    import console
    for mod, name in ((console.config, "any_ticket"), (console.tlsserve, "relay_guest"), (console.tlsserve, "relay_viewer")):
        with monkeypatch.context() as m:
            m.setattr(mod, name, lambda *a: "x")
            got = [term.door.ask("GET", p, {"Cookie": term.cookie}) for p in ("/infra/pc", "/palette/items", "/search/layer0", "/search/pcs")]
        assert name != "relay_viewer" or [g.code for g in got] == [200] * 4          # 표와 손님에게는 화면 자체가 없고, 보는 사람에게는 있다
        assert "data-term" not in got[0].text and "꺼져 있다 — " not in got[0].text, name
        assert not [g for g in got[1:] if '"places"' in g.text], name


@pytest.mark.parametrize("facts", [False, None, termopen.UNKNOWN, {"rows": [], "last": "", "lock": False}], ids=["손님", "꺼짐", "못읽음", "켜짐"])
def test_empty_board_draws_for_every_kind_of_facts(facts):
    """등록한 PC 가 없는 판은 손님과 보는 사람(`term=False`)에게도 선다. 켜는 줄과 못 읽은 줄은 그 몫이 있을 때만이다."""
    h = _page([], term=facts)
    assert "등록한 PC 가 없다" in h and "data-term" not in h
    assert len(OFF_LINE.findall(h)) == (facts is None) and ("터미널을 여는 자리를 못 읽었다" in h) == (facts is termopen.UNKNOWN)


@pytest.mark.parametrize("value", ["1", "0"])
def test_viewer_gets_the_empty_board(term, monkeypatch, value):  # noqa: F811
    _db(lambda c: defaults.put(c, "term.on", value))
    monkeypatch.setattr(pcs, "current_board", lambda now=None: [])
    import console
    monkeypatch.setattr(console.tlsserve, "relay_viewer", lambda *a: "x")
    got = term.door.ask("GET", "/infra/pc", {"Cookie": term.cookie})
    assert got.code == 200 and "등록한 PC 가 없다" in got.text and "꺼져 있다 — " not in got.text


# ── 검색 줄(DOM 없는 조각) ──

L0 = {"screens": [{"path": "/infra", "name": "tower 현황", "group": ""}], "issues": [{"id": 7, "title": "tower", "state": "open"}], "recent": [], "jump": [],
      "places": [{"name": "lap", "kind": "pc", "label": "호스트 box-tower · tower 아님", "state": "09:05 에 연 셸이 돈다", "lock": False},
                 {"name": "tower", "kind": "pc", "label": "호스트 box-hp", "state": "", "lock": True},
                 {"name": "win11", "kind": "windows", "label": "win11:3389", "state": "", "lock": False, "rdp": {"addr": "win11:3389"}}]}
_TOP = """
  var v = S.newView({q: D.q, tab: D.tab, gen: 1, seed: S.layer0Rows(D.l0, D.q, D.tab, [], false)});
  S.addChunk(v, {contrib: 'name', gen: 1, items: [{key: 'x:tower', kind: 'type', title: 'tower', grade: 0, gap: 0}]});
  process.stdout.write(JSON.stringify(S.layout(v).top.map(function(r){ return [r.key, r.title, r.loc || '', S.kindIcon(r)]; })));
"""


def _top(q, tab="act", l0=L0):
    return _node(_TOP, {"q": q, "tab": tab, "l0": l0})


@pytest.mark.parametrize("tab", ["all", "act"])
def test_exact_pc_is_first(tab):
    got = _top("tower", tab)
    assert got[0] == ["pc:tower", "tower 터미널 열기", "이 기기는 허락 전", "terminal"]
    assert ["pc:lap", "lap 터미널 열기", "호스트 box-tower · tower 아님 · 09:05 에 연 셸이 돈다", "terminal"] in got


def test_windows_row():
    assert _top("win11")[0] == ["pc:win11", "win11 원격 데스크톱 열기", "win11:3389", "computer"]
    got = _node("process.stdout.write(JSON.stringify(S.pcRow(D, true).title));", L0["places"][2])
    assert got == "win11 원격 데스크톱 주소 복사"


@pytest.mark.parametrize("q", ["터미널", "rdp", "ssh", "붙기"])
def test_words_find_every_pc(q):
    assert {r[0] for r in _top(q) if r[0].startswith("pc:")} == {"pc:lap", "pc:tower", "pc:win11"}


def test_no_rows_when_off():
    off = {k: v for k, v in L0.items() if k != "places"}
    assert not [r for r in _top("tower", "act", off) if r[0].startswith("pc:")]


# ── 진짜 브라우저 — 콘솔이 낸 쪽과 자산을 그대로 싣고, `/term` 만 빈 쪽으로 대신한다 ──

_BROWSER = r"""
import { chromium } from '__PW__/index.mjs';
import fs from 'node:fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), O = 'https://wd.test', out = {};
let hold = 0; const reqs = [];          // `/search/pcs` 의 답을 늦추는 ms, 검색 창이 부른 자료 길
if (!P.files['/search/pcs']) { const { places, recent } = JSON.parse(P.files['/search/layer0'][1]); P.files['/search/pcs'] = ['application/json', JSON.stringify({ places, recent })]; }
const b = await chromium.launch(), zz = ms => new Promise(r => setTimeout(r, ms));
async function open(opt, init, path = '/infra/pc') {
  const c = await b.newContext({ viewport: { width: 1280, height: 800 }, permissions: ['clipboard-read', 'clipboard-write'], ...opt });
  await c.addInitScript(() => { window.__went = []; navigator.sendBeacon = null; window.wdTermWire = { device: () => Promise.resolve(window.top.__key ? { id: window.top.__key } : null) };
    if (window.navigation) navigation.addEventListener('navigate', e => { if (/^rdp:/.test(e.destination.url)) window.__went.push(e.destination.url); }); });
  if (init) await c.addInitScript(init);
  await c.route('**/*', async r => { const u = new URL(r.request().url()), k = u.pathname + u.search, f = P.files[k] || P.files[u.pathname] || (/^\/(issues|infra|settings|docs)(\/|$)/.test(u.pathname) && P.files['/infra/pc']);
    if (/^\/search\/(pcs|layer0)$/.test(u.pathname)) reqs.push(u.pathname);
    if (/^\/search\/(pcs|layer0)$/.test(u.pathname)) { await zz(hold); return f ? r.fulfill({ contentType: f[0], body: f[1] }).catch(() => {}) : r.fulfill({ status: 204, body: '' }); }
    if (u.pathname === '/term') return r.fulfill({ contentType: 'text/html', body: '<title>t</title>터미널' });
    if (u.pathname === '/frame') return r.fulfill({ contentType: 'text/html', body: '<style>body{margin:0}iframe{border:0;width:390px;height:800px}</style><iframe src="/infra/pc"></iframe>' });
    if (u.pathname === '/search/open') { const t = r.request().postDataBuffer().toString(), v = n => (new RegExp('name="' + n + '"\\r\\n\\r\\n([^\\r]*)').exec(t) || [])[1], row = { key: v('key'), kind: v('kind'), title: v('title'), href: v('href'), at: 1 };
      if (v('act') !== 'copy') for (const n of ['/search/layer0', '/search/pcs']) { const l = JSON.parse(P.files[n][1]); if (l.recent) { l.recent.unshift(row); P.files[n][1] = JSON.stringify(l); } } }
    return f ? r.fulfill({ contentType: f[0], body: f[1] }) : r.fulfill({ status: 204, body: '' }); });
  const p = await c.newPage(); p.errs = []; p.on('pageerror', e => p.errs.push(String(e)));
  await p.goto(O + path); await zz(400);
  return [c, p];
}
const at = p => p.evaluate(() => document.activeElement.getAttribute('data-term'));
const popup = async (c, p, act) => { const e = c.waitForEvent('page', { timeout: 4000 }).catch(() => null); await act(); const w = await e; if (!w) return null; await w.waitForURL(/term/); return [w.url().replace(O, ''), await w.evaluate(() => window.name)]; };
const need = p => p.evaluate(() => { const n = document.querySelector('[data-need]'); return !!n && n.getClientRects().length > 0; });
const pcs = fn => { for (const n of ['/search/pcs', '/search/layer0']) { const l = JSON.parse(P.files[n][1]); fn(l); P.files[n][1] = JSON.stringify(l); } };
const picked = p => p.evaluate(() => document.querySelector('.sw [role=option][aria-selected=true]')?.textContent || '');
const k = async (p, ms = 500) => { await p.bringToFront(); await p.keyboard.press('Control+k'); await zz(ms); return picked(p); };
const esc = async p => { await p.keyboard.press('Escape'); await zz(200); };
const first = async p => { const t = await k(p); await esc(p); return /lap 터미널 열기/.test(t); };          // Ctrl+K 의 첫 줄이 lap 인가
const firsts = p => p.evaluate(() => [...document.querySelectorAll('.sw [role=option]')].slice(0, 1).map(x => x.textContent));
try {
__BODY__
} finally { await b.close(); }
process.stdout.write(JSON.stringify(out));
"""


def _drive(term, tmp_path, body, pages=(), **data):  # noqa: F811
    files, todo = {}, ["/infra/pc", "/search/layer0", "/search/pcs", "/palette/items", *pages]
    for path in todo:
        r = term.door.ask("GET", path, {"Cookie": term.cookie})
        if r.code != 200:
            continue
        kind = "application/javascript" if ".js" in path else "text/css" if ".css" in path else "text/html" if path == "/infra/pc" or path in pages else "application/json"
        files[path] = [kind, r.text]
        if path == "/infra/pc" or path in pages:
            todo += [u.replace("&amp;", "&") for u in re.findall(r'(?:src|href)="(/[^"]*\.(?:js|css)[^"]*)"', r.text)]
    assert len(files) > 5 and set(pages) <= set(files), "쪽의 자산을 못 모았다"
    files.update(data.pop("files", {}))
    (tmp_path / "d.json").write_text(json.dumps({"files": files, **data}), encoding="utf-8")
    (tmp_path / "t.mjs").write_text(_BROWSER.replace("__PW__", PW).replace("__BODY__", body), encoding="utf-8")
    r = subprocess.run(["node", str(tmp_path / "t.mjs"), str(tmp_path / "d.json")], capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout)


@pytest.fixture
def live(term, monkeypatch, tmp_path):  # noqa: F811
    board = _board()
    monkeypatch.setattr(pcs, "current_board", lambda now=None: board)
    monkeypatch.setattr(termdoor, "shells", lambda: [])

    def seed(c):
        termhosts.save(c, {"name": "srv", "kind": "linux", "host": "srv.invalid", "user": "me"}, NOW)
        termhosts.save(c, {"name": "win11", "kind": "windows", "host": "win11.invalid"}, NOW)
        c.execute("INSERT INTO term_log(pc, dev, dev_label, way, opened) VALUES ('tower','d','x','direct','2026-12-11T09:00:00')")
        c.commit()
    _db(seed)
    return lambda body, **data: _drive(term, tmp_path, body, **data)


@needs_browser
def test_t_goes_round_and_enter_opens_one_window(live):
    got = live("""
  const [c, p] = await open({});
  out.ring = []; for (let i = 0; i < 5; i++) { await p.keyboard.press('t'); out.ring.push(await at(p)); }
  out.win = await popup(c, p, () => p.keyboard.press('Enter'));
  out.stay = p.url(); await p.keyboard.press('Enter'); await zz(500); out.pages = c.pages().length; out.errs = p.errs;
  await p.evaluate(() => document.activeElement.blur()); await p.keyboard.press('g'); await p.keyboard.press('t'); out.gt = await at(p);
  const [, q] = await open({}); await q.evaluate(() => { document.querySelector('details.pmenu').open = true; }); await q.keyboard.press('t'); out.menu = await at(q);
  const [, n] = await open({ viewport: { width: 620, height: 800 } }); await n.keyboard.press('t'); out.narrow = await n.evaluate(() => !!document.activeElement.closest('.glance'));
""")
    assert got["ring"] == ["tower", "srv", "win11", "lap", "tower"]          # 마지막에 붙은 PC 부터, 카드 다음이 붙기만 하는 PC
    assert got["win"] == ["/term?pc=tower", "wd-term-tower"] and got["pages"] == 2 and got["stay"].endswith("/infra/pc")
    assert got["gt"] is None and got["menu"] is None and got["narrow"] is True and got["errs"] == []


@needs_browser
def test_phone_opens_over_the_shell_and_one_back_returns(live):
    """칸(iframe) 안에서 눌러도 맨 위 창이 옮겨 가고, 뒤로 한 번이면 보던 화면이다."""
    got = live("""
  const [c, p] = await open({ viewport: { width: 390, height: 800 }, hasTouch: true, isMobile: true }, null, '/frame');
  const f = p.frames()[1], h = await f.$('.glance [data-term=lap]'), r = await h.boundingBox();
  out.size = [r.width, r.height]; out.right = r.x + r.width; out.color = await h.evaluate(e => getComputedStyle(e).color === getComputedStyle(document.querySelector('.att .e')).color);
  await p.touchscreen.tap(r.x + r.width / 2, r.y + r.height / 2); await p.waitForURL(/term/, { timeout: 4000 });
  out.top = p.url().replace(O, ''); out.pages = c.pages().length; out.frames = p.frames().length;
  await p.goBack(); await zz(300); out.back = p.url().replace(O, '');
""")
    assert got["top"] == "/term?pc=lap" and got["pages"] == 1 and got["frames"] == 1 and got["back"] == "/frame"
    assert got["size"][0] >= 72 and got["size"][1] >= 48 and got["color"] is True and got["right"] >= 375


@needs_browser
def test_windows_row_asks_and_says_it_does_not_know(live):
    """기기마다의 링크를 브라우저가 주소로 읽어야 한다 — 마이크로소프트 문서의 꼴 그대로는 크롬에서 던진다."""
    got = live("""
  for (const [k, ua] of [['linux', 'X11; Linux x86_64'], ['mac', 'Macintosh; Intel Mac OS X 10_15_7'], ['phone', 'Linux; Android 15']]) {
    const [, p] = await open({ userAgent: 'Mozilla/5.0 (' + ua + ') Chrome/150.0.0.0' });
    await p.click('.att [data-term=win11]'); await zz(200);
    out[k] = await p.evaluate(() => [window.__went, document.querySelector('.att + .to-note')?.textContent || '', location.pathname]);
    if (k === 'mac') { await p.click('.to-note button'); await zz(100); out.copied = await p.evaluate(() => navigator.clipboard.readText()); }
  }
  const [, a] = await open({}, () => { window.wdNative = { v: 1 }; });
  out.label = await a.textContent('.att [data-term=win11] .e'); await a.click('.att [data-term=win11]'); await zz(200);
  out.app = await a.evaluate(async () => [window.__went, document.querySelector('.att + .to-note').textContent, await navigator.clipboard.readText()]);
""")
    ms = "rdp://full%20address=s%3Awin11.invalid%3A3389"
    for k, url in (("linux", "rdp://win11.invalid:3389"), ("mac", ms), ("phone", ms)):
        assert got[k][0] == [url] and "열렸는지는 관제소가 모른다" in got[k][1] and got[k][2] == "/infra/pc", k
    assert got["copied"] == "win11.invalid:3389" and got["label"] == "주소 복사"
    assert got["app"][0] == [] and "를 복사했다" in got["app"][1] and got["app"][2] == "win11.invalid:3389"


@needs_browser
def test_need_line_follows_the_key_in_this_browser(live, monkeypatch):
    """관제소가 허락한 기기가 없다는데 들고 있는 열쇠는 끊긴 열쇠다. 새로 받은 열쇠만 줄을 걷고, 나란히 뜬 창에서 받아도 포커스로 안다."""
    body = """
  const back = async (p, k) => { await p.evaluate(x => { window.__key = x; window.dispatchEvent(new Event('focus')); }, k); await zz(100); return need(p); };
  let [, p] = await open({}); out.none = await need(p); out.got = await back(p, 'new');
  [, p] = await open({}, () => { window.__key = 'old'; }); out.old = await need(p); out.renewed = await back(p, 'new');
"""
    assert live(body) == {"none": True, "got": False, "old": True, "renewed": False}
    monkeypatch.setattr(termkeys, "devices", lambda: [{"id": "a", "label": "x", "way": "direct", "created": ""}])
    assert live(body) == {"none": True, "got": False, "old": False, "renewed": False}          # 다른 기기가 있으면 이 열쇠를 믿는다


@needs_browser
def test_ctrl_k_returns_to_the_last_pc(live):
    """현황에서 연 PC 가 다음 Ctrl+K 의 첫 줄이다 — 찾다 둔 말이 남아 있어도. 이름을 치고 Enter 면 그 PC 의 창이다."""
    got = live("""
  const [c, p] = await open({});
  const k = async q => { await p.bringToFront(); await p.keyboard.press('Control+k'); await zz(500); if (q) { await p.keyboard.type(q); await zz(500); } return firsts(p); };
  out.before = await k(''); await p.keyboard.press('Escape'); await zz(300); out.other = await k('배치'); await p.keyboard.press('Escape'); await zz(300);
  out.click = await popup(c, p, () => p.click('.pc-card [data-term=lap]'));
  out.after = await k(''); out.garbled = await p.evaluate(() => [...document.querySelectorAll('.sw [role=option]')].some(x => /win11.*:3389.*원격 데스크톱/.test(x.textContent)));
  await p.keyboard.type('tower'); await zz(500); out.exact = await firsts(p); out.win = await popup(c, p, () => p.keyboard.press('Enter'));
  await k('win11'); await p.keyboard.press('Enter'); await zz(300); out.note = await p.evaluate(() => !!document.querySelector('.sw .to-note')); out.errs = p.errs;
""")
    assert "터미널" not in got["before"][0] and "배치" in got["other"][0] and got["click"] == ["/term?pc=lap", "wd-term-lap"]
    assert "lap 터미널 열기" in got["after"][0] and got["garbled"] is False
    assert "tower 터미널 열기" in got["exact"][0] and got["win"] == ["/term?pc=tower", "wd-term-tower"]
    assert got["note"] is True and got["errs"] == []


@needs_browser
def test_last_pc_steps_back_when_another_screen_is_opened(live):
    """판단 7 — 그사이 다른 화면을 열었으면 그 줄은 맨 위가 아니다. 되읽기, 같은 화면의 탭과 질의, 터미널에서 뒤로는 연 것이 아니다."""
    got = live("""
  const [c, p] = await open({}), q = await c.newPage(), lap = async () => { await p.bringToFront(); await popup(c, p, () => p.click('.pc-card [data-term=lap]')); };
  await q.goto(O + '/issues/7'); await zz(300);
  out.none = await first(p); await lap(); out.opened = await first(p);
  await p.reload(); await zz(400); out.reload = await first(p);
  await q.reload(); await zz(400); out.other_reload = await first(p);
  await p.goto(O + '/infra/pc?x=1'); await zz(400); await p.goto(O + '/infra'); await zz(400); out.tab = await first(p);
  await p.goto(O + '/term?pc=lap'); await p.goBack(); await zz(400); out.back = await first(p);
  await p.evaluate(() => history.pushState(null, '', '/infra/pc?y=2')); await zz(100); out.query = await first(p);
  await p.goto(O + '/issues/5'); await zz(400); out.away = await first(p); await p.goto(O + '/infra/pc'); await zz(400); out.returned = await first(p);
  await lap(); await q.goto(O + '/issues/8'); await zz(400); out.other_opened = await first(p);
  await lap(); await p.evaluate(() => history.pushState(null, '', '/docs/a')); await zz(100); out.moved = await first(p); await p.goto(O + '/infra/pc'); await zz(400);
  await lap(); await q.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await zz(100); out.pane = await first(p);          // 셸이 뒤 칸을 앞으로 부를 때 쏘는 꼴
  out.errs = p.errs;
""")
    keep = ("opened", "reload", "other_reload", "tab", "back", "query")
    drop = ("none", "away", "returned", "other_opened", "moved", "pane")
    assert got == {**dict.fromkeys(keep, True), **dict.fromkeys(drop, False), "errs": []}


@needs_browser
def test_frames_that_are_not_screens_do_not_count(live):
    """조수 창처럼 화면 안에 끼운 문서가 실리는 것은 다른 화면을 연 것이 아니다."""
    got = live("""
  const [c, p] = await open({}); await popup(c, p, () => p.click('.pc-card [data-term=lap]')); await p.bringToFront();
  const frame = (cls, src) => p.evaluate(([a, b]) => { const f = document.createElement('iframe'); f.className = a; f.src = b; document.body.append(f); }, [cls, src]);
  await frame('secframe', '/issues/9'); await zz(600); out.side = await first(p);
  await frame('iw-frame', '/issues/9'); await zz(600); out.issue = await first(p);
""")
    assert got == {"side": True, "issue": False}


@needs_browser
def test_last_pc_record_is_kept_per_console(live):
    """한 출처에 콘솔이 여럿일 수 있다(사외 길) — 경로 접두가 다르면 남의 「마지막에 연 PC」를 읽지도 지우지도 않는다."""
    got = live("""
  const [c, p] = await open({});
  Object.assign(out, await p.evaluate(() => {
    const as = b => { window.WD_BASE = b; }, o = {}, el = document.querySelector('.att [data-term=win11]');
    as('/c2'); window.wdTermOpen('win11', 'windows', el, { addr: 'a', ms: 'rdp://a', remmina: 'rdp://a' });
    o.keys = Object.keys(localStorage).filter(x => /term\\.last/.test(x));
    o.own = (window.wdTermOpen.last() || {}).n;
    as('/c3'); o.other = window.wdTermOpen.last(); window.wdTermOpen.moved('/c3/docs');
    as('/c2'); o.survived = (window.wdTermOpen.last() || {}).n;
    const at = p => localStorage.setItem('wd.term.last/c2', JSON.stringify({ n: 'lap', p, at: 1 }));          // 동작 판은 접두 없는 길로 알린다
    at('/c2/issues/7'); window.wdTermOpen.moved('/issues/7'); o.same = !!window.wdTermOpen.last();
    at('/c2/issues'); window.wdTermOpen.moved('/issues/7'); o.away = !!window.wdTermOpen.last();
    return o;
  }));
""")
    assert got == {"keys": ["wd.term.last/c2"], "own": "win11", "other": None, "survived": "win11", "same": True, "away": False}


def _issues(*titles):
    ids = [_db(lambda c, t=t: tracker.create(c, t, size="S")) for t in titles]
    assert all(ids)
    return ids


@needs_browser
def test_an_issue_opened_over_the_screen_by_a_notification_counts(live):
    """알림 판(`web/noteover.js`)은 `<dialog>` 안의 iframe 이다 — 거기서 연 이슈도 연 화면이다. 첨부 미리보기처럼 화면 안에 끼운 문서는 아니다."""
    n, = _issues("알림 이슈")
    page = f"/issues/{n}?chrome=0"
    got = live("""
  const [c, p] = await open({}, null, '/issues');          // PC 탭은 되읽는 쪽이라 알림 판이 안 덮는다
  const set = () => p.evaluate(() => localStorage.setItem('wd.term.last', JSON.stringify({ n: 'lap', p: '/issues', at: 1 })));
  await set(); await p.evaluate(u => { const d = document.createElement('dialog'), f = document.createElement('iframe'), g = document.createElement('iframe'); d.id = 'zoom'; f.src = u; g.src = u; d.append(f); document.body.append(d, g); d.showModal(); }, D_URL);
  await zz(700); await p.evaluate(() => { document.getElementById('zoom').remove(); document.querySelectorAll('body > iframe').forEach(x => x.remove()); }); out.preview = await first(p);
  out.answer = await p.evaluate(u => new Promise(ok => { const ch = new MessageChannel(); ch.port1.onmessage = e => ok(e.data); navigator.serviceWorker.dispatchEvent(new MessageEvent('message', { data: { type: 'wd-over', url: u }, ports: [ch.port2] })); }), D_URL.split('?')[0]);
  await zz(900); await p.click('.nover-x'); await zz(200); out.over = await first(p); out.errs = p.errs;
""".replace("D_URL", json.dumps(page)), pages=["/issues", page])
    assert got == {"preview": True, "answer": True, "over": False, "errs": []}


_PANEL = """
  const [c, p] = await open({}, null, '/issues');
  const row = n => '[data-pane=list] [data-key="issue-' + n + '"]', set = at => p.evaluate(x => localStorage.setItem('wd.term.last', JSON.stringify({ n: 'lap', p: x, at: 1 })), at || '/issues');
  const kept = async (ms = 400) => { await zz(ms); return p.evaluate(() => !!localStorage.getItem('wd.term.last')); };
  const shown = () => p.evaluate(() => window._wfPanel.key()), key = async k => { await p.keyboard.press(k); await zz(200); };
"""


@needs_browser
def test_looking_at_an_issue_in_the_action_panel_counts(live):
    """/issues 의 동작 판(한 번 누름, `r`, 판이 열린 채 j·k)에서 이슈를 보면 그 이슈를 연 것이다."""
    a, b = _issues("첫 이슈", "둘째 이슈")
    got = live(_PANEL + """
  const first = await p.evaluate(() => document.querySelector('[data-pane=list] [data-key^=issue-]').getAttribute('data-key').slice(6));
  await set(); await p.click(row(first) + ' a[data-nav-main]'); out.click = await kept(); out.open = await shown() === 'issue-' + first;
  await key('Escape'); await set(); await key('r'); out.r = [await shown() === 'issue-' + first, await kept()];
  await key('Escape'); await set(); await key('.'); out.dot = [await shown(), await kept()];          // `.` 는 행의 ⋯ 메뉴다 — 판이 안 서면 본 것이 아니다
  await key('Escape'); await p.click(row(first) + ' a[data-nav-main]'); await zz(300); await set(); await key('j'); out.j = [await shown() !== 'issue-' + first, await kept()];
  await set(); await key('k'); out.k = [await shown() === 'issue-' + first, await kept()]; out.errs = p.errs;
""", pages=["/issues", "/issues/flow", f"/issues/{a}/panel", f"/issues/{b}/panel"])
    assert got == {"click": False, "open": True, "r": [True, False], "dot": ["", True], "j": [True, False], "k": [True, False], "errs": []}


@needs_browser
def test_panel_reloads_and_same_screen_looks_keep_the_record(live):
    """되읽기는 본 것이 아니다 — 30초 갱신, 창으로 돌아온 포커스, 새로고침 뒤의 되살리기. 그 이슈에서 연 기록은 그 이슈를 봐도 남는다."""
    a, = _issues("첫 이슈")
    got = live(_PANEL + """
  await p.click(row(A) + ' a[data-nav-main]'); await zz(300); await p.keyboard.press('Shift'); await set();
  await p.evaluate(() => window._wfRefreshSoft()); out.refresh = await kept(700);
  await p.evaluate(s => { const r = document.querySelector(s); r.blur(); r.focus(); }, row(A)); out.refocus = await kept();
  await p.goto(O + '/issues#sel=issue-' + A); await zz(400); await set(); await p.reload(); await zz(600); out.restore = [await shown() === 'issue-' + A, await kept()];
  await set('/issues/' + A); await p.click(row(A) + ' a[data-nav-main]'); out.same = await kept(); out.errs = p.errs;
""".replace("(A)", f"({a})").replace("+ A", f"+ {a}"), pages=["/issues", "/issues/flow", f"/issues/{a}/panel"])
    assert got == {"refresh": True, "refocus": True, "restore": [True, True], "same": True, "errs": []}


@needs_browser
def test_enter_does_not_change_under_the_open_window(live):
    """첫 그림부터 맞고, 늦게 온 답은 고른 줄을 못 옮긴다. Enter 는 답을 안 기다린다."""
    got = live("""
  const [c, p] = await open({}); hold = 900;
  await popup(c, p, () => p.click('.pc-card [data-term=lap]')); await p.bringToFront();
  out.at_once = await k(p, 60); pcs(l => { l.recent = [{ key: 'pc:tower', kind: 'pc', title: 'x', href: '', at: 9 }]; l.places[0].state = '지금 막'; l.places[0].lock = false; });
  await zz(1300); out.later = await picked(p); await esc(p);
  for (const w of c.pages()) if (w !== p) await w.close();
  out.before = await k(p, 60); out.fast = await popup(c, p, () => p.keyboard.press('Enter')); await p.bringToFront();
  await p.evaluate(() => localStorage.clear()); pcs(l => { l.places[1].state = '또'; });
  const a = await k(p, 60); await zz(1300); out.none = [/터미널 열기/.test(a), a === await picked(p)]; await esc(p);
  pcs(l => { l.places.push({ name: 'neu', kind: 'pc', label: '', state: '', lock: false }); });
  await p.evaluate(() => localStorage.setItem('wd.term.last', JSON.stringify({ n: 'neu', p: location.pathname, at: 1 })));
  const d = await k(p, 60); await zz(1300); out.unknown = [/neu/.test(d), d === await picked(p)]; await esc(p); out.next = /neu 터미널/.test(await k(p, 60)); out.errs = p.errs;
""")
    assert "lap 터미널 열기" in got["at_once"] and "lap 터미널 열기" in got["later"] and "지금 막" in got["later"]
    assert "lap" in got["before"] and got["fast"] == ["/term?pc=lap", "wd-term-lap"]
    assert got["none"] == [False, True] and got["unknown"] == [False, True] and got["next"] is True and got["errs"] == []


@needs_browser
def test_the_first_row_of_all_tab_stays_selected(live):
    """「전체」 탭의 빈 칸도 같다 — 늦게 온 최근 목록이 첫 줄을 밀어도 고른 줄은 그대로다."""
    got = live("""
  const [c, p] = await open({}); await p.evaluate(() => window._sw.opened('tower', 'pc')); await zz(200); hold = 700;
  await p.evaluate(() => window._sw.open('all')); await zz(60); out.a = await picked(p);
  pcs(l => l.recent.unshift({ key: 'pc:srv', kind: 'pc', title: 'x', href: '', at: 9 })); await zz(1500); out.c = await picked(p); out.top = (await firsts(p))[0];
""")
    assert "tower" in got["a"] and "tower" in got["c"] and "srv" in got["top"]


@needs_browser
def test_open_does_not_redraw_without_news(live, monkeypatch):
    """허락한 기기가 있어도 달라진 것이 없으면 다시 안 그린다. 이 브라우저의 열쇠는 그래도 다시 본다."""
    monkeypatch.setattr(termkeys, "devices", lambda: DEVICE)
    got = live("""
  const [c, p] = await open({}, () => { window.__key = 'k'; const w = window.wdTermWire, d = w.device; window.__asked = 0; w.device = () => { window.__asked++; return d(); }; });
  const watch = () => p.evaluate(() => { window.__n = 0; window.__mo && window.__mo.disconnect(); window.__mo = new MutationObserver(() => window.__n++); window.__mo.observe(document.querySelector('.sw-list'), { childList: true }); });
  const n = () => p.evaluate(() => [window.__n, window.__asked]), txt = () => p.evaluate(() => document.querySelector('.sw-list').textContent);
  await k(p); await esc(p); hold = 400; await k(p, 100); await watch(); const [, a] = await n(); await zz(800); const [r1, b2] = await n(); out.same = [r1, b2 > a]; await esc(p);
  await p.evaluate(() => { window.__key = ''; }); await k(p, 100); await p.keyboard.type('lap'); await zz(1000); out.gone = /이 기기는 허락 전/.test(await txt()); await esc(p); await esc(p);
  await p.evaluate(() => { window.__key = 'k'; }); await k(p, 100); await p.keyboard.type('lap'); await zz(1000); out.again = /이 기기는 허락 전/.test(await txt());
  out.reqs = [reqs.filter(x => x === '/search/layer0').length, reqs.filter(x => x === '/search/pcs').length];
""")
    assert got == {"same": [0, True], "gone": True, "again": False, "reqs": [1, 4]}


@needs_browser
def test_expanded_groups_survive_the_news(live):
    got = live("""
  pcs(l => { for (let i = 0; l.screens && i < 40; i++) l.screens.push({ path: '/x' + i, name: '이름 ' + i, group: '', key: '' }); });
  const [c, p] = await open({}); hold = 1500; await p.evaluate(() => window._sw.open('all')); await zz(60); await p.keyboard.type('이름'); await zz(400);
  const n = () => p.evaluate(() => document.querySelectorAll('.sw [role=option]').length), more = (await p.$$('.sw .sw-more')).pop(); out.more = !!more; out.a = await n();
  await more.click(); await zz(150); out.b = await n(); pcs(l => { l.places[0].state = '새 셸'; }); await zz(1600); out.c = await n();
""")
    assert got["more"] and got["a"] < got["b"] == got["c"]


@needs_browser
def test_copy_and_leftover_note_and_layers(live):
    got = live("""
  const [c, p] = await open({}), clip = () => p.evaluate(() => navigator.clipboard.readText());
  await k(p); await p.keyboard.type('srv'); await zz(400); await p.keyboard.press('Alt+Enter'); await zz(150); out.linux = await clip(); out.said = await p.textContent('.sw-toast');
  await p.keyboard.press('Control+a'); await p.keyboard.type('win11'); await zz(400); await p.keyboard.press('Alt+Enter'); await zz(150); out.win = await clip();
  await p.keyboard.press('Enter'); await zz(200); const held = () => p.evaluate(() => document.querySelectorAll('[data-fresh-hold].to-note').length);
  out.note = await held(); await esc(p); out.closed = [await held(), await p.evaluate(() => window._sw.isOpen())];
  await p.click('.att [data-term=win11]'); await zz(150); await k(p); await esc(p); out.own = await held();          // 현황에 선 안내는 검색 창이 걷지 않는다
  const t = async () => { await p.evaluate(() => document.activeElement.blur()); await p.keyboard.press('t'); return at(p); };
  await p.evaluate(() => { const d = document.createElement('div'); d.id = 'lay'; d.setAttribute('role', 'dialog'); d.textContent = '층'; document.body.append(d); });
  out.under = await t(); await p.evaluate(() => document.getElementById('lay').remove()); out.free = await t();
""")
    assert got["linux"] == "https://wd.test/term?pc=srv" and "주소를 복사했다" in got["said"] and got["win"] == "win11.invalid:3389"
    assert got["note"] == 1 and got["closed"] == [0, False] and got["own"] == 1
    assert got["under"] is None and got["free"] == "tower"


@needs_browser
def test_off_asks_for_nothing_new(live):
    _db(lambda c: defaults.put(c, "term.on", "0"))
    got = live("""
  const [c, p] = await open({}); await k(p); await esc(p); await k(p); out.reqs = reqs; out.keys = await p.evaluate(() => Object.keys(localStorage).filter(x => /term/.test(x))); out.errs = p.errs;
""")
    assert got == {"reqs": ["/search/layer0"], "keys": [], "errs": []}
