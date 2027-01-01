/* PC 에 붙기의 터미널 화면(이슈 #20898) — `term_view.page` 의 뼈대 위에서 xterm 과 채널(`web/termwire.js`)을 잇고 형편을 그린다.
     한 화면은 한 PC 이고 형편은 하나다(`S.st`). `draw()` 가 형편 하나로 머리 줄, 아래 띠, 허락 글, 폰의 글쇠 줄을 모두 맞춘다.
       gate 허락 전·꺼짐 · connecting 잇는 중 · live 이어짐 · back 하던 셸을 이었다(첫 글쇠까지) · lost 끊겨 다시 잇는 중 · dead 안 닿음 · gone 못 이어
       멈춤 · moved 다른 기기가 넘겨받음 · full 산 셸이 여덟 · ended·idle·kept·long 셸이 닫힘 · cut 허락이 끊김 · nopc·nolaunch·token 못 엶
   글쇠 — 데스크톱은 xterm 이 모두 PC 로 보내고, 관제소가 받는 것은 Ctrl+Shift+K·C·V(복사와 붙여넣기는 Ctrl+Insert, Shift+Insert 도)뿐이다(판단 9).
     Ctrl+Shift+C 는 `preventDefault` 를 꼭 부른다. 안 부르면 개발자 도구가 열린다. 붙여넣기는 글쇠를 안 막고 브라우저의 `paste` 사건 하나로만 받는다.
     설치한 앱 창이면 Ctrl+W·T·N 도 쪽에 오므로 막고 PC 로 보낸다(specs/2027-01-01-pc-attach-20898-keys.md).
   폰 — 글은 아래 글 칸에 쓰고 보낸다. xterm 의 입력 칸은 포커스를 안 받는다(폰 WebView 는 한글 조합 글자가 빠진다). xterm 6 은 손가락 굴리기가 없어
     여기서 굴린다.
   이름 — 셸 CSS 와 `web/popout.js` 를 함께 싣는다. 아래 띠의 표지는 `data-foot` 이다(`data-dock` 은 따로 창 부품이 제 단추로 알고 감춘다). 새 줄과 칸의 이름은 `ptm-` 로 시작한다.
   쓰던 글은 기기에 안 남긴다 — 비밀번호일 수 있다. 화면 글도 친 글도 콘솔 로그에 싣지 않는다.
     pure — DOM 없는 조각(tests/test_term_view.py 가 node 로 잰다): ctrlOf, jamoToLatin, chunks, clean, clock, after, barText, pour */
(function(root){
  'use strict';
  var JAMO = {'ㅂ': 'q', 'ㅈ': 'w', 'ㄷ': 'e', 'ㄱ': 'r', 'ㅅ': 't', 'ㅛ': 'y', 'ㅕ': 'u', 'ㅑ': 'i', 'ㅐ': 'o', 'ㅔ': 'p', 'ㅁ': 'a', 'ㄴ': 's', 'ㅇ': 'd', 'ㄹ': 'f',
              'ㅎ': 'g', 'ㅗ': 'h', 'ㅓ': 'j', 'ㅏ': 'k', 'ㅣ': 'l', 'ㅋ': 'z', 'ㅌ': 'x', 'ㅊ': 'c', 'ㅍ': 'v', 'ㅠ': 'b', 'ㅜ': 'n', 'ㅡ': 'm',
              'ㅃ': 'q', 'ㅉ': 'w', 'ㄸ': 'e', 'ㄲ': 'r', 'ㅆ': 't', 'ㅒ': 'o', 'ㅖ': 'p'};
  var HEADS = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ';
  var REPLAY_QUIET = 300, REPLAY_MAX = 2000;

  function esc(s){ return String(s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }

  /* 두벌식 자리의 영문 — 조합된 글자면 첫 자모를 쓴다. 한글이 아니면 그대로 */
  function jamoToLatin(c){
    var n = c ? c.charCodeAt(0) : 0;
    if (n >= 0xAC00 && n <= 0xD7A3) c = HEADS.charAt(Math.floor((n - 0xAC00) / 588));
    return JAMO[c] || c;
  }

  /* Ctrl 과 함께 누른 글자 → 보낼 글자, 그런 것이 없으면 빈 글 */
  function ctrlOf(c){
    c = jamoToLatin(c || '').toUpperCase();
    if (c.length !== 1) return '';
    if (c === '?' || c === '8') return '\x7f';
    c = {' ': '@', '2': '@', '3': '[', '4': '\\', '5': ']', '6': '^', '7': '_', '-': '_', '/': '_'}[c] || c;
    var n = c.charCodeAt(0);
    return n >= 64 && n <= 95 ? String.fromCharCode(n - 64) : '';
  }

  /* 글을 `max` 자씩 — 두 자리를 쓰는 글자(이모지 등)를 반으로 안 자른다 */
  function chunks(s, max){
    var out = [];
    for (var i = 0; i < s.length;) {
      var n = Math.min(max, s.length - i), c = s.charCodeAt(i + n - 1);
      if (i + n < s.length && n > 1 && c >= 0xD800 && c < 0xDC00) n--;
      out.push(s.slice(i, i + n));
      i += n;
    }
    return out;
  }

  /* 붙여 넣거나 글 칸으로 보내는 글에서 제어 글자를 뺀다(탭과 줄 바꿈만 남긴다) — 끝 표지나 ^C 가 들어 있으면 셸이 묶음 붙여넣기를 그만두고
     그 뒤를 친 글로 받아 돌린다. 글쇠는 여기를 안 거친다 */
  function clean(s){ return String(s).replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]/g, ''); }

  function two(n){ return (n < 10 ? '0' : '') + n; }

  /* epoch 초 → `18:52`, 오늘이 아니면 `12-31 18:52` */
  function clock(sec, now){
    var d = new Date(sec * 1000), t = now || new Date(), h = two(d.getHours()) + ':' + two(d.getMinutes());
    return d.toDateString() === t.toDateString() ? h : two(d.getMonth() + 1) + '-' + two(d.getDate()) + ' ' + h;
  }

  /* 채널이 끝난 뒤의 형편 — `m` 은 마지막 말(없으면 다시 잇다가 그만둔 것), `ever` 는 한 번이라도 이어졌나 */
  function after(m, ever){
    if (!m) return 'gone';
    if (m.t === 'taken') return 'moved';
    if (m.t === 'full') return 'full';
    if (m.t === 'fail') return {pc: 'nopc', launch: 'nolaunch', token: 'token', off: 'off', domain: 'nodom', device: ever ? 'cut' : 'fresh'}[m.why] || 'nolaunch';
    return {idle: 'idle', keep: 'kept', 'long': 'long', device: 'cut', off: 'off', unreach: 'dead'}[m.why] || 'ended';
  }

  function quietOf(sec){ return sec >= 3600 ? Math.floor(sec / 3600) + '시간째' : sec >= 60 ? Math.floor(sec / 60) + '분째' : sec + '초째'; }

  /* 아래 띠의 글 — 할 일이 있을 때만, 없으면 null. {tone, icon, head, text, acts: [[동작, 글, {c: 꼴, i: 그림}]]}. 글은 이스케이프 전이고 `name` 만 굵게 선다 */
  function barText(f){
    var n = f.pc, shut = ['close', '창 닫기'], again = ['retry', '다시 잇기', {i: 'refresh', c: 'pri'}], anew = ['renew', '새로 열기', {c: 'pri'}];
    var tmux = '조용히 오래 도는 명령은 tmux 안에서 돌린다';
    function B(tone, icon, head, text, acts, name){ return {tone: tone, icon: icon, head: head, text: text, acts: acts, name: name || ''}; }
    switch (f.st) {
      case 'connecting': return B('', 'progress_activity', n + ' 에 잇는 중', '15초 안에 안 이어지면 까닭을 보인다', [['close', '그만두기']]);
      case 'lost': return B('wr', 'sync', '연결이 끊겨 다시 잇는 중', '셸은 ' + n + ' 에서 그대로 돈다. 이어질 때까지 치는 글은 버려진다', [['retry', '지금 다시 잇기', {i: 'refresh'}]]);
      case 'dead': return f.ssh ? B('dg', 'report_problem', n + ' 에 안 닿았거나 로그인이 안 됐다', 'PC 가 꺼졌거나 망이 끊겼거나 비밀번호가 틀린 것이다. 위 글에 까닭이 있으면 그것이 맞다', [shut, again])
        : B('dg', 'report_problem', n + ' 에 닿지 않는다', '15초 동안 답이 없었다. PC 가 꺼졌거나 망이 끊긴 것이다', [shut, again]);
      case 'gone': return B('dg', 'report_problem', f.keep + '분 동안 못 이어 멈췄다', '그사이 셸이 닫혔을 수 있다. 닫혔으면 새 셸이 열린다', [shut, again]);
      case 'cut': return B('wr', 'lock', '이 기기의 허락이 끊겼다', '열려 있던 셸도 닫혔다 · ' + f.at, [shut, ['repair', '다시 허락받기']]);
      case 'full': return B('wr', 'stop_circle', '산 셸이 여덟이라 더 못 연다', '가장 오래 조용한 것은 ' + f.other + ' 로 ' + quietOf(f.quiet) + '다. 거기서 돌던 것도 끝난다',
                            [['close', '그만'], ['evict', f.other + ' 셸 끝내고 열기', {c: 'dg'}]]);
      case 'ended': return B('', 'stop_circle', '셸이 끝났다', f.at + ' 에 끝남', [shut, anew]);
      case 'idle': return B('', 'stop_circle', (f.idle ? f.idle + '분 동안 ' : '오래 ') + '안 써서 닫았다', '글쇠도 화면 글도 없었다. ' + tmux, [shut, anew]);
      case 'kept': return B('', 'stop_circle', '보는 창이 ' + f.keep + '분 동안 없어 닫았다', tmux, [shut, anew]);
      case 'long': return B('', 'stop_circle', '보는 창이 12시간 동안 없어 닫았다', tmux, [shut, anew]);
      case 'moved': return B('wr', 'sync', '다른 기기가 이 셸을 이어 쓴다', (f.by || '다른 기기') + ' 쪽이 넘겨받았다. 셸 하나는 한 기기에서만 친다', [shut, ['take', '여기로 가져오기', {c: 'pri'}]]);
      case 'nopc': return B('dg', 'report_problem', n + ' 은 목록에 없다', '이름이 바뀌었거나 목록에서 지운 PC 다', [shut]);
      case 'nolaunch': return B('dg', 'report_problem', '셸을 못 띄웠다', '관제소 PC 가 터미널을 못 띄웠다. 잠시 뒤 다시 해 본다', [shut, again]);
      case 'token': return B('wr', 'sync', '화면을 다시 열어야 한다', '관제소가 바뀌어 이 화면으로는 더 못 잇는다', [shut, ['reload', '다시 열기', {c: 'pri'}]]);
      case 'live': case 'back': break;
      default: return null;
    }
    if (f.kill) return B('dg', 'stop_circle', '셸을 끝낼까', ' 에서 돌던 것도 함께 끝난다. 되돌릴 수 없다', [['kill-no', '그만'], ['kill-yes', '셸 끝내기', {c: 'dg'}]], f.full);
    if (f.soon != null) {
      var m = Math.max(1, Math.ceil(f.soon / 60)), been = f.idle - m;
      return B('wr', 'schedule', m + '분 뒤 이 셸을 닫는다', (been > 0 ? been + '분째 ' : '') + '글쇠도 화면 글도 없다. ' + tmux, [['stay', '계속 쓰기']]);
    }
    if (f.pick) return B('', 'content_copy', '위 글을 길게 눌러 고른다', f.copied || '고른 뒤 뜨는 「복사」를 누른다', [['pick-all', '모두 복사'], ['pick-no', '그만']]);
    return null;
  }

  /* 화면 글을 xterm 에 붓는다 → {clear(), on(말), out(자리, 바이트, 끊김), replaying()}. 바이트를 글로 바꾸지 않는다 — 한 글자가 둘로 잘려 온다.
     끊겼으면 먼저 비운다(ESC c 를 같은 줄에 세워, 아직 안 그린 앞 글 뒤에 듣게 한다).
     하던 셸을 다시 그리는 동안은 `replaying` 이 참이다 — 앞 창이 이미 답한 물음(커서 자리, 단말 종류)에 또 답하면 그 답이 셸에 친 글이 된다. */
  function pour(term){
    var fresh = true, replay = false, quiet = null, cap = null;
    function done(){ clearTimeout(quiet); clearTimeout(cap); replay = false; }
    return {
      clear: function(){ done(); term.write(new Uint8Array([27, 99])); },
      on: function(m){ fresh = !!m.fresh; },
      out: function(from, bytes, cut){
        if (cut) {
          done();
          term.write(new Uint8Array([27, 99]));
          if (!fresh) { replay = true; cap = setTimeout(done, REPLAY_MAX); }
        }
        if (!replay) return term.write(bytes);
        clearTimeout(quiet);
        term.write(bytes, function(){ if (replay) { clearTimeout(quiet); quiet = setTimeout(done, REPLAY_QUIET); } });
      },
      replaying: function(){ return replay; }
    };
  }

  var pure = {ctrlOf: ctrlOf, jamoToLatin: jamoToLatin, chunks: chunks, clean: clean, clock: clock, after: after, barText: barText, pour: pour};
  if (typeof module !== 'undefined' && module.exports) module.exports = {pure: pure};
  if (typeof document === 'undefined') return;

  /* ── 화면 ── */
  var W = root, D = document, el = D.getElementById('term');
  W.wdTerm = {pure: pure};
  if (!el) return;
  function q(s, r){ return (r || el).querySelector(s); }
  function goPcs(){ W.location.href = (W.WD_BASE || '') + '/infra/pc'; }

  /* 스크립트가 연 창이면 닫히고, 아니면 현황의 PC 로 간다 */
  function shutWin(){ W.close(); setTimeout(function(){ goPcs(); }, 150); }

  if (el.hasAttribute('data-closed')) {
    el.addEventListener('click', function(e){ if (e.target.closest('[data-act=close]')) shutWin(); });
    var away = false;
    D.addEventListener('visibilitychange', function(){ if (D.hidden) away = true; else if (away) W.location.reload(); });
    return;
  }

  var cfg = JSON.parse(el.getAttribute('data-cfg')), T = W.wdTermWire, F = W.esqFeel || {K: {hold: 500, buzz: 10}, buzz: function(){}};
  var REP = 80, POLL = 3000;                              /* 화살표 되풀이 간격, 허락하는 쪽이 열렸나 묻는 간격 — 근거 없음(경험값) */
  var FZ = {desk: [10, 24, 14], ph: [9, 20, 12]};         /* 글자 크기 — 가장 작게, 가장 크게, 처음 */
  var CHIP = {live: ['ok', 'check_circle', '이어짐'], back: ['ok', 'check_circle', '이어짐'], connecting: ['mut', 'progress_activity', '잇는 중'],
              lost: ['wr', 'sync', '끊김'], moved: ['wr', 'sync', '끊김'], dead: ['dg', 'report_problem', '안 닿음'], gone: ['dg', 'report_problem', '끊김'],
              ended: ['mut', 'stop_circle', '끝남'], idle: ['mut', 'stop_circle', '끝남'], kept: ['mut', 'stop_circle', '끝남'], 'long': ['mut', 'stop_circle', '끝남'],
              cut: ['wr', 'lock', '허락 전'], full: ['mut', 'stop_circle', '못 엶'], nopc: ['dg', 'report_problem', '못 엶'], nolaunch: ['dg', 'report_problem', '못 엶'],
              token: ['wr', 'sync', '끊김']};
  var ASK = {bad: '숫자가 달라 버렸다. 「숫자 받기」를 다시 누른다. 1번은 다시 안 해도 된다', spent: '세 번을 다 써서 닫혔다. 1번부터 다시 한다',
             late: '5분이 지나 닫혔다. 1번부터 다시 한다', shut: '1번이 닫혔다. 1번부터 다시 한다', closed: '허락하는 쪽에서 닫혔다. 1번부터 다시 한다',
             wait: '이 브라우저가 5분 안에 숫자를 세 번 받았다. {때} 부터 다시 받을 수 있다',
             far: '관제소에 닿지 못했다. 잠시 뒤 다시 누른다', token: '화면이 묵었다. 이 화면을 새로 고친 뒤 다시 누른다',
             store: '이 브라우저에는 열쇠를 못 둔다. 사생활 보호 창이면 보통 창에서 연다', no: '여기서는 허락하지 못한다. 이 화면을 새로 고친 뒤 다시 누른다'};
  var host = q('[data-host]'), scr = q('[data-scr]'), dock = q('[data-foot]'), menuAt = q('[data-menu]');
  var mq = W.matchMedia(cfg.mq), appwin = W.matchMedia('(display-mode: standalone)').matches;
  var S = {st: cfg.way === 'nodom' ? 'gate' : 'connecting', gate: cfg.way === 'nodom' ? 'nodom' : '', menu: false, kill: false, drawer: false, pick: false, ctrl: false,
           mask: false, echo: true, alt: false, soon: null, fzo: false, draft: '', note: '', copied: '', said: null, ever: false, took: false, since: 0, fresh: true, at: ''};
  var term = null, fit = null, pipe = null, ch = null, eat = 0, noteT = null, held = false, prev = '', composing = false;

  function ph(){ return D.body.classList.contains('ph'); }
  function live(){ return S.st === 'live' || S.st === 'back'; }
  function icon(n){ return '<span class="msr' + (n === 'progress_activity' ? ' spin' : '') + '" aria-hidden="true">' + n + '</span>'; }
  function btn(act, text, o){ o = o || {}; return '<button type="button" class="ptm-b' + (o.c ? ' ' + o.c : '') + '" data-act="' + act + '">' + (o.i ? icon(o.i) : '') + esc(text) + '</button>'; }
  function css(name){ return W.getComputedStyle(D.body).getPropertyValue(name).trim(); }
  function masked(){ return S.mask || S.echo === false; }

  /* ── 글자 크기와 색 ── */
  function fzKey(){ return ph() ? 'ph' : 'desk'; }
  function fz(){
    var r = FZ[fzKey()], v = 0;
    try { v = +W.localStorage.getItem('wd-term-fz-' + fzKey()); } catch (e) {}
    return v >= r[0] && v <= r[1] ? v : r[2];
  }
  function zoom(d){
    var r = FZ[fzKey()], v = Math.max(r[0], Math.min(r[1], fz() + d));
    try { W.localStorage.setItem('wd-term-fz-' + fzKey(), v); } catch (e) {}
    look(); draw();
  }

  /* 줄 높이 — 글자 크기의 1.3배(폰 1.34배). xterm 은 글꼴 높이의 배수로 받으므로 글꼴을 재어 나눈다 */
  function lineOf(size, mono){
    var c = D.createElement('canvas').getContext('2d');
    c.font = size + 'px ' + mono;
    var m = c.measureText('W'), h = Math.ceil(m.fontBoundingBoxAscent + m.fontBoundingBoxDescent);
    return h ? Math.max(1, Math.round(size * (ph() ? 1.34 : 1.3)) / h + 0.001) : 1;
  }
  function theme(){
    var t = {background: css('--surface'), foreground: css('--text'), cursor: css('--text'), cursorAccent: css('--surface'),
             selectionBackground: css('--accent') + '4d', selectionInactiveBackground: css('--accent') + '33', overviewRulerBorder: '#00000000',
             scrollbarSliderBackground: css('--muted') + '59', scrollbarSliderHoverBackground: css('--muted') + '8c', scrollbarSliderActiveBackground: css('--muted') + 'b3'};
    ['black', 'red', 'green', 'yellow', 'blue', 'magenta', 'cyan', 'white'].forEach(function(n, i){
      t[n] = css('--t' + i);
      t['bright' + n.charAt(0).toUpperCase() + n.slice(1)] = css('--t' + (i + 8));
    });
    return t;
  }
  function look(){
    if (!term) return;
    var mono = css('--ptm-mono'), size = fz();
    term.options.fontFamily = mono; term.options.fontSize = size; term.options.lineHeight = lineOf(size, mono);
    term.options.overviewRuler = {width: ph() ? 4 : 10};
    term.options.theme = theme();
    sized();
  }
  /* 닫기 예고의 띠가 터미널을 줄여도 칸 수는 그대로 둔다 — 크기를 보내면 셸이 줄을 다시 그리고, 그 글이 「쓰는 중」으로 세어져 예고가 저절로 풀린다.
     대신 커서가 띠에 가리면 그만큼만 올려 보인다 */
  function sized(){
    if (!term || S.st === 'gate') return;
    if (live() && S.soon) {
      var cell = host.querySelector('.xterm-screen').clientHeight / term.rows, b = term.buffer.active;
      host.scrollTop = b.viewportY === b.baseY ? Math.max(0, Math.ceil((b.cursorY + 1) * cell) - host.clientHeight) : 0;
      held = true;
      return;
    }
    host.scrollTop = 0; held = false;
    fit.fit();
    if (ch && ch.size) ch.size(term.cols, term.rows);
  }

  /* ── 터미널 ── */
  async function build(){
    var mono = css('--ptm-mono'), size = fz();
    if (D.fonts && D.fonts.load) await Promise.race([D.fonts.load(size + 'px ' + mono, 'W한').catch(function(){}), new Promise(function(ok){ setTimeout(ok, 1500); })]);
    W.Terminal.strings.promptLabel = cfg.pc + ' 터미널 입력';
    term = new W.Terminal({fontFamily: mono, fontSize: size, lineHeight: lineOf(size, mono), scrollback: 5000, theme: theme(), minimumContrastRatio: 4.5,
      overviewRuler: {width: ph() ? 4 : 10}, logLevel: 'off',
      linkHandler: {activate: function(e, uri){ if (W.confirm('이 주소를 새 탭으로 연다.\n' + uri)) W.open(uri, '_blank', 'noopener,noreferrer'); }}});
    fit = new W.FitAddon.FitAddon();
    term.loadAddon(fit);
    pipe = pour(term);
    /* 다시 그리는 글 속의 물음에는 답하지 않는다(`pour`) */
    function mute(){ return pipe.replaying(); }
    [{final: 'c'}, {prefix: '>', final: 'c'}, {prefix: '=', final: 'c'}, {final: 'n'}, {prefix: '?', final: 'n'}, {final: 't'}, {intermediates: '$', final: 'p'},
     {prefix: '?', intermediates: '$', final: 'p'}, {prefix: '>', final: 'q'}].forEach(function(id){ term.parser.registerCsiHandler(id, mute); });
    term.parser.registerDcsHandler({intermediates: '$', final: 'q'}, mute);
    [4, 10, 11, 12].forEach(function(n){ term.parser.registerOscHandler(n, function(d){ return mute() && d.indexOf('?') >= 0; }); });
    term.open(host);
    term.write('\x1b[?47l');                               /* 보통 화면이라 바뀌는 것은 없고 커서만 선다 — xterm 은 포커스를 받기 전에는 커서를 안 그리는데 폰은 끝내 안 받는다 */
    term.onData(function(s){
      if (Date.now() < eat && /^[\u3131-\u318e\uac00-\ud7a3]+$/.test(s)) return;      /* 「Ctrl 과 글자 보내기」로 쓴 한글이 조합을 마치고 또 온 것 */
      if (pipe.replaying() && (s === '\x1b[I' || s === '\x1b[O')) return;              /* 다시 그리는 글이 포커스 알림을 켜면 xterm 이 곧바로 답한다 */
      put(s);
    });
    term.onBinary(put);
    term.buffer.onBufferChange(function(b){ S.alt = b.type === 'alternate'; draw(); });
    new W.ResizeObserver(function(){ sized(); }).observe(host);
    phone();
  }

  function put(s){
    if (!live() || !ch) return;
    chunks(s, 16384).forEach(function(c){ ch.key(c); });
    if (S.soon) { S.soon = null; draw(); }
  }
  function seen(){ S.took = false; if (S.st === 'back') { S.st = 'live'; draw(); } }
  function paste(text){ text = clean(text); if (text && live()) { seen(); term.paste(text); } }

  /* ── 채널 ── */
  function start(o){
    o = o || {};
    if (ch) ch.close();
    S.said = null; S.took = !!o.took; S.soon = null; S.echo = true; S.note = '';
    S.menu = S.kill = S.drawer = S.pick = S.ctrl = S.mask = S.fzo = false;
    S.st = 'connecting'; S.gate = '';
    draw();                                               /* 먼저 그린다 — 허락 글이 걷혀야 칸 수를 잰다 */
    pipe.clear();                                         /* 사람이 새로 이은 것이라 셸이 쥔 글을 처음부터 다시 받는다. 안 비우면 새 셸이 무엇을 낼 때까지 옛 글이 남는다 */
    fit.fit();
    wire(T.connect({pc: cfg.pc, fresh: !!o.fresh, size: [term.cols, term.rows]}));
  }
  function wire(c){
    ch = c;
    c.on('out', function(from, bytes, cut){ if (c === ch) pipe.out(from, bytes, cut); });
    c.on('msg', function(m){ if (c === ch) heard(m); });
    c.on('state', function(s){ if (c === ch) turned(s); });
    c.hide(D.hidden);
  }
  function heard(m){
    if (m.t === 'on') {
      pipe.on(m);
      S.ever = true; S.since = m.since; S.fresh = m.fresh; S.echo = true; S.soon = null;
      if (typeof m.keep === 'number') cfg.keep = m.keep;
    } else if (m.t === 'echo') S.echo = m.on;
    else if (m.t === 'soon') S.soon = m.left === null ? null : {until: Date.now() + m.left * 1000};
    else { S.said = m; return; }
    draw();
  }
  function turned(s){
    if (s === 'on') S.st = S.fresh ? 'live' : 'back';
    else if (s === 'lost') { S.st = 'lost'; S.took = false; }      /* 저절로 다시 이은 것은 넘겨받은 것이 아니다 */
    else if (s === 'unreach') S.st = 'dead';
    else if (s === 'stopped') S.st = after(S.said, S.ever);
    if (!live()) { S.menu = S.kill = S.drawer = S.pick = S.ctrl = S.mask = false; S.soon = null; S.at = clock(Date.now() / 1000); }
    if (S.st === 'off' || S.st === 'nodom') return gate(S.st);
    if (S.st === 'fresh') return repair();                /* 관제소가 이 기기를 모른다 — 연 셸이 없었으니 「끊겼다」가 아니라 허락부터다 */
    draw();
  }

  /* 산 셸이 여덟일 때 — 가장 오래 조용한 것에 잠깐 붙어 끝내고 연다 */
  function evict(pc){
    var c = T.connect({pc: pc, size: [term.cols, term.rows]});
    S.st = 'connecting'; S.said = null;
    ch.close(); ch = c;
    draw();
    c.on('state', function(s){ if (c !== ch) return; if (s === 'on') c.end(); else if (s === 'stopped' || s === 'unreach') start(); });
  }

  /* ── 허락 ── `asked` 는 사람이 눌러서 온 것이다 — 그때만 단추가 포커스를 받는다(`focus`) */
  var ASK_SPAN = 300 * 1000;                              /* `termwire.js` 의 ASKED_MS */
  var open = false, until = 0, asking = null, asks = [], blocked = 0, told = '', typedAt = 0;
  D.addEventListener('keydown', function(){ typedAt = Date.now(); }, true);
  function gate(name, asked){ if (ch) { ch.close(); ch = null; } S.st = 'gate'; S.gate = name; S.asked = !!asked; draw(); if (name === 'pair') poll(); }
  async function repair(asked){ try { await T.forget(); } catch (e) {} say(''); gate('pair', asked); }
  function say(key){
    told = key;
    var at = q('[data-gate=pair] [data-say]');
    if (at) at.innerHTML = ASK[key] ? '<p class="ptm-say wr" role="alert">' + icon('report_problem') + '<span>' + ASK[key].replace('{때}', clock(Math.ceil(blocked / 60000) * 60)) + '</span></p>' : '';
  }
  function fault(e){ if (e && e.status === 404) return gate('off'); say(e && e.status === 403 ? 'token' : e && 'status' in e ? 'far' : 'store'); }
  function waiting(r){
    var at = q('[data-wait]'), was = open;
    if (!at) return;
    until = Date.now() + r.left * 1000;
    if (Date.now() < blocked) return veil();
    if (blocked) { blocked = 0; say(''); }
    open = r.open && r.left_tries > 0;
    if (open && !was && /^(spent|late|shut|closed)$/.test(told)) say('');      /* 다시 열렸으니 닫혔다는 말은 지났다. 다른 말은 아직 맞다 */
    if (open !== was || !at.firstChild) {
      at.innerHTML = open
        ? '<p class="ptm-say ok" role="status">' + icon('check_circle') + '<span>1번이 됐다 · <span class="ptm-n" data-left></span> 안에 「숫자 받기」를 누른다</span></p>'
        : '<p class="ptm-say mut" role="status">' + icon('progress_activity') + '<span>1번을 기다리는 중이다. 되면 여기에 「숫자 받기」가 뜬다</span></p>';
      q('[data-open]').hidden = !open; q('[data-shut]').hidden = open;
      /* 막 치고 있었으면 단추 대신 그 칸이 받는다(Tab 한 번이면 단추) — 치던 빈칸이 세 번 가운데 하나를 쓰지 않게 */
      if (open) q(Date.now() - typedAt < 2000 ? '[data-gate=pair]' : '[data-act=ask]').focus();
    }
    tick();
  }
  async function poll(){
    if (S.gate !== 'pair' || cfg.way === 'near' || D.hidden) return;
    try { waiting(await T.pairState()); } catch (e) { if (S.gate === 'pair' && e.status === 404) gate('off'); }
  }
  /* 세 번을 다 썼으면 때를 말하고 단추를 걷는다. 셈은 브라우저에 있어 첫 것이 언제였는지는 이 창이 센 것만 알고, 모르면 가장 늦은 때를 말한다 */
  function hold(){
    var now = Date.now(), mine = asks.filter(function(t){ return now - t < ASK_SPAN; });
    blocked = (mine.length >= 3 ? mine[mine.length - 3] : now) + ASK_SPAN + 2000;
    veil();
  }
  function veil(){ q('[data-wait]').textContent = ''; q('[data-open]').hidden = q('[data-shut]').hidden = true; }
  /* 그만둔 청함은 1초쯤 뒤에야 돌아온다 — 아직 제 차례(`asking`)일 때만 화면을 만진다 */
  async function ask(){
    if (asking) return;
    var mine = asking = new AbortController(), left = null, r = null, got;
    function over(){ return asking !== mine; }
    say('');
    try {
      got = await T.pairAsk(function(d){
        asks.push(Date.now());
        if (over()) return;
        var c = q('[data-code]');
        c.textContent = d.slice(0, 3) + ' ' + d.slice(3);
        c.setAttribute('aria-label', d.split('').join(' '));
        gate('code'); tick();
        T.pairState().then(function(r){ if (r.open) left = r.left_tries; }).catch(function(){});      /* 닫힌 뒤에는 남은 청함이 늘 0 이라, 다 쓴 것과 저쪽이 그만둔 것을 지금 가른다 */
      }, mine.signal);
      /* 「그만」 직후에 온 허락 — 열쇠는 이미 이 브라우저에 남았다. 새 청함이 떠 있으면 건드리지 않는다 */
      if (over()) { if (got === 'ok' && !asking && S.st === 'gate' && S.gate === 'pair') start(); return; }
      if (got === 'no') {
        var late = Date.now() >= until - 1500;
        r = await T.pairState();
        if (over()) return;
        got = r.open && r.left_tries > 0 ? 'bad' : late ? 'late' : r.open || left === 0 ? 'spent' : left ? 'closed' : 'shut';
      }
    } catch (e) { if (over()) return; asking = null; gate('pair', true); fault(e); return; }
    asking = null;
    q('[data-code]').textContent = '';
    if (got === 'ok') return start();
    if (got === 'wait') hold();
    else if (r || got === 'shut') waiting(r || {open: false, left: 0, left_tries: 0});      /* 「닫혔다」와 「누른다」가 함께 서지 않게 먼저 맞춘다 */
    gate('pair', true); say(got);
  }
  async function self(){
    say('');
    try { if (await T.pairSelf('') === 'ok') return start(); say('no'); } catch (e) { fault(e); }
  }

  /* ── 그리기 ── */
  function facts(){
    var m = S.said || {};
    return {st: S.st, pc: cfg.pc, full: cfg.full, keep: cfg.keep, idle: cfg.idle, at: S.at, by: m.by, ssh: m.why === 'unreach', other: m.pc, quiet: m.quiet || 0,
            kill: S.kill, soon: S.soon ? Math.max(0, (S.soon.until - Date.now()) / 1000) : null, pick: S.pick, copied: S.copied};
  }
  function barHtml(b){
    return '<div class="ptm-bar ' + b.tone + '" role="status">' + icon(b.icon) + '<div class="g"><b>' + esc(b.head) + '</b><span class="ptm-s">'
      + (b.name ? '<b>' + esc(b.name) + '</b>' : '') + esc(b.text) + '</span></div><div class="ptm-acts">'
      + b.acts.map(function(a){ return btn(a[0], a[1], a[2]); }).join('') + '</div></div>';
  }
  var drawn = '', shape = '';
  function draw(){
    var phone = ph(), b = S.st === 'gate' ? null : barText(facts()), c = CHIP[S.st], since = S.st === 'back' ? clock(S.since) : '', at = q('[data-since]');
    el.setAttribute('data-st', S.st);
    if (term) term.options.cursorInactiveStyle = phone && live() ? 'block' : live() || S.st === 'lost' ? 'outline' : 'none';      /* 폰은 글 칸이 포커스를 쥔 채로 이 커서 자리에 친다 */
    el.querySelectorAll('[data-gate]').forEach(function(g){ g.hidden = S.st !== 'gate' || g.getAttribute('data-gate') !== S.gate; });
    set(q('[data-chip]'), c ? 'ptm-st ' + c[0] : 'ptm-st', c ? icon(c[1]) + (phone && since ? esc(since) + ' 셸 ' : '') + c[2] : '');
    at.textContent = since ? (at.previousElementSibling.textContent ? ' · ' : '') + since + ' 에 연 셸을 ' + (S.took ? '넘겨받았다' : '이었다') : '';
    q('[data-keys]').textContent = S.ctrl ? 'Ctrl 과 보낼 글자를 누른다 · Esc 로 그만' : S.note || (appwin ? '' : 'Ctrl+W 는 창 닫기 · ') + '관제소 메뉴 Ctrl+Shift+K';
    q('[data-keys]').toggleAttribute('data-idle', !S.ctrl && !S.note);      /* 좁은 창은 쉬는 안내만 감춘다 */
    if (b) { b = barHtml(b); if (drawn !== b) { stash(); dock.innerHTML = drawn = b; } }
    else if (phone && live()) { if (drawn !== 'phone') { dock.innerHTML = phoneDock(); drawn = 'phone'; var i = q('.ptm-in'); fill(i, S.draft); grow(i); } redock(); }
    else if (drawn) { stash(); dock.innerHTML = drawn = ''; }
    menu(); picking();
    if (held && !(live() && S.soon)) sized();
    if (phone && W.wdBack) W.wdBack.panel(dock, shutLayers, layered);
    var now = [S.st, S.gate, S.kill, S.pick, S.menu].join();
    if (now !== shape) { shape = now; focus(); }
  }
  function set(e, cls, html){ if (e.className !== cls) e.className = cls; if (e.innerHTML !== html) e.innerHTML = html; }
  function layered(){ return live() && (S.drawer || S.pick || S.kill); }
  function shutLayers(){ S.drawer = S.pick = S.kill = S.fzo = false; draw(); }

  /* 사람이 시키지 않은 바뀜(잇는 중, 끊김, 넘겨감, 끝남)은 띠를 담은 칸이 포커스를 받는다 — 단추가 받으면 치던 글의 빈칸이나 Enter 가 그것을 누른다.
     거기서 Tab 한 번이면 첫 단추다. 터미널에 남기면 xterm 이 Tab 을 먹는다. 닫기 예고는 아무 글쇠나 풀어야 해서 터미널에 둔다(판단 15) */
  function focus(){
    var e = null;
    if (S.st === 'gate') e = S.asked && shown('[data-gate=' + S.gate + '] .pri') || q('[data-gate=' + S.gate + ']');
    else if (S.menu) e = q('.ptm-menu button');
    else if (live() && !S.kill && !S.pick) { if (!ph()) term.focus(); return; }
    else e = S.kill ? q('[data-act=kill-no]') : S.pick ? q('.ptm-bar button') : dock;
    if (e) e.focus({preventScroll: true});
  }
  function shown(s){ return [].filter.call(el.querySelectorAll(s), function(e){ return e.offsetParent !== null; })[0]; }

  /* 관제소 메뉴 */
  function menu(){
    q('[data-act=menu]').setAttribute('aria-expanded', String(S.menu));
    if (!S.menu) { menuAt.textContent = ''; return; }
    function row(act, text, hint, v, cls){
      return '<button type="button" role="menuitem"' + (cls ? ' class="' + cls + '"' : '') + ' data-act="' + act + '"' + (v ? ' data-v="' + esc(v) + '"' : '') + '>' + esc(text)
        + (hint ? '<span class="ptm-s">' + esc(hint) + '</span>' : '') + '</button>';
    }
    var at = [].indexOf.call(menuAt.querySelectorAll('button'), D.activeElement);
    menuAt.innerHTML = '<div class="ptm-menu" role="menu" aria-label="관제소 메뉴">'
      + (cfg.others.length ? '<p class="hd ptm-s">다른 PC — 그 PC 의 창이 따로 열린다</p>' + cfg.others.map(function(p){ return row('open', p.n, p.h, p.n); }).join('') + '<hr>' : '')
      + row('m-copy', '고른 글 복사', 'Ctrl+Shift+C') + (live() ? row('m-paste', '붙여넣기', 'Ctrl+Shift+V') : '') + row('fz+', '글자 크게', '지금 ' + fz()) + row('fz-', '글자 작게')
      + (appwin || !live() ? '' : row('m-ctrl', 'Ctrl 과 글자 보내기', 'Ctrl+W·T·N 은 크롬이 먼저 받는다')) + '<hr>'
      + row('leave', '창 닫고 관제소로', live() ? '셸은 ' + cfg.keep + '분 더 돈다' : '') + (live() ? row('kill', '셸 끝내기…', '', '', 'dg') : '') + '</div>';
    if (at >= 0) menuAt.querySelectorAll('button')[at].focus();
  }

  /* ── 폰의 글쇠 줄과 글 칸 ── */
  var KEYS = [['Esc', 'Esc'], ['Tab', 'Tab'], ['C-c', 'Ctrl C'], ['Up', 'expand_less', '위'], ['Down', 'expand_more', '아래'], ['Left', 'chevron_left', '왼쪽'], ['Right', 'chevron_right', '오른쪽']];
  var MORE = [['C-d', 'Ctrl D', '입력 끝'], ['C-z', 'Ctrl Z', '잠시 멈춤'], ['C-r', 'Ctrl R', '지난 명령'], ['C-l', 'Ctrl L', '화면 비움'], ['C-u', 'Ctrl U', '줄 지움'],
              ['PgUp', 'PgUp', '앞 쪽'], ['PgDn', 'PgDn', '뒤 쪽']];
  function phoneDock(){
    return '<div class="ptm-kb" role="toolbar" aria-label="글쇠">' + KEYS.map(function(k){
      return '<button type="button" data-key="' + k[0] + '"' + (k[2] ? ' aria-label="' + k[2] + ' 화살표"' : '') + '>' + (k[2] ? icon(k[1]) : k[1]) + '</button>';
    }).join('') + '</div><form class="ptm-comp" data-comp autocomplete="off"><button type="button" class="plus" data-act="drawer" aria-label="글쇠 더 보기">' + icon('add') + '</button>'
      + field(false) + '<button type="submit" class="send"></button></form><div data-drw></div>';
  }
  function field(pass){
    return pass ? '<input type="password" class="ptm-in" aria-label="비밀번호" autocomplete="off" enterkeyhint="send">'
      : '<textarea class="ptm-in" rows="1" aria-label="' + esc(cfg.pc) + ' 에 보낼 글" autocapitalize="off" autocorrect="off" autocomplete="off" spellcheck="false" enterkeyhint="send"></textarea>';
  }
  function drawer(){
    return '<div class="ptm-drw" role="group" aria-label="글쇠 더 보기"><div class="ptm-ks">' + MORE.map(function(k){
      return '<button type="button" data-key="' + k[0] + '"><b>' + k[1] + '</b><span class="ptm-s">' + k[2] + '</span></button>';
    }).join('') + '<button type="button" data-act="ctrl" aria-pressed="' + S.ctrl + '"><b>Ctrl …</b><span class="ptm-s">다음 글자와</span></button></div><div class="ptm-ts">'
      + '<button type="button" data-act="pick">' + icon('content_copy') + '<span class="ptm-s">글 고르기</span></button>'
      + '<button type="button" data-act="mask" aria-pressed="' + masked() + '"' + (S.echo === false ? ' disabled' : '') + '>' + icon('visibility') + '<span class="ptm-s">가려 쓰기</span></button>'
      + '<button type="button" data-act="fz" aria-expanded="' + S.fzo + '">' + icon('format_size') + '<span class="ptm-s">글자 ' + fz() + '</span></button></div>'
      + (S.fzo ? '<div class="ptm-fz"><span>글자 크기</span><button type="button" class="ptm-ib" data-act="fz-" aria-label="글자 작게">' + icon('remove') + '</button><b class="ptm-n">' + fz()
        + '</b><button type="button" class="ptm-ib" data-act="fz+" aria-label="글자 크게">' + icon('add') + '</button></div>' : '')
      + '<p class="ptm-s">뒤로 나가도 셸은 ' + cfg.keep + '분 더 돈다. 다른 PC 는 뒤로 나가서 고른다.</p>' + btn('kill', '셸 끝내기…', {c: 'dg kx'}) + '</div>';
  }
  /* 글 칸에 글을 넣는 것은 이것뿐이다 — `prev` 는 「Ctrl …」로 친 글자를 걷을 때 돌아갈 그 칸의 글이다 */
  function fill(i, v){ i.value = prev = v; }
  /* 열린 한글 조합을 먼저 끝낸다 — 조합 중에 칸을 덮어쓰면 입력기가 쥔 글자를 또 넣는다 */
  function settle(i){ if (!composing) return; i.blur(); composing = false; i.focus({preventScroll: true}); }
  /* 글 칸은 갈아 끼우지 않는다(포커스와 조합이 산다) — 가려 쓰기로 바뀔 때만 바꾼다. 손으로 바꿨으면(`carry`) 글이 따라가고 쓰던 글에는 안 남는다.
     비밀번호 물음으로 저절로 바뀌면 쓰던 글은 따로 남고, 가린 칸에 친 것은 풀릴 때 버린다 */
  function redock(carry){
    var i = q('.ptm-in'), pass = masked(), d = q('[data-drw]'), html = S.drawer ? drawer() : '';
    if ((i.type === 'password') !== pass) {
      var had = D.activeElement === i, t;
      settle(i);
      if (carry) { t = i.value; S.draft = pass ? '' : t; } else t = pass ? '' : S.draft;
      i.value = '';
      i.insertAdjacentHTML('afterend', field(pass)); i.remove(); i = q('.ptm-in');
      fill(i, t);
      if (had) i.focus({preventScroll: true});
    }
    i.placeholder = S.ctrl ? 'Ctrl 과 누를 글자' : pass ? '비밀번호 — 남기지 않는다' : S.alt ? '글자만 간다' : '명령';
    grow(i);
    q('.plus').setAttribute('aria-expanded', String(S.drawer));
    if (!html) d.textContent = '';
    else if (!d.firstChild) d.innerHTML = html;
    else { var n = D.createElement('div'); n.innerHTML = html; if (n.firstChild.innerHTML !== d.firstChild.innerHTML) d.firstChild.innerHTML = n.firstChild.innerHTML; }      /* 다시 미끄러져 들어오지 않게 속만 */
  }
  function stash(){ var i = q('.ptm-in'); if (i && i.type !== 'password') S.draft = i.value; }
  /* 누르면 나가는 것의 이름 — 글이 있든 없든 Enter 까지 간다. 전체 화면 프로그램에 글자를 보낼 때만 다르다 */
  function grow(i){
    if (i.tagName === 'TEXTAREA') { i.style.height = '44px'; i.style.height = Math.min(116, i.scrollHeight + 2) + 'px'; }
    var b = q('.send'), only = S.alt && !!i.value;
    b.textContent = only ? '글자' : 'Enter';
    b.setAttribute('aria-label', only ? '글자만 보내기' : '보내고 Enter');
  }
  function buzz(){ if (F.buzz) F.buzz(); }
  function send(){
    var i = q('.ptm-in'), pass = i.type === 'password', t, only;
    settle(i);
    t = clean(i.value); only = S.alt && !!t;
    fill(i, ''); S.mask = false;
    if (!pass || S.draft && t.indexOf(S.draft) === 0) S.draft = '';      /* 비밀번호가 쓰던 글로 시작하면 그 글은 물음보다 먼저 친 비밀번호의 앞이다 */
    seen();
    if (/[\r\n]/.test(t)) paste(t); else if (t) put(t);
    if (!only) put('\r');
    term.scrollToBottom();
    buzz(); draw();
  }
  function press(k){
    var i = q('.ptm-in'), arrow = {Up: 'A', Down: 'B', Right: 'C', Left: 'D'}[k];
    if (k === 'Tab' && i && i.value) {                    /* Tab 은 쓰던 글을 완성하는 글쇠다. 여러 줄은 붙여넣기로 — 글쇠로 가면 첫 줄이 Enter 없이 돈다 */
      settle(i);
      var t = clean(i.value);
      if (/[\r\n]/.test(t)) paste(t); else put(t);
      fill(i, ''); if (i.type !== 'password') S.draft = ''; grow(i);
    }
    put(arrow ? (term.modes.applicationCursorKeysMode ? '\x1bO' : '\x1b[') + arrow
      : k.slice(0, 2) === 'C-' ? ctrlOf(k.slice(2)) : {Esc: '\x1b', Tab: '\t', PgUp: '\x1b[5~', PgDn: '\x1b[6~'}[k]);
    term.scrollToBottom();
    seen();
  }
  var holdT = null, repT = null, pressed = false;
  function letGo(){ clearTimeout(holdT); clearInterval(repT); el.querySelectorAll('.hot').forEach(function(x){ x.classList.remove('hot'); }); }
  dock.addEventListener('pointerdown', function(e){
    var b = e.target.closest('[data-key]'), k = b && b.getAttribute('data-key');
    if (!b) return;
    e.preventDefault(); letGo(); pressed = true;
    press(k); buzz(); b.classList.add('hot');
    if (/^(Up|Down|Left|Right)$/.test(k)) holdT = setTimeout(function(){ repT = setInterval(function(){ press(k); }, REP); }, F.K.hold);
  });
  ['pointerup', 'pointercancel', 'blur'].forEach(function(t){ W.addEventListener(t, letGo); });
  dock.addEventListener('contextmenu', function(e){ if (e.target.closest('[data-key]')) e.preventDefault(); });
  dock.addEventListener('mousedown', function(e){ if (e.target.closest('[data-key], .send')) e.preventDefault(); });      /* 자판이 안 내려가게 */
  dock.addEventListener('submit', function(e){ e.preventDefault(); send(); });
  dock.addEventListener('beforeinput', function(e){
    if (e.target.matches('.ptm-in') && (e.inputType === 'insertLineBreak' || e.inputType === 'insertParagraph')) { e.preventDefault(); send(); }
  });
  dock.addEventListener('compositionstart', function(){ composing = true; });
  dock.addEventListener('compositionend', function(){ composing = false; });
  dock.addEventListener('input', function(e){
    var i = e.target;
    if (!i.matches('.ptm-in')) return;
    if (S.ctrl && i.value !== prev) {
      var c = ctrlOf(e.data ? e.data.slice(-1) : i.value.slice(-1)), was = prev;
      S.ctrl = false;
      settle(i); fill(i, was);
      if (i.type !== 'password') S.draft = was;
      if (c) put(c);
      seen(); draw();
      return;
    }
    prev = i.value;
    if (i.type !== 'password') S.draft = i.value;
    grow(i);
  });
  dock.addEventListener('focusin', function(e){ if (e.target.matches('.ptm-in') && S.drawer) { S.drawer = S.fzo = false; draw(); } });

  /* 글 고르기 — xterm 은 보이는 줄만 그리므로 들고 있는 글 전부를 한 장으로 펴 놓고 기기의 글 고르기에 맡긴다 */
  function allText(){
    var b = term.buffer.active, out = '', i, l;
    for (i = 0; i < b.length; i++) { l = b.getLine(i); out += (i && !l.isWrapped ? '\n' : '') + l.translateToString(!(b.getLine(i + 1) || {}).isWrapped); }
    return out.replace(/\s+$/, '') + '\n';
  }
  function picking(){
    var p = q('.ptm-pick'), on = S.pick && live();
    if (!on) { if (p) p.remove(); return; }
    if (p) return;
    p = D.createElement('pre');
    p.className = 'ptm-pick'; p.tabIndex = 0;
    p.style.fontSize = fz() + 'px'; p.style.lineHeight = Math.round(fz() * 1.34) + 'px';
    p.textContent = allText();
    scr.appendChild(p);
    var b = term.buffer.active;
    p.scrollTop = b.viewportY >= b.baseY ? p.scrollHeight : p.scrollHeight * b.viewportY / b.length;
  }

  /* 손가락 굴리기 — 손을 떼면 차츰 멎는다. 전체 화면 프로그램과 마우스를 받는 프로그램에는 바퀴로 준다(xterm 이 화살표나 마우스 글로 바꾼다) */
  var touch = null, glide = 0;
  function roll(px, x, y){
    var cell = host.querySelector('.xterm-screen').clientHeight / term.rows || 16;
    touch.rest += px;
    var n = Math.trunc(touch.rest / cell);
    touch.rest -= n * cell;
    if (!n) return;
    if (!S.alt && term.modes.mouseTrackingMode === 'none') return term.scrollLines(n);
    for (var i = Math.abs(n); i--;) host.querySelector('.xterm-screen').dispatchEvent(new W.WheelEvent('wheel', {bubbles: true, cancelable: true, deltaMode: 1, deltaY: n < 0 ? -1 : 1, clientX: x, clientY: y}));
  }
  host.addEventListener('touchstart', function(e){
    W.cancelAnimationFrame(glide);
    touch = ph() && e.touches.length === 1 ? {y: e.touches[0].clientY, x: e.touches[0].clientX, t: e.timeStamp, v: 0, rest: 0, far: 0} : null;
  }, {passive: true});
  host.addEventListener('touchmove', function(e){
    if (!touch) return;
    var p = e.touches[0], d = touch.y - p.clientY, dt = Math.max(1, e.timeStamp - touch.t);
    touch.far += Math.abs(d);
    if (touch.far < 8) return;
    e.preventDefault();
    touch.v = 0.6 * touch.v + 0.4 * d / dt; touch.y = p.clientY; touch.t = e.timeStamp;
    roll(d, p.clientX, p.clientY);
  }, {passive: false});
  host.addEventListener('touchend', function(e){
    var me = touch, last = W.performance.now();
    if (!me || e.timeStamp - me.t > 80 || Math.abs(me.v) < 0.2 || S.alt || W.matchMedia('(prefers-reduced-motion:reduce)').matches) return;
    (function step(){
      glide = W.requestAnimationFrame(function(now){
        if (touch !== me || !live()) return;
        var dt = now - last; last = now;
        me.v *= Math.exp(-dt / 325);
        roll(me.v * dt, me.x, me.y);
        if (Math.abs(me.v) > 0.03) step();
      });
    })();
  });

  /* ── 복사와 붙여넣기 ── */
  async function copy(text){
    if (!text) return false;
    try { await W.navigator.clipboard.writeText(text); return true; } catch (e) {}
    var t = D.createElement('textarea'), was = D.activeElement, ok = false;
    t.value = text; t.readOnly = true; t.setAttribute('data-copy', ''); t.style.cssText = 'position:fixed;opacity:0';
    D.body.appendChild(t); t.select();
    try { ok = D.execCommand('copy'); } catch (e) {}
    t.remove();
    if (was && was.focus) was.focus({preventScroll: true});
    return ok;
  }
  function note(text){ S.note = text; clearTimeout(noteT); noteT = setTimeout(function(){ S.note = ''; draw(); }, 4000); draw(); }
  function copyPicked(){ if (term.hasSelection()) copy(term.getSelection()).then(function(ok){ note(ok ? '고른 글을 복사했다' : '복사하지 못했다'); }); }
  D.addEventListener('paste', function(e){
    if (!term || e.target !== term.textarea) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (e.clipboardData) paste(e.clipboardData.getData('text/plain'));
  }, true);

  /* ── 누름 ── */
  function shutMenu(){ S.menu = false; draw(); }
  function openPc(n){
    var size = el.getAttribute('data-popout-size'), got = W.wdPopout && W.wdPopout.open((W.WD_BASE || '') + '/term?pc=' + encodeURIComponent(n), 'wd-term-' + n, size);
    S.menu = false; S.note = '';
    if (got) draw(); else note('브라우저가 새 창을 막았다');
  }
  var ACT = {
    close: shutWin,
    back: function(){
      if (layered()) return shutLayers();
      if (W.opener || W.history.length < 2) return shutWin();
      W.history.back();
      setTimeout(function(){ goPcs(); }, 800);
    },
    leave: function(){ try { if (W.opener && !W.opener.closed) W.opener.focus(); } catch (e) {} shutWin(); },
    retry: function(){ start(); }, renew: function(){ start({fresh: true}); }, take: function(){ start({took: true}); },
    repair: function(){ repair(true); }, reload: function(){ W.location.reload(); }, evict: function(){ evict(S.said.pc); },
    self: self, ask: ask, unask: function(){ if (asking) asking.abort(); asking = null; q('[data-code]').textContent = ''; gate('pair', true); },
    stay: function(){ ch.touch(); S.soon = null; draw(); if (!ph()) term.focus(); },
    menu: function(){ S.menu = !S.menu; draw(); }, open: openPc,
    'm-copy': function(){ shutMenu(); copyPicked(); },
    'm-paste': function(){ shutMenu(); W.navigator.clipboard.readText().then(paste).catch(function(){ note('브라우저가 막았다. Ctrl+Shift+V 로 붙여 넣는다'); }); },
    'm-ctrl': function(){ S.menu = false; S.ctrl = true; draw(); },
    'fz+': function(){ zoom(1); }, 'fz-': function(){ zoom(-1); }, fz: function(){ S.fzo = !S.fzo; draw(); },
    kill: function(){ stash(); S.menu = S.drawer = S.fzo = false; S.kill = true; draw(); }, 'kill-no': function(){ S.kill = false; draw(); },
    'kill-yes': function(){ S.kill = false; ch.end(); draw(); },
    drawer: function(){ var i = q('.ptm-in'); S.drawer = !S.drawer; S.fzo = false; i.blur(); draw(); },
    ctrl: function(){ S.ctrl = !S.ctrl; S.drawer = false; draw(); q('.ptm-in').focus(); },
    mask: function(){ stash(); S.mask = !S.mask; S.drawer = false; redock(true); draw(); q('.ptm-in').focus(); },
    pick: function(){ stash(); S.pick = true; S.drawer = false; S.copied = ''; draw(); }, 'pick-no': function(){ S.pick = false; draw(); },
    'pick-all': function(){ copy(allText()).then(function(ok){ S.copied = ok ? '모두 복사했다' : '복사하지 못했다'; draw(); }); }
  };
  el.addEventListener('click', function(e){
    var k = e.target.closest('[data-key]'), b = e.target.closest('[data-act]');
    if (k) { if (!pressed) press(k.getAttribute('data-key')); pressed = false; return; }      /* 글쇠로 누른 것 — 손가락은 pointerdown 이 이미 했다 */
    if (b) return ACT[b.getAttribute('data-act')](b.getAttribute('data-v'));
    if (S.menu && !e.target.closest('.ptm-menu')) return shutMenu();
    if (live() && !S.pick && !S.kill && ph() && host.contains(e.target)) q('.ptm-in').focus({preventScroll: true});
  });
  /* 폰은 xterm 의 입력 칸에 포커스를 주지 않는다 */
  host.addEventListener('mousedown', function(e){ if (ph()) { e.preventDefault(); e.stopPropagation(); } }, true);

  /* ── 글쇠 ── 맨 앞에서 관제소의 것만 걷고 나머지는 xterm 에 둔다 */
  function letter(e){ return e.key && e.key.length === 1 && e.key.charCodeAt(0) < 127 ? e.key : /^Key[A-Z]$/.test(e.code) ? e.code.charAt(3) : e.key && e.key.length === 1 ? e.key : ''; }
  D.addEventListener('keydown', function(e){
    if (!term || ph() || e.defaultPrevented || /^(Control|Shift|Alt|Meta)$/.test(e.key)) return;
    var inTerm = e.target === term.textarea, cs = e.ctrlKey && e.shiftKey && !e.altKey && !e.metaKey, c = e.ctrlKey && !e.shiftKey && !e.altKey && !e.metaKey;
    if (S.ctrl) {
      e.preventDefault(); e.stopImmediatePropagation(); S.ctrl = false;
      if (e.key !== 'Escape') {
        if (e.isComposing || e.keyCode === 229) { eat = Date.now() + 200; term.blur(); setTimeout(function(){ term.focus(); }, 0); }      /* 시작된 조합을 끊는다 */
        var got = ctrlOf(letter(e));
        if (got) { put(got); seen(); }
      }
      return draw();
    }
    if (cs && e.code === 'KeyK') { e.preventDefault(); e.stopImmediatePropagation(); if (S.st !== 'gate' && !S.kill) { S.menu = !S.menu; draw(); } return; }
    if (cs && e.code === 'KeyC' || c && e.key === 'Insert') { e.preventDefault(); e.stopImmediatePropagation(); return copyPicked(); }
    if (S.menu) {
      var bs = [].slice.call(menuAt.querySelectorAll('button')), i = bs.indexOf(D.activeElement);
      if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); shutMenu(); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); e.stopImmediatePropagation(); bs[(i + (e.key === 'ArrowDown' ? 1 : -1) + bs.length) % bs.length].focus(); }
      else if (e.key === 'Tab') { e.preventDefault(); e.stopImmediatePropagation(); }
      return;
    }
    if (S.kill && e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); S.kill = false; return draw(); }
    if (!inTerm) return;
    if (cs && e.code === 'KeyV' || e.shiftKey && !e.ctrlKey && e.key === 'Insert') return e.stopImmediatePropagation();      /* 안 막는다 — 브라우저가 `paste` 를 낸다 */
    if (c && !e.isComposing && e.keyCode !== 229) {
      if (appwin && /^Key[WTN]$/.test(e.code) || e.key.length === 1 && e.key.charCodeAt(0) > 127) { e.preventDefault(); e.stopImmediatePropagation(); put(ctrlOf(letter(e))); }
    }
    if (live()) seen();
  }, true);

  /* ── 때와 창 ── */
  function tick(){
    var s = Math.max(0, Math.round((until - Date.now()) / 1000)), t = Math.floor(s / 60) + ':' + two(s % 60);
    el.querySelectorAll('[data-left]').forEach(function(x){ if (x.textContent !== t) x.textContent = t; });
  }
  setInterval(function(){ if (S.st === 'gate') tick(); else if (S.soon) draw(); }, 1000);
  setInterval(poll, POLL);
  var was = false;
  D.addEventListener('visibilitychange', function(){
    if (ch) ch.hide(D.hidden);
    if (D.hidden) { was = true; return; }
    /* 다른 탭에서 켜거나 등록하고 돌아왔을 수 있다 — 형편을 다시 묻는다 */
    if (was && S.st === 'gate' && (S.gate !== 'pair' || cfg.way === 'direct') && S.gate !== 'code' && !asking) return W.location.reload();
    was = false; poll();
  });

  /* ── 폰과 데스크톱 ── */
  function phone(){
    D.body.classList.toggle('ph', mq.matches);
    el.querySelectorAll('[data-go-out]').forEach(function(a){ if (mq.matches) a.removeAttribute('target'); else a.target = '_blank'; });
    if (!term) return;
    term.textarea.tabIndex = mq.matches ? -1 : 0;
    if (mq.matches) term.textarea.setAttribute('inputmode', 'none'); else term.textarea.removeAttribute('inputmode');
    look();
  }
  mq.addEventListener('change', function(){ stash(); S.drawer = S.pick = S.menu = S.ctrl = false; phone(); draw(); });
  new W.MutationObserver(function(){ look(); }).observe(D.documentElement, {attributes: true, attributeFilter: ['data-scheme', 'data-theme']});

  phone();
  draw();
  (async function(){
    await build();
    if (S.st === 'gate') return focus();
    var dev = null, why = null;
    try { dev = await T.device(); } catch (e) { why = e; }
    if (dev) return start();
    gate('pair');
    if (why) fault(why);
  })();
})(typeof window !== 'undefined' ? window : globalThis);
