
(function(){
  var cfg=document.querySelector('[data-zoomer]');
  if(!cfg)return;
  var d=cfg.dataset,key='zoom:'+d.zoomer,zvar=d.zvar||'--z',
      sel=d.zwrap||'.gwrap',
      zmin=parseFloat(d.zmin)||1,zmax=parseFloat(d.zmax)||6,
      zdef=parseFloat(d.zdef)||1;
  var z=parseFloat(localStorage.getItem(key));
  if(!(z>=zmin&&z<=zmax))z=zdef;
  function wraps(){return document.querySelectorAll(sel)}
  /* 크기 무리(단추 규칙 2.7절) — 값 단추는 배율 ÷ 기본 배율 × 100 반올림(「100%」)이고, 끝값에서 그쪽 단추는 aria-disabled 다.
     이름표는 무리의 aria-label(달력 「칸 크기」·간트 「배율」)이고 보이는 글은 없다. 바뀔 때마다(`apply`) 다시 쓴다. */
  var lab=cfg.getAttribute('aria-label')||'배율',EPS=1e-6;
  function label(){
    var pc=Math.round(z/zdef*100)+'%';
    Array.prototype.forEach.call(cfg.querySelectorAll('[data-zoom]'),function(b){
      var k=b.dataset.zoom;
      if(k==='reset'){
        b.textContent=pc;
        b.setAttribute('aria-label',lab+' '+pc+', 누르면 기본');
      }else{
        var end=k==='in'?z>=zmax-EPS:z<=zmin+EPS;
        if(end)b.setAttribute('aria-disabled','true');
        else b.removeAttribute('aria-disabled');
      }
    });
  }
  function apply(){
    document.documentElement.style.setProperty(zvar,z.toFixed(2));
    try{localStorage.setItem(key,z.toFixed(2))}catch(_){}
    label();
  }
  /* 확대는 **잡은 지점을 붙든 채** 커진다 — 가운데를 기준으로 늘리면 보고
     있던 주가 화면 밖으로 튀어 "어디를 보고 있었는지"를 매번 잃는다.
     cx 는 그 상자 왼쪽 기준의 픽셀. */
  function zoom(f,cx,box){
    var nz=Math.min(zmax,Math.max(zmin,z*f));
    if(nz===z)return;
    var w=box||wraps()[0];
    var px=w?(w.scrollLeft+cx)/z*nz-cx:0;
    z=nz;apply();
    if(w){w.scrollLeft=px;sync(w)}
  }
  /* 상자가 여럿인 화면(옛 로드맵 레인 — #2348 판 3 로 걷혔고 엔진은 남긴다)은 가로 스크롤을 **묶는다** — 안 묶으면
     레인마다 다른 주를 보게 돼 위아래 비교가 통째로 거짓말이 된다. 머리의
     날짜 눈금도 같은 상자 계열이라 함께 따라온다. */
  /* `scrollLeft` 대입은 scroll 이벤트를 **동기로 발사하지 않는다** — 브라우저가
     큐에 넣어 다음 렌더 전에 낸다. 그래서 lock 을 같은 tick 에서 풀면 뒤늦게
     오는 핸들러가 볼 때 항상 false 다(독립 리뷰 I4: 그 lock 은 아무것도 안
     막으면서 안전해 보이게 만든다). rAF 로 넘겨 **echo 가 도착할 때까지** 잡고
     있는다. 마지막 가로 위치(sx)는 따로 든다 — 나중에 붙는 fragment 트랙이
     scrollLeft=0 으로 시작해 혼자 다른 주를 보는 걸 막는 정본이다(I3). */
  var lock=false,sx=0;
  function sync(src){
    if(!(d.zsync==='1')||lock)return;
    lock=true;
    sx=src.scrollLeft;
    Array.prototype.forEach.call(wraps(),function(w){
      if(w!==src)w.scrollLeft=sx;
    });
    (window.requestAnimationFrame||setTimeout)(function(){lock=false});
  }
  if(d.zsync==='1'){
    document.addEventListener('scroll',function(e){
      var t=e.target;
      if(t&&t.nodeType===1&&t.matches&&t.matches(sel))sync(t);
    },true);
    /* fragment(옛 로드맵 외부 일정 한 줄)는 SWR 로 **나중에·다시** 꽂힌다. 폭은
       :root 배율을 상속해 따라오지만 scrollLeft 는 0 에서 시작하므로, 확대해
       6주차를 보던 화면에 1주차를 보는 줄이 하나 끼어든다 — 이 화면이 스크롤
       동기를 두는 이유가 바로 그 거짓말을 막는 것이다(독립 리뷰 I3). */
    if(window.MutationObserver)
      new MutationObserver(function(recs){
        for(var i=0;i<recs.length;i++)
          for(var j=0;j<recs[i].addedNodes.length;j++){
            var n=recs[i].addedNodes[j];
            if(n.nodeType!==1)continue;
            var box=n.matches&&n.matches(sel)?[n]
                    :(n.querySelectorAll?n.querySelectorAll(sel):[]);
            for(var k=0;k<box.length;k++)box[k].scrollLeft=sx;
          }
      }).observe(document.body,{childList:true,subtree:true});
  }
  apply();
  /* 휠 — 데스크톱. deltaY=0 인 트랙패드 가로 스와이프는 팬이지 줌이 아니다.
     **`data-zwheel="ctrl"` 이면 Ctrl(맥은 Cmd)을 눌러야 확대한다.** 맨 휠로 확대하면
     그 상자 위에서 `preventDefault()` 를 하게 되어 **페이지 세로 스크롤이
     막힌다** — 상자가 화면의 대부분을 덮는 화면(옛 로드맵: 레인 트랙이 세로
     면적의 거의 전부)에서는 카드 사이 여백으로 커서를 옮겨야만 스크롤되는
     회귀가 된다(독립 리뷰 C2). 상자가 카드 하나뿐인 `/plan` 은 종전 계약
     그대로 맨 휠이다 — 거기선 이미 그렇게 살아 왔고 우회 여지도 크다. */
  document.addEventListener('wheel',function(e){
    var w=e.target.closest?e.target.closest(sel):null;
    if(!w||!e.deltaY)return;
    if(d.zwheel==='ctrl'&&!(e.ctrlKey||e.metaKey))return;
    e.preventDefault();
    zoom(e.deltaY<0?1.2:1/1.2,e.clientX-w.getBoundingClientRect().left,w);
  },{passive:false});
  /* **터치스크린의 두 손가락은 우리 것이 아니다**(이슈 #145). 시간축을 늘리는
     두 손가락 확대를
     pointer 로 직접 세어 봤지만, 폰 실기기에서는 브라우저 기본 핀치줌과의 경합이
     매번 같게 떨어지지 않았다 — 같은 동작이 어떤 때는 시간축을, 어떤 때는 페이지
     전체를 키웠다. **어느 쪽이 될지 모르는 확대는 확대가 아니다.** 그래서 두
     손가락은 브라우저에 돌려주고(`.gwrap`·`.trackwrap` 의 `touch-action` 을 뗀
     것이 그 반환이다) 폰의 확대 수단은 아래 **작게·값·크게 버튼**으로 못 박았다.
     되살릴 거면 핀치가 아니라 다른 인터페이스를 얹어라. **데스크톱 트랙패드의
     핀치는 별개다** — 그건 `ctrlKey` 가 붙은 `wheel` 로 오므로 위 휠 절이 그대로
     받는다(여기서 뺀 것은 터치스크린 경로다). 터치 기기에서 이 위 두 손가락은
     이제 앱 전체 규칙대로 글자 크기를 바꾼다(`web/view.js` 「두 손가락」, 이슈
     #20394 판 2) — 시간축을 늘리지 않으니 경합이 없다. */
  /* 버튼 — **폰의 유일한 확대 수단**(#145 로 핀치를 뺐다)이자 휠 없는
     자리(데스크톱 트랙패드 일부·접근성)의 정본. */
  Array.prototype.forEach.call(document.querySelectorAll('[data-zoom]'),
    function(b){
      b.addEventListener('click',function(e){
        e.preventDefault();
        var k=b.dataset.zoom;
        if(k==='reset'){z=zdef;apply();return}
        var w=wraps()[0];
        zoom(k==='in'?1.2:1/1.2,w?w.clientWidth/2:0,w);   /* 한 번은 늘 ×1.2 (휠도 같은 걸음) */
      });
    });
})();
