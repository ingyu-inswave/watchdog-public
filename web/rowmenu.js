
(function(){
  if(window._rowmenu)return;window._rowmenu=1;
  /* 글을 쓰는 칸 — 여기서는 Esc 를 건드리지 않는다(#780 3j). 단축키가 켜져 있으면 keys.js 가 포커스를 푼다. */
  var WRITE='input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]),textarea,select,[contenteditable]';
  function items(d){
    return Array.prototype.slice.call(d.querySelectorAll('.rmenu .mi, .rmenu select'))
      .filter(function(b){return !b.disabled;});
  }
  function shut(d,refocus){
    d.removeAttribute('open');
    if(refocus){var s=d.querySelector('summary');if(s)s.focus({preventScroll:true});}
  }
  document.addEventListener('click',function(e){
    document.querySelectorAll('details.rowmenu[open]').forEach(function(d){
      if(!d.contains(e.target))d.removeAttribute('open');
    });
  });
  document.addEventListener('toggle',function(e){
    var t=e.target;
    if(!t.matches||!t.matches('details.rowmenu')||!t.open)return;
    document.querySelectorAll('details.rowmenu[open]').forEach(function(d){
      if(d!==t)d.removeAttribute('open');
    });
    if(window._reorder&&window._reorder.sync)window._reorder.sync(t);
    /* 열리면 첫 활성 항목으로(#780 3i) — toggle 은 미뤄 발화해 키보드 `.`가 준
       포커스보다 늦다. 이미 포커스가 있으면 건너뛰되, sync() 가 그 항목을
       막았으면(disabled) 첫 활성 항목으로 옮긴다. 재현 경위는 커밋
       「rowmenu.js 토글 포커스 경합 재현」로 찾는다(git log --grep). */
    var a=document.activeElement,s=t.querySelector('summary');
    if(a&&a!==document.body&&a!==s&&!a.disabled)return;
    var f=items(t)[0];
    /* 활성 항목이 하나도 없으면(예: /plan 한 행짜리 구획 — 옮기기 넷이 전부
       disabled) 남의 자리(disabled 버튼)에 포커스를 버려 두지 않고 ⋯로
       보낸다(T6-a 후속, 라운드1 리뷰). */
    if(f)f.focus({preventScroll:true});
    else if(s&&a!==s)s.focus({preventScroll:true});
  },true);
  document.addEventListener('keydown',function(e){
    if(e.defaultPrevented||e.ctrlKey||e.metaKey||e.altKey)return;
    var d=document.querySelector('details.rowmenu[open]');if(!d)return;
    var k=e.key,a=document.activeElement,s=d.querySelector('summary');
    if(k==='Escape'){
      if(a&&a.closest&&a.closest(WRITE))return;
      e.preventDefault();shut(d,true);return;
    }
    if(!a||a===s||!d.contains(a))return;
    /* select 는 제 키를 쓴다 — 화살표로 값을 고르고 Tab 으로 같은 항목의 버튼에 간다 */
    if(a.tagName==='SELECT'&&(k==='ArrowUp'||k==='ArrowDown'||(k==='Tab'&&!e.shiftKey)))return;
    var list=items(d),i=list.indexOf(a);
    if(k==='ArrowDown'||k==='ArrowUp'){
      e.preventDefault();if(!list.length)return;
      var n=k==='ArrowDown'?(i+1)%list.length:(i<=0?list.length-1:i-1);
      list[n].focus({preventScroll:true});
    }else if(k==='Home'||k==='End'){
      e.preventDefault();if(list.length)list[k==='Home'?0:list.length-1].focus({preventScroll:true});
    }else if(k==='Tab'){
      if(e.shiftKey){e.preventDefault();shut(d,true);}
      else{shut(d,false);if(s)s.focus({preventScroll:true});}   /* 기본 동작을 두어 ⋯ 다음으로 */
    }
  });
})();
