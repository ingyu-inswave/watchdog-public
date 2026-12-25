(function(){
  /* 보낸 답의 10초를 셸이 이어 센다(이슈 #20683) — 폰 단계 껍데기와 데스크톱 셸 문서만 싣는다. 답을 누른 칸 문서는 탭을 옮기면 가려지거나
     걷히니, 떠나기 전에 유예 중인 답을 `window.wdHold` 로 건넨다(대화 카드 web/deccard.js, 행 판 web/swipe.js `defer` 의 `o.hand`, 결정 화면
     web/decide.js). 칸 문서는 `esqDecSend.hold()`(web/decsend.js)로 이것을 찾는다.

       put({iid, dids, addrs, how, posts:[{action, data, dids}], until, sigs, pics?})   맡았으면 true. false 면 부른 쪽이 지금처럼 beacon 으로 보낸다.
                    addrs 는 dids 와 같은 차례의 「<이슈>.<차례>」, posts 의 dids 는 그 요청에 실린 결정들(없으면 전부로 친다). sigs 는
                    dids 와 같은 차례의 「보낼 때의 초안」(`draft.sig`), pics 는 그 파일 표 — 그 뒤에 다른 창이 고친 초안은 받아져도 안 지운다(`draft.newer`)
       take(dids)   든 결정이 모두 dids 안에 있으면 받은 것을 그대로 내주고 더 세지 않는다. 이미 나가는 중이면 null
       answers(이슈)   들고 있거나 보내는 중인 답들 [{did, addr, sig, sending, fields}] — 행 판과 결정 화면이 나가는 중인 답을 그대로 보인다.
                    fields 는 요청의 칸에서 `d<결정>_` 을 뗀 것, 제안대로 보낸 것은 {prop: 제안 값}
       has(did)     들고 있거나 보내는 중인가 · sending(did) 보내는 중인가
       clear(dids)  그 결정의 알림을 걷는다 — 칸 안에서 다시 보내 받아졌으면 「못 보냈다」가 남지 않게 칸이 부른다(`esqDecSend.settled`)
       busy()       들고 있거나 보내는 중인 답이 있나 · unseen() 닫지 않은 알림(못 보냄, 다른 곳에서 먼저 답함)이 있나 — 셸이 스스로 새로
                    읽기 전에 둘 다 기다린다(web/desk.js `sweep`, web/stage.js `leaveStale`)

     줄은 덮지 않고 자리를 차지한다: 줄 높이를 뿌리의 `--wd-hold` 에 적고 칸 자리가 그만큼 준다(web/desk.css, web/stage.css).

     답의 주인은 늘 하나다. 건넨 쪽은 true 를 받은 뒤로 보내지 않고, 여기서는 건네받은 것을 `H` 에서 뺀 자리만 보낸다(시간 만료 `go`, 떠남 `beam`,
     되돌리기, `take` 가 모두 먼저 뺀다). 서버의 두 끝점(`answers`·`accept-proposals`)은 열린 결정에만 답하니 다른 창에서 같은 결정이 또 와도
     둘째를 거절한다. 셸 문서가 가려지거나 내려가면 관제소를 떠난 것이라 바로 보낸다 — 그 뒤의 `put` 도 받지 않는다.
     건네받은 값은 글로 옮겨 든다: 걷힌 칸의 객체는 못 쓴다.
     바뀔 때마다 살아 있는 칸 문서에 `wd:hold` 사건을 준다 — detail {state, iid, dids, why}, state 는 held·sending·sent·gone(다른 곳에서 이미
     답했다)·failed·undone·taken(다른 칸 문서가 도로 가져갔다)·left(beacon 으로 냈다 — 받아졌는지 모른다). 기기의 초안은 서버가 받았다고 답한 결정만 여기서 지운다. */
  if (window.wdHold) return;
  var H = null, out = [], notes = [], serial = 0, dying = false, box = null, line = null, fails = null, shown = '';
  function base(){ return window.WD_BASE || ''; }
  function hidden(){ return document.visibilityState === 'hidden'; }
  function small(b){ return String(b).length < 60000; }        /* keepalive 본문 상한 64KB */
  function left(p){ return Math.max(0, Math.ceil((p.until - Date.now()) / 1000)); }
  /* 결정 몇 개의 이름 — 넷부터는 앞의 둘만 적는다 */
  function whose(p, dids){
    var l = [];
    (dids || p.dids).forEach(function(d){ var a = p.addrs[p.dids.indexOf(d)] || '#' + p.iid; if (l.indexOf(a) < 0) l.push(a); });
    return l.length > 3 ? l.slice(0, 2).join(' · ') + ' 외 ' + (l.length - 2) + '건' : l.join(' · ');
  }
  function apart(l, rest){ return l.filter(function(d){ return rest.indexOf(d) < 0; }); }
  /* 요청에 실린 한 결정의 답 — `answers` 는 `d<id>_<칸>`, `accept-proposals` 는 `d=<id>:<제안 값>`, 한 결정의 `answer` 는 칸 이름 그대로 */
  function fieldsOf(p, did){
    var out = {}, k = 'd' + did + '_';
    p.posts.forEach(function(q){
      var own = new RegExp('(^|/)decisions/' + did + '/answer([?#]|$)').test(q.action);
      new URLSearchParams(q.data).forEach(function(v, n){
        if (n === 'd' && v.indexOf(did + ':') === 0) out.prop = v.slice(did.length + 1);
        else if (n.indexOf(k) === 0) out[n.slice(k.length)] = v;
        else if (own && /^(opt|sq|text|note|b\d+)$/.test(n)) out[n] = v;
      });
    });
    return out;
  }
  function answers(iid){
    var l = [];
    (H ? [H] : []).concat(out).forEach(function(p){
      if (p.iid !== String(iid)) return;
      p.dids.forEach(function(d, i){ l.push({did: d, addr: p.addrs[i] || '#' + p.iid, sig: p.sigs ? p.sigs[i] : null, sending: p !== H, fields: fieldsOf(p, d)}); });
    });
    return l;
  }
  /* 사람이 고른 것을 짧게 */
  function picked(p, did){
    var f = fieldsOf(p, did), t = f.text || '';
    return f.sq ? '현 상태 유지' : +f.prop ? f.prop + '번' : f.opt ? f.opt + '번' : t ? '「' + (t.length > 20 ? t.slice(0, 20) + '…' : t) + '」' : '';
  }

  /* 같은 출처의 칸 문서 모두에(칸 속 이슈 창까지) */
  function each(w, f){
    for (var i = 0; i < w.length; i++) { try { if (w[i].document) { f(w[i]); each(w[i], f); } } catch (x) {} }
  }
  function tell(state, p, dids, why){
    var d = (dids || p.dids).slice(), end = state !== 'held' && state !== 'sending' && state !== 'taken';
    each(window, function(w){
      /* 「보내는 중」 표지(web/fresh.js) — 건넨 칸이 걷혔으면 걷어 줄 사람이 없다 */
      if (end && w.wdFresh && w.wdFresh.pendDone) d.forEach(function(x){ try { w.wdFresh.pendDone(x); } catch (y) {} });
      w.document.dispatchEvent(new w.CustomEvent('wd:hold', {detail: {state: state, iid: String(p.iid), dids: d, why: why || ''}}));
    });
  }

  function clear(dids){
    var l = (dids || []).map(String), n = notes.length;
    notes = notes.filter(function(x){ x.dids = apart(x.dids, l); return x.dids.length; });
    if (n) paint();
  }
  function put(o){
    if (dying || hidden() || !o || !(o.dids || []).length || !(o.posts || []).length) return false;
    var p = {iid: String(o.iid), dids: o.dids.map(String), addrs: (o.addrs || []).map(String), how: String(o.how || ''), until: +o.until || 0,
             sigs: o.sigs ? o.sigs.map(String) : null, pics: o.pics ? o.pics.map(String) : null};
    p.posts = o.posts.map(function(q){ return {action: String(q.action), data: String(q.data), dids: q.dids && q.dids.length ? q.dids.map(String) : p.dids}; });
    /* 다시 보내는 결정의 옛 알림은 걷는다 */
    clear(p.dids);
    if (H) go(H);                                   /* 줄은 하나다 — 앞 것은 지금 보낸다 */
    H = p;
    p.iv = setInterval(tick, 250);
    paint();
    tell('held', p);
    return true;
  }
  function drop(p){ clearInterval(p.iv); if (H === p) H = null; }
  function take(dids){
    var p = H, l = (dids || []).map(String);
    if (!p || p.dids.some(function(d){ return l.indexOf(d) < 0; })) return null;
    drop(p); paint();
    tell('taken', p);
    return {iid: p.iid, dids: p.dids, addrs: p.addrs, how: p.how, posts: p.posts, until: p.until, sigs: p.sigs};
  }
  function has(did){
    did = String(did);
    return (H ? [H] : []).concat(out).some(function(p){ return p.dids.indexOf(did) >= 0; });
  }
  function sending(did){ return out.some(function(p){ return p.dids.indexOf(String(did)) >= 0; }); }
  function undo(){ var p = H; if (!p) return; drop(p); paint(); tell('undone', p); }
  function tick(){ if (H && Date.now() >= H.until) go(H); else paint(); }

  /* 보내기 — 요청을 차례로. 결정마다 받아짐을 따로 읽는다 */
  function go(p){
    drop(p);
    out.push(p);
    p.i = 0; p.ok = []; p.gone = []; p.said = {}; p.why = ''; p.blind = p.blind || [];
    setTimeout(function(){ p.slow = true; paint(); }, 1000);      /* 금방 끝나면 말하지 않는다 */
    paint();
    tell('sending', p);
    next(p);
  }
  function next(p){
    if (p.i >= p.posts.length) { end(p); return; }
    var q = p.posts[p.i++];
    fetch(q.action, {method: 'POST', credentials: 'same-origin', body: new URLSearchParams(q.data), keepalive: !p.plain && small(q.data),
                     headers: {'Accept': 'application/json'}}).then(function(r){
      return r.text().then(function(t){
        var j = null, X = window.esqDecSend;
        try { j = JSON.parse(t); } catch (x) { j = null; }
        if (!j || !r.ok) p.why = (j && j.error) || (X ? X.causeOf(r.status, j ? '' : t) : '서버가 받지 않았다(' + r.status + ')');
        ((r.ok && j && j.ok) || []).forEach(function(d){ p.ok.push(String(d)); });
        ((r.ok && j && j.fail) || []).forEach(function(x){ if (x.why === '이미 답했다') p.gone.push(String(x.id)); else p.said[x.id] = x.why; });
      });
    }).catch(function(){ p.why = '연결이 끊겼다'; }).then(function(){ next(p); });
  }
  function end(p){
    var no = apart(apart(p.dids, p.ok), p.gone), blind = no.filter(function(d){ return p.blind.indexOf(d) >= 0; }), by = {};
    out = out.filter(function(x){ return x !== p; });
    p.ok.concat(p.gone).forEach(function(d){
      var X = window.esqDecSend, T = X && X.draft, i = p.dids.indexOf(d);
      if (!T || (p.sigs && p.gone.indexOf(d) < 0 && T.newer(p.iid, d, p.sigs[i], p.pics ? p.pics[i] : null))) return;
      T.save(p.iid, d, null);
    });
    if (p.ok.length) tell('sent', p, p.ok);
    if (p.gone.length) { note('gone', p, p.gone, p.gone.map(function(d){ return picked(p, d); }).filter(Boolean).slice(0, 3).join(' · ')); tell('gone', p, p.gone); }
    /* 떠나며 beacon 으로 낸 것은 받아졌는지 모른다 — 못 보냈다고 하지 않는다 */
    if (blind.length) tell('left', p, blind);
    apart(no, blind).forEach(function(d){ var w = p.said[d] || p.why || '서버가 받지 않았다'; (by[w] = by[w] || []).push(d); });
    Object.keys(by).forEach(function(w){ note('bad', p, by[w], w); tell('failed', p, by[w], w); });
    paint();
  }
  function note(kind, p, dids, why){ notes.push({id: ++serial, kind: kind, p: p, dids: dids.slice(), why: why}); }
  /* 관제소를 떠난다 — 남은 요청을 beacon 으로. 브라우저가 안 받은 것은 문서가 살아 있을 때만 보통 요청으로 보낸다 */
  function beam(){
    var no = [], p = H;
    /* 브라우저가 받은 요청의 결정은 답을 못 듣는다(`blind`) */
    var one = function(x, q){
      try { if (!navigator.sendBeacon(q.action, new URLSearchParams(q.data))) return false; } catch (y) { return false; }
      x.blind = (x.blind || []).concat(q.dids);
      return true;
    };
    out.forEach(function(x){
      var rest = x.posts.slice(x.i).filter(function(q){ return !one(x, q); });
      x.posts = x.posts.slice(0, x.i).concat(rest);
    });
    if (!p) return;
    drop(p);
    no = p.posts.filter(function(q){ return !one(p, q); });
    if (no.length && !dying) { p.posts = no; p.plain = true; go(p); return; }
    paint();
    tell(no.length ? 'failed' : 'left', p, null, no.length ? '화면을 떠나는 중이라 브라우저가 받지 않았다' : '');
  }
  document.addEventListener('visibilitychange', function(){ if (hidden()) beam(); });
  window.addEventListener('pagehide', function(){ dying = true; beam(); });
  window.addEventListener('pageshow', function(){ dying = false; });

  /* ── 줄 ── */
  function el(tag, cls, text, to){ var e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; if (to) to.appendChild(e); return e; }
  function stand(){
    if (box || !document.body) return;
    box = el('div', 'wd-hold'); box.setAttribute('role', 'group'); box.setAttribute('aria-label', '보낸 답');
    fails = el('div', '', '', box); line = el('div', '', '', box);
    (document.getElementById('desk-app') || document.body).appendChild(box);
    box.addEventListener('click', function(e){
      var t = e.target.closest ? e.target.closest('[data-hold]') : null, a = t && t.getAttribute('data-hold');
      if (!a) return;
      if (a === 'undo') { undo(); return; }
      /* 폰 껍데기는 제 단계로 연다 — 그냥 따라가면 껍데기째 새로 실려 쓰던 칸을 잃는다 */
      if (a === 'open') { var S = window.wdStageShell, K = window.wdDesk; if (S && S.over) { if (S.over(t.href)) e.preventDefault(); } else if (K && K.open) { e.preventDefault(); K.open(t.href, 'link'); } }
      a = t.closest('.h-line').getAttribute('data-n');
      notes = notes.filter(function(n){ return String(n.id) !== a; }); paint();      /* 누른 줄만 */
    });
    /* 글이 접히거나 글자 크기가 바뀌면 줄 높이도 바뀐다 */
    if (window.ResizeObserver) new ResizeObserver(room).observe(box);
  }
  function room(){
    var h = box.hidden ? 0 : box.offsetHeight, e = document.documentElement.style;
    if (h) e.setProperty('--wd-hold', h + 'px'); else e.removeProperty('--wd-hold');
  }
  function noteRow(n){
    var bad = n.kind === 'bad', r = el('div', 'h-line' + (bad ? ' bad' : ''), '', fails), t, a;
    r.setAttribute('role', 'alert'); r.setAttribute('data-n', n.id);
    t = el('span', 'h-t', '', r);
    el('b', 'num', whose(n.p, n.dids), t);
    t.appendChild(document.createTextNode(bad ? ' 못 보냈다 — 고른 것은 카드에 남아 있다' : ' 는 다른 곳에서 먼저 답했다 — 이 답은 안 쓰였다'));
    if (n.why) el('span', 'h-w', (bad ? '까닭: ' : '고른 것: ') + n.why, t);
    a = el('a', '', '이슈 열기', r); a.href = base() + '/issues/' + n.p.iid + '/talk' + (bad ? '#dec-' + n.dids[0] : ''); a.setAttribute('data-hold', 'open');
    a = el('button', '', '닫기', r); a.type = 'button'; a.setAttribute('data-hold', 'close');
  }
  function paint(){
    stand();
    if (!box) return;
    var slow = out.filter(function(p){ return p.slow; }), b;
    var key = JSON.stringify([H && [H.iid, H.dids, H.until], slow.map(function(p){ return p.dids; }), notes.map(function(n){ return [n.id, n.dids]; })]);
    if (key !== shown) {
      shown = key;
      fails.textContent = '';
      notes.forEach(noteRow);
      slow.forEach(function(p){
        b = el('span', 'h-t', '', el('div', 'h-line', '', fails)); b.setAttribute('role', 'status');
        el('b', 'num', whose(p), b); b.appendChild(document.createTextNode(' 답을 보내는 중'));
      });
      line.className = H ? 'h-line' : ''; line.textContent = '';
      if (H) {
        b = el('span', 'h-t', '', line); b.setAttribute('role', 'status');
        el('b', 'num', whose(H), b); b.appendChild(document.createTextNode(' 에 답했다 — '));
        el('span', 'num h-s', '', b).setAttribute('aria-live', 'off');
        b.appendChild(document.createTextNode('초 뒤 보냄'));
        b = el('button', '', '되돌리기', line); b.type = 'button'; b.setAttribute('data-hold', 'undo');
      }
      box.hidden = !H && !slow.length && !notes.length;
      room();
    }
    if (H) { b = line.querySelector('.h-s'); key = String(left(H)); if (b.textContent !== key) { b.textContent = key; room(); } }
  }

  window.wdHold = {put: put, take: take, answers: answers, clear: clear, has: has, sending: sending,
                   busy: function(){ return !!(H || out.length); }, unseen: function(){ return !!notes.length; }};
})();
