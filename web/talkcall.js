/* 대화 면의 통화(이슈 #20871) — 걸고 끝내는 단추, 폰의 통화 줄과 데스크톱의 상태 줄, 도는 통화의 말, 오류 줄, 처음 한 번 규칙, 지난 통화 펴고 접기.
   통화를 쥔 것은 맨 위 문서의 `wdCall`(`web/call.js`)이고 여기는 그 상태를 그리기만 한다. 글과 꼴의 정본은 specs/2026-12-31-voice-call-20871-mockups/decisions.md,
   가운데 칸(들었는지와 「지금 보내기」)은 그 옆 heard/decisions.md.

   앞은 DOM 없는 판단이다(`window.WDTalkCall`, 시험: tests/test_talkcall_js.py). 뒤는 묶기 — `root.tkCall = {on, toggle, place}`. `place` 는 `web/sessionchat.js` 의
   `paint` 가 조각을 합친 바로 뒤에 부른다: 도는 말은 서버 조각에 없어 합치기가 지우므로, 굴린 자리를 재기 전에 제자리에 다시 끼운다. */
(function(){
  var GUARD_MS = 400, TICK_MS = 120, RULE = 'talk:crule', SHUT = 'talk:cshut';
  /* 가운데 칸의 때(ms) — 소음이라고 말하기까지, 그 사이의 틈으로 봐 줄 만큼, 글이 안 나온다고 말하기까지, 「못 들었다」가 서 있기와 다시 말할 때 비키기까지, 「아직 말이 없다」 */
  var HUM = 0.2, HUM_MS = 1500, DIP_MS = 400, STUCK_MS = 4000, MISS_MS = 4000, YIELD_MS = 1500, NOSAY_MS = 2000, SEND = '지금 보내기';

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

  /* 통화 줄에 보일 것 {k 상태, e 듣는 동안의 꼴, icon, word, sub, tone, say 읽어 줄 낱말} — `o` = {now, since 지금 상태가 된 때, tap 눌러야 멎나, noise 소음이 이어지나, phone} */
  var WORDS = {dial: ['call', '거는 중'], listen: ['', '듣는 중'], think: ['progress_activity', '생각하는 중'], speak: ['volume_up', '대답하는 중'],
    mute: ['mic_off', '음소거', 'warn'], relink: ['sync', '다시 잇는 중', 'bad'], paused: ['pause_circle', '통화가 멎었다', 'warn']};
  function face(st, o){
    var k = st.muted && (st.s === 'listen' || st.s === 'think') ? 'mute' : st.s, w = WORDS[k] || WORDS.listen, gone = mmss(o.now - (o.since || o.now)),
      task = st.n_hand ? ' · 맡긴 일 ' + st.n_hand : '', e = k === 'listen' ? ear(st, o) : '', x = EARS[e], miss = e.slice(0, 4) === 'miss';
    if (x) return {k: k, e: e, icon: miss ? 'warning' : '', word: x[0], tone: miss ? 'warn' : '', say: miss ? x[0] : w[1],
      sub: !x[1] || !o.phone && x[1] === EARS.voice[1] ? mmss(o.now - (st.t0 || o.now)) + task : x[1]};
    return {k: k, e: '', icon: w[0], word: w[1], tone: w[2] || '', say: w[1],
      sub: k === 'dial' ? '세션 현황을 읽는다' : k === 'speak' ? (st.muted || o.tap ? '누르면 멎는다' : '말하거나 누르면 멎는다') : k === 'mute' ? '내 말이 안 들린다'
        : k === 'relink' ? gone + '째 · 맡긴 일은 계속' : k === 'paused' ? (st.by === 'hidden' ? '화면이 가려져서 · ' : st.by === 'sound' ? '새로 고쳐서 · ' : '') + gone + '째' + task : mmss(o.now - (st.t0 || o.now)) + task};
  }

  /* 오류 줄 {icon, quiet, b, s, act, name} — `o` = {phone, app 관제소 앱 안인가, linked 이어진 적이 있나(모르면 null), voice 음성 대화로 물러설 수 있나} */
  function trouble(st, o){
    var why = dot(st.why), x = st.other || {}, here = o.phone ? '이 폰으로 옮기기' : '이 컴퓨터로 옮기기';
    if (st.err === 'mic') return {icon: 'mic_off', quiet: false, b: '마이크가 막혀 있다', act: 'again', name: '다시 걸기',
      s: why || (o.app ? '폰 설정의 관제소 앱 권한에서 마이크를 허용하면 바로 걸 수 있다' : '주소 줄 왼쪽 사이트 정보에서 마이크를 허용하면 바로 걸 수 있다')};
    if (st.err === 'lost') return {icon: 'cloud_off', quiet: false, b: '통화가 끊겼다', act: 'again', name: '다시 걸기',
      s: (why || (o.linked === false ? '관제소에 닿지 못했다.' : '30초 동안 다시 잇지 못했다.')) + (st.n_hand ? ' 맡긴 일 ' + st.n_hand + '건은 계속된다' : '')};
    if (st.err === 'engine') return {icon: 'warning', quiet: true, b: '지금은 통화를 받을 수 없다', act: o.voice ? 'voice' : 'again', name: o.voice ? '음성 대화로' : '다시 걸기',
      s: (why || '받아쓰기와 목소리를 못 불러왔다.') + (o.voice ? ' 차례로 주고받는 음성 대화는 된다' : '')};
    if (st.err === 'busy') return {icon: 'computer', quiet: true, b: (x.device || '다른 기기') + '에서 통화 중이다', act: 'take', name: here,
      s: [x.secs != null ? mmss(x.secs * 1000) + '째' : '', x.iid ? '#' + x.iid : ''].filter(Boolean).join(' · ') || why};
    if (st.err === 'other') return {icon: 'computer', quiet: true, b: '다른 기기로 옮겼다', act: 'take', name: here, s: why || '통화는 그 기기에서 이어진다'};
    return null;
  }

  /* 오간 말 한 줄 — `talkview._call_line` 과 같은 꼴이다. `on` 은 통화가 도나(끝난 통화에는 취소가 없고 뒷말을 가르지 않는다), `hm` 은 때를 적는 함수 */
  function said(l, on, hm){
    var at = hm(l.at), h = l.hand, text = String(l.text || ''), n, cut;
    if (l.who === 'me') {
      return '<div class="b"><span class="tx">' + esc(text) + '</span><div class="tail">'
        + (!l.done && on ? '받아쓰는 중'
          : h === 'hold' && on ? icon('outbox') + '곧 세션에 맡긴다<button type="button" class="cdrop" data-cl="drop" data-line="' + esc(l.line) + '">취소</button>'
          : h === 'sent' ? icon('outbox') + '세션에 맡겼다 · ' + at
          : h === 'dropped' ? '취소함 · ' + at
          : h === 'failed' || h === 'hold' ? icon('outbox') + esc(l.why || '세션에 못 맡겼다') + ' · ' + at : at) + '</div></div>';
    }
    cut = l.upto != null;
    n = cut ? l.upto : on && l.said != null ? l.said : text.length;
    return icon('call') + '<div class="tx"><span class="sr">통화 답 </span>' + esc(text.slice(0, n)) + (n < text.length ? '<span class="rest">' + esc(text.slice(n)) + '</span>' : '')
      + (cut && n < text.length ? '<span class="cut">' + (n ? '여기까지 말하고 멎었다' : '말하기 전에 멎었다') + '</span>' : '') + '</div>';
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

  /* 글쇠 — 'toggle'(Alt+Shift+C) · 'mute'(통화 중 Alt+M) · 'send'(통화 중 Alt+Enter) · 'stop'(대답 중 Esc) · 'voice'(통화 중의 녹음 키) · '' */
  function keyOf(e, on, speaking){
    if (e.ctrlKey || e.metaKey) return '';
    var c = e.code;                                      /* 물리 자리로 읽는다 — 한글 자판에서는 `key` 가 다르다 */
    if (e.altKey && e.shiftKey && c === 'KeyC') return 'toggle';
    if (on && e.altKey && !e.shiftKey && c === 'KeyM') return 'mute';
    if (on && e.altKey && !e.shiftKey && (c === 'Enter' || c === 'NumpadEnter')) return 'send';
    if (on && e.altKey && c === 'KeyV') return 'voice';
    if (on && speaking && !e.altKey && !e.shiftKey && e.key === 'Escape') return 'stop';
    return '';
  }

  window.WDTalkCall = {mmss: mmss, face: face, hum: hum, trouble: trouble, said: said, seats: seats, keyOf: keyOf};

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
    var api = root.scApi, iid = attr(root, 'data-iid'), row = q1(root, '.tk-call'), bad = q1(root, '.tk-cerr'), rule = q1(root, '.tk-crule'), form = q1(root, 'form.sc-form'),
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
       `keep` 끝났지만 아직 접힌 줄이 안 와 남겨 둔 말, `hush` 다른 대화의 녹음이 끈 소리, `noise` 이어지는 소리의 기억(`hum`), `turned` 가운데 칸의 뜻이 바뀐 때 */
    var cd = null, was = 'off', since = 0, linked = null, nodes = {}, had = null, keep = false, hush = false, openAt = 0, eat = 0, tick = 0, noise = {}, turned = 0, frame = '', errKey = '', gap = null, nowAt = '', mem = {};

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
    function state(){ return cd ? cd.state() : {on: false, s: 'off', err: '', lines: []}; }
    function ours(st){ return st.on && String(st.iid) === iid; }
    function usable(){ return !!cd && cd.can() && !!api.write(); }
    function put(el, k, v){ if (el && attr(el, k) !== v) el.setAttribute(k, v); }
    function write(el, t){ if (el && el.textContent !== t) el.textContent = t; }
    function hm(ms){ var d = new Date(ms); return '<time>' + ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2) + '</time>'; }

    /* ── 통화 줄 ── 뼈대는 꼴이 바뀔 때만 다시 짓는다. 상태마다 다시 지으면 초점이 빠지고 읽어 주는 낱말이 끊긴다.
       가운데 칸은 단추 하나(`.chush`)가 글 위를 덮는다. 듣는 동안은 「지금 보내기」, 대답 중에는 「대답 멈추기」이고 노드는 그대로다 */
    function build(kind){
      var had = row.contains(document.activeElement);
      frame = kind;
      row.innerHTML = (kind === 'paused' ? '' : '<button type="button" class="cround" data-cl="mute" aria-pressed="false" aria-label="음소거" title="음소거 — Alt+M">' + icon('mic') + '</button>'
          + '<button type="button" class="cround ctype" data-cl="type" aria-expanded="false" aria-label="글로 쓰기" title="글로 쓰기">' + icon('edit_note') + '</button>')
        + '<div class="cs"><span class="clv" aria-hidden="true"><i></i></span><span class="ct"><span class="cw"><span class="ci"></span><b></b></span><span class="cl"></span></span>'
        + '<span class="csend" aria-hidden="true">' + icon('send') + '<b>' + SEND + '</b></span><span class="sr" role="status"></span><button type="button" class="chush" data-cl="" hidden></button></div>'
        + (kind === 'paused' ? '<button type="button" class="btn cgo" data-cl="resume">이어 하기</button>' : '')
        + '<button type="button" class="cend" data-cl="end">' + icon('call_end') + '<span class="clab"></span></button>';
      if (had) focus(kind === 'paused' ? q1(row, '[data-cl=resume]') : row);
    }
    function paint(st){
      var now = Date.now(), lv = cd ? cd.level() : 0, f, kind = st.s === 'paused' ? 'paused' : 'live', b, i, t;
      if (st.s !== 'listen' || st.muted) noise = {};
      f = face(st, {now: now, since: since, tap: tap, phone: narrow(), noise: hum(noise, lv, now)});
      if (frame !== kind) build(kind);
      put(row, 'data-s', f.k); put(row, 'data-e', f.e); put(row, 'data-tone', f.tone);
      q1(row, '.cs').style.setProperty('--lv', f.e && f.e !== 'none' ? lv.toFixed(3) : '0');
      i = q1(row, '.ci');
      if (attr(i, 'data-i') !== f.icon) { put(i, 'data-i', f.icon); i.innerHTML = f.icon ? icon(f.icon) : ''; }
      write(q1(row, '.cw>b'), f.word); write(q1(row, '.cl'), f.sub); write(q1(row, '[role=status]'), f.say);
      write(q1(row, '.clab'), st.s === 'dial' ? '그만' : '끝내기');
      b = q1(row, '.chush'); t = f.k === 'listen' ? 'send' : f.k === 'speak' ? 'stop' : '';
      if (attr(b, 'data-cl') !== t || !turned) { put(b, 'data-cl', t); turned = now; }
      put(b, 'aria-label', t === 'send' ? SEND : t ? '대답하는 중 — 누르면 멎는다' : f.word); put(b, 'title', t === 'send' ? SEND + (narrow() ? '' : ' — Alt+Enter') : t ? '대답 멈추기 — Esc' : '');
      put(b, 'aria-disabled', String(!t));
      b.hidden = !t && b !== document.activeElement;          /* 초점을 쥔 칸은 뜻이 없는 동안에도 둔다 — 글쇠로 통화하는 사람이 차례마다 Tab 을 다시 안 누르게 */
      b = q1(row, '[data-cl=mute]');
      if (b) { put(b, 'aria-pressed', String(!!st.muted)); t = st.muted ? 'mic_off' : 'mic'; write(q1(b, '.msr'), t); }
      put(q1(row, '[data-cl=type]'), 'aria-expanded', String(root.classList.contains('tk-ctype')));
    }
    /* 보이는 차례와 Tab 차례가 같게 — 폰은 작성 줄 아래, 데스크톱은 위 */
    function dockAt(){
      var a = document.activeElement, inside = row.contains(a), want = narrow() ? form.nextSibling : form;
      if (narrow() ? row.previousElementSibling === form : row.nextElementSibling === form) return;
      form.parentNode.insertBefore(row, want);
      if (inside) focus(a);
    }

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
    function place(){
      var st = state(), on = ours(st), log = q1(api.body, '.sc-log'), rows, want, at, fresh, i, l, n, h, before, after = null;
      if (!on && !keep) return;
      if (!log) return;
      if (on) had = cfs();
      else if (had) {                                   /* 끝난 통화의 접힌 줄이 왔다 — 이제 서버가 그린다 */
        fresh = cfs();
        if (Object.keys(fresh).some(function(k){ return !had[k]; })) { clear(); return; }
      }
      clock();
      want = [{line: 'start', at: st.t0, start: true}].concat(st.lines.filter(function(l){ return l.text; }));
      rows = Array.prototype.filter.call(log.children, function(n){ return !n.__call; });
      at = seats(rows.map(function(n){ var k = attr(n, 'data-k') || ''; return {at: +attr(n, 'data-at') || 0, mid: k.slice(0, 2) === 'm:' ? k.slice(2) : null}; }),
                 want.map(function(l){ return {at: l.at - (gap || 0), mid: l.mid}; }));
      /* 뒤에서부터 — 바로 뒤 이웃을 알아야 제자리인 줄을 안 건드린다(옮기면 고른 글과 「취소」의 초점이 풀린다) */
      for (i = want.length; i--;) {
        l = want[i]; n = nodes[l.line];
        if (at[i] < 0) { if (n) { n.el.remove(); delete nodes[l.line]; } continue; }
        if (!n) {
          n = nodes[l.line] = {el: document.createElement('div'), h: ''};
          n.el.__call = true;
          n.el.className = l.start ? 'ln hist cstart' : 'ln cln' + (l.who === 'me' ? ' me' : '');
        }
        h = l.start ? icon('call') + '<div class="tx">통화 시작' + (cname ? ' · ' + esc(cname) : '') + '</div>' + hm(l.at) : said(l, on, hm);
        if (n.h !== h) { n.h = h; n.el.innerHTML = h; }
        if (!l.start) cls(n.el, 'soft', l.who === 'me' && !l.done && on);
        before = after && after.at === at[i] ? after.el : rows[at[i]] || null;
        if (n.el.parentNode !== log || n.el.nextSibling !== before) log.insertBefore(n.el, before);
        after = {at: at[i], el: n.el};
      }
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
          clear(); had = cfs(); keep = false; openAt = Date.now();
          if (st.s === 'dial') linked = false;
          dockAt(); frame = ''; turned = 0; row.hidden = false;
          paint(st); enter(row);
          rule.hidden = !!recall(loc, RULE);
          setTimeout(function(){ if (!row.hidden && !row.contains(document.activeElement) && !rule.contains(document.activeElement)) focus(row); }, 0);
        } else {
          var a = document.activeElement, mine = !a || a === document.body || row.contains(a);
          root.classList.remove('tk-ctype');
          row.hidden = true; row.textContent = ''; rule.hidden = true;
          eat = Date.now() + GUARD_MS;                  /* 끝내기 자리에 둥근 보내기가 선다 — 거듭 누른 것이 쓰던 글을 보내지 않게 */
          keep = st.lines.some(function(l){ return l.text; });
          if (!keep) clear();
          if (mine) focus(narrow() ? q1(root, '.tk-plus') : api.write());
          if (api.refresh) api.refresh();
        }
      }
      if (on) {
        paint(st);
        if (!rule.hidden && st.lines.some(function(l){ return l.who === 'me' && l.text; })) ruled();      /* 말을 시작했다 — 규칙은 할 일을 했다 */
      }
      errs(st);
      place();
      clocks(st, on);
    }
    /* 시간과 소리 칸. 다른 이슈의 통화가 도는 동안에는 이 대화의 녹음을 본다 — 마이크 하나를 한 곳만 쓴다(판단 29) */
    function clocks(st, on){
      if (!st.on) { clearInterval(tick); tick = 0; hush = false; return; }
      if (!tick) tick = setInterval(beat, TICK_MS);
    }
    function beat(){
      var st, rec;
      if (root.isConnected === false) { leave(); return; }
      st = state();
      if (ours(st)) { paint(st); return; }
      if (!st.on) { clocks(st, false); return; }
      rec = !!(root.tkRec && root.tkRec.state && root.tkRec.state.cur);
      if (rec && !hush && !st.muted) { hush = true; cd.mute(true); }
      else if (!rec && hush) { hush = false; cd.mute(false); }
    }
    function ruled(){ store(loc, RULE, '1'); rule.hidden = true; }

    /* ── 걸고 끝내기 ── */
    function start(take){
      var F = window.wdTalkFocus, rec = root.tkRec;
      if (!usable()) return;
      if (rec && rec.busy && rec.busy()) return;                                    /* 녹음 줄이 서 있으면 까닭을 말하고, 음성 대화는 자리를 내준다 */
      if (F && F.on && F.on() && F.leave) F.leave('out');                           /* 집중 보기는 바닥 칸을 걷는다 */
      if (rec && rec.others) rec.others();
      if (root.tkVoice && root.tkVoice.shut) root.tkVoice.shut();
      store(ses, SHUT, '');
      buzz();
      cd.start(iid, '#' + iid, !!take, {miss: attr(root, 'data-cmiss') || ''});
    }
    function toggle(){
      if (!cd) return;
      if (ours(state())) { buzz(); cd.end(); } else start(false);
    }
    function type(){
      var on = !root.classList.contains('tk-ctype');
      cls(root, 'tk-ctype', on);
      put(q1(row, '[data-cl=type]'), 'aria-expanded', String(on));
      if (on) focus(api.write());
    }
    function press(a, b){
      if (a === 'end') { buzz(); cd.end(); }
      else if (a === 'mute') { buzz(); cd.mute(!state().muted); }
      else if (a === 'stop') cd.act('stop');
      else if (a === 'send') { if (state().s === 'listen' && !state().muted) { buzz(); cd.act('send'); } }
      else if (a === 'drop') cd.act('drop', {line: +attr(b, 'data-line')});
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
      b = t.closest('[data-act=call],[data-cl]');
      if (!b) return;
      e.preventDefault(); e.stopPropagation();
      if (attr(b, 'data-act') === 'call') { start(false); return; }
      if (e.detail && row.contains(b) && Date.now() - openAt < GUARD_MS) return;    /* 통화 단추를 거듭 누른 것이 「그만」이 되지 않게 */
      if (b.classList.contains('chush') && Date.now() - turned < GUARD_MS) return;      /* 두 번 누른 「보내기」가 「대답 멈추기」가 되지 않게 — 글쇠도 같다 */
      if (cd) press(attr(b, 'data-cl'), b);
    }, true);

    document.addEventListener('keydown', function(e){
      if (!cd || e.isComposing || e.keyCode === 229 || e.defaultPrevented || root.isConnected === false) return;
      var st = state(), on = ours(st), a = keyOf(e, on, on && st.s === 'speak'), K = window._kb0;
      if (e.repeat && e.key === 'Enter' && e.target && e.target.closest && e.target.closest('.chush')) { e.preventDefault(); return; }      /* 눌린 채인 Enter 는 누름을 되풀이한다 */
      if (!a || (a === 'toggle' && !on && !usable())) return;
      if (document.querySelector('dialog[open]')) return;
      if (a === 'stop' && ((K && K.layered && K.layered()) || (e.target && e.target.closest && e.target.closest('[role=menu]')))) return;
      e.preventDefault(); e.stopImmediatePropagation();
      if (e.repeat) return;
      if (a === 'toggle') toggle();
      else if (a === 'voice') note('통화 중이다. 끝낸 뒤에 쓸 수 있다');
      else press(a);
    }, true);

    if (cname) row.setAttribute('aria-label', attr(row, 'aria-label') + ' · ' + cname);
    if (small && small.addEventListener) small.addEventListener('change', function(){ if (!row.hidden) dockAt(); });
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
