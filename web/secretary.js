/* 조수(이슈 #20111 판 3) — `/secretary` 로 가는 누름 하나의 규칙, 상태 받기와 칠하기, 대화 고르기. 정본은
   specs/2026-12-09-secretary-20111-mockups/decisions.md 결정 7·8·10·13·19~23·29·59 와 10절 「화면 글(확정)」이다. 셸 번들에 실려 어느
   화면에나 있다. 칸 모드 문서의 누름은 셸(`parent.wdDesk.sec`)로 넘긴다.
     1. 누름(`press`) — 조수 창(web/secwin.js, 이슈 #20243 판단 20)이 있는 문서면 창을 여닫는다(볼 것이 있으면 그 조수로, 판단 45).
        조수 화면(주소가 `/secretary` 로 시작)이 앞이면 돌아간다: 폰은 들어오기 전 화면(`wd.sec.from`), 그 밖은 같은
        관제소에서 왔으면 뒤로, 아니면 이슈 목록. 아니면 연다: 안 끝난 임시 조수가 있으면 고르기, 열린 조수가 있으면 그 대화, 없으면
        시작 화면(이 둘은 창이 없는 문서 — 창 모드 문서 — 에서만). 상태를 아직 못 받았으면 `/secretary` 로 간다(서버가 같은 답을 낸다). `/secretary` 를 가리키는 링크, 값 없는 `data-sec`,
        `g 9`(keys.js `chord`), 검색 창(searchwin.js `go`)이 모두 여기로 온다.
     2. 상태 — `GET /secretary/state` 를 실릴 때와 메뉴 숫자가 물을 때(`wd:ask`, web/menucnt.js) 묻는다. 묻기가 60초 이어 실패하면 표시를
        걷고 `state()` 는 null 이다(단추는 그대로 연다). 값 없는 `data-sec` 가운데 칠할 자리(`.dot`·`.cnt`·`.sx`)를 든 것만 칠한다 — 표시줄
        칸은 서버가 그린다. 볼 것이 작업 중을 이기고, 안 끝난 임시 조수가 있으면 펼침 표시가 붙는다. 움직이지 않는다.
     3. 고르기 — 폰은 아래 시트(`esqSheet.open`), 그 밖은 400px 판(칸 줄 쪽에서 열면 그 아래, 표시줄에서 열면 그 위). 조수가 첫 줄이고
        임시 조수는 맡긴 차례다. 키로 열면 첫 줄에 초점, 위 화살표 한 번이 맡기는 칸, Esc 로 닫는다. 지금 보는 대화는 바탕색과 「보는 중」.
        조수가 작업 중이면 맨 아래 「임시 조수에게 바로 맡기기」 칸이 선다(셋이 찼으면 까닭 한 줄). 보내면 목록에 「띄우는 중」 줄이 서고
        보던 화면은 그대로다. 맡기기 열쇠(`once`)는 그 글이 받아질 때까지 그대로라(칸을 닫거나 화면을 떠나도, `slipMem`) 다시 보내도 서버가 하나만 띄운다. 연 동안 바뀐
        상태는 줄만 고치고 칸은 연 때 그대로 둔다(결정 29 — 고른 때 서버가 다시 잰다).
     4. 뒤로 한 번은 한 겹이다 — 폰 시트는 sheet.js 의 기록 칸 하나를 쓰고, 줄을 누르면 그 칸을 먼저 걷고(시트 닫기) 떠난다. 남의 기록
        칸(검색 창 `{sw:1}`)이 걷히는 중이면 그 뒤에 연다.
   이름은 서버 답의 `name`(정본 `secretary_ledger.NAME`)에서 읽는다 — 답 전에는 단추의 이름이다. DOM 없는 판정은 `pure` 에 모았다
   (tests/test_secretary_js.py 가 node 로 잰다). */
(function(){
  if (typeof window === 'undefined' || window.wdSec) return;
  var W = window, D = document;
  var WDB = W.WD_BASE || '';
  var HOME = /*app*/'/secretary', START = /*app*/'/secretary/start', STATE = /*app*/'/secretary/state', ISSUES = /*app*/'/issues';
  var STALE_MS = 60000, LIMIT_MS = 10000, PEND_MS = 30000, FROM = 'wd.sec.from', GIST_MAX = 40, CAP = 3;
  var PICK = '대화 고르기', BACK = '돌아가기 · ', HBACK = '뒤로 — ', ISSUE_WORD = '이슈', PREV = '이전 화면', NOW_SEEN = '보는 중';
  var BUSY = '작업 중', WAIT = '답 기다림', IDLE = '쉬는 중', LAUNCHING = '띄우는 중';
  var EMPTY = '맡길 일을 쓴다.';
  /* 낱말 → 상태 점(web/shell.css `.mk`) — secretary_board.DOT 와 같은 표다. 초록 찬 점은 일하는 중뿐이다 */
  var DOT = {}; DOT[BUSY] = 'mk ok'; DOT[WAIT] = 'mk warn'; DOT[IDLE] = 'mk'; DOT[LAUNCHING] = 'mk ok open';
  var TONE = {}; TONE[BUSY] = 'ok'; TONE[WAIT] = 'warn';
  var MQ = W.matchMedia ? W.matchMedia('(max-width:1179px) and (pointer:coarse)') : null;
  /* 조수 자리 표지 — 값 없는 `data-sec` 하나다. 머지 큐·대시보드의 구획이 `data-sec="<열쇠>"` 를 쓰므로 값 있는 것은 남의 것이다 */
  var SEC = '[data-sec=""]';

  /* ── 순수 판정 ── */
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function ic(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function isSec(path){ return path === HOME || String(path || '').indexOf(HOME + '/') === 0; }
  /* 주소 → 앱 경로(접두 뗀 것), 다른 출처·다른 접두면 '' */
  function appPath(href, base, here){
    var u, p;
    try { u = new URL(String(href), here); } catch (e) { return ''; }
    if (u.origin !== new URL(here).origin) return '';
    p = u.pathname;
    if (base) { if (p !== base && p.indexOf(base + '/') !== 0) return ''; p = p.slice(base.length) || '/'; }
    return p;
  }
  /* 서버 답 → 판, 꼴이 아니면 null(로그인 화면 같은 HTML 도) */
  function parse(text){
    var j;
    try { j = JSON.parse(text); } catch (e) { return null; }
    if (!j || typeof j.at !== 'number' || !Array.isArray(j.temps) || typeof j.see !== 'number') return null;
    return j;
  }
  /* 단추가 말하는 것(결정 7) — 둘뿐이고 앞의 것이 이긴다 */
  function say(b){
    if (!b) return {k: '', n: 0, t: ''};
    if (b.see > 0) return {k: 'see', n: b.see, t: '볼 것 ' + b.see};
    return b.busy ? {k: 'busy', n: 0, t: BUSY} : {k: '', n: 0, t: ''};
  }
  /* 접근 이름(결정 8) — 표시줄 칸(statusbar._c_sec)과 같은 꼴. 조수 화면이 앞이면 「돌아가기 · <갈 곳>」 */
  function label(b, name, back){
    if (back) return BACK + back;
    var v = say(b);
    return name + (v.t ? ' — ' + v.t : '') + (b && b.temps && b.temps.length ? ' · ' + PICK : '');
  }
  /* 누름 하나의 갈래(결정 10, 이슈 #20243 판단 20) — {back}, {win}(조수 창을 여닫는다), 창이 없는 자리(`nowin` — 창 모드 문서·`wdSecWin` 없음)
     에서만 {pick}, {go: 앱 경로}. 조수 화면은 주소(`/secretary…`)이거나 조수·임시 조수 이슈의 대화(`tagged` — 대화 뿌리의 `data-role`, 결정 12 는
     주소가 아니라 태그로 가른다 — `/issues/<n>/talk` 로 연 조수 대화도 조수 화면이다). 창이 열려 있으면(`open`) 조수 화면이어도 먼저 창을
     닫는다 — 아니면 열린 창을 둔 채 쪽을 떠난다(판 2 전체 리뷰 Important). 창이 닫힌 조수 화면은 여전히 돌아간다(#20111 결정 10) */
  function decide(b, here, tagged, nowin, open){
    if (open && !nowin) return {win: true};
    if (tagged || isSec(here)) return {back: true};
    if (!nowin) return {win: true};
    if (!b) return {go: HOME};
    if (b.temps && b.temps.length) return {pick: true};
    return {go: b.sec ? b.sec.url : START};
  }
  /* 툴팁 둘째 줄(이슈 #20243 판단 54) — 판이 고른 조수의 마지막 답 한 줄, 없으면 볼 것이 가장 늦게 생긴 조수의 것 */
  function tipLast(b){
    var best = null;
    if (!b) return '';
    if (b.sec && b.sec.last) return b.sec.last;
    (b.secs || []).forEach(function(s){ if (s.see > 0 && s.last && (!best || (s.see_at || 0) > (best.see_at || 0))) best = s; });
    return best ? best.last : '';
  }
  /* 돌아갈 곳의 이름 — 이슈 주소면 `#번호`, 아니면 메뉴에서 켜진 칸의 이름, 그 밖은 「이전 화면」 */
  function fromName(path, onLabel){
    var m = /^\/issues\/(\d+)(?:[/?#]|$)/.exec(String(path || ''));
    return m ? '#' + m[1] : (onLabel || PREV);
  }
  function dur(sec){
    var m = Math.max(0, Math.floor((sec || 0) / 60)), h, d;
    if (m < 60) return m + '분째';
    if (m < 1440) { h = Math.floor(m / 60); m %= 60; return h + '시간' + (m ? ' ' + m + '분' : '') + '째'; }
    d = Math.floor(m / 1440); h = Math.floor((m % 1440) / 60);
    return d + '일' + (h ? ' ' + h + '시간' : '') + '째';
  }
  /* 맡긴 말의 요지 — tempsec.gist 와 같은 셈(첫 줄 40자, 글이 없으면 사진 n장·파일 n개) */
  function gist(text, files){
    var line = String(text || '').split('\n').map(function(s){ return s.trim(); }).filter(Boolean)[0] || '';
    files = files || [];
    if (line) return line.length <= GIST_MAX ? line : line.slice(0, GIST_MAX) + '…';
    var pics = files.length && files.every(function(f){ return /^image\//.test(f.type || ''); });
    return pics ? '사진 ' + files.length + '장' : '파일 ' + files.length + '개';
  }
  function hhmm(t){ var d = new Date(t); return ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2); }
  function row(href, word, first, second, cur, main){
    return '<a class="secpk-r' + (cur ? ' cur' : '') + '" href="' + esc(href) + '" data-sec-row' + (cur ? ' aria-current="page"' : '') + '>'
      + '<i class="' + (DOT[word] || 'mk open') + '" aria-hidden="true"></i>'
      + '<span class="secpk-t"><span class="secpk-l1">' + (main ? '<b>' + esc(first) + '</b>' : esc(first)) + '</span>'
      + '<span class="secpk-l2">' + second + '</span></span>'
      + (cur ? '<span class="secpk-end">' + NOW_SEEN + '</span>' : '<span></span>') + '</a>';
  }
  function second(word, since, now, tail){
    var a = ['<b class="' + (TONE[word] || '') + '">' + esc(word) + '</b>'];
    if (since != null && now >= since) a.push(esc(dur(now - since)));
    if (tail) a.push(esc(tail));
    return a.join(' · ');
  }
  /* 줄들(결정 20·21) — `here` 는 지금 앱 경로, `pend` 는 이 창에서 맡겼는데 아직 판에 안 선 것 [{ask, at}] */
  function rowsHtml(b, here, name, base, pend){
    var now = b.at, temp = '임시 ' + name, out = [], s = b.sec;
    if (!s) out.push(row(base + START, '', name + ' · 시작 전', '누르면 시작 화면', false, true));
    else out.push(row(base + s.url, s.word, name, second(s.word, s.since, now, s.tail), here === s.url, true));
    b.temps.forEach(function(t){
      out.push(row(base + t.url, t.word, t.ask, second(t.word, t.since, now, temp + (t.given ? ', ' + t.given + ' 맡김' : '')), here === t.url, false));
    });
    (pend || []).forEach(function(p){
      out.push('<div class="secpk-r pend" role="status"><i class="' + DOT[LAUNCHING] + '" aria-hidden="true"></i><span class="secpk-t">'
        + '<span class="secpk-l1">' + esc(p.ask) + '</span><span class="secpk-l2">' + second(LAUNCHING, null, 0, temp + ', ' + p.given + ' 맡김')
        + '</span></span><span></span></div>');
    });
    return out.join('');
  }
  /* 맡기는 칸(결정 22·23) — 조수가 작업 중일 때만. 셋이 찼으면 칸 대신 까닭 한 줄 */
  function tossHtml(b, name){
    var temp = '임시 ' + name;
    if (!b.sec || !b.busy) return '';
    if (b.full || b.temps.length >= CAP)
      return '<p class="secpk-why">' + esc(temp) + ' 셋이 아직 안 끝났다. 하나가 끝나거나 하나를 접으면 더 맡길 수 있다.</p>';
    /* 폼은 쓰던 글을 남기는 표식 때문이다(web/keep.js, 이슈 #20683) — 내는 길은 `giveNow` 하나다 */
    return '<form class="secpk-toss" data-sec-toss data-draft="sec-temp"><p class="secpk-th">' + esc(temp) + '에게 바로 맡기기</p>'
      + '<p class="secpk-why" role="status" data-sec-why hidden></p><p class="secpk-files" data-sec-files hidden></p>'
      + '<div class="secpk-form"><button type="button" class="secpk-ib" data-sec-att aria-label="파일 붙이기">' + ic('attach_file') + '</button>'
      + '<input type="file" multiple hidden data-sec-file>'
      + '<textarea rows="1" name="text" data-sec-text aria-label="' + esc(temp) + '에게 맡길 일" placeholder="' + esc(temp) + '에게 맡길 일"></textarea>'
      + '<button type="button" class="secpk-ib secpk-go" data-sec-go aria-label="' + esc(temp) + '에게 맡기기">' + ic('send') + '</button></div></form>';
  }
  function pickHtml(b, here, name, base, pend, phone){
    return '<div class="secpk' + (phone ? '' : ' secpop') + '" data-sec-pick role="dialog" aria-label="' + PICK + '" tabindex="-1">'
      + '<div class="secpk-h"><span>' + PICK + '</span><button type="button" class="secpk-x" data-sec-x' + (phone ? ' data-close="1"' : '')
      + ' aria-label="닫기">' + ic('close') + '</button></div>'
      + '<div class="secpk-rows" data-sec-rows>' + rowsHtml(b, here, name, base, pend) + '</div>' + tossHtml(b, name) + '</div>';
  }
  function newOnce(){
    var a = [], i, c = W.crypto;
    if (c && c.getRandomValues) { var u = new Uint8Array(10); c.getRandomValues(u); for (i = 0; i < 10; i++) a.push(('0' + u[i].toString(16)).slice(-2)); }
    else for (i = 0; i < 20; i++) a.push(Math.floor(Math.random() * 16).toString(16));
    return a.join('');
  }
  /* 답을 못 받았나 — 닿지 않았거나, 까닭이 안 적힌 5xx(앞단이 낸 502·504)다. 서버가 받았을 수 있다(대화의 글 칸과 같은 규칙, web/sessionchat.js `landed`) */
  var LOST = '답을 못 받았다. 이미 갔을 수 있다. 그대로 다시 누르면 간 글인지부터 보고, 고치면 새로 간다.';
  function lost(r){ return !r.status || r.status >= 500 && !r.error && !r.unsure; }
  function pics(files){ return files.map(function(f){ return (f.name || '') + ':' + f.size; }).join('\n'); }
  /* 맡기는 칸의 보내기 — 보내는 동안의 둘째 누름은 요청을 안 낸다. 열쇠는 그 부탁의 것이다: 성공할 때까지 그대로라 끊긴 뒤 다시 보내도
     서버가 같은 행으로 답하고(작업 2 의 `once`), 못 간 글이었으면 새로 간다. 글이나 붙인 파일을 고쳤으면 다른 부탁이라 새 열쇠다 — 옛 열쇠로
     보내면 서버가 앞 글의 답을 주어 고친 것이 안 간 채 지워진다(이슈 #20705). `post({once, text, files, to})` 는 {status, ...답} 을 내는 약속이다.
     `to` 는 지금 조수의 이슈 번호다. 서버는 이슈와 열쇠로 찾으니, 답을 잃은 글은 그 글을 받은 조수에게 묻고 답에 `other`(그 번호)를 단다.
     `mem`(없어도 된다, `slipMem`)은 답이 정해지지 않은 글의 열쇠를 글과 함께 남긴다 — 다시 연 칸과 다른 창이 이어 쓴다 */
  function giver(post, mk, mem, to){
    mk = mk || newOnce;
    mem = mem || {key: function(){ return null; }, put: function(){}, end: function(){}, drop: function(){}, live: function(){}};
    var once = mk(), dest = to, busy = false, last = null, over = false;      /* last: 이 열쇠로 보낸 {t: 글, f: 파일}, over: 보내는 사이 글을 지웠다 */
    function renew(){ once = mk(); last = null; dest = to; }
    var api = {
      once: function(){ return once; },
      busy: function(){ return busy; },
      fresh: function(){ if (busy) over = true; else renew(); mem.drop(); },
      send: function(text, files, done){
        if (busy) return false;
        files = files || [];
        if (!String(text || '').trim() && !files.length) { done({empty: true}); return true; }
        busy = true; over = false;
        var said = String(text || ''), f = pics(files), kept;
        if (last && (last.t !== said.trim() || last.f !== f)) renew();
        if (!last && (kept = mem.key(said, f, to))) { once = kept.k; dest = kept.s || to; }
        last = {t: said.trim(), f: f};
        mem.put(once, said, 'lost', f, dest);            /* 답이 오기 전에 화면을 떠날 수 있다 */
        function end(r){
          var w = r.unsure ? 'unsure' : r.status === 409 && r.moved ? 'moved' : lost(r) ? 'lost' : '';
          busy = false;
          if (r.status >= 200 && r.status < 300) { if (dest !== to) r.other = dest; mem.end(once, null); renew(); }
          else {
            mem.end(once, w);
            if (over || !w && dest !== to) renew();      /* 앞 조수가 안 받았다 — 다음 누름은 지금 조수에게 간다 */
          }
          done(r);
        }
        post({once: once, text: said, files: files, to: dest}).then(function(r){ end(r || {status: 0}); }, function(){ end({status: 0}); });
        return true;
      }
    };
    mem.live(api);
    return api;
  }
  /* 맡기는 칸의 글(`data-draft` 의 이름, web/keep.js)에 딸린 열쇠 — `<이름>:once` 에 {k: 열쇠, t: 글, w: 까닭, f: 파일, s: 조수}. 답을 못 받은
     글(`lost`)은 다시 열어도 앞 열쇠로 물어 두 번 가지 않는다. 서버가 모른다고 이미 말한 글(`unsure`·`moved`)은 같은 열쇠로는 늘 같은 답이라
     열쇠를 안 남긴다: 다시 연 칸은 그 까닭을 보이고, 그래도 누르면 새로 간다. 글이 지워지면(받아짐, 「비우기」, 손으로 지움, 다른 창) 함께
     지운다 — 남으면 나중에 똑같이 쓴 새 부탁이 앞 글의 답만 받고 안 간다. 늦은 답(`end`)은 제 열쇠가 든 것만 고친다 */
  var LEFT = {lost: LOST,
              unsure: '앞서 맡긴 글이 들어갔는지 모른다. 다시 누르면 새로 간다 — 먼저 그 대화를 본다.',
              moved: '앞서 다른 대화로 옮긴 글이다. 다시 누르면 여기서 새로 간다.'};
  function slipMem(name){
    var K = W.wdKeep, KEY = name + ':once';
    if (!K || !K.get || !K.set) return undefined;
    function rec(){ var e = K.get(KEY); return e && e.v || null; }
    function left(text){ var v = rec(); return v && String(v.t).trim() === String(text || '').trim() ? v : null; }
    var m = {
      /* 파일은 칸을 다시 열면 못 되살린다 — 빈 채로 누른 것은 앞 글을 묻는 것이고, 앞과 다른 파일을 붙였으면 다른 부탁이다. 못 간 것이 분명한
         글은 조수가 바뀌었으면 지금 조수에게 새로 간다 */
      key: function(text, f, to){ var v = left(text); return v && v.k && (!f || f === v.f) && (v.w === 'lost' || !v.s || v.s === to) ? v : null; },
      why: function(text, to){
        var v = left(text);
        if (v && v.w === 'lost' && v.s && to && v.s !== to)
          return '앞 ' + NAME() + '(#' + v.s + ')에게 맡긴 답을 못 받았다. 이미 갔을 수 있다. 그대로 다시 누르면 #' + v.s + ' 에 묻고, 고치면 지금 ' + NAME() + '에게 새로 간다.';
        return v && LEFT[v.w] || '';
      },
      put: function(k, t, w, f, s){ if (t.trim()) K.set(KEY, {k: k, t: t, w: w, f: f, s: s}); else K.del(KEY); },
      end: function(k, w){
        var v = rec();
        if (!v || v.k !== k) return;
        if (w === null) K.del(KEY); else K.set(KEY, {k: w === 'unsure' || w === 'moved' ? '' : k, t: v.t, w: w, f: v.f, s: v.s});
      },
      drop: function(){ K.del(KEY); },
      live: function(g){ slips[name] = g; }
    };
    if (K.on && !(name in slips)) { slips[name] = null; K.on(name, function(e){ if (!e) { if (slips[name]) slips[name].fresh(); else m.drop(); } }); }
    return m;
  }
  var slips = {};      /* 이름 → 이 문서에서 마지막으로 연 칸의 `giver` */
  /* 이 문서에서 글을 지웠다 — `wdKeep.on` 은 다른 창의 것만 알린다. 「비우기」는 누름을 막으니 잡는 단계에서 듣는다 */
  function slipGone(e){
    var t = e.target, f = t && t.closest ? t.closest('[data-sec-toss],.sec-give') : null, p;
    if (!f || (e.type === 'click' ? !t.closest('.kp-x') : !t.name || t.name !== 'text' || t.value.trim())) return;
    var g = f.hasAttribute('data-sec-toss') ? pk && pk.give : f._give, m = slipMem(f.getAttribute('data-draft') || '');
    if (g) g.fresh(); else if (m) m.drop();
    p = f.querySelector('[data-sec-why]');
    if (p) p.hidden = true;
  }
  D.addEventListener('click', slipGone, true);
  D.addEventListener('input', slipGone, true);
  function slipWhy(p, mem, text, to){
    var t = mem ? mem.why(text, to) : '';
    if (!p || !t) return;
    p.hidden = false; p.textContent = t;
  }
  /* 답을 읽는다. 로그인 화면으로 돌려보낸 답도 200 이라 가려야 한다 — 받아진 것으로 읽으면 맡기던 글이 지워진다(이슈 #20683) */
  function said(r){
    var K = W.wdKeep, off = !!(r.redirected && K && K.pure.away(r.url));
    return r.text().then(function(t){
      var j = {};
      if (off) return {status: 403, error: '보내지 못했다 — 로그인이 풀렸다. 화면을 다시 연다'};
      try { j = JSON.parse(t) || {}; } catch (e) {}
      j.status = r.status;
      return j;
    });
  }
  /* 보낸 답 → 화면에 할 일. ok: 「띄우는 중」 줄, fell: 조수 차례로 갔다, err: 글 */
  function outcome(r){
    if (!r || r.empty) return {err: EMPTY};
    if (r.status >= 200 && r.status < 300) {
      if (r.moved) return {fell: '다른 대화로 옮긴 글이다. 그 대화에서 본다.'};
      if (r.other) return {fell: '앞 ' + NAME() + '(#' + r.other + ')에게 간 글이다. 그 대화에서 본다.'};
      if (r.temp) return {fell: r.temp === 'idle' ? NAME() + '가 쉬고 있어 ' + (r.due_ms ? '곧' : '바로') + ' 읽는다.' : '임시 ' + NAME() + '를 못 띄워 ' + NAME() + ' 차례에 넣었다.'};
      return {ok: true};
    }
    /* 같은 열쇠로는 다시 눌러도 같은 답이다 — 다시 보내는 곳은 그 글이 선 대화다 */
    if (r.unsure) return {err: '들어갔는지 모른다. ' + NAME() + ' 대화를 열어 보고, 안 갔으면 그 글의 「다시 보내기」로 보낸다.'};
    return {err: r.error || (lost(r) ? LOST : '보내지 못했다(' + r.status + ')')};
  }

  /* ── 든 값 ── */
  var held = null, since = null, cur = null, fns = [], name0 = '';
  function NAME(){
    if (held && held.name) return held.name;
    if (!name0) { var bn = D.querySelector && D.querySelector(SEC + ' .bn, ' + SEC + ' .tslbl'); name0 = bn ? String(bn.textContent || '').trim() : ''; }
    return name0;
  }
  function here(){ return appPath(location.href, WDB, location.href); }
  function phone(){ return !!(MQ && MQ.matches); }
  function slotDoc(){ var b = D.body; return !!(b && b.classList && b.classList.contains('slot')); }
  function ss(k, v){
    try { if (v === undefined) return JSON.parse(sessionStorage.getItem(k) || 'null'); sessionStorage.setItem(k, JSON.stringify(v)); } catch (e) { return null; }
  }
  function readFrom(){
    var f = ss(FROM);
    return f && typeof f.url === 'string' && f.url.charAt(0) === '/' && f.url.charAt(1) !== '/' ? f : null;
  }
  /* 지금 화면이 조수 화면인가 — 주소, 또는 조수·임시 조수 이슈 대화의 뿌리 표지(`talkview` 가 태그로 단 `data-role`) */
  function tagged(){ return !!(D.querySelector && D.querySelector('#sessionchat[data-role]')); }
  function onSec(){ return isSec(here()) || tagged(); }
  function backName(){ var f = readFrom(); return f && f.name ? f.name : ISSUE_WORD; }
  function textOf(el){
    var s = '';
    Array.prototype.forEach.call(el.childNodes || [], function(n){ if (n.nodeType === 3) s += n.nodeValue; });
    return s.trim();
  }
  /* 조수 화면으로 들어가기 직전 — 돌아갈 주소와 이름. 조수 화면끼리 옮길 때는 처음 들어온 곳을 둔다 */
  function from(){
    var p = here();
    if (onSec()) return;
    var on = D.querySelector('aside.drawer a.ditem.on'), nm = on && on.querySelector ? on.querySelector('.dlb') : null;   /* 이름은 `span.dlb`(이슈 #20485) */
    ss(FROM, {url: location.pathname + location.search + location.hash, name: fromName(p, nm ? nm.textContent.trim() : on ? textOf(on) : '')});
  }
  /* 조수 창(이슈 #20243, web/secwin.js) — 창을 짓는 문서(셸·보통 쪽·폰)면 그 손, 칸·창 모드 문서면 null */
  function win(){ var w = W.wdSecWin; return w && w.host && w.host() ? w : null; }
  function shellDoc(){ var b = D.body; return !!(b && b.classList && b.classList.contains('desk')); }
  /* 칸 문서의 누름은 셸이 받는다(`parent.wdDesk.sec`, web/desk.js) — 칸 안 `g 9`·조수 단추가 셸의 창을 연다. 셸이 없으면(다른 출처) null */
  function upper(){
    if (!slotDoc()) return null;
    try { var p = W.parent, d = p && p !== W && p.wdDesk; return d && d.sec && d.sec.press ? d.sec : null; } catch (e) { return null; }
  }
  /* 창 속 문서(창 모드 대화 — 뿌리 `data-secwin`)면 부모의 창 손, 아니면 null. 창 속 누름은 돌아가지 않는다 — `history.back()` 은 묶인 탭
     기록을 거슬러 바깥 쪽을 떠나게 한다(판 2 전체 리뷰 Minor 4) */
  function frameWin(){
    if (!(D.querySelector && D.querySelector('#sessionchat[data-secwin]'))) return null;
    try { var p = W.parent, w = p && p !== W && p.wdSecWin; return w && w.close ? w : null; } catch (e) { return null; }
  }
  /* 고른 줄로 가기 — 셸 문서에서 불렸으면 칸으로 연다(셸이 떠나면 칸이 다 사라진다) */
  function nav(url){
    var d = W.wdDesk;
    if (shellDoc() && d && d.open) { d.open(url, 'link'); return; }
    location.href = W.__off ? W.__off(url) : url;
  }

  /* ── 칠하기 ── */
  function paint(){
    var w = W.wdSecWin, open = !!(w && (w.isSecOpen ? w.isSecOpen() : w.isOpen && w.isOpen())), last = tipLast(held);   /* 새 이슈가 앞이면 조수는 안 눌렸다(#20485 판 2) */
    /* 창이 열린 동안의 누름은 창 닫기다(`decide`) — 조수 화면이어도 「돌아가기」로 칠하지 않는다 */
    var b = held, back = onSec() && !open ? backName() : '', v = say(b), many = !!(b && b.temps && b.temps.length), nm = NAME();
    Array.prototype.forEach.call(D.querySelectorAll(SEC), function(el){
      var dot = el.querySelector('.dot'), cnt = el.querySelector('.cnt'), sx = el.querySelector('.sx'), lb;
      if (!dot && !cnt && !sx) return;                         /* 표시줄 칸은 서버가 칠한다 */
      if (dot) dot.hidden = !!back || v.k !== 'busy';
      if (cnt) { cnt.hidden = !!back || v.k !== 'see'; cnt.textContent = v.k === 'see' ? (v.n > 99 ? '99+' : String(v.n)) : ''; }
      if (sx) sx.hidden = !!back || !many;
      /* 조수 대화 머리의 뒤로 단추(`data-sec-tip` 을 든 것, 이슈 #20278) — 돌아가는 동안은 `chevron_left` 에 「뒤로 — <곳>」이고, 창이 열린
         동안의 누름은 창 닫기라 조수 그림과 이름이다. 고른 꼴(`on`)은 칠하지 않는다 */
      var hb = el.hasAttribute('data-sec-tip');
      lb = hb && back ? HBACK + back : label(b, nm, back);
      /* 툴팁(판단 56) — 서버가 그린 「<이름> 창 — 단축키 g 다음 9」가 첫 줄이고 둘째 줄은 마지막 답(판단 54). 돌아가기면 「돌아가기 · <곳> — 단축키 …」 */
      if (el._secTip == null) el._secTip = el.getAttribute('data-sec-tip') || el.getAttribute('title') || el.getAttribute('data-tip') || '';
      var key = el._secTip.indexOf(' — ') >= 0 ? el._secTip.slice(el._secTip.indexOf(' — ')) : '';
      var tp = back ? lb + key : el._secTip + (last ? '\n' + last : '');
      el.setAttribute('aria-label', lb);
      if (el.hasAttribute('data-tip')) el.setAttribute('data-tip', tp);
      if (el.hasAttribute('title')) el.setAttribute('title', tp);
      if (el.classList) { if (back && !hb) el.classList.add('on'); else el.classList.remove('on'); }
      /* 창이 열린 동안 눌린 꼴 — 채운 아이콘(첫 `.msr`, 판단 54) */
      el.setAttribute('aria-pressed', open ? 'true' : 'false');
      var ico = el.querySelector('.msr');
      if (hb && ico) ico.textContent = back ? 'chevron_left' : 'room_service';
      if (ico && ico.classList) { if (open) ico.classList.add('msr--fill'); else ico.classList.remove('msr--fill'); }
    });
  }

  /* ── 묻기 — 한 번에 하나 ── */
  function take(b){
    if (b) { held = b; since = null; }
    else {
      if (since == null) since = Date.now();
      if (Date.now() - since >= STALE_MS) held = null;
    }
    paint();
    if (pk) redraw();
    fns.slice().forEach(function(f){ try { f(held); } catch (e) {} });
  }
  function ask(){
    if (cur || !W.fetch || D.visibilityState === 'hidden') return;
    var me = cur = {ctl: W.AbortController ? new AbortController() : null, to: 0};
    function done(b){ if (cur !== me) return; clearTimeout(me.to); cur = null; take(b); }
    me.to = setTimeout(function(){ var c = me.ctl; done(null); if (c) try { c.abort(); } catch (e) {} }, LIMIT_MS);
    var o = {cache: 'no-store', credentials: 'same-origin'};
    if (me.ctl) o.signal = me.ctl.signal;
    W.fetch(WDB + STATE, o).then(function(r){ return r.ok ? r.text() : ''; }).then(function(t){ done(parse(t)); }, function(){ done(null); });
  }
  /* 가려지거나 떠난다 — 묻던 것은 버리고 실패로 세지 않는다 */
  function stop(){
    var c = cur && cur.ctl;
    if (cur) clearTimeout(cur.to);
    cur = null;
    if (c) try { c.abort(); } catch (e) {}
  }

  /* ── 고르기 ── */
  var pk = null;      /* 열린 고르기 — {root, phone, origin, sec, give, pend} */
  function popOf(){ return pk && pk.root; }
  /* 남의 기록 칸(검색 창 `{sw:1}`)이 걷히는 중이면 그 뒤에 — 안 기다리면 시트의 칸이 그 뒤로 가기에 걷힌다 */
  function settle(fn){
    var s = W.history && history.state;
    if (!(s && s.sw)) { fn(); return; }
    var ran = false, t = 0;
    function go(){ if (ran) return; ran = true; clearTimeout(t); W.removeEventListener('popstate', go); fn(); }
    W.addEventListener('popstate', go); t = setTimeout(go, 400);
  }
  function rows(){ return popOf() ? Array.prototype.slice.call(pk.root.querySelectorAll('a[data-sec-row]')) : []; }
  /* 연 동안 받은 판 — 줄 글이 지난번과 같으면 손대지 않는다. 갈아 끼우면 누르는 사이 손가락 밑 줄이 바뀌어 그 누름이 사라지고
     (click 이 공통 조상에서 난다), 스크린리더가 같은 줄을 다시 읽는다(결정 21·29) */
  function redraw(){
    var box = pk.root && pk.root.querySelector('[data-sec-rows]'), b = held, a = D.activeElement, at = -1, list, html;
    if (!box || !b) return;
    var t = Date.now();
    pk.pend = pk.pend.filter(function(p){ return t - p.t < PEND_MS && !b.temps.some(function(x){ return x.ask === p.ask; }); });
    html = rowsHtml(b, here(), NAME(), WDB, pk.pend);
    if (html === pk.html) return;
    pk.html = html;
    list = rows(); at = list.indexOf(a);
    box.innerHTML = html;
    if (at >= 0) { list = rows(); (list[Math.min(at, list.length - 1)] || pk.root).focus(); }
  }
  function place(box, origin, up){
    var vw = W.innerWidth || 1024, vh = W.innerHeight || 768, w = Math.min(400, vw - 16), r = origin && origin.getBoundingClientRect ? origin.getBoundingClientRect() : null;
    box.style.width = w + 'px';
    if (!r || !r.width) { box.style.top = '56px'; box.style.right = '16px'; box.style.maxHeight = (vh - 64) + 'px'; return; }
    if (up) {
      box.style.left = Math.max(8, Math.min(r.left, vw - w - 8)) + 'px';
      box.style.bottom = Math.round(vh - r.top + 4) + 'px'; box.style.maxHeight = Math.max(160, Math.round(r.top - 12)) + 'px';
    } else {
      box.style.left = Math.max(8, Math.min(r.right - w, vw - w - 8)) + 'px';
      box.style.top = Math.round(r.bottom + 4) + 'px'; box.style.maxHeight = Math.max(160, Math.round(vh - r.bottom - 12)) + 'px';
    }
  }
  /* 자판이 뜨면 시트를 그 위에 세운다(screensend.js `fit` 꼴) */
  function fit(){
    var v = W.visualViewport, sh = pk && pk.phone && pk.root && pk.root.closest ? pk.root.closest('.sheet') : null, kb;
    if (!sh || !v || (v.scale || 1) > 1.01) return;
    kb = Math.max(0, Math.round((W.innerHeight || 0) - v.height - v.offsetTop));
    sh.style.bottom = kb ? kb + 'px' : '';
  }
  function origin0(){
    var els = D.querySelectorAll(SEC), i;
    for (i = 0; i < els.length; i++) if (els[i].getClientRects && els[i].getClientRects().length) return els[i];
    return null;
  }
  function openPick(how, origin){
    var b = held;
    if (!b) { from(); nav(WDB + HOME); return; }
    /* 열린 채 다시 누르면 닫는다 — 데스크톱에서 다른 자리(표시줄·머리)의 누름이면 그 자리에 다시 연다. 폰 시트는 닫기가 뒤로 가기라
       닫기만 한다 */
    if (pk) { var o = pk.origin, ph = pk.phone; closePick(); if (ph || !origin || o === origin) return; }
    var isPhone = phone() && W.esqSheet, html = pickHtml(b, here(), NAME(), WDB, [], isPhone);
    origin = origin || origin0();
    function wire(root){
      pk = {root: root, phone: isPhone, origin: origin, sec: b.sec ? b.sec.id : 0, pend: [], give: null, html: rowsHtml(b, here(), NAME(), WDB, [])};
      if (!root) return;
      var sec = pk.sec;
      var mem = slipMem('sec-temp'), ta = root.querySelector('[data-sec-text]');
      if (sec) pk.give = giver(function(p){ return postGive(p.to, p); }, null, mem, sec);
      if (W.wdKeep) W.wdKeep.restore(root);
      if (ta) slipWhy(root.querySelector('[data-sec-why]'), mem, ta.value, sec);
      var first = rows()[0];
      if (how === 'key' && first) first.focus(); else if (!isPhone && root.focus) root.focus();
      ask();
    }
    if (isPhone) {
      settle(function(){
        W.esqSheet.open(html, {label: PICK, onClose: function(){ shut(); }});
        wire(D.querySelector('.sheet [data-sec-pick]'));
        fit();
      });
      return;
    }
    var mt = D.getElementById('mtog'), ft = D.getElementById('fabtog');
    if (mt) mt.checked = false;
    if (ft) ft.checked = false;
    var wrap = D.createElement('div');
    wrap.innerHTML = html;
    var root = wrap.firstElementChild || wrap.firstChild;
    if (root) {
      D.body.appendChild(root);
      place(root, origin, how === 'bar' || !!(origin && origin.closest && origin.closest('.sb-c')));
    }
    wire(root);
  }
  /* 닫힘 — 시트가 닫히면 sheet.js 가 부른다, 판은 closePick 이 부른다 */
  function shut(){
    var p = pk;
    pk = null;
    if (!p) return;
    var sh = p.phone && p.root && p.root.closest ? p.root.closest('.sheet') : null;
    if (sh) sh.style.bottom = '';
    if (!p.phone && p.root && p.root.parentNode) p.root.parentNode.removeChild(p.root);
    return p;
  }
  function closePick(how){
    if (!pk) return;
    if (pk.phone) { if (W.esqSheet) W.esqSheet.close(how); else shut(); return; }
    var p = shut();
    if (p && p.origin && p.origin.focus && how !== 'leave') p.origin.focus({preventScroll: true});
  }
  /* 줄을 눌러 떠난다 — 폰 시트는 제 기록 칸을 먼저 걷고(닫기가 뒤로 가기다) 그 뒤에 간다. 안 그러면 뒤로 한 번이 빈 칸에 내려앉는다 */
  function leave(url){
    from();
    if (pk && pk.phone && W.history && history.state && history.state.esqSheet) {
      var ran = false, t = 0;
      var go = function(){ if (ran) return; ran = true; clearTimeout(t); W.removeEventListener('popstate', go); nav(url); };
      W.addEventListener('popstate', go); t = setTimeout(go, 400);
      closePick();
      return;
    }
    closePick('leave');
    nav(url);
  }
  function token(){ var e = D.querySelector('[data-token]'); return e ? e.getAttribute('data-token') : ''; }
  function postGive(sec, p){
    var fd = new FormData();
    fd.append('token', token()); fd.append('when', 'temp'); fd.append('once', p.once); fd.append('text', p.text);
    p.files.forEach(function(f){ fd.append('img', f, f.name); });
    return W.fetch(WDB + '/issues/' + sec + '/sessionchat', {method: 'POST', body: fd, credentials: 'same-origin', headers: {Accept: 'application/json'}})
      .then(said);
  }
  function giveNow(){
    var root = popOf(), ta = root && root.querySelector('[data-sec-text]'), inp = root && root.querySelector('[data-sec-file]');
    var why = root && root.querySelector('[data-sec-why]'), files = inp && inp.files ? Array.prototype.slice.call(inp.files) : [];
    if (!ta || !pk.give) return;
    var text = ta.value, me = pk;
    pk.give.send(text, files, function(r){
      var o = outcome(r);
      if (o.ok || o.fell) {
        if (ta.value === text) { ta.value = ''; settled(ta.form, text); }      /* 보내는 사이 고친 글은 새 글이다 */
        if (inp) inp.value = ''; showFiles();
      }
      if (o.ok) { me.pend.push({ask: gist(text, files), given: hhmm(Date.now()), t: Date.now()}); if (pk === me) redraw(); ask(); }
      if (why) { why.hidden = !(o.err || o.fell); why.textContent = o.err || o.fell || ''; why.className = 'secpk-why' + (o.err ? ' err' : ''); }
      if (o.err && ta.focus) ta.focus();
    });
  }
  /* 받아진 글의 초안을 지운다 — 칸을 닫았다 다시 열어 고쳤으면 저장된 것은 새 글이라 둔다. 안 고쳤으면 다시 연 칸도 비고, 그 칸의 까닭도 걷는다 */
  function settled(form, text){
    var K = W.wdKeep, e = K && form && K.get(form.getAttribute('data-draft')), root = popOf(), ta = root && root.querySelector('[data-sec-text]'), w;
    if (!K || !form || e && e.v && e.v.text !== text) return;
    K.done(form);
    w = ta && !ta.value && root.querySelector('[data-sec-why]');
    if (w) w.hidden = true;
  }
  function showFiles(){
    var root = popOf(), inp = root && root.querySelector('[data-sec-file]'), el = root && root.querySelector('[data-sec-files]'), n = inp && inp.files ? inp.files.length : 0;
    if (!el) return;
    el.hidden = !n;
    el.textContent = n ? '붙인 파일 ' + n + '개' : '';
  }

  /* ── 누름 ── */
  /* 창을 여닫는다 — 볼 것이 있으면 판이 고른 조수(`choose` 1줄 — 볼 것이 가장 늦게 생긴 조수)로 연다(판단 45) */
  function winOpts(origin){
    var o = {focus: true, origin: origin || null};
    if (held && held.see > 0 && held.sec && held.sec.repo != null) o.repo = held.sec.repo;
    return o;
  }
  function press(how, origin){
    var up = upper(), w;
    if (up) { up.press(how, null); return; }
    w = frameWin();
    if (w) { w.close(how); return; }                  /* 창 속 누름 — 그 창을 닫는다(셸 칸 안 `g 9` 와 같은 뜻) */
    w = win();
    /* 셸 문서는 늘 창이다 — 셸의 주소는 앞 칸의 주소라 「조수 화면이 앞」으로 읽지 않는다 */
    var d = shellDoc() && w ? {win: true} : decide(held, here(), tagged(), !w, !!(w && w.isOpen && w.isOpen()));
    if (d.back) { goBack(); return; }
    if (d.win) { w.toggle(how, winOpts(origin)); return; }
    if (d.pick) { openPick(how, origin); return; }
    from();
    nav(WDB + d.go);
  }
  function goBack(){
    if (phone()) { var f = readFrom(); nav(f ? f.url : WDB + ISSUES); return; }
    var ref = '';
    try { ref = D.referrer ? new URL(D.referrer).origin : ''; } catch (e) { ref = ''; }
    if (ref && ref === location.origin && W.history && history.length > 1) { history.back(); return; }
    nav(WDB + ISSUES);
  }
  function claim(href){
    if (appPath(href, WDB, location.href) !== HOME) return false;
    if (slotDoc() && !upper()) return false;          /* 셸 밖 칸 문서 — 칸 이동 그대로 */
    press('key');
    return true;
  }

  W.wdSec = {
    press: press, claim: claim, from: from, ask: ask,
    pick: function(how, origin){ openPick(how, origin); },
    close: function(){ if (pk) closePick('leave'); },      /* 셸의 상태 표시줄 판이 열릴 때 — 둘이 함께 서지 않는다 */
    state: function(){ return held; },
    on: function(f){ if (typeof f === 'function') fns.push(f); },
    pure: {appPath: appPath, isSec: isSec, parse: parse, say: say, label: label, decide: decide, fromName: fromName, dur: dur, gist: gist,
           rowsHtml: rowsHtml, tossHtml: tossHtml, giver: giver, slipMem: slipMem, outcome: outcome, tipLast: tipLast,
           dot: function(word){ return DOT[word] || 'mk open'; }}      /* 조수 창(web/secwin.js, 이슈 #20243)이 같은 표로 칠한다 */
  };

  /* `/secretary` 를 가리키는 누름과 `[data-sec]` — 새 탭(보조 키·가운데 단추·target)은 링크대로 둔다. 남이 이미 받은 누름은 안 본다 */
  D.addEventListener('click', function(e){
    if (e.defaultPrevented || e.button > 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || (slotDoc() && !upper())) return;
    var t = e.target, a, x;
    if (!t || !t.closest) return;
    if (popOf() && pk.root.contains(t)) {
      if (t.closest('[data-sec-x]')) { if (!pk.phone) { e.preventDefault(); closePick(); } return; }
      if (t.closest('[data-sec-att]')) { x = pk.root.querySelector('[data-sec-file]'); if (x) x.click(); return; }
      if (t.closest('[data-sec-go]')) { e.preventDefault(); giveNow(); return; }
      a = t.closest('a[data-sec-row]');
      if (a && a.target !== '_blank') { e.preventDefault(); leave(a.getAttribute('href')); }
      return;
    }
    if (t.closest('[data-stage-back]')) return;      /* 단계 뒤로 단추(`web/stageback.js`, 이슈 #20200) — 조수 화면의 부모가 `/secretary` 여도 그쪽 몫이다 */
    a = t.closest('a[href],' + SEC);
    if (!a || a.target === '_blank') return;
    if (!a.matches(SEC) && appPath(a.getAttribute('href'), WDB, location.href) !== HOME) return;
    if (!a.matches(SEC) && frameWin()) return;       /* 창 속 본문의 `/secretary` 링크 — 창 안 이동(web/sessionchat.js 가 바꿔 끼운다) */
    e.preventDefault();
    press(e.detail === 0 ? 'key' : 'click', a);
  });
  /* 단추 역할(`role="button"`)의 조수 링크 — Space 도 누름이다(링크는 Enter 만 누름을 낸다, 9-10 리뷰 M4) */
  D.addEventListener('keydown', function(e){
    var t = e.target;
    if (e.key !== ' ' || e.defaultPrevented || e.repeat || !t || !t.matches || !t.matches('a[role="button"]' + SEC)) return;
    e.preventDefault(); t.click();
  });
  D.addEventListener('change', function(e){ if (popOf() && e.target && e.target.hasAttribute && e.target.hasAttribute('data-sec-file')) showFiles(); });
  /* 판 밖을 누르면 닫는다(데스크톱 판 — 폰 시트는 sheet.js 의 스크림이 닫는다). 연 단추는 그 누름이 닫는다 */
  D.addEventListener('pointerdown', function(e){
    if (!popOf() || pk.phone || !e.target || pk.root.contains(e.target)) return;
    if (pk.origin && pk.origin.contains && pk.origin.contains(e.target)) return;
    closePick('leave');
  }, true);
  /* 키 — 줄 사이 위·아래, 첫 줄에서 위는 맡기는 칸, 칸의 Enter 는 보내기(Shift+Enter 는 줄바꿈), Esc 닫기 */
  D.addEventListener('keydown', function(e){
    if (!popOf() || e.defaultPrevented) return;
    var t = e.target, list = rows(), i = list.indexOf(t), ta = pk.root.querySelector('[data-sec-text]');
    if (e.key === 'Escape') { if (!pk.phone) { e.preventDefault(); closePick(); } return; }
    if (!pk.root.contains(t)) return;
    if (t === ta) {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !phone()) { e.preventDefault(); giveNow(); }
      else if (e.key === 'ArrowDown' && !ta.value && list[0]) { e.preventDefault(); list[0].focus(); }
      return;
    }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (e.key === 'ArrowUp' && i <= 0 && ta) { ta.focus(); return; }
      var n = i < 0 ? 0 : Math.max(0, Math.min(list.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)));
      if (list[n]) list[n].focus();
    }
  });
  /* 스크립트 없는 고르기 화면의 맡기는 칸도 대화를 열지 않는다(결정 22) — 같은 칸 값을 그대로 내고 화면을 다시 그린다 */
  D.addEventListener('submit', function(e){
    var f = e.target;
    if (!f || !f.classList || !f.classList.contains('sec-give') || !W.fetch || !W.FormData) return;
    e.preventDefault();
    if (f._gone) return;
    var o0 = f.elements.once, inp = f.querySelector('input[type=file]'), ta = f.elements.text;
    var files = inp && inp.files ? Array.prototype.slice.call(inp.files) : [];
    if (!f._give) f._give = giver(function(p){
      if (o0) o0.value = p.once;
      return W.fetch(f.action, {method: 'POST', body: new FormData(f), credentials: 'same-origin', headers: {Accept: 'application/json'}}).then(said);
    }, null, slipMem(f.getAttribute('data-draft') || ''));
    f._give.send(ta ? ta.value : '', files, function(r){
      var o = outcome(r);
      if (o.err) { var w = formWhy(f); w.hidden = false; w.textContent = o.err; return; }
      f._gone = true;                                  /* 다시 그릴 때까지 또 안 낸다 */
      if (W.wdKeep) W.wdKeep.done(f);
      location.reload();
    });
  });
  function formWhy(f){
    var p = f.querySelector('[data-sec-why]');
    if (!p) { p = D.createElement('p'); p.className = 'meta secpk-why err'; p.setAttribute('role', 'status'); p.setAttribute('data-sec-why', ''); f.appendChild(p); }
    return p;
  }
  function formLeft(){
    var f = D.querySelector && D.querySelector('.sec-give[data-draft]'), mem = f && slipMem(f.getAttribute('data-draft'));
    if (!mem) return;
    W.wdKeep.restore(f);
    if (mem.why(f.elements.text.value)) slipWhy(formWhy(f), mem, f.elements.text.value);
  }
  if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', formLeft); else formLeft();
  W.addEventListener('wd:ask', ask);
  W.addEventListener('wd:slot', paint);          /* 폰 하단 끝 단추가 조수로 바뀌었다(web/phoneslot.js) */
  W.addEventListener('wd:secwin', paint);        /* 창을 여닫으면 눌린 꼴을 다시 칠한다(web/secwin.js `tell`) */
  D.addEventListener('visibilitychange', function(){ if (D.visibilityState === 'hidden') stop(); else ask(); });
  W.addEventListener('pagehide', stop);
  W.addEventListener('pageshow', function(e){ if (e && e.persisted) { if (pk && !pk.phone) closePick('leave'); ask(); } });
  if (W.visualViewport) ['resize', 'scroll'].forEach(function(t){ W.visualViewport.addEventListener(t, fit); });

  /* 묶이는 차례가 앞인 스크립트(대화 면 인라인 `web/sessionchat.js` — 셸 번들보다 먼저 돈다)가 기다린다 */
  try { if (typeof W.dispatchEvent === 'function' && typeof Event === 'function') W.dispatchEvent(new Event('wd:sec')); } catch (e) { /* 알릴 곳이 없다 */ }
  paint();
  ask();
})();
