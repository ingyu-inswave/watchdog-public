
(function(){
  var grid=document.querySelector('[data-slotgrid]');
  if(!grid)return;
  var g=null,THRESH=6,SLOT=30,SEQ=0;
  function minAt(day,y){
    var r=day.getBoundingClientRect();
    var o=+day.querySelector('[data-slotcell]').dataset.open;
    var c=+day.querySelector('[data-slotcell]').dataset.close;
    var f=Math.min(1,Math.max(0,(y-r.top)/Math.max(1,r.height)));
    var m=o+f*(c-o);
    return Math.max(0,Math.min(1440,Math.round(m/SLOT)*SLOT));
  }
  function dayAt(x,y){
    var el=document.elementFromPoint(x,y);
    return el?el.closest('[data-day]'):null;
  }
  function iso(day,min){
    var h=('0'+Math.floor(min/60)).slice(-2),m=('0'+(min%60)).slice(-2);
    return day+'T'+h+':'+m+':00+09:00';
  }
  document.addEventListener('pointerdown',function(e){
    if(g||e.button||e.isPrimary===false)return;
    var hnd=e.target.closest?e.target.closest('.hnd[data-edge]'):null;
    var blk=e.target.closest?e.target.closest('[data-slot]'):null;
    var cell=e.target.closest?e.target.closest('[data-slotcell]'):null;
    var day=e.target.closest?e.target.closest('[data-day]'):null;
    if(!day)return;
    if(blk){
      g={mode:hnd?'resize':'move',edge:hnd?hnd.dataset.edge:'',el:blk,day:day,
         grid:grid,pid:e.pointerId,x0:e.clientX,y0:e.clientY,
         s0:blk.dataset.start,e0:blk.dataset.end,live:false};
    }else if(cell&&e.pointerType!=='touch'){
      /* **빈 슬롯 생성은 마우스·펜 전용이다**(#148 Task 13). `data-slotcell`
         은 그 날짜 칸 **전체**를 덮는 조상이라, 여길 끌 수 있게 만들려면
         조상에 touch-action:none 을 걸어야 하는데 그러면 시간 그리드의
         세로 스크롤이 통째로 죽는다(월 그리드가 #145 에서 이미 밟은 조상
         함정과 같다). 그래서 터치에서는 이 손짓 자체를 시작하지 않는다 —
         `g` 를 안 만들면 브라우저가 그 스와이프를 그대로 스크롤로 가져간다. */
      g={mode:'new',el:null,day:day,grid:grid,pid:e.pointerId,
         x0:e.clientX,y0:e.clientY,m0:minAt(day,e.clientY),live:false};
    }
    /* 문턱 아래면 이건 드래그가 아니라 탭이다 — 기본 동작은 승격될 때만 뺏는다. */
  });
  function begin(){
    g.live=true;
    /* touch-action:none 은 이제 `cal_grid.CSS` 의 `.blk[data-slot]` 정적
       규칙이 진다 — 여기서 JS 로 또 걸면 이중 배선이고, 애초에 이 대입은
       **늦다**: 컴포지터는 touchstart 시점의 정적 값으로 스크롤 여부를
       이미 정해서, 문턱을 넘긴 뒤(pointermove 안, 지금 이 자리)의 대입은
       그 판정에 안 닿는다(#148 Task 13 라이브 게이트 실측). */
    if(g.el)g.el.classList.add('dragging');
    /* capture 는 끄는 요소가 아니라 **안정 노드**(그리드)에 건다 — 블록이
       다시 그려져도 잡은 포인터가 살아 있다. */
    try{g.grid.setPointerCapture(g.pid)}catch(_){}
    g.seq=++SEQ;
    (function(q){requestAnimationFrame(function(){edge(q)})})(g.seq);
  }
  /* **가장자리 자동 스크롤은 화면이 스스로 져야 한다.** 시간 그리드는 하루치가
     한 화면에 안 든다 — 09시 블록을 18시로 끌려면 손가락이 화면 밖으로 나가야
     하고, 브라우저는 그때 아무것도 안 해 준다(월 그리드가 폰에서 그랬던 자리).
     rAF 한 판만 돌리고 드래그가 끝나면 스스로 멈춘다(seq 로 세대를 가른다). */
  function edge(seq){
    if(!g||g.seq!==seq||!g.live)return;
    var box=grid.getBoundingClientRect(),M=48,STEP=14;
    if(g.y!=null){
      if(g.y<box.top+M)grid.scrollTop-=STEP;
      else if(g.y>box.bottom-M)grid.scrollTop+=STEP;
    }
    requestAnimationFrame(function(){edge(seq)});
  }
  document.addEventListener('pointermove',function(e){
    if(!g||e.pointerId!==g.pid)return;
    g.y=e.clientY;
    if(!g.live){
      if(Math.abs(e.clientX-g.x0)+Math.abs(e.clientY-g.y0)<THRESH)return;
      begin();
    }
    e.preventDefault();
    var day=dayAt(e.clientX,e.clientY)||g.day;
    g.day=day;g.min=minAt(day,e.clientY);
    if(g.mode==='new'){
      var a=Math.min(g.m0,g.min),b=Math.max(g.m0,g.min);
      if(b===a)b=a+SLOT;
      g.pend={day:day.dataset.day,start:a,end:b};
    }else{
      g.pend={day:day.dataset.day,min:g.min};
    }
  },{passive:false});
  function save(){
    if(!g.pend)return;
    var p=g.pend,body,url;
    if(g.mode==='new'){
      var ttl=prompt('제목을 입력하세요(취소하면 임시 제목으로 저장)','');
      url=(window.WD_BASE||'')+'/calendar/event/new';
      body='day='+encodeURIComponent(p.day)
          +'&start='+encodeURIComponent(iso(p.day,p.start))
          +'&end='+encodeURIComponent(iso(p.day,p.end));
      /* 손짓은 여기(pointerup 뒤 drop→save)에서 이미 끝나 있다 — prompt 가
         막아서는 것은 다음 프레임뿐이라 드래그 자체를 끊지 않는다(독립 리뷰
         I5). 취소·빈 값은 서버 기본값(`(제목 없음)`)이 그대로 산다. */
      if(ttl)body+='&title='+encodeURIComponent(ttl);
    }else{
      var s=g.s0,e2=g.e0,len=0;
      if(g.mode==='move'){
        len=(Date.parse(e2)-Date.parse(s))/60000;
        var mv=p.min;
        /* **자정을 넘기지 않게 시작을 당긴다**(독립 리뷰 I2 — 실측
           `2026-08-24T24:00:00+09:00` 는 `_parse_ts` 가 거절해 저장이 매번
           조용히 실패했다). 끝을 24:00 으로 자르는 대신 **시작 쪽을 당기는
           쪽을 골랐다** — 끝을 자르면 사용자가 끌던 길이(1시간짜리를
           30분으로)가 화면 밖에서 바뀌고, 그 변형이 저장 계약(길이 불변,
           위치만 이동)에 없다. 시작을 당기면 하루 안에서 위치만 밀리고
           길이는 그대로다 — 자정 근처로 끌 때 "내가 놓은 자리보다 조금
           이르게 붙는다"는 체감이 남지만, 그게 "저장이 매번 조용히 실패한다"
           보다 훨씬 낫다. */
        if(mv+len>1439)mv=Math.max(0,1439-len);
        s=iso(p.day,mv);e2=iso(p.day,mv+len);
      }else if(g.edge==='s'){s=iso(p.day,p.min);}
      else{e2=iso(p.day,p.min);}
      url=(window.WD_BASE||'')+'/calendar/event/move';
      body='id='+encodeURIComponent(g.el.dataset.slot)
          +'&start='+encodeURIComponent(s)+'&end='+encodeURIComponent(e2);
    }
    var tok=(document.querySelector('[data-token]')||{dataset:{}}).dataset.token||'';
    /* **실패를 삼키지 않는다**(독립 리뷰 I2) — 이전엔 'ok' 가 아니면 아무
       일도 안 해, 400/403/500/네트워크 오류가 '성공했지만 화면에 안 보임'과
       구분이 안 됐다. 같은 페이지의 배치판 하네스(`calendar_page._JS`)가
       이미 쓰는 계약(응답 본문을 사유로 alert + reload)을 그대로 따른다. */
    fetch(url,{method:'POST',headers:{'Content-Type':
      'application/x-www-form-urlencoded','X-Watchdog-Token':tok},
      body:body+'&token='+encodeURIComponent(tok)})
      .then(function(r){
        return r.text().then(function(t){
          if(!r.ok||t.trim()!=='ok')throw new Error(
            (t||'').replace(/<[^>]*>/g,' ').replace(/\s+/g,' ').trim()
              .slice(0,120)||r.status);
        });
      })
      .then(function(){location.reload()})
      .catch(function(err){
        alert('일정을 저장하지 못했다 — 서버 값으로 되돌린다: '+err.message);
        location.reload();
      });
  }
  function cleanup(){
    if(g&&g.el){g.el.classList.remove('dragging');}
    try{g&&g.grid.releasePointerCapture(g.pid)}catch(_){}
    g=null;
  }
  /* 드래그가 실제로 살아 있었다면(문턱을 넘었다면), 이 pointerup 뒤에
     브라우저가 합성해 내는 click 이 하나 따라온다(마우스). 그 click 은
     **이 함수를 포함해 모든 pointerup 리스너가 끝난 뒤에야** 디스패치되므로,
     cleanup() 이 이미 벗긴 .dragging 클래스는 그 click 이 뜰 때는 없다 —
     클래스로 걸러내려는 쪽(PEEK_JS)은 볼 게 없다. e.preventDefault() 를
     pointerup 에 걸어도 마우스에서는 뒤따르는 click 이 취소되지 않는다
     (터치는 pointermove 의 preventDefault 로 합성 click 자체가 안 생겨
     이 문제가 없다 — 그래서 폰에서는 초록, 데스크톱에서만 샜다). 그래서
     click 을 소스에서 직접, 딱 한 번만 삼킨다. */
  function swallowNextClick(){
    function eat(e){
      e.stopPropagation();e.preventDefault();
      window.removeEventListener('click',eat,true);clearTimeout(t);
    }
    window.addEventListener('click',eat,true);
    /* click 이 끝내 안 오면(환경마다 합성 여부가 다르다) 리스너가 남아
       다음 진짜 클릭을 삼키지 않도록 스스로 치운다. */
    var t=setTimeout(function(){window.removeEventListener('click',eat,true)},500);
  }
  function drop(e){
    if(!g||e.pointerId!==g.pid)return;
    var live=g.live;
    if(live)save();
    cleanup();
    if(live){
      e.preventDefault();
      /* 터치는 애초에 짝 click 이 안 온다 — pointermove 의 preventDefault 가
         합성 click 자체를 막는다(원래 결함이 폰을 안 건드린 이유가 바로
         이거다). 거기서 이 리스너를 걸면 삼킬 자기 click 이 없으니 그냥
         열린 채로 다음 탭(다른 블록을 peek 하려는 손짓)을 대신 삼킨다 —
         그래서 짝 click 이 실제로 뒤따르는 포인터 타입에만 건다. */
      if(e.pointerType!=='touch')swallowNextClick();
    }
  }
  window.addEventListener('pointerup',drop);
  /* **취소 네 경로는 아무것도 저장하지 않는다.** `pointercancel` 을 저장에
     묶으면 손을 뗀 적 없는 드래그가 마지막 칸을 저장한다(#148 리뷰 C1).
     네 경로(pointercancel·contextmenu·blur·Escape)가 전부 이 한 함수로
     간다 — `cancel` 은 pointerId 로 남의 포인터를 거르지만, contextmenu·
     blur·Escape 는 포인터 이벤트가 아니거나 인자 없이 부르므로 그 경우엔
     거를 pointerId 자체가 없다 — 그때는 그냥 취소한다(안 그러면 그 세
     경로에서 드래그가 영영 안 끝난다). */
  function cancel(e){
    if(!g)return;
    if(e&&e.pointerId!==undefined&&e.pointerId!==g.pid)return;
    cleanup();
  }
  window.addEventListener('pointercancel',cancel);
  window.addEventListener('contextmenu',cancel);
  window.addEventListener('blur',cancel);
  document.addEventListener('keydown',function(e){
    if(e.key==='Escape')cancel();
  });
  document.addEventListener('dragstart',function(e){
    if(e.target.closest&&e.target.closest('[data-slot]'))e.preventDefault();
  });
})();
