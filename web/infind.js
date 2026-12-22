/* 화면 안 찾기 — 엔진·찾은 자리 칩·칠하기(이슈 #20007 판 2). 계약은 specs/2026-12-06-screen-find-pan2-plan.md 「window._inf 계약」,
   판단은 specs/2026-12-06-screen-find-mockups/decisions.md 판단 1~21·42·46·47(2.3절)·5절 손맛 값·6절 구현자 몫.
   - 입력은 검색 창(searchwin.js)에만 있다. 여기는 지금 화면 글에서 찾고, 고른 자리로 데려가고, 화면 아래 칩 하나를 세운다.
   - 색인은 블록 요소 하나 안의 글 조각을 이어 붙인 문자열 + 조각별 자리 표다 — 굵게·링크가 끼어도(「고객 <b>사</b>」) 맞고,
     블록은 건너지 않는다. 시안(sf.js)은 글 조각 하나 안에서만 맞춰 그 경우를 놓쳤다.
   - 색인은 창을 열 때(prime) 조각 나눠 짓는다(한 번에 ~8ms). 글쇠마다 화면을 다시 훑으면 /batch 에서 한 글자 1.3초였다(판단 46).
   - 화면 조각이 바뀌면 300ms 쉰 뒤 다시 센다 — 쉼 없이 바뀌는 화면(1초 시계)이라도 1.5초에 한 번은 센다. 창 층·칩·경고 줄 안의
     변화는 무시한다 — 안 그러면 창이 글쇠마다 다시 그리는 것만으로 색인이 무너진다(시안의 약점).
   - 창의 그리기는 색인을 기다리지 않는다(find 의 nowait) — 다 지어지기 전에는 null 이고, 다 지어지면 onRecount 가 다시 그리게 한다.
   - 검색 창(searchwin.js)보다 앞에 실린다. 칩 가운데 단추는 누를 때 `window._sw` 를 읽는다 — 실릴 때 기대지 않는다.
   window._inf = {prime, find, row, name, lazy, land, hide, onRecount, state} */
(function(window, document){
  'use strict';
  if (window._inf) return;

  var SLICE_MS = 8;          /* 색인 조각 하나에 쓰는 시간(판단 46 — 구현자 몫) */
  var RECOUNT_MS = 300;      /* 화면 조각이 바뀐 뒤 다시 세기까지 쉼(5절 손맛 값) */
  var RECOUNT_MAX_MS = 1500; /* 바뀜이 쉬지 않고 이어져도 이만큼 지나면 센다 — 300ms 보다 자주 바뀌는 화면에서 쉼이 영영 안 온다 */
  var RESTART_MAX = 3;       /* 조각 나눠 짓는 중 화면이 바뀌면 처음부터 — 이 횟수 뒤로는 끝까지 걷고 낡음 표시만 단다(굶음 막기) */
  var PRE_MAX = 200;         /* 발췌 앞 글은 맞은 자리 앞 이만큼만 읽는다 — 긴 덩이 통째로 자르지 않는다 */
  var LAND_PCT = 0.33;       /* 찾은 자리를 화면 높이 33% 에 세운다(판단 7, 5절) */
  var NOTE_MS = 4000;        /* 갱신 경고 줄이 떠 있는 시간(판단 19) */
  var SPACER_PX = 64;        /* 칩이 서 있는 동안 본문 끝 여백(판단 42) */
  var SNIP_LEAD = 4;         /* 발췌는 맞은 자리 앞 4자부터 — searchwin.js snip 과 같은 규칙(창 결정 56) */
  var SEP = '\u0000';        /* 덩이 사이 칸막이 — 공백도 낱말 글자도 아니라 접어 맞추기(\s+)·낱말 경계가 건너지 않는다 */
  var PREFIX = /^[#@?~\/>]/; /* 접두는 다른 범위를 고른 것(2.3 Q5) */
  var WORDCH = /[0-9A-Za-zᄀ-ᇿ㄰-㆏가-힣]/;   /* 낱말 경계 — 영숫자·한글 바깥(계획 작업 1) */

  /* 찾기 범위에서 뺄 것(판단 14, 2.3 Q6) — 셸 머리(`body>.top`)·서브탭(`.top` 바로 뒤 `.chips`, ui.subnav — 본문 첫 `.chips` 를
     서브탭으로 걷던 셸 CSS 계약과 같은 고르개)·하단 탭과 면 전환(`body>nav`)·서랍·FAB·시트 껍데기·당겨 새로 고침, 검색 창 층과
     그 시트, 이 파일의 칩·경고 줄·여백, 뜨는 덧층(툴팁·표지·keys.js 의 키 알림 줄·키 권함·어느 키 상자·토스트·새 변경 줄·화면 마킹),
     글이 아닌 것. `.chips` 를 통째로 빼면
     본문의 첫 칩 줄(/issues 만든 순의 거르기·/decisions)까지 빠진다 */
  var CHROME = 'body>.top,body>.top+.chips,[data-subnav],body>nav,aside.drawer,.fab,.fabscrim,.sheetscrim,.edgeband,.ptr';
  var FLOAT = '.sw-layer,#sw-sheet,#sw-sheet-scrim,.inf-chip,.inf-note,.inf-spacer,.tipbox,.hkhint,.hkline,.hkpromo,.hkwhich,.toast,.fr-bar,.markui,.markhl,.markbar';
  var SKIP = CHROME + ',' + FLOAT + ',.sheet,script,style,noscript,template,textarea,select,option,svg,[aria-hidden=true],.msr,[data-fresh-ignore]';
  /* 맨 위 층 — 열린 시트·대화창이 있으면 그 안만 찾는다(2.3 Q6). 검색 창 층은 닫힌 뒤에도 `hidden` + `aria-modal` 로 DOM 에
     남으니(rowpanel.js 와 같은 함정) 보이는 것만 센다 */
  var LAYERS = 'dialog[open],[aria-modal=true],.sheet.on,form.ni.on';
  var HEAD = 'h1,h2,h3,h4,h5,h6,summary,.bt-name,.nx-t,dt,th';
  var MODAL = 'dialog[open],[aria-modal=true],.sheet.on,.sw-sheet.open,form.ni.on';

  var mqPhone = window.matchMedia ? window.matchMedia('(max-width:700px), (max-width:1179px) and (pointer:coarse)') : null;
  function isPhone(){ return !!(mqPhone && mqPhone.matches); }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function now(){ return window.performance && performance.now ? performance.now() : Date.now(); }
  function shown(el){ return !!el && el.getClientRects().length > 0; }
  function clip(t, n){ t = String(t || '').replace(/\s+/g, ' ').trim(); return t.length > n ? t.slice(0, n - 1) + '…' : t; }
  function firstSummary(d){
    for (var c = d.firstElementChild; c; c = c.nextElementSibling) if (c.tagName === 'SUMMARY') return c;
    return null;
  }
  /* 요소 사이를 띄어 읽는다 — textContent 는 「이전 기록 85건기록 81」처럼 붙인다(판단 5) */
  function txt(el){
    if (!el) return '';
    var out = [], w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (var n; (n = w.nextNode());){
      var pe = n.parentElement;
      if (pe && pe.closest('.msr,[aria-hidden=true],button')) continue;
      var v = n.nodeValue.trim(); if (v) out.push(v);
    }
    return out.join(' ');
  }
  function topLayer(){
    var ls = document.querySelectorAll(LAYERS), top = null;
    for (var i = 0; i < ls.length; i++){
      var el = ls[i];
      if (el.closest('.sw-layer,#sw-sheet') || !shown(el)) continue;
      top = el;                    /* 문서 차례로 마지막 것 — 나중에 연 덧창이 위에 선다 */
    }
    return top || document.body;
  }

  /* ── 색인 ──────────────────────────────────────────────────────────────
     덩이(seg) = 블록 경계 사이의 인라인 글 한 줄기. {s, e: 큰 문자열 안 자리, ns: 글 조각, os: 조각마다 시작 자리, blk, fold}.
     큰 문자열(big)은 덩이 글을 SEP 로 이어 붙인 것 — 글쇠마다 정규식 한 번으로 훑는다. */
  var IDX = null;            /* 다 지은 색인 {root, big, segs, ss, gen, stale} */
  var B = null;              /* 짓는 중인 것 */
  var gen = 0, sliceT = 0, busy = false, restarts = 0;

  function Builder(root){
    this.root = root; this.parts = []; this.len = 0; this.segs = []; this.cur = null;
    this.stack = [{el: root, block: true, fold: null, details: null, blk: root}];
    this.node = root.firstChild; this.done = !this.node; this.dirty = false; this.late = false;
    this.lastP = null; this.lastVis = true;
  }
  Builder.prototype.close = function(){
    var c = this.cur; if (!c) return;
    this.cur = null;
    if (!c.has){ this.parts.length = c.pi; this.len = c.s; return; }   /* 공백뿐인 덩이는 버린다 */
    c.e = this.len;
    this.parts.push(SEP); this.len += 1;
    this.segs.push(c);
  };
  /* 부모 맥락 p 아래 자식 자리의 접힌 곳 — 닫힌 details 의 첫 summary 밖이면 그 접이 */
  function foldUnder(p, el){
    if (p.fold) return p.fold;
    if (p.details && !(el && el === firstSummary(p.details))) return p.details;
    return null;
  }
  Builder.prototype.enter = function(el){
    if (el.matches(SKIP)) return null;
    var p = this.stack[this.stack.length - 1], fold = foldUnder(p, el);
    var d = getComputedStyle(el).display;
    if (d === 'none') return null;
    /* 그려지지 않은 것(숨은 탭 판·화면 밖 면)은 뺀다 — 닫힌 <details> 안만 예외(2.3 Q6). display:contents 는 상자가 없다 */
    if (!fold && d !== 'contents' && el.getClientRects().length === 0) return null;
    var block = !(d === 'inline' || d === 'contents') || el.tagName === 'BR';
    if (block) this.close();
    var c = {el: el, block: block, fold: fold, details: (!fold && el.tagName === 'DETAILS' && !el.open) ? el : null,
             blk: block ? el : p.blk};
    this.stack.push(c);
    return c;
  };
  Builder.prototype.leave = function(){
    var c = this.stack.pop();
    if (c && c.block) this.close();
  };
  Builder.prototype.text = function(n){
    var v = n.nodeValue; if (!v) return;
    var p = this.stack[this.stack.length - 1], pe = n.parentNode;
    if (pe !== this.lastP){ this.lastP = pe; this.lastVis = !(pe.nodeType === 1 && getComputedStyle(pe).visibility === 'hidden'); }
    if (!this.lastVis){ this.close(); return; }
    var fold = foldUnder(p, null);
    if (this.cur && this.cur.fold !== fold) this.close();
    if (!this.cur) this.cur = {s: this.len, e: 0, pi: this.parts.length, ns: [], os: [], blk: p.blk, fold: fold, has: false};
    var c = this.cur;
    c.ns.push(n); c.os.push(this.len);
    if (!c.has && /\S/.test(v)) c.has = true;
    this.parts.push(v); this.len += v.length;
  };
  /* 깊이 우선으로 걷다 마감 시각이 지나면 멈춘다 — 다음 조각이 이어 걷는다. 끝까지 갔으면 true */
  Builder.prototype.run = function(until){
    var root = this.root, k = 0;
    while (this.node){
      if (this.dirty) return false;
      if (until && (++k & 31) === 0 && now() > until) return false;
      var n = this.node, down = false;
      if (n.nodeType === 3) this.text(n);
      else if (n.nodeType === 1) down = !!this.enter(n);
      if (down && n.firstChild){ this.node = n.firstChild; continue; }
      if (down) this.leave();
      while (n !== root && !n.nextSibling){
        n = n.parentNode;
        if (!n || n === root){ n = null; break; }
        this.leave();
      }
      this.node = n && n !== root ? n.nextSibling : null;
    }
    this.close();
    this.done = true;
    return true;
  };
  Builder.prototype.finish = function(){
    var ss = new Array(this.segs.length);
    for (var i = 0; i < this.segs.length; i++) ss[i] = this.segs[i].s;
    return {root: this.root, big: this.parts.join(''), segs: this.segs, ss: ss, gen: ++gen, stale: this.late};
  };
  function startBuild(){
    clearTimeout(sliceT);
    B = new Builder(topLayer());
  }
  /* 조각 나눠 짓기 — setTimeout 사슬(requestIdleCallback 은 치는 동안 밀려 끝이 늦다). 다 지으면 cb */
  var buildCbs = [];
  function buildSliced(cb){
    if (cb && buildCbs.indexOf(cb) < 0) buildCbs.push(cb);
    if (!B || B.root !== topLayer()){ restarts = 0; startBuild(); }
    clearTimeout(sliceT); busy = true;
    (function slice(){
      if (!B){ busy = false; return; }
      /* 짓는 중 화면이 바뀌었다 — 처음부터. 1초 시계처럼 쉬지 않고 바뀌면 영영 못 끝내니 몇 번 뒤로는 끝까지 걷고 낡음만 단다 */
      if (B.dirty){ if (restarts++ < RESTART_MAX) startBuild(); else { B.dirty = false; B.late = true; } }
      if (B.run(now() + SLICE_MS)){ IDX = B.finish(); B = null; busy = false; restarts = 0; var cs = buildCbs; buildCbs = []; cs.forEach(function(f){ try { f(); } catch (_) {} }); return; }
      sliceT = setTimeout(slice, 0);
    })();
  }
  function buildSync(){
    clearTimeout(sliceT); busy = false; restarts = 0;
    if (!B || B.dirty || B.root !== topLayer()) startBuild();
    B.run(0);
    IDX = B.finish(); B = null;
    var cs = buildCbs; buildCbs = []; cs.forEach(function(f){ try { f(); } catch (_) {} });
  }
  function ready(){ return !!(IDX && IDX.root === topLayer() && IDX.root.isConnected); }
  /* 그 자리에서 동기로 짓는다 — 옛 색인 기준의 맞춰 쥐기(afterRecount)는 할 것이 없어 버린다(부르는 쪽이 곧 센다). 다만 창이 색인을
     기다리던 중(nowait 이 null 을 돌려줬다)이면 그 창이 다시 그리게 한 박자 뒤에 알린다 — 안 그러면 창은 「읽는 중」에 멈춘다 */
  function syncBuild(){
    buildCbs = []; buildSync();
    if (waiting){ waiting = false; setTimeout(fire, 0); }
  }
  /* 색인이 아직 없으면(또는 맨 위 층이 바뀌었으면) 그 자리에서 동기로 짓는다. 낡은(stale) 색인은 다시 세기가 갈아 끼울 때까지 쓴다 —
     글쇠마다 동기로 다시 지으면 시계가 도는 화면에서 치는 대로가 무너진다 */
  function ensureIndex(){ if (!ready()) syncBuild(); }
  /* 찾은 곳 자리는 그것을 센 색인(S.idx) 기준이다 — 새 색인이 지어져도 다시 셀 때까지 옛 자리로 읽는다 */
  function segAt(pos){
    var X = S.idx, ss = X.ss, lo = 0, hi = ss.length - 1;
    while (lo < hi){ var mid = (lo + hi + 1) >> 1; if (ss[mid] <= pos) lo = mid; else hi = mid - 1; }
    return X.segs[lo];
  }
  /* 큰 문자열 자리 → (글 조각, 조각 안 자리). end 면 끝 자리(앞 조각 끝을 고른다) */
  function nodeAt(seg, pos, end){
    var os = seg.os, lo = 0, hi = os.length - 1;
    while (lo < hi){ var mid = (lo + hi + 1) >> 1; if (end ? os[mid] < pos : os[mid] <= pos) lo = mid; else hi = mid - 1; }
    return {n: seg.ns[lo], o: pos - os[lo]};
  }

  /* ── 찾기 ── */
  var S = {q: '', bo: {c: false, w: false, re: false}, key: null, idx: null, n: 0, cur: -1, hs: [], he: [], rows: {}, hl: null, anc: null};
  function rxEsc(s){ return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }
  function makeRx(q, bo){
    var src = bo.re ? q : q.split(/\s+/).map(rxEsc).join('\\s+');   /* 공백은 접어 맞춘다(2.3 Q5) */
    try { return new RegExp(src, 'g' + (bo.c ? '' : 'i')); } catch (_) { return null; }   /* 틀린 식은 0 — 예외 없이 */
  }
  /* 글 str 하나를 훑어 맞은 곳을 hs·he 에 (str 자리 + base)로 싣는다. 빈 맞음·덩이 걸침은 버리고, 낱말 경계는 str 안에서 잰다 */
  function scanStr(str, rx, w, base, hs, he){
    var m;
    rx.lastIndex = 0;
    while ((m = rx.exec(str))){
      var s = m.index, e = s + m[0].length;
      if (e === s || m[0].indexOf(SEP) >= 0){ rx.lastIndex = s + 1; continue; }
      if (w && (WORDCH.test(str.charAt(s - 1)) || WORDCH.test(str.charAt(e)))){ rx.lastIndex = s + 1; continue; }
      hs.push(base + s); he.push(base + e);
    }
  }
  /* 색인(big·segs)에서 찾는다 — 순수 함수(시험 손잡이 _t). 낱말 찾기는 큰 문자열을 한 번에 훑는다: 바꾼 글자·\s+ 는 칸막이(SEP)를
     못 건넌다. 정규식은 덩이마다 따로 훑는다 — `.`·`[^x]`·`\D` 는 칸막이를 건너 덩이 걸친 맞음이 버려지고 s+1 부터 다시 훑어
     맞음이 빠지고 시간이 제곱으로 는다(2000줄 화면에서 `a.*q` 1.2초). 그래서 정규식의 `^`·`$` 는 덩이 처음·끝이다 */
  function scanIdx(big, segs, q, bo){
    var hs = [], he = [];
    if (!q || PREFIX.test(q)) return {hs: hs, he: he};
    var rx = makeRx(q, bo); if (!rx) return {hs: hs, he: he};
    try {
      if (!bo.re) scanStr(big, rx, bo.w, 0, hs, he);
      else for (var i = 0; i < segs.length; i++){ var g = segs[i]; scanStr(big.slice(g.s, g.e), rx, bo.w, g.s, hs, he); }
    } catch (_) { return {hs: [], he: []}; }
    return {hs: hs, he: he};
  }
  function scan(){
    var r = scanIdx(S.idx.big, S.idx.segs, S.q, S.bo);
    S.hs = r.hs; S.he = r.he; S.rows = {}; S.hl = null;
    return r.hs.length;
  }
  /* opt.nowait — 색인이 아직 없으면(맨 위 층이 바뀐 때 포함) 짓지 않고 null. 조각 나눠 짓기를 걸어 두고, 다 지어지면 onRecount 로
     알린다(창의 그리기가 쓴다 — 창을 열자마자 기억한 낱말로 그리면 첫 그림 전에 화면 전체를 동기로 지었다). 낡은 색인은 그대로 쓴다.
     nowait 없이(착지·그 밖)는 그 자리에서 동기로 짓는다 */
  var waiting = false;
  function find(q, bo, opt){
    q = String(q == null ? '' : q).trim(); bo = bo || {};
    var b = {c: !!bo.c, w: !!bo.w, re: !!bo.re}, key = q + SEP + (b.c ? 1 : 0) + (b.w ? 1 : 0) + (b.re ? 1 : 0);
    watch();
    if (key !== S.key && chipOn) hide();   /* 다른 낱말이면 칩은 끝(2.3 Q8) */
    if (!q || PREFIX.test(q)){ S.q = q; S.bo = b; S.key = key; S.hs = []; S.he = []; S.rows = {}; S.n = 0; S.cur = -1; return 0; }
    if (opt && opt.nowait && !ready()){
      /* 기다리는 낱말로 쥐어 둔다 — 다 지어지면 afterRecount 가 이 낱말로 세고 알린다(새 색인은 S.idx 와 달라 늘 다시 센다).
         같은 낱말이면 센 것(칩이 쥔 자리)은 그대로 둔다 */
      if (key !== S.key){ S.cur = -1; S.q = q; S.bo = b; S.key = key; S.hs = []; S.he = []; S.rows = {}; S.hl = null; S.n = 0; }
      waiting = true;
      if (!busy) buildSliced(afterRecount); else if (buildCbs.indexOf(afterRecount) < 0) buildCbs.push(afterRecount);
      return null;
    }
    ensureIndex();
    if (key === S.key && S.idx === IDX) return S.n;
    if (key !== S.key) S.cur = -1;
    S.q = q; S.bo = b; S.key = key;
    rescan();
    if (IDX.stale && !mt){ dirtyAt = now(); mt = setTimeout(recount, RECOUNT_MS); }   /* 낡은 색인으로 셌다 — 곧 다시 센다 */
    return S.n;
  }
  function rescan(){
    S.idx = IDX; S.n = scan();
    if (S.cur >= S.n) S.cur = S.n ? S.n - 1 : -1;
  }
  function staticRange(i){
    var s = S.hs[i], e = S.he[i], seg = segAt(s), a = nodeAt(seg, s, false), z = nodeAt(seg, e, true);
    var init = {startContainer: a.n, startOffset: a.o, endContainer: z.n, endOffset: z.o};
    /* 칠하기에는 StaticRange — 산 Range 수천 개는 DOM 이 바뀔 때마다 모두 고쳐져 화면이 느려진다 */
    if (window.StaticRange){ try { return new StaticRange(init); } catch (_) {} }
    return liveRange(i);
  }
  function liveRange(i){
    var s = S.hs[i], e = S.he[i], seg = segAt(s), a = nodeAt(seg, s, false), z = nodeAt(seg, e, true);
    var r = document.createRange();
    try { r.setStart(a.n, a.o); r.setEnd(z.n, z.o); } catch (_) { return null; }
    return r;
  }
  /* 문서 차례로 앞선 가장 가까운 제목 — 바로 위 부모의 제목만 보면 본문 첫 줄이 모든 줄의 「있는 곳」이 된다(시안 그대로).
     summary 는 그 접이 안의 글에만 제목이다 — 시안은 접이 뒤 본문까지 앞선 접이 이름을 「있는 곳」으로 적었다 */
  function headOf(el, root){
    var w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
    w.currentNode = el;
    for (var k = 0, e; k < 4000 && (e = w.previousNode()); k++){
      if (!e.matches(HEAD) || e.contains(el) || (e.tagName === 'SUMMARY' && !(e.parentElement && e.parentElement.contains(el)))) continue;
      if (!e.closest(SKIP) && shown(e)){ var t = clip(txt(e), 40); if (t) return t; }
    }
    return '';
  }
  function row(i){
    if (!(i >= 0 && i < S.n) || !S.idx) return null;
    if (S.rows[i]) return S.rows[i];
    var s = S.hs[i], e = S.he[i], seg = segAt(s), big = S.idx.big;
    var pre = big.slice(Math.max(seg.s, s - PRE_MAX), s).replace(/\s+/g, ' ').replace(/^ /, '');
    var mid = big.slice(s, e).replace(/\s+/g, ' ');
    var post = big.slice(e, Math.min(seg.e, e + 480)).replace(/\s+/g, ' ').slice(0, 120).replace(/ $/, '');
    var a = Math.max(0, pre.length - SNIP_LEAD);
    var snip = (a > 0 ? '…' : '') + esc(pre.slice(a)) + '<b>' + esc(mid) + '</b>' + esc(post);
    var where = '', f = seg.fold;
    if (f && !f.open) where = '접힌 곳' + (function(sm){ var t = clip(txt(sm), 32); return t ? ' · ' + t : ''; })(firstSummary(f));
    else {
      var el = nodeAt(seg, s, false).n.parentElement || seg.blk;
      try { where = headOf(el, S.idx.root); } catch (_) { where = ''; }
    }
    return (S.rows[i] = {snip: snip, where: where});
  }
  function name(){
    var h = document.querySelector('body>.top h1'), t = h ? h.textContent.replace(/\s+/g, ' ').trim() : '';
    return t || document.title;
  }
  function lazy(){ return document.querySelectorAll('[data-frag]').length; }

  /* ── 칠하기(판단 8) — 칩이 서 있을 때만 ── */
  var HL = !!(window.CSS && CSS.highlights && window.Highlight);
  function paint(){
    if (!HL) return;
    if (!chipOn || S.cur < 0){ CSS.highlights.delete('wd-find'); CSS.highlights.delete('wd-find-cur'); return; }
    if (!S.hl){                           /* 모든 곳은 셀 때 한 번 — 다음·이전은 지금 자리만 바꾼다 */
      var all = new Highlight();
      for (var i = 0; i < S.n; i++){ var r = staticRange(i); if (r) all.add(r); }
      S.hl = all;
    }
    CSS.highlights.set('wd-find', S.hl);
    var cur = new Highlight(); var cr = staticRange(S.cur); if (cr) cur.add(cr);
    cur.priority = 1;
    CSS.highlights.set('wd-find-cur', cur);
  }

  /* ── 칩·경고 줄·여백 ── */
  var chip = null, note = null, spacer = null, chipOn = false, noteT = 0, unclamped = null, landAt = 0;
  /* 칩을 연 자리 — 검색 창을 열 때(prime) 포커스가 있던 곳. 창은 칩으로 착지하며 포커스를 되돌리지 않고 닫히니(searchwin
     activate) 칩이 그 자리를 들고 있다가 끌 때 돌려준다(이슈 #20316). 칩 단추로 창을 다시 열면 앞 자리를 그대로 둔다 */
  var opener = null;
  var FOCUSABLE = 'a[href],button,input,select,textarea,summary,[tabindex]';
  function ensureChip(){
    if (chip) return;
    chip = document.createElement('div');
    chip.className = 'inf-chip'; chip.setAttribute('role', 'group'); chip.setAttribute('aria-label', '찾은 자리');
    chip.innerHTML =
      '<button type="button" class="inf-ib" data-inf="prev" aria-label="이전 찾은 자리" title="이전 찾은 자리 (칩에서 Shift+Enter)">' + icon('navigate_before') + '</button>' +
      '<button type="button" class="inf-lbl" data-inf="reopen" title="화면 안 찾은 곳 목록 다시 열기" aria-label="화면 안 찾은 곳 목록 다시 열기">' + icon('find_in_page') +
      '<span class="inf-q"></span><span class="inf-n" aria-live="polite"></span></button>' +
      '<button type="button" class="inf-ib" data-inf="next" aria-label="다음 찾은 자리" title="다음 찾은 자리 (칩에서 Enter)">' + icon('navigate_next') + '</button>' +
      '<button type="button" class="inf-ib inf-x" data-inf="hide" aria-label="찾은 자리 표시 끄기" title="찾은 자리 표시 끄기 (Esc)">' + icon('close') + '</button>';
    chip.addEventListener('click', function(e){
      var b = e.target.closest && e.target.closest('[data-inf]');
      if (b) act(b.getAttribute('data-inf'));
    });
    note = document.createElement('div'); note.className = 'inf-note'; note.setAttribute('role', 'status');
    spacer = document.createElement('div'); spacer.className = 'inf-spacer'; spacer.setAttribute('aria-hidden', 'true');
    document.body.appendChild(chip); document.body.appendChild(note);
  }
  function act(a){
    if (a === 'prev') land(S.cur - 1);
    else if (a === 'next') land(S.cur + 1);
    else if (a === 'hide') hide();
    else if (a === 'reopen'){ if (window._sw && window._sw.open) window._sw.open('page', {q: S.q}); }   /* 칩은 창 밑에 남는다(Q8) */
  }
  /* 하단 탭 — 이슈 면 전환 `nav.faces` 도 body 직계로 설 수 있어 뺀다(shell.css 하단 탭 주석) */
  function bottomNav(){
    var ns = document.querySelectorAll('body>nav:not(.faces)');
    return ns.length ? ns[ns.length - 1] : null;
  }
  /* 칩이 설 바닥 기준선 — 하단 탭·대화 작성 줄(바닥 칸) 가운데 화면 안(아래 절반)의 더 위쪽, 없으면 창 높이(#20061 결정 22) */
  function chipTop(h, navTop, dockTop){
    var top = h;
    [navTop, dockTop].forEach(function(x){ if (x != null && x > h / 2 && x < h && x < top) top = x; });
    return top;
  }
  /* 대화 화면의 바닥 칸(작성 줄·알림 줄·＋ 서랍) — 대화 밖 화면은 없다 */
  function talkDock(){ return document.querySelector('#sessionchat.talk>.sc-dockwrap'); }
  var dockRo = null;
  function watchDock(on){
    if (dockRo){ dockRo.disconnect(); dockRo = null; }
    var d = on && talkDock();
    /* 알림 줄·＋ 서랍으로 바닥 칸이 자라면 칩이 함께 오른다 */
    if (d && window.ResizeObserver){ dockRo = new ResizeObserver(replace); dockRo.observe(d); }
  }
  function placeChip(){
    if (!chip) return;
    var ph = isPhone(), nav = bottomNav(), h = window.innerHeight, navTop = null, dockTop = null, dock = talkDock();
    chip.classList.toggle('inf-ph', ph); note.classList.toggle('inf-ph', ph);
    if (nav){
      var nr = nav.getBoundingClientRect(), cs = getComputedStyle(nav);
      if (nr.height && cs.display !== 'none' && cs.visibility !== 'hidden') navTop = nr.top;
    }
    if (dock){
      var dr = dock.getBoundingClientRect();
      if (dr.height) dockTop = dr.top;
    }
    var top = chipTop(h, navTop, dockTop);
    /* 하단 탭이 보이면 그 위 8px, 아니면 CSS 값(화면 아래 8px + 안전 여백) */
    chip.style.bottom = top < window.innerHeight ? (window.innerHeight - top + 8) + 'px' : '';
    /* 경고 줄은 칩 위 8px — 들어오는 움직임(translate) 중인 칩의 사각형이 아니라 놓인 자리(bottom + 높이)로 잰다 */
    var cb = parseFloat(getComputedStyle(chip).bottom) || 8;
    note.style.bottom = (chipOn && chip.offsetHeight ? cb + chip.offsetHeight + 8 : window.innerHeight - top + 8) + 'px';
  }
  function showChip(){
    ensureChip();
    var nav = bottomNav();
    if (nav && nav.parentNode === document.body) document.body.insertBefore(spacer, nav);
    else if (spacer.parentNode !== document.body) document.body.appendChild(spacer);
    spacer.style.height = SPACER_PX + 'px';
    if (!chipOn){ chipOn = true; chip.classList.add('on'); watchDock(true); }   /* 들어오는 움직임은 CSS(.on 이 붙을 때만, 움직임 줄이기면 없음) */
    /* 대화 화면은 흐름 상자가 굴려 문서 끝 여백이 안 먹는다 — 같은 여백을 CSS(talk.css `html.inf-on`)가 흐름 끝에 준다 */
    document.documentElement.classList.add('inf-on');
    placeChip();
  }
  function updChip(){
    if (!chip) return;
    chip.querySelector('.inf-q').textContent = '「' + S.q + '」';
    chip.querySelector('.inf-n').textContent = (S.cur + 1) + '/' + S.n;
  }
  function unclampOff(){ if (unclamped){ unclamped.classList.remove('inf-unclamp'); unclamped = null; } }
  function showNote(t){
    ensureChip();
    note.innerHTML = icon('warning_amber') + '<span>' + esc(t) + '</span>';
    note.classList.add('on'); placeChip();
    clearTimeout(noteT); noteT = setTimeout(function(){ note.classList.remove('on'); }, NOTE_MS);
  }
  /* 연 자리가 없거나(body 에서 연 창) 사라졌을 때 대신 갈 자리 — 지금 찾은 자리를 품은 포커스 받는 요소 */
  function hitFocusable(){
    if (!S.n || S.cur < 0) return null;
    var r = liveRange(S.cur); if (!r) return null;
    var el = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement;
    return el && el.closest ? el.closest(FOCUSABLE) : null;
  }
  function hide(){
    if (chip){
      var inChip = chip.contains(document.activeElement);   /* 칩 안에 있던 포커스만 돌려준다 — 화면 갱신으로 꺼질 때 다른 데 있던 포커스는 끌어오지 않는다 */
      chip.classList.remove('on');
      note.classList.remove('on'); clearTimeout(noteT);
      if (spacer.parentNode) spacer.parentNode.removeChild(spacer);
      /* 닫은 뒤 포커스 — 칩 안에 있었으면 연 자리로(docs/dev-standards.md 1절). 돌려줄 자리가 없을 때만 푼다 — 숨은 단추에 남기지 않는다 */
      if (inChip && window._kb0) window._kb0.giveBack(chip, opener, hitFocusable());
      if (chip.contains(document.activeElement) && document.activeElement.blur) document.activeElement.blur();
    }
    chipOn = false;
    watchDock(false);
    document.documentElement.classList.remove('inf-on');
    unclampOff();
    paint();
  }

  /* ── 찾은 자리로(판단 7) ── */
  function posCmp(an, ao, bn, bo){
    if (an === bn) return ao - bo;
    var p = an.compareDocumentPosition(bn);
    return (p & 4) ? -1 : (p & 2) ? 1 : 0;   /* 4 = b 가 뒤 */
  }
  /* (노드, 자리) 이상인 첫 찾은 곳 — 찾은 곳은 문서 차례라 반 가르기로 */
  function firstAtOrAfter(n, o){
    var lo = 0, hi = S.n;
    while (lo < hi){
      var mid = (lo + hi) >> 1, seg = segAt(S.hs[mid]), a = nodeAt(seg, S.hs[mid], false);
      if (posCmp(a.n, a.o, n, o) < 0) lo = mid + 1; else hi = mid;
    }
    return lo;
  }
  function scrollToCur(){
    var r = S.cur >= 0 ? liveRange(S.cur) : null; if (!r) return;
    var el = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement;
    var se = document.scrollingElement || document.documentElement;
    /* 가로·세로 스크롤 상자 안이면 그 상자부터 — 안쪽에서 바깥으로 */
    for (var a = el && el.parentElement; a && a !== document.body && a !== se; a = a.parentElement){
      var cs = getComputedStyle(a), sx = /(auto|scroll|overlay)/.test(cs.overflowX) && a.scrollWidth > a.clientWidth + 1,
          sy = /(auto|scroll|overlay)/.test(cs.overflowY) && a.scrollHeight > a.clientHeight + 1;
      if (!sx && !sy) continue;
      var rr = r.getBoundingClientRect(), ar = a.getBoundingClientRect();
      if (sx && (rr.left < ar.left || rr.right > ar.right)) a.scrollLeft += rr.left - ar.left - Math.max(0, (ar.width - rr.width) / 2);
      if (sy && (rr.top < ar.top || rr.bottom > ar.bottom)) a.scrollTop += rr.top - ar.top - ar.height * LAND_PCT;
    }
    var y = r.getBoundingClientRect().top + window.pageYOffset - window.innerHeight * LAND_PCT;
    /* 즉시 — 긴 화면에서 부드러운 스크롤은 느리고 어지럽다(1.2 기본값 사냥) */
    try { window.scrollTo({top: y, left: window.pageXOffset, behavior: 'instant'}); } catch (_) { window.scrollTo(window.pageXOffset, y); }
  }
  /* 찾은 곳 i 를 그것을 센 색인 그대로 쓸 수 있나 — 글 조각이 아직 문서에 붙어 있고 자리가 지금 길이 안이고, 한 조각 안의
     맞음이면 그 글이 아직 같다. 낡은 색인(1초 시계가 도는 화면에서는 거의 늘 낡았다)이어도 그 자리가 살아 있으면 다시 짓지 않는다 */
  function hitLive(i){
    var s = S.hs[i], e = S.he[i], seg = segAt(s), a = nodeAt(seg, s, false), z = nodeAt(seg, e, true);
    if (!a.n.isConnected || !z.n.isConnected || a.o > a.n.nodeValue.length || z.o > z.n.nodeValue.length) return false;
    return a.n !== z.n || a.n.nodeValue.slice(a.o, z.o) === S.idx.big.slice(s, e);
  }
  function land(i, opt){
    opt = opt || {};
    if (!S.idx || !S.n) return;
    var told = false, moved = false;
    var j = ((i % S.n) + S.n) % S.n;
    /* 낡음 표시와 상관없이 잰다 — 같은 일 안에서 바뀐 글은 MutationObserver 가 아직 안 알려 낡음 표시가 없다 */
    if (!hitLive(j)){
      /* 그 자리가 화면 갱신으로 떨어졌다 — 그 자리 (노드, 자리)를 쥐고 새로 지어 센 뒤 같은 자리를 다시 찾는다. 기다리던 다시 세기는 여기서 끝낸다 */
      var sg = segAt(S.hs[j]), at = nodeAt(sg, S.hs[j], false);
      clearTimeout(mt); mt = 0;
      if (B) B.dirty = true;            /* 짓던 것도 바뀌기 전 글을 걸었을 수 있다 — 처음부터 */
      syncBuild();
      rescan(); told = true; moved = true;
      if (!S.n){ hide(); showNote('그 자리가 화면 갱신으로 바뀌었다 — 다시 셌다'); fire(); return; }
      i = at.n.isConnected ? Math.min(firstAtOrAfter(at.n, at.o), S.n - 1) : Math.min(j, S.n - 1);
    }
    S.cur = ((i % S.n) + S.n) % S.n;
    var r = liveRange(S.cur); if (!r) return;
    var el = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement;
    /* 든 접이만 편다 — 그 접이의 summary 안이면 펴지 않는다. 칩을 꺼도 편 접이는 그대로(판단 12) */
    for (var a = el; a && a !== document.body; a = a.parentElement){
      if (a.tagName === 'DETAILS' && !a.open){ var sm = firstSummary(a); if (!(sm && sm.contains(el))) a.open = true; }
    }
    /* 말줄임 줄 풀기 — 찾은 글 위로 올라가며 실제로 넘친 말줄임·줄 자르기 하나(6절) */
    unclampOff();
    for (var e = el; e && e !== document.body; e = e.parentElement){
      var s = getComputedStyle(e), lc = s.webkitLineClamp;
      if ((s.textOverflow === 'ellipsis' || (lc && lc !== 'none')) && (e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1)){
        e.classList.add('inf-unclamp'); unclamped = e; break;
      }
    }
    S.anc = [];
    for (var p = el; p && p !== document.body; p = p.parentElement) S.anc.push(p);
    showChip();
    scrollToCur();
    landAt = Date.now();
    updChip();
    paint();
    if (!isPhone() && !opt.quiet){
      var nb = chip.querySelector('[data-inf=next]');
      if (!chip.contains(document.activeElement)) nb.focus({preventScroll: true});
    }
    if (moved && !opt.quiet) showNote('그 자리가 화면 갱신으로 바뀌었다 — 다시 셌다');
    if (told) fire();
  }
  /* 창을 닫을 때 폰 뒤로 가기(history.back)가 그 기록 칸의 스크롤 자리를 되돌린다 — 막 착지했으면 다시 세운다 */
  window.addEventListener('popstate', function(){
    if (!chipOn || Date.now() - landAt > 1000) return;
    scrollToCur();
    (window.requestAnimationFrame || setTimeout)(function(){ scrollToCur(); });
  });

  /* ── 갱신(판단 19) ── */
  var mo = null, mt = 0, dirtyAt = 0, cbs = [];
  function ignorable(m){
    var t = m.target, el = t.nodeType === 1 ? t : t.parentElement;
    if (!el || el.closest(FLOAT)) return true;
    if (m.type !== 'childList') return false;
    var ls = [m.addedNodes, m.removedNodes];
    for (var k = 0; k < 2; k++) for (var i = 0; i < ls[k].length; i++){
      var n = ls[k][i];
      if (!(n.nodeType === 1 && n.matches(FLOAT))) return false;
    }
    return true;
  }
  function watch(){
    if (mo || !window.MutationObserver || !document.body) return;
    mo = new MutationObserver(function(ms){
      for (var i = 0; i < ms.length; i++) if (!ignorable(ms[i])){ dirty(); return; }
    });
    mo.observe(document.body, {childList: true, subtree: true, characterData: true});
  }
  function dirty(){
    if (IDX) IDX.stale = true;
    if (B) B.dirty = true;
    if (!S.q) return;
    /* 쉼 300ms 를 기다리되, 첫 바뀜에서 1.5초가 지나면 쉼 없이도 센다 */
    var t = now();
    if (!mt) dirtyAt = t;
    clearTimeout(mt); mt = setTimeout(recount, Math.max(0, Math.min(RECOUNT_MS, dirtyAt + RECOUNT_MAX_MS - t)));
  }
  function fire(){ cbs.forEach(function(f){ try { f(); } catch (_) {} }); }
  function winOpen(){ return !!(window._sw && window._sw.isOpen && window._sw.isOpen()); }
  /* 다시 세기 — 칩이 서 있거나 창이 열려 있을 때만 짓는다(아무도 안 보면 낡음 표시만 두고 다음 find 가 짓는다) */
  function recount(){
    mt = 0;
    if (!S.q || document.visibilityState === 'hidden' || (!chipOn && !winOpen())) return;
    buildSliced(afterRecount);
  }
  function curPos(){
    if (S.cur < 0 || S.cur >= S.n || !S.idx) return null;
    var a = nodeAt(segAt(S.hs[S.cur]), S.hs[S.cur], false);
    return {n: a.n, o: a.o, anc: S.anc || []};
  }
  /* 새 색인으로 다시 센 뒤 — 지금 자리를 같은 (노드, 자리)로 옮겨 쥐고, 그 글이 문서에서 떨어졌으면 아직 붙어 있는 가장 가까운
     조상 자리에서 다시 골라 그리로 간다 + 경고 줄(판단 19) */
  function afterRecount(){
    /* 창이 기다리던 중이면 이미 다른 길(착지 등)로 셌어도 알린다 — 창은 이 알림으로만 「읽는 중」을 벗는다 */
    var w = waiting; waiting = false;
    if (!S.q || S.idx === IDX){ if (w) fire(); return; }
    var old = curPos();
    rescan();
    if (chipOn){
      if (!S.n){ hide(); showNote('그 자리가 화면 갱신으로 바뀌었다 — 다시 셌다'); }
      else if (old && old.n.isConnected){ S.cur = Math.min(firstAtOrAfter(old.n, old.o), S.n - 1); updChip(); paint(); }
      else {
        var idx = Math.min(Math.max(S.cur, 0), S.n - 1), anc = old ? old.anc : [];
        for (var i = 0; i < anc.length; i++) if (anc[i].isConnected){ idx = Math.min(firstAtOrAfter(anc[i], 0), S.n - 1); break; }
        land(idx, {quiet: true});
        showNote('그 자리가 화면 갱신으로 바뀌었다 — 다시 셌다');
      }
    }
    fire();
  }

  /* ── 키(판단 18) — Ctrl+F 는 가로채지 않는다(판단 13) ──
     Enter·Shift+Enter 는 포커스가 칩 안일 때만, 캡처 단계에서 받는다: keys.js 의 숫자 답 유예가 Enter 를 「지금 보내기」로 먹고,
     단추 기본 동작(keydown Enter → click)과 겹치지 않게 막은 뒤 단추 뜻대로 한 번만 한다. 가운데 단추의 Enter 는 다시 열기 */
  document.addEventListener('keydown', function(e){
    if (e.key !== 'Enter' || !chipOn || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
    var b = e.target && e.target.closest && e.target.closest('[data-inf]');
    if (!b || !chip.contains(b)) return;
    e.preventDefault(); e.stopPropagation();
    if (e.shiftKey) land(S.cur - 1); else act(b.getAttribute('data-inf'));
  }, true);
  /* Esc 는 글 칸 밖 어디서나, 창·시트·덧창이 없을 때(판단 18). 셸 번들에서 keys.js(번들 뒤)보다 먼저 달린 듣개라 먼저 받는다 —
     끄면 막아서 같은 Esc 가 keys.js 의 집중 보기 풀기 등을 겹쳐 하지 않게 한다. 숫자 답 유예(되돌리기)·표지·행 메뉴는 그쪽이 먼저 */
  document.addEventListener('keydown', function(e){
    if (e.key !== 'Escape' || !chipOn || e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
    var t = e.target;
    if (t && (t.isContentEditable || (t.closest && t.closest('input,textarea,select,[contenteditable]')))) return;
    if (document.documentElement.classList.contains('sw-open') || (document.body && document.body.classList.contains('hinting'))) return;
    if (document.querySelector('details.rowmenu[open]')) return;
    try { var k = window._keyActs; if (k && k.graceOn && k.graceOn()) return; } catch (_) {}
    var ms = document.querySelectorAll(MODAL);
    for (var i = 0; i < ms.length; i++) if (shown(ms[i])) return;
    e.preventDefault();
    hide();
  });
  var raf = 0;
  function replace(){ if (!chipOn || raf) return; raf = (window.requestAnimationFrame || setTimeout)(function(){ raf = 0; placeChip(); }); }
  window.addEventListener('resize', replace);
  window.addEventListener('scroll', replace, {passive: true});              /* 하단 탭이 스크롤로 숨고 나면 칩이 따라 내려온다 */
  document.addEventListener('transitionend', function(e){ if (e.target && e.target.matches && e.target.matches('body>nav')) replace(); });

  window._inf = {
    /* 창을 열 때 — 닫혀 있는 동안 바뀐 화면(펼친 접이·고른 탭)을 놓치지 않게 열 때마다 새로 짓는다 */
    prime: function(){
      var a = document.activeElement;
      if (!(chip && chip.contains(a))) opener = a && a !== document.body && a !== document.documentElement ? a : null;
      watch(); restarts = 0; if (B) B.dirty = true; buildSliced(afterRecount);
    },
    find: find,
    row: row,
    name: name,
    lazy: lazy,
    land: function(i){ land(+i || 0); },
    hide: hide,
    onRecount: function(fn){ if (typeof fn === 'function') cbs.push(fn); },
    state: function(){ return {q: S.q, n: S.n, cur: S.cur, chip: chipOn}; },
    /* 시험 손잡이(tests/test_infind_js.py) — DOM 없는 순수 부분만 */
    _t: {makeRx: makeRx, scanIdx: scanIdx, SEP: SEP, chipTop: chipTop}
  };
})(window, document);
