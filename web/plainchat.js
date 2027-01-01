/* 대화(`/talk`, 이슈 #20544) 화면 스크립트 — `plainpage.render_page` 가 쪽 끝에 인라인으로 싣는다. 손잡이와 `data-*` 는 `plainpage.py`
   머리말이 정본이고 주소는 뿌리 `#pc` 의 `data-*` 에서 읽는다.
   - 앞부분은 DOM 을 모르는 순수 판단이다(`window.wdPlain._p`, 시험 tests/test_plainchat_js.py).
   - 전역 `wdPlain = {open(번호), fresh(), list()}` — 대화를 연다, 새 대화 칸으로 간다, 목록을 다시 받는다(약속을 돌려준다). 행의 동작
     (`web/plainrow.js`)이 더 쓰는 것: `to(번호)`(키로 옮기기 — 칸은 REST 만큼 쉬어야 싣고 기록 한 칸을 안 쌓는다), `sel()`, `pending()`(키로 옮긴 칸이 아직 실리기 전인가), `hold(±1)`(목록
     갈아 끼우기를 미룬다), `lay(몸, {label, from, kind, act(단추), at, hold, closed})`·`shut(초점을 돌리나)`(뜬 판·시트 — 폴더 판과 같은 것).
   - 폰의 한 칸에서는 행이 링크 그대로 `/talk/<번호>` 로 간다(폰 단계 이동이 잇는다). 그 밖에서는 iframe 에 싣고 주소만 바꾼다. iframe 은
     `location.replace` 로 갈아 탭 기록을 쌓지 않는다 — 기록 한 칸은 주소(`pushState`)가 든다.
   - 번호가 없는 행(`a[data-sid]`, 관제소 밖에서 연 세션)은 누르면 `POST /talk/open` 으로 번호를 만들고(`adopt`) 받은 번호로 `open` 한다. 폰도 링크를
     따라가지 않고 이 길을 탄 뒤 간다. 누르는 동안 행은 `aria-busy`, 두 번 눌러도 한 번이다. 못 만들면 목록 위 줄(`#pc-nope`)에 까닭을 말하고 행은 그대로다.
     받은 뒤 목록을 다시 받아 그 행이 번호 행으로 바뀌고 초점이 남는다(`born`). `j`·`k` 로 지나가기만 할 때는 번호를 만들지 않는다.
   - 목록은 30초마다, 보이는 탭으로 돌아올 때, 대화를 연 뒤 조각만 다시 받는다. 고른 행, 보던 자리, 초점, 펼친 쪽을 지킨다. 손가락이나
     단추가 목록 위에 눌려 있으면 뗄 때까지 미룬다 — 누름이 사라진 행에 떨어지지 않게.
   - `fresh(폴더 판도 여나)`, `take(번호, 거두기의 답)` — 거둔 글을 새 대화 칸에 채운다. 칸을 앞 상태로 돌리는 함수를 준다(web/plainops.js `recalled`).
   - 계정 여유(`data-room`)는 목록 조각에 실려 온다 — 여유가 없으면 글 칸 위 한 줄과 단추 「여유가 돌아오면 보내기」(보낼 때 `hold=1`).
   - 보내기 열쇠(`nonce`)는 글이 바뀔 때까지 같다. 답을 못 받고 다시 보내도 대화가 둘 생기지 않고, 임시저장에 함께 두어 새로 읽어도 같다. */
(function () {
  'use strict';
  var DKEY = 'talk:draft:new', DAYS = 14, EVERY = 30000, TWO = 880, REST = 150;

  /* ── 순수 판단 ── */
  /* 주소 틀의 `/0` 자리(경로 끝이나 가운데 하나)에 번호를 */
  function itemUrl(tpl, id) { return String(tpl).replace(/\/0(?=\/|\?|$)/, '/' + id); }
  /* 지금 주소의 대화 번호 — 목록 주소면 0 */
  function idOf(path, tpl) {
    var i = String(tpl).lastIndexOf('/0'), head = tpl.slice(0, i + 1);
    var m = path.indexOf(head) === 0 ? /^(\d{1,9})\/?$/.exec(path.slice(head.length)) : null;
    return m ? +m[1] : 0;
  }
  function params(search) {
    return String(search || '').replace(/^\?/, '').split('&').filter(Boolean).map(function (p) {
      var i = p.indexOf('='); return i < 0 ? [p, ''] : [p.slice(0, i), p.slice(i + 1)];
    });
  }
  function join(ps) { return ps.length ? '?' + ps.map(function (p) { return p[0] + '=' + p[1]; }).join('&') : ''; }
  /* 조각 주소 — 잠시 보기(`repo=`)는 지금 주소의 것을 잇는다 */
  function listUrl(base, st, search) {
    var ps = [];
    if (st.q) ps.push(['q', encodeURIComponent(st.q)]);
    if (st.arch) ps.push(['arch', '1']);
    if (st.before) ps.push(['before', encodeURIComponent(st.before)]);
    params(search).forEach(function (p) { if (p[0] === 'repo') ps.push(p); });
    return base + join(ps);
  }
  /* 화면 안에서 옮길 때 남길 질의 — 한 대화에만 걸리는 것과 쪽 자리는 뗀다 */
  function keepSearch(search, arch) {
    var ps = params(search).filter(function (p) { return ['session', 'before', 'arch'].indexOf(p[0]) < 0; });
    if (arch) ps.push(['arch', '1']);
    return join(ps);
  }
  /* 임시저장 — 꼴은 web/sessionchat.js `draftPack` 과 같고 폴더 `r`, 보내기 열쇠 `n`, 붙인 파일 이름 `f`, 고른 모델 `m` 과 effort `e` 를 더 든다
     (`f` 는 있을 때만, `m`·`e` 는 하나라도 골랐을 때만). 거둔 글이면 그 번호 `g` 와 관제소에 남아 있는 첨부 `k`([{id, name}])도 든다 */
  function draftPack(d, now) {
    var o = { t: String(d.t || ''), at: +now || 0, r: d.r || '', n: d.n || '' };
    if (d.f && d.f.length) o.f = d.f;
    if (d.m || d.e) { o.m = d.m || ''; o.e = d.e || ''; }
    if (+d.g > 0) { o.g = +d.g; o.k = (d.k || []).map(function (x) { return { id: +x.id, name: String(x.name) }; }); }
    return JSON.stringify(o);
  }
  function draftUnpack(raw, now) {
    var o = null;
    try { o = JSON.parse(raw || ''); } catch (e) { return null; }
    if (!o || typeof o.t !== 'string' || (+o.at || 0) < now - DAYS * 86400000) return null;
    var r = { t: o.t, r: typeof o.r === 'string' ? o.r : '', n: typeof o.n === 'string' && /^[A-Za-z0-9_-]{8,64}$/.test(o.n) ? o.n : '' };
    if (Array.isArray(o.f)) { var f = o.f.filter(function (x) { return typeof x === 'string' && x; }).slice(0, 50); if (f.length) r.f = f; }
    var m = typeof o.m === 'string' ? o.m : '', e = typeof o.e === 'string' ? o.e : '';
    if (m || e) { r.m = m; r.e = e; }
    if (+o.g > 0) { r.g = +o.g; r.k = (Array.isArray(o.k) ? o.k : []).filter(function (x) { return x && +x.id > 0 && typeof x.name === 'string'; }); }
    return r;
  }
  function newNonce() {
    var c = window.crypto;
    if (c && c.randomUUID) return c.randomUUID();
    var s = 'n' + Date.now().toString(36) + '-';
    while (s.length < 32) s += Math.random().toString(36).slice(2, 10);
    return s.slice(0, 40);
  }
  /* 거둔 대화에 이어 보내는 요청(`from`)이 409 면 그 거둔 대화는 이미 다시 보내졌거나 되돌려졌다 — 번호를 끊어야 새 대화 칸이 안 막힌다 */
  function fromGone(status, from) { return !!from && status === 409; }
  /* 저장된 임시저장이 이 문서의 것인가 — 보내기 열쇠 `n` 이 같다. 새 대화는 탭이 몇이든 임시저장 자리가 하나라, 다른 탭이 그 뒤에 쓴 글을 지우기 전에 본다.
     없거나 못 읽으면 지킬 남의 글이 없다(참) */
  function draftMine(raw, n, now) { var d = draftUnpack(raw, now); return !d || d.n === n; }
  var P = { draftMine: draftMine, itemUrl: itemUrl, idOf: idOf, listUrl: listUrl, keepSearch: keepSearch, draftPack: draftPack, draftUnpack: draftUnpack, newNonce: newNonce, fromGone: fromGone };

  var root = document.getElementById && document.getElementById('pc');
  window.wdPlain = { _p: P, open: function () {}, fresh: function () {}, list: function () { return Promise.resolve(false); } };
  if (!root) return;

  /* ── 손잡이 ── */
  function q1(s, r) { return (r || root).querySelector(s); }
  function qa(s, r) { return Array.prototype.slice.call((r || root).querySelectorAll(s)); }
  var rowsEl = q1('[data-pc-rows]'), face = q1('#pc-new'), talk = q1('#pc-talk'), frame = q1('#pc-frame'), form = q1('[data-pc-form]'),
      text = q1('#pc-text'), msg = q1('[data-pc-msg]'), filesEl = q1('[data-pc-files]'), sendBtn = q1('[data-pc-send]'), fileInp = form.elements.files,
      tPlace = q1('#pc-place'), tModel = q1('#pc-model'), tStale = q1('#pc-stale'), two = q1('.pc-two');
  var item = root.getAttribute('data-item'), home = root.getAttribute('data-home'), sel = +root.getAttribute('data-sel') || 0;
  function media(q) { return !!(window.matchMedia && window.matchMedia(q).matches); }
  function coarse() { return media('(pointer:coarse)'); }
  function wide() { return root.clientWidth >= TWO; }
  function go(u) { location.href = window.__off ? window.__off(u) : u; }

  /* ── 고르기 ── */
  /* 고른 행이 보이는 자리로 — 화면을 열 때와 뒤로·앞으로 갈 때. 그 뒤 셸 배치·목록 갈아 끼우기·칸 크기 바뀜이 자리를 밀 수 있어,
     사람이 굴리기 전(`follow`)까지는 그때마다 다시 맞춘다. 행이 칸 가장자리에 붙지 않는 여백은 CSS 의 scroll-padding 몫이다 */
  var follow = true;
  function reveal() {
    var r = sel && q1('.pc-row[data-id="' + sel + '"]', rowsEl);
    if (r) r.scrollIntoView({ block: 'nearest' });
  }
  function settle() { if (follow) reveal(); }
  ['wheel', 'touchstart', 'pointerdown'].forEach(function (t) { rowsEl.addEventListener(t, function () { follow = false; }, { passive: true }); });
  window.addEventListener('keydown', function () { follow = false; }, true);
  if (window.ResizeObserver) new ResizeObserver(settle).observe(rowsEl);
  function mark() {
    qa('.pc-row', rowsEl).forEach(function (a) {
      var i = +a.getAttribute('data-id');                     /* 번호 없는 행은 0 — 고른 것이 없는 때(0)와 같게 읽지 않는다 */
      if (i && i === sel) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current');
    });
  }
  function show(id) {
    sel = id;
    root.setAttribute('data-sel', id);
    root.classList.toggle('sel', !!id);
    face.hidden = !!id; talk.hidden = !id;
    q1('[data-pc-new]').setAttribute('aria-pressed', id ? 'false' : 'true');
    mark();
    if (!id) grow();                                           /* 감춰져 있는 동안에는 글 칸 높이를 못 잰다 */
  }
  var due = 0;                                                 /* 키로 넘기다 멈추면 실을 칸 */
  function load(id) {
    clearTimeout(due); due = 0;
    var u = itemUrl(root.getAttribute('data-frame'), id);
    try { frame.contentWindow.location.replace(u); } catch (e) { frame.src = u; }
  }
  function push(id) {
    var u = (id ? itemUrl(item, id) : home) + keepSearch(location.search, st.arch);
    if (u !== location.pathname + location.search) try { history.pushState(null, '', u); } catch (e) {}
  }
  function open(id) {
    id = +id || 0;
    if (!id) return fresh();
    closePan();
    if (coarse() && !wide()) return go(itemUrl(item, id));
    var same = id === sel && !due;
    show(id);
    push(id);
    if (!same) load(id);
  }
  /* `j`·`k` 로 옮기기 — 행과 주소는 바로, 칸은 REST 만큼 쉰 뒤에. 지나간 대화는 싣지 않아 읽음도 안 된다 */
  function to(id) {
    if (id === sel) return;
    show(id);
    try { history.replaceState(history.state, '', itemUrl(item, id) + keepSearch(location.search, st.arch)); } catch (e) {}
    clearTimeout(due);
    due = setTimeout(function () { load(id); }, REST);
  }
  function fresh(place) {
    clearTimeout(due); due = 0;
    show(0);
    push(0);
    text.focus();
    if (place === true) pan('place', qa('[data-pc-place]').filter(function (b) { return b.getClientRects().length; })[0] || text);
  }
  window.addEventListener('popstate', function () {
    var id = idOf(location.pathname, item);
    if (id === sel) return;
    show(id);
    if (id) load(id);
    follow = true;
    reveal();
  });
  frame.addEventListener('load', function () {
    if (sel && document.activeElement === frame) frame.contentWindow.focus();      /* 한 칸에서 `j`·`k` 로 갈아 끼우면 새 문서가 글쇠를 못 받는다 */
    if (sel) refresh();                                        /* 대화를 열면 「새 답」이 읽은 것이 된다 */
  });

  /* ── 목록 ── */
  var st = { q: '', arch: /[?&]arch=1(&|$)/.test(location.search) }, shownQ = '', more = 0, seq = 0, last = null, pressed = false, late = false, filt = null;

  function fetchList(before) {
    return fetch(listUrl(root.getAttribute('data-list'), { q: st.q, arch: st.arch, before: before }, location.search),
                 { credentials: 'same-origin', cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.text();
    }).then(function (h) {
      var t = document.createElement('template');
      t.innerHTML = h;
      var l = t.content.querySelector('[data-pc-list]');
      if (!l) throw new Error('목록 조각이 아니다');              /* 로그인 쪽 같은 딴 문서 */
      return l;
    });
  }
  /* 다음 쪽 `b` 를 `a` 끝에 잇는다 — 이음매의 두 묶음이 같은 이름이면 하나로 */
  function merge(a, b) {
    var end = q1('.pc-end', a), gs = qa('.pc-g', a), tail = gs[gs.length - 1], first = q1('.pc-g', b);
    if (end) end.remove();
    if (tail && first && tail.getAttribute('data-g') === first.getAttribute('data-g')) {
      qa('.pc-rw', first).forEach(function (x) { tail.appendChild(x); });
      first.remove();
    }
    while (b.firstChild) a.appendChild(b.firstChild);
  }
  function cursor(l) { var m = q1('[data-before]', l); return m ? m.getAttribute('data-before') : ''; }
  function pages(n) {
    return fetchList('').then(function step(l) {
      var c = cursor(l);
      if (n-- <= 0 || !c) return l;
      return fetchList(c).then(function (b) { merge(l, b); return step(l); });
    });
  }
  /* 보던 자리 — 맨 위면 맨 위로 남고(새 행이 보이게), 내려와 있으면 맨 위에 걸린 행을 같은 높이에 둔다 */
  function anchor() {
    if (!rowsEl.scrollTop) return null;
    var top = rowsEl.getBoundingClientRect().top, a = qa('.pc-row', rowsEl).filter(function (x) { return x.getBoundingClientRect().bottom > top; })[0];
    return { y: rowsEl.scrollTop, id: a && rowKey(a), d: a ? a.getBoundingClientRect().top - top : 0 };
  }
  /* 행의 열쇠 — 번호가 있으면 `i<번호>`, 없으면 `s<세션>`. 번호를 받은 행(`born`)은 같은 행으로 찾는다 */
  function rowKey(x) { var i = x.getAttribute('data-id'); return i ? 'i' + i : 's' + x.getAttribute('data-sid'); }
  function rowFor(k) {
    if (!k) return null;
    var sid = k.charAt(0) === 's' ? k.slice(1) : '', id = sid ? born[sid] : k.slice(1);
    return (sid && q1('.pc-row[data-sid="' + sid + '"]', rowsEl)) || (id ? q1('.pc-row[data-id="' + id + '"]', rowsEl) : null);
  }
  function put(l, keep) {
    var html = l.innerHTML, at = l.getAttribute('data-at');
    var cur = q1('[data-pc-list]', rowsEl);
    unstale();
    roomSet(l.getAttribute('data-room'));
    if (cur && keep && html === last) { cur.setAttribute('data-at', at); return; }
    var a = keep ? anchor() : null, f = document.activeElement, fid = f && rowsEl.contains(f) && f.classList.contains('pc-row') && rowKey(f);
    var fidAt = fid ? qa('.pc-row', rowsEl).indexOf(f) : -1;   /* `at`(위)는 갈아 끼울 조각의 때라 이름을 겹치지 않는다 */
    if (!keep) holds = 0;                                      /* 다른 목록으로 갈아탔다 — 열려 있던 이름 칸도 함께 걷혔다 */
    rowsEl.textContent = '';
    rowsEl.appendChild(l);
    last = html; shownQ = st.q;
    mark();
    rowsEl.scrollTop = a ? a.y : 0;
    var r = a && rowFor(a.id);
    if (r) rowsEl.scrollTop += r.getBoundingClientRect().top - rowsEl.getBoundingClientRect().top - a.d;
    r = fid && rowFor(fid);
    if (!r && fidAt >= 0) { var left = qa('.pc-row', rowsEl); r = left[Math.min(fidAt, left.length - 1)]; }      /* 보관한 행의 초점은 그 자리의 행으로 */
    if (r) r.focus({ preventScroll: true });
    settle();
    if (!l.hasAttribute('data-empty')) mountFilter();
  }
  /* 계정 여유 — 서버가 처음 그린 것을 목록 조각의 새 값으로 맞춘다 */
  function roomSet(raw) {
    var o = null, p = q1('[data-pc-room]');
    try { o = JSON.parse(raw || ''); } catch (e) { return; }
    if (!o) return;
    root.setAttribute('data-full', o.ok ? '' : '1');
    p.hidden = !!o.ok;
    q1('b', p).textContent = o.head; q1('[data-pc-roomt]', p).textContent = o.new;
    q1('[data-pc-acct]').innerHTML = o.account;                /* 서버가 이스케이프한 조각 */
    q1('[data-pc-sl]', sendBtn).textContent = o.label;
    sendBtn.setAttribute('aria-label', o.label);
    q1('.msr', sendBtn).textContent = o.ok || media('(max-width:1179px) and (pointer:coarse)') ? 'send' : 'token';      /* 폰은 글 없는 단추라 늘 보내기 그림이다(시안 room) */
  }
  /* keep=false 는 다른 목록으로 갈아탈 때(거르기, 보관) — 맨 위부터 본다 */
  function get(keep) {
    var n = ++seq;
    return pages(more).then(function (l) {
      if (n !== seq) return false;
      if (keep && rowsBusy()) { later(); return false; }
      put(l, keep);
      if (filt) tell();
      return true;
    }, function () {
      if (n === seq) stale();
      return false;
    });
  }
  /* 갈아 끼우면 안 되는 동안 — 누르고 있거나, 행 메뉴·이름 칸이 열려 있거나, 행이 밀리는 중이다(`.sw-bg` 는 web/swipe.js 의 띠) */
  var holds = 0, lateT = 0;
  function rowsBusy() { return pressed || holds > 0 || adopting > 0 || !!q1('.sw-bg', rowsEl); }
  function later() {
    late = true;
    clearTimeout(lateT);
    lateT = setTimeout(function () { if (!late) return; if (rowsBusy()) later(); else refresh(); }, 250);
  }
  function hold(d) { holds = Math.max(0, holds + d); last = null; }                /* 그새 행을 접거나 가렸을 수 있다 — 같은 조각이 와도 새로 그린다 */
  function refresh() {
    if (rowsBusy()) { later(); return Promise.resolve(false); }
    late = false;
    return get(true);
  }
  function unstale() { var n = q1('.pc-lst>[data-pc-err]'); if (n) n.remove(); }
  function stale() {
    var l = q1('[data-pc-list]', rowsEl), b = q1('[data-pc-reload]');
    if (b) b.removeAttribute('aria-busy');
    if (!l || q1('.pc-lst>[data-pc-err]')) return;
    var n = document.importNode(tStale.content, true);
    q1('[data-pc-at]', n).textContent = l.getAttribute('data-at');
    rowsEl.parentNode.insertBefore(n, rowsEl);
  }
  /* 거르기 칸 — 칸 일은 web/filterbox.js 가 하고 거르는 것은 서버다 */
  function count() {
    var l = q1('[data-pc-list]', rowsEl);
    return l && shownQ === st.q ? { n: qa('.pc-row', l).length, more: !!cursor(l) } : {};
  }
  function tell() { var i = q1('[data-pc-q]'), o = i && q1('[data-wd-fcount]'), c = count(); if (o && st.q && c.n != null) o.textContent = '대화 ' + c.n + '건' + (c.more ? '+' : ''); }
  function mountFilter() {
    var box = q1('[data-pc-filter]'), t = box && q1('template', box), inp;
    if (t) box.replaceChild(document.importNode(t.content, true), t);
    inp = q1('[data-pc-q]', box);
    if (filt || !inp || !window.wdFilter) return;
    st.q = shownQ = inp.value.trim();
    filt = window.wdFilter.mount(inp, {
      apply: count,
      zero: function () { return qa('[data-wd-fzero]', rowsEl); },
      server: function (q) { if (q === st.q && q === shownQ) return null; st.q = q; more = 0; return get(false); },
      top: function () {
        return filt.flush().then(function () {
          var a = q1('.pc-row', rowsEl);
          if (!a) return null;
          if (a.hasAttribute('data-sid')) adopt(a); else open(a.getAttribute('data-id'));
          return false;
        });
      }
    });
  }
  function clearFilter() { if (filt) { filt.set(''); filt.flush(); } }

  rowsEl.addEventListener('pointerdown', function () { pressed = true; });
  ['pointerup', 'pointercancel'].forEach(function (t) {
    window.addEventListener(t, function () {
      if (!pressed) return;
      setTimeout(function () { pressed = false; if (late) refresh(); }, 0);      /* 뒤따르는 click 다음에 */
    }, true);
  });
  root.addEventListener('click', function (e) {
    if (e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var t = e.target.closest ? e.target.closest('a,button') : null;
    if (!t) return;
    if (t.classList.contains('pc-row')) {
      if (t.hasAttribute('data-sid')) { e.preventDefault(); adopt(t); return; }      /* 폰도 링크를 따라가지 않는다 — 번호를 만든 뒤 `open` 이 간다 */
      if (coarse() && !wide()) return;                         /* 폰은 링크 그대로 — 단계 이동이 잇는다 */
      e.preventDefault();
      open(t.getAttribute('data-id'));
    } else if (t.hasAttribute('data-pc-new')) fresh();
    else if (t.hasAttribute('data-pc-back')) {
      var was = sel;
      show(0); push(0);
      var r = q1('.pc-row[data-id="' + was + '"]', rowsEl);
      if (r) r.focus();
    } else if (t.hasAttribute('data-pc-clear')) { e.preventDefault(); clearFilter(); }
    else if (t.hasAttribute('data-pc-reload')) {
      e.preventDefault();
      t.setAttribute('aria-busy', 'true');
      get(true);
    } else if (t.hasAttribute('data-before')) { e.preventDefault(); if (t.getAttribute('aria-busy') !== 'true') older(t); }
    else if (t.hasAttribute('data-arch')) {
      e.preventDefault();
      st.arch = t.getAttribute('data-arch') === '1'; more = 0;
      try { history.replaceState(history.state, '', location.pathname + keepSearch(location.search, st.arch)); } catch (x) {}
      get(false);
    } else if (t.hasAttribute('data-pc-place')) pan('place', t);
    else if (t.hasAttribute('data-pc-model')) pan('model', t);
    else if (t.hasAttribute('data-pc-norepo')) toggleRepo();
  });
  /* 번호 없는 행 누르기 — 번호를 만들고(`POST /talk/open`, 같은 세션을 두 번 눌러도 대화는 하나다) 그 대화를 연다. 못 만들면 행은 그대로고 까닭을 위에 말한다 */
  var adopting = 0, inflight = {}, born = {};
  function nope(why) {
    var n = q1('.pc-lst>[data-pc-open-err]');
    if (n) n.remove();
    if (!why) return;
    n = document.importNode(q1('#pc-nope').content, true);
    q1('[data-pc-why]', n).textContent = why;
    rowsEl.parentNode.insertBefore(n, rowsEl);
  }
  function adopt(a) {
    var sid = a.getAttribute('data-sid');
    if (!sid || inflight[sid]) return Promise.resolve(false);
    if (born[sid]) { open(born[sid]); return Promise.resolve(true); }       /* 번호는 받았고 목록이 아직 그 행을 안 바꿨다 — 다시 만들지 않고 연다 */
    inflight[sid] = 1; adopting++;
    a.setAttribute('aria-busy', 'true');
    nope('');
    var ctl = typeof AbortController === 'function' ? new AbortController() : null, cut = ctl ? setTimeout(function () { ctl.abort(); }, 30000) : 0;
    function end() { clearTimeout(cut); delete inflight[sid]; adopting--; }
    return fetch(root.getAttribute('data-open'), {
      method: 'POST', credentials: 'same-origin', signal: ctl ? ctl.signal : undefined,
      headers: { 'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json' },
      body: 'token=' + encodeURIComponent(fe.token.value) + '&sid=' + encodeURIComponent(sid)
    }).then(function (r) {
      return r.json().then(function (o) { return o; }, function () { throw new Error('HTTP ' + r.status); });
    }).then(function (o) {
      if (!o || !o.ok || !(+o.id > 0)) { var x = new Error((o && o.error) || '대화로 열지 못했다'); x.server = true; throw x; }
      return o;
    }).then(function (o) {
      born[sid] = +o.id;
      end();
      open(+o.id);
      refresh();                                               /* 그 행이 번호 행으로 바뀐다 — 초점은 `born` 이 남긴다 */
      return true;
    }, function (e) {
      end();
      a.removeAttribute('aria-busy');
      nope(e && e.server ? e.message : '답을 받지 못했다. 목록을 다시 받아 대화가 열렸는지 본다.');
      if (!(e && e.server)) refresh();                        /* 서버가 안 된다고 답했으면 행은 그대로다. 답을 못 받았으면 됐을 수 있어 다시 읽는다 */
      return false;
    });
  }
  function older(btn) {
    var n = ++seq, l = q1('[data-pc-list]', rowsEl), had = qa('.pc-row', l).length;
    btn.setAttribute('aria-busy', 'true');
    fetchList(btn.getAttribute('data-before')).then(function (b) {
      if (n !== seq) { btn.removeAttribute('aria-busy'); return; }
      merge(l, b);
      more++; last = null;
      mark();
      if (filt) tell();
      var a = qa('.pc-row', l)[had];
      if (a) a.focus({ preventScroll: true });                 /* 누른 단추가 사라졌다 — 이어진 첫 행으로 */
    }, function () { btn.removeAttribute('aria-busy'); if (n === seq) stale(); });
  }
  setInterval(function () { if (!document.hidden) refresh(); }, EVERY);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) refresh(); });
  window.addEventListener('pageshow', function (e) { if (e.persisted) refresh(); });
  /* 보는 저장소가 바뀌었다(`wd:scope`, web/scope.js) — 주소가 `/talk` 면 그 스크립트가 본문째 다시 받고, 대화를 연 주소(`/talk/<번호>`)는 따라가는 화면이
     아니라 목록만 여기서 바로 다시 받는다 */
  document.addEventListener('wd:scope', function () {
    if (!idOf(location.pathname, item)) return;
    more = 0;
    if (rowsBusy()) later(); else get(false);
  });

  /* ── 새 대화 — 폴더와 모델 ── */
  var fe = form.elements;
  function places() { return qa('[data-repo]', tPlace.content); }
  function vals(k, v) {
    [root, tPlace.content, tModel.content].forEach(function (r) { qa('[data-pc-v="' + k + '"]', r).forEach(function (x) { x.textContent = v; }); });
  }
  function nameOpt() {
    var o = q1('.pc-opt');
    o.setAttribute('aria-label', '폴더와 모델 — 지금 ' + q1('[data-pc-v="repo"]').textContent + ', ' + q1('[data-pc-v="model"]').textContent);
  }
  function setRepo(key, user) {
    var m = places().filter(function (x) { return x.getAttribute('data-repo') === key && !x.disabled; })[0];
    if (!m) return false;
    var was = fe.repo.value;
    if (user && was !== key) renew();
    places().forEach(function (x) { x.setAttribute('aria-checked', x === m ? 'true' : 'false'); });
    if (was !== key && was !== 'none') face.setAttribute('data-pc-last', was);
    fe.repo.value = key;
    vals('repo', m.getAttribute('data-name'));
    vals('sub', m.getAttribute('data-sub'));
    qa('[data-pc-norepo]').forEach(function (b) { b.setAttribute('aria-pressed', key === 'none' ? 'true' : 'false'); });
    nameOpt();
    return true;
  }
  function toggleRepo() {
    if (fe.repo.value !== 'none') { setRepo('none', true); return; }
    if (setRepo(face.getAttribute('data-pc-last'), true)) return;
    var m = places().filter(function (x) { return !x.disabled && x.getAttribute('data-repo') !== 'none'; })[0];
    if (m) setRepo(m.getAttribute('data-repo'), true);
  }
  /* 모델과 effort — 따로 고르고, 안 고른 쪽은 빈 칸으로 보내 서버가 그때의 설정을 쓴다. `P0` 은 처음 값이고 `raw` 는 설정에 적힌 effort 다:
     모델만 바꾸면 서버는 처음 모델에 맞춰 낮춘 값이 아니라 `raw` 를 새 모델에 맞춘다 */
  var src0 = q1('[data-pc-v="src"]').textContent, pick0 = q1('[data-pc-pick]', tModel.content), table = {};
  var P0 = { m: pick0.getAttribute('data-m0'), e: pick0.getAttribute('data-e0'), raw: pick0.getAttribute('data-raw') };
  try { table = JSON.parse(document.getElementById('wd-models').textContent); } catch (x) {}
  function has(k, v) { return qa('[data-' + k + ']', tModel.content).filter(function (x) { return x.getAttribute('data-' + k) === v; })[0]; }
  function blankE(v) { return !v || v === '-'; }
  function shown() {                                            /* 판에 고른 것으로 보일 값과, 그 짝이 실제로 도는 값 */
    var m = fe.model.value || P0.m, e = fe.effort.value || (fe.model.value ? P0.raw : P0.e);
    return { m: m, e: e, f: window.wdModelPick.fit(table, 'session', m, e) };
  }
  function paint(r, s) {                                        /* 판의 몸 하나 — 떠 둘 것(`tModel`)과 지금 열린 판(폰의 시트는 `#pc` 밖이다) */
    qa('[data-model]', r).forEach(function (x) { x.setAttribute('aria-checked', x.getAttribute('data-model') === s.m ? 'true' : 'false'); });
    var stop = null, cells = qa('[data-effort]', r);
    cells.forEach(function (x) {
      var v = x.getAttribute('data-effort'), on = blankE(v) ? blankE(s.e) : v === s.e;
      /* 「기본」은 설정에 effort 가 없을 때만 보낼 수 있다 — 빈 칸을 보내면 서버가 설정의 effort 를 쓴다 */
      x.disabled = blankE(v) ? !blankE(P0.raw) && !!fe.model.value : s.f.off.indexOf(v) >= 0;
      x.setAttribute('aria-checked', on && !x.disabled ? 'true' : 'false');
      if (!x.disabled && (on || !stop)) stop = x;
    });
    cells.forEach(function (x) { x.setAttribute('tabindex', x === stop ? '0' : '-1'); });
    qa('[data-pc-note]', r).forEach(function (x) { if (x.textContent !== s.f.note) x.textContent = s.f.note; });
  }
  function setPick(m, e) {
    fe.model.value = m; fe.effort.value = e;
    var s = shown(), b = has('model', s.f.model);
    [tModel.content].concat(qa('.pc-pan', document)).forEach(function (r) { paint(r, s); });
    vals('model', (b ? b.getAttribute('data-name') : s.f.model) + (blankE(s.f.effort) ? '' : ' · ' + s.f.effort));
    vals('src', m || e ? '이 대화에만' : src0);
    nameOpt();
  }
  /* 저장된 값을 되살린다 — 사람이 바꾼 것이 아니라 열쇠도 임시저장도 그대로 둔다. 목록에서 사라진 쪽만 버린다. 「-」(지정 안 함)은 서버가 안 받아 빈 칸이다 */
  function restore(m, e) { setPick(!blankE(m) && has('model', m) ? m : '', !blankE(e) && has('effort', e) ? e : ''); }
  /* 판에서 눌렀다 — 처음 값을 다시 고르면 빈 칸이다. effort 는 설정에 적힌 값과 견준다(처음 모델에 맞춰 낮춘 값은 다른 모델에서 달라진다) */
  function choose(m, e) {
    var was = fe.model.value + '\n' + fe.effort.value;
    setPick(m === P0.m ? '' : m, blankE(e) || e === P0.raw ? '' : e);
    if (was !== fe.model.value + '\n' + fe.effort.value) renew();
  }

  /* 판 — 폰은 셸 시트, 그 밖은 누른 단추 위에 뜬다 */
  var panEl = null, panFrom = null, panKind = '', inSheet = false;
  function body(kind) {
    var d = document.createElement('div');
    d.className = 'pc-pan';
    d.appendChild(document.importNode((kind === 'place' ? tPlace : tModel).content, true));
    var on = q1('[aria-checked="true"]', d);
    if (kind === 'place' && on) on.parentNode.insertBefore(on, on.parentNode.firstChild);      /* 고른 폴더가 맨 앞 */
    return d;
  }
  var panAct = null, panDone = null;
  function done() { var f = panDone; panDone = null; if (f) f(); }
  function closePan(back) {
    if (inSheet) { inSheet = false; done(); if (window.esqSheet && window.esqSheet.isOpen()) window.esqSheet.close(); return; }
    if (!panEl) return;
    var p = panEl, o = panFrom;
    if (back && window._kb0) window._kb0.giveBack(p, o, text);
    p.remove(); panEl = null;
    if (o) o.removeAttribute('aria-expanded');
    done();
  }
  function pan(kind, from) {
    var label = kind === 'place' ? '폴더와 모델' : '모델', d = body(kind);
    lay(d, { label: label, from: from, kind: kind, act: function (b, e) {
      if (b.hasAttribute('data-pc-model')) { e.stopPropagation(); pan('model', panFrom); return; }
      if (b.hasAttribute('data-repo')) setRepo(b.getAttribute('data-repo'), true);
      else if (b.hasAttribute('data-model')) { choose(b.getAttribute('data-model'), fe.effort.value); return; }      /* 모델 판은 열어 둔다 */
      else if (b.hasAttribute('data-effort')) { choose(fe.model.value || P0.m, b.getAttribute('data-effort')); return; }
      else return;
      closePan(true);
    } });
  }
  /* `at` {x, y} 는 누른 자리에(행 메뉴), 없으면 누른 단추 위에 세운다. `hold` 는 시트를 연 손가락(길게 누르기) */
  function lay(d, o) {
    var from = o.from;
    if (media('(max-width:1179px) and (pointer:coarse)') && window.esqSheet) {
      var host = document.createElement('div');
      host.appendChild(d);
      panFrom = from; panAct = o.act;
      if (!window.esqSheet.open(host.innerHTML, { label: o.label, from: from, hold: o.hold, onClose: function () { inSheet = false; done(); } })) return false;
      inSheet = true; panDone = o.closed || null;
      return true;
    }
    if (panEl) { var again = !o.at && from === panFrom && o.kind === panKind; closePan(); if (again) return false; }      /* 같은 단추를 또 누르면 닫는다 */
    d.addEventListener('click', function (e) { var b = e.target.closest('button,a[href]'); if (b) o.act(b, e); });
    var r = root.getBoundingClientRect(), f = from.getBoundingClientRect(), w = Math.min(o.at ? 304 : 380, r.width - 32);
    d.classList.add('pc-pop');
    d.setAttribute('role', 'dialog'); d.setAttribute('aria-label', o.label);
    d.style.width = w + 'px';
    d.style.left = Math.max(16, Math.min((o.at ? o.at.x : f.left) - r.left, r.width - w - 16)) + 'px';
    if (!o.at) d.style.bottom = (r.bottom - f.top + 4) + 'px';
    two.appendChild(d);
    if (o.at) d.style.top = Math.max(8, Math.min(o.at.y - r.top, r.height - d.offsetHeight - 8)) + 'px';
    panEl = d; panFrom = from; panKind = o.kind; panDone = o.closed || null;
    from.setAttribute('aria-expanded', 'true');
    (q1('[aria-checked="true"]', d) || q1('button:not(:disabled),a[href]', d)).focus();
    return true;
  }
  /* 시트는 셸이 글자로 싣는다(`innerHTML`) — 듣개를 여기서 문서에 하나 단다 */
  document.addEventListener('click', function (e) {
    var b = inSheet && e.target.closest ? e.target.closest('.sheet .pc-pan :is(button,a[href])') : null;
    if (b && panAct) panAct(b, e);
  });
  document.addEventListener('pointerdown', function (e) {
    if (panEl && !panEl.contains(e.target) && !(panFrom && panFrom.contains(e.target))) closePan();
  }, true);
  /* 대화 칸(iframe) 안을 누르면 이 문서는 누름을 못 듣고 초점만 잃는다 */
  window.addEventListener('blur', function () { if (panEl && document.activeElement === frame) closePan(); });
  document.addEventListener('focusin', function (e) { if (panEl && !panEl.contains(e.target) && e.target !== panFrom) closePan(); });
  document.addEventListener('keydown', function (e) {
    /* effort 칸의 ← → — 옆의 받는 단계로 옮기며 바로 고른다. ↑ ↓ 는 판의 줄 사이를 다니고 칸 묶음은 한 자리로 친다 */
    var cell = e.target.closest ? e.target.closest('.pc-pan [role=radio]') : null, step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (cell && step && !e.ctrlKey && !e.altKey && !e.metaKey) {
      var cs = qa('[role=radio]:not(:disabled)', cell.parentNode), to = cs[(cs.indexOf(cell) + step + cs.length) % cs.length];
      e.preventDefault(); e.stopPropagation();
      to.focus(); to.click();
      return;
    }
    if (!panEl) return;
    if (e.key === 'Escape') { if (!window._kb0 || window._kb0.takeEsc(e)) closePan(true); return; }
    var d = { ArrowDown: 1, ArrowUp: -1, Home: 0, End: 0 }[e.key];
    if (d === undefined || !panEl.contains(document.activeElement)) return;
    e.preventDefault(); e.stopPropagation();
    var bs = qa('button:not(:disabled),a[href]', panEl).filter(function (x) { return x.tabIndex >= 0 || x === document.activeElement; }), i = bs.indexOf(document.activeElement);
    bs[e.key === 'Home' ? 0 : e.key === 'End' ? bs.length - 1 : (i + d + bs.length) % bs.length].focus();
  }, true);

  /* ── 글과 파일 ── */
  var taken = 0, kept = [];                                    /* 거둔 대화의 번호와 그 첨부(관제소에 남아 있다) */
  var files = [], busy = false, saveT = 0, dirty = false, back = null, FKEY = 'new';
  /* 보내기 열쇠는 글·파일·폴더·모델·effort 중 하나라도 바뀌면 새로 짓는다 — 서버는 같은 열쇠면 새 내용을 보지 않고 앞 답을 준다.
     바뀐 것이 있으니 이 문서가 임시저장을 쓸 자격도 생긴다(`dirty`) */
  function renew() {
    fe.nonce.value = newNonce(); dirty = true; clearTimeout(saveT);
    if (!busy) saveT = setTimeout(save, 300);       /* 보내는 사이(`busy`)의 바꿈은 쓰지 않는다 — 아직 글 칸에 있는 보낸 글이 새 열쇠로 임시저장에 적혀 보낸 뒤에도 남는다. 못 보냈으면 `lock(false)` 가 쓴다 */
  }
  /* 붙인 파일은 이슈 대화(`web/sessionchat.js` `idb`)와 같은 IndexedDB `watchdog-talk`/`draft` 에 둔다 — 그 함수는 그 문서의 닫힌 범위 안이고
     이 화면은 그 스크립트를 싣지 않아, 같은 꼴의 열고 쓰는 길만 여기 있다. 열쇠는 `new`(이슈 번호와 안 겹친다) */
  function idb(mode, f, end) {                                  /* `end` 는 됐든 못 했든 끝나면 한 번 */
    end = end || function () {};
    try {
      if (!window.indexedDB) return false;
      var rq = window.indexedDB.open('watchdog-talk' + (window.WD_BASE || ''), 1);
      rq.onerror = end;
      rq.onupgradeneeded = function () { rq.result.createObjectStore('draft'); };
      rq.onsuccess = function () {
        try {
          var db = rq.result, t = db.transaction('draft', mode);
          t.oncomplete = t.onabort = function () { db.close(); end(); };
          f(t.objectStore('draft'));
        } catch (x) { end(); /* 못 쓴다 */ }
      };
      return true;
    } catch (x) { return false; }
  }
  function keepFiles(end) {
    var fl = files.slice();
    if (!idb('readwrite', function (st) { if (fl.length) st.put({ at: Date.now(), files: fl }, FKEY); else st['delete'](FKEY); }, end) && end) end();
  }
  function grow() { text.style.height = ''; if (text.value && text.offsetParent) text.style.height = Math.min(160, text.scrollHeight + text.offsetHeight - text.clientHeight) + 'px'; }
  /* 이 문서가 바꾼 것(`dirty`)이 있을 때만 쓰고 지운다 — 글 칸이 빈 채 열려 있던 탭이 닫히며 다른 탭이 쓴 임시저장을 지우지 않게.
     파일을 되살리는 동안(`back` — 되살릴 이름들)은 미룬다: 아직 빈 `files` 로 쓰면 임시저장에서 파일 이름이 빠진다. 되살리기가 끝나면 쓴다.
     화면이 닫히거나 보내는 때(`leaving`)는 미룰 수 없으니 되살리던 이름을 그대로 적는다 */
  function save(leaving) {
    clearTimeout(saveT);
    if (!dirty || back && !leaving) return;
    var names = (back || []).concat(files.map(function (f) { return f.name; }));
    dirty = false;
    try {
      if (text.value.trim() || names.length || kept.length) localStorage.setItem(DKEY, draftPack({ t: text.value, r: fe.repo.value, n: fe.nonce.value,
        f: names, m: fe.model.value, e: fe.effort.value, g: taken, k: kept }, Date.now()));
      else localStorage.removeItem(DKEY);
    } catch (e) {}
  }
  /* 보낸 글(열쇠 `n`)의 임시저장만 지운다 — 그새 다른 탭이 쓴 글과 붙인 파일이면 그대로 둔다. 파일을 먼저 지우고 글을 나중에 지운다: 글이 지워진 것을 보고 다른
     탭이 제 글과 파일을 다시 적는데(`storage`), 파일 지우기가 그 뒤에 오면 그것까지 지워진다 */
  function clearSent(n) {
    function mine() { try { return draftMine(localStorage.getItem(DKEY), n, Date.now()); } catch (x) { return true; } }
    clearTimeout(saveT);
    dirty = mine();
    if (dirty) keepFiles(function () { if (mine()) save(); else if (!text.value.trim() && !files.length) dirty = false; });
  }
  function say(s) { msg.textContent = s || ''; msg.hidden = !s; }
  function chips() {
    filesEl.textContent = '';
    function chip(l, f, i) {
      var c = document.createElement('span'), n = document.createElement('span'), x = document.createElement('button');
      c.className = 'pc-fl';
      n.textContent = n.title = f.name;
      x.type = 'button';
      x.setAttribute('aria-label', f.name + ' 빼기');
      x.appendChild(document.importNode(q1('#pc-x').content, true));
      x.addEventListener('click', function () {
        if (busy) return;
        l.splice(i, 1); chips(); renew(); keepFiles();
        (q1('button', filesEl) || text).focus();
      });
      c.appendChild(n); c.appendChild(x); filesEl.appendChild(c);
    }
    kept.forEach(function (f, i) { chip(kept, f, i); });
    files.forEach(function (f, i) { chip(files, f, i); });
    filesEl.hidden = !files.length && !kept.length;
  }
  function addFiles(l) { if (busy || !l || !l.length) return; files = files.concat(Array.prototype.slice.call(l)); chips(); renew(); keepFiles(); }
  fileInp.addEventListener('change', function () { addFiles(fileInp.files); fileInp.value = ''; });
  text.addEventListener('paste', function (e) {
    var l = e.clipboardData && e.clipboardData.files;
    if (l && l.length) { e.preventDefault(); addFiles(l); }
  });
  text.addEventListener('input', function () {
    renew();
    grow();
  });
  function take(id, o) {
    var was = { t: text.value, g: taken, k: kept, r: fe.repo.value, m: fe.model.value, e: fe.effort.value }, now;
    var notes = [];
    fresh();
    if (kept.length) notes.push('앞서 거둔 글의 파일은 빠졌다 — 보관한 대화에 있다: ' + kept.map(function (f) { return f.name; }).join(', '));
    text.value = now = was.t.trim() && o.text ? was.t.replace(/\s+$/, '') + '\n\n' + o.text : o.text || was.t;
    taken = +id; kept = (o.files || []).slice();
    /* 거둔 글의 폴더가 지금은 못 쓰는 폴더이거나 목록에 없으면 칸은 앞의 폴더로 남는다 — 폴더가 말없이 바뀌지 않게 말한다 */
    if (!setRepo(o.repo || 'none')) notes.push('거둔 글의 폴더를 지금은 쓸 수 없어 칸의 폴더(' + q1('[data-pc-v="repo"]').textContent.trim() + ')를 그대로 둔다. 바꾸려면 폴더를 다시 고른다.');
    restore(o.model, o.effort);
    say(notes.join(' '));
    renew(); chips(); grow();
    text.setSelectionRange(now.length, now.length);
    /* 되돌리기 — 그새 글을 고쳤으면 고친 글은 두고 번호만 뗀다. 칸이 앞 상태로 돌아갔으면 참 */
    return function () {
      var same = text.value === now;
      taken = was.g; kept = was.k;
      if (same) { text.value = was.t; setRepo(was.r); setPick(was.m, was.e); }
      renew(); chips(); grow(); say('');
      return same && !sel;
    };
  }
  window.addEventListener('pagehide', function () { if (!busy && dirty) save(true); });
  /* 다른 탭이 제 글을 보내며 임시저장을 지웠다 — 이 탭에 따로 쓴 글(열쇠가 다르다)이 남아 있으면 그것을 다시 적는다. 열쇠가 같으면 그 글을 되살려 보이던 것뿐이라
     둔다(보낸 글이 되살아나지 않게) */
  window.addEventListener('storage', function (e) {
    if (e.key !== DKEY || e.newValue !== null || busy || draftMine(e.oldValue, fe.nonce.value, Date.now())) return;
    if (!text.value.trim() && !files.length && !kept.length) return;
    dirty = true; save(); keepFiles();
  });

  function lock(on) {
    busy = on;
    if (!on && dirty) { clearTimeout(saveT); saveT = setTimeout(save, 300); }        /* 보내는 사이 폴더·모델을 바꿨다면 못 보낸 경우를 위해 이제 쓴다(보냈으면 `clearSent` 가 거둔다) */
    root.classList.toggle('busy', on);
    sendBtn.disabled = text.readOnly = fileInp.disabled = on;
    form.setAttribute('aria-busy', on ? 'true' : 'false');
  }
  form.addEventListener('submit', function (e) {
    e.preventDefault();
    if (busy) return;
    if (!text.value.trim() && !files.length && !kept.length) { text.focus(); return; }
    var fd = new FormData();
    ['token', 'nonce', 'repo', 'model', 'effort', 'text'].forEach(function (k) { fd.append(k, fe[k].value); });
    files.forEach(function (f) { fd.append('files', f, f.name); });
    if (taken) { fd.append('from', taken); fd.append('fids', kept.map(function (f) { return f.id; }).join(',')); }
    if (root.getAttribute('data-full') === '1') fd.append('hold', '1');
    save(true); say(''); lock(true);
    var sentN = fe.nonce.value;

    /* 시한 — 콘솔이 답 없이 붙들어도 보내기 단추가 브라우저 기본 시한까지 잠겨 있지 않게(발사는 20초까지). 끊기면 아래 「답을 받지 못했다」 갈래다 */
    var ctl = typeof AbortController === 'function' ? new AbortController() : null, cut = ctl ? setTimeout(function () { ctl.abort(); }, 45000) : 0;
    fetch(form.getAttribute('action'), { method: 'POST', body: fd, credentials: 'same-origin', signal: ctl ? ctl.signal : undefined }).then(function (r) {
      return r.json().then(function (o) { clearTimeout(cut); o.status = r.status; return o; }, function () { clearTimeout(cut); throw new Error('HTTP ' + r.status); });
    }).then(function (o) {
      lock(false);
      /* 대화가 섰으면(`id`) 글과 파일은 그 대화에 저장돼 있다 — 못 띄웠어도(`ok:false`) 같은 열쇠로 다시 보내면 옛 실패만 돌아오니, 칸을
         비우고 그 대화를 연다. 다시 띄우기는 그 대화에서 한다. 대화가 서지 않았으면(`id` 없음) 글이 그대로 남는다 */
      if (!o.ok && !o.id) {
        /* 거둔 대화에 이어 보내려 했는데 그 대화가 이미 다시 보내졌거나 되돌려졌다 — 번호를 끊고 쓴 글과 이번에 붙인 파일은 둔다. 자동으로 다시 보내지 않는다
           (앞 요청이 실제로 됐을 수 있어, 새 대화로 보낼지는 사람이 고른다) */
        if (fromGone(o.status, taken)) {
          var lost = kept.length;
          taken = 0; kept = []; chips(); renew();
          say('이어 보내려던 거둔 대화가 이미 다시 보내졌거나 되돌려졌다. 아무것도 보내지 않았다. 쓴 글' + (files.length ? '과 붙인 파일' : '') + '은 그대로 있다'
            + (lost ? '(거둔 대화에 있던 파일은 빠졌다 — 그 대화에 남아 있다)' : '') + ' — 지금 보내면 새 대화가 된다. 앞서 보낸 것이 됐는지 목록에서 보고 보내라.');
          return;
        }
        say(o.error || '보내지 못했다'); return;
      }
      text.value = ''; files = []; taken = 0; kept = []; chips(); grow(); setPick('', '');
      fe.nonce.value = newNonce();
      clearSent(sentN);
      if (window.wdShare) window.wdShare.sent('newtalk');      /* 폰의 「공유」로 넣은 것이면 앱이 들고 있던 것을 비운다(이슈 #20652) */
      if (!sel) open(o.id);                                    /* 보내는 사이 다른 대화로 갔으면 목록에만 세운다 */
      refresh();
    }, function () {
      clearTimeout(cut);
      lock(false);
      say('답을 받지 못했다. 글은 그대로 있다 — 다시 보내도 대화가 둘 생기지 않는다.');
    });
  });

  /* ── 자판 — 덮인 만큼 바닥을 올린다(폰) ── */
  var vv = window.visualViewport;
  if (vv) {
    var fit = function () {
      var k = Math.round(window.innerHeight - vv.height), on = k > 120 && vv.scale < 1.05;
      root.classList.toggle('kbd', on);
      document.body.style.setProperty('--pc-kb', on ? k + 'px' : '0px');
      if (on && window.scrollY) window.scrollTo(0, 0);
    };
    vv.addEventListener('resize', fit);
  }

  /* ── 처음 ── */
  var d = null;
  try { d = draftUnpack(localStorage.getItem(DKEY), Date.now()); } catch (e) {}
  var held = d && (d.t || d.f || d.g) ? d : null;
  /* 이 스크립트가 오기 전에 친 글이 있으면 임시저장 뒤에 잇고 커서는 친 자리에 둔다(이슈 #20851) */
  if (text.value && !(held && held.t === text.value)) {
    var late = text.value, end = late.length - text.selectionStart;
    dirty = true;
    if (held && held.t) {
      text.value = held.t.replace(/\s+$/, '') + '\n\n' + late;
      if (document.activeElement === text) text.setSelectionRange(text.value.length - end, text.value.length - end);
    }
  } else if (held && held.t) text.value = held.t;
  if (held && held.g) { taken = held.g; kept = held.k; chips(); }
  if (held && held.r) setRepo(held.r);
  restore(held && held.m, held && held.e);
  fe.nonce.value = (!dirty && held && held.n) || newNonce();      /* 더 친 글은 새 글이다 — 앞 열쇠로 이미 간 글이면 서버가 이 글까지 받은 것으로 친다 */
  grow();
  if (dirty && !(held && held.f)) save();                     /* 붙였던 파일이 있으면 그 되살리기가 끝나며 적는다 */
  /* 붙였던 파일 — IndexedDB 에서 되살린다. 못 되살리면 어느 파일을 다시 붙여야 하는지 말한다 */
  if (held && held.f) {
    var again = function () { if (!files.length) say('새로 읽어 붙였던 파일을 되살리지 못했다 — 다시 붙여야 한다: ' + held.f.join(', ')); };
    back = held.f;
    var got = false, over = function () { got = true; back = null; if (dirty) save(); }, fin = function () { if (!got) { over(); again(); } };
    var asked = idb('readonly', function (st) {
      var q = st.get(FKEY);
      q.onsuccess = function () {
        var r = q.result;
        if (!got && !files.length && r && Array.isArray(r.files) && r.files.length && r.at > Date.now() - DAYS * 86400000) { files = r.files.slice(); chips(); over(); }
        else fin();
      };
      q.onerror = fin;
    });
    if (!asked) fin(); else setTimeout(fin, 1500);
  }
  roomSet((q1('[data-pc-list]', rowsEl) || root).getAttribute('data-room'));
  if (!q1('[data-pc-filter] template')) mountFilter();

  /* ── 밖에서 온 시작(이슈 #20544 판단 3·47) — 빠른 액션·Shift+N 은 `/talk#new`, 검색 창의 「새 대화로 보내기」와 「여기서 묻기」의 「새 대화로 옮기기」는 `sessionStorage` 의 글(주소에 글을
     싣지 않는다 — 접근 기록에 남는다). 어느 쪽이든 새 대화 칸의 글 칸에 커서가 서고 글이 있으면 채운다. 보내는 것은 사람이 한다. 이미 쓰던 글이 있으면 뒤에 잇는다 */
  function arrive() {
    var t = null, raw = null, repo = '';
    try { raw = sessionStorage.getItem('wd.talk.prefill'); sessionStorage.removeItem('wd.talk.prefill'); } catch (e) {}
    /* 건넨 지 2분이 지난 글은 버린다 — 이동이 안 이뤄진 채 남은 글이 한참 뒤 처음 연 /talk 에 뜬금없이 채워지지 않게 */
    if (raw) try { var o = JSON.parse(raw); if (o && typeof o.q === 'string' && Date.now() - o.t < 120000) { t = o.q; repo = typeof o.r === 'string' ? o.r : ''; } } catch (e) {}
    var hash = location.hash === '#new';
    if (t === null && !hash) return;
    if (hash) try { history.replaceState(null, '', location.pathname + location.search); } catch (e) {}
    fresh();
    /* 폰 단계 껍데기에서는 이 문서가 뜨는 순간 칸이 아직 가려져 있어 초점이 안 선다 — 칸이 서고 나서 한 번 더 준다(그 사이 사용자가 다른 곳을 눌렀으면 두지 않는다) */
    setTimeout(function () { if (document.activeElement === document.body && !sel) text.focus(); }, 400);
    if (t) {
      /* 「여기서 묻기」에서 옮긴 글은 읽던 글의 저장소를 함께 준다(이슈 #20636) — 폴더를 그리로 맞춘다. 지금 못 쓰는 저장소면 칸의 폴더로 두고 말한다 */
      if (repo && !setRepo(repo)) say('읽던 글의 저장소(' + repo + ')를 지금은 쓸 수 없어 칸의 폴더(' + q1('[data-pc-v="repo"]').textContent.trim() + ')를 그대로 둔다. 바꾸려면 폴더를 다시 고른다.');
      text.value = text.value.trim() ? text.value.replace(/\s+$/, '') + '\n\n' + t : t;
      text.dispatchEvent(new Event('input', { bubbles: true }));
      try { text.setSelectionRange(text.value.length, text.value.length); } catch (e) {}
    }
  }
  window.addEventListener('hashchange', function () { if (location.hash === '#new') arrive(); });
  arrive();
  window.wdPlain = { _p: P, open: open, adopt: adopt, fresh: fresh, take: take, list: refresh, to: to, pending: function () { return !!due; }, hold: hold, lay: lay, shut: closePan, sel: function () { return sel; } };
  /* 답 알림과 내 글 링크(`/talk/<번호>#a-…`·`#m-…`·`#da-…`)의 조각은 대화 칸이 읽는다(이슈 #20883) — 서버는 조각을 못 봐 iframe 주소에 없다 */
  function hand() {
    var src = frame && frame.getAttribute('src');
    if (src && /^#(a|m|da)-[\w-]+$/.test(location.hash)) try { frame.contentWindow.location.replace(new URL(src, location.href).href + location.hash); } catch (e) { /* 조각 없이 선다 */ }
  }
  window.addEventListener('hashchange', hand);
  hand();
  reveal();
})();
