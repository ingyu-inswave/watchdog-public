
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
/* 툴팁 끝 키(#2345 판단 14·45, 갈림길 3) — 키가 있는 요소(keys.js 의 keyFor: 화면이 단 data-kbd, 없으면 키 표 acts)는 가상 요소
   대신 .tipbox 하나(role=tooltip)에 「글 + 글쇠 상자」로 띄운다 — ::after 는 글 일부만 상자로 쌀 수 없다. 그 요소는 .tipk 로
   ::after 를 끄고, aria-keyshortcuts 를(없을 때만) 단다. 글은 data-tip, 없으면 aria-label(「이걸로 답」), 그것도 없으면 보이는
   글(레일 칸). 키 층(window._keyActs)이 없으면 — 단축키 끔 — 지금 길 그대로다. 마우스·키보드 포커스에만: pointer:coarse
   (폰 길게 누르기)에는 키를 싣지 않는다(판단 29). 자리는 place 와 같은 가장자리 규칙(EDGE), 레일 칸은 오른쪽. */
var box=null,kcur=null;
function keyOf(el){
  var ka=window._keyActs;
  if(!ka||!ka.keyFor||!el||el.nodeType!==1)return null;
  if(window.matchMedia&&matchMedia('(pointer:coarse)').matches)return null;
  var k=ka.keyFor(el);
  /* 글이 이름마다 키를 적었으면(머리 단추 「화면 보내기 (p) · 화면 마킹 (m)」, #20110) 끝에 또 달지 않는다 */
  if(k&&k.key&&(el.getAttribute('data-tip')||'').indexOf('('+k.key+') ')>=0)return null;
  return k&&(k.key||k.note)?k:null;
}
/* 가장 가까운 툴팁 주인 — 키가 있으면 그 요소, data-tip 만 있으면 null(지금 길) */
function keyedFrom(x){
  if(!window._keyActs)return null;
  for(;x&&x.nodeType===1&&x!==document.body;x=x.parentElement){
    if(keyOf(x))return x;
    if(x.hasAttribute('data-tip'))return null;
  }
  return null;
}
function esc(t){return String(t).replace(/[&<>]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;'}[c];});}
function ariaKeys(k){return k==='← →'?'ArrowLeft ArrowRight':k==='Ctrl Enter'?'Control+Enter':k==='Esc'?'Escape':k;}
function showKey(el){
  var k=keyOf(el);if(!k)return;
  if(!box){box=document.createElement('div');box.className='tipbox';box.setAttribute('role','tooltip');box.hidden=true;
    document.body.appendChild(box);}
  el.classList.add('tipk');
  if(k.key&&!el.hasAttribute('aria-keyshortcuts'))el.setAttribute('aria-keyshortcuts',ariaKeys(k.key));
  var name=window._keyActs.keyName?window._keyActs.keyName(el,false):(el.getAttribute('data-tip')||el.getAttribute('aria-label')||'');
  if(window.wdMenuCnt)name+=window.wdMenuCnt.tip(el);      /* 접힌 레일 — 「결정 · 답할 결정 3건」(web/menucnt.js) */
  box.innerHTML='<span>'+esc(name)+(k.note?' — '+esc(k.note):'')+'</span>'+
    (k.key?'<span>'+k.key.split(' ').map(function(x){return '<kbd>'+esc(x)+'</kbd>';}).join('')+'</span>':'');
  box.hidden=false;kcur=el;
  var r=el.getBoundingClientRect(),w=box.offsetWidth,h=box.offsetHeight,x,y,b;
  if(el.closest('aside.drawer')){
    x=r.right+8;y=r.top+r.height/2-h/2;b=[EDGE,document.documentElement.clientWidth-EDGE];
  }else{
    var down=el.classList.contains('tipdown');
    x=r.left+r.width/2-w/2;y=down?r.bottom+8:r.top-h-8;
    if(!down&&y<EDGE)y=r.bottom+8;
    b=bounds(el);
  }
  if(x+w>b[1])x=b[1]-w;
  if(x<b[0])x=b[0];
  y=Math.max(EDGE,Math.min(window.innerHeight-h-EDGE,y));
  box.style.left=Math.round(x)+'px';box.style.top=Math.round(y)+'px';
}
function hideKey(){
  if(box)box.hidden=true;
  kcur=null;
}
document.addEventListener('pointerdown',function(e){
  hide();hideKey();eat=false;
  if(e.pointerType==='mouse')return;
  var el=e.target.closest&&e.target.closest('[data-tip]');
  if(!el)return;
  el.classList.remove('tipk');     /* 길게 누르기는 키 없는 지금 상자(::after)로 — 마우스로 한 번 올렸던 요소여도 */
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
document.addEventListener('scroll',function(){hide();hideKey();},true);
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
  var k=keyedFrom(e.target);
  if(k===kcur&&k)return;
  if(kcur)hideKey();
  if(k){showKey(k);return;}
  var el=e.target.closest&&e.target.closest('[data-tip]');
  if(el&&!(e.relatedTarget&&el.contains(e.relatedTarget))){el.classList.remove('tipk');place(el);}   /* tipk — 글이 바뀌어 이제 이 길인 단추(머리 단추가 마킹을 끈 뒤) */
},true);
document.addEventListener('mouseout',function(e){if(kcur&&!e.relatedTarget)hideKey();},true);
document.addEventListener('focusin',function(e){tipTargets(e.target).forEach(place);});
/* 키보드 포커스(:focus-visible)면 키 있는 툴팁도 — 편집 토글 체크박스는 짝 라벨의 것(tipTargets) */
document.addEventListener('focusin',function(e){
  var t=e.target,fv=false;
  try{fv=t.matches(':focus-visible');}catch(_){}
  if(!fv)return;
  var cs=[t].concat(tipTargets(t));
  for(var i=0;i<cs.length;i++)if(keyOf(cs[i])){showKey(cs[i]);return;}
});
document.addEventListener('keydown',function(e){
  if(e.key!=='Escape')return;
  hideKey();
  tipTargets(document.activeElement).forEach(function(el){el.classList.add('tipoff');});
});
document.addEventListener('focusout',function(e){
  tipTargets(e.target).forEach(function(el){el.classList.remove('tipoff');});
  if(kcur)hideKey();
});
})();
