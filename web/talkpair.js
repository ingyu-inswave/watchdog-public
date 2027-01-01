(function(){
  /* 대화 면 흐름 끝의 내 글과 답(이슈 #20883) — `talkview` 페이지가 `TALKMINE_JS` 뒤에 인라인으로 싣는다. 이 앞부분은 DOM·타이머를 모르는 순수 판단이고
     `window.WDTalkPair` 로 내놓는다(시험: tests/test_talkpair_js.py). 정본은 specs/2027-01-01-answer-pair-20883-plan.md 2·2.1절과 같은 이름 시안의
     decisions.md 결정 1~4·9·14·16·17·19 다.

     서버(`talkpair_view.box`)는 흐름 조각의 끝 `.tk-pairx` 에 카드를 숨겨 싣고, 세울지와 걷을지는 여기서 정한다. 카드는 조각 뒤 형제 그릇(`.tk-pairbox`)에
     산다 — 흐름 줄의 열쇠 맞추기(`sessionchat.js` `merge`)가 모르는 자리라 조각이 갈려도 편 채로 남는다. `web/sessionchat.js` `paint` 가 넷을 부른다:
     `pin`(그리기 전, 편 카드의 위 끝을 재고 되돌리는 함수를 준다) · `place`(카드를 옮기고 세운다, 자리를 재기 전) · `arrive`(자리를 잡은 뒤, 답 자리에서
     여나) · `sent`(다음 글을 보냈다). */

  function ago(ms){                                   /* 보낸 때부터 지난 시간 — 「답 기다리는 중 · 2분」의 뒤 글 */
    var s = Math.max(1, Math.floor(ms / 1000)), m = Math.floor(s / 60), h = Math.floor(m / 60);
    if (s < 60) return s + '초';
    if (m < 60) return m + '분';
    if (h < 24) return h + '시간' + (m % 60 ? ' ' + m % 60 + '분' : '');
    return Math.floor(h / 24) + '일';
  }
  /* 무엇을 하나 — 'card' 세운다 · 'land' 세우지 않고 답 자리에서 연다 · '' 둘 다 아니다.
     f: hush 다음 글을 보내는 중 · kept 이 화면에서 폈다(×·다음 글·면을 떠날 때까지 남는다) · force 그 답의 링크로 왔다 · seen 봤다 · mode 설정 `talk.pair` ·
        has 답(한 말)이 있다 · hid 맨 아래에서 볼 때 첫 줄이 화면 밖이다 · near 답 뒤에 쌓인 것이 흐름 높이의 절반보다 적다 ·
        up 그 답으로 이미 서 있다(흐름 상자가 늘어 near 가 되어도 걷지 않는다 — 걷으면 답도 카드도 화면에 없다) */
  function decide(f){
    if (f.hush) return '';
    if (f.kept) return 'card';
    if (f.force) return f.has && f.near ? 'land' : f.has || f.hid ? 'card' : '';
    if (f.seen || f.mode === 'off' || !f.hid) return '';
    if (f.has && (f.near || f.mode === 'open')) return f.up ? 'card' : 'land';
    return f.mode === 'open' ? '' : 'card';
  }
  /* 내 글과 답 가운데 가는 자리(결정 17) — 'me' | 'ans' | ''. f: me·ans 흐름에 그려졌나 · between 사이에 세션 글이 끼었나 · far 내 글 머리에서 답 첫 줄까지가
     화면의 40% 를 넘나 · to 'ask' 내 글로, 'ans' 답으로, 그 밖은 판단한다 */
  function spotOf(f){
    if (!f.ans || f.to === 'ask') return f.me ? 'me' : '';
    return !f.me || f.to === 'ans' || f.between || f.far ? 'ans' : 'me';
  }
  window.WDTalkPair = {ago: ago, decide: decide, spotOf: spotOf, bind: bind};

  function q1(el, s){ return el && typeof el.querySelector === 'function' ? el.querySelector(s) : null; }
  function attr(el, k){ return el && el.getAttribute ? el.getAttribute(k) || '' : ''; }
  function feel(k, d){ var F = window.esqFeel; return F && F.K && typeof F.K[k] === 'number' ? F.K[k] : d; }
  function calm(){ try { return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion:reduce)').matches); } catch (x) { return false; } }
  function focus(el){ if (el && el.focus) try { el.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ } }

  function bind(root){
    if (!root || root.tkPair || !root.scApi || !root.classList || !root.classList.contains('talk')) return;
    var api = root.scApi, body = api.body, box = document.createElement('div');
    box.className = 'tk-pairbox';
    /* P 지금 조각의 사실 · node 그 카드(그릇에 섰거나 아직 안 섰거나) · local 이 화면에서 본 것 · posted 적은(적는 중인) 것 · owed 못 적어 다시 보낼 것 ·
       kept·force·stood 그것이 선 답(`id`) · hush 보낸 때의 카드 열쇠 · done 여는 자리를 이미 정한 답 · late 그릴 수 없는 동안 온 일 ·
       want 링크로 보러 왔는데 답이 아직인 글(알림은 대개 답보다 몇 초 먼저 온다) · reopen 그 글의 답이 바뀌어 다시 연다 */
    var P = null, node = null, local = {}, posted = {}, owed = {}, kept = '', force = '', stood = '', hush = '', done = {}, late = null, painting = false, low = false, drawn = false, want = '', reopen = false;
    var leaving = null, waitDrop = false, top = null, gap = null, nowAt = '', tm = 0, tmId = '', clock = 0, ro = null, roOn = null;

    function log(){ return q1(body, '.sc-log'); }
    function id(){ return P ? P.mid + '|' + P.key : ''; }
    function atEnd(){ return painting ? low : api.atEnd(); }      /* 그리는 중에는 새 줄만큼 이미 벌어졌다 — 그리기 전에 맨 아래였나로 본다 */
    function up(){ return !!node && node.parentNode === box && node !== leaving; }
    function opens(n){ return !!q1(n, '.ap-go[data-ap=toggle]'); }
    function isOpen(){ return up() && attr(node, 'data-open') === 'true'; }
    function isSeen(){ return P.seen || P.mids.some(function(m){ return local[m + '|' + P.key]; }); }
    function walking(){ var M = root.tkMine; return !!(M && M.state && M.state.on); }
    function esc(k){ return String(k).replace(/["\\]/g, '\\$&'); }
    function shownEl(el){ return el && el.getClientRects && el.getClientRects().length ? el : null; }
    function ansOf(mid){ return mid ? shownEl(q1(log(), '[data-ans~="' + esc(mid) + '"]')) : null; }
    function mineOf(mid){ return mid ? shownEl(q1(body, '[data-k="m:' + esc(mid) + '"]')) : null; }
    function yOf(el){ return el.getBoundingClientRect().top; }
    /* 첫 줄 — 이름표나 내 글 한 줄이 아니라 본문의 위 끝 */
    function lineTop(el){ return yOf(shownEl(q1(el, '.md')) || shownEl(q1(el, '.txt')) || el); }
    function rowOf(el){ for (var l = log(), x = el; x && x !== l; x = x.parentNode) if (x.parentNode === l) return x; return null; }
    function isSay(x){ return !!(x.classList && x.classList.contains('ln') && x.classList.contains('say')) || !!q1(x, '.ln.say'); }
    function between(me, ans){
      for (var x = rowOf(me), e = rowOf(ans), y = x && x.nextElementSibling; y && y !== e; y = y.nextElementSibling) if (isSay(y) && shownEl(y)) return true;
      return false;
    }
    function spot(mid, me, to){
      var a = ansOf(mid), m = shownEl(me) || null;
      var r = spotOf({me: !!m, ans: !!a, to: to, between: !!(a && m) && between(m, a), far: !!(a && m) && lineTop(a) - yOf(m) > body.clientHeight * feel('pairTall', 0.4)});
      return r === 'ans' ? a : r === 'me' ? m : null;
    }
    /* 지금 배치의 사실. 카드 높이는 안 든다 — 흐름 조각의 아래 끝에서 잰다. 그릴 수 없는 자리(숨은 탭)면 null */
    function facts(){
      var h = body.clientHeight, fr = q1(body, '.sc-frag');
      if (!h || !fr) return null;
      var a = P.has ? ansOf(P.mid) : null, el = P.has ? a : mineOf(P.mid), end = fr.getBoundingClientRect().bottom;
      var pad = typeof getComputedStyle === 'function' ? parseFloat(getComputedStyle(body).paddingBottom) || 0 : 0;
      return {hush: !!hush && hush === P.k && api.pends().length > 0, kept: kept === id(), force: force === id(), seen: isSeen(), mode: root.dataset.pair || 'end', has: P.has, up: stood === id() && up(),
        /* 줄을 못 찾으면(안 불러온 앞 회차) 화면 밖이다. 아직 보내는 중 말풍선이면 흐름 아래 제자리에 보인다 */
        hid: el ? lineTop(el) < end + pad - h - 0.5 : !(!P.has && q1(root, '.tk-pend [data-mid="' + esc(P.mid) + '"]')),
        near: !!a && end - a.getBoundingClientRect().bottom < h * feel('pairNear', 0.5)};
    }

    /* ── 카드 세우기와 걷기 ── */
    function set(on, n){
      n = n || node;
      var b = q1(n, '.ap-go');
      n.setAttribute('data-open', on ? 'true' : 'false');
      if (!b || !opens(n)) return;
      b.setAttribute('aria-expanded', on ? 'true' : 'false');
      b.setAttribute('title', on ? '접기' : '답 모두 보기');
    }
    function stand(){
      if (leaving) gone();
      waitDrop = false;
      stood = id();
      if (up()) return;
      var end = !painting && api.atEnd();
      box.textContent = '';
      box.appendChild(node);
      if (drawn && !calm()) node.classList.add('new');
      if (end) api.toEnd();
      tick();
    }
    function gone(){
      var n = leaving, end = !painting && api.atEnd();
      leaving = null;
      if (n) { n.classList.remove('go'); set(false, n); if (n.parentNode === box) box.removeChild(n); }
      if (end) api.toEnd();
    }
    /* 걷기 — 위를 읽는 사람의 자리가 밀리면(카드만큼 짧아져 굴림 끝이 당겨진다) 그 자리를 떠날 때까지 둔다. `now` 는 사람이 걷은 것이다 */
    function drop(now){
      waitDrop = false;
      if (!up()) return;
      if (!now && !atEnd() && body.scrollHeight - body.scrollTop - body.clientHeight < box.offsetHeight) { waitDrop = true; return; }
      leaving = node;
      if (painting || calm() || now === 'sent') { gone(); return; }
      node.classList.remove('new');
      node.classList.add('go');
      var me = node;
      setTimeout(function(){ if (leaving === me) gone(); }, feel('leave', 160));
    }
    function settle(){
      if (!P) { drop(); return; }
      var f = facts();
      if (!f) return;
      if (decide(f) === 'card') stand(); else drop();
    }
    /* 조각이 실어 온 카드 — 열쇠와 지문이 같으면 있던 것을 둔다. 지문만 갈렸으면 편 상태와 초점을 옮긴다 */
    function take(n){
      if (node && attr(node, 'data-k') === attr(n, 'data-k')) {
        if (attr(node, 'data-h') === attr(n, 'data-h')) { if (isOpen()) kept = id(); return; }
        var old = node, on = isOpen() && opens(n), stood = up(), a = document.activeElement, act = stood && a && old.contains(a) ? attr(a, 'data-ap') || 'toggle' : '';
        if (leaving) gone();
        node = n;
        if (on) { set(true); kept = id(); }
        if (stood) box.replaceChild(n, old);
        if (act) focus(shownEl(q1(n, '[data-ap=' + act + ']')) || q1(n, '.ap-go'));
        return;
      }
      if (leaving) gone();
      if (up()) box.removeChild(node);
      node = n;
    }

    /* ── 조각이 올 때(`sessionchat.js` `paint`) ── */
    function pin(){
      if (!isOpen() || !onScreen()) return null;
      var y = yOf(node);
      return function(){
        if (!isOpen()) return false;
        var d = yOf(node) - y;
        if (Math.abs(d) >= 0.5) body.scrollTop += d;
        mark();
        return true;
      };
    }
    function onScreen(){ var r = node.getBoundingClientRect(), b = body.getBoundingClientRect(); return r.bottom > b.top && r.top < b.bottom; }
    function place(src, bottom){
      low = !!bottom;
      var x = q1(src, '.tk-pairx'), n = x && x.firstElementChild, was = P && P.k;
      painting = true;
      if (box.parentNode !== body || box.nextSibling) body.appendChild(box);      /* 조각을 통째로 갈면(`full`) 그릇도 쓸려 나간다 */
      var t = attr(src, 'data-now');
      if (t && t !== nowAt) { nowAt = t; var d = Date.now() - t; gap = gap === null || Math.abs(d - gap) > 2000 ? d : Math.min(gap, d); }
      P = n ? {k: attr(n, 'data-k'), key: attr(x, 'data-key'), mids: attr(x, 'data-mids').split(' ').filter(Boolean), seen: attr(x, 'data-seen') === '1', asked: +attr(x, 'data-asked') || 0} : null;
      if (P) { P.mid = P.mids[P.mids.length - 1] || ''; P.has = /:./.test(P.key); take(n); }
      if (was && (!P || P.k !== was)) { kept = ''; force = ''; want = ''; }
      reopen = !!want && !!P && P.mids.indexOf(want) >= 0 && force !== id();
      if (reopen) force = id();                        /* 걷었다 다시 세우지 않게 — 여는 것은 자리를 잡은 뒤 `arrive` 다 */
      if (x) x.textContent = '';                       /* 안 옮긴 카드가 조각에 남아 같은 열쇠가 둘이 되지 않게 */
      Object.keys(owed).forEach(function(i){ var o = owed[i]; delete owed[i]; write(o.mid, o.key); });
      settle();
      tick();
      painting = false; drawn = true;
      watchBox();
    }
    /* 자리를 잡은 뒤 — 답마다 한 번, 맨 아래를 보고 있을 때만(`bottom`) 답 자리로 옮긴다. 위를 읽는 사람의 자리는 안 옮긴다 */
    function arrive(bottom, first){
      if (!P) { look(); return; }
      if (reopen) { reopen = false; if (open(want)) return; }
      if (!body.clientHeight) { late = {bottom: true, first: first || !!(late && late.first)}; return; }
      var i = id();
      if (P.has && !done[i]) {
        done[i] = 1;
        var f = bottom && !walking() && !force ? facts() : null;
        if (f && decide(f) === 'land' && (f.near || first)) land(first);
      }
      mark();
      look();
    }
    function land(first){
      var a = ansOf(P.mid), el = spot(P.mid, mineOf(P.mids[0]) || mineOf(P.mid), '');
      if (!el) { if (first && root.tkMine && root.tkMine.visit) root.tkMine.visit(P.mid); return; }      /* 답이 안 불러온 앞 회차에 있다 */
      api.toLine(el, feel('pairLand', 16));
      var n = 0;
      for (var x = a && rowOf(a), y = x && x.nextElementSibling; y; y = y.nextElementSibling) if (shownEl(y)) n++;
      if (api.below) api.below(api.atEnd() ? 0 : n);
    }
    function sent(){
      kept = ''; force = ''; want = '';
      if (!P) return;
      hush = P.k;
      drop('sent');
    }

    /* ── 본 것 ── 편 때, × 를 누른 때, 답 첫 줄이 화면에 3초 서 있었을 때. 답마다 한 번 적고, 못 적으면 다음 조각에서 다시 적는다 */
    function write(mid, key){
      var i = mid + '|' + key;
      if (!mid || posted[i]) return;
      posted[i] = 1;
      api.post(String(root.dataset.flow || '').replace(/\/flow$/, '/pair-seen'), {mid: mid, key: key}).then(function(r){
        if (r.status === 200 || r.status === 400 || r.status === 404) return;      /* 그 밖은 안 닿은 것이다 */
        delete posted[i];
        owed[i] = {mid: mid, key: key};
      });
    }
    function seen(mid, key){
      local[mid + '|' + key] = 1;
      write(mid, key);
      if (P && P.key === key && P.mids.indexOf(mid) >= 0) { look(); if (!painting) settle(); }
    }
    function inView(){
      var a = P && P.has && !isSeen() && (!api.shown || api.shown()) ? ansOf(P.mid) : null;
      if (!a) return false;
      var y = lineTop(a), b = body.getBoundingClientRect(), r = a.getBoundingClientRect();
      if (y < b.top - 1 || y > b.bottom - 24) return false;
      var hit = document.elementFromPoint ? document.elementFromPoint(Math.min(r.right - 8, r.left + r.width / 2), y + 8) : a;      /* 시트나 창이 덮었으면 본 것이 아니다 */
      return !hit || a.contains(hit);
    }
    function look(){
      var on = inView();
      if (tm && (!on || tmId !== id())) { clearTimeout(tm); tm = 0; }
      if (!on || tm) return;
      tmId = id();
      tm = setTimeout(function(){ tm = 0; if (tmId === id() && inView()) seen(P.mid, P.key); else look(); }, feel('pairSeen', 3000));
    }

    /* ── 누름 ── */
    function toggle(on, quiet){
      if (!up() || !opens(node)) return;
      set(on);
      if (on) {
        kept = id();
        seen(P.mid, P.key);
        var full = q1(node, '.ap-full');
        node.classList.remove('new');
        if (full && !calm()) { full.classList.add('in'); full.addEventListener('animationend', function(){ full.classList.remove('in'); }, {once: true}); }
        api.toLine(node, feel('pairTop', 8));
      } else api.toEnd();
      if (!quiet) focus(q1(node, '.ap-go'));            /* 누른 단추(「답 모두 보기」·「접기」)는 꼴이 바뀌며 사라진다 */
      mark();
    }
    function close(){
      force = ''; kept = ''; want = '';
      seen(P.mid, P.key);
      drop(true);
      if (api.flow) api.flow();
    }
    function goPlace(){
      kept = id();                                     /* 다녀와도 그대로다 */
      if (root.tkMine && root.tkMine.visit) root.tkMine.visit(P.mids[0], '', q1(node, '.ap-go'));
    }
    function again(t){
      if (!api.write || !api.write() || !t) return;     /* 글 칸이 잠겼다 — 까닭은 그 자리에 서 있다 */
      if (root.tkMine && root.tkMine.quiet) root.tkMine.quiet();
      if (api.atEnd()) api.toEnd();                     /* 글 칸이 커지는 동안 맨 아래에 붙든다 — 카드를 누른 손이 붙듦을 풀었다 */
      api.append(t);
      api.ready().then(function(){
        var ta = api.write(), n = ta ? String(ta.value || '').length : 0;
        focus(ta);
        try { ta.setSelectionRange(n, n); ta.scrollTop = ta.scrollHeight; } catch (x) { /* 못 옮긴다 */ }
      });
    }
    root.addEventListener('click', function(e){
      var t = e.target, b = t && t.closest ? t.closest('[data-ap]') : null, a = attr(b, 'data-ap');
      if (!b) {
        if (t && t.closest && t.closest('.ap-dec') && api.atEnd()) api.toEnd();      /* 결정 카드가 펴져 흐름이 줄어도 맨 아래에 붙든다 — 누른 손이 붙듦을 풀었다 */
        /* 접힌 답의 글을 눌러도 펴진다 — 글을 고른 것이면 아니다 */
        if (up() && P && t && t.closest && t.closest('.ap-b') && node.contains(t) && !isOpen() && !t.closest('a,button') && !String(window.getSelection ? window.getSelection() : '')) toggle(true);
        return;
      }
      if (a === 'ask' || a === 'ans') { if (root.tkMine && root.tkMine.visit) root.tkMine.visit(attr(b, 'data-mid'), a, b); return; }
      if (!P || !up() || !node.contains(b)) return;
      if (a === 'toggle') toggle(!isOpen());
      else if (a === 'open') toggle(true);
      else if (a === 'fold') toggle(false);
      else if (a === 'place') goPlace();
      else if (a === 'close') close();
      else if (a === 'again') again(attr(b, 'data-fill'));
      else if (a === 'list' && typeof window.CustomEvent === 'function') root.dispatchEvent(new window.CustomEvent('tk:mine-list'));
    });
    /* Esc 는 편 답을 접는다 — 초점이 카드 안이거나 흐름에 있을 때. 위에 뜬 것이 있으면 그것이 먼저다 */
    document.addEventListener('keydown', function(e){
      if (e.key !== 'Escape' || !isOpen() || root.isConnected === false) return;
      var a = document.activeElement, mine = !!a && node.contains(a);
      if (!mine && (!onScreen() || (a && a !== document.body && a !== body) || q1(root, 'section.dc:not([hidden])') || document.querySelector('dialog[open]'))) return;
      if (window._kb0 && window._kb0.takeEsc(e)) toggle(false);
    });
    /* `v`(`web/keys.js`) — 오가는 중이면 제자리로, 카드가 섰으면 폈다 접기(펼 답이 없으면 대화 속 자리로), 아니면 마지막 내 글과 답으로 */
    function key(){
      var M = root.tkMine;
      if (walking()) M.home();
      else if (up() && P) { if (opens(node)) toggle(!isOpen()); else goPlace(); }
      else if (M && M.last) M.last();
      return true;
    }
    /* 그 글의 답을 보러 왔다(주소 `#a-<mid>`, `web/talkmine.js` `land`) — 마지막 내 글이면 봤어도 편 채로 선다. 답이 가까우면 카드 대신 내 글 자리. 마지막이
       아니면 거짓(그 글의 자리로 간다) */
    function open(mid){
      if (!P || P.mids.indexOf(mid) < 0) return false;
      if (!body.clientHeight) { late = {open: mid}; return true; }
      force = id(); hush = ''; done[force] = 1;
      want = /^(wait|hold):/.test(P.key) ? mid : '';
      var f = facts();
      if (decide(f) === 'land') { force = ''; drop(true); land(true); mark(); look(); return true; }
      settle();
      if (up() && opens(node)) toggle(true, true); else api.toEnd();
      return true;
    }

    /* ── 오가기가 돌아올 자리(`web/talkmine.js` `seeker`) — 카드를 보고 있었으면 카드의 위 끝으로 잰다 ── */
    function here(){ return up() && onScreen() ? {k: P.k, off: yOf(node) - body.getBoundingClientRect().top} : null; }
    function back(h){ return !!h && up() && !!P && P.k === h.k && api.toLine(node, h.off); }

    /* ── 크기·굴림·시간 ── */
    function mark(){ top = isOpen() && onScreen() ? yOf(node) - body.getBoundingClientRect().top : null; }
    function onSize(es){
      if (root.isConnected === false || !body.clientHeight) return;
      /* 조각이 저 혼자 커졌다(그림·글꼴) — 사파리에는 스크롤 붙들기가 없다 */
      if (top !== null && isOpen() && es.some(function(e){ return e.target === roOn; })) {
        var d = yOf(node) - body.getBoundingClientRect().top - top;
        if (Math.abs(d) >= 1) body.scrollTop += d;
      }
      if (late) { var l = late; late = null; settle(); if (l.open) open(l.open); else arrive(api.atEnd(), l.first); }
      settle();
      mark();
      look();
    }
    function watchBox(){
      if (typeof window.ResizeObserver !== 'function') return;
      if (!ro) { ro = new window.ResizeObserver(onSize); ro.observe(body); }
      var f = q1(body, '.sc-frag');
      if (f === roOn) return;
      if (roOn) ro.unobserve(roOn);
      roOn = f;
      if (f) ro.observe(f);
    }
    function tick(){
      var el = up() ? q1(node, '.ap-ago') : null, t;
      clearTimeout(clock);
      if (!el || !P || !P.asked) return;
      t = ago(Date.now() - (gap || 0) - P.asked);
      if (el.textContent !== t) el.textContent = t;
      clock = setTimeout(tick, 1000);
    }
    /* 링크로 와서 답을 기다리는 동안 사람이 굴리거나 누르거나 치면 그 사람의 자리다 — 답이 와도 옮기지 않는다 */
    ['wheel', 'touchmove', 'pointerdown', 'keydown'].forEach(function(n){ document.addEventListener(n, function(){ want = ''; }, {passive: true, capture: true}); });
    body.addEventListener('scroll', function(){ mark(); look(); if (waitDrop) settle(); }, {passive: true});
    document.addEventListener('visibilitychange', function(){ look(); tick(); });
    if (typeof window.addEventListener === 'function') {
      window.addEventListener('focus', look);
      /* 면을 떠난다 — 편 것도 걷는다. 되살아난 면(뒤로 가기)은 본 답을 다시 세우지 않는다 */
      window.addEventListener('pagehide', function(){ kept = ''; force = ''; want = ''; if (up() && isSeen()) { leaving = node; gone(); } });
    }
    root.tkPair = {pin: pin, place: place, arrive: arrive, sent: sent, seen: seen, spot: spot, open: open, key: key, here: here, back: back};
    if (q1(body, '.sc-frag')) {                        /* 첫 조각이 이 스크립트보다 먼저 그려졌다 — 카드만큼 길어진 뒤에는 맨 아래였는지 못 재니 먼저 재고, 다시 내릴 것도 우리뿐이다 */
      var end0 = api.atEnd();
      place(q1(body, '.sc-frag'), end0);
      if (end0) api.toEnd();
      arrive(end0, true);
      if (root.tkMine && root.tkMine.first) root.tkMine.first();      /* 주소 조각 도착도 첫 조각의 사건을 놓쳤을 수 있다 */
    }
  }

  if (typeof document === 'undefined') return;
  bind(document.getElementById('sessionchat'));
})();
