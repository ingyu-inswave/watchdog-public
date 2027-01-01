/* 쓰던 글을 기기 사이에 잇기(이슈 #20783) — 앞부분은 DOM 을 모르는 순수 규칙(`window.WDDraft.pure`), 뒤는 대화 면 하나를 관제소의 초안
   자리(`talkdraft.py`)와 맞추는 손이다. `talkview` 페이지가 `SESSIONCHAT_JS` 앞에 인라인으로 싣고, 설정(`data-sync`)이 켜졌을 때만 그
   `bind` 가 `WDDraft.bind(root, api)` 를 부른다. 정본은 `specs/2026-12-29-draft-sync-20783-design.md`.

   - 창 하나가 화면 하나다. 같은 기기의 다른 창도 관제소를 거쳐서만 맞는다. 기기 저장소는 되살리기에만 쓴다 — 문서를 열 때 한 번 읽고(`bind`), 그 뒤로는
     적기만 한다. 다른 창의 안 올린 글을 덮게 되면 진 글로 챙긴다(`store`).
   - 맞춘 것(`base`)은 서버와 마지막으로 같았던 판이다. 글 칸이 그것과 같으면 안 고친 것이라 서버를 따르고, 다르면 올린다.
   - 치고 있는 글 칸은 안 건드린다. 받은 것은 `pending` 에 들고 있다가 손이 멎은 뒤 그때 값으로 다시 합친다(`resolve`).
   - 보내는 글은 말풍선의 것이다. 그 글이 아직 서버의 초안에 있어도 이 화면은 빈 것으로 읽는다(`mask`, 있는 그대로는 `under`). 나간 글인지는 서버가
     말한다(`spent` 의 `same`) — 아니면 글을 돌려받는다.
   - 진 글은 관제소의 한 줄(`alt`)이 되기 전까지(`owe`), 관제소가 거절했으면 끝까지(`keep`) 이 창의 것이고 저장소에 함께 적힌다.
   - 숨은 화면은 가려질 때 한 번 올리고 쉰다. 숨기 전에 붙인 파일만 마저 올리고 그 번호를 적는다(`rests`).
   - 새 되풀이를 안 만든다. 대화 흐름을 기다리는 요청이 판 번호를 함께 물어 오고(`seen`, `hint`), 그 요청이 못 기다리는 화면만 제 요청을
     건다(`own`).
   - 붙인 파일은 하나씩 미리 올리고(`feed`), 못 올린 것은 이름과 까닭만 다른 기기에 알린다(`up`). 원본은 그 번호를 담은 초안이 관제소에 적힌
     뒤에야 놓는다. 보내기를 누르면 올리던 것을 끊는다 — 그 파일은 보내는 폼에 실린다. */
(function(){
  var W = window, IDLE = 700, EVERY = 2000, QUIET = 2000, STALE_IME = 10000, TRIES = 5, REST = [5000, 10000, 20000, 30000], NOSLOT = 5000, KEEP_MAX = 60000;
  var UP_FRESH = 60000, RENEW = 25000, UP_MAX = 20, UPS = 3, RECHECK = 10000, TWICE = 400;     /* 「올리는 중」을 믿는 시간(`talkdraft.UP_FRESH_MS`)과 그 소식을 새로 하는 간격 · 초안에 드는 첨부 수 · 못 닿은 파일을 저절로 올려 보는 수(본문째 다시 간다) · 두 번 누름으로 안 치는 간격 */
  var WHO = {phone: '폰', desk: '데스크톱'};

  function ids(f){ return (f || []).map(function(x){ return String(x.id); }); }
  function sig(d){ return JSON.stringify([String(d.t || ''), String(d.s || ''), ids(d.f)]); }
  /* 첨부 — 저쪽 차례에서 내가 뺀 것을 빼고, 내가 더한 것을 뒤에 */
  function files(base, mine, their){
    var b = ids(base), m = ids(mine), t = ids(their);
    return (their || []).filter(function(x){ var i = String(x.id); return !(b.indexOf(i) >= 0 && m.indexOf(i) < 0); })
      .concat((mine || []).filter(function(x){ var i = String(x.id); return b.indexOf(i) < 0 && t.indexOf(i) < 0; }));
  }
  /* 글 — 한쪽만 고쳤으면 그쪽, 둘 다면 나중에 친 쪽. 진 글은 `alt`. 이긴 글이 품고 있으면 안 남긴다 */
  function merge(base, mine, their, mineLater){
    var bt = String(base.t || ''), mt = String(mine.t || ''), tt = String(their.t || ''), f = files(base.f, mine.f, their.f);
    if (mt === bt) return {t: tt, s: their.s || '', f: f, alt: ''};
    if (tt === bt || tt === mt) return {t: mt, s: mine.s || '', f: f, alt: ''};
    var win = mineLater ? mt : tt, lose = mineLater ? tt : mt;
    return {t: win, s: (mineLater ? mine.s : their.s) || '', f: f, alt: lose.trim() && win.indexOf(lose.trim()) < 0 ? lose : ''};
  }
  /* 맞춘 글(`bt`) 뒤에 이어 친 것 — `join` 이 이은 꼴일 때만, 아니면 빈 글 */
  function added(bt, mt, join){ var h = bt.trim() ? join(bt, '') : ''; return mt.indexOf(h) === 0 ? mt.slice(h.length) : ''; }
  /* 커서 — 글 끝에 있었으면 새 글의 끝이다(다른 기기에서 이어 치러 왔다). 그 밖은 앞뒤로 같은 글자를 빼고 바뀐 구간 앞이면 그대로, 뒤면 길이 차이만큼, 안이면 바뀐 구간의 끝 */
  function caret(a, b, at){
    var p = 0, q = 0, n = Math.min(a.length, b.length);
    while (p < n && a[p] === b[p]) p++;
    while (q < n - p && a[a.length - 1 - q] === b[b.length - 1 - q]) q++;
    if (at >= a.length) return b.length;
    return at <= p ? at : at >= a.length - q ? at + b.length - a.length : b.length - q;
  }
  /* 따로 둔 글에 진 글을 더한다 — 빈 줄 하나를 두고 뒤에. 함께 치는 동안 같은 글이 조금씩 길어지며 여러 번 지니, 새로 진 글이나 이긴 글이 품은
     앞 토막은 걷는다 */
  function joinAlt(alt, lose, win){
    lose = String(lose || '').trim(); win = String(win || '');
    var kept = String(alt || '').split(/\n\n+/).filter(function(x){ return x.trim() && lose.indexOf(x.trim()) < 0 && (!lose || win.indexOf(x.trim()) < 0); }).join('\n\n');
    return !lose ? String(alt || '') : kept.indexOf(lose) >= 0 ? kept : kept ? kept + '\n\n' + lose : lose;
  }
  /* 따로 둔 글에서 이 글이 품은 토막을 뺀다 */
  function prune(alt, win){ return String(alt || '').split(/\n\n+/).filter(function(x){ return x.trim() && win.indexOf(x.trim()) < 0; }).join('\n\n'); }
  /* 저장소에 적은 표시(`g`) → 맞춘 것. 첨부는 번호만 남는다(견주는 데에는 번호면 된다) */
  function unsig(g){
    var a = null;
    try { a = JSON.parse(g); } catch (x) { a = null; }
    return Array.isArray(a) && a.length === 3 && Array.isArray(a[2]) ? {t: String(a[0]), s: String(a[1]), f: a[2].map(function(i){ return {id: i}; })} : null;
  }
  /* 20자 16진 — 누름의 번호, 화면의 번호 */
  function hex(){
    var h = '', c = W.crypto, a = null;
    try { if (c && c.getRandomValues) { a = new Uint8Array(10); c.getRandomValues(a); } } catch (x) { a = null; }
    for (var i = 0; i < 10; i++) h += ('0' + (a ? a[i] : Math.floor(Math.random() * 256)).toString(16)).slice(-2);
    return h;
  }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function altHtml(a){
    return '<span>' + (WHO[a.kind] || '다른 기기') + '에서 쓰던 글이 따로 있다</span><q>' + esc(String(a.t).replace(/\s+/g, ' ').trim().slice(0, 80)) + '</q>'
      + '<button type="button" class="btn ghost" data-dn="join">덧붙이기</button><button type="button" class="btn ghost" data-dn="drop">버리기</button>';
  }
  function fullHtml(n){ return '<span>첨부는 한 번에 ' + UP_MAX + '개까지다. ' + n + '개를 빼야 보낼 수 있다</span>'; }
  function heldHtml(why){ return icon('lock') + '<span>' + (why === 'rules' ? '비밀값인지 가리지 못해 이 기기에만 둔다' : '비밀값으로 보여 이 기기에만 둔다') + '</span>'; }

  /* 다른 창에만 있는 첨부를 두고 보내려 했다 — `near` 는 이 기기의 다른 창이다 */
  function askHtml(l){
    var up = l.filter(function(x){ return x.why === 'up'; }), x = up[0] || l[0];
    return '<span>' + (x.near ? '다른 창' : WHO[x.kind] || '다른 기기') + (up.length ? '에서 올리는 중인' : '에만 있는') + ' 첨부가 있다. 한 번 더 누르면 빼고 보낸다</span>';
  }
  /* 기기의 번호 — 못 올린 첨부의 소식이 이 기기의 다른 창 것인지 안다 */
  function device(){
    var d = '';
    try { d = String(W.localStorage.getItem('talk:dev') || ''); } catch (x) { d = ''; }
    if (/^[\w-]{1,20}$/.test(d)) return d;
    d = hex();
    try { W.localStorage.setItem('talk:dev', d); } catch (x) { /* 못 쓴다 — 이 문서 동안만 */ }
    return d;
  }

  /* api = {url 초안 주소, token(), get() 글 칸의 {t, s, f}, set({t, s, f}) 글 칸에 넣기, save() 저장소에 적기, stored(열 때인가) 저장소의 초안(열 때가 아니면 이 창이 마지막에 읽거나 적은 것은 null), since 되살린 말풍선을 누른 때, held 그 말풍선들의 첨부 번호,
     late 실리는 동안 친 글이 글 칸 끝에 있나(이슈 #20851), kind() `phone`|`desk`, join(글, 더할 글), now() 서버 시계 ms, gone() 걷힌 면인가, waits() 흐름 요청이 바뀔 때까지 기다리는가, ta, slot 한 줄 자리,
     max 미리 올리는 크기(바이트, 0 이면 안 올린다), files() 아직 안 올린 파일들, landed(파일, 첨부) 올라갔다,
     safe(번호들) 초안에 적혔다, lost(번호들) 관제소에 없다 → 원본이 있어 되돌린 파일들(`shed(번호들, 수)` 는 원본이 있는 것만 그 수까지), theirs(목록) 다른 창에만 있는 첨부, win() 이 창의 파일 칸 이름, heirs() 이어받은 죽은 창들의 칸 이름} */
  function bind(root, api){
    var S = {}, ta = api.ta, scr = hex(), pn = 0;
    var base = {rev: 0, k: '', t: '', s: '', f: []};
    var got = -1, seen = 0;            /* 상태를 받은 판 · 흐름 요청에 싣는 판(번호만 들은 것까지) */
    var pending = null, alt = null, altAt = 0;    /* 아직 못 넣은 서버의 상태 · 서버에 따로 둔 글 {t, kind} · 그것을 읽은 판 */
    var owe = null, drop = '';         /* 아직 못 올린 진 글 {t, kind, at} · 버린(덧붙인) 따로 둔 글 */
    var keep = null;                   /* 관제소가 거절해 이 기기에만 두는 진 글 {t, kind} */
    var under = null;                  /* 말풍선의 것이라 `base` 에서 가린 동안 관제소에 정말 있는 것 */
    var must = false, turn = 0;        /* 고친 것이 없어도 한 번 올린다 · 누른 차례 */
    var sends = [], hold = null;       /* 답을 기다리는 보내기 · 글이 글 칸에 남은 채 나가는 보내기(그동안 글 칸을 안 건드린다) */
    var ours = [];                     /* 이 초안으로 올린 꼴들 */
    var went = {};                     /* 관제소의 초안에서 치울 첨부 — 1 이 화면에서 나갔다, 2 빼자마자 눌러 뺀 것을 아직 못 알렸다 */
    var typed = 0, dirtyAt = 0, last = '', ime = 0;
    var late = false;                  /* 실리는 동안 친 글이 아직 첫 상태를 못 만났다 */
    var ready = false, off = false, pushing = null, lostSig = '', pulling = false, again = false, tries = 0, fails = 0;
    var answered = 0, failAt = 0, ownAt = 0, tail = '', carry = false;      /* 올리기의 답을 받은 때 · 다시 해 볼 때 · 따로 거는 요청이 쉬는 끝 · 올리는 중에 떠나며 보낸 꼴 · 숨은 사이 올라간 파일을 적을 차례 */
    var pushT = 0, waitT = 0, failT = 0, ownT = 0, owning = null, held = '', refused = '', words = {};
    var jobs = [], flying = null, feedT = 0, losts = new WeakMap(), losing = false;           /* 안 올린 파일들 {f, why, n 못 닿은 수, at 다시 해 볼 때} · 지금 올리는 것 */
    var dev = device(), told = null, toldAt = 0, newsAt = 0;                   /* 이 창의 못 올린 첨부로 서버가 아는 것(`null` 은 아직 모른다)과 알린 때 · 바뀐 때 */
    var ups = {}, upsAt = 0, theirs = [], theirT = 0, stale = false, asked = null;            /* 받은 소식과 받은 때 · 다른 창에만 있는 첨부 · 한 번 눌렀나 */

    function blank(st){ return {rev: st.rev, k: st.k, t: '', s: '', f: []}; }
    function strip(st){ return {rev: st.rev, k: st.k, t: st.t || '', s: st.s || '', f: (st.f || []).slice()}; }
    function some(d){ return !!(d.t || (d.f && d.f.length)); }
    /* 글 칸에서 관제소와 맞추는 몫 — 수를 넘긴 첨부는 이 화면에만 남는다. 넘긴 채 올리면 글째 거절된다 */
    function mine(){ var c = api.get(); return c.f.length > UP_MAX ? {t: c.t, s: c.s, f: c.f.slice(0, UP_MAX)} : c; }
    function dirty(){ return sig(mine()) !== sig(base); }
    function want(){ return !!owe || !!drop || must || ((dirty() || held === 'secret') && sig(mine()) !== refused); }
    function away(){ return typeof document !== 'undefined' && document.hidden; }
    function rests(){ return away() && !flying && !carry; }
    function known(){ return Math.max(got, base.rev); }
    /* 안드로이드 자판은 손이 멎어도 낱말을 끝낼 때까지 조합을 안 닫는다 — 오래 멎은 조합은 치는 중으로 안 본다 */
    function busy(){ var n = Date.now(); return (typed > 0 && n - typed < QUIET) || (ime > 0 && n - Math.max(ime, typed) < STALE_IME); }

    /* 시한이 있는 요청 → {status, j}. 안 닿으면 0 — 폰의 죽은 연결에 걸린 채 다음 것을 막지 않게 */
    function ask(url, opt, ms, ctl){
      return new Promise(function(res){
        var done = false, t = setTimeout(function(){ end({status: 0, j: {}}); if (ctl) ctl.abort(); }, ms);
        function end(x){ if (!done) { done = true; clearTimeout(t); res(x); } }
        opt.credentials = 'same-origin'; opt.cache = 'no-store';
        if (ctl) opt.signal = ctl.signal;
        fetch(url, opt).then(function(r){
          if (r.status === 304) { end({status: 304, j: {}}); return null; }
          return r.text().then(function(x){
            var j = null;
            try { j = JSON.parse(x); } catch (y) { j = null; }
            j = j && typeof j === 'object' ? j : null;
            end({status: r.redirected || (r.status === 200 && !j) ? 0 : r.status, j: j || {}});      /* 로그인 화면도 200 이다 */
          });
        }).then(null, function(){ end({status: 0, j: {}}); });
      });
    }
    function ctl(){ return W.AbortController ? new W.AbortController() : null; }

    /* ── 한 줄 자리 — 하나만 선다(앞이 먼저) ── */
    function line(k, html){
      words[k] = html || '';
      if (!api.slot) return;
      var now = words.ask || words.full || words.held || words.alt || '';
      if (api.slot.wdHtml === now) return;
      api.slot.wdHtml = now;
      api.slot.innerHTML = now;
    }
    /* 올릴 따로 둔 글 — 서버의 것(버린 것은 뺀다)에 아직 못 올린 진 글을 더한 것. 보이는 것에는 이 기기에만 둔 것까지 든다 */
    function altUp(){
      var a = alt && alt.t !== drop ? alt : null;
      if (!owe) return a;
      /* 글 칸이 품은 제 진 글은 던다. 가는 중인 보내기가 있으면 안 던다 — 누를 때 본 판의 글이라며 관제소가 글 칸째 비울 수 있다. 관제소의 것은 다른
         화면의 보내기가 그럴 수 있으니 언제나 안 던다(보일 때만 가린다, `altNow`) */
      return {t: joinAlt(a ? a.t : '', sends.length ? owe.t : prune(owe.t, api.get().t), ''), kind: owe.kind};
    }
    function altNow(){
      var a = altUp();
      return a || keep ? {t: prune(keep ? joinAlt(a ? a.t : '', keep.t, '') : a.t, api.get().t), kind: a ? a.kind : keep.kind} : null;
    }
    function paint(){
      var a = altNow(), n = api.get().f.length + (api.files ? api.files().length : 0) - UP_MAX;
      line('full', n > 0 && !off ? fullHtml(n) : '');
      line('alt', a && a.t ? altHtml(a) : '');
      line('held', held && api.get().t.trim() ? heldHtml(held) : '');
    }
    /* 이 창의 글 칸이 품었어도 덜지 않는다 — 글 칸은 또 바뀐다. 덜 것은 올릴 때 그 글과 함께 던다 */
    function lose(t, kind, at){ owe = {t: joinAlt(owe ? owe.t : '', t, ''), kind: kind, at: at}; }
    /* 관제소가 거절한 진 글 — 다시 올리지 않고 이 기기에 둔다 */
    function shun(a){ keep = {t: joinAlt(keep ? keep.t : '', a.t, ''), kind: a.kind}; }

    /* 말풍선에 든 글의 상태인가 — 누르기 전에 올린 꼴도, 새로 연 다른 창이 되살려 올린 것도 그 글이다. 이 화면이 누른 뒤에 같은 글을 또 쳐서 올렸으면
       (`past`) 다음 글이니 안 가린다. 끝난 보내기는 끝난 뒤에 물은 답까지만 가린다(`pull`) */
    function mask(st){
      var x = sig(st);
      return some(st) && sends.some(function(r){ return !r.past && r.sigs.indexOf(x) >= 0; });
    }
    function riding(i){ return sends.some(function(r){ return r.ids.indexOf(String(i)) >= 0; }); }      /* 말풍선에 실린 첨부인가 */
    /* 관제소의 판에서 이 화면이 볼 것(`b`)과 있어야 할 것(`real`). 말풍선에 든 첨부는 가리고, `veil` 이면 말풍선의 글이라 글까지 가린다 */
    function shade(st, veil){
      var real = strip(st), b;
      real.f = real.f.filter(function(x){ return !went[x.id]; });
      b = veil ? blank(st) : strip(real);
      b.f = b.f.filter(function(x){ return !riding(x.id); });
      return {b: b, real: real};
    }
    /* 맞춘 판을 적는다. 고친 것 없이 올릴 때는 `under` 를 싣는다 — 가린 채 올리면 가는 중인 글의 것을 관제소에서 지운다 */
    function settle(st, veil){
      var x = shade(st, veil);
      if (sig(x.real) !== sig(st)) must = true;
      base = x.b; under = sig(x.b) !== sig(x.real) ? x.real : null;
    }
    function took(rev){ got = rev; if (seen < rev || !rev) seen = rev; }

    /* 저장소에 적는다. 칸 하나를 이 기기의 창들이 함께 쓴다 — 적힌 것이 다른 창의 안 올린 글이면, 안 고친 창은 그대로 두고 고친 창은 진 글로 챙긴 뒤 덮는다 */
    function store(){
      var d = api.stored(), a = d && d.a || {}, t = d ? d.t : '';
      if (d && (a.o || a.l || (d.g ? sig(d) !== d.g : some(d)))) {
        if (S.clean()) return;
        if (sig(d) !== d.g && t.trim() && t !== base.t && api.get().t.indexOf(t.trim()) < 0) lose(t, api.kind(), d.e || d.at);
        if (a.o) lose(a.o.t, a.o.kind, a.o.at);
        if (a.l) shun(a.l);
        /* 그 창이 붙였는데 아직 초안에 안 적힌 첨부도 번호째 이어받는다 — 그 창도 올리면 같은 번호라 하나다. 이 창이 이미 보냈거나 보내는 것은 뺀다 */
        var c = api.get(), had = ids((d.g && unsig(d.g) || {}).f).concat(ids(c.f), ids(base.f)), add = (d.f || []).filter(function(x){ return had.indexOf(String(x.id)) < 0 && !went[x.id] && !riding(x.id); });
        if (add.length) api.set({t: c.t, s: c.s, f: c.f.concat(add)});
      }
      api.save();
    }

    /* ── 첨부 ── 하나씩 차례로 올린다 */
    function news(){ return JSON.stringify(jobs.slice(0, UP_MAX).map(function(j){ return {name: String(j.f.name || 'image.png'), size: j.f.size || 0, why: j.why}; })); }
    /* 파일의 주인은 창이라 소식도 창마다 따로 둔다. 이어받은 죽은 창의 소식은 이 창이 걷는다 */
    function nameOf(w){ return dev + '-' + String(w === undefined ? api.win ? api.win() : scr : w).slice(-12); }
    function heir(){ return (api.heirs ? api.heirs() : []).map(nameOf).filter(function(k){ return ups[k]; }); }
    /* 못 올린 첨부를 알릴 때(ms), 없으면 0. 올라가는 데 1초도 안 걸리는 파일을 굳이 알리지 않게 조금 두고 본다 */
    function newsDue(){
      var x = news();
      return told === null ? 0 : heir().length ? newsAt || 1 : x !== told ? newsAt + IDLE : x.indexOf('"why":"up"') >= 0 ? toldAt + RENEW : 0;
    }
    function jobOf(f){ return jobs.filter(function(j){ return j.f === f; })[0]; }
    function rest(j){ j.at = Date.now() + REST[Math.min(j.n++, REST.length - 1)]; }
    function land(){ var j = flying; flying = null; if (j && j.ctl) j.ctl.abort(); }
    function mark(j, why){ j.why = why; j.done = why !== 'up'; newsAt = Date.now(); }
    /* 못 올려 멈춘 파일을 한 번 더 해 본다 — 다시 이어졌거나(`online`) 화면이 다시 보이거나 사람이 파일을 붙이고 뺐을 때다. 글자를 칠 때마다는 아니다 */
    function wake(){ jobs.forEach(function(j){ if (j.n >= UPS) { j.n = UPS - 1; j.at = 0; } }); }
    /* 글 칸의 파일이 바뀌었다 */
    function picked(){
      if (off || !api.files) return;
      var was = news(), n = jobs.length, kept = 0;
      jobs = api.files().map(function(f){
        var j = jobOf(f);
        if (j) { kept++; return j; }
        j = {f: f, n: 0, at: 0};
        mark(j, api.max && f.size <= api.max ? 'up' : 'big');
        return j;
      });
      if (!losing && (kept < n || jobs.length > kept)) wake();
      if (flying && jobs.indexOf(flying) < 0) land();
      if (news() !== was) newsAt = Date.now();
      paint(); plan(); feed();
    }
    function feed(){
      clearTimeout(feedT);
      if (flying || losing || hold || !ready || off || api.gone()) return;
      var n = Date.now(), l = jobs.filter(function(j){ return !j.done && j.n < UPS && !(j.n && away()); }), j = l.filter(function(x){ return x.at <= n; })[0];
      if (!j) { if (l.length) feedT = setTimeout(feed, Math.min.apply(null, l.map(function(x){ return x.at; })) - n); return; }
      if (api.get().f.length >= UP_MAX) {               /* 자리가 나면(하나 빼면) `picked` 가 다시 부른다 */
        l.forEach(function(x){ if (x.why === 'up') { x.why = 'fail'; newsAt = n; } });
        plan();
        return;
      }
      if (!j.n && j.why === 'fail') { j.why = 'up'; newsAt = n; }
      flying = j; j.ctl = ctl();
      var fd = new FormData();
      fd.append('token', api.token());
      fd.append('f', j.f, j.f.name || 'image.png');
      ask(api.url + '/file', {method: 'POST', body: fd, headers: {'Accept': 'application/json'}}, 60000 + (j.f.size || 0) / 50, j.ctl).then(function(res){
        /* 뺐거나 보내기를 눌렀거나 떨어진 면이다 — 닿았어도 어느 초안에도 안 들어 저절로 지워진다 */
        if (flying !== j || api.gone()) return;
        var x = res.j;
        flying = null;
        if (res.status === 200 && x.ok && x.f) { carry = away(); api.landed(j.f, x.f); feed(); return; }
        if (res.status === 200 && x.held === 'off') { stop(); return; }
        if (res.status === 200 || (res.status >= 400 && res.status < 500)) mark(j, x.held === 'big' ? 'big' : x.held === 'secret' || x.held === 'rules' ? 'secret' : 'fail');
        else { rest(j); if (j.n >= UPS && j.why === 'up') { j.why = 'fail'; newsAt = Date.now(); } }      /* 못 닿았다 — 쉬었다 다시 올린다 */
        plan(); feed();
      });
    }
    /* 초안에 적으려던 번호가 관제소에 없다 — 원본이 있으면 조금 뒤 다시 올린다 */
    function lost(l, over){
      losing = true;
      var back = (over ? api.shed(l, over) : api.lost(l)) || [];
      losing = false;
      back.forEach(function(f){
        var j = jobOf(f);
        if (!j) return;
        j.n = losts.get(f) || 0; rest(j); losts.set(f, j.n);
      });
      feed();
    }
    /* 다른 창에만 있는 첨부 — 소식이 끊긴 「올리는 중」은 뺀다. 관제소는 소식의 때만 새로 한 것으로는 깨우지 않으니, 끊긴 것으로 치기 10초 앞에
       한 번 다시 받아 본다 */
    function elsewhere(){
      var out = [], next = 0, gap = Date.now() - upsAt;
      clearTimeout(theirT);
      var own = heir().concat(nameOf());
      Object.keys(ups).forEach(function(d){
        var e = ups[d], left = UP_FRESH - (e.ago || 0) - gap;
        if (own.indexOf(d) >= 0) return;
        (e.l || []).forEach(function(x){
          if (x.why === 'up') { if (left <= 0) return; next = next ? Math.min(next, left) : left; }
          out.push({name: String(x.name || ''), size: +x.size || 0, why: x.why, kind: e.kind, near: d.indexOf(dev + '-') === 0});
        });
      });
      if (next) theirT = setTimeout(function(){
        if (next > RECHECK) { stale = true; if (!away()) pull(); }
        elsewhere();
      }, next > RECHECK ? next - RECHECK : next + 50);
      if (JSON.stringify(out) === JSON.stringify(theirs)) return;
      theirs = out;
      unask();
      if (api.theirs) api.theirs(theirs);
    }
    function unask(){ if (asked) { asked = null; line('ask', ''); } }

    /* 서버의 상태를 받았다. `knew` 는 물을 때 이미 알던 판이다 — 그보다 낮은 답은 늦은 것이 아니라 관제소의 판이 뒤로 간 것이다(시계가 느린 PC 로
       옮겼다). 관제소를 따른다 */
    function receive(st, knew){
      if (st.off) { stop(); return; }
      if (typeof st.rev !== 'number') return;
      if (st.rev && st.rev < knew && knew <= known()) base.rev = seen = st.rev;
      else if (st.rev && st.rev < known()) return;      /* 늦게 온 옛 답 */
      took(st.rev);
      ups = st.up || {}; upsAt = Date.now();
      if (told === null) told = JSON.stringify(((ups[nameOf()] || {}).l || []).map(function(x){ return {name: x.name, size: x.size, why: x.why}; }));
      elsewhere();
      pending = st; st.came = Date.now();
      resolve();
    }
    function later(st){
      /* 비운 판에는 친 때가 없다 — 판 번호가 비운 때(서버 시계 ms)다 */
      var ago = st.t ? st.ago || 0 : Math.max(0, api.now() - st.rev);
      return Date.now() - typed < ago + (Date.now() - st.came);
    }
    function resolve(){
      clearTimeout(waitT);
      if (!pending || !ready || off || hold || pushing) return;
      var st = pending, veil = mask(st), th = shade(st, veil).b;
      if (!st.rev) {                                    /* 관제소가 잊었다 — 내 것이 있으면 그대로 올린다 */
        pending = null; alt = null; altAt = 0; drop = '';
        if (base.rev) settle(st);
        paint(); plan();
        return;
      }
      var cur = api.get(), over;
      if (st.held && !st.t && base.t) th = {rev: st.rev, k: st.k, t: base.t, s: base.s, f: th.f};      /* 저쪽 글이 비밀값이라 빠졌다 — 있던 글을 둔다 */
      /* 답을 못 받은 올리기가 사실은 닿았다 — 저쪽에서 고친 것이 아니니 그 뒤에 지운 글자를 되살리지 않는다 */
      var mineLater = later(st), m = !(lostSig && sig(st) === lostSig) ? merge(base, cur, th, mineLater) : cur;
      /* 실리는 동안 친 글은 저쪽 글을 못 보고 친 것이다 — 갈린 글로 안 치고 저쪽 글 뒤에 잇는다(이슈 #20851) */
      var more = late && m !== cur && th.t !== base.t && th.t !== cur.t && cur.t !== base.t ? added(base.t, cur.t, api.join) : '';
      if (more) m = {t: api.join(th.t, more), s: th.s || '', f: m.f, alt: ''};
      if (m.t !== cur.t && busy()) {
        waitT = setTimeout(resolve, Math.max(100, ime ? 500 : QUIET - (Date.now() - typed)));
        return;
      }
      pending = null; late = false; lostSig = '';                     /* 이 판으로 갈렸다 — 뒤에 같은 글이 또 오면 남이 되살린 것이다 */
      alt = st.alt || null; altAt = st.rev;
      if (drop && (!alt || alt.t !== drop)) drop = '';
      settle(st, veil);
      base = th;
      if (sig(m) !== sig(cur)) {
        var a = ta.selectionStart, b = ta.selectionEnd, on = typeof document !== 'undefined' && document.activeElement === ta;
        if (m.t !== cur.t) { ime = 0; ours = []; }      /* 남의 글로 갈렸다 — 앞서 올린 꼴은 다음에 누를 글의 것이 아니다 */
        api.set(m);
        last = m.t;
        if (on && m.t !== cur.t && typeof a === 'number' && ta.setSelectionRange) ta.setSelectionRange(caret(cur.t, m.t, a), caret(cur.t, m.t, b));
      }
      if (m.alt) lose(m.alt, mineLater ? st.kind : api.kind(), mineLater ? Date.now() - (st.ago || 0) : typed);
      over = m.f.length - UP_MAX;
      if (over > 0) lost(ids(m.f).filter(function(i){ return ids(th.f).indexOf(i) < 0; }).reverse(), over);      /* 이 화면이 더한 것 가운데 뒤엣것부터 파일로 되돌린다 */
      store(); paint(); plan();
    }

    /* ── 올리기 ── */
    function plan(){
      clearTimeout(pushT);
      if (!ready || off || hold || pushing || failT || rests()) return;
      var n = Date.now(), due = newsDue(), at = !want() ? due : owe || drop || must ? n : Math.min(typed + IDLE, (dirtyAt || n) + EVERY);
      if (!at) return;
      if (tries) at = tries < TRIES ? n : n + EVERY;
      else at = Math.max(at, answered + IDLE);         /* 답이 무엇이든 받자마자 또 올리지 않는다 */
      pushT = setTimeout(push, Math.max(0, at - n));
    }
    /* 따로 둔 글을 고치는 쓰기는 지금 판의 것을 읽은 뒤에 한다(`altAt`) — 글만 올린 답으로는 그 사이 붙은 진 글을 모른다.
       `bye` 가 참이면 가려지거나 떠나는 길이다 — 올리는 중이라도 그 뒤에 친 것을 한 번 보낸다. 앞 올리기가 닿았으면 판이 어긋나 버려지고 글은
       저장소에 남는다 */
    function push(bye){
      bye = bye === true;
      clearTimeout(pushT);
      if (!ready || off || hold || (pushing && !bye) || api.gone()) return;
      if (!pushing) { resolve(); if (pending) return; }      /* 치는 중이라 못 합친 판이 있다 — 또 받아 봐야 같은 것이고, 합친 뒤에 다시 온다 */
      if (!bye && (stale || ((owe || drop) && altAt < base.rev))) { stale = true; if (!pulling) pull(); return; }
      if (!pushing && !(want() || (newsDue() && (bye || newsDue() <= Date.now())))) return;
      var veil = !!under && !dirty(), c = veil ? under : mine(), x = sig(c), whole = altAt >= base.rev, a = altUp(), d = {rev: base.rev, t: c.t, s: c.s, f: c.f, ago: Math.max(0, Date.now() - typed), kind: api.kind(), scr: scr, pn: pn, c: ta.selectionStart || 0};
      if (pushing && (x === pushing.sig || x === tail || x === refused)) return;
      if (whole && owe) d.alt = {t: a.t, kind: a.kind, ago: Math.max(0, Date.now() - owe.at)};
      else if (whole && drop) d.alt = null;
      var up = news(), dead = heir();
      if (up !== '[]' || (told || '[]') !== '[]' || dead.length) { d.dev = nameOf(); d.up = JSON.parse(up); d.over = dead; }
      var body = 'token=' + encodeURIComponent(api.token()) + '&d=' + encodeURIComponent(JSON.stringify(d));
      var opt = {method: 'POST', body: body, headers: {'Accept': 'application/json', 'Content-Type': 'application/x-www-form-urlencoded'}};
      if (bye && body.length < KEEP_MAX) opt.keepalive = true;      /* 브라우저의 상한이 64KB 다 */
      ours.push(x);
      if (ours.length > 20) ours.shift();
      if (pushing) { tail = x; ask(api.url, opt, 15000); return; }
      var me = pushing = {sig: x, owe: whole ? owe : null, drop: whole ? drop : '', turn: turn, knew: known(), veil: veil};
      dirtyAt = 0; must = false;
      ask(api.url, opt, 15000).then(function(res){
        var j = res.j, by = tail;
        pushing = null; tail = ''; answered = Date.now();
        if (off) return;
        if (res.status && res.status < 500 && res.status !== 409) { told = up; toldAt = Date.now(); dead.forEach(function(k){ delete ups[k]; }); }
        if (res.status === 409 && j.now) { tries++; if (pending && pending.rev > j.now.rev) resolve(); else receive(j.now, me.knew); }
        else if (res.status === 200 && j.held === 'off') { stop(); return; }
        else if (res.status === 200 && (j.ok || j.held === 'secret')) wrote(me, c, a, j);
        else if (res.status >= 200 && res.status < 500 && res.status !== 409) {      /* 규칙을 못 읽었거나 꼴이 틀렸다 — 아무것도 안 적혔다 */
          tries = fails = 0;
          if (me.owe) { shun(me.owe); if (owe === me.owe) owe = null; }            /* 진 글 탓일 수 있다. 글만 다시 올린다 */
          else { refused = me.sig; held = j.held || ''; if (drop) { drop = ''; alt = a; } }
          store();
          if (j.rev) S.hint(j.rev);
        }
        else { lostSig = me.sig; failed(); return; }
        carry = false;
        if (res.status === 200) lostSig = by;
        paint();
        if (pending) resolve();
        if (behind()) pull();
        plan(); own();                                   /* 첫 상태를 이 답으로 받은 화면은 여기서야 듣기 시작한다 */
      });
    }
    /* 적혔다. 글과 진 글을 함께 실은 쓰기가 비밀값으로 거절되면 어느 쪽 탓인지 모른다 — 진 글을 이 기기에 두고 글만 다시 올려 가린다 */
    function wrote(me, c, a, j){
      var gone = j.gone || [], st = {rev: j.rev, k: j.k, t: c.t, s: c.s, f: c.f.filter(function(x){ return gone.indexOf(String(x.id)) < 0; })};
      tries = fails = 0; held = refused = '';
      if (j.held) st.t = st.s = '';
      if (j.held && me.owe) { shun(a); alt = null; must = true; }
      else {
        if (j.held) { held = j.held; refused = me.sig; }
        if (me.owe || me.drop) { alt = me.owe ? a : null; altAt = j.rev; }
      }
      if (owe === me.owe) owe = null;
      if (drop === me.drop) drop = '';
      if (me.turn === turn) Object.keys(went).forEach(function(i){ if (went[i] === 2) delete went[i]; });      /* 알렸다 — 뒤에 또 오면 그 첨부를 돌려받은 화면이 넣은 것이다 */
      took(j.rev);
      if (pending && pending.rev <= j.rev) pending = null;
      /* 떠난 뒤에 눌렀으면 그 글은 말풍선에 있다 */
      if (me.veil || sends.some(function(r){ return r.turn > me.turn; })) settle(st, me.turn < turn || mask(st));
      else { settle(st); sends.forEach(function(r){ if (r.sigs.indexOf(me.sig) >= 0) r.past = true; }); }
      if (gone.length) lost(gone);
      if (api.safe) api.safe(ids(st.f));
      store();
    }
    function failed(){
      clearTimeout(failT);
      var ms = REST[Math.min(fails++, REST.length - 1)];
      failAt = Date.now() + ms;
      failT = setTimeout(kick, ms);
    }
    /* 더 새 판이 있다고 들었거나, 끝난 보내기를 아직 서버의 상태로 확인하지 못했다 */
    function behind(){ return stale || seen !== got || sends.some(function(r){ return r.over; }); }
    /* 못 한 것을 다시 한다. 숨은 화면은 돌아왔을 때 한다 */
    function kick(){ if (off || !ready || away()) return; clearTimeout(failT); failT = 0; if (behind()) pull(); resolve(); plan(); feed(); }

    /* ── 받기 ── */
    function pull(){
      if (!ready || off || api.gone() || away()) return;
      if (pulling || pushing) { again = again || pulling; return; }      /* 올리는 답 뒤에 `seen` 을 다시 견준다 */
      pulling = true; again = false;
      var over = sends.filter(function(r){ return r.over; }), knew = known();
      ask(api.url + (got < 0 || stale ? '' : '?rev=' + got), {headers: {'Accept': 'application/json'}}, 10000).then(function(res){
        pulling = false;
        if (off) return;
        if (res.status !== 200 && res.status !== 304) { failed(); return; }
        fails = 0;
        if (res.status === 200) stale = false; else seen = got;
        if (res.status === 304 && over.length && under) stale = true;      /* 끝났는데 판이 그대로다 — 가려 둔 글이 관제소에 남아 있다. 다시 받아 본다 */
        else sends = sends.filter(function(r){ return over.indexOf(r) < 0; });      /* 끝난 뒤에 물은 답이다 — 있는 그대로 읽는다 */
        if (res.status === 200) receive(res.j, knew);
        if (again) pull();
        else if (behind()) setTimeout(function(){ if (behind()) pull(); }, 300);
        plan(); own();
      });
    }
    /* 흐름 요청이 못 기다리는 화면(자리가 찼다, 대화가 멎었다)만 — 바뀔 때까지 잠든 요청 하나를 따로 건다 */
    function own(){
      clearTimeout(ownT);
      if (owning || !ready || off || got < 0 || away() || api.gone() || api.waits()) return;
      if (ownAt > Date.now()) { ownT = setTimeout(own, ownAt - Date.now()); return; }      /* 흐름이 답할 때마다 불려도 쉬는 간격은 지킨다 */
      var t0 = Date.now(), knew = known(), me = owning = {ctl: ctl()};
      ask(api.url + '?wait=1&rev=' + got, {headers: {'Accept': 'application/json'}}, 30000, me.ctl).then(function(res){
        if (owning !== me) return;
        owning = null;
        if (res.status === 200) receive(res.j, knew);
        /* 자리가 없으면 곧바로 304 가 온다 — 쉬지 않으면 요청이 돈다 */
        ownAt = Date.now() + (res.status === 200 ? 200 : res.status === 304 && Date.now() - t0 > 1000 ? 0 : NOSLOT);
        own();
      });
    }
    function cutOwn(){ clearTimeout(ownT); var me = owning; owning = null; if (me && me.ctl) me.ctl.abort(); }
    function stop(){
      off = true; pending = null;
      [pushT, waitT, failT, ownT, feedT].forEach(clearTimeout);
      cutOwn(); land();
      words = {}; held = ''; alt = owe = keep = asked = null;
      line('alt', '');
      ups = {}; elsewhere();
    }

    /* ── 대화 면이 부르는 것 ── */
    /* 저장된 글과 파일이 되살아났다 — 이제 맞춘다 */
    S.start = function(){ if (ready || off) return; ready = true; pull(); feed(); };
    /* 이 창의 글 칸이나 첨부가 바뀌었다(코드가 바꾼 것도) — 저장소에도 적는다 */
    S.changed = function(){
      var t = api.get().t;
      if (off) return;
      if (t !== last) { last = t; typed = Date.now(); unask(); }
      tries = 0;
      if (dirty()) { if (!dirtyAt) dirtyAt = Date.now(); } else dirtyAt = 0;
      store();
      plan();
    };
    /* 저장소의 초안에 함께 적는 표시 — `r` 판, `g` 맞춘 꼴, `k` 열쇠, `e` 친 때, `a` 아직 관제소에 없는 진 글 {o 올릴 것, l 이 기기에만 둘 것} */
    S.mark = function(){
      if (off) return null;
      return {r: base.rev, g: sig(base), k: base.k, e: typed, a: owe || keep ? {o: owe, l: keep} : undefined};
    };
    S.clean = function(){ return off || !(dirty() || owe || keep); };      /* 저장소를 비워도 되나 */
    S.dirty = function(){ return !off && dirty(); };
    S.seen = function(){ return off ? null : seen; };
    /* 흐름의 응답이 서버의 판을 알려 왔다 */
    S.hint = function(rev){
      if (off || rev === null || !/^\d+$/.test(String(rev))) return;
      rev = +rev;
      if (rev === seen) return;                               /* 0 은 관제소가 잊은 것이다 */
      if (rev && rev < seen) { pull(); return; }              /* 늦게 온 머리거나, 관제소의 판이 뒤로 갔다. 물어보면 안다 */
      seen = rev;
      if (rev !== got && !pulling) pull();                    /* 받는 중이면 그 답과 견준다 */
    };
    /* 흐름의 응답을 그린 뒤마다 — 다시 해 볼 때가 지났으면 하고(재운 타이머는 늦는다), 기다리는 요청을 맞춘다 */
    S.look = function(){ if (failT && Date.now() >= failAt) kick(); if (api.waits()) cutOwn(); else own(); };
    /* 다른 창에만 있는 첨부를 두고 보내려는가 — 참이면 한 줄을 세웠으니 보내지 않는다. 한 번 더 누르면 거짓이다 */
    S.hasty = function(){
      if (off || !theirs.length) return false;
      if (!asked) { asked = {at: Date.now()}; line('ask', askHtml(theirs)); return true; }
      if (Date.now() - asked.at < TWICE) return true;
      unask();
      return false;
    };
    /* 보내기를 눌렀다 → 표. `fields` 는 폼에 싣는 것이고, 다시 올리기와 답을 잃은 뒤의 물음도 같은 것을 싣는다. `again` 은 앞 누름의 것 — 답을
       못 받은 같은 글을 다시 보내면 그 누름 그대로다 */
    S.press = function(again){
      var c = mine(), r = {k: again ? again.draft || '' : base.k, ids: ids(api.get().f), sig: sig(c), sigs: ours.concat(sig(c)), turn: ++turn, cut: false, past: false, over: false};
      r.fields = again || {dn: hex(), scr: scr, pn: String(++pn)};
      if (!again && (got >= 0 || base.rev)) r.fields.dv = String(base.rev);      /* 아무 판도 못 본 화면이다 — 0 을 실으면 전에 보낸 같은 말에 걸려 사라진다 */
      if (r.k) r.fields.draft = r.k;
      hold = r; late = false;
      land(); unask();                                  /* 올리던 파일은 이 폼에 실린다 */
      clearTimeout(pushT);
      return r;
    };
    /* 같은 글을 다른 길로 다시 내보낸다 — 누름만 새것이다. 보내기 차례(`pn`)는 그대로라 그 뒤에 친 글을 서버가 안 비운다 */
    S.fresh = function(r){ return Object.assign({}, r.fields, {dn: hex()}); };
    /* 말풍선이 글을 가져갔다 — 맞춘 것도 빈 것으로 친다. 이어 치는 글이 새 글이 된다 */
    S.cut = function(r){
      if (hold === r) hold = null;
      r.cut = true; sends.push(r);
      r.sigs.push(sig(base), sig(under || base));      /* 고쳐 누르기 앞에 서 있던 판도 이 누름이 갈음한 것이다 */
      ids(base.f).forEach(function(i){ if (r.ids.indexOf(i) < 0) went[i] = 2; });
      settle(under || base, true);
      ours = []; held = ''; refused = ''; dirtyAt = 0;
    };
    /* 끝났다 — `sent` 나갔다, `new` 글이 글 칸에 있고 새 글이다(그 열쇠로는 다른 글이 나갔거나, 들어갔는지 모른다), `back` 안 갔고 글이 글 칸에 있다. 글 칸을
       고친 뒤에 부른다 */
    S.done = function(r, how){
      if (!r || r.over) return;
      if (hold === r) hold = null;
      if (how === 'sent' && !r.cut) S.cut(r);
      r.over = true;
      if (how === 'sent') r.ids.forEach(function(i){ if (/^d/.test(i)) went[i] = 1; });
      if (how !== 'sent') sends = sends.filter(function(x){ return x !== r; });
      if (how === 'back' && under) settle(under, mask(under));
      /* 돌려받은 글과 그 누름이 실었던 첨부는 새로 친 것이다. 받아 둔 남의 첨부는 그대로 남의 것이다 — 함께 쥐면 나간 것이 또 나간다 */
      if (how === 'new') { base = strip(base); base.t = base.s = ''; base.f = base.f.filter(function(x){ return r.ids.indexOf(String(x.id)) < 0; }); under = null; typed = Date.now(); }
      last = api.get().t;
      if (off) return;
      if (how !== 'back') pull();
      resolve(); store(); paint(); plan(); feed();
    };
    S.picked = picked;
    S.land = land;                                      /* 떨어진 면의 올리기를 끊는다 */
    S.live = function(){ return !off; };
    S.secret = function(){ return held === 'secret'; };
    S.has = function(id){ return ids(base.f).indexOf(String(id)) >= 0; };      /* 관제소의 초안에 적힌 첨부인가 */
    S.pull = pull;
    /* 고친 것을 다 올린 뒤(못 닿거나 8초가 지나면 그대로) 이행한다 */
    S.flush = function(){
      var end = Date.now() + 8000;
      return new Promise(function(res){
        (function go(){
          if (off || failT || Date.now() > end || (ready && !pushing && !pending && !want())) { res(); return; }
          push();
          setTimeout(go, 100);
        })();
      });
    };
    S.stop = stop;

    if (api.slot) api.slot.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-dn]') : null, a = b ? altNow() : null;
      if (!a) return;
      e.preventDefault();
      var c = api.get();
      drop = alt ? alt.t : ''; owe = keep = null;
      if (b.getAttribute('data-dn') === 'join') { api.set({t: api.join(c.t, a.t), s: c.s, f: c.f}); S.changed(); }
      store(); paint(); plan();
    });
    ['compositionstart', 'compositionupdate'].forEach(function(t){ ta.addEventListener(t, function(){ ime = Date.now(); }); });
    ta.addEventListener('compositionend', function(){ ime = 0; });
    ta.addEventListener('blur', function(){ ime = 0; });
    if (typeof document !== 'undefined' && document.addEventListener) document.addEventListener('visibilitychange', function(){
      if (away()) { cutOwn(); push(true); return; }
      wake(); kick(); own();
    });
    if (W.addEventListener) { W.addEventListener('pagehide', function(){ push(true); }); W.addEventListener('online', function(){ if (!away()) { wake(); kick(); } }); }

    var d0 = api.stored(true), b0 = d0 && d0.g ? unsig(d0.g) : null;
    if (b0) base = {rev: d0.r || 0, k: d0.k || '', t: b0.t, s: b0.s, f: b0.f.filter(function(x){ return (api.held || []).indexOf(String(x.id)) < 0; })};      /* 말풍선의 기록에서 되살린 첨부는 이 창의 것이다 — 그 창이 가져가며 관제소에서 빠졌어도 안 버린다 */
    /* 앞 문서가 떠나며 올린 것은 답을 못 듣는다 — 적어 둔 그 꼴이 관제소에 서 있으면 남이 고친 것이 아니다. 첫 상태를 받기 전에 지운 글자를 되살리지 않는다(이슈 #20860) */
    if (d0 && b0 && sig(d0) !== d0.g) lostSig = sig(d0);
    if (d0 && d0.a) { owe = d0.a.o || null; keep = d0.a.l || null; }
    typed = Math.max(d0 ? d0.e === undefined ? d0.at || 0 : d0.e : 0, api.since || 0);
    if (api.late) { typed = Date.now(); late = !api.since && (!d0 || (b0 ? sig(d0) === d0.g : !d0.t)); }      /* 남긴 글이 아직 안 올라갔거나 답을 못 받은 글이 섞였으면 어디까지가 저쪽 글인지 모른다 */
    last = api.get().t;
    paint();
    return S;
  }
  window.WDDraft = {bind: bind, pure: {ids: ids, sig: sig, files: files, merge: merge, added: added, caret: caret, joinAlt: joinAlt, unsig: unsig}};
})();
