/* 원격 보기 바꾸기 진행 화면(이슈 #1374 — spec 5.2, 결정 13·67·68·84). 서버를 부르는 것은 `[data-rvjob]` 하나뿐이다.
   - `[data-rvjob]`(값 = 진행 조각 주소, 접두를 품었다)을 `data-state` 가 `run` 인 동안만 `data-poll-ms` 마다 읽어
     `html` 을 갈아 끼운다. 기다림(확인·origin 못 닿음)·실패·취소면 멈춘다 — 다음은 사람이 고른다.
   - 읽다가 `done`(되살리기가 겹쳐 멈춘 `stopped_clash` 도)이 되면 끝 화면을 `data-hold-ms` 머문 뒤 `next` 로
     `location.replace` 한다. 처음부터 끝난 작업이면 POST 가 붙인 `go=1`(`data-go`)일 때만 넘어간다 — 그 표식은
     곧바로 주소에서 걷어 내므로, 끝난 작업 주소를 다시 열면 넘어가지 않고 끝 화면을 보인다(결정 63).
   - 읽기가 실패하면(끊김·5xx) 간격을 두 배씩 늘려 `data-err-max` 번까지 다시 읽는다. 읽히면 간격·횟수가 처음으로
     돌아가고, 상한을 넘기면 멈추고 조각을 바꾸지 않는다(머지 전 리뷰 — 한 번 실패로 영영 멈추던 것).
   - 「명령 복사」(`[data-copy]`)는 클립보드에 담기만 한다 — 실행하지 않는다(결정 84). */
(function(){
  document.addEventListener('click',function(e){
    var b=e.target&&e.target.closest&&e.target.closest('[data-copy]');if(!b)return;
    e.preventDefault();
    try{navigator.clipboard.writeText(b.getAttribute('data-copy'));}catch(x){}
  });
  var box=document.querySelector('[data-rvjob]');if(!box)return;
  var path=box.getAttribute('data-rvjob')||'',ms=+box.getAttribute('data-poll-ms')||0;
  var hold=+box.getAttribute('data-hold-ms')||0,go=box.getAttribute('data-go')==='1';
  var errMax=+box.getAttribute('data-err-max')||0,errs=0;
  if(go){
    try{
      var u=new URL(location.href);u.searchParams.delete('go');
      history.replaceState(history.state,'',u.pathname+u.search+u.hash);
    }catch(x){}
  }
  function jump(st,next){
    /* 사람이 이미 다른 화면으로 떠나는 중이면 기다린다 — 여기서 옮기면 그 이동이 취소된다(이슈 #20132, `fresh.js`) */
    function move(){var f=window.wdFresh;if(f&&f.leaving&&f.leaving())setTimeout(move,1000);else location.replace(next);}
    if((st==='done'||st==='stopped_clash')&&next)setTimeout(move,hold);
  }
  function fail(){errs++;if(errs<=errMax)setTimeout(once,ms*Math.pow(2,errs));}
  function once(){
    fetch(path,{credentials:'same-origin'})
      .then(function(r){return r.ok?r.json():null;})
      .then(function(o){
        if(!o){fail();return;}
        errs=0;
        if(typeof o.html==='string')box.innerHTML=o.html;
        box.setAttribute('data-state',o.state||'');
        if(o.state==='run'){setTimeout(once,ms);return;}
        jump(o.state,o.next||'');
      },fail);
  }
  var st=box.getAttribute('data-state');
  if(st==='run'&&path&&ms)setTimeout(once,ms);
  else if(go)jump(st,box.getAttribute('data-next')||'');
})();
