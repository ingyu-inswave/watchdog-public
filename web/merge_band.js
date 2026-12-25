(function(){
  /* 머지 진행 띠(이슈 #1328 라운드 1) — 쪽에 보이는 띠 자리(.mp-slot[data-mpk])를 한 받기로 묶어 새로 받는다.
     살아 있는 요청이 있으면 4초, 없으면 30초(data-mppoll). 창이 안 보이면 받지 않는다. 경과(data-mpel)는 1초마다
     화면이 센다. 받기가 2번 잇달아 실패하면 살아 있는 띠([data-mplive])에 is-stale 를 달아 갱신 끊김 꼴로 얼린다.
     자리는 매 틱 문서에서 다시 찾는다 — 작업 흐름 패널은 flow.js 가 통째로 바꿔 끼운다.
     data-frag 는 frag.js 의 이름이라 쓰지 않는다(console-screens.md 폴링과 지문). */
  if(window._mpBand)return;window._mpBand=1;
  var FAIL_MAX=2,fails=0,busy=false,turn=0,last=Date.now(),seen=Date.now();
  function slots(){return Array.prototype.slice.call(document.querySelectorAll('.mp-slot[data-mpk]'))}
  function dur(s){
    s=Math.max(0,Math.round(s));var m=Math.floor(s/60),r=s%60;
    if(m>=60)return Math.floor(m/60)+'시간 '+(m%60)+'분';
    return m?(r?m+'분 '+r+'초':m+'분'):r+'초';
  }
  function pad(n){return (n<10?'0':'')+n}
  function hms(t){var d=new Date(t);return pad(d.getHours())+':'+pad(d.getMinutes())+':'+pad(d.getSeconds())}
  /* 서버 시계와의 틈 — 자리가 처음 보일 때 data-mpnow(서버가 그린 때)로 한 번 잰다 */
  function gap(sl){
    if(sl._mpgap===undefined){var n=parseFloat(sl.getAttribute('data-mpnow'));sl._mpgap=isNaN(n)?0:n-Date.now()/1000}
    return sl._mpgap;
  }
  function tick(){
    slots().forEach(function(sl){
      var now=Date.now()/1000+gap(sl);
      sl.querySelectorAll('[data-mpel]').forEach(function(el){
        if(el.closest('.is-stale'))return;
        var t=parseFloat(el.getAttribute('data-mpel'));
        if(!isNaN(t))el.textContent=dur(now-t)+'째';
      });
    });
  }
  function period(){
    var p=0;
    slots().forEach(function(sl){var v=parseFloat(sl.getAttribute('data-mppoll'));if(v>0&&(!p||v<p))p=v});
    return p;
  }
  function freeze(){
    slots().forEach(function(sl){
      sl.querySelectorAll('[data-mplive]').forEach(function(b){
        b.classList.add('is-stale');
        b.querySelectorAll('.mp-seen').forEach(function(e){e.textContent=hms(seen)});
      });
    });
  }
  /* 머지 큐 행 몸통(이슈 #2413 판 1·2) — 조각은 행 몸통 대신 빈 자리(data-mpbody="0")를 싣는다. 옛 자리의
     [data-mpkeep] 마다 열림(details 면)·상태 서명(data-mpsig)·몸통을 열쇠로 들고, 새 자리의 같은 열쇠 행에 열림을 잇고,
     **두 서명이 같을 때만**(둘 다 없으면 같은 것으로 본다) 빈 몸통을 옛 몸통으로 바꿔 끼운다 — 상태가 바뀐 행(실패 →
     수리 중 등)에 옛 단추를 30초까지 남기지 않는다(판 1 리뷰 Minor ③). 판 2 의 행 몸통은 template.mq-sheet 안이다. */
  function bodyOf(el){
    var b=el.querySelector('[data-mpbody]');if(b)return b;
    var t=el.querySelector('template.mq-sheet');
    return t&&t.content?t.content.querySelector('[data-mpbody]'):null;
  }
  function carry(old,nu){
    var held={};
    old.querySelectorAll('[data-mpkeep]').forEach(function(d){
      held[d.getAttribute('data-mpkeep')]={open:d.tagName==='DETAILS'&&d.open,sig:d.getAttribute('data-mpsig')||'',body:bodyOf(d)};
    });
    nu.querySelectorAll('[data-mpkeep]').forEach(function(d){
      var h=held[d.getAttribute('data-mpkeep')];if(!h)return;
      if(h.open&&d.tagName==='DETAILS')d.open=true;
      if(h.sig!==(d.getAttribute('data-mpsig')||''))return;
      var b=bodyOf(d);
      if(b&&h.body&&b.getAttribute('data-mpbody')==='0'&&h.body.getAttribute('data-mpbody')!=='0')b.replaceWith(h.body.cloneNode(true));
    });
  }
  /* 자리 안 포커스 — 행 머리(summary·.mq-row 단추)·행(.mq-item)이면 새 자리의 같은 자리로 옮길 선택자, 그 밖(단추·링크)이면
     false(그 자리는 이번에 안 바꾼다), 자리 밖이면 null. 시험 줄 자리의 초점은 web/line.js 가 `mp:swapped` 때 스스로 되살린다 */
  function focusAt(old){
    var a=document.activeElement;
    if(!a||!old.contains(a))return null;
    if(window.esqLine&&old.getAttribute('data-mpk')==='line')return null;
    var p=a.parentElement&&a.parentElement.getAttribute('data-mpkeep');
    if(p&&a.matches&&a.matches('.mq-row'))return '[data-mpkeep="'+p+'"]>.mq-row';
    if(p&&a.matches&&a.matches('summary'))return 'details[data-mpkeep="'+p+'"]>summary';
    if(a.matches&&a.matches('.mq-item[id]'))return '[id="'+a.id+'"]';
    return false;
  }
  /* 자리를 하나라도 바꿨으면 끝에 mp:swapped 를 한 번 낸다 — 머지 큐(web/mq.js)가 고른 것·숨긴 것·판을, 시험 줄(web/line.js)이 펼침과
     초점을 다시 맞춘다. `mine` 은 이 받기에 실은 표시다 */
  function swap(h,mine){
    var t=document.createElement('template');t.innerHTML=h;
    var fresh=Array.prototype.slice.call(t.content.querySelectorAll('.mp-slot[data-mpk]')),changed=0;
    slots().forEach(function(old){
      var k=old.getAttribute('data-mpk');
      /* 단추에 포커스가 있으면 그 자리는 이번에 안 바꾼다 — 다음 받기가 바꾼다 */
      var f=focusAt(old);
      if(f===false)return;
      for(var i=0;i<fresh.length;i++){
        if(fresh[i].getAttribute('data-mpk')===k){
          var nu=fresh[i].cloneNode(true);carry(old,nu);old.replaceWith(nu);changed++;
          if(f){var n=nu.querySelector(f);if(n)n.focus({preventScroll:true})}
          return;
        }
      }
    });
    if(changed)document.dispatchEvent(new CustomEvent('mp:swapped',{detail:{mine:mine}}));
  }
  function pull(){
    var keys=[],src='';
    slots().forEach(function(sl){
      var k=sl.getAttribute('data-mpk');if(keys.indexOf(k)<0)keys.push(k);
      src=src||sl.getAttribute('data-mpsrc');
    });
    if(!keys.length||!src)return;
    var me=++turn;busy=true;last=Date.now();
    var q=keys.map(function(k){return 'k='+encodeURIComponent(k)}).join('&');
    /* 잠시 보기(이슈 #20179 판 4) — 지금 주소의 repo= 를 글 그대로 잇는다. 기억한 범위는 쿠키가 싣는다 */
    var rp=/[?&]repo=([^&#]*)/.exec(location.search||'');if(rp&&rp[1])q+='&repo='+rp[1];
    /* 시험 줄의 이슈 표시 — 주소(`#line-<이슈>`)로 온 것만 싣는다. 서버가 고른 표시는 받을 때마다 서버가 다시 고른다 */
    var L=window.esqLine,mine=L&&L.asked&&keys.indexOf('line')>=0?L.asked():0;if(mine)q+='&mine='+mine;
    fetch(src+'?'+q,{cache:'no-store',credentials:'same-origin'}).then(function(r){
      if(!r.ok)throw new Error(r.status);
      return r.text();
    }).then(function(h){
      if(me!==turn)return;      /* 그 사이 새로 받기 시작했다 — 옛 표시로 그린 답이다 */
      busy=false;fails=0;seen=Date.now();swap(h,mine);tick();
    }).catch(function(){
      if(me!==turn)return;
      busy=false;fails++;
      if(fails>=FAIL_MAX)freeze();
    });
  }
  function loop(){
    tick();
    var p=period();
    if(!p||busy||document.visibilityState!=='visible')return;
    if(Date.now()-last>=p*1000)pull();
  }
  setInterval(loop,1000);
  document.addEventListener('mp:pull',pull);      /* 표시가 바뀌었다(web/line.js) — 간격을 기다리지 않는다 */
  document.addEventListener('visibilitychange',function(){
    if(document.visibilityState==='visible'){last=0;loop()}
  });
})();
