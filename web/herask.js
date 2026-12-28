/* 여기서 묻기(이슈 #20628) — 읽는 칸(`data-ask`)에서 고른 글의 뜻을 읽던 자리에서 본다. 화면은 시안 `specs/2026-12-22-ask-here-20628-mockups/decisions.md`,
   주소와 줄 꼴은 계획서 「공통 계약」이 정한다. 일하는 세션에는 아무것도 보내지 않는다.

   화면마다 갈리는 것은 어댑터 하나로 뺀다 — `wdHere.register(face, adapter)`. 없는 칸은 문서를 읽는 화면의 값(`DOC`)으로 선다.
     root          읽는 글이 든 뿌리 — 고르기를 여기서 읽는다
     host()        단추와 판을 붙일 자리. 글과 다른 뿌리(섀도)여도 된다
     scroller()    굴러가는 요소. null 이면 문서
     box()         판이 설 칸 {left,right,top,bottom} — 화면 좌표. 판은 이 칸의 아래 끝에 이 폭으로 선다
     url()         읽는 화면의 주소(서버가 원문을 찾는 열쇠)
     nearText(r)   고른 글의 앞뒤 [앞, 뒤]
     pinRow(r)     고른 글이 든 줄을 다시 찾아 주는 함수를 돌려준다 — 글이 바뀌어도 표시와 자리를 지킨다
     avoid()       단추가 비킬 떠 있는 요소
     icon(이름)    아이콘 하나
     skip          고른 글에서 뺄 선택자
     face(요소)    그 요소가 든 읽는 칸(없으면 `[data-ask]`). 표지를 달 수 없는 문서(리포트)가 쓴다
     token()       부름에 싣는 토큰(없으면 스크립트의 `data-token`)
     read          답이 오기 전 이름표에 쓸 {name, here}
     onOpen()·onClose()  판이 서고 걷힐 때 그 화면이 더 할 일(작성 줄 잠그기). 하단 줄 비키기는 어느 화면이나 같아 `stand` 가 한다
   대화 면처럼 읽는 동안 글이 바뀌고 바닥에 다른 칸이 붙는 화면이 더 쓰는 것(없으면 안 한다)
     onAsk(r)      물음마다 — 고른 글(없으면 null)이 바뀌었다
     onRest()      닫은 뒤 굴린 자리까지 되돌아왔다
     cover()       판이 적어도 이만큼은 높아야 바닥 칸(작성 줄)을 다 덮는다
     floor(r)      고른 글이 굴러가지 않는 바닥 칸 안이면 그 칸. 글을 굴리는 대신 칸을 들어 올린다
     above(판)     먼저 닫힐 다른 층이 떠 있나 — Esc 를 비킨다
     back(단추)    누른 입구가 곧 사라지는 것이면(메뉴의 줄) 닫은 뒤 초점이 갈 자리
     reply         참이면 `r` 이 판이 열린 동안 묻기 칸으로 간다(그 화면의 글 칸이 덮여 있다)

   서버가 준 글은 모두 `textContent` 로만 들어간다(`h`). 글자로 HTML 을 짓는 자리를 만들지 마라 — 답은 읽던 글을 옮긴 것이라 무엇이든 들어 있다. */
(function(){
  'use strict';
  if (window.wdHere) return;
  var me = document.currentScript, set = me ? me.dataset : {}, BASE = set.hereBase || '';
  var MQ = window.matchMedia('(max-width:1179px) and (pointer:coarse)');
  /* 손맛 값의 정본은 `web/feel.js` 다. 여기 값은 그 파일을 안 싣는 문서의 몫이다 */
  var K = Object.assign({slop: 8, close: 0.25, full: 24, dur: 300, leave: 160, buzz: 10, buzzBack: 5,
                         askSettle: 250, askGap: 36, askLate: 4000, askMark: 1500, askFling: 0.28}, window.esqFeel && window.esqFeel.K);
  var WORD = '무슨 뜻이고 여기서 무슨 구실을 하나', EASY = '이 부분을 쉽게 풀어 달라';     /* 서버의 `herask.Q_WORD`·`Q_LONG` 과 같은 글 */
  var LONG = 30, MORE = 3, LOW = 0.58, HIGH = 0.92, PICK_MS = 120000, QMAX = 2000, NEAR = 80;
  /* 부름 하나를 기다리는 시한(ms). 서버의 시한은 답 45초, 웹 60초(오래 생각하는 effort 는 120초이고 그때는 서버가 `wait` 로 알린다)이고 끝 줄은 저장을 다시 해 보느라 17초까지 더 늦다(`herask_run`) — 그보다 길게 둔다.
     `look` 다시 붙은 뒤 첫 줄까지, `back` 다시 붙기 전에 쉬는 틈(거듭할수록 두 배), `quiet` 화면이 깨어났을 때 이만큼 조용했으면 다시 붙는다 */
  var BASE_WAIT = {ask: 70000, web: 85000}, WAIT = Object.assign({look: 10000, back: 400, quiet: 3000}, BASE_WAIT), TRIES = 5;
  var A = null, adapters = {}, BODY = document.body;
  var chip = null, sel = null, held = null, last = null, touch = false, down = false, settle = 0, shut = 0;
  var panel = null, S = null, runs = [], opener = null, keep = null, pin = null, markT = 0;
  var up = 0, top0 = null, base = 0, anim = 0, gliding = false, goal = 0, drift = 0, lifted = null, pad = null, H = 0, hist = false, scrollMode = '', names = null, watch = null, seen = null, sayT = 0;

  function phone(){ return MQ.matches; }
  function still(){ return window.matchMedia('(prefers-reduced-motion:reduce)').matches; }
  function buzz(ms){ try { navigator.vibrate(ms); } catch (e) {} }

  /* 키 층(`keys.js`). 리포트에는 없고, 본문에 `id="_kb0"` 이 있으면 그 요소가 같은 이름으로 잡힌다 */
  function layer(){ var k = window._kb0; return k && typeof k.takeEsc === 'function' ? k : null; }

  /* ── 그리기 바탕 ── */
  function h(tag, at){
    var el = document.createElement(tag);
    Object.keys(at || {}).forEach(function(k){
      var v = at[k];
      if (v === false || v == null) return;
      el.setAttribute(k, v === true ? '' : v);
    });
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, x){
    if (Array.isArray(x)) x.forEach(function(y){ add(el, y); });
    else if (x != null && x !== false && x !== '') el.append(x.nodeType ? x : String(x));
  }
  function icon(name){
    return A && A.icon ? A.icon(name) : h('span', {'class': 'msr', 'aria-hidden': 'true'}, name);
  }
  function btn(act, cls, kids, at){ return h('button', Object.assign({type: 'button', 'class': cls, 'data-a': act}, at), kids); }
  function cutq(q, n){ return '「' + (q.length > n ? q.slice(0, n) + '…' : q) + '」'; }
  /* 끝 글자에 받침이 있으면 「을」 */
  function eul(w){ var c = w.charCodeAt(w.length - 1) - 0xAC00; return w + (c >= 0 && c < 11172 && c % 28 ? '을' : '를'); }
  function two(n){ return (n < 10 ? '0' : '') + n; }
  function when(iso){
    var d = new Date(iso), n = new Date(), day = function(x){ return new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime(); };
    if (isNaN(d)) return '';
    var t = two(d.getHours()) + ':' + two(d.getMinutes()), gap = Math.round((day(n) - day(d)) / 86400000);
    return (gap === 0 ? '오늘 ' : gap === 1 ? '어제 ' : two(d.getMonth() + 1) + '-' + two(d.getDate()) + ' ') + t;
  }

  /* ── 본문의 글과 자리 ── */
  var BLOCK = /^(P|DIV|LI|UL|OL|TABLE|TR|TD|TH|H[1-6]|PRE|BLOCKQUOTE|SECTION|ARTICLE|DT|DD|SUMMARY|DETAILS|FIGCAPTION|HEADER|FOOTER|BR|HR)$/;
  /* 아이콘 글자와 단추는 읽는 글이 아니다. 화면마다 다른 것(줄 번호, 대화의 시각)은 어댑터의 `skip` 이다 */
  function skipped(n){ return !!n.parentElement.closest((A.skip ? A.skip + ',' : '') + '.msr,script,style,button,[data-ask-skip]'); }
  function blockOf(n){ var e = n.parentElement; while (e && !BLOCK.test(e.tagName)) e = e.parentElement; return e; }
  function walk(root, fn){
    var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), n;
    while ((n = w.nextNode())) if (n.data && !skipped(n) && fn(n) === false) return;
  }
  function textOf(r){
    var out = '', prev = null, root = r.commonAncestorContainer;
    var take = function(n){
      if (!r.intersectsNode(n)) return;
      var s = n === r.startContainer ? r.startOffset : 0, e = n === r.endContainer ? r.endOffset : n.data.length, b = blockOf(n);
      if (e <= s) return;
      out += (prev && prev !== b ? '\n' : '') + n.data.slice(s, e); prev = b;
    };
    if (root.nodeType === 3) { if (!skipped(root)) take(root); } else walk(root, take);
    return out.replace(/\s+/g, ' ').trim();
  }
  function faceOf(r){ var n = r.commonAncestorContainer, e = n.nodeType === 1 ? n : n.parentElement; return e && (A.face ? A.face(e) : e.closest('[data-ask]')); }
  function nearText(r){
    var root = faceOf(r), a = '', b = '';
    if (!root) return ['', ''];
    walk(root, function(n){
      var c = r.comparePoint(n, 0);
      if (n === r.startContainer) a += n.data.slice(0, r.startOffset); else if (c < 0) a += n.data;
      if (a.length > 4000) a = a.slice(-400);
      if (n === r.endContainer) b += n.data.slice(r.endOffset); else if (c > 0) b += n.data;
      return b.length < 400;
    });
    return [a.replace(/\s+/g, ' ').slice(-NEAR), b.replace(/\s+/g, ' ').slice(0, NEAR)];
  }
  /* 표시한 자리 — 줄을 다시 찾는 함수와 그 줄 안 몇째 같은 글인지를 쥔다. 본문 조각이 통째로 바뀌면(작업 트리 자동 갱신, 대화 새 글) 다시 짚는다 */
  function pinOf(r){
    var row = A.pinRow(r), el = row && row(), at = 0, raw = r.toString(), pre;
    if (!el || !raw) return null;
    pre = document.createRange();
    try { pre.setStart(el, 0); pre.setEnd(r.startContainer, r.startOffset); } catch (e) { return null; }
    pre = pre.toString();
    for (var i = pre.indexOf(raw); i >= 0; i = pre.indexOf(raw, i + 1)) at++;
    return {row: row, raw: raw, at: at};
  }
  function find(p){
    var el = p && p.row(), all = '', nodes = [], w, n, i = -1, k = 0, r;
    if (!el) return null;
    w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    while ((n = w.nextNode())) { nodes.push([n, all.length]); all += n.data; }
    do { i = all.indexOf(p.raw, i + 1); } while (i >= 0 && k++ < p.at);
    if (i < 0) return null;
    r = document.createRange();
    nodes.forEach(function(x){
      var end = x[1] + x[0].data.length;
      if (i >= x[1] && i < end) r.setStart(x[0], i - x[1]);
      if (i + p.raw.length > x[1] && i + p.raw.length <= end) r.setEnd(x[0], i + p.raw.length - x[1]);
    });
    return r;
  }
  function rects(r){ return r ? Array.prototype.filter.call(r.getClientRects(), function(x){ return x.width > 0; }) : []; }
  function paintMark(r){
    clearTimeout(markT);
    if (!window.CSS || !CSS.highlights || !window.Highlight) return;
    if (r) CSS.highlights.set('wd-ask', new Highlight(r)); else CSS.highlights.delete('wd-ask');
  }
  /* 쥔 자리가 살아 있나 — 본문이 바뀌어 빠졌으면 다시 찾아 칠한다 */
  function live(){
    if (keep && keep.startContainer.isConnected && !keep.collapsed && (!pin || keep.toString() === pin.raw)) return keep;
    if (!pin) return null;
    keep = find(pin);
    paintMark(keep);
    return keep;
  }

  /* ── 고르기와 묻기 단추 ── */
  function selection(){ return window.getSelection(); }
  function pick(){
    var s = selection();
    if (!s || !s.rangeCount || s.isCollapsed) return null;
    var r = s.getRangeAt(0), t;
    if (!faceOf(r) || (panel && panel.contains(r.commonAncestorContainer))) return null;
    t = textOf(r).replace(/^「([^「」]+)」$/, '$1');
    return t ? {text: t.slice(0, QMAX), range: r.cloneRange(), pin: pinOf(r)} : null;
  }
  function dropChip(){ if (chip) { chip.remove(); chip = null; } }
  function drawChip(){
    if (!sel) { dropChip(); return; }
    last = {text: sel.text, range: sel.range, pin: sel.pin, t: Date.now()};
    if (set.hereChip === 'off') return;
    var rs = rects(sel.range), B = A.box(), V = view(), low = A.floor && A.floor(sel.range) ? B.bottom : Math.min(B.bottom, V.bottom), w, hh, x, y, f, l, av;
    if (panel) low = Math.min(low, B.bottom - H);
    if (!rs.length) { dropChip(); return; }
    if (!chip) {
      chip = h('div', {'class': 'ask-chip', role: 'toolbar', 'aria-label': '고른 글', 'data-drag': true},
        btn('go', '', [icon('dictionary'), h('span', {}, '여기서 묻기'), (set.hereKey || window._keyActs) && h('kbd', {}, 'q')], {'aria-haspopup': 'dialog'}));
      A.host().append(chip);
      /* 터치는 단추를 누르는 순간 고르기가 풀린다 — 누른 때의 고른 글을 쥐어 둔다. 마우스는 기본 동작을 막아 고르기를 남긴다 */
      chip.addEventListener('pointerdown', function(){ held = sel; shut = performance.now() + 700; });
      chip.addEventListener('mousedown', function(e){ e.preventDefault(); });
      chip.addEventListener('click', function(e){ e.preventDefault(); e.stopPropagation(); go(); });
    }
    chip.classList.toggle('ph', phone());
    w = chip.offsetWidth; hh = chip.offsetHeight; f = rs[0]; l = rs[rs.length - 1];
    x = Math.max(B.left + 8, Math.min(l.left + (touch ? (l.width - w) / 2 : 0), B.right - w - 8));
    y = l.bottom + (touch ? K.askGap : 8);
    if (y + hh > low - 8) {                      /* 아래 자리가 없다 — 위로. 터치는 기기 메뉴 자리(48)까지 비킨다 */
      y = f.top - (touch ? 64 : 8) - hh;
      if (y < B.top + 8) y = low - hh - 12;
    }
    av = A.avoid && A.avoid();
    av = av && av.getClientRects().length ? av.getBoundingClientRect() : null;
    if (av && x + w > av.left - 8 && x < av.right + 8 && y + hh > av.top - 8 && y < av.bottom + 8) x = Math.max(B.left + 8, av.left - 8 - w);
    chip.style.left = Math.round(x) + 'px';
    chip.style.top = Math.round(y) + 'px';
    chip.style.visibility = l.bottom < V.top || f.top > low ? 'hidden' : '';
  }
  function reread(){ sel = pick(); drawChip(); }
  function deep(e){ return (e.composedPath && e.composedPath()[0]) || e.target; }
  /* 판이 섀도 뿌리에 서면 문서의 `activeElement` 는 그 바깥 요소다 */
  function active(){ var a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement; return a; }
  function inOurs(t){ return !!(t && t.closest && t.closest('.ask-chip,.ask')); }
  document.addEventListener('selectionchange', function(){
    if (!A) return;
    clearTimeout(settle);
    if (performance.now() < shut) { settle = setTimeout(late, 750); return; }
    var a = active();
    if (a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) && !pick()) return;
    if (!pick()) { sel = null; drawChip(); return; }
    if (!down) settle = setTimeout(reread, K.askSettle);        /* 마우스로 끄는 중이면 뗄 때 선다 */
  });
  /* 막아 둔 동안 고르기가 풀렸으면 단추만 걷는다 — 새로 세우지는 않는다 */
  function late(){ if (chip && !pick()) { sel = null; drawChip(); } }
  window.addEventListener('pointerdown', function(e){
    if (!A) return;
    var t = deep(e);
    if (!inOurs(t)) touch = e.pointerType !== 'mouse';
    if (e.pointerType === 'mouse' && e.button === 0) { down = !inOurs(t); if (down && chip) { sel = null; drawChip(); } }
    if (panel && S && S.menu && !(t.closest && t.closest('.ask'))) { S.menu = false; draw(); }
  }, true);
  window.addEventListener('pointerup', function(e){
    if (!A || e.pointerType !== 'mouse' || !down) return;
    down = false;
    setTimeout(reread, 0);                       /* 사람이 끌어 고른 것이라 `shut`(우리가 고르기를 바꾼 때)를 안 본다 */
  }, true);
  window.addEventListener('scroll', function(e){ if (chip && !(panel && panel.contains(e.target))) drawChip(); }, {capture: true, passive: true});
  function go(){
    var s = held || sel || pick();
    held = null;
    if (s) open(s.text, s.range, s.pin); else if (!panel) open('', null); else focusIn();
  }

  /* ── 굴림과 자리 되돌리기 ── */
  function scr(){ return (A.scroller && A.scroller()) || document.scrollingElement; }
  function view(){
    var el = scr();
    if (el === document.scrollingElement) return A.box();
    var r = el.getBoundingClientRect(); return {top: r.top, bottom: r.bottom};
  }
  function glide(to){
    var el = scr(), y0 = el.scrollTop, t0 = performance.now();
    cancelAnimationFrame(anim); gliding = false; drift = 0;
    if (still() || Math.abs(y0 - to) < 1) { el.scrollTop = to; return; }
    gliding = true; goal = to;
    (function f(){
      if (!gliding) return;
      var k = Math.min(1, (performance.now() - t0) / K.dur);
      el.scrollTop = drift + (k < 1 ? y0 + (to - y0) * (1 - Math.pow(1 - k, 3)) : to);
      if (k < 1) anim = requestAnimationFrame(f); else gliding = false;
    })();
  }
  /* 판을 연 때의 자리를 새로 적는다 — 사람이 굴렸으면 그 자리가 새 기준이다 */
  ['wheel', 'touchmove'].forEach(function(n){ window.addEventListener(n, function(){ gliding = false; }, {capture: true, passive: true}); });
  function rebase(){ var r = rects(keep)[0]; gliding = false; base = scr().scrollTop; up = 0; top0 = r ? r.top : null; }
  /* 글이 바뀌어 화면 쪽이 읽던 줄을 제 높이로 되굴렸다 — 사람이 굴린 것이 아니니 기준도 함께 옮긴다 */
  function nudge(d){ drift += d; base += d; }
  function floorOf(r){ return r && A.floor ? A.floor(r) : null; }
  /* 바닥 칸(결정 카드)을 `px` 만큼 들어 올린다 — 읽는 칸 위로 나간 만큼은 잘라 머리를 안 덮는다. 0 이면 내린다 */
  function lift(el, px, slow){
    var was = lifted ? lifted.px : 0, on = lifted && lifted.el, over;
    if (on && on !== el) { on.style.transform = on.style.clipPath = ''; was = 0; }
    lifted = el && px > 0 ? {el: el, px: px} : null;
    el = el || on;
    if (!el) return;
    el.style.transform = lifted ? 'translateY(' + -px + 'px)' : '';
    over = lifted ? view().top - el.getBoundingClientRect().top : 0;
    el.style.clipPath = over > 0 ? 'inset(' + Math.ceil(over) + 'px 0 0 0)' : '';
    if (slow && !still() && el.animate) el.animate([{transform: 'translateY(' + -was + 'px)'}, {transform: 'translateY(' + (lifted ? -px : 0) + 'px)'}], {duration: K.dur, easing: 'cubic-bezier(.33,1,.68,1)', id: 'wd-here'});
  }
  /* 고른 말과 다음 두 줄(48px)이 판 위에 남게, 가린 만큼만 올린다. 첫 줄은 위 16px 밖으로 안 보낸다 */
  function reveal(){
    var r = live(), fl = floorOf(r), V = view(), rs, n;
    if (fl && fl.getAnimations) fl.getAnimations().forEach(function(a){ if (a.id === 'wd-here') a.finish(); });      /* 올라가는 중에 재면 덜 올라간 자리로 읽는다 */
    rs = rects(r);
    if (!rs.length) return;
    n = Math.round(Math.min(rs[rs.length - 1].bottom + 48 - (A.box().bottom - H), rs[0].top - V.top - 16));
    if (n > 0 && fl) lift(fl, Math.min(H, (lifted ? lifted.px : 0) + n), true);
    else if (n > 0) { up = upNow() + n; glide(scr().scrollTop + n); }
  }
  /* 지금까지 올라온 만큼. 올라가는 중에 창 크기가 바뀌면 그 자리에서 다시 재니, 아직 안 간 몫을 `up` 에 두면 두 번 센다 */
  function upNow(){ return gliding ? up - (goal + drift - scr().scrollTop) : up; }
  /* 닫을 때 갈 굴림 값. 사람이 굴렸으면 지금 자리다 — 고른 줄의 화면 자리로 재니 그사이 위쪽에 글이 늘어도 맞는다 */
  function backTo(){
    var y = scr().scrollTop, q = live(), r = rects(q)[0];
    if (!up) return y;
    if (q && floorOf(q)) return gliding || Math.abs(y - base - up) <= 2 ? base : y;        /* 읽던 말이 굴러가지 않는 칸에 있다 — 앞 물음이 올린 만큼만 */
    if (!r || top0 == null) return y;            /* 읽던 줄이 없어졌다 — 되돌릴 기준이 없으니 지금 자리에 둔다 */
    if (!gliding && Math.abs(r.top - (top0 - up)) > 2) return y;
    y += r.top - top0;
    return Math.abs(y - base) < 1.5 ? base : y;
  }
  function room(px){                             /* 글 끝까지 굴려 볼 바닥 자리 */
    var el = scr() === document.scrollingElement ? BODY : scr();
    if (px == null) { if (pad) { pad.el.style.paddingBottom = pad.was; pad = null; } return; }
    if (!pad) pad = {el: el, was: el.style.paddingBottom, px: parseFloat(getComputedStyle(el).paddingBottom) || 0};
    pad.el.style.paddingBottom = pad.px + Math.max(0, px) + 'px';
  }

  /* ── 물음 하나 ──
     지금 물음은 늘 `s.turns` 의 마지막이고, 끝났는지는 서버가 안다. 그 물음의 주소는 서버가 준 번호(`s.id`)이고, 아직 못 받았으면(`begin` 앞)
     보낼 때 붙인 표(`s.req.rid`)다. 그래서 무엇이 끊겨도 그 주소로 다시 읽으면 되고, 물음을 또 보내는 것은 서버가 못 받았거나 못 끝냈다고 할 때뿐이다.
     `runs` 는 판을 닫아도 놓지 않는 물음이다 — 도는 것과, 답을 못 받아 여기에만 있는 이어 묻기 */
  function fresh(q){ return {quote: q || '', turns: [], step: 'home', read: null, root: null, id: null, saved: '', next: '', draft: ''}; }
  function busy(s){ return /^(wait|slow|stream)$/.test(s.step); }
  function lastTurn(s){ return s.turns[s.turns.length - 1]; }
  function read(s){ return s.read || Object.assign({part: false, items: [], missing: false}, A.read); }
  function blank(kind, q){ return {kind: kind, q: q, m: '', h: '', x: '', w: '', none: false, state: 'run', src: []}; }
  function token(){ return (A.token ? A.token() : set.token) || ''; }
  function call(path, at){
    at = at || {};
    at.headers = Object.assign({'X-Watchdog-Token': token()}, at.headers);
    at.credentials = 'same-origin';
    return fetch(BASE + path, at);
  }
  function addr(s){ return '/here/' + (s.id || s.req.rid) + '?url=' + encodeURIComponent(A.url()); }
  /* 줄마다 JSON 하나인 흐름을 읽는다(`at` 이 없으면 다시 붙기). 끝 줄(`end`·`fail`, 도는 것 없는 `thread`) 없이 닫히거나 시한이 지나면 다시 붙는다 —
     콘솔이 다시 떴거나, 망이 끊겼거나, 폰이 잠든 사이 연결이 오류 없이 죽은 때다. 물음 하나에 흐름은 하나다 */
  function stream(s, path, at, tries){
    var done = false, first = true, held = false, look = !at, ctl = new AbortController(), timer;
    if (s.drop) s.drop();
    s.drop = drop; s.heard = Date.now(); s.wake = late;
    function drop(){ done = true; clearTimeout(timer); ctl.abort(); }
    function arm(ms){ clearTimeout(timer); timer = setTimeout(late, ms); }
    function left(){ return Math.max(WAIT.look, (s.till || 0) - Date.now()); }
    /* 시한이 다했다. 비밀값 알림(web/secretgate.js)이 떠 있으면 사람이 답하는 중이라 세지 않고, 닫힌 뒤 처음부터 다시 센다 */
    function late(){
      if (done) return;
      if (window.wdSecret && window.wdSecret.asking()) { held = true; arm(1000); return; }
      if (held) { held = false; s.heard = s.since = Date.now(); s.till = s.since + WAIT[lastTurn(s).kind]; arm(left()); return; }
      lost();
    }
    /* 콘솔이 받지 않은 물음(4xx) — 까닭을 말하고 다시 붙지 않는다. 친 물음은 칸에 되돌려 고쳐 보내게 한다 */
    function refused(r){
      return r.text().then(function(b){
        var g = window.wdSecret && window.wdSecret.answered(r.status, b), j = null, q = s.req && !s.id && s.req.q;
        if (done) return;
        drop();
        try { j = JSON.parse(b); } catch (e) {}
        s.refused = true;
        if (q && !isStock(q) && !typing(s)) { s.draft = q; s.put = true; took(s.req.rid); }
        take(s, {t: 'fail', why: 'error', text: g && g.said || j && j.error || '콘솔이 받지 않았다(' + r.status + ')'});
      });
    }
    function lost(why){
      if (done) return;
      drop();
      if (tries < TRIES) timer = setTimeout(function(){ stream(s, addr(s), null, tries + 1); }, WAIT.back * Math.pow(2, tries));
      else verdict(s, 'error', why || '콘솔과 이어지지 않는다');      /* 물음은 `run` 으로 둔다 — 끝났는지 모른다(`retry`) */
    }
    function line(x){
      if (done) return;
      if (look && x.t === 'fail' && x.why === 'gone' && !s.id) return lost(x.text);      /* 서버가 원문을 읽는 중이면 아직 없을 수 있다 */
      if (take(s, x)) return drop();
      if (first) { first = false; if (Date.now() < s.till) tries = 0; arm(left()); }
    }
    arm(look ? WAIT.look : left());
    call(path, Object.assign({signal: ctl.signal}, at)).then(function(r){
      if (r.status >= 400 && r.status < 500) return refused(r);
      if (!r.ok || !r.body) return lost();
      var rd = r.body.getReader(), dec = new TextDecoder(), buf = '';
      (function pull(){
        rd.read().then(function(c){
          s.heard = Date.now();
          buf += dec.decode(c.value || new Uint8Array(), {stream: !c.done});
          var ls = buf.split('\n'); buf = ls.pop();
          if (c.done && buf) { ls.push(buf); buf = ''; }
          ls.forEach(function(l){ var x; if (!l.trim()) return; try { x = JSON.parse(l); } catch (e) { return; } line(x); });
          if (c.done) lost(); else if (!done) pull();
        }).catch(function(){ lost(); });
      })();
    }).catch(function(){ lost(); });
  }
  document.addEventListener('visibilitychange', function(){
    if (!document.hidden) runs.slice().forEach(function(s){ if (busy(s) && Date.now() - s.heard >= WAIT.quiet) s.wake(); });
  });
  function halt(s){                                /* 「그만두기」 — 번호를 받기 전에 눌렀으면 받는 대로 보낸다 */
    if (s.halt && s.id) call('/here/' + s.id + '/stop', {method: 'POST'}).catch(function(){ s.halt = false; paint(s); });
  }
  /* 줄 하나를 받아 물음에 적는다. 끝 줄이면 true */
  function take(s, x){
    var t = lastTurn(s), first = s.step === 'wait';
    if (x.t === 'begin') {
      s.id = x.id; s.root = x.root; landed(s); s.repo = x.repo || ''; Object.assign(t, x.turn); allow(s, x.wait);
      if (t.kind !== 'web') s.read = x.read;       /* 웹의 「읽은것」은 검색어만 말한다 — 묶음 이름표는 첫 물음의 것이다 */
      halt(s); paint(s); return false;
    }
    if (x.t === 'text') {
      t[x.k] = (t[x.k] || '') + x.s;
      clearTimeout(s.late);
      if (s.step === 'stream') paintTurn(s); else { s.step = 'stream'; paint(s); }
      return false;
    }
    if (x.t === 'none') { t.none = true; return false; }
    if (x.t === 'thread') {
      s.root = x.root; s.repo = x.repo || ''; s.quote = x.quote || ''; s.read = x.read; s.old = x.old; s.turns = x.turns; t = lastTurn(s); s.id = t.id;
      landed(s);                                    /* 받았다는 줄을 못 듣고 다시 붙었다 — 묶음이 왔으니 서버에 있다 */
      s.near = s.near || x.near;
      if (!s.url) { s.from = x.from; s.url = x.from ? x.url : ''; }        /* 다른 글에서 물은 것은 다시 물을 때도 그 글로 묻는다 */
      s.saved = x.at;
      if (t.state === 'run') {                      /* 도는 중 — 받은 데까지는 흐름이 처음부터 다시 준다 */
        s.saved = ''; s.step = 'wait'; ['m', 'h', 'x', 'w'].forEach(function(k){ t[k] = ''; });
        halt(s); waiting(s); allow(s, x.wait); paint(s); return false;
      }
      s.jump = s.turns.length > 1 && !/^(done|stopped)$/.test(t.state);        /* 끊긴 것을 열면 그 물음과 상태 칸부터 보인다 */
      verdict(s, t.why, WHY[t.state] || WHY[t.why]);
      if (first && panel && S === s) reveal();     /* 받아 둔 답은 이어 물은 것까지 한꺼번에 와 판이 처음 잰 것보다 높다 */
      return true;
    }
    if (x.t === 'end') {
      Object.assign(t, {state: x.state, src: x.src || [], at: x.at});
      if (x.state === 'stopped' && !said(t)) { s.turns.pop(); if (s.next) { delete sending[s.nid]; s.next = ''; s.put = true; } if (!s.turns.length) { finish(s, 'ans'); if (S === s) close(); return true; } }
      verdict(s, '', WHY[x.state]);
      return true;
    }
    if (x.t === 'fail') {
      s.until = x.until || '';
      if (t) t.state = 'fail';
      verdict(s, x.why, x.text);
      return true;
    }
    return false;
  }
  var WHY = {lost: '콘솔이 다시 떠서 답이 끊겼다', cut: '새 물음에 자리를 내주고 끊겼다', timeout: '제때 답이 오지 않았다', stopped: '그만둔 물음이다'};
  function said(t){ return !!(t && (t.m || t.h || t.x || t.w)); }
  /* 마지막 물음의 상태대로 판을 세운다. `why` 는 못 받은 까닭, `text` 는 상태 칸의 글이다 */
  function verdict(s, why, text){
    var t = lastTurn(s);
    s.why = text || '';
    finish(s, !t || t.state === 'done' || (t.state === 'stopped' && said(t)) ? 'ans' : why === 'limit' || why === 'cap' ? why : said(t) ? 'cut' : 'fail');
  }
  function finish(s, step){
    var q = s.next, rid = s.nid;
    clearTimeout(s.late);
    if (s.req) delete sending[s.req.rid];          /* 못 받아졌으면 남겨 둔 물음을 칸에 다시 세워도 된다 */
    runs = runs.filter(function(r){ return r !== s; });
    s.step = step; s.till = 0; s.halt = false;
    if (q && step === 'ans') { s.next = ''; ask(s, q, {rid: rid}); return; }        /* 판이 닫혔어도 묻는다 — 다시 열면 있다 */
    /* 앞 답이 끊겼거나 못 받았다 — 줄 선 물음은 칸에 되돌린다. 그새 친 글이 있으면 덮지 않고 줄에 둔다(다시 물은 답이 오면 묻는다) */
    if (q && !typing(s)) { s.next = ''; s.draft = q; s.put = true; hold(s, {value: q}); took(rid); }
    if (q || (step !== 'ans' && s.turns.length > 1)) runs.push(s);
    paint(s);
  }
  function waiting(s){
    clearTimeout(s.late);
    s.late = setTimeout(function(){ if (s.step === 'wait') { s.step = 'slow'; paint(s); } }, K.askLate);
    if (!s.till) { s.since = Date.now(); s.till = s.since + WAIT[lastTurn(s).kind]; }
    if (runs.indexOf(s) < 0) runs.push(s);
  }
  /* 서버가 알린 시한. 기다리기 시작한 때부터 세므로 다시 붙어도 늘지 않는다. 옛 서버는 안 알린다.
     「8초쯤」은 평소 시한이라고 알려 온 뒤에만 말한다(`slow === false`) — 알리기 전에 말하면 긴 시한에서 섰다가 걷힌다 */
  function allow(s, ms){
    var kind = lastTurn(s).kind;
    if (!ms) return;
    s.till = s.since + WAIT[kind] + Math.max(0, ms - BASE_WAIT[kind]);
    lastTurn(s).slow = ms > BASE_WAIT[kind];
  }
  /* 물음을 보낸다. `o` — {web: 검색어, again: 받아 둔 답이 있어도 새로, rid: 앞에 보낸 그 물음을 그대로 다시} */
  function ask(s, q, o){
    o = o || {};
    var n = s.near || ['', ''];
    s.turns.push(blank(o.web ? 'web' : 'ask', o.web || q || (s.quote.length > LONG ? EASY : WORD)));
    s.step = 'wait'; s.saved = ''; s.old = false; s.typed = s.typed && s.turns.length === 1; s.menu = s.ctx = false; s.sized = false; s.jump = s.turns.length > 1; s.full = false;
    s.id = null; s.till = 0; s.halt = s.refused = false;
    s.req = {q: q || '', web: o.web || null, again: !!o.again, rid: o.rid || ticket()};
    sending[s.req.rid] = 1;
    waiting(s);
    stream(s, '/here/ask', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(Object.assign({
      url: s.url || A.url(), quote: s.quote, before: n[0], after: n[1], root: s.turns.length > 1 ? s.root : null}, s.req))}, 0);
    paint(s);
  }
  function ticket(){ return 'r' + Array.from(window.crypto.getRandomValues(new Uint8Array(12)), function(b){ return (b < 16 ? '0' : '') + b.toString(16); }).join(''); }
  /* 물음 하나를 다시 물을 말 — 고른 말의 뜻을 물은 첫 물음은 서버가 물음을 짓는다 */
  function words(s, t, i){ return !i && s.quote && isStock(t.q) ? '' : t.q; }
  /* 상태 칸의 「다시 묻기」 — 마지막 물음을 같은 묶음에. 답이 서버에 있을 수 있으면 새로 묻지 않고 그것부터 읽는다 */
  function retry(s){
    var t = lastTurn(s);
    if (s.id && t.state === 'run') { s.step = 'wait'; s.sized = false; waiting(s); stream(s, addr(s), null, 0); paint(s); return; }
    s.turns.pop();
    if (!s.id) ask(s, s.req.q, s.req);             /* 받았다는 말을 못 들었다 — 같은 표라 닿았던 것이면 거기 붙는다 */
    else if (t.kind === 'web') ask(s, '', {web: t.q, again: true});
    else ask(s, words(s, t, s.turns.length), {again: true});
  }
  /* 웹으로 나갈 말을 확인받는 칸 */
  function webBox(s){
    var t = lastTurn(s);
    s.web = (t && t.kind === 'web' && t.q || s.quote || s.turns[0].q).slice(0, 60);
    s.back = s.step; s.step = 'web'; s.shown = ''; draw();
    if (!names) call('/here/names').then(function(r){ return r.json(); }).then(function(x){ names = x.names || []; if (s.look) s.look(); }, function(){});
    var i = panel.querySelector('#ask-webq'); if (!phone()) { i.focus({preventScroll: true}); i.select(); }
  }
  /* 머리 줄의 「다시 묻기」 — 받아 둔 답을 두고 첫 물음을 새 묶음으로 */
  function renew(s){
    var q = words(s, s.turns[0], 0);
    s.turns = []; s.root = null; s.h = 0;
    ask(s, q, {again: true});
  }
  function isStock(q){ return q === WORD || q === EASY; }

  /* ── 판 속 ── */
  function md(t){
    var out = [], code = null;
    t.split('\n').forEach(function(l){
      if (/^\s*```/.test(l)) { if (code) { out.push(h('pre', {}, code.join('\n'))); code = null; } else code = []; return; }
      if (code) { code.push(l); return; }
      if (!l.trim()) return;
      var li = /^\s*[-*] (.*)$/.exec(l);
      out.push(h('p', li ? {'class': 'li'} : {}, (li ? li[1] : l).split(/(`[^`]+`)/).map(function(x){
        return /^`[^`]+`$/.test(x) ? h('code', {}, x.slice(1, -1)) : x;
      })));
    });
    if (code) out.push(h('pre', {}, code.join('\n')));
    return h('div', {'class': 'ask-a'}, out);
  }
  function sk(n){ var el = h('div', {'class': 'ask-sk', 'aria-hidden': 'true'}); while (n--) el.append(h('i')); return el; }
  function part(k, name, src, body, side){
    return h('section', {'class': 'ask-p', 'data-k': k}, h('h3', {}, h('b', {}, name), h('small', {}, src), side), body);
  }
  function hereName(s){ return (s.from ? '그 글' : read(s).here) + '에서'; }
  function readName(s){ var r = read(s); return r.part ? '고른 자리 앞뒤만' : eul(r.name); }
  function src(t){                                /* 출처 — 이 답에서 유일한 링크다. http(s) 만 연다 */
    var links = (t.src || []).filter(function(u){ return /^https?:\/\//i.test(u); });
    if (!links.length) return null;
    return h('p', {'class': 'ask-src'}, links.map(function(u, i){
      return [i ? ', ' : '', h('a', {href: u, target: '_blank', rel: 'noopener noreferrer'}, u.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, ''))];
    }));
  }
  function parts(t, i, s){
    var end = i === s.turns.length - 1, run = end && busy(s), out = [], off = set.hereWeb === 'off', none = end && t.none && s.step === 'ans';
    var stop = btn('stop', 'ask-btn txt', '그만두기', {disabled: !!s.halt});
    if (!run && !said(t) && !t.none && /^(run|fail|cut|lost|stopped)$/.test(t.state)) return out;        /* 못 받았다 — 물음만 남기고 까닭은 상태 칸이 말한다 */
    if (t.kind === 'web') {
      return [part('w', '웹에서', run ? '찾는 중' + (t.slow === false ? ' · 8초쯤 걸린다' : '') : t.w && !t.none ? '찾은 글을 읽고' : '찾은 것 없음',
        t.w && !t.none ? [md(t.w), src(t)] : run ? sk(3) : [h('p', {}, cutq(t.q, 60) + ' 로는 나온 것이 없다.'),
          end && h('div', {'class': 'ask-acts'}, btn('web', 'ask-btn', '찾을 말 고치기'))], run ? stop : null)];
    }
    if (t.x) return [h('section', {'class': 'ask-p', 'data-k': 'x'}, md(t.x))];        /* 표식 없는 답 — 어디서 온 말인지 모르니 이름표를 안 단다 */
    var web = end && !run && !off && t.m && !t.none && /^(ans|cut)$/.test(s.step)
      ? btn('web', 'ask-btn txt', [icon('travel_explore'), '웹에서 찾아보기']) : null;
    if (t.m || (run && (!i || !t.h))) {
      out.push(part('m', '뜻', s.step === 'slow' && end ? '평소보다 오래 걸린다' : '모델이 아는 일반 설명',
        t.m ? md(t.m) : sk(s.quote.length > LONG ? 3 : 2), end && s.step === 'slow' ? stop : web));
    }
    var gone = !i && s.typed && read(s).missing && !run;       /* 쳐 넣은 말이 글에 없다 — 코드가 글을 찾아 안다(판단 19) */
    if (t.h || gone || (run && (!i || !t.m))) {
      out.push(part('h', hereName(s), readName(s) + (run && !t.h ? ' 읽는 중' : ' 읽고'),
        gone ? md(read(s).here + '에는 나오지 않는 말이다.') : t.h ? md(t.h) : sk(4)));
    }
    if (none && out.length) {
      out[0].append(h('div', {'class': 'ask-acts'}, off ? btn('talk', 'ask-btn pri', [icon('add_comment'), '새 대화로 옮기기'])
        : btn('web', 'ask-btn pri', [icon('travel_explore'), '웹에서 찾아보기'])));
    }
    return out;
  }
  function turn(t, i, s){
    var show = t.kind === 'web' ? '웹에서 찾기 — ' + t.q : i || !s.quote || !isStock(t.q) ? t.q : '';
    return h('div', {'class': 'ask-turn', 'data-last': i > 0 && i === s.turns.length - 1},
      show && h('p', {'class': 'ask-q'}, show), h('div', {'class': 'ask-ps'}, parts(t, i, s)));
  }
  function notice(bad, ic, b, t, act, name, face){
    return [h('div', {'class': 'ask-st' + (bad ? ' bad' : ''), role: 'status'}, ic, h('div', {}, h('b', {}, b), h('br'), t)),
      h('div', {'class': 'ask-acts'}, btn(act, 'ask-btn', [face, name]))];
  }
  function status(s){
    var re = function(){ return icon('replay'); };
    if (s.step === 'limit') return notice(0, icon('token'), '계정 한도가 찼다', (s.why || '한도가 풀리면 다시 묻는다').replace(/\.?$/, '.') + ' 물음은 남겨 뒀다.', 'again', '다시 묻기', re());
    if (s.step === 'cap') return notice(0, icon('warning'), '오늘 물을 몫을 다 썼다', '내일 0시에 다시 열린다. 받아 둔 답은 볼 수 있다.', 'past', '지난 물음 보기');
    if (s.step === 'fail') return notice(1, icon('warning'), s.refused ? '물음을 받지 않았다' : '답을 받지 못했다', (s.why || '답을 만들지 못했다').replace(/^답을 받지 못했다:\s{0,}/, '').replace(/\.?$/, '.') + ' 물음은 남겨 뒀다.', 'again', '다시 묻기', re());
    if (s.step === 'cut') return notice(1, icon('warning'), '답이 여기서 끊겼다', '받은 데까지 남겨 뒀다.', 'again', '다시 묻기', re());
    return null;
  }
  function top(s){
    if (s.from) return h('div', {'class': 'ask-line'}, h('span', {}, (s.saved ? when(s.saved) + ', ' : '') + s.from + '에서 물었다. 이어 물으면 그 글로 답한다'));
    if (!s.saved || !s.turns.some(said)) return null;
    return h('div', {'class': 'ask-line' + (s.old ? ' old' : '')}, s.old && icon('warning'),
      h('span', {}, when(s.saved) + '에 받은 답' + (s.old ? '. 글이 그 뒤 바뀌었다' : '')), s.step === 'ans' && btn('renew', 'ask-btn txt', [icon('replay'), '다시 묻기']));
  }
  function hits(w){ w = w.toLowerCase(); return (names || []).filter(function(n){ return n && w.indexOf(n.toLowerCase()) >= 0; }); }
  function webForm(s){
    var inp = h('input', {'class': 'ask-in', id: 'ask-webq', autocomplete: 'off', enterkeyhint: 'search', maxlength: 80}), warn, b, lab = h('span', {}, '찾기');
    inp.value = s.web;
    b = h('b'); warn = h('p', {'class': 'w', role: 'status'}, icon('warning'), h('span', {}, '사내에서 쓰는 이름이 들었다: ', b));
    function look(){ var x = hits(inp.value); s.web = inp.value; warn.hidden = !x.length; b.textContent = x.join(', '); lab.textContent = x.length ? '이대로 찾기' : '찾기'; if (inp.isConnected) size(); }
    inp.addEventListener('input', look); look();
    s.look = look;
    return h('form', {'class': 'ask-web', 'data-a': 'webgo'}, h('label', {'for': 'ask-webq'}, '이 글자만 밖으로 나간다'), inp, warn,
      h('small', {}, '읽던 글과 물음은 검색에 싣지 않는다.'),
      h('div', {'class': 'r'}, h('button', {'class': 'ask-btn pri', type: 'submit'}, icon('travel_explore'), lab), btn('webno', 'ask-btn', '그만두기')));
  }
  function row(r){
    return btn('row', 'ask-row', [h('b', {}, r.quote || r.q), h('time', {}, when(r.at)), h('span', {}, r.s || (r.none ? '모르는 이름이다' : '받은 답이 없다'))], {'data-root': r.root});
  }
  function home(s){
    var l = s.list, out = [], pk = last && Date.now() - last.t < PICK_MS ? last.text : '';
    if (!l) return s.lost ? h('p', {'class': 'ask-none'}, '지난 물음을 읽지 못했다. 묻는 것은 된다.') : sk(3);
    if (pk && !(l.mine || []).some(function(r){ return r.quote === pk; })) {
      out.push(btn('last', 'ask-btn ask-last', [icon('dictionary'), h('span', {}, '방금 고른 ' + cutq(pk, 60) + ' 묻기')]));
    }
    if (l.mine.length) out.push(h('div', {'class': 'ask-lh'}, l.here + '에서 물은 것 ' + l.mine.length), l.mine.map(row));
    else out.push(h('p', {'class': 'ask-none'}, '글에서 말을 고르면 「여기서 묻기」 단추가 뜬다. 고르기 어려운 말은 아래 칸에 적는다.'));
    if (l.other.length) {
      out.push(btn('other', 'ask-lh', ['다른 글에서 물은 것 ' + l.other.length, s.wide ? icon('expand_less') : icon('expand_more')], {'aria-expanded': String(!!s.wide)}));
      if (s.wide) out.push(l.other.map(row));
    }
    return out;
  }
  function ctx(s){
    var r = read(s);
    return h('dl', {'class': 'ask-ctx'}, r.items.map(function(x){ return [h('dt', {}, x[0]), h('dd', {}, x[1])]; }));
  }
  function body(s){
    if (s.step === 'home') return home(s);
    if (s.step === 'web') return webForm(s);
    return [top(s), s.ctx && ctx(s), s.turns.map(function(t, i){ return turn(t, i, s); }),
      s.next && h('div', {'class': 'ask-turn'}, h('p', {'class': 'ask-q'}, s.next), h('p', {'class': 'ask-src'}, '앞 답이 끝나면 묻는다')), status(s)];
  }
  function menu(){
    var r = function(a, ic, t){ return btn(a, '', [ic, h('span', {}, t)], {role: 'menuitem'}); };
    return h('div', {'class': 'ask-menu', role: 'menu', 'aria-label': '더 보기'}, r('copy', icon('content_copy'), '답 복사'),
      r('talk', icon('add_comment'), '새 대화로 옮기기'), r('issue', icon('note_add'), '새 이슈로 옮기기'),
      r('past', icon('dictionary'), '지난 물음'), r('ctx', icon('info'), '함께 읽은 것'));
  }
  /* 긴 제목은 가운데를 줄여 처음과 끝 8자를 함께 보인다 */
  function title(q){
    if (!q) return h('span', {}, '여기서 묻기');
    if (q.length <= 16) return h('span', {}, '「' + q + '」');
    return [h('span', {'class': 'a'}, '「' + q.slice(0, -8)), h('span', {'class': 'z'}, q.slice(-8) + '」')];
  }

  /* ── 판 그리기 — 머리와 속은 다시 짓고, 쓰는 칸은 남긴다(치던 글과 한글 조합이 끊기지 않게) ── */
  function footKind(s){
    if (/^(web|limit|fail|cap)$/.test(s.step) && !(s.step === 'fail' && s.refused)) return '';
    if (s.step !== 'home' && s.turns.slice(1).filter(function(t){ return t.kind !== 'web' && /^(run|done)$/.test(t.state); }).length >= MORE) return 'end';
    return s.step === 'home' ? 'home' : 'more';
  }
  function foot(s){
    var kind = footKind(s), was = panel.querySelector('.ask-f'), ph, inp;
    if (was && was.dataset.kind === kind) inp = was.querySelector('input');
    else {
      if (was) { inp = was.querySelector('input'); if (inp && inp.value) s.draft = inp.value; was.remove(); inp = null; }
      if (!kind) return;
      if (kind === 'end') {
        panel.append(h('div', {'class': 'ask-f', 'data-kind': kind}, h('span', {'class': 'ask-end'}, '이어 묻기는 ' + MORE + '번까지다.'),
          btn('talk', 'ask-btn', [icon('add_comment'), '새 대화로 옮기기'])));
        return;
      }
      ph = (kind === 'home' ? '모르는 말' : '이어서 묻기') + ' · 세션에는 안 간다';
      inp = h('input', {'class': 'ask-in', name: 'q', placeholder: ph, 'aria-label': ph, autocomplete: 'off', enterkeyhint: 'send', maxlength: 1000});
      panel.append(h('form', {'class': 'ask-f', 'data-kind': kind, 'data-a': 'ask'}, inp, h('button', {'class': 'ask-btn', type: 'submit'}, '묻기')));
      s.put = true;
    }
    if (inp && s.put) {
      s.put = false;
      if (s.draft) inp.value = s.draft; else if (!inp.value) inp.value = left(s, kind);
      s.draft = ''; hold(s, inp);
      if (!inp.value) claim(s, kind, inp);
    }
  }
  /* 치던 물음은 이 기기에 남는다(web/keep.js) — 물음 묶음마다 하나, 아직 묶음이 없으면 `new`. 판의 쓰는 칸은 한 줄이라 되살린 줄은 세우지 않는다 */
  function keepName(s){ return 'ask-here:' + (s.root || 'new'); }
  function left(s, kind){ var W = window.wdKeep, e = W && (s.root || kind === 'home') && W.get(keepName(s)); return e ? String(e.v) : ''; }
  function hold(s, inp){
    var W = window.wdKeep, k = keepName(s);
    if (!W) return;
    if (s.lent) { s.lent(); s.lent = null; }        /* 칸에 되세운 물음을 사람이 고치거나 보냈다 — 이제 치던 글이다 */
    if (s.kept && s.kept !== k) W.del(s.kept);      /* 물음을 보내 묶음이 섰다 */
    if (inp.value) { s.kept = k; W.own(inp, W.set(k, inp.value)); }
    else if (s.kept) { W.del(k); s.kept = ''; }
  }
  function typing(s){ var W = window.wdKeep, i = panel && S === s && panel.querySelector('.ask-f input'); return !!(i && i.value || s.draft || W && W.get(keepName(s))); }
  /* 보낸 물음과 줄 선 물음은 서버가 받았다고 할 때까지(`begin`) 따로 남는다 — 이름이 물음표(rid)라 그새 치는 글과 섞이지 않는다.
     `sending` 은 이 문서가 아직 들고 있는 물음이다 */
  var sending = {}, SENT = 'ask-sent:';
  function park(s, q, rid){ sending[rid] = 1; if (window.wdKeep) window.wdKeep.set(SENT + rid, {k: keepName(s), q: q}); return rid; }
  function took(rid){ delete sending[rid]; if (window.wdKeep) window.wdKeep.del(SENT + rid); }
  function landed(s){ if (s.req) took(s.req.rid); if (s.next) park(s, s.next, s.nid); }        /* 줄 선 물음은 이제 선 묶음의 것이다 */
  /* 못 받아진 물음을 빈 칸에 세운다. 떠난 문서가 보내던 것은 서버에 닿았는지 모르니 그 표로 먼저 묻는다 — 받았으면 지우고, 모른다는 것만 세운다 */
  function claim(s, kind, inp){
    var W = window.wdKeep, k = keepName(s), name, rid, q;
    if (!W || !(s.root || kind === 'home')) return;
    name = W.names(SENT).filter(function(n){ var e = W.get(n); return e && e.v.k === k && !sending[n.slice(SENT.length)]; })[0];
    if (!name) return;
    rid = name.slice(SENT.length); q = W.get(name).v.q; sending[rid] = 1;
    call('/here/' + rid + '?url=' + encodeURIComponent(A.url())).then(function(r){
      var rd = r.ok && r.body && r.body.getReader(), dec = new TextDecoder(), buf = '';
      if (!rd) throw 0;
      return (function pull(){ return rd.read().then(function(c){      /* 도는 물음이면 흐름이 안 끝난다 — 첫 줄만 읽고 놓는다 */
        buf += dec.decode(c.value || new Uint8Array(), {stream: !c.done});
        if (!c.done && buf.indexOf('\n') < 0) return pull();
        rd.cancel().catch(function(){});
        return JSON.parse(buf.split('\n')[0]);
      }); })();
    }).then(function(x){
      if (x.t === 'thread') { took(rid); if (inp.isConnected && !inp.value) claim(s, kind, inp); return; }
      delete sending[rid];
      if (x.why !== 'gone' || !inp.isConnected || inp.value || S !== s) return;
      inp.value = q; W.own(inp, true);
      /* 고치기 전에는 옮기지 않는다 — 다른 창이 아직 보내는 중이던 것이면 그 창이 지우는 대로 칸도 비운다 */
      var off = W.on(name, function(e){ if (!e && s.lent) { s.lent = null; off(); if (inp.value === q) inp.value = ''; } });
      s.lent = function(){ off(); W.del(name); };
    }).catch(function(){ delete sending[rid]; });
  }
  function focused(){ return panel.getRootNode().activeElement; }
  function draw(){
    var s = S, long = s.quote.length > 16, more = /^(ans|cut)$/.test(s.step) && s.turns.length, b = panel.querySelector('.ask-b'), y = b.scrollTop;
    var act = focused(), had = act && panel.contains(act) ? act.getAttribute('data-a') : null, m = panel.querySelector('.ask-menu');
    panel.querySelector('.ask-h').replaceChildren(icon('dictionary'), h('h2', {'class': 'ask-t' + (long ? ' long' : ''), id: 'askt', title: s.quote || null}, title(s.quote)));
    add(panel.querySelector('.ask-h'), [more && btn('menu', 'ask-ib', icon('more_horiz'), {'aria-haspopup': 'menu', 'aria-expanded': String(!!s.menu), 'aria-label': '더 보기 — 답', title: '더 보기 — 답'}),
      btn('close', 'ask-ib', icon('close'), {'aria-label': '닫기', title: '닫기'})]);
    if (s.step !== 'web' || s.shown !== 'web') { b.replaceChildren(); add(b, body(s)); }
    s.shown = s.step;
    foot(s);
    if (m) m.remove();
    if (s.menu && more) panel.append(menu());
    panel.classList.toggle('full', !!s.full);
    if (!size()) b.scrollTop = y;                /* 바닥을 채우는 높이가 선 뒤에 되돌린다 — 먼저 하면 짧은 글에서 잘린다 */
    /* 다시 지은 자리에 초점이 있었으면 같은 일의 단추로, 없어졌으면 쓰는 칸이나 판으로 */
    if (had && !panel.contains(focused())) (panel.querySelector('.ask-h [data-a="' + had + '"],.ask-b [data-a="' + had + '"]') || (!phone() && panel.querySelector('.ask-f input')) || b).focus({preventScroll: true});
  }
  function paint(s){ if (panel && S === s) draw(); }
  function paintTurn(s){                          /* 글 조각이 올 때 — 그 물음의 토막만 바꾼다 */
    if (!panel || S !== s) return;
    var el = panel.querySelectorAll('.ask-turn')[s.turns.length - 1], b = panel.querySelector('.ask-b'), y = b.scrollTop;
    if (!el) return;
    el = el.querySelector('.ask-ps'); el.replaceChildren(); add(el, parts(lastTurn(s), s.turns.length - 1, s));
    b.scrollTop = y;
  }
  /* 높이 — 물은 순간 이름표와 글줄 자리로 한 번 잡고 답이 다 올 때까지 안 바꾼다. 아래 끝에 붙은 판은 늘어나면 읽던 첫 줄이 위로 밀린다 */
  function fits(s){ return /^(home|web|limit|fail|cap|cut)$/.test(s.step) || !!s.saved || s.ctx; }
  function place(){
    var B = A.box(), max = B.bottom - B.top;
    panel.style.left = B.left + 'px'; panel.style.width = B.right - B.left + 'px'; panel.style.bottom = window.innerHeight - B.bottom + 'px';
    panel.style.maxHeight = Math.max(Math.floor(max * (S.full ? HIGH : LOW)), A.cover ? A.cover() : 0) + 'px';
    return max;
  }
  function size(){
    var s = S, b = panel.querySelector('.ask-b'), max = place(), end = b.querySelector('.ask-turn[data-last]'), rest, need, was = H, h0 = panel.style.height, went = false;
    if (s.full) { panel.style.height = Math.floor(max * HIGH) + 'px'; H = Math.floor(max * HIGH); }
    else {
      if (fits(s) || !s.sized) {
        panel.style.transition = 'none'; panel.style.height = 'auto'; if (end) end.style.minHeight = '';
        rest = panel.offsetHeight - b.offsetHeight; need = end && !fits(s) ? rest + end.offsetHeight + 8 : panel.offsetHeight;
        if (!fits(s)) { need = Math.max(s.h || 0, need); s.sized = true; }
        s.h = H = Math.max(Math.min(need, Math.floor(max * LOW)), A.cover ? A.cover() : 0);
        if (h0 && was) { panel.style.height = h0; void panel.offsetHeight; }
        panel.style.transition = '';
      } else H = s.h;
      panel.style.height = H + 'px';
    }
    if (end) {
      /* 새 물음을 판 위에 세우는 자리다. 못 받았으면 두지 않는다 — 상태 칸이 물음에서 떨어지거나 접힌다 */
      end.style.minHeight = /^(cut|fail|limit|cap)$/.test(s.step) ? '' : Math.max(0, H - (panel.offsetHeight ? restOf(b) : 0) - 8) + 'px';
      if (s.jump) { s.jump = false; went = true; b.scrollTop = end.offsetTop - b.offsetTop; }
    }
    room(view().bottom - (A.box().bottom - H));
    if (chip) drawChip();
    return went;
  }
  function restOf(b){ var f = panel.querySelector('.ask-f'); return b.offsetTop + (f ? f.offsetHeight : 0); }

  /* ── 열고 닫기 ── */
  function focusIn(){
    if (!panel) return;
    if (phone()) return;                         /* 폰은 자판이 저절로 뜨면 읽을 자리를 잃는다 */
    var i = panel.querySelector('#ask-webq,.ask-f input') || panel.querySelector('.ask-b');
    if (i) i.focus({preventScroll: true});
  }
  function build(){
    panel = h('div', {'class': 'ask in' + (phone() ? ' ph' : ''), role: 'dialog', 'aria-labelledby': 'askt', 'data-drag': true},
      h('div', {'class': 'ask-grip', 'data-grip': true}), h('div', {'class': 'ask-h', 'data-grip': true}), h('div', {'class': 'ask-b', tabindex: '-1'}));
    panel.style.animationDuration = (phone() ? K.dur : K.leave) + 'ms';
    wire(panel);
    A.host().append(panel);
    opener = active();
    room(window.innerHeight / 2);                /* 하단 줄이 접히면 껍데기 안 창이 커진다 — 바닥 자리를 먼저 두지 않으면 글 끝에서 브라우저가 굴린 값을 끌어내린다 */
    stand(true);
    if (A.onOpen) A.onOpen();
    if (window.ResizeObserver) { watch = new ResizeObserver(function(){ refit(); }); watch.observe(scr() === document.scrollingElement ? BODY : scr()); }
    /* 본문 조각이 바뀌면(작업 트리 자동 갱신, 대화 새 글) 읽던 말 표시를 다시 찾아 칠한다 */
    seen = new MutationObserver(function(){ if (keep || pin) live(); });
    seen.observe(A.root === document ? BODY : A.root, {childList: true, subtree: true});
  }
  /* 판이 선 동안 폰의 하단 줄이 비킨다 — 제 문서의 것은 이 표지로(`web/herask.css`), 단계 껍데기의 것은 껍데기가 맨 칸의 이 표지를 다시 읽어 접는다 */
  function stand(on){
    document.documentElement.classList.toggle('here-on', on);
    try { if (window.parent !== window) window.parent.wdStage.here(); } catch (e) {}      /* 껍데기가 아니거나 못 읽는 창 */
  }
  function show(s){
    var nw = !panel, inp;
    if (nw) { build(); H = 0; refit.k = key(); }
    if (S && S !== s) {                          /* 쓰던 글은 그 물음의 것이다 — 다른 물음을 보이면 함께 비킨다 */
      S.menu = false; inp = panel.querySelector('.ask-f input');
      if (inp) { S.draft = inp.value; S.put = true; inp.value = ''; }
      s.put = true;
    }
    S = s; draw();
  }
  function open(q, range, at){
    if (!A) return;
    if (range && (!range.startContainer.isConnected || range.collapsed)) range = find(at);      /* 고른 뒤 그 줄이 갈렸다 */
    var run, s, gap = panel ? backTo() : 0;
    shut = performance.now() + 400;
    if (lifted && floorOf(range) !== lifted.el) lift(null, 0);
    if (panel && Math.abs(gap - scr().scrollTop) < 1 || !panel) { keep = range || null; rebase(); }
    else { keep = range || null; var r = rects(keep)[0]; top0 = r ? r.top + upNow() : null; }        /* 올려 둔 채 다른 말을 물음 — 처음 자리를 지킨다 */
    pin = keep ? pinOf(keep) : at || null;
    paintMark(keep);
    s = fresh(q);
    if (range) s.near = A.nearText(range);
    var sl = selection(); if (sl) sl.removeAllRanges();        /* 기기 메뉴를 걷는다. 자리는 ::highlight 가 지킨다 */
    sel = held = null; dropChip();
    run = q && runs.filter(function(r){ return r.quote === q && !r.from; })[0];
    if (run) { show(run); if (run.step === 'cap') { if (lastTurn(run).kind === 'web') webBox(run); else retry(run); } }      /* 하루 몫은 날이 바뀌면 풀린다. 웹 찾기는 나갈 말을 다시 확인받는다 */
    else if (q) { show(s); ask(s, ''); }
    else { show(s); listing(s); }
    if (A.onAsk) A.onAsk(keep);
    reveal(); focusIn();
    if (phone() && !hist) { hist = true; scrollMode = history.scrollRestoration; history.scrollRestoration = 'manual'; history.pushState({ask: 1}, '');
      history.scrollRestoration = scrollMode; }      /* 우리 칸은 원래대로 — 판을 둔 채 링크로 떠났다가 돌아오면 브라우저가 읽던 자리로 되돌린다 */
  }
  function listing(s){
    call('/here/list?url=' + encodeURIComponent(A.url())).then(function(r){ if (!r.ok) throw 0; return r.json(); }).then(function(l){
      var seen = {};                              /* 다시 물은 말은 새것만 — 옛 답은 고르기로도 안 열린다 */
      l.mine = l.mine.filter(function(r){ var k = r.quote + '\n' + r.q; if (seen[k]) return false; return (seen[k] = true); });
      s.list = l; paint(s);
    },
      function(){ s.lost = true; paint(s); });
  }
  function close(how){
    if (!panel) return;
    var p = panel, y = scr().scrollTop, to = backTo(), r = live(), who = opener, inp = p.querySelector('.ask-f input');
    gliding = false;                             /* 올라가던 중이면 거기서 멈춘다 — 안 그러면 닫은 뒤에도 마저 올라간다 */
    if (S && inp) { S.draft = inp.value; S.put = true; }
    if (S) S.menu = false;
    if (watch) { watch.disconnect(); watch = null; }
    if (seen) { seen.disconnect(); seen = null; }
    panel = null; S = null; opener = null; shut = performance.now() + 400;
    p.classList.remove('in'); p.style.pointerEvents = 'none'; p.inert = true;
    if (!still()) { p.style.transition = 'transform ' + K.leave + 'ms var(--ease-std)'; p.style.transform = 'translateY(100%)'; }
    setTimeout(function(){ p.remove(); }, still() ? 0 : K.leave + 10);
    stand(false);
    if (A.onClose) A.onClose();
    if (lifted) lift(null, 0, true);
    if (!phone()) {
      if (r && how !== 'move') { var s = selection(); s.removeAllRanges(); s.addRange(r); }        /* 고른 글도 돌려준다 */
      paintMark(null);
      if (layer()) layer().giveBack(p, who, null);
      else if (who && who.isConnected) who.focus({preventScroll: true});
    } else markT = setTimeout(function(){ paintMark(null); }, K.askMark);
    if (Math.abs(to - y) >= 1) glide(to);
    setTimeout(function(){ if (!panel) { room(null); if (A.onRest) A.onRest(); } }, Math.abs(to - y) >= 1 && !still() ? K.dur + 30 : 0);
    up = 0; H = 0;
    if (hist && how !== 'pop' && how !== 'move') { hist = false; back = true; history.back(); setTimeout(restore, 400); }
  }
  var back = false, then = null;
  function restore(){
    var f = then;
    if (!back) return;
    back = false; then = null;
    try { history.scrollRestoration = scrollMode || 'auto'; } catch (e) {}
    if (f) f();
  }
  window.addEventListener('popstate', function(){
    if (back) { restore(); return; }
    if (hopping || (history.state && history.state.ask)) return;      /* 절로 가는 이동도 이 사건을 낸다 */
    if (hist) { hist = false; back = true; close('pop'); restore(); }
  });
  /* 판을 연 채 같은 문서의 절로 간다 — 기록을 더 쌓지 않고 우리 칸의 주소만 바꾼다. 쌓으면 「뒤로」가 판이 아니라 절을 거스른다 */
  var hopping = false;
  window.addEventListener('click', function(e){
    var a = hist && !e.defaultPrevented && !e.button && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey && e.target.closest && e.target.closest('a[href*="#"]');
    if (!a || (a.target && a.target !== '_self') || !a.hash || a.href.split('#')[0] !== location.href.split('#')[0]) return;
    e.preventDefault();
    hopping = true;
    location.replace(a.hash);
    history.replaceState({ask: 1}, '');
    setTimeout(function(){ hopping = false; }, 0);
  });
  /* 우리 칸에 앉은 채 새로 실렸다(다시 읽기, 떠났다가 뒤로) — 판은 없으니 빈 칸을 걷는다. 두면 「뒤로」 한 번이 아무 일 없이 쓰인다 */
  window.addEventListener('load', function(){
    setTimeout(function(){ if (!panel && !hist && history.state && history.state.ask) { back = true; history.back(); setTimeout(restore, 400); } }, 0);
  });
  function key(){ var B = A.box(); return [B.left, B.right, B.top, B.bottom, getComputedStyle(document.documentElement).getPropertyValue('--uz')].join(); }
  function refit(){                               /* 창 크기나 글자 배율이 바뀌었다 */
    if (!panel || !S) return;
    var k = key();
    if (refit.k === k) return;
    refit.k = k;
    panel.classList.toggle('ph', phone());
    S.sized = false; S.h = 0; size(); reveal();
  }
  window.addEventListener('resize', function(){ if (panel) refit(); else if (chip) drawChip(); });
  if (window.visualViewport) window.visualViewport.addEventListener('resize', function(){ if (panel) refit(); });
  MQ.addEventListener('change', function(){ if (panel) close(); });

  /* ── 옮기기 — 채워 열기만 하고 보내지 않는다(판단 30) ── */
  function written(s){
    var out = [];
    if (s.quote) out.push('고른 말: ' + s.quote);
    out.push('읽던 글: ' + (s.from || (A.where ? A.where() : A.url())));
    return out.join('\n') + '\n\n' + s.turns.map(function(t){
      if (t.kind === 'web') return '웹에서 찾은 말: ' + t.q + (t.w && !t.none ? '\n웹에서: ' + t.w + (t.src.length ? ' (' + t.src.join(', ') + ')' : '') : '');
      return '물음: ' + t.q + (t.m ? '\n뜻: ' + t.m : '') + (t.h ? '\n' + hereName(s) + ': ' + t.h : '') + (t.x ? '\n답: ' + t.x : '');
    }).join('\n\n');
  }
  function say(text){
    clearTimeout(sayT);
    var el = panel && panel.querySelector('.ask-say'); if (el) el.remove();
    if (!panel) return;
    panel.append(el = h('div', {'class': 'ask-say', role: 'status'}, text));
    sayT = setTimeout(function(){ el.remove(); }, 1500);
  }
  function copy(text){
    function old(){
      var a = h('textarea', {'class': 'ask-copy', 'aria-hidden': 'true'}); a.value = text; A.host().append(a); a.select();
      var ok = false; try { ok = document.execCommand('copy'); } catch (e) {} a.remove(); say(ok ? '답을 복사했다.' : '복사하지 못했다.');
    }
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(function(){ say('답을 복사했다.'); }, old); else old();
  }
  /* 판이 쌓은 이력 칸을 남기지 않고 떠난다. 걷기(`history.back()`)와 이동을 함께 내면 걷기가 이동을 덮는다(`web/searchwin.js` 의 toTalk 과 같은 까닭) —
     맨 위 창은 그 칸을 갈 곳으로 갈아 끼우고, 껍데기 안에서는 다 걷은 뒤에 간다 */
  function leave(path){
    var to = BASE + path, had = hist;
    hist = false;
    var framed = window.parent !== window, go2 = function(){ var a = h('a', {href: to}); BODY.append(a); a.click(); a.remove(); };
    if (!had) go2();
    else if (!framed) location.replace(to);
    else { back = true; then = go2; history.back(); setTimeout(restore, 400); }      /* 단계 껍데기는 갈아 끼우는 이동을 이 칸 안에서 받는다 — 문서를 잃는다 */
  }
  function move(s, kind){
    var text = written(s), W = window.wdSecWin;
    if (kind === 'talk') {
      try { sessionStorage.setItem('wd.talk.prefill', JSON.stringify({t: Date.now(), q: text + '\n\n', r: s.repo || ''})); } catch (e) { say('옮기지 못했다.'); return; }
      close('move'); leave('/talk#new'); return;
    }
    if (W && W.newIssue) {                       /* 폰은 우리 이력 칸이 걷힌 뒤에 연다 — 새 창이 제 칸을 쌓는다 */
      var go2 = function(){ W.newIssue({how: 'ask', text: text}); };
      if (hist) { then = go2; close(); } else { close(); go2(); }
      return;
    }
    window.wdNewDraft.add(text);
    close('move'); leave(/*app*/'/issues#new');
  }

  /* ── 누름 ── */
  function act(a, el){
    var s = S, t = lastTurn(s);
    if (a !== 'menu') s.menu = false;
    if (a === 'close') close();
    else if (a === 'menu') { s.menu = !s.menu; draw(); if (s.menu) panel.querySelector('.ask-menu button').focus({preventScroll: true}); }
    else if (a === 'ctx') { s.ctx = !s.ctx; draw(); panel.querySelector('.ask-b').scrollTop = 0; focusIn(); }
    else if (a === 'stop') { s.halt = el.disabled = true; halt(s); }
    else if (a === 'again') { retry(s); focusIn(); }
    else if (a === 'renew') { renew(s); focusIn(); }
    else if (a === 'web') webBox(s);
    else if (a === 'webno') { s.step = s.back || 'ans'; draw(); focusIn(); }
    else if (a === 'past') { keep = pin = null; paintMark(null); if (A.onAsk) A.onAsk(null); s = fresh(''); show(s); listing(s); focusIn(); }
    else if (a === 'last') open(last.text, last.range, last.pin);
    else if (a === 'other') { s.wide = !s.wide; draw(); }
    else if (a === 'row') {
      var id = +el.dataset.root, r = runs.filter(function(x){ return x.root === id; })[0];
      if (r) { show(r); focusIn(); return; }
      var was = (s.list.mine.concat(s.list.other)).filter(function(x){ return x.root === id; })[0] || {};
      r = fresh(was.quote); r.step = 'wait'; r.id = id; r.turns = [blank('ask', was.q || '')];
      stream(r, addr(r), null, 0); waitRow(r, s);
    }
    else if (a === 'copy') { draw(); focusIn(); copy(written(s)); }
    else if (a === 'talk' || a === 'issue') { draw(); move(s, a); }
  }
  /* 지난 물음은 답이 이미 있어 바로 온다 — 그사이 빈 판을 보이지 않게 목록을 둔 채 기다린다 */
  function waitRow(r, was){ (function f(){ if (S !== was || !panel) return; if (r.root || r.step === 'fail') { show(r); focusIn(); } else setTimeout(f, 16); })(); }
  function submit(f){
    var s = S, inp = f.querySelector('input'), v = inp.value.trim();
    if (!v) return;
    if (f.dataset.a === 'webgo') { s.step = 'ans'; if (lastTurn(s) && lastTurn(s).kind === 'web' && !lastTurn(s).w) s.turns.pop(); ask(s, '', {web: v.slice(0, 80)}); focusIn(); return; }
    var rid = park(s, v, ticket());
    inp.value = ''; s.draft = ''; hold(s, inp);
    if (phone()) inp.blur();
    if (busy(s)) { if (s.next) took(s.nid); s.next = v; s.nid = rid; draw(); panel.querySelector('.ask-b').scrollTop = 1e6; return; }        /* 하나만 선다. 또 치면 갈아 낀다 */
    if (s.step === 'home') {
      if (v.length <= LONG && !/[?？]|[까나]$/.test(v)) { s.quote = v; s.typed = true; v = ''; }
      ask(s, v, {rid: rid}); return;
    }
    if (s.refused) s.turns.pop();      /* 받지 않은 물음을 고쳐 보낸다 — 그 자리에 새 것이 선다 */
    ask(s, v, {rid: rid});
  }
  function wire(p){
    p.addEventListener('click', function(e){
      var b = deep(e).closest('button[data-a]');
      if (b && p.contains(b)) { act(b.dataset.a, b); return; }
      if (S && S.menu) { S.menu = false; draw(); }
    });
    p.addEventListener('submit', function(e){ e.preventDefault(); submit(deep(e)); });
    p.addEventListener('input', function(e){ var x = deep(e); if (S && x.closest && x.closest('.ask-f')) hold(S, x); });
    p.addEventListener('animationend', function(e){ if (e.target === p) p.classList.remove('in'); });
    /* 손잡이와 머리 — 아래로 밀면 닫고 위로 밀면 키운다 */
    var d = null;
    p.addEventListener('pointerdown', function(e){
      var t = deep(e);
      if (!phone() || !e.isPrimary || !t.closest('[data-grip]') || t.closest('button')) return;
      d = {id: e.pointerId, y: e.clientY, s: [[performance.now(), e.clientY]], on: false, over: false};
      try { p.setPointerCapture(e.pointerId); } catch (x) {}
    });
    p.addEventListener('pointermove', function(e){
      if (!d || e.pointerId !== d.id) return;
      var dy = e.clientY - d.y, over = dy > H * K.close;
      if (!d.on && Math.abs(dy) < K.slop) return;
      d.on = true; p.classList.add('drag'); p.style.transform = 'translateY(' + Math.max(dy, S && S.full ? 0 : -K.full) + 'px)'; d.s.push([performance.now(), e.clientY]);
      if (over !== d.over) { d.over = over; p.classList.toggle('crossed', over); buzz(over ? K.buzz : K.buzzBack); }
    });
    function end(e){
      if (!d || e.pointerId !== d.id) return;
      var q = d, dy = e.clientY - q.y, now = performance.now(), s = q.s.filter(function(x){ return now - x[0] <= 100; }), v = 0;
      d = null; p.classList.remove('drag', 'crossed');
      if (!q.on) return;
      if (s.length > 1) v = (s[s.length - 1][1] - s[0][1]) / Math.max(1, s[s.length - 1][0] - s[0][0]);
      if (e.type === 'pointerup' && (dy > H * K.close || (v > K.askFling && dy > K.full))) { close(); return; }
      p.style.transform = '';
      if (e.type === 'pointerup' && dy < -K.full && S && !S.full) { S.full = true; draw(); }
    }
    p.addEventListener('pointerup', end);
    p.addEventListener('pointercancel', end);
  }

  /* ── Esc 는 한 번에 한 층(판단 9절), 판 안의 ↑↓ ── 위에 뜬 다른 창·마킹이 있으면 비킨다 */
  function above(){
    var a = document.activeElement, d = a && a.closest && a.closest('[role="dialog"],dialog,.secwin');
    return document.documentElement.matches('.marking,.sw-open,.ss-open') || !!(d && d !== panel) || !!(A.above && A.above(panel));
  }
  /* `q`(키 표) — 단축키를 끄면 키 층이 없다. `g` 대기와 글자 표지가 뜬 동안의 글자는 화면 이동 몫이다 */
  function letter(e, t){
    var kb = layer(), c = BODY.classList;
    if (set.hereKey) return alone(e, t);
    if (!window._keyActs || !kb || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || !(kb.ch(e) === 'q' || (kb.ch(e) === 'r' && panel && A.reply))) return false;
    return !(c.contains('hk-g') || c.contains('hinting') || kb.isEdit(t) || above() || kb.layered(panel));
  }
  /* 키 층(`keys.js`)이 없는 별도 창 — 단축키 켬일 때만 스크립트에 `data-here-key` 가 붙어 온다. 글자를 읽는 법은 `web/mark.js` 의 `m`(같은 창)과 같다 */
  function alone(e, t){
    var k = e.key || '', c = k.length === 1 && k.charCodeAt(0) >= 32 && k.charCodeAt(0) < 127 ? k.toLowerCase() : e.code === 'KeyQ' ? 'q' : '';
    return c === set.hereKey && !e.defaultPrevented && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey
      && !(t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || ''))) && !above();
  }
  window.addEventListener('keydown', function(e){
    if (!A || e.isComposing || e.keyCode === 229) return;
    var t = deep(e), mine = !!(panel && panel.contains(t)), list, i;
    if (e.key === 'Escape') {
      if ((!panel && !chip) || above()) return;
      if (layer() ? !layer().takeEsc(e) : e.defaultPrevented || (e.preventDefault(), false)) return;
      e.stopPropagation();
      if (!panel) { sel = null; drawChip(); shut = performance.now() + 100; return; }
      if (S.menu) { S.menu = false; draw(); focusIn(); }
      else if (S.step === 'web') act('webno');
      else if (mine && t.closest('.ask-f') && t.value) panel.querySelector('.ask-b').focus({preventScroll: true});
      else close();
      return;
    }
    if (letter(e, t)) { e.preventDefault(); e.stopPropagation(); if (!e.repeat) { if (S && S.menu) { S.menu = false; draw(); } go(); } return; }
    if (!mine || !/^Arrow(Down|Up)$/.test(e.key) || e.ctrlKey || e.metaKey || e.altKey) return;
    if (S.menu) {
      list = Array.prototype.slice.call(panel.querySelectorAll('.ask-menu button')); i = list.indexOf(t);
      list[(i + (e.key === 'ArrowDown' ? 1 : list.length - 1) + (i < 0 && e.key === 'ArrowUp' ? 1 : 0)) % list.length].focus();
    } else if (t.closest('.ask-f')) panel.querySelector('.ask-b').scrollTop += e.key === 'ArrowDown' ? 40 : -40;
    else return;
    e.preventDefault(); e.stopPropagation();
  }, true);

  /* ── 문서를 읽는 화면(파일·문서) — 문서 뿌리가 굴러가고 판은 본문 칸 아래 끝에 선다 ── */
  function edge(el){ return el && el.getClientRects().length ? el : null; }
  var DOC = {
    root: document,
    skip: '.ln',                                   /* 코드 보기의 줄 번호. 대화 면의 `.ln` 은 말풍선 줄이다 */
    host: function(){ return BODY; },
    scroller: function(){ return null; },
    /* 본문 여백까지가 읽는 칸이다 — 왼쪽 레일과 오른쪽 조수 창은 본문 안쪽 여백으로 자리를 비운다 */
    box: function(){
      var b = BODY.getBoundingClientRect(), c = getComputedStyle(BODY), v = window.visualViewport, w = document.documentElement.clientWidth;
      return {left: Math.max(0, b.left + parseFloat(c.paddingLeft) - 28), right: Math.min(w, b.right - parseFloat(c.paddingRight) + 28),
              top: 0, bottom: v && v.scale === 1 ? Math.round(v.offsetTop + v.height) : window.innerHeight};
    },
    url: function(){ return location.pathname + location.search; },
    where: function(){ var h1 = document.querySelector('.filehead .crumbs'); return set.hereWhere || (h1 ? h1.textContent.trim() : document.title); },
    nearText: nearText,
    pinRow: function(r){
      var f = faceOf(r), i = Array.prototype.indexOf.call(document.querySelectorAll('[data-ask]'), f);
      return function(){ return document.querySelectorAll('[data-ask]')[i]; };
    },
    avoid: function(){ return edge(document.querySelector('body>.fab')); },
    read: {name: '파일 전체', here: '이 글'}
  };
  /* ── 이슈 대화 면(`talkview.render_page`) — 흐름 상자가 굴러가고, 바닥 칸(결정 카드·작성 줄)은 판이 덮는다. 읽는 동안에도 새 줄이 오고
     줄이 갈리거나 빠지니 자리는 줄 열쇠(`data-k`)로 쥐고, 조각이 바뀔 때 그 줄을 제 높이에 두는 일은 조각을 그리는 `web/sessionchat.js`
     (`scApi.reading`)가 한다 — 바뀌기 앞의 높이를 거기서만 안다 */
  function talkFace(){
    var root = document.getElementById('sessionchat'), q = function(s){ return root.querySelector(s); };
    var flow = q('.sc-body'), dock = q('.sc-dockwrap'), form = q('.sc-form'), slot = q('.sc-decslot'), held = [];
    function at(r){ var n = r.startContainer; return n.nodeType === 1 ? n : n.parentElement; }
    function low(){ return Math.min(root.getBoundingClientRect().bottom, window.innerHeight); }
    function lock(el){ if (el && !el.inert) { el.inert = true; held.push(el); } }
    return {
      scroller: function(){ return flow; },
      box: function(){
        var a = flow.getBoundingClientRect(), b = dock.getClientRects().length ? dock.getBoundingClientRect() : a;      /* 집중 보기에는 바닥 칸이 없다 */
        return {left: Math.min(a.left, b.left), right: Math.max(a.right, b.right), top: Math.max(0, a.top), bottom: Math.round(low())};
      },
      where: function(){ return root.dataset.place ? q('.tk-title').textContent.trim() : '#' + root.dataset.iid + ' 대화'; },
      pinRow: function(r){
        var c = r.commonAncestorContainer, x = (c.nodeType === 1 ? c : c.parentElement).closest('[data-k],article[data-did]'), k = x && x.getAttribute('data-k'), d = x && x.getAttribute('data-did');
        var face = at(r).closest('[data-ask]');
        if (!x || !face || !face.contains(x)) return function(){ return face === slot ? slot : q('.sc-body .sc-log') || flow; };      /* 여러 줄에 걸쳤다 */
        return function(){
          return Array.prototype.filter.call(face.querySelectorAll(k ? '[data-k]' : 'article[data-did]'), function(n){ return n.getAttribute(k ? 'data-k' : 'data-did') === (k || d); })[0];
        };
      },
      skip: 'time,.who,.lad',
      read: {name: '이슈 글과 앞뒤 대화', here: '이 대화'},
      floor: function(r){ return slot && slot.contains(at(r)) ? dock : null; },
      cover: function(){ return form && form.getClientRects().length ? Math.ceil(low() - form.getBoundingClientRect().top + (lifted ? -lifted.px : 0)) : 0; },
      above: function(p){ return !!(window._kb0 && window._kb0.layered(p)) && !(p && p.contains(document.activeElement)); },
      back: function(b){ return b.closest('[role=menu]') ? edge(q('.tk-dmore')) || edge(q('.tk-hmore')) : null; },
      reply: true,
      onOpen: function(){
        root.scApi.reading({moved: nudge, key: function(){ var x = keep && at(keep).closest('[data-k]'); return x && flow.contains(x) ? x.getAttribute('data-k') : ''; }});
      },
      /* 덮인 바닥 칸은 통째로 잠근다. 결정 카드에서 골랐으면 카드의 보기는 두고 글 칸 줄만 잠근다 — 칠 수 있는 칸은 판의 것 하나다 */
      onAsk: function(r){
        var card = !!(r && slot && slot.contains(at(r)));
        held.forEach(function(el){ el.inert = false; });
        held = [];
        Array.prototype.forEach.call(dock.children, function(el){ if (el !== slot || !card) lock(el); });
        lock(q('.tk-fbar'));
        if (card) Array.prototype.forEach.call(slot.querySelectorAll('.dc-ans,.dc-rans'), lock);
      },
      onClose: function(){ held.forEach(function(el){ el.inert = false; }); held = []; },
      onRest: function(){ root.scApi.reading(null); }
    };
  }
  /* ── 결과 리포트 열람 창(`ui.ask_float`) — 셸이 없고 본문은 모델이 쓴 HTML 이다. 글은 문서에, 단추와 판은 섀도 뿌리에 있어 꾸밈이 서로 안 샌다.
     본문이 읽히기 전에 도는 스크립트라 쓸 요소를 지금 쥔다 — 본문은 이름만으로 `document.body` 같은 것을 가릴 수 있다 */
  function reportFace(){
    var html = document.documentElement, el = document.getElementById('wd-here-host'), icons = window.wdHereIcons, css = window.wdHereCss;
    var mark = document.querySelector('.topmark.markfloat'), tok = mark ? mark.dataset.token : '', bar = document.querySelector('[data-issue-bar]');
    var dark = window.matchMedia('(prefers-color-scheme:dark)'), wrap = h('div', {'class': 'hr'}), side = h('div', {'class': 'hr-side'}), NS = 'http://www.w3.org/2000/svg';
    function look(){ wrap.setAttribute('data-scheme', html.getAttribute('data-scheme') || (dark.matches ? 'dark' : 'light')); wrap.classList.toggle('ph', phone()); }
    function svg(name){
      var s = document.createElementNS(NS, 'svg'), p = document.createElementNS(NS, 'path');
      s.setAttribute('class', 'msr'); s.setAttribute('viewBox', '0 -960 960 960'); s.setAttribute('aria-hidden', 'true'); s.setAttribute('focusable', 'false');
      p.setAttribute('d', icons[name] || ''); s.append(p); return s;
    }
    /* 연 라이트박스(popover)와 막는 대화창은 판보다 위다 — 그 안의 글은 단추가 가려지니 안 묻고, Esc 와 `q` 도 비킨다 */
    function over(q){ try { return document.querySelector(q); } catch (e) { return null; } }
    function boxed(){ return over(':popover-open') || over('dialog:modal'); }
    var name = '여기서 묻기' + (set.hereKey ? ' (' + set.hereKey + ')' : '');
    delete window.wdHereIcons; delete window.wdHereCss;
    document.head.append(el.firstChild); html.append(el); me.remove();
    side.append(h('button', {type: 'button', 'data-pact': 'ask', 'aria-label': '여기서 묻기', 'aria-haspopup': 'dialog', title: name}, svg('dictionary')));
    wrap.append(side);
    el.attachShadow({mode: 'open'}).append(h('style', {}, css), wrap);
    look();
    dark.addEventListener('change', look); MQ.addEventListener('change', look);
    /* 판에 치는 글자가 마킹의 `m` 으로 읽히지 않게 — 섀도 밖에서는 누른 곳이 글 칸인지 안 보인다 */
    wrap.addEventListener('keydown', function(e){ if (e.key !== 'Escape' && /^(INPUT|TEXTAREA)$/.test(deep(e).tagName)) e.stopPropagation(); });
    return {
      host: function(){ return wrap; },
      face: function(e){ return BODY.contains(e) && !boxed() ? BODY : null; },
      box: function(){ var b = DOC.box(), r = bar && bar.getBoundingClientRect(); return {left: 0, right: html.clientWidth, top: r && r.top <= 0 ? Math.max(0, r.bottom) : 0, bottom: b.bottom}; },
      pinRow: function(){ return function(){ return BODY; }; },
      skip: '[data-issue-bar],[data-report-nav],.markui,.topmark',
      avoid: function(){ return edge(side); },
      icon: svg,
      token: function(){ return tok; },
      above: function(){ return !!boxed(); },
      read: {name: '리포트 전체', here: '이 리포트'},
      onOpen: function(){ wrap.classList.add('on'); },
      onClose: function(){ wrap.classList.remove('on'); }
    };
  }
  function register(face, ad){
    adapters[face] = Object.assign({}, DOC, ad);
    if (!A || face === set.hereFace) A = adapters[face];
  }
  register('file', {});
  register('docs', {read: {name: '문서 전체', here: '이 글'}});
  if (set.hereFace === 'talk') register('talk', talkFace());
  if (set.hereFace === 'report') register('report', reportFace());
  if (!adapters[set.hereFace]) A = null;          /* 이 화면의 어댑터는 뒤따라 걸린다 */

  document.addEventListener('click', function(e){
    var t = deep(e), b = t.closest && t.closest('[data-pact="ask"]');
    if (!b || !A || b.getRootNode() !== A.host().getRootNode()) return;      /* 리포트 본문에 적힌 같은 표지는 입구가 아니다 */
    e.preventDefault(); held = null;
    if (panel) { focusIn(); return; }
    var to = A.back && A.back(b);
    open('', null);
    if (to) opener = to;
  });
  window.wdHere = {open: function(q, r){ open(q || '', r || null); }, home: function(){ open('', null); }, go: go, close: function(){ close(); },
                   isOpen: function(){ return !!panel; }, chip: function(){ return !!chip; }, register: register, wait: WAIT};
})();
