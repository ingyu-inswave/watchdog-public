(function(){
  /* 음성 대화 — 답을 들려주고, 내 말을 듣고, 말이 멎으면 보내는 고리(이슈 #20349). `talkview` 페이지가 받아쓰기를 쓸 수 있을 때만(뿌리 `data-voice=1`)
     `TALKREC_JS` 뒤에 인라인으로 싣는다. 이 앞부분은 순수 판단(다듬기·요점·말 끝·세션이 하는 말·모드 줄의 글)이고 `window.WDTalkVoice` 로
     내놓는다(시험: tests/test_talkvoice_js.py). 녹음과 올리기는 `web/talkrec.js` 의 `root.tkRec.open` 이 한다. 마크업·조각·앱의 약속은
     plans/2026-12-29-voice-talk-20349-plan.md, 정본은 specs/2026-12-11-20253-pan5-mockups/decisions.md 판단 28~41·47·50·59·61·62·64. */
  if (typeof window === 'undefined' || window.WDTalkVoice) return;

  var LOUD = -45, END_MS = 1500, SOON_MS = 2000, MUTE_MS = 8000;      /* 말소리 문턱(dBFS) · 말 끝 쉼 · 곧 보낸다 · 말 기다림(손맛 값) */
  var STILL_N = 8;                                     /* 가려진 창은 1초에 한 번만 잰다 — 조용함은 이만큼 잰 뒤에만 믿는다 */
  var BRIEF = 200, PIECE = 80, CODE_N = 20;            /* 요점 길이(자) · 한 번에 부를 글(긴 발화는 Chrome 이 15초에 끊는다) · 그대로 말할 코드 */
  var TICK_MS = 250, GUARD_MS = 400, START_MS = 6000, VOICES_MS = 2000, READ_MS = 90000;
  var T = {
    nov: '한국어 목소리가 없다 · 답은 화면에', none: '말이 없어 듣기를 닫았다', mic: '마이크가 끊겨 듣기를 닫았다', dumb: '들려주지 못했다 — 답은 화면에 있다',
    lost: '보낸 말이 세션에 닿지 않았다', bad: '올리지 못했다 · 망이 닿으면 올린다', hard: '올리지 못했다 · 까닭은 화면에', lock: '글 칸이 잠겨 음성 대화를 끝냈다',
    off: '화면이 꺼져 섰다', left: '다른 화면으로 가서 섰다', miss: '그사이 답이 왔다 · 누르면 들려준다', tap: '한 번 눌러야 소리를 낼 수 있다'
  };

  /* ── 다듬기(판단 30) ── 한국어 목소리로 들어 알 수 있는 글로 */
  function hex(t){ return t.replace(/(^|[^0-9A-Za-z_])([0-9a-f]{7,64})(?![0-9A-Za-z_])/g, function(m, a, h){ return /\d/.test(h) && /[a-f]/.test(h) ? a + h.slice(0, 4) : m; }); }
  /* 경로는 마지막 조각 — 뿌리에서 시작하거나, 빗금이 둘 이상이거나, 끝이 파일 이름일 때만(「TCP/IP」·「12/28」 은 경로가 아니다) */
  function paths(t){
    return t.replace(/(?:~|\.{1,2})?\/?(?:[\w.@%+~-]+\/)+[\w.@%+~-]{0,}/g, function(m){
      var end = /[.,]*$/.exec(m)[0], p = m.slice(0, m.length - end.length).replace(/\/+$/, ''), l = p.split('/'), last = l[l.length - 1];
      if (!/^[~.]*\//.test(p) && l.length < 3 && !/\.[A-Za-z]\w*$/.test(last)) return m;
      return (last && last !== '~' ? last : p) + end;
    });
  }
  function tidy(t){
    t = String(t == null ? '' : t).replace(/https?:\/\/[!-~]+/g, function(m){ return '링크' + (/[.,!?)\]]*$/.exec(m) || [''])[0].replace(/[)\]]/g, ''); });
    t = hex(paths(t)).replace(/(\.[A-Za-z]\w*):(\d+)(?:-\d+)?/g, '$1 $2줄').replace(/#(\d+)/g, '이슈 $1');
    t = t.replace(/[\u2460-\u2473]/g, function(c){ return ' ' + (c.charCodeAt(0) - 0x245f) + ' '; }).replace(/(\d)\s*~\s*(\d)/g, '$1에서 $2');
    t = t.replace(/\s*(?:->|=>|[\u2190-\u21ff\u2014\u00b7\u2022])\s{0,}/g, ', ').replace(/_/g, ' ');
    t = t.replace(/[*`#>|<~^\\=\[\]{}\u300c-\u300f\u2300-\u23ff\u2500-\u27bf\u2b00-\u2bff\ufe0e\ufe0f\u200b-\u200d]/g, ' ').replace(/[\ud83c-\ud83e][\udc00-\udfff]/g, ' ');
    t = t.replace(/\s+/g, ' ').replace(/ ([.,!?)])/g, '$1').replace(/([.!?]),/g, '$1').replace(/^[\s,]+|[\s,]+$/g, '');
    return /[0-9A-Za-z\uac00-\ud7a3\u3131-\u318e\u4e00-\u9fff]/.test(t) ? t : '';
  }
  /* 글 안의 코드 — 경로면 마지막 조각, 20자까지 그대로, 넘으면 「코드」 */
  function codeWord(t){ t = String(t).trim(); if (!/\s/.test(t)) t = hex(paths(t)); return t.length <= CODE_N ? t : '코드'; }
  /* 문장으로 — 「1. 첫째」의 점은 끝이 아니다 */
  function sentences(t){ return t.replace(/([^\d\s][.!?\u2026]+["'\u201d\u2019)]*|\d[!?]+["'\u201d\u2019)]*)\s+/g, '$1\n').split('\n').map(function(x){ return x.trim(); }).filter(Boolean); }

  function kids(el){ return Array.prototype.slice.call(el.childNodes || []); }
  function tag(n){ return n.nodeType === 1 ? String(n.tagName).toUpperCase() : ''; }
  function has(n, c){ return !!(n.classList && n.classList.contains(c)); }
  /* 그 마디의 들려줄 글 — 아이콘 글자와 단추, 그림은 뺀다 */
  function words(n){
    if (n.nodeType === 3) return n.nodeValue || '';
    var g = tag(n);
    if (!g || /^(BUTTON|SCRIPT|STYLE|SVG|IMG|AUDIO|VIDEO|PRE|TABLE)$/.test(g) || has(n, 'msr')) return '';
    if (g === 'BR') return ' ';
    if (g === 'CODE') return codeWord(n.textContent);
    if (g === 'A' && /^\s*https?:/.test(n.textContent)) return '링크';
    return kids(n).map(words).join('');
  }
  /* 그려진 세션 글(`.md`) → {paras: [{l: 문장들, h: 제목인가}], table: 표 수, code: 코드 줄 수}. 접힌 글도 그대로 다 본다 */
  function speakable(el){
    var out = {paras: [], table: 0, code: 0};
    function add(l, h){ if (l.length) out.paras.push({l: l, h: !!h}); }
    function skip(n){                                  /* 코드와 표는 수로만 */
      var g = tag(n);
      if (g === 'PRE') { out.code += Math.max(1, n.textContent.split('\n').filter(function(x){ return x.trim(); }).length); return; }
      if (g === 'TABLE') { out.table++; return; }
      if (g) kids(n).forEach(skip);
    }
    function item(li){ return sentences(tidy(kids(li).filter(function(x){ return !/^(UL|OL)$/.test(tag(x)); }).map(words).join(''))).concat(list(li)); }
    function list(n){ return kids(n).reduce(function(a, x){ var g = tag(x); return a.concat(g === 'LI' ? item(x) : /^(UL|OL)$/.test(g) ? list(x) : []); }, []); }
    (function walk(box){
      var run = [];
      function flush(){ add(sentences(tidy(run.map(words).join('')))); run = []; }
      kids(box).forEach(function(n){
        var g = tag(n);
        if (n.nodeType === 3 || /^(A|B|STRONG|I|EM|CODE|SPAN|DEL|S|U|KBD|BR|SUB|SUP|MARK)$/.test(g)) { run.push(n); return; }
        flush();
        if (!g) return;
        if (g === 'PRE' || g === 'TABLE' || has(n, 'cblk') || has(n, 'mdt')) { skip(n); return; }
        if (g === 'UL' || g === 'OL') { add(list(n)); skip(n); return; }
        if (/^(DIV|SECTION|ARTICLE|DETAILS|BLOCKQUOTE)$/.test(g)) { walk(n); return; }
        add(sentences(tidy(words(n))), /^(H[1-6]|SUMMARY)$/.test(g)); skip(n);
      });
      flush();
    })(el);
    return out;
  }

  /* ── 무엇을 얼마나(판단 29·31·32) ── */
  function stop(t){ return /[.!?\u2026]$/.test(t) ? t : t + '.'; }
  /* 기다리는 결정 {n, q, r} → 문장들 */
  function decision(d){
    if (!d || !(d.n > 0)) return [];
    var q = tidy(d.q), r = tidy(d.r), l = [d.n === 1 ? '결정 하나가 기다린다.' : '결정 ' + d.n + '개가 기다린다.'];
    if (q) l.push(stop((d.n > 1 ? '먼저, ' : '') + q));
    if (r) l.push(stop('권장은 ' + r));
    if (d.n > 1) l.push('나머지 ' + (d.n - 1) + '개는 화면에 있다.');
    return l;
  }
  /* 다듬은 글 `sp` 와 {dec 결정, more 앞에 쌓인 답 수, all 마지막 글 전부} → 들려줄 문장들. 요점은 첫 문장과 끝 문단이다 — 끝 문단이 길면 내가 할 일이 있는 끝에서부터
     둘 합 200자까지 담는다 */
  function plan(sp, o){
    var all = [], body = [], ps = sp.paras, first = ps.filter(function(p){ return !p.h; })[0] || ps[0], last = ps[ps.length - 1], left = [], n, i;
    ps.forEach(function(p){ all = all.concat(p.l); });
    if (o.all) body = all;
    else if (first) {
      body = [first.l[0]]; n = first.l[0].length;
      var tail = last === first ? last.l.slice(1) : last.l, end = [];
      for (i = tail.length - 1; i >= 0 && n + tail[i].length <= BRIEF; i--) { end.unshift(tail[i]); n += tail[i].length; }
      body = body.concat(end);
    }
    if (sp.table) left.push('표 ' + sp.table + '개');
    if (sp.code) left.push('코드 ' + sp.code + '줄');
    if (all.length > body.length) left.push('문장 ' + (all.length - body.length) + '개');
    if (left.length) left = [left.join(', ') + (/줄$/.test(left[left.length - 1]) ? '은' : '는') + ' 화면에 있다.'];
    var out = decision(o.dec).concat(body, left);
    return out.length && o.more > 0 ? out.concat('그 앞에 온 답 ' + o.more + '개도 화면에 있다.') : out;
  }
  /* 긴 문장을 한 번에 부를 만큼으로 — 쉼표, 빈칸 차례로 끊는다 */
  function pieces(l){
    var out = [];
    l.forEach(function(s){
      while (s.length > PIECE) {
        var h = s.slice(0, PIECE + 1), at = h.lastIndexOf(', ') + 1;
        if (at < PIECE / 3) at = h.lastIndexOf(' ');
        if (at < 1) at = PIECE;
        out.push(s.slice(0, at).trim()); s = s.slice(at).trim();
      }
      if (s) out.push(s);
    });
    return out;
  }
  /* 들려줄 글 앞에 쌓인 안 들은 답의 수 — `rows` 는 흐름 차례의 {t: say·end·mine, at, k}. 마지막으로 들었거나 내가 보낸 뒤에 글을 남기고 끝난 턴만 센다 */
  function behind(rows, from, key){
    var i, said = false, n = 0;
    for (i = 0; i < rows.length && rows[i].k !== key; i++) {
      var r = rows[i];
      if (r.t === 'say') said = true;
      else if (r.t === 'end') { if (said && r.at > from) n++; said = false; }
      else if (r.at >= from) { n = 0; from = r.at; }
    }
    return n;
  }

  /* ── 말 끝(판단 35·37·62) ── `m` = {t0 열린 때, heard 말을 들었나, last 마지막 말, soon 곧 보낸다를 시작한 때, still 잇따라 조용하게 잰 수, blind 못 잰 적이 있나, w0 말 기다림을 다시 센 때}. 크기를 못 재면(null)
     끝내지 않고 미루기만 한다 — 말을 들은 것으로 치면 빈 소리를 보낸다.
     → 'soon' 곧 보낸다 · 'back' 다시 말한다 · 'send' 보낸다 · 'none' 말이 없었다 · 빈 글 */
  function hear(m, db, now){
    if (db === null) { var off = !!m.soon; m.blind = true; m.last = m.w0 = now; m.soon = 0; m.still = 0; return off ? 'back' : ''; }
    if (db >= LOUD) { var back = !!m.soon; m.heard = true; m.last = now; m.soon = 0; m.still = 0; return back ? 'back' : ''; }
    m.still = (m.still || 0) + 1;
    if (m.soon) return now - m.soon >= SOON_MS && m.still >= STILL_N ? 'send' : '';
    if (!m.heard) return now - (m.w0 || m.t0) >= MUTE_MS ? 'none' : '';
    if (now - m.last < END_MS || m.still < STILL_N) return '';
    m.soon = now; m.still = 0;
    return 'soon';
  }

  /* ── 세션이 하는 말(판단 59) ── 조각 신호 `data-sig` 에서 */
  /* 턴이 도나 — 등록부는 하위 작업이 도는 동안 busy 로 남으니 끝난 턴은 뺀다 */
  function running(g){
    var k = g && g.kind;
    return k === 'waking' || k === 'relay' || k === 'frelay' || (k === 'busy' && !(g.ended != null && !(g.turn != null && g.turn > g.ended)));
  }
  /* {t 둘째 줄에 설 글, me 세션이 서 있다 — 일하는 중이 아니다}. 평소면 null */
  function saying(g, lim, lost){
    var k = (g && g.kind) || '', l = g && g.lim;
    function me(t){ return {t: t, me: true}; }
    if (k === 'card') return me('세션이 물음을 띄웠다 · 화면에서 답한다');
    if (k === 'perm' || k === 'perm_term') return me('세션이 권한을 묻는다 · 화면에서 답한다');
    if (k === 'ask') return me('세션이 물었다 · 말하면 답이 된다');
    if (k === 'wait' || k === 'held') return me('세션이 나를 기다린다 · 까닭은 화면에');
    if (k === 'still') return me('세션이 멈췄다 · 말하면 이어 간다');
    if (l && (k === 'limit' || k === 'gone')) return me(l.w + (l.rest ? ' · ' + l.rest : ''));
    if (k === 'limit') return me('계정 한도로 섰다 · 까닭은 화면에');
    if (lim) return {t: '계정 한도 · 여유가 생기면 보낸다', me: !running(g)};
    if (k === 'gone' || k === 'none') return me('세션이 꺼졌다 · 말하면 이어 띄운다');
    if (k === 'frelay_fail') return me('새 세션이 안 떴다 · 까닭은 화면에');
    if (k === 'frelay') return {t: '새 세션으로 넘기는 중'};
    if (k === 'relay') return {t: '다음 회차가 뜨는 중'};
    if (k === 'waking') return {t: '세션을 깨우는 중'};
    if (lost) return {t: '관제소에 닿지 않는다 · 다시 잇는 중'};
    return null;
  }

  /* ── 모드 줄(판단 34·64) ── 상태 `s` 와 {awake 화면을 켜 뒀다, all, nov 목소리 없음, line 둘째 줄을 이길 글, sec, left, warn, open 마이크가 열렸다} →
     {ic 아이콘(빈 글이면 초록 점), b 낱말, vt 시간, v2 둘째 줄, bars, act 주 단추, bic, name} */
  function face(s, o){
    var c = window.WDTalkRec.clock;
    if (s === 'speak') return {ic: 'volume_up', b: '들려주는 중', v2: o.all ? '마지막 글 전부' : '요점만 · 나머지는 화면에', act: 'stop', bic: 'volume_off', name: '그만 듣기'};
    if (s === 'listen') return {ic: 'mic', b: o.open ? '듣는 중' : '마이크를 여는 중', bars: !!o.open, v2: o.open ? (o.warn || c(o.sec)) + ' · 말이 멎으면 곧 보낸다' : '', act: 'now', bic: 'send', name: '지금 보내기'};
    if (s === 'soon') return {ic: 'send', b: '곧 보낸다', vt: o.left.toFixed(1) + '초', v2: '말하면 이어 듣는다', act: 'now', bic: 'send', name: '지금 보내기'};
    if (s === 'stt') return {ic: 'progress_activity', b: '받아쓰는 중', v2: o.nov ? '다 되면 보낸다 · 답은 화면에' : '다 되면 보내고, 답이 오면 들려준다', act: ''};
    if (s === 'work') return {ic: '', b: '세션이 일하는 중', vt: c(o.sec), v2: o.line || (o.nov ? '답은 화면에' : '답이 오면 들려준다') + ' · 말하면 끼워 넣는다', act: 'talk', bic: 'mic', name: '말하기', more: ' — 일하는 중에 끼워 넣는다'};
    if (s === 'held') return {ic: 'warning', b: '음성 대화가 섰다', v2: o.line, act: 'again', bic: 'volume_up', name: '이어 듣기'};
    return {ic: 'mic', b: '내 차례', v2: o.line || (o.nov ? T.nov : '누르면 듣는다' + (o.awake ? ' · 화면 켜 둠' : '')), act: 'talk', bic: 'mic', name: '말하기'};
  }
  /* 지금 누른 키가 뜻하는 것 — toggle · go(주 단추) · end · 빈 글 */
  function keyOf(e, on){
    var ctl = e.ctrlKey || e.metaKey;
    if (e.altKey && e.shiftKey && !ctl && e.code === 'KeyV') return 'toggle';
    if (!on || ctl || e.altKey || e.shiftKey) return '';
    return e.key === ' ' || e.code === 'Space' ? 'go' : e.key === 'Escape' ? 'end' : '';
  }
  window.WDTalkVoice = {T: T, tidy: tidy, codeWord: codeWord, sentences: sentences, speakable: speakable, decision: decision, plan: plan, pieces: pieces, behind: behind, hear: hear,
                        running: running, saying: saying, face: face, keyOf: keyOf, mouth: mouth, bind: bind};

  /* ── 목소리 ── 부르는 자리는 이 하나다: 맨 위 창의 앱 목소리(`wdSay`, `web/appbridge.js`) → 브라우저 `speechSynthesis` 의 기기 안 한국어 목소리 → 없음. 고리는 어느 것인지 모른다.
     `open` 고리를 켤 때마다 다시 묻는다, `can` → 'yes'·'no'·'wait'(아직 모른다 — 알게 되면 `poke`), `say` 는 한 문장이고 `done` 을 한 번 부른다: 'end' 다 말했다(끝 소식이
     안 와도 길이로 잰 시계가 부른다) · 'tap' 브라우저가 사람 누름을 바란다 · 'away' 앱이 스스로 멈췄다(뒤로 갔거나 다른 것이 위에 떴다) · 'bad' 못 말했다. `stop` 뒤에는 `done` 이 안 온다 */
  function mouth(poke){
    var st = 'wait', live = false, gen = 0, asked = 0, t = 0, vt = 0, src = null, cur = null;
    function app(){ try { var s = window.top.wdSay; return s && s.can && s.say && s.stop ? s : null; } catch (x) { return null; } }      /* 맨 위가 다른 출처면 던진다 */
    function synth(){ var s = window.speechSynthesis; return s && s.getVoices && window.SpeechSynthesisUtterance ? s : null; }
    function voices(){ return Array.prototype.slice.call(synth().getVoices() || []); }
    function korean(){
      /* 기기 안의 목소리만 — 서버 목소리(데스크톱 Chrome 의 Google 한국어 등)를 쓰면 답의 글이 밖으로 나간다. 안드로이드 Chrome 은 무엇이든 기기 안이라고 답해(149 에서 쟀다)
         여기서 못 가른다. 콘칸어(`kok`)도 ko 로 시작한다 */
      return voices().filter(function(v){ return /^kor?([-_]|$)/i.test(v.lang || '') && v.localService; })[0] || null;
    }
    function look(){ if (korean()) st = 'yes'; else if (voices().length) st = 'no'; }
    function open(){
      var n = ++asked;
      clearTimeout(vt);
      src = app(); st = 'wait';
      if (src) { src.can(function(v){ if (n === asked) { st = v ? 'yes' : 'no'; poke(); } }); return; }
      if (!synth()) { st = 'no'; return; }
      look();
      if (st === 'wait') vt = setTimeout(function(){ if (n === asked && st === 'wait') { st = 'no'; poke(); } }, VOICES_MS);
    }
    /* 앱이 「없다」고 한 뒤 한 번 더 — 폰의 엔진은 앱이 뒤로 갈 때마다 놓여 늦게 뜰 수 있다. 브라우저는 `voiceschanged` 가 알려 준다 */
    function again(){
      var n = asked;
      if (src && st === 'no') src.can(function(v){ if (n === asked && v) { st = 'yes'; poke(); } });
    }
    function quiet(){ try { if (src) src.stop(); else if (synth()) synth().cancel(); } catch (x) { /* 이미 멎었다 */ } }
    function say(text, rate, done){
      var g = ++gen, begun = false;
      live = true;
      function fin(r){ if (g !== gen) return; gen++; clearTimeout(t); cur = null; live = false; done(r); }
      function late(r){ if (g !== gen) return; gen++; cur = null; live = false; quiet(); done(r); }
      function go(){ if (g !== gen || begun) return; begun = true; clearTimeout(t); t = setTimeout(function(){ late('end'); }, 5000 + text.length / (3 * rate) * 1000); }
      clearTimeout(t);
      t = setTimeout(function(){ if (!src && synth() && synth().speaking) go(); else late(src ? 'bad' : 'tap'); }, START_MS);
      try {
        if (src) { src.say(text, rate, {start: go, end: function(){ fin('end'); }, error: function(w){ fin(w === 'away' ? 'away' : 'bad'); }}); return; }
        var s = synth(), u = cur = new window.SpeechSynthesisUtterance(text);                     /* `cur` 로 쥔다 — 놓으면 Chrome 이 거둬 끝 소식이 안 온다 */
        var v = korean();
        if (!v) { clearTimeout(t); t = setTimeout(function(){ fin('bad'); }, 0); return; }                            /* 비워 두면 브라우저가 서버 목소리를 고를 수 있다 */
        u.voice = v; u.lang = 'ko-KR'; u.rate = rate;
        u.onstart = go;
        u.onend = function(){ fin('end'); };
        u.onerror = function(e){ fin(e && e.error === 'not-allowed' ? 'tap' : 'bad'); };
        if (s.paused && s.resume) s.resume();
        s.speak(u);
      } catch (x) { fin('bad'); }
    }
    if (synth()) {
      voices();                                                                                  /* Chrome 은 한 번 물어야 목록을 받는다 */
      if (synth().addEventListener) synth().addEventListener('voiceschanged', function(){ if (!src && voices().length) { look(); poke(); } });
    }
    return {open: open, again: again, can: function(){ return st; }, say: say, stop: function(){ gen++; clearTimeout(t); cur = null; if (live) { live = false; quiet(); } }};
  }

  /* ── 화면에 붙이기 ───────────────────────────────────────────────────────────────────────────────────────── */
  function q1(el, s){ return el && typeof el.querySelector === 'function' ? el.querySelector(s) : null; }
  function qa(el, s){ return el && typeof el.querySelectorAll === 'function' ? Array.prototype.slice.call(el.querySelectorAll(s)) : []; }
  function attr(el, k){ return (el && el.getAttribute(k)) || ''; }
  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function setText(el, t){ if (el && el.textContent !== t) el.textContent = t; }
  function put(el, k, v){ if (attr(el, k) !== v) el.setAttribute(k, v); }
  function coarse(){ try { return !!(window.matchMedia && window.matchMedia('(pointer:coarse)').matches); } catch (x) { return false; } }
  function dark(){ return document.visibilityState === 'hidden'; }
  function buzz(){ try { if (navigator.vibrate) navigator.vibrate(10); } catch (x) { /* 진동 없음 */ } }
  function json(t){ try { return JSON.parse(t || 'null'); } catch (x) { return null; } }

  /* 대화 면 하나. 상태는 기억하지 않고 사건과 0.25초마다 다시 셈한다(`state`) — 사건을 하나 잃어도 고리가 한 자리에 붙들리지 않는다. 기억하는 것은 셈의 재료뿐이다.
     L — on 켜짐 · run 켠 번호(늦게 온 답을 버린다) · mic 듣는 중 {h `tkRec.open` 의 손잡이, ready, t0·heard·last·soon·still(`hear`), db, parked 녹음 줄로 내놨다} · q 들려줄 문장들과
     qi 지금 자리, at 그 답이 끝난 때, saying 말하는 중, said 다 말한 수 · mine 이 고리가 보낸 녹음 {once, mid, base, t, st} · held 섰다: off 화면이 꺼짐·left 다른 화면·miss 그사이 온 답·
     tap 누름을 바람·dumb 목소리가 짐 · bad 잇달아 못 말한 수, miss 건너뛴 문장이 있다 · asked 목소리를 다시 물은 답 · cut 듣다가 섰다 · tapped 누름을 한 번 청했다 · shown 화면이 다시 보인 때(누르면 0) · auto 다 들려줬으니 듣기를 열지 본다 · work0 일하기 시작한 때 */
  function bind(root){
    if (!root || root.tkVoice || !root.scApi || !root.tkRec || !root.tkRec.open || attr(root, 'data-voice') !== '1') return;
    var api = root.scApi, rec = root.tkRec, iid = attr(root, 'data-iid'), row = q1(root, '.tk-vloop'), intro = q1(root, '.tk-vintro');
    if (!row || !intro) return;
    var HEARD = 'talk:vheard:' + iid, INTRO = 'talk:vintro', runs = 0, tick = 0, gap = null, nowAt = '', mem = {}, L = {on: false, mine: []}, voice = mouth(function(){ step(); });
    root.tkVoice = {on: function(){ return L.on; }, talk: function(){ if (L.on) talk(); return true; }, end: end, shut: shut, toggle: toggle, state: function(){ return L.on ? state() : ''; }};

    function frag(){ return q1(api.body, '.sc-frag'); }
    function recall(k){ var v = null; try { v = localStorage.getItem(k); } catch (x) { /* 저장소를 못 쓴다 */ } return v === null || v === undefined ? mem[k] || '' : v; }
    function keep(k, v){ mem[k] = v; try { localStorage.setItem(k, v); } catch (x) { /* 이 화면의 기억만 */ } }
    function note(t, bad){
      if (root.tkMenu && root.tkMenu.note) root.tkMenu.note({t: t, undo: false, retry: false, bad: !!bad}, {});
      else if (window.esqSwipe && window.esqSwipe.toast) window.esqSwipe.toast(t);
    }
    function focus(el){ if (el && el.focus) try { el.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ } }

    /* ── 조각이 말하는 것 ── */
    function sig(){ return json(attr(frag(), 'data-sig')) || {}; }
    function talkSaying(){ var st = api.state ? api.state() : null; return saying(sig(), attr(frag(), 'data-lim') === '1', !!(st && st.lost)); }
    /* 마지막으로 끝난 턴 {k 그 글의 열쇠, at 끝난 때(서버 시계 ms)} */
    function answer(){ var f = frag(); return {k: attr(f, 'data-said'), at: +attr(f, 'data-said-at') || 0}; }
    function heard(){ return Math.max(+recall(HEARD) || 0, +mem[HEARD] || 0); }
    function hearTo(at){ if (at > heard()) keep(HEARD, String(at)); }
    function clockGap(){                               /* 이 기기 시계와 서버 시계의 차이 — 전송 시간은 더해지기만 하니 작은 쪽을, 2초 넘게 벌어지면 새 값을 쓴다 */
      var n = attr(frag(), 'data-now'), d = Date.now() - n;
      if (!n || n === nowAt) return;
      nowAt = n;
      gap = gap === null || Math.abs(d - gap) > 2000 ? d : Math.min(gap, d);
    }
    function here(ms){ return ms + (gap || 0); }
    function line(k){ return q1(api.body, '[data-k="' + String(k).replace(/["\\]/g, '\\$&') + '"]'); }
    function rows(){
      return qa(api.body, '.ln.say,.ln.end,.ln.mine').map(function(e){
        return {t: e.classList.contains('say') ? 'say' : e.classList.contains('end') ? 'end' : 'mine', at: +attr(e, 'data-at') || 0, k: attr(e, 'data-k')};
      });
    }
    function compose(a){
      var md = a.k ? q1(line(a.k), '.md') : null;
      return pieces(plan(md ? speakable(md) : {paras: [], table: 0, code: 0},
                         {dec: json(attr(frag(), 'data-decsay')), all: attr(root, 'data-vread') === 'all', more: md ? behind(rows(), heard(), a.k) : 0}));
    }

    /* ── 보낸 녹음은 지금 ── stt 올리거나 받아쓰는 중 · sent 보냈고 답이 아직 · bad 못 올렸다(닿으면 저절로 다시 올린다) · fail·lost 졌다 · done·gone 볼 것 없다. 녹음 하나의 자리는 기기의 행
       (`tkRec.state.rows`) → 받아쓰는 말풍선(`data-once`) → 보낸 글(열쇠 `m:<mid>`)로 옮겨 간다 */
    function fate(x){
      var r = rec.state.rows[x.once], el = q1(api.body, '.vm[data-once="' + x.once + '"]'), s;
      if (r && r.mid) x.mid = String(r.mid);
      if (!el && x.mid) el = line('m:' + x.mid);
      if (el && el.classList.contains('vm')) {
        if (attr(el, 'id').indexOf('m-') === 0) x.mid = attr(el, 'id').slice(2);
        if (attr(el, 'data-st') === 'failed') { x.why = (q1(el, '.vt') || {}).textContent || ''; return 'fail'; }
        return el.hidden || attr(el, 'data-then') === 'edit' ? 'gone' : 'stt';
      }
      if (el) {
        if (el.classList.contains('pre')) return 'gone';
        if (q1(el, '.sa-line.bad')) return 'lost';
        if (answer().at > Math.max(x.base, +attr(el, 'data-at') || 0)) return 'done';
        x.t = x.t || Date.now();
        s = sig().kind;
        return s === 'idle' && Date.now() - x.t > READ_MS ? 'done' : 'sent';                   /* 쉬는 세션이 끝내 턴을 안 열었다 — 기다리지 않는다 */
      }
      if (r) return r.gone || r.rec.then === 'edit' ? 'gone' : r.st === 'bad' ? (r.hard ? 'hard' : 'bad') : 'stt';
      return rec.state.open > 0 ? 'stt' : 'gone';                                                /* 소리가 굳는 중 */
    }
    function follow(){
      L.mine = L.mine.filter(function(x){
        x.st = fate(x);
        if (x.st === 'stt') x.base = answer().at;                                                /* 받아쓰는 동안 끝난 턴은 이 말의 답이 아니다 */
        if (x.st === 'fail') note(x.why || '받아쓰지 못했다', true);
        else if (x.st === 'lost') note(T.lost, true);
        return ['stt', 'sent', 'bad', 'hard'].indexOf(x.st) >= 0;
      });
    }
    function mine(st){ return L.mine.some(function(x){ return x.st === st; }); }

    /* ── 고리 ── 앞 것이 이긴다: 듣는 중·곧 보낸다 → 섰다 → 들려주는 중 → 받아쓰는 중 → 세션이 일하는 중 → 내 차례 */
    function state(){
      var say = talkSaying();
      if (L.mic) return L.mic.soon ? 'soon' : 'listen';
      if (L.held) return 'held';
      if (L.q) return 'speak';
      if (mine('stt')) return 'stt';
      return !(say && say.me) && (mine('sent') || running(sig())) ? 'work' : 'wait';
    }
    /* 선 녹음 줄이 앞에 섰다 — 고르고 나면 고리가 이어진다 */
    function yields(){ var c = rec.state.cur; return !!c && !c.o; }
    function step(){
      if (!L.on) return;
      if (root.isConnected === false) { end('off'); return; }
      if (!api.write()) { end('lock'); return; }                                                 /* 이슈가 닫혔거나 보낼 데가 없다 */
      follow();
      if (yields()) { if (L.saying) hush(); paint(); return; }
      if (!L.mic && !L.held) {
        if (!L.q) take();
        if (L.q && !L.saying && !L.held) { next(); if (!L.on) return; }
      }
      if (L.auto && !L.q) {
        L.auto = false;
        if (attr(root, 'data-vlisten') === 'auto' && state() === 'wait' && !talkSaying() && !(coarse() && dark())) { talk(); return; }
      }
      paint();
    }
    /* 안 들은 답을 집는다 */
    function take(){
      var a = answer(), q;
      if (a.at > heard() && a.at !== L.asked && voice.can() === 'no') { L.asked = a.at; voice.again(); }
      if (a.at <= heard() || voice.can() !== 'yes' || (coarse() && dark())) return;
      if (L.shown && here(a.at) <= L.shown) { L.held = 'miss'; return; }                         /* 화면이 꺼진 동안 왔다(판단 39) */
      q = compose(a);
      if (!q.length) { hearTo(a.at); return; }
      L.q = q; L.qi = 0; L.at = a.at; L.said = 0; L.bad = 0; L.miss = false;
    }
    function next(){
      var run = L.run;
      L.saying = true;
      voice.say(L.q[L.qi], Math.min(2, Math.max(0.5, +attr(root, 'data-vrate') || 1)), function(r){
        if (!L.on || run !== L.run || !L.q) return;
        L.saying = false;
        if (r === 'end') { L.qi++; L.said++; L.bad = 0; L.tapped = false; }
        else if (r === 'away') L.held = dark() ? 'off' : 'left';                                 /* 못 말한 것이 아니다 — 돌아와 누르면 이 문장부터 */
        else if (r === 'bad' && L.said && !L.bad) { L.bad = 1; L.miss = true; L.qi++; }          /* 이 문장만 못 말했을 수 있다 — 한 번은 넘어간다 */
        else if (!L.tapped) { L.tapped = true; L.qi -= L.bad; L.bad = 0; L.held = r === 'tap' ? 'tap' : 'dumb'; }      /* 못 들은 답을 들은 것으로 치지 않는다 */
        else { over(); note(T.dumb, true); }
        if (L.q && L.qi >= L.q.length) { if (L.miss) note(T.dumb, true); else L.auto = true; over(); }
        step();
      });
    }
    function over(){ hearTo(L.at); L.q = null; L.saying = false; L.tapped = false; }
    function hush(){ voice.stop(); L.saying = false; }

    /* ── 듣기 ── */
    function talk(){
      if (!L.on || L.mic || yields() || state() === 'stt') return;
      hush();                                                                                    /* 제 목소리를 듣지 않게 마이크를 열기 전에 멈춘다 */
      if (L.q) over();
      L.held = ''; L.cut = false; L.shown = 0; L.auto = false;
      var m = L.mic = {run: L.run, ready: false, t0: 0, heard: false, last: 0, soon: 0, still: 0, db: -100, at: Date.now()};
      m.h = rec.open({
        ready: function(){ if (L.mic !== m) return; m.ready = true; m.t0 = Date.now(); paint(); },
        level: function(db){ if (L.mic === m) level(m, db); },
        ended: function(why){ if (m.parked) picked(m, why); else if (L.mic === m) ended(m, why); },
        fail: function(k){ if (L.mic !== m) return; L.mic = null; if (k === 'hidden') stood(); step(); }
      });
      if (!m.h) L.mic = null;
      paint();
    }
    function level(m, db){
      m.db = db;
      var r = hear(m, db, Date.now());
      if (r === 'send') { send(m); return; }
      if (r === 'none') { L.mic = null; m.h.drop(); note(T.none); step(); return; }
      if (r === 'soon') buzz();
      paint();
    }
    function send(m){
      L.mic = null;
      sent(m);
      m.h.send();
      step();
    }
    function sent(m){ L.mine.push({once: m.h.once, mid: '', base: answer().at, t: 0, st: 'stt'}); }
    function stood(){ L.held = rec.covered && rec.covered() ? 'left' : 'off'; L.cut = true; }
    /* 듣기가 스스로 섰다 — 상한이면 보내고, 들은 말이 있으면 버리지 않고 선 녹음 줄로 내놓는다 */
    function ended(m, why){
      if (why === 'cap') { send(m); return; }
      L.mic = null;
      if (m.heard || m.blind) { m.parked = true; m.h.park(); }
      else { m.h.drop(); if (why === 'mic') note(T.mic, true); else stood(); }
      step();
    }
    /* 내놓은 녹음을 골랐다 — 보내거나 지우면 고리로 돌아오고, 고치기는 글 칸이 있어야 하니 고리를 끝낸다 */
    function picked(m, a){
      if (!L.on || m.run !== L.run) return;
      if (a === 'edit') { end('edit'); return; }
      L.shown = 0;
      if (a === 'send') sent(m);
      step();
    }
    function press(a){
      if (a === 'end') end('x');
      else if (a === 'stop') { hush(); if (L.q) over(); step(); }
      else if (a === 'talk') talk();
      else if (a === 'now') { var m = L.mic; if (m && m.ready && Date.now() - m.at >= GUARD_MS) send(m); }      /* 말하기를 거듭 누른 것이 빈 소리를 보내지 않게 */
      else if (a === 'again') {
        var cut = L.cut;
        L.held = ''; L.cut = false; L.shown = 0;
        step();
        if (cut && L.on && state() === 'wait') talk();                                           /* 듣다가 섰다 — 다시 듣는다 */
      }
    }

    /* ── 모드 줄 ── 뼈대는 켤 때 한 번 짓고 바뀐 글만 간다(초점과 읽어 주는 낱말이 끊기지 않게) */
    function build(){
      row.innerHTML = '<button type="button" class="btn icon vx" data-vl="end" aria-label="음성 대화 끝내기" title="음성 대화 끝내기 (Esc)">' + icon('close') + '</button>'
        + '<div class="vs"><div class="v1"><span class="msr" aria-hidden="true"></span><b role="status"></b><span class="vu" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span class="vt"></span></div>'
        + '<div class="v2"></div></div><button type="button" class="btn pri vgo"></button>';
    }
    function held(){
      if (L.held !== 'tap' && !L.q && answer().at > heard() && voice.can() === 'yes') return T.miss;
      return T[L.held] || '';
    }
    function second(s, say){
      if (s === 'held') return held();
      if (s === 'wait' && mine('bad')) return T.bad;
      if (s === 'wait' && mine('hard')) return T.hard;
      return say ? say.t : '';
    }
    function since(){                                                                            /* 일하는 중의 지난 시간 — 도는 턴의 시작, 모르면 보낸 때부터 */
      var g = sig();
      if (!L.work0) L.work0 = Date.now();
      return Math.max(0, Date.now() - (running(g) && g.turn ? here(g.turn) : L.work0)) / 1000;
    }
    function paint(){
      if (!L.on) return;
      var s = state(), m = L.mic, W = window.WDTalkRec, sec = m && m.ready ? (Date.now() - m.t0) / 1000 : 0, tl = W.timeLine(sec), main = q1(row, '.vgo'), ic = q1(row, '.v1').firstElementChild;
      if (s !== 'work') L.work0 = 0;
      var f = face(s, {awake: !!(root.tkWake && root.tkWake.lock), all: attr(root, 'data-vread') === 'all', nov: voice.can() === 'no', line: second(s, talkSaying()), open: m && m.ready,
                       sec: s === 'work' ? since() : sec, warn: tl.warn ? tl.t : '', left: m && m.soon ? Math.max(0, SOON_MS - (Date.now() - m.soon)) / 1000 : 0});
      put(row, 'data-s', s);
      put(ic, 'class', f.ic ? 'msr' : 'dot'); setText(ic, f.ic);
      setText(q1(row, 'b'), f.b);
      q1(row, '.vu').hidden = !f.bars;
      q1(row, '.vt').hidden = !f.vt; setText(q1(row, '.vt'), f.vt || '');
      setText(q1(row, '.v2'), f.v2 || '');
      if (f.bars) {
        var n = m.db === null ? 0 : W.bars(Math.pow(10, m.db / 20));
        qa(row, '.vu i').forEach(function(b, i){ if (i < n) b.classList.add('on'); else b.classList.remove('on'); });
      }
      if (attr(main, 'data-vl') !== f.act || attr(main, 'data-n') !== s) {
        var had = document.activeElement === main;
        main.setAttribute('data-vl', f.act); main.setAttribute('data-n', s);
        main.hidden = !f.act;
        if (f.act) {
          main.innerHTML = icon(f.bic) + (f.act === 'again' ? f.name : '');
          main.setAttribute('aria-label', f.name + (f.more || ''));
          main.setAttribute('title', f.name + ' (Space)');
        } else if (had) focus(row);
      }
    }

    /* ── 켜고 끄기 ── */
    function toggle(){
      if (L.on) { end('x'); return; }
      if (!intro.hidden) { shut(true); return; }
      if (rec.busy() || !rec.usable()) return;                                                   /* 녹음 줄이 서 있으면 까닭을 말한다 */
      var F = window.wdTalkFocus;
      if (F && F.on && F.on() && F.leave) F.leave('out');                                        /* 집중 보기는 바닥 칸을 걷는다 */
      rec.others();
      if (recall(INTRO)) { begin(); return; }
      intro.hidden = false;
      if (window.esqFeel && window.esqFeel.enter) window.esqFeel.enter(intro);
      setTimeout(function(){ focus(q1(intro, '[data-vl=go]')); }, 0);
    }
    function shut(back){
      if (intro.hidden) return;
      intro.hidden = true;
      if (back) home();
    }
    function home(){ focus(coarse() ? q1(root, '.tk-plus') : api.write()); }
    function begin(){
      L = {on: true, run: ++runs, mic: null, q: null, qi: 0, at: 0, saying: false, said: 0, mine: [], held: '', cut: false, tapped: false, shown: 0, auto: false, work0: 0};
      build();
      root.classList.add('tk-loop');
      row.hidden = false;
      if (root.tkWake && root.tkWake.hold) root.tkWake.hold(true, 'voice');
      if (window.esqFeel && window.esqFeel.enter) window.esqFeel.enter(row);
      buzz();
      clockGap();
      voice.open();
      clearInterval(tick);
      tick = setInterval(step, TICK_MS);
      step();
      setTimeout(function(){ if (L.on && !row.contains(document.activeElement)) focus(row); }, 0);
    }
    /* 끝내기 — `x` 사람이 끝냈다 · `mode` 다른 모드가 선다 · `edit` 글 칸으로 간다 · `lock`·`off`·`leave` 더 못 있는다. 사람이 끝낸 것이면 듣던 말은 버리고, 못 있게 된
       것이면 들은 말을 녹음 줄로 남긴다. 어느 길로 끝나도 마이크와 말하기, 켜 두기를 놓는다 */
    function end(how){
      if (!L.on) return;
      var m = L.mic, a = document.activeElement, had = !a || a === document.body || row.contains(a);
      L.on = false; L.mic = null; L.q = null; L.mine = [];
      clearInterval(tick);
      voice.stop();
      root.classList.remove('tk-loop');
      row.hidden = true; row.textContent = '';
      if (m && m.h) { if ((m.heard || m.blind) && (how === 'lock' || how === 'off' || how === 'leave')) m.h.park(); else m.h.drop(); }
      if (root.tkWake && root.tkWake.hold) root.tkWake.hold(false, 'voice');
      rec.state.eat = Date.now() + GUARD_MS;                                                     /* 모드 줄이 걷힌 자리에 작성 줄이 선다 — 거듭 누른 것을 버린다 */
      if (how === 'lock') note(T.lock, true);
      if (had && !rec.state.cur && (how === 'x' || how === 'edit')) home();
    }

    root.addEventListener('click', function(e){
      var t = e.target, b = t && t.closest ? t.closest('[data-act=vtalk],.tk-vloop [data-vl],.tk-vintro [data-vl]') : null, a = attr(b, 'data-vl');
      if (!b) return;
      if (attr(b, 'data-act') === 'vtalk') { if (attr(b, 'aria-disabled') !== 'true') { e.preventDefault(); toggle(); } return; }
      e.preventDefault();
      if (intro.contains(b)) {
        if (a === 'go') { keep(INTRO, '1'); shut(); begin(); } else shut(true);
        return;
      }
      if (L.on && !(e.detail > 1)) press(a);
    });

    /* ── 키(문서 잡기 단계, 판단 28) ── 켜고 끄기는 어디서나, Space 와 Esc 는 글 칸·메뉴·뜬 것 밖에서만. 단추 위의 Space 는 그 단추의 것이다 */
    function within(t, l){ return !!t && typeof t.closest === 'function' && l.some(function(s){ return !!t.closest(s); }); }
    document.addEventListener('keydown', function(e){
      if (e.isComposing || e.keyCode === 229 || e.defaultPrevented || root.isConnected === false) return;
      var a = keyOf(e, L.on || !intro.hidden), t = e.target, K = window._kb0;
      if (!a) return;
      if (a === 'toggle') { if (!L.on && intro.hidden && !rec.usable() && !rec.state.cur) return; }
      else {
        if (document.querySelector('dialog[open]') || (K && K.layered && K.layered()) || within(t, ['input', 'textarea', 'select', '[contenteditable]', '[role=menu]'])) return;
        if (a === 'go' && (!L.on || yields() || within(t, ['button', 'a', 'summary', 'audio', 'video', '[role=button]', '[role=tab]']))) return;
      }
      e.preventDefault(); e.stopImmediatePropagation();
      if (e.repeat) return;
      if (a === 'toggle') toggle();
      else if (a === 'end') { if (L.on) end('x'); else shut(true); }
      else press(attr(q1(row, '.vgo'), 'data-vl'));
    }, true);

    /* ── 숨고 떠나고 돌아오기(판단 39) ── 손가락 폰만이다. 듣던 것은 `tkRec` 이 세우고 `ended` 로 알린다. 받아쓰는 중과 일하는 중은 서버 일이라 서지 않는다 */
    document.addEventListener('visibilitychange', function(){
      if (!L.on || !coarse()) return;
      if (dark()) { if (L.q && (!L.held || L.held === 'left') && !L.mic) { hush(); L.held = rec.covered && rec.covered() ? 'left' : 'off'; paint(); } return; }
      L.shown = Date.now();
      voice.again();
      step();
    });
    /* 관제소 앱에서 다른 화면이 위를 덮었다(`wdaway`, `web/appbridge.js`) — 웹은 숨은 줄 모른다. 듣기를 두면 그 앞에서 한 말이 저절로 간다 */
    function covered(){
      if (!L.on || root.isConnected === false) return;
      var m = L.mic;
      if (m) { ended(m, 'away'); if (L.held) L.held = 'left'; paint(); }
      else if (L.q && !L.held) { hush(); L.held = 'left'; paint(); }
    }
    try { window.top.addEventListener('wdaway', covered); } catch (x) { /* 맨 위가 다른 출처다 */ }
    window.addEventListener('pagehide', function(){ end('leave'); });                            /* 고리는 되살리지 않는다 */
    root.addEventListener('tk:frag', function(){ clockGap(); step(); });
  }

  if (typeof document !== 'undefined' && document.getElementById) bind(document.getElementById('sessionchat'));
})();
