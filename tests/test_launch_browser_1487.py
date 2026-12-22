"""이슈 #1487 덩이 3 — 머리 줄 띄우기의 브라우저 쪽.

- 서버가 싣는 재료: 접이 「멈추고 이 옵션으로 띄우기」의 확인 재료(머리 줄 단추와 같은 `data-*`·네이티브 확인), 띄운 뒤
  토스트(최신 세션 행과 맞을 때만), 이슈 상세가 `web/launch.js` 를 싣는가, 셸 CSS 의 손맛 토큰과 새 줄 꼴.
- 스크립트 동작: node 위 가짜 DOM 으로 `web/launch.js`·`web/submit_guard.js`·`web/toast_url.js` 를 실제로 돌린다
  (test_decide_js.py 와 같은 방식). 가짜 원소는 스크립트가 묻는 선택자만 사전(`sel`)으로 답한다 — 선택자 글자가 바뀌면
  답을 못 받아 빨개진다. 실제 브라우저의 초점·전환·시트 자리는 사본 콘솔 Playwright 회차 몫이다. node 가 없으면 건너뛴다.
"""
import json
import re
import shutil
import subprocess

import pytest

import issues
import next_view as nv
import tracker
import ui
from test_next_view import _head, _live, _ok_sessions, alive, conn  # noqa: F401 — 픽스처를 이 파일에서도 쓴다

ROOT_CSS = ui.CSS


# ── 서버가 싣는 재료 ──────────────────────────────────────────────────────

def test_fold_stop_form_carries_the_same_confirm_data_and_native_confirm(conn, alive):
    """접이 「멈추고 이 옵션으로 띄우기」도 확인 창을 거친다 — 창이 읽는 `data-*` 와, 스크립트가 안 돌 때의 네이티브 확인."""
    a = tracker.create(conn, "쉬는 세션", size="M")
    _live(conn, alive, a, status="idle", mins=3)
    line, fold = _head(conn, a)
    m = re.search(r'<form class="lform"([^>]*)>', fold)
    attrs = m.group(1)
    assert 'data-stop-first="1"' in attrs and 'data-bg8="aaaaaaaa"' in attrs and 'data-cur-round="1"' in attrs
    assert 'data-round="2"' in attrs and 'data-nolaunch="0"' in attrs
    assert 'onsubmit="return confirm(' in attrs and "1회차 세션(aaaaaaaa)을 멈추고 2회차를 띄울까?" in attrs
    assert "2회차: 아래 칸에 고른 값" in attrs
    # 머리 줄 단추와 같은 확인 재료(같은 함수) — 옵션 줄 글만 다르다
    head_attrs = re.search(r'<form class="nw-f"[^>]*data-stop-first[^>]*>', line).group(0)
    for k in ("data-bg8", "data-cur-round", "data-nolaunch", "data-round"):
        assert re.search(k + r'="([^"]*)"', head_attrs).group(1) == re.search(k + r'="([^"]*)"', attrs).group(1)


def test_fold_without_idle_session_has_no_confirm(conn, alive):
    a = tracker.create(conn, "첫 회차", size="M")
    _line, fold = _head(conn, a)
    form = re.search(r'<form class="lform"([^>]*)>', fold).group(1)
    assert "onsubmit" not in form and "data-stop-first" not in form


def test_launched_toast_only_when_it_matches_the_newest_round():
    rows = [{"bg_id": "0d544bc7-aaaa"}, {"bg_id": "b0436dcb-bbbb"}, {"bg_id": "13b7e466"}]
    t = issues.launched_toast(rows, "0d544bc7")
    assert t == ('<div class="toast lt" role="status" data-launched="0d544bc7" hidden><span class="msr" '
                 'aria-hidden="true">check_circle</span> 3회차(0d544bc7)를 띄웠다</div>')
    assert issues.launched_toast(rows, "b0436dcb") == ""          # 낡은 값(그 뒤에 또 띄웠다)
    assert issues.launched_toast(rows, "<script>") == ""
    assert issues.launched_toast(rows, "0D544BC7") == ""
    assert issues.launched_toast([], "0d544bc7") == ""
    assert issues.launched_toast(rows, "") == ""


def test_detail_page_loads_launch_js_and_draws_the_toast(conn, alive):
    a = tracker.create(conn, "띄운 뒤", size="M")
    tracker.add_session(conn, a, "lbl", "", "abcdef12-0000")
    _c, h = issues.render_issue_detail("T", a, launched="abcdef12")
    assert ui.LAUNCH_JS in h and 'data-launched="abcdef12"' in h and "1회차(abcdef12)를 띄웠다" in h
    _c, h = issues.render_issue_detail("T", a, launched="12345678")
    assert 'data-launched="' not in h and ui.LAUNCH_JS in h


def test_shell_css_tokens_and_new_line_rules():
    css = ROOT_CSS
    root = css[css.index(":root{"):css.index(":root[data-scheme=dark]{")]
    assert "--t-med:300ms;" in root
    assert "--ease-std:cubic-bezier(0.2,0,0,1);" in root and "--ease-in:cubic-bezier(0.05,0.7,0.1,1);" in root
    # 접이를 펴면 머리 줄 띄우기 단추가 물러나고 옵션 줄 글이 바뀐다 — 머리 카드는 `.id-head` 다
    assert ".id-head:has(>.lfold[open])>.nx-line .go form[data-launch]{display:none}" in css
    assert ".id-head:has(>.lfold[open])>.nx-line .opt .when-open{display:inline}" in css
    assert ".id-head:has(>.id-hrow>.id-more[open] .lfold[open])>.nx-line :is(.go,.dg-go) form[data-launch]{display:none}" in css      # ⋯ 안의 접이(#2309)
    for sel in (".nx-line .what .warnrow{", ".nx-line .what .errrow{", ".nx-line .what .pend{",
                ".btn.sm.ghost.nx-b.risk{", "dialog.lconfirm{", "dialog.lconfirm::backdrop{", ".toast.lt{",
                ".lfold>summary{", ".lform .grid{", "b.danger{"):
        assert sel in css, sel
    # 전환은 손맛 토큰으로만 — 새 줄 꼴에 숫자 길이를 흩지 않는다(결정 24)
    block = css[css.index("/* 머리 줄 띄우기(이슈 #1487"):]
    block = block[:block.index("/* 알림함 이슈별 묶음")]
    assert not re.search(r"transition:[^;}]*\d+m?s", block)
    assert "prefers-reduced-motion:reduce" in block


def test_phone_icon_less_line_stacks_buttons_under_the_text():
    """폰(700px 이하)에서 아이콘 없는 줄(쉬는 세션 「대화 보기」·「멈추고 다시 띄우기」)은 단추를 글 아래 한 줄로 둔다 —
    글 옆 열에 두면 글이 한 낱말 폭으로 짓눌린다(라이브 회차 캡처 confirm-sheet-phone, 시안 r3 `.nx-line.none`).
    「띄울 차례」 표식 아이콘은 시안대로 `--accent` 다."""
    css = ROOT_CSS
    phone = css[css.index("@media (max-width:700px){\n  .nx-line{"):]
    phone = phone[:phone.index("\n}\n")]
    assert '.nx-line.none{grid-template-columns:minmax(0,1fr);grid-template-areas:"what" "btn"}' in phone
    assert '"what btn"' not in phone
    assert ".nx-line .go:empty{display:none}" in phone
    assert ".nx-line .go>form[data-stop-first]{flex:1}" in phone
    assert ".k-rep,.k-launch,.k-resv,.k-evt{color:var(--accent)}" in css


def test_fold_field_labels_drop_the_file_box_skeleton():
    """접이 칸 이름 `label.f` 는 diff-report 파일 상자 골격 `.f{border…;overflow:hidden}` 과 이름이 겹친다 — 접이 안에서는
    테두리·바탕·여백·overflow 를 걷는다(라이브 회차 캡처 fold-open-desk: 칸마다 흐린 상자, 선택 칸 초점선 잘림)."""
    css = ROOT_CSS
    assert ".f{border:1px solid var(--surface-2);border-radius:8px;margin:0 0 8px;overflow:hidden;" in css
    rule = css[css.index(".lform label.f{"):]
    rule = rule[:rule.index("}")]
    for decl in ("border:0", "margin:0", "overflow:visible", "background:none"):
        assert decl in rule, decl


# ── 스크립트 동작(node) ──────────────────────────────────────────────────

def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 머리 줄 스크립트 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
function CL(o){ this.s = {}; this.o = o; }
CL.prototype.add = function(c){ this.s[c] = 1; };
CL.prototype.remove = function(c){ delete this.s[c]; };
CL.prototype.contains = function(c){ return !!this.s[c]; };
function El(tag, attrs){
  this.tagName = tag; this.attrs = attrs || {}; this.classList = new CL(this); this.children = [];
  this.listeners = {}; this.sel = {}; this.is = {}; this.dataset = {}; this.style = {};
  this.hidden = false; this.disabled = false; this.parentNode = null; this._html = ''; this._text = '';
  this.open = false; this.inside = [];
}
El.prototype.getAttribute = function(k){ return k in this.attrs ? this.attrs[k] : null; };
El.prototype.setAttribute = function(k, v){ this.attrs[k] = String(v); };
El.prototype.hasAttribute = function(k){ return k in this.attrs; };
El.prototype.removeAttribute = function(k){ delete this.attrs[k]; };
El.prototype.querySelector = function(s){ return this.sel[s] || null; };
El.prototype.querySelectorAll = function(s){ return this.sel[s] ? [].concat(this.sel[s]) : []; };
El.prototype.matches = function(s){ return !!this.is[s]; };
El.prototype.closest = function(){ return null; };
El.prototype.contains = function(x){ return x === this || this.inside.indexOf(x) >= 0; };
El.prototype.appendChild = function(c){ this.children.push(c); c.parentNode = this; return c; };
El.prototype.insertBefore = function(c, ref){ var i = this.children.indexOf(ref); this.children.splice(i < 0 ? 0 : i, 0, c);
  c.parentNode = this; return c; };
El.prototype.addEventListener = function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); };
El.prototype.focus = function(o){ W.focused = this; W.focusOpts = o || null; };
El.prototype.scrollIntoView = function(o){ W.scrolled = o; };
El.prototype.remove = function(){ this.removed = true; };
El.prototype.showModal = function(){ this.open = true; W.modals++; };
El.prototype.close = function(){ this.open = false; (this.listeners.close || []).forEach(function(f){ f({}); }); };
El.prototype.submit = function(){ W.nativeSubmits++; };
Object.defineProperty(El.prototype, 'innerHTML', {get: function(){ return this._html; }, set: function(v){ this._html = String(v); }});
Object.defineProperty(El.prototype, 'textContent', {get: function(){ return this._text; }, set: function(v){ this._text = String(v); }});
Object.defineProperty(El.prototype, 'className', {get: function(){ return Object.keys(this.classList.s).join(' '); },
  set: function(v){ var c = this.classList; c.s = {}; String(v).split(/\s+/).forEach(function(x){ if (x) c.add(x); }); }});
var W = {timers: [], tid: 0, focused: null, focusOpts: null, scrolled: null, modals: 0, nativeConfirms: 0, nativeSubmits: 0,
         buzz: [], replaced: [], obs: []};
function MO(cb){ W.obs.push(cb); this.observe = function(){}; }
function mkdoc(q){
  var doc = {listeners: {}, body: new El('BODY'), documentElement: new El('HTML'),
    addEventListener: function(t, f, cap){ (this.listeners[t] = this.listeners[t] || []).push({f: f, cap: !!cap}); },
    createElement: function(t){ var e = new El(t.toUpperCase());
      if (t === 'dialog') { ['[data-keep]', '[data-go]', '#lc-t', '.lc-why', '.lc-opt'].forEach(function(s){
        e.sel[s] = new El('X', {sel: s}); }); W.dialog = e; }
      return e; },
    querySelector: function(s){ return q[s] || null; },
    querySelectorAll: function(s){ return q[s] ? [].concat(q[s]) : []; },
    getElementById: function(id){ return q['#' + id] || null; }};
  return doc;
}
/* 제출 한 번 — 잡기 단계(document) → 폼의 onsubmit(네이티브 확인 자리) → 거품 단계(document) */
function submit(doc, form, sub){
  var ev = {target: form, submitter: sub || null, defaultPrevented: false, stopped: false,
    preventDefault: function(){ this.defaultPrevented = true; }, stopPropagation: function(){ this.stopped = true; }};
  var ls = doc.listeners.submit || [];
  ls.filter(function(l){ return l.cap; }).forEach(function(l){ if (!ev.stopped) l.f(ev); });
  if (ev.stopped) return ev;
  if (form.hasAttribute('onsubmit')) W.nativeConfirms++;
  ls.filter(function(l){ return !l.cap; }).forEach(function(l){ if (!ev.stopped) l.f(ev); });
  return ev;
}
function run(src, doc, opts){
  opts = opts || {};
  var win = {listeners: {}, addEventListener: function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); },
    requestAnimationFrame: function(f){ f(); }, MutationObserver: MO};
  win.matchMedia = function(){ return {matches: !!opts.still}; };
  var loc = {hash: opts.hash || '', href: opts.href || 'https://x/issues/7'};
  function st(fn, ms){ W.timers.push({id: ++W.tid, fn: fn, ms: ms, live: true}); return W.tid; }
  function ct(id){ W.timers.forEach(function(t){ if (t.id === id) t.live = false; }); }
  var nav = {vibrate: function(ms){ W.buzz.push(ms); }};
  function gcs(){ return {getPropertyValue: function(){ return '300ms'; }}; }
  new Function('window', 'document', 'navigator', 'location', 'getComputedStyle', 'setTimeout', 'clearTimeout',
               'matchMedia', 'fetch', 'history', 'URL', 'MutationObserver', src)(
    win, doc, nav, loc, gcs, st, ct, win.matchMedia, opts.fetch || function(){ return new Promise(function(){}); },
    opts.history || {}, URL, MO);
  return win;
}
function flush(){ var t = W.timers.filter(function(x){ return x.live; }); W.timers = [];
  t.forEach(function(x){ x.live = false; x.fn(); }); return t.map(function(x){ return x.ms; }); }
"""


def _stop_form():
    return r"""
function stopForm(fold){
  var f = new El('FORM', {'data-stop-first': '1', 'data-launch': '', 'data-round': '4', 'data-cur-round': '3',
    'data-bg8': '0d544bc7', 'data-nolaunch': '0', 'onsubmit': 'return confirm("x")',
    'data-next-opts': '4회차: opus · high · 컨텍스트 30% · 폰 알림 · 권한 확인 생략 — 이 이슈 발사분(3회차, 11-04 19:38)'});
  f.is['form[data-stop-first="1"]'] = true; f.is['form[data-launch]'] = true;
  f.requestSubmit = function(s){ W.requested = (W.requested || 0) + 1; W.reqSub = s; W.lastEv = submit(W.doc, f, s); };
  if (fold) {
    f.classList.add('lform');
    f.elements = {model: {value: 'opus'}, effort: {value: 'max'}, ctx_max: {value: '40'}, perm_mode: {value: '-'},
      mode: {value: 'design'}, notify: {checked: false}, skip_perms: {checked: true}};
  }
  return f;
}
"""


def _launch(body, *, q="{}", hash_="", still=False):
    return _node(_HARNESS + _stop_form() + "var q = " + q + "; W.doc = mkdoc(q);\nrun(" + json.dumps(ui.FEEL_JS + "\n" + ui.LAUNCH_JS)
                 + ", W.doc, {hash: " + json.dumps(hash_) + ", still: " + ("true" if still else "false") + "});\n"
                 + body)


def test_stop_submit_opens_the_dialog_without_the_native_confirm_and_keeps_focus_on_stay():
    out = _launch(r"""
var f = stopForm(false), btn = new El('BUTTON'); btn.form = f;
var ev = submit(W.doc, f, btn);
var d = W.dialog;
console.log(JSON.stringify({prevented: ev.defaultPrevented, stopped: ev.stopped, native: W.nativeConfirms, open: d.open,
  on: d.classList.contains('on'), title: d.sel['#lc-t'].textContent, why: d.sel['.lc-why'].textContent,
  opt: d.sel['.lc-opt'].innerHTML, focus: W.focused === d.sel['[data-keep]'], buzz: W.buzz.length,
  inBody: W.doc.body.children.indexOf(d) >= 0}));
""")
    assert out["prevented"] and out["stopped"] and out["native"] == 0 and out["open"] and out["on"] and out["inBody"]
    assert out["title"] == "3회차 세션(0d544bc7)을 멈추고 4회차를 띄울까?"
    assert out["why"].startswith("지금 쉬는 중이고 남긴 물음이 없다. 멈춰도 대화 기록은 남는다.")
    assert out["opt"] == ('4회차: opus · high · 컨텍스트 30% · 폰 알림 · <b class="danger">권한 확인 생략</b> — 이 이슈 '
                          '발사분(3회차, 11-04 19:38)')
    assert out["focus"] and out["buzz"] == 0                      # 아직 띄우지 않았다 — 진동은 확정 때


def test_confirm_resubmits_once_without_native_confirm_and_buzzes():
    out = _launch(r"""
var f = stopForm(false), btn = new El('BUTTON'); btn.form = f;
submit(W.doc, f, btn);
W.dialog.sel['[data-go]'].listeners.click[0]();
console.log(JSON.stringify({requested: W.requested, sameSub: W.reqSub === btn, native: W.nativeConfirms,
  onsubmit: f.hasAttribute('onsubmit'), passed: !W.lastEv.defaultPrevented, ok: 'lcOk' in f.dataset, open: W.dialog.open,
  buzz: W.buzz}));
""")
    assert out["requested"] == 1 and out["sameSub"] and out["native"] == 0 and not out["onsubmit"]
    assert out["passed"] and not out["ok"] and not out["open"] and out["buzz"] == [10]


def test_stay_and_escape_close_without_submitting():
    out = _launch(r"""
var f = stopForm(false);
submit(W.doc, f, null);
W.dialog.sel['[data-keep]'].listeners.click[0]();
var ms = flush();
var a = {open: W.dialog.open, on: W.dialog.classList.contains('on'), ms: ms};
submit(W.doc, f, null);
var prevented = false;
W.dialog.listeners.cancel[0]({preventDefault: function(){ prevented = true; }});
flush();
console.log(JSON.stringify({a: a, open: W.dialog.open, prevented: prevented, requested: W.requested || 0,
  onsubmit: f.hasAttribute('onsubmit'), modals: W.modals}));
""")
    assert out["a"] == {"open": False, "on": False, "ms": [300]}
    assert not out["open"] and out["prevented"] and out["requested"] == 0 and out["onsubmit"] and out["modals"] == 2


def test_marked_issue_and_fold_values_change_the_dialog_words():
    out = _launch(r"""
var f = stopForm(true); f.attrs['data-nolaunch'] = '1';
submit(W.doc, f, null);
console.log(JSON.stringify({why: W.dialog.sel['.lc-why'].textContent, opt: W.dialog.sel['.lc-opt'].innerHTML}));
""")
    assert out["why"].startswith("이 세션은 남은 일을 넘기고 쉬는 중이다. 멈춰도 대화 기록은 남는다.")
    assert out["opt"] == '4회차: opus · max · 컨텍스트 40% · 설계까지 · <b class="danger">권한 확인 생략</b> — 접이에서 고친 값'


@pytest.mark.parametrize("mode, want", [("do", "설계까지"), ("review", "설계까지"), ("design", "설계까지"), ("probe", "조사만")])
def test_fold_words_say_design_when_the_permission_mode_is_plan(mode, want):
    """권한 모드 plan 은 서버가 방향을 「설계까지」로 내린다(`launchmode.with_perm`, 이슈 #20611) — 확인 창도 같은 말을 한다."""
    out = _launch(r"""
var f = stopForm(true); f.elements.perm_mode.value = 'plan'; f.elements.skip_perms.checked = false;
f.elements.mode.value = '""" + mode + r"""';
submit(W.doc, f, null);
console.log(JSON.stringify(W.dialog.sel['.lc-opt'].innerHTML));
""")
    assert out == f"4회차: opus · max · 컨텍스트 40% · 권한 모드 plan · {want} — 접이에서 고친 값"


@pytest.mark.parametrize("pm, want", [("-", "4회차: opus · max · 컨텍스트 40%"), ("plan", "4회차: opus · max · 컨텍스트 40% · 권한 모드 plan")])
def test_fold_words_have_no_direction_when_the_form_has_no_direction_field(pm, want):
    """방향이 없는 이슈(조수·일반 대화)의 접이에는 「방향」 칸이 없다(이슈 #20611) — plan 이어도 「설계까지」를 말하지 않는다."""
    out = _launch(r"""
var f = stopForm(true); delete f.elements.mode; f.elements.skip_perms.checked = false;
f.elements.perm_mode.value = '""" + pm + r"""';
submit(W.doc, f, null);
console.log(JSON.stringify(W.dialog.sel['.lc-opt'].innerHTML));
""")
    assert out == f"{want} — 접이에서 고친 값"


def test_reduced_motion_closes_at_once():
    out = _launch(r"""
var f = stopForm(false); submit(W.doc, f, null);
W.dialog.sel['[data-keep]'].listeners.click[0]();
console.log(JSON.stringify({open: W.dialog.open, timers: W.timers.filter(function(t){ return t.live; }).length}));
""", still=True)
    assert out == {"open": False, "timers": 0}


@pytest.mark.parametrize("hash_,live,expect", [
    ("launch", None, True),               # 세션 행이 없다
    ("launch", "0", True),                # 끝난 회차만 — 면 전환의 data-live 0
    ("launch", "1", False),               # 산 세션 — 머리 줄로 끌지 않는다
    ("sessionchat", None, False),         # 옛 해시는 정보 면 끝 한 줄이 대화 면으로 넘긴다(이슈 #2245) — 여기 몫이 아니다
    ("", None, False),
    ("tl", None, False),
])
def test_arrival_focuses_the_head_line_when_no_live_session(hash_, live, expect):
    q = "{'#launch': (W.line = new El('DIV'))" + (", 'nav.faces[data-live=\"1\"]': new El('DIV')" if live == "1"
                                                    else "") + "}"
    out = _launch("console.log(JSON.stringify({focus: W.focused === W.line, scrolled: W.scrolled, "
                  "opts: W.focusOpts}));", q=q, hash_="#" + hash_ if hash_ else "")
    assert out["focus"] is expect
    if expect:
        assert out["scrolled"] == {"block": "center"} and out["opts"] == {"preventScroll": True}


def test_launched_toast_shows_for_four_seconds_and_focuses_the_line():
    out = _launch(r"""
var t = W.toast; var vis = !t.hidden, on = t.classList.contains('on');
var ms = flush(); var off = !t.classList.contains('on'); flush();
console.log(JSON.stringify({vis: vis, on: on, ms: ms, off: off, removed: !!t.removed, focus: W.focused === W.line}));
""", q="{'#launch': (W.line = new El('DIV')), '.toast.lt[data-launched]': (W.toast = (function(){ var t = new El('DIV'); "
       "t.hidden = true; return t; })())}")
    assert out == {"vis": True, "on": True, "ms": [4000], "off": True, "removed": True, "focus": True}


def test_line_swap_copies_pf_seen_into_the_fold():
    out = _launch(r"""
W.obs[0]();
console.log(JSON.stringify({attr: W.fold.getAttribute('data-pf-seen'), val: W.hid.value}));
""", q=r"""(function(){
  var line = new El('DIV'), lf = new El('FORM', {'data-pf-seen': 'unreach,blocked'}); line.sel['form[data-launch]'] = lf;
  var fold = new El('FORM', {'data-pf-seen': ''}), hid = {value: ''}; fold.sel['input[name=pf_seen]'] = hid;
  W.fold = fold; W.hid = hid;
  return {'#launch': line, '.lfold form.lform[data-launch]': fold, '.id-head': new El('DIV')};
})()""")
    assert out == {"attr": "unreach,blocked", "val": "unreach,blocked"}


# submit_guard.js — 띄우기 폼의 단추 글과 머리 줄 글

def _guard(body):
    return _node(_HARNESS + r"""
function guardRig(stop, fromFold){
  var line = new El('DIV', {id: 'launch', 'data-src': '/issues/7/todoline'}); line.classList.add('nx-line');
  if (stop) line.classList.add('none');
  var what = new El('DIV'), go = new El('DIV'), talk = new El('A');
  line.children = [new El('SPAN'), what, go]; line.sel['.what'] = what; line.sel['.go'] = go;
  var f = new El('FORM', {'data-launch': '', 'data-round': stop ? '4' : '2', 'data-cur-round': stop ? '3' : '0',
    'data-bg8': stop ? '0d544bc7' : ''});
  if (stop) f.attrs['data-stop-first'] = '1';
  var b = new El('BUTTON'); b._html = '<span class="msr">play_arrow</span> 띄우기'; f.sel['button[type=submit]'] = [b];
  var fold = new El('DETAILS');
  if (fromFold) { go.children = [talk, new El('FORM')]; } else { go.children = [talk, f]; line.inside = [f]; }
  if (!stop) line.sel['.nx-ic'] = (function(){ var i = new El('SPAN'); i.classList.add('nx-ic'); return i; })();
  W.rig = {line: line, what: what, go: go, talk: talk, f: f, b: b, fold: fold};
  W.doc = mkdoc({'#launch': line, '.lfold': fold});
  return W.rig;
}
""" + body)


def _guard_run(stop, from_fold):
    return _guard("var r = guardRig(" + ("true" if stop else "false") + ", " + ("true" if from_fold else "false") + ");\n"
                  "W.win = run(" + json.dumps(ui.SUBMIT_GUARD_JS) + r""", W.doc);
submit(W.doc, r.f, r.b); flush();
var p = r.what.children[0], ic = r.line.sel['.nx-ic'] || r.line.children.filter(function(c){ return c.classList.contains('nx-ic'); })[0];
var extra = r.go.children.filter(function(c){ return c.tagName === 'BUTTON'; })[0];
console.log(JSON.stringify({btn: r.b.textContent, disabled: r.b.disabled, line: p && p.textContent,
  icon: ic && ic.innerHTML, none: r.line.classList.contains('none'), talk: r.talk.style.display || '',
  form: r.f.style.display || '', fold: r.fold.style.display || '', extra: extra ? extra.textContent : null,
  busy: r.line.attrs['aria-busy'] || null}));
""")


def test_guard_labels_the_launch_button_and_the_head_line():
    out = _guard_run(False, False)
    assert out["btn"] == "띄우는 중" and out["disabled"] and out["line"] == "2회차를 띄우는 중 — 길면 20초"
    assert out["icon"] == '<span class="msr spin" aria-hidden="true">progress_activity</span>'
    assert out["talk"] == "none" and out["form"] == "" and out["fold"] == "none" and out["busy"] == "true"
    assert out["extra"] is None


def test_guard_stop_first_text_and_icon_on_an_icon_less_line():
    out = _guard_run(True, False)
    assert out["btn"] == "멈추고 띄우는 중"
    assert out["line"] == "3회차 세션(0d544bc7)을 멈추고 4회차를 띄우는 중 — 길면 35초"
    assert out["icon"] and not out["none"]


def test_guard_fold_submit_puts_one_locked_button_on_the_line():
    out = _guard_run(False, True)
    assert out["extra"] == "띄우는 중" and out["talk"] == "none"


def test_guard_closes_the_more_panel_when_the_fold_stands_in_it():
    """접이가 ⋯ 안이면(이슈 #2309) 띄우는 동안 그 칸이 걷혀 머리 줄의 「띄우는 중」이 보인다."""
    out = _guard("var r = guardRig(false, true), more = {open: true};\n"
                 "r.fold.closest = function(s){ return s === '.id-more' ? more : null; };\n"
                 "W.win = run(" + json.dumps(ui.SUBMIT_GUARD_JS) + ", W.doc);\nsubmit(W.doc, r.f, r.b); flush();\n"
                 "console.log(JSON.stringify({open: more.open, fold: r.fold.style.display}));")
    assert out == {"open": False, "fold": "none"}


def test_guard_other_forms_keep_the_ellipsis_and_bfcache_restores_html():
    out = _guard(r"""
var f = new El('FORM'), b = new El('BUTTON'); b._text = '저장'; f.sel['button[type=submit]'] = [b];
W.doc = mkdoc({});
var win = run(""" + json.dumps(ui.SUBMIT_GUARD_JS) + r""", W.doc);
submit(W.doc, f, b); flush();
var r = guardRig(false, false); var w2 = run(""" + json.dumps(ui.SUBMIT_GUARD_JS) + r""", W.doc);
submit(W.doc, r.f, r.b); flush();
W.doc.querySelectorAll = function(s){ return s === 'button[type=submit][data-guard]' ? [b, r.b]
  : (s === '.lfold[data-busy-hid]' ? [r.fold] : []); };
W.doc.querySelector = function(s){ return null; };
w2.listeners.pageshow[0]({persisted: true});
console.log(JSON.stringify({plain: b.textContent, launch: r.b.innerHTML, fold: r.fold.style.display}));
""")
    assert out == {"plain": "저장", "launch": '<span class="msr">play_arrow</span> 띄우기', "fold": ""}


def test_guard_release_is_the_same_function_pageshow_runs():
    """칸 하나 꼴 셸이 GET 폼 이동을 새 칸으로 넘기면 문서가 그대로 남는다 — 뒤로 오면 단추가 「…」 로 잠긴 채라(이슈 #20445 판 2 리뷰 I-3)
    셸이 `wdSubmitGuard.release()` 로 푼다. 풀이는 pageshow 와 같은 함수이고 잠긴 단추만 되돌린다(잠그기 전에 부르면 아무것도 안 한다)."""
    out = _guard(r"""
var f = new El('FORM'), b = new El('BUTTON'), other = new El('BUTTON'); b._text = '고른 종류 보기'; other._text = '저장';
f.sel['button[type=submit]'] = [b];
W.doc = mkdoc({});
var win = run(""" + json.dumps(ui.SUBMIT_GUARD_JS) + r""", W.doc);
var before = typeof win.wdSubmitGuard.release;
win.wdSubmitGuard.release();                                  // 잠그기 전 — 아무 일 없다
submit(W.doc, f, b); flush();
var locked = [b.textContent, b.disabled];
W.doc.querySelectorAll = function(s){ return s === 'button[type=submit][data-guard]' ? [b] : []; };
W.doc.querySelector = function(s){ return null; };
win.wdSubmitGuard.release();
console.log(JSON.stringify({before: before, locked: locked, text: b.textContent, disabled: b.disabled, guard: b.dataset.guard || null,
  same: win.listeners.pageshow.length === 1}));
""")
    assert out == {"before": "function", "locked": ["…", True], "text": "고른 종류 보기", "disabled": False, "guard": None, "same": True}


# toast_url.js — 한 번 쓰는 쿼리 지우기

@pytest.mark.parametrize("href,expect", [
    ("https://x/issues/7?launched=0d544bc7", "https://x/issues/7"),
    ("https://x/wd/issues/7?look=live&back=%2Fnow", "https://x/wd/issues/7?back=%2Fnow"),
    ("https://x/issues?added=12&q=a", "https://x/issues?q=a"),
    ("https://x/sessions?look=live", None),            # 다른 화면의 같은 이름 쿼리는 그대로
    ("https://x/issues/7?fresh=1", None),
])
def test_toast_url_strips_one_time_queries(href, expect):
    out = _node(r"""
var got = null, location = {href: %s};
new Function('location', 'history', %s)(location, {replaceState: function(a, b, u){ got = String(u); }});
console.log(JSON.stringify(got));
""" % (json.dumps(href), json.dumps(ui.TOAST_URL_JS)))
    assert out == expect


def test_feel_values_come_from_the_shared_module():
    """토스트 4초·누를 때 진동은 공용 손맛 모듈 `esqFeel.K`(`note`·`buzz`) 한 곳이다(이슈 #20186) — 머리에 따로 안 둔다.
    동작(진동 [10]·토스트 4000ms)은 위 시험이 페이지처럼 `feel.js` 를 먼저 실은 채 잰다."""
    js = ui.LAUNCH_JS
    assert "K().note" in js and "window.esqFeel.buzz(" in js
    assert "BUZZ_MS" not in js and "TOAST_MS" not in js and "vibrate" not in js
