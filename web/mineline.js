/* 「내가 할 일」 한 줄 담기(이슈 #20152 판 2). 앞 절은 DOM 을 모르는 순수 함수(`window.wdMineLine`)이고 뒤 절이 화면 손이다.
   앞 절의 `parse` 는 서버 정본 `mineline.py` 와 한 줄씩 같다 — 하나를 고치면 다른 하나와 사례 표(`tests/mineline_cases.py`)를 함께
   고친다(대조 시험 `tests/test_mineline_pure_js.py`). 날짜는 'YYYY-MM-DD' 글로만 다루고 셈은 UTC 날 수로 한다(시간대가 끼지 않는다).
   `~매주` 는 판 3 이 풀었다 — 요일 셈(`canon`·`firstOn`·`wk`)은 `mineweek.py` 의 `canon`·`first_on`·`word` 와 같다(대조 시험이 잰다). */
(function(){
  if (window.wdMineLine) return;
  var WD = '일월화수목금토';
  var TIME = /^([01]?\d|2[0-3]):[0-5]\d$/, WEEKDAY = /^([일월화수목금토])(요일)?$/, MD = /^(\d{1,2})\/(\d{1,2})$/, NUM = /^[0-9]+$/,
      TAG = /^[^\s,:]{1,40}$/, NAME_MAX = 40, WEEK = /^매주([월화수목금토일,]*)$/, WEEK_NEXT = /^[월화수목금토일,]+$/,
      DAYS = '월화수목금토일', DESK = '월화수목금';
  var NOT_DATE = '」은 날짜가 아니라서 글에 두었다', ISSUE_NO = '」은 이슈 번호로 보고 글에 두었다', NOT_TAG = '」은 프로젝트·태그로 읽지 않고 글에 두었다',
      AT_NOTE = '」은 글에 두었다. 세션은 담은 뒤 이슈에서 띄운다';
  function bare(s){ return String(s || '').replace(/\s+/g, ''); }
  function day(s){ var a = s.split('-'); return Date.UTC(+a[0], a[1] - 1, +a[2]) / 864e5; }
  function iso(n){ return new Date(n * 864e5).toISOString().slice(0, 10); }
  function dow(s){ return new Date(day(s) * 864e5).getUTCDay(); }
  /* 요일 글자만 하나씩 월~일 차례로(`mineweek.canon`), 그 요일 가운데 t 부터(그날 포함) 첫 날(`mineweek.first_on` — q 는 비지 않는다) */
  function canon(s){ s = String(s || ''); var o = ''; for (var i = 0; i < DAYS.length; i++) if (s.indexOf(DAYS[i]) >= 0) o += DAYS[i]; return o; }
  function firstOn(q, t){ var n = day(t); while (q.indexOf(WD[dow(iso(n))]) < 0) n++; return iso(n); }
  function like(names, b){
    for (var i = 0; i < names.length; i++) {
      var q = bare(names[i]), k = 0;
      for (var j = 0; j < Math.min(q.length, b.length); j++) if (q[j] === b[j]) k++;
      if (k >= 2 && Math.abs(q.length - b.length) <= 1 && k >= b.length - 1) return names[i];
    }
    return '';
  }
  function due(b, t, notes){
    var m, n;
    if (b === '오늘') return t;
    if (b === '내일') return iso(day(t) + 1);
    if (b === '모레') return iso(day(t) + 2);
    if ((m = WEEKDAY.exec(b))) { n = day(t); while (dow(iso(n)) !== WD.indexOf(m[1])) n++; return iso(n); }
    if ((m = MD.exec(b))) {
      var mo = +m[1], dd = +m[2], f = function(y){ return y + '-' + ('0' + mo).slice(-2) + '-' + ('0' + dd).slice(-2); }, y = +t.slice(0, 4), d;
      if (mo < 1 || mo > 12 || dd < 1 || iso(day(f(y))) !== f(y)) return '';
      d = f(y);
      if (day(d) < day(t)) {
        if (iso(day(f(y + 1))) !== f(y + 1)) return '';
        d = f(y + 1); notes.push('올해 ' + mo + '/' + dd + ' 은 지났다. 내년으로 읽었다');
      }
      return d;
    }
    return '';
  }
  function parse(text, names, t, lit){
    var r = {title: '', due: '', time: '', proj: '', tag: '', is_new: false, like: '', pick: [], rec: '', raw: {}, notes: []},
        title = [], w = String(text || '').trim().split(/\s+/).filter(Boolean), i = 0;
    names = names || []; lit = lit || [];
    while (i < w.length) {
      var x = w[i], b = x.slice(1);
      i++;
      if (lit.indexOf(x) >= 0) { title.push(x); continue; }
      if (x[0] === '#' && b) {
        if (NUM.test(b)) { title.push(x); r.notes.push('「' + x + ISSUE_NO); continue; }
        if (r.raw.proj) { title.push(x); continue; }
        var tg = '', eq = function(v){ return names.filter(function(p){ return bare(p) === v; })[0] || ''; }, e = eq(b);
        if (!e && b.indexOf('/') > 0) { tg = b.slice(b.indexOf('/') + 1); b = b.slice(0, b.indexOf('/')); e = eq(b); }
        if ((tg && !TAG.test(tg)) || (!e && b.length > NAME_MAX)) { title.push(x); r.notes.push('「' + x + NOT_TAG); continue; }
        var c = names.filter(function(p){ return bare(p).indexOf(b) === 0; });
        r.raw.proj = x; r.tag = tg;
        if (!e && c.length > 1) { r.pick = c; continue; }
        r.proj = e || c[0] || b; r.is_new = !e && !c.length;
        if (r.is_new) r.like = like(names, b);
        continue;
      }
      if (x[0] === '~' && b && !r.due) {
        var raw = x, d = '', m = WEEK.exec(b), q;
        if (m) {
          q = m[1];
          if (!q && i < w.length && WEEK_NEXT.test(w[i]) && canon(w[i])) { q = w[i]; raw += ' ' + w[i]; i++; }
          if (canon(q)) { d = firstOn(canon(q), t); r.rec = canon(q); }
        }
        if (!d) d = due(b, t, r.notes);
        if (!d) { title.push(x); r.notes.push('「' + x + NOT_DATE); continue; }
        r.due = d;
        if (i < w.length && TIME.test(w[i])) { r.time = w[i]; raw += ' ' + w[i]; i++; }
        r.raw.due = raw;
        continue;
      }
      if (x[0] === '@' && b) r.notes.push('「' + x + AT_NOTE);
      title.push(x);
    }
    if (r.time && title.length) title.push('· ' + r.time + '까지');
    r.title = title.join(' ');
    return r;
  }
  function md(s){ return +s.slice(5, 7) + '/' + (+s.slice(8)) + '(' + WD[dow(s)] + ')'; }
  function rel(s, t){ var d = day(s) - day(t); return d < 0 ? -d + '일 지남' : d === 0 ? '오늘' : d === 1 ? '내일' : d === 2 ? '모레' : d <= 14 ? d + '일 뒤' : ''; }
  /* 기한 단추 넷 — 오늘, 내일, 그리고 오늘·내일이 아닌 가장 가까운 금과 월(날짜 차례). 단추 글은 「오늘」·「내일」·「12/11(금)」 */
  function days(t){
    var up = function(n){ var d = day(t) + 2; while (dow(iso(d)) !== n) d++; return iso(d); };
    var out = [{k: 'due', label: '오늘', date: t, put: '~오늘'}, {k: 'due', label: '내일', date: iso(day(t) + 1), put: '~내일'}];
    [up(5), up(1)].sort().forEach(function(d){ out.push({k: 'due', label: md(d), date: d, put: '~' + (+d.slice(5, 7)) + '/' + (+d.slice(8))}); });
    return out;
  }
  /* 단추가 눌린 꼴인가 — 판정은 여기 하나다(`put` 과 그리기가 같이 부른다). 매주가 걸린 동안 기한 날짜 단추는 눌린 꼴이 아니다 */
  function pressed(r, btn){
    if (btn.k === 'rec') return canon(r.rec).indexOf(btn.day) >= 0;
    if (btn.k === 'due') return r.due === btn.date && !r.rec;
    return r.proj === btn.name && !r.is_new;
  }
  /* 단추 하나를 글에 넣는다 — 읽힌 같은 종류 조각이 있으면 그 자리를 바꾸고, 눌린 단추면 조각을 뺀다. 시각은 남긴다. 「글로 두기」 한 조각은
     글로 남는다(lit 는 그대로 — 단추는 다른 값을 넣을 뿐이다). 매주 단추는 기한 조각 자리에서 그 요일을 넣거나 빼고, 다 빠지면 조각이 빠진다.
     btn: {k:'due', date, put} | {k:'proj', name, put} | {k:'rec', day}. 돌려주는 것: 새 글 */
  function put(text, btn, r){
    var raw = r.raw[btn.k === 'rec' ? 'due' : btn.k], n = btn.put, on = pressed(r, btn), q;
    if (btn.k === 'rec') {
      q = canon(on ? canon(r.rec).replace(btn.day, '') : r.rec + btn.day);
      n = q ? '~매주' + q + (r.time ? ' ' + r.time : '') : '';
    }
    else if (on) n = '';
    else if (btn.k === 'due' && r.time) n = btn.put + ' ' + r.time;
    var t = String(text || '').trim().split(/\s+/).filter(Boolean).join(' ');
    t = raw ? (' ' + t + ' ').replace(' ' + raw + ' ', ' ' + n + ' ') : t + ' ' + n;
    t = t.replace(/\s+/g, ' ').replace(/^ /, '');
    return n ? t.replace(/ ?$/, ' ') : t.replace(/ $/, '');
  }
  /* 프로젝트 단추 — names 는 서버가 준 차례(설정 `mine.proj_order`). 접힌 동안 데스크톱 여섯·폰 셋, 남으면 「모두 N」 */
  function projButtons(names, phone, all){
    var few = all ? names.slice() : names.slice(0, phone ? 3 : 6);
    return {few: few.map(function(x){ return {k: 'proj', name: x, put: '#' + bare(x), label: x}; }), more: names.length > few.length ? names.length : 0};
  }
  /* 매주 단추 — 월~금, 그리고 걸린 토·일(`mineweek.buttons`). 「매주 월·목」(`mineweek.word`) */
  function weekButtons(rec){
    var got = canon(rec), all = DESK + (got.indexOf('토') >= 0 ? '토' : '') + (got.indexOf('일') >= 0 ? '일' : ''), out = [];
    for (var i = 0; i < all.length; i++) out.push({k: 'rec', day: all[i], label: all[i], on: got.indexOf(all[i]) >= 0});
    return out;
  }
  function wk(rec){ return '매주 ' + canon(rec).split('').join('·'); }
  window.wdMineLine = {parse: parse, bare: bare, md: md, rel: rel, days: days, put: put, pressed: pressed, projButtons: projButtons,
                       weekButtons: weekButtons, wk: wk, PROJ_DESK: 6, PROJ_PHONE: 3};
})();

/* ── 뒤 절: 화면 손(이슈 #20152 판 2 작업 5·6) ── 표식은 mine_view.py 머리 주석(`oneline_form`).
   - 상태는 쪽 안 메모리 하나 `S = {text, lit, gal, all, open, busy}` — 데스크톱 칸(`form[data-mol]`)과 폰 시트(`[data-mol-sheet]`)가 같이 쓴다.
     닫았다 다시 연 시트에도 친 글·글로 둔 조각·갈래가 그대로다. 30초 갱신은 목록 조각만 가니 칸은 그대로 산다(칸은 목록 밖).
   - 글을 칠 때마다 `parse(글, 이름, 기기 오늘, lit)` 로 미리 보기(`[data-mol-pv]`)를 다시 그린다 — 「이렇게 담긴다」와 기한·프로젝트 조각,
     남은 제목, 고르기·비슷한 이름·글로 둔 까닭 줄, 그리고 단추 줄 「기한」(`days`)·「매주」(`weekButtons`, 판 3)·「프로젝트」(`projButtons` + 「모두 N」).
     매주가 걸리면 기한 조각은 「매주 월·목 · 다음 12/10(목)」이고 기한 날짜 단추는 눌린 꼴이 아니다(눌림 판정은 `pressed` 하나). 조각 닫기는
     그 조각 첫 낱말을 `S.lit` 에 넣는다(글로 두기). 단추는 `put` 으로 글을 바꾸고 칸에 포커스를 돌린다. 데스크톱 미리 보기는 칸에 포커스가
     들면 펴지고 칸 밖을 누르거나 Esc 면 접힌다(한 번 더 Esc 면 칸에서 나간다). 폰 시트에서는 늘 펴져 있다.
   - 담기 — Enter(한글 조합 중은 아니다)·「담기」. 제목이 비거나 고를 프로젝트가 남으면 보내지 않는다. 보내는 칸은 `text`·`lit`(줄바꿈)·
     `gal`·`seen=1` 과 본 값(`title`·`due`·`proj`·`proj_new`·`tag`·`rec`)·`fmt=json`. 보내기·알림·되돌리기·목록 다시 받기는 판 1 의
     `window._mineKit`(web/minememo.js), 짚기는 `window._mineLanded`(web/minedrag.js). 받아지면 칸을 비우고(데스크톱은 포커스가 칸에 남는다,
     폰은 시트를 닫는다) 알림 「#n …」에 10초 되돌리기(답의 `undo` 칸을 그대로 되보낸다). 거절·500·끊김이면 칸 글·조각·갈래는 그대로이고
     아래 빨간 한 줄(서버 글, 500 이거나 없으면 「담지 못했다. 친 글은 그대로 있다」).
   - 친 글·글로 둔 조각·갈래는 이 기기에 남는다(web/keep.js `mine-line`, 이슈 #20683) — 화면을 떠났다 와도 칸과 시트에 다시 서고 「이어 쓰는 중 · 비우기」
     줄이 선다. 담기면 지운다.
   - `window._mineLineOpen()` — 데스크톱은 칸에 포커스, 폰은 시트(`[data-mol-open]` — 빠른 액션 「할 일 담기」가 누르는 숨은 단추와 빈 탭 단추).
     키 `n` 은 web/keys.js `newIssue()` 가 이 칸을 먼저 찾는다.
   이벤트는 문서 위임만 쓰고 자리는 data 속성으로 찾는다 — 이 파일이 짓는 것(미리 보기 속)만 제 이름(mol-)을 단다(flow.js 머리 규칙). */
(function(){
  if (window._mineLine || !window.wdMineLine || typeof document === 'undefined' || !document.documentElement) return;
  window._mineLine = 1;
  var L = window.wdMineLine;
  var PHONE = window.matchMedia ? window.matchMedia('(max-width:1179px) and (pointer:coarse)') : {matches: false};
  var HEAD = '이렇게 담긴다', NO_TITLE = '제목이 아직 없다', FAIL = '담지 못했다. 친 글은 그대로 있다', SHEET = '할 일 담기';
  var HINT = '그냥 치고 Enter 를 누르면 할 일이 된다. 기한과 프로젝트는 아래를 누르거나 「#프로젝트 ~금」처럼 함께 친다.';
  var LOST = '보냈는지 모른다 — 목록을 다시 받았다', WARN_DAYS = 300;
  /* t: 마지막으로 그린 때의 기기 날짜 — 담기·단추는 그 날로 읽는다(사람이 본 날짜가 이긴다, 1회차 11절 3 — 자정을 넘겨 눌러도) */
  var S = {text: '', lit: [], gal: 'todo', all: false, open: false, busy: false, t: ''}, BTN = [];   /* BTN: 그리는 중인 칸의 단추 값 — 다 그리면 그 칸(`_molBtn`)에 둔다 */

  function esc(t){ return String(t).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function pad(n){ return ('0' + n).slice(-2); }
  function today(){ var d = new Date(); return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); }
  function dn(s){ var a = s.split('-'); return Date.UTC(+a[0], a[1] - 1, +a[2]) / 864e5; }
  function iso(n){ return new Date(n * 864e5).toISOString().slice(0, 10); }
  function form(){ return document.querySelector('form[data-mol]'); }
  function sheet(){ return document.querySelector('[data-mol-sheet]'); }
  function names(){ var f = form(); try { return JSON.parse(f.getAttribute('data-mol-proj') || '[]'); } catch (e) { return []; } }
  /* 지금 손이 닿는 칸 — 시트가 열렸으면 시트, 아니면 데스크톱 칸 */
  function rootOf(el){ return el && el.closest ? el.closest('form[data-mol], [data-mol-sheet]') : null; }
  function isSheet(root){ return !!(root && root.hasAttribute('data-mol-sheet')); }
  function field(root){ return root ? root.querySelector('[data-mol-text]') : null; }
  function read(){ return L.parse(S.text, names(), S.t || today(), S.lit); }
  /* 담은 프로젝트가 목록에 없으면 더한다 — 다음 미리 보기가 같은 이름을 또 「새 프로젝트」라 하지 않게 */
  function addName(n){
    var f = form(), ns = names();
    if (!f || !n || ns.indexOf(n) >= 0) return;
    ns.unshift(n);
    f.setAttribute('data-mol-proj', JSON.stringify(ns));
  }
  /* 그린 뒤 날이 바뀌었으면 기한 단추의 「~오늘」·「~내일」은 그린 날의 날짜 꼴(`~M/D`)로 넣는다 — 단추가 보인 날짜가 들어간다 */
  function sameDay(b){
    if (b.k !== 'due' || !S.t || today() === S.t) return b;
    return {k: 'due', date: b.date, put: '~' + (+b.date.slice(5, 7)) + '/' + (+b.date.slice(8))};
  }

  function chip(k, inner, warn, close){
    return '<span class="mol-c' + (warn ? ' warn' : '') + '" data-mol-chip="' + k + '">' + inner
      + '<button type="button" class="mol-x" data-mol-lit="' + k + '" aria-label="' + close + '">' + icon('close') + '</button></span>';
  }
  function btn(b, on, label, cls){
    BTN.push(b);
    return '<button type="button" class="mol-b' + (cls ? ' ' + cls : '') + '" data-mol-i="' + (BTN.length - 1) + '"'
      + (on == null ? '' : ' aria-pressed="' + (on ? 'true' : 'false') + '"') + '>' + label + '</button>';
  }
  function paint(root){
    if (!root) return;
    var pv = root.querySelector('[data-mol-pv]'), phone = isSheet(root);
    if (!pv) return;
    S.t = today();
    var t = S.t, r = read(), h = '';
    BTN = [];
    if (!S.text.trim()) h += '<p class="mol-hint">' + esc(HINT) + '</p>';
    else {
      h += '<div class="mol-h"><span class="mol-hd">' + HEAD + '</span>';
      if (r.due && r.rec) h += chip('due', '<b>' + esc(L.wk(r.rec)) + '</b> · 다음 ' + esc(L.md(r.due)), false, '기한으로 읽지 않고 글로 두기');
      else if (r.due) {
        var n = dn(r.due) - dn(t), rel = L.rel(r.due, t), yr = r.due.slice(0, 4) !== t.slice(0, 4) ? r.due.slice(0, 4) + '년 ' : '';
        var warn = n > WARN_DAYS || r.notes.some(function(x){ return x.indexOf('내년으로 읽었다') >= 0; });
        h += chip('due', yr + '<b>' + esc(L.md(r.due)) + '</b> 까지' + (rel ? ' · ' + esc(rel) : ''), warn, '기한으로 읽지 않고 글로 두기');
      }
      if (r.proj) h += chip('proj', (r.is_new ? '새 프로젝트 ' : '') + '<b>' + esc(r.proj) + '</b>' + (r.tag ? ' · 태그 ' + esc(r.tag) : ''), false,
                           '프로젝트로 읽지 않고 글로 두기');
      h += r.title ? '<span class="mol-t">' + esc(r.title) + '</span>' : '<span class="mol-t none">' + NO_TITLE + '</span>';
      h += '</div>';
      if (r.pick.length) {
        h += '<div class="mol-ln ask" data-mol-pick>' + esc('「' + (r.raw.proj || '') + '」에 맞는 프로젝트가 여럿이다. 고르면 담을 수 있다');
        r.pick.forEach(function(x){ h += btn({k: 'proj', name: x, put: '#' + L.bare(x)}, null, esc(x)); });
        h += '<button type="button" class="mol-b" data-mol-lit="proj">글로 두기</button></div>';
      }
      if (r.like) h += '<div class="mol-ln">' + esc('비슷한 이름 「' + r.like + '」이 있다')
        + btn({k: 'proj', name: r.like, put: '#' + L.bare(r.like)}, null, '그것으로 바꾸기') + '</div>';
      r.notes.forEach(function(x){ h += '<p class="mol-ln">' + esc(x) + '</p>'; });
    }
    h += '<div class="mol-row" role="group" aria-label="기한"><span class="mol-lb">기한</span>';
    L.days(t).forEach(function(d){ h += btn(d, L.pressed(r, d), esc(d.label)); });
    h += '<button type="button" class="mol-b" data-mol-other>' + icon('event') + '다른 날</button>'
      + '<input type="date" class="mol-date" data-mol-date tabindex="-1" aria-label="다른 날" min="' + t + '" max="' + iso(dn(t) + 364) + '"></div>';
    /* 「매주」 줄(판 3, 계획이 정한 것 12) — 월~금과 글에 걸린 토·일. 누르면 그 요일을 매주 조각에 넣거나 뺀다(`put`) */
    h += '<div class="mol-row" role="group" aria-label="매주"><span class="mol-lb">매주</span>';
    L.weekButtons(r.rec).forEach(function(b){ h += btn(b, L.pressed(r, b), esc(b.label)); });
    h += '</div>';
    var pb = L.projButtons(names(), phone, S.all);
    if (pb.few.length) {
      h += '<div class="mol-row" role="group" aria-label="프로젝트"><span class="mol-lb">프로젝트</span>';
      pb.few.forEach(function(b){ h += btn(b, L.pressed(r, b), esc(b.label)); });
      if (pb.more) h += '<button type="button" class="mol-b more" data-mol-all>모두 ' + pb.more + '</button>';
      h += '</div>';
    }
    pv.innerHTML = h;
    root._molBtn = BTN;
    pv.hidden = !phone && !S.open;
  }
  function err(root, text){
    var e = root && root.querySelector('[data-mol-err]');
    if (!e) return;
    e.innerHTML = text ? icon('report_problem') + esc(text) : '';
    e.hidden = !text;
  }
  function sync(root){
    var f = field(root);
    if (f && f.value !== S.text) f.value = S.text;
    var g = root && root.querySelector('select[data-mol-gal]');
    if (g) g.value = S.gal;
    if (root) Array.prototype.forEach.call(root.querySelectorAll('[data-mol-gal-b]'), function(b){
      b.setAttribute('aria-pressed', b.getAttribute('data-mol-gal-b') === S.gal ? 'true' : 'false');
    });
  }
  function both(f){ var a = form(), b = sheet(); if (a) f(a); if (b) f(b); }
  /* 기기의 글(`S.kept` 는 이 창이 마지막으로 보거나 적은 것, `S.from` 은 되살린 글을 쓴 때) */
  var KEEP = 'mine-line';
  function stash(){
    var K = window.wdKeep, ok = true;
    if (!K) return;
    if (S.text.trim()) ok = K.set(KEEP, {text: S.text, lit: S.lit, gal: S.gal}); else K.del(KEEP);
    S.kept = S.text;
    both(function(x){ K.own(x, ok); });
    if (!S.text.trim() && S.from) { S.from = 0; both(mark); }
  }
  function take(e){
    var v = e && e.v || {};
    S.text = S.kept = v.text || ''; S.lit = v.lit || []; S.gal = v.gal || 'todo'; S.from = S.text ? e.at : 0;
    both(sync); both(paint); both(mark);
  }
  function mark(root){
    var K = window.wdKeep, old = root.querySelector('.kp-line');
    if (old) old.remove();
    if (!K || !K.line) return;
    K.own(root, true);
    if (!S.from) return;
    root.insertBefore(K.line(S.from, function(){ S.gal = 'todo'; setText(root, ''); }), root.firstChild);
  }
  function begin(){
    var K = window.wdKeep, e = K && K.get && K.get(KEEP);
    if (!K || !K.on) return;
    if (e) take(e);
    K.on(KEEP, function(x){ if (!S.busy && S.text === (S.kept || '')) take(x); });      /* 다른 창이 담았거나 더 썼다 — 여기서 따로 친 글은 두고 */
  }
  if (window.wdKeep || document.readyState !== 'loading') begin(); else document.addEventListener('DOMContentLoaded', begin);
  function setText(root, text){
    S.text = text;
    if (!S.text.trim()) S.lit = [];
    both(sync); stash();
    var f = field(root);
    if (f) { f.focus(); try { f.setSelectionRange(f.value.length, f.value.length); } catch (e) {} }
    paint(root);
  }

  /* ── 담기 ── */
  function send(root){
    if (!root || S.busy) return;
    var K = window._mineKit, r = read(), f = form();
    if (!r.title || r.pick.length) { S.open = true; paint(root); var x = field(root); if (x) x.focus(); return; }
    if (!K || !f) { err(root, FAIL); return; }
    var url = f.getAttribute('action'), token = f.getAttribute('data-token');
    S.busy = true; root.setAttribute('aria-busy', 'true');
    err(root, '');
    K.post(url, {token: token, text: S.text, lit: S.lit.join('\n'), gal: S.gal, seen: '1', title: r.title, due: r.due, proj: r.proj,
                 proj_new: r.is_new ? '1' : '', tag: r.tag, rec: r.rec, fmt: 'json'}).then(function(j){
      S.busy = false; root.removeAttribute('aria-busy');
      if (!j || j.ok !== true) { err(root, j && j.said && !(j.http >= 500) ? j.said : FAIL); return; }
      landed(root, j, url, token);
    }, function(){ S.busy = false; root.removeAttribute('aria-busy'); err(root, FAIL); });
  }
  function landed(root, j, url, token){
    var K = window._mineKit, phone = isSheet(root);
    addName(j.proj);
    S.text = ''; S.lit = []; S.all = false; S.gal = 'todo'; S.open = false; stash();
    both(sync); both(function(x){ err(x, ''); paint(x); });
    if (phone) { if (window.esqSheet) window.esqSheet.close(); }
    else { var x = field(root); if (x) x.focus(); }
    var text = '#' + j.iid + ' ' + (j.said || ''), un = j.undo ? function(){ unadd(j.iid, url, token, j.undo); } : null;
    K.say(text, un);
    K.again(true).then(function(){
      if (window._mineLanded) window._mineLanded(j.iid, j.sec, function(tail){ K.say(text + tail, un); });
    });
  }
  function unadd(iid, url, token, undo){
    var K = window._mineKit, f = {token: token, fmt: 'json'};
    Object.keys(undo).forEach(function(n){ f[n] = undo[n]; });
    K.post(url, f).then(function(j){
      K.say('#' + iid + ' ' + (j && j.ok === true ? j.said || '되돌렸다' : '되돌리지 못했다 — ' + ((j && j.said) || '')));
      K.again(false);
    }, function(){ K.say('#' + iid + ' ' + LOST); K.again(false); });
  }

  /* ── 폰 시트 ── */
  function openSheet(){
    var tpl = document.querySelector('template[data-mol-tpl]');
    if (!tpl || !window.esqSheet || !window.esqSheet.open(tpl.innerHTML, {label: SHEET})) return false;
    var sh = sheet();
    if (!sh) return false;
    sync(sh); paint(sh); mark(sh);
    var f = field(sh);
    if (f) { f.focus(); try { f.setSelectionRange(f.value.length, f.value.length); } catch (e) {} }
    return true;
  }
  window._mineLineOpen = function(){
    if (PHONE.matches) return openSheet();
    var f = form(), x = field(f);
    if (!x) return false;
    S.open = true; x.focus(); paint(f);
    return true;
  };

  /* ── 듣개 ── */
  document.addEventListener('input', function(e){
    var root = rootOf(e.target);
    if (!root || !e.target.hasAttribute('data-mol-text')) return;
    S.text = e.target.value;
    if (!S.text.trim()) S.lit = [];
    S.open = true;
    paint(root); stash();
  });
  document.addEventListener('change', function(e){
    var t = e.target, root = rootOf(t);
    if (!root) return;
    if (t.matches('select[data-mol-gal]')) { S.gal = t.value; stash(); return; }
    if (t.matches('[data-mol-date]') && /^\d{4}-\d{2}-\d{2}$/.test(t.value)) {
      var v = t.value, b = {k: 'due', date: v, put: '~' + (+v.slice(5, 7)) + '/' + (+v.slice(8))};
      setText(root, L.put(S.text, b, read()));
    }
  });
  document.addEventListener('focusin', function(e){
    var root = rootOf(e.target);
    if (!root || isSheet(root) || !e.target.hasAttribute('data-mol-text') || S.open) return;
    S.open = true; paint(root);
  });
  /* 미리 보기 속 단추는 누를 때 포커스를 칸에서 빼앗지 않는다 — 칸 밖 누름만 미리 보기를 접는다 */
  document.addEventListener('mousedown', function(e){
    var t = e.target && e.target.closest ? e.target.closest('[data-mol-pv] button') : null;
    if (t) e.preventDefault();
  });
  document.addEventListener('pointerdown', function(e){
    var f = form();
    if (!f || !S.open || (e.target && f.contains(e.target))) return;
    S.open = false; paint(f);
  });
  document.addEventListener('keydown', function(e){
    var t = e.target, root = rootOf(t);
    if (!root || !t.hasAttribute || !t.hasAttribute('data-mol-text')) return;
    if (e.key === 'Enter') {
      e.preventDefault();
      if (e.isComposing || e.keyCode === 229) return;
      send(root);
    } else if (e.key === 'Escape' && !isSheet(root) && S.open) {
      /* 펼친 미리 보기만 층이다 — 닫혀 있으면 Esc 는 셸의 기본(칸 떠나기)으로 간다(#20292 겹친 층 규칙) */
      if (window._kb0 && _kb0.takeEsc(e)) { S.open = false; paint(root); _kb0.giveBack(root, t, t); }
    }
  }, true);
  document.addEventListener('submit', function(e){
    var f = e.target;
    if (!f || !f.matches || !f.matches('form[data-mol]')) return;
    e.preventDefault();
    send(f);
  });
  document.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target.closest('button') : null;
    if (!t) return;
    if (t.hasAttribute('data-mol-open')) { e.preventDefault(); window._mineLineOpen(); return; }
    var root = rootOf(t);
    if (!root) return;
    var r, b;
    if (t.hasAttribute('data-mol-send')) { send(root); return; }
    if (t.hasAttribute('data-mol-gal-b')) { S.gal = t.getAttribute('data-mol-gal-b'); both(sync); stash(); return; }
    if (t.hasAttribute('data-mol-lit')) {
      r = read();
      var raw = r.raw[t.getAttribute('data-mol-lit')];
      if (raw) S.lit.push(raw.split(' ')[0]);
      setText(root, S.text);
      return;
    }
    if (t.hasAttribute('data-mol-all')) { S.all = true; paint(root); var x = field(root); if (x) x.focus(); return; }
    if (t.hasAttribute('data-mol-other')) {
      var d = root.querySelector('[data-mol-date]');
      if (!d) return;
      try { if (typeof d.showPicker === 'function') { d.showPicker(); return; } } catch (er) {}
      d.focus();
      return;
    }
    if (t.hasAttribute('data-mol-i') && (b = (root._molBtn || [])[+t.getAttribute('data-mol-i')])) setText(root, L.put(S.text, sameDay(b), read()));
  });
})();
