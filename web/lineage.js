/* 계보 카드 착지(이슈 #1956 I11) — 사슬 보기 줄이 `/issues/<번호>#lineage` 로 온다. 상세 2단(1000px 이상)에서 계보 카드는
   따로 스크롤되는 사이드 단(`.id-side`, sticky + overflow:auto) 안이라, 쪽을 연 뒤 한 번 카드 머리를 위로 올리고 초점을 카드
   제목에 둔다(13절 「착지 뒤 초점을 카드 제목에」 — 14.2 I11 의 「보이는 변화 없음」과 함께 지키려 focusVisible:false, decisions.md 14.2 끝 줄).
   이 쪽 이슈 줄의 접이(`.cs-more`)도 편다. 카드 마크업은 바꾸지 않는다 — tabindex 는 여기서만 단다. 주소 표식이 #lineage 가 아니면 아무것도 안 한다. */
(function(){
  if(location.hash!=='#lineage')return;
  var c=document.getElementById('lineage');
  if(!c)return;
  var m=c.querySelector('details.cs-more');if(m)m.open=true;   /* 이 쪽 이슈의 접은 줄(이슈 #20018 판단 39) */
  c.scrollIntoView({block:'start'});
  var t=c.querySelector('.card-title');
  if(!t)return;
  if(!t.hasAttribute('tabindex'))t.setAttribute('tabindex','-1');
  t.focus({preventScroll:true,focusVisible:false});   /* 초점은 옮기되 고리는 띄우지 않는다(지원하는 브라우저) — 카드에 보이는 변화 0 */
})();
