/* 내 요청(`/requests`, 이슈 #20161) 화면 스크립트 — `myreq_view.render_page` 가 쪽 안에 인라인으로 싣고, 그 뒤 부트 한 줄
   (`WDReq.boot(root)`)이 부른다. 손잡이 이름은 `myreq_view.py` 머리말이 정본이다. 정본 동작은 시안
   `specs/2026-12-09-my-requests-mockups/r3/decisions.md`(R3-1·3·7·10·11)와 계획 `specs/2026-12-09-my-requests-20161-pan1-plan.md`
   작업 7·8.
   - 앞부분은 DOM 을 모르는 순수 판단이고 `window.WDReq` 로 내놓는다(시험: tests/test_myreq_js.py).
   - 두 보기(보낸 순서 `sent` · 결과 기준 `res`)는 쪽이 함께 그린다. 부트가 주소 `?view` → 기기 저장값 → `sent` 차례로 하나만 켠다
     (첫 그림 깜빡임, 계획 0절 8). 바꾸면 기기에 기억하고 주소 `?view=` 를 고친다. 기기 저장소는 `LS` 막이 하나로만 부른다(R3-10).
   - 넓은 창(1180 이상)은 고른 줄(`.sel`)의 판을 오른쪽에 받는다 — 초점이 오면 80ms 늦춰, 요청 번호로 마지막 것만 그린다. 마우스
     한 번 누름(detail 1)은 고르기만, 두 번 누름(detail 2)과 키보드 누름(Enter — detail 0)은 링크대로 간다. 좁은 창·폰은 판 없이 링크다.
   - 키 `v`·`o`·`e`·Esc(판 안 → 고른 줄)는 셸 키 층(web/keys.js)보다 먼저 듣고(이 스크립트가 본문 인라인이다), 처리한 키만
     가져간다. j/k·Enter·f·? 는 셸 몫이다 — 다만 폭 600 미만에서는 거르기 칸이 머리 아이콘 뒤에 숨어 `f` 를 여기서 받는다.
   - 폰(작업 8): 줄 누름은 링크(그 글), 길게 누름은 판을 담은 시트, 밀기는 봤음·대화(막힌 쪽은 24px 에서 멈춘다).
   - 새로 받기(셸 신선도 web/fresh.js)는 보기 몸을 통째로 갈아 낀다 — 사람이 펼친 것(띠 「더 보기」·「끝난 것」, 「더 앞」 쪽)이 지금
     보기에 서 있는 동안은 뿌리에 `data-fresh-hold` 를 달아 다시 받기를 미루고 「새 변경 있음」 줄을 세운다(web/idhead.js·
     meetings.js 와 같은 길). 줄을 누르면 그때 받는다. 펼친 자리 표지는 `data-rq-open`. */
(function () {
  'use strict';
  var KEY = 'wd.requests.view', VIEWS = ['sent', 'res'];

  /* 기기 저장소 막이(R3-10) — 접근이 던지면(사생활 창·샌드박스) 그 탭 동안만 메모리에 둔다 */
  var LS = (function () {
    try { var t = window.localStorage; t.getItem('x'); return t; } catch (e) {
      var m = {};
      return {getItem: function (k) { return Object.prototype.hasOwnProperty.call(m, k) ? m[k] : null; },
              setItem: function (k, v) { m[k] = String(v); }, removeItem: function (k) { delete m[k]; }};
    }
  })();

  /* 처음 보기 — 주소 `?view` 가 둘 가운데 하나면 그것, 아니면 기기 저장값, 아니면 보낸 순서(사용자 결정) */
  function pickView(qsView, stored) {
    if (VIEWS.indexOf(qsView) >= 0) return qsView;
    if (VIEWS.indexOf(stored) >= 0) return stored;
    return 'sent';
  }
  function query(pairs) {
    var out = [];
    pairs.forEach(function (p) {
      var v = p[1];
      if (v === undefined || v === null || v === '' || v === 0 || v === false) return;
      out.push(p[0] + '=' + encodeURIComponent(String(v)));
    });
    return out.join('&');
  }
  function join(base, qs) { return qs ? base + (String(base).indexOf('?') < 0 ? '?' : '&') + qs : base; }
  /* 조각 주소 — `base` 는 뿌리의 `data-rq-rows`(접두가 붙은 채). 빈 값 인자는 뺀다 */
  function rowsUrl(base, o) {
    o = o || {};
    return join(base, query([['view', o.view], ['band', o.band], ['all', o.all ? 1 : ''], ['before', o.before], ['q', o.q]]));
  }
  function itemUrl(base, key) { return join(base, 'key=' + encodeURIComponent(String(key == null ? '' : key))); }
  function seenText(no) { return '#' + no + ' 결과를 봤음으로 뒀다'; }
  /* 행 밀기 판정(R3-7) — 결과 기준: 왼쪽은 봤음 길이 있으면 봤음, 없으면 막힘(24px 에서 멈춤), 오른쪽은 대화. 보낸 순서: 왼쪽은
     막힘(봤음은 결과 기준의 새 결과에만), 오른쪽은 첫 간 곳의 대화. `row` 는 {view, seen, talk} */
  function swipeOf(row, dir) {
    row = row || {};
    if (dir === 'r') return {kind: 'talk'};
    return {kind: row.view === 'res' && row.seen ? 'seen' : 'stop'};
  }

  var W = window.WDReq = {KEY: KEY, LS: LS, pickView: pickView, rowsUrl: rowsUrl, itemUrl: itemUrl, seenText: seenText,
                          swipeOf: swipeOf};

  if (typeof document === 'undefined' || typeof document.querySelector !== 'function') return;

  /* ── 화면 붙이기 ─────────────────────────────────────────────────────────────────────────────────────────────── */
  var WIDE = '(min-width:1180px)', SLIM = '(max-width:599px)', DELAY = 80, FADE = 300, STOP = 24;
  var EDIT = 'input,textarea,select,[contenteditable]';
  var root = null, cur = 'sent', last = {sent: '', res: ''};
  var pseq = 0, want = '', ft = 0;                  /* 판 — 요청 번호, 받는 중이거나 그린 열쇠, 초점 늦춤 */
  var sq = {sent: '', res: ''}, fseq = {sent: 0, res: 0}, first = {sent: null, res: null}, filt = null;

  function mq(q) { try { return !!(window.matchMedia && window.matchMedia(q).matches); } catch (e) { return false; } }
  function wide() { return mq(WIDE); }
  /* 「받는 중」 아이콘(progress_activity)은 돈다 — 서버 `ui.icon` 과 같은 규칙(이슈 #20252) */
  function icon(n) { return '<span class="msr' + (n === 'progress_activity' ? ' spin' : '') + '" aria-hidden="true">' + n + '</span>'; }
  function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function cssq(v) { return window.CSS && CSS.escape ? CSS.escape(v) : String(v).replace(/["\\]/g, '\\$&'); }
  function each(l, f) { Array.prototype.forEach.call(l || [], f); }
  function section(v) { return root.querySelector('section[data-rq-view="' + v + '"]'); }
  function pane() { return root.querySelector('[data-rq-pane]'); }
  function list() { return root.querySelector('[data-rq-list]'); }
  function shown(el) { return !!el && el.offsetParent !== null; }
  function rowOf(el) {
    var r = el && el.closest ? el.closest('a.rq-row[data-key]') : null, l = list();
    return r && l && l.contains(r) ? r : null;
  }
  function rows(v) { var s = section(v); return s ? s.querySelectorAll('a.rq-row[data-key]') : []; }
  function byKey(v, key) { var s = section(v); return s && key ? s.querySelector('a.rq-row[data-key="' + cssq(key) + '"]') : null; }
  function selRow() {
    var a = document.activeElement, r = rowOf(a);
    if (r && !r.closest('[hidden]')) return r;
    var s = section(cur);
    return s ? s.querySelector('a.rq-row.sel') : null;
  }
  function get(url) {
    return fetch(url, {credentials: 'same-origin'}).then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.text(); });
  }
  function frag(html) { var t = document.createElement('template'); t.innerHTML = html; return t.content; }
  function stripZero(el) { if (el) each(el.querySelectorAll('[data-wd-fzero]'), function (z) { z.remove(); }); }
  /* 지금 보기에 사람이 펼친 것이 서 있으면 다시 받기를 미룬다(fresh.js `data-fresh-hold`) — 보기를 바꾸거나 몸을 갈아 낄 때마다 다시 잰다 */
  function syncHold() {
    if (!root) return;
    var s = section(cur);
    if (s && s.querySelector('[data-rq-open]')) root.setAttribute('data-fresh-hold', '');
    else root.removeAttribute('data-fresh-hold');
  }

  /* ── 두 보기 ── */
  function param(name) { try { return new URLSearchParams(location.search).get(name) || ''; } catch (e) { return ''; } }
  function setParam(name, val) {
    try {
      var u = new URL(location.href);
      if (val) u.searchParams.set(name, val); else u.searchParams.delete(name);
      history.replaceState(history.state, '', u.pathname + u.search + u.hash);
    } catch (e) { /* 주소를 못 고쳐도 보기는 바뀐다 */ }
  }
  function paintView(v) {
    cur = v;
    root.setAttribute('data-view', v);
    each(root.querySelectorAll('section[data-rq-view]'), function (s) { s.hidden = s.getAttribute('data-rq-view') !== v; });
    each(root.querySelectorAll('.rq-seg button[data-v]'), function (b) {
      var on = b.getAttribute('data-v') === v;
      b.setAttribute('aria-checked', on ? 'true' : 'false');
      b.tabIndex = on ? 0 : -1;
    });
    syncHold();
  }
  /* 보기 바꾸기 — 기억하고 주소를 고친 뒤, 거르기 글이 그 보기 몸과 다르면 그 글로 받고, 넓은 창이면 그 보기의 고른 줄을 고른다.
     `focus` 면 고른 줄에 초점(키 `v`) */
  function setView(v, focus) {
    if (VIEWS.indexOf(v) < 0) return;
    paintView(v);
    LS.setItem(KEY, v);
    setParam('view', v);
    if (filt) filt.run();
    if (wide()) {
      var r = pickRow(v);
      if (r) { select(r, true); if (focus) focusRow(r); }
      else clearPane();
    } else if (focus) {
      var f = firstShown(v);
      if (f) focusRow(f);
    }
  }
  function firstShown(v) {
    var rs = rows(v);
    for (var i = 0; i < rs.length; i++) if (shown(rs[i])) return rs[i];
    return null;
  }
  /* 보기마다 마지막에 고른 줄, 처음이면 결과 기준은 「새 결과」 첫 줄, 보낸 순서는 첫 줄 */
  function pickRow(v) {
    var r = byKey(v, last[v]);
    if (r && shown(r)) return r;
    if (v === 'res') {
      var s = section(v), n = s ? s.querySelector('section.rq-band[data-band="new"] a.rq-row[data-key]') : null;
      if (n && shown(n)) return n;
    }
    return firstShown(v);
  }
  function focusRow(r) {
    try { r.focus({preventScroll: true}); } catch (e) { r.focus(); }
    r.scrollIntoView({block: 'nearest'});
  }

  /* ── 넓은 창 판 ── */
  function clearPane() {
    ++pseq; want = '';
    var p = pane();
    if (p) p.innerHTML = '<p class="rq-pempty">줄을 고르면 여기 보인다</p>';
  }
  function mark(r) {
    var l = list();
    if (l) each(l.querySelectorAll('a.rq-row.sel'), function (x) { if (x !== r) x.classList.remove('sel'); });
    if (r) r.classList.add('sel');
  }
  /* 줄을 고른다 — `.sel`·기억, 넓은 창이면 판을 받는다(같은 열쇠를 받는 중이거나 그렸으면 다시 안 받는다, `force` 면 받는다) */
  function select(r, now, force) {
    if (!r) return;
    var v = r.closest('section[data-rq-view]'), view = v ? v.getAttribute('data-rq-view') : cur;
    last[view] = r.getAttribute('data-key');
    if (!wide()) return;
    mark(r);
    clearTimeout(ft);
    if (now) load(r, force); else ft = setTimeout(function () { if (r.isConnected) load(r, force); }, DELAY);
  }
  function load(r, force) { loadKey(r.getAttribute('data-key'), force); }
  function loadKey(key, force) {
    var p = pane(), n;
    if (!p || (!force && key === want)) return;
    n = ++pseq; want = key;
    p.setAttribute('aria-busy', 'true');
    fetch(itemUrl(root.getAttribute('data-rq-item'), key), {credentials: 'same-origin'})
      .then(function (res) { return res.text().then(function (t) { return {ok: res.ok, st: res.status, t: t}; }); })
      .then(function (x) {
        if (n !== pseq) return;                          /* 그 사이 다른 줄을 골랐다 */
        p.removeAttribute('aria-busy');
        if (x.ok || x.st === 404) p.innerHTML = x.t;
        else throw new Error(String(x.st));
        if (!x.ok) want = '';
      })
      .catch(function () {
        if (n !== pseq) return;
        p.removeAttribute('aria-busy');
        p.innerHTML = '<p class="rq-pempty">' + icon('warning') + '판을 받지 못했다 — 줄을 다시 고른다</p>';
        want = '';
      });
  }

  /* ── 봤음 — 지금 길(`POST /issues/<n>/seen`, fmt=json)로 누르는 순간 적고, 되돌리기는 `undo=1&prev=` ── */
  function post(url, extra) {
    var b = new URLSearchParams();
    b.set('token', root.getAttribute('data-token') || '');
    b.set('fmt', 'json');
    Object.keys(extra || {}).forEach(function (k) { b.set(k, extra[k]); });
    return fetch(url, {method: 'POST', credentials: 'same-origin', body: b})
      .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); });
  }
  function toast(t, undo) { if (window.esqSwipe && esqSwipe.toast) esqSwipe.toast(t, undo); }
  function noOf(url) { var m = /\/issues\/(\d+)\/seen(?:$|\?)/.exec(url || ''); return m ? m[1] : ''; }
  /* 「새 결과」 띠에서 줄 하나를 뺀다 — 띠 수·「더 보기」 수를 하나씩 줄이고, 빈 띠는 걷는다. 고른 줄이었으면 다음 줄을 고른다 */
  function dropRow(r) {
    var it = r.closest('.rq-it') || r, band = r.closest('section.rq-band'), was = r.classList.contains('sel');
    it.style.transition = 'opacity ' + FADE + 'ms';
    it.style.opacity = '0';
    setTimeout(function () {
      var next = null;
      if (was && it.nextElementSibling) next = it.nextElementSibling.querySelector('a.rq-row[data-key]');
      it.remove();
      if (band && band.isConnected) {
        var n = Math.max(0, (parseInt(band.getAttribute('data-total'), 10) || 1) - 1), c = band.querySelector('.rq-bh .n');
        band.setAttribute('data-total', String(n));
        if (c) c.textContent = String(n);
        each(band.querySelectorAll('button.rq-more[data-more]'), function (b) {
          var m = /(?:^| )l(\d+)(?: |$)/.exec(b.className), left = m ? n - parseInt(m[1], 10) : 0;
          if (left > 0) b.textContent = left + '건 더 보기'; else b.remove();
        });
        if (!n) band.remove();
      }
      if (was && wide()) { var nr = next && shown(next) ? next : pickRow(cur); if (nr) select(nr, true); else clearPane(); }
    }, FADE);
  }
  function seen(url, r) {
    if (!url) return;
    if (r) { if (r._rqBusy) return; r._rqBusy = 1; }
    var no = noOf(url);
    post(url).then(function (j) {
      if (!j || !j.ok) throw new Error('refused');
      var prev = j.prev || '';
      if (r && r.isConnected) dropRow(r);
      toast(seenText(no), function () {
        post(url, {undo: '1', prev: prev}).then(function () { refresh('res'); })
          .catch(function () { toast('되돌리지 못했다 — 새로고침해 확인한다'); });
      });
    }).catch(function () {
      if (r) { r._rqBusy = 0; r.style.transform = ''; }      /* 밀려 나간 줄을 제자리로 */
      toast('봤음을 적지 못했다');
    });
  }
  W._seen = seen;

  /* ── 거르기(web/filterbox.js `wdFilter.mount`) — 보이는 보기만 거르고, 쉰 뒤 서버가 그 보기 몸을 그 글로 다시 그린다 ── */
  function ids(r) { return (r.textContent.match(/#\d+/g) || []).map(function (x) { return x.slice(1); }); }
  function apply(q) {
    var s = section(cur);
    if (!s) return {n: null};
    if (!q) { each(s.querySelectorAll('.rq-it[hidden], a.rq-row[hidden]'), function (x) { x.hidden = false; }); return {n: null}; }
    var mk = s.querySelector('[data-wd-total]');
    if (mk && (mk.getAttribute('data-q') || '') === q) return {n: parseInt(mk.getAttribute('data-wd-total'), 10) || 0};
    var n = 0, M = window.wdFilter;
    each(s.querySelectorAll('a.rq-row[data-key]'), function (r) {
      var ok = !M || M.match(q, ids(r), r.textContent), box = r.closest('.rq-it') || r;
      box.hidden = !ok;
      if (ok) n++;
    });
    return {n: n, more: true};                        /* 서버가 날짜 밖까지 찾는다 — 그 답이 오기 전까지는 「n건+」 */
  }
  function server(q) {
    var v = cur, s = section(v);
    if (!s || sq[v] === q) return null;
    if (!q && first[v] !== null) { s.innerHTML = first[v]; sq[v] = ''; swapped(v); return Promise.resolve(); }
    var n = ++fseq[v];
    return get(rowsUrl(root.getAttribute('data-rq-rows'), {view: v, q: q})).then(function (t) {
      if (n !== fseq[v]) return;
      s.innerHTML = t; sq[v] = q; swapped(v);
    });
  }
  function topRow() {
    var r = firstShown(cur);
    if (!r) return null;
    r.click();
    return false;
  }
  /* 몸을 갈아 끼운 뒤 — 몸 안 0건 줄은 걷고(쪽의 0건 줄 하나를 거르기 칸이 쥔다), 고른 줄을 되살린다 */
  function swapped(v) {
    stripZero(section(v));
    syncHold();
    if (v !== cur || !wide()) return;
    var r = byKey(v, last[v]);
    if (r && shown(r)) { mark(r); if (r.getAttribute('data-key') !== want) select(r, true); }
    else { var f = pickRow(v); if (f) select(f, true); else clearPane(); }
  }

  /* ── 더 보기·더 앞·이 일 보기 ── */
  function busyBtn(b, txt) { b.disabled = true; b.innerHTML = icon('refresh') + esc(txt); }
  function failBtn(b) { b.disabled = false; b.textContent = '못 받았다 — 다시 누른다'; }
  /* 띠 하나를 통째로 받는다(`band=<띠>&all=1`). 펼친 「끝난 것」을 다시 누르면 접힌 꼴로 받는다. 받은 띠로 그 자리를 갈아 낀다.
     `then` 은 갈아 낀 뒤, `fail` 은 못 받았을 때 부른다 */
  function band(name, b, then, fail) {
    var sec = b ? b.closest('section.rq-band') : section('res') && section('res').querySelector('section.rq-band[data-band="' + name + '"]');
    var fold = name === 'done' && sec && sec.classList.contains('rq-all');
    if (b) {
      if (b.disabled) return;
      if (b.classList.contains('rq-fold')) b.disabled = true;
      else busyBtn(b, (parseInt(sec && sec.getAttribute('data-total'), 10) || 0) + '건 받는 중');
    }
    get(rowsUrl(root.getAttribute('data-rq-rows'), {view: 'res', band: name, all: fold ? 0 : 1})).then(function (t) {
      var f = frag(t), n = f.querySelector('section.rq-band');
      if (n && !fold) n.setAttribute('data-rq-open', '');
      if (sec && sec.isConnected) { if (n) sec.replaceWith(f); else sec.remove(); }
      else if (n) { var s = section('res'); if (s) s.appendChild(f); }
      if (filt && filt.q()) apply(filt.q());
      var x = byKey('res', last.res);
      if (x && wide() && cur === 'res') mark(x);
      syncHold();
      if (then) then();
    }).catch(function () { if (b && b.isConnected) failBtn(b); if (fail) fail(); });
  }
  function before(b) {
    if (b.disabled) return;
    busyBtn(b, '받는 중');
    get(rowsUrl(root.getAttribute('data-rq-rows'), {view: 'sent', before: b.getAttribute('data-before')})).then(function (t) {
      if (!b.isConnected) return;
      var mk = document.createElement('i');
      mk.hidden = true; mk.setAttribute('data-rq-open', '');
      b.parentNode.insertBefore(mk, b);
      b.parentNode.insertBefore(frag(t), b);
      b.remove();
      syncHold();
    }).catch(function () { if (b.isConnected) failBtn(b); });
  }
  /* 목록에 줄이 없는 열쇠의 판을 바로 연다 — 넓은 창은 오른쪽 판에 받고, 그 밖은 시트에 받는다. 결과 기준 목록은 지난 7일 변화만
     싣고, 더 앞 쪽의 간 곳은 그 쪽 범위로 묶은 열쇠라 목록에 없을 수 있다(서버 `myreq.item` 은 그 열쇠도 찾는다). 조용히 멈추지 않는다 */
  var MISS = '결과 기준 목록(지난 7일)에 없는 일이라 판만 열었다';
  function openKey(key) {
    if (wide() && pane()) { mark(null); loadKey(key, true); toast(MISS); return; }
    var S = window.esqSheet, n = ++dseq;
    if (!S || !S.open || !S.open('<div class="shead sd-head"><b class="sd-t">이 일</b><button type="button" class="sclose" aria-label="닫기">×</button></div>'
        + '<div class="sd-body" data-rq-miss><p class="rq-pempty">' + icon('progress_activity') + '받는 중</p></div>', {label: '이 일'})) {
      toast('이 일을 목록에서 찾지 못했다');
      return;
    }
    toast(MISS);
    var b = document.querySelector('.sheet [data-rq-miss]');
    fetch(itemUrl(root.getAttribute('data-rq-item'), key), {credentials: 'same-origin'})
      .then(function (res) { return res.text().then(function (t) { if (!res.ok && res.status !== 404) throw new Error(String(res.status)); return t; }); })
      .then(function (t) { if (n === dseq && b && b.isConnected) b.innerHTML = t; })
      .catch(function () { if (n === dseq && b && b.isConnected) b.innerHTML = '<p class="rq-pempty">' + icon('warning') + '판을 받지 못했다</p>'; });
  }
  W._openKey = function (key) { openKey(key); };
  /* [이 일 보기] — 결과 기준으로 바꾸고 그 열쇠 줄을 고른다. 접힌 띠 안이면 그 띠를 펼쳐 받은 뒤 고르고, 펼쳐도 없으면 그 열쇠의 판을
     바로 연다(`openKey`) */
  function goto(key) {
    if (window.esqSheet && esqSheet.isOpen && esqSheet.isOpen()) esqSheet.close('act');
    if (cur !== 'res') setView('res', false);
    var land = function () {
      var r = byKey('res', key);
      if (!r || !shown(r)) return false;
      select(r, true);
      focusRow(r);
      r.scrollIntoView({block: 'center'});
      return true;
    };
    if (land()) return;
    var r = byKey('res', key), it = r && r.closest('.rq-it'), name = it ? it.getAttribute('data-band') : 'done';
    var rs = section('res'), open = rs && rs.querySelector('section.rq-band.rq-all[data-band="done"]');
    if (name === 'done' && open) { openKey(key); return; }   /* 이미 펼친 「끝난 것」에도 없다 — 다시 받으면 접힌다 */
    band(name, null, function () { if (!land()) openKey(key); }, function () { openKey(key); });
  }

  /* ── 새로 받기(셸 신선도 web/fresh.js 가 부른다) — 지금 보기를 그 글 그대로 다시 받는다. 다른 보기는 다음에 켤 때 받는다 ── */
  function refresh(v) {
    v = v || cur;
    var s = section(v), q = filt ? filt.q() : '';
    if (!s) return Promise.resolve();
    var n = ++fseq[v];
    first[VIEWS[1 - VIEWS.indexOf(v)]] = null;
    sq[VIEWS[1 - VIEWS.indexOf(v)]] = null;
    return get(rowsUrl(root.getAttribute('data-rq-rows'), {view: v, q: q})).then(function (t) {
      if (n !== fseq[v]) return;
      s.innerHTML = t; sq[v] = q; if (!q) first[v] = t;
      swapped(v);
      if (filt && q) filt.run();
    });
  }

  /* ── 키 — 셸 키 층보다 먼저 듣고 처리한 키만 가져간다 ── */
  function keyOf(e) {
    var K = window._kb0;
    if (K && K.ch) return K.ch(e);
    return e.key && e.key.length === 1 ? e.key.toLowerCase() : '';
  }
  function take(e) { e.preventDefault(); e.stopImmediatePropagation(); }
  function onKey(e) {
    if (e.defaultPrevented || e.isComposing || e.keyCode === 229 || e.ctrlKey || e.metaKey || e.altKey) return;
    if (!document.documentElement.classList.contains('hkon')) return;
    var t = e.target, b = document.body;
    if (t && t.closest && (t.closest(EDIT) || t.closest('.sheet,dialog,[role=dialog]'))) return;
    if (b && (b.classList.contains('hk-g') || b.classList.contains('hinting'))) return;
    if (document.querySelector('dialog[open]') || (window.esqSheet && esqSheet.isOpen && esqSheet.isOpen())) return;
    var p = pane();
    if (e.key === 'Escape') {
      var s = section(cur), r = s && s.querySelector('a.rq-row.sel');
      /* 판에서 고른 행으로 — 앞 층이 받은 Esc 는 위 defaultPrevented 에서 비켰다(이슈 #20292 겹친 층 Esc) */
      if (p && p.contains(document.activeElement) && r) { e.preventDefault(); e.stopImmediatePropagation(); focusRow(r); }
      return;
    }
    if (e.shiftKey) return;
    var c = keyOf(e), row;
    if (c === 'v') { take(e); setView(cur === 'sent' ? 'res' : 'sent', true); return; }
    if (c === 'f' && mq(SLIM)) { take(e); openFind(true); return; }
    if (c !== 'o' && c !== 'e') return;
    row = selRow();
    if (!row) return;
    if (c === 'o' && row.getAttribute('data-o')) { take(e); location.href = row.getAttribute('data-o'); return; }
    if (c === 'e' && row.getAttribute('data-seen')) { take(e); seen(row.getAttribute('data-seen'), row); }
  }
  function openFind(focus) {
    var box = root.querySelector('[data-wd-fbox]'), inp = box && box.querySelector('[data-wd-filter]');
    if (!box) return;
    box.classList.add('open');
    if (focus && inp) { inp.focus(); if (inp.select) inp.select(); }
  }

  /* ── 폰 손짓(작업 8) — 누름은 링크(엔진이 `a` 위 탭을 건너뛴다), 길게 누름은 판을 담은 시트, 밀기는 봤음·대화 ── */
  function talkNo(u) { var m = /\/issues\/(\d+)\/talk/.exec(u || ''); return m ? m[1] : ''; }
  var dseq = 0;
  function gestures() {
    var S = window.esqSwipe;
    if (!S) return;
    S.bind('[data-rq]', 'a.rq-row', function (r, dir) {
      var sec = r.closest('section[data-rq-view]'), t = r.getAttribute('data-talk') || '';
      var k = swipeOf({view: sec ? sec.getAttribute('data-rq-view') : cur, seen: r.getAttribute('data-seen') || '', talk: t}, dir).kind;
      if (k === 'seen') return {label: '봤음', icon: 'visibility', cls: 'go', run: function (x) { seen(x.getAttribute('data-seen'), x); }};
      if (k === 'talk' && t) {
        var no = talkNo(t);
        return {label: no ? '#' + no + ' 대화' : '대화', icon: 'forum', cls: 'go', run: function () { S.leave(); location.assign(t); }};
      }
      return {stop: STOP, cls: 'stop'};
    });
    /* 길게 누름 시트 — 그 줄의 판(`/requests/item`)을 받아 시트 몸에 넣는다. 시트 안 좌우 넘김은 같은 보기의 보이는 줄을 돈다 */
    S.detail('[data-rq]', 'a.rq-row', {title: '.rq-t', meta: '.rq-r', key: 'data-key', lines: true, group: 'section[data-rq-view]',
      open: function (sheet, r) {
        var b = sheet.querySelector('.sd-body'), n = ++dseq;
        if (!b) return;
        b.innerHTML = '<p class="rq-pempty">' + icon('progress_activity') + '받는 중</p>';
        fetch(itemUrl(root.getAttribute('data-rq-item'), r.getAttribute('data-key')), {credentials: 'same-origin'})
          .then(function (res) { return res.text().then(function (t) { if (!res.ok && res.status !== 404) throw new Error(String(res.status)); return t; }); })
          .then(function (t) { if (n === dseq && b.isConnected) b.innerHTML = t; })
          .catch(function () { if (n === dseq && b.isConnected) b.innerHTML = '<p class="rq-pempty">' + icon('warning') + '판을 받지 못했다 — 다시 길게 누른다</p>'; });
      }});
    /* 뒤로 가기 캐시로 돌아오면 밀려 나간 줄을 제자리로 */
    window.addEventListener('pageshow', function (e) {
      if (!e.persisted || !root) return;
      each(root.querySelectorAll('a.rq-row[style]'), function (x) { x.style.transform = ''; x.style.transition = ''; });
    });
  }

  function boot(r) {
    if (!r || r._rq) return;
    r._rq = 1;
    root = r;
    paintView(pickView(param('view'), LS.getItem(KEY)));
    var inp = root.querySelector('[data-wd-filter]'), q0 = inp ? inp.value.trim() : '';
    VIEWS.forEach(function (v) { var s = section(v); sq[v] = q0; first[v] = s && !q0 ? s.innerHTML : null; stripZero(s); });
    if (q0) openFind(false);
    if (inp && window.wdFilter) {
      filt = window.wdFilter.mount(inp, {
        apply: apply, server: server, top: topRow,
        zero: function () { var l = list(); return l ? l.querySelector(':scope > [data-wd-fzero]') : null; }
      });
    }

    /* 나눔 — 누름·화살표 */
    each(root.querySelectorAll('.rq-seg button[data-v]'), function (b) {
      b.addEventListener('click', function () { setView(b.getAttribute('data-v'), false); });
      b.addEventListener('keydown', function (e) {
        if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
        e.preventDefault(); e.stopPropagation();
        var to = cur === 'sent' ? 'res' : 'sent', nb = root.querySelector('.rq-seg button[data-v="' + to + '"]');
        setView(to, false);
        if (nb) nb.focus();
      });
    });

    /* 초점이 줄에 오면 고른다(넓은 창은 80ms 늦춰 판을 받는다) */
    document.addEventListener('focusin', function (e) { var rr = rowOf(e.target); if (rr) select(rr, false); });
    document.addEventListener('click', function (e) {
      var t = e.target;
      if (!t || !t.closest || e.defaultPrevented) return;
      var plain = !e.button && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey;
      var rr = rowOf(t);
      if (rr) {
        /* 넓은 창의 마우스 한 번 누름은 고르기만 — 두 번 누름·키보드 누름(detail 0)·수정 키는 링크대로 */
        if (plain && e.detail === 1 && wide()) { e.preventDefault(); focusRow(rr); select(rr, true); }
        return;
      }
      var inside = root.contains(t) || !!t.closest('.sheet');
      if (!inside) return;
      var g = t.closest('[data-goto]');
      if (g) { e.preventDefault(); goto(g.getAttribute('data-goto')); return; }
      var sb = t.closest('button[data-seen]');
      if (sb) {
        e.preventDefault();
        var ph = sb.closest('.rq-pb') && sb.closest('.rq-pb').previousElementSibling, k = ph && ph.getAttribute('data-key');
        seen(sb.getAttribute('data-seen'), k ? byKey('res', k) : null);
        return;
      }
      if (!root.contains(t)) return;
      var f = t.closest('[data-rq-find]');
      if (f) { var box = root.querySelector('[data-wd-fbox]'); if (box && box.classList.contains('open') && !(box.querySelector('input') || {}).value) box.classList.remove('open'); else openFind(true); return; }
      var m = t.closest('button[data-more]');
      if (m) { e.preventDefault(); band(m.getAttribute('data-more'), m); return; }
      var bf = t.closest('button[data-before]');
      if (bf) { e.preventDefault(); before(bf); }
    });
    document.addEventListener('keydown', onKey);
    gestures();
    try {
      var wm = window.matchMedia(WIDE), onW = function () { if (wm.matches) { var x = pickRow(cur); if (x) select(x, true); } };
      if (wm.addEventListener) wm.addEventListener('change', onW); else if (wm.addListener) wm.addListener(onW);
    } catch (e) { /* matchMedia 없음 */ }
    (window.wdFresh = window.wdFresh || {}).refresh = function () { return refresh(cur); };
    if (wide()) { var f0 = pickRow(cur); if (f0) select(f0, true); }
  }
  W.boot = boot;
})();
