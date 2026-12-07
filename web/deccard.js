(function(){
  /* 대화 면 결정 카드(이슈 #2403 판 1 Task 2 — 판단 9·10·12·15·16·17·20·21·22·32·33·36·39·42·43·45). 서버 함수
     `decision_panel.talk_card` 가 바닥 칸의 자기 칸(`.sc-decslot`)에 숨긴 채 그린 카드(`section.dc#deccard`)를 펴고 접고 넘기고,
     보기·갈래·글·그림 답을 보낸다. 질문 카드 칸(`.sc-midslot`)은 web/sessionchat.js 가 조각마다 갈아 끼우니 이 칸에는 손대지
     않고(판단 42) 보기만 한다 — 질문 카드가 서면 쓰던 답이 없을 때 카드를 접는다(판단 33).
     카드를 펼 때마다 GET 조각(`data-src`)으로 다시 받아 다른 곳에서 답한 결정을 걸러 낸다(`handle_answer` 는 열린 결정인지 보지
     않아 두 번 가면 덮어쓴다). 결정마다 쓰던 것(보기·갈래·글·그림·보내는 중·유예)은 메모리 `D` 에 들고, 보기·갈래·글은 탭의
     `sessionStorage`(`talk:dc:<이슈>`)에도 둔다(판단 32 — 그림은 새로 고침을 넘지 못한다).
     보내기를 누르면 카드는 바로 다음 결정으로 넘어가거나 닫힌다(이슈 #20050). 그 답은 카드 위 줄(`.dc-outs` — 답 하나에 한 줄)로 나가
     거기서 10초 되돌리기·지금 보내기·올린 양·저장됨·못 보냄을 보인다. 그림 없는 답은 10초 되돌리기 뒤 보낸다(판단 17 — web/swipe.js
     `defer` 와 같은 규칙: 떠나면 beacon 으로 바로). 대화 면은 밀기 엔진(swipe.js)을 싣지 않는다 — 화면 넘기기·행 밀기까지 딸려 온다.
     그림 답은 XHR multipart(`img` 파트) — 보내기·받아짐 판정(판단 43)·열림 확인·실패 글은 공유 결정 판과 같이 쓰는
     web/decsend.js(`window.esqDecSend`, 이 파일보다 먼저 싣는다) 몫이다(이슈 #2403 판 2).
     판 3(판단 13·17 꼬리·18·34): 머리 「제안대로 n건」(손대지 않은 제안만, 같은 10초 되돌리기 뒤 `accept-proposals` 한 번), 아래 줄
     이어 발사 스위치(화면을 떠나지 않고 fetch), 다 답함 줄 「다음 결정 #번호」(서버가 조각 `data-next` 에 싣는다).
     판 3 Task D(판단 22·23·32·40, 2회차 판단 10~13): 상한(조각 `data-max-*`)을 넘으면 그림 줄 맨 위 막는 줄·그 결정 보내기 잠금,
     미리보기 못 하는 칸은 형식·크기, HEIC 알림 줄(판정·글은 web/decsend.js), 카드 위 끌어 놓기, 카드 숫자 키(`keyOf` — 정보 면
     `answerRow` 와 같은 뜻: 1~9 그 보기·d 제안대로, 잡기 단계), 고른 그림은 IndexedDB(`watchdog-talk`·`draft` 의 `talk:dc:<이슈>`)에도
     두어 새로 고침 뒤 되살린다.
     순수 함수 `pick`·`modeOf`·`goLabel`·`fields`·`sendText`·`bulkOf`·`wordOf`·`keyOf` 는 `window.esqDecCard` 로 내놓는다(tests/test_deccard_js.py 가 node 위에서
     부르고, 보낼 칸이 web/decpanel.js `posts` 의 결정 한 건 꼴과 같은지 견준다). */
  if (window.esqDecCard) return;

  /* ── 순수 함수 ── */
  function get(entries, name){
    for (var i = 0; i < entries.length; i++) if (entries[i][0] === name) return String(entries[i][1]);
    return null;
  }
  /* 결정 한 장의 고른 상태 — m: 장 메타 {did, kind 'bundle'|'opt'|'free', prop('b'|번호|''), sq(현 상태 유지 번호|''), nq(물음 수),
     def({필드: 서버가 미리 고른 값})}, entries: 고른 라디오 [[이름, 값]…]. decpanel.js `state` 와 같은 뜻이다 */
  function pick(m, entries){
    var p = 'd' + m.did + '_', n = +m.nq || 1, def = m.def || {};
    var s = {kind: m.kind, n: n, picked: 0, changed: false, sq: false, sqv: '', prop: String(m.prop || ''), fields: {}};
    var sqv = m.sq ? get(entries, p + 'sq') : null;
    if (sqv) { s.sq = true; s.sqv = sqv; }
    if (m.kind === 'bundle') {
      for (var i = 0; i < n; i++) {
        var v = get(entries, p + 'b' + i);
        if (v === null || v === '') continue;
        s.picked++; s.fields['b' + i] = v;
        if (def['b' + i] == null || String(def['b' + i]) !== v) s.changed = true;
      }
    } else if (m.kind === 'opt') {
      var o = get(entries, p + 'opt');
      if (o) { s.picked = 1; s.fields.opt = o; if (s.prop !== o) s.changed = true; }
    }
    return s;
  }
  function complete(s){ return s.sq || (s.kind !== 'free' && s.picked >= s.n); }
  /* 제안 그대로 — 제안이 현 상태 유지면 그 상자가 켜진 채인 것도 제안 그대로다(decpanel.js `same`) */
  function same(s){
    if (!complete(s) || !s.prop) return false;
    if (s.sq) return s.sqv === s.prop;
    return !s.changed;
  }
  /* 글·그림이 어디로 가나(판단 15) — o: {chosen(사람이 누른 갈래|''), touched(사람이 이 결정의 보기를 만졌다)}.
     보기를 다 고르지 않았으면 「보기 대신」, 사람이 누른 갈래는 지킨다, 사람이 보기를 직접 골랐으면 「덧붙임」, 서버가 미리 고른
     제안을 손대지 않았으면 「보기 대신」(제안을 말없이 받아들이지 않는다) */
  function modeOf(s, o){
    o = o || {};
    if (!complete(s)) return 'free';
    if (o.chosen === 'free' || o.chosen === 'attach') return o.chosen;
    return o.touched ? 'attach' : 'free';
  }
  /* 보내기 이름과 잠김(판단 14·16·29) — o: {draft(글·그림이 있다), mode}. 공유 판 `decision_panel.go_label` 규칙에 「글·그림으로
     답하기」를 더했다. 서버가 처음 그린 이름(`card_go`)과 같은 글이 나와야 한다 */
  function goLabel(s, o){
    o = o || {};
    if (o.draft && o.mode === 'free') return {t: '글·그림으로 답하기', off: false};
    if (s.sq) return {t: '현 상태 유지로 답하기', off: false};
    if (s.kind === 'free') return {t: '글·그림으로 답하기', off: true};
    if (s.picked < s.n) return {t: '물음 ' + s.n + '개 중 ' + s.picked + '개 골랐다', off: true};
    var c = s.n > 1 ? ' (물음 ' + s.n + ')' : '';
    return {t: (same(s) && !o.draft ? '제안대로 답하기' : '고른 대로 답하기') + c, off: false};
  }
  /* `/decisions/<id>/answer` 에 실을 칸(token 은 부르는 쪽이 앞에 붙인다) — o: {mode, text, imgs(장 수)}. 「보기 대신」이면 글만
     (그림만이면 빈 목록 — 서버가 「(그림으로 답했다)」로 받는다), 아니면 decpanel.js `posts` 의 결정 한 건 꼴: 현 상태 유지
     `opt=<번호>&sq=1`(+`text`), 묶음 `b0..`(+`note`), 한 물음 `opt`(+`text`) */
  function fields(m, s, o){
    o = o || {};
    var t = String(o.text || '').trim(), draft = !!t || (o.imgs || 0) > 0, out = [];
    if (draft && o.mode === 'free') { if (t) out.push(['text', t]); return out; }
    if (s.sq) { out.push(['opt', s.sqv], ['sq', '1']); if (t) out.push(['text', t]); }
    else if (m.kind === 'bundle') {
      for (var i = 0; i < s.n; i++) out.push(['b' + i, s.fields['b' + i]]);
      if (t) out.push(['note', t]);
    } else if (m.kind === 'opt') { out.push(['opt', s.fields.opt]); if (t) out.push(['text', t]); }
    return out;
  }
  /* 보낼 길 — 손대지 않은 제안이고 글·그림이 없으면 `accept-proposals` 한 건(`d=<id>:<번호>`, 묶음 `d=<id>:b` — 서버가 제안을
     다시 재고 열린 결정에만 답한다, decpanel.js `posts` 와 같은 갈래), 아니면 `answer` 칸(`fields`) */
  function plan(m, s, o){
    o = o || {};
    var draft = !!String(o.text || '').trim() || (o.imgs || 0) > 0;
    if (!draft && same(s)) return {accept: true, d: m.did + ':' + (m.kind === 'bundle' ? 'b' : s.prop)};
    return {accept: false, pairs: fields(m, s, o)};
  }
  /* 「보낼 답 —」 뒤 글(판단 29, 서버 `card_send` 와 같다) — o: {heads(고른 보기 머리, 물음 차례), sqHead} */
  function sendText(s, o){
    o = o || {};
    var heads = o.heads || [];
    if (s.sq) return o.sqHead || '';
    if (s.kind === 'bundle') return s.picked < s.n ? '물음 ' + s.n + '개 중 ' + s.picked + '개 골랐다' : heads.join(' · ');
    if (s.kind === 'opt' && s.picked) return heads[0] + (s.fields.opt === s.prop ? ' (제안)' : '');
    return '고른 보기 없음';
  }
  /* 「제안대로 n건」(판단 13) — items: 장마다 {m(장 메타), entries(고른 라디오), open, parked(밀어 둠), draft(글·그림이 있다),
     busy(유예·보내는 중·받아짐)}. 넣는 것: 열렸고 밀어 두지 않았고 서버 제안이 있고 한가하며, 고른 것이 제안 그대로이고 글·그림이
     없는 결정. 같은 자격인데 보기를 바꿨거나 글·그림을 쓴 결정은 「손댄」 것으로 센다(툴팁·유예 줄의 「손댄 k건은 빠짐」).
     돌려줌 {dids(결정 id 글, 장 차례), skipped(손댄 수)} */
  function bulkOf(items){
    var dids = [], skipped = 0;
    (items || []).forEach(function(it){
      var m = it.m || {};
      if (!it.open || it.parked || it.busy || !m.prop) return;
      if (!it.draft && same(pick(m, it.entries || []))) dids.push(String(m.did)); else skipped++;
    });
    return {dids: dids, skipped: skipped};
  }
  /* 머리 세션 낱말(서버 `decision_panel.session_word` 와 같다) — 이어 발사 스위치를 누른 뒤 다시 짓는다 */
  function wordOf(live, wait){ return live ? '세션이 답을 기다린다' : wait ? '답하면 세션이 이어 뜬다' : '답은 다음 회차가 읽는다'; }
  /* 카드 숫자 키(판단 40, 2회차 판단 13) — 정보 면 결정 카드(web/keys.js `answerRow`)와 같은 뜻: 1~9 는 그 번호 보기, d 는 제안대로.
     o: {ch(키 글자 — kbdbase `ch`), mod(Ctrl·Alt·Meta), open(카드가 펴졌다), typing(글 칸에 쓰는 중), dialog(겹창이 열렸다),
     locked(그 결정이 유예·올리는 중, 방금 답한 직후, 누르고 있는 키)}. 돌려줌: ''(카드 키가 아니다 — 셸 키로 흘린다) · 'lock'(카드 키지만 지금은
     받지 않는다 — 셸 키로도 흘리지 않는다) · 'prop' · '1'..'9' */
  function keyOf(o){
    o = o || {};
    var c = String(o.ch || '');
    if (!/^[1-9d]$/.test(c) || o.mod || !o.open || o.typing || o.dialog) return '';
    if (o.locked) return 'lock';
    return c === 'd' ? 'prop' : c;
  }
  /* 여는 주소 조각(판단 9, 이슈 #2406 W5) — `#dec`·`#dec-<id>`·`#dec-<id>-o<보기 번호>`(알림 단추가 그 보기를 미리 고른 채 연다).
     돌려줌: {did(''이면 첫 열린 결정), o(보기 번호, 없으면 0)} 또는 null(결정 카드 주소가 아니다) */
  function hashOf(h){
    var m = /^#dec(?:-(\d+)(?:-o(\d{1,3}))?)?$/.exec(h || '');
    return m ? {did: m[1] || '', o: m[2] ? +m[2] : 0} : null;
  }
  window.esqDecCard = {pick: pick, modeOf: modeOf, goLabel: goLabel, fields: fields, plan: plan, sendText: sendText, bulkOf: bulkOf,
                       wordOf: wordOf, keyOf: keyOf, hashOf: hashOf};

  /* ── 화면 ── */
  var root = document.getElementById ? document.getElementById('sessionchat') : null;
  if (!root || !root.classList || !root.classList.contains('talk')) return;
  var slotEl = root.querySelector('.sc-decslot');
  if (!slotEl) return;
  var iid = root.getAttribute('data-iid') || '';
  var midslot = root.querySelector('.sc-midslot');
  var WDB = window.WD_BASE || '';
  var KEY = 'talk:dc:' + iid;
  var X = window.esqDecSend;
  if (!X) return;                 /* 보내기 공용이 없으면 카드는 숨은 채다(판단 35 — JS 없이 답하는 길은 정보 면) */
  var GONE = X.GONE;
  var card = null, open = false, curDid = '', qnote = false, cqUp = false, lastN = 0, stale = false;
  /* 조각 받기 — fetching: 받는 중, seq: 마지막에 건 것만 쓴다(사람이 연 것이 뒤에서 맞추던 것을 밀어낸다), again: 받는 중에 또 맞출
     일이 생겼다. lastNext·lastWord: 다 답함 줄의 「다음 결정」·세션 낱말 — 열린 결정이 없어지면 조각이 빈 글이라 마지막으로 받은 값을
     든다, wmsg: 이어 발사 스위치가 거절됐을 때 알림 글 */
  var fetching = false, seq = 0, again = false, lastNext = '', lastWord = '', wmsg = '';
  var D = {};   /* 결정 id → {sel, touched, mode, text, imgs, msg, failed, stopped, grace(나가는 중인 줄 — G 의 하나), done, at(끝난 때)} */
  /* 카드 밖 줄(이슈 #20050) — {kind, dids, names([{addr, title}]), how, bulk, …}. kind: 'wait'(유예 → sent 보내는 중 → saved 저장됨) ·
     'up'(그림 올리는 중) · 'left'(떠날 때 beacon 으로 냈다) · 'fail'(못 보냈다) · 'gone'(다른 곳에서 이미 답했다) */
  var G = [], lastGo = 0;         /* lastGo: 마지막으로 답한 때 — 바로 뒤 둘째 누름이 다음 결정에 닿지 않게 */

  /* 폰 자판이 화면을 줄이게(판단 36 — 안드로이드 크롬). 셸 머리의 viewport 는 모든 화면이 같아 이 화면만 여기서 덧붙인다 */
  (function(){
    var mv = document.querySelector('meta[name=viewport]'), c = mv ? mv.getAttribute('content') || '' : '';
    if (mv && c.indexOf('interactive-widget') < 0) mv.setAttribute('content', c + ',interactive-widget=resizes-content');
  })();

  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  /* 입력 표지(이슈 #20004 설계 2.6) — web/fresh.js 의 window.wdFresh(pendPut·pendDone·pure.hhmm). 셸 번들이 이 파일 뒤에 실리니
     부를 때마다 찾는다. 유예를 걸면 같은 브라우저의 다른 화면·탭 결정 행에 「답함 · 보내는 중」이 서고, 되돌리기·실패·받음에 걷힌다 */
  function fr(name, a, b){ var F = window.wdFresh; if (F && typeof F[name] === 'function') { try { F[name](a, b); } catch (x) {} } }
  function hm(at){ var F = window.wdFresh; return F && F.pure && F.pure.hhmm ? F.pure.hhmm(at) : at.toTimeString().slice(0, 5); }
  var FAIL = '못 보냈다 — 다시 눌러 주세요', SAVED_MS = 2000;
  /* 첫 누름 뒤 이 안(ms)의 둘째 누름은 빠른 두 번 누름이라 「지금 보내기」로 치지 않는다(web/swipe.js T.again 과 같은 값, 이슈 #20024) */
  var AGAIN = 600;
  /* 보내자마자 떠나도 잃지 않게 keepalive(이슈 #20024). 본문 상한이 64KB 라 긴 글은 보통 fetch 로 */
  function small(b){ return String(b).length < 60000; }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  var mb = X.mb;
  function $(s, el){ return (el || card) ? (el || card).querySelector(s) : null; }
  function $$(s, el){ return (el || card) ? [].slice.call((el || card).querySelectorAll(s)) : []; }
  function blank(){ return {sel: null, touched: false, mode: '', text: '', imgs: [], msg: null, failed: '', stopped: false, grace: null}; }
  function st(did){ return D[did] || (D[did] = blank()); }
  /* 끝난 결정 — 쓰던 것을 비운다(그림 주소도 푼다). gone: 다른 곳에서 이미 답해 보내지 않았다 */
  function finish(did, gone){
    var d = D[did];
    fr('pendDone', did);
    if (d) d.imgs.forEach(function(im){ try { if (im.url) URL.revokeObjectURL(im.url); } catch (x) {} });
    var n = blank(); n.done = true; n.gone = !!gone; n.at = Date.now();
    D[did] = n;
    var a = artOf(did);
    if (a) a.setAttribute('data-state', 'answered');   /* 조각을 다시 받기 전에도 답한 장이다 */
    store();
    keepImgs();
  }

  /* 탭 기억(판단 32) — 보기·갈래·글만 */
  function store(){
    var out = {};
    Object.keys(D).forEach(function(k){
      var d = D[k];
      if (d.done || (!d.sel && !d.mode && !d.text)) return;
      out[k] = {sel: d.sel, touched: d.touched, mode: d.mode, text: d.text};
    });
    try { if (Object.keys(out).length) sessionStorage.setItem(KEY, JSON.stringify(out)); else sessionStorage.removeItem(KEY); } catch (x) {}
  }
  (function(){
    var got = null;
    try { got = JSON.parse(sessionStorage.getItem(KEY) || 'null'); } catch (x) { got = null; }
    if (!got || typeof got !== 'object') return;
    Object.keys(got).forEach(function(k){
      var g = got[k] || {}, d = st(k);
      d.sel = g.sel && typeof g.sel === 'object' ? g.sel : null;
      d.touched = !!g.touched; d.mode = g.mode === 'free' || g.mode === 'attach' ? g.mode : ''; d.text = String(g.text || '');
    });
  })();

  /* 고른 그림 보존(판단 32 꼬리) — 결정별 고른 그림을 IndexedDB 에도 둔다(`File` 은 sessionStorage 에 못 든다). 대화 작성 줄이
     쓰는 칸(`watchdog-talk` 의 `draft`, web/sessionchat.js `idb`)에 열쇠 `talk:dc:<이슈>` 로 {결정 id: [File…]} 하나. 카드가 서면
     되살리고(`loadImgs`), 빼기·모두 빼기·받아짐·다른 곳에서 답함(`finish`)이면 고쳐 쓴다. 못 쓰는 브라우저(사생활 창 등)는 조용히
     건너뛴다 — 그때는 새로 고침하면 그림이 사라진다(지금 꼴). 되살리기 전에 고친 것은 되살린 뒤에 쓴다(덮어써 잃지 않게) */
  var imgReady = false, imgDirty = false;
  function idb(mode, f){
    try {
      if (!window.indexedDB) return;
      var rq = window.indexedDB.open('watchdog-talk', 1);
      rq.onupgradeneeded = function(){ rq.result.createObjectStore('draft'); };
      rq.onsuccess = function(){
        try {
          var db = rq.result, t = db.transaction('draft', mode);
          t.oncomplete = t.onabort = t.onerror = function(){ db.close(); };
          f(t.objectStore('draft'));
        } catch (x) { /* 못 쓴다 */ }
      };
    } catch (x) { /* 못 쓴다 */ }
  }
  function keepImgs(){
    if (!imgReady) { imgDirty = true; return; }
    var out = {}, any = false;
    Object.keys(D).forEach(function(k){ var d = D[k]; if (!d.done && d.imgs.length) { out[k] = files(d); any = true; } });
    idb('readwrite', function(os){ if (any) os.put(out, KEY); else os['delete'](KEY); });
  }
  /* 되살리기 — 아직 열린 장이고 그 결정에 고른 그림이 없을 때만. 장이 없거나 답한 결정은 버린다 */
  function loadImgs(){
    idb('readonly', function(os){
      var q = os.get(KEY);
      q.onerror = function(){ imgReady = true; };
      q.onsuccess = function(){
        var got = q.result, back = false;
        if (got && typeof got === 'object') Object.keys(got).forEach(function(k){
          var a = card ? artOf(k) : null, fl = Array.isArray(got[k]) ? got[k].filter(function(f){ return f && typeof f.size === 'number'; }) : [];
          if (!fl.length || !isOpen(a) || (D[k] && (D[k].done || D[k].grace || D[k].imgs.length))) { imgDirty = true; return; }
          var d = st(k);
          fl.forEach(function(f){ var url = ''; try { url = URL.createObjectURL(f); } catch (x) { url = ''; } d.imgs.push({file: f, url: url, fresh: false}); });
          back = true;
        });
        imgReady = true;
        if (imgDirty) { imgDirty = false; keepImgs(); }
        if (back && open) paint();
      };
    });
  }

  /* 장(article) 읽기 */
  function arts(){ return $$('.dc-cards>article.dc-d'); }
  function artOf(did){ return arts().filter(function(a){ return a.getAttribute('data-did') === String(did); })[0] || null; }
  function isOpen(a){ return !!a && a.getAttribute('data-state') === 'open'; }
  /* 사람이 아직 답하지 않은 장 — 서버에는 열렸어도 유예·올리는 중이면 답한 것으로 세고 건너뛴다(되돌리면 다시 남은 결정이다) */
  function todo(a){ var d = a ? D[a.getAttribute('data-did')] : null; return isOpen(a) && !(d && (d.grace || d.done)); }
  function saveText(){ var ta = $('[data-dc-text]'), d = curDid ? st(curDid) : null; if (ta && d && !d.done) d.text = ta.value; }
  function metaOf(a){
    var did = a.getAttribute('data-did'), def = {}, pre = 'd' + did + '_';
    $$('input[type=radio]', a).forEach(function(r){ if (r.defaultChecked) def[r.name.slice(pre.length)] = r.value; });
    return {did: did, kind: a.getAttribute('data-kind'), prop: a.getAttribute('data-prop') || '', sq: a.getAttribute('data-sq') || '',
            nq: +a.getAttribute('data-nq') || 1, def: def, addr: a.getAttribute('data-addr') || ''};
  }
  function entriesOf(a){ return $$('input[type=radio]', a).filter(function(r){ return r.checked; }).map(function(r){ return [r.name, r.value]; }); }
  function draftOf(d){ return !!String(d.text || '').trim() || d.imgs.length > 0; }
  /* 상한(판단 23) — 값은 조각의 `data-max-*`(서버 `issue_file.MAX_UPLOAD_*`). over: 넘었으면 막는 줄 글, 아니면 '' */
  function lim(){ return X.limitsOf(card); }
  function files(d){ return d.imgs.map(function(im){ return im.file; }); }
  function over(d){ return X.overText(files(d), lim()); }
  /* 막는 줄로 초점(보내기·숫자 키가 넘은 결정에 닿았을 때 — 2회차 판단 13) */
  function toLimit(){
    paint();
    var lm = $('[data-dc-lim]');
    if (lm && !lm.hidden && lm.focus) lm.focus();
  }
  function busy(d){ return !!d.grace; }
  function look(a){
    var m = metaOf(a), s = pick(m, entriesOf(a)), d = st(m.did), draft = draftOf(d);
    var mode = modeOf(s, {chosen: d.mode, touched: d.touched});
    return {m: m, s: s, d: d, draft: draft, mode: mode, L: goLabel(s, {draft: draft, mode: mode})};
  }
  function heads(a){
    var out = [], sqHead = '';
    $$('input[type=radio]', a).forEach(function(r){
      if (!r.checked) return;
      if (/_sq$/.test(r.name)) sqHead = r.getAttribute('data-head') || ''; else out.push(r.getAttribute('data-head') || '');
    });
    return {heads: out, sqHead: sqHead};
  }
  /* 쓰던 결정 답이 있나(판단 33) — 글·그림. 유예·올리는 중인 답은 카드 밖 줄에 있어 카드를 붙들지 않는다 */
  function anyDraft(){
    return Object.keys(D).some(function(k){ var d = D[k]; return todo(artOf(k)) && draftOf(d); });
  }
  /* 밀어 두기·되올리기는 화면을 옮기는 폼이라 그림을 올리는 중에는 잠근다 — 떠나면 XHR 이 끊긴다. 유예 중인 답은 떠날 때 나가니 다른
     결정의 단추는 막지 않고, 답한 그 결정의 것만 막는다 */
  function footLock(){
    var up = G.some(function(g){ return g.kind === 'up'; });
    arts().forEach(function(a){
      var d = D[a.getAttribute('data-did')], b = up || !!(d && busy(d));
      $$('.dc-foot button:not(.wait-sw)', a).forEach(function(x){
        x.disabled = b;
        if (b) x.title = '보내는 중인 답이 있다 — 끝난 뒤에 누른다'; else x.removeAttribute('title');
      });
    });
  }

  /* 서버가 그린 카드에 기억한 보기를 되얹는다 — 기억한 값이 이 장의 라디오에 다 맞을 때만 */
  function restore(){
    arts().forEach(function(a){
      var d = D[a.getAttribute('data-did')];
      if (!d || !d.sel || !isOpen(a)) return;
      var rs = $$('input[type=radio]', a), names = Object.keys(d.sel);
      var ok = names.every(function(n){ return rs.some(function(r){ return r.name === n && r.value === d.sel[n]; }); });
      if (!ok) return;
      rs.forEach(function(r){ r.checked = d.sel[r.name] === r.value; });
    });
  }
  function keepSel(a){
    var d = st(a.getAttribute('data-did')), sel = {};
    entriesOf(a).forEach(function(kv){ sel[kv[0]] = kv[1]; });
    d.sel = sel;
  }

  /* ── 그리기 ── */
  function cur(){ return artOf(curDid); }
  function head(){
    var all = arts(), i = all.indexOf(cur()), n = all.length, left = all.filter(todo).length, done = n - left;
    var bi = $('.dc-i'), bn = $('.dc-n'), dl = $('.dc-left'), dd = $('.dc-pg .dc-done'), pg = $('.dc-pg'), dn = $('.dc-pg .done');
    if (bi) bi.textContent = String(i + 1);
    if (bn) bn.textContent = String(n);
    if (dl) dl.textContent = String(left);
    if (dd) dd.textContent = String(done);
    if (dn) dn.hidden = !done;
    if (pg) pg.hidden = n < 2;
    var pv = $('[data-dc-pg="-1"]'), nx = $('[data-dc-pg="1"]');
    if (pv) pv.disabled = i <= 0;
    if (nx) nx.disabled = i >= n - 1;
  }
  function show(did){
    curDid = String(did);
    wmsg = '';
    arts().forEach(function(a){ a.hidden = a.getAttribute('data-did') !== curDid; });
    var c = $('.dc-cards');
    if (c) c.scrollTop = 0;
    drawer(false);
    var ta = $('[data-dc-text]');
    if (ta) { ta.value = st(curDid).text || ''; grow(ta); }
    head();
    seen();
    paint();
  }
  function grow(ta){ ta.style.height = 'auto'; ta.style.height = Math.min(112, Math.max(36, ta.scrollHeight)) + 'px'; }
  function drawer(on){
    var dw = $('.dc-drawer'), pl = $('[data-dc-plus]');
    if (!dw || !pl) return;
    dw.hidden = !on;
    pl.setAttribute('aria-expanded', on ? 'true' : 'false');
    var ic = pl.querySelector('.msr');
    if (ic) ic.textContent = on ? 'close' : 'add';
  }
  function setHtml(el, html){ if (el && el.innerHTML !== html) el.innerHTML = html; }
  function msgHtml(kind, ic, t){ return '<p class="dc-note ' + kind + '" role="' + (kind === 'bad' ? 'alert' : 'status') + '">' + ic + '<span>' + esc(t) + '</span></p>'; }
  /* 지금 장의 답 칸 — 알림·고른 그림·「보낼 답」·갈래·답 줄·까닭. 이미 답해 나가는 중인 장이면 그 말 한 줄만 */
  function paint(){
    var a = cur(), ans = $('.dc-ans');
    if (!ans) return;
    footLock();
    allBtn();
    if (!isOpen(a)) {
      $$('input[type=radio]', a).forEach(function(r){ r.disabled = true; });
      var dg = a ? D[a.getAttribute('data-did')] : null;
      ans.hidden = !(dg && dg.gone);
      ans.classList.toggle('dc-goneonly', !ans.hidden);
      if (!ans.hidden) setHtml($('[data-dc-msg]'), msgHtml('warn', icon('info'), GONE));
      return;
    }
    ans.hidden = false;
    ans.classList.remove('dc-goneonly');
    var k = look(a), d = k.d, m = k.m, addr = m.addr, n = d.imgs.length;
    var gg = d.grace, lock = !!gg;
    $$('input[type=radio]', a).forEach(function(r){ r.disabled = lock; });
    var qn = $('[data-dc-qnote]');
    if (qn) qn.hidden = !(qnote && cqUp);
    /* 알림 줄 — 실패(판단 21)·멈춤·그림 아닌 파일 */
    var msg = '';
    /* 앞머리가 「못 보냈다」를 이미 말한다 — 공용 글의 같은 앞말은 여기서만 뗀다(web/decsend.js 는 공유 판도 쓴다) */
    if (d.failed) msg += msgHtml('bad', icon('warning'), FAIL + ' · ' + X.failText(d.failed, n).replace(/^보내지 못했다 — /, ''));
    else if (d.stopped) msg += msgHtml('info', icon('info'), X.STOP);
    if (d.msg) msg += msgHtml('warn', icon('warning'), d.msg);
    if (wmsg) msg += msgHtml('bad', icon('warning'), wmsg);
    setHtml($('[data-dc-msg]'), gg ? '' : msg);
    /* 고른 그림(판단 20) */
    var tray = $('[data-dc-tray]'), ov = over(d);
    if (tray) {
      tray.hidden = !n || !!gg;
      var total = d.imgs.reduce(function(t, im){ return t + (im.file.size || 0); }, 0);
      setHtml($('[data-dc-cap]'), '<b class="num">' + X.countText(n, lim()) + '</b> · <span class="num">' + mb(total) + '</span>'
        + (n >= 2 ? ' · <button type="button" class="dc-clear" data-dc-clear>모두 빼기</button>' : ''));
      /* 상한을 넘으면 막는 줄이 그림 줄 맨 위(판단 23 — 고른 그림은 남고 이 결정의 보내기가 잠긴다), HEIC 알림 줄은 그 아래 */
      var lm = $('[data-dc-lim]'), hn = $('[data-dc-heic]'), ht = X.heicNote(files(d));
      if (lm) { lm.hidden = !ov; var ls = lm.querySelector('span:last-child'); if (ls && ls.textContent !== ov) ls.textContent = ov; }
      if (hn) { hn.hidden = !ht; var hs = hn.querySelector('span:last-child'); if (hs && hs.textContent !== ht) hs.textContent = ht; }
      tiles(d);
    }
    /* 넘겨 보다 돌아온 장 — 되돌리기·지금 보내기·올린 양은 카드 바로 위 그 답의 줄에 있다 */
    var gr = $('[data-dc-grace]');
    if (gr) {
      gr.hidden = !gg;
      if (gg) setHtml(gr, icon('schedule') + '<span class="t">답함 · ' + (gg.kind === 'up' ? '올리는 중 — 올린 양과 그만은 카드 위 줄에 있다'
        : gg.sent ? '보내는 중' : '아직 안 나갔다 — 되돌리기와 지금 보내기는 카드 위 줄에 있다') + '</span>');
    }
    var row = $('.dc-row'), sendP = $('[data-dc-send]'), seg = $('[data-dc-seg]'), why = $('[data-dc-why]');
    [row, sendP].forEach(function(el){ if (el) el.hidden = !!gg; });
    /* 「보낼 답」 줄과 두 갈래(판단 15) */
    var h = heads(a);
    if (sendP) setHtml(sendP, '결정 <span class="num dc-addr">' + esc(addr) + '</span> 에 보낼 답 —'
      + (k.draft ? '' : ' <b>' + esc(sendText(k.s, h)) + '</b>'));
    if (seg) {
      seg.hidden = !k.draft || !!gg;
      var fb = seg.querySelector('[data-mode=free]'), ab = seg.querySelector('[data-mode=attach]'), can = complete(k.s);
      var ah = k.s.sq ? h.sqHead : k.m.kind === 'bundle' ? '고른 조합' : h.heads[0] || '';
      if (fb) { fb.setAttribute('aria-checked', k.mode === 'free' ? 'true' : 'false'); fb.disabled = lock; }
      if (ab) {
        ab.setAttribute('aria-checked', k.mode === 'attach' ? 'true' : 'false');
        ab.disabled = lock || !can;
        setHtml(ab, '<span>' + esc(can ? '덧붙임 — 「' + ah + '」' : '보기를 고르면 덧붙일 수 있다') + '</span>');
      }
      seg.setAttribute('aria-label', '결정 ' + addr + ' 에 이 글·그림을 어떻게 보내나');
    }
    /* 답 줄 */
    var ta = $('[data-dc-text]'), plus = $('[data-dc-plus]'), go = $('[data-dc-go]');
    if (ta) {
      var place = '결정 ' + addr + ' 에 답할 글';
      if (ta.placeholder !== place) { ta.placeholder = place; ta.setAttribute('aria-label', place); }
    }
    if (plus) plus.disabled = lock;
    if (go) {
      var lab = (d.failed ? '다시 보내기 — ' : '') + k.L.t;
      go.disabled = lock || k.L.off || !!ov;
      go.setAttribute('aria-label', lab); go.title = lab;
      setHtml(go, d.failed ? icon('refresh') : icon('send'));
    }
    if (why) {
      why.hidden = !k.L.off || lock || !!ov;
      why.textContent = m.kind === 'bundle' ? '물음마다 하나씩 고르거나, 글·그림만 써서 보낸다' : '보기를 하나 고르거나, 글·그림만 써서 보낸다';
    }
    if (lock) drawer(false);
  }
  /* 머리 「제안대로 n건」(판단 13) — 지금 장들의 상태로 다시 센다. 0 이면 숨는다 */
  function bulkNow(){
    return bulkOf(arts().map(function(a){
      var d = D[a.getAttribute('data-did')] || blank();
      return {m: metaOf(a), entries: entriesOf(a), open: isOpen(a), parked: a.getAttribute('data-parked') === '1',
              draft: draftOf(d), busy: busy(d) || !!d.done};
    }));
  }
  function allBtn(){
    var b = $('[data-dc-all]');
    if (!b) return;
    var B = bulkNow(), n = B.dids.length;
    b.hidden = !n;
    if (!n) return;
    var t = '제안대로 ' + n + '건';
    if (b.textContent !== t) b.textContent = t;
    b.title = '손대지 않은 제안 ' + n + '건을 한 번에 답한다' + (B.skipped ? ' — 손댄 ' + B.skipped + '건은 빠짐' : '')
      + ' — 10초 안에 되돌릴 수 있다';
  }
  function tiles(d){
    var box = $('[data-dc-tiles]');
    if (!box) return;
    var have = [].slice.call(box.children).map(function(t){ return t._im; });
    if (have.length === d.imgs.length && have.every(function(im, i){ return im === d.imgs[i]; })) return;
    box.textContent = '';
    d.imgs.forEach(function(im, i){
      var t = document.createElement('div');
      t.className = 'dc-pic' + (im.fresh ? ' new' : '');
      t._im = im; im.fresh = false;
      t.title = im.file.name || '';
      t.innerHTML = '<span class="ph"><img alt="' + esc(im.file.name || '') + '" src="' + esc(im.url) + '"></span>'
        + '<button type="button" class="x" data-dc-x="' + i + '" aria-label="이 그림 빼기: ' + esc(im.file.name || '') + '" title="이 그림 빼기">'
        + '<span class="dot">' + icon('close') + '</span></button>';
      /* HEIC 처럼 미리보기를 못 그리는 그림은 칸에 그림 아이콘·형식·크기(판단 23 = 2회차 판단 11) */
      var img = t.querySelector('img');
      img.addEventListener('error', function(){
        var ph = t.querySelector('.ph');
        if (ph) ph.innerHTML = '<span class="np">' + icon('image') + X.npHtml(im.file) + '</span>';
        t.title = (im.file.name ? im.file.name + ' — ' : '') + X.NOPREV;
      });
      box.appendChild(t);
    });
  }
  function left(g){ return Math.max(0, Math.ceil((g.until - Date.now()) / 1000)); }

  /* ── 카드 밖 줄(이슈 #20050) ── 카드 칸 바로 위. 새 줄은 맨 아래(카드·작성 줄에 가까운 쪽)라 위 줄이 걷혀도 누르던 줄이 움직이지 않는다 */
  var outs = document.createElement('div');
  outs.className = 'dc-outs';
  outs.setAttribute('role', 'group');
  outs.setAttribute('aria-label', '보낸 답');
  outs.tabIndex = -1;
  slotEl.parentNode.insertBefore(outs, slotEl);
  function nameOf(did){
    var a = artOf(did), p = a ? a.querySelector('.dc-t') : null;
    var t = p ? [].filter.call(p.childNodes, function(x){ return x.nodeType === 3; }).map(function(x){ return x.nodeValue; }).join('').trim() : '';
    return {addr: a ? a.getAttribute('data-addr') || '' : '', title: t};
  }
  function addRow(g){
    g.el = document.createElement('div');
    g.el._g = g;
    G.push(g);
    outs.appendChild(g.el);
    rowPaint(g);
    outs.scrollTop = outs.scrollHeight;
    return g;
  }
  function delRow(g){
    var i = G.indexOf(g);
    if (i >= 0) G.splice(i, 1);
    clearInterval(g.iv);
    if (g.el && g.el.parentNode) g.el.parentNode.removeChild(g.el);
  }
  /* 어느 결정인가 — 나가는 줄은 번호만(얇게), 걸린 줄은 하나면 제목까지 */
  function whoHtml(g, full){
    var one = g.names.length === 1 ? g.names[0] : null;
    return '결정 <b class="num">' + esc(g.names.map(function(x){ return x.addr; }).join(' · ')) + '</b>' + (full && one && one.title ? ' 「' + esc(one.title) + '」' : '');
  }
  function btn(act, t, main){ return '<button type="button" class="btn ghost' + (main ? ' main' : '') + '" ' + act + '>' + t + '</button>'; }
  function rowPaint(g){
    var who = g.bulk ? esc(g.how) : whoHtml(g), h;
    var bad = g.kind === 'fail', gone = g.kind === 'gone';
    g.el.className = 'dc-out' + (bad ? ' bad' : gone ? ' warn' : g.saved ? ' ok' : '');
    if (bad || gone) g.el.setAttribute('role', 'alert'); else g.el.removeAttribute('role');
    g.el.title = g.names.map(function(x){ return x.addr + ' ' + x.title; }).join('\n');
    if (bad) h = icon('warning') + '<span class="t">' + whoHtml(g, true) + ' 못 보냈다 — ' + esc(g.why) + '</span>' + btn('data-dc-reopen', '다시 열기', true);
    else if (gone) h = icon('info') + '<span class="t">' + whoHtml(g, true) + ' ' + esc(GONE.replace(/^이 결정은 /, '')) + '</span>' + btn('data-dc-close', '닫기');
    else if (g.saved) h = icon('check') + '<span class="t">' + who + ' <span class="s">저장됨 ' + esc(hm(g.saved)) + '</span></span>';
    else if (g.kind === 'left') h = icon('schedule') + '<span class="t">' + who + ' <span class="s">화면을 떠날 때 보냈다</span></span>';
    else if (g.kind === 'up') h = icon('schedule') + '<span class="t">' + who + ' <span class="s">그림 ' + g.n + '장 올리는 중</span> <span class="s num dc-up"></span></span>'
      + '<span class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-label="올린 양"><i></i></span>'
      + '<button type="button" class="btn ghost" data-dc-abort title="올리기를 멈춘다 — 답도 그림도 나가지 않고 고른 그림은 남는다">그만</button>';
    else h = icon('schedule') + '<span class="t">' + who + (g.bulk ? '' : ' ' + esc(g.how)) + ' 답함' + (g.skipped ? ' · 손댄 ' + g.skipped + '건은 빠짐' : '')
      + ' <span class="s">' + (g.sent ? '보내는 중' : '<b class="num dc-left-s">' + left(g) + '</b>초 뒤 보냄') + '</span></span>'
      + (g.sent ? '' : btn('data-dc-undo', '되돌리기') + btn('data-dc-now', '지금 보내기', true));
    setHtml(g.el, h);
    if (g.kind === 'up') progress(g);
  }
  function progress(g){
    var total = g.total || 1, p = Math.min(100, Math.round(g.loaded / total * 100));
    var bar = g.el.querySelector('.bar'), txt = g.el.querySelector('.dc-up');
    if (!bar || !txt) return;
    txt.textContent = mb(g.loaded) + ' / ' + mb(total);
    bar.firstChild.style.width = p + '%';
    bar.setAttribute('aria-valuenow', String(p));
  }
  /* 못 보낸 결정을 카드에서 봤으면(그 장에 같은 까닭이 선다) 줄에서 뺀다 */
  function seen(){ if (open) unfail(curDid); }
  function unfail(did){
    G.slice().forEach(function(g){
      var i = g.kind === 'fail' ? g.dids.indexOf(String(did)) : -1;
      if (i < 0) return;
      g.dids.splice(i, 1); g.names.splice(i, 1);
      if (g.dids.length) rowPaint(g); else delRow(g);
    });
  }
  /* 줄이 바뀐 뒤 카드의 수·잠금·띠를 맞춘다 */
  function redraw(){ if (card) { head(); paint(); } band(); }

  /* 머리 띠(판단 28) — 「남은 결정 n건 · m건 중 k건 답함」. 카드가 펴지면 숨는다(CSS `.dc-on`) */
  function band(){
    var b = root.querySelector('a.tk-dec');
    if (!b) return;
    var all = card ? arts() : [], n = all.filter(todo).length, done = all.length - n;
    b.hidden = !n;
    b.setAttribute('aria-expanded', open ? 'true' : 'false');
    var dn = b.querySelector('.tk-decn'), dd = b.querySelector('.tk-decd');
    if (dn && dn.firstChild && dn.firstChild.nodeType === 3) dn.firstChild.nodeValue = '남은 결정 ' + n + '건';
    if (dd) dd.textContent = done ? ' · ' + all.length + '건 중 ' + done + '건 답함' : '';
  }
  function clearHash(){
    try { if (hashOf(location.hash)) history.replaceState(history.state, '', location.pathname + location.search); } catch (x) {}
  }

  /* ── 펴기·접기(판단 9·10·45) ── */
  function adopt(html, t0, soft){
    /* 새 카드를 칸에 — 쓰던 글은 D 에 이미 있다. 그려 둔 카드가 있으면 머리와 장만 갈고 답 칸(글 칸·[+] 서랍의 파일 입력)은
       그대로 둔다: 폰은 사진·카메라 고르기 창을 여는 동안 화면을 숨김으로 알리고, 그때 입력 칸이 떨어지면 고른 사진을 잃는다 */
    var tpl = document.createElement('template');
    tpl.innerHTML = String(html);
    var nc = tpl.content.querySelector('section.dc');
    if (!nc) return false;
    var ans = card && card.isConnected ? card.querySelector('.dc-ans') : null;
    if (ans) {
      /* soft(뒤에서 맞추기): 사람이 읽거나 고르던 장은 그대로 두고 둘레만 간다 — 굴린 자리·펼친 글·초점을 잃지 않게 */
      var keep = soft && open && isOpen(cur()) ? cur() : null, box = $('.dc-cards'), nb = nc.querySelector('.dc-cards');
      var twin = keep && nb ? [].filter.call(nb.children, function(x){ return x.getAttribute('data-did') === curDid && isOpen(x); })[0] : null;
      var o = card.querySelector('.dc-head'), n = nc.querySelector('.dc-head');
      if (o && n) o.parentNode.replaceChild(n, o);
      if (twin) {
        var at = false;
        [].slice.call(box.children).forEach(function(x){ if (x !== keep) box.removeChild(x); });
        [].slice.call(nb.children).forEach(function(x){
          if (x === twin) { at = true; return; }
          x.hidden = true;
          if (at) box.appendChild(x); else box.insertBefore(x, keep);
        });
      } else if (box && nb) box.parentNode.replaceChild(nb, box);
      [].forEach.call(nc.attributes, function(at){ if (at.name !== 'hidden') card.setAttribute(at.name, at.value); });
      var tk = card.querySelector('input[name=token]'), nt = nc.querySelector('input[name=token]');
      if (tk && nt) tk.value = nt.value;
    } else {
      slotEl.textContent = '';
      slotEl.appendChild(nc);
      card = nc;
    }
    lastN = arts().length;
    lastNext = card.getAttribute('data-next') || '';
    lastWord = card.getAttribute('data-word') || '';
    /* 여기서 답한 결정이 열린 채로 왔다 — 답이 받아지기 전에 뜬 조각이면 답한 장으로 두고, 뒤에 뜬 조각이면 다시 열린 결정이다 */
    arts().forEach(function(a){
      var did = a.getAttribute('data-did'), d = D[did];
      if (!isOpen(a) || !d || !d.done) return;
      if (t0 > d.at) D[did] = blank(); else a.setAttribute('data-state', 'answered');
    });
    restore();
    /* 새 장들은 서버가 고른 첫 열린 결정만 보인다 — 보던 장이 아직 있으면 그 장을 보인 채로 둔다 */
    if (curDid && artOf(curDid)) arts().forEach(function(a){ a.hidden = a.getAttribute('data-did') !== curDid; });
    return true;
  }
  function firstOpen(after){
    var all = arts(), i, start = 0;
    if (after) { var at = all.map(function(a){ return a.getAttribute('data-did'); }).indexOf(String(after)); start = at + 1; }
    for (i = start; i < all.length; i++) if (todo(all[i])) return all[i].getAttribute('data-did');
    for (i = 0; i < all.length; i++) if (todo(all[i])) return all[i].getAttribute('data-did');
    return '';
  }
  function pickDid(want){
    var a = want ? artOf(want) : null;
    if (a) return want;
    return curDid && todo(artOf(curDid)) ? curDid : firstOpen('');
  }
  function unfold(focus){
    if (!card) return;
    open = true;
    card.hidden = false;
    root.classList.add('dc-on');
    band();
    var ta = $('[data-dc-text]');
    if (ta) grow(ta);
    seen();
    paint();
    if (focus) { var f = $('[data-dc-fold]'); if (f && f.focus) f.focus(); }
  }
  function fold(focus){
    saveText();
    open = false; qnote = false;
    if (card) card.hidden = true;
    root.classList.remove('dc-on');
    drawer(false);
    band();
    clearHash();
    if (focus) { var b = root.querySelector('a.tk-dec'); if (b && !b.hidden && b.focus) b.focus(); }
  }
  /* 다 답했다(판단 17) — 카드를 접고 「결정 n건 답함 — 세션 낱말 · 다음 결정 #번호 · 결정 목록」 한 줄. 다음 결정은 마지막으로 받은
     조각의 `data-next`(결정 화면 열림 목록 차례, 판단 34) — 없으면 그 링크를 안 단다 */
  function allDone(n){
    fold(false);
    card = null;
    var word = lastWord;
    var w = word === '세션이 답을 기다린다' ? '산 세션에 전했다' : word;
    var nx = /^\d+$/.test(lastNext) && lastNext !== String(iid) ? lastNext : '';
    slotEl.innerHTML = '<p class="dc-doneline" role="status">' + icon('check_circle') + '<span class="t">결정 ' + n + '건 답함'
      + (w ? ' — ' + esc(w) : '') + '</span>'
      + (nx ? '<a class="dc-next" href="' + esc(WDB + '/issues/' + nx + '/talk#dec') + '">다음 결정 #' + nx + icon('chevron_right') + '</a>' : '')
      + '<a href="' + esc(WDB + '/decisions') + '">결정 목록</a></p>';
    band();
  }
  function src(){ return (card && card.getAttribute('data-src')) || (WDB + '/issues/' + iid + '/talk/deccard'); }
  /* 조각을 다시 받아 칸을 바꾼다 — then(있음 true|없음 false|받지 못함 null). soft: 뒤에서 맞추는 것(`sync`) */
  function refetch(then, soft){
    var my = ++seq, t0 = Date.now();
    fetching = true;
    var end = function(html){
      if (my !== seq) return;                      /* 뒤에 건 것이 대신한다 */
      fetching = false;
      var ok = null;
      if (html !== null) {
        G.slice().forEach(function(g){ if (g.kind === 'left' && g.at <= t0) delRow(g); });
        if (String(html).trim()) ok = adopt(html, t0, soft);
        else { ok = false; if (lastN) allDone(lastN); else { slotEl.textContent = ''; card = null; fold(false); } }
      } else if (G.some(function(g){ return g.kind === 'left'; })) stale = true;
      then(ok);
      if (again) { again = false; sync(); }
    };
    fetch(src(), {credentials: 'same-origin'}).then(function(r){
      if (!r.ok) throw new Error(String(r.status));
      return r.text();
    }).then(end, function(){ end(null); });
  }
  /* 뒤에서 맞추기 — 답이 받아졌거나 다른 곳에서 답한 것을 알았을 때. 사람이 보던 장은 옮기지 않는다. 쓰던 결정이 그사이 다른 곳에서
     답해졌으면 줄로 알린다 */
  function sync(){
    if (fetching) { again = true; return; }
    saveText();
    var did = curDid, was = open && todo(cur()) && draftOf(st(did)) ? nameOf(did) : null;
    refetch(function(ok){
      if (was && ok !== null && !isOpen(artOf(did)) && !st(did).done) { finish(did, true); addRow({kind: 'gone', dids: [did], names: [was]}); }
      if (!card) { band(); return; }
      /* 다시 받지 못했다 — 서버는 받았으니(장마다 답함 표식) 남은 것이 없으면 한 줄로 */
      if (ok === null && !arts().some(isOpen)) { allDone(lastN); return; }
      if (!cur()) { var nx = firstOpen(''); if (nx) show(nx); else fold(false); }
      redraw();
    }, true);
  }
  /* 알림 단추로 온 보기(이슈 #2406 W5, `#dec-<id>-o<n>`) — 그 보기를 미리 고른다. 답은 보내지 않는다(사람이 한 번 더 누른다).
     사람이 이미 이 결정의 보기를 만졌거나 그 번호의 보기가 없으면(묶음 결정·범위 밖) 손대지 않는다. 고르는 규칙은 보기를 손으로
     눌렀을 때(`change`)와 같다 — 현 상태 유지 상자와 다른 보기는 함께 켜지지 않는다 */
  function preselect(did, o){
    var a = artOf(did);
    if (!o || !todo(a) || st(did).touched) return;
    var rs = $$('input[type=radio]', a);
    var t = rs.filter(function(r){ return (r.name === 'd' + did + '_opt' || r.name === 'd' + did + '_sq') && r.value === String(o); })[0];
    if (!t) return;
    var sq = /_sq$/.test(t.name);
    rs.forEach(function(r){ if (r !== t && r.checked && (sq || /_sq$/.test(r.name))) r.checked = false; });
    t.checked = true;
    st(did).touched = true;
    keepSel(a); store();
  }
  /* 연다 — want: 결정 id(`#dec-<id>`·흐름 줄) 또는 ''(첫 열린 결정), explicit: 사람이 눌렀다(질문 카드가 있으면 알림 줄),
     o: 미리 고를 보기 번호(알림 단추 — 없으면 0) */
  function openCard(want, explicit, o, then){
    refetch(function(ok){
      if (then) then(ok);
      if (ok === false) return;
      if (ok === null && !card) return;           /* 못 받았고 그려 둔 카드도 없다 */
      var did = pickDid(want);
      if (!did) {                                  /* 남은 결정이 없다 — 나가는 중인 답이 있으면 그 줄이 말한다 */
        if (arts().some(isOpen)) fold(false); else allDone(lastN);
        return;
      }
      if (o && String(did) === String(want)) preselect(did, o);
      show(did);
      /* 질문 카드가 서 있으면 질문 카드가 먼저(판단 10) — 주소로 온 것은 띠로 두고, 사람이 누른 것은 펴되 알림 줄을 단다 */
      if (cqUp && !explicit && !anyDraft()) { band(); return; }
      if (cqUp) qnote = true;
      unfold(explicit);
    });
  }
  /* 되돌리기·[그만]·「다시 열기」 — 그 결정 장이 고른 보기와 쓴 글 그대로 선다. 그려 둔 카드가 있으면 받지 않고 바로 편다 */
  function back(did, name){
    lastGo = 0;
    if (card && isOpen(artOf(did))) {
      if (open) saveText();
      if (cqUp) qnote = true;
      show(did);
      unfold(true);
      return;
    }
    openCard(did, true, 0, function(ok){
      if (ok === null && !card) { addRow({kind: 'fail', dids: [String(did)], names: [name], why: '결정 카드를 받지 못했다'}); return; }
      if (!isOpen(artOf(did))) { finish(did, true); addRow({kind: 'gone', dids: [String(did)], names: [name]}); }
    });
  }
  /* 답한 장을 떠난다(이슈 #20050) — 다음 결정이 있으면 바로 그 장, 없으면 카드를 닫는다. 초점을 보내기 단추에 두지 않는다: 누르고 있는
     Enter 가 다음 결정까지 답하지 않게, 화면 읽기는 새 장을 읽게 */
  function step(did){
    var had = card.contains(document.activeElement), next = firstOpen(did), a;
    if (next) {
      show(next); band();
      a = cur();
      if (had && a) { a.tabIndex = -1; a.focus({preventScroll: true}); }
      return;
    }
    fold(false);
    if (had) outs.focus({preventScroll: true});
  }
  function hashDid(){ return hashOf(location.hash); }

  /* ── 그림 더하기(판단 22) ── */
  function add(list){
    var a = cur();
    if (!isOpen(a)) return;
    var d = st(curDid);
    if (busy(d)) return;
    var others = [];
    [].forEach.call(list || [], function(f){
      if (X.isImage(f)) {
        var url = '';
        try { url = URL.createObjectURL(f); } catch (x) { url = ''; }
        d.imgs.push({file: f, url: url, fresh: true});
      } else others.push(f.name || '이름 없음');
    });
    d.msg = others.length ? '그림이 아닌 파일 ' + others.length + '개(' + others.join(', ') + ')는 빼 두었다 — 답에는 그림만 붙는다' : null;
    d.failed = ''; d.stopped = false;
    keepImgs();
    drawer(false);
    paint();
    var tr = $('[data-dc-tiles]');
    if (tr) tr.scrollLeft = tr.scrollWidth;
  }
  function drop(d, i){
    var im = d.imgs.splice(i, 1)[0];
    try { if (im && im.url) URL.revokeObjectURL(im.url); } catch (x) {}
  }

  /* ── 보내기(판단 17·21·43) ── */
  function answerUrl(did){ return WDB + '/decisions/' + did + '/answer'; }
  var landed = X.landed, causeOf = X.causeOf;
  function token(){ var t = card ? card.querySelector('input[name=token]') : null; return t ? t.value : ''; }
  function send(){
    var a = cur();
    if (!isOpen(a)) return;
    var k = look(a), d = k.d;
    if (d.done || busy(d) || k.L.off || Date.now() - lastGo < AGAIN) return;      /* 받아진 결정은 다시 보내지 않는다(Ctrl+Enter 도 여기로 온다) */
    if (over(d)) { toLimit(); return; }            /* 상한을 넘은 결정은 보내지 않는다(판단 23) */
    var ta = $('[data-dc-text]');
    if (ta) d.text = ta.value;
    var p = plan(k.m, k.s, {mode: k.mode, text: d.text, imgs: d.imgs.length});
    var job = {accept: p.accept, url: p.accept ? acceptUrl() : answerUrl(k.m.did),
               pairs: [['token', token()]].concat(p.accept ? [['d', p.d]] : p.pairs)};
    d.failed = ''; d.stopped = false; d.msg = null;
    unfail(k.m.did);
    fr('pendPut', iid, k.m.did);
    lastGo = Date.now();
    if (d.imgs.length) upload(k.m.did, d, job);
    else grace([k.m.did], job, {how: k.L.t.replace(/ ?답하기.*$/, '')});
    step(k.m.did);
  }
  function base(){ return WDB + '/issues/' + iid; }
  function acceptUrl(){ return base() + '/decisions/accept-proposals'; }
  /* 보내기 바로 앞 — 조각을 다시 받아 그 결정이 아직 열려 있나 본다. `handle_answer` 는 열린 결정인지 보지 않아, 오래 펴 둔
     카드가 다른 곳(정보 면·기본값 자동 답)에서 이미 답한 결정을 덮어쓸 수 있다. then(열림 true|아님 false|못 받음 null, 조각) */
  function check(did, then){ X.check(src(), did, then); }
  /* 줄 하나의 유예를 건다(낱장·「제안대로 n건」 같은 길) — 카드를 넘기거나 접어도 줄에서 돈다. 여럿이 함께 돌아도 줄마다 따로 되돌린다 */
  function grace(dids, job, o){
    var secs = +(card && card.getAttribute('data-grace')) || 10;
    /* from: 되돌리면 설 장, sent: 유예가 끝났다, out: 답이 기기를 떠났다(열림 확인 뒤 POST 또는 beacon) */
    var g = {kind: 'wait', dids: dids.map(String), names: dids.map(nameOf), how: o.how, bulk: !!o.bulk, skipped: o.skipped || 0, from: o.from || dids[0],
             at: Date.now(), until: Date.now() + secs * 1000, job: job, iv: 0, sent: false, out: false, saved: null};
    g.dids.forEach(function(did){ st(did).grace = g; });
    /* 유예를 끝내고 보낸다 — 시간 만료와 「지금 보내기」가 같은 길이라 겹쳐도 한 번만 나간다 */
    g.go = function(){
      if (g.sent || G.indexOf(g) < 0) return;
      clearInterval(g.iv);
      g.sent = true;
      rowPaint(g); redraw();
      if (g.bulk) bulkPost(g); else post(g);
    };
    g.iv = setInterval(function(){
      if (Date.now() >= g.until) { g.go(); return; }
      var el = g.el.querySelector('.dc-left-s'), t = String(left(g));
      if (el && el.textContent !== t) el.textContent = t;
    }, 250);
    addRow(g);
  }
  /* 「지금 보내기」(이슈 #20024) — 그 줄의 답만 */
  function now(g){
    if (g.sent || !g.go || Date.now() - g.at < AGAIN) return;
    try { if (navigator.vibrate) navigator.vibrate(10); } catch (x) {}
    g.go();
  }
  /* 줄을 걷고 든 결정을 다시 남은 결정으로 */
  function release(g){
    g.dids.forEach(function(did){ var d = D[did]; if (d && d.grace === g) d.grace = null; fr('pendDone', did); });
    delRow(g);
  }
  function undo(g){
    if (g.kind !== 'wait' || g.sent) return;
    var i = g.dids.indexOf(String(g.from)), k = i < 0 ? 0 : i, to = i < 0 && card && isOpen(artOf(g.from)) ? g.from : g.dids[k];
    release(g);
    back(to, g.names[k]);
  }
  function post(g){
    var did = g.dids[0];
    check(did, function(ok){
      if (g.kind !== 'wait' || g.out) return;      /* 재는 동안 화면을 떠나 beacon 으로 이미 나갔다(`leave`) */
      if (ok === false) { settle(g, [], [did], {}); return; }
      g.out = true;
      if (g.job.accept) { bulkPost(g); return; }
      var ac = window.AbortController ? new AbortController() : null;
      var body = new URLSearchParams(g.job.pairs);
      fetch(g.job.url, {method: 'POST', credentials: 'same-origin', body: body, redirect: 'follow', keepalive: small(body),
                        signal: ac ? ac.signal : undefined}).then(function(r){
        if (r.redirected && r.ok && landed(r.url)) { if (ac) ac.abort(); settle(g, [did], [], {}); return; }
        return r.text().then(function(t){ failAll(g, causeOf(r.status, t)); });
      }).catch(function(){ if (g.kind === 'wait' && !g.saved) failAll(g, '연결이 끊겼다'); });
    });
  }
  function failAll(g, why){ var w = {}; g.dids.forEach(function(did){ w[did] = why; }); settle(g, [], [], w); }
  /* 손대지 않은 제안(하나든 「제안대로 n건」이든) — `accept-proposals` 를 JSON 으로(결정별 성패). 서버가 제안을 다시 재고 열린 결정에만
     답한다. 「이미 답했다」면 다른 곳에서 답한 것이다 */
  function bulkPost(g){
    g.out = true;
    var body = new URLSearchParams(g.job.pairs);
    fetch(g.job.url, {method: 'POST', credentials: 'same-origin', body: body, keepalive: small(body),
                      headers: {'Accept': 'application/json'}}).then(function(r){
      return r.text().then(function(t){
        var j;
        try { j = JSON.parse(t) || {}; } catch (x) { j = {error: causeOf(r.status, t)}; }
        var ok = (j.ok || []).map(String), gone = [], why = {}, said = {};
        (j.fail || []).forEach(function(x){ said[String(x.id)] = x.why; });
        g.dids.forEach(function(did){
          if (ok.indexOf(did) >= 0) return;
          if (said[did] === '이미 답했다') gone.push(did);
          else why[did] = said[did] || j.error || '서버가 받지 않았다(' + r.status + ')';
        });
        settle(g, g.dids.filter(function(did){ return ok.indexOf(did) >= 0; }), gone, why);
      });
    }).catch(function(){ if (g.kind === 'wait' && !g.saved) failAll(g, '연결이 끊겼다'); });
  }
  /* 줄 하나의 끝(낱장·묶음·그림 같은 길) — ok: 받아진 결정, gone: 다른 곳에서 이미 답한 결정, why: {결정: 못 보낸 까닭}. 받아졌으면 그
     줄에 「저장됨 HH:MM」을 2초 보이고(이슈 #20004 설계 2.6) 걷는다. 이미 답함·못 보냄은 사람이 닫거나 다시 열 때까지 남는다 */
  function settle(g, ok, gone, why){
    if (G.indexOf(g) < 0) return;
    var name = function(did){ return g.names[g.dids.indexOf(did)]; }, by = {};
    clearInterval(g.iv);
    g.dids.forEach(function(did){ fr('pendDone', did); });
    ok.forEach(function(did){ finish(did, false); });
    gone.forEach(function(did){ finish(did, true); });
    g.dids.forEach(function(did){
      if (!(did in why)) return;
      var d = st(did);
      d.grace = null; d.failed = why[did];
      if (open && curDid === did) return;    /* 그 장을 보고 있으면 그 장이 말한다 */
      (by[why[did]] = by[why[did]] || []).push(did);
    });
    if (gone.length) addRow({kind: 'gone', dids: gone, names: gone.map(name)});
    Object.keys(by).forEach(function(w){ addRow({kind: 'fail', dids: by[w], names: by[w].map(name), why: w}); });
    if (ok.length) {
      g.names = ok.map(name); g.dids = ok;
      if (g.bulk) g.how = '제안대로 ' + ok.length + '건';
      g.kind = 'wait'; g.sent = g.out = true; g.saved = new Date();
      rowPaint(g);
      setTimeout(function(){ delRow(g); sync(); }, SAVED_MS);
    } else {
      delRow(g);
      if (gone.length) sync();
    }
    redraw();
  }
  /* 떠날 때 — 유예 중인 답을 beacon 으로 바로(swipe.js `leave` 와 같다). 열렸나 미리 잴 수 없어 그대로 보내고(손대지 않은
     제안은 `accept-proposals` 라 서버가 열린 결정에만 답한다), 답을 못 받으니 보낸 것으로 친다. 카드는 여기서 다시 받지 않는다 —
     폰의 사진 고르기 창도 화면 숨김으로 오니, 돌아와 보일 때 다시 받는다(`stale`) */
  function beacon(job){
    var ok = false, body = new URLSearchParams(job.pairs);
    try { ok = !!(navigator.sendBeacon && navigator.sendBeacon(job.url, body)); } catch (x) { ok = false; }
    if (!ok) { try { fetch(job.url, {method: 'POST', credentials: 'same-origin', body: body, keepalive: true}); } catch (x) {} }
  }
  function leave(){
    G.slice().forEach(function(g){
      /* 「지금 보내기」 직후 떠나면 열림을 재는 중이라 답이 아직 안 나갔을 수 있다 — 나간 표는 `out` 이다 */
      if (g.kind !== 'wait' || g.out) return;
      clearInterval(g.iv);
      g.sent = g.out = true; g.kind = 'left'; g.at = Date.now();
      beacon(g.job);
      g.dids.forEach(function(did){ finish(did, false); });
      rowPaint(g);
      stale = true;
    });
    if (!stale) return;
    redraw();
    /* 링크를 눌렀는데 화면이 그대로다(다운로드 등) — 보임 신호가 안 오니 여기서 맞춘다 */
    setTimeout(function(){ if (stale && document.visibilityState !== 'hidden') { stale = false; sync(); } }, 3000);
  }
  /* 그림을 올리는 중에 떠나면 답이 끊긴다 — 카드가 닫혀 있어 끝난 줄 알기 쉬우니 브라우저 확인 창으로 한 번 묻는다 */
  window.addEventListener('beforeunload', function(e){
    if (G.some(function(g){ return g.kind === 'up'; })) { e.preventDefault(); e.returnValue = ''; }
  });
  document.addEventListener('visibilitychange', function(){
    if (document.visibilityState === 'hidden') leave(); else if (stale) { stale = false; sync(); }
  });
  window.addEventListener('pagehide', leave);
  /* 이 화면을 떠나는 링크·폼은 문서가 살아 있을 때 보낸다 — pagehide 의 beacon 은 잃을 수 있다(swipe.js `leaves` 와 같은 판정) */
  window.addEventListener('click', function(e){
    if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var x = e.target && e.target.closest ? e.target.closest('a[href]') : null, h = x ? x.getAttribute('href') : '';
    if (!x || !h || h.charAt(0) === '#' || x.hasAttribute('download') || (x.target && x.target !== '_self')) return;
    try { var u = new URL(x.href, location.href); if (u.protocol !== 'https:' && u.protocol !== 'http:') return;
      if (u.origin === location.origin && u.pathname === location.pathname && u.search === location.search && u.hash) return; } catch (y) { return; }
    leave();
  });
  window.addEventListener('submit', function(e){ if (!e.defaultPrevented) leave(); });

  /* 그림 답 — XHR multipart(web/decsend.js `upload`). 받아짐: 머리를 받았을 때 200 이고 302 를 따라 결정 화면에 닿았다(판단 43) */
  function upload(did, d, job){
    var total = d.imgs.reduce(function(t, im){ return t + (im.file.size || 0); }, 0);
    var g = d.grace = {kind: 'up', dids: [String(did)], names: [nameOf(did)], how: '', n: d.imgs.length, loaded: 0, total: total, h: null, saved: null};
    var on = function(){ return d.grace === g; };
    addRow(g);
    check(did, function(ok){
      if (!on()) return;                           /* 재는 동안 [그만] */
      if (ok === false) { settle(g, [], g.dids.slice(), {}); return; }
      g.h = X.upload({url: job.url, pairs: job.pairs, files: files(d),
        onProgress: function(loaded){ if (on()) { g.loaded = loaded; progress(g); } },
        onOk: function(){ if (on()) settle(g, g.dids.slice(), [], {}); },
        onFail: function(why){ if (on()) failAll(g, why); },
        onStop: function(){ if (on()) stop(g); }});
    });
  }
  /* [그만] — 줄을 먼저 걷는다(손잡이의 `stop` 이 부르는 onStop 이 이 길로 다시 오지 않게) */
  function stop(g){
    var did = g.dids[0];
    if (g.kind !== 'up' || st(did).grace !== g) return;
    release(g);
    st(did).stopped = true;
    if (g.h) g.h.stop();
    back(did, g.names[0]);
  }

  /* ── 제안대로 n건(판단 13) ── 손대지 않은 제안만 한 줄·한 유예로 묶어 `accept-proposals` 한 번. 서버가 열린 결정에만 답하니 보내기 앞
     열림 확인은 하지 않는다. 남은 결정(손댄 것·제안 없는 것)이 있으면 그 장으로, 없으면 카드를 닫는다 */
  function bulkGo(){
    var B = bulkNow(), from = curDid, pairs = [['token', token()]];
    if (!B.dids.length || Date.now() - lastGo < AGAIN) return;
    saveText();
    B.dids.forEach(function(did){
      var a = artOf(did), m = metaOf(a), d = st(did);
      pairs.push(['d', plan(m, pick(m, entriesOf(a)), {}).d]);
      d.failed = ''; d.stopped = false; d.msg = null;
      unfail(did);
      fr('pendPut', iid, did);
    });
    lastGo = Date.now();
    grace(B.dids, {accept: true, url: acceptUrl(), pairs: pairs}, {bulk: true, how: '제안대로 ' + B.dids.length + '건', skipped: B.skipped, from: from});
    if (todo(cur())) redraw(); else step(curDid);
  }

  /* ── 이어 발사 스위치(판단 18) ── 결정 화면·정보 면과 같은 폼(`decisions._wait_toggle`)을 fetch 로 — 302 는 따라가지 않는다
     (`redirect: 'manual'`, 받아짐은 opaqueredirect). 받아지면 장마다 있는 스위치와 머리 세션 낱말을 고친다 */
  function setWait(on){
    if (!card) return;
    var w = wordOf(card.getAttribute('data-live') === '1', on);
    card.setAttribute('data-wait', on ? '1' : '0');
    card.setAttribute('data-word', w);
    lastWord = w;
    var ww = $('.dc-word');
    if (ww) ww.textContent = w;
    var tip = on ? '표식을 뗀다 — 다 답해도 세션을 띄우지 않는다' : '사람이 마지막 결정에 답하면 이 이슈에 세션을 이어 띄운다';
    $$('.dc-foot .wait-sw').forEach(function(b){
      b.setAttribute('aria-checked', on ? 'true' : 'false');
      b.title = tip; b.setAttribute('data-tip', tip);
      var sw = b.querySelector('.swst');
      if (sw) { sw.textContent = on ? '켜짐' : '꺼짐'; sw.classList.toggle('on', on); }
      var inp = b.form ? b.form.querySelector('input[name=on]') : null;
      if (inp) inp.value = on ? '0' : '1';
    });
  }
  function waitToggle(btn){
    var f = btn.form, inp = f ? f.querySelector('input[name=on]') : null;
    if (!f || !inp || btn.getAttribute('aria-busy') === 'true') return;
    var want = inp.value === '1';
    btn.setAttribute('aria-busy', 'true');
    var done = function(msg){ btn.removeAttribute('aria-busy'); wmsg = msg; if (!msg) setWait(want); paint(); };
    fetch(f.getAttribute('action'), {method: 'POST', credentials: 'same-origin', body: new URLSearchParams(new FormData(f)),
                                     redirect: 'manual'}).then(function(r){
      if (r.type === 'opaqueredirect' || (r.status >= 200 && r.status < 400)) { done(''); return; }
      return r.text().then(function(t){ done('이어 발사를 바꾸지 못했다 — ' + causeOf(r.status, t)); });
    }).catch(function(){ done('이어 발사를 바꾸지 못했다 — 연결이 끊겼다'); });
  }

  /* ── 손잡이 ── */
  /* 답하자마자 카드가 넘어가거나 닫히니 빠른 두 번 누름의 둘째가 다음 결정의 보내기나 대화 작성 줄에 닿는다 — 그 짧은 동안은 되돌리기만
     받는다(잡기 단계, 이슈 #20050) */
  document.addEventListener('click', function(e){
    var t = e.target;
    if (!lastGo || Date.now() - lastGo >= AGAIN || !t || !t.closest || !root.contains(t) || t.closest('[data-dc-undo]')) return;
    e.preventDefault(); e.stopImmediatePropagation();
  }, true);
  document.addEventListener('click', function(e){
    var t = e.target, b;
    if (!t || !t.closest) return;
    /* 여는 길 — 띠(`#dec`)·흐름 「결정 카드에서 답하기」(`#dec-<id>`) */
    if ((b = t.closest('a[data-dec]')) && root.contains(b)) {
      e.preventDefault();
      openCard(b.getAttribute('data-dec') || '', true);
      return;
    }
    if ((b = t.closest('.dc-out')) && b._g) {
      var g = b._g;
      if (t.closest('[data-dc-undo]')) undo(g);
      else if (t.closest('[data-dc-now]')) now(g);
      else if (t.closest('[data-dc-abort]')) stop(g);
      else if (t.closest('[data-dc-reopen]')) { var to = g.dids[0], nm = g.names[0]; if (!card || !isOpen(artOf(to))) unfail(to); back(to, nm); }
      else if (t.closest('[data-dc-close]')) delRow(g);
      return;
    }
    if (!card || !card.contains(t)) return;
    if ((b = t.closest('[data-dc-fold]'))) { fold(true); return; }
    if ((b = t.closest('[data-dc-all]'))) { bulkGo(); return; }
    if ((b = t.closest('.wait-sw'))) { e.preventDefault(); waitToggle(b); return; }
    if ((b = t.closest('[data-dc-pg]'))) {
      var all = arts(), i = all.indexOf(cur()) + (+b.getAttribute('data-dc-pg'));
      if (i < 0 || i >= all.length) return;
      saveText();
      show(all[i].getAttribute('data-did'));
      return;
    }
    if ((b = t.closest('[data-mode]')) && !b.disabled) { st(curDid).mode = b.getAttribute('data-mode'); store(); paint(); return; }
    if ((b = t.closest('[data-dc-plus]'))) { var dw = $('.dc-drawer'); drawer(!!(dw && dw.hidden)); return; }
    if ((b = t.closest('[data-dc-x]'))) {
      var d = st(curDid);
      if (busy(d)) return;
      drop(d, +b.getAttribute('data-dc-x')); d.msg = null; keepImgs(); paint();
      return;
    }
    if ((b = t.closest('[data-dc-clear]'))) {
      var dc = st(curDid);
      while (dc.imgs.length) drop(dc, 0);
      dc.msg = null; keepImgs(); paint();
      return;
    }
    if ((b = t.closest('[data-dc-go]'))) { send(); return; }
  });
  document.addEventListener('change', function(e){
    var t = e.target;
    if (!card || !t || !card.contains(t)) return;
    if (t.matches('input[data-dc-pick]')) { add(t.files); t.value = ''; return; }
    if (t.matches('.dc-opt input[type=radio]')) {
      var a = t.closest('article.dc-d');
      if (!a) return;
      /* 현 상태 유지는 따로 고르는 상자라 — 켜면 다른 물음을 비우고, 다른 보기를 켜면 현 상태 유지를 끈다 */
      var sq = /_sq$/.test(t.name);
      $$('input[type=radio]', a).forEach(function(r){ if (r !== t && r.checked && (sq || /_sq$/.test(r.name))) r.checked = false; });
      var d = st(a.getAttribute('data-did'));
      d.touched = true;
      keepSel(a); store(); paint();
    }
  });
  document.addEventListener('input', function(e){
    var t = e.target;
    if (!card || !t || !t.matches || !t.matches('[data-dc-text]') || !card.contains(t)) return;
    var d = st(curDid);
    d.text = t.value;
    grow(t); store(); paint();
  });
  document.addEventListener('paste', function(e){
    var t = e.target;
    if (!card || !open || !t || !card.contains(t)) return;
    var cd = e.clipboardData;
    if (!cd || !cd.files || !cd.files.length) return;
    add(cd.files);
    if (!cd.getData('text/plain')) e.preventDefault();
  });
  /* Ctrl+Enter 보내기 · Esc 접기(서랍이 열려 있으면 서랍 먼저). 잡기 단계 — 셸 키(keys.js·kbdbase.js)보다 먼저 */
  document.addEventListener('keydown', function(e){
    if (!open || !card || e.isComposing) return;
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && e.target && e.target.matches && e.target.matches('[data-dc-text]')) {
      e.preventDefault(); e.stopPropagation(); if (!e.repeat) send(); return;
    }
    if (e.key !== 'Escape' || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
    if (document.querySelector('dialog[open]')) return;     /* 그림 덮개·시트가 먼저 */
    var dw = $('.dc-drawer');
    e.preventDefault(); e.stopPropagation();
    if (dw && !dw.hidden) { drawer(false); var p = $('[data-dc-plus]'); if (p && p.focus) p.focus(); return; }
    fold(true);
  }, true);
  /* 카드 숫자 키(판단 40, 2회차 판단 13) — 1~9 는 지금 장의 그 번호 보기를 고르고 보낸다(보내기 단추와 같은 길 — 그림이 없으면
     10초 되돌리기), d 는 제안대로. 단축키를 끈 화면(keys.js 가 안 실려 `window._keyActs` 가 없다)에서는 받지 않는다 — 정보 면 숫자
     키와 같은 켬·끔. 상한을 넘은 결정은 답하지 않고 막는 줄로 초점. 잡기 단계라 셸 키(keys.js 의 숫자 키 `answerRow`)는 같이 돌지 않는다 */
  document.addEventListener('keydown', function(e){
    if (!window._keyActs || e.isComposing || e.defaultPrevented) return;
    var K0 = window._kb0, t = e.target, a = cur(), d = a && isOpen(a) ? st(curDid) : null;
    var act = keyOf({ch: K0 && K0.ch ? K0.ch(e) : String(e.key || '').toLowerCase(), mod: e.ctrlKey || e.metaKey || e.altKey,
                     open: open && !!card && !!d,
                     typing: K0 && K0.isEdit ? K0.isEdit(t)
                       : !!(t && t.closest && t.closest('textarea,select,[contenteditable],input:not([type=radio]):not([type=checkbox])')),
                     dialog: !!document.querySelector('dialog[open]'), locked: !!(d && busy(d)) || e.repeat || Date.now() - lastGo < AGAIN});
    if (!act) return;
    e.preventDefault(); e.stopPropagation();
    if (act === 'lock') return;
    if (over(d)) { toLimit(); return; }
    var m = metaOf(a), rs = $$('input[type=radio]', a);
    if (act === 'prop') {
      if (!m.prop) return;
      rs.forEach(function(r){ r.checked = r.defaultChecked; });
    } else {
      /* 「현 상태 유지」는 번호가 없다(keys.js 와 같다) — 한 물음 결정의 보기만 */
      var r = m.kind === 'opt' ? rs.filter(function(x){ return x.name === 'd' + m.did + '_opt' && x.value === act; })[0] : null;
      if (!r) return;
      rs.forEach(function(x){ x.checked = x === r; });
      try { window._keyActs.used('num'); } catch (y) {}
    }
    d.touched = true;
    if (d.mode === 'free') d.mode = '';   /* 번호를 눌렀으면 그 보기로 답한다 — 글·그림은 덧붙임(판 3 실행 이탈 Task D) */
    keepSel(a); store();
    send();
  }, true);
  /* 끌어 놓기(판단 22, 데스크톱) — 펴진 카드 위로 파일을 끌어 오면 놓을 자리 표시(`dc-drop`), 놓으면 `add`(그림 아닌 파일은 경고 줄
     규칙 그대로). 파일이 아닌 끌기(글·링크)는 손대지 않는다. 대화 뿌리(web/sessionchat.js)도 놓기를 받아 작성 줄에 붙이니 잡기
     단계에서 먼저 받아 거기로 흘리지 않는다. 지금 장이 받을 수 없으면(유예·올리는 중 — 붙인 그림이 그 답에 타지 않는다, 답한 장)
     놓을 자리를 띄우지 않고 놓기는 먹는다(숨은 작성 줄에 붙거나 브라우저가 파일을 열지 않게).
     돌려줌: 'add'(붙인다) · 'eat'(카드 위 파일이지만 받지 않는다) · ''(카드 밖·파일 아님 — 손대지 않는다) */
  function dropOk(e){
    var dt = e.dataTransfer, t = e.target;
    if (!dt || !dt.types || [].indexOf.call(dt.types, 'Files') < 0) return '';
    if (!open || !card || !t || !card.contains(t)) return '';
    return isOpen(cur()) && !busy(st(curDid)) ? 'add' : 'eat';
  }
  function dropMark(on){ if (card && card.classList) card.classList.toggle('dc-drop', !!on); }
  document.addEventListener('dragover', function(e){
    var k = dropOk(e);
    dropMark(k === 'add');
    if (!k) return;
    e.preventDefault(); e.stopPropagation();
    e.dataTransfer.dropEffect = k === 'add' ? 'copy' : 'none';
  }, true);
  document.addEventListener('dragleave', function(e){
    var r = e.relatedTarget;
    if (!card || !r || !card.contains(r)) dropMark(false);
  }, true);
  document.addEventListener('drop', function(e){
    var k = dropOk(e);
    dropMark(false);
    if (!k) return;
    e.preventDefault(); e.stopPropagation();
    if (k === 'add') add(e.dataTransfer.files);
  }, true);
  document.addEventListener('dragend', function(){ dropMark(false); }, true);
  /* 질문 카드(판단 33) — 서면: 쓰던 결정 답이 없으면 카드를 접고(질문 카드가 먼저), 있으면 카드를 두고 알림 줄 */
  function watchCq(){
    var up = !!(midslot && midslot.querySelector('.cq'));
    if (up === cqUp) return;
    cqUp = up;
    if (up && open) { if (anyDraft()) qnote = true; else { fold(false); return; } }
    if (!up) qnote = false;
    if (open) paint();
  }
  if (midslot && window.MutationObserver) new MutationObserver(watchCq).observe(midslot, {childList: true, subtree: true});
  window.addEventListener('hashchange', function(){ var h = hashDid(); if (h) openCard(h.did, false, h.o); });

  /* 처음 — 페이지가 그린 카드를 잡고, `#dec`·`#dec-<id>` 로 왔으면 편다 */
  card = slotEl.querySelector('section.dc');
  if (card) { lastN = arts().length; lastNext = card.getAttribute('data-next') || ''; lastWord = card.getAttribute('data-word') || ''; restore(); curDid = pickDid(''); }
  loadImgs();
  watchCq();
  var h0 = hashDid();
  if (h0) openCard(h0.did, false, h0.o);
})();
