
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
    var a=document.activeElement,l=a&&a.closest?a.closest('.mv-line'):null;
    if(l)a=l.querySelector('.mv-row')||a;      /* 만든 순은 행이 링크라 ⋯ 가 형제다(이슈 #20619) — ⋯ 에 선 초점도 그 행이다 */
    for(var i=0;i<rs.length;i++)if(rs[i].row.contains(a))return i;
    return -1;
  }
  function firstVisible(rs){
    for(var i=0;i<rs.length;i++)if(rs[i].row.getBoundingClientRect().bottom>0)return i;
    return rs.length?0:-1;
  }
  /* 작업 흐름(이슈 #1082)의 두 자리 — 목록(data-pane=list)과 부를 때만 여는 동작 판(data-pane=detail, 이슈 #20145) */
  function paneOf(el){return el&&el.closest?el.closest('[data-pane]'):null;}
  /* 고른 행(.sel) — 작업 흐름의 동작 판이 열려 있으면 그 판을 부른 행이다. 포커스가 본문이어도 그 행을 지금 자리로 본다 — 아니면
     첫 ↓ 가 「첫 행에 포커스」로 헛돌고 판이 안 따라온다(이슈 #1179). */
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
    /* 작업 흐름에서 j/k ↑↓ 는 제 자리 안에서만 걷는다 — 목록 끝에서 판으로, 패널 머리에서 목록으로 새지 않는다(← → 가 그 길).
       고른 행에서 출발했는데 더 갈 데가 없으면 그 행에 포커스만 준다. */
    var pn=paneOf(rs[i].row),j=i+d;
    if(j<0||j>=rs.length||(pn&&paneOf(rs[j].row)!==pn)){if(!held)focusRow(rs,i);return;}
    focusRow(rs,j);
  }
  /* 동작 판이 있는 목록 행인가(flow.js rowOf 와 같은 열쇠 꼴) — 멈춘 머지 큐와 안 닿는 PC 의 줄은 j/k 가 걷지만 판도 .sel 도 없다 */
  function panelRow(r){return /^(issue|bg|kid|done|pins|tail)-/.test(r.getAttribute&&r.getAttribute('data-key')||'');}
  /* 목록 행의 → · . · r — 그 행의 동작 판을 열고(이미 열려 있으면 그대로) into(판)으로 들어간다. 판을 받는 동안 포커스가 다른 데로
     갔으면 끌어오지 않는다. 판이 없는 화면·폰 판정·판 없는 항목이면 false 다 */
  function intoPanel(row,into){
    var P=window._wfPanel,a=document.activeElement,k=row.getAttribute('data-key');
    return !!P&&panelRow(row)&&paneOf(row)===document.querySelector('[data-pane=list]')&&P.open(row,function(){
      var r=rowOf();
      if(document.activeElement===a||(r&&r.row.getAttribute('data-key')===k))into(document.querySelector('[data-pane=detail]'));
    });
  }
  /* 판 안 항목 하나로 — want 를 주면 그것, 없거나 못 찾으면 첫 항목, 항목이 없는 판(이슈 없는 세션)이면 첫 링크·단추 */
  function panelItem(p,want){
    var rs=rows().filter(function(x){return p.contains(x.row);}),i=0;
    for(var q=0;q<rs.length;q++)if(rs[q].row===want)i=q;
    if(rs.length){focusRow(rs,i);return;}
    var b=p.querySelector('a[href],button:not([data-wf-close])');if(b)b.focus();
  }
  /* ← → (이슈 #1082 → #20145 → #20252 판 4) — 목록 행의 → 는 판이 닫혀 있으면 그 행의 주 링크(`[data-nav-main]`, Enter 와 같은 곳 —
     대화가 먼저인 이슈는 대화 면)로 들어간다. 판이 열려 있으면(고른 행 `.sel` 이 있다) 종전대로 판을 열고 들어간다(결정이 있으면 결정 판
     뿌리 — web/flow.js, 없으면 첫 항목). `.` 는 늘 판이다. 접이 손잡이에서는 열린 판으로만 간다. 판 안 ← 는 판을 둔 채 목록의 그 행이다. */
  /* 이슈 창 위에 뜬 동작 판을 걷는다 — 걷었으면 참(이슈 #20445 판 1, Esc 와 같은 차례) */
  function detailShut(){var P=window._wfPanel;if(!P||!P.isOpen||!P.isOpen())return false;P.close(true);return true;}
  function across(rs,i,k){
    var it=rs[i].row,sel=document.querySelector('[data-pane=list] .sel[data-key]');
    if(paneOf(it).getAttribute('data-pane')==='list'){
      if(k==='ArrowLeft'){var iw=window.wdIssueWin;if(iw&&iw.isOpen&&iw.isOpen()){if(!detailShut())iw.close('key');return true;}}   /* 이슈 창이 열려 있으면 목록 행의 ← 가 한 겹씩(동작 판 → 창) 닫는다(이슈 #20445 판 1) */
      if(k!=='ArrowRight')return false;
      var main=!sel&&panelRow(it)?it.querySelector('a[data-nav-main][href]'):null;
      if(main){main.click();return true;}
      return (panelRow(it)||!!sel)&&intoPanel(panelRow(it)?it:sel,function(p){if(!window._wfFocusDecision())panelItem(p);});
    }
    if(k!=='ArrowLeft'||!sel)return false;
    for(var q=0;q<rs.length;q++)if(rs[q].row===sel){focusRow(rs,q);return true;}
    return false;
  }
  /* 펼침 방향키(이슈 #20284 고친 사실 1) — 관련 이슈 펼침 칸(행의 직계 자식 `button[aria-controls]`, web/flow.js `_wfRel`)이 있는 목록
     행에서 펼침 할 일이 있을 때만 ← → 를 가로챈다. 접힌 행 → 펼침(초점 그대로), 펼친 행 → 첫 보이는 자식 행, 자식 행 ← 부모 행, 펼친 행 ←
     접기. 할 일이 없으면(칸 없는 행, 접힌 행의 ←, 자식 행의 →, 보이는 자식이 없는 펼친 행의 →) false — 지금 갈래(across)로 흘린다.
     자리는 data 속성으로만 찾는다(클래스 이름은 flow_view 몫). 숨은 자식 행은 rows() 가 이미 뺀다(shown) */
  function relKey(rs,i,k){
    var W=window._wfRel,it=rs[i].row,q;
    if(!W)return false;
    var box=it.parentElement&&it.parentElement.closest('[data-rel-of]');
    if(box){
      if(k!=='ArrowLeft')return false;
      var pc=document.querySelector('[data-rel] > button[aria-controls="'+box.id+'"]'),pr=pc&&pc.parentElement;
      for(q=0;q<rs.length;q++)if(rs[q].row===pr){focusRow(rs,q);return true;}
      return false;
    }
    var c=it.hasAttribute('data-rel')?it.querySelector(':scope > button[aria-controls]'):null;
    if(!c)return false;
    var on=c.getAttribute('aria-expanded')==='true';
    if(k==='ArrowLeft'){if(!on)return false;W.toggle(it,false);return true;}
    if(!on)return W.toggle(it,true);
    var a=document.getElementById(c.getAttribute('aria-controls'));
    if(a&&rs[i+1]&&a.contains(rs[i+1].row)){focusRow(rs,i+1);return true;}
    return false;
  }
  function rowOf(){var rs=rows(),i=cur(rs);return i<0?null:rs[i];}
  /* 떠 있는 층 — 대화 상자·행 메뉴·폰 시트·검색 창, 대화 면의 ⋮ 메뉴·뜬 칸(펴진 role=menu·dialog). 층이 떠 있는 동안 t·대화 면 ← 는 손대지
     않는다(층의 키가 먼저다). 닫힌 `details` 안의 메뉴는 뺀다 — 안 보여도 `getClientRects` 가 잡혀, 짜임 단추(이슈 #20619)가 있는 목록에서 t 가
     늘 막혔다. 닫힌 검색 창의 시트(`#sw-sheet`)는 `aria-hidden=true` 인 채 자리를 가져 그것도 뺀다(이슈 #20904) */
  var LAYERED='dialog[open], details.rowmenu[open], html.sw-open, .sheet.on, [role=menu]:not([hidden]):not(details:not([open]) *), [role=dialog]:not([hidden]):not([aria-hidden=true]):not(dialog)';
  function layered(skip){      /* skip — 묻는 쪽 자신의 판(`web/herask.js`). 그 안의 것도 뺀다 */
    var ls=document.querySelectorAll(LAYERED);
    for(var i=0;i<ls.length;i++)if(!(skip&&skip.contains(ls[i]))&&ls[i].getClientRects().length)return true;
    return false;
  }
  K0.hintTargets=function(){return hintTargets();};      /* 키보드 길 시험(tests/live/key-reach.mjs)이 표지를 받는 것을 여기서 묻는다 */
  K0.layered=layered;      /* 화면 스크립트의 키(`web/pace.js` 의 t)도 같은 층 판정을 쓴다 — 한 곳에 둔다 */
  /* t — 고정·고정 풀기(이슈 #20252 판 4). 대화 면은 ⋮ 메뉴 「이슈 고정」과 같은 길(web/talkmenu.js `tkMenu.pin` — 알림 줄과 되돌리기),
     이슈 목록은 포커스한 행(없으면 판을 연 행 `.sel`)의 「고정」 줄 폼을 낸다 — 판이 그 행 것이면 판의 줄, 아니면 행에 실린 숨은 시트 줄
     (`flow_view._pin_form`). 어느 폼이든 web/flow.js 가 JSON 길(`data-wf-json`)로 내고 10초 되돌리기 알림을 세운다. Ctrl+T 는 쓰지
     않는다 — 브라우저 탭에는 페이지에 오지 않고 앱 창에서는 새 창이 뜬다(specs/2026-12-09-desk-groups-20156-design.md 「쓰지 않는 키」) */
  function pinKey(){
    if(layered())return false;
    if(window.wdPlainRow&&window.wdPlainRow.pin)return window.wdPlainRow.pin();   /* 대화 목록(이슈 #20544)의 포커스한 행이나 열린 대화 */
    var tk=document.getElementById('sessionchat');
    if(tk&&tk.tkMenu&&tk.tkMenu.pin)return tk.tkMenu.pin();
    var l=document.querySelector('[data-pane=list]');if(!l)return false;
    var r=rowOf(),row=r&&paneOf(r.row)===l&&panelRow(r.row)?r.row:l.querySelector('.sel[data-key]');
    if(!row||!panelRow(row))return false;
    var P=window._wfPanel,dp=document.querySelector('[data-pane=detail]');
    var f=(P&&P.isOpen()&&P.key()===row.getAttribute('data-key')&&dp&&dp.querySelector('form[data-pl=pin]'))||row.querySelector('form[data-pl=pin]');
    if(!f||!f.requestSubmit)return false;
    f.requestSubmit();return true;
  }
  /* ← (대화 면, 이슈 #20252 판 4) — 이슈 목록으로 돌아간다. 알림 판(web/noteover.js) 안이면 머리 「‹」 처럼 판을 닫는다(web/stageback.js
     `shut` — 같은 길). 목록에서 들어왔으면(web/flow.js 가 적은 `wd.talkfrom` 의 이슈가 이 면이고 같은 출처 앞 화면 `wdStage.ref` 가 그
     목록) 뒤로 가기 — 목록 자리 그대로다. 아니면(알림·검색·주소로 바로 왔거나 적은 것이 묵었다) 머리 「‹」 의 목록을 연다 — 적어 둔 목록
     주소는 뒤로 가기에만 쓴다. 어느 쪽이든 목록이 새로 실리면 그 행에 포커스하고 화면 가운데로 굴리게 적어 둔다(scroll_keep.js
     `_focusKeep.saveFor`). 글 칸·보기(라디오)·체크 칸·메뉴·목록 상자처럼 방향키를 제 것으로 쓰는 자리, 떠 있는 층, 가로로 굴리는 상자
     안에서는 손대지 않는다. 「‹」 가 없는 대화(조수 창 모드)도 아무 일 없다 */
  var arrowRep=false,TALK_FROM='wd.talkfrom',
      TB_OWN='input,select,textarea,[contenteditable],[role=radiogroup],[role=radio],[role=menu],[role=menuitem],[role=menuitemcheckbox],'+
             '[role=listbox],[role=option],[role=slider],[role=tablist],[role=tab],[role=tree],[role=grid],[role=toolbar]';
  /* 이슈 창이 열려 있고 ← 에 더 가까운 뜻이 없을 때(arrow 가 거짓 — 보기 칩·판 안 ←·행 메뉴·부품 방향키가 먼저다) 창을 닫는다(이슈 #20445 판 1).
     목록 행의 ← 는 across 가 먼저 닫으니 여기는 행이 아닌 곳(본문 포커스 등)이다. 글 칸은 위에서 걸러졌고, 표지 문서는 issuewin.js 몫 */
  function paneLeft(){
    var iw=window.wdIssueWin;
    if(!iw||!iw.isOpen||!iw.isOpen()||document.documentElement.classList.contains('iw-doc'))return false;
    if(document.querySelector('details.rowmenu[open]')||document.querySelector(ARROW_OWN))return false;
    var a=document.activeElement;
    if(a&&a.closest&&a.closest(TB_OWN))return false;
    if(!detailShut())iw.close('key');
    return true;
  }
  function talkBack(){
    var po=window.wdPlainOps,framed=!!(po&&po.framed);       /* 대화 목록 옆 칸(이슈 #20544) — 부모의 목록으로 초점을 넘긴다 */
    if(!framed&&document.documentElement.classList.contains('iw-doc'))return false;   /* 이슈 창 안 문서의 ← 는 web/issuewin.js 가 받는다(이슈 #20445 판 1) — 목록 화면으로 옮기지 않는다 */
    var root=document.getElementById('sessionchat'),b=root&&root.classList.contains('talk')?root.querySelector('a.tk-back[href]'):null;
    if((!b&&!framed)||layered()||inHScroll())return false;   /* 옆 칸 문서에는 「‹」 가 없다 */
    var a=document.activeElement;
    if(a&&a.closest&&a.closest(TB_OWN))return false;
    if(arrowRep)return true;   /* 누르고 있는 ← 의 반복은 먹기만 한다 — 뒤로 가기를 두 번 하지 않게 */
    if(framed){po.send('back');return true;}
    var S=window.wdStage,FK=window._focusKeep;
    if(S&&S.shut&&S.shut())return true;
    var iid=root.getAttribute('data-iid')||'',m=null;
    try{m=JSON.parse(sessionStorage.getItem(TALK_FROM)||'null');}catch(x){m=null;}
    if(!m||typeof m!=='object'||String(m.iid)!==iid||typeof m.list!=='string'||!m.list)m=null;
    var key=m&&m.key?String(m.key):'issue-'+iid;
    if(m&&S&&S.pure&&S.ref&&history.length>1&&S.pure.rel(m.list,location.origin,WDB)===S.ref){
      if(FK&&FK.saveFor)FK.saveFor(m.list,key);   /* 보관된 쪽(bfcache)이 아니라 다시 실리면 쓴다 */
      history.back();return true;
    }
    if(FK&&FK.saveFor)FK.saveFor(b.pathname+b.search,key);
    go(b.href);return true;
  }
  function quickdone(){
    var r=rowOf();if(!r||layered())return;
    if(window.esqRowActs)window.esqRowActs.done(r.row);              /* 목록 행 ⋯ 의 「완료로」(이슈 #20619) */
  }
  function menu(){
    if(window.wdPlainRow&&window.wdPlainRow.menu){if(!layered())window.wdPlainRow.menu();return;}   /* 대화 목록(이슈 #20544) */
    var r=rowOf();if(!r)return;
    /* 목록 행의 ⋯(이슈 #20619) — 작업 · 내가 할 일 · 끝남 · 만든 순 · 맡길 거리 모두 같은 메뉴다. 판은 작업에서 `r`, 맡길 거리에서 Enter 다 */
    if(window.esqRowActs&&window.esqRowActs.show(r.row))return;
    /* 행 → 판 행(이슈 #2308)의 동작은 숨은 묶음 안이다 — ⋯ 가 없는 화면의 `.` 는 판을 연다(판이 없는 화면이면 아무것도) */
    if(r.row.matches('.rp-row:not(a)')){if(window.esqRowPanel)window.esqRowPanel.open(r.row);return;}
    /* ⋯ 가 없는 흐름 행(이슈 번호 없는 세션, 펼친 자식 행) — 동작 판으로. 「내가 할 일」 행이면 「옮기기」 줄의 지금 칸, 그 밖은 「고정」 줄이다 */
    if(intoPanel(r.row,function(p){panelItem(p,p.querySelector('[data-mine-to][aria-pressed="true"]')||p.querySelector('[data-pl="pin"] button'));}))return;
    /* 안 그린 ⋯ 는 열지 않고 안 그린 항목은 건너뛴다(이슈 #20591) — 내 메뉴 고치기는 목록마다 ⋯ 와 항목 몫을 CSS 로 감춘다. 감춘 메뉴를 열면
       화면에는 아무 일도 없는데 `details[open]` 이 남아 방향키가 멈추고, 감춘 항목은 초점을 못 받아 초점이 행에 남는다 */
    var d=r.row.querySelector('details.rowmenu');if(!d||!d.getClientRects().length)return;
    d.open=true;
    var b=firstShown(d,'.rmenu button:not([disabled]), .rmenu a[href]');
    if(b)b.focus();
  }
  function slow(b){return b.name==='opt'||!!(b.form&&b.form.getAttribute('data-src')==='rec');}
  function answerRow(sel){
    /* 결정 행(이슈 #404 R14)은 폼이 하나가 아니라 선택지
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
  /* 승인 카드의 둘째 보기(이슈 #20611)는 답 단추가 아니라 글 칸으로 가는 「고칠 곳 적기」다 — 그 번호는 누르기와 같이 칸에 초점을 준다 */
  function fixGo(c){
    var r=rowOf(),a=r&&r.row.querySelector('[data-dfix="'+c+'"]');
    if(a&&shown(a))a.click();
  }
  /* ↑↓←→(이슈 #1077) — 처리했으면 true, 아니면 false 를 돌려 브라우저 기본(스크롤)에 맡긴다.
     포커스가 본문이나 항목·탭 줄 안일 때만 걷는다. 메뉴가 열렸거나 방향키를 제 것으로 쓰는 부품이
     있는 화면에선 손대지 않는다. */
  function gridOf(el){var g=el&&el.parentElement;return g&&g.classList&&g.classList.contains('tilegrid')?g:null;}
  /* ← → 보기 전환(이슈 #1179) — 화면을 가르는 보기 칩 줄([data-tabs]: 간트·진단 …)이나 이슈 화면의 제목 탭 줄(`nav.wf-tabs`)에서 켜진 칸 앞·뒤 주소로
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
    var bs=document.querySelectorAll('[data-tabs], nav.wf-tabs'),bar=null;
    for(var i=0;i<bs.length&&!bar;i++)if(shown(bs[i]))bar=bs[i];
    if(!bar)return false;
    /* 이슈 화면의 탭 줄(#20619)은 옆으로 밀려 화면 밖인 탭도 센다 — 누르는 것으로 옮겨야 탭 기억(`flow_view.tab_fit`)이 따라온다 */
    var tabs=bar.matches('nav.wf-tabs'),
        cs=Array.prototype.filter.call(bar.querySelectorAll(tabs?'a[role=tab]':'a.chip[href]'),shown),on=-1;
    for(var j=0;j<cs.length;j++)if(tabs?cs[j].getAttribute('aria-selected')==='true':cs[j].classList.contains('on'))on=j;
    if(on<0)return false;
    var n=cs[on+(k==='ArrowRight'?1:-1)];
    if(!n)return false;   /* 끝 칩 — 키를 먹지 않고 브라우저에 흘린다 */
    if(tabs)n.click();else go(n.getAttribute('href'));
    return true;
  }
  /* 목록 ↔ 보기 칩 ↔ 위 탭 줄(이슈 #20485) — 첫 행에서 ↑ 는 보기 칩(`[data-tabs]`)의 켜진 칩, 칩에서 ↑ 는 위 탭 줄(이슈 화면 `.wf-tabs`, 다른
     화면은 하위 탭)의 켜진 탭이고 ↓ 로 되돌아온다. 한쪽이 없는 화면은 있는 쪽으로 간다. 보기 칩이 없고 거르기 칩만 있는 화면(결정)은 그 칩 줄이 칩
     자리다. 목록과 나란한 거르기 칩(filter)은 보기 칩 아래 줄로 친다. from 은 지금 자리, has 는 있는 자리 — 갈 데가 없으면 '' */
  function hop(from,k,has){
    var to=k==='ArrowUp'?{row:['chip','tab'],filter:['chip','tab'],chip:['tab']}[from]
                        :{tab:['chip','row'],chip:['row'],filter:['row']}[from];
    for(var i=0;to&&i<to.length;i++)if(has[to[i]])return to[i];
    return '';
  }
  var TOPTAB='.wf-tabs, .top + .chips';
  function bars(){
    var pick=function(q,not){
      var l=document.querySelectorAll(q);
      for(var i=0;i<l.length;i++){
        var on=!(not&&l[i].matches(not))&&shown(l[i])&&(l[i].querySelector('.chip.on, [role=tab][aria-selected="true"]')||
               (l[i].matches('.wf-tabs')&&l[i].querySelector('[role=tab]')));   /* 켜진 탭이 없는 화면도 첫 탭으로 닿는다 */
        if(on&&shown(on))return {el:l[i],on:on};
      }
      return null;
    };
    return {tab:pick(TOPTAB),chip:pick('[data-tabs]')||pick('.chips',TOPTAB)};
  }
  /* 켜진 칩·탭이나 첫 행으로 옮긴다. 옮겼으면 true. at 은 지금 자리의 요소 — 위로는 그 앞, 아래로는 그 뒤에 선 줄만 본다 */
  function hopFrom(from,k,at,rs){
    var b=bars(),up=k==='ArrowUp',side=up?2:4,i;   /* DOCUMENT_POSITION_PRECEDING · FOLLOWING */
    var ok=function(el){return !!(at.compareDocumentPosition(el)&side);};
    var row=-1,below=rs.filter(function(x){return ok(x.row);});
    i=firstVisible(below);if(i>=0)row=rs.indexOf(below[i]);
    var to=hop(from,k,{tab:b.tab&&ok(b.tab.el),chip:b.chip&&ok(b.chip.el),row:row>=0});
    if(!to)return false;
    if(to==='row')focusRow(rs,row);else b[to].on.focus();
    return true;
  }
  /* 이 자리(목록 칸이면 그 칸)의 첫 행인가 — 동작 판의 첫 항목은 아니다(판에서 목록 밖으로 새지 않는다) */
  function topRow(rs,i){
    var pn=paneOf(rs[i].row);
    if(pn&&pn.getAttribute('data-pane')!=='list')return false;
    return i===0||(!!pn&&paneOf(rs[i-1].row)!==pn);
  }
  function arrow(k){
    if(document.querySelector('details.rowmenu[open]')||document.querySelector(ARROW_OWN))return false;
    var a=document.activeElement,body=!a||a===document.body||a===document.documentElement;
    /* 결정 행의 묶음 라디오(이슈 #20794) — 라디오 묶음은 방향키로만 다른 보기에 닿는다. 행 걷기가 먹으면 키보드로 못 바꾼다 */
    if(a&&a.type==='radio'&&a.closest('.bund'))return false;
    var tab=a&&a.closest&&a.closest('.chips .chip');
    if((k==='ArrowUp'||k==='ArrowDown')&&a&&a.closest&&(tab||a.closest('.wf-tabs a'))){
      var bc=bars().chip;
      return hopFrom(a.closest(TOPTAB)?'tab':bc&&bc.el.contains(a)?'chip':'filter',k,a,rows());
    }
    if(tab){
      var cs=Array.prototype.filter.call(tab.parentElement.querySelectorAll('.chip'),shown),
          j=cs.indexOf(tab)+(k==='ArrowRight'?1:-1);
      if(j>=0&&j<cs.length)cs[j].focus();
      return true;
    }
    if(k==='ArrowLeft'&&talkBack())return true;   /* 대화 면 ← — 목록으로(#20252 판 4) */
    /* 대화 목록(이슈 #20544, web/plainrow.js) — ↑·↓ 는 행을 옮기고 열린 대화가 따라온다. ← 는 새 대화 칸에서 목록으로 */
    var pr=window.wdPlainRow;
    if(pr&&pr.arrow&&!layered()&&!inHScroll()&&!(a&&a.closest&&a.closest(TB_OWN))){
      if(k==='ArrowUp'||k==='ArrowDown'){if(pr.arrow(k==='ArrowDown'?1:-1))return true;}
      else if(k==='ArrowLeft'&&pr.left())return true;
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
      if(paneOf(it))return relKey(rs,i,k)||across(rs,i,k);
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
      if(d<0&&rs[0]&&rs[0].row===edge&&hopFrom('row',k,edge,rs))return true;   /* 격자가 화면의 첫 항목이면 위 칩·탭 줄로 */
      for(var e2=0;e2<rs.length;e2++)if(rs[e2].row===edge){focusRow(rs,e2+d);return true;}
      return true;
    }
    if(d<0&&topRow(rs,i)&&hopFrom('row',k,it,rs))return true;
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
  /* Ctrl+Enter — 데스크톱 셸의 칸 안에서만(#20156 받는 사람 시험). 항목의 Enter 가 주 링크를 누르듯 Ctrl+Enter 는 주 링크를 Ctrl+누름 해 셸이
     「뒤에 낱탭으로 열기」(판단 74·8)로 받는다 — 링크에 포커스가 있을 때 브라우저가 하는 일과 같다. 셸 밖(폰·브라우저 탭)은 그대로 둔다 */
  function enterBehind(){
    if(!document.documentElement.hasAttribute('data-wd-pane'))return false;
    var a=document.activeElement;
    if(!a||!a.matches||!a.matches(SELF))return false;
    var m=a.querySelector('[data-nav-main]')||(a.matches('.tilegrid > *')?null:linkOf(a));
    if(!m)return false;
    m.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,view:window,button:0,ctrlKey:true}));
    return true;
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
  /* 머리 줄의 단추가 서 있나 — 대화 집중 보기(이슈 #20741)는 머리를 통째로 걷지만 i·y 는 그대로 듣는다. 그때는 머리만 빼고 단추 제 꼴로 본다
     (좁아서 걷힌 단추는 여전히 없는 것이다) */
  function inHead(a){
    if(shown(a))return true;
    var h=window.wdTalkFocus&&wdTalkFocus.on()?a.closest('.hd'):null,e;
    if(!h)return false;
    for(e=a;e!==h;e=e.parentElement)if(e.hidden||getComputedStyle(e).display==='none')return false;
    return true;
  }
  /* i — 이슈의 정보 면 ↔ 대화 면(이슈 #20197). 머리 줄 면 전환(nav.faces)의 지금 면이 아닌 링크를 누른 것과 똑같다 — 폰 넘기기의
     location.replace·셸 칸 안 이동·정보 면 넘김 표지(#info)가 그 링크 길 그대로 산다. 면 전환이 없는 화면(코드 화면의 i 「구현」 등)은
     처리하지 않고 흘린다(false) */
  function faceSwitch(){
    var a=document.querySelector('nav.faces a:not([aria-current])');
    if(!a||!inHead(a))return false;
    if(window._palette)window._palette.run(a);else a.click();
    return true;
  }
  /* Esc — 펼친 편집을 닫고, 항목 안 다른 곳에 있던 포커스를 항목(대표 링크)으로 돌린다 */
  function escape(){
    if(document.querySelector('details.rowmenu[open]'))return false;   /* 메뉴는 rowmenu.js 가 닫는다 */
    var t=document.querySelector('input.edittog:checked');
    if(t){t.checked=false;t.dispatchEvent(new Event('change',{bubbles:true}));
      var lb=t.parentElement&&t.parentElement.querySelector('.pane.view label[for^="edittog"]');
      if(lb){if(!lb.hasAttribute('tabindex'))lb.setAttribute('tabindex','-1');lb.focus({preventScroll:true});}
      return true;}
    /* 작업 흐름의 동작 판 — 포커스가 어디 있든 닫고 그 행으로(이슈 #20145 판단 5) */
    if(window._wfPanel&&window._wfPanel.isOpen()){window._wfPanel.close(true);return true;}
    if(zenOn()){zen(false);return true;}
    var r=rowOf();
    /* 스스로 포커스를 받는 항목(타일)의 펼친 접이(펼친 배치 타일과 그 안 편집, #1078)도 편집이다 — 닫고 항목으로 */
    if(r&&r.row.matches(SELF)){
      var od=r.row.querySelectorAll('details[open]:not(.rowmenu)');
      if(od.length){Array.prototype.forEach.call(od,function(d){d.open=false;});r.link.focus({preventScroll:true});return true;}
    }
    /* 포커스가 실제로 옮겨졌을 때만 Esc 를 먹는다 — 행 자체가 대표 링크인데 tabindex 가 없으면(이슈 목록 행) focus() 가 조용히 실패하고,
       그걸 먹으면 아래 층(이슈 창 닫기 — web/issuewin.js `onListKey`)이 Esc 를 못 받는다(이슈 #20445) */
    var iw=window.wdIssueWin;
    if(iw&&iw.isOpen&&iw.isOpen())return false;   /* 이슈 창이 열려 있으면 행으로 초점 되돌리기는 층이 아니다 — Esc 는 창 닫기(web/issuewin.js)의 것 */
    if(r&&document.activeElement!==r.link){r.link.focus({preventScroll:true});if(document.activeElement===r.link)return true;}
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
  /* 대화 면은 제 집중 보기(이슈 #20741, web/talkfocus.js)를 부른다 — 머리와 바닥 칸이 그 문서의 것이라 html.zen 으로는 아무것도 안 걷힌다 */
  function talkFocus(){
    var pr=window.wdPlainRow;
    return window.wdTalkFocus||(pr&&pr.focus&&pr.focus())||null;      /* 대화 목록(이슈 #20544)은 열린 대화의 것 */
  }
  function zen(on){
    var h=document.documentElement,T=talkFocus();
    if(T&&(on||T.on()))T.set(on);
    if(T&&(on||!h.classList.contains('zen')))return;      /* 대화를 열기 전에 목록에서 켠 것은 여기서 함께 푼다 */
    if(on){h.classList.add('zen','navfold');}
    else{
      h.classList.remove('zen');
      var keep=false;try{keep=localStorage.getItem('wd.navfold')==='1';}catch(e){}
      if(!keep)h.classList.remove('navfold');
    }
    if(window._navfold)window._navfold.label();
  }
  function zenOn(){var T=talkFocus();return !!(T&&T.on())||document.documentElement.classList.contains('zen');}
  /* s — 데스크톱 상태 표시줄 펼침(#20109). 표시줄은 셸 문서의 것이라 맨 위 창에서 찾는다(칸 안 패널에서도 같은 창이다). 셸이 없는 폰과
     브라우저 탭에서는 null 이고 키를 막지 않는다. */
  function soloShell(){try{return !!window.top.wdDesk.solo;}catch(e){return false;}}
  function shellBar(){try{var b=window.top.wdDesk.bar;return b&&(!b.here||b.here())?b:null;}catch(e){return null;}}
  /* m — 상단 바 마킹 토글을 누른다(#1132). 토글이 없거나 `m` 이 제 것인 화면(`data-nokey` — 현황 성능 탭, #20163)이면 아무 일 없음. */
  function toggleMark(){var t=document.querySelector('.topmark:not([data-nokey])');if(t)t.click();}
  /* p — 머리의 「화면 보내기」를 누른다(#20110, `wdScreenSend.press`). 단추가 없는 화면, `p` 가 제 것인 화면(`data-nokey` — 관전의 변경 스트림),
     창이 밑에 깔릴 층이 떠 있는 동안은 흘린다. */
  function sendScreen(){
    return !!(document.querySelector('.topsend:not([data-nokey])')&&window.wdScreenSend&&window.wdScreenSend.press());
  }
  /* y — 머리의 「따로 열기」를 누른다(이슈 #20485). 링크 누름이라 창 크기·같은 이름 창 앞으로·막힌 창의 갈래가 그 단추 그대로다(web/popout.js).
     대화 면은 머리가 없어 자기 단추 「새 창으로 열기」(`a.tk-win`)를 누른다. 이슈 화면은 그 단추가 ⋯ 안의 항목이라(이슈 #20762) 접힌 채로
     누른다. 단추가 없거나 안 보이는 화면(설정에서 끔, 좁은 창·폰)과 대화창이 덮은 동안은 흘린다 */
  function inTools(a){var s=a.closest('details').querySelector('summary');return !!s&&shown(s)&&getComputedStyle(a).display!=='none';}
  function popOut(){
    var a=document.querySelector('a.toppop')||document.querySelector('a.tk-win'),m=a?null:document.querySelector('details.rowmenu a[data-popout]');
    if(!(a?inHead(a):m&&inTools(m))||document.querySelector('dialog[open]'))return false;
    (a||m).click();return true;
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
    var n=el.getAttribute('data-keyname')||(short?(a||t):(t||a));      /* 보이는 글이 사람의 글인 단추(흐름 끝의 내 글, #20883)는 하는 일을 따로 적는다 */
    if(!n){
      var c=el.cloneNode(true);
      /* 개수(메뉴 숫자 .mcnt — web/menucnt.js, .badge)도 뺀다 — 안 빼면 「결정 12 g u」처럼 개수가 이름에 섞인다 */
      Array.prototype.forEach.call(c.querySelectorAll('.msr,kbd,.mcnt,.mnew,.badge'),function(x){x.remove();});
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
    var t=kt(),ql=String(q||'').toLowerCase(),by={},out=[],hid={};
    function hit(r,g){return (r.k.join(' ')+' '+(r.or||[]).join(' ')+' '+r.d+' '+g).toLowerCase().indexOf(ql)>=0;}
    function one(r,ok){return {k:r.k,or:r.or||[],d:r.d+(!ok&&r.at?' · '+r.at:'')};}
    /* 이 화면 키가 가린 「어디서나」 글자(키 표 hides, 이슈 #20292) — 그 글자의 「어디서나」 줄은 이 화면에서 거짓이라 뺀다
       (Git 작업대의 p 는 「화면 보내기」가 아니라 Push 다) */
    var all=t.rows.slice();t.folds.forEach(function(f){all=all.concat(f.rows);});
    all.forEach(function(r){if(r.h&&r.h.length&&whenOk(r.w))r.h.forEach(function(c){hid[c]=1;});});
    function hidden(r){
      if(r.g!=='어디서나'&&r.w!=='bar')return false;
      /* 가린 글자의 Shift 짝(Shift+N 새 대화)도 함께 가린다 — 그 글자를 화면이 먹으면 Shift 판도 그 화면 것이다. Ctrl+N 처럼 다른 글쇠가 더 든
         줄은 화면이 안 먹으니 남긴다 */
      return [r.k,r.or||[]].some(function(ks){
        return ks.some(function(c){return hid[c];})||ks.length===2&&ks[0]==='Shift'&&!!hid[String(ks[1]).toLowerCase()];
      });
    }
    t.rows.forEach(function(r){
      var ok=whenOk(r.w);
      if(hidden(r))return;
      /* 상태 표시줄 줄(`s`)은 표에서 「칸과 묶음 — 그 밖」에 산다. 「한 화면씩」 창에도 그 줄이 서지만(이슈 #20485 4-4) 칸도 묶음도 없으니
         「화면 꼴」에 세운다 */
      var g=r.w==='bar'&&soloShell()?'화면 꼴':r.g;
      if(ql?!hit(r,g):!ok)return;
      (by[g]=by[g]||[]).push(one(r,ok));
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
      '<input type="search" placeholder="키·하는 일 필터" aria-label="단축키 필터" autocomplete="off"></label>'+
      '<button type="button" class="hkclose tipdown" aria-label="닫기" data-tip="닫기"><span class="msr" aria-hidden="true">close</span></button></header>'+
      '<div>'+helpBody('')+'</div>'+
      '<footer><span>이 화면에서 되는 키만 — 다른 화면의 키는 필터 칸에 쳐서 찾는다</span>'+
      '<a href="'+WDB+'/keys">전체 목록과 글자 바꾸기 — 단축키 화면</a></footer>';
    helpBack=document.activeElement;
    help.showModal();if(window.wdBack)window.wdBack.modal(help);      /* 폰의 뒤로는 이 창만 닫는다(이슈 #20682) */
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
     보이는 빠른등록 칸(옛 「지금」 화면의 할 일 입력)으로, 그것도 없으면 /issues#new(차례별 위에 판이 선다)로 간다 */
  function newIssue(){
    /* 「내가 할 일」 탭에서는 한 줄 담기 칸이 먼저다(이슈 #20152 판 2, 판단 25) — 보이는 칸이 있으면 그리 간다 */
    var ol=document.querySelector('[data-mol] [data-mol-text]');
    if(ol&&vis(ol)){ol.focus();return;}
    /* 새 이슈 창(이슈 #20485 판 2) — 창 주인 문서(셸·이 쪽)의 오른쪽 열 창. 열려 있으면 글 칸으로만 간다. 창 틀이 없으면 종전 길 */
    var sw=window.wdSecWin,of=document.querySelector('[data-new-issue]');      /* 그 화면이 채워 여는 질의 — 고객 화면의 `customer=<번호>` */
    if(sw&&sw.newIssue){sw.newIssue({origin:document.activeElement,how:'key',q:of?of.getAttribute('data-new-issue'):''});return;}
    if(!focusTitle())go(WDB+'/issues#new');
  }
  /* Shift+N — 새 대화(이슈 #20544 판단 3). 대화 화면이면(오른쪽 대화 칸 문서에서도) 쪽을 다시 싣지 않고 새 대화 칸의 글 칸으로, 아니면 /talk#new 로
     가서 거기서 글 칸에 커서가 선다(web/plainchat.js). 새 이슈 `n` 과 같은 자리의 짝이다.
     틀 속 문서에서 눌렀을 때는 틀마다 길이 다르다. 맨 위(window.top)까지 올라가며 처음 만나는 문서로 가른다:
       ① 대화 문서(`#pc`) — 쪽을 그대로 두고 새 대화 칸만 세운다.
       ② 탭 셸(`wdDesk.open` 이 있는 문서, 창 꼴 「탭」·「한 화면씩」) — 셸을 다시 읽지 않고 /talk 칸을 열거나(없으면) 그 칸으로 간다(`wdDesk.open`, 빠른 액션
          「새 대화」 링크와 같은 길). 셸을 새로 읽으면 다른 칸의 쓰던 글이 이탈 확인에 걸리고 칸 상태가 되살림에 맡겨진다.
       ③ 그 밖의 틀(폰 단계 껍데기·이슈 창) — 셸이 칸을 대신 받지 않으니 맨 위 문서를 /talk#new 로 보내 틀 바깥으로 나간다. */
  /* 탭 셸에서 새 대화 — 이미 열린 /talk 칸(가장 최근에 본 것)이 있으면 그 칸을 앞에 세워 그 칸의 새 대화 칸으로(쓰던 글이 든 채여도 새 칸을 안 연다),
     없거나 칸 창을 못 얻으면 링크 규칙(빠른 액션 「새 대화」와 같은 길)으로 /talk#new 를 연다 */
  function deskTalk(D,u){
    var T=D.tabs?D.tabs():[],t=null,i,win=null;
    for(i=0;i<T.length;i++)if(T[i].key==='/talk'&&(!t||(T[i].seen||0)>(t.seen||0)))t=T[i];
    if(t&&D.reveal)win=D.reveal(t.id);
    try{if(win&&win.wdPlain&&win.wdPlain.fresh&&win.document.getElementById('pc')){win.wdPlain.fresh();return;}}catch(e){}
    D.open(u,'link');
  }
  function newTalk(){
    var w=window,i,up=window,u=WDB+'/talk#new';
    for(i=0;i<8&&w;i++){
      try{
        if(w.wdPlain&&w.wdPlain.fresh&&w.document.getElementById('pc')){w.wdPlain.fresh();return;}
        if(w.wdDesk&&typeof w.wdDesk.open==='function'){deskTalk(w.wdDesk,u);return;}
      }catch(e){}
      up=w;
      if(w===w.top)break;
      w=w.parent&&w.parent!==w?w.parent:null;
    }
    /* 대화 문서도 셸도 없으면 맨 위 문서(칸·창 틀의 바깥)를 /talk 로 보낸다 — 틀 속 문서에서 눌러도 그 틀만 바뀌지 않게 */
    try{up.location.href=window.__off?window.__off(u):u;}catch(e){go(u);}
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
      if(!vis(t)&&window._wfUnfold)window._wfUnfold(t);   /* 폰에서 접힌 이슈 필터 칸은 편 뒤 본다(이슈 #20619) */
      if(vis(t)){t.focus();if(t.select)t.select();return true;}
    }
    return false;
  }
  /* f 의 둘째 길(#20301 판단 15) — 보이는 거르기 칸이 없고 대화 면이면 「이 대화에서 찾기」 판(web/talkfind.js `root.tkFind`). 그 밖은 아무 일 없음 */
  function talkFind(){
    var r=document.getElementById('sessionchat');
    if(!r||!r.tkFind||!r.tkFind.open)return false;
    r.tkFind.open(null);return true;
  }
  /* v — 흐름 끝의 내 글과 답을 펴고 접는다. 없으면 마지막 내 글로 가고, 다시 누르면 제자리(web/talkpair.js `root.tkPair`, #20883) */
  function talkPair(){
    var r=document.getElementById('sessionchat');
    return !!(r&&r.tkPair&&r.tkPair.key());
  }
  /* r — 이 화면에 지금 보이는 글 칸으로(#2345 판단 24). 대상은 표식(data-wd-compose)을 단 칸 셋뿐이다 — 작업 흐름 동작 판의
     「댓글·결정」, 이슈 상세 「댓글·결정 기록」, 대화 면 「세션에 보낼 글」. 작업 흐름의 목록 행에서는 그 행의 동작 판을 열고 그 칸으로
     간다(이슈 #20145). 잠긴 칸(disabled)은 건너뛴다. 들어오기 전 자리는 키 바탕(kbdbase.js)이 기억해 Esc 가 그리로 돌린다(동작 판의 칸은
     Esc 가 판을 닫는다 — flow.js). 보이는 칸이 없으면 상태 줄 — 판이 닫힌 목록 화면이면 이슈를 열면 칸이 있다고 잇는다(판단 40). */
  function compose(){
    var T=talkFocus();
    if(T&&T.on()){T.leave('write');if(T===window.wdTalkFocus)return true;}
    if(window.wdPlainRow&&window.wdPlainRow.write&&window.wdPlainRow.write())return true;   /* 대화 목록(이슈 #20544) — 열린 대화의 글 칸 */
    var r=rowOf();
    /* 「내가 할 일」 탭(이슈 #20152 판 1) — 포커스한 행이나 고른 행(.sel)의 메모를 펴고 그 글 칸으로(web/minememo.js). 다른 탭은 판의 기록 칸 그대로 */
    if(window._mineWrite&&document.querySelector('[data-mine-board]')){
      var mr=(r&&r.row.closest('[data-mine-iid]'))||document.querySelector('[data-pane=list] .sel[data-mine-iid]');
      if(mr&&window._mineWrite(mr))return true;
    }
    if(r&&intoPanel(r.row,toCompose))return true;
    return toCompose();
  }
  /* h·l — 「내가 할 일」 가로 보기에서 포커스한 행이나 고른 행(.sel)을 옆 칸으로(이슈 #20152 r2 판단 21, web/minedrag.js `_mineSide`).
     가로가 아니거나 그 탭이 아니면 false — 키를 막지 않는다 */
  function mineSide(d){
    if(!window._mineSide)return false;
    var r=rowOf(),mr=(r&&r.row.closest('[data-mine-iid]'))||document.querySelector('[data-pane=list] .sel[data-mine-iid]');
    return !!mr&&window._mineSide(mr,d);
  }
  function toCompose(){
    var cs=document.querySelectorAll('[data-wd-compose]');
    for(var i=0;i<cs.length;i++){
      /* 동작 판의 기록 칸은 접힌 줄(「기록 쓰기」) 안이다 — 펴고 들어간다 */
      var f=cs[i].closest('details[data-wf-fold]');
      if(f&&!f.open&&shown(f))f.open=true;
      var to=cs[i];
      /* 「기록 쓰기」에서 다른 탭을 고른 채면 그 탭의 칸으로 — 쓰던 글 그대로(이슈 #20621) */
      if(f&&f.open&&!shown(to))to=[].filter.call(f.querySelectorAll('textarea,input[type=text]'),shown)[0]||to;
      if(!to.disabled&&shown(to)){to.focus();return true;}
    }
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
    /* 고정 글자(`ui.HOTKEY_FIXED`, 이슈 #20179 판 4 작업 7) — 화면으로 가지 않고 그 자리에서 판을 연다. `g r` = 보는 저장소 고르개(web/scope.js).
       칸 글자보다 먼저 본다 — 이 글자는 칸에 줄 수 없다(hotkeys.validate) */
    if(c==='r'&&window.wdScope){used('g:r');G.cancel();window.wdScope.open();return;}
    var a=panelFrame()?null:document.querySelector('a.ditem[data-hk="'+c+'"]');
    if(!a){
      /* 메뉴에서 빠진 칸이 놓은 글자(키 스크립트 data-hk-old, #20145 판 2 판단 22 — 「지금」의 h 는 이슈로). 그 글자를 가진
         칸이 있으면 위에서 그 칸으로 갔다 — 사람이 다른 칸에 준 글자가 먼저다. */
      /* 조수 글자(`9`)도 이 표에 든다(이슈 #20278) — 메뉴에서 조수 칸을 숨겨도 머리 「조수」 단추의 키는 듣는다. 창·칸 속 문서면 부모의 누름
         규칙이 먼저 받는다(그 문서를 조수 화면으로 옮기지 않게). */
      if(upClaim(c))return;
      var old=hkOld()[c];
      if(typeof old==='string'&&old){
        used(goKey({href:old}));G.cancel();
        if(!(window.wdSec&&window.wdSec.claim(old)))go(old);
        return;
      }
      status(missText(key,c));return;
    }
    used(goKey(a));
    G.cancel();   /* 화면을 떠나면 유예 중인 답은 버린다(판단 32) — 새 탭으로 가도 같다 */
    /* 드로어 바로가기(target=_blank, 이슈 #1015)는 새 탭 — 관제소 탭을 갈아 치우지 않는다.
       keydown 은 사용자 동작이라 팝업 차단에 안 걸린다. */
    if(a.target==='_blank'){ if(!(window.wdPopout&&window.wdPopout.follow(a)))window.open(a.href,'_blank','noopener'); }          /* 관제소 화면이면 누름처럼 따로 창(이슈 #20665) */
    else if(!(window.wdSec&&window.wdSec.claim(a.href)))go(a.href);   /* 조수(`/secretary`)는 누름 규칙 하나가 받는다(web/secretary.js) */
  }
  /* 메뉴 없는 창 속 문서(조수 창의 대화 — 이슈 #20243 판 2)의 g+글자 — 같은 출처 부모의 메뉴 줄이 조수(`/secretary`)면 부모의 누름 규칙이
     받는다(창을 닫는다). 다른 줄은 부모를 옮기지 않는다 — 「갈 화면 없음」 그대로 */
  function upClaim(c){
    try{
      var p=window.parent;if(!p||p===window||!p.wdSec||!p.wdSec.claim)return false;
      var a=p.document.querySelector('a.ditem[data-hk="'+c+'"]');
      /* 부모 메뉴에도 조수 칸이 없으면(숨김) 이 문서 키 표의 주소로 묻는다 — 조수가 아닌 주소는 claim 이 거절한다 */
      var h=a?a.href:hkOld()[c];
      return typeof h==='string'&&!!h&&p.wdSec.claim(h);
    }catch(e){return false;}
  }
  /* `chrome=0` iframe(알림 판 — 조수 창 `secwin=1` 은 서버가 숨은 틀을 안 싣는다)은 숨은 틀(`#slot-hk`)이 있어도 쓰지 않는다 — 그 틀은
     최상위 따로 창 몫이다(이슈 #20297). 칸 iframe(`wdslot`)은 `chrome=0` 이 아니라 그대로 쓴다 */
  function panelFrame(){
    try{
      if(window.top===window)return false;
      var q=new URLSearchParams(location.search);
      return q.get('chrome')==='0'&&q.get('secwin')!=='1';
    }catch(e){return false;}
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
  /* 놓은 글자 → 주소(서버가 ui.addr 로 지은 JSON). 깨졌거나 없으면 빈 표 */
  var oldMap=null;
  function hkOld(){
    if(oldMap)return oldMap;
    oldMap={};
    try{var o=JSON.parse((me&&me.getAttribute&&me.getAttribute('data-hk-old'))||'{}');if(o&&typeof o==='object')oldMap=o;}catch(_){}
    return oldMap;
  }
  var ptrKind='',pbox=null,pT=null,pL=null,PROMO_MS=4000;
  /* today() 는 위 키 사용 날(#2346)의 것을 같이 쓴다 */
  function promoSeen(k){try{var m=JSON.parse(localStorage.getItem('wd.hkpromo')||'{}');return !!m&&m[k]===today();}catch(_){return false;}}
  function promoMark(k){
    try{
      var m=JSON.parse(localStorage.getItem('wd.hkpromo')||'{}')||{},t=today(),o={};
      for(var x in m)if(m[x]===t)o[x]=t;
      o[k]=t;localStorage.setItem('wd.hkpromo',JSON.stringify(o));
    }catch(_){}
  }
  /* 알림이 글 칸(`data-wd-compose` 의 폼, 같은 출처 iframe 안의 것까지)이나 집중 보기의 아래 줄, `data-wd-foot` 줄을 덮으면 그 위로 올린다 → 화면 바닥에서 띄울 px, 안 덮거나 올릴 자리가 없으면 0(CSS 의
     바닥 자리) */
  function promoLift(box,forms,h){
    var top=h;
    forms.forEach(function(f){if(f.right>box.left&&f.left<box.right&&f.bottom>box.top&&f.top<box.bottom)top=Math.min(top,f.top);});
    return top<h&&top-8>=box.bottom-box.top?Math.round(h-top+8):0;
  }
  function promoForms(doc,dx,dy){
    var out=[];
    function each(sel,fn){Array.prototype.forEach.call(doc.querySelectorAll(sel),fn);}
    each('[data-wd-compose]',function(t){
      var r=(t.closest('form')||t).getBoundingClientRect();
      if(r.height>window.innerHeight*0.4)r=t.getBoundingClientRect();      /* 글 칸이 든 큰 폼(새 이슈 화면)은 글 칸만 피한다 */
      if(r.width&&r.height)out.push({left:r.left+dx,right:r.right+dx,top:r.top+dy,bottom:r.bottom+dy});
    });
    /* 대화 집중 보기의 아래 줄(이슈 #20741)은 부르는 결정을, `data-wd-foot` 줄(「아이디어」의 고른 것 줄, 이슈 #20744)은 읽을 계정을 말한다 */
    each('.tk-fln,[data-wd-foot]',function(t){
      var r=t.getBoundingClientRect();
      if(r.width&&r.height)out.push({left:r.left+dx,right:r.right+dx,top:r.top+dy,bottom:r.bottom+dy});
    });
    each('iframe',function(f){
      var r=f.getBoundingClientRect(),d=null;
      if(!r.width||!r.height)return;
      try{d=f.contentDocument;}catch(_){}
      if(d)out=out.concat(promoForms(d,r.left+dx,r.top+dy));
    });
    return out;
  }
  function promoPlace(){
    if(!pbox||pbox.hidden)return;
    pbox.style.bottom='';
    var b=promoLift(pbox.getBoundingClientRect(),promoForms(document,0,0),window.innerHeight);
    if(b)pbox.style.bottom=b+'px';
  }
  /* 이 문서가 든 틀(iframe)의 표식 — 맨 위 문서면 ''. 누른 문서만 다음 화면에서 알림을 잇게 한다: 목록 문서와 그 안의 대화 칸은 같은 sessionStorage 를
     읽어 둘 다 세우고 있었다(이슈 #20544). 틀 요소는 그 안의 문서가 바뀌어도 남는다 */
  function promoSeat(set){
    var f=null;
    try{f=window.frameElement;}catch(_){}
    if(!f)return window.parent===window?'':'?';
    if(set)f.__hkpromo=set;
    return f.__hkpromo||'?';
  }
  function promoOff(){
    if(pT){clearTimeout(pT);pT=null;}
    if(pL){clearInterval(pL);pL=null;}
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
    promoPlace();
    if(!pL)pL=setInterval(promoPlace,250);      /* 글 칸은 알림보다 늦게 서기도 한다(대화 칸 iframe) */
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
      try{sessionStorage.setItem('wd.hkpromo.now',JSON.stringify({k:k.key,n:nm,t:Date.now(),f:promoSeat(Date.now()+'.'+Math.random())}));}catch(_){}
      promoShow(k.key,nm,PROMO_MS);
      return;
    }
  },true);
  if(promoOn){
    try{
      var pn=JSON.parse(sessionStorage.getItem('wd.hkpromo.now')||'null'),left=pn?PROMO_MS-(Date.now()-pn.t):0;
      if(left>0){if((pn.f||'')===promoSeat()&&document.body)promoShow(String(pn.k),String(pn.n),left);}      /* 다른 문서에서 누른 것이면 그 문서가 잇는다 */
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
     링크·머리의 검색 단추(a.topsearch)와 메뉴 단추(label.topmenu)·이슈 면 전환의 정보·대화 탭(nav.faces a, #20197)을 더한 것이고, 목록 행 자체(rowEntry 가 잡는 행과 그 대표
     링크)는 뺀다 — 행 안 단추는 받는다. 보임은 palette visible 에 더해 뷰포트 안이고 그 자리 가운데에서 맨 위인 것만 — 레일
     스크롤 상자 밖으로 밀린 칸·sticky 바닥 줄·머리 밑에 깔린 칸에 표지가 뜨지 않게. 글자는 늘 40칸 기준으로
     지어 차례대로 준다: 레일 → 머리 → 동작 판 밖 본문 → 판의 글 칸·그 폼 단추 → 판의 채운 단추·대화 열기 → 판 나머지. 늘 있는 자리의
     글자가 내용(결정 수 등)에 밀리지 않게(판단 12, 시안 확인 30) — 채운 단추는 결정이 있으면 결정마다 서므로 글 칸 뒤다(이슈 #20145).
     스크롤·창 크기·클릭이면 거둔다. */
  var HINT_CHARS='sadfjklewcmpgh',HINT_HEADS='uiontrvbxzyq',HINT_SLOTS=40,
      HINT_MORE='input[type=search], input[type=text], textarea, a.ditem, a.drfoot, a.chip, .ib, a.topsearch, label.topmenu, a[data-pl], nav.faces a, nav.wf-tabs a',
      /* 나머지 누를 것(이슈 #20799) — 링크·고르기 칸·체크박스·제 손으로 포커스를 받는 것. 표지는 앞 대상이 안 쓰는 머리글자(HINT_HEADS)로 시작하는
         두 글자라 앞 대상의 글자가 안 밀리고, 수가 많아도 길어지지 않는다.
         셸(칸 문서의 부모)의 레일·탭 줄·표시줄·조수 창 머리도 여기 든다 — 칸 안에서 `;` 한 번이면 창 전체에 닿는다 */
      HINT_REST='a[href], select, input:not([type=hidden]), audio[controls], video[controls], [contenteditable]:not([contenteditable=false]), [tabindex]:not([tabindex="-1"])';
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
  /* 나머지 대상의 글자 — 머리글자 열둘 × 글자 열넷. 168 을 넘으면 모두 한 글자 더 길게(앞자리가 겹치지 않게 한 길이로 맞춘다) */
  function restLabels(n){
    var h=HINT_HEADS.split(''),c=HINT_CHARS.split(''),out=[],i,j,k;
    for(i=0;i<h.length;i++)for(j=0;j<c.length;j++){
      if(n<=h.length*c.length)out.push(h[i]+c[j]);
      else for(k=0;k<c.length;k++)out.push(h[i]+c[j]+c[k]);
    }
    return out.slice(0,n);
  }
  var hints=null,typed='',hintRestAt=0;
  /* 누르는 자리 — 숨은 칸(체크박스·파일·날짜)은 그 이름표가 그려진다 */
  function hintBox(el){
    if(el.tagName!=='INPUT')return el;
    var r=el.getBoundingClientRect();
    if(r.width>=4&&r.height>=4&&(r.bottom<=0||r.top>=el.ownerDocument.defaultView.innerHeight||getComputedStyle(el).opacity!=='0'))return el;
    return [].filter.call(el.labels||[],function(x){return x.getClientRects().length;})[0]||el;
  }
  /* 창 밖인 것을 먼저 거른다 — 설정처럼 누를 것이 수백인 화면에서 보이나(`visible`)와 맨 위인가를 다 물으면 1초가 든다 */
  function hintNear(b,win){
    var r=b.getBoundingClientRect();
    return r.width>0&&r.height>0&&r.bottom>0&&r.top<win.innerHeight&&r.right>0&&r.left<win.innerWidth;
  }
  function hintSeen(el,win){
    /* 줄이 넘어간 링크는 온 상자의 가운데가 빈 자리일 수 있다 — 줄마다 본다. 보이는 첫 줄의 자리를 돌려준다 */
    var b=hintBox(el),rs=b.getClientRects(),W=win.innerWidth,H=win.innerHeight,d=el.ownerDocument;
    for(var i=0;i<rs.length;i++){
      var r=rs[i];
      if(!r.width||!r.height||r.bottom<=0||r.top>=H||r.right<=0||r.left>=W)continue;
      var t=d.elementFromPoint((Math.max(r.left,0)+Math.min(r.right,W))/2,(Math.max(r.top,0)+Math.min(r.bottom,H))/2);
      if(t&&(t===b||b.contains(t)||t===el))return r;
    }
    return null;
  }
  /* 나머지 가운데 표지를 받을 것 — 목록 행의 것은 뺀다(행은 j·k 로 가고 행 안은 거기서 Tab 이다). 이름표·접이 머리 안의 것은 그 단추가 이미 받는다 */
  function hintRest(el){
    if(el.matches('html,body,iframe,dialog,main')||el.closest('[inert]')||rowHolding(el))return false;
    var up=el.parentElement&&el.parentElement.closest('button,summary,a[href]');
    return !up&&(el.tagName==='INPUT'||getComputedStyle(el).opacity!=='0');      /* 올리거나 초점이 서야 드러나는 것에는 빈 자리에 표지가 서지 않게 */
  }
  /* 셸 문서 — 이 문서가 셸의 칸(또는 조수 창 속)이면 그 셸의 창. 다른 출처나 셸이 아니면 null */
  function hintShell(){
    try{var p=window.parent;return p&&p!==window&&p.document.body.classList.contains('desk')?p:null;}catch(x){return null;}
  }
  function hintTargets(){
    var pal=window._palette;if(!pal)return [];
    var dp=document.querySelector('[data-pane=detail]'),cm=dp&&dp.querySelector('[data-wd-compose]'),cf=cm&&cm.form,
        bins=[[],[],[],[],[],[],[],[]],first=pal.act+', '+HINT_MORE;
    Array.prototype.forEach.call(document.querySelectorAll(first+', '+HINT_REST),function(el){
      if(el.disabled)return;
      var bx=hintBox(el);
      if(!hintNear(bx,window)||!pal.visible(bx)||!hintSeen(el,window))return;
      if(!el.matches(first)){if(hintRest(el))bins[6].push(el);return;}
      var rw=rowHolding(el),pn=!!dp&&dp.contains(el);            /* 동작 판의 줄은 그 자체가 항목이지만 단추다 */
      if(rw&&!pn&&(rw===el||rowEntry(rw).link===el))return;
      var k=el.closest('aside.drawer')?0:el.closest('.top')?1:!pn?2:
            (el===cm||(cf&&cf.contains(el)))?3:el.matches('[data-wf-pri], [data-pl="talk"]')?4:5;
      bins[k].push(el);
    });
    var sh=hintShell();
    if(sh)Array.prototype.forEach.call(sh.document.querySelectorAll(first+', '+HINT_REST),function(el){
      if(!el.disabled&&hintNear(hintBox(el),sh)&&pal.visible(hintBox(el))&&hintSeen(el,sh)&&hintRest(el))bins[7].push(el);
    });
    var out=bins[0].concat(bins[1],bins[2],bins[3],bins[4],bins[5]);
    hintRestAt=out.length;
    return out.concat(bins[6],bins[7]);
  }
  function hintsOff(){
    if(!hints)return;
    hints.forEach(function(h){if(h.node.parentNode)h.node.parentNode.removeChild(h.node);});
    hints=null;typed='';document.body.classList.remove('hinting');
    var sh=hintShell();if(sh&&sh.wdHintSweep)sh.wdHintSweep(true);
    statusOff();G.paint();
  }
  function showHints(){
    hintsOff();
    var sh=hintShell();if(sh&&sh.wdHintSweep)sh.wdHintSweep(true);
    var els=hintTargets();if(!els.length)return;
    var ls=labels(hintRestAt).concat(restLabels(els.length-hintRestAt));
    /* 재기와 그리기를 섞지 않는다 — 표지 하나마다 붙이고 재면 그때마다 온 화면의 자리를 다시 잡아, 설정에서 표지 60개에 몇 초가 든다(이슈 #20799) */
    var rs=els.map(function(el){return hintSeen(el,el.ownerDocument.defaultView)||hintBox(el).getBoundingClientRect();});
    document.body.classList.add('hinting');if(sh)sh.document.body.classList.add('hinting');
    var ds=els.map(function(el,i){
      var d=el.ownerDocument.createElement('span');
      d.className='hkhint';d.setAttribute('aria-hidden','true');d.textContent=ls[i];
      el.ownerDocument.body.appendChild(d);
      return d;
    }),wh=ds.map(function(d){return [d.offsetWidth,d.offsetHeight];});
    hints=[];
    els.forEach(function(el,i){
      var d=ds[i],r=rs[i],W=el.ownerDocument.defaultView.innerWidth,w=wh[i][0],x=r.left-6,y=r.top-10;
      /* 레일 칸은 오른쪽 끝 — 「g i」 글자가 서던 자리(표지 동안 그 글자는 숨는다) */
      if(el.matches('a.ditem, .drfoot')&&el.closest('aside.drawer')){x=r.right-w-8;y=r.top+(r.height-wh[i][1])/2;}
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
    var D=el.ownerDocument,tick=/^(checkbox|radio)$/.test(el.type||'')&&el.tagName==='INPUT';
    if(!tick&&el.matches('input:not([type=submit]):not([type=button]):not([type=file]),textarea,select,audio,video,[contenteditable],[role=separator],[role=slider]')){el.focus();return;}
    if(!el.matches('a[href],button,summary,label'))el.focus({preventScroll:true});
    if(D!==document){if(D.contains(el))el.click();return;}      /* 셸의 것 — palette.run 은 제 문서의 것만 누른다 */
    if(window._palette)window._palette.run(el);
  }
  window.addEventListener('scroll',hintsOff,true);
  window.addEventListener('resize',hintsOff);
  window.addEventListener('blur',hintsOff);      /* 초점이 셸이나 다른 칸으로 갔다 — 남은 표지는 글자를 못 받는다 */
  document.addEventListener('pointerdown',hintsOff,true);
  K0.hintsOff=hintsOff;                           /* 셸이 제 누름·굴림에 부른다(web/desk.js `wdHintSweep`) */
  /* g 글자 표(#2345 판단 4·5·31·48) — g 뒤 0.4초 안에 다음 글자가 없으면 화면 가운데 위에 뜬다(막 없음). 뜬 뒤에는 시간 제한이
     없다 — Esc·글자로만 닫힌다(WCAG 2.2.1). 재료는 드로어 DOM 이다(목록을 두 곳에 두지 않는다 — 폰 시트 sheet.js 와 같은 까닭,
     ESQD-141): aside.drawer 의 직계 자식 차례로 .dsect 가 묶음을 열고(이름은 그 글자 — 아이콘 글자는 뺀다), 첫 .dsect 앞 칸은
     접힌 메뉴(html.team·html.mine)면 「내 메뉴」, 아니면 첫 묶음에 든다. 「내 메뉴 고치기」([data-edit])와 검색(/search — g 글자가
     없다)은 뺀다. 새 탭 칸(target=_blank)은 「바로가기 — 새 탭」 한 묶음. data-hk 가 없는 칸은 「글자 없음」으로 흐리게 —
     까닭(공장값을 누가 쓰나)은 서버가 그리는 /keys 에만 있다(판단 48). 세 칸 나눔은 CSS(columns)가 한다. */
  function textOf(el){var s='';for(var n=el.firstChild;n;n=n.nextSibling)if(n.nodeType===3)s+=n.nodeValue;return s.trim();}
  /* 화면 줄 이름 — 드로어 줄은 이름을 `span.dlb` 가 싼다(이슈 #20485 두 줄 접기). 없으면(바깥 링크) 글 마디 */
  function nameOf(el){var l=el.querySelector('.dlb');return l?l.textContent.trim():textOf(el);}
  function whichHtml(){
    var dr=document.querySelector('aside.drawer');if(!dr)return '';
    var root=document.documentElement,folded=root.classList.contains('team')||root.classList.contains('mine');
    var secs=[],cur=null,head=[],ext=[];
    Array.prototype.forEach.call(dr.children,function(el){
      if(el.classList.contains('ritem'))el=el.querySelector('a.ditem')||el;     /* 지금 줄 싸개(이슈 #20485 판단 29) — 그 안 줄 */
      if(el.classList.contains('dsect')){cur={name:textOf(el),items:[]};secs.push(cur);return;}
      if(!el.matches('a.ditem')||el.hasAttribute('data-edit'))return;
      if(/\/search$/.test(el.getAttribute('href')||''))return;
      var it={k:el.getAttribute('data-hk')||'',lb:nameOf(el),on:el.classList.contains('on')};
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
  /* 글자 크기 한 단계(#20317 판 2 작업 5, 판단 15·16·28) — 관제소 모든 화면의 보기 값(`web/view.js` `wdView`)을 바꾸고 알약
     「글자 nn% · 모든 화면」을 띄운다. 대화 면이면 그 면 손잡이(`web/talkzoom.js` `talkZoom.step` — 흐름 읽던 줄을 지키고 알약은 그 면
     `.tk-zind` 자리)로, 아니면 `wdView.bump`(본문 칸 위 알약). 글 칸·수정 키·한글 조합은 이 함수에 닿기 전에 걸렀다(위 듣개).
     Ctrl/Cmd+± 는 브라우저 확대 그대로다(판단 16). 이 스크립트가 실리지 않으면(단축키 끔) 키도 없다 */
  function fontKey(d){
    var tz=window.talkZoom;
    if(tz&&typeof tz.step==='function'){tz.step(d,true);return true;}
    var w=window.wdView;
    if(w&&typeof w.bump==='function'){w.bump(d);return true;}
    return false;
  }
  /* 대화 줄 간격 한 단계(이슈 #20662) — Alt+= · Alt++ · Alt+-(숫자판 포함). 대화가 보이는 문서에서만 받는다: 대화 면, 대화 목록(옆 칸 대화가 `storage`
     로 따라온다), 이슈 창이 열린 목록. 다른 화면은 바뀐 것이 안 보여 흘린다. 자판 배열과 한글 상태에 안 흔들리게 `e.code` 로 읽는다. 글 칸에서도
     받는다 — 답을 읽을 때 커서는 대개 작성 칸에 있다. 맥은 글 칸의 Option+- 가 글자(–)라 비킨다 */
  var GAP_KEY={Equal:1,NumpadAdd:1,Minus:-1,NumpadSubtract:-1};
  function gapKey(e,editing){
    var d=GAP_KEY[e.code],w=window.wdView,iw=window.wdIssueWin;
    if(!d||!e.altKey||e.ctrlKey||e.metaKey||!w||typeof w.bumpGap!=='function')return false;
    if(!window.talkZoom&&!(window.wdPlainRow&&window.wdPlainRow.step)&&!(iw&&iw.isOpen&&iw.isOpen()))return false;
    if(editing&&/Mac/.test(navigator.platform||''))return false;
    w.bumpGap(d);return true;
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
          if(hc.length===1&&(HINT_CHARS+HINT_HEADS).indexOf(hc)>=0)hintKey(hc);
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
        else if(!editing&&!pend&&!e.shiftKey&&enterBehind())e.preventDefault();
        return;
      }
      if(e.key==='Escape'&&!mod&&!e.altKey){
        if(editing)return;   /* 칸에서 나와 들어오기 전 자리로 — kbdbase.js 가 먼저 했다(판단 26) */
        if(pend){e.preventDefault();disarm();return;}   /* 먹었다고 알린다 — 잠시 보기 Esc(web/scope.js)가 비켜 간다 */
        if(escape())e.preventDefault();
        return;
      }
      /* 순서 키(#780 D9) — 포커스가 순서 컨테이너 행 안이면 Alt+↑/↓ 한 칸, Alt+Shift+↑/↓ 구획 끝 */
      if(e.altKey&&!mod&&(e.key==='ArrowUp'||e.key==='ArrowDown')){
        if(editing)return;
        var rw=el&&el.closest&&el.closest('[data-reorder] .row[data-rid]'),
            dir=e.key==='ArrowUp'?(e.shiftKey?'top':'up'):(e.shiftKey?'bottom':'down');
        if(rw&&window._reorder){
          e.preventDefault();
          window._reorder.move(rw,dir);
        }
        /* 이슈 목록 고정 행(#20361) — 고정 묶음 안에서만 옮긴다(web/pinsort.js) */
        var pr=!rw&&el&&el.closest&&el.closest('[data-pinsort] [data-pin-iid]');
        if(pr&&window._pinsort&&window._pinsort.move){
          e.preventDefault();
          window._pinsort.move(pr,dir);
        }
        return;
      }
      if(gapKey(e,editing)){e.preventDefault();return;}
      if(editing||mod||e.altKey)return;
      /* Home/End(#2345 판단 9) — 행에 포커스가 있을 때만 그 자리(2단 화면이면 목록·상세 칸 안) 첫·끝 행으로. 본문 포커스면
         브라우저 그대로(맨 위·맨 아래 스크롤). 행 메뉴(rowmenu.js 가 Home/End 를 받는다)·방향키 부품 화면은 손대지 않는다. */
      if(!pend&&!e.shiftKey&&(e.key==='Home'||e.key==='End')){
        if(document.querySelector('details.rowmenu[open]')||document.querySelector(ARROW_OWN))return;
        var hr=rows(),hi=cur(hr);
        if(hi<0)return;
        var hp=paneOf(hr[hi].row),hs=hr.filter(function(x){return paneOf(x.row)===hp;});
        /* j/k 로 끝까지 간 것과 같은 자리(#2369) — 끝 항목이 패널 없는 손잡이(「나머지 N건」)면 j 는 그 앞 마지막 이슈 행을 거쳐 닿아
           .sel(동작 판이 열려 있으면 flow.js 가 행 포커스로 단다)이 그 행에 남는다. 바로 뛰면 .sel 이 출발 행에 남아 포커스와 갈리므로 그 행을 먼저 거친다.
           출발 행과 끝 사이에 거칠 행이 없으면 j 처럼 .sel 은 그대로다. */
        var ht=e.key==='Home'?0:hs.length-1,hd=e.key==='Home'?1:-1,h0=hs.indexOf(hr[hi]);
        if(h0!==ht&&!panelRow(hs[ht].row))for(var q=ht+hd;q!==h0&&q>=0&&q<hs.length;q+=hd)if(panelRow(hs[q].row)){focusRow(hs,q);break;}
        e.preventDefault();focusRow(hs,ht);return;}
      if(!pend&&!e.shiftKey&&/^Arrow(Up|Down|Left|Right)$/.test(e.key)){
        arrowRep=!!e.repeat;
        if(arrow(e.key))e.preventDefault();
        else if(e.key==='ArrowLeft'&&!e.shiftKey&&paneLeft())e.preventDefault();   /* 더 가까운 뜻이 없으면 이슈 창 닫기(#20445) */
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
      /* Shift+N — 새 대화(이슈 #20544 판단 3). 코드 화면의 걸린 줄 이전(blob.js)이 먼저 먹는다(`defaultPrevented`) */
      if(c==='n'&&e.shiftKey){e.preventDefault();newTalk();return;}
      switch(c){
        case 'g':e.preventDefault();arm();break;
        /* j·k — 이슈 창이 열려 있으면 다음·이전 이슈(이슈 #20445 판 1, 목록 문서의 한 주인은 이 층), 아니면 행 이동. 표지 문서(`html.iw-doc`)의
           j·k 는 web/issuewin.js 가 받는다 — 그 문서에서는 행 이동도 하지 않는다 */
        case 'j':case 'k':
          /* 대화 목록(이슈 #20544) — 목록 문서는 행을 옮기고(열린 대화가 따라온다), 옆 칸 문서는 부모에 옆 대화를 부탁한다 */
          var pr=window.wdPlainRow,po=window.wdPlainOps;
          if((pr&&pr.step)||(po&&po.framed)){
            e.preventDefault();if(layered())break;
            if(pr&&pr.step)pr.step(c==='j'?1:-1);else po.send(c==='j'?'next':'prev');
            break;
          }
          if(document.documentElement.classList.contains('iw-doc'))break;
          var iw=window.wdIssueWin;
          if(iw&&iw.isOpen&&iw.isOpen()){e.preventDefault();iw.step(c==='j'?1:-1);break;}
          e.preventDefault();move(c==='j'?1:-1);break;
        case 'x':e.preventDefault();quickdone();break;
        case '.':e.preventDefault();menu();break;
        case 'n':e.preventDefault();newIssue();break;
        case '/':e.preventDefault();if(!focusSearch())openSearch();break;   /* 보이는 찾기 칸이 없으면 검색 창(#1409 결정 2) */
        case 't':e.preventDefault();if(!focusTree())pinKey();break;   /* /code 트리 필터(#717), 이슈 목록·대화 면은 고정·고정 풀기(#20252 판 4) — 둘 다 없으면 아무 일 없음 */
        case 'f':e.preventDefault();if(!focusFind())talkFind();break;   /* 이 화면의 거르기 칸(#2345 판단 22, 코드 블롭은 파일 안 찾기 #717) — 없으면 대화 면은 찾기 판(#20301 판단 15) */
        /* 글 칸(#2345 판단 24) — 코드 화면의 r 은 사용처(annot.js, 판단 34)라 막지 않고 흘린다 */
        case 'r':if(document.querySelector('.code > .l'))break;e.preventDefault();compose();break;
        case ';':e.preventDefault();showHints();break;   /* 표지(#2345 판단 11) — 키가 없는 단추를 글자로 누른다 */
        case 'c':e.preventDefault();codeTrayAdd();break;   /* /code 코멘트 바구니에 담기(#746) — 없으면 아무 일 없음 */
        case 'e':e.preventDefault();edit();break;
        case 'p':if(sendScreen())e.preventDefault();break;   /* 화면 보내기(#20110) */
        case 'm':e.preventDefault();toggleMark();break;   /* 화면 마킹 켜고 끄기(#1132) — 토글은 mark.js 가 쥔다 */
        /* 메뉴 접기·펴기(#1179). 처리했을 때만 막는다 — 코드 화면에서 먼저 막으면 annot.js 가 defaultPrevented 를 보고 줄 blame 을 버린다 */
        case 'b':if(navFold())e.preventDefault();break;
        case 'y':if(popOut())e.preventDefault();break;   /* 따로 열기(#20485) — 단추가 없는 화면은 흘린다 */
        case 'z':e.preventDefault();zen(!zenOn());break;   /* 집중 보기(#1179) — Esc 로도 푼다 */
        /* 글자 크기(#20317 판단 15) — - 작게, = 와 + 크게. 처리했을 때만 막는다(보기 값이 없는 문서는 흘린다) */
        case '-':if(fontKey(-1))e.preventDefault();break;
        case '=':case '+':if(fontKey(1))e.preventDefault();break;
        case 's':var sb=shellBar();if(sb){e.preventDefault();sb.toggle();}break;   /* 상태 표시줄 펼침(#20109) */
        /* 대화 면 도구 보기 돌리기(#2245 판단 4) — 대화 면이 아니면 막지 않는다(코드 화면의 o 는 annot.js 몫). 한글 ㅐ 도 ch() 가 KeyO 로 */
        case 'o':if(window.talkView){e.preventDefault();talkView.cycle();}break;
        case 'h':if(mineSide(-1))e.preventDefault();break;   /* 「내가 할 일」 가로 보기 — 왼쪽 칸으로(#20152) */
        /* 「내가 할 일」 가로 보기의 오른쪽 칸(#20152), 아니면 이슈 상세의 계보 카드 제목으로(#20134 판단 35) — 둘 다 없으면 막지 않는다 */
        case 'l':if(mineSide(1)||(window.lineageLand&&window.lineageLand()))e.preventDefault();break;
        case 'i':if(faceSwitch())e.preventDefault();break;   /* 정보 면 ↔ 대화 면(#20197) — 면 전환이 없으면 막지 않는다(코드 화면 i 는 annot.js 몫) */
        case 'v':if(talkPair())e.preventDefault();break;   /* 대화 면의 마지막 내 글과 답(#20883) — 대화 면이 아니면 흘린다(성능·지도 화면의 v 는 그 화면 몫) */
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
          e.preventDefault();if(answerRow('button[name=opt][value="'+c+'"]:not(.sq)'))used('num');else fixGo(c);break;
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
    used:used,   /* 키 사용 날(#2346) — 키 이름 ';'·'r'·'?'·'num'·'g:<간 곳>', 한 창 여러 칸 셸(#20156)이 부르는 'desk:group'·'desk:pane'·'desk:move'·'desk:count'·'desk:menu', 조수 창(web/secwin.js, #20799)의 'sec:pick' */
    graceOn:function(){return G.on();},   /* 숫자 키 답 유예 중인가 — 화면 신선도(web/fresh.js, #20004)가 그동안 다시 받기를 미룬다 */
    /* DOM 없는 글 짓기·표지 글자·유예 상태 기계(#2345) — tests/test_keys_layer_js.py 가 node 로 잰다 */
    pure:{missText:missText,rText:rText,labels:labels,graceText:graceText,ch:ch,graceMachine:graceMachine,
          whenOk:whenOk,helpGroups:helpGroups,hop:hop,promoLift:promoLift}
  };
  /* n 으로 넘어온 /issues#new — 도착 즉시 제목 입력에 포커스하고 해시를
     지운다(새로고침마다 다시 포커스되지 않게 — TOAST_URL_JS 와 같은 논거). 새 이슈 판이 있는 쪽은 판이 해시를 읽는다(#2344 판 3) */
  if(location.hash==='#new'&&!window.wdSecWin&&focusTitle()&&history.replaceState)
    history.replaceState(null,'',location.pathname+location.search);
})();
