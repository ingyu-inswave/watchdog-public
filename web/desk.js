/* 한 창 여러 칸 셸(이슈 #20088) — 셸 문서(`desk.render_shell`)만 싣는다.
   설계 정본은 specs/2026-12-08-mdi-20088-mockups/decisions.md(판단 4~8·13~16·21~24·27~34·36·38·39),
   나란히 보기는 그 아래 split/decisions.md(판단 42~66).
   칸 기록: {id, key, url, seen, rest: null | {url, anchor: {id?|key?|iid?, dy, y}, open: [...]}, dirty}
     key  — 칸 열쇠(keyOf). url — 접두 뗀 앱 주소(질의 포함). seen — 앞에 선 차례(클수록 최근).
     rest — 쉬는 칸이 돌려놓을 것(판단 39), 살아 있으면 null. dirty — 쓰던 글이 있다(쉬게 하지 않는다).
   DOM 없는 판정은 D.pure 에 모았다 — tests/test_desk_js.py 가 node 로 `window` 하나만 두고 싣는다. 그래서 순수 부분은
   싣는 때에 DOM·브라우저 전역을 만지지 않는다(`window.WD_BASE` 는 부를 때 읽는다). DOM 연결은 그 아래에 더한다.
   폰 단계 셸과 뜻이 같은 판정·갈고리(주소 떼기·칸 열쇠·자리 표지·되돌리기 셈, history·push 갈고리, 쓰던 글, 재는 줄)는 공용 파일
   `web/pane.js`(`window.wdPane`, 이슈 #20200 판 2)에 있다 — 이 파일 앞에 이어 붙어 실린다(`ui.DESK_JS_URL`). */
(function(){
  var D=window.wdDesk=window.wdDesk||{};
  var WP=window.wdPane, rel=WP.pure.rel, pathOf=WP.pure.pathOf, menuPath=WP.pure.menuPath, keyOf=WP.pure.keyOf, apart=WP.pure.apart, aroundNo=WP.pure.aroundNo;
  var labelOf=WP.pure.labelOf, anchorOf=WP.pure.anchorOf, anchorEl=WP.pure.anchorEl, unwindCore=WP.pure.unwindCore;

  /* ── 순수 판정 ── */
  var CAP=8;                        /* 살아 있는 칸 상한(9절 손맛 값) */
  var MAX=3, MIN_W=400;             /* 나란히 볼 수 있는 가장 많은 칸 수와 칸 하나의 최소 폭(px, 판단 43) */

  /* 누름 규칙이 견주는 칸 열쇠 — 나란히 보기(split)에서만 이슈가 번호까지 갈린다(판단 49) */
  function seatKey(url, menu, split){
    var m=split?/^\/issues\/(\d+)(\/|$)/.exec(pathOf(url)):null;
    return m?'issue:'+m[1]:keyOf(url, menu);
  }

  function find(tabs, id){
    for(var i=0;i<tabs.length;i++)if(tabs[i].id===id)return tabs[i];
    return null;
  }
  function latest(tabs, keep){         /* keep(t) 를 지나는 칸 가운데 seen 최댓값 */
    var best=null;
    for(var i=0;i<tabs.length;i++){var t=tabs[i];if(keep(t)&&(!best||(t.seen||0)>(best.seen||0)))best=t;}
    return best;
  }
  function isMenuPress(u, menu){      /* 메뉴 경로와 똑같은 주소(질의·조각 없음)는 메뉴 누름이다(갈림길 3) */
    for(var i=0;i<(menu||[]).length;i++)if(menuPath(menu[i])===u)return true;
    return false;
  }

  /* 이슈 한 건 주소의 번호(문자열). 이슈 한 건이 아니면 null — 이슈 둘레(#20806)도 null 이다. 가운데가 옮겨 다녀 그 번호의 탭이 아니다 */
  function gIssueNo(url){ var m=aroundNo(url)?null:/^\/issues\/(\d+)(\/|$)/.exec(pathOf(url));return m?m[1]:null; }

  var ISSUE_TABS=[/*app*/'/skyline', /*app*/'/river', /*app*/'/map'];      /* 서버 `desk._ISSUE_TABS` 와 같은 표 — 메뉴 칸이 없는 이슈 탭(이슈 #20906) */
  /* 칸 열쇠 → 켜질 메뉴 줄과 아이콘의 열쇠 — 이슈 한 건과 이슈 화면의 다른 주소 탭은 「이슈」다 */
  function railKey(key){ return key==='issue'||ISSUE_TABS.indexOf(key)>=0?/*app*/'/issues':key; }
  /* 칸 열쇠는 갈려도 화면 하나인 주소의 이름(없으면 '') — 이슈 화면의 안쪽 탭(작업·끝남·만든 순은 `/issues`, 스카이라인은 `/skyline`,
     최근 2주는 `/river`, 전체 지도는 `/map`)과 일정의 상세(`/calendar/event/<id>`). 앞 칸에서 바뀐다(이슈 #20682) */
  function screenOf(url){
    var p=pathOf(url);
    if(p==='/'||p===/*app*/'/issues'||ISSUE_TABS.indexOf(p)>=0)return 'issues';
    return p===/*app*/'/plan'||p.indexOf(/*app*/'/calendar/event/')===0?'plan':'';
  }

  /* 누름 규칙(판단 5·6·7·28·74·86, 설계 5.2) — how: 'link'(그냥 클릭) | 'menu'(레일·g 키) | 'behind'(가운데·Ctrl+클릭).
     돌려주는 act: 'stay'(앞 칸 안에서 옮긴다) · 'front'(그 칸을 있는 그대로 앞으로) · 'nav'(그 칸을 이 주소로 옮겨 앞으로) ·
     'new'(새 칸 — behind 면 앞 칸을 두고 뒤에) · 'flash'(뒤에 열려는 것이 이미 열려 있다 — 새 탭 없이 그 탭만 깜빡인다).
     이슈 주소는 번호로만 견준다 — 같은 번호 탭은 어느 묶음에 있든 하나다(판단 74, 10절 물음 2: 같은 번호 먼저). 탭 기록의 multi 는
     「2~3칸 묶음에 들었나」다. 지금 칸이 아닌 이슈 칸은 다른 번호로 빌리지 않는다(결정 20156.14). 이슈가 아니면 판 1 규칙 그대로다 */
  function decide(tabs, frontId, url, how, menu){
    tabs=tabs||[];
    var u=rel(url), no=gIssueNo(u), pic=aroundNo(u), front=find(tabs, frontId), mate=!!front&&!!(gIssueNo(front.url)||aroundNo(front.url));
    function numbered(t){ return gIssueNo(t.url)===no; }
    function pictured(t){ return aroundNo(t.url)===pic; }
    if(how==='behind'){                                   /* 이슈는 같은 번호, 그 밖은 주소가 같은 탭(지금 칸이어도) */
      var open=latest(tabs, no?numbered:pic?pictured:function(t){ return rel(t.url)===u; });
      return open?{act:'flash', id:open.id}:{act:'new', behind:true};
    }
    var NEW={act:'new', behind:false};
    var inner=!!front&&!!screenOf(u)&&screenOf(u)===screenOf(front.url), rail=how==='menu';
    if(how!=='menu'&&isMenuPress(u, menu))how='menu';
    if(pic){                                              /* 이슈 둘레 — 이슈에서 부르면 그 칸에서 열린다(뒤로 한 번이 그 이슈다). 뒤의 이슈 칸은 안 빌린다 */
      if(mate)return front.dirty?NEW:{act:'stay', id:front.id, behind:false};
      var seen=latest(tabs, pictured);
      return seen?{act:'front', id:seen.id, behind:false}:NEW;
    }
    if(no){
      var mine=front&&numbered(front)?front:latest(tabs, numbered);
      if(mine&&mine===front)return {act:front.dirty?'front':'stay', id:front.id, behind:false};   /* 쓰던 글이면 면을 안 바꾼다(10절 물음 1) */
      if(mine)return {act:how==='menu'||rel(mine.url)===u||/^\/issues\/\d+$/.test(u)||mine.dirty?'front':'nav', id:mine.id, behind:false};
      if(mate&&!front.multi)return front.dirty?NEW:{act:'stay', id:front.id, behind:false};   /* 쓰던 글 보호(판단 6) */
      return NEW;   /* 뒤의 이슈 칸은 빌리지 않는다 — 열어 둔 이슈가 말없이 빠진다(결정 20156.14) */
    }
    if(inner&&!rail)return front.dirty?NEW:{act:'stay', id:front.id, behind:false};          /* 같은 열쇠의 다른 칸이 있어도 안 빌린다 */
    var key=seatKey(u, menu, false);
    function same(t){ return t.key===key; }
    if(front&&same(front)){
      if(front.dirty)return NEW;                          /* 쓰던 글 보호(판단 6) */
      return {act:how==='menu'?'nav':'stay', id:front.id, behind:false};   /* 메뉴를 다시 누르면 첫 화면으로(판단 7) */
    }
    var t=latest(tabs, same);   /* 그 열쇠에서 가장 최근에 앞에 있던 칸(판단 28) */
    if(!t)return inner&&!front.dirty?{act:'nav', id:front.id, behind:false}:NEW;   /* 안쪽 화면으로 바꾼 칸에서 그 메뉴를 누른다 */
    /* 메뉴로 부른 칸이 뒤에서 「새 변경」을 받았으면 셸이 다시 받기를 대신 누른다 — 메뉴 숫자를 보고 눌렀는데 묵은 화면이 서면 숫자가
       거짓처럼 보인다(이슈 #20515). 쓰던 글이 있으면 줄만 세운다(판단 6) */
    if(how==='menu'&&t.news&&!t.dirty)return {act:'front', id:t.id, behind:false, renew:true};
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

  /* 쉬게 할 칸(판단 30·77) — 살아 있는 칸이 cap 을 넘으면 keep(번호 하나나 번호 배열)·쓰는 중 칸을 뺀 가운데 본 때(saw — 뒤에 막 연 칸은
     연 때 born)가 가장 오랜 칸, 같으면 누른 때(seen)가 오랜 칸, 그것도 같으면 탭 줄 오른쪽 칸.
     고를 것이 없으면 null(상한을 넘긴 채 둔다 — 쓰던 글은 쉬게 하지 않는다) */
  function pickRest(tabs, keep, cap){
    tabs=tabs||[];
    keep=[].concat(keep);
    if(typeof cap!=='number')cap=CAP;
    var live=[];
    for(var i=0;i<tabs.length;i++)if(!tabs[i].rest)live.push(tabs[i]);
    if(live.length<=cap)return null;
    var best=null;
    function saw(t){ return Math.max(t.saw||0, t.born||0); }
    for(var j=0;j<live.length;j++){                     /* 같으면 뒤엣것(오른쪽)이 이긴다 */
      var t=live[j];
      if(keep.indexOf(t.id)>=0||t.dirty)continue;
      if(!best||saw(t)<saw(best)||saw(t)===saw(best)&&(t.seen||0)<=(best.seen||0))best=t;
    }
    return best?best.id:null;
  }

  /* ── 나란히 보기(판단 43·62) — 칸 자리 수와 도움 함수. 배치는 아래 묶음이 정한다(#20156) ── */
  function fitOf(width){ return Math.max(1, Math.min(MAX, Math.floor(width/MIN_W)||1)); }
  function without(a, id){ return a.filter(function(x){ return x!==id; }); }
  function isTalk(t){ return !!t&&TALK_RE.test(pathOf(t.url)); }
  function recent(t){ return Math.max(t.seen||0, t.born||0); }     /* 뒤에 막 연 칸은 본 적이 없어도 최근이다 */

  /* ── 묶음(이슈 #20156, 설계 specs/2026-12-09-desk-groups-20156-design.md 3절) ──
     G = [{id:'g<…>', ids:[탭 id…], away:[탭 id…], cur:탭 id}] — 탭 차례. ids 1개는 낱탭, 2~3개는 묶음. 모두 받은 값을 안 고치고 새 값을 돌려준다 */
  function gSolo(id){ return {id:'g'+id, ids:[id], away:[], cur:id}; }
  /* 기록을 바로잡는다 — 없는 탭·겹친 탭(앞 묶음이 이긴다)을 버리고, 3칸을 넘는 묶음은 앞 셋만 두고 나머지를 낱탭으로, G 에 없는 탭도 낱탭으로.
     묶음 차례는 첫 칸의 탭 차례, 묶음 안 차례는 받은 차례다. away 는 겹침·없는 탭·제 칸·2~3칸 묶음에 든 칸을 뺀다. cur 가 제 칸이 아니면 첫 칸 */
  function gTidy(tabs, G){
    var ids=(tabs||[]).map(function(t){ return t.id; }).filter(function(id, i, all){ return all.indexOf(id)===i; });
    var used=[], out=[];
    (Array.isArray(G)?G:[]).forEach(function(g){
      var mine=(g&&Array.isArray(g.ids)?g.ids:[]).filter(function(id){
        if(ids.indexOf(id)<0||used.indexOf(id)>=0)return false;
        used.push(id);return true;
      });
      if(!mine.length)return;
      out.push({id:typeof g.id==='string'&&g.id?g.id:'g'+mine[0], ids:mine.slice(0, MAX), away:Array.isArray(g.away)?g.away:[], cur:g.cur});
      mine.slice(MAX).forEach(function(id){ out.push(gSolo(id)); });
    });
    ids.forEach(function(id){ if(used.indexOf(id)<0)out.push(gSolo(id)); });
    out.sort(function(x, y){ return ids.indexOf(x.ids[0])-ids.indexOf(y.ids[0]); });
    var multi=[];
    out.forEach(function(g){ if(g.ids.length>1)multi=multi.concat(g.ids); });
    return out.map(function(g){
      return {id:g.id, ids:g.ids, cur:g.ids.indexOf(g.cur)>=0?g.cur:g.ids[0],
              away:g.away.filter(function(x, i, a){ return a.indexOf(x)===i&&ids.indexOf(x)>=0&&g.ids.indexOf(x)<0&&multi.indexOf(x)<0; })};
    });
  }
  /* 탭이 든 묶음 자리(없으면 -1) */
  function gAt(G, id){
    for(var i=0;i<(G||[]).length;i++)if(G[i].ids.indexOf(id)>=0)return i;
    return -1;
  }
  /* 묶음 번호 — 2~3칸 묶음만 1부터 센다(판단 91·110). 낱탭이면 0 */
  function gNum(G, i){
    if(!G||!G[i]||G[i].ids.length<2)return 0;
    var n=0;
    for(var k=0;k<=i;k++)if(G[k].ids.length>1)n++;
    return n;
  }
  /* 옆 묶음으로(판단 69) — 지금 칸 묶음에서 d(±1) 자리 옆, 끝에서 돈다. 그 묶음의 마지막 지금 칸을 돌려준다 */
  function gStep(G, front, d){
    var n=(G||[]).length, i=gAt(G, front);
    if(!n)return null;
    var j=i<0?(d>0?0:n-1):((i+d)%n+n)%n;
    return G[j].cur;
  }
  /* n 번째 묶음(Alt+n, 판단 69) — 2~3칸 묶음만 센다. 9 는 마지막 묶음. 없으면 null */
  function gNth(G, n){
    var many=(G||[]).filter(function(g){ return g.ids.length>1; });
    var g=n===9?many[many.length-1]:many[n-1];
    return g?g.cur:null;
  }
  /* 보이는 칸(판단 85·114) — 지금 칸 묶음에서 폭이 허락하는 만큼. 모자라면 지금 칸과 누른 때가 최근인 칸이 남고, 묶음 차례로 선다 */
  function gShown(tabs, G, front, width){
    tabs=tabs||[];
    var i=gAt(G, front);
    if(i<0)return front==null?[]:[front];
    var ids=G[i].ids, room=Math.min(ids.length, fitOf(width));
    function when(id){ var t=find(tabs, id);return t?recent(t):0; }
    var keep=[front].concat(without(ids, front).sort(function(x, y){ return when(y)-when(x); })).slice(0, room);
    return ids.filter(function(id){ return keep.indexOf(id)>=0; });
  }
  /* 묶음 i 에 붙일 낱탭(판단 72·103) — 다른 낱탭만. 그 묶음의 away 차례 먼저, 그다음 지금 칸이 대화면 대화부터, 그다음 누른 때 최근부터 */
  function gCands(tabs, G, i, front){
    tabs=tabs||[];G=G||[];
    var away=G[i]&&Array.isArray(G[i].away)?G[i].away:[], talk=isTalk(find(tabs, front)), out=[];
    G.forEach(function(g, k){
      var t=g.ids.length===1&&k!==i&&g.ids[0]!=='~pick'?find(tabs, g.ids[0]):null;
      if(t)out.push(t);
    });
    function at(t){ var j=away.indexOf(t.id);return j<0?away.length:j; }
    return out.sort(function(x, y){ return at(x)-at(y)||(talk?isTalk(y)-isTalk(x):0)||recent(y)-recent(x); })
              .map(function(t){ return t.id; });
  }
  /* 새 탭 자리(판단 74 ④) — 지금 칸 묶음의 마지막 칸 다음. 지금 칸이 없으면 맨 끝 */
  function gOpenAt(G, front){
    var i=gAt(G, front), n=0;
    for(var k=0;k<(G||[]).length;k++){ n+=G[k].ids.length;if(k===i)return n; }
    return n;
  }

  /* 아래 다섯(옮기기·떼기·붙이기·내리기·닫기)은 G 차례만 바꾼다 — 탭 차례 tabs 를 G 차례로 다시 세우는 것은 부르는 쪽이다(불변식 1) */
  function gCopy(G){
    return (Array.isArray(G)?G:[]).map(function(g){ return {id:g.id, ids:g.ids.slice(), away:(g.away||[]).slice(), cur:g.cur}; });
  }
  /* 새 낱탭 — id 는 'g'+탭 id. 그 이름을 다른 묶음이 쓰고 있으면(그 탭 이름으로 지은 묶음에서 그 탭을 뗄 때) 뒤에 번호를 단다 */
  function gSoloIn(G, id){
    var s=gSolo(id), n=0;
    function taken(x){ return G.some(function(g){ return g.id===x; }); }
    while(taken(s.id))s.id='g'+id+'-'+(++n);
    return s;
  }
  /* 바뀐 뒤 바로잡기(불변식 5) — away 에서 제 칸·2~3칸 묶음에 든 칸을 빼고, cur 가 제 칸이 아니면 남은 첫 칸 */
  function gClean(G){
    var multi=[];
    G.forEach(function(g){ if(g.ids.length>1)multi=multi.concat(g.ids); });
    G.forEach(function(g){
      g.away=g.away.filter(function(x){ return multi.indexOf(x)<0&&g.ids.indexOf(x)<0; });
      if(g.ids.indexOf(g.cur)<0)g.cur=g.ids[0];
    });
    return G;
  }
  /* 한 자리 옮기기(판단 73·104·105, 설계 5.3 표) — d: -1 왼쪽 · 1 오른쪽, max: 묶음 칸 상한. what:
     'swap'(묶음 안 자리 바꿈) · 'detach'(묶음 끝을 넘어 넘은 쪽 바로 옆 낱탭) · 'attach'(낱탭이 자리 있는 옆 묶음의 가까운 끝에) ·
     'full'(옆 묶음이 찼다) · 'loose'(낱탭끼리 자리 바꿈) · 'edge'(끝). full·edge 는 G 그대로다.
     i 는 알림에 쓸 묶음 자리 — swap 은 그 묶음, detach 는 뗀 뒤 남은 묶음, attach 는 붙은 뒤 그 묶음, full 은 찬 묶음, 나머지 -1 */
  function gMove(G, id, d, max){
    G=gCopy(G);
    if(typeof max!=='number')max=MAX;
    var i=gAt(G, id), still={G:G, what:'edge', i:-1};
    if(i<0||!d)return still;
    d=d<0?-1:1;
    var g=G[i], k=g.ids.indexOf(id);
    if(g.ids.length>1){
      if(g.ids[k+d]!==undefined){ g.ids[k]=g.ids[k+d];g.ids[k+d]=id;return {G:G, what:'swap', i:i}; }
      g.ids.splice(k, 1);
      G.splice(d>0?i+1:i, 0, gSoloIn(G, id));
      return {G:gClean(G), what:'detach', i:d>0?i:i+1};
    }
    var h=G[i+d];
    if(!h)return still;
    if(h.ids.length>1){
      if(h.ids.length>=max)return {G:G, what:'full', i:i+d};
      if(d<0)h.ids.push(id);else h.ids.unshift(id);
      G.splice(i, 1);                                     /* 낱탭 묶음은 없어진다 — 받는 묶음 id 그대로 */
      return {G:gClean(G), what:'attach', i:d<0?i-1:i};
    }
    G[i]=h;G[i+d]=g;
    return {G:G, what:'loose', i:-1};
  }
  /* 메뉴 「묶음에서 떼기」(판단 102) — 묶음 바로 오른쪽 낱탭. 낱탭이면 그대로 */
  function gDetach(G, id){
    G=gCopy(G);
    var i=gAt(G, id);
    if(i<0||G[i].ids.length<2)return G;
    G[i].ids=without(G[i].ids, id);
    G.splice(i+1, 0, gSoloIn(G, id));
    return gClean(G);
  }
  /* 묶음 i(붙이기 전 자리)의 at 자리(없으면 끝)에 붙인다(판단 102·103) — 원래 묶음에서 빼고(낱탭 묶음은 없어진다) away 에서도 뺀다.
     칸 수 상한은 부르는 쪽이 본다 */
  function gAttach(G, id, i, at){
    G=gCopy(G);
    var s=gAt(G, id), g=G[i];
    if(s<0||!g||s===i)return G;
    G[s].ids=without(G[s].ids, id);
    g.ids.splice(typeof at==='number'&&at>=0&&at<=g.ids.length?at:g.ids.length, 0, id);
    if(!G[s].ids.length)G.splice(s, 1);
    return gClean(G);
  }
  /* 칸 수 내리기(판단 72, 설계 5.4) — 묶음 i 를 n 칸으로. 지금 칸(front, 그 묶음에 없으면 cur)은 남기고 누른 때(seen)가 오랜 칸부터 뺀다.
     뺀 칸은 탭 차례 그대로 묶음 바로 오른쪽 낱탭이고, 탭 차례로 하나씩 그 묶음 away 앞에 든다(다시 올리면 빈 칸 목록 맨 위) */
  function gShrink(tabs, G, i, n, front){
    tabs=tabs||[];G=gCopy(G);
    var g=G[i];
    if(!g||!(n>=1)||g.ids.length<=n)return G;
    var stay=g.ids.indexOf(front)>=0?front:g.cur;
    function seen(id){ var t=find(tabs, id);return t&&t.seen||0; }
    var out=without(g.ids, stay).sort(function(x, y){ return seen(x)-seen(y); }).slice(0, g.ids.length-n);
    out=g.ids.filter(function(id){ return out.indexOf(id)>=0; });
    g.ids=g.ids.filter(function(id){ return out.indexOf(id)<0; });
    out.forEach(function(id, k){ g.away.unshift(id);G.splice(i+1+k, 0, gSoloIn(G, id)); });
    if(out.indexOf(g.cur)>=0)g.cur=stay;
    return gClean(G);
  }
  /* 닫기(판단 83, 설계 5.5) — 그 탭을 빼고 모든 away 에서 뺀다. 지금 칸을 닫았으면 같은 묶음에서 누른 때가 가장 최근인 칸, 그 묶음이
     비면 남은 탭 가운데 누른 때가 가장 최근인 칸(nextFront 와 같은 셈 — born 은 안 센다), 없으면 null */
  function gDrop(tabs, G, id, front){
    G=gCopy(G);
    var rest=(tabs||[]).filter(function(t){ return t.id!==id; }), i=gAt(G, id), g=i<0?null:G[i];
    if(g){
      g.ids=without(g.ids, id);
      if(!g.ids.length){ G.splice(i, 1);g=null; }
      else if(g.cur===id||front===id){ var t=latest(rest, function(x){ return g.ids.indexOf(x.id)>=0; });g.cur=t?t.id:g.ids[0]; }
    }
    G.forEach(function(x){ x.away=without(x.away, id); });
    if(front===id){
      var next=g?null:latest(rest, function(){ return true; });
      front=g?g.cur:next?next.id:null;
    }
    return {G:gClean(G), front:front};
  }
  /* 판 1 기록(판 번호 1)을 묶음으로(판단 82, 설계 3.4) — old 는 그 기록의 맨 위 {want, vis, away, front}. 고른 칸은 vis 에 away 앞
     want−vis 개를 더한 것이다(좁은 창은 고른 칸을 away 로 물렸다). 그것이 둘 이상이면 첫 칸의 탭 자리에 탭 차례로 모인 한 묶음이고(MAX 까지)
     away 의 나머지는 그 묶음 away, 다른 탭은 낱탭. 아니면 모두 낱탭이고 away 는 지금 칸(front, 없으면 vis 첫 칸) 낱탭의 것. 깨진 기록은 모두 낱탭 */
  function gFromOld(tabs, old){
    tabs=tabs||[];
    var ids=tabs.map(function(t){ return t.id; }), o=old&&typeof old==='object'?old:{};
    function known(a){ return (Array.isArray(a)?a:[]).filter(function(id, i, all){ return ids.indexOf(id)>=0&&all.indexOf(id)===i; }); }
    var vis=known(o.vis), away=known(o.away).filter(function(id){ return vis.indexOf(id)<0; });
    var want=typeof o.want==='number'?Math.floor(o.want):1, front=ids.indexOf(o.front)>=0?o.front:vis[0];
    var mine=want>=2?vis.concat(away.slice(0, Math.max(0, want-vis.length))):[], G=[];
    mine=ids.filter(function(id){ return mine.indexOf(id)>=0; }).slice(0, MAX);
    ids.forEach(function(id){
      if(mine.length>1&&id===mine[0])G.push({id:'g'+id, ids:mine, away:away.filter(function(x){ return mine.indexOf(x)<0; }),
                                             cur:mine.indexOf(front)>=0?front:id});
      else if(mine.length<2||mine.indexOf(id)<0){ var s=gSolo(id); if(mine.length<2&&id===front)s.away=away; G.push(s); }
    });
    return gTidy(tabs, G);
  }

  /* 뒤 대화 칸의 까닭(#20156 판 2, 판단 92·117) — was 는 칸이 안 보이게 된 때 적어 둔 값, now 는 지금 받은 값(답에 없는 이슈 null 은 끝난 것).
     둘 다 {sid, state, n}. 차례: 회차가 바뀜 → 끝남 → 멈춤 → 새 줄. 이미 끝났거나 멈춘 채면 그 낱말은 다시 안 쓴다. 적어 둔 값이 없으면 '' */
  function turnWhy(was, now){
    if(!was)return '';
    var st=now?now.state:'end';
    if(now&&now.sid!==was.sid)return '새 회차가 떴다';
    if(st!==was.state&&st==='end')return '세션이 끝났다';
    if(st!==was.state&&st==='halt')return '멈췄다';
    if(now&&now.n>was.n)return '새 줄 '+(now.n-was.n)+'개';
    return '';
  }
  /* 뒤 대화 칸 한 칸의 한 걸음 → {mark, why}. 적어 둔 값이 없으면(셸 문서가 새로 읽혔거나 뒤에서 연 칸 — arrange 가 적을 「떠나는 순간」이
     없었다) 이번 값을 기준으로 적고 말하지 않는다. 잃는 것은 떠난 때부터 새로 읽혀 첫 지도를 받기까지의 변화뿐이다 */
  var END={sid:'', state:'end', n:0};
  function turnStep(mark, now){ return mark?{mark:mark, why:turnWhy(mark, now)}:{mark:now||END, why:''}; }

  /* 저장된 칸 기록 가운데 되살릴 것(차례 그대로) — 꼴이 틀린 기록·같은 id·칸에 못 서는 주소는 뺀다. 옛 「지금」(`/`) 칸은 열쇠가
     '/issues' 라(#20145 판 2) 이슈 칸과 함께 적혀 있으면 먼저 온 쪽 하나만 되살린다 — 열린 칸 둘이 같은 이슈 화면이 되지 않게(Review
     Focus 1). 옛 `/` 가 끼지 않은 같은 열쇠 칸(이슈 여럿, 쓰던 글 때문에 따로 연 같은 화면)은 그대로 둔다. 옛 셸이 적은 조수 칸 행(id `sec`,
     이슈 #20111 — 지금 칸을 덮던 칸)은 버린다: 그 칸은 걷혔고(이슈 #20243 판단 14) 조수는 창이 맡는다 */
  function restorable(saved, menu){
    var out=[], ids={}, keys={};
    (saved||[]).forEach(function(r){
      if(!r||typeof r.url!=='string'||typeof r.id!=='string'||ids[r.id]||apart(r.url)||r.id==='sec'||r.sec)return;
      var k=keyOf(r.url, menu), root=pathOf(r.url)==='/';
      if(keys[k]&&(root||keys[k]==='root'))return;
      ids[r.id]=1;
      if(!keys[k]||root)keys[k]=root?'root':'plain';
      out.push(r);
    });
    return out;
  }

  /* 내려받기 navigate 인가 — 값 없는 `<a download>` 는 downloadRequest 가 빈 글이라 참거짓으로 읽으면 「내려받기 아님」이 된다(#20273).
     null·undefined 만 내려받기 아님이다(`web/stage.js` 와 같은 판정) */
  function downloading(e){ return e.downloadRequest!=null; }

  /* 한꺼번에 닫기 후보(이슈 #20297 설계 3.2a) — which 'others' 는 이 탭 밖 모두, 'right' 는 탭 줄(`tabs` 차례)에서 이 탭 뒤, 'group' 은 이 탭이 든
     묶음 모두(이 탭을 맨 뒤에). 쓰던 글이 있는 탭(busy)은 빼고 뺀 수가 kept 다. 남는 것이 탭 전부면 맨 뒤 하나를 뺀다 — 마지막 한 칸은 닫지 않는다 */
  function bulkPick(tabs, G, id, which, busy){
    var ids=(tabs||[]).map(function(t){ return t.id; }), at=ids.indexOf(id), cand=[];
    if(at<0)return {ids:[], kept:0};
    if(which==='others')cand=ids.filter(function(x){ return x!==id; });
    else if(which==='right')cand=ids.slice(at+1);
    else if(which==='group'){ var g=G[gAt(G, id)]; cand=g?g.ids.filter(function(x){ return x!==id; }).concat([id]):[]; }
    var out=cand.filter(function(x){ return (busy||[]).indexOf(x)<0; }), kept=cand.length-out.length;
    if(out.length&&out.length>=ids.length)out=out.slice(0, -1);
    return {ids:out, kept:kept};
  }
  /* 같은 이슈 둘레인가(#20806) — 그림이 서기 전에 제 주소에 자리(`#c=…`)를 적는다. 그것을 떠난 주소로 쌓으면 뒤로 한 번이 헛돈다 */
  function sameAround(a, b){ var no=aroundNo(a); return no!==null&&no===aroundNo(b); }
  /* 위층 주소의 길 — `topOf` 가 쓴다 */
  function topPath(u){
    var m=/^\/issues\/(\d+)\//.exec(pathOf(u));
    return m&&!popKey(u, [])?/*app*/'/issues/'+m[1]:u;
  }
  /* 창으로 떼기의 창 이름 열쇠 — 서버 `desk.screen_key` 와 같은 규칙(칸 열쇠 keyOf 와 달리 첨부·리포트와 메뉴 밖 경로는 null) */
  function popKey(url, menu){
    var p=pathOf(url), best=null;
    if(/^\/issues\/\d+(\/(talk|around))?$/.test(p))return 'issue';
    if(/^\/issues\/\d+\//.test(p))return null;
    if(p==='/')return /*app*/'/issues';
    if(ISSUE_TABS.indexOf(p)>=0)return p;
    for(var i=0;i<(menu||[]).length;i++){
      var k=menuPath(menu[i]);
      if(k&&k!=='/'&&(p===k||p.indexOf(k+'/')===0)&&(best===null||k.length>best.length))best=k;
    }
    return best;
  }

  /* ── 칸 하나 꼴(solo, 이슈 #20445 판 2) — `tabs` 는 탭이 아니라 지나온 화면의 차례다: 왼쪽이 뒤로, 오른쪽이 앞으로, 앞 칸이 지금 화면이다 ── */
  var SOLO_CAP=4;                   /* 살려 두는 칸(앞 칸까지) — 사람이 못 보는 칸이 메모리를 쓰므로 탭 꼴(CAP)보다 적다 */
  /* 옮기면 무엇이 남고 무엇을 걷나 — 새 화면(push)은 앞으로 갈 칸을 걷는다(브라우저가 앞으로 기록을 지우는 것과 같다) */
  function soloStep(ids, front, how){
    var i=ids.indexOf(front);
    if(how!=='push'||i<0)return {keep:ids.slice(), drop:[]};
    return {keep:ids.slice(0, i+1), drop:ids.slice(i+1)};
  }
  /* 지금 주소 cur 에서 url 로 가면 — 'swap'(그 칸에서 바꿔 싣기, 기록을 안 쌓는다) · 'hash'(칸 안 조각 이동) · 'push'(새 화면). 조각을 뗀 주소는
     브라우저도 문서를 새로 받는 이동이라 새 화면이다 — 제자리로 하면 조각으로 띄운 것(`#iw=`·`#new`)에 쓰던 글이 사라진다 */
  function soloAct(cur, url, nav){
    var h=url.indexOf('#');
    if(nav==='replace'||cur===url)return 'swap';
    return h>=0&&url.slice(0, h)===cur.split('#')[0]?'hash':'push';
  }
  /* 쉬게 할 칸 id(없으면 null) — 칸 안에서 쌓은 기록(inner)이 없는 칸 먼저(걷으면 그 기록이 헛돈다), 그 안에서 앞 칸에서 먼 칸 먼저, 같으면 앞으로 갈 쪽 */
  function soloRest(tabs, front, cap){
    var live=0, at=-1, best=null;
    tabs.forEach(function(t, i){ if(!t.rest)live++; if(t.id===front)at=i; });
    if(live<=cap)return null;
    tabs.forEach(function(t, i){
      if(t.rest||t.id===front||t.dirty||t.loading||t.posts>0)return;
      var r=[t.inner>0?1:0, -Math.abs(i-at)];
      if(!best||r[0]<best.r[0]||(r[0]===best.r[0]&&r[1]<=best.r[1]))best={id:t.id, r:r};
    });
    return best?best.id:null;
  }
  /* 칸 창 w 가 제 첫 자리에서 몇 기록 뒤에 서 있나 — 그 창과 그 안의 살아 있는 iframe(이슈 창)이 저마다 쌓고 선 자리의 합이다. 합쳐진 기록의 길이
     (`history.length`)로는 못 센다: 앞으로 쪽에 남은 기록과 셸 밖 문서의 기록까지 든다. 못 읽는 창(다른 출처)은 0 으로 친다 — 적게 세면 뒤로가 한 번
     헛돌 뿐이고, 많이 세면 화면을 건너뛰거나 관제소 밖으로 나간다 */
  function soloDepth(w){
    var n=0, i;
    try{ n=Math.max(0, w.navigation.currentEntry.index); }catch(e){ n=0; }
    try{ for(i=0;i<w.length;i++)n+=soloDepth(w[i]); }catch(e){}
    return n;
  }

  /* Alt+Shift+1·2·3 — 지금 묶음의 칸 수(이슈 #20485). 아니면 0. Shift 를 누르면 글자가 `!`·`@`·`#` 라 글쇠 자리로 읽는다 */
  function countKey(e){
    var m=e.altKey&&e.shiftKey&&!e.ctrlKey&&!e.metaKey?/^Digit([1-3])$/.exec(e.code||''):null;
    return m?+m[1]:0;
  }
  /* 초점이 칸 안인 Esc 로 지금 셸 층을 닫나(이슈 #20485) — o: shell 셸에 열린 층, pane 칸 안에 열린 층, late 화면의 손잡이가 다 돈 뒤인가,
     eaten 화면이 그 Esc 를 받았나. 칸 안에 층이 없으면 화면보다 먼저, 있으면 그 층이 흘린 때만 닫는다 */
  function escTurn(o){ return !!o.shell&&!o.eaten&&(!o.pane||!!o.late); }

  /* ── 보던 차례(이슈 #20682) — 자리 {id, d, u}: 탭 id, 그 탭의 깊이(되돌릴 수 있는 수), 앱 주소. V 는 자리를 본 차례대로 든 목록이고 창의 기록 한 칸이
     자리 하나다 ── */
  function samePlace(a, b){ return !!a&&!!b&&a.id===b.id&&a.d===b.d&&a.u===b.u; }
  /* 자리를 적는다 — how: 'go'(새 자리: at 뒤를 자르고 붙인다) · 'swap'(그 자리를 바꿔 적는다). 같은 자리면 그대로. push 는 창의 기록에 한 칸을 쌓을지다 */
  function navNote(V, at, place, how){
    if(!V.length)return {V:[place], at:0, push:false};
    if(samePlace(V[at], place))return {V:V, at:at, push:false};
    if(how==='go')return {V:V.slice(0, at+1).concat([place]), at:at+1, push:true};
    var n=V.slice();
    n[at]=place;
    return {V:n, at:at, push:false};
  }
  /* from 부터 dir(±1) 쪽으로 처음 만나는 갈 자리 — 산 자리(live(자리))이고 지금(here)과 다르다. 없으면 뒤로는 -1, 앞으로는 V.length */
  function navSeek(V, from, dir, here, live){
    for(var i=from;i>=0&&i<V.length;i+=dir)if(V[i]&&live(V[i])&&!samePlace(V[i], here))return i;
    return dir<0?-1:V.length;
  }

  D.pure={writes:writes, note:navNote, seek:navSeek, countKey:countKey, escTurn:escTurn, soloStep:soloStep, soloAct:soloAct, soloRest:soloRest, soloDepth:soloDepth, SOLO_CAP:SOLO_CAP,
          downloading:downloading, keyOf:keyOf, apart:apart, seatKey:seatKey, labelOf:labelOf, restorable:restorable, decide:decide, insertAt:insertAt, nextFront:nextFront,
          pickRest:pickRest, fitOf:fitOf, anchorOf:anchorOf, anchorEl:anchorEl, turnWhy:turnWhy, turnStep:turnStep,
          gTidy:gTidy, gAt:gAt, gNum:gNum, gStep:gStep, gNth:gNth, gShown:gShown, gCands:gCands, gOpenAt:gOpenAt,
          gMove:gMove, gDetach:gDetach, gAttach:gAttach, gShrink:gShrink, gDrop:gDrop, gFromOld:gFromOld, bulkPick:bulkPick, popKey:popKey, railKey:railKey, topPath:topPath, sameAround:sameAround,
          CAP:CAP, MAX:MAX, MIN_W:MIN_W};

  /* 대화 주소 — `/secretary/<n>` 은 이슈 대화와 같은 화면이다(이슈 #20111 결정 12). 조수 대화는 보통 칸에 선다 — 칸을 덮던 조수 칸은
     걷혔고(이슈 #20243 판단 14) 칸 줄 끝 단추는 조수 창(web/secwin.js)을 여닫는다 */
  var ISSUE_RE=/^\/(?:issues|secretary)\/(\d+)(\/|$)/, TALK_RE=/^\/(?:issues\/\d+\/talk|secretary\/\d+)$/;
  /* 칸이 선 자리(보이는 칸 차례, 안 보이면 -1) */
  function spotOf(L, t){ return t&&L&&Array.isArray(L.vis)?L.vis.indexOf(t.id):-1; }
  /* 지금 묶음의 배치 L(arrange 가 쓴다) — GV 는 그림용 묶음 목록 */
  function gLay(tabs, GV, front, prev, width){
    var g=GV[gAt(GV, front)];
    return {want:g?g.ids.length:1, vis:gShown(tabs, GV, front, width), away:g?g.away.slice():[]};
  }
  var SP={spotOf:spotOf, isTalk:isTalk, gLay:gLay};
  for(var sp in SP)D.pure[sp]=SP[sp];

  /* ── DOM 연결 ──
     셸 문서(`desk.render_shell`)가 머리에서 싣는다. 칸마다 같은 출처 iframe 하나가 기존 화면을 칸 모드(`wdslot=1`)로 싣고, 칸 문서의
     `web/slot.js` 가 머리 맨 앞에서 `wdDesk.adopt(window)` 를 부른다. 칸 이동은 모두 `open()` 한 길로 간다 — 칸 문서의 `navigate`
     (Navigation API)를 막고 그 칸을 새 iframe 으로 옮긴다(칸 창이 기록을 쌓지 않고 창의 ← 가 칸을 되돌리지 않게, 판단 22·이슈 #20682). 칸마다 셸이 주소
     더미(back)를 들고, 창의 기록에는 셸이 보던 자리마다 한 칸을 쌓는다(「보던 차례」 절, 이슈 #20682) — 창의 ←·Alt+← 는 그 차례를,
     마우스 뒤로 단추와 화면의 history.back() 은 그 칸 더미를 되짚는다. 셸에 포커스가 있을 때 키 몇 개는 앞 칸의 키 층으로
     넘긴다(판단 34).
     나란히 보기(판단 42~66)에서는 보이는 칸이 여럿이다: 어느 칸이 보이는지는 배치 `L` 이 정하고(isv) 앞 칸 `frontId` 는 그 가운데 지금 칸이다. 배치는 arrange 로만 바꾼다.
     묶음(#20156): 탭 차례 위에 묶음 목록 `G` 를 얹는다. `L` 은 지금 칸이 든 묶음(지금 묶음)에서 arrange 가 끌어낸 값이다. G 를 바꾸는 길은
     gCommit 하나로 탭 차례를 G 차례로 다시 세운 뒤 arrange 를 부른다(불변식 1). 탭 기록에 더 드는 것: saw — 본 때(보이다가 안 보이게 된 때, 판단 77).
     안 보이는 칸은 가려진 문서로 보이게 하고(판단 15) 서버 변경의 긴 대기는 셸이 하나만 쥐고 나눈다. 칸 기록에 더 드는 것:
       frame — iframe(쉬면 null). to — 지금 싣는 주소. loading·slow·fail — 싣는 중·1초 넘음·못 열었다(판단 32).
       pen — 쓰던 글이 있다(표시용, 판정은 그때그때 writing). news — 뒤에 있는 동안 바뀌었다. late — 셸이 못 들은 사이에 앞에 왔다.
       seq — 이 문서가 이미 본 변경 번호. posts — 보내는 중인 쓰기 수. place — 실린 뒤 돌려놓을 자리({url, anchor, open}, rest 와 같은 꼴).
       pb·pf — 그 칸 폭에 서는 「새 변경」 줄과 판(없으면 null). spot — 칸이 포커스를 잃을 때 쥐고 있던 원소.
       mark·why — 대화 칸이 안 보이게 된 때 적어 둔 `turns` 값과 뒤에 있는 동안 선 까닭(D.turns, #20156 판 2)
     칸 하나 꼴(solo, 설정 「한 화면씩」, 이슈 #20445 판 2): 갈래는 `SOLO` 값 하나로만 가른다. 누름·기록·뜨기는 아래 「칸 하나 꼴」 절에 모았고,
     칸을 받는 일(가림·긴 대기·못 연 칸·쓰던 글·쉬게 하기)은 탭 꼴과 같은 함수다. 설계는 specs/2026-12-17-i20445-p2-solo-shell-design.md */
  if(typeof document==='undefined'||!document.documentElement)return;

  /* 착지 창(판단 29) — LAND_MS: 화면이 가로챈 제출 사건(`defaultPrevented`) 뒤 이어지는 스크립트 이동. POST_MS: 제출 뒤 처음 끝난
     fetch POST 바로 뒤의 스크립트 이동(새 이슈 판은 응답을 받자마자 옮긴다). 키·누름 손잡이가 그 자리에서 옮긴 것은 착지가 아니다 */
  var SKEY='wd.desk.tabs', TAUGHT='wd.desk.taught', TAUGHT2='wd.desk.taught2', FOLD='wd.desk.fold', VER=2, FLASH_MS=300, NOTE_MS=4000, BACK_MAX=50, LAND_MS=3000, POST_MS=1000, POPS_MS=400;
  var SLOW_MS=1000, LOST_MS=20000;                 /* 「여는 중」·「못 열었다」(9절 손맛 값) */
  var RETRY_MS=5000, TICK_MS=1000, HEARD_MAX=40;   /* 긴 대기가 막히거나 자리가 없을 때(`fresh.js` 와 같다) · 쓰던 글 다시 보기 · 들은 변경 보관 수 */
  var tabs=[], frontId=null, clock=0, nextNo=1, menu=[], target='/', strip=null, slots=null, brand='';
  var bars=null, askBox=null, askThen=null, askP=null, askYes=null, askNo=null;
  /* 확인 창 글 — 기본은 닫기 확인(판단 13·31). 창으로 떼기(이슈 #20297 설계 3.2)는 제 글로 묻는다 */
  var ASK_CLOSE={q:'쓰던 글이 있는 칸이다 — 닫으면 그 글이 사라진다', yes:'닫기', no:'닫지 않기'};
  var L={want:1, vis:[], away:[]}, view=null, rim=null, lines=[];          /* rim — 지금 칸 테두리(.pc), lines — 칸 사이 선(.pd) */
  var G=[], GV=[], pickAt=null, multiWas=false;   /* G — 묶음 목록(설계 3.1). pickAt — 빈 칸 고르기(판단 116, 설계 3.3) {g, at, left, prev}. multiWas — 레일 접힘을 맞춘 때의 anyMulti()
                                                     GV — 그리기·키가 보는 묶음 목록: 빈 칸이 서 있으면 그 묶음 at 자리에 '~pick' 을 끼운 것(cur 도 '~pick'), 아니면 G. arrange 가 짓는다 */

  var SOLO=D.solo=false;            /* 칸 하나 꼴인가 — `boot` 가 몸의 `data-desk-solo` 로 정한다. 칸 문서와 다른 스크립트는 `wdDesk.solo` 로 읽는다 */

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
  function isv(t){ return spotOf(L, t)>=0; }              /* 보이는 칸인가 */
  function many(){ return L.want>1; }                       /* 지금 묶음이 2칸 이상인가 — 폭 때문에 하나만 보여도 묶음 칸 수로 정한다(판단 62) */
  function anyMulti(){ return GV.some(function(g){ return g.ids.length>1; }); }     /* 창에 2~3칸 묶음이 하나라도 있나(판단 75) — 빈 칸도 칸 자리라 센다(판단 113) */
  function tabById(id){ for(var i=0;i<tabs.length;i++)if(tabs[i].id===id)return tabs[i]; return null; }
  function byWin(w){ function is(f){ return !!f&&f.contentWindow===w; } for(var i=0;i<tabs.length;i++)if(is(tabs[i].frame)||is(tabs[i].next))return tabs[i]; return null; }
  function win(t){ try{ var w=t&&t.frame&&t.frame.contentWindow; return w&&w.document?w:null; }catch(e){ return null; } }
  function rec(t){
    var g=G[gAt(G, t.id)];
    return {id:t.id, key:t.key, url:t.url, seen:t.seen, born:t.born, saw:t.saw||0, rest:t.rest, dirty:writing(t), news:!!t.news, multi:!!g&&g.ids.length>1};
  }
  function iconOf(key){
    var k=railKey(key);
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
    if(aroundNo(t.url))return labelOf(t.url, menu);          /* 이슈 둘레 — 이름은 지금 가운데다(주소가 든다) */
    var m=ISSUE_RE.exec(pathOf(t.url));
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

  /* 쓰던 글이 있는 칸인가(판단 6, 작업 4 정의) — 칸 문서의 입력란을 `[data-fresh-ignore]` 빼고 그 창의 `wdFresh.pure.dirty` 로 잰다(`wdPane.typing`).
     칸 문서가 없거나(쉬는 칸·못 연 칸) `wdFresh` 가 없으면 false */
  D.dirty=function(id){
    var w=win(tabById(id));
    return !!w&&WP.typing(w);
  };
  /* 화면이 스스로 떠남을 막나(`wdPane.blocked`) — 다 실린 칸 문서에만 묻는다 */
  function blocks(t){
    try{
      var w=win(t);
      return !!w&&!!w.__wdDeskLanded&&WP.blocked(w);
    }catch(e){ return false; }
  }
  /* 화면 보내기 창(#20110)에 묻는 것은 둘이다. `hold` — 창이 열렸거나 찍는 중·보내는 중이라 지금 문서를 걷으면 끊긴다. `kept` — 칸을 닫으면 잃는
     글이 있다. 그 글은 칸 번호를 단 이름으로 탭에 적혀 있어(`web/screensend.js` 의 `KEY`) 다시 싣거나 쉬었다 깨우면 돌아온다 */
  var DRAFT='wd-ss-draft:';
  function sendWin(t){ try{ var w=win(t); return w&&w.wdScreenSend||null; }catch(e){ return null; } }
  /* 칸 하나 꼴의 칸 번호는 탭 꼴의 것과 같은 꼴(t1)이라, 같은 창에서 설정을 바꾸면 서로의 초안을 보고 지운다 — 칸 하나 꼴은 `s` 를 붙인다(`web/screensend.js` 의 `KEY` 도 같다) */
  function draftKey(t){ return DRAFT+(SOLO?'s':'')+t.id; }
  function left(t){ try{ return !!(JSON.parse(sessionStorage.getItem(draftKey(t))||'{}').text||'').trim(); }catch(e){ return false; } }
  /* 칸 번호는 다시 쓰일 수 있다. 기기에 둔 여벌(`web/screensend.js` 의 `spare`)도 함께 버린다 */
  function forget(t){
    try{ sessionStorage.removeItem(draftKey(t));var u=sessionStorage.getItem(UID+base());if(u&&window.wdKeep)wdKeep.del('ss-left:'+u+':'+(SOLO?'s':'')+t.id); }catch(e){}
  }
  /* 이 셸 창의 표 — 살아 있는 동안 같은 이름의 잠금을 쥔다. 잠금이 없는 표의 여벌은 임자가 없어 다른 창이 받는다(`take`).
     새로 읽으면 앞 문서가 놓을 때까지 기다린다. 끝내 안 놓으면 복제한 탭이 앞 창의 표를 베껴 온 것이라 새 표를 쓴다 */
  var UID='wd-ss-uid';
  function alive(){
    var L=navigator.locks,u='';
    if(!L||!L.request||!window.AbortController)return;
    function put(v){ u=v;try{ sessionStorage.setItem(UID+base(), v); }catch(e){} }
    function mint(){ put(Date.now().toString(36)+Math.random().toString(36).slice(2)); }
    function hold(last){
      var c=new AbortController(), t=setTimeout(function(){ c.abort(); }, 3000);
      L.request('wd-ss:'+base()+':'+u, {signal:c.signal}, function(){ clearTimeout(t);return new Promise(function(){}); })
        .catch(function(){ if(!last){ mint();hold(true); } });
    }
    try{ u=sessionStorage.getItem(UID+base())||''; }catch(e){ return; }
    if(!u)mint();
    hold(false);
    window.addEventListener('pagehide', function(){ try{ localStorage.setItem('wd-ss-bye'+base(), u+' '+Date.now()); }catch(e){} });
  }
  /* 지금 문서를 걷으면 안 되는 칸인가 — 쓰던 글, 화면 보내기의 hold, 떠남을 막는 화면. 새 칸으로 열기·쉬게 하지 않기·새로 읽기 미루기가 이 판정이다 */
  function writing(t){ return writingBy(t, false); }
  /* 닫으면 잃는 것이 있는 칸인가 — 쓰던 글, 화면 보내기의 kept, 떠남을 막는 화면. 닫기 확인·「쓰는 중」이 이 판정이다. 쉬는 칸도 잰다.
     필터 칸에 친 글은 잃을 글이 아니다(이슈 #20485) — writing 은 그대로 센다(필터를 친 칸을 쉬게 하거나 다른 화면으로 갈아 싣지 않는다) */
  function losing(t){ return losingBy(t, 'filter'); }
  /* mild — 'filter' 는 필터 칸을, true 는 칸 하나 꼴에서 「떠나면 잃는 글」을 물을 때만 거르기 칸과 GET 폼 입력까지 글로 안 센다(`wdPane.plain`). 쉬게 할지(soloRestId)·닫기 확인은 안 쓴다 */
  function typed(t, mild){ var w=win(t); return !!w&&WP.typing(w, mild); }
  function writingBy(t, mild){ var n=sendWin(t); return typed(t, mild)||!!(n&&n.hold())||blocks(t); }
  function losingBy(t, mild){ var n=sendWin(t); return typed(t, mild)||(n?n.kept():left(t))||blocks(t); }
  /* 옮기거나 새로 읽으면 사라질 글이 있는 칸인가 — 칸 하나 꼴은 거르기 칸·GET 폼 입력을 빼고 센다(셸 없는 화면도 새로 읽으면 그 글을 묻지 않고 지운다,
     이슈 #20445 판 2 리뷰 I-1). 탭 꼴은 losing 그대로. 앞으로 갈 칸을 걷기 전 물음·`beforeunload`·스스로 새로 읽기·설정 바꾸기 물음이 이 판정이다 */
  function toss(t){ return SOLO?losingBy(t, true):losing(t); }
  function tossing(t){ return SOLO?writingBy(t, true)&&losingBy(t, true):writing(t)&&losing(t); }
  function tossHeld(t){ return SOLO?writingBy(t, true):writing(t); }
  /* 못 보냈다는 알림이 서 있는 칸 — 안 본 채 쉬게 하거나 셸을 새로 읽으면 간 줄 안다 */
  function unsent(t){ try{ return !!win(t).document.querySelector('.ss-toast.ss-bad.on'); }catch(e){ return false; } }

  /* 셸이 이어 세는 답(이슈 #20683, web/hold.js) — busy: 들고 있거나 보내는 중, unseen: 닫지 않은 알림이 섰다. 새로 읽으면 되돌릴 틈이나 알림이 사라진다 */
  function answers(k){ return !!(window.wdHold&&window.wdHold[k]()); }

  /* ── 기억(판단 21·33·82) — 창마다 sessionStorage. 판 번호 v 를 달고 모르는 낱말은 무시한다. 판 2 는 묶음(groups)을 적고 본 때(saw)는 안 적는다. 뒤로 더미(back)도 적는다 — 배포 때마다 셸이 스스로
     새로 읽는다. 같은 문서에서 쌓은 것(past)은 문서와 함께 사라지니 안 적는다 ── */
  function save(places){   /* places — 살아 있는 칸의 자리도 적는다(창이 떠나기 직전에만) */
    if(SOLO){ soloSave(places); return; }
    try{
      sessionStorage.setItem(SKEY+base(), JSON.stringify({v:VER, front:pickAt?pickAt.prev:frontId,          /* 빈 칸은 안 적는다 — 다시 읽으면 그만둔 것(판단 116) */

        groups:G.map(function(g){ return {ids:g.ids, away:g.away, cur:g.cur}; }),          /* 묶음 id 는 안 적는다 — 읽을 때 첫 칸으로 다시 짓는다 */
        tabs:tabs.map(function(t){ return {id:t.id, key:t.key, url:t.url, rest:t.rest||null, seen:t.seen,
          back:t.back, place:places&&t.frame?placeOf(t):null}; })}));
    }catch(e){}
  }
  function load(){
    try{
      var o=JSON.parse(sessionStorage.getItem(SKEY+base())||'null');
      if(!o||(o.v!==VER&&o.v!==1)||!Array.isArray(o.tabs)||!o.tabs.length)return null;     /* 판 1 기록도 읽는다 — 판을 올리는 배포가 칸을 날리지 않게(설계 3.4) */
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
  /* 답할 결정이 있는 이슈 번호(판단 63) — 상태 표시줄(`web/statusbar.js`)이 받은 답에서 넘긴다. 쉬는 칸은 문서가 없어 주소로 가린다 */
  var asks=[];
  D.asks=function(list){
    if(list.join()===asks.join())return;
    asks=list;draw();
  };
  function asked(t){ var m=aroundNo(t.url)?null:ISSUE_RE.exec(pathOf(t.url)); return !!m&&asks.indexOf(+m[1])>=0; }
  /* 뒤 대화 칸의 신호(#20156 판 2) — 상태 표시줄이 받은 `turns`({"<이슈 번호>": {sid, state, n}})를 넘긴다(객체일 때만, 못 지은 답 null 은 안 넘긴다).
     마지막 지도를 들고 있다가 대화 칸이 안 보이게 되는 순간 그 이슈 값을 t.mark 에 적고(arrange), 뒤에 있는 동안 받은 값과 견줘 까닭이 서면
     「새 변경」과 t.why 를 단다. 적어 둔 값이 없는 뒤 칸(셸이 새로 읽혔거나 뒤에서 열었다)은 받은 지도를 기준으로 적기만 한다(turnStep).
     지도에 없는 이슈는 끝난 것이다(END). 정보 면 이슈 칸·조수 칸은 안 본다 */
  var turns=null, TURN_RE=/^\/issues\/(\d+)\/talk$/;
  function talkNo(t){ var m=TURN_RE.exec(pathOf(t.url)); return m?m[1]:null; }
  function turnMark(t){ var no=talkNo(t); return no&&turns?turns[no]||END:null; }
  D.turns=function(map){
    var hit=false;
    turns=map;
    tabs.forEach(function(t){
      var no=talkNo(t);
      if(!no||isv(t))return;
      var step=turnStep(t.mark, map[no]||null), why=step.why;
      t.mark=step.mark;                                     /* 적어 둔 값이 없던 칸은 이 지도가 기준이다(새로 읽힌 셸·뒤에서 연 칸) */
      if(!why||(t.news&&t.why===why))return;
      t.news=true;t.why=why;cover(t);hit=true;
    });
    if(hit)draw();
  };
  /* 탭 상태 알약 하나(5·7절) — 닫거나 떠나기 전에 알아야 할 것이 먼저다 */
  function stateOf(t){
    if(t.fail)return ['bad', 'warning', '못 열었다'];
    if(t.slow)return ['run', 'progress_activity', '여는 중'];
    if(asked(t))return ['ask', 'priority_high', '답할 것'];
    if(t.pen)return ['pen', 'edit_note', '쓰는 중'];
    if(t.rest)return ['zz', 'snooze', '쉬는 중'];
    if(t.news&&!isv(t))return ['new', 'refresh', '새 변경'];
    return null;
  }
  function mkIcon(name){
    var i=document.createElement('span');
    i.className=name==='progress_activity'?'msr spin':'msr';i.setAttribute('aria-hidden','true');i.textContent=name;   /* 여는 중은 돈다(이슈 #20252) */
    return i;
  }
  function drawState(t, e){
    var st=stateOf(t), k=st?st[0]:'', was=e.querySelector('.dst');
    if((was?was.getAttribute('data-st'):'')===k)return;
    if(was)e.removeChild(was);
    if(!st)return;
    e.insertBefore(mkState(st), e.querySelector('.x'));
  }
  function mkState(st){
    var p=document.createElement('span');
    p.className='dst '+st[0];p.setAttribute('data-st',st[0]);
    p.appendChild(mkIcon(st[1]));p.appendChild(document.createTextNode(st[2]));
    return p;
  }
  /* ── 묶음 상자(#20156 설계 4.1·4.2, 판단 67·91·101·112·114) — 2~3칸 묶음은 탭 줄 안의 상자 하나(번호 칩 + 칸 탭), 낱탭은 상자 없이 납작하다.
     상자는 묶음 id 로 잇는다(G 는 바꿀 때마다 새 값이라). 칩은 탭 목록 안의 탭이 아니라 읽어 주기에서 숨고 포커스를 안 받는다 ── */
  var grpBox={}, WHERE={2:['왼쪽','오른쪽'], 3:['왼쪽','가운데','오른쪽']};
  function shortOf(t){ var m=/^\/issues\/(\d+)(\/|$)/.exec(pathOf(t.url)); return m?'#'+m[1]:t.name; }      /* 뒤 묶음 탭 글 — 이슈는 #번호, 그 밖은 이름(판단 112) */
  function boxEl(id){
    if(grpBox[id])return grpBox[id];
    var b=document.createElement('div'), c=document.createElement('span'), n=document.createElement('span');
    b.className='dgrp';b.setAttribute('role','none');
    c.className='gchip';c.setAttribute('aria-hidden','true');c.tabIndex=-1;
    n.className='gn';c.appendChild(n);c.appendChild(mkIcon('expand_more'));
    c.addEventListener('mousedown', function(e){ e.preventDefault(); });
    /* 칩 누름·오른쪽 클릭 — 그 묶음 cur 탭의 메뉴(설계 6.3, 시제품 boxEl). 묶음을 세우지는 않는다. 같은 칩을 다시 누르면 닫는다 */
    function chipMenu(e){
      e.preventDefault();e.stopPropagation();
      if(menuEl&&menuEl._chip===c){ closeMenu(false); return; }
      var g=GV.filter(function(x){ return x.id===id; })[0];
      if(g)openMenu(g.cur, c, 'mouse');
    }
    c.addEventListener('click', chipMenu);c.addEventListener('contextmenu', chipMenu);
    b.appendChild(c);
    return grpBox[id]=b;
  }
  /* 상자 깜빡임(판단 105) — i 는 G 안 자리 */
  function flashBox(i){
    var g=G[i], b=g&&grpBox[g.id];
    if(!b)return;
    b.classList.remove('flash');void b.offsetWidth;b.classList.add('flash');
    clearTimeout(b.flashT);
    b.flashT=setTimeout(function(){ b.classList.remove('flash'); }, FLASH_MS);
  }
  function draw(){
    if(!strip)return;
    if(SOLO){ rail();sendKey();front();return; }          /* 탭 줄·묶음·칸 수 손잡이가 없다 */
    var row=tabs, solo=row.length<2, n=L.vis.length, ci=gAt(GV, frontId), act=document.activeElement;
    var hot=anyMulti()&&act&&act.closest('#desk-strip [role=tab]');        /* 나란히의 탭 줄은 포커스가 지금 칸과 따로 논다(판단 50) — 창에 묶음이 하나라도 있으면(10절 물음 5) */
    if(many())strip.setAttribute('aria-multiselectable','true');else strip.removeAttribute('aria-multiselectable');
    for(var i=0;i<row.length;i++){
      var t=row[i], e=t.el||(t.el=mkTab(t)), on=t.id===frontId, v=spotOf(L, t);
      var gi=gAt(GV, t.id), g=GV[gi], k=g?g.ids.length:1, gn=gNum(GV, gi), bk=k>1&&gi!==ci, away=k>1&&gi===ci&&v<0;
      e.classList.toggle('on',on);e.classList.toggle('vis',v>=0&&!on);e.classList.toggle('num',t.key==='issue');e.classList.toggle('solo',solo);
      e.classList.toggle('bk',bk);e.classList.toggle('away',away);
      e.setAttribute('aria-selected',v>=0?'true':'false');e.tabIndex=(hot?e===hot:on)?0:-1;
      if(on)e.setAttribute('aria-current','true');else e.removeAttribute('aria-current');
      e.querySelector('.gi').textContent=t.icon;
      /* 탭 글(판단 93·112·114) — 지금 묶음은 이름 그대로, 뒤 묶음은 #번호만, 좁아서 숨은 칸은 「숨김 · #번호」 */
      e.querySelector('.nm').textContent=away?'숨김 · '+shortOf(t):bk?shortOf(t):t.name;
      /* 읽어 주기 이름과 마우스 올림 글(설계 4.2, 판단 91·85·114) — Alt 번호는 9번째부터 9 */
      var where=k>1?'묶음 '+gn+' · '+k+'칸 중 '+WHERE[k][g.ids.indexOf(t.id)]+(away?' — 좁아서 물러났다, 넓히면 돌아온다':'')+' · Alt+'+Math.min(gn, 9):'낱탭';
      var said=t.name+', '+where+(on?', 지금 칸':''), why=t.news&&t.why&&v<0?' — 뒤에 있는 동안 '+t.why:'';   /* 뒤 대화 칸의 까닭은 끝에(#20156 판 2) */
      e.setAttribute('aria-label',said+why);
      e.title=said+' · 오른쪽 클릭: 붙이기·떼기'+why;
      drawState(t, e);
      e.querySelector('.x').setAttribute('aria-label',t.name+' 칸 닫기');
    }
    /* 빈 칸 탭(판단 103·116) — 지금 칸이라 늘 선다. 아이콘 없이 「빈 칸 — 고르는 중」, 닫기는 그만두기 */
    if(pickAt){
      var pe=pickTab(), pg=gAt(GV, '~pick'), pp=GV[pg], pk=pp.ids.length, pn=gNum(GV, pg);
      pe.classList.add('on');pe.setAttribute('aria-selected','true');pe.setAttribute('aria-current','true');
      pe.tabIndex=(hot?pe===hot:true)?0:-1;
      var ps='빈 칸 — 붙일 화면 고르는 중, 묶음 '+pn+' · '+pk+'칸 중 '+WHERE[pk][pp.ids.indexOf('~pick')]+' · Alt+'+Math.min(pn, 9)+', 지금 칸';
      pe.setAttribute('aria-label',ps);pe.title=ps;
    }
    /* 탭 줄 = 낱탭과 묶음 상자의 차례(판단 67·101). G 에 없는 탭(그릴 때 아직 안 고친 것)은 끝에 낱탭으로.
       순서가 다를 때만 옮긴다 — 포커스를 쥔 탭을 떼었다 붙이면 포커스가 빠진다 */
    var top=[], put=[], made=[];
    GV.forEach(function(g, gi){
      var els=g.ids.map(function(id){ return id==='~pick'?pickEl:(tabById(id)||{}).el; }).filter(Boolean);
      put=put.concat(g.ids);
      if(g.ids.length<2||els.length<2){ top=top.concat(els); return; }
      var b=boxEl(g.id), c=b.firstChild, gn=gNum(GV, gi), kids=[c].concat(els);
      b.classList.toggle('gon',gi===ci);
      c.firstChild.textContent=gn;
      c.title='묶음 '+gn+' · '+g.ids.length+'칸 — 누르면 붙이기·떼기 메뉴 (탭에서 Shift+F10) · Alt+'+Math.min(gn, 9);
      kids.forEach(function(x, j){ if(b.children[j]!==x)b.insertBefore(x, b.children[j]||null); });
      while(b.children.length>kids.length)b.removeChild(b.lastChild);
      b.style.minWidth='';
      made.push(b);top.push(b);
    });
    row.forEach(function(t){ if(put.indexOf(t.id)<0)top.push(t.el); });
    top.forEach(function(x, j){ if(strip.children[j]!==x)strip.insertBefore(x, strip.children[j]||null); });
    while(strip.children.length>top.length)strip.removeChild(strip.lastChild);
    /* 상자 최소 폭은 칸 탭 최소 폭의 합 + 칩 + 테두리 2(설계 4.1, 10절 답 (나)) — CSS 의 자동 최소 폭은 제목 글자 전체라 상자가 안 준다.
       줄어드는 것은 지금 묶음의 이슈 탭(128, 알약이 있으면 208)뿐이고, 그 밖의 탭은 제 폭 그대로다. 탭 줄에 붙인 뒤에 잰다 — 문서 밖의 새 상자는
       계산된 폭이 비어(min-width ""·offsetWidth 0) 묶음이 생기는 첫 그리기에서 상자가 2px 로 줄었다 */
    made.forEach(function(b){
      var mw=2;
      for(var j=0;j<b.children.length;j++){
        var x=b.children[j], cut=x.classList.contains('num')&&!x.classList.contains('bk')&&!x.classList.contains('away');
        mw+=cut?parseFloat(getComputedStyle(x).minWidth)||0:x.offsetWidth;
      }
      b.style.minWidth=mw+'px';
    });
    /* 묶음이 풀리면 상자를 걷는다 */
    for(var id in grpBox)if(!GV.some(function(g){ return g.id===id&&g.ids.length>1; })){ if(grpBox[id].parentNode)grpBox[id].parentNode.removeChild(grpBox[id]); delete grpBox[id]; }
    if(act&&act.isConnected&&act.closest&&act.closest('#desk-strip [role=tab]')&&document.activeElement!==act)act.focus({preventScroll:true});
    rail();sendKey();front();drawView();edges();secDraw();
    if(D.bar&&D.bar.repeek)D.bar.repeek();          /* 표시줄 첫 칸의 「이 화면만 X」 — 앞 칸이 바뀌면 그 칸 문서의 잠시 보기로(이슈 #20179 판 4 작업 8) */
  }
  /* 칸의 iframe 자리 — 보이는 칸은 왼쪽부터 같은 폭이고, 안 보이는 칸은 마지막 크기를 남긴 채 가린다. 옮겨 붙이면 화면이 다시 실리므로 left·width 만 바꾼다 */
  function span(e, i, n){ e.style.left=100*i/n+'%'; e.style.width=100/n+'%'; }
  function seat(t){
    t.frame.className=isv(t)&&!t.fail?'':'off';
    if(isv(t))span(t.frame, spotOf(L, t), L.vis.length);else shed(t);
  }
  /* ── 칸에 딸린 줄과 판(판단 51·66) — 보이는 칸마다 제 폭에만 선다. 새 변경 줄(.pb)은 본문을 줄 높이만큼 밀고, 판(.pf)은 못 열었거나 새 칸이 1초 넘게
     빌 때 그 자리를 채운다. 앞 문서가 남아 있으면 여는 중이어도 안 덮는다 ── */
  function empty(t){ var w=win(t); return !w||w.location.href==='about:blank'; }
  function peel(t, k){ if(t[k]){ t[k].remove(); t[k]=null; } }
  function stick(t, k, e){
    e.setAttribute('data-id',t.id);
    e.addEventListener('pointerdown', function(x){ if(x.button<3)pick(t); });
    e.addEventListener('focusin', function(){ pick(t); });
    slots.insertBefore(e, t.frame);
    t[k]=e;
  }
  function mkPlate(t, k){
    var e=document.createElement('div'), i=mkIcon(k==='fail'?'warning':'progress_activity'), tx=document.createElement('p');
    e.className='pf';e.setAttribute('data-k',k);e.setAttribute('role',k==='fail'?'alert':'status');
    tx.className='tx';tx.textContent=k==='fail'?'이 칸을 열지 못했다':(t.to===t.url?t.name:labelOf(t.to, menu))+' 여는 중';
    if(k!=='fail')i.classList.add('wait');
    e.appendChild(i);e.appendChild(tx);
    if(k==='fail')e.appendChild(mkBtn('다시 싣기', 'ghost', function(){ retry(t); }));
    return e;
  }
  function plates(t){
    var v=spotOf(L, t), n=L.vis.length, k=v<0?'':t.fail?'fail':t.slow&&empty(t)?'wait':'', h=0;
    if(v<0||!t.news||t.fail)peel(t, 'pb');
    else if(!t.pb){
      stick(t, 'pb', mkBar('뒤에 있는 동안 바뀐 것이 있다. 읽던 자리는 그대로 두었다.', 'refresh', mkBtn('다시 받기', 'ghost', function(){ renew(t); })));
      t.pb.classList.add('pb');t.pb.hidden=false;
    }
    if(t.pf&&t.pf.getAttribute('data-k')!==k)peel(t, 'pf');
    if(k&&!t.pf)stick(t, 'pf', mkPlate(t, k));
    if(v<0)return;
    if(t.pf)span(t.pf, v, n);
    if(t.pb){ span(t.pb, v, n); h=t.pb.offsetHeight; }
    t.frame.style.top=h?h+'px':'';t.frame.style.height=h?'calc(100% - '+h+'px)':'';
  }
  /* 칸 자리 — 보이는 칸과 거기 딸린 것, 지금 칸 테두리, 칸 사이 선. 칸 줄 밑 줄은 기동 바뀜(판단 33)과 안내들이다 */
  function front(){
    var n=L.vis.length;
    for(var i=0;i<tabs.length;i++)if(tabs[i].frame){ seat(tabs[i]); plates(tabs[i]); }
    if(pickBox)span(pickBox, L.vis.indexOf('~pick'), n);             /* 빈 칸 판 — iframe 대신 그 자리(설계 4.4) */
    var ft=tabById(frontId);span(rim, ft?spotOf(L, ft):L.vis.indexOf(frontId), n);rim.hidden=n<2;
    lines.forEach(function(e, k){ e.hidden=k+2>n; e.style.left=100*(k+1)/n+'%'; });
    var pens=stale&&tabs.some(tossHeld), miss=stale&&tabs.filter(unsent)[0], todo=[];
    if(pens)todo.push('쓰던 글을 보내');
    if(miss)todo.push('「'+called(miss.id)+'」 칸의 못 보낸 알림을 확인하');
    if(stale&&answers('unseen'))todo.push('아래 줄의 답 알림을 닫으');
    bars.boot.hidden=!todo.length;
    if(todo.length)setText(bars.boot, '관제소가 새로 올라왔다 — '+todo.join('고 ')+'면 새로 읽는다');
    bars.login.hidden=!(nologin&&(answers('unseen')||tabs.some(function(x){ return tossHeld(x)||unsent(x); })));
    if(lesson&&!(lesson.split?many():tabById(lesson.from)&&tabById(lesson.to)))lesson=null;      /* 닫은 칸은 「남아 있다」가 아니다 */
    bars.hint.hidden=!lesson;
    if(nosend&&nosend.id!==frontId)nosend=null;
    bars.send.hidden=!nosend;
    if(nosend)setText(bars.send, nosend.why);
    if(lesson)setText(bars.hint, hintText());
  }
  /* ── 첫 안내(판단 36) — 기기마다 처음 한 번, 링크·메뉴로 다른 칸에 옮겨 갈 때. 세울 때 적어 두어 안 누르고 떠나도 다시 안 선다.
     lesson — 지금 선 줄의 {from, to} 칸. 떠난 칸이 다시 앞에 서면 어느 길로 왔든 걷는다(앞 칸 바꾸기는 show 한 길이다).
     처음 2~3칸 묶음이 생길 때의 안내(판단 81)는 {split:true} 로 같은 줄을 쓰고 나중 것이 앞 것을 밀어낸다. 다른 묶음을 부르거나(show) 지금 묶음이 한 칸이 되면 걷는다 ── */
  var lesson=null;
  function once(k){
    try{
      if(localStorage.getItem(k))return false;
      localStorage.setItem(k, '1');
      return true;
    }catch(e){ return false; }
  }
  function teach(was, t, via){
    if(SOLO)return;
    if(lesson&&!lesson.split){ if(lesson.from===t.id)lesson=null; return; }
    if(was&&(via==='link'||via==='menu')&&once(TAUGHT))lesson={from:was.id, to:t.id};
  }
  /* 줄 안의 칸 이름 — 이슈 한 건은 `#번호` 만, 그 밖은 탭 이름(실린 뒤 화면 이름으로 바뀌면 따라간다) */
  function called(id){
    var t=tabById(id), u=t.loading&&t.to||t.url;
    return keyOf(u, menu)==='issue'?labelOf(u, menu):t.name;
  }
  function hintText(){
    if(lesson.split)return '나란히 둔 칸은 탭 줄에서 상자 하나로 묶인다. 상자 앞 번호를 누르거나 탭을 오른쪽 클릭(탭 줄에서 Shift+F10)하면 붙이기·떼기 메뉴가 열리고, Alt+번호로 묶음을 오간다.';      /* 판단 81 */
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
  /* ── 칸 수 손잡이(판단 42·62·72·113·114, 설계 4.3) — 지금 묶음의 칸 수다. 켜진 수는 빈 칸까지 센다. 폭이 모자라 덜 서면 머리글이 「좁아서 n/k칸」,
     붙일 낱탭이 없어 못 올리는 수는 흐리다. 누르면 사람의 길(count) — 올리면 빈 칸 고르기 ── */
  function mkView(){
    view=document.createElement('div');
    view.id='desk-view';view.setAttribute('role','radiogroup');view.setAttribute('aria-label','나란히 볼 칸 수');
    var lb=document.createElement('span');
    lb.className='lb';view.appendChild(lb);
    function mk(n){
      var b=document.createElement('button'), tx=document.createElement('span');
      b.type='button';b.setAttribute('role','radio');b.setAttribute('data-n',n);b.setAttribute('aria-keyshortcuts','Alt+Shift+'+n);
      tx.textContent=n+'칸';b.appendChild(tx);
      b.addEventListener('click', function(e){
        if(b.getAttribute('aria-disabled')==='true')return;
        count(n, e.detail?'마우스':'키');
        if(e.detail&&!pickAt)focusSlot(tabById(frontId));          /* 마우스로 눌렀다 — 키로 누른 것(0)은 손잡이에 남는다(판단 50). 빈 칸이 섰으면 목록에 있다 */
      });
      view.appendChild(b);
    }
    for(var i=1;i<=MAX;i++)mk(i);
    view.addEventListener('mousedown', function(e){ if(e.button===0)e.preventDefault(); });
    view.addEventListener('keydown', function(e){
      var d=e.key==='ArrowRight'?1:e.key==='ArrowLeft'?-1:0, b=e.target.closest('[data-n]');
      if(!d||!b||e.defaultPrevented||e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;
      e.preventDefault();
      var to=view.querySelector('[data-n="'+(+b.getAttribute('data-n')+d)+'"]');
      if(to&&to.getAttribute('aria-disabled')!=='true'){ to.focus(); count(+to.getAttribute('data-n'), '키'); }
    });
    strip.parentNode.insertBefore(view, strip.nextSibling);
  }
  function drawView(){
    if(!view)return;
    var n=L.vis.length, less=n<L.want, lb=view.querySelector('.lb'), bs=view.querySelectorAll('[data-n]');
    var open=innerWidth>=1180&&!document.documentElement.classList.contains('navfold');          /* 접을 수 있는 메뉴가 펴져 있다 */
    var gi=pickAt?pickGi():gAt(G, frontId), room=L.want+(gi<0?0:gCands(tabs, G, gi, pickAt?pickAt.prev:frontId).length);   /* 빈 칸까지 센 칸 수 + 붙일 낱탭 수 */
    lb.textContent=less?'좁아서 '+n+'/'+L.want+'칸':'이 묶음';lb.classList.toggle('short',less);
    lb.title=less?'칸 하나에 '+MIN_W+'px 가 있어야 선다 — 창을 넓히'+(open?'거나 메뉴를 접으면 ':'면 ')+L.want+'칸이 된다':'';
    for(var i=0;i<bs.length;i++){
      var c=i+1, off=c>room;
      bs[i].setAttribute('aria-checked',c===L.want?'true':'false');bs[i].tabIndex=c===L.want?0:-1;
      bs[i].setAttribute('aria-disabled',off?'true':'false');
      bs[i].title=off?'붙일 낱탭이 없다':c===1?'지금 칸만 본다 — 묶음 풀기':c>L.want?'지금 묶음을 '+c+'칸으로 — 빈 칸에서 붙일 낱탭을 고른다':'지금 묶음을 '+c+'칸으로';
      bs[i].title+=' (Alt+Shift+'+c+' · 탭 줄에서 '+c+')';
    }
  }
  /* 셸이 세우는 것들 — 칸 수 손잡이, 칸 줄 밑 줄 자리(본문을 밀 뿐 덮지 않는다), 지금 칸 테두리와 칸 사이 선, 닫기 확인 창(판단 13) */
  function build(){
    if(!SOLO)mkView();
    var box=document.getElementById('desk-bars')||document.createElement('div');      /* 서버가 「이 주소는 예비 길이다」 줄을 세웠으면 그 자리를 잇는다(이슈 #20149) */
    box.id='desk-bars';
    bars={hint:mkBar('', 'info', mkBtn('알았다', 'ghost', function(){ lesson=null; draw(); focusSlot(tabById(frontId)); })),
          boot:mkBar('', 'info'),
          login:mkBar('로그인이 풀렸다 — 새 창에서 로그인하고 돌아오면 쓰던 글을 보낼 수 있다', 'warning',
                      mkBtn('새 창에서 로그인', 'ghost', function(){ window.open(base()+/*app*/'/issues?desk=0', '_blank', 'noopener'); })),
          send:mkBar('', 'info', mkBtn('알았다', 'ghost', function(){ nosend=null; draw(); focusSlot(tabById(frontId)); }))};
    for(var b in bars)box.appendChild(bars[b]);
    slots.parentNode.insertBefore(box, slots);
    function over(cls){ var e=document.createElement('div'); e.className=cls; e.hidden=true; slots.appendChild(e); return e; }
    rim=over('pc');
    liveEl=document.createElement('div');liveEl.className='srlive';liveEl.setAttribute('role','status');      /* 옮김 알림을 읽어 주는 한 곳(설계 6.4) */
    slots.parentNode.appendChild(liveEl);
    for(var k=1;k<MAX;k++)lines.push(over('pd'));
    askBox=document.createElement('dialog');
    askBox.id='desk-ask';askBox.setAttribute('role','alertdialog');askBox.setAttribute('aria-labelledby','desk-ask-p');
    var p=askP=document.createElement('p'), acts=document.createElement('div'), keep=askNo=mkBtn(ASK_CLOSE.no, 'ghost', function(){ askBox.close(); });
    p.id='desk-ask-p';p.textContent=ASK_CLOSE.q;
    keep.autofocus=true;
    acts.className='acts';acts.appendChild(keep);
    acts.appendChild(askYes=mkBtn(ASK_CLOSE.yes, 'danger', function(){ var a=askThen; askThen=null; askBox.close(); if(a)a.yes(); }));
    /* 「닫지 않기」·Esc — `close` 사건은 한 박자 뒤에 온다. 그새 다시 물었으면 앞 물음의 것이라 버린다 */
    askBox.addEventListener('close', function(){ var a=askThen; if(askBox.open||!a)return; askThen=null; if(a.no)a.no(); });
    askBox.appendChild(p);askBox.appendChild(acts);
    slots.parentNode.appendChild(askBox);
  }
  /* 쓰던 글을 버릴지 묻는다(판단 13·31) — yes 는 「닫기」, no 는 「닫지 않기」와 Esc. words {q, yes, no} 를 주면 그 글로 묻는다 */
  function ask(yes, no, words){
    var w=words||ASK_CLOSE;
    askP.textContent=w.q;askYes.textContent=w.yes;askNo.textContent=w.no;
    askThen={yes:yes, no:no};
    if(!askBox.open)askBox.showModal();
  }
  /* 레일 켜짐 — 앞 칸 열쇠의 메뉴 줄(이슈 한 건과 이슈 탭은 「이슈」, `railKey`) */
  function rail(){
    var t=tabById(frontId)||(pickAt&&tabById(pickAt.prev)), k=t?railKey(t.key):'';      /* 빈 칸 동안은 고르기 전 칸 */
    var as=document.querySelectorAll('aside.drawer a.ditem'), dr=document.querySelector('aside.drawer'), onEl=null, onP='';
    for(var i=0;i<as.length;i++){
      var p='';
      try{ var x=new URL(as[i].href); p=x.origin===location.origin?rel(x.pathname):''; }catch(e){ p=''; }
      var on=!!k&&p===k;
      as[i].classList.toggle('on',on);
      if(on)as[i].setAttribute('aria-current','page');else as[i].removeAttribute('aria-current');
      if(on&&!onEl){ onEl=as[i]; onP=p; }
    }
    if(dr)renSync(dr, onEl, onP);
    /* 켜진 칸이 바뀌면 메뉴 칸의 새 답 표지도 다시 그린다 — 대화 화면이 앞이면 칠하지 않는다(web/menucnt.js `mark`) */
    try{ if(window.wdMenuCnt)window.wdMenuCnt.paint(); }catch(e){}
  }
  /* 레일 지금 줄 입구(이슈 #20485 판단 29·71) — 서버(`ui._ren`)는 그 쪽의 지금 줄 하나만 `div.ritem`(줄 + `a.dren`)으로 싸 내린다. 이 셸은
     `.on` 을 칸마다 옮기므로 입구도 따라 옮긴다: 옛 싸개를 풀고, 새 지금 줄 `on`(앱 경로 `p`)이 화면 줄이면 다시 싼다. 화면 줄이 아닌 것은
     검색·바깥 링크·끝 줄 「내 메뉴 고치기」(`data-edit`)와 고치기 화면 자신이다(서버는 모집단 `factory_names` 로 가른다 — 드로어에 서는
     줄 가운데 모집단 밖은 이 넷뿐이다). 이름은 줄의 `span.dlb`, 주소는 서버와 같은 `WD_BASE` + 고치기 화면 + `?rename=<경로>` 다. */
  function renSync(dr, on, p){
    var old=dr.querySelector('.ritem'), edit=(window.WD_BASE||'')+'/settings/menu';
    if(old&&on&&old.children[0]===on)return;
    if(old){
      var a=old.querySelector('a.ditem');
      if(a)old.parentNode.insertBefore(a, old);
      old.parentNode.removeChild(old);
    }
    if(!on||!p||/^\/(search|settings\/menu)$/.test(p)||on.target==='_blank'||on.hasAttribute('data-edit'))return;
    var nm=on.querySelector('.dlb'), say='「'+(nm?nm.textContent.trim():'')+'」 이름 바꾸기';
    var w=document.createElement('div'), r=document.createElement('a');
    w.className='ritem'; r.className='dren';
    r.setAttribute('href', edit+'?rename='+encodeURIComponent(p));
    r.setAttribute('aria-label', say); r.setAttribute('title', say);
    r.innerHTML='<span class="msr" aria-hidden="true">edit_note</span>';
    on.parentNode.insertBefore(w, on); w.appendChild(on); w.appendChild(r);
  }
  /* ── 메뉴 고침(이슈 #20485 판 3) — 고치기 화면(`web/mymenu.js`)이 저장하거나 되돌리면 `wd-desk` 채널로 알린다(다른 창의 셸도 받는다). 레일은 이
     문서 것이라 칸만 다시 열어서는 안 바뀐다. 서버가 그린 메뉴 있는 화면 한 장(`desk=0`)을 받아 레일 줄을 갈고, 같은 문서의 고치기 행에서 이름을
     읽어 칸 이름 표(`menu`)·탭 이름·열린 화면의 제목을 맞춘다 ── */
  var menuNo=0;
  function remenu(){
    var no=++menuNo;
    fetch(base()+'/settings/menu?desk=0', {cache:'no-store', credentials:'same-origin'}).then(function(r){ return r.ok?r.text():null; }).then(function(s){
      if(s===null||no!==menuNo)return;                 /* 잇달아 저장했다 — 마지막 것만 그린다 */
      var d=new DOMParser().parseFromString(s, 'text/html'), now=d.querySelector('aside.drawer'), dr=document.querySelector('aside.drawer'), lab={};
      if(!now||!dr)return;
      Array.prototype.forEach.call(d.querySelectorAll('.mm-row[data-p]'), function(r){ lab[r.getAttribute('data-p')]=r.getAttribute('data-label'); });
      if(!(window.wdMenuCnt&&window.wdMenuCnt.rows(dr, now)))menuNames(dr, lab);      /* 줄은 web/menucnt.js `rows` 가 간다(폰 단계 셸의 칸과 한 벌) */
      retitle(lab);
      rail();draw();
      if(window.wdMenuCnt)window.wdMenuCnt.paint();      /* 새 줄에 숫자를 다시 단다 */
    }).catch(function(e){ if(window.console)console.warn('desk menu', e); });
  }
  function menuNames(dr, lab){
    Array.prototype.forEach.call(dr.querySelectorAll('a.ditem'), function(a){
      var p='', l=a.querySelector('.dlb'), b=a.parentNode.querySelector('.dren');
      try{ var x=new URL(a.href); p=x.origin===location.origin?rel(x.pathname):''; }catch(e){}
      if(!l||!lab[p])return;
      l.textContent=lab[p];l.setAttribute('title', lab[p]);
      if(b&&b.parentNode===a.parentNode){ b.setAttribute('aria-label', '「'+lab[p]+'」 이름 바꾸기');b.setAttribute('title', '「'+lab[p]+'」 이름 바꾸기'); }
    });
  }
  /* 옛 메뉴 이름을 그대로 쓰던 탭 이름과 화면 제목만 바꾼다 — 화면이 스스로 지은 제목(「결정 3건」)은 둔다(서버 `ui.page` 와 같은 규칙) */
  function retitle(lab){
    menu.forEach(function(m){
      var was=m[1], now=lab[m[0]];
      if(!now||now===was)return;
      m[1]=now;
      tabs.forEach(function(t){
        if(t.key!==m[0])return;
        try{
          var d=win(t)&&win(t).document, h=d&&d.querySelector('.top h1');
          if(h&&!h.children.length&&squash(h.textContent)===was){
            h.textContent=now;
            if(d.title.indexOf(was)===0)d.title=now+d.title.slice(was.length);
          }
        }catch(e){}
        if(t.name===was){ t.name=now; if(t.frame)t.frame.title=now; }
      });
    });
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
  /* 탭 줄을 넘겨 그 탭을 보인다(판단 112) — 양끝 「가려진 탭 수」 자리 40px 를 비워 두고(남는 폭이 모자라면 줄인다), 지금 묶음 탭이면 번호 칩까지
     상자째 보인다(상자가 줄보다 넓으면 탭만) */
  function reveal(t){
    if(!t||!t.el||!strip)return;
    var i=gAt(GV, t.id), g=GV[i], b=g&&g.ids.length>1&&i===gAt(GV, frontId)?grpBox[g.id]:null;
    var e=b&&b.offsetWidth<=strip.clientWidth-16?b:t.el;
    var sr=strip.getBoundingClientRect(), r=e.getBoundingClientRect(), l=r.left-sr.left-strip.clientLeft, rr=r.right-sr.left-strip.clientLeft;
    var m=Math.max(0, Math.min(40, (strip.clientWidth-(rr-l))/2));
    if(l<m)strip.scrollLeft+=l-m;
    else if(rr>strip.clientWidth-m)strip.scrollLeft+=rr-strip.clientWidth+m;
  }
  /* 탭 줄 양끝 — 가려진 탭 수 「‹ n」·「n ›」(판단 112). 누르면 그쪽으로 넘긴다. 키보드는 탭 줄 ←·→ 가 가려진 탭을 보이게 넘긴다(그래서 읽어 주기에서 숨긴다) */
  var moreEl={};
  function edges(){
    var app=strip&&strip.parentNode;
    if(!app)return;
    var sr=strip.getBoundingClientRect(), ar=app.getBoundingClientRect(), n={l:0, r:0};
    tabs.concat(pickAt?[PICK]:[]).forEach(function(t){          /* 빈 칸 탭도 탭이다 */
      if(!t.el||!t.el.isConnected)return;
      var r=t.el.getBoundingClientRect();
      if(r.left<sr.left+7)n.l++;else if(r.right>sr.right-7)n.r++;          /* 탭 줄 안쪽 여백 8 에 1px 여유 — 줄 끝이 소수 px 면(옆 단추 폭) 끝까지 넘긴 마지막 탭이 가려졌다고 셌다 */
    });
    ['l','r'].forEach(function(k){
      var b=moreEl[k];
      if(!b){
        b=moreEl[k]=document.createElement('span');
        b.className='dmore '+k;b.setAttribute('aria-hidden','true');
        b.appendChild(mkIcon(k==='l'?'chevron_left':'chevron_right'));b.appendChild(document.createElement('b'));
        b.addEventListener('mousedown', function(e){ e.preventDefault(); });
        b.addEventListener('click', function(){ strip.scrollBy({left:(k==='l'?-1:1)*strip.clientWidth*0.8}); });
        app.appendChild(b);
      }
      b.hidden=!n[k];
      if(!n[k])return;
      b.lastChild.textContent=n[k];
      b.title=(k==='l'?'왼쪽':'오른쪽')+'에 가려진 탭 '+n[k]+'개 — 누르면 넘긴다 (탭 줄에서 '+(k==='l'?'←':'→')+')';
      b.style.top=Math.round(sr.top-ar.top)+'px';b.style.height=Math.round(sr.height)-1+'px';
      b.style.left=(k==='l'?Math.round(sr.left-ar.left):Math.round(sr.right-ar.left)-b.offsetWidth)+'px';
    });
  }
  /* 위층에 적을 주소 — 서버가 셸을 내는 주소여야 새로 읽어도 셸이 돌아온다. 질의 `desk=1` 이 셸 표지라 어느 화면이든 늘 단다(이슈 #20219) —
     안 달면 F5 나 배포 뒤 셸이 스스로 새로 읽을 때 칸 줄이 사라진다. 이슈 하위 주소(첨부·리포트 등)는 칸 안에서는 그 이슈 칸에 머물지만
     셸 허용 목록 밖이라(`desk.screen_key`: 상세·대화 면·이슈 둘레만) 위층에는 그 이슈 상세를 적는다(topPath) */
  function topOf(u){
    var x=new URL(topPath(u), location.origin);
    x.searchParams.set('desk','1');
    return x.pathname+x.search+x.hash;
  }
  /* 위층 주소는 앞 칸 주소를 따른다(판단 21) — 기록을 쌓지 않는다 */
  function sync(){
    var t=tabById(frontId);
    if(!t)return;
    try{ history.replaceState(SOLO?{wdSolo:t.id}:history.state, '', base()+topOf(t.url)); }catch(e){}
    document.body.toggleAttribute('data-talk', TALK_RE.test(pathOf(t.url)));
    if(t.name)document.title=brand?brand+' · '+t.name:t.name;   /* 화면(`ui.page`)의 「<브랜드> · <제목>」 꼴 */
    if(SOLO)soloTitle(t);
  }

  /* ── 칸 ── */
  function mkFrame(t, href, next){
    var f=document.createElement('iframe');
    f._no=++frameNo;
    if(!next)tag(t, f);
    f.addEventListener('load', function(){ if(t.next===f&&!blankWin(f))take(t); if(t.frame===f){ landed(t); restore(t); } });
    f.src=href;
    return f;
  }
  function tag(t, f){ f.id='desk-f-'+t.id;f.setAttribute('data-id',t.id);f.setAttribute('role','tabpanel');f.title=t.name; }
  function blankWin(f){ try{ return f.contentWindow.location.href==='about:blank'; }catch(e){ return false; } }
  /* ── 산 칸이 다른 문서로 갈 때도 새 iframe 이다(「탭으로」, 이슈 #20682) ── 창의 기록 한 칸은 그때 칸마다 무슨 문서였는지 들고 있어, 같은 iframe 을
     `location.replace` 로 옮기면 창의 ← 가 위층과 함께 그 iframe 도 옛 문서로 되돌린다. 막을 길이 없고(cancelable 이 거짓이고 stop() 도 안 듣는다) 그 칸에
     쓰던 글이 사라진다(2026-12-24 실측). 기록에 없는 iframe 은 브라우저가 안 건드린다. 새 문서가 실리기 시작할 때까지 앞 문서가 그대로 서 있고(next),
     바뀐 뒤에도 새 화면이 그려질 때까지 그 위에 남긴다(old) — `location.replace` 때 브라우저가 하던 것과 같다 */
  var VEIL_MS=500;
  function ahead(t, href){
    drop(t);t.post=null;
    t.next=mkFrame(t, href, true);
    t.next.className='off';
    slots.insertBefore(t.next, t.frame);
  }
  function drop(t){ if(t.next)t.next.remove(); t.next=null; }
  /* 새 문서가 실리기 시작했다 — 그 iframe 이 칸이 된다. 앞 문서의 떠나는 손잡이(자리 적기, 미룬 보내기)는 새 문서의 스크립트보다 먼저 돌아야 한다 */
  function take(t){
    var old=t.frame, f=t.next, w=win(t), held=document.activeElement===old;
    t.next=null;shed(t);
    if(w){
      try{ w.dispatchEvent(new w.PageTransitionEvent('pagehide', {persisted:false})); w.__wdDeskGone=1; }catch(e){}
    }
    old.removeAttribute('id');old.removeAttribute('data-id');old.removeAttribute('role');
    old.style.pointerEvents='none';old.setAttribute('aria-hidden', 'true');
    t.frame=f;t.old=old;tag(t, f);seat(t);plates(t);
    if(held)f.focus();
    old.inert=true;
    setTimeout(function(){ if(t.old===old)shed(t); }, VEIL_MS);
  }
  function shed(t){ if(t.old)t.old.remove(); t.old=null; }
  /* 새 문서가 섰다 — 그려진 다음에 앞 문서를 걷는다 */
  function unveil(t){
    var old=t.old;
    if(old)requestAnimationFrame(function(){ requestAnimationFrame(function(){ if(t.old===old)shed(t); }); });
  }
  function create(u, at, id, seen){        /* 칸 기록과 탭 자리만 — iframe 은 mount 가 세운다 */
    var t={id:id||('t'+(nextNo++)), key:keyOf(u, menu), url:u, seen:seen||0, born:0, saw:0, rest:null, place:null, frame:null, next:null, old:null,
           back:[], past:[], then:[], mode:null, to:null, due:null, loading:false, slow:false, fail:false, pen:false, news:false, late:false, seq:0, posts:0,
           pb:null, pf:null, spot:null, mark:null, why:''};
    t.name=labelOf(u, menu);t.icon=iconOf(t.key);
    tabs.splice(Math.max(0, Math.min(at, tabs.length)), 0, t);
    return t;
  }
  /* 새 iframe 으로 싣는다(새 칸·쉬던 칸·못 연 칸) — 새 iframe 의 첫 이동은 기록을 남기지 않는다. 앞 문서가 쌓은 것(past)은 문서와 함께 갔다 */
  function mount(t, u, kind){
    var old=t.frame;
    t.rest=null;t.past=[];t.posts=0;
    if(SOLO)soloFresh(t);
    drop(t);shed(t);t.post=null;
    begin(t, u, kind);
    t.frame=mkFrame(t, slotHref(u));seat(t);
    if(old)slots.replaceChild(t.frame, old);else slots.insertBefore(t.frame, rim);
  }
  /* ── 「여는 중」·「못 열었다」(판단 32) — 이동이 시작되면 시계를 걸고 문서가 서기 시작하면(adopt, `slot.js` 가 없는 문서는 landed) 걷는다.
     kind: 'ask'(처음 여는 주소 — 내려받기일 수 있다) · 'post'(화면이 낸 제출 — 20초가 지나도 판으로 덮지 않는다. 다시 싣으면 친 글이 사라진다) ── */
  function begin(t, u, kind){
    calm(t);
    t.to=t.due=u;t.loading=true;t.fail=false;t.began=Date.now();
    t.how=t.mode==='back'?'back':'open';t.aside=false;
    queueMicrotask(function(){ t.aside=!isv(t); });          /* 부르는 쪽이 싣자마자 앞에 세운다 — 그 일이 끝난 뒤에 본다 */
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
    var c=t.peek=new AbortController(), blank=empty(t);
    fetch(slotHref(t.to), {credentials:'same-origin', cache:'no-store', signal:c.signal}).then(function(r){
      var dl=r.status===204||/^\s*attachment/i.test(r.headers.get('content-disposition')||'');
      if(t.peek!==c)return;
      c.abort();t.peek=null;
      if(dl)stay(t, blank);
    }).catch(function(){});
  }
  /* 이동이 문서를 바꾸지 않고 끝났다 */
  function stay(t, blank){
    calm(t);t.loading=false;t.mode=t.due=null;
    if(t.next){ var f=t.next; t.next=null; setTimeout(function(){ f.remove(); }, 60000); }          /* 바로 걷으면 내려받기가 끊길 수 있다 */
    if(!blank||tabs.length<2){ unmoved(t); draw(); return; }
    if(SOLO){ soloUndo(t); return; }
    if(pickAt)stopPick(false);                   /* 아래 셈이 지금 칸을 쓴다 — 빈 칸('~pick')으로 돌아가면 안 된다 */
    /* 사람이 닫은 것이 아니다 — 그 칸을 부르기 전의 묶음·탭 차례·지금 칸으로 돌린다(갈림길 1, 설계 5.5).
       그새 사람이 다른 보이는 칸을 눌렀으면 지금 칸은 그 칸이다 */
    var u=undo&&undo.id===t.id?undo:null, was=u&&tabById(u.front);
    close(t.id, was?{front:t.id===frontId?u.front:frontId, G:u.G}:null);
  }
  function retry(t){ if(t){ mount(t, t.to||t.url); draw(); focusSlot(t); } }
  /* 지금 선 문서에서 조각만 다른 주소인가 — 옮겨도 문서가 안 바뀐다 */
  function onlyHash(t, href){
    var w=win(t);
    return !!w&&!!w.__wdDeskLanded&&!t.loading&&!t.fail&&href.indexOf('#')>=0&&w.location.href.split('#')[0]===(location.origin+href).split('#')[0];
  }
  /* 칸을 주소로 옮긴다 — 앞 문서를 세워 둔 채 새 iframe 에 싣는다(ahead). 칸 하나 꼴과 떠남을 막는 화면(브라우저가 묻게 한다)은 그 창의
     location.replace(그 이동은 셸이 시킨 것이라 칸의 navigate 가 막지 않는다), 쉬는 칸·못 읽는 문서(연결 오류 쪽)·못 연 칸은 바로 새 iframe */
  function go(t, u, mode){
    var href=slotHref(u), w=win(t), whole=location.origin+href;
    t.place=null;
    if(onlyHash(t, href)){
      /* 조각만 다르다 — 문서가 다시 안 실려 landed 가 안 온다. 화면이 스스로 쌓은 조각 이동과 같은 짝(past·back)으로 적는다 */
      hush++;
      if(mode!=='back'&&mode!=='swap'&&w.location.href!==whole){
        stack(t, {href:w.location.href, state:w.history.state, x:w.scrollX, y:w.scrollY, moved:true});
        leaveUrl(t);
      }
      try{ pass(w, href); moved(t, 'replace'); }finally{ hush--; }
      navGo(t, mode);
      return;
    }
    t.mode=mode;
    if(w&&!t.fail){
      begin(t, u, mode==='back'?'':'ask');
      if(!SOLO&&!blocks(t)){ ahead(t, href); navGo(t, mode); return; }
      try{ pass(w, href); navGo(t, mode); return; }catch(e){ /* 아래로 */ }
    }
    mount(t, u, mode==='back'?'':'ask');
    navGo(t, mode);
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
    var how=t.how;
    t.how=null;calm(t);unveil(t);
    if(w&&selfMade(w))try{ sessionStorage.removeItem(AUTO); }catch(e){}        /* 남으면 다음에 사람이 다시 읽은 것이 auto 로 적힌다 */
    t.fail=!w||status(w)>=500;
    arrive(t, t.fail?t.to:u);
    if(!t.fail){ if(how&&!t.aside&&isv(t))stood(t, w, how); catchUp(t); }
    else if(!w)locked();
    if(SOLO)soloLanded(t);
    cap();
    if(t.pen)soon();
  }
  /* ── 사외 길의 로그인이 풀렸다(이슈 #20148) — 칸은 로그인 화면으로 돌려보내지는데 그 화면은 틀 안에 안 선다(`server/portal.py` NO_FRAME).
     잃을 글이 없으면 셸째 새로 읽는다: 위층이 로그인 화면을 거쳐 셸 주소로 돌아오고 칸은 기록에서 선다(sweep). 쓰던 글이 있으면 보낼 수
     없으니 새 창에서 로그인하게 하고, 돌아와 풀린 것이 걷혔으면 못 연 칸만 다시 싣는다. 그동안 폼 제출은 막아 글을 남긴다(hook) ── */
  var nologin=false;
  function locked(){
    if(!document.body.hasAttribute('data-desk-keep'))return;
    fetch(base()+'/fresh?since=', {cache:'no-store', credentials:'same-origin', redirect:'manual'}).then(function(r){
      var was=nologin;
      nologin=r.type==='opaqueredirect';
      if(nologin)sweep();
      else if(was){ tabs.forEach(function(t){ if(t.fail)mount(t, t.to||t.url); }); draw(); }
    }).catch(function(){});
  }
  /* 같은 출처지만 이 콘솔이 아니다 — 팀 서버는 로그인·포털과 사람마다의 콘솔이 한 출처다 */
  function foreign(x){ return x.origin===location.origin&&(x.pathname+'/').indexOf(base()+'/')!==0; }
  /* 이동이 끝났다(섰거나 못 열었거나) — 칸 기록을 그 주소로 맞춘다. 못 연 칸의 뒤로는 앞 주소다(앞 문서가 쌓은 것은 버린다) */
  function arrive(t, u){
    if(u!==null&&u!==t.url){
      if(t.mode!=='back'&&t.mode!=='swap'&&t.url&&!sameAround(t.url, u))leaveUrl(t);          /* swap — 조수 대화끼리 옮기기는 기록을 안 쌓는다(결정 14) */
      t.url=u;t.key=keyOf(u, menu);
    }
    if(t.fail)t.past=[];
    if(undo&&undo.id===t.id)undo=null;
    if(nosend&&nosend.id===t.id)nosend=null;
    t.mode=t.due=null;t.loading=false;t.news=false;t.late=false;t.posts=0;
    t.name=t.fail?labelOf(t.url, menu):nameOf(t);t.icon=iconOf(t.key);
    t.pen=left(t)||(!t.fail&&losing(t));
    if(t.frame)t.frame.title=t.name;
    cover(t);draw();
    navLanded(t);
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
    if(aroundNo(u)&&t.name!==labelOf(u, menu)){ t.name=labelOf(u, menu); if(t.frame)t.frame.title=t.name; draw(); }          /* 이슈 둘레의 가운데가 바뀌었다 */
    navGo(t, how);
    if(t.id===frontId)sync();
    save();
  }
  /* ── 재는 줄(`GET /fresh?move=`, 이슈 #20060) — `fresh.js` 는 위층 창만 보내므로 칸 몫은 셸이 보낸다. 낱말은 `changes.MOVE_HOWS` 가 거른다.
     세는 것은 사람이 기다린 것뿐이다:
       slot      — 안 보이던 산 칸을 불렀다. 부른 때부터 다음 그림까지이고 서버에 묻지 않는다
       slot-…    — 보이는 칸에 문서가 새로 섰다(open·back·reload·auto). 쉬던 칸을 깨운 것은 wake. 값은 그 문서가 재어 둔 첫 그림과 첫 바이트다
     안 세는 것: 이미 보이는 칸으로 지금 칸만 옮긴 것(테두리만 바뀐다), 뒤에 연 칸과 뒤에서 실린 것, 칸을 닫아 다른 산 칸이 온 것, 같은 문서 안 이동 ── */
  var AUTO='wd.move.auto';
  /* 화면이 스스로 건 다시 읽기인가 — `fresh.js`·`mq.js` 는 읽기 직전에 제 주소를 적고, `slot.js` 는 제 창에 표시한다 */
  function selfMade(w){ try{ return !!w.__wdSelf||sessionStorage.getItem(AUTO)===w.location.pathname+w.location.search; }catch(e){ return false; } }
  /* 보이는 칸에 선 문서의 첫 그림·첫 바이트를 보낸다(`wdPane.paintOf`·`tell`) — 그새 칸 창이 바뀌었으면 안 보낸다 */
  function stood(t, w, how){
    WP.paintOf(w, function(paint, ttfb){ if(win(t)===w)WP.tell(w, pathOf(t.url), 'slot-'+how, paint, ttfb); });
  }
  function whenLanded(t, fn){
    if(!t.loading){ try{ fn(win(t)); }catch(e){} return; }
    t.then.push(fn);
  }
  /* 나란히에서 부를 때(판단 50)·빼앗긴 포커스를 돌려놓을 때·키로 묶음과 칸을 옮길 때(keys, 판단 70)는 그 칸의 마지막 자리로 간다 — Chrome 은 다른 문서가
     포커스를 가져가면 이 문서의 포커스 원소를 푼다. 커서 자리는 원소에 남아 있다. 한 번도 포커스를 안 받은 칸은 본문이다 */
  function focusSlot(t, keys){
    if(pickAt&&(!t||t===PICK)){ focusPick(); home=null; return; }       /* 빈 칸 동안 지금 칸 자리(tabById(frontId) 가 null) — 빈 칸 목록으로 */
    if(t&&t.fail&&t.id===frontId){ t.pf.querySelector('button').focus(); return; }
    if(!t||!t.frame)return;
    try{
      t.frame.focus();
      var w=win(t), e=t.spot;
      if(w)w.focus();
      if((many()||giving||keys)&&e&&e.ownerDocument===w.document&&e.isConnected&&w.document.activeElement===w.document.body)e.focus({preventScroll:true});
    }catch(x){}
    home=null;
  }
  /* ── 지금 칸 정하기(판단 47) — 보이는 칸을 누르거나 Tab 으로 들어가면 그 칸이다. 배치도 포커스도 안 건드린다. 화면이 스스로 잡은 포커스는 지금 칸으로
     돌려놓는다 — 안 그러면 쓰던 글이 옆 세션에 들어간다. 안 보이는 칸도 스스로 잡는다(가린 iframe 안의 focus() 도 먹는다) — 한 칸 보기에서도 돌려놓는다.
     home — 포커스가 셸에서 칸으로 넘어갈 때 셸에서 쥐고 있던 원소(상태 표시줄의 판, 칸 줄의 탭). 셸에서 빼앗은 것이면 거기로 돌려준다.
     tabAt — 사람이 Tab 을 누른 때. 지금 칸이나 셸 안에서 포커스가 옮겨졌으면 그 Tab 은 쓰인 것이라 지운다. keyed — 사람이 마지막으로 만진 것이 자판이다 ── */
  var TAB_MS=300, tabAt=0, keyed=false, giving=false, home=null;
  function hands(w){
    w.addEventListener('keydown', function(e){ keyed=true; if(e.key==='Tab')tabAt=Date.now(); }, true);
    ['pointermove', 'pointerdown'].forEach(function(n){ w.addEventListener(n, function(){ keyed=false; }, true); });
  }
  /* 포커스가 이 창을 떠날 때 쥐고 있던 원소를 준다 — 다른 문서가 가져가면 원소의 `focusout` 과 창의 `blur` 가 한 자리에서 잇달아 온다. 이 문서 안에서
     놓은 것이면 `blur` 가 안 온다. gone — 앱 창째 떠났다: 그 사이 뒤 칸이 잡으면 이 창에 `focusout` 없는 `blur` 가 한 번 더 오는데, 그것이 떠날 때 적어 둔
     자리를 지우지 못하게 한다 */
  function leaves(w, fn){
    var lost=null, gone=false;
    w.addEventListener('focus', function(){ gone=false; });
    w.addEventListener('focusout', function(e){ lost=e.target; setTimeout(function(){ lost=null; }, 0); });
    w.addEventListener('blur', function(){ if(!gone||lost)fn(lost); gone=!document.hasFocus(); settled(); });
  }
  function byTab(){ return Date.now()-tabAt<TAB_MS; }
  function pick(t){ if(t.id!==frontId&&isv(t))show(t.id, 'none'); }
  function giveBack(w){
    var a=w.document.activeElement, h=home;
    if(giving)return;                 /* 포커스를 놓자마자 다시 잡는 화면과 주고받기를 되풀이하지 않는다 */
    giving=true;
    try{
      if(a&&a!==w.document.body)a.blur();
      if(h&&h.isConnected&&h.checkVisibility())h.focus({preventScroll:true});else focusSlot(tabById(frontId));
    }finally{ giving=false; }
  }
  function entered(t, w){
    if(t.id===frontId)tabAt=0;
    else if(isv(t)&&byTab())pick(t);
    else giveBack(w);
  }
  /* 원소 없이 창만 포커스를 받은 칸 — 창의 `focus` 가 도는 동안에는 브라우저가 포커스를 되옮기지 못한다(2026-12-09 실측). 화면이 부른 `window.focus()` 는 그
     스크립트가 끝나는 자리(microtask)에서 바로 돌려놓는다: 시계로 미루면 그새 친 글자가 옆 칸의 단축키가 된다(18ms 늦은 실측). 나머지는 한 박자 뒤에 본다.
     칸 안의 iframe(코드 화면의 HTML 미리보기, 출처가 다르다)을 누른 것도 여기서 안다: 그 누름은 칸 문서에 아무 사건도 안 준다. 자판을 치던 중이면 사람이
     누른 것이 아니라 그 화면이 스스로 잡은 것이다 — 누르려면 먼저 마우스를 움직인다 */
  function weigh(t){
    var w=win(t), a;
    if(t.id===frontId||!w||!w.document.hasFocus())return;
    a=w.document.activeElement;
    if(isv(t)&&(byTab()||(a&&a.tagName==='IFRAME'&&!keyed)))pick(t);else giveBack(w);
  }
  function settled(){ setTimeout(function(){ tabs.forEach(weigh); }, 0); }
  /* ── 배치 바꾸기 — 이 길 하나다. 보임이 달라진 칸에만 일을 한다: 떠나는 칸은 가려졌다고 알리고 본 때를 적고(한 번에 떠난 칸은 같은 값, 판단 77),
     오는 칸은 쉬고 있었으면 깨우고 보인다고 알린다. 묶음 목록을 바로잡고(gTidy) 탭 차례를 그 차례로 세운 뒤(불변식 1 — 기록에서 읽은 묶음의 칸이
     떨어져 있었으면 모은다) 지금 묶음에서 L 을 짓는다(설계 3.3). 그리기·적기는 부른 쪽이 한다 ── */
  function arrange(){
    var was=tabs.filter(isv);
    gCommit(gTidy(tabs, G));
    if(pickAt&&pickGi()<0){ var bk=tabById(pickAt.prev)||tabs[0]; pickAt=null; dropPick(); frontId=bk?bk.id:null; }   /* 빈 칸이 선 묶음이 없어졌다 — 그만둔 것 */
    GV=G;
    if(pickAt){                                     /* 빈 칸은 G 에 없다 — 그 묶음 at 자리에 '~pick' 을 끼운 그림용 목록(설계 3.3) */
      var pi=pickGi(), pg=G[pi];
      GV=G.slice();
      GV[pi]={id:pg.id, ids:pg.ids.slice(), away:pg.away, cur:'~pick'};
      GV[pi].ids.splice(Math.min(pickAt.at, pg.ids.length), 0, '~pick');
    }
    if(anyMulti()!==multiWas){ multiWas=anyMulti(); fold(folded()); }          /* 폭을 재기 전이다 — 레일이 접히면 칸 자리가 넓어진다(판단 75) */
    var saw=0;
    /* 빈 칸은 지금 칸이라 늘 서고 좁을 때 셈에 든다(판단 114·116) — L.vis 가 그 자리에 '~pick' 을 들어 seat·plates·front() 의 폭과 테두리에 든다.
       */
    L=gLay(pickAt?tabs.concat([{id:'~pick', seen:clock}]):tabs, GV, frontId, L, slots.clientWidth);
    was.forEach(function(t){ if(!isv(t)){ t.saw=saw||(saw=++clock); t.mark=turnMark(t); turn(t); t.pen=losing(t); } });
    tabs.forEach(function(t){
      if(!isv(t)||was.indexOf(t)>=0)return;
      if(talkNo(t)){ t.mark=null; t.why=''; t.news=false; }       /* 대화 칸은 돌아오면 알약만 걷힌다 — 「다시 받기」 줄은 대화 아닌 칸의 것(판단 38·92) */
      if(t.rest)wake(t);
      if(!synced)t.late=true;
      turn(t);
    });
  }
  /* 묶음 목록을 바꾼다 — G 를 받고 탭 차례를 G 차례로 다시 세운다(G 에 없는 탭은 제자리). 그다음 arrange 를 부르는 것은 부른 쪽이다 */
  function gCommit(next){
    var flat=[];
    G=next;
    G.forEach(function(g){ flat=flat.concat(g.ids); });
    var q=flat.map(tabById).filter(Boolean);
    tabs=tabs.map(function(t){ return flat.indexOf(t.id)>=0?q.shift():t; });
  }
  /* 낱탭 하나를 묶음 i(없으면 지금 묶음) 끝에 붙인다 — 칸 수 올리기의 한 걸음. D.count 와 빈 칸 목록 누름(choose)이 이 함수 하나를 쓴다(C10). 지금 칸은 그대로다 */
  function pickCommit(id, i){
    if(typeof i!=='number')i=gAt(G, frontId);
    if(i>=0)gCommit(gAttach(G, id, i));
  }
  /* 새 칸을 부르기 전의 {id: 부른 칸, front, G} — 내려받기라 셸이 그 칸을 스스로 닫을 때 돌아갈 자리(stay). 그 칸에 문서가 서거나 사람이 배치를 바꾸면 버린다.
     보이는 칸 사이에서 지금 칸만 옮기는 것은 배치가 아니라 남긴다 */
  var undo=null;
  /* 지금 묶음의 칸 수 — 스크립트 손잡이(설계 5.4·10절 물음 3, 계획 0절 3항). 내리기는 gShrink, 올리기는 빈 칸을 세우고 목록 첫 항목을 고른 것과 같다:
     붙일 낱탭(gCands) 첫 항목을 모자란 수만큼 pickCommit 으로 붙인다. 스크립트라 지금 칸·포커스는 옮기지 않고 알림도 없다. 사람의 길은 count */
  D.count=function(n){
    if(pickAt)stopPick(false);
    var lf=frontId, i=gAt(G, lf), g=G[i];             /* 앞 칸의 묶음 — 앞 칸이 남는다 */
    if(!g||n===g.ids.length||!(n>=1&&n<=Math.min(MAX, tabs.length)))return;
    undo=null;
    if(n<g.ids.length)gCommit(gShrink(tabs, G, i, n, lf));
    else for(var k=g.ids.length;k<n;k++){
      var c=gCands(tabs, G, gAt(G, lf), lf)[0];
      if(c===undefined)break;
      pickCommit(c);
    }
    arrange();hintSplit();
    draw();reveal(tabById(lf));save();cap();
  };
  function hintSplit(){ if(L.vis.length>1&&once(TAUGHT2))lesson={split:true}; }          /* 처음 묶음이 설 때 안내(판단 81) — 좁아서 한 칸만 서면 테두리가 없다 */
  function eul(n){ return n+('2459'.indexOf(String(n).slice(-1))>=0?'를':'을'); }       /* 묶음 1을 · 묶음 2를 */
  function eun(n){ return n+('2459'.indexOf(String(n).slice(-1))>=0?'는':'은'); }       /* 묶음 1은 · 묶음 2는 */
  /* ── 한 자리 옮기기(판단 73·94·104·105·106·108, 설계 5.3·6.4·19.2, 시제품 moveTab) — 묶음 안이면 이웃 칸과 자리 바꿈, 묶음 끝을 넘으면 뗀다. 낱탭이
     자리 있는 묶음에 닿으면 붙고 찬 묶음 앞에서는 멈춘다. 낱탭끼리는 자리만 바꾼다. 옮긴 탭이 지금 칸이다(그 묶음이 선다) — 떼었으면 보던 묶음이 남는다.
     via: 'arrow'(탭 줄 Shift+←·→) · 'page'(Ctrl+Shift+PageUp·PageDown). 포커스는 탭 줄에서 눌렀거나 떼었으면 옮긴 탭, 아니면 그 자리 그대로 ── */
  function moveTab(t, d, via){
    if(!t)return;
    var a=document.activeElement, held=!!(a&&a.closest&&a.closest('#desk-strip'));
    if(pickAt)stopPick(false);                   /* 다른 탭을 옮기면 빈 칸 고르기를 먼저 그만둔다(빈 칸 탭 자신은 부르는 쪽의 알림) */
    var i=gAt(G, t.id);
    if(i<0)return;
    used('desk:move');
    var gn=gNum(G, i), own=G[i].id, on=(G[gAt(G, frontId)]||{}).id, r=gMove(G, t.id, d, MAX);
    var back=via==='arrow'?(d<0?'Shift+→':'Shift+←'):(d<0?'Ctrl+Shift+PageDown':'Ctrl+Shift+PageUp'), bold, sub='되돌리기: '+back, anchor=t.el;
    if(r.what==='swap')bold='묶음 '+gn+' 안에서 '+(d<0?'왼쪽':'오른쪽')+'으로';
    else if(r.what==='detach')bold='「'+shortOf(t)+'」 묶음 '+gn+'에서 뗌 — '+(G[i].ids.length===2?'묶음이 풀려 둘 다 낱탭':'낱탭');   /* 2칸 묶음이면 남은 칸도 낱탭이다 */
    else if(r.what==='attach')bold='「'+shortOf(t)+'」 묶음 '+gNum(r.G, r.i)+'에 붙임 ('+r.G[r.i].ids.length+'칸)';
    else if(r.what==='loose'){ bold='자리만 바꿨다 — 낱탭끼리는 붙지 않는다'; sub='나란히 보려면 탭 메뉴 「… 옆에 붙여 나란히 보기」'; }
    else if(r.what==='full'){ bold='묶음 '+eun(gNum(G, r.i))+' '+MAX+'칸이 찼다 — 넘어가지 않는다'; sub='붙이려면 그 묶음에서 한 칸을 먼저 뗀다(탭 메뉴 「묶음에서 떼기」)'; anchor=grpBox[G[r.i].id]; }
    else { bold=d<0?'맨 앞이다':'맨 끝이다'; sub=''; }
    if(r.what!=='full'&&r.what!=='edge'){
      undo=null;
      gCommit(r.G);
      if(r.what==='detach'){
        /* 뗐다 — 보던 묶음이 남는다(판단 108). 뗀 탭이 지금 칸이었거나 다른 묶음을 보던 중이면 남은 칸 가운데 누른 때가 가장 최근인 칸이 선다 */
        var rest=latest(tabs, function(x){ return G[r.i].ids.indexOf(x.id)>=0; });
        if((frontId===t.id||on!==own)&&rest)show(rest.id, 'none');
        else{ arrange();draw();save();cap(); }
      }
      else if(frontId!==t.id)show(t.id, 'none');
      else{ G[gAt(G, t.id)].cur=t.id; arrange();draw();reveal(t);save();cap(); }
      if(r.what==='attach'){ hintSplit(); draw(); }      /* 처음 묶음이 생기면 안내(판단 81) */
    }
    if(r.what==='full')flashBox(r.i);else if(r.what!=='edge')flash(t);
    if(via==='arrow'||held||r.what==='detach')rove(t);
    note(anchor, bold, sub);
  }
  /* ── 칸 수 — 사람의 길(손잡이·탭 줄 1·2·3·메뉴, 판단 72·103·113·114, 설계 5.4). 내리기는 gShrink 와 옮김 알림, 올리기는 빈 칸 고르기.
     붙일 낱탭이 없거나 좁아서 이미 그 수면 알림만(19.2). via — 누른 길(작업 8 의 메뉴가 '메뉴' 로 부른다) ── */
  function count(n, via){
    if(pickAt)stopPick(false);
    var lf=frontId, i=gAt(G, lf), g=G[i], t=tabById(lf);      /* 앞 칸의 묶음, 알림도 그 탭 밑 */
    if(!g||!t||!(n>=1&&n<=MAX))return;
    var m=g.ids.length;
    if(n===m){
      if(L.vis.length<m)note(t.el, '이미 '+m+'칸이다 — 좁아서 '+L.vis.length+'칸만 선다', '창을 넓히거나 메뉴를 접으면 '+m+'칸이 다 선다');
      return;
    }
    if(n>m){
      if(!gCands(tabs, G, i, lf).length){ note(t.el, '붙일 낱탭이 없다', '메뉴나 링크로 화면을 열면 낱탭으로 선다'); return; }
      startPick(i, n-m, frontId);
      return;
    }
    var gn=gNum(G, i), was=g.ids.slice();
    undo=null;
    gCommit(gShrink(tabs, G, i, n, lf));
    var out=was.filter(function(id){ return G[gAt(G, lf)].ids.indexOf(id)<0; }).map(tabById);
    arrange();hintSplit();
    draw();reveal(t);save();cap();
    note(t.el, n<2?'묶음 '+eul(gn)+' 풀었다 — 낱탭 '+(out.length+1)+'개':'묶음 '+eul(gn)+' '+n+'칸으로 — '+out.map(shortOf).join('·')+' 은 오른쪽 낱탭',
         '다시 늘리면 빈 칸 목록 맨 위에 선다');
  }
  /* ── 빈 칸 고르기(판단 103·113·116, 설계 3.3·5.4) — 빈 칸은 G 에 없고 pickAt 하나로 산다: {g: 묶음 id, at: 묶음 안 자리, left: 더 고를 수, prev: 고르기 전
     지금 칸}. 서 있는 동안 지금 칸은 '~pick' 이고(탭 줄 상자 안 「빈 칸 — 고르는 중」 탭과 칸 자리의 .dpick 판), 기록에는 prev 를 적는다(다시 읽으면 그만둔 것).
     prev 는 이어 고르는 빈 칸에서도 처음 것 그대로다(C8 — 목록의 「지금 칸이 대화면 대화부터」는 고르기 전 칸) ── */
  var PICK={id:'~pick', el:null}, pickEl=null, pickBox=null;
  function nowTab(){ return pickAt?PICK:tabById(frontId); }        /* 지금 칸 자리 — 빈 칸이면 그 탭 표지 */
  function pickGi(){ for(var i=0;pickAt&&i<G.length;i++)if(G[i].id===pickAt.g)return i; return -1; }
  function pickTab(){
    if(pickEl)return pickEl;
    var e=document.createElement('div'), nm=document.createElement('span'), x=document.createElement('button');
    e.className='dtab pick';e.setAttribute('role','tab');e.setAttribute('data-id','~pick');e.setAttribute('aria-controls','desk-pick');
    nm.className='nm';nm.textContent='빈 칸 — 고르는 중';
    x.type='button';x.className='x';x.tabIndex=-1;x.title='고르기 그만두기 (Esc)';x.setAttribute('aria-label','빈 칸 고르기 그만두기');x.appendChild(mkIcon('close'));
    e.appendChild(nm);e.appendChild(x);
    return PICK.el=pickEl=e;
  }
  /* 칸 자리의 판(시제품 mountPick) — 머리, 몇째 칸인지, 붙일 낱탭 목록(gCands 차례, 「방금 뺀 칸」, 알약), 「그만두기」 */
  function mkPick(){
    if(pickBox)pickBox.remove();
    var i=pickGi(), g=G[i], c=gCands(tabs, G, i, pickAt.prev);
    var e=pickBox=document.createElement('div'), h=document.createElement('h2'), p=document.createElement('p'), acts=document.createElement('div');
    e.className='dpick';e.id='desk-pick';e.setAttribute('role','tabpanel');e.setAttribute('aria-label','빈 칸 — 붙일 화면 고르기');
    h.id='desk-pick-h';h.textContent=c.length?'이 칸에 둘 화면을 고른다':'붙일 낱탭이 없다';
    p.textContent=c.length?'묶음의 '+(pickAt.at+1)+'번째 칸이다. 열려 있는 낱탭에서 고른다 — 다른 묶음의 칸은 빼 오지 않는다.':'메뉴나 링크로 화면을 열면 낱탭으로 선다.';
    /* 누른 수만큼 고를 낱탭이 없다(받는 사람 시험 — 3 을 눌렀는데 말없이 2칸) — 몇 칸까지 서는지 판이 먼저 말한다. 모자란 자리는 고른 뒤 알림이 다시 말한다(설계 5.4) */
    if(c.length&&c.length<pickAt.left)p.textContent+=' 붙일 낱탭이 '+c.length+'개뿐이라 '+(g.ids.length+c.length)+'칸까지만 선다.';
    e.appendChild(h);e.appendChild(p);
    if(c.length){
      var ul=document.createElement('ul');
      ul.setAttribute('aria-labelledby', h.id);
      c.forEach(function(id){
        var t=tabById(id), li=document.createElement('li'), b=document.createElement('button'), nm=document.createElement('span'), st=stateOf(t);
        b.type='button';b.setAttribute('data-id', id);
        nm.className='nm';nm.textContent=t.name;
        b.appendChild(mkIcon(t.icon));b.appendChild(nm);
        if(st)b.appendChild(mkState(st));
        if(g.away.indexOf(id)>=0){ var k=document.createElement('span'); k.className='k'; k.textContent='방금 뺀 칸'; b.appendChild(k); }
        b.addEventListener('click', function(){ choose(id); });
        li.appendChild(b);ul.appendChild(li);
      });
      ul.addEventListener('keydown', function(x){            /* ↑·↓·Home·End — 끝에서 멈춘다. Enter·Space 는 단추 누름 */
        var bs=[].slice.call(ul.querySelectorAll('button')), at=bs.indexOf(document.activeElement), to={ArrowDown:at+1, ArrowUp:at-1, Home:0, End:bs.length-1}[x.key];
        if(to===undefined||x.altKey||x.ctrlKey||x.metaKey||x.shiftKey)return;
        x.preventDefault();bs[Math.max(0, Math.min(bs.length-1, to))].focus();
      });
      e.appendChild(ul);
    }
    acts.className='acts';acts.appendChild(mkBtn('그만두기 (Esc)', 'ghost', function(){ stopPick(true); }));
    e.appendChild(acts);
    e.addEventListener('keydown', function(x){ if(x.key==='Escape'&&!x.defaultPrevented){ x.preventDefault(); x.stopPropagation(); stopPick(true); } });
    slots.insertBefore(e, rim);
  }
  function dropPick(){
    if(pickBox){ pickBox.remove(); pickBox=null; }
    if(pickEl&&pickEl.parentNode)pickEl.parentNode.removeChild(pickEl);
  }
  function focusPick(){
    var b=pickBox&&(pickBox.querySelector('li button')||pickBox.querySelector('.acts button'));
    if(b)b.focus({preventScroll:true});
  }
  /* 묶음 i 의 오른쪽 끝에 빈 칸을 세운다 — left 는 더 고를 수(1 → 3 이면 2, 한 칸씩 두 번), prev 는 고르기 전 지금 칸 */
  function startPick(i, left, prev){
    pickAt={g:G[i].id, at:G[i].ids.length, left:left, prev:prev};
    frontId='~pick';undo=null;
    arrange();mkPick();
    draw();reveal(PICK);save();focusPick();
  }
  /* 그만두기(Esc·단추·빈 칸 탭 닫기·Delete·다른 묶음으로 가기·링크 열기) — 칸 수가 돌아가고 고르기 전 칸이 지금 칸. focus 면 그 칸으로 포커스 */
  function stopPick(focus){
    if(!pickAt)return;
    var t=tabById(pickAt.prev)||tabs[0];
    pickAt=null;dropPick();
    if(t){ frontId=t.id; var g=G[gAt(G, t.id)]; if(g)g.cur=t.id; }
    arrange();draw();save();
    if(focus&&t){ reveal(t); focusSlot(t); }
  }
  /* 목록에서 골랐다(Enter·누름, 메뉴 「— 빈 칸에」) — 그 탭이 그 칸이 되고 지금 칸이다. 더 고를 수가 남았고 붙일 낱탭이 있으면 다음 빈 칸, 아니면 옮김 알림 */
  function choose(id){
    var p=pickAt, i=pickGi(), t=tabById(id);
    if(!p||i<0||!t)return;
    pickCommit(id, i);
    var k=pickGi(), g=G[k];
    frontId=id;t.seen=++clock;g.cur=id;
    pickAt=null;dropPick();
    if(p.left>1&&g.ids.length<MAX&&gCands(tabs, G, k, p.prev).length){ startPick(k, p.left-1, p.prev); return; }
    undo=null;
    arrange();hintSplit();navMark('go');
    draw();reveal(t);sync();save();cap();
    flash(t);
    /* 더 고를 수가 남았는데 붙일 낱탭이 없어 빈 칸을 더 세우지 않았다 — 「붙일 낱탭이 없다」 알림(설계 5.4·19.2)을 붙임 알림에 잇는다 */
    var lack=p.left>1&&g.ids.length<MAX;
    note(t.el, '「'+shortOf(t)+'」 묶음 '+gNum(G, gAt(G, id))+'에 붙임 ('+g.ids.length+'칸)'+(lack?' — 붙일 낱탭이 더 없다':''),
         lack?'메뉴나 링크로 화면을 열면 낱탭으로 선다':'떼기: 탭 메뉴 「묶음에서 떼기」');
    focusSlot(t);
  }
  /* ── 탭 메뉴(판단 102·108·113·115, 설계 6.3, 시제품 menuItems) — 셸 문서의 덮개 하나(#desk-menu). 여는 길은 탭 오른쪽 클릭, 상자 번호 칩 누름, 탭 줄
     Shift+F10·메뉴 키. 항목 오른쪽 글쇠는 탭 줄에서 같은 일을 하는 키다. 떠 있는 동안 셸 키를 안 쓴다(blocked 가 menuEl 을 본다) — 닫으면 menuEl 을 비우고
     떼어 낸다. 「찼다」는 실제 칸만 센다(빈 칸은 칸이 아니다, 판단 113). 묶음은 id 로 잡는다 — 메뉴가 떠 있는 동안 G 가 새 값이 될 수 있다 ── */
  function menuItems(id){
    var out=[], t=tabById(id);
    if(id==='~pick'){ out.push({head:'빈 칸 — 붙일 화면 고르는 중'}); out.push({label:'그만두기', key:'Esc', run:function(){ stopPick(true); }}); return out; }
    var gi=gAt(G, id), g=G[gi];
    if(!t||!g)return out;
    var k=g.ids.length, at=g.ids.indexOf(id), ci=pickAt?pickGi():gAt(G, frontId), gap=!!pickAt&&pickAt.g===g.id, pre=pickAt?pickAt.prev:frontId;
    var nm='「'+t.name+'」', loose=gCands(tabs, G, gi, pre).length>0;
    function rise(){ var j=gAt(G, id); if(j>=0&&j!==(pickAt?pickGi():gAt(G, frontId)))show(G[j].cur, 'none'); }      /* 다른 묶음이면 그 묶음을 먼저 세운다(그 묶음의 cur) */
    if(GV[gi].ids.length>1){                                   /* 묶음 안 탭(빈 칸만 더한 낱탭도 그 묶음이다) */
      out.push({head:nm});
      out.push({head:'묶음 '+gNum(GV, gi)+' · '+k+'칸'+(gi===ci?' · 지금 보는 묶음':'')+(gap?' · 빈 칸 하나':'')});
      out.push({label:'칸 하나 더 붙이기…', key:k<MAX?'탭 줄 '+(k+1):'', off:k>=MAX?MAX+'칸이 찼다':gap?'빈 칸에서 고르는 중':loose?null:'붙일 낱탭이 없다',
        run:function(){ rise(); var f=G[gAt(G, frontId)]; if(f)count(f.ids.length+1, '메뉴'); }});
      if(k>1){
        out.push({label:shortOf(t)+' 묶음에서 떼기', key:at===k-1?'탭 줄 Shift+→':at===0?'탭 줄 Shift+←':'', stay:true, run:function(){ unjoin(id); }});
        out.push({label:'묶음 풀기 — 낱탭 '+k+'개로', key:'탭 줄 1', run:function(){ rise(); count(1, '메뉴'); }});
      }
    }else{
      out.push({head:nm+' · 낱탭'});
      if(gi===ci)out.push({label:'나란히 볼 화면 고르기…', key:'탭 줄 2', off:loose?null:'붙일 낱탭이 없다', run:function(){ count(2, '메뉴'); }});
      else if(ci>=0&&GV[ci].ids.length<2){ var cg=G[ci].id; out.push({label:shortOf(tabById(frontId))+' 옆에 붙여 나란히 보기', key:'', run:function(){ join(id, cg); }}); }
      GV.forEach(function(h, hi){
        if(h.ids.length<2)return;
        var hg=!!pickAt&&pickAt.g===h.id, hid=h.id;
        out.push({label:'묶음 '+gNum(GV, hi)+'에 붙이기'+(hg?' — 빈 칸에':hi===ci?' — 지금 보는 묶음':''), key:'',
          off:!hg&&G[hi].ids.length>=MAX?MAX+'칸이 찼다 — 먼저 한 칸을 뗀다':null, run:function(){ join(id, hid); }});
      });
    }
    /* 창으로 떼기·한꺼번에 닫기(이슈 #20297 설계 3.2·3.2a) — 마지막 한 칸은 닫지 않으므로(close·shut) 칸이 하나면 떼기도 흐린다.
       「따로 창 모두 닫기」는 흐린 채 서고, 메뉴를 열 때 채널로 물어 답한 따로 창이 있으면 openMenu 가 흐림을 걷는다 */
    var one=tabs.length<2, ti=tabs.indexOf(t);
    out.push('-');
    out.push({label:'창으로 떼기', key:'', off:one?'칸이 하나뿐이다 — 머리의 따로 열기를 쓴다':null, run:function(){ detach(id); }});
    out.push({label:'닫기', key:'Delete', run:function(){ shut(id); }});
    out.push({label:'다른 칸 모두 닫기', key:'', off:one?'다른 칸이 없다':null, run:function(){ closeMany(id, 'others'); }});
    out.push({label:'오른쪽 칸 모두 닫기', key:'', off:ti>=tabs.length-1?'오른쪽에 칸이 없다':null, run:function(){ closeMany(id, 'right'); }});
    if(k>1)out.push({label:'이 묶음 닫기', key:'', run:function(){ closeMany(id, 'group'); }});
    out.push('-');
    out.push({label:'따로 창 모두 닫기', key:'', off:'열린 따로 창이 없다', pops:true, run:closePops});
    return out;
  }
  /* 메뉴 「창으로 떼기」(설계 3.2) — 그 칸의 지금 주소를 따로 창(`chrome=0`)으로 띄우고, 떴으면 칸을 닫는다(묶음 안이면 묶음에서 빠진다).
     쓰던 글이 있으면 먼저 묻는다 — 「떼기」 누름이 사용자 활성이라 그 안에서 창을 띄운다. 막혔으면 칸을 두고 알린다 */
  function detach(id){
    var t=tabById(id);
    if(!t||tabs.length<2)return;
    function go(){
      var WP2=window.wdPopout, r=null, path=pathOf(t.url);
      if(WP2){
        var X=WP2.pure, size=document.body.getAttribute('data-popout-size')||'mid';
        r=WP2.open(X.popHref(base()+t.url), X.name(path, popKey(t.url, menu)), X.sizeFor(path, size));
      }
      /* 칸은 따로 창이 이 칸 주소를 들게 됐을 때만 닫는다 — 같은 이름 창(화면 열쇠가 같은 다른 화면)에 쓰던 글이 있으면 옮기지 않으므로(`kept`) 칸을 둔다 */
      if(r&&r.how!=='kept'){ if(tabById(id))close(id); }
      else if(r)note(t.el, '같은 화면의 따로 창에 쓰던 글이 있어 떼지 않았다', '');
      else note(t.el, '창을 띄우지 못했다 — 브라우저가 팝업을 막았다', '');
    }
    if(losing(t))ask(go, null, {q:'쓰던 글이 있는 칸이다 — 창으로 떼면 그 글은 따로 창으로 옮겨지지 않는다', yes:'떼기', no:'떼지 않기'});
    else go();
  }
  /* 메뉴 「다른 칸 모두 닫기」·「오른쪽 칸 모두 닫기」·「이 묶음 닫기」(설계 3.2a) — 쓰던 글이 있는 칸은 묻지 않고 건너뛰고, 남은 이 탭을 세운다 */
  function closeMany(id, which){
    var busy=tabs.filter(function(x){ return losing(x); }).map(function(x){ return x.id; });
    var r=bulkPick(tabs, G, id, which, busy), n=0;
    r.ids.forEach(function(x){ if(tabById(x)&&tabs.length>1){ close(x); n++; } });
    var t=tabById(id);
    if(t&&r.ids.indexOf(id)<0)show(id, 'none');
    note(t&&t.el, n+'칸 닫음'+(r.kept?' — 쓰던 글이 있는 '+r.kept+'칸은 남겼다':''), '');
  }
  /* 메뉴 「따로 창 모두 닫기」(설계 3.2a) — 채널로 `close-all` 을 보내고 POPS_MS 동안 따로 창 답(닫음·남음)을 센다 */
  function closePops(){
    if(!deskCh)return;
    var n=0, kept=0, stuck=0;          /* stuck — 스크립트가 열지 않아 닫지 못한 창(why 'blocked', 링크로 뜬 탭) */
    popWait=function(m){ if(m.type==='pop-closed')n++; else if(m.type==='pop-kept'){ if(m.why==='blocked')stuck++; else kept++; } };
    deskCh.postMessage({type:'close-all', base:base()});
    setTimeout(function(){
      popWait=null;
      var t=tabById(frontId), more=[];
      if(kept)more.push('쓰던 글이 있는 '+kept+'개는 남겼다');
      if(stuck)more.push('닫을 수 없는 창 '+stuck+'개는 남았다');
      note(t&&t.el, '따로 창 '+n+'개 닫음'+(more.length?' — '+more.join(' · '):''), '');
    }, POPS_MS);
  }
  /* 메뉴 「묶음에서 떼기」(판단 102·108) — 묶음 바로 오른쪽 낱탭. 보던 묶음이 남는다: 뗀 탭이 지금 칸이었으면 남은 칸 가운데 최근에 누른 칸이 선다 */
  function unjoin(id){
    if(pickAt)stopPick(false);
    var t=tabById(id), i=gAt(G, id);
    if(!t||i<0||G[i].ids.length<2)return;
    var gn=gNum(G, i), own=G[i].id, was=G[i].cur===id, two=G[i].ids.length===2;
    undo=null;
    gCommit(gDetach(G, id));
    var g=G.filter(function(x){ return x.id===own; })[0], rest=g&&latest(tabs, function(x){ return g.ids.indexOf(x.id)>=0; });
    if(g&&rest&&was)g.cur=rest.id;
    if(frontId===id&&rest)show(rest.id, 'none');
    else{ arrange();draw();save();cap(); }
    flash(t);
    note(t.el, '「'+shortOf(t)+'」 묶음 '+gn+'에서 뗌 — '+(two?'묶음이 풀려 둘 다 낱탭':'오른쪽 낱탭'), '다시 붙이기: 그 탭 메뉴 「묶음 … 에 붙이기」');   /* 2칸 묶음이면 남은 칸도 낱탭이다 */
  }
  /* 메뉴 「묶음 n에 붙이기」·「… 옆에 붙여 나란히 보기」(판단 102·113) — 상자 오른쪽 끝에 붙고 붙은 묶음이 서며 붙은 탭이 지금 칸이다. 빈 칸이 선 묶음이면
     그 빈 칸을 그 탭으로 채운다(목록에서 고른 것과 같다), 다른 묶음에 붙이면 빈 칸은 그만둔다. 알림 글은 두 항목이 같다(19.2) */
  function join(id, gid){
    if(pickAt&&pickAt.g===gid){ choose(id); return; }
    if(pickAt)stopPick(false);
    var t=tabById(id), hi=-1;
    G.forEach(function(g, i){ if(g.id===gid)hi=i; });
    if(!t||hi<0||G[hi].ids.length>=MAX||G[hi].ids.indexOf(id)>=0)return;
    undo=null;
    gCommit(gAttach(G, id, hi));
    show(id, 'none');
    hintSplit();draw();
    var gi=gAt(G, id);
    flash(t);
    note(t.el, '「'+shortOf(t)+'」 묶음 '+gNum(G, gi)+'에 붙임 ('+G[gi].ids.length+'칸)', '떼기: 탭 메뉴 「묶음에서 떼기」');
  }
  /* 연다 — id 는 탭 id('~pick' 이면 빈 칸 탭), anchor 는 그 탭이나 번호 칩, via 는 'key'·'mouse'. 가려진 탭이면 먼저 보이게 넘긴 뒤 그 탭 밑 왼쪽 맞춤,
     창 끝 8px 안쪽(판단 115). 첫 살아 있는 항목에 포커스 */
  function openMenu(id, anchor, via){
    closeMenu(false);hideNote();
    var t=id==='~pick'?(pickAt?PICK:null):tabById(id), app=strip&&strip.parentNode;
    if(!t||!t.el||!app)return;
    if(anchor===t.el)reveal(t);
    var m=document.createElement('div');
    var popIt=null, popEl=null;
    m.id='desk-menu';m.setAttribute('role','menu');m.setAttribute('aria-label',(id==='~pick'?'빈 칸':shortOf(t))+' 탭 메뉴');
    menuItems(id).forEach(function(it){
      var x;
      if(it==='-'){ x=document.createElement('div'); x.className='sep'; x.setAttribute('role','separator'); m.appendChild(x); return; }
      if(it.head){ x=document.createElement('div'); x.className='hd'; x.setAttribute('role','presentation'); x.textContent=it.head; m.appendChild(x); return; }
      var b=document.createElement('div'), tx=document.createElement('span'), lb=document.createElement('span');
      b.className='mi';b.setAttribute('role','menuitem');b.tabIndex=-1;
      tx.className='tx';lb.textContent=it.label;tx.appendChild(lb);
      if(it.off){ var w=document.createElement('span'); w.className='why'; w.textContent=it.off; tx.appendChild(w); b.setAttribute('aria-disabled','true'); }
      b.appendChild(tx);
      if(it.pops){ popIt=it; popEl=b; }
      if(it.key){ var kb=document.createElement('kbd'); kb.className='k'; kb.textContent=it.key; b.appendChild(kb); }
      b.addEventListener('click', function(){
        if(it.off)return;
        closeMenu(false);
        it.run();
        /* 뒤 포커스 — 빈 칸 목록·확인 창이 섰으면 그쪽 것. 키로 열었으면 탭 줄(뗀 탭은 뗀 탭, 판단 108), 마우스면 지금 칸 */
        if(pickAt||askBox.open)return;
        var to=it.stay?tabById(id):tabById(frontId);
        if(via==='key'&&to&&to.el&&to.el.isConnected)rove(to);else if(via!=='key'&&tabById(frontId))focusSlot(tabById(frontId));
      });
      m.appendChild(b);
    });
    m.addEventListener('mousedown', function(e){ e.preventDefault(); });          /* 머리·가름줄을 눌러도 포커스가 메뉴를 안 떠난다 */
    m.addEventListener('contextmenu', function(e){ e.preventDefault(); });        /* 메뉴 키가 늦게 낸 사건 — 브라우저 메뉴를 막는다 */
    m.addEventListener('focusout', function(e){ if(menuEl===m&&!(e.relatedTarget&&m.contains(e.relatedTarget)))closeMenu(false); });   /* 칸·다른 창으로 포커스가 가면 닫는다 */
    m.addEventListener('keydown', function(e){
      var its=[].slice.call(m.querySelectorAll('[role=menuitem]')), i=its.indexOf(document.activeElement), k=e.key;
      var to={ArrowDown:i+1, ArrowUp:i-1, Home:0, End:its.length-1}[k];
      e.stopPropagation();                         /* 셸 문서의 다른 손잡이가 안 돈다 — 셸 키(shellKeys, capture)는 menuEl 을 보고 먼저 비킨다 */
      if(e.isComposing)return;
      if(to!==undefined&&!e.altKey&&!e.ctrlKey&&!e.metaKey){ e.preventDefault(); its[(to+its.length)%its.length].focus(); return; }   /* 돈다 */
      if(k==='Escape'||(k==='F10'&&e.shiftKey)||k==='ContextMenu'||k==='Tab'){ e.preventDefault(); closeMenu(true); return; }
      if((k==='Enter'||k===' ')&&!e.altKey&&!e.ctrlKey&&!e.metaKey){ e.preventDefault(); if(i>=0)its[i].click(); }
    });
    m._id=id;m._back=via==='key'?t:null;m._chip=anchor&&anchor.classList.contains('gchip')?anchor:null;
    app.appendChild(m);
    var ar=anchor.getBoundingClientRect(), hr=app.getBoundingClientRect();
    m.style.left=Math.max(8, Math.min(ar.left-hr.left, app.clientWidth-m.offsetWidth-8))+'px';
    m.style.top=Math.round(ar.bottom-hr.top+4)+'px';
    menuEl=m;
    var first=[].slice.call(m.querySelectorAll('[role=menuitem]')).filter(function(x){ return x.getAttribute('aria-disabled')!=='true'; })[0];
    if(first)first.focus({preventScroll:true});
    /* 「따로 창 모두 닫기」 — 열린 따로 창이 하나라도 답하면(pop-here) 흐림과 까닭을 걷는다 */
    if(popIt&&deskCh){
      popWait=function(x){
        if(x.type!=='pop-here'||menuEl!==m||!popIt.off)return;
        popIt.off=null;popEl.removeAttribute('aria-disabled');
        var y=popEl.querySelector('.why');
        if(y)y.remove();
      };
      deskCh.postMessage({type:'pop-ask', base:base()});
    }
  }
  /* 닫는다 — back 이면 키로 연 메뉴는 그 탭으로, 마우스로 연 메뉴는 지금 칸으로 포커스를 돌려준다 */
  function closeMenu(back){
    if(!menuEl)return;
    var m=menuEl;
    menuEl=null;m.remove();
    if(!back)return;
    if(m._back&&m._back.el&&m._back.el.isConnected)rove(m._back);
    else focusSlot(nowTab());
  }
  /* ── 옮김 알림(판단 106, 설계 6.4·19.2) — #desk-slots 덮개 층의 .dnote 하나. 앵커 바로 밑·왼쪽 맞춤·창 끝에서 안쪽. 4초, 또는 다음 키(조합 키만 누른 것은
     빼고)·누름에 걷힌다. 읽어 주기는 셸의 role=status 한 곳 ── */
  var noteEl=null, noteT=0, liveEl=null, speakT=0;
  function hideNote(){ clearTimeout(noteT); if(noteEl){ noteEl.remove(); noteEl=null; } }
  function unnote(e){ if(noteEl&&!(e.type==='keydown'&&/^(Control|Shift|Alt|Meta)$/.test(e.key)))hideNote(); }
  function speak(x){ if(!liveEl)return; clearTimeout(speakT); liveEl.textContent=''; speakT=setTimeout(function(){ liveEl.textContent=x; }, 30); }      /* 같은 글이어도 다시 읽게 비웠다 쓴다 — 30ms 안의 앞 글은 지운다(뒤 글을 덮지 않게) */
  function note(anchor, bold, sub){
    hideNote();
    speak(bold+(sub?' — '+sub:''));
    var n=noteEl=document.createElement('div'), b=document.createElement('b');
    n.className='dnote';n.setAttribute('aria-hidden','true');
    b.textContent=bold;n.appendChild(b);
    if(sub){ var s=document.createElement('span'); s.textContent=sub; n.appendChild(s); }
    slots.appendChild(n);
    var a=anchor&&anchor.isConnected?anchor:strip, ar=a.getBoundingClientRect(), sr=slots.getBoundingClientRect();
    n.style.left=Math.max(8, Math.min(ar.left-sr.left, slots.clientWidth-n.offsetWidth-8))+'px';
    n.style.top=Math.round(ar.bottom-sr.top+4)+'px';
    noteT=setTimeout(hideNote, NOTE_MS);
  }
  /* 네 낱말은 지금 묶음의 것(판단 99), groups 는 탭 차례의 묶음 — vis 는 그 묶음이 섰을 때 보이는 칸(지금 묶음이면 지금 보이는 칸), n 은 2~3칸 묶음 번호(낱탭 null).
     빈 칸(판단 116)은 vis·groups[].vis·groups[].ids 에 넣지 않고 pick {group: G 안 1부터 센 자리, at: 묶음 안 자리} 로만 알린다(C11). want 는 빈 칸까지 센다(판단 113) */
  D.layout=function(){
    var on=gAt(GV, frontId), w=slots?slots.clientWidth:0, out;          /* 앞 칸의 묶음이 지금 묶음이다 */
    function real(a){ return a.filter(function(x){ return x!=='~pick'; }); }
    out={want:L.want, vis:real(L.vis), away:L.away.slice(), front:frontId,
      groups:G.map(function(g, i){
        return {ids:g.ids.slice(), want:(GV[i]||g).ids.length, vis:i===on?real(L.vis):gShown(tabs, G, g.cur, w), away:g.away.slice(), cur:g.cur, n:gNum(GV[i]?GV:G, i)||null};
      }),
      pick:pickAt?{group:pickGi()+1, at:pickAt.at}:null};
    return out;
  };
  /* 칸을 부른다(판단 48·68) — 그 탭이 든 묶음이 통째로 서고 그 탭이 지금 칸이다. 지금 묶음 안이면 지금 칸만 옮긴다(한 칸 묶음에서는 앞 칸 바꾸기다).
     via: 'mouse'(포커스는 그 칸 문서로) · 'key'(칸 줄에 남는다) · 'pane'(묶음·칸 키 — 그 칸의 마지막 자리로) · 'link'·'menu'(그 칸 문서로) · 'none' */
  function show(id, via){
    if(id==='~pick'){ if(pickAt)focusPick(); return; }          /* 빈 칸 탭 누름·Enter — 이미 지금 칸이다. 포커스는 목록 */
    if(pickAt)stopPick(false);                                   /* 다른 칸·다른 묶음으로 가면 그만둔다(판단 103·116, 시제품 show) */
    var t=tabById(id);
    if(!t)return;
    var at=!isv(t)&&!t.rest&&!t.loading&&!t.fail&&!document.hidden?performance.now():0;
    if(!isv(t)){ undo=null; if(lesson&&lesson.split)lesson=null; }
    stand(t, via);
    if(at)requestAnimationFrame(function(){ setTimeout(function(){ WP.tell(win(t), pathOf(t.url), 'slot', performance.now()-at, null); }, 0); });
  }
  /* 지금 칸을 t 로 — 떠나는 묶음의 마지막 지금 칸(cur)을 적고 서는 묶음의 cur 는 t 다(판단 69). 안 보이던 칸이 서면 보던 차례에 한 칸을 쌓고, 나란히 보이는
     칸 사이를 옮긴 것과 칸을 닫아 선 것(how 'swap')은 지금 자리를 바꿔 적는다(이슈 #20682) */
  function stand(t, via, how){
    var lf=frontId, was=tabById(frontId), same=was===t, vis=isv(t), o=G[gAt(G, lf)], g=G[gAt(G, t.id)];
    if(o)o.cur=lf;
    if(g)g.cur=t.id;
    frontId=t.id;t.seen=++clock;
    arrange();
    if(!same)teach(was, t, via);
    navMark(how||(vis?'swap':'go'));
    draw();reveal(t);sync();save();cap();
    try{ win(t).wdEntered(); }catch(e){}          /* 이슈 목록에서 들어왔으면 둘째 누름을 먹는다 — 칸의 쪽은 이미 떠 있을 수 있다(`entered.js`) */
    if(via==='key'){ if(t.el)t.el.focus(); }
    else if(via==='pane')focusSlot(t, true);
    else if(via!=='none'&&(!same||via==='mouse'))focusSlot(t);
  }
  /* to — 닫은 뒤의 {front, G}. 안 주면 사람이 닫은 규칙이다(gDrop, 판단 83) */
  function close(id, to){
    if(tabs.length<2)return;
    var t=tabById(id);
    if(!t)return;
    if(pickAt)stopPick(false);                    /* 칸을 닫으면 빈 칸 목록이 낡는다 — 그만둔 뒤 닫는다 */
    to=to||gDrop(tabs, G, id, frontId);
    var i=tabs.indexOf(t), k=i, held=!!t.el&&t.el===document.activeElement;
    calm(t);undo=null;
    tabs.splice(i,1);forget(t);strike(t);
    if(t.el&&t.el.parentNode)t.el.parentNode.removeChild(t.el);
    gCommit(to.G);
    if(to.front!==frontId)stand(tabById(to.front), 'mouse', 'swap');
    else{ arrange();draw();save();cap(); if(held){ var ft=tabById(frontId); rove(ft||tabs[Math.min(k, tabs.length-1)]); } }        /* 탭 줄에서 키로 닫은 뒤 칸 — 포커스는 탭 줄의 지금 칸 탭에 남는다(판단 94 — 테두리가 곧 탭 줄 키의 대상이라 다른 묶음 탭으로 가지 않는다) */
    navTidy();
  }
  /* 칸이 셸에 그린 `;` 표지를 거둔다(이슈 #20799) — 칸이 통째로 사라지면 그 칸의 키 층은 못 거두니 셸이 제 것을 지운다. `mine` 이면 부른 칸의
     키 층이 이미 거두는 중이라 되부르지 않는다 */
  function hintSweep(mine){
    if(!mine)tabs.forEach(function(t){ var k=(win(t)||{})._kb0; if(k&&k.hintsOff)k.hintsOff(); });
    var x=document.querySelectorAll('.hkhint'),i;
    for(i=0;i<x.length;i++)x[i].remove();
    document.body.classList.remove('hinting');
  }
  window.wdHintSweep=hintSweep;
  function hintOut(){ if(document.body.classList.contains('hinting'))hintSweep(); }
  document.addEventListener('pointerdown', hintOut, true);
  window.addEventListener('resize', hintOut);
  window.addEventListener('scroll', hintOut, true);
  function strike(t){ hintOut(); drop(t);shed(t); if(t.frame)t.frame.remove(); t.frame=null; peel(t, 'pb'); peel(t, 'pf'); }
  /* 탭 줄 안에서 포커스만 옮긴다(판단 50) */
  function rove(t){ tabs.forEach(function(x){ x.el.tabIndex=x===t?0:-1; }); if(pickEl)pickEl.tabIndex=t===PICK?0:-1; t.el.focus(); reveal(t); }
  /* 사람이 닫는다(닫기 단추·가운데 클릭·Delete) — 쓰던 글이 있으면 묻는다(판단 13). Esc 는 「닫지 않기」다 */
  function shut(id){
    if(id==='~pick'){ stopPick(true); return; }          /* 빈 칸 탭의 닫기·Delete·가운데 클릭은 그만두기(판단 116) */
    var t=tabById(id);
    if(!t||tabs.length<2)return;
    if(!losing(t)){ close(id); return; }
    ask(function(){ close(id); });
  }

  /* ── 레일 접힘(판단 45·75) — 창에 2~3칸 묶음이 하나라도 있으면 나란히 몫이다. 한 칸 몫은 화면의 `navfold.js` 와 같은 기억(`wd.navfold`)이고, 나란히 몫은 이 기기에 따로 둔다(`wd.desk.fold` — '0' 이면 편 것,
     없으면 접힘). 같은 값을 쓰면 브라우저 탭 화면의 메뉴까지 접힌다 ── */
  function folded(){
    try{ return anyMulti()?localStorage.getItem(FOLD)!=='0':localStorage.getItem('wd.navfold')==='1'; }catch(e){ return anyMulti(); }
  }
  function fold(on){
    var b=document.querySelector('.dfold');
    document.documentElement.classList.toggle('navfold', on);
    if(b)b.setAttribute('aria-label', on?'메뉴 펼치기':'메뉴 접기');
  }
  function flip(){
    var on=!document.documentElement.classList.contains('navfold'), k=anyMulti()?FOLD:'wd.navfold', v=anyMulti()?(on?null:'0'):(on?'1':null);
    try{ if(v===null)localStorage.removeItem(k);else localStorage.setItem(k, v); }catch(e){}
    fold(on);
  }

  /* ── 뒤 칸 가림(판단 15·16) — `visibility` 로 가린 iframe 도 `visibilityState` 는 위층을 따라 `visible` 이다. 칸 문서의 두 값을 덮고
     칸 바꿈마다 떠나는 칸·오는 칸에 `visibilitychange` 를 쏜다(화면의 고리·유예는 지금 탭을 가릴 때처럼 돈다). 앱 창이 가려지면 보이는 칸도
     가려진다. `<html data-fresh-hold>` 는 `fresh.js` 의 「지금은 다시 받지 마라」 표시다 — 뒤 칸과 「새 변경」 줄이 선 칸에 단다.
     `wdFresh.hold(ms)` 는 때가 지나면 한가함 시계가 3초 뒤 스스로 받아 읽던 자리를 잃는다 */
  function hid(t){ return !isv(t)||document.hidden; }
  function cover(t){
    var w=win(t);
    if(w&&w.__wdDeskAdopted)w.document.documentElement.toggleAttribute('data-fresh-hold', !isv(t)||t.news);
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
    if(SOLO)soloLose(t);
    calm(t);strike(t);
    t.place=null;t.fail=t.news=t.late=false;t.pen=left(t);
  }
  function wake(t){ var p=t.rest; mount(t, t.url); t.place=p; t.how='wake'; }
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
      var id=SOLO?soloRestId():pickRest(tabs.map(function(t){          /* 본 때·연 때(saw·born)는 rec 이 싣는다 — max(saw, born) 먼저, 같으면 seen(판단 77) */
        var x=rec(t);
        x.dirty=x.dirty||t.loading||t.posts>0||unsent(t);
        return x;
      }), L.vis.concat(tabs.filter(isv).map(function(t){ return t.id; })), CAP);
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
  /* 사람이 보고 있는 창 — 셸의 닫기 확인이나 보이는 칸의 대화창. 검색 창 층은 닫힌 뒤에도 DOM 에 남아 보이는 것만 센다 */
  function dialogOn(){
    if(askThen)return true;
    return tabs.filter(isv).some(function(t){
      try{
        var es=win(t).document.querySelectorAll('dialog[open], [aria-modal="true"]');
        for(var i=0;i<es.length;i++)if(es[i].checkVisibility())return true;
      }catch(e){}
      return false;
    });
  }
  function soon(){ clearTimeout(sweepT); sweepT=setTimeout(sweep, 50); }
  /* owed — 새 기동의 `*` 변경. 지금 못 새로 읽으면 칸에 나눈다(쓰던 글은 몇 시간도 남는다). 유예 중이거나 보내는 중인 것이 있으면 그것부터
     기다린다 — `fresh.js` 는 밀기의 유예를 바쁨으로 안 봐서, 나누면 앞 칸이 스스로 다시 받아 되돌릴 틈이 사라진다 */
  function sweep(){
    if(off&&!cardOn())off=null;
    var pen=false, held=false, wait=false, leave=stale||nologin, going=leave||!!off, busy=going&&dialogOn(), ev=owed;
    clearTimeout(sweepT);sweepT=0;
        tabs.forEach(function(t){
      t.pen=losing(t);
      pen=pen||t.pen;held=held||(leave&&(tossHeld(t)||unsent(t)));busy=busy||t.loading;wait=wait||t.posts>0||(going&&pending(t));
    });
    if(going&&answers('busy'))wait=true;
    if(leave&&answers('unseen'))held=true;
    if(off&&!off.sent&&!busy&&!wait)part();
    if(leave&&!off&&!held&&!busy&&!wait){ try{ sessionStorage.setItem(AUTO, 'desk'); }catch(e){} location.reload(); return; }
    if(ev&&!wait){ owed=null; share(ev); }
    draw();
    if(pen||leave||off)sweepT=setTimeout(sweep, TICK_MS);
  }

  /* ── 한 화면씩으로 바꾸기(이슈 #20433) — 설정 칸의 카드(`web/deskset.js`)가 부른다. 새로 읽기와 같은 것(보내는 중·싣는 중·유예 중인 답·열린
     창)을 기다렸다가, 떠나면 사라질 쓰던 글이 있으면 한 번 묻고, 카드가 값을 남긴 뒤(`save`) 카드의 주소로 떠난다. 물렀으면 아무것도 남기지
     않는다(`back`). 칸 기록은 지우지 않는다 — 이 창에서 탭으로 되돌리면 열어 둔 칸이 다시 선다.
     칸 하나 꼴(solo)에서 탭으로 바꿀 때도 같은 길이다 — 부르는 쪽이 물음 글(`ask` {q, yes, no})을 주고, 떠날 주소(`to`)를 안 주면 이 주소를 새로 읽는다.
     off — {to: 떠날 주소(경로 접두까지), ask: 물음 글(없으면 ASK_SINGLE), win·doc: 부른 카드의 창과 문서, save: 값을 남기고 되었나를 돌려주는 함수, back: 물렀을 때 부를 함수, sure: 버려도 된다고 답한 칸 id, sent: 남기는 중} ── */
  var off=null, ASK_SINGLE={q:'쓰던 글이 있는 칸이 있다 — 한 화면씩으로 바꾸면 그 글이 사라질 수 있다', yes:'바꾸기', no:'그대로 두기'};
  D.single=function(o){
    off=o?{to:o.to, ask:o.ask||ASK_SINGLE, win:o.win, doc:o.win.document, save:o.save, back:o.back, sure:[], sent:false}:null;
    sweep();
  };
  /* 부른 카드가 아직 그 칸에 있나 — 기다리는 사이에 칸이 다른 화면으로 가거나 닫히면 카드의 save 는 답이 없다. 그대로 두면 바꾸기도 새로 읽기도
     끝나지 않으니 없던 일로 한다. 칸이 옮겨 가도 contentWindow 는 같은 것이라 문서까지 견준다 */
  function cardOn(){ return tabs.some(function(t){ var w=win(t); return !!w&&w===off.win&&w.document===off.doc; }); }
  /* 떠나면 잃는 글이 있는 칸 — `beforeunload` 의 판정과 같다(닫은 화면 보내기 창에 남은 글은 이 창에 적혀 있어 잃지 않는다) */
  function lost(){ return tabs.filter(tossing); }
  function part(){
    var o=off, pens=lost();
    if(pens.some(function(t){ return o.sure.indexOf(t.id)<0; })){
      ask(function(){ o.sure=pens.map(function(t){ return t.id; }); sweep(); }, function(){ if(off===o){ off=null; o.back(); } }, o.ask);
      return;
    }
    o.sent=true;
    o.save().then(function(ok){
      if(off!==o)return;
      off=null;
      if(!ok)return;
      /* 버리기로 한 칸은 먼저 뺀다 — 두면 그 화면의 `beforeunload` 로 브라우저가 한 번 더 묻는다. 남기는 사이에 새로 쓰기 시작한 칸은 두어 묻게 한다 */
      tabs.forEach(function(t){ if(o.sure.indexOf(t.id)>=0&&t.frame)t.frame.remove(); });
      if(SOLO)leaving=true;
      if(!o.to){ location.reload(); return; }
      location.replace(o.to);          /* 위층 주소는 늘 `desk=1` 을 달아(`topOf`) 같은 주소일 수 없다 — 문서를 새로 읽는다 */
    });
  }

  /* ── 셸 긴 대기(판단 15·33·38) — `fresh.js` 의 loop 와 같은 약속(`/fresh?since=&boot=&wait=1`, 보이고 포커스가 있을 때만)을 창에 하나만 쥔다.
     칸의 `fresh.js` 가 돌아올 때마다 묻는 `/fresh?since=` 는 셸이 대신 「그대로」로 답한다(hook 의 fetch) — 칸이 따로 들으면 뒤에 있는 동안의
     변경을 돌아온 순간 스스로 받아 버린다. synced 는 「서버 변경을 빠짐없이 듣고 있다」: 끊긴 사이에 앞에 온 칸(late)이 뒤늦게 듣는
     변경은 뒤에 있는 동안 바뀐 것으로 친다 ── */
  var seq='', bootId='', gen=0, ctl=null, asking=false, pollT=0, synced=true, heard=[];
  var floor=0;               /* 들은 것이 덮는 첫 번호 — 이 번호까지의 변경은 `heard` 에 없다(셸이 서기 전 것과 넘쳐 버린 것) */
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
      if(nologin&&awake())locked();                                 /* 새 창에서 로그인하고 돌아왔나 */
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
        heard=[];floor=ev.seq;stale=true;ev.kinds=['*'];owed=ev;
        tabs.forEach(function(t){ t.seq=-1; });      /* 새 기동은 번호를 새로 센다(0 부터) */
        sweep();
      }else if(ev.kinds.length||ev.iids.length){ share(ev); draw(); }
    }
    tabs.forEach(function(t){ t.late=false; });
  }
  function share(ev){
    heard.push(ev);if(heard.length>HEARD_MAX)floor=heard.shift().seq;
    tabs.forEach(function(t){ feed(t, ev); });
  }
  /* 변경 하나를 칸에 나눈다 — 보이는 칸은 모두(판단 52) 지금 화면처럼 `fresh.js` 가 받고(바쁘면 미룬다), 뒤 칸은 다시 받지 않고 표시만 단다 */
  function feed(t, ev){
    var w=win(t), F;
    if(!w||!w.__wdDeskLanded||t.loading||t.fail||ev.seq<=t.seq)return;
    try{
      F=w.wdFresh;
      if(!F||!F.pure||!F.pure.wants(F.pure.words(w.document.body.getAttribute('data-fresh')), ev))return;
      t.seq=ev.seq;
      if(t.news)return;
      if(isv(t)&&!t.late){ F.check('tab'); return; }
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
    if(same&&t.seq<floor)missed(t, w, b);
  }
  /* 셸이 듣기 전의 변경 — 서버는 방금 지어 둔 옛 화면을 먼저 낼 수 있어(이슈 #20669) 칸 문서의 번호가 셸보다 뒤질 수 있다. 그 사이 것은 듣지
     못했으니 그 번호 뒤에 바뀐 것을 한 번 물어 그 칸에만 나눈다. 못 물었으면 화면의 30초 갱신이 받는다 */
  function missed(t, w, b){
    fetch(base()+'/fresh?since='+t.seq+'&boot='+encodeURIComponent(bootId), {cache:'no-store', credentials:'same-origin'}).then(function(r){
      return r.status===200?r.json():null;
    }).then(function(j){
      if(!j||String(j.boot)!==bootId||tabs.indexOf(t)<0||win(t)!==w||w.document.body!==b)return;
      feed(t, {seq:+j.seq||0, kinds:j.kinds||[], iids:j.iids||[]});
      if(t.news)draw();
    }).catch(function(){});
  }
  /* 「다시 받기」 — 화면이 건 받기(제자리 갱신)나 다시 싣기. 사람이 눌렀으니 바쁨·묶음을 건너뛴다 */
  function renew(t){
    var w=win(t);
    if(!t||!w)return;
    /* 화면이 건 받기가 없으면 문서를 새로 읽는다 — 쓰던 글이 있으면 그 칸은 두고 새 칸으로 연다(판단 6). 그때도 줄은 내린다(판단 60) */
    t.news=false;cover(t);
    if(writing(t)&&!(w.wdFresh&&w.wdFresh.refresh)){
      if(SOLO){ soloOpen(t.url, 'link'); return; }          /* 새 칸은 기록에 쌓아야 뒤로 닿는다 — soloOpen 이 같은 주소에 쓰던 글이 있으면 push 로 쌓는다(이슈 #20445 판 2 리뷰 I-2) */
      spawn(t.url, gOpenAt(G, t.id), false, 'link'); return;
    }
    draw();focusSlot(t);
    try{ w.wdFresh.check('bar', true); }catch(e){}
  }

  /* 새 칸 — at 자리(gOpenAt — 묶음 바로 오른쪽, 판단 74 ④)에 낱탭으로. behind 면 앞 칸을 두고 뒤에. 알림 바탕은 링크로 옮겨 간 칸·뒤에 연 칸만(판단 23) */
  function spawn(u, at, behind, how){
    if(pickAt)stopPick(false);                   /* 열기는 그만두기(판단 116) — 되돌릴 자리(undo)가 빈 칸을 가리키지 않게 먼저 */
    var was={front:frontId, G:gCopy(G)}, t=create(u, at);
    t.born=++clock;
    mount(t, u, 'ask');
    if(behind){ arrange();draw();save();cap(); }else{ show(t.id, how); undo={id:t.id, front:was.front, G:was.G}; }
    if(behind||how!=='menu')flash(t);
    return t.id;
  }
  /* 모든 칸 이동의 한 길 — how: 'link'(그냥 클릭·스크립트 이동) | 'menu'(레일·g 키) | 'behind'(가운데·Ctrl+클릭) */
  D.open=function(url, how, nav){          /* nav — 칸 하나 꼴만 쓴다: 'replace' 면 화면이 부른 `location.replace` 다 */
    if(secClaim(url, how))return null;            /* 조수 창을 여닫았다 — 칸은 그대로다 */
    if(SOLO)return soloOpen(url, how||'link', nav);
    how=how||'link';
    if(apart(url)){ window.open(base()+rel(url), '_blank', 'noopener'); return null; }
    if(pickAt)stopPick(false);                   /* 링크 열기는 빈 칸 고르기를 그만둔다(판단 116) */
    var u=norm(url), from=frontId;
    var d=decide(tabs.map(rec), frontId, u, how, menu), t;
    if(d.act==='new')return spawn(u, gOpenAt(G, frontId), d.behind, how);
    t=tabById(d.id);
    if(!t)return null;
    /* 뒤에 열려는 것이 이미 열려 있다 — 앞에 세우지 않고 깜빡이고 그 탭 밑에 알림(판단 86·105, 설계 5.2 1항·19.2, C6) */
    if(d.act==='flash'){ flash(t); note(t.el, '「'+shortOf(t)+'」 이미 열려 있다'); return t.id; }
    if(d.act==='stay'||d.act==='nav'){ go(t, u, 'push'); draw(); }
    if(t.id!==from){ show(t.id, how); if(how!=='menu')flash(t); }
    if(d.renew)renew(t);
    return t.id;
  };
  /* 칸 하나를 n 단계 되돌린다(판단 22) — 마우스 단추 3·화면의 history.back()·go(-n) 이 이 길이다(창의 ←·Alt+← 는 보던 차례를 되짚는다 — navPop). 같은 문서에서 쌓은 것
     (겹침 시트·조각, past)을 먼저, 그다음 앞 문서 주소(back). 모자라면 아무것도 안 한다(브라우저의 go 와 같다).
     브라우저 기록을 되돌리지 않는다: Chrome 은 iframe 의 navigation.back()·traverseTo() 도 합쳐진 기록의 그 단계로 되돌려 그 뒤에
     다른 칸이 쌓은 것까지 걷는다(2026-12-08 실측, tests/live/desk.mjs 단계 13).
     문서가 바뀌는 되돌리기인데 쓰던 글이 있으면 그 칸과 더미를 그대로 두고 닿을 주소를 새 칸으로 연다(판단 6) — 앞으로 가기가 없어 덮으면
     되찾을 길이 없다. 뒤 칸의 화면이 스스로 부른 것이면 새 칸도 뒤에 둔다. 닿을 주소를 이미 다른 탭이 들고 있으면(뒤에 열기와 같은 열쇠 — 이슈는
     번호, 그 밖은 주소) 새 칸 없이 그 탭으로 간다 — 같은 이슈 탭이 둘 서지 않게. 뒤 칸이 부른 것이면 그 탭을 앞에 세우지 않고 깜빡인다(D.open 의 뒤에 열기와 같다) */
  function stepBack(t, n){
    var r=t?unwind(t, n):null;
    if(!r||r.took<n)return false;
    if(!r.p&&r.u!==null&&!onlyHash(t, slotHref(r.u))&&writing(t)){
      var o=openElse(t, r.u);
      if(!o){ spawn(r.u, gOpenAt(G, t.id), t.id!==frontId, 'link'); return true; }
      if(t.id!==frontId){ flash(o); note(o.el, '「'+shortOf(o)+'」 이미 열려 있다'); }
      else{ show(o.id, 'link'); flash(o); }
      return true;
    }
    t.past=r.past;t.back=r.back;
    if(r.p){ rewind(win(t), r.p); navGo(t, 'back'); }else if(r.u!==null){ go(t, r.u, 'back'); draw(); }
    return true;
  }
  /* t 말고 그 주소를 든 탭(뒤에 열기와 같은 열쇠) — 없으면 null */
  function openElse(t, u){
    var d=decide(tabs.filter(function(x){ return x!==t; }).map(rec), frontId, u, 'behind', menu);
    return d.act==='flash'?tabById(d.id):null;
  }
  /* n 단계를 거스르면 무엇이 남고 어디에 서는가 — 되돌리기(stepBack)와 칸 창의 history.length 가 같이 쓰는 셈이다. 주소가 바뀐 같은 문서
     push 는 past 와 back 에 짝으로 서지만 한 단계다. took 은 실제로 거스를 수 있는 수(n 보다 작으면 모자란다) */
  function unwind(t, n){ return unwindCore(t.past, t.back, n, !!win(t), norm); }   /* 셈은 `wdPane.pure.unwindCore` */
  /* 같은 문서 안 되돌리기 — 주소·상태를 앞엣것으로 바꿔 적고, 브라우저가 쏘는 차례대로 popstate → 스크롤 → hashchange */
  function rewind(w, p){
    var old=w.location.href;
    w.history.replaceState(p.state, '', p.href);
    w.dispatchEvent(new w.PopStateEvent('popstate', {state:w.history.state}));
    if(w.history.scrollRestoration!=='manual')w.scrollTo({left:p.x, top:p.y, behavior:'instant'});
    if(old.split('#')[1]!==p.href.split('#')[1])w.dispatchEvent(new w.HashChangeEvent('hashchange', {oldURL:old, newURL:p.href}));
  }
  D.back=function(){ history.back(); return true; };          /* 창의 ← 와 같은 길이다 — 받는 것은 navPop(탭으로)과 soloPop(한 화면씩) */

  /* ── 보던 차례(이슈 #20682) — 위층 문서가 보던 자리마다 창의 기록 한 칸 `{wdNav:<자리 번호>}` 을 쌓고, 창의 ←·→ 와 Alt+← 가 그 차례를 되짚는다.
     V — 자리 목록, vAt — 지금 자리, vOff — V[0] 의 번호(앞에서 버린 만큼). 자리에 더 드는 것: k — 그 기록 칸의 열쇠(Navigation API, 바꿔 적어도 같다),
     n — 그 칸에 선 동안 POST 제출이 칸 창에 남긴 기록들. 쌓기는 누름 안에서 바로 한다 — 실린 뒤에 쌓으면 Chrome 의 ← 가 건너뛴다. 실린 뒤에는
     그 자리를 바꿔 적는다(302 착지·못 연 것). 칸이 쉬거나 닫히면 그 iframe 의 기록은 아무 일도 안 일어나는 칸이 되어 셸이 한꺼번에 넘는다(navTidy).
     hush — 셸이 스스로 옮기는 동안(적지 않는다). vHop — 건너뛰어 가는 중 {to, dir, t}. vOut — 관제소를 떠나는 중(때) ── */
  var NAV_KEY='wd.desk.nav', NAV_MAX=50, HOP_WAIT=1500;          /* Chrome 은 창 하나에 50칸까지 두고 앞엣것부터 버린다 */
  var V=[], vAt=0, vOff=0, navOn=false, hush=0, vHop=null, vOut=0, frameNo=0, going=0, unloading=0;
  function depthOf(t){ return unwind(t, Infinity).took; }
  /* 칸 문서가 제 바로 아래 단계의 앱 경로를 묻는다 — `wdStage.under` 와 같은 약속이다. 이슈 둘레(#20806)가 새로 실린 뒤 앞 가운데로 돌아갈 때 쓴다.
     한 화면씩은 칸 창의 기록이 진짜라 답하지 않는다 */
  D.under=function(w){
    var t=SOLO?null:byWin(w), r=t&&win(t)===w?unwind(t, 1):null;
    return r&&r.took?pathOf(r.p?r.p.href:r.u):'';
  };
  /* 지금 자리 — 옮기는 중이면 갈 곳이다. 되돌리는 중(back)은 더미를 이미 꺼냈고 바꿔 끼우는 것(swap)은 깊이가 그대로다 */
  function hereNow(){
    var t=tabById(frontId), fwd;
    if(!t)return null;
    fwd=t.loading&&t.due&&t.due!==t.url;
    return {id:t.id, d:depthOf(t)+(fwd&&t.mode!=='back'&&t.mode!=='swap'?1:0), u:fwd?t.due:t.url};
  }
  function navKey(){ try{ return navigation.currentEntry.key; }catch(e){ return ''; } }
  function navNo(){ var st=history.state, n=st&&typeof st.wdNav==='number'?st.wdNav-vOff:-1; return n>=0&&n<V.length?n:-1; }
  function navSave(){ try{ sessionStorage.setItem(NAV_KEY+base(), JSON.stringify({off:vOff, at:vAt, V:V})); }catch(e){} }
  function hopping(){ return !!vHop&&Date.now()-vHop.t<HOP_WAIT; }
  /* 지금 자리를 적는다 — how 는 navNote 의 것. 이 창을 한 번도 안 만졌으면 쌓지 않는다: 누름 없이 쌓은 앞 칸은 Chrome 의 ← 가 어차피 건너뛴다 */
  function navMark(how){
    var p, was, r, ua=navigator.userActivation;
    if(!navOn||hush||hopping()||!(p=hereNow()))return;
    if(how==='go'&&ua&&!ua.hasBeenActive)how='swap';
    was=V[vAt];r=navNote(V, vAt, p, how);
    if(r.V===V)return;
    V=r.V;vAt=r.at;
    if(r.push){
      try{ history.pushState({wdNav:vOff+vAt}, '', base()+topOf(p.u)); }catch(e){}
      p.k=navKey();p.n=[];
      while(V.length>NAV_MAX){ V.shift();vAt--;vOff++; }
    }else{ p.k=was.k;p.n=was.n; }
    navSave();
  }
  function navGo(t, how){ if(t.id===frontId)navMark(how==='push'?'go':'swap'); }
  /* 옮기려던 것이 없던 일이 됐다(내려받기·「머무르기」) — 쌓아 둔 자리를 보던 자리로 바꿔 적는다. 다음 ← 는 같은 자리라 건너뛴다 */
  function unmoved(t){ if(navOn&&t.id===frontId){ navMark('swap'); sync(); } }

  /* 다른 꼴에서 쌓은 칸 — 설정을 바꾸면 셸이 새로 읽혀도 앞 꼴의 기록 칸이 남는다(탭으로 `{wdNav}`, 한 화면씩 `{wdSolo}`). 서면 같은 쪽으로 더 간다.
     그쪽 끝이면 화면은 그대로다. wdWay — 방금 되짚은 쪽(-1 뒤, 1 앞), `popstate` 보다 먼저 온다 */
  var wdWay=0;
  function wayStart(){
    try{ navigation.addEventListener('currententrychange', function(e){
      if(e.navigationType==='traverse'&&e.from)wdWay=navigation.currentEntry.index<e.from.index?-1:1;
    }); }catch(e){}
  }
  function passBy(){
    try{ if(!SOLO&&(wdWay>0?!navigation.canGoForward:!navigation.canGoBack))sync(); }catch(e){}          /* 끝일 수 있다 — 주소 줄을 선 화면에 맞춘다 */
    if(wdWay)history.go(wdWay);
  }

  /* 위층 기록이 움직였다. 보던 자리와 닫힌 탭은 건너뛰고, 뒤로 갈 산 자리가 없으면 관제소를 떠난다 */
  function navPop(){
    var i=navNo(), h=vHop, st=history.state, dir, j, back;
    if(i<0){
      if(st&&typeof st.wdSolo==='string'){ passBy(); return; }          /* 「한 화면씩」이 쌓은 칸 */
      /* 이 셸이 번호를 모르는 제 칸이다(버린 번호) — 그 주소를 열고 여기서 새로 센다. 다른 스크립트의 칸은 그대로 둔다 */
      if(st&&typeof st.wdNav==='number'){ navOn=false; D.open(norm(location.href), 'link'); navFresh(false); }
      return;
    }
    vHop=null;
    if(h&&h.to===i){ settle(i, h.dir); return; }
    /* 빈 칸을 고르는 중이다 — 맨 위에 뜬 그것만 그만두고 기록은 보던 자리로 되돌린다 */
    if(pickAt){ stopPick(true); if(i!==vAt)navLeap(i, vAt, vAt>i?1:-1); return; }
    back=i<vAt;
    if(back&&vOut&&Date.now()-vOut<HOP_WAIT){ navRest(i); navLeave(i); return; }          /* 나가는 길에 우리 칸에 한 번 더 섰다 */
    dir=back?-1:1;
    j=navSeek(V, i, dir, V[vAt], navLive(V[vAt]));
    if(j===i)settle(i, dir);
    else if(j>=0&&j<V.length)navLeap(i, j, dir);
    else{ navRest(i); if(back)navLeave(i); }
  }
  /* 갈 자리인가 — 탭이 열려 있고 기록 칸이 남아 있다. 같은 탭·같은 주소에 더 깊기만 한 자리(닫은 겹침)는 가도 달라지는 것이 없다 */
  function navLive(here){
    var ks=null;
    try{ ks=navigation.entries().map(function(e){ return e.key; }); }catch(e){}
    return function(p){ return !!tabById(p.id)&&(!ks||!p.k||ks.indexOf(p.k)>=0)&&!(p.id===here.id&&p.u===here.u&&p.d>here.d); };
  }
  /* i 에서 j 로 한 번에 — 열쇠로 간다: 사이에 칸 창의 기록(POST)이 끼면 수로는 못 센다. 열쇠가 여러 걸음에 걸치면 가까운 걸음에 선다 */
  function navLeap(i, j, dir){
    var k=V[j].k, r;
    function lost(){ if(vHop&&vHop.to===j){ vHop=null; navRest(i); } }
    vHop={to:j, dir:dir, t:Date.now()};
    if(!k||!window.navigation||!navigation.traverseTo){ history.go(j-i); return; }
    r=navigation.traverseTo(k);
    r.committed.catch(lost);r.finished.catch(function(){});
  }
  /* 화면은 그대로 두고 i 를 지금 자리로 */
  function navRest(i){
    var p=V[vAt], q=V[i];
    vAt=i;V[i]={id:p.id, d:p.d, u:p.u, k:q.k, n:q.n};
    navSave();sync();
  }
  function navLeave(i){
    var ks=[], f=0;
    try{ ks=navigation.entries().map(function(e){ return e.key; }); }catch(e){}
    while(f<i&&ks.length&&ks.indexOf(V[f].k)<0)f++;
    vOut=Date.now();
    history.go(f-i-1);
  }
  /* i 번 자리를 세운다 */
  function settle(i, dir){
    var p=V[i], t=tabById(p.id), o;
    vAt=i;hush++;
    try{
      if(t){ o=t;t=turnTo(t, p); if(t.id!==frontId)show(t.id, 'pane'); if(t!==o)flash(t); }
    }finally{ hush--; }
    navMark('swap');navSave();draw();sync();
    if(dir<0)navTidy();
  }
  /* 칸 t 를 자리 p 로 — 더미에 그 주소가 있으면 거기까지 거스르고(깊이가 가장 가까운 것), 없으면(→) 새로 간다. 문서가 바뀌는데 쓰던 글이 있으면 그 칸은
     두고 다른 탭으로 연다(stepBack 과 같은 규칙). 앞에 세울 탭을 돌려준다 */
  function turnTo(t, p){
    var w=win(t), c, k, r, u, best=null, into;
    if(t.loading&&t.due&&t.due!==t.url){
      if(t.due===p.u)return t;
      if(t.url===p.u&&t.mode!=='back'&&w&&w.__wdDeskLanded){ halt(t, w); }          /* 아직 안 떠났다 — 싣던 것을 그만둔다 */
      else if(t.url===p.u||t.mode==='back'){ go(t, p.u, 'swap'); return t; }
    }
    c=depthOf(t);
    for(k=0;k<=c;k++){
      r=unwind(t, k);u=!k?t.url:r.p?norm(r.p.href):r.u;
      if(u===p.u&&(!best||Math.abs(c-k-p.d)<Math.abs(c-best.took-p.d)))best=r;
    }
    if(best&&!best.took)return t;
    into=best?(best.p?null:best.u):p.u;
    if(into!==null&&!onlyHash(t, slotHref(into))&&writing(t))return openElse(t, into)||tabById(spawn(into, gOpenAt(G, t.id), false, 'link'));
    if(best){ t.past=best.past;t.back=best.back; }
    if(best&&best.p)rewind(w, best.p);else go(t, into, best?'back':'push');
    return t;
  }
  function halt(t, w){
    try{ w.stop(); }catch(e){}
    drop(t);calm(t);t.loading=false;t.mode=t.due=t.how=null;
  }

  /* ── POST 제출이 칸 창에 남긴 기록 — 막을 수 없는 이동이라 남는다. n 의 하나는 {id: 탭, no: iframe 번호, k: 제출 전 기록의 열쇠, d·u: 제출 전 깊이와 주소}.
     사람이 그 칸을 거스르면 브라우저가 그 iframe 을 제출 전 화면으로 돌린다 — 그 탭의 되돌리기로 받는다. 제출한 화면으로 돌아온 제출(기록·댓글)이면 달라지는
     것이 없으니 한 칸 더 간다 ── */
  function navOut(t, w, e){
    var ty=e.navigationType, k, n, r=null, same, i;
    if(ty!=='traverse'){ going++; setTimeout(function(){ going--; }, 0); }          /* 되돌리기만 `beforeunload` 를 먼저 쏜다(navGuard) */
    if(e.destination.sameDocument)return;
    if(e.formData&&ty==='push'){ t.post={k:w.navigation.currentEntry.key, d:depthOf(t), u:t.url}; return; }
    if(ty!=='traverse')return;
    k=e.destination.key;n=V[vAt]?V[vAt].n:[];
    V.forEach(function(p){ (p.n||[]).forEach(function(x){ if(x.k===k&&x.id===t.id)r=x; }); });
    begin(t, norm(e.destination.url), '');
    if(!r)return;                                                 /* → 로 제출 뒤 화면에 돌아왔다 — 새로 간 것으로 적힌다 */
    same=r.u===t.url&&r.d===depthOf(t);
    i=n.indexOf(r);
    if(i>=0){ n.length=i; navSave(); }
    t.back=unwind(t, Math.max(0, depthOf(t)-r.d)).back;t.mode='back';t.how='back';
    if(same&&i>=0&&t.id===frontId&&!hopping()&&!vOut)setTimeout(function(){ history.back(); }, 0);
  }
  /* 칸 문서가 섰다(arrive) — 제출이 기록을 남겼으면 그 자리에 달고, 앞 칸이면 자리를 실제 주소와 깊이로 맞춘다 */
  function navLanded(t){
    var o=t.post, w=win(t), k='';
    t.post=null;
    if(!navOn)return;
    try{ k=w.navigation.currentEntry.key; }catch(e){}
    if(o&&k&&k!==o.k&&V[vAt]){ V[vAt].n.push({id:t.id, no:t.frame._no, k:o.k, d:o.d, u:o.u}); navSave(); }
    navGo(t, 'swap');
  }
  /* 사라진 iframe 의 기록은 눌러도 아무 일이 없다 — 지금 자리의 끝에 그런 것이 쌓였으면 한꺼번에 넘는다(위층 상태가 같아 사건도 안 난다) */
  function navTidy(){
    var n=navOn&&V[vAt]?V[vAt].n:[], c=0, t, x;
    while(n.length&&(x=n[n.length-1],t=tabById(x.id),!t||!t.frame||t.frame._no!==x.no)){ n.pop();c++; }
    if(c){ navSave(); history.go(-c); }
  }
  /* 브라우저가 칸 창을 되돌리면 막을 길이 `beforeunload` 뿐이다 — 쓰던 글이 있으면 브라우저가 묻게 한다. 셸째 떠나는 것은 셸이 묻는다(bootEnd) */
  function navGuard(t, w){
    w.addEventListener('beforeunload', function(e){ if(e.isTrusted&&!going&&!unloading&&tossing(t))e.preventDefault(); });
  }

  /* ── 뜨기 ── 이 창의 기록에 맞는 자리 번호를 찾는다(-1 이면 없다). 새로 읽어도 `history.state` 와 기록 칸의 열쇠가 남는다 */
  function navLoad(){
    var o=null;
    try{ o=JSON.parse(sessionStorage.getItem(NAV_KEY+base())||'null'); }catch(e){}
    if(o&&Array.isArray(o.V)&&o.V.every(function(p){ return p&&typeof p.id==='string'&&typeof p.u==='string'; })){
      V=o.V.map(function(p){ return {id:p.id, d:+p.d||0, u:p.u, k:p.k||'', n:(Array.isArray(p.n)?p.n:[]).map(function(x){ x.no=0; return x; })}; });
      vOff=+o.off||0;vAt=Math.max(0, Math.min(+o.at||0, V.length-1));
    }
    return navNo();
  }
  /* 지금 자리로 새로 센다. on — 앞서 보던 차례 뒤에 잇는다(주소를 쳐서 셸을 새로 열었다: 앞 문서의 칸들이 이 칸 바로 뒤에 남아 있다) */
  function navFresh(on){
    var k=navKey(), i=-1, p=hereNow();
    V.forEach(function(q, n){ if(q.k&&q.k===k)i=n; });
    if(i>=0)V=V.slice(0, i);
    else if(on)V=V.slice(0, vAt+1);
    else{ vOff+=V.length;V=[]; }
    p.k=k;p.n=[];V.push(p);vAt=V.length-1;navOn=true;
    try{ history.replaceState({wdNav:vOff+vAt}, ''); }catch(e){}
    navSave();
  }
  function navStart(i){
    var ty='', act=null, p;
    try{ ty=performance.getEntriesByType('navigation')[0].type; act=navigation.activation; }catch(e){}
    if(i<0)navFresh(ty==='navigate'&&V.length>0);
    else{
      navOn=true;vAt=i;p=hereNow();
      /* 뒤에서 온 셸은 그 자리의 끝 걸음에 선다. 앞으로 왔으면 첫 걸음이라 넘을 것이 없다 */
      if(!(ty==='reload'||(act&&act.from&&act.from.index>act.entry.index)))V[i].n=[];
      if(tabById(V[i].id)&&!samePlace(V[i], p))settle(i, -1);else{ navMark('swap'); navTidy(); }
    }
    wayStart();window.addEventListener('popstate', navPop);
    window.addEventListener('pageshow', function(e){ if(e.persisted)navPop(); });
    window.addEventListener('beforeunload', function(){ unloading++; setTimeout(function(){ unloading--; }, 0); });
  }

  D.tabs=function(){
    return tabs.map(function(t){
      return {id:t.id, key:t.key, url:t.url, seen:t.seen, saw:t.saw||0, rest:t.rest||null, dirty:D.dirty(t.id), name:t.name, loading:!!t.loading};
    });
  };
  D.front=function(){ return frontId; };
  /* 열려 있는 칸을 앞에 세우고 그 칸 창을 돌려준다 — 주소를 안 바꾸고 다시 받지도 않으며 쓰던 글을 건드리지 않는다. 칸이 없거나 쉬는 칸이라 창이 없으면
     null 이다. `Shift+N`(web/keys.js `newTalk`)이 쓰던 글이 든 /talk 칸으로 갈 때 쓴다 — 링크 규칙(`D.open`)은 쓰던 글 보호로 새 칸을 열기 때문이다 */
  D.reveal=function(id){
    var t=tabById(id);
    if(!t)return null;
    if(id!==frontId)show(id, 'link');
    return win(t);
  };

  /* ── 한 창의 칸 모두가 같은 저장소(이슈 #20179 판 6 작업 3, r1 판단 53) — 한 칸이 고르면 다른 산 칸이 따라가고 셸 문서(레일 이름·사외 길 링크·
     메뉴 숫자·표시줄)도 맞춘다. 퍼뜨리기는 두 셸 공용(`wdPane.scopeFollow`)이고 셸은 산 칸 창·칸 수(쉬는 칸 포함 — 고르개 판 바닥 줄)를 건다.
     칸 문서마다 듣기는 `hook` 이 단다. 사외 길의 쉬는 칸은 창이 없어 깰 주소의 범위(`repo=`, 코드·조수 칸은 `wdscope=` — scope.js `relayHref`)만
     갈아 둔다(`wake` 가 그 주소로 싣는다). 칸마다 「뒤로」 더미(back — 앞 문서 주소, past — 같은 문서에서 쌓은 자리)도 산 칸이든 쉬는 칸이든
     같은 함수로 간다 — 안 갈면 뒤로 가기가 고르기 전 저장소 화면을 한 번 싣는다(이슈 #20333) ── */
  function relayUrl(u, word){
    var S=window.wdScope, R=S&&S.pure&&S.pure.relayHref;     /* scope.js 의 한 함수 — 코드·조수 칸은 `wdscope=`, 그 칸의 `repo=` 는 그대로 */
    if(typeof R!=='function')return u;
    var x=new URL(R(new URL(u, location.origin).href, word, window.WD_BASE||''));
    return x.pathname+x.search+x.hash;
  }
  /* 칸 하나가 들고 있는 주소를 낱말로 간다 — 뒤로 더미(back 은 앞 문서 주소, past 는 같은 문서 자리의 절대 주소)는 늘, 지금·깰 주소(url·rest.url)는
     창이 없을 때만(live 면 그 칸 문서가 따라가며 제 주소를 간다) */
  function relayTab(t, word, live){
    t.back=t.back.map(function(u){ return relayUrl(u, word); });
    V.forEach(function(p){ if(p.id===t.id)p.u=relayUrl(p.u, word); });
    if(t.inner)t.inner.list.forEach(function(p){ if(p)p.url=relayUrl(p.url, word); });
    (t.past||[]).forEach(function(p){ if(p&&p.href)p.href=new URL(relayUrl(p.href, word), location.origin).href; });
    if(live)return;
    t.url=relayUrl(t.url, word);if(t.rest&&t.rest.url)t.rest.url=relayUrl(t.rest.url, word);
  }
  WP.scopeShell(function(){ return tabs.map(win).filter(Boolean); }, function(){ return tabs.length; }, function(word){
    if(document.documentElement.getAttribute('data-relay-scope')==null)return;
    tabs.forEach(function(t){ relayTab(t, word, !!win(t)); });
    save();
  });

  /* ── 조수 단추(이슈 #20111 판 3 → 이슈 #20243 판단 14·20) — 칸 줄 끝 단추는 조수 창(web/secwin.js `wdSecWin`)을 여닫는다. 지금 칸을 덮던
     조수 칸은 걷혔다. 누름 하나의 규칙은 공용 스크립트(`web/secretary.js` `wdSec.press`)의 것이고, 셸은 칸 문서의 누름(칸 안 `g 9`·조수 단추·
     `/secretary` 링크)을 받는 손(`wdDesk.sec.press`)과 칸 이동이 정확히 `/secretary`(레일 「조수」)일 때의 걸쇠(secClaim)만 든다.
     조수 대화(`/secretary/<n>` — 크게 보기, 판단 23)는 보통 칸이다 ── */
  function secState(){ var S=window.wdSec; try{ return S&&S.state?S.state():null; }catch(e){ return null; } }
  function secWin(){ var w=window.wdSecWin; return !!(w&&w.isOpen&&w.isOpen()&&!(w.isNewOpen&&w.isNewOpen())); }   /* 새 이슈가 앞이면 조수는 안 눌렸다(#20485 판 2) */
  /* 이름은 서버 답(`name`), 답 전에는 단추의 이름 글(서버가 `secretary_ledger.NAME` 으로 그린다) */
  function secWord(){
    var b=secState(), e=document.querySelector('#desk-sec .lbl');
    return b&&b.name||(e?squash(e.textContent):'');
  }
  /* 누름 하나(판단 20) — 칸 줄 끝 단추·표시줄 칸·레일·칸 안 `g 9`. how 는 `wdSec.press` 와 같다 */
  function secPress(how, origin){
    var S=window.wdSec;
    if(!strip||!S||!S.press)return false;
    S.press(how||'click', origin||document.getElementById('desk-sec'));
    return true;
  }
  /* 칸 이동이 정확히 `/secretary`(레일 「조수」·메뉴 줄)면 창을 여닫는다. 그 밖의 조수 주소는 칸에 선다 */
  function secClaim(url, how){
    if(!strip||norm(url)!==/*app*/'/secretary')return false;
    return secPress(how==='menu'?'key':'click', null);
  }
  D.sec={press:secPress};
  /* 칸 줄 끝 단추(`desk.render_shell` 이 뼈대를 그린다) — 종, 이름, 낱말이나 볼 것 알약, 단축키. 창이 열린 동안 눌린 꼴(채운 종, 판단 54).
     툴팁 첫 줄은 서버가 그린 「<이름> 창 — 단축키 g 다음 9」, 둘째 줄은 마지막 답(판단 54). 칠하기는 같은 판일 때 건너뛴다(그릴 때마다 부른다).
     표시줄 칸에도 눌린 꼴을 넘긴다 */
  var secPainted='', secTip=null;
  function secDraw(){
    var e=document.getElementById('desk-sec');
    if(!e)return;
    var S=window.wdSec, P=S&&S.pure, b=secState(), up=secWin(), nm=secWord();
    var v=P?P.say(b):{k:'', n:0, t:''}, lb=P?P.label(b, nm, ''):nm, last=P&&P.tipLast?P.tipLast(b):'';
    var was=secPainted;
    if(secTip==null)secTip=e.title||'';
    secPainted=JSON.stringify([up, lb, v, last]);
    if(D.bar&&D.bar.sec)D.bar.sec(up);
    if(was===secPainted)return;
    e.classList.toggle('on', up);
    e.setAttribute('aria-pressed', up?'true':'false');
    e.setAttribute('aria-label', lb);
    e.title=secTip+(last?'\n'+last:'');
    e.setAttribute('data-tip', e.title);   /* 공용 툴팁 상자(키보드 초점)도 같은 글 */
    var ico=e.querySelector('.msr');
    if(ico)ico.classList.toggle('msr--fill', up);
    var pill=e.querySelector('.pill'), sd=e.querySelector('.sd'), sn=e.querySelector('.sn');
    if(pill){
      pill.hidden=!v.t;pill.className='pill '+(v.k==='see'?'new':'ok');pill.textContent=v.t;
      if(v.k==='busy'){ var mk=document.createElement('i'); mk.className='mk ok'; mk.setAttribute('aria-hidden','true'); pill.insertBefore(mk, pill.firstChild); }
    }
    if(sd)sd.hidden=v.k!=='busy';
    if(sn){ sn.hidden=v.k!=='see'; sn.textContent=v.k==='see'?(v.n>99?'99+':String(v.n)):''; }
  }
  /* 셸이 설 때 한 번(boot) — 단추 누름, 상태가 바뀌거나 창을 여닫으면 다시 칠하기 */
  function secBoot(){
    var e=document.getElementById('desk-sec'), S=window.wdSec;
    /* 단추의 누름은 단추가 먼저 받는다 — 공용 스크립트의 `[data-sec]` 누름(문서)보다 앞이라 둘이 함께 돌지 않는다 */
    if(e)e.addEventListener('click', function(x){ x.preventDefault(); secPress(x.detail===0?'key':'click', e); });
    if(S&&S.on)S.on(secDraw);
    window.addEventListener('wd:secwin', secDraw);
  }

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
    try{ return paneable(new URL(a.href)); }catch(e){ return false; }
  }
  /* 칸에 서는 주소인가(링크 요소 없이 주소만으로) — 같은 출처이고 관제소 자리 안 */
  function paneable(x){ return x.origin===location.origin&&!foreign(x); }
  /* 새 탭으로 여는 부름인가 — 대상이 없거나 '_blank' 이고 꼴 글이 비었거나 noopener·noreferrer 낱말뿐(팝업 꼴·이름 붙은 창은 아니다) */
  function tabLike(target, features){
    var tg=target==null?'':String(target).toLowerCase(), ft=features==null?'':String(features).trim().toLowerCase();
    return (tg===''||tg==='_blank')&&(ft===''||/^(noopener|noreferrer)([\s,]+(noopener|noreferrer))*$/.test(ft));
  }
  function isBack(e){
    return !SOLO&&((e.key==='BrowserBack')||(e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&e.key==='ArrowLeft'));
  }
  /* 글을 쓰는 칸인가 — 키 바탕 `isEdit`(web/kbdbase.js)과 같은 규칙이다. 셸 문서는 그 조각을 안 실어 여기 둔다(시험이 두 답을 견준다) */
  function writes(t){
    var el=t&&t.closest&&t.closest('input,textarea,select,[contenteditable]');
    return !!el&&!(el.tagName==='INPUT'&&/^(checkbox|radio)$/i.test(el.type||''));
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
    if(t&&t.next&&t.next.contentWindow===w)take(t);
    if(t&&hook(t, w)){ var was=t.slow; calm(t); t.loading=true; if(was)draw(); }
  };
  /* 실리는 칸이 사람 없이 실렸나 — `plugins/webpush/web/webpush.js` 가 본문 끝에서 묻는다. 다 실린 문서와 칸이 아닌 창은 null */
  D.auto=function(w){
    var t=byWin(w);
    return t&&t.how?t.how==='auto':null;
  };
  /* 실리는 칸이 어떻게 실렸나 — 'open'(연 것)·'back'(되돌리기)·'reload'·'auto', 다 실린 문서와 칸이 아닌 창은 null. 칸 되돌리기는
     `location.replace` 라 브라우저에는 새로 연 꼴이다 — 이슈 화면 탭 맞춤(`flow_view.tab_fit`)이 본문 맨 앞에서 물어 기억한 탭으로 다시
     옮기지 않는다(이슈 #20145 판 3 리뷰 → #20152 판 1 탭 둘). 칸 하나 꼴에서 쉬던 칸이 깨는 길은 뒤로·앞으로뿐이라 'back' 으로 답한다 —
     재는 기록(`stood`)에는 'wake' 그대로 남는다 */
  D.how=function(w){
    var t=byWin(w), how=t&&t.how||null;
    return SOLO&&how==='wake'?'back':how;
  };
  /* 칸 문서에 손잡이를 단다 — 이동 가로채기·뒤로·제출 뒤 착지 표시. 문서 하나에 한 번이고, 이미 달았으면 false.
     `slot.js` 가 없는 같은 출처 문서(안내서 html — 문서 CSP 가 바깥 스크립트를 막는다)는 다 실린 때 landed 가 부른다 */
  function hook(t, w){
    if(w.__wdDeskAdopted)return false;
    w.__wdDeskAdopted=1;
    if(SOLO)soloAdopt(t, w);
    else w.document.documentElement.setAttribute('data-wd-pane', '');      /* `?` 의 칸과 묶음 줄이 서는 표지(설계 7절, `keytable._DESK`) — 셸 없이 연 칸 주소에는 없다 */
    if(D.bar)D.bar.hook(w);                          /* 상태 표시줄(`statusbar.js`) — 화면 손잡이보다 먼저 달려야 열린 판의 Esc 를 먼저 받는다 */
    WP.hookScope(w);                                 /* 이 칸에서 고르면 다른 칸·셸이 따라간다(이슈 #20179 판 6 작업 3) */
    /* 문서가 떠날 때 브라우저는 그 문서만 가려졌다고 알린다 — 셸 값만 보면 화면이 「앞으로 왔다」로 읽고 본 때를 보낸다(`webpush.js`) */
    var doc=w.document, own=Object.getOwnPropertyDescriptor(w.Document.prototype, 'hidden').get;
    function dark(){ return hid(t)||own.call(doc); }
    Object.defineProperty(doc, 'hidden', {configurable:true, get:dark});
    Object.defineProperty(doc, 'visibilityState', {configurable:true, get:function(){ return dark()?'hidden':'visible'; }});
    cover(t);
    /* 앱 창이 가려지고 돌아오는 것은 브라우저가 칸마다 쏜다 — 뒤 칸은 내내 가려져 있었으니 안 들린다 */
    w.addEventListener('visibilitychange', function(e){ if(e.isTrusted&&(!isv(t)||w.__wdDeskGone))e.stopImmediatePropagation(); }, true);
    w.addEventListener('pagehide', function(e){ if(e.isTrusted&&w.__wdDeskGone)e.stopImmediatePropagation(); }, true);          /* 떠났다고 이미 알렸다(take) — iframe 을 걷을 때 두 번 돌지 않게 */
    w.addEventListener('focus', plug);w.addEventListener('blur', plug);w.addEventListener('focus', seen);
    /* 지금 칸 정하기 — 누름은 막지 않아 그대로 먹는다. 기본 동작을 막는 화면(검색 결과 줄)은 눌러도 포커스가 앞 칸에 남아 옮겨 준다 */
    w.addEventListener('pointerdown', function(e){
      if(e.button>2||t.id===frontId)return;
      pick(t);
      setTimeout(function(){ if(t.id===frontId&&!doc.hasFocus())focusSlot(t); }, 0);
    }, true);
    hands(w);
    w.addEventListener('focusin', function(){ entered(t, w); });w.addEventListener('focus', function(){ queueMicrotask(function(){ weigh(t); }); settled(); });
    t.spot=null;
    leaves(w, function(e){ t.spot=e; home=null; });
    ['input', 'change', 'click'].forEach(function(n){ w.addEventListener(n, soon, true); });
    /* 화면이 떠남을 막아(`beforeunload`) 사람이 「머무르기」를 고르면 이동이 없던 일이 된다 — 브라우저가 알려 주지 않으니 시계만 걷는다 */
    w.addEventListener('beforeunload', function(e){ if(e.isTrusted)setTimeout(function(){ if(e.defaultPrevented&&win(t)===w){ calm(t); t.loading=false; t.due=null; unmoved(t); draw(); } }, 0); });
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
       뒤에 돈다. length 도 그 칸 것으로 — 화면은 돌아갈 곳이 있는지 이것으로 보고 없으면 링크로 간다(`wdPane.hookHistory`).
       step 은 false 를 내지 않는다(undefined) — 칸 더미가 모자라도 브라우저 뒤로로 넘기지 않는다(합쳐진 기록의 다른 칸을 걷는다, stepBack 주석) */
    if(!SOLO)WP.hookHistory(w, function(n){ if(win(t)===w)stepBack(t, n); }, function(){ return 1+unwind(t, Infinity).took; });
    /* 같은 문서 push 는 떠나는 자리를 더미(past)에 쌓는다. 실리는 중의 replaceState(`docs_back.js` 가 깊이를 다는 것 등)는 landed 에 맡긴다 —
       여기서 주소를 먼저 옮기면 앞 주소가 더미에 안 쌓인다(`wdPane.hookPush` — 아래 navigate 처리기보다 먼저 단다) */
    if(!SOLO)WP.hookPush(w, function(p){ if(win(t)===w)stack(t, p); }, function(ty){ if(!w.__wdDeskLanded||win(t)!==w)return; moved(t, ty); navGo(t, ty); }, norm, true);          /* 주소가 그대로인 겹침도 자리다 — moved 는 그것을 안 본다 */
    if(!SOLO)navGuard(t, w);
    if(w.navigation&&w.navigation.addEventListener){
      w.navigation.addEventListener('navigate', function(e){
        if(!SOLO)navOut(t, w, e);
        if(w.__wdDeskPass)return;
        if(nologin&&e.formData&&e.cancelable){ e.preventDefault(); locked(); return; }      /* 로그인이 풀려 닿지 않는다 — 보내면 글만 사라진다 */
        /* 셸을 안 거치는 문서 이동(다시 싣기·POST 제출)도 싣는 중이다. 앞서 누른 링크의 새 iframe 이 실리는 중이면 버린다 — 늦게 서서 제출 답과 거기 쓴 글을 덮는다. 못 열면 이 화면을 다시 싣는다 — 제출 주소는 GET 으로 못 연다 */
        if(!e.destination.sameDocument&&!downloading(e)&&(e.navigationType==='reload'||e.formData)){ drop(t); t.mode=null; begin(t, t.url, e.formData?'post':''); if(e.navigationType==='reload')t.how=selfMade(w)?'auto':'reload'; }
        if(!e.cancelable)return;
        if(e.navigationType==='traverse'||e.navigationType==='reload')return;   /* 되돌리기·다시 싣기는 막지 않는다 */
        if(e.destination.sameDocument||e.hashChange||downloading(e))return;
        if(e.formData)return;                                                     /* 폼 제출(POST) — 막을 수 없는 몸통이라 그대로, 착지는 그 칸 */
        var now=Date.now(), url=e.destination.url, x;
        try{ x=new URL(url); }catch(er){ return; }
        if(SOLO){ unmark(); soloNav(t, e, x); return; }
        if(x.origin!==location.origin||apart(url)){ e.preventDefault(); window.open(url, '_blank', 'noopener'); return; }   /* 다른 출처와 출처를 끊은 문서는 칸 밖 */
        if(foreign(x)){                                                          /* 로그인이 풀린 채 보낸 것의 착지 — 칸은 보던 화면 그대로 둔다 */
          unmark();e.preventDefault();
          if(/\/login$/.test(x.pathname))locked();else window.open(url, '_blank', 'noopener');
          return;
        }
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
    }
    hookLayers(w);
    if(SOLO){ doc.addEventListener('DOMContentLoaded', function(){ landed(t); }); return true; }          /* 새 탭 누름·뒤로·묶음 키는 브라우저 것이다 */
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
    /* 화면이 새 탭으로 여는 것(검색 창 Shift+Enter 등 같은 출처 주소의 `window.open(주소,'_blank','noopener')`)도 가운데 클릭처럼 뒤에 낱탭으로
       연다(결정 20156.11) — 안 그러면 앱 창이 하나 더 뜬다. 다른 출처·출처를 끊은 문서·팝업 꼴·이름 붙은 창은 브라우저 그대로. noopener 처럼 null 을 돌려준다 */
    var wopen=w.open;
    w.open=function(url, target, features){
      var x=null;
      if(url!=null&&String(url)!==''&&tabLike(target, features)){ try{ x=new URL(String(url), w.document.baseURI); }catch(e){ x=null; } }
      if(x&&paneable(x)&&!apart(x.href)){ D.open(x.href, 'behind'); return null; }
      return wopen.apply(w, arguments);
    };
    w.addEventListener('keydown', function(e){ if(isBack(e)){ e.preventDefault(); D.back(); } }, true);
    w.addEventListener('keydown', function(e){ unnote(e); groupKey(e, t.el||null); }, true);          /* 묶음·칸 키(설계 6.1) — 상태 표시줄 손잡이(맨 앞 D.bar.hook) 뒤라 열린 판의 Esc 는 그쪽이 먼저 받는다. 옮김 알림은 다음 키에 걷힌다 */
    w.addEventListener('pointerdown', function(e){ unnote(e); closeMenu(false); }, true);          /* 칸을 누르면 탭 메뉴는 닫힌다(메뉴 밖 누름) */
    w.addEventListener('mousedown', function(e){ if(e.button===3)e.preventDefault(); }, true);
    w.addEventListener('mouseup', function(e){ if(e.button===3){ e.preventDefault(); if(!stepBack(t, 1))D.back(); } }, true);        /* 마우스가 있는 칸이다 — 지금 칸은 안 바꾼다(판단 58). 되돌릴 것이 없으면 보던 차례다(이슈 #20682) */
    doc.addEventListener('DOMContentLoaded', function(){ landed(t); });
    return true;
  }

  /* ── 셸 층(이슈 #20485) — 셸 문서에 뜨지만 초점은 칸 안에 있을 수 있는 것들, 위에 뜬 차례. 칸은 다른 문서라 셸의 Esc·바깥 누름 손잡이가 칸 안의 것을
     못 본다. 상태 표시줄 판은 제 손잡이(`D.bar.hook`)가, 탭 메뉴는 초점을 잃으면 스스로 닫는 길이 있어 여기 없다. shut(true) 는 초점을 옮기지 않는다 —
     사람이 이미 칸에 있다. 새 셸 층을 만들면 여기에 더한다 ── */
  function togLayer(id){
    function el(){ return document.getElementById(id); }
    return {on:function(){ var t=el(); return !!(t&&t.checked); },
            shut:function(stay){ var t=el(); t.checked=false; if(!stay)t.focus({preventScroll:true}); }};
  }
  var LAYERS=[
    {on:function(){ var s=window.wdScope; return !!(s&&s.isOpen&&s.isOpen()); }, shut:function(stay){ window.wdScope.close(!!stay); }},           /* 「보는 저장소」 */
    {on:function(){ var v=window.wdView; return !!(v&&v.isPanel&&v.isPanel()); }, shut:function(stay){ window.wdView.closePanel(!!stay); }},     /* 「보기 설정」 */
    togLayer('mtog'), togLayer('fabtog')];          /* 좁은 폭 서랍, 빠른 액션 */
  function layerOn(){ for(var i=0;i<LAYERS.length;i++)if(LAYERS[i].on())return LAYERS[i]; return null; }
  /* 칸 안에 열린 층 — 대화창·행 메뉴·시트·검색 창·뜬 메뉴와 판(`web/keys.js` LAYERED 와 같은 목록), 이슈 목록의 동작 판과 이슈 창 */
  var PANE_LAYER='dialog[open], details.rowmenu[open], html.sw-open, .sheet.on, [role=menu]:not([hidden]), [role=dialog]:not([hidden]):not(dialog)';
  function paneLayer(w){
    try{
      var es=w.document.querySelectorAll(PANE_LAYER);
      for(var i=0;i<es.length;i++)if(es[i].checkVisibility())return true;
      return !!((w._wfPanel&&w._wfPanel.isOpen&&w._wfPanel.isOpen())||(w.wdIssueWin&&w.wdIssueWin.isOpen&&w.wdIssueWin.isOpen()));
    }catch(e){ return false; }
  }
  function bareEsc(e){ return e.key==='Escape'&&!e.isComposing&&e.keyCode!==229&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!e.shiftKey; }
  /* 칸 문서(와 조수 창 문서)의 Esc 와 누름 — Esc 는 먼저(capture) 한 번, 화면이 흘린 뒤(bubble) 한 번 본다 */
  function hookLayers(w){
    function esc(late){
      return function(e){
        var l=bareEsc(e)?layerOn():null;
        if(!l||!escTurn({shell:true, pane:!late&&paneLayer(w), late:late, eaten:e.defaultPrevented}))return;
        e.preventDefault();e.stopImmediatePropagation();
        l.shut(true);
      };
    }
    w.addEventListener('keydown', esc(false), true);
    w.addEventListener('keydown', esc(true));
    w.addEventListener('pointerdown', function(){ var l=layerOn(); if(l)l.shut(true); }, true);          /* 누름은 막지 않는다 — 한 번에 칸에서도 먹는다 */
  }
  /* 초점이 셸에 있는 Esc — 셸 층의 손잡이가 다 돈 뒤(창 bubble)에 본다. 열린 층이 남았으면(탭 꼴에는 서랍·빠른 액션의 Esc 손잡이가 안 실린다) 그 층을
     닫고, 없으면 레일·탭 줄·상태 표시줄에서 앞 칸의 쓰던 자리로 돌아간다. 조수 창과 글 칸의 Esc 는 그쪽 것이고, 칸이 마킹을 켠 동안(`html.marking`)은
     마킹의 것이다 — `web/mark.js` 가 같은 창의 bubble 에 나중에 걸려, 여기서 먼저 막으면 마킹이 안 꺼진다 */
  function shellEsc(e){
    if(!bareEsc(e)||e.defaultPrevented||e.repeat||askBox.open||menuEl)return;
    var l=layerOn(), t=e.target;
    if(l){ e.preventDefault(); l.shut(false); return; }
    if(document.documentElement.classList.contains('marking'))return;
    if(t&&t.closest&&t.closest('#secwin, dialog, input:not([type=checkbox]), textarea, select, [contenteditable]'))return;
    e.preventDefault();focusSlot(nowTab(), true);
  }

  /* ── 셸 키(판단 34) — s(상태 표시줄)는 셸이 하고, 셸에 포커스가 있을 때 g+글자·/·?·p·y·Ctrl+K·Shift 두 번은 앞 칸 문서로 포커스를 옮기고 같은 키를 그 문서에
     다시 쏜다(keys.js 는 isTrusted 를 보지 않는다). 칸 줄의 ←·→·Home·End 는 탭 목록 관례로 칸을 바꾸고 포커스는 칸 줄에 남는다. 나란히에서는 포커스만
     옮기고 Enter·Space 가 부른다(판단 50) — 지나가는 칸마다 지금 칸과 자리를 바꾸면 안 된다 ── */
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
  /* ── 묶음·칸 키(설계 6.1·6.2, 판단 69·70·94·97) — 셸 문서(shellKeys)와 칸 문서(hook)가 같은 함수를 부른다. 받았으면 true.
     tabEl — 키가 난 자리의 탭: 칸 문서면 그 칸의 탭, 셸 문서면 포커스한 탭 줄 탭(없으면 null). 단축키를 끈 사람에게도 먹는다(10절 답 (가) — `_hk` 로
     거르지 않는다, 키 쓴 날만 `_keyActs` 가 없으면 건너뛴다) ── */
  var menuEl=null;          /* 탭 메뉴(설계 6.3, 작업 8 이 채운다) — 떠 있는 동안 셸 키를 안 쓴다 */
  /* 덮개가 떠 있나(판단 95·97) — 셸 확인 창, 탭 메뉴, 상태 표시줄 판, 보이는 칸의 대화창(`?` 겹침 포함) */
  function blocked(){
    return !!((askBox&&askBox.open)||(menuEl&&menuEl.isConnected&&!menuEl.hidden)||(D.bar&&D.bar.isOpen&&D.bar.isOpen())||dialogOn());
  }
  D.blocked=blocked;          /* 조수 고르기 키(web/secwin.js `pick`)가 같은 판정으로 비킨다 */
  /* 키 쓴 날(설계 6.6) — 지금 칸 문서의 키 층이 같은 날 한 번만 보낸다 */
  function used(name){ try{ var w=win(tabById(frontId)||(pickAt&&tabById(pickAt.prev))); if(w&&w._keyActs)w._keyActs.used(name); }catch(e){} }
  function groupKey(e, tabEl){
    if(SOLO||e.isComposing||e.metaKey||blocked())return false;
    var k=e.key, c=e.code||'', d=/^Digit[1-9]$/.test(c)?+c.charAt(5):0, inPane=!!tabEl&&(e.target&&(e.target.ownerDocument||e.target))!==document;
    var to=null, name='';
    /* 묶음 오가기는 그림용 목록(GV)으로 센다 — 빈 칸이 선 묶음은 cur 가 '~pick' 이라 돌아오면 빈 칸이다 */
    if(e.altKey&&!e.ctrlKey&&!e.shiftKey&&d){ to=gNth(GV, d); name='desk:group'; }                            /* Alt+1~8·9(마지막) */
    else if(e.ctrlKey&&!e.altKey&&!e.shiftKey&&(k==='PageDown'||k==='PageUp')){ to=gStep(GV, frontId, k==='PageDown'?1:-1); name='desk:group'; }   /* Shift 는 작업 7 의 옮기기 */
    else if(e.ctrlKey&&!e.altKey&&k==='Tab'){ to=gStep(GV, frontId, e.shiftKey?-1:1); name='desk:group'; }
    else if(e.ctrlKey&&!e.altKey&&!e.shiftKey&&d>=1&&d<=3){ to=L.vis[d-1]||null; name='desk:pane'; }         /* 보이는 칸 왼쪽부터 n번째 */
    else if(e.ctrlKey&&e.shiftKey&&!e.altKey&&(k==='PageDown'||k==='PageUp')){
      /* 한 자리 옮기기(판단 94·104) — 탭 줄에서는 포커스한 탭, 밖에서는 지금 칸. 대상이 빈 칸이면 옮기지 않고 알림(판단 116) */
      var mv=tabEl&&!inPane?tabEl.getAttribute('data-id'):frontId;
      e.preventDefault();e.stopPropagation();
      if(mv==='~pick')note(pickEl, '빈 칸은 옮기지 않는다', '고르거나 Esc 로 그만둔다');
      else moveTab(tabById(mv), k==='PageDown'?1:-1, 'page');
      return true;
    }
    else if(k==='F6'&&!e.ctrlKey&&!e.altKey){
      /* 보이는 칸을 왼쪽부터 → 탭 줄(지금 칸 탭) → 첫 칸. 셸 문서 어디서든(탭 줄 포함) 다음은 첫 칸, 거꾸로는 끝 칸. 빈 칸 판 안이면 빈 칸 자리에서 센다 */
      var here=inPane?tabEl.getAttribute('data-id'):pickBox&&e.target&&e.target.closest&&pickBox.contains(e.target)?'~pick':null;
      var at=here?L.vis.indexOf(here):-1, n=L.vis.length, j=e.shiftKey?(at<0?n-1:at-1):(at<0?0:at+1);
      e.preventDefault();e.stopPropagation();used('desk:pane');
      if(j<0||j>=n){ var f=nowTab(); if(f&&f.el)rove(f); return true; }
      to=L.vis[j];
      if(to===frontId)focusSlot(nowTab(), true);else show(to, 'pane');
      return true;
    }
    else if(countKey(e)){
      /* 지금 묶음의 칸 수(이슈 #20485) — 손잡이 1칸·2칸·3칸을 누른 것과 같다. 초점이 탭 줄이었으면 지금 칸의 탭에, 갈 데를 잃었으면 지금 칸에 둔다 */
      e.preventDefault();e.stopPropagation();
      if(e.repeat)return true;
      used('desk:count');count(countKey(e), '키');
      if(!pickAt&&tabById(frontId)){
        if(tabEl&&!inPane)rove(tabById(frontId));
        else if(!document.activeElement||document.activeElement===document.body)focusSlot(tabById(frontId), true);
      }
      return true;
    }
    if(!name||to==null||!(to==='~pick'&&pickAt||tabById(to)))return false;          /* 묶음이 없거나 그 칸이 없다 — 아무 일 없음 */
    e.preventDefault();e.stopPropagation();used(name);
    if(to===frontId)focusSlot(tabById(to), true);else show(to, 'pane');
    return true;
  }
  var sh={last:0, held:false, other:false};
  function shellKeys(){
    hands(window);
    window.addEventListener('keydown', shellEsc);
    /* 조수 창 문서도 다른 문서다 — 실릴 때마다 단다(`load` 는 안 올라오므로 잡기 단계) */
    var sec=document.getElementById('secwin');
    if(sec)sec.addEventListener('load', function(e){
      try{
        if(e.target.tagName!=='IFRAME')return;
        var w=e.target.contentWindow;
        hookLayers(w);
        /* 칸 수 키(Alt+Shift+1·2·3)는 조수 창 안에서도 먹는다 — 다른 묶음 키는 칸 문서의 것이라 거기 안 닿는다 */
        w.addEventListener('keydown', function(k){ if(countKey(k))groupKey(k, null); }, true);
      }catch(x){}
    }, true);
    document.addEventListener('focusin', function(){ tabAt=0; });
    document.addEventListener('pointerdown', unnote, true);
    document.addEventListener('keydown', function(e){
      unnote(e);                             /* 옮김 알림은 다음 키에 걷힌다 — 그 키가 새 알림을 세우기 전에 */
      if(askBox.open)return;                 /* 확인 창이 선 동안은 창의 것이다 */
      if(e.key==='Shift'){ if(!sh.held){ sh.held=true; sh.other=false; } return; }
      sh.last=0;if(sh.held)sh.other=true;
      if(menuEl)return;                      /* 탭 메뉴가 떠 있는 동안 키는 메뉴 것이다(설계 6.1·6.3) — 셸 키는 안 쓴다 */
      if(e.defaultPrevented||e.isComposing)return;
      if(isBack(e)){ e.preventDefault(); D.back(); return; }
      var tab=e.target&&e.target.closest?e.target.closest('#desk-strip [role=tab]'):null;
      if(groupKey(e, tab))return;
      if(tab&&!e.altKey&&!e.ctrlKey&&!e.metaKey){
        var id=tab.getAttribute('data-id'), all=[].slice.call(strip.querySelectorAll('[role=tab]')), i=all.indexOf(tab), L2=all.length, n=-1;   /* 탭 줄 차례 — 빈 칸 탭도 든다 */
        if((e.key==='F10'&&e.shiftKey)||e.key==='ContextMenu'){ e.preventDefault(); used('desk:menu'); openMenu(id, tab, 'key'); return; }   /* 포커스한 탭의 탭 메뉴(빈 칸 탭은 「그만두기」) */
        if(id==='~pick'&&e.shiftKey&&(e.key==='ArrowLeft'||e.key==='ArrowRight')){ e.preventDefault(); note(tab, '빈 칸은 옮기지 않는다', '고르거나 Esc 로 그만둔다'); return; }   /* 판단 116 */
        if(e.shiftKey&&(e.key==='ArrowLeft'||e.key==='ArrowRight')){ e.preventDefault(); moveTab(tabById(id), e.key==='ArrowLeft'?-1:1, 'arrow'); return; }   /* 포커스한 탭 한 자리 옮기기(판단 104) */
        if(e.key==='ArrowRight')n=(i+1)%L2;
        else if(e.key==='ArrowLeft')n=(i-1+L2)%L2;
        else if(e.key==='Home')n=0;
        else if(e.key==='End')n=L2-1;
        if(n>=0&&all[n]){ var to=all[n].getAttribute('data-id'); e.preventDefault(); if(anyMulti())rove(to==='~pick'?PICK:tabById(to));else show(to,'key'); return; }
        if(e.key==='Enter'||e.key===' '){ e.preventDefault(); if(anyMulti())show(id,'mouse');else focusSlot(tabById(frontId)); return; }
        if(e.key==='Delete'||(e.key==='Escape'&&id==='~pick')){ e.preventDefault(); shut(id); return; }
        /* 1·2·3 — 포커스한 탭 묶음의 칸 수(판단 72). 다른 묶음이면 그 묶음이 먼저 서고, 빈 칸 탭이면 그만둔 뒤 그 묶음의 칸 수(판단 116). 늘리면 빈 칸 목록으로 */
        if(!e.shiftKey&&/^Digit[1-3]$/.test(e.code||'')){
          e.preventDefault();used('desk:count');
          if(id!=='~pick'&&gAt(GV, id)!==gAt(GV, frontId))show(id, 'key');
          count(+e.code.charAt(5), '탭 줄');
          if(!pickAt&&tabById(frontId))rove(tabById(frontId));
          return;
        }
      }
      var c=charOf(e), mod=e.ctrlKey||e.metaKey;
      /* 셸 문서의 글 칸(새 이슈 창 등)에 치는 글자는 글자다(이슈 #20680) — 단축키로 받지도 앞 칸으로 넘기지도 않는다. 한글 자판은 조합 첫 글쇠가
         `isComposing` 이 아니라 위에서 안 걸린다. Ctrl+K 와 줄 간격(Alt)은 글자가 아니라 그대로 간다 */
      if(!mod&&!e.altKey&&writes(e.target))return;
      /* s — 상태 표시줄(#20109)은 셸 것이라 칸으로 넘기지 않는다. 단축키 끔은 앞 칸에 키 층(`_hk`)이 없는 것으로 안다. 반복은 버린다 — 칸에서
         s 를 누르고 있으면 판이 포커스를 쥔 뒤의 반복이 여기로 와 다시 닫는다 */
      if(c==='s'&&!mod&&!e.altKey&&D.bar&&D.bar.here()&&(win(tabById(frontId))||{})._hk){ e.preventDefault(); if(!e.repeat)D.bar.toggle(); return; }
      var fwd=(!mod&&!e.altKey&&(c==='g'||c==='/'||c==='?'||c===';'||((c==='p'||c==='y')&&!e.repeat)))||(mod&&!e.altKey&&!e.shiftKey&&c==='k')
        ||(!mod&&e.altKey&&/^(Equal|Minus|NumpadAdd|NumpadSubtract)$/.test(e.code||''));   /* 대화 줄 간격(#20662) */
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
    /* 탭 오른쪽 클릭 — 탭 메뉴(설계 6.3). 브라우저 메뉴는 막는다. 칩은 제 손잡이가 받는다 */
    strip.addEventListener('contextmenu', function(e){
      var tab=e.target.closest('[role=tab]');
      if(!tab||e.target.closest('.gchip'))return;
      e.preventDefault();
      openMenu(tab.getAttribute('data-id'), tab, 'mouse');
    });
    /* 메뉴 밖을 누르면 닫는다 — 번호 칩은 제 손잡이가 열고 닫는다 */
    document.addEventListener('pointerdown', function(e){
      if(menuEl&&!menuEl.contains(e.target)&&!(e.target.closest&&e.target.closest('.gchip')))closeMenu(false);
    }, true);
    function press(e){
      if(e.defaultPrevented)return;
      var snd=e.type==='click'&&e.target.closest&&e.target.closest('.fab [data-ss-open]');
      if(snd){ fabAct(snd); return; }
      var a=linkOf(e.target);
      if(!a)return;
      if(SOLO&&(e.type!=='click'||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey))return;          /* 새 탭·새 창으로 여는 누름은 브라우저 그대로 */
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
    document.addEventListener('mousedown', function(e){ if(e.button===3&&!SOLO)e.preventDefault(); }, true);
    document.addEventListener('mouseup', function(e){
      if(e.button!==3||SOLO)return;
      var b=e.target.closest&&e.target.closest('#desk-slots [data-id]');          /* 칸에 딸린 줄과 판 */
      e.preventDefault();
      if(!stepBack(tabById(b?b.getAttribute('data-id'):frontId), 1))D.back();
    }, true);
    /* 레일 접기 손잡이(1180 이상). 접힌 레일의 「도구 모두」(`team_menu.js`)도 이 토글을 부른다 — 없으면 스스로 `wd.navfold` 를 지운다 */
    var b=document.querySelector('.dfold');
    if(b)b.addEventListener('click', flip);
    window._navfold={toggle:flip, label:function(){ fold(document.documentElement.classList.contains('navfold')); }};
  }
  /* 빠른 액션(판단 26) — 「새 이슈」는 셸 열의 새 이슈 창을 여닫는다(이슈 #20485 판 2 — 칸은 그대로). 「인박스에 던지기」는 링크 누름, 「맨위로」는 앞 칸, 「화면 보내기」(#20110)는 앞 칸을 찍고 창이 그 칸 안에 선다 */
  function fabAct(a){
    var tog=document.getElementById('fabtog');
    if(tog)tog.checked=false;
    var t=tabById(frontId), w=win(t);
    /* 새 이슈 창(이슈 #20485 판 2) — 셸 열에 창을 여닫는다. 칸은 그대로다 */
    if(a.hasAttribute('data-wd-new')){ var sw=window.wdSecWin; if(sw&&sw.toggleNew){ sw.toggleNew({origin:a, how:'click'}); return; } }
    if(!t)return;                                 /* 빈 칸 동안은 지금 칸에 기대는 빠른 액션을 하지 않는다(설계 3.3) */
    if(a.hasAttribute('data-ss-open')){ shoot(t, w); return; }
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
  /* 이슈 주소는 번호로 찾는다 — 같은 이슈의 탭은 어느 묶음에 있든 하나다(판단 74·86). 그 탭에 쓰던 글이 있으면 옮기지 않고 세운다(10절 물음 1).
     이슈 들머리(`/issues/<번호>` 뿐)는 보던 면 그대로다 */
  function noted(url){
    var x=new URL(url, location.href);
    if(x.origin!==location.origin||(x.pathname+'/').indexOf(base()+'/')!==0)return false;
    if(pickAt)stopPick(false);                   /* 알림 누름도 열기다 — 빈 칸 고르기를 그만둔다 */
    if(secClaim(x.href, 'link'))return true;
    if(SOLO)return soloNoted(norm(x.href));
    var u=norm(x.href), bare=u.split('#')[0], no=gIssueNo(u);
    var t=latest(tabs, function(t){ return no?gIssueNo(t.url)===no:t.url.split('#')[0]===bare; }), keep=no?/^\/issues\/\d+$/.test(u):u===bare;
    if(!t){ spawn(u, gOpenAt(G, frontId), false, 'link'); return true; }
    if(t.url!==u&&!keep){
      if(onlyHash(t, slotHref(u))||!writing(t))go(t, u, 'push');
      else if(!no){ spawn(u, gOpenAt(G, t.id), false, 'link'); return true; }
    }
    else if(t.url===u&&u!==bare){ var w=win(t); if(w)w.dispatchEvent(new w.Event('hashchange')); }   /* 같은 조각을 또 눌렀다 — 화면이 그 자리로 다시 간다 */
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

  /* ── 따로 창(이슈 #20297 설계 3.3·3.2a) — 따로 창이 다시 붙이기에 쓰는 `wdDesk.dock` 과 셸끼리·따로 창과 나누는 `wd-desk` 채널.
     셸 id 는 기동마다 난수, seen 은 이 셸 창이 마지막으로 앞에 있던 때(포커스를 받은 때·놓은 때). 채널 글 꼴은 `web/popout.js` 머리말 ── */
  var deskCh=null, shellId='', seenAt=0, popWait=null;          /* popWait — 따로 창 쪽 답(pop-here·pop-closed·pop-kept)을 기다리는 손잡이(작업 8) */
  function chan(){
    /* 붙이기 — 알림 누름(`noted`)과 같은 규칙으로 칸을 세우고 그 탭을 깜빡이고 알린다. 셸 밖 주소면 false */
    D.dock=function(url){
      var ok=false;
      try{ ok=noted(String(url||'')); }catch(e){ ok=false; }
      if(!ok)return false;
      if(SOLO)return true;                         /* 깜빡일 탭도 알림이 설 탭 밑도 없다 */
      var t=tabById(frontId);
      if(t){ flash(t); note(t.el, '따로 창에서 붙임', ''); }
      return true;
    };
    try{ deskCh=typeof BroadcastChannel==='function'?new BroadcastChannel('wd-desk'):null; }catch(e){ deskCh=null; }
    if(!deskCh)return;
    shellId=Math.random().toString(36).slice(2)+Date.now().toString(36);
    if(document.hasFocus())seenAt=Date.now();
    function mark(){ seenAt=Date.now(); }
    window.addEventListener('focus', mark);window.addEventListener('blur', mark);
    deskCh.addEventListener('message', function(e){
      var m=e&&e.data;
      if(!m||typeof m!=='object')return;
      if(m.base!==base())return;          /* 같은 출처에 접두가 다른 관제소 — 그쪽 따로 창·셸의 글은 받지 않는다(채널 글은 모두 base 를 싣는다) */
      if(m.type==='menu'){ remenu(); return; }          /* 내 메뉴를 저장했다 — 이 창의 레일도 새 메뉴로 */
      if(m.type==='dock-ask'){ deskCh.postMessage({type:'dock-here', id:shellId, base:base(), seen:document.hasFocus()?Date.now():seenAt}); return; }
      if(m.type==='dock'){
        if(m.id!==shellId||typeof m.url!=='string')return;
        D.dock(m.url);
        try{ window.focus(); }catch(x){}          /* 누름이 없는 처리기라 앞으로 못 올 수 있다 — 본 길은 깜빡임과 알림이다(설계 3.3) */
        return;
      }
      if(popWait&&(m.type==='pop-here'||m.type==='pop-closed'||m.type==='pop-kept'))popWait(m);
    });
  }

  /* ── 칸 하나 꼴(solo, 이슈 #20445 판 2) ─────────────────────────────────────────────────────────────────
     뒤로 가기는 브라우저 기록에 맡긴다: 새 화면마다 위층에 `{wdSolo:<칸 id>}` 한 칸을 쌓고, `popstate` 가 오면 그 칸을 앞에 세운다. 칸 안에서 쌓는
     것(시트·`#iw=`·조각·POST 착지)은 브라우저가 합쳐 세므로 그대로 둔다 — 그래서 여기서는 뒤로를 가로채지도 칸의 history 를 갈지도 않는다.
     iframe 을 걷었다 새로 세우면(쉬게 하기·F5) 그 칸이 안에서 쌓았던 기록은 남아서 헛돈다: 뒤로를 눌러도 아무 일이 없고 사건도 안 온다.
     그 칸에 뒤로 서면 그 수만큼 `history.go(-n)` 으로 건너뛴다(soloHop). 칸 기록에 더 드는 것:
       inner — 이 문서 줄이 쌓은 기록 {at: 지금 자리, list: [{url, state, doc}…]}. 0 번은 칸이 처음 선 자리이고 doc 은 앞 자리와 문서가 다르다는
               표시다. 자리는 칸 창의 `navigation.currentEntry.index` 로 맞춘다. 문서가 없으면(쉬는 칸) null
       dead  — 그 칸 자리 뒤에 남은 헛도는 기록 수
       pos   — 그 칸의 위층 기록이 합쳐진 기록에서 몇째인가(모르면 -1). span — 다음 화면까지 그 사이에 쌓인 수(모르면 -1). 이슈 창처럼 칸 안의
               iframe 이 쌓은 것은 inner 에 안 잡혀 이 둘로 센다
       deep  — (기억에만) 적을 때 그 칸이 첫 자리에서 몇 기록 뒤에 서 있었나(soloDepth)
       cut   — 앞으로 갈 길이 끊겼는데 쓰던 글이 있어 남긴 칸. kept 는 그 글을 사람이 두기로 했다 — 다시 묻지도 걷지도 않고, 같은 주소를 열면 그 칸이 선다
       born1 — 누름으로 세웠고 아직 문서가 안 섰다. replay — F5 뒤 문서가 서는 자리에서 다시 쌓을 기록. anchor — 새 iframe 의 지금 자리를 기록에
               아직 안 적었다(안 적으면 그 뒤 칸 안 뒤로가 이 자리에 안 선다) ── */
  var SOLO_KEY='wd.desk.solo', HIST_MAX=50;       /* 기록 상한 — Chrome 은 창 하나에 50칸까지 두고 앞엣것부터 버린다 */
  var HOP_MS=60, GO_MS=50;                        /* 건너뛰기가 지나쳤는지 보는 동안 · 건너뛴 뒤 칸을 싣기까지(실측: go 는 1~6ms, 끝났다는 사건은 없다). 길게 잡으면
                                                     사람이 잇달아 누른 뒤로가 지나친 것으로 읽혀 튕긴다 */
  var hop=null, backAt=0, leaving=false;          /* hop — 막 건너뛴 것 {id, n, at, again: 지나쳐서 돌아가는 중}. backAt — 건너뛴 뒤에 사람이 글쇠나 창의 ←·→ 를 누른 때(없으면 0). leaving — 위층이 셸 밖으로 가는 중 */
  var ousted=false;                               /* 밖의 문서가 지금 기록 자리를 갈아 끼운다(`location.replace`) — 돌아오면 한 칸 앞에 선다 */
  var ASK_SOLO={q:'앞으로 갈 화면에 쓰던 글이 있다 — 옮기면 그 글이 사라진다', yes:'옮기기', no:'그대로 두기'};

  function soloSave(places){
    try{
      sessionStorage.setItem(SOLO_KEY+base(), JSON.stringify({v:VER, front:frontId, tabs:tabs.map(function(t){
        return {id:t.id, url:t.url, rest:t.rest||null, seen:t.seen, inner:t.inner||null, dead:t.dead||0, pos:t.pos, span:t.span,
          deep:t.frame?Math.max(0, soloDepth(win(t))-(ousted&&t.id===frontId?1:0)):0, cut:!!t.cut, kept:!!t.kept,
          place:places&&t.frame?placeOf(t):null};
      })}));
    }catch(e){}
  }
  function soloLoad(){
    try{
      var o=JSON.parse(sessionStorage.getItem(SOLO_KEY+base())||'null');
      return o&&o.v===VER&&Array.isArray(o.tabs)?o:null;
    }catch(e){ return null; }
  }
  function soloNum(v){ return typeof v==='number'&&v>=0?v:-1; }
  /* 위층 제목은 칸 문서의 제목 그대로 — 화면이 스스로 바꾸는 것(이슈 창)도 따라간다(soloLanded) */
  function soloTitle(t){
    var w=win(t), s='';
    try{ s=w&&w.__wdDeskLanded?w.document.title:''; }catch(e){ s=''; }
    if(s)document.title=s;
  }
  function soloRestId(){
    return soloRest(tabs.map(function(t){
      return {id:t.id, rest:t.rest, dirty:writing(t)||unsent(t), loading:t.loading, posts:t.posts, inner:t.inner?t.inner.list.length-1:0};
    }), frontId, SOLO_CAP);
  }
  /* 포커스가 조수 창에 있나 — 있으면 화면을 옮겨도 뺏지 않는다 */
  function soloHeld(){ var a=document.activeElement; return !!(a&&a.closest&&a.closest('#secwin')); }
  function soloShow(t, via){ show(t.id, soloHeld()?'none':via); }

  /* ── 기록 셈 ── */
  /* 칸의 문서가 없어진다 — 안에서 쌓은 것은 이제 헛돈다 */
  function soloLose(t){
    if(t.inner)t.dead=t.span>=0?t.span:Math.max(t.dead||0, t.inner.list.length-1);
    t.inner=null;
  }
  /* 새 iframe 을 세운다 — 앞 칸을 그 자리에서 다시 세우는 것(못 연 칸 「다시 싣기」)이면 뒤에 쌓인 것을 건너뛴다 */
  function soloFresh(t){
    var n=t.inner&&t.id===frontId?t.inner.at:0;
    soloLose(t);
    t.anchor=true;
    if(n)soloHop(t, n);
  }
  function soloHop(t, n){ hop={id:t.id, n:n, at:Date.now()}; backAt=0; history.go(-n); }
  /* 칸 안의 기록이 움직였다 — type 은 navigationType, fresh 는 새 문서가 섰다. 쌓았으면 브라우저가 앞으로 기록을 지웠으니 앞으로 갈 칸도 걷는다.
     가린 칸이 쌓아도 브라우저는 지금 자리 뒤에 잇는다: 지워지는 것은 앞 칸의 앞으로 기록이고, 쌓인 하나는 앞 칸의 뒤에 선다(뒤로 한 번이 안 보이게 지나간다).
     쓰던 글이 있는 칸은 말없이 걷지 않고 남긴다(cut) — 다음에 새 화면으로 갈 때 한 번 묻는다(soloOpen) */
  function soloMark(t, w, type, fresh){
    var i=0, N=t.inner||(t.inner={at:0, list:[]}), old, pushed;
    try{ i=w.navigation.currentEntry.index; }catch(e){ i=N.at; }
    if(i<0)i=0;
    pushed=type==='push'&&i>0;
    old=N.list[i];
    if(pushed)N.list.length=Math.min(N.list.length, i);
    while(N.list.length<i)N.list.push(null);
    N.list[i]={url:norm(w.location.href), state:w.history.state, doc:i>0&&(fresh&&(pushed||type==='replace'||!old)||!pushed&&!!(old&&old.doc))};
    if(fresh&&type==='replace'&&N.list[i+1])N.list[i+1].doc=true;
    N.at=i;
    if(!pushed)return;
    if(t.id===frontId){ t.dead=0;t.span=-1; }
    else{
      old=tabById(frontId);
      if(old)old.dead=(old.dead||0)+1;                                  /* 앞으로 쪽에 있던 몫은 soloPush 가 위층 자리로 깎는다 */
      if(t.span<0)t.span=i-1;                                           /* 제 자리 뒤의 수는 쌓기 전 그대로다 */
    }
    soloDrop(soloAhead().filter(function(x){ x.cut=toss(x); return !x.cut; }));
  }
  function soloAhead(){
    var d=soloStep(tabs.map(function(t){ return t.id; }), frontId, 'push').drop;
    return tabs.filter(function(t){ return d.indexOf(t.id)>=0; });
  }
  function soloDrop(list){
    if(!list.length)return;
    list.forEach(function(t){ calm(t);forget(t);strike(t); });
    tabs=tabs.filter(function(t){ return list.indexOf(t)<0; });
    G=gTidy(tabs, G);
  }
  /* 다시 쌓을 기록 — 지금 자리까지에서 마지막으로 문서가 바뀐 뒤의 것만(앞 문서의 기록은 이 문서가 되살릴 수 없다). 쌓을 것이 없으면 null */
  function soloReplay(N){
    var d=N.at, a;
    while(d>0&&N.list[d]&&!N.list[d].doc)d--;
    a=N.list.slice(d, N.at+1);
    return a.length>1&&a.every(Boolean)?a:null;
  }

  /* ── 칸 문서 ── */
  /* 칸 문서를 받는 맨 앞(머리의 `slot.js` 가 부른 자리) — 화면 스크립트가 돌기 전이라 F5 뒤의 주소·상태·기록이 다시 읽은 문서와 같은 꼴로 보인다 */
  function soloAdopt(t, w){
    var doc=w.document, N=w.navigation, act=N&&N.activation, a=t.replay, type=act&&act.navigationType||'replace', from=tabs.slice(0, tabs.indexOf(t)).filter(function(x){ return !x.kept; }).pop()||null, moved1=false;
    doc.documentElement.setAttribute('data-wd-solo', '');
    t.replay=null;
    if(!t.loading)t.to=norm(w.location.href);
    try{
      if(a&&norm(w.location.href).split('#')[0]===a[a.length-1].url.split('#')[0]){
        w.history.replaceState(a[0].state, '', slotHref(a[0].url));
        /* 지금은 문서 머리라 스크롤이 0 이다 — 브라우저가 앞 칸들의 자리를 0 으로 적어, 뒤로 가면(이슈 창·시트 닫기) 보던 자리가 맨 위로 밀린다. 앞 칸들은 되살리지 않게 둔다 */
        w.history.scrollRestoration='manual';
        for(var k=1;k<a.length;k++)w.history.pushState(a[k].state, '', slotHref(a[k].url));
        w.history.scrollRestoration='auto';
        t.anchor=false;t.dead=0;
        soloDrop(soloAhead());
        a[0].doc=false;
        t.inner={at:a.length-1, list:a};
      }else soloMark(t, w, type, true);
    }catch(e){}
    /* 들어온 곳(`document.referrer`) — iframe 을 셸이 싣고 깨우므로 브라우저 값은 셸 주소다. 화면은 이것으로 앞 화면이 목록인지 보고(대화의 ←, 문서의 「목록」)
       뒤로 갈지 링크로 갈지 정한다(대화의 ← 는 목록이 적어 둔 제 주소와 글자로 견준다 — 그 칸이 살아 있으면 그 칸의 주소를 그대로 준다).
       칸 안에서 옮겨 간 문서(POST 착지)는 브라우저 값이 맞다 */
    moved1=!!t.inner&&t.inner.list.slice(0, t.inner.at+1).some(function(x){ return x&&x.doc; });
    if(!moved1)Object.defineProperty(doc, 'referrer', {configurable:true, get:function(){
      var fw=win(from);
      return from?(fw&&fw.__wdDeskAdopted?fw.location.href:location.origin+slotHref(from.url)).split('#')[0]:'';
    }});
    WP.hookPush(w, function(){}, function(ty){ soloMark(t, w, ty, false); if(w.__wdDeskLanded)moved(t, ty==='push'?'solo':ty); }, norm);
    ['keydown', 'mouseup'].forEach(function(n){ w.addEventListener(n, soloBacked, true); });
    ['click', 'auxclick'].forEach(function(n){ w.addEventListener(n, soloAside); });
  }
  function soloLanded(t){
    var w=win(t), e;
    t.born1=false;
    soloAnchor(t);
    if(!w||!w.__wdDeskLanded)return;
    try{
      e=w.document.querySelector('title');
      if(e)new w.MutationObserver(function(){ if(t.id===frontId&&win(t)===w)soloTitle(t); }).observe(e, {childList:true, characterData:true, subtree:true});
    }catch(x){}
  }
  /* 새 iframe 의 지금 자리를 기록에 적는다 — 합쳐진 기록의 지금 단계에 붙으므로 그 칸이 앞에 섰을 때만 한다 */
  function soloAnchor(t){
    var w=win(t);
    if(!t.anchor||t.id!==frontId||!w||!w.__wdDeskLanded)return;
    t.anchor=false;
    try{ w.history.replaceState(w.history.state, ''); }catch(e){}
  }
  function soloBacked(e){
    if(e.type==='keydown'||e.button===3)backAt=Date.now();          /* 글쇠는 가리지 않는다 — 화면마다 뒤로 가는 글쇠가 다르다(대화의 ←) */
  }
  /* 새 탭·새 창으로 여는 누름은 브라우저 것이다. 칸 주소에서 이어진 링크(`?x=1` 처럼 질의만 있는 것은 아니고 스크립트가 지금 주소로 지은 것)에 칸 표시
     `wdslot` 이 남아 있으면 새 탭이 머리 없는 화면이 되므로 떼고 연다 */
  function soloAside(e){
    var a=linkOf(e.target), x;
    if(e.defaultPrevented||!a)return;
    if(!(e.type==='auxclick'?e.button===1:e.ctrlKey||e.metaKey||e.shiftKey||/^_blank$/i.test(a.target)))return;
    try{ x=new URL(a.href); }catch(er){ return; }
    if(!paneable(x)||!x.searchParams.has('wdslot'))return;
    e.preventDefault();
    window.open(base()+norm(x.href), '_blank', 'noopener');
  }
  /* 그 자리를 갈아 끼우는 이동인가 — 지금 주소의 링크를 누른 것도 브라우저는 replace 라 하지만 화면이 부른 것이 아니다 */
  function soloKind(t, e, url){ return e.navigationType==='replace'&&(!e.userInitiated||!t||norm(url)!==t.url)?'replace':''; }
  /* 칸 문서의 문서 이동(`navigate`) — 가린 칸이 스스로 옮긴 것은 그 칸에서 바꿔 싣고 앞에 세우지 않는다. 새 iframe 으로 싣는다: 가린 칸의
     `location.replace` 는 지금 단계의 기록만 바꿔, 뒤로 가면 브라우저가 옛 주소로 되돌린다 */
  function soloNav(t, e, x){
    var url=x.href, nav=soloKind(t, e, url);
    e.preventDefault();
    if(foreign(x)&&/\/login$/.test(x.pathname)){ locked(); return; }
    var form=e.sourceElement&&(e.sourceElement.tagName==='FORM'?e.sourceElement:e.sourceElement.form), w=form&&win(t);
    /* GET 폼의 이동을 새 칸으로 넘기면 이 문서가 그대로 남는다 — 제출 때 잠근 단추(`web/submit_guard.js`)를 뒤로 올 때를 위해 풀어 둔다. 잠금은 제출 사건에서 건
       setTimeout(0) 이라 같은 창의 setTimeout(0) 으로 불러야 그 뒤에 선다(가짜 pageshow 는 쏘지 않는다) */
    if(w)try{ w.setTimeout(function(){ if(w.wdSubmitGuard)w.wdSubmitGuard.release(); }, 0); }catch(er){}
    setTimeout(function(){
      if(tabs.indexOf(t)<0)return;
      if(t.id===frontId){ D.open(url, 'link', nav); return; }
      if(!paneable(x)||apart(url))return;
      mount(t, norm(url), 'ask');t.mode='swap';draw();
    }, 0);
  }

  /* ── 옮기기 ── */
  /* 칸에 못 서는 문서(다른 출처·출처를 끊은 문서·이 콘솔 밖)는 위층 창째 간다 */
  function soloLeave(url, nav){
    leaving=true;
    setTimeout(function(){ leaving=false; }, 0);
    if(nav==='replace')location.replace(url);else location.assign(url);
    return null;
  }
  function soloOpen(url, how, nav){
    var abs=/^[a-z][a-z0-9+.-]*:/i.test(url), x=new URL(abs?url:base()+rel(url), location.origin), u=norm(x.href), t=tabById(frontId), act, ahead;
    if(how==='behind'){ window.open(paneable(x)?base()+u:x.href, '_blank', 'noopener'); return null; }
    if(!paneable(x)||apart(x.href))return soloLeave(x.href, nav);
    act=soloAct(t.url, u, nav);
    if(t.born1&&t.loading&&empty(t))act='swap';                          /* 아직 안 선 화면에서 또 옮겼다 — 브라우저도 서지 않은 화면은 기록에 안 남긴다 */
    else if(act==='swap'&&nav!=='replace'&&tossHeld(t))act='push';        /* 같은 메뉴를 또 눌렀는데 쓰던 글이 있다 — 그 칸은 두고 새로 연다. 거르기 칸·GET 폼 입력은 글이 아니다 — 셸 없는 화면도 같은 주소를 또 열면 그냥 새로 읽는다 */
    if(act==='hash'&&!onlyHash(t, slotHref(u)))act='push';
    if(act==='swap'){ go(t, u, 'swap'); draw(); if(!soloHeld())focusSlot(t); return t.id; }
    if(act==='hash'){ soloHash(t, u); return t.id; }
    ahead=soloAhead();
    if(ahead.some(toss)){
      ask(function(){ soloPush(u, how); }, function(){ soloKeep(ahead); }, ASK_SOLO);
      return null;
    }
    return soloPush(u, how);
  }
  /* 「그대로 두기」 — 길이 끊긴 칸은 앞으로 가도 안 선다. 차례 맨 앞으로 빼 두어 다시 묻지 않고, 같은 주소를 열면 그 칸을 세운다(soloPush) */
  function soloKeep(list){
    var k=list.filter(function(x){ return x.cut&&tabs.indexOf(x)>=0&&toss(x); });
    if(!k.length)return;
    k.forEach(function(x){ x.kept=true; });
    tabs=k.concat(tabs.filter(function(x){ return k.indexOf(x)<0; }));
    draw();
  }
  /* 칸 안 조각 이동 — 화면의 링크를 누른 것과 같이 그 칸이 스스로 쌓는다 */
  function soloHash(t, u){
    var w=win(t);
    try{ w.__wdDeskPass=1; w.location.assign(slotHref(u)); }
    finally{ try{ w.__wdDeskPass=0; }catch(e){} }
    if(!soloHeld())focusSlot(t);
  }
  function soloPush(u, how){
    var was=tabById(frontId), t, n;
    soloDrop(soloAhead());
    while(tabs.length>=HIST_MAX&&(n=tabs.filter(function(x){ return !x.kept; })[0])!==was&&!losing(n))soloDrop([n]);          /* 브라우저가 버린 기록의 칸 — 돌아갈 길이 없다 */
    t=tabs.filter(function(x){ return x.kept&&x.url===u; })[0];
    if(t){                                                              /* 쓰던 글을 두기로 한 그 화면이다 — 새로 싣지 않고 다시 길에 세운다 */
      tabs=tabs.filter(function(x){ return x!==t; }).concat(t);
      t.cut=t.kept=false;t.dead=0;t.span=-1;t.inner=null;t.anchor=true;t.born=++clock;
    }else{
      t=create(u, tabs.length);
      t.born=++clock;t.born1=true;
      mount(t, u, 'ask');
    }
    try{ history.pushState({wdSolo:t.id}, '', base()+topOf(u)); }catch(e){}
    n=history.length;
    if(n>=HIST_MAX)tabs.forEach(function(x){ x.pos=-1; });              /* 앞엣것이 버려져 자리가 밀린다 — 이제 자리로는 못 센다 */
    else t.pos=n-1;
    if(was){
      was.span=was.pos>=0&&t.pos>was.pos?t.pos-was.pos-1:-1;
      was.dead=was.span>0?Math.min(was.dead||0, Math.max(0, was.span-(was.inner?was.inner.at:0))):0;          /* 깬 칸에서 앞으로를 눌러 헛도는 칸에 선 채 떠났다 */
      if(was.inner)was.inner.list.length=was.inner.at+1;                /* 칸 안에서 뒤로 온 채 새 화면으로 갔다 — 그 앞쪽은 브라우저가 지웠다 */
    }
    soloShow(t, how);
    soloAnchor(t);
    return t.id;
  }
  /* 새 화면으로 열었는데 내려받기였다 — 보던 화면으로 돌아간다 */
  function soloUndo(t){
    if(t.id!==frontId||!t.born1){ draw(); return; }
    history.back();
  }
  /* 위층 기록이 움직였다 — 뒤로·앞으로 */
  function soloPop(){
    var st=history.state, id=st&&typeof st.wdSolo==='string'?st.wdSolo:'', t=id?tabById(id):null, was=tabById(frontId), h=hop, back;
    if(st&&!id){ if(typeof st.wdNav==='number')passBy(); return; }        /* 「탭으로」가 쌓은 칸은 지나가고(이슈 #20682), 셸의 다른 스크립트가 쌓은 칸은 둔다 */
    hop=null;
    if(h&&h.id===frontId&&id!==frontId&&Date.now()-h.at<HOP_MS&&!backAt){          /* 헛도는 수를 많이 셌다 — 한 화면을 건너뛰었으니 돌아간다 */
      was.dead=h.n-1;
      hop={id:h.id, n:0, at:0, again:true};
      history.go(h.n);
      return;
    }
    if(h&&h.again&&t&&t===was&&t.dead>0){ soloHop(t, t.dead); sync(); return; }          /* 제자리로 돌아왔다 — 하나 적게 다시 건너뛴다 */
    if(t&&t===was){ sync(); return; }
    if(!t){                                                              /* 모르는 칸(기억이 지워졌거나 주소 줄에서 조각만 고쳤다) — 그 주소로 새로 세운다 */
      t=create(norm(location.href), was?tabs.indexOf(was)+1:tabs.length);
      mount(t, t.url, 'ask');
      if(id)t.how='back';                                                /* 상태가 있으면 기록에서 온 것이다 — 새로 연 것으로 읽히지 않게 */
    }
    back=was&&tabs.indexOf(t)<tabs.indexOf(was);
    if(back&&t.dead>0)soloHop(t, t.dead);                                /* 먼저 부른다 — 아래에서 칸이 깨어 실리는 사이에 끝난다 */
    if(was&&was.born1&&!was.loading&&empty(was))soloDrop([was]);         /* 내려받기로 끝난 빈 칸 */
    soloShow(t, 'pane');
    soloAnchor(t);
  }
  /* 알림을 눌렀다·따로 창을 다시 붙인다 — 새 화면으로 연다. 이미 그 화면이면 옮기지 않는다(이슈 들머리는 보던 면 그대로) */
  function soloNoted(u){
    var t=tabById(frontId), bare=u.split('#')[0], no=gIssueNo(u), w;
    if(t&&(t.url===u||(/^\/issues\/\d+$/.test(u)&&gIssueNo(t.url)===no))){
      w=win(t);
      if(t.url===u&&u!==bare&&w)w.dispatchEvent(new w.Event('hashchange'));          /* 같은 조각을 또 눌렀다 — 화면이 그 자리로 다시 간다 */
      if(t.fail)retry(t);
      return true;
    }
    soloOpen(u, 'link');
    return true;
  }

  /* ── 뜨기 ── */
  /* 기억에서 지나온 화면의 차례를 세우고 `history.state.wdSolo` 로 앞 칸을 고른다. 앞 칸만 싣고 나머지는 쉰다 — 뒤로 가서 설 때 깬다. 상태가 없으면 새로
     들어온 것이다(주소를 열었거나 셸 밖에서 링크로 왔다): 떠날 때의 앞 칸 다음에 새 칸을 세운다. */
  function soloBoot(){
    var o=soloLoad(), st=history.state, id=st&&typeof st.wdSolo==='string'?st.wdSolo:'', fr=null, n=0, N, nav='', again='', act=null, from;
    ((o&&o.tabs)||[]).forEach(function(r){
      if(!r||typeof r.url!=='string'||typeof r.id!=='string'||tabById(r.id)||apart(r.url))return;
      var t=create(norm(r.url), tabs.length, r.id, +r.seen||0), m=/^t(\d+)$/.exec(r.id);
      t.rest=r.rest||r.place||{url:t.url, anchor:{y:0}, open:[]};
      t.pos=soloNum(r.pos);t.span=soloNum(r.span);t.dead=+r.dead||0;t.cut=!!r.cut;t.kept=!!r.kept;
      if(o.front===t.id)n=Math.max(0, +r.deep||0);
      t.inner=r.inner&&Array.isArray(r.inner.list)&&r.inner.list.length&&r.inner.at>=0&&r.inner.at<r.inner.list.length?r.inner:null;
      t.pen=left(t);
      if(m&&+m[1]>=nextNo)nextNo=+m[1]+1;
      if(t.seen>clock)clock=t.seen;
    });
    try{ nav=performance.getEntriesByType('navigation')[0].type; }catch(e){}
    try{ act=navigation.activation; }catch(e){}
    fr=id?tabById(id):null;
    if(!fr){
      frontId=o&&tabById(o.front)?o.front:null;
      if(frontId)soloDrop(soloAhead());
      fr=create(target, tabs.length);
      if(nav==='navigate'&&history.length<HIST_MAX)fr.pos=history.length-1;          /* 새로 들어온 자리만 맨 끝이다 — 다시 읽기·뒤로로 섰는데 기억이 없으면 모른다 */
      from=tabById(frontId);
      if(from)from.span=from.pos>=0&&fr.pos>from.pos?fr.pos-from.pos-1:-1;
    }
    frontId=fr.id;N=fr.inner;
    tabs.forEach(function(t){ if(t!==fr)soloLose(t); });
    /* 앞 칸 — 안에서 쌓은 기록이 있었으면 건너뛰고, 문서가 설 때 다시 쌓는다(soloAdopt). 건너뛸 수는 떠날 때 선 자리(deep)이고,
       그 자리로 돌아온 것이 확실할 때만 쓴다: 떠날 때의 앞 칸이 아닌 칸에 섰거나(밖에서 여러 칸을 한꺼번에 옮겼다) 앞으로 가기로 들어왔으면 0 이다 */
    fr.inner=null;fr.anchor=true;
    if(!N||fr.id!==o.front||(nav==='back_forward'&&act&&act.from&&act.from.index>=0&&act.from.index<act.entry.index))n=0;
    if(N){
      fr.dead=Math.max(fr.dead||0, n, fr.span);
      if(n)fr.replay=soloReplay(N);
    }
    fr.place=fr.rest;fr.rest=null;
    arrange();fold(folded());
    try{
      if(nav==='reload')again=sessionStorage.getItem(AUTO)==='desk'?'auto':'reload';
      else if(nav==='back_forward')again='back';
      if(sessionStorage.getItem(AUTO)==='desk')sessionStorage.removeItem(AUTO);
    }catch(e){}
    function first(){
      var p=fr.place;
      if(tabs.indexOf(fr)<0||fr.frame)return;
      mount(fr, fr.url);
      fr.place=p;
      if(again)fr.how=again;
      if(fr.id===frontId)show(fr.id, soloHeld()?'none':'mouse');
    }
    if(n){ soloHop(fr, n); sync(); setTimeout(first, GO_MS); }else first();
    wayStart();window.addEventListener('popstate', soloPop);
    ['keydown', 'mouseup'].forEach(function(k){ document.addEventListener(k, soloBacked, true); });
    /* 조수 창에 포커스가 있을 때 레일을 누르면 포커스를 안 옮긴다 — 화면만 바뀌고 쓰던 자리가 남는다 */
    document.addEventListener('mousedown', function(e){
      var a=e.button===0&&soloHeld()&&linkOf(e.target);
      if(a&&a.closest('aside.drawer'))e.preventDefault();
    });
    /* 위층 창을 옮기는 스크립트·링크(`top.location`·`target=_top` — 이슈 창의 「화면째」)도 새 화면이다. 셸을 끄는 주소(`desk=0`)와 셸 스스로 떠나는 것은 그대로 둔다 */
    if(window.navigation&&navigation.addEventListener)navigation.addEventListener('navigate', function(e){
      var x, ty=e.navigationType;
      if(ty==='traverse'){ if(e.userInitiated)backAt=Date.now(); return; }          /* 창의 ←·→ 를 눌렀다 — 셸이 부른 `history.go` 와 가른다(soloPop) */
      if(!e.destination.sameDocument)ousted=ty==='replace';
      if(leaving||!e.cancelable||e.destination.sameDocument||e.hashChange||e.formData||downloading(e)||(ty!=='push'&&ty!=='replace'))return;
      try{ x=new URL(e.destination.url); }catch(er){ return; }
      if(!paneable(x)||apart(x.href)||x.searchParams.get('desk')==='0')return;
      e.preventDefault();ousted=false;
      ty=soloKind(tabById(frontId), e, x.href);
      setTimeout(function(){ D.open(x.href, 'link', ty); }, 0);
    });
  }

  /* ── 뜨기(판단 17·21·35) ── */
  function boot(){
    var b=document.body;
    if(!b||!b.classList.contains('desk'))return;
    SOLO=D.solo=b.hasAttribute('data-desk-solo');
    target=norm((b.getAttribute('data-desk-target')||'/').split('#')[0]+location.hash);   /* 조각(`#L10`·`#dec`)은 서버에 안 간다 — 여기서 잇는다 */
    brand=document.title;
    /* 셸은 고운 포인터·폭 768 이상에서만 선다(앱 창이든 브라우저 탭이든, 결정 20433.1) — 하나라도 아니면 지금 화면으로 한 번 갈아탄다(갈림길 2) */
    var fit=false;
    try{ fit=matchMedia('(pointer:fine)').matches&&innerWidth>=768; }catch(e){ fit=false; }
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
    alive();
    seq=b.getAttribute('data-fresh-seq')||'';bootId=b.getAttribute('data-fresh-boot')||'';floor=+seq||0;
    build();
    if(SOLO){ secBoot();soloBoot();bootEnd();return; }
    var o=load();
    if(o){
      var keep=restorable(o.tabs, menu);
      for(var i=0;i<keep.length;i++){
        var r=keep[i];
        if(tabById(r.id))continue;
        var t=create(norm(r.url), tabs.length, r.id, +r.seen||0);
        t.rest=r.rest||null;t.place=r.place||null;
        if(Array.isArray(r.back))t.back=r.back.filter(function(u){ return typeof u==='string'; }).map(norm).slice(-BACK_MAX);
        var m=/^t(\d+)$/.exec(r.id);
        if(m&&+m[1]>=nextNo)nextNo=+m[1]+1;
        if(t.seen>clock)clock=t.seen;
      }
    }
    secBoot();
    var fr=tabs.length?tabById(o.front)||tabs[0]:create(target, 0);
    frontId=fr.id;
    /* 묶음 — 판 2 기록은 그대로(묶음 id 는 안 읽고 첫 칸으로 다시 지어 겹치지 않는다), 판 1 기록은 고른 칸을 한 묶음으로(설계 3.4). 깨진 것은 gTidy 가 바로잡는다 */
    if(o)G=o.v===1?gFromOld(tabs, o):gTidy(tabs, (Array.isArray(o.groups)?o.groups:[]).map(function(g){ return g&&{ids:g.ids, away:g.away, cur:g.cur}; }));
    /* 배치 먼저 — 보이는 칸은 쉬게 두지 않는다 */
    arrange();fold(folded());
    /* 상한을 넘긴 채 새로 읽혔으면(쓰는 중이라 남겼던 칸들) 싣기 전에 쉬게 한다 */
    cap();
    tabs.forEach(function(x){ if(!x.rest&&!x.frame)mount(x, x.url); });
    show(fr.id,'none');
    /* 셸을 새로 읽어 다시 실리는 칸이다 — 사람이 읽었나(reload), 셸이 스스로 읽었나(auto) */
    var again=null;
    try{
      if(performance.getEntriesByType('navigation')[0].type==='reload')again=sessionStorage.getItem(AUTO)==='desk'?'auto':'reload';
      if(sessionStorage.getItem(AUTO)==='desk')sessionStorage.removeItem(AUTO);
    }catch(e){}
    if(again)tabs.forEach(function(x){ if(x.loading)x.how=again; });
    /* 새로 읽기가 아니라 다른 주소로 들어왔다 — 위층에 적었던 앞 칸 주소와 견준다 */
    var ni=navLoad();
    if(ni<0&&target!==norm(topOf(fr.url)))D.open(target, 'link');          /* 보던 차례에 든 칸으로 왔으면 그 자리가 정한다 */
    navStart(ni);
    bootEnd();
  }
  /* 칸이 선 뒤 셸의 손잡이를 단다 — 두 꼴이 같다 */
  function bootEnd(){
    shellKeys();shellPress();notes();chan();
    /* 창을 닫거나 새로 읽을 때 — 쓰던 칸이 하나라도 있으면 브라우저가 묻게 하고(판단 24 — 닫은 보내기 창에 남은 글은 새로 읽어도 돌아오고, 셸 밖에서도 안 묻는다), 살아 있는 칸의 자리를 적는다(새로 읽으면 돌아온다) */
    window.addEventListener('beforeunload', function(e){
      save(true);
      if(tabs.some(tossing)){ e.preventDefault(); e.returnValue=''; }
    });
    document.addEventListener('visibilitychange', plug);
    window.addEventListener('focus', plug);window.addEventListener('blur', plug);leaves(window, function(e){ home=e; });
    /* 칸 자리의 폭이 바뀌었다(창, 레일 접기) — 다음 프레임에 배치를 다시 맞춘다(판단 62) */
    var frame=0;
    new ResizeObserver(function(){
      cancelAnimationFrame(frame);
      frame=requestAnimationFrame(function(){
        var was=L.vis.join();
        arrange();draw();reveal(nowTab());          /* 폭이 줄면 지금 묶음이 탭 줄 밖으로 밀린다(판단 112) */
        if(L.vis.join()!==was){ save();cap(); }
      });
    }).observe(slots);
    strip.addEventListener('scroll', function(){ requestAnimationFrame(edges); }, {passive:true});
    poll(true);
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
