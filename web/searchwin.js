/* 통합검색 창 하나 — 화면 층(이슈 #1409 T11). 순수 부분은 search.js(window._srch)가 쥐고, 여기는 DOM·키·흘려보내기
   요청·미리보기·연 것 기록·폰 층만 한다. 계약은 UX 판단 decisions.md(결정 1·2·3·4·5·9·10·11·14·17·19·21·22·23·24·25·
   26·27·28·29·41·43·44·47·55·56·57·58·61, 손맛 12절, 폰 13절, 접근성 14절).
   - 창(어느 화면 위든)과 /search 페이지 꼴(결정 41)을 같은 부품 SW 로 그린다. 페이지 꼴은 주소에 질의·탭을 남긴다. 늦은
     갈래는 끝까지 기다린다(이슈 #20646 — 끝은 서버가 정한다). 1초가 넘으면 「찾는 중」 줄이 서고, 20초 동안 조용하면 끊긴 것이다.
   - 글쇠마다 앞 요청을 AbortController 로 끊고 바로 보낸다(디바운스 0, 결정 35). 늦게 온 옛 gen 조각은 버린다.
   - 0층(/search/layer0)으로 첫 글자부터 네트워크 없이 그린다. 서버 행이 같은 키로 오면 그 행이 이긴다.
   - 위쪽 행 고정은 빠른 줄(jump·name)이 온 뒤부터다 — 0층 그림만으로 고정하면 0층의 약한 행이 이름 행을 막는다
     (계획 결정 이력 39).
   window._sw = {open(tab), close(), isOpen(), toggleInc()} — keys.js(/, Shift 두 번)·palette.js(Ctrl+K)가 부른다. */
(function(window, document){
  'use strict';
  var S = window._srch;
  if (!S || window._sw) return;
  var WDB = window.WD_BASE || '';
  var END_C = 'end';                    /* 다 냈다는 마지막 조각 — 서버 `searchstream.END_CONTRIB` */
  var SILENT_MS = 20000, WAIT_SHOW_MS = 1000, TICK_MS = 500, TOAST_MS = 3000, ALT_GRADE = 7;
  var SETTLE_MS = 350;                  /* 늦게 온 목록 띠가 줄을 민 뒤 누름을 받지 않는 시간 — 이보다 빨리 본 것에 답할 수는 없다(이슈 #20646) */
  /* 손맛 값(12절, 결정 45)은 공용 손맛 모듈 `esqFeel.K` 한 곳이다(이슈 #20186) — 넘김·길게 누르기는 `P.gestures` */
  /* 화면 안 찾기(이슈 #20007 판 2, 시안 판단 1·2·17·20) — 창 꼴에만 탭 줄 맨 앞 「화면 안」. 엔진·칩은 infind.js(window._inf)가
     쥐고 여기는 탭·「전체」 맨 위 띠·키·바닥 줄만 한다. search.js 의 TAB_ORDER 는 0건 원인·/search 페이지 꼴이 그대로 쓴다 */
  var WIN_TABS = ['page'].concat(S.TAB_ORDER);
  var PF_BAND = 3, PF_PAGE = 100, HERE_MAX = 50;            /* 「전체」 띠 줄 수(판단 3) · 「화면 안」 탭 한 번에 그리는 줄 수 · 그 탭의 목록 이슈 줄 수(서버 `searchstream.LIMIT`) */
  function tabWord(t){ return t === 'page' ? '화면 안' : S.TAB_LABEL[t]; }
  function isPf(r){ return !!r && (r._pf != null || r._pfall || r._pfmore || r._herego); }
  /* 다시 그려도 같은 줄을 고른 채 두는 이름 — 한 이슈가 「화면 안」 띠와 아래 본문 묶음에 함께 설 수 있다(이슈 #20646) */
  function rowId(r){ return (r._here ? 'here:' : '') + (r.key || r._more); }
  var BAND_WORD = {body: '본문', branch: '브랜치·워크트리', talk: '대화'};
  var FIRST = ['jump', 'name'];
  var BODY_C = ['text', 'code'], TALK_C = ['talk', 'session'], BRANCH_C = ['branch'];
  /* 팀 콘솔에는 브랜치 기여자가 없다(이슈 #1722 B27) — 거르기 칸·묶음·안 본 곳 행을 그리지 않는다 */
  function isTeam(){ return document.documentElement.classList.contains('team'); }
  var mqPhone = window.matchMedia ? window.matchMedia('(max-width:700px), (max-width:1179px) and (pointer:coarse)') : null;
  function isPhone(){ return !!(mqPhone && mqPhone.matches); }

  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  /* 「받는 중」 아이콘(progress_activity)은 돈다 — 서버 `ui.icon` 과 같은 규칙(이슈 #20252) */
  function icon(n, fill){ return '<span class="msr' + (fill ? ' msr--fill' : '') + (n === 'progress_activity' ? ' spin' : '') + '" aria-hidden="true">' + n + '</span>'; }
  /* 0건·실패 자리 다음 동작 단추의 아이콘(1-8, 이슈 #20279) — 다시 찾기는 refresh, 경로 풀기는 filter_list_off, 경로 고치기는 edit,
     다른 곳·탭·사본에서 찾기는 find_in_page. 단추는 늘 아이콘+글자이고 표식은 next 갈래다 */
  /* 표의 값을 `icon('…')` 글자째로 적는다 — 폰트 재생성(`icon_scan`)이 이 이름들을 이 파일에서 직접 본다 */
  var NEXT_IC = {'opts-off': icon('filter_list_off'), retry: icon('refresh'), 'l0-retry': icon('refresh'), 'path-clear': icon('filter_list_off'), 'path-fix': icon('edit'), resume: icon('refresh')};
  function nextIc(act){ return NEXT_IC[act] || icon('find_in_page'); }
  function app(h){
    h = String(h || '');
    if (!h || /^[a-z]+:/i.test(h)) return h;
    return h.charAt(0) === '/' && WDB && h.indexOf(WDB + '/') !== 0 ? WDB + h : h;
  }
  /* 조수(`/secretary`)로 가는 것은 누름 규칙 하나가 받는다(web/secretary.js — 고르기·돌아가기) */
  /* 관제소 앱 안의 「폰 녹음」은 옮기지 않고 앱에 말한다(web/appbridge.js) — 녹음 화면에서 뒤로 가면 보던 화면이 남는다 */
  function go(h){ if (window.wdSec && window.wdSec.claim(h)) return false; if (window.wdAppRec && window.wdAppRec(h)) return false; location.href = window.__off ? window.__off(h) : h; return true; }
  /* 폰 단계 껍데기(web/stage.js) — 이 문서가 그 칸일 때만. 결과로 떠난 뒤의 뒤로가 이 창을 말과 결과째로 되살린다(이슈 #20682) */
  function shell(){ try { var p = window.parent, s = p !== window && p.wdStageShell && p.wdStage; return s && s.found ? s : null; } catch (_) { return null; } }
  function tell(k, v){ var s = shell(); if (s) s[k](window, v); }
  function token(){ var e = document.querySelector('[data-token]'); return e ? e.getAttribute('data-token') : ''; }
  function ss(k, v){ try { if (v === undefined) return JSON.parse(sessionStorage.getItem(k) || 'null'); sessionStorage.setItem(k, JSON.stringify(v)); } catch (_) { return null; } }
  /* 거르기 칸 기억(이슈 #1449 — IntelliJ 가 고른 거르기를 기억한다). 이 브라우저에만 남는 편의다 */
  function ls(k, v){ try { if (v === undefined) return JSON.parse(localStorage.getItem(k) || 'null'); localStorage.setItem(k, JSON.stringify(v)); } catch (_) { return null; } }
  /* 단추 셋(대소문자·낱말·정규식)은 이 브라우저 탭 동안만 남는다(sessionStorage `sw.bo`, 이슈 #20646) — 모든 탭에 닿게 되어, 다음
     날 남은 정규식이 결과를 조용히 지운다. 경로 칸과 같은 까닭이다 */
  function savedOpts(){
    var o = ls('sw.opts') || {}, b = ss('sw.bo');
    return {filt: o.filt && typeof o.filt === 'object' ? o.filt : {}, bo: b && typeof b === 'object' ? b : {}};
  }
  function boFrom(o){ return {c: !!o.c, w: !!o.w, re: !!o.re}; }
  /* 주소의 본문 손잡이(`c`·`w`·`mode` — 이름과 값은 /code 와 같다) → bo, 하나도 없으면 null(페이지 꼴, 이슈 #20137) */
  function urlBo(p){
    if (!p.has('c') && !p.has('w') && !p.has('mode')) return null;
    return {c: p.get('c') === 's', w: p.get('w') === '1', re: p.get('mode') === 're'};
  }
  /* 경로 칸 기억(이슈 #1720 D6) — 이 브라우저 탭 동안만(sessionStorage `sw.path`). 옛 손잡이 기억(localStorage `sw.opts.bo`, 파일
     마스크 `g` 도 여기)은 옮기지 않고 지운다 */
  function savedPath(){ var g = ss('sw.path'); return typeof g === 'string' ? g.slice(0, 200) : ''; }
  function dropOldMask(){
    var o = ls('sw.opts');
    if (o && typeof o === 'object' && 'bo' in o){ delete o.bo; ls('sw.opts', o); }
  }
  function bold(t, spans){
    t = String(t || '');
    if (!spans || !spans.length) return esc(t);
    var out = '', at = 0;
    spans.slice().sort(function(a, b){ return a[0] - b[0]; }).forEach(function(p){
      if (p[0] < at) return;
      out += esc(t.slice(at, p[0])) + '<b>' + esc(t.slice(p[0], p[1])) + '</b>';
      at = p[1];
    });
    return out + esc(t.slice(at));
  }
  /* 발췌(결정 56, 이슈 #1720 D27) — 맞은 자리 앞 4자에서 시작하고(앞이 잘리면 「…」) 맞은 낱말을 굵게. 앞 12자이던 때는 좁은
     창에서 맞은 낱말이 행 끝 밖으로 밀려 잘렸다 */
  function snip(text, q){
    var t = String(text || '').replace(/\s+/g, ' '), w = String(q || '').trim().replace(/^[#@?~\/>"]+|"$/g, '');
    var i = w ? t.toLowerCase().indexOf(w.toLowerCase()) : -1;
    /* 끝 문장부호·따옴표를 뗀 꼴(이슈 #1720 ①, `searchq.strip_punct` 와 같은 글자) — 「…있다.」 로 쳐도 「…있다」 를 굵게 */
    var w2 = w.replace(/[.,!?。"'”’\s]+$/, '').replace(/^["'“‘\s]+/, '');
    if (i < 0 && w2 && w2 !== w){ i = t.toLowerCase().indexOf(w2.toLowerCase()); if (i >= 0) w = w2; }
    if (i < 0){
      var ws = w.split(' ').filter(Boolean);
      for (var k = 0; k < ws.length && i < 0; k++){ i = t.toLowerCase().indexOf(ws[k].toLowerCase()); if (i >= 0) w = ws[k]; }
    }
    if (i < 0) return esc(t);
    var a = Math.max(0, i - SNIP_LEAD);
    return (a > 0 ? '…' : '') + esc(t.slice(a, i)) + '<b>' + esc(t.slice(i, i + w.length)) + '</b>' + esc(t.slice(i + w.length));
  }
  var SNIP_LEAD = 4;
  function tail3(p){
    var a = String(p || '').split('/');
    return a.length > 4 ? '…/' + a.slice(-4, -1).join('/') : a.slice(0, -1).join('/');
  }
  /* 자리 칩(#1722 B3·B4·B35) — 대표 자리 이름(가운데 줄임), 미커밋이면 흐린 「미커밋」, 자리가 더 있으면 「+N곳」. 칩 title 은 자리 전부 */
  function chipHTML(ps){
    var p = ps[0], t = '있는 곳: ' + ps.map(function(x){
      return x.label + ' ' + S.placeWord(x) + (x.aliases && x.aliases.length ? ' (' + x.aliases.join(', ') + ' 도 같은 커밋)' : '');
    }).join(', ');
    return '<span class="sw-place" title="' + esc(t) + '"><span class="sw-pn">' + esc(S.chipLabel(p.label)) + '</span>' +
      (p.kind === 'worktree' ? '<span class="sw-pt">미커밋</span>' : '') + '</span>' +
      (ps.length > 1 ? '<span class="sw-pplus" title="' + esc(t) + '">' + esc('+' + (ps.length - 1) + '곳') + '</span>' : '');
  }
  /* 같은 파일 이름 행끼리 처음 갈리는 폴더(#1722 B25) — `webapp-manager` · `webapp-manager-ts` */
  function dupDir(path, paths){
    var mine = path.split('/').slice(0, -1);
    for (var k = 0; k < mine.length; k++){
      for (var j = 0; j < paths.length; j++){
        var o = paths[j].split('/').slice(0, -1);
        if (o.join('/') !== mine.join('/') && o[k] !== mine[k]) return mine[k] + (k < mine.length - 1 ? '/…' : '');
      }
    }
    return S.folderTail(path);
  }
  function markDups(rows){
    var by = {};
    rows.forEach(function(r){ var p = String(r.tail || r.loc || ''), n = p.split('/').pop(); (by[n] = by[n] || []).push(p); });
    rows.forEach(function(r){
      var p = String(r.tail || r.loc || ''), same = by[p.split('/').pop()];
      r._dup = same && same.length > 1 && same.some(function(x){ return x !== p; }) ? dupDir(p, same) : null;
    });
  }
  function repoOf(key){
    var m = /^[fs]:(edge|claude|watchdog):/.exec(key || '');
    if (m) return m[1] === 'claude' ? 'claude-home' : m[1];
    m = /^x:([^:]+):/.exec(key || '');
    return m ? m[1] : '';
  }

  /* ── 0층 자료 — 페이지 로드 뒤 한가할 때 한 번(계획 결정 9, R-L5) ── */
  var L0 = null, l0req = null, l0failed = false, live = [];
  function loadL0(){
    if (l0req) return l0req;
    l0req = fetch(WDB + '/search/layer0', {cache: 'no-store', credentials: 'same-origin'})
      .then(function(r){ return r.ok ? r.json() : null; })
      .then(function(j){ L0 = j; l0failed = !j; settle(); live.forEach(function(sw){ sw.l0arrived(); }); ownKey(); })
      .catch(function(){ l0failed = true; live.forEach(function(sw){ sw.l0arrived(); }); });
    return l0req;
  }

  /* 못 받은 목록을 다시 받는다(이슈 #20506) — 받는 동안은 「받는 중」 줄이 서고, 끝나면 `l0arrived` 가 다시 그린다 */
  function reloadL0(){ if (L0 || !l0failed) return; l0req = null; l0failed = false; loadL0(); }

  /* ── 붙을 PC(이슈 #20898) — `places` 가 있을 때만 일한다 ── */
  function inApp(){ return !!(window.wdTermOpen && window.wdTermOpen.app()); }
  /* `lock` 이 null 로 온 줄(`ask`)은 이 브라우저의 열쇠를 봐야 안다. 못 보면(열쇠를 둘 수 없는 브라우저) 허락 전이다. 지난번에 본 답(`own`)을 새 답이 올 때까지 쓴다 */
  var own = null;
  function settle(){ ((L0 && L0.places) || []).forEach(function(p){ if (p.lock === null) p.ask = true; if (p.ask) p.lock = own === false; }); }
  function face(){ return JSON.stringify([L0.places, L0.recent], function(k, v){ return k === 'ask' ? undefined : v; }); }
  function repaint(was){ if (face() !== was) live.forEach(function(sw){ sw.renew(); }); }
  function ownKey(){
    if (!window.wdTermOpen || !((L0 && L0.places) || []).some(function(p){ return p.ask; })) return;
    function set(ok){ var was = face(); own = ok; settle(); repaint(was); }
    window.wdTermOpen.mine().then(set, function(){ set(false); });
  }
  /* 창을 열 때마다 다시 받는다 — 터미널은 딴 창으로 떠 이 쪽이 그대로 남는다. 그사이 연 것, 산 셸, 허락이 묵은 채 서지 않게 */
  function freshPcs(){
    if (!L0 || !L0.places) return;
    fetch(WDB + '/search/pcs', {cache: 'no-store', credentials: 'same-origin'}).then(function(r){ return r.ok ? r.json() : null; }).then(function(j){
      if (!j || j.places_unknown) return;                 /* 못 읽었다 — 들고 있던 것이 낫다 */
      var was = face();
      L0.places = j.places;                               /* 그사이 꺼졌으면 없다 */
      L0.recent = j.recent || (L0.recent || []).filter(function(r){ return r.kind !== 'pc'; });
      settle(); repaint(was); ownKey();
    }).catch(function(){});
  }
  function pcOf(key){ return ((L0 && L0.places) || []).filter(function(p){ return 'pc:' + p.name === key; })[0]; }
  /* 빈 「동작」의 맨 위에 설 PC(판단 7) — 이 브라우저가 마지막으로 연 것이고 그 뒤로 다른 화면을 안 열었을 때만(`web/termopen.js` 의 기록). 창을 열 때 한 번
     정하고 열려 있는 동안 바꾸지 않는다: 늦게 온 답이 첫 줄을 바꾸면 Enter 가 딴 것을 연다. 그래서 지금 자료에 없는 PC 는 세우지 않는다 */
  function topPc(){
    var T = window.wdTermOpen, r = L0 && L0.places && T ? T.last() : null, p = r && pcOf('pc:' + r.n);
    return p ? {key: 'pc:' + p.name, at: r.at / 1000, place: p} : false;
  }
  /* 「최근 연 것」의 줄 — 붙을 PC 는 지금 형편으로 고쳐 세운다 */
  function recRow(r){
    var p = pcOf(String(r.key || '')) || r.place, row = p ? S.pcRow(p, inApp()) : {kind: r.kind, key: r.key, title: r.title, href: r.href};
    row.when = r.at; row._recent = true;
    return row;
  }
  /* 연 PC 를 이 쪽의 「최근 연 것」 맨 앞에도 둔다 — 이 쪽은 안 떠났다. 남아 있던 찾을 말은 비운다: 안 비우면 다음 Ctrl+K 가 그 말로 열려 Enter 가 딴 것을 연다 */
  function pcOpened(row){
    ss('sw.last', {q: '', tab: (ss('sw.last') || {}).tab});
    if (L0) L0.recent = [{key: row.key, kind: row.kind, title: row.title, href: row.href, at: Date.now() / 1000}].concat((L0.recent || []).filter(function(x){ return x.key !== row.key; }));
  }

  /* ── 연 것 기록(계획 결정 8) — 열기 직전 sendBeacon(FormData, 토큰 칸 — decide.js 의 꼴) ── */
  function beacon(row, q, rank, sid, act){
    if (!row || !row.key || row._rq || row._more || row._act || row._run || row._goall || row._gotab || row._skip) return;
    if (S.isSeeAll(row)) return;                           /* 「설정 n건 모두 보기」 — 더 보기 줄이라 최근 연 것에 남기지 않는다(#20485) */
    var f = new FormData();
    f.append('token', token());
    [['key', row.key], ['kind', row.kind], ['title', row.title], ['href', row.href || ''], ['q', q],
     ['rank', String(rank)], ['sid', sid], ['act', act]].forEach(function(p){ f.append(p[0], p[1] == null ? '' : p[1]); });
    var u = WDB + '/search/open', ok = false;
    try { ok = navigator.sendBeacon && navigator.sendBeacon(u, f); } catch (_) { ok = false; }
    if (!ok){ try { fetch(u, {method: 'POST', body: f, credentials: 'same-origin', keepalive: true}); } catch (_) {} }
  }

  /* ── 부품 하나: 창(mode 'win') 또는 페이지 꼴(mode 'page') ── */
  function SW(root, mode){
    this.root = root; this.mode = mode;
    dropOldMask();
    var so = savedOpts();
    this.st = {q: '', tab: 'all', inc: false, prev: true, filters: false, filt: so.filt, over: {}, bo: boFrom(so.bo), path: savedPath(), sel: 0, moved: false, noAlt: false,
               hi: -1, draft: ''};
    this.flat = []; this.gen = 0; this.cid = 'w' + Math.random().toString(36).slice(2, 10); this.sid = '';
    this.v = null; this.acts = []; this.top = null;
    live.push(this);
    this.build();
  }
  var P = SW.prototype;

  P.build = function(){
    var r = this.root, id = r.id || (r.id = 'sw' + live.length), me = this;
    r.classList.add('sw');
    if (this.mode === 'page') r.classList.add('sw-inline');
    r.innerHTML =
      '<div class="sw-head">' +
        '<button class="sw-ib sw-back" type="button" aria-label="검색 닫기" title="검색 닫기" data-act="close">' + icon('arrow_back') + '</button>' +
        '<span class="sw-lead">' + icon('search') + '</span><span class="sw-pchip" hidden></span><span class="sw-pchip sw-incchip" hidden>사본까지</span>' +
        '<button class="sw-pchip sw-pathchip" type="button" data-act="path-sheet" hidden></button>' +
        '<input class="sw-q" type="search" role="combobox" aria-expanded="true" aria-controls="' + id + '-list" aria-autocomplete="list"' +
        ' aria-label="찾을 말" autocomplete="off" spellcheck="false" enterkeyhint="go" maxlength="200"' +
        ' placeholder="' + (this.mode === 'win' ? '화면 안·파일·코드 이름·이슈·대화 — 한 칸에' : '파일·코드 이름·이슈·대화 — 한 칸에') + '">' +
        '<span class="sw-bo" hidden>' + BO.map(function(b){ return '<button class="sw-ib sw-bob" type="button" data-act="bo" data-o="' + b[0] + '" aria-pressed="false" aria-label="' + b[2] + '" title="' + b[2] + ' (' + b[3] + ')">' + icon(b[1]) + '</button>'; }).join('') + '</span>' +
        '<button class="sw-tbtn sw-clr" type="button" data-act="clear" hidden>지우기</button>' +
        '<button class="sw-ib sw-cls" type="button" aria-label="검색 닫기" title="검색 닫기 (Esc)" data-act="close">' + icon('close') + '</button></div>' +
      '<div class="sw-bar"><div class="sw-tabs" role="tablist" aria-label="찾을 종류 (Tab 으로 바꾼다)"></div>' +
        '<button class="sw-tbtn sw-ico sw-flt" type="button" data-act="filters" aria-pressed="false" aria-label="필터" data-kbd="Alt G" data-tip="필터 — 종류·저장소" title="필터 — 종류·저장소"><span class="sw-fli">' + icon('filter_list') + '</span><b class="sw-fb" aria-hidden="true" hidden></b></button>' +
        '<span class="sw-pathbox">' + icon('folder_open') + '<input class="sw-path" type="search" data-act="path" aria-label="경로" title="' + PATH_TITLE + '" placeholder="경로 — devicerelay, *.java" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="200"></span>' +
        '<label class="sw-opt" title="스냅샷 사본까지 찾는다 (Alt+N · 창이 열린 채 Shift 두 번)"><input type="checkbox" data-act="inc"> 사본까지</label>' +
        '<button class="sw-tbtn sw-ico sw-pvb" type="button" data-act="prev" aria-pressed="true" aria-label="미리보기" data-kbd="Alt P" data-tip="미리보기 — 켜기·끄기" title="미리보기 — 켜기·끄기"><span class="sw-pvi"></span></button></div>' +
      '<div class="sw-pathhelp" hidden>' + esc(PATH_HELP) + '</div><div class="sw-filters" hidden></div><div class="sw-notes"></div>' +
      '<div class="sw-main"><div class="sw-list" role="listbox" id="' + id + '-list" aria-label="찾은 것"></div>' +
        '<div class="sw-prev" aria-live="off"></div></div>' +
      /* 「찾는 중」 줄 — 목록과 바닥 줄 사이(위에 두면 결과가 밀린다). `role="status"` 를 두지 않는다(초마다 읽어 준다) */
      '<div class="sw-wait" hidden><span class="sw-wtxt"></span>' +
        '<button class="sw-btn" type="button" data-act="stop">' + icon('stop') + '그만 찾기</button>' +
        '<button class="sw-btn" type="button" data-act="resume" data-keep-label="next">' + nextIc('resume') + '이어서 찾기</button>' +
        '<button class="sw-btn" type="button" data-act="retry" data-keep-label="next">' + nextIc('retry') + '다시 찾기</button></div>' +
      '<div class="sw-toast" role="status" hidden></div><div class="sw-live" aria-live="polite"></div>' +
      '<div class="sw-foot"><span class="sw-keys"></span><button class="sw-lnk sw-pagebtn" type="button" data-act="page">페이지로 펼치기</button>' +
        /* 새 대화로 보내기(이슈 #20544 판단 47) — 친 글이 있을 때만 선다. 누르면 /talk 의 새 대화 칸 글 칸에 글이 채워질 뿐 보내지 않는다 */
        '<button class="sw-lnk sw-talkbtn" type="button" data-act="talk-new" hidden>' + icon('add_comment') + '새 대화로 보내기</button><span class="sw-fresh"></span></div>';
    this.inp = r.querySelector('.sw-q'); this.list = r.querySelector('.sw-list'); this.pv = r.querySelector('.sw-prev');
    this.inp.addEventListener('input', function(){ me.st.q = me.inp.value; var tb = r.querySelector('.sw-talkbtn'); if (tb) tb.hidden = !me.st.q.trim(); me.st.noAlt = false; me.st.moved = false; me.st.hi = -1; me.kick(); });
    this.pathIn = r.querySelector('.sw-path');
    this.pathIn.value = this.st.path;
    this.pathIn.addEventListener('input', function(){ me.st.path = me.pathIn.value; me.keepPath(); me.kick(); });
    /* 경로 칸 안의 키(이슈 #1720 D22) — 글쇠마다 다시 찾는다. Esc·Alt+K 는 검색 칸으로, ↑↓·Tab·Enter 류는 검색 칸으로 가며
       그 키의 일을 한다(창 안 어디서나 같은 키가 같은 일). Alt+C·W·X·N·P·↑↓ 는 그 자리에서 */
    this.pathIn.addEventListener('keydown', function(e){
      var a = S.keyAct(e);
      if (!a) return;
      if (a.act === 'esc' || a.act === 'path'){ e.preventDefault(); me.inp.focus(); return; }
      if (PATH_PASS[a.act]){ e.preventDefault(); me.inp.focus(); me.key(e); return; }
      me.key(e);
    });
    this.pathIn.addEventListener('focus', function(){ me.pathFocusMark(true); });
    this.pathIn.addEventListener('blur', function(){ me.pathFocusMark(false); });
    var tb = r.querySelector('.sw-tabs');
    tb.addEventListener('scroll', function(){ tabEdges(tb); }, {passive: true});
    this.inp.addEventListener('keydown', function(e){ me.key(e); });
    this.list.addEventListener('mousedown', function(e){ if (!isPhone() && e.target.closest('.sw-row')) e.preventDefault(); });
    r.querySelector('.sw-wait').addEventListener('mousedown', function(e){ if (!isPhone()) e.preventDefault(); });   /* 마우스 누름은 포커스를 검색 칸에 둔다 */
    r.addEventListener('click', function(e){ me.click(e); });
    r.addEventListener('change', function(e){
      var t = e.target;
      if (t.getAttribute('data-act') === 'inc'){ me.setInc(t.checked); return; }
      var f = t.getAttribute('data-f');
      if (f){
        me.setFilt(f, t.checked);
        /* 다시 그리면 누른 칸이 새 요소로 바뀌어 포커스가 body 로 떨어진다 — 같은 칸으로 되돌린다(이슈 #20292 독립 확인 4회차) */
        var again = me.root.querySelector('.sw-filters input[data-f="' + f + '"]');
        if (again && document.activeElement !== again) again.focus({preventScroll: true});
      }
    });
    /* 거르기 줄 안의 키 — Esc·Alt+G 는 접고 검색 칸으로. Tab 은 브라우저 것 그대로 칸 사이를 옮긴다 */
    r.querySelector('.sw-filters').addEventListener('keydown', function(e){
      var a = S.keyAct(e);
      if (!a || (a.act !== 'esc' && a.act !== 'filters')) return;
      e.stopPropagation(); me.key(e);
    });
    this.gestures();
  };

  /* 탭 줄이 넘칠 때(폰 390 에서 아홉 탭 ≈ 600px, 이슈 #20012) — 더 밀 쪽 가장자리를 흐리게 해 「밀 수 있다」를 보인다 */
  function tabEdges(tb){
    var x = tb.scrollLeft, over = tb.scrollWidth - tb.clientWidth;
    tb.classList.toggle('sw-more-l', over > 1 && x > 1);
    tb.classList.toggle('sw-more-r', over > 1 && x < over - 1);
  }
  /* 고른 탭이 바뀌었으면 그 탭이 흐린 가장자리 밖에 온전히 보이게 민다. 같은 탭으로 다시 그릴 때는 손대지 않는다 —
     사람이 밀어 둔 자리를 결과가 올 때마다 되돌리지 않는다 */
  P.tabIntoView = function(tab){
    var tb = this.root.querySelector('.sw-tabs'), cur = tb.querySelector('.sw-tab[aria-selected=true]'), tr = tb.getBoundingClientRect();
    if (!tr.width) return;                                 /* 닫힌 창 — 다음에 보일 때 민다 */
    if (cur && tab !== this.tabSeen && tb.scrollWidth > tb.clientWidth + 1){
      var cr = cur.getBoundingClientRect(), pad = 32;
      if (cr.left < tr.left + pad) tb.scrollLeft -= tr.left + pad - cr.left;
      else if (cr.right > tr.right - pad) tb.scrollLeft += cr.right - (tr.right - pad);
    }
    this.tabSeen = tab;
    tabEdges(tb);
  };

  P.click = function(e){
    this.toast('');
    var pl = e.target.closest('[data-place]');
    if (pl){ e.preventDefault(); this.openPlace(+pl.getAttribute('data-place'), e); return; }
    var a = e.target.closest('[data-act]');
    if (a){
      var k = a.getAttribute('data-act');
      if (k === 'inc' || k === 'path') return;                   /* 체크 칸·경로 칸은 change·input 이 받는다 */
      if (k === 'path-sheet'){ this.filterSheet(true); return; }
      if (k === 'bo'){ this.setOpt(a.getAttribute('data-o')); return; }
      if (k === 'close') this.close(true);
      else if (k === 'clear'){ this.inp.value = ''; this.st.q = ''; this.kick(); this.inp.focus(); }
      else if (k === 'prev'){ this.st.prev = !this.st.prev; this.render(); }
      else if (k === 'filters'){ if (isPhone()) this.filterSheet(); else { this.st.filters = !this.st.filters; this.render(); } }
      else if (k === 'orig'){ this.st.noAlt = true; this.rebuild(); }
      else if (k === 'goalt'){ var ai = this.flat.findIndex(function(x){ return x.grade === ALT_GRADE && x._c === 'name'; }); if (ai >= 0){ this.st.sel = ai; this.st.moved = true; this.render(); } }
      else if (k === 'to-tab') this.setTab(a.getAttribute('data-tab'));
      else if (k === 'retry-inc') this.setInc(true);
      else if (k === 'path-fix') this.pathFocus();
      else if (k === 'path-clear') this.setPath('');
      else if (k === 'opts-off'){ this.clearOpts(); if (!isPhone()) this.inp.focus(); }
      else if (k === 'page') this.toPage();
      else if (k === 'talk-new') this.toTalk();
      else if (k === 'retry') this.kick();
      else if (k === 'stop') this.stop();
      else if (k === 'resume') this.kick(true);                  /* 처음부터 다시 찾는다 */
      else if (k === 'l0-retry'){ reloadL0(); this.rebuild(); if (!isPhone()) this.inp.focus(); }
      else if (k === 'zero-skip'){ if (this.zeroHref) this.leave(this.zeroHref, e.shiftKey || e.ctrlKey || e.metaKey); }
      else if (k === 'rq'){ this.inp.value = a.getAttribute('data-q'); this.st.q = this.inp.value; this.kick(); this.inp.focus(); }
      else if (k === 'open' || k === 'newtab' || k === 'copy' || k === 'alt' || k === 'talk') this.activate(k);
      return;
    }
    var mb = e.target.closest('[data-mb]');
    if (mb){ this.sheet(+mb.getAttribute('data-mb')); return; }
    var t = e.target.closest('.sw-tab');
    if (t){ if (t.getAttribute('data-tab')) this.setTab(t.getAttribute('data-tab')); if (!isPhone()) this.inp.focus(); return; }
    var row = e.target.closest('.sw-row');
    if (row && !this.lpFired && Date.now() - (this.shiftAt || 0) >= SETTLE_MS){
      /* 결정 24 — 누르면 연다(Shift·Ctrl 누름이면 새 탭). 올려도 고름은 안 바뀐다 */
      this.st.sel = +row.getAttribute('data-i');
      this.activate(e.shiftKey || e.ctrlKey || e.metaKey ? 'newtab' : 'open');
    }
    this.lpFired = false;
  };

  /* 정확히 「"…"」 는 본문 탭을 켠다 — 전체·이슈·기록·문서·대화 탭은 거기서 정확히 찾으니 그 탭에 남는다(#2203·#20646) */
  function stayExact(p, tab){ return !!(p && p.exact && S.EXACT_TABS[tab]); }
  P.effTab = function(){ var p = S.prefix(this.st.q); return p && !stayExact(p, this.st.tab) ? p.tab : this.st.tab; };
  /* 탭 차례 — 창 꼴은 「화면 안」을 맨 앞에(판단 17: 「전체」에서 Shift+Tab 한 번), 페이지 꼴은 그대로(판단 20). 엔진이 없으면 없다 */
  P.tabOrder = function(){ return this.mode === 'win' && window._inf ? WIN_TABS : S.TAB_ORDER; };
  /* 창에서 낱말을 바꾸거나 지우면 찾은 자리 칩은 끝(2.3 Q8) — 같은 낱말이면 남는다(창이 열린 동안 창 밑에) */
  P.pfDrop = function(){
    var I = this.mode === 'win' ? window._inf : null;
    if (!I) return;
    var s = I.state();
    if (s.chip && s.q !== this.st.q.trim()) I.hide();
  };
  P.setTab = function(t){
    var p = S.prefix(this.st.q);
    if (p && p.tab !== t && !stayExact(p, t)){ this.st.q = S.unprefix(this.st.q); this.inp.value = this.st.q; }
    this.st.tab = t; this.st.moved = false; this.st.via = null; this.st.over = {};
    this.kick();
  };
  P.setInc = function(on){
    this.st.inc = !!on;
    this.toast(on ? '사본까지 찾는다' : '사본은 뺀다');
    this.kick(true);
  };
  /* 거르기 칸 하나 — 서버가 색인 안에서 다시 찾는다(상위 50 안에서 숨기면 결과가 빠진다). 고른 것은 기억한다 */
  P.setFilt = function(f, on){
    var st = this.st, over = st.over || {};
    /* 지금 보이는 탭의 칸만 보이던 그대로 기억으로 접는다 — 접두(`?`)로 다른 탭을 보는 중이면 덧씌운 이름 칸은 그대로 둔다 */
    (filtRows(this.effTab(), this.docNote()) || []).forEach(function(x){
      if (x[0] in over){ st.filt[x[0]] = over[x[0]]; delete over[x[0]]; }
    });
    st.over = over;
    st.filt[f] = !!on; st.moved = false;
    this.keep(); this.kick(true);
  };
  /* 본문 손잡이 하나(Alt+C·W·X) — 켜기·끄기, 바로 다시 찾는다 */
  P.setOpt = function(o){
    var bo = this.st.bo;
    bo[o] = !bo[o];
    this.toast(BO_WORD[o] + (bo[o] ? ' 켬' : ' 끔'));
    ss('sw.bo', bo); this.kick(true);
  };
  P.clearOpts = function(){
    this.st.bo = boFrom({}); ss('sw.bo', this.st.bo);
    this.toast('단추를 껐다'); this.kick(true);
  };
  P.keep = function(){ ls('sw.opts', {filt: this.st.filt}); };
  /* 경로 칸(이슈 #1720) — 「경로 고치기」 는 칸에 커서를 두고 글을 고른다, 「경로 풀고 찾기」 는 비우고 같은 탭에서 다시 찾는다 */
  P.pathFocus = function(){
    if (isPhone()){ this.filterSheet(true); return; }
    this.pathIn.focus(); this.pathIn.select();
  };
  P.setPath = function(g){
    this.st.path = g; this.pathIn.value = g; this.keepPath(); this.kick(true);
    var sp = document.querySelector('#sw-sheet .sw-spath');
    if (sp) sp.value = g;
    if (!isPhone()) this.inp.focus();
  };
  P.keepPath = function(){ if (this.mode === 'win') ss('sw.path', this.st.path); else this.urlSync(); };
  /* 커서 자리 표시(D23) — 경로 칸에 커서가 있는 동안 종류 줄 밑 도움 한 줄과 바닥 줄 「Esc 검색 칸으로」 */
  P.pathFocusMark = function(on){
    this.pathFocused = on;
    var h = this.root.querySelector('.sw-pathhelp');
    if (h) h.hidden = !on || isPhone();
    this.foot();
  };
  /* 지금 보이는 거르기 — 기억(filt) 위에 종류 바로 열기가 잠시 덧씌운 칸(over). 기억에는 filt 만 남는다 */
  P.filtNow = function(){
    var st = this.st, o = {};
    Object.keys(st.filt || {}).forEach(function(k){ o[k] = st.filt[k]; });
    Object.keys(st.over || {}).forEach(function(k){ o[k] = st.over[k]; });
    return o;
  };
  /* 지금 탭에서 끈 거르기 칸 열쇠(서버 `x=`) */
  P.dropKeys = function(tab){
    var f = this.filtNow(), rows = filtRows(tab, this.docNote()) || [];
    var out = rows.filter(function(x){ return f[x[0]] === false; }).map(function(x){ return x[0].replace(/^all:/, ''); });
    /* 끈 매뉴얼 브랜드는 문서 조각의 note 가 오기 전(새 질의의 첫 요청)에도 싣는다 — 칸 목록은 note 가 정하지만 기억은 열쇠다 */
    if (tab === 'doc') Object.keys(f).forEach(function(k){ if (k.indexOf('brand:') === 0 && f[k] === false && out.indexOf(k) < 0) out.push(k); });
    return out;
  };
  /* 문서 조각의 note(`searchstream._doc` — 색인에 있는 묶음 `groups`, 매뉴얼 브랜드 `brands`). 아직 안 왔으면 null */
  P.docNote = function(){
    var c = this.v && this.v.contrib && this.v.contrib.doc;
    return (c && c.note) || null;
  };
  /* 단추가 이 탭에 닿고 켜졌나 — 동작 탭은 메뉴를 고르는 줄이라 단추가 없다 */
  P.optsOn = function(tab){
    var b = this.st.bo;
    return (tab || this.effTab()) !== 'act' && !!(b.c || b.w || b.re);
  };
  P.l0arrived = function(){
    if (!this.isLive()) return;
    if (this.top === null) this.top = L0 && !this.st.moved ? topPc() : false;      /* 자료보다 먼저 연 창 — 아직 고른 줄이 없었으니(판정 F-3) 지금 정한다 */
    this.rebuild();
  };
  /* 붙을 PC 의 새 소식 — 고정한 행과 펼친 묶음을 두고 줄만 고친다. 고른 줄도 그대로다 */
  P.renew = function(){
    if (!this.isLive()) return;
    var o = this.v;
    this.view();
    if (o){ this.v.pin = o.pin; this.v.open = o.open; }
    var seen = this.seen, was = seen && seen.keep;
    if (seen) seen.keep = true;
    this.render();
    if (seen && this.st.q.trim()) seen.keep = was;          /* 친 말의 결과는 아직 오는 중일 수 있다 — 그것이 오면 첫 줄을 고르는 것은 그대로다 */
  };
  P.isLive = function(){ return this.mode === 'page' || (layer && !layer.hidden && cur === this); };

  /* 새 질의 — 앞 요청을 끊고 새 gen 으로 0층부터 그린 뒤 흘려보내기를 받는다 */
  P.kick = function(keepToast, opening){
    var st = this.st, me = this, q = st.q.trim(), tab = this.effTab();
    if (!keepToast) this.toast('');
    if (!opening){ this.pfDrop(); st.pick = null; }
    if (q !== this.pfQ){ this.pfQ = q; st.pfLim = PF_PAGE; }
    if (this.ctl) this.ctl.abort();
    clearInterval(this.timer);
    this.gen += 1;
    var scoped = this.pathOn(tab), pg = tab === 'page', here = this.hereOn(tab);
    this.done = pg ? !here : !q && !scoped; this.stopped = null; this.lost = this.ended = false; this.t0 = this.heard = Date.now();
    this.pinOn = false; this.zero = null; this.announced = false;
    this.saved();
    this.rebuild();
    /* 「화면 안」은 서버를 부르지 않는다 — 지금 화면 글만 찾는다(판단 14). 이슈 목록에서 연 창만 그 목록의 이슈를 묻는다(이슈 #20646) */
    if (pg && !here){ this.root.removeAttribute('data-busy'); this.root.setAttribute('data-done', '1'); return; }
    if (!q && !scoped) return;               /* 빈 질의 + 경로는 경로 조각만 받는다 — 최근 연 것을 경로로 거른다(D21) */
    var gen = this.gen, ctl = this.ctl = new AbortController(), rd = S.ndjson();
    var ps = this.params(q, tab, gen, this.cid, st.inc);
    if (here) this.hereParams(ps);
    var u = WDB + '/search/stream?' + ps;
    this.root.setAttribute('data-busy', '1'); this.root.removeAttribute('data-done');
    this.timer = setInterval(function(){ me.tick(gen); }, TICK_MS);
    fetch(u, {cache: 'no-store', credentials: 'same-origin', signal: ctl.signal}).then(function(res){
      if (res.status === 204 || !res.body){ return; }
      var reader = res.body.getReader(), dec = new TextDecoder();
      function pump(){
        return reader.read().then(function(x){
          if (gen !== me.gen || me.done) return;                  /* 그만둔 뒤 늦게 풀린 조각은 버린다 */
          me.heard = Date.now();
          /* 끝 표시 없이 닫힌 응답은 중간에 끊긴 것이다(콘솔이 다시 떴다) — 다 찾은 것으로 치지 않는다 */
          if (x.done){ me.take(rd.end(), gen); me.lost = !me.ended; me.finish(gen); return; }
          me.take(rd.push(dec.decode(x.value, {stream: true})), gen);
          if (me.ended){ me.finish(gen); reader.cancel().catch(function(){}); return; }   /* 끝 표시가 왔다 — 프록시가 연결을 안 닫아도 다 찾은 것이다 */
          return pump();
        });
      }
      return pump();
    }).catch(function(){
      if (gen !== me.gen || me.done || ctl.signal.aborted) return;   /* 우리가 끊은 것(새 질의·닫기·그만)은 끊김이 아니다 */
      me.lost = !me.ended; me.finish(gen);      /* 끝 표시 뒤의 닫기 오류는 끊김이 아니다 */
    });
  };
  /* 흘려보내기 요청 인자 — 끈 거르기 칸(`x`)과, 동작 탭 밖이면 손잡이(`c`·`w`·`mode`)·경로(`g`) — 이름은 /code 와 같다 */
  P.params = function(q, tab, gen, cid, inc){
    var p = {q: q, tab: tab, gen: String(gen), cid: cid, inc: inc ? '1' : '0'}, x = this.dropKeys(tab), g = (this.st.path || '').trim();
    if (x.length) p.x = x.join(',');
    if (tab !== 'act') this.boParams(p);
    /* 경로는 동작 탭 밖 모든 탭에 닿는다(이슈 #1720 D4) — 서버가 색인 안에서 거르고 경로 없는 갈래를 띄우지 않는다 */
    if (tab !== 'act' && g) p.g = g;
    return new URLSearchParams(p);
  };
  /* 창을 연 목록(이슈 #20646) — 그 화면이 건 손잡이 `_wfHere`(web/issuefind.js). 다른 화면과 페이지 꼴이면 null */
  P.hereList = function(){ return (this.mode === 'win' && window._wfHere) || null; };
  /* 그 목록의 이슈를 이 탭에서 묻나 — 「전체」 띠와 「화면 안」 탭뿐이다. 접두는 다른 범위를 고른 것이고, 경로가 켜진 「전체」 에는 이슈가 없다 */
  P.hereOn = function(tab){
    var H = this.hereList(), q = this.st.q.trim(), p = S.prefix(q);
    return !!H && !!q && !(p && !p.exact) && (tab === 'page' || (tab === 'all' && !this.pathOn(tab))) && H.finds(q);
  };
  P.hereParams = function(ps){
    var H = this.hereList(), repo = H.repo();
    ps.set('here', 'issues');
    if (H.asked()) ps.set('asked', '1');
    if (repo) ps.set('repo', repo);
  };
  /* 「/code 에서 이어보기」 — 지금 질의·손잡이·경로를 다 싣고 `/search/code` 로 간다. 거기서 서버가 `/code` 주소를 짓는다
     (경로 칸 → rg glob 규칙이 서버에만 있다, `search.continue_href`). 행이 아니라 고르기(↑↓)에 들지 않는다 */
  P.contHTML = function(q){
    var p = this.boParams({q: q}), g = (this.st.path || '').trim();
    if (g) p.g = g;
    return '<p class="sw-legend sw-cont" role="presentation"><a href="' + esc(WDB + '/search/code?' + new URLSearchParams(p)) + '">/code 에서 이어보기</a></p>';
  };
  /* 본문 손잡이 → 주소 인자(이름과 값은 /code 와 같다). 흘려보내기 요청·페이지 주소·「/code 에서 이어보기」가 이 한 곳을 쓴다 */
  P.boParams = function(p){
    var b = this.st.bo;
    p.c = b.c ? 's' : 'i';
    if (b.w) p.w = '1';
    if (b.re) p.mode = 're';
    return p;
  };
  /* 경로가 이 탭에 닿나 — 동작 탭은 경로와 무관하다 */
  P.pathOn = function(tab){ var t = tab || this.effTab(); return t !== 'act' && t !== 'page' && !!(this.st.path || '').trim(); };
  /* 지난 질의·탭 기억(결정 19) — 「화면 안」은 기억하지 않는다(2.3 Q4: 칩 가운데 단추만 그 탭으로 다시 연다) */
  P.saved = function(){ if (this.mode === 'win') ss('sw.last', {q: this.st.q, tab: this.st.tab === 'page' ? 'all' : this.st.tab}); else this.urlSync(); };
  P.urlSync = function(){
    var p = {q: this.st.q, tab: this.st.tab};
    if ((this.st.path || '').trim()) p.g = this.st.path.trim();          /* 페이지 꼴은 주소에 경로를 남긴다(D32) */
    /* 동작 탭 밖은 손잡이도 남긴다(UX 결정 41·42, 이슈 #20137·#20646) — 흘려보내기 요청과 같은 값(`params`). `c` 는 늘 싣는다: 셋이
       다 꺼진 주소도 받는 쪽 기억이 아니라 주소가 정하게(mountPage 의 urlBo) */
    if (this.st.tab !== 'act') this.boParams(p);
    try { history.replaceState(history.state, '', location.pathname + '?' + new URLSearchParams(p)); } catch (_) {}
  };

  /* 0층 행 + 지금까지 온 조각으로 보기를 새로 짓는다(질의·거르기·「그대로 찾기」가 바뀔 때) */
  P.rebuild = function(){ this.view(); this.render(); };
  /* 보기만 짓는다 — 그리지 않는다(`take` 는 다음 그림 차례에 모아 그린다) */
  P.view = function(){
    var st = this.st, tab = this.effTab();
    var scoped = this.pathOn(tab), pg = tab === 'page';
    var v = S.newView({q: st.q.trim(), tab: tab, gen: this.gen, picks: scoped || pg || this.optsOn(tab) ? [] : L0 && L0.picks,
                       seed: pg || this.optsOn(tab) ? [] : S.layer0Rows(L0, st.q, tab, this.acts.concat(newIssueRow()), scoped)});   /* 0층은 단추를 모른다 */
    var old = this.v;
    this.v = v;
    if (old && old.gen === this.gen) (this.chunks || []).forEach(function(c){ this.add(c); }, this);
    else this.chunks = [];
  };
  P.take = function(chunks, gen){
    var me = this, redo = false;
    chunks.forEach(function(ch){
      if (ch.gen != null && String(ch.gen) !== String(gen)) return;
      if (ch.contrib === END_C){ me.ended = true; return; }      /* 행이 아니라 표시다 — 조각에 넣지 않는다 */
      var i = me.chunks.findIndex(function(c){ return c.contrib === ch.contrib; });
      if (i >= 0){ me.chunks[i] = ch; redo = true; } else { me.chunks.push(ch); if (!redo) me.add(ch); }
    });
    if (redo){                                   /* 끝 조각이 먼저 온 조각을 통째로 갈음한다 — 옛 등급과 지운 행이 남지 않게 */
      var o = this.v; this.view(); this.v.pin = o.pin; this.v.open = o.open;
    }
    this.schedule();
  };
  P.add = function(ch){
    var v = this.v, c = ch.contrib || '';
    v.gen = this.gen;
    if (c === 'here'){ S.addChunk(v, ch); return; }            /* 순위 행이 아니다 — 0층 행을 밀어내지 않는다 */
    if (c === 'name' && this.st.noAlt && ch.note && ch.note.kind === 'layout' && ch.note.primary){
      /* 「그대로 찾기」 — 바꾼 말의 행을 빼고 원 질의의 행(덧붙임 등급)만 남긴다 */
      ch = {contrib: c, gen: ch.gen, asof: ch.asof, done: ch.done, error: ch.error, note: null,
            items: (ch.items || []).filter(function(it){ return it.grade === ALT_GRADE; })
                     .map(function(it){ var o = {}; Object.keys(it).forEach(function(k){ o[k] = it[k]; }); o.grade = 4; return o; })};
    }
    /* 0층 행은 서버 행이 같은 키로 오면 비킨다 — 서버 등급·강조가 이긴다. 바로 가기 0층 행은 jump 조각이 대신한다 */
    /* 0층 행이 들고 있던 화면 쪽 손잡이(키 글자 `_hk`·`_kb`, 실행 `_run`·`_act`)는 서버 행에 옮겨 붙인다 — 「이슈」 화면 행의
       「단축키 g …」 가 이름 조각이 오는 순간 사라지던 것(결정 이력 58) */
    var keep = {};
    (ch.items || []).forEach(function(it){
      var h = v.rows[it.key];
      if (h && h._c === 'layer0'){
        keep[it.key] = {_hk: h._hk, _kb: h._kb, _run: h._run, _act: h._act};
        delete v.rows[it.key];
      }
    });
    if (c === 'jump') delete v.rows['jump:l0'];
    S.addChunk(v, ch);
    Object.keys(keep).forEach(function(k){
      var r = v.rows[k];
      if (r) Object.keys(keep[k]).forEach(function(f){ if (keep[k][f] != null && r[f] == null) r[f] = keep[k][f]; });
    });
    if (FIRST.every(function(f){ return v.contrib[f] && v.contrib[f].done; })) this.pinOn = true;
  };
  P.schedule = function(){
    var me = this;
    if (this.raf) return;
    this.raf = (window.requestAnimationFrame || setTimeout)(function(){ me.raf = 0; me.render(); });
  };
  P.finish = function(gen){
    if (gen !== this.gen) return;
    clearInterval(this.timer);
    this.done = true; this.pinOn = true;
    this.root.removeAttribute('data-busy');
    this.render();
    this.root.setAttribute('data-done', '1');
  };
  P.pending = function(cs){
    var v = this.v;
    return !this.done && cs.some(function(c){ return !(v.contrib[c] && v.contrib[c].done); });
  };

  /* 끝까지 찾기(이슈 #20646) — 시간이 됐다고 화면이 끊지 않는다. 0.5초마다 조용한 연결만 끊고 「찾는 중」 글을 고친다(목록은
     다시 그리지 않는다) */
  P.tick = function(gen){
    if (gen !== this.gen || this.done) return;
    if (Date.now() - this.heard > SILENT_MS){ this.lost = !this.ended; this.ctl.abort(); this.finish(gen); return; }
    this.waitDraw();
    var t = this.groupWait();
    Array.prototype.forEach.call(this.list.querySelectorAll('.sw-gwait'), function(x){ x.textContent = t; });
  };
  /* 「그만 찾기」 — 요청을 끊고 온 데까지를 남긴다. 서버는 빈 줄 쓰기가 실패하는 것으로 알아 기여자를 세운다 */
  P.stop = function(){
    if (this.done) return;
    this.stopped = this.waitSec(); this.ctl.abort(); this.finish(this.gen);
  };
  P.waitSec = function(){ return Math.floor((Date.now() - this.t0) / 1000); };
  P.groupWait = function(){ return '찾는 중' + (Date.now() - this.t0 >= WAIT_SHOW_MS ? ' ' + this.waitSec() + '초' : ''); };
  /* 아직 끝 조각이 안 온 기여자 */
  P.waitLeft = function(){
    var v = this.v, q = this.st.q.trim(), tab = this.effTab();
    if (!q) return [];
    return S.expected({q: q, tab: tab, drop: this.dropKeys(tab), scope: this.pathOn(tab), team: isTeam(), opts: this.optsOn(tab), here: this.hereOn(tab)})
      .filter(function(c){ return !(v.contrib[c] && v.contrib[c].done); });
  };
  /* 안전 상한(2분)에 걸려 다 못 본 기여자 */
  P.capped = function(){
    var cs = this.v.contrib;
    return Object.keys(cs).filter(function(c){ return S.capHit(cs[c].error); });
  };
  /* 「찾는 중」 줄의 {단추, 글} — 없으면 null */
  P.waitState = function(){
    if (this.lost) return {act: 'retry', text: '연결이 끊겼다 — 온 데까지다'};
    if (this.stopped != null) return {act: 'resume', text: S.waitLine({sec: this.stopped, left: this.waitLeft(), stopped: true})};
    if (this.done || Date.now() - this.t0 < WAIT_SHOW_MS) return null;
    return {act: 'stop', text: S.waitLine({sec: this.waitSec(), left: this.waitLeft()})};
  };
  /* 글은 0.5초마다 바뀌지만 단추 셋은 미리 지어 두고 보임만 바꾼다 — 키보드 포커스가 안 떨어진다. 포커스를 든 단추가 사라지면
     새 단추로, 줄이 사라지면 검색 칸으로 옮긴다(폰은 옮기지 않는다 — 자판이 올라온다) */
  P.waitDraw = function(){
    var box = this.root.querySelector('.sw-wait'), o = this.waitState(), had = box.contains(document.activeElement), on = null;
    box.hidden = !o;
    if (o){
      var t = box.querySelector('.sw-wtxt');
      if (t.textContent !== o.text) t.textContent = o.text;
      Array.prototype.forEach.call(box.querySelectorAll('button'), function(b){
        b.hidden = b.getAttribute('data-act') !== o.act;
        if (!b.hidden) on = b;
      });
    }
    if (!had) return;
    if (on){ if (document.activeElement !== on) on.focus({preventScroll: true}); }
    else if (!isPhone()) this.inp.focus({preventScroll: true});
  };

  /* 거르기(결정 57, 이슈 #1449) — 탭별 칸. 끈 칸은 서버가 색인 안에서 뺀다(`searchstream.DROP_KEYS` 와 같은 열쇠). 전체
     탭은 섞을 종류다(IntelliJ 전체 탭 깔때기) — 열쇠가 다른 탭과 겹치지 않게 `all:` 을 붙여 기억한다 */
  var FILT = {
    all: [['all:issue', '이슈'], ['all:file', '파일'], ['all:name', '코드 이름'], ['all:body', '본문'], ['all:rec', '기록'], ['all:doc', '문서'], ['all:talk', '대화'], ['all:act', '동작'], ['all:branch', '브랜치·워크트리']],
    name: [['type', '타입'], ['method', '메서드'], ['func', '함수'], ['screen', '화면'], ['table', 'DB 테이블'], ['config', '설정 키']],
    rec: [['report', '리포트'], ['project', '프로젝트'], ['plugin', '회의록·메모']],
    file: [['edge', 'edge'], ['claude-home', 'claude-home'], ['watchdog', 'watchdog'], ['place', '저장소 밖 자리'], ['branch', '브랜치·워크트리']],
    doc: [['guide', '안내서'], ['manual', '매뉴얼'], ['ops', '운영 문서'], ['canon', '정본'], ['record', '감사 기록'], ['unsorted', '분류 안 됨']]
  };
  /* 이 콘솔이 쓰는 탭의 거르기 칸 — 팀 콘솔은 「브랜치·워크트리」 칸이 없다(#1722 B27). 문서 탭은 문서 조각의 note 를 받아
     색인에 있는 묶음만(「분류 안 됨」은 그 묶음이 있을 때만, 결정 35) 세우고 매뉴얼 브랜드 칸 `brand:<키>` 를 잇는다(#2203) */
  function filtRows(tab, note){
    var rows = FILT[tab];
    if (tab === 'doc' && note){
      var gs = note.groups || [];
      return rows.filter(function(x){ return gs.indexOf(x[0]) >= 0; })
        .concat((note.brands || []).map(function(b){ return ['brand:' + b.key, b.label || b.key]; }));
    }
    if (!rows || !isTeam()) return rows;
    return rows.filter(function(x){ return x[0] !== 'branch' && x[0] !== 'all:branch'; });
  }
  /* 본문 손잡이(이슈 #1449, UX 결정 57) — [열쇠, 아이콘, 이름, 키] */
  var BO = [['c', 'match_case', '대소문자 구분', 'Alt+C'], ['w', 'match_word', '낱말 단위', 'Alt+W'], ['re', 'regular_expression', '정규식', 'Alt+X']];
  var BO_WORD = {c: '대소문자 구분', w: '낱말 단위', re: '정규식'};
  var PATH_ERR = /^경로 말을 읽지 못했다/;                     /* `codecache.PATH_ERROR` */
  /* 경로 칸 글(시안 15.3) */
  var PATH_TITLE = '경로 (Alt+K) — 폴더 이름 앞부분만 쳐도 그 밑 전부';
  var PATH_HELP = '폴더 이름 앞부분만 쳐도 그 밑 전부 · / 를 섞으면 그 폴더 차례 · 쉼표로 여럿 · ! 로 빼기 · / 로 시작하면 저장소 맨 위부터 · 대소문자 안 가림';
  var PATH_SHEET_HELP = '폴더 이름 앞부분만 쳐도 그 밑 전부 · 쉼표로 여럿 · ! 로 빼기';
  /* 경로 칸에서 검색 칸으로 가며 그 일을 하는 키(D22) — 고른 행 옮기기·종류 바꾸기·열기 */
  var PATH_PASS = {move: 1, first: 1, last: 1, tab: 1, open: 1, newtab: 1, copy: 1, talk: 1};
  /* 서버 행은 색인 안에서 걸러져 온다. 0층(이 화면의 동작·L0 이슈·최근 연 것)과 고른 행은 화면에서 생기니
     같은 열쇠로 여기서 뺀다(이슈 #1449 리뷰) */
  P.passes = function(r){
    var tab = this.effTab(), drop = this.dropKeys(tab), k;
    if (!drop.length) return true;
    /* 「브랜치·워크트리」(#1722 B22) — 줄 행·자리 단 파일 행(`bf:`)·안 본 곳 행. `repoOf` 는 `bf:` 를 모른다 — `places` 로 가른다 */
    var placed = r.kind === 'branch' || !!(r.places && r.places.length) || !!r._skip;
    if ((tab === 'all' || tab === 'file') && placed && drop.indexOf('branch') >= 0) return false;
    if (tab === 'file' && placed) return true;
    if (tab === 'file'){ k = repoOf(r.key); k = k === 'edge' || k === 'claude-home' || k === 'watchdog' ? k : 'place'; }
    else if (tab === 'name' || tab === 'rec'){ k = String(r.kind || ''); if (k.indexOf('plugin:') === 0) k = 'plugin'; }
    else if (tab === 'all') k = S.tabOf(r);
    else return true;
    return drop.indexOf(k) < 0;
  };
  P.filtersHTML = function(){
    var tab = this.effTab(), f = this.filtNow(), rows = filtRows(tab, this.docNote());
    if (!rows) return '<span class="sw-meta">' + (tab === 'body' ? '본문은 검색 칸 오른쪽 손잡이로 좁힌다 — 대소문자 Alt+C · 낱말 Alt+W · 정규식 Alt+X' : '이 종류는 필터 칸이 없다') + '</span>';
    return rows.map(function(x){ return '<label><input type="checkbox" data-f="' + x[0] + '"' + (f[x[0]] === false ? '' : ' checked') + '> ' + esc(x[1]) + '</label>'; }).join('');
  };

  /* ── 그리기 ── */
  P.locHTML = function(r, band){
    var k = r.kind, q = this.st.q, bits = [], key = String(r.key || '');
    if (S.classOf(k) === 'doc') return this.docLocHTML(r, band);
    if (r._c === 'issue') return issueLoc(r.loc, q);
    if (band === 'body'){
      var w = k === 'code' ? (r.tail ? tail3(r.tail + '/x') + ' · ' : '') : S.kindWord(r) + ' 본문 · ';
      return esc(w) + snip(r.loc, q);
    }
    if (band === 'talk') return (r.tail ? esc(r.tail) + ' · ' : '') + snip(r.loc, q);
    var st = r.stale ? '<span class="sw-stale">' + icon('warning_amber') + '옛 색인</span> · ' : '';
    bits.push(S.kindWord(r));
    if (k === 'method'){ var stem = String(r.loc || '').split('/').pop().replace(/\.[^.]+$/, ''); if (stem) bits.push(stem); }
    var repo = repoOf(key) || (r.places && r.places.length ? 'edge' : '');
    if (repo) bits.push(repo);
    if (r._rq || r._goall || r._gotab) return '';
    if (r._pc) return esc(r.loc);
    if (r.src === 'customers') return esc(r.loc || '').replace(/안 끝났다 \d+/, '<b class="sw-need">$&</b>').replace(/끝났는지 모름 \d+/, '<b>$&</b>');
    if (r.src) return esc(r.loc || '');                     /* 화면 목록 행 — 보조 글이 화면 이름으로 시작한다(#20485 판단 33) */
    if (r._act) return esc(bits.concat(r.tail ? [r.tail] : []).join(' · '));   /* 「이 행」·「이 화면」 동작의 키 글자(옛 팔레트 오른쪽 kbd) */
    if (r._recent) return esc(bits.concat(r.href && k !== 'file' && S.classOf(k) !== 'name' ? [] : [tail3(String(r.key || '').replace(/^[a-z]:[^:]*:/, ''))]).filter(Boolean).join(' · '));
    if (k === 'act'){
      if (r.tail) bits.push(r.tail);
      bits.push(r.loc || r.href || '');
      if (r._hk) bits.push('단축키 ' + hk(r._hk));
      if (r._kb) bits.push('단축키 ' + r._kb);
    } else if (S.classOf(k) === 'rec'){
      /* 기록 행은 상태·소속만(결정 10) — 제목에서 맞은 본문 색인 행의 발췌는 미리보기 몫 */
      var lc = r._c === 'text' ? '' : String(r.loc || '').replace(/^#\d+(?: · )?/, '');
      if (lc) bits.push(lc);
      if (r.tail) bits.push(r.tail);
    } else {
      if (r.loc && (k === 'file' || S.classOf(k) === 'name')) bits.push(tail3(r.loc) || '');
      else if (r.loc) bits.push(r.loc);
      if (r.tail && !r.stale) bits.push(r.tail);
    }
    if (r.copies && !/사본/.test(r.tail || '')) bits.push('사본 ' + r.copies + '곳 더');
    return st + esc(bits.filter(Boolean).join(' · '));
  };
  /* 문서 행의 위치 칸(#2203 결정 15, 설계 6.3) — 위쪽 목록은 「종류 낱말 · (매뉴얼이면 브랜드들 ·) 문서 제목(› 윗 절)」, 본문
     묶음은 「종류 낱말 · 문서 제목 · 발췌」. 문서 행 아래에 펼친 절은 본문으로 맞아도 위쪽 목록에 서니 발췌(등급 2 이상의 loc)를 잇는다 */
  P.docLocHTML = function(r, band){
    var d = r.doc || {}, q = this.st.q, w = S.kindWord(r), t = d.title || '';
    if (band === 'body') return esc([w, t].filter(Boolean).join(' · ') + ' · ') + snip(r.loc, q);
    var bits = [w];
    if (d.brands && d.brands.length) bits.push(d.brands.map(function(b){ return b.label || b.key; }).join('·'));
    if (t && t !== r.title) bits.push(t + (d.parent ? ' › ' + d.parent : ''));
    else if (d.parent) bits.push(d.parent);
    var h = esc(bits.filter(Boolean).join(' · '));
    return r._c === 'doc' && r.loc && (r.grade || 0) >= 2 ? h + ' · ' + snip(r.loc, q) : h;   /* 이름 조각의 loc 는 종류 낱말이다 */
  };
  /* 이슈 탭의 행(#20646) — 둘째 칸은 맞은 자리다. 어디서 맞았는지 말하는 머리 낱말은 발췌 앞에 늘 남긴다 */
  function issueLoc(loc, q){
    var m = /^((?:본문|기록|내 글|결정 답) · )([\s\S]*)$/.exec(String(loc || ''));
    return m ? esc(m[1]) + snip(m[2], q) : snip(loc, q);
  }
  function issueNo(r){
    var m = /^i:(\d+)$/.exec(String(r.key || ''));
    return [m ? '#' + m[1] : '', r.tail || ''].filter(Boolean).join(' · ');
  }
  P.tailText = function(r, band){
    var key = String(r.key || ''), m;
    if (r._rq) return '';
    if (r._c === 'issue') return issueNo(r);
    if (S.classOf(r.kind) === 'doc') return r.tail || '';         // 문서 행은 「절 N」(결정 15), 절 행은 빈칸
    if (r._recent) return S.timeLabel(r.when);
    if (r._id8) return r._id8 + (r.when ? ' · ' + S.timeLabel(r.when) : '');
    if (r.line && (S.classOf(r.kind) === 'name' || r.kind === 'code' || r.kind === 'file')) return ':' + r.line;
    if ((m = /^i:(\d+)$/.exec(key)) && band === 'top') return '#' + m[1];
    if (r.when && (band !== 'top' || S.classOf(r.kind) === 'rec')) return S.timeLabel(r.when);
    return '';
  };
  /* 본문 묶음 머리의 코드 안내(이슈 #1720 ①③, `S.codeNote`) */
  /* `nb` — 아래 「브랜치·워크트리」 묶음의 줄 수. 승인 글귀 「코드에는 없음」 은 그대로 두고 뒤에 잇는다(#1722 B29) */
  P.codeNoteHTML = function(cn, nb){
    var t = cn.kind === 'none' ? '코드에는 없음'
          : cn.kind === 'loose' ? '코드에 정확히 맞는 줄은 없다 — 낱말이 모두 든 줄'
          : '코드는 끝 문장부호를 떼고 「' + cn.to + '」 로 찾았다';
    if (cn.kind === 'none' && nb) t += ' ' + S.branchNote(nb, isPhone());
    return ' <span class="sw-n sw-cnote" data-cnote="' + esc(cn.kind) + '">· ' + esc(t) + '</span>';
  };
  P.rowHTML = function(r, i, band){
    if (r._skip) return this.skipHTML(r, i);
    /* 전체 탭에서 위로 올라온 구 행(이슈 #1720 ②)은 위쪽 목록의 꼴(굵은 이름)이되 발췌·꼬리는 제 묶음의 꼴로 그린다 —
       코드 줄·본문 발췌에서 질의가 굵게 보여야 「정확히 맞은 줄」 이 눈에 든다 */
    var lb = band === 'top' && r.phrase && r._band && r._band !== 'top' ? r._band : band;
    var nm = band === 'top' ? bold(r.title, S.hlUtf16(r.title, r.hl)) : esc(r.title);
    var loc = this.locHTML(r, lb), tl = esc(this.tailText(r, lb)), code = r.kind === 'code' || r.kind === 'branch';
    var ps = r.places && r.places.length ? r.places : null, dup = ps && r._dup ? r._dup : null;
    if (code){
      /* 코드 줄 행(이슈 #1720 D26) — 이름 칸은 파일 이름 + 흐린 「:줄」, 발췌 칸은 맞은 줄, 꼬리 칸은 폴더 끝(목록이 좁으면 감춘다).
         브랜치·워크트리 줄(#1722)도 같은 꼴에 자리 칩을 단다 */
      var p = String(r.tail || r.title || '').replace(/:\d+$/, '');
      nm = esc(p.split('/').pop()) + (r.line ? '<span class="sw-lnum">:' + r.line + '</span>' : '');
      loc = snip(r.loc, this.st.q);
      tl = esc(S.folderTail(r.tail || ''));
      if (dup) tl = esc(dup);
    }
    /* 폰은 꼬리 칸이 없다 — 이슈 행의 번호와 상태를 둘째 줄 앞에 단다(#20646) */
    if (r._c === 'issue') loc = '<span class="sw-pho">' + esc(issueNo(r)) + (loc ? ' · ' : '') + '</span>' + loc;
    /* 자리 칩(#1722 B3·B4·B25) — 데스크톱은 이름 칸 뒤, 폰은 둘째 줄 맨 앞(.sw-l2). 같은 묶음에 같은 파일 이름이 있으면 갈리는
       폴더를 꼬리(폰은 이름 뒤 .sw-dupdir)에 늘 보인다 */
    var txt = ps
      ? '<span class="sw-l1"><span class="sw-nm">' + nm + '</span>' + (dup ? '<span class="sw-dupdir"> · ' + esc(dup) + '</span>' : '') + '</span>' +
        '<span class="sw-l2">' + chipHTML(ps) + '<span class="sw-loc">' + loc + '</span></span>'
      : '<span class="sw-nm">' + nm + '</span><span class="sw-loc">' + loc + '</span>';
    return '<div class="sw-row' + (r.danger ? ' sw-danger' : '') + (r._rq ? ' sw-rq' : '') + (band !== 'top' ? ' sw-lo' : '') + (code ? ' sw-code' : '') +
      (ps ? ' sw-hasplace' : '') + (dup ? ' sw-dupname' : '') + (r._c === 'issue' && r.loc ? ' sw-iss' : '') + '" role="option" id="' + this.root.id + '-o' + i + '" data-i="' + i + '" aria-selected="false">' +
      '<span class="sw-ic">' + icon(S.kindIcon(r)) + '</span><span class="sw-txt">' + txt + '</span>' +
      '<span class="sw-tail"' + (code && r.tail ? ' title="' + esc(r.tail) + '"' : '') + '>' + tl + '</span>' +
      '<button class="sw-ib sw-mb" type="button" tabindex="-1" aria-label="미리보기와 열기 방법" title="미리보기와 열기 방법" data-mb="' + i + '">' + icon('more_horiz') + '</button></div>';
  };
  /* 안 본 곳 행(#1722 B14·B16·B36·B41) — 접힌 행(`head`, 펼친다)과 펼친 행(코드 화면·워크트리 화면을 연다) */
  P.skipHTML = function(r, i){
    var head = r._skip === 'head', pho = r.files != null ? '<span class="sw-pho">변경 파일 ' + esc(r.tail.replace(/개$/, '')) + '개 · </span>' : '';
    return '<div class="sw-row sw-skiprow' + (head ? ' sw-more' : ' sw-lo') + '" role="option" id="' + this.root.id + '-o' + i + '" data-i="' + i + '" aria-selected="false" data-skip="' + r._skip + '">' +
      '<span class="sw-ic">' + icon(S.kindIcon(r)) + '</span><span class="sw-txt"><span class="sw-nm">' + esc(r.title) + '</span>' +
      '<span class="sw-loc">' + pho + esc(r.sub || '') + '</span></span><span class="sw-tail">' + esc(r.tail || '') + '</span>' +
      '<button class="sw-ib sw-mb" type="button" tabindex="-1" aria-label="미리보기와 열기 방법" title="미리보기와 열기 방법" data-mb="' + i + '">' + icon('more_horiz') + '</button></div>';
  };
  P.moreHTML = function(n, label, i){
    return '<div class="sw-row sw-more" role="option" id="' + this.root.id + '-o' + i + '" data-i="' + i + '" aria-selected="false">' +
      '<span class="sw-ic">' + icon('expand_more') + '</span><span class="sw-nm">' + esc((label ? label + ' ' : '') + n + '개 더 보기') + '</span></div>';
  };
  /* 조각 오류(이슈 #1720 D11·D12, 시안 15.4) — 곧 지나가는 상태(마감·짓는 중·색인이 아직 없음)는 경고 줄, 진짜 실패만 빨간
     상자다. 「더 있다」 는 여기서 그리지 않는다 — 묶음 머리 숫자의 「+」 다 */
  P.errHTML = function(c, info){
    var sp = S.splitErr(S.noBad(info.error)), h = '';
    sp.warn.forEach(function(w){
      /* 화면 목록을 다시 짓는 중(#20485 판단 40)은 걱정할 일이 아니라 안내 줄이다. 못 지은 것은 아래 경고 줄(판단 51) */
      if (/^색인을 다시 짓는 중/.test(w)){ h += '<div class="sw-note">' + icon('progress_activity') + '<span>' + esc(w) + '</span></div>'; return; }
      h += '<div class="sw-warnline">' + icon('warning_amber') + '<span>' + esc(w) + '</span></div>';
    });
    if (!sp.fail.length) return h;
    if (c === 'doc' || c === 'list') return h + '<div class="sw-err" role="alert">' + icon('report_problem') + '<span>' + esc(sp.fail.join(' · ')) +
      ' — 위 결과는 그대로다. <button class="sw-lnk" type="button" data-act="retry" data-keep-label="next">' + nextIc('retry') + '다시 찾기</button></span></div>';
    var alt = c === 'talk' || c === 'session' ? ['body', '본문에서 찾기'] : c === 'name' ? ['body', '본문에서 찾기'] : c === 'issue' ? ['all', '전체에서 찾기'] : ['name', '코드 이름에서 찾기'];
    return h + '<div class="sw-err" role="alert">' + icon('report_problem') + '<span>' + esc(sp.fail.join(' · ')) + ' — 위 결과는 그대로다. ' +
      '<button class="sw-lnk" type="button" data-act="to-tab" data-tab="' + alt[0] + '" data-keep-label="next">' + nextIc('to-tab') + alt[1] + '</button></span></div>';
  };
  /* 묶음 머리 숫자(D11) — 갈래가 「더 있다」 로 잘렸으면 숫자 뒤 「+」, 풀이는 title·aria-label */
  P.countHTML = function(n, cut){
    if (!n && !cut) return '';
    if (!cut) return ' <span class="sw-n">' + n + '</span>';
    /* 이 묶음 행이 모두 위쪽 목록(구 행)으로 올라가 0 이면 숫자 없이 「+」 만 — 「0개보다 많다」 는 거짓말이다 */
    var t = esc(n ? S.cutTitle(n) : '더 있다 — 낱말을 더 치면 좁혀진다');
    return ' <span class="sw-n sw-cut" title="' + t + '" aria-label="' + t + '">' + (n || '') + '+</span>';
  };
  /* 경로 말 오류 상자(D30) — 첫 줄은 사용자가 고칠 것, 둘째 줄은 rg 원문(흐린 글자) */
  P.pathErrHTML = function(e){
    var two = S.pathError(e);
    return '<div class="sw-err" role="alert">' + icon('report_problem') + '<span>' + esc(two[0]) +
      (two[1] ? '<span class="sw-orig">' + esc(two[1]) + '</span>' : '') + '</span></div>';
  };
  P.emptyHTML = function(flat){
    var h = '', me = this, tab = this.effTab(), i = 0;
    function add(r){ flat.push(r); h += me.rowHTML(r, i++, 'top'); }
    if (tab === 'act'){
      var groups = [['이 행', this.acts.filter(function(a){ return a._grp === '이 행'; })],
                    ['이 화면', this.acts.filter(function(a){ return a._grp === '이 화면'; })],
                    ['화면', screenRows(true)]];
      /* 방금 연 PC(`topPc`) — Ctrl+K, Enter 로 하던 셸에 돌아간다 */
      if (this.top){ h += '<div class="sw-grp" role="presentation">최근 연 것</div>'; add(recRow(this.top)); }
      groups.forEach(function(g){
        if (!g[1].length) return;
        h += '<div class="sw-grp" role="presentation">' + esc(g[0]) + '</div>';
        g[1].slice(0, g[0] === '화면' ? 40 : 8).forEach(add);
      });
      if (!L0) h += '<p class="sw-legend">' + (l0failed ? '화면·이슈 목록을 못 받았다 <button class="sw-btn" type="button" data-act="l0-retry" data-keep-label="next">' + nextIc('l0-retry') + '다시 받기</button>' : icon('progress_activity') + ' 화면 목록을 받는 중') + '</p>';
      return h;
    }
    var rec = ((L0 && L0.recent) || []).slice(0, 10), qs = ((L0 && L0.queries) || []).slice(0, 5);
    /* 빈 질의 + 경로(이슈 #1720 D21) — 최근 연 것을 경로 조각이 실은 키(서버가 경로로 잰 것)로 거른다. 찾은 말은 그대로 */
    var scoped = this.pathOn(tab), pi = scoped ? S.pathInfo(this.v) : null, inScope = null;
    if (scoped){
      var keep = {};
      ((pi && pi.recent) || []).forEach(function(k){ keep[k] = 1; });
      inScope = (L0 && L0.recent || []).filter(function(r){ return keep[r.key]; }).slice(0, 10);
      rec = [];
      if (!pi) h += '<p class="sw-legend">' + icon('progress_activity') + ' 경로 안의 최근 연 것을 찾는 중</p>';
      else if (pi.error) h += '';
      else if (!inScope.length) h += '<div class="sw-grp" role="presentation">최근 연 것 — 경로 안</div><p class="sw-legend">' + esc('경로 「' + pi.text + '」 안에서 최근 연 것이 없다') +
        ' <button class="sw-btn" type="button" data-act="path-clear" data-keep-label="next">' + nextIc('path-clear') + '경로 풀고 보기</button></p>';
      else {
        h += '<div class="sw-grp" role="presentation">최근 연 것 — 경로 안</div>';
        inScope.forEach(function(r){ add(recRow(r)); });
      }
    }
    if (rec.length){
      h += '<div class="sw-grp" role="presentation">최근 연 것</div>';
      rec.forEach(function(r){ add(recRow(r)); });
    }
    if (qs.length){
      h += '<div class="sw-grp" role="presentation">최근 찾은 말</div>';
      qs.forEach(function(q){ add({_rq: true, kind: 'rq', key: 'rq:' + q, title: q}); });
    }
    h += '<p class="sw-legend">접두로 종류를 고른다: <kbd>/</kbd> 경로 · <kbd>#이름</kbd> 코드 이름 · <kbd>#12</kbd> 이슈 번호 · ' +
         '<kbd>@</kbd> 화면 · <kbd>?</kbd> 기록 · <kbd>~</kbd> 대화 · <kbd>&gt;</kbd> 동작 · <kbd>"…"</kbd> 정확히 · <kbd>파일:줄</kbd><br>' +
         '<kbd>@Scheduled</kbd> 처럼 대문자로 시작하면 코드 본문의 애너테이션도 함께</p>';
    return h;
  };
  function hk(k){ var h = (window._keyActs || {}).hint || {}; return (h.go ? h.go + ' ' : '') + k; }
  function screenRows(empty){
    var cl = document.documentElement.classList, team = cl.contains('team') || cl.contains('mine'), out = [];
    ((L0 && L0.screens) || []).forEach(function(s){
      if (empty && team && !s.first) return;
      out.push({kind: 'act', key: 'a:' + s.path, title: s.name, href: s.path, loc: s.path, tail: s.group && s.group !== s.name ? s.group : null, _hk: s.key || null});
    });
    return out.concat(newIssueRow());
  }
  /* 「새 이슈」(n 의 동작) — 빈 「동작」 의 화면 묶음 끝에, 글을 치면 동작 갈래 행으로도 찾힌다(옛 팔레트 2c, 결정 이력 58) */
  function newIssueRow(){
    var ka = window._keyActs;
    return ka && ka.newIssue ? [{kind: 'act', key: 'a:#new', title: '새 이슈', _run: ka.newIssue, loc: /*app*/'/issues', _kb: (ka.hint || {}).newIssue || null}] : [];
  }

  /* ── 화면 안(이슈 #20007 판 2) — 띠 줄·탭 목록. 줄 글은 엔진이 그릴 줄만 짓는다(_inf.row, 지연) ── */
  /* 띠 줄(판단 5) — 아이콘 · 발췌(맞은 자리 앞 4자부터, 맞은 낱말 굵게) · 있는 곳(없으면 화면 이름) · 꼬리 차례 번호 */
  P.pfRowHTML = function(k, i, name){
    var x = window._inf.row(k) || {snip: '', where: ''};
    return '<div class="sw-row sw-pf" role="option" id="' + this.root.id + '-o' + i + '" data-i="' + i + '" aria-selected="false">' +
      '<span class="sw-ic">' + icon('find_in_page') + '</span><span class="sw-txt"><span class="sw-nm">' + x.snip + '</span>' +
      '<span class="sw-loc">' + esc(x.where || name) + '</span></span><span class="sw-tail">' + (k + 1) + '</span></div>';
  };
  /* 띠·탭 머리(판단 2, 2.4 M8) — 「화면 안  <이름> 화면에서 n곳」 */
  function pfHead(name, n){
    return '<div class="sw-grp" role="presentation" data-grp="page">화면 안 <span class="sw-n">' + esc(name + ' 화면에서 ' + n + '곳') + '</span></div>';
  }
  function pfLazy(){
    var z = window._inf.lazy();
    return z ? '<div class="sw-pffoot">' + esc('늦게 싣는 조각 ' + z + '개는 실린 뒤 다시 센다') + '</div>' : '';
  }
  /* 「전체」 맨 위 띠(판단 3·4) — 머리 + 앞 3줄 + n>3 이면 「모두 보기」. flat 에 싣고 그린 글을 돌려준다 */
  P.bandHTML = function(flat, n){
    var name = window._inf.name(), lim = Math.min(n, PF_BAND), h = pfHead(name, n);
    for (var k = 0; k < lim; k++){ h += this.pfRowHTML(k, flat.length, name); flat.push({_pf: k, key: 'pf:' + k}); }
    if (n > lim){
      var t = '화면 안 ' + n + '곳 모두 보기';
      h += '<div class="sw-row sw-more sw-pfall" role="option" id="' + this.root.id + '-o' + flat.length + '" data-i="' + flat.length + '" aria-selected="false">' +
           '<span class="sw-ic">' + icon('expand_more') + '</span><span class="sw-nm">' + esc(t) + '</span></div>';
      flat.push({_pfall: true, key: 'pfall', title: t});
    }
    return h;
  };
  /* 지금 목록의 이슈(이슈 #20646 3절) — 머리 + 앞 lim 줄 + 끝 줄. 「전체」 띠와 「화면 안」 탭이 함께 쓴다. 못 받았으면(`note` 없음) 아무것도 안
     그린다 — 0건이라 말하지 않는다. 단추가 켜지면 원문 그대로 맞춘 수라 단추를 모르는 목록의 수와 다르다: 목록으로 보내지 않고 「화면 안」 탭에서
     더 본다 */
  P.hereHTML = function(flat, lim){
    var tab = this.effTab(), H = this.hereList(), h = this.v.here, me = this, opts = this.optsOn(tab);
    if (!this.hereOn(tab)) return '';
    /* 기다리는 줄과 오류는 묶음 머리로 세우지 않는다 — 바로 밑의 다른 결과가 이 목록의 것으로 읽힌다 */
    if (!h) return this.done ? '' : '<p class="sw-legend" data-here="wait">' + icon('progress_activity') + ' ' + esc(H.name) + '에서 찾는 중</p>';
    if (h.error) return this.hereErrHTML(H.name, h.error);
    if (h.n == null) return '';
    var n = h.n.toLocaleString('en-US'), rows = h.rows.slice(0, lim), last = null;
    var html = h.n ? '<div class="sw-grp" role="presentation" data-grp="here">' + esc('화면 안 — ' + H.name) + ' <span class="sw-n">' + n + '건</span></div>' : '';
    rows.forEach(function(r){ html += me.rowHTML(r, flat.length, 'top'); flat.push(r); });
    if (opts && h.n){
      if (tab === 'page' && h.n > rows.length) html += '<div class="sw-pffoot">' + esc('앞 ' + rows.length + '건만 보인다 — 낱말을 더 치면 좁혀진다') + '</div>';
      else if (tab !== 'page' && h.rows.length > rows.length && this.tabOrder()[0] === 'page') last = {_pfall: true, key: 'pfall', title: '「화면 안」 탭에서 더 보기'};
    } else if (!opts || !this.st.bo.re) last = {_herego: true, key: 'here:go', title: H.name + '에서 ' + (h.n ? n + '건' : '비슷한 이슈') + ' 보기'};
    if (last){
      html += '<div class="sw-row sw-more" role="option" id="' + this.root.id + '-o' + flat.length + '" data-i="' + flat.length + '" aria-selected="false">' +
              '<span class="sw-ic">' + icon(last._herego ? 'format_list_bulleted' : 'expand_more') + '</span><span class="sw-nm">' + esc(last.title) + '</span></div>';
      flat.push(last);
    }
    return html;
  };
  /* 그 목록을 못 읽었다 — 잘못 친 정규식은 위 안내 줄이 말한다 */
  P.hereErrHTML = function(name, e){
    var sp = S.splitErr(S.noBad(e)), h = sp.warn.map(function(w){
      return '<div class="sw-warnline">' + icon('warning_amber') + '<span>' + esc(name + ' — ' + w) + '</span></div>';
    }).join('');
    return !sp.fail.length ? h : h + '<div class="sw-err" role="alert">' + icon('report_problem') + '<span>' + esc(name + ' — ' + sp.fail.join(' · ')) +
      '. 아래 결과는 그대로다. <button class="sw-lnk" type="button" data-act="retry" data-keep-label="next">' + nextIc('retry') + '다시 찾기</button></span></div>';
  };
  /* 「전체」 맨 위 띠 — 이슈 목록에서 연 창은 그 목록의 이슈, 다른 화면은 화면 글이다(이슈 목록의 화면 글은 「화면 안」 탭 아래쪽에 있다) */
  P.topBand = function(flat, n){ return this.hereList() ? this.hereHTML(flat, S.HERE_BAND) : n > 0 ? this.bandHTML(flat, n) : ''; };
  /* 「화면 안」 탭의 수 — 화면 글과 목록 이슈의 합. 한쪽이라도 모르면 null(수를 안 단다). 다른 탭은 목록을 묻지 않으니 같은 물음의 지난 답을 쓴다 */
  P.pageCount = function(n){
    var H = this.hereList(), q = this.st.q.trim(), h = this.v.here, k;
    if (n == null || !H || !H.finds(q)) return n;
    k = JSON.stringify([q, this.st.bo, H.asked(), H.repo()]);
    if (h) this.hereMemo = {k: k, n: h.n};
    else if (this.done && this.hereOn(this.effTab())) return null;       /* 물었는데 못 받았다 — 지난 답을 지금 것이라 하지 않는다 */
    return this.hereMemo && this.hereMemo.k === k && this.hereMemo.n != null ? n + this.hereMemo.n : null;
  };
  /* 「화면 안」 탭(판단 14·15, 2.3 Q4) — 빈 낱말 안내 · 줄 100개씩 · 0건과 「전체에서 보기」 · 늦은 조각 줄 */
  P.pageHTML = function(flat, n){
    var q = this.st.q.trim(), top = this.hereHTML(flat, HERE_MAX), h = this.v.here;
    if (!q) return '<div class="sw-empty" data-pf="empty"><h3>' + (this.hereList() ? '이 목록의 이슈와 화면 글에서 찾는다' : '이 화면 글에서 찾는다') + '</h3><p>접힌 곳·말줄임 줄 안까지 찾는다. 머리·메뉴 글은 뺀다.</p></div>';
    /* 색인이 아직 다 안 지어졌다(창을 막 연 때) — 0건 상자를 잘못 띄우지 않는다. 다 지어지면 onRecount 가 다시 그린다 */
    if (n == null) return top + '<div class="sw-pffoot" data-pf="wait">화면 글을 읽는 중</div>';
    /* 목록에서 맞은 이슈가 있거나 아직 모르면 「없다」 는 화면 글만의 말이다 */
    if (!n && this.hereOn('page') && !(h && h.n === 0)) return top + '<div class="sw-pffoot" data-pf="none">화면 글에는 없다</div>' + pfLazy();
    if (!n) return top + '<div class="sw-empty" data-pf="zero"><h3>' + esc('「' + q + '」 — 이 화면에는 없다') + '</h3>' +
      '<p>머리·메뉴 글은 찾지 않는다. 관제소 전체에서 볼 수 있다.</p>' +
      '<button class="sw-btn sw-primary" type="button" data-act="to-tab" data-tab="all" data-keep-label="next">' + nextIc('to-tab') + '전체에서 보기</button></div>' + pfLazy();
    var name = window._inf.name(), lim = Math.min(n, this.st.pfLim || PF_PAGE), html = top + pfHead(name, n);
    for (var k = 0; k < lim; k++){ html += this.pfRowHTML(k, flat.length, name); flat.push({_pf: k, key: 'pf:' + k}); }
    if (n > lim){
      var t = (n - lim) + '곳 더 보기';
      html += '<div class="sw-row sw-more sw-pfmore" role="option" id="' + this.root.id + '-o' + flat.length + '" data-i="' + flat.length + '" aria-selected="false">' +
           '<span class="sw-ic">' + icon('expand_more') + '</span><span class="sw-nm">' + esc(t) + '</span></div>';
      flat.push({_pfmore: true, key: 'pfmore', title: t});
    }
    return html + pfLazy();
  };

  P.render = function(){
    var st = this.st, r = this.root, phone = isPhone(), v = this.v, me = this, tab = this.effTab();
    if (!v) return;
    r.classList.toggle('sw-phone', phone);
    r.querySelector('.sw-back').hidden = !phone || this.mode === 'page';
    r.querySelector('.sw-cls').hidden = phone || this.mode === 'page';
    r.querySelector('.sw-clr').hidden = !phone || !st.q;
    r.querySelector('.sw-pagebtn').hidden = this.mode === 'page';
    var pf = S.prefix(st.q), pc = r.querySelector('.sw-pchip:not(.sw-incchip)');
    pc.hidden = !pf; if (pf) pc.textContent = pf.label;
    r.querySelector('.sw-incchip').hidden = !st.inc;
    /* 화면 안 찾은 곳 수 — 접두면 다른 범위를 고른 것이라 세지 않는다(2.3 Q5). 색인은 창을 열 때 조각 나눠 짓는다(판단 46) —
       그리기는 기다리지 않는다(nowait): 다 안 지어졌으면 null 이라 띠도 탭 수도 없고, 다 지어지면 onRecount 가 다시 그린다.
       띠도 같은 단추를 받되(이슈 #20646) 정규식은 「화면 안」 탭에서만 돌린다 — 되짚기가 폭주하면 이 문서가 멎어 단추도 못 끈다 */
    var I = this.mode === 'win' ? window._inf : null, pfq = !!(I && st.q.trim() && !pf);
    var pfN = !pfq ? 0 : st.bo.re && tab !== 'page' ? null : I.find(st.q, st.bo, {nowait: true});
    var pageN = pfq ? this.pageCount(pfN) : null;
    var tabs = this.tabOrder().map(function(t){
      return '<button class="sw-tab" role="tab" type="button" data-tab="' + t + '" aria-selected="' + (t === tab) + '" tabindex="-1">' + esc(tabWord(t)) +
        (t === 'page' && pageN != null ? '<span class="sw-tn">' + pageN + '</span>' : '') + '</button>';
    }).join('');
    /* 폰의 「거르기」는 탭 줄 밖 도구 줄 단추(.sw-flt) 하나다 — 탭 스크롤 칸 안에 붙박이로 얹으면 뒤 탭을 덮고 끝에 조각이 비친다(#20012) */
    r.querySelector('.sw-tabs').innerHTML = tabs;
    r.querySelector('[data-act=inc]').checked = st.inc;
    var wide = r.getBoundingClientRect().width >= 1100, showPrev = st.prev && !phone && wide;
    /* 미리보기가 꺼지는 폭 — 자리 칩 행에 ⋯ 를 보이고 누르면 폰과 같은 시트(자리 목록 포함, #1722 B44) */
    r.classList.toggle('sw-narrow', !phone && !wide);
    var pvb = r.querySelector('.sw-pvb');
    var fOn = !!st.filters && !phone, flt = r.querySelector('.sw-flt');
    flt.setAttribute('aria-pressed', String(fOn));   /* 폰은 시트를 여는 단추라 눌림이 없다 */
    r.querySelector('.sw-fli').innerHTML = icon('filter_list', fOn);   /* 아이콘만 켬끔 단추 — 켜지면 FILL(단추 규칙 3-4) */
    /* 손잡이는 동작 탭 밖 모든 탭에 선다(이슈 #20646) */
    var bo = st.bo;
    r.querySelector('.sw-bo').hidden = tab === 'act';
    Array.prototype.forEach.call(r.querySelectorAll('.sw-bob'), function(b){ b.setAttribute('aria-pressed', String(!!bo[b.getAttribute('data-o')])); });
    /* 경로 칸(이슈 #1720 D5·D23) — 데스크톱은 모든 탭의 종류 줄 오른쪽, 폰은 거르기 시트 맨 위와 머리 칩 */
    var path = (st.path || '').trim(), pbox = r.querySelector('.sw-pathbox'), chip = r.querySelector('.sw-pathchip');
    pbox.hidden = phone || tab === 'page';                 /* 「화면 안」은 경로를 안 본다 */
    pbox.classList.toggle('sw-filled', !!path);
    if (this.pathIn.value !== st.path && document.activeElement !== this.pathIn) this.pathIn.value = st.path;
    chip.hidden = !phone || !path;
    if (!chip.hidden){ chip.innerHTML = icon('folder_open') + '<span>' + esc(path) + '</span>'; chip.setAttribute('aria-label', '경로 ' + path + ' — 누르면 필터'); }
    r.querySelector('.sw-pathhelp').hidden = !this.pathFocused || phone;
    r.classList.toggle('sw-filtered', !!this.dropKeys(tab).length || this.optsOn(tab));
    /* 글자가 빠진 「거르기」 단추 — 지금 걸린 거르기 수를 모서리 표지로 보인다(끈 종류·저장소 수 + 본문 손잡이가 켜졌으면 하나) */
    var fn = this.dropKeys(tab).length + (this.optsOn(tab) ? 1 : 0), fb = flt.querySelector('.sw-fb');
    fb.hidden = !fn; fb.textContent = fn ? String(fn) : '';
    var fl = r.querySelector('.sw-filters');
    fl.hidden = !st.filters || phone;
    if (!fl.hidden){
      /* 결과가 올 때마다 다시 그린다 — 칸에 든 포커스는 같은 칸으로 되돌린다(이슈 #20278, 키보드로 거르는 중에 포커스가 사라졌다) */
      var ff = fl.contains(document.activeElement) && document.activeElement.getAttribute('data-f');
      fl.innerHTML = this.filtersHTML();
      ff = ff && fl.querySelector('input[data-f="' + ff + '"]');
      if (ff) ff.focus({preventScroll: true});
    }
    this.tabIntoView(tab);                                 /* 도구 줄 칸(경로·사본까지)을 숨긴 뒤라야 탭 칸 폭이 맞다 */

    /* 안내 줄(결정 14·49) — 이름 조각의 note. 경로 알림 줄(이슈 #1720 D8)이 맨 위다 */
    var notes = '', nc = v.contrib.name, note = nc && nc.note, pn = st.q.trim() && this.pathOn(tab) ? S.pathNotice(tab, S.pathInfo(v)) : null;
    if (pn) notes += '<div class="sw-note sw-pathnote">' + icon('folder_open') + '<span>' + esc(pn) + '</span><button class="sw-lnk" type="button" data-act="path-clear">경로 풀기</button></div>';
    if (note && note.kind === 'layout' && !st.noAlt){
      notes += note.primary
        ? '<div class="sw-note">' + icon('keyboard') + '<span>「' + esc(note.from) + '」 대신 자판을 바꿔 친 「<b>' + esc(note.to) + '</b>」 로 찾았다</span><button class="sw-lnk" type="button" data-act="orig">「' + esc(note.from) + '」 그대로 찾기</button></div>'
        : '<div class="sw-note">' + icon('keyboard') + '<span>자판을 바꿔 친 말이라면 「<b>' + esc(note.to) + '</b>」 — 원래 말의 결과 아래에 따로 있다</span><button class="sw-lnk" type="button" data-act="goalt">그 결과로 가기</button></div>';
    } else if (note && note.kind === 'typo'){
      notes += '<div class="sw-note">' + icon('keyboard') + '<span>「' + esc(note.from) + '」 와 똑같은 이름은 없다. 한두 글자 다른 이름이다</span></div>';
    }
    ['jump', 'name', 'list'].forEach(function(c){ var x = v.contrib[c]; if (x && x.error) notes += me.errHTML(c, x); });
    /* 문서 조각의 안내(#2203 판단 기록 결정 32) — 문서 탭과 전체 탭의 안내 줄에 한 번. 「싣는 중」 은 경고 줄, 못 읽음은 빨간 상자와
       「다시 찾기」. 전체 탭은 본문 묶음이 같은 색인 글(아직 없음·못 읽음)을 이미 말하면 그 글은 빼고 적는다 */
    var dc = v.contrib.doc;
    if (dc && dc.error && (tab === 'doc' || (tab === 'all' && this.dropKeys('all').indexOf('doc') < 0))){
      var te = tab === 'all' && v.contrib.text && v.contrib.text.error ? String(v.contrib.text.error).split(' · ') : [];
      var de = String(dc.error).split(' · ').filter(function(p){ return te.indexOf(p) < 0; }).join(' · ');
      if (de) notes += me.errHTML('doc', {error: de});
    }
    /* 잘못 친 정규식·마스크는 0건 화면에 묻히지 않게 위 안내 줄에 낸다(이슈 #1449) */
    var cc = v.contrib.code, pi = S.pathInfo(v);
    /* 경로 말 오류(이슈 #1720 D30) — 한국어 한 줄 + rg 원문. 서버가 먼저 알면 경로 조각이, rg 가 알면 코드 조각이 싣는다 */
    var pe = pi && pi.error ? pi.error : cc && PATH_ERR.test(cc.error || '') ? cc.error : '';
    if (pe) notes += this.pathErrHTML(pe);
    /* 잘못 친 정규식은 여러 갈래가 같은 글을 낸다 — 한 번만(#1722 B18, 이슈 #20646). glob 오류는 본문 탭 코드·브랜치 갈래 것 */
    var bad = S.regexErrors(v.contrib).bad;
    if (!pe){
      var msgs = bad.slice();
      if (tab === 'body') [cc, v.contrib.branch].forEach(function(x){
        if (x && /glob 오류/.test(x.error || '') && msgs.indexOf(x.error) < 0) msgs.push(x.error);
      });
      msgs.forEach(function(m){ notes += '<div class="sw-err" role="alert">' + icon('report_problem') + '<span>' + esc(m) + ' — 고쳐 치거나 정규식(Alt+X)을 끈다</span></div>'; });
    }
    r.querySelector('.sw-notes').innerHTML = notes;

    var html = '', flat = [], q = st.q.trim(), anyStale = false, i = 0;
    /* 원천 머리(#20485 판단 34)는 고를 수 없는 줄이라 `flat` 에 넣지 않는다 — ↑↓ 가 건너뛴다 */
    function add(row, band){
      if (row._head){ html += '<div class="sw-grp" role="presentation">' + esc(row.title) + '</div>'; return; }
      flat.push(row); html += me.rowHTML(row, i++, band); if (row.stale) anyStale = true;
    }
    function more(band, n, label){ flat.push({_more: band, title: (label ? label + ' ' : '') + n + '개 더 펼치기'}); html += me.moreHTML(n, label, i++); }
    var lay = null;
    if (tab === 'page'){
      html = this.pageHTML(flat, pfN); i = flat.length;
    } else if (!q){
      html = this.emptyHTML(flat); i = flat.length;
    } else {
      var hid = {};
      Object.keys(v.rows).forEach(function(k){ if (!me.passes(v.rows[k])){ hid[k] = v.rows[k]; delete v.rows[k]; } });
      lay = S.layout(v);
      Object.keys(hid).forEach(function(k){ v.rows[k] = hid[k]; });
      /* 「전체」 맨 위 띠(판단 4) — 이슈 번호 바로 가기 줄이 있으면 그 아래. 관제소 결과의 순위·0층·빠른 줄 고정은 띠 아래에서
         그대로다(화면 글 띠는 동기라 첫 그림부터 높이가 정해진다. 목록 이슈 띠는 답이 올 때까지 기다리는 한 줄이다) */
      var nj = 0;
      if (tab === 'all'){
        while (nj < lay.top.length && S.pcExact(lay.top[nj], q)) add(lay.top[nj++], 'top');      /* 이름이 꼭 맞는 PC 가 바로 가기보다 위다(`topKey`) */
        while (nj < lay.top.length && lay.top[nj].kind === 'jump') add(lay.top[nj++], 'top');
        html += this.topBand(flat, pfN); i = flat.length;
      }
      lay.top.slice(nj).forEach(function(row){ add(row, 'top'); });
      if (lay.more.top) more('top', lay.more.top, tab === 'all' ? '' : S.TAB_LABEL[tab]);
      /* 동작 끝 행 「전체에서 찾기」(옛 팔레트의 「"…" 전체 검색」 자리, 11절) — Tab 도 같은 일을 한다 */
      if (tab === 'act') add({_goall: true, kind: 'act', key: 'goall', title: '「' + S.unprefix(q) + '」 전체에서 찾기'}, 'top');
      var firstBand = true, dropped = this.dropKeys('all');
      /* 브랜치·워크트리(#1722 D10) — 개인 콘솔의 전체·파일·본문 탭. 거르기로 끄면 묶음·안 본 곳 행이 모두 빠진다 */
      var brOn = !isTeam() && (tab === 'body' || (tab === 'file' && this.dropKeys('file').indexOf('branch') < 0) ||
                               (tab === 'all' && dropped.indexOf('branch') < 0 && dropped.indexOf('body') < 0));
      var binfo = brOn ? S.branchInfo(v) : null, nbr = lay.branch.length + (lay.more.branch || 0);
      var bopt = this.skipOpts(tab);
      /* 맨 아래 묶음. 본문 탭은 「코드 줄」 → 「브랜치·워크트리」(이슈 #1720 D10·D25, #1722 B1, #20646) — 묶음마다 15행 뒤 접기.
         목록 아래 끝에 붙는 머리는 둘째 묶음이다(B13). 이슈·기록 탭은 제목 맞음이 위, 본문 맞음이 아래 묶음이다 */
      var groups = tab === 'body'
        ? [{key: 'code', word: '코드 줄', rows: lay.code, cs: ['code'], dock: false},
           {key: 'branch', word: '브랜치·워크트리', rows: lay.branch, cs: BRANCH_C, dock: true, off: !brOn}]
        : tab === 'issue' ? [{key: 'body', word: '본문·기록에서 맞은 이슈', rows: lay.body, cs: ['issue'], band: 'body'}]
        : tab === 'rec' ? [{key: 'body', word: '본문에서 맞은 기록', rows: lay.body, cs: ['text'], band: 'body'}]
        : tab === 'doc'
        /* 문서 탭의 본문 맞음 묶음(#2203 결정 41) — 문서 조각의 안내는 위 안내 줄이 말하니 여기서는 「찾는 중」·「+」 만 */
        ? [{key: 'body', word: BAND_WORD.body, rows: lay.body, cs: ['doc'], band: 'body', quiet: true}]
        : [['body', BODY_C], ['branch', BRANCH_C], ['talk', TALK_C]].filter(function(b){ return tab === 'all' || tab === b[0]; })
            .map(function(b){ return {key: b[0], word: BAND_WORD[b[0]], rows: lay[b[0]], cs: b[1], band: b[0], off: b[0] === 'branch' && !brOn}; });
      groups.forEach(function(g){
        var rows = g.rows, pend = me.pending(g.cs), cut = false, errs = g.cs.filter(function(c){
          var e = v.contrib[c] && v.contrib[c].error;
          if (!e || PATH_ERR.test(e) || (tab === 'body' && /glob 오류/.test(e))) return false;
          var sp = S.splitErr(S.noBad(e));
          if (sp.cut) cut = true;
          return !g.quiet && (sp.warn.length || sp.fail.length);
        });
        if (g.off) return;
        if (tab === 'all' && dropped.indexOf(g.key) >= 0) return;          /* 전체 탭에서 끈 종류는 머리도 안 그린다(이슈 #1449) */
        /* 코드 갈래가 끝나 0줄이면 묶음이 비어도 머리에 「코드에는 없음」 을 단다 — 「코드는 안 봤다」 와 가른다(이슈 #1720 ③) */
        var cn = g.key === 'body' || g.key === 'code' ? S.codeNote(v) : null;
        var br = g.key === 'branch';
        /* 브랜치 묶음은 조각이 오면 늘 머리를 단다 — 「안 본 N곳」·「찾은 곳에는 없음」 은 늘 참인 사실이다(B14) */
        if (!rows.length && !pend && !errs.length && !cn && !(br && binfo)) return;
        var n = rows.length + (lay.more[g.key] || 0);
        /* 첫 맨 아래 묶음 머리는 목록 아래 끝에 붙어 보인다(sw-grp-dock) — 위쪽 목록이 길어도 「본문 N」 이 접힌 아래에 숨지
           않는다(#1409 결정 이력 55). 본문 탭은 둘째 묶음 머리가 붙는다 — 아래 묶음이 있는 줄 안다(D25) */
        var dock = g.dock != null ? g.dock : firstBand;
        var head = br && binfo ? esc(S.groupHead(binfo, n)) : esc(g.word) + me.countHTML(n, cut);
        html += '<div class="sw-grp' + (dock ? ' sw-grp-dock' : '') + '" role="presentation" data-grp="' + g.key + '">' + head +
                (cn ? me.codeNoteHTML(cn, brOn ? nbr : 0) : '') +
                (pend ? ' <span class="msr sw-spin" aria-hidden="true">progress_activity</span><span class="sw-n sw-gwait">' + me.groupWait() + '</span>' : '') + '</div>';
        firstBand = false;
        if (br) html += me.stateHTML(binfo);
        errs.forEach(function(c){ html += me.errHTML(c, v.contrib[c]); });
        var tags = g.key === 'talk' ? S.dupIdTags(rows) : {};
        if (br) markDups(rows);
        var band = g.band || (br ? 'branch' : 'body');
        rows.forEach(function(row){ row._id8 = tags[row.key] || null; add(row, band); });
        if (lay.more[g.key]) more(g.key, lay.more[g.key], g.word);
        if (br) me.skipList(binfo, q, bopt, nbr + lay.top.filter(function(x){ return x.places && x.places.length; }).length, add, function(t){ html += t; });
      });
      /* 파일 탭 — 브랜치는 줄 없이 안 본 곳만, 목록 끝에(B14) */
      if (tab === 'file' && binfo)
        this.skipList(binfo, q, bopt, lay.top.filter(function(x){ return x.places && x.places.length; }).length, add, function(t){ html += t; });
      /* 찾은 행이 없으면 0건 화면 — 안 본 곳 행만 있어도 0건이다(B37). 안 본 곳이 있으면 펼친 목록을 그 밑에 다시 단다 */
      var real = flat.some(function(x){ return !x._skip && !isPf(x); });
      if (!real && this.done){
        flat = []; i = 0;
        /* 관제소 결과가 0건이어도 띠가 있으면 띠를 먼저 그리고 그 밑에 0건 상자(작업 2) */
        html = tab === 'all' ? this.topBand(flat, pfN) : ''; i = flat.length;
        /* 그만뒀거나 끊겼으면 「없다」 고 말하지 않는다 */
        var cutHead = this.lost ? '연결이 끊기기 전까지' : this.stopped != null ? '그만두기 전까지' : '';   /* 끊긴 것은 사람이 그만둔 것이 아니다 */
        html += (cutHead ? '<div class="sw-empty"><h3>' + cutHead + ' 찾은 것이 없다</h3></div>' : this.zeroHTML(binfo, bopt)) + this.stateHTML(binfo);          /* 처음 모으는 중이면 「없다」 밑에 그 사정(B39) */
        if (this.zeroSkip) this.skipList(binfo, q, bopt, 0, add, function(t){ html += t; });
      }
      else if (!flat.length && !html) html = '<p class="sw-legend">' + icon('progress_activity') + ' 찾는 중</p>';
      /* 페이지 꼴 본문 탭 끝 줄(UX 판단 옛 자리 표 「/code 에서 이어보기」, 이슈 #20137) — 0건이어도 선다(옛 조각 꼬리와 같다) */
      if (tab === 'body' && this.cont) html += this.contHTML(q);
    }
    /* 늦게 온 목록 띠(이슈 #20646) — 이 답의 줄을 이미 읽을 만큼 보였으면 고른 줄을 띠로 옮기지 않는다: 보고 친 Enter 가 다른 것을 연다.
       줄이 밀린 직후의 누름도 받지 않는다(`SETTLE_MS`) */
    var now = Date.now(), seen = this.seen && this.seen.gen === v.gen ? this.seen : (this.seen = {gen: v.gen, at: 0, band: false, keep: false});
    if (!seen.band && flat.some(function(x){ return x._here; })){
      seen.band = true;
      if (seen.at){ this.shiftAt = now; seen.keep = now - seen.at >= SETTLE_MS; }
    }
    if (!seen.at && flat.some(function(x){ return !x._herego; })) seen.at = now;
    /* 고름 — 사용자가 옮기지 않았으면 첫 행(B21 「결과가 오면 첫 행」), 옮겼으면 같은 키 */
    var selKey = (st.moved || seen.keep) && this.flat[st.sel] ? rowId(this.flat[st.sel]) : null;
    this.flat = flat;
    if (selKey != null){
      var at = function(k){ return flat.findIndex(function(x){ return rowId(x) === k; }); }, ni = at(selKey);
      if (ni < 0) ni = at('here:' + selKey);                 /* 고른 제목 행이 늦게 온 띠로 옮겨 갔다 */
      st.sel = ni >= 0 ? ni : Math.min(st.sel, flat.length - 1);
    }
    else st.sel = flat.findIndex(function(x){ return !x._herego; });      /* 「비슷한 이슈 보기」 는 찾은 것이 아니다 — Enter 는 맨 위 결과를 연다 */
    if (st.pick){                                          /* 되살린 창 — 떠날 때 고른 줄이 오면 거기 선다 */
      var pi = flat.findIndex(function(x){ return rowId(x) === st.pick; });
      if (pi >= 0){ st.sel = pi; st.moved = true; st.pick = null; }
    }
    if (st.sel < 0 && (this.done || !flat.length)) st.sel = 0;            /* 끝 줄 하나뿐이어도 찾는 동안은 고르지 않는다 — Enter 가 결과보다 먼저 목록으로 간다 */
    /* 자료도 실패 확정도 없는 동안 빈 「동작」에는 고른 행을 두지 않는다(옛 팔레트 판정 F-3) — 그때 맨 위는 포커스한 행의
       첫 동작(확인 창 없이 바로 저장하는 것일 수 있다)이라 자료보다 빠른 Ctrl+K → Enter 가 그것을 눌렀다. ↓ 는 첫 행, ↑ 는 끝 행부터 */
    if (!q && tab === 'act' && !L0 && !l0failed && !st.moved) st.sel = -1;
    this.list.innerHTML = html;
    if (this.reHold) this.reHold();                 /* 길게 누르는 사이 다시 그렸으면 진행을 새 행으로(P.gestures) */
    if (lay && this.pinOn) S.pinTop(v, lay);
    if (!flat.length) showPrev = false;
    pvb.hidden = phone || !wide;
    pvb.setAttribute('aria-pressed', String(showPrev));
    pvb.querySelector('.sw-pvi').innerHTML = icon('visibility', showPrev);
    r.classList.toggle('sw-noprev', !showPrev);
    this.showPrev = showPrev;
    this.mark();
    this.foot();
    var fresh = '';
    if (anyStale){
      var sr = flat.filter(function(x){ return x.stale; })[0];
      fresh = '<span class="sw-stale">' + icon('warning_amber') + '코드 이름 색인이 develop 보다 뒤다 (' + esc(String(sr.ref || '').slice(0, 8)) + ' 기준)</span>';
    }
    r.querySelector('.sw-fresh').innerHTML = fresh;
    /* 늦게 온 묶음 개수는 한 번만 읽어 준다(접근성 14절) */
    if (this.done && q && !this.announced && lay){
      this.announced = true;
      var nb = lay.body.length + (lay.more.body || 0), nt = lay.talk.length + (lay.more.talk || 0);
      var cap = this.capped(), cut = this.stopped != null || this.lost ? this.waitState().text : !flat.length && cap.length ? S.capLine(cap) : null;
      var hn = v.here && v.here.n, got = flat.some(function(x){ return !x._herego; });
      r.querySelector('.sw-live').textContent = cut ? cut : got ? '찾았다 — ' + (hn ? this.hereList().name + ' ' + hn + '건, ' : '') + '위 ' + (lay.top.filter(function(x){ return !x._head && !x._gotab; }).length + (lay.more.top || 0)) + '개' + (nb ? ', 본문 ' + nb + '개' : '') + (nt ? ', 대화 ' + nt + '개' : '') : bad.length ? '정규식을 고쳐야 찾는다' : '맞는 것이 없다';
    }
    this.waitDraw();
    if (showPrev) this.preview();
  };
  /* 고른 행 표시 — 다시 그리지 않고 aria 만 옮긴다(↑↓ 마다 목록을 다시 짓지 않는다) */
  P.mark = function(){
    var st = this.st, prev = this.list.querySelector('[aria-selected=true]');
    if (prev) prev.setAttribute('aria-selected', 'false');
    var cur = this.list.querySelector('#' + this.root.id + '-o' + st.sel);
    if (cur && this.flat.length){
      cur.setAttribute('aria-selected', 'true');
      this.inp.setAttribute('aria-activedescendant', cur.id);
      var lr = this.list.getBoundingClientRect(), cr = cur.getBoundingClientRect();
      if (cr.bottom > lr.bottom || cr.top < lr.top) cur.scrollIntoView({block: 'nearest'});
    } else this.inp.removeAttribute('aria-activedescendant');
  };
  P.select = function(i){
    var n = this.flat.length;
    if (!n) return;
    this.st.sel = Math.max(0, Math.min(n - 1, i)); this.st.moved = true; this.st.pick = null;
    this.mark();
    this.foot();
    if (this.showPrev) this.preview();
  };
  /* 바닥 줄(결정 47) — 고른 행의 Enter 가 여는 곳 */
  /* 새 대화로 보내기(판단 47) — 글은 주소가 아니라 `sessionStorage` 로 건넨다(접근 기록에 안 남는다). /talk 가 받아 새 대화 칸에 채우고 초점을 준다
     (web/plainchat.js `arrive`). 이미 /talk 에 있으면 `#new` 가 hashchange 로 같은 길을 탄다 */
  P.toTalk = function(){
    var q = this.inp.value.trim();
    if (!q) return;
    try { sessionStorage.setItem('wd.talk.prefill', JSON.stringify({ t: Date.now(), q: q })); } catch (_) { return; }
    /* 폰에서 창이 밀어 둔 이력 칸(`sw`)은 닫을 때 `history.back()` 이 걷는데, 폰 단계 껍데기에서는 그 되돌림이 방금 낸 이동을 덮어 이슈 화면으로
       돌아간다 — 칸을 걷지 않고 비운 뒤 그 칸 자리에서 옮긴다(`location.replace`). 새 칸을 더 쌓으면 /talk 에서 뒤로 갈 때 같은 화면이 두 번 서고
       (뒤로 두 번). 폰 단계 껍데기의 칸 문서는 손대지 않고 다른 결과와 같은 길(`leave`)로 간다 — 그 길이 칸을 걷은 뒤에 옮긴다. 비워 두면 그 칸이
       남아 되살린 검색에서 뒤로 한 번이 헛돈다(이슈 #20682) */
    var had = false;
    try { had = !shell() && !!(history.state && history.state.sw); if (had) history.replaceState(null, '', location.href); } catch (_) {}
    if (had && window.parent === window){
      if (this.mode === 'win') this.close(false);
      var to = app('/talk#new');
      location.replace(window.__off ? window.__off(to) : to);
      return;
    }
    this.leave('/talk#new', false);
  };
  P.foot = function(){
    var tb = this.root.querySelector('.sw-talkbtn');
    if (tb) tb.hidden = !this.st.q.trim();
    var fr = this.flat.length ? this.flat[this.st.sel] : null, keys = '';
    /* 띠 줄을 고르면 화면 안 자리로 간다는 것을(판단 17, 2.4 M6) */
    if (fr && fr._pf != null){
      this.root.querySelector('.sw-keys').innerHTML = '<span class="sw-k1"><kbd>Enter</kbd> 화면에서 이 자리로</span>' +
        '<span class="sw-k3"><kbd>↑</kbd><kbd>↓</kbd> 줄 고르기</span><span class="sw-k3"><kbd>Tab</kbd> 종류 바꾸기</span>';
      return;
    }
    var d = fr ? (isPf(fr) ? {label: fr.title, inplace: true} : S.dest(fr)) : null;
    if (d) keys = '<span class="sw-k1"><kbd>Enter</kbd> ' + esc(S.say(d)) + '</span>' + (d.inplace || d.newtab || d.run ? '' : '<span class="sw-k2"><kbd>Shift</kbd>+<kbd>Enter</kbd> 새 탭</span>');
    if (d && d.alt && d.alt.talk) keys += '<span class="sw-k2"><kbd>Alt</kbd>+<kbd>T</kbd> ' + esc(d.alt.label) + '</span>';
    keys += '<span class="sw-k3"><kbd>Tab</kbd> 종류 바꾸기</span>';
    keys += this.pathFocused ? '<span class="sw-k3"><kbd>Esc</kbd> 검색 칸으로</span>' : '<span class="sw-k3"><kbd>Alt</kbd>+<kbd>K</kbd> 경로</span>';
    this.root.querySelector('.sw-keys').innerHTML = keys;
  };

  /* 0건(결정 21, B20) — 모든 조각이 온 뒤에만. 원인은 실제로 재 본 것만: 사본까지 켠 수, 다른 종류의 수 */
  P.zeroHTML = function(binfo, bopt){
    var me = this, st = this.st, q = st.q.trim(), tab = this.effTab(), gen = this.gen;
    this.zeroHref = null; this.zeroSkip = false;
    /* 경로가 켜진 0건(이슈 #1720 D7) — 까닭은 경로 조각의 파일 수 하나로 가른다. 다른 종류·사본을 다시 재지 않는다 */
    var cs = this.v.contrib, partial = [], re = S.regexErrors(cs), bad = !!re.bad.length, opts = this.optsOn(tab);
    Object.keys(cs).forEach(function(c){ if (c === 'path' || !cs[c]) return; var sp = S.splitErr(cs[c].error); partial = partial.concat(sp.warn, sp.fail); });
    partial = partial.filter(function(x, i){ return partial.indexOf(x) === i; });
    /* 잘못 친 정규식은 경로 탓이 아니다 — 「경로 안에 없다」 고 말하지 않는다 */
    var pi = S.pathInfo(this.v), pz = pi && !pi.error && !bad ? S.pathZero({q: q, text: pi.text, files: pi.files, partial: partial}) : null;
    var off = this.pathOn(tab) ? S.pathOffTab(tab) : null;          /* 기록·대화 탭(D19) — 경로가 있으면 찾지 않았다 */
    if (off) pz = {kind: 'off', head: off.head, items: off.items, acts: off.acts};
    else if (pi && pi.error) return '';
    var ACT = {inc: 'retry-inc', tab: 'to-tab'};                       /* 0건 동작 → 누름 이름(나머지는 그대로) */
    function btn(a, primary){
      return '<button class="sw-btn' + (primary ? ' sw-primary' : '') + '" type="button" data-act="' + (ACT[a.act] || a.act) + '"' +
             (a.tab ? ' data-tab="' + a.tab + '"' : '') + ' data-keep-label="next">' + nextIc(a.act) + esc(a.label) + (a.key ? '<kbd>' + a.key + '</kbd>' : '') + '</button> ';
    }
    if (pz){
      var pacts = opts && (pz.kind === 'empty' || pz.kind === 'partial') ? [S.OPTS_OFF].concat(pz.acts) : pz.acts;
      return '<div class="sw-empty" data-pathzero="' + pz.kind + '"><h3>' + esc(pz.head) + '</h3><ul>' +
        pz.items.map(function(x){ return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>' +
        pacts.map(function(a, i){ return btn(a, !i); }).join('') + '</div>';
    }
    if (!this.zero){
      this.zero = {copies: null, others: null, waiting: 0};
      var z = this.zero;
      function probe(ptab, inc, done){
        z.waiting++;
        var rd = S.ndjson(), rows = {}, whole = false, capHit = false, sig = me.ctl ? me.ctl.signal : undefined;   /* 본 요청과 같은 취소를 탄다 */
        fetch(WDB + '/search/stream?' + me.params(q, ptab, 1, 'p' + Math.random().toString(36).slice(2, 10), inc),
              {cache: 'no-store', credentials: 'same-origin', signal: sig})
          .then(function(r){ return r.status === 200 ? r.text() : ''; })
          .then(function(t){ rd.push(t).concat(rd.end()).forEach(function(c){
            if (c.contrib === END_C) whole = !capHit;
            else if (S.capHit(c.error)) capHit = true;
            (c.items || []).forEach(function(it){ it._c = c.contrib; rows[it.key] = it; });
          }); })
          .catch(function(){})
          .then(function(){
            z.waiting--;
            if (gen !== me.gen || (sig && sig.aborted)) return;
            if (whole || Object.keys(rows).length) done(rows);      /* 덜 재고 0이면 「거기에도 없다」 고 말하지 않는다 */
            me.render();
          });
      }
      /* 잘못 친 정규식은 다른 종류·사본에서도 못 찾는다 — 재지 않는다. 2분 상한에 걸린 말도 재지 않는다(거기서도 2분이 걸린다) */
      if (!bad && !this.capped().length){
        if (!st.inc) probe(tab, true, function(rows){ z.copies = Object.keys(rows).length; });
        if (tab !== 'all') probe('all', st.inc, function(rows){
          z.others = S.tabCounts(Object.keys(rows).map(function(k){ return rows[k]; }));
        });
      }
    }
    var nc = this.v.contrib.name;
    var info = S.zeroInfo({q: q, tab: tab, inc: st.inc, copies: this.zero.copies, others: this.zero.others, cut: this.capped(),
                           building: !!(nc && nc.error && /짓는 중/.test(nc.error)), opts: opts, bad: bad, unread: re.unread});
    /* 안 본 곳이 있는 0건(#1722 B37) — 「없다」 고 단정하지 않는다. 채운 단추는 첫 「모두에서 찾기」 와 같은 곳 하나, 다른 종류·사본
       단추는 채우지 않고 뒤에(결정 21), 밑에 펼친 안 본 목록 */
    var bz = S.branchZero(binfo, q, bopt, info), h;
    if (bz){
      this.zeroSkip = true; this.zeroHref = bz.act ? bz.act.href : null;
      h = '<div class="sw-empty" data-branchzero="1"><h3>' + esc(bz.head) + '</h3>';
      info = {items: bz.items, acts: bz.acts};
    } else h = '<div class="sw-empty"><h3>' + esc(info.head) + '</h3>';
    if (info.items.length) h += '<ul>' + info.items.map(function(x){ return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>';
    if (this.zero.waiting) h += '<p class="sw-meta">' + icon('progress_activity') + ' 다른 종류와 사본을 재는 중</p>';
    /* 「단추 끄고 찾기」 는 안 본 곳 단추보다도 앞이다(이슈 #20646) */
    var acts = info.acts.slice(), off = acts.length && acts[0].act === 'opts-off' ? acts.shift() : null;
    if (off) h += btn(off, true);
    if (bz && bz.act) h += '<button class="sw-btn' + (off ? '' : ' sw-primary') + '" type="button" data-act="zero-skip" data-keep-label="next">' + nextIc('zero-skip') + esc(bz.act.label) + '</button> ';
    acts.forEach(function(a, i){ h += btn(a, !off && (bz ? a.primary : i === 0)); });
    return h + '</div>';
  };

  /* 브랜치 묶음 머리 아래 경고 줄(#1722 B39·B40) — 처음 모으는 중은 「다시 찾기」 단추, 지난 목록은 모은 시각 */
  P.stateHTML = function(info){
    var sl = S.stateLine(info);
    if (!sl) return '';
    return '<div class="sw-warnline" data-branch-state="' + sl.state + '">' + icon('warning_amber') + '<span>' + esc(sl.text) + '</span>' +
           (sl.act ? ' <button class="sw-lnk" type="button" data-act="' + sl.act.act + '">' + esc(sl.act.label) + '</button>' : '') + '</div>';
  };
  /* 안 본 곳(#1722 B14·B38·B39) — 그 탭의 브랜치 결과(`nres`)가 0이면 펼친 채, 있으면 접은 행 하나. 펼치면 설명 한 줄과
     「모두에서 찾기」·브랜치마다·워크트리마다 행. 링크가 없는 「아직 모으지 못함」 만 남으면 그 글을 설명 줄로 */
  P.skipList = function(info, q, o, nres, add, emit){
    var sh = S.skipHead(info);
    if (!sh) return;
    if (!this.v.open.skip && nres){ add({_skip: 'head', key: 'skip:head', title: sh.title, sub: sh.sub}, 'branch'); return; }
    var rows = S.skipRows(info, q, o);
    if (rows.some(function(x){ return x._skip !== 'wt'; })) emit('<div class="sw-skiphead" role="presentation">' + esc(SKIP_HELP) + '</div>');
    else if (!rows.length) emit('<div class="sw-skiphead" role="presentation">' + esc(sh.sub) + '</div>');
    rows.forEach(function(x){ add(x, 'branch'); });
  };
  var SKIP_HELP = '아래 브랜치는 develop 대비 바뀐 파일이 400개를 넘거나 develop 과 공통 조상이 없어 이 창이 찾지 않았다. 코드 화면은 9곳까지 한 번에 찾는다.';
  /* 안 본 곳 링크에 싣는 손잡이(B16) — 경로도 대소문자·낱말·정규식도 동작 탭 밖 모든 탭에서 싣는다 */
  P.skipOpts = function(tab){
    var b = this.st.bo, on = tab !== 'act';
    return {g: (this.st.path || '').trim(), c: on && b.c ? 's' : '', w: on && b.w ? '1' : '', mode: on && b.re ? 're' : ''};
  };
  /* 자리 목록의 자리 하나를 연다(#1722 B21·B42) — 연 것 기록은 `act=place`, 주소는 그 자리의 제 줄 */
  P.openPlace = function(k, e){
    var r = this.flat[this.st.sel], p = r && r.places && r.places[k], q = this.st.q.trim();
    if (!p || !p.href) return;
    if (q){ recentQ = [q].concat(recentQ.filter(function(x){ return x !== q; })).slice(0, 50); }
    beacon({key: r.key, kind: r.kind, title: r.title, href: p.href}, q, this.st.sel, this.sid, 'place');
    this.leave(p.href, !!(e && (e.shiftKey || e.ctrlKey || e.metaKey)));
  };
  P.leave = function(href, newtab){
    if (newtab){ window.open(app(href), '_blank', 'noopener'); return; }
    this.close(false, this.going(href));
  };
  /* 고른 결과로 옮긴다 — 폰 껍데기에는 옮기기 직전에 되살릴 값을 건넨다. 조수·폰 녹음이 받아 화면이 안 바뀌면(`go` 거짓) 거둔다 */
  P.move = function(href){
    if (this.mode === 'win') tell('found', this.snap());
    if (!go(app(href)) && this.mode === 'win') tell('unfound');
  };
  /* 닫은 뒤 결과로 옮기는 `then` — `moves` 표지로 `close` 가 껍데기에 알리는 차례를 가른다 */
  P.going = function(href){ var me = this, f = function(){ me.move(href); }; f.moves = true; return f; };
  /* 되살릴 값 — 말·탭·단추 셋·경로·거르기·고른 줄. 같은 문서면 `again` 이 그린 목록을 그대로 다시 보인다(`kept`) */
  P.snap = function(){
    var st = this.st, r = this.flat[st.sel];
    return (this.shot = {q: st.q, tab: st.tab, bo: boFrom(st.bo), path: st.path, filt: st.filt, over: st.over, via: st.via, inc: st.inc, pick: r ? rowId(r) : null});
  };
  /* 자리 목록(B21, 9절 글귀) — 자리 이름은 강조색 밑줄 링크 + 그 자리의 줄 번호, 종류, 같은 커밋 이름, 날짜 */
  function placesHTML(r){
    var rows = S.placeRows(r), file = r.kind === 'file';
    return '<p class="sw-plh">같은 ' + (file ? '파일이' : '줄이') + ' 있는 곳 ' + rows.length + '곳 — 누르면 그 자리의 코드 화면</p>' +
      '<p class="sw-meta">「열기」는 맨 위 자리를 연다(미커밋 → 로컬 → 원격, 같으면 최근)</p><ul class="sw-places">' +
      rows.map(function(p, k){
        var when = S.timeLabel(p.when);
        return '<li><a href="' + esc(app(p.href)) + '" data-place="' + k + '"><span class="sw-pl">' + esc(p.label + (p.line ? ':' + p.line : '')) + '</span>' +
          '<span class="sw-pk">' + esc(p.word) + '</span>' +
          (p.aliases.length ? '<span class="sw-pk">' + esc(p.aliases.join(', ')) + ' 도 같은 커밋</span>' : '') +
          '<span class="sw-pw">' + esc(when ? when + (p.kind === 'worktree' ? ' 고침' : ' 커밋') : '') + '</span></a></li>';
      }).join('') + '</ul>';
  }
  /* 안 본 곳 행의 미리보기 머리(B36·B16·B41) */
  P.skipHeadHTML = function(r, forSheet){
    var d = S.dest(r), q = this.st.q.trim();
    if (d.inplace) return '<h4>' + esc(r.title) + '</h4><p class="sw-meta">' + esc(r.sub || '') + '</p><p class="sw-meta">' + (forSheet ? '누르면' : 'Enter 로') + ' 이 자리에서 펼친다</p>';
    var h = '<h4>' + esc(r._skip === 'ref' ? '「' + q + '」 ' + r.title + ' 에서 찾기' : r.title) + '</h4>';
    h += '<p class="sw-meta sw-dest">' + (forSheet ? '「열기」를 누르면 ' : '<kbd>Enter</kbd> ') + '<b>' + esc(S.say(d)) + '</b> — 지금 화면을 떠난다</p>';
    h += '<div class="sw-acts"><button class="sw-btn sw-primary" type="button" data-act="open">열기' + (forSheet ? '' : '<kbd>Enter</kbd>') + '</button>' +
         '<button class="sw-btn" type="button" data-act="newtab">새 탭' + (forSheet ? '' : '<kbd>Shift+Enter</kbd>') + '</button></div>';
    if (r._skip === 'all')
      h += '<p class="sw-meta">코드 화면의 「같이 볼 ref」 로 ' + r.refs.length + '곳을 한 번에 찾는다(코드 화면 상한 9곳). 처음 여는 브랜치는 코드 화면이 스냅샷을 먼저 만들어 결과가 늦게 붙는다.</p>' +
           '<p class="sw-meta">' + esc(r.refs.join(' · ')) + '</p>';
    else if (r._skip === 'ref')
      h += '<p class="sw-meta">' + (r.files != null ? 'develop 대비 바뀐 파일이 ' + esc(r.tail.replace(/개$/, '')) + '개라' : 'develop 과 공통 조상이 없어') +
           ' 이 창은 이 브랜치를 찾지 않았다. 코드 화면은 그 브랜치 전체에서 찾는다. 처음 여는 브랜치는 코드 화면이 스냅샷을 먼저 만든다.</p>';
    else h += '<p class="sw-meta">' + esc(r.sub) + '</p>';
    return h;
  };

  /* ── 미리보기(결정 9·40·47, B22) — 머리는 행 칸으로, 몸통은 /search/preview ── */
  P.headHTML = function(r, forSheet){
    if (!r) return '<p class="sw-meta">고른 것이 없다</p>';
    if (r._more || r._pfall || r._pfmore) return '<p class="sw-meta">Enter 로 이 자리에서 펼친다</p>';
    if (r._herego) return '<h4>' + esc(r.title) + '</h4><p class="sw-meta sw-dest"><kbd>Enter</kbd> <b>창을 닫고 만든 순 목록에서 이 글을 찾는다</b></p>';
    if (r._pf != null){
      var x = (window._inf && window._inf.row(r._pf)) || {snip: '', where: ''};
      return '<h4>' + esc(x.where || (window._inf ? window._inf.name() : '')) + '</h4><p>' + x.snip + '</p>' +
        '<p class="sw-meta sw-dest">' + (forSheet ? '누르면 ' : '<kbd>Enter</kbd> ') + '<b>화면에서 이 자리로</b> — 창을 닫고 접힌 곳은 펴서 데려간다</p>';
    }
    if (r._rq) return '<h4>「' + esc(r.title) + '」</h4><p class="sw-meta">Enter 로 다시 찾는다</p>';
    if (r._skip) return this.skipHeadHTML(r, forSheet);
    var d = S.dest(r), where = '', repo = repoOf(r.key), ps = r.places && r.places.length ? r.places : null;
    if (ps){
      /* 자리 줄(#1722 9절) — 대표 자리 이름과 커밋 8자(미커밋은 「작업 트리」) */
      var p0 = ps[0], pl = r.kind === 'file' ? null : (p0.line == null ? r.line : p0.line);
      where = S.placeWhere(p0, r.kind === 'file' ? r.loc || '' : r.tail || '', pl);
    } else if (r._pc) where = [r._pc.label, r._pc.state].filter(Boolean).join(' · ') || r._pc.name;
    else if (r.loc && (r.kind === 'file' || S.classOf(r.kind) === 'name' || r.kind === 'code'))
      where = (repo ? repo + ' · ' : '') + (r.kind === 'code' ? r.tail || '' : r.loc) + (r.line ? ':' + r.line : '');
    var h = '<h4>' + esc(r.title) + '</h4>' + (where ? '<p class="sw-meta sw-path">' + esc(where).replace(/\//g, '/<wbr>') + (r.when ? ' · ' + esc(S.timeLabel(r.when)) : '') + '</p>' : '');
    if (r.stale) h += '<p class="sw-meta sw-stale">' + icon('warning_amber') + '옛 색인(' + esc(String(r.ref || '').slice(0, 8)) + ')의 줄이다. Enter 는 그 기준의 줄을 연다</p>';
    h += '<p class="sw-meta sw-dest">' + (forSheet ? '「열기」를 누르면 ' : '<kbd>Enter</kbd> ') + '<b>' + esc(S.say(d)) + '</b>' + (d.newtab || d.dl || d.run || !d.href ? '' : ' — 지금 화면을 떠난다' +
         (S.classOf(r.kind) === 'doc' ? '. 문서 맨 위 줄에서 이 화면으로 돌아온다' : '')) + '</p>';
    h += '<div class="sw-acts"><button class="sw-btn sw-primary" type="button" data-act="open">' + (r._pc ? '열기' : d.run ? '누르기' : d.inplace ? '하기' : '열기') + (forSheet ? '' : '<kbd>Enter</kbd>') + '</button>' +
      (d.newtab || d.run || !d.href ? '' : '<button class="sw-btn" type="button" data-act="newtab">새 탭' + (forSheet ? '' : '<kbd>Shift+Enter</kbd>') + '</button>') +
      (d.path ? '<button class="sw-btn" type="button" data-act="copy">' + esc(d.copy || '경로 복사') + (forSheet ? '' : '<kbd>Alt+Enter</kbd>') + '</button>' : '') +
      (d.alt && !d.alt.talk ? '<button class="sw-btn" type="button" data-act="alt">' + esc(d.alt.label) + '</button>' : '') +
      (d.alt && d.alt.talk ? '<button class="sw-btn" type="button" data-act="talk">' + esc(d.alt.label) + (forSheet ? '' : '<kbd>Alt+T</kbd>') + '</button>' : '') + '</div>';
    if (ps) h += placesHTML(r);
    if (r.copies_at && r.copies_at.length)
      h += '<p class="sw-meta">같은 파일의 사본 ' + r.copies_at.length + '곳: ' + r.copies_at.map(function(c){ return esc(c.place + ' ' + c.loc); }).join(', ') + '</p>';
    if ((r.kind === 'talk' || r.kind === 'session') && r.loc) h += '<div class="sw-talk"><p>' + snip(r.loc, this.st.q) + '</p></div>';
    else if ((r._c === 'text' || r._c === 'issue') && r.loc) h += '<p>' + snip(r.loc, this.st.q) + '</p>';
    return h;
  };
  P.preview = function(target, forSheet){
    var r = this.flat[this.st.sel], box = target || this.pv, me = this;
    var id = r ? rowId(r) || '' : '';
    if (!target && this.pvKey === id && this.pvGen === this.gen) return;
    if (!target){ this.pvKey = id; this.pvGen = this.gen; }
    box.innerHTML = this.headHTML(r, forSheet) + '<div class="sw-pvbody"></div>';
    if (!r || !r.key || r._rq || r._more || r._act || r._run || r._goall || r._gotab || r._pc || r._skip || isPf(r)) return;
    if (this.pvctl) this.pvctl.abort();
    var ctl = this.pvctl = new AbortController();
    var pq = {key: r.key || '', kind: r.kind || '', href: r.href || '', line: r.line || '', q: this.st.q.trim()};
    /* 워크트리 자리는 작업 사본을 읽게 디렉터리와 저장소 경로를 함께 싣는다(#1722 D10 미리보기) — href 로 읽으면 커밋본이다 */
    var p0 = r.places && r.places[0];
    if (p0 && p0.kind === 'worktree' && p0.dir){
      var wt = {dir: p0.dir, path: r.kind === 'file' ? r.loc || '' : r.tail || ''};
      pq.dir = wt.dir; pq.path = wt.path;
    }
    var u = WDB + '/search/preview?' + new URLSearchParams(pq);
    fetch(u, {cache: 'no-store', credentials: 'same-origin', signal: ctl.signal})
      .then(function(x){ return x.ok ? x.text() : ''; })
      .then(function(t){
        var b = box.querySelector('.sw-pvbody');
        if (!b || !(target || me.pvKey === id)) return;
        b.innerHTML = t;
        /* 몸통의 링크(문서 절 목록·원문·브랜드별 열기, #2203)는 접두 없는 콘솔 안 경로다 — 팀 접두를 붙인다 */
        Array.prototype.forEach.call(b.querySelectorAll('a[href^="/"]'), function(a){ a.setAttribute('href', app(a.getAttribute('href'))); });
      })
      .catch(function(){});
  };

  /* Alt+G — 거르기 줄을 펴고 첫 칸으로, 다시 누르거나 Esc 면 접고 검색 칸으로(이슈 #20278). 폰은 단추와 같은 시트다 */
  P.filtersKey = function(){
    if (isPhone()){ this.filterSheet(); return; }
    this.st.filters = !this.st.filters; this.render();
    var to = this.st.filters && this.root.querySelector('.sw-filters input');
    (to || this.inp).focus({preventScroll: true});
  };

  /* ── 키(결정 23, B21) ── */
  P.key = function(e){
    var a = S.keyAct(e), st = this.st, n = this.flat.length;
    if (!a) return;
    this.toast('');
    e.preventDefault();
    if (a.act === 'first' || a.act === 'last'){ this.select(a.act === 'last' ? n - 1 : 0); return; }
    if (a.act === 'move'){ if (n) this.select(st.sel < 0 ? (a.d > 0 ? 0 : n - 1) : (st.sel + a.d + n) % n); return; }
    if (a.act === 'tab'){
      var to = this.tabOrder(), i = to.indexOf(this.effTab());
      this.setTab(to[(i + a.d + to.length) % to.length]);
      return;
    }
    if (a.act === 'esc'){
      if (st.filters){ st.filters = false; this.render(); this.inp.focus({preventScroll: true}); return; }
      if (this.mode === 'win') this.close(true);
      return;
    }
    if (a.act === 'preview'){ st.prev = !st.prev; this.pvKey = null; this.render(); return; }
    if (a.act === 'filters'){ this.filtersKey(); return; }
    if (a.act === 'inc'){ this.setInc(!st.inc); return; }
    if (a.act === 'hist'){ this.history(a.d); return; }
    /* Alt+K — 어느 탭에서나 경로 칸으로(폰은 거르기 시트, 이슈 #1720 D13). 경로 칸 안의 Alt+K 는 검색 칸으로(위 keydown) */
    if (a.act === 'path'){ this.pathFocus(); return; }
    if (a.act === 'opt'){
      if (this.effTab() === 'act'){ this.toast('동작 탭에는 단추가 닿지 않는다'); return; }
      this.setOpt(a.o);
      return;
    }
    this.activate(a.act);
  };

  /* 검색어 기록(Alt+↑ 앞 것 · Alt+↓ 뒤 것 — IntelliJ 검색 칸 기록). 이 창에서 연 질의와 서버의 최근 찾은 말을 잇는다.
     기록을 걷기 전에 치던 말은 Alt+↓ 로 끝까지 내려오면 돌아온다 */
  var recentQ = [];
  P.history = function(d){
    var st = this.st, seen = {}, list = [];
    recentQ.concat((L0 && L0.queries) || []).forEach(function(q){ if (q && !seen[q]){ seen[q] = 1; list.push(q); } });
    if (!list.length){ this.toast('찾은 말 기록이 없다'); return; }
    if (st.hi < 0) st.draft = st.q;
    var hi = Math.max(-1, Math.min(list.length - 1, st.hi + d));
    if (hi === st.hi) return;
    st.hi = hi;
    st.q = hi < 0 ? st.draft : list[hi];
    this.inp.value = st.q; st.noAlt = false; st.moved = false;
    this.kick();
  };

  /* 열기·새 탭·경로 복사·「develop 에서 열기」(결정 23·39·47). 연 것은 열기 직전 기록한다 */
  P.activate = function(how){
    var r = this.flat[this.st.sel], st = this.st, me = this;
    if (!r) return;
    /* 화면 안 줄(판단 7) — 창을 닫고(포커스를 되돌리면 스크롤이 흔들린다) 그 자리로. 새 탭·복사는 없다 */
    if (isPf(r)){
      if (how !== 'open' && how !== 'newtab') return;
      if (r._herego){ var H = this.hereList(), hq = st.q.trim(); this.close(false, function(){ H.apply(hq); }); return; }
      if (r._pfall){ this.setTab('page'); return; }
      if (r._pfmore){ st.pfLim = (st.pfLim || PF_PAGE) + PF_PAGE; st.moved = true; this.render(); return; }
      if (window._inf){ this.close(false); window._inf.land(r._pf); }
      return;
    }
    /* 대화 면(판단 81, Alt+T) — 이슈 결과에서만(`S.talkDest`). 그 밖의 결과는 이동 없이 알림만. `d.alt`(「develop 에서 열기」)와 따로 부른다 */
    var talk = how === 'talk' ? S.talkDest(r) : null;
    if (how === 'talk' && !talk){ this.toast('대화 면은 이슈 결과에서 연다'); return; }
    if (r._more){ S.expand(this.v, r._more); st.moved = true; this.render(); return; }
    if (r._skip === 'head'){ S.expand(this.v, 'skip'); st.moved = true; this.render(); return; }
    if (r._rq){ this.inp.value = r.title; st.q = r.title; this.kick(); return; }
    if (r._goall){ this.setTab('all'); return; }
    if (r._gotab){ this.setTab(r._gotab); return; }
    var d = S.dest(r), q = st.q.trim();
    if (q){ recentQ = [q].concat(recentQ.filter(function(x){ return x !== q; })).slice(0, 50); }
    if (talk){
      beacon(r, q, st.sel, this.sid, 'open');
      this.close(false, this.going(talk));
      return;
    }
    if (how === 'copy'){
      var path = d.path || (location.origin + app(d.href));
      try { navigator.clipboard.writeText(path); } catch (_) {}
      beacon(r, q, st.sel, this.sid, 'copy');
      this.toast((d.copy ? '주소를' : '경로를') + ' 복사했다: ' + path);
      return;
    }
    if (r._act){
      var el = r._act;
      this.close(true, function(){ if (window._palette && window._palette.run) window._palette.run(el); });
      return;
    }
    if (r._run){ this.close(false, function(){ r._run(); }); return; }
    if (r._pc){
      beacon(r, q, st.sel, this.sid, 'open');
      pcOpened(r);
      var pc = r._pc, win = pc.kind === 'windows', run = function(){ window.wdTermOpen(pc.name, pc.kind, me.root.querySelector('.sw-main'), pc.rdp); };
      /* 윈도우 줄은 창을 안 닫는다 — 링크가 열렸는지 모르니 안내와 「주소 복사」가 그 아래에 남는다(판단 29) */
      if (win) run(); else this.close(true, run);
      return;
    }
    var href = how === 'alt' && d.alt ? d.alt.href : d.href;
    if (!href) return;
    beacon(r, q, st.sel, this.sid, how === 'newtab' || d.newtab ? 'newtab' : 'open');
    if (window.wdTermOpen) window.wdTermOpen.moved(app(href));
    if (how === 'newtab' || d.newtab){ window.open(app(href), '_blank', 'noopener'); return; }
    this.close(false, this.going(href));
  };
  P.toPage = function(){
    var p = {q: this.st.q, tab: this.st.tab === 'page' ? 'all' : this.st.tab};
    if ((this.st.path || '').trim()) p.g = this.st.path.trim();
    go(app(/*app*/'/search?' + new URLSearchParams(p)));
  };

  /* 알림(결정 58) — 창 안 바닥 줄 위에 3초, 다음 글쇠·누름에 사라진다. 들고 남은 `esqFeel.enter`·`leave`(이슈 #20186) —
     숨김은 leave 가 끝난 뒤다. 빠지는 도중 새 알림이 오면 새 알림이 이긴다(세대 `tg`), 보이는 채 글만 바뀌면 다시 안 들어온다 */
  P.toast = function(msg){
    var t = this.root.querySelector('.sw-toast'), me = this, EF = window.esqFeel;
    if (!t) return;
    clearTimeout(this.tt);
    if (!msg){ this.toastOut(t); return; }
    var was = !t.hidden && !this.tOut;
    this.tg = (this.tg || 0) + 1; this.tOut = false;
    t.textContent = msg; t.hidden = false;
    if (!was){ t.style.opacity = ''; t.style.transform = ''; if (EF) EF.enter(t); }
    this.tt = setTimeout(function(){ me.toastOut(t); }, TOAST_MS);
  };
  P.toastOut = function(t){
    if (t.hidden || this.tOut) return;
    var me = this, g = this.tg, EF = window.esqFeel;
    this.tOut = true;
    (EF ? EF.leave(t) : {then: function(f){ f(); }}).then(function(){
      if (me.tg !== g) return;
      me.tOut = false; t.hidden = true; t.style.opacity = ''; t.style.transform = '';   /* 다음 들어옴이 0 에서 시작하게 */
    });
  };

  /* ── 폰(13절): 목록 좌우 넘김 = 종류 바꾸기, 길게 누르기 = 미리보기·열기 시트 ──
     손맛은 공용 모듈 `esqFeel`(이슈 #20186), 값은 `esqFeel.K` 한 곳. 넘김은 누르는 순간(capture) 목록에 `drag()` 를 묶고 손짓이
     끝나면(문서 capture pointerup·pointercancel, 끌기 없는 누름 포함) 다음 틱에 푼다 — Motion·대체 경로의 onEnd 가 그 pointerup 을
     받은 뒤다. 안 풀면 묶음이 쌓여 한 손짓에 시작이 여러 번 온다. 왼쪽 가장자리 `K.edge` 안의 누름은 묶지 않는다(OS 뒤로 가기 몫).
     첫 `K.slop` 움직임이 세로였으면 넘김이 아니다(브라우저가 굴림으로 가져가면 onCancel). 놓으면 행 폭 `K.swipe` 넘게, 또는
     놓는 순간의 속도(누른 때부터의 평균이 아니다)가 같은 쪽으로 `K.flingV` 이상이고 `K.flingMin` 넘게 움직였으면 옆 종류로
     스프링한 뒤 탭을 바꾸고, 아니면 제자리 스프링. 넘김 문턱을 넘나들 때 넘어갈 탭 이름에 `crossed`(진동 포함).
     길게 누르기는 지금 타이머(`K.hold`)가 발동하고 `esqFeel.hold(row)` 진행을 함께 시작·되감는다(`K.slop` 넘게 움직이거나 먼저 놓으면). */
  P.gestures = function(){
    var me = this, L = this.list, EF = window.esqFeel;
    if (!EF) return;
    var K = EF.K, F = EF.follow(L, 'x'), g = null, later = null;
    function tabEl(t){ return t ? me.root.querySelector('.sw-tab[data-tab="' + t + '"]') : null; }
    /* 이 쪽으로 넘기면 갈 종류 — 끝 탭 너머는 null */
    function side(off){
      var to = me.tabOrder(), i = to.indexOf(me.effTab()), ni = i + (off < 0 ? 1 : -1);
      return i >= 0 && ni >= 0 && ni < to.length ? to[ni] : null;
    }
    function back(s, v){
      if (s.cx){ EF.cross(s.cx, false); s.cx = null; }
      F.to(0, {velocity: v});
    }
    function bind(s){
      var to = me.tabOrder(), i = to.indexOf(me.effTab());
      s.unbind = EF.drag(L, {axis: 'x', follow: F, min: i >= 0 && i === to.length - 1 ? 0 : null, max: i === 0 ? 0 : null,
        gate: function(){ return s.lock === 'x'; },     /* 첫 `K.slop` 이 가로로 정해지기 전엔 목록이 옆으로 밀리지 않는다 */
        onStart: function(){ s.w = L.getBoundingClientRect().width || 1; },
        onMove: function(off){
          if (s.lock !== 'x') return;
          var el = tabEl(side(off));
          if (s.cx && s.cx !== el) EF.cross(s.cx, false);
          s.cx = el;
          if (el) EF.cross(el, Math.abs(off) >= s.w * K.swipe);
        },
        onEnd: function(off, v){
          if (s.lock === 'x') me.lpFired = true;    /* 가로 손짓만 뒤따르는 누름을 삼킨다 — 3~7px 흔들린 누름은 행을 연다 */
          var a = Math.abs(off), nt = side(off), el = s.cx;
          var ok = s.lock === 'x' && (a >= s.w * K.swipe || (off * v > 0 && Math.abs(v) >= K.flingV && a >= K.flingMin));
          if (!ok || !nt){ back(s, v); return; }
          s.cx = null;
          F.to(off < 0 ? -s.w : s.w, {velocity: v}).then(function(done){
            if (el) el.classList.remove('crossed');      /* 문턱 되넘김이 아니다 — 진동 없이 뗀다 */
            if (!done) return;                            /* 다시 잡혔다 — 새 손짓이 이어 간다 */
            me.setTab(nt); F.set(0);
          });
        },
        onCancel: function(){ if (s.lock === 'x') me.lpFired = true; back(s, 0); }});
    }
    function flush(){ if (later){ var u = later; later = null; u(); } }
    /* 브라우저가 가져간 손짓 — 떼기와 같이 지금 손짓의 묶음·누르기 타이머를 걷을 뿐 아무것도 열지 않는다. 듣는 동안은 늘 `g` 가 그
       손짓이라(`finish` 가 떼고 나서 비운다) 손짓마다 따로 만들지 않고 이 하나를 건다 — 저장이 없는 취소 처리기라는 이름으로
       (그물 `test_issue149.TestNoScreenSlipsBack`) */
    function cancel(ev){ if (g && ev.pointerId === g.id) finish(g); }
    function finish(s){
      if (s.timer){ clearTimeout(s.timer); s.timer = null; s.H.cancel(); }
      document.removeEventListener('pointerup', s.up, true);
      document.removeEventListener('pointercancel', cancel, true);
      if (g === s) g = null;
      if (s.unbind){ flush(); later = s.unbind; s.unbind = null; setTimeout(flush, 0); }
    }
    L.addEventListener('pointerdown', function(e){
      if (!isPhone() || e.isPrimary === false) return;
      if (g) finish(g);
      flush();                                     /* 앞 손짓의 묶음은 새 묶음 전에 걷는다 */
      var row = e.target.closest('.sw-row'), s = g = {id: e.pointerId, x: e.clientX, y: e.clientY, lock: null, cx: null, w: 1};
      me.lpFired = false;
      if (e.clientX >= K.edge) bind(s);
      if (row && !row.classList.contains('sw-more') && !row.classList.contains('sw-pf') && !e.target.closest('[data-mb]')){
        var rec = me.flat && me.flat[+row.getAttribute('data-i')];
        s.row = row; s.key = rec && rec.key != null ? rowId(rec) : null; s.H = EF.hold(row);
        s.timer = setTimeout(function(){
          s.timer = null; s.H.end(); me.lpFired = true; EF.buzz(); me.sheet(+row.getAttribute('data-i'));
        }, K.hold);
      }
      /* 가로로 정해진 손짓은 뗀 순간(문서 capture) 뒤따르는 click 을 삼킨다 — 마우스는 끈 뒤에도 click 을 내는데 끌기 엔진의 onEnd 는
         그 click 보다 늦게 올 수 있다(사본 콘솔 실측 24ms 뒤 — 그사이 줄 「열기」가 창을 닫았다, 이슈 #20355) */
      s.up = function(ev){ if (ev.pointerId !== s.id) return; if (s.lock === 'x') me.lpFired = true; finish(s); };
      document.addEventListener('pointerup', s.up, true);
      document.addEventListener('pointercancel', cancel, true);
    }, true);
    /* 누르는 사이 목록이 다시 그려지면(늦은 조각·「화면 안」 다시 세기 — 사본 콘솔 실측) 누른 행 노드를 같은 결과(열쇠)의 새 자리에
       옮겨 심고 새 행의 글·속성을 입힌다 — 진행(`holding`·`--hold`)이 끊기지 않고, 발동은 그 행의 지금 `data-i` 를 연다. 결과가
       빠졌으면 진행을 끝내고 발동도 거둔다(옛 번호는 이제 다른 결과다) */
    me.reHold = function(){
      var s = g;
      if (!s || !s.timer || !s.row || s.row.isConnected) return;
      var j = s.key != null ? me.flat.findIndex(function(x){ return !!x && rowId(x) === s.key; }) : +s.row.getAttribute('data-i');
      var nr = j >= 0 ? L.querySelector('.sw-row[data-i="' + j + '"]') : null, o = s.row;
      if (!nr){ s.row = null; s.H.end(); clearTimeout(s.timer); s.timer = null; return; }   /* 누른 결과가 빠졌다 — 다른 결과를 열지 않는다 */
      var h = o.style.getPropertyValue('--hold');
      Array.prototype.slice.call(o.attributes).forEach(function(x){ o.removeAttribute(x.name); });
      Array.prototype.slice.call(nr.attributes).forEach(function(x){ o.setAttribute(x.name, x.value); });
      o.classList.add('holding'); if (h) o.style.setProperty('--hold', h);
      o.innerHTML = nr.innerHTML;
      nr.parentNode.replaceChild(o, nr);
    };
    L.addEventListener('pointermove', function(e){
      var s = g;
      if (!s || e.pointerId !== s.id) return;
      var mx = e.clientX - s.x, my = e.clientY - s.y;
      if (s.timer && Math.sqrt(mx * mx + my * my) > K.slop){ clearTimeout(s.timer); s.timer = null; s.H.cancel(); }
      if (!s.lock && Math.max(Math.abs(mx), Math.abs(my)) >= K.slop) s.lock = Math.abs(mx) > Math.abs(my) ? 'x' : 'y';
    });
    L.addEventListener('contextmenu', function(e){ if (isPhone()) e.preventDefault(); });
  };
  /* 시트는 고른 행 하나에만 묶인다: 제목·「열기」·Enter 가 같은 물건이다(결정 27) */
  P.sheet = function(i){
    var r = this.flat[i], me = this;
    if (!r || r._more || r._rq || r._skip === 'head' || isPf(r)) return;
    this.st.sel = i; this.st.moved = true; this.mark(); this.toast('');
    var s = sheetEl();
    s.innerHTML = '<div class="sw-grab"></div><div class="sw-pv"></div><button class="sw-btn sw-sheetclose" type="button" data-sheet="close">닫기</button>';
    this.preview(s.querySelector('.sw-pv'), true);
    openSheet();
    s.onclick = function(e){
      if (e.target.closest('[data-sheet=close]')){ closeSheet(); return; }
      var pl = e.target.closest('[data-place]');
      if (pl){ e.preventDefault(); closeSheet(); me.st.sel = i; me.openPlace(+pl.getAttribute('data-place'), e); return; }
      var a = e.target.closest('[data-act]');
      if (!a) return;
      closeSheet();
      me.st.sel = i;
      me.activate(a.getAttribute('data-act'));
    };
    s.onchange = null;
  };
  /* 폰 거르기 시트 — 맨 위가 경로 칸이다(이슈 #1720 D5). `focusPath` 면 그 칸에 커서(머리 칩·Alt+K·「경로 고치기」) */
  P.filterSheet = function(focusPath){
    var me = this, s = sheetEl();
    s.innerHTML = '<div class="sw-grab"></div><h4>필터 — ' + esc(tabWord(this.effTab())) + '</h4>' +
      '<label class="sw-spathl">' + icon('folder_open') + '<span>경로</span></label>' +
      '<input class="sw-spath" type="search" aria-label="경로" placeholder="경로 — devicerelay, *.java" enterkeyhint="search" autocapitalize="off" autocomplete="off" spellcheck="false" maxlength="200">' +
      '<p class="sw-meta">' + esc(PATH_SHEET_HELP) + '</p>' +
      '<button class="sw-lnk sw-spathclr" type="button" data-sheet="path-clear">경로 풀기</button>' +
      '<div class="sw-filters">' + this.filtersHTML() +
      '<label><input type="checkbox" data-sinc' + (this.st.inc ? ' checked' : '') + '> 스냅샷 사본까지</label></div>' +
      '<button class="sw-btn sw-sheetclose" type="button" data-sheet="close">닫기</button>';
    var sp = s.querySelector('.sw-spath');
    sp.value = this.st.path || '';
    sp.addEventListener('input', function(){ me.st.path = sp.value; me.pathIn.value = sp.value; me.keepPath(); me.kick(true); });
    sp.addEventListener('keydown', function(e){ if (e.key === 'Enter' && !e.isComposing){ e.preventDefault(); closeSheet(); } });
    openSheet();
    if (focusPath){ sp.focus(); sp.select(); }
    s.onclick = function(e){
      if (e.target.closest('[data-sheet=close]')) closeSheet();
      else if (e.target.closest('[data-sheet=path-clear]')){ sp.value = ''; me.setPath(''); }
    };
    s.onchange = function(e){
      var t = e.target;
      if (t.hasAttribute('data-sinc')) me.setInc(t.checked);
      var f = t.getAttribute('data-f');
      if (f) me.setFilt(f, t.checked);
    };
  };

  /* ── 창 층 하나(데스크톱: 어느 화면 위든 뜨는 창, 폰: 전체 화면 층) ── */
  var layer = null, cur = null, back = null, sheetAt = 0, sheetFrom = null;
  var kept = false, rew = false;      /* 되살린 창이 떠 있다 · 시트의 칸을 걷는 중 — `close`·`again` */
  function sheetEl(){ ensure(); return document.getElementById('sw-sheet'); }
  function sheetOpen(){ var s = document.getElementById('sw-sheet'); return !!(s && s.classList.contains('open')); }
  function openSheet(){
    var s = document.getElementById('sw-sheet'), sc = document.getElementById('sw-sheet-scrim');
    sheetAt = Date.now(); sheetFrom = document.activeElement;
    s.classList.add('open'); sc.classList.add('open'); s.setAttribute('aria-hidden', 'false');
    /* 되살린 창에는 제 기록 칸이 없다 — 시트가 하나 쌓아 뒤로 한 번이 시트만 닫게 한다 */
    if (kept && !ownSlot()) try { history.pushState({sw: 1}, '', location.href); } catch (_) {}
  }
  function closeSheet(){
    var s = document.getElementById('sw-sheet'), sc = document.getElementById('sw-sheet-scrim');
    if (!s) return false;
    var was = s.classList.contains('open');
    s.classList.remove('open'); sc.classList.remove('open'); s.setAttribute('aria-hidden', 'true');
    if (was && kept) setTimeout(unsheet, 0);
    return was;
  }
  function ownSlot(){ return !!(history.state && history.state.sw); }
  /* 되살린 창의 시트가 손으로 닫혔다 — 시트가 쌓은 칸을 걷는다. 그 틱에 창까지 닫혔으면(결과로 감) `close` 가 걷었다 */
  function unsheet(){ if (kept && !rew && !sheetOpen() && ownSlot()){ rew = true; try { history.back(); } catch (_) {} } }
  function ensure(){
    if (layer) return;
    layer = document.createElement('div');
    layer.className = 'sw-layer'; layer.hidden = true;
    /* 화면 신선도(이슈 #20004) — 닫아도 칸 값(검색어·경로·거르기)이 남아 fresh.js 가 「친 것 있음」으로 영영 바쁘다고 본다.
       창의 칸은 화면 글이 아니라 빼고, 창이 열려 칠 때는 포커스가 바쁨을 잡는다. 폰 거르기 시트도 같다 */
    layer.setAttribute('data-fresh-ignore', '');
    layer.setAttribute('role', 'dialog'); layer.setAttribute('aria-modal', 'true'); layer.setAttribute('aria-label', '검색');
    layer.innerHTML = '<div class="sw-scrim" data-close></div><div id="sw-win"></div>';
    document.body.appendChild(layer);
    var sc = document.createElement('div'); sc.id = 'sw-sheet-scrim'; sc.className = 'sw-sheet-scrim';
    var sh = document.createElement('div'); sh.id = 'sw-sheet'; sh.className = 'sw-sheet';
    sh.setAttribute('data-fresh-ignore', '');
    sh.setAttribute('role', 'dialog'); sh.setAttribute('aria-label', '미리보기와 열기'); sh.setAttribute('aria-hidden', 'true');
    document.body.appendChild(sc); document.body.appendChild(sh);
    /* 길게 누르기로 시트가 열린 직후 손을 떼면 그 자리(막)에 click 이 떨어진다 — 연 지 400ms 안의 막 click 은 버린다 */
    sc.addEventListener('click', function(){ if (Date.now() - sheetAt < 400) return; closeSheet(); });
    layer.addEventListener('click', function(e){ if (e.target.hasAttribute('data-close')) close(true); });
    cur = new SW(document.getElementById('sw-win'), 'win');
  }
  function isOpen(){ return !!(layer && !layer.hidden); }
  /* 보이는 목록 거르기 칸의 글(앞뒤 공백 뗌) — 없으면 '' */
  function filterText(){
    var fs = document.querySelectorAll('[data-wd-filter]');
    for (var i = 0; i < fs.length; i++){
      var v = (fs[i].value || '').trim();
      if (v && fs[i].offsetParent !== null) return v;
    }
    return '';
  }
  /* 창을 연다(결정 1·2·19·43) — 지난 질의·종류가 고른 채 남고(같은 브라우저 탭 안), 「사본까지」는 열 때마다 꺼진다 */
  function open(tab, opt){
    ensure(); cur.shot = null; cur.st.pick = null;
    if (tab === 'page' && !window._inf) tab = null;        /* 엔진(infind.js)이 없으면 「화면 안」도 없다 */
    var sw = cur, st = sw.st, last = ss('sw.last') || {};
    var a = document.activeElement, opening = !isOpen();
    if (opening){
      back = a && a !== document.body && !(opt && opt.noback) ? a : null;     /* noback — 닫을 때 커서를 돌려보내지 않는다(이슈 #20619) */
      sw.acts = window._palette && window._palette.collect ? window._palette.collect(back) : [];
      /* 화면의 목록 거르기 칸(ui.filter_box, 이슈 #20007 판 3)에 글이 있으면 그 글로 연다 — 거르던 낱말을 그대로 넓게 찾는
         길이다(판단 39). 글을 준 열기(opt.q)처럼 탭은 「전체」(결정 이력 8). 보이는(offsetParent) 칸만 — 숨은 판의 칸은 안 본다 */
      var oq = opt && opt.q != null ? opt.q : (filterText() || null);
      st.q = oq != null ? oq : (last.q || '');
      st.tab = tab || (oq != null ? 'all' : last.tab) || 'all';
      var so = savedOpts();
      st.inc = false; st.filters = false; st.filt = so.filt; st.over = {}; st.bo = boFrom(so.bo); st.path = savedPath(); st.moved = false; st.noAlt = false; st.hi = -1; st.via = null;
      sw.pathIn.value = st.path;
      sw.sid = Math.random().toString(36).slice(2, 12);
      layer.hidden = false;
      document.documentElement.classList.add('sw-open');
      if (isPhone()){ try { history.pushState({sw: 1}, '', location.href); } catch (_) {} }
    } else if (tab){ st.tab = tab; }
    if (opt && opt.via){
      /* 종류 바로 열기(이슈 #1449) — 클래스(Ctrl+N)는 코드 이름 탭의 타입만, 심볼(Ctrl+Alt+Shift+N)은 기억한 거르기 그대로.
         이 「타입만」 은 기억(filt) 위에 잠시 덧씌운 층(over)이다 — 탭을 바꾸면 걷히고, 칸을 직접 누르면 그때 기억으로 접힌다 */
      st.over = {};
      if (opt.only) FILT.name.forEach(function(x){ st.over[x[0]] = x[0] === opt.only; });
      st.via = opt.via;
    }
    sw.inp.value = st.q;
    if (opening) sw.top = L0 ? topPc() : l0failed ? false : null;
    /* 화면 안 색인을 조각 나눠 미리 짓는다(판단 46) — 닫혀 있는 동안 바뀐 화면(편 접이·고른 탭)을 놓치지 않게 열 때마다 */
    if (opening && window._inf) window._inf.prime();
    sw.kick(false, true);
    sw.inp.focus(); sw.inp.select();
    if (opening) freshPcs();
    loadL0();
  }
  /* 원격 데스크톱 안내는 창과 함께 걷는다 — 숨은 채 남으면 그 쪽의 30초 새로 고침을 붙든다(`data-fresh-hold`) */
  function noteOff(){ var n = cur.root.querySelector('.to-note'); if (n) n.parentNode.removeChild(n); }
  /* `then` 은 닫은 뒤 할 일(고른 결과로 가기·화면 동작 누르기)이다. 폰은 연 때 쌓은 칸을 걷는 뒤로 가기가 늦게 끝나므로 그 popstate 뒤에
     한다 — 기다리지 않고 가면 폰 단계 껍데기(web/stage.js `coveredBack`)가 새 단계에 덮인 화면의 그 되감기를 사람의 뒤로로 읽어 방금 연
     화면을 걷는다(이슈 #20485). popstate 안에서 바로 하지 않고 다음 틱에 하는 까닭은 web/fab.js 의 `after` 와 같다(굴림 되살리기). 칸이
     없으면(데스크톱) 그 자리에서 한다. 되살린 창(`kept`)은 제 칸이 없고 폰 껍데기가 쥔 칸 위에 서 있다 — 결과로 떠나는 것이 아니면(`moves`) 닫았다고
     먼저 알려 그 칸을 걷게 하고, 다 걷은 뒤에 `then` 을 한다. 거꾸로 하면 동작이 연 시트의 칸까지 함께 되감겨 그 시트가 바로 닫힌다. `rew` 는 시트의 칸을 걷는 뒤로 가기가 도는 중이다: 한 번 더 물러서지 않고 그 popstate 를 기다린다 */
  function close(restore, fromPop, then){
    if (!isOpen()){ if (then) then(); return; }
    layer.hidden = true;
    document.documentElement.classList.remove('sw-open');
    if (cur.root) noteOff();
    closeSheet();
    clearInterval(cur.timer);
    if (cur.ctl) cur.ctl.abort();
    if (cur.pvctl) cur.pvctl.abort();
    cur.inp.blur();
    var own = !fromPop && history.state && history.state.sw, was = kept, run = then;
    if (was && !fromPop && !(then && then.moves)) run = function(){ var s = shell(); if (s) s.unfound(window, then); else if (then) then(); };
    kept = false;
    if (own && run) afterPop(run);
    if (own && !rew){ try { history.back(); } catch (_) {} }
    rew = false;
    if (restore && back && document.contains(back) && back.focus) back.focus({preventScroll: true});
    if (!own && run) run();
  }
  /* 되살린다(폰 껍데기가 뒤로로 이 칸을 드러낼 때) — 기록 칸을 안 쌓는다: 뒤로 온 때는 누름이 없어, 쌓으면 다음 뒤로가 관제소를 떠난다. 같은 문서에서
     다 받은 결과면 그린 목록과 굴린 자리 그대로, 아니면(쉬다 깬 칸·받다 만 결과) 같은 말로 다시 찾는다. 입력칸에 커서를 두지 않는다 —
     폰 자판이 결과를 가린다 */
  function again(s){
    if (!s || document.querySelector('[data-swpage]')) return false;
    ensure();
    var sw = cur, st = sw.st, same = sw.shot === s && sw.done && !sw.lost && sw.stopped == null;
    if (isOpen()) return true;
    back = null; kept = true; rew = false;
    layer.hidden = false;
    document.documentElement.classList.add('sw-open');
    layer.tabIndex = -1; layer.style.outline = 'none'; layer.focus({preventScroll: true});
    if (same){
      var at = sw.flat.findIndex(function(x){ return rowId(x) === s.pick; });
      if (at >= 0){ st.sel = at; st.moved = true; }
      sw.mark();
      return true;
    }
    sw.acts = window._palette && window._palette.collect ? window._palette.collect(null) : [];
    st.q = s.q || ''; st.tab = s.tab === 'page' && !window._inf ? 'all' : s.tab || 'all';
    st.bo = boFrom(s.bo || {}); st.path = s.path || ''; st.filt = s.filt || {}; st.over = s.over || {}; st.via = s.via || null; st.inc = !!s.inc;
    st.filters = false; st.moved = false; st.noAlt = false; st.hi = -1; st.pick = s.pick || null;
    sw.inp.value = st.q; sw.pathIn.value = st.path;
    sw.top = L0 ? topPc() : null;
    sw.sid = Math.random().toString(36).slice(2, 12);
    if (window._inf) window._inf.prime();
    sw.kick(false, true);
    loadL0();
    return true;
  }
  /* 다음 popstate 뒤에 한 번 — 안 오면(기록을 못 걷었다) 1초 뒤에 그래도 한다 */
  function afterPop(fn){
    var t = setTimeout(run, 1000);
    function run(){ clearTimeout(t); window.removeEventListener('popstate', pop); fn(); }
    function pop(){ window.removeEventListener('popstate', pop); clearTimeout(t); t = setTimeout(run, 0); }
    window.addEventListener('popstate', pop);
  }
  SW.prototype.close = function(restore, then){
    if (this.mode === 'win') close(restore, false, then);
    else if (then) then();
  };
  /* 폰 뒤로 가기(결정 44) — 시트가 열려 있으면 시트를, 아니면 층을 닫는다 */
  window.addEventListener('popstate', function(){
    if (!isOpen()) return;
    if (kept){ rew = false; closeSheet(); return; }      /* 되살린 창 위 시트의 칸이 걷혔다 — 창을 닫는 뒤로는 껍데기가 받는다 */
    if (closeSheet()){ try { history.pushState({sw: 1}, '', location.href); } catch (_) {} return; }
    close(true, true);
  });
  /* 겹친 층 Esc(이슈 #20292) — 창 안 시트가 열렸으면 시트 하나만 닫는다. 앞 층이 받았으면 비키고, 닫은 뒤 포커스는 시트를 연 자리로
     (없으면 창 검색 칸) */
  document.addEventListener('keydown', function(e){
    if (e.key !== 'Escape' || !isOpen()) return;
    if (!sheetOpen()){
      /* 창 안 입력칸 밖(거르기 단추·시트에서 돌아온 자리)의 Esc — 입력칸은 제 처리기(`P.key`)가 받는다. 여기서도 한 층만:
         거르기 줄이 열렸으면 그것을 닫고 검색 칸으로, 아니면 창을 닫는다 */
      var t = e.target, lost = !t || t === document.body || t === document.documentElement;
      if (!lost && !layer.contains(t)) return;
      if (!lost && t === cur.inp) return;                        /* 검색 칸 — 제 처리기(`P.key`)가 받는다 */
      if (!lost && t.closest && t.closest('textarea,select,[contenteditable],input:not([type=checkbox]):not([type=radio])')) return;
      if (!(window._kb0 ? window._kb0.takeEsc(e) : !e.defaultPrevented && (e.preventDefault(), true))) return;
      e.stopPropagation();
      if (cur && cur.st && cur.st.filters){ cur.st.filters = false; cur.render(); cur.inp.focus({preventScroll: true}); }
      else close(true);
      return;
    }
    if (!(window._kb0 ? window._kb0.takeEsc(e) : !e.defaultPrevented && (e.preventDefault(), true))) return;
    e.stopPropagation(); closeSheet();
    if (window._kb0) window._kb0.giveBack(document.getElementById('sw-sheet'), sheetFrom, cur && cur.inp);
  }, true);
  /* 머리 검색 단추(결정 4)·드로어 「검색」(11절 — 그대로, 누르면 창) — 스크립트가 있으면 창, 없으면 링크대로 /search.
     수정키 누름은 링크대로 */
  document.addEventListener('click', function(e){
    var a = e.target.closest && e.target.closest('[data-swopen], a.ditem');
    if (a && !a.hasAttribute('data-swopen') && a.getAttribute('href') !== WDB + '/search') return;   /* 드로어는 「검색」 칸만 */
    if (!a || e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    /* 폰 하단 「검색」 칸은 두 단계 누름이다(이슈 #20619, web/findpress.js) — 「지금 그대로」(데스크톱)면 아래로 간다 */
    var cell = a.matches('body>nav a.nsearch') ? a.parentNode : null;
    if (cell && window.wdFind && window.wdFind.press({mode: cell.getAttribute('data-find')})){ e.preventDefault(); return; }
    if (document.querySelector('[data-swpage]')){ var p = live.filter(function(x){ return x.mode === 'page'; })[0]; if (p){ e.preventDefault(); p.inp.focus(); p.inp.select(); return; } }
    e.preventDefault();
    var mt = document.getElementById('mtog'); if (mt && mt.checked) mt.checked = false;
    open();
  });

  /* 페이지 꼴(결정 41) — /search 의 자리에 같은 부품을 높게 놓고 옛 조각을 걷는다 */
  function mountPage(){
    var host = document.querySelector('[data-swpage]');
    if (!host || host.getAttribute('data-mounted')) return;
    host.setAttribute('data-mounted', '1');
    var fb = host.querySelector('.swfallback');
    if (fb) fb.parentNode.removeChild(fb);
    var box = document.createElement('div'); box.id = 'sw-page'; host.appendChild(box);
    var sw = new SW(box, 'page');
    sw.st.q = host.getAttribute('data-q') || ''; sw.st.tab = host.getAttribute('data-tab') || 'all';
    if (sw.st.tab === 'page') sw.st.tab = 'all';      /* 페이지 꼴에는 「화면 안」이 없다(판단 20) */
    /* 주소의 `g=` 가 이긴다(D32) — 없으면 이 브라우저 탭의 경로 */
    var up = new URLSearchParams(location.search), ug = up.get('g');
    sw.st.path = ug != null ? ug.slice(0, 200) : savedPath(); sw.pathIn.value = sw.st.path;
    /* 본문 손잡이(UX 결정 42, 이슈 #20137) — `g` 와 같은 규칙: 주소에 `c`·`w`·`mode` 가 하나라도 있으면 셋 다 주소가 정하고
       (없는 것은 끔), 하나도 없으면 이 브라우저가 기억한 값. 본문 탭 주소는 늘 `c` 를 싣는다(urlSync) — 나눈 주소가 받는 쪽의
       기억과 섞이지 않는다. 주소로 연 값은 기억에 쓰지 않는다(누를 때만 쓴다) */
    var ub = urlBo(up);
    if (ub) sw.st.bo = ub;
    sw.cont = host.hasAttribute('data-cont');
    sw.sid = Math.random().toString(36).slice(2, 12);
    sw.inp.value = sw.st.q;
    sw.inp.setAttribute('data-wd-find', '');        /* `/` 가 이 칸에 선다(keys.js focusSearch) */
    sw.kick();
    sw.inp.focus();
    loadL0();
  }
  /* 주소 조각 `#sw?q=…&tab=…` 로 창을 연 채 실린다 — 공유·캡처용 */
  function fromHash(){
    var h = location.hash || '';
    if (h.indexOf('#sw') !== 0) return;
    var p = new URLSearchParams(h.slice(h.indexOf('?') + 1 || h.length));
    open(p.get('tab') || 'all', {q: p.get('q') || ''});
  }
  function boot(){ mountPage(); fromHash(); (window.requestIdleCallback || function(f){ setTimeout(f, 800); })(function(){ loadL0(); }); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
  if (mqPhone && mqPhone.addEventListener) mqPhone.addEventListener('change', function(){ live.forEach(function(sw){ if (sw.isLive()) sw.render(); }); });

  /* 화면 조각이 바뀌어 화면 안 찾은 곳을 다시 센 뒤(판단 19), 또는 창을 열 때 기다리던 색인이 다 지어진 뒤 — 창이 열려 있으면
     다시 그린다(고름은 키로 남는다). 다른 탭도 그린다 — 탭 줄의 「화면 안」 수가 그때 붙는다 */
  if (window._inf && window._inf.onRecount) window._inf.onRecount(function(){
    if (!isOpen() || !cur || !cur.st.q.trim()) return;
    cur.render();
  });
  window._sw = {
    open: open, close: function(){ close(true); }, isOpen: isOpen,
    again: again, off: function(){ close(true, true); },      /* 폰 껍데기가 부른다 — 되살리기, 뒤로로 닫기(제 칸을 안 걷고 안 알린다) */
    toggleInc: function(){ if (isOpen()) cur.setInc(!cur.st.inc); },
    /* 종류 바로 열기 키(search.js jumpKey) — 그 종류로 열려 있을 때 같은 키를 또 누르면 사본까지(IntelliJ 와 같다) */
    jump: function(j){
      if (isOpen() && cur.st.via === j.id && cur.effTab() === j.tab){ cur.setInc(!cur.st.inc); return; }
      open(j.tab, {via: j.id, only: j.only || null});
    },
    tab: function(){ return isOpen() ? cur.effTab() : null; },
    /* 다른 자리(현황 PC 탭, web/termopen.js)에서 연 PC 도 「최근 연 것」에 남긴다 */
    opened: function(name, kind){ var row = S.pcRow(pcOf('pc:' + name) || {name: name, kind: kind}, inApp()); beacon(row, '', '', '', 'open'); pcOpened(row); }
  };
  /* 종류 바로 열기 키(이슈 #1449) — 캡처 단계에서 받는다(입력 칸 안에서도 산다, palette.js 의 Ctrl+K 와 같은 자리) */
  document.addEventListener('keydown', function(e){
    var j = S.jumpKey(e);
    if (!j) return;
    e.preventDefault(); e.stopPropagation();
    if (!e.repeat) window._sw.jump(j);
  }, true);
})(window, document);
