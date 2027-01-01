/* 설정 「PC 에 붙기」 카드(`#sec-term`, 이슈 #20898, `termset_view`) — 그 화면에만 싣는다. `web/termwire.js` 가 먼저 실린다.
   - 보내기: `data-post` 단추와 더하기·고치기 폼을 fetch 로 보내고 답의 카드로 제자리를 갈아 끼운다. 화면을 새로 열지 않는다 — 저장 폼에 적던 값이 있을 수 있다.
     물을 때 말한 셸(`data-held`)을 함께 보낸다. 서버는 그사이 더 열린 셸이 있으면 하지 않고 물음을 편 카드를 준다.
   - 고르개 셋은 그 칸 하나만 남긴다. 시간 둘은 설정 저장 길(`_live=1`, 204 만 성공), 도메인은 카드의 길(`domain`)이다. 못 남기면 고른 값을 되돌리고 말한다.
     여기서 닫으면 여기서 못 여는 화면에는 물음(`data-domain-ask`)이 그려져 있다 — 고르개는 제 값으로 되돌리고 그것을 편다.
   - 이 기기: 기기 열쇠는 브라우저에만 있어 서버는 어느 줄이 이 브라우저인지 모른다. 여기서 알아내 「이 기기」를 편다.
   - 허락하는 쪽: 받기를 열고(`open`), 숫자를 받은 기기가 있는지 2초마다 묻고(`seen`), 친 숫자를 보낸다(`enter`). 친 숫자는 어디에도 안 남긴다.
     「그만」(`stop`)은 답을 받고서야 상자를 접는다. 먼저 접으면 관제소는 받고 있는데 닫힌 것으로 보이고, 늦게 닿은 `stop` 이 새로 연 받기를 닫는다.
   - 적다 만 글(`data-draft`, web/keep.js): 되살아난 폼은 편다. 「그만」이면 버린다. */
(function(){
  'use strict';
  if (window._termset) return; window._termset = 1;
  var ID = 'sec-term', SEEN_MS = 2000, WAIT_MS = 60000, LOST = '관제소에 닿지 못했다. 잠시 뒤 다시 누른다.';
  var PORTS = {linux: '22', windows: '3389'};
  var wire = window.wdTermWire, me = null, busy = false, rx = null, seq = 0;

  function card(){ return document.getElementById(ID); }
  function q(s){ var c = card(); return c && c.querySelector(s); }
  function each(l, f){ Array.prototype.forEach.call(l, f); }
  function all(s, f){ var c = card(); if (c) each(c.querySelectorAll(s), f); }
  function keep(f){ if (window.wdKeep) f(window.wdKeep); }           /* 셸 번들은 이 파일보다 늦게 실린다 */
  function seeable(e){ return !!e && e.getClientRects().length > 0; }
  function focus(s){
    var c = card(), e = null;
    if (c) try { each(c.querySelectorAll(s), function(x){ if (!e && seeable(x)) e = x; }); } catch (x) { e = null; }
    if (e) { e.focus({preventScroll: true}); e.scrollIntoView({block: 'nearest'}); }
  }
  /* 주의 한 줄 — 빈 글이면 감춘다 */
  function say(p, text){ if (p) { p.hidden = !text; p.querySelector('span:last-child').textContent = text || ''; } }
  function lost(text){
    var b = q('[data-lost]');
    if (!b) return;
    b.hidden = !text;
    say(b.firstElementChild, text);
    if (text) b.scrollIntoView({block: 'nearest'});
  }

  /* ── 보내기 ── */
  function post(url, body, headers){
    var stop = new AbortController(), t = setTimeout(function(){ stop.abort(); }, WAIT_MS);
    return fetch(url, {method: 'POST', credentials: 'same-origin', cache: 'no-store', redirect: 'manual', body: body, headers: headers || {}, signal: stop.signal})
      .then(function(r){ return r.json().then(function(o){ return {code: r.status, o: o || {}}; }); })
      .catch(function(){ return {code: 0, o: {error: LOST}}; })
      .then(function(out){ clearTimeout(t); return out; });
  }
  function send(act, fields){
    var c = card(), b = new URLSearchParams(fields || {});
    b.set('token', c.getAttribute('data-token'));
    return post(c.getAttribute('data-url') + act, b);
  }
  /* 한 번에 하나 — 답이 카드를 갈기 전에 또 누른 것은 안 받는다 */
  function run(act, fields, at, done){
    if (busy) return;
    busy = true;
    if (at) at.setAttribute('aria-disabled', 'true');
    lost('');
    send(act, fields).then(function(out){
      busy = false;
      if (at) at.removeAttribute('aria-disabled');
      if (done) done(out);
      if (out.o.card) swap(out.o.card, out.o.focus);
      if (out.o.error && !out.o.field) lost(out.o.error);
    });
  }
  function swap(html, to){
    var old = card(), t = document.createElement('template'), log = q('details[open][data-log]'), f = q('[data-rx]'), typed = null;
    var end = q('[data-rx-end]'), why = end ? end.querySelector('span:last-child').textContent : '';      /* 받기가 닫힌 까닭 — 새 카드에도 남긴다 */
    t.innerHTML = html;
    var now = t.content.firstElementChild;
    if (!old || !now) return;
    if (rx && f) typed = [f.elements.code.value, f.elements.label.value];
    old.replaceWith(now);
    if (log) { var d = q('[data-log]'); if (d) d.open = true; }
    if (rx) {
      if (q('[data-rx-open]')) { f = q('[data-rx]'); if (typed) { f.elements.code.value = typed[0]; f.elements.label.value = typed[1]; } drawRx(); }
      else stopRx('');
    } else say(q('[data-rx-end]'), why);
    begin();
    if (to) focus(to);
  }

  /* ── 이 기기 ── */
  function mark(){
    var n = ++seq;
    Promise.resolve(wire ? wire.device() : null).catch(function(){ return null; }).then(function(d){
      if (n !== seq) return;
      me = d ? d.id : null;
      var here = false;
      all('[data-dev]', function(li){
        var mine = li.getAttribute('data-dev') === me;
        here = here || mine;
        each(li.querySelectorAll('[data-me]'), function(s){ s.hidden = !mine; });
      });
      var self = q('[data-self]');
      if (self) self.hidden = here;
    });
  }
  function self(b){
    if (busy || !wire) return;
    busy = true; b.setAttribute('aria-disabled', 'true');
    var bad = q('[data-self-bad]');
    say(bad, '');
    wire.pairSelf(b.getAttribute('data-label') || '').then(function(r){ return r === 'ok' ? '' : '직접 주소의 문에 등록한 기기가 아니라 허락하지 못했다'; },
                           function(e){ return e.status === 0 ? LOST : e.message + '. 허락하지 못했다'; })
      .then(function(why){
        busy = false; b.removeAttribute('aria-disabled');
        if (why) say(bad, why); else run('look', {}, null, function(out){ out.o.focus = '[data-act=rx]'; });
      });
  }

  /* ── 허락하는 쪽 ── */
  function step(name, body){
    return post((window.WD_BASE || '') + '/term/pair/' + name, JSON.stringify(body || {}),
                {'Content-Type': 'application/json', 'X-Watchdog-Token': card().getAttribute('data-token')});
  }
  function two(n){ return (n < 10 ? '0' : '') + n; }
  function hm(sec){ var d = new Date(sec * 1000); return two(d.getHours()) + ':' + two(d.getMinutes()); }
  function free(label){
    var have = {}, got = label;
    all('[data-dev]', function(li){ have[li.getAttribute('data-label')] = 1; });
    for (var i = 2; have[got]; i++) got = label + ' ' + i;
    return got;
  }
  /* 「이/가」 — 한글 이름만 받침을 본다 */
  function subj(w){ var c = w.charCodeAt(w.length - 1) - 0xac00; return c >= 0 && c < 11172 && c % 28 === 0 ? '가' : '이'; }
  function left(){ return Math.max(0, Math.ceil((rx.until - Date.now()) / 1000)); }

  function drawRx(){
    var f = q('[data-rx]'), b = q('[data-act=rx]'), s = rx && rx.seen;
    if (b) b.hidden = !!rx;
    if (!f) return;
    f.hidden = !rx;
    f.toggleAttribute('data-fresh-hold', !!rx);                         /* 숫자를 치는 동안 화면이 스스로 다시 받지 않게 */
    if (!rx) return;
    tick();
    say(f.querySelector('[data-rx-bad]'), rx.bad);
    var p = f.querySelector('[data-rx-say]'), name = f.elements.label;
    p.hidden = !!rx.bad;
    f.querySelector('[data-act=rx-stop]')[rx.stopping ? 'setAttribute' : 'removeAttribute']('aria-disabled', 'true');
    if (s) {
      var who = document.createElement('b');
      who.textContent = s.label;
      p.replaceChildren(who, ' ' + subj(s.label) + ' ' + hm(s.at) + ' 에 숫자를 받았다. 그 화면의 숫자를 친다.' + (s.left_tries ? '' : ' 이번이 마지막이다.'));
    } else p.textContent = '새 기기에서 터미널을 열면 「숫자 받기」가 떠 있다. 눌러서 나온 숫자를 여기에 친다.';
    if (s && rx.named !== s.label) { name.value = free(s.label); rx.named = s.label; }
    name.hidden = !s;
  }
  function tick(){
    var e = q('[data-rx] [data-left]'), n = left();
    if (e) e.textContent = Math.floor(n / 60) + ':' + two(n % 60);
  }
  function startRx(sec){
    stopRx('', true);
    rx = {until: Date.now() + sec * 1000, seen: null, bad: '', named: '', beat: 0, t: setInterval(beat, 1000), asking: false, sending: false, stopping: false, n: 0, entered: 0};
    var f = q('[data-rx]');
    if (f) { f.elements.code.value = ''; f.elements.label.value = ''; }
    drawRx();
    look();
  }
  /* 상자를 접는다. `why` 는 닫힌 까닭 — 목록 위에 남는다 */
  function stopRx(why, quiet){
    if (rx) clearInterval(rx.t);
    rx = null;
    var f = q('[data-rx]'), had = f && f.contains(document.activeElement);
    if (f) { f.elements.code.value = ''; f.removeAttribute('data-rx-open'); }
    drawRx();
    say(q('[data-rx-end]'), why);
    if (had && !quiet) focus('[data-act=rx]');
  }
  var LATE = '5분이 지나 닫았다. 필요하면 「기기 허락하기」를 다시 누른다', SPENT = '세 번을 다 써서 닫았다. 필요하면 「기기 허락하기」를 다시 누른다';
  function beat(){
    if (!rx) return;
    tick();
    if (!left() && !rx.sending && !rx.stopping) return stopRx(LATE);
    if (++rx.beat * 1000 % SEEN_MS === 0) look();
  }
  function look(){
    var my = rx;
    if (!my || my.asking || my.sending || my.stopping) return;
    my.asking = true;
    var n = ++my.n;
    step('seen').then(function(out){
      my.asking = false;
      if (rx !== my || my.sending || my.stopping || out.code !== 200) return;          /* 끊긴 것은 다음 물음이 메운다 */
      if (n < my.entered) return;                                      /* 숫자를 보내기 전의 형편이다 — 그리면 「숫자가 다르다」가 지워진다 */
      if (!out.o.open) {                                               /* 터미널의 명령이나 다른 창이 끝냈거나, 새 기기가 마지막 차례를 그만뒀다 */
        stopRx(left() < 2 ? LATE : '받기가 닫혔다. 필요하면 「기기 허락하기」를 다시 누른다');
        /* 초점이 상자에 있었으면 방금 그 단추로 갔다 — 카드를 갈아도 거기 둔다. 다른 데 있었으면 안 뺏는다 */
        run('look', {}, null, function(o){ if (document.activeElement === q('[data-act=rx]')) o.o.focus = '[data-act=rx]'; });
        return;
      }
      var s = out.o.seen, was = my.seen;
      my.until = Date.now() + out.o.left * 1000;
      if (s && (!was || was.at !== s.at)) my.bad = '';
      my.seen = s;
      if (JSON.stringify(s) !== JSON.stringify(was)) drawRx();
    });
  }
  function enter(f){
    var my = rx, code = f.elements.code;
    if (!my || my.sending || my.stopping) return;
    my.sending = true;
    my.entered = ++my.n;
    var b = f.querySelector('[type=submit]');
    b.setAttribute('aria-disabled', 'true');
    step('enter', {code: code.value, label: f.elements.label.hidden ? '' : f.elements.label.value}).then(function(out){
      my.sending = false; b.removeAttribute('aria-disabled');
      if (rx !== my) return;
      var s = out.o.s;
      if (s === 'ok') { stopRx('', true); run('look', {}, null, function(o){ o.o.focus = '[data-act=rx]'; }); return; }
      if (s === 'shut') return stopRx(left() < 2 ? LATE : '받기가 닫혔다. 필요하면 「기기 허락하기」를 다시 누른다');
      if (s === 'no') {
        code.value = ''; my.seen = null;
        if (!out.o.open) return stopRx(SPENT);
        my.bad = '숫자가 다르다. 새 기기에서 「숫자 받기」를 다시 누르고 그 숫자를 친다. 앞으로 ' + out.o.left_tries + '번 더 할 수 있다';
      } else if (s === 'none') my.bad = '아직 숫자를 받은 기기가 없다. 새 기기에서 「숫자 받기」를 먼저 누른다';
      else my.bad = out.o.error || LOST;
      drawRx();
      code.focus();
    });
  }
  var halting = Promise.resolve();                                      /* 떠 있는 「그만」 — 상자가 다른 까닭으로 먼저 접혀도 그 답을 받고서 연다 */
  function haltRx(){
    var my = rx;
    if (!my || my.stopping) return;
    my.stopping = true;
    drawRx();
    halting = step('stop').then(function(out){
      my.stopping = false;
      if (rx !== my) return;
      if (out.code === 200) return stopRx('');
      if (out.code === 403 || out.code === 404) return refused();      /* 다른 창에서 껐거나 이 브라우저의 등록이 끊겼다 */
      my.bad = '그만두지 못했다. 아직 새 기기를 받고 있다. 「그만」을 다시 누른다';
      drawRx();
    });
  }
  /* 「그만」이 거절됐다 — 지금 형편으로 카드를 다시 그린다. 그것도 거절되면 상자를 접고 닫혔다고 말한다 */
  function refused(){
    var my = rx, f = q('[data-rx]'), had = f && f.contains(document.activeElement);
    return send('look').then(function(out){
      if (rx !== my) return;
      if (!out.o.card) return stopRx('받기가 닫혔다. 이 화면을 새로 고쳐 확인한다');
      swap(out.o.card);
      if (rx === my) drawRx();
      if (out.o.error) lost(out.o.error);
      if (had) focus('[data-act=rx],[data-post=on]');
    });
  }
  function openRx(b){
    if (busy) return;
    busy = true; b.setAttribute('aria-disabled', 'true');
    halting.then(function(){ return step('open'); }).then(function(out){
      busy = false; b.removeAttribute('aria-disabled');
      if (out.code !== 200) return say(q('[data-rx-end]'), out.o.error || LOST);
      startRx(out.o.left);
      focus('[data-rx] .tms-code');
    });
  }

  /* ── 펴고 접기 ── 목록마다 하나만 편다 */
  function panelOf(b){ var li = b.closest('li'); return li ? li.querySelector('[data-panel]') : q('form[data-for=""]'); }
  function openerOf(p){ var li = p.closest('li'); return li ? li.querySelector('[data-act=open]') : q('[data-act=new]'); }
  function shut(p, drop){
    if (drop && p.matches('form')) { p.reset(); errs(p); keep(function(K){ K.del(p.getAttribute('data-draft')); }); }
    p.hidden = true;
    var o = openerOf(p), none = q('[data-none]');
    if (o) o.hidden = false;
    if (none && p.getAttribute('data-for') === '') none.hidden = false;
  }
  function open(p){
    each(p.closest('.tms-blk').querySelectorAll('[data-panel]:not([hidden])'), function(x){ if (x !== p) shut(x); });       /* 적던 글은 기기에 남아 다시 펴면 선다 */
    p.hidden = false;
    var o = openerOf(p), none = q('[data-none]');
    if (o) o.hidden = true;
    if (none && p.getAttribute('data-for') === '') none.hidden = true;
    p.scrollIntoView({block: 'nearest'});
  }
  function errs(f, field, text){
    each(f.querySelectorAll('[aria-invalid]'), function(i){ i.removeAttribute('aria-invalid'); i.removeAttribute('aria-describedby'); });
    each(f.querySelectorAll('.tms-fe'), function(p){ say(p, ''); });
    say(f.querySelector('[data-bad]'), '');
    if (!text) return;
    var i = field && f.querySelector('input[type=text][name="' + field + '"]');
    if (!i) return say(f.querySelector('[data-bad]'), text);
    var p = document.getElementById(i.id + '-e');
    say(p, text);
    i.setAttribute('aria-invalid', 'true'); i.setAttribute('aria-describedby', p.id);
    i.focus();
  }

  /* ── 듣개 ── 카드를 통째로 가니 문서에 단다 */
  var ACT = {
    rx: openRx, self: self,
    'rx-stop': haltRx,
    'domain-no': function(b){ b.closest('[data-domain-ask]').hidden = true; q('select[name=term_domain]').focus(); },
    'new': function(){ var p = q('form[data-for=""]'); open(p); p.elements.name.focus(); },
    open: function(b){ var p = panelOf(b); open(p); (p.querySelector('input[type=text]') || p.querySelector('[data-post]')).focus(); },
    shut: function(b){ var p = b.closest('[data-panel]'), o = openerOf(p); shut(p, true); if (o) o.focus(); },
    'off-no': function(b){ b.closest('.tms-cf').remove(); var o = q('[data-post=off]'); o.hidden = false; o.focus(); },
    del: function(b){ var li = b.closest('li'), d = li.querySelector('[data-del]'); li.querySelector('[data-panel]').hidden = true; d.hidden = false; d.querySelector('[data-post]').focus(); },
    'del-no': function(b){ var li = b.closest('li'), p = li.querySelector('[data-panel]'); b.closest('[data-del]').hidden = true; open(p); p.querySelector('[data-act=del]').focus(); }
  };
  document.addEventListener('click', function(e){
    var b = e.target.closest && e.target.closest('#' + ID + ' :is([data-act],[data-post])');
    if (!b || b.getAttribute('aria-disabled') === 'true') return;
    var act = b.getAttribute('data-post');
    if (!act) return ACT[b.getAttribute('data-act')](b);
    var id = b.getAttribute('data-id') || '', f = {held: b.getAttribute('data-held') || ''};
    if (id) f.id = id;
    if (b.hasAttribute('data-name')) f.name = b.getAttribute('data-name');
    if (b.hasAttribute('data-value')) f.value = b.getAttribute('data-value');
    run(act, f, b, function(out){
      if (act === 'drop' && out.code === 200 && id === me && !(out.o.card || '').includes('data-dev="' + id + '"') && wire) wire.forget().catch(function(){});
      if (act === 'delete' && out.code === 200) keep(function(K){ K.del('term-pc:' + f.name); });
    });
  });
  document.addEventListener('submit', function(e){
    var f = e.target;
    if (!f.closest || !f.closest('#' + ID)) return;
    e.preventDefault();
    if (f.hasAttribute('data-rx')) return enter(f);
    var b = f.querySelector('[type=submit]');
    if (b.getAttribute('aria-disabled') === 'true') return;
    errs(f);
    run('save', new FormData(f), b, function(out){
      if (out.code === 200) keep(function(K){ K.done(f); K.del(f.getAttribute('data-draft')); });
      else if (!out.o.card) { errs(f, out.o.field, out.o.error || LOST); delete out.o.error; }
    });
  });
  document.addEventListener('change', function(e){
    var t = e.target;
    if (!t.closest || !t.closest('#' + ID)) return;
    if (t.name === 'kind') {                                            /* 손대지 않은 포트만 따라간다 */
      var p = t.form.elements.port, was = t.value === 'windows' ? 'linux' : 'windows';
      if (p.value.trim() === PORTS[was] || !p.value.trim()) { p.value = PORTS[t.value]; p.dispatchEvent(new Event('input', {bubbles: true})); }
    } else if (t.matches('[data-pick] select')) pick(t);
  });

  /* ── 고르개 ── 차례로 하나씩 보낸다: 닿는 차례가 고른 차례와 같아야 마지막 값이 남는다 */
  var line = Promise.resolve();
  function textOf(s, v){ var t = ''; each(s.options, function(o){ if (o.value === v) t = o.textContent; }); return t; }
  function pick(s){
    var v = s.value, name = s.name, token = card().getAttribute('data-token'), body = {token: token, _live: '1'}, own = name === 'term_domain', ask = own && q('[data-domain-ask]');
    if (ask) {
      each(s.options, function(o){ if (o.defaultSelected) s.value = o.value; });
      if (v !== s.value) { ask.hidden = false; ask.scrollIntoView({block: 'nearest'}); ask.querySelector('[data-post]').focus(); }
      return;
    }
    body[name] = v;
    line = line.then(function(){
      if (own) return send('domain', {value: v}).then(function(out){ return out.code === 200; });
      return fetch((window.WD_BASE || '') + '/settings/save', {method: 'POST', credentials: 'same-origin', cache: 'no-store', redirect: 'manual', body: new URLSearchParams(body)})
        .then(function(r){ return r.status === 204; }, function(){ return false; });
    }).then(function(ok){
      var now = q('select[name="' + name + '"]'), had = '';
      if (!now) return;
      each(now.options, function(o){ if (o.defaultSelected) had = o.value; });
      if (ok) each(now.options, function(o){ o.defaultSelected = o.value === v; });
      else if (now.value === v) now.value = had;
      if (now.value !== (ok ? v : had)) return;                        /* 그새 다시 골랐다 — 그 답이 말한다 */
      now.closest('[data-pick]').querySelector('.tms-was').textContent = !ok ? '저장하지 못했다 — 값은 그대로다' : had === v ? '' : '걸었다 — 전 값 ' + textOf(now, had);
    });
  }

  function begin(){
    mark();
    keep(function(K){
      K.restore(card());
      all('form[data-draft]', function(f){ if (f.querySelector('.kp-line')) open(f); });
    });
    var f = q('[data-rx-open]');
    if (f && !rx) step('seen').then(function(out){ if (!rx && out.code === 200 && out.o.open) startRx(out.o.left); });
  }
  if (!card()) return;
  if (window.wdKeep || document.readyState !== 'loading') begin(); else document.addEventListener('DOMContentLoaded', begin);
})();
