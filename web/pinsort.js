/* 고정 구획 정렬 손잡이(이슈 #20011) — 차례별 보기 맨 위 고정 구획(`[data-pinsort]`, flow_view.render_list)의 행
   (`[data-pin-iid]`)을 손잡이(행 바로 안의 `.drag-h`)로 끌어 차례를 바꾼다. 놓았을 때 차례가 바뀌었으면 `POST /issues/pin-order`(token = 구획 data-token, ids = 행
   data-pin-iid 차례)로 `pin_rank` 만 저장한다(rank 불변 — issues.handle_pin_order).

   - 문서 위임이다: 30초 조각 갱신(flow.js)이 목록을 통째로 갈아도 산다. 끄는 동안과 놓은 뒤 저장 응답이 올 때까지 구획에
     `dnd` 가 서고 flow.js 의 busy() 가 그것을 보고 갱신을 미룬다 — 놓기 전에 떠난 30초 조각이 놓은 뒤 도착해 옛 차례를 다시
     그리지 않게. 그래도 끄는 도중 행이 문서에서 빠졌으면(거르기 칸의 강제 받기) 저장하지 않고 버린다.
   - 캡처가 실패해 up/cancel 이 영영 안 온 끌기는 다음 pointerdown 이 먼저 거둔다(되돌림) — 안 거두면 `dnd` 가 30초 갱신을
     영영 막고 다음 끌기도 안 잡힌다.
   - 성공 판정은 상태코드 + 본문 'ok'(reorder.js 와 같은 계약 — 이 앱은 오류도 200 HTML 로 낸다). 실패는 알리고 새로고침해
     서버 차례를 다시 그린다(화면과 DB 가 어긋난 채 성공처럼 보이지 않게).
   - `pointercancel` 은 저장이 아니다(reorder.js 의 이슈 #149 계약) — 브라우저·OS 가 손짓을 가져간 것이라 원래 자리로 되돌린다.
   - 마우스·터치 둘 다 pointer events 로 받는다. 손잡이는 `.drag-h` 라 밀기·길게 누르기(web/swipe.js, web/sheet.js OWNED)는
     거기서 시작하지 않는다. 키보드 대체는 Alt+↑↓(Shift 를 더하면 묶음 끝) — keys.js 가 `window._pinsort.move(행, 'up'|'down'|'top'|'bottom')` 을 부르고,
     행이 든 묶음 안에서만 옮기며(끝에서는 아무 일 없다) 끌기와 같은 저장·`dnd` 를 쓴다(이슈 #20361).
   - 흐름 화면의 행·카드 이름(셸 CSS 의 흐름 절)은 쓰지 않고 data 표식으로만 찾는다 — 그 이름은 흐름 화면 한 곳에만 산다
     (tests/test_flow_view.py 이름 겹침 그물).
   - 행 바로 뒤 펼친 자리(`[data-rel-of]`, 행 칸 aria-controls 가 그 id — 이슈 #20284)는 행과 한 덩이로 옮긴다 — 행만 옮기면 자리가
     이웃 행 뒤에 남아 그 행 칸이 남의 관련 이슈를 연다. */
(function(){
  if(window._pinsort)return;
  window._pinsort={};
  var WDB=window.WD_BASE||'';
  var drag=null,rel=null,sec=null,box=null,pid=null,before='',home=null,homeNext=null;
  function rows(b){return Array.prototype.slice.call((b||box).querySelectorAll(':scope>[data-pin-iid]'));}
  function order(b){return rows(b).map(function(r){return r.getAttribute('data-pin-iid');}).join(',');}
  /* 행의 펼친 자리 — 바로 뒤 형제이고 행 칸이 가리키는 것만(없으면 null) */
  function relOf(r){
    var c=r.querySelector(':scope>[aria-controls]'),a=r.nextElementSibling;
    return c&&a&&a.hasAttribute('data-rel-of')&&a.id===c.getAttribute('aria-controls')?a:null;
  }
  function tail(r){return relOf(r)||r;}
  /* 행과 그 자리를 ref 앞으로(ref 가 null 이면 끝으로) */
  function move(ref){box.insertBefore(drag,ref);if(rel)box.insertBefore(rel,drag.nextSibling);}
  /* 손가락 y 에 맞춰 같은 카드(행의 부모) 안 형제 행 사이로 옮긴다 — 행 가운데보다 위면 그 앞, 아니면 다음 행으로 */
  function place(y){
    var ks=rows().filter(function(r){return r!==drag;});
    for(var i=0;i<ks.length;i++){
      var b=ks[i].getBoundingClientRect();
      if(y<b.top+b.height/2){if((rel||drag).nextElementSibling!==ks[i])move(ks[i]);return;}
    }
    var last=ks[ks.length-1];
    if(last&&tail(last).nextElementSibling!==drag)move(tail(last).nextSibling);
  }
  /* keep: 구획의 `dnd` 를 남긴다 — 저장(send)이 끝날 때 뗀다 */
  function finish(keep){
    var el=drag;
    if(el)el.classList.remove('dragging');
    if(sec&&!keep)sec.classList.remove('dnd');
    drag=null;rel=null;pid=null;
    return el;
  }
  document.addEventListener('pointerdown',function(e){
    if(e.button||e.isPrimary===false)return;
    if(drag)cancel({pointerId:pid});                      /* 앞 끌기의 끝(up/cancel)을 못 받았다 — 되돌리고 새로 잡는다 */
    var h=e.target.closest&&e.target.closest('[data-pinsort] [data-pin-iid]>.drag-h');
    if(!h)return;
    var r=h.parentNode;
    if(!r)return;
    drag=r;rel=relOf(r);sec=h.closest('[data-pinsort]');box=r.parentNode;
    home=box;homeNext=(rel||r).nextElementSibling;before=order();pid=e.pointerId;
    r.classList.add('dragging');sec.classList.add('dnd');
    /* 캡처는 손잡이가 아니라 안정 노드(행의 부모 카드)에 건다 — place() 가 행을 옮기면 캡처 대상이 트리에서 잠깐 빠지고, 그 순간
       캡처를 푸는 엔진이 있다(reorder.js 리뷰 I2 와 같은 이유) */
    try{box.setPointerCapture(pid);}catch(_){}
    e.preventDefault();
  });
  document.addEventListener('pointermove',function(e){
    if(!drag||e.pointerId!==pid)return;
    if(!drag.isConnected){finish();return;}
    place(e.clientY);
  });
  /* 저장은 한 번에 하나씩 — 키를 누르고 있으면(Alt+↓ 반복) 요청이 겹치는데, 서버가 뒤바뀐 차례로 받으면 저장된 차례가 화면과 달라지고 다음
     30초 갱신이 옛 차례를 보인다. 요청이 나가 있는 동안 온 저장은 최신 것 하나만 `queued` 에 두었다가 응답이 오면 보낸다(앞 차례들은 건너뛴다).
     실패는 한 번만 알리고 새로고침한다 — 줄 선 것은 버린다(새로고침이 서버 차례를 다시 그린다) */
  var busy=false,queued=null;
  function send(ids,tok,s){
    if(busy){queued=[ids,tok,s];return Promise.resolve();}
    busy=true;
    return fetch(WDB+'/issues/pin-order',{method:'POST',credentials:'same-origin',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body:'token='+encodeURIComponent(tok)+'&ids='+encodeURIComponent(ids)
    }).then(function(r){
      return r.text().then(function(t){
        t=(t||'').trim();
        if(!r.ok||t!=='ok')throw new Error(t.slice(0,120)||r.status);
      });
    }).then(function(){
      busy=false;
      var q=queued;queued=null;
      if(q){
        if(q[2]!==s)s.classList.remove('dnd');
        return send(q[0],q[1],q[2]);
      }
      s.classList.remove('dnd');
      if(window._wfRefreshSoft)window._wfRefreshSoft();   /* 저장 전에 떠난 받기가 옛 차례로 덮지 못하게(flow.js) */
    },function(err){
      busy=false;
      if(queued)queued[2].classList.remove('dnd');
      queued=null;
      s.classList.remove('dnd');
      alert('고정 차례를 저장하지 못했다 — 서버 차례로 되돌린다: '+err.message);
      location.reload();
    });
  }
  function drop(e){
    if(!drag||e.pointerId!==pid)return;
    var s=sec,el=finish(true);
    var now=el.isConnected&&s.isConnected?order():before;   /* 끄는 사이 목록이 갈렸으면 새 목록이 서버 차례다 */
    if(now===before){s.classList.remove('dnd');return;}
    send(now,s.getAttribute('data-token')||'',s);
  }
  function cancel(e){
    if(!drag||e.pointerId!==pid)return;
    var a=rel,el=finish();
    if(el.isConnected&&home&&(el.parentNode!==home||(a||el).nextElementSibling!==homeNext)){
      home.insertBefore(el,homeNext);
      if(a&&a.isConnected)home.insertBefore(a,el.nextSibling);
    }
  }
  /* 키보드 — 행을 묶음 안에서 up·down 한 칸, top·bottom 끝으로. 펼친 자리(relOf)는 행과 한 덩이다. 차례가 바뀌었을 때만 저장한다 */
  function move2(r,dir){
    var s=r&&r.closest&&r.closest('[data-pinsort]'),b=r&&r.parentNode;
    if(!s||!b||drag)return;                                   /* 끄는 중에는 손대지 않는다 */
    var ks=rows(b),i=ks.indexOf(r),n=ks.length,j={up:i-1,down:i+1,top:0,bottom:n-1}[dir];
    if(i<0||j===undefined||j<0||j>=n||j===i)return;
    var a=relOf(r),was=order(b);
    b.insertBefore(r,j<i?ks[j]:tail(ks[j]).nextSibling);
    if(a)b.insertBefore(a,r.nextSibling);
    var m=r.querySelector('[data-nav-main]');
    if(m&&m.focus)m.focus();
    var now=order(b);
    if(now===was)return;
    s.classList.add('dnd');
    send(now,s.getAttribute('data-token')||'',s);
  }
  window._pinsort.move=move2;
  document.addEventListener('pointerup',drop);
  document.addEventListener('pointercancel',cancel);
  /* 잡은 노드(행의 부모 카드)에서 캡처를 잃었는데 up/cancel 이 안 오는 경로 — 저장 없이 되돌린다(reorder.js 의 lostpointercapture
     와 같은 몫). 정상 놓기에서도 up 뒤에 오지만 그땐 drag 가 이미 비어 아무 일도 안 한다 */
  document.addEventListener('lostpointercapture',function(e){
    if(drag&&e.target===box)cancel(e);
  });
})();
