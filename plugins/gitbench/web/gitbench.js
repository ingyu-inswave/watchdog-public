/* Git 작업대 화면(이슈 #20182 판 1·2) — 데스크톱 세 칸과 폰 쌓기 넷을 한 코드로 그린다. 시안 원본(`specs/2026-12-09-gitbench-20182-mockups/work/app.js`)을
   옮기되 지어낸 자료 대신 API(`/gitbench/api/…`)를 부른다. 판 2 는 막대 쓰기 단추(Pull·Push·머지)와 그 미리보기 상자,
   여러 개 고르기와 선택 업데이트를 더했다 — 쓰기는 늘 미리보기 → 확인 → 실행이고, 실행 POST 는 미리보기 응답 값(expect*)을 그대로 보내
   서버가 잠금 안에서 다시 잰다. 선택 업데이트는 미리보기 응답이 없어 확인 상자에 보인 이름 목록(지금 그려진 로컬 행만, 규칙 9)을 그대로 보낸다.
   판 3 은 즐겨찾기·폴더로 묶기·보기 메뉴와 작업 폴더의 브랜치 지우기·되살리기(행 메뉴·`Delete`·「지운 브랜치」 묶음·10초 알림)를 더했다 —
   등록 저장소에서는 지우기 입구를 그리지 않는다.
   · 서버에서 온 글은 모두 `textContent` 로만 넣는다 — 요소는 `h()` 가 짓고, 문자열 자식은 글 마디가 된다.
   · 기기 판정은 `docs/ux-profile.md` 5절 질의 하나다(PHONE_Q). 시안의 폭 문턱은 넣지 않았다.
   · 아이콘 이름은 늘 따옴표 리터럴 그대로 icon 에 넘긴다 — 폰트 subset 스캐너(`icon_scan.RE_CALL`)가 이 꼴만 본다. 이름을 변수·표로 넘기면
     재생성에서 빠져 화면에 글자로 찍힌다.
   · 늦게 온 옛 응답은 요청 번호(seq)와 저장소 키로 버린다. 저장소를 바꾸면 고름을 비운다.
   · 화면 키(판단 26 중 1·2·3·t·f·l·p·m·u·c·.)는 창 capture 단계에서 먼저 받아 막는다 — 셸 키 층(web/keys.js)은 `defaultPrevented` 면 비킨다.
     g 대기(body.hk-g)·표지(body.hinting)·검색 창(html.sw-open)·셸 대화 상자가 떠 있으면 받지 않고, 단축키를 끈 사람(html.hkon 없음)에게는
     글자 하나 키를 쓰지 않는다(WCAG 2.1.4). 글 칸 안에서도 받지 않는다. */
(function () {
  'use strict';
  const root = document.getElementById('gb-root');
  if (!root) return;
  const WDB = window.WD_BASE || '';
  const API = WDB + '/gitbench/api/';
  const PAGE = WDB + '/gitbench';
  const tokMeta = document.querySelector('meta[name="gb-token"]');
  const TOKEN = tokMeta ? tokMeta.getAttribute('content') || '' : '';
  const FIRST = root.dataset.firstRepo || '';            // 서버가 `?repo=` 를 실어 준 첫 저장소
  const SEEN = root.dataset.scopeRepo || '';             // 보는 저장소가 등록 저장소면 `r:<키>`(이슈 #20182 판 4) — `?repo=` 다음, 마지막으로 연 것 앞
  const RELAY = root.dataset.relay || '';                // 사외 길로 열었으면 서버가 실어 준 안내 한 줄(판단 18, U3)
  const PHONE_Q = window.matchMedia ? window.matchMedia('(max-width:1179px) and (pointer:coarse)') : null;
  const STACK_Q = window.matchMedia ? window.matchMedia('(max-width:767px)') : null;   // gitbench.css 의 세 칸 쌓기와 같은 폭(이슈 #20503)
  const isPhone = () => !!(PHONE_Q && PHONE_Q.matches);
  const still = () => !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  const PAGE_N = 200;                       // 커밋 표는 200개씩, 바닥 가까이에서 더 부른다
  const FEEL = { slop: 8, edge: 20, commit: 0.5, fling: 120, flingMin: 60, trans: 300, hold: 650 };   // 시안 4절 손맛 값

  // ── 작은 도구 ──────────────────────────────────────────
  function add(el, kids) {
    for (const c of kids) {
      if (c == null || c === false || c === '') continue;
      if (Array.isArray(c)) add(el, c);
      else el.append(c.nodeType ? c : String(c));        // 문자열은 글 마디로 — 마크업으로 읽히지 않는다
    }
  }
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    if (props) {
      for (const k of Object.keys(props)) {
        const v = props[k];
        if (v == null || v === false) continue;
        if (k === 'class') el.className = pfx(v);
        else el.setAttribute(k, v === true ? '' : String(v));
      }
    }
    add(el, kids);
    return el;
  }
  // 칸 이름은 모두 `gb-` 를 달아 낸다 — 셸 CSS 가 `.pane`·`.pill`·`.meta`·`.btn` 같은 이름을 이미 칠한다(폰 `.gb` 는 하단 탭 칸이다). 아이콘 글꼴 `msr` 와 공통 채움 `msr--fill` 만 그대로
  function pfx(v) { return String(v).split(/\s+/).filter(Boolean).map(t => (t === 'msr' || t === 'msr--fill' ? t : 'gb-' + t)).join(' '); }
  function icon(n, cls) { return h('span', { class: 'msr' + (cls ? ' ' + cls : ''), 'aria-hidden': 'true' }, n); }
  const s8 = sha => String(sha || '').slice(0, 8);
  const n99 = n => (n > 99 ? '99+' : String(n));
  const q = sel => root.querySelector(sel);
  const qa = sel => Array.from(root.querySelectorAll(sel));
  const cssEsc = s => (window.CSS && CSS.escape ? CSS.escape(s) : String(s).replace(/["\\]/g, '\\$&'));
  function shortOf(full) { return full ? String(full).replace(/^refs\/(heads|remotes|tags)\//, '') : 'HEAD'; }
  function kindOf(full) {
    if (!full) return 'head';
    if (full.startsWith('refs/heads/')) return 'local';
    if (full.startsWith('refs/remotes/')) return 'remote';
    if (full.startsWith('refs/tags/')) return 'tag';
    return 'other';
  }
  function noun(full) { return { local: '브랜치', remote: '원격 브랜치', tag: '태그' }[kindOf(full)] || ''; }
  function fmtDate(iso) { const s = String(iso || ''); return s.length >= 16 ? s.slice(5, 16).replace('T', ' ') : s; }
  function agoText(refs) {
    const ts = refs ? refs.fetched_at : null;
    if (ts == null) return refs && refs.fetch_empty ? '마지막 가져오기가 받은 것 없음' : '가져온 적 없음';
    const sec = Math.max(0, Date.now() / 1000 - ts);
    if (sec < 60) return '방금 가져옴';
    if (sec < 3600) return '가져온 지 ' + Math.floor(sec / 60) + '분';
    if (sec < 86400) return '가져온 지 ' + Math.floor(sec / 3600) + '시간';
    return '가져온 지 ' + Math.floor(sec / 86400) + '일';
  }
  // 거르기 칸의 제어 문자(탭 등)는 보내기 전에 빈칸으로 — 서버는 제어 문자가 든 거르기를 400 으로 돌린다
  function noCtl(s) { return Array.from(String(s || ''), ch => { const c = ch.charCodeAt(0); return c < 32 || c === 127 ? ' ' : ch; }).join(''); }
  function remember(k) { try { localStorage.setItem('gb.repo', k); } catch (e) { /* 저장소가 막힌 창 */ } }
  function remembered() { try { return localStorage.getItem('gb.repo') || ''; } catch (e) { return ''; } }
  // 보기 설정(폴더로 묶기·즐겨찾기만 보기) — 저장소와 상관없는 이 기기의 설정. 읽기·쓰기가 막힌 창이어도 화면은 기본값으로 선다
  function loadView() {
    try {
      const v = JSON.parse(localStorage.getItem('gb.view') || '');
      return { group: v.group !== false, favOnly: v.favOnly === true };
    } catch (e) { return { group: true, favOnly: false }; }
  }
  function saveView() { try { localStorage.setItem('gb.view', '{"group":' + !!S.view.group + ',"favOnly":' + !!S.view.favOnly + '}'); } catch (e) { /* 저장이 막힌 창 */ } }

  // ── 상태 ──────────────────────────────────────────────
  const S = {
    repos: null, reposErr: null, awaits: '', key: null,
    refs: null, refsErr: null,
    primary: 'HEAD', logRef: null, cmp: false, msgQ: '', auQ: '',
    log: [], logDone: false, logBusy: false, logErr: null, logMoreErr: null,
    commit: null, det: null, detErr: null, detBusy: false,
    file: null, diffMode: false, diff: null, diffErr: null,
    filter: '', collapsed: new Set(['g:tags', 'g:deleted']),
    status: null, fetching: false,
    dlg: null, dlgBack: null,
    picked: new Set(), anchor: null, selMode: false,      // 여러 개 고르기(판단 9·10) — 고른 행(전체 ref), Shift 범위의 기준 행, 폰 고르기 모드
    selPending: null, repoPending: null, menu: null,      // 기록을 걷은 뒤(popstate) 할 일, 데스크톱 메뉴 {kind: 'view'|'row', id, x, y}
    stack: ['br'], scrolls: [],
    focusKey: null,
    favs: new Set(), view: loadView(),                    // 즐겨찾기(전체 ref, 저장소마다 서버에서 읽음), 보기 설정(이 기기)
    deleted: [], toast: null,                             // 지운 브랜치 기록 [{name, sha, at, unsure}](작업 폴더만), 10초 알림
    unsure: null, looking: false, lost: null,             // 됐는지 모르는 쓰기(작업자 PC 의 저장소만), 묻는 중, 물어도 모른 채 끝난 것
  };
  const seq = { repos: 0, refs: 0, log: 0, det: 0, diff: 0, fetch: 0, dlg: 0, favs: 0, deleted: 0, unsure: 0 };
  const timers = {};
  function later(name, ms, fn) { clearTimeout(timers[name]); timers[name] = setTimeout(fn, ms); }
  // 알림 자리 — 다시 그릴 때마다 갈아엎는 뿌리 밖에 두어, 마우스·포커스가 올라 있는 동안 시간을 멈춘 상태가 다시 그리기로 끊기지 않게 한다
  const toastHost = h('div', { class: 'toastbox', role: 'status' });
  root.after(toastHost);
  const repoRow = () => (S.repos || []).find(r => r.key === S.key) || null;
  // 작업자 PC 의 저장소(키가 `…@<PC>`, 이슈 #20676) — 닿지 않는 동안 서버가 `readonly` 에 까닭을 싣는다. 그동안 쓰기의 입구를 그리지 않고 키는 까닭만 말한다
  // 됐는지 모르는 쓰기가 남은 동안도 같다 — 서버가 새 쓰기를 모두 거절한다
  const readonly = () => { const r = repoRow(); return (r && r.readonly) || (S.unsure ? unsureText(S.unsure) + (S.unsure.running ? '' : ' — 「다시 보기」로 그것부터 가린다') : ''); };
  function barred() { const why = readonly(); if (why) note(why); return !!why; }
  const openable = () => (S.repos || []).filter(r => !r.unknown);
  const curName = () => (S.refs ? S.refs.current : null);
  const curFull = () => (curName() ? 'refs/heads/' + curName() : null);
  const localInfo = name => (S.refs ? S.refs.local.find(l => l.name === name) : null);
  function canCompare() { return !!(S.logRef && curFull() && S.logRef !== curFull()); }

  // ── 서버 ─────────────────────────────────────────────
  function gbErr(msg, status, body) { const e = new Error(msg); e.status = status; e.body = body; return e; }
  async function readJSON(res) {
    let body = null;
    try { body = await res.json(); } catch (e) { body = null; }
    if (!res.ok) throw gbErr(body && typeof body.error === 'string' ? body.error : '응답 ' + res.status, res.status, body);
    return body;
  }
  async function call(url, opts) {
    let res;
    try { res = await fetch(url, Object.assign({ credentials: 'same-origin', headers: { Accept: 'application/json' } }, opts || {})); }
    catch (e) { throw gbErr('서버에 닿지 못했다', 0, null); }
    return readJSON(res);
  }
  const keyUrl = () => API + encodeURIComponent(S.key);
  // 쓰기 POST — 폼 본문 + 폼 token. 배열 값은 같은 이름을 되풀이한다(선택 업데이트의 branches)
  function postForm(url, fields) {
    const body = new URLSearchParams();
    body.set('token', TOKEN);
    for (const k of Object.keys(fields || {})) {
      const v = fields[k];
      if (Array.isArray(v)) { for (const x of v) body.append(k, x); }
      else if (v != null) body.append(k, v);
    }
    return call(url, {
      method: 'POST',
      headers: { Accept: 'application/json', 'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8' },
      body: body,
    });
  }

  async function loadRepos(keep) {
    const my = ++seq.repos;
    try {
      const rows = await call(API + 'repos');
      if (my !== seq.repos) return;
      S.repos = Array.isArray(rows) ? rows : [];
      S.reposErr = null;
      if (S.repos.some(r => r.wait)) later('repos', 1500, () => loadRepos(true));     // 다른 PC 의 목록은 서버가 뒤에서 잰다 — 다 쟀을 때 다시 읽는다
      const has = k => k && openable().some(r => r.key === k);
      if (keep && has(S.key)) { render(); return; }
      const want = [FIRST, SEEN, remembered()], pc = String(want.find(Boolean) || '').split('@')[1];
      // 열려던 저장소의 PC 를 아직 재는 중이면 기다린다 — 딴 저장소를 열고 주소까지 바꾸면 거기에 쓰게 된다(이슈 #20676)
      S.awaits = !S.key && !has(want.find(Boolean)) && S.repos.some(r => r.wait && r.pc === pc) ? pc : '';
      if (S.awaits) { render(); return; }
      const k = want.find(has) || (openable()[0] ? openable()[0].key : null);
      switchRepo(k);
    } catch (e) {
      if (my !== seq.repos) return;
      S.reposErr = e.message;
      render();
    }
  }
  function setUrl(k) {
    // `repo=` 만 간다 — 다른 질의(사외 길 탭 범위 `wdscope=`, 이슈 #20179 판 6)는 남긴다. 지우면 다시 실을 때 탭 범위가 Referer 에만 남는다
    try {
      const q = new URLSearchParams(location.search);
      if (k) q.set('repo', k); else q.delete('repo');
      const qs = q.toString();
      history.replaceState(Object.assign({}, history.state, { gb: S.stack.length }), '', PAGE + (qs ? '?' + qs : ''));
    } catch (e) { /* 주소를 못 바꿔도 화면은 선다 */ }
  }
  function switchRepo(k) {
    S.key = k; S.refs = null; S.refsErr = null;
    S.primary = 'HEAD'; S.logRef = null; S.cmp = false; S.msgQ = ''; S.auQ = ''; S.filter = '';
    S.status = null; S.fetching = false; S.dlg = null; S.dlgBack = null;
    S.picked = new Set(); S.anchor = null; S.selMode = false; S.menu = null;   // 옛 저장소의 고름은 새 저장소에서 뜻이 없다(규칙 9)
    S.favs = new Set();                                                    // 즐겨찾기도 저장소마다다 — 새로 읽는다
    S.deleted = []; S.toast = null; renderToast();                         // 지운 기록·되살리기 알림도 저장소마다다
    S.unsure = null; S.lost = null; S.looking = false;
    clearLog(); clearCommit();
    for (const n of Object.keys(seq)) if (n !== 'repos') seq[n]++;         // 옛 저장소의 늦은 응답은 버린다
    if (k) { remember(k); setUrl(k); loadRefs(); loadFavs(); loadDeleted(); loadUnsure(); loadLog(); }
    render();
  }
  function reloadAll() {
    S.status = null;
    loadRepos(true); loadRefs(); loadFavs(); loadDeleted(); loadUnsure(); loadLog();
    render();
  }
  // 즐겨찾기 — 이 PC 의 로컬 파일이 정본이라 화면 값은 서버 응답으로만 바꾼다(낙관적 갱신 없음)
  async function loadFavs() {
    if (!S.key) return;
    const my = ++seq.favs, key = S.key;
    try {
      const r = await call(keyUrl() + '/favorites');
      if (my !== seq.favs || key !== S.key) return;
      S.favs = new Set(Array.isArray(r && r.favorites) ? r.favorites : []);
    } catch (e) {
      if (my !== seq.favs || key !== S.key) return;
      S.status = { kind: 'bad', text: '즐겨찾기를 읽지 못했다: ' + e.message };
    }
    render();
  }
  async function toggleFav(id) {
    if (!S.key || !id || !String(id).startsWith('refs/')) return;
    const key = S.key, on = !S.favs.has(id);
    seq.favs++;                                                      // 먼저 간 읽기의 늦은 응답이 이 결과를 덮지 않게
    try {
      const res = await postForm(keyUrl() + '/favorite', { ref: id, on: on ? '1' : '0' });
      if (key !== S.key) return;
      S.favs = new Set(Array.isArray(res && res.favorites) ? res.favorites : []);
    } catch (e) {
      if (key !== S.key) return;
      S.status = { kind: 'bad', text: '즐겨찾기 안 바꿈: ' + e.message };
    }
    render();
  }
  async function loadRefs() {
    if (!S.key) return;
    const my = ++seq.refs, key = S.key;
    try {
      const r = await call(keyUrl() + '/refs');
      if (my !== seq.refs || key !== S.key) return;
      S.refs = r; S.refsErr = null;
      const all = [].concat(r.local, r.remote, r.tags).map(x => x.ref);
      for (const id of Array.from(S.picked)) if (!all.includes(id)) S.picked.delete(id);   // 사라진 ref 를 「가려진 것」으로 알리지 않게
      if (S.primary !== 'HEAD' && !all.includes(S.primary)) {               // 고른 것이 사라졌으면 HEAD 로
        S.primary = 'HEAD';
        if (S.logRef) { S.logRef = null; S.cmp = false; loadLog(); }
      }
    } catch (e) {
      if (my !== seq.refs || key !== S.key) return;
      S.refsErr = e.message;
      const row = repoRow();
      if (row && row.pc && !row.lost && e.body && e.body.far === 'away') row.lost = row.readonly = e.message;      // 목록보다 먼저 끊긴 것을 알았다
    }
    render();
  }
  function clearLog() { S.log = []; S.logDone = false; S.logErr = null; S.logMoreErr = null; S.logBusy = false; }
  function clearCommit() {
    S.commit = null; S.det = null; S.detErr = null; S.detBusy = false;
    S.file = null; S.diffMode = false; S.diff = null; S.diffErr = null;
  }
  function logParams(skip) {
    const p = new URLSearchParams();
    p.set('n', String(PAGE_N));
    if (skip) p.set('skip', String(skip));
    if (S.logRef) p.set('ref', S.logRef);                                  // 늘 트리에서 받은 전체 ref — 안 고르면 서버가 HEAD
    if (S.cmp && canCompare()) p.set('not', curFull());
    const mq = noCtl(S.msgQ).trim(), aq = noCtl(S.auQ).trim();
    if (mq) p.set('q', mq);
    if (aq) p.set('author', aq);
    return p;
  }
  async function loadLog(more) {
    if (!S.key) return;
    if (more && (S.logBusy || S.logDone || S.logErr || S.logMoreErr)) return;
    const my = more ? seq.log : ++seq.log, key = S.key;
    if (!more) clearLog();
    S.logBusy = true;
    if (more) render();
    try {
      const rows = await call(keyUrl() + '/log?' + logParams(more ? S.log.length : 0));
      if (my !== seq.log || key !== S.key) return;
      const list = Array.isArray(rows) ? rows : [];
      S.log = more ? S.log.concat(list) : list;
      S.logDone = list.length < PAGE_N;
      S.logErr = null;
      S.logBusy = false;
      if (!more && !isPhone() && !(S.commit && S.log.some(c => c.sha === S.commit)))
        pickCommit(S.log[0] ? S.log[0].sha : null);                         // 데스크톱은 첫 커밋 상세를 바로 세운다
    } catch (e) {
      if (my !== seq.log || key !== S.key) return;
      if (more) S.logMoreErr = e.message; else S.logErr = e.message;   // 다음 장 실패는 보이던 행을 두고 바닥 줄에만
      S.logBusy = false;
    }
    render();
  }
  function pickCommit(sha, wait) {
    if (S.commit === sha && (S.det || S.detBusy)) return;
    S.commit = sha; S.det = null; S.detErr = null;
    S.file = null; S.diffMode = false; S.diff = null; S.diffErr = null;
    seq.det++; seq.diff++;                                             // 옛 커밋의 늦은 차이 응답도 버린다
    if (!sha) { S.detBusy = false; return; }
    S.detBusy = true;
    if (wait) later('det', 120, loadDetail); else loadDetail();
  }
  async function loadDetail() {
    const my = ++seq.det, key = S.key, sha = S.commit;
    if (!sha) return;
    S.detBusy = true;
    try {
      const d = await call(keyUrl() + '/commit/' + encodeURIComponent(sha));
      if (my !== seq.det || key !== S.key) return;
      S.det = d; S.detErr = null;
    } catch (e) {
      if (my !== seq.det || key !== S.key) return;
      S.detErr = e.message;
    }
    S.detBusy = false;
    render();
  }
  async function loadDiff() {
    const my = ++seq.diff, key = S.key, sha = S.commit, path = S.file;
    S.diff = null; S.diffErr = null;
    if (!sha || !path) return;
    try {
      const d = await call(keyUrl() + '/diff/' + encodeURIComponent(sha) + '?path=' + encodeURIComponent(path));
      if (my !== seq.diff || key !== S.key) return;
      S.diff = d;
    } catch (e) {
      if (my !== seq.diff || key !== S.key) return;
      S.diffErr = e.message;
    }
    render();
  }
  // 가져오기(판단 6) — 미리보기 없이 바로. 끝나면 막대 상태 글과 refs 다시, 실패면 상자에 까닭과 출력
  async function doFetch() {
    if (!S.key || S.fetching || barred()) return;
    const my = ++seq.fetch, key = S.key;
    S.fetching = true;
    S.status = { kind: 'busy', text: '가져오는 중' };
    render();
    try {
      const res = await postForm(keyUrl() + '/fetch', {});
      if (my !== seq.fetch || key !== S.key) return;
      // git 이 거절하면 서버는 200 + {ok:false, output} 으로 답한다 — 일부 원격만 받았을 수 있어 refs 는 두 길 다 다시 읽는다
      if (res && res.ok === false) {
        S.status = { kind: 'bad', text: '가져오기 실패' };
        loadRefs();
        openDlg({ t: 'fetchfail', rejected: true, msg: 'git 이 가져오기를 거절했다', code: 0, output: typeof res.output === 'string' ? res.output : '' }, 'fetch');
        return;
      }
      S.status = { kind: 'ok', text: '가져오기 끝 · 방금', at: Date.now() };
      loadRefs();
      if (kindOf(S.logRef) === 'remote' || S.cmp) loadLog();
    } catch (e) {
      if (my !== seq.fetch || key !== S.key) return;
      // 4xx 와 안 나간 것(far)만 「안 함」이다. 0·5xx 는 사외 길 30초 머리 시한에 끊겼을 수 있어 가져오기가 끝났는지 모른다 — 어느 쪽이든 refs 를 다시 읽는다
      const known = refused(e.status, e.body);
      S.status = { kind: 'bad', text: (known ? '가져오기 안 함: ' : '가져오기 결과를 모른다: ') + e.message };
      loadRefs();
      if (kindOf(S.logRef) === 'remote' || S.cmp) loadLog();         // 결과를 모르면 원격 브랜치 커밋 표도 옛 것일 수 있다
      if (caught(e.status, e.message, e.body)) return;
      const out = e.body && typeof e.body.output === 'string' ? e.body.output : '';
      openDlg({ t: 'fetchfail', unknown: !known, msg: e.message, code: e.status, output: out, body: e.body }, 'fetch');
    } finally {
      if (my === seq.fetch && key === S.key) { S.fetching = false; render(); }
    }
  }

  // ── 쓰기 — 미리보기 → 확인 → 실행(판단 15·17) ─────────
  // S.dlg = {t: 'push'|'merge'|'pull', phase: 'loading'|'preview'|'running', arg, pv, err, fetchNote} 이고, 실행이 끝나면
  // {t: 'result', op, arg, phase: 'done', pv, res, err} 로 바뀐다. 늦게 온 응답은 seq.dlg·저장소 키·상자 동일성으로 버린다.
  const OP_NAME = { push: 'push', merge: '머지', pull: 'Pull' };
  function isWrite(d) { return !!(d && Object.prototype.hasOwnProperty.call(OP_NAME, d.t)); }
  // 막대 Push 가 보낼 브랜치(판단 7) — 트리에서 로컬을 골랐으면 그것, 아니면 현재 브랜치(detached 면 없음)
  function pushTarget() { return kindOf(S.primary) === 'local' ? S.primary : curFull(); }
  // 막대 머지가 가져올 것(판단 30) — 트리에서 고른 ref 가 현재 브랜치가 아닐 때만
  function mergeFrom() { return S.primary !== 'HEAD' && S.primary !== curFull() && String(S.primary).startsWith('refs/') ? S.primary : null; }
  function canRun(d) { return !!(d && d.pv && (d.t === 'push' ? d.pv.canPush : d.t === 'upd' ? d.pv.canUpdate : d.pv.canMerge)); }
  // Pull 이 먼저 가져올 원격 — 현재 브랜치 upstream(짧은 이름) 앞의 원격 이름. 원격 이름에 / 가 들 수 있어 가장 긴 것부터 맞춘다
  function upstreamRemote() {
    const l = localInfo(curName()), up = l && l.upstream;
    if (!up) return null;
    const rs = ((S.refs && S.refs.remotes) || []).slice().sort((a, b) => b.length - a.length);
    return rs.find(r => up.startsWith(r + '/')) || null;
  }
  function openWrite(op, arg) {
    if (!S.key || !OP_NAME[op] || (op !== 'pull' && !arg) || barred()) return;
    if (S.dlg && S.dlg.phase === 'running') return;                  // 실행 중에는 새 상자를 열지 않는다
    const d = { t: op, phase: 'loading', arg: arg || null, pv: null, err: null, fetchNote: null, fetchFrom: null };
    openDlg(d, S.dlg ? (S.dlgBack || 'refresh') : null);              // 상자에서 다시 열면 처음 연 자리를 그대로 돌려준다
    loadPreview(d);
  }
  async function loadPreview(d) {
    const my = ++seq.dlg, key = S.key;
    const live = () => my === seq.dlg && key === S.key && S.dlg === d;
    try {
      let pv;
      if (d.t === 'push') pv = await call(keyUrl() + '/push-preview?branch=' + encodeURIComponent(d.arg));
      else if (d.t === 'merge') pv = await call(keyUrl() + '/merge-preview?from=' + encodeURIComponent(d.arg));
      else if (d.t === 'del') pv = await call(keyUrl() + '/delete-preview?branch=' + encodeURIComponent(d.arg));
      else if (d.t === 'restore') pv = await call(keyUrl() + '/restore-preview?name=' + encodeURIComponent(d.name) + '&sha=' + encodeURIComponent(d.sha));
      else {
        // upstream 의 원격만 먼저 가져온다(못 찾으면 원격 모두) — pull-preview 는 스스로 가져오지 않는다. 가져오기가 실패해도
        // 미리보기는 지금 가진 원격 정보로 세운다
        const rem = upstreamRemote(), fields = {};
        if (rem) fields.remote = rem;
        d.fetchFrom = rem || '원격 모두';
        render();
        try {
          const f = await postForm(keyUrl() + '/fetch', fields);
          if (f && f.ok === false) d.fetchNote = { msg: 'git 이 가져오기를 거절했다', output: typeof f.output === 'string' ? f.output : '' };
        } catch (e) {
          if (key !== S.key || caught(e.status, e.message, e.body, !live())) return;
          d.fetchNote = { msg: e.message + (e.status ? ' (' + e.status + ')' : ''), output: e.body && typeof e.body.output === 'string' ? e.body.output : '' };
        }
        d.fetchFrom = null;                                             // 불러오는 줄은 이제 「미리보기 불러오는 중」
        if (key === S.key) loadRefs();                                // 가져온 만큼 트리의 앞섬·뒤짐도 새로
        if (!live()) return;
        pv = await call(keyUrl() + '/pull-preview');
      }
      if (!live()) return;
      d.pv = pv; d.err = null;
    } catch (e) {
      if (!live()) return;
      d.pv = null; d.err = { msg: e.message, code: e.status };
    }
    d.phase = 'preview';
    render();
  }
  async function runWrite() {
    if (S.dlg && S.dlg.t === 'upd') { runUpdate(); return; }        // 실행 단추·Ctrl+Enter 는 한 길
    if (S.dlg && S.dlg.t === 'del') { runDel(); return; }
    if (S.dlg && S.dlg.t === 'restore') { runRestore(); return; }
    const d = S.dlg;
    if (!isWrite(d) || d.phase !== 'preview' || !canRun(d)) return;
    const pv = d.pv;
    // 실행 끝점 이름은 동작 이름 그대로(push·merge·pull) — 주소는 keyUrl() 뒤에 잇는다(따옴표 안 경로 글자를 두지 않는다, tests/test_base_path.py)
    let fields;
    if (d.t === 'push') fields = { branch: pv.branch, expectSha: pv.sha };
    else if (d.t === 'merge') fields = { from: pv.from, expectInto: pv.into, expectHead: pv.head, expectFrom: pv.fromSha };
    else fields = { expectInto: pv.into, expectHead: pv.head, expectFrom: pv.fromSha };
    const my = ++seq.dlg, key = S.key;
    d.phase = 'running';
    render();
    let res = null, err = null;
    try { res = await postForm(keyUrl() + '/' + d.t, fields); }
    catch (e) { err = { msg: e.message, code: e.status, body: e.body || {} }; }
    if (key !== S.key) return;
    afterWrite();
    if (err && caught(err.code, err.msg, err.body) || my !== seq.dlg) return;
    S.dlg = { t: 'result', op: d.t, arg: d.arg, phase: 'done', pv: pv, res: res, err: err };
    S.focusKey = 'dlgt';
    render();
  }
  // 쓰기가 끝나면(성공·git 거절·409 모두) 브랜치·커밋·저장소 줄(바뀐 파일 수)을 다시 읽는다
  function afterWrite() { loadRefs(); loadLog(); loadRepos(true); }

  // ── 여러 개 고르기 · 선택 업데이트(판단 9·10·22, 규칙 9) ─────────
  // 고름(S.picked)은 행 id(전체 ref)의 모음이다 — HEAD·묶음 행은 들지 않는다. 데스크톱은 그냥 누름이 하나만 고르고(기준 행도 그것),
  // Ctrl·⌘ 는 넣고 빼기, Shift 는 기준 행(S.anchor)부터 그려진 행 순서의 범위. 폰은 고르기 모드에서만 고른다.
  function pickable(id) { return String(id || '').startsWith('refs/'); }
  function pickOnly(id) { S.picked = new Set(pickable(id) ? [id] : []); S.anchor = id; }
  function togglePick(id) {
    if (!pickable(id)) return;
    if (S.picked.has(id)) S.picked.delete(id); else S.picked.add(id);
    S.anchor = id;
  }
  function rangePick(id) {
    const ids = visibleRows().filter(r => r.type === 'leaf' || r.type === 'head').map(r => r.id);
    const a = ids.indexOf(S.anchor), b = ids.indexOf(id);
    if (a < 0 || b < 0) { pickOnly(id); return; }                    // 기준 행이 가려졌으면 그 행 하나만 고른다
    S.picked = new Set(ids.slice(Math.min(a, b), Math.max(a, b) + 1).filter(pickable));
  }
  const pickedLocals = () => Array.from(S.picked).filter(id => kindOf(id) === 'local');
  // 보낼 것 = 고른 것 ∩ 지금 그려진 로컬 행(그린 순서). 접힘·거르기에 가려진 것은 dropped — 보이지 않는 것을 몰래 바꾸지 않는다
  function sendable() {
    const shown = visibleRows().filter(r => r.type === 'leaf' && kindOf(r.id) === 'local').map(r => r.id);
    const send = shown.filter(id => S.picked.has(id));
    const dropped = pickedLocals().filter(id => !shown.includes(id));
    return { send, dropped };
  }
  // 들어올 것 있는 로컬 모두(판단 11) — 다른 작업 폴더에서 체크아웃된 것은 git 이 거부하니 뺀다. 접힌 것은 확인 상자가 빠진 것으로 알린다
  function pickIncoming() {
    S.picked = new Set(((S.refs && S.refs.local) || []).filter(l => l.behind > 0 && !l.worktree).map(l => l.ref));
    S.anchor = null;
  }
  // 폰 고르기 모드(판단 10) — 켤 때 주소 기록 하나(sel)를 얹어 기기 뒤로가 쪽을 떠나지 않고 모드를 끝내게 한다
  function enterSel(id) {
    S.selMode = true;
    S.picked = new Set(pickable(id) ? [id] : []); S.anchor = id || null;
    S.focusKey = 'selcancel';
    try { history.pushState(Object.assign({}, history.state, { gb: 1, sel: 1 }), ''); } catch (e) { /* 기록 없이도 닫기 단추로 끝난다 */ }
    render();
  }
  // 모드를 끝내는 다른 길(닫기·실행·저장소 바꾸기)은 얹은 기록을 걷는다 — 남기면 다음 뒤로 한 번이 아무 일도 안 한다
  function dropSelEntry() {
    if (history.state && history.state.sel) { history.back(); return true; }
    return false;
  }
  function endSel(keep) {
    S.selMode = false;
    if (!keep) { S.picked = new Set(); S.anchor = null; }
    return dropSelEntry();
  }
  // 확인 상자 — 보낼 것이 있으면 update-preview(읽기만)로 세션 수와 등록 저장소 줄을 받아 다른 미리보기처럼 머리에 보인다(규칙 12·판단 17).
  // 보낼 것이 0이면 부르지 않고 안내만
  function openUpdate() {
    if (!S.key || (S.dlg && S.dlg.phase === 'running') || barred()) return;
    const { send, dropped } = sendable();
    const d = { t: 'upd', phase: send.length ? 'loading' : 'guide', send, dropped, pv: null, err: null };
    openDlg(d, S.dlg ? (S.dlgBack || 'upd') : null);
    if (send.length) loadUpdatePreview(d);
  }
  async function loadUpdatePreview(d) {
    const my = ++seq.dlg, key = S.key;
    const live = () => my === seq.dlg && key === S.key && S.dlg === d;
    try {
      const pv = await call(keyUrl() + '/update-preview');
      if (!live()) return;
      d.pv = pv; d.err = null;
    } catch (e) {
      if (!live()) return;
      d.pv = null; d.err = { msg: e.message, code: e.status };
    }
    d.phase = 'preview';
    render();
  }
  async function runUpdate() {
    const d = S.dlg;
    if (!d || d.t !== 'upd' || d.phase !== 'preview' || !canRun(d) || !d.send.length) return;
    const my = ++seq.dlg, key = S.key;
    const send = d.send.slice();
    d.phase = 'running';
    if (S.selMode) endSel(true);                                      // 폰 고르기 모드는 실행으로 끝난다 — 결과 상자가 그 자리를 맡는다
    render();
    let res = null, err = null;
    try { res = await postForm(keyUrl() + '/update-selected', { branches: send }); }
    catch (e) { err = { msg: e.message, code: e.status, body: e.body || {} }; }
    if (key !== S.key) return;
    afterWrite();
    if (err && caught(err.code, err.msg, err.body) || my !== seq.dlg) return;
    S.dlg = { t: 'updres', phase: 'done', send, res, err };
    S.focusKey = 'dlgt';
    render();
  }

  // ── 지우기·되살리기(판 3, 판단 24) — 작업 폴더의 로컬 브랜치만 ──────
  // 지운 기록(S.deleted)은 서버 파일(gbstore)이 정본이라 화면 값은 서버 응답으로만 바꾼다. 지우기는 `git branch -d` 하나뿐(강제 없음)이고
  // 지운 뒤 10초 알림의 「되살리기」가 같은 이름·sha 로 되만든다. 등록 저장소에서는 입구도 묶음도 그리지 않는다(서버도 403)
  const isDel = id => String(id || '').startsWith('del:');
  // 등록 저장소와 git 공통 폴더를 나누는 작업 폴더(sharesWith — 그 저장소의 linked worktree)는 등록 저장소로 친다(서버도 403)
  function ownWork() { const r = repoRow(); return !!r && r.kind === 'w' && !r.sharesWith; }
  function isWork() { return ownWork() && !readonly(); }
  // 지운 기록의 행 id — 같은 이름이 sha 를 달리해 여럿이면 앞(최근)만 `del:<이름>`, 나머지는 `del:<이름>@<sha8>`
  function delId(d, i) { return 'del:' + d.name + (S.deleted.findIndex(x => x.name === d.name) === i ? '' : '@' + s8(d.sha)); }
  function delRec(id) { return S.deleted.find((d, i) => delId(d, i) === id) || null; }
  async function loadDeleted() {
    if (!S.key) return;
    const my = ++seq.deleted, key = S.key;
    try {
      const r = await call(keyUrl() + '/deleted');
      if (my !== seq.deleted || key !== S.key) return;
      S.deleted = Array.isArray(r && r.deleted) ? r.deleted : [];
    } catch (e) {
      if (my !== seq.deleted || key !== S.key) return;
      S.status = { kind: 'bad', text: '지운 브랜치를 읽지 못했다: ' + e.message };
    }
    render();
  }
  // 지울 수 없는 까닭 한 줄 — refs 값으로 먼저 가른다(상자의 미리보기가 같은 판정을 서버에서 다시 한다). 지울 수 있어 보이면 null
  function delBlock(id) {
    const l = kindOf(id) === 'local' ? localInfo(shortOf(id)) : null;
    if (!l) return '로컬 브랜치만 지운다';
    if (l.name === curName()) return '현재 브랜치는 지울 수 없다';
    if (l.worktree) return '다른 작업 폴더에서 체크아웃 중';
    if (l.worktreeBusy) return '이 작업 폴더에서 ' + l.worktreeBusy + ' 중';
    if (!l.merged) return '머지 안 된 커밋이 있다 — git branch -d 가 거부한다';
    return null;
  }
  const NO_DEL = '지울 브랜치를 트리에서 고른다(작업 폴더의 로컬 브랜치만)';
  function openDel(id) {
    if (!S.key || !isWork() || kindOf(id) !== 'local' || (S.dlg && S.dlg.phase === 'running')) return;
    const d = { t: 'del', phase: 'loading', arg: id, pv: null, err: null };
    openDlg(d, S.dlg ? (S.dlgBack || 'refresh') : null);
    loadPreview(d);
  }
  function openRestore(name, sha, back) {
    if (!S.key || !isWork() || (S.dlg && S.dlg.phase === 'running')) return;
    const rec = S.deleted.find(x => x.name === name && x.sha === sha);
    const d = { t: 'restore', phase: 'loading', name, sha, at: rec ? rec.at : null, pv: null, err: null };
    openDlg(d, back || (S.dlg ? (S.dlgBack || 'refresh') : null));
    loadPreview(d);
  }
  function openRestoreRow(id) {
    const r = delRec(id);
    if (r && r.unsure && S.unsure) openDlg({ t: 'unsure', phase: 'done' }, 't:' + id);
    else if (r && !barred()) openRestore(r.name, r.sha, 't:' + id);
  }
  async function runDel() {
    const d = S.dlg;
    if (!d || d.t !== 'del' || d.phase !== 'preview' || !d.pv || !d.pv.canDelete) return;
    const pv = d.pv, my = ++seq.dlg, key = S.key;
    d.phase = 'running';
    render();
    let res = null, err = null;
    try { res = await postForm(keyUrl() + '/delete-branch', { branch: pv.branch, expectSha: pv.sha }); }
    catch (e) { err = { msg: e.message, code: e.status, body: e.body || {} }; }
    if (key !== S.key) return;
    dropLog(res, pv.branch);
    afterWrite(); loadDeleted();
    if (err && caught(err.code, err.msg, err.body) || my !== seq.dlg) return;
    tidyDone('del', pv.name, pv.branch, pv.sha, res, err);
  }
  // 지운 브랜치의 커밋을 읽으려다 400 이 나지 않게 — 뒤따르는 afterWrite 가 HEAD 로 읽는다
  function dropLog(res, ref) { if (res && res.ok && S.logRef === ref) { S.logRef = null; S.cmp = false; } }
  // 지우기·되살리기의 끝 — 됐으면 상자를 닫고 10초 알림(지웠으면 되살리기), 409·git 거절·결과 모름은 상자에 남긴다
  function tidyDone(op, name, arg, sha, res, err) {
    if (res && res.ok) {
      S.dlg = null; S.dlgBack = null; S.focusKey = 't:HEAD';
      if (op === 'del') toast(res.name + ' 지움', 'undo', '되살리기', { name: res.name, sha: res.sha });
      else toast(res.name + ' 되살림 — ' + s8(res.sha));
      render(); return;
    }
    S.dlg = { t: 'tidyres', op, name, arg, sha, res, err };
    S.focusKey = 'dlgt';
    render();
  }
  async function postRestore(name, sha) {
    try { return { res: await postForm(keyUrl() + '/restore-branch', { name, sha }), err: null }; }
    catch (e) { return { res: null, err: { msg: e.message, code: e.status, body: e.body || {} } }; }
  }
  async function runRestore() {
    const d = S.dlg;
    if (!d || d.t !== 'restore' || d.phase !== 'preview' || !d.pv || !d.pv.canRestore) return;
    const my = ++seq.dlg, key = S.key;
    d.phase = 'running';
    render();
    const { res, err } = await postRestore(d.name, d.sha);
    if (key !== S.key) return;
    afterWrite(); loadDeleted();
    if (err && caught(err.code, err.msg, err.body) || my !== seq.dlg) return;
    tidyDone('restore', d.name, d.sha, d.sha, res, err);
  }
  // 알림의 「되살리기」 — 방금 지운 것이라 미리보기 없이 같은 이름·sha 로 바로 되만든다(판단 24). 막히면(같은 이름 생김 등) 상자로 까닭을 보인다
  async function undoDelete(p) {
    if (!p || !S.key) return;
    const key = S.key;
    S.toast = null; renderToast();
    const { res, err } = await postRestore(p.name, p.sha);
    if (key !== S.key) return;
    afterWrite(); loadDeleted();
    if (res && res.ok) { S.focusKey = 't:HEAD'; toast(res.name + ' 되살림 — ' + s8(res.sha)); render(); return; }
    if (err && caught(err.code, err.msg, err.body)) return;
    openDlg({ t: 'tidyres', op: 'restore', name: p.name, arg: p.sha, sha: p.sha, res, err }, 't:HEAD');
  }

  // ── 됐는지 모르는 쓰기(작업자 PC 의 저장소, 이슈 #20676) ──────────
  // 답을 잃은 쓰기를 관제소가 하나 기억하고(`GET …/unsure`), 사람이 「다시 보기」를 누를 때만 그 PC 에 물어 가린다(`POST …/look`). 다시 하는 단추는
  // 어디에도 없다 — 남은 동안 쓰기의 입구도 그리지 않는다(`readonly`)
  const farPc = () => { const r = repoRow(); return (r && r.pc) || ''; };
  function unsureText(u) { return u.say + '(' + fmtDate(u.at) + ')' + (u.running ? ' — ' + farPc() + ' 에서 하는 중이다. 끝나면 쓰기가 다시 열린다' : ' — 됐는지 모른다'); }
  // 무엇에 한 쓰기인가 — 시킨 칸 그대로
  function unsureWhat(u) {
    const f = u.form || {}, one = n => (f[n] || [])[0] || '';
    if (f.branches) return nameList(f.branches);
    if (one('from')) return shortOf(one('from')) + ' → ' + one('expectInto');
    return one('name') || (one('branch') ? shortOf(one('branch')) : '') || one('expectInto') || one('remote') || '원격 모두';
  }
  // 쓰기가 진 까닭이 「됐는지 모른다」면 그 상자를 세운다 → 세웠나. 답 없이 끊긴 것(콘솔까지의 길)은 관제소의 기억을 읽어 가른다
  function caught(code, msg, body, quiet) {
    const u = body && body.far === 'unsure' ? body.unsure : null;
    if (!u) { if (!refused(code, body)) loadUnsure(true); return false; }
    S.unsure = u; S.lost = null;
    if (quiet) { render(); return true; }
    swapDlg({ t: 'unsure', phase: 'done', again: code === 409, msg: code === 409 ? '' : msg }, 'look');
    return true;
  }
  function swapDlg(d, backFk) { S.menu = null; S.dlg = d; S.dlgBack = backFk; S.focusKey = 'dlgt'; render(); }
  async function loadUnsure(swap) {
    if (!S.key || !farPc() || S.fetching && !swap) return;             // 이 창이 기다리는 가져오기는 제 줄이 있다
    const my = ++seq.unsure, key = S.key, was = S.unsure;
    let got = null;
    try { got = (await call(keyUrl() + '/unsure')).unsure || null; }
    catch (e) {
      if (my !== seq.unsure || key !== S.key) return;
      S.status = { kind: 'bad', text: '됐는지 모르는 쓰기가 남았는지 읽지 못했다: ' + e.message };
      if (was && was.running) later('unsure', 3000, () => loadUnsure(swap));      // 다른 탭의 쓰기가 끝났나는 계속 묻는다
      render(); return;
    }
    if (my !== seq.unsure || key !== S.key || S.looking) return;
    S.unsure = got;
    if (got && got.running) later('unsure', 3000, () => loadUnsure(swap));
    if (got) {
      S.lost = null;
      if (swap && S.dlg && ['result', 'updres', 'tidyres', 'fetchfail'].includes(S.dlg.t)) { swapDlg({ t: 'unsure', phase: 'done' }, 'look'); return; }
    } else if (was) {
      if (S.dlg && S.dlg.t === 'unsure') S.dlg = null;
      afterWrite(); loadDeleted();
      note(was.say + ' — 끝났다. 브랜치를 다시 읽었다');
      return;
    }
    render();
  }
  async function lookUnsure() {
    const u = S.unsure, key = S.key;
    if (!u || S.looking) return;
    S.looking = true;
    render();
    let r = null, bad = null;
    try { r = await postForm(keyUrl() + '/look', { id: u.id }); } catch (e) { bad = e; }
    if (key !== S.key) return;
    S.looking = false;
    if (bad || r.state === 'running') { swapDlg({ t: 'unsure', phase: 'done', bad: bad && bad.message, still: !bad }, 'look'); return; }
    S.unsure = null;
    const f = u.form || {}, one = n => (f[n] || [])[0] || '';
    if (r.state === 'answered') dropLog(r.status === 200 && u.act === 'delete-branch' ? r.body : null, one('branch'));
    afterWrite(); loadDeleted();
    if (r.state === 'answered') { showAnswer(u, r.status, r.body || {}, one); return; }
    if (r.state === 'undone') { swapDlg({ t: 'undone', phase: 'done', u, why: r.why }, 'refresh'); return; }
    if (r.state === 'lost') { S.lost = Object.assign({}, u, { why: r.why, hint: r.hint }); swapDlg({ t: 'lost', phase: 'done' }, 'refresh'); return; }
    S.dlg = null; S.focusKey = 'refresh';
    note(u.say + ' — 다른 창에서 이미 가려졌다. 브랜치를 다시 읽었다');
  }
  // 늦게 들은 답 — 제때 왔으면 섰을 그 자리에 세운다
  function showAnswer(u, status, body, one) {
    const res = status === 200 ? body : null, err = res ? null : { msg: body.error || '응답 ' + status, code: status, body };
    if (u.act === 'delete-branch') { tidyDone('del', shortOf(one('branch')), one('branch'), one('expectSha'), res, err); return; }
    if (u.act === 'restore-branch') { tidyDone('restore', one('name'), one('sha'), one('sha'), res, err); return; }
    if (u.act === 'update-selected') { swapDlg({ t: 'updres', phase: 'done', send: (u.form || {}).branches || [], res, err }, 'refresh'); return; }
    if (u.act !== 'fetch') {
      swapDlg({ t: 'result', op: u.act, arg: one(u.act === 'push' ? 'branch' : 'from') || null, phase: 'done', pv: one('expectInto') ? { into: one('expectInto') } : null,
        res, err }, 'refresh');
    } else if (res && res.ok !== false) {
      S.dlg = null; S.focusKey = 'refresh'; S.status = { kind: 'ok', text: '가져오기 — 됐다', at: Date.now() };
      render();
    } else swapDlg({ t: 'fetchfail', rejected: !!res, msg: res ? 'git 이 가져오기를 거절했다' : err.msg, code: res ? 0 : status, output: String(body.output || '') }, 'refresh');
  }
  // 10초 알림(role=status, 뿌리 밖 자리) — 마우스나 포커스가 올라 있으면 시간을 멈추고 내려가면 남은 시간(최소 3초)으로 다시 잰다(WCAG 2.2.1)
  function toast(text, act, label, payload) {
    const t = { text, act: act || null, label: label || null, payload: payload || null, left: 10000, since: 0, hover: false, focus: false, paused: false };
    S.toast = t;
    armToast(t);
    renderToast();
  }
  function armToast(t) {
    clearTimeout(timers.toast);
    t.since = Date.now();
    timers.toast = setTimeout(() => { if (S.toast === t) { S.toast = null; renderToast(); } }, t.left);
  }
  function holdToast(kind, on) {
    const t = S.toast;
    if (!t) return;
    t[kind] = on;
    const hold = t.hover || t.focus;
    if (hold && !t.paused) { t.paused = true; t.left = Math.max(3000, t.left - (Date.now() - t.since)); clearTimeout(timers.toast); }
    else if (!hold && t.paused) { t.paused = false; armToast(t); }
  }
  function renderToast() {
    toastHost.textContent = '';
    const t = S.toast;
    if (!t) { clearTimeout(timers.toast); return; }
    add(toastHost, [h('div', { class: 'toast' }, h('span', { class: 'ttext' }, t.text),
      t.act ? h('button', { 'data-toast': t.act }, t.label) : null)]);
  }
  toastHost.addEventListener('click', ev => {
    const b = ev.target.closest && ev.target.closest('[data-toast]'), t = S.toast;
    if (b && t && b.getAttribute('data-toast') === 'undo') undoDelete(t.payload);
  });
  toastHost.addEventListener('pointerenter', () => holdToast('hover', true));
  toastHost.addEventListener('pointerleave', () => holdToast('hover', false));
  toastHost.addEventListener('focusin', () => holdToast('focus', true));
  toastHost.addEventListener('focusout', () => holdToast('focus', false));

  // ── ref 트리 ─────────────────────────────────────────
  function countLeaves(nodes) { return nodes.reduce((a, n) => a + (n.type === 'leaf' ? 1 : countLeaves(n.children || [])), 0); }
  // 즐겨찾기 잎은 묶음 맨 위에 폴더 밖으로 평평하게(판단 20). 「폴더로 묶기」를 끄면 나머지도 `/` 로 나누지 않는다
  function folder(gid, label, leaves) {
    const favs = leaves.filter(l => S.favs.has(l.full)), rest = leaves.filter(l => !S.favs.has(l.full));
    const top = { kids: new Map(), leaves: [] };
    for (const l of rest) {
      const parts = S.view.group ? l.disp.split('/') : [l.disp];
      let node = top, path = '';
      for (let i = 0; i < parts.length - 1; i++) {
        path += parts[i] + '/';
        if (!node.kids.has(parts[i])) node.kids.set(parts[i], { name: parts[i], path, kids: new Map(), leaves: [] });
        node = node.kids.get(parts[i]);
      }
      node.leaves.push(l);
    }
    const emit = node => {
      const out = [];
      for (const k of Array.from(node.kids.keys()).sort()) {
        const d = node.kids.get(k), kids = emit(d);
        out.push({ type: 'dir', id: gid + '/dir:' + d.path, label: d.name, children: kids, count: countLeaves(kids) });
      }
      for (const l of node.leaves) out.push({ type: 'leaf', id: l.full, leaf: l });
      return out;
    };
    const children = favs.map(l => ({ type: 'leaf', id: l.full, leaf: l, fav: true })).concat(emit(top));
    return { type: 'group', id: gid, label, children, count: leaves.length };
  }
  // 지운 브랜치 — 작업 폴더에서 기록이 있을 때만, 기본 접힘(S.collapsed 초기값). 쓰기가 막힌 동안에도 읽힌다
  function deletedGroup() {
    if (!ownWork() || !S.deleted.length) return [];
    const kids = S.deleted.map((d, i) => ({ type: 'leaf', id: delId(d, i), leaf: { full: delId(d, i), disp: d.name, kind: 'deleted', info: d } }));
    return [{ type: 'group', id: 'g:deleted', label: '지운 브랜치', children: kids, count: kids.length }];
  }
  function treeGroups() {
    const R = S.refs;
    if (!R) return deletedGroup();
    const out = [folder('g:local', '로컬', R.local.map(l => ({ full: l.ref, disp: l.name, kind: 'local', info: l })))];
    const byRem = new Map();
    for (const r of R.remote) {
      const disp = r.name.startsWith(r.remote + '/') ? r.name.slice(r.remote.length + 1) : r.name;
      if (!byRem.has(r.remote)) byRem.set(r.remote, []);
      byRem.get(r.remote).push({ full: r.ref, disp, kind: 'remote', info: r });
    }
    if (byRem.size) {
      const kids = Array.from(byRem.keys()).sort().map(rem => { const g = folder('g:remote/' + rem, rem, byRem.get(rem)); g.sub = true; return g; });
      out.push({ type: 'group', id: 'g:remote', label: '원격', children: kids, count: R.remote.length, nocount: true });
    }
    if (R.tags.length) {
      const tags = R.tags.map(t => ({ type: 'leaf', id: t.ref, leaf: { full: t.ref, disp: t.name, kind: 'tag', info: t }, fav: S.favs.has(t.ref) }));
      out.push({ type: 'group', id: 'g:tags', label: '태그', count: R.tags.length,
        children: tags.filter(n => n.fav).concat(tags.filter(n => !n.fav)) });
    }
    return out.concat(deletedGroup());
  }
  function visibleRows() {
    const out = [{ type: 'head', id: 'HEAD', depth: 0 }];
    const f = S.filter.trim().toLowerCase(), fo = S.view.favOnly, narrowed = !!f || fo;   // 즐겨찾기만 보기는 거르기와 곱이다
    const match = n => (!f || n.leaf.disp.toLowerCase().includes(f)) && (!fo || !!n.fav || n.leaf.kind === 'deleted');   // 지운 브랜치는 즐겨찾기만 보기에도 남긴다(시안)
    const any = nodes => nodes.some(n => (n.type === 'leaf' ? match(n) : any(n.children || [])));
    const walk = (nodes, depth) => {
      for (const n of nodes) {
        if (n.type === 'leaf') { if (match(n)) out.push(Object.assign({ depth }, n)); continue; }
        if (narrowed && !any(n.children)) continue;
        if (n.type === 'group' && !n.sub && n.count === 0 && n.id !== 'g:local') continue;
        out.push(Object.assign({ depth }, n));
        if (narrowed || !S.collapsed.has(n.id)) walk(n.children, depth + 1);
      }
    };
    walk(treeGroups(), 0);
    return out;
  }
  // 앞섬·뒤짐(판단 19) — 아이콘 + 수, 둘 다면 호박색
  function abBadges(l, phone) {
    if (!l) return [];
    const div = l.behind > 0 && l.ahead > 0, out = [];
    if (l.behind > 0) out.push(h('span', { class: 'ab in' + (div ? ' div' : ''), title: phone ? null : '들어올 커밋 ' + l.behind + '개 (' + (l.upstream || '') + ')' },
      icon('download'), h('b', null, n99(l.behind)), h('span', { class: 'sr' }, '개 들어올 커밋')));
    if (l.ahead > 0) out.push(h('span', { class: 'ab' + (div ? ' div' : ''), title: phone ? null : '나갈 커밋 ' + l.ahead + '개' },
      icon('upload'), h('b', null, n99(l.ahead)), h('span', { class: 'sr' }, '개 나갈 커밋')));
    return out;
  }
  function leafTags(l) {
    const out = [];
    if (!l.upstream && l.name !== curName()) out.push(h('span', { class: 'tag' }, 'upstream 없음'));
    if (l.worktreeBusy === 'rebase')
      out.push(h('span', { class: 'tag warn', title: l.worktree ? '다른 작업 폴더에서 rebase 중: ' + l.worktree : '이 폴더에서 rebase 중' }, 'rebase 중'));
    else if (l.worktree) out.push(h('span', { class: 'tag', title: '다른 작업 폴더에서 체크아웃 중: ' + l.worktree }, '다른 폴더'));
    return out;
  }
  // 폰 고르기 모드의 체크 칸 — 로컬만 고를 수 있고, 원격·태그·HEAD 는 빈 칸 자리만 둬 이름 줄이 맞는다
  function checkEl(r) {
    if (r.type === 'leaf' && kindOf(r.id) === 'local')
      return S.picked.has(r.id) ? h('span', { class: 'ck on' }, icon('check', 's16')) : h('span', { class: 'ck' });
    return h('span', { class: 'ck none' });
  }
  function rowEl(r, phone, tabTarget) {
    // 바탕(sel)은 고른 행, 왼쪽 띠(pri)는 커밋 칸이 보이는 기준 행. 아무것도 안 고른 동안은 기준 행이 바탕도 갖는다(HEAD 등).
    // 폰은 고르기 모드에서만 고름을, 그 밖에는 기준 행을 칠한다
    const isPri = S.primary === r.id, isPk = S.picked.has(r.id);
    const isSel = phone ? (S.selMode ? isPk : isPri) : isPk || (isPri && S.picked.size === 0);
    const cls = ['tr'];
    if (isSel) cls.push('sel');
    if (isPri && !phone) cls.push('pri');
    const sel = phone && S.selMode && r.type !== 'group' && r.type !== 'dir';
    const base = { 'data-row': r.id, 'data-fk': 't:' + r.id, tabindex: tabTarget === r.id ? '0' : '-1', role: 'treeitem',
      'aria-level': String(r.depth + 1), style: '--d:' + r.depth };
    if (r.type === 'head') {
      if (sel) cls.push('dim');
      return h('li', Object.assign(base, { class: cls.join(' '), 'aria-selected': String(isSel) }), sel ? checkEl(r) : null,
        h('span', { class: 'nm' }, 'HEAD ', h('span', { class: 'muted' }, '(' + (curName() || 'detached') + ')')));
    }
    if (r.type === 'group' || r.type === 'dir') {
      const open = !!S.filter.trim() || S.view.favOnly || !S.collapsed.has(r.id);
      cls.push(r.type === 'group' ? 'grp' : 'dir');
      return h('li', Object.assign(base, { class: cls.join(' '), 'aria-expanded': String(open), 'data-act': 'toggle', 'data-id': r.id }),
        open ? icon('expand_more', 'chev') : icon('chevron_right', 'chev'),
        h('span', { class: 'nm' }, r.label, ' ', h('span', { class: 'n num' }, r.nocount ? '' : String(r.count))),
        // 폰 고르기 모드 둘째 입구(판단 10) — 로컬 묶음 머리. 누름은 단추가 받고 묶음 접기로 번지지 않는다
        phone && r.id === 'g:local' && !S.selMode && !readonly() ? h('button', { class: 'grpact', 'data-act': 'selmode', 'data-fk': 'grpsel' }, '업데이트할 것 고르기') : null);
    }
    const l = r.leaf, name = r.fav || !S.view.group ? l.disp : l.disp.split('/').pop();   // 폴더 밖에 선 잎은 전체 이름을 보인다
    let inner, badges = [];
    if (l.kind === 'local') {
      const isCur = l.info.name === curName();
      inner = h('span', { class: 'nm' }, isCur ? [h('b', null, name), h('span', { class: 'curtag' }, '현재')] : name);
      badges = abBadges(l.info, phone).concat(leafTags(l.info));
    } else if (l.kind === 'remote') {
      inner = h('span', { class: 'nm' }, name); cls.push('dim');
    } else if (l.kind === 'deleted') {                                // 지운 브랜치 — 이름 · sha 8자 · 지운 때. 누르면 되살리기 미리보기
      inner = h('span', { class: 'nm' }, l.disp, ' ', h('span', { class: 'mono muted' }, s8(l.info.sha)));
      badges = [l.info.unsure ? h('span', { class: 'tag warn' }, '됐는지 모른다') : null, h('span', { class: 'date' }, fmtDate(l.info.at))]; cls.push('dim');
    } else {
      inner = h('span', { class: 'nm' }, l.disp); cls.push('dim');
      badges = [h('span', { class: 'date' }, String(l.info.date || '').slice(0, 10))];
    }
    if (sel && l.kind !== 'local' && !cls.includes('dim')) cls.push('dim');
    const tip = l.kind === 'local' ? l.disp + ' · upstream ' + (l.info.upstream || '없음') : l.kind === 'deleted' ? '지운 브랜치 ' + l.disp + (l.info.unsure ? ' — ' + (S.unsure ? S.unsure.say + '가 ' : '') + '됐는지 모른다' : readonly() ? '' : ' — 눌러 되살리기') : l.disp;
    return h('li', Object.assign(base, { class: cls.join(' '), 'aria-selected': String(isSel), title: phone ? null : tip }),
      sel ? checkEl(r) : null, r.fav ? icon('star', 'msr--fill star') : null, inner, h('span', { class: 'badges' }, badges));
  }
  function treeBody(phone) {
    if (!S.refs && !S.refsErr) return h('div', { class: 'busy' }, icon('hourglass_top'), '브랜치 불러오는 중');
    const rows = visibleRows();
    if (S.refsErr) {                                                   // 지운 기록은 관제소가 들고 있어 그 PC 가 끊겨도 읽힌다
      const at = rows.findIndex(r => r.id === 'g:deleted'), kept = at < 0 ? [] : rows.slice(at);
      return [h('div', { class: 'empty' }, h('div', { class: 'lead' }, '브랜치를 읽지 못했다'), whyEl(S.refsErr),
        h('button', { class: 'btn', 'data-act': 'rerefs', 'data-fk': 'rerefs', 'data-keep-label': 'next' }, icon('refresh'), '다시 읽기')),
      kept.length ? h('ul', { class: 'tree', role: 'tree', 'aria-label': '지운 브랜치' }, kept.map(r => rowEl(r, phone, kept[0].id))) : null];
    }
    const ids = rows.map(r => r.id);
    const tabTarget = ids.includes(S.primary) ? S.primary : ids[0];
    return h('ul', { class: 'tree', role: 'tree', 'aria-label': 'ref 트리', 'aria-multiselectable': String(!phone || S.selMode) },
      rows.map(r => rowEl(r, phone, tabTarget)));
  }

  // ── 커밋 표 ─────────────────────────────────────────
  function logTitle() { return S.logRef ? shortOf(S.logRef) + ' ' + noun(S.logRef) + '의 커밋' : 'HEAD 의 커밋'; }
  function pillEl(d) {
    const remotes = (S.refs && S.refs.remotes) || [];
    if (d === 'HEAD') return h('span', { class: 'refp head' }, 'HEAD');
    if (d.startsWith('HEAD -> ')) return h('span', { class: 'refp head' }, d.slice(8));
    if (d.startsWith('tag: ')) return h('span', { class: 'refp tagp' }, d.slice(5));
    if (remotes.some(r => d.startsWith(r + '/'))) return h('span', { class: 'refp' }, d);
    return h('span', { class: 'refp local' }, d);
  }
  function pills(refs, max) {
    const all = refs || [], show = max ? all.slice(0, max) : all, out = show.map(pillEl);
    if (max && all.length > max) out.push(h('span', { class: 'refp', title: all.slice(max).join(', ') }, '+' + (all.length - max)));
    return out;
  }
  function segEl(phone) {
    if (!canCompare()) return null;
    return h('div', { class: 'seg', role: 'group', 'aria-label': '비교 (c)' },
      h('button', { 'data-act': 'cmp', 'data-v': '0', 'aria-pressed': String(!S.cmp), 'data-fk': 'cmp0' }, phone ? '모든 커밋' : '모두'),
      h('button', { 'data-act': 'cmp', 'data-v': '1', 'aria-pressed': String(S.cmp), 'data-fk': 'cmp1' }, curName() + ' 에 없는 것'));
  }
  function logEmpty(phone) {
    if (S.logErr) return h('div', { class: 'empty' }, h('div', { class: 'lead' }, '커밋을 읽지 못했다'), whyEl(S.logErr),
      h('button', { class: 'btn', 'data-act': 'relog', 'data-fk': 'relog', 'data-keep-label': 'next' }, icon('refresh'), '다시 읽기'));
    if (S.logBusy && !S.log.length) return h('div', { class: 'busy' }, icon('hourglass_top'), shortOf(S.logRef) + ' 커밋 불러오는 중');
    if (S.log.length) return null;
    if (S.cmp && canCompare()) return h('div', { class: 'empty' }, h('div', { class: 'lead' }, shortOf(S.logRef) + ' 에만 있는 커밋이 없다'),
      h('div', null, '모두 ' + curName() + ' 에 들어 있다.'),
      h('button', { class: 'btn', 'data-act': 'cmp', 'data-v': '0', 'data-fk': 'cmpall', 'data-keep-label': 'next' }, icon('filter_list_off'), '모든 커밋 보기'));
    if (S.msgQ.trim() || S.auQ.trim()) return h('div', { class: 'empty' }, h('div', { class: 'lead' }, '맞는 커밋이 없다'),
      h('button', { class: 'btn', 'data-act': 'clrlog', 'data-fk': 'clrlog', 'data-keep-label': 'next' }, icon('filter_list_off'), '필터 지우기'));   // 어긋남 38
    return h('div', { class: 'empty' }, h('div', { class: 'lead' }, '커밋이 아직 없다'));
  }
  function logFoot() {
    if (!S.log.length) return null;
    let t = '커밋 ' + S.log.length + '개' + (S.logDone ? '' : ' · 더 있음');
    if (S.cmp && canCompare()) t += ' · ' + curName() + ' 에 없는 것만';
    if (S.logMoreErr) return h('div', { class: 'lfoot num' }, h('span', { class: 'danger' }, '다음 커밋을 읽지 못했다: ' + S.logMoreErr),
      h('button', { class: 'linkbtn', 'data-act': 'relogmore', 'data-fk': 'relogmore', 'data-keep-label': 'next' }, icon('refresh'), '다시 읽기'));
    return h('div', { class: 'lfoot num' }, S.logBusy ? [icon('hourglass_top', 's16'), ' 더 불러오는 중'] : t);
  }
  function logTable() {
    const empty = logEmpty(false);
    if (empty) return empty;
    const tabSha = S.log.some(c => c.sha === S.commit) ? S.commit : S.log[0].sha;
    return h('table', { class: 'log', role: 'grid', 'aria-label': '커밋' },
      h('thead', null, h('tr', null, h('th', null, '제목'), h('th', { class: 'c-au' }, '작성자'), h('th', { class: 'c-dt' }, '날짜'))),
      h('tbody', null, S.log.map(c => {
        const sel = S.commit === c.sha;
        return h('tr', { class: 'r' + (sel ? ' sel' : ''), 'data-commit': c.sha, 'data-fk': 'c:' + c.sha, tabindex: c.sha === tabSha ? '0' : '-1',
          'aria-selected': String(sel), title: c.sha },
          h('td', null, h('div', { class: 'subjc' }, h('span', { class: 'ell' }, c.subject),
            c.parents && c.parents.length > 1 ? h('span', { class: 'mergemark' }, '머지') : null, pills(c.refs, 1))),
          h('td', { class: 'c-au' }, c.author), h('td', { class: 'c-dt' }, fmtDate(c.date)));
      })));
  }

  // ── 상세 · 차이 ─────────────────────────────────────
  const ST_NAME = { A: '추가', M: '수정', D: '삭제', R: '이름 바꿈', C: '복사', T: '종류 바뀜' };
  function msgParts(m) {
    const s = String(m || ''), i = s.indexOf('\n');
    return i < 0 ? [s, ''] : [s.slice(0, i), s.slice(i + 1).trim()];
  }
  function metaEl(d) {
    const ps = d.parents || [];
    return h('div', { class: 'meta' }, h('div', null, h('span', { class: 'mono' }, d.sha)),
      h('div', null, d.author + ' · ', h('span', { class: 'num' }, fmtDate(d.date))),
      h('div', null, ps.length > 1 ? '부모 ' + ps.length + '개 — 첫 부모 기준 차이'
        : ps.length ? ['부모 ', h('span', { class: 'mono' }, s8(ps[0]))] : '첫 커밋'));
  }
  function filesEl(d) {
    const fs = d.files || [];
    if (!fs.length) return [h('div', { class: 'fhead' }, '바뀐 파일 없음')];
    const tabPath = fs.some(f => f.path === S.file) ? S.file : fs[0].path;
    return [h('div', { class: 'fhead' }, '바뀐 파일 ' + fs.length + '개'),
      h('ul', { class: 'files', role: 'listbox', 'aria-label': '바뀐 파일' }, fs.map(f => {
        const sel = S.file === f.path;
        return h('li', { class: 'fr' + (sel ? ' sel' : ''), 'data-file': f.path, 'data-fk': 'f:' + f.path, role: 'option',
          tabindex: f.path === tabPath ? '0' : '-1', 'aria-selected': String(sel), title: f.oldPath ? f.oldPath + ' 에서 ' + f.path : f.path },
          h('span', { class: 'fst ' + f.status, title: ST_NAME[f.status] || f.status }, f.status),
          h('span', { class: 'fp' }, h('span', null, f.oldPath ? [f.oldPath, icon('arrow_right_alt', 's16 arw'), f.path] : f.path)),
          h('span', { class: 'pm' }, f.binary ? h('span', { class: 'muted' }, '바이너리')
            : [h('span', { class: 'p' }, '+' + f.add), ' ', h('span', { class: 'm' }, '-' + f.del)]));
      }))];
  }
  function detBody(phone) {
    if (!S.commit) return h('div', { class: 'empty' }, h('div', null, '커밋을 고르면 메시지와 바뀐 파일이 여기 선다.'));
    if (S.detErr) return h('div', { class: 'empty' }, h('div', { class: 'lead' }, '커밋을 읽지 못했다'), whyEl(S.detErr),
      h('button', { class: 'btn', 'data-act': 'redet', 'data-fk': 'redet', 'data-keep-label': 'next' }, icon('refresh'), '다시 읽기'));
    if (!S.det) return h('div', { class: 'busy' }, icon('hourglass_top'), '커밋 ' + s8(S.commit) + ' 불러오는 중');
    const [subj, body] = msgParts(S.det.message);
    return [h('div', { class: phone ? 'mdet' : 'det' }, h('h3', null, subj), body ? h('pre', { class: 'body' }, body) : null, metaEl(S.det)),
      filesEl(S.det)];
  }
  // 통합 차이 글 → 행 [꼴, 옛 줄, 새 줄, 글]. 머리(diff --git·index·---·+++)는 건너뛰고 덩이 안만 그린다
  function diffRows(text) {
    const out = [], head = [];
    let o = 0, n = 0, inHunk = false;
    for (const line of String(text || '').split('\n')) {
      if (line.startsWith('@@')) {
        const m = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(line);
        if (m) { o = +m[1]; n = +m[2]; }
        inHunk = true;
        out.push(['h', '', '', line]);
        continue;
      }
      if (line.startsWith('diff --git')) { inHunk = false; continue; }
      if (!inHunk) { if (line && !line.startsWith('index ')) head.push(line); continue; }
      const c = line.charAt(0);
      if (c === '+') out.push(['a', '', n++, line.slice(1)]);
      else if (c === '-') out.push(['d', o++, '', line.slice(1)]);
      else if (c === ' ') out.push(['c', o++, n++, line.slice(1)]);
      else if (c === '\\') out.push(['m', '', '', line]);
    }
    return { rows: out, head };
  }
  function diffBody() {
    if (S.diffErr) return h('div', { class: 'empty' }, h('div', { class: 'lead' }, '차이를 읽지 못했다'), whyEl(S.diffErr),
      h('button', { class: 'btn', 'data-act': 'rediff', 'data-fk': 'rediff', 'data-keep-label': 'next' }, icon('refresh'), '다시 읽기'));
    if (!S.diff) return h('div', { class: 'busy' }, icon('hourglass_top'), '차이 불러오는 중');
    if (S.diff.binary) return h('div', { class: 'empty' }, h('div', null, '바이너리 파일이라 차이를 글로 보이지 않는다.'));
    const { rows, head } = diffRows(S.diff.diff);
    const out = [];
    if (S.diff.truncated) out.push(h('div', { class: 'line' }, icon('info'), h('span', null, '차이가 512KB 를 넘어 앞부분만 보인다.')));
    if (!rows.length) {
      out.push(h('div', { class: 'empty' }, h('div', null, '글 차이가 없다.'), head.length ? h('div', { class: 'mono' }, head.join('\n')) : null));
      return out;
    }
    out.push(h('table', { class: 'diff', 'aria-label': '차이' }, h('tbody', null, rows.map(r =>
      h('tr', { class: r[0] }, h('td', { class: 'ln' }, String(r[1])), h('td', { class: 'ln' }, String(r[2])),
        h('td', { class: 'code' }, (r[0] === 'a' ? '+' : r[0] === 'd' ? '-' : r[0] === 'c' ? ' ' : '') + r[3]))))));
    return out;
  }
  function fileIndex() {
    const fs = (S.det && S.det.files) || [];
    return { fs, i: fs.findIndex(f => f.path === S.file) };
  }
  function curFile() { const { fs, i } = fileIndex(); return i >= 0 ? fs[i] : null; }

  // ── 상태 글 · 막대 ───────────────────────────────────
  function statusIcon(kind) {
    if (kind === 'busy') return icon('hourglass_top', 's16');
    if (kind === 'ok') return icon('check_circle', 's16');
    if (kind === 'note') return icon('info', 's16');
    return icon('report_problem', 's16');
  }
  // 끝난 글(ok)은 1분 지나 30초 틱에서, 키 까닭(note)은 제 타이머로 10초 뒤 「가져온 지 N분」으로 돌아간다
  function statusStale(st) { return !!st && st.kind === 'ok' && Date.now() - st.at > 60000; }
  function note(text) {
    const st = { kind: 'note', text, at: Date.now() };
    S.status = st;
    later('note', 10000, () => { if (S.status === st) { S.status = null; render(); } });
    render();
  }
  function statusEl() {
    const st = S.status;
    if (st && !statusStale(st))
      return h('span', { class: 'stline ' + st.kind, role: 'status', title: st.text }, statusIcon(st.kind), h('span', { class: 'ell' }, st.text));
    const r = repoRow();
    if (!S.refs && r && r.pc) return null;                          // 다른 PC 의 것을 아직 모른다 — 「가져온 적 없음」이 아니다
    const ago = agoText(S.refs);
    return h('span', { class: 'stline ago', title: ago }, h('span', { class: 'ell', 'data-ago': '1' }, ago));
  }
  // 저장소의 묶음 — 이 PC 의 두 갈래 다음에 다른 PC 마다 하나. 안 닿는 PC 의 것도 남기고 묶음의 이름이 그 까닭을 말한다
  function repoGroups() {
    const rs = S.repos || [], out = [['r', '등록 저장소'], ['w', '작업 폴더']].map(g => ({ label: g[1], rows: rs.filter(r => !r.pc && r.kind === g[0]) }));
    for (const pc of new Set(rs.filter(r => r.pc || r.unknown).map(r => r.pc))) {
      const of = rs.filter(r => (r.pc || r.unknown) && r.pc === pc);
      out.push({ label: pc || '다른 PC', pc, lost: of[0].unknown || of[0].lost, rows: of });
    }
    return out.filter(g => g.rows.length);
  }
  // PC 이름 표지 — 다른 화면의 `pcmark.label` 과 같은 마디다(셸 CSS 가 칠한다)
  function pcMark(pc) {
    if (!pc) return null;
    const el = document.createElement('span');
    el.className = 'pc-n'; el.textContent = pc;
    return el;
  }
  function repoOptions() {
    return repoGroups().map(g => h('optgroup', { label: g.label + (g.lost ? ' — ' + g.lost : '') }, g.rows.map(r =>
      h('option', { value: r.key, selected: r.key === S.key, disabled: !!r.unknown, title: r.path }, r.unknown ? r.name + ' — 저장소를 모른다' : r.name))));
  }
  function kindName(r) { return r && r.kind === 'r' ? '등록 저장소' : '작업 폴더'; }
  function curPill(phone) {
    const r = repoRow();
    const name = S.refs ? (S.refs.current || 'detached') : (r && r.current) || (r && r.pc ? '모름' : 'detached');
    if (phone) return h('span', { class: 'curline' }, h('b', null, name), abBadges(localInfo(curName()), true));
    return h('span', { class: 'pill cur', title: '현재 브랜치 ' + name }, h('span', { class: 'ell' }, name), abBadges(localInfo(curName())));
  }
  function dirtyPill() {
    const r = repoRow();
    return r && r.dirty > 0 ? h('span', { class: 'pill dirty', title: '바뀐 파일 ' + r.dirty }, icon('difference', 's16'),
      h('span', { class: 'dw' }, '바뀐 파일 '), String(r.dirty)) : null;
  }
  function fetchBtn(phone) {
    // 글자를 남기는 까닭은 「Pull 과 그림이 닮아서」다(판단 60, 표식 clash) — 위험 무리가 아니라 구분선 앞 안전 무리에 선다
    return h('button', { class: 'btn', 'data-act': 'fetch', 'data-fk': 'fetch', 'data-keep-label': 'clash', disabled: S.fetching || !S.key,
      title: phone ? null : '원격 모두에서 가져오기 (f) — 로컬 브랜치와 작업 트리는 그대로' }, icon('cloud_download'), '가져오기');
  }
  // 쓰기 단추(판단 5) — 글자 + 아이콘, 채움 없음. 누르면 미리보기 상자부터 연다
  function pullBtn(phone) {
    return h('button', { class: 'btn', 'data-act': 'pull', 'data-fk': 'pull', 'data-keep-label': 'risk', disabled: !S.key,
      title: phone ? null : '현재 브랜치를 upstream 에서 받기 (l) — 미리보기부터' }, icon('download'), 'Pull');
  }
  const NO_PUSH = '보낼 브랜치가 없다(detached) — 트리에서 로컬 브랜치를 고른다';
  const NO_FAV = '즐겨찾기에 넣거나 뺄 브랜치·태그를 트리에서 고른다';
  const NO_MERGE = '머지할 브랜치를 트리에서 고른다(현재 브랜치 밖)';
  function pushBtn(phone) {
    const b = phone ? curFull() : pushTarget();                        // 폰 첫 쪽은 늘 현재 브랜치, 다른 브랜치는 행 시트(판단 7)
    return h('button', { class: 'btn', 'data-act': 'push', 'data-id': b, 'data-fk': 'push', 'data-keep-label': 'risk', disabled: !S.key || !b,
      title: phone ? null : b ? 'push — ' + shortOf(b) + ' (p) — 미리보기부터' : NO_PUSH },
      icon('upload'), 'Push');
  }
  const NO_UPD = 'Ctrl·⌘ 나 Shift 를 누른 채 트리의 로컬 브랜치를 고른다 (u)';
  function writeBtns() {
    const mf = mergeFrom();
    const n = pickedLocals().length;                                   // 고른 로컬 수 — 가려진 것은 확인 상자가 따로 알린다
    return [pullBtn(false), pushBtn(false),
      h('button', { class: 'btn', 'data-act': 'merge', 'data-id': mf, 'data-fk': 'merge', 'data-keep-label': 'risk', disabled: !mf,
        title: mf ? shortOf(mf) + ' 를 현재 브랜치에 머지 (m) — 미리보기부터' : NO_MERGE }, icon('merge'), '머지'),
      h('button', { class: 'btn', 'data-act': 'upd', 'data-fk': 'upd', 'data-keep-label': 'risk', disabled: !S.key || !n,
        title: n ? '고른 로컬 ' + n + '개를 각자의 upstream 으로 빨리감기 (u) — 확인부터' : NO_UPD },
        icon('fast_forward'), '선택 업데이트', n ? h('span', { class: 'cnt num' }, n99(n)) : null)];
  }
  // 작업자 PC 의 저장소를 보는 동안의 한 줄 — 안 닿을 때만 선다
  function farLine() {
    const r = repoRow();
    if (!r || !r.pc || !r.lost) return null;
    return h('div', { class: 'notice', role: 'note' }, icon('warning', 's16'), h('span', null, r.lost));
  }
  // 못 읽은 칸의 까닭 — 위의 한 줄이 그 PC 가 안 닿는다고 이미 말하면 뺀다
  function whyEl(why) { return farLine() ? null : h('div', null, why); }
  // 됐는지 모르는 쓰기의 한 줄 — 화면을 다시 열어도 선다. 물어도 모른 채 끝난 것은 서버가 이미 걷었으므로 사람이 닫을 때까지 여기 남는다
  function unsureLine() {
    const u = S.unsure, l = S.lost;
    if (!u && !l) return null;
    return h('div', { class: 'notice unsure', role: 'note' }, u && u.running ? icon('hourglass_top', 's16') : icon('warning', 's16'),
      h('span', null, u ? unsureText(u) : l.say + '(' + fmtDate(l.at) + ') — 됐는지 더 알 길이 없다. ' + l.hint),
      u ? h('button', { class: 'btn', 'data-act': 'look', 'data-fk': 'look', disabled: S.looking }, S.looking ? '묻는 중' : '다시 보기')
        : h('button', { class: 'btn', 'data-act': 'unlost', 'data-fk': 'unlost' }, '봤다'));
  }
  // 사외 길 안내(판단 18) — 데스크톱은 막대 바로 아래, 폰은 저장소 줄 바로 아래 한 번. 미리보기 안에서는 되풀이하지 않는다
  function relayLine() {
    return RELAY ? h('div', { class: 'notice', role: 'note' }, icon('info', 's16'), h('span', null, RELAY)) : null;
  }

  // ── 데스크톱 ────────────────────────────────────────
  function deskBar() {
    const r = repoRow();
    // 1280 에서 한 줄(판단 5) — 왼쪽 묶음(저장소·현재·상태)이 줄고 오른쪽 쓰기 단추는 줄지 않는다. 좁아지면 「등록 저장소」 표지와
    // 「바뀐 파일」 낱말을 접는다(같은 글은 툴팁에). 그래도 모자라는 좁은 데스크톱(판단 3)에서만 두 줄이 된다
    return h('div', { class: 'bar', role: 'toolbar', 'aria-label': '저장소와 쓰기' },
      h('div', { class: 'bl' },
        h('select', { class: 'repo', 'data-fk': 'repo', 'aria-label': '저장소', title: r ? kindName(r) + ' · ' + r.path : null }, repoOptions()),
        h('span', { class: 'kindtag', title: r ? r.path : null }, kindName(r)), pcMark(r && r.pc),
        curPill(), dirtyPill(), statusEl(),
        h('button', { class: 'ibtn', 'data-act': 'refresh', 'data-fk': 'refresh', title: '다시 읽기', 'aria-label': '다시 읽기' }, icon('refresh'))),
      // 오른쪽 끝 둘: 안전한 무리(단축키·가져오기) | 세로 구분선 | 위험 무리(Pull·Push·머지·선택 업데이트, 판단 49·규칙 1-5).
      // 접지 않고 감싼다 — 좁으면 위험 무리가 통째로 둘째 줄로 내려간다(2.5절)
      h('div', { class: 'br' },
        h('div', { class: 'bsafe' },
          h('button', { class: 'ibtn', 'data-act': 'keys', 'data-fk': 'keys', title: '이 화면 단축키 (?)', 'aria-label': '이 화면 단축키' }, icon('keyboard')),
          readonly() ? null : fetchBtn(false)),
        readonly() ? null : h('div', { class: 'brisk', role: 'group', 'aria-label': '원격·여럿에 닿는 쓰기' }, writeBtns())));
  }
  function treePane() {
    return h('section', { class: 'pane tree-pane', 'aria-label': '브랜치와 태그' },
      h('div', { class: 'pbar' },
        h('div', { class: 'filt', style: 'flex:1' }, icon('filter_list'),
          h('input', { class: 'inp', id: 'gb-tfilt', 'data-fk': 'tfilt', placeholder: '브랜치 필터', value: S.filter, 'aria-label': '브랜치 필터 (t)', autocomplete: 'off' })),
        h('button', { class: 'ibtn', 'data-act': 'favonly', 'data-fk': 'favonly', title: '즐겨찾기만 보기', 'aria-label': '즐겨찾기만 보기',
          'aria-pressed': String(S.view.favOnly) }, icon('star', S.view.favOnly ? 'msr--fill' : '')),
        h('button', { class: 'ibtn', 'data-act': 'locate', 'data-fk': 'locate', title: '현재 브랜치로 (.)', 'aria-label': '현재 브랜치로' }, icon('my_location')),
        h('button', { class: 'ibtn', 'data-act': 'viewmenu', 'data-fk': 'viewmenu', title: '보기 설정', 'aria-label': '보기 설정',
          'aria-haspopup': 'menu', 'aria-expanded': String(!!S.menu && S.menu.kind === 'view') }, icon('tune'))),
      h('div', { class: 'pscroll', 'data-scroll': 'tree' }, treeBody(false)));
  }
  function logPane() {
    return h('section', { class: 'pane log-pane', 'aria-label': '커밋' },
      h('div', { class: 'pbar' }, h('h2', { class: 'ell' }, logTitle()), h('span', { class: 'grow' }), segEl(false)),
      h('div', { class: 'lfilt' },
        h('div', { class: 'filt' }, icon('search'),
          h('input', { class: 'inp', id: 'gb-mfilt', 'data-fk': 'mfilt', placeholder: '메시지 필터', value: S.msgQ, 'aria-label': '메시지 필터', autocomplete: 'off' })),
        h('input', { class: 'inp', id: 'gb-afilt', 'data-fk': 'afilt', placeholder: '작성자', value: S.auQ, 'aria-label': '작성자 필터', autocomplete: 'off' })),
      h('div', { class: 'pscroll', 'data-scroll': 'log' }, logTable()),
      logFoot());
  }
  function detPane() {
    return h('section', { class: 'pane det-pane', 'aria-label': '커밋 상세' },
      h('div', { class: 'pbar' }, h('h2', null, '커밋 상세')),
      h('div', { class: 'pscroll', 'data-scroll': 'det' }, detBody(false)));
  }
  function diffPanes() {
    const f = curFile(), [subj] = msgParts(S.det ? S.det.message : '');
    return [h('section', { class: 'pane', 'aria-label': '바뀐 파일' },
      h('div', { class: 'pbar' }, h('button', { class: 'ibtn', 'data-act': 'undiff', 'data-fk': 'undiff', title: '뒤로 — 커밋 (Esc)', 'aria-label': '뒤로 — 커밋' }, icon('chevron_left'))),
      h('div', { class: 'pscroll', 'data-scroll': 'dfiles' },
        h('div', { class: 'det', style: 'padding-bottom:4px' }, h('h3', { style: 'font-size:calc(14px * var(--uz, 1))' }, subj),
          h('div', { class: 'meta' }, h('span', null, h('span', { class: 'mono' }, s8(S.commit)), S.det ? ' · ' + S.det.author : ''))),
        S.det ? filesEl(S.det) : null)),
    h('section', { class: 'pane', 'aria-label': '파일 차이' },
      h('div', { class: 'dhead' },
        h('div', { class: 'crumb' }, h('span', { class: 'ell' }, shortOf(S.logRef)), icon('chevron_right'), h('span', { class: 'mono' }, s8(S.commit)),
          icon('chevron_right'), h('b', { class: 'ell' }, S.file || '')),
        h('span', { class: 'small muted num' }, f && !f.binary ? '+' + f.add + ' -' + f.del : ''),
        h('button', { class: 'ibtn', 'data-act': 'file', 'data-v': '-1', 'data-fk': 'fprev', title: '이전 파일 ([)', 'aria-label': '이전 파일' }, icon('navigate_before')),
        h('button', { class: 'ibtn', 'data-act': 'file', 'data-v': '1', 'data-fk': 'fnext', title: '다음 파일 (])', 'aria-label': '다음 파일' }, icon('navigate_next'))),
      h('div', { class: 'pscroll', 'data-scroll': 'diff' }, diffBody()))];
  }
  // 보기 설정의 체크 칸 둘 — 데스크톱 보기 메뉴와 폰 「보기」 시트가 같은 단추를 쓴다(act·fk 도 같아 켜도 초점이 그대로)
  // 메뉴 꼴(데스크톱: menuitemcheckbox, 초점은 menuKeys 가 옮겨 tabindex -1) · 시트 꼴(폰 상자: 그냥 checkbox, Tab 으로 닿는다 — role=menu 밖의 menuitemcheckbox 는 틀린 역할)
  function viewCheck(act, fk, on, label, sheet) {
    return h('button', { role: sheet ? 'checkbox' : 'menuitemcheckbox', 'aria-checked': String(on), 'data-act': act, 'data-fk': fk, tabindex: sheet ? null : '-1' },
      h('span', { class: 'chk' }, on ? icon('check') : null), label);
  }
  const viewChecks = sheet => [viewCheck('vgroup', 'menu:grp', S.view.group, '폴더로 묶기(이름의 / 기준)', sheet),
    viewCheck('vfav', 'menu:fav', S.view.favOnly, '즐겨찾기만 보기', sheet)];
  // 보기 메뉴(판단 11, 아이콘 표의 「보기 메뉴 안」) — 트리 머리 tune 단추 아래에 뜬다. 칸 밖으로 넘쳐도 잘리지 않게 창 기준 자리
  function viewMenu() {
    if (!S.menu || S.menu.kind !== 'view') return null;
    const item = (act, fk, ic, label) => h('button', { role: 'menuitem', 'data-act': act, 'data-fk': fk, tabindex: '-1' }, ic, label);
    const [grp, fav] = viewChecks();
    return h('div', { class: 'menu', role: 'menu', 'aria-label': '보기 설정', style: 'left:' + S.menu.x + 'px;top:' + S.menu.y + 'px' },
      grp, fav,
      readonly() ? null : [h('hr'), item('selbehind', 'menu:inc', icon('download'), '들어올 것 있는 로컬 모두 고르기')],
      h('hr'),
      item('expandall', 'menu:open', icon('unfold_more'), '모두 펼치기'),
      item('collapseall', 'menu:close', icon('unfold_less'), '모두 접기'));
  }
  // 행 메뉴(시안 rowMenuItems) — 트리 행 우클릭·Shift+F10. 지울 수 없는 브랜치는 꺼진 항목(aria-disabled, 초점은 간다) + 까닭 한 줄.
  // 등록 저장소에서는 지우기 항목을 아예 그리지 않는다
  function rowMenu() {
    const m = S.menu;
    if (!m || m.kind !== 'row') return null;
    const id = m.id, cur = curName() || 'detached', out = [];
    const item = (act, fk, ic, label, kbd, why) => [
      h('button', { role: 'menuitem', 'data-act': why ? null : act, 'data-id': id, 'data-fk': 'rmenu:' + fk, tabindex: '-1',
        'aria-disabled': why ? 'true' : null, 'aria-describedby': why ? 'gb-rmwhy' : null }, ic, label, kbd ? h('span', { class: 'kbd' }, kbd) : null),
      why ? h('div', { class: 'why', id: 'gb-rmwhy' }, why) : null];
    if (isDel(id)) out.push(item('rowrestore', 'restore', icon('restore'), '되살리기', null, readonly()));
    else {
      out.push(item('rowlog', 'log', icon('commit'), '커밋 보기'));
      if (id !== 'HEAD' && id !== curFull()) {
        if (curFull()) out.push(item('rowcmp', 'cmp', icon('difference'), '현재 브랜치(' + cur + ')와 비교', 'c'));
        if (!readonly()) out.push(item('merge', 'merge', icon('merge'), '현재 브랜치(' + cur + ')에 머지', 'm'));
      }
      if (kindOf(id) === 'local' && !readonly()) out.push(item('push', 'push', icon('upload'), 'push', 'p'));
      if (id !== 'HEAD') out.push(item('fav', 'fav', icon('star', S.favs.has(id) ? 'msr--fill' : ''), S.favs.has(id) ? '즐겨찾기 빼기' : '즐겨찾기 넣기', 's'));
      const n = pickedLocals().length;
      if (n && !readonly()) out.push(item('upd', 'upd', icon('fast_forward'), '선택 업데이트(' + n + '개)', 'u'));
      if (isWork() && kindOf(id) === 'local')
        out.push(h('hr'), item('rowdel', 'del', icon('delete_outline'), '브랜치 지우기', 'Delete', delBlock(id)));
    }
    return h('div', { class: 'menu', role: 'menu', 'aria-label': (id === 'HEAD' ? 'HEAD' : shortOf(id)) + ' 동작', style: 'left:' + m.x + 'px;top:' + m.y + 'px' }, out);
  }
  function openRowMenu(id, x, y) {
    if (isPhone() || !S.key) return;
    S.menu = { kind: 'row', id, x: Math.round(Math.max(8, Math.min(x, window.innerWidth - 296))), y: Math.round(Math.max(8, Math.min(y, window.innerHeight - 340))) };
    S.focusKey = isDel(id) ? 'rmenu:restore' : 'rmenu:log';
    render();
  }
  // 메뉴를 떠나 다른 일을 할 때 — 열린 행 메뉴가 쥔 초점을 그 행으로 돌려 둔다(상자가 닫힐 때 돌아올 자리가 사라진 메뉴 항목이 되지 않게)
  function leaveMenu() {
    const m = S.menu;
    S.menu = null;
    if (m && m.kind === 'row') { const r = q('[data-row="' + cssEsc(m.id) + '"]'); if (r) r.focus({ preventScroll: true }); }
  }
  function groupIds(nodes, out) {
    for (const n of nodes) if (n.type !== 'leaf') { out.push(n.id); groupIds(n.children || [], out); }
    return out;
  }
  function deskView() {
    return [deskBar(), relayLine(), farLine(), unsureLine(), h('div', { class: 'panes' + (S.diffMode ? ' diffmode' : '') },
      S.diffMode ? diffPanes() : [treePane(), logPane(), detPane()]), viewMenu(), rowMenu()];
  }

  // ── 폰 ─────────────────────────────────────────────
  const topPage = () => S.stack[S.stack.length - 1];
  function mTitle(p) {
    if (p === 'log') return logTitle();
    if (p === 'cm') return '커밋 ' + s8(S.commit);
    if (p === 'df') return String(S.file || '').split('/').pop();
    return 'Git';
  }
  function mBranches() {
    const r = repoRow();
    return [h('div', { class: 'mrepo' },
      h('button', { class: 'card', 'data-act': 'repos', 'data-fk': 'repos', 'aria-haspopup': 'dialog' },
        h('span', { class: 'grow', style: 'min-width:0' },
          h('span', { class: 't' }, h('span', { class: 'ell' }, r ? r.name : '저장소'), h('span', { class: 'kindtag' }, kindName(r)), pcMark(r && r.pc)),
          h('span', { class: 's' }, curPill(true), dirtyPill(), statusEl())),
        icon('expand_more')),
      h('button', { class: 'ibtn', 'data-act': 'refresh', 'data-fk': 'refresh', 'data-ptr-press': '', 'aria-label': '다시 읽기', 'data-tip': '다시 읽기' }, icon('refresh'))),
    relayLine(), farLine(), unsureLine(),
    readonly() ? null : h('div', { class: 'macts' }, fetchBtn(true), pullBtn(true), pushBtn(true)),
    h('div', { class: 'mfilt' }, h('div', { class: 'filt' }, icon('filter_list'),
      h('input', { class: 'inp', id: 'gb-tfilt', 'data-fk': 'tfilt', placeholder: '브랜치 필터', value: S.filter, 'aria-label': '브랜치 필터', autocomplete: 'off' })),
      // 보기 설정 입구(판단 20·Ruling F) — 트리 안이 아니라 거르기 줄 옆에 둔다. 즐겨찾기만 보기로 묶음이 다 가려져도 풀 길이 남는다
      // 아이콘만 44px — 이름은 길게 누르기 툴팁(data-tip)과 떠 있는 메뉴 「이 화면」 칸(data-pact, gbpage.ACTS)이 말한다
      h('button', { class: 'btn', 'data-act': 'viewsheet', 'data-fk': 'viewsheet', 'data-pact': 'viewsheet', 'aria-haspopup': 'dialog',
        'aria-label': '보기 설정', 'data-tip': '보기 설정' }, icon('tune'))),
    treeBody(true)];
  }
  function mLog() {
    const seg = segEl(true), empty = logEmpty(true);
    return [seg ? h('div', { class: 'mseg' }, seg) : null,
      h('div', { class: 'mfilt' }, h('div', { class: 'filt' }, icon('search'),
        h('input', { class: 'inp', id: 'gb-mfilt', 'data-fk': 'mfilt', placeholder: '메시지 필터', value: S.msgQ, 'aria-label': '메시지 필터', autocomplete: 'off' }))),
      empty || h('ul', { class: 'mlist' }, S.log.map(c => h('li', { class: 'mrow' + (S.commit === c.sha ? ' sel' : ''), 'data-commit': c.sha, 'data-fk': 'c:' + c.sha, tabindex: '-1' },
        h('div', { class: 'l1' }, h('span', { class: 'ell' }, c.subject), pills(c.refs, 1)),
        h('div', { class: 'l2' }, h('span', null, c.author), h('span', { class: 'num' }, fmtDate(c.date)), h('span', { class: 'mono' }, s8(c.sha)),
          c.parents && c.parents.length > 1 ? h('span', null, '머지') : null)))),
      logFoot()];
  }
  function mDiff() {
    const { fs, i } = fileIndex(), f = fs[i];
    return [h('div', { class: 'mdet' },
      h('div', { class: 'small muted', style: 'overflow-wrap:anywhere' }, f && f.oldPath ? [f.oldPath, icon('arrow_right_alt', 's16 arw')] : null, S.file || ''),
      f ? h('div', { class: 'small num' }, f.binary ? '바이너리' : [h('span', { class: 'ok' }, '+' + f.add), ' ', h('span', { class: 'danger' }, '-' + f.del)],
        ' · ' + (i + 1) + '/' + fs.length) : null),
    h('div', { class: 'dwrap' }, diffBody()),
    h('div', { class: 'mnav' },
      h('button', { class: 'btn', 'data-act': 'file', 'data-v': '-1', 'data-fk': 'fprev', disabled: i <= 0 }, icon('navigate_before'), '이전 파일'),
      h('button', { class: 'btn', 'data-act': 'file', 'data-v': '1', 'data-fk': 'fnext', disabled: i < 0 || i >= fs.length - 1 }, '다음 파일', icon('navigate_next')))];
  }
  function phoneView() {
    const p = topPage();
    // 고르기 모드(판단 10) — 머리는 「고르는 중 · N개」와 닫기, 하단 탭 자리는 고르기 줄이 잠시 빌린다. 채운 단추는 더하지 않는다(점검표 8)
    if (S.selMode && p === 'br') {
      const n = pickedLocals().length;
      return [h('div', { class: 'mhead selhead' },
        h('button', { class: 'ibtn', 'data-act': 'selcancel', 'data-fk': 'selcancel', 'aria-label': '고르기 그만', 'data-tip': '고르기 그만' }, icon('close')),
        h('h2', null, '고르는 중 · ', h('span', { class: 'num' }, String(n)), '개')),
      h('div', { class: 'mpage', 'data-page': 'br' }, mBranches()),
      h('div', { class: 'selbar', role: 'toolbar', 'aria-label': '고르기' },
        h('button', { class: 'btn', 'data-act': 'selbehind', 'data-fk': 'selbehind' }, icon('download'), '들어올 것 모두'),
        h('span', { class: 'grow' }),
        h('button', { class: 'btn', 'data-act': 'upd', 'data-fk': 'selupd', 'data-keep-label': 'risk', disabled: !n }, icon('fast_forward'),
          h('span', { class: 'num' }, '업데이트 ' + n99(n) + '개')))];      // 글 마디 하나 — 단추의 flex gap 이 낱말 사이에 끼지 않게
    }
    const head = S.stack.length > 1 ? h('div', { class: 'mhead' },
      h('button', { class: 'ibtn', 'data-act': 'back', 'data-fk': 'back', 'aria-label': '뒤로', 'data-tip': '뒤로' }, icon('chevron_left')),
      h('h2', null, mTitle(p)),
      p === 'log' ? h('button', { class: 'ibtn', 'data-act': 'rowmore', 'data-id': S.primary, 'data-fk': 'rowmore', 'aria-label': '더 보기 — ' + shortOf(S.logRef) + ' 동작',
        'data-tip': '더 보기 — ' + shortOf(S.logRef) + ' 동작', 'aria-haspopup': 'dialog' }, icon('more_horiz')) : null) : null;
    const body = p === 'log' ? mLog() : p === 'cm' ? detBody(true) : p === 'df' ? mDiff() : mBranches();
    // 들어오는 쪽은 CSS 애니메이션으로 — 넘기는 사이에 응답이 와 다시 그려도 지난 시간만큼 앞당겨 이어 간다
    const spent = S.enterAt ? Date.now() - S.enterAt : FEEL.trans;
    const enter = spent < FEEL.trans;
    return [head, h('div', { class: 'mpage' + (enter ? ' enter' : ''), 'data-page': p, style: enter ? 'animation-delay:-' + spent + 'ms' : null }, body)];
  }

  // ── 상자 · 시트 ─────────────────────────────────────
  function openDlg(d, backFk) {
    const ae = document.activeElement, menu = S.menu;
    S.menu = null;                                                   // 열린 보기 메뉴는 상자를 여는 어느 길에서든 먼저 닫는다
    S.dlg = d;
    S.dlgBack = backFk || (ae && root.contains(ae) && ae.getAttribute('data-fk')) || null;
    // 메뉴 항목은 위에서 닫혀 사라진다 — 상자를 닫으면 그 메뉴를 연 자리로(보기 메뉴는 보기 단추, 행 메뉴는 그 행)
    if (S.dlgBack && S.dlgBack.startsWith('menu:')) S.dlgBack = 'viewmenu';
    else if (S.dlgBack && S.dlgBack.startsWith('rmenu:')) S.dlgBack = menu && menu.kind === 'row' ? 't:' + menu.id : null;
    S.focusKey = 'dlgt';
    render();
  }
  function closeDlg() {
    if (!S.dlg || S.dlg.phase === 'running') return;                // 실행 중에는 결과가 설 때까지 닫지 않는다
    S.dlg = null;
    S.focusKey = S.dlgBack;                 // 연 자리로 돌려준다
    S.dlgBack = null;
    render();
  }
  // 상자 본문 조각 — 경고·알림은 상자 없이 아이콘 + 글 한 줄(판단 16)
  function btn(act, label, opts) {
    const o = opts || {};
    return h('button', { class: o.cls || 'btn', 'data-act': act, 'data-fk': o.fk || 'dlg:' + act, disabled: o.disabled, title: o.title }, label);
  }
  function closeBtn() { return btn('close', '닫기', { fk: 'dlgok' }); }
  // 채운 단추는 미리보기 상자마다 실행 하나뿐(판단 5·점검표 8) — 막혔으면 꺼진 회색
  function runBtn(label, ok) { return btn('run', label, { cls: 'btn pri', fk: 'dlgrun', disabled: !ok, title: ok ? '실행 (Ctrl+Enter)' : null }); }
  function okLine(text) { return h('div', { class: 'line lo' }, icon('check_circle'), h('div', null, text)); }
  function badLine(text) { return h('div', { class: 'line ld' }, icon('report_problem'), h('div', null, text)); }
  function warnLine(text, sub) { return h('div', { class: 'line lw' }, icon('warning'), h('div', null, text, sub || null)); }
  function kv(rows) { return h('dl', { class: 'kv' }, rows.filter(Boolean).map(r => [h('dt', null, r[0]), h('dd', null, r[1])])); }
  function sect(text, danger) { return h('div', { class: 'sect' + (danger ? ' danger' : '') }, text); }
  function plist(paths) { return h('ul', { class: 'clist' }, paths.map(p => h('li', null, h('span', { class: 'subj mono' }, p)))); }
  function clist(cs, total) {
    const rest = Math.max(0, (total || 0) - cs.length);
    return h('ul', { class: 'clist' }, cs.map(c => h('li', null, h('span', { class: 'mono' }, s8(c.sha)), h('span', { class: 'subj' }, c.subject),
      h('span', { class: 'au' }, c.author))), rest ? h('li', { class: 'muted' }, '… 외 ' + rest + '개') : null);
  }
  function textFold(label, text, open) {
    return text ? h('details', { class: 'fold', open: open || null }, h('summary', null, icon('expand_more', 's16 tw'), label), h('pre', { class: 'out' }, text)) : null;
  }
  function outFold(text, open) { return textFold('git 출력', text, open); }
  function noneOk() { return [icon('check_circle', 'ok'), h('span', { class: 'ok' }, '없음')]; }
  function countBad(n) { return [icon('report_problem', 'danger'), h('span', { class: 'danger num' }, n + '개')]; }
  // 등록 저장소면 머리에 두 줄(설계 5.2, U2·판단 17), 세션이 일하는 중이면 노란 줄
  function regLines(pv) {
    const out = [], rg = pv && pv.registered;
    if (rg) {
      const now = rg.mergeQueueBusy === true ? '이 저장소를 쓰는 중' : rg.mergeQueueBusy === false ? '쉬는 중' : '알 수 없음';
      out.push(warnLine('머지 큐가 이 저장소의 기준 브랜치(' + (rg.base || '?') + ')를 옮긴다. 실행하는 동안 머지 큐를 잠깐 멈춘다',
        h('div', { class: 'small muted' }, '머지 큐 지금: ' + now)));
    }
    if (pv && pv.sessions >= 1)
      out.push(h('div', { class: 'line lw' }, icon('terminal'), h('div', null, '이 폴더에서 Claude 세션 ' + pv.sessions + '개가 일하는 중')));
    return out.length ? h('div', { class: 'lines' }, out) : null;
  }
  // 미리보기가 아직 없을 때 — 불러오는 중이거나 미리보기 자체를 못 읽었다
  function pendingModel(d, title, pre) {
    if (d.err) return { title, body: [pre, h('div', { class: 'lines' }, badLine('미리보기를 읽지 못했다: ' + d.err.msg + (d.err.code ? ' (' + d.err.code + ')' : '')))],
      btns: [closeBtn(), btn('repv', '다시 미리보기')] };
    const text = d.t === 'pull' && d.fetchFrom ? d.fetchFrom + ' 에서 가져오는 중 — 끝나면 미리보기가 선다' : '미리보기 불러오는 중';
    return { title, body: [pre, h('div', { class: 'busy' }, icon('hourglass_top'), h('span', null, text))], btns: [closeBtn()] };
  }
  function pushModel(d) {
    const pv = d.pv, b = shortOf(d.arg), title = 'push — ' + b;
    if (!pv) return pendingModel(d, title, null);
    const toNote = pv.newUpstream ? '(새 원격 브랜치를 만들고 upstream 으로 정한다)' : pv.nameMismatch && pv.newRemoteBranch ? '(새 원격 브랜치)' : null;
    const notes = [pv.upstreamGone ? warnLine('원격 브랜치가 지워져 있다 — push 하면 다시 생긴다') : null, pv.note ? warnLine(pv.note) : null].filter(Boolean);
    const body = [regLines(pv),
      kv([['브랜치', b], ['upstream', pv.upstream || h('span', { class: 'muted' }, '없음')],
        ['보낼 곳', [pv.pushTo || '', toNote ? h('span', { class: 'muted small' }, toNote) : null]],
        ['보낼 커밋', h('span', { class: 'num' }, pv.ahead + '개')],
        ['원격에만 있는 커밋', pv.behind > 0 ? countBad(pv.behind) : h('span', { class: 'num' }, '0개')]]),
      notes.length ? h('div', { class: 'lines' }, notes) : null,
      pv.commits && pv.commits.length ? [sect('보낼 커밋'), clist(pv.commits, pv.ahead)] : null,
      pv.canPush ? h('p', { class: 'foot-note' }, '강제 push 는 하지 않는다. 원격이 앞서 있으면 git 이 거절한다.') : null];
    return { title, body, why: pv.canPush ? null : 'push 할 수 없음: ' + (pv.reason || ''), run: 'push' };
  }
  function methodText(pv) {
    if (!pv.commitCount) return '—';
    if (pv.fastForward) return '빨리감기 — 새 커밋을 만들지 않는다';
    if (pv.canFastForward) return '머지 커밋이 생긴다(설정상 빨리감기 안 함)';
    return '머지 커밋이 생긴다';
  }
  function filesFold(files) {
    if (!files || !files.length) return null;
    return h('details', { class: 'fold' }, h('summary', null, icon('expand_more', 's16 tw'), '바뀌는 파일 ' + files.length + '개'),
      h('ul', { class: 'clist' }, files.map(f => h('li', null, h('span', { class: 'fst ' + f.status, title: ST_NAME[f.status] || f.status }, f.status),
        h('span', { class: 'subj' }, f.path)))));
  }
  function writeTitle(op, arg, pv) {
    const into = pv ? pv.into : curName();
    if (op === 'push') return 'push — ' + shortOf(arg);
    if (op === 'pull') return 'Pull — ' + (into || '(detached)');
    return '머지 — ' + ((pv && pv.fromLabel) || shortOf(arg)) + ' → ' + (into || '(detached)');
  }
  // 머지·Pull 미리보기(요약 §3.3·3.4 「화면」) — 같은 꼴, Pull 은 받을 곳(upstream)이 첫 줄이고 빨리감기면 둔 변경을 알린다
  function mergeModel(d) {
    const pv = d.pv, pull = d.t === 'pull', title = writeTitle(d.t, d.arg, pv);
    const pre = pull && d.fetchNote ? h('details', { class: 'fold', open: true },
      h('summary', null, icon('report_problem', 's16 danger'), '가져오기 실패 — 아래 미리보기는 지금 가진 원격 정보 기준'),
      h('div', { class: 'small' }, d.fetchNote.msg), d.fetchNote.output ? h('pre', { class: 'out' }, d.fetchNote.output) : null) : null;
    if (!pv) return pendingModel(d, title, pre);
    const dirty = pv.dirty || [], conflicts = pv.conflicts || [], overlap = pv.overlap || [], keep = pull && pv.ffAllowedDirty;
    let dirtyDD;
    if (!dirty.length) dirtyDD = noneOk();
    else if (keep && overlap.length) dirtyDD = [icon('report_problem', 'danger'), h('span', { class: 'danger' }, dirty.length + '개 — 빨리감기라 그대로 두고 진행')];
    else if (keep) dirtyDD = [icon('warning', 'warn'), h('span', null, dirty.length + '개 — 빨리감기라 그대로 두고 진행')];
    else dirtyDD = countBad(dirty.length);
    const into = pv.into;
    const body = [pre, regLines(pv), kv([
      pull ? ['받을 곳', [pv.upstream || '없음', h('span', { class: 'muted small' }, '(upstream)')]]
        : ['가져올 것', [pv.fromLabel || shortOf(pv.from), h('span', { class: 'muted small' }, '(' + (noun(pv.fromRef || pv.from) || 'ref') + ')')]],
      ['받을 브랜치', [into || '(detached)', into ? h('span', { class: 'muted small' }, '(현재)') : null]],
      ['방식', methodText(pv)],
      ['들어올 커밋', h('span', { class: 'num' }, pv.commitCount + '개')],
      ['바뀌는 파일', h('span', { class: 'num' }, (pv.files || []).length + '개')],
      ['충돌 예상', conflicts.length ? countBad(conflicts.length) : noneOk()],
      ['커밋 안 한 변경', dirtyDD]]),
      keep ? h('div', { class: 'lines' }, warnLine('커밋 안 한 변경은 들어오는 파일과 겹치지 않으면 그대로 둔다. 겹치면 git 이 아무것도 바꾸지 않고 거부한다.')) : null,
      conflicts.length ? [sect('충돌 날 파일', true), plist(conflicts)] : null,
      overlap.length ? [sect('커밋 안 한 변경과 겹치는 파일(먼저 정리)', true), plist(overlap)] : null,
      dirty.length && !keep ? [sect('먼저 정리할 파일(커밋 안 한 변경)', true), plist(dirty)] : null,
      pv.commits && pv.commits.length ? [sect('들어올 커밋'), clist(pv.commits, pv.commitCount)] : null,
      filesFold(pv.files),
      pv.canMerge ? h('p', { class: 'foot-note' }, pull && pv.fastForward ? '빨리감기만 한다. 실패하면 git 이 아무것도 바꾸지 않는다.'
        : '머지 중 충돌이 나면 자동으로 취소한다(git merge --abort).') : null];
    const why = pv.canMerge ? null : pull ? 'Pull 할 수 없음: ' + (pv.reason || '') : '머지 할 수 없음: ' + (pv.reason || '');
    return { title, body, why, run: pull ? 'Pull' : '머지' };
  }
  // 4xx 만 서버가 실행 전에 거절한 것이다. 0(연결 끊김)·5xx 는 실행이 끝났을 수 있다 — 사외 길은 응답 머리를 30초만 기다려
  // (relayproto.RESP_HEAD_TIMEOUT) 180초까지 도는 push·pull·머지가 끝나기 전에 504 를 돌려준다
  // 안 한 것을 아나 — 4xx, 그리고 다른 PC 로 안 나간 것(`far` 가 있고 「됐는지 모른다」가 아닌 것)
  function refused(code, body) { return code >= 400 && code < 500 || !!(body && body.far && body.far !== 'unsure'); }
  function infoLine(text) { return h('div', { class: 'line li' }, icon('info'), h('div', null, text)); }
  // 다른 PC 로 안 나간 쓰기의 다음 걸음
  function farNext(body) {
    const next = { away: '그 PC 가 다시 이어진 뒤 누른다.', busy: '잠시 뒤 다시 누른다.', refused: '위의 까닭을 고친 뒤 다시 누른다.' }[body && body.far];
    return next ? infoLine('저장소는 그대로다. ' + next) : null;
  }
  // 실행 결과(요약 §3.2~3.4 「결과 글」) — 채운 단추 0개(점검표 8). 409 같은 사전 조건 불일치는 「<동작> 안 함」과 다시 미리보기(판단 17)
  function resultModel(d) {
    const op = OP_NAME[d.op], pv = d.pv || {}, res = d.res || {}, err = d.err, title = writeTitle(d.op, d.arg, d.pv);
    const lines = [], extra = [];
    if (err && !refused(err.code, err.body)) {
      lines.push(badLine(op + ' 결과를 모른다: ' + err.msg + (err.code ? ' (' + err.code + ')' : '')));
      lines.push(h('div', { class: 'line li' }, icon('info'),
        h('div', null, '서버가 끝까지 답하지 않았다 — 실행이 끝났을 수도 있다. 다시 읽은 브랜치와 커밋 로그로 확인한다.')));
      return { title, body: h('div', { class: 'lines' }, lines), btns: [closeBtn(), btn('repv', '다시 미리보기')] };
    }
    if (err) {
      lines.push(badLine(op + ' 안 함: ' + err.msg + (err.code ? ' (' + err.code + ')' : '')), farNext(err.body));
      const dirty = err.body && Array.isArray(err.body.dirty) ? err.body.dirty : [];
      if (dirty.length) extra.push(sect('먼저 정리할 파일(커밋 안 한 변경)', true), plist(dirty));
      const out = err.body && typeof err.body.output === 'string' ? err.body.output : '';
      return { title, body: [h('div', { class: 'lines' }, lines), extra, outFold(out, true)], btns: [closeBtn(), btn('repv', '다시 미리보기')] };
    }
    let open = true;
    if (d.op === 'push') {
      if (res.ok) { lines.push(okLine('push 성공 → ' + (res.pushTo || pv.pushTo || ''))); open = false; }
      else if (res.rejected) lines.push(badLine('push 거절됨 — 원격이 앞서 있다. 가져오기 → 머지 뒤 다시 한다.'));
      else lines.push(badLine('push 실패'));
    } else if (res.ok) {
      lines.push(okLine(op + ' 성공' + (res.fastForward ? '(빨리감기)' : '') + ' — 새 HEAD ' + s8(res.newHead)));
      if (res.timedOut) lines.push(warnLine('시간 제한에 걸려 끝났다 — 머지 뒤 훅이 끝나지 않았을 수 있으니 저장소 상태를 확인한다'));
      open = !!res.timedOut;
    } else {
      const conflicts = res.conflicts || [], overlap = res.overlap || [];
      if (overlap.length) {
        lines.push(badLine('커밋 안 한(또는 추적 안 된) 파일과 겹쳐 git 이 거부했다. 아무것도 바뀌지 않았다.'));
        extra.push(sect('겹친 파일', true), plist(overlap));
      } else if (res.aborted && res.failure === 'conflict') lines.push(badLine('충돌이 나서 자동 취소했다. 작업 트리는 그 전 그대로다.'));
      else if (res.aborted) lines.push(badLine('충돌이 아닌 까닭으로 실패해 자동 취소했다(훅 거부 등). 작업 트리는 그 전 그대로다.'));
      else if (Array.isArray(res.overlap)) lines.push(badLine(op + ' 안 됨 — 진행 중 상태는 남지 않았다. 까닭은 아래 git 출력.'));
      else lines.push(badLine(op + ' 실패 — 자동 취소(git merge --abort)도 실패했다. 저장소 상태를 직접 확인한다.'));
      if (conflicts.length) extra.push(sect('충돌 난 파일', true), plist(conflicts));
    }
    return { title, body: [h('div', { class: 'lines' }, lines), extra, outFold(typeof res.output === 'string' ? res.output : '', open)], btns: [closeBtn()] };
  }
  // 폰 행 시트(판단 10·32) — 길게 누른 트리 행, 또는 커밋 쪽 머리의 more_horiz. 다른 브랜치 push·머지는 여기서
  function rowModel(d) {
    const id = d.id, ro = readonly(), b = ro ? null : id === 'HEAD' ? curFull() : kindOf(id) === 'local' ? id : null;
    const items = [h('li', null, h('button', { 'data-act': 'rowlog', 'data-id': id, 'data-fk': 'row:log' }, icon('commit'), '커밋 보기'))];
    if (b) items.push(h('li', null, h('button', { 'data-act': 'push', 'data-id': b, 'data-fk': 'row:push' }, icon('upload'),
      h('span', { style: 'flex:1;min-width:0' }, 'push', h('span', { class: 'sub' }, shortOf(b) + ' — 미리보기부터')))));
    if (!ro && id !== 'HEAD' && id !== curFull() && String(id).startsWith('refs/'))
      items.push(h('li', null, h('button', { 'data-act': 'merge', 'data-id': id, 'data-fk': 'row:merge' }, icon('merge'),
        h('span', { style: 'flex:1;min-width:0' }, '현재 브랜치(' + (curName() || 'detached') + ')에 머지', h('span', { class: 'sub' }, '미리보기부터')))));
    // 폰 고르기 모드 입구(판단 10) — 이 행을 고른 채로 브랜치 쪽에 돌아가 행 누름이 고름이 된다
    if (b) items.push(h('li', null, h('button', { 'data-act': 'selmode', 'data-id': b, 'data-fk': 'row:sel' }, icon('fast_forward'),
      h('span', { style: 'flex:1;min-width:0' }, '여럿 고르기', h('span', { class: 'sub' }, '선택 업데이트할 로컬 브랜치를 고른다')))));
    if (id !== 'HEAD' && String(id).startsWith('refs/')) {
      const on = S.favs.has(id);
      items.push(h('li', null, h('button', { 'data-act': 'fav', 'data-id': id, 'data-fk': 'row:fav' }, icon('star', on ? 'msr--fill' : ''),
        on ? '즐겨찾기 빼기' : '즐겨찾기 넣기')));
    }
    if (isWork() && kindOf(id) === 'local') {                         // 작업 폴더의 로컬만 — 막힘은 꺼진 단추 + 까닭 한 줄
      const why = delBlock(id);
      items.push(h('li', null, h('button', { 'data-act': 'rowdel', 'data-id': id, 'data-fk': 'row:del', disabled: why || null }, icon('delete_outline'), '브랜치 지우기'),
        why ? h('div', { class: 'why' }, why) : null));
    }
    return { title: id === 'HEAD' ? 'HEAD' : shortOf(id), flush: true, body: h('ul', { class: 'sacts' }, items) };
  }
  // 선택 업데이트 확인 상자(규칙 9) — 보낼 이름 목록, 가려져 빠진 것, 보낼 것이 0이면 실행 단추 없는 안내만
  function nameList(ids) {
    const names = ids.map(shortOf);
    return names.slice(0, 10).join(', ') + (names.length > 10 ? ' …' : '');
  }
  function droppedLine(d) {
    return d.dropped.length ? h('div', { class: 'line li' }, icon('info'), h('div', null, '고른 것 중 화면에 안 보이는 ' + d.dropped.length + '개(' +
      nameList(d.dropped) + ')는 보내지 않는다 — 접힌 묶음이나 필터에 가려 있다.')) : null;
  }
  function updModel(d) {
    if (!d.send.length) {
      return { title: '선택 업데이트', body: h('div', { class: 'lines' },
        h('div', { class: 'line li' }, icon('info'), h('div', null, isPhone()
          ? '먼저 트리에서 로컬 브랜치를 고른다 — 로컬 묶음의 「업데이트할 것 고르기」나 행을 길게 눌러 「여럿 고르기」를 켠다.'
          : '먼저 트리에서 로컬 브랜치를 고른다 — Ctrl·⌘ 나 Shift 를 누른 채 누르거나 Space 로 넣고 뺀다. 보기 메뉴에는 「들어올 것 있는 로컬 모두 고르기」가 있다.')),
        droppedLine(d)), btns: [closeBtn()] };
    }
    const title = '선택 업데이트 — ' + d.send.length + '개';
    if (d.phase === 'running')
      return { title, body: h('div', { class: 'busy' }, icon('hourglass_top'), h('span', null, '원격에서 가져온 뒤 빨리감기 하는 중 — 끝나면 결과가 선다')), btns: [] };
    if (!d.pv) return pendingModel(d, title, null);                  // 불러오는 중이거나 미리보기를 못 읽었다 — 실행 단추 없음
    const rows = d.send.map(id => {
      const l = localInfo(shortOf(id));
      return h('li', null, h('span', { class: 'subj' }, shortOf(id)),
        h('span', { class: 'au' }, l && l.upstream ? l.upstream : 'upstream 없음'), abBadges(l, true));
    });
    const body = [regLines(d.pv),
      h('p', { class: 'lead-p' }, '아래 로컬 브랜치 ' + d.send.length + '개를 원격에서 가져온 뒤 각자의 upstream 으로 빨리감기만 한다. 강제는 없다.'),
      h('ul', { class: 'clist' }, rows),
      h('p', { class: 'small muted' }, '들어올·나갈 수는 지금 아는 값이다. 가져온 뒤 다시 판정한다.'),
      d.dropped.length ? h('div', { class: 'lines' }, droppedLine(d)) : null,
      h('p', { class: 'foot-note' }, '현재 브랜치(' + (curName() || 'detached') + ')는 커밋 안 한 변경과 겹치는 파일이 있으면 건너뛴다. ' +
        '다른 작업 폴더에서 체크아웃된 브랜치는 git 이 거부해 그대로 둔다.')];
    return { title, body, why: d.pv.canUpdate ? null : '선택 업데이트 할 수 없음: ' + (d.pv.reason || ''),
      btns: [closeBtn(), runBtn('업데이트 ' + d.send.length + '개', canRun(d))] };
  }
  // 결과(판단 22) — 상태 = 색 + 아이콘 + 글. 아이콘 이름은 스캐너가 보게 리터럴로
  const UPD_ST = ['updated', 'up-to-date', 'ahead', 'diverged', 'skipped'];
  const UPD_NAME = { updated: '올림', 'up-to-date': '이미 최신', ahead: '앞섬', diverged: '갈라짐', skipped: '건너뜀' };
  const UPD_CLS = { updated: 'upd', 'up-to-date': 'same', ahead: 'ahead', diverged: 'div', skipped: 'skip' };
  function updIcon(st) {
    if (st === 'updated') return icon('check_circle', 's16');
    if (st === 'up-to-date') return icon('remove', 's16');
    if (st === 'ahead') return icon('upload', 's16');
    if (st === 'diverged') return icon('swap_vert', 's16');
    return icon('skip_next', 's16');
  }
  function updLabel(r) {
    if (r.status === 'updated' || r.status === 'ahead') return UPD_NAME[r.status] + ' ' + r.count + '개';
    return UPD_NAME[r.status] || String(r.status || '');
  }
  // 결과 열은 120px — 「올림 1234개」처럼 길면 줄임표, 전체 글은 title
  function updState(r) {
    return h('span', { class: 'rst ' + (UPD_CLS[r.status] || 'skip'), title: updLabel(r) }, updIcon(r.status), h('span', { class: 'ell' }, updLabel(r)));
  }
  function shaCell(r) {
    if (r.status === 'updated') return h('span', { class: 'shas' }, h('span', { class: 'mono', title: r.oldSha }, s8(r.oldSha)),
      icon('arrow_right_alt', 's16 arw'), h('span', { class: 'mono', title: r.newSha }, s8(r.newSha)));
    return h('span', { class: 'mono', title: r.oldSha || null }, s8(r.oldSha) || '—');
  }
  function updResultModel(d) {
    const res = d.res || {}, err = d.err, title0 = '선택 업데이트 — ' + d.send.length + '개';
    if (err && !refused(err.code, err.body)) {
      return { title: title0, body: h('div', { class: 'lines' },
        badLine('선택 업데이트 결과를 모른다: ' + err.msg + (err.code ? ' (' + err.code + ')' : '')),
        h('div', { class: 'line li' }, icon('info'),
          h('div', null, '서버가 끝까지 답하지 않았다 — 빨리감기가 끝났을 수도 있다. 다시 읽은 브랜치로 확인한다.'))),
      btns: [closeBtn(), btn('repv', '다시 미리보기')] };
    }
    if (err) {
      const out = err.body && typeof err.body.output === 'string' ? err.body.output : '';
      return { title: title0, body: [h('div', { class: 'lines' }, badLine('선택 업데이트 안 함: ' + err.msg + (err.code ? ' (' + err.code + ')' : '')), farNext(err.body)),
        outFold(out, true)], btns: [closeBtn(), btn('repv', '다시 미리보기')] };
    }
    const rows = Array.isArray(res.results) ? res.results : [];
    const cnt = {};
    for (const r of rows) cnt[r.status] = (cnt[r.status] || 0) + 1;
    const sum = h('div', { class: 'sumline' }, UPD_ST.filter(st => cnt[st]).map(st =>
      h('span', { class: 'rst ' + UPD_CLS[st] }, updIcon(st), UPD_NAME[st] + ' ', h('b', { class: 'num' }, String(cnt[st])))));
    const list = isPhone()
      ? h('ul', { class: 'rcards' }, rows.map(r => h('li', null,
        h('div', { class: 'top' }, h('b', { class: 'ell' }, r.name), updState(r)),
        h('div', { class: 'small' }, shaCell(r)), r.reason ? h('div', { class: 'small muted' }, r.reason) : null)))
      : h('table', { class: 'rtab' },
        h('thead', null, h('tr', null, h('th', { class: 'c-b' }, '브랜치'), h('th', { class: 'c-s' }, '결과'), h('th', { class: 'c-sha' }, 'sha 옛 · 새'),
          h('th', null, '까닭'))),
        h('tbody', null, rows.map(r => h('tr', null, h('td', { title: r.name }, r.name), h('td', null, updState(r)), h('td', null, shaCell(r)),
          h('td', null, r.reason || '')))));
    const outs = rows.map(r => (r.output ? textFold(r.name + ' — git 출력', r.output) : null));
    return { title: '선택 업데이트 — ' + rows.length + '개 결과', wide: true,
      body: [sum, list, h('p', { class: 'foot-note' }, '빨리감기만 했다(강제 없음). 되돌릴 일이 있으면 옛 sha 를 쓴다.'), outs,
        textFold('가져오기 출력', res.fetchOutput)], btns: [closeBtn()] };
  }
  // 지우기 미리보기(시안 delBody) — 막히면 까닭이 실행 단추 옆에 뜨고 단추는 꺼진다. 지우기는 `git branch -d` 하나뿐이다
  function delModel(d) {
    const pv = d.pv, title = '브랜치 지우기 — ' + shortOf(d.arg);
    if (d.phase === 'running') return { title, body: h('div', { class: 'busy' }, icon('hourglass_top'), h('span', null, '지우는 중 — 끝나면 알림이 선다')), btns: [] };
    if (!pv) return pendingModel(d, title, null);
    const body = [regLines(pv), kv([
      ['브랜치', pv.name],
      ['끝 커밋', h('span', { class: 'mono' }, s8(pv.sha))],
      ['들어 있는 곳', pv.mergedInto ? [icon('check_circle', 'ok'), h('span', null, pv.mergedInto + ' 에 모두 들어 있다')]
        : [icon('report_problem', 'danger'), h('span', { class: 'danger' }, '어디에도 머지 안 됨')]],
      ['upstream', pv.upstream ? [pv.upstream, h('span', { class: 'muted small' }, '(원격 브랜치는 그대로 둔다)')] : h('span', { class: 'muted' }, '없음')]]),
    h('div', { class: 'lines' }, h('div', { class: 'line li' }, icon('info'),
      h('div', null, '머지된 로컬 브랜치만 git branch -d 로 지운다. 지운 뒤 「지운 브랜치」에 이름과 sha 가 남아 되살릴 수 있다.')))];
    return { title, body, why: pv.canDelete ? null : '지울 수 없음: ' + (pv.reason || ''),
      btns: [closeBtn(), btn('run', '지우기', { cls: 'btn dangerb', fk: 'dlgrun', disabled: !pv.canDelete, title: pv.canDelete ? '실행 (Ctrl+Enter)' : null })] };
  }
  // 되살리기 미리보기(시안 restoreBody) — 같은 이름이 생겼거나 커밋이 사라졌으면 막힌다
  function restoreModel(d) {
    const pv = d.pv, title = '되살리기 — ' + d.name;
    if (d.phase === 'running') return { title, body: h('div', { class: 'busy' }, icon('hourglass_top'), h('span', null, '되살리는 중 — 끝나면 알림이 선다')), btns: [] };
    if (!pv) return pendingModel(d, title, null);
    const body = [regLines(pv), kv([['브랜치', d.name], ['sha', h('span', { class: 'mono' }, d.sha)], ['지운 때', h('span', { class: 'num' }, fmtDate(d.at) || '—')]]),
      h('div', { class: 'lines' }, h('div', { class: 'line li' }, icon('info'),
        h('div', null, '이 sha 에 같은 이름으로 로컬 브랜치를 다시 만든다(git branch ' + d.name + ' ' + s8(d.sha) + '). upstream 은 다시 잇지 않는다.')))];
    return { title, body, why: pv.canRestore ? null : '되살릴 수 없음: ' + (pv.reason || ''), btns: [closeBtn(), runBtn('되살리기', !!pv.canRestore)] };
  }
  // 지우기·되살리기가 성공이 아닐 때의 결과 상자 — 409 같은 4xx 는 「안 함」 + 다시 미리보기, 0·5xx 는 결과를 모름, 200 ok:false 는 git 이 거절한 출력
  function tidyResultModel(d) {
    const del = d.op === 'del', label = del ? '지우기' : '되살리기', title = (del ? '브랜치 지우기 — ' : '되살리기 — ') + d.name;
    const err = d.err, res = d.res || {};
    if (err && !refused(err.code, err.body)) {
      return { title, body: h('div', { class: 'lines' }, badLine(label + ' 결과를 모른다: ' + err.msg + (err.code ? ' (' + err.code + ')' : '')),
        h('div', { class: 'line li' }, icon('info'), h('div', null, '서버가 끝까지 답하지 않았다 — 끝났을 수도 있다. 다시 읽은 브랜치와 「지운 브랜치」로 확인한다.'))),
      btns: [closeBtn(), btn('repv', '다시 미리보기')] };
    }
    if (err) {
      const out = err.body && typeof err.body.output === 'string' ? err.body.output : '';
      return { title, body: [h('div', { class: 'lines' }, badLine(label + ' 안 함: ' + err.msg + (err.code ? ' (' + err.code + ')' : '')), farNext(err.body)), outFold(out, true)],
        btns: [closeBtn(), btn('repv', '다시 미리보기')] };
    }
    return { title, body: [h('div', { class: 'lines' }, badLine(label + ' 실패 — git 이 거절했다. 브랜치는 그대로다.')),
      outFold(typeof res.output === 'string' ? res.output : '', true)], btns: [closeBtn()] };
  }
  function unsureModel(d) {
    const u = S.unsure, pc = farPc(), lines = [];
    if (d.again) lines.push(infoLine('방금 누른 것은 하지 않았다. 앞에 시킨 이것부터 가린다.'));
    if (d.bad) lines.push(badLine('아직 못 가렸다: ' + d.bad + '. 이어진 뒤 다시 본다.'));
    if (d.still || u.running) lines.push(warnLine(pc + ' 에서 아직 하는 중이다. 잠시 뒤 다시 본다.'));
    else lines.push(warnLine('됐는지 모른다. ' + pc + ' 의 답을 듣지 못해, 했을 수도 있고 안 했을 수도 있다.', d.msg ? h('div', { class: 'small muted' }, d.msg.replace(u.say + ': ', '').replace(/\.? 됐는지 모른다$/, '')) : null));
    return { title: u.say + ' — 됐는지 모른다', body: [h('div', { class: 'lines' }, lines), kv([['PC', pc], ['무엇', unsureWhat(u)], ['시킨 때', h('span', { class: 'num' }, fmtDate(u.at))]]),
      h('div', { class: 'lines' }, infoLine('「다시 보기」를 누르면 어디까지 했는지 ' + pc + ' 에 묻는다. 가려질 때까지 이 저장소에는 새로 쓰지 않고, 저절로 다시 하지도 않는다.'))],
    btns: [closeBtn(), btn('look', S.looking ? '묻는 중' : '다시 보기', { disabled: S.looking })] };
  }
  function undoneModel(d) {
    return { title: d.u.say + ' — 안 했다', body: [h('div', { class: 'lines' }, infoLine('안 했다: ' + (d.why || '그 PC 가 하지 않았다고 답했다'))),
      kv([['PC', farPc()], ['무엇', unsureWhat(d.u)], ['시킨 때', h('span', { class: 'num' }, fmtDate(d.u.at))]]),
      h('div', { class: 'lines' }, infoLine('쓰기가 다시 열렸다. 필요하면 처음부터 다시 한다.'))], btns: [closeBtn()] };
  }
  function lostModel() {
    const l = S.lost;
    return { title: l.say + ' — 더 알 길이 없다', body: [h('div', { class: 'lines' }, badLine('됐는지 더 알 길이 없다: ' + l.why)),
      kv([['PC', farPc()], ['무엇', unsureWhat(l)], ['시킨 때', h('span', { class: 'num' }, fmtDate(l.at))], ['볼 것', l.hint]]),
      h('div', { class: 'lines' }, infoLine('저절로 다시 하지 않는다. 위의 것을 직접 보고 다시 할지 정한다.'))], btns: [closeBtn()] };
  }
  function dlgModel() {
    const d = S.dlg;
    if (d.t === 'unsure') return unsureModel(d);
    if (d.t === 'undone') return undoneModel(d);
    if (d.t === 'lost') return lostModel();
    if (d.t === 'del') return delModel(d);
    if (d.t === 'restore') return restoreModel(d);
    if (d.t === 'tidyres') return tidyResultModel(d);
    if (d.t === 'view') return { title: '보기 설정', flush: true, body: h('ul', { class: 'sacts' }, viewChecks(true).map(b => h('li', null, b))) };
    if (isWrite(d)) {
      const m = d.t === 'push' ? pushModel(d) : mergeModel(d);
      if (d.phase === 'running')
        return { title: m.title, body: h('div', { class: 'busy' }, icon('hourglass_top'), h('span', null, OP_NAME[d.t] + ' 하는 중 — 끝나면 결과가 선다')), btns: [] };
      if (!m.btns) m.btns = [closeBtn(), runBtn(m.run, canRun(d))];
      return m;
    }
    if (d.t === 'result') return resultModel(d);
    if (d.t === 'upd') return updModel(d);
    if (d.t === 'updres') return updResultModel(d);
    if (d.t === 'row') return rowModel(d);
    if (d.t === 'fetchfail') {
      return { title: d.rejected ? '가져오기 실패' : d.unknown ? '가져오기 결과를 모름' : '가져오기 안 함', body: [h('div', { class: 'lines' },
        badLine(d.msg + (d.code ? ' (' + d.code + ')' : '')), farNext(d.body),
        d.unknown ? h('div', { class: 'line li' }, icon('info'),
          h('div', null, '서버가 끝까지 답하지 않았다 — 가져오기가 끝났을 수도 있다. 다시 읽은 브랜치로 확인한다.')) : null),
      d.output ? h('pre', { class: 'out' }, d.output) : null] };
    }
    if (d.t === 'repos') {
      const grp = g => [h('div', { class: 'sgrp' }, pcMark(g.pc) || g.label, g.lost ? ' ' + g.lost : null),
        h('ul', { class: 'sacts' }, g.rows.filter(r => !r.unknown).map(r => h('li', null,
          h('button', { 'data-act': 'pickrepo', 'data-id': r.key, 'data-fk': 'repo:' + r.key, 'aria-current': String(r.key === S.key) },
            r.key === S.key ? icon('check') : icon('folder_open'),
            h('span', { style: 'flex:1;min-width:0' }, r.name,
              h('span', { class: 'sub' }, r.path + (r.dirty > 0 ? ' · 바뀐 파일 ' + r.dirty : '')))))))];
      return { title: '저장소', flush: true, body: repoGroups().map(grp) };
    }
    const k = (a, b) => [h('dt', null, a), h('dd', null, b)];
    return { title: '이 화면 단축키', body: h('dl', { class: 'keys' },
      h('h4', null, '칸 옮기기'), k('1 · 2 · 3', '트리 · 커밋 표 · 바뀐 파일로'), k('t', '브랜치 필터 칸'), k('.', '현재 브랜치로'),
      h('h4', null, '트리 · 커밋 · 파일'), k('위 · 아래', '옮기며 하나만 고르기'), k('s', '고른 브랜치·태그 즐겨찾기 넣고 빼기'), k('Shift+F10', '행 동작 메뉴(우클릭과 같다)'), k('왼쪽 · 오른쪽', '묶음 접기 · 펼치기'), k('Enter', '다음 칸으로 · 차이 보기'),
      h('h4', null, '여러 개 고르기 — 선택 업데이트할 로컬 브랜치'), k('Ctrl·⌘+누르기', '고름 넣고 빼기'), k('Space', '초점 둔 행을 넣고 빼기'),
      k('Shift+누르기', '기준 행부터 범위로 고르기'), k('Shift+위 · 아래', '고른 범위 넓히기'), k('Ctrl+위 · 아래', '고르지 않고 옮기기'),
      k('c', '현재 브랜치와 비교 켜고 끄기'), k('[ · ]', '차이에서 이전 · 다음 파일'), k('Esc', '닫기 · 차이에서 커밋으로 · 비교 끄기'),
      h('h4', null, '가져오기 · 쓰기 — 쓰기는 모두 미리보기부터'), k('f', '원격 모두에서 가져오기 — 로컬 브랜치는 그대로'),
      k('l', 'Pull — 현재 브랜치를 upstream 에서 받기'), k('p', 'push — 트리에서 고른 로컬 브랜치, 아니면 현재 브랜치'),
      k('m', '머지 — 트리에서 고른 것을 현재 브랜치에'), k('u', '선택 업데이트 — 고른 로컬 브랜치를 각자의 upstream 으로 빨리감기'),
      k('Delete', '브랜치 지우기 — 작업 폴더의 로컬 브랜치, 미리보기부터'), k('Ctrl+Enter', '미리보기 상자에서 실행'),
      h('h4', null, '그 밖'), k('?', '관제소 전체 단축키')) };
  }
  function dlgEl() {
    if (!S.dlg) return null;
    const m = dlgModel(), phone = isPhone(), running = S.dlg.phase === 'running';
    const btns = m.btns || (m.flush ? [] : [closeBtn()]);
    const inner = [
      phone ? h('div', { class: 'grab' }) : null,
      h('div', { class: 'dh' }, h('h2', { id: 'gb-dlgt', tabindex: '-1', 'data-fk': 'dlgt' }, m.title),
        h('button', { class: 'ibtn', 'data-act': 'close', 'data-fk': 'dlgx', 'aria-label': '닫기', title: '닫기 (Esc)', disabled: running }, icon('close'))),
      h('div', { class: 'db', style: m.flush ? 'padding:0' : null }, m.body),
      // 막힌 까닭은 실행 단추 바로 위(폰 시트) · 바로 왼쪽(데스크톱) 한 줄(판단 15)
      btns.length ? h('div', { class: 'df' },
        m.why ? h('div', { class: 'why', role: 'alert' }, icon('report_problem'), h('span', null, m.why)) : h('div', { class: 'why' }),
        h('div', { class: 'bts' }, btns)) : null];
    const box = h('div', { class: phone ? 'sheet' : 'dlg' + (m.wide ? ' wide' : ''), role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'gb-dlgt' }, inner);
    return h('div', { class: phone ? 'sheetwrap' : 'scrim', 'data-act': 'scrim' }, box);
  }
  function trapTab(ev) {
    const box = q('[role=dialog]');
    if (!box) return;
    const f = Array.from(box.querySelectorAll('button:not([disabled]),[href],input,select,[tabindex="0"]'));
    if (!f.length) return;
    const i = f.indexOf(document.activeElement);
    if (ev.shiftKey && i <= 0) { ev.preventDefault(); f[f.length - 1].focus(); }
    else if (!ev.shiftKey && (i === f.length - 1 || i < 0)) { ev.preventDefault(); f[0].focus(); }
  }

  // ── 그리기 ─────────────────────────────────────────
  function emptyPage() {
    if (S.reposErr) return h('div', { class: 'empty' }, h('div', { class: 'lead' }, '저장소 목록을 읽지 못했다'), h('div', null, S.reposErr),
      h('button', { class: 'btn', 'data-act': 'rerepos', 'data-fk': 'rerepos', 'data-keep-label': 'next' }, icon('refresh'), '다시 읽기'));
    if (!S.repos) return h('div', { class: 'busy' }, icon('hourglass_top'), '저장소 목록 불러오는 중');
    if (S.awaits) return h('div', { class: 'busy' }, icon('hourglass_top'), S.awaits + ' 의 저장소 목록 읽는 중');
    const mute = S.repos.filter(r => r.unknown);
    if (!openable().length) return h('div', { class: 'empty' }, h('div', { class: 'lead' }, '고를 저장소가 없다'),
      mute.length ? h('div', null, mute.map(r => r.name + ' — ' + r.unknown).join(' · ')) : null,
      h('div', null, '관제소에 등록한 저장소가 없고, 사이트 설정 [plugins.gitbench] roots 아래에도 git 폴더가 없다.'),
      h('a', { class: 'btn', href: WDB + '/repos', 'data-fk': 'addrepo', 'data-keep-label': 'next' }, icon('add'), '저장소 더하기'));
    return null;
  }
  function sizePanes() {
    const el = q('.gb-panes');
    if (!el) return;
    const top = el.getBoundingClientRect().top + window.scrollY;
    const pad = parseFloat(getComputedStyle(document.body).paddingBottom) || 16;
    root.style.setProperty('--gb-h', Math.max(360, Math.floor(window.innerHeight - top - pad)) + 'px');
  }
  // 초점 둔 입력 칸은 마디째 남긴다(리뷰 Important 1) — 칸을 새 마디로 갈면 한글 조합이 끊겨 자모가 갈라지거나 겹친다.
  // 새 나무에서 같은 data-fk 칸을 찾고, 뿌리에서 그 칸까지의 길 위 상자는 그대로 둔 채 형제만 새것으로 바꾼다. 길의 꼴이 다르면 false.
  function pathTo(el, top) { const out = []; for (let n = el; n && n !== top; n = n.parentNode) out.unshift(n); return out; }
  function syncAttrs(dst, src, skip) {
    for (const a of Array.from(dst.attributes)) if (a.name !== skip && !src.hasAttribute(a.name)) dst.removeAttribute(a.name);
    for (const a of Array.from(src.attributes)) if (a.name !== skip && dst.getAttribute(a.name) !== a.value) dst.setAttribute(a.name, a.value);
  }
  function keepLive(live, frag) {
    const twin = frag.querySelector('input[data-fk="' + cssEsc(live.getAttribute('data-fk')) + '"]');
    if (!twin) return false;
    const op = pathTo(live, root), np = pathTo(twin, frag);
    if (op.length !== np.length || op.some((n, i) => n.tagName !== np[i].tagName)) return false;
    let oBox = root, nBox = frag;
    for (let i = 0; i < op.length; i++) {
      const keep = op[i], nKeep = np[i], kids = Array.from(nBox.childNodes), at = kids.indexOf(nKeep);
      for (const c of Array.from(oBox.childNodes)) if (c !== keep) c.remove();
      for (const c of kids.slice(0, at)) oBox.insertBefore(c, keep);
      for (const c of kids.slice(at + 1)) oBox.appendChild(c);
      syncAttrs(keep, nKeep, i === op.length - 1 ? 'value' : null);   // 칸의 값·조합 중 글은 손대지 않는다
      oBox = keep; nBox = nKeep;
    }
    return true;
  }
  let treeTop = null;
  function render() {
    const scrolls = {};
    qa('[data-scroll]').forEach(el => { scrolls[el.getAttribute('data-scroll')] = el.scrollTop; });
    const ae = document.activeElement;
    const keepFk = ae && root.contains(ae) ? ae.getAttribute('data-fk') : null;
    const caret = ae && ae.tagName === 'INPUT' && root.contains(ae) ? [ae.selectionStart, ae.selectionEnd] : null;
    const fk = S.focusKey || keepFk, moved = !!S.focusKey;
    S.focusKey = null;
    const phone = isPhone();
    root.className = 'gb-app ' + (phone ? 'gb-phone' : 'gb-desk');
    const page = emptyPage() || (phone ? phoneView() : deskView());
    const frag = document.createDocumentFragment();
    add(frag, [page, dlgEl()]);
    const live = ae && ae.tagName === 'INPUT' && root.contains(ae) && keepFk ? ae : null;
    const pageY = !phone && STACK_Q && STACK_Q.matches ? window.scrollY : null;   // 쌓은 꼴은 쪽이 스크롤한다 — 갈아 끼우는 사이 줄어든 자리를 되돌린다
    if (!(live && keepLive(live, frag))) root.replaceChildren(frag);
    if (pageY != null && window.scrollY !== pageY) window.scrollTo(0, pageY);
    // 폰 당겨 다시 읽기는 셸(web/sheet.js)이 맡는다 — 브랜치 쪽이면 다시 읽기 단추(data-ptr-press)를 누르고, 그 밖 쪽·상자에서는 끈다
    if (phone && (S.dlg || topPage() !== 'br')) root.setAttribute('data-no-ptr', ''); else root.removeAttribute('data-no-ptr');
    qa('[data-scroll]').forEach(el => { const v = scrolls[el.getAttribute('data-scroll')]; if (v != null) el.scrollTop = v; });
    if (fk) {
      const el = q('[data-fk="' + cssEsc(fk) + '"]');
      if (el && el !== document.activeElement) {
        el.focus({ preventScroll: true });
        if (moved && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
        if (caret && el.tagName === 'INPUT' && !moved) { try { el.setSelectionRange(caret[0], caret[1]); } catch (e) { /* 꼴이 다른 칸 */ } }
      }
    }
    if (!phone) sizePanes();
    const tr = q('[data-scroll="tree"]');
    treeTop = tr ? tr.scrollTop : null;                              // 다시 그리며 맞춘 자리 — 이 값에서 달라진 스크롤만 사람의 스크롤이다
  }

  // ── 동작 ───────────────────────────────────────────
  function selectRef(id, wait) {
    if (!S.key) return;
    const ref = id === 'HEAD' ? null : id;
    S.primary = id;
    if (ref === S.logRef && (S.log.length || S.logBusy)) return;
    S.logRef = ref; S.cmp = false; S.msgQ = ''; S.auQ = '';
    clearCommit(); clearLog(); S.logBusy = true; seq.log++;
    if (wait) later('log', 150, () => loadLog()); else loadLog();
  }
  function setCmp(on) {
    if (!canCompare() && on) return;
    if (S.cmp === on) return;
    S.cmp = on;
    clearCommit();
    loadLog();
    render();
  }
  function locate() {
    const cf = curFull();
    S.filter = '';
    if (S.view.favOnly) { S.view.favOnly = false; saveView(); }     // 현재 브랜치가 즐겨찾기가 아니면 가려지니 풀고 찾아간다
    S.collapsed.delete('g:local');
    if (cf) {                                                        // 묶음 폴더를 펴 현재 브랜치가 보이게
      const parts = curName().split('/');
      let path = '';
      for (let i = 0; i < parts.length - 1; i++) { path += parts[i] + '/'; S.collapsed.delete('g:local/dir:' + path); }
    }
    const id = cf || 'HEAD';
    selectRef(id);
    S.focusKey = 't:' + id;
    render();
  }
  function openFile(path) {
    S.file = path; S.diff = null; S.diffErr = null;
    if (isPhone()) { if (topPage() !== 'df') goPage('df'); }
    else S.diffMode = true;
    loadDiff();
  }
  function fileStep(d) {
    const { fs, i } = fileIndex(), nx = fs[i + d];
    if (!nx) return;
    openFile(nx.path);
    S.focusKey = 'f:' + nx.path;
    render();
  }
  function undiff() {
    if (!S.diffMode) return;
    S.diffMode = false;
    S.focusKey = S.file ? 'f:' + S.file : null;
    render();
  }
  function focusPane(n) {
    if ((n === 1 || n === 2) && S.diffMode) S.diffMode = false;
    if (n === 1) {
      const ids = visibleRows().filter(r => r.type === 'leaf' || r.type === 'head').map(r => r.id);
      S.focusKey = 't:' + (ids.includes(S.primary) ? S.primary : 'HEAD');
    } else if (n === 2) {
      const sha = S.log.some(c => c.sha === S.commit) ? S.commit : (S.log[0] || {}).sha;
      S.focusKey = sha ? 'c:' + sha : 'mfilt';                      // 커밋이 아직 없으면 그 칸의 거르기 칸으로 — 초점이 칸 안으로는 들어간다
    } else if (n === 3) {
      const fs = (S.det && S.det.files) || [];
      const p = fs.some(f => f.path === S.file) ? S.file : (fs[0] || {}).path;
      if (!p) return;
      S.focusKey = 'f:' + p;
    }
    render();
  }

  // 폰 쌓기 — 쪽마다 주소 기록을 하나 쌓아 휴대폰 뒤로 단추도 한 쪽씩 돌아간다
  function goPage(p) {
    S.scrolls[S.stack.length - 1] = window.scrollY;
    S.stack.push(p);
    try { history.pushState(Object.assign({}, history.state, { gb: S.stack.length }), ''); } catch (e) { /* 기록 없이도 뒤로 단추는 산다 */ }
    S.enterAt = still() ? 0 : Date.now();
    render();
    window.scrollTo(0, 0);
  }
  function back() {
    if (S.stack.length < 2) return;
    if (history.state && history.state.gb === S.stack.length) history.back();
    else popTo(S.stack.length - 1);
  }
  function popTo(n) {
    if (n < 1) n = 1;
    if (n >= S.stack.length) return;
    S.stack.length = n;
    if (topPage() !== 'df') { S.diff = null; S.diffErr = null; }
    render();
    window.scrollTo(0, S.scrolls[n - 1] || 0);
  }
  window.addEventListener('popstate', ev => {
    const want = ev.state && ev.state.gb ? ev.state.gb : 1;
    if (want < S.stack.length) popTo(want);
    if (S.repoPending) { const k = S.repoPending; S.repoPending = null; switchRepo(k); return; }
    // 커밋 쪽에서 「여럿 고르기」 — 쪽 기록을 다 걷은 뒤에 sel 기록을 얹는다
    if (S.selPending && S.stack.length === 1) { const p = S.selPending; S.selPending = null; enterSel(p.id); return; }
    // 고르기 모드에서 기기 뒤로 — sel 기록이 걷혔으니 모드를 끝낸다(쪽은 그대로). 실행 중이 아닌 상자도 닫는다
    if (S.selMode && !(ev.state && ev.state.sel)) {
      S.selMode = false; S.picked = new Set(); S.anchor = null;
      if (S.dlg && S.dlg.phase !== 'running') { S.dlg = null; S.dlgBack = null; }
      render();
    }
  });

  function act(a, el, ev) {
    const id = el && el.getAttribute('data-id');
    if (S.menu && S.menu.kind === 'row' && el && el.closest && el.closest('.gb-menu')) leaveMenu();   // 행 메뉴 항목 — 초점을 그 행으로 돌려 두고 일을 연다
    switch (a) {
      case 'toggle': if (S.collapsed.has(id)) S.collapsed.delete(id); else S.collapsed.add(id); S.focusKey = 't:' + id; break;
      case 'locate': locate(); return;
      case 'cmp': setCmp(el.getAttribute('data-v') === '1'); return;
      case 'clrlog': S.msgQ = ''; S.auQ = ''; loadLog(); break;
      case 'relog': loadLog(); break;
      case 'relogmore': S.logMoreErr = null; loadLog(true); return;
      case 'rerefs': loadRefs(); if (farLine()) loadRepos(true); break;
      case 'redet': S.detErr = null; S.detBusy = true; loadDetail(); break;
      case 'rediff': loadDiff(); break;
      case 'rerepos': loadRepos(true); break;
      case 'refresh': reloadAll(); return;
      case 'fetch': doFetch(); return;
      case 'pull': openWrite('pull'); return;
      case 'push': openWrite('push', id); return;
      case 'merge': openWrite('merge', id); return;
      case 'run': runWrite(); return;
      case 'look': lookUnsure(); return;
      case 'unlost': S.lost = null; S.focusKey = 'refresh'; break;
      case 'repv': {
        const d = S.dlg;
        if (!d) return;
        if (d.t === 'upd' || d.t === 'updres') { openUpdate(); return; }   // 지금 고름과 보이는 행으로 다시 잰다
        if (d.t === 'tidyres') { if (d.op === 'del') openDel(d.arg); else openRestore(d.name, d.sha); return; }
        if (d.t === 'del') { openDel(d.arg); return; }
        if (d.t === 'restore') { openRestore(d.name, d.sha); return; }
        openWrite(d.t === 'result' ? d.op : d.t, d.arg); return;
      }
      case 'upd': openUpdate(); return;
      case 'selmode':                                                  // 폰 고르기 모드 — 이 행을 고른 채 브랜치 쪽으로
        S.dlg = null; S.dlgBack = null;
        if (S.stack.length > 1 && history.state && history.state.gb === S.stack.length) {
          // 커밋 쪽에서 왔으면 쌓인 쪽 기록을 걷고(popstate 가 쌓기를 줄인다) 그 뒤에 sel 기록을 얹는다 — 화면만 줄이면 낡은 gb:2 가 남는다
          S.selPending = { id: id };
          history.go(1 - S.stack.length);
          render(); return;
        }
        S.stack.length = 1;                                            // 기록이 없는 창 — 화면만 첫 쪽으로
        enterSel(id); return;
      case 'selcancel': endSel(false); break;
      case 'selbehind': pickIncoming(); S.menu = null; if (!isPhone()) S.focusKey = 'viewmenu'; break;
      case 'viewmenu': {
        if (S.menu) { S.menu = null; break; }
        const b = el.getBoundingClientRect();
        S.menu = { kind: 'view', x: Math.round(Math.max(8, Math.min(b.left, window.innerWidth - 296))), y: Math.round(b.bottom + 4) };
        S.focusKey = 'menu:grp'; break;
      }
      case 'vgroup': S.view.group = !S.view.group; saveView(); S.focusKey = 'menu:grp'; break;
      case 'vfav': S.view.favOnly = !S.view.favOnly; saveView(); S.focusKey = 'menu:fav'; break;
      case 'favonly': S.view.favOnly = !S.view.favOnly; saveView(); S.focusKey = 'favonly'; break;
      case 'fav': S.dlg = null; S.focusKey = S.dlgBack; S.dlgBack = null; toggleFav(id); break;      // 폰 행 시트 — 닫고 서버 답으로 별을 바꾼다
      case 'expandall': S.collapsed = new Set(); S.menu = null; S.focusKey = 'viewmenu'; break;
      case 'collapseall': S.collapsed = new Set(groupIds(treeGroups(), [])); S.menu = null; S.focusKey = 'viewmenu'; break;
      case 'rowmore': openDlg({ t: 'row', id: id || 'HEAD' }); return;
      case 'viewsheet': openDlg({ t: 'view' }, 'viewsheet'); return;        // 폰 보기 시트 — 데스크톱 보기 메뉴의 체크 칸 둘
      case 'rowdel': openDel(id); return;
      case 'rowrestore': openRestoreRow(id); return;
      case 'rowcmp': pickOnly(id); selectRef(id); S.focusKey = 't:' + id; setCmp(true); return;
      case 'rowlog':
        if (!isPhone()) { pickOnly(id); selectRef(id); focusPane(2); return; }   // 데스크톱 행 메뉴 — Enter 와 같이 커밋 표로
        S.dlg = null; S.focusKey = S.dlgBack; S.dlgBack = null;
        if (!(topPage() === 'log' && S.primary === id)) { selectRef(id); if (isPhone()) { goPage('log'); return; } }
        break;
      case 'undiff': undiff(); return;
      case 'file': fileStep(+el.getAttribute('data-v')); return;
      case 'keys': openDlg({ t: 'keys' }); return;
      case 'repos': openDlg({ t: 'repos' }); return;
      case 'pickrepo':
        S.dlg = null; S.dlgBack = null; S.focusKey = 'repos';
        if (id === S.key) { render(); return; }
        if (S.selMode && endSel(false)) { S.repoPending = id; render(); return; }   // sel 기록을 걷은 뒤(popstate) 바꾼다 — 주소가 옛 기록에 실리지 않게
        switchRepo(id); return;
      case 'back': back(); return;
      case 'scrim': if (ev.target !== el) return; closeDlg(); return;   // 바깥 누름만
      case 'close': closeDlg(); return;
      default: return;
    }
    render();
  }

  // ── 사건 ───────────────────────────────────────────
  let swallow = false;
  root.addEventListener('click', ev => {
    if (swallow) { swallow = false; ev.preventDefault(); ev.stopPropagation(); return; }
    const t = ev.target;
    const actEl = t.closest('[data-act]');
    if (actEl && !actEl.disabled && actEl.tagName !== 'INPUT' && actEl.tagName !== 'SELECT') {
      ev.preventDefault(); act(actEl.getAttribute('data-act'), actEl, ev); return;
    }
    const row = t.closest('[data-row]');
    if (row) {
      const id = row.getAttribute('data-row');
      if (isDel(id)) {                                              // 지운 브랜치 잎 — 누르면 되살리기 미리보기(고르기 모드에서는 고를 것이 아니다)
        if (!(isPhone() && S.selMode)) openRestoreRow(id);
        return;
      }
      if (isPhone()) {
        if (S.selMode) { if (kindOf(id) === 'local') togglePick(id); render(); return; }
        selectRef(id); goPage('log'); return;
      }
      // 데스크톱(판단 9) — Ctrl·⌘ 는 넣고 빼기, Shift 는 범위. 둘 다 커밋 칸(기준 행)은 그대로 둔다
      S.focusKey = 't:' + id;
      if (ev.ctrlKey || ev.metaKey) { togglePick(id); render(); return; }
      if (ev.shiftKey) { rangePick(id); render(); return; }
      pickOnly(id); selectRef(id); render(); return;
    }
    const cr = t.closest('[data-commit]');
    if (cr) {
      const sha = cr.getAttribute('data-commit');
      pickCommit(sha);
      if (isPhone()) { goPage('cm'); return; }
      S.focusKey = 'c:' + sha; render();
      if (STACK_Q && STACK_Q.matches) {                              // 쌓은 꼴(768 미만) — 상세가 화면 아래 밖이면 머리와 몇 줄이 보일 만큼만 내린다
        const dh = q('.gb-det-pane .gb-pbar');
        if (dh) dh.scrollIntoView({ block: 'nearest' });
      }
      return;
    }
    const fr = t.closest('[data-file]');
    if (fr) {
      openFile(fr.getAttribute('data-file'));                       // 폰은 차이 쪽으로 넘기며 그렸다
      if (!isPhone()) { S.focusKey = 'f:' + fr.getAttribute('data-file'); render(); }
    }
  });
  // 보기 메뉴 바깥을 누르면 닫는다(항목·단추는 act 가 닫거나 뒤집는다)
  document.addEventListener('click', ev => {
    if (!S.menu) return;
    const t = ev.target;
    if (t && t.closest && t.closest('.gb-menu, [data-act="viewmenu"]')) return;
    S.menu = null; render();
  });
  // 거르기 칸 — 한글을 조합하는 동안(isComposing)은 아무것도 하지 않고 조합이 끝나면(compositionend) 한 번 거른다
  function onFilter(t) {
    if (t.id === 'gb-tfilt') { S.filter = t.value; render(); }
    else if (t.id === 'gb-mfilt' || t.id === 'gb-afilt') {
      if (t.id === 'gb-mfilt') S.msgQ = t.value; else S.auQ = t.value;
      later('logq', 300, () => { clearCommit(); loadLog(); });       // 서버가 거른다 — 칠 때마다 부르지 않는다
    }
  }
  root.addEventListener('input', ev => { if (!ev.isComposing) onFilter(ev.target); });
  root.addEventListener('compositionend', ev => onFilter(ev.target));
  root.addEventListener('change', ev => {
    const t = ev.target;
    if (t.classList.contains('gb-repo') && t.value !== S.key) { S.focusKey = 'repo'; switchRepo(t.value); }
  });
  // 바닥 가까이 가면 다음 200개 — 데스크톱은 커밋 칸 스크롤, 폰은 문서 스크롤
  document.addEventListener('scroll', ev => {
    const t = ev.target;
    let near = false;
    if (t && t.nodeType === 1 && t.getAttribute('data-scroll') === 'log') near = t.scrollTop + t.clientHeight > t.scrollHeight - 400;
    else if ((t === document || t === document.documentElement) && isPhone() && topPage() === 'log')
      near = window.scrollY + window.innerHeight > document.documentElement.scrollHeight - 400;
    if (near) loadLog(true);
    // 열린 보기 메뉴는 창 기준 자리라 트리가 스크롤되면 단추에서 떨어진다 — 따라가지 않고 닫는다(다시 그리며 맞춘 자리는 빼고)
    if (S.menu && t && t.nodeType === 1 && t.getAttribute('data-scroll') === 'tree' && t.scrollTop !== treeTop) { S.menu = null; render(); }
  }, true);

  // 키 — 창 capture 단계(셸 키 층보다 먼저)에서 받고 처리한 것만 막는다
  function shellBusy() {
    const b = document.body, d = document.documentElement;
    return b.classList.contains('hk-g') || b.classList.contains('hinting') || d.classList.contains('sw-open') || !!document.querySelector('dialog[open]');
  }
  function moveIn(list, cur, d) { const i = list.indexOf(cur); return list[Math.max(0, Math.min(list.length - 1, (i < 0 ? 0 : i) + d))]; }
  // 열린 메뉴(보기·행)의 키 — 위·아래로 항목을 옮기고, Tab 은 메뉴 안에서 돌고(Shift+Tab 은 거꾸로), Esc 는 닫아 연 자리(단추·행)로 돌아간다. 먹었으면 true
  function menuKeys(ev) {
    const items = qa('.gb-menu [role^=menuitem]');
    if (ev.key === 'Escape') {
      ev.preventDefault(); ev.stopPropagation();
      S.focusKey = S.menu.kind === 'row' ? 't:' + S.menu.id : 'viewmenu';
      S.menu = null; render(); return true;
    }
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      ev.preventDefault(); ev.stopPropagation();
      const i = items.indexOf(document.activeElement), n = items.length;
      const nx = items[((i < 0 ? (ev.key === 'ArrowDown' ? -1 : 0) : i) + (ev.key === 'ArrowDown' ? 1 : -1) + n) % n];
      if (nx) nx.focus();
      return true;
    }
    if (ev.key === 'Tab') {                                        // 열린 채 뒤 칸으로 새지 않게
      ev.preventDefault(); ev.stopPropagation();
      const i = items.indexOf(document.activeElement), n = items.length, d = ev.shiftKey ? -1 : 1;
      const nx = items[i < 0 ? (d > 0 ? 0 : n - 1) : (i + d + n) % n];
      if (nx) nx.focus();
      return true;
    }
    return false;
  }
  function onKey(ev) {
    if (ev.defaultPrevented || ev.isComposing) return;
    const t = ev.target, inRoot = t && t.nodeType === 1 && root.contains(t);
    if (S.dlg) {
      if (ev.key === 'Escape') { ev.preventDefault(); closeDlg(); return; }
      if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter') { ev.preventDefault(); ev.stopPropagation(); runWrite(); return; }
      if (ev.key === 'Tab') trapTab(ev);
      else ev.stopPropagation();                                   // 상자 뒤 셸 키(g 이동·/ 검색)가 돌지 않게 — 단추의 Enter·Space 기본 동작은 산다
      return;
    }
    if (S.menu && menuKeys(ev)) return;
    if (isPhone() || shellBusy()) return;
    const typing = t && t.closest && !!t.closest('input,textarea,select,[contenteditable]');
    if (typing) {
      if (inRoot && ev.key === 'ArrowDown' && t.id === 'gb-tfilt') { ev.preventDefault(); focusPane(1); }
      return;                                                     // Esc 는 셸 키 바탕이 들어오기 전 자리로 돌린다
    }
    const k = ev.key, stop = () => { ev.preventDefault(); ev.stopPropagation(); };
    const row = inRoot && !ev.altKey && t.closest('[data-row]');
    if (row) {
      const rows = visibleRows(), ids = rows.map(r => r.id), id = row.getAttribute('data-row'), r = rows.find(x => x.id === id);
      const branchy = x => x && (x.type === 'head' || (x.type === 'leaf' && !isDel(x.id)));   // 지운 브랜치 잎은 고르는 대상도, 커밋을 보는 대상도 아니다
      if (k === 'ArrowDown' || k === 'ArrowUp') {
        // 판단 9 — 그냥은 옮기며 하나만 고르기, Shift 는 기준 행부터 범위 넓히기, Ctrl·⌘ 는 고르지 않고 옮기기
        stop();
        const nx = moveIn(ids, id, k === 'ArrowDown' ? 1 : -1), leaf = branchy(rows.find(x => x.id === nx));
        if (ev.ctrlKey || ev.metaKey) { /* 초점만 옮긴다 */ }
        else if (ev.shiftKey) { if (!ids.includes(S.anchor)) S.anchor = id; if (leaf) rangePick(nx); }
        else if (leaf) { pickOnly(nx); selectRef(nx, true); }
        S.focusKey = 't:' + nx; render(); return;
      }
      if (k === ' ' && !ev.ctrlKey && !ev.metaKey && branchy(r)) { stop(); togglePick(id); S.focusKey = 't:' + id; render(); return; }
    }
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (row) {
      const rows = visibleRows(), id = row.getAttribute('data-row'), r = rows.find(x => x.id === id);
      const branchy = x => x && (x.type === 'head' || (x.type === 'leaf' && !isDel(x.id)));
      if ((k === 'F10' && ev.shiftKey) || k === 'ContextMenu') {      // 행 동작 메뉴 — 우클릭과 같다. 묶음·폴더 행은 메뉴가 없다
        if (r && (r.type === 'head' || r.type === 'leaf')) {
          stop();
          if (!isDel(id) && !S.picked.has(id)) { pickOnly(id); selectRef(id); }
          const b = row.getBoundingClientRect();
          openRowMenu(id, b.left + 24, b.bottom);
        }
        return;
      }
      if (isDel(id) && k === 'Enter') { stop(); openRestoreRow(id); return; }
      if ((k === 'ArrowRight' || k === 'ArrowLeft') && r && !branchy(r) && r.type !== 'leaf') {
        stop();
        if (k === 'ArrowRight') S.collapsed.delete(id); else S.collapsed.add(id);
        S.focusKey = 't:' + id; render(); return;
      }
      if (k === 'Enter') {
        stop();
        if (branchy(r)) { selectRef(id); focusPane(2); }
        else { if (S.collapsed.has(id)) S.collapsed.delete(id); else S.collapsed.add(id); S.focusKey = 't:' + id; render(); }
        return;
      }
    }
    const cr = inRoot && t.closest('[data-commit]');
    if (cr && (k === 'ArrowDown' || k === 'ArrowUp')) {
      stop();
      const nx = moveIn(S.log.map(c => c.sha), cr.getAttribute('data-commit'), k === 'ArrowDown' ? 1 : -1);
      pickCommit(nx, true); S.focusKey = 'c:' + nx; render();
      if (S.log.length && nx === S.log[S.log.length - 1].sha) loadLog(true);
      return;
    }
    if (cr && k === 'Enter') { stop(); focusPane(3); return; }
    const fr = inRoot && t.closest('[data-file]');
    if (fr && (k === 'ArrowDown' || k === 'ArrowUp')) {
      stop();
      const fs = ((S.det && S.det.files) || []).map(f => f.path);
      const nx = moveIn(fs, fr.getAttribute('data-file'), k === 'ArrowDown' ? 1 : -1);
      if (S.diffMode) openFile(nx);
      S.focusKey = 'f:' + nx; render(); return;
    }
    if (fr && k === 'Enter') { stop(); openFile(fr.getAttribute('data-file')); S.focusKey = 'f:' + fr.getAttribute('data-file'); render(); return; }
    if (k === 'Escape') {
      if (S.diffMode) { stop(); undiff(); return; }
      if (S.cmp) { stop(); setCmp(false); return; }
      return;
    }
    if (S.diffMode && (k === '[' || k === ']')) { stop(); fileStep(k === ']' ? 1 : -1); return; }
    // Delete — 작업 폴더의 로컬 기준 행을 지우는 미리보기. 글자 키가 아니라 단축키를 끈 사람에게도 열려 있다. 등록 저장소에서는 받지 않는다
    // 초점 둔 트리 행이 있으면 그 행이 대상이다 — 지운 브랜치 잎 위에서 다른 브랜치(기준 행)의 미리보기가 열리지 않게
    if (k === 'Delete' && isWork()) {
      stop();
      const tid = row ? row.getAttribute('data-row') : S.primary;
      if (kindOf(tid) === 'local') openDel(tid); else note(NO_DEL);
      return;
    }
    // 글자 하나 키 — 단축키를 끈 사람에게는 쓰지 않는다(셸 키 층이 실리면 html.hkon)
    if (!document.documentElement.classList.contains('hkon')) return;
    const map = {
      1: () => focusPane(1), 2: () => focusPane(2), 3: () => focusPane(3),
      t: () => { if (S.diffMode) undiff(); const f = q('#gb-tfilt'); if (f) f.focus(); },
      f: () => doFetch(),
      l: () => openWrite('pull'),
      // 대상이 없으면 셸의 p·m 을 가린 채 아무 일도 안 한 것으로 남기지 않는다 — 상태 줄에 까닭 한 줄
      p: () => { const b = pushTarget(); if (b) openWrite('push', b); else note(NO_PUSH); },
      m: () => { const f = mergeFrom(); if (f) openWrite('merge', f); else note(NO_MERGE); },
      u: () => openUpdate(),                                         // 보낼 것이 없으면 상자가 고르는 법을 알린다(규칙 9)
      c: () => { if (canCompare()) setCmp(!S.cmp); },
      s: () => { if (S.primary !== 'HEAD' && String(S.primary).startsWith('refs/')) toggleFav(S.primary); else note(NO_FAV); },
      '.': () => { if (S.diffMode) S.diffMode = false; locate(); },
    };
    // 글자는 물리 자리로 읽는다 — 한글 자판에서도 같은 키다(이슈 #20292). 흘린 `ㅔ` 를 키 층이 `p`(화면 보내기)로 받지 않게. Shift 글자는 맵에 없다
    const K0 = window._kb0, kc = ev.shiftKey ? k : (K0 && K0.ch ? K0.ch(ev) : k);
    const fn = map[kc];
    if (fn) { stop(); if (!('flpmu'.includes(kc) && barred())) fn(); }     // 쓰기 다섯은 대상이 있나보다 쓸 수 있나가 먼저다
  }
  window.addEventListener('keydown', onKey, true);

  // 폰 밀어 뒤로(판단 12) — 커밋·상세·차이 쪽에서 오른쪽으로. 왼쪽 가장자리 20px 는 셸(메뉴 시트) 몫이라 비운다
  let G = null;
  root.addEventListener('pointerdown', ev => {
    if (!isPhone() || S.stack.length < 2 || S.dlg || ev.button > 0 || !ev.isPrimary) return;
    if (ev.clientX <= FEEL.edge || (ev.target.closest && ev.target.closest('input,select,textarea'))) return;
    const pg = q('.gb-mpage');
    if (pg) G = { x: ev.clientX, y: ev.clientY, pg, mode: null, pts: [[performance.now(), ev.clientX]] };
  });
  root.addEventListener('pointermove', ev => {
    if (!G) return;
    const dx = ev.clientX - G.x, dy = ev.clientY - G.y;
    G.pts.push([performance.now(), ev.clientX]);
    if (G.pts.length > 6) G.pts.shift();
    if (!G.mode) {
      if (Math.abs(dx) < FEEL.slop && Math.abs(dy) < FEEL.slop) return;
      G.mode = Math.abs(dx) > Math.abs(dy) && dx > 0 ? 'back' : 'scroll';
      if (G.mode === 'scroll') { G = null; return; }
    }
    G.pg.style.transition = 'none';
    G.pg.style.transform = 'translateX(' + Math.max(0, dx) + 'px)';
  });
  function swipeEnd(ev, cancel) {
    if (!G) return;
    const g = G; G = null;
    if (g.mode !== 'back') return;
    const dx = ev.clientX - g.x, now = performance.now();
    const pts = g.pts.filter(p => now - p[0] < 120);
    const v = pts.length > 1 ? (pts[pts.length - 1][1] - pts[0][1]) / Math.max(1, pts[pts.length - 1][0] - pts[0][0]) * 1000 : 0;
    const go = !cancel && (dx > g.pg.clientWidth * FEEL.commit || (v > FEEL.fling && dx > FEEL.flingMin));
    const dur = still() ? 0 : FEEL.trans;
    g.pg.style.transition = 'transform ' + dur + 'ms var(--ease-std)';
    g.pg.style.transform = go ? 'translateX(100%)' : '';
    swallow = true;
    setTimeout(() => { swallow = false; }, 80);
    if (go) setTimeout(back, dur);
  }
  root.addEventListener('pointerup', ev => swipeEnd(ev, false));
  // 브라우저가 가져간 손짓은 넘기지 않고 제자리로 — 저장이 없는 취소 처리기라는 이름으로 건다(그물 test_issue149.TestNoScreenSlipsBack,
  // 화살표 함수는 그 그물이 못 본다)
  function cancel(ev) { holdOff(); swipeEnd(ev, true); }
  root.addEventListener('pointercancel', cancel);

  // 폰 길게 누르기(판단 10·32) — 트리의 브랜치 행을 누르고 있으면 그 행의 시트. 움직이면 풀고, 손을 뗀 뒤 따라오는 누름은 삼킨다
  let HOLD = null;
  function holdOff() { if (HOLD) { clearTimeout(HOLD.t); HOLD = null; } }
  root.addEventListener('pointerdown', ev => {
    holdOff();
    if (!isPhone() || S.dlg || S.selMode || ev.button > 0 || !ev.isPrimary) return;   // 고르기 중에는 누름이 고름이다
    const row = ev.target.closest && ev.target.closest('[data-row]');
    if (!row || row.getAttribute('data-act') === 'toggle' || isDel(row.getAttribute('data-row'))) return;   // 지운 브랜치 잎은 누름 하나가 되살리기 미리보기다
    const id = row.getAttribute('data-row');
    const hold = { x: ev.clientX, y: ev.clientY, fired: false };
    hold.t = setTimeout(() => { if (HOLD !== hold) return; hold.fired = true; openDlg({ t: 'row', id }, 't:' + id); }, FEEL.hold);
    HOLD = hold;
  });
  root.addEventListener('pointermove', ev => {
    if (HOLD && !HOLD.fired && (Math.abs(ev.clientX - HOLD.x) > FEEL.slop || Math.abs(ev.clientY - HOLD.y) > FEEL.slop)) holdOff();
  });
  root.addEventListener('pointerup', () => {
    if (HOLD && HOLD.fired) { swallow = true; setTimeout(() => { swallow = false; }, 80); }
    holdOff();
  });
  // 데스크톱 우클릭 — 트리 행 자리 메뉴. 아직 안 고른 행이면 그 행 하나를 먼저 고른다(고른 여럿 위에서는 고름을 그대로 둔다). 묶음·폴더 행은 브라우저 메뉴 그대로
  root.addEventListener('contextmenu', ev => {
    const row = ev.target.closest && ev.target.closest('[data-row]');
    if (!row) return;
    if (isPhone()) { ev.preventDefault(); return; }
    const id = row.getAttribute('data-row');
    if (!(id === 'HEAD' || String(id).startsWith('refs/') || isDel(id))) return;
    ev.preventDefault();
    if (!isDel(id) && !S.picked.has(id)) { pickOnly(id); selectRef(id); }
    openRowMenu(id, ev.clientX, ev.clientY);
  });

  // 기기 판정이 바뀌면(창 크기·회전) 다시 그린다. 데스크톱이 되면 쌓기는 첫 쪽으로
  if (PHONE_Q) {
    const onChange = () => { if (!isPhone()) { S.stack = ['br']; if (S.selMode) endSel(true); } else S.menu = null; render(); };
    if (PHONE_Q.addEventListener) PHONE_Q.addEventListener('change', onChange); else if (PHONE_Q.addListener) PHONE_Q.addListener(onChange);
  }
  window.addEventListener('resize', () => {
    if (S.menu) { S.menu = null; render(); return; }                // 창 기준 자리가 어긋난다 — 닫는다(render 가 칸 크기도 다시 잰다)
    if (!isPhone()) sizePanes();
  });
  // 「가져온 지 N분」(판단 29)은 글만 새로 쓴다 — 다시 그리면 펼친 것·초점이 흔들린다
  setInterval(() => {
    if (statusStale(S.status)) { S.status = null; render(); return; }
    qa('[data-ago]').forEach(el => { el.textContent = agoText(S.refs); });
  }, 30000);

  try { history.replaceState(Object.assign({}, history.state, { gb: 1 }), ''); } catch (e) { /* 기록 없이도 선다 */ }
  render();
  loadRepos(false);
})();
