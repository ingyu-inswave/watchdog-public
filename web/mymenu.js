/* 내 메뉴 고치기(`/settings/menu`, 이슈 #1647 설계 6.6) — 이 화면에만 인라인으로 싣는다(셸 묶음 밖). `ROWMENU_JS` 뒤에 선다.
   서버(`mymenu_page.py`)가 두 목록을 다 그렸고, 이 스크립트는 행 요소를 두 목록 사이로 옮기며 초안을 든다. 초안은 「내 메뉴」
   목록 안 행의 차례 그 자체다 — 따로 든 배열이 없어 화면과 초안이 갈릴 자리가 없다. 저장값은 뿌리 `data-saved`.

   맡는 동작(decisions.md 판단 번호):
   - 초안과 저장값을 견줘 「바꾼 것 버리기」·저장 단추·저장 줄 글을 맞춘다, 떠날 때 `beforeunload` 경고(54).
   - 넣기는 내 메뉴 끝, 넣은 행 `.mm-just`(다음 동작 때 걷힘), 초점은 「도구 모두 안」의 같은 차례 「넣기」(59).
     빼기는 행을 `data-i` 차례로 제 묶음에 돌려놓고(꺼진 행은 떼어 메모리에 둔다 — 「바꾼 것 버리기」가 되살린다),
     초점은 내 메뉴의 같은 차례 「빼기」, 목록이 비면 빈 상태 첫 단추(59).
   - 매 변경 뒤 미리보기 줄·다섯째 서는 행 앞 점선·배지 둘·빈 상태와 제안을 다시 그린다(47·52·57·61). 점선 자리는 서버와 같은
     규칙이다 — 다섯째 서는 행 바로 앞, 꺼진 행은 세지 않는다(시안 render.js).
   - 「모두 빼기」는 초안만 비운다(34·56), 제안 단추는 30일 연 날로 초안을 채운다(16·17).
   - 행 메뉴(12): `ui.MOVE_ITEMS` 누름을 받아 옮기고 메뉴를 닫은 뒤 그 행의 ⋯ 로 초점. 끝 칸 `disabled` 는 `rowmenu.js` 가 열릴
     때 부르는 `window._reorder.sync` 고리로 잰다 — 이 화면엔 reorder.js 의 끌기 목록 표식이 없어 그쪽이 고리를 안 심으니 여기서
     심되, 이미 있으면 덮지 않는다.
   - 끌기(46): 손잡이를 누르는 즉시. 자리 옮김(옮기기·넣기·빼기)은 300ms FLIP, 줄인 움직임이면 끔.
   - 저장(33·49·63·64): 화면 안 요청. 성공하면 같은 주소를 `?saved=1` 로 다시 열고(설계 6.6 — 판단 63 좁힘), 실패면 초안을 둔 채
     연결 실패와 거절을 가른 실패 칸을 편다. 토스트(33·65·74)는 서버가 그리고, 한 번 쓰는 쿼리는 여기서 지운다(toast_url.js 는
     고치지 않는다).
   - 세는 중(50·60): 셈 JSON 을 다시 불러 숫자 칸만 제자리에 채운다(초안 보존 — 카드를 갈아 끼우지 않는다).

   `web/reorder.js`·ui.py 끌기 주석에서 옮긴 함정 다섯:
   1. 포인터 capture 는 손잡이가 아니라 목록(안정 노드)에 건다 — 행은 끄는 동안 DOM 에서 옮겨 다닌다.
   2. pointerId 를 대조한다 — 두 번째 손가락이 끌기를 가로채지 않게.
   3. move·up·cancel 은 window 에서 받는다 — capture 를 못 잡은 엔진에서도 window 는 받는다.
   4. `pointercancel` 은 되돌림이지 저장이 아니다(이슈 #149) — 브라우저·OS 가 손짓을 가져간 것이지 손을 뗀 게 아니다.
   5. 목록의 `lostpointercapture` 도 되돌림으로 받는다 — up 뒤에 오는 것은 끌기가 이미 끝나 아무 일도 안 한다.
   그 밖: 우클릭·보조 포인터는 무시, `touch-action:none` 은 손잡이에만(mymenu.css), 가장자리 자동 스크롤은 창 기준.

   주소 글자를 쓰지 않는다 — 저장은 서버가 그린 `form.action`, 셈은 뿌리 `data-days-url` 에서 읽는다(경로 접두 그물). */
(function(){
  'use strict';
  // 손맛 값 — decisions.md 8절(끌기 자동 스크롤은 web/reorder.js edge() 와 같은 값)
  var EDGE = 90, EDGE_MAX = 26, TICK = 16, HAP = 10;
  var GRACE = 10000;                 // 저장 되돌리기 유예 10초(판단 33)
  var POLL_MS = 600, POLL_N = 15;    // 세는 중 다시 부르기 — 약 9초 안에 안 끝나면 못 셈으로 본다
  var TAB = 4, LOW = 8;              // 폰 하단 탭 넷, 다섯째~여덟째는 메뉴 시트 바닥(판단 26·51)
  var NARROW = 600;                  // 뿌리 폭이 이보다 좁으면 짧은 글(판단 45·67)
  var Y_KEY = 'wd.mymenu.y';
  // 서버(mymenu_page.CUT·NOTE·DAYS_SR)와 같은 글 — 서버가 안 그린 상태로 바뀔 때 여기서 세운다(시험이 짝을 잰다)
  var CUT = '폰 하단 탭은 여기까지 · 아래는 폰 메뉴 시트 바닥';
  // 첫 화면(이슈 #20010) — mymenu_page.HOME_* 와 같은 글
  var HOME_ON = '첫 화면으로', HOME_OFF = '첫 화면 풀기';
  var HOME_TAIL_ON = '관제소 주소와 홈 화면 앱을 열면 이 화면이 뜬다', HOME_TAIL_OFF = '행 ⋯ 메뉴의 「첫 화면으로」로 고른다';
  var DAYS_FAIL = '30일 연 날을 세지 못했다 — 숫자 없이도 고르기와 저장은 된다', DAYS_SR_FAIL = '못 셌다';

  /* ── 순수 함수(DOM 없음 — tests/test_mymenu_js.py 가 node 로 잰다) ── */
  // 받침 판정은 마지막 글자가 한글이면 받침 유무, 아니면 「을(를)」
  function jo(label){
    var s = String(label), c = s.charCodeAt(s.length - 1);
    if (!(c >= 0xAC00 && c <= 0xD7A3)) return '을(를)';
    return (c - 0xAC00) % 28 ? '을' : '를';
  }
  // 시작 제안(판단 16·17) — 문턱 이상만, 연 날 많은 순, 같으면 지금 메뉴 차례(`i`)
  function suggest(rows, min){
    return rows.filter(function(r){ return typeof r.days === 'number' && r.days >= min; })
      .sort(function(a, b){ return (b.days - a.days) || (a.i - b.i); })
      .map(function(r){ return r.p; });
  }
  // 빈 상태 제안 칸(판단 61) — `min` 은 뿌리 `data-sug-min`(서버 SUGGEST_MIN)
  function sugCopy(state, picked, min){
    if (state === 'counting') return { btn: null, meta: '30일 연 날을 세는 중이라 제안은 아직 없다 — 아래 목록에서 넣을 수 있다' };
    if (state !== 'ok') return { btn: null, meta: '30일 연 날을 세지 못해 제안이 없다 — 아래 목록에서 넣는다' };
    if (!picked.length) return { btn: null, meta: '30일 중 ' + min + '일 이상 연 화면이 없다 — 아래 목록에서 넣는다' };
    return { btn: '30일 중 ' + min + '일 이상 연 ' + picked.length + '화면으로 채우기',
      meta: picked.map(function(x){ return x.label + ' ' + x.days + '일'; }).join(' · ') + ' — 채운 뒤 저장해야 메뉴가 바뀐다' };
  }
  function where(n){ return n <= TAB ? '폰 하단 탭 안' : n <= LOW ? '폰 하단 탭 밖, 메뉴 시트 바닥' : '폰 하단 탭 밖, 메뉴 시트 맨 위'; }
  // 넣은 뒤 저장 줄 글 — `nth` 는 서는 칸 차례(꺼진 행은 세지 않는다)
  function msgIn(label, nth){
    return { short: label + jo(label) + ' ' + nth + '째에 넣었다',
      long: '「' + label + '」' + jo(label) + ' 내 메뉴 ' + nth + '째에 넣었다 — ' + where(nth) + '. 저장 전' };
  }
  // 뺀 뒤 저장 줄 글 — 묶음 이름이 없으면 꺼진 행 꼴
  function msgOut(label, groupLabel){
    return { short: label + jo(label) + ' 뺐다',
      long: '「' + label + '」' + jo(label) + ' 뺐다' + (groupLabel ? ' — 「도구 모두」 ' + groupLabel + ' 묶음으로 돌아간다' : '') + '. 저장 전' };
  }
  function badge(standing, off){ return standing + '칸' + (off ? ' · 꺼짐 ' + off : ''); }
  function failConn(){ return '저장하지 못했다 — 콘솔에 닿지 않는다. 고친 것은 이 화면에 남아 있다.'; }
  function failReject(reason){ return '저장하지 못했다 — 콘솔이 받지 않았다(' + reason + '). 고친 것은 이 화면에 남아 있다.'; }
  // 첫 화면을 고른/푼 뒤 저장 줄 글(이슈 #20010)
  function msgHome(label, on){
    return on ? { short: label + jo(label) + ' 첫 화면으로', long: '「' + label + '」' + jo(label) + ' 첫 화면으로 골랐다 — ' + HOME_TAIL_ON + '. 저장 전' }
      : { short: '첫 화면을 풀었다', long: '첫 화면을 풀었다 — 관제소 주소를 열면 지금 화면이 뜬다. 저장 전' };
  }
  // 저장 몸 — `p` 는 차례 있는 반복 칸, `n` 은 그 수(서버가 목록 꼴을 잰다, 설계 6.8), `home` 은 첫 화면(빈 값은 고르지 않음)
  function body(token, paths, home){
    var q = new URLSearchParams();
    q.append('token', token);
    q.append('n', String(paths.length));
    paths.forEach(function(p){ q.append('p', p); });
    if (typeof home === 'string') q.append('home', home);
    return q.toString();
  }
  // 저장 응답 → 성공이면 null, 거절이면 이유 한 줄. 이유는 평문 거절만 — 프록시·서버의 text/html(413 등) 첫 줄은
  // `<!doctype` 이라 'HTTP 상태'로 쓴다
  function reason(status, ctype, t){
    t = t || '';
    if (status === 200 && t.trim() === 'ok') return null;
    var plain = /^text\/plain\b/i.test(ctype || '');
    return (plain && t.split('\n')[0].trim().slice(0, 120)) || 'HTTP ' + status;
  }
  window._mymenu = { jo: jo, suggest: suggest, sugCopy: sugCopy, msgIn: msgIn, msgOut: msgOut, msgHome: msgHome, badge: badge,
    failConn: failConn, failReject: failReject, body: body, reason: reason };

  if (typeof document === 'undefined') return;
  var root = document.querySelector('section.mm');
  if (!root) return;

  /* ── 자리 ── */
  function one(sel, el){ return (el || root).querySelector(sel); }
  function all(sel, el){ return Array.prototype.slice.call((el || root).querySelectorAll(sel)); }
  var mine = one('ol.mm-list[data-list="mine"]');
  var mineCard = one('[data-card="mine"]'), restCard = one('[data-card="rest"]');
  var head = one('.mm-head > b[tabindex="-1"]', mineCard);
  var mBadge = one('.mm-badge', mineCard), mColh = one('.mm-colh', mineCard), rBadge = one('.mm-badge', restCard);
  var offTitle = mBadge.getAttribute('title') || '';
  var pv = one('.mm-tabpv'), pvList = one('.mm-tabpv ol'), pvMenu = one('.mm-tabpv li.mm-mn');
  var empty = one('.mm-empty'), sug = one('.mm-sug'), foot = one('.mm-cfoot');
  var stat = one('.mm-stat'), revertB = one('[data-act="revert"]'), err = one('.mm-err'), errt = one('.mm-errt');
  var form = one('form.mm-save'), saveB = one('[data-act="save"]', form);
  var groups = all('ul.mm-list[data-group]');
  var cut = one('li.mm-cut', mine);
  var saved = [];
  try { saved = JSON.parse(root.getAttribute('data-saved') || '[]'); } catch (_) { saved = []; }
  var savedHome = root.getAttribute('data-home') || '', homeP = savedHome;   // 첫 화면 — 저장값과 초안
  var homeLine = one('.mm-home', mineCard);
  var min = parseInt(root.getAttribute('data-sug-min'), 10);
  var gone = {};                     // 뺀 꺼진 행(경로 → 요소) — 돌아갈 묶음이 없다
  var busy = false, leaving = false, failed = false, msg = null;
  var reduce = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;

  function rowsIn(list){ return Array.prototype.filter.call(list.children, function(n){ return n.classList.contains('mm-row'); }); }
  function standing(){ return rowsIn(mine).filter(function(r){ return !r.classList.contains('off'); }); }
  function draft(){ return rowsIn(mine).map(function(r){ return r.getAttribute('data-p'); }); }
  function changed(){ return draft().join('\n') !== saved.join('\n') || homeP !== savedHome; }
  function narrow(){ return root.getBoundingClientRect().width < NARROW; }
  function usable(el){ return !!el && !el.disabled && !el.closest('[hidden]'); }
  function focusFirst(cands){
    for (var k = 0; k < cands.length; k++) if (usable(cands[k])) { cands[k].focus({ preventScroll: true }); return; }
    if (head) head.focus({ preventScroll: true });
  }
  function hap(){ try { if (navigator.vibrate) navigator.vibrate(HAP); } catch (_) {} }
  function home(r){
    var g = r.getAttribute('data-g');
    for (var k = 0; k < groups.length; k++) if (groups[k].getAttribute('data-group') === g) return groups[k];
    return null;
  }
  // 「도구 모두 안」으로 — 제 묶음 안 `data-i` 차례 자리. 꺼진 행(묶음 없음)은 떼어 둔다
  function putBack(r){
    var ul = r.hasAttribute('data-i') ? home(r) : null;
    if (!ul) { if (r.parentNode) r.parentNode.removeChild(r); gone[r.getAttribute('data-p')] = r; return; }
    var i = +r.getAttribute('data-i'), at = null;
    rowsIn(ul).some(function(x){ if (+x.getAttribute('data-i') > i) { at = x; return true; } return false; });
    ul.insertBefore(r, at);
  }
  // 초안을 `paths` 차례로 다시 세운다(「바꾼 것 버리기」)
  function restore(paths){
    var by = {};
    all('.mm-row').forEach(function(r){ by[r.getAttribute('data-p')] = r; });
    Object.keys(gone).forEach(function(p){ by[p] = gone[p]; });
    rowsIn(mine).forEach(function(r){ if (paths.indexOf(r.getAttribute('data-p')) < 0) putBack(r); });
    paths.forEach(function(p){ var r = by[p]; if (r) { delete gone[p]; mine.appendChild(r); } });
  }
  function pool(){
    return all('.mm-row[data-i]').map(function(r){
      var d = r.getAttribute('data-days');
      return { p: r.getAttribute('data-p'), days: d === '' || d === null ? NaN : +d, i: +r.getAttribute('data-i'),
        label: r.getAttribute('data-label'), r: r };
    });
  }

  /* ── 다시 그리기 ── */
  function drawSug(){
    var st = root.getAttribute('data-state'), rows = pool(), by = {};
    rows.forEach(function(x){ by[x.p] = x; });
    var picked = st === 'ok' ? suggest(rows, min) : [];
    var c = sugCopy(st, picked.map(function(p){ return { label: by[p].label, days: by[p].days }; }), min);
    sug.textContent = '';
    if (c.btn) {
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'btn sm ghost'; b.setAttribute('data-act', 'suggest'); b.textContent = c.btn;
      sug.appendChild(b);
    }
    var m = document.createElement('span');
    m.textContent = c.meta;
    sug.appendChild(m);
  }
  function draw(){
    var rs = rowsIn(mine), on = standing(), none = !rs.length;
    mBadge.textContent = badge(on.length, rs.length - on.length);
    if (rs.length > on.length && offTitle) mBadge.setAttribute('title', offTitle); else mBadge.removeAttribute('title');
    [mBadge, mColh, pv, mine, foot].forEach(function(el){ if (el) el.hidden = none; });
    empty.hidden = !none;
    all('p[data-when]', empty).forEach(function(p){
      p.hidden = p.getAttribute('data-when') === 'fresh' ? saved.length > 0 : saved.length === 0;
    });
    // 미리보기 — 앞 넷(꺼진 칸 건너뜀) + 「메뉴」(판단 52). 아이콘은 그 행의 것을 옮겨 쓴다
    all('li[data-pv]', pvList).forEach(function(li){ pvList.removeChild(li); });
    on.slice(0, TAB).forEach(function(r){
      var li = document.createElement('li'), ic = r.querySelector('.mm-ic .msr'), s = document.createElement('span');
      li.setAttribute('data-pv', r.getAttribute('data-p'));
      if (ic) li.appendChild(ic.cloneNode(true));
      s.textContent = r.getAttribute('data-label');
      li.appendChild(s);
      pvList.insertBefore(li, pvMenu);
    });
    // 점선 — 다섯째 서는 행 바로 앞(서버 _mine_card 와 같은 규칙)
    if (cut && cut.parentNode) cut.parentNode.removeChild(cut);
    if (on.length > TAB) {
      if (!cut) {
        cut = document.createElement('li');
        cut.className = 'mm-cut'; cut.setAttribute('aria-hidden', 'true'); cut.textContent = CUT;
      }
      mine.insertBefore(cut, on[TAB]);
    }
    var total = 0;
    groups.forEach(function(ul){
      var n = rowsIn(ul).length, h = ul.previousElementSibling;
      total += n;
      ul.hidden = !n;
      if (h && h.classList.contains('mm-gsub')) h.hidden = !n;
    });
    rBadge.textContent = badge(total, 0);
    if (none) drawSug();
    drawHome();
  }
  // 첫 화면 — 내 메뉴에서 빠진 화면은 첫 화면도 풀린다(서버 mymenu.save 와 같은 규칙). 표지·행 메뉴 글·첫 화면 줄을 초안대로
  function drawHome(){
    var hr = null;
    rowsIn(mine).forEach(function(r){ if (r.getAttribute('data-p') === homeP && !r.classList.contains('off')) hr = r; });
    if (!hr) homeP = '';
    all('.mm-row').forEach(function(r){
      var on = r === hr, b = r.querySelector('.mm-homeb'), mi = r.querySelector('[data-act="home"]');
      if (b) b.hidden = !on;
      if (mi) mi.textContent = on ? HOME_OFF : HOME_ON;
    });
    if (!homeLine) return;
    var n = one('.mm-homen', homeLine), t = one('.mm-homet', homeLine);
    if (n) n.textContent = hr ? hr.getAttribute('data-label') : '지금';
    if (t) t.textContent = ' — ' + (hr ? HOME_TAIL_ON : HOME_TAIL_OFF);
  }
  function setStat(t){ if (stat.textContent !== t) stat.textContent = t; }
  function bar(){
    var ch = changed();
    revertB.hidden = !ch;
    if (busy) { saveB.disabled = true; setStat('저장하는 중'); return; }
    saveB.disabled = !(ch || failed);
    saveB.textContent = failed ? '다시 저장' : '저장';
    var n = narrow();
    setStat(msg ? (n ? msg.short : msg.long) : !ch ? '저장한 그대로' : n ? '저장 전' : '저장 전 — 저장하면 데스크톱과 폰에 함께 걸린다');
  }
  function quiet(){
    msg = null;
    all('.mm-row.mm-just').forEach(function(r){ r.classList.remove('mm-just'); });
    if (failed) { failed = false; err.hidden = true; }
  }

  /* ── 자리 옮김 전환(FLIP, 300ms — 길이는 CSS `.mm-moving` 의 var(--t-med)) ── */
  function snap(){
    var m = {};
    all('.mm-row').forEach(function(r){ m[r.getAttribute('data-p')] = { t: r.getBoundingClientRect().top, l: r.parentNode }; });
    return m;
  }
  function flip(before){
    if (reduce && reduce.matches) return;
    var moved = [];
    all('.mm-row').forEach(function(r){
      var b = before[r.getAttribute('data-p')];
      if (!b || b.l !== r.parentNode) return;       // 목록을 건너간 행은 `.mm-just`·글이 알린다
      var d = b.t - r.getBoundingClientRect().top;
      if (!d) return;
      r.classList.remove('mm-moving');
      r.style.transform = 'translateY(' + d + 'px)';
      moved.push(r);
    });
    if (!moved.length) return;
    root.getBoundingClientRect();                    // 옛 자리를 먼저 확정한다 — 안 하면 두 값이 합쳐져 전환이 안 선다
    requestAnimationFrame(function(){
      moved.forEach(function(r){ r.classList.add('mm-moving'); r.style.transform = ''; });
      // 전환이 끝나지 않고 끊기는 길(행이 숨은 묶음에 들거나 다음 동작이 덮을 때)에도 표식을 걷는다
      setTimeout(function(){ moved.forEach(function(r){ r.classList.remove('mm-moving'); }); }, 400);
    });
  }
  function settled(e){
    var t = e.target;
    if (e.propertyName === 'transform' && t.classList && t.classList.contains('mm-moving')) t.classList.remove('mm-moving');
  }
  root.addEventListener('transitionend', settled);
  root.addEventListener('transitioncancel', settled);
  // 초안을 바꾸는 동작 하나 — 저장 중·끄는 중에는 받지 않는다
  function act(fn){
    if (busy || drag) return false;
    var before = snap();
    quiet();
    fn();
    draw();
    flip(before);
    bar();
    return true;
  }

  /* ── 행 메뉴 ── */
  function sync(d){
    var r = d.closest && d.closest('li.mm-row');
    if (!r || r.parentNode !== mine) return;
    var rs = rowsIn(mine), i = rs.indexOf(r), last = rs.length - 1;
    all('button[data-mv]', d).forEach(function(b){
      var m = b.getAttribute('data-mv');
      b.disabled = ((m === 'up' || m === 'top') && i <= 0) || ((m === 'down' || m === 'bottom') && i >= last);
    });
  }
  if (!window._reorder) window._reorder = { sync: sync };
  function move(r, how){
    var rs = rowsIn(mine), i = rs.indexOf(r), others = rs.filter(function(x){ return x !== r; });
    var j = how === 'up' ? i - 1 : how === 'down' ? i + 1 : how === 'top' ? 0 : others.length;
    if (j < 0 || j > others.length) return;          // 끝 칸 — sync() 가 단추를 꺼 두지만 키보드 연타도 막는다
    mine.insertBefore(r, others[j] || null);
  }

  /* ── 누르기 ── */
  function restIns(){ return all('ul.mm-list[data-group] [data-act="in"]'); }
  function mineOuts(){ return all('[data-act="out"]', mine); }
  function emptyBtn(){ return one('button', empty); }
  root.addEventListener('click', function(e){
    var b = e.target.closest && e.target.closest('button');
    if (!b || !root.contains(b)) return;
    var r = b.closest('li.mm-row'), a = b.getAttribute('data-act'), idx;
    if (b.hasAttribute('data-mv')) {
      if (b.disabled || !r || r.parentNode !== mine) return;
      e.preventDefault();
      var d = b.closest('details.rowmenu');
      if (!act(function(){ move(r, b.getAttribute('data-mv')); })) return;
      if (d) d.removeAttribute('open');
      var s = r.querySelector('details.rowmenu > summary');
      if (s) s.focus({ preventScroll: true });
    } else if (a === 'home' && r && r.parentNode === mine) {
      e.preventDefault();
      var hd = b.closest('details.rowmenu'), hp = r.getAttribute('data-p'), turnOn = homeP !== hp;
      if (!act(function(){ homeP = turnOn ? hp : ''; msg = msgHome(r.getAttribute('data-label'), turnOn); })) return;
      if (hd) hd.removeAttribute('open');
      var hs = r.querySelector('details.rowmenu > summary');
      if (hs) hs.focus({ preventScroll: true });
    } else if (a === 'in' && r && r.parentNode !== mine) {
      idx = restIns().indexOf(b);
      if (!act(function(){
        mine.appendChild(r);
        r.classList.add('mm-just');
        msg = msgIn(r.getAttribute('data-label'), standing().indexOf(r) + 1);
      })) return;
      var ins = restIns();
      focusFirst([ins[Math.min(idx, ins.length - 1)], emptyBtn(), saveB]);
    } else if (a === 'out' && r && r.parentNode === mine) {
      idx = mineOuts().indexOf(b);
      if (!act(function(){
        putBack(r);
        msg = msgOut(r.getAttribute('data-label'), r.getAttribute('data-gl') || '');
      })) return;
      var outs = mineOuts();
      focusFirst([outs[Math.min(idx, outs.length - 1)], emptyBtn(), saveB]);
    } else if (a === 'clear') {
      if (act(function(){ rowsIn(mine).forEach(putBack); })) focusFirst([emptyBtn(), saveB]);
    } else if (a === 'suggest') {
      var by = {};
      pool().forEach(function(x){ by[x.p] = x.r; });
      if (act(function(){ suggest(pool(), min).forEach(function(p){ if (by[p]) mine.appendChild(by[p]); }); })) focusFirst([]);
    } else if (a === 'revert') {
      if (act(function(){ restore(saved); homeP = savedHome; })) focusFirst([]);   // 「내 메뉴」 머리로
    }
  });

  /* ── 끌기(판단 46) ── */
  var drag = null, pid = null, lastY = 0, sc = null, fromNext = null, order0 = '';
  function stopScroll(){ if (sc) { clearInterval(sc.t); sc = null; } }
  function edge(y){
    var h = window.innerHeight, d = 0;
    if (y < EDGE) d = -Math.min(EDGE_MAX, (EDGE - y) / 2.5);
    else if (y > h - EDGE) d = Math.min(EDGE_MAX, (y - (h - EDGE)) / 2.5);
    if (!d) { stopScroll(); return; }
    if (sc) { sc.d = d; return; }
    sc = { d: d };
    sc.t = setInterval(function(){
      if (!drag) { stopScroll(); return; }          // 끝났는데 틱만 남는 길을 틱 안에서도 닫는다
      window.scrollBy(0, sc.d);
      place(lastY);
    }, TICK);
  }
  // 놓일 자리 — 점선을 건너뛴 행의 중점으로 가른다. 점선은 놓은 뒤 draw() 가 다시 세운다
  function place(y){
    if (!drag) return;
    var kids = rowsIn(mine).filter(function(x){ return x !== drag; });
    for (var k = 0; k < kids.length; k++) {
      var n = kids[k], b = n.getBoundingClientRect();
      if (y > b.bottom) continue;
      if (y < b.top + b.height / 2) { if (n.previousElementSibling !== drag) mine.insertBefore(drag, n); }
      else if (n.nextElementSibling !== drag) mine.insertBefore(drag, n.nextSibling);
      return;
    }
    if (mine.lastElementChild !== drag) mine.appendChild(drag);
  }
  mine.addEventListener('pointerdown', function(e){
    if (drag || busy || e.button || e.isPrimary === false) return;   // 우클릭·보조 포인터로는 안 잡는다
    var h = e.target.closest && e.target.closest('.mm-hdl');
    var r = h && h.closest('li.mm-row');
    if (!r || r.parentNode !== mine) return;
    drag = r; pid = e.pointerId; lastY = e.clientY; fromNext = r.nextSibling; order0 = draft().join('\n');
    r.classList.add('mm-drag');
    try { mine.setPointerCapture(pid); } catch (_) {}
    hap();
    e.preventDefault();
  });
  window.addEventListener('pointermove', function(e){
    if (!drag || e.pointerId !== pid) return;
    lastY = e.clientY;
    edge(lastY);
    place(lastY);
  });
  function finish(){
    var r = drag;
    drag = null; pid = null;
    stopScroll();
    r.classList.remove('mm-drag');
    return r;
  }
  window.addEventListener('pointerup', function(e){
    if (!drag || e.pointerId !== pid) return;
    finish();
    if (draft().join('\n') !== order0) { quiet(); hap(); }
    draw();
    bar();
  });
  // 취소는 저장이 아니다 — 시작 자리로 되돌린다(점선은 끄는 동안 움직이지 않아 `fromNext` 가 그대로 유효하다)
  function cancel(e){
    if (!drag || e.pointerId !== pid) return;
    var r = finish();
    if (r.nextSibling !== fromNext) mine.insertBefore(r, fromNext);
    draw();
    bar();
  }
  window.addEventListener('pointercancel', cancel);
  mine.addEventListener('lostpointercapture', function(e){ if (drag && e.target === mine) cancel(e); });

  /* ── 저장(판단 33·49·63·64) ── */
  // 성공이면 null, 거절이면 이유 한 줄. 콘솔에 닿지 못하면 거부된 약속
  function post(paths, home){
    var tok = form.querySelector('input[name="token"]');
    return fetch(form.action, { method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: body(tok ? tok.value : '', paths, home) })
      .then(function(r){
        return r.text().then(function(t){ return reason(r.status, r.headers.get('Content-Type'), t); });
      });
  }
  // 같은 주소를 한 번 쓰는 쿼리로 다시 연다 — 0칸에서 처음 고르면 `<html>` 표식과 팀 자산이 새로 붙어야 한다(설계 6.6)
  function reopen(q){
    leaving = true;
    try { sessionStorage.setItem(Y_KEY, String(window.scrollY || window.pageYOffset || 0)); } catch (_) {}
    location.replace(location.pathname + '?saved=' + q);
  }
  function fail(text, refocus){
    busy = false; failed = true;
    errt.textContent = text;
    err.hidden = false;
    bar();
    if (refocus || document.activeElement === document.body) saveB.focus({ preventScroll: true });
  }
  // window capture 에서 막는다 — 셸의 스크롤·초점 보존(document capture)과 연타 가드가 `defaultPrevented` 를 보고 비켜 간다
  window.addEventListener('submit', function(e){
    if (e.target !== form) return;
    e.preventDefault();
    if (busy || drag) return;
    var refocus = document.activeElement === saveB;
    busy = true;
    bar();
    post(draft(), homeP).then(function(why){
      if (why === null) reopen('1'); else fail(failReject(why), refocus);
    }, function(){ fail(failConn(), refocus); });
  }, true);
  window.addEventListener('beforeunload', function(e){
    if (leaving || !changed()) return;
    e.preventDefault();
    e.returnValue = '';
  });
  window.addEventListener('resize', bar);

  /* ── 다시 연 화면 — 한 번 쓰는 쿼리를 지우고 적어 둔 스크롤로 ── */
  try {
    var u = new URL(location.href);
    if (u.searchParams.has('saved') && history.replaceState) {
      u.searchParams.delete('saved');
      history.replaceState(history.state, '', u.pathname + u.search + u.hash);
    }
  } catch (_) {}
  var y0 = null;
  try { y0 = sessionStorage.getItem(Y_KEY); sessionStorage.removeItem(Y_KEY); } catch (_) {}
  if (y0 !== null && +y0 > 0) {
    var y = +y0;
    window.scrollTo(0, y);
    window.addEventListener('load', function(){ window.scrollTo(0, y); });
  }

  /* ── 토스트(판단 33·65·74) ── */
  var toast = document.querySelector('.toast.mm-toast');
  if (toast) {
    var undo = toast.querySelector('[data-act="undo"]'), tt = null;
    var drop = function(){
      if (!toast.parentNode) return;
      var had = toast.contains(document.activeElement);
      toast.parentNode.removeChild(toast);
      if (had) focusFirst([]);
    };
    var ms = parseInt(toast.getAttribute('data-ms'), 10);
    tt = setTimeout(drop, undo || !(ms > 0) ? GRACE : ms);
    if (undo) {
      // 키보드로 저장한 사람이 바로 되돌리기에 닿는다(계획의 판단)
      undo.focus({ preventScroll: true });
      var undoFail = function(why){
        busy = false;
        bar();
        var had = toast.contains(document.activeElement);
        toast.querySelector('span').textContent = '되돌리지 못했다 — ' + why;
        if (undo.parentNode) undo.parentNode.removeChild(undo);
        if (had) focusFirst([]);
        clearTimeout(tt);
        tt = setTimeout(drop, GRACE);
      };
      undo.addEventListener('click', function(){
        if (busy || drag) return;
        var prev = null;
        try { prev = JSON.parse(toast.getAttribute('data-prev') || 'null'); } catch (_) { prev = null; }
        if (!Array.isArray(prev)) { undoFail('직전 값을 읽지 못했다'); return; }
        // 요청 중에 유예 타이머가 토스트를 걷으면 되돌리기 실패가 안 보인다 — 결과가 올 때까지 멈춘다
        clearTimeout(tt);
        busy = true;
        undo.disabled = true;
        bar();
        var prevHome = toast.getAttribute('data-prev-home') || '';
        post(prev, prev.indexOf(prevHome) >= 0 ? prevHome : '').then(function(why){
          if (why === null) reopen('undo'); else undoFail(why);
        }, function(){ undoFail('콘솔에 닿지 않는다'); });
      });
    }
  }

  /* ── 세는 중(판단 50·60) — 숫자 칸만 제자리에 채운다 ── */
  function cells(fn){
    all('.mm-row').concat(Object.keys(gone).map(function(p){ return gone[p]; })).forEach(fn);
  }
  function daysOk(j){
    root.setAttribute('data-state', 'ok');
    cells(function(r){
      var n = +(j.days && j.days[r.getAttribute('data-p')]) || 0, c = r.querySelector('.mm-days');
      r.setAttribute('data-days', String(n));
      if (c) { c.className = 'mm-days' + (n ? '' : ' lo'); c.textContent = n + '일'; }
    });
    var at = one('.mm-at');
    if (at) at.textContent = j.at ? ' · ' + j.at + ' 셈' : '';
    var note = one('.mm-note', mineCard);
    if (note) note.parentNode.removeChild(note);
    if (!rowsIn(mine).length) drawSug();
  }
  function daysFailed(){
    root.setAttribute('data-state', 'failed');
    cells(function(r){
      var c = r.querySelector('.mm-days'), s = document.createElement('span');
      r.setAttribute('data-days', '');
      if (!c) return;
      c.className = 'mm-days lo';
      c.textContent = '—';
      s.className = 'srlive'; s.textContent = DAYS_SR_FAIL;
      c.appendChild(s);
    });
    var note = one('.mm-note', mineCard), ic = one('.msr', err);
    if (!note) { note = document.createElement('div'); mineCard.insertBefore(note, mineCard.firstChild); }
    note.className = 'mm-note mm-fail';
    note.textContent = '';
    if (ic) note.appendChild(ic.cloneNode(true));       // 저장 실패와 같은 아이콘(report_problem, 판단 60)
    note.appendChild(document.createTextNode(DAYS_FAIL));
    if (!rowsIn(mine).length) drawSug();
  }
  function poll(k){
    if (k >= POLL_N) { daysFailed(); return; }
    setTimeout(function(){
      fetch(daysUrl, { credentials: 'same-origin', cache: 'no-store' })
        .then(function(r){ if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
        .then(function(j){
          if (j && j.state === 'ok') daysOk(j);
          else if (j && j.state === 'failed') daysFailed();
          else poll(k + 1);
        }, function(){ poll(k + 1); });
    }, POLL_MS);
  }
  var daysUrl = root.getAttribute('data-days-url');
  if (root.getAttribute('data-state') === 'counting' && daysUrl && window.fetch) poll(0);

  draw();
  bar();
})();
