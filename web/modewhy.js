/* 「방향」 칸 아래 두 줄(이슈 #20611) — 고른 방향의 「멈추는 곳」·「나가는 것」으로 바꾼다. 발사 폼 접이와 설정 화면이 끝에 인라인으로 싣는다.
   다섯 방향의 글은 서버가 상자의 `data-mode-why` 에 내린다(`ui.mode_why`) — 여기에 글을 두지 않는다. 스크립트가 없으면 처음 값의 설명이
   남는다. 설정의 되돌리기(`reset`)와 뒤로 가기로 되살아난 값도 따라간다. */
(function(){
  if(window._modeWhy)return;window._modeWhy=1;
  function draw(){
    [].forEach.call(document.querySelectorAll('.mode-why'),function(b){
      var f=b.closest('form'),s=f&&f.elements[b.getAttribute('data-for')];
      if(!s)return;
      var p=b.getAttribute('data-perm'),pm=p&&f.elements[p];
      var v=pm&&pm.value==='plan'&&s.value!=='probe'?'design':s.value;      /* 서버도 내린다(`launchmode.with_perm`) */
      var w=JSON.parse(b.getAttribute('data-mode-why'))[v];if(!w)return;
      [].forEach.call(b.querySelectorAll('span+span'),function(e,i){if(e.textContent!==w[i])e.textContent=w[i];});
    });
  }
  document.addEventListener('change',draw);
  document.addEventListener('reset',function(){setTimeout(draw,0);});      /* 값은 이 사건 뒤에 돌아간다 */
  window.addEventListener('pageshow',draw);
  draw();
})();
