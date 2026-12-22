// web/todos.js 를 DOM 흉내(최소) 위에서 돌려 보는 시험 장치 — pytest(tests/test_todos_js.py)가 부른다.
// 인자: JSON {scenario, k, base, halt}. 출력: JSON 한 줄. 진짜 브라우저가 아니다 — 스크립트 안 판정(빈 화면 조건·되돌리기 묶음 펴기)만 본다.
const fs = require('fs'), path = require('path');
const cfg = JSON.parse(process.argv[2]);
const listeners = {}, defers = [];
let moCb = null;
function el(o) {
  const e = Object.assign({hidden: false, nodeType: 1, style: {}, attrs: {}, textContent: ''}, o);
  e.getAttribute = n => (n in e.attrs ? e.attrs[n] : null);
  e.hasAttribute = n => n in e.attrs;
  e.setAttribute = (n, v) => { e.attrs[n] = String(v); };
  e.classList = e.classList || {toggled: {}, toggle(c, on) { this.toggled[c] = !!on; }, contains: () => false};
  e.addEventListener = () => {};
  return e;
}
const ul = el({innerHTML: ''});
const band = el({attrs: {'data-k': JSON.stringify(cfg.k), 'data-base': JSON.stringify(cfg.base)}});
const foldedLi = cfg.folded ? el({outerHTML: cfg.folded}) : null;     // 서버 `band_html` 이 그린 접어 둠 덩어리
band.querySelector = s => (s === 'ul' ? ul : s === 'li[data-folded]' ? foldedLi : null);
const emptyEl = el({hidden: true});
const tailEl = el({innerHTML: cfg.tail || ''}), footEl = el({innerHTML: '맡길 거리'});      // 빈 화면 문장의 접어 둔 말 · 내 차례 묶음 끝 줄 링크
emptyEl.querySelector = s => (s === '[data-fold]' ? tailEl : null);
const giveBtns = (cfg.rows || []).map(iid => {
  const a = el({attrs: {href: '/issues/' + iid, 'data-give-href': '/delegate?q=' + iid, 'data-give-word': '맡길 거리'}, lastChild: {nodeValue: ' 열기'}});
  a.closest = s => (s === '.td-row' ? el({attrs: {'data-iid': String(iid)}}) : null);
  return a;
});
const root = el({});
const secs = {}, rowsByKey = {};
root.querySelector = s => {
  if (s === '.td-band') return band;
  if (s === '.td-empty') return emptyEl;
  if (s === '.td-gfoot a[data-give]') return footEl;
  const m = /data-key="([^"]+)"/.exec(s);
  return m ? (rowsByKey[m[1]] || null) : null;
};
root.querySelectorAll = s => (s === 'a[data-give-href]' ? giveBtns : []);
function mkSec(id) {
  const n = el({id, shown: 2});
  const head = el({textContent: '2'});
  n.querySelector = s => (s === '.td-gh .td-n' ? head : null);
  n.querySelectorAll = s => (s === '.td-row' ? n.rows : []);
  n.head = head; n.rows = [];
  return n;
}
function mkRow(key, sec) {
  const r = el({attrs: {'data-key': key, 'data-kind': 'todo', 'data-iid': '7'}, textContent: 'x'});
  r.closest = s => (s === '.td-sec' ? sec : null);
  r.querySelector = () => null;
  r.getClientRects = () => (r.hidden ? [] : [1]);
  sec.rows.push(r);
  return r;
}
global.window = {esqSwipe: {bind() {}, detail() {}, fold() { return () => {}; }, still: () => true, pending: () => false, phone: () => false,
  defer(f, o) { defers.push(o); }}, addEventListener() {}, MutationObserver: function (cb) { moCb = cb; this.observe = () => {}; }};
global.document = {querySelector: s => (s === '.td' ? root : null), addEventListener: (t, f) => { (listeners[t] = listeners[t] || []).push(f); },
  createElement: () => el({}), getElementById: () => null};
global.location = {href: 'http://x/todos'};
global.getComputedStyle = () => ({});
global.MutationObserver = window.MutationObserver;
new Function(fs.readFileSync(path.join(__dirname, '..', 'web', 'todos.js'), 'utf8'))();

function frag(part, attrs, rows) {
  const n = el({attrs: Object.assign({'data-part': part, 'data-src': '/x?part=' + part}, attrs)});
  n.matches = s => s === '.td-frag';
  n.querySelector = () => null;
  n.querySelectorAll = s => (s === '.td-row[data-key]' ? rows || [] : []);
  return n;
}
function feed(...nodes) { moCb([{type: 'childList', addedNodes: nodes}]); }

if (cfg.scenario === 'empty') {
  const zero = {}; ['ask', 'fail', 'stall', 'acct', 'rep'].forEach(k => { zero[k] = 0; });
  Object.assign(zero, cfg.counts || {});     // 갈래 하나를 null(「세는 중」) 등으로 덮는다
  const topAttrs = {'data-counts': JSON.stringify(zero)};
  if (cfg.halt) topAttrs['data-halt'] = cfg.halt;
  feed(frag('top', topAttrs), frag('rep', {}));
  console.log(JSON.stringify({emptyHidden: emptyEl.hidden, isEmpty: root.classList.toggled['td-is-empty'], band: ul.innerHTML}));
} else if (cfg.scenario === 'fold') {
  // 골격 접어 둠의 「밀어 둔 결정」 링크를 위 조각의 `data-dfr`(답 기다림 행에 선 이슈의 결정을 뺀 목록)로 줄인다
  const topAttrs = {'data-counts': JSON.stringify(cfg.counts)};
  if (cfg.dfr !== undefined) topAttrs['data-dfr'] = JSON.stringify(cfg.dfr);
  if (cfg.give) topAttrs['data-give'] = JSON.stringify(cfg.give);
  feed(frag('top', topAttrs));
  if (cfg.again) feed(frag('top', Object.assign({}, topAttrs, {'data-give': JSON.stringify(cfg.again)})));
  console.log(JSON.stringify({band: ul.innerHTML, tail: tailEl.innerHTML, foot: footEl.innerHTML,
    rows: giveBtns.map(a => [a.attrs.href, a.lastChild.nodeValue])}));
} else if (cfg.scenario === 'undo') {
  // 한 묶음에 행 둘 — 동작 1(X)·동작 2(Y)를 보내 둔 채 다시 끼워진 조각의 X'·Y' 를 차례로 다시 접으면 묶음이 숨고(동작 2 의 secs),
  // 동작 1 을 되돌리면 X' 와 함께 그 묶음이 펴져야 한다.
  const sec = mkSec('td-todo');
  const X = mkRow('todo-1', sec), Y = mkRow('todo-2', sec);
  rowsByKey['todo-1'] = X; rowsByKey['todo-2'] = Y;
  const submit = (id) => {
    const f = el({action: '/todos/done'});
    f.querySelectorAll = () => [el({value: String(id)})];
    f.matches = () => false; f.closest = s => (s === '.td' ? root : null);
    listeners.submit.forEach(h => h({target: f, defaultPrevented: false, preventDefault() {}}));
  };
  submit(1); submit(2);
  const X2 = mkRow('todo-1', sec), Y2 = mkRow('todo-2', sec);
  sec.rows = [X2, Y2];
  feed(frag('rep', {}, [X2, Y2]));
  const before = {secHidden: sec.hidden, x: X2.hidden, y: Y2.hidden};
  defers[0].onUndo();
  console.log(JSON.stringify({before, after: {secHidden: sec.hidden, x: X2.hidden, y: Y2.hidden}, defers: defers.length}));
}
