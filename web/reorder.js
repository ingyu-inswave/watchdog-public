
(function(){
  var WDB=window.WD_BASE||'';
  var list=document.querySelector('[data-reorder]');
  if(!list)return;
  /* 완료 구획 — 「완료」 줄(이슈 #2344 판단 35, 완료 행은 싣지 않는다). 끄는 행이 그 줄 위로 오면 줄 안의 빈 `.rows` 로
     옮겨 그 자리에 세운다(놓으면 닫고 새로 그린다) */
  var box=document.querySelector('[data-drop="done"]');
  var boxrows=box?box.querySelector('.rows'):null;
  if(!boxrows)box=null;
  function rows(){return Array.prototype.slice.call(
    list.querySelectorAll('.row[data-rid]'))}
  function order(){return rows().map(function(r){return r.dataset.rid}).join(',')}
  function bucket(r){
    if(boxrows&&boxrows.contains(r))return 'done';
    var n=r.previousElementSibling;
    while(n){
      if(n.classList&&n.classList.contains('sect'))return n.dataset.sect||'';
      n=n.previousElementSibling;
    }
    return '';
  }
  var drag=null,before='',beforeb='',beforeprev=null,pid=null,lastY=0,sc=null;
  /* 취소 복원용 원본 자리 — place() 가 노드를 실제로 옮기므로, 되돌릴 곳을
     (부모, 다음 형제) 쌍으로 잡아 둔다. 드래그 중 움직이는 노드는 이 하나뿐
     이라 그 쌍이 취소 시점에도 유효하다. */
  var beforeparent=null,beforenext=null;
  /* 대기 구획 상위 N건 접이(#802). 손잡이는 행을 품지 않는 빈 details 이고 뒤 행은 CSS
     (`rankover`)로 숨는다 — 숨은 행은 좌표가 0 이라 place() 의 행 훑기가 전부 지나친다.
     그대로 두면 맨 끝(숨은 행 뒤)에 붙어 화면과 저장이 갈렸다(리뷰 Important 1: 56/56).
     접이가 닫혀 있으면 보이는 행 아래 어디에 놓든 **손잡이 바로 앞**(보이는 마지막
     자리)에 선다. 끄는 도중에 접이를 펴지 않는다 — 펴면 5,000px 넘게 자라 바로 아래
     완료 카드(지금은 「완료」 줄)가 화면 밖으로 밀려나 완료 드래그가 대기 20위로 떨어졌다(재리뷰
     Important 2). 21위 밑으로 놓으려면 접이를 먼저 펴라(보이는 대로 놓인다). */
  var fold=list.querySelector(':scope>details.rankmore'),foldopen0=false;
  function refold(){
    if(!fold)return;
    var n=parseInt(fold.dataset.after,10)||0;
    var ws=rows().filter(function(x){return x.parentNode===list&&bucket(x)==='wait';});
    for(var i=0;i<ws.length;i++)ws[i].classList.toggle('rankover',i>=n);
    if(ws.length>n&&fold.nextElementSibling!==ws[n])list.insertBefore(fold,ws[n]);
  }
  function place(y){
    if(!drag)return;
    if(box){
      var bb=box.getBoundingClientRect();
      /* 줄 **안**이 아니라 '줄 위쪽 경계를 지났으면' 완료다. 완료 줄은
         페이지의 마지막 요소라 그 아래는 여백과 하단 nav 뿐인데, 아래로
         자동 스크롤을 걸려면 손가락이 바로 그 화면 맨 아래에 있어야 한다 —
         엄밀히 줄 안일 것을 요구하면 끝까지 스크롤한 뒤 손을 떼는 자리가
         줄 밖(nav 위)이라 완료가 안 된다(폰 700px 실측). */
      if(y>=bb.top){
        if(boxrows.lastChild!==drag)boxrows.appendChild(drag);
        return;
      }
    }
    /* 예약 구획(이슈 #20018)은 놓는 자리가 아니다 — 머리까지는 진행 맨 끝이고(아래 `resv` 갈래), 행(`data-fixed`)은 건너뛰어
       대기 맨 위에 선다. */
    var kids=Array.prototype.slice.call(list.children).filter(function(n){
      return n!==drag&&n.classList&&
        ((n.classList.contains('row')&&!n.hasAttribute('data-fixed'))||n.classList.contains('sect'));
    });
    for(var i=0;i<kids.length;i++){
      var n=kids[i],b=n.getBoundingClientRect();
      if(y>b.bottom)continue;
      if(n.dataset.sect==='resv'){
        if(n.previousSibling!==drag)list.insertBefore(drag,n);
        return;
      }
      if(n.classList.contains('sect')){
        if(n.nextSibling!==drag)list.insertBefore(drag,n.nextSibling);
        return;
      }
      if(y<b.top+b.height/2){if(n!==drag)list.insertBefore(drag,n)}
      else{if(n.nextSibling!==drag)list.insertBefore(drag,n.nextSibling)}
      return;
    }
    if(fold&&!fold.open){if(fold.previousElementSibling!==drag)list.insertBefore(drag,fold);return;}
    if(list.lastChild!==drag)list.appendChild(drag);
  }
  function stopScroll(){if(sc){clearInterval(sc.t);sc=null}}
  function edge(y){
    var h=window.innerHeight,d=0;
    if(y<90)d=-Math.min(26,(90-y)/2.5);
    else if(y>h-90)d=Math.min(26,(y-(h-90))/2.5);
    if(!d){stopScroll();return}
    if(sc){sc.d=d;return}
    sc={d:d};
    /* 드래그가 끝났는데 인터벌만 남는 경로를 틱 안에서도 닫는다 —
       drop 이 안 불린 채 상태가 풀리면 화면이 계속 흐른다.
       **틱마다 place() 를 부르는 값은 재 봤다**: 33행짜리 목록(2422px)에서
       손가락을 가장자리에 대고 있으면 2.7초에 최대 스크롤 100% 에 닿는다 —
       4틱마다로 줄여도 같은 100% 라 얻는 게 없었다. 강제 리플로가 병목일
       거라는 짐작으로 성기게 만들지 마라(2026-08-21 양쪽 실측). */
    sc.t=setInterval(function(){
      if(!drag){stopScroll();return}
      window.scrollBy(0,sc.d);place(lastY);
    },16);
  }
  function start(e){
    /* 우클릭·보조 포인터로는 안 잡는다(plan.py 의 자기 드래그와 같은 가드) —
       자동 스크롤이 붙은 뒤로는 이게 화면이 흐르는 사고가 된다. */
    if(drag||e.button||e.isPrimary===false)return;
    var h=e.target.closest('.drag-h');
    if(!h)return;
    /* 필터가 걸린 동안(`data-wd-filtering` — web/rowfind.js)은 끌지 않는다 — 숨은 행은 좌표가 0 이라 지나쳐져 놓은 자리가 보이는 다음 행 앞이
       아니라 숨은 행들 뒤가 된다(이슈 #20485). 손잡이는 흐리게 서 있고(shell.css) 누르면 이유를 읽어 준다. 글을 지우면 되돌아온다 */
    if(list.closest&&list.closest('[data-wd-filtering]')){say('필터를 지우면 끌 수 있다');return;}
    drag=h.closest('.row');
    if(!drag)return;
    before=order();beforeb=bucket(drag);beforeprev=drag.previousElementSibling;
    beforeparent=drag.parentNode;beforenext=drag.nextElementSibling;
    foldopen0=fold?!!fold.open:false;
    pid=e.pointerId;lastY=e.clientY;
    drag.classList.add('dragging');
    list.classList.add('dnd');
    if(box)box.classList.add('dnd');
    try{list.setPointerCapture(pid)}catch(_){}
    e.preventDefault();
  }
  list.addEventListener('pointerdown',start);
  /* capture 를 잡으면 이동은 list 로 오고 거기서 window 로 버블한다. 못 잡은
     엔진에서도 window 는 받는다 — 그래서 window 하나면 두 경우가 다 산다. */
  window.addEventListener('pointermove',function(e){
    if(!drag||e.pointerId!==pid)return;
    lastY=e.clientY;
    edge(lastY);
    place(lastY);
  });
  /* send() 가 reload 경로(성공 뒤 다시 그리기·409 취소·에러 되돌림)를 타면 선다 —
     대기 중인 chain 링크가 이 뒤에도 또 send() 를 부르면 곧 사라질 페이지에 중복
     alert 를 띄우거나, "되돌린다"고 말해 놓고 바로 그 순서를 다시 저장하는 꼴이
     난다(리뷰 Minor 3). move() 의 chain 콜백이 이 값을 본다. */
  var reloading=false;
  function send(el,ids,to,ok2){
    var body='token='+encodeURIComponent(list.dataset.token)+'&ids='+ids;
    if(to)body+='&to='+encodeURIComponent(to)
      +'&sid='+encodeURIComponent(el.dataset.sid||'');
    if(ok2)body+='&confirm=1';
    /* 상태별 목록(`data-pin-carry`)만 고정 구획 차례도 옮기게 한다(이슈 #20011) — `/plan` 예측 큐는 이 표식이 없다 */
    if(list.hasAttribute('data-pin-carry'))body+='&pin=1';
    return fetch(WDB+'/issues/reorder',{method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body:body
    }).then(function(r){
      return r.text().then(function(t){
        t=(t||'').trim();
        if(r.status===409&&t.indexOf('confirm:')===0){
          if(window.confirm(t.slice(8)))return send(el,ids,to,1);
          reloading=true;location.reload();return false;
        }
        if(!r.ok||t!=='ok')throw new Error(t.slice(0,120)||r.status);
        /* 구획이 바뀌었거나 저장 뒤 다시 그리는 화면(#780 D11, /plan) */
        if(to||list.hasAttribute('data-reorder-reload')){reloading=true;location.reload();return false;}
        return true;
      });
    }).catch(function(err){
      alert('옮긴 자리를 저장하지 못했다 — 서버 순서로 되돌린다: '+err.message);
      reloading=true;location.reload();return false;
    });
  }
  function finish(){
    var el=drag;
    drag=null;pid=null;
    stopScroll();
    el.classList.remove('dragging');
    list.classList.remove('dnd');
    if(box)box.classList.remove('dnd');
    return el;
  }
  /* **취소는 저장이 아니다**(이슈 #149). `pointercancel` 은 손을 뗀 게 아니라
     브라우저·OS 가 제스처를 가져갔다는 뜻인데, `drop` 에 묶여 있으면 끌던
     도중의 자리가 그대로 `/issues/reorder` 로 나간다 — 완료 구획 위를 지나던
     중이었으면 **취소 한 번이 이슈를 완료로 만든다**. 아무것도 안 보내고
     원래 자리로 되돌린다. */
  function undo(el){
    if(!beforeparent)return;
    if(el.parentNode!==beforeparent||el.nextElementSibling!==beforenext)
      beforeparent.insertBefore(el,beforenext);
    if(fold&&!foldopen0)fold.open=false;
  }
  function cancel(e){
    if(!drag||e.pointerId!==pid)return;
    undo(finish());
  }
  /* `beforeparent`/`beforenext` 는 `finish()` 에서 **안 비운다** —
     `undo(finish())` 라 finish 가 먼저 돌고, 거기서 비우면 `undo` 의
     `if(!beforeparent)return` 가드에 걸려 복원이 통째로 안 된다(독립 리뷰 M6 을
     그대로 적용하면 그 회귀가 난다). 남는 건 DOM 참조 둘이고 다음 드래그가
     덮어쓴다. */
  function drop(e){
    if(!drag||e.pointerId!==pid)return;
    var el=finish();
    var now=order(),nb=bucket(el);
    var moved=nb!==beforeb;
    refold();
    if(now===before&&!moved){
      if(fold&&!foldopen0)fold.open=false;
      /* 서버로 보낼 게 없는데 **DOM 은 움직였다** — 예전 완료 접이 카드 안에서만
         옮긴 경우가 그랬다(그 카드는 rank 컨테이너가 아니라 order() 가 안 셌다 —
         카드가 「완료」 줄로 접힌 뒤로는 끌 완료 행이 없지만 그물로 남긴다).
         그냥 두면 화면은 새 순서, DB 는 옛 순서인데 알림도 새로고침도 없다.
         서버 순서를 도로 그린다(조용한 어긋남 금지 — 이 파일의 기존 규칙). */
      if(el.previousElementSibling!==beforeprev)location.reload();
      return;
    }
    if(moved&&!nb){
      /* 구획은 바뀌었는데 목표를 못 읽었다 — 오늘은 도달 불가지만(드래그가
         켜지면 소제목 셋이 항상 그려진다) 그 도달 불가가 렌더 한 줄에만
         걸려 있다. 순서만 저장하고 조용히 어긋나느니 되그린다. */
      location.reload();return;
    }
    send(el,now,moved?nb:'',0);
  }
  window.addEventListener('pointerup',drop);
  window.addEventListener('pointercancel',cancel);
  /* 포인터를 뺏겼는데 up/cancel 이 영영 안 오는 경로의 종료 신호.
     **우리가 잡은 노드(list)에서 잃은 것만** 종료로 친다.
     (이 주석이 세 배선 공통 정본 — `plan._JS` 둘이 여기를 가리킨다.)

     **실측**(2026-08-21 · 로드맵 마커 / 간트 기간·마감 / `/plan`·`/issues` 순서
     = 다섯 자리 × 데스크톱·폰 두 레인 = 10회): 드래그가 **살아 있는 동안엔
     0건**이고, 종료 직후 캡처 노드에서 1건 온다 — 그땐 상태가 이미 비어
     no-op 다. 즉 이 핸들러는 오늘 아무 일도 안 한다. capture 를 pointerdown
     **안에서** 잡기 때문이다: 그 시점엔 터치의 암묵 캡처가 확정 전이라 옮겨도
     잃을 게 없다.

     그래도 두는 이유는 **미리 깔아 둔 가드**라서다(trip-wire 라고 부르지 마라 —
     걸려도 아무에게도 안 알린다). 달력은 문턱(6px) 뒤 pointermove 에서 잡아
     실제로 발화하는데, 거기서 타깃을 안 거른 형태가 드래그 *시작* 신호가 되어
     폰 저장을 통째로 죽였다(#148 실측 — 폰 레인 8건 동시 빨강, 마우스엔 암묵
     캡처가 없어 데스크톱은 초록). 이 화면들에 문턱을 넣어 capture 를 뒤로
     미루는 날 같은 자리가 열린다. 계약은 `tests/live/track-drag.mjs` 가
     **양방향**으로 쏘아 쟀다(남의 노드에서 잃음 → 살아야 / 잡은 노드에서 잃음 →
     저장 없이 끝나야). 그 절은 로드맵 마커를 겨눴다 — 로드맵이 걷혀(#2348 판 3)
     남은 배선으로 옮겨 재는 일이 남았다.

     **잔여 위험 하나**(독립 리뷰 M2): 어느 엔진이 blur 때 캡처를 실제로 놓아
     버리면 정상 드래그가 알림도 reload 도 없이 취소된다 — 사용자에겐 "그냥 안
     먹는다"로 보인다. 캡처를 잃은 뒤엔 `hasPointerCapture` 재확인이 무의미해
     코드로 막을 수단이 없다. 위 10회 0건이 오늘의 근거다.

     **여기엔 contextmenu/blur `abort()` 백스톱이 없다**(간트 마감 놓기엔 있다).
     일부러 안 넣었다: 그 백스톱은 `hasPointerCapture` 가 참이면 즉시 되돌아가게
     돼 있어(#141 이 지불한 가드 — 없으면 창 밖으로 끄는 정상 드래그를 잡아먹는다)
     실제로 일하는 경우가 **캡처를 잃은 상태**뿐인데, 그 경로는 바로 위
     `lostpointercapture` 가 이미 받는다. 대칭을 위해 넣으면 코드만 늘고 재는
     방법이 없다(독립 리뷰 M7 검토 결과). */
  window.addEventListener('lostpointercapture',function(e){
    if(drag&&e.target===list)cancel(e);
  });
  /* 키·버튼 옮기기(#780 3d). 구획은 드래그의 drop 판정과 같은 것이라 bucket() 을
     그대로 쓴다(중복 안 둔다, 리뷰 Minor 1) — move()/sync() 가 받는 행은 늘 list
     의 직계 자식이라(각 호출부의 parentNode===list 가드) bucket() 의 「완료」 줄
     (boxrows) 분기는 여기선 안 탄다. */
  function peers(r){
    var s=bucket(r);
    return rows().filter(function(x){return x.parentNode===list&&bucket(x)===s;});
  }
  var live=null,chain=Promise.resolve();
  function say(t){
    if(!live){live=document.createElement('div');live.className='srlive';
      live.setAttribute('aria-live','polite');document.body.appendChild(live);}
    live.textContent='';setTimeout(function(){live.textContent=t;},30);
  }
  function focusRow(r){
    var a=r.querySelector('.row-name a[href]')||r.querySelector('a[href]');
    (a||r).focus({preventScroll:true});
    r.scrollIntoView({block:'nearest'});
  }
  function move(r,dir){
    if(!r||!r.dataset||!r.dataset.rid||r.parentNode!==list)return;
    var ps=peers(r),i=ps.indexOf(r),n=ps.length,j=i;
    if(dir==='up')j=i-1;else if(dir==='down')j=i+1;
    else if(dir==='top')j=0;else if(dir==='bottom')j=n-1;
    if(j<0||j>=n||j===i){say(dir==='up'||dir==='top'?'맨 위':'맨 아래');return;}
    list.insertBefore(r,j<i?ps[j]:ps[j].nextSibling);
    /* 접이 경계를 넘어 내려가면 편다 — 안 펴면 옮긴 행이 손잡이 아래 제자리에 선 채
       두 번째부터는 눈에 보이는 이동이 없다(리뷰 Minor). */
    if(fold&&!fold.open&&bucket(r)==='wait'&&j>=(parseInt(fold.dataset.after,10)||0))fold.open=true;
    refold();
    /* 옮긴 행의 메뉴가 열려 있었으면 닫는다 — 새 자리의 disabled 를 다시 재지
       않으면 옛 자리 기준의 낡은 값이 남는다(리뷰 Minor 2). */
    var od=r.querySelector('details.rowmenu[open]');
    if(od)od.removeAttribute('open');
    focusRow(r);   /* DOM 에서 옮기면 안에 있던 포커스가 풀린다 — 바로 되돌린다 */
    if(list.hasAttribute('data-reorder-reload')){
      try{sessionStorage.setItem('kbd.focusRid',r.dataset.rid);}catch(_){}
    }
    /* 연타가 순서를 뒤섞지 않게 차례로 보낸다 — 보낼 때의 DOM 순서가 곧 최종 순서다.
       reloading 이 이미 섰으면(앞선 링크가 reload 경로를 탔다) 더 보내지 않는다 —
       곧 사라질 페이지에 중복 alert 나 뒤늦은 저장을 남기지 않는다(리뷰 Minor 3). */
    chain=chain.then(function(){return reloading?false:send(r,order(),'',0);}).then(function(ok){
      if(ok)say(n+'개 중 '+(peers(r).indexOf(r)+1)+'번째');
    });
  }
  function sync(d){
    var r=d.closest('.row[data-rid]');if(!r||r.parentNode!==list)return;
    var ps=peers(r),i=ps.indexOf(r),last=ps.length-1;
    d.querySelectorAll('button[data-mv]').forEach(function(b){
      var m=b.dataset.mv;
      b.disabled=((m==='up'||m==='top')&&i<=0)||((m==='down'||m==='bottom')&&i>=last);
    });
  }
  document.addEventListener('click',function(e){
    var b=e.target.closest&&e.target.closest('button[data-mv]');
    if(!b||b.disabled)return;
    var r=b.closest('.row[data-rid]');if(!r||r.parentNode!==list)return;
    e.preventDefault();
    var d=b.closest('details.rowmenu');if(d)d.removeAttribute('open');
    move(r,b.dataset.mv);
  });
  /* 다시 그린 뒤 키로 옮긴 행에 포커스를 되돌린다(#780 D11). data-reorder-reload
     목록(/plan)은 send() 가 늘 reload 라 move() 의 say() 가 못 뜬다 — 새 서버
     순서를 막 읽은 지금이 그 알림을 대신 낼 자리다(controller rulings 2). */
  try{
    var fr=sessionStorage.getItem('kbd.focusRid');
    if(fr){
      sessionStorage.removeItem('kbd.focusRid');
      var fx=/^\d+$/.test(fr)&&list.querySelector('.row[data-rid="'+fr+'"]');
      if(fx){
        focusRow(fx);
        var ps=peers(fx);
        say(ps.length+'개 중 '+(ps.indexOf(fx)+1)+'번째');
      }
    }
  }catch(_){}
  window._reorder={move:move,sync:sync};
})();
