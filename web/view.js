/* 직접 주소의 문(이슈 #20757) — 열어 둔 화면의 요청이 문의 401(`X-Watchdog-Door`)을 받으면 맨 위 창을 한 번만 새로 읽는다. 새로 읽은
   문서는 등록 화면이고 그 화면은 이 파일을 안 실어 돌고 돌지 않는다. GET 의 답은 끝내 안 돌려줘 되풀이해 묻는 쪽(긴 대기·조각 다시 읽기)이
   거기서 멈춘다. 그 밖의 방식은 답을 그대로 돌려줘 누른 자리가 「보내는 중」에 멈추지 않는다(새로 읽기를 사람이 물리칠 수 있다).
   보기 값과 상관없는 이 감싸개가 여기 있는 까닭은 모든 화면(셸 번들·셸 문서·공유받기)이 함께 싣는 파일이 이것뿐이어서다. */
(function(){
  var W = window, f = W.fetch;
  if (!f) return;
  /* 칸(iframe) 여럿이 한꺼번에 막혀도 한 번이다 — 표지를 맨 위 창에 단다. 맨 위 창이 다른 출처면 이 창만 새로 읽는다 */
  function once(t){ if (!t.__wdDoorGone) { t.__wdDoorGone = 1; t.location.reload(); } }
  function gone(){ try { once(W.top); } catch (e) { once(W); } }
  W.fetch = function(input, init){
    var get = String((init && init.method) || (input && input.method) || 'GET').toUpperCase() === 'GET';
    return f.apply(W, arguments).then(function(r){
      if (!r || r.status !== 401 || !r.headers || !r.headers.get('X-Watchdog-Door')) return r;
      gone();
      return get ? new Promise(function(){}) : r;
    });
  };
})();
(function(){
  /* 보기 값 저장소(이슈 #20317 작업 3, 시안 판단 23·24·25·26·38, 저장 계약 18절) — 관제소 모든 화면의 테마·글자 크기 하나를 든다.
     셸 번들(`ui.SHELL_JS_PARTS` — 따로 창 `chrome=0` 문서 포함)과 셸 문서(`desk`·`stageshell`)가 싣는다. 첫 값은 머리 인라인
     (`view.boot_script`)이 그리기 전에 문서 뿌리에 걸어 두었고, 여기서는 그 뿌리 상태에서 시작한다.
       1. 값 — 테마 하나와 기기 꼴(`MQ`)마다 크기 하나(`fz_desk`·`fz_phone`). 바꾸면 그 자리에서 뿌리 `data-theme`·`data-scheme`·`--fz` 와
          곱 토큰(판 2) `--uz`·`--uzr`·`data-big` 을 건다(`rootFz`).
       2. 남기기 — 바뀐 키 하나를 `POST data-view-save`(부분 POST, 18절, 바로 남기기 표식 `_live=1`)로. 보내기 전에 `wd.view` 에 값과
          남은 키 목록(`pending:[키…]`)·`at` 을 쓰고, 그 키가 남으면(빈 204 만) 목록에서 뺀다. 실패하면 값은 이 기기에 그대로 두고 키를
          목록에 남긴다(판단 26).
       3. 다시 남기기 — 시작 때 남은 키가 있으면 한 번(인라인이 기기 값을 걸었으면 서버와 다른 키를 보내고, 서버 값을 걸었으면 목록이
          비어 있다), 다음 `set*` 때 함께, 손 `retry()`. 보내는 것은 남은 목록의 키뿐이다(키마다 한 요청) — 목록 밖 키는 다른 기기가
          바꿨을 수 있다.
       4. 옛 값 옮기기(판단 25) — 서버에 행이 없는 키(`data-view-unset`)만 대화 면 옛 값(`talk:fz` → 지금 기기 꼴 키, `talk:theme`)으로
          올린다. 올렸든 안 올렸든 두 옛 키를 지운다.
       5. 다른 창(판단 23) — `wd.view` 의 `storage` 이벤트로 뿌리를 맞추고 알린다(남기지 않는다). 뒤로가기 캐시에서 되살아나면(`pageshow`)
          `wd.view` 를 다시 읽는다. 기기 꼴이 바뀌면(판단 38) `--fz`·곱 토큰을 그 꼴 값으로. 테마가 바뀌면 앱 창 색(`theme-color`)도.
     `at` 은 서버 `setting.updated` 와 같은 꼴(`YYYY-MM-DDTHH:MM:SS`, 시각대 없음)을 브라우저 시계로 쓴다 — 인라인이 둘을 `Date.parse`
     로 견주므로 같은 꼴끼리다. 기기와 관제소가 같은 시각대라는 전제다(한 사람의 관제소). 저장소·질의를 못 쓰는 창도 던지지 않는다.
       6. 팀이 잠근 키(이슈 #20575, 시안 12절) — 뿌리 `data-view-lock="view.theme …"`. 그 키는 서버 값이 이기고(머리 인라인이 이미 걸어 두었다) 이 스크립트가
          바꾸지도 서버로 보내지도 않는다(`put`·`flush`·옛 값 옮기기·다른 창 따르기). 기기 사본에는 그 키의 기기 값(`wdViewBoot.D`)을 그대로 두어
          잠금이 풀린 뒤 내 값이 돌아온다. 판은 그 손잡이를 끄고 「팀이 잠갔다 — 설정에서 보기」(`/settings?at=<키>`)를 단다.
       7. 대화 줄 간격·글꼴(이슈 #20662) — `talk_gap`(다섯 단계)·`talk_font` 는 위와 같은 길로 남고 맞춰지지만 뿌리 `data-talk-gap`·`data-talk-font` 만
          건다. 읽는 것은 대화 면 CSS(`web/talk.css`)뿐이라 다른 화면은 안 바뀐다. 대화 면은 `holdBy` 로 읽던 줄 지킴을 건넨다 — 어느 길(판·키·다른
          창)로 바뀌든 뿌리를 고치기 앞뒤에 그것이 돈다. */
  var D = document, R = D.documentElement;
  if (!R || window.wdView) return;
  /* `view.py` 와 같다 — `STORE_KEY`·`PHONE_MQ`·`STEPS`·`DEF`·`BIG`·`THEMES`·`LIGHT`(tests/test_view_js.py 가 잰다) */
  var K = 'wd.view', MQ = '(max-width:1179px) and (pointer:coarse)', OSQ = '(prefers-color-scheme:dark)';
  var STEPS = [8, 10, 12, 14, 16, 18, 20, 22, 24], DEF = 14, BIG = 18;
  var THEMES = [['default', '기본', '기기 밝기 따름'], ['term-dark', '터미널 어두움', ''], ['term-light', '터미널 밝음', ''],
                ['term-teal', '바랜 청록 어두움', ''], ['term-paper', '바랜 미색 밝음', ''], ['term-phosphor', '녹색 인광', ''],
                ['term-amber', '호박색 단말', ''], ['term-hc', '고대비 어두움', ''], ['term-warm', '따뜻한 어두움', ''],
                ['term-cool', '차가운 회청', '']];
  var LIGHT = ['term-light', 'term-paper'];
  /* 대화 줄 간격·글꼴(이슈 #20662) — `view.TALK_GAPS`·`GAP_DEF`·`TALK_FONTS` 와 같다. 글꼴 첫 값이 공장값이다 */
  var GAPS = [[1, '촘촘하게'], [2, '조금 넓게'], [3, '넓게'], [4, '더 넓게'], [5, '가장 넓게']], GAP_DEF = 3;
  var FONTS = [['pretendard', '프리텐다드'], ['noto', '노토(기기 글꼴)'], ['notocjk', '노토 하나로'], ['plex', 'IBM 플렉스']];
  /* 앱 창 색 — `view.SURFACE`·`ui.THEME_COLORS`(밝음, 어두움)와 같다 */
  var SURFACE = {'term-dark': '#0d1117', 'term-light': '#ffffff', 'term-teal': '#002b36', 'term-paper': '#fdf6e3',
                 'term-phosphor': '#050a05', 'term-amber': '#0f0a00', 'term-hc': '#000000', 'term-warm': '#272822', 'term-cool': '#2e3440'};
  var TINT = ['#f6f7f9', '#0f1216'];
  var LOCK_SAY = '팀이 잠갔다 — 설정에서 보기';       /* `view.LOCK_SAY` 와 같다(tests/test_view_lock.py 가 잰다) */
  var NAMES = ['theme', 'fz_desk', 'fz_phone', 'talk_gap', 'talk_font'], OLD3 = NAMES.slice(0, 3);
  var FIELD = {theme: 'view_theme', fz_desk: 'view_fz_desk', fz_phone: 'view_fz_phone', talk_gap: 'view_talk_gap', talk_font: 'view_talk_font'};
  var FACTORY = {theme: THEMES[0][0], fz_desk: DEF, fz_phone: DEF, talk_gap: GAP_DEF, talk_font: FONTS[0][0]};

  function inRows(rows, v){ for (var i = 0; i < rows.length; i++) if (rows[i][0] === v) return true; return false; }
  function okTheme(v){ return inRows(THEMES, v); }
  function okFz(v){ return STEPS.indexOf(v) >= 0; }
  function ok(k, v){ return k === 'theme' ? okTheme(v) : k === 'talk_gap' ? inRows(GAPS, v) : k === 'talk_font' ? inRows(FONTS, v) : okFz(v); }
  /* 글에서 온 값(속성·칸·사본)을 그 키의 꼴로 — 테마와 글꼴은 글, 나머지는 수 */
  function conv(k, v){ return k === 'theme' || k === 'talk_font' ? v : +v; }
  function attr(k){ try { return R.getAttribute(k); } catch (e) { return null; } }
  function mm(q){ try { return typeof matchMedia === 'function' ? matchMedia(q) : null; } catch (e) { return null; } }
  function load(k){ try { return localStorage.getItem(k); } catch (e) { return null; } }
  function drop(k){ try { localStorage.removeItem(k); } catch (e) { /* 저장소를 못 쓴다 */ } }
  function ds(k){ try { return R.dataset ? R.dataset[k] : undefined; } catch (e) { return undefined; } }

  var mqPhone = mm(MQ), mqDark = mm(OSQ);
  function phone(){ return !!(mqPhone && mqPhone.matches); }
  function fzKey(){ return phone() ? 'fz_phone' : 'fz_desk'; }

  function parse(raw){ var q = null; try { q = JSON.parse(raw || 'null'); } catch (e) { q = null; } return q && typeof q === 'object' ? q : null; }
  function val(o, k){ return o ? conv(k, o[k]) : null; }
  /* 남은 키 목록 — 옛 꼴 `pending:true` 는 세 키, 거짓·모르는 꼴은 없음 */
  function keysOf(x){
    if (x === true) return OLD3.slice();
    var out = [], a = [].concat(x || []);
    for (var i = 0; i < a.length; i++) if (NAMES.indexOf(a[i]) >= 0 && out.indexOf(a[i]) < 0) out.push(a[i]);
    return out;
  }
  function has(a, k){ return a.indexOf(k) >= 0; }
  function add(a, k){ if (!has(a, k)) a.push(k); }
  function cut(a, k){ var i = a.indexOf(k); if (i >= 0) a.splice(i, 1); }
  /* 팀이 잠근 키 — 뿌리 `data-view-lock` 의 이름들(`view.` 떼고). 이 문서가 뜰 때의 값이다 — 열린 창은 다음에 열거나 새로 고칠 때 바뀐다(시안 12절) */
  var LOCK = (attr('data-view-lock') || '').split(' ').map(function(n){ return n.replace('view.', ''); }).filter(function(n){ return NAMES.indexOf(n) >= 0; });
  function locked(k){ return LOCK.indexOf(k) >= 0; }

  /* 문서의 서버 값 — 크기는 뿌리 속성, 테마는 인라인이 덮기 전에 둔 자리(`data-view-srv-theme` — 뿌리 `data-theme` 는 이 스크립트 앞의
     다른 스크립트가 바꿨을 수 있다) */
  var doc = {theme: ds('viewSrvTheme') || attr('data-theme'), fz_desk: +attr('data-fz-desk'), fz_phone: +attr('data-fz-phone'),
             talk_gap: +attr('data-talk-gap'), talk_font: attr('data-talk-font')};
  for (var i0 = 0; i0 < NAMES.length; i0++) if (!ok(NAMES[i0], doc[NAMES[i0]])) doc[NAMES[i0]] = FACTORY[NAMES[i0]];
  /* 지금 값과 남은 키 — 인라인이 고른 그대로(`view.boot_script` 의 뿌리 `wdViewBoot`). 인라인이 없는 문서면 문서 값, 남은 키 없음.
     `srv` — 키마다 서버에 있다고 믿는 값: 남은 키는 문서 값, 나머지는 지금 값(기기 사본이 이겼으면 그 값이 서버에 이미 있다).
     `at` — 이 기기에서 마지막으로 바꾼 시각, `base` — 사본이 맞춘 서버 값의 `at`(인라인 머리말) */
  var boot = null;
  try { boot = R.wdViewBoot || null; } catch (e) { boot = null; }
  var cur = {}, srv = {}, pend = [], at = '', base = attr('data-view-at') || '';
  for (var i1 = 0; i1 < NAMES.length; i1++) {
    var n1 = NAMES[i1], v1 = boot && boot.v ? val(boot.v, n1) : null;
    cur[n1] = ok(n1, v1) ? v1 : doc[n1];
  }
  if (boot) { pend = keysOf(boot.P); at = String(boot.at || ''); base = String(boot.srv || ''); }
  /* 잠긴 키의 기기 값 — 사본에 그대로 다시 쓴다(`save`). 인라인이 못 건넸으면 지금 값 */
  var keep = {};
  for (var i3 = 0; i3 < LOCK.length; i3++) { var kv = boot && boot.D ? val(boot.D, LOCK[i3]) : null; keep[LOCK[i3]] = ok(LOCK[i3], kv) ? kv : cur[LOCK[i3]]; }
  for (var i2 = 0; i2 < NAMES.length; i2++) srv[NAMES[i2]] = has(pend, NAMES[i2]) ? doc[NAMES[i2]] : cur[NAMES[i2]];

  function now(){
    var t = new Date();
    function z(n){ return (n < 10 ? '0' : '') + n; }
    return t.getFullYear() + '-' + z(t.getMonth() + 1) + '-' + z(t.getDate()) + 'T' + z(t.getHours()) + ':' + z(t.getMinutes()) + ':' + z(t.getSeconds());
  }
  function save(){
    try {
      var w = {};
      for (var i = 0; i < NAMES.length; i++) w[NAMES[i]] = locked(NAMES[i]) ? keep[NAMES[i]] : cur[NAMES[i]];
      localStorage.setItem(K, JSON.stringify({theme: w.theme, fz_desk: w.fz_desk, fz_phone: w.fz_phone, talk_gap: w.talk_gap, talk_font: w.talk_font,
                                             pending: pend.slice(), at: at, srv: base}));
    } catch (e) { /* 저장소를 못 쓴다 — 이 창에서만 */ }
  }
  function scheme(t){
    if (t === THEMES[0][0]) return mqDark && mqDark.matches ? 'dark' : 'light';
    return LIGHT.indexOf(t) >= 0 ? 'light' : 'dark';
  }
  /* 앱 창 색 — 서버(`view.theme_color`)와 같은 꼴: 터미널 테마는 그 팔레트 `--surface` 한 줄, 「기본」은 OS 밝음·어두움 두 줄
     (`ui.THEME_COLORS`). 같으면 건드리지 않는다 */
  function tint(){
    try {
      var want = SURFACE[cur.theme] ? [[SURFACE[cur.theme], '']] : [[TINT[0], '(prefers-color-scheme:light)'], [TINT[1], '(prefers-color-scheme:dark)']];
      var ms = Array.prototype.slice.call(D.querySelectorAll('meta[name="theme-color"]')), same = ms.length === want.length;
      for (var i = 0; same && i < ms.length; i++) same = ms[i].getAttribute('content') === want[i][0] && (ms[i].getAttribute('media') || '') === want[i][1];
      if (same || !D.head) return;
      for (var j = 0; j < ms.length; j++) ms[j].remove();
      for (var w = 0; w < want.length; w++) {
        var m = D.createElement('meta');
        m.setAttribute('name', 'theme-color');
        m.setAttribute('content', want[w][0]);
        if (want[w][1]) m.setAttribute('media', want[w][1]);
        D.head.appendChild(m);
      }
    } catch (e) { /* 머리를 못 쓴다(가짜 문서) */ }
  }
  /* 곱 토큰(판 2) — 고른 px ÷ `DEF` 를 소수 여섯째 자리까지, 꼬리 0 없이(14 → "1", 16 → "1.142857"). 머리 인라인
     (`view.boot_script`)이 같은 셈을 따로 든다(이 스크립트보다 먼저 돈다) */
  function uz(px){ return '' + Math.round(px / DEF * 1e6) / 1e6; }
  /* 뿌리 글자 크기 — `--fz`(대화 면 `talk.css` 가 쓴다)와 `--uz`·`--uzr`(셸 CSS 의 `calc(Npx * var(--uz, 1))` — `--uzr` 는 틀이
     되돌리지 않는 값), 큰 글자(`BIG` 이상)면 `data-big` */
  function rootFz(px){
    try {
      var z = uz(px);
      R.style.setProperty('--fz', px + 'px');
      R.style.setProperty('--uz', z);
      R.style.setProperty('--uzr', z);
      if (px >= BIG) R.setAttribute('data-big', ''); else R.removeAttribute('data-big');
    } catch (e) { /* 뿌리를 못 쓴다 */ }
  }
  /* `holder` — 대화 면이 건넨 「읽던 줄 재기」(`web/talkzoom.js` `hold`): 부르면 되돌리는 함수를 준다 */
  var holder = null;
  function apply(){
    var back = null;
    try { back = holder ? holder() : null; } catch (e) { back = null; }
    try {
      R.setAttribute('data-theme', cur.theme); R.setAttribute('data-scheme', scheme(cur.theme));
      R.setAttribute('data-talk-gap', cur.talk_gap); R.setAttribute('data-talk-font', cur.talk_font);
    } catch (e) { /* 뿌리를 못 쓴다 */ }
    rootFz(cur[fzKey()]);
    tint();
    try { if (back) back(); } catch (e) { /* 자리를 못 되돌린다 — 값은 걸렸다 */ }
  }

  /* 알림 — 보내는 동안은 실패로 알리지 않는다(판·시트의 실패 줄이 저장마다 깜빡이지 않게). 실패가 남으면 다 돌아온 뒤에 알린다 */
  var subs = [], flying = 0, inKey = {}, dirty = {};
  function get(){
    return {theme: cur.theme, fz: cur[fzKey()], fz_desk: cur.fz_desk, fz_phone: cur.fz_phone, talk_gap: cur.talk_gap, talk_font: cur.talk_font, phone: phone(), pending: pend.length > 0 && flying === 0, busy: flying > 0,
            lock: {theme: locked('theme'), fz: locked(fzKey()), gap: locked('talk_gap'), font: locked('talk_font')}};
  }
  function tell(){
    var g = get(), s = subs.slice();
    for (var i = 0; i < s.length; i++) { try { s[i](g); } catch (e) { /* 구독자 하나가 던져도 나머지는 받는다 */ } }
  }
  function on(fn){
    subs.push(fn);
    return function(){ var i = subs.indexOf(fn); if (i >= 0) subs.splice(i, 1); };
  }

  /* 토큰 — 화면이 이미 싣는 자리(마킹 단추·조수 단추·몸의 `data-token`, 저장소 고르개, 폼 숨은 칸). 보낼 때 읽는다 */
  function token(){
    var e = D.querySelector('.topmark[data-token]') || D.querySelector('[data-token]');
    if (e) return e.getAttribute('data-token') || '';
    e = D.querySelector('[data-scope-token]');
    if (e) return e.getAttribute('data-scope-token') || '';
    e = D.querySelector('input[name=token]');
    return e ? e.value || '' : '';
  }
  function done(){
    if (--flying > 0) return;
    save();
    tell();
  }
  /* 키마다 보내는 요청은 하나다 — 보내는 중에 또 바뀌면 표만 해 두고(`dirty`), 돌아오면 마지막 값을 한 번 더 보낸다. 그래야 서버에
     닿는 차례가 바꾼 차례와 같아 옛 값이 나중에 닿아 이기는 일이 없다. 남았다는 답은 빈 204 하나다(바로 남기기 표식
     `_live=1`, `settings_page.LIVE_MARKER`) — 도메인 길의 로그인 만료(302 → `opaqueredirect`)·DB 오류(5xx)·그 밖은 실패다 */
  function post(k){
    if (inKey[k]) { dirty[k] = true; return; }
    var v = cur[k], at0 = attr('data-view-save'), tk = token(), body = {token: tk, _live: '1'};
    body[FIELD[k]] = String(v);
    flying++; inKey[k] = true;
    function end(good){
      inKey[k] = false;
      if (good) { srv[k] = v; if (cur[k] === v) cut(pend, k); } else add(pend, k);
      if (dirty[k]) { dirty[k] = false; if (!good || cur[k] !== srv[k]) post(k); }
      done();
    }
    /* 저장 주소·토큰이 없으면 보내 봐야 403 이다 — 보내지 않고 실패로 둔다(값은 이 기기에, 키는 남은 목록에) */
    if (!at0 || !tk || typeof fetch !== 'function') { Promise.resolve().then(function(){ end(false); }); return; }
    var r0;
    try {
      r0 = fetch(at0, {method: 'POST', credentials: 'same-origin', cache: 'no-store', redirect: 'manual', body: new URLSearchParams(body)});
    } catch (e) { r0 = Promise.reject(e); }
    Promise.resolve(r0).then(function(r){ end(!!r && r.status === 204); }, function(){ end(false); });
  }
  /* 보낸다 — `must` 키(방금 바꾼 것·옮긴 것)와, 남은 키 가운데 보내는 중이 아니고 서버와 다른 것(서버와 같아졌으면 목록에서만 뺀다).
     남은 목록 밖의 키는 보내지 않는다 — 그 키는 다른 기기가 바꿨을 수 있다. 새로 바꾼 것이 있으면 보내기 전에 목록과 `at` 을 남긴다 */
  function flush(must){
    var send = [], cut0 = false;
    for (var i = 0; i < NAMES.length; i++) {
      var k = NAMES[i];
      if (locked(k)) continue;                                  /* 잠긴 키는 보내지 않는다 */
      if (has(must, k)) send.push(k);
      else if (has(pend, k) && !inKey[k]) { if (cur[k] !== srv[k]) send.push(k); else { cut(pend, k); cut0 = true; } }
    }
    if (!send.length) {
      if (cut0) { save(); tell(); }
      return;
    }
    for (var j = 0; j < send.length; j++) add(pend, send[j]);
    if (must.length) at = now();
    save();
    for (var m = 0; m < send.length; m++) post(send[m]);
    tell();
  }
  function put(k, v){
    if (locked(k) || !ok(k, v) || cur[k] === v) return;
    cur[k] = v;
    apply();
    flush([k]);
  }

  /* 테마 고른 날 기록(이슈 #20279 판단 11·42·75) — 테마를 머리 단추에서 보기 설정으로 옮긴 것이 맞았나를 30일 뒤 보려고, 사람이 테마를
     고른 날을 `theme:<값>` 키로 `POST /keys/used`(키 사용 날 기록, `keyuse.py`)에 한 번 적는다. 사람이 고르는 길(보기 설정 판·대화 보기 설정
     시트·설정 화면 「보기」 카드)만 부른다 — 시작·되살림·다른 창에서 온 값은 `setTheme` 길이라 적지 않는다. 같은 날 같은 키는 한 번만
     보낸다(`keys.js` 의 `used()` 와 같은 저장소 표 `wd.keyuse`). 주소는 `WD_BASE` 접두 + `/keys/used` 이고, 저장 주소(`data-view-save`)는 있는지만 본다.
     보내기가 실패해도 보기 값은 그대로다 */
  function usedTheme(v){
    if (!okTheme(v)) return;
    try {
      var save = attr('data-view-save'), tk = token();
      if (!save || !tk || typeof fetch !== 'function') return;
      var t = new Date(), z = function(n){ return (n < 10 ? '0' : '') + n; };
      var day = t.getFullYear() + '-' + z(t.getMonth() + 1) + '-' + z(t.getDate()), key = 'theme:' + v, m = null;
      try { m = JSON.parse(localStorage.getItem('wd.keyuse') || 'null'); } catch (e) { m = null; }
      if (!m || m.d !== day || !m.k) m = {d: day, k: {}};
      if (m.k[key]) return;
      var r = fetch((window.WD_BASE || '') + '/keys/used',
                    {method: 'POST', credentials: 'same-origin', keepalive: true, body: new URLSearchParams({token: tk, key: key})});
      if (r && r.catch) r.catch(function(){ /* 실패는 조용히 */ });
      m.k[key] = 1;
      try { localStorage.setItem('wd.keyuse', JSON.stringify(m)); } catch (e) { /* 저장소를 못 쓴다 */ }
    } catch (e) { /* 기록은 가벼운 일 — 보기 값에는 닿지 않는다 */ }
  }

  /* 판(작업 4)이 아래에서 이 물건에 여닫기(`openPanel`·`closePanel`)와 꼬리 글(`sum`)을 더한다 */
  var api = {
    THEMES: THEMES, STEPS: STEPS, DEF: DEF, BIG: BIG, GAPS: GAPS, GAP_DEF: GAP_DEF, FONTS: FONTS,
    pct: function(px){ return Math.round(px / DEF * 100); },
    uz: uz,
    get: get, on: on,
    setTheme: function(v){ put('theme', v); },
    /* 사람이 테마를 고른다 — 값을 걸고 그날을 적는다(`usedTheme`). 대화 보기 설정 시트는 `talkTheme.set` 뒤에 `usedTheme` 만 부른다 */
    pickTheme: function(v){ if (locked('theme')) return; put('theme', v); usedTheme(v); },
    usedTheme: usedTheme,
    setFz: function(px){ put(fzKey(), +px); },
    /* 키를 골라 건다(설정 화면 「보기」 카드, 작업 5) — `view.` 을 뗀 이름이 `NAMES` 인 것. 뿌리에 걸리는 것은 테마와 지금 꼴의
       크기뿐이라 다른 꼴의 크기는 값만 바뀌고 남는다. 모르는 키·값은 버린다 */
    setKey: function(key, v){
      var k = String(key || '').replace(/^view\./, '');
      if (('view.' + k) !== key || NAMES.indexOf(k) < 0) return;
      put(k, conv(k, String(v)));
    },
    step: function(d){
      var i = STEPS.indexOf(cur[fzKey()]), j = Math.max(0, Math.min(STEPS.length - 1, (i < 0 ? STEPS.indexOf(DEF) : i) + (d < 0 ? -1 : 1)));
      put(fzKey(), STEPS[j]);
    },
    /* 서버에서 이미 바뀐 값을 이 창에 건다(설정 화면에서 팀 값을 걸거나 풀어 칸 줄이 새로 그려진 때, `web/teamset.js`) — 보내지 않는다 */
    take: function(key, v){
      var k = String(key || '').replace(/^view\./, '');
      v = conv(k, String(v));
      if (('view.' + k) !== key || NAMES.indexOf(k) < 0 || locked(k) || inKey[k] || !ok(k, v)) return;
      srv[k] = v; cut(pend, k);
      if (cur[k] !== v) { cur[k] = v; apply(); }
      save(); tell();
    },
    retry: function(){ flush([]); },
    /* 대화 줄 간격·글꼴(이슈 #20662) — `stepGap` 은 한 단계(끝에서 멈춘다), `bumpGap` 은 키 길이라 알약도 띄운다 */
    setGap: function(v){ put('talk_gap', +v); },
    setFont: function(v){ put('talk_font', String(v)); },
    stepGap: function(d){ put('talk_gap', Math.max(GAPS[0][0], Math.min(GAPS[GAPS.length - 1][0], cur.talk_gap + (d < 0 ? -1 : 1)))); },
    bumpGap: function(d){ if (locked('talk_gap')) return; api.stepGap(d); pill('줄 간격 ' + gapText(cur.talk_gap) + ' · 대화 화면'); },
    gapText: gapText,
    holdBy: function(fn){ holder = typeof fn === 'function' ? fn : null; },
    /* 전역 키(판 2 작업 5, 판단 15·16·28) — 한 단계 바꾸고 알약 「글자 nn% · 모든 화면」을 1초 띄운다. 끝 단계에서도 띄운다(더 못 간다는
       것이 보인다). 판 안 단추는 `step` 이라 알약이 없다(판단 28 — 판의 백분율 글이 바뀐다) */
    bump: function(d){ if (locked(fzKey())) return; api.step(d); pill(); }
  };
  /* 「넓게 3/5」 — 판과 시트의 가운데 단추, 알약이 같은 글을 쓴다 */
  function gapText(v){
    for (var i = 0; i < GAPS.length; i++) if (GAPS[i][0] === v) return GAPS[i][1] + ' ' + (i + 1) + '/' + GAPS.length;
    return '';
  }
  window.wdView = api;

  /* 크기 알약(판 2 작업 5, 판단 16·28·37) — 본문 칸 가로 가운데(머리 줄 `.top` 상자의 가운데 — 레일 오른쪽 칸), 위 80px·폰 머리 꼴이면
     64px(CSS `.vzpill`). 틀이라 `--uz:1` 에 제 글자 크기다. 알림 자리(`role=status`)는 처음 쓸 때 몸에 세우고, 글은 다음 차례에 넣어 화면
     읽기 프로그램이 바뀜으로 읽는다. 1초 뒤 글을 비우면 CSS 가 숨긴다 */
  var PILL_MS = 1000, pillEl = null, pillT = 0;
  function pill(text){
    try {
      if (!D.body) return;
      if (!pillEl || !pillEl.isConnected) {
        pillEl = D.createElement('div');
        pillEl.className = 'vzpill';
        pillEl.setAttribute('role', 'status');
        D.body.appendChild(pillEl);
      }
      var top = D.querySelector('body > .top') || D.querySelector('.top'), r = top && top.getBoundingClientRect ? top.getBoundingClientRect() : null;
      pillEl.style.left = Math.round(r && r.width ? r.left + r.width / 2 : (window.innerWidth || 0) / 2) + 'px';
      var t = text || '글자 ' + api.pct(get().fz) + '% · 모든 화면', el = pillEl;
      clearTimeout(pillT);
      setTimeout(function(){ el.textContent = t; }, 0);
      pillT = setTimeout(function(){ el.textContent = ''; }, PILL_MS);
    } catch (e) { /* 몸을 못 쓴다(가짜 문서) */ }
  }

  /* 옛 값 옮기기(판단 25) — 행이 없는 키만, 두 옛 키는 늘 지운다. 단계 밖 옛 크기(예 15)와 모르는 옛 테마는 올리지 않고 버린다 */
  var unset = ' ' + (attr('data-view-unset') || '') + ' ', moved = [];
  var oldFz = +load('talk:fz'), oldTh = load('talk:theme'), fk = fzKey();
  if (okFz(oldFz) && !locked(fk) && unset.indexOf(' view.' + fk + ' ') >= 0) { cur[fk] = oldFz; moved.push(fk); }
  if (okTheme(oldTh) && !locked('theme') && unset.indexOf(' view.theme ') >= 0) { cur.theme = oldTh; moved.push('theme'); }
  drop('talk:fz');
  drop('talk:theme');
  if (moved.length) apply(); else tint();   /* 앱 창 색 — 인라인이 기기 값을 걸었으면 문서가 낸 색과 다르다 */
  /* 시작 때 다시 남기기는 맨 위 창 하나만 — 셸 문서와 칸(iframe) 문서가 저마다 같은 값을 보내지 않게. 옮긴 값은 옛 키를 먼저 지운
     문서 하나만 갖고 있으니 어느 창이든 보낸다 */
  var topWin = false;
  try { topWin = window.top === window; } catch (e) { topWin = false; }
  if (moved.length || (pend.length && topWin)) flush(moved);

  /* 다른 창(판단 23) — 같은 값으로 맞추고 알린다(남기지 않는다). 그 창의 남은 목록 밖 키는 서버 값이다 — 그 창이 남긴 키는 이 창의
     목록에서도 빠진다. 뒤로가기 캐시에서 되살아난 창(`pageshow` 의 `persisted`)은 얼어 있던 동안의 `storage` 를 못 받았으니 `wd.view` 를
     다시 읽는다 */
  function adopt(q){
    if (!q) return;
    var qp = keysOf(q.pending).filter(function(k){ return !locked(k); });
    for (var i = 0; i < NAMES.length; i++) {
      var n = NAMES[i], v = val(q, n);
      if (locked(n)) { keep[n] = ok(n, v) ? v : keep[n]; continue; }       /* 잠긴 키는 서버 값 그대로 — 다른 창의 기기 값은 사본에만 남긴다 */
      if (ok(n, v)) { cur[n] = v; if (!has(qp, n)) srv[n] = v; }
    }
    pend = qp;
    for (var j = 0; j < NAMES.length; j++) if (inKey[NAMES[j]]) add(pend, NAMES[j]);   /* 이 창이 보내는 중인 키는 돌아와서 정한다 */
    if (q.at) at = String(q.at);
    if (q.srv) base = String(q.srv);
    apply();
    tell();
  }
  try {
    window.addEventListener('storage', function(e){ if (e && e.key === K) adopt(parse(e.newValue)); });
    window.addEventListener('pageshow', function(e){ if (e && e.persisted) adopt(parse(load(K))); });
  } catch (e) { /* 창 듣개를 못 단다 */ }
  /* 기기 꼴(판단 38) — 창 크기 바꿈·태블릿 돌림에 그 자리에서 다른 꼴의 크기로 */
  function form(){ apply(); tell(); }
  try {
    if (mqPhone) { if (mqPhone.addEventListener) mqPhone.addEventListener('change', form); else if (mqPhone.addListener) mqPhone.addListener(form); }
  } catch (e) { /* 질의 듣개를 못 단다 */ }
  /* ── 보기 설정 판(작업 4, 판단 10·11·12·15·26·30·39) ─────────────────────────────────────────────────────────
     입구는 셋이다 — 레일·드로어 바닥 묶음 줄(`ui._view_row`), 폰 메뉴 시트 줄(`web/sheet.js` `viewHtml`), 대화 면 머리 단추(작업 6이
     `openPanel(단추)` 를 부른다). 판 꼴은 `panelHtml` 하나다: 데스크톱·드로어는 `.vpop` 겹판(레일·드로어 오른쪽 8px, 연 줄과 바닥을
     맞춘다 — 그 밖의 단추면 단추 아래), 폰은 셸 상세 시트(`esqSheet.open`)에 싣고 한 걸음(`esqSheet.step`)을 쌓아 뒤로 가기가 메뉴로
     돌아온다(`web/scope.js` 의 시트 길과 같다). 키 — 열면 「글자 작게」로, 판 안 Tab 은 판 안을 돈다, 테마는 라디오 묶음이라 화살표·
     Home·End 로 고르며 바로 건다, Esc 는 판을 닫고 연 줄로(드로어면 다음 Esc 가 드로어를 닫는 길 그대로). */
  var pop = null, opener = null, sheetOn = false, stepped = false, uid = 0;
  function nameOf(v){ for (var i = 0; i < THEMES.length; i++) if (THEMES[i][0] === v) return THEMES[i][1]; return THEMES[0][1]; }
  function sum(){ var g = get(); return api.pct(g.fz) + '% · ' + nameOf(g.theme); }
  function esc(s){ return String(s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function ic(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function each(sel, fn, from){ try { Array.prototype.forEach.call((from || D).querySelectorAll(sel), fn); } catch (e) { /* 문서가 없다 */ } }
  function swatch(v){ return '<span class="vsw" data-sw="' + v + '"><i></i><i></i></span>'; }
  /* 테마 라디오 열 줄 — 판과 대화 면 보기 설정 시트(작업 6, `web/talkmenu.js` `viewHtml`)가 같은 꼴을 쓴다. `cur` 는 고른 값(그 줄이
     `aria-checked` 와 자판 자리를 쥔다 — 모르는 값이면 첫 줄이 자판 자리), `attr(값)` 은 줄마다 붙일 속성 글(없으면 판의 `data-vtheme`).
     묶음(`.vthl[role=radiogroup]`)과 이름은 부르는 쪽이 감싼다 */
  function themeRows(cur, attr){
    var rows = '', any = okTheme(cur);
    for (var i = 0; i < THEMES.length; i++) {
      var t = THEMES[i], name = t[2] ? t[1] + ' — ' + t[2] : t[1], on = t[0] === cur;
      rows += '<button type="button" class="vthi" role="radio" aria-checked="' + on + '" tabindex="' + (on || (!any && !i) ? 0 : -1) +
        '" aria-label="' + esc(name) + '" ' + (attr ? attr(t[0]) : 'data-vtheme="' + t[0] + '"') + '>' +
        '<span class="vswb" aria-hidden="true">' + (i ? swatch(t[0]) : swatch('light') + swatch('dark')) + '</span>' +
        '<span class="vthn">' + esc(t[1]) + (t[2] ? '<span class="vths">' + esc(t[2]) + '</span>' : '') + '</span>' +
        '<span class="msr vck" aria-hidden="true">check</span></button>';
    }
    return rows;
  }
  /* 대화 글꼴 라디오 네 칸(이슈 #20662) — `themeRows` 와 같은 약속이다. 이름을 그 글꼴로 그리지 않는다(그리면 판을 여는 것만으로 네 글꼴을 다 받는다) */
  function fontRows(cur, attr){
    var rows = '', any = inRows(FONTS, cur);
    for (var i = 0; i < FONTS.length; i++) {
      var f = FONTS[i], on = f[0] === cur;
      rows += '<button type="button" class="vthi" role="radio" aria-checked="' + on + '" tabindex="' + (on || (!any && !i) ? 0 : -1) + '" ' +
        (attr ? attr(f[0]) : 'data-vfont="' + f[0] + '"') + '><span class="vthn">' + esc(f[1]) + '</span>' +
        '<span class="msr vck" aria-hidden="true">check</span></button>';
    }
    return rows;
  }
  var FONT_TERM = '터미널 테마에서는 고정폭 글꼴이 이긴다. 고른 글꼴은 「기본」 테마에서 보인다';
  function isTerm(t){ return String(t).indexOf('term') === 0; }
  /* tail — 판 끝에 더 싣는 글(대화 면이 연 판의 「새 창으로 열기」, 작업 6). 부르는 쪽이 지은 HTML 이다.
     키 줄(판 2 작업 5, 판단 15) — 전역 키 `-`·`=` 는 키 층(`web/keys.js`)이 받는다. 키 층은 단축키를 켰을 때만 실리니(`ui.hotkeys_on`)
     그 표(`window._keyActs`)가 있을 때만 적는다. 폰 시트(`ph`)에는 적지 않는다 — 글쇠가 없다(시안 `.touch .vkeys`) */
  function panelHtml(ph, tail){
    var id = 'vthl' + (++uid), fid = 'vfnl' + uid, rows = themeRows(cur.theme);
    return '<div class="vpanel' + (ph ? ' vph' : '') + '" data-vpanel><div class="vhd">' +
      (ph ? '<button type="button" class="vib" data-vback aria-label="메뉴로" title="메뉴로">' + ic('chevron_left') + '</button>' : '') +
      '<b class="vht">보기 설정</b><button type="button" class="vib" ' + (ph ? 'data-close="1"' : 'data-vclose') +
      ' aria-label="닫기" title="닫기 (Esc)">' + ic('close') + '</button></div>' +
      '<div class="vstat" role="alert" data-vstat hidden>' + ic('report_problem') +
      '<span class="vst">이 기기에는 걸었다. 관제소에 남기지 못해 다른 기기는 지금 값 그대로다.</span>' +
      '<button type="button" class="btn ghost sm" data-vretry>다시 남기기</button></div>' +
      '<a class="tlock vlock" data-vlock href="#" hidden>' + LOCK_SAY + '</a>' +
      '<div class="vf"><div class="vl" data-vdev></div><div class="vz" role="group" aria-label="글자 크기">' +
      '<button type="button" class="vzb" data-vstep="-1" aria-label="글자 작게" title="글자 작게">' + ic('remove') + '</button>' +
      '<button type="button" class="vzb vpct" data-vstep="0" data-vpct title="기본 크기로"></button>' +
      '<button type="button" class="vzb" data-vstep="1" aria-label="글자 크게" title="글자 크게">' + ic('add') + '</button></div></div>' +
      '<div class="vf"><div class="vl">줄 간격 — 대화 화면만</div><div class="vz" role="group" aria-label="대화 줄 간격">' +
      '<button type="button" class="vzb" data-vgap="-1" aria-label="줄 간격 좁게" title="줄 간격 좁게">' + ic('remove') + '</button>' +
      '<button type="button" class="vzb vpct vgap" data-vgap="0" title="기본 간격으로"></button>' +
      '<button type="button" class="vzb" data-vgap="1" aria-label="줄 간격 넓게" title="줄 간격 넓게">' + ic('add') + '</button></div></div>' +
      '<div class="vf"><div class="vl" id="' + fid + '">글꼴 — 대화 화면만</div><div class="vthl vfnl" role="radiogroup" aria-labelledby="' + fid + '">' +
      fontRows(cur.talk_font) + '</div><p class="vfterm" data-vfterm hidden>' + FONT_TERM + '</p></div>' +
      '<div class="vf"><div class="vl" id="' + id + '">테마</div><div class="vthl" role="radiogroup" aria-labelledby="' + id + '">' + rows + '</div></div>' +
      (!ph && window._keyActs ? '<p class="vkeys">글 칸 밖 어디서나 <kbd>-</kbd> 작게 · <kbd>=</kbd> 크게. 대화 화면에서 <kbd>Alt</kbd>+<kbd>-</kbd>, <kbd>Alt</kbd>+<kbd>=</kbd> 는 줄 간격</p>' : '') +
      '<a class="vgo" href="' + esc((window.WD_BASE || '') + '/settings#sec-g-view') + '">설정 화면에서 보기</a>' + (tail || '') + '</div>';
  }
  function lockKey(g){ return g.lock.theme ? 'view.theme' : g.lock.fz ? 'view.' + fzKey() : g.lock.gap ? 'view.talk_gap' : g.lock.font ? 'view.talk_font' : ''; }
  /* 대화 보기 설정 시트(`web/talkmenu.js`)가 싣는 같은 링크 — 잠긴 것이 없으면 빈 글 */
  api.lockLink = function(){
    var k = lockKey(get());
    return k ? '<a class="tlock vlock" href="' + esc((window.WD_BASE || '') + '/settings?at=' + k) + '">' + LOCK_SAY + '</a>' : '';
  };
  /* 열린 판 몸 — 겹판이거나 셸 시트 안 */
  function box(){
    if (pop) return pop;
    if (!sheetOn) return null;
    try { return D.querySelector('.sheet [data-vpanel]'); } catch (e) { return null; }
  }
  function paint(){
    var g = get(), s = sum(), t = '보기 설정 — ' + s + ' (관제소 전체)' + (g.pending ? ' · 관제소에 남기지 못했다' : '');
    each('[data-view-sum]', function(e){ e.textContent = s; });
    each('.drview, .sview, .smfn', function(b){
      b.classList.toggle('vbad', !!g.pending);
      if (b.classList.contains('drview')) { b.setAttribute('data-tip', t); b.setAttribute('title', t); }
    });
    var p = box();
    if (!p) return;
    var pc = api.pct(g.fz) + '%', i = STEPS.indexOf(g.fz);
    each('[data-vdev]', function(e){ e.textContent = '글자 크기 — ' + (g.phone ? '폰' : '데스크톱') + ' · 모든 화면'; }, p);
    each('[data-vpct]', function(e){ e.textContent = pc; e.setAttribute('aria-label', '글자 크기 ' + pc + ', 누르면 기본 크기로'); }, p);
    each('[data-vstep="-1"]', function(e){ e.setAttribute('aria-disabled', g.lock.fz || i <= 0 ? 'true' : 'false'); }, p);
    each('[data-vstep="1"]', function(e){ e.setAttribute('aria-disabled', g.lock.fz || i >= STEPS.length - 1 ? 'true' : 'false'); }, p);
    each('[data-vstep="0"]', function(e){ if (g.lock.fz) e.setAttribute('aria-disabled', 'true'); else e.removeAttribute('aria-disabled'); }, p);
    var gt = gapText(g.talk_gap), g0 = GAPS[0][0], g1 = GAPS[GAPS.length - 1][0];
    each('[data-vgap]', function(e){
      var d = +e.getAttribute('data-vgap'), off = g.lock.gap || (d < 0 && g.talk_gap <= g0) || (d > 0 && g.talk_gap >= g1);
      if (!d) { e.textContent = gt; e.setAttribute('aria-label', '줄 간격 ' + gt + ', 누르면 기본 간격으로'); }
      if (off) e.setAttribute('aria-disabled', 'true'); else e.removeAttribute('aria-disabled');
    }, p);
    each('[data-vfont]', function(e){
      var on = e.getAttribute('data-vfont') === g.talk_font;
      e.setAttribute('aria-checked', on ? 'true' : 'false');
      if (g.lock.font) e.setAttribute('aria-disabled', 'true'); else e.removeAttribute('aria-disabled');
      e.tabIndex = on ? 0 : -1;
    }, p);
    each('[data-vfterm]', function(e){ e.hidden = !isTerm(g.theme); }, p);
    each('[data-vtheme]', function(e){
      var on = e.getAttribute('data-vtheme') === g.theme;
      e.setAttribute('aria-checked', on ? 'true' : 'false');
      if (g.lock.theme) e.setAttribute('aria-disabled', 'true'); else e.removeAttribute('aria-disabled');
      e.tabIndex = on ? 0 : -1;
    }, p);
    /* 잠긴 손잡이가 있으면 줄 하나 — 테마가 잠겼으면 테마 칸으로, 아니면 지금 꼴의 크기 칸으로(시안 12절) */
    var lk = lockKey(g);
    each('[data-vlock]', function(e){
      e.hidden = !lk;
      if (lk) e.setAttribute('href', (window.WD_BASE || '') + '/settings?at=' + lk);
    }, p);
    each('[data-vstat]', function(e){ e.hidden = !g.pending; }, p);
  }
  /* 여닫힘 표시 — 레일·드로어 줄과, 판을 연 단추가 `aria-expanded` 를 들었으면 그 단추(대화 면 머리 단추) */
  function expanded(on){
    each('.drview', function(b){ b.setAttribute('aria-expanded', on ? 'true' : 'false'); });
    if (opener && opener.hasAttribute && opener.hasAttribute('aria-expanded')) opener.setAttribute('aria-expanded', on ? 'true' : 'false');
  }
  /* 보이는 자리인가 — 닫힌 드로어는 자리(rect)가 있어도 `visibility:hidden` 이라 포커스를 못 받는다 */
  function shown(el){
    if (!el || el.isConnected === false || !(el.getClientRects && el.getClientRects().length)) return false;
    try { return getComputedStyle(el).visibility !== 'hidden'; } catch (e) { return true; }
  }
  function first(){
    var p = box(), f = p && p.querySelector('[data-vstep="-1"]');
    if (f) f.focus({preventScroll: true});
  }
  /* 겹판 자리 — 레일·드로어 줄이면 그 상자 오른쪽 8px 에 줄과 바닥을 맞추고, 그 밖의 단추면 단추 아래(넘치면 위).
     위아래 어느 쪽에도 다 안 들면 넓은 쪽에 두고 높이를 그 자리로 줄인다(안에서 굴린다) — 연 단추를 덮으면 다시 눌러 닫을 수 없다(이슈 #20662) */
  function place(){
    if (!pop || !opener || !opener.getBoundingClientRect) return;
    pop.style.maxHeight = '';
    var a = opener.getBoundingClientRect(), side = opener.closest && opener.closest('aside.drawer');
    var w = pop.offsetWidth, h = pop.offsetHeight, W = window.innerWidth, H = window.innerHeight, x, y;
    /* 드로어는 열리며 미끄러져 들어온다(transform) — 상자의 놓인 자리(`offset*`, transform 밖)로 잰다 */
    if (side) { x = side.offsetLeft + side.offsetWidth + 8; y = a.bottom - h; }
    else {
      x = a.left; y = a.bottom + 4;
      if (y + h > H - 8) {
        var down = H - 8 - y, up = a.top - 12;
        if (h <= up || up > down) { h = Math.min(h, up); y = a.top - h - 4; } else h = down;
        pop.style.maxHeight = Math.round(Math.max(120, h)) + 'px';
      }
    }
    pop.style.left = Math.round(Math.max(8, Math.min(x, W - w - 8))) + 'px';
    pop.style.top = Math.round(Math.max(8, Math.min(y, H - h - 8))) + 'px';
  }
  function open(from, tail){
    opener = from || null;
    var S = window.esqSheet;
    if (mqPhone && mqPhone.matches && S) {
      sheetOn = true; stepped = false;
      S.open(panelHtml(true, tail), {label: '보기 설정', onClose: function(){ sheetOn = false; stepped = false; }});
      /* 한 걸음 — 뒤로 가기(와 머리 「‹」)가 시트를 닫지 않고 메뉴로 돌아온다 */
      stepped = !!(S.step && S.step(function(){ sheetOn = false; stepped = false; S.menu('', 'fn'); refocus(); }));
    } else {
      pop = D.createElement('div');
      pop.className = 'vpop';
      pop.setAttribute('role', 'dialog');
      pop.setAttribute('aria-label', '보기 설정');
      pop.innerHTML = panelHtml(false, tail);
      D.body.appendChild(pop);
      expanded(true);
    }
    paint();
    place();
    first();
  }
  /* 메뉴로 돌아오면 「보기 설정」 줄로 */
  function refocus(){ var r = D.querySelector('.sheet .sview'); if (r) r.focus({preventScroll: true}); }
  /* stay — 포커스를 옮기지 않는다(판 밖 누름). 그 밖(Esc·닫기·여는 줄 다시 누름·드로어 닫힘·폭 바뀜)은 연 자리로 돌려주고, 연 자리가
     안 보이거나 사라지는 중이면(`lost` — 닫히는 드로어는 미끄러지는 동안 아직 보인다) 메뉴 토글(`#mtog` — 드로어 Esc 가 돌려주는 자리와 같다)로 */
  function close(stay, lost){
    var back = opener;
    if (pop) { if (pop.parentNode) pop.parentNode.removeChild(pop); pop = null; expanded(false); }
    else if (sheetOn) { sheetOn = false; if (window.esqSheet && window.esqSheet.isOpen()) window.esqSheet.close(); }
    opener = null;
    if (stay === true) return;
    if (!lost && shown(back)) back.focus({preventScroll: true});
    if (!back || D.activeElement !== back) { var m = D.getElementById('mtog'); if (m) m.focus({preventScroll: true}); }
  }
  api.sum = sum;
  /* `data-view-open` 이 아닌 단추가 부르는 길(대화 면 머리 단추, 작업 6) — 다시 누름 닫기는 부르는 쪽이 `opener()` 로 가린다.
     연 단추 위 누름은 판 밖 누름으로 치지 않는다(아래 `onClick`) — 그 단추의 제 듣개가 닫을지 정한다 */
  api.openPanel = function(anchor, tail){ if (box()) close(true); open(anchor, tail); };
  api.closePanel = function(stay){ close(stay === true); };     /* stay — 포커스를 옮기지 않는다(셸이 칸 안의 Esc·누름으로 닫을 때, 이슈 #20485) */
  api.isPanel = function(){ return !!box(); };
  api.opener = function(){ return box() ? opener : null; };
  api.themeRows = themeRows;
  api.fontRows = fontRows;
  api.fontNote = function(){ return isTerm(cur.theme) ? FONT_TERM : ''; };

  function onClick(e){
    if (e.defaultPrevented || !e.target || !e.target.closest) return;
    var t = e.target, p = box(), o = t.closest('[data-view-open]'), x;
    if (o && !(p && p.contains(o))) {
      if (e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault(); e.stopPropagation();
      if (pop && opener === o) { close(); return; }
      if (p) close(true);
      open(o);
      return;
    }
    if (!p) return;
    if (!p.contains(t)) {                                      /* 겹판 밖 누름은 닫는다 — 포커스는 누른 자리에 */
      if (pop && !(opener && opener.contains && opener.contains(t))) close(true);
      return;
    }
    if ((x = t.closest('[data-vstep]'))) {
      if (x.getAttribute('aria-disabled') === 'true') return;
      var d = +x.getAttribute('data-vstep');
      if (d) api.step(d); else api.setFz(DEF);
      return;
    }
    if ((x = t.closest('[data-vgap]'))) {
      if (x.getAttribute('aria-disabled') === 'true') return;
      var gd = +x.getAttribute('data-vgap');
      if (gd) api.stepGap(gd); else api.setGap(GAP_DEF);
      return;
    }
    if ((x = t.closest('[data-vfont]'))) { api.setFont(x.getAttribute('data-vfont')); x.focus({preventScroll: true}); return; }
    if ((x = t.closest('[data-vtheme]'))) { api.pickTheme(x.getAttribute('data-vtheme')); x.focus({preventScroll: true}); return; }
    if (t.closest('[data-vretry]')) { api.retry(); return; }
    if (t.closest('[data-vclose]')) { close(); return; }
    if (t.closest('[data-vback]')) {
      e.preventDefault();
      if (stepped) history.back(); else if (window.esqSheet) { sheetOn = false; window.esqSheet.menu('', 'fn'); refocus(); }
    }
  }
  /* 판 안의 키 — 캡처로 받아 화면 키(j/k·화살표·글자)에 새지 않게 한다 */
  function onKey(e){
    var p = box();
    if (!p || e.isComposing) return;
    var t = e.target, mod = e.ctrlKey || e.metaKey || e.altKey;
    if (e.key === 'Escape') {
      /* 폰 시트는 셸 시트가 닫는다(상세 시트 Esc). 앞 층이 받은 Esc 는 비킨다 */
      if (!pop || e.defaultPrevented || mod) return;
      e.preventDefault(); e.stopPropagation();
      close();
      return;
    }
    if (mod || !t || !p.contains(t)) return;
    var r = t.closest && t.closest('[data-vtheme],[data-vfont]'), ra = r && r.hasAttribute('data-vfont') ? 'data-vfont' : 'data-vtheme';
    if (r && /^(ArrowDown|ArrowUp|ArrowLeft|ArrowRight|Home|End)$/.test(e.key)) {
      var list = Array.prototype.slice.call(p.querySelectorAll('[' + ra + ']')), i = list.indexOf(r), n = list.length;
      var j = e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : (i + (/Down|Right/.test(e.key) ? 1 : -1) + n) % n;
      e.preventDefault(); e.stopPropagation();
      if (ra === 'data-vfont') api.setFont(list[j].getAttribute(ra)); else api.pickTheme(list[j].getAttribute(ra));
      list[j].focus({preventScroll: true});
      return;
    }
    if (e.key === 'Tab' && pop) {
      var f = Array.prototype.filter.call(pop.querySelectorAll('button, a[href]'), function(x){ return x.tabIndex >= 0 && shown(x); });
      if (f.length) {
        var k = f.indexOf(t);
        e.preventDefault(); e.stopPropagation();
        f[e.shiftKey ? (k <= 0 ? f.length - 1 : k - 1) : (k < 0 || k === f.length - 1 ? 0 : k + 1)].focus();
      }
      return;
    }
    if (e.key.length === 1 || e.key === 'Enter') e.stopPropagation();   /* Enter·Space 는 단추의 제 누름이다 */
  }
  /* ── 두 손가락(이슈 #20394 판 2) ─────────────────────────────────────────────────────────────────────────────
     폰(터치)에서 관제소 어느 화면이든 두 손가락 벌리기·오므리기는 브라우저 확대 대신 전역 글자 크기를 한 단계씩 바꾼다. 이 파일이 셸 번들
     맨 앞이라 모든 셸 문서·칸 문서·따로 창과 단계 껍데기가 싣는다 — 셈을 여기 한 곳에 둔다(대화 면 `web/talkzoom.js` 는 막기만 남긴다).
     뿌리 표지 둘 — `vz-bz`(브라우저로 이미 확대된 채), `vz-pinch`(터치 기기이고 확대 안 됨 — 앱이 두 손가락을 받는다). 확대는 맨 위 창의
     `visualViewport` 로 읽는다: 껍데기 문서를 2배로 확대해도 칸 iframe 의 `visualViewport.scale` 은 1 이다(사본 실측). 막기는 CSS
     (`web/shell.css` `html.vz-pinch{touch-action:…}`)가 하고, 듣개는 수동(`passive:true`)이라 스크롤이 JS 를 기다리지 않는다. 확대된 채면
     표지가 떨어져 손짓이 브라우저로 돌아간다 — 되돌릴 길이 남아야 한다. 뿌리에 `vz-free` 가 있으면 `vz-pinch` 를 달지 않는다(#20420 ② — 단계 껍데기가
     맨 칸이 앱 문서가 아닌 때(리포트·`/show`: view.js 를 안 싣는다)에 달아 그 칸 안 집기를 브라우저에 돌려준다, `web/stage.js` `pinchFree`).
     `api.markPinch` 로 껍데기가 표지를 다시 매기게 한다. 그림 덮개(`.tm-ov`, 1~4배)와 이슈 그림의 무대(`.gk-stage`, 이슈 #20806 `web/graphkit.js`)는 제 두 손가락을 쓰므로 뺀다 */
  var PINCH = 1.15, BUZZ = 10, OWN = '.tm-ov,.gk-stage', VZ = 'vz-pinch', FREE = 'vz-free';
  function topVV(){ var v = null; try { v = window.top.visualViewport; } catch (e) { v = null; } return v || window.visualViewport || null; }
  function bz(){ var v = topVV(); return !!(v && v.scale > 1.01); }
  api.zoomed = bz;
  try {
    var mqCoarse = mm('(pointer:coarse)'), pin = null, ownVV = window.visualViewport || null, upVV = null;
    var mark = function(){
      try {
        var c = R.classList, z = bz();
        if (!c) return;
        if (z) c.add('vz-bz'); else c.remove('vz-bz');
        if (!z && mqCoarse && mqCoarse.matches && !c.contains(FREE)) c.add(VZ); else c.remove(VZ);
      } catch (e) { /* 뿌리 표지를 못 단다(가짜 문서) */ }
    };
    api.markPinch = mark;
    var pinching = function(){ try { return !!R.classList && R.classList.contains(VZ); } catch (e) { return false; } };
    var inOwn = function(t){ return !!(t && t.closest && t.closest(OWN)); };
    var span = function(ts){ return Math.hypot(ts[0].clientX - ts[1].clientX, ts[0].clientY - ts[1].clientY); };
    var pinchStep = function(d){
      var was = get().fz, t = window.talkZoom;
      if (t && typeof t.step === 'function') t.step(d, true); else api.bump(d);
      if (get().fz !== was) { try { navigator.vibrate(BUZZ); } catch (e) { /* 진동이 없는 기기 */ } }
    };
    mark();
    if (ownVV && ownVV.addEventListener) ownVV.addEventListener('resize', mark);
    upVV = topVV();
    if (upVV && upVV !== ownVV && upVV.addEventListener) {
      upVV.addEventListener('resize', mark);
      window.addEventListener('pagehide', function(){ try { upVV.removeEventListener('resize', mark); } catch (e) { /* 이미 닫힌 창 */ } });
      /* 뒤로가기 캐시에서 되살아나면 pagehide 가 뗀 듣개를 다시 걸고, 얼어 있던 동안의 확대를 다시 읽는다 */
      window.addEventListener('pageshow', function(e){
        if (!e || !e.persisted) return;
        try { upVV.addEventListener('resize', mark); } catch (er) { /* 닫힌 창 */ }
        mark();
      });
    }
    if (mqCoarse) { if (mqCoarse.addEventListener) mqCoarse.addEventListener('change', mark); else if (mqCoarse.addListener) mqCoarse.addListener(mark); }
    D.addEventListener('touchstart', function(e){
      var ts = e.touches, ok = !!ts && ts.length === 2 && pinching();
      for (var i = 0; ok && i < ts.length; i++) if (inOwn(ts[i].target)) ok = false;
      pin = ok ? {d0: span(ts)} : null;
    }, {passive: true});
    D.addEventListener('touchmove', function(e){
      var ts = e.touches;
      if (!pin || !ts || ts.length !== 2) return;
      var d = span(ts);
      if (!pin.d0) { pin.d0 = d; return; }
      if (d / pin.d0 >= PINCH) pinchStep(1);
      else if (d / pin.d0 <= 1 / PINCH) pinchStep(-1);
      else return;
      pin.d0 = d;
    }, {passive: true});
    var lift = function(e){ if (!e.touches || e.touches.length < 2) pin = null; };
    D.addEventListener('touchend', lift, {passive: true});
    D.addEventListener('touchcancel', lift, {passive: true});
    /* iOS Safari 는 집기를 gesture* 로도 낸다 — 이 둘은 CSS 가 막지 못하는 이벤트라 직접 막는다(수동이 아니다) */
    var gesture = function(e){ if (pinching() && !inOwn(e.target)) e.preventDefault(); };
    D.addEventListener('gesturestart', gesture);
    D.addEventListener('gesturechange', gesture);
  } catch (e) { /* 문서·창 듣개를 못 단다(가짜 문서) */ }

  on(paint);
  try {
    paint();
    /* 누름은 문서가 다 실린 뒤에 건다 — 셸 시트(sheet.js)의 캡처가 먼저 돌아 시트 막을 눌러 닫은 손가락의 뒤따르는 click 을 먹은 것
       (`defaultPrevented`)을 여기서 열지 않는다(web/scope.js 와 같다) */
    if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', function(){ D.addEventListener('click', onClick, true); });
    else D.addEventListener('click', onClick, true);
    D.addEventListener('keydown', onKey, true);
    /* 드로어가 닫히면(스크림·메뉴 단추) 그 오른쪽 판도 닫는다 */
    D.addEventListener('change', function(e){ if (pop && e.target && e.target.id === 'mtog' && !e.target.checked) close(false, true); });
    /* 폭이 1180 을 넘나들어 연 줄이 사라졌으면(레일 → 닫힌 드로어) 판을 닫는다 — 아니면 자리만 다시 잰다. 닫힌 드로어는 미끄러져 나가는
       동안 아직 보여서 폭과 토글로 가린다 */
    var mqRail = mm('(min-width:1180px)');
    window.addEventListener('resize', function(){
      if (!pop) return;
      var mt = D.getElementById('mtog'), gone = !!(opener && opener.closest && opener.closest('aside.drawer')) &&
        !(mqRail && mqRail.matches) && !(mt && mt.checked);
      if (gone || !shown(opener)) close(false, true); else place();
    });
    if (mqPhone) {
      var shut = function(){ if (pop) close(true); };
      if (mqPhone.addEventListener) mqPhone.addEventListener('change', shut); else if (mqPhone.addListener) mqPhone.addListener(shut);
    }
  } catch (e) { /* 문서·창 듣개를 못 단다(가짜 문서) */ }
})();
