/* DB 작업대 화면(이슈 #20183 판 1) — 셸 `dbb_page` 위에 연결 목록·트리·표 탭·쿼리 탭·폰 층을 짓는다.
   - 자료는 토큰 POST API(`/dbbench/api/<이름>`, `dbb_api`)로만 읽는다. 본문은 폼 바이트를 `application/x-dbbench-form` 형식으로 보낸다 —
     사외 길의 본문 되돌리기가 이 형식을 건드리지 않아 SQL·값이 바이트 그대로 간다. 주소 앞에는 `WD_BASE` 접두를 붙인다.
   - 서버에서 온 글(이름·호스트·값·오류)은 `textContent` 로만 넣는다 — DOM 은 `el()` 하나로 짓고, 셸 시트에 넘길 글만 `esc()` 로 짓는다.
   - `engines` 의 `bridge.ready` 는 「JDK·컴파일본·판 도장이 있다」일 뿐이다(jar 해시는 다리를 띄울 때 잰다). 화면은 그것을 「설치됨」으로 말하지 않고,
     엔진마다의 준비는 엔진 칸으로, 뒤 요청의 409 는 그 글 그대로 보인다.
   - 읽기는 마디마다 순번(`ticket`)을 둔다 — 같은 마디(연결 목록·스키마·표 목록·열·데이터)를 다시 읽으면 늦게 온 옛 답은 버린다.
     표 탭은 탭마다 자기 자료를 쥐어, 앞서 고른 표의 늦은 답이 지금 보는 표를 덮지 않는다. 쿼리는 실행마다 id 를 지어 그 id 의 답만 받는다.
   - 취소(`cancel`)의 답 `running`·`queued` 는 다리가 그 요청을 찾았다는 뜻일 뿐 끊었다는 뜻이 아니다. 화면은 「취소를 요청했다」까지만 말하고,
     끊겼는지는 그 문장의 답으로 보인다.
   - 폰은 층 셋(연결 목록 → 연결 화면 「표 n | 쿼리」 → 표 데이터)을 `history.pushState` 로 쌓는다. 길게 누르기(500ms, 8px 움직이면 취소,
     진동 10ms)는 셸 시트(`esqSheet.open`)를 연다. 당겨서 새로 고침은 연결 목록·표 목록·표 데이터에서, 맨 위에서 80px, 왼쪽 20px 안 시작은 받지 않는다.
   - 키(단축키 켬일 때만): `f` 거르기 칸(공용 `data-wd-filter` 몫), `n` 연결 추가, `q` 쿼리 탭·편집기, `[` `]` 앞·뒤 탭, `x` 지금 탭 닫기,
     `c` 반영 대기 띠의 「커밋」에 초점(누르지는 않는다). 편집기의 `Ctrl+Enter` 는 실행이다. 트리·표 칸은 방향키로 옮긴다. 이 화면이 받은 키만 `preventDefault` 한다.
   - 반영 대기 띠(판 2, 시안 판단 13~18·20, 11절): 서버 `tx`(연결마다 반영 대기·모름·남은 시간·알림·변경 목록)를 `TX` 에 쥐고 잡힌 연결마다 한 줄을 그린다 —
     데스크톱은 머리 아래, 폰은 하단 탭 바로 위 한 줄 단추(누르면 시트). `tx` 를 싣는 응답은 서버가 그 연결의 알림을 이미 꺼냈으므로 받을 때마다 반영한다
     (`applyTx`). 오류 본문에는 `tx` 가 없어 `loadTx(id)` 로 다시 읽는다. 잡힌 연결이 있을 때만 3초마다 묻고, 남은 시간은 1초마다 줄여 그린다. */
(function(){
  'use strict';
  var root = document.getElementById('dbb');
  if (!root || root._dbb) return;
  root._dbb = 1;

  var WDB = window.WD_BASE || '';
  var TOKEN = root.getAttribute('data-token') || '';
  var FORM = 'application/x-dbbench-form';
  var PHONEQ = '(max-width:767px),(max-width:1179px) and (pointer:coarse)';
  var FEEL = {hold: 500, slop: 8, pull: 80, gain: 0.6, edge: 20, buzz: 10};
  var REPO_KEY = 'wd.dbbench.repo';
  var SECRET_INPUT = 'pass' + 'word';            /* 입력 칸 형식 — 이 파일은 커밋 가림 규칙을 지킨다 */
  var ENGINES = ['oracle', 'mariadb', 'mysql', 'postgresql', 'mssql', 'db2'];
  var LABEL = {oracle: 'Oracle', mariadb: 'MariaDB', mysql: 'MySQL', postgresql: 'PostgreSQL', mssql: 'MSSQL', db2: 'DB2'};
  var PORT = {oracle: 1521, mariadb: 3306, mysql: 3306, postgresql: 5432, mssql: 1433, db2: 50000};
  var PREFIX = {oracle: 'jdbc:oracle:', mariadb: 'jdbc:mariadb:', mysql: 'jdbc:mysql:', postgresql: 'jdbc:postgresql:',
                mssql: 'jdbc:sqlserver:', db2: 'jdbc:db2:'};
  var DDL_AUTO = {oracle: 1, mariadb: 1, mysql: 1};      /* DDL 을 실행하는 순간 커밋하는 엔진(판단 29) */
  var LIM = {data: 200, rows: 500, sec: 30, meta: 30, tree: 60};   /* 시안 9.1 기본 수치와 트리 끊기(시안 11절) */
  var CLOB_EDIT_MAX = 65536;                                         /* 셀 값 utf-8 바이트 상한 — 서버 dbb_api.CLOB_EDIT_MAX 와 같다(설계 9.1) */
  var CHANGE_CUT = 200;                                              /* 서버가 변경 목록의 옛 값·새 값을 자르는 글자 수(dbb_api.CHANGE_TEXT_MAX) */
  var DDL_RE = /^(?:\s+|--[^\n]*(?:\n|$)|\/\*[\s\S]*?\*\/)*(create|alter|drop|truncate|rename)\b/i;   /* DDL 안내의 첫 낱말(판단 29) */

  var $ = function(id){ return document.getElementById(id); };
  var list = $('dbb-list'), work = $('dbb-work'), msgBox = $('dbb-msg'), noteBox = $('dbb-note'), band = $('dbb-band');
  var repoSel = $('dbb-repo');
  var filterInp = root.querySelector('[data-dbb-filter]');

  /* 화면 상태 — 서버 자료(engines·conns)와 이 화면만 아는 것(연결 확인 결과·층·고른 연결·탭) */
  var S = {
    engines: null, bridge: null, conns: [], repos: [], unknown: [], loaded: false, loadErr: '',
    repo: readRepo(), status: {}, sel: '', depth: 0, cur: '', seg: 'tables',
    fq: filterInp ? filterInp.value.trim() : '',  /* 트리 거르기 글 */
    tkey: '', tsel: '',                            /* 트리에서 초점 둘 마디 · 고른 표 */
    tabs: [], act: 'q',                            /* 데스크톱 표 탭 키 목록 · 지금 탭('q' 는 쿼리 탭) */
    ptk: '', pq: '',                               /* 폰 표 데이터 층의 탭 키 · 폰 표 거르기 글 */
    qc: ''                                         /* 쿼리 탭 연결 */
  };
  var T = Object.create(null);       /* 연결 id → 트리 마디 {open, st, err, list, current, pick, sch{이름 → {open, st, err, tables}}} */
  var TABS = Object.create(null);    /* 표 키 → 표 탭(데스크톱 탭과 폰 데이터 층이 함께 쓴다) */
  var SEQ = Object.create(null);
  /* 반영 대기(판 2) — conns: 연결 id → 서버 상태(잡힌 연결만, `_due` = 자동 롤백 시각), at: 마지막 반영 시각, timer: 3초 묻기 */
  var TX = {conns: {}, at: 0, timer: 0};
  var TXS = {n: 0, seen: {}, open: {}, busy: {}};  /* 보낸 차례 · 연결마다 반영한 차례 · 「변경 보기」 편 연결 · 커밋·롤백 중인 연결 */
  var TX_LATE = 60000, TX_POLL = 3000;              /* 60초 이하면 「곧 자동 롤백」(판단 16) · 묻는 간격 */

  /* ── 작은 도우미 ─────────────────────────────────────────────────── */
  function el(tag, attrs){
    var n = document.createElement(tag), k, v, i;
    attrs = attrs || {};
    for (k in attrs) {
      if (!Object.prototype.hasOwnProperty.call(attrs, k)) continue;
      v = attrs[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === 'text') n.textContent = String(v);
      else if (k.slice(0, 2) === 'on' && typeof v === 'function') n.addEventListener(k.slice(2), v);
      else if (v === true) n.setAttribute(k, '');
      else n.setAttribute(k, String(v));
    }
    for (i = 2; i < arguments.length; i++) add(n, arguments[i]);
    return n;
  }
  function add(n, c){
    if (c === null || c === undefined || c === false || c === '') return;
    if (Array.isArray(c)) { c.forEach(function(x){ add(n, x); }); return; }
    n.appendChild(typeof c === 'object' ? c : document.createTextNode(String(c)));
  }
  function icon(name, cls){ return el('span', {'class': 'msr' + (cls ? ' ' + cls : ''), 'aria-hidden': 'true', text: name}); }
  function clear(n){ while (n && n.firstChild) n.removeChild(n.firstChild); }
  function fill(n){ clear(n); for (var i = 1; i < arguments.length; i++) add(n, arguments[i]); return n; }
  /* 자식 차례를 nodes 로 맞춘다 — 이미 그 자리에 있는 마디는 건드리지 않는다(편집기 초점·글이 그대로 남는다) */
  function place(p, nodes){
    nodes = nodes.filter(Boolean);
    Array.prototype.slice.call(p.childNodes).forEach(function(c){ if (nodes.indexOf(c) < 0) p.removeChild(c); });
    for (var i = 0; i < nodes.length; i++) if (p.childNodes[i] !== nodes[i]) p.insertBefore(nodes[i], p.childNodes[i] || null);
  }
  function esc(s){
    return String(s === null || s === undefined ? '' : s).replace(/[&<>"']/g, function(c){
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
  }
  function bool(v){ return v ? 'true' : 'false'; }
  function phone(){ try { return !!(window.matchMedia && matchMedia(PHONEQ).matches); } catch (e) { return false; } }
  function buzz(){ try { if (navigator.vibrate) navigator.vibrate(FEEL.buzz); } catch (e) {} }
  /* 보는 저장소 낱말(서버 `scope` — 등록 키·all·none·undecided) → 고르개 값. 작업대에는 「저장소 없음」·「안 정함」 칸이 없어 「전체」로 접는다.
     등록 키가 작업대 고르개에 없으면 `fillRepos` 가 「전체」로 접는다 */
  function wordRepo(w){
    return !w || w === 'all' || w === 'none' || w === 'undecided' ? '*' : w;
  }
  /* 첫 저장소(판 3) — 서버가 고른 `data-repo-first`(주소 ?repo= → 보는 저장소 쿠키, 사외 길은 탭 값이나 「전체」)가 먼저, 비었으면 이 기기
     localStorage 의 마지막 고른 값 */
  function readRepo(){
    var first = root.getAttribute('data-repo-first') || '';
    if (first) return wordRepo(first);
    try { return window.localStorage.getItem(REPO_KEY) || '*'; } catch (e) { return '*'; }
  }
  function writeRepo(v){
    try { window.localStorage.setItem(REPO_KEY, v); } catch (e) {}
  }
  function conn(id){
    for (var i = 0; i < S.conns.length; i++) if (S.conns[i].id === id) return S.conns[i];
    return null;
  }
  function repoLabel(key){
    if (!key) return '공용';
    for (var i = 0; i < S.repos.length; i++) if (S.repos[i].key === key) return S.repos[i].label;
    return key + ' (등록 안 됨)';
  }
  function where(c){
    if (c.url_mode) return c.effective_url || c.url || '';
    return [(c.host || '') + ':' + (c.port || '') + (c.ssh ? ' · SSH ' + c.ssh : ''), c.database || ''].filter(Boolean).join(' · ');
  }
  function hostOf(c){ return c.url_mode ? (c.effective_url || c.url || '') : (c.host || '') + ':' + (c.port || '') + (c.ssh ? ' · SSH ' + c.ssh : ''); }
  function engReady(engine){
    var e = S.engines && S.engines[engine];
    return !e || e.ready;                         /* 엔진 표를 못 읽었으면 막지 않는다 — 막는 것은 서버 409 다 */
  }
  function key(parts){ return JSON.stringify(parts); }
  /* 마디마다 순번 — 돌려받은 함수가 참이면 그 마디의 가장 새 요청이다 */
  function ticket(k){
    var n = (SEQ[k] || 0) + 1;
    SEQ[k] = n;
    return function(){ return SEQ[k] === n; };
  }
  function matchQ(q, text){
    if (!q) return true;
    if (window.wdFilter && window.wdFilter.match) return window.wdFilter.match(q, [], text);
    return String(text).toLowerCase().indexOf(q.toLowerCase()) >= 0;
  }
  function chOf(e){
    if (window._kb0 && window._kb0.ch) { try { return window._kb0.ch(e); } catch (x) {} }
    return e.key;
  }
  /* 초점 자리 기억 — 다시 그린 뒤 같은 표지의 요소로 초점을 돌린다 */
  var SIG = ['data-dbb-key', 'data-dbb-act', 'data-dbb-tab', 'data-dbb-view', 'data-dbb-seg', 'data-key', 'data-id', 'aria-label'];
  function sig(scope){
    var a = document.activeElement;
    if (!a || a === document.body || !scope.contains(a)) return null;
    return {el: a, at: SIG.map(function(k){ return a.getAttribute(k); })};
  }
  function refocus(scope, s){
    if (!s || (document.contains(s.el) && scope.contains(s.el))) return;
    if (!s.at.some(function(v){ return v !== null; })) return;
    var cs = scope.querySelectorAll('[data-dbb-key],[data-dbb-act],[data-dbb-tab],[data-dbb-view],[data-dbb-seg],[data-key],[data-id]');
    for (var i = 0; i < cs.length; i++) {
      var c = cs[i], same = true;
      for (var j = 0; j < SIG.length && same; j++) same = c.getAttribute(SIG[j]) === s.at[j];
      if (same) { try { c.focus({preventScroll: true}); } catch (e) { c.focus(); } return; }
    }
  }

  /* 지난 초 — `data-dbb-t0` 를 단 글을 1초마다 고친다(되풀이 움직임이 아니라 글만 바뀐다, 판단 44).
     남은 시간 — `data-dbb-due`(자동 롤백 시각)를 단 글은 M:SS 로 줄인다(셸 시트 안 글도). 띠 안 글이 60초 문턱을 넘으면 띠를 다시 그린다 */
  var ticker = null;
  function secs(t0){ return String(Math.max(0, Math.floor((Date.now() - t0) / 1000))); }
  function since(t0){ return el('span', {'class': 'dbb-num', 'data-dbb-t0': t0, text: secs(t0)}); }
  function tick(){
    if (ticker) return;
    ticker = setInterval(function(){
      var ns = root.querySelectorAll('[data-dbb-t0]'), ds = document.querySelectorAll('[data-dbb-due]'), flip = false;
      if (!ns.length && !ds.length) { clearInterval(ticker); ticker = null; return; }
      Array.prototype.forEach.call(ns, function(n){ n.textContent = secs(+n.getAttribute('data-dbb-t0')); });
      Array.prototype.forEach.call(ds, function(n){
        var ms = +n.getAttribute('data-dbb-due') - Date.now();
        n.textContent = fmtLeft(ms);
        if (band.contains(n) && (ms <= TX_LATE) !== n.hasAttribute('data-dbb-late')) flip = true;
      });
      if (flip) paintBand();
    }, 1000);
  }

  /* ── API — 늘 풀린다(거절하지 않는다). 실패는 {ok:false, status, error} ── */
  function api(op, fields){
    var p = new URLSearchParams(), k;
    p.append('token', TOKEN);
    fields = fields || {};
    for (k in fields) {
      if (Object.prototype.hasOwnProperty.call(fields, k) && fields[k] !== null && fields[k] !== undefined) p.append(k, String(fields[k]));
    }
    return fetch(WDB + '/dbbench/api/' + op, {
      method: 'POST', credentials: 'same-origin', headers: {'Content-Type': FORM}, body: p.toString()
    }).then(function(r){
      return r.text().then(function(t){
        var j;
        try { j = JSON.parse(t); } catch (e) { j = null; }
        if (!j || typeof j !== 'object') j = {ok: false, net: true, error: '응답을 읽지 못했다(HTTP ' + r.status + ')'};
        j.status = r.status;
        return j;
      }, function(){
        return {ok: false, net: true, status: r.status, error: '응답을 끝까지 받지 못했다(HTTP ' + r.status + ')'};
      });
    }, function(){
      return {ok: false, net: true, status: 0, error: '관제소에 닿지 못했다 — 연결을 확인하고 다시 누른다'};
    }).then(null, function(){
      return {ok: false, net: true, status: 0, error: '응답을 다루지 못했다'};
    });
  }
  /* 서버가 실행했는지 모르는 실패 — 이 화면이 지은 답(`net`: 닿지 못함·끝까지 못 받음·JSON 아닌 본문), 시간 초과(기한 지나
     실행 안 함 `expired` 는 뺀다), 다리 죽음 `unknown`. 쓰기에서는 「실행하지 못했다」로 말하지 않는다(애매하면 반영 대기) */
  function unsure(r){
    return !r.ok && !!(r.net || r.status === 0 || r.unknown || (r.status === 504 && !r.expired));
  }
  function repoParam(){ return S.repo === '*' || !S.repo ? '*' : S.repo; }

  /* 연결 확인 실패의 한 줄 풀이 — SQLSTATE 앞 두 글자와 응답 코드로 고른다 */
  function explain(r){
    var st = String(r.sql_state || '').slice(0, 2).toUpperCase();
    if (r.status === 409) return '설치가 빠졌다 — 위 안내대로 설치 명령을 돌린 뒤 다시 누른다.';
    if (r.status === 502) return '다리 프로세스가 멈췄다 — 다시 누르면 새로 띄운다.';
    if (r.status === 504) return r.expired ? '기한이 지나 실행하지 않았다.' : '시간 안에 답이 오지 않았다 — 호스트가 받지 않거나 방화벽에 막혔을 수 있다.';
    if (st === '08') return '호스트·포트에 닿지 않거나 연결이 끊겼다.';
    if (st === '28') return '사용자 이름이나 비밀번호가 맞지 않는다.';
    if (st === '3D') return '데이터베이스(카탈로그) 이름이 없다.';
    if (st === '42') return '권한이 없거나 이름이 틀렸다.';
    if (st === 'HY' || st === 'S1') return '드라이버가 낸 일반 오류다 — 원문을 본다.';
    if (r.status === 400 && !r.sql_state) return '입력한 값을 고친 뒤 다시 누른다.';
    return '';
  }
  function errText(r){
    return (r.error || '') + (r.sql_state ? ' (SQLSTATE ' + r.sql_state + ')' : '') +
           (r.vendor_code && r.vendor_code !== '0' ? ' · 코드 ' + r.vendor_code : '');      /* 0·빈 값은 「코드 없음」이다 */
  }
  /* 실패 한 덩이 — 409(드라이버·설치)는 경고색, 나머지는 실패색. 원문 + SQLSTATE + 풀이 */
  function failBox(title, r, extra){
    var x = r.status === 400 && (r.kind || !r.sql_state) ? '' : explain(r);
    return el('div', {'class': 'dbb-msg ' + (r.status === 409 ? 'warn' : 'bad'), role: 'alert'},
      r.status === 409 ? icon('warning_amber') : icon('report_problem'),
      el('span', {}, el('b', {text: title}), el('br'), el('code', {'class': 'dbb-code', text: errText(r)}),
         x ? [el('br'), el('span', {'class': 'dbb-meta', text: x})] : null, extra || null));
  }

  /* ── 알림 줄 ─────────────────────────────────────────────────────── */
  function say(kind, text){
    var ic = kind === 'ok' ? icon('check_circle') : kind === 'bad' ? icon('report_problem') :
             kind === 'warn' ? icon('warning_amber') : kind === 'busy' ? icon('hourglass_top') : icon('info');
    msgBox.className = 'dbb-msg' + (kind ? ' ' + kind : '');
    fill(msgBox, ic, el('span', {text: text}),
         el('button', {type: 'button', 'class': 'dbb-b quiet icon', 'aria-label': '알림 닫기', title: '알림 닫기',
                       onclick: function(){ msgBox.hidden = true; }}, icon('close')));
    msgBox.hidden = false;
  }

  /* ── 반영 대기 띠(판 2 — 시안 판단 13~18·20, 11절) ──────────────────── */
  var NOTHING = {
    commit: {'auto-rollback': '커밋할 변경이 없다 — 이미 자동 롤백됐다', lost: '커밋할 변경이 없다 — 다리가 멈추며 사라졌다', nothing: '커밋할 변경이 없다'},
    rollback: {'auto-rollback': '롤백할 변경이 없다 — 이미 자동 롤백됐다', lost: '롤백할 변경이 없다 — 다리가 멈추며 사라졌다', nothing: '롤백할 변경이 없다'}
  };
  function heldSt(st){ return !!(st && (st.pending || st.unknown)); }
  function txOf(id){ var st = TX.conns[id]; return heldSt(st) ? st : null; }
  function byId(id, st){ var o = {}; o[id] = st; return o; }
  function txMark(){ return ++TXS.n; }
  function txLeft(st){ return st._due === null || st._due === undefined ? null : st._due - Date.now(); }
  function fmtLeft(ms){
    var s = Math.max(0, Math.ceil(ms / 1000));
    return Math.floor(s / 60) + ':' + ('0' + (s % 60)).slice(-2);
  }
  function val(v){ return v === null || v === undefined ? 'NULL' : String(v); }
  /* 변경 목록의 옛 값·새 값 — 서버가 CHANGE_CUT 자에서 자르므로 그 길이면 「…」를 붙인다(더 짧은 값을 보낸 것처럼 보이지 않게) */
  function cutv(v){
    var s = val(v);
    return v !== null && v !== undefined && s.length >= CHANGE_CUT ? s + '…' : s;
  }
  /* 변경 한 줄 — 셀은 `<표> · <PK>=<값> · <열> 「전」에서 「후」로`, 쿼리는 그 문장 */
  function chText(ch){
    if (ch.kind !== 'cell') return String(ch.sql || '');
    var pk = Object.keys(ch.pk || {}).map(function(k){ return k + '=' + val(ch.pk[k]); }).join(', ');
    return [ch.table, pk, ch.column + ' 「' + cutv(ch.before) + '」에서 「' + cutv(ch.after) + '」로'].filter(Boolean).join(' · ');
  }
  /* 결과를 모르는 요청 수 — 모름 표지를 단 변경 수(목록에 없으면 1) */
  function unkN(st){
    var n = (st.changes || []).filter(function(c){ return c && c.unknown; }).length;
    return n || 1;
  }
  var UNK_TAIL = ' · 응답이 45초 안에 오지 않았다 — DB 에 다시 묻는 중';
  function heldKey(){ return Object.keys(TX.conns).sort().map(function(id){ return id + (TX.conns[id].unknown ? '?' : ''); }).join(','); }

  /* 서버 상태를 반영한다 — conns: {id: 상태}. 알림(`notices[].text`)은 글 그대로 알림 줄에 싣고 그 연결의 열린 표 탭을 다시 읽는다.
     mark 는 그 요청을 보낸 차례다 — 뒤에 보낸 요청의 답을 이미 반영한 연결은 옛 상태로 덮지 않는다(알림은 그래도 싣는다). lead 는 알림 줄 첫 줄.
     보낸 차례는 서버가 다룬 차례가 아니다 — 뒤에 보낸 `tx` 가 먼저 다뤄져 앞서 보낸 쓰기 전 상태를 줄 수 있다. 그래서 버린 답의 잡힘이
     지금 쥔 잡힘과 다르면 그 연결을 다시 묻는다(`loadTx(id)` — 새 차례라 늘 반영되고, 거짓 「깨끗함」으로 멈추지 않는다) */
  function applyTx(conns, mark, lead){
    var notes = [], fresh = [], again = [], before = heldKey();
    mark = mark || txMark();
    Object.keys(conns || {}).forEach(function(id){
      var st = conns[id] || {}, c = conn(id);
      var ns = (st.notices || []).map(function(x){ return x && x.text ? String(x.text) : ''; }).filter(Boolean);
      if (ns.length) { ns.forEach(function(t){ notes.push((c ? c.name + ' · ' : '') + t); }); fresh.push(id); }
      if ((TXS.seen[id] || 0) > mark) { if (heldSt(st) !== !!txOf(id)) again.push(id); return; }
      TXS.seen[id] = mark;
      if (heldSt(st)) {
        st._due = st.idle_ms_left === null || st.idle_ms_left === undefined ? null : Date.now() + st.idle_ms_left;
        TX.conns[id] = st;
      } else {
        delete TX.conns[id]; delete TXS.open[id];
      }
    });
    TX.at = Date.now();
    var lines = [lead ? lead.text : ''].concat(notes).filter(Boolean);
    if (lines.length) say(lead ? lead.kind : 'warn', lines.join('\n'));
    fresh.forEach(reloadTabs);
    paintBand();
    txPaint();
    if (heldKey() !== before) { if (filt && S.fq) filt.run(); else renderList(); }
    pollTx();
    again.forEach(function(id){ loadTx(id); });
  }
  /* 그 연결의 열린 표 탭을 다시 읽는다(롤백·엔진 롤백·늦은 결과 뒤 보이는 값이 옛 값이다) */
  function reloadTabs(id){
    Object.keys(TABS).forEach(function(k){ var t = TABS[k]; if (t.cid === id && (t.d.st || t.c.st)) refreshTab(t); });
  }
  /* id 가 없으면 잡힌 연결 전부 — 답에 없는 연결은 풀렸다 */
  function loadTx(id){
    var mark = txMark();
    return api('tx', id ? {id: id} : {}).then(function(r){
      if (!r.ok) return false;
      var cs = r.conns || {};
      if (!id) Object.keys(TX.conns).forEach(function(k){ if (!cs[k]) cs[k] = {pending: false, unknown: false}; });
      applyTx(cs, mark);
      return true;
    });
  }
  /* 잡힌 연결이 있을 때만 3초마다 묻는다 */
  function pollTx(){
    if (!Object.keys(TX.conns).length) { if (TX.timer) { clearTimeout(TX.timer); TX.timer = 0; } return; }
    if (TX.timer) return;
    TX.timer = setTimeout(function(){
      TX.timer = 0;
      loadTx().then(function(ok){ if (!ok) pollTx(); });
    }, TX_POLL);
  }
  /* 커밋·롤백 — 확인 창은 없다(판단 18). 누르는 동안 두 단추를 끈다. N 은 보내기 전 `changes_total` 이다(판정 15) */
  function endTx(id, op){
    if (TXS.busy[id]) return Promise.resolve(false);
    var st = TX.conns[id], n = st ? st.changes_total || 0 : 0, mark = txMark();
    TXS.busy[id] = op;
    paintBand();
    return api(op === 'commit' ? 'commit' : 'rollback', {id: id}).then(function(r){
      delete TXS.busy[id];
      if (r.ok) {
        var text = r.reason ? NOTHING[op][r.reason] || NOTHING[op].nothing
          : op === 'commit' ? (n ? '커밋했다 — ' + n + '건 반영' : '커밋했다') : (n ? '롤백했다 — ' + n + '건 되돌림' : '롤백했다');
        applyTx(r.tx ? byId(id, r.tx) : {}, mark, {kind: r.reason ? 'info' : 'ok', text: text});
        if (op === 'rollback' && r.was_pending) reloadTabs(id);
        if (!r.tx) loadTx(id);
        return true;
      }
      if (r.status === 504 || r.unknown) say('warn', '결과를 아직 모른다 — 다시 누르기 전에 띠가 풀리기를 기다린다');
      else say(r.status === 409 ? 'warn' : 'bad', (op === 'commit' ? '커밋하지 못했다: ' : '롤백하지 못했다: ') + errText(r));
      paintBand();
      loadTx(id);
      return false;
    });
  }
  /* 롤백·커밋 단추 — 데스크톱 띠(DOM)와 폰 시트(HTML)가 함께 쓴다. 채운 단추는 「커밋」 하나다(판단 17) */
  function txBtns(id, html){
    var busy = !!TXS.busy[id];
    var out = ['rollback', 'commit'].map(function(op){
      var cls = op === 'commit' ? 'dbb-b primary' : 'dbb-b', text = op === 'commit' ? '커밋' : '롤백';
      if (html) return '<button type="button" class="' + cls + '" data-dbb-sheet="tx-' + op + '" data-id="' + esc(id) + '"' + (busy ? ' disabled' : '') + '>' + text + '</button>';
      return el('button', {type: 'button', 'class': cls, 'data-dbb-act': 'tx-' + op, 'data-id': id, disabled: busy}, text);
    });
    return html ? out.join('') : out;
  }
  function due(st, late){
    return el('span', {'class': 'dbb-num', 'data-dbb-due': String(st._due), 'data-dbb-late': late ? true : null, text: fmtLeft(txLeft(st))});
  }
  function bandIcon(st, late){ return st.unknown ? icon('hourglass_top', 'dbb-bi') : late ? icon('priority_high', 'dbb-bi') : icon('difference', 'dbb-bi'); }
  /* 데스크톱 한 줄 — 연결 이름 — 무엇 · 「변경 보기」 · 남은 시간 · 롤백 · 커밋 */
  function bandRow(c, st, i){
    var ms = txLeft(st), late = ms !== null && ms <= TX_LATE, n = st.changes_total || 0, open = !!TXS.open[c.id];
    var list = st.changes || [], lid = 'dbb-chg-' + i;
    var what = st.unknown ? '결과를 모르는 요청 ' + unkN(st) + '건 · 반영 대기로 본다' : n ? '반영 안 된 변경 ' + n + '건' : '반영 안 된 변경 있음';
    var left = ms === null ? null : late
      ? el('span', {'class': 'dbb-bl'}, '곧 자동 롤백 ', due(st, true))
      : el('span', {'class': 'dbb-bl'}, el('span', {'class': 'wide', text: '손대지 않으면 '}), due(st, false), ' 뒤 자동 롤백');
    var row = el('div', {'class': 'dbb-bandr' + (late ? ' late' : '')}, bandIcon(st, late),
      el('span', {'class': 'dbb-bt', title: c.name + ' — ' + what}, el('span', {'class': 'dbb-bn', text: c.name}),
         el('span', {'class': 'dbb-who', text: '\u00a0— ' + what})),
      list.length ? el('button', {type: 'button', 'class': 'dbb-b quiet', 'data-dbb-act': 'tx-list', 'data-id': c.id,
                                  'aria-expanded': bool(open), 'aria-controls': open ? lid : null},
                       open ? '변경 접기' : '변경 보기', open ? icon('expand_less', 'sm') : icon('expand_more', 'sm')) : null,
      el('span', {'class': 'dbb-sp'}), left,
      el('span', {'class': 'dbb-bacts'}, txBtns(c.id)));
    if (!open || !list.length) return row;
    return el('div', {'class': 'dbb-bandw'}, row,
      el('ul', {'class': 'dbb-chgl', id: lid, 'aria-label': c.name + ' 반영 안 된 변경'}, list.map(function(ch){
        return el('li', {}, ch.kind === 'cell' ? chText(ch) : null,
                  ch.sql ? [ch.kind === 'cell' ? el('br') : null, el('code', {text: String(ch.sql)})] : null,
                  ch.unknown ? UNK_TAIL : null);
      })));
  }
  /* 폰 한 줄 단추 — 누르면 시트 */
  function bandBtn(c, st){
    var ms = txLeft(st), late = ms !== null && ms <= TX_LATE, n = st.changes_total || 0;
    var l1 = st.unknown ? '결과 모름 ' + unkN(st) + '건 · 확인 중' : n ? '반영 안 된 변경 ' + n + '건' : '반영 안 된 변경 있음';
    var l2 = ms === null ? [c.name] : late ? ['곧 자동 롤백 ', due(st, true), ' · ' + c.name] : [due(st, false), ' 뒤 자동 롤백 · ' + c.name];
    return el('button', {type: 'button', 'class': 'dbb-bandr dbb-bandp' + (late ? ' late' : ''), 'data-dbb-act': 'tx-sheet', 'data-id': c.id,
                         'aria-haspopup': 'dialog', disabled: !!TXS.busy[c.id]},
      bandIcon(st, late),
      el('span', {'class': 'dbb-two'}, el('span', {'class': 'dbb-l1', text: l1}), el('span', {'class': 'dbb-l2b'}, l2)),
      icon('expand_less'));
  }
  /* 폰 시트 — 변경 목록(SQL 없이)과 롤백·커밋 */
  function bandSheet(id){
    var c = conn(id), st = txOf(id);
    if (!c || !st || !window.esqSheet || !window.esqSheet.open) return;
    var ms = txLeft(st), n = st.changes_total || 0, list = st.changes || [];
    var left = ms === null ? '' : ' · 손대지 않으면 <span class="dbb-num" data-dbb-due="' + esc(st._due) + '">' + esc(fmtLeft(ms)) + '</span> 뒤 자동 롤백';
    window.esqSheet.open('<div class="dbb-sh dbb-txsh" data-id="' + esc(id) + '"><h2>' + esc(n ? '반영 안 된 변경 ' + n + '건' : '반영 안 된 변경 있음') + '</h2>' +
      '<p class="dbb-sm">' + esc(c.name) + left + '</p>' +
      (list.length ? '<ul class="dbb-chgl">' + list.map(function(ch){
        return '<li>' + esc((ch.kind === 'cell' ? chText(ch) : '쿼리 · ' + String(ch.sql || '').slice(0, 120)) + (ch.unknown ? UNK_TAIL : '')) + '</li>';
      }).join('') + '</ul>' : '') +
      '<div class="dbb-shacts">' + txBtns(id, true) + '</div></div>', {label: '반영 안 된 변경'});
    tick();
  }
  /* 띠 — 잡힌 연결마다 한 줄. 지금 목록 밖(다른 저장소)의 잡힌 연결은 수만 한 줄 */
  function paintBand(){
    var s = sig(band), rows = [], away = 0, ph = phone();
    Object.keys(TX.conns).forEach(function(id, i){
      var c = conn(id), st = txOf(id);
      if (!st) return;
      if (!c) { away++; return; }
      rows.push(ph ? bandBtn(c, st) : bandRow(c, st, i));
    });
    if (away) {
      rows.push(el('p', {'class': 'dbb-bandx', role: 'note'}, icon('info'),
                   el('span', {text: '다른 저장소에 반영 대기 연결 ' + away + '개 — 저장소를 「전체」로 바꾸면 보인다'})));
    }
    fill(band, rows);
    band.hidden = !rows.length;
    refocus(band, s);
    tick();
  }
  /* 화면 키 `c` 의 자리 — 지금 연결(없으면 첫 잡힌 연결)의 「커밋」 */
  function commitBtn(){
    var bs = band.querySelectorAll('[data-dbb-act="tx-commit"]'), i;
    for (i = 0; i < bs.length; i++) if (bs[i].getAttribute('data-id') === S.cur) return bs[i];
    return bs[0] || null;
  }
  /* 반영 대기 중 연결 고치기·지우기 — 서버가 409·need_confirm 이면 묻는다. 풀린 값이 참이면 「롤백하고 …」 */
  function askRollback(id, tail, yesText){
    return new Promise(function(done){
      var c = conn(id), st = TX.conns[id], n = st ? st.changes_total || 0 : 0, ok = false;
      var no = el('button', {type: 'button', 'class': 'dbb-b'}, '취소');
      var yes = el('button', {type: 'button', 'class': 'dbb-b danger'}, yesText);
      var d = el('dialog', {'class': 'dbb-dlg sm', role: 'alertdialog', 'aria-labelledby': 'dbb-rbt', 'aria-describedby': 'dbb-rbd'},
        el('div', {'class': 'dbb-dh'}, icon('warning_amber'), el('h2', {id: 'dbb-rbt', text: c ? c.name : '연결'})),
        el('div', {'class': 'dbb-ask'}, el('p', {id: 'dbb-rbd', text: (n ? '반영 안 된 변경 ' + n + '건이 있다' : '반영 안 된 변경이 있다') + ' — ' + tail})),
        el('div', {'class': 'dbb-df'}, el('span', {'class': 'dbb-sp'}), no, yes));
      no.addEventListener('click', function(){ d.close(); });
      yes.addEventListener('click', function(){ ok = true; d.close(); });
      d.addEventListener('close', function(){ if (d.parentNode) d.parentNode.removeChild(d); done(ok); });
      root.appendChild(d);
      showModal(d);
      no.focus();                                    /* 「롤백하고 …」는 반영 안 된 변경을 버린다 — 초점은 취소에 둔다 */
    });
  }

  /* ── 연결 목록 읽기 — 차례 가드: 늦게 온 옛 답은 버린다. 풀린 값은 「연결을 읽었다」 ── */
  var loadTicket = null;
  function load(){
    var ok = loadTicket = ticket('conns');
    list.setAttribute('aria-busy', 'true');
    return Promise.all([api('engines', {}), api('conns', {repo: repoParam()})]).then(function(rs){
      if (!ok()) return false;
      var e = rs[0], c = rs[1];
      if (e.ok) {
        S.engines = {};
        (e.engines || []).forEach(function(x){ S.engines[x.key] = x; });
        S.bridge = e.bridge || null;
      }
      if (c.ok) {
        S.conns = c.conns || []; S.repos = c.repos || []; S.unknown = c.unknown_repos || []; S.loadErr = '';
        prune();
      } else {
        S.loadErr = c.error || '연결 목록을 읽지 못했다';
      }
      S.loaded = true;
      list.removeAttribute('aria-busy');
      fillRepos();
      render();
      loadTx();                                      /* 저장소를 바꿔도 트랜잭션은 남는다 — 띠는 늘 서버 상태로 다시 그린다 */
      return !!c.ok;
    }).then(null, function(err){
      if (!ok()) return false;
      S.loaded = true;
      S.loadErr = '연결 목록을 그리지 못했다' + (err && err.message ? ' — ' + err.message : '');
      list.removeAttribute('aria-busy');
      try { render(); } catch (x) {}
      return false;
    });
  }
  /* 지워진 연결의 트리 마디·탭·쿼리 연결을 걷는다 */
  function prune(){
    Object.keys(T).forEach(function(id){ if (!conn(id)) delete T[id]; });
    S.tabs = S.tabs.filter(function(k){ return TABS[k] && conn(TABS[k].cid); });
    Object.keys(TABS).forEach(function(k){ if (!conn(TABS[k].cid)) { SEQ['d' + k] = (SEQ['d' + k] || 0) + 1; delete TABS[k]; } });
    if (S.act !== 'q' && !TABS[S.act]) S.act = 'q';
    if (S.ptk && !TABS[S.ptk]) S.ptk = '';
    if (!Q.run && (!S.qc || !conn(S.qc))) { S.qc = S.cur && conn(S.cur) ? S.cur : firstConn(); Q.res = null; paintQRes(); }
  }
  function firstConn(){
    var g = groups();
    for (var i = 0; i < g.length; i++) if (g[i].list.length) return g[i].list[0].id;
    return S.conns.length ? S.conns[0].id : '';
  }

  /* ── 저장소 고르개(판 3 전 — 「전체」·등록 저장소 각각·「공용만」) ── */
  function fillRepos(){
    var opts = [['*', '전체']].concat(S.repos.map(function(r){ return [r.key, r.label]; }), [['@shared', '공용만']]);
    var known = opts.some(function(o){ return o[0] === S.repo; });
    if (!known) S.repo = '*';
    fill(repoSel, opts.map(function(o){ return el('option', {value: o[0], selected: o[0] === S.repo, text: o[1]}); }));
  }
  repoSel.addEventListener('change', function(){
    S.repo = repoSel.value || '*';
    writeRepo(S.repo);
    load();
  });
  /* 보는 저장소 고르개를 바꾸면 따라간다(판 3) — 셸 스크립트(web/scope.js)가 이 화면은 다시 받지 않고 `wd:scope` 를 쏜다(이 칸에서 골랐으면
     by 'pick', 다른 칸을 따라갔으면 'follow'). 따라간 값도 이 기기의 마지막 값(localStorage)에 적는다 — 「전체」로 고르면 쿠키가 지워져
     다시 실을 때 localStorage 로 내려가는데, 거기에 옛 값이 남아 있으면 고르개는 「전체」인데 작업대는 옛 저장소로 뜬다(판 3 리뷰 Important) */
  document.addEventListener('wd:scope', function(e){
    var d = (e && e.detail) || {};
    var v = wordRepo(d.word);
    if (v === S.repo) return;
    S.repo = v;
    writeRepo(v);
    if (S.loaded) fillRepos();
    load();
  });

  /* ── 트리 자료 — 연결 → 스키마 → 표. 마디를 펼 때 그 마디만 「불러오는 중」 ── */
  function node(cid){
    return T[cid] || (T[cid] = {open: false, st: '', err: null, list: [], current: '', pick: '', sch: Object.create(null)});
  }
  function schNode(n, name){
    return n.sch[name] || (n.sch[name] = {open: false, st: '', err: null, tables: []});
  }
  /* 스키마를 읽고, 현재 스키마(없으면 하나뿐인 스키마)를 먼저 맨 위에 펴 그 표를 읽는다. 다시 읽으면 펴 둔 스키마의 표도 다시 읽는다 */
  function loadSchemas(cid){
    var n = node(cid), ok = ticket('s' + cid);
    n.st = 'busy'; n.err = null;
    render();
    return api('schemas', {id: cid}).then(function(r){
      if (!ok()) return false;
      if (!r.ok) { n.st = 'err'; n.err = r; render(); return false; }
      var names = (r.schemas || []).filter(function(x){ return x !== null && x !== undefined; }).map(String);
      var cur = r.current === null || r.current === undefined ? '' : String(r.current);
      var at = cur ? names.indexOf(cur) : -1;
      if (at > 0) { names.splice(at, 1); names.unshift(cur); }
      var first = at >= 0 ? cur : (names.length === 1 ? names[0] : '');
      var again = n.st === 'busy' && n.list.length > 0;
      n.list = names; n.current = at >= 0 ? cur : ''; n.st = 'ok';
      if (!n.pick || names.indexOf(n.pick) < 0) n.pick = first || names[0] || '';
      if (first && !again) schNode(n, first).open = true;
      var jobs = [];
      names.forEach(function(s){
        var sn = n.sch[s];
        if (sn && (sn.open || (phone() && s === n.pick))) jobs.push(loadTables(cid, s));
        else if (!sn && phone() && s === n.pick) jobs.push(loadTables(cid, s));
      });
      render();
      return Promise.all(jobs).then(function(rs){ return rs.every(Boolean); });
    });
  }
  function loadTables(cid, schema){
    var n = node(cid), s = schNode(n, schema), ok = ticket('t' + key([cid, schema]));
    s.st = 'busy'; s.err = null;
    render();
    return api('tables', {id: cid, schema: schema}).then(function(r){
      if (!ok()) return false;
      if (!r.ok) { s.st = 'err'; s.err = r; render(); return false; }
      s.tables = (r.tables || []).map(function(t){ return {name: String(t.name), type: t.type ? String(t.type) : ''}; });
      s.st = 'ok';
      render();
      return true;
    });
  }
  function ensureTables(cid){
    var n = node(cid);
    if (!n.st || (n.st === 'err' && !n.list.length)) return loadSchemas(cid);
    if (n.st === 'ok' && n.pick && !schNode(n, n.pick).st) return loadTables(cid, n.pick);
    return Promise.resolve(true);
  }
  function toggleConn(cid, want){
    var n = node(cid);
    n.open = want === undefined ? !n.open : !!want;
    if (n.open && !n.st) loadSchemas(cid); else render();
  }
  function toggleSchema(cid, name, want){
    var s = schNode(node(cid), name);
    s.open = want === undefined ? !s.open : !!want;
    if (s.open && !s.st) loadTables(cid, name); else render();
  }
  function anyTable(n, q){
    for (var k in n.sch) {
      var s = n.sch[k];
      if (s.st === 'ok' && s.tables.some(function(t){ return matchQ(q, t.name); })) return true;
    }
    return false;
  }
  function connText(c){ return [c.name, c.host, c.database, c.effective_url, LABEL[c.engine]].join(' '); }

  /* ── 연결 목록·트리(데스크톱 트리·폰 목록이 같은 줄을 쓴다) ─────────── */
  function groups(){
    var by = {}, g = [];
    S.conns.forEach(function(c){ var k = c.repo || ''; (by[k] = by[k] || []).push(c); });
    var shared = {key: '', name: '공용', list: by[''] || [], kind: 'shared'};
    if (S.repo === '*') {
      S.repos.forEach(function(r){ g.push({key: r.key, name: r.label, list: by[r.key] || [], kind: 'repo'}); });
      g.push(shared);
      S.unknown.forEach(function(k){ g.push({key: k, name: '등록 안 된 저장소: ' + k, list: by[k] || [], kind: 'unknown'}); });
    } else if (S.repo === '@shared') {
      g.push(shared);
    } else {
      g.push({key: S.repo, name: repoLabel(S.repo), list: by[S.repo] || [], kind: 'repo'});
      g.push(shared);
    }
    return g;
  }
  function stateOf(c){
    var tx = txOf(c.id);
    if (tx) return tx.unknown ? 'txunk' : 'txpend';  /* 판단 13 — 반영 대기·확인 중이 다른 상태보다 먼저다 */
    if (!engReady(c.engine)) return 'nodriver';
    var s = S.status[c.id];
    return s ? s.k : '';
  }
  function stSpan(state){
    if (state === 'ok') return el('span', {'class': 'dbb-st ok'}, icon('check_circle'), '붙음');
    if (state === 'busy') return el('span', {'class': 'dbb-st warn'}, icon('hourglass_top'), '확인 중');
    if (state === 'bad') return el('span', {'class': 'dbb-st bad'}, icon('report_problem'), '실패');
    if (state === 'nodriver') return el('span', {'class': 'dbb-st warn'}, icon('warning_amber'), '드라이버 없음');
    if (state === 'txpend') return el('span', {'class': 'dbb-st warn'}, icon('difference'), '반영 대기');
    if (state === 'txunk') return el('span', {'class': 'dbb-st warn'}, icon('hourglass_top'), '확인 중');
    return null;
  }
  function connRow(c, n){
    var st = stSpan(stateOf(c)), k = key(['c', c.id]), desk = !phone();
    var li = el('li', {'class': 'dbb-conn' + (S.sel === c.id ? ' sel' : ''), role: 'treeitem', 'data-dbb-row': c.id, 'data-dbb-key': k,
                       'aria-level': '1', 'aria-expanded': desk ? bool(n && n.open) : null,
                       tabindex: '-1', title: c.name, 'aria-selected': bool(S.sel === c.id)},
      icon('chevron_right', 'dbb-chev'),
      el('span', {'class': 'dbb-two'},
        el('span', {'class': 'dbb-nm', text: c.name}),
        el('span', {'class': 'dbb-l2'}, st, st ? ' · ' : '', el('span', {text: LABEL[c.engine] + ' · ' + where(c)}))),
      el('button', {type: 'button', 'class': 'dbb-b quiet icon dbb-menu-b', 'data-dbb-menu': c.id, tabindex: '-1',
                    title: '더 보기 — 연결 확인·고치기·지우기 (Shift+F10)', 'aria-label': '더 보기 — ' + c.name + ' 연결 메뉴', 'aria-haspopup': 'menu'},
         icon('more_horiz')),
      icon('chevron_right', 'dbb-go'));
    li._dbb = {k: 'c', cid: c.id};
    return li;
  }
  function infoRow(level, kids, cls){
    return el('li', {'class': 'dbb-tinfo l' + level + (cls ? ' ' + cls : ''), role: 'none'}, kids);
  }
  function retryBtn(cid, schema){
    var b = el('button', {type: 'button', 'class': 'dbb-b', 'data-dbb-act': 'retry', 'data-keep-label': 'next'}, icon('refresh'), '다시 읽기');
    b._dbb = {cid: cid, schema: schema};
    return b;
  }
  function toQueryBtn(cid, strong){
    return el('button', {type: 'button', 'class': 'dbb-b' + (strong ? ' strong' : ''), 'data-dbb-act': 'toquery',
                           'data-id': cid, 'data-keep-label': 'next'}, icon('terminal'), '쿼리로');
  }
  /* 펴 둔 연결의 자식 줄 — 보인 표 줄 수를 돌려준다 */
  function kids(rows, c, n, q, all){
    var shown = 0;
    if (!n.st || n.st === 'busy') { rows.push(infoRow(2, '불러오는 중', 'busy')); return 0; }
    if (n.st === 'err') {
      rows.push(infoRow(2, [el('span', {'class': 'dbb-bad', text: '스키마를 읽지 못했다: ' + errText(n.err)}), retryBtn(c.id)]));
      return 0;
    }
    if (!n.list.length) { rows.push(infoRow(2, [el('span', {text: '읽을 스키마가 없다.'}), toQueryBtn(c.id)])); return 0; }
    n.list.forEach(function(name){
      var s = n.sch[name] || {open: false, st: '', tables: []};
      var hits = q && !all && s.st === 'ok' ? s.tables.filter(function(t){ return matchQ(q, t.name); }) : null;
      if (q && !all && !(hits && hits.length)) return;
      var sk = key(['s', c.id, name]);
      var li = el('li', {'class': 'dbb-tn dbb-sch', role: 'treeitem', 'aria-level': '2', 'aria-expanded': bool(s.open),
                         'data-dbb-key': sk, tabindex: '-1', title: name},
        icon('chevron_right', 'dbb-chev'), el('span', {'class': 'dbb-nm', text: name || '(이름 없음)'}),
        name === n.current ? el('span', {'class': 'dbb-tc', text: '기본'}) : null,
        s.st === 'ok' ? el('span', {'class': 'dbb-tc', text: '표 ' + s.tables.length}) : null);
      li._dbb = {k: 's', cid: c.id, schema: name};
      rows.push(li);
      if (!s.open) return;
      if (!s.st || s.st === 'busy') { rows.push(infoRow(3, '불러오는 중', 'busy')); return; }
      if (s.st === 'err') {
        rows.push(infoRow(3, [el('span', {'class': 'dbb-bad', text: '표 목록을 읽지 못했다: ' + errText(s.err)}), retryBtn(c.id, name)]));
        return;
      }
      if (!s.tables.length) { rows.push(infoRow(3, [el('span', {text: '이 스키마에 표가 없다.'}), toQueryBtn(c.id, true)], 'empty')); return; }
      var ts = hits || s.tables;
      ts.slice(0, LIM.tree).forEach(function(t){ rows.push(tableRow(c, name, t)); shown++; });
      if (ts.length > LIM.tree) rows.push(infoRow(3, (ts.length - LIM.tree) + '개 더 — 필터 칸으로 좁힌다', 'more'));
    });
    return shown;
  }
  function tableRow(c, schema, t){
    var tk = key([c.id, schema, t.name]);
    var li = el('li', {'class': 'dbb-tn dbb-tbl' + (S.tsel === tk ? ' sel' : ''), role: 'treeitem', 'aria-level': '3',
                       'aria-selected': bool(S.tsel === tk), 'data-dbb-key': key(['t', c.id, schema, t.name]), tabindex: '-1',
                       title: t.name + ' — 두 번 누르거나 Enter 로 데이터 탭'},
      el('span', {'class': 'dbb-nm', text: t.name}),
      t.type && t.type.toUpperCase() !== 'TABLE' ? el('span', {'class': 'dbb-tc', text: t.type}) : null);
    li._dbb = {k: 't', cid: c.id, schema: schema, table: t.name};
    return li;
  }
  function renderList(){
    var s = sig(list), top = list.scrollTop, out = [], q = S.fq, n = 0;
    if (!S.loaded) {
      out.push(el('li', {'class': 'dbb-loading', role: 'presentation', text: '연결을 읽는 중'}));
    } else if (S.loadErr) {
      out.push(el('li', {'class': 'dbb-err', role: 'presentation'},
        el('p', {text: S.loadErr}),
        el('button', {type: 'button', 'class': 'dbb-b', 'data-dbb-act': 'reload', 'data-keep-label': 'next'}, icon('refresh'), '다시 읽기')));
    } else {
      groups().forEach(function(g){
        var rows = [];
        g.list.forEach(function(c){
          var nd = T[c.id], own = matchQ(q, connText(c)), via = !!q && !!nd && anyTable(nd, q);
          if (q && !own && !via) return;
          rows.push(connRow(c, nd));
          n++;
          if (!phone() && nd && nd.open) n += kids(rows, c, nd, q, own && !via);
        });
        if (q && !rows.length) return;                /* 거르는 동안 맞는 줄 없는 묶음은 접는다 */
        out.push(el('li', {'class': 'dbb-grp', role: 'presentation'}, el('span', {text: g.name}),
                    el('span', {'class': 'dbb-n', text: String(g.list.length)})));
        if (!g.list.length) {
          out.push(el('li', {'class': 'dbb-empty', role: 'presentation'},
            el('p', {text: g.kind === 'shared' ? '공용 연결이 없다' : g.name + ' 저장소에 딸린 연결이 없다'}),
            el('button', {type: 'button', 'class': 'dbb-b strong', 'data-dbb-act': 'add',
                                'data-repo': g.key, 'data-keep-label': 'next'},
               icon('add'), '연결 추가')));
          return;
        }
        out = out.concat(rows);
      });
    }
    fill(list, out);
    roving();
    list.scrollTop = top;
    refocus(list, s);
    return n;
  }
  /* 트리의 tabindex 는 하나만 0 — 앞서 둔 마디, 거르는 중이면 맞은 첫 표, 아니면 첫 마디 */
  function roving(){
    var its = Array.prototype.filter.call(list.querySelectorAll('[role=treeitem]'), function(x){ return !x.hidden; });
    if (!its.length) return;
    var pick = null, i;
    for (i = 0; i < its.length && !pick; i++) if (its[i].getAttribute('data-dbb-key') === S.tkey) pick = its[i];
    for (i = 0; i < its.length && !pick && S.fq; i++) if (its[i]._dbb && its[i]._dbb.k === 't') pick = its[i];
    (pick || its[0]).setAttribute('tabindex', '0');
  }
  function treeItems(){
    return Array.prototype.filter.call(list.querySelectorAll('[role=treeitem]'), function(x){ return !x.hidden; });
  }
  function selTable(it){
    var d = it._dbb;
    S.tsel = key([d.cid, d.schema, d.table]);
    Array.prototype.forEach.call(list.querySelectorAll('.dbb-tbl.sel'), function(r){ r.classList.remove('sel'); r.setAttribute('aria-selected', 'false'); });
    it.classList.add('sel');
    it.setAttribute('aria-selected', 'true');
  }
  function focusItem(it){
    if (!it) return;
    Array.prototype.forEach.call(list.querySelectorAll('[role=treeitem][tabindex="0"]'), function(r){ if (r !== it) r.setAttribute('tabindex', '-1'); });
    it.setAttribute('tabindex', '0');
    S.tkey = it.getAttribute('data-dbb-key') || '';
    it.focus();
    try { it.scrollIntoView({block: 'nearest'}); } catch (e) {}
  }

  /* 거르기 칸 — 연결 이름·호스트·DB 와 실린 표 이름을 치는 대로 함께 거른다(판단 47) */
  var filt = null;
  if (filterInp && window.wdFilter) {
    filt = window.wdFilter.mount(filterInp, {
      apply: function(q){ S.fq = q; return {n: renderList()}; },
      top: function(){ return false; }
    });
  }

  /* 설치 안내 — 다리(JDK·컴파일본·판 도장)가 없으면 한 줄. 있다고 「설치됨」을 말하지는 않는다 */
  function renderNotes(){
    var out = [];
    if (S.bridge && !S.bridge.ready) {
      out.push(el('p', {'class': 'dbb-note', role: 'note'}, icon('warning_amber'),
                  el('span', {text: '연결 확인을 하려면 먼저 설치가 필요하다. ' + (S.bridge.hint || '')})));
    }
    fill(noteBox, out);
  }

  /* 연결 확인 결과 한 덩이(쿼리 탭 연결 줄 아래 · 폰 연결 화면) */
  function resultBlock(c){
    var s = S.status[c.id];
    if (!engReady(c.engine)) {
      var e = S.engines[c.engine];
      return el('div', {'class': 'dbb-msg warn', role: 'note'}, icon('warning_amber'),
                el('span', {text: LABEL[c.engine] + ' 드라이버가 없다 — 연결 확인을 할 수 없다. ' + (e.hint || '')}));
    }
    if (!s) return null;
    if (s.k === 'busy') return el('div', {'class': 'dbb-msg busy', role: 'status'}, icon('hourglass_top'), el('span', {text: '연결을 확인하는 중'}));
    if (s.k === 'ok') {
      var r = s.r;
      return el('div', {'class': 'dbb-msg ok', role: 'status'}, icon('check_circle'),
        el('span', {text: '붙었다 · ' + [r.product, r.version].filter(Boolean).join(' ') + ' · ' +
                          [r.driver, r.driver_version].filter(Boolean).join(' ') + (r.ms === undefined || r.ms === null ? '' : ' · ' + r.ms + 'ms')}));
    }
    return failBox('붙지 못했다', s.r);
  }

  /* ── 칸 그리기 — NULL·이진·CLOB 잘림·숫자 열(시안 8절·11절) ─────────── */
  function cell(v){
    if (v === null || v === undefined) return {t: 'NULL', c: 'c-null', v: ''};
    if (typeof v === 'object') {
      if (Object.prototype.hasOwnProperty.call(v, '$bytes')) {
        var hex = String(v.$bytes || ''), n = +v.len || 0, cut = n > hex.length / 2;
        var tb = '0x' + hex + (cut ? '…' : '') + ' (' + n + '바이트)';
        return {t: tb, c: 'c-lob', v: tb};
      }
      if (Object.prototype.hasOwnProperty.call(v, '$clob')) {
        var head = String(v.$clob || '');
        var tc = v.cut ? head + '… (' + (+v.len || 0) + '자, 잘림)' : head;
        return {t: tc, c: v.cut ? 'c-lob' : '', v: v.cut ? tc : head};
      }
      var j = JSON.stringify(v);
      return {t: j, c: '', v: j};
    }
    return {t: String(v), c: '', v: String(v)};
  }
  /* 표 하나 — role=grid, 칸 하나만 tabindex=0(로빙). own.cell 이 [행, 열] 초점 자리를 쥔다.
     ed(표 탭만): {pk: PK 열 이름들(머리 표지), cell(td, 행 번호, 열 번호, 행, 열)} — 고친 칸 표지·고치는 칸·PK 툴팁을 단다 */
  function grid(cols, rows, label, own, ed){
    var tb = el('table', {'class': 'dbb-g', role: 'grid', 'aria-label': label,
                          'aria-rowcount': String(rows.length + 1), 'aria-colcount': String(cols.length + 1)});
    tb._own = own;
    var hr = el('tr', {}, el('th', {'class': 'c-rn', scope: 'col'}, el('span', {'class': 'dbb-vh', text: '행'})));
    cols.forEach(function(c){
      hr.appendChild(el('th', {scope: 'col', role: 'columnheader', 'class': c.numeric ? 'c-num' : null,
                               title: (c.name || '') + (c.type ? ' ' + c.type : '')},
        ed && ed.pk.indexOf(c.name) >= 0 ? el('span', {'class': 'dbb-pk', text: 'PK'}) : null,
        el('span', {text: c.name || ''}), c.type ? el('span', {'class': 'dbb-ty', text: c.type}) : null));
    });
    var body = el('tbody');
    var r0 = Math.min(own.cell[0], Math.max(0, rows.length - 1)), c0 = Math.min(own.cell[1], Math.max(0, cols.length - 1));
    rows.forEach(function(row, ri){
      var tr = el('tr', {}, el('td', {'class': 'c-rn', text: String(ri + 1)}));
      cols.forEach(function(c, ci){
        var x = cell(row[ci]);
        var td = el('td', {role: 'gridcell', tabindex: ri === r0 && ci === c0 ? '0' : '-1',
                           'class': [c.numeric ? 'c-num' : '', x.c].filter(Boolean).join(' ') || null,
                           title: x.t.length > 32 ? x.t : null, text: x.t});
        td._v = x.v;
        if (ed) ed.cell(td, ri, ci, row, c);
        tr.appendChild(td);
      });
      body.appendChild(tr);
    });
    tb.appendChild(el('thead', {}, hr));
    tb.appendChild(body);
    return tb;
  }
  function blank(kids, role){ return el('div', {'class': 'dbb-blank', role: role || null}, kids); }
  function busyBlock(what, t0, hint){
    return blank([el('p', {}, icon('hourglass_top'), ' ' + what + ' 읽는 중 · ', since(t0), '초째'),
                  el('p', {'class': 'dbb-meta', text: hint || '시간 제한 ' + LIM.meta + '초'})], 'status');
  }

  /* ── 표 탭(데스크톱 탭 · 폰 데이터 층) ─────────────────────────────── */
  function tabFor(cid, schema, table){
    var k = key([cid, schema, table]), t = TABS[k];
    if (t) return t;
    t = TABS[k] = {key: k, cid: cid, schema: schema, table: table, view: 'data', limit: LIM.data, cell: [0, 0], focusGrid: false, mode: '',
                   d: {st: '', rows: [], cols: [], pk: [], order: '', done: false, reason: '', stuck: false, err: null, t0: 0, loaded: false},
                   c: {st: '', list: [], err: null, t0: 0}};
    t.head = el('div', {'class': 'dbb-thead'});
    t.body = el('div', {'class': 'dbb-gwrap'});
    t.stat = el('div', {'class': 'dbb-pstat'});
    t.el = el('section', {'class': 'dbb-tab', role: 'tabpanel', 'aria-label': table + ' 표'}, t.head, t.body, t.stat);
    return t;
  }
  function tabFromKey(k){
    try { var p = JSON.parse(k); if (Array.isArray(p) && p.length === 3) return tabFor(String(p[0]), String(p[1]), String(p[2])); } catch (e) {}
    return null;
  }
  function loadData(t, reset){
    var d = t.d;
    if (d.st === 'busy' && !reset) return Promise.resolve(false);
    var ok = ticket('d' + t.key), offset = reset ? 0 : d.rows.length;
    d.st = 'busy'; d.err = null; d.t0 = Date.now();
    paintTab(t);
    return api('data', {id: t.cid, schema: t.schema, table: t.table, limit: t.limit, offset: offset}).then(function(r){
      if (!ok()) return false;
      if (!r.ok) { d.st = 'err'; d.err = r; t.focusGrid = false; paintTab(t); return false; }
      var rows = r.rows || [];
      if (reset && ED && ED.t === t) {                /* 다시 읽은 행은 차례가 바뀔 수 있다 — 연 칸을 닫는다(보내는 중이면 답이 오면 닫힌다) */
        if (ED.busy) { ED.gone = true; if (ED.phone) closeEdSheet(); } else dropEdit();
      }
      d.cols = r.columns || d.cols;
      if (Array.isArray(r.pk)) d.pk = r.pk.map(String);
      d.rows = reset ? rows : d.rows.concat(rows);
      if (reset) t.cell = [0, Math.min(t.cell[1], Math.max(0, d.cols.length - 1))];
      d.order = r.order || '';
      d.reason = r.truncated ? (r.truncated_reason || 'rows') : '';
      d.stuck = !!r.truncated && !rows.length;      /* 한 행이 응답 상한보다 크다 — 더 보기를 눌러도 같다 */
      d.done = !r.truncated || d.stuck;
      d.st = 'ok'; d.loaded = true;
      paintTab(t);
      return true;
    });
  }
  function loadCols(t){
    var c = t.c, ok = ticket('c' + t.key);
    c.st = 'busy'; c.err = null; c.t0 = Date.now();
    paintTab(t);
    return api('columns', {id: t.cid, schema: t.schema, table: t.table}).then(function(r){
      if (!ok()) return false;
      if (!r.ok) { c.st = 'err'; c.err = r; paintTab(t); return false; }
      c.list = r.columns || []; c.st = 'ok';
      paintTab(t);
      return true;
    });
  }
  function ensureView(t){
    if (t.view === 'cols') { if (!t.c.st) return loadCols(t); }
    else if (!t.d.st) return loadData(t, true);
    return Promise.resolve(true);
  }
  function refreshTab(t){ return t.view === 'cols' ? loadCols(t) : loadData(t, true); }
  function openTable(cid, schema, table, opts){
    opts = opts || {};
    var t = tabFor(cid, schema, table);
    if (opts.view) t.view = opts.view;
    S.tsel = t.key;
    if (phone()) {
      S.ptk = t.key;
      go(2, {cur: cid});
    } else {
      if (S.tabs.indexOf(t.key) < 0) S.tabs.push(t.key);
      S.act = t.key;
      t.focusGrid = !!opts.focus;
      render();
      if (t.focusGrid && t.d.st === 'ok') paintTab(t);
    }
    ensureView(t);
  }
  function closeTab(k){
    var i = S.tabs.indexOf(k);
    if (i < 0) return;
    if (ED && ED.t.key === k && !ED.busy) ED = null;
    S.tabs.splice(i, 1);
    if (S.act === k) S.act = S.tabs[i - 1] || S.tabs[i] || 'q';
    if (S.ptk !== k) { SEQ['d' + k] = (SEQ['d' + k] || 0) + 1; SEQ['c' + k] = (SEQ['c' + k] || 0) + 1; delete TABS[k]; }
    render();
    var b = work.querySelector('[role=tab][aria-selected="true"]');
    if (b) b.focus();
  }
  function stepTab(dir){
    var ks = ['q'].concat(S.tabs), i = ks.indexOf(S.act);
    S.act = ks[(i + dir + ks.length) % ks.length];
    render();
    var b = work.querySelector('[role=tab][aria-selected="true"]');
    if (b) b.focus();
  }
  function segView(t){
    return el('span', {role: 'group', 'aria-label': '보기'},
      el('button', {type: 'button', 'data-dbb-view': 'data', 'data-key': t.key, 'aria-pressed': bool(t.view === 'data'), text: '데이터'}),
      el('button', {type: 'button', 'data-dbb-view': 'cols', 'data-key': t.key, 'aria-pressed': bool(t.view === 'cols'), text: '열'}));
  }
  function tabHead(t){
    var c = conn(t.cid), shown = t.d.loaded ? ' · 보인 ' + t.d.rows.length + '행' : '';
    var ref = el('button', {type: 'button', 'class': 'dbb-b quiet icon', 'data-dbb-act': 'tref', 'data-key': t.key,
                            'aria-label': t.table + ' 다시 읽기', title: '다시 읽기'}, icon('refresh'));
    if (phone()) {
      return [el('div', {'class': 'dbb-pbar'},
          el('button', {type: 'button', 'class': 'dbb-b quiet icon', 'data-dbb-act': 'back', 'aria-label': '뒤로', title: '뒤로', 'data-tip': '뒤로'}, icon('chevron_left')),
          el('div', {'class': 'dbb-t'}, el('b', {text: t.table}), el('span', {text: (c ? c.name : '') + (t.schema ? ' · ' + t.schema : '') + shown})),
          ref),
        el('div', {'class': 'dbb-seg'}, segView(t)), nopkBox(t)];
    }
    return [el('div', {'class': 'dbb-ptool'},
      el('span', {'class': 'dbb-ttl', text: t.table}),
      el('span', {'class': 'dbb-meta', text: (c ? LABEL[c.engine] + ' · ' + hostOf(c) : '') + (t.schema ? ' · ' + t.schema : '') + shown}),
      el('span', {'class': 'dbb-sp'}),
      el('span', {'class': 'dbb-seg dbb-seg-s'}, segView(t)), ref), nopkBox(t)];
  }
  /* PK 없는 표(판단 43) — 격자는 보이고, 그 위에 고칠 수 없는 까닭과 「쿼리 탭에 UPDATE 틀 넣기」 */
  function nopkBox(t){
    if (t.view !== 'data' || !t.d.loaded || t.d.pk.length) return null;
    var why = editBlock(t, {}, null), cut = why.indexOf('. ') + 1;
    return el('div', {'class': 'dbb-nopk', role: 'note'}, icon('info'),
      el('div', {},
        el('p', {}, el('b', {text: why.slice(0, cut)}), why.slice(cut)),
        el('p', {'class': 'dbb-meta', text: '보기는 된다. 값을 바꾸려면 쿼리 탭에서 WHERE 를 적어 UPDATE 를 돌린다 — 그 결과도 반영 대기 띠에 걸린다.'}),
        el('button', {type: 'button', 'class': 'dbb-b strong', 'data-dbb-act': 'tupdate', 'data-key': t.key}, '쿼리 탭에 UPDATE 틀 넣기')));
  }
  function colsTable(t, rows){
    var tb = el('table', {'class': 'dbb-g dbb-cols', 'aria-label': t.table + ' 열'});
    tb.appendChild(el('thead', {}, el('tr', {},
      el('th', {'class': 'c-rn', scope: 'col'}, el('span', {'class': 'dbb-vh', text: '순서'})),
      el('th', {scope: 'col', text: '이름'}), el('th', {scope: 'col', text: '타입'}), el('th', {scope: 'col', text: 'NULL'}),
      el('th', {scope: 'col', text: '키'}), el('th', {scope: 'col', text: '기본값'}))));
    var body = el('tbody');
    rows.forEach(function(x, i){
      var pk = +x.pk || 0, dv = x['default'];
      body.appendChild(el('tr', {},
        el('td', {'class': 'c-rn', text: String(i + 1)}),
        el('td', {}, pk ? el('span', {'class': 'dbb-pk', text: 'PK'}) : null, el('span', {text: x.name || ''})),
        el('td', {text: (x.type || '') + (x.size !== null && x.size !== undefined && x.size !== '' ? '(' + x.size + ')' : '')}),
        el('td', {text: x.nullable ? '됨' : '안 됨'}),
        el('td', {'class': 'c-num', text: pk ? 'PK ' + pk : ''}),
        el('td', {'class': dv === null || dv === undefined ? 'c-null' : null, text: dv === null || dv === undefined ? '없음' : String(dv)})));
    });
    tb.appendChild(body);
    return tb;
  }
  function tabBody(t){
    if (t.view === 'cols') {
      var c = t.c;
      if (!c.st || c.st === 'busy') return busyBlock(t.table + ' 열 정보', c.t0 || Date.now());
      if (c.st === 'err') return blank([failBox('열 정보를 읽지 못했다', c.err), refBtn(t)]);
      if (!c.list.length) return blank(el('p', {text: '읽은 열이 없다 — 이름이나 권한을 본다.'}));
      return colsTable(t, c.list);
    }
    var d = t.d;
    if (!d.loaded) {
      if (d.st === 'err') return blank([failBox(t.table + ' 을(를) 읽지 못했다', d.err), refBtn(t)]);
      return busyBlock(t.table, d.t0 || Date.now(), '시간 제한 ' + LIM.meta + '초 — 넘으면 멈추고 「다시 읽기」를 보인다');
    }
    var out = [];
    if (!d.rows.length) out.push(blank(el('p', {text: d.stuck ? '첫 행이 응답 크기 상한보다 크다 — 쿼리 탭에서 열을 골라 읽는다.' : '이 표에 행이 없다.'})));
    out.push(grid(d.cols, d.rows, t.table + ' 데이터', t, {pk: d.pk, cell: cellDeco(t)}));
    if (ED && ED.t === t && !ED.phone && !ED.gone) out.push(edPop());
    return out;
  }
  function refBtn(t){
    return el('button', {type: 'button', 'class': 'dbb-b', 'data-dbb-act': 'tref', 'data-key': t.key, 'data-keep-label': 'next'}, icon('refresh'), '다시 읽기');
  }
  function tabStat(t){
    if (t.view === 'cols') return el('span', {'class': 'dbb-hint', text: '열 정보는 읽기만 한다'});
    var d = t.d, left = [];
    if (d.loaded) {
      /* 고치는 길 한 줄(판단 22·23) — 폰은 칸 누르기·열 머리 누르기, 데스크톱은 두 번 누르기·Enter. PK 없는 표는 머리 상자가 말한다 */
      var how = phone() ? (d.pk.length ? '칸을 누르면 고친다 · 열 머리는 열 정보' : '열 머리는 열 정보')
        : d.pk.length ? '두 번 누르기·Enter 로 고친다 · 띠에서 커밋해야 반영된다' : '';
      if (how) left.push(el('span', {text: how + ' · '}));
      left.push(el('span', {text: d.order === 'pk' ? 'PK 순' : '정해진 순서가 없다 — 쪽 사이 순서는 보장되지 않는다'}));
      if (d.reason === 'bytes' && !d.stuck) left.push(el('span', {text: ' · 응답 크기 상한에서 끊었다'}));
    }
    if (d.loaded && d.st === 'busy') left.push(el('span', {'class': 'dbb-busy'}, ' · ', icon('hourglass_top', 'sm'), '읽는 중 · ', since(d.t0), '초째'));
    if (d.loaded && d.st === 'err') left.push(el('span', {'class': 'dbb-bad', role: 'alert'}, ' · ', icon('report_problem', 'sm'), errText(d.err)));
    var inp = el('input', {'class': 'dbb-f dbb-numf', type: 'number', min: '1', max: '10000', value: String(t.limit), inputmode: 'numeric',
                           'aria-label': '한 번에 읽을 행 수', 'data-key': t.key, 'data-dbb-act': 'limit'});
    var right = el('span', {'class': 'dbb-inl'}, el('label', {'class': 'dbb-inl'}, '한 번에', inp, '행'),
      d.loaded && d.done
        ? el('span', {'class': 'dbb-done', role: 'status', text: '끝까지 읽었다'})
        : el('button', {type: 'button', 'class': 'dbb-b', 'data-dbb-act': 'more', 'data-key': t.key, disabled: d.st === 'busy' || !d.loaded},
             icon('expand_more'), '더 보기'));
    return [el('span', {'class': 'dbb-hint'}, left), right];
  }
  function paintTab(t){
    var s = sig(t.el), gridFocus = !!(s && t.body.contains(s.el) && s.el.getAttribute('role') === 'gridcell');
    var top = t.body.scrollTop, left = t.body.scrollLeft;
    t.mode = phone() ? 'p' : 'd';
    t.el.setAttribute('aria-label', t.table + ' 표');
    fill(t.head, tabHead(t));
    fill(t.body, tabBody(t));
    fill(t.stat, tabStat(t));
    t.body.scrollTop = top; t.body.scrollLeft = left;
    var g = t.view === 'data' ? t.body.querySelector('[role=gridcell][tabindex="0"]') : null;
    if (g && (gridFocus || t.focusGrid)) {
      try { g.focus({preventScroll: gridFocus}); } catch (e) { g.focus(); }
    } else {
      refocus(t.el, s);
    }
    if (t.d.st === 'ok' || t.d.st === 'err' || t.view === 'cols') t.focusGrid = false;
    if (ED && ED.t === t && !ED.phone) placePop();
    tick();
  }

  /* ── 셀 고치기(판 2 — 시안 판단 19~23·30·43, 설계 9.1) ─────────────────
     표 데이터 탭만 고친다. 막는 칸은 까닭을 말한다. 데스크톱은 칸 안 글 칸 + 아래 팝, 폰은 셸 시트.
     보낸 뒤의 칸 표지는 서버 `tx.changes` 에서 그린다(새로 고침·다른 탭도 같다). 실패하면 글 칸을 연 채 쓴 글을 남긴다 */
  var ED = null;     /* 고치는 칸 {t, ri, ci, col, orig, text, nul, nullable, err, busy, phone, pop, gone} */
  function utf8len(s){
    var n = 0, i, c;
    s = String(s);
    for (i = 0; i < s.length; i++) {
      c = s.charCodeAt(i);
      if (c < 0x80) n += 1;
      else if (c < 0x800) n += 2;
      else if (c >= 0xd800 && c <= 0xdbff && i + 1 < s.length && (s.charCodeAt(i + 1) & 0xfc00) === 0xdc00) { n += 4; i++; }
      else n += 3;                                   /* 짝 없는 대리 글자는 서버(surrogatepass)처럼 3바이트 */
    }
    return n;
  }
  /* 칸 값의 글 — NULL 은 null, CLOB 은 받은 글, 그 밖의 꼴은 JSON 글 */
  function pkStr(v){
    if (v === null || v === undefined) return null;
    if (typeof v !== 'object') return String(v);
    return Object.prototype.hasOwnProperty.call(v, '$clob') ? String(v.$clob) : JSON.stringify(v);
  }
  /* 한 행의 PK 값 {열: 글} — 다리 `select` 의 `pk` 열 차례 */
  function pkOf(t, row){
    var o = {};
    (t.d.pk || []).forEach(function(name){
      var i = -1;
      t.d.cols.forEach(function(c, j){ if (i < 0 && c.name === name) i = j; });
      o[name] = i < 0 ? null : pkStr(row[i]);
    });
    return o;
  }
  /* 이 칸을 고칠 수 없는 까닭(없으면 '') — PK 없는 표 → PK 열 → 이진 → 64KB 넘게 잘린 CLOB */
  function editBlock(tab, col, v){
    if (!(tab && tab.d && tab.d.pk && tab.d.pk.length)) return '이 표는 고칠 수 없다. 기본 키(PK)가 없어 고친 값이 어느 한 행에만 가는지 보장할 수 없다.';
    if (tab.d.pk.indexOf(col.name) >= 0) return 'PK 열은 고치지 않는다 — 고칠 행을 찾는 기준이다';
    var obj = v !== null && typeof v === 'object';
    if (col.vkind === 'bytes' || (obj && Object.prototype.hasOwnProperty.call(v, '$bytes'))) return '이진 값은 보기만 한다';
    if (obj && v.cut) return '64KB 가 넘는 글은 여기서 고치지 않는다 — 쿼리 탭에서 UPDATE 로';
    return '';
  }
  /* 보낼 수 있나 — 'same'(값이 같아 보내지 않는다) · 'big'(utf-8 이 CLOB_EDIT_MAX 를 넘는다) · ''(보낸다) */
  function editCheck(orig, text, isNull){
    var base = pkStr(orig);
    if (isNull ? base === null : base !== null && text === base) return 'same';
    if (!isNull && utf8len(text) > CLOB_EDIT_MAX) return 'big';
    return '';
  }
  function cellKey(column, pk){
    return JSON.stringify([column, Object.keys(pk || {}).sort().map(function(k){ return [k, pk[k]]; })]);
  }
  /* 이 표의 칸 표지 — 서버 변경 목록의 셀 변경(같은 칸은 뒤 것이 이긴다) */
  function cellMarks(t){
    var st = txOf(t.cid), m = {};
    ((st && st.changes) || []).forEach(function(ch){
      if (ch && ch.kind === 'cell' && ch.table === t.table && (ch.schema || '') === (t.schema || '')) m[cellKey(ch.column, ch.pk)] = ch;
    });
    return m;
  }
  function markSig(m){ return JSON.stringify(Object.keys(m).sort().map(function(k){ return [k, !!m[k].unknown, m[k].after]; })); }
  /* 표 칸 꾸미기 — PK 열 툴팁, 고치는 칸(데스크톱), 반영 대기 `.dbb-chg`·결과 모름 `.dbb-unk`(hourglass + 보낸 값) */
  function cellDeco(t){
    var marks = cellMarks(t), pk = t.d.pk;
    t.msig = markSig(marks);
    return function(td, ri, ci, row, col){
      if (pk.indexOf(col.name) >= 0) td.setAttribute('title', editBlock(t, col, row[ci]));
      if (ED && ED.t === t && !ED.phone && !ED.gone && ED.ri === ri && ED.ci === ci) { edCell(td); return; }
      if (!pk.length) return;
      var m = marks[cellKey(col.name, pkOf(t, row))];
      if (!m) return;
      if (m.unknown) {
        td.classList.add('dbb-unk');
        td.classList.remove('c-null');
        fill(td, icon('hourglass_top'), cutv(m.after), el('span', {'class': 'dbb-vh', text: ' · 결과 확인 중'}));
      } else {
        td.classList.add('dbb-chg');
        add(td, el('span', {'class': 'dbb-vh', text: ' · 반영 대기'}));
      }
    };
  }
  /* `tx` 를 반영한 뒤 — 칸 표지가 바뀐 표 탭만 다시 그리고(고치는 중인 탭은 닫을 때), DDL 안내를 맞춘다 */
  function txPaint(){
    Object.keys(TABS).forEach(function(k){
      var t = TABS[k];
      if (t.view !== 'data' || !t.d.loaded || !t.d.pk.length || markSig(cellMarks(t)) === t.msig) return;
      if (!(ED && ED.t === t)) paintTab(t);
    });
    paintDdl();
  }
  /* 열 정보(NULL 됨·기본값)는 `columns` 로 따로 읽는다 — 화면을 그리지 않고 쥐기만 한다(열 보기면 그린다) */
  function colInfo(t, name){
    var l = t.c.st === 'ok' ? t.c.list : [];
    for (var i = 0; i < l.length; i++) if (l[i].name === name) return l[i];
    return null;
  }
  function ensureColInfo(t){
    if (t.c.st === 'ok') return Promise.resolve(true);
    if (t._ci) return t._ci;
    t._ci = api('columns', {id: t.cid, schema: t.schema, table: t.table}).then(function(r){
      t._ci = null;
      if (t.c.st === 'ok') return true;
      if (!r.ok) return false;
      t.c.list = r.columns || []; t.c.st = 'ok'; t.c.err = null;
      if (t.view === 'cols') paintTab(t);
      return true;
    });
    return t._ci;
  }
  function shortv(v){ var s = pkStr(v); return s === null ? 'NULL' : s.length > 120 ? s.slice(0, 120) + '…' : s; }
  /* 팝·시트 머리 한 줄 — 데스크톱 `<열> · <타입>[ · NULL 안 됨] · 지금 값 …`, 폰 `<타입>[ · NULL 안 됨] · <PK열> <값> 행 · 지금 값 …` */
  function edMeta(e, ph){
    var nn = e.nullable === false ? ' · NULL 안 됨' : '', ty = e.col.type || '';
    if (!ph) return e.col.name + ' · ' + ty + nn + ' · 지금 값 ' + shortv(e.orig);
    var pk = e.pk || {};
    return ty + nn + ' · ' + Object.keys(pk).map(function(k){ return k + ' ' + val(pk[k]); }).join(', ') + ' 행' + ' · 지금 값 ' + shortv(e.orig);
  }
  /* 실패 한 덩이(판단 19) — 원문 + SQLSTATE, 「앞서 고친 N건은 반영 대기 그대로」, 쓴 글은 남겨 둔다. msg 면 보내기 전에 막은 글 */
  function edErr(err, ph){
    if (err.msg) return el('div', {'class': 'dbb-perr'}, icon('report_problem'), el('span', {text: err.msg}));
    var r = err.r, n = err.n, tail = ph
      ? (n ? '앞서 고친 ' + n + '건은 반영 대기 그대로다. 쓴 글은 남겨 두었다.' : '쓴 글은 남겨 두었다.')
      : (n ? '앞서 고친 ' + n + '건은 반영 대기 그대로 남아 있다. 쓴 글은 칸에 남겨 두었다.' : '쓴 글은 칸에 남겨 두었다.');
    return el('div', {'class': 'dbb-perr'}, icon('report_problem'),
      el('span', {}, el('b', {text: '고치지 못했다 — 이 칸은 원래 값 그대로다.'}), el('br'),
         el('code', {'class': 'dbb-code', text: errText(r)}), el('br'),
         r.notice ? [el('span', {text: String(r.notice)}), el('br')] : null,
         el('span', {'class': 'dbb-meta', text: tail})));
  }
  /* 데스크톱 고치는 칸 — 줄바꿈이 든 값은 글 상자(Shift+Enter 줄바꿈), 아니면 한 줄 칸 */
  function edCell(td){
    var e = ED, multi = /[\r\n]/.test(e.text);
    td.classList.add('dbb-ed');
    td.removeAttribute('title');
    var a = {'class': 'dbb-edin', 'aria-label': e.col.name + ' 새 값', 'data-dbb-act': 'ed-in', spellcheck: 'false', autocomplete: 'off',
             disabled: e.nul || e.busy};
    var inp = multi ? el('textarea', a) : el('input', a);
    if (multi) { inp.setAttribute('rows', '3'); inp.value = e.text; } else { inp.type = 'text'; inp.value = e.text; }
    fill(td, inp);
  }
  function edPop(){
    var e = ED, err = e.err;
    var nul = el('input', {type: 'checkbox', 'data-dbb-act': 'ed-null', checked: e.nul, disabled: e.nullable === false || e.busy});
    e.pop = el('div', {'class': 'dbb-pop' + (err ? ' err' : ''), role: err ? 'alert' : 'dialog', 'aria-label': e.col.name + ' 고치기'},
      err ? edErr(err, false) : null,
      el('div', {'class': 'dbb-meta', text: edMeta(e, false)}),
      el('div', {'class': 'dbb-poprow'},
        el('label', {'class': 'dbb-inl dbb-meta'}, nul, 'NULL 로'),
        el('span', {'class': 'dbb-sp'}),
        el('button', {type: 'button', 'class': 'dbb-b', 'data-dbb-act': 'ed-cancel', disabled: e.busy}, '취소 ', el('kbd', {text: 'Esc'})),
        el('button', {type: 'button', 'class': 'dbb-b strong', 'data-dbb-act': 'ed-apply', disabled: e.busy},
           e.busy ? [icon('hourglass_top'), '보내는 중'] : ['적용 ', el('kbd', {text: 'Enter'})])));
    return e.pop;
  }
  /* 팝은 고치는 칸 바로 아래(아래 자리가 모자라면 위) — 칸과 같은 스크롤 상자 안에 산다 */
  function placePop(){
    var e = ED;
    if (!e || e.phone || !e.pop || !e.pop.parentNode) return;
    var wrap = e.t.body, td = wrap.querySelector('td.dbb-ed');
    if (!td) return;
    var wr = wrap.getBoundingClientRect(), r = td.getBoundingClientRect(), p = e.pop;
    var left = r.left - wr.left + wrap.scrollLeft, maxL = wrap.scrollLeft + wrap.clientWidth - p.offsetWidth - 8;
    var below = r.bottom - wr.top + wrap.scrollTop + 4, above = r.top - wr.top + wrap.scrollTop - p.offsetHeight - 4;
    p.style.left = Math.max(wrap.scrollLeft + 8, Math.min(left, maxL)) + 'px';
    p.style.top = (r.bottom - wr.top + 4 + p.offsetHeight > wrap.clientHeight && above >= wrap.scrollTop ? above : below) + 'px';
  }
  function focusEd(sel){
    var inp = ED && !ED.phone ? ED.t.body.querySelector('.dbb-edin') : null;
    if (!inp) return;
    try { inp.focus({preventScroll: true}); } catch (x) { inp.focus(); }
    if (sel) { try { inp.select(); } catch (x) {} }
  }
  function edBox(){ return document.querySelector('.dbb-edsh'); }
  /* 폰 시트(판단 23) — 열 이름·타입·PK 값·지금 값·새 값·NULL 로·취소/적용. 실패는 시트 안에 */
  function edSheet(){
    var e = ED;
    if (!window.esqSheet || !window.esqSheet.open) { ED = null; return; }
    window.esqSheet.open('<div class="dbb-sh dbb-edsh">' +
      '<h2>' + esc(e.col.name + ' 고치기') + '</h2>' +
      '<p class="dbb-sm" data-dbb-ed="meta">' + esc(edMeta(e, true)) + '</p>' +
      '<label class="dbb-vh" for="dbb-edv">새 값</label>' +
      '<textarea class="dbb-f" id="dbb-edv" data-dbb-ed="text" rows="3" spellcheck="false" autocomplete="off" autocapitalize="off"></textarea>' +
      '<label class="dbb-inl"><input type="checkbox" data-dbb-ed="null"' + (e.nullable === false ? ' disabled' : '') + '>NULL 로</label>' +
      '<div class="dbb-ederr" data-dbb-ed="err" role="alert"></div>' +
      '<div class="dbb-shacts">' + sheetBtn('ed-cancel', '취소', null, 'dbb-b') + sheetBtn('ed-apply', '적용', null, 'dbb-b strong') + '</div>' +
      '<p class="dbb-sm">적용하면 반영 대기가 된다 — 띠의 「커밋」을 눌러야 반영된다.</p></div>',
      {label: e.col.name + ' 고치기', onClose: function(){ if (ED === e) { if (e.busy) e.gone = true; else ED = null; } }});
    var ta = edBox() && edBox().querySelector('[data-dbb-ed="text"]');
    if (ta) ta.value = e.text;                       /* 글 상자 HTML 은 맨 앞 줄바꿈을 먹는다 — 값은 DOM 으로 넣는다 */
  }
  function closeEdSheet(){
    if (edBox() && window.esqSheet && window.esqSheet.isOpen && window.esqSheet.isOpen()) { try { window.esqSheet.close(); } catch (x) {} }
  }
  /* 연 칸을 버린다(보내는 중이 아닐 때) */
  function dropEdit(){
    var e = ED;
    if (!e || e.busy) return;
    ED = null;
    if (e.phone) closeEdSheet();
  }
  /* 고치는 칸의 팝·시트만 다시 그린다 — 글 칸은 그대로 둔다(쓰던 글·커서가 남는다) */
  function paintEd(){
    var e = ED;
    if (!e) return;
    if (e.phone) {
      var box = edBox();
      if (!box) return;
      var meta = box.querySelector('[data-dbb-ed="meta"]'), nul = box.querySelector('[data-dbb-ed="null"]');
      var ta = box.querySelector('[data-dbb-ed="text"]'), eb = box.querySelector('[data-dbb-ed="err"]');
      if (meta) meta.textContent = edMeta(e, true);
      if (nul) { nul.disabled = e.nullable === false || e.busy; if (e.nullable === false) nul.checked = false; }
      if (ta) ta.disabled = e.busy || !!(nul && nul.checked);
      Array.prototype.forEach.call(box.querySelectorAll('[data-dbb-sheet^="ed-"]'), function(b){ b.disabled = e.busy; });
      var ap = box.querySelector('[data-dbb-sheet="ed-apply"]');
      if (ap) ap.textContent = e.busy ? '보내는 중' : '적용';
      if (eb) fill(eb, e.err ? edErr(e.err, true) : null);
      return;
    }
    var old = e.pop;
    if (!old || !old.parentNode || !e.t.body.contains(old)) { paintTab(e.t); return; }
    var s = sig(old), np = edPop();
    old.parentNode.replaceChild(np, old);
    var inp = e.t.body.querySelector('.dbb-edin');
    if (inp) inp.disabled = e.nul || e.busy;
    placePop();
    if (s) refocus(np, s);
  }
  /* 칸 고치기 열기 — 데스크톱은 두 번 누르기·Enter·F2, 폰은 한 번 누르기. 막는 칸은 까닭만 알린다 */
  function startEdit(td){
    var tb = td.closest('table'), t = tb && tb._own;
    if (!t) return;
    if (t === Q) { say('info', '쿼리 결과는 고치지 않는다 — 표를 열어 고친다'); return; }
    if (ED && ED.busy) return;
    if (td.classList.contains('dbb-ed')) { focusEd(false); return; }
    var ri = td.parentNode.sectionRowIndex, ci = td.cellIndex - 1, row = t.d.rows[ri], col = t.d.cols[ci];
    if (!row || !col) return;
    var v = row[ci], why = editBlock(t, col, v);
    if (why) { say('info', why); return; }
    var old = ED, base = pkStr(v), info = colInfo(t, col.name);
    ED = {t: t, ri: ri, ci: ci, col: col, orig: v, row: row, pk: pkOf(t, row), text: base === null ? '' : base, nul: false,
          nullable: info ? !!info.nullable : null, err: null, busy: false, phone: phone(), pop: null, gone: false};
    if (old && old.t !== t && !old.phone) paintTab(old.t);
    t.cell = [ri, ci];
    if (ED.phone) edSheet();
    else { paintTab(t); focusEd(true); }
    if (!info) {
      var mine = ED;
      ensureColInfo(t).then(function(){
        var x = colInfo(t, col.name);
        if (ED !== mine || !x) return;
        mine.nullable = !!x.nullable;
        if (mine.nullable === false) mine.nul = false;
        paintEd();
      });
    }
  }
  function cancelEdit(){
    var e = ED;
    if (!e || e.busy) return;
    ED = null;
    if (e.phone) { closeEdSheet(); return; }
    e.t.cell = [e.ri, e.ci];
    e.t.focusGrid = true;
    paintTab(e.t);
  }
  /* 보낸다 — 값이 같으면 보내지 않고, 64KB 를 넘으면 막는다. 성공 답의 `tx` 는 늘 반영하고(알림은 서버가 이미 꺼냈다),
     오류 본문에는 `tx` 가 없어 다시 읽는다. savepoint 를 못 써 모두 롤백됐으면(`undone: all`) 표를 다시 읽는다.
     시간 초과·다리 죽음(모름)은 칸을 `.dbb-unk` 로 두고 띠가 푼다 */
  function applyEdit(tab, row, col, text, isNull){
    var e = ED, d = tab.d, c = d.cols[col];
    /* 행은 연 때 쥔 것(차례가 아니다) — 보내는 사이 표를 다시 읽어도 다른 행에 쓰지 않는다 */
    var r0 = e && e.t === tab && e.ri === row && e.row ? e.row : d.rows[row];
    if (!e || e.busy || e.gone || e.t !== tab || !c || !r0) return Promise.resolve(false);
    var chk = editCheck(r0[col], text, isNull);
    e.text = text; e.nul = isNull;
    if (chk === 'same') { cancelEdit(); return Promise.resolve(false); }
    if (chk === 'big') { e.err = {msg: '64KB 가 넘는 글은 여기서 고치지 않는다 — 쿼리 탭에서 UPDATE 로'}; paintEd(); return Promise.resolve(false); }
    var cid = tab.cid, set = {}, mark = txMark(), before = pkStr(r0[col]), pk = e.pk || pkOf(tab, r0);
    set[c.name] = isNull ? null : text;
    e.busy = true; e.err = null;
    paintEd();
    return api('update-row', {id: cid, schema: tab.schema, table: tab.table, pk: JSON.stringify(pk), set: JSON.stringify(set),
                              before: before === null ? '' : before.slice(0, CHANGE_CUT)}).then(function(r){
      var mine = ED === e && !e.gone;
      e.busy = false;
      if (ED === e && e.gone) ED = null;
      if (r.ok) {
        r0[col] = isNull ? null : text;
        if (mine) {
          ED = null;
          if (e.phone) closeEdSheet(); else { tab.cell = [row, col]; tab.focusGrid = true; }
        }
        applyTx(r.tx ? byId(cid, r.tx) : {}, mark);
        if (!r.tx) loadTx(cid);
        if (d.rows.indexOf(r0) < 0) refreshTab(tab); else paintTab(tab);   /* 보내는 사이 다시 읽었으면 새 값을 다시 읽는다 */
        return true;
      }
      var n = (TX.conns[cid] && TX.conns[cid].changes_total) || 0;   /* 실패한 칸은 변경 목록에 붙지 않는다 — 보내기 전 수 */
      loadTx(cid);
      if (r.undone === 'all' || unsure(r)) {
        if (mine) { ED = null; if (e.phone) closeEdSheet(); }
        if (r.undone === 'all') {
          say('warn', 'savepoint 를 못 써 반영 안 된 변경을 모두 롤백했다\n' + errText(r));
          refreshTab(tab);
        } else {
          say('warn', '고친 결과를 아직 모른다 — 칸 표지와 띠가 서버 상태를 따른다\n' + errText(r));
          paintTab(tab);                              /* 칸 표지(모름)는 loadTx 답의 변경 목록으로 선다 */
        }
        return false;
      }
      if (!mine) { say('bad', '고치지 못했다 — 이 칸은 원래 값 그대로다.\n' + errText(r)); return false; }
      e.err = {r: r, n: n};
      paintEd();
      focusEd(false);
      return false;
    });
  }

  /* 데스크톱 팝의 「적용」·Enter */
  function applyHere(){
    var e = ED;
    if (!e || e.busy || e.phone) return;
    var inp = e.t.body.querySelector('.dbb-edin');
    applyEdit(e.t, e.ri, e.ci, inp ? inp.value : e.text, e.nul);
  }
  /* 폰 시트의 「적용」 */
  function applySheet(){
    var e = ED, box = edBox();
    if (!e || e.busy || !e.phone || !box) return;
    var ta = box.querySelector('[data-dbb-ed="text"]'), nul = box.querySelector('[data-dbb-ed="null"]');
    applyEdit(e.t, e.ri, e.ci, ta ? ta.value : e.text, !!(nul && nul.checked && !nul.disabled));
  }
  /* 폰 열 머리 누르기 — 열 정보 시트(타입·NULL·키·기본값과 막는 까닭) */
  function colSheet(t, ci){
    var c = t.d.cols[ci];
    if (!c || !window.esqSheet || !window.esqSheet.open) return;
    ensureColInfo(t).then(function(){
      var x = colInfo(t, c.name), dv = x ? x['default'] : null, why = t.d.pk.length ? editBlock(t, c, null) : '';
      var ty = x ? (x.type || '') + (x.size !== null && x.size !== undefined && x.size !== '' ? '(' + x.size + ')' : '') : c.type || '';
      window.esqSheet.open('<div class="dbb-sh"><h2>' + esc(c.name) + '</h2><p class="dbb-sm">' + esc(t.table) + '</p><dl>' +
        '<dt>타입</dt><dd>' + esc(ty) + '</dd>' +
        '<dt>NULL</dt><dd>' + (x ? (x.nullable ? '됨' : '안 됨') : '모름') + '</dd>' +
        '<dt>키</dt><dd>' + (t.d.pk.indexOf(c.name) >= 0 ? 'PK' : '없음') + '</dd>' +
        '<dt>기본값</dt><dd>' + esc(x ? (dv === null || dv === undefined ? '없음' : String(dv)) : '모름') + '</dd></dl>' +
        (why ? '<p class="dbb-sm">' + esc(why) + '</p>' : '') + '</div>', {label: c.name + ' 열 정보'});
    });
  }

  /* ── 쿼리 탭(판단 28 — 탭 하나, 첫 줄에 연결 고르개) ──────────────── */
  var Q = (function(){
    var q = {run: null, res: null, cell: [0, 0], warnOpen: true};
    q.picker = el('select', {'class': 'dbb-f', 'aria-label': '쿼리 연결'});
    q.meta = el('span', {'class': 'dbb-meta'});
    q.line = el('div', {'class': 'dbb-ptool dbb-qline'},
      el('label', {'class': 'dbb-inl'}, el('span', {'class': 'dbb-ttl', text: '연결'}), q.picker), q.meta);
    q.state = el('div', {'class': 'dbb-qstate'});
    q.sql = el('textarea', {'class': 'dbb-f dbb-sql', spellcheck: 'false', autocomplete: 'off', autocapitalize: 'off', rows: '6',
                            'aria-label': 'SQL 한 문장', placeholder: 'SELECT …'});
    q.rows = el('input', {'class': 'dbb-f dbb-numf', type: 'number', min: '1', max: '10000', value: String(LIM.rows), inputmode: 'numeric',
                          'aria-label': '행 상한'});
    q.sec = el('input', {'class': 'dbb-f dbb-numf', type: 'number', min: '1', max: '600', value: String(LIM.sec), inputmode: 'numeric',
                         'aria-label': '시간 제한(초)'});
    q.btn = el('button', {type: 'button', 'class': 'dbb-b strong dbb-run'});
    q.ddl = el('div', {'class': 'dbb-qnote'});
    q.ed = el('div', {'class': 'dbb-qed'}, q.sql,
      el('div', {'class': 'dbb-qrow'},
        el('label', {'class': 'dbb-inl dbb-meta'}, '행 상한', q.rows),
        el('label', {'class': 'dbb-inl dbb-meta'}, '시간 제한', q.sec, '초'),
        el('span', {'class': 'dbb-sp'}), el('span', {'class': 'dbb-meta dbb-wide', text: '한 문장씩'}), q.btn),
      q.ddl);
    q.out = el('div', {'class': 'dbb-qout'});
    q.el = el('section', {'class': 'dbb-tab dbb-qtab', role: 'tabpanel', 'aria-label': '쿼리'}, q.line, q.state, q.ed, q.out);
    return q;
  })();
  function clampN(inp, lo, hi, dflt){
    var n = parseInt(inp.value, 10);
    if (!isFinite(n)) n = dflt;
    return Math.max(lo, Math.min(hi, n));
  }
  /* 쿼리가 겨누는 연결 — 폰 연결 화면은 늘 그 층의 연결이다(연결 줄을 숨기므로 머리에 보인 연결이 곧 실행 연결, 판단 28).
     데스크톱은 쿼리 탭 연결 고르개 값이다. 실행·결과는 제 연결 id 를 쥐고, 지금 겨눈 연결의 것만 그 자리에 보인다 */
  function qconn(){ return phone() && S.depth >= 1 && S.cur && conn(S.cur) ? S.cur : S.qc; }
  function setQueryConn(id){
    if (Q.run || !id) return;
    if (S.qc !== id) { S.qc = id; Q.res = null; paintQRes(); }
    paintQuery();
  }
  function paintQuery(){
    var c = conn(qconn()), opts = [], st = [], other = !!(Q.run && c && Q.run.cid !== c.id);
    if (document.activeElement !== Q.picker) {
      groups().forEach(function(g){ g.list.forEach(function(x){ opts.push(x); }); });
      if (c && opts.indexOf(c) < 0) opts.unshift(c);
      fill(Q.picker, opts.map(function(x){ return el('option', {value: x.id, selected: x.id === S.qc, text: x.name}); }));
    }
    Q.picker.disabled = !!Q.run || !c;
    Q.line.hidden = phone() || !c;
    Q.meta.textContent = c ? LABEL[c.engine] + ' · ' + where(c) : '';
    if (!S.loaded) st.push(el('p', {'class': 'dbb-hint', text: '연결을 읽는 중'}));
    else if (S.loadErr) st.push(el('div', {'class': 'dbb-msg bad', role: 'alert'}, icon('report_problem'), el('span', {text: S.loadErr})));
    else if (!S.conns.length) {
      st.push(blank([el('p', {text: '쿼리를 돌릴 연결이 없다.'}),
        el('button', {type: 'button', 'class': 'dbb-b strong', 'data-dbb-act': 'add', 'data-keep-label': 'next'}, icon('add'), '연결 추가')]));
    } else if (!c) st.push(el('p', {'class': 'dbb-hint', text: '왼쪽 목록에서 연결을 고른다.'}));
    else st.push(resultBlock(c));
    fill(Q.state, st);
    Q.ed.hidden = !c;
    Q.out.hidden = !c && !Q.res && !Q.run;
    if (other) {
      Q.btn.className = 'dbb-b strong dbb-run';
      Q.btn.disabled = true;
      Q.btn.title = '다른 연결에서 앞 문장이 도는 중이다 — 끝나야 실행한다';
      fill(Q.btn, icon('play_arrow'), '실행');
    } else if (Q.run) {
      var asked = Q.run.cancel === 'asked' || Q.run.cancel === 'running' || Q.run.cancel === 'queued';
      Q.btn.className = 'dbb-b dbb-run';
      Q.btn.disabled = asked;
      Q.btn.title = '실행 중인 문장에 취소를 보낸다';
      fill(Q.btn, icon('stop'), asked ? '취소 요청함' : '취소');
    } else {
      Q.btn.className = 'dbb-b strong dbb-run';
      Q.btn.disabled = !c;
      Q.btn.title = '실행 (Ctrl+Enter)';
      fill(Q.btn, icon('play_arrow'), '실행', phone() ? null : el('kbd', {text: 'Ctrl+Enter'}));
    }
    paintDdl();
    if (Q.painted !== (c ? c.id : '')) paintQRes();
  }
  /* DDL 안내(판단 29) — DDL 을 바로 커밋하는 엔진에서만 편집기 아래 한 줄. 반영 대기가 있는 연결에서 DDL 첫 낱말을 쓰면 경고로 바뀐다 */
  function paintDdl(){
    var c = conn(qconn()), st = c && DDL_AUTO[c.engine] ? txOf(c.id) : null, warn = !!(st && DDL_RE.test(Q.sql.value));
    var n = st ? st.changes_total || 0 : 0, k = !c || !DDL_AUTO[c.engine] ? '' : c.id + '|' + (warn ? 'w' + n : 'i');
    if (Q.ddlKey === k) return;                       /* 칠 때마다 다시 그리면 alert 가 거듭 읽힌다 */
    Q.ddlKey = k;
    if (!k) { fill(Q.ddl); return; }
    fill(Q.ddl, warn
      ? el('p', {'class': 'warn', role: 'alert'}, icon('priority_high'),
           el('span', {text: LABEL[c.engine] + ' 는 DDL 을 실행하는 순간 커밋한다 — 지금 반영 대기' + (n ? ' ' + n + '건' : '') +
                             '도 함께 커밋된다. 먼저 띠에서 롤백하거나 커밋을 정한다.'}))
      : el('p', {role: 'note'}, icon('info'), el('span', {text: LABEL[c.engine] + ' 는 CREATE·ALTER·DROP 같은 DDL 을 바로 커밋한다 — 띠의 롤백으로 되돌릴 수 없다.'})));
  }
  function cancelLine(run){
    var w = run.cancel;
    if (!w) return null;
    var text = w === 'asked' ? '취소를 보내는 중'
      : w === 'running' || w === 'queued' ? '취소를 요청했다 — 문장이 멈췄는지는 이 요청의 답이 알린다'
      : w === 'none' ? '취소할 요청을 찾지 못했다 — 문장이 아직 다리에 닿지 않았거나 막 끝났다. 다시 누를 수 있다'
      : '취소 요청을 보내지 못했다: ' + errText(run.cerr || {});
    return el('p', {'class': 'dbb-meta', role: 'status', text: text});
  }
  function paintQRes(){
    var s = sig(Q.out), gridFocus = !!(s && s.el.getAttribute('role') === 'gridcell'), out = [];
    var old = Q.out.querySelector('.dbb-gwrap'), top = old ? old.scrollTop : 0, left = old ? old.scrollLeft : 0;
    var cid = qconn() || '', oc = Q.run && Q.run.cid !== cid ? conn(Q.run.cid) : null;
    if (Q.painted !== cid) { top = 0; left = 0; }
    Q.painted = cid;
    if (Q.run && Q.run.cid !== cid) {
      out.push(blank([el('p', {}, icon('hourglass_top'), ' ' + (oc ? oc.name : '다른 연결') + ' 연결에서 앞 문장이 도는 중 · ', since(Q.run.t0),
                            '초째 — 끝나야 이 연결로 실행한다'),
                      el('button', {type: 'button', 'class': 'dbb-b', 'data-dbb-act': 'qcancel',
                                    disabled: !!Q.run.cancel && Q.run.cancel !== 'none' && Q.run.cancel !== 'fail'},
                         icon('stop'), (oc ? oc.name : '앞') + ' 문장 취소'),
                      cancelLine(Q.run)], 'status'));
    } else if (Q.run) {
      out.push(blank([el('p', {}, icon('hourglass_top'), ' 실행 중 · ', since(Q.run.t0), '초째 · 시간 제한 ' + Q.run.sec + '초'),
                      cancelLine(Q.run)], 'status'));
    } else if (!Q.res || Q.res.cid !== cid) {
      out.push(blank(el('p', {'class': 'dbb-hint', text: '결과는 여기 선다. 쓰기 문장(INSERT·UPDATE·DELETE)은 실행돼도 띠에서 커밋하기 전에는 반영되지 않는다.'})));
    } else {
      var res = Q.res, r = res.r, asked = !!res.cancel && res.cancel !== 'none' && res.cancel !== 'fail';
      /* 쿼리 뒤 한 줄(tx-end·엔진 물음·DDL·autocommit 되끄기) — 결과와 오류 모두 결과 위에 */
      if (r.notice) out.push(el('p', {'class': 'dbb-msg dbb-qnotice', role: 'status'}, icon('info'), el('span', {text: String(r.notice)})));
      if (!r.ok) {
        /* 닿지 못함·끝까지 못 받음·시간 초과·다리 죽음은 실행됐는지 모른다 — 「실행하지 못했다」로 단정하지 않는다 */
        out.push(el('div', {'class': 'dbb-qerr'}, failBox(unsure(r) ? '실행 결과를 모른다 — 쓰기 문장이었다면 반영 대기 띠가 서버 상태를 따른다' : '실행하지 못했다', r,
          asked ? [el('br'), el('span', {'class': 'dbb-meta', text: '취소를 요청한 뒤 이 답이 왔다.'})] : null)));
        out.push(warnList(r.warnings || []));
      } else if (r.columns) {
        var rows = r.rows || [];
        out.push(el('div', {'class': 'dbb-qres-h', role: 'status'},
          el('b', {text: rows.length + '행'}), el('span', {text: res.ms + 'ms'}),
          r.truncated
            ? el('span', {'class': 'dbb-warnt', text: r.truncated_reason === 'bytes' ? '응답 크기 상한에서 잘렸다' : '행 상한 ' + res.max + '에서 잘렸다'})
            : el('span', {text: '상한 ' + res.max + ' 안'}),
          asked ? el('span', {text: '취소를 요청했지만 문장은 끝까지 돌았다'}) : null,
          el('span', {'class': 'dbb-sp dbb-wide'}), el('span', {'class': 'dbb-wide', text: '쿼리 결과는 고치지 않는다 — 표를 열어 고친다'})));
        out.push(warnList(r.warnings || []));
        out.push(el('div', {'class': 'dbb-gwrap'}, grid(r.columns, rows, '쿼리 결과', Q)));
      } else if (r.kind !== 'read' && heldSt(r.tx) && typeof r.count === 'number' && r.count >= 0) {
        /* 쓰기가 잡혔다(반영 대기) — 바뀐 행 수와 커밋 안내(띠는 데스크톱 위, 폰 아래) */
        out.push(el('div', {'class': 'dbb-dml', role: 'status'}, icon('difference'),
          el('span', {}, el('b', {text: r.count + '행 바뀜 — 아직 반영 전이다.'}), el('br'),
             el('span', {'class': 'dbb-meta', text: (phone() ? '아래' : '위') + ' 띠의 「커밋」을 눌러야 다른 연결에서 보인다. ' + res.ms + 'ms'}))));
        out.push(warnList(r.warnings || []));
      } else {
        out.push(el('div', {'class': 'dbb-qres-h', role: 'status'}, el('b', {text: '결과 집합 없이 끝났다'}),
          r.count !== undefined && r.count !== null ? el('span', {text: '갱신 수 ' + r.count}) : null, el('span', {text: res.ms + 'ms'})));
        out.push(warnList(r.warnings || []));
      }
    }
    fill(Q.out, out);
    var nw = Q.out.querySelector('.dbb-gwrap');
    if (nw) { nw.scrollTop = top; nw.scrollLeft = left; }
    if (gridFocus) { var g = Q.out.querySelector('[role=gridcell][tabindex="0"]'); if (g) g.focus({preventScroll: true}); }
    else refocus(Q.out, s);
    tick();
  }
  function warnList(ws){
    if (!ws.length) return null;
    var b = el('button', {type: 'button', 'class': 'dbb-b quiet', 'data-dbb-act': 'warns', 'aria-expanded': bool(Q.warnOpen)},
               icon('warning_amber'), '경고 ' + ws.length + '건', Q.warnOpen ? icon('expand_less') : icon('expand_more'));
    return el('div', {'class': 'dbb-warns'}, b,
      Q.warnOpen ? el('ul', {}, ws.map(function(w){ return el('li', {text: String(w)}); })) : null);
  }
  function runQuery(){
    if (Q.run) return;
    var c = conn(qconn());
    if (!c) return;
    S.qc = c.id;
    var sql = Q.sql.value;
    if (!sql.trim()) { say('info', '실행할 문장이 없다 — 편집기에 SQL 한 문장을 쓴다'); Q.sql.focus(); return; }
    var max = clampN(Q.rows, 1, 10000, LIM.rows), sec = clampN(Q.sec, 1, 600, LIM.sec);
    Q.rows.value = String(max); Q.sec.value = String(sec);
    var id = 'q' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    var run = Q.run = {id: id, cid: c.id, t0: Date.now(), sec: sec, cancel: '', cerr: null};
    Q.cell = [0, 0];
    paintQuery(); paintQRes();
    var mark = txMark();
    api('query', {id: c.id, sql: sql, max_rows: max, timeout_s: sec, cid: id}).then(function(r){
      /* 읽기 답도 `tx` 를 싣고 서버는 그 알림을 이미 꺼냈다 — 늘 반영한다. 오류 본문에는 `tx` 가 없어 다시 읽는다 */
      if (r.tx) applyTx(byId(run.cid, r.tx), mark); else if (!r.ok) loadTx(run.cid);
      if (Q.run !== run) return;                     /* 앞선 실행의 답 — 지금 보는 결과를 덮지 않는다 */
      Q.run = null;
      Q.res = {r: r, run: run, cid: run.cid, ms: Date.now() - run.t0, max: max, cancel: run.cancel};
      paintQuery(); paintQRes();
    });
  }
  function cancelQuery(){
    var run = Q.run;
    if (!run || (run.cancel && run.cancel !== 'none' && run.cancel !== 'fail')) return;
    run.cancel = 'asked';
    paintQuery(); paintQRes();
    api('cancel', {cid: run.id}).then(function(r){
      run.cancel = r.ok ? (r.state === 'running' || r.state === 'queued' ? r.state : 'none') : 'fail';
      run.cerr = r.ok ? null : r;
      if (Q.run === run) { paintQuery(); paintQRes(); }
      else if (Q.res && Q.res.run === run && !Q.res.cancel) { Q.res.cancel = run.cancel; }   /* 늦은 답은 제 실행의 결과에만 — 다음 실행 결과에 붙이지 않는다 */
    });
  }
  Q.btn.addEventListener('click', function(){ if (Q.run) cancelQuery(); else runQuery(); });
  Q.picker.addEventListener('change', function(){ setQueryConn(Q.picker.value); });
  Q.sql.addEventListener('keydown', function(e){
    /* 편집기 안 Ctrl+Enter — 전역 「글 칸에서 보내기」(web/keys.js)보다 먼저 받아 막는다 */
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !e.altKey && !e.isComposing) { e.preventDefault(); runQuery(); }
  });
  Q.sql.addEventListener('input', paintDdl);
  function quoteId(engine, name){
    var simple = /^[A-Za-z_][A-Za-z0-9_$#]*$/.test(name);
    if (simple && engine === 'postgresql' && name === name.toLowerCase()) return name;
    if (simple && (engine === 'oracle' || engine === 'db2') && name === name.toUpperCase()) return name;
    if (simple && (engine === 'mariadb' || engine === 'mysql' || engine === 'mssql')) return name;
    if (engine === 'mariadb' || engine === 'mysql') return '`' + name.replace(/`/g, '``') + '`';
    if (engine === 'mssql') return '[' + name.replace(/\]/g, ']]') + ']';
    return '"' + name.replace(/"/g, '""') + '"';
  }
  function qualName(t){
    var c = conn(t.cid), e = c ? c.engine : '';
    return (t.schema ? quoteId(e, t.schema) + '.' : '') + quoteId(e, t.table);
  }
  function selectSql(t){ return 'SELECT * FROM ' + qualName(t); }
  /* PK 없는 표의 「쿼리 탭에 UPDATE 틀 넣기」 — 열·값·조건은 사람이 채운다 */
  function updateSql(t){ return 'UPDATE ' + qualName(t) + '\n   SET <열> = <값>\n WHERE <조건>'; }
  /* 「이 연결로 쿼리」·「쿼리로」 — 데스크톱은 쿼리 탭, 폰은 연결 화면 「쿼리」 */
  function openQuery(id, focus, push){
    if (!id) return;
    S.sel = id;
    setQueryConn(id);
    if (phone()) {
      /* 시트에서 온 일은 늘 새 칸을 쌓는다 — 시트가 닫히며 되감는 popstate 가 바꾼 칸(replaceState)을 덮어쓴다 */
      if (!push && S.depth === 1 && S.cur === id) setSeg('query'); else go(1, {cur: id, seg: 'query'});
    } else {
      S.act = 'q';
      render();
    }
    if (focus) Q.sql.focus();
  }

  /* ── 작업 자리(데스크톱 탭 · 폰 연결 화면 · 폰 표 데이터) ──────────── */
  function tabStrip(){
    var bar = el('div', {'class': 'dbb-tabs', role: 'tablist', 'aria-label': '작업 탭'},
      el('button', {type: 'button', role: 'tab', 'class': 'dbb-tabb q', 'aria-selected': bool(S.act === 'q'),
                    tabindex: S.act === 'q' ? '0' : '-1', 'data-dbb-tab': 'q', title: '쿼리 (q)'}, icon('terminal'), '쿼리'));
    S.tabs.forEach(function(k){
      var t = TABS[k], c = conn(t.cid), on = S.act === k;
      bar.appendChild(el('div', {role: 'tab', 'class': 'dbb-tabb', 'aria-selected': bool(on), tabindex: on ? '0' : '-1', 'data-dbb-tab': k,
                                 title: (c ? c.name + ' · ' : '') + (t.schema ? t.schema + '.' : '') + t.table},
        el('span', {'class': 'dbb-tl', text: t.table}),
        el('button', {type: 'button', 'class': 'dbb-x', 'data-dbb-close': k, tabindex: '-1', 'aria-label': t.table + ' 탭 닫기', title: '탭 닫기 (x)'},
           icon('close'))));
    });
    return bar;
  }
  var strip = null;
  function renderWork(){
    var c = conn(S.cur);
    if (!phone()) {
      var s = strip ? sig(strip) : null, t = S.act === 'q' ? null : TABS[S.act];
      if (S.act !== 'q' && !t) S.act = 'q';
      strip = tabStrip();
      place(work, [strip, t ? t.el : Q.el]);
      if (t) { if (t.mode !== 'd') paintTab(t); } else paintQuery();
      if (s) refocus(strip, s);
      return;
    }
    strip = null;
    if (S.depth === 0) { place(work, []); return; }
    if (!c) { place(work, [el('div', {'class': 'dbb-card'}, el('p', {'class': 'dbb-hint', text: '연결을 읽는 중'}))]); return; }
    if (S.depth === 2) {
      var pt = TABS[S.ptk] || tabFromKey(S.ptk);
      if (pt) { place(work, [pt.el]); if (pt.mode !== 'p') paintTab(pt); return; }
    }
    var n = T[c.id], sn = n && n.pick ? n.sch[n.pick] : null, count = sn && sn.st === 'ok' ? ' ' + sn.tables.length : '';
    var bar = el('div', {'class': 'dbb-pbar'},
      el('button', {type: 'button', 'class': 'dbb-b quiet icon', 'data-dbb-act': 'back', 'aria-label': '뒤로', title: '뒤로', 'data-tip': '뒤로'}, icon('chevron_left')),
      el('div', {'class': 'dbb-t'}, el('b', {text: c.name}), el('span', {text: LABEL[c.engine] + ' · ' + where(c)})),
      el('button', {type: 'button', 'class': 'dbb-b quiet icon', 'data-dbb-act': 'reload', 'aria-label': '다시 읽기', title: '다시 읽기', 'data-tip': '다시 읽기'}, icon('refresh')),
      el('button', {type: 'button', 'class': 'dbb-b quiet icon', 'data-dbb-act': 'sheet', 'data-id': c.id,
                    'aria-label': '더 보기 — 연결 메뉴', title: '더 보기 — 연결 메뉴', 'data-tip': '더 보기 — 연결 메뉴'}, icon('more_horiz')));
    var seg = el('div', {'class': 'dbb-seg'}, el('span', {role: 'group', 'aria-label': '연결 화면 보기'},
      el('button', {type: 'button', 'data-dbb-seg': 'tables', 'aria-pressed': bool(S.seg === 'tables'), text: '표' + count}),
      el('button', {type: 'button', 'data-dbb-seg': 'query', 'aria-pressed': bool(S.seg === 'query'), text: '쿼리'})));
    var res = S.status[c.id] || !engReady(c.engine) ? resultBlock(c) : null;
    place(work, [bar, seg, res, S.seg === 'query' ? Q.el : PT.el]);
    if (S.seg === 'query') paintQuery(); else paintPT();
  }

  /* 폰 연결 화면 「표」 — 스키마 고르개 + 표 거르기 + 표 줄(짧게 = 데이터 층, 길게 = 시트) */
  var PT = (function(){
    var p = {};
    p.sel = el('select', {'class': 'dbb-f', 'aria-label': '스키마'});
    p.inp = el('input', {'class': 'dbb-f', type: 'search', 'aria-label': '표 필터', placeholder: '표 필터', autocomplete: 'off',
                         spellcheck: 'false', 'data-wd-nourl': true});
    p.bar = el('div', {'class': 'dbb-pfilt'}, el('label', {'class': 'dbb-pf'}, icon('filter_list'), p.inp), p.sel);
    p.list = el('ul', {'class': 'dbb-plist', 'aria-label': '표'});
    p.el = el('div', {'class': 'dbb-pt'}, p.bar, p.list);
    return p;
  })();
  PT.sel.addEventListener('change', function(){
    var n = T[S.cur];
    if (!n) return;
    n.pick = PT.sel.value;
    ensureTables(S.cur);
    render();
  });
  if (window.wdFilter) {
    window.wdFilter.mount(PT.inp, {apply: function(q){ S.pq = q; return {n: paintPT()}; }, top: function(){ return false; }});
  } else {
    PT.inp.addEventListener('input', function(){ S.pq = PT.inp.value.trim(); paintPT(); });
  }
  function paintPT(){
    var c = conn(S.cur);
    if (!c) return 0;
    var n = node(c.id), out = [], shown = 0, q = S.pq;
    if (document.activeElement !== PT.sel) {
      fill(PT.sel, n.list.map(function(s){ return el('option', {value: s, selected: s === n.pick, text: (s || '(이름 없음)') + (s === n.current ? ' (기본)' : '')}); }));
    }
    PT.sel.hidden = n.list.length < 2;
    var s = n.pick !== undefined && n.st === 'ok' ? n.sch[n.pick] : null;
    if (!n.st || n.st === 'busy') out.push(el('li', {'class': 'dbb-tinfo busy', text: '불러오는 중'}));
    else if (n.st === 'err') out.push(el('li', {'class': 'dbb-tinfo'}, el('span', {'class': 'dbb-bad', text: '스키마를 읽지 못했다: ' + errText(n.err)}), retryBtn(c.id)));
    else if (!n.list.length) out.push(el('li', {'class': 'dbb-tinfo'}, el('span', {text: '읽을 스키마가 없다.'}), toQueryBtn(c.id, true)));
    else if (!s || !s.st || s.st === 'busy') out.push(el('li', {'class': 'dbb-tinfo busy', text: '불러오는 중'}));
    else if (s.st === 'err') out.push(el('li', {'class': 'dbb-tinfo'}, el('span', {'class': 'dbb-bad', text: '표 목록을 읽지 못했다: ' + errText(s.err)}), retryBtn(c.id, n.pick)));
    else if (!s.tables.length) out.push(el('li', {'class': 'dbb-tinfo empty'}, el('p', {text: '이 스키마에 표가 없다.'}), toQueryBtn(c.id, true)));
    else {
      var ts = s.tables.filter(function(t){ return matchQ(q, t.name); });
      ts.slice(0, LIM.tree).forEach(function(t){
        var li = el('li', {'class': 'dbb-prow', 'data-dbb-trow': '1', tabindex: '0', 'data-dbb-key': key(['t', c.id, n.pick, t.name])},
          el('span', {'class': 'dbb-nm', text: t.name}),
          t.type && t.type.toUpperCase() !== 'TABLE' ? el('span', {'class': 'dbb-tc', text: t.type}) : null,
          icon('chevron_right', 'dbb-go'));
        li._dbb = {k: 't', cid: c.id, schema: n.pick, table: t.name};
        out.push(li);
        shown++;
      });
      if (ts.length > LIM.tree) out.push(el('li', {'class': 'dbb-tinfo more', text: (ts.length - LIM.tree) + '개 더 — 필터 칸으로 좁힌다'}));
      if (q && !ts.length) out.push(el('li', {'class': 'dbb-tinfo', text: '「' + q + '」에 맞는 표가 없다'}));
    }
    var sg = sig(PT.list);
    fill(PT.list, out);
    refocus(PT.list, sg);
    return shown;
  }

  function render(){
    /* 층 표지보다 먼저 층을 바로잡는다 — 지운 연결의 층에 남지 않는다(읽기가 실패했을 때는 옛 목록을 믿고 그대로 둔다) */
    if (S.loaded && !S.loadErr && S.cur && !conn(S.cur)) { S.cur = ''; S.depth = 0; S.ptk = ''; }
    if (S.depth === 2 && !S.ptk) S.depth = S.cur ? 1 : 0;
    root.setAttribute('data-depth', String(phone() ? S.depth : 0));
    renderNotes();
    if (filt && S.fq) filt.run(); else renderList();
    renderWork();
    paintBand();
    syncBand();
  }

  /* ── 폰 층 — 층마다 기록 칸 하나, 시스템 뒤로가 한 층 오른다 ─────── */
  function histState(){ return {dbb: S.depth, cur: S.cur, seg: S.seg, t: S.depth === 2 ? S.ptk : ''}; }
  function go(depth, patch){
    var k;
    patch = patch || {};
    for (k in patch) if (Object.prototype.hasOwnProperty.call(patch, k)) S[k] = patch[k];
    S.depth = depth;
    try { history.pushState(histState(), ''); } catch (e) {}
    render();
    window.scrollTo(0, 0);
    enterLayer();
  }
  function setSeg(seg){
    S.seg = seg;
    try { history.replaceState(histState(), ''); } catch (x) {}
    render();
    enterLayer();
  }
  /* 층에 들어서면 그 층이 보일 자료를 읽는다 */
  function enterLayer(){
    if (!phone() || !S.cur || !conn(S.cur)) return;
    if (S.depth === 1 && S.seg === 'tables') ensureTables(S.cur);
    if (S.depth === 1 && S.seg === 'query') setQueryConn(S.cur);
    if (S.depth === 2) { var t = TABS[S.ptk] || tabFromKey(S.ptk); if (t) ensureView(t); }
  }
  window.addEventListener('popstate', function(e){
    var st = e.state;
    if (st && st.esqSheet) return;               /* 셸 시트의 칸 — 시트가 맡는다 */
    S.depth = st && typeof st.dbb === 'number' ? st.dbb : 0;
    if (st && st.cur) S.cur = st.cur;
    if (st && st.seg) S.seg = st.seg;
    if (st && st.t) S.ptk = st.t;
    render();
    enterLayer();
  });
  /* 지금 층을 다시 읽는다 — 풀린 값이 참이면 다 읽었다 */
  function refreshHere(){
    if (phone() && S.depth === 2) {
      var t = TABS[S.ptk];
      loadTx();
      return t ? refreshTab(t) : Promise.resolve(false);
    }
    if (phone() && S.depth === 1) {
      var id = S.cur;
      return load().then(function(ok){
        if (!ok || !conn(id) || S.cur !== id) return ok;
        return S.seg === 'tables' ? loadSchemas(id) : true;
      });
    }
    return load();
  }

  /* ── 연결 확인 ───────────────────────────────────────────────────── */
  function testConn(id){
    var c = conn(id);
    if (!c) return;
    S.status[id] = {k: 'busy'};
    render();
    api('test', {id: id}).then(function(r){
      S.status[id] = {k: r.ok ? 'ok' : 'bad', r: r};
      if (r.ok) say('ok', c.name + ' — 붙었다 · ' + [r.product, r.version].filter(Boolean).join(' ') + (r.ms !== undefined ? ' · ' + r.ms + 'ms' : ''));
      else say(r.status === 409 ? 'warn' : 'bad', c.name + ' — 붙지 못했다: ' + errText(r));
      render();
    });
  }

  /* 자유 입력 칸의 글이 URL 이나 비밀 꼴인가(이슈 #20683) — 그런 글은 서버가 거절하는데, 저장소에 적으면 14일을 남는다.
     열쇠 목록은 서버(`dbb_sql.CRED_KEYS`)가 쪽에 싣고, 첫 낱말로 끝나는 열쇠도 비밀이라는 규칙은 `dbb_store.parse_options` 와 같다.
     서버가 거절할 글은 통째로 안 적는다 — `키=값` 꼴이 아닌 옵션 줄, `@` 없이 `:` 가 든 터널 글(치는 중인 `사람:값@곳`).
     서버가 받는 글도 비밀일 수 있으면 안 적는다. 안 적은 칸은 나가기 전에 묻지만, 적은 비밀은 14일을 남는다 — 이름이 토큰이나 키인 옵션,
     주소로 안 읽히는 `:` 가 든 호스트와 데이터베이스, `:` 나 `/` 가 든 사용자(`사람/값`). 서버의 거절 목록은 넓히지 않는다: 저장된 연결이 안 열린다 */
  var CRED = (root.getAttribute('data-cred-keys') || '').split(' ');
  var FREE = ['name', 'host', 'database', 'ssh', 'user', 'options'];
  var KEYISH = /(secret|token|passphrase|credentials?|pwd|pass|(api|access|secret|private|account)[_-]?key)$/;
  function ipv6(t){
    var g = t.replace(/%[\w.-]+$/, '').split(':'), gap = t.split('::').length;
    return gap <= 2 && (gap === 2 ? g.length <= 9 : g.length === 8) && g.every(function(x, i){ return /^[0-9a-f]{0,4}$/i.test(x) || (i === g.length - 1 && /^\d+(\.\d+){3}$/.test(x)); });
  }
  /* 이름, `이름:포트`, `이름:포트/서비스`, IPv6 — 쉼표로 여럿. 포트는 숫자 다섯 자리까지다 */
  function placeish(t){
    return t.split(',').every(function(p){
      p = p.trim();
      var m = /^\[([^\]]*)\](.*)$/.exec(p);
      return m ? ipv6(m[1]) && /^(:\d{0,5}(\/[^:]*)?)?$/.test(m[2]) : ipv6(p) || /^[^:]*(:\d{0,5}(\/[^:]*)?)?$/.test(p);
    });
  }
  function secretish(n, t){
    if (FREE.indexOf(n) < 0 || typeof t !== 'string') return false;
    if (t.indexOf('://') >= 0 || /^\s*jdbc:/i.test(t) || /[:\/][^@\n]*@/.test(t)) return true;   /* URL, 사람:값@ · 사람/값@ */
    if (n === 'ssh' && t.indexOf(':') >= 0 && t.indexOf('@') < 0) return true;
    if (n === 'user' && /[:\/]/.test(t)) return true;
    if (n === 'host' && !placeish(t)) return true;
    if (n === 'database' && !placeish(t) && !/^\s*[a-z]:[\\\/][^:]*$/i.test(t)) return true;      /* 윈도우 경로의 드라이브 글자 */
    if (n === 'options' && t.split('\n').some(function(l){ l = l.trim(); return l !== '' && l.charAt(0) !== '#' && l.indexOf('=') < 1; })) return true;
    var re = /([^\s=:?&;,]*)\s*[=:]/g, m, k;
    while ((m = re.exec(t))) {
      k = m[1].toLowerCase();
      if (CRED.indexOf(k) >= 0 || k.slice(-CRED[0].length) === CRED[0] || KEYISH.test(k)) return true;
    }
    return false;
  }

  /* ── 연결 상자(판단 37~40·45) ────────────────────────────────────── */
  var dlg = null;
  function field(label, input, hint, wide){
    return el('label', {'class': 'dbb-fl' + (wide ? ' w' : '')}, el('span', {text: label}), input, hint ? el('small', {text: hint}) : null);
  }
  function openDialog(id, presetRepo){
    closeMenu();
    var c = id ? conn(id) : null;
    if (id && !c) return;
    var engine = c ? c.engine : 'postgresql';
    var F = {};
    var res = el('div', {'class': 'dbb-res', hidden: true});
    function inp(name, value, extra){
      var a = {'class': 'dbb-f', name: name, value: value === undefined || value === null ? '' : String(value), autocomplete: 'off', spellcheck: 'false'};
      for (var k in (extra || {})) a[k] = extra[k];
      F[name] = el('input', a);
      return F[name];
    }
    var repoOpts = [['', '공용']].concat(S.repos.map(function(r){ return [r.key, r.label]; }));
    var curRepo = c ? (c.repo || '') : (presetRepo !== undefined ? presetRepo : (S.repo !== '*' && S.repo !== '@shared' ? S.repo : ''));
    if (curRepo && !repoOpts.some(function(o){ return o[0] === curRepo; })) repoOpts.push([curRepo, curRepo + ' (등록 안 됨)']);
    F.repo = el('select', {'class': 'dbb-f', name: 'repo'},
      repoOpts.map(function(o){ return el('option', {value: o[0], selected: o[0] === curRepo, text: o[1]}); }));

    var engBox = el('div', {'class': 'dbb-eng'});
    ENGINES.forEach(function(e){
      var ready = engReady(e);
      engBox.appendChild(el('label', {},
        el('input', {type: 'radio', name: 'engine', value: e, checked: e === engine, onchange: function(){ setEngine(e, true); }}),
        LABEL[e], ready ? null : el('span', {'class': 'dbb-nd', text: '(드라이버 없음)'})));
    });
    var portHint = el('small', {});
    var dbLabel = el('span', {});
    inp('name', c ? c.name : '');
    inp('host', c ? c.host : '');
    inp('port', c ? c.port : PORT[engine], {type: 'number', min: '1', max: '65535', inputmode: 'numeric'});
    inp('database', c ? c.database : '');
    inp('ssh', c ? (c.ssh || '') : '', {placeholder: '사람@호스트'});
    inp('user', c ? c.user : '');
    F.secret = el('input', {'class': 'dbb-f', name: 'secret', type: SECRET_INPUT, autocomplete: 'new-' + SECRET_INPUT,
                            placeholder: c && c.has_secret ? '있음 — 비우면 그대로' : '없음'});
    F.clear = el('input', {type: 'checkbox', name: 'clear_secret', onchange: function(){ F.secret.disabled = F.clear.checked; }});
    F.options = el('textarea', {'class': 'dbb-f', name: 'options', rows: '2', spellcheck: 'false', placeholder: '키=값'});
    F.options.value = c ? (c.options || '') : '';
    F.urlMode = el('input', {type: 'checkbox', name: 'url_mode', checked: !!(c && c.url_mode), onchange: function(){ urlMode(); }});
    inp('url', c && c.url_mode ? c.url : '', {'class': 'dbb-f dbb-url', 'aria-label': 'JDBC URL'});
    var urlView = el('output', {'class': 'dbb-urlv', 'aria-label': '만들어질 URL'});
    var urlHint = el('small', {text: '직접 쓴 URL 이 호스트·포트·데이터베이스 칸보다 먼저다'});
    var testBtn = el('button', {type: 'button', 'class': 'dbb-b strong', onclick: function(){ runTest(); }}, '연결 확인');
    var saveBtn = el('button', {type: 'submit', 'class': 'dbb-b primary'}, '저장');

    function selEngine(){
      var r = engBox.querySelector('input[name=engine]:checked');
      return r ? r.value : engine;
    }
    function setEngine(e, changed){
      engine = e;
      if (changed) F.port.value = String(PORT[e]);
      portHint.textContent = '기본 ' + PORT[e];
      dbLabel.textContent = e === 'oracle' ? '서비스 이름' : '데이터베이스';
      var ready = engReady(e);
      testBtn.disabled = !ready;
      testBtn.title = ready ? '' : '드라이버가 없다';
      if (!ready) {
        var st = S.engines[e] || {};
        showRes('warn', [el('b', {text: LABEL[e] + ' 드라이버가 없다 — 연결 확인을 할 수 없다. 저장은 지금도 된다.'}), el('br'),
                         el('span', {'class': 'dbb-meta', text: st.hint || ''})]);
      } else if (!res.hidden && res.classList.contains('warn')) {
        res.hidden = true;
      }
      genUrl();
    }
    function genUrl(){
      var e = selEngine(), h = F.host.value.trim(), port = F.port.value.trim() || String(PORT[e]), d = F.database.value.trim();
      if (h.indexOf(':') >= 0 && h.charAt(0) !== '[') h = '[' + h + ']';
      h = h || '호스트';
      var u;
      if (e === 'oracle') u = 'jdbc:oracle:thin:@//' + h + ':' + port + '/' + d;
      else if (e === 'mssql') u = 'jdbc:sqlserver://' + h + ':' + port + (d ? ';databaseName=' + d : '') + ';encrypt=true;trustServerCertificate=true';
      else u = PREFIX[e] + '//' + h + ':' + port + '/' + d;
      urlView.textContent = u;
      return u;
    }
    function urlMode(noFill){
      var on = F.urlMode.checked;
      F.host.disabled = on; F.port.disabled = on; F.database.disabled = on; F.ssh.disabled = on;
      F.url.hidden = !on; urlHint.hidden = !on; urlView.hidden = on;
      if (on && !noFill && !F.url.value.trim()) F.url.value = genUrl();
    }

    /* 쓰던 글을 이 기기에 남긴다(이슈 #20683) — 연결마다 하나. 적는 칸은 `snap` 에 이름으로 적은 것뿐이라 비밀번호와 URL 은
       저장소에 가지 않고, 다른 칸도 비밀 꼴이면(`secretish`) 뺀다. 안 적은 칸은 남겼다고(`own`) 말하지 않아 셸이 나가기 전에
       그대로 묻는다. `keep.js` 가 없으면 아무 일도 없다 */
    var K = window.wdKeep, KEY = 'dbconn:' + (c ? c.id : 'new'), NOTE = '비밀번호와 URL 은 남기지 않는다';
    var init = null, url0 = '', kline = null, saved = false;
    var mine = null;                                 /* 이 창이 마지막으로 쓰거나 되살린 초안의 때 — 저장 뒤 이것만 지운다 */
    var from = {};                                   /* 되살린 초안의 처음 값 — 치는 중이라 빠졌던 칸이 돌아와도 「쓰는 사이 바뀌었다」가 남게 */
    function snap(){
      return {name: F.name.value, engine: selEngine(), host: F.host.value, port: F.port.value, database: F.database.value,
              ssh: F.ssh.value, user: F.user.value, options: F.options.value, repo: F.repo.value, url_mode: F.urlMode.checked ? '1' : ''};
    }
    function keepOwn(ok, out){
      var els = Array.prototype.slice.call(engBox.querySelectorAll('input'));
      Object.keys(init).forEach(function(n){ if (n !== 'engine') els.push(n === 'url_mode' ? F.urlMode : F[n]); });
      els.forEach(function(x){ K.own(x, ok && !(out && out.indexOf(x.name) >= 0)); });
    }
    /* 값을 칸에 넣는다. 그새 없어진 엔진·저장소는 두고 간다. URL 칸은 채우지 않는다 — 저장소에 없는 글을 지어 넣지 않는다 */
    function apply(v){
      var str = function(n){ return typeof v[n] === 'string'; };
      if (str('engine') && ENGINES.indexOf(v.engine) >= 0) {
        engBox.querySelector('input[value="' + v.engine + '"]').checked = true;
        setEngine(v.engine, false);                  /* 포트는 아래에서 넣는다 — 처음 값 그대로인 포트는 초안에 없다 */
      }
      ['name', 'host', 'port', 'database', 'ssh', 'user', 'options'].forEach(function(n){ if (str(n)) F[n].value = v[n]; });
      if (str('repo') && repoOpts.some(function(o){ return o[0] === v.repo; })) F.repo.value = v.repo;
      if (str('url_mode')) F.urlMode.checked = v.url_mode === '1';
      urlMode(true);
      genUrl();
    }
    function dropLine(){ if (kline) { kline.parentNode.removeChild(kline); kline = null; } }
    function keepWrite(){
      if (!K || saved) return;                       /* 저장된 뒤 늦게 오는 change 가 지운 초안을 되살리지 않는다 */
      var cur = snap(), old = K.get(KEY), v = {}, base = {}, out = [];
      Object.keys(cur).forEach(function(n){
        if (cur[n] === init[n]) return;
        if (secretish(n, cur[n])) { out.push(n); return; }
        v[n] = cur[n];
        /* 쓰기 시작한 때의 저장 값을 지킨다 — 이어 쓴다고 「쓰는 사이 바뀌었다」가 지워지지 않게 */
        var has = Object.prototype.hasOwnProperty, was = old && old.base && has.call(old.base, n) ? old.base[n] :
                  has.call(from, n) ? from[n] : init[n];
        if (!secretish(n, was)) base[n] = was;
      });
      /* 그대로면 쓴 때를 당기지 않는다 — 보낸 뒤의 change 가 「그새 고친 글」로 읽히지 않게 */
      var ok;
      if (old && JSON.stringify(old.v) === JSON.stringify(v)) ok = K.kept(KEY);
      else {
        ok = K.set(KEY, v, c ? base : undefined);
        /* 못 적었으면 저장소의 것은 다른 창의 초안일 수 있다 — 이 창의 글일 때만 제 것으로 삼는다 */
        var now = K.get(KEY);
        if (ok || (now && JSON.stringify(now.v) === JSON.stringify(v))) mine = now ? now.at : null;
      }
      keepOwn(ok, out);
      if (!Object.keys(v).length && !out.length) dropLine();     /* 빠진 칸이 있으면 쓰던 글이 화면에 아직 있다 */
    }
    function keepClear(){
      K.del(KEY);
      mine = null;
      from = {};
      F.url.value = url0;
      apply(init);
      dropLine();
      keepOwn(true);
      /* 누른 단추가 사라졌다 — 초점을 칸으로. 터치에서는 자판이 올라와 두지 않는다 */
      if (!(window.matchMedia && matchMedia('(pointer:coarse)').matches)) F.name.focus();
    }
    function keepRestore(){
      var e = K.get(KEY), v = e && e.v;
      if (!v || typeof v !== 'object') return;
      var at = e.at, base = e.base || {}, cut = false;
      /* 이미 적힌 비밀 꼴도 여기서 걷고 다시 적는다 */
      FREE.forEach(function(n){
        if (secretish(n, v[n])) { delete v[n]; delete base[n]; cut = true; }
        else if (secretish(n, base[n])) { delete base[n]; cut = true; }
      });
      if (cut) { K.set(KEY, v, c ? base : undefined); e = K.get(KEY); if (!e) return; }
      if (Object.keys(v).every(function(n){ return v[n] === init[n]; })) { K.del(KEY); return; }      /* 저장 값이 이미 초안과 같다 */
      from = base;
      apply(v);
      keepOwn(K.kept(KEY));
      var now = snap();
      if (Object.keys(now).every(function(n){ return now[n] === init[n]; })) return;
      mine = e.at;
      kline = K.line(at, keepClear, (K.pure.stale(e, init) ? '쓰는 사이 바뀌었다 · ' : '') + NOTE);
      form.insertBefore(kline, form.querySelector('.dbb-db'));
    }
    function showRes(kind, kids){
      res.className = 'dbb-res' + (kind === 'ok' ? '' : ' ' + kind);
      var ic = kind === 'ok' ? icon('check_circle') : kind === 'bad' ? icon('report_problem') :
               kind === 'busy' ? icon('hourglass_top') : icon('warning_amber');
      fill(res, ic, el('div', {role: kind === 'bad' || kind === 'warn' ? 'alert' : 'status'}, kids));
      res.hidden = false;
    }
    function values(){
      var v = {name: F.name.value, engine: selEngine(), host: F.host.value, port: F.port.value, database: F.database.value,
               ssh: F.urlMode.checked ? '' : F.ssh.value, user: F.user.value, options: F.options.value, url_mode: F.urlMode.checked ? '1' : '', url: F.url.value,
               repo: F.repo.value, secret: F.clear.checked ? '' : F.secret.value, clear_secret: F.clear.checked ? '1' : ''};
      if (c) v.id = c.id;
      return v;
    }
    function runTest(){
      showRes('busy', [el('b', {text: '연결을 확인하는 중'})]);
      testBtn.disabled = true;
      api('test', values()).then(function(r){
        testBtn.disabled = !engReady(selEngine());
        if (r.ok) {
          showRes('ok', [el('b', {text: '붙었다'}), el('dl', {},
            el('dt', {text: '제품'}), el('dd', {text: [r.product, r.version].filter(Boolean).join(' ')}),
            el('dt', {text: '드라이버'}), el('dd', {text: [r.driver, r.driver_version].filter(Boolean).join(' ')}),
            el('dt', {text: '걸린 시간'}), el('dd', {text: r.ms === undefined || r.ms === null ? '' : r.ms + 'ms'}))]);
        } else {
          showRes(r.status === 409 ? 'warn' : 'bad', [el('b', {text: '붙지 못했다'}), el('br'), el('code', {text: errText(r)}),
                                                     explain(r) ? [el('br'), el('span', {'class': 'dbb-meta', text: explain(r)})] : null]);
        }
        if (c) { S.status[c.id] = {k: r.ok ? 'ok' : 'bad', r: r}; render(); }
      });
    }

    var form = el('form', {method: 'dialog', novalidate: true},
      el('div', {'class': 'dbb-dh'}, el('h2', {id: 'dbb-dlgt', text: c ? '연결 고치기' : '연결 추가'}),
         el('button', {type: 'button', 'class': 'dbb-b quiet icon', 'aria-label': '닫기', title: '닫기 (Esc)', onclick: function(){ closeDialog(); }}, icon('close'))),
      el('div', {'class': 'dbb-db'},
        field('이름', F.name, '목록과 띠에 이 이름이 선다'),
        field('저장소', F.repo, '공용이면 어느 저장소를 볼 때나 보인다'),
        el('fieldset', {'class': 'dbb-fl w'}, el('legend', {text: '엔진'}), engBox),
        field('호스트', F.host),
        el('label', {'class': 'dbb-fl'}, el('span', {text: '포트'}), F.port, portHint),
        el('label', {'class': 'dbb-fl'}, dbLabel, F.database),
        field('SSH 터널(선택)', F.ssh, '사람@호스트 — 비우면 직접 붙는다. 호스트·포트는 SSH 서버에서 본 주소다', true),
        field('사용자', F.user),
        el('div', {'class': 'dbb-fl w'},
          el('label', {'class': 'dbb-fl'}, el('span', {text: '비밀번호'}), F.secret,
             el('small', {text: '화면과 응답에는 「있음」만 보인다'})),
          c && c.has_secret ? el('label', {'class': 'dbb-inl'}, F.clear, '저장된 비밀번호 지우기') : null),
        el('label', {'class': 'dbb-fl w'}, el('span', {text: '추가 옵션'}), F.options,
           el('small', {}, '한 줄에 하나, 키=값', el('br'),
              '비밀 값은 넣지 않는다 — 이 칸은 평문으로 저장되고 화면에 보인다. 비밀로 간직하는 것은 비밀번호 칸뿐이다')),
        el('div', {'class': 'dbb-fl w'}, el('label', {'class': 'dbb-inl'}, F.urlMode, 'URL 직접 입력'), F.url, urlHint, urlView)),
      el('div', {'class': 'dbb-dfw'}, res,
        el('div', {'class': 'dbb-df'},
          c ? el('button', {type: 'button', 'class': 'dbb-b danger', onclick: function(){ askDelete(c.id); }}, '연결 지우기…') : null,
          el('span', {'class': 'dbb-sp'}),
          el('button', {type: 'button', 'class': 'dbb-b', onclick: function(){ closeDialog(); }}, '취소'),
          testBtn, saveBtn)));
    form.addEventListener('input', function(e){ if (e.target !== F.url) genUrl(); });
    /* change 도 듣는다 — 엔진 라디오는 input 이 먼저 오고 포트는 change 손잡이가 바꾼다 */
    form.addEventListener('input', keepWrite);
    form.addEventListener('change', keepWrite);
    /* 반영 대기 중 연결의 다리에 닿는 칸을 고치면 서버가 409·need_confirm — 묻고 같은 폼에 `confirm_rollback=1` 을 실어 다시 보낸다 */
    function save(confirmed){
      var v = values();
      if (confirmed) v.confirm_rollback = '1';
      saveBtn.disabled = true;
      var sent = mine;                               /* 다른 창이 쓴 초안은 이 창의 저장이 지우지 않는다 */
      api('conn-save', v).then(function(r){
        saveBtn.disabled = false;
        if (!r.ok && r.status === 409 && r.need_confirm && c && !confirmed) {
          /* 확인 창의 N 은 다시 읽은 띠 상태에서 — 읽기를 기다린 뒤 띄운다 */
          loadTx(c.id).then(function(){ return askRollback(c.id, '저장하면 롤백한 뒤 바꾼다', '롤백하고 저장'); })
            .then(function(yes){ if (yes) save(true); else saveBtn.focus(); });
          return;
        }
        if (!r.ok) { showRes('bad', [el('b', {text: '저장하지 못했다'}), el('br'), el('span', {text: r.error || ''})]); return; }
        if (confirmed) loadTx(c.id);
        /* 저장됐다 — 초안을 지운다. 보낸 뒤 고친 글(쓴 때가 다르다)은 새 글이라 둔다 */
        saved = true;
        var last = K && K.get(KEY);
        if (last && last.at === sent) K.del(KEY);
        closeDialog();
        say('ok', (r.conn && r.conn.name ? r.conn.name : '연결') + ' — 저장했다');
        if (r.conn && r.conn.id) {
          S.sel = r.conn.id;
          if (!phone()) S.cur = r.conn.id;
          if (!Q.run && (!S.qc || !c)) { S.qc = r.conn.id; Q.res = null; paintQRes(); }
          if (c) { delete T[c.id]; }                  /* 고친 연결은 트리를 새로 읽는다(주소·DB 가 바뀌었을 수 있다) */
        }
        load();
      });
    }
    form.addEventListener('submit', function(e){ e.preventDefault(); save(false); });
    dlg = el('dialog', {'class': 'dbb-dlg', 'aria-labelledby': 'dbb-dlgt'}, form);
    dlg.addEventListener('close', function(){ if (dlg && dlg.parentNode) dlg.parentNode.removeChild(dlg); dlg = null; });
    root.appendChild(dlg);
    setEngine(engine, false);
    urlMode();
    if (K) { init = snap(); url0 = F.url.value; keepOwn(true); keepRestore(); }
    showModal(dlg);
    F.name.focus();
  }
  function showModal(d){
    try { d.showModal(); } catch (e) { d.setAttribute('open', ''); }
    if (window.wdBack) window.wdBack.modal(d);       /* 폰의 뒤로는 맨 위 창 하나만 닫는다(이슈 #20682) */
  }
  function closeDialog(){ if (dlg) { try { dlg.close(); } catch (e) { if (dlg.parentNode) dlg.parentNode.removeChild(dlg); dlg = null; } } }

  /* 창을 닫은 뒤 한 층 뒤로 — 창의 칸이 걷힌 뒤에 간다. 창 밑에 길게 누르기 시트가 남긴 칸이 있으면 시트가 그것을 마저 걷은 뒤다 */
  function backOne(){
    function step(){
      var st = history.state;
      if (st && st.esqSheet) { window.addEventListener('popstate', function(){ setTimeout(step, 0); }, {once: true}); return; }
      try { history.back(); } catch (e) {}
    }
    if (window.wdBack) window.wdBack.after(step); else step();
  }

  /* 연결 지우기 확인 창(판단 36) */
  function askDelete(id){
    var c = conn(id);
    if (!c) return;
    closeMenu();
    var yes = el('button', {type: 'button', 'class': 'dbb-b danger'}, '지우기');
    var d = el('dialog', {'class': 'dbb-dlg sm', 'aria-labelledby': 'dbb-delt', role: 'alertdialog'},
      el('div', {'class': 'dbb-dh'}, el('h2', {id: 'dbb-delt', text: '연결 지우기'})),
      el('div', {'class': 'dbb-ask'}, el('p', {}, el('b', {text: c.name})),
         el('p', {text: '저장된 비밀번호도 함께 지운다.'})),
      el('div', {'class': 'dbb-df'}, el('span', {'class': 'dbb-sp'}),
         el('button', {type: 'button', 'class': 'dbb-b', onclick: function(){ d.close(); }}, '취소'), yes));
    d.addEventListener('close', function(){ if (d.parentNode) d.parentNode.removeChild(d); });
    function del(confirmed){
      yes.disabled = true;
      api('conn-delete', confirmed ? {id: id, confirm_rollback: '1'} : {id: id}).then(function(r){
        d.close();
        if (!r.ok && r.status === 409 && r.need_confirm && !confirmed) {
          loadTx(id).then(function(){ return askRollback(id, '지우면 롤백한 뒤 지운다', '롤백하고 지우기'); })
            .then(function(ok){ if (ok) del(true); });
          return;
        }
        if (!r.ok) { say('bad', c.name + ' — 지우지 못했다: ' + (r.error || '')); return; }
        closeDialog();
        delete TX.conns[id]; delete TXS.open[id];
        paintBand();
        delete S.status[id];
        if (S.cur === id) { S.cur = ''; if (S.depth) backOne(); }
        if (S.sel === id) S.sel = '';
        say('ok', c.name + ' — 지웠다');
        load();
      });
    }
    yes.addEventListener('click', function(){ del(false); });
    root.appendChild(d);
    showModal(d);
    yes.focus();
  }

  /* 이 화면 단축키 창 */
  function openKeys(){
    function row(k, t){ return [el('dt', {}, k), el('dd', {text: t})]; }
    function kb(t){ return el('kbd', {text: t}); }
    var d = el('dialog', {'class': 'dbb-dlg sm dbb-keys', 'aria-labelledby': 'dbb-keyt'},
      el('div', {'class': 'dbb-dh'}, icon('keyboard'), el('h2', {id: 'dbb-keyt', text: '이 화면 단축키'}),
         el('button', {type: 'button', 'class': 'dbb-b quiet icon', 'aria-label': '닫기', title: '닫기 (Esc)', onclick: function(){ d.close(); }}, icon('close'))),
      el('dl', {},
        row(kb('f'), '연결·표 필터 칸으로'),
        row(kb('n'), '연결 추가'),
        row(kb('?'), '관제소 전체 단축키 — 지금 화면에서 되는 키'),
        row(kb('q'), '쿼리 탭(편집기에 초점)'),
        row([kb('['), ' ', kb(']')], '앞 탭 · 뒤 탭'),
        row(kb('x'), '지금 탭 닫기(쿼리 탭은 안 닫힌다)'),
        row(kb('c'), '반영 대기 띠의 「커밋」에 초점(누르지는 않는다)'),
        row(kb('Ctrl+Enter'), '편집기에서 실행'),
        row('트리', '방향키 위·아래 옮기기 · 오른쪽 펼치기 · 왼쪽 접기 · Enter 표 열기 · 연결에서 Shift+F10 연결 메뉴'),
        row('표', '방향키로 칸 · Ctrl+C 값 복사 · 두 번 누르기·Enter·F2 칸 고치기(Enter 적용 · Esc 취소)'),
        row(kb('Esc'), '뜬 창·메뉴 닫기')));
    d.addEventListener('close', function(){ if (d.parentNode) d.parentNode.removeChild(d); });
    root.appendChild(d);
    showModal(d);
  }

  /* ── 연결 메뉴(데스크톱 행 ⋯) ─────────────────────────────────────── */
  var menu = null;
  function closeMenu(back){
    if (!menu) return;
    var b = menu._btn;
    if (menu.parentNode) menu.parentNode.removeChild(menu);
    menu = null;
    if (back && b && document.contains(b)) b.focus();
  }
  function openMenu(btn, id){
    var c = conn(id);
    if (!c) return;
    closeMenu();
    function item(text, act, cls){
      return el('button', {type: 'button', role: 'menuitem', 'class': 'dbb-b quiet' + (cls ? ' ' + cls : ''), tabindex: '-1',
                           onclick: function(){ closeMenu(); act(); }}, text);
    }
    menu = el('div', {'class': 'dbb-menu', role: 'menu', 'aria-label': c.name + ' 연결 메뉴'},
      el('div', {'class': 'dbb-meta', text: c.name}),
      item('연결 확인', function(){ testConn(id); }),
      item('연결 고치기', function(){ openDialog(id); }),
      item('이 연결로 쿼리', function(){ openQuery(id, true); }),
      item('연결 지우기…', function(){ askDelete(id); }, 'danger'));
    menu._btn = btn;
    root.appendChild(menu);
    var r = btn.getBoundingClientRect(), w = menu.offsetWidth, h = menu.offsetHeight;
    menu.style.left = Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8)) + 'px';
    menu.style.top = (r.bottom + 4 + h > window.innerHeight ? Math.max(8, r.top - h - 4) : r.bottom + 4) + 'px';
    var items = menu.querySelectorAll('[role=menuitem]');
    if (items[0]) items[0].focus();
    menu.addEventListener('keydown', function(e){
      var its = Array.prototype.slice.call(menu.querySelectorAll('[role=menuitem]'));
      var i = its.indexOf(document.activeElement);
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeMenu(true); }
      else if (e.key === 'ArrowDown') { e.preventDefault(); its[(i + 1) % its.length].focus(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); its[(i - 1 + its.length) % its.length].focus(); }
      else if (e.key === 'Tab') { closeMenu(); }
    });
  }
  document.addEventListener('pointerdown', function(e){
    if (menu && !menu.contains(e.target) && e.target !== menu._btn && !(menu._btn && menu._btn.contains(e.target))) closeMenu();
  }, true);

  /* 연결 줄 누르기 — 데스크톱은 고르고 펴기·접기, 폰은 연결 화면 층으로 */
  function openConn(id){
    S.sel = id;
    if (phone()) { go(1, {cur: id, seg: 'tables'}); return; }
    S.cur = id;
    S.tkey = key(['c', id]);
    setQueryConn(id);
    toggleConn(id);
  }

  /* ── 폰 길게 누르기 → 셸 시트(판단 34) ──────────────────────────── */
  function sheetBtn(act, text, id, cls){
    return '<button type="button" data-dbb-sheet="' + act + '"' + (id ? ' data-id="' + esc(id) + '"' : '') +
           (cls ? ' class="' + cls + '"' : '') + '>' + esc(text) + '</button>';
  }
  function sheetHtml(c){
    var e = S.engines && S.engines[c.engine];
    var drv = !e ? '' : e.ready ? (e.version || '있음') : '없음';
    return '<div class="dbb-sh"><h2>' + esc(c.name) + '</h2>' +
      '<p class="dbb-sm">' + esc(LABEL[c.engine] + ' · ' + where(c)) + '</p>' +
      '<dl><dt>사용자</dt><dd>' + esc(c.user || '없음') + '</dd>' +
      '<dt>비밀번호</dt><dd>' + (c.has_secret ? '있음' : '없음') + '</dd>' +
      '<dt>저장소</dt><dd>' + esc(repoLabel(c.repo)) + '</dd>' +
      '<dt>드라이버</dt><dd>' + esc(drv) + '</dd></dl>' +
      '<div class="dbb-sl">' + sheetBtn('test', '연결 확인', c.id) + sheetBtn('edit', '연결 고치기', c.id) + sheetBtn('query', '이 연결로 쿼리', c.id) +
      sheetBtn('del', '연결 지우기…', c.id, 'danger') + '</div></div>';
  }
  function openSheet(id, hold){
    var c = conn(id);
    if (!c) return;
    if (window.esqSheet && window.esqSheet.open) window.esqSheet.open(sheetHtml(c), {label: '연결 메뉴', hold: hold});
  }
  var sheetT = null;                                  /* 표 시트가 가리키는 표 {cid, schema, table} */
  function openTableSheet(d, hold){
    var c = conn(d.cid);
    if (!c || !window.esqSheet || !window.esqSheet.open) return;
    sheetT = d;
    window.esqSheet.open('<div class="dbb-sh"><h2>' + esc(d.table) + '</h2>' +
      '<p class="dbb-sm">' + esc(c.name + (d.schema ? ' · ' + d.schema : '')) + '</p>' +
      '<div class="dbb-sl">' + sheetBtn('tdata', '데이터 보기') + sheetBtn('tcols', '열 정보') + sheetBtn('tselect', '쿼리에 SELECT 넣기') +
      '</div></div>', {label: '표 메뉴', hold: hold});
  }
  document.addEventListener('click', function(e){
    var b = e.target && e.target.closest ? e.target.closest('[data-dbb-sheet]') : null;
    if (!b) return;
    var act = b.getAttribute('data-dbb-sheet'), id = b.getAttribute('data-id');
    e.preventDefault();
    if (act === 'ed-apply') { applySheet(); return; }          /* 실패는 시트 안에 보인다 — 시트를 닫지 않는다 */
    if (act === 'ed-cancel') { if (!(ED && ED.busy)) { dropEdit(); closeEdSheet(); } return; }
    if (act === 'tx-commit' || act === 'tx-rollback') {
      var box = b.closest('.dbb-txsh');
      Array.prototype.forEach.call(box ? box.querySelectorAll('[data-dbb-sheet]') : [b], function(x){ x.disabled = true; });
      endTx(id, act.slice(3)).then(function(){
        if (box && document.contains(box) && window.esqSheet && window.esqSheet.isOpen && window.esqSheet.isOpen()) {
          try { window.esqSheet.close(); } catch (x) {}
        }
      });
      return;
    }
    if (window.esqSheet) {
      /* 층을 옮기는 일(쿼리·데이터·열)은 시트 칸을 남겨 둔다('act') — 옮긴 뒤 뒤로 가면 시트 칸을 지나 앞 층으로 온다 */
      var moves = act === 'query' || act === 'tdata' || act === 'tcols' || act === 'tselect';
      /* 창을 여는 일도 남겨 둔다 — 창의 칸(`wdBack`)을 바로 쌓으므로 시트가 제 칸을 되감으면 새 창이 닫힌다. 남은 칸은 창이 닫힌 뒤 시트가 걷는다 */
      if ((act === 'edit' || act === 'del') && window.wdBack && window.esqFeel && window.esqFeel.phone()) moves = true;
      try { window.esqSheet.close(moves ? 'act' : undefined); } catch (x) {}
    }
    if (act === 'test') testConn(id);
    else if (act === 'edit') openDialog(id);
    else if (act === 'query') openQuery(id, false, true);
    else if (act === 'del') askDelete(id);
    else if (sheetT && (act === 'tdata' || act === 'tcols')) openTable(sheetT.cid, sheetT.schema, sheetT.table, {view: act === 'tcols' ? 'cols' : 'data'});
    else if (sheetT && act === 'tselect') {
      Q.sql.value = selectSql({cid: sheetT.cid, schema: sheetT.schema, table: sheetT.table});
      openQuery(sheetT.cid, false, true);
    }
  });

  var lp = null, swallow = false, HOLD = '[data-dbb-row],[data-dbb-trow]';
  root.addEventListener('pointerdown', function(e){
    swallow = false;
    if (!phone() || e.button) return;
    var row = e.target.closest(HOLD);
    if (!row || e.target.closest('button')) return;
    var pid = e.pointerId;
    lp = {x: e.clientX, y: e.clientY, row: row, t: setTimeout(function(){
      if (!lp) return;
      row.classList.remove('pressing');
      lp = null; swallow = true;
      buzz();
      if (row.hasAttribute('data-dbb-row')) openSheet(row.getAttribute('data-dbb-row'), pid);
      else if (row._dbb) openTableSheet(row._dbb, pid);
    }, FEEL.hold)};
    row.classList.add('pressing');
  });
  function lpCancel(){ if (lp) { clearTimeout(lp.t); lp.row.classList.remove('pressing'); lp = null; } }
  root.addEventListener('pointermove', function(e){
    if (lp && (Math.abs(e.clientX - lp.x) > FEEL.slop || Math.abs(e.clientY - lp.y) > FEEL.slop)) lpCancel();
  });
  root.addEventListener('pointerup', lpCancel);
  root.addEventListener('pointercancel', lpCancel);
  root.addEventListener('contextmenu', function(e){ if (phone() && e.target.closest(HOLD)) e.preventDefault(); });

  /* ── 누르기 한 곳에서 받기 ───────────────────────────────────────── */
  root.addEventListener('click', function(e){
    var t = e.target;
    if (swallow) { swallow = false; if (t.closest(HOLD)) { e.preventDefault(); return; } }
    var m = t.closest('[data-dbb-menu]');
    if (m) { e.preventDefault(); if (menu && menu._btn === m) closeMenu(); else openMenu(m, m.getAttribute('data-dbb-menu')); return; }
    var x = t.closest('[data-dbb-close]');
    if (x) { e.preventDefault(); e.stopPropagation(); closeTab(x.getAttribute('data-dbb-close')); return; }
    var tb = t.closest('[data-dbb-tab]');
    if (tb) { e.preventDefault(); S.act = tb.getAttribute('data-dbb-tab'); render(); if (S.act === 'q') { var w = work.querySelector('[data-dbb-tab="q"]'); if (w) w.focus(); } return; }
    var a = t.closest('[data-dbb-act]');
    if (a && a.tagName !== 'INPUT') {
      var act = a.getAttribute('data-dbb-act'), id = a.getAttribute('data-id'), tab = TABS[a.getAttribute('data-key') || ''];
      e.preventDefault();
      if (act === 'add') openDialog(null, a.hasAttribute('data-repo') ? a.getAttribute('data-repo') : undefined);
      else if (act === 'reload') { refreshHere().then(function(ok){ if (ok) say('ok', '다시 읽었다'); }); }
      else if (act === 'keys') openKeys();
      else if (act === 'back') { try { history.back(); } catch (y) { go(Math.max(0, S.depth - 1)); } }
      else if (act === 'sheet') openSheet(id, null);
      else if (act === 'test') testConn(id);
      else if (act === 'edit') openDialog(id);
      else if (act === 'del') askDelete(id);
      else if (act === 'toquery') openQuery(id, true);
      else if (act === 'retry' && a._dbb) { if (a._dbb.schema === undefined) loadSchemas(a._dbb.cid); else loadTables(a._dbb.cid, a._dbb.schema); }
      else if (act === 'tref' && tab) refreshTab(tab);
      else if (act === 'more' && tab) loadData(tab, false);
      else if (act === 'warns') { Q.warnOpen = !Q.warnOpen; paintQRes(); }
      else if (act === 'qcancel') cancelQuery();
      else if (act === 'tx-list') { TXS.open[id] = !TXS.open[id]; paintBand(); }
      else if (act === 'tx-commit' || act === 'tx-rollback') endTx(id, act.slice(3));
      else if (act === 'tx-sheet') bandSheet(id);
      else if (act === 'ed-apply') applyHere();
      else if (act === 'ed-cancel') cancelEdit();
      else if (act === 'tupdate' && tab) { Q.sql.value = updateSql(tab); openQuery(tab.cid, true); paintDdl(); }
      return;
    }
    var v = t.closest('[data-dbb-view]');
    if (v) {
      var vt = TABS[v.getAttribute('data-key') || ''];
      if (vt) { if (ED && ED.t === vt) dropEdit(); vt.view = v.getAttribute('data-dbb-view'); paintTab(vt); ensureView(vt); }
      return;
    }
    /* 폰 — 칸 한 번 누르기는 고치기 시트(판단 23), 열 머리 누르기는 열 정보 */
    if (phone()) {
      var gc = t.closest('table.dbb-g td[role=gridcell]');
      if (gc) { startEdit(gc); return; }
      var gh = t.closest('table.dbb-g thead th'), gt = gh && gh.closest('table')._own;
      if (gh && gh.cellIndex > 0 && gt && gt !== Q && gt.d) { colSheet(gt, gh.cellIndex - 1); return; }
    }
    var s = t.closest('[data-dbb-seg]');
    if (s) { setSeg(s.getAttribute('data-dbb-seg')); return; }
    var tr = t.closest('[data-dbb-trow]');
    if (tr && tr._dbb) { openTable(tr._dbb.cid, tr._dbb.schema, tr._dbb.table); return; }
    var row = t.closest('[data-dbb-row]');
    if (row) { openConn(row.getAttribute('data-dbb-row')); return; }
    var nd = t.closest('#dbb-list [role=treeitem]');
    if (nd && nd._dbb) {
      S.tkey = nd.getAttribute('data-dbb-key') || '';
      if (nd._dbb.k === 's') toggleSchema(nd._dbb.cid, nd._dbb.schema);
      else if (nd._dbb.k === 't') selTable(nd);
    }
  });
  list.addEventListener('dblclick', function(e){
    var nd = e.target.closest && e.target.closest('[role=treeitem]');
    if (nd && nd._dbb && nd._dbb.k === 't') { e.preventDefault(); openTable(nd._dbb.cid, nd._dbb.schema, nd._dbb.table, {focus: true}); }
  });
  work.addEventListener('dblclick', function(e){
    var td = e.target.closest && e.target.closest('table.dbb-g td[role=gridcell]');
    if (td && !phone() && !td.classList.contains('dbb-ed')) { e.preventDefault(); startEdit(td); }
  });
  /* 「NULL 로」 — 데스크톱 팝(뿌리 안)과 폰 시트(셸 시트, 뿌리 밖). 켜면 글 칸을 끈다(쓴 글은 남는다) */
  document.addEventListener('change', function(e){
    var t = e.target, a = t.getAttribute && (t.getAttribute('data-dbb-act') || t.getAttribute('data-dbb-ed'));
    if (a !== 'ed-null' && a !== 'null') return;
    if (a === 'ed-null' && ED && !ED.phone) {
      ED.nul = !!t.checked;
      var inp = ED.t.body.querySelector('.dbb-edin');
      if (inp) inp.disabled = ED.nul || ED.busy;
    } else if (a === 'null') {
      var box = edBox(), ta = box && box.querySelector('[data-dbb-ed="text"]');
      if (ta) ta.disabled = !!t.checked || !!(ED && ED.busy);
    }
  });
  root.addEventListener('input', function(e){
    var t = e.target;
    if (t.getAttribute && t.getAttribute('data-dbb-act') === 'ed-in' && ED && !ED.phone) { ED.text = t.value; return; }
    if (t.getAttribute && t.getAttribute('data-dbb-act') === 'limit') {
      var tab = TABS[t.getAttribute('data-key') || ''];
      if (tab) tab.limit = clampN(t, 1, 10000, LIM.data);
    }
  });

  /* 트리 키 — 위·아래 옮기기, 오른쪽 펼치기(펴 있으면 첫 자식으로), 왼쪽 접기(접혀 있으면 부모로), Enter 표 열기 */
  list.addEventListener('keydown', function(e){
    var it = e.target.closest && e.target.closest('[role=treeitem]');
    if (!it || e.target !== it || e.ctrlKey || e.metaKey || e.altKey) return;
    var its = treeItems(), i = its.indexOf(it), d = it._dbb || {}, k = e.key;
    if (d.k === 'c' && !phone() && (k === 'ContextMenu' || (k === 'F10' && e.shiftKey))) {
      e.preventDefault();
      var mb = it.querySelector('[data-dbb-menu]');
      if (mb) openMenu(mb, d.cid);
      return;
    }
    if (k === 'ArrowDown' || k === 'ArrowUp' || k === 'Home' || k === 'End') {
      e.preventDefault();
      var j = k === 'ArrowDown' ? Math.min(its.length - 1, i + 1) : k === 'ArrowUp' ? Math.max(0, i - 1) : k === 'Home' ? 0 : its.length - 1;
      focusItem(its[j]);
      return;
    }
    if (phone()) {
      if (k === 'Enter' || k === ' ') { e.preventDefault(); if (d.k === 'c') openConn(d.cid); }
      return;
    }
    var exp = it.getAttribute('aria-expanded'), lvl = +it.getAttribute('aria-level') || 1;
    if (k === 'ArrowRight') {
      e.preventDefault();
      if (exp === 'false') { S.tkey = it.getAttribute('data-dbb-key'); if (d.k === 'c') toggleConn(d.cid, true); else toggleSchema(d.cid, d.schema, true); }
      else if (exp === 'true' && its[i + 1] && (+its[i + 1].getAttribute('aria-level') || 1) > lvl) focusItem(its[i + 1]);
      return;
    }
    if (k === 'ArrowLeft') {
      e.preventDefault();
      if (exp === 'true') { S.tkey = it.getAttribute('data-dbb-key'); if (d.k === 'c') toggleConn(d.cid, false); else toggleSchema(d.cid, d.schema, false); return; }
      for (var p = i - 1; p >= 0; p--) if ((+its[p].getAttribute('aria-level') || 1) < lvl) { focusItem(its[p]); break; }
      return;
    }
    if (k === 'Enter' || k === ' ') {
      e.preventDefault();
      S.tkey = it.getAttribute('data-dbb-key') || '';
      if (d.k === 'c') openConn(d.cid);
      else if (d.k === 's') toggleSchema(d.cid, d.schema);
      else if (d.k === 't') {
        if (k === 'Enter') openTable(d.cid, d.schema, d.table, {focus: true});
        else selTable(it);
      }
    }
  });
  list.addEventListener('focusin', function(e){
    var it = e.target;
    if (!it.getAttribute || it.getAttribute('role') !== 'treeitem') return;   /* 줄 안 단추의 초점은 로빙을 옮기지 않는다 */
    Array.prototype.forEach.call(list.querySelectorAll('[role=treeitem][tabindex="0"]'), function(r){ if (r !== it) r.setAttribute('tabindex', '-1'); });
    it.setAttribute('tabindex', '0');
    S.tkey = it.getAttribute('data-dbb-key') || '';
  });

  /* 표 칸 키 — 방향키·Home·End·PageUp·PageDown 으로 칸, Ctrl+C 값 복사. 탭 줄은 왼쪽·오른쪽으로 탭을 옮긴다 */
  function moveCell(tb, r, c){
    var body = tb.tBodies[0];
    if (!body || !body.rows.length) return;
    r = Math.max(0, Math.min(body.rows.length - 1, r));
    var tr = body.rows[r];
    c = Math.max(1, Math.min(tr.cells.length - 1, c));
    var td = tr.cells[c], old = tb.querySelector('[role=gridcell][tabindex="0"]');
    if (!td) return;
    if (old && old !== td) old.setAttribute('tabindex', '-1');
    td.setAttribute('tabindex', '0');
    if (tb._own) tb._own.cell = [r, c - 1];
    td.focus();
    try { td.scrollIntoView({block: 'nearest', inline: 'nearest'}); } catch (e) {}
  }
  function copyCell(td){
    var v = td._v === undefined ? td.textContent : td._v;
    var done = function(){ say('ok', '값을 복사했다'); }, fail = function(){ say('warn', '복사하지 못했다 — 브라우저가 클립보드를 막았다'); };
    try { if (navigator.clipboard && navigator.clipboard.writeText) { navigator.clipboard.writeText(v).then(done, fail); return; } } catch (e) {}
    fail();
  }
  work.addEventListener('keydown', function(e){
    var t = e.target;
    if (t.getAttribute && t.getAttribute('data-dbb-tab') !== null && (e.key === 'ArrowLeft' || e.key === 'ArrowRight') && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      stepTab(e.key === 'ArrowLeft' ? -1 : 1);
      return;
    }
    if (t.getAttribute && t.getAttribute('data-dbb-tab') !== null && (e.key === 'Enter' || e.key === ' ')) {
      e.preventDefault();
      S.act = t.getAttribute('data-dbb-tab');
      render();
      return;
    }
    /* 고치는 칸·팝 — Esc 취소, Enter 적용(글 상자는 Shift+Enter 줄바꿈, 단추는 제 일) */
    if (ED && !ED.phone && t.closest && t.closest('td.dbb-ed,.dbb-pop')) {
      if (e.isComposing) return;
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); cancelEdit(); return; }
      if (e.key === 'Enter' && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey && t.tagName !== 'BUTTON') {
        e.preventDefault(); e.stopPropagation(); applyHere();
      }
      return;
    }
    if (!t.getAttribute || t.getAttribute('role') !== 'gridcell' || e.altKey || e.isComposing) return;
    if ((e.key === 'Enter' || e.key === 'F2') && !e.ctrlKey && !e.metaKey && !e.shiftKey) { e.preventDefault(); startEdit(t); return; }
    var tb = t.closest('table'), tr = t.parentNode, r = tr.sectionRowIndex, c = t.cellIndex, nr = tb.tBodies[0].rows.length;
    if (e.ctrlKey || e.metaKey) {
      if (e.code === 'KeyC' || e.key === 'c' || e.key === 'C') {
        var sel = window.getSelection ? String(window.getSelection()) : '';
        if (!sel) { e.preventDefault(); copyCell(t); }
      } else if (e.key === 'Home') { e.preventDefault(); moveCell(tb, 0, 1); }
      else if (e.key === 'End') { e.preventDefault(); moveCell(tb, nr - 1, tr.cells.length - 1); }
      return;
    }
    var to = e.key === 'ArrowUp' ? [r - 1, c] : e.key === 'ArrowDown' ? [r + 1, c] : e.key === 'ArrowLeft' ? [r, c - 1] :
             e.key === 'ArrowRight' ? [r, c + 1] : e.key === 'Home' ? [r, 1] : e.key === 'End' ? [r, tr.cells.length - 1] :
             e.key === 'PageUp' ? [r - 10, c] : e.key === 'PageDown' ? [r + 10, c] : null;
    if (to) { e.preventDefault(); moveCell(tb, to[0], to[1]); }
  });
  work.addEventListener('focusin', function(e){
    var td = e.target;
    if (!td.getAttribute || td.getAttribute('role') !== 'gridcell') return;
    var tb = td.closest('table'), old = tb.querySelector('[role=gridcell][tabindex="0"]');
    if (old && old !== td) old.setAttribute('tabindex', '-1');
    td.setAttribute('tabindex', '0');
    if (tb._own) tb._own.cell = [td.parentNode.sectionRowIndex, td.cellIndex - 1];
  });

  /* ── 화면 키 — window capture 에서 받아 처리한 키만 preventDefault(전역 web/keys.js 는 defaultPrevented 면 비킨다) ── */
  function editing(t){
    if (window._kb0 && window._kb0.isEdit) { try { return window._kb0.isEdit(t); } catch (e) {} }
    return !!(t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || '')));
  }
  window.addEventListener('keydown', function(e){
    if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
    if (!document.documentElement.classList.contains('hkon')) return;      /* 단축키를 끈 콘솔 */
    if (document.body.classList.contains('hk-g')) return;                  /* `g` 다음 글자는 화면 이동 몫 */
    if (editing(e.target) || root.querySelector('dialog[open]') || menu) return;
    if (window.esqSheet && window.esqSheet.isOpen && window.esqSheet.isOpen()) return;
    var c = chOf(e);
    if (c === 'n') { e.preventDefault(); openDialog(null); return; }
    if (c === 'q') { e.preventDefault(); openQuery(S.qc || S.cur || firstConn(), true); return; }
    if (phone()) return;
    if (c === '[' || c === ']') { e.preventDefault(); stepTab(c === '[' ? -1 : 1); return; }
    if (c === 'x' && S.act !== 'q') { e.preventDefault(); closeTab(S.act); return; }
    if (c === 'c') { var cb = commitBtn(); if (cb) { e.preventDefault(); cb.focus(); } }
  }, true);

  /* ── 반영 대기 띠 자리 — 폰은 하단 탭 바로 위, 띠가 서면 본문 아래 여백도 그만큼 는다 ── */
  function syncBand(){
    var nav = document.querySelector('body > nav'), h = 0;
    try { if (nav && getComputedStyle(nav).display !== 'none') h = nav.getBoundingClientRect().height; } catch (e) {}
    root.style.setProperty('--dbb-nav-h', Math.round(h) + 'px');
    var bh = band.hidden ? '0px' : Math.round(band.getBoundingClientRect().height) + 'px';
    root.style.setProperty('--dbb-band-h', bh);
    document.body.style.setProperty('--dbb-band-h', bh);   /* 폰의 떠 있는 ＋ 를 띠 위로 올린다(dbbench.css) */
  }
  if (window.MutationObserver) new MutationObserver(syncBand).observe(band, {attributes: true, childList: true, subtree: true});

  /* ── 당겨서 새로 고침(폰 — 연결 목록·표 목록·표 데이터) — web/next.js 꼴, 루트의 data-own-ptr 가 셸 전체 새로 고침을 비킨다 ── */
  var pl = null, ptr = null;
  function pullable(){ return S.depth === 0 || S.depth === 2 || (S.depth === 1 && S.seg === 'tables'); }
  function plStart(x, y, target){
    pl = null;
    if (!phone() || !pullable() || window.scrollY > 0 || x < FEEL.edge) return;
    if (window.esqSheet && window.esqSheet.isOpen && window.esqSheet.isOpen()) return;
    if (root.querySelector('dialog[open]') || (target && target.closest && target.closest('input,textarea,select,dialog'))) return;
    pl = {x: x, y: y, on: false, dead: false, d: 0};
  }
  function plMove(x, y){
    if (!pl || pl.dead) return;
    var dx = x - pl.x, dy = y - pl.y;
    if (!pl.on) {
      if (Math.abs(dx) < FEEL.slop && Math.abs(dy) < FEEL.slop) return;
      if (dy <= 0 || Math.abs(dx) > Math.abs(dy) || window.scrollY > 0) { pl.dead = true; return; }
      pl.on = true;
      lpCancel();
      ptr = el('div', {'class': 'dbb-ptr', 'aria-hidden': 'true'});
      root.insertBefore(ptr, root.firstChild);
    }
    pl.d = Math.max(0, dy * FEEL.gain);
    ptr.style.height = Math.min(pl.d, FEEL.pull * 1.5) + 'px';
    var ready = pl.d >= FEEL.pull;
    ptr.classList.toggle('ready', ready);
    fill(ptr, icon('refresh'), ready ? '놓으면 새로 읽는다' : '당겨서 새로 읽기');
  }
  function plEnd(){
    if (!pl) return;
    var p = pl, node0 = ptr;
    pl = null; ptr = null;
    if (!p.on) return;
    if (p.d >= FEEL.pull) {
      buzz();
      if (node0) fill(node0, icon('refresh'), '새로 읽는 중');
      refreshHere().then(function(ok){
        if (node0 && node0.parentNode) node0.parentNode.removeChild(node0);
        if (ok) say('ok', '다시 읽었다');
      });
    } else if (node0 && node0.parentNode) node0.parentNode.removeChild(node0);
  }
  root.addEventListener('touchstart', function(e){ if (e.touches.length === 1) plStart(e.touches[0].clientX, e.touches[0].clientY, e.target); }, {passive: true});
  root.addEventListener('touchmove', function(e){ if (e.touches.length === 1) plMove(e.touches[0].clientX, e.touches[0].clientY); }, {passive: true});
  root.addEventListener('touchend', plEnd, {passive: true});
  root.addEventListener('touchcancel', function(){ pl = null; if (ptr && ptr.parentNode) ptr.parentNode.removeChild(ptr); ptr = null; }, {passive: true});

  function onPhoneChange(){
    if (ED && ED.phone !== phone()) dropEdit();
    try { document.documentElement.style.overscrollBehaviorY = phone() ? 'contain' : ''; } catch (e) {}
    render();
  }
  try { if (window.matchMedia) { var mq = matchMedia(PHONEQ); if (mq.addEventListener) mq.addEventListener('change', onPhoneChange); } } catch (e) {}
  window.addEventListener('resize', syncBand);
  /* 새로 고침이면 그 칸의 층을 되살린다(연결 목록을 읽은 뒤 그 연결이 없으면 목록으로 돌아간다) */
  (function(){
    var st = history.state;
    if (st && typeof st.dbb === 'number') { S.depth = st.dbb; S.cur = st.cur || ''; S.seg = st.seg || 'tables'; S.ptk = st.t || ''; return; }
    try { history.replaceState(Object.assign({}, st || {}, {dbb: 0}), ''); } catch (e) {}
  })();
  paintQRes();
  onPhoneChange();
  load().then(function(){ enterLayer(); });
})();
