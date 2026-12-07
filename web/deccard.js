(function(){
  /* 대화 면 결정 카드(이슈 #2403 판 1 Task 2 — 판단 9·10·12·15·16·17·20·21·22·32·33·36·39·42·43·45). 서버 함수
     `decision_panel.talk_card` 가 바닥 칸의 자기 칸(`.sc-decslot`)에 숨긴 채 그린 카드(`section.dc#deccard`)를 펴고 접고 넘기고,
     보기·갈래·글·그림 답을 보낸다. 질문 카드 칸(`.sc-midslot`)은 web/sessionchat.js 가 조각마다 갈아 끼우니 이 칸에는 손대지
     않고(판단 42) 보기만 한다 — 질문 카드가 서면 쓰던 답이 없을 때 카드를 접는다(판단 33).
     카드를 펼 때마다 GET 조각(`data-src`)으로 다시 받아 다른 곳에서 답한 결정을 걸러 낸다(`handle_answer` 는 열린 결정인지 보지
     않아 두 번 가면 덮어쓴다). 결정마다 쓰던 것(보기·갈래·글·그림·보내는 중·유예)은 메모리 `D` 에 들고, 보기·갈래·글은 탭의
     `sessionStorage`(`talk:dc:<이슈>`)에도 둔다(판단 32 — 그림은 새로 고침을 넘지 못한다).
     그림 없는 답은 10초 되돌리기 뒤 보낸다(판단 17 — web/swipe.js `defer` 와 같은 규칙: 떠나면 beacon 으로 바로). 대화 면은 밀기
     엔진(swipe.js)을 싣지 않는다 — 화면 넘기기·행 밀기까지 딸려 오고, 유예 글은 토스트가 아니라 카드 답 줄 자리에 선다.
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
     locked(「제안대로 n건」 유예·그 결정 유예·올리는 중)}. 돌려줌: ''(카드 키가 아니다 — 셸 키로 흘린다) · 'lock'(카드 키지만 지금은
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
  var card = null, open = false, fetching = false, curDid = '', qnote = false, cqUp = false, lastN = 0, stale = false;
  /* bulkG: 「제안대로 n건」 유예(든 결정들의 `grace` 가 이 하나를 같이 가리킨다), lastNext: 다 답함 줄의 「다음 결정」 — 열린 결정이
     없어지면 조각이 빈 글이라 마지막으로 받은 값을 든다, wmsg: 이어 발사 스위치가 거절됐을 때 알림 글 */
  var bulkG = null, lastNext = '', wmsg = '';
  var D = {};   /* 결정 id → {sel, touched, mode, text, imgs, msg, failed, stopped, sending, grace, done} */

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
  function blank(){ return {sel: null, touched: false, mode: '', text: '', imgs: [], msg: null, failed: '', stopped: false, sending: null, grace: null}; }
  function st(did){ return D[did] || (D[did] = blank()); }
  /* 끝난 결정 — 쓰던 것을 비운다(그림 주소도 푼다). gone: 다른 곳에서 이미 답해 보내지 않았다 */
  function finish(did, gone){
    var d = D[did];
    fr('pendDone', did);
    if (d && d.grace) clearInterval(d.grace.iv);
    if (d) d.imgs.forEach(function(im){ try { if (im.url) URL.revokeObjectURL(im.url); } catch (x) {} });
    var n = blank(); n.done = true; n.gone = !!gone;
    D[did] = n;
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
          if (!fl.length || !isOpen(a) || (D[k] && (D[k].done || D[k].imgs.length))) { imgDirty = true; return; }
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
  function busy(d){ return !!(d.sending || d.grace); }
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
  /* 쓰던 결정 답이 있나(판단 33) — 글·그림·올리는 중·유예 중 어느 하나 */
  function anyDraft(){
    return Object.keys(D).some(function(k){ var d = D[k]; return !d.done && isOpen(artOf(k)) && (draftOf(d) || busy(d)); });
  }
  /* 밀어 두기·되올리기는 화면을 옮기는 폼이라 올리는 중·유예 중에는 잠근다 — 떠나면 XHR 이 끊긴다 */
  function footLock(){
    var b = Object.keys(D).some(function(k){ return busy(D[k]); });
    $$('.dc-foot button:not(.wait-sw)').forEach(function(x){
      x.disabled = b;
      if (b) x.title = '보내는 중인 답이 있다 — 끝난 뒤에 누른다'; else x.removeAttribute('title');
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
    var all = arts(), i = all.indexOf(cur()), n = all.length, left = all.filter(isOpen).length, done = n - left;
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
  /* 지금 장의 답 칸 — 알림·고른 그림·막대·유예·「보낼 답」·갈래·답 줄·까닭 */
  function paint(){
    var a = cur(), ans = $('.dc-ans');
    if (!ans) return;
    footLock();
    allBtn();
    if (!isOpen(a)) {
      var dg = a ? D[a.getAttribute('data-did')] : null;
      ans.hidden = !(dg && dg.gone);
      ans.classList.toggle('dc-goneonly', !ans.hidden);
      if (!ans.hidden) setHtml($('[data-dc-msg]'), msgHtml('warn', icon('info'), GONE));
      return;
    }
    ans.hidden = false;
    ans.classList.remove('dc-goneonly');
    var k = look(a), d = k.d, m = k.m, addr = m.addr, n = d.imgs.length;
    var lock = busy(d), gg = d.grace || bulkG;   /* 「제안대로 n건」 유예는 어느 장에서나 답 줄 자리에 선다 */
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
      tray.classList.toggle('dc-sending', !!d.sending);
      var total = d.imgs.reduce(function(t, im){ return t + (im.file.size || 0); }, 0);
      setHtml($('[data-dc-cap]'), '<b class="num">' + X.countText(n, lim()) + '</b> · <span class="num">' + mb(total) + '</span>'
        + (n >= 2 && !d.sending ? ' · <button type="button" class="dc-clear" data-dc-clear>모두 빼기</button>' : ''));
      /* 상한을 넘으면 막는 줄이 그림 줄 맨 위(판단 23 — 고른 그림은 남고 이 결정의 보내기가 잠긴다), HEIC 알림 줄은 그 아래 */
      var lm = $('[data-dc-lim]'), hn = $('[data-dc-heic]'), ht = d.sending ? '' : X.heicNote(files(d));
      if (lm) { lm.hidden = !ov; var ls = lm.querySelector('span:last-child'); if (ls && ls.textContent !== ov) ls.textContent = ov; }
      if (hn) { hn.hidden = !ht; var hs = hn.querySelector('span:last-child'); if (hs && hs.textContent !== ht) hs.textContent = ht; }
      tiles(d);
    }
    /* 막대(판단 21) */
    var prog = $('[data-dc-prog]');
    if (prog) {
      prog.hidden = !d.sending;
      if (d.sending) progress(d);
    }
    /* 유예(판단 17) — 답 줄 자리에 선다. 아직 안 나갔으니 「N초 뒤 보냄」이고(이슈 #20024) 나가면 「보내는 중」, 받아지면 2초
       「저장됨 HH:MM」. 「지금 보내기」는 보내기 단추가 있던 오른쪽 끝, 되돌리기는 왼쪽 끝이다. 「제안대로 n건」은 누른 머리 단추가
       「지금 보내기」가 되니(`allBtn`) 여기에는 되돌리기만 둔다 */
    var gr = $('[data-dc-grace]');
    if (gr) {
      gr.hidden = !gg;
      /* 시간이 다 되어 보내는 중이면 되돌리기를 걷는다 — 이미 나간 답을 되돌리는 척하지 않는다 */
      var how = gg ? '<b>' + esc(gg.how) + '</b> ' + (gg.sent ? '답함 · 보내는 중' : '답함') + (gg.skipped ? ' · 손댄 ' + gg.skipped + '건은 빠짐' : '') : '';
      if (gg) setHtml(gr, gg.saved ? icon('check') + '<span class="t">저장됨 ' + esc(hm(gg.saved)) + '</span>'
        : gg.sent ? icon('schedule') + '<span class="t">' + how + '</span>'
        : icon('schedule') + '<span class="t">' + how + ' · <b class="num dc-left-s">'
        + left(gg) + '</b>초 뒤 보냄 · 한 번 더 누르면 바로</span><button type="button" class="btn ghost" data-dc-undo>되돌리기</button>'
        + (gg.bulk ? '' : '<button type="button" class="btn pri" data-dc-now>지금 보내기</button>'));
      gr.classList.toggle('two', !!gg && !gg.sent && !gg.bulk);
      if (!gg || !gg.bulk) gr.style.minHeight = '';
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
      ta.readOnly = !!d.sending;
    }
    if (plus) plus.disabled = lock;
    if (go) {
      var lab = d.sending ? '보내는 중' : (d.failed ? '다시 보내기 — ' : '') + k.L.t;
      go.disabled = lock || k.L.off || !!ov;
      go.setAttribute('aria-label', lab); go.title = lab;
      if (d.sending) go.setAttribute('aria-busy', 'true'); else go.removeAttribute('aria-busy');
      setHtml(go, d.sending ? '<span class="msr dc-spin" aria-hidden="true">progress_activity</span>' : d.failed ? icon('refresh') : icon('send'));
    }
    if (why) {
      why.hidden = !k.L.off || lock || !!ov;
      why.textContent = m.kind === 'bundle' ? '물음마다 하나씩 고르거나, 글·그림만 써서 보낸다' : '보기를 하나 고르거나, 글·그림만 써서 보낸다';
    }
    if (lock) drawer(false);
  }
  /* 머리 「제안대로 n건」(판단 13) — 지금 장들의 상태로 다시 센다. 0 이거나 그 유예가 도는 동안은 숨는다 */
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
    /* 그 유예가 도는 동안은 같은 자리의 같은 단추가 「지금 보내기」다(이슈 #20024) */
    if (bulkG && !bulkG.sent) {
      b.hidden = false; b.textContent = '지금 보내기'; b.title = '남은 시간을 기다리지 않고 지금 보낸다';
      return;
    }
    b.style.minWidth = '';
    var B = bulkNow(), n = B.dids.length;
    b.hidden = !n || !!bulkG;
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
  function progress(d){
    var prog = $('[data-dc-prog]');
    if (!prog || !d.sending) return;
    var total = d.sending.total || 1, p = Math.min(100, Math.round(d.sending.loaded / total * 100));
    var bar = prog.querySelector('.bar i'), txt = prog.querySelector('.t');
    if (!bar) {
      prog.innerHTML = '<span class="t"></span><span class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-label="올린 양"><i></i></span>'
        + '<button type="button" class="btn ghost" data-dc-abort title="올리기를 멈춘다 — 답도 그림도 나가지 않고 고른 그림은 남는다">그만</button>';
      bar = prog.querySelector('.bar i'); txt = prog.querySelector('.t');
    }
    txt.innerHTML = '<b>' + d.imgs.length + '장</b> 올리는 중 <span class="num">' + mb(d.sending.loaded) + ' / ' + mb(total) + '</span>';
    bar.style.width = p + '%';
    prog.querySelector('.bar').setAttribute('aria-valuenow', String(p));
  }
  function left(g){ return Math.max(0, Math.ceil((g.until - Date.now()) / 1000)); }

  /* 머리 띠(판단 28) — 「남은 결정 n건 · m건 중 k건 답함」. 카드가 펴지면 숨는다(CSS `.dc-on`) */
  function band(){
    var b = root.querySelector('a.tk-dec');
    if (!b) return;
    var all = card ? arts() : [], n = all.filter(isOpen).length, done = all.length - n;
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
  function adopt(html){
    /* 새 카드를 칸에 — 쓰던 글은 D 에 이미 있다. 그려 둔 카드가 있으면 머리와 장만 갈고 답 칸(글 칸·[+] 서랍의 파일 입력)은
       그대로 둔다: 폰은 사진·카메라 고르기 창을 여는 동안 화면을 숨김으로 알리고, 그때 입력 칸이 떨어지면 고른 사진을 잃는다 */
    var tpl = document.createElement('template');
    tpl.innerHTML = String(html);
    var nc = tpl.content.querySelector('section.dc');
    if (!nc) return false;
    var ans = card && card.isConnected ? card.querySelector('.dc-ans') : null;
    if (ans) {
      ['.dc-head', '.dc-cards'].forEach(function(sel){
        var o = card.querySelector(sel), n = nc.querySelector(sel);
        if (o && n) o.parentNode.replaceChild(n, o);
      });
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
    restore();
    /* 새 장들은 서버가 고른 첫 열린 결정만 보인다 — 보던 장이 아직 있으면 그 장을 보인 채로 둔다 */
    if (curDid && artOf(curDid)) arts().forEach(function(a){ a.hidden = a.getAttribute('data-did') !== curDid; });
    return true;
  }
  function firstOpen(after){
    var all = arts(), i, start = 0;
    if (after) { var at = all.map(function(a){ return a.getAttribute('data-did'); }).indexOf(String(after)); start = at + 1; }
    for (i = start; i < all.length; i++) if (isOpen(all[i])) return all[i].getAttribute('data-did');
    for (i = 0; i < all.length; i++) if (isOpen(all[i])) return all[i].getAttribute('data-did');
    return '';
  }
  function pickDid(want){
    var a = want ? artOf(want) : null;
    if (a) return want;
    return curDid && isOpen(artOf(curDid)) ? curDid : firstOpen('');
  }
  function unfold(focus){
    if (!card) return;
    open = true;
    card.hidden = false;
    root.classList.add('dc-on');
    band();
    var ta = $('[data-dc-text]');
    if (ta) grow(ta);
    paint();
    if (focus) { var f = $('[data-dc-fold]'); if (f && f.focus) f.focus(); }
  }
  function fold(focus){
    var ta = $('[data-dc-text]');
    if (ta && curDid) st(curDid).text = ta.value;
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
  function allDone(n, word, note){
    fold(false);
    card = null;
    var w = word === '세션이 답을 기다린다' ? '산 세션에 전했다' : word;
    var nx = /^\d+$/.test(lastNext) && lastNext !== String(iid) ? lastNext : '';
    slotEl.innerHTML = '<p class="dc-doneline" role="status">' + icon('check_circle') + '<span class="t">결정 ' + n + '건 답함'
      + (w ? ' — ' + esc(w) : '') + (note ? '<span class="dc-dnote">' + esc(note) + '</span>' : '') + '</span>'
      + (nx ? '<a class="dc-next" href="' + esc(WDB + '/issues/' + nx + '/talk#dec') + '">다음 결정 #' + nx + icon('chevron_right') + '</a>' : '')
      + '<a href="' + esc(WDB + '/decisions') + '">결정 목록</a></p>';
    band();
  }
  function src(){ return (card && card.getAttribute('data-src')) || (WDB + '/issues/' + iid + '/talk/deccard'); }
  /* 조각을 다시 받아 칸을 바꾼다 — then(있음 true|없음 false|받지 못함 null) */
  function refetch(then, note){
    var n = lastN, word = card ? card.getAttribute('data-word') || '' : '';
    fetching = true;
    fetch(src(), {credentials: 'same-origin'}).then(function(r){
      if (!r.ok) throw new Error(String(r.status));
      return r.text();
    }).then(function(html){
      fetching = false;
      if (!String(html).trim()) {
        if (n) allDone(n, word, note); else { slotEl.textContent = ''; card = null; fold(false); }
        then(false);
        return;
      }
      then(adopt(html));
    }).catch(function(){ fetching = false; then(null); });
  }
  /* 알림 단추로 온 보기(이슈 #2406 W5, `#dec-<id>-o<n>`) — 그 보기를 미리 고른다. 답은 보내지 않는다(사람이 한 번 더 누른다).
     사람이 이미 이 결정의 보기를 만졌거나 그 번호의 보기가 없으면(묶음 결정·범위 밖) 손대지 않는다. 고르는 규칙은 보기를 손으로
     눌렀을 때(`change`)와 같다 — 현 상태 유지 상자와 다른 보기는 함께 켜지지 않는다 */
  function preselect(did, o){
    var a = artOf(did);
    if (!o || !isOpen(a) || st(did).touched) return;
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
  function openCard(want, explicit, o){
    if (fetching) return;
    refetch(function(ok){
      if (ok === false) return;
      if (ok === null && !card) return;           /* 못 받았고 그려 둔 카드도 없다 */
      var did = pickDid(want);
      if (!did) { allDone(lastN, card ? card.getAttribute('data-word') || '' : ''); return; }
      if (o && String(did) === String(want)) preselect(did, o);
      show(did);
      /* 질문 카드가 서 있으면 질문 카드가 먼저(판단 10) — 주소로 온 것은 띠로 두고, 사람이 누른 것은 펴되 알림 줄을 단다 */
      if (cqUp && !explicit && !anyDraft()) { band(); return; }
      if (cqUp) qnote = true;
      unfold(explicit);
    });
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
    if (d.done || busy(d) || k.L.off) return;      /* 받아진 결정은 다시 보내지 않는다(Ctrl+Enter 도 여기로 온다) */
    if (over(d)) { toLimit(); return; }            /* 상한을 넘은 결정은 보내지 않는다(판단 23) */
    var ta = $('[data-dc-text]');
    if (ta) d.text = ta.value;
    var p = plan(k.m, k.s, {mode: k.mode, text: d.text, imgs: d.imgs.length});
    var job = {accept: p.accept, url: p.accept ? acceptUrl() : answerUrl(k.m.did),
               pairs: [['token', token()]].concat(p.accept ? [['d', p.d]] : p.pairs)};
    d.failed = ''; d.stopped = false; d.msg = null;
    fr('pendPut', iid, k.m.did);
    if (d.imgs.length) upload(k.m.did, d, job);
    else grace(k.m.did, d, job, k.L.t.replace(/ ?답하기.*$/, ''));
    paint();
  }
  function base(){ return WDB + '/issues/' + iid; }
  function acceptUrl(){ return base() + '/decisions/accept-proposals'; }
  /* 보내기 바로 앞 — 조각을 다시 받아 그 결정이 아직 열려 있나 본다. `handle_answer` 는 열린 결정인지 보지 않아, 오래 펴 둔
     카드가 다른 곳(정보 면·기본값 자동 답)에서 이미 답한 결정을 덮어쓸 수 있다. then(열림 true|아님 false|못 받음 null, 조각) */
  function check(did, then){ X.check(src(), did, then); }
  /* 다른 곳에서 이미 답했다 — 보내지 않고 그 장에 알림 줄. 다시 받은 조각으로 카드를 고친다(열린 결정이 없으면 한 줄) */
  function goneAway(did, html){
    finish(did, true);
    var after = function(ok){ if (ok === true) { head(); band(); paint(); } };
    if (html === null || html === undefined) { refetch(after, GONE); return; }
    if (!String(html).trim()) { allDone(lastN, card ? card.getAttribute('data-word') || '' : '', GONE); return; }
    after(adopt(html));
  }
  /* 그림 없는 답 — 10초 되돌리기. 넘기거나 접어도 그 결정에서 돈다 */
  function grace(did, d, job, how){
    var secs = +(card && card.getAttribute('data-grace')) || 10;
    /* sent: 유예가 끝났다, out: 답이 기기를 떠났다(열림 확인 뒤 POST 또는 beacon) */
    var g = d.grace = {at: Date.now(), until: Date.now() + secs * 1000, job: job, how: how, iv: 0, sent: false, out: false};
    /* 유예를 끝내고 보낸다 — 시간 만료와 「지금 보내기」가 같은 길이라 겹쳐도 한 번만 나간다 */
    g.go = function(){
      if (g.sent || d.grace !== g) return;
      clearInterval(g.iv);
      /* 유예 동안 그림이 붙어 상한을 넘었으면 보내지 않고 막는 줄(2회차 판단 13 — 그 유예는 취소로 본다) */
      if (over(d)) { d.grace = null; fr('pendDone', did); if (curDid === did) toLimit(); else footLock(); return; }
      post(did, d, g);
    };
    g.iv = setInterval(function(){
      if (d.grace !== g) { clearInterval(g.iv); return; }
      if (Date.now() >= g.until) { g.go(); return; }
      if (curDid === did) { var el = $('.dc-left-s'); if (el) el.textContent = String(left(g)); }
    }, 250);
  }
  /* 「지금 보내기」(이슈 #20024) — 낱장 유예는 지금 장의 것, 「제안대로 n건」은 머리 단추가 넘긴다 */
  function now(g){
    if (!g || g.sent || !g.go || Date.now() - g.at < AGAIN) return;
    try { if (navigator.vibrate) navigator.vibrate(10); } catch (x) {}
    g.go();
  }
  function undo(did){
    var d = st(did), g = d.grace || bulkG;
    if (!g || g.sent) return;
    if (g.bulk) { bulkUndo(g); return; }
    clearInterval(g.iv); d.grace = null;
    fr('pendDone', did);
    if (curDid === did) paint();
  }
  function post(did, d, g){
    g.sent = true;
    if (curDid === did) paint();
    check(did, function(ok, html){
      if (d.grace !== g || g.out) return;          /* 재는 동안 화면을 떠나 beacon 으로 이미 나갔다(`leave`) */
      if (ok === false) { goneAway(did, html); return; }
      g.out = true;
      if (g.job.accept) { proposals(did, d, g); return; }
      var ac = window.AbortController ? new AbortController() : null;
      var body = new URLSearchParams(g.job.pairs);
      fetch(g.job.url, {method: 'POST', credentials: 'same-origin', body: body, redirect: 'follow', keepalive: small(body),
                        signal: ac ? ac.signal : undefined}).then(function(r){
        if (r.redirected && r.ok && landed(r.url)) { if (ac) ac.abort(); accepted(did); return; }
        return r.text().then(function(t){ failed(did, causeOf(r.status, t)); });
      }, function(){ if (d.grace === g) failed(did, '연결이 끊겼다'); });
    });
  }
  /* 손대지 않은 제안 — `accept-proposals` 를 JSON 으로(결정별 성패). 「이미 답했다」면 다른 곳에서 답한 것이다 */
  function proposals(did, d, g){
    fetch(g.job.url, {method: 'POST', credentials: 'same-origin', body: new URLSearchParams(g.job.pairs),
                      keepalive: small(new URLSearchParams(g.job.pairs)), headers: {'Accept': 'application/json'}}).then(function(r){
      return r.json().then(function(j){
        if (r.ok && (j.ok || []).indexOf(+did) >= 0) { accepted(did); return; }
        var f = (j.fail || []).filter(function(x){ return String(x.id) === String(did); })[0];
        if (f && f.why === '이미 답했다') { goneAway(did, null); return; }
        failed(did, (f && f.why) || j.error || '서버가 받지 않았다(' + r.status + ')');
      });
    }).catch(function(){ if (d.grace === g) failed(did, '연결이 끊겼다'); });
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
    /* 「제안대로 n건」 — 한 번의 `accept-proposals` 로 든 결정 모두 */
    var bg = bulkG;
    if (bg && !bg.sent) {
      clearInterval(bg.iv); bg.sent = true; bulkG = null;
      beacon(bg.job);
      bg.dids.forEach(function(did){ finish(did, false); var a = artOf(did); if (a) a.setAttribute('data-state', 'answered'); });
      stale = true;
    }
    Object.keys(D).forEach(function(did){
      var d = D[did], g = d.grace;
      /* 「지금 보내기」 직후 떠나면 열림을 재는 중이라 답이 아직 안 나갔을 수 있다 — 나간 표는 `out` 이다. 저장됨 표시 중이면 job 이 없다 */
      if (!g || g.bulk || g.out || !g.job) return;
      clearInterval(g.iv); g.sent = g.out = true;
      beacon(g.job);
      finish(did, false);
      var a = artOf(did);
      if (a) a.setAttribute('data-state', 'answered');
      stale = true;
    });
  }
  /* 돌아와 보이면 — 떠날 때 보낸 것이 있으면 카드를 다시 받아 다음 열린 결정으로 */
  function refresh(){
    stale = false;
    if (fetching || !card) return;
    refetch(function(ok){
      if (ok !== true) return;
      var next = isOpen(artOf(curDid)) ? curDid : firstOpen(curDid);
      if (!next) { allDone(lastN, card.getAttribute('data-word') || ''); return; }
      show(next);
      band();
    });
  }
  document.addEventListener('visibilitychange', function(){
    if (document.visibilityState === 'hidden') leave(); else if (stale) refresh();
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
    var s = d.sending = {h: null, loaded: 0, total: total, end: ''};
    check(did, function(ok, html){
      if (d.sending !== s || s.end) return;        /* 재는 동안 [그만] */
      if (ok === false) { d.sending = null; goneAway(did, html); return; }
      s.h = X.upload({url: job.url, pairs: job.pairs, files: d.imgs.map(function(im){ return im.file; }),
        onProgress: function(loaded){ if (d.sending !== s) return; s.loaded = loaded; if (curDid === did) progress(d); },
        onOk: function(){ if (d.sending !== s) return; s.end = 'ok'; accepted(did); },
        onFail: function(why){ if (d.sending !== s) return; s.end = 'bad'; failed(did, why); },
        onStop: function(){ if (d.sending === s) stop(did); }});
    });
  }
  /* [그만] — 끝 표식을 먼저 단다(손잡이의 `stop` 이 부르는 onStop 이 이 길로 다시 오지 않게) */
  function stop(did){
    var d = st(did), s = d.sending;
    if (!s) return;
    if (!s.end) s.end = 'stop';
    d.sending = null; d.stopped = true;
    fr('pendDone', did);
    if (s.h) s.h.stop();
    if (curDid === did) paint(); else footLock();
  }
  function failed(did, why){
    var d = st(did);
    if (d.grace) { clearInterval(d.grace.iv); d.grace = null; }
    d.sending = null; d.failed = why;
    fr('pendDone', did);
    if (curDid === did) paint(); else footLock();
  }
  /* 받아졌다 — 유예 줄 자리에 「저장됨 HH:MM」을 2초 보인 뒤(이슈 #20004 설계 2.6, 그동안 그 결정은 잠긴 채다) `settle` */
  function accepted(did){
    var d = st(did);
    fr('pendDone', did);
    if (d.grace) clearInterval(d.grace.iv);
    d.sending = null;
    var g = d.grace = {sent: true, saved: new Date(), how: '', iv: 0, until: 0};
    if (curDid === String(did)) paint(); else footLock();
    setTimeout(function(){ if (D[did] === d && d.grace === g) settle(did); }, SAVED_MS);
  }
  /* 그 결정의 쓰던 것을 비우고 카드를 다시 받아 다음 열린 결정으로. 다 답했으면 접고 한 줄 */
  function settle(did){
    finish(did, false);
    var wasCur = curDid === String(did), ta = $('[data-dc-text]');
    if (ta && curDid && !wasCur) st(curDid).text = ta.value;
    refetch(function(ok){
      if (ok === false) return;
      if (ok === null) {
        /* 다시 받지 못했다 — 서버는 받았으니 그 장을 답함으로 두고(「보내는 중」에 멈춰 있지 않게) 다음 열린 결정으로 */
        var a = artOf(did);
        if (a) a.setAttribute('data-state', 'answered');
        if (!card) return;
      }
      var next = wasCur ? firstOpen(did) : pickDid(curDid);
      if (!next) { allDone(lastN, card.getAttribute('data-word') || ''); return; }
      show(next);
      if (open) unfold(false); else band();
    });
  }

  /* ── 제안대로 n건(판단 13) ── 손대지 않은 제안만 같은 10초 되돌리기 뒤 `accept-proposals` 한 번(JSON — 결정별 성패). 서버가 제안을
     다시 재고 열린 결정에만 답하니 보내기 앞 열림 확인은 하지 않는다. 떠나면 beacon(`leave`) */
  function bulkGo(){
    if (bulkG) return;
    var B = bulkNow();
    if (!B.dids.length) return;
    var ta = $('[data-dc-text]');
    if (ta && curDid) st(curDid).text = ta.value;
    var secs = +(card && card.getAttribute('data-grace')) || 10, pairs = [['token', token()]];
    B.dids.forEach(function(did){ var a = artOf(did), m = metaOf(a); pairs.push(['d', plan(m, pick(m, entriesOf(a)), {}).d]); });
    var g = bulkG = {bulk: true, at: Date.now(), until: Date.now() + secs * 1000, dids: B.dids, skipped: B.skipped, how: '제안대로 ' + B.dids.length + '건',
                     job: {accept: true, url: acceptUrl(), pairs: pairs}, iv: 0, sent: false};
    B.dids.forEach(function(did){ var d = st(did); d.failed = ''; d.stopped = false; d.msg = null; d.grace = g; fr('pendPut', iid, did); });
    g.go = function(){ if (g.sent || bulkG !== g) return; clearInterval(g.iv); bulkPost(g); };
    g.iv = setInterval(function(){
      if (bulkG !== g) { clearInterval(g.iv); return; }
      if (Date.now() >= g.until) { g.go(); return; }
      var cd = curDid ? D[curDid] : null, el = $('.dc-left-s');
      if (el && (!cd || !cd.grace || cd.grace === g)) el.textContent = String(left(g));   /* 지금 장이 낱장 유예면 그 초를 덮지 않는다 */
    }, 250);
    /* 답 줄이 유예 줄로 낮아지면 바닥에 붙은 카드의 머리가 내려온다 — 그만큼 유예 줄을 키워 머리 단추를 누른 자리에 둔다 */
    var all = $('[data-dc-all]'), gr = $('[data-dc-grace]'), top0 = all ? all.getBoundingClientRect().top : 0;
    if (all) all.style.minWidth = all.offsetWidth + 'px';      /* 글이 짧아져도 누른 자리가 단추 안이다 */
    paint();
    var gap = all ? all.getBoundingClientRect().top - top0 : 0;
    if (gr && gap > 0) gr.style.minHeight = (gr.offsetHeight + gap) + 'px';
  }
  function bulkUndo(g){
    clearInterval(g.iv);
    if (bulkG === g) bulkG = null;
    g.dids.forEach(function(did){ var d = D[did]; if (d && d.grace === g) d.grace = null; fr('pendDone', did); });
    paint();
  }
  function bulkPost(g){
    g.sent = true;
    paint();
    fetch(g.job.url, {method: 'POST', credentials: 'same-origin', body: new URLSearchParams(g.job.pairs),
                      keepalive: small(new URLSearchParams(g.job.pairs)), headers: {'Accept': 'application/json'}}).then(function(r){
      return r.text().then(function(t){
        var j;
        try { j = JSON.parse(t); } catch (x) { j = {error: causeOf(r.status, t)}; }
        bulkDone(g, r, j || {});
      });
    }).catch(function(){ bulkFail(g, '연결이 끊겼다'); });
  }
  function bulkFail(g, why){
    if (bulkG !== g) return;
    bulkG = null;
    g.dids.forEach(function(did){ var d = D[did]; if (d && d.grace === g) { d.grace = null; d.failed = why; } fr('pendDone', did); });
    paint();
  }
  /* 응답을 받았다 — 다른 화면 칸에서 모두 빼고, 받아진 것이 하나라도 있으면 유예 줄 자리에 「저장됨 HH:MM」을 2초 보인 뒤
     (`accepted` 와 같은 규칙, 이슈 #20004 설계 2.6) `bulkSettle` */
  function bulkDone(g, r, j){
    if (bulkG !== g) return;
    var ok = (j.ok || []).map(String), why = {};
    (j.fail || []).forEach(function(x){ why[String(x.id)] = x.why; });
    g.dids.forEach(function(did){ fr('pendDone', did); });
    if (!g.dids.some(function(did){ return ok.indexOf(did) >= 0; })) { bulkSettle(g, r, j, ok, why); return; }
    g.saved = new Date();
    paint();
    setTimeout(function(){ if (bulkG === g) bulkSettle(g, r, j, ok, why); }, SAVED_MS);
  }
  /* 받은 것은 비우고, 「이미 답했다」는 다른 곳에서 답한 것으로(그 장에 알림 줄), 그 밖의 거절은 그 장에 실패 글. 그리고 카드를
     다시 받아 지금 장이 끝났으면 다음 열린 결정으로, 다 답했으면 한 줄(`settle` 과 같은 흐름) */
  function bulkSettle(g, r, j, ok, why){
    bulkG = null;
    var any = false;
    g.dids.forEach(function(did){
      var d = st(did);
      if (ok.indexOf(did) >= 0) { finish(did, false); any = true; }
      else if (why[did] === '이미 답했다') { finish(did, true); any = true; }
      else if (d.grace === g) { d.grace = null; d.failed = why[did] || j.error || '서버가 받지 않았다(' + r.status + ')'; }
    });
    if (!any) { paint(); return; }
    var ta = $('[data-dc-text]');
    if (ta && curDid) st(curDid).text = ta.value;
    refetch(function(res){
      if (res === false) return;
      if (res === null) {
        /* 다시 받지 못했다 — 서버가 받은 장은 답함으로 두고 다음 열린 결정으로 */
        g.dids.forEach(function(did){ if (D[did] && D[did].done) { var a = artOf(did); if (a) a.setAttribute('data-state', 'answered'); } });
        if (!card) return;
      }
      var next = isOpen(artOf(curDid)) ? curDid : firstOpen(curDid);
      if (!next) { allDone(lastN, card.getAttribute('data-word') || ''); return; }
      show(next);
      if (open) unfold(false); else band();
    });
  }

  /* ── 이어 발사 스위치(판단 18) ── 결정 화면·정보 면과 같은 폼(`decisions._wait_toggle`)을 fetch 로 — 302 는 따라가지 않는다
     (`redirect: 'manual'`, 받아짐은 opaqueredirect). 받아지면 장마다 있는 스위치와 머리 세션 낱말을 고친다 */
  function setWait(on){
    if (!card) return;
    var w = wordOf(card.getAttribute('data-live') === '1', on);
    card.setAttribute('data-wait', on ? '1' : '0');
    card.setAttribute('data-word', w);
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
  document.addEventListener('click', function(e){
    var t = e.target, b;
    if (!t || !t.closest) return;
    /* 여는 길 — 띠(`#dec`)·흐름 「결정 카드에서 답하기」(`#dec-<id>`) */
    if ((b = t.closest('a[data-dec]')) && root.contains(b)) {
      e.preventDefault();
      openCard(b.getAttribute('data-dec') || '', true);
      return;
    }
    if (!card || !card.contains(t)) return;
    if ((b = t.closest('[data-dc-fold]'))) { fold(true); return; }
    if ((b = t.closest('[data-dc-all]'))) { if (bulkG) now(bulkG); else bulkGo(); return; }
    if ((b = t.closest('.wait-sw'))) { e.preventDefault(); waitToggle(b); return; }
    if ((b = t.closest('[data-dc-pg]'))) {
      var all = arts(), i = all.indexOf(cur()) + (+b.getAttribute('data-dc-pg'));
      if (i < 0 || i >= all.length) return;
      var ta = $('[data-dc-text]');
      if (ta && curDid) st(curDid).text = ta.value;
      show(all[i].getAttribute('data-did'));
      return;
    }
    if ((b = t.closest('[data-mode]')) && !b.disabled) { st(curDid).mode = b.getAttribute('data-mode'); store(); paint(); return; }
    if ((b = t.closest('[data-dc-plus]'))) { var dw = $('.dc-drawer'); drawer(!!(dw && dw.hidden)); return; }
    if ((b = t.closest('[data-dc-x]'))) {
      var d = st(curDid);
      if (d.sending) return;
      drop(d, +b.getAttribute('data-dc-x')); d.msg = null; keepImgs(); paint();
      return;
    }
    if ((b = t.closest('[data-dc-clear]'))) {
      var dc = st(curDid);
      while (dc.imgs.length) drop(dc, 0);
      dc.msg = null; keepImgs(); paint();
      return;
    }
    if ((b = t.closest('[data-dc-abort]'))) { stop(curDid); return; }
    if ((b = t.closest('[data-dc-now]'))) { now(st(curDid).grace); return; }
    if ((b = t.closest('[data-dc-undo]'))) { undo(curDid); return; }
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
      e.preventDefault(); e.stopPropagation(); send(); return;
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
                     dialog: !!document.querySelector('dialog[open]'), locked: !!bulkG || !!(d && busy(d))});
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
  if (card) { lastN = arts().length; lastNext = card.getAttribute('data-next') || ''; restore(); curDid = pickDid(''); }
  loadImgs();
  watchCq();
  var h0 = hashDid();
  if (h0) openCard(h0.did, false, h0.o);
})();
