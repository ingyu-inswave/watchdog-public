/* 펼침 기억(이슈 #2309) — `data-keep-tab="<이름>"` 을 단 접이(`details`)나 체크 칸을 사람이 펴고 접으면 그 탭이 사는 동안 경로별로
   기억하고, 다시 실릴 때 그대로 맞춘다. 자동 갱신과 다시 열기가 펼친 것을 도로 접지 않게. 기억이 없으면 서버가 그린 대로다.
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
  document.addEventListener('click',function(e){
    var s=e.target&&e.target.closest?e.target.closest('summary'):null,d=s&&s.parentNode;
    if(!d||!d.matches||!d.matches('details[data-keep-tab]'))return;
    if(e.defaultPrevented||e.target.closest('summary a,summary button,summary input,summary label'))return;   /* 접이를 여닫지 않는 누름 */
    note(d,!d.open);         /* 여닫히기 바로 전이다. 미루면(setTimeout) 곧바로 옮겨 간 화면에서 기록을 잃는다 */
  });
  document.addEventListener('change',function(e){
    if(e.target&&e.target.matches&&e.target.matches('input[type=checkbox][data-keep-tab]'))note(e.target,e.target.checked);
  });
  function apply(){
    var mem=read()[location.pathname],to=null;
    if(!mem)return;
    try{to=location.hash.length>1&&document.getElementById(decodeURIComponent(location.hash.slice(1)))}catch(_){}
    document.querySelectorAll('[data-keep-tab]').forEach(function(el){
      var v=mem[el.getAttribute('data-keep-tab')];
      if(v==null)return;
      if(el.type==='checkbox')el.checked=!!v;
      else if(v||!to||to===el||!el.contains(to))el.open=!!v;    /* 주소가 가리킨 것을 숨기지 않는다 */
    });
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',apply);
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
   시작하지 않게 한다. 항목 열쇠는 `data-key`(예: issue-1049), 없으면 포커스가 있던 링크의 주소다.
   제출 직전에 열쇠를 적고(위 스크롤 보존과 같은 자리·같은 경로 조건), 새 DOM 에서 같은 항목에
   포커스를 되돌린다. 조각 교체(frag.js)와 목록 재구성(sessions.js)은 key()/restore() 를 직접 부른다. */
(function(){
  var FK='esq:fk',SELF='.tilegrid > *, [data-nav-item]',
      /* 열쇠를 갖는 것은 목록 항목뿐이다 — 계획 막대도 data-key 를 쓰지만(같은 값 여럿) 항목이 아니다 */
      ITEM='.row[data-key], .sl-item[data-key], [data-nav-item][data-key], .tilegrid > [data-key]';
  function here(){return location.pathname+location.search}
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
    return a?'h:'+a.getAttribute('href'):null;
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
      if(!it)return null;
      if(sub==='s'){if(!it.hasAttribute('tabindex'))it.setAttribute('tabindex','-1');return it;}
      var hit=sub==='b'?it.querySelector('[role=button]'):sub.charAt(0)==='h'?it.querySelector('a[href="'+sub.slice(1)+'"]'):null;
      return hit||target(it);
    }
    return root.querySelector('a[href="'+v+'"]');
  }
  function restore(root,k){
    if(!k)return false;
    var t=find(root||document,k);
    if(!t||!t.focus)return false;
    t.focus({preventScroll:true});
    return document.activeElement===t;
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
  window._focusKeep={key:key,restore:restore,keyOf:keyOf,save:save};
  document.addEventListener('submit',function(e){
    if(e.defaultPrevented)return;
    var k=keyOf(document.activeElement)||keyOf(e.target);
    try{
      if(k)sessionStorage.setItem(FK,JSON.stringify({p:here(),k:k,t:Date.now()}));
      else sessionStorage.removeItem(FK);
    }catch(_){}
  },true);
  var want=null;
  try{
    var raw=sessionStorage.getItem(FK);
    if(raw){
      sessionStorage.removeItem(FK);
      var v=JSON.parse(raw);
      if(v&&v.p===here()&&!location.hash&&Date.now()-v.t<60000)want=v.k;
    }
  }catch(_){}
  function apply(){
    if(!want)return;
    var a=document.activeElement;
    /* 화면이 스스로 포커스를 준 경우(#new 제목 칸 등)는 그쪽이 이긴다 */
    if(a&&a!==document.body&&a!==document.documentElement){want=null;return;}
    if(restore(document,want))want=null;
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',apply);
  else apply();
  window.addEventListener('load',function(){apply();want=null});
})();
