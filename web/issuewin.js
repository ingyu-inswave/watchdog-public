/* 이슈 창·따로 창·폰 넘김 자리(이슈 #20445 판 1) — 이슈 목록에서 이슈를 누르면 칸 안 이슈 문서(`?wdiw=1`)를 오른쪽 창(pane)이나
   따로 창(window)에 싣는다. 셸 번들(`ui.SHELL_JS_PARTS`)이 아니라 따로 등록한 자산이다 — 셸 번들에 넣으면 셸 해시가 바뀌어 설정과
   무관하게 폰·사외 길 모든 화면의 바이트가 바뀐다(ui.py `ISSUEWIN_JS_URL` 주석). 설정이 `page` 가 아닌 `/issues` 목록 쪽과
   이슈 정보·대화 면, 표지 문서(`body.iwin`)에만 `ui.issuewin_tags()` 로 선다.
   DOM 없는 판정은 `wdIssueWin.pure` 에 모았다(tests/test_issuewin_js.py 가 node 로 잰다). 배선은 작업 4~8 이 `boot()` 에 얹는다. */
(function(){
  if (typeof window === 'undefined' || window.wdIssueWin) return;
  var W = window, D = document;
  var KEEP = 320, MAXW = 1120, MINW = 560, RAIL_FOLD = 56, DRAFT_MAX = 5, TTL_MS = 60000;
  var RESERVE = KEEP + MINW;
  function faceOf(href){
    var m = /\/issues\/(\d+)(?:\/(talk|around))?(?:[?#]|$)/.exec(String(href || ''));
    return m ? {iid: m[1], face: m[2] || 'info'} : null;
  }
  /* 다음 이슈로 이어 갈 면 — 그림(이슈 둘레, 이슈 #20806)은 그 이슈에서 부른 것이라 잇지 않는다 */
  function carry(face){ return face === 'talk' ? 'talk' : 'info'; }
  /* 다시 싣지 않고 그 주소를 보일 수 있는 문서의 이름 — 그림은 한 문서가 모든 이슈의 그림을 보이고, 이슈 화면은 제 것만 보인다 */
  function docOf(href){ var f = faceOf(href); return !f ? '' : f.face === 'around' ? 'around' : f.iid + '/' + f.face; }
  /* 판 안에서 지나온 칸의 적기 — i 째 칸에 서면 그 뒤는 잊는다. 첫 칸이면 새로 시작한다. 사이가 비면(놓친 칸이 있다) 되살릴 수 없어 null */
  function trailPut(list, i, at){ return i === 0 ? [at] : list && i > 0 && i <= list.length ? list.slice(0, i).concat([at]) : null; }
  /* POST 답 문서(`body.iw-post`, 주소가 `/issues/<n>/<동작>`)의 이슈·면 — 보낸 화면이 그 이슈면 그 면, 아니면 정보 */
  function postFace(href, ref){
    var m = /\/issues\/(\d+)\//.exec(String(href || '')), r = faceOf(ref);
    return m ? {iid: m[1], face: r && r.iid === m[1] ? r.face : 'info'} : null;
  }
  function paneUrl(base, iid, face){
    return (base || '') + '/issues/' + iid + (face === 'info' ? '' : '/' + face) + '?wdiw=1' + (face === 'info' ? '#info' : '');
  }
  /* 판에 선 문서가 이슈 화면(정보·대화·그림)이 아니면 맨 위 창이 갈 주소(표지 뗀 것), 이슈 화면이면 null — 판 안 스크립트 이동(`__off` 는 주소만
     고친다)·GET 폼·이슈 밖 POST 착지가 판 안에 다른 화면을 세우면 이것으로 바깥에 넘긴다 */
  function outside(href){
    if (!href || href === 'about:blank' || faceOf(href)) return null;
    try { var x = new URL(href); x.searchParams.delete('wdiw'); return x.pathname + x.search + x.hash; } catch (e) { return null; }
  }
  function hashOf(iid, face){ return '#iw=' + iid + '/' + face; }
  function readHash(h){
    var m = /^#iw=(\d+)\/(talk|info|around)$/.exec(String(h || ''));
    return m ? {iid: m[1], face: m[2]} : null;
  }
  /* from: 연 행의 열쇠 — 같은 이슈가 목록에 두 번 서면(끝남 줄과 접이, 이슈 #20762) 연 자리가 차례의 자리다. 없으면 먼저 선 자리 */
  function orderOf(items, from){
    var out = [], seen = {}, own = null;
    for (var j = 0; from && j < items.length; j++) if (items[j].key === from) own = faceOf(items[j].href);
    for (var i = 0; i < items.length; i++){
      var f = faceOf(items[i].href);
      if (!f || seen[f.iid] || (own && f.iid === own.iid && items[i].key !== from)) continue;
      seen[f.iid] = 1;
      out.push({iid: f.iid, key: items[i].key || ''});
    }
    return out;
  }
  function indexOf(order, iid){
    for (var k = 0; k < order.length; k++) if (order[k].iid === String(iid)) return k;
    return -1;
  }
  function stepOf(order, cur, dir, last){
    var i = indexOf(order, cur);
    if (i < 0) i = indexOf(order, last);
    if (i < 0) return {iid: null, edge: false};
    var j = i + dir;
    if (j < 0 || j >= order.length) return {iid: null, edge: true};
    return {iid: order[j].iid, edge: false};
  }
  function label(order, cur){
    var i = indexOf(order, cur);
    return i < 0 ? '목록 밖' : '목록 ' + (i + 1) + ' / ' + order.length;
  }
  function paneFit(vw, rail, secw){
    var fold = false;
    rail = Math.max(0, Number(rail) || 0); secw = Math.max(0, Number(secw) || 0);
    if (vw - rail - secw < RESERVE && rail > RAIL_FOLD) { fold = true; rail = RAIL_FOLD; }
    var w = Math.min(MAXW, vw - rail - secw - KEEP), cover = w < MINW;
    if (cover) w = Math.max(0, Math.min(MAXW, vw - rail - secw));
    return {w: w, fold: fold, cover: cover, rail: rail};
  }
  function draftAdd(list, key){
    var l = list.filter(function(k){ return k !== key; });
    l.push(key);
    return {list: l, ask: l.length > DRAFT_MAX ? l[0] : null};
  }
  function chip(list){
    if (!list.length) return '';
    return '쓰던 글 #' + list[0].split(':')[0] + (list.length > 1 ? ' 외 ' + (list.length - 1) : '');
  }
  function askText(list){
    var ids = list.map(function(k){ return '#' + k.split(':')[0]; });
    return {title: '쓰던 글이 있는 이슈가 ' + ids.length + '건 있다', body: '다른 화면으로 가면 ' + ids.join(', ') + ' 에 쓰던 글이 사라진다.'};
  }
  /* 저장된 대화 초안의 쓴 시각 — 쓰던 것이 없으면 null. web/sessionchat.js `draftUnpack` 과 같이 읽는다: `{t, at, f}` 의 글이나 첨부가
     있으면 at, JSON 객체가 아니면 옛 맨 글(가장 오래된 것으로 0) */
  function draftAt(raw){
    if (raw == null || raw === '') return null;
    var o = null;
    try { o = JSON.parse(raw); } catch (e) { o = null; }
    if (!o || typeof o !== 'object' || typeof o.t !== 'string') return String(raw).trim() ? 0 : null;
    return o.t.trim() || (Array.isArray(o.f) && o.f.length) ? +o.at || 0 : null;
  }
  function nextToFetch(order, cur, dir, got, now, last){
    var s = stepOf(order, cur, dir || 1, last);
    if (!s.iid) return null;
    var at = got[s.iid];
    return at != null && now - at < TTL_MS ? null : s.iid;
  }
  function barOf(snap, iid){
    var none = {list: (snap && snap.list) || /*app*/'/issues', n: 0, of: 0, prev: null, next: null};
    if (!snap || !snap.order) return none;
    var i = indexOf(snap.order, iid);
    if (i < 0) return none;
    var o = snap.order;
    return {list: snap.list, n: i + 1, of: o.length, prev: i > 0 ? o[i - 1].iid : null, next: i < o.length - 1 ? o[i + 1].iid : null};
  }
  /* 표지 문서(판·따로 창 안 이슈 문서)의 키 한 번이 무엇을 하나 — o: {ch(`_kb0.ch(e)`), key, ctrl, meta, alt, shift, repeat, composing, prevented(앞 처리기가
     먹었다), edit(글 칸 안), radio(라디오 위 — ← 는 라디오 묶음 몫, 이슈 #20794), hkg(`g` 대기 중), hk(키 층이 산다 = 단축키 켬), modal(열린 대화 상자)}. 돌려주는 값 — 'esc'(뜻 판정은 `takeEsc` 가 한다)·
     'next'·'prev'·'close'(←)·null. Esc 만 단축키를 꺼도 받고, 글자·← 는 키 층이 사는 문서에서만 받는다(목록 문서의 j·k·← 와 같은 조건) */
  function markerKey(o){
    if (!o || o.ctrl || o.meta || o.alt || o.composing || o.repeat) return null;
    if (o.key === 'Escape') return o.modal ? null : 'esc';
    if (o.prevented || o.shift || o.edit || o.hkg || o.modal || !o.hk) return null;
    if (o.ch === 'j') return 'next';
    if (o.ch === 'k') return 'prev';
    return o.key === 'ArrowLeft' && !o.radio ? 'close' : null;
  }
  /* 닫기 요청(how)이 창이 아니라 떠 있는 쓰던 글 묻는 줄을 먼저 걷나 — Esc·← 는 한 겹씩이라 줄이 떠 있으면 줄만 걷는다(× 단추·뒤로 가기 등은 아니다) */
  function askFirst(how, asking){ return !!asking && (how === 'esc' || how === 'key'); }
  var P = {faceOf: faceOf, docOf: docOf, trailPut: trailPut, carry: carry, postFace: postFace, paneUrl: paneUrl, hashOf: hashOf, readHash: readHash, orderOf: orderOf, stepOf: stepOf, label: label,
           paneFit: paneFit, outside: outside, draftAdd: draftAdd, chip: chip, askText: askText, nextToFetch: nextToFetch, barOf: barOf,
           draftAt: draftAt, markerKey: markerKey, askFirst: askFirst, RESERVE: RESERVE};

  /* ── 이슈 창(작업 4) — 목록 문서 몸 끝의 판 하나(`#iw-pane`). 막는 창이 아니다 — 목록·동작 판·조수 창을 그대로 쓴다.
     열기: window capture click 하나가 「detail 0 인 목록 주 링크(두 번 누름·Enter·→ 가 낸 합성 누름)」와 「동작 판 정보·대화 단추의 평범한
     누름」만 받아 `preventDefault` 한다(flow.js 는 고치지 않는다 — 그 처리기는 막힌 누름을 비킨다). 차례는 열 때 한 번 찍고(`orderOf`) 창이 연
     동안 30초 갈아 끼우기가 와도 그대로다. 면은 열 때 정하고 넘겨도 같고, iframe `load` 마다 실제 주소로 고친다. 주소는 열 때 기록 한 칸
     (`#iw=<n>/<면>`), 넘기기·면 바꾸기는 바꿔 쓴다. iframe 은 늘 `location.replace` 로 옮긴다 — `src` 를 바꾸면 탭 기록이 쌓여 뒤로 가기가
     iframe 을 되돌린다(web/secwin.js `goFrame` 과 같은 까닭). 닫으면 `about:blank` — 닫힌 판은 열람을 적지 않는다(secwin.js 머리 4번). */
  var PHONE_Q = '(max-width:1179px) and (pointer:coarse)';          /* 폰 판정 — web/sheet.js 3행과 같은 글 */
  var FAIL_MS = 10000, ORDER_KEY = 'wd.iw.order';                   /* 설계 판단 33 — 10초 안에 안 서면 실패 */
  var GAP_MS = 150, DRAFT_PFX = 'talk:draft:';                      /* 받기 전 멈춤 · 대화 글 칸 초안 열쇠(web/sessionchat.js DRAFT_PFX) */
  /* 따로 창(작업 7) — 창 이름 하나(같은 이름이면 브라우저가 그 창을 다시 쓴다), 차례(창 사이에 나눠야 해 기기 저장소), 창 안 마지막 목록 이슈·넘긴
     쪽(문서가 넘길 때마다 바뀌므로 그 창의 탭 저장소) */
  var AT_KEY = 'wd.iw.at';                                          /* {row: 닫으면 돌아갈 행의 이슈, at: 판 안에서 지나온 칸 [{u: 주소, s: history.state}]} — 새로 고친 판이 다시 쌓는다(이슈 #20806) */
  var GO_MS = 50;                                                   /* 헛도는 칸을 건너뛴 뒤 판을 싣기까지 — 끝났다는 사건이 없다(web/desk.js 의 같은 이름) */
  var WIN_NAME = 'wd-iw', WIN_KEY = 'wd.iw.win', SOLO_KEY = 'wd.iw.solo';
  var S = {open: false, iid: '', face: 'info', order: [], last: '', dir: 1, title: '', opener: null, myFold: false,
           trail: [], floor: -1, row: '',         /* row — 닫으면 돌아갈 행. 그림에서 돌아다닌 이슈로는 안 옮긴다 */
           replay: null, timer: 0, fitT: 0, rzT: 0, blankT: 0, secw: null, sr: null, backing: false,
           got: {}, pfT: 0, ac: null, backN: 0, next: null, then: null, drafts: [], win: false, far: '', bar: null, back: false, y0: 0, rolled: false};
  var askEl = null;
  var pane = null, frame = null, waitEl = null;

  function root(){ return D.documentElement; }
  function list(){ return D.querySelector('[data-pane=list]'); }
  function base(){ return W.WD_BASE || ''; }
  function here(){ return location.pathname + location.search; }
  function phone(){ return !!(W.matchMedia && W.matchMedia(PHONE_Q).matches); }
  /* 칸 하나 꼴 셸(설정 「한 화면씩」, `wdDesk.solo`)의 칸 문서면 셸 창, 아니면 null. 레일과 조수 창은 셸에 있고 이 문서의 폭에서 이미 빠졌다 */
  function shell(){
    try { var p = W.parent; return p && p !== W && p.wdDesk && p.wdDesk.solo ? p : null; } catch (e) { return null; }   /* 다른 출처 부모는 읽기가 던진다 */
  }
  function sec(){ return (shell() || W).wdSecWin; }
  /* 앞에 선 화면인가 — solo 는 지나온 화면의 칸을 살려 두어 이슈 창을 연 채 가려질 수 있다. 조수 창의 자리(`reserve`)는 앞 칸만 잡는다 */
  function ahead(){
    var p = shell(), f;
    try { f = p && W.frameElement; return !f || f.getAttribute('data-id') === String(p.wdDesk.front()); } catch (e) { return true; }
  }
  /* 이 목록 문서가 이슈를 어디에 여나 — 설정 「이슈 창」(pane)·「따로 창」(window)인 목록 문서, 「탭으로」의 칸 문서·표지 문서 자신·폰 판정이
     아닐 때. 그 밖(「화면째」 포함)은 '' — 가로채지 않는다 */
  function mode(){
    var l = list(), b = D.body, m = l && l.getAttribute('data-open-in');
    return (m === 'pane' || m === 'window') && b && (!b.classList.contains('slot') || shell()) && !b.classList.contains('iwin') && !phone() ? m : '';
  }
  function live(){ return mode() === 'pane'; }
  function idx(iid){
    for (var k = 0; k < S.order.length; k++) if (S.order[k].iid === String(iid)) return k;
    return -1;
  }
  function esc(t){ return String(t).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function ic(name, cls){ return '<span class="msr' + (cls ? ' ' + cls : '') + '" aria-hidden="true">' + name + '</span>'; }
  function note(t){ if (W.esqSwipe && W.esqSwipe.toast) W.esqSwipe.toast(t); }

  /* 차례 — 목록 안 보이는 행(`_kb0.rows()` 가 숨은 행·접힌 묶음을 빼고 펼친 관련 이슈 줄은 넣는다)의 주 링크. 새로 고침 복원과 폰 넘김 자리가
     `wd.iw.order` 를 읽는다 */
  function rowsOrder(){
    var l = list(), kb = W._kb0, items = [], at = D.activeElement && D.activeElement.closest ? D.activeElement.closest('[data-nav-item][data-key]') : null;
    if (l && kb) kb.rows().forEach(function(x){
      if (!l.contains(x.row)) return;
      var a = x.row.matches('a[data-nav-main][href]') ? x.row : x.row.querySelector('a[data-nav-main][href]');
      items.push({key: x.row.getAttribute('data-key') || '', href: a ? a.getAttribute('href') : ''});
    });
    return P.orderOf(items, at && l && l.contains(at) ? at.getAttribute('data-key') : '');
  }
  function snap(){
    S.order = rowsOrder();
    try { W.sessionStorage.setItem(ORDER_KEY, JSON.stringify({list: here(), order: S.order, at: Date.now()})); } catch (e) { /* 막힌 저장소 — 복원만 빠진다 */ }
  }
  /* 목록에서 이슈의 행 — 차례가 든 열쇠(관련 이슈 줄 kid-…)가 먼저, 없으면 issue-<번호> */
  function rowFor(iid){
    var l = list(), i = idx(iid), r = null;
    if (!l || !iid) return null;
    if (i >= 0 && S.order[i].key) r = l.querySelector('[data-key="' + S.order[i].key + '"]');
    return r || l.querySelector('[data-key="issue-' + iid + '"]');
  }
  function mark(iid){
    var l = list(), r = iid ? rowFor(iid) : null;
    if (l) Array.prototype.forEach.call(l.querySelectorAll('.iw-cur'), function(x){ if (x !== r) x.classList.remove('iw-cur'); });
    if (r) r.classList.add('iw-cur');
    return r;
  }
  /* 넘길 때 목록의 고른 행 표시를 옮긴다 — 행이 띠 밖이면만 굴린다. 동작 판은 열지 않는다. 따로 창이 부르면(이 문서의 판은 닫혀 있다)
     그 이슈를 `S.far` 에 들어 30초 갈아 끼우기 뒤에도 다시 단다 — 빈 값이면 표시를 걷는다(창을 닫았다) */
  function follow(iid){
    if (!S.open) S.far = iid ? String(iid) : '';
    var r = mark(iid), b = r && r.getBoundingClientRect();
    if (b && (b.top < 0 || b.bottom > (W.innerHeight || root().clientHeight))) r.scrollIntoView({block: 'nearest'});
    return !!r;
  }

  /* ── 판 ── */
  function btn(k, name, tip){
    return '<button type="button" class="iw-b ico" data-iw="' + k + '" aria-label="' + tip + '" title="' + tip + '">' + ic(name) + '</button>';
  }
  function build(){
    if (pane) return;
    pane = D.createElement('aside');
    pane.id = 'iw-pane';
    pane.className = 'iw-pane';
    pane.setAttribute('aria-label', '이슈 창');
    pane.hidden = true;
    /* 머리 한 줄 48px — 위·아래, 차례 글, #번호, 쓰던 글 칩(`.iw-draft`), 크게 보기, 닫기. 그 밑에 쓰던 글 묻는 줄(막는 창 아님) */
    pane.innerHTML = '<div class="iw-head">' + btn('prev', 'arrow_upward', '이전 이슈 (k)') + btn('next', 'arrow_downward', '다음 이슈 (j)')
      + '<span class="iw-n" role="status"></span><b class="iw-id"></b><span class="iw-drafts" data-iw-drafts></span><span class="iw-sp"></span>'
      + '<button type="button" class="iw-b" data-iw="big" title="이 이슈를 온전한 화면으로 연다">크게 보기</button>' + btn('close', 'close', '닫기 (Esc)')
      + '</div><div class="iw-ask" role="group" aria-labelledby="iw-ask-t" hidden><b class="iw-at" id="iw-ask-t">쓰던 글이 있다</b>'
      + '<span class="iw-ab" role="alert"></span><span class="iw-sp"></span>'
      + '<button type="button" class="iw-b line" data-iw="keep">돌아가기</button><button type="button" class="iw-b" data-iw="drop"></button></div>'
      + '<div class="iw-body"><iframe class="iw-frame" title="이슈"></iframe><div class="iw-wait" hidden></div></div>';
    D.body.appendChild(pane);
    frame = pane.querySelector('.iw-frame');
    waitEl = pane.querySelector('.iw-wait');
    askEl = pane.querySelector('.iw-ask');
    frame.addEventListener('load', landed);
    pane.addEventListener('click', onPane);
    pane.addEventListener('animationend', function(){ pane.classList.remove('iw-in'); });
  }
  function onPane(e){
    var b = e.target && e.target.closest ? e.target.closest('[data-iw]') : null, k = b && b.getAttribute('data-iw');
    if (!k) return;
    if (k === 'prev') step(-1);
    else if (k === 'next') step(1);
    else if (k === 'close') close('x');
    else if (k === 'big') big();
    else if (k === 'retry') nav();
    else if (k === 'keep') keep();
    else if (k === 'drop') { var f = S.then; unask(); if (f) f(); }
    else if (k === 'draft' && S.drafts.length) open(S.drafts[0].split(':')[0], 'talk');
  }
  function head(){
    var i = idx(S.iid), lab = pane.querySelector('.iw-n');
    [['prev', -1], ['next', 1]].forEach(function(x){
      var b = pane.querySelector('[data-iw=' + x[0] + ']');
      if (P.stepOf(S.order, S.iid, x[1], S.last).iid) b.removeAttribute('aria-disabled'); else b.setAttribute('aria-disabled', 'true');
    });
    lab.textContent = P.label(S.order, S.iid);
    lab.title = i < 0 ? '지금 필터를 건 목록에 없는 이슈 — 넘기면 마지막에 본 목록 이슈부터 잇는다'
      : '지금 필터를 건 목록에서 ' + (i + 1) + '번째, 모두 ' + S.order.length + '건 — 접힌 묶음은 세지 않는다';
    pane.querySelector('.iw-id').textContent = '#' + S.iid;
    if (S.win) return;                                 /* 따로 창 — 문서 제목은 이슈 화면 제 것 */
    frame.title = '이슈 #' + S.iid;
    D.title = '#' + S.iid + ' · 이슈';
  }
  /* 받는 중·실패 — 행이 든 값 표(`.rp-info .wf-vt`)를 먼저 보인다. why 가 있으면 실패(설계 판단 33) */
  function wait(why){
    var r = rowFor(S.iid), t = r && r.querySelector('[data-lp-t]'), vt = r && r.querySelector('.rp-info .wf-vt'), h = D.createElement('h2');
    var tt = t ? t.textContent.replace(/\s+/g, ' ').trim() : '';
    waitEl.textContent = '';
    h.className = 'iw-wt';
    h.textContent = tt && tt.charAt(0) === '#' ? tt : '#' + S.iid + (tt ? ' ' + tt : '');
    waitEl.appendChild(h);
    if (vt) waitEl.appendChild(vt.cloneNode(true));
    var p = D.createElement('p');
    p.className = 'iw-s' + (why ? ' bad' : '');
    p.setAttribute('role', why ? 'alert' : 'status');
    p.innerHTML = ic(why ? 'cloud_off' : 'progress_activity', why ? '' : 'iw-spin') + '<span></span>';
    p.lastChild.textContent = why || '이슈를 받는 중';
    waitEl.appendChild(p);
    if (why) {
      var ac = D.createElement('div');
      ac.className = 'iw-ac';
      ac.innerHTML = '<button type="button" class="iw-b line" data-iw="retry">다시 받기</button>'
        + (P.stepOf(S.order, S.iid, 1, S.last).iid ? '<span class="iw-hint"><kbd>j</kbd> 로 다음 이슈</span>' : '');
      waitEl.appendChild(ac);
    }
    waitEl.hidden = false;
    if (why) { var rb = waitEl.querySelector('[data-iw=retry]'); if (rb) rb.focus({preventScroll: true}); }
  }
  function fail(st){
    clearTimeout(S.timer);
    var n = '#' + S.iid;
    wait(st === 404 ? n + ' 이슈가 없다 — 지워졌거나 번호가 바뀌었다'
      : n + ' 를 받지 못했다 — ' + (st ? '관제소가 오류로 답했다(' + st + ').' : '관제소가 10초 넘게 답하지 않았다.') + ' 목록과 조수 창은 그대로 쓸 수 있다.');
  }
  function go(to){
    try { frame.contentWindow.location.replace(to); } catch (e) { frame.src = to; }
  }
  /* 지금 이슈·면을 iframe 에 싣는다. 해시 앞까지 같은 주소면 다시 받는다 — replace 는 해시만 옮기고 `load` 를 안 내 10초 뒤 실패가 된다
     (닫을 때 비우기가 막혀 옛 문서가 남았거나 「다시 받기」) */
  function nav(at){
    var to = P.paneUrl(base(), S.iid, S.face) + (at || ''), cur = '';
    clearTimeout(S.timer);
    unask();
    unfetch();
    head();
    follow(S.iid);
    wait('');
    try { cur = frame.contentWindow.location.href; } catch (e) { cur = ''; }
    if (cur && cur.split('#')[0] === new URL(to, location.href).href.split('#')[0]) {
      try { frame.contentWindow.location.replace(to); frame.contentWindow.location.reload(); } catch (e) { go(to); }
    } else go(to);
    S.timer = setTimeout(function(){ fail(0); }, FAIL_MS);
  }
  function status(w){
    try { var n = w.performance.getEntriesByType('navigation')[0]; return (n && n.responseStatus) || 0; } catch (e) { return 0; }
  }
  /* iframe 이 섰다 — 실제 주소로 이슈·면을 고친다(이슈 화면 머리의 정보·대화 누름, 판 안 #번호 링크) */
  function landed(){
    var w = frame.contentWindow, href = '';
    try { w.addEventListener('popstate', rewind); } catch (e) { /* 비운 판 */ }
    if (!S.open) { rewind(); return; }
    try { href = w.location.href; } catch (e) { href = ''; }
    if (!href || href === 'about:blank') return;
    veil(w);
    clearTimeout(S.timer);
    var st = status(w), f = P.faceOf(href), out = P.outside(href);
    if (!answered(w)) {
      if (st >= 400) { fail(st); return; }
      if (out) { away(out); return; }
    }
    if (f && (f.iid !== S.iid || f.face !== S.face)) { S.iid = f.iid; S.face = f.face; addr(); }
    retrace(w, P.docOf(href));
    if (idx(S.iid) >= 0) {
      S.last = S.iid;
      if (!(S.trail || []).some(function(x){ return P.docOf(x.u) === 'around'; })) S.row = S.iid;
    }
    unask();                                           /* 판 문서가 바뀌었다(판 안 제출 착지 등) — 묻던 글은 이미 없다 */
    waitEl.hidden = true;
    head();
    follow(S.iid);
    drafts();
    fetchSoon();
  }

  /* 그림(이슈 둘레, 이슈 #20806)은 문서를 새로 싣지 않고 가운데 이슈를 옮긴다 — 그때마다 fn */
  function listen(w, fn){
    try { if (P.faceOf(w.location.href).face === 'around') { fn(); w.navigation.addEventListener('currententrychange', fn); } } catch (e) { /* 못 들으면 처음 이슈의 이름이 남는다 */ }
  }
  /* 판 안에서 지나온 칸. 이슈와 그림 사이, 그림의 가운데 사이는 칸을 쌓는데(web/panel.js·web/around.js), 목록 문서를 새로 고치면 iframe 이 새것이라 그 칸들이
     눌러도 아무 일 없는 자리가 된다. 그래서 칸을 적어 두었다가 새로 선 판에 다시 쌓는다. 되살린 칸은 한 문서의 것이라, 다른 문서의 자리(그림에서 이슈로)에
     서면 그 주소를 새로 받는다 */
  function retrace(w, doc){
    var t = S.replay, N = w.navigation, k;
    S.replay = null;
    if (!N || !N.currentEntry) return;
    try {
      if (S.floor < 0) S.floor = N.currentEntry.index;
      if (t && doc === P.docOf(t[t.length - 1].u)) {
        t[t.length - 1].u = w.location.href;
        w.history.replaceState(t[0].s, '', t[0].u);
        for (k = 1; k < t.length; k++) w.history.pushState(t[k].s, '', t[k].u);
        S.trail = t;
      }
      tread(w);
      N.addEventListener('currententrychange', function(){
        var now = P.docOf(w.location.href);
        if (!S.open) return;
        if (now && doc && now !== doc) { renew(w); return; }
        tread(w);
        centred(w.location);
      });
    } catch (e) { /* 칸을 못 읽으면 되살리지 않는다 */ }
  }
  function tread(w){
    var i = w.navigation.currentEntry.index - S.floor;
    if (i < 0) { S.floor += i; i = 0; }                /* 그림이 `load` 전에 칸을 쌓아 첫 칸을 높게 잡았다 — 여기가 첫 칸이다 */
    S.trail = P.trailPut(S.trail, i, {u: w.location.href, s: w.history.state});
    try { W.sessionStorage.setItem(AT_KEY, JSON.stringify({row: S.row, at: S.trail})); } catch (e) { /* 새로 고치면 앞 칸만 잃는다 */ }
  }
  /* 지금 칸의 주소를 새로 받는다. 앞 문서는 이 이동을 모르게 한다 — 그림이 제 칸으로 알고 주소를 고쳐 적는다 */
  function renew(w){
    ['popstate', 'hashchange'].forEach(function(n){ w.addEventListener(n, function(e){ e.stopImmediatePropagation(); }, true); });
    clearTimeout(S.timer);
    wait('');
    S.timer = setTimeout(function(){ fail(0); }, FAIL_MS);
    w.location.reload();
  }
  function trailRead(h){
    var t = null, f;
    try { t = JSON.parse(W.sessionStorage.getItem(AT_KEY) || 'null'); } catch (e) { t = null; }
    f = t && Array.isArray(t.at) && t.at.length ? P.faceOf(t.at[t.at.length - 1].u) : null;
    return f && f.iid === h.iid && f.face === h.face ? t : null;
  }
  /* 머리의 번호와 목록의 고른 행이 가운데를 따라간다 */
  function centred(at){
    var f = P.faceOf(at.href);
    if (!f || f.face !== 'around') return;
    if (f.iid === S.iid) return;
    S.iid = f.iid;
    if (idx(S.iid) >= 0) S.last = S.iid;
    if (S.win) remember(); else addr();
    head();
    if (S.win) tellOpener(S.iid); else follow(S.iid);
  }

  /* 판 안 제출이 이동 없이 제 본문으로 답했다(띄우기 확인 화면, 409 거절 글) — 서버가 그 문서 몸에 `iw-post` 를 단다(`ui.page`). 그 주소는 POST 전용이라
     GET 으로 다시 열면 404 이고, 오류 덮개는 본문에 든 까닭과 단추를 가린다 — 그래서 덮개도 바깥으로 넘기기도 하지 않고 본문을 보인다 */
  function answered(w){ try { return w.document.body.classList.contains('iw-post'); } catch (e) { return false; } }

  /* 판에 이슈 화면 밖 문서가 섰다 — 판을 닫고(기록은 그대로, 창 칸은 표지를 떼 둔다 — bfcache 로 돌아와도 판 안 다른 화면이 안 남는다)
     맨 위 창을 그 화면으로 옮긴다. 쓰던 글은 묻지 않는다 — 판 문서는 이미 바뀌었다 */
  function away(out){
    shut('pop');
    try { if (history.state && history.state.iw) history.replaceState(null, '', here()); } catch (e) { /* 주소만 남는다 */ }
    W.top.location.assign(out);
  }

  /* ── 쓰던 글(작업 5) ──
     판 iframe 문서의 글 칸이 처음 값과 달라졌나 — web/popout.js `typing` 과 같은 꼴을 옮겼다(그쪽은 제 창 문서만 본다). 대화 글 칸
     (`#sessionchat textarea`)은 뺀다 — 그 초안은 `localStorage` `talk:draft:<이슈>` 에 남아 넘겼다 돌아와도 산다 */
  function dirtyEl(){
    var own = S.win || !!S.bar;                        /* 따로 창·폰 이슈 화면은 제 문서를 본다 */
    if (!own && (!S.open || !frame)) return null;
    try {
      var w = own ? W : frame.contentWindow, F = w.wdFresh && w.wdFresh.pure;
      if (!F || !F.dirty) return null;
      var els = w.document.querySelectorAll('input, textarea, select');
      for (var i = 0; i < els.length; i++) {
        var el = els[i];
        if (el.closest && (el.closest('[data-fresh-ignore]') || el.matches('#sessionchat textarea'))) continue;
        if (el.hasAttribute && el.hasAttribute('data-wd-filter')) continue;      /* 필터 칸에 친 글은 쓰던 글이 아니다(이슈 #20485) */
        if (F.dirty(el) && !(w.wdKeep && w.wdKeep.held && w.wdKeep.held(el))) return el;      /* 이 기기에 남겨 둔 칸은 떠나도 된다 */
      }
    } catch (e) { /* 다른 출처·비운 판 — 쓰던 글 없음 */ }
    return null;
  }
  function dirty(){ return !!dirtyEl(); }
  /* 넘기기·닫기·다른 이슈 열기·바깥 이동 앞 — 쓰던 글이 있으면 머리 밑 줄로 묻고, 없으면 곧바로 간다. 새로 고침·탭 닫기는 묻지 않는다
     (지금도 「한 화면씩」 이슈 화면에는 떠날 때 묻는 처리기가 없다 — 판 1 도 달지 않는다) */
  function before(kind, then){
    if (!dirty()) { unask(); then(); return; }
    ask(kind, then);
  }
  var ASK = {step: ['넘기면', '넘기기'], close: ['닫으면', '닫기'], big: ['크게 보면', '크게 보기'], leave: ['다른 화면으로 가면', '가기']};
  function ask(kind, then){
    var t = ASK[kind] || ASK.step;
    S.then = then;
    askEl.querySelector('.iw-ab').textContent = t[0] + ' #' + S.iid + ' 에 쓰던 글이 사라진다.';
    askEl.querySelector('[data-iw=drop]').textContent = '글을 버리고 ' + t[1];
    askEl.hidden = false;
    tall();
    askEl.querySelector('[data-iw=keep]').focus({preventScroll: true});
  }
  function unask(){ S.then = null; if (askEl) askEl.hidden = true; tall(); }
  /* 「돌아가기」 — 묻기를 걷고 쓰던 칸으로 초점을 돌린다 */
  function keep(){
    var el = dirtyEl();
    unask();
    try { if (el) el.focus(); else if (frame) frame.focus(); } catch (e) { /* 초점만 못 옮긴다 */ }
    fetchSoon();                                       /* 넘기기 앞에서 끊었던 미리 받기를 다시 */
  }
  /* 대화 초안 칩 — 차례 이슈 가운데 지금 이슈 밖의 `talk:draft:<n>` 를 쓴 때 순으로 `draftAdd` 에 넣는다. 5건을 넘기면 묻지 않고 칩에서만
     뺀다(초안은 저장소에 남는다). 누르면 가장 오래된 건의 대화 면으로 간다 */
  function drafts(){
    var have = [], l = [];
    S.order.forEach(function(o){
      if (o.iid === S.iid) return;
      var at = null;
      try { at = P.draftAt(W.localStorage.getItem(DRAFT_PFX + o.iid)); } catch (e) { at = null; }
      if (at != null) have.push({k: o.iid + ':talk', at: at});
    });
    have.sort(function(a, b){ return a.at - b.at; });
    have.forEach(function(x){ var r = P.draftAdd(l, x.k); l = r.ask ? r.list.filter(function(k){ return k !== r.ask; }) : r.list; });
    S.drafts = l;
    var box = pane.querySelector('[data-iw-drafts]'), t = P.chip(l);
    box.textContent = '';
    if (!t) return;
    var b = D.createElement('button');
    b.type = 'button';
    b.className = 'iw-b iw-draft';
    b.setAttribute('data-iw', 'draft');
    b.title = '대화 글 칸에 쓰다 둔 글이 있는 이슈 — 누르면 가장 오래된 것부터 연다';
    b.textContent = t;
    box.appendChild(b);
  }

  /* ── 미리 받기(작업 5) — 정보 면에서만, 다음 한 건, 판이 선 뒤 150ms 동안 넘기기가 없을 때. 본문은 버린다 — 서버 미리 짓기 저장소가
     같은 열쇠(꼴 `iwin`)로 지어 두고 다음 iframe 탐색이 그것을 받으며 그때 열람을 적는다. `Sec-Fetch-Dest: empty` 라 이 받기는 열람을 안
     적지만 그 머리는 안전한 주소에서만 붙는다 — 아니면 머리 없는 요청을 사람으로 세어(next_action.human_get) 열람을 적으므로 받지 않는다.
     대화 면은 요청마다 바로 그려(console.py `_talk_page`) 받아도 남는 것이 없다. 여럿을 받으면 저장소 상한(24건·16MB)에 `/issues` 가 밀린다 ── */
  function fetchSoon(){
    unfetch();
    if (S.bar || !W.isSecureContext || S.face !== 'info' || typeof W.fetch !== 'function') return;   /* 폰은 미리 받지 않는다 */
    S.pfT = setTimeout(prefetch, GAP_MS);
  }
  function prefetch(){
    if (!S.open || S.face !== 'info') return;
    var iid = P.nextToFetch(S.order, S.iid, S.dir, S.got, Date.now(), S.last);
    if (!iid) return;
    var ac = typeof AbortController === 'function' ? new AbortController() : null;
    S.ac = ac;
    W.fetch(P.paneUrl(base(), iid, 'info'), {credentials: 'same-origin', signal: ac ? ac.signal : undefined})
      .then(function(r){ return r.text().then(function(){ if (r.ok) S.got[iid] = Date.now(); }); })
      .catch(function(){ /* 끊었거나 못 받았다 — 다음 판이 다시 본다 */ })
      .then(function(){ if (S.ac === ac) S.ac = null; });
  }
  function unfetch(){
    clearTimeout(S.pfT);
    if (S.ac) { try { S.ac.abort(); } catch (e) { /* 이미 끝났다 */ } S.ac = null; }
  }

  /* ── 폭 — 조수 창이 열려 있으면 `reserve` 로 먼저 줄이고 다음 rAF 에 잰다. 닫혀 있으면 `fit`·`reserve` 를 부르지 않는다(secwin `fit` 은
     본문이 모자라면 w=0 이어도 320 을 내고, `layout` 은 닫힌 창이면 일찍 돌아간다). solo 칸은 레일 0·조수 창 0 으로 재고, 레일 접기와 조수 창
     줄이기는 셸의 `reserve` 가 한다 — 그 결과는 칸의 `resize` 로 온다 ── */
  function secOpen(){ var sw = sec(); return !!(sw && sw.isOpen && sw.isOpen() && sw.width && sw.width() > 0); }
  function railW(){
    var v = '';
    try { v = W.getComputedStyle(D.body).getPropertyValue('--rail'); } catch (e) { v = ''; }
    return parseFloat(v) || 0;
  }
  function fit(){
    if (!S.open) return;
    cancelAnimationFrame(S.fitT);
    if (ahead() && secOpen()) { sec().reserve(P.RESERVE); S.fitT = requestAnimationFrame(place); } else place();
  }
  function place(){
    if (!S.open) return;
    var r = root(), up = shell(), secw = !up && secOpen() ? sec().width() : 0;
    if (S.myFold) { r.classList.remove('navfold'); S.myFold = false; }      /* 접기 전 레일로 다시 잰다 — 넉넉해졌으면 뗀 채 둔다 */
    var f = P.paneFit(r.clientWidth || W.innerWidth || 0, up ? 0 : railW(), secw);
    if (f.fold && !r.classList.contains('navfold')) { r.classList.add('navfold'); S.myFold = true; }   /* 남이 단 접기는 제 것으로 치지 않는다 */
    r.style.setProperty('--iw-w', f.w + 'px');
    r.style.setProperty('--iw-r', secw + 'px');
    r.classList.toggle('iw-cover', f.cover);
    if (ahead()) tellShell(f.cover ? 0 : f.w, f.cover);
  }
  function unplace(){
    var r = root();
    r.classList.remove('iw-open', 'iw-cover');
    r.style.removeProperty('--iw-w');
    r.style.removeProperty('--iw-r');
    if (S.myFold) { r.classList.remove('navfold'); S.myFold = false; }
    release();
  }
  /* 셸이 그리는 빠른 액션(＋)이 이슈 창을 비키게 창 폭을 셸 뿌리 `--iw-w` 에 적는다(`desk.css`) — 0 이면 걷는다. 창이 목록을 다 덮으면 비킬 자리가
     없어 대화의 보내기를 가린다 — `--iw-cover` 를 적어 그동안 감춘다(이슈 #20485 4-4) */
  function tellShell(w, cover){
    var up = shell(), st = up && up.document && up.document.documentElement.style;
    if (!st) return;
    if (w) st.setProperty('--iw-w', w + 'px'); else st.removeProperty('--iw-w');
    if (cover) st.setProperty('--iw-cover', '1'); else st.removeProperty('--iw-cover');
  }
  /* 조수 창에 잡아 둔 자리와 셸에 적은 폭을 거둔다 */
  function giveRoom(){ var sw = sec(); if (sw && sw.reserve) sw.reserve(0); tellShell(0); }
  function release(){ if (ahead()) giveRoom(); }             /* 가려진 칸은 앞 화면이 잡은 자리를 건드리지 않는다 */
  /* solo 의 칸이 가려지거나 돌아왔다(셸이 쏘는 `visibilitychange` — web/desk.js `turn`, 떠나는 칸이 먼저다). 가려지면 자리를 놓고 돌아오면 다시
     잡는다. 브라우저는 판 문서에 칸의 가려짐을 모르므로 이어 알린다 — 안 그러면 안 보이는 대화 면이 「보고 있다」를 계속 보낸다 */
  function onVis(e){
    if (!shell() || !S.open) return;
    if (ahead()) fit(); else giveRoom();
    if (!e || !e.isTrusted) try { var w = frame.contentWindow; w.document.dispatchEvent(new w.Event('visibilitychange', {bubbles: true})); } catch (x) { /* 비운 판 */ }
  }
  /* 판 문서의 `hidden`·`visibilityState` 를 이 칸의 것에 맞춘다(web/desk.js `hook` 과 같은 꼴) */
  function veil(w){
    if (!shell()) return;
    try {
      var d = w.document, own = Object.getOwnPropertyDescriptor(w.Document.prototype, 'hidden').get, dark = function(){ return D.hidden || own.call(d); };
      Object.defineProperty(d, 'hidden', {configurable: true, get: dark});
      Object.defineProperty(d, 'visibilityState', {configurable: true, get: function(){ return dark() ? 'hidden' : 'visible'; }});
      if (D.hidden) d.dispatchEvent(new w.Event('visibilitychange', {bubbles: true}));
    } catch (e) { /* 비운 판 */ }
  }
  /* 창이 선 동안 사람이 목록을 굴렸다(휠·터치·스크롤 막대) — 그때는 열기 전 자리가 아니라 지금 보던 자리를 지킨다 */
  function onRoll(e){
    if (!S.open || (pane && pane.contains(e.target))) return;
    if (e.type !== 'pointerdown' || e.target === root()) S.rolled = true;
  }
  /* 지금 화면 맨 위에 보이는 행과 그 자리 — 목록 폭이 돌아와 행 높이가 바뀌어도 이 행을 같은 자리에 둔다 */
  function topRow(){
    var l = list(), rs = l ? l.querySelectorAll('[data-key]') : [], b;
    for (var i = 0; i < rs.length; i++) { b = rs[i].getBoundingClientRect(); if (b.height && b.top >= 0) return {row: rs[i], top: b.top}; }
    return null;
  }
  /* 닫은 뒤 목록 자리 — 사람이 굴렸으면 `at` 행을 보던 높이에, 아니면 열기 전 자리로 */
  function seat(at){
    if (at) W.scrollBy(0, at.row.getBoundingClientRect().top - at.top);
    else if (!S.rolled) W.scrollTo(0, S.y0);
  }
  /* 마우스로 닫으면 브라우저가 초점 테두리를 안 그린다(`:focus-visible`) — 보던 행에 표지를 달아 초점이 있는 동안 테두리를 보인다 */
  function unwas(){ Array.prototype.forEach.call(D.querySelectorAll('.iw-was'), function(x){ x.classList.remove('iw-was'); }); }
  /* 열기 움직임 — `esqFeel.K.leave`, 움직임 줄이기면 0. 넘기기·닫기는 움직이지 않는다 */
  function slide(){
    var F = W.esqFeel, ms = F && F.K && !(F.still && F.still()) ? F.K.leave : 0;
    pane.style.setProperty('--iw-dur', ms + 'ms');
    pane.classList.remove('iw-in');
    if (ms) { void pane.offsetWidth; pane.classList.add('iw-in'); }
  }

  /* ── 주소 ── */
  function addr(){ try { history.replaceState(history.state, '', here() + P.hashOf(S.iid, S.face)); } catch (e) { /* 주소만 못 바꾼다 */ }
                   D.title = '#' + S.iid + ' · 이슈'; }
  /* 스크롤 되살리기 방식을 열기 전 값으로 돌린다 — 한 박자 뒤에. 기록 칸을 옮기면 브라우저가 popstate 를 보낸 뒤 그 칸의 스크롤을
     되살리는데(HTML 「restore persisted state」), popstate 안에서 돌리면 열기 전 칸의 옛 스크롤 값이 되살아나 보던 자리가 밀린다
     (web/noteover.js `giveScroll` 이 traverse 가 끝난 뒤 돌리는 것과 같은 까닭) */
  function giveScroll(){
    var sr = S.sr || 'auto';
    setTimeout(function(){ if (!S.open) try { history.scrollRestoration = sr; } catch (e) { /* 그대로 */ } }, 0);
  }
  /* 열 때 기록 한 칸 — 뒤로 가기로 닫히다 쓰던 글에 걸려도 이 칸을 되살린다 */
  function pushIw(){ history.pushState({iw: 1, y: S.y0}, '', here() + P.hashOf(S.iid, S.face)); }

  /* 연다. order 를 주면(새로 고침 복원) 그 차례를 쓰고, push 면 기록 한 칸을 쌓는다 */
  function start(iid, face, order, push, at){
    build();
    if (order) S.order = order; else snap();
    S.open = true; S.iid = iid; S.face = face; S.dir = 1;
    S.trail = []; S.floor = -1;
    /* 사람이 새로 연 창이다 — 「크게 보기」나 메뉴로 떠난 앞 창의 적기가 남아 있으면, 창이 서기 전의 새로 고침이 그 수만큼 물러선다 */
    if (push) try { W.sessionStorage.removeItem(AT_KEY); } catch (e) { /* 막힌 저장소 */ }
    S.last = S.row = idx(iid) >= 0 ? iid : '';
    S.title = D.title;
    S.opener = D.activeElement;
    S.secw = root().style.getPropertyValue('--secw');
    /* 열기 전 목록 자리 — 창이 서면 목록이 좁아져 행이 길어지고 고른 행을 보이려고 굴리므로 닫을 때 이 자리로 돌린다(`seat`). 새로 고침으로
       되살린 판은 기록 칸에 적어 둔 자리를 잇는다 */
    S.y0 = !push && history.state && history.state.iw && typeof history.state.y === 'number' ? history.state.y : W.scrollY;
    S.rolled = false;
    unwas();
    root().classList.add('iw-open');
    pane.hidden = false;
    slide();
    fit();
    try {
      /* 뒤로 가기로 닫을 때 목록 스크롤을 열 때 자리로 되돌리지 않는다 — 걷은 뒤 되돌린다(web/noteover.js keepScroll 과 같은 꼴) */
      S.sr = push ? history.scrollRestoration : 'auto';
      history.scrollRestoration = 'manual';
      if (push) pushIw(); else addr();
    } catch (e) { /* 기록을 못 쓰면 판만 연다 */ }
    nav(at);
  }
  function open(iid, face){
    iid = String(iid || '');
    face = P.carry(face);
    if (S.win && /^\d+$/.test(iid)) {               /* 따로 창 — 목록이 다른 이슈를 이 창에 열거나 쓰던 글 칩을 눌렀다 */
      if (iid !== S.iid || face !== S.face) before('open', function(){ hop(iid, face); });
      return true;
    }
    if (!/^\d+$/.test(iid) || !live()) return false;
    if (!S.open && S.backing) { S.next = {iid: iid, face: face}; return true; }   /* 앞 판을 닫는 뒤로 가기가 아직 돈다 — 지금 열면 그 popstate 가 새 판을 닫는다. 끝나면 연다(`settled`) */
    if (!S.open) { start(iid, face, null, true); return true; }
    if (iid === S.iid && face === S.face) return true;
    before('open', function(){
      if (idx(iid) < 0) snap();                    /* 연 뒤 거르기를 바꿨다 — 지금 목록으로 다시 찍는다 */
      S.iid = iid; S.face = face;
      if (idx(iid) >= 0) S.last = S.row = iid;
      addr();
      nav();
    });
    return true;
  }
  function step(dir){
    if (!S.open) return false;
    dir = dir < 0 ? -1 : 1;
    var s = P.stepOf(S.order, S.iid, dir, S.last);
    if (!s.iid) { if (s.edge) note(dir > 0 ? '목록의 마지막 이슈다' : '목록의 첫 이슈다'); return false; }
    unfetch();
    if (S.win) { before('step', function(){ S.dir = dir; hop(s.iid, P.carry(S.face)); }); return true; }
    before('step', function(){
      S.dir = dir; S.iid = s.iid; S.last = S.row = s.iid; S.face = P.carry(S.face);
      addr();
      nav();
    });
    return true;
  }
  function big(){
    before('big', function(){ W.top.location.assign(plainUrl(S.iid, S.face) + (S.face === 'around' ? frame.contentWindow.location.hash : '')); });
  }
  /* 표지 없는 보통 이슈 화면 주소 — 정보 면은 `#info` 를 단다 */
  function plainUrl(iid, face){ return P.paneUrl(base(), iid, face).replace('?wdiw=1', ''); }
  /* 닫는다 — how: x·esc·key(←)·pop(뒤로 가기)·phone. 판만 걷고 목록은 손대지 않았으니 스크롤·거르기·펼침은 그대로다 */
  function close(how){
    if (!S.open) return false;
    S.back = false;
    if (P.askFirst(how, askEl && !askEl.hidden)) { keep(); return true; }   /* 묻는 줄이 떠 있다 — Esc·← 는 줄만 걷고(돌아가기) 창은 그대로 */
    if (S.win) { before('close', function(){ tellOpener(''); W.close(); }); return true; }   /* 따로 창 — 창째 닫는다 */
    if (how === 'pop' && dirty()) {                  /* 뒤로 가기로 닫히다 걸렸다 — 칸을 되살린 뒤 묻는다. 버리면 × 와 같은 길로 닫는다 */
      try { pushIw(); } catch (e) { /* 기록을 못 쓰면 그래도 묻는다 */ }
      ask('close', function(){ shut('x'); });
      return true;
    }
    before('close', function(){ shut(how); });
    return true;
  }
  /* 판 안 문서가 바깥 화면(이슈 경로 밖)으로 간다 — web/panel.js 가 부른다. 쓰던 글이 있으면 묻고 맨 위 창을 옮긴다 */
  function leave(url){
    if (!S.open) return;
    before('leave', function(){ W.top.location.assign(url); });
  }
  function shut(how){
    var a = D.activeElement, had = !!(a && pane.contains(a)), seen = S.row || S.last, row = rowFor(seen);
    clearTimeout(S.timer);
    cancelAnimationFrame(S.fitT);
    unask();
    unfetch();
    var at = S.rolled ? topRow() : null;
    S.got = {};
    S.open = false;
    try { W.sessionStorage.removeItem(AT_KEY); } catch (e) { /* 막힌 저장소 */ }
    pane.hidden = true;
    pane.classList.remove('iw-in');
    waitEl.hidden = true;
    unplace();
    mark('');
    seat(at);
    D.title = S.title;
    if (how !== 'pop') {
      var st = history.state;
      if (st && st.iw) {                                             /* 스크롤 모드와 판 비우기는 돌아온 popstate 가 한다 */
        S.backN = 0;
        backOut();
      } else {
        try { history.replaceState(st, '', here()); } catch (e) { /* 주소만 남는다 */ }
        giveScroll();
        blank();
      }
    } else { giveScroll(); blank(); }
    var kb = W._kb0, rs = kb ? kb.rows() : [], i = -1, key = row && row.getAttribute('data-key');
    if (key && W._focusKeep) W._focusKeep.saveFor(here(), key);
    for (var k = 0; k < rs.length; k++) if (rs[k].row === row) i = k;
    if (i >= 0) { kb.focusRow(rs, i); unwas(); row.classList.add('iw-was'); }
    else if (had && kb) kb.giveBack(pane, S.opener, null);
    S.iid = ''; S.face = 'info'; S.order = []; S.last = ''; S.opener = null;
  }
  /* 판을 연 칸까지 뒤로 간다. 판 안 POST·스크립트 이동·조각 이동이 판 iframe 에 기록 칸을 쌓았으면 한 번 뒤로 가기는 그 칸만 걷고
     이 문서의 popstate 가 안 온다 — 판 문서가 서거나(load) 판 안 popstate 가 오면 아직 창 칸이니 또 뒤로 간다(`rewind`). 칸 수를 미리
     세지 않는다 — 판 안에서 뒤로 갔다 오면 앞 칸이 남아 셈이 넘친다. `FAIL_MS` 안에 아무것도 안 오면(기록이 없다) 멈추고 그래도 비운다.
     기다림을 짧게 두지 않는다 — 판 안 칸을 걷을 때마다 판의 앞 문서를 서버에서 다시 받고(판 안 POST 뒤면 다시 그려 1초를 넘긴다), 받는
     동안은 판 문서가 그대로라 내려감(pagehide)도 안 온다. 그 사이에 비우면 그 탐색이 걷혀 판은 닫혔는데 주소가 `#iw=` 에 남는다(새로
     고침이 판을 다시 연다). 보통은 popstate 가 곧 와서(`onPop`) 기다림 없이 비운다 */
  function backOut(){
    clearTimeout(S.blankT);
    S.backing = true;
    S.backN++;
    history.back();
    S.blankT = setTimeout(settled, FAIL_MS);
  }
  /* 닫는 뒤로 가기가 끝났다 — 판을 비우고, 그새 누른 이슈가 있으면 연다(그때 스크롤 방식은 앞 판이 열기 전 값을 잇는다). 열었으면 참 */
  function settled(){
    var n = S.next, sr = S.sr;
    S.backing = false; S.next = null;
    giveScroll();
    blank();
    if (!n || S.open) return false;
    start(n.iid, n.face, null, true);
    S.sr = sr;
    return true;
  }
  function rewind(){
    /* 끝없이 물러서지 않는 막이. 그림은 가운데를 옮길 때마다 칸을 쌓으니 이 창이 쌓은 칸만큼 늘린다 */
    if (!S.open && S.backing && S.backN < 50 + (S.trail || []).length && history.state && history.state.iw) backOut();
  }
  /* 닫힌 판의 iframe 을 비운다 — 닫힌 판은 열람을 적지 않는다(web/secwin.js 머리 4번). 기록 칸 옮기기(history.back) 가 도는 동안 iframe 을
     옮기면 브라우저가 그 탐색을 걷어 옛 문서가 남는다 — 그래서 뒤로 가기로 닫을 때는 popstate 가 온 뒤에 비운다 */
  function blank(){
    clearTimeout(S.blankT);
    if (!S.open && frame) go('about:blank');
  }
  /* 새로 고침·앞으로 가기로 창 칸에 섰다 — 같은 이슈·면으로 다시 연다. 적어 둔 차례가 다른 목록 것이면 지금 목록으로 다시 찍는다 */
  function restore(boot){
    var h = P.readHash(location.hash), s = null, was, t, st, n;
    if (!h || S.open || !live()) return;
    st = history.state;
    try { s = JSON.parse(W.sessionStorage.getItem(ORDER_KEY) || 'null'); } catch (e) { s = null; }
    was = trailRead(h);
    t = was && was.at;
    S.replay = boot === true && t && t.length > 1 && st && st.iw ? t : null;
    n = S.replay && !shell() ? t.length - 1 : 0;                      /* 셸의 칸이면 헛도는 칸은 셸이 이미 건너뛰었다(web/desk.js soloBoot) */
    function again(){
      if (!S.open) start(h.iid, h.face, s && s.list === here() && s.order ? s.order : null, false, t && h.face === 'around' ? new URL(t[t.length - 1].u).hash : '');
      if (was && idx(was.row) >= 0) S.row = was.row;
    }
    if (n) { history.go(-n); setTimeout(again, GO_MS); } else again();
  }

  /* ── 따로 창 — 목록 쪽(작업 7). 차례를 기기 저장소에 적고 이름 붙은 창 하나를 잡는다. `wdPopout.open` 은 쓰지 않는다 — 같은 화면 판정이
     해시를 안 봐 다른 이슈를 같은 화면으로 본다. 먼저 빈 주소로 잡는 것은(web/popout.js `open` 과 같은 꼴 — 이미 있는 창은 옮기지 않는다) 그 창이
     이미 이슈를 들고 있으면 제 `open` 에 맡겨 쓰던 글을 묻게 하려고다(`location.replace` 라 그 창 기록도 안 쌓인다). 막히면(null) 거짓 — 누른
     링크의 기본 동작(화면째)에 맡긴다 */
  function winFeatures(){
    var pop = W.wdPopout;
    return pop && typeof pop.features === 'function' ? pop.features() : 'popup,width=960,height=860';
  }
  function openWin(iid, face){
    var w = null, api = null;
    S.order = rowsOrder();
    try { W.localStorage.setItem(WIN_KEY, JSON.stringify({list: here(), order: S.order, at: Date.now()})); } catch (e) { /* 막힌 저장소 — 창은 「목록 밖」으로 선다 */ }
    try { w = W.open('', WIN_NAME, winFeatures()); } catch (e) { w = null; }
    if (!w) return false;
    try { if (String(w.location.href) !== 'about:blank' && w.wdIssueWin && w.wdIssueWin.inWindow()) api = w.wdIssueWin; } catch (e) { api = null; }
    if (api) api.open(iid, face);                    /* 행 표시는 그 창이 옮겨 갈 때(`hop`) 옮긴다 — 쓰던 글에 걸려 「돌아가기」면 그대로 */
    else {
      try { w.location.replace(new URL(P.paneUrl(base(), iid, face), location.href).href); } catch (e) { /* 다른 출처로 간 창 — 앞으로만 */ }
      follow(iid);
    }
    try { w.focus(); } catch (e) { /* 앞으로 못 가져온다 */ }
    return true;
  }

  /* 가로채기 — 받는 것은 둘뿐이다. 수정 키·가운데 단추·target 있는 링크는 지나 보낸다. preventDefault 만 한다 */
  function onClick(e){
    if (e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    if (W.wdMark && W.wdMark.on()) return;                         /* 화면 마크로 고르는 Enter — 이 듣개가 창 잡기라 마크보다 먼저 듣는다(이슈 #20773) */
    var a = e.target && e.target.closest ? e.target.closest('a[href]') : null, l, f, row, m = mode();
    if (!a || a.target || !m || !(f = P.faceOf(a.getAttribute('href')))) return;
    l = list();
    if (a.closest('[data-repo-pick][data-repo-iid]')) return;       /* 저장소 고르기 판(web/repopanel.js)이 쥔 행의 누름·Enter 는 그 판이 받는다 — 먼저 막으면 판이 안 열린다 */
    row = e.detail === 0 && a.matches('a[data-nav-main]') && l.contains(a);
    if (!row && !(e.detail >= 1 && a.matches('a[data-pl=talk], a[data-pl=info]') && a.closest('[data-pane=detail]'))) return;
    if (m === 'window') { if (openWin(f.iid, f.face)) e.preventDefault(); return; }
    e.preventDefault();
    /* 동작 판이 떠 있는 채 Enter 로 열면 이슈 창이 그 밑에 깔린다 — 두 번 누름(web/flow.js)처럼 판을 접고 연다 */
    if (row && W._wfPanel && W._wfPanel.isOpen && W._wfPanel.isOpen()) W._wfPanel.close(false);
    open(f.iid, row && S.open ? S.face : f.face);           /* 연 동안은 면을 기억한다 — 동작 판 단추만 면을 바꾼다 */
  }
  function onPop(e){
    var st = e.state;
    if (S.backing && settled()) return;
    if (S.open && !(st && st.iw)) close('pop');            /* 기록은 손대지 않는다 */
    else if (!S.open && st && st.iw) restore();
  }

  /* ── 따로 창 — 창 안 문서 쪽(작업 7). 최상위 표지 문서는 맨 위에 판과 같은 머리 줄(「크게 보기」 없음)과 쓰던 글 묻는 줄을 그리고, 차례는
     목록이 적은 `wd.iw.win` 에서 읽는다. 넘기기·다른 이슈 열기는 `location.replace`(창 기록 칸 없음), 면은 지금 주소의 것을 잇는다. 닫기는
     창째(`window.close`). 목록 행 따라 옮기기는 `opener` 가 살아 있고 같은 출처일 때만 — 끊겼으면 건너뛴다 */
  function isTop(){ try { return W.top === W; } catch (e) { return false; } }
  function tellOpener(iid){
    try {
      var o = W.opener;
      if (o && !o.closed && o.location.origin === location.origin && o.wdIssueWin) o.wdIssueWin.follow(iid);
    } catch (e) { /* opener 가 끊겼거나 다른 출처 — 목록 행만 안 따라온다 */ }
  }
  function remember(){ try { W.sessionStorage.setItem(SOLO_KEY, JSON.stringify({last: S.last, dir: S.dir})); } catch (e) { /* 넘긴 쪽만 잊는다 */ } }
  function winOrder(){
    var s = null;
    try { s = JSON.parse(W.localStorage.getItem(WIN_KEY) || 'null'); } catch (e) { s = null; }
    S.order = s && Array.isArray(s.order) ? s.order : [];
  }
  function hop(iid, face){
    unask();
    unfetch();
    if (idx(iid) >= 0) S.last = iid;
    remember();
    tellOpener(iid);
    location.replace(P.paneUrl(base(), iid, face));
  }
  /* 머리 높이(묻는 줄 포함)를 뿌리 `--iw-hh` 에 — 창 높이를 다 쓰는 대화 면이 그만큼 줄어든다(web/issuewin.css) */
  function tall(){ if (S.win && pane) root().style.setProperty('--iw-hh', pane.offsetHeight + 'px'); }
  function solo(){
    var f = P.faceOf(location.href) || (answered(W) ? P.postFace(location.href, D.referrer) : null), t = null;
    if (!f || !D.body) return;                       /* 이슈 화면 밖 표지 문서 — 머리 없이 둔다 */
    try { t = JSON.parse(W.sessionStorage.getItem(SOLO_KEY) || 'null'); } catch (e) { t = null; }
    winOrder();
    S.win = true; S.open = true; S.iid = f.iid; S.face = f.face;
    S.dir = t && t.dir < 0 ? -1 : 1;
    S.last = idx(S.iid) >= 0 ? S.iid : (t && idx(t.last) >= 0 ? String(t.last) : '');
    remember();
    root().classList.add('iw-solo');
    pane = D.createElement('div');
    pane.className = 'iw-whead';
    pane.setAttribute('role', 'navigation');
    pane.setAttribute('aria-label', '이슈 넘기기');
    pane.innerHTML = '<div class="iw-head">' + btn('prev', 'arrow_upward', '이전 이슈 (k)') + btn('next', 'arrow_downward', '다음 이슈 (j)')
      + '<span class="iw-n" role="status"></span><b class="iw-id"></b><span class="iw-drafts" data-iw-drafts></span><span class="iw-sp"></span>'
      + btn('close', 'close', '창 닫기 (Esc)')
      + '</div><div class="iw-ask" role="group" aria-labelledby="iw-ask-t" hidden><b class="iw-at" id="iw-ask-t">쓰던 글이 있다</b>'
      + '<span class="iw-ab" role="alert"></span><span class="iw-sp"></span>'
      + '<button type="button" class="iw-b line" data-iw="keep">돌아가기</button><button type="button" class="iw-b" data-iw="drop"></button></div>';
    D.body.insertBefore(pane, D.body.firstChild);
    askEl = pane.querySelector('.iw-ask');
    pane.addEventListener('click', onPane);
    head();
    drafts();
    tall();
    fetchSoon();
    tellOpener(S.iid);
    listen(W, function(){ centred(location); });
    /* 목록이 차례를 다시 적었다(다른 거르기에서 열었다) · 대화 초안을 쓰거나 지웠다 — 머리를 다시 그린다 */
    W.addEventListener('storage', function(e){
      if (e.key === WIN_KEY) { winOrder(); head(); drafts(); }
      else if (e.key && e.key.indexOf(DRAFT_PFX) === 0) drafts();
    });
  }

  /* ── 폰 넘김 자리(작업 8, 자리는 이슈 #20651) — 폰에는 판도 따로 창도 없다. 목록에서 여는 것은 링크 그대로(화면째)이고, 목록 문서는 그 누름 때
     차례를 탭 저장소 `wd.iw.order` 에 적기만 한다. 폰은 `press()`(web/flow.js)가 null 이라 위의 「detail 0 합성 누름」 가로채기가 이 순간을 못 본다 —
     들어가기가 진짜 탭(detail ≥ 1)·길게 누르기 시트·밀어 가기라서다. 그래서 capture 단계 click 처리기 하나가 목록 주 링크와 상세 시트(`.sheet.sdet`) 안 이슈
     링크 누름을 듣고, 링크를 거치지 않는 밀어 가기(web/swipe.js 「밀어 가기」 — 문턱을 넘겨 놓으면 `location.assign`)는 그 행의 손 떼기
     (pointerup, capture)에서 적는다. 어느 쪽도 누름을 막지 않는다. 「화면째」 목록에는 이 스크립트가 안 실리므로 아무것도 적지도 지우지도
     않는다(판결 「화면째 저장소 쓰기 0」 — 남은 차례는 다음 목록 누름이 덮어쓴다).
     이슈 화면(정보·대화 면) 문서는 그 차례로 「n / N ↑ ↓」 를 「정보·대화」 줄 오른쪽 끝에 세운다 — 바닥에 줄을 따로 쓰지 않고, 목록으로는 머리 뒤로 단추가
     간다. 이 스크립트가 실린 표지 없는 이슈 화면은 설정이 이슈 창·따로 창이다(`flow_view.issuewin_doc_tags`). 차례 없이 연 이슈(알림·링크)에는 아무것도 없다.
     서는 자리는 셋이다 — ① 단계 셸(`wdstage`) 칸 문서는 그 줄이 껍데기에 있어 `<body data-stage-step>` 에 사실만 달고, 껍데기(web/stage.js `drawHead`)가
     그려 누르면 `wdIssueWin.prev`·`next` 를 부른다. ② 단계 이동을 끈 폰의 정보 면은 `nav.faces` 끝. ③ 그 폰의 대화 면은 면 줄이 없으니(web/talk.css) 머리 ⋯ 왼쪽.
     이전·다음은 같은 면 보통 주소로 `location.replace`(폰은 판이 없다)라 뒤로 가기 한 번이면 목록이다. 쓰던 글을 잃게 되면 먼저 묻는다(대화 글 칸 초안은
     기기에 남아 뺀다) — 묻는 줄(`.iw-dock`)만 물을 때 바닥에 선다. 판정과 글은 따로 창과 같다.
     넘긴 문서는 referrer 가 앞 이슈라 머리 뒤로 단추(web/stageback.js `load`)가 그 이슈 이름을 단다 — 실제 뒤로 가기는 목록이다. 넘길 때
     「넘기는 이슈>갈 이슈」를 `wd.iw.hop` 에 적고, 선 문서가 그 이슈이고 그 앞 이슈에서 왔으면 뒤로 단추를 목록 이름·주소로 다시 칠한다(`relabel`). 그 뒤 면을 바꿔도 replace 라 목록 그대로다(이슈 #20658). 단계 칸 안이면 셸이 칸 문서의
     이동을 받아(web/stage.js `navigate` — replace 는 그 칸을 바꾼다) 따로 부를 것이 없다 ── */
  var HOP_KEY = 'wd.iw.hop';
  function phoneOn(){ var l = list(), m = l && l.getAttribute('data-open-in'); return phone() && (m === 'pane' || m === 'window'); }
  /* 목록 주소 — 단계 칸 표지(`wdstage`)는 뗀다(머리 뒤로 단추가 칸 밖에서도 보통 화면으로 가게) */
  function listAddr(){
    try { var u = new URL(location.href); u.searchParams.delete('wdstage'); return u.pathname + u.search; } catch (e) { return here(); }
  }
  function phoneSnap(){
    try { W.sessionStorage.removeItem(HOP_KEY); } catch (e) { /* 막힌 저장소 */ }   /* 목록에서 새로 열면 넘겨 온 기록 칸은 없다 — 남기면 같은 두 이슈를 링크로 오간 것을 넘긴 것으로 읽는다 */
    try { W.sessionStorage.setItem(ORDER_KEY, JSON.stringify({list: listAddr(), order: rowsOrder(), at: Date.now()})); } catch (e) { /* 막힌 저장소 — 넘김 자리가 안 선다 */ }
  }
  function onPhoneClick(e){
    if (!phoneOn()) return;
    var a = e.target && e.target.closest ? e.target.closest('a[href]') : null, l = list();
    if (!a || !P.faceOf(a.getAttribute('href'))) return;
    if ((a.matches('a[data-nav-main]') && l.contains(a)) || a.closest('.sheet.sdet')) phoneSnap();
  }
  function onPhoneUp(e){
    if (!phoneOn()) return;
    var r = e.target && e.target.closest ? e.target.closest('[data-swipe-go]') : null;
    if (r && list().contains(r)) phoneSnap();
  }
  function stepBtn(k, name, text, off){
    return '<button type="button" data-iw="' + k + '" aria-label="' + text + '" title="' + text + '"' + (off ? ' aria-disabled="true"' : '') + '>' + ic(name) + '</button>';
  }
  function bar(){
    var f = P.faceOf(location.href), s = null, b, host, el;
    try { s = JSON.parse(W.sessionStorage.getItem(ORDER_KEY) || 'null'); } catch (e) { s = null; }
    b = P.barOf(s, f.iid);
    S.bar = {list: s && s.list ? b.list : base() + b.list, prev: b.prev, next: b.next};
    S.iid = f.iid; S.face = f.face;
    if (!b.n) return;                                  /* 차례 없이 열었다 — 넘길 것이 없고 목록은 머리 뒤로 단추가 간다 */
    pane = D.createElement('div');
    pane.className = 'iw-dock';
    pane.innerHTML = '<div class="iw-ask" role="group" aria-labelledby="iw-ask-t" hidden><b class="iw-at" id="iw-ask-t">쓰던 글이 있다</b>'
      + '<span class="iw-ab" role="alert"></span><span class="iw-sp"></span>'
      + '<button type="button" class="iw-b line" data-iw="keep">돌아가기</button><button type="button" class="iw-b" data-iw="drop"></button></div>';
    D.body.appendChild(pane);
    askEl = pane.querySelector('.iw-ask');
    pane.addEventListener('click', onBar);
    relabel(f.iid);
    if (D.body.classList.contains('stage')) {
      D.body.setAttribute('data-stage-step', JSON.stringify({n: b.n, of: b.of, prev: !!b.prev, next: !!b.next}));
      return;
    }
    host = D.querySelector(f.face === 'talk' ? '#sessionchat.talk>.hd' : '.id-hrow>nav.faces');
    if (!host) return;
    el = D.createElement('div');
    el.className = 'iw-step';
    el.setAttribute('role', 'group');
    el.setAttribute('aria-label', '이슈 넘기기');
    el.innerHTML = '<span class="n" title="지금 필터를 건 목록에서 ' + b.n + '번째, 모두 ' + b.of + '건">' + b.n + ' / ' + b.of + '</span>'
      + stepBtn('prev', 'arrow_upward', '이전 이슈', !b.prev) + stepBtn('next', 'arrow_downward', '다음 이슈', !b.next);
    host.appendChild(el);
    el.addEventListener('click', onBar);
  }
  /* 이전·다음으로 넘어온 문서의 머리 뒤로 단추 — 이름은 목록이 적어 둔 화면 이름(`wd.stage.names`, 접두 뗀 앱 주소 열쇠), 없으면 「목록」.
     앞 화면은 `wdStage.ref`(web/stageback.js — 면을 replace 로 바꾸면 앞 면의 들어온 곳을 물려받는다)로 본다. 문서 referrer 는 면을 바꾼 뒤 형제 면이라
     넘어온 것을 잊는다(이슈 #20658). 기록을 쌓고 온 형제 면이면 그 면이 앞 화면이라 두고, 그 값이 없을 때만 referrer 를 본다 */
  function relabel(iid){
    var hop = null, ref = P.faceOf((W.wdStage && W.wdStage.ref) || D.referrer), names = null, key, name;
    try { hop = W.sessionStorage.getItem(HOP_KEY); names = JSON.parse(W.sessionStorage.getItem('wd.stage.names') || 'null'); } catch (e) { hop = null; }
    if (!ref || hop !== ref.iid + '>' + iid || ref.iid === String(iid)) return;
    key = S.bar.list.indexOf(base()) === 0 ? S.bar.list.slice(base().length) || '/' : S.bar.list;
    name = (names && typeof names[key] === 'string' && names[key]) || '목록';
    Array.prototype.forEach.call(D.querySelectorAll('[data-stage-back]'), function(a){
      var bl = a.querySelector('.stg-bl');
      if (bl) bl.textContent = name;
      a.setAttribute('aria-label', '뒤로 — ' + name);
      a.setAttribute('title', '뒤로 — ' + name);
      a.setAttribute('href', S.bar.list);
    });
  }
  /* 이전·다음 — 이 문서의 단추와 단계 껍데기(web/stage.js `#sg-step`)가 부른다 */
  function phoneGo(k){
    var to = S.bar && S.bar[k];
    if (!to) return;
    before('step', function(){
      try { W.sessionStorage.setItem(HOP_KEY, S.iid + '>' + to); } catch (e) { /* 뒤로 단추 이름만 앞 이슈로 남는다 */ }
      location.replace(plainUrl(to, S.face));
    });
  }
  function onBar(e){
    var b = e.target && e.target.closest ? e.target.closest('[data-iw]') : null, k = b && b.getAttribute('data-iw');
    if (k === 'prev' || k === 'next') phoneGo(k);
    else if (k === 'keep') keep();
    else if (k === 'drop') { var f = S.then; unask(); if (f) f(); }
  }

  W.wdIssueWin = {pure: P, isOpen: function(){ return S.open; }, open: open, step: step, close: close, follow: follow, dirty: dirty, leave: leave,
                  inWindow: function(){ return S.win; }, fromSec: fromSec, focusPane: focusPane,
                  prev: function(){ phoneGo('prev'); }, next: function(){ phoneGo('next'); }};
  /* 조수 창 글 칸에서 Esc 로 나온 뒤(web/secwin.js `blurOut`) 다음 Esc 한 번은 이슈 창으로 초점을 옮긴다(스펙 「g 9 … Esc 두 번이면 이슈 창으로」) —
     닫지 않는다. 표시는 그 다음 키·누름에서 걷는다(그 사이 다른 일을 했으면 Esc 는 보통대로 창을 닫는다) */
  function fromSec(){ S.back = true; }
  function focusPane(){
    S.back = false;
    try { if (frame) { frame.focus(); if (frame.contentWindow) frame.contentWindow.focus(); } } catch (e) { /* 초점만 못 옮긴다 */ }
  }

  /* ── 표지 문서 쪽(작업 6) — 주소에 `wdiw=1` 이 있는 문서는 `html.iw-doc` 을 달고 키 하나를 받는다. 키 층(web/keys.js)은 이 클래스를 보고 j·k·
     talkBack 을 건너뛰므로 j·k·Esc·← 는 이 처리기 하나가 받는다(목록 문서의 j·k·← 는 반대로 키 층 하나). window 거품 단계라 글 칸·안에 뜬 것·
     키 층이 먼저 받고 먹은 키(`defaultPrevented`)는 비킨다. 창 주인은 부모 문서의 `wdIssueWin`(이슈 창)이거나, 따로 창이면 이 문서 제 것 */
  function markerOwner(){
    if (S.win) return W.wdIssueWin;
    try {
      var p = W.parent, o = p && p !== W ? p.wdIssueWin : null;
      return o && o.isOpen && o.isOpen() ? o : null;
    } catch (e) { return null; }
  }
  function onMarkerKey(e){
    var kb = W._kb0, owner = kb && markerOwner(), act;
    if (!owner) return;
    act = P.markerKey({ch: kb.ch(e), key: e.key, ctrl: e.ctrlKey, meta: e.metaKey, alt: e.altKey, shift: e.shiftKey, repeat: e.repeat,
      composing: e.isComposing || e.keyCode === 229, prevented: e.defaultPrevented, edit: kb.isEdit(e.target), radio: !!(e.target && e.target.type === 'radio'),
      hkg: !!(D.body && D.body.classList.contains('hk-g')), hk: !!W._hk,
      modal: !!D.querySelector('dialog[open],[aria-modal=true]')});
    if (act === 'esc') { if (kb.takeEsc(e)) owner.close('esc'); return; }
    if (!act) return;
    e.preventDefault();
    if (act === 'close') owner.close('key'); else owner.step(act === 'next' ? 1 : -1);
  }
  /* 목록 문서의 Esc — 창이 열려 있으면 앞 층(글 칸·안에 뜬 것·동작 판·행 초점 되돌리기)이 다 받은 뒤 창을 닫는다. j·k·← 는 키 층이 받는다 */
  function onListKey(e){
    var kb = W._kb0, api = W.wdIssueWin, esc = P.markerKey({key: e.key, ctrl: e.ctrlKey, meta: e.metaKey, alt: e.altKey, repeat: e.repeat,
        composing: e.isComposing || e.keyCode === 229, modal: !!D.querySelector('dialog[open],[aria-modal=true]')}) === 'esc';
    if (!esc) S.back = false;                         /* 조수 창에서 나온 직후의 Esc 가 아니면 표시를 건다 */
    if (!esc || !kb || !api || !api.isOpen()) return;
    if (!kb.takeEsc(e)) return;
    if (S.back) { S.back = false; api.focusPane(); } else api.close('esc');
  }
  function isMarkerDoc(){
    try { return new URLSearchParams(location.search).get('wdiw') === '1'; } catch (e) { return false; }
  }

  function boot(){
    if (isMarkerDoc()) { root().classList.add('iw-doc'); W.addEventListener('keydown', onMarkerKey); }
    if (!D.body || (D.body.classList.contains('slot') && !shell())) return;      /* 「탭으로」의 칸 문서는 셸이 받는다 — node 가짜 창의 몸도 slot 이라 배선이 안 돈다 */
    if (D.body.classList.contains('iwin')) { if (isMarkerDoc() && isTop()) solo(); return; }   /* 표지 문서 — 판 안이면 키만, 최상위면 따로 창 머리 */
    /* 폰 이슈 화면 — 넘김 자리. 크롬 끈 문서(`chrome=0` — 알림 판 web/noteover.js 의 iframe, 새 창 대화)에는 안 세운다: 그 판은 이슈 하나를 보는 자리다 */
    if (phone() && !list() && !D.body.classList.contains('nochrome') && P.faceOf(location.href)) { bar(); return; }
    W.addEventListener('click', onClick, true);
    W.addEventListener('click', onPhoneClick, true);                 /* 폰 차례 적기 — 막지 않는다 */
    W.addEventListener('pointerup', onPhoneUp, true);
    W.addEventListener('keydown', onListKey);
    ['wheel', 'touchmove', 'pointerdown'].forEach(function(k){ W.addEventListener(k, onRoll, {passive: true, capture: true}); });
    W.addEventListener('pointerdown', function(){ S.back = false; }, true);
    W.addEventListener('blur', function(){ S.back = false; });         /* 초점이 판·조수 창 iframe 안으로 들어갔다(그 안 누름은 이 문서에 안 온다) */
    W.addEventListener('popstate', onPop);
    W.addEventListener('resize', function(){ if (S.open) { cancelAnimationFrame(S.rzT); S.rzT = requestAnimationFrame(fit); } });
    W.addEventListener('pagehide', function(){
      if (!S.open) return;
      try { history.scrollRestoration = S.sr || 'auto'; } catch (e) { /* 그대로 */ }
      if (shell()) release();                          /* 셸은 남는다 — 이 문서가 잡은 자리만 놓는다 */
    });
    D.addEventListener('visibilitychange', onVis);
    /* 30초 갈아 끼우기 — 차례는 그대로, 고른 행 표시만 다시 단다 */
    D.addEventListener('wf:swapped', function(){ if (S.open) mark(S.iid); else if (S.far) mark(S.far); });
    /* 판 안 대화 글 칸이 초안을 쓰거나 지웠다(같은 출처 다른 문서라 이 창에 storage 가 온다) — 칩을 다시 짓는다 */
    W.addEventListener('storage', function(e){ if (S.open && e.key && e.key.indexOf(DRAFT_PFX) === 0) drafts(); });
    if (W.matchMedia) {
      var mq = W.matchMedia(PHONE_Q);
      if (mq.addEventListener) mq.addEventListener('change', function(){ if (mq.matches) close('phone'); });
    }
    /* 조수 창을 열거나 닫거나 폭을 바꿨다(`--secw` 는 web/secwin.js `setVar` 가 뿌리에 쓴다) — 다시 잰다. 제 값과 같으면 건너뛴다 */
    if (typeof MutationObserver === 'function') new MutationObserver(function(){
      var v = root().style.getPropertyValue('--secw');
      if (v === S.secw) return;
      S.secw = v;
      fit();
    }).observe(root(), {attributes: true, attributeFilter: ['style']});
    restore(true);
  }
  if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', boot); else boot();
})();
