(function(){
  /* 보내기 전 글 — 예약 발송·임시저장(이슈 #20289 판 2). `talkview` 페이지가 `SESSIONCHAT_JS`·`TALKMENU_JS` 뒤에, `/requests` 가
     `MYREQ_JS` 뒤에 인라인으로 싣는다. 이 앞부분은 DOM 을 모르는 순수 판단(프리셋 시각·시각 고르개 범위·메뉴 줄 가르기)이고
     `window.WDTalkSched` 로 내놓는다(시험: tests/test_talksched_js.py). 메뉴 마크업은 서버 `chatsched_view.menu_html` 이 짓고 여기와
     `web/sessionchat.js`(작성 줄 메뉴)는 `prep` 으로 열 때마다 지금 상태·지금 시각에 맞춘다. 서버 계약은 판 1 계획서 「판 2 넘김」
     (`POST /issues/<n>/sessionchat` 의 `when=kept|sched`, `…/sessionchat/keep/{when,send,delete,take}`).
     정본: specs/2026-12-11-20253-pan2-mockups/decisions.md 판단 1~20·35~41, 빈칸 10·14·15. */
  if (typeof window === 'undefined' || window.WDTalkSched) return;

  var TODAY18_BEFORE = 17;
  var NAMES = [['tom9', '내일 09:00'], ['today18', '오늘 18:00'], ['hour', '1시간 뒤']];
  var UNDO_MS = 10000;                 /* 지우기 되돌리기 유예(손맛 값 「되돌리기 유예」) — 공용 `esqFeel.K.undo` 가 있으면 그것 */
  var EMPTY_MS = 2000;                 /* 빈 글 칸 안내 남는 시간(판단 41) */
  var T = {
    deleted: '지웠다', kept: '쓰던 글은 임시저장했다', edit: '글 칸으로 옮겼다 — 고쳐서 보낸다',
    late: '그새 바뀌었다 — 화면을 다시 그렸다', lost: '관제소에 닿지 않았다', fail: '예약을 걸지 못했다',
    pickBad: '보낼 시각은 5분 뒤부터 7일 안이다', sent: '보냈다', waking: '세션을 깨우는 중이다 — 깨면 이 글을 읽는다',
    gone: '이미 지웠다', limit: '계정 한도로 미뤘다 — 계정 여유가 생기면 보낸다',
    sched: '예약을 걸었다', keep: '임시저장했다'
  };

  function pad(n){ return (n < 10 ? '0' : '') + n; }
  /* Date → `YYYY-MM-DDTHH:MM`(기기 시각 고르개 꼴, 서버 `chatsched.due_of` 가 받는 꼴) */
  function iso(d){ return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + 'T' + pad(d.getHours()) + ':' + pad(d.getMinutes()); }
  /* Date → 오른쪽 칸 꼴 `MM-DD HH:MM`(판단 7 — 늘 한 꼴) */
  function md(d){ return pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()); }
  /* 예약 프리셋(판단 7, 서버 `chatsched_view.presets` 와 같은 셈) — now(ms) → [{k, name, due, right, on}]. 「오늘 18:00」은 17시 전만 */
  function presets(now){
    var n = new Date(+now); n.setSeconds(0, 0);
    var t9 = new Date(+n); t9.setDate(t9.getDate() + 1); t9.setHours(9, 0, 0, 0);
    var t18 = new Date(+n); t18.setHours(18, 0, 0, 0);
    var h1 = new Date(+n + 3600000);
    var at = {tom9: t9, today18: t18, hour: h1};
    return NAMES.map(function(x){
      var d = at[x[0]];
      return {k: x[0], name: x[1], due: iso(d), right: md(d), on: x[0] !== 'today18' || n.getHours() < TODAY18_BEFORE};
    });
  }
  /* 시각 고르개 범위(판단 8) — now(ms)·서버 상수(초) → {min, max, def}. 아래 끝은 다음 분으로 올린다(5분 뒤를 넘게), 처음 값은 1시간 뒤 */
  function range(now, minSec, maxSec){
    var lo = new Date(+now + minSec * 1000); if (lo.getSeconds() || lo.getMilliseconds()) { lo.setSeconds(0, 0); lo = new Date(+lo + 60000); }
    var hi = new Date(+now + maxSec * 1000), d = new Date(+now + 3600000);
    return {min: iso(lo), max: iso(hi), def: iso(d)};
  }
  /* 고른 시각이 범위 안인가 — 글은 `YYYY-MM-DDTHH:MM` 이라 글자 차례가 곧 시각 차례다 */
  function inRange(v, r){ return /^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(String(v || '')) && v >= r.min && v <= r.max; }
  /* `data-in` 낱말로 줄이 서나(서버 `chatsched_view._hidden` 의 거꾸로) — busy 는 일하는 중, idle 은 쉬는 중, lim 은 계정 한도일 때 */
  function shows(inn, mode, lim){
    var t = String(inn || '').split(/\s+/).filter(Boolean);
    if (!t.length) return true;
    if (t.indexOf('lim') >= 0) return !!lim;
    return t.indexOf(mode) >= 0;
  }
  /* 메뉴를 지금에 맞춘다 — `o` = {mode: 'idle'|'busy', lim, now(ms)}. 줄 숨김(`data-in`), 프리셋 시각과 「오늘 18:00」 숨김, 시각 고르개
     범위와 처음 값(닫아 둔다). 고르개가 없는 대역 DOM 도 견딘다 */
  function prep(menu, o){
    if (!menu || typeof menu.querySelectorAll !== 'function') return;
    o = o || {};
    var now = o.now === undefined ? Date.now() : o.now, mode = o.mode || 'idle';
    if (menu.setAttribute) menu.setAttribute('data-mode', mode);
    Array.prototype.forEach.call(menu.querySelectorAll('[data-in]'), function(el){ el.hidden = !shows(el.getAttribute('data-in'), mode, o.lim); });
    var ps = {};
    presets(now).forEach(function(p){ ps[p.k] = p; });
    Array.prototype.forEach.call(menu.querySelectorAll('[data-pk]'), function(el){
      var p = ps[el.getAttribute('data-pk')];
      if (!p) return;
      el.setAttribute('data-due', p.due);
      el.hidden = !p.on;
      var r = el.querySelector ? el.querySelector('.r') : null;
      if (r && r.textContent !== p.right) r.textContent = p.right;
    });
    var dt = menu.querySelector('.tk-lpdt'), inp = dt && dt.querySelector ? dt.querySelector('input') : null;
    if (dt) dt.hidden = true;
    var pk = menu.querySelector('[data-when=pick]');
    if (pk && pk.setAttribute) pk.setAttribute('aria-expanded', 'false');
    if (inp) {
      var r = range(now, +inp.getAttribute('data-min') || 300, +inp.getAttribute('data-max') || 604800);
      inp.min = r.min; inp.max = r.max;
      if (!inRange(inp.value, r)) inp.value = r.def;
    }
  }
  /* 메뉴의 고를 수 있는 줄(위 → 아래, 보이는 것만) — ↑↓ 가 이 차례로 옮긴다. 숨은 묶음 안 줄은 뺀다 */
  function rows(menu){
    if (!menu || typeof menu.querySelectorAll !== 'function') return [];
    return Array.prototype.filter.call(menu.querySelectorAll('[role=menuitem]'), function(el){
      for (var x = el; x && x !== menu; x = x.parentNode) if (x.hidden) return false;
      return true;
    });
  }
  /* ↑↓ 한 걸음 — 끝에서 멈춘다. 초점이 메뉴 밖이면 ↑ 는 끝 줄, ↓ 는 첫 줄 */
  function step(list, cur, key){
    var i = list.indexOf(cur);
    if (!list.length) return null;
    if (i < 0) return key === 'ArrowUp' ? list[list.length - 1] : list[0];
    return list[key === 'ArrowUp' ? Math.max(0, i - 1) : Math.min(list.length - 1, i + 1)];
  }
  /* 응답 → 알림 줄 글(성공) — 「지금 보내기」가 한도로 미뤄졌으면 그 말 */
  function okText(op, j){
    if (op === 'send') return j && j.state === 'sched' && j.reason === 'limit' ? T.limit
      : j && (j.state === 'waking' || j.state === 'held') ? T.waking : T.sent;     /* 깨우는 중은 아직 안 보냈다 */
    if (op === 'when') return j && j.state === 'kept' ? T.keep : T.sched;
    return '';
  }
  window.WDTalkSched = {presets: presets, range: range, inRange: inRange, shows: shows, prep: prep, rows: rows, step: step,
                        iso: iso, md: md, okText: okText, T: T};

  /* ── 화면에 붙이기 ───────────────────────────────────────────────────────────────────────────────────────── */
  function q1(el, s){ return el && typeof el.querySelector === 'function' ? el.querySelector(s) : null; }
  function qa(el, s){ return el && typeof el.querySelectorAll === 'function' ? Array.prototype.slice.call(el.querySelectorAll(s)) : []; }
  function klass(el, c, on){ if (el && el.classList) { if (on) el.classList.add(c); else el.classList.remove(c); } }
  function feel(){ return window.esqFeel || null; }
  function undoMs(){ var f = feel(); return f && f.K && f.K.undo ? f.K.undo : UNDO_MS; }
  function base(){ return window.WD_BASE || ''; }
  function phoneNow(){ try { return !!(window.matchMedia && window.matchMedia('(max-width:1179px) and (pointer:coarse),(max-width:767px)').matches); } catch (x) { return false; } }
  /* urlencoded POST → {status, j} — 안 닿으면 status 0 */
  function postForm(url, data){
    var parts = [];
    Object.keys(data || {}).forEach(function(k){ parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(data[k])); });
    return fetch(url, {method: 'POST', body: parts.join('&'), credentials: 'same-origin',
                       headers: {'Accept': 'application/json', 'Content-Type': 'application/x-www-form-urlencoded'}})
      .then(function(r){ return r.text().then(function(t){ var j = null; try { j = JSON.parse(t); } catch (x) { j = null; }
        return {status: r.status, j: j && typeof j === 'object' ? j : {}}; }); })
      .catch(function(){ return {status: 0, j: {}}; });
  }

  /* 유예 중인 지우기(대화 면·「내 요청」 함께) — 열쇠 → {url, data, timer, onDone}. 10초가 지나면 보내고, 쪽이 숨거나(visibilitychange
     hidden) 떠나면(pagehide) 그 자리에서 beacon 으로 보낸 뒤 비운다(bfcache 로 돌아와 두 번 지우지 않게). 쪽을 다시 읽거나 다른 곳으로 가기
     전에는 `flushDels` 로 먼저 보낸다. 보낸 뒤의 되돌리기는 아무 일도 안 하고 「이미 지웠다」다(`undoDel` 이 거짓) */
  var pendDel = {};
  function delLater(key, url, data, onDone){
    if (pendDel[key]) return false;
    var d = pendDel[key] = {url: url, data: data, onDone: onDone, timer: 0};
    d.timer = setTimeout(function(){ fireDel(key, false); }, undoMs());
    return true;
  }
  function fireDel(key, beacon){
    var d = pendDel[key];
    if (!d) return;
    delete pendDel[key];
    clearTimeout(d.timer);
    if (beacon) {
      var ok = false;
      try { ok = !!(navigator.sendBeacon && navigator.sendBeacon(d.url, new URLSearchParams(d.data))); } catch (x) { ok = false; }
      if (!ok) postForm(d.url, d.data);
      if (d.onDone) d.onDone(null);
      return;
    }
    postForm(d.url, d.data).then(function(res){ if (d.onDone) d.onDone(res); });
  }
  function undoDel(key){
    var d = pendDel[key];
    if (!d) return false;
    clearTimeout(d.timer);
    delete pendDel[key];
    return true;
  }
  function flushDels(){ Object.keys(pendDel).forEach(function(k){ fireDel(k, true); }); }
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('visibilitychange', function(){ if (document.visibilityState === 'hidden') flushDels(); });
    window.addEventListener('pagehide', flushDels);
  }

  /* 뜨는 메뉴 하나(보내기 전 말풍선·「내 요청」 판의 「보내는 때」) — 누른 손잡이 곁에 뜬다. 넓은 창은 손잡이 위(자리가 없으면 아래),
     폰은 화면 바닥에 붙는다(CSS `data-at=ph`). 들고 남은 `esqFeel.enter`·`leave`(빠진 뒤 숨김). Esc·바깥 누름에 닫히고 초점을 연
     손잡이로 돌린다. `pick(when, el)` 이 고른 줄을 받는다 */
  function floater(menu, pick){
    var at = null, gone = false, openAt = 0;
    function place(b){
      var s = menu.style, W = window.innerWidth || 1280, H = window.innerHeight || 800, r = null, ph = phoneNow();
      try { r = b && b.getBoundingClientRect ? b.getBoundingClientRect() : null; } catch (x) { r = null; }
      s.top = s.bottom = s.left = s.right = s.maxHeight = '';
      if (!ph && r) {
        var up = r.top > H / 2;
        if (up) { s.bottom = Math.round(H - r.top + 8) + 'px'; s.maxHeight = Math.round(Math.max(200, r.top - 16)) + 'px'; }
        else { s.top = Math.round(r.bottom + 8) + 'px'; s.maxHeight = Math.round(Math.max(200, H - r.bottom - 16)) + 'px'; }
        /* 이슈 화면 묶음의 손잡이는 본문 왼쪽 끝에 있다 — 오른쪽 끝에 맞추면 메뉴가 레일 밑으로 들어가 끝 줄(「지우기」)이 가린다 */
        var lead = b.closest && b.closest('[data-unsent-box]') ? r.left : r.right - 300;
        s.left = Math.round(Math.max(8, Math.min(lead, W - 308))) + 'px';
      }
      menu.setAttribute('data-at', ph ? 'ph' : 'pop');
    }
    function open(b, o, key){
      if (at) shut(true);
      at = b; gone = false; openAt = Date.now();
      prep(menu, o);
      place(b);
      menu.hidden = false;
      if (b && b.setAttribute) b.setAttribute('aria-expanded', 'true');
      var f = feel(); if (f && f.enter) f.enter(menu);
      var first = key ? q1(menu, '[data-when=kept]') : null;
      try { (first || menu).focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ }
    }
    function shut(quiet){
      if (!at) return;
      var b = at; at = null;
      if (b && b.setAttribute) b.setAttribute('aria-expanded', 'false');
      var f = feel();
      if (f && f.leave) { gone = true; f.leave(menu).then(function(){ if (!at) { gone = false; menu.hidden = true; } }); }
      else menu.hidden = true;
      if (!quiet && b && b.focus) try { b.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ }
    }
    if (!menu.hasAttribute('tabindex')) menu.setAttribute('tabindex', '-1');
    menu.addEventListener('click', function(e){
      var x = e.target && e.target.closest ? e.target.closest('[data-lp],[data-when]') : null;
      if (!x || gone) return;
      if (x.getAttribute('data-lp') === 'close') { shut(); return; }
      var w = x.getAttribute('data-when');
      if (w === 'pick') {
        var dt = q1(menu, '.tk-lpdt'), on = !!(dt && dt.hidden);
        if (dt) dt.hidden = !on;
        x.setAttribute('aria-expanded', on ? 'true' : 'false');
        var inp = q1(dt, 'input');
        if (on && inp) { try { inp.focus(); if (inp.showPicker) inp.showPicker(); } catch (y) { /* 고르개를 못 연다 — 칸에 친다 */ } }
        return;
      }
      var b = at;
      shut(true);
      pick(w, x, b);
    });
    menu.addEventListener('keydown', function(e){
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); shut(); return; }
      if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
      if (e.target && e.target.tagName === 'INPUT') return;
      e.preventDefault();
      var n = step(rows(menu), document.activeElement, e.key);
      if (n && n.focus) n.focus();
    });
    function outside(e){
      if (!at || Date.now() - openAt < 600) return;
      if (menu.contains(e.target) || (at.contains && at.contains(e.target))) return;
      shut(true);
    }
    document.addEventListener('pointerdown', outside, true);
    return {open: open, shut: shut, off: function(){ shut(true); document.removeEventListener('pointerdown', outside, true); }, isOpen: function(){ return !!at; }, anchor: function(){ return at; },
            picked: function(){ var i = q1(menu, '.tk-lpdt input'); return i ? i.value : ''; }};
  }
  /* 고른 시각 칸의 값 — 범위 밖이면 null(서버도 400 이지만 먼저 말한다) */
  function pickedDue(menu){
    var inp = q1(menu, '.tk-lpdt input');
    if (!inp) return null;
    var r = range(Date.now(), +inp.getAttribute('data-min') || 300, +inp.getAttribute('data-max') || 604800);
    return inRange(inp.value, r) ? inp.value : null;
  }

  /* ── 대화 면 ───────────────────────────────────────────────────────────────────────────────────────────────
     흐름 끝 보내기 전 말풍선(`.ln.pre[data-pre]`, 서버 `chatsched_view.pre_lines`)의 [보내는 때 ^]·[고치기]·[다시 보내기], 접힌 한 줄
     (`.tk-prefold`), 지우기의 10초 되돌리기(그동안 말풍선을 숨기고, 유예가 끝나거나 쪽을 떠날 때 `keep/delete`), 알림 링크
     `#m-<mid>` 도착, 「내 요청」의 「대화에서 고치기」(`?edit=<id>`). 알림은 ⋮ 메뉴 알림 줄(`root.tkMenu.note` — 지금 줄 바로 위)이다.
     409(그새 보냈거나 바뀜)면 흐름을 다시 받고 짧게 알린다 */
  function bindTalk(root){
    if (!root || root.tkSched || !root.scApi || !root.classList || !root.classList.contains('talk')) return;
    var api = root.scApi, menuEl = q1(root, '.tk-lpb'), iid = root.getAttribute('data-iid');
    root.tkSched = {};
    var cur = null;                                  /* 메뉴를 연 말풍선 {id, el} */
    var dropping = {};                               /* 지우기 유예 중인 행 id → {timer, el} */
    var arrived = false;
    function url(op){ return base() + '/issues/' + iid + '/sessionchat/' + op; }
    function frag(){ return q1(api.body, '.sc-frag'); }
    function lim(){ var f = frag(); return !!(f && f.getAttribute('data-lim') === '1'); }
    function note(t, o){
      o = o || {};
      if (root.tkMenu && root.tkMenu.note) root.tkMenu.note({t: t, undo: !!o.undo, retry: !!o.retry, bad: !!o.bad}, o);
      else if (window.esqSwipe && window.esqSwipe.toast) window.esqSwipe.toast(t, o.undo || null, null, null, o.ms);
    }
    function act(op, data){ return api.post(url('keep/' + op), data); }
    function after(res, okMsg){
      var j = res.j || {};
      if (res.status === 200 && j.ok) { if (okMsg) note(okMsg); api.refresh(); return true; }
      /* 새 세션으로 넘기는 중의 「지금 보내기」(이슈 #20300) — 그 글은 저절로 안 가니 붉은 줄로 남긴다(새 세션이 뜬 뒤 다시 누른다) */
      if (res.status === 409 && j.code === 'relay') { note(j.error, {bad: true}); return false; }
      if (res.status === 409) { note(j.error || T.late); api.refresh(); return false; }
      note(res.status ? (j.error || ('HTTP ' + res.status)) : T.lost, {bad: true});
      return false;
    }
    function bubble(el){ return el && el.closest ? el.closest('.ln.pre[data-pre]') : null; }
    function pick(w, x){
      var c = cur; cur = null;
      if (!c) return;
      if (w === 'delete') { drop(c.id, c.el); return; }
      if (w === 'now') { act('send', {id: c.id}).then(function(res){ after(res, okText('send', res.j)); }); return; }
      var due = w === 'kept' ? '' : w === 'at' ? pickedDue(menuEl) : x.getAttribute('data-due');
      if (due === null) { note(T.pickBad, {bad: true}); return; }
      act('when', {id: c.id, due: due}).then(function(res){ after(res, okText('when', res.j)); });
    }
    var fl = menuEl ? floater(menuEl, pick) : null;
    /* 지우기 — 말풍선을 숨기고 10초 되돌리기. 유예가 끝나면 서버에 지운다(바깥 영향이 없어 확인 창이 없다, 판단 13) */
    function tok(){ var t = q1(root, 'form.sc-form input[name=token]'); return t ? t.value : ''; }
    function drop(id){
      var key = 't:' + iid + ':' + id;
      if (!delLater(key, url('keep/delete'), {token: tok(), id: id}, function(res){
        fired[id] = 1;
        if (res && !(res.status === 200 && res.j && res.j.ok)) { delete fired[id]; after(res, ''); }
        else if (res) api.refresh();
        hideDropped();
      })) return;
      dropping[id] = key;
      hideDropped();
      note(T.deleted, {undo: function(){
        if (!undoDel(key)) { note(T.gone); return; }               /* 유예가 끝나 이미 보냈다 */
        delete dropping[id];
        hideDropped();
        if (root.tkMenu && root.tkMenu.unnote) root.tkMenu.unnote();       /* 되돌렸으면 알림을 걷는다 */
      }, ms: undoMs()});
    }
    function fire(id){ var k = dropping[id]; if (k) fireDel(k, false); }
    var fired = {};
    function hideDropped(){
      Object.keys(dropping).forEach(function(id){ if (!pendDel[dropping[id]] && !fired[id]) delete dropping[id]; });
      qa(api.body, '.ln.pre[data-pre]').forEach(function(el){ var id = el.getAttribute('data-pre'); el.hidden = !!(dropping[id] || fired[id]); });
    }
    /* 고치기 — 글 칸에 쓰던 글이 있으면 먼저 임시저장(판단 12), 그다음 행을 걷고 글·첨부를 글 칸에 */
    function edit(id){
      var c = api.compose ? api.compose() : {text: '', n: 0};
      var first = c.text.trim() || c.n ? api.keepCompose() : Promise.resolve({ok: true, none: true});
      return first.then(function(k){
        if (!k.ok) return;
        return act('take', {id: id}).then(function(res){
          var j = res.j || {};
          if (!(res.status === 200 && j.ok)) { after(res, ''); return; }
          api.fill(j.text || '', (j.files || []).map(function(f){ return {id: f.id, name: f.name, img: !!f.img}; }));
          note(k.none ? T.edit : T.kept);
          api.refresh();
        });
      });
    }
    function resend(b){
      api.post(base() + '/issues/' + iid + '/sessionchat/resend', {sid: b.getAttribute('data-sid') || '', mid: b.getAttribute('data-mid') || ''})
        .then(function(res){ after(res, res.j && res.j.late === 'resent' ? '' : T.sent); });
    }
    function foldSet(on){
      klass(root, 'tk-preopen', on);
      var b = q1(api.body, '.tk-prefold');
      if (b && b.setAttribute) b.setAttribute('aria-expanded', on ? 'true' : 'false');
      var ic = q1(b, '.msr');
      if (ic) ic.textContent = on ? 'expand_less' : 'expand_more';
    }
    root.addEventListener('click', function(e){
      var t = e.target;
      var fb = t && t.closest ? t.closest('.tk-prefold') : null;
      if (fb && api.body.contains(fb)) { foldSet(!root.classList.contains('tk-preopen')); return; }
      var b = t && t.closest ? t.closest('[data-pact]') : null, el = bubble(b);
      if (!b || !el) return;
      e.preventDefault();
      var id = el.getAttribute('data-pre'), a = b.getAttribute('data-pact');
      if (a === 'when' && fl) {
        if (fl.isOpen() && fl.anchor() === b) { fl.shut(); cur = null; return; }
        cur = {id: id, el: el};
        fl.open(b, {mode: 'idle', lim: lim(), now: Date.now()}, e.detail === 0);
      } else if (a === 'edit') edit(id);
      else if (a === 'resend') resend(b);
    });
    /* 조각을 그릴 때마다 — 유예 중인 말풍선 숨김, 접힘 손잡이 상태, 알림 링크 도착(처음 한 번) */
    root.addEventListener('tk:frag', function(){
      hideDropped();
      if (root.classList.contains('tk-preopen')) foldSet(!!q1(api.body, '.tk-prefold'));
      arrive();
    });
    function arrive(){
      if (arrived) return;
      var h = '';
      try { h = (/^#m-([\w-]+)$/.exec(window.location.hash || '') || ['', ''])[1]; } catch (x) { h = ''; }
      if (!h) { arrived = true; return; }
      var el = document.getElementById('m-' + h);
      if (!el) return;
      arrived = true;
      if (klass && el.classList && el.classList.contains('tk-pf')) foldSet(true);
      if (api.toLine) api.toLine(el, 80);
      klass(el, 'tk-hit', true);
      setTimeout(function(){ klass(el, 'tk-hit', false); }, 2400);
    }
    /* 「내 요청」 「대화에서 고치기」 — `?edit=<id>` 로 왔다. 한 번 고치고 주소에서 뗀다(새로 고침이 다시 걷지 않게) */
    try {
      var u = new URL(window.location.href), eid = u.searchParams.get('edit');
      if (eid && /^\d+$/.test(eid)) {
        u.searchParams.delete('edit');
        if (window.history && window.history.replaceState) window.history.replaceState(window.history.state, '', u.pathname + u.search + u.hash);
        /* 쓰던 파일 되살리기(비동기)가 끝난 뒤에 — 먼저 돌면 그 파일이 고친 글에 붙고 임시저장할 글은 그림을 잃는다 */
        (api.ready ? api.ready() : Promise.resolve()).then(function(){ edit(eid); });
      }
    } catch (x) { /* 주소를 못 읽는다 */ }
    root.tkSched = {edit: edit, drop: drop, fire: fire, menu: fl};
  }

  /* ── 「보내기 전」 묶음 — 「내 요청」(`/requests`, 뿌리 `[data-rq]`) 맨 위와 이슈 화면 세 보기의 그릇(`[data-unsent-box]`) ───────────────
     `/requests`(판단 16, 빈칸 15):
     줄(`button.rq-pre`)을 넓은 창은 누르면 오른쪽 판에, 폰은 길게 누르면 시트에 같은 내용(`.rq-predet`)을 옮긴다(폰 짧게 누름은 그
     이슈 대화로). 판·시트의 [보내는 때 ^] 는 같은 메뉴(지우기 포함)이고, 고르면 서버에 보내고 쪽을 다시 읽는다. 지우기는 10초 되돌리기.
     이슈 화면(이슈 #20525 판 2): 읽기 판이 없어 폰도 데스크톱도 줄을 누르면 바로 아래 `.rq-predet` 이 그 자리에서 펴지고 접힌다
     (`aria-expanded`). 그릇은 목록 조각과 함께 갈리니 `bindBox` 가 새 그릇에 다시 붙인다 — 돌려주는 함수가 문서에 건 듣기와 body 로 옮긴
     메뉴를 걷는다 */
  function bindReq(rq){
    var sec = q1(rq, '.rq-pres');
    if (!sec || sec.tkSched) return null;
    sec.tkSched = true;
    var inBox = !!(rq.hasAttribute && rq.hasAttribute('data-unsent-box'));
    var pane = q1(rq, '[data-rq-pane]'), menuEl = q1(sec, '.tk-lpb'), cur = null;
    function tok(){ return rq.getAttribute('data-token') || ''; }
    function url(iid, op){ return base() + '/issues/' + iid + '/sessionchat/keep/' + op; }
    function toast(t, undo, ms){ if (window.esqSwipe && window.esqSwipe.toast) window.esqSwipe.toast(t, undo || null, null, null, ms); }
    function reload(){
      /* 이슈 화면(이슈 #20525 판 2) — 그새 칩을 껐으면 다시 그릴 묶음이 없고, 쓰던 글이 있으면(「할 일 한 줄」·새 이슈) 새로 읽지 않는다 */
      if (inBox && !document.querySelector('[data-unsent-box]')) return;
      if (inBox && writing()) { qa(sec, '.rq-pre').forEach(function(r){ fold(r, false); }); return; }      /* 펴 둔 줄이 30초 갱신을 막지 않게 접는다 */
      flushDels(); try { window.location.reload(); } catch (x) { /* 못 다시 읽는다 */ }
    }
    function writing(){
      return qa(document, 'textarea,input[type=text],input:not([type])').some(function(x){
        return x.offsetParent && x.value.trim() && x.value !== x.defaultValue; });
    }
    /* 이슈 화면에서 지우기가 끝났다 — 유예 10초 뒤라 사람은 이미 다른 것을 쓰고 있다. 쪽도 목록도 다시 읽지 않고 그 줄만 뗀다. 이미 나갔거나
       없는 글(409 `late`·`gone`)도 떼고, 못 지웠으면 숨긴 줄을 다시 세운다 */
    function dropped(id, res){
      var j = res.j || {}, ok = res.status === 200 && j.ok;
      if (!ok) toast(res.status ? (j.error || 'HTTP ' + res.status) : T.lost, null, 4000);
      if (ok || over(res)) unlist(id); else hide(id, false);
    }
    function over(res){ return res.status === 409 && !!res.j && !!(res.j.gone || res.j.late); }      /* 더는 보내기 전 글이 아니다 */
    /* 지금 문서에서 그 줄을 뗀다(그새 조각이 갈려 줄이 없을 수 있다). 머리 수를 줄이고, 0건이면 묶음째 걷는다 */
    function unlist(id){
      var row = document.querySelector('[data-unsent-box] .rq-pre[data-pre="' + id + '"]');
      if (!row) return;
      var b = row.closest('[data-unsent-box]'), det = detOf(row), hd = q1(b, '.rq-dh');
      if (fl && fl.isOpen() && det && det.contains(fl.anchor())) { fl.shut(); cur = null; }
      if (det) det.remove();
      row.remove();
      var n = qa(b, '.rq-pre').length;
      if (!n) { b.remove(); bindBox(); return; }
      if (hd) hd.textContent = hd.textContent.replace(/[0-9,]+/, String(n));
    }
    function done(res, okMsg){
      var j = res.j || {};
      if (res.status === 200 && j.ok) { if (okMsg) toast(okMsg, null, 1500); setTimeout(reload, 300); return; }
      toast(res.status ? (j.error || 'HTTP ' + res.status) : T.lost, null, 4000);
      if (res.status === 409) setTimeout(reload, 1200);
    }
    function detOf(row){ var n = row && row.nextElementSibling; return n && n.classList && n.classList.contains('rq-predet') ? n : null; }
    function fold(row, on){
      var det = detOf(row);
      if (!det) return;
      det.hidden = !on;
      row.setAttribute('aria-expanded', on ? 'true' : 'false');
      klass(row, 'on', on);
    }
    /* 유예 중인 지우기의 줄을 숨기고, 되돌렸으면 다시 세운다 — 그새 조각이 갈렸을 수 있어 지금 문서에서 찾는다 */
    function hide(id, on){
      var row = document.querySelector('.rq-pre[data-pre="' + id + '"]');
      if (!row) return;
      row.hidden = on;
      if (inBox && on) fold(row, false);
    }
    function show(row){
      var det = detOf(row);
      if (!det) return;
      qa(sec, '.rq-pre').forEach(function(r){ klass(r, 'on', r === row); });
      var paneOn = !!(pane && pane.offsetParent !== null);       /* 좁은 창은 판이 숨는다(myreq.css) — 그때는 시트 */
      if ((phoneNow() || !paneOn) && window.esqSheet) { window.esqSheet.open('<div class="rq-predet in" data-iid="' + det.getAttribute('data-iid') + '" data-pre="'
        + det.getAttribute('data-pre') + '">' + det.innerHTML + '</div>', {label: '보내기 전'}); return; }
      if (!pane) return;
      pane.innerHTML = '<div class="rq-predet in" data-iid="' + det.getAttribute('data-iid') + '" data-pre="' + det.getAttribute('data-pre') + '">'
        + det.innerHTML + '</div>';
    }
    function drop(iid, id){
      var key = 't:' + iid + ':' + id;
      if (!delLater(key, url(iid, 'delete'), {token: tok(), id: id}, function(res){ if (res) inBox ? dropped(id, res) : done(res, ''); })) return;
      hide(id, true);
      toast(T.deleted, function(){
        if (!undoDel(key)) { toast(T.gone, null, 2000); return; }
        hide(id, false);
      }, undoMs());
    }
    /* 다른 곳으로 가는 링크(대화에서 고치기 등)는 가기 전에 유예 중인 지우기를 보낸다. 이슈 화면은 묶음 안 링크만 — 목록 행도 링크인데
       누르면 쪽을 안 떠나고 동작 판이 열린다(떠날 때는 `pagehide` 가 보낸다) */
    function leaving(e){
      var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
      if (a && !e.defaultPrevented && (!inBox || rq.contains(a))) flushDels();
    }
    document.addEventListener('click', leaving, true);
    function pick(w, x){
      var c = cur; cur = null;
      if (!c) return;
      if (w === 'delete') { drop(c.iid, c.id); return; }
      if (w === 'now') { postForm(url(c.iid, 'send'), {token: tok(), id: c.id}).then(function(res){
        /* 이슈 화면은 나간 글의 줄만 뗀다 — 예약으로 남은 글(계정 한도)은 아래 새로 고침이 다시 그린다 */
        if (inBox && over(res)) { dropped(c.id, res); return; }
        if (inBox && res.status === 200 && res.j && res.j.ok && res.j.state !== 'sched') { toast(okText('send', res.j), null, 1500); unlist(c.id); return; }
        done(res, okText('send', res.j));
      }); return; }
      var due = w === 'kept' ? '' : w === 'at' ? pickedDue(menuEl) : x.getAttribute('data-due');
      if (due === null) { toast(T.pickBad, null, 3000); return; }
      postForm(url(c.iid, 'when'), {token: tok(), id: c.id, due: due}).then(function(res){ done(res, okText('when', res.j)); });
    }
    var fl = menuEl ? floater(menuEl, pick) : null;
    if (menuEl && menuEl.parentNode !== document.body && document.body) document.body.appendChild(menuEl);   /* 셸 시트 위에도 뜨게 */
    function whenMenu(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-pact=when]') : null;
      var det = b && b.closest ? b.closest('.rq-predet') : null;
      if (!b || !det || !fl) return;
      e.preventDefault();
      if (fl.isOpen() && fl.anchor() === b) { fl.shut(); cur = null; return; }
      cur = {iid: det.getAttribute('data-iid'), id: det.getAttribute('data-pre')};
      fl.open(b, {mode: 'idle', lim: false, now: Date.now()}, e.detail === 0);
    }
    document.addEventListener('click', whenMenu);
    function off(){
      document.removeEventListener('click', leaving, true);
      document.removeEventListener('click', whenMenu);
      if (fl) fl.off();
      if (menuEl && menuEl.parentNode === document.body) menuEl.remove();
    }
    qa(sec, '.rq-pre').forEach(function(row){
      if (inBox) {
        fold(row, false);
        if (pendDel['t:' + row.getAttribute('data-iid') + ':' + row.getAttribute('data-pre')]) row.hidden = true;
        row.addEventListener('click', function(){ fold(row, row.getAttribute('aria-expanded') !== 'true'); });
        return;
      }
      var held = false, F = feel();
      if (F && F.press) F.press(row, {onStart: function(){ held = false; }, onFire: function(){ if (!phoneNow()) return; held = true; if (F.buzz) F.buzz(); show(row); },
                                     onCancel: function(){}});
      row.addEventListener('click', function(e){
        if (held) { held = false; e.preventDefault(); return; }
        if (phoneNow()) { flushDels(); window.location.href = base() + '/issues/' + row.getAttribute('data-iid') + '/talk'; return; }
        show(row);
      });
      row.addEventListener('contextmenu', function(e){ if (phoneNow()) e.preventDefault(); });
    });
    return off;
  }
  /* 이슈 화면의 그릇에 붙인다 — 조각이 갈릴 때마다 부른다(차례별 `wf:swapped`, 만든 순 `mv:rows`, 상태별은 web/issuefind.js 가 직접). 같은
     그릇이면 그대로 두고, 바뀌었거나 사라졌으면 옛 것을 걷는다 */
  var box = null;
  function bindBox(){
    var el = document.querySelector('[data-unsent-box]');
    if (box && box.el === el) return;
    if (box) box.off();
    var off = el ? bindReq(el) : null;
    box = off ? {el: el, off: off} : null;
  }

  function boot(){
    var r = document.getElementById('sessionchat');
    if (r) bindTalk(r);
    var q = document.querySelector('[data-rq]');
    if (q) bindReq(q);
    window.WDTalkSched.bindBox = bindBox;
    bindBox();
    document.addEventListener('wf:swapped', bindBox);
    document.addEventListener('mv:rows', bindBox);
  }
  if (typeof document !== 'undefined' && document.getElementById) boot();
})();
