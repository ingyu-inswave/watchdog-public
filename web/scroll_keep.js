/* 펼침 기억(이슈 #2309) — `data-keep-tab="<이름>"` 을 단 접이(`details`)나 체크 칸을 사람이 펴고 접으면 그 탭이 사는 동안 경로별로
   기억하고, 다시 실릴 때 그대로 맞춘다. 자동 갱신과 다시 열기가 펼친 것을 도로 접지 않게. 기억이 없으면 서버가 그린 대로다.
   `[data-foldmem]` 안의 접이는 이 기기에 기억한다(web/foldall.js, 이슈 #20681) — 여기서는 적지도 맞추지도 않는다.
   아래 `data-keep` 은 폼 제출 한 번을 건너는 다른 길이다. 이 조각이 앞에 서야 펼친 높이에 맞춰 스크롤이 돌아간다. */
(function(){
  var K='wd.keeptab',MAX=40;
  function read(){
    var v=null;
    try{v=JSON.parse(sessionStorage.getItem(K))}catch(_){}
    return v&&typeof v==='object'?v:{};
  }
  function note(el,on){
    var all=read(),p=location.pathname,one=all[p]||{},ks;
    one[el.getAttribute('data-keep-tab')]=on?1:0;
    delete all[p];all[p]=one;               /* 지웠다 넣어 맨 뒤(가장 최근)로 보낸다 */
    ks=Object.keys(all);
    while(ks.length>MAX)delete all[ks.shift()];
    try{sessionStorage.setItem(K,JSON.stringify(all))}catch(_){}
  }
  function dev(el){return !!(window._foldMem&&el.closest('[data-foldmem]'))}
  document.addEventListener('click',function(e){
    var s=e.target&&e.target.closest?e.target.closest('summary'):null,d=s&&s.parentNode;
    if(!d||!d.matches||!d.matches('details[data-keep-tab]')||dev(d))return;
    if(e.defaultPrevented||e.target.closest('summary a,summary button,summary input,summary label'))return;   /* 접이를 여닫지 않는 누름 */
    note(d,!d.open);         /* 여닫히기 바로 전이다. 미루면(setTimeout) 곧바로 옮겨 간 화면에서 기록을 잃는다 */
  });
  document.addEventListener('change',function(e){
    if(e.target&&e.target.matches&&e.target.matches('input[type=checkbox][data-keep-tab]')&&!dev(e.target))note(e.target,e.target.checked);
  });
  /* root 는 맞출 자리(없으면 문서), old 는 방금 떼어 낸 옛 조각 — 거기서 펴져 있던 접이는 누른 기록이 없어도(찾기가 편 것) 잇는다 */
  function apply(root,old){
    var mem=read()[location.pathname]||{},to=null,was={};
    if(old)old.querySelectorAll('details[data-keep-tab][open]').forEach(function(d){was[d.getAttribute('data-keep-tab')]=1});
    try{to=location.hash.length>1&&document.getElementById(decodeURIComponent(location.hash.slice(1)))}catch(_){}
    (root||document).querySelectorAll('[data-keep-tab]').forEach(function(el){
      if(dev(el))return;
      var k=el.getAttribute('data-keep-tab'),v=was[k]||mem[k];
      if(v==null)return;
      if(el.type==='checkbox')el.checked=!!v;
      else if(v||!to||to===el||!el.contains(to))el.open=!!v;    /* 주소가 가리킨 것을 숨기지 않는다 */
    });
    if(window._foldMem)window._foldMem.apply(root,old);
  }
  window._keepTab=apply;        /* 조각을 통째로 가는 화면(관전 목록)이 갈아 낀 뒤 부른다 */
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){apply()});
  else apply();
})();

(function(){
  var K='esq:sy',pending=null;
  function here(){return location.pathname+location.search}
  /* 편 접이(`details[data-keep]`, #802)도 함께 적는다 — 접힌 목록·기록 안에서 폼을 내면
     다시 그린 화면은 접힌 채라, 편 화면 기준 Y 로 돌아가면 엉뚱한 자리에 선다. */
  document.addEventListener('submit',function(e){
    if(e.defaultPrevented)return;
    var open=Array.prototype.map.call(
      document.querySelectorAll('details[data-keep][open]'),
      function(d){return d.dataset.keep});
    try{sessionStorage.setItem(K,JSON.stringify(
      {p:here(),y:window.scrollY||window.pageYOffset||0,o:open}))}catch(_){}
  },true);
  var reopen=[];
  try{
    var raw=sessionStorage.getItem(K);
    if(raw&&!location.hash){
      sessionStorage.removeItem(K);
      var v=JSON.parse(raw);
      if(v&&v.p===here()&&v.y>0)pending=v.y;
      if(v&&v.p===here()&&v.o)reopen=v.o;
    }else if(raw){sessionStorage.removeItem(K)}
  }catch(_){}
  function apply(){
    reopen.forEach(function(k){
      var d=document.querySelector('details[data-keep="'+String(k).replace(/"/g,'')+'"]');
      if(d)d.open=true;
    });
    if(pending!=null)window.scrollTo(0,pending)}
  if(document.readyState==='loading')
    document.addEventListener('DOMContentLoaded',apply);
  else apply();
  window.addEventListener('load',function(){apply();pending=null});
})();

/* 포커스 복원(이슈 #1077, 계획서 #1055 §3.4) — 제출 새로고침이나 조각 교체 뒤 다음 키가 첫 행부터 다시
   시작하지 않게 한다. 항목 열쇠는 `data-key`(예: issue-1049), 없으면 포커스가 있던 링크의 주소나 접이 머리의 `data-keep-tab` 이름, 묶음 접이 단추의 `data-sf`, 열 탭의 `data-ct` 다.
   제출 직전에 열쇠를 적고(위 스크롤 보존과 같은 자리·같은 경로 조건), 새 DOM 에서 같은 항목에
   포커스를 되돌린다. 조각 교체(frag.js)와 목록 재구성(sessions.js)은 key()/restore() 를 직접 부른다. */
(function(){
  var FK='esq:fk',SELF='.tilegrid > *, [data-nav-item]',
      /* 열쇠를 갖는 것은 목록 항목뿐이다 — 계획 막대도 data-key 를 쓰지만(같은 값 여럿) 항목이 아니다 */
      ITEM='.row[data-key], .sl-item[data-key], [data-nav-item][data-key], .tilegrid > [data-key]';
  function here(){return location.pathname+location.search}
  /* 칸 표시(`wdslot=1`, 데스크톱 앱 창의 칸 문서)를 뗀 주소 — 대화 칸의 ← 가 적은 목록 주소(「‹」 링크)와 칸에 선 목록 주소를 같은 것으로 본다 */
  function bare(u){return String(u||'').replace(/([?&])wdslot=1(&|$)/,function(_m,a,b){return b?a:''})}
  function keyOf(el){
    if(!el||el===document.body||!el.closest)return null;
    var it=el.closest(ITEM);
    if(it){
      /* 항목 안 어디에 있었는지도 적는다 — 행 자체, 행 버튼(role=button, /sessions 의 펼치기 줄), 링크 주소.
         같은 자리로 돌아가야 다음 Enter 의 뜻이 바뀌지 않는다(리뷰 I4a: 펼치기 줄에서 이슈 링크로 옮겨 앉았다) */
      var sub=el===it?'s':el.matches('[role=button]')?'b':el.matches('a[href]')?'h'+el.getAttribute('href'):'';
      return 'k:'+it.getAttribute('data-key')+'\n'+sub;
    }
    var a=el.closest('a[href]');
    if(a)return 'h:'+a.getAttribute('href');
    if(el.matches('button[data-sf]'))return 'f:'+el.getAttribute('data-sf');
    if(el.matches('button[data-ct]'))return 'c:'+el.getAttribute('data-ct');
    return el.matches('details[data-keep-tab]>summary')?'t:'+el.parentNode.getAttribute('data-keep-tab'):null;
  }
  function target(el){
    if(el.matches(SELF)){if(!el.hasAttribute('tabindex'))el.setAttribute('tabindex','-1');return el;}
    return el.querySelector('.row-name a[href]')||el.querySelector('a[href]')||el;
  }
  function find(root,k){
    var v=k.slice(2).replace(/["\\]/g,'');
    if(k.charAt(0)==='k'){
      var parts=v.split('\n'),sub=parts[1]||'',it=null;
      root.querySelectorAll(ITEM).forEach(function(c){if(!it&&c.getAttribute('data-key')===parts[0])it=c;});
      /* 같은 이슈가 아래 묶음에 한 번 더 선 줄(이슈 #20762)이 빠졌으면 남은 줄로 */
      var tw=it?null:/^(?:done|pins|tail)-(\d+)$/.exec(parts[0]);
      if(tw)it=root.querySelector('[data-nav-item][data-key="issue-'+tw[1]+'"]');
      if(!it)return null;
      if(sub==='s'){if(!it.hasAttribute('tabindex'))it.setAttribute('tabindex','-1');return it;}
      var hit=sub==='b'?it.querySelector('[role=button]'):sub.charAt(0)==='h'?it.querySelector('a[href="'+sub.slice(1)+'"]'):null;
      return hit||target(it);
    }
    return root.querySelector(k.charAt(0)==='c'?'button[data-ct="'+v+'"]':k.charAt(0)==='f'?'button[data-sf="'+v+'"]':k.charAt(0)==='t'?'details[data-keep-tab="'+v+'"]>summary':'a[href="'+v+'"]');
  }
  function restore(root,k){
    if(!k)return false;
    var t=find(root||document,k);
    if(!t||!t.focus)return false;
    t.focus({preventScroll:true});
    return document.activeElement===t;
  }
  /* 되돌아온 자리로 — 그 행이 안 선 열에 있으면(이슈 목록의 「세 열」, web/flow.js) 열부터 세운다. 숨은 행은 포커스를 못 받는다 */
  function back(k){
    if(window._wfCol)window._wfCol(find(document,k));
    return restore(document,k);
  }
  /* root 안에 포커스가 있을 때만 열쇠를 낸다 — 남의 자리 교체가 포커스를 끌어오면 안 된다 */
  function key(root){
    var a=document.activeElement;
    return a&&root&&root.contains(a)?keyOf(a):null;
  }
  /* 다음 화면에서 돌아갈 항목을 직접 적는다(이슈 #1082) — 작업 흐름 상세 패널의 폼(로그, 행 동작)은 포커스가 열쇠 없는
     자리에 있어, 패널이 고른 목록 행(.sel)을 대신 적는다. 아래 submit 듣기(capture)보다 늦게 불러 덮어쓴다. */
  function save(el){
    var k=keyOf(el);
    try{if(k)sessionStorage.setItem(FK,JSON.stringify({p:here(),k:k,t:Date.now()}))}catch(_){}
    return !!k;
  }
  /* 다른 화면에서 돌아갈 자리를 적는다(이슈 #20252 판 4) — 대화 면의 ←(keys.js `talkBack`)가 목록 주소 p(경로+질의)의 행 열쇠 dataKey
     (`issue-<번호>`)로. 목록이 새로 실리면 그 행 자체에 포커스하고 화면 가운데로 굴린다(`v`). 뒤로 가기가 보관된 목록(bfcache)을 되살리면
     스크립트가 다시 돌지 않아 자리는 그대로고, 적은 것은 아래 pageshow 가 지운다 */
  function saveFor(p,dataKey){
    try{sessionStorage.setItem(FK,JSON.stringify({p:p,k:'k:'+dataKey+'\ns',t:Date.now(),v:1}))}catch(_){}
  }
  window._focusKeep={key:key,restore:restore,keyOf:keyOf,save:save,saveFor:saveFor};
  document.addEventListener('submit',function(e){
    if(e.defaultPrevented)return;
    var k=keyOf(document.activeElement)||keyOf(e.target);
    try{
      if(k)sessionStorage.setItem(FK,JSON.stringify({p:here(),k:k,t:Date.now()}));
      else sessionStorage.removeItem(FK);
    }catch(_){}
  },true);
  var want=null,view=false;
  try{
    var raw=sessionStorage.getItem(FK);
    if(raw){
      sessionStorage.removeItem(FK);
      var v=JSON.parse(raw);
      if(v&&(v.v?bare(v.p)===bare(here()):v.p===here())&&!location.hash&&Date.now()-v.t<60000){want=v.k;view=!!v.v;}
    }
  }catch(_){}
  function apply(){
    if(!want)return;
    var a=document.activeElement;
    /* 화면이 스스로 포커스를 준 경우(#new 제목 칸 등)는 그쪽이 이긴다 */
    if(a&&a!==document.body&&a!==document.documentElement){want=null;return;}
    if(back(want)){
      want=null;
      var t=document.activeElement;
      if(view&&t&&t.scrollIntoView)t.scrollIntoView({block:'center'});
    }
  }
  /* 칸으로 산 목록이 다시 앞에 섰다(데스크톱 앱 창, 이슈 #20252 판 4) — 대화 칸의 ← 가 목록을 다시 싣지 않고 앞으로 부르면(셸 `desk.js` 가
     열린 목록 칸을 앞으로 내고 그 창에 포커스를 준다) 실릴 때의 복원이 돌지 않는다. 창이 포커스를 받거나 보이게 될 때 `saveFor` 가 적은
     자리(`v`)가 이 목록 것이면 지우고, 포커스가 본문에 있으면 그 행으로 간다(포커스가 이미 칸 안 다른 자리면 둔다). 제출 때 적은 자리(`v` 없음)는
     여기서 쓰지 않는다 — 실릴 때만 쓴다 */
  function fronted(){
    var raw=null,v=null;
    try{raw=sessionStorage.getItem(FK);v=raw&&JSON.parse(raw)}catch(_){return}
    if(!v||!v.v||bare(v.p)!==bare(here())||Date.now()-v.t>=60000)return;
    try{sessionStorage.removeItem(FK)}catch(_){}
    /* 한 박자 뒤 — 셸은 칸을 앞에 낸 같은 차례 안에서 칸 틀과 창에 포커스를 다시 주고, 그때 Chrome 이 칸 문서의 포커스 원소를 푼다(사본 셸 실측) */
    setTimeout(function(){
      var a=document.activeElement;
      if(a&&a!==document.body&&a!==document.documentElement)return;
      if(back(v.k)){var t=document.activeElement;if(t&&t.scrollIntoView)t.scrollIntoView({block:'center'});}
    },0);
  }
  window.addEventListener('focus',fronted);
  document.addEventListener('visibilitychange',function(){if(document.visibilityState==='visible')fronted()});
  /* 보관된 쪽(bfcache)으로 돌아왔다 — 이 쪽 스크립트는 다시 돌지 않으니 다른 화면이 적어 둔 자리는 쓰지 않고 지운다(다음 새로 고침에 끼지 않게) */
  window.addEventListener('pageshow',function(e){if(e.persisted){try{sessionStorage.removeItem(FK)}catch(_){}}});
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',apply);
  else apply();
  window.addEventListener('load',function(){apply();want=null});
})();
