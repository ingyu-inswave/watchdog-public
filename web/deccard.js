(function(){
  /* 대화 면 결정 카드(이슈 #2403 판 1 Task 2 — 판단 9·10·12·15·16·17·20·21·22·32·33·36·39·42·43·45). 서버 함수
     `decision_panel.talk_card` 가 바닥 칸의 자기 칸(`.sc-decslot`)에 숨긴 채 그린 카드(`section.dc#deccard`)를 펴고 접고 넘기고,
     보기·갈래·글·파일 답을 보낸다. 질문 카드 칸(`.sc-midslot`)은 web/sessionchat.js 가 조각마다 갈아 끼우니 이 칸에는 손대지
     않고(판단 42) 보기만 한다 — 질문 카드가 서면 쓰던 답이 없을 때 카드를 접는다(판단 33).
     카드를 펼 때마다 GET 조각(`data-src`)으로 다시 받아 다른 곳에서 답한 결정을 걸러 낸다(`handle_answer` 는 열린 결정인지 보지
     않아 두 번 가면 덮어쓴다). 결정마다 쓰던 것(보기·갈래·글·파일·보내는 중·유예)은 메모리 `D` 에 들고, 보기·갈래·글·파일은
     이 기기에도 남긴다. 그 저장은 web/decsend.js `draft` 하나이고 행 판·결정 화면·폰 「공유」와 같은 초안이다(이슈 #20683) — 다른 창이 고치면
     떠 있는 카드가 따라간다(`follow`).
     보내기를 누르면 카드는 바로 다음 결정으로 넘어가거나 닫힌다(이슈 #20050). 그 답은 카드 위 줄(`.dc-outs` — 답 하나에 한 줄)로 나가
     거기서 10초 되돌리기·지금 보내기·올린 양·저장됨·못 보냄을 보인다. 그림 없는 답은 10초 되돌리기 뒤 보낸다(판단 17 — web/swipe.js
     `defer` 와 같은 규칙: 떠나면 beacon 으로 바로). 대화 면은 밀기 엔진(swipe.js)을 싣지 않는다 — 화면 넘기기·행 밀기까지 딸려 온다.
     그림 답은 XHR multipart(`img` 파트) — 보내기·받아짐 판정(판단 43)·열림 확인·실패 글은 공유 결정 판과 같이 쓰는
     web/decsend.js(`window.esqDecSend`, 이 파일보다 먼저 싣는다) 몫이다(이슈 #2403 판 2).
     판 3(판단 17 꼬리·18·34): 아래 줄 이어 발사 스위치(화면을 떠나지 않고 fetch), 다 답함 줄 「다음 결정 #번호」(서버가 조각 `data-next`
     에 싣는다).
     여럿이면 다 고른 뒤 한 번에 보낸다(이슈 #20056). 밀어 두지 않은 남은 결정이 둘 이상이면(`multi`) 장에서는 고르기만 하고 — 한 물음
     결정은 고르면 저절로 다음 장이다 — 카드의 마지막 쪽 「보낼 답」(`review`)에서 보내기를 눌러야 나간다. 접거나 떠나도 고른 것은 안
     나간다(떠날 때 나가는 것은 이미 10초를 세는 줄뿐이고, 브라우저가 안 받은 몫은 고른 것과 글이 남는다 — `leave`). 글·보기 답은 몇 건이든 `answers` 요청 하나·줄 하나·되돌리기 하나이고, 그림
     답은 저마다 바로 올린다. 머리 「제안대로 n건 고르기」는 빈 물음만 제안으로 채우고 `D[..].fill` 에 표식을 남겨 「채운 n건 비우기」가
     그것만 비운다. 하나뿐이면 지금까지와 같고, 하나뿐인 묶음 결정을 제안으로 채웠을 때만 「보낼 답」을 거친다(`rv`).
     판 3 Task D(판단 22·23·32·40, 2회차 판단 10~13): 상한(조각 `data-max-*`)을 넘으면 그림 줄 맨 위 막는 줄·그 결정 보내기 잠금,
     미리보기 못 하는 칸은 형식·크기, HEIC 알림 줄(판정·글은 web/decsend.js), 카드 위 끌어 놓기, 카드 숫자 키(`keyOf` — 정보 면
     `answerRow` 와 같은 뜻: 1~9 그 보기·d 제안대로, 잡기 단계).
     순수 함수 `pick`·`modeOf`·`goLabel`·`fields`·`sendText`·`bulkOf`·`wordOf`·`keyOf`·`nowOf`·`hintOf`·`sumText`·`allText`·`whatText` 는 `window.esqDecCard` 로 내놓는다(tests/test_deccard_js.py 가 node 위에서
     부르고, 보낼 칸이 web/decpanel.js `posts` 의 결정 한 건 꼴과 같은지 견준다). */
  if (window.esqDecCard) return;
  var X = window.esqDecSend;

  /* ── 손맛 값(이슈 #20056 「손맛 값 표」, docs/ux-profile.md 6절) ── */
  var AUTO = true;       /* 한 물음 결정은 고르면 저절로 다음으로 */
  var DWELL = 200;       /* 고른 것을 보이는 시간(ms) — 쪽 바뀜까지 더해 `K.again` 안에 끝난다 */
  var TRANS = 300, SHIFT = 24, EASE = 'cubic-bezier(0.05,0.7,0.1,1)';      /* 쪽 바뀜 — ms·밀리는 px·곡선 */
  /* 첫 누름 뒤 이 안(ms)의 둘째 누름은 빠른 두 번 누름이다(이슈 #20024) — 「지금 보내기」로도, 바뀐 쪽의 보기나 보내기로도 치지 않는다.
     값은 공용 손맛 모듈 `esqFeel.K.again`(web/feel.js, 이슈 #20186) — 모듈 없는 대역(node 시험·손으로 지은 시험 쪽)에서만 같은 값으로
     물러선다 */
  function againMs(){ var f = window.esqFeel; return f ? f.K.again : 600; }
  var SLOP = 8;          /* 누른 자리에서 이만큼(px) 넘게 움직였으면 글을 긁은 것이지 고른 것이 아니다 */
  var VIB = 10;          /* 진동(ms) */
  var DONE_MS = 6000, OFF_MS = 200;      /* 다 답함 줄이 서 있는 시간과 걷히는 시간(ms, 이슈 #20435) */

  /* ── 순수 함수 ── */
  function get(entries, name){
    for (var i = 0; i < entries.length; i++) if (entries[i][0] === name) return String(entries[i][1]);
    return null;
  }
  /* 결정 한 장의 고른 상태 — m: 장 메타 {did, kind 'bundle'|'opt'|'free', sug(제안 값 — 묶음 '0,1'|번호|'', 서버 `data-sug`), sq(현 상태
     유지 번호|''), nq(물음 수)}, entries: 고른 라디오 [[이름, 값]…], o: {text(쓴 글이 있다), imgs(그림 수)}. decpanel.js `state` 와
     같은 뜻이다 — 제안은 미리 고른 칸이 아니라 `sug` 에서 읽는다(여럿이면 아무것도 미리 고르지 않는다) */
  function pick(m, entries, o){
    var p = 'd' + m.did + '_', n = +m.nq || 1, sug = String(m.sug == null ? '' : m.sug), sugs = sug.split(',');
    var s = {kind: m.kind, n: n, picked: 0, changed: false, sq: false, sqv: '', prop: sug !== '', propv: sug,
             text: !!(o && o.text), imgs: o ? +o.imgs || 0 : 0, fields: {}};
    var sqv = m.sq ? get(entries, p + 'sq') : null;
    if (sqv) { s.sq = true; s.sqv = sqv; }
    if (m.kind === 'bundle') {
      for (var i = 0; i < n; i++) {
        var v = get(entries, p + 'b' + i);
        if (v === null || v === '') continue;
        s.picked++; s.fields['b' + i] = v;
        if (sugs[i] !== v) s.changed = true;
      }
      X.foldState(s, m.asks, m.sets, s.text || s.imgs > 0);
    } else if (m.kind === 'opt') {
      var o1 = get(entries, p + 'opt');
      if (o1) { s.picked = 1; s.fields.opt = o1; if (sug !== o1) s.changed = true; }
      /* 승인 카드의 「고칠 곳을 적는다」(이슈 #20611, m.fix) — 글도 파일도 없으면 아직 고르는 중이다. 글 없이 나가면 세션이 무엇을 고칠지 모른다 */
      if (m.fix && o1 === m.fix && !s.text && !s.imgs) { s.need = true; s.picked = 0; }
    }
    return s;
  }
  /* 다 골랐나, 글·파일이 어디로 가나(판단 15), 나가는 칸 — 행 판과 같은 답이 나가게 규칙은 보내기 공용(web/decsend.js)에 있다 */
  var complete = X.complete, modeOf = X.modeOf;
  /* 제안 그대로 — 제안이 현 상태 유지면 그 상자가 켜진 채인 것도 제안 그대로다(decpanel.js `same`) */
  function same(s){
    if (!complete(s) || !s.prop) return false;
    if (s.sq) return s.sqv === s.propv;
    return !s.changed;
  }
  /* 보내기 이름과 잠김(판단 14·16·29) — o: {draft(글·파일이 있다), mode}. 공유 판 `decision_panel.go_label` 규칙에 「글·파일로
     답하기」를 더했다. 서버가 처음 그린 이름(`card_go`)과 같은 글이 나와야 한다 */
  function goLabel(s, o){
    o = o || {};
    if (o.draft && o.mode === 'free') return {t: '글·파일로 답하기', off: false};
    if (s.sq) return {t: '현 상태 유지로 답하기', off: false};
    if (s.need) return {t: '고칠 곳을 적는다', off: true};
    if (s.kind === 'free') return {t: '글·파일로 답하기', off: true};
    if (s.fold) return X.foldLabel(s);
    if (s.picked < s.n) return {t: '물음 ' + s.n + '개 중 ' + s.picked + '개 골랐다', off: true};
    var c = s.n > 1 ? ' (물음 ' + s.n + ')' : '';
    return {t: (same(s) && !o.draft ? '제안대로 답하기' : '고른 대로 답하기') + c, off: false};
  }
  /* `/decisions/<id>/answer` 에 실을 칸(token 은 부르는 쪽이 앞에 붙인다) — o: {mode, text, imgs(장 수)} */
  function fields(m, s, o){ return X.fields(s, o); }
  /* 하나짜리 카드의 보낼 길 — 고른 것이 제안 그대로이고 글·파일이 없으면 `accept-proposals` 한 건(`d=<id>:<번호>`, 묶음 `d=<id>:b` — 서버가 제안을
     다시 재고 열린 결정에만 답한다), 아니면 `answer` 칸(`fields`). 「보낼 답」에서 나가는 답은 제안 그대로여도 번호로 싣는다(`sendAll`) */
  function plan(m, s, o){
    o = o || {};
    var draft = !!String(o.text || '').trim() || (o.imgs || 0) > 0;
    if (!draft && same(s)) return {accept: true, d: m.did + ':' + (m.kind === 'bundle' ? 'b' : s.propv)};
    return {accept: false, pairs: fields(m, s, o)};
  }
  /* 고른 보기를 말하는 글(판단 29, 서버 `card_send` 와 같다) — o: {heads(고른 보기 머리, 물음 차례), sqHead}. 안 골랐으면 빈 글 */
  function sendText(s, o){
    o = o || {};
    var heads = o.heads || [];
    if (s.sq) return o.sqHead || '';
    if (s.need) return heads.join(' · ');
    if (!s.picked) return '';
    if (s.fold) return s.picked < s.n ? '물음 ' + s.fold.n + '개 중 ' + s.fold.k + '개 골랐다' : heads.concat(X.foldSay(s.fold.chg)).join(' · ');
    if (s.kind === 'bundle') return s.picked < s.n ? '물음 ' + s.n + '개 중 ' + s.picked + '개 골랐다' : heads.join(' · ');
    return heads[0] + (s.fields.opt === s.propv ? ' (제안)' : '');
  }
  /* 접기 줄 왼쪽(이슈 #20562 판단 3) — 하나짜리 카드에서 지금 나갈 답. o: {heads, sqHead, mode, text(글이 있다), imgs(붙인 수), got(그 글 — 「그림 n장 · 파일 m개」)}. 돌려줌:
     null(안 골랐고 안 썼다 — 「남은 n건 · 세션 낱말」이 선다) · {l: 앞말(덜 고른 묶음은 아직 나갈 답이 아니라 없다), a: 답, p: 덧붙는 것} */
  function nowOf(s, o){
    o = o || {};
    var own = (o.text ? ['쓴 글'] : []).concat(o.imgs ? [o.got || '파일 ' + o.imgs + '개'] : []), a = sendText(s, o);
    if (own.length && (o.mode === 'free' || !complete(s))) return {l: '보낼 답', a: own.join(' + '), p: ''};
    if (!a) return null;
    return {l: complete(s) ? '보낼 답' : '', a: a, p: own.length ? '+ ' + own.join(' + ') : ''};
  }
  /* 하나짜리 글 칸의 안 글(이슈 #20562 판단 11, 서버 `card_hint` 와 같다) */
  function hintOf(s){
    if (s.need || X.foldFix(s)) return '고칠 곳';
    return complete(s) ? '덧붙일 글' : s.kind === 'free' ? '글이나 파일로 답한다' : s.kind === 'bundle' && !(s.fold && s.fold.n < 2) ? '다 고르거나 글로 답한다' : '보기를 고르거나 글로 답한다';
  }
  /* 「제안대로 n건 고르기」가 채울 결정(이슈 #20056 판단 15·16) — items: 장마다 {m(장 메타, parked 포함), entries(고른 라디오), text·imgs,
     todo(아직 답하지 않은 장)}. 돌려줌 [{did, f({필드: 값} — web/decsend.js `fills`)}], 장 차례 */
  function bulkOf(items){
    var out = [];
    (items || []).forEach(function(it){
      var f = it.todo ? X.fills(it.m, pick(it.m, it.entries || [], it)) : null;
      if (f) out.push({did: String(it.m.did), f: f});
    });
    return out;
  }
  /* 세션 낱말(서버 `decision_panel.session_word` 와 같다) — parked: 이것을 답해도 남는 밀어 둔 결정 수(서버 `parked_left`). 이어
     발사는 밀어 둔 결정까지 닫혀야 뜬다(이슈 #20056 판단 35) */
  function wordOf(live, wait, parked){
    if (live) return '세션이 답을 기다린다';
    if (!wait) return '답은 다음 회차가 읽는다';
    return parked ? '밀어 둔 ' + parked + '건도 답해야 이어 뜬다' : '답하면 세션이 이어 뜬다';
  }
  /* 나갈 답 바로 아래 줄(이슈 #20825) — 산 세션이 없을 때 지금 보내면 어떻게 되나. 화면 위쪽이 「세션이 끝났다」고 해서 보낼 수 없는 줄 안다.
     산 세션이 있으면 빈 글 */
  function afterOf(live, wait, parked){
    if (live) return '';
    if (!wait) return '세션이 끝났어도 답은 남는다 — 다음 회차가 읽는다';
    return parked ? '세션이 끝났어도 답은 남는다 — 밀어 둔 ' + parked + '건도 답해야 새 세션이 뜬다' : '세션이 끝났어도 보내면 새 세션이 이어 뜬다';
  }
  /* 고른 수 줄(판단 11) — o: {n(고를 결정 — 밀어 두지 않은 것과 골라 둔 밀어 둔 것), k(고른 것), done(이미 답한 것), one(하나뿐인 묶음
     결정의 물음 수, 여럿이면 0)} */
  function sumText(o){
    if (o.one) return '물음 ' + o.one + '개 다 골랐다';
    return (o.k === o.n ? o.n + '건 다 골랐다' : o.n + '건 중 ' + o.k + '건 골랐다') + (o.done ? ' · 답함 ' + o.done : '');
  }
  /* 「보낼 답」의 보내기(판단 20) — n: 나갈 답, stay: 보낸 뒤에도 열린 채 남는 결정(밀어 둔 것까지) */
  function allText(n, stay){ return !n ? '보낼 답이 없다' : stay ? '고른 ' + n + '건만 보내기' : '답 ' + n + '건 보내기'; }
  /* 보내면 무엇이 일어나나(판단 20·25) — o: {n, stay, part(밀어 두지 않은 것이 남는다), imgs(그림 답의 번호들), live, wait, secs(되돌리기
     초)}. 그림 답은 저마다 바로 올라가 세션이 나눠 받으니 그때는 「한 번에」라고 하지 않는다 */
  function whatText(o){
    if (!o.n) return '';
    var t = o.n - o.imgs.length, undo = o.secs + '초 안에 되돌릴 수 있다', w;
    if (o.imgs.length) {
      w = '파일을 붙인 답(' + o.imgs.join(' · ') + ')은 바로 ';
      w += t ? (o.live ? '올려 세션에 따로 전하고, ' : '올리고, ') + '나머지 ' + t + '건은 ' + undo : o.live ? '올려 세션에 전한다' : '올린다';
    } else w = (o.live ? (o.n > 1 ? o.n + '건을 한 번에 세션에 전한다. ' : '답을 세션에 전한다. ') : '') + undo;
    if (o.live) return w;
    return (!o.wait ? '답은 다음 회차가 읽는다' : o.stay ? (o.part ? '나머지 ' : '밀어 둔 ') + o.stay + '건까지 답해야 세션이 이어 뜬다'
      : '다 답하면 세션이 이어 뜬다') + '. ' + w;
  }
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
  /* 카드 펴기·접기 키 `a`(이슈 #20220) — 접혀 있으면 펴고 초점을 카드로, 펴져 있으면 접고 초점을 띠로(Esc 와 같다). 글 칸에 쓰는
     중·겹창·Ctrl 류·카드가 없는 화면(남은 결정 0)이면 키가 아니다(셸로 흘린다). o: {ch, mod, typing, dialog, has(띠나 카드가 서 있다),
     open(카드가 펴졌다), ask(팀원 요청 이슈라 「요청 카드에서 답하기」 링크가 서 있다 — 이슈 #20494 판 2 Task 6)}.
     돌려줌: 'fold' · 'unfold' · 'ask'(카드 없이 요청 링크만 있으면 그 링크로 간다) · '' */
  function foldKeyOf(o){
    o = o || {};
    if (String(o.ch || '') !== 'a' || o.mod || o.typing || o.dialog) return '';
    if (!o.has) return o.ask ? 'ask' : '';
    return o.open ? 'fold' : 'unfold';
  }
  /* 여는 주소 조각(판단 9, 이슈 #2406 W5) — `#dec`·`#dec-<id>`·`#dec-<id>-o<보기 번호>`(알림 단추가 그 보기를 미리 고른 채 연다).
     돌려줌: {did(''이면 첫 열린 결정), o(보기 번호, 없으면 0)} 또는 null(결정 카드 주소가 아니다) */
  function hashOf(h){
    var m = /^#dec(?:-(\d+)(?:-o(\d{1,3}))?)?$/.exec(h || '');
    return m ? {did: m[1] || '', o: m[2] ? +m[2] : 0} : null;
  }
  /* 새 결정 저절로 펴기(이슈 #20171) — 흐름 조각을 그릴 때마다 흐름의 열린 결정 번호(`dids`)를 본다. 결정 번호는 늘기만 하니 지금까지 본
     가장 큰 번호(`base` — 처음은 페이지가 그린 카드의 결정들)보다 큰 것이 새로 들어온 결정이다. 앞 회차 줄을 받아 올라온 옛 결정·새로 고침
     전부터 있던 결정은 이 번호를 넘지 못해 펴지 않는다. o: {seen(창이 보인다), typing(글 칸에 글을 쓰는 중), dialog(겹창이 열렸다),
     open(카드가 이미 펴졌다)}. 돌려줌: {did(펼 결정 — 새것 가운데 먼저 물은 것, 펴지 않으면 ''), fresh(새것이 있었다), base(새 기준)}.
     가로채지 않는 때도 기준은 올린다 — 쓰기를 마친 뒤 엉뚱한 때에 뒤늦게 펴지 않게(그때는 흐름 줄이 남는다) */
  function freshOf(dids, base, o){
    o = o || {};
    var b = +base || 0, news = (dids || []).map(Number).filter(function(n){ return n > b; });
    if (!news.length) return {did: '', fresh: false, base: b};
    var top = Math.max.apply(null, news), first = Math.min.apply(null, news);
    var quiet = !o.seen || o.typing || o.dialog || o.open;
    return {did: quiet ? '' : String(first), fresh: true, base: top};
  }
  /* 카드가 서버와 어긋났나(이슈 #20252) — 다른 기기·탭에서 답한(또는 다시 연) 결정. 흐름 조각 뿌리의 `data-decs`(서버의 열린 결정
     id, 쉼표) 와 그려 둔 카드의 장을 견준다. cardOpen: 카드에서 열린 장 id, cardAll: 카드의 모든 장 id, server: `data-decs` 글(속성이
     없으면 null — 옛 조각이라 견주지 않는다). 카드에서 열렸는데 서버에서 닫혔거나, 카드에서 답했는데 서버에서 다시 열렸으면 true.
     카드에 없는 새 결정은 `freshOf` 몫이다 */
  function driftOf(cardOpen, cardAll, server){
    if (server == null) return false;
    var s = {}, all = {};
    String(server).split(',').forEach(function(v){ if (/^\d+$/.test(v)) s[v] = 1; });
    (cardAll || []).forEach(function(v){ all[String(v)] = 1; });
    var open = {};
    (cardOpen || []).forEach(function(v){ open[String(v)] = 1; });
    return Object.keys(open).some(function(v){ return !s[v]; })
      || Object.keys(s).some(function(v){ return all[v] && !open[v]; });
  }
  /* 흐름에 서 있고 서버(`data-decs`)에 열려 있는데 카드에 아직 없는 결정 가운데 기준보다 새것(이슈 #20741) — 카드 받기가 진 것이다 */
  function missOf(dids, cardAll, server, base){
    var s = String(server || '').split(','), all = (cardAll || []).map(String);
    return (dids || []).map(Number).filter(function(n){ return n > base && s.indexOf(String(n)) >= 0 && all.indexOf(String(n)) < 0; });
  }
  window.esqDecCard = {pick: pick, complete: complete, modeOf: modeOf, goLabel: goLabel, fields: fields, plan: plan, sendText: sendText, nowOf: nowOf, hintOf: hintOf, bulkOf: bulkOf,
                       wordOf: wordOf, afterOf: afterOf, keyOf: keyOf, foldKeyOf: foldKeyOf, hashOf: hashOf, sumText: sumText, allText: allText, whatText: whatText,
                       freshOf: freshOf, driftOf: driftOf, missOf: missOf};

  /* ── 화면 ── */
  var root = document.getElementById ? document.getElementById('sessionchat') : null;
  if (!root || !root.classList || !root.classList.contains('talk')) return;
  var slotEl = root.querySelector('.sc-decslot');
  if (!slotEl) return;
  var iid = root.getAttribute('data-iid') || '';
  var midslot = root.querySelector('.sc-midslot');
  var WDB = window.WD_BASE || '';
  var KEY = 'talk:dc:' + iid;     /* 다 답함 줄의 탭 기억(`told`)이 쓴다 — 쓰던 답은 `draft` 몫이다 */
  if (!X) return;                 /* 보내기 공용이 없으면 카드는 숨은 채다(판단 35 — JS 없이 답하는 길은 정보 면) */
  var GONE = X.GONE;
  var T = X.draft;               /* 쓰던 답의 저장 — 행 판·결정 화면·폰 「공유」와 같은 초안이다 */
  /* rev: 「보낼 답」을 보고 있다(curDid 는 그 앞에 보던 장), ret: 보낼 답의 행을 눌러 온 장 — 고르거나 「다음」이면 보낼 답으로 돌아간다,
     tm: 고른 뒤 저절로 넘어가기를 기다리는 시계, arrow: 화살표 키가 보기를 옮기는 중 */
  var rev = false, ret = false, tm = 0, arrow = false;
  var gate = false;     /* 마지막으로 그린 장의 단추가 「다음」이었다 — 뒤에서 하나만 남으면 그 자리가 보내기가 된다(`redraw`) */
  var card = null, open = false, curDid = '', qnote = false, cqUp = false, lastN = 0, stale = false;
  /* 조각 받기 — fetching: 받는 중, seq: 마지막에 건 것만 쓴다(사람이 연 것이 뒤에서 맞추던 것을 밀어낸다), again: 받는 중에 또 맞출
     일이 생겼다. lastNext·lastWord: 다 답함 줄의 「다음 결정」·세션 낱말(다 답했을 때의 것) — 열린 결정이 없어지면 조각이 빈 글이라 마지막으로
     받은 값을 든다, wmsg: 이어 발사 스위치가 거절됐을 때 알림 글 */
  var fetching = false, seq = 0, again = false, lastNext = '', lastWord = '', wmsg = '';
  /* 결정 id → {sel(고른 보기 {라디오 이름: 값} — null 은 아무도 안 골랐다, 이때만 하나짜리의 기본값을 미리 고른다), touched(사람이 보기를
     만졌다), fill({필드: 1} — 「제안대로 고르기」가 채운 물음), mode, text, imgs, msg, failed, stopped, grace(나가는 중인 줄 — G 의 하나),
     done, at(끝난 때)}. 여기에 저장과 얽힌 것이 붙는다 — hand(이 문서에서 사람이 만졌다), from(저장에서 되살린 초안의 때 — 0 이면 되살린 줄이
     없다), nofile(붙인 파일을 못 읽었다), ack(그것을 알고 보내기를 한 번 눌렀다), part·base(`keepImgs`) */
  var D = {};
  /* 카드 밖 줄(이슈 #20050) — {kind, dids, names([{addr, title}]), how, bulk, …}. kind: 'wait'(유예 → sent 보내는 중 → saved 저장됨) ·
     'up'(그림 올리는 중) · 'left'(떠날 때 beacon 으로 냈다) · 'fail'(못 보냈다) · 'gone'(다른 곳에서 이미 답했다) */
  var mine = false;               /* 이 화면에서 보낸 답이 받아진 적이 있다 — 다 답했을 때 알림 판을 걷는 조건(이슈 #20325) */
  var endLine = null, lineT = 0;     /* 다 답함 줄과 그 줄을 걷는 시계(이슈 #20435) */
  var G = [], lastGo = 0;         /* lastGo: 쪽이 바뀌는 누름(고르기·다음·보낼 답 보기·제안대로 고르기·보내기)을 누른 때 — 바로 뒤 둘째
                                     누름이 바뀐 쪽에 닿지 않게 */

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
  /* 보내자마자 떠나도 잃지 않게 keepalive(이슈 #20024). 본문 상한이 64KB 라 긴 글은 보통 fetch 로, 떠날 때 beacon 은 나눠서(`bodies`) */
  var MAX_BODY = 60000;
  function small(b){ return String(b).length < MAX_BODY; }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  var mb = X.mb;
  function $(s, el){ return (el || card) ? (el || card).querySelector(s) : null; }
  function $$(s, el){ return (el || card) ? [].slice.call((el || card).querySelectorAll(s)) : []; }
  function blank(){ return {sel: null, touched: false, fill: {}, mode: '', text: '', imgs: [], msg: null, failed: '', stopped: false, grace: null,
                             hand: false, from: 0, pic: '', nofile: false, ack: false, part: false, base: null}; }
  function st(did){ return D[did] || (D[did] = blank()); }
  function letGo(d){ (d ? d.imgs : []).forEach(function(im){ try { if (im.url) URL.revokeObjectURL(im.url); } catch (x) {} }); }
  /* 끝난 결정 — 쓰던 것을 비운다(그림 주소도 푼다). gone: 다른 곳에서 이미 답해 보내지 않았다. addr: 받아진 답의 자리(`<이슈>.<차례>`, 줄이
     보낼 때 적어 둔 것) — 응답보다 `sync` 가 먼저 끝나면 답한 장이 이미 없어 장에서 읽을 수 없다(이슈 #20652). unheard: 답을 못 듣는
     길(beacon)로 냈다 — 닿지 않았을 수 있으니 기기의 초안은 두고, 답한 결정으로 온 조각을 받을 때 지운다(`adopt`) */
  function sigOf(did){ var g = D[did] && D[did].grace; return g && g.sigs && g.sigs[did] != null ? g.sigs[did] : kept[did] || ''; }
  function finish(did, gone, addr, unheard){
    fr('pendDone', did);
    if (!gone) { told(''); X.settled([did]); }
    var was = D[did], left = !gone && !!was && was.nofile;
    var newer = !gone && !unheard && T.newer(iid, did, sigOf(did));      /* 보내는 사이 다른 창이 고친 초안은 남긴다 */
    letGo(was);
    var n = blank(); n.done = true; n.gone = !!gone; n.at = Date.now();
    D[did] = n;
    var a = artOf(did);
    if (!gone && addr && window.wdShare) window.wdShare.sent(addr);      /* 폰의 「공유」로 넣은 것이면 앱이 들고 있던 것을 비운다(이슈 #20652) */
    if (a) a.setAttribute('data-state', 'answered');   /* 조각을 다시 받기 전에도 답한 장이다 */
    forget(did, unheard || left || newer);
    /* 못 읽은 파일은 답에 안 실렸다 — 이 기기에 남기고 `again` 을 달아 걷기가 지나가게 한다. 결정이 다시 열리면 카드에 붙는다. 받아졌는지
       모르면(unheard) 글도 함께 둔다 */
    if (left && !newer) T.save(iid, did, unheard ? packed(was, true) : {again: true});
    store();
  }

  /* 다 답함 줄을 이미 보인 결정들(id 를 이은 글, 탭 기억) — 새로 읽거나 다른 화면에 갔다 와서 옛 화면이 다시 맞춰져도 같은 줄을 또 세우지
     않는다(이슈 #20435). 여기서 다시 답하면(되돌린 결정) 잊는다 */
  function told(v){
    try {
      if (v === undefined) return sessionStorage.getItem(KEY + ':told') || '';
      if (v) sessionStorage.setItem(KEY + ':told', v); else sessionStorage.removeItem(KEY + ':told');
    } catch (x) {}
    return '';
  }
  /* ── 쓰던 답을 이 기기에(이슈 #20683, web/decsend.js `draft`) ──
     kept: 결정마다 마지막으로 적었거나 받은 초안(`sig`) — 이것과 다를 때만 적고, 다르게 온 것만 받는다. 다른 창이 고친 결정을 옛것으로 덮지
     않는다. lost: 이 기기에 못 적은 결정(파일은 `lostPic`) — 셸이 떠나기 전에 묻는다. filing: 파일을 적는 중인 수, reading: 파일을 읽는
     중인 결정 → 그 읽기 하나({결정: 표}) */
  var kept = {}, lost = {}, lostPic = {}, filing = {}, reading = {};
  var READ_MS = 3000;             /* 파일 읽기가 이만큼 안 끝나면 못 읽은 것으로 친다 — 보내기를 풀되 한 번 알린다(`warned`) */
  /* 붙인 파일을 아직 다 모르는 결정 — 보내기를 잠근다. 못 읽은 것이면 잠그지 않는다: 끝내 안 읽히는 저장소가 답을 막는다 */
  function unread(did){ var d = D[did]; return !!(reading[did] || (d && d.part)) && !(d && d.nofile); }
  function longSel(k, sel){ var o = {}; if (!sel) return null; Object.keys(sel).forEach(function(f){ o['d' + k + '_' + f] = sel[f]; }); return o; }
  function own(){ var K = window.wdKeep; if (K && K.own) K.own(slotEl, !Object.keys(lost).length && !Object.keys(lostPic).length); }
  function forget(did, leaveIt){ delete lost[did]; delete lostPic[did]; kept[did] = ''; if (!leaveIt) T.save(iid, did, null); own(); }
  function packed(d, again){ var o = {sel: d.sel, touched: d.touched, fill: d.fill, mode: d.mode, text: d.text}; if (again) o.again = true; return o; }
  function store(){
    Object.keys(D).forEach(function(k){
      var d = D[k], s = d.done ? '' : T.sig(d, k);
      if (d.done || s === (kept[k] || '')) return;
      if (T.save(iid, k, packed(d))) delete lost[k]; else lost[k] = 1;
      kept[k] = s;
    });
    own();
  }
  function picOf(f, fresh){ var url = ''; try { url = X.isImage(f) ? URL.createObjectURL(f) : ''; } catch (x) { url = ''; } return {file: f, url: url, fresh: !!fresh}; }
  /* 고른 파일을 적는다. 다 적기 전에는 다른 창의 파일로 바꾸지 않는다. 못 적었으면 이 화면에만 있다.
     part: 저장된 파일을 아직 못 읽었는데 더 붙였다 — 여기 있는 것만 적으면 저장된 것이 사라지니, 적을 때 저장된 목록(`base`)에 잇고 다 적은 뒤
     카드에도 함께 세운다 */
  function keepImgs(did){
    var d = st(did);
    if (!d.part && (reading[did] || d.nofile)) {
      d.part = true;
      setTimeout(function(){ if (D[did] === d && d.part && !d.nofile) { d.nofile = true; redraw(); } }, READ_MS);
    }
    filing[did] = (filing[did] || 0) + 1;
    var end = function(ok, pic){
      filing[did]--;
      if (D[did] !== d) { own(); return; }
      if (ok) delete lostPic[did]; else if (d.imgs.length) lostPic[did] = 1;
      if (!filing[did]) {
        var part = d.part, base = d.base;
        d.part = false; d.base = null;
        if (part && (!base || d.grace)) d.nofile = true;
        else {
          d.pic = ok ? pic : (T.load(iid)[did] || {}).pic || '';
          if (part) { d.imgs = base.map(function(f){ return picOf(f); }).concat(d.imgs); d.nofile = d.ack = false; delete reading[did]; }
        }
        if (part) redraw();
      }
      own();
    };
    T.putFiles(iid, did, !d.part ? files(d) : function(l){
      if (D[did] !== d) return l;
      d.base = d.base || l;
      return d.base.concat(files(d));
    }).then(function(pic){ end(true, pic); }, function(){ end(false); });
  }
  /* 글을 치는 중인가 — 그 글은 다른 창이 고친 것으로 덮지 않는다 */
  function typing(did){
    var ta = $('[data-dc-text]');
    return !!ta && open && !rev && curDid === did && document.activeElement === ta && document.hasFocus() && !!ta.value.trim();
  }
  function some(d){ return !!String(d.text || '').trim() || !!(d.sel && Object.keys(d.sel).length); }
  /* 기기의 초안을 따라간다 — 나가는 중이거나 끝난 답은 건너뛴다. 여기서는 적지 않는다(두 창이 되받아 맴돈다). 바뀐 것이 있으면 참 */
  function follow(all, first){
    var hit = false;
    Object.keys(all).concat(Object.keys(D)).forEach(function(k){
      var g = all[k] || null, d = D[k], s = T.sig(g), ta;
      if ((d && (d.done || d.grace)) || s === (kept[k] || '')) return;
      d = st(k);
      d.sel = longSel(k, g && g.sel); d.touched = !!(g && g.touched); d.fill = {}; d.mode = g ? g.mode : '';
      if (g) Object.keys(g.fill).forEach(function(f){ d.fill[f] = 1; });
      if (!typing(k)) {
        d.text = g ? g.text : '';
        if (k === curDid && !rev && (ta = $('[data-dc-text]')) && ta.value !== d.text) { ta.value = d.text; grow(ta); }
      }
      if (!d.hand) d.from = g && some(d) ? g.at : 0; else if (!s) d.from = 0;
      kept[k] = s; delete lost[k];
      hit = true;
    });
    return pics(all, first) || hit;
  }
  /* 파일은 표(`pic`)가 바뀐 결정만 다시 읽는다. first: 카드가 처음 섰다 — 표가 없던 때의 파일도 찾는다. 바로 비운 것이 있으면 참 */
  function pics(all, first){
    var want = {}, any = false, drew = false;
    var idle = function(k){ var d = D[k]; return !filing[k] && !(d && (d.done || d.grace)); };
    Object.keys(all).concat(Object.keys(D)).forEach(function(k){
      var d = D[k], p = (all[k] && all[k].pic) || '';
      if (!idle(k) || p === ((d && d.pic) || '')) return;
      if (p) { if (!reading[k] || reading[k][k] !== p) { want[k] = p; reading[k] = want; any = true; } return; }
      delete reading[k];
      if (d.imgs.length || d.nofile) drew = true;
      letGo(d); d.imgs = []; d.pic = ''; d.nofile = d.ack = false;
    });
    if (!any && !first) return drew;
    var mark = function(){ Object.keys(want).forEach(function(k){ if (want[k] && reading[k] === want && idle(k)) st(k).nofile = true; }); };
    var late = setTimeout(function(){ mark(); if (any && card) redraw(); }, READ_MS);
    var end = function(){
      clearTimeout(late);
      Object.keys(reading).forEach(function(k){ if (reading[k] === want) delete reading[k]; });
      if (card) redraw();
    };
    T.files(iid).then(function(got){
      if (first) Object.keys(got).forEach(function(k){ if (!(k in want)) want[k] = ''; });
      Object.keys(want).forEach(function(k){
        var d = D[k];
        if (!idle(k) || (want[k] ? reading[k] !== want : !isOpen(artOf(k)) || (d && d.imgs.length))) return;
        d = st(k);
        letGo(d);
        d.imgs = (got[k] || []).map(function(f){ return picOf(f); });
        d.pic = want[k];
        d.nofile = !!want[k] && !d.imgs.length;      /* 표는 있는데 파일이 없다 */
        d.ack = false;
      });
      end();
    }, function(){ mark(); end(); });
    return drew;
  }
  /* 못 읽은 파일이 있으면 처음 누름은 알리기만 한다 — 사람이 알고 다시 눌러야 나간다. 그새 한 번 더 읽어 본다. 보내도 되면 참 */
  function warned(dids){
    var l = dids.filter(function(k){ return st(k).nofile && !st(k).ack; });
    if (!l.length) return true;
    l.forEach(function(k){ st(k).ack = true; });
    lastGo = Date.now();
    pics(T.load(iid));
    redraw();
    return false;
  }
  function nofileText(d){ return '붙인 파일을 읽지 못했다 — ' + (d.ack ? '보내기를 한 번 더 누르면 그 파일은 빼고 나간다' : '이대로 보내면 그 파일은 빠진다'); }
  /* 서버가 말한 열린 결정만 남긴다 — said: 받은 글이 연 결정들(여기서 답한 장으로 바꾸기 전), when: 그 글을 달라고 한 때(모르면 0).
     팀원 요청은 카드가 없어도 물음이 열려 있다(`a.tk-ask`) */
  /* 여기서 답이 나가는 중인 결정은 아직 열린 것으로 친다 — 답의 끝보다 새 조각이 먼저 오면 다른 창이 그새 고친 초안까지 지운다.
     끝이 오면 `finish` 가 새 초안인지 보고 가른다 */
  function sweep(said, when){
    var going = Object.keys(D).filter(function(k){ return D[k] && D[k].grace; });
    if (card || !root.querySelector('a.tk-ask')) T.sweep(iid, said.concat(going), null, when);
  }
  /* 이 문서의 글을 서버에 달라고 한 때. 「뒤로」나 탭 되살리기가 캐시의 옛 글을 그렸으면 0 — 그 뒤 생긴 결정을 모르는 글이다 */
  function born(){
    var p = window.performance, n = null;
    try { n = p.getEntriesByType('navigation')[0]; } catch (x) { n = null; }
    return n && !n.deliveryType && n.transferSize !== 0 ? p.timeOrigin : 0;
  }

  /* 장(article) 읽기 */
  function arts(){ return $$('.dc-cards>article.dc-d'); }
  function artOf(did){ return arts().filter(function(a){ return a.getAttribute('data-did') === String(did); })[0] || null; }
  function isOpen(a){ return !!a && a.getAttribute('data-state') === 'open'; }
  /* 사람이 아직 답하지 않은 장 — 서버에는 열렸어도 유예·올리는 중이면 답한 것으로 세고 건너뛴다(되돌리면 다시 남은 결정이다) */
  function todo(a){ var d = a ? D[a.getAttribute('data-did')] : null; return isOpen(a) && !(d && (d.grace || d.done)); }
  function didOf(a){ return a.getAttribute('data-did'); }
  function parked(a){ return a.getAttribute('data-parked') === '1'; }
  function todos(){ return arts().filter(todo); }
  /* 비밀값 카드(이슈 #20726) — 여기서 답하지 않고 값 넣는 화면으로 간다. 남은 결정으로는 세지만 고르는 수·「다음」·「보낼 답」에는 들지 않는다 */
  function secret(a){ return !!a && a.getAttribute('data-kind') === 'secret'; }
  function onSecret(){ var a = cur(); return secret(a) && isOpen(a); }
  function mains(){ return todos().filter(function(a){ return !parked(a) && !secret(a); }); }
  /* 여럿인가(이슈 #20056 판단 7) — 밀어 두지 않은 남은 결정이 둘 이상. 하나면 지금까지처럼 그 장에서 바로 보낸다 */
  function multi(){ return mains().length > 1; }
  function filled(a){ return Object.keys(st(didOf(a)).fill).length > 0; }
  /* 「보낼 답」을 거치나(판단 6·22) — 여럿이거나, 하나뿐인 묶음 결정에 제안으로 채운 물음이 있다(사람이 하나씩 고르지 않은 답은 보고 나서
     나간다) */
  function rv(){ var m = mains(); return m.length > 1 || (m.length === 1 && m[0].getAttribute('data-kind') === 'bundle' && filled(m[0])); }
  /* 이 장의 단추가 「다음」인가 — 여럿이 아니면 밀어 둔 결정은 그 장에서 바로 보낸다(판단 21) */
  function gated(a){ return !!a && rv() && (multi() || !parked(a)); }
  /* 하나짜리 — 기본값을 미리 골라 둘 장(서버 `decision_panel.models` 와 같은 규칙) */
  function solo(){ var m = mains(), z = todos(), t = m.length || z.some(function(a){ return secret(a) && !parked(a); }) ? m : z.filter(function(a){ return !secret(a); }); return t.length === 1 ? t[0] : null; }
  /* 미리 고르기를 지금 남은 수에 맞춘다(판단 8, 문항 4) — 사람이 손대지 않은 장(`sel` 이 없다)만: 하나뿐이고 제안이 기본값이면 켜고, 다시
     여럿이 되면 비운다. 그래서 「골랐다」는 수에 기계가 고른 답이 들지 않는다 */
  function preset(){
    var one = solo();
    todos().forEach(function(a){
      if (st(didOf(a)).sel) return;
      var m = metaOf(a), want = a === one && a.hasAttribute('data-dflt') ? sugOf(m) : {}, n = ('d' + m.did + '_').length;
      $$('input[type=radio]', a).forEach(function(r){ var on = X.onOf(r, want, r.name.slice(n)); if (r.checked !== on) r.checked = on; });
    });
  }
  /* 제안 값을 칸으로 — {b0: '0', b1: '1'} · {opt: '2'} · {sq: '3'} */
  function sugOf(m){
    var out = {};
    if (!m.sug) return out;
    if (m.kind === 'bundle') m.sug.split(',').forEach(function(v, i){ out['b' + i] = v; });
    else out[m.sq && m.sq === m.sug ? 'sq' : 'opt'] = m.sug;
    return out;
  }
  /* 골랐나 — 보기를 다 골랐거나 글·파일이 있다. 그림 상한을 넘은 결정은 보낼 수 없어 안 고른 것으로 센다(문항 22) */
  function chosen(a){ if (secret(a)) return false; var k = look(a); return !over(k.d) && (k.draft || complete(k.s)); }
  /* 「보낼 답」에서 나갈 장들 — 여럿이면 골라 둔 밀어 둔 결정도 같이(판단 21), 하나면 그 하나 */
  function outgo(){ return (multi() ? todos() : mains()).filter(chosen); }
  function saveText(){ if (rev || !open) return; var ta = $('[data-dc-text]'), d = curDid ? st(curDid) : null; if (ta && d && !d.done) d.text = ta.value; }      /* 접힌 채 새로 실린 카드의 글 칸은 아직 안 채운 것이다 — 읽으면 초안의 글을 지운다 */
  function metaOf(a){
    return {did: a.getAttribute('data-did'), kind: a.getAttribute('data-kind'), sug: a.getAttribute('data-sug') || '', sq: a.getAttribute('data-sq') || '',
            nq: +a.getAttribute('data-nq') || 1, parked: parked(a), addr: a.getAttribute('data-addr') || '',
            fix: a.getAttribute('data-fix') || '', asks: a.getAttribute('data-asks') || '', sets: X.foldSets(a)};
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
    var m = metaOf(a), d = st(m.did), draft = draftOf(d), s = pick(m, entriesOf(a), {text: !!String(d.text || '').trim(), imgs: d.imgs.length});
    var mode = modeOf(s, {chosen: d.mode, touched: d.touched});
    var L = goLabel(s, {draft: draft, mode: mode});
    if (unread(m.did)) L.off = true;              /* 다른 창에서 붙인 파일을 읽는 중 — 파일 없이 나가면 안 된다 */
    return {m: m, s: s, d: d, draft: draft, mode: mode, L: L};
  }
  function heads(a){
    var out = [], sqHead = '';
    $$('input[type=radio]', a).forEach(function(r){
      if (!r.checked || r.closest('[data-sfold]')) return;      /* 접힌 갈림길은 한마디로 말한다(`sendText`) */
      if (/_sq$/.test(r.name)) sqHead = r.getAttribute('data-head') || ''; else out.push(r.getAttribute('data-head') || '');
    });
    return {heads: out, sqHead: sqHead};
  }
  /* 쓰던 결정 답이 있나(판단 33) — 글·파일, 여럿이면 골라 두고 안 보낸 보기도. 유예·올리는 중인 답은 카드 밖 줄에 있어 카드를 붙들지
     않는다 */
  function anyDraft(){
    var many = !!card && rv();
    return Object.keys(D).some(function(k){ var d = D[k]; return todo(artOf(k)) && (draftOf(d) || (many && !!d.sel && Object.keys(d.sel).length > 0)); });
  }
  /* 밀어 두기·되올리기는 화면을 옮기는 폼이라 그림을 올리는 중에는 잠근다 — 떠나면 XHR 이 끊긴다. 유예 중인 답은 떠날 때 나가니 다른
     결정의 단추는 막지 않고, 답한 그 결정의 것만 막는다 */
  function footLock(){
    var up = G.some(function(g){ return g.kind === 'up'; });
    arts().forEach(function(a){
      var d = D[a.getAttribute('data-did')], b = up || !!(d && busy(d));
      $$('.dc-foot button:not(.wait-sw):not([data-dc-wipe])', a).forEach(function(x){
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
      if (!ok) { d.sel = null; d.fill = {}; return; }
      /* 제안으로 채운 뒤 밀어 둔 결정 — 사람이 고른 것이 아니니 밀어 두면서 비운다(나머지와 함께 나가지 않게) */
      if (parked(a)) unfillOne(a, d);
      rs.forEach(function(r){ r.checked = X.onOf(r, d.sel, r.name); });
    });
  }
  /* 채운 물음만 `sel` 에서 뺀다 */
  function unfillOne(a, d){
    Object.keys(d.fill).forEach(function(f){ if (d.sel) delete d.sel['d' + didOf(a) + '_' + f]; });
    d.fill = {};
  }
  function keepSel(a){
    var d = st(a.getAttribute('data-did')), sel = {};
    $$('input[type=radio]', a).forEach(function(r){ if (r.checked && !X.sealed(r)) sel[r.name] = r.value; });
    d.sel = sel;
  }

  /* ── 그리기 ── */
  function cur(){ return rev ? null : artOf(curDid); }
  function pos(){ return rev ? 1e6 : arts().indexOf(artOf(curDid)); }
  function txt(sel, t){ var el = $(sel); if (el && el.textContent !== String(t)) el.textContent = String(t); }
  function hide(sel, on){ $$(sel).forEach(function(el){ el.hidden = !!on; }); }
  /* 접기 단추는 답 칸과 「보낼 답」 쪽에 하나씩 있고 보이는 것은 하나다 — 초점은 보이는 쪽으로 */
  function foldBtn(){ return $((rev ? '.dc-rans' : '.dc-ans') + ' [data-dc-fold]'); }
  /* 머리 — 넘길 장이 있거나 일괄 단추가 섰을 때만 한 줄(이슈 #20562 판단 5). 남은 수와 세션 낱말(`leftWord`)은 접기 줄과 장 맨 아래 줄이 말한다 */
  var leftWord = '', nextWord = '';
  function head(){
    var all = arts(), a = cur(), i = all.indexOf(a), n = all.length, left = todos().length, done = n - left, z = todos().filter(parked).length;
    var one = rv(), nav = n > 1 || rev, h = $('.dc-head');
    txt('.dc-i', i + 1); txt('.dc-n', n); txt('.dc-pg .dc-done', done);
    if (z >= left) z = 0;
    leftWord = '남은 ' + left + '건 · ' + wordOf(flag('live'), flag('wait'), z);
    nextWord = afterOf(flag('live'), flag('wait'), z);
    $$('.dc-foot .dc-w').forEach(function(el){ if (el.textContent !== leftWord) el.textContent = leftWord; });
    card.setAttribute('aria-label', '결정 카드 — 남은 ' + left + '건');
    hide('.dc-pg .done', !done || one);
    hide('.dc-pg .pos', !nav || rev); hide('.dc-rpos', !rev);
    var pv = $('[data-dc-pg="-1"]'), nx = $('[data-dc-pg="1"]'), last = i >= n - 1, to = last && one ? '보낼 답' : '다음 결정';
    if (pv) { pv.hidden = !nav; pv.disabled = !rev && i <= 0; }
    if (nx) { nx.hidden = !nav || rev; nx.disabled = last && !one; nx.title = to; nx.setAttribute('aria-label', to); }
    allBtn();
    var all1 = $('[data-dc-all]');
    if (h) h.hidden = !(nav || (all1 && !all1.hidden));
    root.classList.toggle('dc-many', open && one);
    root.classList.toggle('dc-rvon', open && rev);
    card.classList.toggle('many', one);
  }
  function flag(n){ return card.getAttribute('data-' + n) === '1'; }
  function panes(){
    hide('.dc-cards', rev); hide('[data-dc-rev],[data-dc-rans]', !rev);
    if (rev) hide('.dc-ans', true);
  }
  function show(did){
    var from = pos();
    clearTimeout(tm);
    rev = false;
    curDid = String(did);
    wmsg = '';
    arts().forEach(function(a){ a.hidden = a.getAttribute('data-did') !== curDid; });
    panes();
    var c = $('.dc-cards');
    if (c) c.scrollTop = 0;
    drawer(false);
    var ta = $('[data-dc-text]');
    if (ta) { ta.value = st(curDid).text || ''; grow(ta); }
    seen();
    paint();
    moved(from);
  }
  /* 「보낼 답」 — 카드의 마지막 쪽(이슈 #20056 판단 18) */
  function review(){
    var from = pos(), el;
    clearTimeout(tm);
    if (open) saveText();
    rev = true; ret = false; wmsg = '';
    panes();
    drawer(false);
    if ((el = $('[data-dc-rev]'))) el.scrollTop = 0;
    seen();
    paint();
    moved(from);
  }
  /* 쪽이 바뀌었다 — 「보낼 답」을 거치는 카드만. 초점을 카드 몸으로 옮긴다: 누르고 있는 Enter 가 새 쪽의 단추에 닿지 않게, 화면 읽기는 새
     쪽을 읽게. 초점이 카드 밖(다른 것을 쓰는 중)이면 뺏지 않는다 */
  function moved(from){
    var to = pos(), el = rev ? $('[data-dc-rev]') : cur(), act = document.activeElement;
    if (!open || from === to || !el || !rv()) return;
    if (!act || act === document.body || card.contains(act)) { if (!rev) el.tabIndex = -1; el.focus({preventScroll: true}); }
    var b = el.querySelector('.dc-body');
    if (!b || !b.animate || from < 0 || (window.matchMedia && window.matchMedia('(prefers-reduced-motion:reduce)').matches)) return;
    b.animate([{transform: 'translateX(' + (to > from ? SHIFT : -SHIFT) + 'px)', opacity: 0}, {transform: 'none', opacity: 1}], {duration: TRANS, easing: EASE});
  }
  /* 카드를 펼 자리 — want 가 있으면 그 장. 「보낼 답」을 거치는 카드는 안 고른 첫 결정, 다 골랐으면 보낼 답(판단 13), 아니면 보던 장이나
     첫 남은 결정. 갈 곳이 없으면 false */
  function place(want){
    var did = want && artOf(want) ? want : '';
    if (!did && rv()) {
      var u = mains().filter(function(a){ return !chosen(a); })[0];
      if (!u) { review(); return true; }
      did = didOf(u);
    }
    did = did || pickDid('');
    if (!did) return false;
    show(did);
    return true;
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
  /* 저장에서 되살린 줄 「이어 쓰는 중 · … · 비우기」(web/keep.js `line`) — 알림 줄 아래, 보기와 보내기 사이. at 이 0 이면 걷는다 */
  function keptLine(at){
    var K = window.wdKeep, el = $('.dc-ans>.kp-line'), n;
    if (el && at && el._did === curDid && el._at === at) return;
    if (el) el.remove();
    if (!at || !K || !K.line) return;
    n = K.line(at, wipe);
    n._did = curDid; n._at = at;
    $('[data-dc-msg]').insertAdjacentElement('afterend', n);
  }
  /* 접기 줄 왼쪽 — now: `nowOf` 값(null 이면 남은 수와 세션 낱말), done: 이미 답한 장. 줄에서 줄인 글의 전문은 툴팁에 둔다 */
  function nowPaint(now, done){
    var el = $('[data-dc-say]');
    if (!el) return;
    el.title = now && !done ? now.a : '';
    el.classList.toggle('done', !!done);
    setHtml(el, done ? icon('check_circle') + '<span>답한 결정이다</span>' : !now ? icon('priority_high') + '<span class="num">' + esc(leftWord) + '</span>'
      : '<span class="dc-nl">' + (now.l ? '<span class="dc-l">' + now.l + '</span>' : '') + '<span class="dc-a">' + esc(now.a) + '</span>' + (now.p ? '<span class="dc-p">' + esc(now.p) + '</span>' : '') + '</span>'
        + (now.l && nextWord ? '<span class="dc-nx">' + esc(nextWord) + '</span>' : ''));      /* 덜 고른 묶음(앞말 없음)은 아직 못 보낸다 */
  }
  /* 카드를 지금 상태로 — 머리와, 지금 장의 답 칸(알림·고른 그림·갈래·접기 줄·답 줄) 또는 「보낼 답」 쪽. 이미 답한 장이면 알림과 접기
     줄만 남는다 — 접을 길은 늘 있다(이슈 #20562). 「보낼 답」을 보던 중 거칠 일이 없어졌으면(하나만 남았거나 채운 것을 비웠다) 남은 결정의 장으로 간다(문항 14) —
     누른 사람 없이 바뀔 수도 있어 둘째 누름을 막는다 */
  function paint(){
    var ans = $('.dc-ans');
    if (!ans) return;
    preset();
    arts().forEach(X.foldPaint);
    if (rev && !rv()) {
      var left1 = mains()[0] || todos()[0];
      if (left1) { if (open) lastGo = Date.now(); show(didOf(left1)); return; }
      rev = false; panes();
    }
    var a = cur(), many = gated(a), sum = $('[data-dc-sum]');
    gate = many;
    head();
    footLock();
    hide('[data-dc-qnote]', !(qnote && cqUp));
    card.classList.remove('ready');
    /* 비밀값 장에는 쓸 칸이 없다. 대화 작성 줄도 보통 장처럼 숨는다 — 바로 밑에 서 있으면 사람이 거기에 값을 친다. 물으려면 접는다 */
    var sec = !rev && onSecret();
    if (rev) { paintRev(); return; }
    var counts = rv() && (multi() || many);          /* 접기 줄 왼쪽이 고른 수다 */
    if (sum) { sum.hidden = !counts; if (counts) sumPaint(sum); }
    hide('[data-dc-say]', counts);
    ans.hidden = false;
    ans.classList.toggle('dc-goneonly', !isOpen(a));
    if (!isOpen(a)) {
      if (a) $$('input[type=radio]', a).forEach(function(r){ r.disabled = true; });
      var dg = a ? D[a.getAttribute('data-did')] : null, gone = !!(dg && dg.gone);
      setHtml($('[data-dc-msg]'), gone ? msgHtml('warn', icon('info'), GONE) : '');
      nowPaint(null, true);
      return;
    }
    if (sec) {
      setHtml($('[data-dc-msg]'), wmsg ? msgHtml('bad', icon('warning'), wmsg) : '');
      keptLine(0);
      hide('.dc-row,[data-dc-tray],[data-dc-seg],[data-dc-grace]', true);
      drawer(false);
      nowPaint(null);
      return;
    }
    var k = look(a), d = k.d, m = k.m, addr = m.addr, n = d.imgs.length;
    var gg = d.grace, lock = !!gg;
    $$('input[type=radio]', a).forEach(function(r){ r.disabled = lock; });
    var wipe = $('[data-dc-wipe]', a);
    if (wipe) wipe.hidden = lock || !multi() || !(k.draft || k.s.sq || k.s.picked);
    /* 알림 줄 — 실패(판단 21)·멈춤 */
    var msg = '';
    /* 앞머리가 「못 보냈다」를 이미 말한다 — 공용 글의 같은 앞말은 여기서만 뗀다(web/decsend.js 는 공유 판도 쓴다) */
    if (d.failed && many) msg += msgHtml('bad', icon('warning'), '못 보냈다 — ' + d.failed + '. 고른 답은 그대로 있다 — 보낼 답에서 다시 보낸다');
    else if (d.failed) msg += msgHtml('bad', icon('warning'), FAIL + ' · ' + X.failText(d.failed, n).replace(/^보내지 못했다 — /, ''));
    else if (d.stopped) msg += msgHtml('info', icon('info'), X.STOP);
    if (d.nofile) msg += msgHtml('bad', icon('warning'), nofileText(d));
    if (wmsg) msg += msgHtml('bad', icon('warning'), wmsg);
    setHtml($('[data-dc-msg]'), gg ? '' : msg);
    keptLine(!gg && d.from && some(d) ? d.from : 0);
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
    var row = $('.dc-row'), seg = $('[data-dc-seg]');
    if (row) row.hidden = !!gg;
    /* 접기 줄과 두 갈래(판단 15) — 갈래는 보기와 글·파일이 둘 다 있을 때만 선다(이슈 #20562 판단 12: 한쪽만이면 고를 것이 없다) */
    var h = heads(a), now = nowOf(k.s, {heads: h.heads, sqHead: h.sqHead, mode: k.mode, text: !!String(d.text || '').trim(), imgs: n, got: X.gotText(files(d))});
    nowPaint(now, !!gg);
    card.classList.toggle('ready', !counts && !gg && !!now);
    if (seg) {
      seg.hidden = !k.draft || !complete(k.s) || !!gg;
      var fb = seg.querySelector('[data-mode=free]'), ab = seg.querySelector('[data-mode=attach]');
      var ah = k.s.sq ? h.sqHead : k.m.kind === 'bundle' ? '고른 조합' : h.heads[0] || '';
      if (fb) { fb.setAttribute('aria-checked', k.mode === 'free' ? 'true' : 'false'); fb.disabled = lock; }
      if (ab) {
        ab.setAttribute('aria-checked', k.mode === 'attach' ? 'true' : 'false');
        ab.disabled = lock;
        setHtml(ab, '<span>' + esc('덧붙임 — 「' + ah + '」') + '</span>');
      }
      seg.setAttribute('aria-label', '결정 ' + addr + ' 에 이 글·파일을 어떻게 보내나');
    }
    /* 답 줄 */
    var ta = $('[data-dc-text]'), plus = $('[data-dc-plus]'), go = $('[data-dc-go]');
    if (ta) {
      /* 여럿이면 어느 결정에 쓰는 글인지, 하나면 무엇을 하면 되는지를 칸 안에서 말한다 */
      var say = addr + ' 에 답할 글';
      ta.setAttribute('aria-label', '결정 ' + say);
      if (!many) say = hintOf(k.s);
      else if (k.s.need) say = addr + ' 의 ' + hintOf(k.s);
      if (ta.placeholder !== say) { ta.placeholder = say; grow(ta); }     /* 좁은 창에서 안내 글이 두 줄로 접혔다 짧아지면 칸도 줄인다 */
    }
    hide('[data-dc-step]', !many);
    if (plus) plus.disabled = lock;
    if (go) {
      var lab = (d.failed ? '다시 보내기 — ' : '') + k.L.t;
      go.hidden = many;
      go.disabled = lock || k.L.off || !!ov;
      go.setAttribute('aria-label', lab); go.title = lab;
      setHtml(go, d.failed ? icon('refresh') : icon('send'));
    }
    if (lock) drawer(false);
  }
  /* 「제안대로 n건 고르기」가 지금 채울 결정들 */
  function bulkNow(){
    return bulkOf(arts().map(function(a){
      var d = D[a.getAttribute('data-did')] || blank();
      return {m: metaOf(a), entries: entriesOf(a), todo: todo(a), text: !!String(d.text || '').trim(), imgs: d.imgs.length};
    }));
  }
  /* 머리 일괄 단추(이슈 #20056 판단 15·17·22) — 고를수록 수가 줄고 0이면 숨는다. 「보낼 답」에서 더 채울 것이 없으면 같은 자리가 「채운 n건
     비우기」다. 하나뿐이면 묶음 결정을 보고 있을 때만 */
  function allBtn(){
    var b = $('[data-dc-all]');
    if (!b) return;
    var m = mains(), one = m.length < 2, n = bulkNow().length, a = cur();
    if (one && !(a && a === m[0] && a.getAttribute('data-kind') === 'bundle')) n = 0;
    var h = X.headLabel(n, rev ? m.filter(filled).length : 0, one);
    b.hidden = !h;
    if (!h) return;
    if (b.textContent !== h.text) b.textContent = h.text;
    b.title = h.tip;
    b.setAttribute('data-act', h.act);
  }
  function sumPaint(el){
    var m = mains(), p = multi() ? todos().filter(function(a){ return parked(a) && chosen(a); }).length : 0;
    var o = {n: m.length + p, k: m.filter(chosen).length + p, done: arts().length - todos().length, one: multi() ? 0 : +m[0].getAttribute('data-nq')};
    var all = !!o.one || o.k === o.n;
    el.classList.toggle('all', all);
    setHtml(el, (all ? icon('check_circle') : '') + '<span class="t num">' + esc(sumText(o)) + '</span><span class="go">보낼 답 보기'
      + icon('chevron_right') + '</span>');
  }

  /* ── 보낼 답(이슈 #20056 판단 18~20) ── 나갈 답과 남는 결정. 행 하나가 그 결정으로 가는 단추 하나이고 안에 다른 단추가 없다. 물음·답·
     결과를 자르지 않는다 — 「…은 밖이다」가 잘리면 뜻이 뒤집힌다 */
  function tag(sug){ return sug ? '<span class="dc-tag">제안</span>' : '<span class="dc-tag mute">직접</span>'; }
  function line(sug, html){ return '<span class="a">' + tag(sug) + '<span>' + html + '</span></span>'; }
  function badLine(t){ return '<span class="bad">' + icon('warning') + '<span>' + esc(t) + '</span></span>'; }
  function onHtml(r){
    var w = r.getAttribute('data-det') || '';
    return esc(r.getAttribute('data-head') || '') + (w ? '<span class="w">' + esc(w) + '</span>' : '');
  }
  /* 나갈 답 — 제안 그대로면 「제안」, 다르게 골랐거나 글·파일이면 「직접」 */
  function answerHtml(a, k){
    var t = String(k.d.text || '').trim(), h = '', on = $$('input[type=radio]', a).filter(function(r){ return r.checked; });
    if (k.draft && k.mode === 'free') h = line(false, t ? '「' + esc(t) + '」' : '붙인 파일로 답한다');
    else {
      if (k.s.sq) h = line(same(k.s), esc(heads(a).sqHead));
      else if (k.m.kind === 'bundle') on.forEach(function(r){
        var i = +r.name.split('_b')[1], q = r.closest('.dc-q').querySelector('legend');
        h += line(k.s.prop && k.s.propv.split(',')[i] === r.value, esc(q ? q.textContent : '') + ': ' + onHtml(r));
      });
      else if (on[0]) h = line(same(k.s), onHtml(on[0]));
      if (t) h += '<span class="a">덧붙임 「' + esc(t) + '」</span>';
    }
    if (k.d.imgs.length) h += '<span class="tg">' + k.d.imgs.filter(function(im){ return im.url; }).slice(0, 3).map(function(im){ return im.url ? '<img alt="" src="' + esc(im.url) + '">' : ''; }).join('')
      + '<span class="num">' + X.gotText(files(k.d)) + '</span></span>';
    return h;
  }
  function stayHtml(a, k){
    var ov = over(k.d);
    if (secret(a)) return '<span class="a">' + (parked(a) ? '밀어 둔 결정 — 그대로 둔다' : a.getAttribute('data-say') || '값 넣는 화면에서 넣는다') + '</span>';
    if (parked(a) && !(multi() && (ov || k.s.picked))) return '<span class="a">밀어 둔 결정 — 그대로 둔다</span>';
    if (ov) return badLine(ov);
    return '<span class="a">' + (k.s.picked ? '물음 ' + (k.s.fold ? k.s.fold.n : k.s.n) + '개 중 ' + k.s.picked + '개만 골랐다' : k.s.prop ? '아직 안 골랐다' : '아직 안 골랐다 — 세션 제안이 없다') + '</span>';
  }
  function rowHtml(a, goes){
    var k = look(a), nm = nameOf(k.m.did);
    /* 「[주간 회고 제언]」 같은 갈래 머리말은 행마다 같아 앞자리만 먹는다 — 이 목록에서만 뗀다(전문은 툴팁과 그 장) */
    return '<button type="button" class="dc-rr" data-dc-to="' + esc(k.m.did) + '" title="' + esc(nm.addr + ' ' + nm.title) + '"><span class="m"><span class="dc-rq"><span class="num">'
      + esc(nm.addr) + '</span> ' + esc(nm.title.replace(/^\[[^\]]+\]/, '').trim()) + '</span><span class="r">' + (goes ? answerHtml(a, k) : stayHtml(a, k))
      + (k.d.failed ? badLine('못 보냈다 — ' + k.d.failed) : '') + (goes && k.d.nofile ? badLine(nofileText(k.d)) : '') + '</span></span>' + icon('chevron_right') + '</button>';
  }
  /* 바뀐 것만 다시 쓴다 — 뒤에서 조각을 맞춰도 초점과 그림이 깜박이지 않게. 다시 썼으면 초점이 있던 행을 되찾는다 */
  function keepHtml(el, html){
    if (!el || el._h === html) return;
    var act = document.activeElement, to = act && el.contains(act) ? act.getAttribute('data-dc-to') : null;
    el.innerHTML = el._h = html;
    if (to) { var b = el.querySelector('[data-dc-to="' + to + '"]') || $('[data-dc-rev]'); if (b) b.focus({preventScroll: true}); }
  }
  function paintRev(){
    var go = outgo(), rest = todos().filter(function(a){ return go.indexOf(a) < 0; }), n = go.length, btn = $('[data-dc-sendall]');
    var html = function(goes){ return function(a){ return rowHtml(a, goes); }; };
    keepHtml($('[data-dc-rh]'), n ? '보낼 답 <span class="num">' + n + '건</span>' : '');
    keepHtml($('[data-dc-rv]'), n ? go.map(html(true)).join('')
      : '<p class="dc-note info">' + icon('info') + '<span>아직 고른 답이 없다. 한 장씩 고르거나 위 「제안대로」로 한꺼번에 고른다</span></p>');
    $('[data-dc-rv]').classList.toggle('none', !n);
    keepHtml($('[data-dc-sh]'), rest.length ? '안 보내는 결정 <span class="num">' + rest.length + '건</span>' : '');
    keepHtml($('[data-dc-sv]'), rest.map(html(false)).join(''));
    keepHtml($('[data-dc-what]'), esc(whatText({n: n, stay: rest.length, part: rest.some(function(a){ return !parked(a); }), live: flag('live'), wait: flag('wait'),
      secs: secs(), imgs: go.filter(function(a){ return st(didOf(a)).imgs.length; }).map(function(a){ return a.getAttribute('data-addr'); })})));
    if (btn) { btn.disabled = !n; keepHtml(btn, icon('send') + '<span>' + allText(n, rest.length) + '</span>'); }
    watchSize();
    below();
  }
  /* 아래에 다 안 보이는 답이 있나(판단 19) — 굴리는 칸 밖으로 12px 넘게 나간 행을 센다. 알림 줄이 서면 칸이 그만큼 줄어, 없을 때 다 보이면
     세우지 않는다. 막지는 않는다 */
  function belowN(){
    var c = $('[data-dc-rev]'), end = c.getBoundingClientRect().bottom;
    return $$('.dc-rr', c).filter(function(x){ return x.getBoundingClientRect().bottom > end + 12; }).length;
  }
  function below(){
    var b = $('[data-dc-below]'), n, had;
    if (!b || !rev || !open) return;
    had = document.activeElement === b;
    b.hidden = true;
    if ((n = belowN())) {
      b.hidden = false;
      n = belowN() || n;
      setHtml(b, icon('expand_more') + '<span>' + ($$('.dc-rr', $('[data-dc-rev]')).length === 1 ? '아래에 답이 더 있다' : '아래에 ' + n + '건 더 있다') + '</span>');
    } else if (had) $('[data-dc-rev]').focus({preventScroll: true});
  }
  /* 굴리거나, 창이 바뀌거나, 글자 크기 조절(`--fz`)로 글이 길어지면 다시 잰다 */
  var sized = null;
  function watchSize(){
    var c = $('[data-dc-rev]');
    if (!c || sized === c || !window.ResizeObserver) return;
    sized = c;
    var ro = new ResizeObserver(function(){ below(); });
    ro.observe(c); ro.observe(c.firstElementChild);
  }
  document.addEventListener('scroll', function(e){ if (rev && card && e.target === $('[data-dc-rev]')) below(); }, true);
  function tiles(d){
    var box = $('[data-dc-tiles]');
    if (!box) return;
    var have = [].slice.call(box.children).map(function(t){ return t._im; });
    if (have.length === d.imgs.length && have.every(function(im, i){ return im === d.imgs[i]; })) return;
    box.textContent = '';
    d.imgs.forEach(function(im, i){
      var t = document.createElement('div');
      t.className = 'dc-pic' + (X.isImage(im.file) ? '' : ' doc') + (im.fresh ? ' new' : '');
      t._im = im; im.fresh = false;
      t.title = im.file.name || '';
      t.innerHTML = '<span class="ph">' + (X.isImage(im.file) ? '<img alt="' + esc(im.file.name || '') + '" src="' + esc(im.url) + '">'
          : X.fileHtml(icon('description'), im.file, esc)) + '</span>'
        + '<button type="button" class="x" data-dc-x="' + i + '" aria-label="빼기: ' + esc(im.file.name || '') + '" title="빼기">'
        + '<span class="dot">' + icon('close') + '</span></button>';
      /* HEIC 처럼 미리보기를 못 그리는 그림은 칸에 그림 아이콘·형식·크기(판단 23 = 2회차 판단 11) */
      var img = t.querySelector('img');
      if (img) img.addEventListener('error', function(){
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
    else if (gone) h = icon('info') + '<span class="t">' + whoHtml(g, true) + ' ' + esc(g.say || GONE.replace(/^이 결정은 /, '')) + '</span>' + btn('data-dc-close', '닫기');
    else if (g.saved) h = icon('check') + '<span class="t">' + who + ' <span class="s">저장됨 ' + esc(hm(g.saved)) + '</span></span>';
    else if (g.kind === 'left') h = icon('schedule') + '<span class="t">' + who + ' <span class="s">화면을 떠날 때 보냈다</span></span>';
    else if (g.kind === 'up') h = icon('schedule') + '<span class="t">' + who + ' <span class="s">' + g.got + ' 올리는 중</span> <span class="s num dc-up"></span></span>'
      + '<span class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-label="올린 양"><i></i></span>'
      + '<button type="button" class="btn ghost" data-dc-abort title="올리기를 멈춘다 — 답도 파일도 나가지 않고 고른 파일은 남는다">그만</button>';
    else h = icon('schedule') + '<span class="t">' + who + (g.bulk ? '' : ' ' + esc(g.how)) + ' 답함'
      + ' <span class="s">' + (g.sent ? '보내는 중' : g.held ? '곧 보냄' : '<b class="num dc-left-s">' + left(g) + '</b>초 뒤 보냄') + '</span></span>'
      + (g.sent || g.held ? '' : btn('data-dc-undo', '되돌리기') + btn('data-dc-now', '지금 보내기', true));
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
  /* 못 보낸 결정을 카드에서 봤으면(그 장이나 「보낼 답」의 그 행에 같은 까닭이 선다) 줄에서 뺀다 */
  function seen(){ if (!open) return; if (rev) todos().forEach(function(a){ unfail(didOf(a)); }); else unfail(curDid); }
  function unfail(did){
    G.slice().forEach(function(g){
      var i = g.kind === 'fail' ? g.dids.indexOf(String(did)) : -1;
      if (i < 0) return;
      g.dids.splice(i, 1); g.names.splice(i, 1);
      if (g.dids.length) rowPaint(g); else delRow(g);
    });
  }
  /* 줄이 바뀐 뒤 카드의 수·잠금·띠를 맞춘다 */
  function redraw(was){
    was = was === undefined ? gate : was;
    if (card) paint();
    /* 누른 사람 없이 「다음」이 보내기로 바뀌었다 — 이미 내려오던 누름이 미리 고른 기본값을 보내지 않게 둘째 누름과 같은 시간을 막는다 */
    if (was && !gate && open && !rev) lastGo = Date.now();
    band();
  }

  /* 하나짜리에서 사람이 고르거나 쓴 답이 안 나가고 있나 — 기계가 미리 고른 기본값은 치지 않는다(이슈 #20825) */
  function waiting1(){ var a = card && !rv() ? solo() : null, d = a ? st(didOf(a)) : null; return !!d && chosen(a) && some(d); }
  /* 머리 띠(판단 28) — 「남은 결정 n건 · m건 중 k건 답함」, 골라 두고 안 보냈으면 「고른 k건은 아직 안 보냈다」(이슈 #20056 판단 13 — 다
     골라 놓고 보낸 줄 안다). 하나짜리면 「아직 안 보냄」(폰에서 한 줄에 선다, 이슈 #20825). 카드가 펴진 동안은 숨고(web/talk.css) 같은 자리에 접기 줄이 선다(이슈 #20562) */
  function band(){
    var b = root.querySelector('a.tk-dec');
    if (!b) return;
    var all = card ? arts() : [], n = all.filter(todo).length, done = all.length - n, held = card && rv() ? outgo().length : 0;
    b.hidden = !n;
    b.setAttribute('aria-expanded', open ? 'true' : 'false');
    var dn = b.querySelector('.tk-decn'), dd = b.querySelector('.tk-decd');
    if (dn && dn.firstChild && dn.firstChild.nodeType === 3) dn.firstChild.nodeValue = '남은 결정 ' + n + '건';
    if (dd) dd.textContent = (done ? ' · ' + all.length + '건 중 ' + done + '건 답함' : '')
      + (held ? ' · 고른 ' + held + '건은 아직 안 보냈다' : waiting1() ? ' · 아직 안 보냄' : '');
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
    var said = [].filter.call(nc.querySelectorAll('.dc-cards>article.dc-d'), isOpen).map(didOf);
    var ans = card && card.isConnected ? card.querySelector('.dc-ans') : null;
    var unshut = $$('details[data-sfold][open]').map(function(x){ return x.getAttribute('data-wf-fold'); });
    if (ans) {
      /* soft(뒤에서 맞추기): 사람이 읽거나 고르던 장은 그대로 두고 둘레만 간다 — 굴린 자리·펼친 글·초점을 잃지 않게 */
      var keep = soft && open && isOpen(cur()) ? cur() : null, box = $('.dc-cards'), nb = nc.querySelector('.dc-cards');
      var twin = keep && nb ? [].filter.call(nb.children, function(x){ return x.getAttribute('data-did') === curDid && isOpen(x); })[0] : null;
      var o = card.querySelector('.dc-head'), n = nc.querySelector('.dc-head'), act = document.activeElement, foc = '';
      if (o && o.contains(act)) ['data-dc-pg', 'data-dc-all'].forEach(function(k){
        if (act.hasAttribute(k)) foc = '[' + k + (act.getAttribute(k) ? '="' + act.getAttribute(k) + '"' : '') + ']';
      });
      if (o && n) o.parentNode.replaceChild(n, o);
      /* 비밀값 장뿐이던 카드의 답 칸에는 글 칸이 없다 — 글로 답할 결정이 새로 왔으면 답 칸도 새것으로(잃을 글과 파일이 없다) */
      var na = nc.querySelector('.dc-ans');
      if (na && !ans.querySelector('[data-dc-text]') && na.querySelector('[data-dc-text]')) ans.parentNode.replaceChild(na, ans);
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
      var back = soft && foc ? $(foc) : null;      /* 머리 단추에 있던 초점 — 새 머리의 같은 단추로 */
      if (back) { back.hidden = back.disabled = false; back.focus({preventScroll: true}); }
    } else {
      slotEl.textContent = '';
      slotEl.appendChild(nc);
      card = nc;
    }
    $$('details[data-sfold]').forEach(function(x){ if (unshut.indexOf(x.getAttribute('data-wf-fold')) >= 0) x.open = true; });      /* 펴 둔 갈림길은 새 조각에서도 편 채다 */
    lastN = arts().length;
    lastNext = card.getAttribute('data-next') || '';
    lastWord = wordOf(flag('live'), flag('wait'), 0);
    /* 여기서 답한 결정이 열린 채로 왔다 — 답이 받아지기 전에 뜬 조각이면 답한 장으로 두고, 뒤에 뜬 조각이면 다시 열린 결정이다 */
    arts().forEach(function(a){
      var did = a.getAttribute('data-did'), d = D[did];
      if (!isOpen(a) || !d || !d.done) return;
      if (t0 > d.at) { D[did] = blank(); kept[did] = ''; } else a.setAttribute('data-state', 'answered');
    });
    /* 골라만 두고 안 보낸 사이 다른 곳에서 답한 결정 — 고른 것을 놓는다. 나중에 다시 열려도 옛 고름이 「골랐다」로 되살아나지 않게(쓰던 글이
       있으면 `sync` 가 줄로 알린 뒤 비운다). 답을 고치려고 옮겨 둔 초안(`again`)은 결정이 다시 열릴 때까지 답한 채로 온다 */
    var had = T.load(iid);
    arts().forEach(function(a){
      var d = D[didOf(a)];
      if (!isOpen(a) && d && d.sel && !d.grace && !d.done && !draftOf(d) && !(had[didOf(a)] || {}).again) D[didOf(a)] = blank();
    });
    store();
    sweep(said, t0);
    follow(T.load(iid));
    restore();
    /* 새 장들은 서버가 고른 첫 열린 결정만 보인다 — 보던 장이 아직 있으면 그 장을 보인 채로 둔다 */
    if (curDid && artOf(curDid)) arts().forEach(function(a){ a.hidden = a.getAttribute('data-did') !== curDid; });
    claim();
    panes();                                         /* 새로 끼운 장 칸은 보이는 채다 — 「보낼 답」을 보는 중이면 다시 가린다 */
    return true;
  }
  /* 물은 차례로 다음 남은 결정(끝이면 앞에서 첫 것) — 밀어 둔 결정은 다른 것이 없을 때만 */
  function firstOpen(after){
    var all = arts(), at = after ? all.map(didOf).indexOf(String(after)) + 1 : 0, l = all.slice(at).concat(all.slice(0, at)).filter(todo);
    var a = l.filter(function(x){ return !parked(x); })[0] || l[0];
    return a ? didOf(a) : '';
  }
  function pickDid(want){
    var a = want ? artOf(want) : null;
    if (a) return want;
    return curDid && todo(artOf(curDid)) ? curDid : firstOpen('');
  }
  /* 집중 보기(이슈 #20741, web/talkfocus.js) — 켜진 동안 새 결정이 와도 펴지 않는다. 기준(`decBase`)도 올리지 않아 나갈 때 새 결정으로 다시 본다 */
  function focused(){ var F = window.wdTalkFocus; return !!(F && F.on()); }
  var restBase = 0, lateT = 0;
  /* 보는 동안은 폰 울림이 막혀 이 줄이 유일한 알림이다 — 카드 받기가 졌으면 받을 때까지 다시 받는다. 결정을 낸 세션은 멈춰 새 조각이 안 올 수
     있어 조각만 기다리지 않는다 */
  function missing(){ var fr = root.querySelector('.sc-frag'); return missOf(flowDids(), card ? arts().map(didOf) : [], fr && fr.getAttribute('data-decs'), decBase); }
  function retry(){
    clearTimeout(lateT);
    if (focused() && missing().length) lateT = setTimeout(function(){ if (focused() && missing().length) sync(); }, 5000);
  }
  function newest(){ var ids = flowDids().map(Number).filter(function(n){ return n > decBase && todo(artOf(String(n))); }); return ids.length ? String(Math.min.apply(null, ids)) : ''; }
  root.dcApi = {
    /* 남은 결정 {n, did(줄에 이름을 댈 것 — 그사이 온 것이 먼저), title} */
    left: function(){
      var n = card ? arts().filter(todo).length : 0, did = n ? newest() || pickDid('') : '';
      return {n: n, did: did, title: did ? nameOf(did).title : ''};
    },
    fold: function(){ if (open) fold(false); },
    /* 접은 화면에서 빈 글로 대화 보내기를 눌렀다(이슈 #20825) — 카드의 보내기와 같은 자리에 같은 꼴이라 답을 보내려던 손이다. 카드를 편다. 답은
       보내지 않고, 두 번 누름의 둘째가 답을 보내지도 않는다(`lastGo`). 폈으면 참 */
    ask: function(){
      if (open || !card || focused() || !todos().length) return false;
      openCard('', true, 0, function(){ lastGo = Date.now(); });
      return true;
    },
    /* 집중 보기를 나갔다 — 아래 줄을 눌렀으면 그 결정을 펴고, 글을 쓰러 갔으면 띠로 두고, 그 밖은 오늘의 규칙대로다 */
    rest: function(how){
      var did = how === 'line' ? newest() : '';
      var miss = missing();
      clearTimeout(lateT);
      if (how === 'line' || how === 'write') {
        decBase = Math.max(decBase, miss.length ? Math.min(restBase, Math.min.apply(null, miss) - 1) : restBase);      /* 카드에 못 든 것은 본 것으로 치지 않는다 */
        if (how === 'line') openCard(did, true); else if (miss.length) sync();
      }
      else fresh();
      restBase = 0;
    }
  };
  function unfold(focus){
    if (!card) return;
    if (focused()) window.wdTalkFocus.leave('card');
    open = true;
    card.hidden = false;
    root.classList.add('dc-on');
    band();
    var ta = $('[data-dc-text]');
    if (ta) grow(ta);
    seen();
    paint();
    if (focus) { var f = foldBtn(); if (f && f.focus) f.focus(); }
  }
  function fold(focus){
    saveText();
    clearTimeout(tm);
    open = rev = ret = qnote = false;
    if (card) card.hidden = true;
    root.classList.remove('dc-on', 'dc-many', 'dc-rvon');
    if (card) panes();
    drawer(false);
    band();
    clearHash();
    if (focus) { var b = root.querySelector('a.tk-dec'); if (b && !b.hidden && b.focus) b.focus(); }
  }
  /* 다 답했다(판단 17) — 카드를 접고 「결정 n건 답함 — 세션 낱말 · 다음 결정 #번호 · 결정 목록 · 닫기」 한 줄. 다음 결정은 마지막으로 받은
     조각의 `data-next`(결정 화면 열림 목록 차례, 판단 34) — 없으면 그 링크를 안 단다. 산 세션에 전했으면 사람이 더 할 일이 없으니 잠깐 뒤
     저절로 걷힌다(이슈 #20435). 산 세션이 없으면 사람이 닫거나 세션이 뜰 때까지 남는다. 걷힌 뒤 두 링크는 ⋮ 메뉴에 있다 */
  function allDone(n){
    var ids = card ? arts().map(didOf).join() : '';
    fold(false);
    card = null; lastN = 0;
    var word = lastWord, live = word === wordOf(true);
    var w = live ? '산 세션에 전했다' : word === wordOf(false, true, 0) ? '새 세션이 이어 뜬다' : word;      /* 다 답한 뒤에 「답하면」이라 하지 않는다 */
    var nx = /^\d+$/.test(lastNext) && lastNext !== String(iid) ? lastNext : '';
    menuNext(nx);
    clearTimeout(lineT);
    endLine = null;
    slotEl.textContent = '';
    if (!ids || told() !== ids) {
      told(ids);
      slotEl.innerHTML = '<p class="dc-doneline" role="status">' + icon('check_circle') + '<span class="t">결정 ' + n + '건 답함'
        + (w ? ' — ' + esc(w) : '') + '</span>'
        + (nx ? '<a class="dc-next" href="' + esc(WDB + '/issues/' + nx + '/talk#dec') + '">다음 결정 #' + nx + icon('chevron_right') + '</a>' : '')
        + '<a href="' + esc(WDB + '/decisions') + '">결정 목록</a>'
        + '<button type="button" class="x" data-dc-lineoff aria-label="닫기" title="닫기">' + icon('close') + '</button></p>';
      endLine = slotEl.firstChild;
      bindLine(endLine);
      if (live) lineOff();
    }
    band();
    closeOver('결정 ' + n + '건 답함');
  }
  /* ⋮ 메뉴 「다음 결정 #번호」(`talkview._menu_html`) — 서버는 숨겨 그리고, 다 답했을 때 여기서 주소를 채워 켠다 */
  function menuNext(nx){
    var a = root.querySelector('#tk-menu [data-dec-next]');
    if (!a) return;
    a.hidden = !nx;
    if (nx) { a.setAttribute('href', WDB + '/issues/' + nx + '/talk#dec'); a.querySelector('.l').textContent = '다음 결정 #' + nx; }
  }
  /* 다 답함 줄 걷기(이슈 #20435) — 보이는 화면에서 DONE_MS 뒤. 줄을 만지면(움직임·누름) 처음부터 다시 세고, 초점이 줄 안에 있으면 걷지
     않는다. 마우스가 그냥 얹혀 있는 것은 치지 않는다 — 「지금 보내기」를 누른 그 자리에 이 줄이 서서, 쳐 주면 영영 안 걷힌다 */
  function lineOff(){
    clearTimeout(lineT);
    if (!endLine) return;
    endLine._auto = true;
    if (document.visibilityState === 'hidden') return;
    lineT = setTimeout(function(){ if (endLine && endLine.contains(document.activeElement)) lineOff(); else dropLine(); }, DONE_MS);
  }
  /* 높이를 줄여 걷는다 — 흐름이 맨 아래에 붙어 있으면 그만큼 부드럽게 따라 내려오고(web/sessionchat.js `watchSize`), 위를 읽는 중이면
     글은 제자리다. 초점과 쓰던 글은 건드리지 않는다 */
  function dropLine(){
    var el = endLine, fast = false;
    clearTimeout(lineT);
    endLine = null;
    if (!el) return;
    try { fast = window.matchMedia('(prefers-reduced-motion:reduce)').matches; } catch (x) {}
    if (fast || !el.offsetHeight) { el.remove(); return; }
    el.style.height = el.offsetHeight + 'px';
    void el.offsetHeight;
    el.classList.add('off');
    setTimeout(function(){ el.remove(); }, OFF_MS);
  }
  function bindLine(el){
    var x = el.querySelector('[data-dc-lineoff]');
    var touch = function(e){ if (el === endLine && el._auto && (e.type !== 'pointermove' || e.movementX || e.movementY)) lineOff(); };
    ['pointermove', 'pointerdown', 'focusout'].forEach(function(t){ el.addEventListener(t, touch); });
    /* 쓰던 글 칸의 초점(폰 자판)을 뺏지 않는다. 키보드로 닫았으면 초점이 사라지지 않게 글 칸으로 보낸다 */
    x.addEventListener('mousedown', function(e){ e.preventDefault(); });
    x.addEventListener('click', function(){
      if (el !== endLine) return;
      var had = el.contains(document.activeElement), ta = root.querySelector('.sc-form textarea');
      dropLine();
      if (had && ta && ta.focus) ta.focus({preventScroll: true});
    });
  }
  document.addEventListener('visibilitychange', function(){ if (endLine && endLine._auto) lineOff(); });
  /* 알림 판(`web/noteover.js`) 안이면 판을 걷게 한다(이슈 #20325) — 여기서 보낸 답이 받아졌고, 못 보냄·이미 답함 줄이 없을 때만.
     다른 곳에서 답해 비었거나 실패가 남았으면 판을 두어 이 화면이 까닭을 말하게 한다 */
  function closeOver(text){
    if (!mine || window.parent === window || G.some(function(g){ return g.kind === 'fail' || g.kind === 'gone'; })) return;
    var nv = null;
    try { nv = window.parent.esqNoteOver; } catch (x) { nv = null; }      /* 다른 출처 부모는 읽기가 던진다 */
    if (nv && nv.answered) nv.answered(window, text);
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
        else { ok = false; if (lastN) allDone(lastN); else { if (!endLine) slotEl.textContent = ''; card = null; fold(false); } sweep([], t0); }
      } else if (G.some(function(g){ return g.kind === 'left'; })) stale = true;
      then(ok);
      root.dispatchEvent(new CustomEvent('dc:left'));
      if (again) { again = false; sync(); }
    };
    fetch(src(), {credentials: 'same-origin'}).then(function(r){
      if (!r.ok || X.lost(r)) throw new Error(String(r.status));
      return r.text();
    }).then(end, function(){ end(null); });
  }
  /* 뒤에서 맞추기 — 답이 받아졌거나 다른 곳에서 답한 것을 알았을 때. 사람이 보던 장은 옮기지 않는다. 쓰던 결정이 그사이 다른 곳에서
     답해졌으면 줄로 알린다 */
  function sync(){
    if (fetching) { again = true; return; }
    saveText();
    var was = !open ? [] : todos().filter(function(a){ return draftOf(st(didOf(a))); }).map(function(a){ return {did: didOf(a), name: nameOf(didOf(a))}; });
    refetch(function(ok){
      var gate0 = gate;
      was.forEach(function(w){
        if (ok !== null && !isOpen(artOf(w.did)) && !st(w.did).done) { finish(w.did, true); addRow({kind: 'gone', dids: [w.did], names: [w.name]}); }
      });
      retry();
      if (!card) { band(); return; }
      /* 다시 받지 못했다 — 서버는 받았으니(장마다 답함 표식) 남은 것이 없으면 한 줄로 */
      if (ok === null && !arts().some(isOpen)) { allDone(lastN); return; }
      if (!artOf(curDid)) { if (rev) curDid = firstOpen(''); else if (!place('')) fold(false); }
      redraw(gate0);
    }, true);
  }
  /* 알림 단추로 온 보기(이슈 #2406 W5, `#dec-<id>-o<n>`) — 그 보기를 미리 고른다. 답은 보내지 않는다(사람이 한 번 더 누른다).
     사람이 이 문서에서 이 결정의 보기를 만졌거나 그 번호의 보기가 없으면(묶음 결정·범위 밖) 손대지 않는다. 저장에서 되살린 보기는 전에 고른
     것이라 방금 알림에서 고른 것이 이긴다. 고르는 규칙은 보기를 손으로 눌렀을 때(`change`)와 같다 — 현 상태 유지 상자와 다른 보기는 함께
     켜지지 않고, 「보기 대신 이 글로」 갈래는 풀린다 */
  function preselect(did, o){
    var a = artOf(did);
    if (!o || !todo(a) || (st(did).hand && st(did).touched)) return;
    var rs = $$('input[type=radio]', a);
    var t = rs.filter(function(r){ return (r.name === 'd' + did + '_opt' || r.name === 'd' + did + '_sq') && r.value === String(o); })[0];
    if (!t) return;
    var sq = /_sq$/.test(t.name);
    rs.forEach(function(r){ if (r !== t && r.checked && (sq || /_sq$/.test(r.name))) r.checked = false; });
    t.checked = true;
    var d = st(did);
    d.touched = true; d.fill = {};
    if (d.mode === 'free') d.mode = '';
    if (!String(d.text || '').trim()) d.from = 0;      /* 되살린 것이 하나도 안 남았다 */
    keepSel(a); store();
  }
  /* 알림의 보기는 한 번만 쓴다 — 주소에 남으면 새로 읽을 때마다 그 뒤 사람이 고른 것을 되돌린다 */
  function usedO(){
    var h = hashOf(location.hash);
    if (h && h.o) try { history.replaceState(history.state, '', location.pathname + location.search + '#dec-' + h.did); } catch (x) {}
  }
  /* 연다 — want: 결정 id(`#dec-<id>`·흐름 줄) 또는 ''(첫 열린 결정), explicit: 사람이 눌렀다(질문 카드가 있으면 알림 줄),
     o: 미리 고를 보기 번호(알림 단추 — 없으면 0), toRev: 「보낼 답」으로(거치는 카드일 때) */
  function openCard(want, explicit, o, then, toRev){
    refetch(function(ok){
      if (then) then(ok);
      if (ok === false) return;
      if (ok === null && !card) return;           /* 못 받았고 그려 둔 카드도 없다 */
      if (!pickDid(want)) {                                  /* 남은 결정이 없다 — 나가는 중인 답이 있으면 그 줄이 말한다 */
        if (arts().some(isOpen)) fold(false); else allDone(lastN);
        return;
      }
      ret = false;
      if (o && want && artOf(want)) { preselect(want, o); usedO(); }
      if (toRev && rv()) review(); else place(want);
      /* 질문 카드가 서 있으면 질문 카드가 먼저(판단 10) — 주소로 온 것은 띠로 두고, 사람이 누른 것은 펴되 알림 줄을 단다 */
      if (cqUp && !explicit && !anyDraft()) { band(); return; }
      if (cqUp) qnote = true;
      unfold(explicit);
    });
  }
  /* 되돌리기·[그만]·「다시 열기」 — 그 결정 장이 고른 보기와 쓴 글 그대로 선다. 「보낼 답」에서 보낸 것(toRev)은 보낼 답으로 돌아간다(이슈
     #20056 판단 24·27) — 그새 거칠 일이 없어졌으면 그 장이다. 그려 둔 카드가 있으면 받지 않고 바로 편다 */
  function back(did, name, toRev){
    lastGo = 0;
    if (card && isOpen(artOf(did))) {
      if (open) saveText();
      if (cqUp) qnote = true;
      ret = false;
      if (toRev && rv()) review(); else show(did);
      unfold(true);
      return;
    }
    openCard(did, true, 0, function(ok){
      if (ok === null && !card) { addRow({kind: 'fail', dids: [String(did)], names: [name], why: '결정 카드를 받지 못했다'}); return; }
      if (!isOpen(artOf(did))) { finish(did, true); addRow({kind: 'gone', dids: [String(did)], names: [name]}); }
    }, toRev);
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
  /* 「보낼 답」에서 보낸 뒤(판단 23) — 밀어 두지 않은 것이 남았으면 안 고른 첫 장으로, 없으면 카드를 닫는다 */
  function after(){
    var had = card.contains(document.activeElement), m = mains(), a;
    if (m.length) {
      show(didOf(m.filter(function(x){ return !chosen(x); })[0] || m[0])); band();
      a = cur();
      if (had && a) { a.tabIndex = -1; a.focus({preventScroll: true}); }
      return;
    }
    /* 여기서 답할 것은 다 나갔고 비밀값 장이 남았다 — 하나짜리를 답했을 때(`step`)처럼 그 장을 보인다 */
    a = todos().filter(function(x){ return secret(x) && !parked(x); })[0];
    if (a) { show(didOf(a)); band(); if (had) { a.tabIndex = -1; a.focus({preventScroll: true}); } return; }
    fold(false);
    redraw();
    if (had) outs.focus({preventScroll: true});
  }

  /* ── 고르기(이슈 #20056 판단 9·10·12·14·16·17) ── */
  /* 「다음」 — 안 골라도 간다. 물은 차례의 다음 남은 결정(밀어 둔 것은 건너뛴다), 없으면 「보낼 답」. 보낼 답에서 온 장이면 보낼 답으로.
     보내지 않는다 */
  function next(){
    var all = arts(), i = all.indexOf(cur()), to = null;
    saveText();
    if (!ret) to = all.slice(i + 1).filter(function(a){ return todo(a) && !parked(a) && !secret(a); })[0];
    if (to) show(didOf(to)); else review();
  }
  function tapNext(){ if (Date.now() - lastGo < againMs()) return; lastGo = Date.now(); next(); }
  /* 사람이 이 장의 보기를 골랐다 — names: 고른 라디오 이름들. 그 물음의 채운 표식이 떨어진다(「채운 n건 비우기」가 비우지 않는다) */
  function chose(a, names){
    var d = st(didOf(a)), n = ('d' + didOf(a) + '_').length, sq = names.some(function(x){ return /_sq$/.test(x); });
    d.touched = d.hand = true;
    if (sq) d.fill = {};
    else { delete d.fill.sq; names.forEach(function(x){ delete d.fill[x.slice(n)]; }); }
    keepSel(a); store(); paint();
    /* 「고칠 곳을 적는다」 를 골랐다 — 글 칸으로 간다(화살표 키로 보기를 훑는 중이면 초점을 뺏지 않는다) */
    if (look(a).s.need) {
      var fix = $('[data-dc-text]');
      clearTimeout(tm);
      if (!arrow && fix && curDid === didOf(a)) fix.focus();
      return;
    }
    /* 저절로 다음으로(판단 9) — 여럿이고, 한 물음이거나 현 상태 유지를 골랐고, 글·파일을 쓰는 중이 아니고, 화살표 키로 옮긴 것이 아닐 때.
       고른 줄을 잠깐 보인 뒤 간다. 그새 글을 쓰기 시작했거나 카드가 바뀌었으면 가지 않는다 */
    var dw = $('.dc-drawer'), did = didOf(a);
    var stay = function(){ return !open || rev || curDid !== did || !multi() || draftOf(d) || !!(dw && !dw.hidden) || busy(d); };
    if (!AUTO || arrow || (a.getAttribute('data-kind') === 'bundle' && !sq) || stay()) return;
    lastGo = Date.now();
    clearTimeout(tm);
    tm = setTimeout(function(){ if (!stay()) next(); }, DWELL);
  }
  function picked(t){
    var a = t.closest('article.dc-d');
    if (!a) return;
    /* 현 상태 유지는 따로 고르는 상자라 — 켜면 다른 물음을 비우고, 다른 보기를 켜면 현 상태 유지를 끈다 */
    var sq = /_sq$/.test(t.name);
    $$('input[type=radio]', a).forEach(function(r){ if (r !== t && r.checked && (sq || /_sq$/.test(r.name))) r.checked = false; });
    chose(a, [t.name]);
  }
  /* 제안대로 고르기 — 빈 물음만 채우고 「보낼 답」을 연다. 아직 나가지 않는다 */
  function fillAll(){
    var B = bulkNow();
    if (!B.length || Date.now() - lastGo < againMs()) return;
    lastGo = Date.now();
    saveText();
    B.forEach(function(x){
      var a = artOf(x.did), d = st(x.did), rs = $$('input[type=radio]', a);
      Object.keys(x.f).forEach(function(f){
        rs.forEach(function(r){ if (r.name === 'd' + x.did + '_' + f) r.checked = r.value === x.f[f]; });
        d.fill[f] = 1;
      });
      d.hand = true;
      keepSel(a);
    });
    store();
    review();
  }
  /* 채운 것만 비운다 — 사람이 고른 보기·글·파일은 그대로. 여럿이면 빈 장은 아무도 안 고른 장(`sel` 없음)으로 돌아가고, 하나뿐이면 사람이
     비운 것이라 기본값을 다시 켜지 않는다 */
  function unfill(){
    var many = multi();
    lastGo = Date.now();
    mains().filter(filled).forEach(function(a){
      var d = st(didOf(a));
      unfillOne(a, d);
      d.hand = true;
      $$('input[type=radio]', a).forEach(function(r){ r.checked = X.onOf(r, d.sel, r.name); });
      if (many && d.sel && !Object.keys(d.sel).length) d.sel = null;
    });
    store(); paint();
  }
  /* 이 장에서 고른 것 비우기(판단 12) — 보기·글·파일 모두 */
  function wipe(){
    var a = cur(), d = a ? st(curDid) : null, ta = $('[data-dc-text]');
    if (!a || busy(d)) return;
    letGo(d);
    D[curDid] = blank();
    forget(curDid);
    if (ta) { ta.value = ''; grow(ta); }
    unfail(curDid);
    paint();
    a.tabIndex = -1; a.focus({preventScroll: true});
  }
  function hashDid(){ return hashOf(location.hash); }

  /* ── 파일 더하기(판단 22) ── 그림이든 아니든 받는다(이슈 #20600). 미리보기 주소는 그림만 */
  function add(list){
    var a = cur();
    if (!isOpen(a) || secret(a)) return;
    var d = st(curDid);
    if (busy(d)) return;
    [].forEach.call(list || [], function(f){
      d.imgs.push(picOf(f, true));
    });
    d.hand = true;
    d.failed = ''; d.stopped = false;
    keepImgs(curDid);
    drawer(false);
    paint();
    var tr = $('[data-dc-tiles]');
    if (tr) tr.scrollLeft = tr.scrollWidth;
  }
  function drop(d, i){
    var im = d.imgs.splice(i, 1)[0];
    d.hand = true;
    try { if (im && im.url) URL.revokeObjectURL(im.url); } catch (x) {}
  }

  /* ── 보내기(판단 17·21·43) ── */
  function answerUrl(did){ return WDB + '/decisions/' + did + '/answer'; }
  var landed = X.landed, causeOf = X.causeOf;
  function token(){ var t = card ? card.querySelector('input[name=token]') : null; return t ? t.value : ''; }
  function send(){
    var a = cur();
    if (!isOpen(a) || secret(a) || gated(a)) return;            /* 여럿이면 「보낼 답」에서만 나간다 */
    var k = look(a), d = k.d;
    if (d.done || busy(d) || k.L.off || Date.now() - lastGo < againMs()) return;      /* 받아진 결정은 다시 보내지 않는다(Ctrl+Enter 도 여기로 온다) */
    if (over(d)) { toLimit(); return; }            /* 상한을 넘은 결정은 보내지 않는다(판단 23) */
    if (!warned([k.m.did])) return;
    var ta = $('[data-dc-text]');
    if (ta) d.text = ta.value;
    var p = plan(k.m, k.s, {mode: k.mode, text: d.text, imgs: d.imgs.length});
    var job = {accept: p.accept, url: p.accept ? acceptUrl() : answerUrl(k.m.did),
               pairs: [['token', token()]].concat(p.accept ? [['d', p.d]] : p.pairs), part: p.accept ? null : partOf(k.m.did, p.pairs)};
    leaving(a, d);
    lastGo = Date.now();
    if (d.imgs.length) upload(k.m.did, d, job);
    else grace([k.m.did], job, {how: howOf(k)});
    step(k.m.did);
  }
  function howOf(k){ return k.L.t.replace(/ ?답하기.*$/, ''); }
  /* 답 하나가 나간다 — 보낸 것은 사람이 고른 것이라 미리 고른 기본값이어도 남긴다(되돌리거나 실패해도 그대로, 이슈 #20056 문항 4) */
  function leaving(a, d){
    if (!d.sel) { keepSel(a); store(); }
    d.failed = ''; d.stopped = d.ack = false;
    unfail(didOf(a));
    fr('pendPut', iid, didOf(a));
  }
  /* 「보낼 답」의 보내기(이슈 #20056 판단 23·25·26) — 글·보기 답은 몇 건이든 `answers` 요청 하나·줄 하나·10초 하나. 그림 답은 저마다 지금
     길(`/answer`)로 바로 올린다: beacon 이 몇 MB 를 싣지 못해 10초를 기다리면 떠날 때 잃는다. 제안대로 고른 것도 번호로 싣는다 — 사람이
     본 그 보기가 나간다 */
  function sendAll(){
    var go = rev ? outgo().map(function(a){ var k = look(a); k.a = a; return k; }) : [], put = [];
    if (!go.length || go.some(function(k){ return unread(k.m.did); }) || Date.now() - lastGo < againMs()) return;
    if (!warned(go.map(function(k){ return k.m.did; }))) return;
    lastGo = Date.now();
    go.forEach(function(k){
      var d = k.d, did = k.m.did, f = fields(k.m, k.s, {mode: k.mode, text: d.text, imgs: d.imgs.length});
      leaving(k.a, d);
      if (d.imgs.length) { upload(did, d, {url: answerUrl(did), pairs: [['token', token()]].concat(f)}, true); return; }
      k.part = partOf(did, f);
      put.push(k);
    });
    var n = put.length, sug = put.every(function(k){ return !k.draft && same(k.s); });
    if (n) grace(put.map(function(k){ return k.m.did; }), answersJob(put.map(function(k){ return k.part; })),
      {bulk: n > 1, how: n > 1 ? (sug ? '제안대로 ' : '고른 ') + n + '건' : howOf(put[0]), rev: true});
    buzz();
    after();
  }
  /* `answers` 요청의 결정 하나 몫(`d=<id>`·`d<id>_<칸>`)과 그것들을 묶은 일감 */
  function partOf(did, f){ return [['d', String(did)]].concat(f.map(function(kv){ return ['d' + did + '_' + kv[0], kv[1]]; })); }
  function answersJob(parts){ return {url: base() + '/decisions/answers', many: true, token: token(), parts: parts}; }
  /* 요청 본문 [{body, dids}] — 보통은 하나. split(떠날 때): 결정 단위로 나눠, 브라우저가 다 못 받아도 앞 몫은 나가게 한다 */
  function bodies(job, split){
    if (!job.parts) return [{body: new URLSearchParams(job.pairs), dids: null}];
    var t = String(new URLSearchParams([['token', job.token]])), out = [];
    job.parts.forEach(function(p){
      var one = '&' + new URLSearchParams(p), b = out[out.length - 1];
      if (!b || (split && b.body.length + one.length >= MAX_BODY)) out.push(b = {body: t, dids: []});
      b.body += one; b.dids.push(p[0][1]);
    });
    out.forEach(function(b){ b.body = new URLSearchParams(b.body); });
    return out;
  }
  function buzz(){ try { if (navigator.vibrate) navigator.vibrate(VIB); } catch (x) {} }
  function secs(){ return +(card && card.getAttribute('data-grace')) || 10; }
  function base(){ return WDB + '/issues/' + iid; }
  function acceptUrl(){ return base() + '/decisions/accept-proposals'; }
  /* 보내기 바로 앞 — 조각을 다시 받아 그 결정이 아직 열려 있나 본다. `handle_answer` 는 열린 결정인지 보지 않아, 오래 펴 둔
     카드가 다른 곳(정보 면·기본값 자동 답)에서 이미 답한 결정을 덮어쓸 수 있다. then(열림 true|아님 false|못 받음 null, 조각) */
  function check(did, then){ X.check(src(), did, then); }
  /* 줄 하나의 유예를 건다(낱장·「보낼 답」 같은 길) — 카드를 넘기거나 접어도 줄에서 돈다. 여럿이 함께 돌아도 줄마다 따로 되돌린다 */
  function grace(dids, job, o){
    /* from: 되돌리면 설 장, rev: 「보낼 답」에서 보냈다(되돌리면 거기로), bulk: 여러 결정이 한 줄, sent: 유예가 끝났다, out: 답이 기기를 떠났다(열림 확인 뒤 POST 또는 beacon) */
    var g = {kind: 'wait', dids: dids.map(String), names: dids.map(nameOf), how: o.how, bulk: !!o.bulk, rev: !!o.rev, from: dids[0],
             at: Date.now(), until: Date.now() + secs() * 1000, job: job, iv: 0, sent: false, out: false, saved: null, sigs: o.sigs || null};
    g.dids.forEach(function(did){ st(did).grace = g; });
    /* 유예를 끝내고 보낸다 — 시간 만료와 「지금 보내기」가 같은 길이라 겹쳐도 한 번만 나간다 */
    g.go = function(){
      if (g.sent || g.held || G.indexOf(g) < 0) return;
      if (g.asking) { g.due = true; return; }          /* 묻는 답이 오면 보낸다(`vet`) */
      clearInterval(g.iv);
      g.sent = true;
      rowPaint(g); redraw();
      if (g.job.many) bulkPost(g); else post(g);
    };
    if (o.until) g.until = o.until;                  /* 셸에서 도로 가져왔다 — 남은 초를 이어 센다 */
    run(g);
    addRow(g);
    if (!o.until) vet(g);                            /* 셸에서 도로 가져온 줄은 앞서 물었다 */
  }
  /* 들고 있기 시작과 함께 친 글을 서버의 문에 묻는다(이슈 #20765 설계 4.3, `web/secretgate.js`) — 화면을 떠나며 낸 답이 비밀값으로 막히면 알릴
     화면이 없다. 보기만 고른 답은 묻지 않는다. 「고쳐 쓴다」는 되돌리기와 같다. 답이 올 때까지는 시간이 다 돼도 보내지 않고(`g.due`), 떠나면
     지금처럼 beacon 으로 낸다(`g.beamed`) — 서버가 거절한 그 답은 「그대로」를 고르면 한 번 더 낸다 */
  function typed(data){
    var hit = false;
    new URLSearchParams(data).forEach(function(v, k){ if (/^(d\d+_)?(text|note)$/.test(k) && /\S/.test(v)) hit = true; });
    return hit;
  }
  function vet(g){
    var S = window.wdSecret, body, dids = g.dids.slice(), names = g.names.slice();
    if (!S || !S.check) return;
    body = bodies(g.job)[0].body;
    if (!typed(body)) return;
    g.asking = true;
    S.check(g.job.url, body, function(){ return !!g.beamed || G.indexOf(g) >= 0; }).then(function(a){
      g.asking = false;
      if (g.beamed) {
        if (a === 'allow') resend(g, dids);
        else if (a === 'edit') { delRow(g); undone = [dids[0], names[0], g.rev]; reopen(); }
        return;
      }
      if (G.indexOf(g) < 0) return;                  /* 묻는 동안 되돌렸다 */
      if (a === 'edit') undo(g);
      else if (g.due) g.go();
    });
  }
  /* 떠나며 낸 답을 서버가 비밀값이라 거절했다 — 넘겼으니 같은 답을 보통 요청으로 한 번 더 낸다. 서버는 열린 결정에만 답한다. 줄은 그새 조각을
     다시 받으며 걷혔을 수 있다 */
  function resend(g, dids){
    if (G.indexOf(g) < 0) addRow(g);
    g.kind = 'wait'; g.sent = g.out = true; g.saved = null;
    dids.forEach(function(did){ st(did).grace = g; fr('pendPut', iid, did); });
    rowPaint(g); redraw();
    bulkPost(g);
  }
  function run(g){
    clearInterval(g.iv);
    g.iv = setInterval(function(){
      if (Date.now() >= g.until) { g.go(); return; }
      var el = g.el.querySelector('.dc-left-s'), t = String(left(g));
      if (el && el.textContent !== t) el.textContent = t;
    }, 250);
  }
  /* ── 셸이 이어 세기(이슈 #20683, web/hold.js) ──
     떠날 때 유예 중인 줄들을 셸에 한 줄로 합쳐 건네고(`give` — 가장 늦은 초까지 함께 세고, 줄은 `held` 가 되어 여기서는 세지도 보내지도
     않는다), 돌아오면 도로 가져온다(`reclaim`).
     다른 화면에서 보내 셸이 든 답이면 이 카드가 넘겨받거나(`claim`), 못 받으면(이미 나가는 중) 줄만 세워 두고(`away` — 일감이 없다) 끝을 듣는다 */
  function give(l){
    var H = X.hold(), ok = false, dids = [], addrs = [], posts = [], sigs = [];
    /* 못 읽은 파일이 있으면 받아진 뒤 이 카드가 할 일이 남는다 — 지금처럼 바로 낸다 */
    /* 비밀값인지 묻는 중인 줄은 안 건넨다 — 답을 들을 이가 이 문서다. 지금처럼 beacon 으로 낸다(이슈 #20765) */
    l = l.filter(function(g){ return !g.sent && !g.asking && !g.dids.some(function(did){ return st(did).nofile; }); });
    if (!H || !l.length) return;
    l.forEach(function(g){
      var job = g.job.part ? answersJob([g.job.part]) : g.job;
      sigs = sigs.concat(g.dids.map(sigOf));
      dids = dids.concat(g.dids); addrs = addrs.concat(g.names.map(function(x){ return x.addr; }));
      bodies(job, true).forEach(function(b){ posts.push({action: job.url, data: String(b.body), dids: b.dids || g.dids}); });
    });
    try {
      ok = H.put({iid: iid, dids: dids, addrs: addrs, how: l.length > 1 ? '' : l[0].how, posts: posts, sigs: sigs,
                  until: Math.max.apply(null, l.map(function(g){ return g.until; }))});
    } catch (x) { ok = false; }
    if (!ok) return;
    l.forEach(function(g){ clearInterval(g.iv); g.held = true; rowPaint(g); });
    /* 링크를 눌렀는데 화면이 그대로다(내려받기 등) — 보임 신호가 안 온다 */
    setTimeout(reclaim, 3000);
  }
  function reclaim(){
    if (X.unseen()) return;
    var H = X.hold(), lost = false, l = G.filter(function(g){ return g.held && !g.away; }), r = null;
    if (H && l.length) {
      l.forEach(function(g){ g.held = false; });   /* `take` 가 알리는 「가져갔다」는 이 줄들의 것이 아니다 */
      r = H.take([].concat.apply([], l.map(function(g){ return g.dids; })));
    }
    l.forEach(function(g){
      if (r && g.dids.every(function(did){ return r.dids.indexOf(did) >= 0; })) { g.until = r.until; run(g); rowPaint(g); return; }
      g.held = true;
      if (H && g.dids.some(H.has)) { g.sent = g.dids.some(H.sending); rowPaint(g); }
      else { release(g); lost = true; }            /* 끝난 소식을 못 들었다 — 서버에 묻는다 */
    });
    /* 세워만 둔 줄은 `claim` 이 지금 상태로 다시 짓는다 */
    G.filter(function(g){ return g.away; }).forEach(function(g){ if (!H || !g.dids.some(H.has)) lost = true; release(g); });
    claim();
    if (lost) sync(); else redraw();
  }
  var taking = false;      /* `take` 가 알리는 「가져갔다」는 이 카드가 가져간 것이다 — 줄을 세우기 전에 다시 맞추지 않는다 */
  function claim(){
    var H = X.hold(), ds, r, parts = [], got = [], many, sigs = {};
    if (!H || !card || X.unseen()) return;
    ds = arts().filter(todo).map(didOf).filter(H.has);
    if (!ds.length) return;
    /* 보낼 때의 초안 — 이 카드가 실린 것은 그 뒤라, 여기서 읽은 초안(`kept`)은 그새 다른 창이 고친 것일 수 있다 */
    H.answers(iid).forEach(function(a){ sigs[a.did] = a.sig; });
    taking = true;
    try { r = H.take(ds); } finally { taking = false; }
    if (r) {
      many = r.dids.length > 1;
      r.dids.forEach(function(did){ fr('pendPut', iid, did); });
      var row = function(dids, job){ grace(dids, job, {bulk: dids.length > 1, how: dids.length > 1 ? dids.length + '건' : many ? '' : r.how, until: r.until, sigs: sigs}); };
      r.posts.forEach(function(q){
        var pairs = [];
        new URLSearchParams(q.data).forEach(function(v, k){ pairs.push([k, v]); });
        if (!/\/answers$/.test(q.action)) { row(q.dids, {many: true, url: q.action, pairs: pairs}); return; }
        pairs.forEach(function(kv){
          if (kv[0] === 'd') { parts.push([kv]); got.push(kv[1]); } else if (parts.length && /^d\d+_/.test(kv[0])) parts[parts.length - 1].push(kv);
        });
      });
      if (parts.length) row(got, answersJob(parts));
      ds = ds.filter(function(did){ return r.dids.indexOf(did) < 0; });
    }
    if (!ds.length) return;
    var g = {kind: 'wait', away: true, held: true, sent: ds.some(H.sending), out: true, dids: ds, names: ds.map(nameOf), bulk: ds.length > 1,
             how: ds.length > 1 ? ds.length + '건' : '', from: ds[0], at: Date.now(), iv: 0, saved: null, job: null, sigs: sigs};
    ds.forEach(function(did){ st(did).grace = g; });
    addRow(g);
  }
  /* 셸 줄에서 되돌린 결정은 돌아왔을 때 그 장이 선다 — 카드 줄에서 되돌린 것과 같다. 가려진 동안 세우면 보던 화면의 초점을 뺏는다 */
  var undone = null;
  function reopen(){ if (undone && !X.unseen()) { var u = undone; undone = null; back(u[0], u[1], u[2]); } }
  /* 셸이 알린 끝 — 건넨 줄이면 그 줄의 끝으로, 세워만 둔 결정이면 푼다 */
  document.addEventListener('wd:hold', function(e){
    var m = e.detail || {}, mine = m.dids || [], l, first, off = false;
    if (m.iid !== String(iid) || taking) return;
    l = G.filter(function(g){ return g.held && g.dids.some(function(d){ return mine.indexOf(d) >= 0; }); });
    if (m.state === 'held' || m.state === 'sending') {
      if (m.state === 'sending') l.forEach(function(g){ g.sent = true; rowPaint(g); });
      claim(); redraw();
      return;
    }
    l.forEach(function(g){
      if (g.away) off = true;
      if (m.state === 'undone' || m.state === 'taken') { release(g); if (!g.away) first = first || g; }
      else part(g, mine, m);
    });
    if (first && m.state === 'undone') {
      var i = Math.max(0, first.dids.indexOf(String(first.from)));
      undone = [first.dids[i], first.names[i], first.rev];
      reopen();
    }
    if (off || m.state === 'gone' || m.state === 'left' || m.state === 'taken') { if (X.unseen()) stale = true; else sync(); }
    redraw();
  });
  /* 건넨 줄에서 끝이 난 결정만 떼어 그 끝을 적는다 — 셸은 받아진 것과 못 받은 것을 따로 알린다 */
  function part(g, ds, m){
    var hit = g.dids.filter(function(d){ return ds.indexOf(d) >= 0; }), no = g.dids.filter(function(d){ return ds.indexOf(d) < 0; }), why = {};
    var name = function(did){ return names[all.indexOf(did)]; }, names = g.names, all = g.dids, x = g;
    if (no.length) {
      x = {kind: 'wait', dids: hit, names: hit.map(name), how: g.how, bulk: g.bulk, rev: g.rev, from: hit[0], at: g.at, iv: 0, sent: true, out: true, saved: null, job: g.job, sigs: g.sigs};
      g.dids = no; g.names = no.map(name);
      hit.forEach(function(did){ st(did).grace = x; });
      addRow(x);
    }
    x.held = false; x.sent = x.out = true;
    if (m.state === 'left') { delRow(x); x.dids.forEach(function(did){ finish(did, false, name(did).addr, true); }); return; }
    if (m.state === 'failed') hit.forEach(function(did){ why[did] = m.why; });
    settle(x, m.state === 'sent' ? hit : [], m.state === 'gone' ? hit : [], why);
  }
  /* 「지금 보내기」(이슈 #20024) — 그 줄의 답만 */
  function now(g){
    if (g.sent || g.held || !g.go || Date.now() - g.at < againMs()) return;
    buzz();
    g.go();
  }
  /* 줄을 걷고 든 결정을 다시 남은 결정으로 */
  function release(g){
    g.dids.forEach(function(did){ var d = D[did]; if (d && d.grace === g) d.grace = null; fr('pendDone', did); });
    delRow(g);
    catchUp();
  }
  /* 나가는 동안 건너뛴 다른 창의 고침을 받는다 */
  function catchUp(){ if (follow(T.load(iid))) restore(); }
  function undo(g){
    if (g.kind !== 'wait' || g.sent || g.held) return;
    var i = g.dids.indexOf(String(g.from)), k = i < 0 ? 0 : i, to = i < 0 && card && isOpen(artOf(g.from)) ? g.from : g.dids[k];
    release(g);
    back(to, g.names[k], g.rev);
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
  /* JSON 끝점 둘(결정별 성패) — 「보낼 답」의 `answers` 와 하나짜리 카드가 제안 그대로일 때의 `accept-proposals`. 서버가 열린 결정에만 답하니
     여기서 열림을 먼저 재지 않는다. 「이미 답했다」면 다른 곳에서 답한 것이다 */
  function bulkPost(g, plain){
    g.out = true;
    var body = bodies(g.job)[0].body;
    fetch(g.job.url, {method: 'POST', credentials: 'same-origin', body: body, keepalive: !plain && small(body),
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
    var left = ok.filter(function(did){ return st(did).nofile; });
    ok.forEach(function(did){ finish(did, false, name(did).addr); });
    gone.forEach(function(did){ finish(did, true); });
    g.dids.forEach(function(did){
      if (!(did in why)) return;
      var d = st(did);
      d.grace = null; d.failed = why[did];
      if (open && !rev && curDid === did) return;    /* 그 장을 보고 있으면 그 장이 말한다 */
      (by[why[did]] = by[why[did]] || []).push(did);
    });
    if (Object.keys(why).length) catchUp();
    if (gone.length) addRow({kind: 'gone', dids: gone, names: gone.map(name)});
    if (left.length) addRow({kind: 'gone', dids: left, names: left.map(name), say: '답은 나갔고 붙인 파일은 빠졌다 — 파일은 이 기기에 남아, 결정을 다시 열면 카드에 붙는다'});
    Object.keys(by).forEach(function(w){ addRow({kind: 'fail', dids: by[w], names: by[w].map(name), why: w, rev: true}); });
    if (ok.length) {
      mine = true;
      g.names = ok.map(name); g.dids = ok;
      if (g.bulk) g.how = g.how.replace(/\d+건/, ok.length + '건');
      g.kind = 'wait'; g.sent = g.out = true; g.saved = new Date();
      rowPaint(g);
      setTimeout(function(){ delRow(g); sync(); }, SAVED_MS);
    } else {
      delRow(g);
      if (gone.length) sync();
    }
    redraw();
  }
  /* 떠날 때 — 유예 중인 답을 beacon 으로 바로(swipe.js `leave` 와 같다). 골라만 두고
     안 보낸 답은 여기 없다(이슈 #20056 판단 13). 열렸나 미리 잴 수 없으니 서버가 열린 결정에만 답하는 길로만 낸다 — 하나짜리의 글 답도
     `/answer` 대신 `answers` 로(늦게 닿아도 남의 답을 덮지 않는다). 브라우저가 받은 몫은 답을 못 들으니 보낸 것으로 친다.
     안 받은 몫은(상한 64KB 는 beacon 하나가 아니라 나가는 중인 것의 합이고 keepalive 도 같이 쓴다) 문서가 살아 있으면 보통 fetch 로 보내 결과를
     보고, 떠나는 중(dying)이면 못 보낸 것이다. 그때까지 고른 것과 글을 지우지 않아, 돌아오거나 새로 고치면 다시 보낼 수 있다(두 번 닿아도
     서버가 둘째를 거른다). 카드는 여기서 다시 받지 않는다 — 폰의 사진 고르기 창도 화면 숨김으로 오니, 돌아와 보일 때 다시 받는다(`stale`) */
  function beacon(url, body){ try { return !!(navigator.sendBeacon && navigator.sendBeacon(url, body)); } catch (x) { return false; } }
  var LOST = '화면을 떠나는 중이라 브라우저가 받지 않았다';
  function leave(dying){
    give(G.filter(function(g){ return g.kind === 'wait' && !g.out && !g.held; }));
    G.slice().forEach(function(g){
      /* 「지금 보내기」 직후 떠나면 열림을 재는 중이라 답이 아직 안 나갔을 수 있다 — 나간 표는 `out` 이다 */
      if (g.kind !== 'wait' || g.out || g.held) return;
      clearInterval(g.iv);
      var job = g.job.part ? answersJob([g.job.part]) : g.job, no = [];
      bodies(job, true).forEach(function(b){ if (!beacon(job.url, b.body)) no = no.concat(b.dids || g.dids); });
      var yes = g.dids.filter(function(did){ return no.indexOf(did) < 0; }), rest = g, all = g.dids, names = g.names;
      var name = function(did){ return names[all.indexOf(did)]; }, count = function(x){ if (x.bulk) x.how = x.how.replace(/\d+건/, x.dids.length + '건'); };
      g.sent = g.out = true; g.job = job;
      stale = true;
      if (yes.length) {
        if (g.asking) g.beamed = true;
        rest = no.length ? {kind: 'wait', dids: no, names: no.map(name), how: g.how, bulk: g.bulk, rev: g.rev, from: no[0], at: g.at, iv: 0, sent: true, out: true, saved: null, sigs: g.sigs,
                            job: answersJob(job.parts.filter(function(p){ return no.indexOf(p[0][1]) >= 0; }))} : null;
        g.dids = yes; g.names = yes.map(name); g.kind = 'left'; g.at = Date.now();
        count(g);
        yes.forEach(function(did){ finish(did, false, name(did).addr, true); });
        rowPaint(g);
      }
      if (!rest) return;
      count(rest);
      if (rest !== g) { no.forEach(function(did){ st(did).grace = rest; }); addRow(rest); } else rowPaint(rest);
      store();
      if (dying) failAll(rest, LOST); else bulkPost(rest, !!navigator.sendBeacon);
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
    if (document.visibilityState === 'hidden') { leave(); return; }
    reclaim();
    reopen();
    if (stale) { stale = false; sync(); }
  });
  window.addEventListener('pagehide', function(){ leave(true); });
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
  function upload(did, d, job, fromRev){
    var total = d.imgs.reduce(function(t, im){ return t + (im.file.size || 0); }, 0);
    var g = d.grace = {kind: 'up', dids: [String(did)], names: [nameOf(did)], how: '', got: X.gotText(files(d)), loaded: 0, total: total, h: null, saved: null, rev: !!fromRev};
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
    back(did, g.names[0], g.rev);
  }

  /* ── 이어 발사 스위치(판단 18) ── 결정 화면·정보 면과 같은 폼(`decisions._wait_toggle`)을 fetch 로 — 302 는 따라가지 않는다
     (`redirect: 'manual'`, 받아짐은 opaqueredirect). 받아지면 장마다 있는 스위치와 세션 낱말(접기 줄이나 장 맨 아래 줄)을 고친다 */
  function setWait(on){
    if (!card) return;
    card.setAttribute('data-wait', on ? '1' : '0');     /* 접기 줄·장 맨 아래 줄의 세션 낱말은 `head`·`paint` 가 다시 짓는다 */
    lastWord = wordOf(flag('live'), on, 0);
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
  /* 고르거나 보내자마자 쪽이 바뀌거나 카드가 닫히니 빠른 두 번 누름의 둘째가 다음 결정의 보기·보내기나 대화 작성 줄에 닿는다 — 그 짧은
     동안은 되돌리기만 받는다(잡기 단계, 이슈 #20050). 좌우 화살표와 보낼 답의 행은 이 시계를 켜지 않는다(이슈 #20056 판단 28) */
  document.addEventListener('click', function(e){
    var t = e.target;
    if (!lastGo || Date.now() - lastGo >= againMs() || !t || !t.closest || !root.contains(t) || t.closest('[data-dc-undo]')) return;
    e.preventDefault(); e.stopImmediatePropagation();
  }, true);
  /* 마우스로 보기 글을 긁은 것은 고른 것이 아니다 — 고르면 저절로 넘어가는 카드에서만 거른다 */
  var downX = 0, downY = 0;
  document.addEventListener('pointerdown', function(e){ downX = e.clientX; downY = e.clientY; arrow = false; }, true);
  document.addEventListener('click', function(e){
    var t = e.target;
    if (!e.detail || !open || !card || !t || !t.closest || t.tagName === 'INPUT' || !card.contains(t) || !t.closest('.dc-opt') || !multi()) return;
    if (Math.abs(e.clientX - downX) > SLOP || Math.abs(e.clientY - downY) > SLOP) e.preventDefault();
  }, true);
  document.addEventListener('keydown', function(e){
    if (!/^Arrow/.test(e.key || '') || !e.target || !e.target.matches || !e.target.matches('.dc-opt input[type=radio]')) return;
    arrow = true;
    setTimeout(function(){ arrow = false; }, 0);     /* 보기가 바뀌는 것은 이 키 처리에 바로 이어진다 */
  }, true);
  document.addEventListener('keyup', function(){ arrow = false; }, true);
  document.addEventListener('click', function(e){
    var t = e.target, b;
    if (!t || !t.closest) return;
    /* 여는 길 — 띠(`#dec`)·흐름 「결정 카드에서 답하기」(`#dec-<id>`) */
    if ((b = t.closest('a[data-dec]')) && root.contains(b)) {
      e.preventDefault();
      var ak = !card && root.querySelector('a.tk-ask');   /* 팀원 요청의 물음은 요청 카드에서 답한다(이슈 #20494 판 2 Task 6) */
      if (ak) { location.href = ak.href; return; }
      if (window.wdHere && window.wdHere.isOpen()) window.wdHere.close();      /* 카드가 설 자리를 덮고 있다 */
      openCard(b.getAttribute('data-dec') || '', true);
      return;
    }
    if ((b = t.closest('.dc-out')) && b._g) {
      var g = b._g;
      if (t.closest('[data-dc-undo]')) undo(g);
      else if (t.closest('[data-dc-now]')) now(g);
      else if (t.closest('[data-dc-abort]')) stop(g);
      else if (t.closest('[data-dc-reopen]')) { var to = g.dids[0], nm = g.names[0]; if (!card || !isOpen(artOf(to))) unfail(to); back(to, nm, g.rev); }
      else if (t.closest('[data-dc-close]')) delRow(g);
      return;
    }
    if (!card || !card.contains(t)) return;
    if ((b = t.closest('[data-dc-fold]'))) { fold(true); return; }
    if ((b = t.closest('[data-dc-all]'))) { if (b.getAttribute('data-act') === 'clear') unfill(); else fillAll(); return; }
    if ((b = t.closest('[data-dc-step]'))) { tapNext(); return; }
    if ((b = t.closest('[data-dc-sum]'))) { lastGo = Date.now(); review(); return; }
    if ((b = t.closest('[data-dc-to]'))) { show(b.getAttribute('data-dc-to')); ret = true; return; }
    if ((b = t.closest('[data-dc-sendall]'))) { sendAll(); return; }
    if ((b = t.closest('[data-dc-wipe]'))) { wipe(); return; }
    if ((b = t.closest('[data-dc-below]'))) { var rp = $('[data-dc-rev]'); rp.scrollTop += rp.clientHeight - 48; below(); return; }
    /* 이미 켜진 보기를 다시 누르면 change 가 오지 않는다 — 그것도 사람이 고른 것이다(채운 표식이 떨어지고 다음으로 간다) */
    if (t.matches('.dc-opt input[type=radio]')) {
      var sl = st(curDid).sel;
      if (gated(cur()) && sl && sl[t.name] === t.value) picked(t);
      return;
    }
    if ((b = t.closest('.wait-sw'))) { e.preventDefault(); waitToggle(b); return; }
    if ((b = t.closest('[data-dc-pg]'))) {
      var all = arts(), i = (rev ? all.length : all.indexOf(cur())) + (+b.getAttribute('data-dc-pg'));
      ret = false;
      if (i >= all.length && rv()) { review(); return; }          /* 마지막 오른쪽이 보낼 답이다 */
      if (i < 0 || i >= all.length) return;
      saveText();
      show(all[i].getAttribute('data-did'));
      return;
    }
    if ((b = t.closest('[data-mode]')) && !b.disabled) { st(curDid).mode = b.getAttribute('data-mode'); st(curDid).hand = true; store(); paint(); return; }
    if ((b = t.closest('[data-dc-plus]'))) { var dw = $('.dc-drawer'); drawer(!!(dw && dw.hidden)); return; }
    if ((b = t.closest('[data-dc-x]'))) {
      var d = st(curDid);
      if (busy(d)) return;
      drop(d, +b.getAttribute('data-dc-x')); keepImgs(curDid); paint();
      return;
    }
    if ((b = t.closest('[data-dc-clear]'))) {
      var dc = st(curDid);
      while (dc.imgs.length) drop(dc, 0);
      keepImgs(curDid); paint();
      return;
    }
    if ((b = t.closest('[data-dc-go]'))) { send(); return; }
  });
  document.addEventListener('change', function(e){
    var t = e.target;
    if (!card || !t || !card.contains(t)) return;
    if (t.matches('input[data-dc-pick]')) { add(t.files); t.value = ''; return; }
    if (t.matches('.dc-opt input[type=radio]')) picked(t);
  });
  document.addEventListener('input', function(e){
    var t = e.target;
    if (!card || !t || !t.matches || !t.matches('[data-dc-text]') || !card.contains(t)) return;
    var d = st(curDid);
    d.text = t.value; d.hand = true;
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
  /* Ctrl+Enter 보내기(여럿이면 장에서 「다음」, 보낼 답에서 보내기 — 글 칸 밖에서도, 이슈 #20056 판단 29) · Esc 접기(서랍이 열려 있으면 서랍 먼저). 잡기 단계 — 셸 키(keys.js·kbdbase.js)보다 먼저 */
  /* 여기서 묻기 판(web/herask.js)이 카드 자리를 덮은 동안 카드 밖에서 친 글자·Enter 로는 답하지 않는다 — 안 보이는 답이 나간다 */
  function covered(t){ return !!(window.wdHere && window.wdHere.isOpen()) && !(card && card.contains(t)); }
  document.addEventListener('keydown', function(e){
    if (!open || !card || e.isComposing || covered(e.target)) return;
    /* 비밀값 장에서는 대화 작성 줄이 함께 서 있다 — 거기서 누른 키는 대화 것이다. 카드에서는 Ctrl+Enter 가 보낼 것이 없다 */
    if (onSecret()) {
      if (!card.contains(e.target) && e.target !== document.body) return;
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); e.stopPropagation(); return; }
    }
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && e.target && e.target.matches) {
      var many = rev || gated(cur());
      if (e.target.matches('[data-dc-text]') || (many && (card.contains(e.target) || e.target === document.body) && !document.querySelector('dialog[open]'))) {
        e.preventDefault(); e.stopPropagation();
        if (!e.repeat) { if (rev) sendAll(); else if (many) tapNext(); else send(); }
        return;
      }
    }
    if (e.key !== 'Escape' || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
    if (document.querySelector('dialog[open]')) return;     /* 그림 덮개·시트가 먼저 */
    var dw = $('.dc-drawer');
    e.preventDefault(); e.stopPropagation();
    if (dw && !dw.hidden) { drawer(false); var p = $('[data-dc-plus]'); if (p && p.focus) p.focus(); return; }
    fold(true);
  }, true);
  /* 카드 숫자 키(판단 40, 2회차 판단 13) — 1~9 는 지금 장의 그 번호 보기를 고르고 보낸다(보내기 단추와 같은 길 — 그림이 없으면
     10초 되돌리기), d 는 제안대로. 여럿이면 고르고 다음 장으로 가기까지이고 보내지 않는다(이슈 #20056 판단 29) — 「보낼 답」에서는 아무
     일도 하지 않되 셸 키로도 흘리지 않는다. 단축키를 끈 화면(keys.js 가 안 실려 `window._keyActs` 가 없다)에서는 받지 않는다 — 정보 면 숫자
     키와 같은 켬·끔. 상한을 넘은 결정은 답하지 않고 막는 줄로 초점. 잡기 단계라 셸 키(keys.js 의 숫자 키 `answerRow`)는 같이 돌지 않는다 */
  document.addEventListener('keydown', function(e){
    if (!window._keyActs || e.isComposing || e.defaultPrevented || covered(e.target)) return;
    /* `g` 다음 글자는 화면 이동 몫이다(body.hk-g, 이슈 #20292 가3) — 여기서 먹으면 `g 9`·`g j` 같은 이동이 깨진다 */
    if (document.body && document.body.classList.contains('hk-g')) return;
    var K0 = window._kb0, t = e.target, a = cur(), d = a && isOpen(a) ? st(curDid) : null;
    var act = keyOf({ch: K0 && K0.ch ? K0.ch(e) : String(e.key || '').toLowerCase(), mod: e.ctrlKey || e.metaKey || e.altKey,
                     open: open && !!card && (!!d || rev),
                     typing: K0 && K0.isEdit ? K0.isEdit(t)
                       : !!(t && t.closest && t.closest('textarea,select,[contenteditable],input:not([type=radio]):not([type=checkbox])')),
                     dialog: !!document.querySelector('dialog[open]'), locked: rev || !!(d && busy(d)) || e.repeat || Date.now() - lastGo < againMs()});
    if (!act) return;
    e.preventDefault(); e.stopPropagation();
    if (act === 'lock') return;
    if (over(d)) { toLimit(); return; }
    var m = metaOf(a), rs = $$('input[type=radio]', a), many = gated(a), names = [], n = ('d' + m.did + '_').length;
    if (act === 'prop') {
      if (!m.sug) return;
      /* 권장만 있는 묶음 하나 — 「제안대로 고르기」와 같다: 빈 물음만 채우고 「보낼 답」을 연다. 기계가 채운 답이 키 하나로 나가지 않는다 */
      var hold = m.kind === 'bundle' && !a.hasAttribute('data-dflt');
      if (hold && !multi() && !m.parked) { fillAll(); return; }
      var want = sugOf(m);
      rs.forEach(function(r){ r.checked = want[r.name.slice(n)] === r.value; if (r.checked) names.push(r.name); });
    } else {
      /* 「현 상태 유지」는 번호가 없다(keys.js 와 같다) — 한 물음 결정의 보기만 */
      var r = m.kind === 'opt' ? rs.filter(function(x){ return x.name === 'd' + m.did + '_opt' && x.value === act; })[0] : null;
      if (!r) return;
      rs.forEach(function(x){ x.checked = x === r; });
      names.push(r.name);
      try { window._keyActs.used('num'); } catch (y) {}
    }
    d.touched = true;
    if (d.mode === 'free') d.mode = '';   /* 번호를 눌렀으면 그 보기로 답한다 — 글·파일은 덧붙임(판 3 실행 이탈 Task D) */
    chose(a, names);
    if (!many && !hold) send();
  }, true);
  /* 펴기·접기 키 `a`(이슈 #20220) — 잡기 단계라 셸 키(keys.js)보다 먼저 받는다. 숫자 키처럼 단축키를 끈 화면(`_keyActs` 없음)에서는
     받지 않는다. 펴기는 띠를 누른 것과 같은 길(`openCard`), 접기는 접기 단추·Esc 와 같은 길(`fold(true)`) */
  document.addEventListener('keydown', function(e){
    if (!window._keyActs || e.isComposing || e.defaultPrevented || e.repeat) return;
    if (document.body && document.body.classList.contains('hk-g')) return;   /* g 다음 글자는 화면 이동 몫(위와 같다) */
    if (window.wdHere && window.wdHere.isOpen()) return;      /* 묻기 판이 카드 자리를 덮고 있다 */
    var K0 = window._kb0, t = e.target, b = root.querySelector('a.tk-dec');
    var act = foldKeyOf({ch: K0 && K0.ch ? K0.ch(e) : String(e.key || '').toLowerCase(), mod: e.ctrlKey || e.metaKey || e.altKey,
                         typing: K0 && K0.isEdit ? K0.isEdit(t)
                           : !!(t && t.closest && t.closest('textarea,select,[contenteditable],input:not([type=radio]):not([type=checkbox])')),
                         dialog: !!document.querySelector('dialog[open]'),
                         has: !!card && (open || !!(b && !b.hidden) || focused() && root.dcApi.left().n > 0), open: open && !!card, ask: !!root.querySelector('a.tk-ask')});
    if (!act) return;
    e.preventDefault(); e.stopPropagation();
    if (act === 'unfold' && focused()) { window.wdTalkFocus.leave('line'); return; }
    if (act === 'ask') location.href = root.querySelector('a.tk-ask').href;
    else if (act === 'fold') fold(true); else openCard('', true);
  }, true);
  /* 끌어 놓기(판단 22, 데스크톱) — 펴진 카드 위로 파일을 끌어 오면 놓을 자리 표시(`dc-drop`), 놓으면 `add`. 파일이 아닌 끌기(글·링크)는 손대지 않는다. 대화 뿌리(web/sessionchat.js)도 놓기를 받아 작성 줄에 붙이니 잡기
     단계에서 먼저 받아 거기로 흘리지 않는다. 지금 장이 받을 수 없으면(유예·올리는 중 — 붙인 그림이 그 답에 타지 않는다, 답한 장)
     놓을 자리를 띄우지 않고 놓기는 먹는다(숨은 작성 줄에 붙거나 브라우저가 파일을 열지 않게).
     돌려줌: 'add'(붙인다) · 'eat'(카드 위 파일이지만 받지 않는다) · ''(카드 밖·파일 아님 — 손대지 않는다) */
  function dropOk(e){
    var dt = e.dataTransfer, t = e.target;
    if (!dt || !dt.types || [].indexOf.call(dt.types, 'Files') < 0) return '';
    if (!open || !card || !t || !card.contains(t)) return '';
    return isOpen(cur()) && !secret(cur()) && !busy(st(curDid)) ? 'add' : 'eat';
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
  /* 새 결정 저절로 펴기(이슈 #20171, `freshOf`) — 흐름 조각을 그린 뒤(`tk:frag`, web/sessionchat.js) 본다. 글 칸에 쓰던 글이 있거나(초점만 있고
     빈 칸은 쓰는 중이 아니다 — 데스크톱은 들어오자마자 글 칸에 초점이 있다) 겹창(`dialog`·popover)이 열렸으면 가로채지 않는다. 카드가 이미
     펴졌으면 보던 장은 두고 뒤에서 맞춰 새 장만 더한다. 질문 카드가 서 있으면 `openCard` 가 띠로만 둔다(판단 10) */
  var decBase = 0;
  function flowDids(){
    var log = root.querySelector('.sc-log');
    return log ? [].map.call(log.querySelectorAll('a[data-dec]'), function(a){ return a.getAttribute('data-dec'); }).filter(function(v){ return /^\d+$/.test(v); }) : [];
  }
  function writing(){
    var t = document.activeElement, K0 = window._kb0;
    var ed = !!t && (K0 && K0.isEdit ? K0.isEdit(t)
      : !!(t.closest && t.closest('textarea,[contenteditable],input:not([type=radio]):not([type=checkbox])')));
    return ed && !!String(t.value != null ? t.value : t.textContent || '').trim();
  }
  /* 겹창 — `dialog[open]`, 검색 창처럼 `aria-modal` 을 단 층(web/searchwin.js — 닫혀도 hidden 으로 DOM 에 남으니 보이는 것만 센다,
     web/made.js `modal` 과 같은 잣대), 시트가 열린 셸(`sw-open`), popover */
  function overlaid(){
    if (document.documentElement.matches('.sw-open,.here-on')) return true;      /* `here-on` — 여기서 묻기 판(web/herask.js). 읽던 자리를 카드가 밀지 않게 띠로만 둔다 */
    if ([].some.call(document.querySelectorAll('dialog[open],[aria-modal=true]'), function(el){
      return (!card || !card.contains(el)) && el.getClientRects().length > 0;
    })) return true;
    try { return !!document.querySelector(':popover-open'); } catch (x) { return false; }
  }
  root.addEventListener('tk:frag', fresh);
  function fresh(){
    var fo = focused();
    if (fo) {
      var r0 = freshOf(flowDids(), Math.max(decBase, restBase), {});
      restBase = Math.max(restBase, r0.base);
      if (r0.fresh || missing().length) { sync(); return; }
    }
    var r = fo ? {did: '', fresh: false, base: decBase} : freshOf(flowDids(), decBase, {seen: document.visibilityState !== 'hidden', typing: writing(), dialog: overlaid(), open: open && !!card});
    decBase = r.base;
    if (r.did) { openCard(r.did, false); return; }
    if (r.fresh && open && card) { sync(); return; }
    /* 다른 기기·탭에서 답했다(이슈 #20252) — 펴 있든 접혀 있든 뒤에서 맞춘다: 보던 장은 답한 장으로, 띠 수는 남은 것으로, 다
       답했으면 「결정 n건 답함」 줄. 조각은 결정이 답해질 때 도장이 바뀌어 오니 따로 묻지 않는다 */
    var fr = root.querySelector('.sc-frag');
    /* 산 세션 없이 답해 남겨 둔 다 답함 줄은 세션이 뜨면 할 일을 다했다(이슈 #20435) */
    if (endLine && !endLine._auto && fr && fr.getAttribute('data-live') === '1') lineOff();
    if (card && fr && driftOf(arts().filter(isOpen).map(didOf), arts().map(didOf), fr.getAttribute('data-decs'))) sync();
  }

  /* 지금 보이는 장(「보낼 답」이면 모든 장)의 고른 것과 글 */
  function seenPick(){ return JSON.stringify((rev ? arts().map(didOf) : [curDid]).map(function(k){ var d = D[k]; return d ? [d.sel, d.mode, d.text] : 0; })); }
  /* 처음 — 페이지가 그린 카드를 잡고, `#dec`·`#dec-<id>` 로 왔으면 편다 */
  card = slotEl.querySelector('section.dc');
  if (iid) { sweep(arts().filter(isOpen).map(didOf), born()); follow(T.load(iid), true); }
  if (card) { lastN = arts().length; lastNext = card.getAttribute('data-next') || ''; lastWord = wordOf(flag('live'), flag('wait'), 0); restore(); preset(); curDid = pickDid(''); band(); }
  decBase = freshOf((card ? arts().map(didOf) : []).concat(flowDids()), 0, {}).base;
  if (iid) {
    T.on(iid, function(all){
      var gate0 = gate, hit = false;
      var jolt = window.esqDecSend.moved(seenPick, function(){ hit = follow(all); if (hit && card) restore(); });
      if (!hit || !card) return;
      if (open && jolt) lastGo = Date.now();
      redraw(gate0);
    });
    own();
    /* `wdKeep` 은 이 파일보다 늦게 실린다 — 그것으로 짓는 되살린 줄도 그때 선다 */
    document.addEventListener('DOMContentLoaded', function(){ own(); if (card && open) redraw(); });
  }
  watchCq();
  claim();
  var h0 = hashDid();
  if (h0) openCard(h0.did, false, h0.o);
})();
