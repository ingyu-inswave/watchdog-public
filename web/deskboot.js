// 첫 진입 갈아타기(이슈 #20088 판단 35) — 기기 표지 쿠키 `wd_desk` 가 아직 없는 데스크톱 힌트(`Sec-CH-UA-Mobile: ?0`)
// 요청의 화면 머리에만 실린다. 설치한 앱 창·고운 포인터·폭 768 이상이 모두 맞으면 켬 쿠키를 쓰고 새로 읽어
// 서버가 한 창 여러 칸 셸을 내게 한다. 하나라도 아니면 아무것도 쓰지 않는다 — 창 꼴은 바뀔 수 있어 「아님」을 굳히지 않는다.
(function(){
  try{
    if(window.top!==window)return;
    if(!(matchMedia('(display-mode: standalone)').matches&&matchMedia('(pointer:fine)').matches&&innerWidth>=768))return;
    document.cookie='wd_desk=1; path=/; max-age=315360000; SameSite=Strict; Secure';
    // 쿠키가 실제로 섰을 때만 다시 연다 — 막힌 브라우저(쿠키 끔·https 아님)에서 다시 열기가 끝없이 돌지 않게.
    // `replace(location.href)` 가 아니다: 주소에 조각(`#L10`)이 있으면 문서를 다시 받지 않는다.
    if(/(?:^|;\s*)wd_desk=1(?:;|$)/.test(document.cookie))location.reload();
  }catch(e){}
})();
