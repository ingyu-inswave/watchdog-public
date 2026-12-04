
(function(){
  if(!document.querySelector('[data-drag]'))return;
  var g=null;
  function dayw(t){return t.getBoundingClientRect().width/(+t.dataset.days||1)}
  function iso(t,day){
    var p=(t.dataset.start||'').split('-');
    var d=new Date(Date.UTC(+p[0],+p[1]-1,+p[2]+day));
    return isNaN(d)?'':d.toISOString().slice(0,10);
  }
  /* 칩은 트랙이 아니라 **뷰포트**에 띄운다(position:fixed, body 자식). 트랙은
     .trackwrap 의 overflow-x:auto 안이라, 트랙 안에 두면 창 오른쪽 끝에서
     글자가 잘려 목표 날짜를 못 읽는다(라이브 라운드 1 에서 실측). */
  function place(delta,x,y){
    var days=+g.track.dataset.days||1;
    g.moved.forEach(function(el){
      el.style.left=((+el.dataset.day+delta)*100/days).toFixed(2)+'%';
    });
    /* 막대의 오른쪽 끝이 곧 마감이다 — ◆(due)를 끄는 동안 막대가 안 따라오면
       화면이 "막대는 그대로인데 마감만 움직인다"고 거짓말한다. data-grow 는
       늘어날 막대의 key. */
    if(g.grow){
      var wpc=(+g.el.dataset.day+delta-(+g.grow.dataset.day))*100/days;
      g.grow.style.width=Math.max(wpc,0).toFixed(2)+'%';
    }
    g.tip.textContent=iso(g.track,+g.el.dataset.day+delta);
    g.tip.style.left=Math.min(Math.max(x,52),innerWidth-52)+'px';
    g.tip.style.top=Math.max(y-34,4)+'px';
  }
  document.addEventListener('pointerdown',function(e){
    if(g)return;
    /* 주 버튼만. 우클릭·가운데클릭이 드래그 상태로 들어가면 컨텍스트 메뉴가
       뜬 화면 위에 칩이 떠 있고, 그 메뉴를 닫는 경로엔 pointerup 이 없어
       상태(g)가 영구히 남는다 → 그 페이지에서 드래그가 통째로 막히고 칩
       노드가 샌다. 회복 수단이 새로고침뿐이라 사용자에겐 "그냥 안 먹는다"로
       보인다(독립 리뷰 I4). */
    if(e.button||e.isPrimary===false)return;
    var el=e.target.closest('[data-drag]');
    if(!el)return;
    var track=el.closest('.track');
    if(!track)return;
    var keys=(el.dataset.move||'').split(' ').filter(Boolean);
    var moved=[];
    keys.forEach(function(k){
      Array.prototype.forEach.call(track.querySelectorAll('[data-key]'),
        function(n){if(n.dataset.key===k)moved.push(n)});
    });
    if(!moved.length)moved=[el];
    var tip=document.createElement('i');
    tip.className='dragtip';
    document.body.appendChild(tip);
    var grow=el.dataset.grow
      ? track.querySelector('[data-key="'+el.dataset.grow+'"]') : null;
    g={el:el,track:track,moved:moved,tip:tip,x0:e.clientX,pid:e.pointerId,
       delta:0,w:dayw(track),grow:grow,
       /* 취소 복원용 원본 — place() 가 style.left 를 직접 쓰므로 되돌릴 값을
          여기서 챙긴다(취소는 저장도 새로고침도 안 한다). */
       left0:moved.map(function(n){return n.style.left}),
       growW0:grow?grow.style.width:''};
    el.classList.add('dragging');
    place(0,e.clientX,e.clientY);
    try{track.setPointerCapture(g.pid)}catch(_){}
    e.preventDefault();
  });
  document.addEventListener('pointermove',function(e){
    if(!g||e.pointerId!==g.pid)return;
    g.delta=g.w>0?Math.round((e.clientX-g.x0)/g.w):0;
    place(g.delta,e.clientX,e.clientY);
  });
  function cleanup(s){
    s.el.classList.remove('dragging');
    s.tip.remove();
  }
  function restore(s){
    s.moved.forEach(function(el,i){el.style.left=s.left0[i]});
    if(s.grow)s.grow.style.width=s.growW0;
  }
  function drop(e){
    if(!g||e.pointerId!==g.pid)return;
    var s=g;g=null;
    cleanup(s);
    /* 제자리 탭 — 저장도 reload 도 안 한다. **되돌리기는 명시적으로** 한다:
       "place(0) 이 원위치"는 서버와 JS 가 *다른 식으로* 같은 값을 낸다는 가정인데,
       막대 폭에선 두 식이 실제로 다르다(서버 `(span[1]-span[0])*100/days`,
       JS `(day+delta-grow.day)*100/days`). 오늘은 같은 값이지만 한쪽 렌더가
       바뀌면 탭 한 번이 폭을 조용히 바꾼다 — 이 파일이 다른 자리에서 금지하는
       '조용한 어긋남'이다(독립 리뷰 M3). plan._JS 기간 손잡이는 이미 이 꼴이다. */
    if(!s.delta){restore(s);return}
    var b='token='+encodeURIComponent(s.track.dataset.token)
      +'&field='+encodeURIComponent(s.el.dataset.field)
      +'&delta='+s.delta
      +(s.el.dataset.mid?'&mid='+encodeURIComponent(s.el.dataset.mid):'');
    fetch(s.el.dataset.url,{method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},body:b
    }).then(function(r){
      return r.text().then(function(t){
        if(!r.ok||t.trim()!=='ok')throw new Error(
          (t||'').replace(/<[^>]*>/g,' ').replace(/\s+/g,' ').trim()
            .slice(0,120)||r.status);
      });
    }).then(function(){location.reload()})
    .catch(function(err){
      alert('날짜를 저장하지 못했다 — 서버 값으로 되돌린다: '+err.message);
      location.reload();
    });
  }
  /* **취소는 저장이 아니다**(이슈 #149 — 달력 #148 독립 리뷰 C1 과 같은 배선).
     `pointercancel` 은 사용자가 손을 뗀 게 아니라 브라우저·OS 가 제스처를
     가져갔다는 뜻이다. `drop` 에 묶으면 마지막으로 계산된 delta 가 그대로
     저장된다 — 달력에서 실측한 트리거(네이티브 링크 드래그·OS 제스처·브라우저
     인계·기기 회전·전화 수신)는 폰에서 작은 집합이 아니고, 증상은 사용자가
     취소했다고 믿는 값이 조용히 바뀌는 **오기록**이다. 되돌리기만 하고
     새로고침도 안 한다(빼앗긴 제스처마다 페이지가 튀면 그게 더 시끄럽다). */
  function cancel(e){
    if(!g||e.pointerId!==g.pid)return;
    var s=g;g=null;
    cleanup(s);restore(s);
  }
  window.addEventListener('pointerup',drop);
  window.addEventListener('pointercancel',cancel);
  /* 포인터를 뺏겼는데 up/cancel 이 영영 안 오는 경로의 종료 신호.
     **우리가 잡은 노드(track)에서 잃은 것만** 종료로 친다.
     (이 주석이 네 배선 공통 정본 — REORDER_JS·plan._JS 가 여기를 가리킨다.)

     **실측**(2026-08-21 · 로드맵 마커 / 간트 기간·마감 / `/plan`·`/issues` 순서
     = 다섯 자리 × 데스크톱·폰 두 레인 = 10회): 드래그가 **살아 있는 동안엔
     0건**이고, 종료 직후 캡처 노드에서 1건 온다 — 그땐 상태(g)가 이미 비어
     no-op 다. 즉 이 핸들러는 오늘 아무 일도 안 한다. capture 를 pointerdown
     **안에서** 잡기 때문이다: 그 시점엔 터치의 암묵 캡처가 확정 전이라 옮겨도
     잃을 게 없다.

     그래도 두는 이유는 **미리 깔아 둔 가드**라서다(trip-wire 라고 부르지 마라 —
     걸려도 아무에게도 안 알린다). 달력은 문턱(6px) 뒤 pointermove 에서 잡아
     실제로 발화하는데, 거기서 타깃을 안 거른 형태가 드래그 *시작* 신호가 되어
     폰 저장을 통째로 죽였다(#148 실측 — 폰 레인 8건 동시 빨강, 마우스엔 암묵
     캡처가 없어 데스크톱은 초록). 이 화면들에 문턱을 넣어 capture 를 뒤로
     미루는 날 같은 자리가 열린다. 계약은 `tests/live/track-drag.mjs` 가
     **양방향**으로 쏘아 잰다(남의 노드에서 잃음 → 살아야 / 잡은 노드에서 잃음 →
     저장 없이 끝나야).

     **잔여 위험 하나**(독립 리뷰 M2): 어느 엔진이 blur 때 캡처를 실제로 놓아
     버리면 정상 드래그가 알림도 reload 도 없이 취소된다 — 사용자에겐 "그냥 안
     먹는다"로 보인다. 캡처를 잃은 뒤엔 `hasPointerCapture` 재확인이 무의미해
     코드로 막을 수단이 없다. 위 10회 0건이 오늘의 근거다. */
  window.addEventListener('lostpointercapture',function(e){
    if(g&&e.target===g.track)cancel(e);
  });
  /* 백스톱 — pointerup/cancel 이 삼켜지는 경로(컨텍스트 메뉴·포커스 탈취)가
     남아 있으면 상태(g)가 영구히 남아 드래그가 통째로 막힌다. 저장 없이
     제자리로 되돌린다: 여기 오는 드래그는 사용자가 끝낸 게 아니다. */
  function abort(){
    if(!g)return;
    var s=g;
    /* **포인터를 아직 잡고 있으면 드래그는 살아 있다.** 마커를 창 밖으로
       끌면 blur 가 오는 브라우저가 있어(390px 폰 뷰포트에서 실측: 창 오른쪽
       끝을 넘기는 순간 드래그가 조용히 취소돼 저장이 안 됐다), 이 백스톱이
       정상 드래그를 잡아먹었다. 창 끝을 넘겨 끄는 건 폰에서 자연스러운
       동작이라 그 자리를 막으면 기능이 안 먹는 것으로 보인다. */
    try{if(s.track&&s.track.hasPointerCapture(s.pid))return}catch(_){}
    g=null;
    s.el.classList.remove('dragging');
    s.tip.remove();
    location.reload();
  }
  window.addEventListener('contextmenu',abort);
  window.addEventListener('blur',abort);
})();
