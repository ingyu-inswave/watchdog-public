
(function(){
var t=document.getElementById('fabtog');
var b=document.querySelector('.fabtop');
if(!t||!b)return;
b.addEventListener('click',function(e){
  e.preventDefault();
  t.checked=false;
  window.scrollTo({top:0,behavior:'smooth'});
});
})();
(function(){
  /* 떠 있는 메뉴(이슈 #20111 판 3, 시안 4.0·10·11절) — 폰 판정에서만. 데스크톱 레일과 좁은 마우스 창은 체크박스 그대로다(키보드와
     스크립트 없는 길도 그렇다). 셋을 얹는다.
     ① 누른 채 밀기 — ＋ 를 누르는 순간 판이 펴진다. 8px 넘게 움직이면 밀기이고 칸 위에서 떼면 그 칸을 누른다, 판 밖에서 떼면 닫는다.
        그냥 떼면 펴진 채 남는다(펴져 있었으면 닫는다). 손가락이 쥔 단추는 다시 그리지 않고 class 만 바꾼다. 그 동안 `touchmove` 를
        막는다 — 안 막으면 브라우저가 관성 굴리기로 읽어 바로 다음 누름 하나가 먹힌다. 이 길이 다룬 누름 뒤의 label 기본 클릭(체크박스
        뒤집기)은 한 번 먹는다.
     ② 기기의 뒤로는 판만 닫는다 — 펼 때 기록 칸 하나(`{fab:1}`)를 쌓는다(`sheet.js` 의 `{esqSheet:1}`, 검색 창의 `{sw:1}` 과 함께
        산다). 사람이 닫으면 그 칸을 걷는다. 칸을 누르면 판을 먼저 닫고(전환 없이 — 화면 보내기가 닫힌 판을 찍게) 그 칸은
        `history.back` 없이 `{fab:2}` 로 바꿔 둔다 — 누른 일이 화면을 떠나는 길과 다투지 않게. 남은 우리 칸(다른 스크립트가 체크박스만
        끈 `{fab:1}` 도)은 사람이 다음에 뒤로 갈 때 마저 걷는다(`sheet.js` 의 stale 과 같은 셈) — 같은 화면의 칸이 뒤로 한 번을 먹지 않게.
        본문을 대신 누르는 칸(`data-fab-pact`)은 다르다 — 그 일은 이 쪽에서 시트를 열거나(제 기록 칸을 쌓는다) 조각 주소로 가므로, 남은
        칸이 그 기록과 엇갈려 시트를 닫거나 쪽을 물러선다. 그래서 우리 칸을 먼저 걷고(뒤로) 그 popstate 뒤에 누른다(이슈 #20111 판 4).
     ③ 처음 한 번 안내 — 「누른 채 밀어서 떼도 된다」는 `localStorage` 의 `wd.fab.hint`, 「저장소와 인박스는 「메뉴」로 옮겼다」는 `wd.fab.moved` 가
        없을 때 편다. 고리·띠 줄은 web/fabload.js `hint` 가 정한다(띠가 서는 값은 `wd.load.strip`, 이슈 #20769). 어느 칸이든 누르면 모두 적는다.
     「이 화면」 칸 가운데 `data-fab-pact` 는 본문의 `[data-pact]` 요소를 대신 누른다(`ui.page(acts=…)`). 펴져 있을 때 굴리면 닫는다. */
  if(typeof window==='undefined'||!window.matchMedia||!window.history)return;
  var t=document.getElementById('fabtog'),main=document.querySelector('label.fabmain'),box=document.querySelector('.fabacts');
  if(!t||!main||!box)return;
  var MQ=window.matchMedia('(max-width:1179px) and (pointer:coarse)'),SLOP=8,LATE=3000,HINT='wd.fab.hint',MOVED='wd.fab.moved',root=document.documentElement;
  var held=false,stale=false,backing=false,eat=false,eatT=0,sl=null,y0=0,after=null,late=false,backN=0;
  function phone(){return MQ.matches;}
  /* 셸이 다는 표지(폰 단계 칸 `wdstage` 등)를 뺀 질의 — 단계 칸의 현황은 `/infra?wdstage=1` 이다 */
  function bare(q){return q.slice(1).split('&').filter(function(s){return s&&!/^(wdslot|desk|wdstage|stage)(=|$)/.test(s);}).join('&');}
  function st(){var s=history.state;return s&&s.fab;}
  /* 지금 칸 위에 폰 껍데기의 칸이 있나 — 남은 칸에서 물러서면 그것이 걷혀 화면이 떠난다(이슈 #20863, web/sheet.js `buried` 와 같다) */
  function buried(){try{var S=window.parent!==window&&window.parent.wdStage,t=S&&S.tier&&S.tier(window);return !!t&&!t.top;}catch(e){return false;}}
  /* popstate 가 안 오면(껍데기가 제 칸을 대신 걷었다) 표지를 푼다 — 남으면 사람의 다음 뒤로를 삼킨다 */
  function back(){var n=++backN;backing=true;setTimeout(function(){if(n===backN)backing=false;},1500);try{history.back();}catch(e){backing=false;}}
  function seen(k){try{return !!localStorage.getItem(k);}catch(e){return true;}}
  function hint(on){
    var h=box.querySelector('.fabhint'),L=window.wdFabLoad,any=false;if(!h)return;
    function line(k,show){var l=h.querySelector('[data-h="'+k+'"]');if(!l)return;l.hidden=!show;if(show)any=true;if(typeof show==='string'&&show)l.textContent=show;}
    line('slide',on&&!seen(HINT));
    line('ring',on&&L&&L.hint?L.hint(!seen(MOVED)):'');
    line('moved',on&&!seen(MOVED)&&!box.querySelector('.fabscope'));      /* 두 칸이 남은 콘솔(내 메뉴 안 고름)은 옮긴 것이 없다 */
    h.hidden=!any;
  }
  function learned(){
    try{localStorage.setItem(HINT,'1');localStorage.setItem(MOVED,'1');}catch(e){}
    var L=window.wdFabLoad;if(L&&L.learned)L.learned();
    hint(false);
  }
  /* 대신 누르기 — 대상이 입력 칸(필터 칸 `data-pact="find"`, 이슈 #20485 6-1)이면 누르지 않고 초점을 주고 그 자리로 굴린다(web/landing.js) */
  function fire(x){
    /* 판의 칸이 가리키는 지금 화면 안의 자리(부하 줄 `/infra#cpu`)는 링크를 누르지 않고 조각만 바꾼다 — 폰 단계 껍데기가 새로 싣는 줄 알고 켠 시계가
       20초 뒤 멀쩡한 화면을 비운다(이슈 #20679). 기록 칸도 안 는다 */
    if(x.classList.contains('fabact')&&x.hash){location.replace(location.href.split('#')[0]+x.hash);return;}
    if(x.tagName!=='INPUT'){x.click();return;}
    if(window._wfUnfold)window._wfUnfold(x);      /* 접힌 이슈 필터 줄은 편 뒤 초점을 준다(이슈 #20645) */
    try{x.focus({preventScroll:true});}catch(e){x.focus();}
    if(window.wdLand){var r=x.getBoundingClientRect();window.wdLand.scrollTo((window.scrollY||0)+r.top-((window.innerHeight||0)-r.height)/2);}
    else x.scrollIntoView({block:'center'});
  }
  function clearHov(){[].forEach.call(box.querySelectorAll('.hov'),function(x){x.classList.remove('hov');});}
  try{stale=!!st();}catch(e){}           /* 다른 화면에서 뒤로 와 앉은 칸이 우리 칸이면 다음 뒤로 가기가 마저 걷는다 */
  /* ＋ 의 숨(web/fabload.js, 이슈 #20679)은 판이 펴진 동안 미뤄 둔다 */
  function load(n){var f=window.wdFabLoad;if(f&&f[n])f[n]();}
  function opened(){
    load('opened');y0=window.scrollY||0;hint(phone());
    if(!phone())return;
    /* 「맨위로」(이슈 #20679)는 화면 높이의 절반 넘게 내렸을 때만 — 펼 때 정하고 닫을 때까지 안 바꾼다(미는 손가락 밑에서 안 움직인다) */
    var top=box.querySelector('.fabtop');if(top)top.classList.toggle('fabshallow',y0<=(window.innerHeight||0)/2);
    box.scrollTop=box.scrollHeight;      /* 화면보다 긴 판은 바닥(엄지 쪽)이 보이게 연다 */
    /* 손가락이 닿은 때는 아직 사용자 조작이 아니다(뗄 때부터다). 그때 칸을 쌓으면 브라우저가 뒤로 가기에서 이 화면을 건너뛰어 관제소 앱은 앱이
       나간다(이슈 #20679). 뒤로 갈 때마다 그 셈이 새로 시작해 `userActivation.hasBeenActive` 로는 못 가린다 — 손가락으로 펼 때는 늘 떼는 순간 쌓는다 */
    if(sl)late=true;else mark();
  }
  function mark(){
    late=false;
    /* 쌓기 앞에 지금 기록에 이 문서를 한 번 적는다 — 폰 단계 껍데기가 쉬던 칸을 다시 앞에 세우며 쌓은 기록에는 이 칸이 안 적혀 있어, 안 적으면
       뒤로가 그 기록에 내려앉아도 popstate 가 안 온다(판이 남고 다음 뒤로가 앱을 나간다) */
    try{if(st()&&!buried())history.replaceState({fab:1},'');else{history.replaceState(history.state,'');history.pushState({fab:1},'');}held=true;stale=false;}catch(e){}
  }
  function open(){t.checked=true;clearHov();opened();}
  /* how — 'back': 사람이 닫았다(칸을 걷는다), 'act': 칸을 눌렀다(칸을 바꿔 둔다), 'pop': 뒤로 가기가 이미 걷었다 */
  function shut(how){
    t.checked=false;late=false;clearHov();load('closed');
    if(!held)return;
    held=false;
    if(how==='act'){try{history.replaceState({fab:2},'');}catch(e){}stale=true;return;}
    if(how!=='pop'&&st()===1)back();
  }
  t.addEventListener('change',function(){if(t.checked)opened();else shut('back');});
  window.addEventListener('popstate',function(e){
    /* 누름은 다음 틱에 — 이 popstate 안에서 누르면 같은 쪽 앵커(`#idec`)로 굴린 자리를 뒤로 가기의 굴림 되살리기가 맨 위로 되돌린다
       (이슈 #20145 판 2 합침 — 단계 카드가 결정 카드를 첫 화면 밖으로 밀어 드러났다) */
    if(backing){backing=false;if(after){var x=after.el;after=null;setTimeout(function(){fire(x);},0);}return;}
    if(t.checked){if(st()!==1){held=false;t.checked=false;clearHov();load('closed');}return;}
    if(window.wdSecWin&&window.wdSecWin.holds())return;      /* 조수 창의 칸이 걷힌 것이고 그 밑은 탭의 칸이다 — 남은 칸은 그대로 둔다(이슈 #20835) */
    if(st()===2&&buried())return;
    if(st()||held||stale){held=false;stale=false;e.wdStep=true;back();}      /* 표지 — 조수 창이 같은 popstate 에 또 물러서지 않게(web/secwin.js `further`) */
  });
  /* ① 누른 채 밀기 */
  main.addEventListener('pointerdown',function(e){
    if(!phone()||e.button>0)return;
    eat=true;clearTimeout(eatT);
    sl={id:e.pointerId,x:e.clientX,y:e.clientY,was:t.checked,on:false,hit:null};
    try{main.setPointerCapture(e.pointerId);}catch(x){}
    if(!t.checked)open();
  });
  document.addEventListener('pointermove',function(e){
    if(!sl||e.pointerId!==sl.id)return;
    if(!sl.on&&Math.hypot(e.clientX-sl.x,e.clientY-sl.y)<SLOP)return;
    sl.on=true;
    var el=document.elementFromPoint(e.clientX,e.clientY),b=el&&el.closest?el.closest('.fabacts .fabact'):null;
    if(b===sl.hit)return;
    if(sl.hit)sl.hit.classList.remove('hov');
    sl.hit=b;if(b)b.classList.add('hov');
  });
  document.addEventListener('pointerup',function(e){
    if(!sl||e.pointerId!==sl.id)return;
    var q=sl;sl=null;eatT=setTimeout(function(){eat=false;},LATE);
    if(q.on){if(q.hit){q.hit.classList.remove('hov');q.hit.click();}else shut('back');}
    else if(q.was)shut('back');
    else if(late&&t.checked)mark();
  });
  function cancel(e){if(sl&&e.pointerId===sl.id){sl=null;shut('back');}}   /* 저장이 아니라 판을 닫을 뿐이다(test_issue149) */
  document.addEventListener('pointercancel',cancel);
  document.addEventListener('touchmove',function(e){if(sl&&e.cancelable)e.preventDefault();},{passive:false});
  /* 그 누름의 click 은 삼킨다 — 막 켠 앱에서는 손을 뗀 뒤 0.7초 늦게도 온다. 놓치면 방금 편 판을 도로 닫는다(이슈 #20679). 글쇠의 click(detail 0)은 둔다 */
  main.addEventListener('click',function(e){if(eat&&e.detail){eat=false;e.preventDefault();}},true);
  /* ② 칸 누름 — 판을 먼저 닫고 그 일을 한다(잡기 단계라 화면 보내기·새 이슈·맨위로의 처리기보다 먼저 돈다) */
  box.addEventListener('click',function(e){
    var b=e.target&&e.target.closest?e.target.closest('.fabact'):null;
    if(!b)return;
    learned();
    var v=b.getAttribute('data-fab-pact'),el=null;
    if(v){
      e.preventDefault();
      el=document.querySelector('[data-pact="'+v.replace(/["\\]/g,'\\$&')+'"]');
      /* 대신 누르는 이 누름은 여기서 끝낸다 — 문서까지 오르면 바깥 누름으로 읽혀 방금 연 판(`details.rowmenu` 의 ⋯ 판)을
         rowmenu.js 가 도로 닫는다(이슈 #20111 판 4) */
      if(el)e.stopPropagation();
    }else if(b.hash&&b.pathname===location.pathname&&bare(b.search)===bare(location.search)&&t.checked&&phone()){
      /* 지금 화면 안의 자리로 가는 링크(현황에서 누른 부하 줄 `/infra#cpu`) — 쪽을 안 떠나 `#` 이동이 popstate 를 낸다. 남은 칸이 있으면 그것을
         사람의 뒤로로 읽어 되돌리므로, 본문을 대신 누르는 칸처럼 우리 칸을 먼저 걷고 누른다(이슈 #20679) */
      e.preventDefault();e.stopPropagation();el=b;
    }else if(b.hasAttribute('data-idea-call')&&held&&st()===1&&t.checked&&phone()){
      /* 「아이디어 통화」(이슈 #20896) — 이 화면 위에 묻는 창이 설 수도, 통화 쪽으로 갈 수도 있다. 어느 쪽이든 제 기록 칸을 쌓으니 우리 칸을 먼저 걷는다.
         누른 채 민 것은 아직 칸이 없어 그대로 흘려보낸다(누르는 중인 단추의 `click()` 은 브라우저가 버린다) */
      e.preventDefault();e.stopPropagation();el=b;
    }
    if(t.checked&&phone()){
      root.classList.add('fabquick');
      if(el&&held&&st()===1){                        /* 같은 쪽의 일 — 우리 칸을 걷은 popstate 뒤에 누른다(위 ②) */
        /* 요소가 아니라 누름마다 새 값이다 — 요소로 가르면 같은 칸을 1초 뒤에 또 누를 때 앞 누름의 늦은 길이 새 누름을 먼저 누른다(이슈 #20806) */
        var x=after={el:el};el=null;shut('back');
        setTimeout(function(){if(after===x){after=null;fire(x.el);}},1000);      /* popstate 가 안 오는 브라우저 */
      }else shut('act');
      requestAnimationFrame(function(){requestAnimationFrame(function(){root.classList.remove('fabquick');});});
    }
    if(el)fire(el);
  },true);
  /* 「저장소」 칸(`ui.fab_html` 의 `.fabscope`, 내 메뉴를 안 고른 콘솔만) — 누르면 scope.js 가 고르개를 연다. 그 처리기는 문서 캡처에서 `stopPropagation`
     하니 위 ② 의 칸 처리기(box)까지 안 온다. 그래서 창 캡처(문서보다 먼저)에서 판을 먼저 닫는다 — 고르개의 이력 칸을 쌓기 전에 우리 칸을 `{fab:2}` 로
     바꿔 둬야 서로 안 덮는다. 칸의 본 일은 막지 않는다 */
  window.addEventListener('click',function(e){
    var b=e.target&&e.target.closest?e.target.closest('.fabact[data-scope-open]'):null;
    if(!b||!box.contains(b))return;
    learned();
    if(t.checked&&phone()){
      root.classList.add('fabquick');
      shut('act');
      requestAnimationFrame(function(){requestAnimationFrame(function(){root.classList.remove('fabquick');});});
    }
  },true);
  /* 펴져 있을 때 굴리면 닫는다 — 여는 순간의 남은 관성은 넘긴다(24px) */
  window.addEventListener('scroll',function(){
    if(t.checked&&!sl&&phone()&&Math.abs((window.scrollY||0)-y0)>24)shut('back');
  },{passive:true});
})();
