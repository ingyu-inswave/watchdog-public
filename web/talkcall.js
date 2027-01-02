/* 대화 면의 통화(이슈 #20871) — 걸고 끝내는 단추, 폰의 통화 줄과 데스크톱의 상태 줄, 도는 통화의 말, 오류 줄, 처음 한 번 규칙, 지난 통화 펴고 접기.
   통화를 쥔 것은 맨 위 문서의 `wdCall`(`web/call.js`)이고 여기는 그 상태를 그리기만 한다. 글과 꼴의 정본은 specs/2026-12-31-voice-call-20871-mockups/decisions.md,
   앱이 쥔 통화(멎은 까닭, 남은 시간, 마이크를 말하는 둘째 줄, 「스피커로」)는 background/decisions.md 의 상태표, 마이크를 바꾸는 시트와 귀퉁이 그림은 web/callbar.js 가 그린다.
   가운데 칸(들었는지와 「지금 보내기」)은 그 옆 heard/decisions.md, 맡긴 일을 기다리는 동안의 그 칸은 waiting/decisions.md(낱말은 web/callwait.js), 내 말풍선(들린 말, 알아들은 뜻, 다음)과 고치는 판은 understood/decisions.md.

   앞은 DOM 없는 판단이다(`window.WDTalkCall`, 시험: tests/test_talkcall_js.py). 뒤는 묶기 — `root.tkCall = {on, toggle, place}`. `place` 는 `web/sessionchat.js` 의
   `paint` 가 조각을 합친 바로 뒤에 부른다: 도는 말은 서버 조각에 없어 합치기가 지우므로, 굴린 자리를 재기 전에 제자리에 다시 끼운다. */
(function(){
  var GUARD_MS = 400, TICK_MS = 120, RULE = 'talk:crule', RULE_APP = 'talk:crule:app', SHUT = 'talk:cshut';
  /* 가운데 칸의 때(ms) — 소음이라고 말하기까지, 그 사이의 틈으로 봐 줄 만큼, 글이 안 나온다고 말하기까지, 「못 들었다」가 서 있기와 다시 말할 때 비키기까지, 「아직 말이 없다」 */
  var HUM = 0.2, HUM_MS = 1500, DIP_MS = 400, STUCK_MS = 4000, MISS_MS = 4000, YIELD_MS = 1500, NOSAY_MS = 2000, SEND = '지금 보내기';
  /* 말하는 동안 보이는 끝 글자 수 · 판에 치는 것을 알리는 사이 · 거둔 말풍선이 접히기 전에 서 있기 · 끝난 통화의 세던 말을 그만 기다리기 */
  var TAILN = 80, TELL_MS = 5000, STAY_MS = 4000, GIVEUP_MS = 210000;

  /* ── 순수 판단 ── */
  function mmss(ms){ var s = Math.max(0, Math.floor(ms / 1000)); return Math.floor(s / 60) + ':' + ('0' + s % 60).slice(-2); }
  function esc(t){ return String(t == null ? '' : t).replace(/[&<>"']/g, function(c){ return '&#' + c.charCodeAt(0) + ';'; }); }
  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function dot(t){ t = String(t || '').trim(); return !t || /[.!?…]$/.test(t) ? t : t + '.'; }

  /* 듣는 동안의 꼴 — 소음은 이 기기가 재고(`hum`), 말소리와 글은 서버가 말한다. [첫 줄, 둘째 줄(빈 글이면 통화 시간)] */
  var EARS = {quiet: ['듣는 중', ''], noise: ['듣는 중', '소음만 들린다'], voice: ['말이 들린다', '누르면 보낸다'], stuck: ['말이 들린다', '글이 안 나온다'], words: ['받아쓰는 중', '누르면 보낸다'],
    miss: ['못 들었다', '한 번 더 말한다'], miss2: ['못 들었다', '글로 써도 된다'], none: ['듣는 중', '아직 말이 없다']};
  function ear(st, o){
    if (st.words) return 'words';
    if (st.miss_at && o.now - st.miss_at < (st.voice ? YIELD_MS : MISS_MS)) return st.miss > 1 ? 'miss2' : 'miss';
    if (st.voice) return o.now - Math.max(st.voice_at || 0, o.since || 0) >= STUCK_MS ? 'stuck' : 'voice';
    if (st.nosay_at && o.now - st.nosay_at < NOSAY_MS) return 'none';
    return o.noise ? 'noise' : 'quiet';
  }
  /* 소리가 이어지나 — `m` 은 부르는 쪽이 쥐는 기억, `lv` 는 0~1 */
  function hum(m, lv, now){
    if (lv > HUM) { m.from = m.from || now; m.at = now; }
    else if (m.from && now - m.at > DIP_MS) m.from = 0;
    return !!m.from && now - m.from >= HUM_MS;
  }

  /* 통화 줄에 보일 것 {k 상태, e 듣는 동안의 꼴, icon, word, sub, tone, say 읽어 줄 글, first 이것이 바뀔 때만 읽는다}, 기다리는 칸이면 {w 색, mark 점(go 번진다 · still 선다 · open 빈 고리),
     time, n} 도.
     앱이 쥔 통화가 멎었거나 다시 잇는 중이면 `h`(까닭)도 있다. 찾아보는 칸(생각하는 동안 `look` 이 있다)도 같은 꼴이다.
     차례는 지금 벌어지는 일이 이긴다: 멎음·끊김·거는 중, 대답과 생각, 내 말소리(들린다·받아쓴다·못 들었다), 맡긴 일의 기다림, 음소거·듣는 중·소음. — `o` = {now, since 지금 상태가 된 때, tap 눌러야 멎나, noise 소음이 이어지나, phone} */
  var WORDS = {dial: ['call', '거는 중'], listen: ['', '듣는 중'], think: ['progress_activity', '생각하는 중'], speak: ['volume_up', '대답하는 중'],
    mute: ['mic_off', '음소거', 'warn'], relink: ['sync', '다시 잇는 중', 'bad'], paused: ['pause_circle', '통화가 멎었다', 'warn']};
  function face(st, o){
    var lk = st.s === 'think' && st.look && window.WDCallWait ? window.WDCallWait.seek(st.look, {now: o.now, muted: st.muted}) : null,
      wt = st.wait && window.WDCallWait ? window.WDCallWait.show(st.wait, {now: o.now, muted: st.muted}) : null,
      k = st.muted && (st.s === 'listen' || st.s === 'think' && (lk || !wt)) ? 'mute' : st.s, w = WORDS[k] || WORDS.listen, gone = mmss(o.now - (o.since || o.now)),
      task = st.n_hand ? ' · 맡긴 일 ' + st.n_hand : '', e = k === 'listen' ? ear(st, o) : '', x = EARS[e], miss = e.slice(0, 4) === 'miss',
      hd = window.WDCallWait ? window.WDCallWait.held(st, o.now) : null, still = hd ? hd.word + (hd.k === 'phone' || hd.k === 'rec' ? '. ' + hd.sub : '') : '',      /* 읽어 주는 글에는 시간이 없다 */
      at = window.WDCallWait && !st.muted ? window.WDCallWait.mic(st, o.now) : '';
    if (hd) return {k: hd.k === 'net' ? 'relink' : 'paused', h: hd.k, e: '', w: hd.tone === 'bad' ? 'bad' : 'me', icon: hd.icon, word: hd.word, sub: hd.sub, tone: hd.tone, say: still, first: still};
    if (lk) return {k: k, e: '', w: lk.tone, mark: 'go', icon: '', word: lk.word, sub: at || lk.sub, time: lk.time, n: 0, tone: '', say: lk.say, first: lk.word};
    if (wt && (k === 'mute' || e === 'quiet' || e === 'noise')) return {k: k, e: k === 'mute' ? '' : 'wait', w: wt.tone, mark: wt.mark === 'dot' ? st.wait.still ? 'still' : 'go' : wt.mark, icon: wt.icon,
      word: wt.word, sub: wt.tone === 'ok' && at || wt.sub, time: wt.time, n: wt.n, tone: '', say: wt.say, first: wt.word};
    if (x && at && (e === 'quiet' || e === 'noise')) x = [x[0], at];
    if (x) return {k: k, e: e, icon: miss ? 'warning' : '', word: x[0], tone: miss ? 'warn' : '', say: miss ? x[0] : wt ? wt.say : w[1], first: miss ? x[0] : wt ? wt.word : w[1],
      sub: !x[1] || !o.phone && x[1] === EARS.voice[1] ? mmss(o.now - (st.t0 || o.now)) + task : x[1]};
    return {k: k, e: '', icon: w[0], word: w[1], tone: w[2] || '', say: w[1], first: w[1],
      sub: k === 'dial' ? '지금 상황을 읽는다' : k === 'speak' ? (st.muted || o.tap ? '누르면 멎는다' : '말하거나 누르면 멎는다') : k === 'mute' ? '내 말이 안 들린다' : k === 'think' && at ? at
        : k === 'relink' ? gone + '째 · 맡긴 일은 계속' : k === 'paused' ? (st.by === 'hidden' ? '화면이 가려져서 · ' : st.by === 'sound' ? '새로 고쳐서 · ' : '') + gone + '째' + task : mmss(o.now - (st.t0 || o.now)) + task};
  }

  /* 오류 줄 {icon, quiet, b, s, act, name} — `o` = {phone, app 관제소 앱 안인가, linked 이어진 적이 있나(모르면 null), voice 음성 대화로 물러설 수 있나} */
  function trouble(st, o){
    var why = dot(st.why), x = st.other || {}, here = o.phone ? '이 폰으로 옮기기' : '이 컴퓨터로 옮기기';
    if (st.err === 'mic') return {icon: 'mic_off', quiet: false, b: '마이크가 막혀 있다', act: 'again', name: '다시 걸기',
      s: why || (o.app ? '폰 설정의 관제소 앱 권한에서 마이크를 허용하면 바로 걸 수 있다' : '주소 줄 왼쪽 사이트 정보에서 마이크를 허용하면 바로 걸 수 있다')};
    if (st.err === 'hold') return {icon: 'warning', quiet: true, b: st.why, act: 'again', name: '다시 걸기', s: '끝나면 걸 수 있다'};
    if (st.err === 'lost') return {icon: 'cloud_off', quiet: false, b: '통화가 끊겼다', act: 'again', name: '다시 걸기',
      s: (why || (o.linked === false ? '관제소에 닿지 못했다.' : '30초 동안 다시 잇지 못했다.')) + (st.n_hand ? ' 맡긴 일 ' + st.n_hand + '건은 계속된다' : '')};
    if (st.err === 'engine') return {icon: 'warning', quiet: true, b: '지금은 통화를 받을 수 없다', act: o.voice ? 'voice' : 'again', name: o.voice ? '음성 대화로' : '다시 걸기',
      s: (why || '받아쓰기와 목소리를 못 불러왔다.') + (o.voice ? ' 차례로 주고받는 음성 대화는 된다' : '')};
    if (st.err === 'busy') return {icon: 'computer', quiet: true, b: (x.device || '다른 기기') + '에서 통화 중이다', act: 'take', name: here,
      s: [x.secs != null ? mmss(x.secs * 1000) + '째' : '', x.iid ? '#' + x.iid : ''].filter(Boolean).join(' · ') || why};
    if (st.err === 'other') return {icon: 'computer', quiet: true, b: '다른 기기로 옮겼다', act: 'take', name: here, s: why || '통화는 그 기기에서 이어진다'};
    return null;
  }

  /* 통화 답 한 줄 — `talkview._call_line` 과 같은 꼴이다. `on` 은 통화가 도나(끝난 통화는 뒷말을 가르지 않는다) */
  function said(l, on){
    var text = String(l.text || ''), cut = l.upto != null, n = cut ? l.upto : on && l.said != null ? l.said : text.length;
    return icon('call') + '<div class="tx"><span class="sr">통화 답 </span>' + esc(text.slice(0, n)) + (n < text.length ? '<span class="rest">' + esc(text.slice(n)) + '</span>' : '')
      + (cut && n < text.length ? '<span class="cut">' + (n ? '여기까지 말하고 멎었다' : '말하기 전에 멎었다') + '</span>' : '') + '</div>';
  }

  /* ── 내 말 한 차례 ── 위에서 아래로 들린 말, 알아들은 뜻, 다음. 서버가 보낸 지금(`turns` 의 한 칸)과 시계만으로 정해진다.
     상태 → [그림, 첫 줄, 둘째 줄, 색, 단추]. 「#」 는 「곧」이나 「5초 뒤」, 「@」 는 그 상태가 된 때다. 서버가 그리는 것과 같은 글이다(`talkview.CALL_NEXT`) */
  var NEXT = {hear: ['mic', '받아쓰는 중'], catch: ['progress_activity', '알아듣는 중'], answer: ['call', '바로 답한다'], answered: ['call', '답했다 · @'],
    hold: ['outbox', '# 시작한다', '말로 고칠 수 있다', 'go', 'drop'], ask: ['rule', '# 카드로 묻는다', '누르기 전에는 안 한다', 'me', 'drop'],
    redo: ['outbox', '# 바꿔 시작한다', '앞서 한 말 대신 한다', 'go', 'drop'],
    talkover: ['outbox', '시작을 멈췄다', '지금 하는 말까지 듣는다', '', 'drop'], fixing: ['outbox', '시작을 멈췄다', '고치는 동안 시작 안 한다', '', 'drop'],
    held: ['warning', '아직 시작 안 했다', '', 'me', 'give'], sent: ['outbox', '맡았다 · @', '', '', 'halt'],
    swapsent: ['outbox', '아래 말로 바꿔 맡았다'], fail: ['warning', '시작하지 못했다', '', 'bad', 'resend'], card: ['rule', '말로는 답이 안 된다', '카드에서 누르면 된다', 'me'],
    unclear: ['warning', '못 알아들었다', '다시 말하면 된다', 'me'], noans: ['warning', '대답을 못 했다', '다시 말하면 된다', 'me'],
    drop: ['undo', '취소했다 · @'], keep: ['undo', '안 바꿨다 · @', '앞서 한 말 그대로다'], swap: ['undo', '시작 안 했다', '아래 말로 이어졌다'],
    over: ['undo', '시작 안 했다', '통화가 끝났다'], cancel: ['undo', '위 말을 취소했다 · @']};
  /* 둘째 줄의 까닭 — 서버는 이름만 보낸다 */
  var SUB = {fixed: '뜻을 고쳐 새로 센다', mean: '뜻을 못 적었다', lost: '뜻을 못 적었다', missed: '방금 말을 놓쳤다', idle: '고치다 2분이 지났다', reply: '대답이 끝나면 새로 센다', raw: '들린 말 그대로 갔다'};
  var ONLY = {fixed: ['hold', 'ask'], reply: ['talkover'], raw: ['sent']};      /* 이 까닭은 이 상태에만 — 상태가 넘어간 뒤 남은 까닭이 엉뚱한 줄에 서지 않게 */
  var TAP = '누르면 고칠 수 있다';
  /* 단추 — [글자, 이름, 글쇠] */
  var ACT = {drop: ['취소', '취소', 'Alt+X'], halt: ['멈춤', '이 글 멈춤'], give: ['시작', '이대로 시작'], resend: ['다시 보내기', '다시 보내기']};
  var WAITS = {hold: 1, ask: 1, redo: 1, talkover: 1, fixing: 1}, LIVE = {hear: 1, catch: 1};
  var GO = {hold: 1, ask: 1, redo: 1};

  function words(t){ return (t.mean || []).map(function(m){ return m.t; }).filter(Boolean); }
  function allCard(t){ var m = (t.mean || []).filter(function(r){ return r.t; }); return !!m.length && m.every(function(r){ return r.k === 'card'; }); }
  /* 고치는 판의 갈래 — 맡기기로 정해진 말은 고친 글을 바로 맡기고, 아닌 말은 말한 것처럼 처음부터 다시 알아듣는다. [머리, 닫으면 어떻게 되나, 단추, 뜻을 고치나] */
  var FIX = {wait: ['알아들은 뜻 고치기', '말로 고쳐도 된다. 닫으면 #새로 센다', '고쳐 시작', 1], held: ['알아들은 뜻 고치기', '닫으면 시작 안 한 채로 둔다', '고쳐 시작', 1],
    gone: ['맡긴 말 바꾸기', '앞서 한 말 대신 한다. 닫으면 그대로 둔다', '바꿔 시작', 1], say: ['들린 말 고치기', '말한 것처럼 다시 알아듣는다', '고쳐 말하기', 0]};
  function fixKind(t){ return WAITS[t.s] ? 'wait' : t.s === 'held' || t.s === 'fail' ? 'held' : t.s === 'sent' ? 'gone' : 'say'; }
  /* 누르면 고칠 수 있나 — 끝난 통화에서는 마저 세는 말과 못 맡긴 말만이다(간 말은 서버가 그린 말풍선이 맡는다) */
  function canFix(t, on){ return WAITS[t.s] || t.s === 'fail' ? true : on && (t.s === 'held' || t.s === 'sent' || t.s === 'answer' || t.s === 'unclear' || t.s === 'noans' || t.s === 'card'); }
  function seed(t){ return FIX[fixKind(t)][3] && words(t).length ? words(t).join('\n') : t.heard; }

  /* 말풍선에 보일 것 {s, icon, nx, nxt(때가 드는 글의 뼈대), ns, tone, act, pen, live, off, lab, raw, rows, typed} — `o` = {now, on 통화가 도나, muted, answered 답을 다 들려줬나,
     cards 답할 결정 카드가 화면에 있나} */
  function turn(t, o){
    var s = t.s === 'hold' && allCard(t) ? 'ask' : t.s === 'answer' && o.answered ? 'answered' : NEXT[t.s] ? t.s : 'catch', d = NEXT[s], w = d[1], ns = d[2] || '', live = !!LIVE[s],
      left = t.due > 0 ? Math.ceil((t.due - o.now) / 1000) : 0, only = ONLY[t.sub], tone = d[3] || '';
    if (GO[s]) {
      if (t.due === -1) w = '다시 듣고 시작한다';
      else w = w.replace('#', t.due > 0 && (left > 0 || o.on) ? Math.max(1, left) + '초 뒤' : '곧');
    }
    if (s === 'hold' && (o.muted || !o.on)) ns = TAP;                                  /* 말로는 못 고친다 */
    if (SUB[t.sub] && (!only || only.indexOf(s) >= 0)) ns = s === 'unclear' ? SUB[t.sub] + '. 다시 말하면 된다' : SUB[t.sub];
    if (t.why) ns = t.why;
    if (s === 'card' && !o.cards) tone = '';
    return {s: s, icon: d[0], nx: w, ns: ns, tone: tone, act: d[4] || '', pen: !live && canFix(t, o.on), live: live, off: live || s === 'cancel',
      lab: t.typed ? '고쳐 적음' : t.exact ? '다시 들은 말' : '들린 말', typed: !!t.typed, rows: live ? [] : t.mean || [], solo: allCard(t),
      raw: live && t.heard.length > TAILN ? '… ' + t.heard.slice(-TAILN) : t.heard};
  }
  /* 말풍선의 윗부분 — `talkview._call_say` 와 같은 꼴. `open` 은 들린 말을 폈나 */
  function sayHtml(v, open){
    var none = !v.rows.length;
    return '<span class="raw"><span class="rt' + (v.typed ? ' typed' : '') + '"><b>' + v.lab + '</b>' + (none || v.live ? '' : '<span class="rx"> ' + esc(v.raw) + '</span>') + '</span>'
      + (v.off ? '' : icon(v.pen ? 'edit' : open ? 'expand_less' : 'expand_more')) + '</span>'
      + (none ? '<span class="hd2 txt">' + esc(v.raw) + '</span>' : '<span class="mean txt">' + v.rows.map(function(m){
        return '<span class="mrow' + (m.was === undefined ? '' : ' chg') + '">' + (m.was ? '<span class="old"><span class="sr">고치기 전 </span><s>' + esc(m.was) + '</s></span>' : '')
          + (m.t ? '<span>' + esc(m.t) + '</span>' : '') + (m.t && m.k === 'card' && !v.solo ? '<span class="tag">' + icon('rule') + '카드로 묻는다</span>' : '') + '</span>';
      }).join('') + '</span>');
  }
  /* 읽어 주는 프로그램에 할 말 — 뜻이 선 때, 고쳐진 때, 맡긴 때, 거둔 때, 멈춰 둔 때만이다. 남은 초는 말하지 않는다. `a` 는 앞의 것(없으면 null) */
  function news(a, t){
    var v = turn(t, {now: 0, on: true}), now = words(t).join('. '), first = v.nx.replace(' · @', '').replace(' @', ''), mend = (t.mean || []).filter(function(m){ return m.was !== undefined && m.t; });
    if ((WAITS[t.s] || t.s === 'held') && mend.length && (!a || JSON.stringify(a.mean) !== JSON.stringify(t.mean))) return '뜻을 고쳤다. ' + mend.map(function(m){ return m.t; }).join('. ');
    if (now && t.s !== 'over' && t.s !== 'swap' && !(a && a.s === t.s) && (!a || LIVE[a.s])) return now + '. ' + (GO[t.s] ? v.nx.replace(/^\d+초 뒤/, '곧') : first);
    if (a && a.s === t.s || !{sent: 1, drop: 1, keep: 1, held: 1, fail: 1}[t.s]) return '';
    return first + (v.ns ? '. ' + v.ns : '');
  }
  /* 대화에 남는 말인가 — 기다리라는 말은 소리로만 지나간다 */
  function talks(l){ return l.kind !== 'wait'; }
  /* 그릴 차례 — 서버의 말(`lines`)과 차례(`turns`)에서 [{key, at, mid, line(통화 답) | turn}]. 이어 한 말은 마지막 줄에 하나로 서고, 아직 차례가 안 온 내 말은 듣는 중이다 */
  function flow(st, on){
    var part = {}, by = {}, text = {}, out = [], seen = {};
    st = {lines: st.lines.filter(talks), turns: st.turns};
    st.lines.forEach(function(l){ if (l.who === 'me') text[l.line] = l; });
    (st.turns || []).forEach(function(t){ by[t.line] = t; t.lines.forEach(function(n){ part[n] = t.line; }); });
    function put(t, at){
      var heard = LIVE[t.s] ? t.lines.map(function(n){ return text[n] ? text[n].text : ''; }).filter(Boolean).join(' ') || t.heard : t.heard, x = {}, k;
      if (seen[t.line] || !heard && !words(t).length) return;                          /* 소리만 난 말은 글이 나올 때까지 안 선다 */
      for (k in t) x[k] = t[k];
      x.heard = heard;
      seen[t.line] = 1;
      out.push({key: 't' + t.line, n: t.line, at: at, mid: t.mid || null, turn: x});
    }
    st.lines.forEach(function(l){
      if (l.who !== 'me') { if (l.text) out.push({key: l.line, n: l.line, at: l.at, mid: null, line: l}); return; }
      if (part[l.line] === undefined) { put({line: l.line, lines: [l.line], s: !on ? 'over' : l.done ? 'catch' : 'hear', mean: [], heard: l.text, sub: '', why: '', due: null, when: l.at}, l.at); return; }
      if (part[l.line] === l.line) put(by[l.line], l.at);
    });
    /* 줄 없이 온 차례(적어 고친 말) — 제 번호 자리에 */
    (st.turns || []).forEach(function(t){
      if (seen[t.line]) return;
      var had = out.length, i = 0, x;
      put(t, t.when);
      if (out.length === had) return;
      x = out.pop();
      while (i < out.length && !(out[i].n > x.n)) i++;
      out.splice(i, 0, x);
    });
    return out;
  }
  /* 그 답을 다 들려줬나 — 뒤에 선 통화 답이 있고, 끝까지 들렸거나 끊겼다 */
  function replied(st, n){
    var l = st.lines.filter(function(x){ return x.who !== 'me' && talks(x) && x.line > n; })[0];
    return !!l && (l.upto != null || !!l.done && l.said >= l.text.length);
  }

  /* 도는 말이 설 자리 — `rows` 는 서버 줄 [{at, mid}], `lines` 는 [{at, mid}](서버 시계). 답은 줄마다 「이 서버 줄 앞」의 차례 번호이고, 맡긴 말의 말풍선이 이미
     섰으면 -1(그 말풍선이 줄을 대신한다). 말의 차례는 때가 뒤바뀌어도 지킨다: 앞 줄은 말풍선 앞에, 뒤 줄은 뒤에 선다 */
  function seats(rows, lines){
    var bub = lines.map(function(l){
      var i = -1;
      if (l.mid != null) rows.forEach(function(r, k){ if (r.mid != null && String(r.mid) === String(l.mid)) i = k; });
      return i;
    }), pos = 0;
    return lines.map(function(l, k){
      var top = rows.length, i;
      if (bub[k] >= 0) { pos = Math.max(pos, bub[k] + 1); return -1; }
      bub.slice(k + 1).forEach(function(b){ if (b >= pos && b < top) top = b; });
      for (i = pos; i < top && !(rows[i].at > l.at); i++);
      pos = i;
      return i;
    });
  }

  /* 글쇠 — 'toggle'(Alt+Shift+C) · 'mute'(통화 중 Alt+M) · 'send'(통화 중 Alt+Enter) · 'stop'(대답 중 Esc) · 'voice'(통화 중의 녹음 키) · '' .
     `x` = {drop 거둘 말이 있나(Alt+X), fix 고칠 말이 있나(Alt+U), pan 고치는 판이 열렸나(Esc 닫기, 판 안의 Ctrl+Enter)} — 끝난 통화가 마저 세는 동안에도 준다 */
  function keyOf(e, on, speaking, x){
    var c = e.code, bare = !e.shiftKey && !e.ctrlKey && !e.metaKey;
    x = x || {};
    if (x.pan && e.key === 'Escape' && !e.altKey && !e.shiftKey && !e.ctrlKey && !e.metaKey) return 'fixx';
    if (x.pan === 'in' && e.ctrlKey && !e.altKey && !e.shiftKey && e.key === 'Enter') return 'fixok';
    if (x.drop && e.altKey && bare && c === 'KeyX') return 'drop';
    if (x.fix && e.altKey && bare && c === 'KeyU') return 'fix';
    if (e.ctrlKey || e.metaKey) return '';
    /* 물리 자리로 읽는다 — 한글 자판에서는 `key` 가 다르다 */
    if (e.altKey && e.shiftKey && c === 'KeyC') return 'toggle';
    if (on && e.altKey && !e.shiftKey && c === 'KeyM') return 'mute';
    if (on && e.altKey && !e.shiftKey && (c === 'Enter' || c === 'NumpadEnter')) return 'send';
    if (on && e.altKey && c === 'KeyV') return 'voice';
    if (on && speaking && !e.altKey && !e.shiftKey && e.key === 'Escape') return 'stop';
    return '';
  }

  window.WDTalkCall = {mmss: mmss, face: face, hum: hum, trouble: trouble, said: said, seats: seats, keyOf: keyOf, turn: turn, sayHtml: sayHtml, news: news, flow: flow, replied: replied, fixKind: fixKind, seed: seed, NEXT: NEXT};

  /* ── 묶기 ── */
  function attr(e, k){ return e && e.getAttribute ? e.getAttribute(k) : null; }
  function q1(e, s){ return e && e.querySelector ? e.querySelector(s) : null; }
  function cls(e, k, on){ if (on) e.classList.add(k); else e.classList.remove(k); }
  function each(l, f){ Array.prototype.forEach.call(l, f); }
  function media(q){ try { return window.matchMedia ? window.matchMedia(q) : null; } catch (x) { return null; } }

  /* 지난 통화 — 편 통화는 이 화면의 기억이고, 줄 노드가 아니라 숨김 규칙 하나를 다시 써 1초 갱신이 접지 않는다(`sessionchat.js` `foldSync` 와 같은 길) */
  function folds(root){
    var open = {}, css = root.appendChild(document.createElement('style'));
    function sync(){
      css.textContent = '.talk#sessionchat .sc-log>.cln[data-cof]' + Object.keys(open).map(function(k){ return ':not([data-cof="' + k + '"])'; }).join('') + '{display:none}';
      each(root.querySelectorAll('[data-cf]'), function(b){ b.setAttribute('aria-expanded', open[attr(b, 'data-cf')] ? 'true' : 'false'); });
    }
    root.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-cf]') : null, k = attr(b, 'data-cf');
      if (!b) return;
      if (open[k]) delete open[k]; else open[k] = 1;
      sync();
    });
    root.addEventListener('tk:frag', sync);
    sync();
  }

  function live(root){
    var api = root.scApi, iid = attr(root, 'data-iid'), row = q1(root, '.tk-call'), bad = q1(root, '.tk-cerr'), rule = q1(root, '.tk-crule'), pan = q1(root, '.tk-cfix'), form = q1(root, 'form.sc-form'),
      btn = q1(root, '.tk-callb'), tap = attr(root, 'data-cbarge') === 'tap', small = media('(max-width:1179px) and (pointer:coarse),(max-width:767px)'),
      cname = attr(root, 'data-cname') || '';
    if (!row || !bad || !form || !btn) return;
    /* 폭 320 은 단추 둘이 선 글 칸에 82px 만 남아 「보내기 길게 눌러 예약」이 잘린다 — 짧은 안내로 */
    if (window.innerWidth < 350) {
      var ta0 = q1(form, 'textarea'), ph0 = attr(root, 'data-ph-hold');
      root.setAttribute('data-ph-hold', '보낼 글');
      if (ta0 && ph0 && ta0.placeholder === ph0) ta0.placeholder = '보낼 글';
    }
    /* 이 화면의 기억: `was` 앞 상태, `since` 그 상태가 된 때, `linked` 이 화면이 본 통화가 이어진 적, `lines` 그려 둔 말 {번호: 줄}, `had` 통화가 도는 동안 있던 지난 통화,
       `keep` 끝났지만 아직 접힌 줄이 안 와 남겨 둔 말, `folded` 그 줄이 왔다(이제 마저 세는 말만 여기서 그린다), `opened` 들린 말을 편 말풍선 {열쇠: 1}, `lines2` 뜻이 설 때의 들린 말
       줄 수 {열쇠: 줄}, `told` 마지막에 읽어 준 차례 {줄: 차례}, `fx` 고치는 판 {line, seed 처음 글, at 마지막으로 알린 때, kind}, `laid` 글을 두고 접은 판, `hush` 다른 대화의 녹음이 끈 소리, `noise` 이어지는 소리의 기억(`hum`), `turned` 가운데 칸의 뜻이 바뀐 때,
       `ruleFor` 안내가 누구의 글인가(참이면 앱이 쥔 통화, 아직 모르면 null), `spoke` 마지막에 읽어 준 첫 줄, `dotEl`·`dotK` 대화 면에 넘긴 칸의 점 */
    var cd = null, was = 'off', since = 0, linked = null, nodes = {}, had = null, keep = false, hush = false, openAt = 0, eat = 0, tick = 0, noise = {}, turned = 0, frame = '', errKey = '', gap = null, nowAt = '', mem = {}, folded = false,
      opened = {}, lines2 = {}, told = {}, ruleFor = null, fx = null, laid = {}, spoke = '', dotEl = null, dotK = '', saying = root.appendChild(document.createElement('div'));
    saying.className = 'srlive tk-csay';
    saying.setAttribute('role', 'status');

    function recall(s, k){ try { var v = s().getItem(k); return v == null ? mem[k] || '' : v; } catch (x) { return mem[k] || ''; } }
    function store(s, k, v){ mem[k] = v; try { s().setItem(k, v); } catch (x) { /* 이 화면의 기억만 */ } }
    function loc(){ return window.localStorage; }
    function ses(){ return window.sessionStorage; }
    function narrow(){ return !!(small && small.matches); }
    function inApp(){ var c = document.documentElement && document.documentElement.classList; return !!(c && c.contains('wd-app')); }
    function buzz(){ if (window.esqFeel && window.esqFeel.buzz) window.esqFeel.buzz(); }
    function enter(el){ if (window.esqFeel && window.esqFeel.enter) window.esqFeel.enter(el); }
    function focus(el){ if (el && el.focus) try { el.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ } }
    function note(t){
      if (root.tkMenu && root.tkMenu.note) root.tkMenu.note({t: t}, {});
      else if (window.esqSwipe && window.esqSwipe.toast) window.esqSwipe.toast(t);
    }
    function state(){ return cd ? cd.state() : {on: false, s: 'off', err: '', lines: [], turns: []}; }
    function ours(st){ return st.on && String(st.iid) === iid; }
    /* 이 대화의 통화가 끝난 뒤에도 여기서 그릴 차례 — 마저 세는 말과, 방금 거둔 말(접힌 줄로 들어가기 전에 거뒀다고 보인다) */
    function rest(st){
      var now = Date.now();
      if (st.on || !st.ended || String(st.iid) !== iid) return [];
      return (st.turns || []).filter(function(t){ return WAITS[t.s] ? now - st.ended < GIVEUP_MS : (t.s === 'drop' || t.s === 'keep') && t.when > st.ended && now - t.when < STAY_MS; });
    }
    /* 사람이 만질 수 있는 차례 — 도는 통화는 모두, 끝난 통화는 남은 것만 */
    function mine(st){ return ours(st) ? st.turns || [] : rest(st); }
    function waiting(st){ return mine(st).filter(function(t){ return WAITS[t.s] || t.s === 'held'; }).pop() || null; }
    function byLine(st, n){ return mine(st).filter(function(t){ return t.line === n; })[0] || null; }
    function holdMs(){
      try { return JSON.parse(attr(q1(api.body, '.sc-frag'), 'data-sig')).hold * 1000 || 0; } catch (x) { return 5000; }
    }
    /* 답할 결정 카드가 화면에 있나 — 펴진 카드이거나 접힌 결정 띠다 */
    function cards(){ var b = q1(root, 'a.tk-dec'); return root.classList.contains('dc-on') || !!b && !b.hidden; }
    function usable(){ return !!cd && cd.can() && !!api.write(); }
    function put(el, k, v){ if (el && attr(el, k) !== v) el.setAttribute(k, v); }
    function write(el, t){ if (el && el.textContent !== t) el.textContent = t; }
    function hm(ms){ var d = new Date(ms); return '<time>' + ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2) + '</time>'; }

    /* ── 통화 줄 ── 뼈대는 꼴이 바뀔 때만 다시 짓는다. 상태마다 다시 지으면 초점이 빠지고 읽어 주는 낱말이 끊긴다.
       가운데 칸은 단추 하나(`.chush`)가 글 위를 덮는다. 듣는 동안은 「지금 보내기」, 대답 중에는 「대답 멈추기」이고 노드는 그대로다 */
    /* 꼴 — live 도는 통화, paused 사람이 이어야 하는 멎음, held 저절로 이어지는 멎음(음소거도 「이어 하기」도 없다), ear 이어폰이 끊겼다(음소거와 글로 쓰기 자리에 「스피커로」) */
    function frameOf(st){ return st.s !== 'paused' ? 'live' : !st.hold ? 'paused' : st.hold === 'ear' ? 'ear' : 'held'; }
    function build(kind){
      var had = row.contains(document.activeElement);
      frame = kind; spoke = '';
      row.innerHTML = (kind === 'ear' ? '<button type="button" class="btn cgo" data-cl="speaker">스피커로</button>' : '')
        + (kind !== 'live' ? '' : '<button type="button" class="cround" data-cl="mute" aria-pressed="false" aria-label="음소거" title="음소거 — Alt+M">' + icon('mic') + '</button>')
        + (kind === 'paused' || kind === 'ear' ? '' : '<button type="button" class="cround ctype" data-cl="type" aria-expanded="false" aria-label="글로 쓰기" title="글로 쓰기">' + icon('edit_note') + '</button>')
        + '<div class="cs"><span class="clv" aria-hidden="true"><i></i></span><span class="ct"><span class="cw"><span class="ci"></span><b></b><span class="cg"><span></span><span class="cn"></span></span></span><span class="cl"></span></span>'
        + '<span class="csend" aria-hidden="true">' + icon('send') + '<b>' + SEND + '</b></span><span class="sr" role="status"></span><button type="button" class="chush" data-cl="" hidden></button></div>'
        + (kind === 'paused' ? '<button type="button" class="btn cgo" data-cl="resume">이어 하기</button>' : '')
        + '<button type="button" class="cend" data-cl="end">' + icon('call_end') + '<span class="clab"></span></button>';
      if (had) focus(q1(row, '[data-cl=resume],[data-cl=speaker]') || row);
    }
    /* 상태 점은 이 칸의 것이어도 대화 면이 그린다(`marks`) — 움직이는 점은 화면에 하나이고, 기다리는 칸이 서 있는 동안은 여기다 */
    function lend(el, k){
      if (dotEl === el && dotK === k) return;
      dotEl = el; dotK = k;
      if (api.mark) api.mark(el, k);
    }
    function paint(st){
      var now = Date.now(), lv = cd ? cd.level() : 0, f, kind = frameOf(st), b, i, t;
      if (st.s !== 'listen' || st.muted) noise = {};
      f = face(st, {now: now, since: since, tap: tap, phone: narrow(), noise: hum(noise, lv, now)});
      if (frame !== kind) build(kind);
      put(row, 'data-s', f.k); put(row, 'data-e', f.e); put(row, 'data-tone', f.tone);
      if (f.w) put(row, 'data-w', f.w); else row.removeAttribute('data-w');
      if (f.h) put(row, 'data-h', f.h); else row.removeAttribute('data-h');
      q1(row, '.cs').style.setProperty('--lv', f.e && f.e !== 'none' ? lv.toFixed(3) : '0');
      i = q1(row, '.ci');
      t = f.mark ? 'mk' : f.icon;
      if (attr(i, 'data-i') !== t) { put(i, 'data-i', t); i.innerHTML = f.mark ? '<i class="mk" aria-hidden="true"></i>' : t ? icon(t) : ''; }
      lend(f.mark ? i.firstElementChild : null, f.mark || '');
      write(q1(row, '.cw>b'), f.word); write(q1(row, '.cl'), f.sub);
      write(q1(row, '.cg>span'), f.time || ''); write(q1(row, '.cn'), f.n ? ' · ' + f.n + '건' : '');
      if (spoke !== f.first) { spoke = f.first; write(q1(row, '[role=status]'), f.say); }
      write(q1(row, '.clab'), st.s === 'dial' ? '그만' : '끝내기');
      b = q1(row, '.chush'); t = f.k === 'listen' ? 'send' : f.k === 'speak' ? 'stop' : '';
      if (attr(b, 'data-cl') !== t || !turned) { put(b, 'data-cl', t); turned = now; }
      put(b, 'aria-label', t === 'send' ? SEND : t ? '대답하는 중 — 누르면 멎는다' : f.word); put(b, 'title', t === 'send' ? SEND + (narrow() ? '' : ' — Alt+Enter') : t ? '대답 멈추기 — Esc' : '');
      put(b, 'aria-disabled', String(!t));
      b.hidden = !t && b !== document.activeElement;          /* 초점을 쥔 칸은 뜻이 없는 동안에도 둔다 — 글쇠로 통화하는 사람이 차례마다 Tab 을 다시 안 누르게 */
      b = q1(row, '[data-cl=mute]');
      if (b) { put(b, 'aria-pressed', String(!!st.muted)); t = st.muted ? 'mic_off' : 'mic'; write(q1(b, '.msr'), t); if (window.wdCallBar && window.wdCallBar.mic) window.wdCallBar.mic(b, st); }
      put(q1(row, '[data-cl=type]'), 'aria-expanded', String(root.classList.contains('tk-ctype')));
    }
    /* 보이는 차례와 Tab 차례가 같게 — 폰은 작성 줄 아래, 데스크톱은 위 */
    function dockAt(){
      var a = document.activeElement, inside = row.contains(a), want = narrow() ? form.nextSibling : form;
      if (narrow() ? row.previousElementSibling === form : row.nextElementSibling === form) return;
      form.parentNode.insertBefore(row, want);
      if (inside) focus(a);
    }
    /* 고치는 판은 통화 줄 바로 위다. 폰은 접힌 작성 줄이 그 사이에 있으니 그 위에 둔다 */
    function panAt(){ var at = row.nextElementSibling === form ? row : form; if (pan && pan.nextElementSibling !== at) form.parentNode.insertBefore(pan, at); }

    /* ── 오류 줄 ── 닫은 것은 이 탭이 기억한다(화면을 옮겨도 맨 위 문서는 그 오류를 쥐고 있다) */
    function errs(st){
      var x = !st.on && st.err && String(st.iid) === iid ? trouble(st, {phone: narrow(), app: inApp(), linked: linked, voice: !!(root.tkVoice && root.tkRec && root.tkRec.usable && root.tkRec.usable())}) : null,
        k = x ? [iid, st.err, st.t0 || 0].join(':') : '';
      if (x && recall(ses, SHUT) === k) x = null;
      if (!x) { if (!bad.hidden) { bad.hidden = true; bad.textContent = ''; } root.classList.remove('tk-cbad'); errKey = ''; return; }
      if (errKey === k + x.name) return;
      errKey = k + x.name;
      bad.className = 'tk-cerr' + (x.quiet ? ' quiet' : '');
      bad.innerHTML = '<div class="g">' + icon(x.icon) + '<div><b>' + esc(x.b) + '</b><span>' + esc(x.s) + '</span></div></div><div class="acts"><button type="button" class="btn" data-cl="shut" data-key="' + esc(k)
        + '">닫기</button><button type="button" class="btn cgo" data-cl="' + x.act + '">' + esc(x.name) + '</button></div>';
      bad.hidden = false;
      root.classList.add('tk-cbad');
      enter(bad);
    }

    /* ── 도는 말 ── */
    function clock(){                                   /* 이 기기와 서버의 시계 차이 — `web/talkvoice.js` `clockGap` 과 같은 셈 */
      var n = attr(q1(api.body, '.sc-frag'), 'data-now'), d = Date.now() - n;
      if (!n || n === nowAt) return;
      nowAt = n;
      gap = gap === null || Math.abs(d - gap) > 2000 ? d : Math.min(gap, d);
    }
    function clear(){ Object.keys(nodes).forEach(function(k){ nodes[k].el.remove(); }); nodes = {}; keep = false; }
    function cfs(){ var o = {}; each(root.querySelectorAll('[data-cf]'), function(b){ o[attr(b, 'data-cf')] = 1; }); return o; }
    /* 내 말풍선의 뼈대 — 한 번 짓고 칸마다 바뀐 것만 고친다. 1초마다 통째로 지으면 누르던 손과 초점이 풀린다 */
    function shell(){
      var e = document.createElement('div');
      e.className = 'ln cln me turn';
      e.innerHTML = '<div class="sa-tb"><button type="button" class="say"></button><div class="next"><span class="ni"></span><span class="nxt"><span class="nx"></span><span class="ns" hidden></span></span>'
        + '<button type="button" class="nb" hidden></button></div></div>';
      return e;
    }
    function fill(n, t, st, on){
      var o = {now: Date.now(), on: on, muted: st.muted, answered: !on || st.s !== 'speak' && replied(st, t.line), cards: cards()}, v = turn(t, o), e = n.el, tb = e.firstElementChild, b = q1(e, '.say'), x = q1(e, '.nb'),
        open = !!opened[n.key], h = sayHtml(v, open), a = ACT[v.act], nx, a0, same;
      n.turn = t;
      cls(tb, 'open', open);
      if (n.s !== v.s) { if (n.s) tb.classList.remove('s-' + n.s); tb.classList.add('s-' + v.s); n.s = v.s; cls(tb, 'live', v.live); }
      if (n.h !== h) {
        same = n.rows; n.rows = JSON.stringify(v.rows);
        n.h = h; b.innerHTML = h;
        if (v.rows.length && same !== undefined && same !== n.rows) { nx = q1(b, '.mean'); if (nx) nx.classList.add('fresh'); }      /* 뜻이 서거나 고쳐졌다 */
      }
      put(b, 'data-ct', v.off ? '' : v.pen ? 'fix' : 'roll'); put(b, 'data-line', String(t.line));
      if (b.disabled !== v.off) b.disabled = v.off;
      if (v.pen || v.off) b.removeAttribute('aria-expanded'); else put(b, 'aria-expanded', String(open));
      put(b, 'title', v.off ? '' : v.pen ? '고치기' + (narrow() ? '' : ' — Alt+U') : '들린 말 모두 보기');
      nx = q1(e, '.next');
      if (n.tone !== v.tone) { nx.className = 'next' + (v.tone ? ' ' + v.tone : ''); n.tone = v.tone; }
      if (n.icon !== v.icon) { q1(e, '.ni').innerHTML = icon(v.icon); n.icon = v.icon; }
      h = esc(v.nx).replace('@', hm(t.when));
      if (n.nx !== h) { q1(e, '.nx').innerHTML = h; n.nx = h; }
      nx = q1(e, '.ns'); write(nx, v.ns); nx.hidden = !v.ns;
      if (n.act !== v.act) {
        a0 = document.activeElement === x;
        n.was = n.act; n.act = v.act; n.turned = Date.now();
        x.hidden = !a;
        put(x, 'data-cl', v.act); put(x, 'data-line', String(t.line));
        if (a) { x.innerHTML = '<span>' + a[0] + '</span>'; put(x, 'aria-label', a[1]); put(x, 'title', a[1] + (a[2] && !narrow() ? ' — ' + a[2] : '')); }
        else if (a0) focus(b);
      }
      /* 들린 말 칸은 뜻이 선 때의 줄 수를 지킨다 — 다시 들은 글로 바뀌어도 아래가 안 움직인다 */
      if (v.rows.length && !open) {
        nx = q1(b, '.rt');
        if (!lines2[n.key] && nx.offsetHeight) lines2[n.key] = Math.max(1, Math.round(nx.offsetHeight / parseFloat(getComputedStyle(nx).lineHeight)));
        if (lines2[n.key]) nx.style.setProperty('--rl', lines2[n.key]);
      }
    }
    /* 서버가 그린 말풍선에 이 화면의 기억을 다시 단다 — 1초 갱신이 노드를 갈면 펴 둔 것과 줄 수가 풀린다 */
    function dress(log){
      each(log.querySelectorAll('.ln.turn[data-k]'), function(e){
        var k = attr(e, 'data-k'), b = q1(e, '.say'), n, rt;
        if (e.__call || !b) return;
        if (lines2[k]) { rt = q1(b, '.rt'); if (rt) rt.style.setProperty('--rl', lines2[k]); }
        if (attr(b, 'data-ct') !== 'roll') return;
        cls(e.firstElementChild, 'open', !!opened[k]);
        put(b, 'aria-expanded', String(!!opened[k]));
        n = q1(b, '.raw>.msr'); write(n, opened[k] ? 'expand_less' : 'expand_more');
      });
    }
    /* 서버의 말풍선이 이 줄을 이어받는다 — 줄 수와 편 것과 초점이 따라간다 */
    function handOver(n, row){
      var k = attr(row, 'data-k'), a = document.activeElement, to;
      if (lines2[n.key]) lines2[k] = lines2[n.key];
      if (opened[n.key]) opened[k] = 1;
      if (n.turn && n.el.contains(a)) to = q1(row, a.classList.contains('nb') ? '.sa-one' : '.say');
      n.el.remove();
      if (to) focus(to);
    }
    function place(){
      var st = state(), on = ours(st), left = rest(st), log = q1(api.body, '.sc-log'), rows, want, at, fresh, i, l, n, h, before, after = null, live = {};
      if (log) dress(log);
      if (!on && !keep && !left.length) { if (root.classList.contains('tk-cpend')) root.classList.remove('tk-cpend'); if (!st.on) clear(); return; }
      if (!log) return;
      if (on) { had = cfs(); folded = false; }
      else if (!folded) {                               /* 끝난 통화의 접힌 줄이 왔다 — 이제 서버가 그린다 */
        fresh = cfs();
        folded = !had || Object.keys(fresh).some(function(k){ return !had[k]; });
      }
      if (!on && folded) {
        keep = false;
        /* 마저 세던 말이 기록에 정해졌다. 그 줄(`data-cw`)이 서 있는 동안만 이 화면이 대신 그린다 */
        if (left.length && !q1(log, '[data-cw]')) { cd.settle(); left = left.filter(function(t){ return !WAITS[t.s]; }); }
        if (!left.length) { clear(); root.classList.remove('tk-cpend'); return; }
      }
      cls(root, 'tk-cpend', !!left.length);
      clock();
      left.forEach(function(t){ live[t.line] = 1; });
      want = flow(st, on);
      if (folded && !on) want = want.filter(function(x){ return x.turn && live[x.turn.line]; });
      else want.unshift({key: 'start', at: st.t0, start: true});
      rows = Array.prototype.filter.call(log.children, function(n){ return !n.__call; });
      at = seats(rows.map(function(n){ var k = attr(n, 'data-k') || ''; return {at: +attr(n, 'data-at') || 0, mid: k.slice(0, 2) === 'm:' ? k.slice(2) : null}; }),
                 want.map(function(l){ return {at: l.at - (gap || 0), mid: l.mid}; }));
      want.forEach(function(l){ live[l.key] = 1; });
      Object.keys(nodes).forEach(function(k){ if (!live[k]) { nodes[k].el.remove(); delete nodes[k]; } });      /* 이어 한 말이 한 말풍선이 됐다 */
      /* 뒤에서부터 — 바로 뒤 이웃을 알아야 제자리인 줄을 안 건드린다(옮기면 고른 글과 「취소」의 초점이 풀린다) */
      for (i = want.length; i--;) {
        l = want[i]; n = nodes[l.key];
        if (at[i] < 0) {
          if (n) { handOver(n, rows.filter(function(r){ return attr(r, 'data-k') === 'm:' + l.mid; })[0]); delete nodes[l.key]; }
          continue;
        }
        if (!n) {
          n = nodes[l.key] = {el: l.turn ? shell() : document.createElement('div'), h: '', key: l.key};
          n.el.__call = true;
          if (!l.turn) n.el.className = l.start ? 'ln hist cstart' : 'ln cln';
        }
        if (!l.turn) {
          h = l.start ? icon('call') + '<div class="tx">통화 시작' + (cname ? ' · ' + esc(cname) : '') + '</div>' + hm(l.at) : said(l.line, on);
          if (n.h !== h) { n.h = h; n.el.innerHTML = h; }
        }
        before = after && after.at === at[i] ? after.el : rows[at[i]] || null;
        if (n.el.parentNode !== log || n.el.nextSibling !== before) log.insertBefore(n.el, before);
        if (l.turn) fill(n, l.turn, st, on);            /* 자리에 선 뒤에 — 들린 말의 줄 수를 잰다 */
        after = {at: at[i], el: n.el};
      }
      if (log) dress(log);
    }
    /* 남은 초와, 시간이 바꾸는 글 */
    function ticks(st){
      var on = ours(st), k;
      if (!on && keep === false && !rest(st).length) { place(); return; }
      for (k in nodes) if (nodes[k].turn) fill(nodes[k], nodes[k].turn, st, on);
    }
    function speak(st){
      mine(st).forEach(function(t){
        var a = told[t.line] || null, w;
        if (a && a.s === t.s && JSON.stringify(a.mean) === JSON.stringify(t.mean)) return;
        w = t.old ? '' : news(a, t); told[t.line] = t;      /* 다시 받은 줄은 이미 말한 것이다 */
        if (w) saying.textContent = saying.textContent === w ? w + ' ' : w;
      });
    }

    /* ── 고치는 판 ── 말풍선은 1초마다 다시 그려지므로 글 칸은 밖(통화 줄 바로 위)에 한 번 짓고, 글은 기기에도 남긴다(새로 읽거나 폰이 화면을 옮겨도 되살아난다).
       머리와 단추는 그 차례의 지금을 따라간다: 고치는 사이 말이 가 버렸으면 「바꿔 시작」 이 된다 */
    function draftKey(t, st){ return 'call-fix:' + iid + ':' + (st.t0 || 0) + ':' + t; }
    function K0(){ return window.wdKeep || null; }
    function area(){ return q1(pan, 'textarea'); }
    function touched(){ var a = fx && area(); return !!a && a.value !== fx.seed; }
    function fade(){ var r = q1(pan, '.fr'); if (r) cls(r, 'more', r.scrollHeight - r.scrollTop - r.clientHeight > 4); }
    function tellEdit(){ fx.at = Date.now(); cd.act('edit', {line: fx.line}); }
    function fixOpen(t, text, calm){
      var st = state(), end = !!(api.atEnd && api.atEnd()), a;
      if (!pan || !t) return;
      if (fx && fx.line === t.line) { focus(area()); return; }
      if (fx) fixShut(true);
      if (root.classList.contains('tk-ctype')) type();
      fx = {line: t.line, seed: seed(t), at: 0, kind: '', key: draftKey(t.line, st)};
      pan.innerHTML = '<div class="fh"><b></b><button type="button" class="btn" data-cl="fixx">닫기</button></div><div class="fr" tabindex="0"><b></b><span></span></div><textarea rows="3"></textarea>'
        + '<div class="fh"><span class="fm"></span><button type="button" class="btn cgo" data-cl="fixok"></button></div>';
      a = area();
      if (text == null && K0()) text = (K0().get(fx.key) || {}).v;
      a.value = text == null ? fx.seed : text;
      panAt();
      pan.hidden = false;
      if (window.wdBack) window.wdBack.panel(pan, function(){ fixShut(); });
      a.addEventListener('input', function(){
        var K = K0();
        if (!fx) return;
        if (K) { if (touched()) K.set(fx.key, a.value); else K.del(fx.key); }
        if (Date.now() - fx.at > TELL_MS) tellEdit();
      });
      q1(pan, '.fr').addEventListener('scroll', fade);
      tellEdit();
      if (fixSync(st) === false) return;
      enter(pan);
      if (!calm) { focus(a); a.setSelectionRange(a.value.length, a.value.length); }
      fade();
      seen(t, end);
    }
    /* 고치는 말의 말풍선이 판에 밀려 안 보이지 않게 — 말풍선을 누른 손이 흐름을 맨 아래에서 풀어 둔다. 맨 아래를 보고 있었으면 다시 붙들고, 아니면 다음 줄이 보이는 끝에 오게 굴린다 */
    function seen(t, end){
      var n = nodes['t' + t.line] ? nodes['t' + t.line].el : bubble(t.mid), sc = api.body, v, b;
      if (end) api.toEnd();
      if (!n || !sc) return;
      v = sc.getBoundingClientRect(); b = n.getBoundingClientRect();
      if (b.bottom > v.bottom || b.bottom < v.top + 44) sc.scrollTop += b.bottom - v.bottom;
    }
    /* 판을 걷는다. `quiet` 면 서버에 안 알리고 초점도 안 돌린다(그 말이 이미 정해졌다). `stash` 면 치던 글을 기기에 둔다 */
    function fixShut(quiet, stash){
      var o = fx, K = K0(), n;
      if (!o) return;
      fx = null;
      if (stash) laid[o.key] = 1; else if (K) K.del(o.key);
      n = pan.contains(document.activeElement);
      pan.hidden = true; pan.textContent = '';
      if (window.wdBack) window.wdBack.panel(pan, function(){});
      if (quiet) { if (n) focus(row.hidden ? narrow() ? null : api.write() : row); return; }
      cd.act('shut', {line: o.line});
      n = nodes['t' + o.line] ? nodes['t' + o.line].el : bubble(o.mid);
      focus(n && q1(n, '.say'));
    }
    function bubble(mid){ return mid ? Array.prototype.filter.call(root.querySelectorAll('.ln.mine[data-mid]'), function(r){ return attr(r, 'data-mid') === mid; })[0] || null : null; }
    /* 고치던 글을 글 칸으로 — 통화가 이미 없어 맡길 데가 없다. 친 글은 버리지 않는다 */
    function rescue(text){
      fixShut(true);
      if (text && api.append) { api.append(text); note('통화가 끝나 글 칸으로 옮겼다'); }
      if (api.refresh) api.refresh();
    }
    function fixSync(st){
      var t, a, K = K0(), next, k, f, ms = holdMs();
      if (!pan) return;
      if (!fx) {
        /* 새로 읽었거나 폰이 화면을 옮겼다 — 고치던 글이 남은 말의 판을 다시 편다 */
        t = K && mine(st).filter(function(x){ return (x.s === 'fixing' || x.s === 'held') && !laid[draftKey(x.line, st)] && K.get(draftKey(x.line, st)); }).pop();
        if (t) fixOpen(t, K.get(draftKey(t.line, st)).v, true);
        return;
      }
      a = area();
      t = (ours(st) ? st.turns : String(st.iid) === iid ? st.turns || [] : []).filter(function(x){ return x.line === fx.line || x.lines.indexOf(fx.line) >= 0; })[0];
      if (!t) { if (touched()) rescue(a.value); else fixShut(true); return false; }      /* 다른 기기가 통화를 이어받았거나 새 통화를 걸었다 */
      if (t.s === 'drop' || t.s === 'keep' || t.s === 'cancel') { fixShut(true); return false; }
      if (t.s === 'swap') {                             /* 판을 연 채 다시 말했다 — 치던 글은 새 말풍선에 붙어 남고, 손을 안 댔으면 판이 비킨다 */
        if (!touched()) { fixShut(true); return false; }
        next = byLine(st, t.of) || waiting(st);
        if (!next || next.line <= t.line || !WAITS[next.s] && next.s !== 'held') {      /* 이어받은 말의 줄이 뒤따라온다 — 그때까지 글을 쥔다 */
          if (ours(st)) return;
          rescue(a.value); return false;
        }
        k = draftKey(next.line, st);
        if (K) { K.set(k, a.value); K.del(fx.key); }
        fx.line = next.line; fx.key = k; fx.seed = seed(next); t = next;
        tellEdit();
      }
      if (t.s === 'over' || !ours(st) && !WAITS[t.s] && t.s !== 'fail') { if (touched()) rescue(a.value); else fixShut(true); return false; }
      fx.line = t.line; fx.mid = t.mid;
      k = fixKind(t); f = FIX[k];
      if (!touched() && seed(t) !== fx.seed) { fx.seed = seed(t); a.value = fx.seed; }      /* 손을 안 댄 칸만 고친 뜻으로 바뀐다 */
      if (fx.kind !== k) { fx.kind = k; put(pan, 'aria-label', f[0]); put(a, 'aria-label', f[0]); write(q1(pan, '.fh b'), f[0]); write(q1(pan, '[data-cl=fixok]'), f[2]); q1(pan, '.fr').hidden = !f[3]; }
      f = f[1].replace('#', ms ? ms / 1000 + '초를 ' : '');
      write(q1(pan, '.fm'), k === 'wait' && (st.muted || !ours(st)) ? f.replace(/^[^.]*\. /, '') : f);
      write(q1(pan, '.fr b'), t.exact ? '다시 들은 말' : '들린 말');
      if (q1(pan, '.fr span').textContent !== ' ' + t.heard) { write(q1(pan, '.fr span'), ' ' + t.heard); fade(); }
    }
    function fixOk(){
      var a = area(), text = a.value.split('\n').map(function(x){ return x.trim(); }).filter(Boolean).join('\n'), o = fx, b = q1(pan, '[data-cl=fixok]');
      if (!text) { focus(a); return; }
      if (b.disabled) return;
      b.disabled = true; buzz();
      cd.act('write', {line: o.line, text: text}).then(function(d){
        if (fx !== o) return;
        b.disabled = false;
        if (d.ok) fixShut(true);
        else if (d.gone || !state().on) rescue(text);
        else note(d.why || '시작하지 못했다. 다시 누른다');
      });
    }

    /* ── 상태가 바뀔 때마다 ── */
    function draw(st){
      var on = ours(st);
      if (root.isConnected === false) return;
      if (st.s !== was) { was = st.s; since = Date.now(); }
      if (on && st.s !== 'dial') linked = true;
      btn.hidden = !usable() || on;
      if (on !== root.classList.contains('tk-oncall')) {
        cls(root, 'tk-oncall', on);
        if (on) {
          clear(); had = cfs(); keep = folded = false; opened = {}; lines2 = {}; told = {}; openAt = Date.now();
          if (st.s === 'dial') linked = false;
          dockAt(); frame = ''; turned = 0; row.hidden = false;
          paint(st); enter(row);
          ruleFor = null;
          setTimeout(function(){ if (!row.hidden && !row.contains(document.activeElement) && !rule.contains(document.activeElement)) focus(row); }, 0);
        } else {
          var a = document.activeElement, mine = !a || a === document.body || row.contains(a);
          root.classList.remove('tk-ctype');
          lend(null, ''); row.hidden = true; row.textContent = ''; rule.hidden = true;
          eat = Date.now() + GUARD_MS;                  /* 끝내기 자리에 둥근 보내기가 선다 — 거듭 누른 것이 쓰던 글을 보내지 않게 */
          keep = st.lines.some(function(l){ return l.text; }); folded = false;
          if (!keep) clear();
          panAt();
          if (mine) focus(narrow() ? q1(root, '.tk-plus') : api.write());
          if (api.refresh) api.refresh();
        }
      }
      if (on) {
        paint(st);
        rules(st);
        if (!rule.hidden && st.lines.some(function(l){ return l.who === 'me' && l.text; })) ruled();      /* 말을 시작했다 — 규칙은 할 일을 했다 */
      }
      errs(st);
      place();
      if (on || rest(st).length) speak(st);
      fixSync(st);
      clocks(st, on);
    }
    /* 시간과 소리 칸. 다른 이슈의 통화가 도는 동안에는 이 대화의 녹음을 본다 — 마이크 하나를 한 곳만 쓴다(판단 29) */
    function clocks(st, on){
      if (!st.on && !rest(st).length) { clearInterval(tick); tick = 0; hush = false; return; }
      if (!tick) tick = setInterval(beat, TICK_MS);
    }
    function beat(){
      var st, rec;
      if (root.isConnected === false) { leave(); return; }
      st = state();
      if (ours(st)) { paint(st); ticks(st); return; }
      if (!st.on) { ticks(st); clocks(st, false); return; }
      rec = !!(root.tkRec && root.tkRec.state && root.tkRec.state.cur);
      if (rec && !hush && !st.muted) { hush = true; cd.mute(true); }
      else if (!rec && hush) { hush = false; cd.mute(false); }
    }
    /* 처음 한 번 — 앱이 쥔 통화는 다섯째와 여섯째 줄이 다르고, 이미 닫은 폰에도 한 번 더 선다. 앱의 답을 기다리는 동안에는 어느 쪽인지 몰라 안 세운다 */
    function rules(st){
      var app = !!st.app;
      if (st.asking || app === ruleFor) return;
      ruleFor = app;
      cls(rule, 'app', app);
      rule.hidden = !!recall(loc, app ? RULE_APP : RULE);
    }
    function ruled(){ store(loc, RULE, '1'); if (ruleFor) store(loc, RULE_APP, '1'); rule.hidden = true; }

    /* ── 걸고 끝내기 ── */
    function start(take){
      var rec = root.tkRec, D = window.wdCallDial;
      if (!usable()) return;
      if (D && D.ask && D.ask('issue', null, function(){ begin(take); })) return;     /* 아이디어 통화 중이다 — 말없이 끊지 않는다(이슈 #20896) */
      begin(take);
    }
    function begin(take){
      var F = window.wdTalkFocus, rec = root.tkRec;
      if (rec && rec.busy && rec.busy()) return;                                    /* 녹음 줄이 서 있으면 까닭을 말하고, 음성 대화는 자리를 내준다 */
      if (F && F.on && F.on() && F.leave) F.leave('out');                           /* 집중 보기는 바닥 칸을 걷는다 */
      if (rec && rec.others) rec.others();
      if (root.tkVoice && root.tkVoice.shut) root.tkVoice.shut();
      store(ses, SHUT, '');
      buzz();
      cd.start(iid, '#' + iid, !!take, {miss: attr(root, 'data-cmiss') || '', hold: holdMs(), card: card()});
    }
    /* 앱의 알림에 설 것 — 누구와, 무엇으로, 누르면 어디로 */
    function card(){
      return {kind: attr(root, 'data-role') ? 'sec' : 'issue', who: cname, title: attr(root, 'data-ctitle') || '', path: (window.WD_BASE || '') + '/issues/' + iid + '/talk'};
    }
    function toggle(){
      if (!cd) return;
      if (ours(state())) { buzz(); cd.end(); } else start(false);
    }
    function type(){
      var on = !root.classList.contains('tk-ctype');
      if (on && fx) fixShut(false, true);               /* 판과 작성 줄은 같은 자리를 쓴다. 치던 글은 그 말의 판을 다시 열 때 돌아온다 */
      cls(root, 'tk-ctype', on);
      put(q1(row, '[data-cl=type]'), 'aria-expanded', String(on));
      if (on) focus(api.write());
    }
    function halt(mid, late){ if (mid && root.tkSent && root.tkSent.stop) root.tkSent.stop(mid, late); }
    /* 거두기 — 누른 사이 이미 맡겨졌으면 그 글을 멈춘다. 어느 쪽이든 이 말을 안 하게 하는 단추다 */
    function drop(n){
      buzz();
      cd.act('drop', {line: n}).then(function(d){
        if (d.ok) return;
        var t = (state().turns || []).filter(function(x){ return x.line === n; })[0];
        if (t && t.s === 'sent' && t.mid) halt(t.mid, true);
        else if (d.gone || !state().on) { cd.settle(); place(); if (api.refresh) api.refresh(); }
        else if (d.why) note(d.why);
      });
    }
    function give(n){
      var t = byLine(state(), n);
      buzz();
      cd.act('give', {line: n}).then(function(d){
        if (d.ok) return;
        if (t && (d.gone || !state().on)) rescue(words(t).join('\n') || t.heard); else if (d.why) note(d.why);
      });
    }
    /* 말풍선 누르기 — 고칠 것이 있으면 판, 아니면 들린 말 펴기. 끝난 통화에서 맡긴 글은 보낸 글의 「다시 쓰기」 가 고친다 */
    function say(b){
      var e = b.closest('.ln.turn'), mid = attr(e, 'data-mid'), st = state(), k, t;
      if (attr(b, 'data-ct') === 'fix') {
        t = mid ? mine(st).filter(function(x){ return x.mid === mid; })[0] : byLine(st, +attr(b, 'data-line'));
        if (t) fixOpen(t); else if (mid) again(mid);
        return;
      }
      k = attr(e, 'data-k') || 't' + attr(b, 'data-line');
      if (opened[k]) delete opened[k]; else opened[k] = 1;
      place();
    }
    /* 보낸 글의 다시 쓰기 — 통화 중 폰의 글 칸은 접혀 있어 먼저 편다 */
    function again(mid){
      if (ours(state()) && narrow() && !root.classList.contains('tk-ctype')) type();
      if (root.tkSent && root.tkSent.again) root.tkSent.again(mid);
    }
    /* Alt+U — 마지막 말. 고칠 것이 없으면(끝난 일, 거둔 말) null */
    function latest(st){
      var t = mine(st).filter(function(x){ return x.s !== 'cancel'; }).pop(), r;
      if (!t || LIVE[t.s] || !canFix(t, ours(st))) return null;
      r = t.mid ? bubble(t.mid) : null;
      return r && !q1(r, '[data-ct=fix]') ? null : t;
    }
    function press(a, b){
      var t;
      if (a === 'end') { buzz(); cd.end(); }
      else if (a === 'mute') { if (state().s === 'paused' && state().hold) return; buzz(); cd.mute(!state().muted); }
      else if (a === 'speaker') { buzz(); cd.pick('speaker'); }
      else if (a === 'stop') cd.act('stop');
      else if (a === 'send') { if (state().s === 'listen' && !state().muted) { buzz(); cd.act('send'); } }
      else if (a === 'drop') drop(+attr(b, 'data-line'));
      else if (a === 'give' || a === 'resend') give(+attr(b, 'data-line'));
      else if (a === 'halt') { t = byLine(state(), +attr(b, 'data-line')); if (t) { buzz(); halt(t.mid); } }
      else if (a === 'fixx') fixShut();
      else if (a === 'fixok') fixOk();
      else if (a === 'resume') cd.start(state().iid, state().label, false);         /* 사람의 누름 안에서만 소리를 다시 연다 */
      else if (a === 'type') type();
      else if (a === 'rule') { ruled(); focus(row); }
      else if (a === 'shut') { store(ses, SHUT, attr(b, 'data-key')); errs(state()); focus(narrow() ? btn : api.write()); }
      else if (a === 'again') start(false);
      else if (a === 'take') start(true);
      else if (a === 'voice') { store(ses, SHUT, [iid, state().err, state().t0 || 0].join(':')); errs(state()); if (root.tkVoice) root.tkVoice.toggle(); }
    }

    root.addEventListener('click', function(e){
      var t = e.target && e.target.closest ? e.target : null, b;
      if (!t) return;
      if (e.detail && Date.now() < eat && t.closest('form.sc-form')) { e.preventDefault(); e.stopPropagation(); return; }
      if (ours(state()) && t.closest('[data-act=vtalk],[data-act=voice]')) { e.preventDefault(); e.stopPropagation(); note('통화 중이다. 끝낸 뒤에 쓸 수 있다'); return; }
      /* 통화 중의 「다시 쓰기」 — 이 통화에서 맡긴 말이면 글 칸이 아니라 「맡긴 말 바꾸기」 판이다 */
      b = ours(state()) ? t.closest('.ln.mine .sa-menu [data-sa=again]') : null;
      if (b) {
        var mid = attr(b.closest('.ln.mine'), 'data-mid'), own = mine(state()).filter(function(x){ return x.mid === mid && x.s === 'sent'; })[0];
        if (own) { e.preventDefault(); e.stopImmediatePropagation(); if (root.tkSent && root.tkSent.shut) root.tkSent.shut(false); fixOpen(own); return; }
        if (narrow() && !root.classList.contains('tk-ctype')) type();
        return;
      }
      b = t.closest('[data-ct]');
      if (b) { if (attr(b, 'data-ct')) { e.preventDefault(); e.stopPropagation(); say(b); } return; }
      b = t.closest('[data-act=call],[data-cl]');
      if (!b) return;
      e.preventDefault(); e.stopPropagation();
      if (attr(b, 'data-act') === 'call') { start(false); return; }
      if (e.detail && row.contains(b) && Date.now() - openAt < GUARD_MS) return;    /* 통화 단추를 거듭 누른 것이 「그만」이 되지 않게 */
      if (b.classList.contains('chush') && Date.now() - turned < GUARD_MS) return;      /* 두 번 누른 「보내기」가 「대답 멈추기」가 되지 않게 — 글쇠도 같다 */
      /* 두 번 누른 「시작」 이 그 자리에 선 「취소」 나 「멈춤」 이 되지 않게 */
      if (b.classList.contains('nb')) { t = nodes['t' + attr(b, 'data-line')]; if (t && (t.was === 'give' || t.was === 'resend') && Date.now() - t.turned < GUARD_MS) return; }
      if (cd) press(attr(b, 'data-cl'), b);
    }, true);

    document.addEventListener('keydown', function(e){
      if (!cd || e.isComposing || e.keyCode === 229 || e.defaultPrevented || root.isConnected === false) return;
      var st = state(), on = ours(st), w = waiting(st), l = e.altKey ? latest(st) : null, K = window._kb0,
        a = keyOf(e, on, on && st.s === 'speak', {drop: !!w, fix: !!l || !!fx, pan: fx ? pan.contains(e.target) ? 'in' : 'out' : ''});
      if (e.repeat && e.key === 'Enter' && e.target && e.target.closest && e.target.closest('.chush')) { e.preventDefault(); return; }      /* 눌린 채인 Enter 는 누름을 되풀이한다 */
      if (!a || (a === 'toggle' && !on && !usable())) return;
      if (document.querySelector('dialog[open]')) return;
      if ((a === 'stop' || a === 'fixx' && !pan.contains(e.target)) && ((K && K.layered && K.layered()) || (e.target && e.target.closest && e.target.closest('[role=menu]')))) return;
      e.preventDefault(); e.stopImmediatePropagation();
      if (e.repeat) return;
      if (a === 'toggle') toggle();
      else if (a === 'drop') drop(w.line);
      else if (a === 'fix') { if (fx) focus(area()); else fixOpen(l); }
      else if (a === 'voice') note('통화 중이다. 끝낸 뒤에 쓸 수 있다');
      else press(a);
    }, true);

    if (cname) row.setAttribute('aria-label', attr(row, 'aria-label') + ' · ' + cname);
    if (small && small.addEventListener) small.addEventListener('change', function(){ if (!row.hidden) dockAt(); panAt(); });
    window.addEventListener('resize', function(){ lines2 = {}; });      /* 폭이 바뀌면 들린 말의 줄 수를 다시 잰다 */
    root.addEventListener('tk:frag', function(){ btn.hidden = !usable() || ours(state()); });      /* 글 칸이 잠기거나 풀렸다 */

    /* 대화 면은 맨 위 문서의 통화 스크립트보다 먼저 도는 문서가 있다(`ui.page` 는 본문 뒤에 싣는다) — 다 읽은 뒤에 찾는다 */
    function join(){ if (cd) return; cd = window.WDCallTop ? window.WDCallTop() : null; if (cd) { cd.on(draw); draw(cd.state()); } }
    function leave(){ clearInterval(tick); tick = 0; if (cd) { if (hush) cd.mute(false); cd.off(draw); } hush = false; cd = null; }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', join); else join();
    window.addEventListener('pagehide', leave);
    window.addEventListener('pageshow', function(e){ if (e.persisted) join(); });
    root.tkCall = {on: function(){ return ours(state()); }, toggle: toggle, place: place};
  }

  function bind(root){
    if (!root || root.tkCall) return;
    root.tkCall = {};
    folds(root);
    if (attr(root, 'data-call') === '1' && root.scApi) live(root);
  }
  if (typeof document !== 'undefined' && document.getElementById) bind(document.getElementById('sessionchat'));
})();
