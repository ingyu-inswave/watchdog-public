(function(){
  /* 행 → 판(이슈 #2308 판 2, 판단 4·5·13·14·16) — 서버 부품 `rowpanel.py` 가 그린 `.rp-row` 를 누르면 그 행의 동작이 판에 선다.
     행은 누르는 자리 하나다: 머리 아이콘 · 두 줄 · 끝 화살표, 행 안에 보이는 단추·폼은 없다. 행 안 링크는 링크로 남는다 —
     링크·단추·폼 밖을 누를 때만 판이 열린다.
     - 폰 판정(`(max-width:1179px) and (pointer:coarse)`, web/sheet.js 와 같은 질의)이면 공통 밀기 엔진의 상세 시트다
       (`esqSwipe.detail`). 이 파일은 그 시트를 「꼬리·덧줄 → 글 줄 → 맨 아래 채운 주 단추」로 짓게 알릴 뿐이다(`primary`·`lines`).
       시트를 따로 만들지 않는다. 폰 누름은 행의 도착지로 바로 간다(이슈 #20169, 엔진 `go` ← `dest`) — 서버가 `data-rp-go` 를 단
       줄의 링크, 없으면 주 동작이 링크 하나일 때 그 링크. 도착지가 없는 행만 누름이 시트다. 길게 누르기는 늘 시트다.
       바꾸는 동작(했다·맡기기·push·이슈로 만들기 같은 폼)은 누름에 걸지 않는다.
     - 그 밖(데스크톱·마우스 창)은 오른쪽 판(`aside.rp-panel`)이다. 고른 행은 왼쪽 4px 막대 + `--sel-bg`. 판은 꼬리 · 제목(16/600) ·
       덧줄 · 동작 줄 · 맨 아래 채운 주 단추 하나. Esc 로 닫는다. 판이 열린 동안 Enter 는 주 동작(맡기기의 10초 유예는 화면 스크립트가
       그대로 탄다), j/k 는 보이는 다음·앞 행으로 옮기고 판이 따라간다(결정 2308.1). 판이 닫혀 있으면 j/k 는 셸 단축키(web/keys.js)의
       행 이동 그대로이고, 행에 포커스가 있을 때 Enter 가 판을 연다. 키는 문서 잡기 단계에서 받고 처리하면 막는다 — keys.js 는
       `defaultPrevented` 를 보고 비킨다(옛 KEYS_JS `go` 충돌처럼 두 처리가 한 키를 나눠 먹지 않게).
       판 키는 포커스가 판 안·고른 행·body 일 때만 받고, 겹창(도움말 dialog·검색 창·시트)이 떠 있으면 쉰다 — 토스트 「되돌리기」의
       Enter 가 주 동작(맡기기)으로 뒤집히던 리뷰 C1. 반복 키는 받지 않고, 주 동작은 한 행에 한 번(접히는 행·`data-rp-ran`·1초
       안 연타는 거른다, 리뷰 C2). 판을 열면 포커스가 판으로 가고(줄로 바로 Tab), 닫으면 행으로 돌아온다. 행은 `aria-expanded`.
     판의 줄은 행 동작(`.rp-acts` 의 자식, ⋯ 메뉴는 그 항목)의 복제다. 누르면 판을 닫고 행의 원래 단추·링크를 누른다 — 화면
     스크립트의 처리(맡기기·했다 10초 유예, 나중에)를 그대로 타게. 판 안 누름은 복제본을 보내지 않는다: 목록이 다시 그려졌으면
     같은 `data-key` 의 새 행에서 누르고, 행이 없어졌으면 판을 닫는다(리뷰 I1 — 낡은 복제 폼이 유예 없이 나가던 길). 판이 쥔 행이
     문서에서 떨어지면 MutationObserver 가 같은 일을 미리 한다. 고를 칸이 있는 폼이면 복제한 폼이 제 값으로 보낸다.
     누를 때 받는 덧줄(`.rp-late[data-rp-src]`, 이슈 #20018 판 3 — 멈춤 행의 이슈 진단)은 판이나 시트가 열릴 때 받아 그 자리에 싣고, 조각의
     바닥 단추(`.dg-foot`)를 판·시트 바닥으로 옮긴다. 그 단추가 이 행의 주 동작이다(Enter 도). 닫기·취소는 web/diag.js 가 보낸다. 목록이
     다시 그려져도 판을 다시 짓지 않고, 행이 사라져도 닫지 않는다(`lateSync`) — 닫은 자리의 「취소」가 판 안에 있다.
     `data-rp-confirm` 줄은 첫 누름에 글이 그 값(「한 번 더 누르면 지운다」)으로 바뀌고 두 번째 누름에 실행한다(판과 시트 모두). */
  if(window.esqRowPanel)return;
  var PHONE='(max-width:1179px) and (pointer:coarse)';
  var CTL='a,button,form,summary,input,select,textarea,label,details,[contenteditable]';
  var UNITS='.rp-acts > :not(details), .rp-acts details.rowmenu .rmenu > *';
  var HIT='button,a,input[type=submit]';
  /* 판 키를 쉬게 하는 겹창 — 도움말(keys.js `?` dialog)·검색 창(`html.sw-open`)·메뉴·상세 시트(`.sheet.on`) */
  var MODAL='dialog[open],[aria-modal=true],.sheet.on';
  var GUARD_MS=1000;      /* 같은 행의 주 동작을 다시 받지 않는 시간 — 접힘(300ms)이 끝나기 전에 오는 연타·반복 */
  function phone(){return !!(window.matchMedia&&matchMedia(PHONE).matches);}
  function sheetMode(){return phone()&&!!window.esqSwipe&&!!window.esqSheet;}
  /* 닫힌 접이 안의 행은 좌표가 살아 있어 checkVisibility 로도 본다(web/kbdbase.js 와 같은 판정) */
  function shown(el){return !!el&&el.getClientRects().length>0&&(!el.checkVisibility||el.checkVisibility());}
  function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function units(row){return [].slice.call(row.querySelectorAll(UNITS));}
  function hits(el){return [el].concat([].slice.call(el.querySelectorAll(HIT))).filter(function(x){return x.matches(HIT);});}
  function strip(el){   /* 복제본에서 행 몫 표식을 뗀다 — 같은 id·밀기 폼 표식·행 Enter 표적이 둘 생기지 않게 */
    [el].concat([].slice.call(el.querySelectorAll('*'))).forEach(function(x){
      ['id','data-sw','data-nav-main','data-nav-item','draggable'].forEach(function(a){x.removeAttribute(a);});
    });
    return el;
  }
  function editable(t){return !!(t&&t.closest&&t.closest('input,textarea,select,[contenteditable]'));}
  function hasInputs(k){return !!k.querySelector('select,textarea,input:not([type=hidden]):not([type=submit]):not([type=button])');}
  /* 보이는 겹창만 센다 — 검색 창 층은 처음 열 때 지어져 닫힌 뒤에도 `hidden` + `aria-modal` 로 DOM 에 남는다(재리뷰 Important) */
  function modal(){return [].some.call(document.querySelectorAll(MODAL),shown)||document.documentElement.classList.contains('sw-open');}
  /* 행이 지금 동작을 받을 수 있나 — 접히는 중·접힌 행(엔진 `fold` 가 높이 0 을 단다), 문서에서 떨어진 행, 방금 주 동작을 받은
     행(GUARD_MS 안)은 아니다. 되돌리기·거절로 되살아난 행은 엔진이 style 을 접기 전 글로 돌리므로 다시 받는다 */
  function busy(row){
    if(!row||!row.isConnected||!shown(row))return true;
    var st=row.style;if(st.height==='0px'||st.display==='none')return true;
    var at=+(row.getAttribute('data-rp-ran')||0);
    return !!at&&Date.now()-at<GUARD_MS;
  }
  function keyOf(row){return row&&row.getAttribute('data-key');}
  function rowBy(k){return k?document.querySelector('.rp-row[data-key="'+(window.CSS&&CSS.escape?CSS.escape(k):k)+'"]'):null;}
  /* 조각이 다시 끼워져 행이 바뀌었으면 같은 `data-key` 의 보이는 새 행 — 없으면 null */
  function refind(row){
    if(row&&row.isConnected)return row;
    var n=rowBy(keyOf(row));
    return n&&shown(n)&&!n.closest('.rp-panel')?n:null;
  }

  /* 확인 한 번(판단 6) — 첫 누름은 글만 바꾼다. 아이콘은 그대로 */
  function arm(k,hit){
    k.classList.add('rp-armed');
    var ic=hit.querySelector('.msr');
    hit.innerHTML=(ic?ic.outerHTML:'')+esc(k.getAttribute('data-rp-confirm')||'한 번 더 누르면 실행한다');
    try{hit.focus();}catch(x){}
  }

  /* ── 누를 때 받는 덧줄(이슈 #20018 판 3) ── */
  /* late: 지금 열린 판·시트의 자리 하나. 답은 그 자리가 아직 late 일 때만 싣는다 — 행을 빨리 옮기면 앞 행의 진단이 뒤 행 밑에 서지 않는다 */
  var late=null;
  function D(){return window.wdDiag||{};}
  function lateOpen(box,row,tail,lines,foot){
    lateClose();
    var slot=box.querySelector('[data-rp-src]');if(!slot)return;
    late={box:box,slot:slot,foot:foot,tail:tail,lines:lines,key:keyOf(row),iid:slot.getAttribute('data-rp-iid'),
          said:tailOf(row),here:true,ctl:window.AbortController?new AbortController():null};
    if(D().forget)D().forget(late.iid);      /* 앞에 열었을 때의 알림·고른 값을 잇지 않는다 */
    lateFetch(late);
  }
  function lateFetch(me){
    fetch(me.slot.getAttribute('data-rp-src'),{credentials:'same-origin',cache:'no-store',signal:me.ctl?me.ctl.signal:undefined}).then(function(r){
      return r.text().then(function(h){return {ok:r.ok,html:h};});
    }).then(function(x){
      if(late!==me)return;
      if(!x.ok){lateFail(me,x.html.indexOf('dgn-fail')>=0?x.html:'');return;}
      me.slot.innerHTML=x.html;
      var f=me.slot.querySelector('.dg-foot');
      if(f){me.foot.innerHTML='';me.foot.appendChild(f);me.foot.hidden=false;}
    }).catch(function(){if(late===me)lateFail(me,'');});
  }
  function lateFail(me,html){
    me.slot.innerHTML=(html||'<p class="dgn-fail">진단을 읽지 못했다 — 관제소에 닿지 않는다</p>')
      +'<button type="button" class="btn sm ghost nx-b" data-rp-again data-keep-label="next"><span class="msr" aria-hidden="true">refresh</span> 다시 받기</button>';
  }
  /* 판을 닫으면 자리와 바닥 단추를 문서에서 뗀다 — 남으면 같은 id 의 폼이 둘이 되고, 고른 채 남은 칸이 화면 신선도(web/fresh.js)를
     붙든다. 시트는 내려가는 동안(300ms) 보이므로 그 뒤에 뗀다 */
  function lateClose(wait){
    var me=late;late=null;if(!me)return;
    if(me.ctl)me.ctl.abort();
    var foot=me.foot.querySelector('.dg-foot'),root=me.slot.querySelector('[data-dg]');
    if(root)root.removeAttribute('data-dg');      /* 이제 답을 받을 판이 없다 — 한 일은 화면이 알림으로 말한다(`wd:diag`) */
    me.slot.inert=true;if(foot)foot.inert=true;
    var off=function(){me.slot.remove();if(foot)foot.remove();};
    if(wait)setTimeout(off,350);else off();
  }
  function tailOf(row){var t=row&&row.querySelector('.rp-tail');return t?t.innerHTML:'';}
  /* 목록이 다시 그려졌다 — 같은 열쇠의 행이 없으면(방금 닫아 뺀 행 `data-gone` 도) 행의 단추를 누르는 줄(보관·보류로)을 감추고 낡은 꼬리를 비운다. 돌아오면 되돌린다.
     행의 말이 바뀌었거나 다른 곳에서 사라졌으면 진단도 다시 받는다(여기서 닫은 것은 web/diag.js 가 이미 다시 받았다) */
  function lateSync(){
    var me=late;if(!me||!me.slot.isConnected)return;
    var f=me.slot.querySelector('.dg-f');
    me.tail.classList.toggle('rp-dup',!!f&&f.textContent===me.tail.textContent);      /* 꼬리가 결론과 같은 말이면 한 번만 */
    var row=rowBy(me.key),here=!!row&&!row.hasAttribute('data-gone'),said=here?tailOf(row):'';
    if(here===me.here&&(!here||said===me.said))return;
    me.here=here;me.said=here?said:me.said;
    me.tail.innerHTML=said;
    [].forEach.call(me.lines.children,function(k){if(k.matches('form'))k.hidden=!here;});
    if(!me.slot.querySelector('[data-dg-undo]')&&D().again)D().again(me.iid);
  }
  document.addEventListener('click',function(e){
    var b=e.target&&e.target.closest&&e.target.closest('[data-rp-again]');
    if(b&&late&&late.slot.contains(b)){b.disabled=true;lateFetch(late);}
  });
  /* 바닥의 주 동작 — 결론의 첫 단추. 닫기가 잠겨 있으면(끝난 방식을 안 골랐다) 누르지 않고 고르는 자리로 간다 */
  function latePrimary(){
    var b=late.foot.querySelector('.dg-foot button,.dg-foot a');if(!b)return false;      /* 예약 행의 첫 단추는 창을 여는 링크다 */
    if(b.disabled){var i=late.slot.querySelector('input[name=end]');if(i)i.focus();return false;}
    lastRun=Date.now();b.focus({preventScroll:true});b.click();return true;      /* 잠긴 단추가 초점을 놓으면 web/diag.js 가 「취소」로 옮긴다 */
  }

  /* ── 오른쪽 판 ── */
  var P=null,cur=null,lastRun=0;   /* lastRun: 마지막 주 동작 시각 — 그 뒤 GUARD_MS 동안 Enter 는 판을 열지도 주 동작을 하지도 않는다 */
  function ensure(){
    if(P)return P;
    var el=document.createElement('aside');el.className='rp-panel';el.id='rp-panel';el.hidden=true;el.tabIndex=-1;
    el.setAttribute('aria-label','고른 행의 동작');
    el.innerHTML='<div class="rp-ph"><p class="rp-ptail"></p><button type="button" class="rp-x" aria-label="판 닫기 (Esc)" title="판 닫기 (Esc)">'
      +'<span class="msr" aria-hidden="true">close</span></button></div><h2 class="rp-ptitle"></h2><div class="rp-pinfo"></div>'
      +'<div class="rp-lines"></div><div class="rp-pfoot"></div>';
    document.body.appendChild(el);
    P={el:el,tail:el.querySelector('.rp-ptail'),title:el.querySelector('.rp-ptitle'),info:el.querySelector('.rp-pinfo'),
       lines:el.querySelector('.rp-lines'),foot:el.querySelector('.rp-pfoot')};
    el.addEventListener('click',onPanelClick);
    return P;
  }
  function fill(row){
    var us=units(row),t=row.querySelector('.rp-t'),tl=row.querySelector('.rp-tail'),inf=row.querySelector('.rp-info');
    P.tail.innerHTML=tl?tl.innerHTML:'';P.tail.classList.remove('rp-dup');
    P.title.innerHTML='';if(t)P.title.appendChild(strip(t.cloneNode(true)));
    P.info.innerHTML='';
    if(inf){var ki=strip(inf.cloneNode(true));ki.hidden=false;P.info.appendChild(ki);}
    P.lines.innerHTML='';P.foot.innerHTML='';
    us.forEach(function(u,i){
      var k=strip(u.cloneNode(true)),pri=u.matches('[data-rp-primary]');
      k.setAttribute('data-rp-i',String(i));k.hidden=false;
      hits(k).forEach(function(x){x.className=pri?'rp-pri':'rp-line';});
      if(u.matches('[data-rp-danger]'))k.classList.add('rp-danger');
      (pri?P.foot:P.lines).appendChild(k);
    });
    P.foot.hidden=!P.foot.firstChild;P.lines.hidden=!P.lines.firstChild;P.info.hidden=!P.info.firstChild;
    cur={row:row,units:us,key:keyOf(row)};
    if(window.wdKeep)window.wdKeep.restore(P.el);      /* 판의 폼은 열 때마다 새로 베낀 것이다 — 쓰던 글을 되살린다 */
    lateOpen(P.el,row,P.tail,P.lines,P.foot);
  }
  function isOpen(){return !!(P&&!P.el.hidden&&cur);}
  function focusRow(row){
    if(!row||!row.isConnected)return;
    if(!row.hasAttribute('tabindex'))row.setAttribute('tabindex','-1');
    try{row.focus({preventScroll:true});}catch(x){}
  }
  function mark(row,on){if(row){row.classList.toggle('rp-sel',on);row.setAttribute('aria-expanded',on?'true':'false');}}
  /* 판을 연다 — 포커스는 판으로 옮긴다(줄로 Tab 이 바로 간다). 판이 닫히면 행으로 돌아온다 */
  function open(row,keep){
    if(busy(row))return false;
    ensure();
    if(cur&&cur.row!==row)mark(cur.row,false);
    mark(row,true);
    fill(row);
    P.el.hidden=false;document.body.classList.add('rp-on');
    row.scrollIntoView({block:'nearest'});
    if(!keep)try{P.el.focus({preventScroll:true});}catch(x){}
    return true;
  }
  function close(back){
    if(!P)return;
    var row=cur&&cur.row;cur=null;
    var had=P.el.contains(document.activeElement);
    P.el.hidden=true;document.body.classList.remove('rp-on');lateClose();
    if(row){mark(row,false);if(back||had)focusRow(row);}
  }
  /* 고른 행 없는 빈 판(이슈 #2349 판단 40) — 판을 열고 글 한 줄만 싣는다. 행을 열면 `fill` 이 지운다 */
  function note(text){
    ensure();
    if(cur)mark(cur.row,false);
    cur=null;lateClose();
    P.tail.innerHTML='';P.tail.classList.remove('rp-dup');P.title.innerHTML='';P.lines.innerHTML='';P.foot.innerHTML='';
    P.info.innerHTML='<p class="rp-pnote">'+esc(text)+'</p>';
    P.info.hidden=false;P.lines.hidden=true;P.foot.hidden=true;
    P.el.hidden=false;document.body.classList.add('rp-on');
  }
  /* 쥔 행이 사라졌는데 `data-rp-keep` 이면 판을 닫지 않는다(판단 85) — 글 한 줄을 한 번 싣고 판의 단추를 잠근다 */
  function gone(){
    if(P.info.querySelector('.rp-gone'))return;
    P.info.insertAdjacentHTML('afterbegin','<p class="rp-gone" role="status">이미 답했다 — 다른 곳에서</p>');
    P.info.hidden=false;
    [].forEach.call(P.foot.querySelectorAll('button'),function(b){b.disabled=true;});
  }
  /* 목록이 다시 그려지면(조각 교체·SWR) 판이 쥔 행을 같은 열쇠의 새 행으로 바꾸고, 없으면 판을 닫는다.
     `data-rp-keep` 행(결정 판, 이슈 #2349)은 판 DOM 을 다시 짓지 않고(고른 값 보존) 쥔 행만 새 행으로 옮기며, 새 행이 없으면
     닫지 않고 「이미 답했다」를 띄운 채 false — 판의 누름·Enter 는 그 뒤로 아무것도 보내지 않는다 */
  function resync(){
    if(!isOpen()||cur.row.isConnected)return true;
    var n=refind(cur.row),keepIt=cur.row.hasAttribute('data-rp-keep');
    if(late&&late.box===P.el){        /* 받아 온 진단은 그대로 두고 쥔 행만 옮긴다. 행이 없어도 닫지 않는다(`lateSync`) */
      if(!n||busy(n))return false;
      mark(n,true);cur={row:n,units:units(n),key:keyOf(n)};return true;
    }
    if(keepIt){
      if(n&&!busy(n)){
        if(P.info.querySelector('.rp-gone')){open(n,true);return true;}   /* 사라졌던 행이 돌아왔다 — 잠근 판을 새로 짓는다 */
        mark(cur.row,false);mark(n,true);cur={row:n,units:units(n),key:keyOf(n)};return true;
      }
      gone();return false;
    }
    if(n&&!busy(n)){open(n,true);return true;}
    close(false);return false;
  }
  if(window.MutationObserver)new MutationObserver(function(){if(isOpen()&&!cur.row.isConnected)resync();if(late)lateSync();})
    .observe(document.documentElement,{childList:true,subtree:true});
  /* 판이 있는 행만 — 링크 행(`a.rp-row`)은 j/k 가 판을 옮겨 가는 자리가 아니다 */
  function visibleRows(){return [].filter.call(document.querySelectorAll('.rp-row:not(a)'),function(r){return shown(r)&&!r.closest('.rp-panel');});}
  function neighbour(row,d){var rs=visibleRows(),i=rs.indexOf(row);return i<0?null:(rs[i+d]||null);}
  function step(d){
    if(!cur)return;
    var n=neighbour(cur.row,d);
    while(n&&busy(n))n=neighbour(n,d);
    if(n)open(n);
  }
  /* 행의 원래 단추·링크를 누른다 — 판을 먼저 닫는다. 주 동작이면 그 행에 한 번만(`data-rp-ran`). 동작이 행을 접었으면 포커스를
     다음 행(없으면 앞 행)으로, 행이 남았으면 그 행으로 넘겨 j/k·Enter 를 잇게 한다 */
  function run(row,to,pri){
    var next=neighbour(row,1)||neighbour(row,-1);
    if(pri){row.setAttribute('data-rp-ran',String(Date.now()));lastRun=Date.now();}
    close(false);
    to.click();
    if(busy(row)&&next)focusRow(next);
    else setTimeout(function(){
      var a=document.activeElement;if(a&&a!==document.body&&!row.contains(a))return;   /* 동작이 포커스를 옮겼다 */
      if(row.isConnected&&shown(row))focusRow(row);else if(next)focusRow(next);
    },360);
  }
  function primary(){
    if(late&&late.box===P.el)return latePrimary();
    if(P&&P.foot.querySelector('button[disabled]'))return false;   /* 잠긴 주 단추를 Enter 가 우회하지 않는다 */
    if(!resync())return false;
    var row=cur.row;if(busy(row))return false;
    var u=null;cur.units.forEach(function(x){if(!u&&x.matches('[data-rp-primary]'))u=x;});
    if(!u||!u.isConnected)return false;
    var to=hits(u)[0];if(!to)return false;
    run(row,to,true);return true;
  }
  /* 판 안 누름은 복제본을 보내지 않는다(언제나 막는다) — 행의 원래 단추를 누른다. 행이 다시 그려졌으면 새 행에서, 없어졌으면
     판을 닫는다(낡은 복제 폼이 유예 없이 나가는 길을 막는다). 고를 칸이 있는 폼만 복제본이 제 값으로 보낸다 */
  function onPanelClick(e){
    var t=e.target;if(!t||!t.closest)return;
    if(t.closest('.rp-x')){close(true);return;}
    var k=t.closest('[data-rp-i]');if(!k||!cur)return;
    var hit=t.closest(HIT);if(!hit||!k.contains(hit))return;
    if(k.hasAttribute('data-rp-confirm')&&!k.classList.contains('rp-armed')){e.preventDefault();arm(k,hit);return;}
    var idx=+k.getAttribute('data-rp-i'),pri=k.matches('[data-rp-primary]'),inputs=hasInputs(k);
    if(late&&!cur.row.isConnected&&!refind(cur.row)&&hit.matches('a'))return;      /* 행이 사라졌다 — 「이슈 열기」는 링크 그대로 간다 */
    if(!inputs)e.preventDefault();
    if(!resync()){if(inputs)e.preventDefault();return;}
    var row=cur.row;
    if(pri&&busy(row)){e.preventDefault();return;}
    if(inputs)return;
    var u=units(row)[idx];if(!u)return;
    var to=hits(u)[hits(k).indexOf(hit)];if(!to)return;
    run(row,to,pri);
  }

  /* 행 누름 — 링크·단추·폼 밖. 폰 판정이면 엔진 몫이다 — 도착지(`dest`)가 있으면 그리로 가고, 없으면 시트를 연다. 길게 누르면 늘 시트 */
  document.addEventListener('click',function(e){
    if(e.defaultPrevented||e.button)return;
    var t=e.target;if(!t||!t.closest)return;
    var row=t.closest('.rp-row');if(!row||row.closest('.rp-panel'))return;
    var c=t.closest(CTL);if(c&&row.contains(c))return;
    if(sheetMode())return;
    try{if(String(getSelection())!=='')return;}catch(x){}   /* 글을 고르던 끌기는 누름이 아니다 */
    open(row);
  });
  /* 시트·판의 확인 한 번 — 엔진의 시트 누름 처리(문서 거품)보다 먼저 잡는다 */
  document.addEventListener('click',function(e){
    var t=e.target;if(!t||!t.closest)return;
    var k=t.closest('.sheet [data-sd][data-rp-confirm]');
    if(!k||k.classList.contains('rp-armed'))return;
    var hit=t.closest(HIT);if(!hit||!k.contains(hit))return;
    e.preventDefault();e.stopPropagation();arm(k,hit);
  },true);
  function letter(e){
    var k=e.key||'';
    if(k.length===1)return k.toLowerCase();
    var code=e.code||'';
    return code.indexOf('Key')===0&&code.length===4?code.charAt(3).toLowerCase():'';
  }
  /* 판이 열린 동안 포커스 자리 t 의 Enter 가 주 동작인가 — 아래 판 키의 Enter 갈래가 이것만 보고, web/decpanel.js 의 그림 판 Enter
     가로채기도 이것을 묻는다(`esqRowPanel.enterIsPrimary`, 이슈 #2403 판 3 — 따로 재면 겹창일 때 그쪽만 주 동작을 했다) */
  function enterIsPrimary(t){
    if(!isOpen()||editable(t)||modal())return false;   /* 겹창(도움말·검색 창·시트)이 떠 있으면 그 창 몫이다 */
    var body=!t||t===document.body||t===document.documentElement,inPanel=!!(t&&t.closest&&t.closest('.rp-panel'));
    if(!inPanel&&t!==cur.row&&!body)return false;   /* 판 밖 단추·링크(토스트 「되돌리기」 등)의 Enter 는 그 단추 몫 */
    if(inPanel&&t.closest(HIT+',summary'))return false;   /* 판 안 줄에 포커스가 있으면 그 줄이 받는다(누름 → onPanelClick, 접이는 펼침) */
    return true;
  }
  /* 판 키(결정 2308.1) — 판이 열린 동안 Enter 주 동작·j/k 다음·앞 행·Esc 닫기. 받는 것은 포커스가 판 안이거나, 고른 행이거나,
     아무 데도 없을(body) 때뿐이다 — 판 밖 단추·링크(토스트 「되돌리기」·「새로고침」)의 Enter 는 그 단추 몫이고, 겹창(도움말·검색
     창·시트)이 떠 있으면 Esc 까지 그 창 몫이다. 길게 눌러 오는 반복 키는 받지 않는다(주 동작 한 번) */
  document.addEventListener('keydown',function(e){
    if(e.defaultPrevented||e.isComposing||e.ctrlKey||e.metaKey||e.altKey)return;
    if(document.body.classList.contains('hk-g'))return;   /* `g` 다음 글자는 화면 이동 몫이다(body.hk-g, 이슈 #20292 가3) — j·k 를 여기서 먹지 않는다 */
    var t=e.target;if(editable(t)||modal())return;
    var body=!t||t===document.body||t===document.documentElement;
    if(isOpen()){
      var live=resync();
      if(!live&&!isOpen())return;   /* 판이 닫혔다. 열린 채 false 면 「이미 답했다」 판 — Esc 만 받는다 */
      var inPanel=!!(t&&t.closest&&t.closest('.rp-panel')),onRow=t===cur.row;
      if(!inPanel&&!onRow&&!body)return;
      if(e.repeat){if(e.key==='Enter'||/^[jk]$/.test(letter(e)))e.preventDefault();return;}
      if(late&&e.key==='Enter'&&Date.now()-lastRun<GUARD_MS){e.preventDefault();return;}      /* 두 번 친 Enter 가 방금 닫은 것을 취소하지 않게 */
      if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close(true);return;}
      if(!live&&!late)return;
      if(e.key==='Enter'){
        if(!enterIsPrimary(t))return;
        e.preventDefault();e.stopPropagation();if(Date.now()-lastRun>=GUARD_MS)primary();return;
      }
      if(e.shiftKey)return;
      var c=letter(e);
      if((c==='j'||c==='k')&&live&&shown(cur.row)){e.preventDefault();e.stopPropagation();step(c==='j'?1:-1);}
      return;
    }
    /* 링크 행(`<a class="rp-row">`, `rowpanel.row1(href=…)`)은 판이 없다 — Enter 는 브라우저·셸 키(keys.js `enter`)가 링크로 따라간다 */
    if(e.key==='Enter'&&!e.shiftKey&&t&&t.matches&&t.matches('.rp-row:not(a)')&&!sheetMode()){
      e.preventDefault();e.stopPropagation();
      if(!e.repeat&&Date.now()-lastRun>=GUARD_MS)open(t);
    }
  },true);

  /* 판단 16 — 폰 안내 줄(「…왼쪽으로 밀면 …」)은 첫 밀기 뒤 감춘다. 화면마다 기억한다(localStorage `rp-swiped:<경로>`) —
     왼쪽 밀기의 뜻이 화면마다 달라서(맡길 거리 = 나중에, 할 일 = 했다) 한 화면에서 민 것이 다른 화면 안내를 지우면 안 된다 */
  var SWKEY='rp-swiped:'+location.pathname;
  function swiped(){
    try{localStorage.setItem(SWKEY,'1');}catch(x){}
    document.documentElement.classList.add('rp-swiped');
  }
  try{if(localStorage.getItem(SWKEY))document.documentElement.classList.add('rp-swiped');}catch(x){}

  /* 폰 — 엔진의 상세 시트에 행 → 판 꼴을 알린다(길게 누르기, 도착지 없는 행은 탭도 — 이슈 #20169). 이전·다음 넘김은 같은 절·카드 안 */
  function lateSheet(box,row){
    var body=box.querySelector('.sd-body'),foot=box.querySelector('.sd-foot');
    if(!box.querySelector('[data-rp-src]')){lateClose();return;}
    if(!foot){foot=document.createElement('div');foot.className='sd-foot';foot.hidden=true;body.appendChild(foot);}
    lateOpen(box,row,box.querySelector('.sd-m'),box.querySelector('.sd-acts'),foot);
  }
  /* 폰 누름의 도착지(이슈 #20169) — 행 누름은 도착지로 바로 가고 길게 누르기가 시트를 연다. 도착지는 그냥 가는 링크(`a[href]`)뿐이다:
     ① 서버가 `data-rp-go`(rowpanel.GO)를 단 줄 — 그 줄이 링크거나 링크를 품는다(주 동작이 바꾸는 폼인 행: 했다·맡기기·이슈로 만들기 등)
     ② 아니면 주 동작 칸의 누를 것이 폼 밖 링크 하나뿐일 때 그 링크(확인 한 번 줄 `data-rp-confirm` 은 아니다)
     둘 다 없으면 null — 엔진이 시트를 연다(저장소 행 등). 폼·단추는 도착지로 내지 않는다 — 누름이 바꾸는 동작을 하면 안 된다 */
  function plainLink(el){return !!el&&el.matches('a[href]')&&!el.closest('form,[data-rp-confirm]');}
  function dest(row){
    var g=row.querySelector('.rp-acts [data-rp-go]');
    if(g){var a=g.matches('a[href]')?g:g.querySelector('a[href]');if(plainLink(a))return a;}
    var p=row.querySelector('.rp-acts [data-rp-primary]');
    if(p){var hs=hits(p);if(hs.length===1&&plainLink(hs[0]))return hs[0];}
    return null;
  }
  var S=window.esqSwipe;
  if(S&&S.detail)S.detail('body','.rp-row',{title:'.rp-t',meta:'.rp-tail',extra:'.rp-info',acts:'',menu:UNITS,
                                            primary:'[data-rp-primary]',lines:true,group:'section,.card',key:'data-key',
                                            full:'[data-rp-full]',open:lateSheet,close:function(){lateClose(true);},go:dest});

  /* 그 행을 연다 — 사람이 행을 누른 것과 같다(폰 판정이면 시트, 그 밖은 오른쪽 판) */
  function show(row){return sheetMode()?!!(S&&S.openRow&&S.openRow(row)):open(row);}
  window.esqRowPanel={show:show,open:function(row,keep){return open(row,keep);},close:function(){close(false);},isOpen:isOpen,
                      primary:primary,note:note,sync:lateSync,swiped:swiped,enterIsPrimary:enterIsPrimary};
})();
