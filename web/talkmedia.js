(function(){
  /* 대화 면 그림 덮개·제자리 재생(이슈 #2245 판 3, 판단 15·16·20, 설계 6.9) — `talkview` 페이지가 `TALKZOOM_JS` 뒤에 인라인으로
     싣는다. 흐름 그림 칸(`a.tm-shot[data-shot]`, `sessionchat.shots_html`)을 누르면 같은 화면 덮개로 크게 본다: 좌우 넘기기·
     두 손가락과 두 번 톡 키우기(1~4배)·아래로 끌어 닫기·뒤로 가기와 Esc 닫기, 단추 대안 [이전]·[다음]·[닫기]. 영상·음성의
     [재생](`.tm-play`)은 그 자리에서 튼다. 마우스(이슈 #2331)는 휠(커서 자리 기준)·두 번 클릭·끌기와 머리 줄 [−]·[배율]·[+] 단추,
     자판 +·−·0 으로 같은 1~4배를 쓴다. 세로로 긴 캡처는 폭 맞춤으로 열고 세로로 굴린다(이슈 #2403 판 3 — `fitWidth`, 아래로 끌어 닫기는
     굴리기에 양보). JS 가 없으면 그림 칸은 원본을 새 탭으로 여는 링크 그대로다.
     덮개는 `document.body` 의 `<dialog>` 하나다 — 흐름 뿌리(id `sessionchat`) 밖이라 뿌리의 두 손가락(`talkzoom.js`)이 덮개
     위 집기를 흐름 글자 크기로 받지 않고(갈림길 1), 1초 갱신이 흐름 조각을 갈아 끼워도 덮개는 열린 채 연 때 모은 주소 목록을
     쥔다(Review Focus 3 — 보던 그림으로 튀지 않는다). 갱신으로 새 그림 칸이 서면 처음 보는 주소만 목록 뒤에 붙이고 「n / m」의 m 만
     바꾼다(decisions.md 16절 #27). 흐름에서 빠진 그림도 목록에서 빼지 않는다. 누름·자판·미디어 듣개는 문서에 한 벌(조각이 갈아 끼워져도 산다 — 덮개가 떠 있는
     동안의 글쇠만 창 잡기 단계), 손가락 듣개는 덮개 무대에 단다
     (문서에 `passive:false` 로 달면 그 페이지의 모든 터치 이동이 비수동이 된다). 주소는 짓지 않는다 — 서버가 박은 값만 읽는다. */
  if (window.talkMedia) return;
  var win = window;
  /* 손맛 값(decisions.md 10절 — 같은 이름은 그 값이 이긴다): 넘기기 덮개 폭 50%, 닫기 덮개 높이 25%, 튕김 120px/s·60px,
     방향 판정 8px, 두 번 톡 300ms·2배, 최대 4배, 전환 300ms M3 standard. 가로 판정 비 1.5 는 계획 Global Constraints */
  var SWIPE = 0.5, CLOSE = 0.25, FLING_V = 120, FLING_MIN = 60, SLOP = 8, RATIO = 1.5,
      DBL_MS = 300, DBL_ZOOM = 2, MAX_ZOOM = 4, STEP = 1.5, WHEEL_K = 0.002, EASE = 'transform 300ms cubic-bezier(0.2,0,0,1)';
  /* 긴 캡처 폭 맞춤(이슈 #2403 판 3, 2회차 판단 26): 맞춰 넣은 폭이 무대 폭의 TALL_K 밑이면 폭 맞춤(최대 TALL_MAX px)으로 열고
     세로로 굴린다. 굴리기 튕김은 떼는 속도 × GLIDE_S 초만큼 더 간다. 아래 줄 쪽지는 폰(넓은 창·정밀 포인터 아님)에서만 선다(CSS) */
  var TALL_K = 0.5, TALL_MAX = 720, GLIDE_S = 0.3, KEY_PAN = 0.8, LINE_PX = 48;
  var HINT = '두 번 눌러 키우기 · 두 손가락으로 키우기';
  var I_CLOSE = '<span class="msr" aria-hidden="true">close</span>',
      I_PREV = '<span class="msr" aria-hidden="true">chevron_left</span>',
      I_NEXT = '<span class="msr" aria-hidden="true">chevron_right</span>',
      I_OUT = '<span class="msr" aria-hidden="true">remove</span>',
      I_IN = '<span class="msr" aria-hidden="true">add</span>',
      I_PLAY = '<span class="msr" aria-hidden="true">play_arrow</span>',
      I_PAUSE = '<span class="msr" aria-hidden="true">pause</span>';

  var ov = null, ct, nm, img, stage, prev, next, zout, zin, zpct, drag = null;
  var list = [], idx = 0, open = false, opener = null, skipPop = 0, scope0 = null, watch = null;
  var S = {s: 1, x: 0, y: 0}, g = null, lastTap = 0, B = null;

  /* 폭 맞춤 판정(순수 함수) — 그림 원래 크기 nw×nh, 무대 W×H. 맞춰 넣기(줄이기만 — 무대보다 작은 그림은 원래 크기)로 줄어든 폭이
     무대 폭의 절반 밑이면 {w, h}(폭 맞춤 기본 크기 — 폭은 무대 폭·720px·원래 폭 중 작은 값, 높이는 비율대로), 아니면 null.
     줄지 않는 작은 그림은 원래 크기로 다 보이니 폭 맞춤이 아니다. 원래 폭보다 키우지 않는다(뭉개질 뿐 — 더 보려면 키우기) */
  function fitWidth(nw, nh, W, H){
    if (!(nw > 0 && nh > 0 && W > 0 && H > 0)) return null;
    var k = Math.min(1, W / nw, H / nh);
    if (k >= 1 || nw * k >= W * TALL_K) return null;
    var w = Math.min(W, TALL_MAX, nw);
    return {w: w, h: w * nh / nw};
  }

  function calm(){
    try { return !!win.matchMedia('(prefers-reduced-motion: reduce)').matches; } catch (x) { return false; }
  }
  function el(tag, cls, parent){
    var e = document.createElement(tag);
    if (cls) e.setAttribute('class', cls);
    if (parent) parent.appendChild(e);
    return e;
  }
  function button(cls, label, html, parent){
    var b = el('button', cls, parent);
    b.setAttribute('type', 'button');
    b.setAttribute('aria-label', label);
    b.innerHTML = html;
    return b;
  }
  /* 덮개 — 처음 열 때 한 번 짓고 다시 쓴다 */
  function build(){
    ov = el('dialog', 'tm-ov', document.body);
    ov.setAttribute('aria-label', '그림 크게 보기');
    var bar = el('div', 'tm-ov-bar', ov);
    ct = el('span', 'tm-ov-ct', bar);
    ct.setAttribute('aria-live', 'polite');
    nm = el('span', 'tm-ov-nm', bar);
    /* 배율 단추 — 마우스 자리(넓은 창·정밀 포인터)에서만 보인다(CSS). 가운데 [배율 글]은 누르면 1배 */
    var zb = el('span', 'tm-ov-zoom', bar);
    zout = button('tm-ov-zout', '작게', I_OUT, zb);
    zpct = button('tm-ov-zpct', '원래 크기', '100%', zb);
    zin = button('tm-ov-zin', '크게', I_IN, zb);
    zout.addEventListener('click', function(){ zoomTo(S.s / STEP, null, true); });
    zin.addEventListener('click', function(){ zoomTo(S.s * STEP, null, true); });
    zpct.addEventListener('click', function(){ zoomTo(1, null, true); });
    button('tm-ov-x', '닫기', I_CLOSE, bar).addEventListener('click', function(){ hide(false); });
    stage = el('div', 'tm-ov-stage', ov);
    img = el('img', '', stage);
    img.setAttribute('draggable', 'false');
    var foot = el('div', 'tm-ov-foot', ov);
    prev = button('tm-ov-prev', '이전 그림', I_PREV + '이전', foot);
    el('span', 'tm-ov-hint', foot).textContent = HINT;
    next = button('tm-ov-next', '다음 그림', '다음' + I_NEXT, foot);
    prev.addEventListener('click', function(){ step(-1); });
    next.addEventListener('click', function(){ step(1); });
    /* 모달 `<dialog>` 의 Esc 기본 동작 — 닫기 길 하나로(이력도 거기서 되돌린다) */
    ov.addEventListener('cancel', function(e){ e.preventDefault(); hide(false); });
    var nopass = {passive: false};
    stage.addEventListener('touchstart', down, nopass);
    stage.addEventListener('touchmove', move, nopass);
    stage.addEventListener('touchend', up, nopass);
    stage.addEventListener('touchcancel', up, nopass);
    stage.addEventListener('wheel', wheel, nopass);
    stage.addEventListener('dblclick', dbl);
    stage.addEventListener('mousedown', mdown);
    img.addEventListener('load', function(){ if (open) layout(); });
    /* iOS Safari 는 집기를 gesture* 로도 낸다 — 덮개 위에서는 브라우저 확대를 막는다 */
    function gesture(e){ e.preventDefault(); }
    ov.addEventListener('gesturestart', gesture);
    ov.addEventListener('gesturechange', gesture);
  }

  function apply(anim, dy, fade){
    img.style.transition = anim && !calm() ? EASE : 'none';
    img.style.transform = 'translate(' + S.x + 'px,' + (S.y + (dy || 0)) + 'px) scale(' + S.s + ')';
    ov.style.opacity = fade == null ? '' : String(fade);
    zpct.textContent = Math.round(S.s * 100) + '%';
    zout.disabled = S.s <= 1;
    zin.disabled = S.s >= MAX_ZOOM;
    stage.classList.toggle('tm-big', S.s > 1);
  }
  /* 그림 크기가 서면(불러옴·창 크기 바뀜) 폭 맞춤인지 다시 잰다. 폭 맞춤이면 그림을 그 크기로 깔고 배율 1 = 폭 맞춤, 위 끝부터
     보인다(무대 가운데 선 그림을 (높이 − 무대 높이)/2 내린다). 둘 다 아니면 건드리지 않는다 — 불러오는 동안 키운 배율이 산다 */
  function layout(){
    var f = fitWidth(img.naturalWidth, img.naturalHeight, stage.clientWidth, stage.clientHeight), was = !!B;
    B = f;
    stage.classList.toggle('tm-tall', !!f);
    img.style.width = f ? f.w + 'px' : '';
    img.style.height = f ? f.h + 'px' : '';
    if (!f && !was) return;
    S = {s: 1, x: 0, y: f ? topY() : 0};
    apply(false);
  }
  function topY(){ return B ? Math.max(0, (B.h - (stage.clientHeight || 0)) / 2) : 0; }
  /* 키운 그림은 무대 밖으로 나가지 않는다 — 그림 가장자리가 무대 가장자리를 넘어 빈칸을 내지 않게, 무대보다 작은 축은 가운데 */
  function bound(){
    var w = (B ? B.w : img.offsetWidth || img.clientWidth || 0) * S.s, h = (B ? B.h : img.offsetHeight || img.clientHeight || 0) * S.s,
        mx = Math.max(0, (w - (stage.clientWidth || 0)) / 2), my = Math.max(0, (h - (stage.clientHeight || 0)) / 2);
    S.x = Math.max(-mx, Math.min(mx, S.x));
    S.y = Math.max(-my, Math.min(my, S.y));
  }
  /* 배율을 `ns` 로 — 무대 위 점 `at`(clientX·Y)이 그 자리에 머문다(없으면 무대 가운데). 그림은 무대 가운데 서고 변환 원점이
     그림 가운데라, 점 p(무대 가운데 기준) 아래의 그림 자리가 그대로 남으려면 새 이동 = p − (새 배율/옛 배율)(p − 옛 이동) 이다 */
  function zoomTo(ns, at, anim){
    if (!open) return;
    ns = Math.max(1, Math.min(MAX_ZOOM, ns));
    if (ns <= 1.001 && !B) S = {s: 1, x: 0, y: 0};
    else {
      if (ns <= 1.001) ns = 1;          /* 폭 맞춤의 1배는 폭 맞춤 — 보던 높이를 붙든다(bound 가 가로를 0 으로) */
      var px = 0, py = 0, r = at && stage.getBoundingClientRect ? stage.getBoundingClientRect() : null;
      if (r) { px = at.x - (r.left + r.width / 2); py = at.y - (r.top + r.height / 2); }
      var k = ns / S.s;
      S.x = px - k * (px - S.x); S.y = py - k * (py - S.y); S.s = ns;
      bound();
    }
    apply(anim);
  }
  /* ── 마우스(이슈 #2331) ── 휠은 커서 자리 기준으로 키우고 줄인다(Ctrl+휠·터치패드 집기도 같은 휠로 온다 — 브라우저 확대는
     막는다). 두 번 클릭은 2배 ↔ 1배, 키운 상태 끌기는 옮기기. 손가락 톡은 흉내 마우스 이벤트를 막아 두어 여기로 오지 않는다 */
  function wheel(e){
    if (e.cancelable) e.preventDefault();
    var dy = e.deltaY || 0;
    if (e.deltaMode === 1) dy *= 16; else if (e.deltaMode === 2) dy *= 400;
    if (!dy) return;
    if (B && !e.ctrlKey) { pan(-dy, false); return; }   /* 폭 맞춤은 휠이 굴리기 — Ctrl+휠·터치패드 집기는 키우기 */
    zoomTo(S.s * Math.exp(-dy * WHEEL_K), {x: e.clientX, y: e.clientY}, false);
  }
  /* 세로로 굴리기(폭 맞춤) — 무대 밖으로는 안 나간다 */
  function pan(d, anim){
    S.y += d;
    bound();
    apply(anim);
  }
  function dbl(e){
    if (e.cancelable) e.preventDefault();
    zoomTo(S.s > 1 ? 1 : DBL_ZOOM, {x: e.clientX, y: e.clientY}, true);
  }
  function mdown(e){
    if ((e.button && e.button !== 0) || (S.s <= 1 && !B)) return;
    if (e.cancelable) e.preventDefault();
    drag = {x0: e.clientX, y0: e.clientY, px: S.x, py: S.y};
    stage.classList.add('tm-grab');
  }
  function mmove(e){
    if (!drag) return;
    S.x = drag.px + e.clientX - drag.x0; S.y = drag.py + e.clientY - drag.y0;
    bound();
    apply(false);
  }
  function mup(){
    if (!drag) return;
    drag = null;
    stage.classList.remove('tm-grab');
  }
  win.addEventListener('mousemove', mmove);
  win.addEventListener('mouseup', mup);

  function show(i){
    idx = i; S = {s: 1, x: 0, y: 0}; g = null; lastTap = 0; mup();
    var it = list[i];
    B = null; stage.classList.remove('tm-tall'); img.style.width = ''; img.style.height = '';
    img.src = it.src;
    img.alt = it.alt;
    ct.textContent = (i + 1) + ' / ' + list.length;
    nm.textContent = it.alt;
    prev.disabled = i === 0;
    next.disabled = i === list.length - 1;
    apply(false);
    if (img.complete && img.naturalWidth) layout();       /* 이미 받은 그림 — 아니면 load 가 부른다 */
  }
  /* 끝에서는 돌지 않는다 — 제자리로 돌아온다 */
  function step(d){
    var j = idx + d;
    if (!open) return;
    if (j < 0 || j >= list.length) { snap(); return; }
    show(j);
  }
  function snap(){
    if (S.s <= 1) { S.x = 0; if (!B) S.y = 0; }
    apply(true);
  }

  /* 그 흐름 안 그림 칸을 DOM 차례로 모은다 — 연 때 목록을 쥐고, 갱신은 새 주소를 뒤에 붙이기만 한다(`grow`) */
  function collect(scope){
    var out = [], els = [];
    [].forEach.call(scope.querySelectorAll('.tm-shot[data-shot]'), function(a){
      var i = a.querySelector('img');
      els.push(a);
      out.push({src: a.getAttribute('data-shot'), alt: (i && i.getAttribute('alt')) || ''});
    });
    return {items: out, els: els};
  }
  /* 열린 동안 흐름이 바뀌면(1초 갱신·앞 회차 불러오기) 목록에 없던 주소만 뒤에 붙인다 — 보던 그림·n 은 그대로, m 과 [다음] 만.
     흐름 뿌리가 통째로 갈렸으면 새 뿌리에서 모은다. 붙일 것이 없으면 DOM 을 건드리지 않는다(뿌리를 못 찾아 문서 전체를 보는
     경우 덮개 글자 바꿈이 다시 관찰자를 부르는 고리를 막는다) */
  function grow(){
    if (!open) return;
    var sc = scope0 && scope0 !== document && document.body.contains(scope0) ? scope0
           : (document.querySelector('[data-flow]') || document);
    var seen = {}, add = [];
    list.forEach(function(it){ seen[it.src] = 1; });
    collect(sc).items.forEach(function(it){ if (!seen[it.src]) { seen[it.src] = 1; add.push(it); } });
    if (!add.length) return;
    list = list.concat(add);
    ct.textContent = (idx + 1) + ' / ' + list.length;
    next.disabled = idx === list.length - 1;
  }
  function watchOn(sc){
    var MO = win.MutationObserver;
    if (watch || typeof MO !== 'function') return;
    watch = new MO(grow);
    watch.observe(sc === document ? document.body : sc, {childList: true, subtree: true,
      attributes: true, attributeFilter: ['data-shot']});
  }
  function watchOff(){ if (watch) { watch.disconnect(); watch = null; } }
  function openList(c, i, from, sc){
    if (!c.items.length) return false;
    if (!ov) build();
    list = c.items;
    scope0 = sc || null;
    opener = from || null;
    /* 흐름 글자 크기 뜬 칸이 열려 있으면 그 칸의 단추로 닫는다 — 그림 칸 누름은 잡기 단계에서 멈춰 그 칸의 「바깥 누름」 듣개에
       닿지 않으니, 그대로 두면 덮개 뒤에 남았다가 Esc 한 번에 둘이 함께 닫힌다(talkzoom.js 는 손대지 않는다) */
    var fz = document.querySelector('.fzpop'), fb = fz && fz.querySelector('[data-fz="pop"]');
    if (fb && fb.click) fb.click();
    if (!open) {
      open = true;
      try { win.history.pushState({tm: 1}, ''); } catch (x) { /* 이력을 못 쓴다 — 뒤로 가기 닫기만 빠진다 */ }
      if (typeof ov.showModal === 'function') ov.showModal(); else ov.setAttribute('open', '');
    }
    watchOff();
    watchOn(scope0 || document);
    show(Math.max(0, Math.min(list.length - 1, i)));
    var x = ov.querySelector('.tm-ov-x');
    if (x && x.focus) x.focus();
    return true;
  }
  function openFrom(a){
    var scope = (a.closest && a.closest('[data-flow]')) || document, c = collect(scope);
    return openList(c, Math.max(0, c.els.indexOf(a)), a, scope);
  }
  /* 닫기 — 단추·Esc·아래로 끌기는 연 때 쌓은 이력을 되돌리고(`history.back`), 뒤로 가기(`popstate`)는 이미 되돌렸다. 되돌린
     이력의 popstate 는 늦게 온다 — 그 사이 다시 연 덮개를 닫지 않게 하나 거른다 */
  function hide(fromPop){
    if (!open) return;
    open = false; g = null; mup();
    watchOff();
    if (typeof ov.close === 'function') ov.close(); else ov.removeAttribute('open');
    ov.style.opacity = '';
    if (!fromPop) {
      var st = null;
      try { st = win.history.state; } catch (x) { /* 못 읽으면 되돌리지 않는다 */ }
      if (st && st.tm) { skipPop++; try { win.history.back(); } catch (x) { skipPop--; } }
    }
    if (opener && opener.focus && document.body.contains(opener)) opener.focus();
    opener = null;
  }
  win.addEventListener('resize', function(){ if (open) layout(); });
  win.addEventListener('popstate', function(){
    if (skipPop > 0) { skipPop--; return; }
    if (open) hide(true);
  });

  /* ── 손가락 ── 한 손가락: 배율 1 이면 방향을 8px 에 정해 가로는 넘기기, 아래로는 닫기 / 키운 상태면 끌기. 두 손가락: 1~4배.
     두 번 톡: 2배 ↔ 1배 */
  function dist(ts){ return Math.hypot(ts[0].clientX - ts[1].clientX, ts[0].clientY - ts[1].clientY); }
  function down(e){
    var ts = e.touches || [];
    if (ts.length >= 2) {
      if (e.cancelable) e.preventDefault();
      g = {pinch: true, d0: dist(ts) || 1, s0: S.s};
      return;
    }
    if (ts.length !== 1) return;
    var t = ts[0], now = Date.now();
    g = {x0: t.clientX, y0: t.clientY, t0: now, dx: 0, dy: 0, lock: null, px: S.x, py: S.y,
         pts: [{x: t.clientX, y: t.clientY, t: now}]};
  }
  function move(e){
    if (!g) return;
    var ts = e.touches || [];
    if (e.cancelable) e.preventDefault();
    if (g.pinch) {
      if (ts.length < 2) return;
      var ns = Math.max(1, Math.min(MAX_ZOOM, g.s0 * dist(ts) / g.d0));
      /* 폭 맞춤은 두 손가락 가운데를 붙든다 — 긴 그림의 아래쪽을 보다 키워도 그림 가운데로 튀지 않는다 */
      if (B) { zoomTo(ns, {x: (ts[0].clientX + ts[1].clientX) / 2, y: (ts[0].clientY + ts[1].clientY) / 2}, false); return; }
      S.s = ns;
      bound();
      apply(false);
      return;
    }
    if (ts.length !== 1) return;
    var t = ts[0], now = Date.now();
    g.dx = t.clientX - g.x0; g.dy = t.clientY - g.y0;
    g.pts.push({x: t.clientX, y: t.clientY, t: now});
    if (g.pts.length > 5) g.pts.shift();
    /* 키운 상태 끌기는 방향을 잠그지 않는다(시안 proto.js) — 떼는 순간 8px 안이면 톡이라 떨린 두 번 톡도 1배로 돌아온다 */
    if (S.s > 1) { g.panned = true; S.x = g.px + g.dx; S.y = g.py + g.dy; bound(); apply(false); return; }
    if (!g.lock) {
      if (Math.abs(g.dx) < SLOP && Math.abs(g.dy) < SLOP) return;
      g.lock = Math.abs(g.dx) >= RATIO * Math.abs(g.dy) ? 'x' : 'y';
    }
    if (g.lock === 'x') { S.x = g.dx; apply(false); }
    else if (B) { S.y = g.py + g.dy; bound(); apply(false); }     /* 폭 맞춤 — 아래로 끌어 닫기는 굴리기에 양보한다 */
    else if (g.dy > 0) apply(false, g.dy, Math.max(0.4, 1 - g.dy / (stage.clientHeight || 1)));
    else apply(false);
  }
  function up(e){
    if (!g) return;
    var left = (e.touches || []).length;
    if (g.pinch) {
      if (left < 2) { g = null; if (S.s <= 1.01) { if (B) { S.s = 1; S.x = 0; bound(); } else S = {s: 1, x: 0, y: 0}; apply(true); } }
      return;
    }
    if (left) return;
    var c = g, now = Date.now();
    g = null;
    if (e.type === 'touchcancel') { snap(); ov.style.opacity = ''; return; }
    if (!c.lock && Math.abs(c.dx) < SLOP && Math.abs(c.dy) < SLOP) {
      if (e.cancelable) e.preventDefault();          /* 톡이 흉내 클릭·브라우저 두 번 톡 확대로 번지지 않게 */
      if (lastTap && now - lastTap < DBL_MS) {
        lastTap = 0;
        /* 폭 맞춤은 누른 자리를 붙들고 키우고, 1배로 돌아와도 보던 높이에 머문다 */
        if (B) { zoomTo(S.s > 1 ? 1 : DBL_ZOOM, {x: c.x0, y: c.y0}, true); return; }
        S = S.s > 1 ? {s: 1, x: 0, y: 0} : {s: DBL_ZOOM, x: 0, y: 0};
        apply(true);
      } else lastTap = now;
      return;
    }
    var f = c.pts[0], l = c.pts[c.pts.length - 1], sec = Math.max(1, l.t - f.t) / 1000;
    var vx = (l.x - f.x) / sec, vy = (l.y - f.y) / sec;
    /* 폭 맞춤 굴리기 튕김 — 떼는 속도대로 조금 더 미끄러진다(키운 상태 끌기도 같다) */
    if (B && (c.lock === 'y' || c.panned)) { if (Math.abs(vy) >= FLING_V) pan(vy * GLIDE_S, true); return; }
    if (S.s > 1 || c.panned) return;
    if (c.lock === 'x') {
      var W = stage.clientWidth || 1;
      if (Math.abs(c.dx) >= W * SWIPE || (Math.abs(vx) >= FLING_V && Math.abs(c.dx) >= FLING_MIN)) {
        S.x = 0;
        step(c.dx < 0 ? 1 : -1);
      } else snap();
    } else if (c.lock === 'y') {
      var H = stage.clientHeight || 1;
      if (c.dy >= H * CLOSE || (vy >= FLING_V && c.dy >= FLING_MIN)) hide(false);
      else apply(true, 0, null);
    }
  }

  /* ── 누름·자판(문서 잡기 단계) ── 그림 칸·[재생] 누름은 도구 줄(`.ln.tool[role=button]`, `sessionchat.js` 뿌리 듣개)의
     접고 펴기보다 먼저 받아 거기서 멈춘다. Ctrl·Cmd·Shift·Alt 누름은 브라우저 몫(새 탭) — 열지 않지만 줄도 접지 않는다.
     도구 줄 안 미디어 칸(`.tm-media` — 그림 칸 사이 틈·자리 밖 이름 줄·「읽은 그림」 한 줄)의 나머지 누름도 줄을 접지 않는다
     (CSS 가 그 칸을 `cursor:auto` 로 둔 것과 같은 뜻) — 막지는 않아 그 안 링크·글 고르기는 산다 */
  function playIcon(b, playing){
    b.innerHTML = playing ? I_PAUSE : I_PLAY;
    b.setAttribute('aria-label', playing ? '일시 정지' : '재생');
  }
  function play(b){
    var box = b.closest('.tm-video,.tm-audio'), m = box && box.querySelector('video,audio');
    if (!m) return;
    if (box.classList.contains('tm-video')) {
      m.controls = true;
      box.classList.add('tm-on');
      var p = m.play();
      if (p && p.catch) p.catch(function(){ /* 막혔다 — 켠 기본 재생기로 다시 누른다 */ });
      return;
    }
    if (m.paused) {
      playIcon(b, true);
      var q = m.play();
      if (q && q.catch) q.catch(function(){ playIcon(b, false); });
    } else {
      m.pause();
      playIcon(b, false);
    }
  }
  document.addEventListener('click', function(e){
    var t = e.target;
    if (!t || !t.closest) return;
    var a = t.closest('a.tm-shot'), b = a ? null : t.closest('.tm-play');
    if (!a && !b) {
      var md = t.closest('.tm-media');
      if (md && md.closest('.ln.tool')) e.stopPropagation();
      return;
    }
    e.stopPropagation();
    if (b) { e.preventDefault(); play(b); return; }
    if (a.classList.contains('tm-fail')) { e.preventDefault(); refetch(a, true); return; }
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || (e.button && e.button !== 0)) return;
    if (!a.getAttribute('data-shot')) return;
    if (openFrom(a)) e.preventDefault();
  }, true);
  /* 덮개가 떠 있는 동안 글쇠는 창 잡기 단계에서 받는다 — 문서 잡기 단계에 먼저 달린 셸 듣개(`keys.js` Shift 두 번·`searchwin.js`
     종류 바로 열기·`talkzoom.js` Esc)보다 앞이라 뒤 화면이 움직이지 않는다. Esc·←·→·+·−·0 은 덮개 몫, Tab 은 초점 이동 그대로,
     그 밖은 멈추기만 한다(막지 않아 초점 받은 단추의 Enter·Space 는 산다) */
  function guard(e){
    if (!open) return;
    if (e.type === 'keydown') {
      var k = e.key;
      if (k === 'Tab') return;
      /* 겹친 층 Esc(이슈 #20292) — 앞 층이 받았으면 비킨다. 닫으면 hide 가 연 칸으로 포커스를 돌린다 */
      if (k === 'Escape') { if (win._kb0 ? win._kb0.takeEsc(e) : !e.defaultPrevented && (e.preventDefault(), true)) hide(false); }
      else if (k === 'ArrowLeft') { e.preventDefault(); step(-1); }
      else if (k === 'ArrowRight') { e.preventDefault(); step(1); }
      else if (B && (k === 'ArrowUp' || k === 'ArrowDown' || k === 'PageUp' || k === 'PageDown' || k === 'Home' || k === 'End')) {
        e.preventDefault();         /* 폭 맞춤 굴리기 — 화살표는 한 줄, 쪽은 무대 높이의 80%, Home·End 는 끝까지 */
        var H = stage.clientHeight || 0, big = (B.h * S.s) || 0;
        pan(k === 'ArrowUp' ? LINE_PX : k === 'ArrowDown' ? -LINE_PX : k === 'PageUp' ? H * KEY_PAN : k === 'PageDown' ? -H * KEY_PAN
            : k === 'Home' ? big : -big, true);
      }
      else if (!e.ctrlKey && !e.metaKey && !e.altKey && (k === '+' || k === '=' || k === '-' || k === '0')) {
        e.preventDefault();
        zoomTo(k === '0' ? 1 : k === '-' ? S.s / STEP : S.s * STEP, null, true);
      }
    }
    e.stopPropagation();
  }
  win.addEventListener('keydown', guard, true);
  win.addEventListener('keyup', guard, true);
  /* 초점 받은 그림 칸의 Enter·Space — 수정 키가 섞이면 브라우저 몫(새 탭) */
  document.addEventListener('keydown', function(e){
    var t = e.target, k = e.key;
    if (open || (k !== 'Enter' && k !== ' ') || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    if (t && t.matches && t.matches('a.tm-shot') && t.getAttribute('data-shot')) {
      e.preventDefault();
      e.stopPropagation();
      if (t.classList.contains('tm-fail')) refetch(t, true);
      else openFrom(t);
    }
  }, true);

  /* ── 못 받은 그림(이슈 #20064) ── 흐름 그림 칸의 `<img>` 가 실패하면(사외 길 연결이 잠깐 끊기는 등) 깨진 아이콘을 두지 않는다.
     한 번은 RETRY_MS 뒤 저절로 다시 받고, 그래도 실패하면 칸이 「다시 받기」 단추가 된다(`a.tm-shot.tm-fail` — 누르거나 Enter 면
     덮개 대신 다시 받는다). 다시 받을 때는 주소 끝에 `r=<n>` 을 붙여 브라우저가 실패한 결과를 다시 쓰지 않게 한다(서버는 모르는
     쿼리를 버린다). `error` 는 거품이 없어 잡기 단계로 받는다. 열쇠 맞추기(`sessionchat.js` merge)는 같은 줄의 노드를 그대로 두므로
     이 상태도 갱신에 살아남는다 */
  var RETRY_MS = 2000;
  function bust(src, n){
    var s = String(src || '').replace(/([?&])r=\d+(&|$)/, function(_m, p, q){ return q ? p : ''; });
    return s + (s.indexOf('?') < 0 ? '?' : '&') + 'r=' + n;
  }
  function refetch(a, byHand){
    var im = a.querySelector('img');
    if (!im) return;
    var n = (parseInt(a.getAttribute('data-tries') || '0', 10) || 0) + 1;
    a.setAttribute('data-tries', String(n));
    if (byHand) a.setAttribute('data-hand', '1');
    a.classList.remove('tm-fail');
    a.removeAttribute('aria-label');
    var x = a.querySelector('.tm-failx');
    if (x) x.parentNode.removeChild(x);
    im.setAttribute('src', bust(im.getAttribute('src'), n));
  }
  function failed(a){
    var why = a.getAttribute('data-fail'), again = a.getAttribute('data-again') || '다시 받기';
    a.classList.add('tm-fail');
    a.setAttribute('aria-label', (why || '그림을 못 받았다') + ' — ' + again);
    if (a.querySelector('.tm-failx')) return;
    var x = document.createElement('span');
    x.setAttribute('class', 'tm-failx');
    if (why) {                    /* 큰 칸은 까닭과 단추를 따로 적는다(받은 화면 카드, 이슈 #20110 판단 50) */
      x.innerHTML = '<span class="msr" aria-hidden="true">report_problem</span>';
      el('span', '', x).textContent = why;
      el('span', 'btn ghost', x).textContent = again;
    } else x.innerHTML = '<span class="msr" aria-hidden="true">refresh</span><span class="tm-failw">다시 받기</span>';
    a.appendChild(x);
  }
  function broke(im){
    if (!im || im.tagName !== 'IMG' || !im.closest) return;
    var a = im.closest('a.tm-shot');
    if (!a || a.querySelector('img') !== im) return;
    if (!a.getAttribute('data-tries') && !a.getAttribute('data-hand')) {
      a.setAttribute('data-tries', '0');
      setTimeout(function(){ if (a.isConnected !== false && !a.classList.contains('tm-fail')) refetch(a, false); }, RETRY_MS);
      return;
    }
    failed(a);
  }
  document.addEventListener('error', function(e){ broke(e.target); }, true);
  /* 이 조각은 쪽 끝에 실린다 — 본문 머리의 큰 칸은 듣개가 서기 전에 이미 실패했을 수 있다. 쪽의 `load` 는 그림마다의 사건 뒤라, 그때 표시가
     없으면 놓친 것이다 */
  win.addEventListener('load', function(){
    Array.prototype.forEach.call(document.querySelectorAll('a.tm-shot[data-fail]'), function(a){
      var im = a.querySelector('img');
      if (im && im.complete && !im.naturalWidth && !a.getAttribute('data-tries')) broke(im);
    });
  });
  document.addEventListener('load', function(e){
    var im = e.target;
    if (!im || im.tagName !== 'IMG' || !im.closest) return;
    var a = im.closest('a.tm-shot');
    if (a && a.classList.contains('tm-fail')) { a.classList.remove('tm-fail'); var x = a.querySelector('.tm-failx'); if (x) x.parentNode.removeChild(x); }
  }, true);

  /* ── 미디어(거품이 없어 잡기 단계로) ── 길이는 브라우저가 얻은 값으로 「m:ss」, 음성 진행 막대·단추는 재생 상태를 따른다 */
  function clock(d){
    if (!(d > 0) || !isFinite(d)) return '';
    var s = Math.round(d), m = Math.floor(s / 60);
    s -= m * 60;
    return m + ':' + (s < 10 ? '0' : '') + s;
  }
  function box(m){ return m && m.closest ? m.closest('.tm-video,.tm-audio') : null; }
  function onMeta(e){
    var b = box(e.target), d = b && b.querySelector('.tm-dur'), txt = clock(e.target.duration);
    if (d && txt) d.textContent = txt;
  }
  document.addEventListener('loadedmetadata', onMeta, true);
  document.addEventListener('durationchange', onMeta, true);
  document.addEventListener('timeupdate', function(e){
    var m = e.target, b = box(m), p = b && b.querySelector('.tm-prog'), d = span(m, b);
    if (p && d > 0) p.value = Math.min(1, m.currentTime / d);
  }, true);
  /* 브라우저가 녹음한 webm 은 길이를 안 적어 끝까지 틀기 전에는 `duration` 이 무한이다(음성 메시지, 이슈 #20347) — 서버가 적은 초(`data-len`)로 */
  function span(m, b){ return m.duration > 0 && isFinite(m.duration) ? m.duration : parseFloat(b && b.getAttribute('data-len')) || 0; }
  document.addEventListener('ended', function(e){
    var b = box(e.target), p = b && b.getAttribute('data-len') ? b.querySelector('.tm-prog') : null;
    if (p) p.value = 1;                                 /* 적힌 초는 반올림이라 끝에서 모자랄 수 있다 */
  }, true);
  function sync(e){
    var b = box(e.target), btn = b && b.classList.contains('tm-audio') ? b.querySelector('.tm-play') : null;
    if (btn) playIcon(btn, e.type === 'play');
  }
  document.addEventListener('play', sync, true);
  document.addEventListener('pause', sync, true);
  document.addEventListener('ended', sync, true);

  win.talkMedia = {
    open: function(i){
      var scope = document.querySelector('[data-flow]') || document;
      return openList(collect(scope), i || 0, null, scope);
    },
    close: function(){ hide(false); },
    isOpen: function(){ return open; },
    fitWidth: fitWidth
  };
})();
