"""web/swipe.js `defer` 의 여러 POST·남은 초 토스트(이슈 #2349 Task 2, 판단 54 ③·82·83).

node 위에서 가짜 DOM·fetch·타이머로 엔진을 실제로 돌린다(test_decide_js.py 와 같은 방식). 가짜 원소는 엔진이 싣는 동안과
`defer`·`toast` 가 쓰는 것만 답한다. node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — swipe.js defer 동작 검사를 건너뛴다")
    # 소스는 stdin 으로 넘긴다 — `-e` 인자 하나는 128KB(MAX_ARG_STRLEN) 상한이라, 한글이 \uXXXX 로 늘어난
    # swipe.js 를 싣다가 「Argument list too long」으로 졌다(이슈 #20447).
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
function CL(){ this.s = {}; }
CL.prototype.add = function(c){ this.s[c] = 1; };
CL.prototype.remove = function(c){ delete this.s[c]; };
CL.prototype.contains = function(c){ return !!this.s[c]; };
CL.prototype.toggle = function(c, on){ if (on) this.add(c); else this.remove(c); };
function El(tag){
  this.tagName = tag; this.attrs = {}; this.classList = new CL(); this.children = []; this.listeners = {};
  this.parentNode = null; this._text = ''; this.style = {};
}
El.prototype.getAttribute = function(k){ return k in this.attrs ? this.attrs[k] : null; };
El.prototype.setAttribute = function(k, v){ this.attrs[k] = String(v); };
El.prototype.hasAttribute = function(k){ return k in this.attrs; };
El.prototype.removeAttribute = function(k){ delete this.attrs[k]; };
El.prototype.querySelector = function(){ return null; };
El.prototype.querySelectorAll = function(){ return []; };
El.prototype.closest = function(){ return null; };
El.prototype.appendChild = function(c){ this.children.push(c); c.parentNode = this; return c; };
El.prototype.removeChild = function(c){ this.children = this.children.filter(function(x){ return x !== c; }); c.parentNode = null; };
El.prototype.remove = function(){ if (this.parentNode) this.parentNode.removeChild(this); };
El.prototype.addEventListener = function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); };
El.prototype.removeEventListener = function(t, f){ this.listeners[t] = (this.listeners[t] || []).filter(function(x){ return x !== f; }); };
El.prototype.insertBefore = function(c, ref){ var i = this.children.indexOf(ref); this.children.splice(i < 0 ? this.children.length : i, 0, c); c.parentNode = this; return c; };
Object.defineProperty(El.prototype, 'textContent', {get: function(){ return this._text; }, set: function(v){ this._text = String(v); }});
var W = {timers: [], tid: 0, now: 0, calls: [], fails: 0, sent: [], beacons: []};
function boot(src){
  var body = new El('BODY'), html = new El('HTML');
  var doc = {body: body, documentElement: html, visibilityState: 'visible', listeners: {},
    addEventListener: El.prototype.addEventListener, removeEventListener: El.prototype.removeEventListener,
    createElement: function(t){ return new El(t.toUpperCase()); },
    createTextNode: function(t){ var e = new El('#text'); e._text = t; return e; },
    querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }};
  var win = {listeners: {}, addEventListener: El.prototype.addEventListener,
             matchMedia: function(q){ return {matches: !!W.phone && q.indexOf('pointer:coarse') >= 0}; }, __hook: W.hook};
  function st(fn, ms){ W.timers.push({id: ++W.tid, fn: fn, at: W.now + (ms || 0), ms: ms, live: true, rep: false}); return W.tid; }
  function si(fn, ms){ W.timers.push({id: ++W.tid, fn: fn, at: W.now + ms, ms: ms, live: true, rep: true}); return W.tid; }
  function ct(id){ W.timers.forEach(function(t){ if (t.id === id) t.live = false; }); }
  function fetch(url, o){ return new Promise(function(res, rej){ W.calls.push({url: url, o: o, res: res, rej: rej}); }); }
  /* node 의 FormData 는 폼 원소가 아닌 인자를 거절한다 — 가짜 폼의 값 글을 그대로 쥔다 */
  function FD(f){ this.form = f; }
  function USP(fd){ this.s = fd && fd.form ? fd.form.data : typeof fd === 'string' ? fd : ''; }
  USP.prototype.toString = function(){ return this.s; };
  USP.prototype.forEach = function(f){ new URLSearchParams(this.s).forEach(f); };
  var nav = {sendBeacon: function(url, data){ if ((W.no || []).indexOf(url) >= 0) return false; W.beacons.push([url, String(data)]); return true; }, vibrate: function(ms){ (W.vib = W.vib || []).push(ms); }};
  var loc = {href: 'https://h/', pathname: '/'};
  var ss = {getItem: function(){ return '1'; }, setItem: function(){}};
  var DateX = {now: function(){ return W.now; }};
  /* 손맛 모듈(web/feel.js)이 엔진보다 먼저 실린다 — 페이지 머리와 같은 차례. `W.hook(win)` 은 그 사이에 손맛 도우미를 엿본다 */
  [FEEL, 'if (window.__hook) window.__hook(window);', src].forEach(function(code){
    new Function('window', 'document', 'navigator', 'location', 'sessionStorage', 'setTimeout', 'clearTimeout',
                 'setInterval', 'clearInterval', 'fetch', 'FormData', 'URLSearchParams', 'Date', code)(
      win, doc, nav, loc, ss, st, ct, si, ct, fetch, FD, USP, DateX);
  });
  W.win = win; W.doc = doc; W.body = body;
  /* 시계를 ms 만큼 돌린다 — 그 안에 닿는 타이머를 차례로 부른다(되풀이 타이머는 다시 건다) */
  W.advance = function(ms){
    var end = W.now + ms;
    for (;;){
      var due = W.timers.filter(function(t){ return t.live && t.at <= end; }).sort(function(a, b){ return a.at - b.at; })[0];
      if (!due) break;
      W.now = due.at;
      if (due.rep) due.at += due.ms; else due.live = false;
      due.fn();
    }
    W.now = end;
  };
  W.toastText = function(){
    var t = body.children.filter(function(c){ return c.className === 'toast nx-toast'; })[0];
    return t ? t.children[0].textContent : null;
  };
  W.toastEl = function(){ return body.children.filter(function(c){ return c.className === 'toast nx-toast'; })[0] || null; };
  W.intervals = function(){ return W.timers.filter(function(t){ return t.live && t.rep; }).length; };
  return win.esqSwipe;
}
function flush(){ return new Promise(function(r){ setImmediate(r); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }); }
function form(action, data){ var f = new El('FORM'); f.action = action; f.data = data; return f; }
"""


def _run(scenario):
    return _node(f"var FEEL = {json.dumps(str(ui.FEEL_JS))};\nvar SRC = {json.dumps(ui.SWIPE_JS)};\n" + _HARNESS
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e); process.exit(3); });")


_POSTS = "[{action:'/a',data:'x=1'},{action:'/b',data:'y=2'}]"


def test_defer_posts_go_in_order_after_ten_seconds():
    r = _run(f"""
      var S = boot(SRC);
      S.defer(form('/f', 'z=0'), {{posts:{_POSTS}, text:'#7 답했다 — {{s}}초',
                                   onSent:function(h){{ W.sent.push(h); }}, onFail:function(){{ W.fails++; }}}});
      var before = W.calls.length;
      W.advance(10000);
      var first = W.calls.map(function(c){{ return c.url; }});
      W.calls[0].res({{redirected:true, url:'https://h/'}}); await flush();
      var second = W.calls.map(function(c){{ return c.url; }});
      W.calls[1].res({{redirected:true, url:'https://h/?x=1'}}); await flush();
      return {{before: before, first: first, second: second, bodies: W.calls.map(function(c){{ return String(c.o.body); }}),
               sent: W.sent, fails: W.fails}};""")
    assert r["before"] == 0
    assert r["first"] == ["/a"]                     # 앞 것이 성공해야 다음을 보낸다
    assert r["second"] == ["/a", "/b"]
    assert r["bodies"] == ["x=1", "y=2"]
    assert r["sent"] == ["timer"] and r["fails"] == 0


def test_defer_posts_stop_at_first_refusal():
    r = _run(f"""
      var S = boot(SRC);
      S.defer(form('/f', 'z=0'), {{posts:{_POSTS}, text:'t', onFail:function(){{ W.fails++; }},
                                   onSent:function(h){{ W.sent.push(h); }}}});
      W.advance(10000);
      W.calls[0].res({{redirected:false, url:'https://h/a'}}); await flush();
      return {{urls: W.calls.map(function(c){{ return c.url; }}), fails: W.fails, sent: W.sent, toast: W.toastText()}};""")
    assert r["urls"] == ["/a"] and r["fails"] == 1 and r["sent"] == []
    assert r["toast"] == "서버가 받지 않았다 — 행을 되살렸다"


def _partial(second):
    return _run(f"""
      var S = boot(SRC), got = null;
      var p = S.defer(form('/f', 'z=0'), {{posts:{_POSTS}, text:'t', onFail:function(r){{ W.fails++; got = r; }},
                                   onSent:function(h){{ W.sent.push(h); }}}});
      W.advance(10000);
      W.calls[0].res({{redirected:true, url:'https://h/'}}); await flush();
      {second}; await flush();
      return {{fails: W.fails, sent: W.sent, toast: W.toastText(), left: p.posts.map(function(q){{ return q.action; }}),
               gotSent: got && got.sent.map(function(q){{ return q.action; }}),
               gotLeft: got && got.left.map(function(q){{ return q.action; }})}};""")


def test_defer_posts_partial_refusal_says_only_part_was_sent():
    """리뷰 I2(a) — 앞 POST 가 받아진 뒤 뒤 것이 거절되면 「행을 되살렸다」(아무것도 안 보낸 것처럼)가 아니라 일부만 보냈다고
    말하고, 받아진 것은 남은 목록에서 뺀 채 onFail 에 넘긴다(결정 판이 판을 다시 받고 같은 답을 두 번 보내지 않게)."""
    for second in ("W.calls[1].res({redirected:false, url:'https://h/b'})", "W.calls[1].rej(new Error('x'))"):
        r = _partial(second)
        assert r["fails"] == 1 and r["sent"] == [], second
        assert r["toast"] == "일부만 보냈다 — 남은 답을 다시 보내라", second
        assert r["gotSent"] == ["/a"] and r["gotLeft"] == ["/b"] and r["left"] == ["/b"], second


def test_defer_posts_refused_marker_is_a_refusal():
    """리뷰 I2(b) — 「모두 제안대로」가 일부·전부를 못 받으면 서버는 이슈 화면(`/issues`)으로 돌아오되 `nx=refused` 표식을 싣는다. 엔진은
    그것을 성공으로 세지 않는다(「방금 처리」에 「답함」을 적지 않는다)."""
    r = _run(f"""
      var S = boot(SRC), got = null;
      S.defer(form('/f', 'z=0'), {{posts:[{{action:'/a',data:'x=1'}}], text:'t',
                                   onFail:function(r){{ W.fails++; got = r; }}, onSent:function(h){{ W.sent.push(h); }}}});
      W.advance(10000);
      W.calls[0].res({{redirected:true, url:'https://h/?nx=refused'}}); await flush();
      return {{fails: W.fails, sent: W.sent, toast: W.toastText(), gotSent: got.sent.length}};""")
    assert r["fails"] == 1 and r["sent"] == [] and r["gotSent"] == 0
    assert r["toast"] == "받지 않은 답이 있다 — 제안이 바뀌었거나 이미 답했다"


@pytest.mark.parametrize("page,want", [("까닭", "까닭을 말한다"), ("", "서버가 받지 않았다 — 행을 되살렸다")])
def test_defer_refusal_can_say_what_the_server_said(page, want):
    """`o.why(거절 화면 글)` 가 낸 글이 알림이 된다(이슈 #20028) — 빈 글이면 지금 글 그대로다."""
    r = _run(f"""
      var S = boot(SRC);
      S.defer(form('/f', 'z=0'), {{text:'t', why:function(h){{ return h && h+'을 말한다'; }}, onFail:function(){{ W.fails++; }},
                                  onSent:function(h){{ W.sent.push(h); }}}});
      W.advance(10000);
      W.calls[0].res({{redirected:false, url:'https://h/f', text:function(){{ return Promise.resolve({json.dumps(page)}); }}}});
      await flush(); await flush();
      return {{fails: W.fails, sent: W.sent, toast: W.toastText()}};""")
    assert r == {"fails": 1, "sent": [], "toast": want}


def test_defer_back_names_what_was_put_back():
    """`o.back` 은 「행을 되살렸다」 자리만 바꾼다(이슈 #2310 — 배치 스위치는 접은 행이 없다). 안 주면 종전 글이다(위 시험들)."""
    r = _run("""
      var S = boot(SRC), out = [];
      for (var how of ['refuse', 'cut']) {
        W.calls = [];
        S.defer(form('/f', 'z=0'), {keep:true, text:'t', back:'$& 스위치를 되돌렸다'});
        W.advance(10000);
        if (how === 'cut') W.calls[0].rej(new Error('x')); else W.calls[0].res({redirected:false, url:'https://h/f'});
        await flush(); out.push(W.toastText());
      }
      return out;""")
    assert r == ["서버가 받지 않았다 — $& 스위치를 되돌렸다", "보내지 못했다 — $& 스위치를 되돌렸다"]


def test_leave_from_outside_sends_the_waiting_one_by_beacon():
    """`esqSwipe.leave()` — 새로 고침처럼 엔진이 떠나기 전에 못 듣는 길을 화면 스크립트가 알린다. 기다리는 것이 없으면 아무 일도 없다."""
    r = _run("""
      var S = boot(SRC);
      S.leave(); var none = W.beacons.length;
      S.defer(form('/f', 'z=0'), {text:'t', onSent:function(h){ W.sent.push(h); }});
      S.leave(); S.leave();
      return {none: none, beacons: W.beacons, sent: W.sent};""")
    assert r == {"none": 0, "beacons": [["/f", "z=0"]], "sent": ["beacon"]}


def test_defer_without_posts_sends_the_form_once():
    r = _run("""
      var S = boot(SRC);
      S.defer(form('/f', 'z=0'), {text:'t', onSent:function(h){ W.sent.push(h); }});
      W.advance(10000);
      W.calls[0].res({redirected:true, url:'https://h/'}); await flush();
      return {urls: W.calls.map(function(c){ return c.url; }), body: String(W.calls[0].o.body), sent: W.sent};""")
    assert r == {"urls": ["/f"], "body": "z=0", "sent": ["timer"]}


def test_defer_beacon_sends_all_posts_at_once():
    r = _run(f"""
      var S = boot(SRC);
      S.defer(form('/f', 'z=0'), {{posts:{_POSTS}, text:'t'}});
      W.doc.visibilityState = 'hidden';
      (W.doc.listeners.visibilitychange || []).forEach(function(f){{ f({{}}); }});
      return {{beacons: W.beacons, fetches: W.calls.length, pending: S.pending()}};""")
    assert r == {"beacons": [["/a", "x=1"], ["/b", "y=2"]], "fetches": 0, "pending": False}


def test_countdown_toast_rewrites_seconds_every_250ms():
    r = _run("""
      var S = boot(SRC);
      S.defer(form('/f', 'z=0'), {text:'#7 답했다 — {s}초'});
      var t0 = W.toastText(), el = W.toastEl(), role0 = el.getAttribute('role');
      W.advance(250); var t1 = W.toastText(), role1 = el.getAttribute('role'), live1 = el.getAttribute('aria-live');
      W.advance(1000); var t2 = W.toastText();
      W.advance(8750); await flush();                 /* 빠지는 움직임(esqFeel.leave, 이슈 #20186) 끝에 지운다 */
      return {t0: t0, t1: t1, t2: t2, role0: role0, role1: role1, live1: live1, gone: W.toastEl() === null,
              intervals: W.intervals()};""")
    assert r["t0"] == "#7 답했다 — 10초" and r["t1"] == "#7 답했다 — 10초" and r["t2"] == "#7 답했다 — 9초"
    assert r["role0"] == "status"                    # 읽어 주기는 처음 한 번
    assert r["role1"] is None and r["live1"] == "off"
    assert r["gone"] and r["intervals"] == 0         # 토스트가 걷히면 되풀이 타이머도 걷는다


def test_refused_beacon_is_sent_plainly_and_its_result_is_heard():
    """beacon 이 안 받은 몫(나가는 중인 것의 합이 64KB 를 넘었다, 이슈 #20056)은 문서가 살아 있을 때 keepalive 없는 요청으로 보낸다 — 받아지면
    끝까지 보낸 것, 끊기면 그 몫만 안 나간 것이다."""
    r = _run(f"""
      var S = boot(SRC), out = {{}};
      for (var how of ['ok', 'cut']) {{
        W.no = ['/b']; W.calls = []; W.beacons = []; W.sent = []; var left = null;
        S.defer(form('/f', 'z=0'), {{posts:{_POSTS}, text:'t', sentText:'이미 보냈다!', onSent:function(h){{ W.sent.push(h); }}, onFail:function(r){{ left = r; }}}});
        W.doc.visibilityState = 'hidden'; W.doc.listeners.visibilitychange[0]();
        var mid = [W.beacons.map(function(b){{ return b[0]; }}), W.calls.map(function(c){{ return [c.url, !!c.o.keepalive]; }}), W.sent.slice(), W.toastText()];
        if (how === 'ok') W.calls[0].res({{redirected:true, url:'https://h/'}}); else W.calls[0].rej(new Error('x'));
        await flush();
        out[how] = {{mid: mid, sent: W.sent, left: left && [left.sent.map(function(q){{ return q.action; }}), left.left.map(function(q){{ return q.action; }})], toast: W.toastText()}};
      }}
      return out;""")
    for how in ("ok", "cut"):
        assert r[how]["mid"][:3] == [["/a"], [["/b", False]], []] and r[how]["mid"][3] != "이미 보냈다!"
    assert r["ok"]["sent"] == ["beacon"] and r["ok"]["left"] is None and r["ok"]["toast"] == "이미 보냈다!"
    assert r["cut"]["sent"] == [] and r["cut"]["left"] == [["/a"], ["/b"]] and r["cut"]["toast"].startswith("일부만 보냈다")


def test_refused_beacon_while_unloading_is_kept_not_lost():
    """떠나는 중(pagehide)이면 보통 요청도 살아남지 못한다 — 안 나간 것으로 돌려준다."""
    r = _run(f"""
      var S = boot(SRC), left = null; W.no = ['/a', '/b'];
      S.defer(form('/f', 'z=0'), {{posts:{_POSTS}, text:'t', onSent:function(h){{ W.sent.push(h); }}, onFail:function(r){{ left = r.left.map(function(q){{ return q.action; }}); }}}});
      W.win.listeners.pagehide[0]({{type:'pagehide'}});
      return {{calls: W.calls.length, sent: W.sent, left: left, toast: W.toastText()}};""")
    assert r == {"calls": 0, "sent": [], "left": ["/a", "/b"], "toast": "보내지 못했다 — 행을 되살렸다"}


def test_refused_beacon_while_sending_in_order_goes_next():
    """차례로 보내는 중 떠남 — beacon 이 받은 뒤 몫은 건너뛰고, 안 받은 몫은 앞 것이 끝난 뒤 그대로 나간다."""
    r = _run("""
      var S = boot(SRC); W.no = ['/b'];
      S.defer(form('/f', 'z=0'), {posts:[{action:'/a',data:'x=1'},{action:'/b',data:'y=2'},{action:'/c',data:'z=3'}], text:'t', onSent:function(h){ W.sent.push(h); }});
      W.advance(10000); W.doc.visibilityState = 'hidden'; W.doc.listeners.visibilitychange[0]();
      var early = W.calls.length;
      W.calls[0].res({redirected:true, url:'https://h/'}); await flush();
      var mid = W.calls.map(function(c){ return c.url; });
      W.calls[1].res({redirected:true, url:'https://h/'}); await flush();
      return {early: early, mid: mid, n: W.calls.length, beacons: W.beacons.map(function(b){ return b[0]; }), sent: W.sent};""")
    assert r == {"early": 1, "mid": ["/a", "/b"], "n": 2, "beacons": ["/c"], "sent": ["timer"]}


def test_plain_toast_has_no_countdown():
    r = _run("""
      var S = boot(SRC);
      S.toast('그냥 {s} 글');
      return {t: W.toastText(), intervals: W.intervals()};""")
    assert r == {"t": "그냥 {s} 글", "intervals": 0}


def test_clamp_stop():
    """밀기 거리 묶기(이슈 #20161) — `{stop:n}` 동작은 양쪽 모두 n px 를 넘지 않고, 그 밖 동작은 손가락 그대로다."""
    r = _run("""var S = boot(SRC);
      return [S.clamp(-200,{stop:24}), S.clamp(200,{stop:24}), S.clamp(-10,{stop:24}), S.clamp(-200,{label:'봤음'}), S.clamp(0,{stop:24})];""")
    assert r == [-24, 24, -10, -200, 0]


def test_defer_json_hands_answer_to_onsent():
    r = _run("""
      var S = boot(SRC);
      S.defer(form('/rules/fix', 'text=a'), {json:true, keep:true, text:'{s}',
                onSent:function(h, o){ W.sent.push([h, o && o.issue]); }, onFail:function(){ W.fails++; }});
      W.advance(10000);
      var hdr = W.calls[0].o.headers;
      W.calls[0].res({ok:true, redirected:false, url:'https://h/rules/fix', json:function(){ return Promise.resolve({ok:true, issue:7}); }});
      await flush(); await flush();
      return {sent: W.sent, fails: W.fails, accept: hdr && hdr.Accept};""")
    assert r == {"sent": [["timer", 7]], "fails": 0, "accept": "application/json"}


def test_defer_json_refusal_shows_server_error():
    r = _run("""
      var S = boot(SRC);
      S.defer(form('/rules/fix', 'text='), {json:true, keep:true, back:'글은 그대로 두었다',
                onFail:function(){ W.fails++; }});
      W.advance(10000);
      W.calls[0].res({ok:false, status:400, json:function(){ return Promise.resolve({ok:false, error:'글이 비었다'}); }});
      await flush(); await flush();
      return {fails: W.fails, toast: W.toastText()};""")
    assert r["fails"] == 1 and "글이 비었다" in r["toast"]


def test_defer_json_non_json_body_fails_cleanly():
    """서버가 JSON 이 아닌 본문(일반 500 화면·로그인 화면)으로 답해도 엔진 밖으로 던지지 않고 거절로 끝난다."""
    r = _run("""
      var S = boot(SRC);
      S.defer(form('/rules/fix', 'text=a'), {json:true, keep:true, onSent:function(h){ W.sent.push(h); }, onFail:function(){ W.fails++; }});
      W.advance(10000);
      W.calls[0].res({ok:false, status:500, json:function(){ return Promise.reject(new SyntaxError('Unexpected token <')); }});
      await flush(); await flush();
      return {fails: W.fails, sent: W.sent, toast: W.toastText()};""")
    assert r == {"fails": 1, "sent": [], "toast": "서버가 받지 않았다 — 행을 되살렸다"}


def test_defer_json_ok_with_unparseable_body_fails_cleanly():
    """200 인데 본문이 JSON 이 아니면(옛 화면·로그인 화면이 따라온 경우) 받았다고 우기지 않는다."""
    r = _run("""
      var S = boot(SRC);
      S.defer(form('/rules/fix', 'text=a'), {json:true, keep:true, onSent:function(h){ W.sent.push(h); }, onFail:function(){ W.fails++; }});
      W.advance(10000);
      W.calls[0].res({ok:true, status:200, json:function(){ throw new SyntaxError('x'); }});
      await flush(); await flush();
      return {fails: W.fails, sent: W.sent};""")
    assert r == {"fails": 1, "sent": []}


def test_defer_json_beacon_calls_onsent_without_obj():
    r = _run("""
      var S = boot(SRC);
      S.defer(form('/rules/fix', 'text=a'), {json:true, keep:true, onSent:function(h, o){ W.sent.push([h, o === undefined]); }});
      S.leave(false);
      return {sent: W.sent};""")
    assert r["sent"] == [["beacon", True]]


def test_defer_without_json_sends_no_accept_header():
    r = _run("""
      var S = boot(SRC);
      S.defer(form('/f', 'z=0'), {keep:true});
      W.advance(10000);
      return {h: W.calls[0].o.headers === undefined};""")
    assert r["h"] is True


# 이슈 #2312 — 앞서 보낸 유예 동작의 실패 알림이 기다리던 다른 유예 동작을 바로 내보내지 않는다

_FAIL_SETUP = """
  var S = boot(SRC);
  function urls(){ return W.calls.map(function(c){ return c.url; }); }
  function btns(){ var t = W.toastEl(); return t ? t.children.filter(function(c){ return c.tagName === 'BUTTON'; }).map(function(b){ return b.textContent; }) : []; }
  function failLine(){ var t = W.toastEl(); var n = t && t.children.filter(function(c){ return c.className === 'nx-fail'; })[0]; return n ? n.textContent : null; }
  function reject(i){ W.calls[i].res({redirected:false, url:'https://h/x', text:function(){ return Promise.resolve(''); }}); }
  S.defer(form('/give', 'id=1'), {text:'맡겼다 — {s}초', onFail:function(){ W.fails++; }});
  W.advance(1000);
  var b = S.defer(form('/later', 'id=2'), {text:'나중에로 — {s}초', onSent:function(h){ W.sent.push(h); }});
  W.advance(500);
  reject(0); await flush();
"""


def test_fail_while_other_waits_keeps_its_countdown_and_undo():
    r = _run(_FAIL_SETUP + """
      var at = {urls: urls(), toast: W.toastText(), btns: btns(), line: failLine(), fails: W.fails,
                cls: !!W.toastEl().classList.contains('nx-fail-on'), role: W.toastEl().children.filter(function(c){ return c.className === 'nx-fail'; })[0].getAttribute('role')};
      W.advance(8400);
      var before = urls();
      W.advance(1200);
      return {at: at, before: before, after: urls(), sent: W.sent, toast: W.toastText(), line: failLine()};
    """)
    a = r["at"]
    assert a["urls"] == ["/give"]                       # 실패가 와도 나중에는 아직 안 나갔다
    assert a["fails"] == 1
    assert a["toast"] == "나중에로 — 10초"                # 나중에를 민 지 0.5초 — 남은 초를 새로 세지 않는다
    assert "되돌리기" in a["btns"]
    assert a["line"] == "서버가 받지 않았다 — 행을 되살렸다"
    assert a["cls"] is True and a["role"] == "alert"
    assert r["before"] == ["/give"]                     # 10초를 다 채우기 전엔 안 나간다
    assert r["after"] == ["/give", "/later"]
    assert r["toast"] == "서버가 받지 않았다 — 행을 되살렸다"   # 나가면 실패 글만 제 토스트로 한 번 더
    assert r["line"] is None


def test_fail_line_then_undo_sends_nothing_and_shows_fail_again():
    r = _run(_FAIL_SETUP + """
      var t = W.toastEl(); var undo = t.children.filter(function(c){ return c.textContent === '되돌리기'; })[0];
      undo.listeners.click[0]();
      var shown = {toast: W.toastText(), btns: btns()};
      W.advance(12000); await flush();
      return {urls: urls(), shown: shown, toast: W.toastText(), done: b.done};
    """)
    assert r["urls"] == ["/give"]                       # 되돌린 나중에는 끝까지 안 나간다
    assert r["done"] is True
    assert r["shown"] == {"toast": "서버가 받지 않았다 — 행을 되살렸다", "btns": []}   # 되돌리면 실패 글만 다시 선다
    assert r["toast"] is None                           # 실패 글 토스트도 제 시간(10초) 뒤 걷혔다


def test_fail_line_moves_to_next_deferred_toast():
    r = _run(_FAIL_SETUP + """
      W.advance(1000);
      S.defer(form('/done', 'id=3'), {text:'했다 — {s}초'});
      return {urls: urls(), toast: W.toastText(), line: failLine(), btns: btns()};
    """)
    assert r["urls"] == ["/give", "/later"]             # 셋째가 오면 둘째는 기존 규칙대로 바로 나간다
    assert r["toast"] == "했다 — 10초"
    assert r["line"] == "서버가 받지 않았다 — 행을 되살렸다"
    assert "되돌리기" in r["btns"]


def test_fail_with_nothing_waiting_is_plain_toast():
    r = _run("""
      var S = boot(SRC);
      S.defer(form('/give', 'id=1'), {text:'맡겼다', onFail:function(){ W.fails++; }});
      W.advance(10000);
      W.calls[0].res({redirected:false, url:'https://h/x', text:function(){ return Promise.resolve(''); }}); await flush();
      var t = W.toastEl();
      return {toast: W.toastText(), fails: W.fails, extra: t.children.filter(function(c){ return c.className === 'nx-fail'; }).length};
    """)
    assert r == {"toast": "서버가 받지 않았다 — 행을 되살렸다", "fails": 1, "extra": 0}


# ── 들고 있기 전에 비밀값을 묻는다(이슈 #20765 설계 4.3) ──
_ASK = r"""
  W.asks = [];
  W.hook = function(win){ win.wdSecret = {check: function(u, b){ return new Promise(function(r){ W.asks.push({url: u, body: String(b), answer: r}); }); }}; };
  var S = boot(SRC), said = [];
  var opts = function(tag, posts){ return {keep: true, now: true, text: tag, posts: posts,
    onUndo: function(){ said.push(tag + ' undone'); }, onSent: function(how){ said.push(tag + ' sent ' + how); }}; };
  var typed = [{action: '/answers', data: 'token=t&d=1&d1_text=hello', dids: [1]}];
  var picked = [{action: '/answers', data: 'token=t&d=1&d1_opt=2&d1_text=+', dids: [1]}];
  var back = new El('FORM'); back.action = '/x'; back.data = '';
  var ok = function(i){ W.calls[i].res({redirected: true, url: 'https://h/'}); };
  /* 「지금 보내기」가 있는 토스트는 반 이름이 하나 더 붙어 `W.toastEl` 이 못 찾는다 */
  var undoBtn = function(){ return W.body.children.filter(function(c){ return /nx-toast/.test(c.className); }).pop().children[1]; };
"""


def _ask(scenario):
    return _run(_ASK + scenario)


def test_held_typed_answer_is_asked_once_and_button_answer_is_not():
    r = _ask("""
      S.defer(back, opts('a', typed)); var one = W.asks.length, url = W.asks[0].url, body = W.asks[0].body;
      W.asks[0].answer('ok'); await flush();
      W.advance(10000); var sent = W.calls.length; ok(0); await flush();
      S.defer(back, opts('b', picked)); W.advance(10000);
      return [one, url, body, sent, W.asks.length, W.calls.length, said];
    """)
    assert r == [1, "/answers", "token=t&d=1&d1_text=hello", 1, 1, 2, ["a sent timer"]]


def test_without_the_gate_script_nothing_changes():
    r = _run("""
      var S = boot(SRC);
      S.defer(form('/x', ''), {keep: true, posts: [{action: '/a', data: 'text=hello'}]});
      W.advance(10000);
      return W.calls.map(function(c){ return c.url; });
    """)
    assert r == ["/a"]


def test_held_answer_told_to_edit_is_withdrawn_like_undo():
    r = _ask("""
      S.defer(back, opts('a', typed)); W.asks[0].answer('edit'); await flush();
      var toast = W.body.children.filter(function(c){ return /nx-toast/.test(c.className); }).length; W.advance(20000); S.leave(); await flush();
      return [said, toast, W.calls.length, W.beacons.length, S.pending()];
    """)
    assert r == [["a undone"], 0, 0, 0, False]


@pytest.mark.parametrize("answer, sent", [("ok", 1), ("allow", 1), ("edit", 0)])
def test_time_runs_out_while_asking_waits_for_the_answer(answer, sent):
    r = _ask("""
      S.defer(back, opts('a', typed)); W.advance(30000); var mid = W.calls.length;
      W.asks[0].answer('%s'); await flush();
      return [mid, W.calls.length, said];
    """ % answer)
    assert r == [0, sent, [] if sent else ["a undone"]]


def test_send_now_while_asking_waits_for_the_answer():
    r = _ask("""
      var p = S.defer(back, opts('a', typed)); W.advance(3000); S.now(p); var mid = W.calls.length;
      W.asks[0].answer('ok'); await flush(); var n = W.calls.length; ok(0); await flush();
      return [mid, n, said];
    """)
    assert r == [0, 1, ["a sent now"]]


@pytest.mark.parametrize("answer, again", [("allow", 1), ("ok", 0), ("edit", 0)])
def test_leaving_while_asking_goes_by_beacon_and_allow_sends_again(answer, again):
    """떠나며 낸 beacon 은 비밀값이면 서버가 거절한다 — 돌아와 「그대로」를 고르면 보통 요청으로 한 번 더 낸다."""
    r = _ask("""
      S.defer(back, opts('a', typed)); S.leave(); await flush(); var beamed = W.beacons.length, before = W.calls.length;
      W.asks[0].answer('%s'); await flush();
      return [beamed, before, W.calls.length, W.calls.length ? W.calls[0].o.body.toString() : ''];
    """ % answer)
    assert r == [1, 0, again, "token=t&d=1&d1_text=hello" if again else ""]


def test_shell_is_not_handed_an_answer_still_being_asked():
    r = _ask("""
      var handed = 0, o = opts('a', typed); o.hand = function(){ handed++; return true; };
      S.defer(back, o); S.leave(); await flush();
      return [handed, W.beacons.length];
    """)
    assert r == [0, 1]


def test_undo_while_asking_ignores_the_late_answer():
    r = _ask("""
      S.defer(back, opts('a', typed)); undoBtn().listeners.click[0](); await flush();
      W.asks[0].answer('edit'); await flush(); W.advance(20000);
      S.defer(back, opts('b', typed)); undoBtn().listeners.click[0](); W.asks[1].answer('allow'); await flush(); W.advance(20000);
      return [said, W.calls.length];
    """)
    assert r == [["a undone", "b undone"], 0]


@pytest.mark.parametrize("first", ["edit", "ok"])
def test_two_held_answers_are_each_settled_by_their_own_answer(first):
    """둘째를 들면 첫째는 지금 보내는데, 묻는 중이면 답이 올 때까지 기다린다. 첫째의 답이 둘째를 건드리지 않는다."""
    r = _ask("""
      S.defer(back, opts('a', typed)); S.defer(back, opts('b', [{action: '/b', data: 'text=two'}]));
      var mid = W.calls.length, asked = W.asks.length;
      W.asks[0].answer('%s'); await flush(); var after = W.calls.map(function(c){ return c.url; }), pend = S.pending();
      W.asks[1].answer('ok'); await flush(); W.advance(10000);
      return [mid, asked, after, pend, W.calls.map(function(c){ return c.url; }), said];
    """ % first)
    a = ["/answers"] if first == "ok" else []
    assert r == [0, 2, a, True, a + ["/b"], [] if first == "ok" else ["a undone"]]


def test_leaving_beacons_the_one_set_aside_while_asking_too():
    r = _ask("""
      S.defer(back, opts('a', typed)); S.defer(back, opts('b', [{action: '/b', data: 'text=two'}])); S.leave(); await flush();
      return W.beacons.map(function(b){ return b[0]; }).sort();
    """)
    assert r == ["/answers", "/b"]


# ── 떠나며 낸 답이 막혔다 — 거절된 요청만 되돌린다(이슈 #20765 머지 전 리뷰) ──
_LEFT = """
  var one = [{action: '/one', data: 'd=1&d1_text=hello', dids: [1]}, {action: '/two', data: 'd=2&d2_text=hi', dids: [2]}];
  var o = opts('a', one), dids = function(l){ return l.map(function(q){ return q.dids[0]; }); };
  o.sentText = '이미 보냈다'; o.onBack = function(l, again){ said.push(['back', dids(l), dids(again)]); };
  o.onFail = function(r){ said.push(['fail', dids(r.sent), dids(r.left)]); };
  var sentTo = function(){ return W.calls.map(function(c){ return c.url; }); };
"""


@pytest.mark.parametrize("a, b, back, again", [
    ("edit", "ok", [1], []), ("ok", "edit", [2], []), ("edit", "edit", [1, 2], []),
    ("allow", "ok", [1], [1]), ("ok", "allow", [2], [2]), ("edit", "allow", [1, 2], [2]), ("allow", "edit", [2, 1], [1]), ("ok", "ok", None, [])])
def test_left_hold_gives_back_only_the_refused_requests(a, b, back, again):
    """비밀값 없는 요청은 떠날 때 이미 받아졌다 — 되돌리지도 다시 내지도 않는다."""
    r = _ask(_LEFT + """
      S.defer(back, o); S.leave(); await flush(); var was = W.toastText();
      W.asks[0].answer('%s'); await flush(); W.asks[1].answer('%s'); await flush();
      return [was, said, sentTo(), W.beacons.length, W.toastText()];
    """ % (a, b))
    assert r[0] == "이미 보냈다" and r[3] == 2, r
    assert r[1] == ["a sent beacon"] + ([["back", back, again]] if back else []), r
    assert r[2] == [{1: "/one", 2: "/two"}[n] for n in again], r
    if back is None:
        assert r[4] == "이미 보냈다"
    else:
        assert r[4] == (None if len(back) == 2 and not again or not [x for x in back if x not in again] else "일부만 보냈다 — 남은 답을 다시 보내라"), r


def test_allowed_before_leaving_is_not_sent_again():
    """앞 요청은 떠나기 전에 넘겼다 — 떠나며 낸 것이 받아졌으니 뒤 요청만 돌려준다."""
    r = _ask(_LEFT + """
      S.defer(back, o); W.asks[0].answer('allow'); await flush(); S.leave(); await flush();
      W.asks[1].answer('edit'); await flush(); return [said, sentTo()];
    """)
    assert r == [["a sent beacon", ["back", [2], []]], []]


@pytest.mark.parametrize("two", ["ok", "bad"])
def test_refused_one_is_given_back_after_the_rest_has_landed(two):
    """브라우저가 beacon 을 하나만 받았다(합 64KB) — 나머지는 보통 요청으로 간다. 그 끝(onSent·onFail)이 앞 것을 답한 것으로 치니, 돌려주는 것은 그 뒤다.
    보통 요청으로 간 것은 `fetch` 가 스스로 묻는다."""
    r = _ask(_LEFT + """
      W.no = ['/two']; S.defer(back, o); S.leave(); await flush();
      W.asks[0].answer('edit'); await flush(); var mid = said.slice();
      W.calls[0].res({redirected: '%s' === 'ok', url: 'https://h/', status: 422, text: function(){ return Promise.resolve(''); }}); await flush();
      return [mid, said, W.asks.length, sentTo()];
    """ % two)
    end = "a sent beacon" if two == "ok" else ["fail", [1], [2]]
    assert r == [[], [end, ["back", [1], []]], 1, ["/two"]]


def test_check_is_told_whether_the_answer_is_still_wanted():
    r = _run(_ASK.replace("function(u, b){", "function(u, b, w){ W.want = w;") + """
      S.defer(back, opts('a', typed)); var live = W.want(); undoBtn().listeners.click[0](); var undone = W.want();
      S.defer(back, opts('b', typed)); S.leave(); return [live, undone, W.want()];
    """)
    assert r == [True, False, True]
