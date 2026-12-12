// 폰 단계 갈아타기 부트(이슈 #20200 판 2) — 사내는 쿠키가 정확히 `wd_stage=1` 인 크롬 문서 이동에만, 사외 길은 쿠키가 콘솔에 안 닿아
// 크롬 문서 이동마다 머리에 실린다(`stageshell.boot_wanted`). 위층 창 · 폰 판정(`(max-width:1179px) and (pointer:coarse)`, `esqFeel.phone()`
// 과 같은 글) · 쿠키 `1` 이 모두 맞을 때만 껍데기 주소(`stage=1`)로 갈아탄다. 쿠키는 읽기만 한다 — 쓰는 곳은 설정 「폰」 카드다.
(function(){
  try{
    if(window.top!==window)return;
    if(!matchMedia('(max-width:1179px) and (pointer:coarse)').matches)return;
    if(!/(?:^|;\s*)wd_stage=1(?:;|$)/.test(document.cookie))return;
    // 질의를 글자로 잇는다 — `URLSearchParams` 는 남의 마디까지 다시 쓴다. 이미 껍데기 주소면 아무것도 안 한다(서버가 껍데기를 냈어야 할 자리).
    // 데스크톱 셸 표지 `desk=1` 은 뗀다 — 남기면 서버가 껍데기를 안 내고(`wants_shell`) `stage=1` 이 부트도 막아 맨 화면에 선다.
    var q=location.search;
    if(/[?&]stage=1(?:&|$)/.test(q))return;
    q=q.replace(/([?&])desk=1(?=&|$)&?/g,'$1').replace(/[?&]$/,'');
    location.replace(location.pathname+(q.length>1?q+'&':'?')+'stage=1'+location.hash);
  }catch(e){}
})();
