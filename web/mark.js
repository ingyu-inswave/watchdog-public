(function(){
  var WDB=window.WD_BASE||'';
  /* 앱 경로(접두 뗀) — 라우트 판정과 서버가 다시 접두를 붙이는 값(저장된 화면 주소)에 쓴다 */
  function ap(p){return WDB&&p.indexOf(WDB+'/')===0?p.slice(WDB.length):p;}
  /* 화면 마킹(이슈 #1120, #1113 설계 §9.5) — 토글(.topmark)을 켜면 고칠 자리를 콕 찍어
     메모와 함께 인박스 「화면 마킹」 묶음에 담는다. 마크 모양은 EdgeSquare tools/mark/core/overlay.js
     를 따랐다(요소 강조 → 클릭 → 메모 상자, 요소 없이 화면 전체 마크). 코드는 옮기지 않았다(D6 A).
     담는 칸은 화면 주소·화면 제목·CSS 선택자·요소 글 발췌 80자·뷰포트 폭·높이·요소 좌표·메모다.
     한 마크가 자리를 1~12곳 든다(이슈 #20485 판 2, specs/2026-12-18-multishot-design.md) — 누르면 요소, 데스크톱에서 끌면 그린 넓이(끌어 고름),
     띠의 「화면 전체 고르기」. 자리는 서로 다른 화면의 것이어도 된다(이슈 #20568). 그래서 「고르는 중」과 「쓰는 마크」를 가른다 — 화면 누름을
     먹는 것은 고르는 중(`on`)뿐이고 자리 하나를 고르면 끝난다. 쓰는 마크는 web/mark_store.js 가 들어 화면이 바뀌어도, 새로 고쳐도 남는다. 자리마다 고른 순간 창을 구워(`wdBake`) 그 자리를 오린 그림을 붙인다(설정 mark.shot — crop·ring·off).
     그림이 있으면 multipart, 없으면 종전 urlencoded 로 보낸다. 받는 세션은 그림을 먼저 보고, 필요하면 선택자로 `capture shot` 을 다시 찍는다.
     사람 입력은 서버가 ui.esc 로 그린다. 여기서는 innerHTML 에 사람 글을 넣지 않는다(textContent 만).
     산 세션이 붙은 이슈 화면이면 상자에 「#<번호> 세션에 보내기」가 더 선다(이슈 #1181, 번호는 #1232) — 같은 마크를
     `POST /issues/<id>/sessionchat/mark` 로 보내면 오린 그림을 붙인 대화 글 하나로 그 세션에 보낸다. 그림이 없고 자리가 하나면
     서버가 그 자리를 `capture shot` 으로 찍어 붙인다.
     크롬 화면의 토글은 감춰 두었다(이슈 #20110) — 머리에는 「화면 보내기」 단추(.topsend) 하나가 서고, 마킹은 그 창에서 고르거나 `m` 으로
     켠다. 마킹 중에는 그 단추가 이 토글 노릇을 하고(`face`), 띠에 「화면 보내기」가 서서 돌아간다. 창(web/screensend.js)은 `window.wdMark`
     로 켜고 끄고, 지금 화면의 주소·제목·이슈를 읽는다.
     한 창 여러 칸에서는 위쪽 탭 줄·왼쪽 메뉴·아래 상태 표시줄이 위층(셸) 문서에 있다(이슈 #20485). 칸에서 마킹을 켜면 `far` 가 셸 창에
     손잡이를 걸어 그 자리도 고르게 하고, 고르기가 끝나거나 칸이 가려지거나 떠나면 모두 걷는다. */
  /* 별도 창(#1132)에선 우리가 붙인 `.topmark.markfloat` 를 먼저 집는다 — 리포트 본문이 `<html>`·head 요소에
     topmark 클래스를 달아도 그것을 토글로 잡지 않게. 셸 화면엔 markfloat 가 없어 종전대로 `.topmark`. */
  var tog=document.querySelector('.topmark.markfloat')||document.querySelector('.topmark');
  if(!tog)return;
  var snd=tog.classList.contains('markfloat')?null:document.querySelector('.topsend'),sndTip=snd?snd.getAttribute('data-tip')||'':'';
  var on=false,hl=null,bar=null,box=null,pill=null,chip=null,watch=null,mate=false;   /* on — 고르는 중 */
  /* 팀원 콘솔이 담당자에게 보내는 갈래(이슈 #20442) — `GET /inbox/mark` 의 `to` 가 `keeper` 면 web/mark_keeper.js 를 켠 손잡이, 아니면 null.
     고르고 굽고 적는 일은 두 갈래가 같고(이슈 #20568 판 4), 갈리는 자리는 모두 이 이름으로 묻는다. 담은 뒤의 일은 그 파일이 한다 */
  var mail=null;

  function mk(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e;}
  function ours(el){return !!(el&&el.closest&&el.closest('.markui,.topmark,.topsend,div.ss,.ss-view,.ss-toast,dialog.secgate,[data-secgate]'));}   /* 맨 `.ss` 는 코드 색칠의 `span.ss` 까지 잡는다 */
  function squash(t){return String(t||'').replace(/\s+/g,' ').trim();}

  /* 선택자 — overlay.js cssPath 와 같은 꼴: id 가 있으면 거기서 끊고, 아니면 태그+클래스 하나+nth-child 를
     다섯 단까지. 세션이 `capture shot --selector` 로 그대로 쓰므로 document.querySelector 로 다시
     찾아지는지 확인하고, 다른 요소가 잡히면 단을 더 올린다(최대 8단). */
  /* 클래스는 첫 하나만 싣는다 — 서버가 그린 바탕 클래스가 맨 앞이고, 화면 JS 가 붙였다 떼는 상태 클래스는
     classList.add 로 뒤에 붙는다. 상태 클래스가 실리면 새로 연 화면에서 선택자가 아무것도 못 찾는다
     (#1120 라이브 하네스 실측: 작업 흐름의 머문 행에 붙는 `sel`). 첫 클래스가 상태 이름이면 그것도 뺀다 —
     목록은 web/*.js 의 classList 호출을 센 것이다. */
  var STATE=/^(on|off|sel|open|active|dragging|gesturing|dnd|resizing|pressing|annot|tipon|tipoff|tipmeasure|tcur|fcur|spin|bump|navhide|navfold|zen|hk-g|hinting|hkon|tf-off|marking|focus-on|tk-fgo)$/;
  function seg(el){
    var s=el.tagName.toLowerCase();
    if(el.id&&/^[A-Za-z][\w-]*$/.test(el.id))return {s:s+'#'+el.id,stop:true};
    var c=(typeof el.className==='string')?el.className.trim().split(/\s+/)[0]:'';
    if(c&&/^[A-Za-z_][\w-]*$/.test(c)&&!STATE.test(c))s+='.'+c;
    var p=el.parentElement;
    if(p&&p!==(el.ownerDocument||document).documentElement)s+=':nth-child('+(Array.prototype.indexOf.call(p.children,el)+1)+')';
    return {s:s,stop:false};
  }
  /* scope 를 주면(흐름 화면 상세 패널 안의 자리, 이슈 #1181 리뷰) 그 패널 뿌리에서 멈추고 선택자 앞에
     `[data-pane=detail] [data-panel="<번호>"]` 를 붙인다 — 새로 연 화면에 다른 이슈의 패널이 열려 있어도 그 패널의
     같은 꼴 요소가 잡히지 않는다(안 잡히면 캡처가 뷰포트로 물러선다). */
  function cssPath(el,scope){
    var parts=[],cur=el,sel='',pre=scope?'[data-pane=detail] [data-panel="'+scope.getAttribute('data-panel')+'"] ':'',z=scope?null:zoneOf(el);
    /* 셸 틀 안이면 그 틀의 뿌리에서 멈춘다 — 메뉴는 셸 문서와 셸 없이 연 문서에서 조상이 달라, 뿌리 위를 실으면 다시 안 찾아진다 */
    if(z&&z.pre){scope=z.root;pre=z.pre+' ';}
    while(cur&&cur.nodeType===1&&cur!==document.body&&cur!==document.documentElement&&cur!==scope&&parts.length<8){
      var g=seg(cur);parts.unshift(g.s);sel=pre+parts.join(' > ');
      if(g.stop)break;
      if(parts.length>=5){try{if((el.ownerDocument||document).querySelector(sel)===el)break;}catch(e){}}
      cur=cur.parentElement;
    }
    /* 패널 뿌리 자체(자식 사이 틈)를 눌렀으면 루프가 안 돈다 — 그 패널의 범위 선택자만 준다 */
    return sel||pre.trim();
  }
  /* 화면 틀의 자리 이름(이슈 #20485) — 마크의 화면 제목 끝에 「 · 왼쪽 메뉴」로 실린다. 본문 줄을 늘리지 않는 까닭은 담당자에게 가는 본문을
     줄 꼴 그대로 도로 읽는 쪽(`markreq.parse`)이 판마다 다를 수 있어서다. 메뉴는 셸 없이 연 문서에도 같은 마크업으로 선다.
     `pre` 는 선택자를 묶을 뿌리다 — 없는 것(탭 줄)은 다시 연 화면에 자리 자체가 없어 서버 캡처가 화면 전체로 물러선다 */
  var ZONES=[['aside.drawer','왼쪽 메뉴','aside.drawer'],['footer.sb','상태 표시줄','footer.sb'],['.fab','빠른 액션','.fab'],
    ['#desk-strip,#desk-sec,#desk-bars,#desk-menu,.deskmenu,.dmore','위쪽 탭 줄','']];
  function zoneOf(el){
    for(var i=0;el&&el.closest&&i<ZONES.length;i++){var root=el.closest(ZONES[i][0]);if(root)return {root:root,name:ZONES[i][1],pre:ZONES[i][2]};}
    return null;
  }
  /* 흐름 화면(`/issues`)의 열린 상세 패널 안 자리면 그 패널 뿌리(`[data-panel=<이슈 번호>]`), 아니면 null */
  function panelOf(el){
    if(!el||!el.closest||!/^\/issues\/?$/.test(ap(location.pathname)))return null;
    var pn=el.closest('[data-pane=detail] [data-panel]');
    return pn&&/^\d+$/.test(pn.getAttribute('data-panel')||'')?pn:null;
  }
  /* 셸이 다는 질의(칸 `wdslot`, 셸 아님 `desk` — 이슈 #20088, 단계 칸 `wdstage`·껍데기 `stage` — 이슈 #20200)를 뺀 질의. 남으면 그 주소가 레일 없는 칸 문서로 열린다. 나머지는 글자까지 그대로다 */
  function query(){
    var q=location.search.slice(1).split('&').filter(function(s){return s&&!/^(wdslot|desk|wdstage|stage)(=|$)/.test(s);}).join('&');
    return q?'?'+q:'';
  }
  /* 마크의 화면 주소. 패널 안 자리면 `#sel=issue-<번호>` 를 붙여 새로 연 화면(세션의 capture shot, 서버 캡처)이
     그 이슈의 패널을 열게 한다(web/flow.js init). 쿼리가 아니라 해시인 것은 쿼리가 하나라도 붙은
     `/issues` 는 서버가 흐름 화면이 아니라 옛 목록을 그리기 때문이다(console.py `/issues` 갈래).
     이슈의 정보 면이면 `#info` 를 붙인다 — 표지 없는 주소는 산 세션이 있으면 대화 면으로 넘어가(`talkview.INFO_GO_JS`) 다른 화면이 열린다. */
  function markPath(scope){
    var p=ap(location.pathname),m=/^\/issues\/(\d+)\/?$/.exec(p);
    return p+query()+(scope?'#sel=issue-'+scope.getAttribute('data-panel')
      :m&&document.querySelector('nav.faces[data-iid="'+m[1]+'"]')?'#info':'');
  }
  /* 아이콘 폰트의 글자 이름(`progress_activity`)은 글이 아니다 — 그려진 `.msr` 의 이름을 차례대로 뺀다. 아이콘만 있으면 이름표를 읽는다 */
  function excerpt(el){
    var t=String(el.innerText||''),pos=0;
    if(el.classList&&el.classList.contains('msr'))t='';
    else if(t&&el.querySelectorAll)Array.prototype.forEach.call(el.querySelectorAll('.msr'),function(x){
      var w=squash(x.textContent),i=w&&x.getClientRects().length?t.indexOf(w,pos):-1;
      if(i>=0){t=t.slice(0,i)+' '+t.slice(i+w.length);pos=i;}
    });
    t=squash(t)||squash(el.value||el.getAttribute('aria-label')||el.getAttribute('title')||'');
    if(!t&&el.classList&&el.classList.contains('msr')){var n=el.closest('[aria-label],[title]');t=squash(n?(n.getAttribute('aria-label')||n.getAttribute('title')):'');}
    return t.length>80?t.slice(0,79)+'…':t;
  }
  function screenTitle(){
    var h=document.querySelector('.top h1');
    return squash(h?h.textContent:document.title);
  }

  /* 이 화면이 산 세션이 붙은 이슈인가(이슈 #1181) → 이슈 번호, 아니면 ''. 이슈의 두 면(`/issues/<id>`·`/issues/<id>/talk`,
     이슈 #2245)은 대화 면 뿌리(id `sessionchat`) 또는 머리 면 전환(`nav.faces[data-iid]`), `/issues`(차례별)에서 열린 상세
     패널(`[data-pane=detail] [data-panel]`)은 그 안 「대화 열기」 줄(`.tk-go[data-iid]`)을 뿌리로 본다. 뿌리의
     data-live 는 서버가 그릴 때의 산 세션 판단(`talkview.face_live`)이다 — 새 요청 없이 화면에 있는 것만 읽는다.
     뿌리의 data-iid 가 그 화면의 이슈와 다르면 내지 않는다. */
  function liveIssue(){
    var p=ap(location.pathname),m=/^\/issues\/(\d+)(\/talk)?\/?$/.exec(p),root=null,iid='';
    if(m){iid=m[1];root=document.getElementById('sessionchat')||document.querySelector('nav.faces[data-iid]');}
    else if(/^\/issues\/?$/.test(p)){
      var pn=document.querySelector('[data-pane=detail] [data-panel]');
      if(pn&&!pn.closest('[hidden]')){iid=pn.getAttribute('data-panel')||'';root=pn.querySelector('.tk-go[data-iid]');}
    }
    return (root&&root.dataset.live==='1'&&root.dataset.iid===iid&&/^\d+$/.test(iid))?iid:'';
  }

  function place(r){
    if(!hl){hl=mk('div','markui markhl');document.body.appendChild(hl);}
    hl.style.left=r.left+'px';hl.style.top=r.top+'px';hl.style.width=r.width+'px';hl.style.height=r.height+'px';
    hl.style.display='block';
  }
  function unplace(){if(hl)hl.style.display='none';}

  /* ── 셸의 틀도 고른다(이슈 #20485) — 칸 문서에서만 선다. 손잡이는 셸 창(window)의 잡기 단계에 걸어 셸의 손잡이(탭 바꾸기·메뉴 이동·끌기)
     보다 먼저 받는다. 나란히 보기에서는 쓰는 칸만 받는다 — 두 칸이 다 마킹 중이어도 상자는 하나다.
       set(h)     h={pick(el,key), esc(), busy()} 를 걸고 null 이면 걷는다. 칸이 가려지면 걷고 돌아오면 다시 건다
       near(r)    셸 좌표의 자리를 칸 좌표로 — 메모 상자는 칸 문서에 서므로 그 가까이에 둔다
       fold(v)    좁은 창에서 덮개로 열린 메뉴는 칸의 메모 상자를 가린다 — 상자가 선 동안 접었다가 도로 편다 ── */
  var far=(function(){
    var F=null,P=null,Q=null,h=null,live=false,ring=null,folded=null,evs=[];
    try{
      F=window.frameElement;P=F&&F.closest('#desk-slots')?window.parent:null;Q=P&&P.wdDesk?P.document:null;
    }catch(e){Q=null;}
    function is(el){return !!(Q&&el&&el.ownerDocument===Q);}
    function front(){return !Q||(F.isConnected&&String(P.wdDesk.front())===F.getAttribute('data-id'));}
    function mine(){return !!h&&front();}
    function unplace(){if(ring)ring.style.display='none';}
    function place(r){
      if(!ring){ring=Q.createElement('div');ring.className='markui markhl';Q.body.appendChild(ring);}
      ring.style.left=r.left+'px';ring.style.top=r.top+'px';ring.style.width=r.width+'px';ring.style.height=r.height+'px';ring.style.display='block';
    }
    function stop(e){e.preventDefault();e.stopImmediatePropagation();}
    function block(e){if(mine()&&zoneOf(e.target))stop(e);}
    function click(e){
      if(!mine()||!zoneOf(e.target))return;
      stop(e);
      if(!h.busy()){hush(e);h.pick(e.target,false);}
    }
    /* 고르면 손잡이가 걷힌다 — 두 번 누름의 둘째가 셸의 메뉴나 탭을 누르지 않게, 같은 자리의 누름을 0.5초 더 막는다(칸 문서의 click 과 같다) */
    function hush(a){
      var evs2=['pointerdown','mousedown','pointerup','mouseup','click','dblclick'];
      function mute(e){if(Math.abs(e.clientX-a.clientX)<=8&&Math.abs(e.clientY-a.clientY)<=8)stop(e);}
      evs2.forEach(function(n){P.addEventListener(n,mute,true);});
      setTimeout(function(){evs2.forEach(function(n){P.removeEventListener(n,mute,true);});},500);
    }
    function over(e){
      if(!mine()||h.busy())return;
      if(zoneOf(e.target))place(e.target.getBoundingClientRect());else unplace();
    }
    /* 셸에 포커스가 있을 때 — Enter·Space 는 포커스한 자리를 찍는다(탭은 이 키로 칸을 옮긴다) */
    function key(e){
      if(!mine()||e.isComposing||(e.key!=='Enter'&&e.key!==' ')||!zoneOf(e.target))return;
      stop(e);
      if(e.repeat||h.busy())return;
      /* 고르면 손잡이가 걷힌다 — 뒤따르는 keyup 이 셸의 단추를 누르지 않게 하나만 더 막는다 */
      P.addEventListener('keyup',function(u){if(u.key==='Enter'||u.key===' ')stop(u);},{capture:true,once:true});
      h.pick(e.target,true);
    }
    /* Esc 는 부풀기 단계 — 셸에 먼저 열린 것(상태 표시줄 판, 탭 메뉴)이 제 몫을 다 본 뒤에 받는다 */
    function esc(e){if(mine()&&e.key==='Escape'&&!e.defaultPrevented){e.preventDefault();h.esc();}}
    function hook(){
      if(live||!Q)return;
      live=true;evs=[['click',click,1],['mouseover',over,1],['keydown',key,1],['keydown',esc,0]];
      ['auxclick','pointerdown','mousedown','contextmenu','keyup'].forEach(function(n){evs.push([n,n==='keyup'?function(e){if(e.key==='Enter'||e.key===' ')block(e);}:block,1]);});
      evs.forEach(function(x){P.addEventListener(x[0],x[1],!!x[2]);});
      Q.documentElement.classList.add('marking');
    }
    function unhook(){
      if(ring){ring.remove();ring=null;}
      if(!live)return;
      live=false;evs.forEach(function(x){P.removeEventListener(x[0],x[1],!!x[2]);});
      Q.documentElement.classList.remove('marking');fold(false);
    }
    function fold(v){
      var t=Q&&Q.getElementById('mtog');
      if(!t)return;
      if(v){if(t.checked){t.checked=false;folded=t;unplace();}}
      else if(folded){if(live)folded.checked=true;folded=null;}
    }
    if(Q){
      document.addEventListener('visibilitychange',function(){if(h&&!document.hidden)hook();else unhook();});
      window.addEventListener('pagehide',unhook);
    }
    /* 칸 위에 얹히는 셸의 층(좁은 창의 덮개 메뉴·빠른 액션) — 그림을 합칠 때 칸 그림 위에 셸 그림을 도로 얹을 자리다 */
    function covers(){
      var out=[];
      if(!Q)return out;
      ['aside.drawer','.fab'].forEach(function(s){
        var e=Q.querySelector(s),r=e&&e.getBoundingClientRect();
        if(r&&r.width&&r.height&&P.getComputedStyle(e).visibility==='visible')out.push({left:r.left,top:r.top,width:r.width,height:r.height});
      });
      return out;
    }
    return {is:is,place:place,unplace:unplace,fold:fold,covers:covers,front:front,
      /* 쓰는 칸이 바뀌면 — 나란히 선 칸끼리는 `visibilitychange` 가 없다. 탭 줄이 다시 칠해지는 것으로 안다 */
      onFront:function(f){
        var st=Q&&Q.getElementById('desk-strip'),O=window.MutationObserver;
        if(st&&O)new O(f).observe(st,{subtree:true,childList:true,attributes:true,attributeFilter:['class']});
      },
      win:function(){return Q?P:null;},frame:function(){return F.getBoundingClientRect();},
      set:function(v){h=v;if(v&&!document.hidden)hook();else unhook();},
      near:function(r){
        var f=F.getBoundingClientRect();
        return {left:r.left-f.left,right:r.right-f.left,top:r.top-f.top,bottom:r.bottom-f.top,width:r.width,height:r.height};
      }};
  })();
  /* 누른 자리 하나. 셸의 자리는 폭·높이·좌표가 셸 창의 것이다: 셸 없이 연 화면도 그 창
     크기에서 같은 자리에 메뉴를 그린다. `near` 는 메모 상자를 세울 칸 좌표다 */
  /* 틀의 자리 이름표 — 아이콘 폰트의 글자 이름(`call_split`·`menu`)은 글이 아니니 빼고, 남는 글이 없으면 `aria-label`·`title` 을 쓴다 */
  function zoneSaid(el){
    var c=el.cloneNode(true),t;
    Array.prototype.forEach.call(c.querySelectorAll('.msr'),function(x){x.parentNode.removeChild(x);});
    t=el.classList&&el.classList.contains('msr')?'':squash(c.textContent);
    if(!t){var n=el.closest('[aria-label],[title]');t=squash(n?(n.getAttribute('aria-label')||n.getAttribute('title')):'');}
    return t.length>80?t.slice(0,79)+'…':t;
  }
  function spotOf(el,scope){
    var f=far.is(el),w=f?far.win():window,z=zoneOf(el),r=el?el.getBoundingClientRect():null;
    return {far:f,zone:z?z.name:'',said:z?zoneSaid(el):'',r:r,near:f?far.near(r):r,vw:w.innerWidth,vh:w.innerHeight,path:markPath(scope),
      title:z?screenTitle().slice(0,100)+' · '+z.name:screenTitle(),selector:el?cssPath(el,scope):''};
  }
  /* ── 쓰는 마크(이슈 #20568, 설계 specs/2026-12-18-multishot-design.md·specs/2026-12-21-cross-screen-mark-mockups/decisions.md) ────────
     정본은 저장(`wdMarkStore`, 꼴은 plans/2026-12-21-cross-mark-20568-p1-plan.md 「계약 2」)이고 M 은 이 문서가 보는 사본이다. 바꿀 때는
     저장에 바로 적고, 남의 변화는 `pull` 이 읽어 맞춘다. 세 가지가 따로 돈다.
       on       고르는 중. 이 창의 것이라 `sessionStorage` 표식이 다음 화면에 잇는다(`settle`)
       M        쓰는 마크. {id, t0, t, seq, memo, screens, places[], cur(지금 자리), send, open}
       M.open   메모 칸이 이 문서에 열려 있나. 저장의 `box` 가 이 문서일 때만이라 여러 문서 가운데 하나다
     places[] 는 저장의 칸(FIELD)에 이 문서의 것을 더 든다. 이 문서가 구운 자리(`held`)는 {el, sp, w0(고른 때 창 폭), bk:{img, vw, vh, sx, sy},
     an(틀이 따라가는 요소), ae(다음 문서가 다시 찾을 요소), blob, url, job, done}, 그 밖의 자리는 {lr(지금 화면에서 다시 찾은 틀), blob, url}.
     담당자에게 보내는 갈래의 자리에는 safe(그 갈래의 규칙으로 찍었다), masked(그림에서 가린 입력칸 수), hide(사람이 그림을 뺐다)가 더 든다.
     from(고르기를 어디서 켰나 — box·chip·off), view(크게 보는 자리), gone(뺀 자리 되돌리기), kept(방금 버린 마크의 사본), say(띠가 잠깐 하는 말),
     drag(끄는 넓이), grab(손잡이) */
  var D=document,FLOAT=tog.classList.contains('markfloat'),NONCE=(D.currentScript&&D.currentScript.nonce)||'';
  var CFG={shot:'off',cap:12};     /* GET /inbox/mark 의 응답 전에는 찍지 않는다 — 굽기 자산을 부르지 않는다 */
  var MAX_PIC=8*1024*1024;         /* 그림 한 장 상한 — 서버 inbox.MARK_MAX_PIC 과 같은 값 */
  var MAX_SUM=6*MAX_PIC;           /* 그림 합 상한 — 서버 inbox.MARK_MAX_POST 에서 글 몫을 뺀 값 */
  var ST=window.wdMarkStore,PICK='wd.mkpick'+WDB,GO='wd.mkgo'+WDB,MINE='wd.mkmine'+WDB,STALE=10000,SENDING=60000,LEAVE=3000,YIELD=5000,UNREAD=4;
  var FIELD=['s','kind','far','zone','fixed','r','selector','said','note','ar','rect','shell','win','pic','picT','own','safe','masked','hide'];
  var M=null,view=null,gone=null,kept=null,say=null,drag=null,grab=null,eat=false,pickT=0,layer=null,draw=null,dom=null,siz=null,bakeP=null,padB=null,T={};
  var job=null,hunt='',leaving=0,away=false,under=[];   /* job — 이 문서가 지금 보내는 것. hunt — 받았는지 묻는 마크. leaving·away — 떠나려 한 때·떠났다. under — 칸을 열 때 먼저 떠 있던 층 */
  var ready=false,made='',from='off',flagOk=false,tried={},ask=false;   /* ready — 어느 갈래인지 안다. made — 이 문서가 시작한 마크. ask — 이튿날 물음이 서 있다 */
  function K(k,d){var f=window.esqFeel&&window.esqFeel.K;return f&&f[k]!=null?f[k]:d;}
  function phone(){
    var f=window.esqFeel;if(f&&f.phone)return f.phone();
    try{return !!(window.matchMedia&&window.matchMedia('(max-width:1179px) and (pointer:coarse)').matches);}catch(e){return false;}
  }
  function sx(){return window.scrollX||window.pageXOffset||0;}
  function sy(){return window.scrollY||window.pageYOffset||0;}
  function onWin(t,f,c){if(window.addEventListener)window.addEventListener(t,f,c);}
  function clear(el){while(el&&el.children.length)el.children[0].remove();}
  /* 아이콘 — 별도 창은 아이콘 글꼴을 안 싣는다(ui.mark_float). 거기서는 글 단추로 선다 */
  function icon(n){if(FLOAT)return null;var s=mk('span','msr',n);s.setAttribute('aria-hidden','true');return s;}
  function btn(cls,text,ic,fn){
    var b=mk('button',cls),i=ic?icon(ic):null;b.type='button';
    if(i){b.appendChild(i);b.appendChild(b.tx=mk('span',null,text));}else{b.tx=b;b.textContent=text;}
    if(fn)b.addEventListener('click',fn);
    return b;
  }
  /* 아이콘만 단추 — 이름은 툴팁과 aria-label. 별도 창은 짧은 글 */
  function ib(cls,ic,label,short,fn){
    var b=mk('button',cls),i=icon(ic);b.type='button';b.setAttribute('aria-label',label);b.title=label;
    if(i)b.appendChild(i);else b.textContent=short;
    if(fn)b.addEventListener('click',fn);
    return b;
  }
  function kindOf(p){return p.kind==='area'?'끌어 고름':p.kind==='whole'?'화면 전체':'요소';}
  function josa(n){return [1,3,6,7,8,0].indexOf(n%10)>=0?'을':'를';}
  function wait(ms){return new Promise(function(ok){setTimeout(function(){ok(null);},ms);});}
  function canPick(){return on&&!view;}
  var INBOX=/*app*/'/inbox/mark',BATCH=/*app*/'/mark/add';     /* 담는 두 길 — 내 인박스, 담당자에게 보낼 묶음 */

  /* ── 어느 문서가 앞인가 ── 표지와 고르기 잇기는 쓰는 칸 하나에만 선다(판단 5·8). 패널(nochrome)과 화면 안 틀(문서 화면이 띄운 별도 창 문서)은
     바깥 화면과 겹치니 늘 뺀다(BARE) */
  var FRAMED=!!(window.parent&&window.parent!==window),SLOT=null;
  try{SLOT=FRAMED&&window.frameElement&&window.frameElement.closest('#desk-slots,.sg-slot');}catch(e){}
  var BARE=D.body.classList.contains('nochrome')||(FRAMED&&!SLOT);
  function front(){
    if(!FRAMED)return true;
    if(far.win())return far.front();
    try{return !D.hidden||window.parent.document.hidden;}catch(e){return !D.hidden;}      /* 폰 단계 이동의 뒤 칸은 가려져 있다 */
  }
  /* 이 창의 다른 칸에 메모 칸이 보이나 — 같은 것이 둘 보이지 않게 표지를 안 세운다(판단 8) */
  function boxElsewhere(){
    function open(f){try{var b=f.contentDocument&&!f.contentDocument.hidden&&f.contentDocument.querySelector('.markbox');return !!(b&&!b.classList.contains('mkaway'));}catch(e){return false;}}
    var fs=[];
    if(D.querySelectorAll)fs=Array.prototype.slice.call(D.querySelectorAll('iframe'));
    if(far.win())fs=fs.concat(Array.prototype.slice.call(far.win().document.querySelectorAll('#desk-slots iframe')));
    return fs.some(function(f){return f!==window.frameElement&&open(f);});
  }
  /* 고르는 중 표식 — 창마다 하나. 화면이 바뀌면 새 화면이 이어서 고른다(판단 5) */
  function flag(v){if(BARE)return;try{if(v)window.sessionStorage.setItem(PICK,'1');else window.sessionStorage.removeItem(PICK);flagOk=true;}catch(e){flagOk=false;}}
  function flagged(){try{return window.sessionStorage.getItem(PICK)==='1';}catch(e){return false;}}
  function settle(){
    var f=front();
    if(!on){if(f&&ready&&!BARE&&flagged())setMode(true,true);}
    else if(!f||(!BARE&&flagOk&&!flagged()))setMode(false,true);
  }
  function wake(){settle();askOld();if(ready||M)paint();chase();missed();}

  /* ── 저장과 맞추기 ── */
  function now(){return Date.now();}
  function held(p){return p.own===ST.me&&!!p.w0;}                                  /* 이 문서가 구웠다 — 구운 그림과 요소를 들고 있다 */
  function hold(p){return held(p)&&p.w0===window.innerWidth;}                      /* 넓이를 고치거나 다시 찍을 수 있다(판단 15) */
  function sending(){return !!(M&&M.send&&now()-M.send<SENDING);}
  function byN(l,n){for(var i=0;i<l.length;i++)if(l[i].n===n)return l[i];return null;}
  function pack(p){var o={n:p.n};FIELD.forEach(function(k){o[k]=p[k];});return o;}
  /* 담당자에게 가는 그림과 글은 팀원 모두가 본다. 이 갈래가 아닐 때 찍은 자리(응답 전, 설정을 바꾸기 전)는 입력칸의 값이 글에 들었거나 그림이
     오린 것일 수 있다 — 글을 비우고 그림을 버린다. 그 화면에 다시 서면 `rescue` 가 새로 찍는다 */
  function scrub(){
    ST.update(function(s){(s.mark?s.mark.places:[]).forEach(function(q){
      if(q.safe)return;
      q.safe=1;q.said='';q.masked=0;if(q.kind!=='whole'&&q.pic||q.pic==='wait'){q.pic='bad';q.picT=now();}
    });});
  }
  /* 저장된 마크를 M 에 맞춘다. 이 문서가 구운 자리는 구운 결과를 이 문서가 먼저 아니 글과 화면 번호만 읽는다 */
  function pull(){
    if(mail)scrub();
    var s=ST.get();
    if(!s){if(M)shut();return;}
    if(!M||M.id!==s.id){
      if(M)shut();
      M=kept&&kept.id===s.id?kept:{id:s.id,places:[],open:false};kept=null;
    }
    ['t0','t','seq','memo','screens','send','at','left','miss','rest'].forEach(function(k){M[k]=s[k];});
    var late=0;
    M.places=s.places.map(function(q){
      var p=byN(M.places,q.n)||(gone&&gone.id===M.id&&gone.p.n===q.n?gone.p:{n:q.n,blob:null,url:''}),mineQ=held(p)&&q.own===ST.me;
      if(mineQ){p.note=q.note;p.s=q.s;p.hide=q.hide;}
      else{
        if(p.picT!==q.picT||p.own!==q.own)drop(p);
        FIELD.forEach(function(k){p[k]=q[k];});p.w0=0;p.bk=null;
        /* 굽는 중에 떠난 문서의 자리 — 끝날 일이 없다 */
        if(p.pic==='wait'){var left=STALE-(now()-p.picT);if(left<=0)p.pic='bad';else late=Math.max(late,left);}
      }
      if(p.noteEl&&!M.open&&p.noteEl.value!==(p.note||''))p.noteEl.value=p.note||'';
      return p;
    });
    M.cur=byN(M.places,s.cur)||M.places[M.places.length-1]||null;
    if(M.open&&s.box!==ST.me){M.open=false;unpad();}      /* 다른 문서가 칸을 열었다 — 글은 저장에 있다 */
    clearTimeout(T.late);if(late)T.late=setTimeout(function(){pull();paint();},late+100);
  }
  /* 자리의 구운 결과와 틀을 저장에 적는다. 버린 마크에도 적힌다(`place`) */
  function put(p){
    if(p.an){var b=p.ae&&p.ae.getBoundingClientRect?p.ae.getBoundingClientRect():null;
      if(p.ar&&b&&(b.width||b.height)&&p.ae.isConnected!==false){var c=nowR(p);p.ar.dx=Math.round(b.left-c.x);p.ar.dy=Math.round(b.top-c.y);p.ar.w=Math.round(b.width);p.ar.h=Math.round(b.height);}}
    p.rect=rectOf(p);p.shell=shellOf(p);
    ST.place(p.mid,p.n,function(q,m){
      p.win=winOf(p,m.screens[q.s]);
      FIELD.forEach(function(k){if(k!=='note'&&k!=='s'&&k!=='hide')q[k]=p[k];});       /* 셋은 사람이 정한 것이라 다른 문서가 더 새것일 수 있다 */
    });
  }
  function rectOf(p){if(!held(p)&&p.rect)return p.rect;var r=vr(p);return {x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.w),h:Math.round(r.h)};}
  function shellOf(p){return !p.far?null:!held(p)?p.shell:{vw:p.bk?p.bk.vw:p.sp.vw,vh:p.bk?p.bk.vh:p.sp.vh};}
  /* 그 화면을 처음 찍은 때와 다른 창 크기면 좌표의 창을 따로 싣는다(계약 1). 폰의 높이는 주소 줄과 자판에 따라 늘 달라 폭만 본다 */
  function winOf(p,c){
    if(!held(p))return p.win||null;
    var w=p.bk?p.bk.vw:p.w0,h=p.bk?p.bk.vh:p.h0;
    return p.far||!c||(c.vw===w&&(c.vh===h||phone()))?null:{vw:w,vh:h};
  }
  /* 자리가 든 화면의 번호들(처음 찍은 차례). 자리가 없으면 첫 화면 */
  function used(m){
    var o=[];m.screens.forEach(function(c,i){if(m.places.some(function(p){return p.s===i;}))o.push(i);});
    return o.length||!m.screens.length?o:[0];
  }
  function count(m){var g=used(m).length,n=m.places.length;return (g>1?'화면 '+g+'곳 · ':'')+(n?'자리 '+n+'곳':'자리 없음');}
  function keyOf(path){return path.replace(/#info$/,'');}
  function openPanel(){var pn=D.querySelector('[data-pane=detail] [data-panel]');return pn&&!pn.closest('[hidden]')?panelOf(pn):null;}
  /* 이 문서에 지금 서 있는 화면인가 — 이슈 목록은 열린 패널까지 본다 */
  function here(p){return hereS(p.s);}
  function hereS(i){
    var c=M.screens[i],pn;if(!c)return false;
    if(c.key===keyOf(markPath(null)))return true;
    pn=openPanel();return !!pn&&c.key===keyOf(markPath(pn));
  }

  /* 붙박이(판단 51) — 고른 요소나 끌기 시작점의 조상에 fixed·sticky 가 있으면 틀을 창 좌표로 든다 */
  function fixedOf(el){
    var g=window.getComputedStyle;if(!g||!el)return false;
    for(var e=el;e&&e.nodeType===1&&e!==D.body&&e!==D.documentElement;e=e.parentElement){
      try{var ps=g(e).position;if(ps==='fixed'||ps==='sticky')return true;}catch(x){return false;}
    }
    return false;
  }
  /* 창 좌표(getBoundingClientRect) → 자리 좌표. fixed 자리는 창 좌표 그대로 */
  function toR(b,fixed){
    var x=fixed?0:sx(),y=fixed?0:sy();
    return {x:Math.round(b.left+x),y:Math.round(b.top+y),w:Math.round(b.width),h:Math.round(b.height)};
  }
  /* 그 자리를 구운 순간의 창 기준 CSS px(판단 34) — 보내는 좌표·크게 보기·오리기가 같은 숫자를 쓴다. 굽기 전(안 찍기)은 지금 창 */
  function vr(p){
    if(!held(p)&&p.rect)return p.rect;      /* 다른 문서가 구운 자리 — 그 문서가 적어 둔 값 */
    var bk=p.bk,w=bk?bk.vw:(p.far&&p.sp?p.sp.vw:window.innerWidth),h=bk?bk.vh:(p.far&&p.sp?p.sp.vh:window.innerHeight);
    if(p.kind==='whole')return {x:0,y:0,w:w,h:h};
    var ox=p.fixed?0:(bk?bk.sx:sx()),oy=p.fixed?0:(bk?bk.sy:sy());
    return {x:p.r.x-ox,y:p.r.y-oy,w:p.r.w,h:p.r.h};
  }
  /* 닻 — 자리를 고른 요소(끌어 고름은 넓이를 감싼 요소)의 그때 창 좌표와 문서 스크롤. 안쪽 스크롤 판·sticky 안의 자리는 문서 스크롤만
     따라가면 틀이 어긋난다 — 닻이 문서 스크롤과 달리 움직인 만큼(drift) 틀을 옮긴다. 닻이 화면에서 빠지면 문서 스크롤만 따른다 */
  function anchor(p,el){
    p.an=null;
    if(!el||el===D.body||el===D.documentElement||!el.getBoundingClientRect)return;
    var b=el.getBoundingClientRect();p.an={a:el,x:b.left,y:b.top,sx:sx(),sy:sy()};
  }
  function drift(p){
    var a=p.an;if(!a||p.far||!a.a.isConnected)return {x:0,y:0};
    var b=a.a.getBoundingClientRect();if(!b.width&&!b.height)return {x:0,y:0};
    return {x:Math.round(b.left-(a.x-(p.fixed?0:sx()-a.sx))),y:Math.round(b.top-(a.y-(p.fixed?0:sy()-a.sy)))};
  }
  /* 다시 찍기 전 — 틀이 보이는 곳을 자리로 삼고 닻을 새로 잡는다(새로 구운 그림에서 같은 곳을 오린다) */
  function rebase(p){
    if(p.far||!p.r||!p.an)return;
    var d=drift(p);p.r={x:p.r.x+d.x,y:p.r.y+d.y,w:p.r.w,h:p.r.h};anchor(p,p.an.a);
  }
  /* 지금 창에서 보이는 자리(틀·손잡이·메모 칸 자리 고르기) */
  function nowR(p){
    if(p.far){var n=far.near({left:p.r.x,top:p.r.y,right:p.r.x+p.r.w,bottom:p.r.y+p.r.h,width:p.r.w,height:p.r.h});return {x:n.left,y:n.top,w:p.r.w,h:p.r.h};}
    var d=drift(p),r=p.lr||p.r;
    return p.fixed?{x:r.x+d.x,y:r.y+d.y,w:r.w,h:r.h}:{x:r.x-sx()+d.x,y:r.y-sy()+d.y,w:r.w,h:r.h};
  }
  /* 그 요소가 든 행의 이름 — 행의 열쇠(`data-key`), 없으면 가장 긴 글(보통 제목). 「저장소 없음」·「3분」처럼 행마다 되풀이되는 글은 이것으로
     어느 행인지 가른다. 글을 먼저 쓰면 제목보다 긴 안내 글이 되풀이되는 구획(「시작 전」)에서 못 가른다 */
  function rowOf(el){
    var w=el.closest&&el.closest('li,tr,article,[data-key],[data-nav-item],.row'),t='',k=w&&w.getAttribute('data-key');
    if(k)return k;
    if(w)try{
      var tw=D.createTreeWalker(w,4),n=0,s;
      while(tw.nextNode()&&n++<300){s=squash(tw.currentNode.nodeValue);if(s.length>t.length&&!tw.currentNode.parentElement.closest('.msr'))t=s;}
    }catch(x){}
    return t;
  }
  /* 돌아온 화면에서 닻 요소를 다시 찾는다(판단 13) — 선택자로 찾되 글이나 행이 다르면 같은 꼴 가운데 둘 다 같은 것 하나. 줄이 밀리는 목록에서
     `nth-child` 는 다른 행을 잡는다. 같은 것이 둘이면 어느 것인지 모르니 못 찾은 것으로 친다 */
  function seek(a){
    var e=null;if(!a||!a.sel)return null;
    function same(x){return excerpt(x)===a.said&&(!a.row||rowOf(x)===a.row);}
    try{e=D.querySelector(a.sel);}catch(x){}
    if(e&&(!a.said||same(e)))return e;
    if(!a.said||!D.querySelectorAll)return null;
    var pre=(/^\[data-pane=detail\] \[data-panel="\d+"\] /.exec(a.sel)||[''])[0],last=a.sel.slice(pre.length).split(' > ').pop().replace(/:nth-child\(\d+\)$/,'').replace(/#.*$/,'');
    var bit=a.said.replace(/…$/,'').replace(/\s+/g,'').slice(0,8),hit=[],l=[];
    try{l=D.querySelectorAll(pre+last);}catch(x){}
    for(var i=0;i<l.length&&hit.length<2;i++)
      if(!ours(l[i])&&String(l[i].textContent||'').replace(/\s+/g,'').indexOf(bit)>=0&&same(l[i]))hit.push(l[i]);
    return hit.length===1?hit[0]:null;
  }
  /* 이 화면의 틀을 세울 수 있나. 이 문서가 고른 자리는 고른 요소가 살아 있는 동안 그대로고, 화면이 그 요소를 갈아 끼웠으면 새 요소를 찾아 닻만 바꾼다.
     그 밖의 자리는 닻으로 다시 찾는다 */
  function locate(p){
    if(p.kind==='whole'||p.far||!p.r)return false;
    var mine=held(p),a=p.ar,e,b;
    if(mine&&!p.an)return true;
    if(mine&&p.an.a.isConnected!==false){b=p.an.a.getBoundingClientRect();return !!(b.width||b.height)||here(p);}
    if(!here(p))return false;
    if(!mine&&p.lr&&p.an&&p.an.a.isConnected)return true;
    e=seek(a);b=e&&e.getBoundingClientRect();
    if(!mine)p.lr=p.an=null;
    if(!b||(!b.width&&!b.height))return false;
    if(mine){
      p.an={a:e,x:p.r.x-(p.fixed?0:p.an.sx)+a.dx,y:p.r.y-(p.fixed?0:p.an.sy)+a.dy,sx:p.an.sx,sy:p.an.sy};p.ae=e;
      return true;
    }
    p.lr=toR(p.kind==='el'&&!a.dx&&!a.dy&&a.w===p.r.w&&a.h===p.r.h?b:{left:b.left-a.dx,top:b.top-a.dy,width:Math.min(p.r.w,window.innerWidth),height:p.r.h},p.fixed);
    anchor(p,e);
    return true;
  }
  /* 화면이 속을 갈아 끼우면(상세 판 바꾸기, 목록이 스스로 새로 고침) 틀을 다시 맞춘다 — 안 하면 앞 이슈의 틀이 다음 이슈 위에 남는다.
     우리가 그린 것도 이 눈에 걸리니, 어긋난 자리가 있을 때만 다시 그린다 */
  function follow(){
    var O=window.MutationObserver;
    if(!M){if(dom){dom.disconnect();dom=null;}if(siz){siz.disconnect();siz=null;}return;}
    /* 창 크기는 그대로인데 화면이 다시 놓인다(조수 창이 본문을 민다, 접은 묶음이 펴진다) — 틀이 앞 자리에 남지 않게 */
    if(!siz&&window.ResizeObserver){siz=new ResizeObserver(function(){if(M&&!drag&&!grab){placeFrames();if(M.open)paintHandles();}});siz.observe(D.body);}
    if(dom||!O)return;
    dom=new O(function(){
      if(!T.dom)T.dom=setTimeout(function(){
        T.dom=0;
        if(M&&M.places.some(function(p){return p.was!==here(p)||(p.vis&&p.an&&p.an.a.isConnected===false);})){T.tries=0;paint();}
      },120);
    });
    dom.observe(D.body,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden','data-panel']});
  }
  /* 끌어 고른 넓이(창 좌표)의 글(판단 35) — 넓이를 다 감싸는 가장 작은 요소와 넓이 안에 다 든 글 80자. `first` 는 그 안에 든 가장 긴 글의 요소다 —
     감싼 요소는 목록 전체이기 쉬워 돌아온 화면에서 다시 찾을 닻으로는 이것이 낫다 */
  function areaInfo(v){
    var el=D.elementFromPoint(v.x+v.w/2,v.y+v.h/2),said=[],first=null;
    while(el&&el!==D.body&&el!==D.documentElement){
      var b=el.getBoundingClientRect();
      if(!ours(el)&&b.left<=v.x+1&&b.top<=v.y+1&&b.right>=v.x+v.w-1&&b.bottom>=v.y+v.h-1)break;
      el=el.parentElement;
    }
    if(!el||el===D.documentElement)el=D.body;
    try{
      var tw=D.createTreeWalker(el,4),n=0,len=0,top=1;
      while(tw.nextNode()&&n++<4000&&len<120){
        var t=tw.currentNode,s=squash(t.nodeValue);if(!s||ours(t.parentElement)||t.parentElement.closest('.msr'))continue;
        if(mail&&t.parentElement.closest('input,textarea,select,[contenteditable]'))continue;      /* 적던 글과 고른 값은 안 보낸다 */
        var rg=D.createRange();rg.selectNodeContents(t);var q=rg.getBoundingClientRect();
        if(q.width&&q.left>=v.x-1&&q.top>=v.y-1&&q.right<=v.x+v.w+1&&q.bottom<=v.y+v.h+1){said.push(s);len+=s.length+1;if(s.length>top){top=s.length;first=t.parentElement;}}
      }
    }catch(e){}
    var t2=squash(said.join(' '));
    return {el:el===D.body?null:el,first:first,said:t2.length>80?t2.slice(0,79)+'…':t2};
  }

  /* ── 굽기(판단 4·47·49) — 고른 순간 그 창을 한 번 굽고(`wdBake`) 그 자리를 오린다. 손잡이로 넓이를 고치면 같은 구운 그림에서 다시 오린다 ── */
  /* 굽기 자산이 없는 문서(패널·별도 창)는 받아 싣는다. 리포트 창은 nonce 하나만 열려 있어 글로 받아 그 nonce 로 싣는다 */
  function need(){
    if(window.wdBake)return Promise.resolve();
    if(!window.wdBakeUrl)return Promise.reject(new Error('bake'));
    if(!bakeP)bakeP=fetch(WDB+window.wdBakeUrl,{credentials:'same-origin'})
      .then(function(r){if(!r.ok)throw new Error(r.status);return r.text();})
      .then(function(t){var s=D.createElement('script');if(NONCE)s.nonce=NONCE;s.textContent=t;(D.head||D.documentElement).appendChild(s);if(!window.wdBake)throw new Error('bake');})
      .catch(function(e){bakeP=null;throw e;});
    return bakeP;
  }
  /* 셸 창에도 굽기를 싣는다 — 셸 틀 자리는 셸 창을 따로 구워 오린다(판단 32) */
  function needFar(w){
    if(w.wdBake)return Promise.resolve();
    if(!w.__mkBake)w.__mkBake=new Promise(function(ok,no){
      var s=w.document.createElement('script');s.src=WDB+(window.wdBakeUrl||'');s.setAttribute('data-mk-bake','');
      s.onload=function(){if(w.wdBake)ok();else no(new Error('bake'));};s.onerror=function(){w.__mkBake=null;no(new Error('bake'));};
      w.document.head.appendChild(s);
    });
    return w.__mkBake;
  }
  function loadImg(b){
    return new Promise(function(ok,no){
      var u=URL.createObjectURL(b),im=new Image();
      im.onload=function(){URL.revokeObjectURL(u);ok(im);};im.onerror=function(){URL.revokeObjectURL(u);no(new Error('img'));};
      im.src=u;
    });
  }
  /* 셸 그림 위 칸 자리에 칸 그림을 얹는다 — 담당자에게 가는 그림은 늘 창 전체라, 셸 틀 자리도 셸 창 한 장이어야 한다. `f` 는 칸 틀의 셸 좌표, `vw` 는
     셸 창 폭, `cv` 는 칸 위에 얹힌 셸의 층(덮개 메뉴·빠른 액션)이라 셸 그림에서 도로 얹는다 */
  function joined(a,o,f,vw,cv){
    return Promise.all([loadImg(a.blob),loadImg(o.blob)]).then(function(im){
      var c=D.createElement('canvas'),g=c.getContext('2d'),k=im[0].naturalWidth/vw;
      c.width=im[0].naturalWidth;c.height=im[0].naturalHeight;
      g.drawImage(im[0],0,0);g.drawImage(im[1],f.left*k,f.top*k,f.width*k,f.height*k);
      cv.forEach(function(r){g.drawImage(im[0],r.left*k,r.top*k,r.width*k,r.height*k,r.left*k,r.top*k,r.width*k,r.height*k);});
      return jpeg(c,0.92).then(function(b){if(!b)throw new Error('jpeg');return {blob:b,masked:(a.masked||0)+(o.masked||0)};});
    });
  }
  function bake(p){
    if(CFG.shot==='off'||p.kind==='area'&&!p.r){p.pic='';return;}
    var w=p.far?far.win():window,both=!!(mail&&p.far),lim=K('shot',5000),tok={},bk={};
    p.pic='wait';p.picT=now();p.job=tok;p.bk=null;p.sto=null;p.w0=window.innerWidth;p.h0=window.innerHeight;
    if(!w){p.pic='bad';return;}
    /* 그 창을 읽는 때의 스크롤 — 굽기 자산을 받아 실은 뒤 읽으면 그새 폰 시트가 화면을 밀었을 수 있다 */
    function go(){bk.vw=w.innerWidth;bk.vh=w.innerHeight;bk.sx=p.far?0:sx();bk.sy=p.far?0:sy();
      if(!both)return w.wdBake();
      var f=far.frame(),cv=far.covers();
      return Promise.all([w.wdBake(),window.wdBake()]).then(function(r){return joined(r[0],r[1],f,bk.vw,cv);});
    }
    var job;
    if(w.wdBake&&(!both||window.wdBake)){try{job=Promise.resolve(go());}catch(e){job=Promise.reject(e);}}
    else job=(both?Promise.all([needFar(w),need()]):p.far?needFar(w):need()).then(go);
    p.done=Promise.race([job.then(function(o){
      try{if(o.url)URL.revokeObjectURL(o.url);}catch(e){}
      bk.masked=o.masked||0;
      return loadImg(o.blob);
    }),wait(lim)]).then(function(im){
      if(p.job!==tok)return;
      if(!im){miss(p);return;}
      bk.img=im;p.bk=bk;return cut(p);
    }).catch(function(){if(p.job===tok)miss(p);});
    aloft(p,p.done);
  }
  /* 이 자리의 그림이 저장에 들 때까지 `fly` 가 선다 — 그새 화면을 옮기면 붙든다(아래 `navigate`) */
  function aloft(p,job){
    var f=p.fly=Promise.resolve(job).then(function(){return p.sto;}).then(function(){if(p.fly===f)p.fly=null;});
  }
  function miss(p){p.pic='bad';p.picT=now();p.blob=null;put(p);paintRow(p);}
  function col(name,dflt){
    var v='';
    try{v=FLOAT?getComputedStyle(box||D.body).getPropertyValue('--mk-'+name):getComputedStyle(D.documentElement).getPropertyValue('--'+name);}catch(e){}
    return (v||'').trim()||dflt;
  }
  function jpeg(c,q){return new Promise(function(ok){try{c.toBlob(function(b){ok(b);},'image/jpeg',q);}catch(e){ok(null);}});}
  /* 오리기 — 설정 `mark.shot`: crop 은 그 자리만, ring 은 창 전체에 자리 테 두 겹. 담당자에게 보낼 때는 늘 ring 이다 — 담당자의 카드가 창 전체 그림을
     그 자리 둘레로 오려 보이므로, 오린 그림을 보내면 엉뚱한 곳이 선다 */
  function cut(p){
    var bk=p.bk,im=bk.img,k=im.naturalWidth/bk.vw,r=vr(p),c=D.createElement('canvas'),g;
    if(p.kind==='whole'||CFG.shot==='ring'){
      c.width=im.naturalWidth;c.height=im.naturalHeight;g=c.getContext('2d');g.drawImage(im,0,0);
      if(p.kind!=='whole'){
        var o=6*k,i=3*k;
        [[o,col('surface','#fff')],[i,col('accent','#0b63ce')]].forEach(function(s){g.lineWidth=s[0];g.strokeStyle=s[1];g.strokeRect((r.x-4)*k,(r.y-4)*k,(r.w+8)*k,(r.h+8)*k);});
      }
    }else{
      /* 구운 창 밖은 그림에 없다 — 창 안과 겹친 곳만 오린다 */
      var x=Math.max(0,r.x),y=Math.max(0,r.y),x2=Math.min(bk.vw,r.x+r.w),y2=Math.min(bk.vh,r.y+r.h);
      if(x2-x<1||y2-y<1){miss(p);return;}
      c.width=Math.max(1,Math.round((x2-x)*k));c.height=Math.max(1,Math.round((y2-y)*k));g=c.getContext('2d');
      g.drawImage(im,x*k,y*k,(x2-x)*k,(y2-y)*k,0,0,c.width,c.height);
    }
    var tok=p.job;
    return jpeg(c,0.85).then(function(b){return b&&b.size>MAX_PIC?jpeg(c,0.7):b;}).then(function(b){
      if(p.job!==tok)return;
      if(!b||b.size>MAX_PIC){miss(p);return;}
      if(p.url)URL.revokeObjectURL(p.url);
      p.blob=b;p.url=URL.createObjectURL(b);p.pic='ok';p.picT=now();if(mail)p.masked=bk.masked||0;paintRow(p);
      p.sto=ST.putPic(p.mid,p.n,b).then(function(ok){if(ok&&p.job===tok)put(p);});     /* 그림이 먼저 들어야 다른 문서가 「찍었다」를 보고 읽을 수 있다 */
    });
  }
  /* 다른 문서가 구운 그림 — 보일 때 읽는다. 못 읽은 것은 못 찍은 것(`bad`)이 아니다 — 그림은 저장에 있을 수 있으니 칸이 보이는 동안 뜸을 두고
     다시 읽는다(p.no 못 읽은 횟수, p.nap 쉬는 중). `UNREAD` 번(7초쯤) 못 읽으면 그림이 사라졌을 수 있어 손으로 다시 찍는 단추를 준다(`renew`) —
     저절로 굽지는 않는다. 그 뒤에도 가끔 읽어 보고 읽히면 그림을 세운다 */
  function fetchPic(p){
    if(p.ask||p.nap||p.url||p.pic!=='ok')return;
    var at=p.ask=p.picT||1;
    ST.getPic(M.id,p.n).then(function(b){
      p.ask=0;if(p.picT!==at&&at!==1||p.url)return;
      if(b){p.blob=b;p.url=URL.createObjectURL(b);p.no=0;}
      else{p.no=(p.no||0)+1;p.nap=setTimeout(function(){p.nap=0;paintRow(p);},Math.min(500*Math.pow(2,p.no),15000))||1;}
      paintRow(p);
    });
  }
  /* 그림 합이 요청 상한을 넘으면 JPEG 질만 낮춘다. 그래도 넘으면 큰 것부터 그림 없이 간다 */
  function squeeze(pics){
    function sum(){return pics.reduce(function(a,x){return a+x.b.size;},0);}
    if(sum()<=MAX_SUM)return null;
    return Promise.all(pics.map(function(x){
      return loadImg(x.b).then(function(im){
        var c=D.createElement('canvas');c.width=im.naturalWidth;c.height=im.naturalHeight;c.getContext('2d').drawImage(im,0,0);
        return jpeg(c,0.6);
      }).then(function(b){if(b&&b.size<x.b.size)x.b=b;},function(){});
    })).then(function(){
      while(pics.length&&sum()>MAX_SUM)pics.splice(pics.indexOf(pics.reduce(function(a,x){return x.b.size>a.b.size?x:a;})),1);
    });
  }
  function drop(p){p.job=null;if(p.url){try{URL.revokeObjectURL(p.url);}catch(e){}p.url='';}p.blob=null;p.no=0;if(p.nap){clearTimeout(p.nap);p.nap=0;}}

  /* ── 자리 고르기 ── */
  /* 누른 곳의 글 — 담당자에게 가는 것은 입력칸의 값을 안 싣는다 */
  function saidOf(el,sp){return mail?mail.excerpt(el):sp.said||excerpt(el);}
  /* 누른 요소(el), 화면 전체(null) — 셸 틀(far)도 이 길이다 */
  function pick(el){
    if(!canPick())return;
    var pn=el?null:openPanel(),scope=el?panelOf(el):(pn&&M&&M.screens.some(function(c){return c.key===keyOf(markPath(pn));})?pn:null),sp=spotOf(el,scope);
    add(el?'el':'whole',sp,el,scope,null);
  }
  /* 끌어 그린 넓이(창 좌표) */
  function pickArea(v,fixed){
    if(!canPick())return;
    var info=areaInfo(v),scope=info.el?panelOf(info.el):null,sp=spotOf(info.el,scope);
    add('area',sp,info.el,scope,{v:v,fixed:fixed,said:info.said,first:info.first});
  }
  function add(kind,sp,el,scope,area){
    pull();
    if(sending()){tell('담는 중이다');return;}
    if(M&&M.places.length>=CFG.cap){tell('자리는 '+CFG.cap+'곳까지다');return;}
    if(mail&&!M&&mail.full()){tell('한 번에 '+mail.cap()+'까지다 — 담은 것을 먼저 보낸다');return;}
    var key=keyOf(sp.path),p={kind:kind,el:el,far:!!sp.far,sp:sp,zone:sp.zone||'',note:'',ar:null,pic:'',picT:now(),own:ST.me,w0:window.innerWidth,h0:window.innerHeight,bk:null,blob:null,url:''};
    if(mail)p.safe=1;
    if(kind==='area'){p.fixed=area.fixed;p.r=toR({left:area.v.x,top:area.v.y,width:area.v.w,height:area.v.h},area.fixed);p.selector=sp.selector;p.said=area.said;p.ae=area.first||el;}
    else if(el){p.fixed=p.far||fixedOf(el);p.r=toR(sp.r,p.fixed);p.selector=sp.selector;p.said=saidOf(el,sp);p.ae=el;}
    else{p.fixed=true;p.r=null;p.selector='';p.said='';}
    if(p.r)anchor(p,el||p.ae);
    if(p.r&&!p.far&&p.ae)p.ar={sel:p.ae===el?p.selector:cssPath(p.ae,panelOf(p.ae)),said:excerpt(p.ae),row:rowOf(p.ae),dx:0,dy:0};
    /* 번호는 저장을 읽은 그 자리에서 매긴다 — 다른 문서가 그새 더했어도 안 겹친다 */
    p.mid=ST.update(function(s){
      if(!s.mark){s.mark=ST.blank();made=s.mark.id;}
      var m=s.mark,i=0;
      while(i<m.screens.length&&m.screens[i].key!==key)i++;
      if(i===m.screens.length)m.screens.push({key:key,path:sp.path,title:sp.title,vw:window.innerWidth,vh:window.innerHeight});
      p.n=++m.seq;p.s=i;m.places.push(pack(p));m.cur=p.n;
      return m.id;
    });
    if(kept){kept.places.forEach(drop);kept=null;}
    if(!M||M.id!==p.mid)M={id:p.mid,places:[],open:false};
    M.places.push(p);
    quit();pickT=now();
    bake(p);                         /* 틀을 그리기 전에 — 굽기는 `.markui` 를 빼고 읽는다 */
    put(p);
    openBox(p);
  }

  /* 굽다가 끊긴 자리 — 새로 고쳤거나 붙들지 못한 이동(아래 `navigate`)이다. 그 화면에 다시 서면 이 문서가 이어받아 굽는다. 문서마다 한 번만
     한다 — 두 창이 같은 화면을 보면서 둘 다 못 굽는 자리면 서로 끝없이 이어받는다. 셸 틀 자리는 요소를 다시 못 찾아 그대로 「못 찍음」이다.
     저장에 적힌 것만 본다 — 이 문서가 못 읽었을 뿐인 그림을 지금 화면으로 덮으면 찍은 때의 그림이 사라진다 */
  function rescue(p){
    if(p.pic!=='bad'||held(p)||p.far||CFG.shot==='off'||!ready||sending()||tried[M.id+'|'+p.n]||D.hidden||!front()||!here(p))return;
    var sm=ST.get(),q=sm&&sm.id===M.id&&byN(sm.places,p.n);
    if(!q||!(q.pic==='bad'||(q.pic==='wait'&&now()-q.picT>=STALE)))return;
    if(p.kind!=='whole'){
      if(!p.vis||!p.lr||!p.an)return;
      var c=nowR(p);if(c.h<=window.innerHeight&&(c.y<0||c.y+c.h>window.innerHeight))return;      /* 창 밖이면 굴려서 보일 때 굽는다 */
    }
    tried[M.id+'|'+p.n]=1;adopt(p);bake(p);put(p);paintRow(p);
  }
  /* 다른 문서가 고른 자리를 이 문서의 것으로 — 다시 찾은 틀(`lr`)과 요소를 제 자리로 삼는다 */
  function adopt(p){
    if(p.kind!=='whole'){p.r=p.lr;p.lr=null;p.el=p.ae=p.an.a;rebase(p);}
    if(mail&&p.kind==='el'&&!p.said)p.said=mail.excerpt(p.el);        /* `scrub` 이 비운 글 */
    p.mid=M.id;p.own=ST.me;
  }
  /* 응답이 오기 전에 이 문서가 찍은 자리 — 이제 어느 갈래인지 아니 글과 그림을 그 갈래의 규칙으로 다시 짓는다. 자리는 아직 눈앞에 있다 */
  function resafe(){
    if(M)M.places.forEach(function(p){
      if(p.safe||!held(p))return;
      p.safe=1;p.said=p.kind==='area'?areaInfo(vr(p)).said:p.el?mail.excerpt(p.el):'';
      rebase(p);bake(p);put(p);
    });
  }
  function mayRenew(p){return !held(p)&&!p.far&&here(p)&&(p.kind==='whole'||!!(p.vis&&p.lr&&p.an));}
  /* 끝내 못 읽는 그림 — 사람이 눌렀을 때만 지금 화면으로 다시 찍는다 */
  function renew(p){
    if(sending()){tell('담는 중이다');return;}
    if(!mayRenew(p))return;
    adopt(p);p.no=0;p.w0=window.innerWidth;p.h0=window.innerHeight;retake(p);
  }

  /* ── 틀(판단 36·43·51) — 고른 자리는 실선 + 옅은 채움 + 번호, 지금 자리만 손잡이. 셸 자리는 셸 창의 테(far.place)가 든다 ── */
  function paintFrames(){
    if(!layer){layer=mk('div','markui mklayer');layer.setAttribute('aria-hidden','true');D.body.appendChild(layer);}
    clear(layer);
    if(!M)return;
    layer.classList.toggle('calm',!M.open&&!on);
    var cur=M.open&&!on&&!view,lost=false;
    M.places.forEach(function(p){
      p.was=here(p);p.vis=locate(p);rescue(p);
      var gone0=!p.vis&&p.kind!=='whole'&&!p.far&&p.was&&T.tries>1;      /* 늦게 그려지는 화면이면 곧 찾는다 — 두 번 더 찾은 뒤에 말한다 */
      if(gone0!==!!p.lost){p.lost=gone0;paintRow(p);}
      if(!p.vis){if(p.kind!=='whole'&&!p.far&&here(p))lost=true;return;}
      var fr=mk('div','mkfr'+(p===M.cur&&cur&&hold(p)?' cur':'')+(p.fixed?' fx':'')+(!M.open&&!on?' calm':'')+(nowR(p).y<28?' nb':'')+(nowR(p).x+44>window.innerWidth?' re':''));
      fr.setAttribute('data-n',String(p.n));fr.mkp=p;
      if(phone())fr.style.pointerEvents='none';     /* 폰은 틀 안을 긁으면 화면이 넘어간다 — 넓이는 손잡이로 고친다 */
      setFr(fr,p);
      fr.appendChild(mk('span','mkno',String(p.n)));
      layer.appendChild(fr);
    });
    /* 늦게 그려지는 화면 — 뜬 지 얼마 안 됐으면 몇 번 더 찾는다 */
    if(lost&&(T.tries=(T.tries||0)+1)<=6){clearTimeout(T.seek);T.seek=setTimeout(paintFrames,800);}
    paintHandles();arrive();
  }
  /* 틀 하나의 자리 — 붙박이는 창 좌표, 나머지는 문서 좌표. 둘 다 닻이 따로 움직인 만큼 더한다 */
  function setFr(fr,p){
    var d=drift(p),r=p.lr||p.r;
    fr.style.left=(r.x+d.x)+'px';fr.style.top=(r.y+d.y)+'px';fr.style.width=r.w+'px';fr.style.height=r.h+'px';
  }
  function placeFrames(){
    if(!layer)return;
    for(var i=0;i<layer.children.length;i++){var fr=layer.children[i];if(fr.mkp){rescue(fr.mkp);setFr(fr,fr.mkp);}}
  }
  var CORNER={nw:'왼쪽 위',ne:'오른쪽 위',sw:'왼쪽 아래',se:'오른쪽 아래'};
  /* 손잡이(판단 15·16·42) — 이 문서가 구운 지금 자리에만 넷. DOM 에서는 메모 칸 바로 앞이라 메모 칸에서 Shift+Tab 으로 닿는다. 창 좌표(fixed)로 선다 */
  function paintHandles(){
    var hs=box&&box.hs;if(!hs)return;
    var p=M&&M.cur,show=p&&M.open&&!on&&!view&&p.vis&&hold(p);
    if(!show){clear(hs);hs.p=null;return;}
    if(hs.p!==p){
      clear(hs);hs.p=p;
      ['nw','ne','sw','se'].forEach(function(c){
        var h=mk('button','markui mkh');h.type='button';h.setAttribute('data-c',c);
        h.setAttribute('aria-label','자리 '+p.n+' 넓이 — '+CORNER[c]+' 손잡이');
        h.addEventListener('keydown',function(e){nudge(e,c);});
        hs.appendChild(h);
      });
    }
    var r=nowR(p),bb=box.getBoundingClientRect();
    for(var i=0;i<hs.children.length;i++){
      var h=hs.children[i],c=h.getAttribute('data-c'),x=c[1]==='w'?r.x:r.x+r.w,y=c[0]==='n'?r.y:r.y+r.h;
      h.style.left=x+'px';h.style.top=y+'px';
      /* 메모 칸 밑에 든 모서리 — 손잡이는 칸 안에 서서 칸의 글을 덮는다 */
      h.style.visibility=D.activeElement!==h&&!grab&&x>=bb.left&&x<=bb.right&&y>=bb.top&&y<=bb.bottom?'hidden':'';
    }
  }
  /* 넓힐 수 있는 끝은 그 자리를 구운 창 안(판단 16) — 굽기 전이면 지금 창 */
  function clampR(r,p){
    var bk=p.bk,mn=K('mkMin',8),bx=p.fixed?0:(bk?bk.sx:sx()),by=p.fixed?0:(bk?bk.sy:sy()),bw=bk?bk.vw:window.innerWidth,bh=bk?bk.vh:window.innerHeight;
    r.w=Math.max(mn,Math.min(r.w,bw));r.h=Math.max(mn,Math.min(r.h,bh));
    r.x=Math.max(bx,Math.min(r.x,bx+bw-r.w));r.y=Math.max(by,Math.min(r.y,by+bh-r.h));
    return r;
  }
  function moveBy(p,c,r0,dx,dy){
    var r={x:r0.x,y:r0.y,w:r0.w,h:r0.h},mn=K('mkMin',8);
    if(c==='move'){r.x+=dx;r.y+=dy;}
    else{
      if(c[1]==='w'){r.x+=dx;r.w-=dx;}else r.w+=dx;
      if(c[0]==='n'){r.y+=dy;r.h-=dy;}else r.h+=dy;
      if(r.w<mn){if(c[1]==='w')r.x-=mn-r.w;r.w=mn;}
      if(r.h<mn){if(c[0]==='n')r.y-=mn-r.h;r.h=mn;}
    }
    p.r=clampR(r,p);
    var fr=layer&&layer.querySelector('.mkfr.cur');
    if(fr)setFr(fr,p);
    paintHandles();
  }
  /* 손잡이를 놓으면 같은 구운 그림에서 다시 오린다(판단 47) */
  function recut(p){
    clearTimeout(T.cut);p.picT=now();         /* 그림이 없는 자리도 고친 때를 남긴다 — 담는 사이 고쳤는지 다음 문서가 이것으로 안다(`took`) */
    paintRow(p);put(p);
    if(p.bk&&p.bk.img)aloft(p,new Promise(function(ok){T.cut=setTimeout(function(){if(p.bk){p.pic='wait';p.picT=now();paintRow(p);p.job={};p.done=cut(p)||p.done;}ok(p.done);},120);}));
  }
  /* 초점 둔 손잡이에서 방향키 8px(`K.mkStep`), Shift 와 함께 1px — 처리기는 손잡이 요소에 단다 */
  function nudge(e,c){
    var p=M&&M.cur,k=e.key;
    if(!p||!/^Arrow(Left|Right|Up|Down)$/.test(k))return;
    e.preventDefault();e.stopPropagation();
    var st=e.shiftKey?1:K('mkStep',8);
    moveBy(p,c,p.r,k==='ArrowLeft'?-st:k==='ArrowRight'?st:0,k==='ArrowUp'?-st:k==='ArrowDown'?st:0);
    recut(p);
  }

  /* ── 메모 칸(판단 7·9·11·12·20·41) ── */
  /* 칸을 연다 — 열린 칸은 모든 문서 가운데 하나다(판단 19). p 는 방금 고른 자리: 둘째부터는 그 자리의 한 줄에 커서가 선다(판단 11) */
  function openBox(p){
    if(!M)return;
    var id=M.id;
    if(on)quit();ask=false;
    if(!ST.update(function(s){if(!s.mark||s.mark.id!==id)return false;s.mark.box=ST.me;return true;})){pull();paint();return;}
    if(!M.open)under=layers();
    M.open=true;pull();
    if(!box)buildBox();
    if(box.ta.value!==M.memo)box.ta.value=M.memo||'';
    if(say&&!say.link)say=null;
    paint();
    if(M.cur&&M.cur.far)try{window.focus();}catch(e){}       /* 초점이 셸에 있으면 칸으로 — 안 옮기면 친 글이 셸로 간다 */
    var ta=p&&M.places.length>1&&p.noteEl||box.ta,sec=M.cur&&box.gs[M.cur.s];
    ta.focus();
    if(sec&&box.list.getBoundingClientRect)seeRow(sec,M.cur.row);
  }
  /* 목록을 지금 자리로 굴린다 — 묶음 머리부터 보이되, 목록이 낮아 자리 줄이 잘리면 줄을 먼저 보인다 */
  function seeRow(sec,row){
    var L=box.list.getBoundingClientRect(),s=sec.getBoundingClientRect(),r=row&&row.getBoundingClientRect(),d=s.top-L.top;
    if(r&&r.height&&r.bottom-d>L.bottom)d=Math.min(r.top-L.top,r.bottom-L.bottom);
    box.list.scrollTop+=d;
  }
  /* 적던 글을 저장에 — 칸을 접거나 떠나기 전. 글 칸의 input 도 부른다 */
  function stash(){
    if(!M||!box||!M.open)return;
    var id=M.id,v=M.memo=box.ta.value;
    ST.update(function(s){if(s.mark&&s.mark.id===id)s.mark.memo=v;});
  }
  function unbox(){
    stash();M.open=false;unpad();
    if(phone())D.body.classList.remove('navhide');          /* 시트가 자리를 보이려고 굴린 탓에 숨은 하단 메뉴 — 다른 화면으로 갈 길이다 */
    var id=M.id;ST.update(function(s){if(s.mark&&s.mark.id===id&&s.mark.box===ST.me)s.mark.box='';});
  }
  /* 칸을 접는다 — 마크는 표지로 남는다. 자리도 글도 없으면 남길 것이 없다 */
  function foldBox(quiet){
    if(!M||!M.open)return;
    unbox();
    if(!M.places.length&&!(M.memo||'').trim()){ST.clear(M.id);shut();}
    paint();
    if(!quiet&&!phone())back(box,chip&&chip.go,snd||tog);
  }
  function buildBox(){
    box=mk('div','markui markbox');box.setAttribute('role','dialog');box.setAttribute('aria-label','마크 메모');
    var head=mk('div','markhead'),where=mk('div','markwhere');head.appendChild(where);
    var fold=ib('btn sm ghost mkfold','expand_more','메모 칸 접기 — 마크는 남는다','접기',function(){foldBox();});
    head.appendChild(fold);
    var list=mk('div','mkgs');
    var none=mk('p','mknone','자리가 없다 — 메모와 화면 주소만 간다');
    var more=btn('btn sm mkadd','자리 더하기','add',function(){startAdd();});
    var cap=mk('p','mknone',''),tip=mk('p','mknone mktip'),warn=mk('p','mkwarn'),wi=icon('report_problem');
    if(wi)warn.appendChild(wi);
    warn.appendChild(mk('span',null,'이 브라우저에는 마크를 둘 수 없다 — 화면을 옮기기 전에 담아라'));warn.setAttribute('role','status');
    tip.textContent='다른 화면으로 가도 이 마크가 따라간다';
    var hs=mk('div','mkhs');
    var lab=mk('label','mklab','메모 — 첫 줄이 제목이 된다');
    var ta=mk('textarea','markmemo');ta.rows=3;ta.placeholder='무엇이 불편한가 — 첫 줄이 제목이 된다';ta.id='mkmemo';lab.setAttribute('for','mkmemo');
    ta.value=M.memo||'';
    var err=mk('div','markerr');err.setAttribute('aria-live','polite');
    /* 단추 꼴(docs/console-screens.md) — 채운 단추는 주 동작 「담기」 하나, 나머지는 ghost. 상자 안 동작이라 sm. */
    /* 오류·되돌리기 줄까지 바닥에 붙인다 — 폰 시트는 자리가 둘만 돼도 넘쳐서, 흘러가면 빼고 난 되돌리기를 못 본다 */
    var foot=mk('div','mkfoot'),oth=mk('p','mknone mkoth');
    var row=mk('div','btns');
    var save=mk('button','btn sm','담기');save.type='button';
    /* 담당자에게 보내는 갈래 — 채운 단추가 담고 보내고, 둘째가 담고 더 찍는다. 글은 묶음의 수를 따라 바뀐다(`words`) */
    var next=mail?btn('btn sm ghost','',null,null):null;
    if(mail){box.classList.add('mkmail');save.title='Ctrl+Enter';next.title='Ctrl+Shift+Enter';warn.children[warn.children.length-1].textContent='이 브라우저에는 마크를 둘 수 없다 — 화면을 옮기기 전에 보내라';}
    /* 세션 갈래의 대상은 상자를 연 순간이 아니라 지금 화면의 이슈다(이슈 #1232) — 상자가 열린 뒤에도 패널은 바뀔 수 있다
       (flow.js 의 키보드 포커스 고르기. 올려 놓기로는 고르지 않는다, 이슈 #20090). 그래서 단추는 늘 만들어 두고, 패널이 바뀔 때마다
       글(대상 번호)과 보임을 다시 맞추고, 누를 때 한 번 더 읽는다. 화면이 하나인 마크의 패널 안 자리는 그 패널의
       이슈만 대상이 된다 — 다른 이슈 패널로 바뀌었으면 그 마크를 남의 세션에 보내지 않는다. 화면이 여럿이면 지금 화면의 세션이 다 받는다(#20568 판단 27). */
    var toS=mk('button','btn sm ghost','');toS.type='button';
    var cancel=mk('button','btn sm ghost','버리기');cancel.type='button';
    row.appendChild(save);if(next)row.appendChild(next);row.appendChild(toS);row.appendChild(cancel);
    /* 팀원 콘솔에만(#20110 판단 52) — 마크는 팀 이슈가 되지 않는다. 담당자에게 간 줄 알고 기다리지 않게 */
    var note=mail?mk('p','marknote'):mate?mk('p','marknote','담은 마크는 내 인박스에만 남는다. 담당자에게는 「화면 보내기」로 보낸다.'):null;
    /* 묶음이 차서 못 담을 때의 까닭과, 담은 것을 먼저 보내는 단추 — 쓰는 마크가 있으면 목록이 안 서서 여기 말고는 보낼 길이 없다 */
    var jam=mail?mk('div','mkjam'):null,ahead=jam&&btn('btn sm ghost','',null,function(){mail.send();});
    if(jam){jam.setAttribute('role','status');jam.appendChild(mk('span'));jam.appendChild(ahead);foot.appendChild(jam);}
    [head,list,none,more,cap,warn,tip,hs,lab,ta].forEach(function(x){box.appendChild(x);});
    if(note)box.appendChild(note);
    foot.appendChild(err);foot.appendChild(oth);foot.appendChild(row);box.appendChild(foot);box.gs={};box.gopen={};box.tip=tip;box.warn=warn;
    box.where=where;box.list=list;box.none=none;box.more=more;box.cap=cap;box.hs=hs;box.ta=ta;box.err=err;box.save=save;box.toS=toS;box.fold=fold;box.aim=aim;box.next=next;
    D.body.appendChild(box);
    var busyS=false,posting=false;
    function words(){
      if(!next||!M||posting)return;
      var on1=M.places.filter(function(p){return !p.hide&&(p.pic==='ok'||p.pic==='wait');}),t=mail.box(on1.length),n=on1.reduce(function(a,p){return a+(p.masked||0);},0);
      save.textContent=t.done;save.disabled=!!t.jam;next.textContent=t.more;next.disabled=t.full||!!t.jam;
      note.textContent=on1.length?'지금 화면을 팀원 모두가 본다 — 보낸 뒤에는 지울 수 없다'+(n?' · 입력칸 '+n+'곳은 가렸다':''):'그림 없이 메모와 자리만 간다 — 보낸 뒤에는 지울 수 없다';
      jam.style.display=t.jam?'':'none';jam.children[0].textContent=t.jam;ahead.textContent=t.first;ahead.style.display=t.first?'':'none';
    }
    function target(){
      var i=liveIssue(),g=M?used(M):[],c=g.length===1&&M.screens[g[0]],pn=c&&/#sel=issue-(\d+)$/.exec(c.key);
      return pn&&pn[1]!==i?'':i;
    }
    function aim(){
      words();
      if(busyS)return;
      var i=target();
      /* .btn 의 display 가 [hidden] 을 덮는다 — 스타일로도 숨긴다 */
      toS.hidden=!i;toS.style.display=i?'':'none';
      var far1=i&&M?M.places.filter(function(p){return !here(p);}).length:0;
      oth.style.display=far1?'':'none';oth.textContent=far1?'#'+i+' 세션에 보내면 다른 화면의 자리 '+far1+'곳도 함께 간다':'';
      if(!i)return;
      toS.textContent='#'+i+' 세션에 보내기';
      toS.title='#'+i+' 의 산 세션에 메모와 자리 그림을 보낸다 — '+(mail?'담당자에게는 안 간다':'인박스에는 안 담는다');
    }
    aim();
    var MO=window.MutationObserver,pn=D.querySelector('[data-pane=detail]');
    if(MO&&pn){
      watch=new MO(aim);
      watch.observe(pn,{subtree:true,childList:true,attributes:true,attributeFilter:['hidden','data-live','data-iid','data-panel']});
    }
    cancel.addEventListener('click',function(){discard();});
    ta.addEventListener('input',function(){err.textContent='';stash();});
    ta.addEventListener('keydown',function(e){
      if(e.isComposing)return;
      if(e.key==='Escape')escText(e);
      else sendKey(e);
    });
    function memoOf(){
      var memo=ta.value.trim();
      if(!memo){err.textContent='메모를 한 줄 적어라';ta.focus();return null;}
      return memo;
    }
    /* 두 갈래가 같은 폼(token·payload, 그림이 있으면 pic<n>)·같은 응답 꼴({error} 또는 결과)을 쓴다. 도는 동안 두 단추를 다 막고, 누른
       단추 글을 busy 로 바꿔 둔다(.markerr 는 빨강이라 진행 글을 거기 쓰지 않는다). 저장에 담는 중 표식을 먼저 적어 다른 창에서 또 담지 않게 한다.
       찍는 중인 자리가 있으면 그 자리의 남은 시간만 기다린다(판단 49) */
    /* `at` 은 앞자리 없는 앱 경로다 — 서버가 같은 마크를 가르는 열쇠(markonce.py)이자 다음 문서가 물을 때 주는 값이다. 접두는 여기서 붙인다 */
    /* `how` 는 묶음에 담은 뒤 할 일이다 — `done` 보낸다, `more` 더 찍는다. 답을 못 듣고 떠나면 다음 문서가 알아야 해서 표식과 함께 적는다 */
    function post(at,memo,btn0,busy,fail,done,how){
      var label=btn0.textContent,id=M.id,pics=[],url=WDB+at;
      pull();
      if(!M||M.id!==id){tell('이 마크는 다른 창에서 끝났다');return;}
      if(sending()){err.textContent='담는 중이다';return;}
      claim(id);stash();                    /* 보내는 글과 저장의 글을 맞춘다 — 답이 오면 둘을 견준다(`took`) */
      var me=job={id:id,t0:now(),t:toS===btn0||how==='done'?'보내는 중이다':'담는 중이다'};me.p=new Promise(function(ok){me.end=ok;});
      function mark(v){
        me.v=v;ST.update(function(s){var m=s.mark;if(!m||m.id!==id)return;unmark(m);if(v){m.send=v;m.at=at;if(how)m.how=how;}});
        if(M&&M.id===id){M.send=v;M.left=0;}
      }
      function rest(){save.disabled=false;toS.disabled=false;btn0.textContent=label;busyS=posting=false;aim();}
      function over(){if(job===me)job=null;me.end();}
      function again(t){
        rest();mark(0);over();
        if(leave||me.free)ST.update(function(s){if(s.mark&&s.mark.id===id)s.mark.miss=at;});     /* 붙든 이동이 곧 이어진다 — 까닭은 다음 화면이 말한다(`missed`) */
        err.textContent=t;if(!M||!M.open)tell(t);
      }
      /* 답을 못 들었다. 서버는 받았을 수 있으니 표식을 두고 묻는다(`chase`) — 표식을 지우면 같은 마크가 또 담긴다. 떠나며 끊긴 것이면 다음 문서가
         묻는다. 셸이 걷히면 끊김이 이 칸의 `pagehide` 보다 먼저 오기도 해서 한 박자 뒤에 가른다 */
      function broke(){
        setTimeout(function(){
          if(away||job!==me)return;
          ST.update(function(s){var m=s.mark;if(m&&m.id===id&&m.send&&!m.left)m.left=now();});pull();
          if(!M||M.id!==id||!M.left){rest();over();return;}
          btn0.textContent='확인하는 중…';chase(function(){rest();over();});
        },leaving<me.t0?0:LEAVE);
      }
      function lost(){if(M&&M.id===id)return false;over();tell('이 마크는 다른 창에서 끝났다');return true;}
      function shots(){
        return Promise.all(M.places.filter(baking).map(function next(p){
          if(held(p)&&p.done)return p.done;
          return wait(300).then(function(){pull();if(M&&M.places.indexOf(p)>=0&&baking(p))return next(p);});
        }));
      }
      function go(){
        if(lost())return;
        var l=M.places.filter(function(p){return p.pic==='ok'&&!p.hide;}),far0=l.filter(function(p){return !p.blob;});
        pics=l.filter(function(p){return p.blob;}).map(function(p){return {n:p.n,b:p.blob};});
        if(!far0.length)return fit();
        Promise.all(far0.map(function(p){return ST.getPic(id,p.n).then(function(b){return b||ST.getPic(id,p.n);}).then(function(b){if(b)pics.push({n:p.n,b:b});});})).then(fit);
      }
      function fit(){var q=squeeze(pics);if(q)q.then(send);else send();}
      function send(){
        if(lost())return;
        pics.sort(function(a,b){return a.n-b.n;});mark(now());
        var m=payload(memo,pics),was={},body,hd={'Accept':'application/json'};
        M.places.forEach(function(p){was[p.n]=stamp(p);});
        if(busy)btn0.textContent=pics.length?'보내는 중…':busy;    /* 그림이 없으면 서버가 그 자리를 찍는다 */
        /* `id` 는 payload 밖의 칸이다(payload 의 글은 한 화면 마크에서 바이트까지 옛것과 같다). 앞에 두어 끊긴 본문에서 `id` 만 잘리지 않게 한다 */
        if(pics.length){
          body=new FormData();body.append('token',tog.dataset.token||'');body.append('id',id);body.append('payload',JSON.stringify(m));
          pics.forEach(function(x){body.append('pic'+x.n,x.b,'pic'+x.n+'.jpg');});
        }else{
          body='token='+encodeURIComponent(tog.dataset.token||'')+'&id='+encodeURIComponent(id)+'&payload='+encodeURIComponent(JSON.stringify(m));
          hd['Content-Type']='application/x-www-form-urlencoded';
        }
        fetch(url,{method:'POST',credentials:'same-origin',headers:hd,body:body})
          .then(function(res){return res.json().then(function(j){return {ok:res.ok,j:j};});})
          .then(function(x){
            if(!x.ok){if(mail&&x.j&&x.j.batch)mail.apply(x.j.batch);again((x.j&&x.j.error)||fail);return;}
            rest();pull();
            /* 담는 사이에도 글과 자리는 고칠 수 있다 — 보낸 것만 끝내고 그 뒤 고친 것은 남긴다 */
            if(took(id,at,{answer:x.j,payload:JSON.stringify(m)},{v:me.v,was:was,how:how})==='all'&&done)done();
            over();
          })
          .catch(broke);
      }
      save.disabled=true;toS.disabled=true;posting=true;if(next)next.disabled=true;err.textContent='';mark(now());
      if(!M.places.some(baking)){go();return;}
      btn0.textContent='그림 기다리는 중…';
      shots().then(go,go);
    }
    function baking(p){return p.pic==='wait'&&!p.hide;}
    if(next)next.addEventListener('click',function(){
      var m=memoOf(),c=M&&M.cur,el=c&&held(c)&&!c.far&&c.el;if(!m)return;
      /* 다시 고르는 중으로 — 초점은 찍던 자리로 돌려 키보드로 이어 찍는다 */
      post(BATCH,m,next,'','담지 못했다',function(){setMode(true);pickT=now();back(null,el&&el.tabIndex>=0?el:null,snd||tog);},'more');
    });
    save.addEventListener('click',function(){
      var m=memoOf();if(!m)return;
      if(mail){post(BATCH,m,save,'','보내지 못했다',null,'done');return;}
      post(/*app*/'/inbox/mark',m,save,'',"담지 못했다",function(){
        if(pill){pill.classList.add('bump');setTimeout(function(){if(pill)pill.classList.remove('bump');},600);}
      });
    });
    toS.addEventListener('click',function(){
      var m=memoOf();if(!m)return;
      aim();
      var siid=target();
      if(sending()){err.textContent='담는 중이다';return;}
      if(!siid){err.textContent='이 화면 이슈에 산 세션이 없어 보내지 못했다 — '+(mail?'담당자에게 보내라':'「담기」로 인박스에 담아라');return;}
      busyS=true;
      post(/*app*/'/issues/'+siid+'/sessionchat/mark',m,toS,'찍어서 보내는 중…','세션에 보내지 못했다');
    });
  }
  /* 글 칸의 Ctrl+Enter 는 채운 단추, 담당자에게 보내는 갈래의 Ctrl+Shift+Enter 는 「담고 더 찍기」다 */
  function sendKey(e){if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();if(box)(box.next&&e.shiftKey?box.next:box.save).click();}}
  function stored(j,n){showPill(j);tell('인박스 「관제소 화면 마킹」 묶음 #'+j.group+'에 담았다 — 자리 '+n+'곳, 묶음 '+j.n+'건',WDB+'/inbox/'+j.group);}
  function unmark(m){m.send=0;delete m.at;delete m.how;delete m.left;delete m.miss;delete m.rest;}
  function puts(at){return at===INBOX||at===BATCH;}
  function stays(at,sure){return (sure?puts(at)?'담지 못했다':'세션에 보내지 못했다':puts(at)?'담겼는지 확인하지 못했다':'세션에 갔는지 확인하지 못했다')+' — 마크는 그대로 있다';}
  function going(id){return !!(leave||(job&&job.id===id&&job.free));}      /* 붙든 이동이 곧 이어진다 — 여기서 하는 말은 못 본다 */
  /* 담기를 누른 창 — 보이는 창이 둘이면 그 창의 다음 문서가 묻고 말한다. 다른 창은 `YIELD` 만큼 기다렸다가 그 창이 안 뜰 때만 맡는다 */
  function claim(id){try{window.sessionStorage.setItem(MINE,id);}catch(e){}}
  function mine(id){try{return window.sessionStorage.getItem(MINE)===id;}catch(e){return true;}}
  /* 앞 화면이 옮기기를 붙든 사이에 담기가 실패했거나(`miss`) 그새 고친 것이 남았다(`rest`) — 표지만 서면 어찌 됐는지 모르니 새 화면이 한 번 말한다 */
  function missed(late){
    if(!ready||BARE||leave||away||!M||!(M.miss||M.rest)||D.hidden||!front())return;
    var id=M.id,at=M.miss,t=M.rest;
    if(!late&&!mine(id)){if(!T.miss)T.miss=setTimeout(function(){T.miss=0;missed(true);},YIELD);return;}
    M.miss=M.rest='';ST.update(function(s){if(s.mark&&s.mark.id===id){delete s.mark.miss;delete s.mark.rest;}});
    tell(at?stays(at,true):t);
  }
  /* 답을 못 듣고 끝난 담기 — 표식(`left`)이 있거나 60초가 지난 것이다. 서버에 그 마크를 받았는지 묻는다(`GET /inbox/mark?id=`). 받았으면
     마크를 끝내고, 세 번 모른다고 하면(2초쯤) 표식을 떼어 다시 담을 수 있게 한다. 처리 중이면 끝날 때까지 묻는다. `then` 은 답이 끊긴 그 문서가
     준다 — 화면을 안 떠났으니 가려져 있어도, 표지를 안 세우는 문서(BARE)여도 묻고, 끝나면 부른다 */
  function chase(then){
    if(hunt||!M||!M.send||(!then&&(!ready||BARE||D.hidden||!front()||(!!job&&!M.left)))){if(then)then();return;}
    var id=M.id,at=M.at||INBOX,sent=M.send,no=0,left=then?0:!M.left?SENDING-(now()-sent):mine(id)?0:YIELD-(now()-M.left);
    clearTimeout(T.due);
    if(left>0){T.due=setTimeout(function(){chase();},left+50);return;}      /* `pagehide` 없이 죽은 문서의 것은 60초가 되는 때 묻는다 */
    hunt=id;
    function end(){hunt='';if(then)then();}
    function due(m){return !!m&&m.id===id&&!!m.send&&(!!m.left||now()-m.send>=SENDING);}
    (function ask(){
      fetch(WDB+'/inbox/mark?id='+encodeURIComponent(id)+'&at='+encodeURIComponent(at),{credentials:'same-origin',headers:{'Accept':'application/json'}})
        .then(function(r){return r.ok?r.json():null;}).catch(function(){return null;}).then(function(j){
          var s=j&&j.sent||{},t;
          if(!due(ST.get())){end();return;}
          if(s.state==='done'&&took(id,at,s)!=='old'){end();return;}
          no=s.state==='busy'?0:no+1;
          if(no<3){setTimeout(ask,700);return;}
          /* 콘솔이 보낸 뒤에 다시 떴으면(`up` 초 전) 기억이 없을 뿐이다 — 안 담겼다고 하지 않는다 */
          t=stays(at,s.state==='done'||s.up*1000>now()-sent);
          ST.update(function(st){var m=st.mark;if(due(m)){unmark(m);if(going(id))m.rest=t;}});pull();
          if(then&&M&&M.open&&box)box.err.textContent=t;else tell(t);
          end();
        });
    })();
  }
  /* 자리의 지금 꼴 — 손잡이로 고치거나 다시 찍으면 달라진다. 창 좌표(`rect`)는 안 찍은 자리에서 굴리기만 해도 달라져 못 쓴다 */
  function stamp(p){return JSON.stringify([p.r,p.picT].concat(p.hide?1:[]));}
  function brief(t){for(var i=0,h=5381;i<t.length;i++)h=(h*33^t.charCodeAt(i))>>>0;return t.length+'.'+h;}
  /* 서버가 받은 마크 — 그 뒤 더하거나 고친 것이 없으면 끝낸다. 있으면 받은 자리만 빼고 남긴다(사람이 더한 것을 말없이 버리지 않는다). 메모만
     고쳤으면 통째로 남긴다 — 글을 앞뒤로 못 가르고, 자리 없는 글은 뜻이 안 선다. 남은 것은 같은 id 로 또 가지만 내용이 달라 서버가 새로 담는다(markonce.py).
     `live` 는 답을 바로 들은 문서가 준다 — {v: 제 담는 중 표식, was: 보낸 때의 자리마다의 `stamp`}. 그새 버린 마크도 같이 가른다.
     돌려주는 값 — 'all' 끝냈다 · 'more' 남겼다 · 'old' 이미 끝낸 앞엣것의 답이다(`past`, 지금 물은 것은 서버가 모른다) · '' 할 일이 없다 */
  function took(id,at,s,live){
    var a=null,inbox=at===INBOX,into=puts(at),how=live&&live.how||'',sum=brief(s.payload||''),binned=false,t='',cut=[],l=M&&M.id===id?M.places:[];try{a=JSON.parse(s.payload);}catch(e){}
    var old=a&&a.places||[],did=ST.update(function(st){
      var m=st.mark,add=[],memo;
      if(live&&(!m||m.id!==id)&&st.drop&&st.drop.mark.id===id){m=st.drop.mark;binned=true;}
      if(!m||m.id!==id||(!live&&!m.send))return '';
      how=how||m.how||'';
      function off(){if(!live||!(m.send>live.v))unmark(m);}
      if(a)add=m.places.filter(function(p){
        var q=byN(old,p.n);
        return !q||q.kind!==p.kind||(q.note||'')!==(p.note||'')||(p.kind!=='whole'&&q.selector!==p.selector)||
          (live?live.was[p.n]!==stamp(byN(l,p.n)||p):p.picT>m.send||!!(q.rect&&p.rect)&&(q.rect.w!==p.rect.w||q.rect.h!==p.rect.h));
      });
      memo=!a||(m.memo||'').trim()!==a.memo;
      if(!add.length&&!memo)return 'all';
      if(a&&!live&&m.past===sum)return 'old';
      off();m.past=sum;
      if(add.length&&add.length<m.places.length){
        cut=m.places.filter(function(p){return add.indexOf(p)<0;}).map(function(p){return p.n;});
        m.places=add;if(!byN(add,m.cur))m.cur=add[add.length-1].n;
      }
      t='앞서 누른 것은 '+(into?'담겼다':'세션에 갔다')+' — 그 뒤 '+(binned?'고친 것은 버린 마크에 남아 있다'+(at===BATCH?'. 담긴 것은 「보낼 마크」에서 뺀다':''):cut.length?(memo?'고친 메모와 ':'')+'더하거나 고친 자리만 남겼다':
        '고친 것이 '+(a?'있어':'있는지 몰라')+' 마크를 남겼다. '+(into?'다시 담으면 한 건이 더 생긴다':'다시 보내면 글이 하나 더 간다'));
      if(!binned&&going(id))m.rest=t;
      return 'more';
    });
    if(did==='old')return did;
    if(did==='more'){
      if(view&&cut.indexOf(view.p.n)>=0)closeView(true);
      cut.forEach(function(n){var p=byN(l,n);if(p)drop(p);ST.delPic(id,n);});pull();paint();
      if(inbox)showPill(s.answer);
      tell(t,inbox?WDB+'/inbox/'+s.answer.group:'');
      if(at===BATCH)taken(s.answer,how,live,true,binned);
      return did;
    }
    if(!did&&!live)return did;
    ST.clear(id);if(M&&M.id===id)shut();
    pull();paint();
    if(inbox)stored(s.answer,old.length);else if(at===BATCH)taken(s.answer,how,live,false,binned);else tell(s.answer.note||'세션에 보냈다');
    return 'all';
  }
  /* 묶음에 담긴 뒤 — 「담당자에게 보내기」였으면 이어서 보낸다(10초 유예가 선다). 앞 문서가 못 들은 답이면 묶음은 그새 바뀌었을 수 있어 다시 읽는다.
     `binned` 는 보내는 사이 사람이 버린 마크다 — 이어서 보내지 않고, 담긴 것을 뺄 자리를 말한다 */
  function taken(j,how,live,said,binned){
    if(!mail){if(!said)tell('보낼 마크에 담았다');return;}
    if(live)mail.apply(j);
    if(binned){if(!said)tell('버리기 전에 이미 담겼다 — 「보낼 마크」에서 뺀다');return;}
    if(how==='done')mail.send(true);
    else if(!live)mail.read();
    if(!said&&(BARE||(!live&&how!=='done')))tell(how==='done'?'담당자에게 보낸다':'보낼 마크에 담았다');       /* 패널에는 알림이 안 선다 */
  }
  /* 보내는 몸 — 여덟 칸(첫 화면의 첫 자리를 비춘다, 옛 서버·옛 본문과 같다) + `places`(설계 3.1). 자리가 없으면 `places` 를 빼 화면 전체 마크로 간다(판단 23).
     자리가 든 화면이 둘 이상일 때만 `screens` 와 자리의 `s` 가 선다 — 하나면 지금 몸과 같다(이슈 #20568 계약 1). pics 는 실을 그림 [{n, b}] */
  function payload(memo,pics){
    var g=used(M),many=g.length>1,c0=M.screens[g[0]],p1=M.places.filter(function(p){return p.s===g[0];})[0],
      m={path:c0.path,title:c0.title,vw:c0.vw,vh:c0.vh,memo:memo,selector:'',excerpt:''};
    if(p1&&p1.kind!=='whole'&&p1.selector){m.selector=p1.selector;m.excerpt=p1.hide?'':p1.said;m.rect=rectOf(p1);}
    if(many)m.screens=g.map(function(i){var c=M.screens[i];return {path:c.path,title:c.title,vw:c.vw,vh:c.vh};});
    if(M.places.length)m.places=M.places.map(function(p){
      var ok=!!byN(pics,p.n),o={n:p.n,kind:p.kind,selector:p.kind==='whole'?'':p.selector,excerpt:p.kind==='whole'||p.hide?'':p.said,
        note:p.note||'',pic:ok?'pic'+p.n:'',nopic:p.hide?'user':CFG.shot!=='off'&&!ok?'fail':'',shell:shellOf(p)},w=winOf(p,M.screens[p.s]);
      if(p.kind!=='whole')o.rect=rectOf(p);
      if(many)o.s=g.indexOf(p.s);
      if(w)o.win=w;
      if(ok&&p.masked)o.masked=p.masked;
      return o;
    });
    return m;
  }
  function paintBox(){
    if(!box)return;
    box.classList.toggle('mkaway',!(M&&M.open&&!on&&!view));
    /* 접힌 칸의 글은 저장에 있다 — 셸이 그 탭을 「쓰는 중」으로 세거나 닫을 때 묻지 않고, 화면이 스스로 새로 읽는 것도 막지 않는다 */
    if(M&&!M.open&&ST.ok())box.setAttribute('data-fresh-ignore','');else box.removeAttribute('data-fresh-ignore');
    if(!M)return;
    var n=M.places.length,g=used(M);
    box.where.textContent=(g.length===1&&n?nameOf(g[0])+' · ':'')+count(M);
    box.aim();
    /* 자리 줄과 묶음은 있던 것을 그대로 쓴다 — 자리 메모를 쓰는 중에 그림이 오거나 화면이 바뀌어도 글 칸이 안 바뀐다 */
    line(box.list,n?g.map(function(i){return box.gs[i]||(box.gs[i]=group(i));}):[]);
    if(n)g.forEach(function(i){
      line(box.gs[i].ol,M.places.filter(function(p){return p.s===i;}).map(function(p){
        if(p.row&&p.row.box===box)return p.row;
        p.row=mk('li','mkpl');p.row.box=box;p.row.setAttribute('data-n',String(p.n));return p.row;
      }));
      paintGroup(i,g.length>1);
    });
    M.places.forEach(paintRow);
    box.list.style.display=n?'':'none';
    box.none.style.display=n?'none':'';
    box.more.style.display=n<CFG.cap?'':'none';
    box.cap.textContent=n<CFG.cap?'':'자리는 한 마크에 '+CFG.cap+'곳까지다';
    box.cap.style.display=n<CFG.cap?'none':'';
    var ok=ST.ok();
    box.warn.style.display=ok?'none':'';box.tip.style.display=ok&&g.length<2&&n<CFG.cap?'':'none';
    paintGone();
    dock();
  }
  /* 자식을 want 차례로 맞춘다. 제자리인 것은 안 건드린다 — 뗐다 붙이면 초점과 한글 조합이 깨진다 */
  function line(par,want){
    for(var i=par.children.length-1;i>=0;i--)if(want.indexOf(par.children[i])<0)par.children[i].remove();
    want.forEach(function(w,k){if(par.children[k]!==w)par.insertBefore(w,par.children[k]||null);});
  }
  /* 화면 이름 — 이슈 목록의 상세 판은 목록과 제목이 같아 이슈 번호를 붙인다 */
  function nameOf(i){var c=M.screens[i],m=/#sel=issue-(\d+)$/.exec(c.key);return (c.title||'화면')+(m?' #'+m[1]:'');}
  /* 화면 하나의 묶음(판단 9) — 이 화면은 펴고 다른 화면은 한 줄로 접는다. 화면이 하나면 머리를 숨긴다 */
  function group(i){
    var g=mk('section','mkg'),h=g.hd=mk('div','mkgh'),t=g.gt=mk('button','mkgt');t.type='button';g.setAttribute('data-s',String(i));
    t.appendChild(g.ar=icon('expand_more')||mk('span','mkar'));g.ar.setAttribute('aria-hidden','true');
    t.appendChild(g.nm=mk('b','mkgn'));t.appendChild(g.no=mk('span','mkgc'));t.appendChild(g.wd=mk('span','mkgw'));
    t.addEventListener('click',function(){box.gopen[i]=!unfolded(i);paintBox();});
    h.appendChild(t);
    h.appendChild(g.go=btn('btn sm ghost mkgo','가기',null,function(){var p=M.places.filter(function(q){return q.s===i;})[0];goTo(p);}));
    g.appendChild(h);g.appendChild(g.ol=mk('ol','mklist'));
    return g;
  }
  function unfolded(i){return box.gopen[i]==null?hereS(i):box.gopen[i];}
  function paintGroup(i,many){
    var g=box.gs[i],o=!many||unfolded(i),h=hereS(i),t=nameOf(i),l=M.places.filter(function(p){return p.s===i;}),w='';
    g.hd.style.display=many?'':'none';g.ol.style.display=o?'':'none';
    g.ol.setAttribute('aria-label',many?t+' 자리':'이 마크의 자리');
    g.gt.setAttribute('aria-expanded',o?'true':'false');g.ar.textContent=FLOAT?(o?'▾':'▸'):o?'expand_less':'expand_more';
    g.nm.textContent=t;g.no.textContent=(h?'이 화면 · ':'')+'자리 '+l.map(function(p){return p.n;}).join('·');
    if(!o)l.some(function(p){return (w=squash(p.note));});
    g.wd.textContent=o?'':w||(l[0].said?'「'+l[0].said+'」':'');
    g.go.style.display=h?'none':'';g.go.setAttribute('aria-label',t+' 화면으로 가기');g.go.title=t+' 화면으로 가기 — 마크는 남는다';
  }
  /* 그 자리의 화면으로(판단 12) — 칸은 접고 간다. 셸이면 이미 열린 탭이 앞에 선다. 닿은 화면이 `arrive` 에서 그 자리로 굴린다 */
  function goTo(p){
    var c=p&&M.screens[p.s],P=far.win(),id=M.id;if(!c)return;
    if(view)closeView(true);
    if(M.open)foldBox(true);
    if(!M||M.id!==id)return;
    ST.update(function(s){if(s.mark&&s.mark.id===id)s.mark.cur=p.n;});M.cur=p;
    try{window.sessionStorage.setItem(GO,JSON.stringify({id:id,n:p.n,t:now()}));}catch(e){}
    if(BARE&&window.open)window.open(WDB+c.path,'_blank');      /* 패널이나 화면 안 틀이 통째로 다른 화면이 되지 않게 */
    else if(P&&P.wdDesk&&P.wdDesk.open)P.wdDesk.open(c.path,'link');
    else location.assign(WDB+c.path);
    setTimeout(function(){if(M)arrive();},300);                 /* 조각만 다른 주소는 문서가 다시 안 실린다 */
  }
  function arrive(){
    var g=null,p,m,row;
    if(BARE||!M)return;
    try{g=JSON.parse(window.sessionStorage.getItem(GO)||'null');}catch(e){}
    if(!g||!front())return;
    function end(){try{window.sessionStorage.removeItem(GO);}catch(e){}}
    p=g.id===M.id&&now()-g.t<20000&&byN(M.places,g.n);
    if(!p){end();return;}
    if(!here(p)){
      /* 이슈 목록은 이미 떠 있고 그 이슈의 판만 다르다 — 행을 눌러 여는 것과 같은 길로 연다 */
      m=/^(.*)#sel=(issue-\d+)$/.exec(M.screens[p.s].key);
      row=m&&m[1]===keyOf(markPath(null))&&window._wfPanel&&g.o!==ST.me&&D.querySelector('[data-key="'+m[2]+'"]');
      if(!row)return;
      g.o=ST.me;try{window.sessionStorage.setItem(GO,JSON.stringify(g));}catch(e){}
      window._wfPanel.open(row.closest('.wf-row')||row,function(){if(M)paint();});
      return;
    }
    if(p.vis&&p.an&&p.an.a.scrollIntoView){end();p.an.a.scrollIntoView({block:nowR(p).h>window.innerHeight?'start':'center'});placeFrames();}
    else if(p.lost||p.kind==='whole'||p.far)end();
  }
  /* 작은 그림(판단 11 의 바뀐 꼴) — 줄여서 다 보이지 않고 왼쪽 위부터 절반 크기로. 다 보는 것은 크게 보기다. ring 은 창 전체 그림이라 줄인다 */
  function shotWin(p){return shellOf(p)||(held(p)?{vw:p.bk?p.bk.vw:p.w0,vh:p.bk?p.bk.vh:p.h0}:winOf(p,M.screens[p.s])||M.screens[p.s]||{});}
  function fitThumb(im,p){
    var c=shotWin(p),r=vr(p),bw=phone()?94:126,bh=phone()?62:78,all=p.kind==='whole'||CFG.shot==='ring',
      w=all?c.vw:Math.min(c.vw,r.x+r.w)-Math.max(0,r.x),h=all?c.vh:Math.min(c.vh,r.y+r.h)-Math.max(0,r.y),k=Math.min(bw/w,bh/h);
    if(!(k>0))return;
    /* 담당자에게 가는 그림은 창 전체다 — 줄이면 어디인지 안 보이니 찍은 자리 둘레만 보인다(담당자의 카드도 이렇게 오린다) */
    if(mail&&p.kind!=='whole'){
      var a=bw/bh,cw=Math.min(c.vw,Math.max(240,Math.min(300,Math.max(r.w+48,(r.h+32)*a)))),ch=cw/a,
        x=Math.max(0,Math.min(c.vw-cw,r.w+48>cw?r.x-24:r.x+r.w/2-cw/2)),y=Math.max(0,Math.min(c.vh-ch,r.h+32>ch?r.y-16:r.y+r.h/2-ch/2));
      k=bw/cw;im.style.width=Math.round(c.vw*k)+'px';im.style.left=-Math.round(x*k)+'px';im.style.top=-Math.round(y*k)+'px';return;
    }
    if(CFG.shot!=='ring'||p.kind==='whole')k=Math.min(2,Math.max(k,.5));
    im.style.width=Math.round(w*k)+'px';im.style.left=Math.round(Math.max(0,(bw-w*k)/2))+'px';im.style.top=Math.round(Math.max(0,(bh-h*k)/2))+'px';
  }
  /* 자리 한 줄 — 그림, 「자리 n · 종류 · w×h」, 누른 곳의 글, 자리가 둘 이상이면 자리 메모, 빼기(판단 11·13·21·22) */
  function paintRow(p){
    var row=p.row;if(!row||!box||row.box!==box||!M||M.places.indexOf(p)<0)return;
    var multi=M.places.length>1,lab='자리 '+p.n,r=vr(p),th=null,can=hold(p)&&(p.kind==='whole'||p.far?here(p):!!p.vis),away=!here(p),lostPic=p.pic==='ok'&&!p.url&&p.no>=UNREAD,re=lostPic&&mayRenew(p);
    if(p.pic==='ok'&&!p.url&&!p.hide)fetchPic(p);
    /* 글 칸은 처음 한 번만 붙인다 — 뗐다 붙이면 초점과 한글 조합이 깨진다. 그림은 바뀔 때만 다시 세운다 */
    if(!row.bd){
      row.appendChild(row.th=mk('div','mktw'));row.appendChild(row.bd=mk('div','mkpb'));
      row.pm=mk('div','mkpm');
      if(mail){
        var top=mk('div','mkpt');top.appendChild(row.pm);
        top.appendChild(row.hb=btn('btn sm ghost mkhide','',null,function(){hidePic(p);}));row.bd.appendChild(top);
      }else row.bd.appendChild(row.pm);
      row.bd.appendChild(row.ps=mk('div','mkps'));
      row.appendChild(ib('btn sm ghost mkx','delete_outline',lab+' 빼기','빼기',function(){removePlace(p);}));
    }
    var sig=p.pic+'|'+p.url+'|'+(lostPic?'x'+re+away:p.no?'r':'')+'|'+(p.pic==='bad'&&can)+(p.pic==='bad'&&away)+(p.hide?'h':'');
    if(row.sig!==sig){
      row.sig=sig;clear(row.th);
      if(p.hide){th=mk('div','mkth');th.setAttribute('role','img');th.setAttribute('aria-label',lab+' 그림을 뺐다');var i0=icon('image');if(i0)th.appendChild(i0);th.appendChild(mk('span',null,'뺐다'));}
      else if(lostPic&&(re||away)){th=btn('mkth bad','다시 찍기','report_problem',function(){if(re)renew(p);else goTo(p);});th.setAttribute('aria-label',lab+' 그림을 못 읽었다 — '+(re?'':'그 화면으로 가서 ')+'다시 찍기');}
      else if(lostPic){th=mk('div','mkth bad');th.setAttribute('role','img');th.setAttribute('aria-label',lab+' 그림을 못 읽었다');th.appendChild(mk('span',null,'못 읽음'));}
      else if(p.pic==='ok'&&!p.url&&p.no){th=mk('div','mkth wait');th.setAttribute('role','img');th.setAttribute('aria-label',lab+' 그림을 못 읽었다 — 다시 읽는 중');th.appendChild(mk('span',null,'읽는 중'));}
      else if(p.pic==='wait'||(p.pic==='ok'&&!p.url)){th=mk('div','mkth wait');th.setAttribute('role','img');th.setAttribute('aria-label',lab+' 그림 찍는 중');var i1=icon('hourglass_top');if(i1)th.appendChild(i1);th.appendChild(mk('span',null,'찍는 중'));}
      else if(p.pic==='bad'&&can){th=btn('mkth bad','다시 찍기','report_problem',function(){retake(p);});th.setAttribute('aria-label',lab+' 그림 못 찍음 — 다시 찍기');}
      else if(p.pic==='bad'&&away){th=btn('mkth bad','다시 찍기','report_problem',function(){goTo(p);});th.setAttribute('aria-label',lab+' 그림 못 찍음 — 그 화면으로 가서 다시 찍기');}
      else if(p.pic==='bad'){th=mk('div','mkth bad');th.setAttribute('role','img');th.setAttribute('aria-label',lab+' 그림 못 찍음');th.appendChild(mk('span',null,'못 찍음'));}
      else if(p.pic==='ok'){
        th=mk('button','mkth');th.type='button';th.setAttribute('aria-label',lab+' 그림 크게 보기');th.title='크게 보기';
        var im=mk('img');im.src=p.url;im.alt='';fitThumb(im,p);th.appendChild(im);th.addEventListener('click',function(){openView(p);});
      }
      if(th){th.appendChild(mk('span','mkno',String(p.n)));row.th.appendChild(th);}
      row.th.style.display=th?'':'none';
      p.thumb=th;
    }
    row.pm.textContent=lab+' · '+kindOf(p)+(p.zone?' · '+p.zone:'')+' · '+Math.round(r.w)+'×'+Math.round(r.h);
    row.ps.textContent=p.hide?'그림과 누른 곳의 글은 뺐다':p.lost?'화면이 바뀌어 틀을 못 세운다 — 그림은 찍은 때 그대로다':p.said?'「'+p.said+'」':'';
    row.ps.className='mkps'+(p.lost?' lost':'');row.ps.style.display=p.lost||p.said||p.hide?'':'none';
    if(row.hb){
      row.hb.tx.textContent=p.hide?'그림 넣기':'그림 빼기';row.hb.setAttribute('aria-label',lab+(p.hide?' 그림 넣기':' 그림 빼기'));
      row.hb.title=p.hide?'그림과 누른 곳의 글을 다시 넣는다':'그림과 누른 곳의 글을 뺀다 — 메모와 자리만 간다';row.hb.style.display=p.hide||p.pic==='ok'||p.pic==='wait'?'':'none';
      if(box.aim)box.aim();         /* 그림이 오거나 빠지면 알림 줄의 가린 수와 단추의 잠김이 달라진다 */
    }
    if((multi||p.note)&&!row.note){
      if(!p.noteEl){
        var t=mk('textarea','mkpn');t.rows=1;t.maxLength=200;t.placeholder='이 자리 한 줄 — 안 적어도 된다';t.setAttribute('aria-label',lab+' 메모');
        t.value=p.note||'';
        t.addEventListener('input',function(){p.note=t.value;ST.place(M?M.id:p.mid,p.n,function(q){q.note=t.value;});});
        t.addEventListener('keydown',function(e){
          if(e.isComposing)return;
          if(e.key==='Escape')escText(e);
          else sendKey(e);
        });
        p.noteEl=t;
      }
      row.bd.appendChild(row.note=p.noteEl);
    }
  }
  /* 데스크톱 — 화면 네 모서리 가운데 지금 자리를 덜 가리는 곳, 기본 오른쪽 아래(판단 20). 폰 — 아래 시트(판단 41) */
  function dock(){
    if(!box||!M||!M.open||on)return;
    if(phone()){reveal();return;}
    var p=M.cur,bw=box.offsetWidth,bh=box.offsetHeight,vw=window.innerWidth,vh=window.innerHeight,G=16,best=null;
    var c=p&&(p.far?held(p):p.vis)?nowR(p):null,cur=c?{l:c.x,t:c.y,r:c.x+c.w,b:c.y+c.h}:null;
    function over(a,b){var w=Math.min(a.r,b.r)-Math.max(a.l,b.l),h=Math.min(a.b,b.b)-Math.max(a.t,b.t);return w>0&&h>0?w*h:0;}
    [['br',vw-bw-G,vh-bh-G],['bl',G,vh-bh-G],['tr',vw-bw-G,64],['tl',G,64]].forEach(function(k){
      var t=Math.max(8,k[2]),l=Math.max(8,k[1]),sc=cur?over({l:l,t:t,r:l+bw,b:t+bh},cur):0;
      if(!best||sc<best.sc)best={sc:sc,k:k[0],l:l,t:t};
    });
    box.style.left=best.l+'px';box.style.top=best.t+'px';box.setAttribute('data-corner',best.k);paintHandles();
  }
  /* 폰 시트 — 열려 있는 동안 문서 끝에 시트 높이만큼 빈자리를 두고, 지금 자리가 시트에 덮이면 시트 위로 올린다 */
  function reveal(){
    if(padB===null)padB=D.body.style.paddingBottom||'';
    var bh=box.offsetHeight;D.body.style.paddingBottom=bh+'px';
    var p=M.cur;if(!p||!(p.far?held(p):p.vis)||!window.scrollBy)return;
    var top=box.getBoundingClientRect().top,c=nowR(p),G=16;setTimeout(paintHandles,0);
    if(c.y+c.h>top-G)window.scrollBy(0,Math.min(c.y-64,c.y+c.h-(top-G)));
    else if(c.y<0)window.scrollBy(0,c.y-64);
  }
  function unpad(){if(padB!==null){D.body.style.paddingBottom=padB;padB=null;}}
  /* 뺀 자리 되돌리기 줄 — 오류 줄 자리(판단 10·13) */
  function paintGone(){
    if(!box)return;
    var err=box.err;
    if(!gone){if(err.gone){err.textContent='';err.gone=false;}return;}
    var k=gone.p.n,memo=(box.ta.value||'');
    var refs=new RegExp('(^|\\D)'+k+'\\.|(^|\\D)'+k+'번|자리\\s*'+k+'(?!\\d)').test(memo);
    clear(err);err.textContent='';err.gone=true;
    err.appendChild(mk('span',null,'자리 '+k+josa(k)+' 뺐다'+(refs?' — 메모가 자리 '+k+josa(k)+' 말한다':'')));
    err.appendChild(btn('btn sm ghost','되돌리기',null,undoRemove));
  }
  /* 「그림 빼기」(#20442 판단 6) — 자리와 메모만 보낸다. 그림은 이 브라우저에 남아 되돌릴 수 있다 */
  function hidePic(p){
    if(sending()){tell('보내는 중이다');return;}
    p.hide=p.hide?0:1;p.picT=now();
    ST.place(M.id,p.n,function(q){q.hide=p.hide;q.picT=p.picT;});paint();
  }
  function removePlace(p){
    var i=M.places.indexOf(p),id=M.id;if(i<0)return;
    if(view)closeView(true);
    M.places.splice(i,1);
    ST.update(function(s){
      var m=s.mark;if(!m||m.id!==id)return;
      m.places=m.places.filter(function(q){return q.n!==p.n;});
      if(m.cur===p.n)m.cur=m.places.length?m.places[m.places.length-1].n:0;
    });
    if(gone)endGone();
    gone={p:p,i:i,id:id};clearTimeout(T.gone);
    T.gone=setTimeout(function(){endGone();paintGone();},K('undo',10000));
    pull();paint();
    if(box&&box.more)box.more.focus();
  }
  function endGone(){if(!gone)return;var g=gone;gone=null;clearTimeout(T.gone);drop(g.p);ST.delPic(g.id,g.p.n);}
  function undoRemove(){
    if(!gone||!M||gone.id!==M.id)return;
    /* 뺀 뒤 새 자리를 채워 상한이면 되살리지 않는다 — 상한을 넘으면 서버가 마크째 400 으로 거절한다. 되돌리기 줄은 남겨 다른 자리를 빼면 쓸 수 있게 한다 */
    if(M.places.length>=CFG.cap){tell('자리는 '+CFG.cap+'곳까지다');return;}
    var g=gone;gone=null;clearTimeout(T.gone);
    M.places.push(g.p);
    ST.update(function(s){var m=s.mark;if(!m||m.id!==g.id)return;m.places.splice(Math.min(g.i,m.places.length),0,pack(g.p));m.cur=g.p.n;});
    pull();paint();
    if(g.p.thumb)g.p.thumb.focus();else if(box)box.ta.focus();
  }
  /* 자리 더하기 — 메모 칸의 단추와 표지의 단추가 부른다 */
  function startAdd(){
    setMode(true);
    var f=on&&bar&&bar.querySelector('.btn');if(f)f.focus();
  }
  function backToBox(){
    if(!M)return;
    openBox();
    if(box&&box.more)back(bar,box.more,box.ta);
  }
  /* 버리기 — 바로 닫고, 자리나 메모가 있었으면 띠에 10초 되돌리기(판단 24). 버린 마크는 저장의 drop 에 하루 남는다 */
  function discard(){
    if(!M)return;
    stash();ask=false;
    var m=M,had=m.places.length||(m.memo||'').trim(),last=m.cur,el=last&&held(last)&&!last.far&&last.el;
    endGone();
    if(had)ST.discard();else ST.clear(m.id);
    M=null;
    if(had){
      m.open=false;kept=m;clearTimeout(T.drop);
      T.drop=setTimeout(function(){if(kept===m){m.places.forEach(drop);kept=null;}},K('undo',10000)+1000);
    }else m.places.forEach(drop);
    undress();paint();
    back(null,el&&el.tabIndex>=0?el:null,snd||tog);
  }
  function undoDrop(){
    if(!ST.undrop())return;
    ST.update(function(s){if(s.mark)unmark(s.mark);});
    pull();openBox();
  }
  /* 방금 버린 마크 — 화면을 옮겨도 남은 동안 되돌리기 띠가 선다(판단 22) */
  function freshDrop(){var d=ST.dropped();return d&&now()-d.t<K('undo',10000)?d:null;}
  /* 이 문서에서 마크를 걷는다 — 저장은 안 만진다(담았다·버렸다·다른 문서가 끝냈다) */
  function shut(){
    if(!M)return;
    var m=M;M=null;
    if(gone){drop(gone.p);gone=null;clearTimeout(T.gone);}
    m.places.forEach(drop);undress();
  }
  function undress(){
    if(view){view.el.remove();view=null;}
    if(watch){watch.disconnect();watch=null;}
    if(box){box.remove();box=null;}
    clearTimeout(T.late);unpad();unplace();
    if(drag)cancelDrag();
  }
  /* 「다시 찍기」(판단 48) — 그 틀이 창 밖이면 먼저 창 가운데로 넘기고 지금 창을 새로 굽는다. 좌표와 손잡이 끝은 새 구운 창 기준 */
  function retake(p){
    if(!hold(p))return;
    rebase(p);
    if(p.kind!=='whole'&&p.r&&!p.fixed&&window.scrollTo){
      var c=nowR(p),vw=window.innerWidth,vh=window.innerHeight;
      if(c.x<0||c.y<0||c.x+c.w>vw||c.y+c.h>vh)window.scrollTo(Math.max(0,p.r.x+p.r.w/2-vw/2),Math.max(0,p.r.y+p.r.h/2-vh/2));
    }
    if(CFG.shot==='off'){p.pic='';put(p);paintRow(p);return;}
    bake(p);put(p);paint();
    if(p.row){var t=p.row.querySelector('.mkth');if(t)t.focus();}
  }

  /* ── 크게 보기(판단 14) — 사진 덮개. 좌표는 보내는 것과 같은 숫자 ── */
  function openView(p){
    if(!p.url)return;
    view={p:p,el:mk('div','markui mkview')};
    var v=view.el,r=vr(p),wh=shotWin(p),W=wh.vw,H=wh.vh;
    v.setAttribute('role','dialog');v.setAttribute('aria-modal','true');v.setAttribute('aria-label','자리 '+p.n+' 그림');
    var hd=mk('header'),tt=mk('div','mkvt');
    tt.appendChild(mk('b',null,'자리 '+p.n+' · '+nameOf(p.s)+' · '+kindOf(p)));
    tt.appendChild(mk('div','mkvs','좌표 '+Math.round(r.x)+','+Math.round(r.y)+' · '+Math.round(r.w)+'×'+Math.round(r.h)+' ('+W+'×'+H+' 창 기준)'));
    var x=ib('btn sm ghost mkvx','close','닫기','닫기',function(){closeView();});
    hd.appendChild(tt);hd.appendChild(x);
    var st=mk('div','mkvstage'),im=mk('img');im.src=p.url;im.alt='자리 '+p.n+' 그림';st.appendChild(im);
    var ft=mk('footer');
    if(!here(p))ft.appendChild(btn('btn sm ghost mkgo','「'+nameOf(p.s)+'」 화면으로 가기',null,function(){goTo(p);}));
    ft.appendChild(btn('btn sm ghost','자리 빼기','delete_outline',function(){removePlace(p);}));
    v.appendChild(hd);v.appendChild(st);v.appendChild(ft);
    D.body.appendChild(v);
    paint();
    x.focus();
  }
  function closeView(quiet){
    if(!view)return;
    var p=view.p;view.el.remove();view=null;
    paint();
    if(!quiet)back(null,p.thumb,box&&box.ta);
  }

  /* ── 띠(판단 8·19·24·38·39·46·54) ── */
  function tell(t,link){
    say={t:t,link:link||''};clearTimeout(T.say);
    T.say=setTimeout(function(){say=null;paint();},6000);
    paint();
  }
  /* 띠는 할 말이 있을 때만 선다 — 고르는 중, 잠깐 하는 말, 버린 마크 되돌리기 */
  function paintBar(){
    var ph=phone(),hint='',kids=[],d=null,mb=mail&&!view&&!M?mail.band({marking:on,send:!!snd,touch:ph}):null;
    function whole(){return btn('btn ghost','화면 전체 고르기',null,function(){pick(null);});}
    if(view);
    else if(mb){
      hint=say?say.t:mb.sub;
      kids=mb.acts.map(function(a){
        var b=btn('btn'+(a[2]==='pri'?'':' ghost'),a[1],null,{whole:function(){pick(null);},off:stopPick,on:function(){mail.fold();startAdd();},go:function(){mail.send();},shut:function(){mail.fold();}}[a[0]]);
        b.disabled=!!a[3];b.setAttribute('data-a',a[0]);return b;
      });
    }
    else if(on&&M){
      hint=say?say.t:'자리 '+(M.seq+1)+' — '+(ph?'눌러서 고른다':'눌러서 고르거나 끌어서 그린다');
      kids=[whole(),btn('btn ghost','메모로 돌아가기',null,backToBox),btn('btn ghost','그만 고르기',null,function(){setMode(false);})];
    }else if(on){
      hint=say?say.t:ph?'고칠 자리를 누르세요':'눌러서 고르거나 끌어서 그린다';
      kids=[whole(),btn('btn ghost','끄기',null,function(){setMode(false);})];
    }else if(say){
      hint=say.t;
      if(say.link){var a=mk('a','btn ghost','묶음 열기');a.href=say.link;kids=[a];}
    }else if(ask&&M&&!M.open&&front()){
      var w=new Date(M.t),y=new Date();y.setDate(y.getDate()-1);
      hint=(day(w)===day(y)?'어제':day(w).slice(5))+' '+hm(M.t)+' 에 쓰던 마크가 남아 있다 — '+count(M);
      kids=[btn('btn','이어 쓰기',null,function(){openBox();}),btn('btn ghost','버리기',null,discard)];
    }else if(!M&&front()&&(!BARE||kept)&&(d=freshDrop())){
      hint='마크를 버렸다 — '+count(d.mark)+((d.mark.memo||'').trim()?'과 메모':'');
      kids=[btn('btn','되돌리기',null,undoDrop)];
    }
    clearTimeout(T.band);if(d)T.band=setTimeout(paint,Math.max(0,K('undo',10000)-(now()-d.t))+50);
    if(!hint){if(bar){bar.remove();bar=null;}return;}
    /* 같은 띠면 그대로 둔다 — 창이 초점을 받을 때마다 다시 세우면 띠 안의 초점을 잃는다 */
    var sig=hint+'|'+kids.map(function(k){return k.textContent;}).join('|')+(say&&say.link||'')+(on?'+':'')+(M?'m':'')+(mb?mb.head+mb.sig:'');
    if(bar&&bar.sig===sig)return;
    /* 묶음이 1초마다 다시 읽혀도 띠 안의 초점과 목록을 굴린 자리는 남는다 */
    var fa=bar&&mail&&bar.contains(D.activeElement)?D.activeElement:null,fk=fa&&[fa.getAttribute('data-a'),fa.getAttribute('data-k')],ls=fa&&bar.querySelector('.km-list'),lt=ls?ls.scrollTop:0;
    if(!bar){bar=mk('div','markui markbar');bar.setAttribute('role','status');D.body.appendChild(bar);}
    clear(bar);bar.sig=sig;
    if(mail){
      bar.classList.toggle('mkmail',!!mb);bar.classList.toggle('open',!!(mb&&mb.open));bar.classList.toggle('off',!on&&!!mb);
      if(mb&&mb.list){bar.setAttribute('role','region');bar.setAttribute('aria-label','보낼 마크');}else{bar.setAttribute('role','status');bar.removeAttribute('aria-label');}
    }
    /* 「화면 보내기」로 돌아가기(#20110 판단 42) — 고르기를 끄고 새로 찍는 것은 web/screensend.js 의 입구(`data-ss-open`)가 한다. 자리를 더하는
       중에는 숨기고 꺼 둔다(판단 54) — `p`(wdScreenSend.press)가 이 단추를 본다 */
    if(snd&&on){
      var ts=btn('btn ghost','화면 보내기',null,null);ts.setAttribute('data-ss-open','.topsend');ts.disabled=!!M;
      if(M||(mb&&mb.list)){ts.style.display='none';kids.push(ts);}else kids.splice(1,0,ts);      /* 담은 것이 있으면 「보내고 끄기」와 헷갈려 목록 발에 선다 */
    }
    var hs=mk('span','markhint',mb&&mb.list?null:hint);
    if(mb&&mb.list){
      if(mb.open)bar.appendChild(mb.el());
      var hb=btn('mkbn',mb.head,mb.open?'expand_more':'expand_less',function(){mail.show(!mb.open);});
      hb.setAttribute('data-a','list');hb.setAttribute('aria-expanded',String(mb.open));hb.setAttribute('aria-controls','km-list');
      hs.appendChild(hb);hs.appendChild(mk('span','km-s',hint));
    }
    bar.appendChild(hs);
    kids.forEach(function(k){bar.appendChild(k);});
    if(ls&&(ls=bar.querySelector('.km-list')))ls.scrollTop=lt;
    if(fk)focusBand(fk[0],fk[1]);
  }
  /* 띠 안의 단추로 — 있던 단추가 바뀌었으면 같은 마크의 줄, 그것도 없으면 첫 단추 */
  function focusBand(a,k){
    var q=function(s){return bar&&bar.querySelector(s);},b=(a&&q('[data-a="'+a+'"]'+(k?'[data-k="'+k+'"]':'')))||(k&&q('[data-k="'+k+'"]'))||q('[data-a=list]')||q('.btn');
    if(b)b.focus();
  }
  /* 메모 칸이 띠를 덮으면(폰 시트, 좁은 창의 오른쪽 아래) 띠를 위로 올린다 — 칸을 연 채 하는 말도 보여야 한다 */
  function lift(){
    if(!bar)return;
    bar.style.top=bar.style.bottom='';
    if(!box||!M||!M.open||on||view)return;
    var a=bar.getBoundingClientRect(),b=box.getBoundingClientRect();
    if(a.right>b.left&&a.left<b.right&&a.bottom>b.top&&a.top<b.bottom){bar.style.top='calc(8px + var(--sat))';bar.style.bottom='auto';}
  }
  function day(d){return d.getFullYear()+'-'+two(d.getMonth()+1)+'-'+two(d.getDate());}
  function two(n){return (n<10?'0':'')+n;}
  function hm(t){var d=new Date(t);return two(d.getHours())+':'+two(d.getMinutes());}
  function ago(t){var m=Math.floor((now()-t)/60000);return m<K('mkOld',30)?'':' · '+(m<60?m+'분 전':m<1440?Math.floor(m/60)+'시간 전':Math.floor(m/1440)+'일 전');}
  /* 날이 바뀌고 처음 연 화면에서 한 번 묻는다(판단 21). 10초 뒤 표지로 돌아간다 — 그 뒤에도 마크는 그대로다 */
  function askOld(){
    if(ask||!ready||!M||M.open||on||BARE||!front()||D.hidden||day(new Date(M.t))>=day(new Date())||ST.asked(day(new Date())))return;
    ask=true;clearTimeout(T.ask);T.ask=setTimeout(function(){ask=false;paint();},K('undo',10000));
  }
  /* 쓰는 마크 표지(판단 6·7·8) — 쓰는 칸 하나에만 선다. 왼쪽은 메모 칸, 오른쪽은 자리 더하기 */
  function paintChip(){
    var up=M&&!M.open&&!on&&!view&&!bar&&!BARE&&(ready||made===M.id)&&front()&&!boxElsewhere();
    if(pill)pill.style.display=M?'none':'';
    if(!up){if(chip){chip.remove();chip=null;}return;}
    if(!chip){
      chip=mk('div','markui markchip');chip.setAttribute('role','group');chip.setAttribute('aria-label','쓰는 마크');
      chip.go=btn('mkc-open','','ads_click',function(){openBox();});clear(chip.go.tx);chip.go.tx.textContent='';
      chip.go.tx.appendChild(mk('b',null,'쓰는 마크'));chip.go.tx.appendChild(chip.n=mk('span'));chip.go.tx.appendChild(chip.old=mk('small'));
      chip.more=btn('mkc-add',phone()?'더하기':'자리 더하기','add',function(){startAdd();});chip.more.setAttribute('aria-label','자리 더하기');chip.more.title='자리 더하기';
      chip.appendChild(chip.go);chip.appendChild(chip.more);D.body.appendChild(chip);
    }
    var n=M.places.length,memo=squash(M.memo),st=ST.get();
    if(st&&st.id===M.id)M.t=st.t;
    chip.n.textContent=' · '+(n?'자리 '+n+'곳':'메모만');
    chip.old.textContent=ago(M.t);clearTimeout(T.old);T.old=setTimeout(paintChip,60000);
    chip.go.setAttribute('aria-label','쓰는 마크 — '+count(M)+', 메모 칸 열기');
    chip.go.title='메모 칸 열기'+(memo?' — '+memo.slice(0,40):'');
    chip.more.style.display=n<CFG.cap?'':'none';
  }
  /* 셸 자리의 테 — 이 문서가 고른 지금 자리만, 칸이 열린 동안만 */
  function paintFar(){
    var p=M&&M.open&&!on&&!view&&M.cur;
    if(p&&p.far&&held(p)){far.place(p.sp.r);far.fold(true);}else{far.unplace();far.fold(false);}
  }
  function paint(){follow();paintFrames();paintBox();paintBar();lift();paintChip();paintFar();if(mail)mail.paint();}

  /* 머리 단추의 꼴 — 고르는 중에는 눌린 「화면 마킹」이고 누르면 꺼진다. 글은 이름뿐이다 — 글쇠 `m` 은 툴팁 끝 상자가 키 표에서 싣는다(web/tip.js, #20278) */
  function face(v){
    if(!snd)return;
    var t=v?'화면 마킹 끄기':sndTip,ic=snd.querySelector('.msr');
    snd.classList.toggle('on',v);
    if(v)snd.setAttribute('aria-pressed','true');else snd.removeAttribute('aria-pressed');
    snd.setAttribute('aria-label',v?'화면 마킹':'화면 보내기');
    snd.setAttribute('data-tip',t);snd.title=t;
    if(ic)ic.textContent=v?'ads_click':'screenshot_monitor';
  }
  function turn(v,quiet){
    on=v;tog.setAttribute('aria-pressed',v?'true':'false');tog.classList.toggle('on',v);
    D.documentElement.classList.toggle('marking',v);face(v);
    far.set(v?{pick:function(el){pick(el);},esc:escLayer,busy:function(){return !canPick();}}:null);
    if(!quiet)flag(v);
  }
  /* 고르기만 끝낸다 — 쓰는 마크는 남는다. quiet 는 이 문서만 끄고 창의 표식은 둔다(다른 칸이 잇는다) */
  function quit(quiet){turn(false,quiet);from='off';unplace();far.unplace();if(drag)cancelDrag();}
  function setMode(v,quiet){
    if(!v){quit(quiet);paint();return;}
    if(ready||M)pull();
    if(M&&M.places.length>=CFG.cap){if(quiet)flag(false);tell('자리는 '+CFG.cap+'곳까지다');return;}
    from=M?(M.open?'box':'chip'):'off';
    if(M&&M.open){stash();M.open=false;var id=M.id;ST.update(function(s){if(s.mark&&s.mark.id===id&&s.mark.box===ST.me)s.mark.box='';});}
    say=null;ask=false;turn(true,quiet);paint();
  }
  /* `m`·Esc·띠의 「끄기」 — 칸에서 켰으면 칸으로 돌아간다. 담당자에게 보내는 갈래에서 쓰는 마크가 없으면 끄기가 보내기다(결정 20442.1) */
  function stopPick(){
    var f=from;if(f==='box'&&M){backToBox();return;}
    setMode(false);
    if(mail&&!M&&mail.n())mail.send();
  }
  /* `m`·머리 단추·화면 보내기 창의 「화면 마킹」 — 보내기 직전(10초 유예)이면 되돌리고 켠다(#20442 판단 7) */
  function flip(){if(on)stopPick();else if(mail&&mail.graced())mail.undo();else setMode(true);}

  /* 구석 알약 「마킹 N」 → 묶음 상세. 패널(iframe) 안에는 띄우지 않는다 — 바깥 화면과 겹친다. */
  function showPill(st){
    if(D.body.classList.contains('nochrome'))return;
    if(!st||!st.group||!st.n){if(pill){pill.remove();pill=null;}return;}
    if(!pill){pill=mk('a','markui markpill');D.body.appendChild(pill);}
    pill.href=WDB+'/inbox/'+st.group;
    pill.textContent='마킹 '+st.n;
    var t='인박스 화면 마킹 묶음 #'+st.group+' — 마크 '+st.n+'건';
    pill.style.display=M?'none':'';
    pill.setAttribute('aria-label',t+', 열기');pill.title=t;pill.setAttribute('data-tip',t);
  }

  /* 화면 보내기가 찍는 동안(길면 5초)은 켜지 않는다(#20110) — 다 찍으면 창이 마킹을 덮어, 그새 적던 메모를 잃는다 */
  tog.addEventListener('click',function(e){e.preventDefault();if(!on&&window.wdScreenSend&&wdScreenSend.shooting())return;flip();});
  /* 화면 보내기 창이 쓰는 문(#20110) — where 는 마크에 싣는 것과 같은 주소(열린 패널이면 `#sel=`, 이슈 정보 면이면 `#info`)·제목, iid 는 산 세션이 붙은 이슈 */
  window.wdMark={
    on:function(){return on;},
    set:function(v){if(!!v===on)return;if(v)flip();else setMode(false);},          /* 화면 보내기로 바꾸는 것이라 끄되 보내지 않는다 */
    where:function(){
      var pn=D.querySelector('[data-pane=detail] [data-panel]');
      return {path:markPath(pn&&!pn.closest('[hidden]')?panelOf(pn):null),title:screenTitle(),iid:liveIssue()};
    },
    live:liveIssue,
    /* 화면 보내기 창의 두 줄(판단 22, 시안 7절) — 쓰는 마크가 있나, 하루 안에 버린 마크를 되살릴 수 있나 */
    using:function(){return !!ST.get();},
    dropped:function(){var d=ready&&!ST.get()&&ST.dropped();return d?count(d.mark)+' · '+hm(d.t)+' 에 버렸다':'';},
    undoDrop:undoDrop
  };
  D.addEventListener('mousemove',function(e){
    if(!canPick()||drag)return;
    far.unplace();
    var el=D.elementFromPoint(e.clientX,e.clientY);
    if(!el||ours(el)||el===D.body||el===D.documentElement){unplace();return;}
    place(el.getBoundingClientRect());
  },true);

  /* ── 누름과 끌기(판단 1·2·18) — 데스크톱은 8px(`K.slop`) 넘게 끌면 그린 넓이, 폰은 끌기가 없다(세로 긁기는 스크롤) ──
     고르는 동안에만 화면의 원래 동작(링크 이동·단추·<details> 열기)을 막는다 — 잡기 단계에서 가로챈다. 고르기를 끝낸 누름의 뒤따르는 click 은
     `eat` 가 먹는다. 안 먹으면 찍은 행이 그대로 열린다 */
  function down(e){
    if(e.type==='pointerdown')eat=false;
    var t=e.target,hd=t&&t.closest&&t.closest('.mkh'),fr=!hd&&t&&t.closest&&t.closest('.mkfr.cur');
    if(e.type==='pointerdown'&&(hd||fr)&&!e.button&&M&&M.open&&M.cur&&hold(M.cur)){
      var p=M.cur;grab={p:p,c:hd?hd.getAttribute('data-c'):'move',x0:e.clientX,y0:e.clientY,r0:{x:p.r.x,y:p.r.y,w:p.r.w,h:p.r.h}};
      try{(hd||fr).setPointerCapture(e.pointerId);}catch(x){}
      e.preventDefault();e.stopPropagation();return;
    }
    if(!on||ours(t))return;
    e.preventDefault();e.stopPropagation();
    if(e.type==='pointerdown'&&canPick()&&!e.button&&e.pointerType!=='touch'&&!phone())
      drag={x0:e.clientX,y0:e.clientY,on:false,fixed:fixedOf(t),t:t,id:e.pointerId};
  }
  function cancelDrag(){drag=null;if(draw)draw.style.display='none';}
  /* 끌기·손잡이 취소 — 저장하지 않는다(tests/test_issue149.py 그물이 이름으로 잰다) */
  function cancel(){grab=null;cancelDrag();}
  /* 틀 안을 끌지 않고 누르기만 하면 그 밑의 화면이 받는다 — 찍은 행을 눌러 그 화면으로 들어간다 */
  function thru(e){
    var f=layer&&layer.querySelector('.cur');if(!f)return;
    f.style.pointerEvents='none';var el=D.elementFromPoint(e.clientX,e.clientY);f.style.pointerEvents='';
    if(!el||!el.click||ours(el))return;
    /* 보통 누름은 누를 때 초점을 옮긴다 — `click()` 은 안 옮겨서 입력칸을 눌러도 글을 못 쳤다. 이름표(label)는 제 칸으로 간다 */
    var t=el.closest&&(el.closest('input,textarea,select,button,a[href],summary,[tabindex],[contenteditable]')||(el.closest('label')||{}).control);
    if(t&&!t.disabled&&t.focus)t.focus({preventScroll:true});
    el.click();
  }
  D.addEventListener('pointerdown',down,true);
  D.addEventListener('mousedown',down,true);
  D.addEventListener('pointermove',function(e){
    if(grab){
      var gx=e.clientX-grab.x0,gy=e.clientY-grab.y0;
      if(!grab.moved&&grab.c==='move'&&Math.sqrt(gx*gx+gy*gy)<K('slop',8))return;
      grab.moved=true;moveBy(grab.p,grab.c,grab.r0,gx,gy);return;
    }
    if(!drag)return;
    var dx=e.clientX-drag.x0,dy=e.clientY-drag.y0;
    if(!drag.on&&Math.sqrt(dx*dx+dy*dy)>=K('slop',8)){
      drag.on=true;unplace();
      try{drag.t.setPointerCapture(drag.id);}catch(x){}
      if(!draw){draw=mk('div','markui mkdraw');D.body.appendChild(draw);}
    }
    if(drag.on){
      draw.style.display='block';draw.style.left=Math.min(e.clientX,drag.x0)+'px';draw.style.top=Math.min(e.clientY,drag.y0)+'px';
      draw.style.width=Math.abs(dx)+'px';draw.style.height=Math.abs(dy)+'px';
    }
  },true);
  D.addEventListener('pointerup',function(e){
    if(grab){var g=grab;grab=null;if(g.moved)recut(g.p);else if(g.c==='move')thru(e);return;}
    if(!drag)return;
    var d=drag,dx=e.clientX-d.x0,dy=e.clientY-d.y0,mn=K('mkMin',8);
    cancelDrag();
    if(!d.on)return;               /* 누름 — 뒤따르는 click 이 고른다 */
    eat=true;setTimeout(function(){eat=false;},400);
    pickArea({x:Math.min(e.clientX,d.x0),y:Math.min(e.clientY,d.y0),w:Math.max(mn,Math.abs(dx)),h:Math.max(mn,Math.abs(dy))},d.fixed);
  },true);
  D.addEventListener('pointercancel',cancel,true);
  D.addEventListener('click',function(e){
    /* 머리 단추 — 고르는 중이면 `m` 과 같이 끄고(담은 것을 보낸다), 보내기 직전이면 되돌린다. `p` 가 누른 것(사람이 누르지 않은 click)은 화면 보내기다 */
    if(mail&&e.isTrusted!==false&&(on?!M:mail.graced())&&e.target.closest&&e.target.closest('.topsend')){e.preventDefault();e.stopPropagation();flip();return;}
    if(eat||((mail||!on)&&e.detail>1&&now()-pickT<500)){eat=false;e.preventDefault();e.stopPropagation();return;}     /* 고르기를 끝낸 누름의 뒤 — 두 번 누름의 둘째도. 「담고 더 찍기」의 둘째가 칸 밑의 요소를 찍지 않게 */
    /* 화면 보내기 창을 열면 칸을 접는다 — 칸이 창 위에 앉는다. 글은 마크에 남는다 */
    if(!on&&M&&M.open&&e.target.closest&&e.target.closest('[data-ss-open]'))foldBox(true);
    if(!on||ours(e.target))return;
    e.preventDefault();e.stopPropagation();
    if(!canPick())return;
    /* 키보드가 낸 click(Tab 으로 초점을 옮겨 Enter)은 좌표가 0,0 이다 — 그때는 초점 둔 요소를 고른다(설계 8절) */
    var el=e.detail===0?e.target:(D.elementFromPoint(e.clientX,e.clientY)||e.target);
    if(ours(el))return;
    pick(el===D.body||el===D.documentElement?null:el);
  },true);
  onWin('scroll',function(){if(M){placeFrames();if(M.open)paintHandles();}},true);   /* 안쪽 판의 스크롤도 잡는다(capture) */
  onWin('resize',function(){if(M){paintFrames();if(M.open){dock();lift();}}});
  onWin('focus',wake);onWin('pageshow',function(){away=false;leaving=0;if(M)pull();wake();});
  D.addEventListener('visibilitychange',wake);
  far.onFront(wake);
  onWin('beforeunload',function(){leaving=now();});
  /* 떠나는 문서 — 열린 칸을 놓고, 굽던 자리는 못 찍은 것으로 적는다. 뒤로 가기로 되살아나 굽기가 마저 끝나면 다시 적힌다 */
  onWin('pagehide',function(){
    away=true;
    if(!M)return;
    if(job)ST.update(function(s){var m=s.mark;if(m&&m.id===job.id&&m.send)m.left=now();});     /* 답을 못 듣고 떠난다 — 다음 문서가 묻는다(`chase`) */
    if(M.open)unbox();
    M.places.forEach(function(p){if(held(p)&&(p.pic==='wait'||p.fly))ST.place(p.mid,p.n,function(q){q.pic='bad';q.picT=now();});});
  });
  /* 굽는 중(보통 0.5초, 길어야 `K.shot`)에 화면을 옮기면 그 자리의 그림이 사라진다 — 옮기기를 붙들었다가 그림이 저장에 든 뒤 같은 곳으로 잇는다.
     담는 중(`job`)도 붙든다 — 답을 못 듣고 떠나면 다음 화면이 담긴 줄 모른다. 못 붙든 것은 표식을 남겨 다음 문서가 서버에 묻는다(`chase`).
     링크, 단축키, 셸이 이 칸에 넣는 주소, 새로 고침이 모두 이 사건 하나로 온다. 뒤로 가기와 글을 보내는 폼, 이 사건이 없는 브라우저는 못 붙든다 —
     그 자리는 `pagehide` 가 「못 찍음」으로 적는다. 셸의 칸에서는 셸이 먼저 어느 칸에 열지 정하고(web/desk.js·web/stage.js 의 `navigate`) 이 칸에 넣을 때만
     제 표식을 켠 채 옮긴다 — 그 마지막 이동만 붙들고, 이을 때 같은 표식을 켜야 셸이 새 이동으로 다시 세지 않는다 */
  var NAV=window.navigation,leave=null,held0=0;     /* held0 — 처음 붙든 때. 거듭 눌러도 기한은 여기서 센다 */
  if(NAV&&NAV.addEventListener)NAV.addEventListener('navigate',function(e){
    var l=!M?[]:M.places.filter(function(p){return held(p)&&p.fly;}),j=job&&!job.free?job:null,to=e.destination,url=to.url,how=e.navigationType,tok={},t0,
      pass=window.__wdDeskPass?'__wdDeskPass':window.__wdStagePass?'__wdStagePass':'';
    if((!l.length&&!j)||!e.cancelable||how==='traverse'||to.sameDocument||e.hashChange||e.formData||e.downloadRequest!=null||(SLOT&&!pass&&how!=='reload'))return;
    e.preventDefault();t0=now();if(!leave)held0=t0;leave=tok;tell((j?j.t:'그림을 찍는 중이다')+' — 끝나면 옮긴다');
    Promise.race([Promise.all(l.map(function(p){return p.fly;}).concat(j?[j.p]:[])),wait(Math.max(0,held0+K('shot',5000)+1000-t0))]).then(function(){
      if(leave!==tok)return;          /* 붙든 사이에 다른 곳을 눌렀다 */
      leave=null;l.forEach(function(p){p.fly=null;});if(j)j.free=1;
      if(pass)window[pass]=1;
      try{if(how==='reload')location.reload();else if(how==='replace')location.replace(url);else location.assign(url);}
      finally{if(pass)window[pass]=0;}
    });
  });
  ST.on(function(){if(!ready&&!M)return;var had=M;pull();settle();paint();chase();if(mail&&had&&!M)mail.read();});      /* 다른 칸이 담아 끝냈으면 알약의 수가 바뀐다 */

  /* ── Esc 는 층마다 하나(설계 8절, #20568 판단 23) — 크게 보기 → 끄는 중인 넓이 → 고르기 → 메모 칸 접기. 표지만 서 있으면 안 받는다(다른 층의
     Esc 를 가로채지 않는다). 닫은 층을 연 자리로 초점을 돌린다 ── */
  function back(lay,opener,fallback){
    if(window._kb0&&window._kb0.giveBack){window._kb0.giveBack(lay,opener,fallback);return;}
    var t=opener&&opener.isConnected!==false?opener:fallback;
    if(t&&t.focus)t.focus();
  }
  /* 마크 밖에 떠 있는 층 — 행의 ⋯ 메뉴, 대화 상자, 폰 시트(web/keys.js `LAYERED` 와 같은 꼴) */
  function layers(){
    if(!D.querySelectorAll)return [];
    return Array.prototype.filter.call(D.querySelectorAll('dialog[open],details.rowmenu[open],.sheet.on,[role=menu]:not([hidden]),[role=dialog]:not([hidden])'),
      function(e){return !ours(e)&&!!e.getClientRects&&e.getClientRects().length>0;});
  }
  /* 메모 칸을 연 뒤에 뜬 층(없으면 null) — Esc 는 나중에 연 층이 먼저 받는다 */
  function later(){
    if(!M||!M.open||on||view||drag)return null;
    var l=layers().filter(function(e){return under.indexOf(e)<0;});
    return l.filter(modal)[0]||l.pop()||null;
  }
  /* `showModal()` 로 띄운 창 — 글쇠를 안 막고 브라우저가 닫는다 */
  function modal(e){if(!e||e.tagName!=='DIALOG')return false;try{return e.matches(':modal');}catch(x){return true;}}
  /* 칸보다 먼저 떠 있던 층(`under`)도 닫았다 다시 열면 나중 층이다. 다시 여는 누름이나 글쇠가 오는 때에는 닫혀 있으니 그때 뺀다 */
  function aged(){if(under.length&&M&&M.open){var l=layers();under=under.filter(function(e){return l.indexOf(e)>=0;});}}
  onWin('pointerdown',aged,true);onWin('keydown',aged,true);
  function escLayer(){
    if(view){closeView();return;}
    if(drag){cancelDrag();return;}
    if(mail&&mail.listed()){mail.show(false);return;}
    if(!on){foldBox();return;}
    /* 고르기 끄기 — 초점이 띠 안에 있었을 때만 머리 단추로 돌린다(띠는 초점을 가두는 층이 아니다) */
    var a=D.activeElement,inBar=!!(bar&&a&&bar.contains&&bar.contains(a)),f=from;
    stopPick();
    if(inBar&&f!=='box')back(null,chip&&chip.go||snd,tog);
  }
  /* 글 칸의 Esc — 초점이 글 칸에 남은 채 뜬 행 메뉴는 Esc 를 안 받으니(web/rowmenu.js `WRITE`) 여기서 접는다 */
  function escText(e){
    var l=later();if(l&&l.tagName!=='DETAILS')return;
    e.preventDefault();e.stopPropagation();
    if(l)l.removeAttribute('open');else escLayer();
  }
  function onEsc(e){
    if(e.key!=='Escape'||!(on||view||drag||(M&&M.open)||(mail&&mail.listed())))return;
    if(window._kb0){if(!window._kb0.takeEsc(e))return;}
    else{if(e.defaultPrevented)return;e.preventDefault();}
    escLayer();
  }
  /* 나중에 뜬 층이 있으면 비킨다. 그 층이 안 받으면 창까지 올라온 것을 받는다 — Esc 가 아무 일도 안 하고 끝나지 않게. 브라우저가 닫는 창은 놔둔다 */
  D.addEventListener('keydown',function(e){if(!later())onEsc(e);});
  onWin('keydown',function(e){if(!modal(later()))onEsc(e);});
  /* 단축키 m(#1132) — 콘솔 화면은 keys.js 가 쥔다. 리포트 열람·문서 창처럼 keys.js 가 없는 별도 창은
     토글에 data-mkey 가 붙어 오고(단축키 켬일 때만) 여기서 받는다. 입력칸·조합키·한글 조합 중·눌러 둔 반복은
     건너뛴다. 글자는 keys.js ch() 와 같은 규칙 — ASCII 한 글자면 그 값, 아니면 e.code(한글 자판의 ㅡ). */
  D.addEventListener('keydown',function(e){
    if(!tog.dataset.mkey||e.defaultPrevented||e.isComposing||e.repeat)return;
    if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;
    var t=e.target;
    if(t&&(t.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName||'')))return;
    var k=e.key||'',c=(k.length===1&&k.charCodeAt(0)>=32&&k.charCodeAt(0)<127)?k.toLowerCase():(e.code==='KeyM'?'m':'');
    if(c!=='m')return;
    e.preventDefault();flip();
  });

  /* 패널(nochrome)도 묻는다 — 담당자에게 가는 갈래인지 알아야 한다. 지금 갈래의 패널은 종전대로 알약을 안 띄운다(showPill).
     마킹 자리의 그림(`shot`, 설정 mark.shot)과 자리 상한(`cap`)도 여기서 읽는다(이슈 #20485 판 2) */
  /* 저장을 읽어 표지로 선다 — 칸은 안 연다(판단 20). 고르던 창이면 고르기를 잇는다 */
  function begin(){if(ready)return;ready=true;if(mail)resafe();pull();settle();askOld();paint();chase();missed();}
  function load(){
    fetch(WDB+'/inbox/mark',{credentials:'same-origin',headers:{'Accept':'application/json'}})
      .then(function(r){return r.ok?r.json():null;}).then(function(j){
        if(j&&j.cap>0)CFG.cap=j.cap;
        if(j&&j.to==='keeper'&&window.wdMarkKeeper){
          CFG.shot='ring';
          mail=window.wdMarkKeeper.start({token:tog.dataset.token||'',float:FLOAT,nochrome:D.body.classList.contains('nochrome'),batch:j.batch,
            marking:function(){return on;},using:function(){return !!M;},boxed:function(){return !!(M&&M.open&&!on);},front:front,chip:function(){return chip;},bar:function(){return bar;},
            pick:function(){setMode(true);},quit:function(){quit();},paint:paint,tell:tell,focusBand:focusBand});
          /* 응답 전에 연 메모 칸은 작성자의 단추로 서 있다 — 적던 글은 저장에 두고 다시 세운다 */
          var up=M&&M.open&&box;
          if(up){stash();if(watch){watch.disconnect();watch=null;}box.remove();box=null;}
          begin();if(up&&M)openBox();return;
        }
        if(j&&/^(crop|ring|off)$/.test(j.shot||''))CFG.shot=j.shot;
        begin();
        if(D.body.classList.contains('nochrome'))return;
        mate=!!(j&&j.keeper);showPill(j);
      }).catch(begin);
  }
  if(D.readyState==='complete')load();else onWin('load',load);
})();
