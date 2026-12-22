/* 닫기 전 경고 화면의 「그래도 완료」(이슈 #20619, `issues._register_ask_gate`) — 끝난 방식을 실은 폼(`form[data-close-ask]`)만 받는다. 목록에서 바로 닫을
   때와 같은 JSON 길로 보내고, 답의 되돌리기를 다음 화면의 알림으로 넘긴다(`wdFresh.note`, web/fresh.js). 거절이나 끊김이면 같은 폼을 보통으로
   내어 서버의 화면이 말하게 한다 — 그새 바뀐 상태는 폼의 `was` 가 막는다. 스크립트가 없어도 폼은 그대로 닫는다. */
(function(){
  document.addEventListener('submit',function(e){
    var f=e.target,F=window.wdFresh;
    if(e.defaultPrevented||!f.matches||!f.matches('form[data-close-ask]')||!window.fetch||!F||!F.note)return;
    e.preventDefault();
    var b=f.querySelector('button[type=submit]'),m=/\/issues\/(\d+)\//.exec(f.action),fd=new URLSearchParams(new FormData(f));
    if(b)b.disabled=true;
    fd.set('fmt','json');
    fetch(f.action,{method:'POST',credentials:'same-origin',cache:'no-store',body:fd}).then(function(r){return r.json();}).then(function(j){
      if(!j||j.ok!==true)throw new Error('refused');
      F.note((m?'#'+m[1]+' ':'')+j.said,j.undo?{url:f.action,body:j.undo}:null);
      location.replace(f.getAttribute('data-close-ask'));
    }).catch(function(){HTMLFormElement.prototype.submit.call(f);});
  });
})();
