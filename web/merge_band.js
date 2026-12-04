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
  function swap(h){
    var t=document.createElement('template');t.innerHTML=h;
    var fresh=Array.prototype.slice.call(t.content.querySelectorAll('.mp-slot[data-mpk]'));
    slots().forEach(function(old){
      var k=old.getAttribute('data-mpk');
      /* 단추에 포커스가 있으면 그 자리는 이번에 안 바꾼다 — 다음 받기가 바꾼다 */
      if(old.contains(document.activeElement))return;
      for(var i=0;i<fresh.length;i++){
        if(fresh[i].getAttribute('data-mpk')===k){old.replaceWith(fresh[i].cloneNode(true));return}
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
