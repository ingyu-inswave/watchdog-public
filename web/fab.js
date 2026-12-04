
(function(){
var t=document.getElementById('fabtog');
var b=document.querySelector('.fabtop');
if(!t||!b)return;
b.addEventListener('click',function(e){
  e.preventDefault();
  t.checked=false;
  window.scrollTo({top:0,behavior:'smooth'});
});
})();
(function(){
  /* Esc 로 서랍, 그다음 FAB 다이얼을 닫는다(#780 3j) — 한 번에 하나. 서랍은 어두운 스크림과 함께 다이얼
     위에 뜨므로(ui.py 의 층 순서) 둘이 함께 열려 있으면 덮는 쪽인 서랍이 먼저다. 글을 쓰는 칸이면 건드리지
     않고, 화면 고유의 창(`details.rowmenu`·`.peek`·`#codetray`)이 떠 있으면 그쪽 몫이다. */
  var WRITE='input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]),textarea,select,[contenteditable]';
  document.addEventListener('keydown',function(e){
    if(e.key!=='Escape'||e.defaultPrevented||e.ctrlKey||e.metaKey||e.altKey)return;
    var a=document.activeElement;
    if(a&&a.closest&&a.closest(WRITE))return;
    if(document.querySelector('details.rowmenu[open],body>.card.peek,#codetray .traybody'))return;
    var ids=['mtog','fabtog'];
    for(var i=0;i<ids.length;i++){
      var t=document.getElementById(ids[i]);
      if(t&&t.checked){e.preventDefault();t.checked=false;t.focus({preventScroll:true});return;}
    }
  });
  /* 좁은 폭 서랍은 Tab 을 가둔다(#953) — 어두운 스크림이 나머지를 덮는 모달이라, 안 가두면 포커스가 스크림 밑
     (첫째가 빠른 액션 토글)으로 새 보이지 않는 곳을 걷는다. 서랍 안 처음·끝에서만 반대편 끝으로 돌리고 중간은
     브라우저 기본 Tab 에 맡긴다. 여는 토글(#mtog)에서의 Tab 은 서랍 첫 항목, Shift+Tab 은 끝 항목이다.
     스크림이 안 보이는 폭(1180px+ 레일은 상시 노출이라 모달이 아니다)이거나 열린 dialog(팔레트) 안이면 손대지 않는다. */
  var FOCUSABLE='a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
  document.addEventListener('keydown',function(e){
    if(e.key!=='Tab'||e.defaultPrevented||e.ctrlKey||e.metaKey||e.altKey)return;
    var m=document.getElementById('mtog'),d=document.querySelector('aside.drawer'),s=document.querySelector('.scrim');
    if(!m||!m.checked||!d||!s||getComputedStyle(s).display==='none')return;
    var a=document.activeElement;
    if(a&&a.closest&&a.closest('dialog[open]'))return;
    var fs=[].filter.call(d.querySelectorAll(FOCUSABLE),function(el){
      return el.getClientRects().length&&getComputedStyle(el).visibility!=='hidden';
    });
    if(!fs.length)return;
    var i=fs.indexOf(a),n=-1;
    if(i<0)n=e.shiftKey?fs.length-1:0;
    else if(e.shiftKey&&i===0)n=fs.length-1;
    else if(!e.shiftKey&&i===fs.length-1)n=0;
    if(n<0)return;
    e.preventDefault();fs[n].focus();
  });
})();
