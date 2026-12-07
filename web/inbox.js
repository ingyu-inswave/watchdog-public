/* 인박스 「띄우기」의 저장소(이슈 #20028 판 2, pan2 결정 80) — `inbox.render_detail` 의 폼(`form[data-inbox-launch]`)에 붙는다. 목록에서
   고르면 띄우기 줄을 그 저장소의 줄(`template[data-ib-line]`)로 갈아 끼우고, 못 띄우는 저장소라 잠겨 있던 단추를 푼다. 못 띄우는
   저장소는 목록에서 잠겨 있어 고른 것은 늘 띄울 수 있다. 뒤로 가기로 돌아오면 브라우저가 고른 행을 되살린 뒤(`pageshow`) 다시 정한다. */
(function(){
  var form=document.querySelector('form[data-inbox-launch]');if(!form)return;
  var line=form.querySelector('summary'),go=form.querySelector('.btns button[type=submit]');
  function draw(){
    var on=form.querySelector('input[name=repo]:checked:not(:disabled)');if(!on)return;
    [].forEach.call(form.querySelectorAll('template[data-ib-line]'),function(t){
      if(t.getAttribute('data-ib-line')===on.value)line.replaceChildren(t.content.cloneNode(true));
    });
    if(!go.hasAttribute('data-guard'))go.disabled=false;      /* 보내는 동안의 잠금은 셸의 `submit_guard.js` 몫이다 */
  }
  form.addEventListener('change',draw);
  window.addEventListener('pageshow',function(){setTimeout(draw,0);});
})();
