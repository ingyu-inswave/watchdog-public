/* 관계 칸 착지(이슈 #1956 I11, 한 칸이 된 것은 #20621) — 사슬 보기 줄은 `/issues/<번호>#lineage`, 요건 줄과 요건 조작 뒤는 `#req` 로 온다. 관계 칸은
   옆 칸(`.id-side`)이나 그 아래라 첫 화면 밖일 수 있고 갈 곳이 접이 안이라, 접이를 펴고 그 자리를 위로 올려 초점을 둔다.
     #lineage  「이 일 전체」와 이 쪽 이슈 줄의 접이(`.cs-more`)를 펴고 초점은 칸 제목
     #req      요건 이슈의 요건 접이, 요건이 없으면 「관계 고치기」를 펴고 초점은 그 머리. 달린 이슈는 요건 줄(링크)이다
     #req-…    요건 접이 속의 자리 — 담은 접이를 편다
   초점은 옮기되 고리는 띄우지 않는다(focusVisible:false, 지원하는 브라우저). tabindex 는 여기서만 단다. 다른 주소 조각이면 아무것도 안 한다.
   `#lineage` 와 같은 동작을 `window.lineageLand()` 로도 낸다(이슈 #20134 판단 35) — 상세의 `l` 키(`web/keys.js`)가 이 길이다. 칸이 없거나 안
   보이면 false 를 돌려 키가 막지 않는다. */
(function(){
  function box(){var c=document.getElementById('lineage');return c&&c.getClientRects().length?c:null;}
  function open(el,c){for(;el&&el!==c;el=el.parentElement)if(el.tagName==='DETAILS')el.open=true;}
  function at(el,to){
    el.scrollIntoView({block:'start'});
    if(!to)return;
    if(!to.matches('a[href],summary')&&!to.hasAttribute('tabindex'))to.setAttribute('tabindex','-1');
    to.focus({preventScroll:true,focusVisible:false});
  }
  function land(){
    var c=box();if(!c)return false;
    open(c.querySelector('details[data-keep-tab="rel-all"]'),c);
    open(c.querySelector('details.cs-more'),c);
    at(c,c.querySelector('.card-title'));
    return true;
  }
  window.lineageLand=land;
  function arrive(){
    var h=location.hash,c,e;
    if(h==='#lineage'){land();return;}
    if(!/^#req(-[a-z])?$/.test(h)||!(c=box())||!(e=document.getElementById(h.slice(1)))||!c.contains(e))return;
    open(e,c);at(e,e.tagName==='DETAILS'?e.querySelector('summary'):e);
  }
  window.addEventListener('hashchange',arrive);
  arrive();
  /* 펼침 기억(web/scroll_keep.js)이 접은 기억을 맞추고 난 뒤 한 번 더 — 주소가 기억보다 앞선다 */
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){setTimeout(arrive,0);});
})();
