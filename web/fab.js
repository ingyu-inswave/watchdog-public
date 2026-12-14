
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
     ③ 처음 한 번 안내 「누른 채 밀어서 떼도 된다」 — `localStorage` 의 `wd.fab.hint` 가 없을 때 편다. 어느 칸이든 누르면 적는다.
     「이 화면」 칸 가운데 `data-fab-pact` 는 본문의 `[data-pact]` 요소를 대신 누른다(`ui.page(acts=…)`). 펴져 있을 때 굴리면 닫는다. */
  if(typeof window==='undefined'||!window.matchMedia||!window.history)return;
  var t=document.getElementById('fabtog'),main=document.querySelector('label.fabmain'),box=document.querySelector('.fabacts');
  if(!t||!main||!box)return;
  var MQ=window.matchMedia('(max-width:1179px) and (pointer:coarse)'),SLOP=8,HINT='wd.fab.hint',root=document.documentElement;
  var held=false,stale=false,backing=false,eat=false,eatT=0,sl=null,y0=0,after=null;
  function phone(){return MQ.matches;}
  function st(){var s=history.state;return s&&s.fab;}
  function back(){backing=true;try{history.back();}catch(e){backing=false;}}
  function seen(){try{return !!localStorage.getItem(HINT);}catch(e){return true;}}
  function hint(on){var h=box.querySelector('.fabhint');if(h)h.hidden=!on;}
  function clearHov(){[].forEach.call(box.querySelectorAll('.hov'),function(x){x.classList.remove('hov');});}
  try{stale=!!st();}catch(e){}           /* 다른 화면에서 뒤로 와 앉은 칸이 우리 칸이면 다음 뒤로 가기가 마저 걷는다 */
  function opened(){
    y0=window.scrollY||0;hint(phone()&&!seen());
    if(!phone())return;
    try{if(st())history.replaceState({fab:1},'');else history.pushState({fab:1},'');held=true;stale=false;}catch(e){}
  }
  function open(){t.checked=true;clearHov();opened();}
  /* how — 'back': 사람이 닫았다(칸을 걷는다), 'act': 칸을 눌렀다(칸을 바꿔 둔다), 'pop': 뒤로 가기가 이미 걷었다 */
  function shut(how){
    t.checked=false;clearHov();
    if(!held)return;
    held=false;
    if(how==='act'){try{history.replaceState({fab:2},'');}catch(e){}stale=true;return;}
    if(how!=='pop'&&st()===1)back();
  }
  t.addEventListener('change',function(){if(t.checked)opened();else shut('back');});
  window.addEventListener('popstate',function(){
    /* 누름은 다음 틱에 — 이 popstate 안에서 누르면 같은 쪽 앵커(`#idec`)로 굴린 자리를 뒤로 가기의 굴림 되살리기가 맨 위로 되돌린다
       (이슈 #20145 판 2 합침 — 단계 카드가 결정 카드를 첫 화면 밖으로 밀어 드러났다) */
    if(backing){backing=false;if(after){var x=after;after=null;setTimeout(function(){x.click();},0);}return;}
    if(t.checked){if(st()!==1){held=false;t.checked=false;clearHov();}return;}
    if(st()||held||stale){held=false;stale=false;back();}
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
    var q=sl;sl=null;eatT=setTimeout(function(){eat=false;},400);
    if(q.on){if(q.hit){q.hit.classList.remove('hov');q.hit.click();}else shut('back');}
    else if(q.was)shut('back');
  });
  function cancel(e){if(sl&&e.pointerId===sl.id){sl=null;shut('back');}}   /* 저장이 아니라 판을 닫을 뿐이다(test_issue149) */
  document.addEventListener('pointercancel',cancel);
  document.addEventListener('touchmove',function(e){if(sl&&e.cancelable)e.preventDefault();},{passive:false});
  main.addEventListener('click',function(e){if(eat){eat=false;e.preventDefault();}},true);
  /* ② 칸 누름 — 판을 먼저 닫고 그 일을 한다(잡기 단계라 화면 보내기·새 이슈·맨위로의 처리기보다 먼저 돈다) */
  box.addEventListener('click',function(e){
    var b=e.target&&e.target.closest?e.target.closest('.fabact'):null;
    if(!b)return;
    try{localStorage.setItem(HINT,'1');}catch(x){}
    hint(false);
    var v=b.getAttribute('data-fab-pact'),el=null;
    if(v){
      e.preventDefault();
      el=document.querySelector('[data-pact="'+v.replace(/["\\]/g,'\\$&')+'"]');
      /* 대신 누르는 이 누름은 여기서 끝낸다 — 문서까지 오르면 바깥 누름으로 읽혀 방금 연 판(`details.rowmenu` 의 ⋯ 판)을
         rowmenu.js 가 도로 닫는다(이슈 #20111 판 4) */
      if(el)e.stopPropagation();
    }
    if(t.checked&&phone()){
      root.classList.add('fabquick');
      if(el&&held&&st()===1){                        /* 같은 쪽의 일 — 우리 칸을 걷은 popstate 뒤에 누른다(위 ②) */
        var x=after=el;el=null;shut('back');
        setTimeout(function(){if(after===x){after=null;x.click();}},1000);      /* popstate 가 안 오는 브라우저 */
      }else shut('act');
      requestAnimationFrame(function(){requestAnimationFrame(function(){root.classList.remove('fabquick');});});
    }
    if(el)el.click();
  },true);
  /* 「저장소」 칸(`ui.fab_html` 의 `.fabscope`, 이슈 #20420 ①) — 누르면 scope.js 가 고르개를 연다. 그 처리기는 문서 캡처에서 `stopPropagation` 하니
     위 ② 의 칸 처리기(box)까지 안 온다. 그래서 창 캡처(문서보다 먼저)에서 판을 먼저 닫는다 — 고르개의 이력 칸을 쌓기 전에 우리 칸을 `{fab:2}` 로
     바꿔 둬야 서로 안 덮는다. 칸의 본 일은 막지 않는다 */
  window.addEventListener('click',function(e){
    var b=e.target&&e.target.closest?e.target.closest('.fabact[data-scope-open]'):null;
    if(!b||!box.contains(b))return;
    try{localStorage.setItem(HINT,'1');}catch(x){}
    hint(false);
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
(function(){
  /* Esc 로 서랍, 그다음 FAB 다이얼을 닫는다(#780 3j) — 한 번에 하나. 서랍은 어두운 스크림과 함께 다이얼
     위에 뜨므로(ui.py 의 층 순서) 둘이 함께 열려 있으면 덮는 쪽인 서랍이 먼저다. 글을 쓰는 칸이면 건드리지
     않고, 화면 고유의 창(`details.rowmenu`·`.peek`·`#codetray`)이 떠 있으면 그쪽 몫이다. */
  var WRITE='input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]),textarea,select,[contenteditable]';
  document.addEventListener('keydown',function(e){
    if(e.key!=='Escape'||e.defaultPrevented||e.ctrlKey||e.metaKey||e.altKey)return;
    var a=document.activeElement;
    if(a&&a.closest&&a.closest(WRITE))return;
    if(document.querySelector('details.rowmenu[open],body>.card.peek,#codetray .traybody'))return;
    var ids=['mtog','fabtog'];
    for(var i=0;i<ids.length;i++){
      var t=document.getElementById(ids[i]);
      if(t&&t.checked){e.preventDefault();t.checked=false;t.focus({preventScroll:true});return;}
    }
  });
  /* 좁은 폭 서랍은 Tab 을 가둔다(#953) — 어두운 스크림이 나머지를 덮는 모달이라, 안 가두면 포커스가 스크림 밑
     (첫째가 빠른 액션 토글)으로 새 보이지 않는 곳을 걷는다. 서랍 안 처음·끝에서만 반대편 끝으로 돌리고 중간은
     브라우저 기본 Tab 에 맡긴다. 여는 토글(#mtog)에서의 Tab 은 서랍 첫 항목, Shift+Tab 은 끝 항목이다.
     스크림이 안 보이는 폭(1180px+ 레일은 상시 노출이라 모달이 아니다)이거나 열린 dialog(팔레트) 안이면 손대지 않는다. */
  var FOCUSABLE='a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
  document.addEventListener('keydown',function(e){
    if(e.key!=='Tab'||e.defaultPrevented||e.ctrlKey||e.metaKey||e.altKey)return;
    var m=document.getElementById('mtog'),d=document.querySelector('aside.drawer'),s=document.querySelector('.scrim');
    if(!m||!m.checked||!d||!s||getComputedStyle(s).display==='none')return;
    var a=document.activeElement;
    if(a&&a.closest&&a.closest('dialog[open]'))return;
    var fs=[].filter.call(d.querySelectorAll(FOCUSABLE),function(el){
      return el.getClientRects().length&&getComputedStyle(el).visibility!=='hidden';
    });
    if(!fs.length)return;
    var i=fs.indexOf(a),n=-1;
    if(i<0)n=e.shiftKey?fs.length-1:0;
    else if(e.shiftKey&&i===0)n=fs.length-1;
    else if(!e.shiftKey&&i===fs.length-1)n=0;
    if(n<0)return;
    e.preventDefault();fs[n].focus();
  });
})();
