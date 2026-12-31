/* 나뉜 녹음 합치기의 착지와 기록(이슈 #20811) — 회의록 목록, 이음 줄이 선 회의록, 확인 화면이 싣는다(`join_page.JS`). 세 조각은 서로 기대지 않는다. */

/* 덮여 있던 화면 — 폰 껍데기는 목록을 살려 둔 채 위에 칸을 쌓는다. 그 위에서 합치거나 되돌리면 드러난 목록에 빠진 두 건과 권하는 줄이 그대로
   서 있으니, 폼을 낸 때를 이 탭에 적어 두고 그보다 먼저 선 화면이 드러날 때 다시 받는다. 쓰던 글이 있으면 `wdFresh` 가 미룬다.
   다시 받기는 기록 칸을 다 걷은 뒤다 — 같은 사건에서 다 쓴 고르기가 접히며(`web/join.js` `again`) 제 칸을 걷는데, 그 되감기가 도는 중의 다시 싣기를
   취소해 합쳐진 두 건이 남은 옛 목록이 그대로 선다. 한 틱 늦춰 그 접기를 먼저 보내고, 걷기는 `wdBack` 하나가 맡는다. */
(function(){
  var KEY='wd.jn.at',went=/\/meetings\/(join(\/(rec|apart))?|[^\/]+\/(unjoin|rejoin|now))$/;
  window.addEventListener('submit',function(e){
    try{if(went.test(new URL(e.target.action).pathname))sessionStorage.setItem(KEY,String(Date.now()));}catch(_){}
  },true);
  document.addEventListener('visibilitychange',function(){
    var at=0;
    try{at=+sessionStorage.getItem(KEY)||0;}catch(_){}
    if(document.visibilityState==='visible'&&at>performance.timeOrigin&&window.wdFresh&&wdFresh.check)setTimeout(function(){
      function get(){wdFresh.check('tab')}
      if(window.wdBack)wdBack.after(get);else get();
    },0);
  });
})();

/* 한 건 — 합치기를 누르고 온 `#join`(이슈 #20811). 줄을 눌러 편 것과 똑같이 펴서 이 탭이 기억하게 하고(`data-keep-tab`) 조각은 주소에서 뗀다 —
   남겨 두면 세션이 도는 동안의 30초 갱신마다 접은 줄이 도로 펴지고 읽던 자리가 맨 위로 간다. */
(function(){
  function land(){
    var s=location.hash==='#join'?document.querySelector('.mt-head .jn-d>summary'):null;
    if(!s)return;
    if(!s.parentNode.open)s.click();
    s.focus({preventScroll:true});
    history.replaceState(history.state,'',location.pathname+location.search);
  }
  window.addEventListener('hashchange',land);
  document.addEventListener('DOMContentLoaded',land);
})();

/* 합치기 확인 화면(이슈 #20811) — 스크립트가 없어도 폼과 링크로 끝까지 된다. 여기서는 기록만 다룬다: 합치면 이 칸을 합친 회의록으로 갈음해
   뒤로가 확인으로 안 돌아오고, 「빼기」·「위로」·「아래로」는 칸을 쌓지 않고, 「그만」은 뒤로와 같다. 거절된 답은 받은 화면의 까닭과 카드를 그
   자리에 갈아 끼운다 — 사람 대신 다시 누르면 그새 풀려 합쳐질 수 있다. 확인 화면이 아닌 답(로그인, 서버 오류)이면 보기만 하는 주소를 연다(그새
   합쳤으면 서버가 그 회의록으로 보낸다). 답을 아예 못 받았을 때만 폼을 그대로 낸다. */
(function(){
  var f=document.querySelector('form[data-jn-make]');
  /* 폰 껍데기의 하단 줄은 이 문서 밖에 있다 — 단추 줄이 그 자리를 빌린다고 알린다(`web/stage.js` `hereSync`) */
  function foot(){try{if(window.parent!==window)window.parent.wdStage.here();}catch(_){}}
  if(f&&window.matchMedia&&matchMedia('(max-width:1179px) and (pointer:coarse)').matches){
    document.documentElement.classList.add('foot-off');foot();document.addEventListener('DOMContentLoaded',foot);
  }
  function swap(to){if(window.wdStage&&wdStage.swap)wdStage.swap(to);location.replace(to)}
  document.addEventListener('click',function(e){
    if(e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    var a=e.target&&e.target.closest?e.target.closest('a[data-jn-swap],a[data-jn-stop]'):null;
    if(!a)return;
    if(a.hasAttribute('data-jn-swap')){e.preventDefault();swap(a.href)}
    else if(window.wdStage&&wdStage.go)wdStage.go(e,a);
  });
  function look(){
    var q=new URLSearchParams(new FormData(f));q.delete('token');
    swap(f.action+'?'+q);
  }
  function show(html){
    var d=new DOMParser().parseFromString(html,'text/html'),to=d.querySelector('.jn-cf'),old=document.querySelector('.jn-cf');
    if(!to||!old)return look();
    var turn=d.querySelector('meta[http-equiv=refresh]');            /* 기다리면 풀리는 거절 — 그때 보기 주소를 다시 받는다 */
    old.replaceWith(to);
    var next=to.querySelector('form[data-jn-make]'),at=to.querySelector('[autofocus]');
    if(next){f=next;wire()}
    if(at)at.focus();
    foot();
    if(turn){var m=/^(\d+);url=(.*)$/.exec(turn.content);if(m)setTimeout(function(){swap(m[2])},m[1]*1000)}
  }
  function wire(){
    f.addEventListener('submit',function(e){
      var b=f.querySelector('.jn-cta');
      if(e.defaultPrevented||f.__sgGo||!window.fetch)return;
      e.preventDefault();
      if(b.disabled)return;
      b.disabled=true;b.textContent='합치는 중';
      fetch(f.action,{method:'POST',body:new URLSearchParams(new FormData(f)),credentials:'same-origin'}).then(function(r){
        if(r.ok&&r.redirected&&!(window.wdKeep&&wdKeep.pure.away(r.url)))swap(r.url+'#join');      /* 받은 주소에는 조각이 없다 */
        else r.text().then(show,look);
      },function(){b.disabled=false;b.textContent='이대로 합치기';f.submit()});
    });
  }
  if(f)wire();
})();
