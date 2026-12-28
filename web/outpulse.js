/* 처리 중 줄의 출력 칸(이슈 #20699, 설계 specs/2026-12-24-row-tokens-20699-design.md 3절 → #20762) — `flow_view.render_page` 끝 인라인.
   칸의 html 은 `pulse_view.py` 가 짓고, 여기는 목록이 보이는 동안 5초마다 `GET /issues/pulse` 를 받아 그 칸을 고친다. 글은 답의 `say` 를 그대로
   쓴다(문장은 `pulse_view.said` 한 곳에만 있다). `sub`·`subm` 은 서버가 이스케이프한 html 이고 나머지는 글이다.

   - 줄은 `data-tk` 열쇠로 찾고 열쇠마다 마지막 값을 쥔다(`held`). 목록 조각이 갈리면(`wf:swapped`) 새 칸을 움직임 없이 그 값에 맞춘다. 조각이 더 새
     값을 실어 왔으면 그쪽을 쥔다. 그래서 숫자는 줄지 않는다.
   - 쥔 값보다 작은 답은 늦게 닿은 옛 답이라 버린다. 25초 넘게 작은 값만 오면 기록이 새로 시작한 것이라 받아들인다.
   - 답에서 빠진 열쇠는 그대로 둔다. 권한 요청을 막 닫은 줄처럼 잠깐 빠지는 줄이 있다.
   - 합(⋯ 메뉴의 「처리 중 합계」)은 답이 아니라 화면에 보이는 줄에서 낸다. 게이트를 기다리며 쉬는 세션은 열쇠 둘로 와서 답을 더하면 두 번 든다.
   - 토큰을 모르는 줄에는 숫자도 막대도 없다. 0 으로 적지 않는다.
   - 작업 탭의 칸(`.slim`, 이슈 #20762)은 막대와 「34.7K 토큰」뿐이다. 「+N」 조각도, 「조용함」으로 바꿀 표지도 없어 숫자와 막대만 고친다.
   순수 부분은 `window.wdOutPulse.pure` 로 내놓는다(tests/test_outpulse_js.py). 화면은 tests/live/row-tokens.mjs 가 잰다. */
(function () {
'use strict';
var TICK = 5000;                             // 받는 간격(ms)
var STALE = 25000;                           // 이만큼 못 받으면 흐리게 한다
var GONE = 600000;                          // 줄이 사라진 열쇠를 이만큼 뒤에 잊는다
var STAND = 2500;                            // 움직임 줄이기에서 「+N」 조각이 서 있는 시간
var ROW_FULL = 7000, TOTAL_FULL = 20000, FLOOR = 12;      // `pulse_view` 와 같은 자

/* ── 순수 부분 ── */
/* `pulse_view.unit`·`height` 와 같은 정수 셈 — `toFixed` 는 딱 절반인 값에서 파이썬과 갈린다 */
function unit(n) {
  n = Math.floor(n);
  if (n < 1000) return String(n);
  if (n < 999950) { var t = Math.floor((n + 50) / 100); return Math.floor(t / 10) + '.' + t % 10 + 'K'; }
  var h = Math.floor((n + 5000) / 10000);
  return Math.floor(h / 100) + '.' + ('0' + h % 100).slice(-2) + 'M';
}
function height(v, full) { return v <= 0 ? 0 : Math.max(FLOOR, Math.min(100, Math.floor(Math.sqrt(v / full) * 100 + 0.5))); }
/* 쥔 값에서 새 값으로 — `plus` 가 0 이면 움직이지 않는다. 열쇠가 다르면 다른 회차라 잇지 않는다 */
function step(prev, next) {
  var a = prev && prev.key === next.key && prev.round != null ? prev.round : null, b = next.round;
  if (a === null) return {from: b, to: b, plus: 0};
  if (b == null || b <= a) return {from: a, to: a, plus: 0};
  return {from: a, to: b, plus: b - a};
}
/* 토큰을 아는 줄들의 합. 막대를 모르는 줄이 섞이면 `bars` 는 null 이다 */
function sum(entries) {
  var n = 0, bars = null, all = true;
  entries.forEach(function (e) {
    if (e.round == null) return;
    n += e.round;
    if (!e.bars) { all = false; return; }
    bars = e.bars.map(function (v, i) { return v + (bars ? bars[i] : 0); });
  });
  return {n: n, bars: all ? bars : null};
}
window.wdOutPulse = {pure: {unit: unit, height: height, step: step, sum: sum}};

if (typeof document === 'undefined') return;

/* ── 화면 연결 ── */
var WDB = '';
var F = window.esqFeel;
var held = {};                               // 열쇠 → 마지막 값. 목록이 실어 온 것은 `{key, round}` 뿐이고 답에서 온 것은 `say`·`bars`·`got` 까지 든다
var drew = new WeakMap();                    // 「조용함」으로 바꾼 행 → 원래 표지와 꼬리
var rolls = new WeakMap(), chips = new WeakMap();
var busy = false, met = false, dim = false, timer = 0, late = 0, again = 0;

function each(l, f) { Array.prototype.forEach.call(l, f); }
function cells() { return document.querySelectorAll('.wf-tk[data-tk]'); }
function num(el) { var v = el.getAttribute('data-n'); return v ? +v : null; }
/* 안 바뀐 글은 안 쓴다 — 5초마다 모든 줄을 다시 쓰면 글을 고르던 것이 풀리고 화면을 지켜보는 것들이 깨어난다 */
function text(el, t) { if (el && el.textContent !== t) el.textContent = t; }
function html(el, t) { if (el && el.innerHTML !== t) el.innerHTML = t; }
function attr(el, k, v) { if (el.getAttribute(k) !== v) el.setAttribute(k, v); }
function shown(el) { return !el.closest('[hidden]') && !el.closest('details:not([open])'); }

/* ── 막대와 숫자 ── */
function minutes(box, bars, full, live) {
  each(box.querySelectorAll('em'), function (em, i) {
    var h = height(bars[i], full) + '%', c = live && i === bars.length - 1 ? 'now' : '';
    if (em.style.height !== h) em.style.height = h;
    if (em.className !== c) em.className = c;
  });
}
/* 줄의 막대 상자를 값에 맞춘다. 토큰을 이제 막 읽은 줄이면 여기서 생긴다 */
function bars(c, e) {
  var box = c.querySelector('.wtk-bars'), g = e.gate;
  if (!g && !e.bars) return;
  if (!box || box.classList.contains('gate') !== !!g) {
    if (box) box.remove();
    box = document.createElement('span');
    box.className = 'wtk-bars' + (e.say.cls ? ' ' + e.say.cls : '');
    c.insertBefore(box, c.firstChild);
  }
  if (g) {
    var done = g.late_s || g.pct == null ? 100 : g.pct;
    html(box, g.segs.map(function (s) { return s === 'done' ? '<i class="full"></i>' : s === 'run' ? '<i><em style="width:' + done + '%"></em></i>' : '<i></i>'; }).join(''));
    return;
  }
  if (box.children.length !== e.bars.length) box.innerHTML = e.bars.map(function () { return '<i><em></em></i>'; }).join('');
  minutes(box, e.bars, ROW_FULL, e.live);
}
/* a 에서 b 로 세어 올린다. a 와 b 가 같으면 바로 적는다 */
function roll(el, a, b) {
  var old = rolls.get(el), me;
  if (old && old.to === b) return;           // 그 값으로 세는 중이다
  if (old) { rolls.delete(el); old.run.stop(); }
  if (a === b) { text(el, unit(b)); return; }
  me = {to: b};
  rolls.set(el, me);
  me.run = F.glide(a, b, function (v) { text(el, unit(v)); }, {ms: F.K.tkCount, ease: F.K.tkEase});
  me.run.then(function () { if (rolls.get(el) === me) { rolls.delete(el); text(el, unit(b)); } });
}
function rise(box) {
  var em = box && !box.classList.contains('gate') && box.querySelector('i:last-child>em');
  if (em) F.play(em, {scaleY: [0.3, 1.25, 1]}, {duration: F.K.tkBar / 1000, ease: F.K.tkEase});
}
/* 「+1.7K」 조각 — 뜨는 동안 이슈 글은 비켜 준다. 형편을 말하는 글(명령, 출력 없음, 게이트)은 비키지 않으니, 그 글과 자리가 겹치는
   데스크톱에서는 조각을 띄우지 않는다. 폰의 조각은 막대 왼쪽이라 겹치지 않는다(`.wtk-d` 가 안 보인다) */
function chip(c, n) {
  var p = c.querySelector('.wtk-plus'), d = c.querySelector('.wtk-d'), me = {}, ms = F.K.tkPlus;
  if (!p) return;                            // 작업 탭의 칸 — 숫자가 세어 오르는 것으로 말한다
  if (c.getAttribute('data-k')) {
    if (d.getClientRects().length) return;
    d = null;
  }
  chips.set(p, me);                          // 앞 조각의 끝맺음이 이 조각을 지우지 않게
  p.textContent = '+' + unit(n);
  function end() {
    if (chips.get(p) !== me) return;
    chips.delete(p);
    p.textContent = '';
    if (d) d.style.opacity = '';
  }
  if (F.still() || !window.Motion) {
    p.style.opacity = p.style.transform = '';
    if (d) d.style.opacity = '0';
    setTimeout(end, STAND);
    return;
  }
  p.style.opacity = '0';                     // 움직임은 다음 프레임에 시작한다 — 안 두면 조각이 한 프레임 다 보였다가 사라진 뒤 떠오른다
  /* 곡선을 안 적으면 Motion 이 전체 시간에 ease-out 을 걸어 `times` 가 앞당겨지고, 조각이 서 있는데 이슈 글이 돌아와 겹친다 */
  if (d) F.play(d, {opacity: [1, 0, 0, 1]}, {duration: ms / 1000, times: [0, 0.06, 0.86, 1], ease: 'linear'});
  F.play(p, {opacity: [0, 1, 1, 0], y: [8, 0, 0, -6]}, {duration: ms / 1000, times: [0, 0.1, 0.8, 1], ease: 'linear'}).then(end);
}

/* ── 줄 하나 ── */
/* 출력이 멈춘 줄은 앞자리 표지가 서고 까닭이 「조용함」이 된다(`outpulse.attach` 가 목록을 그릴 때 하는 일과 같다) */
function hush(row) {
  var marks = row.querySelectorAll('.wf-mk.m-work'), why = row.querySelector('.wf-st [data-v=why]'), vals = row.querySelectorAll('.wf-st .wf-v'), i;
  if (!marks.length) return;                 // 이미 조용하다고 그려졌거나 다른 까닭으로 선 줄이다
  var was = {why: why, inner: why && why.innerHTML, vals: [], marks: []};
  each(vals, function (v) { was.vals.push([v, v.className]); });
  each(marks, function (m) {
    was.marks.push([m, m.className, m.getAttribute('aria-label')]);
    m.classList.remove('m-work', 'spin');
    m.classList.add('m-quiet');
    if (m.hasAttribute('aria-label')) { m.setAttribute('aria-label', '조용함'); m.setAttribute('title', '조용함'); }
  });
  if (why) {
    why.innerHTML = '<span class="nw-k st-mute">조용함</span>';
    why.classList.remove('xm');              // 「일하는 중」은 폰에서 빼는 값이지만 「조용함」은 선다
    for (i = 0; i < vals.length; i++) vals[i].classList.toggle('m1', vals[i] === why);
  }
  drew.set(row, was);
}
/* 여러 줄이 한 답에 풀려도 목록은 한 번만 받는다 */
function renew() {
  if (again) return;
  again = setTimeout(function () { again = 0; if (window._wfRefreshSoft) window._wfRefreshSoft(); }, 0);
}
/* 되돌릴 글이 없으면(서버가 처음부터 조용하다고 그린 줄) 목록을 다시 받는다 */
function wake(row) {
  var was = drew.get(row);
  if (!was) { renew(); return; }
  drew.delete(row);
  was.vals.forEach(function (x) { x[0].className = x[1]; });
  was.marks.forEach(function (x) { x[0].className = x[1]; if (x[2] !== null) { x[0].setAttribute('aria-label', x[2]); x[0].setAttribute('title', x[2]); } });
  if (was.why) was.why.innerHTML = was.inner;
}
function put(c, e, st) {
  var s = e.say, k = c.getAttribute('data-k'), slim = c.classList.contains('slim'), row = slim ? null : c.closest('.wf-row'),
      nums = c.querySelector('.wtk-num'), b = nums && nums.querySelector('b'), run = c.querySelector('.wtk-run');
  attr(c, 'data-k', e.wait.k);
  attr(c, 'title', s.tip);
  attr(c, 'aria-label', s.tip);
  text(run, s.run);
  html(c.querySelector('.wtk-d'), s.sub);
  html(c.querySelector('.wtk-m'), s.subm);
  bars(c, e);
  if (st.to != null) {
    if (!b && nums) {                        // 토큰을 이제 막 읽었다 — 작업 탭의 칸은 비어 있어 단위 글까지 넣는다
      b = document.createElement('b');
      nums.insertBefore(document.createTextNode(slim ? ' 토큰' : ' '), nums.firstChild);
      nums.insertBefore(b, nums.firstChild);
    }
    attr(c, 'data-n', String(st.to));
    if (b) roll(b, st.from, st.to);
  }
  if (row && k !== 'quiet' && e.wait.k === 'quiet') hush(row);
  if (row && k === 'quiet' && e.wait.k !== 'quiet') wake(row);
  if (st.plus) { rise(c.querySelector('.wtk-bars')); chip(c, st.plus); }
}

/* ── ⋯ 의 「처리 중 합계」 ── */
function total(move) {
  var t = document.querySelector('[data-tka]'), got = [], live = false;
  if (!t) return;
  each(document.querySelectorAll('#wf-g-run .wf-tk[data-tk]'), function (c) {
    var h = held[c.getAttribute('data-tk')] || {}, n = num(c);
    if (n === null || !shown(c)) return;
    got.push({round: n, bars: h.bars});
    live = live || !!h.live;
  });
  t.hidden = !got.length;                    /* 도는 것이 없거나 남은 줄이 모두 토큰을 모른다 — 「합 0」은 거짓이다 */
  if (!got.length) return;
  var s = sum(got), was = num(t), up = move && s.n > was, box = t.querySelector('.wtk-bars');
  attr(t, 'data-n', String(s.n));
  roll(t.querySelector('b'), up ? was : s.n, s.n);
  if (!s.bars) return;                       // 목록이 막 갈려 막대를 아직 못 받은 줄이 있다 — 서버가 그린 막대가 더 새것이다
  minutes(box, s.bars, TOTAL_FULL, live);
  attr(t, 'title', '처리 중 ' + got.length + '개 줄의 이번 회차 출력 합 ' + s.n.toLocaleString('en-US') + '토큰 · 최근 10분 '
    + s.bars.reduce(function (a, b) { return a + b; }, 0).toLocaleString('en-US') + '토큰');
  if (up) rise(box);
}

/* ── 값 받기 ── */
function take(rows) {
  var now = Date.now(), steps = {}, up = false;
  rows.forEach(function (e) {
    var h = held[e.key], back = h && h.round != null && (e.round == null || e.round < h.round);
    if (back && now - h.got <= STALE) return;
    steps[e.key] = step(met && !back ? h : null, e);
    e.got = now;
    held[e.key] = e;
  });
  met = true;                                // 처음 받은 값에는 움직임이 없다
  each(cells(), function (c) {
    var k = c.getAttribute('data-tk'), st = steps[k];
    if (!st) return;
    put(c, held[k], st);
    up = up || st.plus > 0 && shown(c);
  });
  /* 행의 값 표 — 열린 시트와 판에도 있다 */
  [['data-tkv', 'vt'], ['data-tkl', 'vtlast']].forEach(function (x) {
    each(document.querySelectorAll('[' + x[0] + ']'), function (el) {
      var k = el.getAttribute(x[0]);
      if (steps[k] && held[k].say[x[1]]) text(el, held[k].say[x[1]]);
    });
  });
  total(up);
}
/* 새로 그려진 목록의 칸을 쥔 값에 맞춘다. 같은 값이면 목록이 그린 글이 더 새것이라 둔다 */
function seat() {
  var now = Date.now(), here = {};
  each(cells(), function (c) {
    var k = c.getAttribute('data-tk'), h = held[k], n = num(c);
    here[k] = 1;
    if (h && h.round != null && n === h.round) { h.got = now; return; }
    if (h && h.round != null && (n === null || n < h.round) && now - h.got <= STALE) {
      if (h.say) put(c, h, {from: h.round, to: h.round, plus: 0});
      else if (n !== null) { attr(c, 'data-n', String(h.round)); text(c.querySelector('.wtk-num b'), unit(h.round)); }      /* 답을 아직 못 받아 글은 없지만 숫자는 줄지 않는다 */
    } else held[k] = {key: k, round: n, got: now};
  });
  for (var k in held) if (!here[k] && now - held[k].got > GONE) delete held[k];
  total(false);
  if (dim) fade(true);
}

function fade(on) {
  dim = on;
  each(document.querySelectorAll('.wf-tk[data-tk], [data-tka]'), function (el) { if (on) el.setAttribute('data-stale', ''); else el.removeAttribute('data-stale'); });
}
function wait() { clearTimeout(late); late = setTimeout(function () { fade(true); }, STALE); }
function seen() { return document.visibilityState === 'visible'; }
function schedule() { clearTimeout(timer); if (seen()) timer = setTimeout(pull, TICK); }
function pull() {
  clearTimeout(timer);
  if (!seen() || busy) return;
  if (!cells().length) { wait(); schedule(); return; }
  busy = true;
  /* 끊긴 연결은 답도 오류도 없이 매달린다 — 그대로 두면 다시 받지 않는다 */
  fetch('/issues/pulse', {credentials: 'same-origin', cache: 'no-store', headers: {Accept: 'application/json'},
    signal: window.AbortSignal && AbortSignal.timeout ? AbortSignal.timeout(STALE) : undefined})
    .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
    .then(function (j) {
      if (j.state !== 'ready' && j.state !== 'keep') throw new Error('state');
      /* 그리다 터지면 받은 것으로 치지 않는다 — 멈춘 숫자가 흐려지지도 않고 서 있게 된다 */
      if (j.state === 'ready') try { take(j.rows); } catch (e) { console.error(e); throw e; }
      if (dim) fade(false);
      if (seen()) wait();
    })
    .catch(function () { /* 조용히 — 다음 틱에 다시 받고, 25초가 지나면 흐려진다 */ })
    .then(function () { busy = false; schedule(); });
}

document.addEventListener('visibilitychange', function () {
  if (seen()) { if (!dim) wait(); pull(); } else { clearTimeout(timer); clearTimeout(late); }
});
document.addEventListener('wf:swapped', seat);
/* 거르기와 접기가 줄을 숨기거나 보이면 합을 다시 낸다 */
var list = document.querySelector('[data-pane=list]');
if (list && list.parentNode && window.MutationObserver)
  new MutationObserver(function () { total(false); }).observe(list.parentNode, {subtree: true, attributes: true, attributeFilter: ['hidden', 'open']});
seat();
wait();
pull();
})();
