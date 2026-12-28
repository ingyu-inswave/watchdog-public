(function(){
  /* 공통 밀기 엔진(이슈 #1229) — 폰 판정일 때만 행을 좌우로 밀어 동작을 실행한다. #1327 리포트 행 밀기(web/next.js ③-1)를
     꺼내 일반화했다. 엔진은 행이 무엇을 하는지 모른다 — 쓰는 쪽이 `bind(뿌리, 행, resolve)` 로 행과 동작을 알려 준다.
       resolve(row, dir) — dir 'l'|'r'(손가락이 처음 가로로 움직인 쪽). null 이면 그 밀기는 없다.
         아니면 { label, icon, cls:'go'|'put'|'open', run(row) } — 배경 띠의 글·아이콘·색, 문턱을 넘겨 놓았을 때 할 일.
         { stop: n } 이면 막힌 쪽이다(옵트인, 이슈 #20161) — 행은 n px 까지만 따라오고 띠는 문턱 표시가 없으며 놓으면 실행 없이
         제자리로 돌아온다(`clamp`). label·icon 을 함께 주면 띠에 그 글이 선다.
     손맛 값은 공용 손맛 모듈 `esqFeel.K`(web/feel.js, 이슈 #20186) 한 곳이고 `T` 는 그 별칭이다. 다른 화면 스크립트(next.js 당기기
     등)는 `esqSwipe.T` 로도 읽는다.
     이벤트는 Pointer Events(touch·mouse·pen) — 폰 문맥의 마우스로도 밀려 자동 시험이 둘 다 잰다. 세로 스크롤은
     행의 `touch-action: pan-y` 가 브라우저에 남겨 두고, 브라우저가 가져가면 오는 pointercancel 은 밀기 취소다.
     행 끌기 판정(시작·따라가기·놓은 속도)은 `esqFeel.drag`, 놓은 뒤는 그 속도를 이어받는 스프링이다(아래 「행 밀기」).
     밀어서 한 바깥 영향 동작은 `defer(form, o)` 로 10초 뒤에 보낸다(Task 3) — 행을 접고 되돌리기 토스트를 띄우고, 그 안에
     화면을 떠나면 sendBeacon 으로 바로 보낸다. 엔진은 폼·토스트·beacon 만 안다 — 무엇을 하는 폼인지는 쓰는 쪽 몫이다.
     행을 탭하거나 길게 누르면 `detail(뿌리, 행, c)` 로 알린 행이 상세 시트(web/sheet.js `esqSheet`)로 열린다(Task 4).
     이슈 정보·대화 면에서 화면 본문을 가로로 밀면 옆 면으로 넘어가고(폰에서 `location.replace`, 이슈 #20111 — 옛 「지금」 묶음 서브탭
     넘기기는 그 묶음과 함께 걷혀 칩 줄이 없다, #20145 판 2), 세션 첫 화면에서 밀 수 있는 첫 행이 한 번 살짝 밀려 보인다(`hint(sel)`, Task 5). 동작 줄이기면 스프링(`esqFeel` — 넘김·행 돌아오기)과 dur()(접힘)가 0 이라 즉시이고 힌트는 건너뛴다. */
  if(window.esqSwipe)return;
  /* 손맛 값·폰 판정·움직임 줄이기·진동은 공용 손맛 모듈(web/feel.js `esqFeel`, 이슈 #20186) 한 곳이다 — `esqSwipe.T` 는 `esqFeel.K`
     의 별칭으로 남는다(next.js 당기기 등 바깥 쓰는 쪽 호환). 끌기 판정(시작·따라가기·놓은 속도)은 `esqFeel.drag`, 놓은 뒤는 같은
     값의 스프링(`esqFeel.follow(…).to`)이다. */
  var EF=window.esqFeel,T=EF.K;
  var EASE='cubic-bezier(0.2,0,0,1)';        /* 자리 안 움직임(접힘·머리 수 — 스프링이 아닌 CSS 전환) */
  var EASE_IN='cubic-bezier(0.05,0.7,0.1,1)'; /* 들어오는 것(시트 열기) */
  var PHONE='(max-width:1179px) and (pointer:coarse)';
  var phone=EF.phone,still=EF.still,buzz=EF.buzz;
  function dur(){return still()?0:T.dur;}

  var binds=[],sw=null,orig=new WeakMap(),recs=new WeakMap();   /* orig: 행 → 밀기 전 style 글 · recs: 행 → 손을 뗀 뒤에도 남는 밀기 {dir, act, bg, out} */
  function bind(rootSel,rowSel,resolve){binds.push({root:rootSel,row:rowSel,resolve:resolve});}
  /* 밀린 거리 — 막힌 쪽 동작(`{stop:n}`)은 양쪽 모두 n px 에서 멈춘다. 그 밖은 손가락 그대로(밖에 내놓는 셈 — 엔진은 묶을 때 drag 한계로 준다) */
  function clamp(dx,act){var n=act&&act.stop;return n>0?Math.max(-n,Math.min(n,dx)):dx;}
  function setCss(row,css){if(!css)row.removeAttribute('style');else row.setAttribute('style',css);}   /* 빈 글은 없는 것과 같다 */
  /* 제자리로 돌아온 뒤 밀기 전 style 글로 — 남은 transition·빈 transform 이 없게 */
  function settle(row){if(sw&&sw.row===row&&sw.started)return;if(orig.has(row)){setCss(row,orig.get(row));orig.delete(row);}}   /* 그새 다시 끌기 시작했으면 둔다 */
  function find(target){
    if(!target||!target.closest)return null;
    for(var i=0;i<binds.length;i++){
      var row=target.closest(binds[i].row);
      if(row&&row.closest(binds[i].root))return {b:binds[i],row:row};
    }
    return null;
  }
  function band(row,dir,act){
    var bg=document.createElement('div');
    bg.className='sw-bg sw-'+dir+' sw-'+(act.cls||'go');bg.setAttribute('aria-hidden','true');
    var ic=document.createElement('span');ic.className='msr';ic.setAttribute('aria-hidden','true');ic.textContent=act.icon||'';
    bg.appendChild(ic);bg.appendChild(document.createTextNode(' '+(act.label||'')));
    row.parentNode.insertBefore(bg,row);
    /* 띠와 행은 형제라 위치 기준(offsetParent)이 같다 — 그 기준이 행의 부모보다 넓어도(맡길 거리 폰 줄) 행에 꼭 맞게
       위·왼쪽·폭·높이를 모두 행 값으로 준다 */
    bg.style.top=row.offsetTop+'px';bg.style.height=row.offsetHeight+'px';
    bg.style.left=row.offsetLeft+'px';bg.style.width=row.offsetWidth+'px';bg.style.right='auto';
    return bg;
  }
  /* 마우스로 민 뒤의 click 은 행 안 링크·단추에 떨어진다 — 그 한 번을 삼킨다 */
  function eatClick(ms){   /* 터치의 click 은 떼기와 다른 차례에 온다 — 그때는 시한(ms)을 준다 */
    var off=function(){window.removeEventListener('click',f,true);window.removeEventListener('pointerdown',off,true);};
    var f=function(e){e.preventDefault();e.stopImmediatePropagation();if(ms)off();};
    window.addEventListener('click',f,true);
    if(ms)window.addEventListener('pointerdown',off,true);
    setTimeout(off,ms||0);
  }

  /* ── 행 밀기(이슈 #20186 — 판정은 `esqFeel.drag`) ─────────────────────────────────────────────────────────────
     문서 잡기 단계 pointerdown 에서 거르기(주 포인터·폰·마우스 왼쪽·왼쪽 가장자리 `K.edge`·시트 열림·확대·남의 끌기 자리)를 **묶기
     전에** 하고, 행을 찾으면 두 쪽을 한 번씩 물어(`resolve`) 한계를 정해 그 행에 `drag()` 를 묶는다(둘 다 없으면 묶지 않는다, `{stop:n}`
     쪽은 n, 없는 쪽은 0). 손짓이 끝나면(놓음·취소, 끌기 없는 누름 포함) 다음 틱에 푼다 — 대체 경로의 onEnd 가 행의 pointerup 을
     받은 뒤다. 안 풀면 묶음이 쌓여 한 손짓에 시작이 여러 번 온다. 묶을 때 Motion 이 행 style 에 touch-action·user-select 를
     적으므로 밀기 전 style 글은 묶기 전에 떠 둔다.
     방향은 엔진의 8px 판정이다(대체 경로 drag 는 축 잠금이 없다) — 처음 `K.slop` 이 세로면 그 손짓은 행을 움직이지 않고, 가로면
     그 쪽(앞 손짓의 띠가 남아 있으면 그 쪽)으로 띠를 세운다. 그 뒤 반대쪽으로 넘어가면 0 에서 멈춘다. 끄는 동안 문턱(행 폭
     `K.swipe`)을 넘나들 때 띠에 `esqFeel.cross`(진동·`crossed`)와 `ready`(색).
     놓으면 `|자리| >= 행 폭 K.swipe` 또는 놓는 순간 속도가 민 쪽으로 `K.flingV` 이상이고 `K.flingMin` 넘게 밀렸으면 진동 뒤 그 속도를
     이어받는 스프링으로 밀려 나가고 그 끝에 `run(행)`, 아니면 제자리 스프링 끝에 띠를 걷고 밀기 전 style 글로. 막힌 쪽은 실행이 없다.
     브라우저가 손짓을 가져가면(`onCancel` — 세로 스크롤 등) 실행 없이 제자리로.
     다시 잡기: 같은 행의 따라가는 값은 하나(`esqFeel.follow` WeakMap)라 되돌아가는 행을 누르면 그 자리에 잡히고(끌기가 없으면 손을
     뗄 때 다시 돌아간다), 끌면 그 자리에서 이어진다. 밀려 나가는 중인 행은 실행을 기다린다 — 다시 묶지 않는다.
     밀던 행이 문서에서 떨어지면(조각이 다시 끼워짐) 그 자리에서 묶음을 걷고 띠를 치운다 — 실행·요청 없음.
     Motion 이 끄는 값은 문서 밖 그림자 요소의 것(`ghost`)이고, 행의 값(`esqFeel.follow(행)`)에는 8px 판정이 가로라고 한 뒤에만
     옮겨 적는다 — Motion 은 3px 에서 끌기를 시작해 값을 바꾸고 `follow` 는 값이 바뀔 때마다 transform 을 쓰므로, 행 값을 바로
     넘기면 세로 손가락에도 행이 1px 씩 흔들렸다(gestures.mjs ①c). 반대쪽 0 멈춤도 그 옮겨 적기에서 한다. */
  function want(b,row,dir){try{return b.resolve(row,dir)||null;}catch(x){return null;}}   /* 쓰는 쪽이 터지면 그쪽은 없는 밀기다 */
  var later=null;   /* 앞 손짓의 걷개 — 다음 틱이나 다음 누름(묶기 전) 가운데 먼저 오는 쪽이 부른다 */
  var ghost=null;   /* Motion 이 끄는 값의 자리 — 문서 밖 요소 하나(손짓은 한 번에 하나다) */
  function shadow(){if(!ghost)ghost=document.createElement('div');return EF.follow(ghost,'x');}
  function flush(){if(later){var u=later;later=null;u();}}
  function loose(s){
    if(!s.unbind)return;var u=s.unbind;s.unbind=null;u();
    if(s.row.getAttribute('style')==='')s.row.removeAttribute('style');   /* Motion 이 적었다 돌려 놓은 빈 style 글 */
  }
  /* 띠와 기록을 걷는다 — 제자리로 돌아왔으면(home) 밀기 전 style 글로 */
  function clear(row,home){var r=recs.get(row);if(r){recs.delete(row);if(r.bg)r.bg.remove();}if(home)settle(row);}
  function back(row,v){EF.follow(row,'x').to(0,{velocity:v||0}).then(function(ok){if(ok)clear(row,true);});}   /* 끊겼으면(다시 잡힘) 새 손짓 몫 */
  /* 손짓 끝(놓음·취소·끝을 못 받은 채 온 다음 누름) — 잡기만 하고 끌지 않은 행은 다시 돌려보낸다. 끌었으면 onEnd·onCancel 몫 */
  function finish(s){
    if(sw===s)sw=null;
    if(s.caught&&!s.started)back(s.row,0);
    flush();later=function(){loose(s);};setTimeout(flush,0);
  }
  /* 놓은 판정 — 행 폭 `K.swipe` 넘게, 또는 놓는 순간 속도 v 가 민 쪽으로 `K.flingV` 이상이고 `K.flingMin` 넘게 */
  function decide(s,v){
    if(s.done)return;s.done=true;
    var row=s.row,F=s.F;
    if(!row.isConnected){abort(s);return;}
    var pos=F.get(),a=Math.abs(pos),act=s.act,q=recs.get(row);
    var go=s.on&&!s.dead&&!!q&&!act.stop&&(a>=s.w*T.swipe||(pos*v>0&&Math.abs(v)>=T.flingV&&a>=T.flingMin));
    if(!go){if(q)q.bg.classList.remove('ready','crossed');back(row,s.on?v:0);return;}   /* 놓을 때 떼는 것은 되넘음이 아니다 — 진동 없이 */
    q.out=true;buzz();
    F.to(s.dir==='l'?-s.w:s.w,{velocity:v}).then(function(ok){
      q.out=false;if(!ok)return;
      clear(row,false);
      if(row.isConnected)act.run(row);
    });
  }
  /* 밀던 행이 문서에서 떨어졌다 — 묶음을 바로 걷고 띠를 치운다(실행·요청 없음) */
  function abort(s){if(sw===s)sw=null;s.done=true;loose(s);clear(s.row,false);}
  document.addEventListener('pointerdown',function(e){
    /* 둘째 손가락은 밀기를 시작하지 않는다. 밀던 행이 있으면 실행 없이 제자리로 — 두 손가락은 글자 크기 몫이다(이슈 #20394 판 2: 뿌리
       `vz-pinch` 가 브라우저 확대를 끄니 예전처럼 브라우저가 pointercancel 로 가져가 주지 않는다. 그대로 두면 집는 첫 손가락이 행을 밀어
       놓을 때 행 동작(완료·닫기 등)이 나갔다) */
    if(!e.isPrimary){if(sw)sw.dead=true;return;}
    if(sw)finish(sw);                           /* 앞 손짓의 끝(pointerup)을 못 받았다 — 문서에서 떨어진 행 등 */
    flush();                                    /* 앞 손짓의 묶음은 새 묶음 전에 걷는다 */
    if(!phone()||(e.pointerType==='mouse'&&e.button!==0))return;
    if(e.clientX<T.edge)return;                 /* 왼쪽 가장자리는 브라우저 뒤로 가기 몫 — 묶기 전에 거른다 */
    if(e.wdStageEdge)return;                    /* 폰 단계 껍데기의 가장자리 끌기가 잡은 누름(이슈 #20200 — 한 손짓 = 한 단계). 껍데기 밖에서는 안 붙는다 */
    if(window.esqSheet&&esqSheet.isOpen())return;   /* 상세 시트가 열린 동안은 행을 밀지 않는다 */
    if(zoomed())return;                         /* 확대한 동안 가로 손짓은 확대된 화면을 옮기는 몫이다(넘기기와 같은 규칙) */
    if(owned(e.target))return;                  /* 정렬 손잡이(고정 구획, 이슈 #20011) 등 남의 끌기 자리에서는 밀지 않는다 */
    var hit=find(e.target);if(!hit)return;
    var row=hit.row,r=recs.get(row);
    if(r&&r.out)return;                         /* 밀려 나가는 중 — 실행을 기다린다 */
    var L=want(hit.b,row,'l'),R=want(hit.b,row,'r');if(!L&&!R)return;
    var F=EF.follow(row,'x');
    if(!orig.has(row)&&F.get()!==0){var c0=row.getAttribute('style');F.set(0);setCss(row,c0);}   /* 실행·되돌리기 뒤 남은 값 — 글은 그대로 */
    var s=sw={b:hit.b,row:row,F:F,pid:e.pointerId,x:e.clientX,y:e.clientY,mouse:e.pointerType==='mouse',acts:{l:L,r:R},
              w:row.getBoundingClientRect().width||1,lock:null,on:false,dead:false,started:false,caught:false,done:false,
              dir:null,act:null,bg:null,css:row.getAttribute('style')};
    if(r){F.stop();s.caught=true;}              /* 되돌아가던 행을 손가락 밑에 잡는다 */
    var P=s.P=shadow();P.stop();P.set(F.get());  /* 끌기는 행이 선 자리에서 시작한다(다시 잡기) */
    var ta=row.style.touchAction;
    s.unbind=EF.drag(row,{axis:'x',follow:P,min:L?(L.stop>0?-L.stop:null):0,max:R?(R.stop>0?R.stop:null):0,
      onStart:function(){
        if(s.done)return;
        F.stop();s.started=true;
        if(!orig.has(row))orig.set(row,s.css);   /* 밀기 전 style 글 — 되돌리기·제자리가 이 글로 돌린다 */
        row.style.transition='none';
      },
      onMove:function(){
        if(s.done)return;
        if(!s.row.isConnected){abort(s);return;}
        var pos=P.get();
        if(s.lock!=='x'||s.dead)return;          /* 8px 전·세로·길게 누르기로 시트를 연 손가락 — 행은 그 자리 */
        if(!s.on){
          var q=recs.get(row);
          s.dir=q?q.dir:(s.dx<0?'l':'r');s.act=q?q.act:s.acts[s.dir];
          if(!s.act){s.dead=true;return;}
          if(!q){q={dir:s.dir,act:s.act,bg:band(row,s.dir,s.act),out:false};recs.set(row,q);}
          s.bg=q.bg;s.on=true;
          try{var sel=window.getSelection&&getSelection();if(sel)sel.removeAllRanges();}catch(x){}
        }
        if(s.dir==='l'?pos>0:pos<0)pos=0;        /* 반대쪽은 0 에서 멈춘다 */
        F.set(pos);
        var act=s.act,on=!act.stop&&Math.abs(pos)>=s.w*T.swipe;
        s.bg.classList.toggle('ready',on);EF.cross(s.bg,on);
      },
      onEnd:function(off,v){decide(s,v);},
      onCancel:function(){   /* 브라우저가 가져간 손짓(세로 스크롤 등) — 실행 없이 제자리로 */
        if(s.done)return;s.done=true;
        var q=recs.get(row);if(q)q.bg.classList.remove('ready','crossed');
        back(row,0);
      }});
    /* Motion 은 묶을 때 행에 `touch-action: pan-y` 를 적는다 — 이 누름의 몫은 이미 정해졌고, 남겨 두면 같은 동안 행에 닿은 둘째
       손가락의 확대(`pinch-zoom`, web/shell.css 행 규칙)가 막힌다. 밀기 전 값으로 돌린다(걷개가 다시 그 값으로 돌린다) */
    row.style.touchAction=ta;
  },{capture:true,passive:true});
  /* 8px 방향 판정 — 엔진 몫(Motion 의 3px 시작 문턱과 대체 경로 drag 는 방향을 가리지 않는다) */
  document.addEventListener('pointermove',function(e){
    var s=sw;if(!s||e.pointerId!==s.pid)return;
    if(!s.row.isConnected){abort(s);return;}
    if(s.lock)return;
    var dx=e.clientX-s.x,dy=e.clientY-s.y;
    if(Math.abs(dx)<T.slop&&Math.abs(dy)<T.slop)return;
    s.lock=Math.abs(dy)>=Math.abs(dx)?'y':'x';s.dx=dx;
  },{capture:true,passive:true});
  document.addEventListener('pointerup',function(e){
    var s=sw;if(!s||e.pointerId!==s.pid)return;
    if((s.mouse||e.target.closest&&e.target.closest('.ra,.ra-g'))&&s.on)eatClick(s.mouse?0:450);   /* ⋯·「맡기기」 위에서 시작한 밀기는 그 단추의 누름이 아니다(이슈 #20619) */
    /* 움직임 줄이기 — Motion 의 onEnd 는 다음 프레임에 와서 놓은 첫 프레임에 행이 아직 손가락 자리다. 끝자리가 바로 서게 놓는 순간
       같은 문턱으로 가른다(속도는 따라가는 값의 최근 속도). 뒤따르는 onEnd 는 이미 가른 손짓이라 아무것도 안 한다 */
    if(still()&&s.started)decide(s,s.F.velocity());
    finish(s);
  },true);
  /* pointercancel 은 손짓을 끝낸 것이 아니라 빼앗긴 것이다(이슈 #149) — 실행하지 않고 제자리로(끌었으면 drag 의 onCancel) */
  function cancel(e){if(sw&&e.pointerId===sw.pid)finish(sw);if(tp&&e.pointerId===tp.pid)clearTp();
    if(pg&&e.pointerId===pg.pid){var p=pg;pg=null;if(p.on)pageBack(p,0);}}   /* 길게 누르기 대기(Task 4)·화면 넘기기(Task 5)도 함께 — 넘기기는 제자리로 */
  document.addEventListener('pointercancel',cancel,true);
  /* 마우스로 링크 위에서 시작하면 브라우저 끌어 놓기가 pointercancel 로 밀기를 가져간다 — 밀 수 있는 행 안에서는 막는다 */
  document.addEventListener('dragstart',function(e){if(sw&&sw.row.contains(e.target))e.preventDefault();});

  /* 토스트 — 화면에 하나(새 것이 옛 것을 걷는다), T.undo 동안. undo 가 있으면 「되돌리기」 단추. next.js 가 `window.nxToast` 로도
     내놓는다(요건 카드 web/req_card.js 가 쓴다, 이슈 #1556) */
  /* until(ms 시각)을 주면 text 안 '{s}' 를 남은 초로 바꿔 250ms 마다 다시 쓴다(이슈 #2349 판단 54 ③). 읽어 주기는 처음 한 번 —
     다시 쓰는 동안은 role 을 떼고 aria-live 를 끈다. 토스트가 걷히면 되풀이도 걷는다.
     들고 남(이슈 #20186)은 `esqFeel.enter`·`leave` — 시간이 다 되거나 되돌리면 빠진 끝에 지운다(빠지는 동안은 누르지 못한다).
     새 토스트가 옛 것을 걷을 때는 기다리지 않고 바로 지운다(빠지던 것도) */
  var toastEl=null,toastTimer=0,toastTick=0,toastOut=null;
  function left(until){return Math.max(0,Math.ceil((until-Date.now())/1000));}
  /* now 를 주면(이슈 #20024) 「지금 보내기」 단추를 하나 더 단다 — 폰에서는 시트 주 단추가 있던 바닥 자리에 선다(CSS `.nx-now`) */
  /* ms 를 주면 그동안만 선다(되돌릴 것이 없는 알림) */
  function toast(text,undo,until,now,ms){
    if(pend&&toastEl&&toastEl===pend.el)send(pend,'now');   /* 지연 동작의 토스트가 걷히면 되돌릴 길이 없다 — 그 자리에서 보낸다 */
    if(toastEl)toastEl.remove();clearTimeout(toastTimer);clearInterval(toastTick);toastTick=0;
    if(toastOut){toastOut.remove();toastOut=null;}
    var t=document.createElement('div');t.className='toast nx-toast'+(now?' nx-now':'');t.setAttribute('role','status');
    var tick=!!until&&String(text).indexOf('{s}')>=0;
    function say(){return tick?String(text).split('{s}').join(String(left(until))):text;}
    var s=document.createElement('span');s.textContent=say();t.appendChild(s);
    function gone(){
      if(toastEl===t){toastEl=null;clearInterval(toastTick);toastTick=0;}
      if(!t.parentNode)return;
      toastOut=t;t.style.pointerEvents='none';
      EF.leave(t).then(function(){t.remove();if(toastOut===t)toastOut=null;});
    }
    if(undo){var b=document.createElement('button');b.type='button';b.textContent='되돌리기';
      b.addEventListener('click',function(){gone();undo();});t.appendChild(b);}
    if(now){var nb=document.createElement('button');nb.type='button';nb.className='now';nb.setAttribute('data-now','');nb.textContent='지금 보내기';
      nb.addEventListener('click',now);t.appendChild(nb);}
    document.body.appendChild(t);toastEl=t;EF.enter(t);
    if(tick)toastTick=setInterval(function(){
      if(toastEl!==t)return;
      t.removeAttribute('role');t.setAttribute('aria-live','off');
      s.textContent=say();
    },250);
    toastTimer=setTimeout(gone,ms||T.undo);
  }

  /* 접힘 — 밀려 나간 행의 높이를 dur() 동안 0 으로, 머리 수(o.nums)를 1 줄이고 한 번 1.2배로 튕긴다. 카드(o.card)의 보이는 행
     (o.rows)이 0 이면 카드를 숨긴다. 돌려주는 함수가 행·수·카드를 그대로 되돌린다(행의 인라인 style 은 접기 전 글 그대로). */
  function bump(el,by){
    var n=parseInt(el.textContent,10);if(isNaN(n))return;
    el.textContent=String(Math.max(0,n+by));el.classList.add('sw-num');
    if(dur()&&el.animate)el.animate([{transform:'scale(1)'},{transform:'scale(1.2)'},{transform:'scale(1)'}],{duration:dur(),easing:EASE});
  }
  function shown(el){return el.offsetHeight>0;}
  function fold(row,o){
    o=o||{};
    var css=orig.has(row)?orig.get(row):row.getAttribute('style'),h=row.offsetHeight,nums=(o.nums||[]).filter(Boolean),card=o.card||null,hid=false;
    var st=row.style,d=dur();
    st.overflow='hidden';st.boxSizing='border-box';st.height=h+'px';
    st.transition='height '+d+'ms '+EASE+',padding '+d+'ms '+EASE+',margin '+d+'ms '+EASE;
    void row.offsetHeight;
    st.height='0px';st.paddingTop='0px';st.paddingBottom='0px';st.marginTop='0px';st.marginBottom='0px';
    var gone=setTimeout(function(){
      st.display='none';
      if(card&&o.rows&&![].some.call(card.querySelectorAll(o.rows),shown)){card.hidden=true;hid=true;}
    },d);
    nums.forEach(function(el){bump(el,-1);});
    return function(){
      clearTimeout(gone);
      if(hid)card.hidden=false;
      nums.forEach(function(el){bump(el,1);});
      orig.delete(row);
      if(!row.isConnected)return;
      /* 다시 펼침 — 0 에서 제 높이로 움직인 뒤 접기 전 style 글을 그대로 돌려 둔다(transform·transition·높이 모두) */
      setCss(row,css);
      if(!d)return;
      var full=row.offsetHeight;
      st.overflow='hidden';st.boxSizing='border-box';st.height='0px';st.transition='none';void row.offsetHeight;
      st.transition='height '+d+'ms '+EASE;st.height=full+'px';
      setTimeout(function(){setCss(row,css);},d);
    };
  }

  /* 지연 실행(전역 제약 「밀어서 한 바깥 영향 동작은 10초 뒤」) — 서버 쪽 대기열·취소 엔드포인트는 없다.
     defer(form, o): o.row(밀린 행, 없으면 폼을 품은 표식 행)를 접고 토스트 o.text + 되돌리기를 띄운다. 폼 값은 지금 떠 둔다.
       되돌리기 → 행을 펼치고 아무것도 안 보낸다(o.onUndo). 10초 → fetch POST 하고 리다이렉트를 따라간다.
       성공은 「PRG 리다이렉트가 **민 그 화면**(경로 — 쿼리·조각은 빼고 견준다)으로 돌아왔다」 하나다. 밀기 동작 다섯의 성공은
       모두 그 화면으로 돌아온다(맡기기 `/delegate?gave=N`, 나중에 `back=/delegate`, 대기로·보관 `back=/`, 다시 띄우기
       `back=now` → `/`). 거절은 리다이렉트가 아니거나(맡기기 409·200 오류 화면, 상태·보관의 오류 화면) 다른 곳으로 간다 —
       다시 띄우기는 거절·띄우기 실패를 모두 이슈 머리 줄 `/issues/N…#launch` 로 302 하고(`issues._launch_loc` — `look=` 가
       붙기도 안 붙기도 한다), 로그인이 끊겼으면 로그인 화면이다. 거절이면 행을 되살리고 「서버가 받지 않았다 — 행을
       되살렸다」(`o.why(거절 화면 HTML)` 이 글을 내면 그 글), 연결이 끊겼으면 「보내지 못했다 — 행을 되살렸다」(o.onFail). 보냈으면 o.onSent(how) — how 'timer'|'now'|'beacon'.
       기다리는 중에 다른 defer 가 오면 앞 것은 그 자리에서 보낸다(되돌리기 기회는 마지막 하나 — 토스트는 하나다).
       앞서 보낸 것의 실패 알림은 이 규칙을 타지 않는다(이슈 #2312) — 기다리는 것의 토스트 위쪽에 실패 글 한 줄(`.nx-fail`, 여럿이면
       마지막 것)을 더하고 남은 초·되돌리기는 그대로 둔다. 기다리던 것이 나가거나 되돌려지면 그 실패 글만 제 토스트로 한 번 더 선다
       (폰을 안 보던 사이의 실패를 놓치지 않게). 그 사이 새 defer 가 오면 실패 글은 새 토스트로 옮겨 간다.
       기다리는 중에 화면을 떠나면(visibilitychange hidden·pagehide) sendBeacon 으로 바로 보내고, 토스트를 되돌리기 없는
       o.sentText(기본 「이미 보냈다」)로 바꾼다 — 돌아와서 누른 되돌리기가 아무 일도 안 하는 거짓말을 막는다. beacon 은 답을
       못 받으므로 거절을 알 수 없다(onSent 는 보낸 것으로 부른다). 브라우저가 beacon 을 안 받으면(상한 64KB 는 하나가 아니라 나가는 중인
       것의 합이다 — 이슈 #20056 실측) 문서가 살아 있을 때는 그 몫을 보통 fetch 로 보내 결과를 보고, 떠나는 중(pagehide)이면 안 나간 것으로
       되돌린다(onFail).
       o.posts([{action,data}…], 이슈 #2349 결정 판)를 주면 폼 대신 그 목록을 차례로 보낸다(beacon 은 모두 바로). o.text 에 '{s}' 가
       있으면 토스트가 남은 초를 센다.
       o.keep 이 참이면 행을 접지 않고 유예만 건다(되돌리기·거절에 되살릴 것도 없다) — 결정 판이 「보내는 중」 표지를 단 행을 두고
       저장된 뒤에 스스로 접는다(이슈 #20004 설계 2.6).
       o.json 이 참이면(이슈 #20293 판 2 — `/rules/fix`) 리다이렉트 대신 JSON 답을 읽는다: `Accept: application/json` 을 싣고, 받음은 `r.ok` 이고
       본문 `ok !== false` 일 때뿐 — 받으면 o.onSent(how, obj), 거절이면 본문 `error` 가 거절 글이 된다. 본문이 JSON 이 아니면(일반 500 화면·
       로그인 화면) 거절이다. beacon 으로 나가면 답이 없어 o.onSent(how) 만 — obj 가 없어도 화면이 죽지 않게 받는 쪽이 챙긴다.
       o.back 을 주면 거절·끊김 글의 「행을 되살렸다」 자리에 그 글이 선다(접은 행이 없는 화면 — 배치 스위치, 이슈 #2310).
       o.now 가 참이면(결정 답, 이슈 #20024) 토스트에 「지금 보내기」가 서고, 같은 일을 `now(p)` 로도 부른다 — 남은 시간을 기다리지 않고
       보낸다. 첫 누름 뒤 T.again 안의 둘째 누름은 빠른 두 번 누름이라 치지 않는다. o.onGo() 는 보내기 시작할 때(beacon 빼고) 부른다.
       친 글(`text`·`note`)이 실린 POST 는 들고 있기 시작과 함께 비밀값인지 묻는다(`vet`, 이슈 #20765 설계 4.3) — 화면을 떠나며 낸 답이
       막히면 알릴 화면이 없다. 「고쳐 쓴다」는 되돌리기와 같고, 답이 올 때까지는 시간이 다 돼도 보내지 않는다.
       o.onBack(refused, again): 떠나며 낸 답 가운데 서버가 비밀값이라 거절한 POST 들이다. 앞서 부른 onSent('beacon') 이 답한 것으로 친 것을 받는 쪽이
       도로 연다. again 은 그 가운데 「그대로」를 골라 지금 한 번 더 나가는 것이고, 그 끝은 onSent·onFail 이 다시 알린다. 나머지 POST 는 이미 받아졌다. */
  var pend=null;
  function home(path){return String(path||'').replace(new RegExp('/+$'),'');}   /* 끝 빗금은 같다 */
  function backHere(r){
    if(!r.redirected)return false;
    try{return home(new URL(r.url,location.href).pathname)===home(location.pathname);}catch(x){return false;}
  }
  /* 떠날 때 하나를 내놓는다 — 브라우저가 받았으면 beamed, 아니면 plain(keepalive 도 같은 상한을 쓰니 빼고 보낸다. beacon 이 아예 없는
     브라우저만 keepalive 로) */
  function beam(q){
    var ok=false;
    try{ok=!!(navigator.sendBeacon&&navigator.sendBeacon(q.action,q.data));}catch(x){ok=false;}
    if(ok)q.beamed=true;else q.plain=!!navigator.sendBeacon;
  }
  var PART='일부만 보냈다 — 남은 답을 다시 보내라',NOTOOK='서버가 받지 않았다 — 행을 되살렸다';
  function small(d){return String(d).length<60000;}   /* keepalive 본문 상한은 64KB — 넘는 글은 보통 fetch 로 */
  var going=[];   /* 차례로 보내는 중인 것 — 떠나면 아직 안 나간 뒤 POST 를 beacon 으로 낸다 */
  function land(p){going=going.filter(function(x){return x!==p;});}
  /* dying: 문서가 내려가는 중(pagehide) — 보통 fetch 를 걸어도 살아남지 못한다 */
  function send(p,how,dying){
    if(p.done)return;
    if(p.asking){
      if(how!=='beacon'){p.due=how;clearTimeout(p.timer);return;}   /* 묻는 답이 오면 보낸다(`vet`) */
      p.left=true;
    }
    p.done=true;clearTimeout(p.timer);if(pend===p)pend=null;
    if(how!=='beacon'&&p.failText&&toastEl&&toastEl===p.el)toast(p.failText);   /* 기다리는 동안 붙은 앞 것의 실패 글(이슈 #2312) */
    if(how==='beacon'){   /* beacon 은 답을 못 받는다 — 모두 바로 보낸다 */
      p.posts.forEach(beam);
      var mine=toastEl&&toastEl===p.el;
      if(p.posts.every(function(q){return q.beamed;})){
        if(mine){toast(p.o.sentText||'이미 보냈다');p.el=toastEl;}
        if(p.o.onSent)p.o.onSent(how);
        return;
      }
      if(dying){fail(p,0,'보내지 못했다 — 행을 되살렸다');return;}
      if(mine){toast('보내는 중');p.busy=toastEl;}
    }
    /* 보내자마자 떠나도 잃지 않게 keepalive 로 보낸다(이슈 #20024 — 없으면 연결을 맺는 중에 떠난 요청을 브라우저가 거둔다. 나간 것으로 친
       POST 는 leave() 가 다시 내지 않는다). 여러 POST(o.posts, 이슈 #2349 결정 판)는 차례로 — 앞 것이 성공(backHere)해야 다음을 보내고, 하나라도
       거절이면 거기서 멈추고 fail. 앞 것이 이미 받아졌으면(k>0) 「행을 되살렸다」가 아니라 일부만 보냈다고 말하고, 받아진 것은
       남은 목록(p.posts)에서 뺀다 — onFail({sent, left}) 를 받은 쪽이 화면을 서버 상태로 다시 받는다(리뷰 I2).
       돌아온 주소의 `nx=refused`(옛 「지금」 화면 표식 — `decisions.handle_answers` 가 받지 않은 결정이 있을 때 단다)도 거절이다 */
    if(p.o.onGo&&how!=='beacon')p.o.onGo();
    p.i=0;going.push(p);
    (function next(){
      while(p.i<p.posts.length&&p.posts[p.i].beamed)p.i++;     /* 떠날 때 beacon 이 받은 것 */
      if(p.i>=p.posts.length){land(p);if(p.busy&&p.busy===toastEl){toast(p.o.sentText||'이미 보냈다');p.el=toastEl;}if(p.o.onSent)p.o.onSent(how,p.obj);ended(p);return;}
      var k=p.i,q=p.posts[p.i++];
      var o2={method:'POST',credentials:'same-origin',body:q.data,redirect:'follow',keepalive:!q.plain&&small(q.data)};
      if(p.o.json)o2.headers={'Accept':'application/json'};
      fetch(q.action,o2).then(function(r){
        if(p.o.json){   /* JSON 답(이슈 #20293 판 2) — 받음은 r.ok 와 본문 ok, 거절 글은 본문 error. 본문이 JSON 이 아니면(일반 500 화면·로그인 화면) obj 없음 = 거절 */
          Promise.resolve().then(function(){return r.json();}).catch(function(){return null;}).then(function(obj){
            if(!r.ok||!obj||obj.ok===false){fail(p,k,(obj&&obj.error)||(k?PART:NOTOOK));return;}
            p.obj=obj;next();
          });
          return;
        }
        if(!backHere(r)){
          if(k||!p.o.why){fail(p,k,k?PART:NOTOOK);return;}
          r.text().then(p.o.why).catch(function(){return '';}).then(function(t){fail(p,k,t||NOTOOK);});
          return;
        }
        if(nxOf(r)==='refused'){fail(p,k,'받지 않은 답이 있다 — 제안이 바뀌었거나 이미 답했다',true);return;}
        next();
      },function(){fail(p,k,k?PART:'보내지 못했다 — 행을 되살렸다');});
    })();
  }
  function nxOf(r){try{return new URL(r.url,location.href).searchParams.get('nx')||'';}catch(x){return '';}}
  /* ok: 받아진 POST 수(앞에서부터), refused: 서버가 일부 결정만 받지 않았다(`nx=refused`) — 그 POST 의 나머지 결정은 받아졌다 */
  function fail(p,ok,text,refused){
    land(p);
    /* 떠날 때 beacon 으로 낸 뒤 POST(q.beamed)도 나간 것이다 — 남은 것으로 돌려주면 다시 눌러 두 번 간다 */
    var sent=p.posts.filter(function(q,j){return j<(ok||0)||q.beamed;});
    p.posts=p.posts.filter(function(q,j){return j>=(ok||0)&&!q.beamed;});
    if(!ok&&sent.length)text=PART;
    if(p.o.back)text=text.replace('행을 되살렸다',function(){return p.o.back;});
    p.restore();p.restore=function(){};
    loud(p,text);
    if(p.o.onFail)p.o.onFail({sent:sent,left:p.posts,refused:!!refused});
    ended(p);
  }
  /* 다른 것이 기다리는 중이면 그 토스트를 걷지 않는다 — 걷으면 toast() 가 그것을 바로 보내 되돌리기를 잃는다(이슈 #2312) */
  function loud(p,text){if(pend&&pend!==p&&toastEl&&toastEl===pend.el)note(pend,text);else toast(text);}
  /* 보내기가 끝난 뒤로 미뤄 둔 일(`takeBack`) */
  function ended(p){var f=p.after;p.after=null;if(f)f();}
  /* 기다리는 것의 토스트에 실패 글 한 줄 — 위쪽에 서서 단추 자리를 밀지 않는다(CSS `.nx-fail-on`). 둘째 실패는 같은 줄을 바꾼다 */
  function note(p,text){
    p.failText=text;var n=p.noteEl;
    if(!n){n=document.createElement('span');n.className='nx-fail';n.setAttribute('role','alert');
      p.el.insertBefore(n,p.el.firstChild||null);p.el.classList.add('nx-fail-on');p.noteEl=n;}
    n.textContent=text;
  }
  function defer(form,o){
    o=o||{};
    var carry=pend&&pend.failText&&toastEl&&toastEl===pend.el?pend.failText:'';   /* 앞 것에 붙어 있던 실패 글은 새 토스트로 옮긴다 */
    if(pend)send(pend,'now');
    var row=o.row||form.closest('[data-swipe-l],[data-swipe-r]');
    var p={at:Date.now(),posts:o.posts||[{action:form.action,data:new URLSearchParams(new FormData(form))}],o:o,done:false,
           restore:row&&!o.keep?fold(row,o):function(){}};
    pend=p;
    p.timer=setTimeout(function(){send(p,'timer');},T.undo);
    var text=o.text||'';
    toast(text,function(){withdraw(p);},text.indexOf('{s}')>=0?Date.now()+T.undo:0,o.now?function(){now(p);}:null);
    p.el=toastEl;
    if(carry)note(p,carry);
    vet(p);
    return p;
  }
  function withdraw(p){
    if(p.done)return;p.done=true;clearTimeout(p.timer);if(pend===p)pend=null;
    p.restore();if(p.o.onUndo)p.o.onUndo();
    if(p.failText&&!pend)toast(p.failText);   /* 다른 것이 기다리는 중이면 그 토스트를 걷지 않는다 */
  }
  /* 그것의 토스트가 아직 서 있으면 걷는다 */
  function hush(p){
    if(!toastEl||toastEl!==p.el)return false;
    toastEl.remove();toastEl=null;clearTimeout(toastTimer);clearInterval(toastTick);toastTick=0;
    return true;
  }
  /* 들고 있는 답의 친 글을 서버의 문에 먼저 묻는다(`web/secretgate.js`). 보기만 고른 답은 묻지 않는다. 묻는 동안 화면을 떠나면 beacon 으로 나가고
     (`p.left`) 서버가 비밀값이면 거절한다 — 돌아와 고른 답은 그 POST 하나의 것이다(`takeBack`) */
  var asking=[];
  function typed(data){
    var hit=false;
    new URLSearchParams(data).forEach(function(v,k){if(/^(d\d+_)?(text|note)$/.test(k)&&/\S/.test(v))hit=true;});
    return hit;
  }
  function vet(p){
    var G=window.wdSecret;if(!G||!G.check)return;
    var list=p.posts.filter(function(q){return typed(q.data);}),i=0,back=[],again=[],all=p.posts.length;
    if(!list.length)return;
    p.asking=true;asking.push(p);
    function over(){p.asking=false;asking=asking.filter(function(x){return x!==p;});}
    (function next(){
      while(p.left&&i<list.length&&!list[i].beamed)i++;      /* 브라우저가 beacon 을 안 받아 보통 요청으로 간 것 — `fetch` 가 스스로 묻는다 */
      if(i>=list.length){over();if(p.left)takeBack(p,back,again,all);else if(p.due)send(p,p.due);return;}
      var q=list[i++];
      G.check(q.action,q.data,function(){return !p.done||!!p.left;}).then(function(a){
        if(p.done&&!p.left){over();return;}              /* 묻는 동안 되돌렸다 */
        if(!p.left){if(a==='edit'){over();hush(p);withdraw(p);return;}}
        else if(q.beamed){if(a==='edit')back.push(q);else if(a==='allow')again.push(q);}      /* 떠나기 전에 넘긴 것은 받아졌다 */
        next();
      });
    })();
  }
  /* 떠나며 낸 것 가운데 거절된 POST 만 되돌린다. back 은 고쳐 쓸 것, again 은 「그대로」라 한 번 더 낼 것 — 다른 POST 는 이미 받아져, 함께 되돌리면
     답한 결정이 다시 열려 보이고 다시 내면 「이미 답했다」로 거절된다. 아직 오가는 것이 있으면 그 끝(onSent·onFail)이 거절된 것까지 답한 것으로 치니
     그 뒤에 한다 */
  function takeBack(p,back,again,all){
    if(going.indexOf(p)>=0){p.after=function(){takeBack(p,back,again,all);};return;}
    if(!back.length&&!again.length)return;
    hush(p);if(!again.length)p.restore();
    if(p.o.onBack)p.o.onBack(back.concat(again),again);
    if(back.length&&back.length<all)loud(p,PART);
    if(!again.length)return;
    p.done=p.left=false;p.posts=again;again.forEach(function(q){q.beamed=q.plain=false;});
    send(p,'now');
  }
  /* 지금 보내기 — 보냈으면 참. 이미 나갔거나(시간 만료·떠남) 되돌렸거나 첫 누름 직후면 아무것도 안 한다 */
  function now(p){
    if(!p||p.done||Date.now()-p.at<T.again)return false;
    buzz();send(p,'now');
    hush(p);
    return true;
  }
  /* 떠날 때 o.hand({posts, until}) 가 참을 주면 그쪽이 이어 맡은 것이다(이슈 #20683, 결정의 답만 준다) — 여기서는 더 세지도 보내지도 않는다.
     끝은 받은 쪽이 듣고 제 콜백으로 잇는다 */
  function give(p){
    var ok=false;
    if(!p.o.hand||p.done||p.asking)return false;   /* 묻는 중인 답은 안 건넨다 — beacon 으로 나간다 */
    try{ok=!!p.o.hand({posts:p.posts.map(function(q){return {action:q.action,data:String(q.data),dids:q.dids};}),until:p.at+T.undo});}catch(x){ok=false;}
    if(!ok)return false;
    p.done=p.held=true;clearTimeout(p.timer);if(pend===p)pend=null;
    if(hush(p)&&p.failText)toast(p.failText);
    return true;
  }
  /* 밖에도 낸다(`esqSwipe.leave`) — 새로 고침처럼 엔진이 떠나기 전에 못 듣는 길을 화면 스크립트가 알린다(web/batch.js) */
  function leave(dying){
    var was=going.slice();
    asking.slice().forEach(function(p){if(p!==pend)send(p,'beacon',dying);});   /* 새 유예에 밀려 답을 기다리던 것 */
    if(pend&&!give(pend))send(pend,'beacon',dying);
    /* 차례로 보내던 것의 뒤 몫 — beacon 이 안 받은 것은 앞 것이 끝난 뒤 제 차례에 나간다 */
    was.forEach(function(p){p.posts.slice(p.i).forEach(function(q){if(!q.beamed)beam(q);});});
  }
  document.addEventListener('visibilitychange',function(){if(document.visibilityState==='hidden')leave();});
  window.addEventListener('pagehide',function(){leave(true);});
  /* 우리 화면이 떠나게 하는 것(링크 누름·폼 제출·화면 넘기기)이면 문서가 살아 있을 때 보낸다 — 떠나는 중(pagehide)에 쏜 beacon 은
     잃을 수 있다(task-3 실측). 다른 처리가 막은(defaultPrevented) 누름·새 탭·같은 쪽 조각 이동은 떠나지 않으니 그대로 기다린다.
     창(window) 거품 단계라 화면 스크립트의 처리가 먼저 끝난 뒤에 본다. */
  function leaves(a,e){
    if(!a||a.hasAttribute('download')||(a.target&&a.target!=='_self'))return false;
    if(e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return false;
    var h=a.getAttribute('href');if(!h||h.charAt(0)==='#')return false;
    try{var u=new URL(a.href,location.href);
      if(u.protocol!=='https:'&&u.protocol!=='http:')return false;   /* 스크립트·메일 링크 등은 쪽을 안 떠난다 */
      if(u.origin!==location.origin)return true;
      return !(u.pathname===location.pathname&&u.search===location.search&&u.hash);}catch(x){return false;}
  }
  window.addEventListener('click',function(e){
    if((!pend&&!going.length)||e.defaultPrevented||!e.target||!e.target.closest)return;
    if(leaves(e.target.closest('a[href]'),e))leave();
  });
  window.addEventListener('submit',function(e){
    if((!pend&&!going.length)||e.defaultPrevented)return;
    var f=e.target;if(f&&f.target&&f.target!=='_self')return;
    leave();
  });

  /* ── 탭·길게 누르기 → 상세 시트(Task 4) ──────────────────────────────────────────────────────────────
     detail(뿌리, 행, c) — 쓰는 쪽이 행 안에서 무엇을 읽을지 알려 준다:
       c.title 제목 링크 · c.meta 메타 줄 · c.extra 「그 밖에」 등 덧줄 · c.acts 행에 보이는 동작(주·보조 — 안 보이는 것은 뺀다) ·
       c.menu ⋯ 메뉴 항목 · c.group 시트 안 이전·다음이 도는 묶음(카드) · c.key 행을 다시 찾는 속성(조각이 다시 끼워졌을 때) ·
       c.primary 주 동작을 가리는 선택자(맨 아래 채운 단추로) · c.lines 나머지를 글 줄로(행 → 판 부품, web/rowpanel.js, 이슈 #2308) ·
       c.full 이 선택자에 맞는 행은 시트를 92% 로 연다(결정 판, 이슈 #2349) · c.open(시트, 행)은 시트를 채울 때마다(옆 행으로 넘길 때도),
       c.close() 는 닫힐 때 부른다(이슈 #20018 — 누를 때 받는 덧줄). 시트 안에 `[data-dirty]` 가 있으면 좌우 넘김을 멈춘다.
       c.tap 이 false 면 탭·길게 누르기로는 안 열고 `openRow` 로만 연다(부르는 쪽이 따로 연다 — 처음 쓴 머리 「더 보기」는 이슈 #20111 판 3 이 걷었다).
       c.tap 이 'hold' 면 탭은 엔진이 손대지 않고(행 자신의 누름 처리가 그대로 — 배치 타일, web/batch.js) 길게 누르기만 시트를 연다.
       c.lift(행, pointerId, x, y) 는 길게 누르기가 닿은 순간 부른다(이슈 #20152 「내가 할 일」 끌기) — 참을 돌려주면 시트를 열지 않고 그 손가락을
       쓰는 쪽에 넘긴다(진동·그대로 뗐을 때의 시트는 쓰는 쪽이 `openRow` 로). 거짓이면 종전대로 시트다.
       c.go(행)은 그 행의 도착지다(이슈 #20169) — 누를 요소(행의 원래 링크 — 그 화면 처리·`target=_blank` 를 그대로 타게 `click()`)나
       주소 글(`location.assign`), 없으면 null. **도착지는 그냥 가는 링크여야 한다** — 바꾸는 동작(폼·단추)을 내면 안 된다.
     탭 = 폰 판정에서 행의 단추·링크·폼·summary 가 아닌 곳을 누르고 8px 안에서 뗀다 → `c.go` 가 도착지를 내면 그리로 간다(시트 없음),
       도착지가 없으면(null·`c.go` 없음) 시트(제목·메타·덧줄·동작). 탭은 바꾸는 동작을 하지 않는다(이슈 #20169 — 누름은 도착지, 길게는 시트).
     길게 누르기 = 누른 뒤 T.hold 동안 8px 를 안 넘는다 → 진동 + 같은 시트를 동작 먼저로. 8px 를 넘으면(밀기·스크롤) 취소.
       누르는 동안 행에 진행(`esqFeel.hold` — `holding`·`--hold` 0→1, 행이 눌려 들어가고 왼쪽 테가 찬다)이 같은 시계로 돌고, 발동 전에
       8px 넘음·놓음·취소면 스프링으로 되감긴다(이슈 #20186). 발동은 이 타이머가 정한다.
       길게 눌러 연 뒤 손을 뗄 때 오는 click 은 시트가 삼킨다(web/sheet.js `armSuppress`) — 도착지로 가지 않는다.
     시트의 동작은 행 동작을 **복제한 것**이고 탭이라 바로 실행한다(밀기의 10초 지연은 없다) — 누르면 시트를 닫고 행의 원래
     단추·링크를 누른다(그 화면의 처리 — 봤음 토스트·맡기기 알림 — 를 그대로 타게). 고를 칸이 있는 폼(보관 기한 등)이나 원래가
     문서에서 떨어졌으면 복제한 폼이 제 값으로 바로 보낸다. 시트 껍데기는 web/sheet.js `window.esqSheet` 다. */
  var dets=[],tp=null,cur=null,CTL='a,button,form,summary,input,select,textarea,label,details';
  function detail(rootSel,rowSel,c){dets.push({root:rootSel,row:rowSel,c:c||{}});}
  function findDet(target){
    if(!target||!target.closest)return null;
    for(var i=0;i<dets.length;i++){
      var row=target.closest(dets[i].row);
      if(row&&row.closest(dets[i].root))return {d:dets[i],row:row};
    }
    return null;
  }
  function sheetApi(){return window.esqSheet||null;}
  function rowActs(row,c){
    var out=[];
    if(c.acts)[].forEach.call(row.querySelectorAll(c.acts),function(el){if(el.getClientRects().length&&shown(el))out.push(el);});
    if(c.menu)[].forEach.call(row.querySelectorAll(c.menu),function(el){out.push(el);});
    return out;
  }
  function strip(el){   /* 복제본에서 행 몫 표식을 뗀다 — 같은 id·밀기 폼 표식·행 Enter 표적이 둘 생기지 않게 */
    [el].concat([].slice.call(el.querySelectorAll('*'))).forEach(function(x){
      ['id','data-sw','data-nav-main','data-nav-item','draggable'].forEach(function(a){x.removeAttribute(a);});
    });
    return el;
  }
  function build(row,c,first){
    var acts=rowActs(row,c),box=document.createElement('div');
    var head=document.createElement('div');head.className='shead sd-head';
    var t=c.title&&row.querySelector(c.title),a=t?strip(t.cloneNode(true)):document.createElement('b');
    a.className='sd-t';head.appendChild(a);
    var x=document.createElement('button');x.type='button';x.className='sclose';x.setAttribute('aria-label','닫기');x.textContent='×';
    head.appendChild(x);box.appendChild(head);
    var body=document.createElement('div');body.className='sd-body';
    var list=document.createElement('div');list.className='sd-acts'+(c.lines?' sd-lines':'');
    var foot=null;
    acts.forEach(function(el,i){
      var k=strip(el.cloneNode(true));k.setAttribute('data-sd',String(i));if(c.lines)k.hidden=false;
      /* 행 → 판 부품(이슈 #2308, c.primary·c.lines): 주 동작은 시트 맨 아래 채운 단추 하나(엄지 자리), 나머지는 글 줄(아이콘 + 이름).
         위험 동작(`data-rp-danger`)은 `--danger` 글자. 그 밖 화면은 종전 그대로 단추 꼴 한 가지(.sd-b) — 행의 단추 꼴(테두리·흐린
         보조)은 행 자리 몫이다. 폼의 class 는 둔다(화면 처리의 표적) */
      var pri=!!(c.primary&&el.matches(c.primary));
      var cls=pri?'sd-b sd-pri':(c.lines?'sd-b sd-line':'sd-b');
      [k].concat([].slice.call(k.querySelectorAll('button,a'))).forEach(function(x){if(x.matches('button,a'))x.className=cls;});
      if(el.matches('[data-rp-danger]'))k.classList.add('sd-danger');
      if(pri){foot=document.createElement('div');foot.className='sd-foot';foot.appendChild(k);}
      else list.appendChild(k);
    });
    var info=document.createDocumentFragment(),m=c.meta&&row.querySelector(c.meta);
    if(m){var p=document.createElement('p');p.className='sd-m';p.innerHTML=m.innerHTML;info.appendChild(p);}
    if(c.extra)[].forEach.call(row.querySelectorAll(c.extra),function(el){var k=strip(el.cloneNode(true));k.classList.add('sd-x');info.appendChild(k);});
    /* 글 줄 시트(c.lines)는 길게 눌러도 같은 순서다 — 꼬리·덧줄 → 줄 → 주 단추(판단 4: 길게 누르기는 행 누름과 같은 판) */
    if(first&&!c.lines){body.appendChild(list);body.appendChild(info);}else{body.appendChild(info);body.appendChild(list);}
    if(foot)body.appendChild(foot);
    box.appendChild(body);
    cur.row=row;cur.acts=acts;
    return box.innerHTML;
  }
  function refind(){
    var k=cur.d.c.key,v=k&&cur.row.getAttribute(k);
    if(!v)return null;
    var n=document.querySelector(cur.d.row+'['+k+'="'+(window.CSS&&CSS.escape?CSS.escape(v):v)+'"]');
    return n&&n.closest(cur.d.root)?n:null;
  }
  /* 시트 안 좌우 넘김 — 같은 묶음의 **보이는** 이전·다음 행(접힌 `hidden`·「더 보기」 안·접혀 나간 행은 건너뛴다). 끝이면 그대로.
     닫힌 <details> 안 행은 Chromium 에서 높이를 쥔 채 남기도 한다 — 그려지는지는 checkVisibility 로 한 번 더 본다(배치 자리 절, 이슈 #20223) */
  function side(step){
    if(document.querySelector('.sheet [data-dirty]'))return;   /* 판에서 고른 것을 바꿨다 — 넘기면 잃는다(이슈 #2349 판단 85) */
    var S=sheetApi();if(!cur||!S)return;
    var row=cur.row.isConnected?cur.row:refind();if(!row)return;
    var g=(cur.d.c.group&&row.closest(cur.d.c.group))||row.parentNode;
    var list=[].filter.call(g.querySelectorAll(cur.d.row),function(r){return shown(r)&&(!r.checkVisibility||r.checkVisibility())&&r.closest(cur.d.root);});
    var i=list.indexOf(row),n=i<0?null:list[i+step];
    if(!n)return;
    S.swap(build(n,cur.d.c,cur.first),{full:!!(cur.d.c.full&&n.matches(cur.d.c.full))});
    opened(n,cur.d.c);
  }
  function opened(row,c){
    var s=document.querySelector('.sheet.sdet');if(!s)return;
    if(window.wdKeep)window.wdKeep.restore(s);      /* 시트의 폼은 열 때마다 새로 베낀 것이다 — 쓰던 글을 되살린다 */
    if(c.open)c.open(s,row);
  }
  function openFor(row,d,first,pid){
    var S=sheetApi();if(!S)return false;
    cur={d:d,first:first,row:row,acts:[]};
    if(!S.open(build(row,d.c,first),{onSide:side,onClose:d.c.close,hold:pid,from:row.matches('a[href]')?row:(row.querySelector('a[href]')||null),full:!!(d.c.full&&row.matches(d.c.full))}))return false;
    opened(row,d.c);return true;
  }
  /* 화면 스크립트가 행의 상세 시트를 연다(주소 조각으로 열기, web/rowpanel.js `show`) — 탭과 같은 시트다 */
  function openRow(row){var h=findDet(row);return !!h&&h.row===row&&openFor(row,h.d,false,null);}
  /* 길게 누르기 진행을 되감는다(발동 전 8px 넘음·놓음·취소·새 누름) */
  function unhold(me){if(me&&me.H){var H=me.H;me.H=null;H.cancel();}}
  function clearTp(){if(tp){clearTimeout(tp.timer);unhold(tp);tp=null;}}
  document.addEventListener('pointerdown',function(e){
    clearTp();
    if(!e.isPrimary||!phone()||(e.pointerType==='mouse'&&e.button!==0))return;
    var S=sheetApi();if(!S||S.isOpen())return;
    if(owned(e.target))return;   /* 정렬 손잡이(이슈 #20011)를 잡고 가만히 있어도 시트를 열지 않는다 — 끌기 몫이다 */
    var hit=findDet(e.target);if(!hit||e.target.closest('input,select,textarea,[contenteditable],.ra,.ra-g'))return;   /* ⋯ 와 「맡기기」(이슈 #20619)는 제 누름이 있다 */
    if(hit.d.c.tap===false)return;
    if(hit.row.matches('a.rp-row'))return;   /* 링크 행(`a.rp-row`)은 판·시트가 없다 — 길게 눌러도 빈 시트를 열지 않는다 */
    var me={row:hit.row,d:hit.d,pid:e.pointerId,x:e.clientX,y:e.clientY,moved:false,long:false,up:false};
    me.H=EF.hold(hit.row);   /* 진행(`holding`·`--hold`)은 같은 시계 — 발동은 이 타이머가 정한다 */
    me.timer=setTimeout(function(){
      if(tp!==me||me.moved||me.up||!me.row.isConnected){unhold(me);return;}
      me.long=true;
      var H=me.H;me.H=null;if(H)H.end();
      if(sw&&sw.pid===me.pid){sw.dead=true;}   /* 시트를 연 손가락은 이제 행을 밀지 않는다 */
      if(me.d.c.lift&&me.d.c.lift(me.row,me.pid,me.x,me.y))return;   /* 들기(c.lift) — 시트를 열지 않고 손을 넘긴다 */
      buzz();
      openFor(me.row,me.d,true,me.pid);
    },T.hold);
    tp=me;
  },{passive:true});
  document.addEventListener('pointermove',function(e){
    if(!tp||e.pointerId!==tp.pid||tp.moved)return;
    if(Math.abs(e.clientX-tp.x)>=T.slop||Math.abs(e.clientY-tp.y)>=T.slop){tp.moved=true;clearTimeout(tp.timer);unhold(tp);}   /* 8px 방향 판정 — 밀기·스크롤 몫 */
  },{passive:true});
  document.addEventListener('pointerup',function(e){if(tp&&e.pointerId===tp.pid){tp.up=true;clearTimeout(tp.timer);unhold(tp);}});
  /* 길게 누르는 동안 브라우저의 길게 누르기(글 고르기·링크 메뉴)가 손짓을 가져가지 않게.
     Chrome 은 제 길게 누르기 문턱에 닿은 순간 손가락 자리를 다시 짚어 contextmenu 를 낸다. 그 문턱이 우리 `T.hold`(500ms)보다
     늦으면 그때 그 자리는 이미 시트가 덮어 사건이 시트 안 링크로 가고 `findDet` 이 빗나간다 — 시트를 연 손가락이 아직 눌려 있는
     동안(`long && !up`)은 어디서 난 사건이든 막는다(이슈 #20254, 사람 말 「안 뜰 때도 있다」가 이 경합) */
  document.addEventListener('contextmenu',function(e){if(phone()&&tp&&((tp.long&&!tp.up)||findDet(e.target)))e.preventDefault();});
  document.addEventListener('click',function(e){
    var t=e.target;if(!t||!t.closest)return;
    /* 시트 안 동작 — 시트를 닫고 행의 원래 단추·링크를 누른다 */
    var k=t.closest('.sheet [data-sd]');
    if(k&&cur){
      var hitc=t.closest('button,a,input[type=submit]');if(!hitc||!k.contains(hitc))return;
      var S=sheetApi();if(S)S.close('act');   /* 동작 때문에 닫혔다 — 시트는 뒤로 가기 칸을 걷지 않는다(web/sheet.js) */
      var o=cur.acts[+k.getAttribute('data-sd')];
      /* 행 → 판 부품(c.lines, 이슈 #2308 리뷰 I1) — 조각이 다시 끼워져 원래가 떨어졌으면 같은 열쇠의 새 행에서 누르고, 새 행도
         없으면 복제 폼을 보내지 않는다(유예 없이 바로 나가는 길) */
      if(cur.d.c.lines&&(!o||!o.isConnected)){
        var nr=refind();o=nr?rowActs(nr,cur.d.c)[+k.getAttribute('data-sd')]:null;
        if(!o||!o.isConnected){if(!hitc.matches('a[href]'))e.preventDefault();return;}   /* 링크 줄(「이슈 열기」)은 행이 없어도 그대로 간다 */
      }
      if(!o||!o.isConnected||k.querySelector('select,textarea,input:not([type=hidden]):not([type=submit]):not([type=button])'))return;   /* 복제본이 제 값으로 */
      var ks=[k].concat([].slice.call(k.querySelectorAll('button,a,input[type=submit]'))).filter(function(x){return x.matches('button,a,input[type=submit]');});
      var os=[o].concat([].slice.call(o.querySelectorAll('button,a,input[type=submit]'))).filter(function(x){return x.matches('button,a,input[type=submit]');});
      var to=os[ks.indexOf(hitc)];if(!to)return;
      e.preventDefault();to.click();
      return;
    }
    /* 탭 — 누른 그 행에서, 8px 안에서 뗐고 길게 누르기가 아니었다 */
    var p=tp;tp=null;
    if(!p||!p.up||p.moved||p.long||!phone())return;
    if(t.closest(CTL)||t.closest(p.d.row)!==p.row||!p.row.isConnected)return;
    var S2=sheetApi();if(!S2||S2.isOpen())return;
    if(p.d.c.tap==='hold')return;   /* 탭은 행 자신의 몫 — 엔진은 길게 누르기만 */
    var to=p.d.c.go?p.d.c.go(p.row):null;
    if(to&&typeof to==='object'&&to.click){e.preventDefault();to.click();return;}
    if(typeof to==='string'&&to){e.preventDefault();location.assign(to);return;}
    openFor(p.row,p.d,false,null);
  });

  /* ── 옛 「지금」 서브탭 넘기기(Task 5) ────────────────────────────────────────────────────────────────
     화면 본문을 가로로 밀면 옛 「지금」 묶음 서브탭 줄(`[data-subnav="/"]` — 지금 · 맡길 거리)의 켜진 칩 앞·뒤 화면으로
     간다(데스크톱 ←/→ viewTab 과 같은 규칙 — 이웃 칩, 끝에서는 안 감). 보임이 아니라 DOM 에 선 줄을 읽는다(폰 줄은 #522 때
     걷혔다가 #2308 부터 밑줄 탭 한 줄로 보인다 — 읽는 길은 같다). 다른 묶음 화면에는 켜지 않는다 — 이 판은 「지금」 묶음만이다.
     손가락을 본문이 따라가고, 끝 칩 쪽(첫 칩에서 오른쪽·끝 칩에서 왼쪽)은 1/3 만 따라간다. 화면 폭 50% 또는 튕김(놓는 순간
     속도가 민 쪽으로 `K.flingV` 이상이고 `K.flingMin` 넘게)이면 본문이 그 속도를 이어받는 스프링으로 밖으로 미끄러진 끝에
     `location.assign`, 아니면 제자리 스프링(이슈 #20186 — 본문 조각마다 `esqFeel.follow` 하나, 같은 값·같은 스프링이라 함께 간다).
     따라가기는 이 엔진의 포인터 처리다 — 본문 안의 밀 수 있는 행이 같은 누름에 `esqFeel.drag` 를 묶고, Motion 의 끌기는 가로 축
     하나를 한 번에 하나만 받아(먼저 시작한 쪽이 잡는다) 본문에 묶은 끌기는 그 행 위에서 시작하지 못한다 — 한쪽만 밀리는 행
     (맡길 거리 「나중에」)을 반대로 밀어 넘기는 길이 죽는다. 시작하지 않는 자리: 왼쪽 20px · 그 방향 밀기 표식이 있는 행 ·
     입력칸 · 시트·스크림·토스트·하단 탭·드로어 · 검색 창과 대화 상자(`html.sw-open` 동안 전부) · 시트가 아는 끌기 자리 ·
     가로로 스크롤되는 칸 · 상세 시트가 열린 동안 · 확대한 동안 · 글자를 고르는 중. 넘기던 중 둘째 손가락이 닿으면 본문을 제자리로 돌린다.
     이슈의 두 면(정보 `/issues/<n>` · 대화 `/issues/<n>/talk`, 이슈 #20111 판 4 결정 49)도 같은 넘기기다 — 아래 「이슈 면 넘기기」. */
  /* PAGED: 넘기기가 켜지는 묶음 — 「지금」 하나였는데 그 묶음 서브탭 줄(`[data-subnav="/"]`)은 #20145 판 2 로 걷혀 어느 화면에도
     없다. 칩 줄이 없으면 `neighbour` 가 이슈 면(`faceNext`)을 읽으니 지금 실제로 도는 갈래는 이슈 면 넘기기 하나다 */
  var PAGED=['/'],PG_SKIP='input,textarea,select,[contenteditable],.sheet,.sheetscrim,.toast,nav,aside.drawer,.fab,.fabscrim,.edgeband,'+
      '.sw-layer,.sw-sheet,.sw-sheet-scrim,[role=dialog],dialog,[aria-modal=true],'+   /* 검색 창(web/searchwin.js)은 제 가로 넘김(종류 탭)을 쓴다 */
      '.ask-chip,'+   /* 여기서 묻기 단추(web/herask.js) — 판은 role=dialog 라 위 줄에 든다 */
      '.sc-dockwrap,.tk-menu,.tk-tlp,.tk-msheet,.tk-bgp';   /* 대화 면의 작성 줄(＋ 서랍·오가기 줄 포함)과 ⋮ 메뉴·판 */
  var pg=null,lastPage=null;
  /* 두 손가락으로 확대한 동안은 가로 손짓이 확대된 화면을 옮기는 몫이다 — 넘기기를 시작하지 않고 body 의 touch-action 도 푼다 */
  function zoomed(){var v=window.visualViewport;return !!(v&&v.scale>1.01);}
  function owned(t){return !!(window.esqSheet&&esqSheet.owned&&esqSheet.owned(t));}   /* 시트가 아는 끌기 자리(정렬 손잡이·달력 등) */
  function chipRow(){return document.querySelector('[data-subnav="'+PAGED[0]+'"]');}
  function neighbour(dir){   /* dir 'l' = 손가락이 왼쪽 → 다음 칩, 'r' → 앞 칩. 없으면 null(끝) */
    var row=chipRow();if(!row)return faceNext(dir);
    var cs=[].slice.call(row.querySelectorAll('a.chip[href]')),on=-1;
    for(var i=0;i<cs.length;i++)if(cs[i].classList.contains('on'))on=i;
    if(on<0)return undefined;
    var n=cs[on+(dir==='l'?1:-1)];
    return n?n.getAttribute('href'):null;
  }
  /* ── 이슈 면 넘기기(이슈 #20111 판 4 결정 49·14) ──
     이슈 정보 면과 대화 면은 머리 면 전환 `nav.faces[data-iid]`(정보 · 대화 차례, 지금 면은 `aria-current="page"`)를 서브탭 줄처럼
     읽는다 — 정보 면에서 왼쪽 밀기는 대화, 대화 면에서 오른쪽 밀기는 정보, 반대쪽은 1/3 만 따라온다. 문턱·시작하지 않는 자리는 위와
     같고, 대화 면의 작성 줄과 열린 ＋ 서랍·⋮ 메뉴·판 동안을 더 비운다. 면을 옮길 때(밀기 · 면 탭 · 「이 화면」 「대화」 칸이 누르는 탭 ·
     서랍 「이슈 정보」 · 대화 제목 덩이 — 링크에 `data-face-go`)는 폰에서만 `location.replace` 다 — 몇 번을 오가도 기기의 뒤로 한 번이면
     이슈에 들어오기 전 화면이다. 데스크톱·마우스 창은 링크 기본(기록을 쌓는다) 그대로다. 대화 면은 문서 이동이라 미끄러짐은 떠나기
     전 스프링 뿐이고, 밀 본문이 없으면 움직임 없이 간다. */
  var FACE_OPEN='.tk-drawer,.tk-menu,.tk-tlp,.tk-msheet,.tk-bgp';   /* 열려 있으면(hidden 이 아니면) 넘기지 않는 대화 면 판 */
  function faceNav(){return document.querySelector('nav.faces[data-iid]');}
  function faceNext(dir){
    var nav=faceNav();if(!nav)return undefined;
    var as=[].slice.call(nav.querySelectorAll('a[href]')),on=-1;
    for(var i=0;i<as.length;i++)if(as[i].getAttribute('aria-current')==='page')on=i;
    if(on<0)return undefined;
    var n=as[on+(dir==='l'?1:-1)];
    return n?n.getAttribute('href'):null;
  }
  function faceBusy(){
    if(document.documentElement.classList.contains('focus-on'))return true;      /* 집중 보기 — 면 줄이 안 보일 때 면이 바뀌면 길을 잃는다(이슈 #20741) */
    return [].some.call(document.querySelectorAll(FACE_OPEN),function(el){return !el.hidden;})||!!document.querySelector('dialog[open]');
  }
  /* 기다리는 지연 동작은 떠나기 전에 보낸다. 옮기기 직전 이 면의 들어온 곳을 넘긴다 — 넘어간 면의 뒤로 단추 이름(web/stageback.js swap) */
  function faceGo(href){leave();try{if(window.wdStage&&wdStage.swap)wdStage.swap(href);}catch(x){}location.replace(href);}
  function selecting(){try{var s=window.getSelection&&getSelection();return !!s&&String(s)!=='';}catch(x){return false;}}
  document.addEventListener('click',function(e){
    if(e.defaultPrevented||!phone()||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    var a=e.target&&e.target.closest?e.target.closest('nav.faces[data-iid] a[href],a[data-face-go]'):null;
    if(!a||(a.target&&a.target!=='_self'))return;
    e.preventDefault();faceGo(a.getAttribute('href'));
  });
  function hscroll(t){
    for(var el=t;el&&el!==document.body&&el.nodeType===1;el=el.parentElement){
      if(el.scrollWidth>el.clientWidth+1){var ox=getComputedStyle(el).overflowX;if(ox==='auto'||ox==='scroll')return true;}
    }
    return false;
  }
  /* 밀리는 본문 — 머리(.top)·서브탭 줄 뒤부터 하단 탭 앞까지의 body 자식 가운데 화면에 붙박이(fixed)가 아닌 것 */
  function pageEls(){
    var out=[],after=false;
    [].forEach.call(document.body.children,function(el){
      if(el.classList.contains('top')){after=true;return;}
      if(!after||el.tagName==='SCRIPT'||el.tagName==='STYLE'||el.tagName==='NAV'||el.hasAttribute('data-subnav'))return;
      var p=getComputedStyle(el).position;if(p==='fixed'||p==='absolute'||!shown(el))return;
      out.push(el);
    });
    return out;
  }
  var porig=new WeakMap(),paging=false;   /* porig: 본문 조각 → 넘기기 전 style 글(스프링 도중 다시 넘겨도 처음 글) · paging: 넘어가는 중 */
  function pageF(el){return EF.follow(el,'x');}
  function pageSet(p,px){p.els.forEach(function(el){pageF(el).set(px);});}
  function pageBack(p,v){
    p.els.forEach(function(el,i){pageF(el).to(0,{velocity:v||0}).then(function(ok){if(ok){setCss(el,p.css[i]);porig.delete(el);}});});
  }
  document.addEventListener('pointerdown',function(e){
    /* 둘째 손가락(또는 끝을 못 받은 앞 손짓)이면 넘기던 본문을 제자리로 — 그냥 버리면 본문이 밀린 채 굳는다 */
    if(pg&&pg.on){var p0=pg;pg=null;pageBack(p0);}else pg=null;
    if(!e.isPrimary||!phone()||(e.pointerType==='mouse'&&e.button!==0))return;
    if(e.clientX<T.edge||e.wdStageEdge||(window.esqSheet&&esqSheet.isOpen())||zoomed())return;   /* wdStageEdge: 행 밀기와 같다 */
    if(paging)return;                           /* 넘어가는 중 — 떠나기로 했다 */
    if(document.documentElement.classList.contains('sw-open'))return;   /* 검색 창이 열려 있다 */
    var t=e.target;if(!t||!t.closest||t.closest(PG_SKIP)||owned(t)||hscroll(t)||selecting())return;
    if(neighbour('l')===undefined)return;   /* 옛 「지금」 묶음 화면도 이슈 면도 아니다 */
    var face=!chipRow();
    if(face&&faceBusy())return;
    pg={pid:e.pointerId,x:e.clientX,y:e.clientY,target:t,on:false,dead:false,dir:null,href:null,dx:0,els:null,css:null,face:face};
  },{passive:true});
  document.addEventListener('pointermove',function(e){
    if(!pg||pg.dead||e.pointerId!==pg.pid)return;
    var dx=e.clientX-pg.x,dy=e.clientY-pg.y;
    if(!pg.on){
      if(Math.abs(dx)<T.slop&&Math.abs(dy)<T.slop)return;
      if(Math.abs(dy)>=Math.abs(dx)){pg.dead=true;return;}
      pg.dir=dx<0?'l':'r';
      /* 그 방향 밀기 표식이 있는 행은 행 밀기 몫 · 행 밀기가 이미 시작됐거나 상세 시트가 열렸으면 손대지 않는다 */
      if(pg.target.closest('[data-swipe-'+pg.dir+']')||(sw&&sw.on)||(window.esqSheet&&esqSheet.isOpen())){pg.dead=true;return;}
      pg.href=neighbour(pg.dir);
      pg.els=pageEls();
      pg.css=pg.els.map(function(el){if(!porig.has(el))porig.set(el,el.getAttribute('style'));return porig.get(el);});
      if(!pg.els.length&&!pg.face){pg.dead=true;return;}   /* 이슈 면은 밀 본문이 없어도 넘긴다(움직임 없이) */
      pg.on=true;
      pg.els.forEach(function(el){el.style.transition='none';});
    }
    pg.dx=pg.dir==='l'?Math.min(0,dx):Math.max(0,dx);
    pageSet(pg,Math.round(pg.href?pg.dx:pg.dx/3));   /* 끝 칩 쪽은 1/3 만 따라간다 */
  },{passive:true});
  document.addEventListener('pointerup',function(e){
    if(!pg||e.pointerId!==pg.pid)return;
    var p=pg;pg=null;if(!p.on)return;
    if(e.pointerType==='mouse')eatClick();
    var d=Math.abs(p.dx),v=p.els.length?pageF(p.els[0]).velocity():0;   /* 놓는 순간 속도(최근 표본) — 밀 본문이 없는 이슈 면은 거리만 */
    if(p.href&&(d>=window.innerWidth*T.swipe||(p.dx*v>0&&Math.abs(v)>=T.flingV&&d>=T.flingMin))){
      buzz();
      lastPage=p;paging=true;   /* 넘어가는 중에는 다시 잡지 않는다 — 떠나기로 했다 */
      var to=p.dir==='l'?-window.innerWidth:window.innerWidth;
      Promise.all(p.els.map(function(el){return pageF(el).to(to,{velocity:v});
      })).then(function(){if(p.face)faceGo(p.href);else{leave();location.assign(p.href);}});   /* 기다리는 지연 동작은 떠나기 전에 보낸다 */
    }else pageBack(p,v);
  });
  /* bfcache 로 돌아오면 밖으로 미끄러진 본문을 넘기기 전 style 글로(transition:none 이 남지 않게) */
  window.addEventListener('pageshow',function(e){
    if(!e.persisted)return;
    var p=lastPage;lastPage=null;paging=false;
    pageEls().forEach(function(el){var i=p?p.els.indexOf(el):-1;porig.delete(el);
      if(i>=0)setCss(el,p.css[i]);else{el.style.transition='';el.style.transform='';}});
  });
  /* 폰 이슈 면(옛 「지금」 묶음 화면도)은 본문 가로 손짓을 스크립트가 받는다(세로 스크롤·확대는 브라우저 그대로). 확대한 동안은 표식을 떼
     touch-action 을 브라우저에 돌려준다(확대된 화면의 가로 이동) */
  var PAGED_HERE=neighbour('l')!==undefined;
  /* `sw-zoom` 은 어느 화면에서나 단다 — 밀 수 있는 행의 touch-action(web/shell.css)도 확대한 동안 브라우저에 돌려준다 */
  function pageMark(){var z=zoomed(),h=document.documentElement.classList;h.toggle('sw-zoom',z);h.toggle('sw-page',PAGED_HERE&&!z);}
  pageMark();if(window.visualViewport)visualViewport.addEventListener('resize',pageMark);

  /* ── 첫 행 힌트(Task 5) — 세션당 한 번(sessionStorage['sw-hint']) 밀 수 있는 첫 보이는 행이 표식 방향으로 32px 스프링으로
     밀렸다 돌아온다(`esqFeel.follow(행).to` — 이슈 #20186). 그새 손가락이 끌면 힌트는 거기서 멈추고 그 손짓이 행을 맡는다.
     동작 줄이기면 건너뛴다. hint(sel) 은 쓰는 쪽이 고른 행 선택자 — 조각이 늦게 와도 15초 안에 찾는다. */
  function ssGet(k){try{return sessionStorage.getItem(k);}catch(x){return '1';}}   /* 저장소가 막혔으면 힌트를 안 낸다 */
  function ssSet(k,v){try{sessionStorage.setItem(k,v);}catch(x){}}
  function hint(sel){
    if(still()||!phone()||ssGet('sw-hint'))return;
    var mo=null,quit=0;
    function tryNow(){
      var row=[].filter.call(document.querySelectorAll(sel),shown)[0];
      if(!row)return false;
      if(mo)mo.disconnect();clearTimeout(quit);
      if(ssGet('sw-hint'))return true;
      ssSet('sw-hint','1');
      var px=row.hasAttribute('data-swipe-r')?32:-32;   /* 오른쪽 표식이 있으면 오른쪽으로, 아니면 왼쪽으로 */
      if(!orig.has(row))orig.set(row,row.getAttribute('style'));
      var F=EF.follow(row,'x');
      F.to(px).then(function(ok){if(ok)F.to(0).then(function(home){if(home)settle(row);});});   /* 끊겼으면(끌기 시작) 그 손짓 몫 */
      return true;
    }
    if(tryNow()||!window.MutationObserver)return;
    mo=new MutationObserver(function(){tryNow();});
    mo.observe(document.body,{childList:true,subtree:true});
    quit=setTimeout(function(){mo.disconnect();},15000);
  }

  /* ── 밀어 가기(이슈 #2376) ─────────────────────────────────────────────────────────────────────────────
     도는 이슈 행(「이슈」 진행 중)을 왼쪽으로 밀면 그 이슈 대화 탭, 오른쪽으로 밀면 정보 탭으로 간다. 서버가 행에
     `data-swipe-go` 와 `data-swipe-l="talk" data-swipe-r="info"`, 갈 곳 `data-go-talk`·`data-go-info` 를 단다(flow_view.swipe_go_attrs).
     띠 글·아이콘은 이 표 한 곳이라 두 화면이 같다. 방향은 탭 차례(정보 · 대화)와 같다 — 왼쪽 밀기가 오른쪽 탭을 끌어온다.
     두 방향 표식이 있어 화면 넘기기는 이 행에서 시작하지 않는다(아래 넘기기의 `[data-swipe-<dir>]` 검사). 떠나기 전에
     기다리는 지연 동작을 보내고, bfcache 로 돌아오면 밀려 나간 행을 밀기 전 style 글로 돌린다. */
  var GO={talk:{label:'대화',icon:'forum'},info:{label:'정보',icon:'article'}},gone=null;
  bind('body','[data-swipe-go]',function(row,dir){
    var name=row.getAttribute('data-swipe-'+dir),a=GO[name],href=a?row.getAttribute('data-go-'+name):'';
    if(!href)return null;
    return {label:a.label,icon:a.icon,cls:'open',run:function(r){gone=r;leave();location.assign(href);}};
  });
  window.addEventListener('pageshow',function(e){if(!e.persisted||!gone)return;var r=gone;gone=null;settle(r);});

  window.esqSwipe={T:T,PHONE:PHONE,phone:phone,still:still,dur:dur,buzz:buzz,EASE:EASE,EASE_IN:EASE_IN,bind:bind,clamp:clamp,
                   toast:toast,fold:fold,defer:defer,now:now,leave:function(){leave();},faceGo:function(h){faceGo(h);},pending:function(){return !!pend;},detail:detail,openRow:openRow,hint:hint};
})();
