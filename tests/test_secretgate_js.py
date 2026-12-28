"""web/secretgate.js(이슈 #20765) — 비밀값으로 보여 막힌 사람이 보는 알림과 되보내기. 가짜 문서와 가짜 `fetch` 를 두고 node 로 돌린다.
node 가 없으면 건너뛴다. 실제 화면은 `tests/live/secret-gate.mjs` 가 잰다."""
import json
import shutil
import subprocess

import pytest

import ui

_ENV = r"""
var LS = {}, DS = {}, OPENED = [], SHOWN = [], CALLS = [], ANSWERS = [], blocked = false, phone = false;
function El(tag){ this.tagName = tag; this.kids = {}; this.ls = {}; this.attrs = {}; this.hidden = false; this.disabled = false; this.value = ''; this.textContent = ''; this.open = false; this.isConnected = true; }
El.prototype = {
  querySelector: function(s){ return this.kids[s] || (this.kids[s] = new El(s)); },
  addEventListener: function(t, f){ (this.ls[t] = this.ls[t] || []).push(f); },
  setAttribute: function(k, v){ this.attrs[k] = String(v); }, getAttribute: function(k){ return k in this.attrs ? this.attrs[k] : null; },
  removeAttribute: function(k){ delete this.attrs[k]; },
  appendChild: function(x){ return x; }, remove: function(){ this.isConnected = false; }, contains: function(){ return false; }, focus: function(){ document.activeElement = this; },
  emit: function(t, e){ e = e || {}; e.target = e.target || this; e.preventDefault = e.preventDefault || function(){}; (this.ls[t] || []).forEach(function(f){ f(e); }); },
  click: function(){ if(!this.disabled)this.emit('click'); },
  showModal: function(){ this.open = true; SHOWN.push(this); },
  close: function(){ if(!this.open)return; this.open = false; this.emit('close'); }
};
var document = {body: new El('body'), activeElement: null, documentElement: new El('html'),
  createElement: function(t){ return new El(t); }, querySelector: function(){ return null; },
  addEventListener: function(t, f){ (DS[t] = DS[t] || []).push(f); }, removeEventListener: function(t, f){ DS[t] = (DS[t] || []).filter(function(x){ return x !== f; }); }};
var location = {href: 'http://wd.test/issues/7', origin: 'http://wd.test'};
/* 서버 — ANSWERS 에 적은 차례대로 답한다. `/secret/` 셋은 따로 정한 답(SECRET)이 있으면 그것 */
var SECRET = {'/secret/allow': [200, {ok: true}]};
function reply(a){ return new Response(typeof a[1] === 'string' ? a[1] : JSON.stringify(a[1]), {status: a[0], headers: {'Content-Type': 'text/plain'}}); }
var window = {document: document, location: location, WD_BASE: '',
  esqFeel: {phone: function(){ return phone; }},
  addEventListener: function(t, f){ (LS[t] = LS[t] || []).push(f); }, removeEventListener: function(t, f){ LS[t] = (LS[t] || []).filter(function(x){ return x !== f; }); },
  open: function(u, n, f){ OPENED.push([u, f || '']); return blocked ? null : {closed: false}; },
  fetch: function(input, init){
    var u = String(input && input.url || input); CALLS.push({url: u, init: init || {}, body: init && init.body});
    for(var k in SECRET)if(u.indexOf(k) === 0){ if(SECRET[k] === 'down')return Promise.reject(new TypeError('down')); return Promise.resolve(reply(SECRET[k])); }
    return Promise.resolve(reply(ANSWERS.shift() || [200, {ok: true}]));
  }};
window.window = window; window.parent = window; window.top = window;
var G = {sum: 'a'.repeat(32), hits: [{where: '글', line: 3, kind: '비밀번호'}], can: 'make', issue: 7, name: 'PASSWORD', why: ''};
function gate(o){ return Object.assign({}, G, o || {}); }
function no(o){ return [422, {error: '비밀번호로 보이는 글이 있어 저장하지 않았다 — 글 3번째 줄', secret_gate: gate(o)}]; }
async function rest(){ for(var i = 0; i < 15; i++)await new Promise(function(r){ setTimeout(r, 1); }); }
function top(){ return SHOWN[SHOWN.length - 1]; }
function q(k){ return top().querySelector('[data-sg=' + k + ']'); }
/* 뜨자마자의 누름은 안 받는다 — 시계를 돌려 그 사이를 지난 것으로 친다 */
var skew = 0, _now = Date.now; Date.now = function(){ return _now() + skew; };
async function press(k){ await rest(); skew += 1000; q(k).click(); await rest(); }
function post(o){ return window.fetch('/issues/7/log', Object.assign({method: 'POST', body: new URLSearchParams({token: 'tk', text: 'x'})}, o || {})); }
function paths(){ return CALLS.map(function(c){ return c.url; }); }
"""


def _run(body):
    """body 는 async 함수 몸 — `return` 한 값을 낸다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — secretgate.js 동작 검사를 건너뛴다")
    js = (_ENV + "\n" + str(ui.SECRETGATE_JS) + "\nvar S = window.wdSecret;\n(async function(){" + body
          + "})().then(function(v){ console.log(JSON.stringify(v)); process.exit(0); }, function(e){ console.error(e); process.exit(1); });")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# ── answered ──
def test_answered_reads_json_and_the_page_and_nothing_else():
    got = _run(r"""
      var page = '<html><script>var a=1</script><script type="application/json" id="wd-secret-gate">' + JSON.stringify(no()[1]).replace(/</g, '\\u003c') + '</script></html>';
      return [S.answered(422, JSON.stringify(no()[1])).sum, S.answered(422, page).hits[0].line, S.answered(422, page).said,
              S.answered(200, JSON.stringify(no()[1])), S.answered(422, '{"error":"x"}'), S.answered(422, '깨진 글'), S.answered(422, null)];""")
    assert got == ["a" * 32, 3, "비밀번호로 보이는 글이 있어 저장하지 않았다 — 글 3번째 줄", None, None, None, None]


# ── 말 ──
def test_words_follow_the_mockup():
    got = _run("""
      var key = {where: 'server.key', line: 0, kind: '비밀 키'}, w = S.pure.words;
      return [w(gate(), '보낸다'), w(gate(), '저장'), w(gate({hits: [key]}), '붙인다'), w(gate({hits: [{where: '글', line: 1, kind: '토큰'}]}), '없는 말'),
              w(gate({hits: [{where: '글', line: 1, kind: '이 PC 의 비밀값'}]}), '저장').title,
              w(gate({hits: [key, {where: '글', line: 1, kind: '토큰'}]}), '보낸다')];""")
    assert got[0] == {"title": "비밀번호로 보이는 글이 있어 보내지 않았다", "edit": "고쳐 쓴다", "allow": "비밀값이 아니다, 그대로 보낸다", "file": False}
    assert got[1]["title"] == "비밀번호로 보이는 글이 있어 저장하지 않았다" and got[1]["allow"] == "비밀값이 아니다, 그대로 저장"
    assert got[2] == {"title": "비밀 키 파일이라 붙이지 않았다", "edit": "닫는다", "allow": "비밀값이 아니다, 그대로 붙인다", "file": True}
    assert got[3]["title"] == "토큰으로 보이는 글이 있어 저장하지 않았다"
    assert got[4] == "이 PC 의 비밀값으로 보이는 글이 있어 저장하지 않았다"
    assert got[5]["title"] == "비밀 키 파일과 토큰으로 보이는 글이 있어 보내지 않았다" and got[5]["file"] is False


def test_hits_name_the_place_and_fold_after_three():
    got = _run("""
      var hs = [1, 2, 3, 4, 5].map(function(n){ return {where: '본문', line: n, kind: '비밀번호'}; });
      return [S.pure.spots([hs[0], hs[0], {where: 'server.key', line: 0, kind: '비밀 키'}]), S.pure.spots(hs)];""")
    assert got[0] == ["본문 1번째 줄 · 비밀번호", "server.key · 비밀 키"]
    assert got[1] == ["본문 1번째 줄 · 비밀번호", "본문 2번째 줄 · 비밀번호", "본문 3번째 줄 · 비밀번호", "외 2곳"]


def test_verb_by_path():
    got = _run("""return ['/issues/7/sessionchat', '/decisions/3/answer', '/decisions/answers', '/issues/7/file', '/projects/p/file', '/issues/7/log', '/issues/7',
                           '/issues/new', '/inbox/mark', 'http://wd.test/issues/7/sessionchat/mark'].map(S.pure.verbOf);""")
    assert got == ["보낸다", "보낸다", "보낸다", "붙인다", "붙인다", "저장", "저장", "저장", "저장", "보낸다"]


def test_name_field():
    assert _run("return ['PASSWORD', 'A', 'KEY_FILE_2', 'A'.repeat(40), 'A'.repeat(41), 'pass', '2A', '_A', 'A-B', ''].map(S.pure.nameOk);") \
        == [True, True, True, True, False, False, False, False, False, False]


# ── 감싼 fetch ──
def test_relay_prefix_is_kept_on_every_address():
    """사외 길(주소 접두)에서도 같다."""
    got = _run("""
      window.WD_BASE = '/wd/a1'; SECRET = {'/wd/a1/secret/allow': [200, {ok: true}], '/wd/a1/secret/check': [200, {ok: true}]}; ANSWERS = [no()];
      var p = window.fetch('/wd/a1/issues/7/sessionchat', {method: 'POST', body: new URLSearchParams({token: 'tk', text: 'x'})}); await rest();
      var t = q('allow').textContent; await press('allow'); await p; await S.check('/wd/a1/issues/7/log', 'token=tk&text=x');
      return [t, paths()];""")
    assert got == ["비밀값이 아니다, 그대로 보낸다", ["/wd/a1/issues/7/sessionchat", "/wd/a1/secret/allow", "/wd/a1/issues/7/sessionchat",
                                          "/wd/a1/secret/check?for=%2Fwd%2Fa1%2Fissues%2F7%2Flog"]]


def test_allow_resends_the_same_request_once():
    got = _run("""
      ANSWERS = [no(), [200, {ok: 1}]];
      var p = post(); await press('allow'); var r = await p;
      return [r.status, paths(), String(CALLS[1].body), String(CALLS[2].body), top().open];""")
    assert got == [200, ["/issues/7/log", "/secret/allow", "/issues/7/log"], "token=tk&sum=" + "a" * 32, "token=tk&text=x", False]


def test_edit_hands_back_the_first_answer():
    got = _run("ANSWERS = [no()]; var p = post(); await press('edit'); var r = await p, j = await r.json(); return [r.status, !!j.secret_gate, paths()];")
    assert got == [422, True, ["/issues/7/log"]]


def test_edit_gives_json_callers_the_reason_they_can_read():
    """`fmt=json` 화면은 `said`·`error`·`why` 가운데 하나를 읽는다 — 서버는 그 길에도 화면 한 장으로 답한다."""
    got = _run("""
      var page = '<script type="application/json" id="wd-secret-gate">' + JSON.stringify(no()[1]) + '</script>'; ANSWERS = [[422, page]];
      var p = window.fetch('/issues/7/memo', {method: 'POST', body: new URLSearchParams({token: 'tk', fmt: 'json', text: 'x'})}); await press('edit');
      var r = await p, j = await r.json(); return [r.status, j.ok, j.said, j.error === j.said, j.why === j.said];""")
    assert got == [422, False, "비밀번호로 보이는 글이 있어 저장하지 않았다 — 글 3번째 줄", True, True]


def test_a_second_refusal_is_not_asked_again():
    got = _run("ANSWERS = [no(), no()]; var p = post(); await press('allow'); var r = await p; return [r.status, SHOWN.length];")
    assert got == [422, 1]


def test_allow_still_sends_after_the_callers_deadline():
    got = _run("""
      var ac = new AbortController(); ANSWERS = [no(), [200, {ok: 1}]];
      var p = post({signal: ac.signal}); await rest(); ac.abort(); await press('allow'); var r = await p, s = CALLS[2].init.signal;
      return [r.status, !!s && s !== ac.signal, s.aborted];""")
    assert got == [200, True, False]


def test_a_request_object_is_sent_again_whole():
    got = _run("""
      ANSWERS = [no(), [200, {ok: 1}]];
      var ac = new AbortController(), p = window.fetch(new Request('http://wd.test/issues/7/log', {method: 'POST', body: 'token=tk&text=x', headers: {'X-A': '1'}, signal: ac.signal}));
      await rest(); ac.abort(); await press('allow'); var r = await p;
      return [r.status, CALLS.length, String(CALLS[1].body)];""")
    assert got == [200, 3, "token=tk&sum=" + "a" * 32]


def test_two_refusals_are_asked_one_after_the_other():
    got = _run("""
      ANSWERS = [no(), no({sum: 'b'.repeat(32)}), [200, {n: 1}]];
      var a = post(), b = post(); await rest(); var n = SHOWN.length; await press('allow'); var m = SHOWN.length; await press('edit');
      return [n, m, (await a).status, (await b).status];""")
    assert got == [1, 2, 200, 422]


def test_get_other_origin_and_plain_422_pass_through():
    got = _run("""
      ANSWERS = [no(), no(), [422, {error: 'x'}]];
      var r = [await window.fetch('/issues/7'), await window.fetch('https://other.test/x', {method: 'POST', body: 'a=1'}), await post()];
      return [r.map(function(x){ return x.status; }), SHOWN.length, await r[2].json()];""")
    assert got == [[422, 422, 422], 0, {"error": "x"}]


def test_wraps_once_and_beside_the_relay_wrap():
    got = _run("""
      var f = window.fetch, g = function(a, b){ return f(a, b); }; g.wdRelay = true;
      return [f.wdSecret === true, S.pure.wrap() === false, window.fetch === f];""")
    assert got == [True, True, True]


# ── 알림 ──
def test_a_failed_allow_keeps_the_notice_and_says_why():
    got = _run("""
      ANSWERS = [no()]; SECRET = {'/secret/allow': [403, {error: '토큰 불일치'}]};
      var p = post(); await press('allow'); var was = [top().open, q('err').textContent, q('err').hidden, q('allow').disabled];
      SECRET = {'/secret/allow': 'down'}; await press('allow'); was.push(q('err').textContent); await press('edit');
      return was.concat((await p).status);""")
    assert got == [True, "토큰 불일치", False, False, "연결이 끊겼다. 다시 누른다", 422]


def test_presses_right_after_it_opens_are_ignored():
    got = _run("ANSWERS = [no()]; var p = post(); await rest(); q('allow').click(); await rest(); var n = paths().length; await press('edit'); await p; return [n, SHOWN.length];")
    assert got == [1, 1]


def test_only_make_shows_the_button():
    got = _run("""
      var out = [];
      for(var c of ['make', 'new', 'closed', 'ask', 'binary']){
        var p = S.ask(gate({can: c, why: '까닭 ' + c}), {verb: '저장'}); await rest();
        out.push([q('put').hidden, q('why').hidden, q('why').textContent]); await press('edit'); await p;
      }
      return out;""")
    assert got[0][:2] == [False, True]
    assert got[1:] == [[True, False, f"까닭 {c}"] for c in ("new", "closed", "ask", "binary")]


def test_put_makes_the_card_and_opens_a_new_window():
    got = _run("""
      ANSWERS = [no()]; SECRET = {'/secret/make': [200, {did: 9, url: '/secret/9'}]};
      var p = post(); await rest(); var was = q('name').value; q('name').value = 'DB_PASSWORD'; await press('make'); var r = await p;
      return [was, String(CALLS[1].body), CALLS[1].init.headers.Accept, OPENED.map(function(o){ return o[0]; }), r.status, top().open];""")
    assert got == ["PASSWORD", "token=tk&issue=7&name=DB_PASSWORD", "application/json", ["/secret/9"], 422, False]


@pytest.mark.parametrize("why", ["blocked = true;", "phone = true;", "document.documentElement.classList = {contains: function(c){ return c === 'wd-app'; }};"])
def test_put_leaves_a_link_when_a_window_cannot_open(why):
    """팝업이 막혔거나 폰이거나 앱이면 알림 안에 누를 링크가 선다."""
    got = _run(why + """
      SECRET = {'/secret/make': [200, {did: 9, url: '/secret/9'}]};
      var p = S.ask(gate(), {verb: '저장', token: 'tk'}); await press('make');
      var was = [q('link').hidden, q('link').getAttribute('href'), q('put').hidden, top().open]; await press('edit'); return was.concat(await p);""")
    assert got == [False, "/secret/9", True, True, "edit"]


def test_a_bad_name_is_said_before_asking_the_server():
    got = _run("""
      var p = S.ask(gate(), {verb: '저장', token: 'tk'}); await rest(); q('name').value = 'db-pass'; await press('make');
      var was = [CALLS.length, q('err').hidden, q('name').getAttribute('aria-invalid')]; await press('edit'); await p; return was;""")
    assert got == [0, False, "true"]


def test_make_refusal_is_said_in_the_notice():
    got = _run("""
      SECRET = {'/secret/make': [409, {error: '닫힌 이슈는 값을 받지 못한다'}]};
      var p = S.ask(gate(), {verb: '저장', token: 'tk'}); await press('make'); var t = q('err').textContent; await press('edit'); await p; return [t, OPENED.length];""")
    assert got == ["닫힌 이슈는 값을 받지 못한다", 0]


def test_other_files_line():
    got = _run("""
      var key = {hits: [{where: 'server.key', line: 0, kind: '비밀 키'}]}, out = [];
      for(var n of [1, 3]){ var p = S.ask(gate(key), {verb: '붙인다', n: n}); await rest(); out.push([q('rest').hidden, q('rest').textContent]); await press('edit'); await p; }
      return out;""")
    assert got[0][0] is True
    assert got[1] == [False, "함께 고른 파일도 붙이지 않았다. 고른 파일은 그대로 있다."]


# ── check ──
def test_check_asks_only_when_there_is_text():
    got = _run("""
      var fd = new FormData(); fd.append('token', 'tk'); fd.append('note', '  ');
      var out = [await S.check('/decisions/3/answer', 'token=tk&text='), await S.check('/a', fd), await S.check('/a', new URLSearchParams({token: 'tk'})), CALLS.length];
      SECRET = {'/secret/check': [200, {ok: true}]};
      out.push(await S.check('/decisions/3/answer', 'token=tk&text=hi'), CALLS[0].url, CALLS[0].init.headers['Content-Type'], CALLS[0].body);
      return out;""")
    assert got == ["ok", "ok", "ok", 0, "ok", "/secret/check?for=%2Fdecisions%2F3%2Fanswer", "application/x-www-form-urlencoded", "token=tk&text=hi"]


def test_check_answers_what_the_person_chose_and_ok_when_unreachable():
    got = _run("""
      SECRET = {'/secret/check': no()}; var b = 'token=tk&text=hi', out = [], p;
      p = S.check('/decisions/3/answer', b); await press('allow'); out.push(await p, String(CALLS[1].body));
      p = S.check('/decisions/3/answer', b); await press('edit'); out.push(await p);
      SECRET = {'/secret/check': 'down'}; out.push(await S.check('/x', b));
      SECRET = {'/secret/check': [500, 'x']}; out.push(await S.check('/x', b)); return out;""")
    assert got == ["allow", "token=tk&sum=" + "a" * 32, "edit", "ok", "ok"]


def test_check_sends_only_the_part_of_a_file_the_server_reads():
    got = _run("""
      S.pure.K.scan = 8; SECRET = {'/secret/check': [200, {ok: true}]};
      var fd = new FormData(); fd.append('token', 'tk'); fd.append('img', new File(['0123456789abcdef'], 'a.txt')); fd.append('img', new File(['x'], 'b.txt'));
      await S.check('/issues/7/file', fd); var fs = CALLS[0].body.getAll('img');
      return [fs.map(function(f){ return [f.name, f.size]; }), fd.getAll('img')[0].size];""")
    assert got == [[["a.txt", 9], ["b.txt", 1]], 16]


# ── 화면째 보내는 폼 ──
_FORM = """
  function form(o){ var f = new El('form'); f.method = 'post'; f.action = 'http://wd.test/issues/7'; f.sent = []; f.target = ''; f.onsubmit = null;
    var t = {tagName: 'TEXTAREA', name: 'body', value: o && o.text !== undefined ? o.text : 'hi', disabled: false};
    f.elements = [{tagName: 'INPUT', type: 'hidden', name: 'token', value: 'tk'}, t]; f.getAttribute = function(k){ return k === 'action' ? (o && o.action || '/issues/7') : this.attrs[k] || null; };
    f.pairs = function(){ return f.elements.map(function(e){ return [e.name, e.value]; }); }; f.action = 'http://wd.test' + (o && o.action || '/issues/7');
    f.requestSubmit = function(b){ go(f, b); }; return f; }
  var RealFD = FormData; FormData = function(f){ var d = new RealFD(); if(f && f.pairs)f.pairs().forEach(function(p){ d.append(p[0], p[1]); }); return d; };
  /* 문서 듣개가 차례로 돌고, 막히지 않았으면 브라우저가 보낸다 */
  function go(f, b){ var e = {type: 'submit', target: f, submitter: b || null, defaultPrevented: false, preventDefault: function(){ this.defaultPrevented = true; }};
    (LS.submit || []).slice().forEach(function(h){ h(e); }); (DS.submit || []).slice().forEach(function(h){ h(e); }); if(!e.defaultPrevented)f.sent.push(b || null); return e; }
  /* 사람이 누른 제출 — 누름이 앞선다 */
  function hit(f, b){ (LS.pointerdown || []).forEach(function(h){ h({type: 'pointerdown'}); }); return go(f, b); }
"""


def test_a_whole_page_form_is_asked_before_it_leaves():
    """막히면 화면이 넘어가지 않아 친 글과 고른 파일이 남는다. 지나가면 처음 누른 그대로 보낸다."""
    got = _run(_FORM + """
      var f = form(), b = Object.assign(new El('button'), {form: f}), out = [];
      SECRET = {'/secret/check': no()}; hit(f, b); out.push(b.disabled); await press('edit'); out.push(b.disabled, f.sent.length);
      hit(f, b); hit(f, b); await press('allow'); out.push(f.sent.length, f.sent[0] === b, SHOWN.length);
      SECRET = {'/secret/check': [200, {ok: true}]}; hit(f, b); await rest(); out.push(f.sent.length); return out;""")
    assert got == [True, False, 0, 1, True, 2, 2]


def test_forms_that_are_not_asked():
    """글이 없는 폼, 비밀값 화면 자신, 다른 스크립트가 받은 폼은 그대로 둔다."""
    got = _run(_FORM + """
      var a = form({text: ' '}), b = form({action: '/secret/9'}), c = form(); go(a); go(b);
      document.addEventListener('submit', function(e){ if(e.target === c)e.preventDefault(); }); go(c); await rest();
      return [a.sent.length, b.sent.length, c.sent.length, CALLS.length];""")
    assert got == [1, 1, 0, 0]


def test_where_it_is_loaded():
    import desk
    assert ui.SECRETGATE_JS in ui.SHELL_JS_PARTS and ui.SECRETGATE_CSS in ui.SHELL_CSS
    assert ui.SHELL_JS_PARTS.index(ui.SECRETGATE_JS) < ui.SHELL_JS_PARTS.index(ui.BACKLAYER_JS)      # 위에 뜨는 층이라 Esc 를 먼저 받는다
    assert "SECRETGATE_JS_URL" in __import__("inspect").getsource(desk.render_shell)                 # 새 이슈 창은 셸 문서에서 보낸다
    assert "wdSecret" in ui.shell_asset(ui.SHARE_JS_URL[len("/assets/"):])[0].decode()
