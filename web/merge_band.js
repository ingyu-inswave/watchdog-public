(function(){
  /* 머지 진행 띠(이슈 #1328 라운드 1) — 쪽에 보이는 띠 자리(.mp-slot[data-mpk])를 한 받기로 묶어 새로 받는다.
     살아 있는 요청이 있으면 4초, 없으면 30초(data-mppoll). 창이 안 보이면 받지 않는다. 경과(data-mpel)는 1초마다
     화면이 센다. 받기가 2번 잇달아 실패하면 살아 있는 띠([data-mplive])에 is-stale 를 달아 갱신 끊김 꼴로 얼린다.
     자리는 매 틱 문서에서 다시 찾는다 — 작업 흐름 패널은 flow.js 가 통째로 바꿔 끼운다.
     data-frag 는 frag.js 의 이름이라 쓰지 않는다(console-screens.md 폴링과 지문). */
  if(window._mpBand)return;window._mpBand=1;
  var FAIL_MAX=2,fails=0,busy=false,last=Date.now(),seen=Date.now();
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
  /* 머지 큐 행 펼침(이슈 #2413 판 1) — 조각은 행 몸통 대신 빈 자리(data-mpbody="0")를 싣는다. 옛 자리의
     details[data-mpkeep] 마다 열림과 몸통을 열쇠로 들고, 새 자리의 같은 열쇠 행에 열림을 잇고 빈 몸통을 옛 몸통으로
     바꿔 끼운다(4초 받기가 펼친 행을 닫거나 단추를 지우지 않게). */
  function carry(old,nu){
    var held={};
    old.querySelectorAll('details[data-mpkeep]').forEach(function(d){
      held[d.getAttribute('data-mpkeep')]={open:d.open,body:d.querySelector('[data-mpbody]')};
    });
    nu.querySelectorAll('details[data-mpkeep]').forEach(function(d){
      var h=held[d.getAttribute('data-mpkeep')];if(!h)return;
      if(h.open){d._mpCarry=1;d.open=true}
      var b=d.querySelector('[data-mpbody]');
      if(b&&h.body&&b.getAttribute('data-mpbody')==='0'&&h.body.getAttribute('data-mpbody')!=='0')b.replaceWith(h.body);
    });
  }
  /* 자리 안 포커스 — 행 머리(summary)·행(.mq-item)이면 새 자리의 같은 자리로 옮길 선택자, 그 밖(단추·링크)이면 false
     (그 자리는 이번에 안 바꾼다), 자리 밖이면 null */
  function focusAt(old){
    var a=document.activeElement;
    if(!a||!old.contains(a))return null;
    var d=a.matches&&a.matches('summary')&&a.parentElement&&a.parentElement.getAttribute('data-mpkeep');
    if(d)return 'details[data-mpkeep="'+d+'"]>summary';
    if(a.matches&&a.matches('.mq-item[id]'))return '[id="'+a.id+'"]';
    return false;
  }
  function swap(h){
    var t=document.createElement('template');t.innerHTML=h;
    var fresh=Array.prototype.slice.call(t.content.querySelectorAll('.mp-slot[data-mpk]'));
    slots().forEach(function(old){
      var k=old.getAttribute('data-mpk');
      /* 단추에 포커스가 있으면 그 자리는 이번에 안 바꾼다 — 다음 받기가 바꾼다 */
      var f=focusAt(old);
      if(f===false)return;
      for(var i=0;i<fresh.length;i++){
        if(fresh[i].getAttribute('data-mpk')===k){
          var nu=fresh[i].cloneNode(true);carry(old,nu);old.replaceWith(nu);
          if(f){var n=nu.querySelector(f);if(n)n.focus({preventScroll:true})}
          return;
        }
      }
    });
  }
  function pull(){
    var keys=[],src='';
    slots().forEach(function(sl){
      var k=sl.getAttribute('data-mpk');if(keys.indexOf(k)<0)keys.push(k);
      src=src||sl.getAttribute('data-mpsrc');
    });
    if(!keys.length||!src)return;
    busy=true;last=Date.now();
    var q=keys.map(function(k){return 'k='+encodeURIComponent(k)}).join('&');
    fetch(src+'?'+q,{cache:'no-store',credentials:'same-origin'}).then(function(r){
      if(!r.ok)throw new Error(r.status);
      return r.text();
    }).then(function(h){
      busy=false;fails=0;seen=Date.now();swap(h);tick();
    }).catch(function(){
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
  document.addEventListener('visibilitychange',function(){
    if(document.visibilityState==='visible'){last=0;loop()}
  });
})();
