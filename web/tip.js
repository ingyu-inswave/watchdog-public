
(function(){
var timer=null,cur=null,eat=false,sx=0,sy=0;
/* 가장자리 밀어 넣기(#799) — 상자를 보이지 않게 펼쳐(.tipmeasure) 좌우 끝을 재고,
   뷰포트 여백 8px 안으로 들어오게 --tipdx 를 단다. 가상 요소엔 getBoundingClientRect 가
   없어 left·width·transform 으로 셈한다(상자의 containing block 은 요소 자신이다).
   뷰포트만 보면 안 된다 — 가로 스크롤 상자(/plan 의 .gwrap)가 그 안의 상자를 자른다.
   그래서 overflow-x 가 visible 이 아닌 조상의 안쪽 폭으로 경계를 좁힌다. */
var EDGE=8;
function bounds(el){
  var lo=EDGE,hi=document.documentElement.clientWidth-EDGE;
  for(var a=el.parentElement;a&&a!==document.body&&a!==document.documentElement;a=a.parentElement){
    if(getComputedStyle(a).overflowX==='visible')continue;
    var ar=a.getBoundingClientRect(),l=ar.left+a.clientLeft;
    lo=Math.max(lo,l);hi=Math.min(hi,l+a.clientWidth);
  }
  return [lo,hi];
}
function place(el){
  el.style.removeProperty('--tipdx');
  el.classList.add('tipmeasure');
  var cs=getComputedStyle(el,'::after'),r=el.getBoundingClientRect();
  var w=parseFloat(cs.width)+(cs.boxSizing==='border-box'?0:
    parseFloat(cs.paddingLeft)+parseFloat(cs.paddingRight));
  var tx=cs.transform&&cs.transform!=='none'?new DOMMatrix(cs.transform).m41:0;
  var left=r.left+el.clientLeft+parseFloat(cs.left)+tx;
  el.classList.remove('tipmeasure');
  if(!isFinite(left)||!isFinite(w))return;
  var b=bounds(el),dx=0;
  if(left+w>b[1])dx=b[1]-(left+w);
  if(left+dx<b[0])dx=b[0]-left;     /* 폭이 모자라면 글 머리가 보이게 왼쪽을 맞춘다 */
  if(dx)el.style.setProperty('--tipdx',Math.round(dx)+'px');
}
function hide(){
  if(timer){clearTimeout(timer);timer=null}
  if(cur){cur.classList.remove('tipon');cur=null}
}
document.addEventListener('pointerdown',function(e){
  hide();eat=false;
  if(e.pointerType==='mouse')return;
  var el=e.target.closest&&e.target.closest('[data-tip]');
  if(!el)return;
  sx=e.clientX;sy=e.clientY;
  timer=setTimeout(function(){
    timer=null;cur=el;eat=true;place(el);el.classList.add('tipon');
    if(navigator.vibrate)navigator.vibrate(8);
  },420);
},true);
document.addEventListener('pointermove',function(e){
  /* 드래그로 시작된 손가락은 툴팁 대상이 아니다(간트 막대·순서 드래그) */
  if(timer&&(Math.abs(e.clientX-sx)>8||Math.abs(e.clientY-sy)>8))hide();
},true);
document.addEventListener('pointerup',function(){
  if(timer){clearTimeout(timer);timer=null}
  if(cur)setTimeout(hide,1600);
},true);
document.addEventListener('pointercancel',hide,true);
document.addEventListener('scroll',hide,true);
document.addEventListener('click',function(e){
  if(!eat)return;
  eat=false;e.preventDefault();e.stopPropagation();
},true);
/* 키보드: Esc 는 포커스한 요소의 툴팁을 숨긴다(#780 3g). 편집 토글 체크박스면 짝 라벨의 것.
   창 닫기가 아니라 이벤트를 소비하지 않는다. blur 때 되돌린다. */
function tipTargets(a){
  if(!a||!a.classList)return [];
  if(a.classList.contains('edittog')&&a.id)
    return Array.prototype.slice.call(document.querySelectorAll('label[for="'+a.id+'"][data-tip]'));
  return a.matches&&a.matches('[data-tip]')?[a]:[];
}
/* 호버와 포커스는 CSS 가 띄운다 — 그 직전 이벤트에서 자리만 잡는다 */
document.addEventListener('mouseover',function(e){
  var el=e.target.closest&&e.target.closest('[data-tip]');
  if(el&&!(e.relatedTarget&&el.contains(e.relatedTarget)))place(el);
},true);
document.addEventListener('focusin',function(e){tipTargets(e.target).forEach(place);});
document.addEventListener('keydown',function(e){
  if(e.key!=='Escape')return;
  tipTargets(document.activeElement).forEach(function(el){el.classList.add('tipoff');});
});
document.addEventListener('focusout',function(e){
  tipTargets(e.target).forEach(function(el){el.classList.remove('tipoff');});
});
})();
