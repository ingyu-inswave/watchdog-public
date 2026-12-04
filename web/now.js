(function(){
  /* 지금 화면(이슈 #1214) — 폰 폭(1180px 미만)에서 행의 링크·단추 밖을 누르면 그 행의 ⋯ 메뉴를 연다(계획 D12) */
  if(window._nowRow)return;window._nowRow=1;
  document.addEventListener('click',function(e){
    if(!matchMedia('(max-width:1179px)').matches)return;
    var row=e.target.closest&&e.target.closest('.nw-row');
    if(!row||e.target.closest('a,button,summary,form,input,select,details'))return;
    /* 폰 판정이고 상세 시트가 있으면 행 탭은 상세 시트다(이슈 #1229 Task 4 — web/swipe.js 가 연다). ⋯ 메뉴를 함께 열면 한 탭이
       두 일을 하고 닫은 뒤에도 메뉴가 열린 채 남는다. 좁은 마우스 창은 종전대로 ⋯ 메뉴 */
    if(window.esqSwipe&&esqSwipe.phone()&&window.esqSheet)return;
    var d=row.querySelector('details.rowmenu');if(d)d.open=true;
  });
})();
