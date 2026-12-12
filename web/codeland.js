(function(){
  /* 코드 첫 화면 폰(이슈 #2310 판단 11·20 → #20169) — 팀원(원격)·기준 브랜치 행을 누르면 그 행의 도착지(`a.row-main` — 기준 줄은 파일
     트리, 팀원 줄은 변경 화면, 서버 `data-href` 와 같은 주소)로 바로 가고, 길게 누르면 그 행의 동작을 모은 판(web/swipe.js `detail`)이
     열린다. 동작을 두 벌 그리지 않고 폰에서 감춘 행 안 링크·단추를 판이 복제해 누른다. 그 밖의 로컬 행은 할 일이 하나라 링크 그대로다.
     `data-lsheet`(저장소:ref)가 판이 서는 행의 표식이자 열쇠다 — 받기 조각이 행을 갈아 끼워도, 같은 이름 브랜치가 두 저장소에 있어도
     제 행을 다시 찾는다. 듣개를 뿌리에 달아 갈아 끼운 행도 열린다. `a.row-main` 누름은 링크 그대로 가고(새 탭 누름도), 링크 밖(앞
     아이콘 자리)을 누르면 엔진이 `go` 로 같은 링크를 누른다. 길게 눌러 연 뒤 손을 뗄 때의 누름은 시트가 삼킨다(web/sheet.js). */
  var S=window.esqSwipe,land=document.querySelector('[data-land]');if(!S||!land)return;
  S.detail('[data-land]','[data-lsheet]',{title:'.row-name',meta:'.row-detail',menu:'[data-lsheet]>:not(.row-main)',
    lines:true,key:'data-lsheet',group:'[data-fgrp]',go:function(row){return row.querySelector(':scope>a.row-main');}});
  land.addEventListener('click',function(e){
    var a=e.target&&e.target.closest&&e.target.closest('[data-lsheet]>a.row-main');
    if(!a||!S.phone())return;
    var sh=window.esqSheet;
    if(sh&&sh.isOpen())e.preventDefault();   /* 판이 열린 채 온 누름은 행으로 가지 않는다 */
  });
})();
