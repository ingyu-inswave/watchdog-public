
(function(){
  if(window._hk)return;window._hk=1;
  var WDB=window.WD_BASE||'';
  var EDIT='input,textarea,select,[contenteditable]';
  var ROWSEL='.rows .row, a.row, .row.drow, [data-rows] > *, .tilegrid > *, [data-nav-item]';
  /* 스스로 포커스를 받는 항목(이슈 #1077, 계획서 #1055 §3.4 roving tabindex) — 타일과 data-nav-item.
     행 안 첫 링크에 포커스를 두면 Enter 가 엉뚱한 곳을 연다(행의 주 동작이 그 링크가 아닐 때).
     이 항목들은 항목 자체가 포커스를 받고 Enter 가 주 링크(data-nav-main, 없으면 첫 링크)를 누른다. */
  var SELF='.tilegrid > *, [data-nav-item]';
  /* 방향키를 제 것으로 쓰는 화면 부품 — 있으면 ↑↓←→ 를 건드리지 않는다(코드 블롭 커서, 코드 고르기 탭, 추적 팝업) */
  var ARROW_OWN='.code > .l, .pktab, .tracepop, dialog[open]';
  var CODES={Comma:',',Period:'.',Semicolon:';',Slash:'/',BracketLeft:'[',BracketRight:']'};
  var pend=0,timer=null;
  function ch(e){
    var k=e.key||'';
    if(k.length===1){var c=k.charCodeAt(0);if(c>=32&&c<127)return k.toLowerCase();}
    var code=e.code||'';
    if(code.indexOf('Key')===0&&code.length===4)return code.charAt(3).toLowerCase();
    if(code.indexOf('Digit')===0&&code.length===6)return code.charAt(5);
    if(code==='Slash'&&e.shiftKey)return '?';
    return CODES[code]||'';
  }
  function vis(el){return !!el&&el.offsetParent!==null;}
  /* 접힌 details 안쪽은 이 브라우저에서 offsetParent 도 좌표도 살아 있다(안 그려질 뿐이다) —
     그릴지는 checkVisibility 가 안다. 행 모집단(rows)이 접힌 곳의 행·링크를 거르는 데 쓴다. */
  function shown(el){return vis(el)&&(!el.checkVisibility||el.checkVisibility());}
  function inEdit(e){
    var t=e.target,el=t&&t.closest&&t.closest(EDIT);
    if(!el)return false;
    /* 체크박스·라디오는 글을 쓰는 칸이 아니다 — 접기·토글에 포커스가 있어도 j/k·g·Esc 가 제 일을 한다(#780 3f) */
    return !(el.tagName==='INPUT'&&/^(checkbox|radio)$/i.test(el.type||''));
  }
  function linkOf(r){
    return r.matches('a[href]')?r:(r.querySelector('.row-name a[href]')||r.querySelector('a[href]'));
  }
  /* 후보 하나가 목록 행인가 — 행과 포커스 대상(link)을 돌려준다, 아니면 null. rows() 와
     rowHolding() 이 같은 이 판정을 쓴다(따로 적으면 j/k 가 안 걷는 자식을 행으로 세게 된다).
     .row.drow(결정 행, 이슈 #404 R14)와 tabindex="-1" 행은 상세로 이어지는
     링크가 없어 행 자체가 포커스 대상이다. 접힌 곳의 행은 모집단에서 빠지고,
     접힌 곳의 링크는 포커스를 못 받아 j 가 거기서 멈추므로 링크로 치지 않는다 —
     그때 스스로 포커스를 받는 행은 행 자체로 가고 나머지는 건너뛴다. */
  function rowEntry(r){
    if(!shown(r))return null;
    /* 타일 안의 행(배치 타일의 지난 실행 등)은 항목이 아니다 — 타일이 항목이다(#1078). 세면 cur() 가 바깥 타일을
       먼저 잡아 j 가 그 안 첫 행에 갇힌다. 카드 안 행이 항목인 화면은 .tilegrid 대신 .cardgrid 를 쓴다. */
    if(!r.matches(SELF)&&r.parentElement&&r.parentElement.closest('.tilegrid > *'))return null;
    var a=linkOf(r);
    if(a&&!shown(a))a=null;
    if(r.matches(SELF)||(!a&&(r.matches('.drow')||r.getAttribute('tabindex')==='-1')))a=r;
    return a?{row:r,link:a}:null;
  }
  function rows(){
    var out=[];
    /* [data-rows] 는 자식 하나하나가 행인 목록(이슈 #780 3k)이다. querySelectorAll 은
       원소를 한 번만 내므로 선택자가 겹쳐도(.rows 안의 .drow, [data-rows] 안의 .row)
       중복되지 않는다. */
    document.querySelectorAll(ROWSEL).forEach(function(r){
      var e=rowEntry(r);
      if(e)out.push(e);
    });
    return out;
  }
  /* el 을 품은 목록 행 — rows() 가 걷는 것 가운데 가장 바깥(cur() 이 고르는 행과 같다).
     걷지 않는 자식(추가 폼, 접기의 summary)은 후보 선택자에 걸려도 행이 아니다. */
  function rowHolding(el){
    var hit=null;
    for(var c=el&&el.closest?el.closest(ROWSEL):null;c;c=c.parentElement?c.parentElement.closest(ROWSEL):null)
      if(rowEntry(c))hit=c;
    return hit;
  }
  function cur(rs){
    var a=document.activeElement;
    for(var i=0;i<rs.length;i++)if(rs[i].row.contains(a))return i;
    return -1;
  }
  function firstVisible(rs){
    for(var i=0;i<rs.length;i++)if(rs[i].row.getBoundingClientRect().bottom>0)return i;
    return rs.length?0:-1;
  }
  /* 이름 충돌 수리(2026-09-08, Task 9 라이브 게이트 실측) — 이 함수는 원래
     `go(rs,i)` 였다. 아래쪽 화면 이동용 `go(u)`(커밋 338931d7b, PANEL_JS
     오프셋)가 **같은 스코프에 같은 이름**으로 또 선언되면서, 함수 선언은
     이름이 겹치면 나중 것이 스코프 전체를 덮어써 `move()` 안의 호출도
     전부 `go(u)` 로 갔다 — `i+d`(정수)가 `u` 자리에 들어가 무시되고
     `rs`(행 배열)가 `location.href` 에 배정돼 `[object Object],...` 로
     내비게이션했다. pytest 는 문자열만 재 못 잡았고(그물이 이름값을 하는지
     기록: mutation 이 아니라 실제 결함), 브라우저 게이트(decision-keys.mjs
     시나리오 a)가 처음으로 잡았다 — 이 화면(#404)뿐 아니라 j/k 를 쓰는
     **모든** 화면이 같은 결함이었다(제자리 실측: /issues 에서도 재현).
     이름만 갈라 재발을 막는다(호출부도 2곳 함께). */
  function focusRow(rs,i){
    if(i<0||i>=rs.length)return;
    var l=rs[i].link;
    if(l===rs[i].row&&!l.hasAttribute('tabindex'))l.setAttribute('tabindex','-1');
    l.focus({preventScroll:true});
    rs[i].row.scrollIntoView({block:'nearest'});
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
  function wantPanel(it){
    var k=it.getAttribute('data-key')||'';
    if(/^(issue|bg)-/.test(k))return k;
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
    if(r.row.matches('.rp-row')){if(window.esqRowPanel)window.esqRowPanel.open(r.row);return;}
    var d=r.row.querySelector('details.rowmenu');if(!d)return;
    d.open=true;
    var b=d.querySelector('.rmenu button:not([disabled]), .rmenu a[href]');
    if(b)b.focus();
  }
  function answerRow(sel){
    /* 결정 행(이슈 #404 R14)은 .quickdone 처럼 폼이 하나가 아니라 선택지
       수만큼 + 기본값 + 되돌림이 각각 딴 폼이다 — 눌린 키에 맞는 셀렉터로
       그 폼의 버튼만 골라 submitForm 에 넘긴다(가드·confirm 우회 금지는
       그 함수와 같은 이유, 스펙 3g). */
    var r=rowOf();if(!r)return;
    /* 보이는 버튼만(이슈 #1077 숫자 키 가드) — 행 안의 접힌 단계 패널(/sessions)에 든 결정 버튼도
       선택자에 걸린다. 첫 일치를 그냥 누르면 사람이 보지 않은 결정에 답이 간다. */
    var bs=r.row.querySelectorAll(sel);
    for(var i=0;i<bs.length;i++)if(shown(bs[i])){submitForm(bs[i]);return true;}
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
  /* Space — 항목 안 접이(행 메뉴 말고) 열고 닫기. 포커스가 버튼·summary 면 그쪽 기본 동작이 이긴다. */
  function spaceTarget(){
    var a=document.activeElement;
    if(!a||(a.closest&&a.closest('button,summary,select')))return null;
    var r=rowOf();
    /* 항목이 Space 몫을 따로 고르면(data-nav-space — 배치 타일은 Enter 가 편집, Space 가 지난 실행) 그것 */
    if(!r)return null;
    var sp=r.row.querySelector('details[data-nav-space]');
    if(sp)return sp;
    /* data-nav-space 를 쓰는 타일(배치)에 그 접이가 없으면(지난 실행 없음) Space 는 아무것도 안 연다 — 편집으로 떨어지지 않게 */
    return r.row.matches('.tilegrid > *')?null:r.row.querySelector('details:not(.rowmenu)');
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
    /* 스스로 포커스를 받는 항목(타일)의 펼친 접이(배치 타일의 편집·지난 실행, #1078)도 편집이다 — 닫고 항목으로 */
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
  /* m — 상단 바 마킹 토글을 누른다(#1132). 토글이 없으면 아무 일 없음. */
  function toggleMark(){var t=document.querySelector('.topmark');if(t)t.click();}
  /* ? — 지금 화면에서 먹는 키만 보여 주는 겹침(이슈 #1077). 전체 목록은 /keys. */
  var help=null;
  function helpRows(){
    var out=[],q=function(s){return !!document.querySelector(s);};
    if(rows().length)out.push(['j k ↑ ↓','항목 이동']);
    if(q('.tilegrid'))out.push(['← →','타일 좌우']);
    if(q('[data-pane=list]')&&q('[data-pane=detail]:not([hidden])'))out.push(['← →','목록과 상세']);
    if(q('[data-tabs]'))out.push(['← →','보기 전환(본문에서)']);
    if(q('.tilegrid > *, [data-nav-item]'))out.push(['Enter','항목 열기']);
    if(q('.rows .row details:not(.rowmenu), .tilegrid details'))out.push(['Space','항목 접이 열고 닫기']);
    if(q('details.rowmenu'))out.push(['.','항목 동작 메뉴']);
    if(q('form.quickdone'))out.push(['x','빠른 완료']);
    if(q('form.def'))out.push(['d','기본값으로 답']);
    if(q('form.rev'))out.push(['u','되돌리기']);
    if(q('button[name=opt]'))out.push(['1–9','그 번호로 답']);
    if(q('input.edittog'))out.push(['e','편집']);
    if(q('.top + .chips .chip'))out.push(['[ ]','하위 탭 이전·다음']);
    if(q('.coderail .treefind'))out.push(['t','트리 거르기']);
    if(q('#codef'))out.push(['f','파일 안 찾기']);
    if(q('.topmark'))out.push(['m','화면 마킹 켜고 끄기']);
    if(q('.sc.talk'))out.push(['o','도구 보기 바꾸기 — 묶음·줄마다·전부 펼침']);
    var fb=document.querySelector('.dfold');
    if(fb&&shown(fb)&&!q('.code > .l'))out.push(['b','메뉴 접기·펴기']);
    out.push(['z','집중 보기 켜고 끄기']);
    out.push(['/','검색'],['Shift Shift','검색 창'],['n','새 이슈'],['g …','화면 이동'],['Ctrl+K','검색 창의 동작'],['Ctrl+N','검색 창 — 타입'],['Ctrl+Shift+N','검색 창 — 파일'],['Ctrl+Alt+Shift+N','검색 창 — 코드 이름'],['Ctrl+Shift+A','검색 창 — 동작'],['Alt+C·W·X','본문 탭 — 대소문자·낱말·정규식'],['Alt+K','검색 창 — 경로'],['Alt+N','검색 창 — 사본까지'],['Alt+↑·↓','검색 창 — 찾은 말 기록'],['Esc','닫기·항목으로']);
    return out;
  }
  function esc2(t){return String(t).replace(/[&<>]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;'}[c];});}
  function showHelp(){
    if(help&&help.open){help.close();return;}
    if(!help){
      help=document.createElement('dialog');help.className='keyhelp';help.setAttribute('aria-label','이 화면의 단축키');
      help.addEventListener('keydown',function(e){
        if(e.key==='?'||(e.code==='Slash'&&e.shiftKey)){e.preventDefault();help.close();}
      });
      document.body.appendChild(help);
    }
    var h='<h2>이 화면의 단축키</h2><table>';
    helpRows().forEach(function(r){h+='<tr><td><kbd>'+esc2(r[0])+'</kbd></td><td>'+esc2(r[1])+'</td></tr>';});
    help.innerHTML=h+'</table><p class="meta"><a href="'+WDB+'/keys">전체 단축키와 바꾸기 →</a></p>';
    var back=document.activeElement;
    help.onclose=function(){if(back&&back.focus&&document.contains(back))back.focus({preventScroll:true});};
    help.showModal();
  }
  function focusTitle(){
    var ts=document.querySelectorAll('input[name=title]');
    for(var i=0;i<ts.length;i++){
      var d=ts[i].closest('details');if(d)d.open=true;
      if(vis(ts[i])){ts[i].focus();return true;}
    }
    return false;
  }
  function newIssue(){if(!focusTitle())go(WDB+'/issues?view=list#new');}
  /* /code 레일의 트리 필터로(#717 눈 게이트 2). 레일이 안 보이는 폭·화면에선
     false — 대체 화면이 없다(트리 필터는 그 레일 안에서만 뜻이 있다). */
  function focusTree(){
    var t=document.querySelector('.coderail .treefind');
    if(!vis(t))return false;
    t.focus();t.select();return true;
  }
  /* /code 블롭의 「파일 안 찾기」 칸(#717 눈 게이트 4차) — 그 화면에만 있다. */
  function focusFind(){
    var t=document.getElementById('codef');
    if(!vis(t))return false;
    t.focus();t.select();return true;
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
  function chord(c){
    var a=document.querySelector('a.ditem[data-hk="'+c+'"]');
    if(!a)return;
    used(goKey(a));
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
      if(!ok){try{fetch(url,{method:'POST',body:f,credentials:'same-origin',keepalive:true});}catch(e){}}
      m.k[k]=1;try{localStorage.setItem('wd.keyuse',JSON.stringify(m));}catch(e){}
    }catch(e){}
  }
  /* 검색 창(#1409, window._sw — 셸 번들의 searchwin.js). 창이 없는 화면(셸 밖)이면 /search 로 간다 */
  function openSearch(){if(window._sw)window._sw.open();else go(WDB+'/search');}
  function disarm(){pend=0;document.body.classList.remove('hk-g');if(timer){clearTimeout(timer);timer=null;}}
  function arm(){pend=Date.now();document.body.classList.add('hk-g');if(timer)clearTimeout(timer);timer=setTimeout(disarm,1500);}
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
      if(help&&help.open)return;   /* 겹침 도움말이 떠 있는 동안 뒤 화면 키는 쉰다(닫기는 Esc·? — dialog 가 받는다) */
      var mod=e.ctrlKey||e.metaKey,el=e.target,editing=inEdit(e);
      if(e.key==='Enter'&&mod&&!e.altKey){
        if(el&&el.tagName==='TEXTAREA'){e.preventDefault();submitForm(el);}
        return;
      }
      if(e.key==='Escape'&&!mod&&!e.altKey){
        if(editing){if(el.blur)el.blur();return;}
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
        if(/^[a-z0-9,.;]$/.test(c)){e.preventDefault();chord(c);}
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
        case 'f':e.preventDefault();focusFind();break;   /* /code 파일 안 찾기(#717 4차) — 없으면 아무 일 없음 */
        case 'c':e.preventDefault();codeTrayAdd();break;   /* /code 코멘트 바구니에 담기(#746) — 없으면 아무 일 없음 */
        case 'e':e.preventDefault();edit();break;
        case 'm':e.preventDefault();toggleMark();break;   /* 화면 마킹 켜고 끄기(#1132) — 토글은 mark.js 가 쥔다 */
        /* 메뉴 접기·펴기(#1179). 처리했을 때만 막는다 — 코드 화면에서 먼저 막으면 annot.js 가 defaultPrevented 를 보고 줄 blame 을 버린다 */
        case 'b':if(navFold())e.preventDefault();break;
        case 'z':e.preventDefault();zen(!zenOn());break;   /* 집중 보기(#1179) — Esc 로도 푼다 */
        /* 대화 면 도구 보기 돌리기(#2245 판단 4) — 대화 면이 아니면 막지 않는다(코드 화면의 o 는 annot.js 몫). 한글 ㅐ 도 ch() 가 KeyO 로 */
        case 'o':if(window.talkView){e.preventDefault();talkView.cycle();}break;
        case '?':e.preventDefault();showHelp();used('?');break;   /* 이 화면의 키 겹침(#1077) — 전체는 그 안의 /keys 링크 */
        case '[':e.preventDefault();subtab(-1);break;
        case ']':e.preventDefault();subtab(1);break;
        /* 결정 행 답(이슈 #404 R14) — d 는 form.def(기본값), u 는 form.rev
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
  /* Shift 두 번(#1409 결정 2·23) — 창이 닫혀 있으면 검색 창을 열고, 열려 있으면 「사본까지」를 켜고 끈다. 판정(350ms·사이에
     다른 글쇠·한글 조합)은 search.js 의 shiftShift 한 곳이다. 입력 칸 안에서도 산다(IntelliJ 와 같다). */
  if(window._srch){
    var dbl=window._srch.shiftShift(350);
    document.addEventListener('keydown',function(e){dbl.down(e);},true);
    document.addEventListener('keyup',function(e){
      if(!dbl.up(e,Date.now())||!window._sw)return;
      if(window._sw.isOpen())window._sw.toggleInc();else window._sw.open();
    },true);
  }
  /* 팔레트(palette.js)가 읽는 대응표(#780 spec D8) — 팔레트는 읽기만 하고 키 글자를 따로 적지 않는다.
     keys 는 동작 요소와 그 키, hint 는 이동 접두·n·/ 의 글자(위 case 와 같다), rowOf 는 el 을 품은 목록 행
     (rows() 와 같은 판정), linkOf 는 그 행의 대표 링크(같은 식), ch 는 키 이벤트를 글자로 읽는 규칙(한글 자판 폴백
     포함), newIssue 는 n 의 동작. */
  window._keyActs={
    keys:[['form.quickdone button','x'],['details.rowmenu>summary','.'],['.pane.view label[for^="edittog"]','e'],
          ['.id-head label[for^="edittog"]','e']],   /* 상세 머리 작은 「편집」(#1080) — 같은 토글이다 */
    hint:{newIssue:'n',search:'/',go:'g'},
    rowOf:rowHolding,
    linkOf:linkOf,
    ch:ch,
    newIssue:newIssue,
    used:used   /* 키 사용 날(#2346) — 키 이름 ';'·'r'·'?'·'num'·'g:<간 곳>' */
  };
  /* n 으로 넘어온 /issues#new — 도착 즉시 제목 입력에 포커스하고 해시를
     지운다(새로고침마다 다시 포커스되지 않게 — TOAST_URL_JS 와 같은 논거). */
  if(location.hash==='#new'&&focusTitle()&&history.replaceState)
    history.replaceState(null,'',location.pathname+location.search);
})();
