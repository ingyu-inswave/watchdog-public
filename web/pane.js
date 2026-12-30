/* 두 셸이 같이 쓰는 칸 판정·갈고리(이슈 #20200 판 2 작업 2) — 데스크톱 한 창 여러 칸 셸(`web/desk.js`)과 폰 단계 셸(`web/stage.js`)이
   셸 자산 앞에 이어 붙여 싣는다(`PANE_JS + DESK_JS` — 요청이 늘지 않는다). 두 셸에서 뜻이 같은 것만 든다: 이동 가로채기·`fetch` 감싸개·
   긴 대기는 셸마다 둔다(desk 는 칸 하나에 주소 더미, 단계는 단계마다 칸 하나라 같은 사건의 뜻이 갈린다).
   `wdPane.pure` 는 DOM 없는 판정이다 — tests/test_pane_js.py 가 node 로 `window` 하나만 두고 싣는다. 그래서 싣는 때에 DOM·브라우저 전역을
   만지지 않는다(`window.WD_BASE` 도 부를 때 읽는다). 갈고리(hookHistory·hookPush·writing·paintOf·tell)는 칸 창을 받아 부를 때만 만진다. */
(function(){
  var WP=window.wdPane=window.wdPane||{};

  /* ── 순수 판정(desk.js 에서 옮김 — 뜻은 그대로) ── */
  var PROBES=[1,48,96,160];         /* 맨 위에 보이는 원소를 찾을 높이(px) — 위에 붙박인 머리를 건너뛰게 몇 줄 내려가 본다 */
  var ISSUE_RE=/^\/(?:issues|secretary)\/(\d+)(\/|$)/;   /* 탭 이름이 번호를 드는 주소 — 이슈 한 건과 조수 대화(desk.js 의 같은 이름과 같은 글) */

  /* 앱 주소로 — 출처(https://…)와 `WD_BASE` 접두(경로 마디로만)를 뗀다. 질의·조각은 남긴다 */
  function rel(url){
    var u=String(url==null?'':url);
    var m=/^[a-z][a-z0-9+.\-]*:\/\/[^\/?#]{0,}/i.exec(u);   /* `{0,}` — 별표 뒤 빗금은 CSS 주석 짝 그물(test_css_hygiene)이 닫는 표로 읽는다 */
    if(m)u=u.slice(m[0].length);
    var base=window.WD_BASE||'';
    if(base&&u.indexOf(base)===0&&(u.length===base.length||'/?#'.indexOf(u.charAt(base.length))>=0))u=u.slice(base.length);
    if(!u||u.charAt(0)==='?'||u.charAt(0)==='#')u='/'+u;
    return u;
  }
  function pathOf(url){ return rel(url).split(/[?#]/)[0]||'/'; }
  function aroundNo(url){ var m=/^\/issues\/(\d+)\/around$/.exec(pathOf(url));return m?m[1]:null; }   /* 이슈 둘레(#20806) 주소의 가운데 번호 */
  function menuPath(m){ return typeof m==='string'?m:(m&&m[0])||''; }   /* 경로 목록이든 [경로,이름,아이콘] 행이든 */

  /* 칸 열쇠(판단 4·27) — `desk.screen_key` 와 같은 규칙: 이슈 한 건(`/issues/<번호>…`)은 'issue', 정확히 `/` 는 '/issues'(#20145 판 2),
     그 밖은 메뉴 경로의 최장 접두(경로 마디로만, '/' 는 빼고). 없으면 첫 경로 마디(`/ai/s/x` → `/ai`). null 은 없다 —
     서버가 셸에 싸지 않는 이슈 하위 주소(첨부·리포트)도 칸 안에서는 그 이슈 칸에 머문다 */
  function keyOf(url, menu){
    var p=pathOf(url);
    if(/^\/issues\/\d+(\/|$)/.test(p))return 'issue';
    if(p==='/')return /*app*/'/issues';
    var best='';
    for(var i=0;i<(menu||[]).length;i++){
      var k=menuPath(menu[i]);
      if(k&&k!=='/'&&(p===k||p.indexOf(k+'/')===0)&&k.length>best.length)best=k;
    }
    return best||('/'+p.split('/')[1]);
  }

  /* 칸에 서지 못하는 주소 — 출처를 끊어 내는 문서(시안·코드 미리보기·리포트 묶음·화면 보내기, `relayproto.isolated_prefix` 와 같은 꼴)는
     셸이 읽지 못해 「열지 못했다」가 된다. 사외 길의 안내 주소(`/offsite/`)는 그 문서로 넘어간다. 다른 출처처럼 새 창으로 연다 */
  function apart(url){
    return /^\/(code\/[^\/]+\/[^\/]+\/preview|issues\/\d+\/report\/\d+\/a|show\/[^\/]+|screen\/[^\/]+\/[0-9a-f]{40}|offsite)\//.test(pathOf(url));
  }

  /* 탭 이름 — 이슈 한 건은 '#<번호>', 그 그림(이슈 둘레, #20806)은 '#<번호> 둘레', 메뉴 열쇠는 메뉴 이름(rows: [경로,이름,아이콘]), 그 밖은 앱 주소 */
  function labelOf(url, rows){
    var m=ISSUE_RE.exec(pathOf(url));
    if(m)return '#'+m[1]+(aroundNo(url)?' 둘레':'');
    var key=keyOf(url, rows);
    for(var i=0;i<(rows||[]).length;i++)if(rows[i]&&rows[i][0]===key)return rows[i][1];
    return rel(url);
  }

  /* 위에 붙박인 원소인가 — 스크롤 자리 표지로 쓰면 돌려놓을 때 엉뚱한 곳을 가리킨다 */
  function pinned(el, doc){
    var view=doc.defaultView;
    if(!view||!view.getComputedStyle)return false;
    for(var e=el;e&&e!==doc.body&&e!==doc.documentElement;e=e.parentElement){
      var pos=view.getComputedStyle(e).position;
      if(pos==='fixed'||pos==='sticky')return true;
    }
    return false;
  }

  /* 자리 표지 — [적는 이름, 속성]. 한 원소에 여럿이면 앞엣것. 이슈 목록·지금·배치의 행은 `data-key` 만 든다. 빈 값은 못 찾으니 표지가 아니다 */
  var MARKS=[['id', 'id'], ['key', 'data-key'], ['iid', 'data-iid']];
  function markOf(e){
    for(var i=0;i<MARKS.length;i++){ var v=e.getAttribute(MARKS[i][1]); if(v)return {name:MARKS[i][0], value:v}; }
    return null;
  }
  function inside(e, box){ while(e&&e!==box)e=e.parentElement; return !!e; }
  /* 쉬는 칸 스크롤 자리(판단 39) — 맨 위에 보이는 원소에서 가장 가까운 표지 조상과 그 머리가 창 위에서 얼마나 올라가 있는지(dy).
     돌려놓을 때는 그 원소 머리 + dy 로 스크롤한다. 행이 묶음을 이긴다: 맞은 것이 묶음 머리나 행 사이 틈이라 표지가 id 만 든 묶음이면,
     더 아래 높이에서 맞은 그 묶음 안의 행(`data-key`·`data-iid`)을 쓴다. 표지가 없으면 픽셀(y)만 — 표지가 있어도 y 는 늘 함께 둔다
     (표지를 못 찾을 때의 대체). 붙박이인지는 맞은 원소부터 본다(절 안의 붙박이 머리를 맞히면 표지인 절은 안 붙박여도 그 높이의 행이 아니다) */
  function anchorOf(doc, scrollY){
    var y=Math.round(scrollY||0), got=null, box=null;
    if(!doc||!doc.elementFromPoint)return {y:y};
    var de=doc.documentElement, x=Math.max(1, Math.floor(((de&&de.clientWidth)||2)/2));
    for(var i=0;i<PROBES.length;i++){
      var el=doc.elementFromPoint(x, PROBES[i]), a=el, m=null;
      while(a&&a!==doc.body&&a!==de&&!(m=markOf(a)))a=a.parentElement;
      if(!m||pinned(el, doc))continue;
      var row=!!(a.getAttribute('data-key')||a.getAttribute('data-iid'));
      if(box&&!(row&&inside(a, box)))continue;
      got={};got[m.name]=m.value;got.dy=Math.round(-a.getBoundingClientRect().top)||0;got.y=y;
      if(row)break;
      box=a;
    }
    return got||{y:y};
  }
  /* 적어 둔 표지의 원소 — 값을 선택자에 끼우지 않고 같은 속성끼리 견준다(값에 무엇이 들었든 그 행만 맞는다). 없으면 null */
  function anchorEl(doc, a){
    for(var i=0;a&&i<MARKS.length;i++){
      var v=a[MARKS[i][0]], at=MARKS[i][1];
      if(!v)continue;
      if(at==='id')return doc.getElementById(v);
      var es=doc.querySelectorAll('['+at+']');
      for(var j=0;j<es.length;j++)if(es[j].getAttribute(at)===v)return es[j];
      return null;
    }
    return null;
  }

  /* n 단계를 거스르면 무엇이 남고 어디에 서는가(desk `unwind` 의 셈) — past 는 같은 문서에서 쌓은 것({href, state, x, y, moved}),
     back 은 앞 문서 주소 더미. 주소가 바뀐 같은 문서 push 는 past 와 back 에 짝으로 서지만 한 단계다(past 의 떠난 주소를 norm 한 값이
     back 끝과 같으면 함께 걷는다). live 가 거짓(칸 창이 없다 — 쉬는 칸·못 연 칸)이면 past 는 못 되돌리고 back 만 본다. 받은 배열은 고치지
     않는다. took 은 실제로 거스를 수 있는 수(n 보다 작으면 모자란다), p 는 돌려놓을 같은 문서 자리, u 는 갈 앞 문서 주소 */
  function unwindCore(past, back, n, live, norm){
    var r={past:(past||[]).slice(), back:(back||[]).slice(), p:null, u:null, took:0};
    for(;r.took<n;r.took++){
      if(live&&r.past.length){ r.p=r.past.pop(); if(r.p.moved&&r.back[r.back.length-1]===norm(r.p.href))r.back.pop(); }
      else if(r.back.length){ r.p=null; r.u=r.back.pop(); }
      else break;
    }
    return r;
  }

  WP.pure={rel:rel, pathOf:pathOf, aroundNo:aroundNo, menuPath:menuPath, keyOf:keyOf, apart:apart, labelOf:labelOf, anchorOf:anchorOf, anchorEl:anchorEl,
           unwindCore:unwindCore};

  /* ── 갈고리 — 칸 창(w)을 받아 부를 때만 만진다 ── */

  /* 칸 창이 아직 그 문서인가 — 셸이 못 읽는 문서(sandbox·교차 출처)로 갔으면 `w.document` 읽기가 던진다. 그것도 다른 문서다(이슈 #20439) */
  function same(w, doc){ try{ return w.document===doc; }catch(e){ return false; } }

  /* 화면이 직접 부르는 history.back()·go(-n)(대화 머리 ‹·미디어·시트·예약 창·문서 「목록」)은 셸이 그 칸만 되돌린다. 브라우저처럼 한 박자
     뒤에 step(n) 을 부르고, step 이 정확히 false 를 내면(셸이 받지 않는다 — 덮개 층이 열린 채의 뒤로 등) 원래 back·go 로 넘긴다. 그새 문서가
     바뀌었으면 아무것도 안 한다. go(n≥0) 은 원래 것. length 도 그 칸 것(depth()) — 화면은 돌아갈 곳이 있는지 이것으로 보고 없으면 링크로 간다 */
  WP.hookHistory=function(w, step, depth){
    var H=w.history, doc=w.document, hback=H.back, hgo=H.go;
    function later(n, fall){ setTimeout(function(){ if(same(w, doc)&&step(n)===false)fall(); }, 0); }
    H.back=function(){ later(1, function(){ hback.call(H); }); };
    H.go=function(n){ if(+n<0)later(-n, function(){ hgo.call(H, n); });else hgo.apply(H, arguments); };
    Object.defineProperty(H, 'length', {configurable:true, get:function(){ return depth(); }});
  };

  /* 같은 문서 push 마다 떠나는 자리(되돌리기가 돌려놓을 주소·상태·스크롤)를 navigate 때 적어 currententrychange 때 onPush({href, state, x, y,
     moved}) — moved 는 주소가 바뀌었나(norm 으로 견준다, 없으면 rel). currententrychange 마다 onPush 뒤에 onMove(navigationType).
     navigate 처리기는 셸의 것보다 먼저 달아야 한다 — 셸이 이동을 막기 전에 자리를 적는다. Navigation API 가 없는 창이면 아무것도 안 한다.
     fold(데스크톱 「탭으로」만, 이슈 #20682) — 칸 창의 기록에는 칸을 남기지 않는다: `pushState` 와 조각 이동을 바꿔 적기로 바꾸고 부르는 쪽에는 push 로
     알린다. 셸이 위층 기록에 한 칸을 쌓으므로, 둘 다 남기면 창의 뒤로가 한 번은 헛돈다 */
  WP.hookPush=function(w, onPush, onMove, norm, fold){
    var N=w.navigation, H=w.history, pend=null, own=null;          /* own — 바꿔 적는 동안만 선다. 떠나는 자리다 */
    if(!N||!N.addEventListener)return;
    norm=norm||rel;
    function spot(){ return {href:w.location.href, state:H.state, x:w.scrollX, y:w.scrollY}; }
    N.addEventListener('navigate', function(e){
      var push=e.navigationType==='push'&&e.destination.sameDocument;
      if(own){ pend=own; return; }
      pend=push?spot():null;
      if(!fold||!push||!e.hashChange||!e.cancelable)return;
      e.preventDefault();
      own=pend;pend=null;
      try{ w.location.replace(e.destination.url); }finally{ own=null; }
    });
    N.addEventListener('currententrychange', function(e){
      var p=pend, ty=own?'push':e.navigationType;
      pend=null;
      if(ty==='push'&&p){ p.moved=norm(p.href)!==norm(w.location.href); onPush(p); }
      onMove(ty);
    });
    if(fold)H.pushState=function(){
      own=spot();
      try{ return H.replaceState.apply(H, arguments); }finally{ own=null; }
    };
  };

  /* 떠나도 쓸모를 잃지 않는 입력인가(이슈 #20445 판 2 리뷰 I-1) — 목록 거르기 칸(`data-wd-filter`)과 GET 폼의 입력(검색 칸·종류 고르는 체크 상자).
     셸 없는 화면은 새로 읽으면 그 글을 말없이 지우고 묻지 않는다. POST 폼의 입력은 보낼 글이라 아니고(이름 없는 거르기 칸은 안 보내니 뺀다 — `WP.filter`),
     textarea 는 GET 폼 안이어도 아니다 — 글을 쓰는 칸이 `method` 를 안 적은 폼에 든 것을 검색 칸으로 오인하지 않는다 */
  function sent(el){ var f=el.form, m=f?String(f.method||'get').toLowerCase():''; return m==='post'||m==='dialog'; }
  /* 필터 칸인가 — 공용 칸(`ui.filter_box`)의 입력이다. POST 폼 안이어도 이름이 없으면 보내지 않는 칸이다(단축키 화면의 칸은 설정 폼 안에 선다) */
  WP.filter=function(el){
    return !!(el.hasAttribute&&el.hasAttribute('data-wd-filter'))&&!(el.name&&sent(el));
  };
  WP.plain=function(el){
    if(WP.filter(el))return true;
    if(sent(el))return false;
    return !!el.form&&String(el.tagName||'').toUpperCase()!=='TEXTAREA';
  };
  /* 칸 문서의 입력란에 쓰던 글이 있나(판단 6) — `[data-fresh-ignore]` 빼고 그 창의 `wdFresh.pure.dirty` 로 잰다. `wdFresh` 가 없으면 false.
     mild 면 `WP.plain` 인 입력도 뺀다 — 칸 하나 꼴 셸이 「떠나면 잃는 글」을 물을 때만 쓴다(쉬게 할지 가르는 판정에는 안 쓴다 — 쉬었다 깬 목록의 거르기가 사라진다).
     mild 가 'filter' 면 필터 칸만 뺀다(`WP.filter`) — 탭 꼴 셸의 「쓰는 중」·닫기 확인·떠남 물음(이슈 #20485) */
  WP.typing=function(w, mild){
    try{
      var F=w.wdFresh&&w.wdFresh.pure;
      if(!F||!F.dirty)return false;
      var K=w.wdKeep,els=w.document.querySelectorAll('input, textarea, select');
      for(var i=0;i<els.length;i++){
        var el=els[i];
        if(el.closest&&el.closest('[data-fresh-ignore]'))continue;
        if(mild&&(mild==='filter'?WP.filter(el):WP.plain(el)))continue;
        if(F.dirty(el)&&!(K&&K.held&&K.held(el)))return true;      /* 이 기기에 남겨 둔 칸은 떠나도 되는 칸이다(web/keep.js) */
      }
      /* 칸 안 이슈 창(web/issuewin.js, 이슈 #20445)의 글 칸은 또 다른 문서에 있다 */
      var iw=w.wdIssueWin;
      if(iw&&iw.isOpen&&iw.isOpen()&&iw.dirty())return true;
    }catch(e){}
    return false;
  };
  /* 화면이 스스로 떠남을 막나(안 저장한 메뉴 차례, 올리는 중인 그림 — `beforeunload` 에 답한다). iframe 을 빼는 것은 브라우저가 그 사건을 안
     쏘므로 셸이 흉내 내 묻는다. 다 실린 문서에만 물을지는 셸이 정한다 */
  WP.blocked=function(w){
    try{
      var e=new w.Event('beforeunload', {cancelable:true});
      w.dispatchEvent(e);
      return e.defaultPrevented;
    }catch(e2){ return false; }
  };
  /* 화면 보내기 창(#20110)이 지금 문서를 걷으면 끊기나 — 창이 열렸거나 찍는 중·보내는 중 */
  function holding(w){ try{ var n=w.wdScreenSend;return !!(n&&n.hold()); }catch(e){ return false; } }
  /* 지금 문서를 걷으면 안 되는 칸 문서인가 — 쓰던 글, 화면 보내기의 hold, 떠남을 막는 화면 가운데 하나 */
  WP.writing=function(w){ return WP.typing(w)||holding(w)||WP.blocked(w); };

  /* ── 칸 사이 보는 저장소(이슈 #20179 판 6 작업 3, r1 판단 53) — 한 창의 칸 모두가 같은 저장소를 본다. 한 칸이 고르면(그 칸 문서의
     `wd:scope` 가 `by: 'pick'`, web/scope.js) 다른 산 칸마다 `wdScope.follow(낱말, 이름)` 을 부르고 셸 문서도 맞춘다(`wdScope.mirror` — 이름·
     사외 길 주소·레일 링크·메뉴 숫자·표시줄). 칸은 쿠키가 이미 바뀌었거나(사내) 제 주소가 기억이라(사외 길) `POST /scope` 없이 따라간다.
     셸이 고른 것(데스크톱 레일 고르개)은 셸 문서의 scope.js 가 다시 받기 대신 이 함수로 칸들에 돌린다. 셸은 칸 창 목록 wins() 와 이 창의 칸 수
     count()(고르개 판 바닥 「이 창의 칸 모두가 …」 — 쉬는 칸도 센다)를 `scopeShell` 로 건다. idle(word) 은 창이 없는 칸(쉬는 칸)의 몫이다 —
     사외 길이면 그 칸이 깰 주소의 `repo=` 를 셸이 갈아 둔다 ── */
  WP.scopeShell=function(wins, count, idle){ WP.scopeWins=wins; WP.paneCount=count; WP.scopeIdle=idle||null; };
  /* from(고른 칸 창, 셸이 골랐으면 null)을 뺀 칸마다 따라가게 하고 셸 문서를 맞춘다. 부른 칸 수를 낸다. 한 칸이 던져도 나머지는 간다 */
  WP.scopeFollow=function(wins, from, word, name){
    var n=0;
    (wins||[]).forEach(function(w){
      if(!w||w===from)return;
      try{ var S=w.wdScope; if(S&&typeof S.follow==='function'){ n++; S.follow(word, name); } }catch(e){}
    });
    try{ if(WP.scopeIdle)WP.scopeIdle(word); }catch(e){}
    try{ var M=window.wdScope; if(M&&typeof M.mirror==='function')M.mirror(word, name); }catch(e){}
    return n;
  };
  /* 칸 문서(w)의 고름을 듣는다 — 그 칸이 고른 것만. 따라간 칸의 알림(`by: 'follow'`)은 퍼뜨리지 않는다(되먹임이 없다). 문서마다 한 번 */
  WP.hookScope=function(w){
    var d;
    try{ d=w&&w.document; }catch(e){ d=null; }
    if(!d||typeof d.addEventListener!=='function'||d.__wdScopeHooked)return;
    d.__wdScopeHooked=1;
    d.addEventListener('wd:scope', function(e){
      var x=e&&e.detail;
      if(!x||x.by!=='pick'||!x.word)return;
      WP.scopeFollow(WP.scopeWins?WP.scopeWins():[], w, x.word, x.name||'');
    });
  };

  /* ── 재는 줄(`GET /fresh?move=`, 이슈 #20060) — `fresh.js` 는 위층 창만 보내므로 칸 몫은 셸이 보낸다. 낱말은 `changes.MOVE_HOWS` 가 거른다 ── */
  var MOVE_TRIES=10, MOVE_GAP=500;           /* `fresh.js` 와 같다 */
  /* 칸 문서가 재어 둔 첫 그림을 기다린다 — 0.5초마다 10번 보고 cb(첫 그림 시각 | null, 첫 바이트). 그새 다른 문서로 갔으면 부르지 않는다 */
  WP.paintOf=function(w, cb){
    var doc=w.document, p=w.performance, n=0;
    (function look(){
      if(!same(w, doc))return;
      var f=p.getEntriesByName('first-contentful-paint')[0];
      if(!f&&n++<MOVE_TRIES){ setTimeout(look, MOVE_GAP); return; }
      cb(f?f.startTime:null, (p.getEntriesByType('navigation')[0]||{}).responseStart);
    })();
  };
  /* 재는 줄 하나 — 낱말은 칸 창의 `wdFresh.pure` 로 짓는다(path 는 앱 주소). 관제소 화면이 아닌 문서(안내서 html)·없는 창이면 조용히 넘긴다 */
  WP.tell=function(w, path, how, paint, ttfb, live){
    try{
      var P=w.wdFresh.pure, m=P.moveMark(P.movePage(path, ''), how, false, paint, ttfb, live);
      fetch((window.WD_BASE||'')+'/fresh?move='+encodeURIComponent(m), {cache:'no-store', credentials:'same-origin', keepalive:true}).catch(function(){});
    }catch(e){}
  };
})();
