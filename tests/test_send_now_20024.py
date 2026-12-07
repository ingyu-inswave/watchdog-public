"""결정 답 유예 중 한 번 더 누르면 바로 보낸다(이슈 #20024) — 네 자리(결정 판 엔진 `web/swipe.js`, 이슈 상세 일괄 `web/decide.js`, 대화 카드
낱장과 「제안대로 n건」 `web/deccard.js`). 첫 누름 직후 0.6초의 둘째 누름은 치지 않고, 바로 보내기·시간 만료·떠날 때 beacon 이 겹쳐도
답은 한 번만 나간다. 결정 판의 같은 자리 단추는 tests/test_decpanel_js.py 의 브라우저 시험이 잰다."""
import json
import os
import re
import subprocess

import ui
from test_deccard_2403 import conn, live  # noqa: F401 — fixture
from test_decide_inline import _seeded_issue
from test_decide_js import _run as _decide
from test_decision_minor_2403p3 import PW, needs_browser
from test_swipe_defer_js import _POSTS
from test_swipe_defer_js import _run as _swipe

_LEAVE = "W.doc.visibilityState='hidden'; (W.doc.listeners.visibilitychange||[]).forEach(function(f){ f({}); });"
_PRESS = "t.children[t.children.length-1].listeners.click[0]();"


def test_guard_is_the_same_everywhere():
    got = [re.search(p, str(js)).group(1) for p, js in
           ((r"again:(\d+)", ui.SWIPE_JS), (r"var AGAIN=(\d+);", ui.DECIDE_JS), (r"var AGAIN = (\d+);", ui.DECCARD_JS))]
    assert got == ["600"] * 3


def test_engine_now_ignores_a_fast_double_press_then_sends_once():
    r = _swipe(f"""
      var S = boot(SRC);
      S.defer(form('/f','z=0'), {{posts:[{{action:'/a',data:'x=1'}}], text:'{{s}}초 뒤 보냄', now:true, onGo:function(){{ W.go=(W.go||0)+1; }},
                                  onSent:function(h){{ W.sent.push(h); }}}});
      var t = W.body.children[0], labels = t.children.slice(1).map(function(b){{ return b.textContent; }});
      W.advance(599); {_PRESS} var fast = W.calls.length;
      W.advance(1); {_PRESS} {_PRESS} var first = W.calls.length;
      var toast = W.body.children.length;
      W.advance(20000); {_LEAVE}
      W.calls[0].res({{redirected:true, url:'https://h/'}}); await flush();
      return {{labels:labels, fast:fast, first:first, toast:toast, all:W.calls.length, beacons:W.beacons, sent:W.sent, go:W.go}};""")
    assert r == {"labels": ["되돌리기", "지금 보내기"], "fast": 0, "first": 1, "toast": 0, "all": 1, "beacons": [], "sent": ["now"], "go": 1}


def test_engine_now_does_nothing_after_timer_undo_or_leave():
    r = _swipe(f"""
      var S = boot(SRC), o = function(){{ return {{posts:[{{action:'/a',data:'x=1'}}], text:'t', now:true}}; }};
      var p = S.defer(form('/f',''), o()); W.advance(10000); var a = [S.now(p), W.calls.length];
      p = S.defer(form('/f',''), o()); var t = W.body.children[0]; t.children[1].listeners.click[0](); W.advance(1000);
      var b = [S.now(p), W.calls.length];
      p = S.defer(form('/f',''), o()); W.advance(1000); {_LEAVE} var c = [S.now(p), W.calls.length, W.beacons.length];
      return [a, b, c];""")
    assert r == [[False, 1], [False, 1], [False, 1, 1]]


def test_engine_leave_after_now_beacons_only_what_has_not_gone():
    """여러 POST 를 차례로 보내는 중에 떠나면 남은 것만 beacon 으로 — 잃지도 두 번 보내지도 않는다."""
    r = _swipe(f"""
      var S = boot(SRC), p = S.defer(form('/f',''), {{posts:{_POSTS}, text:'t', now:true}});
      W.advance(700); S.now(p); {_LEAVE} {_LEAVE}
      W.calls[0].res({{redirected:true, url:'https://h/'}}); await flush();
      return {{calls: W.calls.map(function(c){{ return c.url; }}), beacons: W.beacons}};""")
    assert r == {"calls": ["/a"], "beacons": [["/b", "y=2"]]}


def test_engine_beaconed_posts_count_as_sent_when_the_first_fails():
    """리뷰 지적 — 떠날 때 beacon 으로 낸 답을 「남은 답」으로 돌려주면 다시 눌러 두 번 간다."""
    r = _swipe(f"""
      var S = boot(SRC), got, p = S.defer(form('/f',''), {{posts:{_POSTS}, text:'t', now:true, onFail:function(x){{ got = x; }}}});
      W.advance(700); S.now(p); {_LEAVE}
      W.calls[0].rej(new Error('cut')); await flush();
      var u = function(q){{ return q.action; }};
      return {{sent: got.sent.map(u), left: got.left.map(u), toast: W.toastText()}};""")
    assert r == {"sent": ["/b"], "left": ["/a"], "toast": "일부만 보냈다 — 남은 답을 다시 보내라"}


def test_sends_survive_leaving_right_after_the_press():
    """보내는 fetch 는 모두 keepalive 다 — 없으면 연결을 맺는 중에 떠난 답을 브라우저가 거둔다(리뷰 실측 0/4). 64KB 를 넘는 글만 뺀다."""
    r = _swipe("""var S = boot(SRC), big = new Array(60001).join('x');
      [['/a','x=1'],['/b',big]].forEach(function(q){ S.defer(form('/f',''), {posts:[{action:q[0],data:q[1]}], text:'t'}); W.advance(10000); });
      return W.calls.map(function(c){ return c.o.keepalive; });""")
    assert r == [True, False]
    assert str(ui.DECCARD_JS).count("keepalive: small(") == 3 and "credentials:'same-origin',keepalive:true," in ui.DECIDE_JS


def test_other_deferred_actions_have_no_send_now():
    """밀기 동작(이어 실행·보관·할 일)은 합격선 밖이다 — `now` 를 안 주면 단추도 없다."""
    r = _swipe("""var S = boot(SRC); S.defer(form('/f',''), {text:'t'});
      return W.body.children[0].children.map(function(x){ return x.textContent; });""")
    assert r == ["t", "되돌리기"]


def test_detail_bulk_second_press_sends_once():
    r = _decide("""
      var w = boot(SRC), real = Date.now, clock = 5000; Date.now = function(){ return clock; };
      w.submit(w.form);
      var line = w.bulk.children.filter(function(c){ return c.className === 'pendbar'; })[0], html = line.innerHTML;
      line.sel['.meta'] = new El('SPAN');
      var b = new El('BUTTON'); b.up['.pendbar [data-now]'] = b;
      clock += 599; w.emit(w.doc, 'click', {target: b}); var fast = w.posts().length;
      clock += 1; w.emit(w.doc, 'click', {target: b}); w.emit(w.doc, 'click', {target: b});
      w.fire(); w.doc.hidden = true; w.emit(w.doc, 'visibilitychange');
      Date.now = real;
      return {html: html, fast: fast, posts: w.posts().length, beacons: w.beacons.length};""")
    assert r["fast"] == 0 and r["posts"] == 1 and r["beacons"] == 0
    assert r["html"].index("data-now") < r["html"].index("data-undo")          # 처음 누른 자리가 줄 맨 앞이다
    assert "초 뒤 보낸다 · 한 번 더 누르면 바로" in r["html"]


_CARD_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), O = 'https://wd.test', out = {};
const b = await chromium.launch(), wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function open() {
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 } }), log = { posts: [], hold: false, release: null };
  await ctx.route('**/*', async (route) => {
    const q = route.request(), u = new URL(q.url());
    if (q.method() === 'POST') { log.posts.push(u.pathname); return route.fulfill({ status: 200, contentType: 'application/json',
      body: JSON.stringify({ ok: new URLSearchParams(q.postData()).getAll('d').map((x) => +x.split(':')[0]), fail: [] }) }); }
    if (u.pathname.endsWith('/talk/deccard')) { if (log.hold) await new Promise((r) => { log.release = r; });
      return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P.card }); }
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P.page });
  });
  const page = await ctx.newPage(); await page.clock.install();
  await page.addInitScript(() => { window.__b = []; navigator.sendBeacon = (u) => { window.__b.push(u); return true; }; });
  await page.goto(`${O}/issues/${P.iid}/talk#dec-${P.did}`);
  await page.waitForSelector('#deccard:not([hidden])');
  await page.clock.pauseAt(new Date(Date.now() + 60000));
  return { page, log, ctx, hit: (s) => page.evaluate((s) => { const x = document.querySelector(s); if (x && !x.hidden) x.click(); return !!x; }, s) };
}
const txt = (page, s) => page.evaluate((s) => { const x = document.querySelector(s); return x && !x.hidden ? x.textContent : null; }, s);
try {
  { const { page, log, ctx, hit } = await open();              /* 낱장 — 빠른 두 번, 둘째 누름, 그 뒤 만료와 떠남 */
    await hit('[data-dc-go]'); out.line = await txt(page, '[data-dc-grace]');
    await page.clock.runFor(500); await hit('[data-dc-now]'); await wait(150); out.fast = log.posts.length;
    await page.clock.runFor(200); await hit('[data-dc-now]'); await hit('[data-dc-now]'); await wait(300);
    out.one = log.posts.length; out.saved = await txt(page, '[data-dc-grace]');
    await page.clock.runFor(1000); await page.evaluate(() => window.dispatchEvent(new Event('pagehide')));
    await page.clock.runFor(20000); await wait(200);
    out.end = [log.posts.length, await page.evaluate(() => window.__b.length)]; await ctx.close(); }
  { const { page, log, ctx, hit } = await open();              /* 열림을 재는 중에 떠난다 — beacon 하나, 잰 뒤 POST 없음 */
    await hit('[data-dc-go]'); await page.clock.runFor(700); log.hold = true; await hit('[data-dc-now]'); await wait(150);
    out.sending = await txt(page, '[data-dc-grace]');
    await page.evaluate(() => { window.dispatchEvent(new Event('pagehide')); window.dispatchEvent(new Event('pagehide')); });
    log.hold = false; log.release(); await wait(250); await page.clock.runFor(20000); await wait(100);
    out.leave = [log.posts.length, await page.evaluate(() => window.__b.length)]; await ctx.close(); }
  { const { page, log, ctx, hit } = await open();              /* 「제안대로 n건」 — 같은 머리 단추가 「지금 보내기」 */
    await hit('[data-dc-all]'); out.bulkBtn = await txt(page, '[data-dc-all]'); out.bulkLine = await txt(page, '[data-dc-grace]');
    await page.clock.runFor(300); await hit('[data-dc-all]'); await wait(100); out.bulkFast = log.posts.length;
    await page.clock.runFor(400); await hit('[data-dc-all]'); await wait(50); await hit('[data-dc-all]'); await wait(200);
    await page.evaluate(() => window.dispatchEvent(new Event('pagehide'))); await page.clock.runFor(1500); await wait(100);
    out.bulk = [log.posts.length, await page.evaluate(() => window.__b.length)]; await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_talk_card_second_press_sends_once_in_a_browser(conn, live, tmp_path):  # noqa: F811
    iid, ids = _seeded_issue(conn)
    _code, card = live.get(f"/issues/{iid}/talk/deccard")
    page = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<div id="sessionchat" class="talk" data-iid="{iid}"><div class="sc-midslot"></div><div class="sc-decslot">{card}</div></div>'
            f"<script>{ui.DECSEND_JS}</script><script>{ui.DECCARD_JS}</script>")
    (tmp_path / "p.json").write_text(json.dumps({"iid": iid, "did": ids[2], "card": card, "page": page}), encoding="utf-8")
    js = tmp_path / "card.mjs"
    js.write_text(_CARD_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert "10초 뒤 보냄 · 한 번 더 누르면 바로" in got["line"] and "보내는 중" not in got["line"]
    assert got["line"].index("되돌리기") < got["line"].index("지금 보내기")
    assert got["fast"] == 0 and got["one"] == 1 and "저장됨" in got["saved"] and got["end"] == [1, 0]
    assert "보내는 중" in got["sending"] and "되돌리기" not in got["sending"] and got["leave"] == [0, 1]
    assert got["bulkBtn"] == "지금 보내기" and "지금 보내기" not in got["bulkLine"] and "되돌리기" in got["bulkLine"]
    assert got["bulkFast"] == 0 and got["bulk"] == [1, 0]
