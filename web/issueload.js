/* 「그 이슈 몫 CPU」(이슈 #20268, 설계 specs/2026-12-15-issue-load-20268-plan.md 2.2 → #20762) — `flow_view.render_page` 끝 인라인.
   목록이 보이는 동안 5초마다 `GET /issues/load` 를 받아 값 표(오른쪽 판과 폰 시트)의 「CPU」 줄(`dd[data-ldv="<번호>"]`)을 채운다. 값이 없으면 줄째 숨는다.
   작업 탭의 행에는 알약이 없다. 그 밖의 행(`.wf-row[data-key="issue-<번호>"]`, 펼친 자리의 자식 행 `kid-<부모>-<번호>` 도)의
   제목 칸 번호(`.wf-t > .id`) 바로 뒤에
   `span.wf-ld` 를 넣거나 고치거나 지운다. 폰과 데스크톱이 같은 칸이다(제목 칸은 두 꼴 모두 맨 윗줄이라 밀려 숨지 않는다).

   - 문턱: 0.3코어 밑이면 안 보인다(낮춘 이슈는 값이 작아도 「낮춤」이 선다). 2코어 이상이면 주의 색(`.wr`).
   - 글은 CSS `::after { content: attr(data-t) }` 로 그린다 — 제목 칸의 `textContent` 가 깨끗해야 시트 머리·끌기 그림자가 제목에 값을 안 실고,
     거르기 칠하기(`[data-wd-name]`)가 알약 글을 낱말로 안 집는다. 읽기 이름은 `aria-label`.
   - 첫 표본이 모이는 동안(`measuring`)과 꺼진 때(`off`)는 있던 알약을 그대로 둔다. 응답에 없는 이슈의 알약은 지운다.
   - 목록 조각이 갈리면(`web/flow.js` 의 30초 갱신이 목록 뿌리를 통째로 바꾼다) 마지막 응답으로 다시 칠한다 — 뿌리의 부모를 지켜본다.
   - 이슈 행이 하나도 없으면 받지 않는다(받는 일이 곧 표본 훑기를 깨우는 일이다). 숨은 탭에서는 받지 않는다.
   순수 부분은 `window.wdIssueLoad` 로 내놓아 node 시험(tests/test_issueload_js.py)이 부른다. DOM 은 사본 콘솔에서 잰다. */
(function () {
'use strict';
var TICK = 5000;      // 받는 간격(ms) — 서버 표본 간격(5초)과 같다
var MIN = 0.3;        // 이 코어 밑이면 알약을 안 낸다
var WARN = 2.0;       // 이 코어 이상이면 주의 색

/* ── 순수 부분 ── */
function fmt(v) { return (Math.round(v * 10) / 10).toFixed(1); }
/* info: `{cpu, gate, n, pcs}`(없으면 0 으로 읽는다), low: 이 이슈를 낮춰 두었나, lost: 이 이슈의 세션이 있는데 못 읽은 PC(이슈 #20676 — 빈칸은
   「안 쓴다」로 읽히니 「모름」을 세운다). 안 낼 때 null, 낼 때 `{text, cls, tip}` */
function badge(info, low, lost) {
  var cpu = info && +info.cpu > 0 ? +info.cpu : 0, gate = info && +info.gate > 0 ? +info.gate : 0, n = info && +info.n > 0 ? +info.n : 0;
  low = !!low;
  if (cpu < MIN && !low && !lost) return null;
  var text = (cpu >= MIN ? [fmt(cpu) + '코어'] : []).concat(low ? ['낮춤'] : [], lost ? ['모름'] : []).join(' · ');
  var tip = '이 이슈 프로세스 ' + n + '개 · 세션과 워크트리 ' + fmt(Math.max(0, cpu - gate)) + '코어';
  if (fmt(gate) !== '0.0') tip += ' · 머지 게이트 ' + fmt(gate) + '코어';
  for (var pc in (info && info.pcs) || {}) tip += ' · ' + pc + ' ' + fmt(info.pcs[pc]) + '코어';
  tip += ' · 5초 표본';
  if (lost) tip = lost + ' 의 값을 못 읽었다' + (cpu >= MIN ? ' · 읽은 것은 ' + tip : '');
  if (low) tip += ' · 낮춘 이슈 — 되돌리기는 행 시트';
  return {text: text, cls: cpu >= WARN ? 'wr' : '', tip: tip};
}
/* 행 열쇠의 이슈 번호 — 목록 행 `issue-<번호>` 와 펼친 자리의 자식 행 `kid-<부모>-<번호>`(이슈 #20284, 제목 칸이 같은 꼴이라 알약도 같다).
   그 꼴이 아니면 null */
function issueOf(key) { var m = /^issue-(\d+)$/.exec(key || '') || /^kid-\d+-(\d+)$/.exec(key || ''); return m ? m[1] : null; }
/* 응답 → 이슈 번호(글) → 알약. 응답이 `ready` 가 아니면 null(있던 알약을 둔다는 뜻) */
function plan(reply, nums) {
  if (!reply || reply.state !== 'ready') return null;
  var issues = reply.issues || {}, lowSet = {}, out = {};
  (reply.low || []).forEach(function (n) { lowSet[String(n)] = true; });
  nums.forEach(function (n) { out[n] = badge(issues[n], lowSet[n], (reply.unknown || {})[n]); });
  return out;
}
/* 행 하나에 알약을 맞춘다 — 같으면 속성을 안 건드린다(깜빡임·관찰 소음 없음) */
function patchRow(row, b) {
  var old = row.querySelector('.wf-t > .wf-ld');
  if (!b) { if (old && old.parentNode) old.parentNode.removeChild(old); return; }
  var el = old;
  if (!el) {
    var id = row.querySelector('.wf-t > .id');
    if (!id || !id.parentNode) return;
    el = row.ownerDocument.createElement('span');
    el.setAttribute('role', 'img');
    id.parentNode.insertBefore(el, id.nextSibling);
  }
  var cls = 'wf-ld' + (b.cls ? ' ' + b.cls : '');
  if (el.getAttribute('class') !== cls) el.setAttribute('class', cls);
  if (el.getAttribute('data-t') !== b.text) el.setAttribute('data-t', b.text);
  if (el.getAttribute('title') !== b.tip) el.setAttribute('title', b.tip);
  var al = '이 이슈 CPU ' + b.text;
  if (el.getAttribute('aria-label') !== al) el.setAttribute('aria-label', al);
}
window.wdIssueLoad = {pure: {badge: badge, issueOf: issueOf, plan: plan, patchRow: patchRow}};

/* 값 표의 「CPU」 줄 하나 — 시트는 행의 숨은 덩이를 베끼니 행 안의 자리도 채워 둔다 */
function patchCell(dd, b) {
  var line = dd.parentNode, t = b ? b.text : '', tip = b ? b.tip : '';
  if (dd.textContent !== t) dd.textContent = t;
  if ((dd.getAttribute('title') || '') !== tip) dd.setAttribute('title', tip);
  if (line.hidden !== !b) line.hidden = !b;
}
window.wdIssueLoad.pure.patchCell = patchCell;

if (typeof document === 'undefined') return;

/* ── 화면 연결 ── */
var WDB = '';
var last = null, busy = false, timer = 0, deb = 0, seq = 0;

function rows() { return [].slice.call(document.querySelectorAll('.wf-row[data-key^="issue-"], .wf-row[data-key^="kid-"]')); }
function paint() {
  var nums = [], by = [];
  function add(el, n, fn) { if (n) { nums.push(n); by.push([el, n, fn]); } }
  rows().forEach(function (r) { if (!r.closest('[data-groups]')) add(r, issueOf(r.getAttribute('data-key')), patchRow); });
  [].forEach.call(document.querySelectorAll('[data-ldv]'), function (d) { add(d, d.getAttribute('data-ldv'), patchCell); });
  var p = plan(last, nums);
  if (!p) return;
  by.forEach(function (x) { x[2](x[0], p[x[1]]); });
}
function schedule() { clearTimeout(timer); if (document.visibilityState === 'visible') timer = setTimeout(pull, TICK); }
function pull() {
  clearTimeout(timer);
  if (document.visibilityState !== 'visible' || busy) return;
  if (!rows().length) { schedule(); return; }
  busy = true;
  var my = ++seq;
  fetch('/issues/load', {credentials: 'same-origin', cache: 'no-store', headers: {Accept: 'application/json'}})
    .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
    .then(function (j) { if (my === seq && j && j.state) { if (j.state === 'ready') last = j; paint(); } })
    .catch(function () { /* 조용히 — 다음 틱에 다시 */ })
    .then(function () { busy = false; schedule(); });
}
function repaint() { clearTimeout(deb); deb = setTimeout(paint, 30); }

document.addEventListener('visibilitychange', function () { if (document.visibilityState === 'visible') pull(); else clearTimeout(timer); });
var list = document.querySelector('[data-pane=list]');
if (list && list.parentNode && window.MutationObserver) new MutationObserver(repaint).observe(list.parentNode, {childList: true});
var pane = document.querySelector('[data-pane=detail]');      // 판은 열 때마다 새로 받는다 — 다음 5초를 기다리지 않는다
if (pane && window.MutationObserver) new MutationObserver(repaint).observe(pane, {childList: true});
pull();
})();
