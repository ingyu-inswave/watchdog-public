/* 단계 뒤로 단추(이슈 #20200 판 1) — 폰 머리 맨 앞 `a.stg-back`(ui.stage_back_html)과 대화 면 「‹」(`a.tk-back`, sessionchat.js 가
   누름을 넘긴다)이 같은 동작을 쓴다. 셸 번들(`SHELL_JS_PARTS`)에서 `FRESH_JS` 바로 앞 조각이다.
   들어온 길로 가른다(go) — 알림 판 안이면 판을 닫고(parent.esqNoteOver.shut), 같은 출처 앞 화면이 있으면(S.ref — 아래 「들어온 곳」)
   history.back() — 보던 목록 자리 그대로, 바로 들어왔으면(알림·주소 입력) 링크(부모)로 location.replace —
   설치 앱에서 history.back() 은 앱을 닫는다.
   이름(판단 46) — 실릴 때 이 화면 이름(`[data-stage]` 의 data-stage-name, 없으면 문서 제목)을 sessionStorage wd.stage.names 에
   접두 뗀 주소 열쇠로 적는다(50개까지). 앞 화면이 있으면 단추 이름을 그 화면이 적어 둔 이름으로, 바로 들어온 `#dec…`·`#d<번호>`
   이슈 문서면 주소·이름을 결정으로 바꾼다(HASH_PARENT, 판단 34). 이름은 `.stg-bl` 글과 aria-label·title 「뒤로 — <이름>」.
   들어온 곳 — 실릴 때 이 화면의 들어온 곳을 S.ref(같은 출처 앞 화면의 앱 주소, 바로 들어왔으면 '')·S.hash(들어올 때의 조각)로 연다.
   면 넘기기 — 폰의 정보↔대화 면 넘기기는 location.replace 라(web/swipe.js faceGo, 대화로 넘기는 talkview.INFO_GO_JS) 넘긴 면의
   referrer 는 형제 면인데 history.back() 은 넘기기 전 면의 앞 화면으로 간다. 그래서 replace 하는 쪽이 옮기기 직전 제 들어온 곳을
   sessionStorage wd.stage.swap({to, ref, hash})에 넘기고(S.swap), 받은 면이 쓰고 지운다(cameVia). swap 없이 형제 면에서 왔으면 면 칩·
   「대화로」 같은 push 라 그 형제 면이 앞 화면이다. 판 1 의 history.length 셈(wd.stage.came)은 앞으로 칸까지 세어 push 뒤 넘기기·되살린
   면·뒤로 뒤 push 에서 이름이 한 칸 어긋났다 — 걷었다(이슈 #20200 판 2).
   다시 실린 면 — 새로 고침이나 뒤로 가기로 같은 기록 칸이 다시 실리면 referrer 는 형제 면 그대로인데 swap 은 이미 지워졌다. 그래서 면마다 정한
   들어온 곳을 sessionStorage wd.stage.via 에 기록 칸 열쇠(Navigation API `currentEntry.key` — 새로 고침·replace 에 그대로다)로 적어 두고
   (keep), 같은 칸에 같은 면이 다시 실리면 그것을 쓴다(이슈 #20722). 그 API 가 없는 브라우저는 경로를 열쇠로 적고 새로 고침일 때만 읽는다.
   `history.state` 는 여러 조각이 null 로 덮어(web/idhead.js `clean`) 표시를 둘 수 없다.
   DOM 없는 판정은 S.pure — tests/test_stageback_js.py 가 node 로 `window` 하나만 두고 싣는다. 그래서 순수 부분은 전역을 안 보고,
   DOM·history·sessionStorage 는 처리기와 실릴 때 함수 안에서만 만진다(`window.WD_BASE` 는 부를 때 읽는다). */
(function(){
  var S=window.wdStage=window.wdStage||{};
  var KEY='wd.stage.names', SWAP='wd.stage.swap', VIA='wd.stage.via', CAP=50;
  /* 들어온 조각 → 부모 — 결정 목록에서 연 이슈 정보·대화(판단 34) */
  var HASH_PARENT=[{path:/^\/issues\/\d+(\/talk)?$/, hash:[/^#dec/, /^#d\d+$/], to:/*app*/'/decisions', name:'결정'}];   /* 접두 없는 앱 경로 — 링크로 쓸 때 WD_BASE 를 붙인다 */
  var own=Object.prototype.hasOwnProperty;

  /* ── 순수 판정 ── */
  /* 앱 주소로 — 출처와 접두(경로 마디로만)를 떼고 조각을 버린다. 질의는 남긴다. 다른 출처면 '' */
  function rel(url, origin, base){
    var u=String(url==null?'':url);
    var m=/^[a-z][a-z0-9+.\-]*:\/\/[^\/?#]{0,}/i.exec(u);   /* `{0,}` — 별표 뒤 빗금은 CSS 주석 짝 그물(test_css_hygiene)이 닫는 표로 읽는다 */
    if(m){ if(m[0].toLowerCase()!==String(origin||'').toLowerCase())return ''; u=u.slice(m[0].length); }
    u=u.split('#')[0];
    if(base&&u.indexOf(base)===0&&(u.length===base.length||'/?'.indexOf(u.charAt(base.length))>=0))u=u.slice(base.length);
    if(!u||u.charAt(0)==='?')u='/'+u;
    return u;
  }
  /* 경로(접두 뗀 앱 경로)와 조각 → [부모 주소, 이름] 또는 null */
  function hashParent(path, hash){
    var p=String(path||'').split('?')[0], h=String(hash||''), i, j;
    for(i=0;i<HASH_PARENT.length;i++){
      var r=HASH_PARENT[i];
      if(!r.path.test(p))continue;
      for(j=0;j<r.hash.length;j++)if(r.hash[j].test(h))return [r.to, r.name];
    }
    return null;
  }
  /* 이름 표에 하나 더한 새 표 — 넣은 차례를 지키고(같은 열쇠는 맨 뒤로) cap 을 넘으면 가장 옛것부터 버린다 */
  function remember(map, key, name, cap){
    var ks=[], out={}, k, i;
    for(k in map)if(own.call(map,k)&&k!==key)ks.push(k);
    ks.push(key);
    for(i=Math.max(0, ks.length-(cap||CAP));i<ks.length;i++)out[ks[i]]=ks[i]===key?name:map[ks[i]];
    return out;
  }
  function nameFor(map, refKey, fallback){
    var v=map&&own.call(map,refKey)?map[refKey]:'';
    return v||fallback||'';
  }
  /* 이슈 면 묶음 열쇠 — 정보 면 `/issues/<번호>`·대화 면 `/issues/<번호>/talk` 는 `/issues/<번호>`, 그 밖은 '' */
  function group(path){
    var m=/^\/issues\/(\d+)(\/talk)?$/.exec(String(path||'').split(/[?#]/)[0]);
    return m?/*app*/'/issues/'+m[1]:'';
  }
  /* 같은 이슈의 다른 면인가(면 넘기기로 온 referrer) */
  function sibling(path, refPath){
    var a=String(path||'').split(/[?#]/)[0], b=String(refPath||'').split(/[?#]/)[0], g=group(a);
    return !!g&&g===group(b)&&a!==b;
  }
  /* 이 문서의 들어온 곳 {ref, hash} — path 는 이 문서의 앱 경로, refApp 은 같은 출처 referrer 의 앱 주소(없으면 ''), swap 은
     wd.stage.swap 의 기록({to, ref, hash}) 또는 null, hlen 은 history.length, hash 는 이 문서의 조각.
     형제 면에서 왔고 swap.to 가 이 주소면 넘기기(replace)라 넘긴 면의 들어온 곳, 형제 면인데 그 swap 이 없으면 앞 화면이 있을 때
     push(history.back 은 그 형제 면), 그 밖은 referrer(앞 화면이 있을 때만 — 기록이 한 칸이면 바로 들어옴)와 제 조각.
     kept 는 이 기록 칸에 앞서 실린 문서가 적어 둔 {path, ref, hash} 또는 없음 — 같은 면이면 다시 실린 것이라 그대로 쓴다(갓 넘겨 온 swap 이 먼저다) */
  function cameVia(path, refApp, swap, hlen, hash, kept){
    var p=String(path||'').split(/[?#]/)[0], r=String(refApp||'');
    if(sibling(p, r)&&swap&&typeof swap==='object'&&swap.to===p)return {ref:String(swap.ref||''), hash:String(swap.hash||'')};
    if(kept&&typeof kept==='object'&&kept.path===p)return {ref:String(kept.ref||''), hash:String(kept.hash||'')};
    return {ref:hlen>1?r:'', hash:String(hash||'')};
  }
  /* 이슈 면의 정해진 이름(`stages.of` 의 name 과 같다) — 이름 표에 없는 형제 면(다른 탭에서 연 면 등)의 기본 이름. 그 밖은 '' */
  function faceLabel(path){
    var m=/^\/issues\/(\d+)(\/talk)?$/.exec(String(path||'').split(/[?#]/)[0]);
    return m?'#'+m[1]+(m[2]?' 대화':' 정보'):'';
  }
  S.pure={rel:rel, hashParent:hashParent, remember:remember, nameFor:nameFor, group:group, sibling:sibling, cameVia:cameVia,
          faceLabel:faceLabel};

  /* ── 창 연결 ── */
  function base(){ return window.WD_BASE||''; }
  function origin(){ var l=window.location; return (l&&l.origin)||''; }
  /* 같은 출처 referrer 의 앱 주소 — 없거나 다른 출처면 '' */
  function refApp(){
    var d=window.document, r=(d&&d.referrer)||'';
    return r?rel(r, origin(), base()):'';
  }
  /* 같은 출처 앞 화면의 앱 주소 — 기록이 한 칸뿐이면(바로 들어옴) '' */
  function cameFrom(){
    var h=window.history;
    return h&&h.length>1?refApp():'';
  }
  function readMap(k){
    try{ return JSON.parse(window.sessionStorage.getItem(k)||'{}')||{}; }catch(x){ return {}; }
  }
  function writeMap(k, m){
    try{ window.sessionStorage.setItem(k, JSON.stringify(m)); }catch(x){}
  }
  /* 면을 replace 로 옮기기 직전 — 갈 곳(접두·질의·조각 뗀 앱 경로)과 이 면의 들어온 곳을 넘긴다(web/swipe.js faceGo 가 부른다) */
  function swap(href){
    var to=rel(href, origin(), base()).split('?')[0];
    if(to)writeMap(SWAP, {to:to, ref:S.ref||'', hash:S.hash||''});
  }
  S.swap=swap;
  /* 지금 기록 칸의 열쇠 — Navigation API 가 없으면 '' */
  function slotKey(){
    try{ return window.navigation.currentEntry.key||''; }catch(x){ return ''; }
  }
  function reloaded(){
    try{ return window.performance.getEntriesByType('navigation')[0].type==='reload'; }catch(x){ return false; }
  }
  /* 이 칸에 적어 둔 들어온 곳 — 경로 열쇠(API 없음)는 다른 칸의 같은 면일 수 있어 새로 고침일 때만 읽는다 */
  function keptVia(path){
    var k=slotKey(), m=readMap(VIA);
    if(!k&&!reloaded())return null;
    k=k||path;
    return own.call(m,k)?m[k]:null;
  }
  /* 이 면의 들어온 곳을 지금 기록 칸에 적는다 — 실릴 때와 떠날 때(그 사이 시트나 조각이 새 칸을 쌓았을 수 있다). 이슈 두 면만이다 */
  function keep(path){
    if(group(path))writeMap(VIA, remember(readMap(VIA), slotKey()||path, {path:path, ref:S.ref, hash:S.hash}, CAP));
  }
  /* 알림 판(web/noteover.js) — 이 문서를 든 판의 손잡이. 판 안이 아니면 null */
  function noteOver(){
    var w=window;
    try{ return (w.parent&&w.parent!==w&&w.parent.esqNoteOver)||null; }catch(x){ return null; }   /* 다른 출처 부모는 읽기가 던진다 */
  }
  /* 이 문서가 알림 판 안인가(닫지 않고 잰다) — 판 안의 Esc 는 판이 닫는다(대화 면 web/sessionchat.js 의 Esc 가 비킨다, 이슈 #20252 판 4) */
  S.inOver=function(){ var n=noteOver(); return !!(n&&n.has&&n.has(window)); };
  /* 알림 판 안이면 판을 닫는다 — 닫았으면 true. 「‹」(go)와 대화 면 ←(keys.js `talkBack`, 이슈 #20252 판 4)가 같이 쓴다 */
  function shutOver(){ var n=noteOver(); return !!(n&&n.shut(window)); }
  S.shut=shutOver;
  function go(e, el){
    if(e&&e.preventDefault)e.preventDefault();
    var w=window;
    if(shutOver())return;
    /* 단추가 말한 곳(S.ref)으로 간다 — 면을 넘긴 문서의 referrer 는 형제 면이라, 바로 들어와 넘긴 면에서 그것으로 가르면 갈 곳 없는 back() 이 된다(이슈 #20722) */
    if(typeof S.ref==='string'?S.ref:cameFrom()){ w.history.back(); return; }
    if(el&&el.href)w.location.replace(el.href);
  }
  S.go=go;

  function paint(a, name){
    var bl=a.querySelector('.stg-bl');
    if(bl)bl.textContent=name;
    a.setAttribute('aria-label','뒤로 — '+name);
    a.setAttribute('title','뒤로 — '+name);
  }
  function load(){
    var d=window.document;
    if(!d||!d.querySelector)return;
    var here=rel(window.location.href, origin(), base()), path=here.split('?')[0], me=d.querySelector('[data-stage]'), map=readMap(KEY);
    var sw=null, h=window.history, via;
    try{ sw=JSON.parse(window.sessionStorage.getItem(SWAP)||'null'); }catch(x){ sw=null; }
    via=cameVia(path, refApp(), sw, (h&&h.length)||0, (window.location&&window.location.hash)||'', keptVia(path));
    S.ref=via.ref; S.hash=via.hash;
    keep(path);
    if(window.addEventListener)window.addEventListener('pagehide', function(){ keep(path); });
    if(sw&&sw.to===path){ try{ window.sessionStorage.removeItem(SWAP); }catch(x){} }   /* 이 문서 몫의 swap 은 쓰고 지운다 */
    var mine=me?(me.getAttribute('data-stage-name')||d.title||''):'';
    if(mine&&here){ map=remember(map, here, mine, CAP); writeMap(KEY, map); }
    var backs=d.querySelectorAll('[data-stage-back]');
    if(!backs.length)return;
    var sb=d.querySelector('a.stg-back .stg-bl'), fb=sb?sb.textContent:'';   /* 서버가 그린 부모 이름 */
    var name=fb, to='', hp, i;
    /* 이름 차례 — 앞 화면이 적어 둔 이름 → 바로 들어온 결정 조각(부모 주소도 결정으로) → 서버 값 */
    if(S.ref)name=nameFor(map, S.ref, faceLabel(S.ref)||fb);
    else{
      hp=hashParent(path, S.hash);
      if(hp){ name=hp[1]; to=hp[0]; }
    }
    for(i=0;i<backs.length;i++){
      if(to)backs[i].setAttribute('href', base()+to);
      if(name)paint(backs[i], name);
    }
  }
  load();

  if(window.document&&window.document.addEventListener)window.document.addEventListener('click', function(e){
    if(e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    var a=e.target&&e.target.closest?e.target.closest('a.stg-back'):null;
    if(a)go(e, a);
  });
})();
