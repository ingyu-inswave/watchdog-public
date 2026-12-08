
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
     다섯째부터의 고른 칸은 바닥 「내 메뉴」 절(다섯째~여덟째)과 맨 위 「내 메뉴 — 아홉째부터」 절에 서고, 묶음 절 위에
     「도구 모두」 머리가 선다(판단 28·51·53). 고른 칸의 차례와 끝 줄 주소는 드로어에서 읽는다 — 목록을 여기 적지 않는다. */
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
     ligature 이름(`label`·`event` …)이 라벨 앞에 붙어 나온다. */
  function labelOf(el){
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
  /* EXT: 드로어 「바로가기」 절의 바깥 링크(`target=_blank` — 사이트 `[[links]]`·플러그인 링크·code-server `/o`). 화면 목록이
     아니라 시트의 「바로가기」 절에만 선다(이슈 #2308 — 폰은 햄버거를 걷어 드로어로 가는 길이 없다). */
  var GROUPS = [], LOOSE = [], INDEX = {}, FIRST = {}, EXT = [];
  function extRec(el){
    if (el.target !== '_blank') return false;
    EXT.push({ href: el.getAttribute('href') || '', label: labelOf(el) });
    return true;
  }
  function readMenu(){
    var byPath = {};
    GROUPS = []; LOOSE = []; INDEX = {}; EXT = [];
    if (TEAM) { readTeamMenu(); return; }
    Array.prototype.forEach.call(navEl.querySelectorAll('a[href]'), function(a){
      var href = a.getAttribute('href') || '';
      if (href.charAt(0) !== '/') return;
      var g = { path: href, label: labelOf(a), icon: iconOf(a), items: [] };
      GROUPS.push(g); byPath[href] = g;
    });
    var cur = null;
    Array.prototype.forEach.call(drawer.children, function(el){
      if (el.classList && el.classList.contains('dsect')) {
        /* `data-g` 없는 절(바로가기)은 그룹이 아니다 — 그 아래 항목은 콘솔 밖 외부 URL 이라
           그룹 칸으로 실으면 안 된다(시트 「바로가기」 절 `EXT` 가 새 탭 링크로 따로 싣는다). */
        cur = byPath[el.getAttribute('data-g') || ''] || null;
        return;
      }
      if (el.tagName !== 'A' || !el.classList.contains('ditem')) return;
      if (extRec(el)) return;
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
     바깥 바로가기(`target=_blank`)는 묶음 칸이 아니라 시트 「바로가기」 절(`EXT`)에 새 탭 링크로 선다 — 개인 시트와 같다.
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
      if (el.classList && el.classList.contains('dsect')) {
        var gp = el.getAttribute('data-g') || '';
        cur = gp ? { path: gp, label: labelOf(el), icon: '', items: [] } : null;
        if (cur) GROUPS.push(cur);
        return;
      }
      if (el.tagName !== 'A' || !el.classList.contains('ditem')) return;
      if (extRec(el)) return;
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
  function talkHtml(){
    if (TEAMMODE) return '';
    return '<div class="ssect">' + ic('forum') + '이어 가는 대화</div>' +
      '<div class="stalk" data-talktop>' + (talkCached() || talkAll()) + '</div>';
  }
  function talkPut(my, html){
    if (my !== talkSeq || !isOpen()) return;
    var box = sheet.querySelector('[data-talktop]');
    if (box) { box.innerHTML = html; nodrag(box); }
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
    if (!EXT.length) return '';
    return '<div class="ssect">' + (head ? ic('arrow_right_alt') : '') + '바로가기</div>' +
      '<div class="slist">' + EXT.map(function(c){
        return '<a class="sli" href="' + esc(c.href) + '" target="_blank" rel="noopener">' +
          esc(c.label) + '</a>'; }).join('') + '</div>';
  }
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
          '</a>'; }).join('') + '</div>' +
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
            '<span>' + esc(it.label) + '</span></a>'; }).join('') + '</div>';
    });
    /* 전 화면은 그룹 바 자리가 비므로 그 자리에 닫기 바를 세운다 — 바닥은
       내용 높이와 무관하게 늘 같은 자리라 엄지가 외운 곳이 안 바뀐다. */
    return out + extHtml(true) + meHtml() + '<div class="sgbar"><button class="gb" type="button" ' +
      'data-close="1">' + ic('clear') + '닫기</button></div>';
  }

  /* 팀 메뉴 시트(결정 20·28·51) — 머리 「메뉴」, 「최근」 줄(이슈 #2308 — 머리 바로 아래로 올렸다), 빠른 이동(맡길 거리·검색,
     머리 아이콘 없음), 네 묶음을 한 장에(묶음 머리는 글자만), 「바로가기」 절과 아이디 · 로그아웃 줄(이슈 #2308 리뷰 —
     드로어에만 있던 둘), 바닥은 닫기 줄. 「전 화면」 단추·묶음 바·좌우 쓸기는 없다 — 이 시트가 곧 전 화면이다. */
  function menuHtml(){
    var here = curPath();
    /* mine: 하단 탭에 안 선 고른 칸 — 앞 넷은 바닥 「내 메뉴」 절, 그 뒤(아홉째부터)는 머리 바로 아래 절(판단 51) */
    var rest = MINE ? PICKS.filter(function(c){ return !FIRST[c.path]; }) : [];
    var foot = rest.slice(0, 4), top = rest.slice(4);
    var out = headHtml('menu', '메뉴', null) + recentHtml() + talkHtml() +
      (top.length ? '<div class="ssect">내 메뉴 — 아홉째부터</div>' + mineGrid(top, here) : '') +
      '<div class="ssect">빠른 이동</div>' +
      '<div class="srec">' + LOOSE.map(function(c){
        return '<a href="' + esc(c.path) + '"' + (c.path === here ? ' class="on"' : '') + '>' +
          ic(c.icon) + esc(c.label) + '</a>'; }).join('') + '</div>';
    if (MINE) out += '<div class="ssect stools">도구 모두</div>';
    GROUPS.forEach(function(g){
      if (!g.items.length) return;
      out += '<div class="ssect">' + esc(g.label) + '</div>' +
        '<div class="sgrid">' + g.items.map(function(it){
          return '<a class="sgi' + (it.path === here ? ' on' : '') +
            '" href="' + esc(it.path) + '">' + ic(it.icon) +
            '<span>' + esc(it.label) + '</span></a>'; }).join('') + '</div>';
    });
    out += extHtml(false) + meHtml();
    if (MINE) return out + mineFoot(foot, here);
    return out + '<div class="sgbar"><button class="gb" type="button" ' +
      'data-close="1">' + ic('clear') + '닫기</button></div>';
  }
  /* mine 칸 — 묶음 절의 `sgi` 칸과 같은 꼴(켜진 칸 `on`) */
  function mineGrid(cells, here){
    return '<div class="sgrid">' + cells.map(function(it){
      return '<a class="sgi' + (it.path === here ? ' on' : '') +
        '" href="' + esc(it.path) + '">' + ic(it.icon) +
        '<span>' + esc(it.label) + '</span></a>'; }).join('') + '</div>';
  }
  /* mine 바닥(판단 51) — 「내 메뉴」 절(다섯째~여덟째, 있을 때만)과 [닫기][내 메뉴 고치기]. 시트 바닥에 붙어(team.css
     `html.mine .sheet .smfoot`) 시트를 열자마자 스크롤 없이 보인다. 단추 줄은 팀 바닥 닫기 줄과 같은 `sgbar` 라
     거기서 아래로 끌어도 닫힌다. [내 메뉴 고치기]의 주소·글·아이콘은 드로어 끝 줄(`EDIT`)에서 읽는다. */
  function mineFoot(foot, here){
    return '<div class="smfoot">' +
      (foot.length ? '<div class="ssect">내 메뉴</div>' + mineGrid(foot, here) : '') +
      '<div class="sgbar smbar"><button class="gb" type="button" data-close="1">' + ic('clear') + '닫기</button>' +
      (EDIT ? '<a class="gb' + (EDIT.path === here ? ' on' : '') + '" href="' + esc(EDIT.path) + '">' +
        ic(EDIT.icon || 'edit') + esc(EDIT.label || '내 메뉴 고치기') + '</a>' : '') +
      '</div></div>';
  }
  function openMenu(){ return openSheet(menuHtml(), null); }

  /* ── 열고 닫기 ──────────────────────────────────────────────────────── */
  var peek = null;
  /* 상세 시트(이슈 #1229 Task 4) — 「지금」·맡길 거리 행을 탭하거나 길게 누르면 같은 껍데기에 행 내용을 싣는다
     (`window.esqSheet`, 내용은 web/swipe.js 가 짓는다). 메뉴 시트와 갈리는 것은 `det` 이 있을 때만이다:
     58% 로 열리고 위로 24px 넘게 끌면 92%, 시트 안 가로 끌기가 시트 폭 30% 를 넘으면 `onSide(±1)`, 닫기 문턱은
     아래로 시트 높이 25% 또는 튕김, Esc. `det` 이 없으면(메뉴 시트) 아래 코드는 종전과 같은 길을 탄다. */
  var det = null, hold = null, rowFull = false;   /* rowFull: 92% 가 행 표식(opts.full)으로 켜졌나 — 사람이 끌어 올린 것과 가른다 */
  /* 폰 뒤로 가기 = 상세 시트 닫기(이슈 #2349 판단 86, 모든 상세 시트) — 처음 열 때 기록 칸 하나를 쌓는다(hist).
     ×·뒤 막·끌기·Esc 로 닫으면 그 칸을 걷는다(backing — 그 popstate 는 무시). 동작 때문에 닫히면('act') 동작이 화면을 떠날 수
     있어 칸을 남겨 둔다(stale) — 화면에 남았으면 다음 상세 시트가 그 칸을 다시 쓰고, 사람이 뒤로 가면 남은 칸을 걷고 마저 간다.
     메뉴 시트는 기록을 건드리지 않는다. */
  var hist = false, backing = false, stale = false;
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
    nodrag(sheet);
    if (window.wdMenuCnt) window.wdMenuCnt.paint();      /* 칸마다 내가 볼 건수(web/menucnt.js, 이슈 #20115) */
    if (html.indexOf('data-talktop') >= 0) talkLoad();
  }
  function show(){ sheet.classList.add('on'); scrim.classList.add('on'); }
  function isOpen(){ return sheet.classList.contains('on'); }
  function closeSheet(how){
    var wasDet = !!det;
    sheet.classList.remove('on'); scrim.classList.remove('on'); peek = null;
    if (wasDet && hist) {
      hist = false;
      if (how==='act') stale = true;
      else if (how!=='pop') { backing = true; try { history.back(); } catch (e) { backing = false; } }
    }
    if (det) {
      /* 상세 표식(높이)은 내려가는 움직임이 끝난 뒤 걷는다 — 바로 걷으면 내려가는 동안 높이가 툭 바뀐다 */
      var gone = det.onClose;
      det = null; hold = null;
      if (gone) gone(how);
      clearTimeout(closeSheet._t);
      closeSheet._t = setTimeout(plain, 320);
    }
  }
  function openSheet(html, g){
    if (!html) return false;
    /* 드로어·FAB 다이얼이 열린 채면 닫는다 — 셋이 겹치면 무엇을 닫는 손짓인지
       사람이 셀 수 없다. */
    var mt = document.getElementById('mtog'); if (mt) mt.checked = false;
    var ft = document.getElementById('fabtog'); if (ft) ft.checked = false;
    if (det && hist) { hist = false; stale = true; }   /* 상세 시트 위에 메뉴가 섰다 — 남은 칸은 뒤로 가기가 걷는다 */
    if (det && det.onClose) det.onClose('menu');
    det = null; hold = null;             /* 남은 상세 상태가 메뉴 시트로 새지 않게 — plain() 은 det 이 있으면 손대지 않는다 */
    plain();
    peek = g; fill(html); show(); return true;
  }
  /* esqSheet.open(html, {full, onSide, onClose, hold, label}) — hold: 시트를 연 손가락(pointerId)이 아직 눌려 있다(길게 누르기).
     그 손가락의 pointerup 이 바깥(스크림)에 떨어져도 닫지 않고, 뒤따르는 click 하나를 삼킨다. */
  function openDetail(html, opts){
    if (!html) return false;
    opts = opts || {};
    var mt = document.getElementById('mtog'); if (mt) mt.checked = false;
    var ft = document.getElementById('fabtog'); if (ft) ft.checked = false;
    clearTimeout(closeSheet._t);
    peek = null;
    det = { onSide: typeof opts.onSide === 'function' ? opts.onSide : null, onClose: typeof opts.onClose === 'function' ? opts.onClose : null };
    hold = opts.hold != null ? opts.hold : null;
    sheet.classList.add('sdet'); sheet.classList.toggle('full', !!opts.full); rowFull = !!opts.full;
    sheet.setAttribute('aria-label', opts.label || '행 자세히');
    fill(html); sheet.scrollTop = 0; show();
    if (!hist) {
      if (stale) stale = false;          /* 앞 시트가 남긴 칸 위에 있다 — 그 칸을 다시 쓴다 */
      else { try { history.pushState({esqSheet:1}, ''); } catch (e) {} }
      hist = true;
    }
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
  window.addEventListener('popstate', function(){
    if (backing) { backing = false; return; }
    if (det && isOpen()) { if (history.state && history.state.esqSheet) return; closeSheet('pop'); return; }
    if (stale && !isOpen()) { stale = false; history.back(); }
  });
  function openGroup(gpath){ return openSheet(groupHtml(gpath), gpath); }
  function openAll(){ return openSheet(allHtml(), null); }
  /* 지금 화면이 여는 시트 — 그룹이 있으면 그 그룹, 없으면 전 화면 */
  function openHere(){
    var g = curGroup();
    return g ? openGroup(g) : openAll();
  }
  /* 그룹만 갈아끼운다 — 높이 차이를 0.18s 에 태워 출렁임을 없앤다 */
  function swapSheet(html, g){
    var h0 = sheet.offsetHeight;
    sheet.style.height = h0 + 'px';
    sheet.classList.add('resizing');
    peek = g; fill(html);
    var h1 = sheet.scrollHeight;
    requestAnimationFrame(function(){ sheet.style.height = h1 + 'px'; });
    clearTimeout(swapSheet._t);
    swapSheet._t = setTimeout(function(){
      sheet.style.height = ''; sheet.classList.remove('resizing'); }, 220);
  }

  /* ── 시트를 손가락에 붙인다 ────────────────────────────────────────────
     기존 드래그(정렬 손잡이·달력·간트)가 잡은 자리에서 시작하면
     즉시 포기한다 — 겹쳐 잡으면 그쪽 계약이 깨진다. 두 손가락·보조 버튼도
     브라우저 몫으로 남긴다. */
  var OWNED = '.drag-h,[data-drag],[data-duedrag],.gmark,[data-slot],' +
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
  function sheetSet(off){        /* off: 0 = 완전히 열림, h = 완전히 닫힘 */
    var h = sheet.offsetHeight || 1;
    var r = Math.max(0, Math.min(h, off));
    sheet.style.transform = 'translateY(' + r + 'px)';
    scrim.style.opacity = String(1 - r / h);
  }
  function sheetRelease(){
    sheet.style.transform = ''; scrim.style.opacity = '';
    sheet.classList.remove('dragging'); scrim.classList.remove('dragging');
  }
  function sdStart(y0, pid, kind){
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
      sheet.classList.add('dragging'); scrim.classList.add('dragging');
      show();
      sheetSet(sheet.offsetHeight);
    } else {
      if (!isOpen()) return false;
      sheet.classList.add('dragging'); scrim.classList.add('dragging');
    }
    sd = { kind: kind, y0: y0, y: y0, pid: pid, t0: Date.now() };
    body.classList.add('gesturing');
    return true;
  }
  function sdMove(e){
    if (!sd || e.pointerId !== sd.pid) return;
    sd.y = e.clientY;
    var h = sheet.offsetHeight || 1;
    var dy = sd.y - sd.y0;
    sheetSet(sd.kind === 'open' ? h + dy : dy);
    if (e.cancelable) e.preventDefault();
  }
  function sdEnd(){
    if (!sd) return;
    var h = sheet.offsetHeight || 1;
    var dy = sd.y - sd.y0;
    var dt = Math.max(1, Date.now() - sd.t0);
    var v = dy / dt;                      /* px/ms — 아래로가 양수 */
    var off = sd.kind === 'open' ? h + dy : dy;
    var open;
    if (sd.kind === 'close') {
      /* 닫기 문턱은 시트 높이가 아니라 **손가락이 아래로 갈 수 있는 거리**로
         잰다. 「높이의 절반」으로 재면 523px 짜리 작업 시트는 262px 을 끌어야
         하는데, 엄지가 닿는 바닥 그룹 바(y=811)에서 시작하면 화면 끝까지
         41px 뿐이라 **물리적으로 못 닫는다**(시안 실측: 40px 끌기 실패).
         시작점이 아래일수록 문턱이 낮아져야 한다. */
      var room = window.innerHeight - sd.y0;
      var need = Math.max(26, Math.min(64, room * 0.45));
      open = !(dy > need || v > 0.28);
      /* 상세 시트는 손맛 값 표(web/swipe.js `T`)대로 — 아래로 시트 높이 25% 또는 튕김(120px/s 이고 60px 이상) */
      if (det) open = !(dy > h*0.25 || (v * 1000 >= feel().flingV && dy >= feel().flingMin));
    } else {
      /* 던지면(속도) 거리와 무관하게 그 방향으로 끝낸다 — 짧게 튕기는 손짓이
         거리 문턱에 걸려 되돌아가면 「반응이 없다」로 읽힌다. */
      open = (v < -0.45) ? true : (v > 0.45) ? false : (off < h * 0.5);
    }
    var moved = Math.abs(dy) > 8;
    sheetRelease();
    if (open) { show(); haptic(8); } else { closeSheet(); }
    /* 끌기가 길면 브라우저가 click 을 안 내지만, 짧게 끌다 만 손짓은 **링크
       위에서 click 을 낸다** — 그대로 두면 시트를 닫으려다 그 링크로 간다. */
    if (moved) armSuppress();
    sd = null;
  }

  /* ── 롱프레스: 켜진 탭이 아니어도 그 그룹을 연다(여는 길 3) ─────────── */
  var lp = null;
  function lpStart(e, a){
    var href = a.getAttribute('href');
    if (!TEAM && (!href || href.charAt(0) !== '/')) return;
    lp = { a: a, pid: e.pointerId, t: setTimeout(function(){
      if (!lp) return;
      var a2 = lp.a; lp = null;
      a2.classList.remove('pressing');
      /* 손짓으로 연 것이라 뒤따르는 click 은 **이동이 아니다** — 안 삼키면
         시트를 띄운 그 손짓이 곧바로 그 탭으로 이동해 버린다. */
      armSuppress(); haptic(14);
      /* 팀: 어느 칸을 길게 눌러도 같은 메뉴 시트(결정 19) */
      if (TEAM) { openMenu(); return; }
      if (!openGroup(href)) openAll();
    }, 430) };
    a.classList.add('pressing');
    body.classList.add('gesturing');
  }
  function lpCancel(){
    if (!lp) return;
    clearTimeout(lp.t); lp.a.classList.remove('pressing'); lp = null;
  }

  /* ── 당겨서 새로고침 ────────────────────────────────────────────────
     **되부르기는 되돌릴 수 없다** — 그래서 걸지 않는 자리를 먼저 센다(독립 리뷰
     I6, 실측: 드로어 스크림 위에서 120px 끌었더니 화면이 다시 떴다).
     ① 드로어·FAB 다이얼이 열려 있으면 그건 그 층을 굴리려는 손짓이다.
     ② 글을 쓰는 중이면 안 건다 — `page(refresh=)` 가 자동 갱신을 화면마다 끄고
        켜게 만든 이유(입력 중인 답이 통째로 날아간다)가 여기서도 그대로다.
     손짓의 시작점이 입력칸이면 `owned()` 가 이미 막지만, 딴 데를 눌렀다 놓은
     뒤 당기는 길이 남는다. */
  function blocked(){
    if (document.querySelector('#mtog:checked,#fabtog:checked')) return true;
    var a = document.activeElement;
    return !!(a && (a.isContentEditable ||
                    /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)));
  }
  var pd = null, ptrEl = document.querySelector('.ptr');
  function ptrSet(dy){
    if (!ptrEl) return;
    var k = Math.min(1, dy / 80);
    ptrEl.style.opacity = String(k);
    ptrEl.style.transform = 'translateY(' + (dy * 0.45 - 14) + 'px) scale(' +
      (0.8 + k * 0.2) + ') rotate(' + (dy * 2.2) + 'deg)';
  }
  function ptrReset(){
    if (!ptrEl) return;
    ptrEl.style.opacity = ''; ptrEl.style.transform = '';
    ptrEl.classList.remove('spin');
  }
  function ptrFire(){
    if (ptrEl) {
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
    if (go && go.getAttribute('data-ptr-go')) location.href = go.getAttribute('data-ptr-go');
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
               head: !!e.target.closest('.shandle,.shead,.sgbar'),
               /* 빠른 이동 줄은 **가로로 스크롤되는 줄**이다 — 여기서 시작한
                  가로 손짓을 그룹 넘기기로 가로채면 그 줄을 못 훑는다. */
               hscroll: !!e.target.closest('.srec') };
      return;
    }
    if (isOpen()) return;
    if (e.target.closest('body > nav, .edgeband')) {
      pend = { kind: 'open', x0: e.clientX, y0: e.clientY, pid: e.pointerId,
               band: !!e.target.closest('.edgeband') };
    } else if (!blocked() && !document.querySelector('[data-own-ptr]') && !document.querySelector('[data-no-ptr]') &&
               (window.scrollY || document.documentElement.scrollTop || 0) <= 0) {
      /* `data-own-ptr` 를 단 화면(지금 — 이슈 #1327 결정 20)은 당기기를 제가 받아
         조각만 다시 읽는다. 여기서도 받으면 둘이 한 손짓에 같이 돌고 이쪽의
         reload 가 이겨 할 일 입력 값이 날아간다. `data-no-ptr`(대화 면, 이슈 #2245)은 문서가 늘 맨 위라 흐름을 위로
         굴리는 손짓마다 당기기가 걸린다 — 그 화면은 당기기를 아예 끈다. */
      pend = { kind: 'ptr', x0: e.clientX, y0: e.clientY, pid: e.pointerId };
    }
  }, { passive: true });

  window.addEventListener('pointermove', function(e){
    if (sd) { sdMove(e); return; }
    if (pd && e.pointerId === pd.pid) {
      var pdy = e.clientY - pd.y0;
      if (pdy <= 0) { ptrReset(); pd = null; return; }
      ptrSet(pdy); pd.d = pdy;
      if (e.cancelable) e.preventDefault();
      return;
    }
    if (hs && e.pointerId === hs.pid) { hs.x = e.clientX; return; }
    if (!pend || e.pointerId !== pend.pid) return;
    var dy = e.clientY - pend.y0, dx = e.clientX - pend.x0;
    if (Math.abs(dx) < 6 && Math.abs(dy) < 6) return;
    if (pend.kind === 'scrim') return;   /* 방향과 무관하게 pointerup 에서 닫는다 */
    if (pend.kind === 'sheet') {
      /* 가로가 세로보다 뚜렷하게 클 때만 넘기기로 본다 — 1.4배는 비스듬한
         스크롤을 넘기기로 오인하지 않을 만큼의 여유다. 「전 화면」시트
         (peek 없음)에서는 안 넘긴다: 옆 그룹이라는 개념이 없다. */
      if ((peek || (det && det.onSide)) && !pend.hscroll &&
          Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(dy) * 1.4) {
        hs = { x0: pend.x0, x: e.clientX, pid: pend.pid };
        body.classList.add('gesturing'); pend = null; return;
      }
      /* 상세 시트 58% → 위로 24px 넘게 끌면 92%(스크롤하지 않는 머리에서, 또는 맨 위까지 올라간 본문에서) */
      if (det && dy < 0 && Math.abs(dy) > Math.abs(dx) && (pend.head || sheet.scrollTop <= 0) &&
          !sheet.classList.contains('full')) {
        if (dy<-24) { sheet.classList.add('full'); haptic(6); armSuppress(); pend = null; }
        return;
      }
      if (dy > 0 && Math.abs(dy) > Math.abs(dx) &&
          (pend.head || sheet.scrollTop <= 0)) {
        if (sdStart(pend.y0, pend.pid, 'close')) { pend = null; sdMove(e); return; }
      }
      /* 세로로 확실히 흐르면 손을 뗀다 — 그 뒤는 브라우저 스크롤 몫이다 */
      if (Math.abs(dy) > 20 && Math.abs(dy) > Math.abs(dx)) pend = null;
      return;
    }
    if (pend.kind === 'open' && dy < 0 && Math.abs(dy) > Math.abs(dx)) {
      lpCancel();
      if (sdStart(pend.y0, pend.pid, 'open')) { pend = null; sdMove(e); return; }
    } else if (pend.kind === 'ptr' && dy > 0 && Math.abs(dy) > Math.abs(dx)) {
      pd = { pid: pend.pid, y0: pend.y0, d: dy }; pend = null;
      body.classList.add('gesturing'); ptrSet(dy); return;
    }
    lpCancel(); pend = null;
  }, { passive: false });

  /* 맨 위에서 아래로 끄는 손가락은 브라우저가 스크롤로 가져가 pointercancel 이 오고 당기기가 끊긴다(CDP 터치 실측, 이슈 #20028).
     당기기가 시작됐으면(`pd`) 그 터치를 먹는다 — pointermove 가 같은 움직임의 touchmove 보다 먼저라 첫 터치부터 먹는다. 스크롤을
     기다리게 하는 처리기라 당기기에 단추를 건 화면(`[data-ptr-press]`)에만 단다. */
  if (document.querySelector('[data-ptr-press]')) {
    document.addEventListener('touchmove', function(e){ if (pd && e.cancelable) e.preventDefault(); }, { passive: false });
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
    if (mine(sd, id)) sdEnd();
    else if (!sd && mine(pend, id) && pend.kind === 'scrim') closeByUp(e);
    else if (!sd && mine(pend, id) && pend.kind === 'open' && pend.band && e &&
             Math.abs(e.clientX - pend.x0) < 8 && Math.abs(e.clientY - pend.y0) < 8) {
      passThrough(e.clientX, e.clientY);
    }
    if (mine(pd, id)) { if (pd.d > 80) ptrFire(); else ptrReset(); pd = null; }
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
    if (mine(sd, id)) {
      var kind = sd.kind;
      sd = null;
      sheetRelease();
      if (kind === 'open') closeSheet(); else show();
    }
    if (mine(pd, id)) { ptrReset(); pd = null; }
    if (mine(hs, id)) hs = null;
    if (mine(pend, id)) pend = null;
    if (hold !== null && (id === null || id === hold)) hold = null;
    if (!sd && !pd && !hs && !lp) body.classList.remove('gesturing');
  }
  window.addEventListener('pointerup', endAll);
  window.addEventListener('pointercancel', cancel);
  /* 상세 시트의 Esc — 메뉴 시트에는 걸지 않는다(종전 그대로). 시트 안에서 먼저 먹은 Esc(`defaultPrevented` — 글이 든 거르기
     칸의 지우기, 이슈 #20007 판 3 판단 31)는 그쪽 몫이라 닫지 않는다 */
  document.addEventListener('keydown', function(e){
    if(!det)return;
    if (e.key==='Escape' && !e.defaultPrevented && isOpen()) { e.preventDefault(); closeSheet(); }
  });
  /* 닫기 튕김의 손맛 값은 web/swipe.js 한 곳에서 읽는다(상세 시트는 그 파일이 열기 때문에 늘 있다) */
  function feel(){ return (window.esqSwipe && window.esqSwipe.T) || { flingV: 120, flingMin: 60 }; }
  /* owned — 남의 끌기 자리(OWNED). 화면 넘기기(web/swipe.js)도 거기서는 시작하지 않는다 */
  window.esqSheet={open:openDetail,swap:swapDetail,close:closeSheet,isOpen:isOpen,owned:owned};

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
    closeSheet();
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
