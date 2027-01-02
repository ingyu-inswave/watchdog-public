/* 폰 단계 껍데기(이슈 #20200 판 2) — 탭마다 단계 더미를 두고 단계마다 칸(iframe) 하나를 세우는 위층 문서의 스크립트.
   자산은 `PANE_JS + STAGEBACK_JS + STAGE_JS` 를 이어 붙인 하나다(`ui.STAGE_JS_URL` — 요청이 늘지 않는다). 공용 판정은 `window.wdPane.pure`,
   `#dec` 부모 표와 같은 이슈 형제 면은 `window.wdStage.pure`(stageback.js)를 그대로 쓴다.
   `S.pure` 는 DOM 없는 판정이다 — tests/test_stage_js.py 가 node 로 `window` 하나만 두고 싣는다. 그래서 싣는 때에 DOM·브라우저 전역을 만지지
   않고(`window.WD_BASE` 도 부를 때 읽는다), 단계 지도는 인자 `info(url) -> {level, parent, tab}` 로 받는다(껍데기 몸의 JSON 에서 작업 6 이 짓는다).
   손맛 값은 머리 상수 `T` 하나에서만 읽는다 — `esqFeel.K` 가 있으면 그 값, 없으면(node 시험) 같은 기본값. */
(function(){
  var S=window.wdStageShell=window.wdStageShell||{};
  var own=Object.prototype.hasOwnProperty;
  var K=(window.esqFeel&&window.esqFeel.K)||{};
  function kv(name, dflt){ return K[name]!=null?K[name]:dflt; }

  /* ── 머리 상수(판단 8~11·54, decisions.md 9절) ──
     band 왼쪽 끌기 띠(px) · recede 아래 칸 물러남(폭의 비) · dim 아래 칸 어둡게 · fade 탭 바꿈(ms) · slow/lost 느림 안내·못 불러옴(ms) ·
     cap 살아 있는 칸 상한 · hist 이력 칸 갈래 기본(작업 1 실측: 누름 없이 쌓은 칸은 Chrome 뒤로가 건너뛰어 'tap') ·
     inEase 들어옴 · outEase 나감 · slop 방향 판정(px) · swipe 넘김(폭의 비) · flingV 튕김(px/s) · flingMin 튕김 바닥(px) ·
     dur 들어옴(ms) · spring 놓은 뒤 스프링 · eat 끌기 뒤 click 먹기(ms) · kbd 자판 판정(가장 큰 높이에서 이만큼 넘게 줄면, px — 판 3 정한 것 6) ·
     sweep 제 기록 칸이 있는 칸의 되감기를 위층 popstate 에 딸려 온 것으로 치는 때(ms, `dragged`) · note 알림 줄이 떠 있는 때(ms) · noteFade 알림 줄 나타남·사라짐(ms — `stage.css` `#sg-note` 의 `--sg-note-fade`) */
  var T={band:32, recede:0.3, dim:0.24, fade:150, slow:3000, lost:20000, cap:8, hist:'tap', kbd:120, sweep:1000, note:2400, noteFade:200,
         inEase:'cubic-bezier(0.05,0.7,0.1,1)', outEase:'cubic-bezier(0.2,0,0,1)',
         slop:kv('slop', 8), swipe:kv('swipe', 0.5), flingV:kv('flingV', 120), flingMin:kv('flingMin', 60),
         dur:kv('dur', 300), spring:kv('spring', {stiffness:420, ratio:0.92, restDelta:0.5, restSpeed:4}), eat:kv('eat', 450)};
  S.T=T;

  var OVERLAY_KEYS=['esqSheet','fab','sw','tm','rsv','ss','sheet','pick','iw','np','ask','bk','pv'];   /* 제 이력 칸을 쌓는 겹침(판단 52) — noteover.js 는 칸 안에서 안 쌓는다 */
  /* 겹침별 「지금 열려 있다」 표지 — 정본은 web/stageback.js 의 `LAYERS` 다(껍데기 없는 화면의 뒤로 단추도 같은 표를 본다, 이슈 #20835) */
  var OPEN_SEL=((window.wdStage||{}).pure||{}).LAYERS||{};

  /* ── 작은 도우미 ── */
  function urlOf(x){ return typeof x==='string'?x:(x&&x.url)||''; }
  function pathOnly(u){ return String(u||'').split(/[?#]/)[0]||'/'; }
  function isDirty(dirty, e){
    if(!e)return false;
    if(typeof dirty==='function')return !!dirty(e);
    return !!(dirty&&e.id!=null&&own.call(dirty, e.id)&&dirty[e.id]);
  }
  function tabRoots(tabs){
    var WP=window.wdPane, mp=WP&&WP.pure&&WP.pure.menuPath, out=[], i;
    for(i=0;i<(tabs||[]).length;i++)out.push(mp?mp(tabs[i]):(typeof tabs[i]==='string'?tabs[i]:(tabs[i]&&tabs[i][0])||''));
    return out;
  }
  /* 앱 주소에 표지 질의 하나 — 조각 앞에, 이미 있으면 그대로 */
  function mark(url, key, hash, base){
    var u=String(url||''), i=u.indexOf('#'), h=String(hash||'');
    if(i>=0){ if(!h)h=u.slice(i); u=u.slice(0, i); }
    if(h&&h.charAt(0)!=='#')h='#'+h;
    if(!new RegExp('[?&]'+key+'=1(&|$)').test(u))u+=(u.indexOf('?')>=0?'&':'?')+key+'=1';
    return String(base||'')+u+h;
  }

  /* ── 순수 판정 ── */

  /* 「메뉴」 칸의 열쇠(이슈 #20682) — 하단 탭이 아닌 메뉴 화면은 뿌리 경로마다 제 더미를 둔다: `menu:<경로>`. 맨 `menu` 는 옛 껍데기가 적어 둔 더미다 */
  function isMenu(key){ return key==='menu'||String(key||'').indexOf('menu:')===0; }
  function menuKey(url){ return 'menu:'+pathOnly(url); }
  /* 탭 열쇠 → 그 첫 단계의 앱 경로 */
  function rootOf(key){ return isMenu(key)?String(key).slice(5)||'/':key; }

  /* 본 차례(이슈 #20682) — 앞으로 가며 from 탭에서 to 탭으로 옮긴 뒤의 차례. 오래된 것부터고 지금 탭은 안 든다. 같은 탭은 한 번만 */
  function visit(order, from, to){
    var out=(order||[]).filter(function(k){ return k!==from&&k!==to; });
    out.push(from);
    return out;
  }
  function deepOf(stacks, k){ return ((stacks&&stacks[k])||[]).length; }
  /* 더미에서 뒤로가 검색 창에 한 번 더 설 칸 수(이슈 #20682) — 검색에서 고른 결과로 떠난 칸(`again`)과 되살린 검색이 서 있는 칸(`held`).
     top 이면 지금 탭의 더미다: 맨 칸의 `again` 은 뒤로로 드러난 것이 아니라 안 센다 */
  function finds(s, top){
    var n=0, i, e;
    for(i=0;i<(s||[]).length;i++){ e=s[i]; if(e&&(e.held||(e.again&&(!top||i<s.length-1))))n++; }
    return n;
  }
  /* 이 탭 첫 단계 아래로 남은 단계 수 — 본 차례의 더미 깊이 합 + 맨 밑이 집 탭이 아니면 1(집 첫 단계로 나갈 칸). 더미가 없는 탭은 안 센다.
     뒤로가 검색 창에 서는 몫(`finds`)도 여기 든다 */
  function below(order, stacks, cur, home){
    var n=0, base=null, i, k, d;
    for(i=0;i<(order||[]).length;i++){
      k=order[i]; d=deepOf(stacks, k);
      if(!d||k===cur)continue;
      if(base===null)base=k;
      n+=d+finds(stacks[k]);
    }
    return n+finds(stacks&&stacks[cur], true)+((base===null?cur:base)!==home?1:0);
  }

  /* 껍데기가 쌓아 둘 이력 칸 수(시제품 need()) — 이 탭의 깊이−1, 그 아래로 남은 단계 수(`below`), 아래가 없는 첫 단계면 지킴 칸 1.
     뒤로 한 번마다 꼭 하나씩 준다 — 뒤로는 누름이 없어 모자란 칸을 못 쌓는다 */
  function need(depth, below, guard){
    return (depth-1)+below+(below===0&&depth===1&&guard?1:0);
  }

  /* 뒤로 한 번이 가는 곳(판단 12·55, 이슈 #20682) — 위에서부터 첫 맞는 줄: 겹침 닫기 → 이 탭 아래 단계 → 앞에 보던 탭(보던 단계 그대로) →
     집 탭 첫 단계 → 지킴 칸 알림 → 앱 밖 */
  function ladder(st){
    st=st||{};
    if(st.overlay||st.held)return 'overlay';
    if(st.depth>1)return 'pop';
    if(st.prev)return 'prev';
    if(!st.onHome)return 'home';
    if(st.guard)return 'hint';
    return 'leave';
  }

  /* 기록 칸이 모자라 폰의 뒤로가 이 단계를 건너뛰나 — 누름 없이 선 단계는 다음 누름까지 칸을 못 쌓는다. end 는 더 갈 곳이 없는 자리다(지킴 칸은 모자라도 된다) */
  function owes(hist, need, end){ return !end&&hist<need; }

  /* 칸 안 이동 규칙(판단 42·43) — from 은 지금 칸의 앱 주소(글 또는 {url}), to 는 갈 곳 {url, other}(other: 다른 출처) 또는 앱 주소 글,
     nav 는 push|replace|form|reload|blank, info(url) 는 단계 지도 {level, parent, tab}(tab: 그 화면 사슬의 뿌리가 탭 뿌리면 그것, 아니면 'menu').
     → {act:'out'}(칸 밖·다른 출처·새 창) · {act:'land'}(폼·다시 읽기 — 같은 칸) · {act:'replace'}(스크립트 replace, 같은 경로의 질의·조각만 다름,
     같은 이슈 형제 면) · {act:'tab', tab}(단계 1 탭 뿌리) · {act:'menu'}(단계 1 탭 밖) · {act:'push'}(단계 2 이상 — 다른 이슈·/code 마디 누름 포함) */
  function route(from, to, nav, info){
    var tu=urlOf(to), fu=urlOf(from), ti=(info&&info(tu))||{}, fp=pathOnly(fu), tp=pathOnly(tu);
    var other=!!(to&&typeof to==='object'&&to.other), WS=window.wdStage&&window.wdStage.pure;
    if(nav==='blank'||other||!ti.level)return {act:'out'};
    if(nav==='form'||nav==='reload')return {act:'land'};
    if(nav==='replace'||fp===tp)return {act:'replace'};
    if(WS&&WS.sibling&&WS.sibling(tp, fp))return {act:'replace'};
    if(ti.level===1)return ti.tab&&ti.tab!=='menu'?{act:'tab', tab:ti.tab}:{act:'menu'};
    return {act:'push'};
  }

  /* 새 창으로 열라는 관제소 주소를 앱 안 단계로 여나(이슈 #20682) — o 는 {url 앱 주소, other 다른 출처나 접두 밖, target 창 이름(없으면 새 창 —
     `window.open(주소)`), features `window.open` 의 창 꼴(noopener·noreferrer 말고 있으면 팝업이다), download, mod 보조 글쇠나 다른 단추}, raw 는 단계 지도의 원본 응답 목록(`stages._RAW_JS`). 칸에 못 서는 문서(단계 0)와
     지도가 모르는 주소(code-server·팀 포털로 넘기는 `/o` 등), 그림·파일 원본, 내려받기(`dl=1`), 이름 붙은 창은 그대로 새 창이다 */
  function inApp(o, info, raw){
    var u=urlOf(o), t=String(o.target==null?'':o.target).toLowerCase(), f=String(o.features==null?'':o.features).trim(), p=pathOnly(u), s, i;
    if(!u||o.other||o.download||o.mod||(t&&t!=='_blank')||/[?&]dl=1(?:[&#]|$)/.test(u))return false;
    if(f&&!/^(noopener|noreferrer)([\s,]+(noopener|noreferrer))*$/i.test(f))return false;
    s=(info&&info(u))||{};
    if(!s.level||s.unknown)return false;
    for(i=0;i<(raw||[]).length;i++)if(new RegExp(raw[i]).test(p))return false;
    return true;
  }
  /* 칸 문서의 popover 와 그 기록 칸(`{pv:1}`)을 맞추는 한 걸음(이슈 #20682) — st 는 {open 떠 있다, pv 지금 칸이 그 칸이다, pop 뒤로가 방금 칸을 옮겼다,
     over 제 칸을 쌓은 다른 겹침이 위에 있다, cold 브라우저의 뒤로 뒤에 아직 누름이 없다} → 'push' 쌓는다 · 'back' 걷는다 · 'hide' 닫는다 · '' */
  function popoverStep(st){
    if(st.over||!!st.open===!!st.pv)return '';
    if(!st.open)return 'back';
    return st.pop?'hide':st.cold?'':'push';
  }

  /* 깊은 진입의 탭(판단 44) — 사슬 맨 아래가 탭 뿌리면 그 탭, 아니면 그 경로의 「메뉴」 칸(`menu:<경로>`). tabs 는 경로 목록이나 [경로,이름,아이콘] 행 */
  function entryTab(chain, tabs){
    var root=chain&&chain.length?pathOnly(urlOf(chain[0])):'', roots=tabRoots(tabs);
    return !root?'menu':roots.indexOf(root)>=0?root:menuKey(root);
  }

  /* 알림 탭의 더미에서 남길 길이(판단 45) — 첫 단계 위에 쓰던 글 칸이 있으면 더미 전부, 없으면 1 */
  function keepOf(stack, dirty){
    var i;
    for(i=1;i<(stack||[]).length;i++)if(isDirty(dirty, stack[i]))return stack.length;
    return Math.min(1, (stack||[]).length);
  }
  function anyDirty(stack, dirty){
    for(var i=0;i<(stack||[]).length;i++)if(isDirty(dirty, stack[i]))return true;
    return false;
  }
  /* 쓰는 중 알림(판단 45) — 탭 전체 상태 {cur, stacks:{탭:[칸…]}} 를 받아 새 상태 {cur, stacks, drop, keep} 를 낸다. 받은 것은 고치지 않는다.
     tab 의 더미만 첫 단계 위를 걷고(쓰던 글이 걷을 칸에 있으면 걷지 않고) 사슬(뿌리부터 자신까지의 칸 기록)을 쌓는다. 더미 뿌리가 사슬 뿌리와
     같으면 뿌리는 원래 칸을 두고 사슬의 나머지를, 더미가 없거나 뿌리가 다르면(「메뉴」 칸의 다른 메뉴 화면) 쓰던 글이 없을 때 사슬로 갈아 끼운다.
     다른 탭 더미는 「메뉴」 칸까지 그대로다(이슈 #20682 — 뒤로가 돌아올 자리다). drop 은 걷힌 칸 기록(칸을 지울 몫) */
  function deep(state, tab, chain, dirty){
    state=state||{};
    var src=state.stacks||{}, stacks={}, drop=[], k, stack=src[tab]||[], keep, kept, add=(chain||[]).slice();
    for(k in src)if(own.call(src, k))stacks[k]=src[k];
    if(!add.length)return {cur:state.cur, stacks:stacks, drop:drop, keep:stack.length};   /* 빈 사슬은 탭을 비우지 않는다 */
    if(stack.length&&pathOnly(urlOf(stack[0]))===pathOnly(urlOf(add[0]))){
      keep=keepOf(stack, dirty); add=add.slice(1);
    } else keep=anyDirty(stack, dirty)?stack.length:0;   /* 뿌리가 다르면 쓰던 글 더미 위에 사슬을 뿌리부터 통째로 */
    kept=stack.slice(0, keep);
    drop=drop.concat(stack.slice(keep));
    stacks[tab]=kept.concat(add);
    return {cur:tab, stacks:stacks, drop:drop, keep:keep};
  }

  /* 쉴 칸 고르기(판단 50) — 살아 있는(rest 없는) 칸이 cap 을 넘으면 지금 탭 맨 위가 아니고 쓰던 글이 없는 칸 가운데 saw 가 가장 작은 것의 id.
     더미의 덮인 아래 칸을 먼저 고르고, 다른 탭의 맨 칸은 그것이 없을 때만이다 — 숨은 탭도 늘 변경을 받아 돌아오면 바로 최신이어야 한다
     (결정 20200.4, 이 계획이 정한 것 13) */
  function pickRest(stacks, cur, cap, dirty){
    var live=0, low=null, tops=null, k, i, s, e, top=stacks&&stacks[cur]&&stacks[cur].length?stacks[cur][stacks[cur].length-1]:null;
    function older(a, b){ return !a||(b.saw||0)<(a.saw||0); }
    for(k in (stacks||{})){
      if(!own.call(stacks, k)||!stacks[k])continue;
      s=stacks[k];
      for(i=0;i<s.length;i++){
        e=s[i];
        if(!e||e.rest)continue;
        live++;
        if(e===top||isDirty(dirty, e))continue;
        if(i<s.length-1){ if(older(low, e))low=e; }
        else if(older(tops, e))tops=e;
      }
    }
    return live>(cap==null?T.cap:cap)&&(low||tops)?(low||tops).id:null;
  }

  /* 깊은 진입 사슬의 조각 갈래(판단 34·44) — 결정 목록에서 연 이슈(`#dec…`·`#d<번호>`)는 부모가 결정 목록이라 사슬은 [부모, 자신].
     그 밖은 받은 사슬 그대로(새 배열) */
  function entryChain(chain, hash){
    var c=(chain||[]).slice(), WS=window.wdStage&&window.wdStage.pure, hp;
    if(!c.length||!WS||!WS.hashParent)return c;
    hp=WS.hashParent(pathOnly(urlOf(c[c.length-1])), hash);
    return hp?[hp[0], c[c.length-1]]:c;
  }
  /* 앱 주소의 사슬(서버 `stages.chain` 과 같은 꼴) — 단계 0 은 [], 1 은 [자신], 2 는 [부모, 자신], 3 은 [뿌리, 부모, 자신]. 경로만 본다 */
  function chainOf(url, info){
    var p=pathOnly(urlOf(url)), s=(info&&info(p))||{};
    if(!s.level)return [];
    if(s.level===1)return [p];
    if(s.level===2)return [s.parent, p];
    return [(info(s.parent)||{}).parent||'', s.parent, p];
  }
  /* `wd-over` 주소(판단 45, `noteover.js` `inner` 와 같은 문) — 같은 출처·접두 안이면 앱 주소(질의·조각 유지, 표지 뗌), 아니면 '' */
  function overApp(url, here, base){
    var u, h;
    if(base==null)base=window.WD_BASE||'';
    try{ h=new URL(String(here)); u=new URL(String(url==null?'':url), h.href); }catch(e){ return ''; }
    if(u.origin!==h.origin||(u.pathname+'/').indexOf(base+'/')!==0)return '';
    return canon(u.href, base)+u.hash;
  }
  /* 메뉴 고침(판단 41) — 탭 전체 상태 {cur, stacks, order} 와 새 하단 탭 뿌리 tabs → {cur, stacks, drop, order}. 빠진 탭의 더미는 걷되 쓰던 글
     칸은 그 경로의 「메뉴」 칸(`menu:<경로>`)으로 옮긴다 — 본 차례의 그 탭도 새 열쇠로 바뀌어 뒤로가 그리로 간다. 지금 탭이 빠졌으면 제 쓰던 글이
     옮겨 간 칸, 없으면 home. 갈 탭의 더미가 아직 없을 수 있다(깊은 진입으로 집 아닌 탭에서 시작했으면 집 탭 더미가 없다 — `arrive` 가 맨 칸
     없음으로 보고 첫 칸을 짓는다). 받은 상태는 고치지 않는다 */
  function retab(state, tabs, home, dirty){
    state=state||{};
    var src=state.stacks||{}, stacks={}, drop=[], to={}, k, cur=state.cur, order=[];
    for(k in src)if(own.call(src, k))stacks[k]=src[k];
    for(k in src){
      if(!own.call(src, k)||isMenu(k)||(tabs||[]).indexOf(k)>=0)continue;
      var moved=[];
      (src[k]||[]).forEach(function(e){ (isDirty(dirty, e)?moved:drop).push(e); });
      delete stacks[k];
      to[k]=moved.length?menuKey(k):'';
      if(moved.length)stacks[to[k]]=(stacks[to[k]]||[]).concat(moved);
    }
    if(own.call(to, cur))cur=to[cur]||home;
    (state.order||[]).forEach(function(x){ var y=own.call(to, x)?to[x]:x; if(y&&y!==cur&&order.indexOf(y)<0)order.push(y); });
    return {cur:cur, stacks:stacks, drop:drop, order:order};
  }
  /* 메뉴 고침의 fetch 주소 — 지금 껍데기 주소(`stage=1`)에 표지 `stagemenu=1`(서버 문이 그 표지가 붙은 fetch 만 껍데기로 답한다), 조각은 뗀다 */
  function menuHref(href){
    var u=String(href||'').split('#')[0];
    return /[?&]stagemenu=1(&|$)/.test(u)?u:u+(u.indexOf('?')>=0?'&':'?')+'stagemenu=1';
  }

  /* 끌기 방향 잠금(판단 11·54) — 방향 문턱 안이면 아직 모름(null), 띠에서 시작해 오른쪽이 세로보다 크면 'back', 그 밖은 'none'(끌기 아님) */
  function lock(dx, dy, x0, band){
    if(Math.sqrt(dx*dx+dy*dy)<T.slop)return null;
    return x0<=(band==null?T.band:band)&&dx>0&&Math.abs(dx)>Math.abs(dy)?'back':'none';
  }
  /* 놓음(판단 9·54) — pointercancel(OS 가 손짓을 가져감)은 늘 되돌린다: 그 손짓은 OS 뒤로로 한 단계를 걷으니 여기서도 걷으면 한 손짓이
     두 단계가 된다. pointerup 은 폭의 넘김 비 이상, 또는 튕김 속도 이상이고 바닥 거리 이상이면 걷는다 */
  function release(kind, d, w, v){
    if(kind!=='pointerup')return 'revert';
    return d>=w*T.swipe||(v>=T.flingV&&d>=T.flingMin)?'pop':'revert';
  }

  /* 켜진 탭 다시 누름(판단 51) — 깊이 2 이상이면 첫 단계로, 첫 단계면 접힌 메뉴는 맨 위로(그 앞에 다음 보기를 본다 — `viewNext`), 아니면 묶음 시트 */
  function retap(depth, folded){
    if(depth>1)return 'first';
    return folded?'top':'sheet';
  }

  /* 칸 문서의 history.state 가 겹침 칸인가(판단 52) */
  function overlayState(state){
    if(!state||typeof state!=='object')return false;
    for(var i=0;i<OVERLAY_KEYS.length;i++)if(own.call(state, OVERLAY_KEYS[i]))return true;
    return false;
  }

  /* 칸 문서의 겹침이 지금 열려 있나(판 3 정한 것 1) — state 가 겹침 표지이고 그 열쇠의 열림 선택자가 칸 문서에 있을 때만.
     `'act'` 로 닫힌 시트·＋ 가 남긴 칸은 표지만 있고 DOM 은 닫혀 있다 — 겹침이 아니다. has(선택자) 는 칸 문서의 querySelector */
  function layerOpen(state, has){
    if(!overlayState(state))return false;
    for(var i=0;i<OVERLAY_KEYS.length;i++)if(own.call(state, OVERLAY_KEYS[i])&&has(OPEN_SEL[OVERLAY_KEYS[i]]))return true;
    return false;
  }

  /* ＋ 판이 제 기록 칸을 아직 안 걷었나(이슈 #20679) — ✕ 나 바깥을 누르면 체크가 click 보다 먼저 꺼져 「열린 겹침」이 아닌데 칸은 남아 있다. 그
     누름에 지킴 칸을 쌓으면 ＋ 의 `history.back()` 이 제 칸 대신 지킴 칸을 걷고, 사람의 다음 뒤로가 먹힌다. 칸을 눌러 닫은 ＋ 는 `{fab:2}` 다 */
  function fabLeaving(state){ return !!state&&typeof state==='object'&&state.fab===1; }

  /* 칸 문서의 navigate 가 OS 뒤로 한 번인가(이 계획이 정한 것 12) — traverse 이고 껍데기가 낸 것이 아니면(칸 안 POST 가 남긴 기록 칸을 거스름) */
  function traverseIsBack(nav, mine){ return nav==='traverse'&&!mine; }
  /* 칸 문서의 다른 문서 traverse 가 위층 기록 이동에 딸려 온 것인가(이슈 #20703) — 칸 안 `location.replace`(보기 바꾸기 등)는 지금 기록 칸만 바꾸고
     그 아래 칸은 옛 문서를 들고 있어, 위층이 그 칸으로 가면 브라우저가 칸까지 옛 문서로 되감는다. 칸 안 기록 칸(폼 제출)만 거스르는 이동은 위층
     popstate 를 안 낳는다. 그래서 popstate(`swept` 시각) 뒤에 왔고 칸이 제 기록 칸(marks 개)을 안 들고 있으면 딸려 온 것이다 — 이 사건은 서버 답이
     온 뒤에 와 느린 망에서는 몇 초 늦으니 `T.lost` 까지 본다. 제 기록 칸이 있으면 사람의 뒤로일 수 있어 바로 뒤(`T.sweep`)만. 뒤로 한 번으로 세지 않는다 */
  function dragged(swept, now, marks){ return !!swept&&now-swept>=0&&now-swept<=(marks?T.sweep:T.lost); }
  /* 물러서던 칸(OS 뒤로가 칸 안 기록을 거슬렀다)이 다 섰나 — 그 뒤에 이력 칸을 맞춘다. 걷힌 칸과 `T.lost` 를 넘긴 칸은 기다리지 않는다 */
  function parted(e, ms){ return !!e.dropped||e.goal==null||ms>=T.lost; }
  /* 덮인 칸(지금 탭 맨 칸이 아닌 칸)의 같은 문서 traverse 가 OS 뒤로 한 번인가 — 칸이 'act' 로 닫힌 시트 칸을 남긴 채 덮이면 OS 뒤로가
     그 칸만 거스르고 위층 popstate 는 없다(합쳐진 기록의 맨 칸이 그 칸이다). 껍데기 go 가 되감는 중(busy)이거나 앞으로(to≥from)면 아니다.
     맨 칸 자신의 같은 문서 traverse(시트 닫기)는 칸 몫이라 아니다 */
  function coveredBack(nav, same, covered, busy, from, to){
    if(nav!=='traverse'||!same||!covered||busy)return false;
    return !(from!=null&&to!=null&&to>=from);
  }
  /* 새 누름(pointerdown)이 남은 끌기를 버려야 하는가 — 떼기를 못 들은 끌기(맨 칸 문서가 바뀌어 pointerup 이 죽은 문서로 갔다)는 새 첫 손가락이
     오면 버린다: 잡기 전(on 아님)·끌던 칸이 걷힘·다른 손가락. 첫 손가락이 아닌 누름(둘째 손가락)은 진행 중인 끌기를 건드리지 않는다 */
  function staleDrag(g, ev){
    if(!g||!ev||ev.isPrimary===false)return false;
    return !g.on||!!(g.top&&g.top.dropped)||g.id!==ev.pointerId;
  }

  /* 지금 이력 칸을 쌓는가(14절) — eager 는 늘, tap 은 누름(사용자 활성) 안에서만 */
  function pushNow(mode, active){ return mode==='eager'||!!active; }

  /* 칸 불러오기 상태(판단 47·53) — 서버 오류는 못 불러옴, 20초 넘으면 답 없음, 3초 넘으면 느림 안내 */
  function loadState(ms, status){
    if(status>=500)return 'fail';
    if(ms>=T.lost)return 'lost';
    if(ms>=T.slow)return 'slow';
    return 'loading';
  }

  /* 다시 읽기의 되살림(판단 39) — 적어 둔 더미(sessionStorage)의 지금 탭 맨 위 주소가 이 주소와 같으면 그것, 아니면 null */
  function revive(saved, url){
    if(!saved||typeof saved!=='object'||saved.v!==1||!saved.stacks)return null;
    var s=saved.stacks[saved.cur];
    if(!s||!s.length||!s[s.length-1]||s[s.length-1].url!==url)return null;
    return saved;
  }

  /* 다시 읽기가 남긴 칸 몫 칸(이슈 #20806) — 칸 iframe 은 새것이지만 앞 iframe 이 쌓은 기록 칸은 합쳐진 기록에 그대로라, 두면 뒤로가 그 수만큼 헛돈다.
     적어 둔 표를 걷은 칸 것으로 되살려 `sync` 가 되감게 한다. no 는 지금 위층 칸의 번호, 없으면(다시 읽기가 아니다) 되살릴 것도 없다 */
  function orphans(marks, no){
    if(typeof no!=='number'||!Array.isArray(marks))return [];
    return marks.filter(function(m){ return m&&m.g<=no&&m.q>0; }).map(function(m){ return {g:m.g, q:m.q, dead:true}; });
  }

  /* 쉬는 칸을 세울 때 칸 문서에 알릴 표지(S.how) — 한 번도 안 실린 칸(깊은 진입 사슬이 지어 둔 아래 단계, rest.fresh)은 새로 여는 것이라
     'open', 실렸다 쉰 칸은 'wake'(사람이 보던 화면을 다시 세운다) */
  function wakeHow(rest){ return rest&&rest.fresh?'open':'wake'; }

  /* 이력 칸 갈래 — 이 기기 localStorage wd.stage.hist 가 둘 중 하나면 그것, 아니면 기본 */
  function histMode(stored){ return stored==='tap'||stored==='eager'?stored:T.hist; }

  /* 위층 주소(껍데기 문서) — 접두 + 맨 칸 앱 주소 + stage=1 + 조각 */
  function topAddr(url, hash, base){ return mark(url, 'stage', hash, base); }
  /* 칸 iframe 주소 — 접두 + 앱 주소 + wdstage=1(조각은 그 뒤) */
  function slotHref(url, base){ return mark(url, 'wdstage', '', base); }

  /* 칸 문서의 fetch 가 변경 긴 대기(`GET …/fresh?since=`)인가 — 껍데기가 맡으므로 칸 감싸개가 304 로 답한다. 재는 줄(`?move=`)은 아니다 */
  function isFreshAsk(method, url){
    return String(method||'GET').toUpperCase()==='GET'&&/\/fresh\?(?:[^#]*&)?since=/.test(String(url||''));
  }

  /* 칸 문서가 부른 history.back() 이 어디로 가나(R5) — 칸 안 겹침 칸(시트·검색 창·같은 문서 push)이 k 개 있으면 브라우저 뒤로가 그 칸을
     닫고('native'), 없으면 껍데기 뒤로 한 단계('shell') */
  function slotBack(k){ return k>0?'native':'shell'; }

  var MARKERS=['wdstage', 'stage', 'stagehist'];   /* 칸·껍데기 표지 질의 — 더미 주소에는 없다 */
  /* 더미에 적는 앱 주소 — 출처·접두(경로 마디로만)를 떼고 조각을 버리고 표지 질의만 뺀다. 남은 질의는 글자 그대로(차례·인코딩) —
     `revive` 가 글자 그대로 견준다. base 가 없으면 `window.WD_BASE` */
  function canon(url, base){
    var u=String(url==null?'':url), m=/^[a-z][a-z0-9+.\-]*:\/\/[^\/?#]{0,}/i.exec(u), q, i, keep=[];
    if(base==null)base=window.WD_BASE||'';
    if(m)u=u.slice(m[0].length);
    u=u.split('#')[0];
    if(base&&u.indexOf(base)===0&&(u.length===base.length||'/?'.indexOf(u.charAt(base.length))>=0))u=u.slice(base.length);
    i=u.indexOf('?');
    if(i>=0){
      q=u.slice(i+1).split('&');
      u=u.slice(0, i);
      for(var j=0;j<q.length;j++)if(q[j]&&MARKERS.indexOf(q[j].split('=')[0])<0)keep.push(q[j]);
      if(keep.length)u+='?'+keep.join('&');
    }
    if(!u||u.charAt(0)==='?')u='/'+u;
    return u;
  }
  function hashOf(url){ var u=String(url||''), i=u.indexOf('#'); return i>=0?u.slice(i):''; }
  /* 창이 없는 칸(쉬는 칸·아직 안 세운 깊은 진입 칸)의 주소를 fn(주소) 으로 간다 — 바뀐 칸 수(이슈 #20179 판 6 작업 3 리뷰 I-3: 사외 길에서 범위를
     바꾸면 그 칸이 깰 주소의 `repo=` 를 셸이 갈아 둔다, web/stagescope.js `idle`). 산 칸은 그 칸 문서가 따라가니 건드리지 않는다 */
  function relayRest(stacks, fn){
    var n=0, k, i, e, x;
    for(k in stacks)if(own.call(stacks, k)&&stacks[k])for(i=0;i<stacks[k].length;i++){
      e=stacks[k][i];
      if(!e||e.frame)continue;
      x=fn(e.url);
      if(x&&x!==e.url){ e.url=x; n++; }
    }
    return n;
  }

  /* 단계 지도(껍데기 몸 `data-stage-map`, `stages.table`)로 info(url) -> {level, parent, tab} 을 짓는다 — `stages.of` 와 같은 차례:
     칸 밖 → 메뉴 뿌리 → 고정 갈래(차례대로 첫 맞음, `$n` 은 묶음) → 메뉴 뿌리의 최장 접두(단계 2) → 모르는 주소(other) */
  function mapInfo(map){
    map=map||{};
    var apart=(map.apart||[]).map(function(rx){ return new RegExp(rx); }), roots=map.roots||{}, other=map.other||[2, '', ''];
    var rules=(map.rules||[]).map(function(r){ return [new RegExp(r[0]), r[1], r[2], r[3]]; });
    return function(url){
      var p=String(url||'').split(/[?#]/)[0]||'/', i, hit, best=null, r;
      for(i=0;i<apart.length;i++)if(apart[i].test(p))return {level:0, parent:'', tab:''};
      if(own.call(roots, p))return {level:1, parent:'', tab:roots[p]};
      for(i=0;i<rules.length;i++){
        hit=rules[i][0].exec(p);
        if(hit)return {level:rules[i][1], parent:String(rules[i][2]).replace(/\$(\d)/g, function(_m, n){ return hit[+n]||''; }), tab:rules[i][3]};
      }
      for(r in roots)if(own.call(roots, r)&&r!=='/'&&p.indexOf(r+'/')===0&&(best===null||r.length>best.length))best=r;
      if(best!==null)return {level:2, parent:best, tab:roots[best]};
      return {level:other[0], parent:other[1], tab:other[2], unknown:true};
    };
  }

  /* 이력 칸 맞추기의 go 수(리뷰 Important 1) — 칸 몫 기록 칸(칸 안 폼 제출·같은 문서 push) 하나하나를 표 {g, q, dead} 로 받는다.
     g 는 그 칸이 생길 때 위층 번호(무리 — 합쳐진 기록에서 껍데기 칸 g 바로 위에 놓인다), q 는 생긴 차례, dead 는 걷은 칸의 것.
     위층 hist 에서 n 으로 맞출 때 t=min(hist,n) 까지 간다: 껍데기 칸 hist−t 개 + t 보다 위 무리의 칸 몫 전부(숨은 탭 칸 것 포함) +
     무리 t 에서 cut(그 무리의 걷은 칸 몫 가운데 가장 이른 차례) 이상인 것. 무리 t 의 산 칸 몫은 cut 아래면 남긴다(보이는 제출 결과를
     되감지 않는다). t 아래에 묻힌 걷은 칸 몫은 그 아래로 갈 때 센다 → {k, t, cut(null: 무리 t 에 걷은 칸 몫 없음)} */
  function rewind(marks, hist, n){
    var t=Math.min(hist, n), cut=null, k=hist-t, i, m;
    for(i=0;i<(marks||[]).length;i++){ m=marks[i]; if(m.dead&&m.g===t&&(cut===null||m.q<cut))cut=m.q; }
    for(i=0;i<(marks||[]).length;i++){ m=marks[i]; if(m.g>t||(m.g===t&&cut!==null&&m.q>=cut))k++; }
    return {k:k, t:t, cut:cut};
  }
  /* rewind 결과 r 의 go 뒤에도 남는 칸 몫인가 */
  function stays(m, r){ return m.g<r.t||(m.g===r.t&&(r.cut===null||m.q<r.cut)); }

  /* 칸 몫 m 이 합쳐진 기록의 맨 위인가 — 그 위에 껍데기 칸(위층 번호 top)도, 더 뒤에 쌓인 다른 칸 몫도 없다(이슈 #20835) */
  function topMark(m, marks, top){
    return m.g>=top&&!(marks||[]).some(function(x){ return x!==m&&(x.g>m.g||(x.g===m.g&&x.q>m.q)); });
  }

  /* 칸 창의 OS 뒤로(껍데기가 안 낸 traverse)를 어떻게 받나 — 'step' 사다리 한 칸 · 'quiet' 집 첫 단계에서 지킴 칸이 남아 있으면 칸 안
     되감기로만(알림은 다음 뒤로가 지킴 칸을 걷을 때 한 번) · 'hint' 집 첫 단계 지킴 칸 없음(알림, 다음 뒤로는 앱 밖) */
  function paneBack(st){
    st=st||{};
    if(st.held||st.depth>1||st.prev||!st.onHome)return 'step';
    return st.guard&&st.hist>0?'quiet':'hint';
  }

  /* 칸 문서의 navigate 가운데 껍데기가 손대지 않고 그대로 보내는 것 — 다시 싣기·같은 문서·조각·내려받기·폼 제출·막을 수 없음.
     내려받기는 downloadRequest 가 null/undefined 가 아닐 때다(값 없는 `<a download>` 는 빈 글 — 리뷰 Important 2). 못 불러온 칸을
     비우는 `about:blank`(작업 7)도 그대로 — 가로채면 다른 출처로 보고 새 창을 연다 */
  function leaveAlone(ev){
    var d=ev&&ev.destination;
    return ev.navigationType==='reload'||!!(d&&d.sameDocument)||!!ev.hashChange||ev.downloadRequest!=null||!!ev.formData||!ev.cancelable||
           /^about:/.test(String(d&&d.url||''));
  }

  /* 되감긴 칸 다시 싣기(재리뷰 Important) — 껍데기 go 가 되감아 선 문서(activation 'traverse')일 때만 적어 둔 주소 want 로 옮긴다.
     replace·push 로 선 문서는 사용자의 이동(면 바꿈 등)이라 따르지 않는다. 같은 주소·새 제출(칸 창의 수가 남긴 칸보다 큼)·두 번째 섬(again)도 아니다.
     st = {want, again, index(칸 창의 수), kept(남긴 칸 몫 수), here(선 문서의 앱 주소+조각), nav(activation 의 navigationType)} */
  function repass(st){
    st=st||{};
    return !!st.want&&!st.again&&st.nav==='traverse'&&(st.index||0)<=(st.kept||0)&&st.here!==st.want;
  }
  /* 칸 창의 같은 문서 이동이 껍데기 go 의 되감기를 끝냈나 — 같은 문서 칸(검색 창·시트·#L)은 되감겨도 새 문서가 서지 않으니 그 traverse 가
     끝나면 goal·want 를 비운다(칸 창의 수는 이미 맞다) */
  function cutSettles(nt){ return nt==='traverse'; }

  /* 칸 자리(이 계획이 정한 것 13, 결정 20200.4 「숨은 탭도 늘 받는다」) — 더미마다 맨 칸은 'top'(지금 탭이든 다른 탭이든 변경을 받는다),
     덮인 아래 칸은 'under'(「바뀜」 표시만 달고 드러날 때 받는다). stacks 는 {탭: [칸 기록…] | null} → {칸 id: 'top'|'under'} */
  function roles(stacks){
    var out={}, k, s, i;
    for(k in (stacks||{})){
      if(!own.call(stacks, k)||!stacks[k])continue;
      s=stacks[k];
      for(i=0;i<s.length;i++)if(s[i])out[s[i].id]=i===s.length-1?'top':'under';
    }
    return out;
  }
  /* 칸 문서의 가림(고침 1회차) — 보이는 칸은 지금 탭 cur 의 맨 칸 하나뿐이다. 다른 탭 맨 칸과 덮인 아래 칸은 가린 문서라 화면의 스스로
     묻기(대화 긴 대기·5초 틱 등)가 쉰다 — 안 그러면 실린 탭 수만큼 연결을 쥔다(HTTP/1 호스트당 6). 받기(`roles`)와는 따로다: 가린 다른 탭
     맨 칸도 'top' 이라 껍데기가 나눈 변경을 받는다(F.check 는 document.hidden 을 안 본다). → {칸 id: 가림 여부} */
  function veil(stacks, cur){
    var out={}, k, s, i;
    for(k in (stacks||{})){
      if(!own.call(stacks, k)||!stacks[k])continue;
      s=stacks[k];
      for(i=0;i<s.length;i++)if(s[i])out[s[i].id]=!(k===cur&&i===s.length-1);
    }
    return out;
  }
  /* 밀려온 변경 하나를 칸에 — 화면이 그 변경을 보면(wants) 맨 칸은 'check'(`F.check('tab')`), 덮인 칸은 'news', 안 보면 null */
  function feedAct(role, wants){
    if(!wants)return null;
    return role==='top'?'check':'news';
  }
  /* 재는 줄의 시간(판단 49) — 누름 t0 은 펴 둔 시각(timeOrigin + timeStamp), 첫 그림 t 는 칸 창 시계(origin 이 그 창 timeOrigin) →
     ms, 값이 없거나 거꾸로면 null */
  function since(t0, origin, t){
    if(typeof t0!=='number'||typeof origin!=='number'||typeof t!=='number'||!isFinite(t0+origin+t))return null;
    var d=origin+t-t0;
    return d>=0?d:null;
  }
  /* 첫 그림을 기다리는 재는 줄 m={how, t0} 을 아직 쓰나 — 누름 t0 부터 `T.lost` 안만. 칸 문서가 끝내 첫 그림을 안 알리면 meter 가 남아 뒤에
     그 칸에 선 다른 문서의 첫 그림이 옛 누름 시각으로 엉뚱한 줄(stage-back)을 냈다. now 는 t0 과 같은 시계(Date.now) */
  function meterLive(m, now){ return !!m&&typeof m.t0==='number'&&now-m.t0<=T.lost; }

  /* 위층 이력 칸 맞추기의 go(작업 9 고침 1회차 — DOM 부분 go·sync·onPop 이 쓴다). h 는 {go(n), top()(위층 history.state.wdStage),
     later(fn, ms), done()(go 하나의 기다림이 끝남)}. 낸 go 마다 「받을 popstate」 하나를 late ms 동안 적어 두고(outs), popstate 가 오면
     하나를 지운다 — pop() 이 참이면 껍데기가 낸 go 의 것이라 사용자 OS 뒤로가 아니다. go(n) 의 Promise 는 popstate 나 wait 시한에 풀린다.
     settle(k, target, was, adopt) 는 go(-k) 를 내고, 시한 뒤 한 번 더 기다려도 위층이 **전혀 안 움직였으면**(top()===was — 칸 창의 OS 뒤로
     traverse 가 도는 사이 낸 go 를 Chromium 이 버렸다, 작업 9 장면 post 실측) adopt() 가 그 칸을 받아들이면(집 첫 단계 지킴 칸) 거기서
     그치고, 아니면 다시 낸 go 의 popstate 가 늦은 첫 go 와 겹쳐도 껍데기 첫 칸(0) 아래로 가지 않을 때만(target−k ≥ 0) 한 번 더 낸다.
     늦은 첫 go 가 결국 오면 그 popstate 는 받을 몫이라 사용자 뒤로로 치지 않고, 다 받은 뒤 위층이 바란 번호(want) 아래면 앞으로 go 로
     되돌린다. 맞바꿈: 버려진 go 의 몫이 late 동안 남아, 그 사이 사용자 OS 뒤로 한 번은 받을 몫으로 먹히고 되돌려진다 */
  function trail(h, wait, late){
    var pend=null, outs=[], want=null;
    function finish(me){ if(me.done)return; me.done=true; if(pend===me)pend=null; if(h.done)h.done(); me.res(); }
    /* moves 는 위층 번호가 움직일 go 인가 — 칸 iframe 기록 칸만 넘는 go 는 위층 popstate 를 안 낳으니 받을 몫을 적지 않는다(재리뷰 1회차:
       적으면 그 기한 안의 사용자 OS 뒤로가 먹히고 되돌려진다). 그런 go 도 Promise 는 wait 시한에 풀린다 */
    function go(n, moves){
      return new Promise(function(res){
        if(!n){ res(); return; }
        var me={res:res, done:false};
        pend=me;
        if(moves)outs.push(Date.now()+late);
        try{ h.go(n); }catch(x){ if(moves)outs.pop(); finish(me); return; }
        h.later(function(){ finish(me); }, wait);
      });
    }
    function pop(){
      var now=Date.now(), at;
      outs=outs.filter(function(t){ return t>now; });
      if(!outs.length)return false;
      outs.shift();
      if(pend)finish(pend);
      if(!outs.length&&want!=null){ at=h.top(); if(at<want)go(want-at, true); else want=null; }   /* 늦은 go 와 다시 낸 go 가 둘 다 왔다 — 넘친 만큼 앞으로.
         want 는 닿을 때 비운다 — 바로잡는 go 가 다시 버려져도 그 몫이 먹은 다음 popstate 뒤에 한 번 더 바로잡는다 */
      return true;
    }
    function settle(k, target, was, adopt){
      want=target;
      return go(-k, was>target).then(function(){
        if(!k||was<=target||h.top()!==was)return null;
        return new Promise(function(res){ h.later(res, wait); }).then(function(){
          if(h.top()!==was)return null;                    /* 늦게 왔다 */
          if(adopt&&adopt()){ want=was; return null; }
          return target-k>=0?go(-k, true):null;
        });
      });
    }
    return {go:go, pop:pop, settle:settle, busy:function(){ return !!pend; }};
  }

  /* 껍데기 조수 단추 표지(판 3 정한 것 4) — 맨 칸 `.secbtn` 에서 읽은 {dot, cnt, sx} 를 껍데기 단추에 베낄 값으로. 점·펼침은 참거짓, 수는
     글(감춘 수는 ''). 맨 칸 문서에 단추가 없으면(src 없음) 모두 끈다 */
  function secCopy(src){
    src=src||{};
    return {dot:!!src.dot, cnt:src.cnt==null?'':String(src.cnt), sx:!!src.sx};
  }

  /* 자판 판정(판 3 정한 것 6) — 껍데기 viewport 의 `interactive-widget=resizes-content` 로 자판이 껍데기 높이를 줄인다. 높이 h 가 가장 큰
     높이 maxH 보다 `T.kbd` 넘게 줄면 자판이 떴다. 가장 큰 높이는 폭이 같은 동안만 키우고 폭이 바뀌면(화면 돌리기) 그 높이로 새로 잡는다
     (`kbdMax(st, w, h) -> {w, max}` — st 는 앞 값, 처음은 null). 칸 문서는 iframe 안이라 `innerHeight − vv.height` 가 늘 0 이다 */
  function kbdOpen(h, maxH){ return maxH-h>T.kbd; }
  function kbdMax(st, w, h){ return {w:w, max:st&&st.w===w?Math.max(st.max, h):h}; }

  /* 기동 바뀜 다시 싣기(판 3 정한 것 8) — 기동이 바뀌었고(stale) 앱이 뒤로 갔고(hidden) 쓰던 글·싣는 중·보내는 중 칸이 하나도 없고
     막 누른 것(touched — 파일·카메라 고르기 창이 앱을 가렸을 수 있다)도 아닐 때만 껍데기를 다시 싣는다. 하나라도 있으면 다음 hidden 에 다시 본다 */
  function mayLeave(st){ st=st||{}; return !!(st.stale&&st.hidden&&!st.writing&&!st.loading&&!st.sending&&!st.touched); }
  /* 앱 주소(조각 포함) → 껍데기 주소 — 판 2 의 위층 주소 짓기(topAddr) 그대로 */
  function shellHref(app, base){ return topAddr(app, '', base); }

  /* 맨 칸 문서가 앱 문서가 아니면(리포트·`/show` 등 — view.js 를 안 싣는다, `win.wdView` 없음) 껍데기 뿌리의 `vz-pinch` 를 떼어야 한다(#20420 ②).
     껍데기 뿌리의 `touch-action:pan-x pan-y` 가 iframe 안까지 집기를 막는데, 그런 문서는 앱 안 집기(글자 크기)도 없다. w 는 맨 칸 창(없으면 null) */
  function pinchFree(w){ try{ return !(w&&w.wdView); }catch(x){ return true; } }
  /* 칸 문서 `<body>` → 머리 사실(이슈 #20200 판 2, #20420 ③④) — `back` 은 그 문서가 제 안에 쌓은 칸으로 물러서면 서는 곳의 이름(이슈 #20806,
     stageback.js `restage`), 없으면 ''. `up` 은 그 문서가 말한 부모 [앱 주소, 이름](`data-stage-parent`, 같은 `restage`), 없으면 null.
     제목·부제·면 줄과 머리 표지 둘: `more`(`data-stage-more` — 머리 오른쪽
     ⋮ 단추를 세운다)·`body`(`data-stage-body` — 제목 누름이 본문 팝업), 이슈 넘기기 `step`(`data-stage-step` = `{n,of,prev,next}`, 이슈 #20651). b 는 `getAttribute` 를 가진 것(없으면 null) */
  function headOf(b){
    var f=[], p=null, up=null;
    if(!b)return null;
    try{ f=JSON.parse(b.getAttribute('data-faces')||'[]')||[]; }catch(x){ f=[]; }
    try{ p=JSON.parse(b.getAttribute('data-stage-step')||'null'); }catch(x){ p=null; }
    try{ up=JSON.parse(b.getAttribute('data-stage-parent')||'null'); }catch(x){ up=null; }
    return {t:b.getAttribute('data-stage-title')||'', s:b.getAttribute('data-stage-sub')||'', back:b.getAttribute('data-stage-inner')||'', up:up, faces:f,
            more:b.getAttribute('data-stage-more')==='1', body:b.getAttribute('data-stage-body')==='1', step:p&&p.n>0?p:null};
  }
  /* 아래 칸의 이름 — 제 이름(실린 적이 있다), 없으면 맨 칸 문서가 말한 부모(`up`)가 그 칸일 때 그 이름, 아니면 ''. 주소로 바로 연 화면의
     아래 칸은 주소만 든 채 선다(이슈 #20806) */
  function nameOf(e, up){ return (e&&(e.name||(up&&e.url===up[0]&&up[1])))||''; }
  /* 켬 판정(기본 켬, 판 3 머지 B) — 쿠키 `wd_stage` 가 `0` 이면 끔, `1` 이면 켬, 그 밖은 Navigation API 가 있고(없으면 칸 안 이동을
     못 받는다) 애플 브라우저가 아닐 때만 켬(iOS 는 재지 않았다, 판 밖). `stageboot.js`·설정 카드와 같은 답이어야 한다(`tests/test_stage_shell.py`) */
  function stageOn(cookie, nav, vendor){ var m=/(?:^|;\s*)wd_stage=([^;]*)/.exec(cookie||''), v=m?m[1]:''; return v!=='0'&&(v==='1'||(!!nav&&!/^Apple/.test(vendor||''))); }
  /* 면 주소의 목록 탭 열쇠(`/issues?t=work` → 'work') — 칸 문서 제목 줄 탭 `a[data-wtab]` 과 맞춘다. 없으면 '' */
  function faceKey(href){ var m=/[?&]t=([a-z]+)(?:&|#|$)/.exec(String(href||'')); return m?m[1]:''; }
  /* 단계 1 의 요약 줄 글 — 칸 머리 부제의 빈칸을 줄인 글. 둘째 단계부터는 머리가 부제를 들어 빈 글이다 */
  function sumText(depth, sub){ return depth===1?String(sub||'').replace(/\s+/g, ' ').trim():''; }
  /* 면 줄이 넘칠 때(이슈 #20806) — 더 밀 수 있는 쪽(`l`·`r`·`lr`), 그리고 켜진 탭이 밖이면 가운데로 오게 밀 거리(`tabrow.js` 와 같은 식) */
  function stripOver(left, seen, full){ return (left>1?'l':'')+(left+seen<full-1?'r':''); }
  function stripShift(row, tab){ return tab.left<row.left||tab.right>row.right?(tab.left+tab.width/2)-(row.left+row.width/2):0; }
  /* 칸 창의 API 부르기(#20420 ③④ — `wdTalkMore.toggle`·`wdTalkBody.open`) — 칸이 없거나(다른 출처·아직 안 실림) API 가 없으면 false */
  function callSlot(w, api, fn){
    try{ var o=w&&w[api]; if(!o||typeof o[fn]!=='function')return false; o[fn](); return true; }catch(x){ return false; }
  }

  S.pure={finds:finds, pinchFree:pinchFree, headOf:headOf, nameOf:nameOf, callSlot:callSlot, stageOn:stageOn, faceKey:faceKey, sumText:sumText, stripOver:stripOver, stripShift:stripShift, lostLine:lostLine, trail:trail, isMenu:isMenu, menuKey:menuKey, rootOf:rootOf, visit:visit, below:below, need:need, owes:owes, ladder:ladder, route:route, inApp:inApp, popoverStep:popoverStep, entryTab:entryTab, keepOf:keepOf, deep:deep, pickRest:pickRest, lock:lock,
          release:release, retap:retap, overlayState:overlayState, OPEN_SEL:OPEN_SEL, layerOpen:layerOpen, fabLeaving:fabLeaving, traverseIsBack:traverseIsBack, dragged:dragged, parted:parted, coveredBack:coveredBack, staleDrag:staleDrag, pushNow:pushNow,
          loadState:loadState, revive:revive, orphans:orphans, histMode:histMode, wakeHow:wakeHow, topAddr:topAddr, slotHref:slotHref,
          isFreshAsk:isFreshAsk, slotBack:slotBack, canon:canon, hashOf:hashOf, relayRest:relayRest, mapInfo:mapInfo,
          rewind:rewind, stays:stays, topMark:topMark, paneBack:paneBack, leaveAlone:leaveAlone, repass:repass, cutSettles:cutSettles,
          entryChain:entryChain, chainOf:chainOf, overApp:overApp, retab:retab, menuHref:menuHref,
          roles:roles, veil:veil, feedAct:feedAct, since:since, meterLive:meterLive, secCopy:secCopy, kbdOpen:kbdOpen, kbdMax:kbdMax,
          mayLeave:mayLeave, shellHref:shellHref};

  /* 칸 문서의 가림(작업 8) — iframe 은 `visibility` 로 가려도 그 문서의 `document.hidden` 이 위층을 따라 거짓이라, 화면의 멈춤·다시 잇기
     (`perf.js`·`sessionchat.js`·`mq.js` 틱 등)가 숨은 칸에서도 돈다. 칸 문서의 `hidden`·`visibilityState` 를 덮어 껍데기 표지 under()
     (보이는 칸이 아님 — `veil`)나 원래 값(앱 창이 가려짐·문서가 떠남) 가운데 하나라도 참이면 가려졌다고 답한다(desk.js `hook` 의 dark 꼴). 앱 창이 가려지고
     돌아올 때 브라우저가 쏘는 visibilitychange 는 숨은 칸에는 안 들린다 — 내내 가려져 있었다. 껍데기가 표지를 바꿀 때 쏘는 사건은 칸 창의
     Event 라 isTrusted 가 거짓이다. 받은 창만 만진다 */
  S.cloak=function(w, under){
    var doc=w.document, d=Object.getOwnPropertyDescriptor(w.Document.prototype, 'hidden'), mine=d&&d.get;
    function dark(){ return !!under()||(mine?!!mine.call(doc):false); }
    Object.defineProperty(doc, 'hidden', {configurable:true, get:dark});
    Object.defineProperty(doc, 'visibilityState', {configurable:true, get:function(){ return dark()?'hidden':'visible'; }});
    w.addEventListener('visibilitychange', function(ev){ if(ev.isTrusted&&under())ev.stopImmediatePropagation(); }, true);
  };
  /* 재는 줄 하나(판단 49) — 껍데기 문서에는 `fresh.js` 가 없어 칸 창의 `wdFresh.pure` 로 짓는다(`wdPane.tell`). page 는 칸 주소의 앱 경로 */
  S.tellMove=function(w, url, how, paint, ttfb, live){
    var WP=window.wdPane;
    if(WP&&WP.tell)WP.tell(w, pathOnly(canon(url)), how, paint, ttfb, live);
  };
  /* 칸 상한을 재고 정하는 줄(판 3 정한 것 9) — `stage-*` 줄 꼬리 `live` 는 살아 있는 칸 수(위 `tellMove` 의 마지막 인자, 0..99 밖이면 꼬리 없음).
     폰이 메모리 때문에 앱을 버렸다 되살리면(`document.wasDiscarded`) 껍데기가 `stage-lost` 한 줄을 보낸다 — 칸 창이 없는 때라 껍데기가 직접 짓는다.
     live 는 버려지기 전 마지막 값(`cap()` 이 돌 때마다 sessionStorage 에 적는다). 상한 숫자는 머지 B 기간의 이 줄로 고친다 */
  S.LIVE_KEY='wd.stage.live';
  function lostLine(live){
    var v=typeof live==='number'?String(live):live;
    return 'page:other,how:stage-lost,bf:0,paint:-,ttfb:-'+(typeof v==='string'&&/^\d{1,2}$/.test(v)?',live:'+parseInt(v, 10):'');
  }
  S.tellLost=function(live){
    try{ fetch((window.WD_BASE||'')+'/fresh?move='+encodeURIComponent(lostLine(live)), {cache:'no-store', credentials:'same-origin', keepalive:true}).catch(function(){}); }catch(x){}
  };

  /* 칸 다시 세우기 알림(판 3 정한 것 3) — 칸 문서가 `parent.wdStage.how(window)` 로 「이 문서가 어떻게 섰나」를 묻는다(데스크톱
     `wdDesk.how` 와 같은 값 꼴). 'open' 새 칸·칸 안 이동 · 'wake' 쉬던 칸 깨우기 · 'reload' 못 불러옴·느림의 다시 불러오기 · 'back' 뒤로로
     드러난 칸과 껍데기 go 가 되감은 칸의 다시 싣기. 칸 문서 스스로의 location.reload() 는 navigation type 이 이미 reload 라 따로 안 적는다.
     모르는 창은 null. 읽는 쪽은 `talkview.INFO_GO_JS`(정보 면 넘기기)·`flow_view._TAB_FIT_JS`(탭 맞춤) — 껍데기 꾸러미의 `wdStage`
     (stageback.js) 에 단다. DOM 부분이 칸 찾기(`howOf`)를 채운다 */
  var howOf=function(){ return null; };
  S.how=function(w){ try{ return w?howOf(w):null; }catch(x){ return null; } };
  window.wdStage=window.wdStage||{};
  window.wdStage.how=S.how;
  /* 자판 알림(판 3 정한 것 6) — 칸 문서(`sessionchat.js` `fit()`)가 `parent.wdStage.kbd()` 로 「자판이 떴나」를 묻는다. DOM 부분이 판정
     (`kbdOf` — 지금 높이로 다시 잰다)을 채우고, DOM 없는 꾸러미에서는 거짓 */
  var kbdOf=function(){ return false; };
  S.kbd=function(){ try{ return !!kbdOf(); }catch(x){ return false; } };
  window.wdStage.kbd=S.kbd;
  /* 여기서 묻기 판(이슈 #20628) — 칸 문서(`herask.js`)가 판을 여닫을 때마다 `parent.wdStage.here()` 로 알린다. 켬·끔을 받지 않고 `hereSync` 가 맨
     칸을 다시 읽는다 — 판이 열린 채 칸이 걷히거나 다른 문서로 바뀌면 끔을 알릴 문서가 없다 */
  var hereOf=function(){};
  S.here=function(){ try{ hereOf(); }catch(x){} };
  window.wdStage.here=S.here;
  /* 검색 창(이슈 #20682, web/searchwin.js) — 고른 결과로 옮기기 직전에 `found(창, 되살릴 값)`, 되살린 창을 사람이 닫으면 `unfound(창, 할 일)` —
     할 일은 덤 칸을 다 걷은 뒤에 한다(먼저 하면 그것이 연 시트의 칸까지 되감긴다) */
  var foundOf=function(){}, unfoundOf=function(){};
  window.wdStage.found=function(w, s){ try{ foundOf(w, s); }catch(x){} };
  window.wdStage.unfound=function(w, then){ var p; try{ p=unfoundOf(w); }catch(x){} if(then){ if(p)p.then(then);else then(); } };

  if(typeof document==='undefined')return;

  /* ── DOM 부분(작업 6) — 탭마다 더미, 단계마다 칸(iframe) 하나, 밀려 들어옴·나옴, 탭 겹쳐 바꿈, 위층 이력 칸 맞추기와 집 첫 단계 지킴 칸,
     칸 갈고리(이동 가로채기·같은 문서 push·history.back·누름), 머리와 하단 탭. 작업 7 이 가장자리 끌기·깊은 진입 사슬·쓰는 중 알림·
     느림과 못 불러옴·살아 있는 칸 상한·다시 읽기 자리·메뉴 고침을 얹었다.

     이력 칸(위층 `history.state.wdStage = <번호>`)은 껍데기만 쌓는다 — 칸 이동은 칸 창의 location.replace 나 새 iframe 이라 위층 기록을
     안 쌓는다. 칸 안 폼 제출(POST·GET 폼)만 합쳐진 기록에 칸 몫 칸을 남긴다. 그 칸 수는 칸 창의 `navigation.currentEntry.index`(그 iframe 이
     지금 칸 뒤에 둔 기록 칸 — 다른 문서 push 와 같은 문서 push 모두)로 센다. 작업 6 Step 1 실측(Chromium): iframe 을 지워도 그 칸은 합쳐진
     기록에 남고 history.back() 한 번이 그 칸에서 아무 일 없이 쓰인다. 그래서 칸 몫 칸 하나하나를 그때의 위층 번호(무리)와 차례로 적어
     두고(칸 기록 `marks`, 걷은 칸 것은 `lost`) sync() 가 `rewind` 로 go 수를 센다 — 숨은 탭 칸의 칸 몫도 위층 칸 위에 있으면 함께 넘는다
     (리뷰 Important 1). 그 go 로 되감긴 산 칸은 적어 둔 주소로 다시 싣는다(`want`). 칸 안 폼 제출 뒤 OS 뒤로는 위층 popstate 가 아니라
     칸 창의 navigate(traverse)로 오고, 껍데기가 낸 것이 아니면 OS 뒤로 한 번으로 친다(이 계획이 정한 것 12 — 집 첫 단계는 `paneBack`). */
  var WP=window.wdPane, P=S.pure;
  var HIST_KEY='wd.stage.hist', SAVE_KEY='wd.stage.v1', GO_WAIT=700, GO_LATE=3000;
  var body=null, slotsEl=null, headEl=null, backEl=null, blEl=null, titleEl=null, subEl=null, facesEl=null, navEl=null, noteEl=null, secEl=null, moreEl=null, sumEl=null, stepEl=null;
  var info=P.mapInfo(null), RAW=[], TABS=[], NAMES={}, HOME='', FOLDED=false, mode=T.hist;
  var order=[];                    /* 본 차례(`visit`) — 지금 탭 앞에 보던 탭들, 맨 뒤가 바로 앞. 뒤로는 여기서 하나씩 뺀다(이슈 #20682) */
  var cur='', stacks={}, hist=0, guard=false, going=0, lost=[], seq=0, built=0, nextNo=1, inflight=0, parting=0, queue=null, started=false, noteT=0;
  var keyed=false;                 /* 마지막 손이 자판이다 — 아니면 새 단계의 뒤로 단추 초점에 테두리를 안 그린다(손가락 누름 뒤 테두리는 잡음) */
  var facesKey='', facesHeld=false, facesRO=null;   /* 면 줄 — 지금 선 면들 · 사람이 줄에 손댔나 · 폭 지켜보기 */
  var drag=null, eatTill=0, edgeEl=null, MENU_VER='', menuBusy=false, menuMiss='', menuMore='';   /* 끌기 하나 · 끌기 뒤 click 먹기 끝 · 끌기 표지 · 메뉴 판(받는 중 · 못 받은 판 · 받는 사이 온 판) */
  var meas=null;                   /* 지금 도는 움직임의 재는 줄 {how, t0(펴 둔 누름 시각)} — run 이 세우고 reveal 이 가져간다(작업 8) */

  function base(){ return window.WD_BASE||''; }
  function feel(){ return window.esqFeel||null; }
  function still(){ var F=feel(); try{ return F&&F.still?!!F.still():false; }catch(e){ return false; } }
  function phoneNow(){
    var F=feel();
    if(F&&F.phone)return !!F.phone();
    try{ return window.matchMedia('(max-width:1179px) and (pointer:coarse)').matches; }catch(e){ return false; }
  }
  function cookieOn(){ return P.stageOn(document.cookie, window.navigation, (window.navigator||{}).vendor); }
  function label(el){
    var t=el.querySelector?el.querySelector('.ntl'):null;      /* 하단 탭 칸 글은 `span.ntl` 이 싼다 — 그 title 이 메뉴 이름(이슈 #20485) */
    if(t)el=t;
    var s='', n=el.childNodes, i;
    for(i=0;i<n.length;i++)if(n[i].nodeType===3)s+=n[i].nodeValue;
    return el.getAttribute('title')||s.trim();
  }
  function cellTab(c){ return pathOnly(P.canon(c.getAttribute('href')||'')); }

  /* ── 더미 ── */
  function st(){ return stacks[cur]||[]; }
  function topOf(tab){ var s=stacks[tab]; return s&&s.length?s[s.length-1]:null; }
  function under(){ return P.below(order, stacks, cur, HOME); }
  /* 뒤로가 갈 앞 탭 — 더미가 있는 것 가운데 맨 뒤, 없으면 null */
  function prevTab(){ for(var i=order.length-1;i>=0;i--)if(order[i]!==cur&&topOf(order[i]))return order[i]; return null; }
  /* 더 갈 곳이 없는 자리(집 첫 단계이고 앞에 보던 탭이 없다) — 다음 뒤로가 알림이거나 앱 밖이다 */
  function atEnd(){ return cur===HOME&&st().length===1&&prevTab()===null&&!heldTop(); }
  function ladderSt(){ return {held:!!heldTop(), depth:st().length, prev:prevTab()!==null, onHome:cur===HOME, guard:guard, hist:hist}; }
  function each(fn){
    var k, i;
    for(k in stacks)if(own.call(stacks, k)&&stacks[k])for(i=0;i<stacks[k].length;i++)fn(stacks[k][i], k, i);
  }
  function win(e){ try{ var w=e&&e.frame&&e.frame.contentWindow; return w&&w.document?w:null; }catch(x){ return null; } }
  function byWin(w){ var hit=null; each(function(e){ if(!hit&&e.frame&&e.frame.contentWindow===w)hit=e; }); return hit; }
  howOf=function(w){ var e=byWin(w); return e&&e.how||null; };
  /* 칸 문서가 제 머리 글(`data-stage-title`)을 고쳤다고 알린다 — 대화 이름 바꾸기(이슈 #20544, web/plainops.js) */
  window.wdStage.reread=function(w){ var e=byWin(w); if(e){ readHead(e, w); drawHead(); save(); } };
  /* 칸 문서의 조수 창과, 남은 칸을 둔 메뉴 시트·＋ 가 묻는다(이슈 #20835·#20863, web/secwin.js `tier`, web/sheet.js·web/fab.js `buried`) — top 은 그 창의 지금 기록 칸이 합쳐진 기록의 맨 위인가, mine 은 그 칸의 되감기가 창을
     닫으려는 뒤로가 아닌가(껍데기가 되감는 중이거나, 가린 칸에 남은 기록을 뒤로가 걷었다) */
  window.wdStage.tier=function(w){ var e=byWin(w); return e?{top:topmost(e), mine:going>0||!!e.cov&&e.cov.i===paneIndex(e)&&Date.now()-e.cov.at<3000}:null; };
  /* 위층 번호만으로는 모자란다 — 탭을 셋 넘게 오가면 껍데기가 새 칸을 안 쌓아 다른 탭의 칸이 같은 번호로 위에 놓인다. 그래서 칸 몫 표의 차례(q)까지 본다.
     아직 못 센 칸이 있거나 제 칸이 없으면 맨 위로 친다 */
  function topmost(e){
    var all=gather(), m=e.marks, i=paneIndex(e);
    return !m.length||i!==m.length||P.topMark(m[m.length-1], all, topNo());
  }
  function tabOf(e){ var hit=null; each(function(x, k){ if(x===e)hit=k; }); return hit; }
  /* 칸 문서가 제 바로 아래 단계의 앱 경로를 묻는다 — 대화 면이 목록으로 떠날 때 아래가 목록이면 뒤로, 아니면 목록을 새로 연다(이슈 #20544,
     web/plainops.js `leave`). 아래가 없거나 모르는 창이면 빈 글 */
  window.wdStage.under=function(w){ var e=byWin(w), k=e&&tabOf(e), s=k?stacks[k]:null, i=s?s.indexOf(e):0; return i>0?s[i-1].url.split('?')[0]:''; };

  /* ── 검색 결과로 돌아오기(이슈 #20682) — 결과로 떠난 칸에 되살릴 값(`again`)을 적고 이력 칸을 하나 더 센다(`finds`). 뒤로로 그 칸이 드러나면
     검색 창을 기록 칸 없이 다시 열고(`held` {s 되살릴 값, seen 창이 떴다}), 미리 쌓아 둔 칸이 그 창을 닫는 뒤로 한 번이 된다. 뒤로 온 때는
     누름이 없어 그때 쌓으면 다음 뒤로가 관제소를 떠난다(`cold`) ── */
  var FIND_MS=3000;
  function heldTop(){
    var t=topOf(cur);
    return t&&t.held?t:null;
  }
  function refind(e){
    if(!e||!e.again)return;
    e.held={s:e.again, seen:false};
    e.again=null;
    reopen(e);
  }
  /* 되살릴 창을 연다 — 쉬던 칸이면 실린 뒤(`landed`)에 다시 불린다 */
  function reopen(e){
    var w=win(e);
    if(!e.held||e.held.seen||e.loading||e.fail||!w||!w.__wdStageLanded)return;
    try{ if(w._sw&&w._sw.again)e.held.seen=!!w._sw.again(e.held.s); }catch(x){}
  }
  /* 껍데기가 되살린 창을 닫는다 — 거짓이면 아직 안 떠 있었다(닫을 것이 없으니 뒤로는 그다음으로 간다) */
  function shut(e){
    var h=e.held, w=win(e);
    e.held=null;
    try{ if(h.seen&&w&&w._sw&&w._sw.off)w._sw.off(); }catch(x){}
    return h.seen;
  }
  /* 되살린 창이 뒤로 아닌 길로 닫혔다 — 덤 칸을 걷는다. 집 첫 단계면 그 칸이 지킴 칸이 된다 */
  function unfind(e){
    if(!e.held)return;
    e.held=null;
    if(atEnd())guard=true;
    return run(sync);
  }
  /* 옮기기 직전 — `take` 가 곧 가져간다. 화면이 안 바뀌는 결과(새 창으로 열림 등)면 시한 뒤에 버린다 */
  foundOf=function(w, s){
    var e=byWin(w), f;
    if(!started||!e||e!==topOf(cur))return;
    f=e.found={s:s};
    if(e.held)e.held.seen=false;
    setTimeout(function(){ if(e.found===f){ e.found=null; unfind(e); } }, FIND_MS);
  };
  unfoundOf=function(w){ var e=byWin(w); if(!e)return null; e.found=null; return unfind(e); };
  function tabName(tab){ return P.isMenu(tab)?NAMES.menu||'메뉴':NAMES[tab]||tab; }
  /* 탭의 i 번째 단계 이름 — 하단 탭의 첫 단계는 탭 이름, 그 밖은 그 화면 이름(`nameOf`) */
  function stepName(tab, i, up){ var e=(stacks[tab]||[])[i]; return i===0&&!P.isMenu(tab)?tabName(tab):P.nameOf(e, up)||tabName(tab); }
  function hint(){ return tabName(HOME)+' 첫 화면이다 — 한 번 더 뒤로 가면 앱이 닫힌다'; }

  /* 칸 기록 — url 은 표지 질의·조각 뗀 앱 주소(`canon`), hash 는 조각. rest 는 iframe 없이 주소만 든 칸({anchor} — 드러날 때 싣고 그
     자리로), marks 는 그 칸이 합쳐진 기록에 남긴 칸 몫 칸({g 무리, q 차례} — `rewind`), want 는 껍데기 go 가 되감은 칸을 다시 실을 주소,
     head 는 칸 문서의 머리 글 셋, spot 은 그 칸에서 다음 단계를 연 원소(뒤로 나오면 거기로 초점). place 는 실린 뒤 돌려놓을 자리(anchor),
     after 는 첫 그림 뒤 한 번 할 일(깊은 진입의 부모 싣기), opened 는 iframe 을 세운 때, slowT·lostT 는 느림·못 불러옴 시계, box 는 그 상자.
     작업 8: seq 는 그 칸 문서가 본 마지막 변경 번호, news 는 덮인 동안 바뀌었다(드러날 때 받는다), dk 는 껍데기 표지 「보이는 칸이 아님」(칸
     문서의 document.hidden — `S.cloak`), paint 는 지금 문서의 첫 그림 시각(칸 창 시계), meter 는 그 첫 그림을 기다리는 재는 줄 */
  function mk(url, name){
    return {id:'s'+(nextNo++), url:P.canon(url), hash:P.hashOf(url), name:name||'', el:null, frame:null, rest:null, loading:false, fail:false,
            born:Date.now(), saw:0, past:[], marks:[], want:null, head:null, spot:null, goal:null, mute:false, dropped:false,
            place:null, after:null, opened:0, slowT:0, lostT:0, box:null, seq:0, news:false, dk:null, paint:null, meter:null, how:'open',
            again:null, held:null, found:null};
  }
  /* 칸을 세운다 — 감싸개 .sg-slot 안 iframe 과 불러오는 중 막대. 이미 섰으면 그대로, rest 칸이면 그 주소로 새로 싣는다 */
  function ensure(e, i){
    if(!e.el){
      bury(e);
      var el=document.createElement('div'), f=document.createElement('iframe'), bar=document.createElement('div');
      el.className='sg-slot off loading';
      el.inert=true;
      el.setAttribute('aria-hidden', 'true');
      bar.className='sg-bar';
      f.title=e.name||'';
      f.allow='screen-wake-lock';   /* 칸 문서의 화면 켜 두기(같은 출처여도 iframe 은 allow 가 있어야 한다 — 판 3 작업 4) */
      f.addEventListener('load', function(){ if(e.frame===f)loadedFrame(e); });
      f.src=P.slotHref(e.url+(e.hash||''), base());
      el.appendChild(f);
      el.appendChild(bar);
      if(e.rest&&e.rest.anchor)e.place=e.rest.anchor;   /* 쉬던 칸 — 실린 뒤 그 자리로 */
      if(e.rest)e.how=P.wakeHow(e.rest);              /* 쉬던 칸 깨우기 'wake'(칸 문서가 새로 연 것으로 치지 않는다), 안 실린 사슬 칸은 'open' */
      e.el=el; e.frame=f; e.rest=null; e.loading=true; e.fail=false; e.past=[]; e.want=null; e.opened=Date.now();
      e.dk=null; e.paint=null; e.news=false;
      slotsEl.appendChild(el);
      built++;
      watch(e);
      turnAll();
      cap();
    }
    if(i!=null)e.el.style.zIndex=String(i+1);
    return e.el;
  }
  /* 칸을 걷는다 — 그 칸이 합쳐진 기록에 남긴 칸 몫은 lost 로 옮긴다(sync 의 rewind 가 넘을 때 센다) */
  function drop(e){
    if(!e||e.dropped)return;
    unDrag(e);
    e.dropped=true;
    e.meter=null;
    bury(e);
    unwatch(e);
    if(e.el&&e.el.parentNode)e.el.parentNode.removeChild(e.el);
    e.el=null; e.frame=null; e.box=null;
    keepLive(liveN());                                 /* 걷은 만큼 줄어든 수 — 버려지기 전 마지막 값이 부풀지 않게 */
  }
  function bury(e){
    if(e.frame)tally(e);
    (e.marks||[]).forEach(function(m){ lost.push({g:m.g, q:m.q, dead:true}); });
    e.marks=[];
  }
  /* 칸 창이 지금 칸 뒤에 둔 기록 칸 수 — 되돌아가는 중인 칸(goal)은 갈 자리의 수, 못 읽으면 null */
  function paneIndex(e){
    if(e.goal!=null)return e.goal;
    var w=win(e);
    try{ var N=w&&w.navigation; if(N&&N.currentEntry&&N.currentEntry.index>=0)return N.currentEntry.index; }catch(x){}
    return null;
  }
  /* marks 를 칸 창의 지금 수에 맞춘다 — 줄었으면(거슬러 감) 위를 버리고, 늘었으면(제출·같은 문서 push) 지금 위층 번호의 무리로 적는다.
     껍데기 go 가 도는 동안은 늘리지 않는다(되감기는 sync 가 이미 marks 에서 뺐고 칸 창의 수는 그 뒤에 따라온다) */
  function tally(e){
    var m=e.marks, idx=paneIndex(e);
    if(idx==null)return m.length;
    if(idx<m.length)m.length=idx;
    else if(!going)while(m.length<idx)m.push({g:hist, q:++seq});
    return m.length;
  }
  /* 칸 안에 지금 열린 겹침(시트·＋·검색 창·그림 덮개·예약·화면 보내기)이 있나 — 0|1(판 3 정한 것 1). 남은 같은 문서 칸만으로는 아니다 */
  function openLayer(w){
    try{ return P.layerOpen(w.history.state, function(s){ return !!w.document.querySelector(s); })?1:0; }catch(x){ return 0; }
  }
  function fabGoing(w){ try{ return P.fabLeaving(w.history.state); }catch(x){ return false; } }
  /* 칸 창이 지금 칸 뒤에 둔 같은 문서 기록 칸 수(닫힌 시트가 남긴 칸·화면의 같은 문서 push) — 칸 문서의 history.back 은 그 칸을 걷는다 */
  function sameLeft(w){
    var k=0, N, es, c, i;
    try{
      N=w.navigation;
      if(N&&N.entries&&N.currentEntry){ es=N.entries(); c=N.currentEntry.index; for(i=0;i<c;i++)if(es[i]&&es[i].sameDocument)k++; }
    }catch(x){}
    return k;
  }

  /* 칸 문서가 제 안의 뒤로에 이름을 달았고(「이슈 둘레」가 옮겨 다닌 가운데, 이슈 #20806) 실제로 물러설 칸이 있나 — 그러면 머리 단추와 가장자리
     끌기도 기기의 뒤로처럼 그 문서 안에서 한 칸 물러선다. 이름을 안 단 문서에 남은 칸(닫힌 시트가 남긴 것)은 단추가 세지 않는다 */
  function ownBack(e){ var w=win(e); return !!(w&&e.head&&e.head.back&&sameLeft(w)); }
  function goInside(e){ return callSlot(win(e), 'wdStage', 'inBack'); }

  /* ── 보이기·움직임 ── */
  function on(el){ el.classList.remove('off'); el.inert=false; el.removeAttribute('aria-hidden'); }
  function unset(el){ el.style.willChange=''; el.style.transform=''; el.style.opacity=''; el.style.removeProperty('--dim'); }
  function off(el){ el.classList.add('off'); el.inert=true; el.setAttribute('aria-hidden', 'true'); unset(el); el.classList.remove('lift'); }
  function width(){ return (slotsEl&&slotsEl.clientWidth)||window.innerWidth||360; }
  /* transform 은 `esqFeel.follow` 하나가 쓴다(작업 7 의 끌기와 같은 값) */
  function mover(el){
    var F=feel();
    return F&&F.follow?F.follow(el, 'x'):{set:function(v){ el.style.transform='translateX('+v+'px)'; }};
  }
  /* 위 칸이 d 만큼 오른쪽에 있을 때 — 아래 칸은 폭의 recede 만큼 왼쪽에서 따라오고 dim 만큼 어둡다(시제품 place).
     움직이는 동안 칸은 따로 한 층이다(`will-change`, `unset` 이 걷는다). 안 그러면 브라우저가 화면 밖에 있는 글자를 그릴 것에서 빼고, 칸이 선 뒤에도
     다시 안 넣을 때가 있다 — 메모 화면의 ＋ 가 아이콘 없는 네모로 남았다(이슈 #20861) */
  function place(top, below, d, w){
    if(top)top.style.willChange='transform';
    if(below)below.style.willChange='transform';
    if(top)mover(top).set(d);
    if(below){ var p=1-d/w; mover(below).set(-T.recede*w*p); below.style.setProperty('--dim', String(T.dim*p)); }
  }
  function bz(a, c, t){ return 3*a*(1-t)*(1-t)*t+3*c*(1-t)*t*t+t*t*t; }
  function dbz(a, c, t){ return 3*a*(1-t)*(1-t)+6*(c-a)*(1-t)*t+3*(1-c)*t*t; }
  function curve(css){
    var m=/cubic-bezier\(([^)]+)\)/.exec(css||''), v=m?m[1].split(',').map(Number):[0.2, 0, 0, 1];
    return function(x){
      var t=x, i, xt, dx;
      for(i=0;i<8;i++){ xt=bz(v[0], v[2], t)-x; dx=dbz(v[0], v[2], t); if(Math.abs(xt)<1e-4||!dx)break; t-=xt/dx; }
      return bz(v[1], v[3], Math.max(0, Math.min(1, t)));
    };
  }
  /* dur 동안 ease 곡선으로 f(0~1) — 움직임 줄이기면 끝값 한 번. 창이 가려져 rAF 가 서도 시한 뒤에 끝낸다 */
  function tween(dur, ease, f){
    return new Promise(function(res){
      var done=false, y=curve(ease), t0;
      function end(){ if(done)return; done=true; f(1); res(); }
      if(!dur||still()){ end(); return; }
      t0=performance.now();
      setTimeout(end, dur+400);
      (function step(now){
        if(done)return;
        var x=Math.min(1, ((now||performance.now())-t0)/dur);
        if(x>=1){ end(); return; }
        f(y(x));
        requestAnimationFrame(step);
      })(t0);
    });
  }
  /* 차례 — 움직임 하나가 끝나야 다음 것이 돈다. 도는 동안(inflight) 들어온 누름은 버린다. 껍데기에 고르개(web/navpick.js)가 서 있으면 먼저 걷는다 —
     그 기록 칸이 맨 위에 남은 채 이력 칸을 맞추면(`sync`) 뒤로 갈 수가 하나 어긋난다 */
  function run(f, m){
    inflight++;
    function go(){ meas=m||null; return f(); }
    queue=(queue||Promise.resolve()).then(function(){ var c=window.wdNavPick&&window.wdNavPick.close(); return c?c.then(go):go(); })
      .catch(function(err){ try{ console.error(err); }catch(x){} }).then(function(){ meas=null; inflight--; });
    return queue;
  }

  /* ── 이력 칸 맞추기(시제품 need·sync·go) ── */
  function addr(){
    var t=topOf(cur);
    return t?P.topAddr(t.url, t.hash, base()):location.pathname+location.search+location.hash;
  }
  /* 폰의 「공유」로 넣고 열린 화면(이슈 #20652) — 앱이 그것을 들고 있는 동안은 연 자리(`floor`) 아래의 이력 칸과 지킴 칸을 안 쌓는다. 쌓으면 폰의 뒤로 가기가
     「어디에 넣을까」 대신 목록으로 간다. 거기서 더 들어간 단계는 그대로 쌓고, 보내면 앱이 비우니 다음 맞추기부터 보통 때와 같다 */
  var floor=null;
  function lent(){
    try{
      var s=window.wdNative&&window.wdNative.share, r=s&&JSON.parse(sessionStorage.getItem('wd:share'+base())||'null');
      return !!r&&r.no===s.no;
    }catch(x){ return false; }
  }
  function needNow(){
    if(floor===null||!lent())return P.need(st().length, under(), guard);
    return Math.max(0, P.need(st().length, under(), false)-floor);
  }
  /* 브라우저의 뒤로 뒤에 아직 누름이 없다(이슈 #20682) — 이때 쌓은 칸은 `userActivation` 이 살아 있어도 Chrome 이 이 문서의 칸을 모두 건너뛸 것으로
     친다(안드로이드 Chrome 149 실측: 다음 뒤로 한 번이 관제소를 떠났다). 다음 누름이 쌓는다. 한 누름에 칸을 둘 쌓는 것은 괜찮다 */
  var cold=false;
  function active(){ try{ return !!(navigator.userActivation&&navigator.userActivation.isActive); }catch(e){ return false; } }
  /* 위층 go — P.trail 이 popstate(없으면 GO_WAIT 시한)를 기다린다. 그동안 칸 창의 traverse 는 껍데기가 낸 것이다(going) */
  var TR=P.trail({go:function(n){ going++; history.go(n); }, top:topNo, later:function(f, ms){ setTimeout(f, ms); },
                  done:function(){ setTimeout(function(){ going--; }, 50); }}, GO_WAIT, GO_LATE);
  /* 버려진 go 를 받아들인다 — 집 첫 단계에서 지킴 칸 하나 위에 섰으면 그 칸을 지킴 칸으로 친다(need 가 1 이 되어 위층과 맞는다) */
  function adoptGuard(){
    if(!atEnd()||guard||topNo()!==hist+1)return false;
    guard=true; hist=topNo();
    return true;
  }
  /* 칸마다 칸 몫을 새로 세어 모두 모은다 — live 를 주면 산 칸을 거기 담는다 */
  function gather(live){
    var all=lost.slice();
    each(function(e){ if(e.dropped||!e.frame)return; tally(e); if(live)live.push(e); all=all.concat(e.marks); });
    return all;
  }
  /* 앞으로 가는 단계의 칸을 움직임보다 먼저 쌓는다(이슈 #20682) — 움직임이 끝난 뒤(`sync`)에 쌓으면 그 사이 누른 OS 뒤로가 아래 칸을 걷어 가고,
     다음 뒤로가 관제소를 떠난다. 되감을 것이 있으면 `sync` 에 맡긴다 */
  function ahead(){
    var n=needNow();
    if(P.rewind(gather(), hist, n).k)return;
    if(hist<n)fill(false);
    lift();                                        /* 쌓을 것이 없어도 다른 탭의 칸이 위에 있을 수 있다 */
  }
  /* 맨 칸에 조수 창이 열려 있으면 그 기록 칸이 맨 위에 있게 한다(이슈 #20835) — 창은 탭을 떠나도 열린 채라, 돌아오며 쌓은 껍데기의 칸이나 다른 탭의
     칸이 그 위에 놓인다. 두면 뒤로 한 번이 창을 두고 화면을 되돌린다. 누름 없이는 쌓지 않는다(`cold`) */
  function secStep(){ var w=win(topOf(cur)); try{ return !!(w&&w.wdSecWin&&w.wdSecWin.stepBack&&w.wdSecWin.stepBack()); }catch(x){ return false; } }
  function lift(){ if(active()&&!cold)callSlot(win(topOf(cur)), 'wdSecWin', 'restack'); }
  /* 쌓인 칸을 needNow() 에 맞춘다 — 넘치면(그 위의 칸 몫 칸과 함께, `rewind`) 뒤로 가서 버리고, 모자라면 쌓는다(pushNow 가 참일 때만).
     그 go 로 칸 몫이 넘겨진 산 칸(숨은 탭 칸 포함)은 제출 앞 문서로 되감기므로 지금 주소를 want 로 적어 두고 다시 서면 그리로 옮긴다
     (goal 은 되감긴 뒤의 수 — Chromium 은 위층 popstate 뒤에 칸 문서가 설 수 있어 그 사이 tally 가 옛 수를 읽지 않게) */
  function sync(){
    var n=needNow(), live=[], r=P.rewind(gather(live), hist, n);
    hist=r.t;
    lost=lost.filter(function(m){ return P.stays(m, r); });
    live.forEach(function(e){
      var kept=e.marks.filter(function(m){ return P.stays(m, r); });
      if(kept.length<e.marks.length){ e.marks=kept; e.goal=kept.length; e.want=e.url+(e.hash||''); }
    });
    return TR.settle(r.k, hist, topNo(), adoptGuard).then(function(){ fill(false); lift(); readdress(); });
  }
  /* 지금 선 위층 칸의 주소를 보이는 화면 것으로 — go 로 내려선 칸은 그 칸을 쌓을 때의 주소를 들고 있다. 다시 읽기가 이 주소로 되살린다 */
  function readdress(){ try{ history.replaceState(history.state, '', addr()); }catch(x){} }
  function topNo(){ var s=history.state; return s&&typeof s.wdStage==='number'?s.wdStage:0; }
  function fill(act){
    var n=needNow();
    if(hist>=n||!P.pushNow(mode, act||(active()&&!cold)))return;
    while(hist<n){
      hist++;
      try{ history.pushState({wdStage:hist}, '', addr()); }catch(x){ hist--; break; }
    }
    lift();
  }
  /* 누름 하나(껍데기·칸 문서의 캡처 click, 칸 문서가 누름 안에서 칸을 쌓기 직전) — 집 첫 단계면 지킴 칸을 이 누름 안에서 쌓고, 모자란 칸을 채운다(tap 갈래).
     맨 칸에 겹침(시트·검색 창)이 서 있으면 쌓지 않는다 — 그 겹침 칸보다 위에 껍데기 칸이 놓이면 OS 뒤로가 겹침 대신 껍데기 칸을 걷는다
     (작업 9 장면 sheet: 행 길게 누름의 시트가 선 뒤 오는 click). 겹침이 닫힌 뒤 다음 누름이 채운다 */
  function tapped(){
    cold=false;
    if(!started||inflight)return;
    var w=win(topOf(cur));
    if(w&&(openLayer(w)||fabGoing(w))){ lift(); return; }
    if(atEnd()&&!guard)guard=true;
    fill(true);
    lift();                                        /* 닫힌 시트가 남긴 칸이 창의 칸 위에 있을 수 있다 */
  }
  /* 칸 문서가 누름 안에서 스스로 칸을 쌓기 직전(`navigate`)에도 tapped 를 부른다(이슈 #20806) — click 보다 앞선 사건(손가락 떼기, 키)에서 쌓는 화면은
     click 을 기다리면 제 칸 위에 껍데기 칸이 놓여, 뒤로 한 번이 그 화면의 앞자리가 아니라 껍데기의 아래 단계로 간다. click 이 여는 시트의 칸도
     껍데기 칸 위에 놓이니 차례는 같다. pressing 은 그 사건이 도는 동안만 그 칸 창이다 — 타이머나 싣는 중의 쌓기는 누름이 아니다 */
  var pressing=null;
  function pressIn(w){
    ['pointerup', 'keydown'].forEach(function(t){
      w.addEventListener(t, function(ev){
        if(ev.key==='Escape')return;
        pressing=w;
        setTimeout(function(){ pressing=null; }, 0);
      }, true);
    });
  }
  function onPop(ev){
    sweep();
    if(TR.pop())return;
    cold=true;
    var s=history.state, at=s&&typeof s.wdStage==='number'?s.wdStage:0, was=hist;
    hist=at;
    if(at>=was){                                       /* 앞으로 가기 — 화면은 두고 주소만 맞춘다. 더 쌓인 칸은 지킴 칸으로 치거나 되감는다(이슈 #20682) */
      if(at>was&&atEnd())guard=true;
      readdress();
      if(at>was&&hist>needNow())run(sync);
      return;
    }
    /* 보이는 칸에 조수 창이 열려 있는데 껍데기의 칸이 걷혔다 — 창의 칸이 그 밑에 묻혀 있었다(누름이 없어 `lift` 가 못 쌓았다). 창만 닫고 화면은 둔다.
       모자란 칸은 다음 누름이 채운다(이슈 #20835) */
    if(secStep())return;
    if(atEnd()){ guard=false; say(hint()); return; }    /* 지킴 칸이 걷혔다 — 다음 뒤로는 앱 밖 */
    /* 누름이 쌓는 칸보다 뒤로가 먼저 떠났으면 한 번에 두 칸이 내려온다(이슈 #20682, 안드로이드 Chrome 149) — 모자란 칸은 누름이 없어 못 쌓고
       `history.go(1)` 로도 되찾아지지 않는다. 내려온 칸 수 안에서 화면도 더 물러서 맞춘다. 안 그러면 다음 뒤로가 관제소를 떠난다 */
    run(function(){
      var left=was-at;
      return (function step(){
        return back('os').then(function(){ return --left>0&&needNow()>at?step():sync(); });
      })();
    }, timed('stage-back', clockOf(window, ev&&ev.timeStamp)));
  }

  /* ── 단계 움직임 ── */
  /* 새 단계 — 새 칸이 폭에서 밀려 들어오고 아래 칸은 물러나 어두워진다. 아래 칸은 살아 있다(가려질 뿐). cell 은 새로 짓지 않고 올릴 칸 */
  function push(url, cell){
    var s=st(), below=s[s.length-1], e=cell||mk(url), w=width(), bel=below&&below.el;
    if(below)below.spot=activeIn(below);
    s.push(e);
    ensure(e, s.length-1);
    ahead();
    on(e.el);
    reveal(e);
    e.el.classList.add('lift');
    place(e.el, bel, w, w);
    drawHead();
    drawTabs();
    return tween(T.dur, T.inEase, function(x){ place(e.el, bel, w*(1-x), w); }).then(function(){
      if(bel&&below.el===bel)off(bel);
      e.el.classList.remove('lift');
      unset(e.el);
      e.saw=Date.now();
      shown();
      focusHead();
      return sync();
    });
  }
  /* 탭 tab 의 더미를 n 번째 칸까지 걷는다 — 지금 탭이면 위 칸이 오른쪽으로 나가고(how 'drag' 는 끌기가 이미 옮겼다) 아래 칸이 돌아온다
     (산 칸이면 how 'back'). 다른 탭이면 움직임 없이 걷기만 한다. 걷힌 칸은 지운다 — 그 칸이 합쳐진 기록에 남긴 칸 몫은 `drop`→`bury` 가
     lost 로 옮기고, 이력 칸 맞추기(`rewind` 로 그 몫까지 넘는 go)는 부르는 쪽 몫(sync) */
  function popTo(tab, n, how){
    var s=stacks[tab];
    if(!s||n<0||n>=s.length-1)return Promise.resolve();
    if(tab!==cur){ s.splice(n+1).forEach(drop); turnAll(); save(); return Promise.resolve(); }
    var top=s[s.length-1], target=s[n], w=width(), j, p;
    if(target.el)target.how='back';                 /* 뒤로로 드러난 산 칸 — 쉬던 칸이면 ensure 가 'wake' */
    ensure(target, n);
    if(how!=='tab')refind(target);
    on(target.el);
    reveal(target);
    for(j=n+1;j<s.length-1;j++)if(s[j].el)off(s[j].el);
    if(how==='drag')p=Promise.resolve();
    else{
      top.el.classList.add('lift');
      place(top.el, target.el, 0, w);
      p=tween(T.dur, T.outEase, function(x){ place(top.el, target.el, w*x, w); });
    }
    return p.then(function(){
      s.splice(n+1).forEach(drop);
      unset(target.el);
      target.saw=Date.now();
      shown();
      focusSlot(target);
    });
  }
  /* 한 단계 뒤로(사다리 overlay·pop·prev·home) — 되살린 검색 창이 서 있으면 그것만 닫는다. 더미가 있으면 하나 걷고, 첫 단계면 앞에 보던 탭(보던 단계
     그대로), 없으면 집 탭 첫 단계로, 더 갈 곳이 없으면 그대로(앱 밖은 브라우저 몫). 떠난 탭은 본 차례에 적지 않는다 — 더미는 산 채로 남는다 */
  function back(how){
    var s=st(), t, h, from, p;
    if((t=heldTop())&&shut(t))p=Promise.resolve();
    else if(s.length>1)p=popTo(cur, s.length-2, how);
    else if((t=prevTab())!==null||cur!==HOME){
      from=topOf(cur);
      if(t!==null){ order=order.slice(0, order.lastIndexOf(t)); cur=t; refind(topOf(t)); }
      else{
        h=stacks[HOME];
        if(h&&h.length>1)h.splice(1).forEach(drop);      /* 이력 칸을 첫 단계 몫 하나만 쌓아 두었다(`below`) */
        order=[]; cur=HOME;
      }
      t=topOf(cur);
      if(t&&t.el)t.how='back';
      p=fadeTo(cur, null, null, from);
    }
    else p=Promise.resolve();
    return p.then(function(){
      if(atEnd()){ if(how==='os'){ guard=false; say(hint()); } else guard=true; }
    });
  }
  /* 머리의 ‹ 가 하는 것. 뜬 것부터 닫는다(이슈 #20835) — 카드, ＋ 판, 조수 창이 제 popstate 로 닫힌다. 둘째 누름이 화면을 나간다 */
  function stepOff(at){
    var e=topOf(cur), w=win(e);
    if(w&&openLayer(w)&&topmost(e)){ w.history.back(); return; }
    if(secStep())return;
    if(ownBack(e)){ goInside(e); return; }
    run(function(){ return back('btn').then(sync); }, timed('stage-back', clockOf(window, at)));
  }
  /* 탭을 겹쳐 바꾼다(150ms) — 그 탭 맨 칸이 떠오르고 앞 칸은 가려진다(살아 있다). 다른 탭으로 가면 앞으로 가는 이동이라 본 차례에
     지금 탭을 적는다 — 뒤로(`back`)와 `arrive` 는 cur 를 먼저 바꾸고 부른다. url 은 그 탭 더미가 없을 때의 첫 칸 주소, drops 는 바꾼 뒤 걷을 칸, from 은 앞 칸(주지 않으면 지금 탭 맨 칸) */
  function fadeTo(tab, url, drops, from){
    var s, top;
    from=from||topOf(cur);
    if(tab!==cur)order=P.visit(order, cur, tab);
    cur=tab;
    if(!stacks[tab]||!stacks[tab].length)stacks[tab]=[mk(url||P.rootOf(tab))];
    s=stacks[tab];
    top=s[s.length-1];
    ensure(top);
    ahead();
    each(function(x){ if(x.el&&x!==top&&x!==from)off(x.el); });
    top.el.style.zIndex='99';
    on(top.el);
    reveal(top);
    turnAll();                                     /* 갈 탭 맨 칸의 가림을 걷고 떠나는 칸을 가린다 — 겹쳐 바꾸는 동안부터 */
    top.el.style.opacity='0';
    drawHead();
    drawTabs();
    return tween(T.fade, T.outEase, function(x){ top.el.style.opacity=String(x); }).then(function(){
      if(!top.el)return;
      top.el.style.opacity='';
      top.el.style.zIndex=String(s.indexOf(top)+1);
      if(from&&from!==top&&from.el)off(from.el);
      (drops||[]).forEach(drop);
      top.saw=Date.now();
      shown();
      focusSlot(top);
    });
  }
  /* 하단 탭 누름 — 켜진 탭이면 다시 누름(판단 51): 첫 단계로 걷기 · 맨 칸의 다음 보기(이슈 #20564) · 맨 칸 맨 위로 · 맨 칸 묶음 시트 */
  function switchTab(tab){
    if(tab!==cur)return fadeTo(tab).then(entered).then(sync);
    var s=st(), r=P.retap(s.length, FOLDED), e=topOf(cur), w=win(e);
    if(r==='first')return popTo(cur, 0, 'tab').then(function(){ if(atEnd())guard=true; entered(); return sync(); });
    if(r==='top'&&viewNext(e, w))return Promise.resolve();
    try{
      if(r==='top')w.scrollTo({top:0, behavior:still()?'auto':'smooth'});
      else if(w.esqSheet&&w.esqSheet.here)w.esqSheet.here();
    }catch(x){}
    return Promise.resolve();
  }
  /* ── 하단 칸으로 보기 바꾸기(이슈 #20564, 판정과 보기 줄은 web/navviews.js) ──
     `pv` 는 옮기는 중인 보기 {e, i, names} — 새 문서가 설 때까지(landed) 하단 점은 이것을 따른다. 옛 문서의 줄은 `press` 가 바로 옮겨 두므로 받는 동안
     또 누르면 거기서 다음을 세고, 그 칩의 이동이 앞 이동을 버린다. 새 문서가 실리는 도중이라 줄이 없으면 `late` 로 적어 두었다가 서는 대로 누른다 */
  var pv=null, enterAt=0, navBusy=0;      /* navBusy — 이때까지는 하단 줄을 누르는 중으로 친다(ms 시각) */
  function entered(){ var e=topOf(cur); enterAt=Date.now(); if(e&&e.loading)e.enter=true; }      /* 탭에 막 들어왔거나 첫 단계로 걷었다 — 아직 안 실린 칸은 실릴 때 다시 센다 */
  function viewBar(e){ var V=window.wdNavViews, w=win(e); return V&&w&&w.__wdStageLanded&&!e.fail?V.bar(w):null; }
  function viewOf(e){ var b=pv&&pv.e===e?pv:e&&viewBar(e); return b?{i:b.i, names:b.names}:null; }
  /* 참이면 이 누름은 여기서 끝났다 — 거짓이면 맨 위로 */
  function viewNext(e, w){
    var V=window.wdNavViews, Q=V&&V.pure, v, b, mode=navEl&&navEl.getAttribute('data-retap');
    if(!Q||!FOLDED||!e)return false;
    if(Q.early(enterAt, Date.now(), kv('again', 600)))return true;
    b=viewBar(e); v=viewOf(e);
    if(Q.retap({deep:false, bar:!!v, shown:b?V.seen(w, b):!!v, mode:mode})!=='next')return false;
    V.buzz();
    viewGo(e, Q.next(v.i, v.names.length), v.names);
    return true;
  }
  function viewGo(e, i, names){
    var b=viewBar(e);
    pv={e:e, i:i, names:names, late:!b, d:b?win(e).document:null};
    if(b)window.wdNavViews.press(win(e), i, function(){ if(pv&&pv.e===e&&pv.i===i)pv=null; drawViews(); });      /* 이동이 안 시작됐다 — 적어 둔 보기를 거두고 줄이 말하는 대로 */
    drawViews();
  }
  function viewLeaving(e, w){ return !!pv&&pv.e===e&&pv.d===w.document; }
  /* 칸 문서가 섰다 — 적어 둔 보기가 있으면 누르고, 아니면 이 문서의 줄이 정본이다 */
  function viewLanded(e){
    var p=pv&&pv.e===e?pv:null, b;
    if(e.enter){ e.enter=false; if(e===topOf(cur))enterAt=Date.now(); }
    if(!p)return;
    pv=null;
    b=p.late?viewBar(e):null;
    if(b&&b.i!==p.i&&b.chips[p.i])viewGo(e, p.i, b.names);
  }
  function drawViews(){
    var V=window.wdNavViews, cs, i, a=null, top=topOf(cur);
    if(!V||!navEl)return;
    cs=navEl.querySelectorAll('a[data-views]');
    for(i=0;i<cs.length;i++)if(cellTab(cs[i])===cur)a=cs[i];
    V.show(a, a&&st().length===1&&navEl.getAttribute('data-retap')==='view'?viewOf(top):null);
  }
  /* 고르개(web/navviews.js)가 묻는다 — 그 칸 첫 단계의 지금 보기, 아직 안 연 탭이면 -1 */
  S.viewAt=function(href, views){
    var s=stacks[pathOnly(P.canon(href))], e=s&&s[0], v=viewOf(e);
    return v?v.i:e?window.wdNavViews.pure.at(views, base()+e.url):-1;
  };
  /* 고르개에서 골랐다 — 그 탭의 첫 단계를 그 보기로. 줄이 선 산 칸이면 칩을 누르고(거르기 글이 남는다), 아니면 등록된 주소 url 로 연다 */
  S.viewPick=function(href, i, url){
    var tab=pathOnly(P.canon(href)), s=stacks[tab], e=s&&s[0];
    if(TABS.indexOf(tab)<0)return;
    if(inflight){ queue.then(function(){ S.viewPick(href, i, url); }); return; }
    run(function(){
      var b=e&&viewBar(e), p, moves=tab!==cur||st().length>1;
      if(!e)return fadeTo(tab, P.canon(url)).then(entered).then(sync);
      if(b){ if(b.i!==i){ if(tab===cur)window.wdNavViews.buzz(); viewGo(e, i, b.names); } }
      else if(e.frame&&!e.fail)pass(e, P.canon(url));
      else{ e.url=P.canon(url); e.hash=''; e.rest=null; if(e.fail)reload(e); }      /* 쉬던 칸은 아래에서 깨며 이 주소로, 못 불러온 칸은 지금 다시 */
      if(!moves){ if(atEnd())guard=true; fill(false); return null; }      /* 첫 단계에 선 채 보기만 바꿨다 — 맞출 이력 칸이 없다. 집 첫 단계면 지킴 칸은 세운다 */
      p=popTo(tab, 0, 'tab');
      if(tab!==cur)p=p.then(function(){ return fadeTo(tab); });
      return p.then(function(){ if(atEnd())guard=true; entered(); return sync(); });
    }, timed('stage-tab', clockOf(window)));
  };
  /* 칸 안 이동이 단계 1 탭 뿌리로 간다(route 'tab') — 지금 탭이면 첫 단계로, 아니면 그 탭으로 */
  function toTab(tab, url){
    if(tab===cur)return popTo(cur, 0, 'tab').then(function(){ if(atEnd())guard=true; return sync(); });
    return fadeTo(tab, url).then(sync);
  }
  /* 메뉴 화면(route 'menu', 이슈 #20682) — 메뉴 화면에서 열었으면 그 더미에 쌓는다(머리에 「‹ 대시보드」가 선다). 같은 화면이 그 아래에 이미
     있으면 두 번 두지 않는다 — 빼고 쌓되, 쓰던 글이 있으면 그 칸을 글째로 위로 옮긴다. 다른 탭에서 열었으면 그 경로의 「메뉴」 칸으로 가고, 앞서
     연 더미가 남아 있으면 새로 연다. 쓰던 글이 든 더미는 그대로 앞에 세운다 */
  function openMenu(url){
    var key=P.menuKey(P.canon(url)), path=P.rootOf(key), s=st(), old=stacks[key]||null, kept=null, i, e;
    if(old&&key!==cur&&old.some(keepsDraft))return fadeTo(key).then(sync);
    if(P.isMenu(cur)){
      for(i=s.length-2;i>=0;i--){
        e=s[i];
        if(pathOnly(e.url)!==path)continue;
        if(keepsDraft(e)){ if(kept)continue; kept=e; }
        s.splice(i, 1);
        if(e!==kept)drop(e);
      }
      s.forEach(function(x, n){ if(x.el)x.el.style.zIndex=String(n+1); });
      return push(url, kept);
    }
    stacks[key]=null;
    return fadeTo(key, url, old).then(sync);
  }

  /* ── 칸 갈고리 — 칸 문서 하나에 한 번(stageslot.js 가 머리 맨 앞에서 adopt, 없는 문서는 load 때) ── */
  S.adopt=function(w){
    var e=byWin(w);
    if(!e||w.__wdStageAdopted)return;
    hook(e, w);
    e.loading=true;
    hereSync();
    e.paint=null;                                  /* 새 문서 — 첫 그림은 아직 */
    if(e.el)e.el.classList.add('loading');
    restand(e, w);
  };
  S.painted=function(w, t){
    var e=byWin(w);
    if(!e||w.__wdStageLeaving)return;
    e.paint=t;
    if(e.el)e.el.classList.remove('loading');
    settled(e);
    opened(e, w, t);
    later(e);
  };
  function slotNorm(u){ return P.canon(u)+P.hashOf(u); }
  function hook(e, w){
    w.__wdStageAdopted=1;
    var doc=w.document, f=w.fetch;
    /* 화면이 부르는 history.back()·go(-n) — 칸 안 겹침 칸이 있으면 브라우저 뒤로(그 칸이 제 popstate 로 닫는다, R5), 없으면 껍데기 뒤로.
       length 는 이 칸에서 뒤로 갈 곳의 수 — 화면은 이것으로 돌아갈 곳이 있는지 본다 */
    WP.hookHistory(w, function(n){ return stepBack(e, w, n); }, function(){ return depthOf(e, w); });
    /* 보이는 칸(지금 탭 맨 칸) 말고는 가려진 문서다(작업 8·고침 1회차 `veil`) — 화면의 멈춤·다시 잇기가 document.hidden 대신 껍데기 표지를
       따른다. 가린 다른 탭 맨 칸도 껍데기가 나눈 변경은 받는다(결정 20200.4 — F.check 는 가림을 안 본다) */
    S.cloak(w, function(){ return !!e.dk; });
    WP.hookPush(w, function(p){ e.past.push(p); if(e.past.length>50)e.past.shift(); }, function(nt){ if(w.__wdStageLanded)moved(e, w, nt); }, slotNorm);
    /* 변경 긴 대기는 껍데기가 맡는다(작업 8 `poll`) — 칸의 `/fresh?since=` 는 304(칸마다 따로 들으면 연결이 칸 수만큼 는다) */
    if(typeof f==='function')w.fetch=function(input, init){
      var m=(init&&init.method)||(input&&input.method)||'GET', u=(input&&input.url)||input;
      if(P.isFreshAsk(m, String(u)))return w.Promise.resolve(new w.Response(null, {status:304}));
      return f.apply(w, arguments);
    };
    if(w.navigation&&w.navigation.addEventListener)w.navigation.addEventListener('navigate', function(ev){ navigate(e, w, ev); });
    edgeHands(w, function(){ return e; });       /* click 먹기가 tapped 보다 먼저다 */
    w.addEventListener('click', tapped, true);
    pressIn(w);
    blanks(e, w);
    popovers(e, w);
    w.addEventListener('focus', seen);
    w.addEventListener('focus', plug);
    w.addEventListener('blur', plug);
    hands(w);
    doc.addEventListener('DOMContentLoaded', function(){ landed(e, w); });
  }
  /* 칸 문서가 보는 history.length — 열린 겹침이나 닫힌 겹침이 남긴 같은 문서 칸 수(stepBack 이 'native' 로 맡기는 칸)를 센다.
     안 세면 첫 단계 칸 문서(stageback.js cameFrom)가 뒤로 갈 데가 없다고 읽는다 — 실제 뒤로는 그 문서 안 칸을 걷는다 */
  function depthOf(e, w){
    var k=tabOf(e), s=k?stacks[k]:null, i=s?s.indexOf(e):0;
    return (openLayer(w)||sameLeft(w))+Math.max(0, i)+1+(k?P.below(k===cur?order:P.visit(order, cur, k), stacks, k, HOME):0);
  }
  function stepBack(e, w, n){
    if(e.dropped||win(e)!==w)return;
    if(P.slotBack(openLayer(w)||sameLeft(w))==='native')return false;   /* 열린 겹침, 또는 닫힌 겹침이 남긴 같은 문서 칸 — 그 칸 문서가 걷는다 */
    var s=st();
    if(s[s.length-1]!==e||e.mute)return;           /* 덮인 칸·숨은 탭의 뒤로는 받지 않는다. 덮인 채 제 칸을 걷던 칸이 막 드러났을 때도 */
    var lad=P.ladder(ladderSt());
    if(lad==='hint'||lad==='leave')return false;   /* 집 첫 단계 — 브라우저 뒤로(껍데기 popstate 가 지킴 칸 알림·앱 밖을 맡는다) */
    if(inflight)return;
    run(function(){
      var p=s.length>1&&!heldTop()?popTo(cur, Math.max(0, s.length-1-(n||1)), 'btn'):back('btn');
      return p.then(function(){ if(atEnd())guard=true; return sync(); });
    }, timed('stage-back', clockOf(window)));
  }
  /* 칸 문서의 이동(판단 42·43) — 껍데기가 시킨 것(pass)은 그대로. traverse 는 껍데기가 낸 것이 아니면(칸 안 POST 가 남긴 칸을 OS 뒤로가
     거스름) OS 뒤로 한 번. 다시 싣기·같은 문서·조각·내려받기·폼 제출은 그대로 간다(폼 제출이 남긴 칸은 marks — `leaveAlone`). 그 밖은 route() 대로 */
  function navigate(e, w, ev){
    if(w.__wdStagePass)return;
    var nt=ev.navigationType, dest=ev.destination, url, x, src, nav, app, other, r, t0=clockOf(w, ev.timeStamp);
    if(nt==='traverse'){
      if(ev.userInitiated&&!going)cold=true;
      if(!dest.sameDocument&&P.dragged(e.swept, Date.now(), tally(e))){ e.swept=0; if(e.goal==null)stand(e); return; }      /* goal 이 있으면 껍데기 go 가 되감는 칸 — `landed` 의 repass 몫 */
      if(!dest.sameDocument&&P.traverseIsBack(nt, going>0)){ e.goal=dest.index>=0?dest.index:null; tally(e); osTraverse(e, t0); }
      else if(P.coveredBack(nt, dest.sameDocument, e!==topOf(cur), going>0, entryNo(w), dest.index)){
        /* 덮인 칸의 남은 시트 칸 — 그 칸 문서의 되감기 back 은 stepBack 이 삼킨다. 움직임을 줄인 폰에서는 화면이 이 이동보다 먼저 물러서므로 갈 자리(goal)와
           삼킴(mute)을 적어 둔다 — 안 적으면 걷힌 칸을 한 번 더 세고, 드러난 칸의 되감기가 뒤로 한 번이 되어 두 화면을 물러선다(이슈 #20811) */
        e.goal=dest.index>=0?dest.index:null; e.mute=true; e.cov={i:dest.index, at:Date.now()}; tally(e); osTraverse(e, t0);
      }
      return;
    }
    if(nt==='push'&&dest.sameDocument&&pressing===w&&e===topOf(cur))tapped();
    if(P.leaveAlone(ev))return;
    url=dest.url;
    try{ x=new URL(url); }catch(er){ return; }
    src=ev.sourceElement||null;
    nav=src&&(src.tagName==='FORM'||src.form)?'form':(nt==='replace'?'replace':'push');
    app=P.canon(url)+P.hashOf(url);
    other=x.origin!==location.origin||(x.pathname+'/').indexOf(base()+'/')!==0;
    r=P.route({url:e.url}, {url:app, other:other}, nav, info);
    if(r.act==='land')return;
    ev.preventDefault();
    if(r.act==='out'){ window.open(url, '_blank', 'noopener'); return; }
    setTimeout(function(){ take(e, r, app, t0); }, 0);
  }
  function entryNo(w){ try{ var c=w.navigation&&w.navigation.currentEntry; return c&&c.index>=0?c.index:null; }catch(x){ return null; } }
  /* route 의 결과를 행한다 — replace 는 그 칸 안에서, push·tab·menu 는 단계 움직임(맨 칸에서 난 것만 — 덮인 칸·숨은 탭은 그 칸 안에서).
     t0 은 누름의 펴 둔 시각(재는 줄 — 새 단계·메뉴 화면은 stage-open, 탭 뿌리는 stage-tab) */
  function take(e, r, url, t0){
    if(e.dropped)return;
    var f=e.found;
    e.found=null;
    if(r.act==='replace'||e!==topOf(cur)){ if(f)unfind(e); pass(e, url); return; }
    calm(win(e));
    if(r.act==='push')run(leaving(e, f, function(){ return push(url); }), timed('stage-open', t0));
    else if(r.act==='tab')run(leaving(e, f, function(){ return toTab(r.tab, url); }), timed('stage-tab', t0));
    else if(r.act==='menu')run(leaving(e, f, function(){ return openMenu(url); }), timed('stage-open', t0));
  }
  /* 검색에서 고른 결과로 떠나는 움직임 — 움직임이 칸을 쌓기(`ahead`) 앞에 되살릴 값을 칸에 옮겨 적는다. 떠나지 않았으면 지운다 */
  function leaving(e, f, go){
    if(!f)return go;
    return function(){
      e.again=f.s; e.held=null;
      return go().then(function(){ if(e===topOf(cur))e.again=null; });
    };
  }
  /* 칸을 주소로 옮긴다 — 칸 창의 location.replace(기록을 안 쌓는다, desk `pass` 꼴). 못 읽는 창이면 iframe 주소.
     how 는 칸 문서에 알릴 표지(S.how) — 주지 않으면 'open'(칸 안 이동) */
  function pass(e, url, how){
    var w=win(e), href=P.slotHref(url, base());
    unDrag(e);
    e.how=how||'open';
    e.url=P.canon(url); e.hash=P.hashOf(url); e.loading=true;
    if(e.el)e.el.classList.add('loading');
    watch(e);
    if(!w){ if(e.frame)e.frame.src=href; return; }
    try{ w.__wdStagePass=1; w.location.replace(href); }
    catch(x){ if(e.frame)e.frame.src=href; }
    finally{ try{ w.__wdStagePass=0; }catch(x2){} }
  }
  /* 위층 기록이 움직였다 — 곧 올 칸의 traverse 는 거기 딸려 온 것이다(`dragged`). 칸마다 한 번만 친다 */
  function sweep(){ var t=Date.now(); each(function(e){ e.swept=e.frame?t:0; }); }
  /* 딸려 온 되감기(이슈 #20703) — iframe 의 traverse 는 막을 수 없고, 이 사건은 답이 다 온 뒤에 와 여기서 낸 replace 는 끊긴다(실측). 보던 자리를
     적어 두면 되감긴 문서가 머리에서 보던 주소로 떠난다(`restand`) */
  function stand(e){
    var a=e.place||null;
    if(!e.loading)try{ var w=win(e); a=WP.pure.anchorOf(w.document, w.scrollY); }catch(x){}
    e.stand={place:a};
  }
  /* 되감긴 문서가 섰다(머리의 첫 스크립트) — 칸이 보던 주소(`e.url` — 그 사이 고른 보기면 그것)가 아니면 그리기 전에 그리로 옮긴다. 이 갈기로 지금
     기록 칸도 보던 화면을 든다. 참이면 떠나는 문서다 */
  function restand(e, w){
    var s=e.stand, a=w.navigation&&w.navigation.activation, want=e.url+(e.hash||''), here=slotNorm(w.location.href);
    e.stand=null;
    if(!s||!a||a.navigationType!=='traverse')return false;
    if(P.repass({want:want, here:here, nav:a.navigationType}))pass(e, want, 'back');
    e.place=s.place;
    if(P.canon(want)===P.canon(here))return false;  /* 조각만 다르면 같은 문서 이동이라 이 문서가 남는다 */
    w.__wdStageLeaving=1;                          /* 늦은 착지와 첫 그림은 받지 않는다 */
    try{ w.document.documentElement.style.visibility='hidden'; }catch(x){}
    return true;
  }
  /* 칸 문서가 새 창으로 여는 관제소 화면을 새 단계로(이슈 #20682, `inApp`) — `target=_blank` 링크의 누름과 `window.open(주소)`. 앱에서는 새 창이 앱
     밖이라 뒤로로 못 돌아온다. 제 할 일이 있는 링크(따로 열기 `data-popout`·그림 덮개 `data-shot`)는 그 화면 몫이다. 링크는 창의
     맨 끝(거품)에서 받는다 — 화면 마킹 중의 누름이나 길게 누른 뒤의 누름처럼 그 화면이 막은 것은 안 연다. 덮인 칸이나 숨은 탭에서 난 것은 손대지 않는다 */
  function blanks(e, w){
    var wopen=w.open;
    function go(o, t0){
      var x, app, r;
      try{ x=new URL(String(o.url), w.document.baseURI); }catch(er){ return false; }
      app=P.canon(x.href)+P.hashOf(x.href);
      o.url=app; o.other=x.origin!==location.origin||(x.pathname+'/').indexOf(base()+'/')!==0;
      if(e.dropped||e!==topOf(cur)||!P.inApp(o, info, RAW))return false;
      r=P.route({url:e.url}, {url:app}, 'push', info);
      /* 이슈 본문의 절을 새 창으로 여는 링크(결정 카드의 「이슈에서 보기」, 이슈 #20839) — 같은 이슈의 다른 면이어도 갈아 끼우지 않고 쌓는다.
         읽고 뒤로 한 번이면 답하던 카드다 */
      if(r.act==='replace'&&P.hashOf(app).indexOf('#sec-')===0)r={act:'push'};
      function step(){ take(e, r, app, t0); }
      /* 집중 보기는 풀고 간다(이슈 #20741) — 뒤로 오면 보통 화면이다. 그 기록 칸을 걷은 뒤에 넘긴다 */
      if(focusOn(w)&&w.wdTalkFocus&&w.wdBack){ w.wdTalkFocus.leave('back'); w.wdBack.after(step); }
      else setTimeout(step, 0);
      return true;
    }
    w.addEventListener('click', function(ev){
      var a=ev.target&&ev.target.closest?ev.target.closest('a[href]'):null, t=a&&a.getAttribute('target');
      if(!t||ev.defaultPrevented||a.hasAttribute('data-popout')||a.hasAttribute('data-shot'))return;
      if(go({url:a.getAttribute('href'), target:t, download:a.hasAttribute('download'),
             mod:!!(ev.button||ev.metaKey||ev.ctrlKey||ev.shiftKey||ev.altKey)}, clockOf(w, ev.timeStamp)))ev.preventDefault();
    });
    w.open=function(url, target, features){
      if(url!=null&&String(url)!==''&&go({url:url, target:target, features:features}))return null;
      return wopen.apply(w, arguments);
    };
  }
  /* 칸 문서의 네이티브 popover(리포트의 그림 크게 보기)에 기록 칸 하나를 준다(이슈 #20682, `popoverStep`) — 뒤로 한 번이 그림만 닫는다. 리포트
     문서에는 스크립트를 못 넣어(CSP) 껍데기가 밖에서 듣는다. `toggle` 은 거품이 없어 잡기로 듣고, 그림에서 그림으로 갈아탈 때 닫힘과 열림이
     잇따라 와서 한 틱 모아 본다. 누름마다도 본다 — 누름 없이 떠서 못 쌓은 칸을 그때 쌓는다. 우리가 낸 되감기(own)의 popstate 는 뒤로가 아니다 */
  function popovers(e, w){
    var doc=w.document, H=w.history, tick=0, own=0;
    function shownOnes(){ try{ return doc.querySelectorAll(P.OPEN_SEL.pv); }catch(x){ return []; } }      /* popover 를 모르는 브라우저는 선택자에서 던진다 */
    function look(pop){
      var xs, pv, act, i;
      if(e.dropped||own||win(e)!==w||e!==topOf(cur))return;
      xs=shownOnes(); pv=!!(H.state&&H.state.pv);
      act=P.popoverStep({open:xs.length>0, pv:pv, pop:pop, over:!pv&&!!openLayer(w), cold:cold});
      if(act==='push')H.pushState({pv:1}, '');
      else if(act==='hide')for(i=xs.length-1;i>=0;i--)try{ xs[i].hidePopover(); }catch(x){}
      else if(act==='back'){
        if(!sameLeft(w)){ H.replaceState(null, ''); return; }      /* 앞 칸이 이 문서 것이 아니다 — 물러서면 단계가 바뀐다 */
        own=setTimeout(function(){ own=0; soon(); }, GO_LATE);
        H.back();
      }
    }
    function soon(){ if(!tick)tick=setTimeout(function(){ tick=0; look(false); }, 0); }
    doc.addEventListener('toggle', soon, true);
    w.addEventListener('click', soon, true);
    w.addEventListener('popstate', function(){
      if(own){ clearTimeout(own); own=0; soon(); }
      else look(true);
    }, true);
  }
  /* 떠나는 칸의 메뉴 시트를 닫는다 — 칸 문서는 남아 있어 열린 채로 다시 드러난다(시트가 쥔 기록 칸은 'act' 로 남긴다) */
  function calm(w){ try{ var sh=w&&w.esqSheet; if(sh&&sh.isOpen&&sh.isOpen())sh.close('act'); }catch(x){} }
  /* 칸 창의 OS 뒤로(껍데기가 안 낸 traverse) — 사다리 한 칸. 집 첫 단계면 지킴 칸이 남아 있을 때 칸 안 되감기로만 받고, 없으면 알림.
     화면은 바로 옮기고 이력 칸은 칸 문서가 다 물러선 뒤에(`parted`) 맞춘다(이슈 #20682) — 칸이 물러서는 사이 낸 go 는 그 칸의 늦은 착지가 뒤집어,
     위층은 내려섰는데 합쳐진 기록은 그 위에 남는다. 그러면 뒤로 한 번이 헛돌거나 관제소를 바로 떠난다 */
  function osTraverse(e, t0){
    var off=0;
    cold=true;
    run(function(){
      var how=P.paneBack(ladderSt());
      if(how==='step'){ off=1; return back('os'); }
      if(how==='hint'){ guard=false; say(hint()); }
      return null;
    }, timed('stage-back', t0)).then(function(){ if(off)afterPane(e);else e.mute=false; });
  }
  /* 물러서는 칸(goal)이 설 때까지 큐 밖에서 기다렸다 맞춘다 — 그동안 누름은 그대로 받는다. 걷힌 칸이나 끝내 안 서는 칸은 기다리지 않는다 */
  function afterPane(e){
    var t=Date.now();
    parting++;
    (function look(){
      if(!P.parted(e, Date.now()-t)){ setTimeout(look, 50); return; }
      parting--;
      setTimeout(function(){ e.mute=false; }, 50);      /* 그 이동의 popstate 를 듣고 낸 되감기는 한두 틱 뒤에 온다 */
      run(sync);
    })();
  }
  /* 칸 문서가 섰다(DOMContentLoaded, 없으면 load) — 주소·이름·머리 글을 다시 읽고 맨 칸이면 위층 주소를 그 칸으로. 참이면 이 문서는 되감은 칸
     다시 싣기로 떠나는 중이다(`__wdStageLeaving`) — 부르는 쪽(loadedFrame)도 손대지 않는다: 막대·시계는 pass 가 새로 잡았고, 스크롤 자리
     (place)·첫 그림 재기(meter)·그 뒤 할 일(after)은 새 문서 몫이다 */
  function landed(e, w){
    if(e.dropped||e.fail||win(e)!==w)return;
    var href, again, a, want;
    try{ href=w.location.href; }catch(x){ return; }
    if(href==='about:blank')return;
    if(w.__wdStageLeaving)return true;              /* DOMContentLoaded 에서 다시 싣기를 낸 문서의 늦은 load — 옛 주소로 덮지 않는다 */
    if(!w.__wdStageAdopted)hook(e, w);
    again=!!w.__wdStageLanded;
    if(again&&viewLeaving(e, w))return true;        /* 다음 보기로 떠나는 중인 문서의 늦은 load — 옮길 주소를 옛 것으로 덮지 않는다 */
    w.__wdStageLanded=1;
    e.goal=null;
    if(e.want){                                     /* 껍데기 go 가 되감은 칸 — 적어 둔 주소로(기록을 안 쌓는 pass). traverse 로 선 문서만 */
      want=e.want; e.want=null;
      a=w.navigation&&w.navigation.activation;
      if(P.repass({want:want, again:again, index:paneIndex(e), kept:e.marks.length, here:slotNorm(href), nav:a&&a.navigationType})){
        pass(e, want, 'back');                       /* 되감은 칸을 적어 둔 주소로 다시 세운다 — 새로 연 것이 아니다 */
        if(P.canon(want)!==P.canon(href)){ w.__wdStageLeaving=1; return true; }
        /* 조각만 다르다 — 같은 문서 이동이라 이 문서가 남고 DOMContentLoaded 는 다시 오지 않는다. 옮긴 주소로 지금 마무리한다(pass 가 단
           싣는 중을 아래에서 푼다 — 남으면 leaveStale 이 막히고 못 불러옴 시계가 멀쩡한 칸을 바꾼다) */
        try{ href=w.location.href; }catch(x){ return; }
      }
    }
    if(!again&&P.loadState(Date.now()-(e.t0||Date.now()), statusOf(w))==='fail'){ fail(e, 'http'); return; }   /* 서버 오류(5xx) */
    e.url=P.canon(href); e.hash=P.hashOf(href); e.loading=false;
    if(e.el)e.el.classList.remove('loading');
    settled(e);
    readHead(e, w);
    if(!again&&e.held)e.held.seen=false;            /* 새 문서 — 되살린 검색 창은 앞 문서와 함께 갔다 */
    reopen(e);
    if(!again){ a=w.navigation&&w.navigation.activation; if(!a||a.navigationType!=='reload')e.past=[]; }
    tally(e);
    if(!again)catchUp(e, w);                        /* 새 문서 — 그 문서가 본 번호와, 실리는 사이 껍데기가 들은 변경 */
    viewLanded(e);
    if(!again)try{ if(w.wdSec&&w.wdSec.on)w.wdSec.on(function(){ if(win(topOf(cur))===w)secSync(); }); }catch(x){}   /* 조수 상태를 새로 칠함 */
    if(!again)w.addEventListener('wd:secwin', function(){ if(win(topOf(cur))===w)secSync(); });      /* 조수 창을 여닫음 — 단추의 켜진 꼴 */
    try{ watchCnt(w); watchFaces(e, w); }catch(x){}
    if(e===topOf(cur))shown();
    else{
      if(e===st()[st().length-2])drawBack();
      save();
    }
    menuCheck(w);
    cap();
  }
  /* iframe load — 문서가 다 실렸다. 못 읽는 문서(다른 출처로 간 칸)면 못 불러옴. 쉬던 칸이면 적어 둔 자리로, 첫 그림이 안 왔으면 그 뒤 할 일도 */
  function loadedFrame(e){
    var w=win(e);
    if(e.fail||e.dropped)return;
    if(!w){ fail(e, 'http'); return; }
    if(landed(e, w))return;                         /* 되감은 칸 다시 싣기로 떠나는 문서 — 막대·시계·자리는 새 문서가 선 뒤 */
    if(e.fail||e.dropped)return;
    if(e.el)e.el.classList.remove('loading');
    settled(e);
    putPlace(e);
    reopen(e);
    if(e===topOf(cur))pinchSync();
    /* 첫 그림을 기다리는 재는 줄인데 칸 머리 스크립트(stageslot.js)의 첫 그림이 아직이면 그 문서가 재어 둔 값으로(없으면 paint:-) */
    if(e.meter&&e.paint==null)WP.paintOf(w, function(f){ if(e.meter&&e.paint==null&&win(e)===w)opened(e, w, f); });
    later(e);
  }
  function statusOf(w){
    try{ var n=w.performance.getEntriesByType('navigation')[0]; return n&&n.responseStatus||0; }catch(x){ return 0; }
  }
  /* 칸 문서 안 같은 문서 이동 — 주소만 따라간다. 같은 문서 traverse 면 껍데기 go 의 되감기가 끝난 것이라 goal·want 를 비운다 */
  function moved(e, w, nt){
    var href;
    if(P.cutSettles(nt)){ e.goal=null; e.want=null; }
    try{ href=w.location.href; }catch(x){ return; }
    e.url=P.canon(href); e.hash=P.hashOf(href); tally(e);
    if(e===topOf(cur))shown();
    else save();
  }
  function readHead(e, w){
    var d=w.document, b=d&&d.body;
    if(!b){ e.head=null; return; }
    e.name=b.getAttribute('data-stage-name')||d.title||e.name;
    e.head=headOf(b);
    if(e.frame)e.frame.title=e.name;
  }

  /* ── 머리·하단 탭·알림 줄·초점 ── */
  /* 뒤로 단추만 — 머리를 그릴 때와, 맨 칸 바로 아래 칸이 실려 제 이름을 알게 된 때(`landed`, 이슈 #20824) */
  function drawBack(){
    var s=st(), top=s[s.length-1], below=s[s.length-2], h=(top&&top.head)||{}, name;
    if(!below)return;
    name=ownBack(top)?h.back:stepName(cur, s.length-2, h.up);
    backEl.hidden=false;
    backEl.setAttribute('href', base()+below.url+(below.hash||''));
    if(blEl)blEl.textContent=name;
    backEl.setAttribute('aria-label', '뒤로 — '+name);
    backEl.setAttribute('title', '뒤로 — '+name);
  }
  /* 단계 1 은 머리 없이 면 줄만, 2 이상은 뒤로 단추(물러설 곳의 이름 — 칸 문서 안이면 그 문서가 단 이름, 아니면 아래 칸 이름. 뿌리는 탭 이름, 「메뉴」 칸은 그 화면 이름)·제목·둘째 줄·면 줄 */
  function drawHead(){
    hereSync();
    var s=st(), d=s.length, top=s[d-1], h=(top&&top.head)||{}, faces=h.faces||[], i, a;
    body.classList.toggle('sg-h', d>1);
    if(d>1){
      drawBack();
      titleEl.textContent=h.t||(top&&top.name)||'';
      subEl.textContent=h.s||'';
    }
    /* 머리 ⋮·제목 누름(#20420 ③④) — 맨 칸이 표지를 달았을 때만. ⋮ 가 서면 제목 줄이 그 폭(`sg-m`)만큼 비킨다 */
    if(moreEl)moreEl.hidden=!(d>1&&h.more);
    body.classList.toggle('sg-m', !!(d>1&&h.more));
    if(d>1&&h.body){ titleEl.setAttribute('role', 'button'); titleEl.setAttribute('tabindex', '0'); titleEl.setAttribute('aria-haspopup', 'dialog'); }
    else{ titleEl.removeAttribute('role'); titleEl.removeAttribute('tabindex'); titleEl.removeAttribute('aria-haspopup'); }
    while(facesEl.firstChild)facesEl.removeChild(facesEl.firstChild);
    for(i=0;i<faces.length;i++){
      a=document.createElement('a');
      a.setAttribute('href', base()+faces[i][1]);
      a.textContent=faces[i][0];
      if(faces[i][2])a.setAttribute('aria-current', 'page');
      facesEl.appendChild(a);
    }
    facesEl.hidden=!faces.length;
    body.classList.toggle('sg-f', !!faces.length);
    drawStep(faces.length&&!top.fail?h.step:null);      /* 못 불러온 칸은 받을 창이 없다 */
    setSum(P.sumText(d, h.s));
    cntSync();
    /* 면이 바뀌었을 때만 사람이 밀어 둔 자리를 놓는다 — 같은 줄을 다시 그려도 켜진 탭으로 끌고 가지 않는다 */
    if(facesKey!==JSON.stringify(faces)){ facesKey=JSON.stringify(faces); facesHeld=false; }
    facesWatch();
    facesFit();
    pinchSync();
  }
  /* 면 줄이 좁아 밀리는 때 — 켜진 탭이 밖이면 들여오고(사람이 손댄 뒤에는 안 끈다) 더 밀 수 있는 쪽을 `data-ov` 로 알린다. 쪽은 안 굴린다 */
  function facesFit(){
    var s=facesEl.querySelector('a[aria-current]'), d;
    if(s&&!facesHeld){ d=P.stripShift(facesEl.getBoundingClientRect(), s.getBoundingClientRect()); if(d)facesEl.scrollLeft+=d; }
    facesMark();
  }
  function facesMark(){
    var o=P.stripOver(facesEl.scrollLeft, facesEl.clientWidth, facesEl.scrollWidth);
    if(o)facesEl.setAttribute('data-ov', o); else facesEl.removeAttribute('data-ov');
  }
  /* 줄의 폭(돌리기·칩 무리)과 탭의 폭(수·글자 크기)이 바뀌면 다시 맞춘다 */
  function facesWatch(){
    var i;
    if(!facesRO)return;
    facesRO.disconnect();
    facesRO.observe(facesEl);
    for(i=0;i<facesEl.children.length;i++)facesRO.observe(facesEl.children[i]);
  }
  /* 이슈 넘기기(이슈 #20651) — 맨 칸이 목록에서 연 이슈면 면 줄 오른쪽 끝에 「n / N ↑ ↓」. 끝 이슈의 단추는 `aria-disabled` 다(누름은 칸이 거른다) */
  function drawStep(p){
    if(!stepEl)return;
    var n=stepEl.querySelector('.n'), t=p?p.n+' / '+p.of:'';
    if(stepEl.hidden!==!p)stepEl.hidden=!p;
    if(!p)return;
    if(n.textContent!==t)n.textContent=t;
    n.setAttribute('title', '지금 필터를 건 목록에서 '+p.n+'번째, 모두 '+p.of+'건');
    ['prev', 'next'].forEach(function(k){
      var b=stepEl.querySelector('[data-step='+k+']');
      if(p[k])b.removeAttribute('aria-disabled'); else b.setAttribute('aria-disabled', 'true');
    });
  }
  /* 단계 1 요약 줄(이슈 목록의 「내 차례 7 · 진행 중 1 …」 등) — 글이 있으면 면 줄 아래 한 줄(`sg-u`), 없으면 자리도 없다 */
  function setSum(text){
    if(!sumEl)return;
    if(sumEl.textContent!==text)sumEl.textContent=text;
    if(sumEl.hidden!==!text)sumEl.hidden=!text;
    body.classList.toggle('sg-u', !!text);
  }
  /* 맨 칸 문서의 수 배지와 요약 줄 베끼기(계획 작업 9, 결정 20351.1) — 하단 탭 메뉴 숫자(`.mcnt`), 면 줄의 목록 탭 수(`[data-tn]`)와
     「기술지원」 칩의 수, 단계 1 부제. 조수 단추 표지(secSync)와 같은 꼴이다: 껍데기는 `menucnt.js` 를 안 싣고 칸 문서가 칠한 것을 그대로
     옮긴다(묻기가 늘지 않고 끈 폰과 값이 갈리지 않는다). 맨 칸이 아직 안 실렸거나 하단 탭이 없는 문서면 하단 탭 배지는 앞 값 그대로다.
     부르는 때는 머리를 다시 그릴 때(drawHead)·메뉴를 갈아 끼운 때(remenu)·맨 칸의 그 원소가 바뀐 때(watchCnt) */
  function childOf(el, sel){ var c=el?el.children:[], i; for(i=0;i<c.length;i++)if(c[i].matches(sel))return c[i]; return null; }
  function putCnt(el, src, sel){
    var old=childOf(el, sel);
    if(old&&src&&old.outerHTML===src.outerHTML)return;
    if(old)el.removeChild(old);
    if(src)el.appendChild(document.importNode(src, true));
  }
  function cntSync(){
    var top=topOf(cur), w=win(top), d, nav, by={}, menu=null, cs, i, k, a, src;
    try{
      if(!w||!w.__wdStageLanded||top.loading)return;
      d=w.document;
      nav=d.querySelector('body>nav:not(.faces)');
      if(nav&&navEl){
        cs=nav.children;
        for(i=0;i<cs.length;i++){ if(cs[i].classList.contains('nmenu'))menu=cs[i]; else if(cs[i].getAttribute('href'))by[cellTab(cs[i])]=cs[i]; }
        cs=navEl.children;
        for(i=0;i<cs.length;i++){
          src=cs[i].classList.contains('nmenu')?menu:by[cellTab(cs[i])];
          if(src)putCnt(cs[i], childOf(src, '.mcnt'), '.mcnt');       /* 메뉴 판이 달라 짝이 없는 칸은 그대로 */
        }
      }
      for(i=0;i<facesEl.children.length;i++){
        a=facesEl.children[i];
        k=P.faceKey(a.getAttribute('href'));
        src=k?d.querySelector('a[data-wtab="'+k+'"]'):null;
        if(src){ putCnt(a, src.querySelector('[data-tn]'), '[data-tn]'); continue; }
        cs=d.querySelectorAll('.chips[data-subnav] a.chip');
        for(k=0;k<cs.length;k++)if(cellTab(cs[k])===cellTab(a)){ putCnt(a, childOf(cs[k], '.mcnt'), '.mcnt'); break; }
      }
      src=d.querySelector('.top>.sub');
      if(st().length===1)setSum(P.sumText(1, src?src.textContent:''));
    }catch(x){}
  }
  function watchCnt(w){
    var mo, opt={childList:true, subtree:true, characterData:true};
    if(w.__wdStageCnt||!w.MutationObserver)return;
    w.__wdStageCnt=1;
    mo=new w.MutationObserver(function(){ if(win(topOf(cur))===w)cntSync(); });
    ['body>nav:not(.faces)', '.top', '.chips[data-subnav]'].forEach(function(s){ var el=w.document.querySelector(s); if(el)mo.observe(el, opt); });
  }
  /* 칸 문서가 제 면 줄 주소를 고쳤다(이슈 목록의 「내 요청」 칩 — 목록 탭이 `asked=1` 을 싣는다, 이슈 #20525 판 2). 이슈 문서는 차례를 읽은 뒤
     `data-stage-step` 을 단다(이슈 #20651) — 머리를 다시 읽는다 */
  function watchFaces(e, w){
    if(w.__wdStageFaces||!w.MutationObserver||!w.document.body)return;
    w.__wdStageFaces=1;
    new w.MutationObserver(function(){ if(win(e)!==w)return; readHead(e, w); if(e===topOf(cur))drawHead(); })
      .observe(w.document.body, {attributes:true, attributeFilter:['data-faces', 'data-stage-step']});
  }
  /* 맨 칸이 바뀌거나 칸 문서가 실릴 때 껍데기 뿌리 `vz-free` 를 맞추고 `wdView` 가 `vz-pinch` 를 다시 매기게 한다(#20420 ②) */
  function pinchSync(){
    var r=document.documentElement, free=pinchFree(win(topOf(cur))), v=window.wdView;
    if(!r)return;
    if(r.classList.contains('vz-free')!==free)r.classList.toggle('vz-free', free);
    if(v&&typeof v.markPinch==='function')v.markPinch();
  }
  /* 하단 탭 불빛 — 지금 탭 칸, 「검색」은 맨 칸이 검색 화면일 때, 「메뉴」는 그 밖의 메뉴 화면일 때 */
  function drawTabs(){
    if(!navEl)return;
    var top=topOf(cur), tp=top?pathOnly(top.url):'', cs=navEl.querySelectorAll('a[href], .nmenu'), i, c, lit;
    for(i=0;i<cs.length;i++){
      c=cs[i];
      if(c.hasAttribute('data-swopen'))lit=tp===/*app*/'/search';
      else if(c.classList.contains('nmenu'))lit=P.isMenu(cur)&&tp!==/*app*/'/search';
      else lit=cellTab(c)===cur;
      c.classList.toggle('on', lit);
      if(lit)c.setAttribute('aria-current', 'page');
      else c.removeAttribute('aria-current');
    }
    drawViews();
  }
  function say(text){
    if(!noteEl)return;
    clearTimeout(noteT);
    noteEl.textContent=text;
    noteEl.classList.add('on');
    noteT=setTimeout(function(){ noteEl.classList.remove('on'); noteT=setTimeout(function(){ noteEl.textContent=''; }, T.noteFade+100); }, T.note);
  }
  function activeIn(e){
    try{ var w=win(e), a=w&&w.document.activeElement; return a&&a!==w.document.body?a:null; }catch(x){ return null; }
  }
  function focusHead(){
    try{
      if(!body.classList.contains('sg-h')||backEl.hidden)return;
      backEl.toggleAttribute('data-quiet', !keyed);
      backEl.focus({preventScroll:true});
    }catch(x){}
  }
  function hands(w){
    w.addEventListener('keydown', function(ev){ if(ev.key!=='Escape')cold=false; keyed=true; if(backEl)backEl.removeAttribute('data-quiet'); }, true);
    w.addEventListener('pointerdown', function(){ keyed=false; }, true);
  }
  /* 뒤로 나오면 그 단계를 연 원소로(desk focusSlot 꼴) — 없으면 칸 문서. 새 칸이 이미 착지한 줄에 초점을 두었으면(web/landing.js — 검색 창에서
     고른 설정·단축키) 그대로 둔다: 칸을 다시 초점 잡으면 그 줄의 초점이 빠지고 착지 표시가 걷힌다(이슈 #20485). 아이디어 통화의 쪽(`#ic`)도 서자마자 「걸기」나 통화 줄에
     스스로 초점을 둔다(이슈 #20896) */
  function focusSlot(e){
    try{
      if(!e||!e.frame)return;
      var w=win(e), sp=e.spot;
      if(!sp&&document.activeElement===e.frame&&w&&w.document.querySelector('[data-wd-at],#ic :focus'))return;
      e.frame.focus({preventScroll:true});
      if(w)w.focus();
      if(sp&&sp.isConnected&&w&&sp.ownerDocument===w.document)sp.focus({preventScroll:true});
    }catch(x){}
  }
  /* 맨 칸이 바뀌었다 — 위층 주소(기록 없이)·제목·머리·탭 불빛을 맞추고 더미를 적는다 */
  function shown(){
    var t=topOf(cur), w=win(t);
    turnAll();
    if(!t)return;
    t.again=null;                                    /* 뒤로로 드러났으면 이미 `held` 로 옮겼다 — 남은 것은 탭 누름 등 다른 길이다 */
    try{ history.replaceState(history.state, '', addr()); }catch(x){}
    try{ if(w&&w.document.title)document.title=w.document.title; }catch(x){}
    drawHead();
    drawTabs();
    menuRetry(w);
    findPaint();
    save();
  }
  /* 더미를 sessionStorage 에 — 다시 읽으면 `revive` 가 맨 칸 주소가 같을 때 되살린다(판단 39). 칸마다 {url, hash, name, anchor} —
     anchor 는 쉬는 칸이면 적어 둔 자리, 산 칸은 떠날 때(pagehide, full)만 잰다(움직일 때마다 재면 칸 문서를 훑는 값이 든다) */
  function save(full){
    var out={v:1, cur:cur, home:HOME, order:order, stacks:{}, marks:lost.slice()}, k;
    each(function(e){ out.marks=out.marks.concat(e.marks); });
    for(k in stacks)if(own.call(stacks, k)&&stacks[k])out.stacks[k]=stacks[k].map(function(e){
      var a=e.rest?e.rest.anchor:e.place, w=full&&!e.rest?win(e):null;
      if(w)try{ a=WP.pure.anchorOf(w.document, w.scrollY); }catch(x){}
      var o={url:e.url, hash:e.hash||'', name:e.name||'', anchor:a||null};
      if(e.again)o.again=e.again;
      if(e.held)o.held=e.held.s;                       /* 이력 칸은 다시 읽어도 남는다 — 칸이 실리면 창도 다시 연다 */
      if(e.rest&&e.rest.fresh)o.fresh=1;               /* 아직 안 실린 사슬 칸 — 되살려도 새로 여는 칸이다 */
      return o;
    });
    try{ sessionStorage.setItem(SAVE_KEY, JSON.stringify(out)); }catch(x){}
  }
  function restore(sv){
    var k, t;
    stacks={};
    cur=sv.cur;
    for(k in sv.stacks)if(own.call(sv.stacks, k)&&sv.stacks[k])stacks[k]=sv.stacks[k].map(function(x){
      var e=mk(x.url+(x.hash||''), x.name);
      e.rest={anchor:x.anchor||null, fresh:!!x.fresh};
      e.again=x.again||null;
      if(x.held)e.held={s:x.held, seen:false};
      return e;
    });
    order=(sv.order||[]).filter(function(x, i, a){ return x!==cur&&!!topOf(x)&&a.indexOf(x)===i; });      /* 옛 껍데기가 적은 것에는 없다 */
    t=topOf(cur);                                    /* 맨 칸도 쉬는 칸 꼴 그대로 — ensure 가 싣고 적어 둔 자리로 돌려놓는다 */
    if(location.hash)t.hash=location.hash;
  }
  function nextBack(){
    var t=topOf(cur), s=st(), w=win(t);
    if(w&&openLayer(w)||heldTop())return 'overlay';
    if(ownBack(t))return t.head.back;
    if(s.length>1)return s[s.length-2].name||s[s.length-2].url;
    if(prevTab()!==null){ t=prevTab(); return stepName(t, stacks[t].length-1); }
    if(cur!==HOME)return tabName(HOME);
    return guard?'hint':'leave';
  }


  /* ── 느림·못 불러옴(판단 47·53) — 껍데기가 칸을 실을 때(새 iframe·pass)마다 시계 둘. 3초에 느림 상자, 20초·서버 오류(5xx)·못 읽는
     문서면 못 불러옴 상자와 about:blank. 막대는 첫 그림(`painted`)이, 못 오면 iframe load 가 걷는다. 그동안 뒤로 셋(단추·OS·끌기)은
     기다리지 않는다 — 상자 위 끌기는 껍데기 칸 자리의 듣개가 받는다 ── */
  function watch(e){
    unwatch(e);
    unbox(e);
    hereSync();
    e.t0=Date.now();
    e.slowT=setTimeout(function(){ e.slowT=0; if(e.loading&&!e.fail&&!e.dropped)box(e, 'slow'); }, T.slow);
    e.lostT=setTimeout(function(){ e.lostT=0; if(e.loading&&!e.fail&&!e.dropped)fail(e, 'lost'); }, T.lost);
  }
  function unwatch(e){
    if(e.slowT)clearTimeout(e.slowT);
    if(e.lostT)clearTimeout(e.lostT);
    e.slowT=0; e.lostT=0;
  }
  /* 칸 문서가 섰다(첫 그림·문서 섬) — 시계를 멈추고 느림 상자를 걷는다 */
  function settled(e){
    unwatch(e);
    if(e.box&&e.box.getAttribute('data-kind')==='slow')unbox(e);
  }
  function unbox(e){ if(e.box&&e.box.parentNode)e.box.parentNode.removeChild(e.box); e.box=null; }
  /* 상자 — 느림(schedule, 「다시 불러오기」)·못 불러옴(report_problem, 까닭과 「다시 불러오기」). 글은 시제품 그대로 */
  function box(e, kind, why){
    if(!e.el)return;
    unbox(e);
    var b=document.createElement('div'), slow=kind==='slow';
    b.className='sg-box'+(slow?'':' sg-fail');
    b.setAttribute('data-kind', slow?'slow':'fail');
    b.setAttribute('role', slow?'status':'alert');
    b.innerHTML='<div class="sg-bh"><span class="msr" aria-hidden="true">'+(slow?'schedule':'report_problem')+'</span><b></b></div><p></p>'
      +'<button type="button" class="btn"><span class="msr" aria-hidden="true">refresh</span>다시 불러오기</button>';
    b.querySelector('b').textContent=slow?'아직 불러오는 중 — 3초가 지났다':'이 화면을 불러오지 못했다';
    b.querySelector('p').textContent=slow?'연결이 느리다. 뒤로 가면 바로 아래 단계로 나간다.'
      :(why==='lost'?'20초 동안 답이 없었다':'서버가 오류를 냈다')+'. 뒤로 가면 아래 단계로 나가고, 탭도 그대로다.';
    b.querySelector('button').addEventListener('click', function(){ if(!e.dropped)reload(e); });
    e.el.appendChild(b);
    e.box=b;
  }
  /* 못 불러옴 — 상자를 세우고 칸 창은 about:blank 로(기록 칸을 안 쌓는 replace, 못 읽는 창이면 iframe 주소) */
  function fail(e, why){
    if(e.fail||e.dropped)return;
    unDrag(e);
    unwatch(e);
    e.fail=true; e.loading=false; e.after=null;
    hereSync();
    if(pv&&pv.e===e)pv=null;
    if(e.el)e.el.classList.remove('loading');
    box(e, 'fail', why);
    try{ e.frame.contentWindow.location.replace('about:blank'); }
    catch(x){ try{ e.frame.src='about:blank'; }catch(x2){} }
    if(e===topOf(cur))drawHead();
  }
  /* 다시 불러오기 — 그 칸의 iframe 을 새로 세운다(옛 칸 몫 기록 칸은 bury 가 lost 로). 지금 보이는 칸이면 보인 채로 */
  function reload(e){
    var k=tabOf(e), s=k?stacks[k]:null, i=s?s.indexOf(e):-1, vis=e===topOf(cur);
    unwatch(e);
    unbox(e);
    bury(e);
    if(e.el&&e.el.parentNode)e.el.parentNode.removeChild(e.el);
    e.el=null; e.frame=null; e.fail=false; e.how='reload';
    ensure(e, i>=0?i:null);
    if(vis)on(e.el);
  }

  /* 첫 그림 뒤 한 번 할 일(깊은 진입 — 바로 위 부모 싣기) */
  function later(e){ var f=e&&e.after; if(!f||e.fail)return; e.after=null; setTimeout(f, 0); }
  /* 쉬던 칸이 다시 실렸다 — 적어 둔 표지의 원소 머리 + dy 로(desk `restore` 꼴, 접혀 안 보이면 보이는 조상으로), 표지가 없으면 y */
  function putPlace(e){
    var a=e.place, w=win(e), el, dy;
    e.place=null;
    if(!a||!w)return;
    try{
      el=WP.pure.anchorEl(w.document, a);
      dy=a.dy||0;
      while(el&&el.checkVisibility&&!el.checkVisibility()){ el=el.parentElement; dy=0; }
      w.scrollTo({top:el?el.getBoundingClientRect().top+w.scrollY+dy:a.y||0, behavior:'instant'});
    }catch(x){}
  }

  /* ── 칸 상한(판단 50) — 칸을 세울 때와 실린 뒤마다 `pickRest` 가 고른 칸을 쉬게 한다. 쓰던 글·보이는 칸(움직이는 중 포함)·싣는 중인
     칸은 고르지 않고, 본 때는 max(본 때, 세운 때)로 센다(막 세운 칸이 바로 쉬지 않게) ── */
  function keepsDraft(e){ var w=win(e); return !!(w&&WP.writing&&WP.writing(w)); }
  function cap(){
    var n, id, hit, k, shadow, map, live;
    if(drag&&drag.on)return;                           /* 잡은 끌기 동안만 — 잡기 전 누름은 아래 칸을 안 세웠다 */
    live=liveN();
    keepLive(live);
    if(live<=T.cap)return;                             /* 넘을 때만 쓰던 글을 잰다(writing 은 칸 문서에 beforeunload 를 흉내 낸다) */
    for(n=0;n<64;n++){
      shadow={}; map={};
      for(k in stacks)if(own.call(stacks, k)&&stacks[k])shadow[k]=stacks[k].map(function(e){
        map[e.id]=e;
        return {id:e.id, saw:Math.max(e.saw||0, e.opened||0), rest:e.rest||(e.el?null:{anchor:null}),
                keep:e.loading||!!(e.el&&!e.el.classList.contains('off'))};
      });
      id=P.pickRest(shadow, cur, T.cap, function(x){ return x.keep||keepsDraft(map[x.id]); });
      hit=id!=null?map[id]:null;
      if(!hit)return;
      rest(hit);
      keepLive(liveN());
    }
  }
  /* 살아 있는 칸 수 — 재는 줄 꼬리 `live`, 그리고 앱이 버려졌을 때 마지막 값으로 sessionStorage 에 적어 둔다(판 3 정한 것 9) */
  function liveN(){ var n=0; each(function(e){ if(e.frame)n++; }); return n; }
  function keepLive(n){ try{ sessionStorage.setItem(S.LIVE_KEY, String(n)); }catch(x){} }
  /* 껍데기가 뒤로 갈 때(visibilitychange → hidden) 마지막으로 한 번 더 적는다 — 이 값이 버려지기 전 마지막 값이다(걷는 길 `drop`·쉬는 길 `cap` 도 적는다) */
  function noteLive(){ if(document.visibilityState==='hidden')keepLive(liveN()); }
  /* 쉬게 한다 — {url, name, rest:{anchor}} 만 남기고 iframe 을 지운다(그 칸 몫 기록 칸은 bury 가 lost 로) */
  function rest(e){
    var w=win(e), a=null;
    unDrag(e);
    try{ if(w)a=WP.pure.anchorOf(w.document, w.scrollY); }catch(x){ a=null; }
    unwatch(e);
    bury(e);
    if(e.el&&e.el.parentNode)e.el.parentNode.removeChild(e.el);
    e.el=null; e.frame=null; e.box=null; e.loading=false; e.rest={anchor:a}; e.meter=null;
  }

  /* ── 가장자리 끌기(판단 11·48·54) — 칸 창(과 껍데기 칸 자리 — 느림·못 불러옴 상자 위)에 포인터 캡처 듣개 넷. 덮개 띠는 없다.
     깊이 2 이상·겹침 없음·왼쪽 띠(T.band) 안에서 시작해 `lock` 이 back 이면 잡는다: 위 칸은 손가락을 따라가고(esqFeel.follow), 아래 칸은
     폭의 recede 만큼 왼쪽에서 따라오며 dim 만큼 어둡다(place), 끌기 표지 원, 넘김 문턱을 넘으면 esqFeel.cross·뒤로 단추 글 굵게.
     놓으면 `release` — pop 이면 폭까지 스프링 뒤 아래 단계로, 아니면 0 으로. pointercancel(OS 가 손짓을 가져감)은 늘 되돌린다.
     손짓 뒤 click 은 eat 동안 먹고, 움직이지 않은 누름은 칸에 그대로 간다 ── */
  /* 껍데기 좌표 — 칸 창의 사건은 그 iframe 의 지금 자리(끌리는 transform 포함)를 더한다 */
  function gpt(ev, e){
    var x=ev.clientX, y=ev.clientY, r;
    if(e&&e.frame&&ev.view&&ev.view!==window){ try{ r=e.frame.getBoundingClientRect(); x+=r.left; y+=r.top; }catch(er){} }
    return {x:x, y:y};
  }
  /* 대화 집중 보기(이슈 #20741)가 선 칸인가 — 그때의 가장자리 끌기는 단계가 아니라 맨 위에 뜬 것(작업 상세, 없으면 집중 보기)을 뒤로 한 번으로 닫는다.
     칸은 안 움직이고 끌기 표지만 따라온다 */
  function focusOn(w){ try{ return !!w&&w.document.documentElement.classList.contains('focus-on'); }catch(x){ return false; } }
  function focusBack(e){
    var w=win(e);
    try{ if(openLayer(w))w.history.back();else w.wdTalkFocus.leave('back'); }catch(x){}
  }
  function dragDown(ev, e){
    var s=st(), w, p, foc;
    if(P.staleDrag(drag, ev))dragDrop();             /* 떼기를 못 들은 끌기(죽은 문서로 간 pointerup) — 새 첫 손가락이 오면 버린다 */
    /* 둘째 손가락이면 잡던 끌기를 버린다(뒤로 가지 않는다) — 두 손가락은 글자 크기 몫이고(이슈 #20394 판 2), 뿌리 `vz-pinch` 가 브라우저
       확대를 꺼 예전처럼 pointercancel 이 끌기를 끊어 주지 않는다 */
    if(ev.isPrimary===false){ if(drag)dragDrop(); return; }
    if(drag||inflight||!started||!e||e.dropped)return;
    if(ev.button!=null&&ev.button>0)return;
    w=win(e); foc=focusOn(w);
    if(s.length<2&&!foc||s[s.length-1]!==e)return;
    if(!foc&&(w&&openLayer(w)||e.held))return;                 /* 열린 겹침(시트·검색 창)이 있으면 끌기 아님 — 뒤로는 그 겹침부터 닫는다 */
    p=gpt(ev, e);
    if(p.x>T.band)return;
    ev.wdStageEdge=true;      /* 이 누름은 단계 끌기 후보 — 칸 문서 swipe.js(행 밀기·면 넘기기)는 받지 않는다(한 손짓 = 한 단계, 띠 32 > swipe.js 가장자리 20) */
    /* go 가 있으면 단계는 안 움직이고 그 칸 문서 안에서 물러선다 — 집중 보기 풀기, 또는 문서가 제 안에 쌓은 칸(`ownBack`) */
    drag={id:ev.pointerId, x0:p.x, y0:p.y, w:width(), on:false, d:0, top:e, below:s[s.length-2], samp:[], crossed:false, go:foc?focusBack:ownBack(e)?goInside:null};
  }
  function dragMove(ev){
    var g=drag, p, dx, dy, k, x, F;
    if(!g||ev.pointerId!==g.id)return;
    p=gpt(ev, g.top);
    dx=p.x-g.x0; dy=p.y-g.y0;
    if(!g.on){
      k=P.lock(dx, dy, g.x0, T.band);
      if(k===null)return;
      if(k!=='back'||g.top.dropped||topOf(cur)!==g.top||inflight){ drag=null; return; }
      g.on=true;
      try{ (ev.target&&ev.target.setPointerCapture?ev.target:ev.view.document.documentElement).setPointerCapture(ev.pointerId); }catch(er){}
      if(!g.go){
        ensure(g.below, st().indexOf(g.below));
        on(g.below.el);
        g.top.el.classList.add('lift');
      }
    }
    if(ev.cancelable)ev.preventDefault();
    g.d=Math.max(0, dx);
    g.samp.push([ev.timeStamp, p.x]);
    if(g.samp.length>12)g.samp.shift();
    if(!g.go)place(g.top.el, g.below.el, g.d, g.w);
    if(edgeEl){
      edgeEl.style.opacity='1';
      edgeEl.style.transform='translate('+Math.min(g.d*0.25, 48)+'px, '+(p.y-20)+'px)';
    }
    x=g.d>=g.w*T.swipe;
    if(x!==g.crossed){
      g.crossed=x;
      F=feel();
      if(edgeEl){ if(F&&F.cross)F.cross(edgeEl, x); else edgeEl.classList.toggle('crossed', x); }
      if(backEl)backEl.classList.toggle('crossed', x);
    }
  }
  /* 남은 끌기를 버린다 — 표지를 걷고, 잡은 끌기였으면 위·아래 칸을 0 자리로 되돌린다(dragEnd 의 되돌림 꼴, 움직임 없이) */
  function dragDrop(){
    var g=drag;
    drag=null;
    if(!g)return;
    if(edgeEl){ edgeEl.style.opacity='0'; edgeEl.classList.remove('crossed'); }
    if(backEl)backEl.classList.remove('crossed');
    if(!g.on||g.go)return;
    if(g.below&&g.below.el&&topOf(cur)!==g.below)off(g.below.el);
    if(g.top&&g.top.el){ g.top.el.classList.remove('lift'); mover(g.top.el).set(0); unset(g.top.el); }
  }
  /* 끌던(끌려던) 칸 문서가 바뀌거나 걷히면 그 끌기는 끝났다 — 떼기는 죽은 문서로 간다 */
  function unDrag(e){ if(drag&&drag.top===e)dragDrop(); }
  /* 최근 100ms 표본의 속도(px/s) — 한 끌기의 사건은 한 문서의 timeStamp 다 */
  function vel(samp){
    if(samp.length<2)return 0;
    var b=samp[samp.length-1], i=samp.length-1, a, dt;
    while(i>0&&b[0]-samp[i-1][0]<=100)i--;
    a=samp[i]; dt=(b[0]-a[0])/1000;
    return dt>0?(b[1]-a[1])/dt:0;
  }
  function dragEnd(ev){
    var g=drag, v, r;
    if(!g||ev.pointerId!==g.id)return;
    drag=null;
    if(edgeEl){ edgeEl.style.opacity='0'; edgeEl.classList.remove('crossed'); }
    if(backEl)backEl.classList.remove('crossed');
    if(!g.on)return;                                   /* 움직이지 않은(문턱 안) 누름 — 칸에 그대로 간다 */
    eatTill=Date.now()+T.eat;
    v=vel(g.samp);
    r=P.release(ev.type, g.d, g.w, v);
    if(g.go){ if(r==='pop'&&!g.top.dropped)g.go(g.top); return; }
    run(function(){
      return settle(g, r==='pop'?g.w:0, r==='pop'?Math.max(v, 0):Math.min(v, 0)).then(function(){
        var s=st();
        if(r==='pop'&&!g.top.dropped&&s[s.length-1]===g.top&&s.length>1){
          return popTo(cur, s.length-2, 'drag').then(function(){ if(atEnd())guard=true; return sync(); });
        }
        if(g.below.el&&topOf(cur)!==g.below)off(g.below.el);
        if(g.top.el){ g.top.el.classList.remove('lift'); mover(g.top.el).set(0); unset(g.top.el); }
        return null;
      });
    }, r==='pop'?timed('stage-back', clockOf(ev.view||window, ev.timeStamp)):null);
  }
  /* 놓은 뒤 — 끌던 자리에서 to 까지 K.spring 으로(위·아래 칸이 한 값으로 움직이게 glide 가 place 를 부르고, transform 은 place 안의
     esqFeel.follow 가 쓴다). Motion 이 없으면 out 곡선 tween, 움직임 줄이기면 끝값 한 번 */
  function settle(g, to, v){
    var F=feel(), from=g.d;
    function put(x){ place(g.top.el, g.below.el, x, g.w); }
    if(F&&F.glide&&window.Motion&&!still())return F.glide(from, to, put, {velocity:v});
    return tween(T.dur, T.outEase, function(x){ put(from+(to-from)*x); });
  }
  /* 사람의 누름만 먹는다 — 집중 보기를 풀며 다시 누르는 링크(web/backlayer.js `a.click()`)는 지나간다 */
  function eatClick(ev){ if(Date.now()<eatTill&&ev.isTrusted&&ev.detail){ ev.preventDefault(); ev.stopImmediatePropagation(); } }
  /* 칸 창 하나에 듣개 넷(과 click 먹기) — of() 는 그 문서의 칸 기록 */
  function edgeHands(w, of){
    w.addEventListener('click', eatClick, true);
    w.addEventListener('pointerdown', function(ev){ dragDown(ev, of(ev)); }, true);
    w.addEventListener('pointermove', dragMove, true);
    w.addEventListener('pointerup', dragEnd, true);
    w.addEventListener('pointercancel', dragEnd, true);
  }
  function slotOfEl(el){
    var hit=null, c=el&&el.closest?el.closest('.sg-slot'):null;
    if(c)each(function(x){ if(!hit&&x.el===c)hit=x; });
    return hit;
  }

  /* ── 칸 안 변경 받기(작업 8, 이 계획이 정한 것 13) — desk.js `poll`·`hear`·`feed`·`catchUp` 꼴. 껍데기가 창에 하나뿐인 긴 대기
     (`/fresh?since=&boot=&wait=1`, 보이고 포커스가 있을 때만)를 쥐고, 칸의 `fresh.js` 가 묻는 `/fresh?since=` 는 칸 fetch 감싸개가 304 로
     답한다. 들은 변경은 칸마다 `roles`·`feedAct` 로 나눈다 — 더미마다 맨 칸(지금 탭이든 다른 탭이든 — 결정 20200.4 「숨은 탭도 늘 받는다」,
     그래서 탭으로 돌아오면 바로 최신)은 칸 창의 `F.check('tab')`(바쁘면 「새 변경 있음」 줄로 미룬다), 같은 더미의 덮인 아래 칸은 「바뀜」
     표시(news)만 달고 드러날 때(`turnAll`) 받는다. 기동이 바뀌면 모든 칸의 번호를 버리고(seq=-1) 모든 변경('*')으로 친다 — 맨 칸은 다시
     받고 덮인 칸은 드러날 때. 칸 문서가 새로 서면 그 문서가 본 번호(`data-fresh-seq`)부터 센다(`catchUp`) ── */
  var fseq='', fboot='', fgen=0, fctl=null, asking=false, pollT=0, heard=[], RETRY_MS=5000, HEARD_MAX=40, stale=false;
  var ffloor=0;              /* 들은 것이 덮는 첫 번호 — 이 번호까지의 변경은 `heard` 에 없다(껍데기가 서기 전 것과 넘쳐 버린 것) */
  function awake(){ try{ return !document.hidden&&document.hasFocus(); }catch(x){ return true; } }
  function poll(wait){
    clearTimeout(pollT); pollT=0;
    if(asking||!started||!awake())return;
    asking=true;
    var g=fgen, o={cache:'no-store', credentials:'same-origin'};
    try{ fctl=new AbortController(); o.signal=fctl.signal; }catch(x){ fctl=null; }
    function next(ms){ asking=false; fctl=null; pollT=setTimeout(function(){ pollT=0; poll(true); }, ms); }
    fetch(base()+'/fresh?since='+encodeURIComponent(fseq)+'&boot='+encodeURIComponent(fboot)+(wait?'&wait=1':''), o).then(function(r){
      if(r.status===200)return r.json();
      if(r.status===304)return null;
      throw new Error(String(r.status));
    }).then(function(j){
      if(g!==fgen)return;
      next(!j||j.wait!==0?0:RETRY_MS);               /* 자리가 없었다(wait:0) — 5초 간격 묻기로 내린다 */
      hear(j);
    }).catch(function(){ if(g===fgen)next(RETRY_MS); });
  }
  function unplug(){
    fgen++; clearTimeout(pollT); pollT=0;
    if(fctl)try{ fctl.abort(); }catch(x){}
    fctl=null; asking=false;
  }
  /* 보임·포커스가 바뀌었다 — 포커스가 껍데기와 칸 사이를 옮긴 것이면 그대로다(hasFocus 는 칸 안 포커스도 참) */
  function plug(){
    setTimeout(function(){
      if(!started)return;
      if(!awake()){ if(asking||pollT)unplug(); }
      else if(!asking&&!pollT)poll(false);
    }, 0);
  }
  function hear(j){
    if(!j)return;
    var again=!!(fboot&&j.boot&&String(j.boot)!==fboot), ev={seq:+j.seq||0, kinds:j.kinds||[], iids:j.iids||[], at:Date.now()}, r;
    if(j.seq!=null)fseq=String(j.seq);
    if(j.boot)fboot=String(j.boot);
    if(again){ heard=[]; ffloor=0; ev.kinds=['*']; each(function(e){ e.seq=-1; }); stale=true; }   /* 새 기동은 번호를 새로 센다 · 껍데기는 앱이 뒤로 갈 때 다시 싣는다(leaveStale) */
    if(!ev.kinds.length&&!ev.iids.length)return;
    heard.push(ev);
    if(heard.length>HEARD_MAX)ffloor=heard.shift().seq;
    r=P.roles(stacks);
    each(function(e){ feed(e, ev, r[e.id]); });
    secSync();
  }
  /* 변경 하나를 칸 하나에 — 실린(landed) 칸만. 싣는 중인 칸은 선 뒤 catchUp 이 받는다 */
  function feed(e, ev, role){
    var w=win(e), F, act;
    if(!w||!w.__wdStageLanded||e.loading||e.fail||e.dropped||ev.seq<=e.seq)return;
    try{
      F=w.wdFresh;
      act=P.feedAct(role, !!(F&&F.pure&&F.pure.wants(F.pure.words(w.document.body.getAttribute('data-fresh')), ev)));
      if(!act)return;
      e.seq=ev.seq;
      if(act==='check'){ e.news=false; F.check('tab'); }   /* 맨 칸이 받았다 — 덮였을 때 단 「바뀜」도 받은 것(다른 탭에서 걷혀 맨 칸이 된 옛 아래 칸) */
      else e.news=true;
    }catch(x){}
  }
  function catchUp(e, w){
    var b=null, same, i, r;
    try{ b=w.document.body; }catch(x){ b=null; }
    if(!b||!b.getAttribute)return;
    same=b.getAttribute('data-fresh-boot')===fboot;
    e.seq=same?+b.getAttribute('data-fresh-seq')||0:-1;
    e.news=false;
    r=P.roles(stacks);
    /* 기동이 다른 문서는 번호로 못 가른다 — 싣기 시작한 뒤에 들은 것만(앞서 들은 것까지 주면 받은 문서가 또 받기를 되풀이한다) */
    for(i=0;i<heard.length;i++)if(same||heard[i].at>=(e.t0||0))feed(e, heard[i], r[e.id]);
    if(same&&e.seq<ffloor)missed(e, w, b);
  }
  /* 껍데기가 듣기 전의 변경(desk.js `missed` 와 같다) — 먼저 낸 옛 화면(이슈 #20669)은 번호가 껍데기보다 뒤질 수 있어, 그 번호 뒤에 바뀐 것을
     한 번 물어 그 칸에만 나눈다. 못 물었으면 화면의 30초 갱신이 받는다 */
  function missed(e, w, b){
    fetch(base()+'/fresh?since='+e.seq+'&boot='+encodeURIComponent(fboot), {cache:'no-store', credentials:'same-origin'}).then(function(r){
      return r.status===200?r.json():null;
    }).then(function(j){
      if(!j||String(j.boot)!==fboot||win(e)!==w||w.document.body!==b)return;
      feed(e, {seq:+j.seq||0, kinds:j.kinds||[], iids:j.iids||[]}, P.roles(stacks)[e.id]);
    }).catch(function(){});
  }
  /* 기동 바뀜 다시 싣기(판 3 정한 것 8) — 껍데기 문서는 새 기동의 껍데기 코드·단계 지도를 모른다. 기동이 바뀐 뒤(stale) 앱이 뒤로 가면
     (껍데기 visibilitychange → hidden) 지금 탭 맨 칸의 껍데기 주소로 다시 싣는다 — 사람이 앱을 떠난 사이라 보이지 않는다. 칸마다 보는 것은
     판 2 의 신호 그대로다: 쓰던 글은 칸 상한이 쓰는 `keepsDraft`(WP.writing — 친 글·화면 보내기 hold·떠남을 막는 화면), 싣는 중은 느림·못
     불러옴 시계가 보는 `e.loading`, 보내는 중은 껍데기 움직임(inflight)과 칸 문서 `wdFresh.leaving()`(링크·폼 이동이 시작됐다). 셸이 이어 세는 답(`wdHold`, 이슈 #20683)도
     보내는 중으로, 닫지 않은 그 알림은 쓰던 글로 친다. 막 누름은
     껍데기·칸 창의 `userActivation.isActive`(누른 지 몇 초 안) — 칸 안 파일·카메라 고르기 창도 앱을 가려 hidden 을 내므로 그때는 떠나지
     않는다(고른 파일을 잃는다). 홈·OS 뒤로 손짓은 활성을 주지 않는다. 주소는
     replaceState 로 바꾸고 reload 로 싣는다 — 같은 주소의 location.replace 는 조각이 있으면 조각 이동이라 다시 싣지 않고, 이력 칸 번호
     (history.state)도 잃는다. 떠날 때 pagehide 의 save 가 더미를 적어 다시 읽기 되살림(revive)이 잇는다 */
  function leaveStale(){
    var t=topOf(cur), ld=false, K=window.wdHold, sd=inflight>0||!!(K&&K.busy()), wr=!!(K&&K.unseen()), tp=active();
    if(!stale||!t||document.visibilityState!=='hidden')return;
    each(function(e){
      var w=win(e);
      if(!e.frame)return;
      if(e.loading)ld=true;
      try{ if(w&&w.wdFresh&&w.wdFresh.leaving&&w.wdFresh.leaving())sd=true; }catch(x){}
      try{ if(w&&w.navigator.userActivation&&w.navigator.userActivation.isActive)tp=true; }catch(x){}
    });
    if(!ld&&!sd&&!tp)each(function(e){ if(!wr&&e.frame&&keepsDraft(e))wr=true; });   /* writing 은 칸 문서에 beforeunload 를 흉내 낸다 — 마지막에 */
    if(!P.mayLeave({stale:stale, hidden:true, writing:wr, loading:ld, sending:sd, touched:tp}))return;
    try{ history.replaceState(history.state, '', P.shellHref(t.url+(t.hash||''), base())); }catch(x){}
    location.reload();
  }
  /* 칸 자리가 바뀌었다(움직임 끝·칸 세움) — 껍데기 표지 dk(보이는 칸이 아님 — `veil`)를 다시 정하고, 바뀐 칸 문서에 visibilitychange 를 쏜다(화면의 고리·
     멈춤이 지금 탭을 가릴 때처럼 돈다). 드러난 칸에 「바뀜」이 있으면 받는다. 새로 세운 칸(dk 가 null)은 표지만 적는다 */
  function turnAll(){
    var v=P.veil(stacks, cur);
    each(function(e){
      if(!e.frame)return;
      var dk=!!v[e.id], was=e.dk, w;
      if(was===dk)return;
      e.dk=dk;
      if(was==null)return;
      w=win(e);
      if(!w||!w.__wdStageAdopted)return;
      try{ w.document.dispatchEvent(new w.Event('visibilitychange', {bubbles:true})); }catch(x){}
      if(!dk&&e.news){ e.news=false; try{ w.wdFresh.check('tab'); }catch(x){} }
    });
    secSync();
  }

  /* ── 재는 줄(판단 49, `changes.MOVE_HOWS` 의 stage-open·stage-back·stage-tab) — 칸 안 문서의 `fresh.js` 는 위층이 아니라 제 줄(open·back)을
     안 보낸다. 셋 다 누름(사건 timeStamp 를 그 창 timeOrigin 으로 편 시각)부터 잰다. stage-open 은 새 칸의 첫 그림(칸 창 시계)과 칸 첫 바이트,
     stage-back 은 아래 칸을 보인(on) 뒤 첫 그림 틀(rAF), stage-tab 은 그 탭 맨 칸이 보인 첫 그림 틀 — 보인 칸이 아직 그리지 않았으면(새로
     실음·쉬던 칸) 그 첫 그림까지. 뒤 둘은 서버에 묻지 않아 ttfb:- 다. run(f, timed(…)) 가 세운 값을 보인 자리(reveal)가 한 번 가져간다 ── */
  function clockOf(w, stamp){
    try{ var p=(w||window).performance; return p.timeOrigin+(typeof stamp==='number'&&isFinite(stamp)?stamp:p.now()); }
    catch(x){ return Date.now(); }
  }
  function timed(how, t0){ return typeof t0==='number'&&isFinite(t0)?{how:how, t0:t0}:null; }
  function reveal(e){
    var m=meas;
    meas=null;
    if(!m||!e||e.dropped)return;
    if(m.how==='stage-open'||e.paint==null){ e.meter=m; return; }      /* 첫 그림에서(opened) */
    requestAnimationFrame(function(){
      var w=win(e);
      if(w&&!e.dropped)S.tellMove(w, e.url, m.how, P.since(m.t0, performance.timeOrigin, performance.now()), null, liveN());
    });
  }
  function opened(e, w, t){
    var m=e.meter, origin=null, ttfb=null;
    if(!m)return;
    e.meter=null;
    if(!P.meterLive(m, Date.now()))return;            /* 시한 넘은 meter — 이 첫 그림은 그 누름의 것이 아니다 */
    try{
      origin=w.performance.timeOrigin;
      if(m.how==='stage-open')ttfb=(w.performance.getEntriesByType('navigation')[0]||{}).responseStart;
    }catch(x){}
    S.tellMove(w, e.url, m.how, P.since(m.t0, origin, t), ttfb, liveN());
  }

  /* ── 쓰는 중 알림(판단 45, 이 계획이 정한 것 10) — 서비스 워커가 마지막 위층 창에 보내는 `wd-over` 에 답한다. 같은 출처·접두 안이고
     단계 지도에 든 주소면 그 탭 더미만 `deep` 대로 걷고(쓰던 글 칸은 남긴다) 사슬을 쌓아 그 탭을 보이고 true, 아니면 false(워커가 창을
     옮긴다). 다른 탭 더미는 그대로다 ── */
  function onMessage(ev){
    var d=ev.data, port=ev.ports&&ev.ports[0], ok=false;
    if(!d||d.type!=='wd-over'||!port)return;
    try{ ok=over(String(d.url||'')); }catch(x){ ok=false; }
    try{ port.postMessage(ok); }catch(x){}
  }
  function over(url, linked){
    var app=P.overApp(url, location.href, base()), chain;
    if(!app||!started)return false;
    if(linked)return follow(app);
    chain=P.entryChain(P.chainOf(app, info), P.hashOf(app));
    if(!chain.length)return false;                     /* 칸 밖 문서(단계 0) — 워커가 창을 옮긴다 */
    run(function(){ return arriveAt(chain, app); });
    return true;
  }
  /* 통화 중에 누른 알림이나 바로가기(이슈 #20871) — 알림 자리(`arriveAt`)처럼 탭 더미를 갈아 끼우지 않고, 맨 칸에서 그 링크를 누른 것과 같이 연다. 그래야
     뒤로가 하던 대화로 온다. 열린 시트는 링크로 떠날 때처럼 닫는다(`'act'`). 칸이 바뀌지 않는 주소면 조수 창도 닫는다 — 그 창이 누른 쪽을 가린다 */
  function follow(app){
    var e=topOf(cur), r, w;
    if(!e)return false;
    r=P.route({url:e.url}, {url:app, other:false}, 'push', info);
    if(r.act==='out')return false;                     /* 칸 밖 문서 — 맨 위가 옮긴다 */
    w=win(e);
    try{ w.esqSheet.close('act'); }catch(x){}
    if(r.act==='replace')try{ w.wdSecWin.close('click'); }catch(x){}
    if(e.url!==P.canon(app)||(e.hash||'')!==P.hashOf(app))take(e, r, app);
    return true;
  }
  /* 사슬 → 칸 기록(뿌리부터, 맨 끝만 그 주소 그대로·나머지는 주소만 든 쉬는 칸). low 는 바로 아래 칸의 이름(모르면 뺀다) — 그 칸이 실릴 때까지 쓴다 */
  function entries(chain, app, low){
    return chain.map(function(p, i){
      if(i===chain.length-1)return mk(app);
      var e=mk(p, i===chain.length-2?low:'');
      e.rest={anchor:null, fresh:true};                /* 한 번도 안 실린 칸 — 세우면 'open'(wakeHow) */
      return e;
    });
  }
  /* 맨 칸이 첫 그림을 그린 뒤 바로 위 부모를 싣는다(쉬는 칸이면). 첫 그림을 안 알리는 문서(리포트)는 다 실렸으면 그린 것으로 본다 — 알림 길은
     들어오는 움직임 뒤에 여기 와 그 문서의 load 를 놓친다(이슈 #20824) */
  function parentAfter(tab){
    var s=stacks[tab]||[], top=s[s.length-1], par=s[s.length-2];
    if(!top||!par||!par.rest)return;
    top.after=function(){ var q=stacks[tab]||[], i=q.indexOf(par); if(!par.dropped&&par.rest&&i>=0&&i===q.length-2)ensure(par, i); };
    if(top.paint!=null||(!top.loading&&(win(top)||{document:{}}).document.readyState==='complete'))later(top);
  }
  function arriveAt(chain, app){
    var tab=P.entryTab(chain, TABS), t=topOf(tab), r;
    if(tab===cur&&t&&t.url===P.canon(app)){            /* 이미 보는 화면 — 조각만 다르면 칸 안에서 */
      if((t.hash||'')!==P.hashOf(app))pass(t, app);
      return Promise.resolve();
    }
    r=P.deep({cur:cur, stacks:stacks}, tab, entries(chain, app), keepsDraft);
    return arrive(r, topOf(cur)).then(function(){ parentAfter(tab); return sync(); });
  }
  /* 새 상태 {cur, stacks, drop} 로 — 맨 칸이 바뀌면 겹쳐 바꿈(150ms), 같으면 걷기만. from 은 앞 맨 칸. 갈 탭의 더미가 없으면(메뉴 고침이
     지금 탭을 걷고 한 번도 안 지은 집 탭으로 갈 때) fadeTo 가 그 탭 첫 칸을 짓는다 — 걷기만 하면 보이는 칸까지 걷혀 빈 화면이 된다 */
  function arrive(r, from){
    var s, top, was=cur;
    stacks=r.stacks; cur=r.cur;
    if(r.order)order=r.order;                          /* 메뉴 고침 — 걷힌 탭을 뺀 차례가 함께 온다 */
    if(was!==cur&&topOf(was))order=P.visit(order, was, cur);
    s=st(); top=s[s.length-1];
    s.forEach(function(e, i){ if(e.el)e.el.style.zIndex=String(i+1); });
    if(!top)return fadeTo(cur, null, r.drop, from);
    if(top===from){ (r.drop||[]).forEach(drop); shown(); return Promise.resolve(); }
    return fadeTo(cur, null, r.drop, from);
  }
  /* 워커에 「이 창을 보고 있다」 — `noteover.js` `seen` 과 같은 조건(칸 문서의 noteover 는 위층이 아니라 안 보낸다) */
  function seen(){
    try{
      var c=navigator.serviceWorker&&navigator.serviceWorker.controller;
      if(c&&document.visibilityState==='visible'&&document.hasFocus())c.postMessage({type:'wd-seen'});
    }catch(x){}
  }

  /* ── 메뉴 고침(판단 41) — 칸 문서의 `data-menu-ver` 가 껍데기 값과 다르면 껍데기 주소를 다시 받아 하단 탭을 갈아 끼운다. 빠진 탭의
     더미는 걷되 쓰던 글 칸은 「메뉴」 칸 위로 옮긴다(`retab`). 단계 지도·탭 이름·집 탭도 새 껍데기 값으로. 살려 둔 칸들의 드로어 줄도 함께
     간다(`menuSlots`, 이슈 #20514) — 「메뉴」 시트가 맨 칸 문서의 드로어를 읽어, 문서를 안 바꾸고 줄만 갈면 쓰던 글이 남는다 ── */
  function menuVerOf(w){ try{ return w.document.body.getAttribute('data-menu-ver')||''; }catch(x){ return ''; } }
  function menuCheck(w){
    var v=menuVerOf(w);
    if(!v||!MENU_VER||v===MENU_VER||v===menuMiss)return;
    if(menuBusy){ menuMore=v; return; }                /* 받는 사이 또 저장했다 — 다 받고 견준다 */
    menuAsk(v);
  }
  /* 못 받은 판(menuMiss)이 있는데 옛 칸이 다시 보인다 — 그때 다시 받는다. 새 판을 든 칸이 설 때는 넘긴다(칸이 설 때마다 다시 받지 않게) */
  function menuRetry(w){
    var v=menuMiss&&!menuBusy?menuVerOf(w):'';
    if(v&&v!==menuMiss)menuAsk(menuMiss);
  }
  function menuAsk(v){
    menuBusy=true; menuMore='';
    fetch(P.menuHref(location.href), {credentials:'same-origin', cache:'no-store'})
      .then(function(r){ return r.ok?r.text():null; })
      .then(function(t){ return !!t&&navFree().then(function(){ return remenu(new DOMParser().parseFromString(t, 'text/html')); }); })
      .catch(function(){ return false; })
      .then(function(ok){
        menuBusy=false;
        menuMiss=ok?'':v;
        if(ok&&menuMore&&menuMore!==MENU_VER)menuAsk(menuMore);
      });
  }
  /* 살려 둔 칸마다 드로어 줄을 새 것으로(web/sheet.js `remenu`) — 새 판을 적어 다시 보일 때 또 갈지 않는다. 쉬던 칸은 깨울 때 서버가 새로
     그리고, 싣는 중인 칸은 선 뒤 `menuCheck` 가 본다. 줄을 못 가는 칸(내 메뉴를 처음 채웠거나 다 비워 문서의 꼴이 갈렸다)은 가려져 있고 쓰던
     글이 없을 때 쉬게 해 다시 볼 때 새로 싣는다 */
  function menuSlots(dr, nav){
    if(!dr)return;
    each(function(e){
      var w=win(e), v=w&&w.__wdStageLanded&&!e.loading&&!e.fail&&!e.dropped?menuVerOf(w):'', S;
      if(!v||v===MENU_VER)return;
      try{ S=w.esqSheet; if(!S||!S.remenu||S.remenu(dr, nav)){ w.document.body.setAttribute('data-menu-ver', MENU_VER); return; } }catch(x){ return; }
      if(e.el&&e.el.classList.contains('off')&&!(drag&&drag.on)&&!keepsDraft(e))rest(e);
    });
  }
  /* 하단 줄에서 손을 뗄 때까지 — 누르고 있거나 고르개가 떠 있는데 줄을 갈면 누른 칸이 사라져 누름이 끊긴다(이슈 #20564). 뗐다는 소식이 못 온 누름은 3초 뒤 버린다 */
  function navFree(){
    return new Promise(function look(res){
      var N=window.wdNavPick;
      if(Date.now()<navBusy||(N&&N.isOpen()))setTimeout(function(){ look(res); }, 100);
      else res();
    });
  }
  function remenu(doc){
    var b=doc&&doc.body, nn=doc&&doc.querySelector('body>nav:not(.sg-faces)'), map, src=nn, tpl=doc&&doc.getElementById('sg-menu'), dr=tpl&&tpl.content.querySelector('aside.drawer');
    if(!b||!b.classList.contains('stage-shell')||!nn||!navEl)return false;
    if(b.getAttribute('data-menu-ver')===MENU_VER){ menuSlots(dr, src); return true; }      /* 옛 칸이 늦게 섰다 — 하단 탭은 이미 새 것이다 */
    try{ map=JSON.parse(b.getAttribute('data-stage-map')||'{}')||{}; }catch(x){ map={}; }
    nn=document.importNode(nn, true);
    navEl.parentNode.replaceChild(nn, navEl);
    navEl=nn;
    MENU_VER=b.getAttribute('data-menu-ver')||'';
    body.setAttribute('data-menu-ver', MENU_VER);
    info=P.mapInfo(map); RAW=map.raw||[];
    TABS=(map.tabs||[]).slice();
    FOLDED=b.getAttribute('data-folded')==='1';
    readNames();
    HOME=homeOf(b.getAttribute('data-stage-home'));
    menuSlots(dr, src);
    drawTabs();                                        /* 갈아 끼운 탭에 지금 불빛(「검색」·「메뉴」 포함)을 다시 칠한다 */
    findPaint();
    cntSync();
    run(function(){ var from=topOf(cur); return arrive(P.retab({cur:cur, stacks:stacks, order:order}, TABS, HOME, keepsDraft), from).then(sync); });
    return true;
  }

  /* ── 누름 손잡이 ── */
  /* 하단 탭 — 머리 스크립트의 캡처 click. 탭 칸은 탭 바꿈·다시 누름, 「검색」은 맨 칸 문서의 검색 창, 「메뉴」는 맨 칸 문서의 메뉴 시트
     (이 계획이 정한 것 14 — 껍데기는 셸 번들을 싣지 않는다. 고른 화면은 칸 안 이동으로 온다) */
  function onNavClick(ev){
    var c=ev.target&&ev.target.closest?ev.target.closest('a[href], .nmenu'):null, top, w, tab;
    if(!c||!navEl||!navEl.contains(c))return;
    if(ev.wdRec)return;                              /* 앱의 「폰 녹음」 누름 — 앱 다리(web/appbridge.js)가 이동을 막고 녹음 화면을 연다 */
    ev.preventDefault();
    top=topOf(cur);
    w=win(top);
    if(c.hasAttribute('data-swopen')){
      /* 폰의 두 단계 누름(이슈 #20619, web/findpress.js) — 같은 손짓 안에서 맨 칸의 함수를 바로 불러야 자판이 뜬다 */
      if(w&&w.wdFind&&w.wdFind.press({mode:navEl.getAttribute('data-find'), mod:ev.button>0||ev.ctrlKey||ev.metaKey||ev.shiftKey||ev.altKey}))return;
      if(w&&w._sw&&w._sw.open)w._sw.open();
      else if(top&&!inflight)navFrom(top, c.getAttribute('href'), clockOf(window, ev.timeStamp));
      return;
    }
    if(c.classList.contains('nmenu')){ if(w&&w.esqSheet&&w.esqSheet.menu)w.esqSheet.menu(); return; }
    tab=cellTab(c);
    if(TABS.indexOf(tab)<0||inflight)return;
    run(function(){ return switchTab(tab); }, timed('stage-tab', clockOf(window, ev.timeStamp)));
  }
  /* 조수 단추(판 3 정한 것 4) — 껍데기 하단 줄 옆 `a.secbtn`. 누르면 맨 칸 문서의 `.secbtn` 을 누른다(칸 문서의 `secretary.js` 가 고르기
     시트·조수 화면·돌아가기를 가른다 — 「검색」·「메뉴」와 같은 꼴). 맨 칸에 겹침이 열려 있어도 먼저 닫지 않는다(끈 폰과 같다 — 겹침
     판정 openLayer 는 이력 칸 채우기 tapped 만 본다). 누름은 detail 1 의 click 이라 손가락 누름처럼 간다(`click()` 의 detail 0 은
     secretary.js 가 자판 누름으로 읽어 첫 줄에 초점을 둔다). 맨 칸이 아직 안 실렸으면 `/secretary` 를 지금 탭에 쌓는다 */
  function onSecClick(ev){
    var a=ev.target&&ev.target.closest?ev.target.closest('a.secbtn'):null, top, w;
    if(!a||a!==secEl||ev.button>0||ev.ctrlKey||ev.metaKey||ev.shiftKey||ev.altKey)return;
    ev.preventDefault();
    top=topOf(cur);
    w=win(top);
    secGo(secEl.getAttribute('data-slot'), top, w, clockOf(window, ev.timeStamp));
  }
  /* 끝 단추의 것을 연다 — picked 는 고르개에서 골랐나(이미 보고 있으면 닫거나 물러나지 않는다, 이슈 #20564 판단 11) */
  function secGo(k, top, w, t0, picked){
    var b=null;
    if(k!=='secretary'){ listGo(k, w, t0, picked); return; }
    try{ b=w&&w.__wdStageLanded&&!top.loading?w.document.querySelector('.secbtn[data-sec]'):null; }catch(x){ b=null; }
    if(b&&picked&&secSeen(b))return;
    if(b)b.dispatchEvent(new w.MouseEvent('click', {bubbles:true, cancelable:true, view:w, detail:1}));
    else if(!inflight)run(function(){ return push(/*app*/'/secretary'); }, timed('stage-open', t0));
    setTimeout(secSync, 300);
  }
  /* 고르개에서 고른 것을 연다(web/phoneslot.js `choose`) */
  S.slot=function(k){
    var top=topOf(cur);
    if(inflight){ queue.then(function(){ S.slot(k); }); return; }
    secGo(k, top, win(top), clockOf(window), true);
  };
  /* 조수를 보고 있나 — 창이 열렸거나(눌린 꼴) 조수 화면이다(web/secretary.js `paint` 가 칠한다) */
  function secSeen(b){ return b.classList.contains('on')||b.getAttribute('aria-pressed')==='true'; }
  function secWin(w){ try{ return !!(w&&w.wdSecWin&&w.wdSecWin.isOpen()); }catch(x){ return false; } }
  /* 끝 단추에 대화나 지원을 두었을 때의 누름(이슈 #20544 판단 5·6·14, #20564 판단 13, 판정은 web/phoneslot.js `pure.press`) — 목록(`/talk`·`/field`)을
     지금 탭에 쌓고, 이미 목록이면 그 칸을 걷어 있던 화면으로 간다. 이 탭 더미 아래에 목록이 있으면(대화 하나, 지원 목록에서 연 창과 그 안) 새로 쌓지
     않고 거기까지 걷는다. 맨 칸에 조수 창이 열려 있으면 그것부터 닫는다. 목록에 선 때(`listAt`)로 둘째 누름을 거른다 */
  var LISTS={chat:/*app*/'/talk', field:/*app*/'/field'}, listAt=0;
  function placeOf(k, e){ return e?window.wdSlotPure.where(pathOnly(e.url), k):''; }
  function listGo(k, w, t0, picked){
    var s=st(), at=placeOf(k, topOf(cur)), d, i;
    if(inflight)return;
    d=window.wdSlotPure.press(at, secWin(w), Date.now()-listAt, picked);
    function go(){
      if(inflight||!d.go)return;
      if(d.go==='back'){
        if(s.length>1||prevTab()!==null)run(function(){ return back('btn').then(sync); }, timed('stage-back', t0));
        else run(function(){ return switchTab(TABS[0]); }, timed('stage-tab', t0));
        return;
      }
      listAt=Date.now();
      for(i=s.length-2;i>=0;i--)if(placeOf(k, s[i])==='list'){
        run(function(){ return popTo(cur, i, 'btn').then(function(){ if(atEnd())guard=true; return sync(); }); }, timed('stage-back', t0));
        return;
      }
      run(function(){ return push(LISTS[k]); }, timed('stage-open', t0));
    }
    if(d.close){
      try{ w.wdSecWin.close('click'); }catch(x){}
      setTimeout(function(){ secSync(); go(); }, d.go?120:0);      /* 시트가 민 기록 칸이 걷힌 뒤에 쌓는다 */
      return;
    }
    go();
  }
  function talkBack(){
    var s=st(), e=s[s.length-2], h=e&&e.head;
    return h&&h.t||(e?'이전 화면':'');
  }
  /* 조수 단추 표지 베끼기 — 맨 칸 `.secbtn` 의 `.dot`·`.cnt`·`.sx` 의 hidden 과 `.cnt` 글, 켜진 꼴과 읽는 이름. 맨 칸이 아직 안 실렸으면 그대로 둔다(조수 상태는
     칸마다 같아 앞 값이 맞다). 칸이 드러날 때(turnAll)·변경 받기(hear) 뒤·누름 뒤 300ms, 그리고 맨 칸 문서가 조수 상태를 새로 칠할 때
     (`wdSec.on`, landed 가 단다)·조수 창을 여닫을 때(`wd:secwin`) */
  function secRead(w){
    var b=w.document.querySelector('.secbtn[data-sec]'), d, c, x;
    if(!b)return null;
    d=b.querySelector('.dot'); c=b.querySelector('.cnt'); x=b.querySelector('.sx');
    return {dot:!!d&&!d.hidden, cnt:c&&!c.hidden?c.textContent||'':'', sx:!!x&&!x.hidden};
  }
  function secSync(){
    var top, w, v, d, c, x, b;
    if(!secEl)return;
    top=topOf(cur);
    w=win(top);
    try{
      if(!w||!w.__wdStageLanded||top.loading)return;
      if(window.wdSlot)window.wdSlot.mirror(w, pathOnly(top.url), talkBack());      /* 자리 종류와 세 표지(이슈 #20544·#20564) */
      if(secEl.getAttribute('data-slot')!=='secretary')return;
      v=P.secCopy(secRead(w)); b=w.document.querySelector('.secbtn[data-sec]');
    }catch(e){ return; }
    d=secEl.querySelector('.dot'); c=secEl.querySelector('.cnt'); x=secEl.querySelector('.sx');
    if(d)d.hidden=!v.dot;
    if(c){ c.hidden=!v.cnt; c.textContent=v.cnt; }
    if(x)x.hidden=!v.sx;
    if(!b)return;
    secEl.classList.toggle('on', b.classList.contains('on'));
    secEl.querySelector('.msr').classList.toggle('msr--fill', b.getAttribute('aria-pressed')==='true');
    ['aria-pressed', 'aria-label'].forEach(function(k){ secEl.setAttribute(k, b.getAttribute(k)||''); });
  }
  /* 자판(판 3 정한 것 6) — 껍데기 높이를 가장 큰 높이(폭이 바뀌면 새로)와 견주어 `body.sg-kbd`(하단 줄 감춤, 칸 자리 바닥 0)를 달고 뗀다.
     껍데기 `resize` 마다, 그리고 칸 문서가 `wdStage.kbd()` 로 물을 때 지금 높이로 다시 잰다(칸의 resize 가 껍데기 것보다 먼저 와도 맞는
     답). 표지를 달고 떼면 칸 iframe 높이가 바뀌어 맨 칸에 resize 가 자연히 가므로 칸에 따로 알리지 않는다 */
  var kbdSt=null;
  function kbdSync(){
    var h=window.innerHeight||0, open, wid, w;
    if(!body||!h)return false;
    wid=kbdSt&&kbdSt.w;
    kbdSt=P.kbdMax(kbdSt, window.innerWidth||0, h);
    open=P.kbdOpen(h, kbdSt.max);
    if(body.classList.contains('sg-kbd')!==open){
      body.classList.toggle('sg-kbd', open);
      /* 자판이 내려갔다(폭이 같을 때만 — 화면 돌리기는 아니다) — 맨 칸의 찾기를 끝낸다(이슈 #20619) */
      if(!open&&wid===kbdSt.w){ w=win(topOf(cur)); if(w&&w.wdFind)w.wdFind.done(); }
    }
    return open;
  }
  kbdOf=kbdSync;
  /* 하단 「검색」 칸의 꼴(이슈 #20619) — 맨 칸의 커서가 찾기 칸에 있는지로 칠한다. 칸 문서는 `wdStage.find()` 로 알린다 */
  function findPaint(){
    var w=win(topOf(cur));
    if(window.wdFind)window.wdFind.paint(w&&w.wdFind?w.wdFind.state():null);
  }
  window.wdStage.find=findPaint;
  /* 맨 칸에 여기서 묻기 판이 서 있나 → `body.sg-here`(하단 줄 감춤, 꼴은 자판과 같다). 자판 표지와 따로라 어느 쪽을 떼도 다른 쪽은 남는다.
     `foot-off` 는 화면의 제 줄이 하단 줄 자리를 잠시 빌리는 표지다(「아이디어」의 고른 것 줄, 이슈 #20744).
     부르는 때 — 판을 여닫음(`wdStage.here`)·맨 칸이 바뀜(drawHead)·칸이 새 문서를 싣기 시작함(watch·adopt)·못 불러옴(fail) */
  function hereSync(){
    var t=topOf(cur), w=win(t), open=false, foc=false, h;
    if(!body)return;
    try{ if(w&&!t.loading&&!t.fail&&!t.dropped){ h=w.document.documentElement.classList; open=h.contains('here-on')||h.contains('foot-off'); foc=h.contains('focus-on'); } }catch(x){}
    if(body.classList.contains('sg-here')!==open)body.classList.toggle('sg-here', open);
    /* 대화 집중 보기(이슈 #20741, web/talkfocus.js) — 껍데기의 줄을 모두 걷는다. 나가기 단추 자리에 「조수」가 돌아오니 빠른 둘째 누름을 먹는다 */
    if(body.classList.contains('sg-focus')!==foc){
      body.classList.toggle('sg-focus', foc);
      eatTill=Date.now()+((feel()&&feel().K&&feel().K.again)||600);
    }
  }
  hereOf=hereSync;
  /* 머리 면 줄 누름 — 맨 칸에서 난 이동처럼 route() 로(같은 이슈 형제 면은 칸 안 replace). t0 은 재는 줄의 누름 시각 */
  function navFrom(e, href, t0){
    var app=P.canon(href)+P.hashOf(href), r=P.route({url:e.url}, {url:app}, 'push', info);
    if(r.act==='land')r={act:'replace'};
    if(r.act==='out'){ window.open(base()+app, '_blank', 'noopener'); return; }
    take(e, r, app, t0);
  }
  function bind(){
    document.addEventListener('click', eatClick, true);
    document.addEventListener('pointerdown', function(ev){ if(navEl&&navEl.contains(ev.target))navBusy=Date.now()+3000; }, true);
    ['pointerup', 'touchend'].forEach(function(t){ document.addEventListener(t, function(){ if(navBusy)navBusy=Date.now()+100; }, true); });
    document.addEventListener('click', function(ev){ tapped(); onNavClick(ev); onSecClick(ev); }, true);
    /* 가장자리 끌기 — 칸 자리의 껍데기 원소(느림·못 불러옴 상자) 위에서 시작한 것. 칸 문서 위의 것은 칸 창 듣개(hook)가 받는다 */
    slotsEl.addEventListener('pointerdown', function(ev){ dragDown(ev, slotOfEl(ev.target)); }, true);
    document.addEventListener('pointermove', dragMove, true);
    document.addEventListener('pointerup', dragEnd, true);
    document.addEventListener('pointercancel', dragEnd, true);
    /* 알림(판단 45) — 워커의 wd-over 에 답하고, 앞에 올 때마다 wd-seen */
    try{ if(navigator.serviceWorker)navigator.serviceWorker.addEventListener('message', onMessage); }catch(x){}
    window.addEventListener('focus', seen);
    window.addEventListener('pageshow', seen);
    document.addEventListener('visibilitychange', seen);
    /* 변경 긴 대기(작업 8) — 보이고 포커스가 있을 때만 잇는다(칸 창의 focus·blur 는 hook 이 단다) */
    window.addEventListener('focus', plug);
    window.addEventListener('blur', plug);
    document.addEventListener('visibilitychange', plug);
    document.addEventListener('visibilitychange', noteLive);
    document.addEventListener('visibilitychange', leaveStale);
    window.addEventListener('pagehide', function(){ save(true); });
    backEl.addEventListener('click', function(ev){
      ev.preventDefault();
      if(!inflight&&st().length>1)stepOff(ev.timeStamp);
    });
    /* 머리 ⋮ → 맨 칸 메뉴, 제목 → 맨 칸 본문 팝업(#20420 ③④) — 칸 창 API 를 부른다(메뉴·팝업은 칸 문서 안에 선다) */
    if(moreEl)moreEl.addEventListener('click', function(ev){
      ev.preventDefault();
      if(!inflight)callSlot(win(topOf(cur)), 'wdTalkMore', 'toggle');
    });
    function titleGo(ev){
      var t=topOf(cur);
      if(inflight||!(t&&t.head&&t.head.body))return;
      ev.preventDefault();
      callSlot(win(t), 'wdTalkBody', 'open');
    }
    titleEl.addEventListener('click', titleGo);
    titleEl.addEventListener('keydown', function(ev){ if(ev.key==='Enter'||ev.key===' ')titleGo(ev); });
    facesEl.addEventListener('click', function(ev){
      var a=ev.target&&ev.target.closest?ev.target.closest('a[href]'):null;
      if(!a)return;
      ev.preventDefault();
      if(a.hasAttribute('aria-current')||inflight)return;
      navFrom(topOf(cur), a.getAttribute('href'));
    });
    facesEl.addEventListener('scroll', facesMark, {passive:true});
    ['wheel', 'touchstart', 'pointerdown'].forEach(function(t){ facesEl.addEventListener(t, function(){ facesHeld=true; }, {passive:true}); });
    if(window.ResizeObserver)facesRO=new ResizeObserver(facesFit);
    if(stepEl)stepEl.addEventListener('click', function(ev){
      var b=ev.target&&ev.target.closest?ev.target.closest('[data-step]'):null;
      if(b&&!inflight)callSlot(win(topOf(cur)), 'wdIssueWin', b.getAttribute('data-step'));
    });
    window.addEventListener('popstate', onPop);
    window.addEventListener('resize', kbdSync);
    kbdSync();
    hands(window);
  }

  /* 하단 탭 이름 — 탭 칸의 글(또는 title), 「메뉴」 칸 */
  function readNames(){
    NAMES={};
    if(!navEl)return;
    var cs=navEl.querySelectorAll('a[href]:not([data-swopen])'), i, m=navEl.querySelector('.nmenu');
    for(i=0;i<cs.length;i++)NAMES[cellTab(cs[i])]=label(cs[i]);
    if(m)NAMES.menu=label(m);
  }
  /* 집 탭 — `data-stage-home` 경로가 탭이면 그것, 아니면 그 화면의 탭, 아니면 첫 탭 */
  function homeOf(h){
    var hp=pathOnly(P.canon(h||'')), hi=info(hp);
    return TABS.indexOf(hp)>=0?hp:(TABS.indexOf(hi.tab)>=0?hi.tab:(TABS[0]||P.menuKey(hp)));
  }

  /* ── 시작 ── 켬 판정(`stageOn`)이 거짓이거나 폰이 아니면 지금 칸 주소로 떠난다. `stagehist` 는 이 기기 localStorage 에 적고 주소에서 뗀다.
     이력 칸 번호는 다시 읽기면 history.state 에서, 아니면 0. 더미는 되살리거나 깊은 진입 사슬로(판단 17·44 — 사슬은 서버
     `data-stage-chain` 에 조각 갈래 `entryChain` 을 얹는다. 자신 칸만 바로 싣고, 바로 위 부모는 자신의 첫 그림 뒤, 나머지 조상은 주소만 든
     쉬는 칸. 이력 칸은 sync — tap 갈래면 첫 누름에서 채운다) */
  function start(){
    if(started)return;
    body=document.body;
    if(!body||!body.classList.contains('stage-shell'))return;
    if(document.wasDiscarded){                          /* 폰이 메모리 때문에 앱을 버렸다 되살림(판 3 정한 것 9) — 아래 cap() 이 값을 덮기 전에 읽는다 */
      var was=null;
      try{ was=sessionStorage.getItem(S.LIVE_KEY); }catch(x){}
      S.tellLost(was);
    }
    var target=P.canon(body.getAttribute('data-stage-target')||location.href), hash=location.hash||'', hm, map={}, hs, saved=null, chain=[], top;
    if(!cookieOn()||!phoneNow()){ location.replace(base()+target+hash); return; }
    started=true;
    hm=/[?&]stagehist=(tap|eager)(?:&|$)/.exec(location.search);
    if(hm)try{ localStorage.setItem(HIST_KEY, hm[1]); }catch(x){}
    try{ mode=P.histMode(localStorage.getItem(HIST_KEY)); }catch(x){ mode=T.hist; }
    try{ map=JSON.parse(body.getAttribute('data-stage-map')||'{}')||{}; }catch(x){ map={}; }
    info=P.mapInfo(map); RAW=map.raw||[];
    TABS=(map.tabs||[]).slice();
    FOLDED=body.getAttribute('data-folded')==='1';
    slotsEl=document.getElementById('sg-slots');
    headEl=document.getElementById('sg-head');
    backEl=headEl.querySelector('.sg-back');
    blEl=backEl.querySelector('.sg-bl');
    titleEl=headEl.querySelector('.sg-t');
    subEl=headEl.querySelector('.sg-s');
    moreEl=headEl.querySelector('.sg-more');
    facesEl=body.querySelector('nav.sg-faces');
    stepEl=document.getElementById('sg-step');
    navEl=body.querySelector('body>nav:not(.sg-faces)');
    secEl=body.querySelector('body>a.secbtn');
    noteEl=document.getElementById('sg-note');
    sumEl=document.getElementById('sg-sum');
    if(noteEl)noteEl.style.setProperty('--sg-note-fade', T.noteFade+'ms');   /* 알림 줄 움직임 길이도 T 에서 */
    edgeEl=document.getElementById('sg-edge');
    MENU_VER=body.getAttribute('data-menu-ver')||'';
    fseq=body.getAttribute('data-fresh-seq')||'';
    fboot=body.getAttribute('data-fresh-boot')||'';
    ffloor=+fseq||0;
    readNames();
    HOME=homeOf(body.getAttribute('data-stage-home'));
    hs=history.state;
    hist=hs&&typeof hs.wdStage==='number'?hs.wdStage:0;
    try{ saved=JSON.parse(sessionStorage.getItem(SAVE_KEY)||'null'); }catch(x){ saved=null; }
    saved=P.revive(saved, target);
    if(saved){
      restore(saved);
      lost=P.orphans(saved.marks, hs&&hs.wdStage);
      lost.forEach(function(m){ seq=Math.max(seq, m.q); });
    }else{
      try{ chain=JSON.parse(body.getAttribute('data-stage-chain')||'[]')||[]; }catch(x){ chain=[]; }
      var low=chain[chain.length-2];
      chain=P.entryChain(chain.length?chain:[pathOnly(target)], hash);
      cur=P.entryTab(chain, TABS);
      stacks={};
      stacks[cur]=entries(chain, target+hash, blEl&&low===chain[chain.length-2]?blEl.textContent:'');      /* 서버가 적은 아래 단계 이름 — 조각이 아래를 바꿨으면 안 맞는다 */
    }
    try{ history.replaceState({wdStage:hist}, '', addr()); }catch(x){}
    if(lent())floor=P.need(st().length, under(), false)-hist;
    top=topOf(cur);
    ensure(top, st().length-1);
    on(top.el);
    if(!saved)parentAfter(cur);
    bind();
    shown();
    sync();
    plug();
  }

  /* 설정 「폰」 끄기 — 쿠키는 설정 화면이 이미 `0` 으로 썼다. 지금 맨 칸 주소로 떠난다 */
  S.power=function(on){
    if(on||!started)return;
    var t=topOf(cur);
    location.replace(base()+(t?t.url+(t.hash||''):/*app*/'/'));
  };
  /* 하네스 몫(시제품 __stage.st() 와 같은 꼴) */
  S.state=function(){
    var out={}, k, t=topOf(cur), w=win(t);
    for(k in stacks)if(own.call(stacks, k))out[k]=stacks[k]?stacks[k].map(function(e){ return e.name||e.url; }):null;
    var live=0, resting=0;
    each(function(e){ if(e.frame)live++; else if(e.rest)resting++; });
    return {cur:cur, order:order.slice(), hist:hist, need:needNow(), overlay:!!(w&&openLayer(w)||heldTop()), guard:guard, stacks:out, next:nextBack(), built:built, live:live, rest:resting,
            box:t&&t.box?t.box.getAttribute('data-kind'):null, drag:!!(drag&&drag.on), menuVer:MENU_VER};
  };
  /* 하네스 몫(작업 8) — 칸마다 자리·껍데기 표지·칸 문서가 답하는 document.hidden·「바뀜」·본 번호·다시 세우기 표지(how, 판 3) */
  S.panes=function(){
    var out=[];
    each(function(e, k, i){
      var w=win(e), h=null;
      try{ h=w?!!w.document.hidden:null; }catch(x){ h=null; }
      out.push({tab:k, i:i, url:e.url, live:!!e.frame, dark:e.dk, hidden:h, news:!!e.news, seq:e.seq, how:e.how, marks:e.marks.length});
    });
    return out;
  };
  /* 하네스 몫(판 3 작업 5) — 변경 긴 대기의 답 하나를 들은 것처럼(기동 바뀜 흉내) */
  S.hear=function(j){ hear(j); };
  /* 하네스 몫 — 워커의 wd-over 와 같은 길(답은 true/false). `linked` 면 링크를 누른 것처럼 연다(통화, web/callbar.js `open`) */
  S.over=function(url, linked){ return over(String(url||''), linked); };
  /* 관제소 앱이 통화 중에 폰의 뒤로를 받을 때마다 먼저 묻는다(이슈 #20871, web/callbar.js) — 통화 중에 누른 알림의 단계는 누름이 없어 기록 칸이 모자란다. 그러면 여기서
     한 단계 물러서고 참이다. 칸이 다 있으면 거짓이고 앱이 기록을 거스른다. 움직이는 중의 뒤로는 ‹ 처럼 버린다 */
  S.stepBack=function(){
    if(!started||!inflight&&!P.owes(hist, needNow(), atEnd()))return false;
    if(!inflight)stepOff();
    return true;
  };
  /* 창 없는 칸의 주소 갈기(`relayRest`) — 바뀐 칸이 있으면 더미를 적는다(다시 읽어도 새 주소로 깬다). web/stagescope.js 가 사외 길에서 부른다 */
  S.restUrls=function(fn){ var n=P.relayRest(stacks, fn); if(n)save(); return n; };
  S.idle=function(){ return inflight===0&&!parting&&!TR.busy(); };
  /* 하네스 몫 움직임(R10) — popTo(탭, n): 그 탭 더미를 n 번째 칸까지 뒤로 걷기 전환으로 걷는다. 다른 탭이면 움직임 없이 걷고, 걷힌 칸이
     합쳐진 기록에 남긴 칸 몫(그 뒤 쌓인 껍데기 칸 아래에 묻혔을 수 있다)은 bury 가 lost 로 옮겨 sync 의 rewind 가 센다
     (tests/test_stage_js.py `test_rewind_after_hidden_tab_pop_keeps_shell_count_with_real_history`) */
  S.popTo=function(tab, n, how){ return run(function(){ return popTo(tab, n, how||'btn').then(sync); }); };

  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded', start);
  else start();
})();
