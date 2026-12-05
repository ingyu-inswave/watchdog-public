(function(){
  /* 대화 면 결정 카드(이슈 #2403 판 1 Task 2 — 판단 9·10·12·15·16·17·20·21·22·32·33·36·39·42·43·45). 서버 함수
     `decision_panel.talk_card` 가 바닥 칸의 자기 칸(`.sc-decslot`)에 숨긴 채 그린 카드(`section.dc#deccard`)를 펴고 접고 넘기고,
     보기·갈래·글·그림 답을 보낸다. 질문 카드 칸(`.sc-midslot`)은 web/sessionchat.js 가 조각마다 갈아 끼우니 이 칸에는 손대지
     않고(판단 42) 보기만 한다 — 질문 카드가 서면 쓰던 답이 없을 때 카드를 접는다(판단 33).
     카드를 펼 때마다 GET 조각(`data-src`)으로 다시 받아 다른 곳에서 답한 결정을 걸러 낸다(`handle_answer` 는 열린 결정인지 보지
     않아 두 번 가면 덮어쓴다). 결정마다 쓰던 것(보기·갈래·글·그림·보내는 중·유예)은 메모리 `D` 에 들고, 보기·갈래·글은 탭의
     `sessionStorage`(`talk:dc:<이슈>`)에도 둔다(판단 32 — 그림은 새로 고침을 넘지 못한다).
     그림 없는 답은 10초 되돌리기 뒤 보낸다(판단 17 — web/swipe.js `defer` 와 같은 규칙: 떠나면 beacon 으로 바로). 대화 면은 밀기
     엔진(swipe.js)을 싣지 않는다 — 화면 넘기기·행 밀기까지 딸려 오고, 유예 글은 토스트가 아니라 카드 답 줄 자리에 선다.
     그림 답은 XHR multipart(`img` 파트) — 받아짐은 판단 43(머리를 받았을 때 200 이고 302 를 따라 결정 화면에 닿았다).
     순수 함수 `pick`·`modeOf`·`goLabel`·`fields`·`sendText` 는 `window.esqDecCard` 로 내놓는다(tests/test_deccard_js.py 가 node 위에서
     부르고, 보낼 칸이 web/decpanel.js `posts` 의 결정 한 건 꼴과 같은지 견준다). */
  if (window.esqDecCard) return;

  /* ── 순수 함수 ── */
  function get(entries, name){
    for (var i = 0; i < entries.length; i++) if (entries[i][0] === name) return String(entries[i][1]);
    return null;
  }
  /* 결정 한 장의 고른 상태 — m: 장 메타 {did, kind 'bundle'|'opt'|'free', prop('b'|번호|''), sq(현 상태 유지 번호|''), nq(물음 수),
     def({필드: 서버가 미리 고른 값})}, entries: 고른 라디오 [[이름, 값]…]. decpanel.js `state` 와 같은 뜻이다 */
  function pick(m, entries){
    var p = 'd' + m.did + '_', n = +m.nq || 1, def = m.def || {};
    var s = {kind: m.kind, n: n, picked: 0, changed: false, sq: false, sqv: '', prop: String(m.prop || ''), fields: {}};
    var sqv = m.sq ? get(entries, p + 'sq') : null;
    if (sqv) { s.sq = true; s.sqv = sqv; }
    if (m.kind === 'bundle') {
      for (var i = 0; i < n; i++) {
        var v = get(entries, p + 'b' + i);
        if (v === null || v === '') continue;
        s.picked++; s.fields['b' + i] = v;
        if (def['b' + i] == null || String(def['b' + i]) !== v) s.changed = true;
      }
    } else if (m.kind === 'opt') {
      var o = get(entries, p + 'opt');
      if (o) { s.picked = 1; s.fields.opt = o; if (s.prop !== o) s.changed = true; }
    }
    return s;
  }
  function complete(s){ return s.sq || (s.kind !== 'free' && s.picked >= s.n); }
  /* 제안 그대로 — 제안이 현 상태 유지면 그 상자가 켜진 채인 것도 제안 그대로다(decpanel.js `same`) */
  function same(s){
    if (!complete(s) || !s.prop) return false;
    if (s.sq) return s.sqv === s.prop;
    return !s.changed;
  }
  /* 글·그림이 어디로 가나(판단 15) — o: {chosen(사람이 누른 갈래|''), touched(사람이 이 결정의 보기를 만졌다)}.
     보기를 다 고르지 않았으면 「보기 대신」, 사람이 누른 갈래는 지킨다, 사람이 보기를 직접 골랐으면 「덧붙임」, 서버가 미리 고른
     제안을 손대지 않았으면 「보기 대신」(제안을 말없이 받아들이지 않는다) */
  function modeOf(s, o){
    o = o || {};
    if (!complete(s)) return 'free';
    if (o.chosen === 'free' || o.chosen === 'attach') return o.chosen;
    return o.touched ? 'attach' : 'free';
  }
  /* 보내기 이름과 잠김(판단 14·16·29) — o: {draft(글·그림이 있다), mode}. 공유 판 `decision_panel.go_label` 규칙에 「글·그림으로
     답하기」를 더했다. 서버가 처음 그린 이름(`card_go`)과 같은 글이 나와야 한다 */
  function goLabel(s, o){
    o = o || {};
    if (o.draft && o.mode === 'free') return {t: '글·그림으로 답하기', off: false};
    if (s.sq) return {t: '현 상태 유지로 답하기', off: false};
    if (s.kind === 'free') return {t: '글·그림으로 답하기', off: true};
    if (s.picked < s.n) return {t: '물음 ' + s.n + '개 중 ' + s.picked + '개 골랐다', off: true};
    var c = s.n > 1 ? ' (물음 ' + s.n + ')' : '';
    return {t: (same(s) && !o.draft ? '제안대로 답하기' : '고른 대로 답하기') + c, off: false};
  }
  /* `/decisions/<id>/answer` 에 실을 칸(token 은 부르는 쪽이 앞에 붙인다) — o: {mode, text, imgs(장 수)}. 「보기 대신」이면 글만
     (그림만이면 빈 목록 — 서버가 「(그림으로 답했다)」로 받는다), 아니면 decpanel.js `posts` 의 결정 한 건 꼴: 현 상태 유지
     `opt=<번호>&sq=1`(+`text`), 묶음 `b0..`(+`note`), 한 물음 `opt`(+`text`) */
  function fields(m, s, o){
    o = o || {};
    var t = String(o.text || '').trim(), draft = !!t || (o.imgs || 0) > 0, out = [];
    if (draft && o.mode === 'free') { if (t) out.push(['text', t]); return out; }
    if (s.sq) { out.push(['opt', s.sqv], ['sq', '1']); if (t) out.push(['text', t]); }
    else if (m.kind === 'bundle') {
      for (var i = 0; i < s.n; i++) out.push(['b' + i, s.fields['b' + i]]);
      if (t) out.push(['note', t]);
    } else if (m.kind === 'opt') { out.push(['opt', s.fields.opt]); if (t) out.push(['text', t]); }
    return out;
  }
  /* 보낼 길 — 손대지 않은 제안이고 글·그림이 없으면 `accept-proposals` 한 건(`d=<id>:<번호>`, 묶음 `d=<id>:b` — 서버가 제안을
     다시 재고 열린 결정에만 답한다, decpanel.js `posts` 와 같은 갈래), 아니면 `answer` 칸(`fields`) */
  function plan(m, s, o){
    o = o || {};
    var draft = !!String(o.text || '').trim() || (o.imgs || 0) > 0;
    if (!draft && same(s)) return {accept: true, d: m.did + ':' + (m.kind === 'bundle' ? 'b' : s.prop)};
    return {accept: false, pairs: fields(m, s, o)};
  }
  /* 「보낼 답 —」 뒤 글(판단 29, 서버 `card_send` 와 같다) — o: {heads(고른 보기 머리, 물음 차례), sqHead} */
  function sendText(s, o){
    o = o || {};
    var heads = o.heads || [];
    if (s.sq) return o.sqHead || '';
    if (s.kind === 'bundle') return s.picked < s.n ? '물음 ' + s.n + '개 중 ' + s.picked + '개 골랐다' : heads.join(' · ');
    if (s.kind === 'opt' && s.picked) return heads[0] + (s.fields.opt === s.prop ? ' (제안)' : '');
    return '고른 보기 없음';
  }
  window.esqDecCard = {pick: pick, modeOf: modeOf, goLabel: goLabel, fields: fields, plan: plan, sendText: sendText};

  /* ── 화면 ── */
  var root = document.getElementById ? document.getElementById('sessionchat') : null;
  if (!root || !root.classList || !root.classList.contains('talk')) return;
  var slotEl = root.querySelector('.sc-decslot');
  if (!slotEl) return;
  var iid = root.getAttribute('data-iid') || '';
  var midslot = root.querySelector('.sc-midslot');
  var WDB = window.WD_BASE || '';
  var KEY = 'talk:dc:' + iid, MAX_N = 20;
  var GONE = '이 결정은 다른 곳에서 이미 답했다 — 보내지 않았다';
  var card = null, open = false, fetching = false, curDid = '', qnote = false, cqUp = false, lastN = 0, stale = false;
  var D = {};   /* 결정 id → {sel, touched, mode, text, imgs, msg, failed, stopped, sending, grace, done} */

  /* 폰 자판이 화면을 줄이게(판단 36 — 안드로이드 크롬). 셸 머리의 viewport 는 모든 화면이 같아 이 화면만 여기서 덧붙인다 */
  (function(){
    var mv = document.querySelector('meta[name=viewport]'), c = mv ? mv.getAttribute('content') || '' : '';
    if (mv && c.indexOf('interactive-widget') < 0) mv.setAttribute('content', c + ',interactive-widget=resizes-content');
  })();

  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function mb(n){ return (n / 1048576).toFixed(1) + 'MB'; }
  function $(s, el){ return (el || card) ? (el || card).querySelector(s) : null; }
  function $$(s, el){ return (el || card) ? [].slice.call((el || card).querySelectorAll(s)) : []; }
  function blank(){ return {sel: null, touched: false, mode: '', text: '', imgs: [], msg: null, failed: '', stopped: false, sending: null, grace: null}; }
  function st(did){ return D[did] || (D[did] = blank()); }
  /* 끝난 결정 — 쓰던 것을 비운다(그림 주소도 푼다). gone: 다른 곳에서 이미 답해 보내지 않았다 */
  function finish(did, gone){
    var d = D[did];
    if (d && d.grace) clearInterval(d.grace.iv);
    if (d) d.imgs.forEach(function(im){ try { if (im.url) URL.revokeObjectURL(im.url); } catch (x) {} });
    var n = blank(); n.done = true; n.gone = !!gone;
    D[did] = n;
    store();
  }

  /* 탭 기억(판단 32) — 보기·갈래·글만 */
  function store(){
    var out = {};
    Object.keys(D).forEach(function(k){
      var d = D[k];
      if (d.done || (!d.sel && !d.mode && !d.text)) return;
      out[k] = {sel: d.sel, touched: d.touched, mode: d.mode, text: d.text};
    });
    try { if (Object.keys(out).length) sessionStorage.setItem(KEY, JSON.stringify(out)); else sessionStorage.removeItem(KEY); } catch (x) {}
  }
  (function(){
    var got = null;
    try { got = JSON.parse(sessionStorage.getItem(KEY) || 'null'); } catch (x) { got = null; }
    if (!got || typeof got !== 'object') return;
    Object.keys(got).forEach(function(k){
      var g = got[k] || {}, d = st(k);
      d.sel = g.sel && typeof g.sel === 'object' ? g.sel : null;
      d.touched = !!g.touched; d.mode = g.mode === 'free' || g.mode === 'attach' ? g.mode : ''; d.text = String(g.text || '');
    });
  })();

  /* 장(article) 읽기 */
  function arts(){ return $$('.dc-cards>article.dc-d'); }
  function artOf(did){ return arts().filter(function(a){ return a.getAttribute('data-did') === String(did); })[0] || null; }
  function isOpen(a){ return !!a && a.getAttribute('data-state') === 'open'; }
  function metaOf(a){
    var did = a.getAttribute('data-did'), def = {}, pre = 'd' + did + '_';
    $$('input[type=radio]', a).forEach(function(r){ if (r.defaultChecked) def[r.name.slice(pre.length)] = r.value; });
    return {did: did, kind: a.getAttribute('data-kind'), prop: a.getAttribute('data-prop') || '', sq: a.getAttribute('data-sq') || '',
            nq: +a.getAttribute('data-nq') || 1, def: def, addr: a.getAttribute('data-addr') || ''};
  }
  function entriesOf(a){ return $$('input[type=radio]', a).filter(function(r){ return r.checked; }).map(function(r){ return [r.name, r.value]; }); }
  function draftOf(d){ return !!String(d.text || '').trim() || d.imgs.length > 0; }
  function busy(d){ return !!(d.sending || d.grace); }
  function look(a){
    var m = metaOf(a), s = pick(m, entriesOf(a)), d = st(m.did), draft = draftOf(d);
    var mode = modeOf(s, {chosen: d.mode, touched: d.touched});
    return {m: m, s: s, d: d, draft: draft, mode: mode, L: goLabel(s, {draft: draft, mode: mode})};
  }
  function heads(a){
    var out = [], sqHead = '';
    $$('input[type=radio]', a).forEach(function(r){
      if (!r.checked) return;
      if (/_sq$/.test(r.name)) sqHead = r.getAttribute('data-head') || ''; else out.push(r.getAttribute('data-head') || '');
    });
    return {heads: out, sqHead: sqHead};
  }
  /* 쓰던 결정 답이 있나(판단 33) — 글·그림·올리는 중·유예 중 어느 하나 */
  function anyDraft(){
    return Object.keys(D).some(function(k){ var d = D[k]; return !d.done && isOpen(artOf(k)) && (draftOf(d) || busy(d)); });
  }
  /* 밀어 두기·되올리기는 화면을 옮기는 폼이라 올리는 중·유예 중에는 잠근다 — 떠나면 XHR 이 끊긴다 */
  function footLock(){
    var b = Object.keys(D).some(function(k){ return busy(D[k]); });
    $$('.dc-foot button').forEach(function(x){
      x.disabled = b;
      if (b) x.title = '보내는 중인 답이 있다 — 끝난 뒤에 누른다'; else x.removeAttribute('title');
    });
  }

  /* 서버가 그린 카드에 기억한 보기를 되얹는다 — 기억한 값이 이 장의 라디오에 다 맞을 때만 */
  function restore(){
    arts().forEach(function(a){
      var d = D[a.getAttribute('data-did')];
      if (!d || !d.sel || !isOpen(a)) return;
      var rs = $$('input[type=radio]', a), names = Object.keys(d.sel);
      var ok = names.every(function(n){ return rs.some(function(r){ return r.name === n && r.value === d.sel[n]; }); });
      if (!ok) return;
      rs.forEach(function(r){ r.checked = d.sel[r.name] === r.value; });
    });
  }
  function keepSel(a){
    var d = st(a.getAttribute('data-did')), sel = {};
    entriesOf(a).forEach(function(kv){ sel[kv[0]] = kv[1]; });
    d.sel = sel;
  }

  /* ── 그리기 ── */
  function cur(){ return artOf(curDid); }
  function head(){
    var all = arts(), i = all.indexOf(cur()), n = all.length, left = all.filter(isOpen).length, done = n - left;
    var bi = $('.dc-i'), bn = $('.dc-n'), dl = $('.dc-left'), dd = $('.dc-pg .dc-done'), pg = $('.dc-pg'), dn = $('.dc-pg .done');
    if (bi) bi.textContent = String(i + 1);
    if (bn) bn.textContent = String(n);
    if (dl) dl.textContent = String(left);
    if (dd) dd.textContent = String(done);
    if (dn) dn.hidden = !done;
    if (pg) pg.hidden = n < 2;
    var pv = $('[data-dc-pg="-1"]'), nx = $('[data-dc-pg="1"]');
    if (pv) pv.disabled = i <= 0;
    if (nx) nx.disabled = i >= n - 1;
  }
  function show(did){
    curDid = String(did);
    arts().forEach(function(a){ a.hidden = a.getAttribute('data-did') !== curDid; });
    var c = $('.dc-cards');
    if (c) c.scrollTop = 0;
    drawer(false);
    var ta = $('[data-dc-text]');
    if (ta) { ta.value = st(curDid).text || ''; grow(ta); }
    head();
    paint();
  }
  function grow(ta){ ta.style.height = 'auto'; ta.style.height = Math.min(112, Math.max(36, ta.scrollHeight)) + 'px'; }
  function drawer(on){
    var dw = $('.dc-drawer'), pl = $('[data-dc-plus]');
    if (!dw || !pl) return;
    dw.hidden = !on;
    pl.setAttribute('aria-expanded', on ? 'true' : 'false');
    var ic = pl.querySelector('.msr');
    if (ic) ic.textContent = on ? 'close' : 'add';
  }
  function setHtml(el, html){ if (el && el.innerHTML !== html) el.innerHTML = html; }
  function msgHtml(kind, ic, t){ return '<p class="dc-note ' + kind + '" role="' + (kind === 'bad' ? 'alert' : 'status') + '">' + ic + '<span>' + esc(t) + '</span></p>'; }
  /* 지금 장의 답 칸 — 알림·고른 그림·막대·유예·「보낼 답」·갈래·답 줄·까닭 */
  function paint(){
    var a = cur(), ans = $('.dc-ans');
    if (!ans) return;
    footLock();
    if (!isOpen(a)) {
      var dg = a ? D[a.getAttribute('data-did')] : null;
      ans.hidden = !(dg && dg.gone);
      ans.classList.toggle('dc-goneonly', !ans.hidden);
      if (!ans.hidden) setHtml($('[data-dc-msg]'), msgHtml('warn', icon('info'), GONE));
      return;
    }
    ans.hidden = false;
    ans.classList.remove('dc-goneonly');
    var k = look(a), d = k.d, m = k.m, addr = m.addr, n = d.imgs.length;
    var lock = busy(d);
    $$('input[type=radio]', a).forEach(function(r){ r.disabled = lock; });
    var qn = $('[data-dc-qnote]');
    if (qn) qn.hidden = !(qnote && cqUp);
    /* 알림 줄 — 실패(판단 21)·멈춤·그림 아닌 파일 */
    var msg = '';
    if (d.failed) msg += msgHtml('bad', icon('warning'), '보내지 못했다 — ' + d.failed + '. ' + (n
      ? '답도 그림도 나가지 않았다. 고른 그림 ' + n + '장과 글은 그대로 있다 — 보내기 단추로 다시 보낸다'
      : '답이 나가지 않았다. 고른 보기와 글은 그대로 있다 — 보내기 단추로 다시 보낸다'));
    else if (d.stopped) msg += msgHtml('info', icon('info'), '올리기를 멈췄다 — 답도 그림도 나가지 않았다(올리던 것은 관제소가 버린다). 고른 그림과 글은 그대로 있다');
    if (d.msg) msg += msgHtml('warn', icon('warning'), d.msg);
    setHtml($('[data-dc-msg]'), d.grace ? '' : msg);
    /* 고른 그림(판단 20) */
    var tray = $('[data-dc-tray]');
    if (tray) {
      tray.hidden = !n || !!d.grace;
      tray.classList.toggle('dc-sending', !!d.sending);
      var total = d.imgs.reduce(function(t, im){ return t + (im.file.size || 0); }, 0);
      setHtml($('[data-dc-cap]'), '<b class="num">' + n + ' / ' + MAX_N + '장</b> · <span class="num">' + mb(total) + '</span>'
        + (n >= 2 && !d.sending ? ' · <button type="button" class="dc-clear" data-dc-clear>모두 빼기</button>' : ''));
      tiles(d);
    }
    /* 막대(판단 21) */
    var prog = $('[data-dc-prog]');
    if (prog) {
      prog.hidden = !d.sending;
      if (d.sending) progress(d);
    }
    /* 유예(판단 17) — 답 줄 자리에 선다 */
    var gr = $('[data-dc-grace]');
    if (gr) {
      gr.hidden = !d.grace;
      /* 시간이 다 되어 보내는 중이면 되돌리기를 걷는다 — 이미 나간 답을 되돌리는 척하지 않는다 */
      if (d.grace) setHtml(gr, d.grace.sent ? icon('schedule') + '<span class="t"><b>' + esc(d.grace.how) + '</b> 답함 · 보내는 중</span>'
        : icon('schedule') + '<span class="t"><b>' + esc(d.grace.how) + '</b> 답함 · <b class="num dc-left-s">'
        + left(d.grace) + '</b>초 뒤 보낸다</span><button type="button" class="btn ghost" data-dc-undo>되돌리기</button>');
    }
    var row = $('.dc-row'), sendP = $('[data-dc-send]'), seg = $('[data-dc-seg]'), why = $('[data-dc-why]');
    [row, sendP].forEach(function(el){ if (el) el.hidden = !!d.grace; });
    /* 「보낼 답」 줄과 두 갈래(판단 15) */
    var h = heads(a);
    if (sendP) setHtml(sendP, '결정 <span class="num dc-addr">' + esc(addr) + '</span> 에 보낼 답 —'
      + (k.draft ? '' : ' <b>' + esc(sendText(k.s, h)) + '</b>'));
    if (seg) {
      seg.hidden = !k.draft || !!d.grace;
      var fb = seg.querySelector('[data-mode=free]'), ab = seg.querySelector('[data-mode=attach]'), can = complete(k.s);
      var ah = k.s.sq ? h.sqHead : k.m.kind === 'bundle' ? '고른 조합' : h.heads[0] || '';
      if (fb) { fb.setAttribute('aria-checked', k.mode === 'free' ? 'true' : 'false'); fb.disabled = lock; }
      if (ab) {
        ab.setAttribute('aria-checked', k.mode === 'attach' ? 'true' : 'false');
        ab.disabled = lock || !can;
        setHtml(ab, '<span>' + esc(can ? '덧붙임 — 「' + ah + '」' : '보기를 고르면 덧붙일 수 있다') + '</span>');
      }
      seg.setAttribute('aria-label', '결정 ' + addr + ' 에 이 글·그림을 어떻게 보내나');
    }
    /* 답 줄 */
    var ta = $('[data-dc-text]'), plus = $('[data-dc-plus]'), go = $('[data-dc-go]');
    if (ta) {
      var place = '결정 ' + addr + ' 에 답할 글';
      if (ta.placeholder !== place) { ta.placeholder = place; ta.setAttribute('aria-label', place); }
      ta.readOnly = !!d.sending;
    }
    if (plus) plus.disabled = lock;
    if (go) {
      var lab = d.sending ? '보내는 중' : (d.failed ? '다시 보내기 — ' : '') + k.L.t;
      go.disabled = lock || k.L.off;
      go.setAttribute('aria-label', lab); go.title = lab;
      if (d.sending) go.setAttribute('aria-busy', 'true'); else go.removeAttribute('aria-busy');
      setHtml(go, d.sending ? '<span class="msr dc-spin" aria-hidden="true">progress_activity</span>' : d.failed ? icon('refresh') : icon('send'));
    }
    if (why) {
      why.hidden = !k.L.off || lock;
      why.textContent = m.kind === 'bundle' ? '물음마다 하나씩 고르거나, 글·그림만 써서 보낸다' : '보기를 하나 고르거나, 글·그림만 써서 보낸다';
    }
    if (lock) drawer(false);
  }
  function tiles(d){
    var box = $('[data-dc-tiles]');
    if (!box) return;
    var have = [].slice.call(box.children).map(function(t){ return t._im; });
    if (have.length === d.imgs.length && have.every(function(im, i){ return im === d.imgs[i]; })) return;
    box.textContent = '';
    d.imgs.forEach(function(im, i){
      var t = document.createElement('div');
      t.className = 'dc-pic' + (im.fresh ? ' new' : '');
      t._im = im; im.fresh = false;
      t.title = im.file.name || '';
      t.innerHTML = '<span class="ph"><img alt="' + esc(im.file.name || '') + '" src="' + esc(im.url) + '"></span>'
        + '<button type="button" class="x" data-dc-x="' + i + '" aria-label="이 그림 빼기: ' + esc(im.file.name || '') + '" title="이 그림 빼기">'
        + '<span class="dot">' + icon('close') + '</span></button>';
      /* HEIC 처럼 미리보기를 못 그리는 그림은 칸에 그림 아이콘만(형식 알림 줄은 판 2) */
      var img = t.querySelector('img');
      img.addEventListener('error', function(){ var ph = t.querySelector('.ph'); if (ph) ph.innerHTML = '<span class="np">' + icon('image') + '</span>'; });
      box.appendChild(t);
    });
  }
  function progress(d){
    var prog = $('[data-dc-prog]');
    if (!prog || !d.sending) return;
    var total = d.sending.total || 1, p = Math.min(100, Math.round(d.sending.loaded / total * 100));
    var bar = prog.querySelector('.bar i'), txt = prog.querySelector('.t');
    if (!bar) {
      prog.innerHTML = '<span class="t"></span><span class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-label="올린 양"><i></i></span>'
        + '<button type="button" class="btn ghost" data-dc-abort title="올리기를 멈춘다 — 답도 그림도 나가지 않고 고른 그림은 남는다">그만</button>';
      bar = prog.querySelector('.bar i'); txt = prog.querySelector('.t');
    }
    txt.innerHTML = '<b>' + d.imgs.length + '장</b> 올리는 중 <span class="num">' + mb(d.sending.loaded) + ' / ' + mb(total) + '</span>';
    bar.style.width = p + '%';
    prog.querySelector('.bar').setAttribute('aria-valuenow', String(p));
  }
  function left(g){ return Math.max(0, Math.ceil((g.until - Date.now()) / 1000)); }

  /* 머리 띠(판단 28) — 「남은 결정 n건 · m건 중 k건 답함」. 카드가 펴지면 숨는다(CSS `.dc-on`) */
  function band(){
    var b = root.querySelector('a.tk-dec');
    if (!b) return;
    var all = card ? arts() : [], n = all.filter(isOpen).length, done = all.length - n;
    b.hidden = !n;
    b.setAttribute('aria-expanded', open ? 'true' : 'false');
    var dn = b.querySelector('.tk-decn'), dd = b.querySelector('.tk-decd');
    if (dn && dn.firstChild && dn.firstChild.nodeType === 3) dn.firstChild.nodeValue = '남은 결정 ' + n + '건';
    if (dd) dd.textContent = done ? ' · ' + all.length + '건 중 ' + done + '건 답함' : '';
  }
  function clearHash(){
    try { if (/^#dec(-\d+)?$/.test(location.hash)) history.replaceState(history.state, '', location.pathname + location.search); } catch (x) {}
  }

  /* ── 펴기·접기(판단 9·10·45) ── */
  function adopt(html){
    /* 새 카드를 칸에 — 쓰던 글은 D 에 이미 있다. 그려 둔 카드가 있으면 머리와 장만 갈고 답 칸(글 칸·[+] 서랍의 파일 입력)은
       그대로 둔다: 폰은 사진·카메라 고르기 창을 여는 동안 화면을 숨김으로 알리고, 그때 입력 칸이 떨어지면 고른 사진을 잃는다 */
    var tpl = document.createElement('template');
    tpl.innerHTML = String(html);
    var nc = tpl.content.querySelector('section.dc');
    if (!nc) return false;
    var ans = card && card.isConnected ? card.querySelector('.dc-ans') : null;
    if (ans) {
      ['.dc-head', '.dc-cards'].forEach(function(sel){
        var o = card.querySelector(sel), n = nc.querySelector(sel);
        if (o && n) o.parentNode.replaceChild(n, o);
      });
      [].forEach.call(nc.attributes, function(at){ if (at.name !== 'hidden') card.setAttribute(at.name, at.value); });
      var tk = card.querySelector('input[name=token]'), nt = nc.querySelector('input[name=token]');
      if (tk && nt) tk.value = nt.value;
    } else {
      slotEl.textContent = '';
      slotEl.appendChild(nc);
      card = nc;
    }
    lastN = arts().length;
    restore();
    /* 새 장들은 서버가 고른 첫 열린 결정만 보인다 — 보던 장이 아직 있으면 그 장을 보인 채로 둔다 */
    if (curDid && artOf(curDid)) arts().forEach(function(a){ a.hidden = a.getAttribute('data-did') !== curDid; });
    return true;
  }
  function firstOpen(after){
    var all = arts(), i, start = 0;
    if (after) { var at = all.map(function(a){ return a.getAttribute('data-did'); }).indexOf(String(after)); start = at + 1; }
    for (i = start; i < all.length; i++) if (isOpen(all[i])) return all[i].getAttribute('data-did');
    for (i = 0; i < all.length; i++) if (isOpen(all[i])) return all[i].getAttribute('data-did');
    return '';
  }
  function pickDid(want){
    var a = want ? artOf(want) : null;
    if (a) return want;
    return curDid && isOpen(artOf(curDid)) ? curDid : firstOpen('');
  }
  function unfold(focus){
    if (!card) return;
    open = true;
    card.hidden = false;
    root.classList.add('dc-on');
    band();
    var ta = $('[data-dc-text]');
    if (ta) grow(ta);
    paint();
    if (focus) { var f = $('[data-dc-fold]'); if (f && f.focus) f.focus(); }
  }
  function fold(focus){
    var ta = $('[data-dc-text]');
    if (ta && curDid) st(curDid).text = ta.value;
    open = false; qnote = false;
    if (card) card.hidden = true;
    root.classList.remove('dc-on');
    drawer(false);
    band();
    clearHash();
    if (focus) { var b = root.querySelector('a.tk-dec'); if (b && !b.hidden && b.focus) b.focus(); }
  }
  /* 다 답했다(판단 17) — 카드를 접고 「결정 n건 답함」 한 줄. 「다음 결정」은 판 2 */
  function allDone(n, word, note){
    fold(false);
    card = null;
    var w = word === '세션이 답을 기다린다' ? '산 세션에 전했다' : word;
    slotEl.innerHTML = '<p class="dc-doneline" role="status">' + icon('check_circle') + '<span class="t">결정 ' + n + '건 답함'
      + (w ? ' — ' + esc(w) : '') + (note ? '<span class="dc-dnote">' + esc(note) + '</span>' : '') + '</span>'
      + '<a href="' + esc(WDB + '/decisions') + '">결정 목록</a></p>';
    band();
  }
  function src(){ return (card && card.getAttribute('data-src')) || (WDB + '/issues/' + iid + '/talk/deccard'); }
  /* 조각을 다시 받아 칸을 바꾼다 — then(있음 true|없음 false|받지 못함 null) */
  function refetch(then, note){
    var n = lastN, word = card ? card.getAttribute('data-word') || '' : '';
    fetching = true;
    fetch(src(), {credentials: 'same-origin'}).then(function(r){
      if (!r.ok) throw new Error(String(r.status));
      return r.text();
    }).then(function(html){
      fetching = false;
      if (!String(html).trim()) {
        if (n) allDone(n, word, note); else { slotEl.textContent = ''; card = null; fold(false); }
        then(false);
        return;
      }
      then(adopt(html));
    }).catch(function(){ fetching = false; then(null); });
  }
  /* 연다 — want: 결정 id(`#dec-<id>`·흐름 줄) 또는 ''(첫 열린 결정), explicit: 사람이 눌렀다(질문 카드가 있으면 알림 줄) */
  function openCard(want, explicit){
    if (fetching) return;
    refetch(function(ok){
      if (ok === false) return;
      if (ok === null && !card) return;           /* 못 받았고 그려 둔 카드도 없다 */
      var did = pickDid(want);
      if (!did) { allDone(lastN, card ? card.getAttribute('data-word') || '' : ''); return; }
      show(did);
      /* 질문 카드가 서 있으면 질문 카드가 먼저(판단 10) — 주소로 온 것은 띠로 두고, 사람이 누른 것은 펴되 알림 줄을 단다 */
      if (cqUp && !explicit && !anyDraft()) { band(); return; }
      if (cqUp) qnote = true;
      unfold(explicit);
    });
  }
  function hashDid(){
    var m = /^#dec(?:-(\d+))?$/.exec(location.hash || '');
    return m ? {did: m[1] || ''} : null;
  }

  /* ── 그림 더하기(판단 22) ── */
  function add(list){
    var a = cur();
    if (!isOpen(a)) return;
    var d = st(curDid);
    if (busy(d)) return;
    var others = [];
    [].forEach.call(list || [], function(f){
      if (/^image\//.test(f.type || '') || /\.(heic|heif)$/i.test(f.name || '')) {
        var url = '';
        try { url = URL.createObjectURL(f); } catch (x) { url = ''; }
        d.imgs.push({file: f, url: url, fresh: true});
      } else others.push(f.name || '이름 없음');
    });
    d.msg = others.length ? '그림이 아닌 파일 ' + others.length + '개(' + others.join(', ') + ')는 빼 두었다 — 답에는 그림만 붙는다' : null;
    d.failed = ''; d.stopped = false;
    drawer(false);
    paint();
    var tr = $('[data-dc-tiles]');
    if (tr) tr.scrollLeft = tr.scrollWidth;
  }
  function drop(d, i){
    var im = d.imgs.splice(i, 1)[0];
    try { if (im && im.url) URL.revokeObjectURL(im.url); } catch (x) {}
  }

  /* ── 보내기(판단 17·21·43) ── */
  function answerUrl(did){ return WDB + '/decisions/' + did + '/answer'; }
  function landed(url){
    try { return new URL(url, location.href).pathname.replace(/\/+$/, '') === WDB + '/decisions'; } catch (x) { return false; }
  }
  /* 오류 본문 → 까닭 글. 서버 `_page` 는 카드 하나(`.card`)에, `handle_answer` 의 거절은 맨 글이다 */
  function causeOf(status, text){
    var t = '';
    try {
      var doc = new DOMParser().parseFromString(String(text || ''), 'text/html'), c = doc.querySelector('.card');
      if (c) t = c.textContent;
      else if (doc.body && !doc.body.firstElementChild) t = doc.body.textContent;
    } catch (x) { t = ''; }
    t = String(t || '').replace(/\s+/g, ' ').trim();
    if (t.length > 200) t = t.slice(0, 199) + '…';
    return t || '서버가 받지 않았다(' + status + ')';
  }
  function token(){ var t = card ? card.querySelector('input[name=token]') : null; return t ? t.value : ''; }
  function send(){
    var a = cur();
    if (!isOpen(a)) return;
    var k = look(a), d = k.d;
    if (d.done || busy(d) || k.L.off) return;      /* 받아진 결정은 다시 보내지 않는다(Ctrl+Enter 도 여기로 온다) */
    var ta = $('[data-dc-text]');
    if (ta) d.text = ta.value;
    var p = plan(k.m, k.s, {mode: k.mode, text: d.text, imgs: d.imgs.length});
    var job = {accept: p.accept, url: p.accept ? acceptUrl() : answerUrl(k.m.did),
               pairs: [['token', token()]].concat(p.accept ? [['d', p.d]] : p.pairs)};
    d.failed = ''; d.stopped = false; d.msg = null;
    if (d.imgs.length) upload(k.m.did, d, job);
    else grace(k.m.did, d, job, k.L.t.replace(/ ?답하기.*$/, ''));
    paint();
  }
  function base(){ return WDB + '/issues/' + iid; }
  function acceptUrl(){ return base() + '/decisions/accept-proposals'; }
  /* 보내기 바로 앞 — 조각을 다시 받아 그 결정이 아직 열려 있나 본다. `handle_answer` 는 열린 결정인지 보지 않아, 오래 펴 둔
     카드가 다른 곳(정보 면·기본값 자동 답)에서 이미 답한 결정을 덮어쓸 수 있다. then(열림 true|아님 false|못 받음 null, 조각) */
  function check(did, then){
    fetch(src(), {credentials: 'same-origin'}).then(function(r){
      if (!r.ok) throw new Error(String(r.status));
      return r.text();
    }).then(function(html){
      var tpl = document.createElement('template');
      tpl.innerHTML = String(html);
      var a = tpl.content.querySelector('article.dc-d[data-did="' + did + '"]');
      then(!!a && a.getAttribute('data-state') === 'open', html);
    }).catch(function(){ then(null, null); });   /* 못 재면 보낸다 — 연결이 끊겼으면 보내기도 끊김으로 실패한다 */
  }
  /* 다른 곳에서 이미 답했다 — 보내지 않고 그 장에 알림 줄. 다시 받은 조각으로 카드를 고친다(열린 결정이 없으면 한 줄) */
  function goneAway(did, html){
    finish(did, true);
    var after = function(ok){ if (ok === true) { head(); band(); paint(); } };
    if (html === null || html === undefined) { refetch(after, GONE); return; }
    if (!String(html).trim()) { allDone(lastN, card ? card.getAttribute('data-word') || '' : '', GONE); return; }
    after(adopt(html));
  }
  /* 그림 없는 답 — 10초 되돌리기. 넘기거나 접어도 그 결정에서 돈다 */
  function grace(did, d, job, how){
    var secs = +(card && card.getAttribute('data-grace')) || 10;
    var g = d.grace = {until: Date.now() + secs * 1000, job: job, how: how, iv: 0};
    g.iv = setInterval(function(){
      if (d.grace !== g) { clearInterval(g.iv); return; }
      if (Date.now() >= g.until) { clearInterval(g.iv); post(did, d, g); return; }
      if (curDid === did) { var el = $('.dc-left-s'); if (el) el.textContent = String(left(g)); }
    }, 250);
  }
  function undo(did){
    var d = st(did), g = d.grace;
    if (!g || g.sent) return;
    clearInterval(g.iv); d.grace = null;
    if (curDid === did) paint();
  }
  function post(did, d, g){
    g.sent = true;
    if (curDid === did) paint();
    check(did, function(ok, html){
      if (d.grace !== g) return;
      if (ok === false) { goneAway(did, html); return; }
      if (g.job.accept) { proposals(did, d, g); return; }
      var ac = window.AbortController ? new AbortController() : null;
      fetch(g.job.url, {method: 'POST', credentials: 'same-origin', body: new URLSearchParams(g.job.pairs), redirect: 'follow',
                        signal: ac ? ac.signal : undefined}).then(function(r){
        if (r.redirected && r.ok && landed(r.url)) { if (ac) ac.abort(); accepted(did); return; }
        return r.text().then(function(t){ failed(did, causeOf(r.status, t)); });
      }, function(){ if (d.grace === g) failed(did, '연결이 끊겼다'); });
    });
  }
  /* 손대지 않은 제안 — `accept-proposals` 를 JSON 으로(결정별 성패). 「이미 답했다」면 다른 곳에서 답한 것이다 */
  function proposals(did, d, g){
    fetch(g.job.url, {method: 'POST', credentials: 'same-origin', body: new URLSearchParams(g.job.pairs),
                      headers: {'Accept': 'application/json'}}).then(function(r){
      return r.json().then(function(j){
        if (r.ok && (j.ok || []).indexOf(+did) >= 0) { accepted(did); return; }
        var f = (j.fail || []).filter(function(x){ return String(x.id) === String(did); })[0];
        if (f && f.why === '이미 답했다') { goneAway(did, null); return; }
        failed(did, (f && f.why) || j.error || '서버가 받지 않았다(' + r.status + ')');
      });
    }).catch(function(){ if (d.grace === g) failed(did, '연결이 끊겼다'); });
  }
  /* 떠날 때 — 유예 중인 답을 beacon 으로 바로(swipe.js `leave` 와 같다). 열렸나 미리 잴 수 없어 그대로 보내고(손대지 않은
     제안은 `accept-proposals` 라 서버가 열린 결정에만 답한다), 답을 못 받으니 보낸 것으로 친다. 카드는 여기서 다시 받지 않는다 —
     폰의 사진 고르기 창도 화면 숨김으로 오니, 돌아와 보일 때 다시 받는다(`stale`) */
  function leave(){
    Object.keys(D).forEach(function(did){
      var d = D[did], g = d.grace;
      if (!g || g.sent) return;
      clearInterval(g.iv); g.sent = true;
      var ok = false, body = new URLSearchParams(g.job.pairs);
      try { ok = !!(navigator.sendBeacon && navigator.sendBeacon(g.job.url, body)); } catch (x) { ok = false; }
      if (!ok) { try { fetch(g.job.url, {method: 'POST', credentials: 'same-origin', body: body, keepalive: true}); } catch (x) {} }
      finish(did, false);
      var a = artOf(did);
      if (a) a.setAttribute('data-state', 'answered');
      stale = true;
    });
  }
  /* 돌아와 보이면 — 떠날 때 보낸 것이 있으면 카드를 다시 받아 다음 열린 결정으로 */
  function refresh(){
    stale = false;
    if (fetching || !card) return;
    refetch(function(ok){
      if (ok !== true) return;
      var next = isOpen(artOf(curDid)) ? curDid : firstOpen(curDid);
      if (!next) { allDone(lastN, card.getAttribute('data-word') || ''); return; }
      show(next);
      band();
    });
  }
  document.addEventListener('visibilitychange', function(){
    if (document.visibilityState === 'hidden') leave(); else if (stale) refresh();
  });
  window.addEventListener('pagehide', leave);
  /* 이 화면을 떠나는 링크·폼은 문서가 살아 있을 때 보낸다 — pagehide 의 beacon 은 잃을 수 있다(swipe.js `leaves` 와 같은 판정) */
  window.addEventListener('click', function(e){
    if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var x = e.target && e.target.closest ? e.target.closest('a[href]') : null, h = x ? x.getAttribute('href') : '';
    if (!x || !h || h.charAt(0) === '#' || x.hasAttribute('download') || (x.target && x.target !== '_self')) return;
    try { var u = new URL(x.href, location.href); if (u.protocol !== 'https:' && u.protocol !== 'http:') return;
      if (u.origin === location.origin && u.pathname === location.pathname && u.search === location.search && u.hash) return; } catch (y) { return; }
    leave();
  });
  window.addEventListener('submit', function(e){ if (!e.defaultPrevented) leave(); });

  /* 그림 답 — XHR multipart. 받아짐: 머리를 받았을 때 200 이고 302 를 따라 결정 화면에 닿았다(판단 43) → 본문은 끊는다 */
  function upload(did, d, job){
    var total = d.imgs.reduce(function(t, im){ return t + (im.file.size || 0); }, 0);
    var s = d.sending = {xhr: null, loaded: 0, total: total, end: ''};
    check(did, function(ok, html){
      if (d.sending !== s || s.end) return;        /* 재는 동안 [그만] */
      if (ok === false) { d.sending = null; goneAway(did, html); return; }
      xhrSend(did, d, job, s);
    });
  }
  function xhrSend(did, d, job, s){
    var fd = new FormData(), total = s.total;
    job.pairs.forEach(function(kv){ fd.append(kv[0], kv[1]); });
    d.imgs.forEach(function(im){ fd.append('img', im.file, im.file.name || 'image.png'); });
    var x = s.xhr = new XMLHttpRequest();
    x.open('POST', job.url);
    x.upload.onprogress = function(e){
      if (d.sending !== s) return;
      s.loaded = e.lengthComputable ? Math.min(total, e.loaded * total / Math.max(1, e.total)) : s.loaded;
      if (curDid === did) progress(d);
    };
    x.onreadystatechange = function(){
      if (d.sending !== s || x.readyState < 2) return;
      if (x.status === 200 && x.responseURL && landed(x.responseURL)) { s.end = 'ok'; x.abort(); accepted(did); return; }
      if (x.readyState === 4 && !s.end) { s.end = 'bad'; failed(did, x.status ? causeOf(x.status, x.responseText) : '연결이 끊겼다'); }
    };
    x.onerror = function(){ if (d.sending === s && !s.end) { s.end = 'bad'; failed(did, '연결이 끊겼다'); } };
    x.onabort = function(){ if (d.sending === s && !s.end) stop(did); };
    x.send(fd);
  }
  /* [그만] — 끝 표식을 먼저 단다: `abort()` 는 'abort' 앞에 readyState 4(status 0) 를 한 번 더 알려 끊김으로 읽힌다 */
  function stop(did){
    var d = st(did), s = d.sending;
    if (!s) return;
    if (!s.end) s.end = 'stop';
    d.sending = null; d.stopped = true;
    try { if (s.xhr) s.xhr.abort(); } catch (x) {}
    if (curDid === did) paint(); else footLock();
  }
  function failed(did, why){
    var d = st(did);
    if (d.grace) { clearInterval(d.grace.iv); d.grace = null; }
    d.sending = null; d.failed = why;
    if (curDid === did) paint(); else footLock();
  }
  /* 받아졌다 — 그 결정의 쓰던 것을 비우고 카드를 다시 받아 다음 열린 결정으로. 다 답했으면 접고 한 줄 */
  function accepted(did){
    finish(did, false);
    var wasCur = curDid === String(did), ta = $('[data-dc-text]');
    if (ta && curDid && !wasCur) st(curDid).text = ta.value;
    refetch(function(ok){
      if (ok === false) return;
      if (ok === null) {
        /* 다시 받지 못했다 — 서버는 받았으니 그 장을 답함으로 두고(「보내는 중」에 멈춰 있지 않게) 다음 열린 결정으로 */
        var a = artOf(did);
        if (a) a.setAttribute('data-state', 'answered');
        if (!card) return;
      }
      var next = wasCur ? firstOpen(did) : pickDid(curDid);
      if (!next) { allDone(lastN, card.getAttribute('data-word') || ''); return; }
      show(next);
      if (open) unfold(false); else band();
    });
  }

  /* ── 손잡이 ── */
  document.addEventListener('click', function(e){
    var t = e.target, b;
    if (!t || !t.closest) return;
    /* 여는 길 — 띠(`#dec`)·흐름 「결정 카드에서 답하기」(`#dec-<id>`) */
    if ((b = t.closest('a[data-dec]')) && root.contains(b)) {
      e.preventDefault();
      openCard(b.getAttribute('data-dec') || '', true);
      return;
    }
    if (!card || !card.contains(t)) return;
    if ((b = t.closest('[data-dc-fold]'))) { fold(true); return; }
    if ((b = t.closest('[data-dc-pg]'))) {
      var all = arts(), i = all.indexOf(cur()) + (+b.getAttribute('data-dc-pg'));
      if (i < 0 || i >= all.length) return;
      var ta = $('[data-dc-text]');
      if (ta && curDid) st(curDid).text = ta.value;
      show(all[i].getAttribute('data-did'));
      return;
    }
    if ((b = t.closest('[data-mode]')) && !b.disabled) { st(curDid).mode = b.getAttribute('data-mode'); store(); paint(); return; }
    if ((b = t.closest('[data-dc-plus]'))) { var dw = $('.dc-drawer'); drawer(!!(dw && dw.hidden)); return; }
    if ((b = t.closest('[data-dc-x]'))) {
      var d = st(curDid);
      if (d.sending) return;
      drop(d, +b.getAttribute('data-dc-x')); d.msg = null; paint();
      return;
    }
    if ((b = t.closest('[data-dc-clear]'))) {
      var dc = st(curDid);
      while (dc.imgs.length) drop(dc, 0);
      dc.msg = null; paint();
      return;
    }
    if ((b = t.closest('[data-dc-abort]'))) { stop(curDid); return; }
    if ((b = t.closest('[data-dc-undo]'))) { undo(curDid); return; }
    if ((b = t.closest('[data-dc-go]'))) { send(); return; }
  });
  document.addEventListener('change', function(e){
    var t = e.target;
    if (!card || !t || !card.contains(t)) return;
    if (t.matches('input[data-dc-pick]')) { add(t.files); t.value = ''; return; }
    if (t.matches('.dc-opt input[type=radio]')) {
      var a = t.closest('article.dc-d');
      if (!a) return;
      /* 현 상태 유지는 따로 고르는 상자라 — 켜면 다른 물음을 비우고, 다른 보기를 켜면 현 상태 유지를 끈다 */
      var sq = /_sq$/.test(t.name);
      $$('input[type=radio]', a).forEach(function(r){ if (r !== t && r.checked && (sq || /_sq$/.test(r.name))) r.checked = false; });
      var d = st(a.getAttribute('data-did'));
      d.touched = true;
      keepSel(a); store(); paint();
    }
  });
  document.addEventListener('input', function(e){
    var t = e.target;
    if (!card || !t || !t.matches || !t.matches('[data-dc-text]') || !card.contains(t)) return;
    var d = st(curDid);
    d.text = t.value;
    grow(t); store(); paint();
  });
  document.addEventListener('paste', function(e){
    var t = e.target;
    if (!card || !open || !t || !card.contains(t)) return;
    var cd = e.clipboardData;
    if (!cd || !cd.files || !cd.files.length) return;
    add(cd.files);
    if (!cd.getData('text/plain')) e.preventDefault();
  });
  /* Ctrl+Enter 보내기 · Esc 접기(서랍이 열려 있으면 서랍 먼저). 잡기 단계 — 셸 키(keys.js·kbdbase.js)보다 먼저 */
  document.addEventListener('keydown', function(e){
    if (!open || !card || e.isComposing) return;
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && e.target && e.target.matches && e.target.matches('[data-dc-text]')) {
      e.preventDefault(); e.stopPropagation(); send(); return;
    }
    if (e.key !== 'Escape' || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
    if (document.querySelector('dialog[open]')) return;     /* 그림 덮개·시트가 먼저 */
    var dw = $('.dc-drawer');
    e.preventDefault(); e.stopPropagation();
    if (dw && !dw.hidden) { drawer(false); var p = $('[data-dc-plus]'); if (p && p.focus) p.focus(); return; }
    fold(true);
  }, true);
  /* 질문 카드(판단 33) — 서면: 쓰던 결정 답이 없으면 카드를 접고(질문 카드가 먼저), 있으면 카드를 두고 알림 줄 */
  function watchCq(){
    var up = !!(midslot && midslot.querySelector('.cq'));
    if (up === cqUp) return;
    cqUp = up;
    if (up && open) { if (anyDraft()) qnote = true; else { fold(false); return; } }
    if (!up) qnote = false;
    if (open) paint();
  }
  if (midslot && window.MutationObserver) new MutationObserver(watchCq).observe(midslot, {childList: true, subtree: true});
  window.addEventListener('hashchange', function(){ var h = hashDid(); if (h) openCard(h.did, false); });

  /* 처음 — 페이지가 그린 카드를 잡고, `#dec`·`#dec-<id>` 로 왔으면 편다 */
  card = slotEl.querySelector('section.dc');
  if (card) { lastN = arts().length; restore(); curDid = pickDid(''); }
  watchCq();
  var h0 = hashDid();
  if (h0) openCard(h0.did, false);
})();
