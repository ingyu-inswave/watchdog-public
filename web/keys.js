
(function(){
  if(window._hk)return;window._hk=1;
  var WDB=window.WD_BASE||'';
  /* 행 모집단·글 칸 판정은 늘 실리는 키 바탕(kbdbase.js, 이슈 #2345)에 산다 — 단축키를 꺼도 Esc 복귀·거르기 칸 ↓ 가
     같은 모집단을 쓰므로 한 곳에만 둔다(ESQD-141). 이름은 그대로 지역 변수로 받아 아래 호출부 글자가 같다. */
  var K0=window._kb0;if(!K0)return;
  /* html.hkon — 키 층이 살아 있다는 표시(#2345). 키캡 번호처럼 「켬일 때만」 그리는 CSS 가 이것을 본다. 키 바탕이 없어
     키 층이 서지 않으면(위 return) 붙이지 않는다 — 붙이면 먹지 않는 키를 그린다. */
  document.documentElement.classList.add('hkon');
  var EDIT=K0.EDIT,ROWSEL=K0.ROWSEL,SELF=K0.SELF,vis=K0.vis,shown=K0.shown,linkOf=K0.linkOf,rowEntry=K0.rowEntry,
      rows=K0.rows,rowHolding=K0.rowHolding,focusRow=K0.focusRow;
  /* 방향키를 제 것으로 쓰는 화면 부품 — 있으면 ↑↓←→ 를 건드리지 않는다(코드 블롭 커서, 코드 고르기 탭, 추적 팝업) */
  var ARROW_OWN='.code > .l, .pktab, .tracepop, dialog[open]';
  var pend=0,timer=null;
  /* 키 글자 읽기(ch)는 키 바탕에 산다 — 단축키를 꺼도 Ctrl+K(palette.js)가 같은 규칙으로 읽는다(#2345 판단 28) */
  var ch=K0.ch;
  function inEdit(e){return K0.isEdit(e.target);}
  function cur(rs){
    var a=document.activeElement;
    for(var i=0;i<rs.length;i++)if(rs[i].row.contains(a))return i;
    return -1;
  }
  function firstVisible(rs){
    for(var i=0;i<rs.length;i++)if(rs[i].row.getBoundingClientRect().bottom>0)return i;
    return rs.length?0:-1;
  }
  /* 2단 화면(작업 흐름, 이슈 #1082)의 자리 — 목록(data-pane=list)과 상세 패널(data-pane=detail) */
  function paneOf(el){return el&&el.closest?el.closest('[data-pane]'):null;}
  /* 고른 행(.sel) — 작업 흐름(flow.js)은 들어올 때 첫 행의 패널을 이미 띄우지만 포커스는 본문에 둔다. 그 행을 지금
     자리로 보지 않으면 첫 ↓ 가 「첫 행에 포커스」로 헛돈다(이슈 #1179 실측: ↓ 한 번 뒤에도 패널이 첫 행 것). */
  function selIdx(rs){
    for(var i=0;i<rs.length;i++)if(rs[i].row.classList.contains('sel')){
      /* 휠로 고른 행을 화면 밖에 두었으면 종전대로 화면 안 첫 행에서 — 맨 위로 튀지 않게(리뷰 Minor) */
      var b=rs[i].row.getBoundingClientRect();
      return b.bottom>0&&b.top<window.innerHeight?i:-1;
    }
    return -1;
  }
  function move(d){
    var rs=rows();if(!rs.length)return;
    var i=cur(rs),held=i>=0;
    if(!held){i=selIdx(rs);if(i<0){focusRow(rs,firstVisible(rs));return;}}
    /* 2단 화면에서 j/k ↑↓ 는 제 자리 안에서만 걷는다 — 목록 끝에서 패널로, 패널 머리에서 목록으로 새지 않는다(← → 가 그 길).
       고른 행에서 출발했는데 더 갈 데가 없으면 그 행에 포커스만 준다. */
    var pn=paneOf(rs[i].row),j=i+d;
    if(j<0||j>=rs.length||(pn&&paneOf(rs[j].row)!==pn)){if(!held)focusRow(rs,i);return;}
    focusRow(rs,j);
  }
  /* → 를 누른 목록 항목이 바라는 패널 열쇠 — 행이면 제 data-key, 접이 손잡이 같은 항목이면 고른 행(.sel)의 것 */
  /* 패널이 있는 목록 행인가(flow.js rowOf 와 같은 열쇠 꼴) — 접이 손잡이(fold-…)는 j/k 가 걷지만 패널도 .sel 도 없다 */
  function panelRow(r){return /^(issue|bg)-/.test(r.getAttribute&&r.getAttribute('data-key')||'');}
  function wantPanel(it){
    var k=it.getAttribute('data-key')||'';
    if(panelRow(it))return k;
    var s=document.querySelector('[data-pane=list] .sel[data-key]');
    return s?s.getAttribute('data-key'):'';
  }
  /* 패널 뿌리의 열쇠(flow.js·flow_view 가 data-panel 에 싣는다) — 숫자면 이슈 행 열쇠 꼴로 */
  function panelKey(other){
    var p=other.querySelector('[data-panel]'),v=p?p.getAttribute('data-panel'):null;
    return v===null?null:(/^\d+$/.test(v)?'issue-'+v:v);
  }
  /* ← → 2단 규칙(이슈 #1082, 계획서 #1055 §3.4) — 목록 항목의 → 는 패널(결정 행이 있으면 첫 결정 행, 없으면 첫 항목),
     패널 안 ← 는 목록의 고른 행(.sel, 없으면 첫 행). 패널이 숨은 폭(1180px 미만)에서는 아무것도 안 한다. */
  function across(rs,i,k,tries){
    var pn=paneOf(rs[i].row),side=pn&&pn.getAttribute('data-pane');
    if(!(side==='list'&&k==='ArrowRight')&&!(side==='detail'&&k==='ArrowLeft'))return false;
    var other=document.querySelector(side==='list'?'[data-pane=detail]':'[data-pane=list]');
    if(!other||!shown(other))return false;
    /* ↓ 직후 → — 패널이 아직 앞 행의 것이면 들어가지 않고 그 행의 패널이 설 때까지(1.5초) 기다린다. 기다리는 사이 포커스가
       옮겨 가면 그만둔다 */
    var wk=side==='list'?wantPanel(rs[i].row):'';
    if(wk&&panelKey(other)!==wk){
      var el=document.activeElement,n=(tries||0)+1;
      if(n<=30)setTimeout(function(){
        if(document.activeElement!==el)return;
        var r2=rows(),j=cur(r2);
        if(j>=0)across(r2,j,k,n);
      },50);
      return true;
    }
    var want=side==='list'?other.querySelector('.drow'):other.querySelector('.sel');
    /* 결정 행이 없는 패널(이슈 화면 — 공유 결정 판, 이슈 #2344 판 4)은 web/flow.js 가 판으로 들인다 */
    if(side==='list'&&!want&&window._wfFocusDecision&&window._wfFocusDecision())return true;
    var hit=-1;
    for(var q=0;q<rs.length;q++){
      if(!other.contains(rs[q].row))continue;
      if(hit<0)hit=q;
      if(want&&rs[q].row===want){hit=q;break;}
    }
    if(hit<0)return false;
    focusRow(rs,hit);return true;
  }
  function rowOf(){var rs=rows(),i=cur(rs);return i<0?null:rs[i];}
  function quickdone(){
    var r=rowOf();if(!r)return;
    var f=r.row.querySelector('form.quickdone');
    if(f&&f.requestSubmit)f.requestSubmit();
  }
  function menu(){
    var r=rowOf();if(!r)return;
    /* 행 → 판 행(이슈 #2308)의 동작은 숨은 묶음 안이다 — `.` 는 숨은 ⋯ 를 열지 않고 판을 연다(판이 없는 화면이면 아무것도) */
    if(r.row.matches('.rp-row:not(a)')){if(window.esqRowPanel)window.esqRowPanel.open(r.row);return;}
    var d=r.row.querySelector('details.rowmenu');if(!d)return;
    d.open=true;
    var b=d.querySelector('.rmenu button:not([disabled]), .rmenu a[href]');
    if(b)b.focus();
  }
  function slow(b){return b.name==='opt'||!!(b.form&&b.form.getAttribute('data-src')==='rec');}
  function answerRow(sel){
    /* 결정 행(이슈 #404 R14)은 .quickdone 처럼 폼이 하나가 아니라 선택지
       수만큼 + 기본값 + 되돌림이 각각 딴 폼이다 — 눌린 키에 맞는 셀렉터로
       그 폼의 버튼만 골라 submitForm 에 넘긴다(가드·confirm 우회 금지는
       그 함수와 같은 이유, 스펙 3g). */
    var r=rowOf();if(!r)return;
    /* 보이는 버튼만(이슈 #1077 숫자 키 가드) — 행 안의 접힌 단계 패널(/sessions)에 든 결정 버튼도
       선택자에 걸린다. 첫 일치를 그냥 누르면 사람이 보지 않은 결정에 답이 간다. */
    var bs=r.row.querySelectorAll(sel);
    /* 숫자 키 답(선택지 단추 name=opt)은 바로 보내지 않는다(#2345 판단 32) — 10초 유예에 넘기고, 보내기는 유예가 끝나거나 Enter 일 때
       유예 쪽이 한다. d(form.def 「제안대로 답」)도 글 권장만 있는 결정(data-src=rec)이면 같은 10초다 — 세션이 기다리라고 한 결정이
       키 하나로 바로 나가지 않게(#20056 판단 33). 기본값이 있는 결정의 d 와 u(form.rev 되돌림)는 바로 보낸다.
       고른 단추가 있으면 true — 숫자 답 사용 날(#2346 used('num'))은 고른 때 센다. */
    for(var i=0;i<bs.length;i++)if(shown(bs[i])){if(slow(bs[i]))grace(bs[i]);else submitForm(bs[i]);return true;}
  }
  /* ↑↓←→(이슈 #1077) — 처리했으면 true, 아니면 false 를 돌려 브라우저 기본(스크롤)에 맡긴다.
     포커스가 본문이나 항목·탭 줄 안일 때만 걷는다. 메뉴가 열렸거나 방향키를 제 것으로 쓰는 부품이
     있는 화면에선 손대지 않는다. */
  function gridOf(el){var g=el&&el.parentElement;return g&&g.classList&&g.classList.contains('tilegrid')?g:null;}
  /* ← → 보기 전환(이슈 #1179) — 화면을 가르는 보기 칩 줄([data-tabs]: 차례별·상태별, 간트·진단 …)의 켜진 칩 앞·뒤 주소로
     바로 간다. 끝에서 감지 않는다(돌아 나가면 어느 쪽 끝인지 잃는다). 필터 칩은 data-tabs 를 안 단다. */
  /* 가로로 굴릴 수 있는 상자(간트 .gwrap, DB 결과 그리드, 관전 diff) 안에서는 ← → 가 브라우저 몫이다 — 가로채면
     옆을 보려던 키가 화면을 떠나고 /db 는 POST 질의 결과까지 잃는다(리뷰 I1). 본문 포커스면 마지막으로 누른 자리에서 잰다. */
  var lastPtr=null;
  document.addEventListener('pointerdown',function(e){lastPtr=e.target;},true);
  function inHScroll(){
    var a=document.activeElement,x=a&&a!==document.body&&a!==document.documentElement?a:lastPtr;
    for(;x&&x.nodeType===1&&x!==document.body;x=x.parentElement){
      var o=getComputedStyle(x).overflowX;
      if((o==='auto'||o==='scroll')&&x.scrollWidth>x.clientWidth+1)return true;
    }
    return false;
  }
  function viewTab(k){
    if(inHScroll())return false;
    var bs=document.querySelectorAll('[data-tabs]'),bar=null;
    for(var i=0;i<bs.length&&!bar;i++)if(shown(bs[i]))bar=bs[i];
    if(!bar)return false;
    var cs=Array.prototype.filter.call(bar.querySelectorAll('a.chip[href]'),shown),on=-1;
    for(var j=0;j<cs.length;j++)if(cs[j].classList.contains('on'))on=j;
    if(on<0)return false;
    var n=cs[on+(k==='ArrowRight'?1:-1)];
    if(!n)return false;   /* 끝 칩 — 키를 먹지 않고 브라우저에 흘린다 */
    go(n.getAttribute('href'));return true;
  }
  function arrow(k){
    if(document.querySelector('details.rowmenu[open]')||document.querySelector(ARROW_OWN))return false;
    var a=document.activeElement,body=!a||a===document.body||a===document.documentElement;
    var tab=a&&a.closest&&a.closest('.chips .chip');
    if(tab){
      if(k!=='ArrowLeft'&&k!=='ArrowRight')return false;
      var cs=Array.prototype.filter.call(tab.parentElement.querySelectorAll('.chip'),shown),
          j=cs.indexOf(tab)+(k==='ArrowRight'?1:-1);
      if(j>=0&&j<cs.length)cs[j].focus();
      return true;
    }
    var side=k==='ArrowLeft'||k==='ArrowRight';
    var rs=rows();if(!rs.length)return body&&side&&viewTab(k);
    var i=cur(rs);
    if(!body&&i<0)return false;
    if(i<0){
      /* 고른 행이 있으면(작업 흐름) ↑↓ 는 그 행에서 출발한다 — move() 의 selIdx 와 같다 */
      if(!side&&selIdx(rs)>=0){move(k==='ArrowDown'?1:-1);return true;}
      /* 본문 포커스에서는 화면 안에 이미 보이는 항목이 있을 때만 가로챈다 — 긴 본문 아래쪽에만 행이 있는
         화면(이슈 상세의 첨부 등)에서 ↓ 가 그리로 점프해 본문을 못 읽게 되지 않게(리뷰 I5) */
      var f=firstVisible(rs),inView=f>=0&&rs[f].row.getBoundingClientRect().top<window.innerHeight;
      /* ← → 는 격자 화면이면 첫 타일로, 아니면 보기 전환 */
      if(side)return inView&&gridOf(rs[f].row)?(focusRow(rs,f),true):viewTab(k);
      if(!inView)return false;
      focusRow(rs,f);return true;
    }
    var it=rs[i].row,g=gridOf(it);
    if(side){
      if(paneOf(it))return across(rs,i,k);
      if(!g)return false;   /* 보기 전환은 본문 포커스만(계획 #1139 「키보드」 1) — 목록 행에서는 종전대로 흘린다 */
      focusRow(rs,i+(k==='ArrowRight'?1:-1));return true;
    }
    var d=k==='ArrowDown'?1:-1;
    if(g){
      /* 격자 안 위아래는 화면 좌표로 고른다(#1078 리뷰 I2) — 줄을 다 쓰는 펼친 타일과 dense 채움이 있으면 문서 순서 ± 열 수가
         화면 배치와 어긋난다. 바로 아랫(윗)줄 가운데 가로 중심이 가장 가까운 타일로 간다. 덜 찬 마지막 줄도 이 규칙으로 닿는다. */
      var kids=Array.prototype.filter.call(g.children,shown),me=it.getBoundingClientRect(),cx=(me.left+me.right)/2,
          line=null,best=null,bd=0;
      kids.forEach(function(k){
        if(k===it)return;
        var b=k.getBoundingClientRect();
        if(d>0?b.top<me.bottom-1:b.bottom>me.top+1)return;
        var y=d>0?b.top:b.bottom;
        if(line===null||(d>0?y<line-1:y>line+1)){line=y;best=null;}
        if(Math.abs(y-line)>1)return;
        var dist=Math.abs((b.left+b.right)/2-cx);
        if(!best||dist<bd){best=k;bd=dist;}
      });
      if(best){
        for(var q=0;q<rs.length;q++)if(rs[q].row===best){focusRow(rs,q);return true;}
      }
      /* 격자 밖으로 — 격자의 첫(위) 또는 끝(아래) 항목 다음 칸 */
      var edge=d>0?kids[kids.length-1]:kids[0];
      for(var e2=0;e2<rs.length;e2++)if(rs[e2].row===edge){focusRow(rs,e2+d);return true;}
      return true;
    }
    move(d);return true;
  }
  /* Enter — 스스로 포커스를 받는 항목에서만(링크·버튼은 브라우저가 이미 연다) */
  function enter(){
    var a=document.activeElement;
    if(!a||!a.matches||!a.matches(SELF))return false;
    /* 타일은 주 동작을 data-nav-main 으로만 받는다 — 첫 링크로 떨어지면 계정 타일의 Enter 가 「전환」(hard op 확인)을 연다(#1078 리뷰 I3) */
    var m=a.querySelector('[data-nav-main]')||(a.matches('.tilegrid > *')?null:linkOf(a));
    if(!m)return false;
    m.click();return true;
  }
  /* Space — 항목 안 접이(행 메뉴 말고) 열고 닫기. 포커스가 버튼·summary 면 그쪽 기본 동작이 이긴다.
     보이는 접이만 — 행 → 판 부품의 숨은 덩이(`.rp-info` 안 결정 판의 「글 덧붙이기」 접이 등, 시트·판이 복제해 쓰는 원본)를
     열면 화면에는 아무 일도 없는데 Space 가 삼켜지고, 열린 채 남아 흐름 30초 갱신(flow.js busy)까지 멈춘다(이슈 #2344 판 4 리뷰) */
  function firstShown(row,sel){
    var ds=row.querySelectorAll(sel);
    for(var i=0;i<ds.length;i++)if(ds[i].getClientRects().length)return ds[i];
    return null;
  }
  function spaceTarget(){
    var a=document.activeElement;
    if(!a||(a.closest&&a.closest('button,summary,select')))return null;
    var r=rowOf();
    /* 항목이 Space 몫을 따로 고르면(data-nav-space — 배치 타일은 Enter 와 Space 가 같은 접이(타일 펼침)다) 그것 */
    if(!r)return null;
    var sp=firstShown(r.row,'details[data-nav-space]');
    if(sp)return sp;
    /* 그 접이가 없는 타일에서 Space 는 아무것도 안 연다 — 타일 안 다른 접이로 떨어지지 않게 */
    return r.row.matches('.tilegrid > *')?null:firstShown(r.row,'details:not(.rowmenu)');
  }
  function space(){
    var d=spaceTarget();if(!d)return false;
    d.open=!d.open;return true;
  }
  /* [ ] — 하위 탭(위 칩 줄) 이전·다음. 끝에서 멈춘다. */
  function subtab(d){
    /* 코드 화면에서 [ ] 는 blame diff 넓히기(annot.js)다 — 넓힐 게 없어 그쪽이 흘린 키로 화면을 떠나지 않는다(리뷰 I2) */
    if(document.querySelector('.code > .l'))return;
    var cs=Array.prototype.filter.call(document.querySelectorAll('.top + .chips .chip'),shown);
    if(!cs.length)return;
    var i=-1;for(var j=0;j<cs.length;j++)if(cs[j].classList.contains('on'))i=j;
    var n=cs[i+d];if(n&&n.href)go(n.getAttribute('href'));
  }
  /* Esc — 펼친 편집을 닫고, 항목 안 다른 곳에 있던 포커스를 항목(대표 링크)으로 돌린다 */
  function escape(){
    if(document.querySelector('details.rowmenu[open]'))return false;   /* 메뉴는 rowmenu.js 가 닫는다 */
    var t=document.querySelector('input.edittog:checked');
    if(t){t.checked=false;t.dispatchEvent(new Event('change',{bubbles:true}));
      var lb=t.parentElement&&t.parentElement.querySelector('.pane.view label[for^="edittog"]');
      if(lb){if(!lb.hasAttribute('tabindex'))lb.setAttribute('tabindex','-1');lb.focus({preventScroll:true});}
      return true;}
    if(zenOn()){zen(false);return true;}
    var r=rowOf();
    /* 2단 화면의 패널 안이면 목록의 고른 행으로 돌아간다(§3.4 Esc — 패널을 닫고 목록 포커스로, 이슈 #1082) */
    var dp=paneOf(document.activeElement);
    if(dp&&dp.getAttribute('data-pane')==='detail'){
      var back=document.querySelector('[data-pane=list] .sel');
      if(back){if(!back.hasAttribute('tabindex'))back.setAttribute('tabindex','-1');back.focus({preventScroll:true});return true;}
    }
    /* 스스로 포커스를 받는 항목(타일)의 펼친 접이(펼친 배치 타일과 그 안 편집, #1078)도 편집이다 — 닫고 항목으로 */
    if(r&&r.row.matches(SELF)){
      var od=r.row.querySelectorAll('details[open]:not(.rowmenu)');
      if(od.length){Array.prototype.forEach.call(od,function(d){d.open=false;});r.link.focus({preventScroll:true});return true;}
    }
    if(r&&document.activeElement!==r.link){r.link.focus({preventScroll:true});return true;}
    return false;
  }
  /* b — 메뉴(레일) 접기·펴기(이슈 #1179). 손잡이(.dfold)와 같은 토글이라 접힘은 기억된다(navfold.js). 손잡이가 안 보이는
     폭(1180px 미만 — 레일이 없다)에서는 아무 일 없음. 코드 화면의 b 는 줄 blame 띠다(annot.js) — 거기서는 손대지 않는다. */
  function navFold(){
    if(document.querySelector('.code > .l'))return false;
    var b=document.querySelector('.dfold');
    if(!b||!shown(b)||!window._navfold)return false;
    window._navfold.toggle();return true;
  }
  /* z — 집중 보기(이슈 #1179). 메뉴를 접고 머리 줄·하위 탭을 숨기고 본문 폭 상한을 푼다(모양은 shell.css html.zen).
     기억하지 않는다 — 새로 열면 풀린다. 풀 때 메뉴 접힘은 저장된 값으로 되돌린다(그사이 b 로 바꿨으면 그 값). */
  function zen(on){
    var h=document.documentElement;
    if(on){h.classList.add('zen','navfold');}
    else{
      h.classList.remove('zen');
      var keep=false;try{keep=localStorage.getItem('wd.navfold')==='1';}catch(e){}
      if(!keep)h.classList.remove('navfold');
    }
    if(window._navfold)window._navfold.label();
  }
  function zenOn(){return document.documentElement.classList.contains('zen');}
  /* s — 데스크톱 상태 표시줄 펼침(#20109). 표시줄은 셸 문서의 것이라 맨 위 창에서 찾는다(칸 안 패널에서도 같은 창이다). 셸이 없는 폰과
     브라우저 탭에서는 null 이고 키를 막지 않는다. */
  function shellBar(){try{return window.top.wdDesk.bar||null;}catch(e){return null;}}
  /* m — 상단 바 마킹 토글을 누른다(#1132). 토글이 없으면 아무 일 없음. */
  function toggleMark(){var t=document.querySelector('.topmark');if(t)t.click();}
  /* p — 머리의 「화면 보내기」를 누른다(#20110, `wdScreenSend.press`). 단추가 없는 화면, `p` 가 제 것인 화면(`data-nokey` — 관전의 변경 스트림),
     창이 밑에 깔릴 층이 떠 있는 동안은 흘린다. */
  function sendScreen(){
    return !!(document.querySelector('.topsend:not([data-nokey])')&&window.wdScreenSend&&window.wdScreenSend.press());
  }
  /* ? — 「이 화면 단축키」 겹침(이슈 #1077 → #2345 판단 17·18). 키 표 하나(window._WDKEYS — keytable.py 가 키 자산 앞에
     싣는다)에서 그린다 — /keys 고정 키와 같은 표다. 거르기 칸이 비면 이 화면에서 되는 줄만(when — 옛 손 목록의 DOM 질의를
     옮긴 것), 치면 다른 화면 줄도 「 · 자리」를 달고 나온다. 코드 화면·검색 창 키는 접이 둘. 「새」·「바뀜」은 싣지 않는다
     (판단 44 — 겹침은 지금 동작만). 클래스 keyhelp 는 라이브 하네스 셋이 찾는다. */
  var help=null,helpBack=null,helpSkip=false;
  /* 글쇠가 아닌 이름 — 상자 없이 흐린 글(keytable.SPECIAL 과 같은 셋, tests/test_keys.py 가 대조한다) */
  var SPECIAL=['–','글자','클릭'];
  function kt(){return window._WDKEYS||{groups:[],rows:[],folds:[]};}
  /* 툴팁 끝 키·익히기 알림·팔레트 꼬리가 읽는 단추 ↔ 키(#2345 판단 14·45). 화면이 단 data-kbd 가 먼저, 없으면 키 표 acts
     (선택자, 키, 덧글)의 첫 맞는 줄 — 키 안 {hk} 는 요소의 data-hk, {value} 는 value. 덧글은 키 대신 붙는 글(「현 상태 유지」의
     「숫자 키 없음」). 누르는 순간 DOM 을 읽으므로 조각을 갈아 끼운 뒤에도 맞는다. 맞는 것이 없으면 null. */
  function keyFor(el){
    if(!el||el.nodeType!==1)return null;
    var k=el.getAttribute('data-kbd');
    if(k)return {key:k,note:''};
    var acts=kt().acts||[];
    for(var i=0;i<acts.length;i++){
      var m=false;try{m=el.matches(acts[i][0]);}catch(_){}   /* :has() 를 못 읽는 엔진은 그 줄을 건너뛴다 */
      if(!m)continue;
      return {key:acts[i][1].replace('{hk}',el.getAttribute('data-hk')||'').replace('{value}',el.getAttribute('value')||''),
              note:acts[i][2]||''};
    }
    return null;
  }
  /* 키가 있는 단추의 이름 — 툴팁은 data-tip 먼저(그 툴팁의 글), 익히기 알림(short)은 aria-label 먼저(「다음엔 키로 m 화면 마킹」).
     둘 다 없으면(레일 칸) 보이는 글(아이콘 리거처·글쇠 빼고). 끝에 그 키를 괄호로 이미 적은 글(「… (m)」)은 괄호를 뗀다 —
     글쇠 상자가 같은 것을 적는다. */
  function keyName(el,short){
    var a=el.getAttribute('aria-label')||'',t=el.getAttribute('data-tip')||'';
    var n=short?(a||t):(t||a);
    if(!n){
      var c=el.cloneNode(true);
      /* 개수(메뉴 숫자 .mcnt — web/menucnt.js, .badge)도 뺀다 — 안 빼면 「결정 12 g u」처럼 개수가 이름에 섞인다 */
      Array.prototype.forEach.call(c.querySelectorAll('.msr,kbd,.mcnt,.badge'),function(x){x.remove();});
      n=c.textContent||'';
    }
    n=n.replace(/\s+/g,' ').trim();
    var k=keyFor(el),tail=k&&k.key?' ('+k.key+')':'';
    if(tail&&n.length>tail.length&&n.slice(-tail.length)===tail)n=n.slice(0,-tail.length);
    return n;
  }
  /* 키 표 when 한 칸 — "" 늘 · "rows" 행 모집단 · "dfold" 메뉴 손잡이가 보이고 코드 화면이 아님 · "bar" 셸의 상태 표시줄이 있음 ·
     그 밖은 CSS 선택자 */
  function whenOk(w){
    if(!w)return true;
    if(w==='rows')return rows().length>0;
    if(w==='bar')return !!shellBar();
    try{
      if(w==='dfold'){var fb=document.querySelector('.dfold');return !!(fb&&shown(fb)&&!document.querySelector('.code > .l'));}
      return !!document.querySelector(w);
    }catch(x){return false;}
  }
  /* 겹침에 설 묶음 [{g, rows:[{k, or, d}], fold?}] — 묶음 차례는 표의 groups, 접이는 그 뒤. 거르기는 글쇠·하는 일·묶음 이름에
     든 글자(소문자 비교). 접이는 화면과 무관하게 서고(시안 — 이슈 화면에도 「코드 화면에서만」) 거르기에 걸린 줄만 남는다. */
  function helpGroups(q){
    var t=kt(),ql=String(q||'').toLowerCase(),by={},out=[];
    function hit(r,g){return (r.k.join(' ')+' '+(r.or||[]).join(' ')+' '+r.d+' '+g).toLowerCase().indexOf(ql)>=0;}
    function one(r,ok){return {k:r.k,or:r.or||[],d:r.d+(!ok&&r.at?' · '+r.at:'')};}
    t.rows.forEach(function(r){
      var ok=whenOk(r.w);
      if(ql?!hit(r,r.g):!ok)return;
      (by[r.g]=by[r.g]||[]).push(one(r,ok));
    });
    t.groups.forEach(function(g){if(by[g])out.push({g:g,rows:by[g]});});
    t.folds.forEach(function(f){
      var rs=f.rows.filter(function(r){return !ql||hit(r,f.t);}).map(function(r){return one(r,true);});
      if(rs.length)out.push({g:f.t,rows:rs,fold:true});
    });
    return out;
  }
  function esc2(t){return String(t).replace(/[&<>]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;'}[c];});}
  function keyHtml(ks,alt){
    function one(k){return SPECIAL.indexOf(k)>=0?'<span class="or">'+esc2(k)+'</span>':kb(k);}
    var h=ks.map(one).join('');
    if(alt&&alt.length)h+='<span class="or">또는</span>'+alt.map(one).join('');
    return h;
  }
  function helpBody(q){
    var gs=helpGroups(q),h='';
    gs.forEach(function(x){
      var rs=x.rows.map(function(r){return '<p><span>'+keyHtml(r.k,r.or)+'</span><span>'+esc2(r.d)+'</span></p>';}).join('');
      if(x.fold)h+='<details'+(q?' open':'')+'><summary><span class="msr" aria-hidden="true">expand_more</span>'+esc2(x.g)+' — '+x.rows.length+'개</summary>'+rs+'</details>';
      else h+='<section><h3>'+esc2(x.g)+'</h3>'+rs+'</section>';
    });
    if(h)return '<div>'+h+'</div>';
    return '<p>「'+esc2(q)+'」 에 맞는 키가 없다 — <a href="'+WDB+'/keys">전체 목록에서 찾기</a></p>';
  }
  function helpInput(){return help&&help.querySelector('header input');}
  function helpPaint(){var i=helpInput(),b=help&&help.querySelector(':scope>div');if(b)b.innerHTML=helpBody(i?i.value.trim():'');}
  function showHelp(){
    if(help&&help.open){help.close();return;}
    if(!help){
      help=document.createElement('dialog');help.className='keyhelp';help.setAttribute('aria-label','이 화면 단축키');
      /* Esc 한 번은 거르기 지우기, 두 번째는 닫고 연 자리로(판단 17). ? 는 거르기 칸 밖에서만 닫는다(칸 안이면 글자다 — 시안 그대로) */
      help.addEventListener('keydown',function(e){
        if(e.isComposing||e.ctrlKey||e.metaKey||e.altKey)return;
        var i=helpInput();
        if(e.key==='Escape'){
          e.preventDefault();
          if(i&&i.value){i.value='';helpPaint();i.focus();helpSkip=true;setTimeout(function(){helpSkip=false;},0);}
          else help.close();
          return;
        }
        if(!K0.isEdit(e.target)&&ch(e)==='?'){e.preventDefault();help.close();}
      });
      /* 브라우저가 Esc 를 닫기 요청으로도 보내면 — 방금 거르기를 지운 Esc 거나 거르기 값이 남았으면 닫지 않는다 */
      help.addEventListener('cancel',function(e){
        var i=helpInput();
        if(helpSkip||(i&&i.value)){e.preventDefault();if(i&&i.value){i.value='';helpPaint();}}
      });
      help.addEventListener('input',function(e){if(e.target===helpInput())helpPaint();});
      help.addEventListener('click',function(e){if(e.target.closest&&e.target.closest('.hkclose'))help.close();});
      help.addEventListener('close',function(){
        var b=helpBack;helpBack=null;
        if(b&&b.focus&&document.contains(b))b.focus({preventScroll:true});
      });
      document.body.appendChild(help);
    }
    help.innerHTML='<header><h2>이 화면 단축키</h2><label><span class="msr" aria-hidden="true">filter_list</span>'+
      '<input type="search" placeholder="키나 하는 일로 거른다" aria-label="단축키 거르기" autocomplete="off"></label>'+
      '<button type="button" class="hkclose tipdown" aria-label="닫기" data-tip="닫기"><span class="msr" aria-hidden="true">close</span></button></header>'+
      '<div>'+helpBody('')+'</div>'+
      '<footer><span>이 화면에서 되는 키만 — 다른 화면의 키는 거르기 칸에 쳐서 찾는다</span>'+
      '<a href="'+WDB+'/keys">전체 목록과 글자 바꾸기 — 단축키 화면</a></footer>';
    helpBack=document.activeElement;
    help.showModal();
    var i=helpInput();if(i)i.focus();
  }
  /* 레일 바닥 「이 화면 단축키 ?」(data-wd-help, 판단 20) — 누르면 겹침. 새 탭으로 여는 누름(Ctrl·Shift·가운데)은 링크대로
     /keys 로 간다. 이 스크립트가 없으면(단축키 끔 — 그때 줄은 「단축키 꺼짐 — 켜기」) 그냥 링크다. */
  document.addEventListener('click',function(e){
    if(e.defaultPrevented||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
    var a=e.target&&e.target.closest&&e.target.closest('[data-wd-help]');
    if(!a)return;
    e.preventDefault();showHelp();
  });
  function focusTitle(){
    var ts=document.querySelectorAll('input[name=title]');
    for(var i=0;i<ts.length;i++){
      var d=ts[i].closest('details');if(d)d.open=true;
      if(vis(ts[i])){ts[i].focus();return true;}
    }
    return false;
  }
  /* n·검색 창 「새 이슈」(#2344 판 3, r1 점검 문항 27) — 이슈 화면이면 새 이슈 판(newissue.js 의 WdNewIssue)을 열고, 없으면 지금
     보이는 빠른등록 칸(지금 화면의 할 일 입력)으로, 그것도 없으면 /issues#new(차례별 위에 판이 선다)로 간다 */
  function newIssue(){
    if(window.WdNewIssue){window.WdNewIssue.open();return;}
    if(!focusTitle())go(WDB+'/issues#new');
  }
  /* /code 레일의 트리 필터로(#717 눈 게이트 2). 레일이 안 보이는 폭·화면에선
     false — 대체 화면이 없다(트리 필터는 그 레일 안에서만 뜻이 있다). */
  function focusTree(){
    var t=document.querySelector('.coderail .treefind');
    if(!vis(t))return false;
    t.focus();t.select();return true;
  }
  /* f — 이 화면의 거르기 칸(#2345 판단 21·22). 거르기 칸 표식([data-wd-filter] — 이슈 화면·/keys) → 코드 블롭의 「파일 안
     찾기」(#codef, #717 눈 게이트 4차) → 코드 첫 화면 찾기 칸([data-wd-find], #1374) 차례로 처음 보이는 칸. 없으면 아무 일 없음.
     키 없는 거르기 칸([data-wd-nokey] — 대화 목록 부품, #20007 판 3)은 건너뛴다. */
  function focusFind(){
    var qs=[document.querySelectorAll('[data-wd-filter]:not([data-wd-nokey])'),[document.getElementById('codef')],document.querySelectorAll('[data-wd-find]')];
    for(var i=0;i<qs.length;i++)for(var j=0;j<qs[i].length;j++){
      var t=qs[i][j];
      if(vis(t)){t.focus();if(t.select)t.select();return true;}
    }
    return false;
  }
  /* r — 이 화면에 지금 보이는 글 칸으로(#2345 판단 24). 대상은 표식(data-wd-compose)을 단 칸 셋뿐이다 — 작업 흐름 상세 칸
     「댓글·결정」, 이슈 상세 「댓글·결정 기록」, 대화 면 「세션에 보낼 글」. 잠긴 칸(disabled)은 건너뛴다. 들어오기 전 자리는
     키 바탕(kbdbase.js)이 기억해 Esc 가 그리로 돌린다. 보이는 칸이 없으면 상태 줄 — 상세 칸이 안 보이는 목록 화면이면
     이슈를 열면 칸이 있다고 잇는다(판단 40). 거르기가 고른 행을 빼 상세 칸에 글 칸이 없을 때도 이 줄이다(판단 36). */
  function compose(){
    var cs=document.querySelectorAll('[data-wd-compose]');
    for(var i=0;i<cs.length;i++)if(!cs[i].disabled&&shown(cs[i])){cs[i].focus();return true;}
    status(rText(!!document.querySelector('[data-pane=list]')&&!shown(document.querySelector('[data-pane=detail]'))));
    return false;
  }
  /* /code 코멘트 바구니에 담기(이슈 #746 판 2 Task 9) — `window._codeTray` 는 TRAY_JS 가
     도는 화면(chrome=1)이면 폭과 무관하게 항상 있다(`_rail` 은 뷰포트를 모른다 — 숨김은
     CSS `#codetray{display:none}` 뿐이다, 판정 P9). 레일이 안 보이는 좁은 폭에서 눌러도
     안 보이는 바구니에 안 쌓인다 — tray.js 의 add() 자신이 `host.getClientRects().length`
     로 보이는지 재서 막는다(fix round 1, M5 — `offsetParent` 는 position:fixed 라 늘
     null). 여기서는 전역이 아예 없는 화면(TRAY_JS 자체를 안 실은 chrome=0 등)만 막는다. */
  function codeTrayAdd(){if(window._codeTray)window._codeTray.add();}
  /* 찾기 칸 — 이름이 q 인 칸, 또는 이름은 따로 두고 `data-wd-find` 를 단 칸(/code 랜딩 `name=ref`, 이슈 #1374 결정 58). */
  function focusSearch(){
    var qs=document.querySelectorAll('input[name=q],input[data-wd-find]');
    for(var i=0;i<qs.length;i++)if(vis(qs[i])){qs[i].focus();qs[i].select();return true;}
    return false;
  }
  function edit(){
    var t=document.querySelector('input.edittog');if(!t)return;
    t.checked=true;
    var pane=t.parentElement&&t.parentElement.querySelector('.pane.edit');
    var f=pane&&(pane.querySelector('textarea')||pane.querySelector('input[type=text]'));
    if(f)f.focus();
  }
  /* g 다음 글자(c — ch() 가 읽은 것, key — 친 글자 그대로). 갈 화면이 없으면 상태 줄로 알린다(#2345 판단 38 — 전에는
     조용히 끝나 왜 안 갔는지 몰랐다). */
  function chord(c,key){
    var a=document.querySelector('a.ditem[data-hk="'+c+'"]');
    if(!a){status(missText(key,c));return;}
    used(goKey(a));
    G.cancel();   /* 화면을 떠나면 유예 중인 답은 버린다(판단 32) — 새 탭으로 가도 같다 */
    /* 드로어 바로가기(target=_blank, 이슈 #1015)는 새 탭 — 관제소 탭을 갈아 치우지 않는다.
       keydown 은 사용자 동작이라 팝업 차단에 안 걸린다. */
    if(a.target==='_blank')window.open(a.href,'_blank','noopener');
    else location.href=a.href;
  }
  function go(u){location.href=window.__off?window.__off(u):u;}
  /* 키 사용 날(이슈 #2346) — 세는 키(`g`+간 곳·`;`·`r`·`?`·숫자 답)를 쓴 날에 한 번 POST /keys/used. 지표는 쓴 날
     수라(ux 프로필 2절) 같은 날 같은 키는 이 브라우저가 한 번만 보낸다(localStorage wd.keyuse). 서버도 같은 날 두 번째는
     버린다(keyuse.record). 보내기가 실패해도 키 동작은 그대로다 — 다만 그날 그 키는 다시 보내지 않아 하루가 빠질 수 있다
     (가벼운 기록이라 받아들인다). 같은 날 표시는 브라우저 하나에 하나라 한 브라우저를 두 사람이 쓰면 둘째 사람의 그날이 빠진다. */
  function today(){var d=new Date();return d.getFullYear()+'-'+('0'+(d.getMonth()+1)).slice(-2)+'-'+('0'+d.getDate()).slice(-2);}
  function goKey(a){
    var u;try{u=new URL(a.href,location.href);}catch(e){return '';}
    if(u.origin!==location.origin)return 'g:'+u.origin+u.pathname;   /* 드로어 바깥 바로가기(#1015) */
    var p=u.pathname;if(WDB&&(p===WDB||p.indexOf(WDB+'/')===0))p=p.slice(WDB.length)||'/';
    return 'g:'+p;
  }
  function used(k){
    if(!k)return;
    try{
      var day=today(),m=null;
      try{m=JSON.parse(localStorage.getItem('wd.keyuse')||'null');}catch(e){m=null;}
      if(!m||m.d!==day)m={d:day,k:{}};
      if(m.k[k])return;
      var t=document.querySelector('[data-token]'),f=new FormData();
      f.append('token',t?t.getAttribute('data-token'):'');f.append('key',k);
      var url=WDB+'/keys/used',ok=false;
      try{ok=navigator.sendBeacon&&navigator.sendBeacon(url,f);}catch(e){ok=false;}
      if(!ok){try{var pr=fetch(url,{method:'POST',body:f,credentials:'same-origin',keepalive:true});if(pr&&pr.catch)pr.catch(function(){});}catch(e){}}   /* 실패는 조용히 — 거부를 잡지 않으면 콘솔에 붉은 줄이 남는다 */
      m.k[k]=1;try{localStorage.setItem('wd.keyuse',JSON.stringify(m));}catch(e){}
    }catch(e){}
  }
  /* 검색 창(#1409, window._sw — 셸 번들의 searchwin.js). 창이 없는 화면(셸 밖)이면 /search 로 간다 */
  function openSearch(){if(window._sw)window._sw.open();else go(WDB+'/search');}
  /* 키 상태 줄(#2345 판단 38) — 안 먹은 키·갈 글 칸 없음을 아래 가운데 한 줄로. 몸에 하나뿐(role=status), 한 번에 하나 —
     새 글이 앞 글을 갈아 치운다. ms 기본 2400(손맛 값), 0 이면 닫을 때까지(statusOff). html 은 이 파일이 지은 글이다 —
     사람이 친 글자는 esc2 를 거쳐 넣는다. */
  var line=null,lineT=null;
  function status(html,ms){
    if(!line){line=document.createElement('div');line.className='hkline';line.setAttribute('role','status');document.body.appendChild(line);}
    line.innerHTML=html;line.hidden=false;
    if(lineT){clearTimeout(lineT);lineT=null;}
    if(ms!==0)lineT=setTimeout(statusOff,ms||2400);
  }
  function statusOff(){if(lineT){clearTimeout(lineT);lineT=null;}if(line)line.hidden=true;}
  function kb(k){return '<kbd>'+esc2(k)+'</kbd>';}
  /* 익히기 알림(#2345 판단 16·49) — 키가 있는 단추를 마우스로 누르면 왼쪽 아래 한 줄 「다음엔 키로 {글쇠} {이름}」 4000ms(손맛 값),
     같은 키는 하루 한 번(localStorage wd.hkpromo = {키: 날짜}, 오늘 것만 남긴다). 마우스 판정은 직전 pointerdown 의 pointerType —
     터치·펜·키보드(e.detail 0)로 누르면 안 뜬다. 끔은 키 스크립트의 data-promo="0"(사람 설정 hk.promo). 「그만 보기」는
     /keys/save 부분 POST(hk_promo=0) 하나(판단 49 — 저장 길을 늘리지 않는다, 토큰은 .topmark[data-token]). 누른 단추가 화면을
     떠나게 해도(레일 칸·폼 제출) 남은 시간만큼 다음 화면에서 잇는다(sessionStorage wd.hkpromo.now) — 안 그러면 가장 흔한 마우스
     누름(레일 칸)의 알림이 보이기도 전에 사라지고 그날 몫만 쓴다. 저장소 읽기·쓰기는 모두 try — 막힌 창에서도 키는 돈다. */
  var me=document.currentScript,promoOn=!(me&&me.getAttribute&&me.getAttribute('data-promo')==='0');
  var ptrKind='',pbox=null,pT=null,PROMO_MS=4000;
  /* today() 는 위 키 사용 날(#2346)의 것을 같이 쓴다 */
  function promoSeen(k){try{var m=JSON.parse(localStorage.getItem('wd.hkpromo')||'{}');return !!m&&m[k]===today();}catch(_){return false;}}
  function promoMark(k){
    try{
      var m=JSON.parse(localStorage.getItem('wd.hkpromo')||'{}')||{},t=today(),o={};
      for(var x in m)if(m[x]===t)o[x]=t;
      o[k]=t;localStorage.setItem('wd.hkpromo',JSON.stringify(o));
    }catch(_){}
  }
  function promoOff(){
    if(pT){clearTimeout(pT);pT=null;}
    if(pbox)pbox.hidden=true;
    try{sessionStorage.removeItem('wd.hkpromo.now');}catch(_){}
  }
  function promoShow(k,name,ms){
    if(!pbox){
      pbox=document.createElement('div');pbox.className='hkpromo';pbox.setAttribute('role','status');document.body.appendChild(pbox);
      pbox.addEventListener('click',function(e){if(e.target.closest&&e.target.closest('button'))promoStop();});
    }
    pbox.innerHTML='<span class="msr" aria-hidden="true">keyboard</span><span>다음엔 키로 '+k.split(' ').map(kb).join('')+' '+esc2(name)+
      '</span><button type="button">그만 보기</button>';
    pbox.hidden=false;
    if(pT)clearTimeout(pT);
    pT=setTimeout(promoOff,ms);
  }
  function promoStop(){
    promoOn=false;promoOff();
    var t=document.querySelector('.topmark[data-token]');
    var body='token='+encodeURIComponent(t?t.getAttribute('data-token'):'')+'&hk_promo=0';
    fetch(WDB+'/keys/save',{method:'POST',credentials:'same-origin',redirect:'manual',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},body:body})
      .then(function(r){if(r.ok||r.type==='opaqueredirect')status('익히기 알림 끔 — 단축키 화면에서 다시 켠다');})
      .catch(function(){});
  }
  document.addEventListener('pointerdown',function(e){ptrKind=e.pointerType||'';},true);
  document.addEventListener('click',function(e){
    if(!promoOn||!(e.detail>0)||ptrKind!=='mouse')return;
    for(var x=e.target;x&&x.nodeType===1&&x!==document.body;x=x.parentElement){
      var k=keyFor(x);
      if(!k)continue;
      if(!k.key||promoSeen(k.key))return;
      var nm=keyName(x,true);
      promoMark(k.key);
      try{sessionStorage.setItem('wd.hkpromo.now',JSON.stringify({k:k.key,n:nm,t:Date.now()}));}catch(_){}
      promoShow(k.key,nm,PROMO_MS);
      return;
    }
  },true);
  if(promoOn){
    try{
      var pn=JSON.parse(sessionStorage.getItem('wd.hkpromo.now')||'null'),left=pn?PROMO_MS-(Date.now()-pn.t):0;
      if(left>0&&document.body)promoShow(String(pn.k),String(pn.n),left);
      else if(pn)sessionStorage.removeItem('wd.hkpromo.now');
    }catch(_){}
  }
  /* 상태 줄 글 — DOM 없는 순수 함수(_keyActs.pure, tests/test_keys_layer_js.py). missText 의 key 가 한글 같은 ASCII 밖 한 글자면
     친 글자와 읽은 글자를 함께(「ㅁ(a)」 — ch() 가 물리 자리로 읽었다), ASCII 이거나 이름 있는 키(Process 등)면 읽은 글자만. */
  function missText(key,c){
    var t=key&&key.length===1&&key.charCodeAt(0)>127?key+'('+c+')':c;
    return kb('g')+' 다음 「'+esc2(t)+'」 — 이 글자에 갈 화면이 없다 · 글자 표는 '+kb('g')+' 를 누르고 잠깐 기다린다';
  }
  function rText(hasHiddenDetail){
    return kb('r')+' — 이 화면에 지금 보이는 글 칸이 없다'+(hasHiddenDetail?' · '+kb('Enter')+' 로 이슈를 열면 댓글·결정 칸이 있다':'');
  }
  /* 상태 줄 아이콘 — 이름을 마크업 그대로 적는다(icon_scan 이 이 꼴만 읽어 폰트 재생성에 넣는다, docs/icons.md) */
  var IC_WAIT='<span class="msr" aria-hidden="true">call_split</span>',IC_UNDO='<span class="msr" aria-hidden="true">undo</span>';
  /* 숫자 답 유예(#2345 판단 32) — 키로 친 답은 10초 뒤 보낸다. 상태 줄이 남은 초를 세고, Esc 는 되돌리고 Enter 는 지금 보낸다.
     사람이 한 답은 되돌림 구역에 안 서서(보낸 뒤 되돌릴 길이 없다) 키 길에만 유예를 둔다 — 마우스 「이걸로 답」은 폼 그대로 바로 간다.
     상태는 하나뿐이다: 유예 중 새 숫자는 앞 것을 갈아 치운다(두 번 보내지 않는다). 화면 떠남(pagehide)·가려짐(visibilitychange
     hidden)·g 이동은 버린다 — 보지 않는 동안 답이 가지 않게. 30초 갱신·조각 갈아 끼우기로 누른 단추가 문서에서 빠졌으면 같은
     폼(action·class)의 같은 단추(name·value)를 다시 찾아 보내고, 못 찾으면 보내지 않고 되돌렸다고 알린다(Review Focus 3).
     시계·DOM 은 env 로 받는다 — node 가 가짜 시계로 돌린다(tests/test_keys_layer_js.py). */
  var GRACE_MS=10000;
  function graceText(n,label,left){
    var h=n?esc2(n)+'번 「'+esc2(label)+'」로 답한다':'「'+esc2(label)+'」';
    return h+' — <b>'+left+'</b>초 뒤 보낸다 · '+kb('Esc')+' 되돌리기 · '+kb('Enter')+' 지금 보내기';
  }
  function graceMachine(env){
    var cur=null;
    function stop(){if(cur){env.clearInterval(cur.t);cur=null;}}
    function paint(){if(cur)env.show(cur.c.n,cur.c.label,cur.left);}
    function fire(){
      var x=cur;stop();
      var b=env.contains(x.btn)?x.btn:env.refind(x.c);
      if(b){env.done();env.submit(b);}else env.undo();
    }
    function start(btn,c){
      stop();
      cur={btn:btn,c:c,left:GRACE_MS/1000};
      cur.t=env.setInterval(function(){if(!cur)return;cur.left--;if(cur.left<=0)fire();else paint();},1000);
      paint();
    }
    function cancel(){if(!cur)return false;stop();env.undo();return true;}
    env.listen('pagehide',cancel);
    env.listen('visibilitychange',function(){if(env.hidden())cancel();});
    return {start:start,cancel:cancel,paint:paint,on:function(){return !!cur;},
            now:function(){if(!cur)return false;fire();return true;}};
  }
  /* 유예에 실을 것 — 번호(단추 value, 「제안대로 답」이면 폼의 opt), 글(선택지 카드 .ch 의 머리, 없으면 단추 글에서 앞 「n) 」 뗀 것),
     다시 찾을 열쇠(폼 action·class, 단추 name·value) */
  function graceInfo(b){
    var f=b.form,n=b.name==='opt'?b.value:'',card=b.closest('.ch');
    if(!n&&f){var o=f.querySelector('input[name=opt]');if(o)n=o.value;}
    if(!card&&n){var rw=rowHolding(b),cb=rw&&rw.querySelector('.ch button[name=opt][value="'+n+'"]');if(cb)card=cb.closest('.ch');}
    var hd=card&&card.querySelector('.head'),lb='';
    if(hd){var cl=hd.cloneNode(true);Array.prototype.forEach.call(cl.querySelectorAll('.dtag,.msr'),function(x){x.remove();});lb=cl.textContent;}
    else lb=(b.textContent||'').replace(/^\s*\d+\)\s{0,9}/,'');   /* 꼬리를 {0,9} 로 — 별표 뒤 빗금은 주석 닫기로 읽힌다(test_css_hygiene) */
    return {n:n,label:lb.replace(/\s+/g,' ').trim(),action:f?f.getAttribute('action')||'':'',cls:f?f.className:'',
            name:b.name||'',value:b.value||''};
  }
  function refind(c){
    if(!c.action)return null;
    var fs=document.querySelectorAll('form');
    for(var i=0;i<fs.length;i++){
      if(fs[i].getAttribute('action')!==c.action||fs[i].className!==c.cls)continue;
      var bs=fs[i].querySelectorAll('button[type=submit]');
      for(var j=0;j<bs.length;j++)if(!bs[j].disabled&&(bs[j].name||'')===c.name&&(bs[j].value||'')===c.value&&shown(bs[j]))return bs[j];
    }
    return null;
  }
  var G=graceMachine({
    setInterval:function(f,ms){return setInterval(f,ms);},clearInterval:function(t){clearInterval(t);},
    contains:function(b){return document.contains(b);},refind:refind,submit:function(b){submitForm(b);},
    show:function(n,l,left){status(IC_WAIT+graceText(n,l,left),0);},done:statusOff,
    undo:function(){status(IC_UNDO+'답을 되돌렸다 — 보내지 않았다');},
    listen:function(t,f){(t==='pagehide'?window:document).addEventListener(t,f);},
    hidden:function(){return document.visibilityState==='hidden';}
  });
  function grace(b){G.start(b,graceInfo(b));}
  /* ; 표지(#2345 판단 11·12·13·33·46) — 보이는 단추·칸·레일 칸·칩마다 글자 표지, 그 글자를 치면 마우스로 누를 때와 똑같이
     누른다(확인 창·연타 가드 그대로 — palette.run). 대상은 검색 창 「동작」의 단추 선택자(palette act)에 글 칸·레일 칸·칩·아이콘
     링크·머리의 검색 단추(a.topsearch)와 메뉴 단추(label.topmenu)를 더한 것이고, 목록 행 자체(rowEntry 가 잡는 행과 그 대표
     링크)는 뺀다 — 행 안 단추는 받는다. 보임은 palette visible 에 더해 뷰포트 안이고 그 자리 가운데에서 맨 위인 것만 — 레일
     스크롤 상자 밖으로 밀린 칸·sticky 바닥 줄·머리 밑에 깔린 칸에 표지가 뜨지 않게. 글자는 늘 40칸 기준으로
     지어 차례대로 준다: 레일 → 머리 → 상세 칸 밖 본문 → 상세 칸의 글 칸·그 폼 단추·대화 면 링크 → 상세 칸 나머지. 늘 있는 자리의
     글자가 내용(결정 수 등)에 밀리지 않게(판단 12, 시안 확인 30). 스크롤·창 크기·클릭이면 거둔다. */
  var HINT_CHARS='sadfjklewcmpgh',HINT_SLOTS=40,
      HINT_MORE='input[type=search], input[type=text], textarea, a.ditem, a.drfoot, a.chip, .ib, a.topsearch, label.topmenu';
  /* 글자는 대상 수와 무관하다(판단 12) — 40칸 기준으로 지은 (길이, 글자) 차례의 앞 39칸이 그대로 앞 대상의 글자이고, 40칸째의
     글자는 표지로 쓰지 않고 앞자리로 남겨 그 뒤 대상을 한 글자 더 긴 글자로 잇는다(그 띠의 마지막도 다시 앞자리). 옛 꼴은 40칸을
     넘으면 대상 수로 다시 지어 띠(41~53·54~66)를 건널 때마다 모든 글자가 바뀌었다. */
  function labels(n,chars){
    var c=(chars||HINT_CHARS).split(''),h=[''],off=0,by=function(a,b){return a.length-b.length||(a<b?-1:a>b?1:0);};
    while(h.length-off<HINT_SLOTS||h.length===1){var p=h[off++];for(var i=0;i<c.length;i++)h.push(p+c[i]);}
    var out=h.slice(off,off+HINT_SLOTS).sort(by),pre=out.pop();
    while(out.length<n){var lv=c.map(function(x){return pre+x;}).sort(by);pre=lv.pop();out=out.concat(lv);}
    return out.slice(0,n);
  }
  var hints=null,typed='';
  function hintTargets(){
    var pal=window._palette;if(!pal)return [];
    var dp=document.querySelector('[data-pane=detail]'),cm=dp&&dp.querySelector('[data-wd-compose]'),cf=cm&&cm.form,
        W=window.innerWidth,H=window.innerHeight,bins=[[],[],[],[],[]];
    Array.prototype.forEach.call(document.querySelectorAll(pal.act+', '+HINT_MORE),function(el){
      if(el.disabled||!pal.visible(el))return;
      var r=el.getBoundingClientRect();
      if(!r.width||!r.height||r.bottom<=0||r.top>=H||r.right<=0||r.left>=W)return;
      var t=document.elementFromPoint((Math.max(r.left,0)+Math.min(r.right,W))/2,(Math.max(r.top,0)+Math.min(r.bottom,H))/2);
      if(!t||(t!==el&&!el.contains(t)))return;
      var rw=rowHolding(el);
      if(rw&&(rw===el||rowEntry(rw).link===el))return;
      var k=el.closest('aside.drawer')?0:el.closest('.top')?1:!dp||!dp.contains(el)?2:
            (el===cm||(cf&&cf.contains(el))||el.closest('.tk-go'))?3:4;
      bins[k].push(el);
    });
    return bins[0].concat(bins[1],bins[2],bins[3],bins[4]);
  }
  function hintsOff(){
    if(!hints)return;
    hints.forEach(function(h){if(h.node.parentNode)h.node.parentNode.removeChild(h.node);});
    hints=null;typed='';document.body.classList.remove('hinting');
    statusOff();G.paint();
  }
  function showHints(){
    hintsOff();
    var els=hintTargets();if(!els.length)return;
    var ls=labels(els.length),W=window.innerWidth;
    hints=[];document.body.classList.add('hinting');
    els.forEach(function(el,i){
      var r=el.getBoundingClientRect(),d=document.createElement('span');
      d.className='hkhint';d.setAttribute('aria-hidden','true');d.textContent=ls[i];
      document.body.appendChild(d);
      var w=d.offsetWidth,x=r.left-6,y=r.top-10;
      /* 레일 칸은 오른쪽 끝 — 「g i」 글자가 서던 자리(표지 동안 그 글자는 숨는다) */
      if(el.matches('a.ditem, a.drfoot')&&el.closest('aside.drawer')){x=r.right-w-8;y=r.top+(r.height-d.offsetHeight)/2;}
      d.style.left=Math.round(Math.max(0,Math.min(x,W-w)))+'px';d.style.top=Math.round(Math.max(0,y))+'px';
      hints.push({el:el,lab:ls[i],node:d});
    });
    status(kb(';')+' 표지 글자를 치면 그 자리를 누른다 · '+kb('Esc')+' 그만',0);
  }
  function hintKey(c){
    typed+=c;var hit=null,left=0;
    hints.forEach(function(h){
      var ok=h.lab.indexOf(typed)===0;h.node.style.display=ok?'':'none';
      if(!ok)return;
      left++;h.node.innerHTML='<span>'+esc2(typed)+'</span>'+esc2(h.lab.slice(typed.length));
      if(h.lab===typed)hit=h;
    });
    if(hit){hintsOff();hintPress(hit.el);return;}
    if(!left){hintsOff();status('맞는 표지가 없다 — 그만');}
  }
  /* 글 칸은 포커스(들어오기 전 자리는 kbdbase 가 기억한다), 나머지는 마우스로 누를 때와 똑같이(판단 13) */
  function hintPress(el){
    if(el.matches('input,textarea')){el.focus();return;}
    if(window._palette)window._palette.run(el);
  }
  window.addEventListener('scroll',hintsOff,true);
  window.addEventListener('resize',hintsOff);
  document.addEventListener('pointerdown',hintsOff,true);
  /* g 글자 표(#2345 판단 4·5·31·48) — g 뒤 0.4초 안에 다음 글자가 없으면 화면 가운데 위에 뜬다(막 없음). 뜬 뒤에는 시간 제한이
     없다 — Esc·글자로만 닫힌다(WCAG 2.2.1). 재료는 드로어 DOM 이다(목록을 두 곳에 두지 않는다 — 폰 시트 sheet.js 와 같은 까닭,
     ESQD-141): aside.drawer 의 직계 자식 차례로 .dsect 가 묶음을 열고(이름은 그 글자 — 아이콘 글자는 뺀다), 첫 .dsect 앞 칸은
     접힌 메뉴(html.team·html.mine)면 「내 메뉴」, 아니면 첫 묶음에 든다. 「내 메뉴 고치기」([data-edit])와 검색(/search — g 글자가
     없다)은 뺀다. 새 탭 칸(target=_blank)은 「바로가기 — 새 탭」 한 묶음. data-hk 가 없는 칸은 「글자 없음」으로 흐리게 —
     까닭(공장값을 누가 쓰나)은 서버가 그리는 /keys 에만 있다(판단 48). 세 칸 나눔은 CSS(columns)가 한다. */
  function textOf(el){var s='';for(var n=el.firstChild;n;n=n.nextSibling)if(n.nodeType===3)s+=n.nodeValue;return s.trim();}
  function whichHtml(){
    var dr=document.querySelector('aside.drawer');if(!dr)return '';
    var root=document.documentElement,folded=root.classList.contains('team')||root.classList.contains('mine');
    var secs=[],cur=null,head=[],ext=[];
    Array.prototype.forEach.call(dr.children,function(el){
      if(el.classList.contains('dsect')){cur={name:textOf(el),items:[]};secs.push(cur);return;}
      if(!el.matches('a.ditem')||el.hasAttribute('data-edit'))return;
      if(/\/search$/.test(el.getAttribute('href')||''))return;
      var it={k:el.getAttribute('data-hk')||'',lb:textOf(el),on:el.classList.contains('on')};
      if(el.target==='_blank')ext.push(it);else if(cur)cur.items.push(it);else head.push(it);
    });
    if(head.length){
      if(folded||!secs.length)secs.unshift({name:'내 메뉴',items:head});
      else secs[0].items=head.concat(secs[0].items);
    }
    if(ext.length)secs.push({name:'바로가기 — 새 탭',items:ext});
    var h='';
    secs.forEach(function(s){
      if(!s.items.length)return;
      h+='<section><h3>'+esc2(s.name)+'</h3>';
      s.items.forEach(function(it){
        if(it.k)h+='<p'+(it.on?' class="on"':'')+'>'+kb(it.k)+'<span>'+esc2(it.lb)+'</span></p>';
        else h+='<p class="off'+(it.on?' on':'')+'"><kbd aria-label="글자 없음">–</kbd><span>'+esc2(it.lb)+'</span><small>글자 없음</small></p>';
      });
      h+='</section>';
    });
    if(!h)return '';
    return '<header><span>'+kb('g')+' 다음 글자 — 화면 이동</span><small>'+kb('Esc')+' 닫기</small></header><div>'+h+'</div>';
  }
  var wk=null,wkT=null;
  function showWhich(){
    var h=whichHtml();if(!h)return false;
    if(!wk){
      wk=document.createElement('div');wk.className='hkwhich';
      wk.setAttribute('role','dialog');wk.setAttribute('aria-label','화면 이동 글자');
      document.body.appendChild(wk);
    }
    wk.innerHTML=h;wk.hidden=false;return true;
  }
  function disarm(){
    pend=0;document.body.classList.remove('hk-g');
    if(timer){clearTimeout(timer);timer=null;}
    if(wkT){clearTimeout(wkT);wkT=null;}
    if(wk)wk.hidden=true;
  }
  /* g 대기 1500ms(손맛 값) · 글자 표 뜨는 지연 400ms. 표가 떠 있으면 g 를 다시 눌러도 그대로 둔다(뜬 뒤 시간 제한 없음). */
  function arm(){
    pend=Date.now();document.body.classList.add('hk-g');
    if(wk&&!wk.hidden)return;
    if(timer)clearTimeout(timer);
    timer=setTimeout(disarm,1500);
    if(wkT)clearTimeout(wkT);
    wkT=setTimeout(function(){
      wkT=null;
      if(pend&&showWhich()&&timer){clearTimeout(timer);timer=null;}
    },400);
  }
  function submitForm(el){
    var f=el.form;if(!f||!f.requestSubmit)return;
    /* 제출자는 첫 submit 버튼 — 텍스트 입력의 암묵 제출과 같은 규칙(스펙 3c) */
    f.requestSubmit(f.querySelector('button[type=submit]'));
  }
  document.addEventListener('keydown',function(e){
    try{
      if(e.defaultPrevented||e.isComposing)return;
      /* 길게 누른 방향키는 반복도 걷는다(blob.js #717 6차와 같은 함정 — 반복이 기본 스크롤로 떨어지면 포커스는 남고
         화면만 흐른다). Space 반복은 접이를 다시 토글하지 않되 스크롤로도 떨어지지 않게 막는다. 나머지 반복은 종전대로 버린다. */
      if(e.repeat){
        if(e.key===' '&&!inEdit(e)&&spaceTarget())e.preventDefault();
        if(!/^Arrow(Up|Down|Left|Right)$/.test(e.key))return;
      }
      if(document.querySelector('dialog.nover[open],dialog.rsv[open]'))return;   /* 알림 판(이슈 #20043)과 예약 창(이슈 #20018)이 덮인 동안도 쉰다 */
      if(help&&help.open)return;   /* 겹침 도움말이 떠 있는 동안 뒤 화면 키는 쉰다(닫기는 Esc·? — dialog 가 받는다) */
      var mod=e.ctrlKey||e.metaKey,el=e.target,editing=inEdit(e);
      /* ; 표지가 떠 있는 동안 — 글자는 표지만 먹는다(집합 밖 글자는 버린다), Esc 는 거둔다. Ctrl·Alt 조합은 거두고 제 길로 */
      if(hints){
        if(mod||e.altKey)hintsOff();
        else{
          e.preventDefault();
          if(e.key==='Escape'){hintsOff();return;}
          var hc=ch(e);
          if(hc.length===1&&HINT_CHARS.indexOf(hc)>=0)hintKey(hc);
          return;
        }
      }
      /* 숫자 답 유예 중 — Esc 는 되돌리고 Enter 는 지금 보낸다. Enter 는 유예가 먹는다(포커스된 단추·링크를 같이 누르지 않는다).
         g 대기·글자 표가 떠 있으면 Esc 는 그것부터 닫는다 — 가장 위에 뜬 것 하나만(#780), 다음 Esc 가 유예를 되돌린다 */
      if(G.on()&&!editing&&!mod&&!e.altKey&&(e.key==='Escape'||e.key==='Enter')){
        e.preventDefault();
        if(e.key==='Escape'&&pend){disarm();return;}
        if(e.key==='Escape')G.cancel();else G.now();
        return;
      }
      if(e.key==='Enter'&&mod&&!e.altKey){
        if(el&&el.tagName==='TEXTAREA'){e.preventDefault();submitForm(el);}
        return;
      }
      if(e.key==='Escape'&&!mod&&!e.altKey){
        if(editing)return;   /* 칸에서 나와 들어오기 전 자리로 — kbdbase.js 가 먼저 했다(판단 26) */
        if(pend){disarm();return;}
        if(escape())e.preventDefault();
        return;
      }
      /* 순서 키(#780 D9) — 포커스가 순서 컨테이너 행 안이면 Alt+↑/↓ 한 칸, Alt+Shift+↑/↓ 구획 끝 */
      if(e.altKey&&!mod&&(e.key==='ArrowUp'||e.key==='ArrowDown')){
        if(editing)return;
        var rw=el&&el.closest&&el.closest('[data-reorder] .row[data-rid]');
        if(rw&&window._reorder){
          e.preventDefault();
          window._reorder.move(rw,e.key==='ArrowUp'?(e.shiftKey?'top':'up'):(e.shiftKey?'bottom':'down'));
        }
        return;
      }
      if(editing||mod||e.altKey)return;
      /* Home/End(#2345 판단 9) — 행에 포커스가 있을 때만 그 자리(2단 화면이면 목록·상세 칸 안) 첫·끝 행으로. 본문 포커스면
         브라우저 그대로(맨 위·맨 아래 스크롤). 행 메뉴(rowmenu.js 가 Home/End 를 받는다)·방향키 부품 화면은 손대지 않는다. */
      if(!pend&&!e.shiftKey&&(e.key==='Home'||e.key==='End')){
        if(document.querySelector('details.rowmenu[open]')||document.querySelector(ARROW_OWN))return;
        var hr=rows(),hi=cur(hr);
        if(hi<0)return;
        var hp=paneOf(hr[hi].row),hs=hr.filter(function(x){return paneOf(x.row)===hp;});
        /* j/k 로 끝까지 간 것과 같은 자리(#2369) — 끝 항목이 패널 없는 손잡이(「나머지 N건」)면 j 는 그 앞 마지막 이슈 행을 거쳐 닿아
           .sel(flow.js 가 행 포커스로 단다)이 그 행에 남는다. 바로 뛰면 .sel 이 출발 행에 남아 포커스와 갈리므로 그 행을 먼저 거친다.
           출발 행과 끝 사이에 거칠 행이 없으면 j 처럼 .sel 은 그대로다. */
        var ht=e.key==='Home'?0:hs.length-1,hd=e.key==='Home'?1:-1,h0=hs.indexOf(hr[hi]);
        if(h0!==ht&&!panelRow(hs[ht].row))for(var q=ht+hd;q!==h0&&q>=0&&q<hs.length;q+=hd)if(panelRow(hs[q].row)){focusRow(hs,q);break;}
        e.preventDefault();focusRow(hs,ht);return;}
      if(!pend&&!e.shiftKey&&/^Arrow(Up|Down|Left|Right)$/.test(e.key)){
        if(arrow(e.key))e.preventDefault();
        return;
      }
      if(!pend&&e.key==='Enter'){if(enter())e.preventDefault();return;}
      if(!pend&&e.key===' '){if(space())e.preventDefault();return;}
      var c=ch(e);if(!c)return;
      if(pend){
        if(c==='g'){e.preventDefault();arm();return;}
        disarm();
        if(/^[a-z0-9,.;]$/.test(c)){e.preventDefault();chord(c,e.key);}
        return;
      }
      switch(c){
        case 'g':e.preventDefault();arm();break;
        case 'j':e.preventDefault();move(1);break;
        case 'k':e.preventDefault();move(-1);break;
        case 'x':e.preventDefault();quickdone();break;
        case '.':e.preventDefault();menu();break;
        case 'n':e.preventDefault();newIssue();break;
        case '/':e.preventDefault();if(!focusSearch())openSearch();break;   /* 보이는 찾기 칸이 없으면 검색 창(#1409 결정 2) */
        case 't':e.preventDefault();focusTree();break;   /* /code 트리 필터(#717) — 없으면 아무 일 없음 */
        case 'f':e.preventDefault();focusFind();break;   /* 이 화면의 거르기 칸(#2345 판단 22, 코드 블롭은 파일 안 찾기 #717) — 없으면 아무 일 없음 */
        /* 글 칸(#2345 판단 24) — 코드 화면의 r 은 사용처(annot.js, 판단 34)라 막지 않고 흘린다 */
        case 'r':if(document.querySelector('.code > .l'))break;e.preventDefault();compose();break;
        case ';':e.preventDefault();showHints();break;   /* 표지(#2345 판단 11) — 키가 없는 단추를 글자로 누른다 */
        case 'c':e.preventDefault();codeTrayAdd();break;   /* /code 코멘트 바구니에 담기(#746) — 없으면 아무 일 없음 */
        case 'e':e.preventDefault();edit();break;
        case 'p':if(sendScreen())e.preventDefault();break;   /* 화면 보내기(#20110) */
        case 'm':e.preventDefault();toggleMark();break;   /* 화면 마킹 켜고 끄기(#1132) — 토글은 mark.js 가 쥔다 */
        /* 메뉴 접기·펴기(#1179). 처리했을 때만 막는다 — 코드 화면에서 먼저 막으면 annot.js 가 defaultPrevented 를 보고 줄 blame 을 버린다 */
        case 'b':if(navFold())e.preventDefault();break;
        case 'z':e.preventDefault();zen(!zenOn());break;   /* 집중 보기(#1179) — Esc 로도 푼다 */
        case 's':var sb=shellBar();if(sb){e.preventDefault();sb.toggle();}break;   /* 상태 표시줄 펼침(#20109) */
        /* 대화 면 도구 보기 돌리기(#2245 판단 4) — 대화 면이 아니면 막지 않는다(코드 화면의 o 는 annot.js 몫). 한글 ㅐ 도 ch() 가 KeyO 로 */
        case 'o':if(window.talkView){e.preventDefault();talkView.cycle();}break;
        case '?':e.preventDefault();used('?');showHelp();break;   /* 이 화면의 키 겹침(#1077) — 전체는 그 안의 /keys 링크 */
        case '[':e.preventDefault();subtab(-1);break;
        case ']':e.preventDefault();subtab(1);break;
        /* 결정 행 답(이슈 #404 R14) — d 는 form.def(제안), u 는 form.rev
           (되돌림), 1~9 는 그 번호의 button[name=opt]. 0 은 아무 것도
           안 한다(선택지가 10개 이상일 일이 없다). */
        case 'd':e.preventDefault();answerRow('form.def button[type=submit]');break;
        case 'u':e.preventDefault();answerRow('form.rev button[type=submit]');break;
        /* 「현 상태 유지」(.sq)는 번호가 없다(이슈 #1326 결정 12) — 숫자 키가 그 단추를 누르지 않는다 */
        case '1':case '2':case '3':case '4':case '5':case '6':case '7':case '8':case '9':
          e.preventDefault();if(answerRow('button[name=opt][value="'+c+'"]:not(.sq)'))used('num');break;
      }
      /* `;` 표지·`r` 글 칸(키보드 층 #2345 가 만든다) — 이 switch 가 받아 막은 키면 쓴 날로 센다(#2346). 그 키가
         여기 말고 다른 자리에서 처리되면 그 자리가 window._keyActs.used(';') 를 부른다. */
      if(e.defaultPrevented&&(c===';'||c==='r'))used(c);
    }catch(err){if(window.console)console.warn('keys',err);}
  });
  /* 팔레트(palette.js)가 읽는 대응표(#780 spec D8) — 팔레트는 읽기만 하고 키 글자를 따로 적지 않는다.
     keyFor 는 동작 요소의 키(키 표 acts), keyName 은 그 이름, hint 는 이동 접두·n·/ 의 글자(위 case 와 같다), rowOf 는 el 을 품은 목록 행
     (rows() 와 같은 판정), linkOf 는 그 행의 대표 링크(같은 식), ch 는 키 이벤트를 글자로 읽는 규칙(한글 자판 폴백
     포함), newIssue 는 n 의 동작. */
  window._keyActs={
    keyFor:keyFor,keyName:keyName,   /* 단추 ↔ 키(키 표 acts, #2345 판단 45) — 툴팁 끝 키(tip.js)·익히기 알림·팔레트 꼬리 */
    hint:{newIssue:'n',search:'/',go:'g'},
    rowOf:rowHolding,
    linkOf:linkOf,
    ch:ch,
    newIssue:newIssue,
    used:used,   /* 키 사용 날(#2346) — 키 이름 ';'·'r'·'?'·'num'·'g:<간 곳>' */
    graceOn:function(){return G.on();},   /* 숫자 키 답 유예 중인가 — 화면 신선도(web/fresh.js, #20004)가 그동안 다시 받기를 미룬다 */
    /* DOM 없는 글 짓기·표지 글자·유예 상태 기계(#2345) — tests/test_keys_layer_js.py 가 node 로 잰다 */
    pure:{missText:missText,rText:rText,labels:labels,graceText:graceText,ch:ch,graceMachine:graceMachine,
          whenOk:whenOk,helpGroups:helpGroups}
  };
  /* n 으로 넘어온 /issues#new — 도착 즉시 제목 입력에 포커스하고 해시를
     지운다(새로고침마다 다시 포커스되지 않게 — TOAST_URL_JS 와 같은 논거). 새 이슈 판이 있는 쪽은 판이 해시를 읽는다(#2344 판 3) */
  if(location.hash==='#new'&&!window.WdNewIssue&&focusTitle()&&history.replaceState)
    history.replaceState(null,'',location.pathname+location.search);
})();
