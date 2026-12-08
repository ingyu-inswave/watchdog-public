/* 받기 상태 조각(이슈 #1374 — spec 5.3, 결정 16·17·88). 서버를 부르는 것은 `[data-fetchpoll]` 하나뿐이다.
   - `[data-fetchpoll]`(값 = `/code/fetch-state?repo=…&screen=…` 앱 경로, `data-since` = 그린 때의 받기 번호,
     `data-poll-ms` = 다시 읽는 간격)마다 한 번 읽고, `state` 가 `run` 인 동안만 그 간격으로 다시 읽는다.
     끝났고 응답에 조각 칸이 실려 오면 그 원소 안의 `[data-fs-slot="<칸 이름>"]` 의 innerHTML 을 갈아 끼우고
     `data-since` 를 새 번호로 올린 뒤 `wd:fetch-swapped` 를 쏜다 — 거르기 JS 가 친 값과 고른 줄을 다시 건다.
     읽기가 실패하면(끊김·5xx) 간격을 두 배씩 늘려 `data-err-max` 번까지 다시 읽고, 넘기면 멈춘다(조각을 안 바꾼다).
     조각을 갈았든 아니든, 멈췄든 더 읽지 않게 되면 `wd:fetch-done`(detail.el)을 쏜다 — 꺼 둔 「지금 받기」를 켜는 신호다.
   - `.fsrel[data-at]` 은 60초마다 상대 시각 글을 다시 적는다(서버를 안 부른다). 낱말은 `ui.ago` 와 같다.
   - 쪽 주소의 `fetched=` 는 한 번 그리고 나면 `history.replaceState` 로 걷어 낸다 — 다시 읽으면 결과 문장이
     사라진다(결정 17).
   - 본 뒤 셈(결정 81): `[data-seencounts]`(값 = `/code/seen-counts?repo=…` 앱 경로) 안의 `[data-seen-b]`(세는 중) 칸을
     모아 한 번 묻고, 온 것은 그 html 로 바꾼다. 빠진 것만 `data-retry-ms` 뒤 다시 묻되 `data-retry-max` 번까지다 —
     본 커밋을 못 찾는 브랜치처럼 늘 빠지는 것이 있어 끝없이 묻지 않는다. 조각을 갈아 끼운 뒤에도 다시 센다.
   - 워크트리 셈(이슈 #20060 판 4): `[data-heldcounts]`(값 = `/code/held-counts` 앱 경로) 안의 `[data-lcount]`(값 = 워크트리
     realpath) 빈 칸을 한 번 물어 온 글로 채운다. 답에 없는 칸은 빈 채로 둔다. 요청이 통째로 실패하면(끊김·2xx 밖) 모든
     칸에 `data-lcount-fail`(서버의 조회 실패 글과 같은 상수)을 넣는다 — 다시 묻지 않는다. 칸은 받기 조각 밖 줄에만 선다. */
(function(){
  var B=window.WD_BASE||'';
  try{
    var u=new URL(location.href);
    if(u.searchParams.has('fetched')){u.searchParams.delete('fetched');history.replaceState(history.state,'',u.pathname+u.search+u.hash);}
  }catch(e){}
  function swap(el,o){
    var hit=false;
    Object.keys(o).forEach(function(k){
      if(typeof o[k]!=='string')return;
      [].slice.call(el.querySelectorAll('[data-fs-slot="'+k+'"]')).forEach(function(s){s.innerHTML=o[k];hit=true;});
    });
    el.setAttribute('data-since',String(o.fetch_no||0));
    if(hit){
      ago();
      try{document.dispatchEvent(new CustomEvent('wd:fetch-swapped',{detail:{el:el,state:o.state,frag:o}}));}catch(e){}
      seen(el);
    }
  }
  function poll(el){
    var ms=+el.getAttribute('data-poll-ms')||0,path=el.getAttribute('data-fetchpoll')||'';
    var errMax=+el.getAttribute('data-err-max')||0,errs=0;
    if(!path||!ms)return;
    function done(){try{document.dispatchEvent(new CustomEvent('wd:fetch-done',{detail:{el:el}}));}catch(e){}}
    function fail(){errs++;if(errs<=errMax)setTimeout(once,ms*Math.pow(2,errs));else done();}
    function once(){
      var since=el.getAttribute('data-since')||'0';
      fetch(B+path+(path.indexOf('?')<0?'?':'&')+'since='+encodeURIComponent(since),{credentials:'same-origin'})
        .then(function(r){return r.ok?r.json():null;})
        .then(function(o){
          if(!o){fail();return;}
          errs=0;
          if(o.state==='run'){setTimeout(once,ms);return;}
          swap(el,o);done();
        },fail);
    }
    setTimeout(once,ms);
  }
  function seen(el){
    var path=el.getAttribute('data-seencounts')||'',ms=+el.getAttribute('data-retry-ms')||0,
        max=+el.getAttribute('data-retry-max')||0,tries=0;
    if(!path)return;
    function pend(){return [].slice.call(el.querySelectorAll('[data-seen-b]'));}
    function again(){tries++;if(tries<max&&ms&&pend().length)setTimeout(once,ms);}
    function once(){
      var ps=pend(),bs=[];
      if(!ps.length)return;
      ps.forEach(function(s){var b=s.getAttribute('data-seen-b');if(bs.indexOf(b)<0)bs.push(b);});
      fetch(B+path+(path.indexOf('?')<0?'?':'&')+bs.map(function(b){return 'b='+encodeURIComponent(b);}).join('&'),
            {credentials:'same-origin'})
        .then(function(r){return r.ok?r.json():null;})
        .then(function(o){
          if(o)pend().forEach(function(s){
            var v=o[s.getAttribute('data-seen-b')];
            if(v&&typeof v.html==='string')s.outerHTML=v.html;
          });
          again();
        },again);
    }
    once();
  }
  function held(el){
    var path=el.getAttribute('data-heldcounts')||'',bad=el.getAttribute('data-lcount-fail')||'';
    if(!path||!el.querySelector('[data-lcount]'))return;
    function spans(){return [].slice.call(el.querySelectorAll('[data-lcount]'));}
    function fail(){spans().forEach(function(s){s.textContent=bad;});}
    fetch(B+path,{credentials:'same-origin'})
      .then(function(r){return r.ok?r.json():null;})
      .then(function(o){
        if(!o||typeof o!=='object'){fail();return;}
        spans().forEach(function(s){
          var v=o[s.getAttribute('data-lcount')];
          if(typeof v==='string')s.textContent=v;
        });
      },fail);
  }
  [].slice.call(document.querySelectorAll('[data-heldcounts]')).forEach(held);
  [].slice.call(document.querySelectorAll('[data-fetchpoll]')).forEach(poll);
  [].slice.call(document.querySelectorAll('[data-seencounts]')).forEach(seen);
  function word(at){
    var t=Date.parse(at);if(isNaN(t))return null;
    var d=(Date.now()-t)/1000,tail=d>=0?'전':'후';d=Math.abs(d);
    if(d<45)return '방금';
    if(d<3600)return Math.max(Math.floor(d/60),1)+'분 '+tail;
    if(d<86400)return Math.floor(d/3600)+'시간 '+tail;
    var n=Math.floor(d/86400);
    if(n<14)return n+'일 '+tail;
    if(n<60)return Math.floor(n/7)+'주 '+tail;
    if(n<365)return Math.floor(n/30)+'개월 '+tail;
    return Math.floor(n/365)+'년 '+tail;
  }
  function ago(){
    [].slice.call(document.querySelectorAll('.fsrel[data-at]')).forEach(function(s){
      var w=word(s.getAttribute('data-at'));if(w!==null)s.textContent=w;
    });
  }
  setInterval(ago,60000);
})();
