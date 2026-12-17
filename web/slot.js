// 칸 모드 문서(`wdslot=1`, 이슈 #20088) — 한 창 여러 칸 셸의 칸(iframe) 안에서만 실린다. 머리 맨 앞에 서서 동기로 돈다.
(function(){
  // ⓪ 폭 문턱 — 화면 스크립트는 창 폭으로 묻는데(`(min-width:1180px)`) 칸은 레일만큼 좁다. `ui.slot_width`·`ui.slot_css` 와 같은 셈으로 옮긴다.
  var RAILS=[[1600,252],[1280,240],[1180,216],[768,56],[0,0]],mm=window.matchMedia;
  function slotWidth(px){
    var w=Infinity,own=false;
    RAILS.forEach(function(r){if(r[0]>px)w=Math.min(w,r[0]-r[1]);else if(!own){own=true;w=Math.min(w,px-r[1]);}});
    return w;
  }
  function slotQuery(q){
    return String(q).replace(/(min|max)-width:\s*(\d+(?:\.\d+)?)px/g,function(_,k,v){
      v=+v;var edge=k==='min'?v:Math.floor(v)+1;return k+'-width:'+ +(slotWidth(edge)-(edge-v)).toFixed(3)+'px';});
  }
  /* `real` 은 옮기지 않는 물음 — 화면 굽기(`web/bake.js`)는 이미 칸 폭으로 옮겨진 CSS 의 조건을 묻는다. 또 옮기면 걸리지 않은 규칙이 그림에 걸린다 */
  if(mm){
    window.matchMedia=function(q){return mm.call(window,slotQuery(q));};
    window.matchMedia.real=function(q){return mm.call(window,q);};
  }
  // ① 셸이 이 칸을 받는다 — 셸(`web/desk.js` 의 `wdDesk.adopt`)이 아직 없거나 다른 출처면 조용히 넘어간다.
  try{if(window.parent&&window.parent!==window&&window.parent.wdDesk&&window.parent.wdDesk.adopt)window.parent.wdDesk.adopt(window);}catch(e){}
  // ①-1 칸 하나 꼴 셸(`wdDesk.solo`)의 창 폭 1179 밑은 레일이 없다 — 칸 문서가 셸 없는 화면과 같은 문(머리 메뉴 단추 `.topmenu` 또는 하단 탭 줄의 「메뉴」 칸 `.nmenu`)을 들고
  // 그 자리를 비우게 창 폭 표지를 단다(`desk.css`): `data-wd-menu`(1179 이하) · `data-wd-col`(768 이상) · `data-wd-fab`(1023 이하). 칸의 폭이 아니라 창의 폭(조수 창이 열리면
  // 칸만 좁아진다)이라 셸에게 묻는다. 두 문이 여는 드로어는 셸에 있다. 탭 줄 셸의 칸에는 아무것도 달지 않는다.
  // 물음은 셸 창의 것이라 칸 문서가 떠나도 남는다 — 떠날 때 떼지 않으면 걷힌 문서가 셸에 붙들려 메모리가 안 돌아온다. 되살아나면 다시 단다.
  var solo=null;
  try{var P=window.parent;if(P&&P!==window&&P.wdDesk&&P.wdDesk.solo){
    solo=P;
    var de=document.documentElement,tags=[['data-wd-menu','(max-width:1179px)'],['data-wd-col','(min-width:768px)'],['data-wd-fab','(max-width:1023px)']].map(function(f){
      var mq=P.matchMedia(f[1]);return {mq:mq,set:function(){de.toggleAttribute(f[0],mq.matches);}};
    });
    var watch=function(){tags.forEach(function(t){t.set();t.mq.addEventListener('change',t.set);});};
    watch();
    window.addEventListener('pagehide',function(){tags.forEach(function(t){t.mq.removeEventListener('change',t.set);});});
    window.addEventListener('pageshow',function(e){if(e.persisted)watch();});
    document.addEventListener('click',function(e){
      var l=e.target.closest&&e.target.closest('label.topmenu,label.nmenu'),m=l&&P.document.getElementById('mtog');
      if(m){e.preventDefault();m.click();if(m.checked)m.focus({preventScroll:true});}      // 초점도 넘긴다 — Esc 로 닫기와 Tab 가두기(`web/layerkeys.js`)는 셸 문서의 키만 듣는다
    });
  }}catch(e){}
  // ①-2 메뉴 숫자(#20115)는 레일을 든 셸에만 있다 — 칸 안에서 답이 저장되면 셸에게 바로 다시 묻게 한다(`fresh.js`·`sessionchat.js` 가 부른다).
  try{if(window.parent!==window&&window.parent.wdDesk)window.wdMenuCnt={ask:function(after){var c=window.parent.wdMenuCnt;if(c)c.ask(after);},
    paint:function(){},tip:function(){return '';}};}catch(e){}
  // 칸 하나 꼴 셸의 칸은 하단 탭 줄을 제가 든다 — 줄이 문서에 선 때 셸에게 칠해 달라고 한다(그 뒤로는 셸이 답을 받을 때마다 칠한다).
  try{if(solo)document.addEventListener('DOMContentLoaded',function(){var c=solo.wdMenuCnt;if(c)c.paint();});}catch(e){}
  // ② 폼 제출에 칸 표시를 잇는다(`web/panel.js` 의 `chrome=0` 꼴) — GET 폼은 숨은 칸, 그 밖은 action 쿼리. 그래야 제출 뒤
  // 화면(302 착지 포함 — 서버가 Location 에 잇는다)도 칸 모드라 칸 안에 레일이 한 겹 더 서지 않는다.
  function mark(u){try{var x=new URL(u,location.href);if(x.origin!==location.origin)return u;
    if(x.searchParams.get('wdslot')!=='1')x.searchParams.set('wdslot','1');
    return x.pathname+x.search+x.hash;}catch(e){return u;}}
  document.addEventListener('submit',function(e){
    var f=e.target;if(!f||f.tagName!=='FORM')return;
    if((f.getAttribute('method')||'get').toLowerCase()==='get'){
      if(!f.querySelector('input[name="wdslot"]')){var i=document.createElement('input');i.type='hidden';i.name='wdslot';i.value='1';f.appendChild(i);}
    }else{f.setAttribute('action',mark(f.getAttribute('action')||(location.pathname+location.search)));}
  },true);
  // ③ meta refresh 대신 — 보이는 칸만 정한 초마다 다시 싣는다. 뒤에 숨은 칸(`document.hidden`)은 쉰다. 화면 보내기 창이 열렸거나 글이 남은
  // 칸(`hold`)과 읽으면 사라지는 알림이 선 칸은 건너뛴다(이슈 #20110, `fresh.js` 의 타이머와 같다). `<html>` 의 같은 속성은 셸의 것이라 안 본다.
  function held(){var n=window.wdScreenSend;return !!((n&&n.hold())||document.querySelector('body [data-fresh-hold]'));}
  // 떠나는 중(낸 폼·눌린 링크의 답을 기다린다)에 다시 실으면 그 이동이 취소된다(이슈 #20132, `fresh.js`)
  function going(){var f=window.wdFresh;return !!(f&&f.leaving&&f.leaving());}
  function every(){
    var b=document.body,n=b?parseInt(b.getAttribute('data-slot-refresh'),10):0;
    if(!(n>0))return;
    setInterval(function(){
      if(document.hidden||held()||going())return;
      window.__wdSelf=1;          // 셸의 재는 줄이 사람이 다시 읽은 것으로 안 세게 — 칸끼리 함께 쓰는 `wd.move.auto` 는 옆 칸 것을 덮는다
      location.reload();
    },n*1000);
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',every);else every();
})();
