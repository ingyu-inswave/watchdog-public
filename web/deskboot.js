// 첫 진입 갈아타기(이슈 #20088 판단 35, 이슈 #20219) — 데스크톱 힌트(`Sec-CH-UA-Mobile: ?0`) 요청의 화면 머리에만 실린다.
// 설정 「창을 여는 꼴」(`desk.window`, 이슈 #20433)이 무엇이든 실린다 — 설정은 셸의 꼴(탭 줄 셸 | 칸 하나 셸)만 가른다. 쿠키 없이 창 꼴만 본다 — 고운 포인터·폭 768 이상이 모두 맞으면
// 앱 창이든 브라우저 탭이든(결정 20433.1) 셸 주소(`desk=1`)로 갈아탄다. 하나라도 아니면
// 아무것도 안 한다 — 창 꼴은 바뀔 수 있어 「아님」을 굳히지 않는다. 질의에 `desk=1` 이 있으면 아무것도 안 한다(이미 셸 주소다).
(function(){
  try{
    if(window.top!==window)return;
    if(!(matchMedia('(pointer:fine)').matches&&innerWidth>=768))return;
    // 질의를 글자로 잇는다 — `URLSearchParams` 는 남의 마디까지 다시 쓴다.
    var q=location.search;
    if(/[?&]desk=1(?:&|$)/.test(q))return;
    location.replace(location.pathname+(q.length>1?q+'&':'?')+'desk=1'+location.hash);
  }catch(e){}
})();
