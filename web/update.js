/* 업데이트 화면(`/update`, 이슈 #20310) — `update_page.render_page` 가 밀기 엔진(`SWIPE_JS`)·거르기 칸(`FILTERBOX_JS`) 뒤에 인라인으로 싣는다.
   - 「업데이트 확인」 폼을 보내는 동안 머리 상태를 「업데이트 확인 중」(서버가 그려 둔 숨은 줄)으로 바꾼다. 두 번 보내지 않는다.
   - 「명령 복사」·「커밋 복사」(`data-up-copy`) — 클립보드에 쓰고 알림 한 줄.
   - 기록 거르기(판단 21·46) — 번호면 그 이슈, sha 꼴이면 머지 커밋, 아니면 제목. 번호·커밋이면 위에 이슈 단위 판정 줄(서버가 지은
     `data-up-verdict` 의 html), 0건이면 갈래마다의 빈 글(`data-miss-<꼴>` 의 `{q}` 자리) + 「거르기 지우기」. 거르는 동안은 맞은 묶음을 펴고
     「n건 더」 뒤 줄도 보인다. 칸 일(수·지우기·Esc·주소 q)은 `wdFilter.mount` 가 한다.
   - 줄 누름(판단 24·45): 행선지가 있는 줄은 링크, 없는 줄은 폰에서 상세 시트(`esqSwipe.detail`), 데스크톱에서 같은 내용의 창(<dialog>).
     폰 길게 누르기는 어느 줄이든 시트다(밀기 엔진 몫). 시트·창의 판정·머지 줄은 판정 재료에서 짓고, 동작은 줄의 숨은 `.up-menu` 복제다.
   - 「지금 업데이트」(이슈 #20311, 판단 10·11·59): 단추(`[data-up-go]`, `/confirm?name=update-now` 링크)를 누르면 서버가 그린
     `template[data-up-confirm]` 을 데스크톱은 창(<dialog>), 폰은 아래 시트(`esqSheet.open`)로 연다. 창 속 폼(`[data-up-gof]`)이 곧
     hard op 확인 폼이다 — 연 뒤 `esqFeel.K.again`(600ms) 안의 누름은 막고, 보낸 뒤 단추를 끈다. 「실행 로그 보기」는
     `template[data-up-logt]`(끝 40줄)를 같은 꼴로 연다. 첫 포커스는 취소·닫기, Esc 와 「취소」는 닫고 포커스를 연 자리로 돌린다.
   - 진행(머리 `[data-up-run]`): `GET /update/run` 을 2초마다 묻고(`data-up-runk` 의 `every`), 단계 칸의 class·머리 글·지난 초를
     서버가 준 글귀(`data-up-runk`)로 고쳐 쓴다. 못 닿으면(다시 켜는 중) 띠를 내고 계속 묻는다. 기록이 끝났거나 다른 기록이면 화면을
     새로 읽는다 — 성공·실패 꼴은 서버가 그린다(`/fresh` 기동 id 가 먼저 새로 읽어도 같다). 답이 90초(`stuck.after`) 넘게 없으면 함께 실려
     온 「아직 켜지지 않았다」 꼴(`stuck` — 글·명령 칸 html)로 바꿔 그리고 계속 묻는다(이슈 #20574 결정 24). 답이 오면 새로 읽는다.
   판정 재료 `{"p": {알약 열쇠: html}, "i": {이슈: [알약, 이 관제소 글, 둘째 줄 글, [머지 줄]]}, "s": {sha8: [이슈, 판, 알약, 둘째 줄 글]}}` —
   알약 html 은 서버가 지었다. 색 값·아이콘 이름을 들지 않는다. */
(function(){
  if (window._upd) return;
  window._upd = 1;
  var head = document.querySelector('[data-up-head]');

  function phone(){ return !!(window.esqSwipe && esqSwipe.phone && esqSwipe.phone()); }
  function say(t){
    if (window.esqSwipe && esqSwipe.toast) { esqSwipe.toast(t); return; }
    var d = document.createElement('div'); d.className = 'toast'; d.setAttribute('role', 'status'); d.textContent = t;
    document.body.appendChild(d); setTimeout(function(){ d.remove(); }, 2400);
  }

  /* 확인 중 — 폼은 그대로 보낸다(303 으로 화면이 다시 열린다) */
  document.addEventListener('submit', function(e){
    var f = e.target;
    if (!f || !f.matches || !f.matches('[data-up-check]')) return;
    if (f._sent) { e.preventDefault(); return; }
    f._sent = 1;
    if (head) {
      head.classList.add('up-checking');
      var c = head.querySelector('.up-chking'); if (c) c.hidden = false;
    }
  }, true);

  function copy(text){
    function fallback(){
      var ta = document.createElement('textarea'), ok = false;
      ta.value = text; ta.setAttribute('readonly', ''); ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select();
      try { ok = document.execCommand('copy'); } catch (_) { ok = false; }
      ta.remove();
      say(ok ? '복사했다' : '복사하지 못했다 — 글을 직접 골라 복사한다');
    }
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(function(){ say('복사했다'); }, fallback);
    else fallback();
  }

  var root = document.querySelector('[data-up-log]');
  var inp = document.querySelector('.up-ltool [data-wd-filter]');
  var V = {p: {}, i: {}, s: {}};
  try { V = JSON.parse((document.querySelector('[data-up-verdict]') || {}).textContent || '{}'); } catch (_) { V = {p: {}, i: {}, s: {}}; }
  V.p = V.p || {}; V.i = V.i || {}; V.s = V.s || {};
  function esc(t){ return String(t == null ? '' : t).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function pill(k){ return V.p[k] || ''; }
  /* 시트·창 안 내용 — 이 관제소 판정과 머지 줄(판단 24), 행선지 없는 줄이면 까닭 한 줄(판단 45) */
  function info(row){
    var d = V.i[row.getAttribute('data-i')], box = document.createElement('div');
    box.className = 'up-x';
    if (d) box.innerHTML = '<dl><dt>이 관제소</dt><dd>' + pill(d[0]) + ' ' + esc(d[1]) + '</dd>' +
      (d[2] ? '<dt>' + esc(d[2].split(':')[0]) + '</dt><dd>' + esc(d[2].split(': ').slice(1).join(': ')) + '</dd>' : '') +
      '<dt>머지</dt><dd class="up-num">' + (d[3] || []).map(esc).join('<br>') + '</dd></dl>';
    if (row.querySelector('button.up-row') && root) {
      var p = document.createElement('p'); p.className = 'up-mu'; p.textContent = root.getAttribute('data-noopen') || ''; box.appendChild(p);
    }
    return box;
  }

  document.addEventListener('click', function(e){
    var t = e.target; if (!t || !t.closest) return;
    var b = t.closest('[data-up-copy]');
    if (b) {
      if (b.closest('.sheet [data-sd]')) return;      /* 시트 안 복제 — 밀기 엔진이 원래 단추를 다시 누른다 */
      e.preventDefault(); copy(b.getAttribute('data-up-copy')); return;
    }
    if (t.closest('[data-pact="up-find"]') && inp) { inp.scrollIntoView({block: 'center'}); inp.focus(); return; }
    if (t.closest('[data-up-clear]') && inp && inp._wdFilter) { inp._wdFilter.set(''); inp.focus(); return; }
    var mo = t.closest('[data-up-more]');
    if (mo) {
      var g = mo.closest('[data-up-g]');
      if (g) { g._more = true; Array.prototype.forEach.call(g.querySelectorAll('[data-up-rest]'), function(r){ r.hidden = false; }); }
      mo.hidden = true; return;
    }
    var row = t.closest('button.up-row[data-up-sheet]');
    if (row && row.closest('.up-rw')) { e.preventDefault(); openRow(row.closest('.up-rw')); }
  });

  /* 행선지 없는 줄 — 폰은 상세 시트, 데스크톱은 같은 내용의 창 */
  function openRow(row){
    if (phone() && window.esqSwipe && esqSwipe.openRow && esqSwipe.openRow(row)) return;
    var d = document.querySelector('dialog.up-dlg');
    if (!d) { d = document.createElement('dialog'); d.className = 'up-dlg'; document.body.appendChild(d); }
    if (!d.showModal) return;
    d.innerHTML = '';
    var h = document.createElement('h3'), tt = row.querySelector('.up-tt');   /* row 는 껍데기 `.up-rw` */
    h.textContent = '#' + row.getAttribute('data-i') + ' ' + (tt ? tt.textContent : '');
    d.appendChild(h);
    d.appendChild(info(row));
    var bar = document.createElement('div'); bar.className = 'up-bar';
    var m = row.querySelector('.up-menu');
    if (m) Array.prototype.forEach.call(m.children, function(k){ bar.appendChild(k.cloneNode(true)); });
    var close = document.createElement('button'); close.type = 'button'; close.className = 'up-btn'; close.textContent = '닫기';
    close.addEventListener('click', function(){ d.close(); });
    bar.appendChild(close); d.appendChild(bar);
    d.showModal(); close.focus();
  }

  /* ── 지금 업데이트 — 확인 창·실행 로그 창(이슈 #20311) ── */
  function againMs(){ var f = window.esqFeel; return f ? f.K.again : 600; }   /* 모듈 없는 대역에서만 같은 값으로 물러선다 */
  var dlgEl = null, dlgFrom = null, sheetFrom = null, openedAt = 0;
  /* 연 자리가 사라졌을 때(「이 화면」 칸이 대신 눌렀다) 돌아갈 자리 — 이 폭에 그려진 첫 동작 단추 */
  function backTo(){
    var c = document.querySelectorAll('[data-up-go],[data-up-logb]');
    for (var i = 0; i < c.length; i++) if (c[i].getClientRects().length) return c[i];
    return null;
  }
  function closeDlg(){
    var d = dlgEl;
    if (!d) return;
    dlgEl = null;
    if (d.open) d.close();
    d.remove();
    if (window._kb0) _kb0.giveBack(d, dlgFrom, backTo());
    else if (dlgFrom && dlgFrom.focus) dlgFrom.focus();
  }
  function closeSheetHere(){
    if (!(window.esqSheet && esqSheet.isOpen())) return;
    esqSheet.close();
    var sh = document.querySelector('.sheet');
    if (window._kb0) _kb0.giveBack(sh, sheetFrom, backTo());
  }
  /* 서버가 그린 틀을 창(데스크톱)이나 아래 시트(폰)로 연다 — 연 층의 뿌리를 돌려준다 */
  function layer(sel){
    var t = document.querySelector(sel);
    if (!t) return null;
    var from = document.activeElement, label = t.getAttribute('data-label') || '';
    openedAt = Date.now();
    if (phone() && window.esqSheet) {
      var box = document.createElement('div'); box.innerHTML = t.innerHTML;
      var h = box.querySelector('h3'), title = h ? h.textContent : label;
      if (h) h.remove();
      var html = '<div class="shead sd-head"><b class="sd-t" tabindex="-1">' + esc(title) + '</b>' +
        '<button type="button" class="sclose" aria-label="닫기">×</button></div><div class="sd-body up-sb">' + box.innerHTML + '</div>';
      if (esqSheet.open(html, {label: label})) {
        sheetFrom = from;
        var s = document.querySelector('.sheet .up-sb'), f = s && (s.querySelector('[data-up-x]') || s.querySelector('button'));
        if (f) f.focus();
        return s;
      }
    }
    closeDlg();
    var d = document.createElement('dialog');
    d.className = 'up-dlg'; if (label) d.setAttribute('aria-label', label);
    d.innerHTML = t.innerHTML;
    document.body.appendChild(d);
    if (!d.showModal) { d.remove(); return null; }
    dlgEl = d; dlgFrom = from;
    d.addEventListener('close', function(){ if (dlgEl === d) closeDlg(); });
    d.showModal();
    var x = d.querySelector('[data-up-x]') || d.querySelector('button');
    if (x) x.focus();
    return d;
  }
  /* 창의 Esc — 맨 위 층 하나만(docs/dev-standards.md 1절). 폰 시트의 Esc 는 시트가 받는다 */
  window.addEventListener('keydown', function(e){
    if (dlgEl && window._kb0 && _kb0.takeEsc(e)) closeDlg();
  }, true);
  document.addEventListener('click', function(e){
    var t = e.target; if (!t || !t.closest) return;
    if (t.closest('[data-up-go]')) {
      if (layer('template[data-up-confirm]')) e.preventDefault();    /* 틀이 없으면 링크대로 /confirm 으로 간다 */
      return;
    }
    if (t.closest('[data-up-logb]')) {
      e.preventDefault();
      var L = layer('template[data-up-logt]'), pre = L && L.querySelector('.up-logp');
      if (pre) pre.scrollTop = pre.scrollHeight;                     /* 새 줄이 아래 — 끝에서 연다 */
      return;
    }
    if (t.closest('[data-up-x]')) { e.preventDefault(); if (dlgEl) closeDlg(); else closeSheetHere(); }
  });
  document.addEventListener('submit', function(e){
    var f = e.target;
    if (!f || !f.matches || !f.matches('[data-up-gof]')) return;
    if (f._sent || Date.now() - openedAt < againMs()) { e.preventDefault(); return; }   /* 창을 연 손이 주 단추까지 누른 것 */
    f._sent = 1;
    setTimeout(function(){ Array.prototype.forEach.call(f.querySelectorAll('button'), function(b){ b.disabled = true; }); }, 0);
  }, true);

  /* ── 진행 — 도는 실행 기록을 묻는다 ── */
  var runEl = head && head.hasAttribute('data-up-run') ? head : null;
  if (runEl) {
    var RK = {};
    try { RK = JSON.parse((document.querySelector('[data-up-runk]') || {}).textContent || '{}'); } catch (_) { RK = {}; }
    var rid = runEl.getAttribute('data-up-run'), step = +runEl.getAttribute('data-up-step') || 1;
    var el0 = +runEl.getAttribute('data-up-el') || 0, t0 = Date.now(), lost = false;
    var stuck = false, lostAt = 0, missAt = 0, GAP = 30000, WAIT = 10000;
    var band = document.querySelector('[data-up-band]'), ago = runEl.querySelector('[data-up-ago]'), h1 = runEl.querySelector('.up-st h1');
    var lis = Array.prototype.slice.call(document.querySelectorAll('[data-up-steps] li'));
    var every = +RK.every || 2000;
    function fill(tp, o){ return String(tp || '').replace(/\{(\w+)\}/g, function(_, k){ return o[k] == null ? '' : String(o[k]); }); }
    function paint(){
      if (stuck) return;
      if (ago && RK.ago) ago.textContent = fill(RK.ago, {s: el0 + Math.round((Date.now() - t0) / 1000)});
      var h = fill(RK.h, {n: step, s: (RK.steps || [])[step - 1] || ''});
      if (h1 && RK.h && h1.textContent !== h) h1.textContent = h;
      lis.forEach(function(li){
        var k = +li.getAttribute('data-k'), c = k < step ? 'done' : k === step ? 'now' : '';
        if (li.className !== c) li.className = c;
        if (c === 'now') li.setAttribute('aria-current', 'step'); else li.removeAttribute('aria-current');
      });
      if (band) band.hidden = !(lost || step === 3);
    }
    /* 90초 넘게 답이 없다 — 머리·단계·명령 칸을 함께 실려 온 꼴로 한 번 바꾼다. 묻기는 계속한다 */
    function showStuck(){
      var S = RK.stuck, st = runEl.querySelector('.up-st:not(.up-chking)'), ol = document.querySelector('[data-up-steps]');
      if (stuck || !S || !st) return;
      stuck = true;
      st.className = 'up-st ' + S.cls; st.setAttribute('data-up-stuck', '');
      var si = st.querySelector('.up-si'), box = h1 && h1.parentNode;
      if (si) { si.className = 'up-si'; si.innerHTML = S.icon; }
      if (box) {
        box.innerHTML = '<h1>' + esc(S.h) + '</h1>' + (S.p || []).map(function(t){ return '<p class="up-num">' + esc(t) + '</p>'; }).join('');
        h1 = box.querySelector('h1');
      }
      lis.forEach(function(li){
        var k = +li.getAttribute('data-k');
        li.className = k < 3 ? 'done' : k === 3 ? 'bad' : '';
        if (k === 3) li.setAttribute('aria-current', 'step'); else li.removeAttribute('aria-current');
      });
      if (band) band.hidden = true;
      if (ol) ol.insertAdjacentHTML('afterend', S.cmd || '');
    }
    /* 답이 없던 시간 — 화면이 잠들었다 깨면(물음 사이가 뜨면) 처음부터 다시 잰다: 폰을 깨우자마자 「안 켜졌다」고 하지 않는다 */
    function miss(){
      var now = Date.now();
      if (!lost || now - missAt > GAP) lostAt = now;
      lost = true; missAt = now;
      if (RK.stuck && now - lostAt >= RK.stuck.after * 1000 && navigator.onLine !== false) showStuck();
      paint(); setTimeout(poll, every);
    }
    function poll(){
      var ac = window.AbortController ? new AbortController() : null, tm = ac && setTimeout(function(){ ac.abort(); }, WAIT);
      fetch((window.WD_BASE || '') + (RK.path || '/update/run'), {credentials: 'same-origin', cache: 'no-store', signal: ac ? ac.signal : undefined})
        .then(function(r){ if (!r.ok) throw new Error(String(r.status)); return r.json(); })
        .then(function(j){
          var r = j && j.run;
          clearTimeout(tm);
          if (stuck || !r || r.id !== rid || r.ended || !j.running) { location.reload(); return; }
          lost = false;
          step = Math.min(Math.max(+r.step || step, 1), (RK.steps || []).length || 4);
          paint(); setTimeout(poll, every);
        }, function(){ clearTimeout(tm); miss(); });                        /* 다시 켜는 중 — 띠를 내고 계속 묻는다 */
    }
    setInterval(paint, 1000);
    setTimeout(poll, every);
  }

  if (window.esqSwipe && esqSwipe.detail) {
    esqSwipe.detail('[data-up-log]', '.up-rw', {title: '.up-tt', meta: '.up-l2', menu: '.up-menu > *', key: 'data-i',
      group: '[data-up-g]',
      go: function(row){ return row.querySelector('a.up-row[href]'); },
      open: function(sheet, row){
        var b = sheet.querySelector('.sd-body');
        if (b) { var old = b.querySelector('.up-x'); if (old) old.remove(); b.insertBefore(info(row), b.firstChild); }
      }});
  }

  if (!root) return;
  var judge = document.querySelector('[data-up-judge]'), miss = root.querySelector('[data-up-miss]');
  var groups = Array.prototype.slice.call(root.querySelectorAll('[data-up-g]')), filtering = false;

  function parse(q){
    q = String(q || '').trim();
    if (!q) return null;
    var m = /^#?(\d{1,7})$/.exec(q);
    if (m) return {t: 'num', v: String(parseInt(m[1], 10))};
    if (/^[0-9a-f]{6,40}$/i.test(q)) return {t: 'sha', v: q.toLowerCase().slice(0, 8)};
    return {t: 'text', v: q.toLowerCase()};
  }
  function hitRow(r, Q){
    if (Q.t === 'num') return r.getAttribute('data-i') === Q.v;
    if (Q.t === 'sha') return (r.getAttribute('data-shas') || '').split(' ').some(function(s){ return s && (s.indexOf(Q.v) === 0 || Q.v.indexOf(s) === 0); });
    var t = r.querySelector('.up-tt');
    return (t ? t.textContent.toLowerCase() : '').indexOf(Q.v) >= 0 || (r.getAttribute('data-i') || '').indexOf(Q.v) >= 0;
  }
  function line2(t){ return t ? '<div class="up-mu">' + esc(t) + '</div>' : ''; }
  function numVerdict(v){
    var d = V.i[v];
    return d ? '<div><b>#' + esc(v) + '</b> — 이 관제소: ' + pill(d[0]) + ' ' + esc(d[1]) + '</div>' + line2(d[2]) : '';
  }
  function shaVerdict(v){
    for (var k in V.s) {
      if (!Object.prototype.hasOwnProperty.call(V.s, k) || !(k.indexOf(v) === 0 || v.indexOf(k) === 0)) continue;
      var d = V.s[k];
      return '<div><b class="up-sha">' + esc(k) + '</b> — #' + esc(d[0]) + (d[1] ? ' 판 ' + esc(d[1]) : '') + ' 의 머지 · 이 관제소: ' +
        pill(d[2]) + '</div>' + line2(d[3]);
    }
    return '';
  }
  function rows(g){ return Array.prototype.slice.call(g.querySelectorAll('.up-rw')); }

  function apply(q){
    var Q = parse(q), n = 0;
    if (Q && !filtering) groups.forEach(function(g){ g._open = g.open; });
    filtering = !!Q;
    groups.forEach(function(g){
      var mo = g.querySelector('[data-up-more]');
      if (!Q) {
        g.hidden = false;
        if (g._open !== undefined) g.open = g._open;
        rows(g).forEach(function(r){ r.hidden = r.hasAttribute('data-up-rest') && !g._more; r.classList.remove('up-hit'); });
        if (mo) mo.hidden = !!g._more;
        return;
      }
      if (g.hasAttribute('data-up-nonotes')) { g.hidden = true; return; }
      var k = 0;
      rows(g).forEach(function(r){
        var ok = hitRow(r, Q);
        r.hidden = !ok; r.classList.toggle('up-hit', ok && Q.t === 'sha');
        if (ok) k++;
      });
      if (mo) mo.hidden = true;
      g.hidden = !k;
      if (k) g.open = true;
      n += k;
    });
    var jh = Q && n ? (Q.t === 'num' ? numVerdict(Q.v) : Q.t === 'sha' ? shaVerdict(Q.v) : '') : '';
    if (judge) { judge.innerHTML = jh; judge.hidden = !jh; }
    var none = !!Q && !n;
    root.classList.toggle('up-zero', none);
    if (miss) {
      miss.hidden = !none;
      var p = miss.querySelector('[data-up-misst]');
      if (none && p) p.textContent = (miss.getAttribute('data-miss-' + Q.t) || '').split('{q}').join(String(q).trim());
    }
    return {n: n};
  }

  if (window.wdFilter && inp) {
    wdFilter.mount(inp, {
      apply: apply,
      zero: function(){ return []; },               /* 빈 글은 이 화면의 것(판단 46) — 칸 모듈의 0건 줄을 쓰지 않는다 */
      names: function(){
        var out = [];
        groups.forEach(function(g){ rows(g).forEach(function(r){ if (!r.hidden && !g.hidden) { var t = r.querySelector('.up-tt'); if (t) out.push(t); } }); });
        return out;
      },
      top: function(){
        for (var i = 0; i < groups.length; i++) {
          if (groups[i].hidden) continue;
          var r = rows(groups[i]).filter(function(x){ return !x.hidden; })[0];
          if (r) { var a = r.querySelector('a.up-row[href]'); if (a) return a.getAttribute('href'); openRow(r); return false; }
        }
        return false;
      }
    });
  }
})();
