/* 한 창 여러 칸 셸(이슈 #20088) — 셸 문서(`desk.render_shell`)만 싣는다.
   설계 정본은 specs/2026-12-08-mdi-20088-mockups/decisions.md(판단 4~8·13~16·21~24·27~34·36·38·39).
   칸 기록: {id, key, url, seen, rest: null | {url, anchor: {id?|key?|iid?, dy, y}, open: [...]}, dirty}
     key  — 칸 열쇠(keyOf). url — 접두 뗀 앱 주소(질의 포함). seen — 앞에 선 차례(클수록 최근).
     rest — 쉬는 칸이 돌려놓을 것(판단 39), 살아 있으면 null. dirty — 쓰던 글이 있다(쉬게 하지 않는다).
   DOM 없는 판정은 D.pure 에 모았다 — tests/test_desk_js.py 가 node 로 `window` 하나만 두고 싣는다. 그래서 순수 부분은
   싣는 때에 DOM·브라우저 전역을 만지지 않는다(`window.WD_BASE` 는 부를 때 읽는다). DOM 연결은 그 아래에 더한다. */
(function(){
  var D=window.wdDesk=window.wdDesk||{};

  /* ── 순수 판정 ── */
  var CAP=8;                        /* 살아 있는 칸 상한(9절 손맛 값) */
  var PROBES=[1,48,96,160];         /* 맨 위에 보이는 원소를 찾을 높이(px) — 위에 붙박인 머리를 건너뛰게 몇 줄 내려가 본다 */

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
  function menuPath(m){ return typeof m==='string'?m:(m&&m[0])||''; }   /* 경로 목록이든 [경로,이름,아이콘] 행이든 */

  /* 칸 열쇠(판단 4·27) — `desk.screen_key` 와 같은 규칙: 이슈 한 건(`/issues/<번호>…`)은 'issue', 정확히 `/` 는 '/',
     그 밖은 메뉴 경로의 최장 접두(경로 마디로만, '/' 는 빼고). 없으면 첫 경로 마디(`/ai/s/x` → `/ai`). null 은 없다 —
     서버가 셸에 싸지 않는 이슈 하위 주소(첨부·리포트)도 칸 안에서는 그 이슈 칸에 머문다 */
  function keyOf(url, menu){
    var p=pathOf(url);
    if(/^\/issues\/\d+(\/|$)/.test(p))return 'issue';
    if(p==='/')return '/';
    var best='';
    for(var i=0;i<(menu||[]).length;i++){
      var k=menuPath(menu[i]);
      if(k&&k!=='/'&&(p===k||p.indexOf(k+'/')===0)&&k.length>best.length)best=k;
    }
    return best||('/'+p.split('/')[1]);
  }

  /* 탭 이름 — 이슈 한 건은 '#<번호>', 메뉴 열쇠는 메뉴 이름(rows: [경로,이름,아이콘]), 그 밖은 앱 주소 */
  function labelOf(url, rows){
    var m=/^\/issues\/(\d+)(\/|$)/.exec(pathOf(url));
    if(m)return '#'+m[1];
    var key=keyOf(url, rows);
    for(var i=0;i<(rows||[]).length;i++)if(rows[i]&&rows[i][0]===key)return rows[i][1];
    return rel(url);
  }

  function find(tabs, id){
    for(var i=0;i<tabs.length;i++)if(tabs[i].id===id)return tabs[i];
    return null;
  }
  function latest(tabs, keep){         /* keep(t) 를 지나는 칸 가운데 seen 최댓값 */
    var best=null;
    for(var i=0;i<tabs.length;i++){var t=tabs[i];if(keep(t)&&(!best||t.seen>best.seen))best=t;}
    return best;
  }
  function isMenuPress(u, menu){      /* 메뉴 경로와 똑같은 주소(질의·조각 없음)는 메뉴 누름이다(갈림길 3) */
    for(var i=0;i<(menu||[]).length;i++)if(menuPath(menu[i])===u)return true;
    return false;
  }

  /* 누름 규칙(판단 5·6·7·8·28) — how: 'link'(그냥 클릭) | 'menu'(레일·g 키) | 'behind'(가운데·Ctrl+클릭).
     돌려주는 act: 'stay'(앞 칸 안에서 옮긴다) · 'front'(그 칸을 있는 그대로 앞으로) · 'nav'(그 칸을 이 주소로 옮겨 앞으로) ·
     'new'(새 칸 — behind 면 앞 칸을 두고 뒤에) */
  function decide(tabs, frontId, url, how, menu){
    tabs=tabs||[];
    if(how==='behind')return {act:'new', behind:true};
    var NEW={act:'new', behind:false};
    var u=rel(url), key=keyOf(u, menu);
    if(how!=='menu'&&isMenuPress(u, menu))how='menu';
    var front=find(tabs, frontId);
    if(front&&front.key===key){
      if(front.dirty)return NEW;                          /* 쓰던 글 보호(판단 6) */
      return {act:how==='menu'?'nav':'stay', id:front.id, behind:false};   /* 메뉴를 다시 누르면 첫 화면으로(판단 7) */
    }
    var t=latest(tabs, function(x){ return x.key===key; });   /* 그 열쇠에서 가장 최근에 앞에 있던 칸(판단 28) */
    if(!t)return NEW;
    if(how==='menu'||rel(t.url)===u)return {act:'front', id:t.id, behind:false};
    return t.dirty?NEW:{act:'nav', id:t.id, behind:false};
  }

  /* 새 탭 자리 — 앞 칸 바로 오른쪽(판단 28). 앞 칸이 없으면 맨 끝 */
  function insertAt(tabs, frontId){
    tabs=tabs||[];
    for(var i=0;i<tabs.length;i++)if(tabs[i].id===frontId)return i+1;
    return tabs.length;
  }

  /* 앞 칸을 닫은 뒤 앞으로 올 칸 — 남은 칸 가운데 가장 최근에 본 칸(판단 28). 없으면 null */
  function nextFront(tabs, closedId){
    var t=latest(tabs||[], function(x){ return x.id!==closedId; });
    return t?t.id:null;
  }

  /* 쉬게 할 칸(판단 30) — 살아 있는 칸이 cap 을 넘으면 앞 칸·쓰는 중 칸을 뺀 가운데 가장 오래 안 본 칸.
     고를 것이 없으면 null(상한을 넘긴 채 둔다 — 쓰던 글은 쉬게 하지 않는다) */
  function pickRest(tabs, frontId, cap){
    tabs=tabs||[];
    if(typeof cap!=='number')cap=CAP;
    var live=[];
    for(var i=0;i<tabs.length;i++)if(!tabs[i].rest)live.push(tabs[i]);
    if(live.length<=cap)return null;
    var best=null;
    for(var j=0;j<live.length;j++){
      var t=live[j];
      if(t.id===frontId||t.dirty)continue;
      if(!best||t.seen<best.seen)best=t;
    }
    return best?best.id:null;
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

  D.pure={keyOf:keyOf, labelOf:labelOf, decide:decide, insertAt:insertAt, nextFront:nextFront,
          pickRest:pickRest, anchorOf:anchorOf, anchorEl:anchorEl, CAP:CAP};

  /* ── DOM 연결 ──
     셸 문서(`desk.render_shell`)가 머리에서 싣는다. 칸마다 같은 출처 iframe 하나가 기존 화면을 칸 모드(`wdslot=1`)로 싣고, 칸 문서의
     `web/slot.js` 가 머리 맨 앞에서 `wdDesk.adopt(window)` 를 부른다. 칸 이동은 모두 `open()` 한 길로 간다 — 칸 문서의 `navigate`
     (Navigation API)를 막고 그 칸 iframe 을 `location.replace` 로 옮긴다(위층 세션 기록이 쌓이지 않게, 판단 22). 칸마다 셸이 주소
     더미(back)를 들고 Alt+←·마우스 뒤로 단추가 앞 칸 더미를 하나 꺼낸다. 셸에 포커스가 있을 때 키 몇 개는 앞 칸의 키 층으로
     넘긴다(판단 34).
     뒤 칸은 가려진 문서로 보이게 하고(판단 15) 서버 변경의 긴 대기는 셸이 하나만 쥐고 나눈다. 칸 기록에 더 드는 것:
       frame — iframe(쉬면 null). to — 지금 싣는 주소. loading·slow·fail — 싣는 중·1초 넘음·못 열었다(판단 32).
       pen — 쓰던 글이 있다(표시용, 판정은 그때그때 writing). news — 뒤에 있는 동안 바뀌었다. late — 셸이 못 들은 사이에 앞에 왔다.
       seq — 이 문서가 이미 본 변경 번호. posts — 보내는 중인 쓰기 수. place — 실린 뒤 돌려놓을 자리({url, anchor, open}, rest 와 같은 꼴) */
  if(typeof document==='undefined'||!document.documentElement)return;

  /* 착지 창(판단 29) — LAND_MS: 화면이 가로챈 제출 사건(`defaultPrevented`) 뒤 이어지는 스크립트 이동. POST_MS: 제출 뒤 처음 끝난
     fetch POST 바로 뒤의 스크립트 이동(새 이슈 판은 응답을 받자마자 옮긴다). 키·누름 손잡이가 그 자리에서 옮긴 것은 착지가 아니다 */
  var SKEY='wd.desk.tabs', TAUGHT='wd.desk.taught', VER=1, FLASH_MS=300, BACK_MAX=50, LAND_MS=3000, POST_MS=1000;
  var SLOW_MS=1000, LOST_MS=20000;                 /* 「여는 중」·「못 열었다」(9절 손맛 값) */
  var RETRY_MS=5000, TICK_MS=1000, HEARD_MAX=40;   /* 긴 대기가 막히거나 자리가 없을 때(`fresh.js` 와 같다) · 쓰던 글 다시 보기 · 들은 변경 보관 수 */
  var tabs=[], frontId=null, clock=0, nextNo=1, menu=[], target='/', strip=null, slots=null, brand='';
  var bars=null, failBox=null, askBox=null, askThen=null;

  function base(){ return window.WD_BASE||''; }
  /* 앱 주소로 맞춘다 — 출처·접두를 떼고(rel) 칸 표시 `wdslot`·셸 끔 `desk` 를 뗀다. 질의는 그 둘이 있을 때만 다시 쓴다 */
  function norm(url){
    var u=rel(url);
    try{
      var x=new URL(u, location.origin);
      if(x.searchParams.has('wdslot')||x.searchParams.has('desk')){x.searchParams.delete('wdslot');x.searchParams.delete('desk');}
      return x.pathname+x.search+x.hash;
    }catch(e){ return u; }
  }
  /* 칸이 실을 주소 — 접두를 붙이고 `wdslot=1` 을 단다(`slot` 이 아니다 — 개인 플러그인이 JVM 슬롯 번호로 쓴다) */
  function slotHref(u){
    var x=new URL(base()+u, location.origin);
    x.searchParams.set('wdslot','1');
    return x.pathname+x.search+x.hash;
  }
  function tabById(id){ for(var i=0;i<tabs.length;i++)if(tabs[i].id===id)return tabs[i]; return null; }
  function byWin(w){ for(var i=0;i<tabs.length;i++)if(tabs[i].frame&&tabs[i].frame.contentWindow===w)return tabs[i]; return null; }
  function win(t){ try{ var w=t&&t.frame&&t.frame.contentWindow; return w&&w.document?w:null; }catch(e){ return null; } }
  function rec(t){ return {id:t.id, key:t.key, url:t.url, seen:t.seen, rest:t.rest, dirty:writing(t)}; }
  function iconOf(key){
    var k=key==='issue'?/*app*/'/issues':key;
    for(var i=0;i<menu.length;i++)if(menu[i][0]===k)return menu[i][2]||'article';
    return 'article';
  }
  function squash(s){ return String(s||'').replace(/\s+/g,' ').trim(); }
  /* 보이는 글 — 아이콘 글꼴의 이름(`push_pin`)과 읽어 주기 글은 뺀다 */
  function textOf(e){
    var c=e.cloneNode(true), x=c.querySelectorAll('.msr,.srlive');
    for(var i=0;i<x.length;i++)x[i].remove();
    return c.textContent;
  }
  /* 탭 이름(판단 11) — 칸 문서의 `.top[data-recent]`, 없으면 `h1`. 이슈 한 건은 `#번호 제목`(정보 면 머리 카드·대화 면 머리) */
  function nameOf(t){
    var w=win(t), d=null;
    try{ d=w&&w.document; }catch(e){ d=null; }
    var m=/^\/issues\/(\d+)(\/|$)/.exec(pathOf(t.url));
    if(m){
      var ti='';
      if(d){
        var a=d.querySelector('.tk-title'), b=d.querySelector('.id-head .card-title');
        if(a)ti=a.getAttribute('title')||a.textContent;
        else if(b)ti=textOf(b).replace(/^\s*#\d+\s{0,}/,'');
      }
      return squash('#'+m[1]+' '+ti);
    }
    if(d){
      var top=d.querySelector('.top'), r=top&&top.getAttribute('data-recent');
      if(r&&squash(r))return squash(r);
      var h=(top&&top.querySelector('h1'))||d.querySelector('h1');
      if(h&&squash(textOf(h)))return squash(textOf(h));
    }
    return labelOf(t.url, menu);
  }

  /* 쓰던 글이 있는 칸인가(판단 6, 작업 4 정의) — 칸 문서의 입력란을 `[data-fresh-ignore]` 빼고 그 창의 `wdFresh.pure.dirty` 로 잰다.
     칸 문서가 없거나(쉬는 칸·못 연 칸) `wdFresh` 가 없으면 false */
  D.dirty=function(id){
    var w=win(tabById(id));
    if(!w)return false;
    try{
      var F=w.wdFresh&&w.wdFresh.pure;
      if(!F||!F.dirty)return false;
      var els=w.document.querySelectorAll('input, textarea, select');
      for(var i=0;i<els.length;i++){
        var el=els[i];
        if(el.closest&&el.closest('[data-fresh-ignore]'))continue;
        if(F.dirty(el))return true;
      }
    }catch(e){}
    return false;
  };
  /* 화면이 스스로 떠남을 막나(안 저장한 메뉴 차례, 올리는 중인 그림 — `beforeunload` 에 답한다). iframe 을 빼는 것은 브라우저가 그 사건을 안
     쏘므로 셸이 흉내 내 묻는다 */
  function blocks(t){
    try{
      var w=win(t);
      if(!w||!w.__wdDeskLanded)return false;
      var e=new w.Event('beforeunload', {cancelable:true});
      w.dispatchEvent(e);
      return e.defaultPrevented;
    }catch(e2){ return false; }
  }
  /* 화면 보내기 창(#20110)에 묻는 것은 둘이다. `hold` — 창이 열렸거나 찍는 중·보내는 중이라 지금 문서를 걷으면 끊긴다. `kept` — 칸을 닫으면 잃는
     글이 있다. 그 글은 칸 번호를 단 이름으로 탭에 적혀 있어(`web/screensend.js` 의 `KEY`) 다시 싣거나 쉬었다 깨우면 돌아온다 */
  var DRAFT='wd-ss-draft:';
  function sendWin(t){ try{ var w=win(t); return w&&w.wdScreenSend||null; }catch(e){ return null; } }
  function left(t){ try{ return !!(JSON.parse(sessionStorage.getItem(DRAFT+t.id)||'{}').text||'').trim(); }catch(e){ return false; } }
  function forget(t){ try{ sessionStorage.removeItem(DRAFT+t.id); }catch(e){} }      /* 칸 번호는 다시 쓰일 수 있다 */
  /* 지금 문서를 걷으면 안 되는 칸인가 — 쓰던 글, 화면 보내기의 hold, 떠남을 막는 화면. 새 칸으로 열기·쉬게 하지 않기·새로 읽기 미루기가 이 판정이다 */
  function writing(t){ var n=sendWin(t); return D.dirty(t.id)||!!(n&&n.hold())||blocks(t); }
  /* 닫으면 잃는 것이 있는 칸인가 — 쓰던 글, 화면 보내기의 kept, 떠남을 막는 화면. 닫기 확인·끄기 확인·「쓰는 중」이 이 판정이다. 쉬는 칸도 잰다 */
  function losing(t){ var n=sendWin(t); return D.dirty(t.id)||(n?n.kept():left(t))||blocks(t); }
  /* 못 보냈다는 알림이 서 있는 칸 — 안 본 채 쉬게 하거나 셸을 새로 읽으면 간 줄 안다 */
  function unsent(t){ try{ return !!win(t).document.querySelector('.ss-toast.ss-bad.on'); }catch(e){ return false; } }

  /* ── 기억(판단 21·33) — 창마다 sessionStorage. 판 번호 v 를 달고 모르는 낱말은 무시한다. 뒤로 더미(back)도 적는다 — 배포 때마다 셸이 스스로
     새로 읽는다. 같은 문서에서 쌓은 것(past)은 문서와 함께 사라지니 안 적는다 ── */
  function save(places){   /* places — 살아 있는 칸의 자리도 적는다(창이 떠나기 직전에만) */
    if(parted)return;
    try{
      sessionStorage.setItem(SKEY, JSON.stringify({v:VER, front:frontId,
        tabs:tabs.map(function(t){ return {id:t.id, key:t.key, url:t.url, rest:t.rest||null, seen:t.seen,
          back:t.back, place:places&&t.frame?placeOf(t):null}; })}));
    }catch(e){}
  }
  function load(){
    try{
      var o=JSON.parse(sessionStorage.getItem(SKEY)||'null');
      if(!o||o.v!==VER||!Array.isArray(o.tabs)||!o.tabs.length)return null;
      return o;
    }catch(e){ return null; }
  }

  /* ── 칸 줄 ── */
  function mkTab(t){
    var e=document.createElement('div');
    e.className='dtab';e.setAttribute('role','tab');e.setAttribute('data-id',t.id);
    e.setAttribute('aria-controls','desk-f-'+t.id);
    var gi=document.createElement('span');gi.className='msr gi';gi.setAttribute('aria-hidden','true');
    var nm=document.createElement('span');nm.className='nm';
    var x=document.createElement('button');x.type='button';x.className='x';x.tabIndex=-1;x.title='칸 닫기';
    var xi=document.createElement('span');xi.className='msr';xi.setAttribute('aria-hidden','true');xi.textContent='close';
    x.appendChild(xi);e.appendChild(gi);e.appendChild(nm);e.appendChild(x);
    return e;
  }
  /* 탭 상태 알약 하나(5·7절) — 닫거나 떠나기 전에 알아야 할 것이 먼저다 */
  function stateOf(t){
    if(t.fail)return ['bad', 'warning', '못 열었다'];
    if(t.slow)return ['run', 'progress_activity', '여는 중'];
    if(t.pen)return ['pen', 'edit_note', '쓰는 중'];
    if(t.rest)return ['zz', 'snooze', '쉬는 중'];
    if(t.news&&t.id!==frontId)return ['new', 'refresh', '새 변경'];
    return null;
  }
  function mkIcon(name){
    var i=document.createElement('span');
    i.className='msr';i.setAttribute('aria-hidden','true');i.textContent=name;
    return i;
  }
  function drawState(t, e){
    var st=stateOf(t), k=st?st[0]:'', was=e.querySelector('.dst');
    if((was?was.getAttribute('data-st'):'')===k)return;
    if(was)e.removeChild(was);
    if(!st)return;
    var p=document.createElement('span');
    p.className='dst '+k;p.setAttribute('data-st',k);
    p.appendChild(mkIcon(st[1]));p.appendChild(document.createTextNode(st[2]));
    e.insertBefore(p, e.querySelector('.x'));
  }
  function draw(){
    if(!strip)return;
    var solo=tabs.length<2;
    for(var i=0;i<tabs.length;i++){
      var t=tabs[i], e=t.el||(t.el=mkTab(t)), on=t.id===frontId;
      e.classList.toggle('on',on);e.classList.toggle('solo',solo);
      e.setAttribute('aria-selected',on?'true':'false');e.tabIndex=on?0:-1;
      e.querySelector('.gi').textContent=t.icon;
      e.querySelector('.nm').textContent=t.name;
      e.title=t.name;
      drawState(t, e);
      e.querySelector('.x').setAttribute('aria-label',t.name+' 칸 닫기');
      /* 순서가 다를 때만 옮긴다 — 포커스를 쥔 탭을 떼었다 붙이면 포커스가 빠진다 */
      if(strip.children[i]!==e)strip.insertBefore(e, strip.children[i]||null);
    }
    while(strip.children.length>tabs.length)strip.removeChild(strip.lastChild);
    rail();sendKey();front();
  }
  /* 앞 칸 자리 — 앞 칸 iframe 만 보이고, 못 연 칸이면 그 자리에 판을 세운다. 칸 줄 밑 줄은 기동 바뀜(판단 33)과 앞 칸의 새 변경(판단 38) */
  function front(){
    var t=tabById(frontId);
    for(var i=0;i<tabs.length;i++)if(tabs[i].frame)tabs[i].frame.className=tabs[i]===t&&!t.fail?'':'off';
    if(!bars)return;
    failBox.hidden=!(t&&t.fail);
    var pens=stale&&tabs.some(writing), miss=stale&&tabs.filter(unsent)[0];
    bars.boot.hidden=!(pens||miss);
    if(pens||miss)setText(bars.boot, '관제소가 새로 올라왔다 — '+(pens?'쓰던 글을 보내':'')+(miss?(pens?'고 ':'')+'「'+called(miss.id)+'」 칸의 못 보낸 알림을 확인하':'')+'면 새로 읽는다');
    bars.news.hidden=!(t&&t.news);
    if(lesson&&!(tabById(lesson.from)&&tabById(lesson.to)))lesson=null;      /* 닫은 칸은 「남아 있다」가 아니다 */
    bars.hint.hidden=!lesson;
    if(nosend&&nosend.id!==frontId)nosend=null;
    bars.send.hidden=!nosend;
    if(nosend)setText(bars.send, nosend.why);
    if(lesson)setText(bars.hint, hintText());
  }
  /* ── 첫 안내(판단 36) — 기기마다 처음 한 번, 링크·메뉴로 다른 칸에 옮겨 갈 때. 세울 때 적어 두어 안 누르고 떠나도 다시 안 선다.
     lesson — 지금 선 줄의 {from, to} 칸. 떠난 칸이 다시 앞에 서면 어느 길로 왔든 걷는다(앞 칸 바꾸기는 show 한 길이다) ── */
  var lesson=null;
  function teach(was, t, via){
    if(lesson){ if(lesson.from===t.id)lesson=null; return; }
    if(!was||(via!=='link'&&via!=='menu'))return;
    try{
      if(localStorage.getItem(TAUGHT))return;
      localStorage.setItem(TAUGHT, '1');
    }catch(e){ return; }
    lesson={from:was.id, to:t.id};
  }
  /* 줄 안의 칸 이름 — 이슈 한 건은 `#번호` 만, 그 밖은 탭 이름(실린 뒤 화면 이름으로 바뀌면 따라간다) */
  function called(id){
    var t=tabById(id), u=t.loading&&t.to||t.url;
    return keyOf(u, menu)==='issue'?labelOf(u, menu):t.name;
  }
  function hintText(){
    return '「'+called(lesson.to)+'」 칸으로 옮겼다. 「'+called(lesson.from)+'」 칸은 위 탭에 그대로 남아 있다. 가운데 클릭이나 Ctrl+클릭은 지금 칸을 두고 뒤에 연다.';
  }
  function setText(bar, s){ var e=bar.querySelector('.tx'); if(e.textContent!==s)e.textContent=s; }      /* 같은 글을 또 적으면 읽어 주기가 되풀이한다 */
  function mkBtn(text, cls, fn){
    var b=document.createElement('button');
    b.type='button';b.className='btn '+cls;b.textContent=text;b.addEventListener('click', fn);
    return b;
  }
  function mkBar(text, icon, btn){
    var e=document.createElement('div'), tx=document.createElement('span');
    e.className='dbar';e.setAttribute('role','status');e.hidden=true;
    tx.className='tx';tx.textContent=text;
    e.appendChild(mkIcon(icon));e.appendChild(tx);if(btn)e.appendChild(btn);
    return e;
  }
  /* 셸이 세우는 것들 — 칸 줄 밑 줄 자리(본문을 밀 뿐 덮지 않는다), 못 연 칸의 판, 닫기 확인 창(판단 13) */
  function build(){
    var box=document.createElement('div');
    box.id='desk-bars';
    bars={hint:mkBar('', 'info', mkBtn('알았다', 'ghost', function(){ lesson=null; draw(); focusSlot(tabById(frontId)); })),
          boot:mkBar('', 'info'),
          news:mkBar('뒤에 있는 동안 바뀐 것이 있다. 읽던 자리는 그대로 두었다.', 'refresh',
                     mkBtn('다시 받기', 'ghost', function(){ renew(tabById(frontId)); })),
          send:mkBar('', 'info', mkBtn('알았다', 'ghost', function(){ nosend=null; draw(); focusSlot(tabById(frontId)); }))};
    box.appendChild(bars.hint);box.appendChild(bars.boot);box.appendChild(bars.news);box.appendChild(bars.send);
    slots.parentNode.insertBefore(box, slots);
    failBox=document.createElement('div');
    failBox.id='desk-fail';failBox.hidden=true;failBox.setAttribute('role','alert');
    var tx=document.createElement('p');
    tx.className='tx';tx.textContent='이 칸을 열지 못했다';
    failBox.appendChild(mkIcon('warning'));failBox.appendChild(tx);
    failBox.appendChild(mkBtn('다시 싣기', 'ghost', function(){ retry(tabById(frontId)); }));
    slots.appendChild(failBox);
    askBox=document.createElement('dialog');
    askBox.id='desk-ask';askBox.setAttribute('role','alertdialog');askBox.setAttribute('aria-labelledby','desk-ask-p');
    var p=document.createElement('p'), acts=document.createElement('div'), keep=mkBtn('닫지 않기', 'ghost', function(){ askBox.close(); });
    p.id='desk-ask-p';p.textContent='쓰던 글이 있는 칸이다 — 닫으면 그 글이 사라진다';
    keep.autofocus=true;
    acts.className='acts';acts.appendChild(keep);
    acts.appendChild(mkBtn('닫기', 'danger', function(){ var a=askThen; askThen=null; askBox.close(); if(a)a.yes(); }));
    /* 「닫지 않기」·Esc — `close` 사건은 한 박자 뒤에 온다. 그새 다시 물었으면 앞 물음의 것이라 버린다 */
    askBox.addEventListener('close', function(){ var a=askThen; if(askBox.open||!a)return; askThen=null; if(a.no)a.no(); });
    askBox.appendChild(p);askBox.appendChild(acts);
    slots.parentNode.appendChild(askBox);
  }
  /* 쓰던 글을 버릴지 묻는다(판단 13·31) — yes 는 「닫기」, no 는 「닫지 않기」와 Esc */
  function ask(yes, no){
    askThen={yes:yes, no:no};
    if(!askBox.open)askBox.showModal();
  }
  /* 레일 켜짐 — 앞 칸 열쇠의 메뉴 줄(이슈 한 건은 「이슈」) */
  function rail(){
    var t=tabById(frontId), k=t?(t.key==='issue'?/*app*/'/issues':t.key):'';
    var as=document.querySelectorAll('aside.drawer a.ditem');
    for(var i=0;i<as.length;i++){
      var p='';
      try{ var x=new URL(as[i].href); p=x.origin===location.origin?rel(x.pathname):''; }catch(e){ p=''; }
      var on=!!k&&p===k;
      as[i].classList.toggle('on',on);
      if(on)as[i].setAttribute('aria-current','page');else as[i].removeAttribute('aria-current');
    }
  }
  /* 빠른 액션 「화면 보내기」의 글쇠 — `p` 를 제 것으로 쓰는 화면(`.topsend[data-nokey]`)이 앞에 있으면 안 적는다 */
  function sendKey(){
    var k=document.querySelector('.fabact[data-ss-open] kbd'), w=win(tabById(frontId));
    if(k)k.style.display=w&&w.document.querySelector('.topsend[data-nokey]')?'none':'';
  }
  function flash(t){
    if(!t||!t.el)return;
    var e=t.el;
    e.classList.remove('flash');void e.offsetWidth;e.classList.add('flash');
    clearTimeout(t.flashT);
    t.flashT=setTimeout(function(){ e.classList.remove('flash'); }, FLASH_MS);
  }
  function reveal(t){
    if(!t||!t.el||!strip)return;
    var e=t.el, l=e.offsetLeft, r=l+e.offsetWidth;
    if(l<strip.scrollLeft)strip.scrollLeft=l;
    else if(r>strip.scrollLeft+strip.clientWidth)strip.scrollLeft=r-strip.clientWidth;
  }
  /* 위층에 적을 주소 — 서버가 셸을 내는 주소여야 새로 읽어도 셸이 돌아온다. 이슈 하위 주소(첨부·리포트 등)는 칸 안에서는 그 이슈 칸에
     머물지만 셸 허용 목록 밖이라(`desk.screen_key`: 상세·대화 면만) 위층에는 그 이슈 상세를 적는다. 그 밖의 허용 목록 밖 화면(커밋·세션
     상세·리포트)에는 `desk=1` 을 단다 — 서버가 열쇠를 안 보고 셸을 낸다. 안 달면 F5 나 배포 뒤 셸이 스스로 새로 읽을 때 칸 줄이 사라진다 */
  function topOf(u){
    var p=pathOf(u), m=/^\/issues\/(\d+)\/(.*)$/.exec(p);
    if(m&&m[2]!=='talk')return /*app*/'/issues/'+m[1];
    if(m||p==='/'||menu.some(function(r){ var k=menuPath(r); return k&&k!=='/'&&(p===k||p.indexOf(k+'/')===0); })||/^\/issues\/\d+$/.test(p))return u;
    var x=new URL(u, location.origin);
    x.searchParams.set('desk','1');
    return x.pathname+x.search+x.hash;
  }
  /* 위층 주소는 앞 칸 주소를 따른다(판단 21) — 기록을 쌓지 않는다 */
  function sync(){
    var t=tabById(frontId);
    if(!t)return;
    try{ history.replaceState(history.state, '', base()+topOf(t.url)); }catch(e){}
    document.body.toggleAttribute('data-talk', /^\/issues\/\d+\/talk$/.test(pathOf(t.url)));
    if(t.name)document.title=brand?brand+' · '+t.name:t.name;   /* 화면(`ui.page`)의 「<브랜드> · <제목>」 꼴 */
  }

  /* ── 칸 ── */
  function mkFrame(t, href){
    var f=document.createElement('iframe');
    f.id='desk-f-'+t.id;f.setAttribute('data-id',t.id);f.setAttribute('role','tabpanel');f.title=t.name;
    f.className=t.id===frontId?'':'off';
    f.addEventListener('load', function(){ if(t.frame===f){ landed(t); restore(t); } });
    f.src=href;
    return f;
  }
  function create(u, at, id, seen){        /* 칸 기록과 탭 자리만 — iframe 은 mount 가 세운다 */
    var t={id:id||('t'+(nextNo++)), key:keyOf(u, menu), url:u, seen:seen||0, born:0, rest:null, place:null, frame:null,
           back:[], past:[], then:[], mode:null, to:null, loading:false, slow:false, fail:false, pen:false, news:false, late:false, seq:0, posts:0};
    t.name=labelOf(u, menu);t.icon=iconOf(t.key);
    tabs.splice(Math.max(0, Math.min(at, tabs.length)), 0, t);
    return t;
  }
  /* 새 iframe 으로 싣는다(새 칸·쉬던 칸·못 연 칸) — 새 iframe 의 첫 이동은 기록을 남기지 않는다. 앞 문서가 쌓은 것(past)은 문서와 함께 갔다 */
  function mount(t, u, kind){
    var old=t.frame;
    t.rest=null;t.past=[];t.posts=0;
    begin(t, u, kind);
    t.frame=mkFrame(t, slotHref(u));
    if(old)slots.replaceChild(t.frame, old);else slots.insertBefore(t.frame, failBox);
  }
  /* ── 「여는 중」·「못 열었다」(판단 32) — 이동이 시작되면 시계를 걸고 문서가 서기 시작하면(adopt, `slot.js` 가 없는 문서는 landed) 걷는다.
     kind: 'ask'(처음 여는 주소 — 내려받기일 수 있다) · 'post'(화면이 낸 제출 — 20초가 지나도 판으로 덮지 않는다. 다시 싣으면 친 글이 사라진다) ── */
  function begin(t, u, kind){
    calm(t);
    t.to=u;t.loading=true;t.fail=false;t.began=Date.now();
    t.slowT=setTimeout(function(){ t.slow=true; draw(); if(kind==='ask')peek(t); }, SLOW_MS);
    if(kind!=='post')t.lostT=setTimeout(function(){ calm(t); t.fail=true; arrive(t, t.to); }, LOST_MS);
  }
  function calm(t){
    clearTimeout(t.slowT);clearTimeout(t.lostT);
    if(t.peek){ t.peek.abort(); t.peek=null; }
    t.slow=false;
  }
  /* 1초 넘게 문서가 안 바뀐다 — 내려받기로 끝난 이동(코드 「원문」)은 브라우저가 아무 사건도 안 준다(2026-12-08 실측: load·navigateerror 0).
     답의 머리만 한 번 물어 내려받기면 이동이 끝난 것으로 본다. 그 칸이 문서를 실은 적이 없으면(뒤에 새 칸으로 연 것) 빈 칸을 닫는다 */
  function peek(t){
    var c=t.peek=new AbortController(), w=win(t), blank=!w||w.location.href==='about:blank';
    fetch(slotHref(t.to), {credentials:'same-origin', cache:'no-store', signal:c.signal}).then(function(r){
      var dl=r.status===204||/^\s*attachment/i.test(r.headers.get('content-disposition')||'');
      if(t.peek!==c)return;
      c.abort();t.peek=null;
      if(dl)stay(t, blank);
    }).catch(function(){});
  }
  /* 이동이 문서를 바꾸지 않고 끝났다 */
  function stay(t, blank){
    calm(t);t.loading=false;t.mode=null;
    if(blank&&tabs.length>1)close(t.id);else draw();
  }
  function retry(t){ if(t){ mount(t, t.to||t.url); draw(); focusSlot(t); } }
  /* 지금 선 문서에서 조각만 다른 주소인가 — 옮겨도 문서가 안 바뀐다 */
  function onlyHash(t, href){
    var w=win(t);
    return !!w&&!!w.__wdDeskLanded&&!t.loading&&!t.fail&&href.indexOf('#')>=0&&w.location.href.split('#')[0]===(location.origin+href).split('#')[0];
  }
  /* 칸을 주소로 옮긴다 — 같은 출처 문서면 그 창의 location.replace(그 이동은 셸이 시킨 것이라 칸의 navigate 가 막지 않는다),
     쉬는 칸·못 읽는 문서(연결 오류 쪽)·못 연 칸이면 새 iframe */
  function go(t, u, mode){
    var href=slotHref(u), w=win(t), whole=location.origin+href;
    t.place=null;
    if(onlyHash(t, href)){
      /* 조각만 다르다 — 문서가 다시 안 실려 landed 가 안 온다. 화면이 스스로 쌓은 조각 이동과 같은 짝(past·back)으로 적는다 */
      if(mode!=='back'&&w.location.href!==whole){
        stack(t, {href:w.location.href, state:w.history.state, x:w.scrollX, y:w.scrollY, moved:true});
        leaveUrl(t);
      }
      pass(w, href);
      moved(t, 'replace');
      return;
    }
    t.mode=mode;
    if(w&&!t.fail){
      begin(t, u, mode==='back'?'':'ask');
      try{ pass(w, href); return; }catch(e){ /* 아래로 */ }
    }
    mount(t, u, mode==='back'?'':'ask');
  }
  function pass(w, href){
    try{ w.__wdDeskPass=1; w.location.replace(href); }
    finally{ try{ w.__wdDeskPass=0; }catch(e){} }
  }
  function leaveUrl(t){ t.back.push(t.url); if(t.back.length>BACK_MAX)t.back.shift(); }
  function stack(t, p){ t.past.push(p); if(t.past.length>BACK_MAX)t.past.shift(); }
  function status(w){
    try{ return w.performance.getEntriesByType('navigation')[0].responseStatus||0; }catch(e){ return 0; }
  }
  /* 칸 문서가 섰다 — 주소·열쇠를 다시 잰다(폼 제출·302 착지도 그 자리의 칸이 열쇠만 바꾼다, 판단 29). 문서 하나에 한 번이다
     (DOMContentLoaded, 늦게 붙잡은 문서는 load). 못 읽는 문서(연결이 끊겨 선 브라우저 오류 쪽)와 5xx 는 못 연 것이고, 이때 칸 주소는
     가려던 주소다(제출이었으면 제출한 화면). 4xx 는 관제소가 그린 화면이라 그대로 보인다 */
  function landed(t){
    if(tabs.indexOf(t)<0||!t.frame)return;
    var w=win(t), u=null;
    try{ if(w&&w.location.href!=='about:blank')u=norm(w.location.href); }catch(e){ u=null; }
    if(u===null&&w)return;              /* 아직 첫 빈 문서 */
    if(w){
      if(w.__wdDeskLanded){ t.name=nameOf(t); if(t.frame)t.frame.title=t.name; draw(); return; }   /* 다 실린 뒤 — 이름만 다시 */
      try{ hook(t, w); w.__wdDeskLanded=1; }catch(e){}
    }
    calm(t);
    t.fail=!w||status(w)>=500;
    arrive(t, t.fail?t.to:u);
    if(!t.fail)catchUp(t);
    cap();
    if(t.pen)soon();
  }
  /* 이동이 끝났다(섰거나 못 열었거나) — 칸 기록을 그 주소로 맞춘다. 못 연 칸의 뒤로는 앞 주소다(앞 문서가 쌓은 것은 버린다) */
  function arrive(t, u){
    if(u!==null&&u!==t.url){
      if(t.mode!=='back'&&t.url)leaveUrl(t);
      t.url=u;t.key=keyOf(u, menu);
    }
    if(t.fail)t.past=[];
    if(nosend&&nosend.id===t.id)nosend=null;
    t.mode=null;t.loading=false;t.news=false;t.late=false;t.posts=0;
    t.name=t.fail?labelOf(t.url, menu):nameOf(t);t.icon=iconOf(t.key);
    t.pen=left(t)||(!t.fail&&losing(t));
    if(t.frame)t.frame.title=t.name;
    cover(t);draw();
    if(t.id===frontId)sync();
    save();
    var q=t.then;t.then=[];
    for(var i=0;i<q.length;i++){ try{ q[i](win(t)); }catch(e){} }
  }
  /* 칸 문서 안 같은 문서 이동(pushState·replaceState·조각) — 주소만 따라간다. push 면 더미에 쌓는다 */
  function moved(t, how){
    var w=win(t), u;
    try{ u=norm(w.location.href); }catch(e){ return; }
    if(u===t.url)return;
    if(how==='push')leaveUrl(t);
    t.url=u;
    if(t.id===frontId)sync();
    save();
  }
  function whenLanded(t, fn){
    if(!t.loading){ try{ fn(win(t)); }catch(e){} return; }
    t.then.push(fn);
  }
  function focusSlot(t){
    if(t&&t.fail&&t.id===frontId){ failBox.querySelector('button').focus(); return; }
    if(!t||!t.frame)return;
    try{ t.frame.focus(); var w=win(t); if(w)w.focus(); }catch(e){}
  }
  /* 앞 칸 바꾸기 — via: 'mouse'(포커스는 그 칸 문서로) · 'key'(칸 줄에 남는다) · 'link'·'menu'(그 칸 문서로) · 'none' */
  function show(id, via){
    var t=tabById(id);
    if(!t)return;
    var was=tabById(frontId), same=was===t;
    if(t.rest)wake(t);
    frontId=id;t.seen=++clock;
    if(!same){
      if(!synced)t.late=true;
      if(was)turn(was);
      turn(t);
      if(was)was.pen=losing(was);
      teach(was, t, via);
    }
    draw();reveal(t);sync();save();cap();
    if(via==='key'){ if(t.el)t.el.focus(); }
    else if(via!=='none'&&(!same||via==='mouse'))focusSlot(t);
  }
  function close(id){
    if(tabs.length<2)return;
    var t=tabById(id);
    if(!t)return;
    var next=frontId===id?nextFront(tabs, id):frontId;
    calm(t);
    tabs.splice(tabs.indexOf(t),1);forget(t);
    if(t.frame&&t.frame.parentNode)t.frame.parentNode.removeChild(t.frame);
    if(t.el&&t.el.parentNode)t.el.parentNode.removeChild(t.el);
    if(next!==frontId)show(next,'mouse');else{ draw();save(); }
  }
  /* 사람이 닫는다(닫기 단추·가운데 클릭·Delete) — 쓰던 글이 있으면 묻는다(판단 13). Esc 는 「닫지 않기」다 */
  function shut(id){
    var t=tabById(id);
    if(!t||tabs.length<2)return;
    if(!losing(t)){ close(id); return; }
    ask(function(){ close(id); });
  }

  /* ── 뒤 칸 가림(판단 15·16) — `visibility` 로 가린 iframe 도 `visibilityState` 는 위층을 따라 `visible` 이다. 칸 문서의 두 값을 덮고
     칸 바꿈마다 떠나는 칸·오는 칸에 `visibilitychange` 를 쏜다(화면의 고리·유예는 지금 탭을 가릴 때처럼 돈다). 앱 창이 가려지면 앞 칸도
     가려진다. `<html data-fresh-hold>` 는 `fresh.js` 의 「지금은 다시 받지 마라」 표시다 — 뒤 칸과 「새 변경」 줄이 선 칸에 단다.
     `wdFresh.hold(ms)` 는 때가 지나면 한가함 시계가 3초 뒤 스스로 받아 읽던 자리를 잃는다 */
  function hid(t){ return t.id!==frontId||document.hidden; }
  function cover(t){
    var w=win(t);
    if(w&&w.__wdDeskAdopted)w.document.documentElement.toggleAttribute('data-fresh-hold', t.id!==frontId||t.news);
  }
  function turn(t){
    var w=win(t);
    if(!w||!w.__wdDeskAdopted)return;
    cover(t);
    w.document.dispatchEvent(new w.Event('visibilitychange', {bubbles:true}));
  }

  /* ── 쉬게 하기·돌려놓기(판단 14·30·39) ── */
  function placeOf(t){
    var w=win(t), open=[];
    if(!w||!w.__wdDeskLanded||t.loading||t.fail)return t.place;
    var es=w.document.querySelectorAll('details[open][id], [aria-expanded="true"][id]');
    for(var i=0;i<es.length;i++)if(es[i].id)open.push(es[i].id);
    return {url:t.url, anchor:anchorOf(w.document, w.scrollY), open:open, folds:foldsOf(w.document), boxes:boxesOf(w.document)};
  }
  /* 이름(id) 없는 접이 — 머리 글과 같은 글 가운데 몇째인가로 적는다. 화면의 접이는 거의 id 가 없다 */
  function foldKeys(d){
    var es=d.querySelectorAll('details:not([id])'), n={}, out=[];
    for(var i=0;i<es.length;i++){
      var s=es[i].querySelector('summary'), k=s?squash(textOf(s)).slice(0,60):'';
      n[k]=(n[k]||0)+1;
      out.push([es[i], k, n[k]]);
    }
    return out;
  }
  function foldsOf(d){ return foldKeys(d).filter(function(x){ return x[0].open; }).slice(0,100).map(function(x){ return [x[1], x[2]]; }); }
  /* 화면 안 스크롤 상자(이슈 본문·대화 흐름·코드) — 창 스크롤과 따로 움직인다. 같은 꼴(클래스, 없으면 태그) 가운데 몇째인가로 적고,
     바닥에 붙어 있었으면 픽셀이 아니라 바닥이다(쉬는 동안 대화가 늘어도 끝에 선다) */
  function alike(d, c, tag){ return c?d.getElementsByClassName(c):d.getElementsByTagName(tag); }
  function boxesOf(d){
    var es=d.body?d.body.getElementsByTagName('*'):[], out=[];
    for(var i=0;i<es.length&&out.length<30;i++){
      var e=es[i], y=e.scrollTop, x=e.scrollLeft;
      if(!y&&!x)continue;
      var c=typeof e.className==='string'?e.className.trim():'', n=Array.prototype.indexOf.call(alike(d, c, e.tagName), e);
      out.push({c:c, tag:e.tagName, n:n, x:x, y:y, end:y>0&&e.scrollHeight-e.clientHeight-y<4});
    }
    return out;
  }
  function sleep(t){
    t.rest=placeOf(t)||{url:t.url, anchor:{y:0}, open:[]};
    calm(t);
    if(t.frame&&t.frame.parentNode)t.frame.parentNode.removeChild(t.frame);
    t.frame=null;t.place=null;t.fail=t.news=t.late=false;t.pen=left(t);
  }
  function wake(t){ var p=t.rest; mount(t, t.url); t.place=p; }
  /* 안쪽 상자를 제자리로 — 대화 흐름처럼 조각으로 늦게 차는 상자는 그 높이가 될 때까지 잠깐 다시 본다. 그새 사람이 그 화면을 움직이면 그만둔다 */
  var BOX_MS=5000;
  function putBoxes(w, left, until){
    var d=w.document, off=false, evs=['wheel', 'pointerdown', 'keydown', 'pagehide'];
    function stop(){ off=true; evs.forEach(function(n){ w.removeEventListener(n, stop, true); }); }
    evs.forEach(function(n){ w.addEventListener(n, stop, true); });
    (function step(){
      if(off)return;
      left=left.filter(function(b){
        var q=alike(d, b.c, b.tag)[b.n], max=q?q.scrollHeight-q.clientHeight:0;
        if(!q||max<=0)return true;
        q.scrollTo({top:b.end?q.scrollHeight:b.y, left:b.x, behavior:'instant'});
        return !b.end&&max<b.y-1;
      });
      if(left.length&&Date.now()<until)setTimeout(step, 100);else stop();
    })();
  }
  /* 실린 뒤 한 번 — 펼친 것을 먼저 펼치고(높이가 바뀐다) 그 행으로. 다른 화면에 떨어졌으면 버린다 */
  function restore(t){
    var p=t.place, w=win(t);
    if(!p||!w||t.fail||t.loading)return;
    t.place=null;
    if(pathOf(p.url)!==pathOf(t.url))return;
    var d=w.document, a=p.anchor||{}, i, e;
    for(i=0;i<(p.open||[]).length;i++){
      e=d.getElementById(p.open[i]);
      if(!e)continue;
      if(e.tagName==='DETAILS')e.open=true;
      else if(e.getAttribute('aria-expanded')==='false')e.click();
    }
    if(p.folds&&p.folds.length)foldKeys(d).forEach(function(x){
      if(p.folds.some(function(k){ return k[0]===x[1]&&k[1]===x[2]; }))x[0].open=true;
    });
    putBoxes(w, p.boxes||[], Date.now()+BOX_MS);
    e=anchorEl(d, a);
    i=a.dy;
    while(e&&!e.checkVisibility()){ e=e.parentElement; i=0; }        /* 그새 접이 안으로 들어간 행은 그 접이 머리로 */
    w.scrollTo({top:e?e.getBoundingClientRect().top+w.scrollY+i:a.y||0, behavior:'instant'});
  }
  /* 살아 있는 칸이 상한을 넘으면 쉬게 한다 — 칸을 열 때와 실린 뒤마다. 싣는 중·보내는 중 칸은 그대로 두고(실린 뒤 다시 본다), 뒤에 새로 연
     칸은 아직 본 적이 없어도 막 연 것으로 센다 */
  function cap(){
    for(;;){
      var id=pickRest(tabs.map(function(t){
        var x=rec(t);
        x.dirty=x.dirty||t.loading||t.posts>0||unsent(t);x.seen=Math.max(t.seen, t.born);
        return x;
      }), frontId, CAP);
      if(id===null)return;
      sleep(tabById(id));draw();save();
    }
  }

  /* ── 쓰던 글 다시 보기 — 입력 사건 뒤 곧, 쓰던 칸이 있거나 새로 읽기를 기다리는 동안은 1초마다(보낸 뒤 비우는 것은 사건이 없다) ── */
  var sweepT=0, stale=false, owed=null;  /* stale — 관제소가 새로 올라왔다(판단 33). 쓰던 글·못 보냈다는 알림·보내는 중·싣는 중·유예 중인 답·열린 창이 없을 때 셸을 새로 읽는다 */
  /* 유예 중이라 아직 안 나간 답이 있나 — 숫자 키(`keys.js`, 떠나면 버린다), 밀기·결정 판·할 일·머지 큐(`swipe.js` defer), 결정 묶음·대화 결정
     카드(`decide.js`·`deccard.js` 는 값을 안 내놓지만 유예를 걸 때 `fresh.js` 의 보내는 중 칸 `wd.pendans` 에 적고 끝나면 뺀다).
     그 칸은 같은 브라우저의 창이 함께 쓰므로 다른 창의 답도 기다린다 — 60초 지난 항목은 pendLoad 가 버린다 */
  function pending(t){
    try{
      var w=win(t), k=w&&w._keyActs, q=w&&w.esqSwipe, P=w&&w.wdFresh&&w.wdFresh.pure;
      return !!((k&&k.graceOn&&k.graceOn())||(q&&q.pending&&q.pending())
        ||(P&&P.pendLoad&&P.pendLoad(localStorage.getItem('wd.pendans'), Date.now()).length));
    }catch(e){ return false; }
  }
  /* 사람이 보고 있는 창 — 셸의 닫기 확인이나 앞 칸의 대화창. 검색 창 층은 닫힌 뒤에도 DOM 에 남아 보이는 것만 센다 */
  function dialogOn(){
    if(askThen)return true;
    try{
      var es=win(tabById(frontId)).document.querySelectorAll('dialog[open], [aria-modal="true"]');
      for(var i=0;i<es.length;i++)if(es[i].checkVisibility())return true;
    }catch(e){}
    return false;
  }
  function soon(){ clearTimeout(sweepT); sweepT=setTimeout(sweep, 50); }
  /* owed — 새 기동의 `*` 변경. 지금 못 새로 읽으면 칸에 나눈다(쓰던 글은 몇 시간도 남는다). 유예 중이거나 보내는 중인 것이 있으면 그것부터
     기다린다 — `fresh.js` 는 밀기의 유예를 바쁨으로 안 봐서, 나누면 앞 칸이 스스로 다시 받아 되돌릴 틈이 사라진다 */
  function sweep(){
    if(parted)return;
    var pen=false, held=false, wait=false, going=stale||!!off, busy=going&&dialogOn(), ev=owed;
    clearTimeout(sweepT);sweepT=0;
    tabs.forEach(function(t){
      t.pen=losing(t);
      pen=pen||t.pen;held=held||(stale&&(writing(t)||unsent(t)));busy=busy||t.loading;wait=wait||t.posts>0||(going&&pending(t));
    });
    if(off&&!busy&&!wait){ if(part())return; }
    else if(stale&&!off&&!held&&!busy&&!wait){ location.reload(); return; }
    if(ev&&!wait){ owed=null; share(ev); }
    draw();
    if(pen||stale||off)sweepT=setTimeout(sweep, TICK_MS);
  }

  /* ── 이 기기에서 끄기(판단 31) — 설정 칸의 한 줄(`settings_page._DESK_JS`)이 부른다. 끄기는 셸의 일이다: 새로 읽기와 같은 것(보내는 중·싣는 중·
     유예 중인 답·열린 창)을 기다렸다가, 어느 칸이든 쓰던 글이 있으면 한 번 묻고, 앞 칸 주소를 셸 없이 한 번 새로 읽는다. 쿠키는 떠나는 그 자리에서
     쓴다 — 물렀거나 기다리는 동안 되켜면 바뀐 것이 없다.
     off — {say: 켬끔 자리를 되돌리는 함수, sure: 버려도 된다고 답한 칸 id}. parted — 떠나는 중이라 칸 기록을 더 적지 않는다 ── */
  var off=null, parted=false;
  function mark(v){ document.cookie='wd_desk='+v+'; path=/; max-age=315360000; SameSite=Strict; Secure'; }
  D.power=function(on, say){
    off=on?null:{say:say, sure:[]};
    if(on)mark('1');else sweep();
  };
  function part(){
    var o=off, pens=tabs.filter(losing), t=tabById(frontId);
    if(pens.some(function(x){ return o.sure.indexOf(x.id)<0; })){
      ask(function(){ o.sure=pens.map(function(x){ return x.id; }); sweep(); },
          function(){ off=null; try{ o.say(true); }catch(e){} });
      return false;
    }
    mark('0');
    parted=true;
    tabs.forEach(forget);
    try{ sessionStorage.removeItem(SKEY); }catch(e){}         /* 푼 칸은 다시 켰을 때 돌아오지 않는다 */
    /* 버리기로 한 칸은 먼저 뺀다 — 두면 그 화면의 `beforeunload` 로 브라우저가 한 번 더 묻고, 거기서 머무르면 끈 채 셸이 남는다 */
    pens.forEach(function(x){ if(x.frame)x.frame.remove(); });
    history.replaceState(null, '', base()+t.url);
    location.reload();                                         /* `location.replace` 는 조각 붙은 같은 주소면 문서를 안 읽는다 */
    return true;
  }

  /* ── 셸 긴 대기(판단 15·33·38) — `fresh.js` 의 loop 와 같은 약속(`/fresh?since=&boot=&wait=1`, 보이고 포커스가 있을 때만)을 창에 하나만 쥔다.
     칸의 `fresh.js` 가 돌아올 때마다 묻는 `/fresh?since=` 는 셸이 대신 「그대로」로 답한다(hook 의 fetch) — 칸이 따로 들으면 뒤에 있는 동안의
     변경을 돌아온 순간 스스로 받아 버린다. synced 는 「서버 변경을 빠짐없이 듣고 있다」: 끊긴 사이에 앞에 온 칸(late)이 뒤늦게 듣는
     변경은 뒤에 있는 동안 바뀐 것으로 친다 ── */
  var seq='', bootId='', gen=0, ctl=null, asking=false, pollT=0, synced=true, heard=[];
  function awake(){ try{ return !document.hidden&&document.hasFocus(); }catch(e){ return true; } }
  function poll(wait){
    clearTimeout(pollT);pollT=0;
    if(asking||!awake())return;
    asking=true;
    var g=gen, o={cache:'no-store', credentials:'same-origin'};
    ctl=new AbortController();o.signal=ctl.signal;
    function next(ok, ms){ asking=false;ctl=null;synced=ok;pollT=setTimeout(function(){ poll(true); }, ms); }
    fetch(base()+'/fresh?since='+encodeURIComponent(seq)+'&boot='+encodeURIComponent(bootId)+(wait?'&wait=1':''), o).then(function(r){
      if(r.status===200)return r.json();
      if(r.status===304)return null;
      throw new Error(r.status);
    }).then(function(j){
      if(g!==gen)return;
      var full=!j||j.wait!==0;           /* 자리가 없었다 — 5초 간격 묻기로 내린다 */
      next(full, full?0:RETRY_MS);
      hear(j);
    }).catch(function(){ if(g===gen)next(false, RETRY_MS); });
  }
  function unplug(){
    gen++;clearTimeout(pollT);pollT=0;
    if(ctl)ctl.abort();
    ctl=null;asking=synced=false;
  }
  /* 보임·포커스가 바뀌었다 — 포커스가 셸과 칸 사이를 옮긴 것이면 그대로다 */
  function plug(){
    setTimeout(function(){
      if(!awake()){ if(asking||pollT)unplug(); }
      else if(!asking&&!pollT)poll(false);
    }, 0);
  }
  function hear(j){
    if(j){
      var again=!!(bootId&&j.boot&&String(j.boot)!==bootId), ev={seq:+j.seq||0, kinds:j.kinds||[], iids:j.iids||[], at:Date.now()};
      if(j.seq!=null)seq=String(j.seq);
      if(j.boot)bootId=String(j.boot);
      if(D.bar)D.bar.refresh();
      if(again){
        heard=[];stale=true;ev.kinds=['*'];owed=ev;
        tabs.forEach(function(t){ t.seq=-1; });      /* 새 기동은 번호를 새로 센다(0 부터) */
        sweep();
      }else if(ev.kinds.length||ev.iids.length){ share(ev); draw(); }
    }
    tabs.forEach(function(t){ t.late=false; });
  }
  function share(ev){
    heard.push(ev);if(heard.length>HEARD_MAX)heard.shift();
    tabs.forEach(function(t){ feed(t, ev); });
  }
  /* 변경 하나를 칸에 나눈다 — 앞 칸은 지금 화면처럼 `fresh.js` 가 받고(바쁘면 미룬다), 뒤 칸은 다시 받지 않고 표시만 단다 */
  function feed(t, ev){
    var w=win(t), F;
    if(!w||!w.__wdDeskLanded||t.loading||t.fail||ev.seq<=t.seq)return;
    try{
      F=w.wdFresh;
      if(!F||!F.pure||!F.pure.wants(F.pure.words(w.document.body.getAttribute('data-fresh')), ev))return;
      t.seq=ev.seq;
      if(t.news)return;
      if(t.id===frontId&&!t.late){ F.check('tab'); return; }
      t.news=true;cover(t);
    }catch(e){}
  }
  /* 문서가 그려진 뒤 실리는 사이에 셸이 들은 변경 — 그때는 낱말을 못 읽어 못 나눴다 */
  function catchUp(t){
    var w=win(t), b=null;
    try{ b=w&&w.document.body; }catch(e){ b=null; }
    if(!b||!b.getAttribute)return;
    var same=b.getAttribute('data-fresh-boot')===bootId;
    t.seq=same?+b.getAttribute('data-fresh-seq')||0:-1;
    /* 기동이 다른 문서는 번호로 못 가른다 — 싣기 시작한 뒤에 들은 것만(앞서 들은 것까지 주면 받은 문서가 또 받기를 되풀이한다) */
    for(var i=0;i<heard.length;i++)if(same||heard[i].at>=t.began)feed(t, heard[i]);
    if(t.news)draw();
  }
  /* 「다시 받기」 — 화면이 건 받기(제자리 갱신)나 다시 싣기. 사람이 눌렀으니 바쁨·묶음을 건너뛴다 */
  function renew(t){
    var w=win(t);
    if(!t||!w)return;
    /* 화면이 건 받기가 없으면 문서를 새로 읽는다 — 쓰던 글이 있으면 그 칸은 두고 새 칸으로 연다(판단 6) */
    if(writing(t)&&!(w.wdFresh&&w.wdFresh.refresh)){ spawn(t.url, insertAt(tabs, t.id), false, 'link'); return; }
    t.news=false;cover(t);draw();focusSlot(t);
    try{ w.wdFresh.check('bar', true); }catch(e){}
  }

  /* 새 칸 — at 자리에. behind 면 앞 칸을 두고 뒤에. 알림 바탕은 링크로 옮겨 간 칸·뒤에 연 칸만(판단 23) */
  function spawn(u, at, behind, how){
    var t=create(u, at);
    t.born=++clock;
    mount(t, u, 'ask');
    if(behind){ draw();save();cap(); }else show(t.id, how);
    if(behind||how!=='menu')flash(t);
    return t.id;
  }
  /* 모든 칸 이동의 한 길 — how: 'link'(그냥 클릭·스크립트 이동) | 'menu'(레일·g 키) | 'behind'(가운데·Ctrl+클릭) */
  D.open=function(url, how){
    how=how||'link';
    var u=norm(url), from=frontId;
    var d=decide(tabs.map(rec), frontId, u, how, menu), t;
    if(d.act==='new')return spawn(u, insertAt(tabs, frontId), d.behind, how);
    t=tabById(d.id);
    if(!t)return null;
    if(d.act==='stay'||d.act==='nav'){ go(t, u, 'push'); draw(); }
    if(t.id!==from){ show(t.id, how); if(how!=='menu')flash(t); }
    return t.id;
  };
  /* 칸 하나를 n 단계 되돌린다(판단 22) — Alt+←·단추 3·화면의 history.back()·go(-n) 이 모두 이 길이다. 같은 문서에서 쌓은 것
     (겹침 시트·조각, past)을 먼저, 그다음 앞 문서 주소(back). 모자라면 아무것도 안 한다(브라우저의 go 와 같다).
     브라우저 기록을 되돌리지 않는다: Chrome 은 iframe 의 navigation.back()·traverseTo() 도 합쳐진 기록의 그 단계로 되돌려 그 뒤에
     다른 칸이 쌓은 것까지 걷는다(2026-12-08 실측, tests/live/desk.mjs 단계 13).
     문서가 바뀌는 되돌리기인데 쓰던 글이 있으면 그 칸과 더미를 그대로 두고 닿을 주소를 새 칸으로 연다(판단 6) — 앞으로 가기가 없어 덮으면
     되찾을 길이 없다. 뒤 칸의 화면이 스스로 부른 것이면 새 칸도 뒤에 둔다 */
  function stepBack(t, n){
    var r=t?unwind(t, n):null;
    if(!r||r.took<n)return false;
    if(!r.p&&r.u!==null&&!onlyHash(t, slotHref(r.u))&&writing(t)){ spawn(r.u, insertAt(tabs, t.id), t.id!==frontId, 'link'); return true; }
    t.past=r.past;t.back=r.back;
    if(r.p)rewind(win(t), r.p);else if(r.u!==null){ go(t, r.u, 'back'); draw(); }
    return true;
  }
  /* n 단계를 거스르면 무엇이 남고 어디에 서는가 — 되돌리기(stepBack)와 칸 창의 history.length 가 같이 쓰는 셈이다. 주소가 바뀐 같은 문서
     push 는 past 와 back 에 짝으로 서지만 한 단계다. took 은 실제로 거스를 수 있는 수(n 보다 작으면 모자란다) */
  function unwind(t, n){
    var w=win(t), r={past:t.past.slice(), back:t.back.slice(), p:null, u:null, took:0};
    for(;r.took<n;r.took++){
      if(w&&r.past.length){ r.p=r.past.pop(); if(r.p.moved&&r.back[r.back.length-1]===norm(r.p.href))r.back.pop(); }
      else if(r.back.length){ r.p=null; r.u=r.back.pop(); }
      else break;
    }
    return r;
  }
  /* 같은 문서 안 되돌리기 — 주소·상태를 앞엣것으로 바꿔 적고, 브라우저가 쏘는 차례대로 popstate → 스크롤 → hashchange */
  function rewind(w, p){
    var old=w.location.href;
    w.history.replaceState(p.state, '', p.href);
    w.dispatchEvent(new w.PopStateEvent('popstate', {state:w.history.state}));
    if(w.history.scrollRestoration!=='manual')w.scrollTo({left:p.x, top:p.y, behavior:'instant'});
    if(old.split('#')[1]!==p.href.split('#')[1])w.dispatchEvent(new w.HashChangeEvent('hashchange', {oldURL:old, newURL:p.href}));
  }
  D.back=function(){ return stepBack(tabById(frontId), 1); };
  D.tabs=function(){
    return tabs.map(function(t){
      return {id:t.id, key:t.key, url:t.url, seen:t.seen, rest:t.rest||null, dirty:D.dirty(t.id), name:t.name, loading:!!t.loading};
    });
  };
  D.front=function(){ return frontId; };

  /* ── 누름 ── */
  function linkOf(el){
    var a=el&&el.closest?el.closest('a[href]'):null;
    return a&&typeof a.href==='string'?a:null;
  }
  /* 셸이 칸으로 받는 링크인가 — 같은 출처·자기 창 대상·내려받기 아님 */
  function routable(a){
    var tg=(a.getAttribute('target')||'').toLowerCase();
    if(tg&&tg!=='_self')return false;
    if(a.hasAttribute('download'))return false;
    var raw=a.getAttribute('href')||'';
    if(!raw||raw.charAt(0)==='#')return false;
    try{ var x=new URL(a.href); return x.origin===location.origin; }catch(e){ return false; }
  }
  function isBack(e){
    return (e.key==='BrowserBack')||(e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&e.key==='ArrowLeft');
  }
  function charOf(e){
    var k=e.key||'';
    if(k.length===1){ var c=k.charCodeAt(0); if(c>=32&&c<127)return k.toLowerCase(); }
    var code=e.code||'';
    if(code.indexOf('Key')===0&&code.length===4)return code.charAt(3).toLowerCase();
    if(code==='Slash')return e.shiftKey?'?':'/';
    return '';
  }

  /* 칸 문서를 받는다 — `web/slot.js` 가 칸 머리 맨 앞에서 부른다. 문서는 이제 실리기 시작했다(DOMContentLoaded 에 landed) */
  D.adopt=function(w){
    var t=byWin(w);
    if(t&&hook(t, w)){ var was=t.slow; calm(t); t.loading=true; if(was)draw(); }
  };
  /* 칸 문서에 손잡이를 단다 — 이동 가로채기·뒤로·제출 뒤 착지 표시. 문서 하나에 한 번이고, 이미 달았으면 false.
     `slot.js` 가 없는 같은 출처 문서(안내서 html — 문서 CSP 가 바깥 스크립트를 막는다)는 다 실린 때 landed 가 부른다 */
  function hook(t, w){
    if(w.__wdDeskAdopted)return false;
    w.__wdDeskAdopted=1;
    if(D.bar)D.bar.hook(w);                          /* 상태 표시줄(`statusbar.js`) — 화면 손잡이보다 먼저 달려야 열린 판의 Esc 를 먼저 받는다 */
    var doc=w.document;
    Object.defineProperty(doc, 'hidden', {configurable:true, get:function(){ return hid(t); }});
    Object.defineProperty(doc, 'visibilityState', {configurable:true, get:function(){ return hid(t)?'hidden':'visible'; }});
    cover(t);
    /* 앱 창이 가려지고 돌아오는 것은 브라우저가 칸마다 쏜다 — 뒤 칸은 내내 가려져 있었으니 안 들린다 */
    w.addEventListener('visibilitychange', function(e){ if(e.isTrusted&&t.id!==frontId)e.stopImmediatePropagation(); }, true);
    w.addEventListener('focus', plug);w.addEventListener('blur', plug);w.addEventListener('focus', seen);
    ['input', 'change', 'click'].forEach(function(n){ w.addEventListener(n, soon, true); });
    /* 화면이 떠남을 막아(`beforeunload`) 사람이 「머무르기」를 고르면 이동이 없던 일이 된다 — 브라우저가 알려 주지 않으니 시계만 걷는다 */
    w.addEventListener('beforeunload', function(e){ if(e.isTrusted)setTimeout(function(){ if(e.defaultPrevented&&win(t)===w){ calm(t); t.loading=false; draw(); } }, 0); });
    /* 다시 싣기는 같은 기록 칸이라 상태(history.state)가 남는다 — 쌓은 것도 남긴다. 그 밖의 새 문서는 비운다 */
    var act=w.navigation&&w.navigation.activation;
    if(!act||act.navigationType!=='reload')t.past=[];
    /* 스크립트로 보낸 제출 뒤의 착지 — 그 칸에 머문다(판단 29). 제출 사건 뒤 처음 끝난 fetch POST 하나에만 묶고, 화면이 가로챈
       제출(`defaultPrevented`)만 LAND_MS 를 켠다(브라우저가 낸 제출은 navigate 의 formData·sourceElement 로 안다). 이동 하나가 나면
       걷는다. 키·누름 손잡이가 그 자리에서 옮긴 것(g+글자·검색 결과)은 글을 보낸 바로 뒤라도 착지가 아니다 — hand 는 그 사건이
       도는 동안만 선다. 제출도 키·누름에서 나므로 제출 사건이 hand 를 내린다 */
    var hand=0, key='';
    function unmark(){ w.__wdDeskSubmitted=0;w.__wdDeskSubmitAt=0;w.__wdDeskPostAt=0; }
    function byHand(e){ var n=++hand; key=e.type==='keydown'?charOf(e):''; setTimeout(function(){ if(hand===n)hand=0; }, 0); }
    /* g+글자 이동인가 — 글자 키가 도는 자리에서 이 문서의 메뉴 줄 가운데 하나의 주소로 옮긴다. 메뉴 누름과 같다(판단 7·23). 어느 글자가 어느
       줄인지는 `keys.js` 만 안다 — 여기서는 주소로 알아본다 */
    function chorded(url){
      return !!hand&&/^[a-z0-9,.;]$/.test(key)&&Array.prototype.some.call(doc.querySelectorAll('a.ditem'), function(a){ return a.href===url; });
    }
    /* 보내는 중인 쓰기 — 그동안은 쉬게 하지도 셸을 새로 읽지도 않는다(요청이 끊긴다). XHR 은 화면이 그림을 올릴 때만 쓴다 */
    function sent(){ if(win(t)===w&&w.document===doc&&t.posts>0)t.posts--; }
    var X=w.XMLHttpRequest&&w.XMLHttpRequest.prototype, xs=X&&X.send;
    if(xs)X.send=function(){ t.posts++; this.addEventListener('loadend', sent, {once:true}); return xs.apply(this, arguments); };
    var f=w.fetch;
    if(typeof f==='function'){
      w.fetch=function(input, init){
        var m=String((init&&init.method)||(input&&input.method)||'GET').toUpperCase();
        if(m==='GET'&&/\/fresh\?since=/.test(String((input&&input.url)||input)))return w.Promise.resolve(new w.Response(null, {status:304}));   /* 셸이 듣는다 */
        var p=f.apply(w, arguments);
        if(m!=='GET'&&m!=='HEAD')t.posts++;
        function done(){ sent(); if(w.__wdDeskSubmitted){ w.__wdDeskSubmitted=0; w.__wdDeskPostAt=Date.now(); } }
        if(m!=='GET'&&m!=='HEAD'&&p&&p.then)p.then(done, done);
        return p;
      };
    }
    w.addEventListener('submit', function(){ hand=0;w.__wdDeskSubmitted=1;w.__wdDeskPostAt=0;w.__wdDeskSubmitAt=Date.now(); }, true);
    w.addEventListener('submit', function(e){ if(!e.defaultPrevented)w.__wdDeskSubmitAt=0; });   /* 화면 손잡이가 다 돈 뒤 */
    w.addEventListener('keydown', byHand, true);
    w.addEventListener('click', byHand, true);
    /* 화면이 직접 부르는 history.back()·go(-n)(대화 머리 ‹·미디어·시트·예약 창·문서 「목록」)은 그 칸만 되돌린다. 브라우저처럼 한 박자
       뒤에 돈다. length 도 그 칸 것으로 — 화면은 돌아갈 곳이 있는지 이것으로 보고 없으면 링크로 간다 */
    var H=w.history, hgo=H.go;
    function later(n){ setTimeout(function(){ if(win(t)===w&&w.document===doc)stepBack(t, n); }, 0); }
    H.back=function(){ later(1); };
    H.go=function(n){ if(+n<0)later(-n);else hgo.apply(H, arguments); };
    Object.defineProperty(H, 'length', {configurable:true, get:function(){ return 1+unwind(t, Infinity).took; }});
    var pend=null;
    if(w.navigation&&w.navigation.addEventListener){
      w.navigation.addEventListener('navigate', function(e){
        /* 같은 문서 push — 떠나는 자리를 적어 둔다(되돌리기가 돌려놓을 주소·상태·스크롤) */
        pend=e.navigationType==='push'&&e.destination.sameDocument?{href:w.location.href, state:w.history.state, x:w.scrollX, y:w.scrollY}:null;
        if(w.__wdDeskPass)return;
        /* 셸을 안 거치는 문서 이동(다시 싣기·POST 제출)도 싣는 중이다. 못 열면 이 화면을 다시 싣는다 — 제출 주소는 GET 으로 못 연다 */
        if(!e.destination.sameDocument&&!e.downloadRequest&&(e.navigationType==='reload'||e.formData)){ t.mode=null; begin(t, t.url, e.formData?'post':''); }
        if(!e.cancelable)return;
        if(e.navigationType==='traverse'||e.navigationType==='reload')return;   /* 되돌리기·다시 싣기는 막지 않는다 */
        if(e.destination.sameDocument||e.hashChange||e.downloadRequest)return;
        if(e.formData)return;                                                     /* 폼 제출(POST) — 막을 수 없는 몸통이라 그대로, 착지는 그 칸 */
        var now=Date.now(), url=e.destination.url, x;
        try{ x=new URL(url); }catch(er){ return; }
        if(x.origin!==location.origin){ e.preventDefault(); window.open(url, '_blank', 'noopener'); return; }   /* 다른 출처는 칸 밖 */
        var src=e.sourceElement||null;
        if(src&&(src.tagName==='FORM'||src.form)){                               /* GET 폼 — 그 칸에서, 기록 없이(replace) */
          unmark();e.preventDefault();
          setTimeout(function(){ go(t, norm(url), 'push'); }, 0);
          return;
        }
        /* 그 칸에 머무는 이동(판단 29) — 폼 제출 사건 직후 스크립트가 이어 보낸 것, 스크립트로 보낸 제출(fetch POST) 바로 뒤의
           착지, 뒤 칸이 스스로 옮기는 것. 칸 표시를 붙여(안 붙이면 레일이 한 겹 더 선다) replace 로 옮긴다(통과시키면 위층 기록이 쌓인다) */
        var landing=!e.userInitiated&&!hand&&((w.__wdDeskSubmitAt&&now-w.__wdDeskSubmitAt<LAND_MS)
          ||(w.__wdDeskPostAt&&now-w.__wdDeskPostAt<POST_MS));
        unmark();
        if(landing||t.id!==frontId){
          e.preventDefault();
          setTimeout(function(){ go(t, norm(url), 'push'); }, 0);
          return;
        }
        var how=chorded(url)?'menu':'link';
        e.preventDefault();
        setTimeout(function(){ D.open(url, how); }, 0);
      });
      w.navigation.addEventListener('currententrychange', function(e){
        if(e.navigationType==='push'&&pend){
          pend.moved=norm(pend.href)!==norm(w.location.href);
          stack(t, pend);
        }
        pend=null;
        /* 실리는 중의 replaceState(`docs_back.js` 가 깊이를 다는 것 등)는 landed 에 맡긴다 — 여기서 주소를 먼저 옮기면 앞 주소가 더미에 안 쌓인다 */
        if(w.__wdDeskLanded)moved(t, e.navigationType);
      });
    }
    /* Ctrl·Meta+클릭·가운데 클릭 — 뒤에 새 칸(판단 8). 창(window)에서 받아 화면 자신의 손잡이가 먼저 돈다 */
    function aside(e){
      if(e.defaultPrevented||e.shiftKey||e.altKey)return;
      var mid=e.type==='auxclick'&&e.button===1, mod=e.type==='click'&&e.button===0&&(e.ctrlKey||e.metaKey);
      if(!mid&&!mod)return;
      var a=linkOf(e.target);
      if(!a||!routable(a))return;
      e.preventDefault();
      D.open(a.href, 'behind');
    }
    w.addEventListener('click', aside);
    w.addEventListener('auxclick', aside);
    w.addEventListener('keydown', function(e){ if(isBack(e)){ e.preventDefault(); D.back(); } }, true);
    w.addEventListener('mousedown', function(e){ if(e.button===3)e.preventDefault(); }, true);
    w.addEventListener('mouseup', function(e){ if(e.button===3){ e.preventDefault(); D.back(); } }, true);
    doc.addEventListener('DOMContentLoaded', function(){ landed(t); });
    return true;
  }

  /* ── 셸 키(판단 34) — s(상태 표시줄)는 셸이 하고, 셸에 포커스가 있을 때 g+글자·/·?·p·Ctrl+K·Shift 두 번은 앞 칸 문서로 포커스를 옮기고 같은 키를 그 문서에
     다시 쏜다(keys.js 는 isTrusted 를 보지 않는다). 칸 줄의 ←·→·Home·End 는 탭 목록 관례로 칸을 바꾸고 포커스는 칸 줄에 남는다 ── */
  function relay(evs){
    var t=tabById(frontId), w=win(t);
    if(!w)return;
    focusSlot(t);
    var d=w.document, tg=d.activeElement||d.body;
    /* 칸의 포커스가 입력란이면 글자가 그 칸에 찍히거나 키 층의 입력란 가드에 먹힌다 — 놓고 본문에 쏜다 */
    if(tg&&tg!==d.body&&(/^(INPUT|TEXTAREA|SELECT)$/.test(tg.tagName)||tg.isContentEditable)){
      try{ tg.blur(); }catch(e){}
      tg=d.body;
    }
    for(var i=0;i<evs.length;i++){
      var o=evs[i];
      try{
        tg.dispatchEvent(new w.KeyboardEvent(o.type, {key:o.key, code:o.code, shiftKey:!!o.shiftKey, ctrlKey:!!o.ctrlKey,
          metaKey:!!o.metaKey, altKey:!!o.altKey, bubbles:true, cancelable:true, composed:true}));
      }catch(e){}
    }
  }
  var sh={last:0, held:false, other:false};
  function shellKeys(){
    document.addEventListener('keydown', function(e){
      if(askBox.open)return;                 /* 확인 창이 선 동안은 창의 것이다 */
      if(e.key==='Shift'){ if(!sh.held){ sh.held=true; sh.other=false; } return; }
      sh.last=0;if(sh.held)sh.other=true;
      if(e.defaultPrevented||e.isComposing)return;
      if(isBack(e)){ e.preventDefault(); D.back(); return; }
      var tab=e.target&&e.target.closest?e.target.closest('#desk-strip [role=tab]'):null;
      if(tab&&!e.altKey&&!e.ctrlKey&&!e.metaKey){
        var i=-1;
        for(var j=0;j<tabs.length;j++)if(tabs[j].id===tab.getAttribute('data-id'))i=j;
        var n=-1;
        if(e.key==='ArrowRight')n=(i+1)%tabs.length;
        else if(e.key==='ArrowLeft')n=(i-1+tabs.length)%tabs.length;
        else if(e.key==='Home')n=0;
        else if(e.key==='End')n=tabs.length-1;
        if(n>=0&&tabs[n]){ e.preventDefault(); show(tabs[n].id,'key'); return; }
        if(e.key==='Enter'||e.key===' '){ e.preventDefault(); focusSlot(tabById(frontId)); return; }
        if(e.key==='Delete'){ e.preventDefault(); shut(tab.getAttribute('data-id')); return; }
      }
      var c=charOf(e), mod=e.ctrlKey||e.metaKey;
      /* s — 상태 표시줄(#20109)은 셸 것이라 칸으로 넘기지 않는다. 단축키 끔은 앞 칸에 키 층(`_hk`)이 없는 것으로 안다. 반복은 버린다 — 칸에서
         s 를 누르고 있으면 판이 포커스를 쥔 뒤의 반복이 여기로 와 다시 닫는다 */
      if(c==='s'&&!mod&&!e.altKey&&D.bar&&(win(tabById(frontId))||{})._hk){ e.preventDefault(); if(!e.repeat)D.bar.toggle(); return; }
      var fwd=(!mod&&!e.altKey&&(c==='g'||c==='/'||c==='?'||(c==='p'&&!e.repeat)))||(mod&&!e.altKey&&!e.shiftKey&&c==='k');
      if(!fwd)return;
      e.preventDefault();
      relay([{type:'keydown', key:e.key, code:e.code, shiftKey:e.shiftKey, ctrlKey:e.ctrlKey, metaKey:e.metaKey, altKey:e.altKey}]);
    }, true);
    document.addEventListener('keyup', function(e){
      if(e.key!=='Shift'||askBox.open)return;
      sh.held=false;
      if(sh.other||e.isComposing){ sh.other=false; sh.last=0; return; }
      var now=Date.now();
      if(sh.last&&now-sh.last<350){
        sh.last=0;
        var S={type:'keydown', key:'Shift', code:'ShiftLeft', shiftKey:true}, U={type:'keyup', key:'Shift', code:'ShiftLeft'};
        relay([S,U,S,U]);
        return;
      }
      sh.last=now;
    }, true);
  }

  /* ── 셸 누름 — 칸 줄·레일·FAB ── */
  function shellPress(){
    strip.addEventListener('mousedown', function(e){
      /* 탭을 마우스로 누르면 포커스는 칸 문서로 간다(판단 34) — 탭이 포커스를 빼앗지 않게 */
      if(e.button===0&&e.target.closest('[role=tab]'))e.preventDefault();
    });
    strip.addEventListener('click', function(e){
      var tab=e.target.closest('[role=tab]');
      if(!tab)return;
      var id=tab.getAttribute('data-id');
      if(e.target.closest('.x')){ e.preventDefault(); shut(id); return; }
      show(id,'mouse');
    });
    strip.addEventListener('auxclick', function(e){
      var tab=e.button===1&&e.target.closest('[role=tab]');
      if(!tab)return;
      e.preventDefault();shut(tab.getAttribute('data-id'));
    });
    function press(e){
      if(e.defaultPrevented)return;
      var snd=e.type==='click'&&e.target.closest&&e.target.closest('.fab [data-ss-open]');
      if(snd){ fabAct(snd); return; }
      var a=linkOf(e.target);
      if(!a)return;
      var fab=a.closest('.fab');
      if(fab&&e.type==='click'&&e.button===0){ e.preventDefault(); fabAct(a); return; }
      if(a.hasAttribute('data-wd-help')){
        if(e.type!=='click'||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey)return;
        e.preventDefault();
        relay([{type:'keydown', key:'?', code:'Slash', shiftKey:true}]);
        return;
      }
      if(!routable(a)||e.shiftKey||e.altKey)return;
      var mid=e.type==='auxclick'&&e.button===1, behind=mid||(e.type==='click'&&(e.ctrlKey||e.metaKey));
      if(!behind&&(e.type!=='click'||e.button!==0))return;
      e.preventDefault();
      var tog=document.getElementById('mtog');
      if(tog)tog.checked=false;
      D.open(a.href, behind?'behind':(a.closest('aside.drawer')?'menu':'link'));
    }
    document.addEventListener('click', press);
    document.addEventListener('auxclick', press);
    document.addEventListener('mousedown', function(e){ if(e.button===3)e.preventDefault(); }, true);
    document.addEventListener('mouseup', function(e){ if(e.button===3){ e.preventDefault(); D.back(); } }, true);
    /* 레일 접기 손잡이(1180 이상) — 화면의 `navfold.js` 와 같은 토글·같은 기억(`wd.navfold`) */
    var fold=document.querySelector('.dfold');
    if(fold)fold.addEventListener('click', function(){
      var on=document.documentElement.classList.toggle('navfold');
      try{ if(on)localStorage.setItem('wd.navfold','1');else localStorage.removeItem('wd.navfold'); }catch(e){}
      fold.setAttribute('aria-label', on?'메뉴 펼치기':'메뉴 접기');
    });
  }
  /* 빠른 액션(판단 26) — 「새 이슈」는 앞 칸에 새 이슈 판이 있으면 그 판, 없으면 이슈 목록 칸을 메뉴 누름으로 불러 실린 뒤 판을
     연다. 「인박스에 던지기」는 링크 누름, 「맨위로」는 앞 칸, 「화면 보내기」(#20110)는 앞 칸을 찍고 창이 그 칸 안에 선다 */
  function fabAct(a){
    var tog=document.getElementById('fabtog');
    if(tog)tog.checked=false;
    var t=tabById(frontId), w=win(t);
    if(a.hasAttribute('data-ss-open')){ shoot(t, w); return; }
    if(a.hasAttribute('data-wd-new')){
      try{ if(w&&w.WdNewIssue&&w.WdNewIssue.open){ focusSlot(t); w.WdNewIssue.open(); return; } }catch(e){}
      var id=D.open(/*app*/'/issues', 'menu'), n=tabById(id);
      if(n)whenLanded(n, function(nw){ if(nw&&nw.WdNewIssue&&nw.WdNewIssue.open){ focusSlot(n); nw.WdNewIssue.open(); } });
      return;
    }
    if(a.classList.contains('fabtop')){ try{ if(w)w.scrollTo(0,0); }catch(e){} focusSlot(t); return; }
    if(routable(a))D.open(a.href, 'link');
  }

  /* 화면 보내기(#20110) — 앞 칸에서 연다. 못 열면 까닭을 칸 줄 밑 줄에 적는다. nosend — 지금 선 줄의 {id: 칸, why} 로, 칸을 바꾸거나 그 칸에 새 문서가 서면 걷힌다 */
  var nosend=null;
  function shoot(t, w){
    var n=w&&w.wdScreenSend, why='';
    if(t&&t.loading)why='칸을 아직 여는 중이다. 다 열리면 다시 누른다.';
    else if(!n||t.fail)why='이 칸의 화면은 보낼 수 없다. 관제소 화면이 열린 칸에서 누른다.';
    else{ focusSlot(t); if(!n.press())why='이 칸에 다른 창이 떠 있다. 그 창을 닫고 다시 누른다.'; }
    nosend=why?{id:frontId, why:why}:null;
    draw();
  }

  /* 알림을 눌렀다(#20043) — 서비스 워커(`web/sw.js` `openUrl`)는 위층 창에만 묻는다. 지금 화면은 보던 화면 위에 판을 덮지만(`noteover.js`)
     셸은 칸이 그 몫을 한다: 그 주소의 칸이 있으면 앞으로, 없으면 새 칸. 보던 칸과 쓰던 글은 그대로다. 답을 안 하면 워커가 셸째 옮긴다 */
  function seen(){
    var c=navigator.serviceWorker&&navigator.serviceWorker.controller;
    if(c&&document.visibilityState==='visible'&&document.hasFocus())c.postMessage({type:'wd-seen'});
  }
  function noted(url){
    var x=new URL(url, location.href);
    if(x.origin!==location.origin||(x.pathname+'/').indexOf(base()+'/')!==0)return false;
    var u=norm(x.href), bare=u.split('#')[0], t=latest(tabs, function(t){ return t.url.split('#')[0]===bare; });
    if(!t){ spawn(u, insertAt(tabs, frontId), false, 'link'); return true; }
    if(t.url!==u&&u!==bare){ if(!onlyHash(t, slotHref(u))&&writing(t)){ spawn(u, insertAt(tabs, t.id), false, 'link'); return true; } go(t, u, 'push'); }
    else if(u!==bare){ var w=win(t); if(w)w.dispatchEvent(new w.Event('hashchange')); }   /* 같은 조각을 또 눌렀다 — 화면이 그 자리로 다시 간다 */
    if(t.id!==frontId){ show(t.id, 'link'); flash(t); }else draw();
    return true;
  }
  function notes(){
    var sw=navigator.serviceWorker;
    if(!sw)return;
    window.addEventListener('focus', seen);window.addEventListener('pageshow', seen);
    sw.addEventListener('message', function(e){
      if(!e.data||e.data.type!=='wd-over'||!e.ports[0])return;
      var ok=false;
      try{ ok=noted(String(e.data.url||'')); }catch(x){ ok=false; }
      e.ports[0].postMessage(ok);
    });
  }

  /* ── 뜨기(판단 17·21·35) ── */
  function boot(){
    var b=document.body;
    if(!b||!b.classList.contains('desk'))return;
    target=norm((b.getAttribute('data-desk-target')||'/').split('#')[0]+location.hash);   /* 조각(`#L10`·`#dec`)은 서버에 안 간다 — 여기서 잇는다 */
    brand=document.title;
    /* 셸은 설치형 앱 창·고운 포인터·폭 768 이상에서만 선다 — 하나라도 아니면 지금 화면으로 한 번 갈아탄다(갈림길 2) */
    var fit=false;
    try{ fit=matchMedia('(display-mode: standalone)').matches&&matchMedia('(pointer:fine)').matches&&innerWidth>=768; }catch(e){ fit=false; }
    if(!fit){
      var x=new URL(base()+target, location.origin);
      x.searchParams.set('desk','0');
      location.replace(x.pathname+x.search+x.hash);
      return;
    }
    try{ menu=JSON.parse(b.getAttribute('data-desk-menu')||'[]'); }catch(e){ menu=[]; }
    if(!Array.isArray(menu))menu=[];
    strip=document.getElementById('desk-strip');
    slots=document.getElementById('desk-slots');
    if(!strip||!slots)return;
    seq=b.getAttribute('data-fresh-seq')||'';bootId=b.getAttribute('data-fresh-boot')||'';
    build();
    var o=load();
    if(o){
      for(var i=0;i<o.tabs.length;i++){
        var r=o.tabs[i];
        if(!r||typeof r.url!=='string'||typeof r.id!=='string'||tabById(r.id))continue;
        var t=create(norm(r.url), tabs.length, r.id, +r.seen||0);
        t.rest=r.rest||null;t.place=r.place||null;
        if(Array.isArray(r.back))t.back=r.back.filter(function(u){ return typeof u==='string'; }).map(norm).slice(-BACK_MAX);
        var m=/^t(\d+)$/.exec(r.id);
        if(m&&+m[1]>=nextNo)nextNo=+m[1]+1;
        if(t.seen>clock)clock=t.seen;
      }
    }
    var fr=tabs.length?tabById(o.front)||tabs[0]:create(target, 0);
    frontId=fr.id;
    if(fr.rest){ fr.place=fr.rest; fr.rest=null; }
    /* 상한을 넘긴 채 새로 읽혔으면(쓰는 중이라 남겼던 칸들) 싣기 전에 쉬게 한다 */
    cap();
    tabs.forEach(function(x){ if(!x.rest)mount(x, x.url); });
    show(fr.id,'none');
    /* 새로 읽기가 아니라 다른 주소로 들어왔다 — 위층에 적었던 앞 칸 주소와 견준다 */
    if(target!==norm(topOf(fr.url)))D.open(target, 'link');
    shellKeys();shellPress();notes();
    /* 창을 닫거나 새로 읽을 때 — 쓰던 칸이 하나라도 있으면 브라우저가 묻게 하고(판단 24 — 닫은 보내기 창에 남은 글은 새로 읽어도 돌아오고, 셸 밖에서도 안 묻는다), 살아 있는 칸의 자리를 적는다(새로 읽으면 돌아온다) */
    window.addEventListener('beforeunload', function(e){
      save(true);
      if(tabs.some(function(t){ return writing(t)&&losing(t); })){ e.preventDefault(); e.returnValue=''; }
    });
    document.addEventListener('visibilitychange', plug);
    window.addEventListener('focus', plug);window.addEventListener('blur', plug);
    poll(true);
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
