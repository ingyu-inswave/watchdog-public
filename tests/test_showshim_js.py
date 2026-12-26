"""web/showshim.js — 격리 문서 안의 대역 스크립트(이슈 #20059 판 2 Task 6, 설계 4.6).

브라우저 장면 하나: 쪽 `http://t/F/doc` 를 `Content-Security-Policy: sandbox allow-scripts allow-forms` 로 내서(격리 — 쿠키·저장소가
던지는 opaque origin) `window.__SHOW__` 와 대역을 싣고, 나머지 요청은 (메서드, 호스트, 경로, 머리, 본문, 갈래)를 적고 빈 200 으로
답한다. 바깥 서버에는 닿지 않는다(모두 `ctx.route` 안). Playwright·node 가 없으면 건너뛴다."""
import json
import os
import subprocess

from test_decpanel_js import PW, needs_browser

import config
import showproxy
import ui

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
import http from 'http';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const out = {};
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(f, n = 100) { for (let i = 0; i < n && !f(); i++) await wait(50); }
const log = [];
const CORS = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' };
const DOC = { 'content-type': 'text/html; charset=utf-8', 'content-security-policy': 'sandbox allow-scripts allow-forms' };
/* Playwright 는 가로채 낸 302 의 다음 요청을 가로채지 않는다 — 그 요청만 이 머신의 127.0.0.1:0 시험 서버로 간다(호스트 `t`
   를 그리로 돌린다). 쪽(`/F/home`)을 CORS 와 함께 낸다. 사설 주소 막기(PNA)는 이 돌림 탓에만 걸리므로 끈다 — 실제로는
   문서와 콘솔이 같은 바깥 호스트다 */
const srv = http.createServer((q, s) => { log.push({ method: q.method, host: 'net', path: q.url, type: 'net', headers: q.headers, body: '' });
  s.writeHead(200, { ...CORS, ...DOC }); s.end(P.doc); });
await new Promise((ok) => srv.listen(0, '127.0.0.1', ok));
const b = await chromium.launch({ args: [`--host-resolver-rules=MAP t 127.0.0.1:${srv.address().port}`,
  '--disable-features=BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights,LocalNetworkAccessChecks'] });
const ctx = await b.newContext();
await ctx.route('**/*', async (route) => {
  const req = route.request(), u = new URL(req.url());
  log.push({ method: req.method(), host: u.host, path: u.pathname, type: req.resourceType(),
             headers: await req.allHeaders(), body: req.postData() || '' });
  if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: CORS });
  if (u.host === 't' && (u.pathname === '/F/doc' || u.pathname === '/F/home'))
    return route.fulfill({ status: 200, headers: DOC, body: P.doc });
  if (u.pathname === '/F/login') return route.fulfill({ status: 302, headers: { ...CORS, location: '/F/home' } });
  if (u.pathname === '/F/login2')
    return route.fulfill({ status: 200, headers: { ...CORS, 'content-type': 'text/html; charset=utf-8' }, body: P.written });
  if (u.pathname === '/F/e')
    return route.fulfill({ status: 200, headers: { ...CORS, 'content-type': 'text/event-stream' }, body: 'retry: 600000\n\n' });
  return route.fulfill({ status: 200, headers: CORS, body: '' });
});
const since = (i, f) => log.slice(i).filter(f);
const states = (i) => since(i, (r) => r.method === 'POST' && r.path === '/F/__show/state');
try {
  const page = await ctx.newPage();
  await page.goto('http://t/F/doc');
  /* 저장소·쿠키 흉내 — 격리 문서라 원본 쿠키 읽기는 던진다 */
  out.store = await page.evaluate(() => {
    const r = { origin: self.origin };
    try { Object.getOwnPropertyDescriptor(Document.prototype, 'cookie').get.call(document); r.rawCookie = 'ok'; }
    catch (e) { r.rawCookie = 'threw'; }
    r.a = localStorage.getItem('a'); r.aProp = localStorage.a; r.len = localStorage.length;
    try { sessionStorage.setItem('t', 'v'); r.setOk = true; } catch (e) { r.setOk = String(e); }
    r.t = sessionStorage.getItem('t'); r.key0 = sessionStorage.key(0); r.missing = sessionStorage.getItem('zz');
    localStorage.b = '2'; r.keys = Object.keys(localStorage).sort();
    r.cookie0 = document.cookie;
    document.cookie = 'Y=2; Path=/';
    r.cookie1 = document.cookie;
    document.cookie = 'X=; Max-Age=0';
    r.cookie2 = document.cookie;
    return r;
  });
  /* 사이에 바뀐 것 — 700ms 묶어 한 번(fetch keepalive) */
  const s0 = 0;
  await until(() => states(s0).length >= 1);
  await wait(900);
  out.batched = states(s0).map((r) => ({ type: r.type, body: JSON.parse(r.body) }));
  /* 주소·메서드 바꾸기 */
  const m0 = log.length;
  out.net = await page.evaluate(async () => {
    const r = {};
    const st = (p) => p.then((x) => x.status, (e) => 'err');
    r.put = await st(fetch('/api/x', { method: 'PUT', headers: { 'X-App': '1' } }));
    r.up = await st(fetch('http://up:1/q?z=1'));
    await st(fetch('https://other/x'));
    await st(fetch('/F/already'));
    await st(fetch(new Request('/api/req', { method: 'DELETE' })));
    await new Promise((ok) => { const x = new XMLHttpRequest(); x.open('PATCH', '/api/xhr'); x.onloadend = ok; x.send('p'); });
    const es = new EventSource('/e'); r.esUrl = es.url; r.esIs = es instanceof EventSource;
    const img = new Image(); img.src = '/a.png'; r.imgSrc = img.getAttribute('src');
    const d = document.createElement('div');
    d.innerHTML = '<img src="/b.png"><a href="/F/c">c</a><a href="//cdn/x">x</a><img src=\'http://up:1/d.png\'>';
    document.body.appendChild(d);
    r.inner = d.innerHTML;
    const a = document.createElement('a'); a.setAttribute('href', '/s'); r.setAttr = a.getAttribute('href');
    a.setAttribute('title', '/s'); r.title = a.getAttribute('title');
    window.__es = es;
    return r;
  });
  await until(() => ['/F/e', '/F/a.png', '/F/b.png', '/F/d.png'].every((p) => since(m0, (r) => r.path === p).length));
  await page.evaluate(() => window.__es.close());
  const req = (p) => since(m0, (r) => r.path === p && r.method !== 'OPTIONS').map((r) => ({
    method: r.method, host: r.host, show: r.headers['x-show-method'] || null, app: r.headers['x-app'] || null, body: r.body }));
  out.reqs = {};
  for (const p of ['/F/api/x', '/F/q', '/x', '/F/already', '/F/F/already', '/F/api/req', '/F/api/xhr', '/F/e', '/F/a.png',
                   '/F/b.png', '/F/d.png', '/api/x'])
    out.reqs[p] = req(p);
  /* 떠나기 직전 — 같은 일 안에서 바꾸고 새로고침하면 700ms 묶음이 돌 틈이 없다 → 비콘 하나 */
  await wait(900);
  const b0 = log.length;
  await page.evaluate(() => { sessionStorage.setItem('t', 'w'); document.cookie = 'Z=3'; location.reload(); }).catch(() => 0);
  await page.waitForLoadState('load');
  await until(() => states(b0).length >= 1);
  await wait(1000);
  out.beacon = states(b0).map((r) => ({ type: r.type, body: JSON.parse(r.body) }));
  /* 비우기는 있던 키마다 지우기, 비콘 몫(64 KiB)을 넘는 묶음은 keepalive 없는 POST 로 그대로 간다 */
  const c0 = log.length;
  await page.evaluate(() => { localStorage.clear(); localStorage.setItem('big', 'x'.repeat(70000)); });
  await until(() => states(c0).length >= 1);
  await wait(900);
  out.big = states(c0).map((r) => { const j = JSON.parse(r.body);
    return { type: r.type, del: j.local.del, bigLen: (j.local.set.big || '').length, keys: Object.keys(j).sort() }; });
  /* 폼 POST — 막고 fetch, 넘어가면 그 주소로 */
  const f0 = log.length;
  await page.evaluate(() => { const f = document.createElement('form'); f.method = 'post'; f.setAttribute('action', '/login');
    f.innerHTML = '<input name="u" value="a b"><button name="go" value="1">go</button>';
    document.body.appendChild(f); f.querySelector('button').click(); });
  await page.waitForURL('http://t/F/home');
  out.form = since(f0, (r) => r.path === '/F/login' || r.path === '/login').map((r) => ({
    method: r.method, path: r.path, type: r.type, body: r.body, ctype: r.headers['content-type'] || '' }));
  out.homeNav = since(f0, (r) => r.path === '/F/home').map((r) => r.type);
  /* 폼 POST — 넘어가지 않으면 받은 글로 문서를 갈아 쓴다(대역은 그대로 산다) */
  const g0 = log.length;
  await page.evaluate(() => { const f = document.createElement('form'); f.setAttribute('method', 'POST');
    f.setAttribute('action', '/login2'); f.innerHTML = '<input name="k" value="v">';
    document.body.appendChild(f); f.requestSubmit(); });
  await page.waitForSelector('#done');
  await until(() => since(g0, (r) => r.path === '/F/c.png').length >= 1);
  out.written = await page.evaluate(() => ({ url: location.pathname, html: document.getElementById('done').outerHTML,
    a: localStorage.getItem('a') }));
  out.form2 = since(g0, (r) => r.path === '/F/login2').map((r) => ({ method: r.method, type: r.type, body: r.body }));
  /* 갈아 쓴 문서도 떠날 때 비콘을 보낸다(document.open 이 지운 듣기를 다시 단다) */
  const h0 = log.length;
  await page.evaluate(() => { localStorage.setItem('w', '1'); location.reload(); }).catch(() => 0);
  await page.waitForLoadState('load');
  await until(() => states(h0).length >= 1);
  out.writtenBeacon = states(h0).map((r) => JSON.parse(r.body).local);
  await ctx.close();
} finally {
  await b.close();
  srv.close();
}
console.log(JSON.stringify(out));
"""


def _doc():
    cfg = {"front": "/F", "origin": "http://up:1", "state": "/F/__show/state",
           "local": {"a": "1"}, "session": {}, "cookie": "X=1"}
    return ("<!doctype html><html><head><meta charset=\"utf-8\">"
            f"<script>window.__SHOW__={json.dumps(cfg)};</script><script>{ui.SHOWSHIM_JS}</script>"
            "</head><body><p>doc</p></body></html>")


def test_shim_has_no_closing_script_tag():
    """대역은 `<script>` 안에 글 그대로 들어간다 — `</script` 가 있으면 태그가 거기서 닫힌다."""
    assert "</script" not in str(ui.SHOWSHIM_JS).lower()


@needs_browser
def test_shim_in_a_sandboxed_document(tmp_path):
    (tmp_path / "p.json").write_text(json.dumps({
        "doc": _doc(), "written": '<p id="done">ok <img src="/c.png"></p>'}), encoding="utf-8")
    js = tmp_path / "shim.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-3000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])

    st = out["store"]
    assert st["origin"] == "null" and st["rawCookie"] == "threw"      # 정말 격리 문서다
    assert st["a"] == "1" and st["aProp"] == "1" and st["len"] == 1
    assert st["setOk"] is True and st["t"] == "v" and st["key0"] == "t" and st["missing"] is None
    assert st["keys"] == ["a", "b"]
    assert st["cookie0"] == "X=1"
    assert st["cookie1"] == "X=1; Y=2"
    assert st["cookie2"] == "Y=2"

    # 바뀐 것 여럿이 700ms 묶음 하나로 갔다
    assert len(out["batched"]) == 1, out["batched"]
    assert out["batched"][0]["type"] == "fetch"
    sent = out["batched"][0]["body"]                                   # 바뀐 키만(받은 `a` 는 안 보낸다)
    assert sent["local"] == {"set": {"b": "2"}, "del": []} and sent["session"] == {"set": {"t": "v"}, "del": []}
    assert sent["cookies"] == ["Y=2; Path=/", "X=; Max-Age=0"]

    r = out["reqs"]
    assert r["/F/api/x"] == [{"method": "POST", "host": "t", "show": "PUT", "app": "1", "body": ""}]
    assert r["/api/x"] == []
    assert [x["method"] for x in r["/F/q"]] == ["GET"]
    assert [x["host"] for x in r["/x"]] == ["other"]                  # 다른 호스트는 바꾸지 않는다
    assert len(r["/F/already"]) == 1 and r["/F/F/already"] == []     # 이미 앞부분 아래면 그대로
    assert [(x["method"], x["show"]) for x in r["/F/api/req"]] == [("POST", "DELETE")]
    assert [(x["method"], x["show"], x["body"]) for x in r["/F/api/xhr"]] == [("POST", "PATCH", "p")]
    for p in ("/F/e", "/F/a.png", "/F/b.png", "/F/d.png"):
        assert r[p] and all(x["host"] == "t" for x in r[p]), p
    net = out["net"]
    assert net["esUrl"] == "http://t/F/e" and net["esIs"] is True
    assert net["imgSrc"] == "/F/a.png"
    assert net["inner"] == ('<img src="/F/b.png"><a href="/F/c">c</a><a href="//cdn/x">x</a>'
                            '<img src="/F/d.png">')
    assert net["setAttr"] == "/F/s" and net["title"] == "/s"

    # 새로고침 직전 비콘 하나 — 묶음 타이머가 돌기 전이다
    assert len(out["beacon"]) == 1, out["beacon"]
    beacon = out["beacon"][0]
    assert beacon["type"] == "ping"                                    # navigator.sendBeacon
    assert beacon["body"] == {"session": {"set": {"t": "w"}, "del": []}, "cookies": ["Z=3"]}
    assert out["big"] == [{"type": "fetch", "del": ["a"], "bigLen": 70000, "keys": ["cookies", "local"]}]

    # 폼 POST 는 fetch 로 갔고(문서 이동이 아니다) 넘어간 주소로 옮겨 갔다
    assert out["form"] == [{"method": "POST", "path": "/F/login", "type": "fetch", "body": "u=a+b&go=1",
                            "ctype": "application/x-www-form-urlencoded;charset=UTF-8"}]
    assert "document" in out["homeNav"]
    assert out["form2"] == [{"method": "POST", "type": "fetch", "body": "k=v"}]
    w = out["written"]
    assert w["url"] == "/F/home" and 'src="/F/c.png"' in w["html"] and w["a"] == "1"
    assert out["writtenBeacon"] == [{"set": {"w": "1"}, "del": []}]


# ── 판 2 Task 11 — 실제 개발 슬롯에서 본 결함(앞부분 두 번 붙이기·스크립트가 넣은 CSS 그림)과 사외 길의 Authorization ──────

_JS_SLOT = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const CORS = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' };
const DOC = { 'content-type': 'text/html; charset=utf-8', 'content-security-policy': 'sandbox allow-scripts allow-forms' };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const log = [];
const b = await chromium.launch();
const ctx = await b.newContext();
await ctx.route('**/*', async (route) => {
  const req = route.request(), u = new URL(req.url());
  log.push({ method: req.method(), host: u.host, path: u.pathname, headers: await req.allHeaders() });
  if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: CORS });
  if (u.pathname === P.front + '/doc') return route.fulfill({ status: 200, headers: DOC, body: P.doc });
  return route.fulfill({ status: 200, headers: CORS, body: '' });
});
const out = {};
try {
  const page = await ctx.newPage();
  await page.goto('http://t' + P.front + '/doc');
  out.got = await page.evaluate(async (F) => {
    /* WebSquare 가 쓰는 꼴 — 위치 인자를 무시하는 startsWith 갈음 */
    String.prototype.startsWith = function (t) { return this.substring(0, t.length) == t; };
    const r = {};
    const st = (p) => p.then((x) => x.status, () => 'err');
    await st(fetch(location.origin + F + '/a1'));                       /* 이미 앞부분 아래인 절대 URL */
    await st(fetch(F.replace('~', '%7E') + '/a2'));                      /* ~ 가 퍼센트 꼴 */
    const s = document.createElement('script'); s.src = location.origin + F + '/a3.js'; r.script = s.getAttribute('src');
    const d = document.createElement('div');
    d.innerHTML = '<img src="' + location.origin + F + '/a4.png"><img src="' + F + '/a5.png"><img src="/a9.png">';
    r.inner = d.innerHTML;
    /* 스크립트가 넣은 <style> — 절대 주소 url() 과 @import 를 앞부분으로 */
    const css = document.createElement('style');
    css.textContent = '@import "/a7.css"; .lg{width:9px;height:9px;background-image:url("/a6.png")} .ok{background:url(' + F + '/a8.png)}';
    r.css = css.textContent;
    document.head.appendChild(css);
    const lg = document.createElement('div'); lg.className = 'lg'; document.body.appendChild(lg);
    /* Authorization — 팀 서버가 지우는 머리라 X-Show-Authorization 으로 옮겨 싣는다 */
    await st(fetch('/au1', { headers: { Authorization: 'Bearer o1', 'X-App': '1' } }));
    await st(fetch('/au2', { method: 'PUT', headers: new Headers({ authorization: 'Bearer o2' }) }));
    await st(fetch('/au3', { headers: [['Authorization', 'Bearer o3']] }));
    await st(fetch(new Request('/au4', { headers: { Authorization: 'Bearer o4' } })));
    await new Promise((ok) => { const x = new XMLHttpRequest(); x.open('GET', '/au5'); x.setRequestHeader('Authorization', 'Bearer o5');
      x.onloadend = ok; x.send(); });
    return r;
  }, P.front);
  for (let i = 0; i < 60 && !log.some((r) => r.path === P.front + '/a6.png'); i++) await wait(50);
  await wait(200);
  out.paths = log.filter((r) => r.method !== 'OPTIONS').map((r) => r.path);
  out.auth = {};
  for (const r of log) {
    const m = r.path.match(/\/au(\d)$/);
    if (m && r.method !== 'OPTIONS')
      out.auth[m[1]] = { path: r.path, show: r.headers['x-show-authorization'] || null, auth: r.headers['authorization'] || null,
                         app: r.headers['x-app'] || null, method: r.method, tunnel: r.headers['x-show-method'] || null };
  }
} finally {
  await b.close();
}
console.log(JSON.stringify(out));
"""


@needs_browser
def test_shim_slot_defects_and_authorization(tmp_path):
    """실제 개발 슬롯(WebSquare)에서 본 셋 — ① 위치 인자를 무시하는 `startsWith` 갈음 아래서도 이미 앞부분 아래인 주소
    (`origin` 꼴·`%7E` 꼴·innerHTML 속)를 다시 붙이지 않는다 ② 스크립트가 `<style>.textContent` 로 넣은 `url(/…)`·`@import`
    를 앞부분으로 ③ `Authorization` 은 `X-Show-Authorization` 으로 옮긴다(팀 서버가 Authorization 을 지운다)."""
    front = "/c/~0123/show/k1"
    cfg = {"front": front, "origin": "http://up:1", "state": front + "/__show/state", "local": {}, "session": {}, "cookie": ""}
    doc = ("<!doctype html><html><head><meta charset=\"utf-8\">"
           f"<script>window.__SHOW__={json.dumps(cfg)};</script><script>{ui.SHOWSHIM_JS}</script>"
           "</head><body><p>doc</p></body></html>")
    (tmp_path / "p.json").write_text(json.dumps({"doc": doc, "front": front}), encoding="utf-8")
    js = tmp_path / "slot.mjs"
    js.write_text(_JS_SLOT.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-3000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])

    paths = out["paths"]
    assert not any(x.count("/show/k1") > 1 for x in paths), paths            # 앞부분을 두 번 붙이지 않았다
    assert front + "/a1" in paths
    assert any(x.replace("%7E", "~") == front + "/a2" for x in paths), paths
    got = out["got"]
    assert got["script"] == "http://t" + front + "/a3.js"
    assert got["inner"] == (f'<img src="http://t{front}/a4.png"><img src="{front}/a5.png"><img src="{front}/a9.png">')
    assert got["css"] == (f'@import "{front}/a7.css"; .lg{{width:9px;height:9px;background-image:url("{front}/a6.png")}}'
                          f' .ok{{background:url({front}/a8.png)}}')
    assert front + "/a6.png" in paths and "/a6.png" not in paths               # 그림은 앞부분으로 갔다

    a = out["auth"]
    assert sorted(a) == ["1", "2", "3", "4", "5"], a
    for n, v in a.items():
        assert v["path"] == f"{front}/au{n}", v
        assert v["show"] == f"Bearer o{n}" and v["auth"] is None, v
    assert a["1"]["app"] == "1"
    assert a["2"]["method"] == "POST" and a["2"]["tunnel"] == "PUT"


_JS_FAR = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch(), out = [];
try {
  for (const d of P.docs) {
    const page = await (await b.newContext()).newPage();
    await page.route('**/*', (r) => r.fulfill({ status: 200, body: r.request().url() === d.at ? d.doc : '',
      headers: { 'content-type': 'text/html; charset=utf-8', 'content-security-policy': 'sandbox allow-scripts' } }));
    await page.goto(d.at);
    out.push(await page.evaluate((urls) => urls.map((u) => {
      const a = document.createElement('a'), box = document.createElement('div'), css = document.createElement('style');
      a.setAttribute('href', u);
      const once = a.getAttribute('href');
      a.setAttribute('href', once);
      box.innerHTML = `<a href="${u}">x</a>`;
      box.innerHTML = box.innerHTML;
      css.textContent = `a{background:url("${u}")}`;
      return [once, a.getAttribute('href'), box.firstChild.getAttribute('href'), css.textContent.slice(18, -3)];
    }), d.urls));
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_a_far_apps_addresses_go_where_the_proxy_sends_them(tmp_path, monkeypatch):
    """다른 PC 의 앱이 스크립트로 지은 주소(이슈 #20676) — 응답을 바꾸는 `showproxy._Far` 와 같은 곳으로 가고, 두 번 바꿔도 같다."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://127.0.0.1:8097")
    row, front = {"pc": "w1", "target": "http://192.0.2.7:5173"}, "/c/x/show/k1"
    hosts = ("127.0.0.1", "localhost", "LocalHost", "a.localhost", "0.0.0.0", "[::1]", "192.0.2.7", "me@localhost", "192.0.2.8", "localhost.example.com", "127.1", "0", "2130706433", "00")
    urls = [f"{lead}//{host}{port}{rest}" for lead in ("http:", "https:", "") for host in hosts
            for port in (":5173", ":9000", ":8097", "") for rest in ("", "/a?b=1", "?c")]
    urls += ["///localhost:9000/a", "http:\\\\localhost:9000\\a", "http:/localhost:9000/a", "http://localhost:/a"]
    urls += ["HTTP:\\localhost:9000/a", "https:/localhost:9000/a", "http:/me@127.0.0.1:5173"]
    docs, want = [], []
    for guest, at in ((False, "http://out.example/c/x/show/k1/"), (True, "http://out.example/c/x/show/k1/"), (False, "http://localhost:7001/c/x/show/k1/")):
        far = showproxy._Far(row, front, "/c/x", guest)
        cfg = {"front": front, "origin": row["target"], "state": front + "/s", "local": {}, "session": {}, "cookie": "", "far": far.shim()}
        docs.append({"at": at, "urls": [*urls, "http://localhost:7001/z", front + "/z", "/c/x/offsite/http@w1/localhost:9000/z"],
                     "doc": f"<!doctype html><script>window.__SHOW__={json.dumps(cfg)};</script><script>{ui.SHOWSHIM_JS}</script><body></body>"})
        want.append([far.body(f'<a href="{u}">'.encode(), True).decode()[9:-2] for u in urls])
    assert "w1" not in json.dumps(docs[1]["doc"].split("</script>")[0]) and "8097" not in docs[1]["doc"].split("</script>")[0]
    (tmp_path / "p.json").write_text(json.dumps({"docs": docs}), encoding="utf-8")
    js = tmp_path / "far.mjs"
    js.write_text(_JS_FAR.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    for n in range(3):
        for u, g, w in zip(urls, got[n], want[n]):
            assert {x.replace("\\", "/") for x in g} == {w.replace("\\", "/")}, (n, u, g, w)
    own, done, asked = got[2][len(urls):]
    assert own == [front + "/z"] * 2 + ["http://localhost:7001/z"] * 2, "루프백으로 연 창의 제 주소는 다른 PC 가 없을 때와 같다"
    assert set(done) == {front + "/z"} and set(asked) == {"/c/x/offsite/http@w1/localhost:9000/z"}
