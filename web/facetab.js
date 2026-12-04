(function(){
  /* 정보 면 대화 탭 상태(이슈 #2245) — 이슈 상세 끝 인라인. 머리 면 전환(`nav.faces[data-state]`)의 대화 링크 안 탭 상태 칸
     (`.tk-tabslot`)을 탭이 보이는 동안 30초마다 `data-state`(GET /issues/<id>/talk/state — 기다리지 않는 조각)로 바꾼다.
     실패는 조용히 다음 30초. 탭이 숨으면 멈추고, 다시 보이면 곧바로 한 번 받는다. 정보 면에는 기다리는 요청을 걸지 않는다.
     받은 칸의 상태 낱말(`data-word`)은 대화 링크의 `title`·`aria-label`(「대화 — 종료됨」)이 된다 — 보이는 것은 점뿐이다(#2291). */
  if(window._facetab)return;window._facetab=1;
  var EVERY=30000;   /* 탭 상태 받는 간격(설계 6.6 — 정보 면은 30초 받기만) */
  var nav=document.querySelector('nav.faces[data-state]');
  if(!nav||!window.fetch)return;
  var slot=nav.querySelector('.tk-tabslot'),url=nav.getAttribute('data-state'),t=0,busy=false;
  if(!slot||!url)return;
  function hidden(){return document.visibilityState==='hidden';}
  function name(h){
    var a=slot.parentNode,m=/data-word="([^"]*)"/.exec(h||''),t='대화'+(m&&m[1]?' — '+m[1]:'');
    if(a&&typeof a.setAttribute==='function'){a.setAttribute('aria-label',t);a.setAttribute('title',t);}
  }
  function arm(){clearTimeout(t);t=hidden()?0:setTimeout(pull,EVERY);}
  function pull(){
    clearTimeout(t);t=0;
    if(hidden()||busy)return;
    busy=true;
    fetch(url,{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok)throw new Error(r.status);return r.text();
    }).then(function(h){slot.innerHTML=h;name(h);},function(){}).then(function(){busy=false;arm();});
  }
  document.addEventListener('visibilitychange',function(){if(hidden()){clearTimeout(t);t=0;}else pull();});
  arm();
})();
