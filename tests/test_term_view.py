"""터미널 화면(이슈 #20898) — `term_view` 의 문서, `GET /term`, `web/term.js` 의 DOM 없는 조각, 벤더 xterm 과 16색.

진짜 브라우저에서 셸에 붙는 것은 여기서 재지 않는다. 사본 콘솔에서 눈으로 본다."""
import hashlib
import html
import json
import os
import re
import shutil
import subprocess

import pytest

import defaults
import termhosts
import term_view
import ui
import view
from helpers import relay_request
from test_termkeys import GUEST, _db, clock, door, gate, stand, term  # noqa: F401 — 켜진 콘솔과 등록한 브라우저

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(HERE, "web")
VENDOR = {      # npm 의 원본 그대로 — 머리에 한 줄도 더하지 않는다
    "xterm.js": "14903579ff54664cd72f8e8699e6961a6272c21863ec1c3b118cdc8af5d4a972",         # @xterm/xterm@6.0.0 lib/xterm.js
    "xterm.css": "854a7c0fb70e8b1a083c16797ab827299fb18744f5ad34f227b48337e33293c6",        # @xterm/xterm@6.0.0 css/xterm.css
    "xterm-fit.js": "ba3ea256ce0620a0992a197d6c9baea64823fc93d8da07a9e366ca9943c18527",     # @xterm/addon-fit@0.11.0 lib/addon-fit.js
}
LG = {"name": "lg", "kind": "pc", "target": "me@box-beta", "host": "box-beta", "named": True, "not_name": "beta", "port": 0, "user": "", "memo": ""}
BETA = {**LG, "name": "beta", "target": "local", "host": "box-hp", "not_name": ""}
WIN = {**LG, "name": "win11", "kind": "windows", "target": "me@win11", "host": "win11", "named": False, "not_name": "", "port": 3389}


def page(way="domain", *, phone=False, place=LG, **state):
    return term_view.page(place, token="tok", phone=phone, state={"way": way, "keep": 30, "idle": 60, "others": [LG, BETA, WIN],
                                                                  "direct": "https://box.lan:8097", **state})


def section(doc, name):
    return re.search(rf'<section [^>]*data-gate="{name}"( hidden)?>(.*?)</section>', doc, re.S)


# ── 문서 ────────────────────────────────────────────────────────────────────

def test_skeleton_names_the_pc_twice():
    doc = page()
    assert "<title>lg(box-beta) 터미널</title>" in doc and "호스트 box-beta · beta 아님" in doc
    cfg = json.loads(html.unescape(re.search(r'data-cfg="([^"]*)"', doc)[1]))
    assert (cfg["pc"], cfg["full"], cfg["keep"], cfg["idle"], cfg["mq"]) == ("lg", "lg(box-beta)", 30, 60, view.PHONE_MQ)
    assert cfg["others"] == [{"n": "beta", "h": "호스트 box-hp"}]           # 자기와 윈도우 PC 는 메뉴에 없다
    assert '<body class="nochrome ptm-doc">' in doc and '<body class="nochrome ptm-doc ph">' in page(phone=True)
    for part in ("data-host", "data-foot", "data-chip", 'data-act="back"', 'data-act="menu"'):
        assert part in doc


def test_console_keys_are_not_loaded():
    """셸 묶음과 키 층이 실리면 관제소 단축키가 PC 로 갈 글쇠를 먹는다."""
    doc = page()
    for url in (ui.SHELL_JS_URL, ui.KEYS_JS_URL):
        assert url not in doc
    for url in (ui.XTERM_JS_URL, ui.XTERM_FIT_JS_URL, ui.TERMWIRE_JS_URL, ui.TERM_JS_URL, ui.XTERM_CSS_URL, ui.TERM_CSS_URL):
        assert url in doc and ui.shell_asset(url.rsplit("/", 1)[1])


def test_gate_of_each_way():
    far = section(page("domain"), "pair")
    assert far[1] and "이 기기는 아직 터미널을 못 연다" in far[2] and term_view.LIMIT in far[2]
    assert "https:&#47;&#47;box.lan:8097/settings#sec-term" in far[2] and "data-desk" in far[2]      # 폰에는 이 단추가 없다
    assert 'data-open hidden><button type="button" class="ptm-b pri" data-act="ask">숫자 받기' in far[2]
    near = section(page("near"), "pair")[2]
    assert "이 기기에서 터미널을 처음 연다" in near and 'data-act="self">이 기기 허락' in near and "숫자 받기" not in near
    direct = section(page("direct"), "pair")[2]
    assert "직접 주소의 문에 이 기기를 등록하고" in direct and "등록한 기기 보기" in direct and "사무실 망이나 VPN" not in direct
    assert "맞으면 이 화면이 저절로 lg 에 이어진다." in section(page("domain"), "code")[2]


def test_nodom_opens_on_its_gate():
    doc = page("nodom")
    assert section(doc, "nodom")[1] is None and "도메인으로 연 화면에서는 터미널을 안 연다" in section(doc, "nodom")[2]
    assert section(doc, "pair") is None and 'data-st="gate"' in doc


@pytest.mark.parametrize("why, text", [("off", "PC 에 붙기가 꺼져 있다"), ("unknown", "그런 PC 가 없다"), ("windows", "윈도우 PC 는 터미널로 붙지 않는다")])
def test_closed_draws_no_terminal(why, text):
    doc = term_view.closed(why, phone=False)
    assert text in doc and "data-host" not in doc and ui.XTERM_JS_URL not in doc


def test_names_are_escaped():
    doc = page(place={**LG, "host": '"><script>x'}, others=[{**BETA, "host": "<b>"}])
    assert "<script>x" not in doc and "<b>\"" not in doc


def test_plain_class_names_are_not_styled_by_the_shell():
    """셸 CSS 를 함께 싣는다 — 거기 머리 없이 선 이름(`.ts`, `.tl`)을 쓰면 줄과 여백이 새어 든다."""
    with open(os.path.join(WEB, "term.js"), encoding="utf-8") as f:
        src = f.read() + page() + term_view.closed("off", phone=False)
    names = {n for c in re.findall(r'class="([\w -]+)', src) for n in c.split() if not n.startswith("ptm") and n not in ("msr", "nochrome")}
    bare = set(re.findall(r"(?:^|[,}])\s*\.([\w-]+)(?=\s*[,{])", re.sub(r"/\*.*?\*/", "", ui.CSS, flags=re.S), re.M))
    assert names and "ts" in bare and not names & bare


# ── 길 ─────────────────────────────────────────────────────────────────────

def _add(name, kind):
    _db(lambda c: termhosts.save(c, {"name": name, "kind": kind, "host": name + ".lan"}, 1_800_000_000))


def test_get_term(term, monkeypatch):  # noqa: F811
    import console
    _add("box-a", "linux")
    _add("win11", "windows")

    def far(path):
        code, _h, data = relay_request(term.srv, "GET", path)
        return code, data.decode()

    got = term.door.get("/term?pc=box-a", cookie=term.cookie)
    assert got.code == 200 and "이 기기에서 터미널을 처음 연다" in got.text
    with monkeypatch.context() as m:                          # 등록 안 한 브라우저 — 문을 안 쓰는 직접 주소
        m.setattr(console.Handler, "_term_near", lambda self: False)
        got = term.door.get("/term?pc=box-a", cookie=term.cookie)
    assert got.code == 200 and "직접 주소의 문에 이 기기를 등록하고" in got.text and 'data-act="self"' not in got.text
    code, doc = far("/term?pc=box-a")
    assert code == 200 and "이 기기는 아직 터미널을 못 연다" in doc
    _db(lambda c: defaults.put(c, "term.domain", "0"))
    assert section(far("/term?pc=box-a")[1], "nodom")[1] is None
    assert term.door.get("/term?pc=box-a", cookie=term.cookie).code == 200
    for name, text in (("win11", "윈도우 PC 는"), ("nope", "그런 PC 가 없다"), ("", "그런 PC 가 없다"), ("%3Cscript%3E", "그런 PC 가 없다")):
        got = term.door.get("/term?pc=" + name, cookie=term.cookie)
        assert got.code == 404 and text in got.text and "data-host" not in got.text and "<script>\"" not in got.text
    _db(lambda c: defaults.put(c, "term.on", "0"))
    got = term.door.get("/term?pc=box-a", cookie=term.cookie)
    assert got.code == 404 and "PC 에 붙기가 꺼져 있다" in got.text and "box-a" not in got.text
    _db(lambda c: defaults.put(c, "term.on", "1"))
    monkeypatch.delenv("WATCHDOG_TERM")                       # 사본 DB 로 뜬 콘솔
    assert term.door.get("/term?pc=box-a", cookie=term.cookie).code == 404


def test_get_term_gives_strangers_nothing(term, monkeypatch):  # noqa: F811
    import console
    _add("box-a", "linux")
    for headers in (GUEST, {k: v for k, v in GUEST.items() if k != console.relayproto.H_GUEST}):
        code, _h, data = relay_request(term.srv, "GET", "/term?pc=box-a", headers)
        assert code == 404 and b"box-a" not in data and b"data-gate" not in data
    for who in ("relay_guest", "relay_viewer"):
        with monkeypatch.context() as m:
            m.setattr(console.tlsserve, who, lambda h: True)
            got = term.door.get("/term?pc=box-a", cookie=term.cookie)
        assert got.code == 404 and got.text == ""


# ── web/term.js ─────────────────────────────────────────────────────────────

def node(js):
    exe = shutil.which("node")
    if not exe:
        pytest.skip("node 없음")
    got = subprocess.run([exe, "-e", f"const P = require({json.dumps(os.path.join(WEB, 'term.js'))}).pure;\n(async () => {{{js}}})()"],
                         capture_output=True, text=True, timeout=30)
    assert got.returncode == 0, got.stderr
    return json.loads(got.stdout)


def test_ctrl_of():
    got = node("console.log(JSON.stringify(['ㅊ', 'c', 'C', '차', 'ㅈ', '[', ' ', '?', '_', '!', '', 'é'].map(P.ctrlOf)))")
    assert got == ["\x03", "\x03", "\x03", "\x03", "\x17", "\x1b", "\x00", "\x7f", "\x1f", "", "", ""]
    assert node("console.log(JSON.stringify(['ㅂ', 'ㅡ', '뷁', 'q'].map(P.jamoToLatin)))") == ["q", "m", "q", "q"]


def test_chunks_keep_characters_whole():
    got = node("const s = 'ab😀한'; console.log(JSON.stringify([P.chunks(s, 3), P.chunks(s, 1).join('') === s, P.chunks('', 5), P.chunks('x'.repeat(40000), 16384).map(t => t.length)]))")
    assert got == [["ab", "😀한"], True, [], [16384, 16384, 7232]]


def test_paste_cannot_close_its_own_bracket():
    assert node(r"console.log(JSON.stringify(P.clean('a\x1b[201~rm\x9b201~\n한')))") == "a[201~rm201~\n한"
    # ^C 하나로도 bash 는 묶음 붙여넣기를 그만두고 그 뒤를 친 글로 받는다. 탭과 줄 바꿈만 남긴다
    got = node("const all = Array.from({length: 0xa1}, (_, i) => String.fromCharCode(i)).join(''); console.log(JSON.stringify(P.clean(all + '가😀')))")
    assert got == "\t\n\r" + "".join(map(chr, range(0x20, 0x7f))) + "\xa0가😀"


def test_split_utf8_reaches_term_as_bytes():
    """`한` 의 3바이트가 둘로 나뉘어 와도 글로 바꾸지 않고 그대로 준다."""
    got = node("""
      const seen = [], pipe = P.pour({write: d => seen.push([d instanceof Uint8Array, [...d]])}), b = new TextEncoder().encode('한');
      pipe.on({fresh: true}); pipe.out(0, b.subarray(0, 1), false); pipe.out(1, b.subarray(1), false);
      console.log(JSON.stringify(seen))""")
    assert got == [[True, [0xED]], [True, [0x95, 0x9C]]]


def test_replay_clears_first_and_mutes_answers():
    """하던 셸을 다시 그리는 동안은 물음에 답하지 않고, 조용해지면 다시 답한다. 새 셸은 처음부터 답한다."""
    got = node("""
      const seen = [], pipe = P.pour({write: (d, f) => { seen.push([...d]); if (f) f(); }}), b = new Uint8Array([65]), out = [];
      pipe.on({fresh: true}); pipe.out(0, b, true); out.push(pipe.replaying());
      pipe.on({fresh: false}); pipe.out(0, b, true); out.push(pipe.replaying());
      await new Promise(r => setTimeout(r, 500)); out.push(pipe.replaying());
      pipe.out(1, b, false); out.push(pipe.replaying());
      console.log(JSON.stringify([seen, out]))""")
    assert got == [[[27, 99], [65], [27, 99], [65], [65]], [False, True, False, False]]


def test_after_names_every_ending():
    got = node("""const T = (t, why, ever) => P.after({t, why}, ever);
      console.log(JSON.stringify([P.after(null, true), T('taken'), T('full'), T('end', 'exit'), T('end', 'user'), T('end', 'idle'), T('end', 'keep'), T('end', 'long'),
        T('end', 'device'), T('end', 'off'), T('end', 'unreach'), T('fail', 'domain'), T('fail', 'device', true), T('fail', 'device', false), T('fail', 'pc'),
        T('fail', 'launch'), T('fail', 'token'), T('fail', 'off')]))""")
    assert got == ["gone", "moved", "full", "ended", "ended", "idle", "kept", "long", "cut", "off", "dead", "nodom", "cut", "fresh", "nopc", "nolaunch", "token", "off"]


def test_bar_says_what_to_do():
    bars = node("""const f = {pc: 'lg', full: 'lg(box-beta)', keep: 30, idle: 60, at: '19:42', by: '갤럭시', quiet: 2400, other: 'esq-144', soon: null};
      const B = o => P.barText({...f, ...o});
      console.log(JSON.stringify({live: B({st: 'live'}), dead: B({st: 'dead'}), ssh: B({st: 'dead', ssh: true}), full: B({st: 'full'}), moved: B({st: 'moved'}),
        soon: B({st: 'live', soon: 300}), last: B({st: 'back', soon: 4}), noidle: B({st: 'live', soon: 300, idle: 0}), kill: B({st: 'live', kill: true, soon: 9}),
        gone: B({st: 'gone', keep: 10}), gate: B({st: 'gate'})}))""")
    assert bars["live"] is None and bars["gate"] is None
    assert "닿지 않는다" in bars["dead"]["head"] and "안 닿았거나 로그인이 안 됐다" in bars["ssh"]["head"]
    assert "esq-144 로 40분째다" in bars["full"]["text"] and bars["full"]["acts"][1][:2] == ["evict", "esq-144 셸 끝내고 열기"]
    assert bars["moved"]["text"].startswith("갤럭시 ") and bars["moved"]["acts"][1][1] == "여기로 가져오기"
    assert bars["soon"]["head"] == "5분 뒤 이 셸을 닫는다" and bars["soon"]["text"].startswith("55분째 ") and bars["last"]["head"].startswith("1분 뒤")
    assert bars["noidle"]["text"].startswith("글쇠도")
    assert bars["kill"]["name"] == "lg(box-beta)" and [a[0] for a in bars["kill"]["acts"]] == ["kill-no", "kill-yes"]
    assert bars["gone"]["head"].startswith("10분 동안")


def test_clock_shows_the_day_when_it_is_not_today():
    assert node("""const now = new Date(2027, 0, 1, 19, 0), at = (...a) => new Date(...a).getTime() / 1000;
      console.log(JSON.stringify([P.clock(at(2027, 0, 1, 8, 5), now), P.clock(at(2026, 11, 31, 18, 52), now)]))""") == ["08:05", "12-31 18:52"]


# ── xterm 과 색 ──────────────────────────────────────────────────────────────

def test_xterm_vendor_is_the_original():
    urls = {"xterm.js": ui.XTERM_JS_URL, "xterm.css": ui.XTERM_CSS_URL, "xterm-fit.js": ui.XTERM_FIT_JS_URL}
    for name, want in VENDOR.items():
        with open(os.path.join(WEB, "vendor", name), "rb") as f:
            data = f.read()
        assert hashlib.sha256(data).hexdigest() == want, name
        assert ui.shell_asset(urls[name].rsplit("/", 1)[1])[0] == data         # 자산은 바이트 그대로 낸다
    with open(os.path.join(WEB, "vendor", "XTERM-LICENSE.md"), encoding="utf-8") as f:
        text = f.read()
    assert "@xterm/xterm 6.0.0" in text and "@xterm/addon-fit 0.11.0" in text and text.count("Permission is hereby granted, free of charge") == 2


def _lum(color):
    rgb = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _tokens(css, selector):
    return dict(re.findall(r"--([\w-]+):(#[0-9a-fA-F]{6})\b", css.split(selector + "{", 1)[1].split("}", 1)[0]))


def _six(color):
    return color if len(color) == 7 else "#" + "".join(c * 2 for c in color[1:])


@pytest.mark.parametrize("dark", [False, True])
def test_16_colors_are_readable(dark):
    palette = _tokens(ui.TERM_CSS, ":root[data-scheme=dark] .ptm-doc" if dark else "\n.ptm-doc")
    block = ui.CSS.split(":root[data-scheme=dark]{" if dark else ":root{", 1)[1].split("}", 1)[0]
    surface = _six(re.search(r"--surface:(#[0-9a-fA-F]{3,6})\b", block)[1])
    for i in range(16):
        assert _contrast(palette[f"t{i}"], surface) >= 4.5, (i, palette[f"t{i}"], surface, _contrast(palette[f"t{i}"], surface))


# ── 진짜 브라우저 ─ 화면의 부품은 모두 진짜이고 선(`wdTermWire`)만 가짜다. 셸에 붙는 것은 사본 콘솔에서 본다 ──────────────────

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
WIRE = """window.T = {calls: [], n: 0, c: null};
window.wdTermWire = {device: async () => window.NODEV ? null : {id: '1'}, forget: async () => {}, pairState: async () => { if (window.PAIR === 'far') throw {status: 0}; return window.PAIR || {open: false, left: 0, left_tries: 0}; },
  pairSelf: async () => { T.calls.push(['self']); return 'no'; },
  pairAsk: (show, sig) => new Promise((ok, bad) => { T.asks = T.asks || []; T.asks.push({show, sig, ok, bad}); }),
  connect: o => { const f = {state: [], out: [], msg: []}, c = {on: (n, g) => { f[n].push(g); return c; }, hide(){}, close(){ f.state = []; f.out = []; f.msg = []; }, state: () => ''};
    for (const k of ['key', 'size', 'touch', 'end']) c[k] = (...a) => T.calls.push([k, ...a]);
    c.emit = (n, ...a) => f[n].forEach(g => g(...a)); T.n++; T.c = c; T.size = o.size; return c; }};
T.on = m => { T.c.emit('msg', {t: 'on', fresh: true, since: 1, seq: 0, ...m}); T.c.emit('state', 'on'); };
T.out = (s, cut) => T.c.emit('out', 0, new TextEncoder().encode(s), !!cut);"""
HEAD = r"""
const { chromium } = require(PW), fs = require('fs'), path = require('path');
const wait = ms => new Promise(r => setTimeout(r, ms)), out = {};
const text = p => p.evaluate(() => [...document.querySelectorAll('.xterm-rows > div')].map(d => d.textContent.replace(/\u00a0/g, ' ').trimEnd()).join('\n').trim());
const box = (p, s) => p.evaluate(s => { const e = document.querySelector(s), r = e && e.getBoundingClientRect(); return r ? [r.x, r.y, r.width, r.height].map(Math.round) : null; }, s);
async function until(f){ for (let i = 0; i < 150; i++) { const v = await f(); if (v) return v; await wait(20); } return null; }
const calls = (p, k) => p.evaluate(k => T.calls.filter(c => c[0] === k).map(c => c.slice(1)), k);
const wide = { viewport: { width: 1280, height: 800 } };
const at = p => p.evaluate(() => { const a = document.activeElement; return a.matches('button,a') ? a.textContent.replace(/^(refresh|open_in_new)/, '').trim() : a.hasAttribute('data-foot') ? 'foot' : a.dataset.gate ? 'gate' : a.className || a.tagName; });
const n = p => p.evaluate(() => T.n), reset = p => p.evaluate(() => { T.calls.length = 0; });
const stop = (p, m) => p.evaluate(m => { if (m) T.c.emit('msg', m); T.c.emit('state', 'stopped'); }, m);
(async () => {
  const b = await chromium.launch();
  async function open(name, opts, nodev){
    const p = await (await b.newContext(opts)).newPage();
    if (nodev) await p.addInitScript(() => { window.NODEV = true; });
    await p.addInitScript(() => { window.F = []; addEventListener('focusin', e => F.push(e.target.className)); });
    p.on('pageerror', e => { out.error = String(e); });
    await p.route('http://term.test/**', r => { const u = new URL(r.request().url()), f = path.join(DIR, u.pathname === '/term' ? name + '.html' : path.basename(u.pathname));
      return fs.existsSync(f) ? r.fulfill({ contentType: /css$/.test(f) ? 'text/css' : /js$/.test(f) ? 'text/javascript' : 'text/html', body: fs.readFileSync(f) }) : r.fulfill({ status: 404, body: '' }); });
    await p.goto('http://term.test/term?pc=lg');
    await until(() => p.evaluate(() => window.T && (T.n || document.querySelector('#term[data-st=gate]'))));
    return p;
  }
"""
TAIL = r"""  console.log(JSON.stringify(out)); await b.close();
})().catch(e => { out.error = String(e); console.log(JSON.stringify(out)); process.exit(0); });      /* 본 데까지 내고, 못 본 것은 시험이 진다 */
"""
SCENES = r"""  let p = await open('desk', { viewport: { width: 1280, height: 800 } }, true); await wait(200);
  out.nodev = [await p.evaluate(() => [T.n, document.querySelector('#term').dataset.st]), await box(p, '.ptm-scr'), await p.evaluate(() => document.activeElement.dataset.gate)];
  p = await open('desk', { viewport: { width: 1280, height: 800 } });
  await p.evaluate(() => { T.on(); T.out('$ old-text', true); });
  await until(async () => /old-text/.test(await text(p)));
  out.full = await box(p, '.ptm'); out.host = await box(p, '.ptm-host');
  await wait(150); out.size = (await calls(p, 'size')).pop() || await p.evaluate(() => T.size);
  await p.evaluate(() => { T.calls.length = 0; T.c.emit('msg', {t: 'soon', left: 300}); });
  await wait(300);
  out.soonBar = await box(p, '.ptm-bar'); out.soonHost = await box(p, '.ptm-host'); out.soonSize = await calls(p, 'size');
  await p.evaluate(() => T.c.emit('msg', {t: 'soon', left: null})); await wait(200);
  out.calledOff = [await box(p, '.ptm-bar'), await box(p, '.ptm-host'), (await calls(p, 'size')).filter(x => x.join() !== out.size.join())];
  await p.evaluate(() => { T.c.emit('state', 'lost'); T.on({fresh: false}); }); await wait(150);
  out.afterLost = await text(p);                                  /* 저절로 다시 이은 것은 안 비운다 */
  await p.evaluate(() => { T.c.emit('msg', {t: 'taken', by: '갤럭시'}); T.c.emit('state', 'stopped'); });
  out.moved = [await p.textContent('.ptm-bar'), await box(p, '.ptm-bar'), await text(p)];
  await p.keyboard.press('Control+Shift+K'); out.menuOver = await p.evaluate(() => [...document.querySelectorAll('.ptm-menu [data-act]')].map(e => e.dataset.act)); await p.keyboard.press('Escape');
  await p.click('[data-act=take]'); await until(async () => !(await text(p)));
  out.taken = [await p.evaluate(() => T.n), await text(p)];
  await p.evaluate(() => { T.calls.length = 0; T.on({fresh: false}); T.out('again\x1b[6n\x1b[c\x1b]11;?\x07', true); });
  await until(async () => /again/.test(await text(p))); await wait(100);
  out.replayed = await calls(p, 'key');
  await wait(500); await p.evaluate(() => T.out('\x1b[6n')); out.asked = await until(async () => { const c = await calls(p, 'key'); return c.length && c; });
  await p.evaluate(() => T.out('\r\n\x1b[7minverse\x1b[0m')); await until(async () => /inverse/.test(await text(p)));
  out.inverse = await p.evaluate(() => { const e = [...document.querySelectorAll('.xterm-rows span')].find(x => /inverse/.test(x.textContent)), c = getComputedStyle(e); return [c.color, c.backgroundColor]; });

  p = await open('phone', { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  await p.evaluate(() => { T.on(); T.out('$ ', true); }); await until(async () => /\$/.test(await text(p)));
  out.keys = await box(p, '.ptm-kb'); out.comp = await box(p, '.ptm-comp');
  out.cursor = await until(() => p.evaluate(() => (document.querySelector('.xterm-rows .xterm-cursor') || {}).className));
  await p.touchscreen.tap(200, 300); await wait(80);
  out.focus = await p.evaluate(() => [document.activeElement.className, F]);
  await p.evaluate(() => { T.calls.length = 0; });
  await p.touchscreen.tap(30, 815); await wait(350); out.drawer = await box(p, '.ptm-drw');
  out.tools = await p.evaluate(() => getComputedStyle(document.querySelector('.ptm-drw [data-act=pick]').parentNode).borderWidth);
  await p.goBack(); await wait(150); out.back = [await box(p, '.ptm-drw'), p.url(), await box(p, '.ptm-comp')];
  await p.touchscreen.tap(30, 815); await wait(350); await p.evaluate(() => 0);
  const c = await box(p, '[data-act=ctrl]'); await p.touchscreen.tap(c[0] + c[2] / 2, c[1] + c[3] / 2); await wait(100);
  const d = await p.context().newCDPSession(p);
  await d.send('Input.imeSetComposition', { text: 'ㅊ', selectionStart: 1, selectionEnd: 1 }); await wait(80);
  out.ctrl = [await calls(p, 'key'), await p.inputValue('.ptm-in')];
  await p.keyboard.type('ls'); await p.keyboard.press('Enter'); await wait(80); out.sent = (await calls(p, 'key')).flat().join('');
"""

# 리뷰 고침 1 — 번호는 W/task-6-fix1.md 의 것
FOCUS = r"""
  /* 1 — 시키지 않은 바뀜은 단추에 포커스를 안 준다. Tab 한 번이면 첫 단추다 */
  let p = await open('desk', wide); await p.keyboard.press('Space'); await p.keyboard.press('Enter'); await wait(300);
  out.first = [await at(p), p.url(), await n(p)]; await p.keyboard.press('Tab'); out.first.push(await at(p));
  await p.evaluate(() => { T.on(); T.out('$ ', true); }); await wait(100); await p.keyboard.type('git');
  await p.evaluate(() => T.c.emit('state', 'lost')); out.lost = [await at(p)];
  for (const k of ['Space', 'Space', 'Enter']) await p.keyboard.press(k);
  await wait(300); out.lost.push(await n(p), p.url(), (await calls(p, 'key')).flat().join(''));
  await p.keyboard.press('Tab'); out.lost.push(await at(p)); await p.keyboard.press('Space'); out.lost.push(await n(p), await at(p));
  await p.evaluate(() => T.on({fresh: false})); await reset(p); await p.keyboard.type('x'); out.again = [await at(p), (await calls(p, 'key')).flat().join('')];
  out.ends = {};
  for (const [name, m] of [['gone', null], ['moved', {t: 'taken', by: '갤럭시'}], ['full', {t: 'full', pc: 'beta', quiet: 90}], ['ended', {t: 'end', why: 'exit'}], ['idle', {t: 'end', why: 'idle'}],
      ['kept', {t: 'end', why: 'keep'}], ['long', {t: 'end', why: 'long'}], ['cut', {t: 'end', why: 'device'}], ['nopc', {t: 'fail', why: 'pc'}], ['nolaunch', {t: 'fail', why: 'launch'}], ['token', {t: 'fail', why: 'token'}]]) {
    await p.evaluate(() => T.on()); const was = await n(p); await stop(p, m); const a = [await at(p)];
    await p.keyboard.press('Space'); await p.keyboard.press('Enter'); await wait(20); a.push(await n(p) - was, p.url() === 'http://term.test/term?pc=lg');
    const st = await p.evaluate(() => document.querySelector('#term').dataset.st); await p.keyboard.press('Tab'); a.push(st, await at(p), await p.evaluate(() => document.querySelector('.ptm-bar button').textContent.replace('refresh', '').trim()));
    out.ends[name] = a;
  }
  await p.evaluate(() => T.on()); await p.evaluate(() => T.c.emit('msg', {t: 'soon', left: 200})); await reset(p); await p.keyboard.press('Space');
  out.soonKey = [await at(p), (await calls(p, 'key')).flat().join(''), await box(p, '.ptm-bar')];
  await p.keyboard.press('Control+Shift+K'); await p.click('[data-act=kill]'); out.kill = [await at(p)]; await p.keyboard.press('Space'); out.kill.push(await at(p), (await calls(p, 'end')).length);
  await stop(p, {t: 'end', why: 'off'}); out.off = [await at(p)]; await p.keyboard.press('Tab'); out.off.push(await at(p));
  p = await open('desk', wide, true); await wait(200); out.gate = [await at(p)]; await p.keyboard.press('Space'); await p.keyboard.press('Enter'); out.gate.push((await calls(p, 'self')).length);
  await p.keyboard.press('Tab'); out.gate.push(await at(p)); await p.keyboard.press('Space'); await wait(50); out.gate.push((await calls(p, 'self')).length);
  p = await open('desk', wide); await p.evaluate(() => T.on()); await stop(p, {t: 'end', why: 'device'}); await p.click('[data-act=repair]'); await wait(50); out.repair = await at(p);
"""
REPLAY = r"""
  /* 3 — 다시 그리는 글이 포커스 알림을 켜도 셸에 안 간다. 친 글과 그 뒤의 진짜 알림은 간다 */
  const p = await open('desk', wide); await p.evaluate(() => { T.on({fresh: false}); T.out('vim\x1b[?1004h', true); });
  await until(async () => /vim/.test(await text(p))); await p.evaluate(() => document.activeElement.blur()); await p.evaluate(() => document.querySelector('.xterm-helper-textarea').focus()); await p.keyboard.type('k');
  out.refocus = [(await calls(p, 'key')).flat()]; await wait(600); await reset(p); await p.evaluate(() => document.activeElement.blur()); await p.evaluate(() => document.querySelector('.xterm-helper-textarea').focus());
  out.refocus.push((await calls(p, 'key')).flat());
"""
HINT = r"""
  /* 4 — 좁은 창에서는 쉬는 안내만 감춘다 */
  const hint = () => p.evaluate(() => { const e = document.querySelector('[data-keys]'), r = e.getBoundingClientRect(), q = document.querySelector('.ptm-nm').getBoundingClientRect(), h = document.querySelector('.ptm-h').getBoundingClientRect();
    return [e.textContent, r.width > 0, r.width === 0 || (r.left >= q.right && r.right <= innerWidth && r.top >= h.top && r.bottom <= h.bottom && document.querySelector('[data-act=menu]').getBoundingClientRect().right <= innerWidth)]; });
  const p = await open('desk', wide); await p.evaluate(() => { T.on(); T.out('word', true); }); await until(async () => /word/.test(await text(p))); out.hint = { wide: await hint() };
  for (const w of [600, 390]) { await p.setViewportSize({ width: w, height: 700 }); await wait(80); out.hint['idle' + w] = await hint(); }
  for (const w of [600, 390]) {
    await p.setViewportSize({ width: w, height: 700 }); await wait(80);
    await p.click('[data-act=menu]'); await p.click('[data-act=m-ctrl]'); out.hint['ctrl' + w] = await hint(); await p.keyboard.press('Escape');
    await p.evaluate(() => { navigator.clipboard && (navigator.clipboard.readText = () => Promise.reject()); }); await p.click('[data-act=menu]'); await p.evaluate(() => { window.wdPopout = {open: () => null}; }); await p.click('[data-act=open]'); out.hint['note' + w] = await hint();
  }
  await wait(4100); out.hint.after = await hint();
"""
TOOK = r"""
  /* 7 — 넘겨받은 말은 그 이음에만 */
  const since = () => p.evaluate(() => document.querySelector('[data-since]').textContent.replace(/^.* 에 /, ''));
  const p = await open('desk', wide); await p.evaluate(() => T.on()); await stop(p, {t: 'taken', by: '갤럭시'}); await p.click('[data-act=take]'); await p.evaluate(() => T.on({fresh: false})); out.took = [await since()];
  await p.evaluate(() => { T.c.emit('state', 'lost'); T.on({fresh: false}); }); out.took.push(await since()); await p.keyboard.type('x'); out.took.push(await since());
  await stop(p, {t: 'taken', by: '갤럭시'}); await p.click('[data-act=take]'); await p.evaluate(() => T.on({fresh: false})); out.took.push(await since());
"""
ASK = r"""
  /* 6 — 그만둔 청함은 새 청함을 막지도, 건드리지도 않는다 */
  const opened = p => p.evaluate(() => { window.PAIR = {open: true, left: 200, left_tries: 3}; });
  const p = await open('ask', wide, true); await opened(p); await p.waitForSelector('[data-act=ask]'); await p.click('[data-act=ask]'); await p.evaluate(() => document.querySelector('[data-act=ask]').click());
  const gate = () => p.evaluate(() => [document.querySelector('#term').dataset.st, (document.querySelector('[data-gate]:not([hidden])') || {dataset: {}}).dataset.gate, (document.querySelector('[data-code]') || {}).textContent, (document.querySelector('[data-say]') || {}).textContent]);
  out.ask = [await p.evaluate(() => T.asks.length)]; await p.evaluate(() => T.asks[0].show('111222')); out.ask.push(await gate());
  await p.click('[data-act=unask]'); await p.click('[data-act=ask]'); out.ask.push(await p.evaluate(() => [T.asks.length, T.asks[0].sig.aborted, (T.asks[1] || {sig: {}}).sig.aborted]));
  await p.evaluate(() => T.asks[1] && T.asks[1].show('333444')); await p.evaluate(() => { T.asks[0].show('999999'); T.asks[0].ok('no'); }); await wait(50); out.ask.push(await gate());
  await p.evaluate(() => document.querySelector('[data-act=ask]').click()); out.ask.push(await p.evaluate(() => T.asks.length));
  await p.evaluate(() => T.asks[1] && T.asks[1].ok('no')); await wait(50); out.ask.push(await gate());
  await p.click('[data-act=ask]'); await p.evaluate(() => { const a = T.asks.at(-1); a.show('555666'); }); await p.click('[data-act=unask]'); await p.evaluate(() => T.asks.at(-1).bad({status: 0})); await wait(50); out.ask.push(await gate());
  await p.click('[data-act=ask]'); await p.evaluate(() => T.asks.at(-1).ok('ok')); await wait(50); out.ask.push((await gate())[0], await n(p));
"""
WHY = r"""
  /* 8 — 왜 닫혔나. 세 번을 정말 다 썼을 때만 그렇게 말한다 */
  const p = await open('ask', wide, true), pair = v => p.evaluate(v => { window.PAIR = v; }, v), tries = n => ({open: true, left: 200, left_tries: n}), shut = {open: false, left: 0, left_tries: 0};
  const said = () => p.evaluate(() => document.querySelector('[data-say]').textContent), button = () => p.evaluate(() => document.querySelector('[data-act=ask]').getClientRects().length > 0);
  const poll = async () => { await p.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await wait(50); };
  async function round(before, during, end){
    await pair(tries(before)); await poll(); await p.click('[data-act=ask]'); await pair(during); await p.evaluate(() => T.asks.at(-1).show('111222')); await wait(50);
    await pair(end); await p.evaluate(() => T.asks.at(-1).ok('no')); await wait(50); return said();
  }
  out.why = [await round(3, tries(2), shut), await round(1, tries(0), shut), await round(3, 'far', shut), await round(3, tries(2), tries(2)), await round(1, tries(0), tries(0))];
  /* 닫힌 말과 「누른다」가 함께 서지 않는다 — 답을 들은 그 자리에서 걷고, 다시 열리면 닫혔다는 말을 걷는다 */
  const panel = () => p.evaluate(() => document.querySelector('[data-wait]').textContent.replace(/\s+/g, ' '));
  await pair(tries(3)); await poll(); await p.click('[data-act=ask]'); await pair(tries(2)); await p.evaluate(() => T.asks.at(-1).show('111222')); await wait(50);
  await p.evaluate(() => { const was = wdTermWire.pairState; let n = 0; wdTermWire.pairState = () => n++ ? new Promise(() => {}) : Promise.resolve({open: false, left: 0, left_tries: 0}); T.asks.at(-1).ok('no'); setTimeout(() => { wdTermWire.pairState = was; }, 40); });
  await wait(20); out.both = [await said(), await panel(), await button()]; await wait(60); await pair(tries(3)); await poll(); out.both.push(await said(), await panel(), await button());

  /* 9 — 이 브라우저가 세 번을 다 썼으면 때를 말하고, 그때까지 누르라고 하지 않는다 */
  const shift = s => p.evaluate(s => { window.REAL = window.REAL || Date.now.bind(Date); Date.now = () => REAL() + s * 1000; }, s);
  const clock = s => p.evaluate(s => { const d = new Date(Math.ceil((Date.now() + s * 1000) / 60000) * 60000); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); }, s);
  await shift(1000); await pair(tries(3)); await poll(); await p.click('[data-act=ask]'); const due = [await clock(299), await clock(304)]; await p.evaluate(() => T.asks.at(-1).ok('wait')); await wait(50);
  out.blocked = [due, await said(), await panel(), await button()]; await poll(); out.blocked.push(await panel(), await button());
  await shift(1290); await poll(); out.blocked.push(await button()); await shift(1302); await poll(); out.blocked.push(await said(), await panel(), await button());
  for (const at of [2000, 2060, 2120]) { await shift(at); await round(3, tries(2), tries(2)); }
  await shift(2130); await p.click('[data-act=ask]'); await p.evaluate(() => T.asks.at(-1).ok('wait')); await wait(50); out.known = [await button()]; await shift(2303); await poll(); out.known.push(await button());      /* 이 창이 센 것이면 첫 것에서 5분 */
"""
# 리뷰 고침 1 의 5번과 2번 — 폰의 글 칸
PHONE = r"""
  const p = await open('phone', { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  await p.evaluate(() => { T.on(); T.out('$ ', true); }); await until(() => box(p, '.ptm-in'));
  const field = () => p.evaluate(() => { const i = document.querySelector('.ptm-in'); return [i.type, i.value]; }), echo = on => p.evaluate(on => T.c.emit('msg', {t: 'echo', on}), on);
  const sent = async () => { const s = (await calls(p, 'key')).flat().join(''); await p.evaluate(() => { T.calls.length = 0; }); return s; };
  const wipe = () => p.evaluate(() => { const i = document.querySelector('.ptm-in'); i.focus(); i.value = ''; i.dispatchEvent(new InputEvent('input', {bubbles: true})); });
  const tap = async (...acts) => { for (const a of acts) { await p.tap(`[data-act=${a}]`); await wait(350); } };
  const fill = s => p.evaluate(s => { const i = document.querySelector('.ptm-in'); i.focus(); i.value = s; i.dispatchEvent(new InputEvent('input', {bubbles: true})); }, s);
  const K = p.keyboard;

  /* 2 — 글 칸에 붙인 제어 글자. 글쇠 단추의 것은 그대로 간다 */
  await fill('a\x03b\x1b[201~c'); await K.press('Enter'); out.line = [await sent()];
  await fill('ls a\x04'); await p.tap('[data-key=Tab]'); out.line.push(await sent()); await p.tap('[data-key=C-c]'); await p.tap('[data-key=Esc]'); out.line.push(await sent());
  await fill('a\x03b\n\tc'); await K.press('Enter'); out.line.push(await sent()); await fill('\x03'); await K.press('Enter'); out.line.push(await sent());

  /* 5 — 손으로 가리고 펴면 글이 따라간다 */
  await p.tap('.ptm-in'); await K.type('hun'); await tap('drawer', 'mask'); out.hand = [await field()]; await K.type('ter'); await tap('drawer', 'mask'); out.hand.push(await field());
  await tap('drawer', 'mask'); await K.press('Enter'); await wait(50); out.hand.push(await sent(), await field());
  await K.type('secret'); await tap('drawer', 'mask'); await p.evaluate(() => { T.c.emit('state', 'lost'); T.on({fresh: false}); }); out.handLost = await field();      /* 가린 채 끊김 — 편 칸으로 안 샌다 */
  /* 저절로 가려지면 쓰던 글은 따로 남고, 비밀번호를 보낸 뒤 돌아온다 */
  await p.tap('.ptm-in'); await K.type('git st'); await echo(false); out.auto = [await field()]; await K.type('pw1'); await K.press('Enter'); out.auto.push(await sent(), await field()); await echo(true); out.auto.push(await field());
  await echo(false); await p.tap('.ptm-in'); await K.type('half'); await echo(true); out.auto.push(await field());      /* 안 보내고 풀림 */
  await echo(false); await tap('drawer'); out.toggle = [await p.evaluate(() => document.querySelector('[data-act=mask]').disabled)]; await p.evaluate(() => document.querySelector('[data-act=mask]').click()); await p.tap('.ptm-in'); await echo(true); out.toggle.push(await field());
  await wipe();
  /* 비밀번호의 앞을 먼저 쳤다 — 보낸 뒤 편 칸에 안 돌아온다 */
  await K.type('hun'); await echo(false); await K.type('hunter2'); await K.press('Enter'); await echo(true); out.head = [await field()]; await sent(); await wipe();
  /* Ctrl 뒤에는 그 칸의 앞 글 */
  await K.type('memo'); await echo(false); await K.type('pass'); await tap('drawer', 'ctrl'); await K.type('u'); out.ctrl = [await sent(), await field()]; await echo(true); out.ctrl.push(await field());
  await tap('drawer', 'ctrl'); await K.type('c'); out.ctrl.push(await sent(), await field());
  await tap('drawer', 'ctrl'); await echo(false); await K.type('d'); out.ctrl.push(await sent(), await field()); await echo(true); out.ctrl.push(await field()); await wipe();      /* 누르는 사이에 가려졌다 */

  /* 조합이 열린 채 */
  const d = await p.context().newCDPSession(p), ime = t => d.send('Input.imeSetComposition', { text: t, selectionStart: t.length, selectionEnd: t.length });
  await p.evaluate(() => { window.OPEN = false; window.LOG = []; const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value');
    addEventListener('compositionstart', () => { OPEN = true; }, true); addEventListener('compositionend', () => { OPEN = false; }, true);
    Object.defineProperty(HTMLTextAreaElement.prototype, 'value', {...set, set(v){ LOG.push(OPEN); set.set.call(this, v); }}); });
  const log = () => p.evaluate(() => { const l = LOG.slice(); LOG.length = 0; return l; });
  await K.type('echo '); await ime('하'); await tap('drawer', 'ctrl'); await ime('ㅊ'); await wait(50); out.ime = [await sent(), await field(), await log(), await at5()];
  await ime('ㄱ'); await d.send('Input.insertText', { text: '글' }); out.ime.push(await field()); await K.press('Enter'); out.ime.push(await sent(), await field()); await log();
  await ime('안'); await p.tap('.send'); await wait(50); out.imeSend = [await sent(), await field(), await log()]; await ime('녕'); await d.send('Input.insertText', { text: '녕' }); out.imeSend.push(await field()); await wipe(); await log();
  await ime('한'); await p.tap('[data-key=Tab]'); await wait(50); out.imeTab = [await sent(), await field(), await log()];
  async function at5(){ return p.evaluate(() => document.activeElement.className); }
"""
# 재리뷰에서 모은 작은 고침
REVIEW = r"""
  const p = await open('ask', wide, true);
  const pair = v => p.evaluate(v => { window.PAIR = v; }, v), some = {open: true, left: 200, left_tries: 3}, shut = {open: false, left: 0, left_tries: 0};
  const poll = async () => { await p.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await wait(50); };
  const reopen = async () => { await pair(shut); await poll(); await pair(some); await poll(); };
  const said = () => p.evaluate(() => document.querySelector('[data-say]').textContent);
  const press = act => p.evaluate(act => document.querySelector(`[data-act=${act}]`).click(), act);
  const last = (f, v) => p.evaluate(([f, v]) => T.asks.at(-1)[f](v), [f, v]);
  const gate = () => p.evaluate(() => [document.querySelector('#term').dataset.st, (document.querySelector('[data-gate]:not([hidden])') || {dataset: {}}).dataset.gate, document.querySelector('[data-code]').textContent]);

  /* 가 — 다시 열려도 닫힘이 아닌 말은 남는다 */
  await pair(some); await poll();
  out.kept = [];
  for (const e of [{status: 403}, {}]) { await press('ask'); await last('bad', e); await wait(50); await reopen(); out.kept.push(await said()); }
  await press('ask'); await last('show', '111222'); await wait(50); await pair(shut); await last('ok', 'no'); await wait(50); out.gone = [await said()]; await pair(some); await poll(); out.gone.push(await said());

  /* 라 — 막 친 글쇠가 있으면 단추 대신 그 칸이 포커스를 받는다 */
  await pair(shut); await poll(); await p.keyboard.press('a'); await pair(some); await poll(); out.typed = [await at(p)]; await p.keyboard.press('Tab'); out.typed.push(await at(p));
  await pair(shut); await poll(); await wait(2100); await pair(some); await poll(); out.calm = await at(p);

  /* 나 — 「그만」 직후에 온 ok. 새 청함이 있으면 건드리지 않고, 없으면 터미널을 연다 */
  await press('ask'); await last('show', '111222'); await press('unask'); await press('ask'); await last('show', '333444');
  await p.evaluate(() => T.asks.at(-2).ok('ok')); await wait(50); out.newer = [await gate(), await n(p)];
  await press('unask'); await last('ok', 'no'); await wait(50); out.lateNo = [await gate(), await n(p)];
  await press('ask'); await last('show', '555666'); await press('unask'); await last('ok', 'ok'); await wait(50); out.lateOk = [(await gate())[0], await n(p)];

  /* 다 — 폰의 Tab. 여러 줄은 붙여넣기로 간다 */
  const m = await open('phone', { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  await m.evaluate(() => { T.on(); T.out('\x1b[?2004h$ ', true); }); await until(() => box(m, '.ptm-in'));
  out.tab = [];
  for (const v of ['ls\npwd', 'ls a']) {
    await reset(m); await m.evaluate(v => { const i = document.querySelector('.ptm-in'); i.focus(); i.value = v; i.dispatchEvent(new InputEvent('input', {bubbles: true})); }, v);
    await m.tap('[data-key=Tab]'); out.tab.push((await calls(m, 'key')).flat().join(''), await m.evaluate(() => document.querySelector('.ptm-in').value));
  }
"""


@pytest.fixture(scope="module")
def reviewed(browse):
    return browse(REVIEW)


def test_reopening_clears_only_the_closed_words(reviewed):
    """사생활 보호 창의 안내와 「화면이 묵었다」는 받기가 다시 열려도 그대로 맞는 말이다."""
    assert "화면이 묵었다" in reviewed["kept"][0] and "사생활 보호 창" in reviewed["kept"][1]
    closed, after = reviewed["gone"]
    assert "닫혔다" in closed and after == "" and "error" not in reviewed


def test_ask_button_does_not_take_focus_from_typing(reviewed):
    assert reviewed["typed"] == ["gate", "숫자 받기"] and reviewed["calm"] == "숫자 받기"


def test_ok_after_stop_opens_the_terminal_but_not_over_a_newer_ask(reviewed):
    assert reviewed["newer"] == [["gate", "code", "333 444"], 0]
    assert reviewed["lateNo"] == [["gate", "pair", ""], 0]
    assert reviewed["lateOk"] == ["connecting", 1]


def test_phone_tab_pastes_many_lines(reviewed):
    assert reviewed["tab"] == ["\x1b[200~ls\rpwd\x1b[201~\t", "", "ls a\t", ""]


@pytest.fixture(scope="module")
def browse(tmp_path_factory):
    if not (os.path.isdir(PW) and shutil.which("node")):
        pytest.skip("Playwright·node 없음")
    d = tmp_path_factory.mktemp("term")
    for name, way, phone in (("desk", "near", False), ("phone", "near", True), ("ask", "domain", False)):
        doc = page(way, phone=phone)
        (d / f"{name}.html").write_text(doc, encoding="utf-8")
    for url in re.findall(r'(?:src|href)="[^"]*?/([\w.-]+\.(?:js|css))"', doc):
        (d / url).write_bytes(ui.shell_asset(url)[0])
    (d / ui.TERMWIRE_JS_URL.rsplit("/", 1)[1]).write_text(WIRE, encoding="utf-8")

    def go(scenes):
        run = d / "r.cjs"
        run.write_text(f"const PW = {json.dumps(PW)}, DIR = {json.dumps(str(d))};{HEAD}{scenes}{TAIL}", encoding="utf-8")
        got = subprocess.run(["node", str(run)], capture_output=True, text=True, timeout=120)
        assert got.returncode == 0, got.stderr
        return json.loads(got.stdout)
    return go


@pytest.fixture(scope="module")
def seen(browse):
    return browse(SCENES)


@pytest.fixture(scope="module")
def fixed(browse):
    return browse(FOCUS)


@pytest.fixture(scope="module")
def typed(browse):
    return browse(PHONE)


def test_terminal_fills_the_window(seen):
    """셸 CSS 의 본문 여백과 폭 상한이 걸리면 창 가운데에 1200px 칸이 선다."""
    assert "error" not in seen and seen["full"] == [0, 0, 1280, 800]


def test_bar_is_on_the_screen(seen):
    """아래 띠의 표지가 따로 창 부품(`popout.js`)의 `[data-dock]` 과 같아 늘 감춰졌었다."""
    assert seen["moved"][0].count("여기로 가져오기") == 1 and seen["moved"][1][3] >= 56 and sum(seen["moved"][1][1::2]) == 800


def test_notice_does_not_call_itself_off(seen):
    """예고의 띠가 터미널을 줄일 때 크기를 보내면 셸이 줄을 다시 그리고, 그 글이 예고를 푼다 — 안 쓰는 셸이 영영 안 닫힌다."""
    assert seen["soonBar"][3] >= 56 and seen["soonHost"][3] < seen["host"][3] and seen["soonSize"] == []
    assert seen["calledOff"] == [None, seen["host"], []]


def test_take_back_clears_at_once_and_auto_reconnect_does_not(seen):
    assert "old-text" in seen["afterLost"] and "old-text" in seen["moved"][2]
    assert seen["taken"] == [2, ""]


def test_replayed_questions_get_no_answer(seen):
    assert seen["replayed"] == [] and re.fullmatch(r"\x1b\[\d+;\d+R", seen["asked"][0][0])


def test_inverse_text_is_readable(seen):
    fg, bg = (["#%02x%02x%02x" % tuple(map(int, re.findall(r"\d+", c)[:3]))][0] for c in seen["inverse"])
    assert _contrast(fg, bg) >= 12


def test_phone_keys_field_cursor_and_focus(seen):
    assert seen["keys"][2:] == [390, 45] and sum(seen["comp"][1::2]) == 844
    assert "xterm-cursor-block" in seen["cursor"] and seen["focus"][0] == "ptm-in"
    assert not [c for c in seen["focus"][1] if "xterm" in c]          # 잠깐이라도 받으면 폰 자판이 들썩인다


def test_browser_without_a_key_never_attaches(seen):
    assert seen["nodev"] == [[0, "gate"], [0, 0, 0, 0], "pair"]


def test_menu_after_the_shell_is_gone(seen):
    """셸이 없으면 셸에 하는 줄도 없다. 다른 PC 로는 갈 수 있다."""
    assert seen["menuOver"] == ["open", "m-copy", "fz+", "fz-", "leave"]


def test_phone_back_shuts_only_the_drawer(seen):
    assert seen["drawer"][3] > 200 and seen["tools"] == "0px"
    assert seen["back"] == [None, "http://term.test/term?pc=lg", seen["comp"]]


def test_phone_ctrl_takes_one_hangul_key(seen):
    assert seen["ctrl"] == [[["\x03"]], ""] and seen["sent"].endswith("ls\r") and "ㅊ" not in seen["sent"]


# ── 리뷰 고침 1 ─────────────────────────────────────────────────────────────

HERE_URL = "http://term.test/term?pc=lg"


def test_typing_through_a_change_presses_nothing(fixed):
    """치던 글의 빈칸과 Enter 가 새로 뜬 띠의 단추를 누르면 화면이 지워지거나 셸을 뺏거나 새 셸이 열린다."""
    assert fixed["first"] == ["foot", HERE_URL, 1, "그만두기"]
    assert fixed["lost"] == ["foot", 1, HERE_URL, "git", "지금 다시 잇기", 2, "foot"]      # Tab 으로 찾아가면 눌린다
    assert fixed["again"] == ["xterm-helper-textarea", "x"]
    states = {"gone": "gone", "moved": "moved", "full": "full", "ended": "ended", "idle": "idle", "kept": "kept", "long": "long", "cut": "cut",
              "nopc": "nopc", "nolaunch": "nolaunch", "token": "token"}
    assert {k: v[:4] for k, v in fixed["ends"].items()} == {k: ["foot", 0, True, v] for k, v in states.items()}
    assert all(v[4] == v[5] for v in fixed["ends"].values())                            # Tab 한 번이면 첫 단추
    assert "error" not in fixed


def test_notice_and_kill_keep_their_focus(fixed):
    assert fixed["soonKey"] == ["xterm-helper-textarea", " ", None]                       # 아무 글쇠나 예고를 푼다(판단 15)
    assert fixed["kill"] == ["그만", "xterm-helper-textarea", 0]


def test_permission_screen_takes_focus_only_after_a_press(fixed):
    assert fixed["gate"] == ["gate", 0, "이 기기 허락", 1] and fixed["off"] == ["gate", "설정에서 켜기"]
    assert fixed["repair"] == "이 기기 허락"


def test_replayed_focus_report_is_not_typed(browse):
    got = browse(REPLAY)
    during, later = got["refocus"]
    assert during == ["k"] and later == ["\x1b[O", "\x1b[I"]
    assert "error" not in got


def test_narrow_window_hides_only_the_idle_hint(browse):
    got = browse(HINT)
    hint = got["hint"]
    assert hint["wide"][1] and [hint[k][1] for k in ("idle600", "idle390", "after")] == [False] * 3
    for w in ("600", "390"):
        assert hint["ctrl" + w] == ["Ctrl 과 보낼 글자를 누른다 · Esc 로 그만", True, True]
        assert hint["note" + w] == ["브라우저가 새 창을 막았다", True, True]
    assert "error" not in got


def test_took_over_is_said_once(browse):
    got = browse(TOOK)
    assert got["took"] == ["연 셸을 넘겨받았다", "연 셸을 이었다", "", "연 셸을 넘겨받았다"]
    assert "error" not in got


def test_cancelled_ask_does_not_block_or_touch_the_next(browse):
    got = browse(ASK)
    one, shown, after, second, still, failed, quiet, st, n = got["ask"]
    assert one == 1 and shown[1:3] == ["code", "111 222"]                                # 두 번 눌러도 청함은 하나
    assert after == [2, True, False] and second[1:3] == ["code", "333 444"] and still == 2
    assert failed[1] == "pair" and "숫자가 달라" in failed[3]
    assert quiet[1] == "pair" and quiet[3] == ""                                        # 그만둔 것의 오류는 말하지 않는다
    assert (st, n) == ("connecting", 1)
    assert "error" not in got


@pytest.fixture(scope="module")
def why(browse):
    return browse(WHY)


def test_closed_ask_names_the_real_reason(why):
    """허락하는 쪽이 그만둔 것을 「세 번을 다 썼다」고 하면 사람이 틀린 까닭을 찾는다. 남은 청함을 못 물었으면 둘 다에 맞는 말을 한다."""
    other, spent, unknown, bad, last = why["why"]
    assert "허락하는 쪽에서 닫혔다" in other and "세 번" not in other
    assert "세 번을 다 써서" in spent and "세 번을 다 써서" in last
    assert "1번이 닫혔다" in unknown and "세 번" not in unknown and "숫자가 달라" in bad


def test_closed_and_press_never_stand_together(why):
    said, panel, button, said2, panel2, button2 = why["both"]
    assert "닫혔다" in said and "기다리는 중" in panel and not button
    assert said2 == "" and "「숫자 받기」를 누른다" in panel2 and button2


def test_waiting_browser_is_told_when_not_what_to_press(why):
    due, said, panel, button, panel2, button2, early, after, open_, shown = why["blocked"]
    assert any(t + " 부터 다시 받을 수 있다" in said for t in due) and "누른다" not in said + panel + panel2
    assert (button, button2, early) == (False, False, False)
    assert after == "" and "「숫자 받기」를 누른다" in open_ and shown
    assert why["known"] == [False, True] and "error" not in why


def test_phone_line_is_cleaned_but_keys_are_not(typed):
    assert typed["line"] == ["ab[201~c\r", "ls a\t", "\x03\x1b", "ab\r\tc\r", "\r"]


def test_hand_mask_carries_the_text(typed):
    assert typed["hand"] == [["password", "hun"], ["textarea", "hunter"], "hunter\r", ["textarea", ""]]
    assert typed["handLost"] == ["textarea", ""]


def test_password_and_draft_stay_apart(typed):
    draft = ["textarea", "git st"]
    assert typed["auto"] == [["password", ""], "pw1\r", ["password", ""], draft, draft]
    assert typed["toggle"] == [True, draft]
    assert typed["head"] == [["textarea", ""]]


def test_ctrl_gives_back_the_same_field(typed):
    assert typed["ctrl"] == ["\x15", ["password", "pass"], ["textarea", "memo"], "\x03", ["textarea", "memo"], "\x04", ["password", ""], ["textarea", "memo"]]


def test_open_composition_is_ended_first(typed):
    """조합이 열린 채 칸을 덮어쓰면 입력기가 그 글자를 또 넣거나 앞 글자를 잃는다."""
    key, field, log, focus, after, sent, empty = typed["ime"]
    assert (key, field, focus) == ("\x03", ["textarea", "echo 하"], "ptm-in") and True not in log
    assert (after, sent, empty) == (["textarea", "echo 하글"], "echo 하글\r", ["textarea", ""])
    assert typed["imeSend"][:2] == ["안\r", ["textarea", ""]] and True not in typed["imeSend"][2] and typed["imeSend"][3] == ["textarea", "녕"]
    assert typed["imeTab"][:2] == ["한\t", ["textarea", ""]] and True not in typed["imeTab"][2]
    assert "error" not in typed
