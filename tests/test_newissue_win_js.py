"""새 이슈 창 속(이슈 #20485 판 2 3-1) 작업 3 — `web/newissue.js` 의 DOM 없는 조각과 못 받음 몸을 node 위에서 잰다.

설계서 `specs/2026-12-18-newissue-popup-design.md` 9·10·13절."""
import json
import shutil
import subprocess

import pytest

import plugin_registry
import ui
from test_decpanel_js import needs_browser
from test_keep_js import _drive, token  # noqa: F401 — 픽스처
from test_newissue_2344 import no_launch  # noqa: F401 — 픽스처


def _run(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — newissue.js 검사를 건너뛴다")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _pure(expr):
    return _run("var W = {}; (new Function('window', 'document', %s))(W, undefined);"
                "console.log(JSON.stringify(W.WdNewIssuePure.%s));" % (json.dumps(ui.NEWDRAFT_JS + ui.NEWISSUE_JS), expr))


R = {"issue": 42, "title": "가" * 45, "talk": "/issues/42/talk"}


@pytest.mark.parametrize("kind,n,where,line,href,label", [
    ("save", 0, False, "담았다 · 세션은 띄우지 않았다", "/issues/42", "열기"),
    ("save", 2, True, "담았다 · 세션은 띄우지 않았다 · 첨부 2 · 보던 화면 적음", "/issues/42", "열기"),
    ("launch", 0, False, "세션을 띄웠다 — 띄우기 기본값(opus · high)", "/issues/42/talk", "대화 열기"),
    ("waiting", 0, False, "담았다 · API 자리가 나면 세션을 띄운다", "/issues/42", "이슈 열기"),
    ("refine", 0, False, "담았다 · 다듬는 세션이 돈다. 다 다듬으면 원 이슈는 닫히고 새 이슈가 선다", "/issues/42", "열기"),
    ("toclaude", 0, False, "담았다 · 처리 주체를 클로드로 맡겼다", "/issues/42", "열기"),
    ("failclose", 3, False, "담겼다 — 파일 3개는 못 올렸고 세션은 띄우지 않았다", "/issues/42", "이슈 열기"),
])
def test_done_lines_second_line_is_never_cut(kind, n, where, line, href, label):
    got = _pure(f"doneLines({json.dumps(kind)}, {json.dumps(R)}, {n}, {json.dumps(where)}, 'opus · high')")
    assert got["line"] == line and "…" not in got["line"]
    assert (got["href"], got["label"]) == (href, label)
    assert got["head"] == "#42 「" + "가" * 40 + "…」"                      # 제목만 40자에서 자른다


def _expr(expr):
    """`P` 가 순수 조각인 식 하나."""
    return _run("var W = {}; (new Function('window', 'document', %s))(W, undefined); var P = W.WdNewIssuePure;"
                "console.log(JSON.stringify(%s));" % (json.dumps(ui.NEWDRAFT_JS + ui.NEWISSUE_JS), expr))


def test_done_lines_agent_word_follows_driver():
    got = _pure("doneLines('toclaude', %s, 0, false, '', '세션')" % json.dumps(R))
    assert got["line"] == "담았다 · 처리 주체를 세션으로 맡겼다"


def test_swap_ok_only_for_an_untouched_form():
    r = _expr("""[{text: '', files: 0, mode: 'edit'}, {text: '  ', files: 0, mode: 'edit'}, {text: '글', files: 0, mode: 'edit'},
      {text: '', files: 1, mode: 'edit'}, {text: '', files: 0, mode: 'edit', composing: true}, {text: '', files: 0, mode: 'sending'},
      {text: '', files: 0, mode: 'fail'}].map(P.swapOk)""")
    assert r == [True, True, False, False, False, False, False]


def test_mark_lifetime_is_one_hour():
    assert _expr("[P.sendsOf({at: 5, title: 'a'}, 9).length, P.sendsOf(null, 9), P.sendsOf([{at: 5}, null], 5 + 14 * 86400000), P.sending({up: 0}, 9), P.sending({up: 5}, 9), P.sending({up: 5}, 90005)]") \
        == [1, [], [], False, True, False]
    assert _expr("[P.grew('hello', 'hel'), P.grew('hel ', 'hel'), P.grew('다른 글', 'hel'), P.grew(null, 'hel')]") == [True, True, False, False]
    r = _expr("[P.fresh(1000, 1000), P.fresh(1000, 1000 + 3599999), P.fresh(1000, 1000 + 3600000), P.fresh(0, 5), P.fresh(2000, 1000), P.MARK_TTL_MS]")
    assert r == [True, True, False, False, False, 3600000]


def test_mid_name_keeps_last_12_in_the_window():
    head, tail = _pure("midName('Screenshot_20261202_213801_Chrome.jpg', 12)")
    assert tail == "1_Chrome.jpg" and head + tail == "Screenshot_20261202_213801_Chrome.jpg"


def test_fail_short_and_launch_now():
    assert _pure("failShort(7, 'launch')") == "#7 은 담겼고 세션은 아직 띄우지 않았다"
    assert "못 올린 파일은 위 첨부 줄에 있다" in _pure("failShort(7, 'save')")
    assert _pure("launchNow('세션은 설정의 띄우기 기본값(지금 opus · high)으로 뜨고')") == "opus · high"


_FAKE = r"""
var store = {'wd-new-draft': '앞서 쓰던 제목\n본문 <b>'};
function El(){ var e = {innerHTML: '', listeners: {}, addEventListener: function(k, f){ (this.listeners[k] = this.listeners[k] || []).push(f); },
  closest: function(){ return null; }, querySelector: function(){ return null; }, contains: function(){ return false; }}; return e; }
var slot = El();
var document = {addEventListener: function(){}, createElement: function(){ return El(); }, querySelector: function(){ return null; }, body: El()};
var window = {document: document, sessionStorage: {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = v; },
  removeItem: function(k){ delete store[k]; }}, FormData: function(){}, fetch: function(){ return Promise.reject(new Error('down')); }};
(new Function('window', 'document', SRC))(window, document);
window.WdNewIssue.attach(slot, {base: '', back: function(){ return '/merge'; }, q: '', close: function(){}, doc: document});
var first = slot.innerHTML;
setTimeout(function(){ console.log(JSON.stringify({first: first, after: slot.innerHTML})); }, 20);
"""


def test_attach_shows_loading_then_load_error_with_the_kept_draft():
    got = _run(_FAKE.replace("SRC", json.dumps(ui.NEWDRAFT_JS + ui.NEWISSUE_JS)))
    assert "새 이슈 창을 받는 중" in got["first"] and "progress_activity" in got["first"]
    after = got["after"]
    assert "새 이슈 양식을 받지 못했다 — 연결을 확인한다" in after
    assert "다시 받기" in after and "replay" in after and "글 복사" in after and "data-niw-reload" in after
    assert "앞서 쓰던 제목\n본문 &lt;b&gt;" in after and "readonly" in after
    assert "이슈 화면에서 열기" not in after                                   # 셋째 길은 걷었다(설계서 4절)


_LEFT = r"""
var asked = [];
function open(store, q, resp){
  return function(next){
    var slot = El();
    var document = {addEventListener: function(){}, createElement: function(){ return El(); }, querySelector: function(){ return null; }, body: El()};
    var window = {document: document, sessionStorage: {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = v; },
      removeItem: function(k){ delete store[k]; }}, FormData: function(){}, fetch: function(u){ asked.push(u.split('&').slice(2).join('&')); return resp(); }};
    (new Function('window', 'document', SRC))(window, document);
    window.WdNewIssue.attach(slot, {base: '', back: function(){ return '/x'; }, q: q, close: function(){}, doc: document});
    setTimeout(function(){ next(slot.innerHTML, store); }, 20);
  };
}
var down = function(){ return Promise.reject(new Error('down')); };
var gone = function(){ return Promise.resolve({ok: false, status: 404, text: function(){ return Promise.resolve(''); }}); };
var kept = function(){ return {'wd-new-left': JSON.stringify({q: 'new=shop', k: 'wd-new-draft:shop/:'}), 'wd-new-draft:shop/:': '저장소 창에서 쓰던 글'}; };
"""


def test_plain_open_returns_to_the_window_whose_draft_was_left():
    """「쓰던 글은 남겨 두었다 — 새 이슈로 다시 연다」가 빈 창을 열던 것(이슈 #20680 A20) — 글이 남은 창을 연다. 글이 없거나 다른 창을 청하면 그대로다."""
    head = _FAKE[:_FAKE.index("var slot = El();")]
    got = _run((head + _LEFT).replace("SRC", json.dumps(ui.NEWDRAFT_JS + ui.NEWISSUE_JS)) + r"""
      var empty = kept(); delete empty['wd-new-draft:shop/:'];
      open(kept(), '', down)(function(html){
        open(empty, '', down)(function(){
          open(kept(), 'new=other', down)(function(){
            open(kept(), '', gone)(function(h404, st){
              console.log(JSON.stringify({asked: asked, html: html, h404: h404, left: 'wd-new-left' in st}));
            }); }); }); });
    """)
    assert got["asked"] == ["new=shop", "", "new=other", "new=shop"]
    assert "저장소 창에서 쓰던 글" in got["html"]                                  # 못 받아도 쓰던 글은 보인다
    assert "저장소 창에서 쓰던 글" in got["h404"] and got["left"] is False         # 채울 것이 없어졌으면 다음엔 빈 창이다


def test_opening_from_a_phone_sheet_closes_the_sheet_first():
    """폰 저장소 판의 「새 이슈 맡기기」가 판 뒤에 창을 열던 것(이슈 #20680 A19)."""
    wire = ui.SECWIN_JS[ui.SECWIN_JS.index("function newWire("):]
    assert wire.index("a.closest('.sheet')") < wire.index("W.esqSheet.close('act')") < wire.index("openNew({origin: a")


# ── 정리한 글로 채운 창과 「따로 만들기」(이슈 #20856) ─────────────────────────

_SEED = r"""
var asked = [], sent = [], events = [], toasts = [], closes = [], opens = [], asks = [], store = {}, focused = [], F = null, shown = true, yes = true, release = null;
globalThis.FormData = function(){ var a = {}; sent.push(a); this.append = function(k, v){ a[k] = v; }; };
function El(attrs, kids){
  return {innerHTML: '', textContent: '', value: '', defaultValue: '', listeners: {}, attrs: attrs || {}, kids: kids || null, hidden: false, disabled: false,
    getAttribute: function(k){ return k in this.attrs ? this.attrs[k] : null; },
    setAttribute: function(k, v){ this.attrs[k] = String(v); }, removeAttribute: function(k){ delete this.attrs[k]; },
    hasAttribute: function(k){ return k in this.attrs; },
    addEventListener: function(k, f){ (this.listeners[k] = this.listeners[k] || []).push(f); }, dispatchEvent: function(){ return true; },
    querySelector: function(s){ return this.kids ? this.kids[s] || null : El(); },
    querySelectorAll: function(){ return []; }, closest: function(s){ return this.is === s ? this : null; }, contains: function(){ return false; },
    appendChild: function(x){ x.parentNode = this; }, insertBefore: function(){}, insertAdjacentHTML: function(){},
    focus: function(){ focused.push(this.nm || ''); }, setSelectionRange: function(a, b){ this.sel = [a, b]; }, classList: {toggle: function(){}}};
}
/* 조각 하나의 폼 — {seed, then, text, each, factory, after} */
function form(o){
  var kids = {}, inputs = {token: 'TOK', back: '/thoughts'};
  ['textarea[name=text]', 'input[name=token]', 'input[name=back]', '[data-ni-title]', '[data-ni-n]', '[data-ni-files]', '[data-ni-pick]',
   '[data-ni-alert]', '[data-ni-bt]', '[data-ni-steps]'].forEach(function(k){ kids[k] = El(); });
  var T = kids['textarea[name=text]']; T.value = T.defaultValue = o.text || ''; T.nm = '글 칸';
  kids['input[name=token]'].value = 'TOK'; kids['input[name=back]'].value = '/thoughts';
  if (o.seed) { inputs.seed = o.seed; kids['input[name=seed]'] = El(); kids['input[name=seed]'].value = o.seed; kids['[data-ni-from]'] = El(); kids['[data-ni-from]'].nm = '채운 줄'; }
  if (o.factory) { inputs.factory = o.factory; kids['input[name=factory]'] = El(); }
  if (o.each) kids['[data-ni-each]'] = El();
  var f = El({action: '/issues/new', 'data-max-file': '1000', 'data-max-total': '1000', 'data-max-n': '5', 'data-ni-after': o.after || 'stay'}, kids);
  if (o.seed) f.attrs['data-ni-preset'] = 'seed/' + o.seed;
  if (o.factory) f.attrs['data-ni-preset'] = 'factory/';
  if (o.then) f.attrs['data-ni-then'] = o.then;
  f.querySelectorAll = function(s){
    if (s.indexOf('input[name=home_key]') < 0) return [];
    return Object.keys(inputs).filter(function(n){ return s.indexOf('input[name=' + n + ']') >= 0; }).map(function(n){ return {name: n, value: inputs[n]}; });
  };
  f.T = T; f.box = kids['[data-ni-alert]'].attrs; f.bt = kids['[data-ni-bt]'];
  return f;
}
var doc = {addEventListener: function(){}, querySelector: function(){ return null; }, body: El(), createElement: function(){
  var b = El();
  b.querySelector = function(s){
    var no = /^\[data-(filed|gone)\]/.test(s) && new RegExp('data-' + s.slice(6, -1) + '="([^"]*)"').exec(b.innerHTML);
    if (/^\[data-(filed|gone)\]/.test(s)) return no && El({'data-filed': (/data-filed="(\d+)"/.exec(b.innerHTML) || [])[1], 'data-gone': (/data-gone="([^"]*)"/.exec(b.innerHTML) || [])[1]});
    if (s !== 'form.ni') return El(); try { return form(JSON.parse(b.innerHTML)); } catch (e) { return null; } };
  Object.defineProperty(b, 'textContent', {get: function(){ return b.innerHTML.replace(/<[^>]+>/g, ''); }, set: function(){}});
  return b; }};
doc.body.appendChild = function(x){ toasts.push(x.innerHTML.replace(/<[^>]+>/g, '|').replace(/\|+/g, '|')); };
var slot = El({}, {}); slot.appendChild = function(x){ x.parentNode = slot; F = x; };
var inner = ''; Object.defineProperty(slot, 'innerHTML', {get: function(){ return inner; }, set: function(h){ inner = h; if (F) F.parentNode = null; }});
var window = {document: doc, sessionStorage: {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = v; },
    removeItem: function(k){ delete store[k]; }}, confirm: function(t){ asks.push(t); return yes; }, wdSecWin: {isNewOpen: function(){ return shown; }}, esqFeel: {K: {again: -1}},
  fetch: function(url, o){
    if (!o.method) {
      asked.push(url.split('&').slice(2).join('&')); var g = FRAGS.shift();
      if (!g) return Promise.reject(new Error('down'));
      var a = {ok: !g.why, status: g.status || 200, text: function(){ return Promise.resolve(g.why || JSON.stringify(g)); }};
      return g.hold ? new Promise(function(res){ release = function(){ res(a); return tick(); }; }) : Promise.resolve(a);
    }
    var r = REPLIES.shift();
    return r ? Promise.resolve({status: 200, json: function(){ return Promise.resolve(r); }}) : Promise.reject(new Error('down'));
  }};
var screenDoc = {title: '아이디어', defaultView: {CustomEvent: function(type, o){ this.type = type; this.detail = o.detail; }, location: {pathname: '/thoughts'}},
  dispatchEvent: function(e){ if (e.type === 'wd:issue-made') events.push(e.detail); return true; }};
function close(how){ closes.push(how); shown = false; window.WdNewIssue.onClose(how); }
function env(q){ return {base: '', back: function(){ return '/thoughts'; }, q: q, close: close, open: function(h){ opens.push(h); }, doc: doc, screen: function(){ return screenDoc; },
  phone: function(){ return PHONE; }}; }
var tick = function(){ return new Promise(function(r){ setTimeout(r, 5); }); };      /* 느린 PC 에서는 5ms 가 답과 한꺼번에 끝난다 — `again` 을 음수로 두어 「막 선 자리」를 끈다 */
function open(q){ shown = true; window.WdNewIssue.attach(slot, env(q)); return tick(); }
function press(a){ F.listeners.submit[0]({preventDefault: function(){}, submitter: El({'data-ni-act': a})}); return tick(); }
function on(el, sel){ var t = El(); t.is = sel; el.listeners.click.forEach(function(f){ f({preventDefault: function(){}, target: t}); }); return tick(); }
var each = function(){ return on(F, '[data-ni-each]'); }, err = function(s){ return on(slot, s); };
/* 창에서 누른 키 — `hold` 는 누른 채라 되풀이된 것이다. 채운 단추가 있으면 `requestSubmit` 이 폼의 제출로 간다 */
function key(hold, ctrl, el){
  var e = {key: 'Enter', ctrlKey: ctrl !== false, repeat: !!hold, target: el || F.T, eaten: false, preventDefault: function(){ this.eaten = true; }, stopPropagation: function(){}}, f = F;
  f.requestSubmit = function(){ f.listeners.submit[0]({preventDefault: function(){}, submitter: El({'data-ni-act': 'save'})}); };
  f.kids['button[type=submit]:not(:disabled)'] = El();
  slot.listeners.keydown.forEach(function(g){ g(e); }); return tick().then(function(){ return e.eaten; });
}
function type(t){ F.T.value = t; F.listeners.input.forEach(function(f){ f({target: F.T}); }); }
function add(){ var p = F.kids['[data-ni-pick]']; p.files = [{name: 'a.txt', size: 3}]; p.listeners.change[0](); }
var out = {};
(new Function('window', 'document', SRC))(window, doc);
(async function(){ BODY
  console.log(JSON.stringify(Object.assign({asked: asked, sent: sent, events: events, toasts: toasts, closes: closes, opens: opens, asks: asks, focused: focused,
    keys: Object.keys(store).filter(function(k){ return /draft|files|left/.test(k); }), slot: slot.innerHTML}, out)));
  process.exit(0);
})();
"""

ALL = {"seed": "a,b,c", "text": "묶은 제목\n본문", "each": True}
A = {"seed": "a", "then": "b,c", "text": "가 제목\n가 본문"}
B = {"seed": "b", "then": "c", "text": "나 제목\n나 본문"}
C = {"seed": "c", "text": "다 제목\n다 본문"}


def _ok(n, **kw):
    return {"ok": True, "issue": n, "title": f"제목 {n}", "uploaded": [], "failed": [], **kw}


def _seed(body, frags, replies=(), phone=False):
    js = (_SEED.replace("BODY", body).replace("FRAGS", "FR").replace("REPLIES", "RE").replace("PHONE", json.dumps(phone))
          .replace("SRC)", json.dumps(ui.NEWDRAFT_JS + ui.NEWISSUE_JS) + ")"))
    return _run(f"var FR = {json.dumps(list(frags))}, RE = {json.dumps(list(replies))};" + js)


def test_씨앗이_보내기에_실린다():
    got = _seed("await open('seed=a'); await press('refine'); await press('save');", [{"seed": "a", "text": "가 제목"}], [_ok(7)])
    assert [s["seed"] for s in got["sent"]] == ["a"]                          # 다듬어 담기는 이 갈래에서 안 나간다
    assert got["closes"] == ["done"] and len(got["asked"]) == 1


def test_따로_만들기는_다음_것을_받는다():
    got = _seed("await open('seed=a,b,c'); await each(); await press('save'); out.mid = closes.length; await press('save'); await press('save');",
                [ALL, A, B, C], [_ok(1), _ok(2), _ok(3)])
    assert got["asked"] == ["seed=a,b,c", "seed=a&then=b,c&of=3", "seed=b&then=c&of=3", "seed=c&of=3"]
    assert [s["seed"] for s in got["sent"]] == ["a", "b", "c"]
    assert got["mid"] == 0 and got["closes"] == ["done"] and got["asks"] == []
    assert len(got["toasts"]) == 3 and "#1 「제목 1」" in got["toasts"][0] and "담았다 · 세션은 띄우지 않았다" in got["toasts"][0]


def test_고친_글이나_파일이_있으면_따로_만들기_앞에_묻는다():
    got = _seed("""await open('seed=a,b,c'); type('고친 제목'); yes = false; await each(); out.kept = [asked.length, F.T.value];
      yes = true; await each(); out.keys0 = Object.keys(store).filter(function(k){ return /draft|left/.test(k); });
      await press('save'); add(); await press('save');""", [ALL, A, B, C], [_ok(1), _ok(2)])
    assert got["kept"] == [1, "고친 제목"] and len(got["asks"]) == 2 and got["keys0"] == []
    assert got["asked"][1:3] == ["seed=a&then=b,c&of=3", "seed=b&then=c&of=3"]
    assert "files" not in got["sent"][0] and got["sent"][1]["files"]["name"] == "a.txt"
    got = _seed("await open('seed=a,b,c'); add(); yes = false; await each();", [ALL])
    assert len(got["asks"]) == 1 and len(got["asked"]) == 1


def test_세션_시작도_마지막_전에는_안_옮긴다():
    talk = {"launched": True}
    got = _seed("await open('seed=b&then=c&of=3'); await press('launch'); out.mid = [opens.length, closes.length]; await press('launch');",
                [{**B, "after": "talk"}, {**C, "after": "talk"}], [_ok(2, talk="/issues/2/talk", **talk), _ok(3, talk="/issues/3/talk", **talk)])
    assert got["mid"] == [0, 0] and got["asked"][1] == "seed=c&of=3"
    assert "세션을 띄웠다" in got["toasts"][0] and len(got["toasts"]) == 1
    assert got["opens"] == ["/issues/3/talk"] and got["closes"] == ["done"]


@pytest.mark.parametrize("reply,act", [
    (_ok(1, failed=[{"name": "a.txt", "why": "안 됨"}]), "retry"),                        # 첨부 실패
    (_ok(1, launched=False, why="자리 없음"), "next"),                                    # 띄우기 실패
    (None, "resend"),                                                                    # 답 없음
])
def test_실패하면_다음으로_안_넘어간다(reply, act):
    got = _seed("await open('seed=a&then=b,c&of=3'); add(); await press('launch'); out.bt = F.bt.innerHTML; close('x'); await tick();", [A, B], [reply])
    assert len(got["asked"]) == 1 and len(got["sent"]) == 1                              # 창을 닫아도 나머지는 만들지 않는다
    assert f'data-ni-act="{act}"' in got["bt"]


def test_띄우기만_실패한_건에서_다음_건으로_간다():
    got = _seed("await open('seed=a&then=b,c&of=3'); await press('launch'); await press('next'); await press('save');",
                [A, B, C], [_ok(1, launched=False, why="자리 없음"), _ok(2)])
    assert got["asked"][1:] == ["seed=b&then=c&of=3", "seed=c&of=3"] and [s["seed"] for s in got["sent"]] == ["a", "b"]


def test_손대지_않은_채운_창은_다시_열면_새로_채운다():
    got = _seed("await open('seed=a,b,c'); close('x'); await open('seed=a,b,c'); out.now = [F.T.value, F.T.sel];", [ALL, {**ALL, "text": "새 제목\n본문"}])
    assert got["now"] == ["새 제목\n본문", [0, 4]] and got["keys"] == []


def test_보내는_중에_닫으면_나머지를_받지_않는다():
    got = _seed("await open('seed=a&then=b,c&of=3'); var p = press('save'); close('x'); await p;", [A, B], [_ok(1)])
    assert len(got["asked"]) == 1 and len(got["sent"]) == 1 and "#1" in got["toasts"][-1]


def test_보내는_중에_닫았다가_다시_열어도_차례는_끝나_있다():
    body = "await open('seed=a&then=b,c&of=3'); var p = press(ACT); close('x'); shown = true; window.WdNewIssue.attach(slot, env('')); await p; await tick();"
    got = _seed(body.replace("ACT", "'save'"), [A, {"text": ""}, B], [_ok(1)])
    assert got["asked"] == ["seed=a&then=b,c&of=3", ""] and len(got["sent"]) == 1 and "#1" in got["toasts"][-1]
    got = _seed(body.replace("ACT", "'launch'"), [{**A, "after": "talk"}, {"text": ""}, B], [_ok(1, launched=True, talk="/issues/1/talk")])
    assert got["opens"] == [] and "세션을 띄웠다" in got["toasts"][-1]              # 끊긴 차례의 것도 마지막 건이 아니라 안 옮긴다


def test_닫은_사이_거절된_것을_다시_담으면_차례가_이어진다():
    got = _seed("await open('seed=a&then=b,c&of=3'); type('고친 가'); var p = press('save'); close('x'); await p; await open(''); out.back = F.T.value; await press('save');",
                [A, A, B], [{"ok": False, "why": "거절"}, _ok(1)])
    assert got["back"] == "고친 가" and [x["seed"] for x in got["sent"]] == ["a", "a"] and got["asked"][-1] == "seed=b&then=c&of=3"


def test_누른_채로_둔_키는_다음_건을_담지_않는다():
    go = "await open('seed=a&then=b,c&of=3');"
    got = _seed(go + "await key(); out.eaten = [await key(true), await key(true), await key(true, false)]; out.mid = sent.length; await key(); out.fresh = await key(true, false);",
                [A, B, C], [_ok(1), _ok(2), _ok(3)])
    assert got["eaten"] == [True, True, True] and got["mid"] == 1                 # 셋째는 Ctrl 만 뗀 채 — 다음 글에 빈 줄이 들지 않는다
    assert [x["seed"] for x in got["sent"]] == ["a", "b"]                         # 새로 누른 것은 듣는다
    # 글 칸에서 Enter 를 눌러 빈 줄을 여럿 넣는 것은 그대로다
    assert _seed("await open(''); out.e = [await key(false, false), await key(true, false)];", [{"text": ""}])["e"] == [False, False]
    # 단추에 선 초점에서 누른 채로 둔 Enter 도 막는다
    assert _seed(go + "var b = El(); b.is = 'button,a'; out.e = await key(true, false, b);", [A])["e"] is True


def test_두_번_누름이_다음_건을_담지_않는다():
    set_ = "window.esqFeel.K.again = 60; var wait = function(){ return new Promise(function(r){ setTimeout(r, 80); }); };"
    got = _seed(set_ + "await open('seed=a&then=b,c&of=3'); await press('save'); await press('save'); out.mid = sent.length; await wait(); await press('save');",
                [A, B, C], [_ok(1), _ok(2)])
    assert got["mid"] == 1 and [x["seed"] for x in got["sent"]] == ["a", "b"]      # 첫 건은 막 열려도 바로 담긴다
    bad = {"status": 404, "why": "글이 없다"}
    got = _seed(set_ + "await open('seed=a&then=b,c&of=3'); await press('save'); await wait(); await err('[data-niw-next]'); await err('[data-niw-next]'); out.slot0 = slot.innerHTML;",
                [{**A, "then": "b,c,d"}, bad, bad, C], [_ok(1)])
    assert got["asked"][-1] == "seed=c&then=d&of=3"                                # 못 연 것을 건너뛰는 단추도 같다


def test_못_받은_자리에_놓은_파일은_건너뛰면_버린다():
    body = "await open('seed=a&then=b,c&of=3'); await press('save'); window.WdNewIssue.files([{name: 'b.txt', size: 3}]); await err('%s'); await press('save');"
    got = _seed(body % "[data-niw-next]", [A, None, C], [_ok(1), _ok(3)])
    assert got["sent"][1]["seed"] == "c" and "files" not in got["sent"][1]
    got = _seed(body % "[data-niw-reload]", [A, None, B, C], [_ok(1), _ok(2)])
    assert got["sent"][1]["seed"] == "b" and got["sent"][1]["files"]["name"] == "b.txt"


def test_담긴_뒤_멈춘_자리의_글_칸은_못_고친다():
    no = _ok(1, launched=False, why="자리 없음")
    ro = "await press('launch'); out.ro = [F.T.readOnly]; %s out.ro.push(!!F.T.readOnly);"
    assert _seed("await open('seed=a&then=b,c&of=3');" + ro % "await press('next');", [A, B], [no])["ro"] == [True, False]
    assert _seed("await open('seed=a');" + ro % "", [{"seed": "a", "text": "가"}], [no])["ro"] == [False, False]      # 이을 것이 없으면 그대로다


def test_닫은_뒤에_온_이미_간_답은_알림이_말한다():
    no = {"ok": False, "why": "이미 이슈 #40 로 만든 것이 있다", "filed": 40}
    body = "await open('%s'); var p = press('save'); close('x'); await p; out.text = F.T.value;"
    got = _seed(body % "seed=a", [{"seed": "a", "text": "가"}], [no])
    assert len(got["toasts"]) == 1 and "이미 이슈 #40 로 만든 것이 있다" in got["toasts"][0] and "이슈 열기" in got["toasts"][0] and got["text"] == ""
    assert _seed(body % "factory=1", [{"factory": "[]", "text": "공장값"}], [no])["toasts"] == []


def test_이미_간_것은_다음_건으로_갈_수_있다():
    """답이 409 인 것과 조각이 409 인 것 — 어느 쪽이든 그 이슈로 가는 길과 다음 건으로 가는 길이 선다."""
    no = {"ok": False, "why": "이미 이슈 #40 로 만든 것이 있다", "filed": 40}
    got = _seed("await open('seed=a&then=b,c&of=3'); await press('save'); out.alert = F.box['data-msg']; out.bt = F.bt.innerHTML; await press('next');"
                "out.err = slot.innerHTML; await err('[data-niw-next]');",
                [A, {"status": 409, "why": '<p data-filed="41">이미 이슈 #40 말고 다른 것으로 갔다</p>'}, C], [no])
    assert "#40" in got["alert"] and "이슈 열기" in got["bt"] and "다음 건으로" in got["bt"]
    assert "3건 중 2번째를 열지 못했다 — 이미 이슈 #40 말고" in got["err"] and 'href="/issues/41"' in got["err"] and "다시 받기" not in got["err"]
    assert got["asked"][1:] == ["seed=b&then=c&of=3", "seed=c&of=3"]
    assert got["events"] == [{"issue": 40, "factory": False, "seed": "a", "filed": True, "gone": []},
                             {"issue": 41, "factory": False, "seed": "b", "filed": True, "gone": []}]


def test_거절당한_사건은_만든_사건과_갈린다():
    """여럿 가운데 하나가 이미 이슈가 됐다 — 만든 것으로 알리면 화면이 나머지까지 고른 것에서 뺀다."""
    no = {"ok": False, "why": "이미 이슈 #40 로 만든 것이 있다", "filed": 40, "gone": ["b"]}
    want = [{"issue": 40, "factory": False, "seed": "a,b,c", "filed": True, "gone": ["b"]}]
    assert _seed("await open('seed=a,b,c'); await press('save');", [ALL], [no])["events"] == want
    assert _seed("await open('seed=a,b,c'); var p = press('save'); close('x'); await p;", [ALL], [no])["events"] == want
    frag = {"status": 409, "why": '<p data-filed="40" data-gone="b,c">이미 이슈 #40 로 만든 것이 있다</p>'}
    assert _seed("await open('seed=a,b,c');", [frag])["events"] == [{**want[0], "gone": ["b", "c"]}]
    fac = {"ok": False, "why": "이미 올린 공장값이다 #9", "filed": 9}
    assert _seed("await open('factory=1'); await press('save');", [{"factory": "[]", "text": "공장값"}], [fac])["events"] == [{"issue": 9, "factory": True}]


def test_없어진_것의_거절도_그것만_알린다():
    """지웠거나 다시 쓴 것 — 이슈 번호 없이(`issue` 0) 없는 것만 알려, 화면이 그것만 고른 데서 뺀다."""
    want = [{"issue": 0, "factory": False, "seed": "a,b,c", "filed": True, "gone": ["b"]}]
    frag = {"status": 404, "why": '<p data-gone="b">고른 것 가운데 1건은 지웠거나 다시 써서 없다</p>'}
    got = _seed("await open('seed=a,b,c');", [frag])
    assert got["events"] == want and "이슈 열기" not in got["slot"]
    no = {"ok": False, "why": "고른 것 가운데 1건은 지웠거나 다시 써서 없다", "gone": ["b"]}
    assert _seed("await open('seed=a,b,c'); await press('save');", [ALL], [no])["events"] == want


@pytest.mark.parametrize("bad", [{"status": 404, "why": "글이 없다"}, {"status": 500, "why": "읽지 못했다"}, None])
def test_다음_조각을_못_받으면_어느_것인지_말하고_건너뛸_수_있다(bad):
    got = _seed("await open('seed=a&then=b,c&of=3'); await press('save'); out.err = slot.innerHTML; await err('[data-niw-reload]'); await err('[data-niw-next]');",
                [A, bad, bad, C], [_ok(1)])
    assert "3건 중 2번째를 열지 못했다 — " in got["err"] and "다시 받기" in got["err"] and "다음 건으로" in got["err"]
    assert got["asked"][1:] == ["seed=b&then=c&of=3"] * 2 + ["seed=c&of=3"]
    last = _seed("await open('seed=c&of=3');", [bad])
    assert "3건 중 3번째" in last["slot"] and "다음 건으로" not in last["slot"]


def test_만든_사건에_씨앗이_실린다():
    got = _seed("await open('seed=a&then=b,c&of=3'); await press('save'); await press('save');", [A, B, C], [_ok(1), _ok(2)])
    assert got["events"] == [{"issue": 1, "factory": False, "seed": "a"}, {"issue": 2, "factory": False, "seed": "b"}]


def test_표시를_못_적었으면_알림의_둘째_줄이_말한다():
    warn = "이슈는 만들었고 아이디어 쪽 표시만 못 했다"
    got = _seed("await open('seed=a'); await press('save');", [{"seed": "a", "text": "가"}], [_ok(1, warn=warn)])
    assert f"담았다 · 세션은 띄우지 않았다 · {warn}" in got["toasts"][0]
    got = _seed("await open('seed=a'); await press('launch');", [{"seed": "a", "text": "가", "after": "talk"}], [_ok(1, warn=warn, launched=True, talk="/issues/1/talk")])
    assert warn in got["toasts"][0] and got["opens"] == []                     # 대화로 옮기면 그 말이 사라진다 — 알림의 「대화 열기」로 간다
    got = _seed("await open('seed=a'); await press('launch'); out.alert = F.box['data-msg'];", [{"seed": "a", "text": "가"}], [_ok(1, warn=warn, launched=False, why="자리 없음")])
    assert warn in got["alert"]


def test_끝난_씨앗은_남은_글로_다시_열리지_않는다():
    """고쳐 두고 닫은 창을 다시 열어 담으면 쓰던 글도 표지도 사라진다. 다른 곳에서 이미 담겼으면 빈 새 이슈가 막히지 않는다."""
    got = _seed("await open('seed=a&then=b,c&of=3'); type('고친 가'); close('x'); await open(''); out.back = F.T.value; await press('save');"
                "close('x'); out.keys0 = Object.keys(store).filter(function(k){ return /draft/.test(k); }); await open('');",
                [A, A, B, {"text": ""}], [_ok(1)])
    assert got["asked"] == ["seed=a&then=b,c&of=3"] * 2 + ["seed=b&then=c&of=3", ""] and got["back"] == "고친 가" and got["keys0"] == []
    no = {"status": 409, "why": '<p data-filed="9">이미 이슈 #9 로 만든 것이 있다</p>'}
    got = _seed("await open('seed=a'); type('고친 가'); close('x'); await open(''); out.err = slot.innerHTML; close('x'); await open('');",
                [{"seed": "a", "text": "가"}, no, {"text": ""}])
    assert got["asked"] == ["seed=a", "seed=a", ""] and "고친 가" in got["err"]


def test_담는_동안_넘어온_글은_끝난_창에_남지_않는다():
    got = _seed("await open('seed=a&then=b&of=2'); var p = press('save'); window.WdNewIssue.fill('옮긴 물음'); await p; out.text = F.T.value;"
                "out.moved = store['wd-new-moved'];", [{**A, "then": "b"}, B], [_ok(1)])
    assert got["text"] == B["text"] and got["moved"] == "옮긴 물음"


def test_여럿을_채운_창은_데스크톱에서_제목이_골라진_채_열린다():
    sel = "out.sel = F.T.sel;"
    assert _seed("await open('seed=a,b,c');" + sel, [ALL])["sel"] == [0, 5]
    n = len(A["text"])
    assert _seed("await open('seed=a');" + sel, [{"seed": "a", "text": A["text"]}])["sel"] == [n, n]
    n = len(ALL["text"])
    assert _seed("await open('seed=a,b,c');" + sel, [ALL], phone=True)["sel"] == [n, n]      # 폰은 여느 채운 창과 같다


def test_차례로_갈_때_폰의_자판을_띄우지_않는다():
    go = "await open('seed=a,b,c'); focused.length = 0; await each(); await press('save');"
    assert _seed(go, [ALL, A, B], [_ok(1)], phone=True)["focused"] == ["채운 줄", "채운 줄"]
    assert _seed(go, [ALL, A, B], [_ok(1)])["focused"] == ["글 칸", "글 칸"]


def test_다른_것으로_다시_열면_새_조각이_올_때까지_앞_폼을_걷는다():
    """창에 앞 폼이 남아 있으면 그 사이의 Ctrl+Enter 와 「담기만」이 앞의 것을 담는다(이슈 #20856)."""
    body = """await open('seed=a'); type('고친 가'); close('x'); focused.length = 0; await open(Q);
      out.gap = [F.parentNode === slot, /받는 중/.test(slot.innerHTML)]; out.f0 = focused.slice(); await key(); out.gapSent = sent.length;
      await release(); out.now = [F.parentNode === slot, F.T.value]; out.f1 = focused.slice(); out.kept = store['wd-new-draft:seed/a:' + A0];"""
    a0 = json.dumps(A["text"])
    for q, frag in (("'seed=b'", B), ("''", {"text": "빈 창"})):
        # 빈 질의는 남긴 글의 창으로 가니(#20680), 그 표지를 걷고 연다
        opening = body.replace("await open(Q)", f"delete store['wd-new-left']; await open({q})").replace("A0", a0)
        got = _seed(opening, [A, {**frag, "hold": True}], [_ok(1)])
        assert got["gap"] == [False, True] and got["gapSent"] == 0 and got["sent"] == [] and got["f0"] == []
        assert got["now"] == [True, frag["text"]] and got["f1"] == ["글 칸"] and got["kept"] == "고친 가"


def test_다른_것을_못_받아도_앞의_것은_안_나간다():
    got = _seed("await open('seed=a'); close('x'); await open('seed=b'); await key(); out.n = sent.length;", [A], [_ok(1)])
    assert got["n"] == 0 and "새 이슈 양식을 받지 못했다" in got["slot"]


def test_같은_것으로_다시_열면_앞_폼이_그대로_선다():
    got = _seed("""await open('seed=a'); type('고친 가'); close('x'); await open('seed=a'); out.gap = [F.parentNode === slot, F.T.value];
      await release(); await key();""", [A, {**A, "hold": True}], [_ok(1)])
    assert got["gap"] == [True, "고친 가"] and [s["seed"] for s in got["sent"]] == ["a"]


def test_받는_틈에_앞의_것으로_되돌아오면_놓은_파일과_초점이_산다():
    """떨어져 있던 앞 폼을 되세울 때도 그 틈에 놓은 파일을 붙이고 초점을 준다 — 못 받아 되세울 때도 같다(이슈 #20856)."""
    f = "[{name: 'f.txt', size: 3, type: 'text/plain'}]"
    body = f"""await open('seed=a'); type('고친 가'); close('x'); await open('seed=b'); close('x'); focused.length = 0;
      await open('seed=a'); window.WdNewIssue.files({f}); if (release && FRAGS_HELD) await release(); await tick();
      out.back = [F.parentNode === slot, F.T.value]; out.f1 = focused.slice(); await key();"""
    for held, frags in (("true", [A, {**B, "hold": True}, {**A, "hold": True}]), ("false", [A, {**B, "hold": True}])):
        got = _seed(body.replace("FRAGS_HELD", held), frags, [_ok(1)])
        assert got["back"] == [True, "고친 가"] and got["f1"] == ["글 칸"], held
        assert [(s["seed"], (s.get("files") or {}).get("name")) for s in got["sent"]] == [("a", "f.txt")], held


def test_받는_틈에_넣은_글은_떨어진_앞_폼으로_안_간다():
    got = _seed("""await open('seed=a'); close('x'); await open('seed=b'); window.WdNewIssue.fill('넣은 글'); out.old = F.T.value;
      await release(); out.now = F.T.value;""", [A, {**B, "hold": True}], [])
    assert got["old"] == A["text"] and "넣은 글" in got["now"]


@pytest.mark.parametrize("third", [[], [{"status": 500, "why": "읽지 못했다"}]])      # 망이 끊김 · 서버가 거절
def test_못_받아_되세운_앞_폼도_건넨_글을_받는다(third):
    """떨어진 틈에 건넨 글이 있는데 다시 받기가 실패했다 — 다음에 열 때까지 미루지 않고, 뒤에 다시 받아도 한 번만 붙는다."""
    body = """await open('seed=a'); type('고친 가'); close('x'); await open('seed=b'); close('x');
      var p = open('seed=a'); window.WdNewIssue.fill('넣은 글'); await p; out.now = [F.parentNode === slot, F.T.value];"""
    got = _seed(body, [A, {**B, "hold": True}, *third])
    assert got["now"] == [True, "고친 가\n\n넣은 글"]


def test_거절_글이_닫으면_사라진다고_말하는_것은_씨앗_창뿐이다():
    no = {"ok": False, "why": "이미 이슈 #40 로 만든 것이 있다", "filed": 40}
    body = "await open('%s'); await press('save'); out.alert = F.box['data-msg'];"
    got = _seed(body % "seed=a", [{"seed": "a", "text": "가"}], [no])
    assert got["alert"].startswith(no["why"]) and "창을 닫으면" in got["alert"] and "사라진다" in got["alert"]
    fac = {"ok": False, "why": "이미 올린 공장값이다 #9", "filed": 9}
    assert _seed(body % "factory=1", [{"factory": "[]", "text": "공장값"}], [fac])["alert"] == fac["why"]


def test_공장값_창은_그대로다():
    got = _seed("await open('factory=1'); await press('refine'); await press('save');", [{"factory": "[]", "text": "공장값 바꾸기"}], [_ok(7)])
    assert len(got["sent"]) == 1 and "seed" not in got["sent"][0] and got["sent"][0]["factory"] == "[]"
    assert got["events"] == [{"issue": 7, "factory": True}] and got["closes"] == ["done"]      # `seed` 는 실은 창만 싣는다
    got = _seed("await open(''); await press('save');", [{"text": "그냥"}], [_ok(8)])
    assert "seed" not in got["sent"][0] and got["events"] == [{"issue": 8, "factory": False}] and got["closes"] == ["done"]


class _Topics:
    """가짜 제공자 — 이름이 곧 제목이다."""

    def __init__(self, filed=()):
        self.filed = dict(filed)

    def fill(self, ref):
        uids = ref.split(",")
        for u in uids:
            if u in self.filed:
                return {"why": f"이미 이슈 #{self.filed[u]} 로 만든 것이 있다", "issue": self.filed[u]}
        return {"text": f"{uids[0]} 제목\n본문", "line": f"정리한 것 {len(uids)}건을 이슈 하나로", "n": len(uids)}

    def made(self, ref, iid):
        self.filed.update(dict.fromkeys(ref.split(","), iid))

    def origin(self, iid):
        return []


@needs_browser
def test_진짜_창에서_하나씩_담는다(token, tmp_path, monkeypatch):      # noqa: F811
    """진짜 조각과 창 틀에서 — 단추 크기와 키보드, 이미 간 것 건너뛰기, 끝나면 닫힌다."""
    fake = _Topics()
    monkeypatch.setitem(plugin_registry.PROVIDERS, "issue_seed", fake)
    got = _drive(tmp_path, r"""
      const pause = (p) => p.waitForTimeout(650), NT = '.secwin form.ni textarea[name=text]', line = (p) => p.textContent('.secwin [data-ni-from]');
      for (const [k, o] of Object.entries(SIZES)) {
        const p = await open(o, '/issues'), ids = ['p', 'q', 'r'].map((x) => k + x);
        await p.waitForFunction(() => window.wdSecWin && window.wdSecWin.newIssue);
        await p.evaluate((s) => window.wdSecWin.newIssue({ how: 'key', q: 'seed=' + s }), ids.join(','));
        await p.waitForSelector(NT);
        const btn = p.locator('.secwin [data-ni-each]'), r = { h: (await btn.boundingBox()).height };
        r.sel = await p.$eval(NT, (t) => t.value.slice(t.selectionStart, t.selectionEnd));
        await btn.focus(); await p.keyboard.press('Enter');
        const at = (n) => p.waitForFunction((n) => { const e = document.querySelector('.secwin [data-ni-from]'); return e && e.textContent.includes(n + '번째'); }, n);
        await at(1); r.one = [await line(p), await p.inputValue(NT)];
        await pause(p); await p.dblclick('.secwin [data-ni-act=save]'); await at(2); await p.waitForTimeout(300); r.dbl = await line(p);
        r.two = [await p.inputValue(NT), await p.evaluate(() => document.activeElement.name || document.activeElement.className), await p.textContent('.niw-toast')];
        r.free = await p.$eval('.secwin [data-ni-act=save]', (b) => { const q = b.getBoundingClientRect(), e = document.elementFromPoint(q.x + q.width / 2, q.y + q.height / 2); return b.contains(e); });
        await pause(p); await p.click('.secwin [data-ni-act=save]'); await at(3);
        await pause(p); await p.click('.secwin [data-ni-act=save]'); await p.waitForFunction(() => !window.wdSecWin.isNewOpen());
        out[k] = r;
      }
    """)
    assert got["desk"]["h"] == 32 and got["phone"]["h"] >= 44
    assert got["desk"]["sel"] == "deskp 제목" and got["phone"]["sel"] == ""
    for k, where in (("desk", "text"), ("phone", "ni-seed")):
        assert "3건을 하나씩 만든다 · 1번째" in got[k]["one"][0] and got[k]["one"][1] == f"{k}p 제목\n본문"
        assert got[k]["two"][0] == f"{k}q 제목\n본문" and got[k]["two"][1] == where and f"{k}p 제목" in got[k]["two"][2]
        assert "2번째" in got[k]["dbl"]                                          # 두 번 눌러도 다음 것은 그대로다
        assert got[k]["free"] is True                                           # 앞 건의 알림이 다음 건의 단추를 덮지 않는다
    assert sorted(fake.filed) == [k + x for k in ("desk", "phone") for x in "pqr"] and len(set(fake.filed.values())) == 6


@needs_browser
def test_진짜_창에서_이미_간_것을_건너뛴다(token, tmp_path, monkeypatch):      # noqa: F811
    monkeypatch.setitem(plugin_registry.PROVIDERS, "issue_seed", _Topics({"q": 41}))
    got = _drive(tmp_path, r"""
      const p = await open(DESK, '/issues'); await p.waitForFunction(() => window.wdSecWin && window.wdSecWin.newIssue);
      await p.evaluate(() => { window.made = []; document.addEventListener('wd:issue-made', (e) => window.made.push(e.detail.seed));
        window.wdSecWin.newIssue({ how: 'key', q: 'seed=p&then=q,r&of=3' }); });
      await p.waitForSelector('.secwin form.ni'); await p.click('.secwin [data-ni-act=save]'); await p.waitForSelector('.niw-lerr');
      out.err = await p.textContent('.niw-lerr'); out.on = await p.evaluate(() => document.activeElement.textContent);
      await p.waitForTimeout(650); await p.keyboard.press('Control+Enter'); await p.waitForSelector('.secwin form.ni');
      out.text = await p.inputValue('.secwin textarea[name=text]'); out.made = await p.evaluate(() => window.made);
    """)
    assert "3건 중 2번째를 열지 못했다 — 이미 이슈 #41" in got["err"] and "다음 건으로" in got["on"]
    assert got["text"] == "r 제목\n본문" and got["made"] == ["p", "q"]


@needs_browser
def test_진짜_창에서_누른_채로_둔_키는_하나만_담는다(token, tmp_path, monkeypatch):      # noqa: F811
    fake = _Topics()
    monkeypatch.setitem(plugin_registry.PROVIDERS, "issue_seed", fake)
    got = _drive(tmp_path, r"""
      const NT = '.secwin form.ni textarea[name=text]', p = await open(DESK, '/issues'); await p.waitForFunction(() => window.wdSecWin && window.wdSecWin.newIssue);
      await p.evaluate(() => window.wdSecWin.newIssue({ how: 'key', q: 'seed=p&then=q,r&of=3' })); await p.waitForSelector(NT); await p.waitForTimeout(200);
      await p.keyboard.down('Control');
      for (let i = 0; i < 30; i++) { await p.keyboard.down('Enter'); await p.waitForTimeout(60); }      /* 떼지 않고 다시 누르면 되풀이로 간다 */
      await p.keyboard.up('Enter'); await p.keyboard.up('Control');
      out.text = await p.inputValue(NT);
    """)
    assert list(fake.filed) == ["p"] and got["text"] == "q 제목\n본문"
