"""세션 목록 스크립트·스타일 계약(이슈 #1024). 실제 동작은 tests/live/sessions-list.mjs 가 잰다."""
import re

import ui


def test_js_contract_strings():
    js = ui.SESSIONS_JS
    for s in ("/sessions/steps?s=", "history.replaceState", "visibilityState", "카드를 불러오지 못했다",
              "scrollBy", "aria-expanded"):
        assert s in js, s
    assert "http-equiv" not in js            # meta refresh 는 펼친 것을 닫는다(spec 6.3)


def test_js_has_thirty_second_refresh():
    assert re.search(r"setInterval\([^)]*30000", ui.SESSIONS_JS)


def test_js_is_guarded_and_prefixed():
    js = ui.SESSIONS_JS
    assert "window._sl" in js
    names = re.findall(r"function\s+([A-Za-z_$][\w$]*)", js)
    assert names and all(n.startswith("sl") for n in names), names


def test_css_reduced_motion_and_group_colors():
    css = ui.CSS
    i = css.index("세션 목록(이슈 #1024)")
    # 이 절은 파일 끝까지였는데 #2345 키 층 절이 뒤에 붙었다 — 그 절의 색(상태 줄 --warn, 글자 표 --accent)을 세션 목록 색으로 세지 않게 끊는다.
    j = css.find("/* 키 층(이슈 #2345)", i)
    block = css[i:j if j > 0 else None]
    assert "prefers-reduced-motion: reduce" in block and ".sl-rm" in block
    assert "height:66px" in block.replace(" ", "")
    # 묶음 색(이슈 #1040 — 파란 띠가 어색했다): 나를 기다림은 호박(--warn), 일하는 중은 초록(--ok),
    # 파랑(--accent)은 누르는 단추(터미널·띄우기·답하기)에만
    def lines(tok):
        return [ln for ln in block.splitlines() if f"var({tok})" in ln]
    wait = (".sl-wait", "i.w", ".sl-dec", ".sl-st.w", ".sl-g.wait", ".sl-hot", ".sl-chips a.wait")
    assert lines("--warn") and all(any(a in ln for a in wait) for ln in lines("--warn")), lines("--warn")
    assert lines("--ok") and all(any(a in ln for a in (".sl-work", ".sl-chips a.work")) for ln in lines("--ok"))
    assert lines("--accent") and all(".sl-go" in ln for ln in lines("--accent")), lines("--accent")


def test_page_inlines_script():
    import sessionlist as sl
    assert ui.SESSIONS_JS in sl.render_page("tok", {})


# ── 띄우기·답하기 두 번 누르기(리뷰 반영) — node 위 가짜 DOM 으로 실제로 돌린다 ──
_SUBMIT_HARNESS = r"""
function El(cls){ this.cls = cls || ''; this.listeners = {}; this.dataset = {}; this.disabled = false; this.kids = []; this.box = null; }
El.prototype.addEventListener = function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); };
El.prototype.querySelector = function(){ return null; };
El.prototype.querySelectorAll = function(s){ return s === 'button' ? this.kids : []; };
El.prototype.closest = function(s){
  var want = s.split(',').map(function(x){ return x.trim().replace(/^\./, ''); });
  for (var el = this; el; el = el.box) if (want.indexOf(el.cls) >= 0) return el;
  return null;
};
var timers = [];
var root = new El('sl'), win = {listeners: {}, addEventListener: El.prototype.addEventListener};
root.dataset.list = '/sessions/list';
var doc = {getElementById: function(id){ return id === 'sl' ? root : null; }, visibilityState: 'visible'};
function emit(el, type, ev){
  ev = ev || {}; ev.defaultPrevented = false; ev.preventDefault = function(){ ev.defaultPrevented = true; };
  for (var cur = el; cur; cur = cur === root ? null : (cur.box || root))
    (cur.listeners[type] || []).forEach(function(f){ f(ev); });
  return ev;
}
new Function('document', 'window', 'setInterval', 'setTimeout', 'fetch', 'history', SRC)(
  doc, win, function(){}, function(fn){ timers.push(fn); }, function(){ return new Promise(function(){}); }, {});
function fire(){ var t = timers.splice(0); t.forEach(function(f){ f(); }); }
"""


def _node_js(body):
    import json
    import shutil
    import subprocess

    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — sessions.js 동작 검사를 건너뛴다")
    js = (f"var SRC = {json.dumps(ui.SESSIONS_JS)};\n" + _SUBMIT_HARNESS
          + "var r = (function(){\n" + body + "\n})();\nconsole.log(JSON.stringify(r));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_launch_button_locks_after_first_submit():
    got = _node_js(r"""
      var form = new El('sl-launch'), btn = new El('sl-go');
      form.kids = [btn]; btn.box = form; form.box = root;
      var first = emit(form, 'submit', {target: form, submitter: btn});
      var lockedNow = btn.disabled;           // 값이 실리기 전에 잠그면 opt 가 빠진다
      fire();
      var second = emit(form, 'submit', {target: form, submitter: btn});
      var r = {first: first.defaultPrevented, lockedNow: lockedNow, locked: btn.disabled,
               second: second.defaultPrevented};
      emit(win, 'pageshow', {persisted: true});          // 뒤로 가기로 돌아온 화면은 다시 누를 수 있다
      r.again = btn.disabled;
      return r;
    """)
    assert got == {"first": False, "lockedNow": False, "locked": True, "second": True, "again": False}


def test_answer_buttons_lock_together_after_first_submit():
    got = _node_js(r"""
      var box = new El('sl-dec'), f1 = new El('ans'), f2 = new El('ans');
      var b1 = new El('sl-opt'), b2 = new El('sl-opt');
      box.kids = [b1, b2]; f1.box = box; f2.box = box; b1.box = f1; b2.box = f2; box.box = root;
      var first = emit(f1, 'submit', {target: f1, submitter: b1});
      fire();
      var second = emit(f2, 'submit', {target: f2, submitter: b2});
      return {first: first.defaultPrevented, b1: b1.disabled, b2: b2.disabled, second: second.defaultPrevented};
    """)
    assert got == {"first": False, "b1": True, "b2": True, "second": True}


# ── 30초 재조회와 「오래 끊긴 회차」(옛 「오래 멈춘 회차」) 접힘(이슈 #1031) — 가짜 DOM 위에서 slRefresh 를 실제로 돌린다 ──
_REFRESH_HARNESS = r"""
function N(tag, cls, key){
  this.tag = tag; this.cls = (cls || '').split(' ').filter(Boolean); this.dataset = {}; this.kids = [];
  this.parent = null; this.open = false; this.hidden = false; this.listeners = {}; this.attrs = {};
  if (key) this.dataset.key = key;
  var self = this;
  this.classList = {toggle: function(c, on){ var i = self.cls.indexOf(c); if (on && i < 0) self.cls.push(c);
                                              if (!on && i >= 0) self.cls.splice(i, 1); },
                    contains: function(c){ return self.cls.indexOf(c) >= 0; }};
}
N.prototype.add = function(){ for (var i = 0; i < arguments.length; i++) { arguments[i].parent = this; this.kids.push(arguments[i]); } return this; };
N.prototype.matches = function(sel){
  var m = /^(\w+)?((?:\.[\w-]+)*)(?:\[data-key="([^"]*)"\])?$/.exec(sel);
  if (m[1] && m[1] !== this.tag) return false;
  var cs = m[2].split('.').filter(Boolean);
  for (var i = 0; i < cs.length; i++) if (this.cls.indexOf(cs[i]) < 0) return false;
  return m[3] === undefined || this.dataset.key === m[3];
};
N.prototype.all = function(sel, out){ out = out || [];
  this.kids.forEach(function(k){ if (k.matches(sel)) out.push(k); k.all(sel, out); }); return out; };
N.prototype.querySelector = function(sel){ return this.all(sel)[0] || null; };
N.prototype.closest = function(sel){ for (var e = this; e; e = e.parent) if (e.matches && e.matches(sel)) return e; return null; };
N.prototype.addEventListener = function(){};
N.prototype.setAttribute = function(k, v){ this.attrs[k] = v; };
N.prototype.replaceWith = function(o){ var p = this.parent, i = p.kids.indexOf(this); p.kids[i] = o; o.parent = p; };
N.prototype.insertBefore = function(n, ref){ var i = ref ? this.kids.indexOf(ref) : this.kids.length;
  if (n.parent) n.parent.kids.splice(n.parent.kids.indexOf(n), 1); this.kids.splice(i, 0, n); n.parent = this; };
N.prototype.appendChild = function(frag){ var self = this; frag.kids.splice(0).forEach(function(k){ self.add(k); }); };
Object.defineProperty(N.prototype, 'firstChild', {get: function(){ return this.kids[0] || null; }});
Object.defineProperty(N.prototype, 'innerHTML', {set: function(){ this.kids = []; }});
function item(key, open){ var it = new N('div', 'sl-item' + (open ? ' open' : ''), key);
  return it.add(new N('a', 'sl-row'), new N('div', 'sl-ex')); }
var root = new N('div', 'sl'); root.dataset.list = '/sessions/list'; root.parentNode = new N('main');
var NEXT = null, tick = null, urls = [];
var doc = {getElementById: function(id){ return id === 'sl' ? root : null; }, visibilityState: 'visible',
           createElement: function(){ return {content: NEXT}; }};
new Function('document', 'window', 'setInterval', 'setTimeout', 'fetch', 'history', SRC)(
  doc, {addEventListener: function(){}}, function(fn){ tick = fn; }, function(){},
  function(){ return Promise.resolve({ok: true, text: function(){ return Promise.resolve(''); }}); },
  {replaceState: function(a, b, u){ urls.push(u); }});
function fold(kids){ var d = new N('details', 'sl-old'); d.add.apply(d, kids); return d; }
function state(){ var f = root.querySelector('details.sl-old'), o = root.querySelector('.sl-item.open');
  return {fold: f ? f.open : null, open: o ? o.dataset.key : null, url: urls[urls.length - 1] || null}; }
"""


def _node_refresh(body):
    import json
    import shutil
    import subprocess

    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — sessions.js 동작 검사를 건너뛴다")
    js = (f"var SRC = {json.dumps(ui.SESSIONS_JS)};\n" + _REFRESH_HARNESS + body
          + "\ntick(); setTimeout(function(){ console.log(JSON.stringify(state())); }, 0);")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_refresh_carries_fold_open_state_and_open_row():
    """사람이 연 접힘은 연 채로, 그 안의 펼친 행은 펼친 채로 새 목록에 옮긴다."""
    got = _node_refresh(r"""
      var f = fold([item('a', true)]); f.open = true; root.add(item('x'), f);
      NEXT = new N('frag').add(item('x'), fold([item('a')]));
    """)
    assert got == {"fold": True, "open": "a", "url": None}


def test_refresh_opens_fold_when_open_row_moved_into_it():
    """펼친 행이 접힘 안으로 옮겨 갔으면 접힘을 연다 — 펼친 것이 숨으면 안 된다."""
    got = _node_refresh(r"""
      root.add(item('a', true), fold([item('b')]));
      NEXT = new N('frag').add(fold([item('a'), item('b')]));
    """)
    assert got == {"fold": True, "open": "a", "url": None}


def test_refresh_keeps_a_fold_the_person_closed_closed():
    """접힘 안 행을 연 채 사람이 접힘을 닫았으면, 재조회는 접힘을 다시 열지 않고 그 행을 접는다(리뷰 Minor)."""
    got = _node_refresh(r"""
      var f = fold([item('a', true)]); f.open = false; root.add(item('x'), f);
      NEXT = new N('frag').add(item('x'), fold([item('a')]));
    """)
    assert got == {"fold": False, "open": None, "url": "/sessions?view=rounds"}


def test_refresh_url_keeps_the_rounds_view_so_a_reload_stays_on_the_list():
    """주소 고쳐 쓰기는 늘 `view=rounds` 를 싣는다 — 맨 `/sessions` 는 개인 모드에서 「대화」 보기라 새로고침이 목록을 바꾼다."""
    got = _node_refresh(r"""
      var f = fold([item('a', true)]); f.open = false; root.add(f);
      NEXT = new N('frag').add(fold([item('a')]));
    """)
    assert got["url"] == "/sessions?view=rounds"
    assert "view=rounds" in ui.SESSIONS_JS and "history.replaceState(null, '', slAddr(slQ()))" in ui.SESSIONS_JS
