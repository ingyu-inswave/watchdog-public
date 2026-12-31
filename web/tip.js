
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
/* 키 표 — 칸 하나 꼴 셸(web/desk.js `wdDesk.solo`)에는 키 스크립트가 없다. 레일은 셸에 있으므로 앞 칸의 표를 빌린다(요소의 속성만 읽는다) */
function acts(){
  if(window._keyActs||!window.wdDesk||!window.wdDesk.solo)return window._keyActs;
  try{return document.getElementById('desk-f-'+window.wdDesk.front()).contentWindow._keyActs;}catch(e){return null;}
}
function keyOf(el){
  var ka=acts();
  if(!ka||!ka.keyFor||!el||el.nodeType!==1)return null;
  if(window.matchMedia&&matchMedia('(pointer:coarse)').matches)return null;
  var k=ka.keyFor(el);
  /* 머리 화면 보내기 단추의 글은 한 이름 「화면 보내기」다(#20278 판단 29) — `p` 도 `m`(마킹 중) 도 이 키 표 길이 끝에 싣는다. 옛 글의 「(p) ·」는 없다 */
  return k&&(k.key||k.note)?k:null;
}
/* 가장 가까운 툴팁 주인 — 키가 있으면 그 요소, data-tip 만 있으면 null(지금 길) */
function keyedFrom(x){
  if(!acts())return null;
  for(;x&&x.nodeType===1&&x!==document.body;x=x.parentElement){
    if(keyOf(x))return x;
    if(x.hasAttribute('data-tip'))return null;
  }
  return null;
}
function esc(t){return String(t).replace(/[&<>]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;'}[c];});}
/* 조합 키는 `+` 로 잇는다(「Alt P」 → `Alt+P`) — 빈칸으로 두면 키 둘로 읽힌다. `g 9` 같은 차례 키는 그대로 */
function ariaKeys(k){return k==='← →'?'ArrowLeft ArrowRight':k==='Esc'?'Escape':/^(Ctrl|Alt|Shift) /.test(k)?k.replace('Ctrl','Control').replace(/ /g,'+'):k;}
/* 글쇠 상자가 선 동안 그 요소의 `title` 을 뗀다(이슈 #20485) — 두면 같은 글의 브라우저 풍선이 1초 뒤 상자 밑에 겹쳐 떠 옆 단추를 가린다.
   거둘 때 되돌린다. 그새 화면이 새 `title` 을 달았으면 그것이 맞다 */
var ttl=null;
function retitle(){
  var t=ttl;ttl=null;
  if(t&&!t.el.hasAttribute('title'))t.el.setAttribute('title',t.t);
}
function untitle(el){
  retitle();
  var t=el.getAttribute('title');
  if(t===null)return;
  ttl={el:el,t:t};el.removeAttribute('title');
}
function showKey(el){
  var k=keyOf(el);if(!k)return;
  if(!box){box=document.createElement('div');box.className='tipbox';box.setAttribute('role','tooltip');box.hidden=true;
    document.body.appendChild(box);}
  el.classList.add('tipk');
  if(k.key&&!el.hasAttribute('aria-keyshortcuts'))el.setAttribute('aria-keyshortcuts',ariaKeys(k.key));
  var ka=acts(),name=ka.keyName?ka.keyName(el,false):(el.getAttribute('data-tip')||el.getAttribute('aria-label')||'');
  /* 글이 `title` 에만 있는 요소(레일 접기 손잡이)는 그 글을 싣는다 — 떼면 볼 자리가 없다. 글 안에 키를 이미 적은 것은 이름 그대로 */
  retitle();
  var own=el.hasAttribute('data-tip')?'':el.getAttribute('title')||'';
  if(own&&!(k.key&&own.indexOf('('+k.key+')')>=0))name=own;
  untitle(el);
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
  retitle();
  kcur=null;
}
/* 길게 누르기 툴팁이 서는 링크·단추에서 브라우저 링크 메뉴를 막는다(#20278 판단 61, #20254 가 목록 행에 한 고침과 같은 꼴). 손가락이 그 요소에 닿은
   동안(떼고 0.4초까지 — 일부 브라우저는 뗀 뒤에 낸다)만 그 요소의 contextmenu 를 막는다. 마우스 우클릭은 pointerdown 이 mouse 라 막지 않는다 */
var heldEl=null,heldTimer=null;
function holdOff(){
  if(heldTimer)clearTimeout(heldTimer);
  heldTimer=setTimeout(function(){heldEl=null;heldTimer=null;},400);
}
document.addEventListener('contextmenu',function(e){
  if(heldEl&&e.target&&e.target.nodeType===1&&heldEl.contains(e.target))e.preventDefault();
},true);
document.addEventListener('pointerdown',function(e){
  hide();hideKey();eat=false;
  heldEl=null;if(heldTimer){clearTimeout(heldTimer);heldTimer=null;}
  if(e.pointerType==='mouse')return;
  var el=e.target.closest&&e.target.closest('[data-tip]');
  if(!el)return;
  heldEl=el.closest('a[href],button,summary,[role=button]');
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
  if(heldEl)holdOff();
},true);
/* 누름 취소 — 칩과 길게 누르기를 걷기만 한다(저장 아님, tests/test_issue149.py 그물이 이름으로 잰다) */
function cancel(){hide();if(heldEl)holdOff();}
document.addEventListener('pointercancel',cancel,true);
document.addEventListener('scroll',function(){
  hide();backToFocus();
},true);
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
  if(k){showKey(k);return;}
  if(kcur)backToFocus();
  var el=e.target.closest&&e.target.closest('[data-tip]');
  if(el&&!(e.relatedTarget&&el.contains(e.relatedTarget))){el.classList.remove('tipk');place(el);}   /* tipk — 글이 바뀌어 이제 이 길인 단추(머리 단추가 마킹을 끈 뒤) */
},true);
/* 마우스를 올려 둔 채 쪽을 새로 받았거나 단추의 글이 바뀌었다(web/livewatch.js) — 들어오는 이벤트가 없어 자리를 다시 잡는다. 안 잡으면 창 끝의
   상자가 밖으로 나가 쪽이 옆으로 밀린다 */
function again(){[].forEach.call(document.querySelectorAll('[data-tip]:hover,[data-tip]:focus-visible'),place);}
window.wdTip={again:again};
window.addEventListener('load',again);
document.addEventListener('mouseout',function(e){if(kcur&&!e.relatedTarget)backToFocus();},true);
document.addEventListener('focusin',function(e){tipTargets(e.target).forEach(place);});
/* 키보드 포커스(:focus-visible)면 키 있는 툴팁도. 편집 토글 체크박스는 포커스 링이 선 라벨(shell.css `.edittog:focus-visible~.pane`)
   하나에만 띄운다 — 이슈 상세는 머리에도 같은 토글의 「편집」이 있어, 거기 띄우면 링 선 라벨의 ::after 와 둘이 된다(#20135).
   그 라벨이 화면 밖이면 상자를 띄우지 않는다(가장자리에 떠 주인 없이 보인다) — ::after 가 라벨과 함께 있다. */
function isTog(t){return !!(t&&t.classList&&t.classList.contains('edittog'));}
function ringed(t){return tipTargets(t).filter(function(l){return l.closest('.pane')&&l.getClientRects().length;})[0];}
function focusTip(t){
  var fv=false;
  try{fv=t.matches(':focus-visible');}catch(_){}
  if(!fv)return;
  if(!isTog(t)){if(keyOf(t))showKey(t);return;}
  hideKey();
  var el=ringed(t);
  if(!el||el.classList.contains('tipoff'))return;
  el.classList.remove('tipk');place(el);
  var r=el.getBoundingClientRect();
  if(r.bottom>0&&r.top<window.innerHeight)showKey(el);
}
/* 상자를 거두되 편집 토글이 포커스를 쥐고 있으면 링 선 라벨로 되돌린다 — 스크롤하거나 마우스가 지나가도 그 툴팁은 남는다 */
function backToFocus(){hideKey();if(isTog(document.activeElement))focusTip(document.activeElement);}
document.addEventListener('focusin',function(e){
  var t=e.target,el=isTog(t)&&!t.checked&&t.matches(':focus-visible')&&ringed(t);
  /* 브라우저는 1px 체크박스만 화면에 들인다 — 링과 툴팁이 서는 라벨은 본문 아래라 잘린 채 남는다. 편집을 편 채면
     라벨(「읽기로」)이 긴 폼 끝이라 그대로 둔다 */
  if(el&&el.scrollIntoView){var r=el.getBoundingClientRect();if(r.top<0||r.bottom>window.innerHeight)el.scrollIntoView({block:'nearest'});}
  focusTip(t);
});
/* Space 로 펴고 접으면 링이 다른 pane 의 라벨로 옮겨 간다 — 포커스는 그대로라 focusin 이 없다 */
document.addEventListener('change',function(e){if(isTog(e.target))focusTip(e.target);});
/* 풍선이 선 초점 요소 — 키보드로 들어왔거나 초점에 둔 채 키를 눌렀다(그 키부터 브라우저가 `:focus-visible` 로 친다) */
var fvAt=null;
function fvOf(t){try{return t&&t.matches&&t.matches(':focus-visible')?t:null;}catch(_){return null;}}
document.addEventListener('focusin',function(e){fvAt=fvOf(e.target);},true);
document.addEventListener('keydown',function(){var a=document.activeElement;setTimeout(function(){if(document.activeElement===a)fvAt=fvOf(a);},0);},true);
document.addEventListener('keydown',function(e){
  if(e.key!=='Escape')return;
  /* 떠 있던 풍선을 닫았으면 그 Esc 에 표지(`wdTipClosed`)를 단다 — 잠시 보기 Esc(web/scope.js)가 그것을 보고 비켜 가 한 번에 두 일을 하지 않는다.
     `preventDefault` 는 쓰지 않는다: 풍선 단 단추에 초점이 있을 때 다른 Esc 손잡이(행 돌아가기·판 닫기 — `defaultPrevented` 를 본다)까지 멈춘다 */
  /* 풍선은 `:focus-visible` 일 때만 선다(CSS) — 마우스로 눌러 초점만 남은 단추는 풍선이 없으니 표지를 달지 않는다. 브라우저는 이 Esc 를
     받는 순간 초점을 `:focus-visible` 로 바꾸므로 지금 값이 아니라 Esc 앞의 값(`fvAt`)을 본다 */
  var a=document.activeElement,was=fvAt===a;
  var shown=was?tipTargets(a).filter(function(el){return !el.classList.contains('tipoff');}):[];
  if(kcur||shown.length)e.wdTipClosed=true;
  hideKey();
  shown.forEach(function(el){el.classList.add('tipoff');});
});
document.addEventListener('focusout',function(e){
  tipTargets(e.target).forEach(function(el){el.classList.remove('tipoff');});
  if(kcur)hideKey();
});
})();
