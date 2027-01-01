(function(){
  /* 공용 손맛 모듈(이슈 #20186) — `window.esqFeel`. 손맛 상수 `K` 한 벌과 Motion(`web/vendor/motion.js`, 15.0.2 원본) 둘레
     도우미. 엔진들은 이것만 부르고 `window.Motion` 을 직접 부르지 않는다 — Motion 을 갈아 끼울 때 이 파일 하나만 바뀐다.
     정본은 `specs/2026-12-09-motion-gestures-20186-design.md` 2.2·2.4.

     싣기: 모든 문서 머리에 동기로(본문 인라인 엔진보다 먼저), Motion 은 머리에 `defer` 로 싣는다. 그래서 실릴 때는
     `document`·`matchMedia`·`Motion` 을 건드리지 않고 도우미를 부를 때 `window.Motion` 을 찾는다 — 첫 손짓이 Motion 보다 먼저
     오면 그 한 번만 CSS 전환·타이머로 물러선다(손짓은 죽지 않는다).

     움직임 줄이기(`prefers-reduced-motion: reduce`)는 부를 때마다 읽는다(캐시 없음) — 스프링·들고 남은 시간 0 으로 끝자리,
     길게 누르기 진행은 `--hold` 없이 `holding` 클래스(색)만. 판정·발동은 그대로 돈다.

     transform 은 `follow` 한 곳이 쓴다. Motion `drag()` 에 따라가는 값(`x`/`y` motionValue)을 넘기면 Motion 은 그 값만 바꾸고
     요소의 transform 은 쓰지 않는다(2026-12-09 진짜 터치 실측 — 값 없이 묶은 요소만 Motion 이 스스로 쓴다). 그래서 값이 바뀔
     때마다 `follow` 가 `translateX/Y(px)` 를 쓰고, 이중 쓰기는 없다. 묶음을 걷으면(`unbind`) Motion 이 붙였던 `touch-action`·
     `draggable` 도 원래대로 돌아간다.

     `F.to()` 의 Promise 는 늘 풀린다 — 끝자리에 닿으면 `true`, 도중에 `F.stop()`(다시 잡기)이나 다음 `F.to()` 가 끊으면
     `false`. 끊긴 스프링 뒤에 할 일(밀어 실행·숨김)은 `true` 일 때만 하라. 다시 잡기는 끌기가 **시작될 때** 멈춘다 — 탭은
     도는 스프링을 세우지 않는다.

     `drag()` 의 걷개는 손짓이 끝날 때(`pointerup`·`pointercancel`, 끌기가 안 일어난 누름 포함) 불러라 — 묶음을 남기면 다음 누름에
     묶음이 쌓여 시작이 여러 번 온다. 문서 capture `pointerup` 에서 걷어도 Motion 의 `onEnd` 는 온다(실측). */
  if(window.esqFeel)return;
  /* noteAct — 행동이 실린 알림의 머묾(ms) — 새 이슈 창 담음 알림(이슈 #20485 판 2, 설계서 10절) */
  /* findWait·findLand — 대화 안 찾기(이슈 #20301 설계 5절) 찾기 쉼(치기를 멈춘 뒤 서버를 부르기까지 ms)과 도착 높이(흐름 위에서 비율) */
  var K={swipe:0.5,flingV:120,flingMin:60,slop:8,edge:20,pull:80,resist:0.5,close:0.25,full:24,hold:500,buzz:10,buzzBack:5,
         undo:10000,again:600,dur:300,sheetDur:220,eat:450,eatLong:1000,pending:5000,note:4000,noteAct:10000,shot:5000,leave:160,findWait:200,findLand:0.33,
         /* 이슈 스카이라인(#20328 판 2·3, 시안 R4.8) — 옮김·높이 전환, 사건이 닿은 건물 맥박, 되돌이 표지가 고리를 도는 시간(ms),
            전광판 누른 뒤 아래 줄·번인 옮김 간격(ms) */
         skyFly:700,skyGrow:300,skyPulse:600,skyLoop:900,skyPeek:5000,skyShift:60000,
         /* 화면 마킹 가장 작은 넓이·손잡이 방향키 한 칸(px, 이슈 #20485 판 2) */
         mkMin:8,mkStep:8,
         /* 여기서 묻기(이슈 #20628 시안 11절) — 고르기 멎음(ms), 고른 말과 단추 사이(터치 px), 늦음 알림·닫은 뒤 말 표시(ms), 튕겨 닫기(px/ms) */
         askSettle:250,askGap:36,askLate:4000,askMark:1500,askFling:0.28,
         /* 사진 올리기(이슈 #20792, web/photosend.js) — 다시 부르기까지의 쉼(차례대로 두 번), 한 장과 그 밖의 부름을 기다리는 시한(ms) */
         sendAgain:[800,2500],sendShot:180000,sendPut:60000,
         /* 진행 중 줄의 새 출력(이슈 #20699) — 세어 올리기, 「+N」 조각, 막대 솟기(ms)와 그 곡선 */
         tkCount:1200,tkPlus:2600,tkBar:600,tkEase:[0.05,0.7,0.1,1],
         /* ＋ 단추 부하(이슈 #20679 설계 8절) — 숨 횟수·한 번(ms)·다시 쉬기까지 넘지 않은 시간(ms), 내려온 뒤 붙드는 시간, 값이 바뀌는 시간(ms) */
         breaths:3,breath:2000,breathGap:600000,cool:30000,loadLen:600,
         /* 이슈 그림(이슈 #20806, `web/graphkit.js`) — 옮겨 가기(ms), 마우스 끌기 문턱(px), 두 번 두드리기 사이(ms)와 거리(px), 관성이 주는 빠르기(ms)와
            시작·끝 빠르기(px/ms), 울타리와 배율 끝을 넘은 몫의 비율, 휠이 목표를 따라가는 시간(ms), 「찾는 중」이 서기까지(ms) */
         gkMove:300,gkMouse:3,gkDbl:300,gkDblNear:28,gkFling:325,gkFlingMin:0.08,gkFlingMax:4,gkEdge:0.35,gkZoomEdge:0.3,gkGlide:55,gkBusy:250,
         /* 대화 마이크를 누르고 있기(이슈 #20870, `web/talkrec.js`) — 누르는 꼴이 서기까지(ms), 왼쪽으로 밀어 취소, 위로 밀어 잠금(px) */
         micShow:200,micOut:80,micLock:70,
         /* 흐름 끝의 내 글과 답(이슈 #20883, `web/talkpair.js`) — 본 것으로 치는 시간(ms), 도착 자리 위 여백, 편 카드의 위 여백(px), 카드를 안 세우는 「답 뒤에 쌓인
            높이」와 답으로 바로 가는 「내 글 높이」(둘 다 흐름 높이의 비율) */
         pairSeen:3000,pairLand:16,pairTop:8,pairNear:0.5,pairTall:0.4,
         spring:{stiffness:420,ratio:0.92,restDelta:0.5,restSpeed:4},sheet:{stiffness:380,ratio:0.92},pop:{stiffness:520,damping:30}};
  var EASE='cubic-bezier(0.2,0,0,1)';
  /* 진행(0~1)을 되감는 스프링의 멈춤 문턱 — `K.spring` 의 0.5·4 는 px 눈금이라 0~1 값에는 첫 프레임에 멈춘다 */
  var UNIT_REST={restDelta:0.001,restSpeed:0.01};

  function Mo(){var m=window.Motion;return m&&typeof m.animate==='function'?m:null;}
  function mq(q){try{return !!(window.matchMedia&&window.matchMedia(q).matches);}catch(e){return false;}}
  function still(){return mq('(prefers-reduced-motion: reduce)');}
  function phone(){return mq('(max-width:1179px) and (pointer:coarse)');}
  function buzz(ms){try{navigator.vibrate(ms||K.buzz);}catch(e){}}
  function fn(f){return typeof f==='function'?f:function(){};}
  function once(f){var done=false;return function(){if(done)return;done=true;f();};}
  /* 스프링 옵션 — `damping` 이 없으면 `2·√stiffness·ratio`. `rest` 를 주면 멈춤 문턱을 거기서 채운다 */
  function spring(s,rest){
    s=s||K.spring;
    var o={type:'spring',stiffness:s.stiffness,damping:s.damping!=null?s.damping:2*Math.sqrt(s.stiffness)*s.ratio};
    if(rest){o.restDelta=s.restDelta!=null?s.restDelta:rest.restDelta;o.restSpeed=s.restSpeed!=null?s.restSpeed:rest.restSpeed;}
    return o;
  }
  /* 최근 100ms 표본에서 잰 속도(px/s) — 누른 때부터의 평균이 아니다. 표본은 {t, p} */
  function recent(s,now){
    var w=s.filter(function(x){return now-x.t<=100;});
    if(w.length<2)return 0;
    var a=w[0],b=w[w.length-1];
    return b.t>a.t?(b.p-a.p)*1000/(b.t-a.t):0;
  }
  function keep(s,t,p){s.push({t:t,p:p});while(s.length&&t-s[0].t>100)s.shift();}

  /* ── follow — 요소 하나에 따라가는 값 하나 ─────────────────────────────────────────── */
  var follows=new WeakMap();
  function follow(el,axis){
    var F=follows.get(el);if(F)return F;
    var val=0,mv=null,anim=null,done=null,timer=0,css=false,shown=null,samples=[];
    function write(v){shown=v;el.style.transform=(axis==='y'?'translateY(':'translateX(')+v+'px)';}
    /* Motion 이 있으면 그 값을 짓는다 — defer 로 늦게 와도 그 뒤 첫 부름부터 쓴다 */
    function ensure(){
      if(!mv){var m=Mo();if(m&&m.motionValue){mv=m.motionValue(val);mv.on('change',write);}}
      return mv;
    }
    function settle(ok){var d=done;done=null;if(d)d(ok);}
    /* CSS 전환 도중의 자리 — 계산된 행렬에서 읽는다(못 읽으면 null) */
    function cssAt(){
      try{var m=/matrix\(([^)]+)\)/.exec(window.getComputedStyle(el).transform);if(!m)return null;
          var n=parseFloat(m[1].split(',')[axis==='y'?5:4]);return isNaN(n)?null:n;}catch(e){return null;}
    }
    /* 도는 것을 멈추고 그 자리에 선다 — 걸린 Promise 는 false 로 풀린다 */
    function halt(){
      if(anim){var a=anim;anim=null;try{a.stop();}catch(e){}}
      if(timer){clearTimeout(timer);timer=0;}
      if(css){css=false;var at=cssAt();el.style.transition='';
        if(at!=null){val=at;if(mv){mv.set(at);if(shown!==at)write(at);}else write(at);}}   /* 전환 도중 Motion 이 왔으면 그 값도 그 자리로 */
      settle(false);
    }
    function get(){return ensure()?mv.get():val;}
    function set(px){
      if(anim||css)halt();
      val=px;keep(samples,Date.now(),px);
      if(ensure()){mv.set(px);if(shown!==px)write(px);}   /* 같은 값이면 Motion 이 change 를 안 내 — 그때만 직접 */
      else write(px);
    }
    function velocity(){return ensure()?mv.getVelocity():recent(samples,Date.now());}
    function to(target,o){
      o=o||{};halt();
      if(still()){set(target);return Promise.resolve(true);}
      var m=Mo();
      if(m&&ensure()){
        /* 값(mv)이 아니라 수를 굴려 값에 넣는다 — Motion drag() 는 누르는 순간 제 값에 걸린 애니메이션을 멈춰, 값을 직접
           굴리면 탭 한 번에 되돌아가던 행이 도중에 서고 이 Promise 도 안 풀린다(2026-12-09 실측). 멈춤은 F.stop() 하나다 */
        var opts=spring(o.spring,K.spring);opts.velocity=o.velocity!=null?o.velocity:mv.getVelocity();
        opts.onUpdate=function(v){mv.set(v);};
        return new Promise(function(res){
          done=res;
          var a=anim=m.animate(mv.get(),target,opts);
          var end=function(){if(anim===a)anim=null;if(done===res)settle(true);};
          a.then(end,end);
        });
      }
      return new Promise(function(res){
        done=res;css=true;
        el.style.transition='transform '+K.dur+'ms '+EASE;
        val=target;write(target);
        timer=setTimeout(function(){timer=0;css=false;el.style.transition='';settle(true);},K.dur);
      });
    }
    function stop(){var v=velocity();halt();return {at:get(),v:v};}
    F={get:get,set:set,velocity:velocity,to:to,stop:stop};
    Object.defineProperty(F,'mv',{get:ensure,enumerable:true});
    follows.set(el,F);
    return F;
  }

  /* ── drag — 끌기 판정(시작·방향·따라가기·놓은 속도) ───────────────────────────────── */
  /* `o.gate`(선택) — 부르는 쪽 방향 판정 문. 거짓인 동안 따라가는 값은 끌기 시작 자리에 머물고, 참이 되면 손가락 거리 전부를
     따라간다(`min`·`max` 로 가둔다). `onMove`·`onEnd` 의 offset 은 문과 상관없이 간다(판정은 부르는 쪽 몫). Motion 경로에서 문이
     있으면 Motion 에는 따로 지은 값을 넘기고 `onMove` 에서 따라가는 값에 옮겨 적는다 — Motion 은 우리 `onStart` 보다 먼저 첫
     움직임을 값에 쓰고(2026-12-09 진짜 터치 실측: 시작 전 1px) 그 값을 되돌려도 다음 움직임에 원점+offset 으로 다시 쓴다 */
  function limits(axis,min,max){
    var c={},lo=axis==='y'?'top':'left',hi=axis==='y'?'bottom':'right',any=false;
    if(min!=null){c[lo]=min;any=true;}
    if(max!=null){c[hi]=max;any=true;}
    return any?c:null;
  }
  function drag(el,o){
    var axis=o.axis==='y'?'y':'x',F=o.follow||follow(el,axis),m=Mo();
    /* 다시 잡기 — 끌기가 시작되는 순간(누름이 아니다: 탭은 도는 스프링을 세우지 않는다) 스프링을 멈추고 그 자리에서 따라간다 */
    if(m&&m.drag&&F.mv){
      /* 취소 — Motion 은 브라우저가 가져간 손짓(pointercancel)도 `onEnd(offset, velocity)` 로 낸다. 엔진은 onEnd 에서 실행·닫기를
         하므로, 묶인 손짓의 pointercancel 은 그 자리에서 `onCancel` 로 돌리고 뒤따르는 onEnd 를 삼킨다 */
      var on=false,eat=false,pid=null,base=0,doc=typeof document!=='undefined'&&document&&document.addEventListener?document:null;
      /* Motion 의 끌기처럼 두 번째 손가락·마우스 다른 단추는 무시한다 — 지우면 도는 끌기가 onEnd·onCancel 없이 끝난다 */
      var mdown=function(e){if(e.isPrimary===false||(e.button!=null&&e.button!==0))return;on=false;eat=false;pid=e.pointerId;};
      var mcancel=function(e){
        if(pid!=null&&e.pointerId!=null&&e.pointerId!==pid)return;
        if(!on)return;
        on=false;eat=true;fn(o.onCancel)();
      };
      var opts={axis:axis,momentum:false,elastic:0,
        onStart:function(){on=true;eat=false;F.stop();base=F.get();fn(o.onStart)();},
        onMove:function(e,i){if(!on)return;if(o.gate&&o.gate())F.set(clamp(base+i.offset[axis]));fn(o.onMove)(i.offset[axis]);},
        onEnd:function(e,i){if(eat){eat=false;return;}if(!on)return;on=false;fn(o.onEnd)(i.offset[axis],i.velocity[axis]);}};
      opts[axis]=o.gate?m.motionValue(0):F.mv;
      var c=limits(axis,o.min,o.max);if(c)opts.constraints=c;
      el.addEventListener('pointerdown',mdown);el.addEventListener('pointercancel',mcancel);
      if(doc)doc.addEventListener('pointercancel',mcancel,true);
      /* 진짜 Motion 은 묶는 순간 요소의 inline transform 을 지운다(2026-12-09 실측) — 되돌아가던 행을 누르면 0 으로 튀었다가
         떼면 되튀었다. 묶기 전 글을 떠 두고 바로 돌려놓는다(Motion 은 그 뒤 다시 지우지 않는다 — 누름·프레임 뒤 실측) */
      var keepT=el.style?el.style.transform:'';
      var undo=m.drag(el,opts);
      if(el.style&&keepT&&el.style.transform!==keepT)el.style.transform=keepT;
      return once(function(){
        if(typeof undo==='function')undo();
        if(el.removeEventListener){el.removeEventListener('pointerdown',mdown);el.removeEventListener('pointercancel',mcancel);}
        if(doc)doc.removeEventListener('pointercancel',mcancel,true);
      });
    }
    /* 대체 경로 — 시작 문턱 3px(Motion 과 같다), 축 성분만 따라간다, 놓은 속도는 최근 100ms 표본 */
    var st=null;
    function clamp(v){if(o.min!=null&&v<o.min)v=o.min;if(o.max!=null&&v>o.max)v=o.max;return v;}
    function down(e){
      if(e.isPrimary===false||(e.button!=null&&e.button!==0))return;
      st={x:e.clientX,y:e.clientY,id:e.pointerId,on:false,base:0,off:0,s:[]};
    }
    function move(e){
      if(!st||(st.id!=null&&e.pointerId!=null&&e.pointerId!==st.id))return;
      var dx=e.clientX-st.x,dy=e.clientY-st.y,d=axis==='y'?dy:dx;
      if(!st.on){
        if(Math.sqrt(dx*dx+dy*dy)<3)return;
        st.on=true;F.stop();st.base=F.get();
        try{if(el.setPointerCapture&&st.id!=null)el.setPointerCapture(st.id);}catch(er){}
        fn(o.onStart)();
      }
      st.off=d;keep(st.s,Date.now(),d);
      if(!o.gate||o.gate())F.set(clamp(st.base+d));
      fn(o.onMove)(d);
    }
    function up(){
      if(!st)return;var s=st;st=null;
      if(s.on)fn(o.onEnd)(s.off,recent(s.s,Date.now()));
    }
    function cancel(){
      if(!st)return;var s=st;st=null;
      if(!s.on)return;
      fn(o.onCancel)();                    /* 브라우저가 가져간 손짓은 onEnd 가 아니다 — 실행·닫기가 일어나지 않는다 */
    }
    el.addEventListener('pointerdown',down);el.addEventListener('pointermove',move);
    el.addEventListener('pointerup',up);el.addEventListener('pointercancel',cancel);
    return once(function(){
      st=null;
      if(!el.removeEventListener)return;
      el.removeEventListener('pointerdown',down);el.removeEventListener('pointermove',move);
      el.removeEventListener('pointerup',up);el.removeEventListener('pointercancel',cancel);
    });
  }

  /* ── 길게 누르기 진행 — `--hold`(0~1)와 `holding` 클래스. 발동은 하지 않는다(부르는 쪽 시계) ─────── */
  /* 요소마다 진행 상태 하나 — 새 누름이 앞 누름의 되감기 스프링을 멈추고, 앞 손짓의 콜백(되감기 끝·진행)은 세대(`g`)가
     달라 새 진행을 지우지 못한다 */
  var viss=new WeakMap();
  function vis(el){
    var v=viss.get(el);if(v)return v;
    var p=0,wrote=false,anim=null,gen=0;
    function put(x){p=x;wrote=true;el.style.setProperty('--hold',x);}
    function quit(){gen++;if(anim){var a=anim;anim=null;try{a.stop();}catch(e){}}}
    function fin(){anim=null;if(wrote)put(0);el.classList.remove('holding');}
    v={
      begin:function(){quit();el.classList.add('holding');if(!still())put(0);return gen;},
      live:function(g){return g===gen;},
      at:function(x,g){if(g===gen&&!still())put(x);},
      run:function(a,g){if(g===gen)anim=a;else try{a.stop();}catch(e){}},
      quit:quit,
      end:function(){quit();fin();},
      /* 되감기 — 그 자리에서 0 까지 스프링, 끝에 `holding` 을 뗀다. 움직임 줄이기·Motion 없음이면 바로 */
      rewind:function(){
        quit();var m=Mo(),g=gen;
        if(still()||!m||!(p>0)){fin();return;}
        var o=spring(K.spring);o.restDelta=UNIT_REST.restDelta;o.restSpeed=UNIT_REST.restSpeed;
        o.onUpdate=function(x){if(g===gen)put(x);};
        o.onComplete=function(){if(g===gen)fin();};
        anim=m.animate(p,0,o);
      }
    };
    viss.set(el,v);
    return v;
  }
  function hold(el,ms){
    ms=ms||K.hold;
    var v=vis(el),timer=0,g=v.begin();
    function stopClock(){if(timer){clearTimeout(timer);timer=0;}}
    if(!still()){
      var m=Mo();
      if(m)v.run(m.animate(0,1,{duration:ms/1000,ease:'linear',onUpdate:function(x){v.at(x,g);}}),g);
      else{var t0=Date.now();(function step(){if(!v.live(g)){timer=0;return;}var x=Math.min(1,(Date.now()-t0)/ms);v.at(x,g);
                                              timer=x<1?setTimeout(step,16):0;})();}
    }
    /* 낡은 손잡이(같은 요소에 새 hold 가 선 뒤)는 아무것도 하지 않는다 */
    return {cancel:function(){stopClock();if(v.live(g))v.rewind();},end:function(){stopClock();if(v.live(g))v.end();}};
  }

  /* ── press — 고정된 한 요소의 길게 누르기(Motion press 의 hold 진행률이 발동까지 정한다) ───────────── */
  /* 움직임 취소 — Motion 경로는 Motion `press` 가 한다: `hold` 를 준 누름은 발동 전 누른 점에서 직선 8px(`K.slop` 과 같은 값)
     넘게 움직이면 그 누름을 실패로 끝낸다(`onComplete` success false → 되감기·`onCancel`). 대체 경로는 아래 `move` 가 같은 문턱을
     잰다. 2026-12-09 진짜 터치 실측과 그물 `test_press_motion_path_cancels_past_8px_inside_motion` */
  function press(el,o){
    o=o||{};
    var ms=o.ms||K.hold,undo=null,dead=false,st=null,fb=false;
    function viaMotion(m){
      undo=m.press(el,function(){
        var v=vis(el),fired=false,g=v.begin();
        fn(o.onStart)();
        return {
          onHold:function(x){if(!fired)v.at(x,g);},
          onActive:function(){fired=true;if(v.live(g))v.end();fn(o.onFire)();},
          onComplete:function(e,i){if(fired)return;if(v.live(g))v.rewind();if(!(i&&i.success))fn(o.onCancel)();}
        };
      },{hold:ms/1000});
    }
    /* 대체 경로 — 포인터 타이머 `ms`, 직선 `K.slop`(8px) 넘게 움직이면 취소 */
    function down(e){
      if(e.isPrimary===false||(e.button!=null&&e.button!==0))return;
      halt();
      var s=st={x:e.clientX,y:e.clientY,id:e.pointerId,fired:false,H:hold(el,ms)};
      fn(o.onStart)();
      s.t=setTimeout(function(){if(st!==s)return;s.fired=true;s.H.end();fn(o.onFire)();},ms);
    }
    function halt(){
      if(!st)return;var s=st;st=null;clearTimeout(s.t);
      if(!s.fired){s.H.cancel();fn(o.onCancel)();}
    }
    function move(e){
      if(!st||st.fired||(st.id!=null&&e.pointerId!=null&&e.pointerId!==st.id))return;
      var dx=e.clientX-st.x,dy=e.clientY-st.y;
      if(Math.sqrt(dx*dx+dy*dy)>K.slop){halt();upgrade();}
    }
    function up(){if(st&&st.fired)st=null;else halt();upgrade();}
    /* 브라우저가 가져간 손짓 — 발동 전이면 취소(`halt` 가 되감기·onCancel), 발동 뒤면 끝이다. 떼기와 같은 길이지만 저장이 없는
       취소 처리기라는 이름으로 건다(그물 `test_issue149.TestNoScreenSlipsBack`) */
    function cancel(){up();}
    function bindFb(){fb=true;el.addEventListener('pointerdown',down);el.addEventListener('pointermove',move);
                      el.addEventListener('pointerup',up);el.addEventListener('pointercancel',cancel);}
    function unbindFb(){
      if(!fb)return;fb=false;
      if(st){clearTimeout(st.t);if(!st.fired)st.H.end();st=null;}
      if(!el.removeEventListener)return;
      el.removeEventListener('pointerdown',down);el.removeEventListener('pointermove',move);
      el.removeEventListener('pointerup',up);el.removeEventListener('pointercancel',cancel);
    }
    /* Motion 이 늦게 왔으면 손짓이 끝난 뒤 그쪽으로 갈아탄다 — 다음 누름부터 Motion press */
    function upgrade(){
      if(dead||undo||st)return;
      var m=Mo();if(!m||!m.press)return;
      unbindFb();viaMotion(m);
    }
    var m=Mo();
    if(m&&m.press)viaMotion(m);
    else{
      bindFb();
      try{if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',upgrade);}catch(e){}
    }
    return once(function(){dead=true;unbindFb();if(typeof undo==='function')undo();});
  }

  /* ── glide — transform 이 아닌 수 하나(당기기 띠 높이·셸 동그라미의 표시 거리)를 `K.spring` 으로 굴려 `onUpdate(v)` 에 넘긴다.
     `follow` 는 요소의 transform 만 쓰므로 놓은 뒤 높이를 접는 자리는 이것을 쓴다. Promise 는 끝에 닿으면 true, `stop()` 이 끊으면
     false 이고 끊긴 뒤의 `onUpdate` 는 버린다. 움직임 줄이기·Motion 없음이면 끝값을 한 번 넘기고 바로 true(지금처럼 바로 걷힌다).
     `o.spring`·`o.velocity` 를 주면 그 스프링·처음 속도, `o.ms`·`o.ease` 를 주면 스프링 대신 그 시간과 곡선(세어 올리는 수는 끝이 튀면 안 된다) ─────────────────────────────────────────────────────── */
  function glide(from,to,onUpdate,o){
    o=o||{};
    var put=fn(onUpdate),m=Mo(),a=null,done=null;
    var p=new Promise(function(res){done=res;});
    function fin(ok){var d=done;done=null;if(d)d(ok);}
    if(still()||!m){put(to);fin(true);}
    else{
      var opts=o.ms?{duration:o.ms/1000,ease:o.ease}:spring(o.spring,K.spring);if(o.velocity!=null)opts.velocity=o.velocity;
      opts.onUpdate=function(v){if(done)put(v);};
      /* 던지거나 거절로 끝나도 끝값을 한 번 넘기고 true — 약속은 늘 풀리고 띠·높이가 도중에 남지 않는다(`play` 와 같은 꼴) */
      var fail=function(){a=null;if(done)put(to);fin(true);};
      try{a=m.animate(from,to,opts);a.then(function(){a=null;fin(true);},fail);}catch(e){fail();}
    }
    p.stop=function(){if(!done)return;var x=a;a=null;fin(false);if(x)try{x.stop();}catch(e){}};
    return p;
  }

  /* ── 문턱 넘음 신호 — 바뀔 때만: 넘으면 `crossed`+진동 `K.buzz`, 되넘으면 떼고 `K.buzzBack` ───────── */
  function cross(el,on){
    on=!!on;
    if(el.classList.contains('crossed')===on)return;
    if(on){el.classList.add('crossed');buzz(K.buzz);}
    else{el.classList.remove('crossed');buzz(K.buzzBack);}
  }

  /* ── 결과 요소의 들고 남 — 지우는 것은 부르는 쪽 몫(leave 의 Promise 뒤) ───────────────────── */
  /* 요소마다 도는 들고 남 하나 — 새 `enter`·`leave` 가 앞 것을 멈춘다. 안 멈추면 나가는 도중 다시 들어온 요소에 늦게 끝난
     `leave` 가 `opacity:0` 을 다시 쓴다. 멈춘 것의 약속은 풀린다(부르는 쪽은 표·세대로 늦은 해소를 거른다). 멈췄으면 true */
  /* `play` 는 요소 하나의 키프레임(이슈 #20699) — 움직임 줄이기나 Motion 없음이면 아무것도 안 하고 바로 풀린다 */
  var plays=new WeakMap();
  function unplay(el){
    var p=plays.get(el);if(!p)return false;
    plays.delete(el);try{p.a.stop();}catch(e){}p.res();return true;
  }
  function play(el,kf,opts){
    unplay(el);
    var m=Mo();
    if(still()||!m)return Promise.resolve();
    return new Promise(function(res){
      var me={a:null,res:res},end=function(){if(plays.get(el)===me)plays.delete(el);res();};
      try{me.a=m.animate(el,kf,opts);plays.set(el,me);me.a.then(end,end);}catch(e){res();}
    });
  }
  /* 움직임 줄이기·Motion 없음이면 애니메이션 없이 끝 꼴 — 앞 Motion `leave` 가 inline 에 남긴 `opacity:0`·`translateY(6px)` 를
     지운다(안 지우면 설정이 도중에 바뀐 뒤 안 보이는 채 눌리는 요소가 된다) */
  function enter(el){
    if(still()||!Mo()){
      /* 도는 것을 멈췄으면 Motion 값도 끝 꼴로 바로 — 멈춘 자리 값(opacity 0.43 따위)을 Motion 이 다음 프레임에 inline 으로 쓴다
         (2026-12-09 진짜 브라우저: 나가는 도중 움직임 줄이기로 바뀐 뒤 들어오기가 0.43 에 섰다) */
      var m=Mo();
      if(unplay(el)&&m)try{m.animate(el,{opacity:1,y:0,scale:1},{duration:0});}catch(e){}
      try{el.style.opacity='';el.style.transform='';}catch(e){}
      return Promise.resolve();
    }
    return play(el,{opacity:[0,1],y:[6,0],scale:[0.97,1]},spring(K.pop));
  }
  function leave(el){return play(el,{opacity:0,y:6},{duration:K.leave/1000});}

  window.esqFeel={K:K,still:still,phone:phone,buzz:buzz,follow:follow,drag:drag,hold:hold,press:press,cross:cross,
                  glide:glide,play:play,enter:enter,leave:leave};
})();
