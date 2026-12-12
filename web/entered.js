/* 들어간 직후의 남은 누름 막기(이슈 #20145 판단 24 → #20255) — 이슈 목록은 폰에서 한 번, 데스크톱에서 두 번 누르면 들어간다. 두 번
   누르던 폰 손의 둘째, 세 번 누른 데스크톱 손의 셋째가 들어간 화면의 보내기·완료에 닿지 않게 첫 누름 하나를 먹는다. 목록이 누른 시각을 `wd:entered` 에 적는다(web/flow.js). 그 뒤 400ms 안에 쪽이 섰으면 선
   때부터 400ms 다. 키보드가 낸 누름(detail 0)은 먹지 않는다.
   **머리에 실린다**(`ui.NAVFOLD_BOOT_URL`·`ui.SLOT_JS_URL` 자산의 끝) — 셸 번들은 본문 끝이라, 본문이 그려지고 번들이 돌기까지 0.1초 안팎에
   닿은 누름을 놓쳤다(2026-12-09 사본 실측: 들어간 대화 면에 온 누름 15번 가운데 3번).
   앱 창의 칸은 쪽이 미리 떠 있을 수 있어 칸이 앞에 설 때도 부른다(web/desk.js). */
(function(){
  var EAT_MS=400,eatTo=0;
  window.wdEntered=function(){
    var t=0;
    try{t=+sessionStorage.getItem('wd:entered')||0;}catch(e){}
    if(t&&Date.now()-t<EAT_MS)eatTo=Date.now()+EAT_MS;
  };
  ['mousedown','click'].forEach(function(n){
    window.addEventListener(n,function(e){
      if(!(e.detail>0)||Date.now()>=eatTo)return;
      e.preventDefault();e.stopImmediatePropagation();
      if(n==='click')eatTo=0;
    },true);
  });
  window.wdEntered();
})();
