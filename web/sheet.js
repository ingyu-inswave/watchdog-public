
(function(){
  var MQ = window.matchMedia('(max-width:1179px) and (pointer:coarse)');
  var drawer = document.querySelector('aside.drawer');
  /* 하단 탭은 body 바로 아래 `nav` 하나다 — 이슈 두 면의 면 전환(`nav.faces`, 이슈 #2245)도 `nav` 라 직계로 고른다 */
  var navEl  = document.querySelector('body > nav');
  var sheet  = document.querySelector('.sheet');
  var scrim  = document.querySelector('.sheetscrim');
  var band   = document.querySelector('.edgeband');
  var body   = document.body;
  if (!drawer || !navEl || !sheet || !scrim) return;
  /* 팀 모드(이슈 #1346) — 팀 표식 `html.team` 아래 갈래만 다르다(결정 12). 첫 단계 칸은 화면이지 묶음이 아니라
     하단 탭에서 묶음을 못 읽고, 「메뉴」 칸 하나가 메뉴 시트를 연다(결정 5·19·28).
     개인 접힌 메뉴(이슈 #1647 설계 6.4 — 내 메뉴를 고른 화면, `html.mine`)도 팀 갈래를 탄다. 다른 것은 `MINE` 갈래뿐이다:
     다섯째부터의 고른 칸은 시트 바닥 두 묶음에 서고 그 위쪽은 탭 셋이 바꾼다(`mineHtml`, 이슈 #20677). 고른 칸의 차례와 끝 줄 주소는 드로어에서 읽는다 — 목록을 여기 적지 않는다. */
  var MINE = document.documentElement.classList.contains('mine');
  var TEAM = document.documentElement.classList.contains('team') || MINE;
  /* 진짜 팀 모드(`html.team`) — 「이어 가는 대화」 절은 개인 접힌 메뉴(`html.mine`)에만 선다. 팀 메뉴는 이 판에서 바뀌지 않는다. */
  var TEAMMODE = document.documentElement.classList.contains('team');

  function phone(){ return MQ.matches; }
  function esc(s){ return String(s).replace(/[&<>"]/g, function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function ic(n){ return n ? '<span class="msr" aria-hidden="true">' + esc(n) + '</span>' : ''; }
  function haptic(ms){ try { if (navigator.vibrate) navigator.vibrate(ms); } catch (e) {} }
  /* 라벨은 **텍스트 노드만** 모은다 — `textContent` 를 그냥 쓰면 아이콘 span 의
     ligature 이름(`label`·`event` …)이 라벨 앞에 붙어 나온다. 드로어 줄은 이름을 `span.dlb` 가 싼다(이슈 #20485 — 두 줄 접기) —
     있으면 그 글이 이름이다. */
  function labelOf(el){
    var l = el.querySelector && el.querySelector('.dlb');
    if (l) return l.textContent.trim();
    var s = '';
    Array.prototype.forEach.call(el.childNodes, function(n){
      if (n.nodeType === 3) s += n.nodeValue; });
    return s.trim();
  }
  function iconOf(el){
    var i = el.querySelector('.msr');
    return i ? i.textContent.trim() : '';
  }

  /* ── 목록 읽기 ──────────────────────────────────────────────────────── */
  /* 드로어 「바로가기」 절의 바깥 링크(`target=_blank` — 내 링크·사이트 `[[links]]`·플러그인 링크·code-server `/o`)는 화면 목록이
     아니라 시트의 「바로가기」 절에만 선다(이슈 #2308 — 폰은 햄버거를 걷어 드로어로 가는 길이 없다). 여기 담아 두지 않고 시트를 열
     때마다 `extHtml` 이 드로어에서 읽는다 — 설정 화면의 「내 링크」 카드가 화면을 새로 열지 않고 그 절만 갈아 끼운다(이슈 #20434). */
  var GROUPS = [], LOOSE = [], INDEX = {}, FIRST = {};
  function isExt(el){ return el.target === '_blank'; }
  /* 드로어 직계 자식 하나 — 지금 줄은 `div.ritem` 이 줄(`a.ditem`)과 이름 바꾸기 단추(`a.dren`)를 싼다(이슈 #20485 판단 29) — 그 안 줄을 읽는다 */
  function rowOf(el){ return el.classList && el.classList.contains('ritem') ? el.querySelector('a.ditem') || el : el; }
  function readMenu(){
    var byPath = {};
    GROUPS = []; LOOSE = []; INDEX = {};
    if (TEAM) { readTeamMenu(); return; }
    Array.prototype.forEach.call(navEl.querySelectorAll('a[href]'), function(a){
      var href = a.getAttribute('href') || '';
      if (href.charAt(0) !== '/') return;
      var g = { path: href, label: labelOf(a), icon: iconOf(a), items: [] };
      GROUPS.push(g); byPath[href] = g;
    });
    var cur = null;
    Array.prototype.forEach.call(drawer.children, function(el){
      el = rowOf(el);
      if (el.classList && el.classList.contains('dsect')) {
        /* `data-g` 없는 절(바로가기)은 그룹이 아니다 — 그 아래 항목은 콘솔 밖 외부 URL 이라
           그룹 칸으로 실으면 안 된다(시트 「바로가기」 절 `extHtml` 이 새 탭 링크로 따로 싣는다). */
        cur = byPath[el.getAttribute('data-g') || ''] || null;
        return;
      }
      if (el.tagName !== 'A' || !el.classList.contains('ditem')) return;
      if (isExt(el)) return;
      var href = el.getAttribute('href') || '';
      if (href.charAt(0) !== '/') return;
      var rec = { path: href, label: labelOf(el), icon: iconOf(el) };
      INDEX[href] = rec;
      if (el.classList.contains('sub')) { if (cur) cur.items.push(rec); }
      /* 어느 절에도 안 드는 링크(검색 따위)는 빠른 이동 줄의 고정 칸이 된다 */
      else LOOSE.push(rec);
    });
  }

  /* 팀 메뉴 읽기 — 첫 단계는 하단 탭의 링크 넷이고, 묶음은 드로어의 묶음 머리(`.dsect[data-g]`, 글자만)와 그
     아래 줄이다. 빠른 이동의 고정 칸은 `data-quick` 줄(맡길 거리·검색)이고 첫 단계 넷은 거른다(결정 28·47).
     바깥 바로가기(`target=_blank`)는 묶음 칸이 아니라 시트 「바로가기」 절(`extHtml`)에 새 탭 링크로 선다 — 개인 시트와 같다.
     mine: 고른 줄은 드로어 직계 `a.ditem` 가운데 `.sub` 가 아닌 것이고 문서 순서가 고른 순서다(`PICKS`, 하단 탭 앞 넷 포함).
     끝 줄 「내 메뉴 고치기」(`data-edit`)는 바닥 단추 몫이라 `EDIT` 에만 담는다 — 바로가기 절이 없는 설치에서는 끝 줄 앞
     절이 마지막 묶음이라, 거르지 않으면 그 묶음(시스템 묶음) 칸으로 섞인다. */
  var PICKS = [], EDIT = null;
  function readTeamMenu(){
    FIRST = {};
    PICKS = []; EDIT = null;
    Array.prototype.forEach.call(navEl.querySelectorAll('a[href]'), function(a){
      FIRST[a.getAttribute('href') || ''] = 1; });
    var cur = null;
    Array.prototype.forEach.call(drawer.children, function(el){
      el = rowOf(el);
      if (el.classList && el.classList.contains('dsect')) {
        var gp = el.getAttribute('data-g') || '';
        cur = gp ? { path: gp, label: labelOf(el), icon: '', items: [] } : null;
        if (cur) GROUPS.push(cur);
        return;
      }
      if (el.tagName !== 'A' || !el.classList.contains('ditem')) return;
      if (isExt(el)) return;
      var href = el.getAttribute('href') || '';
      if (href.charAt(0) !== '/') return;
      var rec = { path: href, label: labelOf(el), icon: iconOf(el) };
      INDEX[href] = rec;
      if (MINE && el.hasAttribute('data-edit')) { EDIT = rec; return; }
      if (MINE && !el.classList.contains('sub')) { PICKS.push(rec); return; }
      if (FIRST[href]) return;
      if (el.hasAttribute('data-quick')) LOOSE.push(rec);
      else if (cur) cur.items.push(rec);
    });
  }

  /* 저장한 메뉴로 갈기(이슈 #20514) — 폰 단계 셸(web/stage.js `menuSlots`)이 살려 둔 칸 문서에 부른다. `dr`·`nav` 는 서버가 새로 그린 드로어와
     하단 줄이고, 줄을 갈고 켜진 칸을 옮겨 단 뒤 목록을 다시 읽는다 — 문서는 그대로라 쓰던 글이 남는다. 다음에 여는 시트부터 새 메뉴다.
     접힌 꼴이 갈려 못 갈면 false 다(`wdMenuCnt.rows`) */
  function remenu(dr, nav){
    var cnt = window.wdMenuCnt, slot = window.wdSlot, was = drawer.querySelector('a.ditem.on'), tab = navEl.querySelector('.on'), ok = false;
    var here = was && was.getAttribute('href'), at = tab && tab.getAttribute('href');
    if (!cnt || !cnt.rows || !dr || !nav) return false;
    function light(root, sel, href){
      Array.prototype.some.call(root.querySelectorAll(sel), function(a){
        if (a.getAttribute('href') !== href) return false;
        a.classList.add('on'); return true;
      });
    }
    function put(){ ok = cnt.rows(drawer, dr); if (ok && here) light(drawer, 'a.ditem', here); }
    if (slot && slot.around) slot.around(put); else put();
    if (!ok) return false;
    navEl.textContent = '';
    Array.prototype.forEach.call(nav.children, function(n){ navEl.appendChild(document.importNode(n, true)); });
    Array.prototype.forEach.call(navEl.querySelectorAll('.on'), function(n){ n.classList.remove('on'); });
    if (at) light(navEl, 'a[href]', at);
    /* 켜진 하단 칸이 없는 화면(메뉴 안 화면이거나 하단 칸에서 빠졌다)은 「메뉴」 칸이 켜진다(서버 `ui._team_nav`) */
    if (tab && !navEl.querySelector('.on') && navEl.querySelector('.nmenu')) navEl.querySelector('.nmenu').classList.add('on');
    nodrag(navEl);
    readMenu();
    cnt.paint();
    return true;
  }

  /* 지금 화면·지금 그룹은 서버가 이미 표시해 둔 것을 읽는다(`active`).
     **그룹이 없는 경로면 빈 문자열이다** — 그때 다른 그룹을 켜 보이면 하단 탭의
     켜진 표식이 거짓말을 한다(ui.GROUP 주석의 같은 함정). 시트는 그 경우
     「전 화면」으로 연다. */
  function curPath(){
    var on = drawer.querySelector('a.ditem.on');
    return on ? on.getAttribute('href') : location.pathname;
  }
  function curGroup(){
    var on = navEl.querySelector('a.on[href]');
    return on ? on.getAttribute('href') : '';
  }

  /* ── 시트 내용 ──────────────────────────────────────────────────────── */
  function recentCells(){
    var here = location.pathname + location.search, list = [];
    try { list = JSON.parse(localStorage.getItem('wd.recent') || '[]'); }
    catch (e) { list = []; }
    if (!Array.isArray(list)) list = [];
    var out = [], seen = {};
    LOOSE.forEach(function(c){ seen[c.path] = 1; });
    /* 팀: 첫 단계 넷의 주소도 최근 칩에서 거른다 — 하단 탭에 늘 있다(결정 47). 아래 주소(/issues/1316)는 둔다 */
    if (TEAM) for (var fp in FIRST) seen[fp] = 1;
    /* mine: 고른 화면은 메뉴 시트에 늘 칸이 있다 — 최근 칩에서 거른다(판단 28) */
    if (MINE) PICKS.forEach(function(c){ seen[c.path] = 1; });
    list.forEach(function(x){
      if (out.length >= 4) return;
      if (!x || typeof x.p !== 'string' || typeof x.t !== 'string') return;
      if (x.p === here || seen[x.p]) return;
      seen[x.p] = 1;
      /* 아이콘은 질의를 뗀 경로로 찾는다 — `/code?q=...` 는 같은 화면이다 */
      var base = INDEX[x.p.split('?')[0]];
      out.push({ path: x.p, label: x.t, icon: base ? base.icon : 'label' });
    });
    return out;
  }
  /* 「최근」 줄(이슈 #2308 판단 1) — 폰 머리에서 걷은 최근 화면 칩이 시트 맨 위(머리 바로 아래) 한 줄로 온다. 거르기는
     `recentCells` 그대로다(빠른 이동 고정 칸·팀 첫 단계·내 메뉴 고른 화면은 늘 칸이 있어 뺀다). 없으면 줄도 머리도 없다.
     가로로 넘기는 줄이라 `.srec` 꼴을 쓴다 — 거기서 시작한 가로 손짓은 그룹 넘기기로 가로채지 않는다(`hscroll`). */
  function recentHtml(){
    var cells = recentCells();
    if (!cells.length) return '';
    return '<div class="ssect">' + ic('history') + '최근</div>' +
      '<div class="srec srecent">' + cells.map(function(c){
        return '<a href="' + esc(c.path) + '">' + ic(c.icon) + esc(c.label) + '</a>'; }).join('') + '</div>';
  }
  /* 「이어 가는 대화」 절(이슈 #2348 판 1, 판단 49) — 메뉴 시트 맨 위(「최근」 줄 바로 아래)에 고정 이슈 줄 전부(셋 상한 밖, 이슈 #20011 판 2)
     다음 내 차례·진행 중 대화 최대 셋과 끝 줄 「이슈에서 모두 보기」(이슈 #2417 판단 26 — 대화 찾기·열기는 이슈 목록에서 한다). 줄은 서버 조각(`/sessions/talk?top=3`)이 그린다 — 여기서는 갈아 끼우기만 한다.
     시트를 열 때마다 마지막으로 받은 조각(`sessionStorage` `talk:top`)을 바로 그리고 같은 주소를 다시 받아 갈아 끼운다
     (stale-while-revalidate). 늦은 응답은 시트가 닫혔거나 그 사이 시트가 다시 채워졌으면 버린다. 받기에 실패하면(또는
     조각이 끝 줄을 안 담으면) 끝 줄만 남긴다. 조각의 주소는 서버가 접두를 붙여 내려 주고, 받는 주소는 `WD_BASE` 를 붙인다(아래 `app` 표지는 접두 없는 앱 경로 값이라는 뜻). */
  var TALK_SRC = /*app*/'/sessions/talk?top=3', TALK_KEY = 'talk:top', talkSeq = 0;
  function talkBase(){ return window.WD_BASE || ''; }
  function talkCached(){
    try { return sessionStorage.getItem(TALK_KEY) || ''; } catch (e) { return ''; }
  }
  /* 끝 줄 하나 — 서버 조각의 `.tl-all` 줄(`talklist.ALL_HREF`·`ALL_LABEL`)과 같은 꼴·같은 글. 이슈 목록으로 간다(#2417). 주소는 시트 껍데기의 `data-talk-all`(`ui.TALK_ALL_HREF`, 서버가 접두를 붙였다)에서 읽는다 */
  var TALK_ALL = (sheet && sheet.getAttribute('data-talk-all')) || '';
  function talkAll(){
    return '<a class="tl-row tl-all" href="' + esc(TALK_ALL) + '">' +
      '<span class="tl-ic">' + ic('forum') + '</span><span class="tl-t">이슈에서 모두 보기</span>' +
      '<span class="tl-go">' + ic('chevron_right') + '</span></a>';
  }
  /* 한 줄만 보이고 나머지는 「n개 더」로 접는다(이슈 #20485 4-3) — 대화 네 줄이 첫 화면 절반을 차지해 「내 메뉴」를 찾으려면 스크롤을 많이 해야 했다.
     조각은 `<a class="tl-row …">` 줄과 끝 줄(`tl-all`)이 한 겹으로 이어진다 — 둘째 줄부터와 「이슈에서 모두 보기」는 `tl-rest` + `hidden` 으로 접고,
     첫 줄 바로 뒤에 펼침 단추(`data-talk-more`)를 둔다. 접을 줄이 없으면(대화 0·1줄) 조각 그대로다 — 끝 줄 하나만 보이려고 단추를 누르게 하지 않는다. */
  function talkFold(t, open){
    var parts = String(t).split(/(?=<a class="tl-row)/), rows = [], all = '', pre = '';
    parts.forEach(function(p){
      if (p.indexOf('<a class="tl-row') !== 0) pre += p;
      else if (p.indexOf('<a class="tl-row tl-all"') === 0) all = p;
      else rows.push(p);
    });
    if (rows.length < 2) return t;
    var more = (rows.length - 1) + '개 더';
    /* 클래스 목록(`tl-g-me tl-pin`·`tl-all`)을 깨지 않게 `tl-rest` 를 목록 안에 더하고 `hidden` 은 여는 꼴에 붙인다 */
    function folded(p){ return p.replace('<a class="tl-row', (open ? '<a' : '<a hidden') + ' class="tl-row tl-rest'); }
    return pre + rows[0] +
      '<button type="button" class="tl-more tl-fold" data-talk-more data-more="' + more + '" aria-expanded="' + (open ? 'true' : 'false') + '">' +
        '<span class="tl-ft">' + (open ? '접기' : more) + '</span>' + ic('expand_more') + '</button>' +
      rows.slice(1).map(folded).join('') + folded(all);
  }
  function talkToggle(btn){
    var box = btn.closest('[data-talktop]'), open = btn.getAttribute('aria-expanded') !== 'true', lb = btn.querySelector('.tl-ft');
    Array.prototype.forEach.call(box ? box.querySelectorAll('.tl-rest') : [], function(a){ a.hidden = !open; });
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (lb) lb.textContent = open ? '접기' : (btn.getAttribute('data-more') || '더');
  }
  function talkHtml(){
    if (TEAMMODE) return '';
    return '<div class="ssect">' + ic('forum') + '이어 가는 대화</div>' +
      '<div class="stalk" data-talktop>' + (talkCached() ? talkFold(talkCached(), false) : talkAll()) + '</div>';
  }
  function talkPut(my, html){
    if (my !== talkSeq || !isOpen()) return;
    var box = sheet.querySelector('[data-talktop]');
    /* 사람이 펼쳐 둔 동안 새 답이 와도 다시 접지 않는다 */
    if (box && box.hasAttribute('data-flat')) { box.innerHTML = html; nodrag(box); }      /* 내 메뉴 시트 「최근·대화」 탭 — 제 자리가 있어 접지 않는다 */
    else if (box) { box.innerHTML = talkFold(html, !!box.querySelector('[data-talk-more][aria-expanded="true"]')); nodrag(box); }
  }
  function talkLoad(){
    var my = ++talkSeq;
    fetch(talkBase() + TALK_SRC, { credentials: 'same-origin' })
      .then(function(r){ if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function(t){
        if (t.indexOf('tl-all') < 0) throw new Error('shape');
        try { sessionStorage.setItem(TALK_KEY, t); } catch (e) {}
        talkPut(my, t);
      })
      .catch(function(){ talkPut(my, talkAll()); });
  }
  /* 「바로가기」 절과 아이디 줄(이슈 #2308 리뷰 Important) — 폰은 머리 햄버거를 걷고 하단 탭이 드로어 대신 이 시트를 연다.
     그래서 드로어에만 있던 둘을 여기 싣는다: 바깥 링크는 드로어처럼 새 탭(`target=_blank` + `rel=noopener`)으로 열고, 팀
     로그인의 아이디 · 역할 줄과 로그아웃 폼(`ui._team_me`, 드로어 `.dme`)은 드로어 DOM 을 그대로 옮겨 싣는다 — 폼 주소와
     CSRF 칸을 여기서 다시 짓지 않는다(드로어가 원천이다). `head` 가 참이면 절 머리에 아이콘을 단다(개인 전 화면 시트 꼴). */
  function extHtml(head){
    var ext = Array.prototype.filter.call(drawer.children, function(el){
      return el.tagName === 'A' && el.classList.contains('ditem') && isExt(el); });
    if (!ext.length) return '';
    return '<div class="ssect">' + (head ? ic('arrow_right_alt') : '') + '바로가기</div>' +
      '<div class="slist">' + ext.map(function(el){
        return '<a class="sli" href="' + esc(el.getAttribute('href') || '') + '" target="_blank" rel="noopener">' +
          esc(labelOf(el)) + '</a>'; }).join('') + '</div>';
  }
  /* 맨 아래 「보는 저장소」 줄(이슈 #20179 판 4 작업 7, r2 판단 5) — 이름은 드로어 고르개(`.dscope`)에서 읽고 「· 다른 n」은 메뉴 숫자
     스크립트(web/menucnt.js)가 채운다. 누르면 고르개 판(web/scope.js 가 `data-scope-open` 을 받아 이 시트 자리에 연다) */
  function scopeHtml(){
    var n = drawer.querySelector('.dscope [data-scope-name]');
    if (!n) return '';
    return '<button type="button" class="sscope" data-scope-open aria-haspopup="dialog">' + ic('source') +
      '<span class="ssl">보는 저장소</span><span class="ssn"><span data-scope-name>' + esc(n.textContent) +
      '</span><span data-scope-otxt></span></span>' + ic('chevron_right') + '</button>';
  }
  /* 「보는 저장소」 바로 위 「보기 설정」 줄(이슈 #20317 작업 4, 판단 12·30) — 꼬리 글은 지금 기기 꼴의 값(`wdView.sum()`), 남기기 실패면
     `report_problem`. 누르면 보기 설정 판(web/view.js 가 `data-view-open` 을 받아 이 시트 자리에 열고, 뒤로 가기가 메뉴로 돌아온다) */
  function viewHtml(){
    var v = window.wdView;
    if (!v || !v.sum) return '';
    return '<button type="button" class="sscope sview' + (v.get().pending ? ' vbad' : '') + '" data-view-open aria-haspopup="dialog">' +
      ic('tune') + '<span class="ssl">보기 설정</span><span class="ssn" data-view-sum>' + esc(v.sum()) + '</span>' +
      '<span class="msr dvbad" aria-hidden="true">report_problem</span>' + ic('chevron_right') + '</button>';
  }
  /* 메뉴 시트 바닥 두 줄 — 보기 설정, 보는 저장소 */
  function footRows(){ return viewHtml() + scopeHtml(); }
  function meHtml(){
    var me = drawer.querySelector(':scope > .dme');
    return me ? me.outerHTML : '';
  }
  function quickHtml(){
    var here = curPath();
    var cells = LOOSE;
    /* 「전 화면」은 경로가 아니라 동작이라 버튼이다 */
    return '<div class="srec"><button class="sq" type="button" data-all="1">' +
      ic('menu') + '전 화면</button>' + cells.map(function(c){
        return '<a href="' + esc(c.path) + '"' +
          (c.path === here ? ' class="on"' : '') + '>' +
          ic(c.icon) + esc(c.label) + '</a>'; }).join('') + '</div>';
  }
  function barGroups(){
    return GROUPS.filter(function(g){ return g.items.length; });
  }
  function dotsHtml(gpath){
    return '<span class="gdots">' + barGroups().map(function(g){
      return '<i' + (g.path === gpath ? ' class="on"' : '') + '></i>';
    }).join('') + '</span>';
  }
  function groupBarHtml(gpath){
    return '<div class="sgbar">' + barGroups().map(function(g){
      return '<button class="gb' + (g.path === gpath ? ' on' : '') +
        '" type="button" data-peek="' + esc(g.path) + '">' + ic(g.icon) +
        esc(g.label) + '</button>'; }).join('') + '</div>';
  }
  function headHtml(icname, label, gpath){
    return '<div class="shead">' + ic(icname) + '<b>' + esc(label) + '</b>' +
      (gpath === null ? '' : dotsHtml(gpath)) +
      '<button class="sclose" type="button" aria-label="닫기">&times;</button></div>';
  }
  function groupHtml(gpath){
    var g = null;
    GROUPS.forEach(function(x){ if (x.path === gpath) g = x; });
    if (!g) return '';
    /* 서브탭 없는 그룹은 그룹 자신이 한 칸 — 시트의 값은 목록만이
       아니라 빠른 이동 줄과 그룹 바이기도 해서, 빈 시트로 두지 않는다. */
    var items = g.items.length ? g.items
      : [{ path: g.path, label: g.label, icon: g.icon }];
    var here = curPath();
    return headHtml(g.icon, g.label, gpath) + recentHtml() +
      '<div class="ssect">' + ic('schedule') + '빠른 이동</div>' + quickHtml() +
      '<div class="ssect">' + ic(g.icon) + esc(g.label) + ' ' +
        items.length + '칸</div>' +
      '<div class="slist">' + items.map(function(it){
        return '<a class="sli' + (it.path === here ? ' on' : '') +
          '" href="' + esc(it.path) + '">' + ic(it.icon) + esc(it.label) +
          '</a>'; }).join('') + '</div>' + footRows() +
      groupBarHtml(gpath);
  }
  function allHtml(){
    var here = curPath();
    var out = headHtml('menu', '전 화면', null) + recentHtml() + talkHtml() +
      '<div class="ssect">' + ic('schedule') + '빠른 이동</div>' + quickHtml();
    GROUPS.forEach(function(g){
      if (!g.items.length) return;   /* 서브탭 없는 그룹 — 빠른 이동 줄이 이미 싣는다 */
      out += '<div class="ssect">' + ic(g.icon) + esc(g.label) + '</div>' +
        '<div class="sgrid">' + g.items.map(function(it){
          return '<a class="sgi' + (it.path === here ? ' on' : '') +
            '" href="' + esc(it.path) + '">' + ic(it.icon) +
            '<span class="sgl">' + esc(it.label) + '</span></a>'; }).join('') + '</div>';
    });
    /* 전 화면은 그룹 바 자리가 비므로 그 자리에 닫기 바를 세운다 — 바닥은
       내용 높이와 무관하게 늘 같은 자리라 엄지가 외운 곳이 안 바뀐다. */
    return out + extHtml(true) + meHtml() + footRows() + '<div class="sgbar"><button class="gb" type="button" ' +
      'data-close="1">' + ic('clear') + '닫기</button></div>';
  }

  /* 팀 메뉴 시트(결정 20·28·51) — 머리 「메뉴」, 「최근」 줄(이슈 #2308 — 머리 바로 아래로 올렸다), 빠른 이동(맡길 거리·검색,
     머리 아이콘 없음), 네 묶음을 한 장에(묶음 머리는 글자만), 「바로가기」 절과 아이디 · 로그아웃 줄(이슈 #2308 리뷰 —
     드로어에만 있던 둘), 바닥은 닫기 줄. 「전 화면」 단추·묶음 바·좌우 쓸기는 없다 — 이 시트가 곧 전 화면이다. */
  function menuHtml(from){
    if (MINE) return mineHtml(from);
    var here = curPath();
    var out = headHtml('menu', '메뉴', null) + recentHtml() + talkHtml() +
      '<div class="ssect">빠른 이동</div>' +
      '<div class="srec">' + LOOSE.map(function(c){
        return '<a href="' + esc(c.path) + '"' + (c.path === here ? ' class="on"' : '') + '>' +
          ic(c.icon) + esc(c.label) + '</a>'; }).join('') + '</div>';
    GROUPS.forEach(function(g){
      if (!g.items.length) return;
      out += '<div class="ssect">' + esc(g.label) + '</div>' +
        '<div class="sgrid">' + g.items.map(function(it){
          return '<a class="sgi' + (it.path === here ? ' on' : '') +
            '" href="' + esc(it.path) + '">' + ic(it.icon) +
            '<span class="sgl">' + esc(it.label) + '</span></a>'; }).join('') + '</div>';
    });
    return out + extHtml(false) + meHtml() + footRows() + '<div class="sgbar"><button class="gb" type="button" ' +
      'data-close="1">' + ic('clear') + '닫기</button></div>';
  }
  /* mine 칸 — 묶음 절의 `sgi` 칸과 같은 꼴(켜진 칸 `on`). name 은 읽어 주는 묶음 이름(눈에는 안 보인다) */
  function mineGrid(cells, here, name){
    return '<div class="sgrid" role="group" aria-label="' + esc(name) + '">' + cells.map(function(it){
      return '<a class="sgi' + (it.path === here ? ' on' : '') +
        '" href="' + esc(it.path) + '">' + ic(it.icon) +
        '<span class="sgl">' + esc(it.label) + '</span></a>'; }).join('') + '</div>';
  }
  /* ── 내 메뉴 시트(이슈 #20677, 결정 20677.2 다안) ─────────────────────────
     위쪽(`.smstage`)은 고른 탭의 내용 하나, 바닥(`.smfoot`)은 탭 줄과 고른 메뉴 두 묶음이다. 메뉴는 엄지가 닿는 하단 줄 바로 위에
     서고(다섯째~여덟째가 맨 아래, 아홉째부터가 그 위), 자주 안 쓰는 설정 넷은 「보기·고치기」 탭으로 접혀 높이를 안 쓴다.
     위쪽 높이는 탭을 바꿔도 같다(team.css) — 바꿀 때마다 메뉴 칸이 움직이면 엄지가 외운 자리가 어긋난다.
     `FAR` 는 아홉째부터 가운데 바닥에 두는 칸 수(세 줄)다. 넘친 칸과, 낮은 화면(`LOW` 밑 — 눕힌 폰)의 아홉째부터는 「도구 모두」 맨 위로 간다 */
  var FAR = 12, LOW = 480, smTab = 'tools', smFrom = '';
  var SMTABS = [['tools', '도구 모두'], ['talk', '최근·대화'], ['fn', '보기·고치기']];
  function mineRest(){ return PICKS.filter(function(c){ return !FIRST[c.path]; }); }
  function farMax(){ return window.innerHeight < LOW ? 0 : FAR; }
  function mineHtml(from){
    var here = curPath(), rest = mineRest(), v = window.wdView;
    smFrom = typeof from === 'string' ? from : '';
    /* 하단 칸을 길게 눌러 열었으면 그 칸의 「이름 바꾸기」가 바로 보인다 */
    smTab = smFrom && renHtml(smFrom) ? 'fn' : 'tools';
    var far = rest.slice(4, 4 + farMax()), near = rest.slice(0, 4);
    return '<div class="smstage" id="smstage" role="tabpanel" aria-labelledby="smt-' + smTab + '">' + stageHtml() + '</div>' +
      '<div class="smfoot"><div class="smtabs"><div role="tablist" aria-label="메뉴 위쪽에 보일 것">' + SMTABS.map(function(t){
        var on = t[0] === smTab, fn = t[0] === 'fn';
        return '<button type="button" role="tab" class="smtab' + (fn ? ' smfn' + (v && v.get && v.get().pending ? ' vbad' : '') : '') + '" id="smt-' + t[0] +
          '" data-smtab="' + t[0] + '" aria-controls="smstage" aria-selected="' + on + '"' + (on ? '' : ' tabindex="-1"') + '>' +
          (fn ? '<span class="msr dvbad" aria-hidden="true">report_problem</span>' : '') + t[1] + '</button>'; }).join('') + '</div>' +
      '<button type="button" class="smx" data-close="1" aria-label="닫기" title="닫기">' + ic('close') + '</button></div>' +
      (far.length ? mineGrid(far, here, '내 메뉴 — 아홉째부터') : '') +
      (near.length ? mineGrid(near, here, '내 메뉴 — 다섯째~여덟째') : '') + '</div>';
  }
  function stageHtml(){
    var here = curPath();
    if (smTab === 'fn') return viewHtml() + scopeHtml() + renHtml(smFrom || here) +
      (EDIT ? '<a class="sscope smedit' + (EDIT.path === here ? ' on' : '') + '" href="' + esc(EDIT.path) + '">' + ic(EDIT.icon || 'edit') +
        '<span class="ssl">' + esc(EDIT.label || '내 메뉴 고치기') + '</span><span class="ssn"></span>' + ic('chevron_right') + '</a>' : '');
    var chips = smTab === 'talk' ? LOOSE.concat(recentCells()) : [];      /* 하나도 없으면 줄째 없다 — 빈 여백이 남지 않게 */
    if (smTab === 'talk') return (chips.length ? '<div class="srec smchips" role="group" aria-label="빠른 이동과 최근">' + chips.map(function(c){
        return '<a href="' + esc(c.path) + '"' + (c.path === here ? ' class="on"' : '') + '>' + ic(c.icon) + esc(c.label) + '</a>'; }).join('') + '</div>' : '') +
      '<div class="stalk" data-talktop data-flat role="group" aria-label="이어 가는 대화">' + (talkCached() || talkAll()) + '</div>' + extHtml(false) + meHtml();
    var over = mineRest().slice(4 + farMax());
    return (over.length ? [{ label: '내 메뉴', items: over }] : []).concat(GROUPS).map(function(g){
      return g.items.length ? '<div class="smside"><small aria-hidden="true">' + esc(g.label) + '</small>' + mineGrid(g.items, here, g.label) + '</div>' : ''; }).join('');
  }
  /* 탭 바꾸기 — 바닥은 그대로 두고 위쪽만 갈아 끼운다(누른 탭의 포커스가 남는다) */
  function stageTo(tab){
    var box = sheet.querySelector('.smstage');
    if (!box) return;
    smTab = tab;
    Array.prototype.forEach.call(sheet.querySelectorAll('[data-smtab]'), function(b){
      var on = b.getAttribute('data-smtab') === tab;
      b.setAttribute('aria-selected', on ? 'true' : 'false');
      if (on) b.removeAttribute('tabindex'); else b.setAttribute('tabindex', '-1');
    });
    box.setAttribute('aria-labelledby', 'smt-' + tab);
    box.innerHTML = stageHtml(); box.scrollTop = 0;
    filled(box);
  }
  /* 「「이름」 이름 바꾸기」 줄(이슈 #20485 판단 28) — `path` 는 길게 누른 하단 탭 칸 주소, 아니면 지금 화면. 그 주소가 메뉴 화면 칸일 때만
     선다: 드로어를 읽은 `INDEX` 에 있고 끝 줄(`EDIT`)도 빠른 이동 고정 칸(`LOOSE` — 검색)도 아니다. 고치기 화면의 주소는 끝 줄에서 읽고
     (이 파일은 화면 경로 글자를 들지 않는다), `?rename=` 값은 칸 주소에서 `WD_BASE` 앞머리를 뗀 앱 경로다. */
  function renHtml(path){
    var rec = INDEX[path];
    if (!rec || !EDIT || rec === EDIT || LOOSE.indexOf(rec) >= 0) return '';
    var b = window.WD_BASE || '', app = b && path.indexOf(b + '/') === 0 ? path.slice(b.length) : path;
    return '<a class="sscope sh-ren" href="' + esc(EDIT.path + '?rename=' + encodeURIComponent(app)) + '">' + ic('edit_note') +
      '<span class="ssl">「' + esc(rec.label) + '」 이름 바꾸기</span><span class="ssn"></span>' + ic('chevron_right') + '</a>';
  }
  /* tab: 열자마자 보일 탭(내 메뉴 시트만) — 보기 설정 판에서 돌아올 때(web/view.js) 「보기 설정」 줄이 있는 탭으로 연다 */
  function openMenu(from, tab){
    var ok = openSheet(menuHtml(from), null);
    if (ok && MINE && tab && tab !== smTab) stageTo(tab);
    return ok;
  }

  /* ── 열고 닫기 ──────────────────────────────────────────────────────── */
  var peek = null;
  /* 상세 시트(이슈 #1229 Task 4) — 맡길 거리 행(옛 「지금」 행도)을 탭하거나 길게 누르면 같은 껍데기에 행 내용을 싣는다
     (`window.esqSheet`, 내용은 web/swipe.js 가 짓는다). 메뉴 시트와 갈리는 것은 `det` 이 있을 때만이다:
     58% 로 열리고 위로 24px 넘게 끌면 92%, 시트 안 가로 끌기가 시트 폭 30% 를 넘으면 `onSide(±1)`, 닫기 문턱은
     아래로 시트 높이 25% 또는 튕김, Esc. `det` 이 없으면(메뉴 시트) 아래 코드는 종전과 같은 길을 탄다. */
  /* rowFull: 92% 가 행 표식(opts.full)으로 켜졌나 — 사람이 끌어 올린 것과 가른다. detFrom: 상세 시트를 연 자리 — Esc 로 닫으면 그리로(이슈 #20292) */
  var det = null, hold = null, rowFull = false, detFrom = null;
  /* 폰 뒤로 가기 = 시트 닫기(이슈 #2349 판단 86, 메뉴 시트는 #20682) — 처음 열 때 기록 칸 하나를 쌓는다(hist).
     ×·뒤 막·끌기·Esc 로 닫으면 그 칸을 걷는다(backing — 그 popstate 는 무시). 동작 때문에 닫히면('act') 동작이 화면을 떠날 수
     있어 칸을 남겨 둔다(stale) — 화면에 남았으면 다음 시트가 그 칸을 다시 쓰고, 사람이 뒤로 가면 남은 칸을 걷고 마저 간다.
     메뉴의 줄로 화면을 떠난 쪽을 뒤로 가기가 새로 실으면 시트 없이 그 칸에 선다 — 그 칸도 남은 칸으로 친다(leftover).
     걸음(이슈 #20124) — 시트 속이 한 단계 더 들어가면(목록에서 상세) `esqSheet.step(onBack)` 이 칸을 하나 더 쌓는다. 뒤로 가기가 그 칸을
     걷으면 시트는 그대로이고 `onBack()` 이 속을 되돌린다. hist 는 이 시트가 쥔 칸 수(걸음 포함), stale 은 남겨 둔 칸 수이고, 걸음의 칸은
     몇째 칸인지(`n`)를 적는다. 닫을 때는 쥔 칸을 한 번에 걷는다(몇 칸을 물러서도 popstate 는 하나다) */
  var hist = 0, backing = false, stale = leftover(), staleAt = spot(), steps = [];
  function leftover(){ try { var s = history.state; return s && s.esqSheet ? s.n || 1 : 0; } catch (e) { return 0; } }
  /* 지금 칸의 번호 — 제자리에서 갈아 끼운 칸(`location.replace` 도 popstate 를 낸다)과 뒤로 가기를 가른다. 모르는 브라우저는 -1 */
  function spot(){ try { return window.navigation.currentEntry.index; } catch (e) { return -1; } }
  function swapped(){ var i = spot(); return i >= 0 && i === staleAt && !leftover(); }
  /* 지금 칸 위에 폰 껍데기의 칸이 있나(web/stage.js `tier`, 이슈 #20863) — 주소로 바로 연 화면은 껍데기가 모자란 칸을 첫 누름에 채워, 'act' 로 닫힌
     시트의 남은 칸 위에 그 칸이 놓인다. 거기서 물러서면 걷히는 것은 껍데기의 칸이라 화면이 떠난다. 그래서 물러서지도, 그 칸을 다시 쓰지도 않는다.
     묻힌 채로 새 시트가 서면 그 칸을 lows 에 적어 두고, 새 시트의 칸이 걷혀 거기 내려앉으면 다시 남은 칸으로 친다 */
  var lows = [];
  function buried(){ try { var S = window.parent !== window && window.parent.wdStage, t = S && S.tier && S.tier(window); return !!t && !t.top; } catch (e) { return false; } }
  function onLow(){ return lows.length > 0 && spot() <= lows[lows.length - 1].at; }
  function regain(){ var x = lows.pop(); stale = x.n; staleAt = x.at; }
  /* 시트가 쥘 칸 — 이미 쥐었으면 그대로, 앞 시트가 남긴 칸 위에 있으면 그 칸을 다시 쓴다 */
  function claim(){
    if (hist) return;
    if (stale && swapped()) stale = 0;                   /* 표식을 화면이 제자리에서 지웠다(web/idhead.js `clean`) — 그 칸을 다시 쓰면 늦게 온 popstate 가 막 연 시트를 닫는다 */
    if (stale && buried()) { lows.push({n: stale, at: spot()}); stale = 0; }
    hist = stale || 1;
    if (!stale) { try { history.pushState({esqSheet:1}, ''); } catch (e) {} }
    stale = 0;
  }
  function rewind(n){ if (n > 1) history.go(-n); else history.back(); }
  function plain(){                      /* 메뉴 시트로 열 때 상세 표식을 걷는다 */
    if (det) return;
    sheet.classList.remove('sdet', 'full');
    sheet.setAttribute('aria-label', '화면 이동');
  }
  function nodrag(root){
    Array.prototype.forEach.call(root.querySelectorAll('a'), function(a){
      a.draggable = false; });
  }
  function fill(html){
    sheet.innerHTML = '<div class="shandle" data-close="1"></div>' + html;
    filled(sheet);
  }
  function filled(root){
    nodrag(root);
    if (window.wdMenuCnt) window.wdMenuCnt.paint();      /* 칸마다 내가 볼 건수(web/menucnt.js, 이슈 #20115) */
    if (root.querySelector('[data-talktop]')) talkLoad();
  }
  function show(){
    /* 끌어 닫던 스프링 위에서 다시 열면 그 스프링을 세운다 — 끝 콜백(settle)이 숨기지 않고, CSS 가 그 자리에서 끌어올린다 */
    if (spr) { spr = null; SF().stop(); unpin(false); }
    sheet.classList.add('on'); scrim.classList.add('on');
  }
  function isOpen(){ return sheet.classList.contains('on'); }
  function closeSheet(how){
    /* 열리던(제자리로 가던) 스프링 위에서 닫으면 세우고 CSS 전환에 넘긴다 — 그 자리에서 내려간다. 끌어 닫는 스프링은 그대로 둔다 */
    if (spr && !spr.shut) { spr = null; SF().stop(); unpin(false); }
    unsize();
    sheet.classList.remove('on'); scrim.classList.remove('on'); peek = null;
    if (hist) {
      var n = hist;
      hist = 0; steps = [];
      if (how==='act') { stale = n; staleAt = spot(); }
      else if (how!=='pop') { backing = true; try { rewind(n); } catch (e) { backing = false; } }
    }
    if (det) {
      /* 상세 표식(높이)은 내려가는 움직임이 끝난 뒤 걷는다 — 바로 걷으면 내려가는 동안 높이가 툭 바뀐다 */
      var gone = det.onClose;
      det = null; hold = null; pullBind(false);
      if (gone) gone(how);
      clearTimeout(closeSheet._t);
      /* 끌어 닫는 스프링이 아직 내려가면 그 끝(settle)이 걷는다 — 스프링은 이 시한보다 길 수 있다 */
      closeSheet._t = setTimeout(function(){ if (!(spr && spr.shut)) plain(); }, 320);
    }
  }
  function openSheet(html, g){
    if (!html) return false;
    /* 드로어·FAB 다이얼이 열린 채면 닫는다 — 셋이 겹치면 무엇을 닫는 손짓인지
       사람이 셀 수 없다. */
    var mt = document.getElementById('mtog'); if (mt) mt.checked = false;
    var ft = document.getElementById('fabtog'); if (ft) ft.checked = false;
    steps = [];                                           /* 상세 시트 위에 메뉴가 섰으면 그 칸을 메뉴 시트가 물려받는다 */
    if (det && det.onClose) det.onClose('menu');
    det = null; hold = null; pullBind(false);             /* 남은 상세 상태가 메뉴 시트로 새지 않게 — plain() 은 det 이 있으면 손대지 않는다 */
    plain();
    peek = g; fill(html); show(); claim(); return true;
  }
  /* pull: 본문에서 시작한 손가락도 머리처럼 끌어 닫고 키운다(이슈 #20688, 아래 「본문 손가락 지키기」). 안 주면 그 손짓은 브라우저 스크롤이다.
     esqSheet.open(html, {full, onSide, onClose, hold, label, pull}) — hold: 시트를 연 손가락(pointerId)이 아직 눌려 있다(길게 누르기).
     그 손가락의 pointerup 이 바깥(스크림)에 떨어져도 닫지 않고, 뒤따르는 click 하나를 삼킨다. */
  function openDetail(html, opts){
    if (!html) return false;
    opts = opts || {};
    /* 연 자리 — 길게 누름은 행에 포커스를 주지 않아 activeElement 가 body 다. 그때는 연 쪽이 넘긴 자리(opts.from, 그 행 링크)로 */
    if (!(det && isOpen())){
      var ae = document.activeElement;
      detFrom = (opts.from && (!ae || ae === document.body || ae === document.documentElement)) ? opts.from : ae;
    }
    var mt = document.getElementById('mtog'); if (mt) mt.checked = false;
    var ft = document.getElementById('fabtog'); if (ft) ft.checked = false;
    clearTimeout(closeSheet._t);
    peek = null;
    det = { onSide: typeof opts.onSide === 'function' ? opts.onSide : null, onClose: typeof opts.onClose === 'function' ? opts.onClose : null, pull: !!opts.pull };
    pullBind(det.pull);
    hold = opts.hold != null ? opts.hold : null;
    sheet.classList.add('sdet'); sheet.classList.toggle('full', !!opts.full); rowFull = !!opts.full;
    sheet.setAttribute('aria-label', opts.label || '행 자세히');
    fill(html); sheet.scrollTop = 0; show();
    steps = [];                          /* 열린 시트를 갈아 끼웠으면 앞 시트의 걸음은 없다 — 그 칸은 이 시트가 닫힐 때 함께 걷힌다 */
    claim();
    return true;
  }
  function stepIn(onBack){
    if (!det || !hist || !isOpen()) return false;
    try { history.pushState({esqSheet:1, n:hist + 1}, ''); } catch (e) { return false; }
    hist++; steps.push(onBack);
    return true;
  }
  /* 뒤로 가기가 이 시트의 앞 칸에 내려앉았다 — 걷힌 걸음의 속을 되돌린다. 앞 시트가 남긴 칸이었으면 되돌릴 속이 없으니 닫는다 */
  function stepBack(){
    var n = history.state && history.state.esqSheet ? history.state.n || 1 : 0;
    if (n > hist) { backing = true; rewind(n - hist); return true; }       /* 되돌린 걸음의 칸으로 「앞으로」 왔다 — 속이 없으니 제 칸으로 물러선다 */
    if (!n || n === hist) return false;
    var back = steps.splice(Math.max(0, steps.length - (hist - n)))[0];
    hist = n;
    if (back) back(); else closeSheet();
    return true;
  }
  function swapDetail(html, opts){
    if (!det || !html) return false;
    var f = !!(opts && opts.full);       /* 92% 행에서 보통 행으로 넘기면 뗀다 — 사람이 끌어 올린 92% 는 둔다 */
    if (f) sheet.classList.add('full'); else if (rowFull) sheet.classList.remove('full');
    rowFull = f;
    fill(html); sheet.scrollTop = 0; return true;
  }
  /* 뒤로 가기가 내려앉은 칸이 이 시트의 칸(`esqSheet`)이면 그 위에 쌓였던 남의 칸(폰 검색 창 `{sw:1}` — 0건 줄 단추가
     시트 위에 연다)이 걷힌 것이다 — 시트는 그대로 둔다(이슈 #20007 판 3: 검색 창을 닫으면 대화 목록 시트까지 닫혔다) */
  window.addEventListener('popstate', function(e){
    if (backing) { backing = false; if (!hist && !stale && onLow()) regain(); return; }
    if (hist && isOpen() && onLow()) { closeSheet('pop'); regain(); return; }
    if (hist && isOpen()) { if (stepBack()) return; if (history.state && history.state.esqSheet) return; closeSheet('pop'); return; }
    if (stale && swapped()) { stale = 0; return; }
    if (stale && window.wdSecWin && window.wdSecWin.holds()) return;      /* 조수 창의 칸이 걷힌 것이고 그 밑은 탭의 칸이다 — 남은 칸은 그대로 둔다(이슈 #20835) */
    if (!stale && !isOpen() && onLow()) regain();
    if (stale && !isOpen() && spot() === staleAt && buried()) return;      /* 위에 있던 남의 칸이 걷혀 남은 칸에 내려앉았다. 남은 칸 자체가 걷힌 뒤로면 아래에서 마저 간다 */
    if (stale && !isOpen()) { var n = stale; stale = 0; if (onLow()) { if (buried()) regain(); else lows.pop(); } e.wdStep = true; rewind(n); }      /* 표지 — 조수 창이 같은 popstate 에 또 물러서지 않게 */
  });
  function openGroup(gpath){ return openSheet(groupHtml(gpath), gpath); }
  function openAll(){ return openSheet(allHtml(), null); }
  /* 지금 화면이 여는 시트 — 그룹이 있으면 그 그룹, 없으면 전 화면 */
  function openHere(){
    var g = curGroup();
    return g ? openGroup(g) : openAll();
  }
  /* 그룹만 갈아끼운다 — 높이 차이를 스프링에 태워 출렁임을 없앤다 */
  function swapSheet(html, g){
    reshape(function(){ peek = g; fill(html); });
  }
  /* 높이 바뀜(그룹 갈아끼우기·상세 시트 92%)은 스프링이다(이슈 #20186) — `change()` 로 바뀐 뒤의 제 높이를 재고, 앞 높이에서 그
     높이까지 `esqFeel.glide` 로 굴린 뒤 inline 높이를 걷는다. 재는 동안·도는 동안은 CSS 높이 전환을 끈다(안 끄면 재는 값이 전환
     첫 값이고, 스프링 값마다 전환이 다시 걸려 늦게 따라온다). 움직임 줄이기·Motion 없음이면 glide 가 끝값으로 바로 끝낸다 */
  var sizing = null;
  function reshape(change){
    var h0 = sheet.offsetHeight;
    unsize();
    sheet.style.transition = 'none';
    change();
    var h1 = sheet.offsetHeight;
    if (!(Math.abs(h1 - h0) > 0.5)) { sheet.style.transition = ''; return; }
    sheet.classList.add('resizing');
    sheet.style.height = h0 + 'px';
    var g = sizing = esqFeel.glide(h0, h1, function(v){ sheet.style.height = Math.max(0, v) + 'px'; },
                                   { spring: esqFeel.K.sheet });
    g.then(function(){ if (sizing === g) unsize(); });
  }
  function unsize(){
    if (!sizing) return;
    var g = sizing; sizing = null; g.stop();
    sheet.style.height = ''; sheet.style.transition = ''; sheet.classList.remove('resizing');
  }

  /* ── 시트를 손가락에 붙인다 ────────────────────────────────────────────
     기존 드래그(정렬 손잡이·달력·간트)가 잡은 자리에서 시작하면
     즉시 포기한다 — 겹쳐 잡으면 그쪽 계약이 깨진다. 두 손가락·보조 버튼도
     브라우저 몫으로 남긴다. */
  var OWNED = '.drag-h,[data-pinsort] .ra-d,[data-drag],[data-duedrag],.gmark,[data-slot],' +
              '[data-slotcell],[data-caldrag],[data-day],.hnd,' +
              'input,textarea,select,[contenteditable]';
  function owned(t){ return !!(t && t.closest && t.closest(OWNED)); }
  function usable(e){
    return phone() && !e.button && e.isPrimary !== false && !owned(e.target);
  }

  var sd = null, suppressClick = false;
  function armSuppress(){
    suppressClick = true;
    /* 터치에서는 긴 손짓 뒤 click 이 아예 안 오는 판이 있다 — 남아 있으면 그
       다음 탭 하나를 통째로 먹는다. 시한을 둬 스스로 풀리게 한다. */
    clearTimeout(armSuppress._t);
    armSuppress._t = setTimeout(function(){ suppressClick = false; }, 450);
  }
  /* 시트를 손가락에 붙이는 값은 하나다 — `esqFeel.follow(시트,'y')`(0 = 완전히 열림, h = 완전히 닫힘). 끄는 동안은 지금 코드
     (본문 끌기·하단 탭 끌어 열기)나 머리의 `esqFeel.drag` 가 그 값을 바꾸고, 놓으면 같은 값이 놓은 속도를 이어 스프링으로 간다
     (이슈 #20186). 값이 inline transform 을 쥔 동안은 `dragging`(전환 없음·보임)을 달고, 스프링이 끝나면 inline 을 걷어 CSS 에
     돌려준다(`unpin`). */
  function SF(){ return esqFeel.follow(sheet, 'y'); }
  function sheetSet(off){        /* off: 0 = 완전히 열림, h = 완전히 닫힘 */
    var h = sheet.offsetHeight || 1;
    var r = Math.max(0, Math.min(h, off));
    SF().set(r);
    scrim.style.opacity = String(1 - r / h);
  }
  /* 놓은 뒤 도는 시트 스프링 — { shut: 닫는 쪽인가 }. 다시 잡기·다시 열기·닫기가 이어받으면 null 이 되거나 다른 것으로 바뀐다 */
  var spr = null;
  /* 거리만으로 닫히나 — 끄는 동안의 문턱 신호(`esqFeel.cross`)와 놓은 뒤 판정이 같은 식을 본다 */
  function farEnough(dy, y0){
    if (det) return dy > (sheet.offsetHeight || 1) * esqFeel.K.close;   /* 상세 시트 — 시트 높이 25% */
    /* 메뉴 시트 — 닫기 문턱은 시트 높이가 아니라 **손가락이 아래로 갈 수 있는 거리**로
       잰다. 「높이의 절반」으로 재면 523px 짜리 작업 시트는 262px 을 끌어야
       하는데, 엄지가 닿는 바닥 그룹 바(y=811)에서 시작하면 화면 끝까지
       41px 뿐이라 **물리적으로 못 닫는다**(시안 실측: 40px 끌기 실패).
       시작점이 아래일수록 문턱이 낮아져야 한다. */
    var room = window.innerHeight - y0;
    var need = Math.max(26, Math.min(64, room * 0.45));
    return dy > need;
  }
  /* 닫힘 판정 — v 는 놓는 순간 속도(px/s, 아래로 양수 — 누른 때부터의 평균이 아니다). 상세 시트는 손맛 상수대로 튕김(초당
     120px 이상이고 60px 이상), 메뉴 시트는 종전 값(초당 280px 넘게) */
  function shuts(dy, v, y0){
    var K = esqFeel.K;
    if (farEnough(dy, y0)) return true;
    return det ? (v >= K.flingV && dy >= K.flingMin) : v / 1000 > 0.28;
  }
  /* 스프링으로 끝자리(0 열림 · h 닫힘)에 간다. 닫힘은 스프링이 다 내려온 뒤에만 숨긴다 — 끊긴 스프링(다시 잡기)·이어받은
     스프링·그 사이 다시 열린 시트는 숨기지 않는다 */
  function settle(to, v, shut){
    var my = spr = { shut: shut };
    sheet.classList.add('dragging');
    SF().to(to, { velocity: v, spring: esqFeel.K.sheet }).then(function(ok){
      if (spr !== my) return;
      spr = null;
      if (!ok) return;
      if (!shut) { unpin(false); return; }
      if (isOpen()) return;
      unpin(true);
      plain();
    });
  }
  /* inline 을 걷어 CSS 에 돌려준다. hide: 닫힌 시트를 지연 없이 숨긴다 — `.sheet` 의 visibility 지연(#20185)은 CSS 전환으로 닫는
     길 몫이라, 스프링이 다 내려온 뒤에 그 지연을 또 기다리지 않게 전환을 끈 채 한 번 그린다 */
  function unpin(hide){
    if (hide) sheet.style.transition = 'none';
    sheet.classList.remove('dragging'); sheet.style.transform = '';
    if (hide) { void sheet.offsetHeight; sheet.style.transition = ''; }
  }
  /* 끌기를 시작할 때 — 도는 스프링이 있으면 그 자리에서 세우고(다시 잡기) 그 자리를 돌려준다. 없으면 열린 자리(0)에서 */
  function regrab(){
    var F = SF();
    if (spr) { spr = null; return F.stop().at; }
    F.set(0); sheet.style.transform = '';
    return 0;
  }
  /* 놓은 뒤 — 열림이면 제자리로, 닫힘이면 닫고(기록 칸·상태) 시트 높이까지 스프링. 막은 CSS 전환이 맡는다 */
  function land(open, v, quiet){
    scrim.classList.remove('dragging'); scrim.style.opacity = '';
    sheet.classList.remove('crossed');   /* 표식은 조용히 뗀다 — 되넘음 진동은 손가락이 문턱 아래로 돌아올 때만 */
    if (open) { show(); claim(); if (!quiet) haptic(8); settle(0, v, false); }
    else { closeSheet(); settle(sheet.offsetHeight || 1, v, true); }
  }
  function sdStart(y0, pid, kind){
    var base = 0;
    if (kind === 'open') {
      if (isOpen()) return false;
      var g = TEAM ? null : curGroup();
      var html = TEAM ? menuHtml() : (g ? groupHtml(g) : allHtml());
      if (!html) return false;
      var mt = document.getElementById('mtog'); if (mt) mt.checked = false;
      var ft = document.getElementById('fabtog'); if (ft) ft.checked = false;
      peek = g || null;
      det = null; hold = null;
      plain();
      fill(html);
      /* 크기를 재려면 먼저 보여야 한다 — 보이되 완전히 아래에 세운다 */
      show();
      sheet.classList.add('dragging'); scrim.classList.add('dragging');
      sheetSet(sheet.offsetHeight);
    } else {
      if (!isOpen()) return false;
      base = regrab();
      sheet.classList.add('dragging'); scrim.classList.add('dragging');
    }
    sd = { kind: kind, y0: y0, y: y0, pid: pid, base: base };
    body.classList.add('gesturing');
    return true;
  }
  function sdMove(e){
    if (!sd || e.pointerId !== sd.pid) return;
    sd.y = e.clientY;
    var h = sheet.offsetHeight || 1;
    var dy = sd.y - sd.y0;
    sheetSet(sd.kind === 'open' ? h + dy : sd.base + dy);
    if (sd.kind === 'close') esqFeel.cross(sheet, farEnough(sd.base + dy, sd.y0));
    if (e.cancelable) e.preventDefault();
  }
  /* 본문 끌어 닫기·하단 탭 끌어 열기를 놓았다 — 판정은 지금 식, 속도는 따라가기 값의 놓는 순간 속도 */
  function sdEnd(){
    if (!sd) return;
    var s = sd; sd = null;
    var h = sheet.offsetHeight || 1;
    var dy = s.y - s.y0;
    var v = SF().velocity();              /* px/s — 아래로가 양수 */
    var open;
    if (s.kind === 'close') open = !shuts(s.base + dy, v, s.y0);
    else {
      /* 던지면(속도) 거리와 무관하게 그 방향으로 끝낸다 — 짧게 튕기는 손짓이
         거리 문턱에 걸려 되돌아가면 「반응이 없다」로 읽힌다. */
      var vm = v / 1000;                  /* px/ms */
      open = (vm < -0.45) ? true : (vm > 0.45) ? false : (h + dy < h * 0.5);
    }
    /* 끌기가 길면 브라우저가 click 을 안 내지만, 짧게 끌다 만 손짓은 **링크
       위에서 click 을 낸다** — 그대로 두면 시트를 닫으려다 그 링크로 간다. */
    if (Math.abs(dy) > 8) armSuppress();
    land(open, v);
  }

  /* ── 머리 끌기(이슈 #20186) ─────────────────────────────────────────────
     시트의 스크롤하지 않는 자리 넷(손잡이·머리·그룹 바·내 메뉴 시트의 바닥, `touch-action:none`)에서 누르면 그때(문서 잡기 단계 pointerdown — 요소
     리스너보다 먼저라 그 누름부터 받는다) `esqFeel.drag` 를 묶고 손짓이 끝나면(끌기가 안 일어난 누름 포함) 푼다. 본문에는 묶지
     않는다 — 묶으면 본문을 굴려도 굴러가지 않고 끌린다(설계 2.1). 방향 가르기는 지금 코드(`pend`)가 그대로 한다: 아래로면
     닫기(`down`), 가로면 옆 그룹·옆 행(`side` — 놓으면 제자리), 위로면 92%(값은 0 아래로 안 간다 — `min:0`). */
  var HEAD = '.shandle,.shead,.sgbar,.smfoot';
  var hd = null;
  function headBind(e, head){
    headUnbind();
    var F = SF();
    if (!spr) { F.set(0); sheet.style.transform = ''; }   /* 도는 스프링이 있으면 그 자리에서 다시 잡는다(drag 가 시작 때 세운다) */
    var g = hd = { pid: e.pointerId, y0: e.clientY, on: false, down: false, side: false, done: false };
    g.un = esqFeel.drag(head, { axis: 'y', follow: F, min: 0,
      onStart: function(){
        if (hd !== g) return;
        spr = null; g.on = true;
        sheet.classList.add('dragging'); scrim.classList.add('dragging');
        body.classList.add('gesturing');
      },
      onMove: function(off){
        if (hd !== g) return;
        var h = sheet.offsetHeight || 1, r = Math.max(0, Math.min(h, off));
        scrim.style.opacity = String(1 - r / h);
        esqFeel.cross(sheet, g.down && !g.side && farEnough(off, g.y0));
      },
      onEnd: function(off, v){ if (hd === g) headLand(g, off, v, false); },
      /* 브라우저가 가져간 손짓 — 실행(닫기) 없이 그 자리에서 제자리로 */
      onCancel: function(){ if (hd === g) headLand(g, 0, 0, true); } });
  }
  function headLand(g, off, v, cancelled){
    if (g.done) return;
    g.done = true;
    var shut = !cancelled && g.down && !g.side && isOpen() && shuts(off, v, g.y0);
    if (Math.abs(off) > 8) armSuppress();
    if (shut || !isOpen()) { land(false, v); return; }   /* 끄는 사이 다른 길(Esc·뒤로 가기)이 닫았으면 내려가 숨는다 */
    if (g.down && !cancelled) { land(true, v); return; }
    land(true, cancelled ? 0 : v, true);
  }
  /* 손짓 끝 — 두 프레임 뒤에 푼다(Motion 의 onEnd 는 다음 프레임 postRender 에 온다 — 0ms 타이머는 Chromium 밖 엔진에서 그보다 먼저 돌아
     끌어 닫기를 되돌렸다, #20186 머지 리뷰). 끌기가 시작됐는데 끝 소식이 없었으면 제자리로.
     움직임 줄이기면 뗀 그 자리(`up` — pointerup)에서 같은 판정으로 끝자리에 보낸다 — Motion 의 onEnd 는 다음 프레임에 와서 놓은 첫
     프레임에 시트가 아직 끈 자리였다(#20186 Task 9, 행 밀기 swipe.js 와 같은 꼴). 뒤따르는 onEnd 는 `g.done` 이라 아무것도 안 한다 */
  function afterEnd(fn){ var r = window.requestAnimationFrame; if (r) r(function(){ r(fn); }); else setTimeout(fn, 0); }
  function headDone(id, up){
    var g = hd;
    if (!g || (id !== null && id !== g.pid)) return;
    if (up && g.on && !g.done && esqFeel.still()) headLand(g, SF().get(), SF().velocity(), false);
    afterEnd(function(){
      if (g.un) g.un();
      if (hd === g) hd = null;
      if (g.on && !g.done) headLand(g, 0, 0, true);
    });
  }
  function headUnbind(){
    var g = hd; hd = null;
    if (!g) return;
    g.done = true;                       /* 풀린 묶음의 늦은 끝 소식(headDone 의 다음 틱)은 아무것도 하지 않는다 */
    if (g.un) g.un();
  }

  /* ── 롱프레스: 켜진 탭이 아니어도 그 그룹을 연다(여는 길 3) ───────────
     시간은 손맛 상수 `K.hold`(500ms, 모든 자리 한 값 — 이슈 #20186)이고 발동은 이 타이머가 한다. 누르는 동안 `esqFeel.hold`
     진행(`--hold`·`holding`)이 함께 차고, 취소하면 되감긴다. 눌러앉는 `pressing` 은 그대로다. */
  var lp = null;
  function lpStart(e, a){
    var href = a.getAttribute('href');
    if (!TEAM && (!href || href.charAt(0) !== '/')) return;
    if (TEAM && a.hasAttribute('data-views') && window.wdNavPick) return;      /* 보기를 가진 칸은 보기 고르개다(이슈 #20564, web/navviews.js) */
    lp = { a: a, pid: e.pointerId, t: setTimeout(function(){
      if (!lp) return;
      var a2 = lp.a; lp.H.end(); lp = null;
      a2.classList.remove('pressing');
      /* 손짓으로 연 것이라 뒤따르는 click 은 **이동이 아니다** — 안 삼키면
         시트를 띄운 그 손짓이 곧바로 그 탭으로 이동해 버린다. */
      armSuppress(); haptic(14);
      /* 팀: 어느 칸을 길게 눌러도 같은 메뉴 시트(결정 19) */
      if (TEAM) { openMenu(href || ''); return; }
      if (!openGroup(href)) openAll();
    }, esqFeel.K.hold), H: esqFeel.hold(a) };
    a.classList.add('pressing');
    body.classList.add('gesturing');
  }
  function lpCancel(){
    if (!lp) return;
    clearTimeout(lp.t); lp.H.cancel(); lp.a.classList.remove('pressing'); lp = null;
  }

  /* ── 당겨서 새로고침 ────────────────────────────────────────────────
     **되부르기는 되돌릴 수 없다** — 그래서 걸지 않는 자리를 먼저 센다(독립 리뷰
     I6, 실측: 드로어 스크림 위에서 120px 끌었더니 화면이 다시 떴다).
     ① 드로어·FAB 다이얼이 열려 있으면 그건 그 층을 굴리려는 손짓이다.
     ② 글을 쓰는 중이면 안 건다 — `page(refresh=)` 가 자동 갱신을 화면마다 끄고
        켜게 만든 이유(입력 중인 답이 통째로 날아간다)가 여기서도 그대로다.
     손짓의 시작점이 입력칸이면 `owned()` 가 이미 막지만, 딴 데를 눌렀다 놓은
     뒤 당기는 길이 남는다. 포커스를 떠났어도 친 글이 남은 칸(web/fresh.js 의 `dirty` — 그 파일이 자동 다시 받기를 미루는
     잣대와 같다, `[data-fresh-ignore]` 는 뺀다)이 있으면 안 건다(이슈 #20038).
     ③ 손짓이 떠 있는 층(`position:fixed` — 대화상자·옆 판·시트)이나 위로 굴려 둔 안쪽 스크롤 칸에서 시작했으면 그 층을 굴리는
     손짓이다. 맨 위인 안쪽 칸도 제 끝에서 넘침을 막아 둔 칸(`overscroll-behavior`)이면 브라우저처럼 쪽으로 넘기지 않는다.
     터치에서는 브라우저가 손짓을 가져간 뒤에도 당기기를 이어 받으므로(아래 터치 이어받기) 그 층들의 스크롤이 당기기가 된다. */
  function typed(){
    var P = window.wdFresh && window.wdFresh.pure;
    if (!P || !P.dirty) return false;
    var els = document.querySelectorAll('input, textarea, select');
    for (var i = 0; i < els.length; i++)
      if (!els[i].closest('[data-fresh-ignore]') && P.dirty(els[i])) return true;
    return false;
  }
  function blocked(){
    if (document.querySelector('#mtog:checked,#fabtog:checked')) return true;
    var a = document.activeElement;
    return !!(a && (a.isContentEditable ||
                    /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName))) || typed();
  }
  function ptrSpot(t){
    for (var el = t; el && el.nodeType === 1 && el !== document.body && el !== document.documentElement; el = el.parentNode) {
      var cs = window.getComputedStyle(el);
      if (cs.position === 'fixed') return false;
      if (/(auto|scroll)/.test(cs.overflowY) && el.scrollHeight > el.clientHeight + 1 &&
          (el.scrollTop > 0 || (cs.overscrollBehaviorY && cs.overscrollBehaviorY !== 'auto'))) return false;
    }
    return true;
  }
  /* 당겨서 새로고침 동그라미(이슈 #20186) — 문턱은 `esqFeel.K.pull`(web/feel.js, 머리에 동기로 실린다) 한 곳이고 판정은 손가락
     거리가 문턱을 「넘으면」(`ptrOver`, 종전 그대로)이다. 끄는 동안 같은 식으로 문턱 신호(`esqFeel.cross` — 진동·`.crossed`, 아이콘이
     돌기 시작한다)를 내고, 놓으면 표시 거리를 0 까지 스프링으로 되감은 뒤 inline 꼴을 지운다(`esqFeel.glide` — 움직임 줄이기·
     Motion 없음이면 바로). 되감는 도중 새 당기기가 오면 되감기를 멈추고 손가락을 따른다. */
  var pd = null, ptrEl = document.querySelector('.ptr'), ptrAt = 0, ptrBack = null;
  function ptrOver(d){ return d > esqFeel.K.pull; }
  function ptrDraw(dy){
    var k = Math.min(1, dy / esqFeel.K.pull);
    ptrEl.style.opacity = String(k);
    ptrEl.style.transform = 'translateY(' + (dy * 0.45 - 14) + 'px) scale(' +
      (0.8 + k * 0.2) + ') rotate(' + (dy * 2.2) + 'deg)';
  }
  function ptrSet(dy){
    if (!ptrEl) return;
    if (ptrBack) { ptrBack.stop(); ptrBack = null; }
    ptrAt = dy; ptrDraw(dy);
    esqFeel.cross(ptrEl, ptrOver(dy));
  }
  function ptrClear(){ ptrEl.style.opacity = ''; ptrEl.style.transform = ''; }
  function ptrReset(){
    if (!ptrEl) return;
    if (ptrBack) { ptrBack.stop(); ptrBack = null; }
    /* 표식은 조용히 뗀다 — 되넘음 진동은 손가락이 문턱 아래로 돌아올 때(ptrSet)만 */
    ptrEl.classList.remove('spin', 'crossed');
    var from = ptrAt; ptrAt = 0;
    if (!(from > 0)) { ptrClear(); return; }
    var g = ptrBack = esqFeel.glide(from, 0, ptrDraw);
    g.then(function(){ if (ptrBack === g) { ptrBack = null; ptrClear(); } });
  }
  function ptrFire(){
    if (ptrEl) {
      if (ptrBack) { ptrBack.stop(); ptrBack = null; }
      ptrAt = 0;   /* 발동한 동그라미는 제자리(10px)에 선다 — 뒤에 걷을 때(`[data-ptr-press]`) 되감지 않고 바로 지운다(종전 그대로) */
      ptrEl.classList.add('spin');
      ptrEl.style.opacity = '1';
      ptrEl.style.transform = 'translateY(10px) scale(1)';
    }
    haptic(10);
    /* 화면이 `[data-ptr-press]` 를 단 단추를 두면 다시 읽는 대신 그 단추를 누른다(저장소 화면의 「모두 점검」, 이슈 #20028) */
    var press = document.querySelector('[data-ptr-press]');
    if (press) { ptrReset(); press.click(); return; }
    /* 화면이 `[data-ptr-go]` 를 두면 그 주소로 간다(비서는 `?fresh=1` — 조각이 SWR 캐시를 건너뛰고 새로 받는다, 이슈 #2348
       판단 32). 주소는 화면이 DOM 에 둔다 — 이 스크립트는 화면 경로를 들지 않는다 */
    var go = document.querySelector('[data-ptr-go]');
    if (go && go.getAttribute('data-ptr-go')) location.href = window.__off ? window.__off(go.getAttribute('data-ptr-go')) : go.getAttribute('data-ptr-go');   /* 사외 길 탭 범위(web/scope.js) */
    else location.reload();
  }

  /* ── 시트 어디서나 좌우 쓸기 → 옆 그룹 ────────────────────────────────
     **제목만 받으면 안 된다** — 시트 높이가 그룹마다 268~543px 로 달라 제목 y 가
     363~618px 사이를 오간다(255px 차이). 연속으로 넘기려면 손가락을 그때마다
     다른 자리로 옮겨야 한다. 그래서 시트 전체가 받는다. */
  var hs = null;
  function neighbor(step, from){
    var list = barGroups().map(function(g){ return g.path; });
    if (!list.length) return null;
    var i = list.indexOf(from);
    /* 그룹 바에 없는 그룹에서는 끝에서 들어온 것으로 본다 */
    if (i < 0) return list[step > 0 ? 0 : list.length - 1];
    return list[(i + step + list.length) % list.length];
  }

  /* ── 아래로 스크롤하면 하단 띠가 접힌다 ──────────────────────────────
     이동 수단이 사라지므로 화면 맨 아래 22px 밴드가 그동안 스와이프를 받는다
     (`.edgeband` — 띠가 보일 땐 뜨지 않는다). */
  var lastY = 0;
  function onScroll(){
    if (!phone()) { body.classList.remove('navhide'); return; }
    var y = window.scrollY || document.documentElement.scrollTop || 0;
    if (y < 48 || isOpen()) { body.classList.remove('navhide'); lastY = y; return; }
    var d = y - lastY;
    if (d > 14) { body.classList.add('navhide'); lastY = y; }
    else if (d < -10) { body.classList.remove('navhide'); lastY = y; }
  }

  /* ── 배선 ───────────────────────────────────────────────────────────── */
  readMenu();
  nodrag(navEl);
  window.addEventListener('scroll', onScroll, { passive: true });

  /* 어두운 바깥 — 탭이든 쓸기든 닫는다. click 만 보면 끌기가 길 때 브라우저가
     click 을 안 내 「쓸었는데 아무 일도 안 난다」가 된다(닫는 길 7·8). */
  scrim.addEventListener('click', function(){ closeSheet(); });
  scrim.addEventListener('pointerup', function(e){ if (!sd && !held(e)) closeByUp(e); });
  /* pointerup 으로 닫으면 막이 그 자리에서 비켜(pointer-events 해제) 뒤따르는 같은 손가락의 click 이 **막 밑 요소**에
     떨어진다 — 머지 큐 줄 위를 탭해 닫으면 다른 줄 시트가 열리고 칩 근처면 그 화면으로 넘어갔다(이슈 #2418).
     그 손가락의 click 하나만 짧게 삼킨다. 다른 손가락(pointerId 가 다르다)의 탭은 그대로 둔다 — `armSuppress` 처럼
     아무 click 이나 먹으면 닫자마자 다시 누른 탭이 사라진다. 긴 쓸기 뒤처럼 click 이 안 오면 시한(400ms)이 푼다. */
  var eatClick = null;
  function closeByUp(e){
    closeSheet();
    eatClick = { pid: e && e.pointerId != null ? e.pointerId : null, t: Date.now() };
  }
  function eaten(e){
    if (!eatClick) return false;
    if (Date.now() - eatClick.t > 400) { eatClick = null; return false; }
    if (eatClick.pid !== null && e.pointerId != null && e.pointerId !== eatClick.pid) return false;
    eatClick = null; return true;
  }
  /* 길게 누르기로 연 상세 시트 — 그 손가락의 떼기는 닫기가 아니다(esqSheet.open 의 hold) */
  function held(e){ return hold !== null && e && e.pointerId === hold; }

  /* 한 벌의 pointermove/up 이 시트 드래그를 본다. 문턱(6px)을 넘기 전에는
     아무것도 시작하지 않는다 — 바로 시작하면 탭 한 번에도 시트가 딸려 나온다. */
  var pend = null;

  /* 머리 끌기 묶기 — 잡기 단계라 그 누름이 머리 요소에 닿기 전에 묶인다(그래야 Motion 이 이 누름부터 받는다) */
  document.addEventListener('pointerdown', function(e){
    if (!usable(e) || !isOpen()) return;
    var head = e.target.closest(HEAD);
    if (head && sheet.contains(head)) headBind(e, head);
  }, true);

  document.addEventListener('pointerdown', function(e){
    if (!usable(e)) return;
    var tab = !isOpen() && e.target.closest(TEAM ? 'body > nav a[href],body > nav .nmenu' : 'body > nav a[href]');
    if (tab) lpStart(e, tab);
    if (isOpen() && e.target.closest('.sheetscrim')) {
      pend = { kind: 'scrim', x0: e.clientX, y0: e.clientY, pid: e.pointerId };
      return;
    }
    if (isOpen() && e.target.closest('.sheet')) {
      /* 시트 위에서는 방향이 정해질 때까지 판단을 미룬다 — 세로 아래면 닫기,
         그냥 세로면 브라우저 스크롤. 손잡이·머리·그룹 바에서 시작했으면
         스크롤 위치와 무관하게 닫기로 본다(스크롤하지 않는 크롬이다). */
      pend = { kind: 'sheet', x0: e.clientX, y0: e.clientY, pid: e.pointerId,
               head: !!e.target.closest(HEAD),
               /* 빠른 이동 줄은 **가로로 스크롤되는 줄**이다 — 여기서 시작한
                  가로 손짓을 그룹 넘기기로 가로채면 그 줄을 못 훑는다. */
               hscroll: !!e.target.closest('.srec'),
               /* 내 메뉴 시트는 시트가 아니라 위쪽 칸이 구른다 — 그 칸이 맨 위일 때만 아래 끌기가 닫기다 */
               box: e.target.closest('.smstage') };
      return;
    }
    if (isOpen()) return;
    if (e.target.closest('body > nav, .edgeband')) {
      pend = { kind: 'open', x0: e.clientX, y0: e.clientY, pid: e.pointerId,
               band: !!e.target.closest('.edgeband') };
    } else if (!blocked() && !document.querySelector('[data-no-ptr]') &&
               (window.scrollY || document.documentElement.scrollTop || 0) <= 0 && ptrSpot(e.target)) {
      /* `data-no-ptr`(대화 면, 이슈 #2245)은 문서가 늘 맨 위라 흐름을 위로
         굴리는 손짓마다 당기기가 걸린다 — 그 화면은 당기기를 아예 끈다. */
      pend = { kind: 'ptr', x0: e.clientX, y0: e.clientY, pid: e.pointerId, touch: e.pointerType === 'touch' };
    }
  }, { passive: true });

  /* 당기기 한 걸음 — 포인터(마우스·펜, 터치는 브라우저가 가져가기 전까지)와 터치 이어받기가 같이 부른다. 같은 움직임을 둘이 함께
     넘겨도 결과가 같다(거리만 다시 적는다). 쪽이 굴러 내려갔으면(위로 되민 손가락이 쪽을 굴렸다) 그 손짓은 스크롤이다. */
  function ptrTrack(x, y){
    if (pd) {
      var pdy = y - pd.y0;
      if (pdy <= 0 || (window.scrollY || document.documentElement.scrollTop || 0) > 0) { ptrReset(); pd = null; return; }
      ptrSet(pdy); pd.d = pdy;
      return;
    }
    if (!pend || pend.kind !== 'ptr') return;
    var dy = y - pend.y0, dx = x - pend.x0;
    if (Math.abs(dx) < 6 && Math.abs(dy) < 6) return;
    if (dy > 0 && Math.abs(dy) > Math.abs(dx)) {
      pd = { pid: pend.pid, y0: pend.y0, d: dy, touch: pend.touch }; pend = null;
      body.classList.add('gesturing'); ptrSet(dy); return;
    }
    pend = null;
  }

  window.addEventListener('pointermove', function(e){
    if (sd) { sdMove(e); return; }
    if (pd && e.pointerId === pd.pid) {
      ptrTrack(e.clientX, e.clientY);
      if (pd && e.cancelable) e.preventDefault();
      return;
    }
    if (hs && e.pointerId === hs.pid) { hs.x = e.clientX; return; }
    if (!pend || e.pointerId !== pend.pid) return;
    if (window.wdNavPick && wdNavPick.isOpen()) { pend = null; return; }      /* 고르개가 떴다 — 그 뒤의 끌기는 줄을 고르는 손짓이다 */
    var dy = e.clientY - pend.y0, dx = e.clientX - pend.x0;
    /* 길게 누르는 중이면 시트 끌기는 길게 누르기가 취소되는 거리(K.slop 초과)에서야 시작한다 — 6px 에 시작하면 8px 안에서 멈춘 손가락이 시트와 고르개를 함께 띄운다 */
    var held = pend.kind === 'open' && window.wdNavPick && wdNavPick.holding(), near = held ? esqFeel.K.slop : 6;
    if (held ? Math.abs(dx) <= near && Math.abs(dy) <= near : Math.abs(dx) < near && Math.abs(dy) < near) return;
    if (pend.kind === 'scrim') return;   /* 방향과 무관하게 pointerup 에서 닫는다 */
    if (pend.kind === 'sheet') {
      /* 가로가 세로보다 뚜렷하게 클 때만 넘기기로 본다 — 1.4배는 비스듬한
         스크롤을 넘기기로 오인하지 않을 만큼의 여유다. 「전 화면」시트
         (peek 없음)에서는 안 넘긴다: 옆 그룹이라는 개념이 없다. */
      if ((peek || (det && det.onSide)) && !pend.hscroll &&
          Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(dy) * 1.4) {
        if (pend.head && hd) hd.side = true;   /* 머리 끌기는 놓으면 제자리 — 닫기 판정을 하지 않는다 */
        hs = { x0: pend.x0, x: e.clientX, pid: pend.pid };
        body.classList.add('gesturing'); pend = null; return;
      }
      /* 상세 시트 58% → 위로 `K.full`(24px) 넘게 끌면 바로 92%(스크롤하지 않는 머리에서, 또는 맨 위까지 올라간 본문에서) —
         높이 바뀜만 스프링이다(`reshape`) */
      if (det && dy < 0 && Math.abs(dy) > Math.abs(dx) && (pend.head || sheet.scrollTop <= 0) &&
          !sheet.classList.contains('full')) {
        if (dy < -esqFeel.K.full) { reshape(function(){ sheet.classList.add('full'); }); haptic(6); armSuppress(); pend = null; grew = true; }
        return;
      }
      if (dy > 0 && Math.abs(dy) > Math.abs(dx) &&
          (pend.head || (pend.box || sheet).scrollTop <= 0)) {
        /* 머리에서 시작한 아래 끌기는 머리에 묶인 `esqFeel.drag` 가 따라가고 놓은 속도로 판정한다 — 여기서는 방향만 적는다 */
        if (pend.head && hd) { hd.down = true; pend = null; return; }
        if (sdStart(pend.y0, pend.pid, 'close')) { pend = null; sdMove(e); return; }
      }
      /* 세로로 확실히 흐르면 손을 뗀다 — 그 뒤는 브라우저 스크롤 몫이다 */
      if (Math.abs(dy) > 20 && Math.abs(dy) > Math.abs(dx)) pend = null;
      return;
    }
    if (pend.kind === 'open' && dy < 0 && Math.abs(dy) > Math.abs(dx)) {
      lpCancel();
      if (sdStart(pend.y0, pend.pid, 'open')) { pend = null; sdMove(e); return; }
    } else if (pend.kind === 'ptr') {
      lpCancel(); ptrTrack(e.clientX, e.clientY); return;
    }
    lpCancel(); pend = null;
  }, { passive: false });

  /* ── 터치 이어받기(이슈 #20038) ──────────────────────────────────────
     맨 위에서 아래로 끄는 손가락은 브라우저가 스크롤로 가져가 pointercancel 이 오고 pointer 쪽은 거기서 끊긴다 — 그래서 폰에서는
     어느 화면도 당겨지지 않았다(CDP 터치 실측, 이슈 #20028·#20038. 마우스로 재는 하네스는 이 끊김을 못 본다). touchmove 는 그 뒤에도
     오므로 당기기 대기(`pend`)나 당기는 중(`pd`)이 터치면 cancel 이 그것을 남기고 여기서 이어 받는다. 처리기는 passive 다 — 막지
     않으니 스크롤이 이 처리기를 기다리지 않고, 쪽이 맨 위라 브라우저가 가져간 손짓은 굴릴 것이 없다(body 의 넘침 막이가 기본
     당겨서 새로고침도 끈다). 같은 길로 받던 「지금」 화면(web/next.js `plStart`)은 걷었다(#20145 판 2). */
  function ptrTouch(){ return (pd && pd.touch) || (pend && pend.kind === 'ptr' && pend.touch); }
  function ptrDrop(){
    if (pd) ptrReset();
    if (pd && pd.touch) pd = null;
    if (pend && pend.kind === 'ptr' && pend.touch) pend = null;
    if (!sd && !pd && !hs && !lp) body.classList.remove('gesturing');
  }
  document.addEventListener('touchmove', function(e){
    if (!ptrTouch()) return;
    /* 둘째 손가락이 닿았으면 확대다 — 당기기를 놓는다 */
    if (e.touches.length !== 1) { ptrDrop(); return; }
    ptrTrack(e.touches[0].clientX, e.touches[0].clientY);
  }, { passive: true });
  document.addEventListener('touchend', function(e){
    if (!ptrTouch() || e.touches.length) return;
    /* 스크롤 중의 touchmove 는 브라우저가 띄엄띄엄 보낸다 — 손을 뗀 자리로 마지막 거리를 다시 잰다 */
    var c = e.changedTouches && e.changedTouches[0];
    if (c) ptrTrack(c.clientX, c.clientY);
    if (pd && pd.touch) { if (ptrOver(pd.d)) ptrFire(); else ptrReset(); pd = null; }
    ptrDrop();
  }, { passive: true });
  /* touchcancel 은 시스템이 손짓을 빼앗은 것이다(알림 창 등) — 판정하지 않고 걷는다 */
  document.addEventListener('touchcancel', function(){ if (ptrTouch()) ptrDrop(); }, { passive: true });

  /* ── 본문 손가락 지키기(이슈 #20688) ─────────────────────────────────
     시트 본문은 `touch-action:pan-y` 라 세로로 끄는 손가락을 브라우저가 스크롤로 가져가고 pointercancel 이 온다 — 맨 위에서 아래로 끌어
     닫기와 위로 끌어 92% 로 키우기가 위 pointermove 에서 시작돼도 진짜 터치에서는 곧바로 되돌아갔다(마우스는 이 끊김이 없다).
     `pull` 로 연 시트는 그 두 손짓일 때만 touchmove 를 막아 손가락을 지킨다. 그 밖(굴려 둔 본문, 92% 에서 위로, 가로, 두 손가락)은 막지
     않아 브라우저가 굴린다. 막으려면 passive 가 아니어야 하고 그런 듣개는 스크롤을 기다리게 하니, `pull` 시트가 열린 동안만 건다. */
  var grew = false;                      /* 이 손가락이 시트를 키웠다 — 뗄 때까지 본문을 굴리지 않는다 */
  var pulling = false;                   /* 듣개를 걸어 두었나 */
  function pullStart(){ grew = false; }
  function pullMove(e){
    if (!e.cancelable || e.touches.length !== 1) return;
    if (grew || (sd && sd.kind === 'close')) { e.preventDefault(); return; }
    if (!pend || pend.kind !== 'sheet' || sheet.scrollTop > 0) return;
    var dy = e.touches[0].clientY - pend.y0, dx = e.touches[0].clientX - pend.x0;
    if (Math.abs(dy) > Math.abs(dx) && (dy > 0 || !sheet.classList.contains('full'))) e.preventDefault();
  }
  function pullBind(on){
    grew = false;
    if (on === pulling) return;          /* `pull` 없는 시트에는 아무것도 걸거나 떼지 않는다 */
    pulling = on;
    var f = on ? 'addEventListener' : 'removeEventListener';
    sheet[f]('touchstart', pullStart, { passive: true });
    sheet[f]('touchmove', pullMove, { passive: false });
  }

  /* 상태마다 **자기 pointerId 만** 본다(독립 리뷰 I4). 이 저장소의 다른 드래그
     층 넷이 전부 `if(!g||e.pointerId!==g.pid)return` 으로 시작하는 것과 같은
     계약이다 — 엄지로 시트를 끄는 중에 다른 손가락이 화면을 톡 치면, 그 손가락의
     pointerup 이 반쯤 끌린 시트를 대신 확정하고 엄지의 남은 이동은 갈 곳을 잃는다.
     `id === null` 은 호출자가 이벤트 없이 부른 경우(전체 초기화)다. */
  function mine(state, id){ return state && (id === null || id === state.pid); }

  /* 밴드는 손짓을 받으려고 본문 위에 떠 있다 — 손짓이 안 된 누름은 밑에 있는
     것에게 그대로 넘긴다(독립 리뷰 I7). `touch-action:none` 을 걸려면 요소가
     hit-test 대상이어야 해서 `pointer-events:none` 으로는 못 비킨다. */
  function passThrough(x, y){
    if (!band) return;
    var keep = band.style.pointerEvents;
    band.style.pointerEvents = 'none';
    var el = document.elementFromPoint(x, y);
    band.style.pointerEvents = keep;
    if (el && el !== band && el.click) el.click();
  }

  function endAll(e){
    var id = e ? e.pointerId : null;
    if (mine(lp, id)) lpCancel();
    headDone(id, true);
    if (mine(sd, id)) sdEnd();
    else if (!sd && mine(pend, id) && pend.kind === 'scrim') closeByUp(e);
    else if (!sd && mine(pend, id) && pend.kind === 'open' && pend.band && e &&
             Math.abs(e.clientX - pend.x0) < 8 && Math.abs(e.clientY - pend.y0) < 8) {
      passThrough(e.clientX, e.clientY);
    }
    if (mine(pd, id)) { if (ptrOver(pd.d)) ptrFire(); else ptrReset(); pd = null; }
    if (hold !== null && e && e.pointerId === hold) { hold = null; armSuppress(); }
    if (mine(hs, id) && det) {
      /* 상세 시트 안 좌우 넘김 — 문턱은 시트 폭 30%. 왼쪽으로 끌면 다음(+1), 오른쪽이면 앞(-1) */
      var ddx = hs.x - hs.x0;
      if (Math.abs(ddx) > sheet.offsetWidth*0.3 && det.onSide) { det.onSide(ddx < 0 ? 1 : -1); haptic(6); armSuppress(); }
      hs = null;
    }
    if (mine(hs, id)) {
      var hdx = hs.x - hs.x0;
      if (Math.abs(hdx) > 50) {
        var np = neighbor(hdx < 0 ? 1 : -1, peek);
        /* **화면은 안 옮긴다** — 시트가 보여 주는 그룹만 바뀐다. 같이 옮기면
           하단 탭의 켜진 칸이 실제 화면과 어긋나 표식이 거짓말을 한다. */
        if (np) { swapSheet(groupHtml(np), np); haptic(6); armSuppress(); }
      }
      hs = null;
    }
    if (mine(pend, id)) pend = null;
    if (!sd && !pd && !hs && !lp) body.classList.remove('gesturing');
  }
  /* pointercancel 은 **손짓을 끝낸 게 아니라 빼앗긴 것**이다(이슈 #149 의 같은
     자리) — 그 자리에서 열림/닫힘을 판정하면, 브라우저가 가져간 손짓이 화면을
     바꾼다. 손을 떼기 전 상태로 되돌린다: 열던 중이면 닫힘, 닫던 중이면 열림. */
  function cancel(e){
    var id = e ? e.pointerId : null;
    if (mine(lp, id)) lpCancel();
    headDone(id);
    if (mine(sd, id)) {
      var kind = sd.kind;
      sd = null;
      land(kind !== 'open', 0, true);
    }
    /* 터치 당기기는 빼앗긴 게 아니라 터치 이어받기로 넘어간다(이슈 #20038) — 이벤트 없는 전체 초기화(`id === null`)만 걷는다 */
    var keep = id !== null && ptrTouch();
    if (mine(pd, id) && !keep) { ptrReset(); pd = null; }
    if (mine(hs, id)) hs = null;
    if (mine(pend, id) && !keep) pend = null;
    if (hold !== null && (id === null || id === hold)) hold = null;
    if (!sd && !pd && !hs && !lp) body.classList.remove('gesturing');
  }
  window.addEventListener('pointerup', endAll);
  window.addEventListener('pointercancel', cancel);
  /* 상세 시트의 Esc — 메뉴 시트에는 걸지 않는다(종전 그대로). 시트 안에서 먼저 먹은 Esc(`defaultPrevented` — 글이 든 거르기
     칸의 지우기, 이슈 #20007 판 3 판단 31)는 그쪽 몫이라 닫지 않는다 */
  /* 내 메뉴 시트 탭 줄 — 좌우 화살표로 탭을 옮긴다(탭 줄은 Tab 한 번으로 지난다) */
  document.addEventListener('keydown', function(e){
    var b = e.target && e.target.closest && e.target.closest('.sheet [data-smtab]'), d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
    if (!b || !d || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    var all = Array.prototype.slice.call(sheet.querySelectorAll('[data-smtab]')), n = all[(all.indexOf(b) + d + all.length) % all.length];
    e.preventDefault(); e.stopPropagation();
    stageTo(n.getAttribute('data-smtab')); n.focus({ preventScroll: true });
  });
  document.addEventListener('keydown', function(e){
    if(!det)return;
    if (e.key==='Escape' && !e.defaultPrevented && isOpen()) {
      e.preventDefault(); closeSheet();
      if (window._kb0) window._kb0.giveBack(sheet, detFrom, null);   /* 닫은 뒤 포커스 — 연 자리로(이슈 #20292) */
    }
  });
  /* owned — 남의 끌기 자리(OWNED). 화면 넘기기(web/swipe.js)도 거기서는 시작하지 않는다.
     menu·here — 폰 단계 껍데기(web/stage.js, 이슈 #20200 판 2)가 하단 「메뉴」와 켜진 탭 다시 누름을 맨 칸 문서에 시킨다 */
  window.esqSheet={reread:readMenu,remenu:remenu,open:openDetail,swap:swapDetail,step:stepIn,close:closeSheet,isOpen:isOpen,owned:owned,menu:openMenu,here:openHere};

  /* ── I5: bfcache 로 돌아오면 메뉴가 열린 채로 온다 ─────────────────────
     시트 항목은 전부 `<a href>` 라 정상 흐름이 「열기 → 항목 탭 → 이동」이고 그
     다음 동작이 뒤로가기다 — 그 시점 이전 페이지는 `.sheet.on` 인 채로 캐시에
     들어갔다 나온다. 이 파일이 드로어에서 이미 한 번 맞은 사고다(`page()` 의
     `autocomplete=off` 주석: "Firefox 가 뒤로가기에서 폼 상태를 복원해 드로어가
     열린 채로 온다"). 손짓 상태도 함께 턴다 — 캐시에 들어간 시점의 `sd`·`pend`
     가 살아 있으면 첫 손짓이 반쯤 끌린 상태에서 시작한다. */
  window.addEventListener('pageshow', function(e){
    if (!e.persisted) return;
    cancel(null);
    headUnbind();
    closeSheet();
    /* 캐시에 들어간 순간 돌던 스프링·높이 바뀜도 턴다 — 닫힌 시트는 바로 숨는다 */
    spr = null; SF().stop(); unpin(true); unsize();
    sheet.classList.remove('crossed');
    sheet.style.height = ''; sheet.classList.remove('resizing');
    body.classList.remove('gesturing', 'navhide');
    suppressClick = false; eatClick = null; lastY = 0;
  });

  /* click 은 **캡처**로 받는다 — 다른 층(FAB·팝오버)이 먼저 보기 전에 억제
     플래그를 풀어야 하고, 켜진 탭 재탭은 링크 이동보다 먼저 가로채야 한다. */
  document.addEventListener('click', function(e){
    if (eaten(e)) { e.preventDefault(); e.stopPropagation(); return; }
    if (suppressClick) {
      suppressClick = false;
      e.preventDefault(); e.stopPropagation(); return;
    }
    if (!phone() || !e.target.closest) return;
    var t = e.target;
    if (isOpen()) {
      if (t.closest('.sheet .sclose') || t.closest('.sheet [data-close]')) {
        e.preventDefault(); closeSheet(); return;
      }
      var pk = t.closest('.sheet [data-peek]');
      if (pk) {
        e.preventDefault();
        var np = pk.getAttribute('data-peek');
        /* 켜진 칸을 다시 누르면 닫는다 — 시트를 여는 손짓(켜진 하단 탭 재탭)과
           같은 관용구를, 시트가 그 탭을 덮은 자리에서 그대로 잇는다(닫는 길 5). */
        if (np === peek) { closeSheet(); return; }
        swapSheet(groupHtml(np), np); haptic(6);
        return;
      }
      if (t.closest('.sheet [data-all]')) { e.preventDefault(); openAll(); return; }
      var st = t.closest('.sheet [data-smtab]');
      if (st) { e.preventDefault(); if (st.getAttribute('data-smtab') !== smTab) { stageTo(st.getAttribute('data-smtab')); haptic(6); } return; }
      var tm = t.closest('.sheet [data-talk-more]');
      if (tm) { e.preventDefault(); talkToggle(tm); return; }
      return;
    }
    if (TEAM) {
      /* 팀: 켜진 첫 단계 칸을 다시 누르면 가로채지 않는다 — 보통 링크로 그 주소에 간다(결정 19, 이슈 상세에서
         「이슈」를 누르면 이슈 목록). 「메뉴」 칸은 켜졌든 아니든 메뉴 시트다(label 이 드로어를 여는 것을 막는다). */
      if (t.closest('body > nav .nmenu') && openMenu()) { e.preventDefault(); haptic(8); }
      return;
    }
    var tab = t.closest('body > nav a[href]');
    if (tab && tab.classList.contains('on')) {
      /* 켜진 탭 재탭 → 그 그룹 시트(여는 길 1). 이동이 아니라 메뉴다. */
      if (openHere()) { e.preventDefault(); haptic(8); }
    }
  }, true);
})();

/* 서브탭 한 줄의 지금 칸을 처음부터 보이게 넘겨 둔다(이슈 #2308 판단 15) — 폰은 서브탭이 가로로 넘기는 밑줄 탭 한 줄이라
   (web/shell.css), 줄 끝 쪽 화면(최근 처리·할 일)에 들어오면 지금 칸이 화면 밖에 있었다. 줄이 넘치지 않거나 지금 칸이
   이미 다 보이면 손대지 않는다. 시트와 같은 파일에 두는 것은 둘 다 크롬이 선 화면에만 실리는 폰 이동 부품이라서다. */
(function(){
  var row = document.querySelector('body > .top + .chips');
  var on = row && row.querySelector('.chip.on');
  if (!on || row.scrollWidth <= row.clientWidth + 1) return;
  var r = row.getBoundingClientRect(), c = on.getBoundingClientRect();
  if (c.left >= r.left && c.right <= r.right) return;
  row.scrollLeft += (c.left - r.left) - (r.width - c.width) / 2;
})();
