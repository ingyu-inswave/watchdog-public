
(function(){
  if(window._rowmenu)return;window._rowmenu={};
  /* 글을 쓰는 칸 — 여기서는 Esc 를 건드리지 않는다(#780 3j). 단축키가 켜져 있으면 keys.js 가 포커스를 푼다. */
  var WRITE='input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]),textarea,select,[contenteditable]';
  function items(d){
    return Array.prototype.slice.call(d.querySelectorAll('.rmenu .mi, .rmenu select'))
      /* 숨은 항목(`hidden` 이나 CSS 로 감춘 것 — 내 메뉴 고치기의 목록마다 다른 칸)은 초점을 못 받아 거기서 걸린다 */
      .filter(function(b){return !b.disabled&&!b.closest('[hidden]')&&(!b.getClientRects||b.getClientRects().length>0);});
  }
  function shut(d,refocus){
    d.removeAttribute('open');
    if(refocus){var s=d.querySelector('summary');if(s)s.focus({preventScroll:true});}
  }
  /* 메뉴 자리(이슈 #20551) — 아래로 열어 보이는 화면(폰은 하단 탭·＋ 위)에 안 들면 위로 열고, 위도 모자라면 넓은 쪽으로 열어
     높이를 줄여 안에서 굴린다. 떠 있는 것의 위끝을 재는 법은 web/landing.js `floor` 와 같다(그 파일은 이 부품을 쓰는 화면에 다 실리지 않는다).
     스스로 자리를 정하는 꼴(흐름 화면 폰의 `fixed`, PC 화면 폰의 `static`)은 건드리지 않는다. MIN 은 메뉴를 이보다 작게 줄이지 않는 높이다. */
  var PAD=8,MIN=96;
  function pinned(el){
    for(var n=el;n&&n!==document.body;n=n.parentElement){
      if(/^(fixed|sticky)$/.test(getComputedStyle(n).position))return n;
    }
    return null;
  }
  /* `s` 는 메뉴를 연 것(없으면 `summary`) — 이슈 상세의 고르는 판(web/idvals.js)이 단추를 준다 */
  function room(d,m,s){
    var ih=window.innerHeight,r=m.getBoundingClientRect(),top=0,bot=ih;
    function each(sel,fn){
      Array.prototype.forEach.call(document.querySelectorAll(sel),function(el){
        var p=pinned(el),b=el.getBoundingClientRect();
        if(p&&b.height&&b.left<r.right&&b.right>r.left)fn(b,p);
      });
    }
    each('nav,label.fabmain,.secbtn,.mm-bar',function(b){if(b.top>ih/2)bot=Math.min(bot,b.top);});
    each('[data-wd-fbar],[data-wd-fline],.fbox-bar',function(b,p){b=p.getBoundingClientRect();if(b.bottom<ih/2)top=Math.max(top,b.bottom);});
    /* 넘치는 것을 자르는 조상(일정의 `.gwrap`, 칸 안에서 구르는 목록)은 그 상자도 끝이다. 남는 자리가 MIN 도 안 되면 조상은 없는 셈 친다 */
    var t=top,b=bot;
    for(var n=d.parentElement;n&&n!==document.body;n=n.parentElement){
      if(getComputedStyle(n).overflowY==='visible')continue;
      var c=n.getBoundingClientRect();t=Math.max(t,c.top);b=Math.min(b,c.bottom);
    }
    s=(s||d.querySelector('summary')).getBoundingClientRect();
    return Math.max(b-s.bottom,s.top-t)<MIN+PAD?{top:top,bot:bot}:{top:t,bot:b};
  }
  function place(d){
    var m=d.querySelector('.rmenu'),s=d.querySelector('summary');
    if(!m||!s)return;
    var st=m.style,y=m.scrollTop;
    st.top=st.bottom=st.maxHeight=st.overflowY='';
    if(getComputedStyle(m).position!=='absolute')return;
    /* 들어오는 움직임(PC 화면의 scale)에 안 흔들리게 메뉴 높이는 offset 으로 잰다 */
    var h=m.offsetHeight,gap=m.offsetTop-s.offsetTop-s.offsetHeight,b=s.getBoundingClientRect(),r=room(d,m);
    var below=r.bot-PAD-b.bottom-gap,above=b.top-gap-r.top-PAD;
    /* 칸 메뉴(`data-up`, 설정 화면의 ⋯)는 쌓는 배치에서 제 칸의 값과 팀 줄을 안 가리게 위로 먼저 연다 */
    if(h<=below&&!(d.hasAttribute('data-up')&&window.innerWidth<=719&&h<=above))return;
    var up=above>=h||above>below,max=Math.max(MIN,Math.floor(up?above:below));
    if(up){st.top='auto';st.bottom='calc(100% + '+gap+'px)';}
    if(h<=max)return;
    /* 마지막으로 보이는 항목을 반만 보여 아래에 더 있음을 알린다 — 폰은 굴림 막대가 안 보인다 */
    var cut=0;
    m.querySelectorAll('.mi').forEach(function(i){var c=i.offsetTop+i.offsetHeight/2;if(i.offsetHeight&&c<=max)cut=Math.max(cut,c);});
    st.maxHeight=Math.round(cut>=MIN?cut:max)+'px';st.overflowY='auto';m.scrollTop=y;
  }
  window._rowmenu.room=room;
  window._rowmenu.place=place;   /* 연 채 내용을 갈아 끼운 메뉴(web/mymenu.js 둘째 층)가 자리를 다시 잡는다 */
  /* 초점을 받은 항목이 보이게 — 줄인 메뉴 안을 굴리고, 연 채 화면을 굴려 행이 밀려났으면 자리를 다시 잡고 화면도 굴린다 */
  function show(d,el){
    var m=d.querySelector('.rmenu');if(!m||!m.contains(el))return;
    function off(){
      var r=room(d,m),b=el.getBoundingClientRect();
      return b.bottom>r.bot?b.bottom-r.bot+PAD:b.top<r.top?b.top-r.top-PAD:0;
    }
    function near(){el.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});}
    if(m.scrollHeight>m.clientHeight){
      var a=el.getBoundingClientRect(),c=m.getBoundingClientRect();
      if(a.top<c.top+4)m.scrollTop-=c.top+4-a.top;else if(a.bottom>c.bottom-4)m.scrollTop+=a.bottom-c.bottom+4;
    }
    if(!off())return;
    place(d);near();
    var dy=off();if(dy)window.scrollBy({top:dy,behavior:'instant'});
  }
  function go(d,el){el.focus({preventScroll:true});show(d,el);}
  /* 속성이 바뀐 그 자리(칠하기 전)에서 맞춘다 — toggle 은 늦어 아래로 열린 메뉴가 한 번 비친다. 메뉴 안에 든 접이가 펴져도 다시 잰다 */
  if(window.MutationObserver)new MutationObserver(function(ms){
    ms.forEach(function(x){var d=x.target.closest('details.rowmenu[open]');if(d)place(d);});
  }).observe(document,{subtree:true,attributes:true,attributeFilter:['open']});
  if(window.addEventListener)window.addEventListener('resize',function(){
    document.querySelectorAll('details.rowmenu[open]').forEach(place);
  });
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
    /* 폰의 뒤로 한 번은 이 메뉴만 접는다(이슈 #20682) — 앞 메뉴를 닫은 뒤에 불러야 그 칸을 물려받는다 */
    if(window.wdBack)window.wdBack.fold(t);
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
    if(f)go(t,f);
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
      go(d,list[n]);
    }else if(k==='Home'||k==='End'){
      e.preventDefault();if(list.length)go(d,list[k==='Home'?0:list.length-1]);
    }else if(k==='Tab'){
      if(e.shiftKey){e.preventDefault();shut(d,true);}
      else{shut(d,false);if(s)s.focus({preventScroll:true});}   /* 기본 동작을 두어 ⋯ 다음으로 */
    }
  });
})();
