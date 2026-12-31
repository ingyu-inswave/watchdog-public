(function(){
  /* 음성 메시지 — 녹음 줄, 기기 보관, 올리기, 받아쓰는 말풍선(이슈 #20347). `talkview` 페이지가 받아쓰기를 쓸 수 있을 때만(뿌리 `data-voice=1`)
     `TALKSCHED_JS` 뒤에 인라인으로 싣는다. 이 앞부분은 DOM 을 모르는 순수 판단(시간 글·소리 막대·늦어짐·오류 글·기기 보관 규칙)이고
     `window.WDTalkRec` 로 내놓는다(시험: tests/test_talkrec_js.py). 서버 계약은 docs/console-screens.md 「음성 메시지 — 받아쓰기 길」, 마크업 약속은
     plans/2026-12-29-voice-ui-20347-plan.md 「서버와 브라우저의 약속」, 정본은 specs/2026-12-11-20253-pan5-mockups/decisions.md 판단 9~27·42~46·50·53·55·60·63. */
  if (typeof window === 'undefined' || window.WDTalkRec) return;

  var MAX_S = 120, WARN_S = 105;                       /* 녹음 상한과 「n초 남음」을 시작하는 때(판단 23) */
  var KEEP_MS = 24 * 3600 * 1000, KEEP_N = 3;          /* 기기에 두는 녹음(판단 46) */
  var UNDO_MS = 10000, GUARD_MS = 400;                 /* 되돌리기 유예(공용 `esqFeel.K.undo` 가 있으면 그것) · 줄이 바뀐 직후의 누름을 버리는 동안 */
  var UP_MS = 120000, LINGER_MS = 30000, SEAL_MS = 2000, STORE_MS = 3000;
  var LAY_MS = 2000, LIVE_MS = 5000;                   /* 녹음하는 동안 기기에 적는 간격 · 적은 지 이만큼 안이면 다른 창이 녹음하는 중이다 */
  function K(){ return window.esqFeel.K; }              /* 마이크를 누르고 있기(이슈 #20870)의 손맛 값 — `hold`·`slop`·`micShow`·`micOut`·`micLock`(web/feel.js) */
  var MIME = 'audio/webm;codecs=opus', BPS = 32000;
  var DB = [-50, -40, -30, -20];                       /* 소리 막대 네 칸이 켜지는 크기(dBFS) */
  var T = {
    asking: '마이크를 여는 중', rec: '녹음 중', cut: '녹음이 섰다',
    deleted: '녹음을 지웠다', gone: '이미 지웠다', busy: '녹음 중에는 되돌릴 수 없다', taken: '녹음을 보내거나 지운 뒤에 볼 수 있다', other: '다른 창에서 이미 보냈거나 지운 녹음이다', deleted2: '다른 화면에서 지웠거나 글 칸으로 가져간 녹음이라 다시 올리지 않았다',
    hidden: '화면이 꺼져 녹음을 시작하지 못했다',
    up: '올리는 중 · 올라갈 때까지 앱을 열어 둔다', okSend: '받아쓰는 중 · 앱을 닫아도 보낸다', okEdit: '받아쓰는 중 · 다 되면 글 칸에 넣는다',
    net: '올리지 못했다 — 망이 닿거나 대화 화면을 다시 열면 올린다', netMem: '올리지 못했다 — 망이 닿으면 올린다 · 이 화면을 닫으면 사라진다',
    refused: '올리지 못했다 — ', lost: '관제소에 닿지 않았다', dropLost: '지우지 못했다 — 관제소에 닿지 않았다', late: '그새 바뀌었다 — 화면을 다시 그렸다',
    out: '밀어서 취소', outNow: '떼면 취소',
    dropLate: '지우기 전에 관제소가 이미 받아썼다 — 흐름에서 지운다', sent: '보냈다'
  };
  var WHY = {off: '화면 꺼짐', left: '화면을 떠났다', cap: '상한 2:00', mic: '마이크가 끊겼다', '': ''};

  /* 초 → 「0:37」 */
  function clock(s){ s = Math.max(0, Math.floor(+s || 0)); var r = s % 60; return Math.floor(s / 60) + ':' + (r < 10 ? '0' : '') + r; }
  /* 녹음한 ms → 서버에 보낼 초(1~120) */
  function secs(ms){ return Math.max(1, Math.min(MAX_S, Math.round((+ms || 0) / 1000))); }
  /* 녹음 중 둘째 줄(판단 63) — 105초부터 「n초 남음」 */
  function timeLine(s){
    return s >= WARN_S ? {t: Math.max(0, Math.ceil(MAX_S - s)) + '초 남음', warn: true} : {t: clock(s) + ' / ' + clock(MAX_S), warn: false};
  }
  /* 선 녹음의 둘째 줄 — 상한은 길이를 되풀이하지 않는다 */
  function cutLine(why, dur){ return why === 'cap' ? WHY.cap : (WHY[why] ? WHY[why] + ' · ' : '') + clock(dur); }
  /* 소리 크기(RMS 0~1) → 켤 칸 수 0~4 */
  function bars(rms){ return rms > 0 ? cells(loud(rms)) : 0; }
  function cells(db){ return db === null ? 0 : DB.filter(function(x){ return db >= x; }).length; }
  /* 소리 크기(RMS) → dBFS. 소리가 없으면 -100, 재지 못했으면 null */
  function loud(rms){ return typeof rms !== 'number' ? null : rms > 0 ? Math.max(-100, 20 * Math.log(rms) / Math.LN10) : -100; }
  /* 받아쓰기가 예상의 두 배를 넘겼나 → 갈아 낄 글(아니면 빈 글). `at` 은 시작(ms), `eta` 는 예상 초(판단 45) */
  function lateText(now, at, eta, then){
    var s = (now - at) / 1000;
    if (!(eta > 0) || !(at > 0) || s <= eta * 2) return '';
    return '늦어진다 · ' + clock(s) + ' 지남 · 관제소가 바쁘다 · ' + (then === 'edit' ? '다 되면 글 칸에 넣는다' : '다 되면 보낸다');
  }
  /* getUserMedia 오류 이름 → 갈래 */
  function micKind(name){
    if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError') return 'deny';
    if (name === 'NotReadableError' || name === 'TrackStartError' || name === 'AbortError') return 'busy';
    if (name === 'NotFoundError' || name === 'DevicesNotFoundError' || name === 'OverconstrainedError') return 'none';
    return 'start';
  }
  /* 오류 줄 {b 굵은 첫 줄, s 둘째 줄, act, name 단추} — `o` = {phone, iids: 못 올린 녹음이 있는 다른 이슈 번호들} */
  function errText(kind, o){
    o = o || {};
    var kb = ' 키보드의 마이크로도 받아쓸 수 있다.';
    if (kind === 'deny') return {b: '마이크를 쓸 수 없다', act: 'retry', name: '다시 시도',
      s: (o.phone ? '이 앱의 마이크 권한이 꺼져 있다. 설정 > 애플리케이션 > 관제소 > 권한 > 마이크에서 켠다.'
                  : '이 사이트의 마이크 권한이 꺼져 있다. 주소 줄 왼쪽 사이트 정보 > 마이크에서 켠다.') + kb};
    if (kind === 'busy') return {b: '다른 앱이 마이크를 쓰고 있다', s: '그 앱을 닫고 다시 누른다.' + (o.app ? ' 그래도 안 되면 관제소 앱을 새 버전으로 바꾼다.' : ''), act: 'retry', name: '다시 시도'};
    if (kind === 'none') return {b: '마이크가 없다', s: '마이크를 잇고 다시 누른다.', act: 'retry', name: '다시 시도'};
    if (kind === 'full') return {b: '보내기 전 글이 50통이라 더 녹음할 수 없다', s: '하나를 보내거나 지우면 녹음할 수 있다', act: 'pre', name: '보내기 전 보기'};
    if (kind === 'many') return {b: '기기에 못 올린 녹음이 3개다', act: 'push', name: '지금 다시',
      s: '올라가면 녹음할 수 있다.' + (o.iids && o.iids.length ? ' 다른 대화에도 있다: ' + o.iids.map(function(n){ return '#' + n; }).join(' · ') : '')};
    if (kind === 'empty') return {b: '녹음된 소리가 없다', s: '보낸 것이 없다. 다시 녹음한다.', act: 'retry', name: '다시 시도'};
    return {b: '녹음을 시작하지 못했다', s: '이 브라우저가 녹음을 열지 못했다.', act: 'retry', name: '다시 시도'};
  }
  /* 기기의 녹음을 가른다 — `old` 24시간이 지난 것(지운다), `keep` 나머지 */
  function sift(recs, now){
    var out = {old: [], keep: []};
    (recs || []).forEach(function(r){ (now - (r.at || 0) > KEEP_MS ? out.old : out.keep).push(r); });
    return out;
  }
  /* 못 올린 녹음인가 — 지운 것과 아직 보내기를 안 누른 선 녹음은 세지 않는다 */
  function waiting(r){ return !!r && !r.gone && !r.held; }
  /* 저절로 다시 올려도 되는 때까지의 기다림(ms) — 잇단 실패마다 두 배, 끝은 5분 */
  function backoff(n){ return Math.min(300000, 5000 * Math.pow(2, Math.max(0, n - 1))); }
  /* 지금 누른 키가 뜻하는 것 — `on` 은 녹음 줄이 섰나 → start · edit · send · del · 빈 글 */
  function keyOf(e, on){
    var ctl = !!(e.ctrlKey || e.metaKey);
    if (e.altKey && !ctl && !e.shiftKey && e.code === 'KeyV') return on ? 'edit' : 'start';
    if (!on || e.altKey || e.shiftKey) return '';
    if (ctl) return e.key === 'Enter' ? 'send' : '';
    return e.key === 'Escape' ? 'del' : '';
  }
  /* 마이크에서 손을 뗐다(이슈 #20870) → `toss` 버린다 · `send` 보낸다 · `show` 손 떼고 녹음하는 녹음 줄로. `held` 누른 ms, `rec` 녹음된 ms(아직 안 열렸으면 음수),
     `out` 취소 자리까지 밀었다. 짧게 눌렀거나 녹음이 막 열린 참이면 보내지 않는다 — 빈 소리가 나간다 */
  function letUp(held, rec, out){ return out ? 'toss' : held >= K().hold && rec >= K().hold ? 'send' : 'show'; }
  /* 누른 자리에서 움직인 거리 → `out` 떼면 취소 · `lock` 잠근다 · 빈 글 */
  function drift(dx, dy){ return dx <= -K().micOut ? 'out' : dy <= -K().micLock && -dy > Math.abs(dx) ? 'lock' : ''; }
  window.WDTalkRec = {T: T, MAX_S: MAX_S, KEEP_MS: KEEP_MS, KEEP_N: KEEP_N, clock: clock, secs: secs, timeLine: timeLine, cutLine: cutLine, bars: bars, loud: loud,
                      lateText: lateText, micKind: micKind, errText: errText, sift: sift, waiting: waiting, backoff: backoff, keyOf: keyOf, letUp: letUp, drift: drift, bind: bind};

  /* ── 화면에 붙이기 ───────────────────────────────────────────────────────────────────────────────────────── */
  function q1(el, s){ return el && typeof el.querySelector === 'function' ? el.querySelector(s) : null; }
  function qa(el, s){ return el && typeof el.querySelectorAll === 'function' ? Array.prototype.slice.call(el.querySelectorAll(s)) : []; }
  function attr(el, k){ return (el && el.getAttribute(k)) || ''; }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function setText(el, t){ if (el && el.textContent !== t) el.textContent = t; }
  function base(){ return window.WD_BASE || ''; }
  function feel(){ return window.esqFeel || null; }
  function undoMs(){ var f = feel(); return f && f.K && f.K.undo ? f.K.undo : UNDO_MS; }
  function coarse(){ try { return !!(window.matchMedia && window.matchMedia('(pointer:coarse)').matches); } catch (x) { return false; } }
  /* 관제소 앱의 웹뷰인가 — 옛 앱은 마이크를 못 열고 「다른 앱이 쓰고 있다」와 같은 까닭을 준다(#20347) */
  function narrow(){ try { return !!(window.matchMedia && window.matchMedia('(max-width:767px)').matches); } catch (x) { return false; } }
  function inApp(){ var c = document.documentElement && document.documentElement.classList; return !!(c && c.contains && c.contains('wd-app')); }
  function dark(){ return document.visibilityState === 'hidden'; }
  function newOnce(){
    var a = new Uint8Array(16), s = '';
    window.crypto.getRandomValues(a);
    for (var i = 0; i < a.length; i++) s += (a[i] < 16 ? '0' : '') + a[i].toString(16);
    return s;
  }

  /* 기기 보관소(IndexedDB) — 열쇠 `once` → {once, iid, sid, dur, then, at, blob, held 선 채 남은 녹음(도는 동안에도 적는다 — `live` 적은 때), why, tried 올려 봤다, gone 지웠다, undone 지웠다
     되돌렸다}. 모두 약속이고, 못 쓰거나 3초 안에 답이 없으면 진다(부르는 쪽은 메모리로 돈다). `change` 는 읽고 쓰기가 한 거래라 두 탭이 겨뤄도
     서로의 표시를 덮지 않는다: `f(지금 값)` 이 돌려준 것을 쓰고(없으면 안 쓴다) 앞 값을 돌려준다 */
  function store(name){
    var db = null;
    function open(){
      if (!db) {
        db = new Promise(function(ok, no){
          if (!window.indexedDB) { no(new Error('no idb')); return; }
          var rq = window.indexedDB.open(name, 1);
          rq.onupgradeneeded = function(){ rq.result.createObjectStore('rec'); };
          rq.onsuccess = function(){ rq.result.onversionchange = function(){ rq.result.close(); db = null; }; ok(rq.result); };
          rq.onerror = rq.onblocked = function(){ no(rq.error || new Error('idb')); };
        });
        db.catch(function(){ db = null; });
      }
      return db;
    }
    function run(mode, f){
      return new Promise(function(ok, no){
        var t = setTimeout(function(){ no(new Error('idb timeout')); }, STORE_MS), out = {v: undefined};
        function bad(e){ clearTimeout(t); no(e); }
        open().then(function(d){
          var tx = d.transaction('rec', mode);
          tx.oncomplete = function(){ clearTimeout(t); ok(out.v); };
          tx.onerror = tx.onabort = function(){ bad(tx.error || new Error('idb')); };
          f(tx.objectStore('rec'), out);
        }).catch(bad);
      });
    }
    return {
      all: function(){ return run('readonly', function(s, out){ var q = s.getAll(); q.onsuccess = function(){ out.v = q.result || []; }; }); },
      put: function(r){ return run('readwrite', function(s){ s.put(r, r.once); }); },
      del: function(k){ return run('readwrite', function(s){ s['delete'](k); }); },
      change: function(k, f){ return run('readwrite', function(s, out){
        var q = s.get(k);
        q.onsuccess = function(){ out.v = q.result; var n = f(q.result); if (n) s.put(n, k); };
      }); }
    };
  }
  /* 같은 녹음을 두 탭이 함께 올리지 않는다 — 뒤 탭은 앞 탭이 끝난 뒤 기기를 다시 보고 그만둔다. 잠금이 없는 브라우저는 서버의 `once` 가 막는다 */
  function alone(once, fn){
    var L = navigator.locks, ran = false;
    if (!L || !L.request) return fn();
    return L.request('watchdog-voice:' + once, function(){ ran = true; return fn(); }).catch(function(e){ if (!ran) return fn(); throw e; });
  }

  /* 대화 면 하나. S — cur 지금 녹음(하나) · trash 지운 직후의 녹음 · open 소리가 굳기를 기다리는 보내기 수 · rows 올리는 녹음 {once: 행} · tomb 지운 녹음의
     열쇠 · hid 숨긴 흐름 말풍선 · past 늦어서 못 지운 행 · later 10초 뒤 지울 실패 행 · held 다시 열었을 때 남아 있던 선 녹음 · look 다른 창의
     녹음이 끝났나 다시 볼 시계 */
  function bind(root){
    if (!root || root.tkRec || !root.scApi || attr(root, 'data-voice') !== '1') return;
    var api = root.scApi, iid = attr(root, 'data-iid');
    var vrec = q1(root, '.tk-vrec'), verr = q1(root, '.tk-verr'), vrule = q1(root, '.tk-vrule'), vpend = q1(root, '.tk-vpend');
    if (!vrec || !verr || !vpend) return;
    var box = store('watchdog-voice' + base());
    var S = {cap: capable(), mic: true, cur: null, trash: null, open: 0, rows: {}, tomb: {}, hid: {}, past: {}, later: {}, held: [], seen: {}, busy: {}, going: {}, lost: {},
             openAt: 0, eat: 0, key: '', err: '', link: false, lateT: 0, pulling: false};
    /* `busy` — 내 글 오가기와 찾기가 서기 전에 묻는다. 녹음 줄이 서 있으면 까닭을 말하고 참. `open` 은 녹음 줄 없이 녹음하기다(아래) */
    root.tkRec = {start: start, open: open, usable: usable, others: others, covered: covered, state: S, busy: function(){
      var v = talking();
      if (v && !S.cur) { v.end('mode'); return false; }                       /* 음성 대화는 새 모드에 자리를 내준다(판단 50) — 듣는 중이면 말을 잃지 않게 막는다 */
      if (S.cur) note(T.taken);
      return !!S.cur;
    }};
    /* 켜져 있는 음성 대화(`web/talkvoice.js`, 이슈 #20349) — 그동안 녹음 시작은 모두 「말하기」다 */
    function talking(){ var v = root.tkVoice; return v && v.on() ? v : null; }

    function capable(){
      try {
        return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder && window.MediaRecorder.isTypeSupported(MIME));
      } catch (x) { return false; }
    }
    function frag(){ return q1(api.body, '.sc-frag'); }
    function usable(){ return S.cap && S.mic && !!api.write() && !attr(frag(), 'data-card') && !attr(frag(), 'data-nowhen'); }
    function tok(){ var t = q1(root, 'form.sc-form input[name=token]'); return t ? t.value : ''; }
    function url(op, n){ return base() + '/issues/' + (n || iid) + '/sessionchat/' + op; }
    function note(t, o){
      o = o || {};
      if (root.tkMenu && root.tkMenu.note) root.tkMenu.note({t: t, undo: !!o.undo, retry: !!o.retry, bad: !!o.bad}, o);
      else if (window.esqSwipe && window.esqSwipe.toast) window.esqSwipe.toast(t, o.undo || o.retry || null, null, null, o.ms);
    }
    function unnote(){ if (root.tkMenu && root.tkMenu.unnote) root.tkMenu.unnote(); }
    function focus(el){ if (el && el.focus) try { el.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ } }

    /* ── 입구 ── 쓸 수 없으면 세우지 않는다(판단 16). 글 칸이 잠기거나 풀리는 것은 조각이 말한다 */
    function entry(){
      var on = usable();
      qa(root, '[data-act=voice],[data-act=vtalk]').forEach(function(b){ b.hidden = !on; });
      if (H && !seen(H.b)) cancel({pointerId: H.id});                         /* 누르는 중에 잠겼다 — 단추가 숨어도 브라우저는 손짓을 끊지 않는다 */
    }
    function mics(){
      if (!S.cap || !navigator.mediaDevices.enumerateDevices) { entry(); return; }
      navigator.mediaDevices.enumerateDevices().then(function(l){
        S.mic = !l || !l.length || l.some(function(d){ return d.kind === 'audioinput'; });
        entry();
      }, function(){ /* 목록을 못 물었다 — 눌렀을 때 안다 */ });
    }

    /* ── 오류 줄 ── 다시 녹음하거나 글을 치기 시작하면 걷힌다 */
    function err(kind, o){
      var x = errText(kind, {phone: coarse(), app: inApp(), iids: o && o.iids});
      S.err = kind;
      verr.innerHTML = icon('warning') + '<div class="tk-vet"><b>' + esc(x.b) + '</b><span>' + esc(x.s) + '</span></div>'
        + '<button type="button" class="btn" data-ve="' + x.act + '">' + esc(x.name) + '</button>';
      verr.hidden = false;
    }
    function unerr(){ if (!S.err) return; S.err = ''; verr.hidden = true; verr.textContent = ''; }
    /* [보내기 전 보기] — 접힌 묶음이면 펴고 첫 줄로 */
    function toPre(){
      var fold = q1(api.body, '.tk-prefold');
      if (fold && !root.classList.contains('tk-preopen')) fold.click();
      var el = fold || q1(api.body, '.ln.pre');
      if (el && api.toLine) api.toLine(el, 80);
    }
    verr.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-ve]') : null, a = attr(b, 'data-ve');
      if (a === 'retry') { unerr(); start(); }
      else if (a === 'pre') toPre();
      else if (a === 'push') { unerr(); pushAll(); }
    });
    root.addEventListener('input', unerr);

    /* ── 녹음 줄 ── 작성 줄 자리를 빌린다(뿌리 class `tk-rec`) */
    function lineOn(R){
      S.openAt = Date.now();
      vrec.innerHTML = '<button type="button" class="btn vb" data-vr="del" title="지우기 (Esc)">' + icon('delete') + '지우기</button>'
        + '<div class="vs"><div class="v1">' + icon('mic') + '<b role="status"></b><span class="vu" aria-hidden="true"><i></i><i></i><i></i><i></i></span></div>'
        + '<div class="v2"></div></div>'
        + '<button type="button" class="btn vb" data-vr="edit" title="고치기 — 받아쓴 글을 글 칸에 넣는다 (Alt+V)">' + icon('edit') + '고치기</button>'
        + '<button type="button" class="btn pri vsend" data-vr="send" aria-label="보내기 — 받아쓰면 바로 보낸다" title="보내기 — 받아쓰면 바로 보낸다 (Ctrl+Enter)">'
        + icon('send') + '</button>';
      root.classList.add('tk-rec');
      vrec.hidden = false;
      line(R);
      var f = feel(); if (f && f.enter) f.enter(vrec);
      focus(btn(R.phase === 'ask' ? 'del' : 'send'));
    }
    function btn(a){ return q1(vrec, '[data-vr=' + a + ']'); }
    function line(R){
      var s = R.phase === 'ask' ? 'ask' : R.phase === 'rec' ? 'rec' : 'cut', v2 = q1(vrec, '.v2');
      vrec.setAttribute('data-s', s);
      setText(q1(vrec, '.v1 .msr'), s === 'cut' ? 'warning' : 'mic');
      setText(q1(vrec, '.v1 b'), s === 'ask' ? T.asking : s === 'rec' ? T.rec : T.cut);
      q1(vrec, '.vu').style.display = s === 'rec' ? '' : 'none';
      ['edit', 'send'].forEach(function(a){ btn(a).disabled = s === 'ask'; });
      var t = s === 'ask' ? {t: '', warn: false} : s === 'rec' ? timeLine((performance.now() - R.t0) / 1000) : {t: cutLine(R.why, R.dur), warn: false};
      setText(v2, t.t);
      if (t.warn) v2.classList.add('warn'); else v2.classList.remove('warn');
    }
    function lineOff(){
      var had = vrec.contains(document.activeElement);
      root.classList.remove('tk-rec');
      vrec.hidden = true; vrec.textContent = '';
      if (vrule) vrule.hidden = true;
      S.eat = Date.now() + GUARD_MS;
      if (had) focus(coarse() ? q1(root, '.tk-mic') : api.write());
      free();
    }
    function rule(R){
      if (!vrule || (R.phase !== 'ask' && R.phase !== 'rec')) return;
      try { if (localStorage.getItem('talk:vrule')) return; } catch (x) { return; }
      vrule.hidden = false;
    }
    function ruled(){ try { localStorage.setItem('talk:vrule', '1'); } catch (x) { /* 저장소를 못 쓴다 */ } }

    /* ── 녹음 하나 ── R = {once, sid, phase ask·rec·stop·cut, want 소리가 굳으면 할 일 cut·send·edit·del, why, stream, mr, chunks, t0, dur, blob,
       saved 선 채 기기에 뒀다, o 녹음 줄 없이 연 쪽(`open`), after 그쪽이 녹음 줄로 내놓은 뒤 무엇을 골랐는지 들을 함수}. 늦게 온 권한·stop 사건은 `S.cur` 와 `R` 로 거른다 — 어느 길로 끝나도 마이크와 켜 두기는 `letGo` 가 곧바로 놓는다 */
    function start(){
      var v = talking();
      if (v) return v.talk();
      if (!clear()) return false;
      var R = S.cur = fresh();
      rule(R);
      lineOn(R);
      ask(R);
      return true;
    }
    /* 녹음 줄 없이 녹음한다 — `o` = {ready() 녹음이 시작됐다, level(dBFS 또는 모르면 null) 0.1초마다, ended(까닭) 스스로 섰다(cap·off·left·mic), fail(갈래) 못 열었다
       — 오류 줄은 여기서 세운다}. 손잡이 {once, send 보내기, drop 말없이 버리기, park 세워서 보통의 선 녹음 줄로 — 그 뒤 고른 것(send·edit·del)도 `ended` 로 온다,
       show 세우지 않고 보통의 녹음 줄로, toss 되돌릴 수 있게 지우기}를
       돌려주고, 이미 녹음 중이거나 못 쓰면 null 이다. `ended` 를 받은 쪽은 그 자리에서 셋 가운데 하나를 부른다 */
    function open(o){
      if (!clear()) return null;
      var R = S.cur = fresh();
      R.o = {};
      ['ready', 'level', 'ended', 'fail'].forEach(function(k){ R.o[k] = o[k] || function(){}; });
      ask(R);
      return {once: R.once, send: function(){ close(R, 'send'); }, drop: function(){ close(R, 'del'); }, park: function(){ park(R); },
              show: function(){ show(R); }, toss: function(){ toss(R); }};
    }
    function show(R){
      if (S.cur !== R || !R.o) return;
      R.o = null;
      rule(R);
      lineOn(R);
      if (R.phase === 'rec') ruled();
    }
    function toss(R){
      if (S.cur !== R || !R.o) return;
      if (R.phase === 'ask') { quit(R); return; }
      R.o = null;
      press('del');
    }
    function close(R, a){
      if (S.cur !== R || !R.o) return;
      if (R.phase === 'ask') { quit(R); return; }
      var had = !!R.blob;
      S.cur = null; R.want = a;
      if (a !== 'del') S.open++;
      if (R.phase === 'rec') halt(R, '');
      if (a === 'del') scrub(R); else if (had) settle(R);
      free();
    }
    function park(R){
      if (S.cur !== R || !R.o) return;
      if (R.phase === 'ask') { quit(R); return; }
      R.after = R.o.ended; R.o = null;
      lineOn(R);
      if (R.phase === 'rec') halt(R, dark() ? (covered() ? 'left' : 'off') : '');
    }
    /* 녹음 자리가 비었다 — 글 칸으로 갈 글과 다시 열었을 때 남아 있던 다른 선 녹음을 잇는다 */
    function free(){ pull(); setTimeout(revive, 0); }
    /* 시작해도 되나 — 되면 작성 줄 자리를 빌린 다른 것을 걷는다 */
    function clear(){
      if (S.cur || !usable()) return false;
      if (attr(frag(), 'data-vfull') === '1') { err('full'); return false; }
      unerr();
      if (S.trash) { S.trash = null; unnote(); }
      others();
      if (root.tkVoice && root.tkVoice.shut) root.tkVoice.shut();
      return true;
    }
    /* 작성 줄 자리는 한 번에 하나(판단 50) */
    function others(){
      if (root.tkMine && root.tkMine.quiet) root.tkMine.quiet();
      if (root.tkFind && root.tkFind.quiet) { root.tkFind.quiet(); if (root.tkFind.closePanel) root.tkFind.closePanel(); }
      if (root.tkMine && root.tkMine.closeList) root.tkMine.closeList();
      if (root.tkDrawer && root.tkDrawer.exit) root.tkDrawer.exit('voice');
      var dr = q1(root, '.tk-drawer'), plus = q1(root, '.tk-plus');
      if (dr && !dr.hidden && plus) plus.click();
      qa(root, 'audio,video').forEach(function(m){ try { m.pause(); } catch (x) { /* 못 멈춘다 */ } });      /* 듣던 소리가 녹음에 들지 않게 */
    }
    function fresh(){ return {once: newOnce(), sid: (api.state && api.state().sid) || '', phase: 'ask', want: '', why: '', chunks: [], dur: 0, blob: null}; }
    function ask(R){
      stuck().then(function(x){
        if (S.cur !== R) return;
        if (x.n >= KEEP_N) { fail(R, 'many', x); return; }
        var p;
        try { p = navigator.mediaDevices.getUserMedia({audio: true}); } catch (e) { p = Promise.reject(e); }
        p.then(function(st){
          if (S.cur !== R) { stopAll(st); return; }                          /* 권한을 묻는 동안 그만뒀다 */
          R.stream = st;
          if (coarse() && dark()) { letGo(R); quit(R); if (R.o) R.o.fail('hidden'); else note(T.hidden, {bad: true}); return; }
          begin(R);
        }, function(e){ if (S.cur === R) fail(R, micKind(e && e.name)); });
      });
    }
    function fail(R, kind, x){ quit(R); err(kind, x); if (R.o) R.o.fail(kind); }
    function quit(R){ if (S.cur !== R) return; S.cur = null; if (R.o) free(); else lineOff(); }
    /* 기기에 못 올린 녹음 수와 그것이 있는 다른 이슈 */
    function stuck(){
      return box.all().catch(function(){ return []; }).then(function(l){
        var all = {}, others = {};
        l.forEach(function(r){ if (waiting(r) && Date.now() - r.at <= KEEP_MS) all[r.once] = r; });
        Object.keys(S.rows).forEach(function(k){ var r = S.rows[k]; if (r.gone || r.st === 'ok') delete all[k]; else all[k] = r.rec; });
        Object.keys(all).forEach(function(k){ if (String(all[k].iid) !== iid) others[all[k].iid] = 1; });
        return {n: Object.keys(all).length, iids: Object.keys(others)};
      });
    }
    function stopAll(st){ try { st.getTracks().forEach(function(t){ t.stop(); }); } catch (x) { /* 이미 꺼졌다 */ } }
    function begin(R){
      try {
        R.mr = new window.MediaRecorder(R.stream, {mimeType: MIME, audioBitsPerSecond: BPS});
        R.mr.ondataavailable = function(e){ if (e.data && e.data.size) R.chunks.push(e.data); };
        R.mr.onstop = function(){ if (R.phase === 'rec') halt(R, 'mic'); seal(R); };
        R.mr.onerror = function(){ if (R.phase === 'rec') halt(R, 'mic'); };
        R.mr.start(1000);                                                    /* 1초 조각 — stop 사건이 안 와도 그때까지의 소리가 남는다 */
      } catch (x) { letGo(R); fail(R, 'start'); return; }
      R.phase = 'rec'; R.t0 = performance.now();
      R.stream.getTracks().forEach(function(t){ t.addEventListener('ended', function(){ if (R.phase === 'rec') halt(R, 'mic'); }); });
      if (root.tkWake && root.tkWake.hold) root.tkWake.hold(true, 'rec');
      try { if (navigator.vibrate) navigator.vibrate(10); } catch (x) { /* 진동 없음 */ }
      if (!R.o) ruled();
      meter(R);
      R.tick = setInterval(function(){ beat(R); }, 100);
      R.laying = setInterval(function(){ if (R.phase === 'rec') lay(R, Date.now()); }, LAY_MS);
      if (R.o) { R.o.ready(); return; }
      line(R);
      if (document.activeElement === btn('del') || !vrec.contains(document.activeElement)) focus(btn('send'));
    }
    /* 녹음하는 동안의 소리를 선 녹음으로 기기에 적어 둔다 — 폰 껍데기의 뒤로는 이 칸을 통째로 걷고 앱은 말없이 거둬질 수 있다. 그때는 굳힐 틈이 없어
       적어 둔 데까지가 다음에 열 때 녹음 줄로 돌아온다. `live` 는 적은 때 — 새것이면 다른 창이 가져가지 않는다(`load`), 떠날 때는 0 이다 */
    function lay(R, live){
      if (!R.chunks.length) return;
      var c = record(R, {held: 1, why: 'left', live: live, dur: secs(performance.now() - R.t0), blob: new Blob(R.chunks, {type: 'audio/webm'})});
      R.laid = true;
      box.put(c).catch(function(){ /* 보관소를 못 쓴다 — 이 화면에만 있다 */ });
    }
    function meter(R){
      try {
        var C = window.AudioContext || window.webkitAudioContext, c = R.ctx = new C(), a = c.createAnalyser();
        a.fftSize = 1024;
        c.createMediaStreamSource(R.stream).connect(a);
        if (c.state === 'suspended') c.resume().catch(function(){});
        var buf = new Float32Array(a.fftSize);
        R.level = function(){
          if (c.state !== 'running') return null;                             /* 재기가 서 있으면 조용한 것이 아니라 모르는 것이다 */
          a.getFloatTimeDomainData(buf);
          for (var i = 0, s = 0; i < buf.length; i++) s += buf[i] * buf[i];
          return Math.sqrt(s / buf.length);
        };
      } catch (x) { R.level = null; }                                         /* 막대만 빈다 */
    }
    function beat(R){
      if (R.phase !== 'rec') return;
      if (root.isConnected === false) { halt(R, 'off'); return; }             /* 면이 문서에서 떨어졌다 — 마이크를 쥔 채 남지 않는다 */
      if (performance.now() - R.t0 >= MAX_S * 1000) { halt(R, 'cap'); return; }
      if (window.wdTyping) window.wdTyping();                                  /* 새 버전을 저절로 까는 일이 녹음을 끊지 않게(이슈 #20877) */
      if (S.cur !== R) return;
      var v = R.level ? R.level() : null, n = bars(v);
      if (R.o) { R.o.level(loud(v)); return; }
      line(R);
      qa(vrec, '.vu i').forEach(function(b, i){ if (i < n) b.classList.add('on'); else b.classList.remove('on'); });
    }
    function letGo(R){
      clearInterval(R.tick); clearInterval(R.laying);
      if (R.stream) stopAll(R.stream);
      R.stream = null; R.level = null;
      if (R.ctx) { try { R.ctx.close().catch(function(){}); } catch (x) { /* 이미 닫혔다 */ } R.ctx = null; }
      if (root.tkWake && root.tkWake.hold) root.tkWake.hold(false, 'rec');
    }
    /* 녹음을 세운다 — `want` 가 없으면 선 녹음이 되어 고르기를 기다린다(저절로 보내지 않는다, 판단 24) */
    function halt(R, why){
      if (R.phase !== 'rec') return;
      R.phase = 'stop'; R.why = why || '';
      R.dur = secs(performance.now() - R.t0);
      if (!R.want) R.want = 'cut';
      R.seal = setTimeout(function(){ seal(R); }, SEAL_MS);
      try { if (R.mr.state !== 'inactive') R.mr.stop(); } catch (x) { /* 이미 섰다 */ }
      letGo(R);
      if (S.cur !== R) return;
      if (!R.o) line(R); else if (why) R.o.ended(why);
    }
    /* 소리가 굳었다 — stop 사건이 오거나 2초가 지나도 안 오면 모인 조각으로 */
    function seal(R){
      if (R.blob) return;
      clearTimeout(R.seal);
      R.blob = new Blob(R.chunks, {type: 'audio/webm'});
      R.chunks = [];
      if (!R.blob.size) {
        if (R.want === 'send' || R.want === 'edit') S.open--;
        if (S.trash === R) { S.trash = null; unnote(); }
        quit(R);
        if (R.want !== 'del') err('empty');
        return;
      }
      settle(R);
    }
    function settle(R){
      if (R.want === 'cut') {
        R.phase = 'cut';
        if (S.cur === R && !R.o) line(R);
        /* 앱이 거둬져도 남게 기기에 둔다. 못 두면 이 화면에만 있다(떠나기를 묻는다) */
        R.saving = box.put(record(R, {held: 1, why: R.why})).then(function(){ R.saved = true; }, function(){});
      } else if (R.want === 'send' || R.want === 'edit') { S.open--; commit(R); }
    }
    function record(R, more){
      var r = {once: R.once, iid: iid, sid: R.sid, dur: R.dur, then: R.want === 'edit' ? 'edit' : 'send', at: R.at || (R.at = Date.now()), blob: R.blob};
      Object.keys(more || {}).forEach(function(k){ r[k] = more[k]; });
      return r;
    }
    /* 녹음 줄의 셋(판단 19) — 셋 다 곧 멈춤이다 */
    function press(a){
      var R = S.cur, had;
      if (!R) return;
      if (R.phase === 'ask') { if (a === 'del') quit(R); return; }
      had = !!R.blob;
      S.cur = null; R.want = a;
      if (a !== 'del') S.open++;
      if (R.phase === 'rec') halt(R, '');
      lineOff();
      if (a === 'del') bin(R);
      if (had && a !== 'del') settle(R);
      if (R.after) R.after(a);
    }
    /* 도는 동안 적어 둔 것과 선 채 둔 것을 기기에서 걷는다 */
    function scrub(R){
      if (R.laid) box.del(R.once).catch(function(){});
      if (R.saving) R.saving.then(function(){ if (R.saved && R.want === 'del') { R.saved = false; box.del(R.once).catch(function(){}); } });
    }
    /* 지우기와 되돌리기(판단 25) */
    function bin(R){
      S.trash = R;
      scrub(R);
      setTimeout(function(){ if (S.trash === R) { S.trash = null; revive(); } }, undoMs());
      note(T.deleted, {ms: undoMs(), undo: function(){
        if (S.trash !== R) { note(T.gone); return; }
        if (S.cur) { note(T.busy); return; }
        S.trash = null; S.cur = R; R.want = 'cut';
        unnote();
        lineOn(R);
        if (R.blob) settle(R);
      }});
    }
    vrec.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-vr]') : null;
      if (!b || b.disabled || Date.now() - S.openAt < GUARD_MS) return;       /* 줄이 선 자리를 거듭 누른 것이다 */
      press(attr(b, 'data-vr'));
    });
    /* 녹음 줄이 걷힌 자리에 작성 줄이 선다 — 둥근 보내기를 거듭 누른 것이 쓰던 글을 보내지 않게 한다 */
    root.addEventListener('click', function(e){
      if (Date.now() >= S.eat || !e.target || !e.target.closest || !e.target.closest('form.sc-form') || !e.detail) return;
      e.preventDefault(); e.stopPropagation();
    }, true);

    /* ── 올리기 ── r = {rec, st up·bad·ok, why, busy, out 몸통이 다 나갔다, xhr, mem 기기에 못 뒀다, gone, bye 되돌리기 시계, redo, id 서버 행, dropped,
       fails 잇단 실패, failAt, hard 서버가 거절했다, url 듣기 주소}. 화면에는 이 이슈의 것만 선다 */
    function commit(R){
      var rec = record(R), r = S.rows[R.once] = {rec: rec, st: 'up', fails: 0};
      draw();
      if (api.toEnd) api.toEnd();
      (R.saving || Promise.resolve()).then(function(){
        /* 선 채 기기에 있던 녹음 — 그새 다른 창이 보냈거나 지웠으면 다시 만들지 않는다 */
        return R.saved ? box.change(rec.once, function(cur){ return cur && !cur.gone ? rec : null; }).then(function(cur){ return !!cur && !cur.gone; })
                       : box.put(rec).then(function(){ return true; });
      }).catch(function(){ r.mem = true; return true; }).then(function(ok){
        if (!ok) { unrow(r); note(T.other); return; }
        if (r.gone) { mark(r, {gone: 1}); return; }
        push(r);
      });
    }
    function unrow(r){
      if (S.rows[r.rec.once] === r) delete S.rows[r.rec.once];
      clearTimeout(r.bye); clearTimeout(r.linger);
      if (r.url) { try { URL.revokeObjectURL(r.url); } catch (x) { /* 없다 */ } r.url = ''; }
      draw();
    }
    /* 기기의 행에 표시를 더한다 → 앞 값(다른 창이 끝냈으면 없음) */
    function mark(r, m){
      Object.keys(m).forEach(function(k){ r.rec[k] = m[k]; });
      if (r.mem) return Promise.resolve(r.rec);
      return box.change(r.rec.once, function(cur){
        if (!cur) return null;
        Object.keys(m).forEach(function(k){ cur[k] = m[k]; });
        return cur;
      }).catch(function(){ return r.rec; });
    }
    function push(r){
      if (r.busy || r.gone || r.st === 'ok' || S.rows[r.rec.once] !== r) return;
      r.busy = true; r.redo = false; r.out = false; r.st = 'up'; r.why = '';
      draw();
      alone(r.rec.once, function(){
        return check(r).then(function(go){ return go ? upload(r).then(function(res){ return got(r, res); }) : null; });
      }).catch(function(){ if (r.st === 'up') failed(r, ''); }).then(function(){
        r.busy = false; r.xhr = null;
        if (r.gone) { if (!r.bye) bury(r); }
        else if (r.redo) push(r);
        draw();
      });
    }
    /* 올리기 직전에 기기를 다시 본다 — 다른 창이 올렸거나 지웠으면 그만둔다 */
    function check(r){
      if (r.gone) return Promise.resolve(false);
      if (r.mem) return Promise.resolve(true);
      return box.change(r.rec.once, function(cur){ if (!cur || cur.gone) return null; cur.tried = 1; return cur; }).then(function(cur){
        if (r.gone) return false;
        if (cur && !cur.gone) { r.rec.tried = 1; return true; }
        unrow(r); api.refresh();
        return false;
      }, function(){ r.rec.tried = 1; return true; });
    }
    function upload(r){
      return new Promise(function(done){
        var x = r.xhr = new XMLHttpRequest(), fd = new FormData(), c = r.rec;
        fd.append('token', tok()); fd.append('dur', String(c.dur)); fd.append('then', c.then); fd.append('once', c.once); fd.append('sid', c.sid || '');
        if (c.undone) fd.append('undone', '1');                               /* 지웠다 되돌렸다 — 서버가 「지운 녹음」으로 막지 않게 */
        fd.append('audio', c.blob, 'voice.webm');
        function lost(){ done({status: 0, j: {}}); }
        x.open('POST', url('voice', c.iid));
        x.setRequestHeader('Accept', 'application/json');
        x.timeout = UP_MS;
        if (x.upload) x.upload.onload = function(){ r.out = true; };
        x.onload = function(){ var j = null; try { j = JSON.parse(x.responseText); } catch (e) { j = null; }
          done({status: x.status, j: j && typeof j === 'object' ? j : {}}); };
        x.onerror = x.ontimeout = x.onabort = lost;
        x.send(fd);
      });
    }
    function failed(r, why, hard){ r.st = 'bad'; r.why = why; r.hard = !!hard; r.fails++; r.failAt = Date.now(); }
    function got(r, res){
      var j = res.j, id = j.chat_id;
      if (res.status !== 200 || !j.ok) {                                      /* 로그인 화면의 200 은 `ok` 가 없다 — 안 닿은 것이다 */
        if (r.gone) {                                                         /* 몸통은 나갔는데 답을 잃었다 — 행 번호를 모르니 열쇠로 지운다 */
          if (!res.status && r.out && !r.left) { r.left = true; api.post(url('voice/drop', r.rec.iid), {once: r.rec.once}).then(function(d){ if (!d.status) r.left = false; }); }
          return null;
        }
        if (j.deleted) { forget(r.rec.once); note(T.deleted2, {bad: true}); return null; }      /* 답을 잃은 사이 다른 화면이 지웠다 */
        if (j.gone) { r.redo = true; return null; }                           /* 떠나며 지운 표(`leave`)가 이 올리기를 막았다 — 그 뒤 되돌렸으니 한 번 더 */
        /* 받는 세션은 바람일 뿐이고 보낼 때 서버가 다시 고른다 — 그새 이 이슈 세션이 아니게 됐으면 떼고 한 번 더 */
        if (res.status === 400 && r.rec.sid) { r.redo = true; return mark(r, {sid: ''}); }
        var no = res.status >= 400 && res.status < 500;
        failed(r, j.error || (no ? 'HTTP ' + res.status : ''), no);
        if (res.status === 400 && attr(frag(), 'data-vfull') === '1' && !S.cur) err('full');
        return null;
      }
      r.id = String(id);
      if (r.gone) return kill(r, r.id);
      return (r.rec.undone ? api.post(url('voice/undo'), {id: id}) : Promise.resolve(null)).then(function(u){
        if (u && u.j.gone) { r.redo = true; return null; }                    /* 되돌리는 사이 서버가 지움을 끝냈다 — 새로 올린다 */
        if (u && !u.status) { failed(r, ''); return null; }
        if (r.gone) return kill(r, r.id);
        return (r.mem ? Promise.resolve(null) : box.change(r.rec.once, function(){ return null; }).catch(function(){ return null; })).then(function(cur){
          if (r.gone) return kill(r, r.id);
          if (cur && cur.gone) { S.tomb[r.rec.once] = 1; unrow(r); return kill(null, r.id); }      /* 올리는 동안 다른 창이 지웠다 */
          box.del(r.rec.once).catch(function(){});
          r.st = 'ok'; r.mid = j.mid || '';
          if (r.rec.then === 'edit' && String(r.rec.iid) === iid) want(r.id);
          r.linger = setTimeout(function(){ unrow(r); }, LINGER_MS);
          if (String(r.rec.iid) !== iid) unrow(r); else api.refresh();
          return null;
        });
      });
    }
    /* 답이 올 때까지 `S.going` 에 둔다 — 그 전에 화면을 떠나면 `leave` 가 한 번 더 알린다 */
    function drop(id){
      S.going[id] = 1;
      return api.post(url('voice/drop'), {id: id}).then(function(res){ delete S.going[id]; return res; });
    }
    /* 지운 녹음의 서버 행을 지움 대기로 — 되돌리기는 그 행을 되살린다. 끝내 못 닿으면 다음 조각이 그 행을 보일 때 다시 한다 */
    function kill(r, id){
      S.hid[id] = 1; hide();
      return drop(id).then(function(res){
        if (res.status === 200 && res.j.ok) { if (r) r.dropped = true; }
        else if (res.j.gone) { /* 이미 없다 */ }
        else {
          delete S.hid[id]; hide();
          if (res.status === 409) { S.past[id] = 1; note(T.dropLate, {bad: true}); api.refresh(); }
          else note(T.dropLost, {bad: true});
        }
        return res;
      });
    }
    function dropLocal(r){
      if (r.gone || r.st === 'ok') return;
      r.gone = true; r.redo = false;
      if (r.busy && r.xhr && !r.out) r.xhr.abort();                           /* 몸통이 덜 나갔다 — 서버에 행이 설 수 없다 */
      mark(r, {gone: 1, undone: 0}).then(function(cur){ if (r.gone && (!cur || cur.tried)) api.refresh(); });      /* 올라갔을 수 있다 — 흐름에 서면 거기서 지운다 */
      r.bye = setTimeout(function(){ r.bye = 0; if (!r.busy) bury(r); }, undoMs());
      draw();
      note(T.deleted, {ms: undoMs(), undo: function(){
        if (!r.gone || !r.bye) { note(T.gone); return; }
        clearTimeout(r.bye); r.bye = 0;
        r.gone = false; r.dropped = false; r.left = false;
        if (r.id) { delete S.hid[r.id]; delete S.going[r.id]; hide(); }
        unnote();
        mark(r, {gone: 0, undone: 1});
        if (r.busy) { r.redo = true; draw(); } else { r.st = 'bad'; push(r); }
      }});
    }
    /* 되돌리기 시간이 끝났다 — 소리를 버린다. 서버에 섰을지 모르는 것은 열쇠만 남겨 뒤늦게 서는 행을 지운다 */
    function bury(r){
      var c = r.rec, tomb = c.tried && !r.dropped;
      S.tomb[c.once] = 1;
      (tomb && !r.mem ? box.put({once: c.once, iid: c.iid, at: c.at, gone: 1, tried: 1}) : box.del(c.once)).catch(function(){});
      unrow(r);
    }
    function rowsOf(){
      return Object.keys(S.rows).map(function(k){ return S.rows[k]; }).sort(function(a, b){ return a.rec.at - b.rec.at; });
    }
    /* 이 대화의 못 올린 녹음을 다시 — `soft` 는 조각이 와서 부른 것(서버가 거절한 것은 빼고, 잇단 실패마다 늦춘다) */
    function again(soft){
      rowsOf().forEach(function(r){
        if (r.st !== 'bad' || String(r.rec.iid) !== iid) return;
        if (soft && (r.hard || Date.now() - r.failAt < backoff(r.fails))) return;
        push(r);
      });
    }
    /* [지금 다시](3개 꽉 참) — 다른 대화의 것까지 */
    function pushAll(){
      box.all().catch(function(){ return []; }).then(function(l){
        sift(l, Date.now()).keep.forEach(function(c){ if (waiting(c) && !S.rows[c.once]) S.rows[c.once] = {rec: c, st: 'bad', fails: 0}; });
        rowsOf().forEach(function(r){ if (r.st === 'bad') push(r); });
      });
    }

    /* 아직 못 올린 녹음의 말풍선(`.tk-vpend`) — 재생 줄은 한 번만 짓고 뜻 줄만 간다(듣는 중에 끊기지 않게) */
    function draw(){
      var live = {};
      rowsOf().forEach(function(r){
        if (String(r.rec.iid) !== iid || r.gone) return;
        var once = r.rec.once, el = q1(vpend, '[data-vl="' + once + '"]');
        live[once] = 1;
        if (!el) {
          el = document.createElement('div');
          el.setAttribute('data-vl', once);
          if (!r.url) { try { r.url = URL.createObjectURL(r.rec.blob); } catch (x) { r.url = ''; } }
          el.innerHTML = '<div><div class="tm-audio tk-vplay" data-len="' + r.rec.dur + '"><audio preload="none" src="' + esc(r.url) + '"></audio>'
            + '<button type="button" class="tm-play" aria-label="재생">' + icon('play_arrow') + '</button>'
            + '<progress class="tm-prog" max="1" value="0"></progress><span class="sub">' + clock(r.rec.dur) + '</span></div><div class="tk-prem"></div></div>';
          vpend.appendChild(el);
        }
        var sig = r.st + '|' + r.why + '|' + (r.mem ? 1 : 0) + '|' + (r.hard ? 1 : 0) + r.rec.then;
        if (attr(el, 'data-sig') === sig) return;
        el.setAttribute('data-sig', sig);
        el.setAttribute('data-st', r.st);
        el.className = 'ln mine vm' + (r.st === 'bad' ? ' bad' : '');
        var t = r.st === 'up' ? T.up : r.st === 'ok' ? (r.rec.then === 'edit' ? T.okEdit : T.okSend) : r.why ? T.refused + r.why : r.mem ? T.netMem : T.net;
        q1(el, '.tk-prem').innerHTML = '<span class="st">' + (r.st === 'bad' ? icon('warning') : icon('progress_activity')) + '<span class="vt">' + esc(t) + '</span></span>'
          + '<span class="acts">' + (r.st === 'bad' ? '<button type="button" class="btn ghost" data-vact="push">' + icon('replay') + '지금 다시</button>' : '')
          + (r.st === 'bad' && r.hard && r.rec.then === 'send' ? '<button type="button" class="btn ghost" data-vact="edit">' + icon('edit') + '고치기</button>' : '')      /* 닫힌 이슈처럼 못 보내는 말 — 글로 꺼낸다 */
          + (r.st === 'ok' ? '' : '<button type="button" class="btn ghost" data-vact="delete">' + icon('delete') + '지우기</button>') + '</span>';
      });
      qa(vpend, '[data-vl]').forEach(function(el){ if (!live[attr(el, 'data-vl')]) vpend.removeChild(el); });
    }

    /* ── 조각을 그릴 때마다 ── */
    function hide(){ qa(api.body, '.vm[data-vm]').forEach(function(el){ el.hidden = !!S.hid[attr(el, 'data-vm')]; }); }
    /* 흐름에 같은 열쇠의 행이 섰다 — 관제소가 소리를 가졌으니 기기의 녹음을 지운다. 응답을 잃은 녹음이 다시 올라가 새 행이 되지 않게 한다.
       지운 녹음이면 그 행을 지운다 */
    function match(){
      qa(api.body, '[data-once]').forEach(function(el){
        var once = attr(el, 'data-once'), id = attr(el, 'data-vm') || attr(el, 'data-pre'), r = S.rows[once];
        if (r ? r.gone : S.tomb[once]) {
          if (attr(el, 'data-st') !== 'stt' || S.hid[id] || S.past[id] || (r && r.busy)) return;
          if (r) r.id = id;
          kill(r, id);
          return;
        }
        if (r) {
          if (r.busy && r.rec.undone) return;                                 /* 되돌리는 중 — `got` 이 지움 표시를 걷는다 */
          if (r.rec.then === 'edit') want(id);
          if (r.busy && r.xhr) r.xhr.abort();                                 /* 이미 관제소에 있다 — 늦게 닿은 몸통이 새 행을 세우지 않게 */
          unrow(r);
        }
        if (S.seen[once]) return;
        S.seen[once] = 1;
        box.change(once, function(){ return null; }).then(function(cur){
          if (!cur) return null;
          if (cur.gone) { S.tomb[once] = 1; if (attr(el, 'data-st') === 'stt') kill(null, id); return null; }
          return box.del(once);
        }).catch(function(){ delete S.seen[once]; });
      });
      /* 받아쓰기가 벌써 끝나 보낸 글로 섰다 — `data-once` 가 없는 줄이라 mid 로 안다 */
      rowsOf().forEach(function(r){
        if (r.st === 'ok' && ((r.mid && document.getElementById('m-' + r.mid)) || q1(api.body, '[data-pre="' + r.id + '"]') || q1(api.body, '[data-vm="' + r.id + '"]'))) unrow(r);
      });
    }
    /* 늦어짐(판단 45) — 받아쓰는 말풍선이 있을 때만 1초마다 */
    function late(){
      var l = qa(api.body, '.vm[data-eta]');
      l.forEach(function(el){
        var t = lateText(Date.now(), +attr(el, 'data-at'), +attr(el, 'data-eta'), attr(el, 'data-then'));
        if (!t) return;
        setText(q1(el, '.vt'), t);
        q1(el, '.st').classList.add('warn');
      });
      if (l.length && !S.lateT) S.lateT = setInterval(late, 1000);
      else if (!l.length && S.lateT) { clearInterval(S.lateT); S.lateT = 0; }
    }
    root.addEventListener('tk:frag', function(){
      entry(); match(); hide(); late(); pull(); again(true);
      if (S.err === 'full' && attr(frag(), 'data-vfull') !== '1') unerr();
      if (S.link) linked();
    });

    /* ── 말풍선 조작 ── */
    function later(id, res, okMsg){                                           /* 조작 응답 — 참이면 됐다 */
      var j = res.j;
      delete S.busy[id];
      if (res.status === 200 && j.ok) { if (okMsg) note(okMsg); api.refresh(); return true; }
      if (res.status === 409) { note(j.error || T.late); api.refresh(); return false; }
      note(res.status ? j.error || 'HTTP ' + res.status : T.lost, {bad: true});
      return false;
    }
    function act(a, id, el, b){
      if (S.busy[id]) return;
      if (a === 'delete' && attr(el, 'data-st') === 'failed') { delFailed(id, attr(el, 'data-once')); return; }
      S.busy[id] = 1;
      if (a === 'delete') delStt(id, attr(el, 'data-once'));
      else if (a === 'edit') {
        want(id);                                                             /* 응답을 잃어도 글 칸으로 온다 */
        api.post(url('voice/edit'), {id: id}).then(function(res){ if (!later(id, res) && res.status) unwant(id); });
      } else if (a === 'again') api.post(url('voice/again'), {id: id}).then(function(res){ later(id, res); });
      else if (a === 'resend') api.post(url('resend'), {sid: attr(b, 'data-sid'), mid: attr(b, 'data-mid')})
        .then(function(res){ later(id, res, res.j.late === 'resent' ? '' : T.sent); });
      else delete S.busy[id];
    }
    /* 기기에 남은 같은 녹음도 지운다 — 남기면 다시 올라가 새 행이 된다 */
    function forget(once){
      if (!once) return;
      S.tomb[once] = 1;
      if (S.rows[once]) unrow(S.rows[once]);
      box.del(once).catch(function(){});
    }
    /* 받아쓰는 행 지우기 — 10초 사이에 받아쓰기가 끝나 지운 글이 가지 않게 누르는 순간 서버에 알린다(판단 26). 「지웠다」는 서버가 받은 뒤에만 말한다 */
    function delStt(id, once){
      S.hid[id] = 1; hide();
      drop(id).then(function(res){
        delete S.busy[id];
        if (res.status !== 200 || !res.j.ok) {
          delete S.hid[id]; hide();
          if (res.status) later(id, res); else { note(T.dropLost, {bad: true}); api.refresh(); }
          return;
        }
        forget(once);
        function back(){
          api.post(url('voice/undo'), {id: id}).then(function(u){
            if (!u.status) { note(T.lost, {bad: true, retry: back}); return; }
            if (u.j.gone) { note(T.gone); api.refresh(); return; }
            delete S.hid[id]; hide();
            if (once) delete S.tomb[once];
            if (later(id, u)) unnote();
          });
        }
        note(T.deleted, {ms: undoMs(), undo: back});
      });
    }
    /* 실패한 행은 갈 일이 없으니 10초 뒤(또는 화면을 떠날 때) 지운다 */
    function delFailed(id, once){
      if (S.later[id]) return;
      S.hid[id] = 1; hide();
      S.later[id] = {once: once, t: setTimeout(function(){ fire(id, false); }, undoMs())};
      note(T.deleted, {ms: undoMs(), undo: function(){
        var d = S.later[id];
        if (!d) { note(T.gone); return; }
        clearTimeout(d.t); delete S.later[id]; delete S.hid[id];
        hide(); unnote();
      }});
    }
    function fire(id, leaving){
      var d = S.later[id], ok = false;
      if (!d) return;
      clearTimeout(d.t); delete S.later[id];
      forget(d.once);
      if (leaving) try { ok = !!(navigator.sendBeacon && navigator.sendBeacon(url('voice/delete'), new URLSearchParams({token: tok(), id: id}))); } catch (x) { ok = false; }
      if (ok) return;
      api.post(url('voice/delete'), {id: id}).then(function(res){
        if (!(res.status === 200 && res.j.ok) && !res.j.gone) { delete S.hid[id]; hide(); if (d.once) delete S.tomb[d.once]; }
        later(id, res);
      });
    }
    root.addEventListener('click', function(e){
      var t = e.target, b = t && t.closest ? t.closest('[data-act=voice],[data-vact]') : null, el, a;
      if (!b) return;
      if (attr(b, 'data-act') === 'voice') { e.preventDefault(); start(); return; }
      el = b.closest('.vm'); a = attr(b, 'data-vact');
      if (!el) return;
      e.preventDefault();
      var once = attr(el, 'data-vl'), r = once ? S.rows[once] : null;
      if (once) { if (!r) return; if (a === 'push') push(r); else if (a === 'delete') dropLocal(r); else if (a === 'edit') { mark(r, {then: 'edit'}); push(r); } return; }
      act(a, attr(el, 'data-vm'), el, b);
    });

    /* ── 마이크를 누르고 있기(이슈 #20870) ── 손가락과, 마이크가 글 칸 안에 서는 좁은 창(조수 창)의 마우스다. 넓은 창의 마우스와 키보드는 위의 click 이다. 누르는 순간 녹음을 연다 — 짧게 눌렀으면 그 녹음이 그대로 녹음 줄로
       이어져 첫 마디가 안 잘린다. 누른 채 말하고 떼면 보내고, 왼쪽으로 밀어 떼면 지우고(되돌릴 수 있다), 위로 밀면 녹음 줄로 잠근다. 손짓이 끊기면(권한 물음,
       단추가 숨음) 보내지 않고 녹음 줄로 넘긴다. 누르는 동안 작성 줄은 숨기지 않고 그 위를 덮는다 — 누른 단추가 사라지면 손짓이 끊긴다.
       h = {id 손가락, x·y·at 누른 자리와 때, b 단추, rec `open` 의 손잡이, t0 녹음이 열린 때, el 덮은 줄, lk 잠금 표지, out 취소 자리에 있다} */
    var H = null, ate = 0, nope = false;                                      /* nope — 누른 순간에 못 열어 오류 줄이 섰다. 뒤따르는 click 이 또 열지 않게 */
    function seen(b){ return typeof b.getClientRects !== 'function' || b.getClientRects().length > 0; }
    function buzz(k){ window.esqFeel.buzz(K()[k]); }
    function held(h){ if (H !== h) return; H = null; clearTimeout(h.t); clearTimeout(h.tb); cover(h, false); }
    function cover(h, on){
      if (!on) {
        [h.el, h.lk].forEach(function(x){ if (x && x.parentNode) x.parentNode.removeChild(x); });
        h.b.classList.remove('tk-von', 'tk-vout'); h.b.style.transform = '';
        if (h.tip) { h.b.setAttribute('data-tip', h.tip); h.tip = ''; }
        return;
      }
      var form = h.b.closest('form');
      if (h.el || !form) return;
      var f = form.getBoundingClientRect(), m = h.b.getBoundingClientRect();
      h.el = document.createElement('div'); h.lk = document.createElement('div');
      h.el.className = 'tk-vhold'; h.lk.className = 'tk-vlock';
      [h.el, h.lk].forEach(function(x){ x.setAttribute('aria-hidden', 'true'); });
      h.el.innerHTML = icon('mic') + '<b></b><span class="vu"><i></i><i></i><i></i><i></i></span><span class="vx">' + icon('chevron_left') + '<span class="vo"></span></span>';
      h.lk.innerHTML = icon('lock') + icon('expand_less');
      h.el.style.bottom = (f.bottom - m.bottom) + 'px'; h.el.style.height = m.height + 'px'; h.lim = m.left - 15; h.el.style.paddingRight = (f.right - m.left + 16) + 'px';
      h.lk.style.left = (m.left + m.width / 2 - f.left) + 'px'; h.lk.style.bottom = (f.bottom - m.top + 20) + 'px';
      form.appendChild(h.el); form.appendChild(h.lk);
      h.b.classList.add('tk-von');
      h.tip = attr(h.b, 'data-tip'); if (h.tip) h.b.removeAttribute('data-tip');      /* 마우스가 올라가 있어 뜬 툴팁이 잠금 표지를 가린다 */
      paint(h, null);
    }
    /* 좁은 폰에서 「밀어서 취소」가 마이크 밑으로 들어가면 왼쪽 표지, 소리 막대 차례로 접는다 */
    function roomy(h){
      var x = q1(h.el, '.vx');
      [q1(h.el, '.msr'), q1(h.el, '.vu')].forEach(function(e){
        if (!h.out && x.getBoundingClientRect().right > h.lim) e.style.display = 'none';
      });
    }
    function paint(h, db){
      if (!h.el) return;
      var t = h.t0 === undefined ? 0 : (performance.now() - h.t0) / 1000, l = timeLine(t), n = cells(db);
      setText(q1(h.el, 'b'), l.warn ? l.t : clock(t));
      setText(q1(h.el, '.vo'), h.out ? T.outNow : T.out);
      if (h.len !== q1(h.el, 'b').textContent.length) { h.len = q1(h.el, 'b').textContent.length; roomy(h); }
      qa(h.el, '.vu i').forEach(function(x, i){ if (i < n) x.classList.add('on'); else x.classList.remove('on'); });
    }
    function down(e, b){
      nope = false;
      if ((e.pointerType === 'mouse' && !narrow()) || e.isPrimary === false || e.button > 0 || H || S.cur || talking()) return;
      if (Date.now() < S.eat) { ate = S.eat; return; }                         /* 녹음 줄의 「고치기」를 두 번 눌렀다 — 줄이 걷힌 자리에 마이크가 선다 */
      var h = {id: e.pointerId, x: e.clientX, y: e.clientY, at: Date.now(), b: b, out: false};
      h.rec = open({ready: function(){ h.t0 = performance.now(); paint(h, null); }, level: function(db){ paint(h, db); }, fail: function(){ nope = true; held(h); },
                    ended: function(){ held(h); h.rec.park(); }});            /* 상한·화면 꺼짐·마이크 끊김 — 저절로 보내지 않는다 */
      if (!h.rec) return;
      H = h;
      try { h.b.setPointerCapture(h.id); } catch (x) { /* 잡지 못해도 손가락은 누른 단추에 묶인다 */ }
      h.t = setTimeout(function(){ cover(h, true); }, K().micShow);
      h.tb = setTimeout(function(){ buzz('buzz'); }, K().hold);               /* 이제 떼면 보낸다 */
    }
    function move(e){
      var h = H, dx, dy, a;
      if (!h || e.pointerId !== h.id) return;
      dx = e.clientX - h.x; dy = e.clientY - h.y;
      if (!h.el && Math.max(Math.abs(dx), Math.abs(dy)) > K().slop) cover(h, true);
      a = drift(dx, dy);
      if (a === 'lock') { buzz('buzz'); held(h); h.rec.show(); ate = Date.now() + GUARD_MS; return; }
      if (h.out !== (a === 'out')) {
        h.out = a === 'out'; buzz(h.out ? 'buzz' : 'buzzBack');
        [h.b, h.el].forEach(function(x){ if (x) { if (h.out) x.classList.add('tk-vout'); else x.classList.remove('tk-vout'); } });
        paint(h, null);
      }
      if (h.el) q1(h.el, '.vx').style.opacity = h.out ? '' : String(Math.max(0, 1 + Math.min(0, dx) / (K().micOut / 2)));      /* 마이크가 지나가는 글은 옅어지고, 취소 자리에서는 오른쪽 끝에 선다 */
      h.b.style.transform = 'translate(' + Math.max(-K().micOut, Math.min(0, dx)) + 'px,' + Math.max(-K().micLock, Math.min(0, dy)) + 'px)';
    }
    function lift(e){
      var h = H;
      if (!h || e.pointerId !== h.id) return;
      held(h);
      ate = Date.now() + GUARD_MS;
      var to = letUp(Date.now() - h.at, h.t0 === undefined ? -1 : performance.now() - h.t0, h.out);
      h.rec[to === 'send' && !seen(h.b) ? 'show' : to]();
    }
    /* 끊긴 손짓 — 보내지 않는다. 녹음을 버리지도 않고 녹음 줄로 넘긴다 */
    function cancel(e){
      var h = H;
      if (!h || e.pointerId !== h.id) return;
      held(h);
      h.rec.show();
    }
    qa(root, '.tk-mic').forEach(function(b){
      if (coarse()) {
        b.removeAttribute('data-tip');                                       /* 길게 누르기 툴팁(web/tip.js)이 녹음 위에 서지 않게 */
        b.setAttribute('aria-label', String(b.getAttribute('aria-label') || '').split(' — ')[0]);      /* 폰에는 Alt+V 가 없다 */
      }
      b.addEventListener('pointerdown', function(e){ down(e, b); });
      b.addEventListener('pointermove', move);
      b.addEventListener('pointerup', lift);
      b.addEventListener('pointercancel', cancel);
      b.addEventListener('lostpointercapture', cancel);
      b.addEventListener('contextmenu', function(e){ if (H || coarse()) e.preventDefault(); });
      b.addEventListener('click', function(e){ if (H || Date.now() < ate || (nope && e.detail)) { e.preventDefault(); e.stopPropagation(); } nope = false; });      /* 손을 뗀 뒤의 click 은 이미 한 일이다 */
    });

    /* ── 고치기로 받아쓴 글 ── 이 창이 시킨 행이 임시저장으로 서면 글 칸의 쓰던 글 뒤에 붙인다(판단 20). 못 가져오면 임시저장으로 남는다 */
    var WANT = 'talk:vedit:' + iid, wantMem = [];
    function wants(){ try { return JSON.parse(sessionStorage.getItem(WANT)) || wantMem; } catch (x) { return wantMem; } }
    function wantSet(l){ wantMem = l.slice(-10); try { sessionStorage.setItem(WANT, JSON.stringify(wantMem)); } catch (x) { /* 이 화면의 기억만 */ } }
    function want(id){ var l = wants(); id = String(id); if (l.indexOf(id) < 0) wantSet(l.concat(id)); }
    function unwant(id){ delete S.lost[id]; wantSet(wants().filter(function(x){ return x !== String(id); })); }
    function pull(){
      if (S.pulling || S.cur || !api.write()) return;
      var got1 = null;
      wants().some(function(id){
        var el = q1(api.body, '.ln.pre[data-pre="' + id + '"]');
        if (el || S.lost[id]) got1 = {id: id, el: el};
        return !!got1;
      });
      if (!got1) return;
      if (!got1.el) { putIn(got1.id, S.lost[got1.id].t, S.lost[got1.id].dur); return; }      /* 가져오다 답을 잃었는데 행이 없어졌다 — 화면에 있던 글로 */
      if (api.lock && !api.lock(true)) { setTimeout(pull, 2000); return; }     /* 글 칸의 글이 나가는 중이다 */
      S.pulling = true;
      var id = got1.id, seen = {t: (q1(got1.el, '.txt') || {}).textContent || '', dur: +attr(got1.el, 'data-voice') || 0};
      Promise.resolve(api.ready ? api.ready() : null).then(function(){ return api.post(url('keep/take'), {id: id}); }).then(function(res){
        S.pulling = false;
        if (api.lock) api.lock(false);
        if (res.status === 200 && res.j.ok) putIn(id, res.j.text || '', seen.dur);
        else if (!res.status || res.status >= 500) {
          seen.n = (S.lost[id] ? S.lost[id].n : 0) + 1; S.lost[id] = seen;
          setTimeout(function(){ api.refresh(); }, Math.min(60000, 1000 * Math.pow(2, seen.n)));
        }
        else if (S.lost[id]) putIn(id, S.lost[id].t, seen.dur);
        else { unwant(id); api.refresh(); }
      });
    }
    function putIn(id, text, dur){
      unwant(id);
      if (text && api.append) api.append(text);
      note('음성 ' + clock(dur) + ' 받아씀 · 고친 뒤 보낸다');
      var a = document.activeElement;
      if (!coarse() && (!a || a === document.body)) focus(api.write());
      api.refresh();
    }

    /* ── 키(문서 잡기 단계, 판단 27) ── 누른 채 있는 키의 되풀이는 줄이 바뀐 뒤에도 먹는다 — Ctrl+Enter 가 쓰던 글까지 보내지 않게 */
    /* 녹음 줄 밖의 글 칸이나 열린 메뉴에서 친 키인가 — 그 자리의 Ctrl+Enter 와 Esc 는 그 자리 것이다 */
    function aside(t){
      return !!t && typeof t.closest === 'function' && !t.closest('.sc-form')
        && ['input', 'textarea', 'select', '[contenteditable]', '[role=menu]'].some(function(x){ return !!t.closest(x); });
    }
    function eatKey(e){ e.preventDefault(); e.stopImmediatePropagation(); }
    document.addEventListener('keydown', function(e){
      var code = e.code || e.key, a;
      if (e.repeat && S.key && S.key === code) { eatKey(e); return; }
      if (e.isComposing || e.keyCode === 229 || e.defaultPrevented || root.isConnected === false || document.querySelector('dialog[open]')) return;
      a = keyOf(e, !!S.cur && !S.cur.o);                                     /* 녹음 줄 없는 녹음의 키는 연 쪽이 듣는다 */
      if ((a === 'send' || a === 'del') && aside(e.target)) return;
      if (!a || (a === 'start' && !usable())) { if (S.cur && !S.cur.o && e.key === 'Enter') S.key = code; return; }
      eatKey(e);
      if (e.repeat) return;
      S.key = code;
      if (a === 'start') start(); else press(a);
    }, true);
    document.addEventListener('keyup', function(e){ if (S.key === (e.code || e.key)) S.key = ''; }, true);

    /* ── 숨고 떠나고 돌아오기 ── */
    /* 앱은 앞에 있는데 이 칸만 가렸나 — 폰 껍데기에서 다른 탭으로 갔다(껍데기가 칸 문서의 `visibilityState` 를 덮는다) */
    function covered(){ try { return window.parent !== window && window.parent.document.visibilityState === 'visible'; } catch (x) { return false; } }
    function flush(){ Object.keys(S.later).forEach(function(id){ fire(id, true); }); leave(); }
    /* 지웠는데 서버가 지움을 받았는지 모르는 녹음 — 몸통이 다 나갔으면 이 화면이 사라진 뒤에도 행이 서서 갈 수 있다. 행 번호를 모르니 열쇠로 지운다 */
    function leave(){
      function tell(n, d){
        try { return !!(navigator.sendBeacon && navigator.sendBeacon(url('voice/drop', n), new URLSearchParams(Object.assign({token: tok()}, d)))); } catch (x) { return false; }
      }
      Object.keys(S.going).forEach(function(id){ if (tell(iid, {id: id})) delete S.going[id]; });
      rowsOf().forEach(function(r){
        if (r.gone && !r.dropped && !r.left && (r.out || r.rec.tried)) r.left = tell(r.rec.iid, {once: r.rec.once});
      });
    }
    document.addEventListener('visibilitychange', function(){
      if (dark()) { flush(); if (S.cur && coarse()) halt(S.cur, covered() ? 'left' : 'off'); return; }
      again(false);
      if (S.link) linked();
    });
    window.addEventListener('online', function(){ again(false); });
    window.addEventListener('pagehide', function(){
      flush();
      if (H) held(H);
      if (!S.cur) return;
      if (S.cur.phase === 'ask') { quit(S.cur); return; }
      if (S.cur.phase === 'rec') lay(S.cur, 0);
      halt(S.cur, 'left');
    });
    window.addEventListener('pageshow', function(e){ if (e.persisted) { mics(); load(); } });
    /* 단계 껍데기는 이 사건을 흉내 내 「떠나도 되나」를 묻는다 — 여기서 상태를 바꾸지 않는다 */
    window.addEventListener('beforeunload', function(e){
      var hold = (S.cur && S.cur.phase !== 'ask') || S.open > 0 || rowsOf().some(function(r){ return r.mem && !r.gone && r.st !== 'ok'; });
      if (!hold) return;
      e.preventDefault(); e.returnValue = '';
    });

    /* ── 열 때 ── 기기에 남은 이 대화의 녹음 — 하루 지난 것은 지우고(지웠다고 말한다), 못 올린 것은 올리고, 선 채 남은 것은 녹음 줄로 되살린다 */
    function load(){
      return box.all().then(function(l){
        var x = sift(l, Date.now()), old = x.old.filter(function(r){ return !r.gone; }).length;
        x.old.forEach(function(r){ box.del(r.once).catch(function(){}); });
        if (old) note('하루가 지난 못 보낸 녹음 ' + old + '개를 지웠다', {bad: true});
        x.keep.forEach(function(c){
          if (c.gone) {
            S.tomb[c.once] = 1;
            if (!c.tried) box.del(c.once).catch(function(){});
            else if (c.blob) box.put({once: c.once, iid: c.iid, at: c.at, gone: 1, tried: 1}).catch(function(){});
          } else if (String(c.iid) !== iid || S.rows[c.once] || (S.cur && S.cur.once === c.once)) return;
          else if (c.held && c.live && Math.abs(Date.now() - c.live) < LIVE_MS) { clearTimeout(S.look); S.look = setTimeout(load, c.live + LIVE_MS - Date.now() + 100); }
          else if (c.held) { if (!S.held.some(function(h){ return h.once === c.once; })) S.held.push(c); }
          else S.rows[c.once] = {rec: c, st: 'bad', fails: 0};
        });
        match(); draw(); again(false); revive();
      }, function(){ /* 보관소를 못 쓴다 */ });
    }
    function revive(){
      if (S.cur || S.trash || !S.held.length) return;
      var c = S.held.shift(), R = S.cur = {once: c.once, sid: c.sid, at: c.at, dur: c.dur, why: c.why || '', blob: c.blob, chunks: [], phase: 'cut', want: 'cut',
                                           saved: true, saving: Promise.resolve()};
      lineOn(R);
    }
    /* 홈 화면 바로 가기 `?voice=1` — 주소에서 떼고(새로 읽어도 다시 녹음하지 않게) 글 칸이 준비된 첫 조각에서 시작한다 */
    function linked(){
      if (dark()) return;
      S.link = false;
      Promise.resolve(api.ready ? api.ready() : null).then(function(){ start(); });
    }
    try {
      var u = new URL(window.location.href);
      if (u.searchParams.get('voice') === '1') {
        u.searchParams['delete']('voice');
        window.history.replaceState(window.history.state, '', u.pathname + u.search + u.hash);
        S.link = true;
      }
    } catch (x) { /* 주소를 못 읽는다 */ }

    if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) navigator.mediaDevices.addEventListener('devicechange', mics);
    entry(); mics(); load();
    if (S.link && attr(frag(), 'data-stamp')) linked();                       /* 첫 조각이 이 스크립트보다 먼저 섰다 — `tk:frag` 는 이미 지나갔다 */
  }

  if (typeof document !== 'undefined' && document.getElementById) bind(document.getElementById('sessionchat'));
})();
