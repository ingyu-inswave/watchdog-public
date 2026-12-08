(function(){
  /* 머리 「더 보기」(이슈 #2310 판단 3) — 이 화면의 동작을 모은 판. 단추는 `ui.page(more=…)` 가 그리고 폰 판정에서만 보인다.
     판의 출처는 본문의 `[data-more-src]` 하나다 — 동작을 두 벌 그리지 않고 있는 링크·단추를 상세 시트(web/swipe.js `detail`)가
     복제해 누른다.
       [data-more-t] 판 제목 · [data-more-m] 꼬리 · [data-more-i] 그 자식이 판의 줄(문서 순서, `hidden` 이어도 선다)
     `data-more-src` 에 값을 주면 판이 열린 사이 본문이 다시 끼워져도 같은 값의 새 요소에서 누른다. */
  var S=window.esqSwipe;if(!S)return;
  var name='';
  S.detail('body','[data-more-src]',{title:'[data-more-t]',meta:'[data-more-m]',menu:'[data-more-i]>:not(style,script,template)',
    lines:true,key:'data-more-src',tap:false,open:function(sheet){
      var t=sheet.querySelector('.sd-t');if(t)t.hidden=false;   /* 출처의 제목 칸은 본문에서 숨어 있다 */
      if(name)sheet.setAttribute('aria-label',name);
    }});
  document.addEventListener('click',function(e){
    var b=e.target&&e.target.closest&&e.target.closest('[data-more-open]'),src=b&&document.querySelector('[data-more-src]');
    if(!src)return;
    name=(b.getAttribute('aria-label')||'').replace(/^더 보기 — /,'');
    S.openRow(src);
  });
})();
