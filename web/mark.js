(function(){
  var WDB=window.WD_BASE||'';
  /* 앱 경로(접두 뗀) — 라우트 판정과 서버가 다시 접두를 붙이는 값(저장된 화면 주소)에 쓴다 */
  function ap(p){return WDB&&p.indexOf(WDB+'/')===0?p.slice(WDB.length):p;}
  /* 화면 마킹(이슈 #1120, #1113 설계 §9.5) — 토글(.topmark)을 켜면 고칠 자리를 콕 찍어
     메모와 함께 인박스 「화면 마킹」 묶음에 담는다. 마크 모양은 EdgeSquare tools/mark/core/overlay.js
     를 따랐다(요소 강조 → 클릭 → 메모 상자, 요소 없이 화면 전체 마크). 코드는 옮기지 않았다(D6 A).
     담는 칸은 화면 주소·화면 제목·CSS 선택자·요소 글 발췌 80자·뷰포트 폭·높이·요소 좌표·메모다.
     한 마크가 자리를 1~6곳 든다(이슈 #20485 판 2, specs/2026-12-18-multishot-design.md) — 누르면 요소, 데스크톱에서 끌면 그린 넓이(끌어 고름),
     띠의 「화면 전체 고르기」. 자리마다 고른 순간 창을 구워(`wdBake`) 그 자리를 오린 그림을 붙인다(설정 mark.shot — crop·ring·off).
     그림이 있으면 multipart, 없으면 종전 urlencoded 로 보낸다. 받는 세션은 그림을 먼저 보고, 필요하면 선택자로 `capture shot` 을 다시 찍는다.
     사람 입력은 서버가 ui.esc 로 그린다. 여기서는 innerHTML 에 사람 글을 넣지 않는다(textContent 만).
     산 세션이 붙은 이슈 화면이면 상자에 「#<번호> 세션에 보내기」가 더 선다(이슈 #1181, 번호는 #1232) — 같은 마크를
     `POST /issues/<id>/sessionchat/mark` 로 보내면 오린 그림을 붙인 대화 글 하나로 그 세션에 보낸다. 그림이 없고 자리가 하나면
     서버가 그 자리를 `capture shot` 으로 찍어 붙인다.
     크롬 화면의 토글은 감춰 두었다(이슈 #20110) — 머리에는 「화면 보내기」 단추(.topsend) 하나가 서고, 마킹은 그 창에서 고르거나 `m` 으로
     켠다. 마킹 중에는 그 단추가 이 토글 노릇을 하고(`face`), 띠에 「화면 보내기」가 서서 돌아간다. 창(web/screensend.js)은 `window.wdMark`
     로 켜고 끄고, 지금 화면의 주소·제목·이슈를 읽는다.
     한 창 여러 칸에서는 위쪽 탭 줄·왼쪽 메뉴·아래 상태 표시줄이 위층(셸) 문서에 있다(이슈 #20485). 칸에서 마킹을 켜면 `far` 가 셸 창에
     손잡이를 걸어 그 자리도 고르게 하고, 끄거나 칸이 가려지거나 떠나면 모두 걷는다. */
  /* 별도 창(#1132)에선 우리가 붙인 `.topmark.markfloat` 를 먼저 집는다 — 리포트 본문이 `<html>`·head 요소에
     topmark 클래스를 달아도 그것을 토글로 잡지 않게. 셸 화면엔 markfloat 가 없어 종전대로 `.topmark`. */
  var tog=document.querySelector('.topmark.markfloat')||document.querySelector('.topmark');
  if(!tog)return;
  var snd=tog.classList.contains('markfloat')?null:document.querySelector('.topsend'),sndTip=snd?snd.getAttribute('data-tip')||'':'',toSend=null;
  var on=false,hl=null,bar=null,box=null,pill=null,watch=null,mate=false;
  /* 팀원 콘솔이 담당자에게 보내는 갈래(이슈 #20442) — `to` 가 `keeper` 면 띠·상자·알약을 web/mark_keeper.js 에 넘긴다. 그 밖은 이 파일 그대로다 */
  var keeper=null;

  function mk(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e;}
  function ours(el){return !!(el&&el.closest&&el.closest('.markui,.topmark,.topsend,div.ss,.ss-view,.ss-toast'));}   /* 맨 `.ss` 는 코드 색칠의 `span.ss` 까지 잡는다 */
  function squash(t){return String(t||'').replace(/\s+/g,' ').trim();}

  /* 선택자 — overlay.js cssPath 와 같은 꼴: id 가 있으면 거기서 끊고, 아니면 태그+클래스 하나+nth-child 를
     다섯 단까지. 세션이 `capture shot --selector` 로 그대로 쓰므로 document.querySelector 로 다시
     찾아지는지 확인하고, 다른 요소가 잡히면 단을 더 올린다(최대 8단). */
  /* 클래스는 첫 하나만 싣는다 — 서버가 그린 바탕 클래스가 맨 앞이고, 화면 JS 가 붙였다 떼는 상태 클래스는
     classList.add 로 뒤에 붙는다. 상태 클래스가 실리면 새로 연 화면에서 선택자가 아무것도 못 찾는다
     (#1120 라이브 하네스 실측: 작업 흐름의 머문 행에 붙는 `sel`). 첫 클래스가 상태 이름이면 그것도 뺀다 —
     목록은 web/*.js 의 classList 호출을 센 것이다. */
  var STATE=/^(on|off|sel|open|active|dragging|gesturing|dnd|resizing|pressing|annot|tipon|tipoff|tipmeasure|tcur|fcur|spin|bump|rankover|navhide|navfold|zen|hk-g|hinting|hkon|tf-off|marking)$/;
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
  function excerpt(el){
    var t=squash(el.innerText||el.value||el.getAttribute('aria-label')||el.getAttribute('title')||'');
    return t.length>80?t.slice(0,79)+'…':t;
  }
  function screenTitle(){
    var h=document.querySelector('.top h1');
    return squash(h?h.textContent:document.title);
  }

  /* 이 화면이 산 세션이 붙은 이슈인가(이슈 #1181) → 이슈 번호, 아니면 ''. 이슈의 두 면(`/issues/<id>`·`/issues/<id>/talk`,
     이슈 #2245)은 대화 면 뿌리(id `sessionchat`) 또는 머리 면 전환(`nav.faces[data-iid]`), `/issues`(차례별)에서 열린 상세
     패널(`[data-pane=detail] [data-panel]`)은 그 안 「대화 면에서 보내기」 줄(`.tk-go[data-iid]`)을 뿌리로 본다. 뿌리의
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
    function mine(){return !!(h&&F.isConnected&&String(P.wdDesk.front())===F.getAttribute('data-id'));}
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
      if(!h.busy())h.pick(e.target,false);
    }
    function over(e){
      if(!mine()||h.busy())return;
      if(zoneOf(e.target))place(e.target.getBoundingClientRect());else unplace();
    }
    /* 셸에 포커스가 있을 때 — Enter·Space 는 포커스한 자리를 찍는다(탭은 이 키로 칸을 옮긴다) */
    function key(e){
      if(!mine()||e.isComposing||(e.key!=='Enter'&&e.key!==' ')||!zoneOf(e.target))return;
      stop(e);
      if(!e.repeat&&!h.busy())h.pick(e.target,true);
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
      if(!live)return;
      live=false;evs.forEach(function(x){P.removeEventListener(x[0],x[1],!!x[2]);});
      Q.documentElement.classList.remove('marking');fold(false);
      if(ring){ring.remove();ring=null;}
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
    return {is:is,place:place,unplace:unplace,fold:fold,covers:covers,win:function(){return Q?P:null;},frame:function(){return F.getBoundingClientRect();},
      set:function(v){h=v;if(v&&!document.hidden)hook();else unhook();},
      near:function(r){
        var f=F.getBoundingClientRect();
        return {left:r.left-f.left,right:r.right-f.left,top:r.top-f.top,bottom:r.bottom-f.top,width:r.width,height:r.height};
      }};
  })();
  /* 누른 자리 하나 — 두 갈래(이 파일·web/mark_keeper.js)가 같은 값을 쓴다. 셸의 자리는 폭·높이·좌표가 셸 창의 것이다: 셸 없이 연 화면도 그 창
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
  /* ── 한 마크에 자리 여럿(이슈 #20485 판 2, 설계 specs/2026-12-18-multishot-design.md) ──────────────────────────────
     M — 지금 마크. 첫 자리를 고를 때 서고 담기·버리기로 끝난다
       path·title·vw·vh·scope : 첫 자리를 고른 화면(판단 46·50 — vw·vh 는 마킹이 도는 칸 창)
       places[] : {n, kind:'el'|'area'|'whole', el, far, sp, r:{x,y,w,h}(문서 좌표, fixed·셸 자리면 창 좌표), fixed,
                   selector, said, note, bk:{img, vw, vh, sx, sy}|null(구운 창과 그때 스크롤), pic:'wait'|'ok'|'bad'|'', blob, url, t0}
       seq, cur(지금 자리), open(메모 칸), adding(자리 더하는 중), fold(폰 시트 접음), memo
     view(크게 보는 자리), gone(뺀 자리 되돌리기), dropped(버린 마크 되돌리기), say(띠가 잠깐 하는 말), drag(끄는 넓이), grab(손잡이) */
  var D=document,FLOAT=tog.classList.contains('markfloat'),NONCE=(D.currentScript&&D.currentScript.nonce)||'';
  var CFG={shot:'off',cap:6};      /* GET /inbox/mark 의 응답 전에는 찍지 않는다 — 굽기 자산을 부르지 않는다 */
  var MAX_PIC=8*1024*1024;         /* 그림 한 장 상한 — 서버 inbox.MARK_MAX_PIC 과 같은 값 */
  var M=null,view=null,gone=null,dropped=null,say=null,drag=null,grab=null,eat=false,layer=null,draw=null,bakeP=null,padB=null,T={};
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
    if(i){b.appendChild(i);b.appendChild(mk('span',null,text));}else b.textContent=text;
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
  function canPick(){return on&&!keeper&&(!M||!M.open||M.adding)&&!view;}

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
    var bk=p.bk,w=bk?bk.vw:(p.far&&p.sp?p.sp.vw:window.innerWidth),h=bk?bk.vh:(p.far&&p.sp?p.sp.vh:window.innerHeight);
    if(p.kind==='whole')return {x:0,y:0,w:w,h:h};
    var ox=p.fixed?0:(bk?bk.sx:sx()),oy=p.fixed?0:(bk?bk.sy:sy());
    return {x:p.r.x-ox,y:p.r.y-oy,w:p.r.w,h:p.r.h};
  }
  /* 닻 — 자리를 고른 요소(끌어 고름은 넓이를 감싼 요소)의 그때 창 좌표와 문서 스크롤. 안쪽 스크롤 판·sticky 안의 자리는 문서 스크롤만
     따라가면 틀이 어긋난다 — 닻이 문서 스크롤과 달리 움직인 만큼(drift) 틀을 옮긴다. 닻이 화면에서 빠지면 문서 스크롤만 따른다 */
  function anchor(p,el){
    p.ar=null;
    if(!el||el===D.body||el===D.documentElement||!el.getBoundingClientRect)return;
    var b=el.getBoundingClientRect();p.ar={a:el,x:b.left,y:b.top,sx:sx(),sy:sy()};
  }
  function drift(p){
    var a=p.ar;if(!a||p.far||!a.a.isConnected)return {x:0,y:0};
    var b=a.a.getBoundingClientRect();if(!b.width&&!b.height)return {x:0,y:0};
    return {x:Math.round(b.left-(a.x-(p.fixed?0:sx()-a.sx))),y:Math.round(b.top-(a.y-(p.fixed?0:sy()-a.sy)))};
  }
  /* 다시 찍기 전 — 틀이 보이는 곳을 자리로 삼고 닻을 새로 잡는다(새로 구운 그림에서 같은 곳을 오린다) */
  function rebase(p){
    if(p.far||!p.r||!p.ar)return;
    var d=drift(p);p.r={x:p.r.x+d.x,y:p.r.y+d.y,w:p.r.w,h:p.r.h};anchor(p,p.ar.a);
  }
  /* 지금 창에서 보이는 자리(틀·손잡이·메모 칸 자리 고르기) */
  function nowR(p){
    if(p.far){var n=far.near({left:p.r.x,top:p.r.y,right:p.r.x+p.r.w,bottom:p.r.y+p.r.h,width:p.r.w,height:p.r.h});return {x:n.left,y:n.top,w:p.r.w,h:p.r.h};}
    var d=drift(p);
    return p.fixed?{x:p.r.x+d.x,y:p.r.y+d.y,w:p.r.w,h:p.r.h}:{x:p.r.x-sx()+d.x,y:p.r.y-sy()+d.y,w:p.r.w,h:p.r.h};
  }
  /* 끌어 고른 넓이(창 좌표)의 글(판단 35) — 넓이를 다 감싸는 가장 작은 요소와 넓이 안에 다 든 글 80자 */
  function areaInfo(v){
    var el=D.elementFromPoint(v.x+v.w/2,v.y+v.h/2),said=[];
    while(el&&el!==D.body&&el!==D.documentElement){
      var b=el.getBoundingClientRect();
      if(!ours(el)&&b.left<=v.x+1&&b.top<=v.y+1&&b.right>=v.x+v.w-1&&b.bottom>=v.y+v.h-1)break;
      el=el.parentElement;
    }
    if(!el||el===D.documentElement)el=D.body;
    try{
      var tw=D.createTreeWalker(el,4),n=0,len=0;
      while(tw.nextNode()&&n++<4000&&len<120){
        var t=tw.currentNode,s=squash(t.nodeValue);if(!s||ours(t.parentElement))continue;
        var rg=D.createRange();rg.selectNodeContents(t);var q=rg.getBoundingClientRect();
        if(q.width&&q.left>=v.x-1&&q.top>=v.y-1&&q.right<=v.x+v.w+1&&q.bottom<=v.y+v.h+1){said.push(s);len+=s.length+1;}
      }
    }catch(e){}
    var t2=squash(said.join(' '));
    return {el:el===D.body?null:el,said:t2.length>80?t2.slice(0,79)+'…':t2};
  }

  /* ── 굽기(판단 4·47·49) — 고른 순간 그 창을 한 번 굽고(`wdBake`) 그 자리를 오린다. 손잡이로 넓이를 고치면 같은 구운 그림에서 다시 오린다 ── */
  /* 굽기 자산이 없는 문서(패널·별도 창)는 받아 싣는다 — web/mark_keeper.js 의 need() 와 같은 길(그 파일은 고치지 않는다, 판단 52) */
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
  function bake(p){
    if(CFG.shot==='off'||p.kind==='area'&&!p.r){p.pic='';return;}
    var w=p.far?far.win():window,lim=K('shot',5000),tok={},bk={};
    p.pic='wait';p.t0=Date.now();p.job=tok;p.bk=null;
    if(!w){p.pic='bad';return;}
    /* 그 창을 읽는 때의 스크롤 — 굽기 자산을 받아 실은 뒤 읽으면 그새 폰 시트가 화면을 밀었을 수 있다 */
    function go(){bk.vw=w.innerWidth;bk.vh=w.innerHeight;bk.sx=p.far?0:sx();bk.sy=p.far?0:sy();return w.wdBake();}
    var job;
    if(w.wdBake){try{job=Promise.resolve(go());}catch(e){job=Promise.reject(e);}}
    else job=(p.far?needFar(w):need()).then(go);
    p.done=Promise.race([job.then(function(o){
      try{if(o.url)URL.revokeObjectURL(o.url);}catch(e){}
      return loadImg(o.blob);
    }),wait(lim)]).then(function(im){
      if(p.job!==tok)return;
      if(!im){miss(p);return;}
      bk.img=im;p.bk=bk;return cut(p);
    }).catch(function(){if(p.job===tok)miss(p);});
  }
  function miss(p){p.pic='bad';p.blob=null;paintRow(p);}
  function col(name,dflt){
    var v='';
    try{v=FLOAT?getComputedStyle(box||D.body).getPropertyValue('--mk-'+name):getComputedStyle(D.documentElement).getPropertyValue('--'+name);}catch(e){}
    return (v||'').trim()||dflt;
  }
  function jpeg(c,q){return new Promise(function(ok){try{c.toBlob(function(b){ok(b);},'image/jpeg',q);}catch(e){ok(null);}});}
  /* 오리기 — 설정 `mark.shot`: crop 은 그 자리만, ring 은 창 전체에 자리 테 두 겹(web/mark_keeper.js `ringed` 꼴을 옮겨 적었다) */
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
      p.blob=b;p.url=URL.createObjectURL(b);p.pic='ok';paintRow(p);
    });
  }
  function drop(p){p.job=null;if(p.url){try{URL.revokeObjectURL(p.url);}catch(e){}p.url='';}p.blob=null;}

  /* ── 자리 고르기 ── */
  /* 누른 요소(el), 화면 전체(null) — 셸 틀(far)도 이 길이다 */
  function pick(el){
    if(!canPick())return;
    var scope=el?panelOf(el):(M?M.scope:null),sp=spotOf(el,scope);
    add(el?'el':'whole',sp,el,scope,null);
  }
  /* 끌어 그린 넓이(창 좌표) */
  function pickArea(v,fixed){
    if(!canPick())return;
    var info=areaInfo(v),scope=info.el?panelOf(info.el):(M?M.scope:null),sp=spotOf(info.el,scope);
    add('area',sp,info.el,scope,{v:v,fixed:fixed,said:info.said});
  }
  function add(kind,sp,el,scope,area){
    /* 마크는 첫 자리를 고른 화면에 묶인다(판단 46) */
    if(M&&sp.path.split('#')[0]!==M.path.split('#')[0]){tell('다른 화면이다 — 이 마크를 담은 뒤 새 마크로');return;}
    if(M&&M.places.length>=CFG.cap){tell('자리는 '+CFG.cap+'곳까지다');return;}
    if(dropped)endDrop();
    if(!M)M={path:sp.path,title:sp.title,vw:window.innerWidth,vh:window.innerHeight,scope:scope,places:[],seq:0,cur:null,open:false,adding:false,fold:false,memo:''};
    var p={n:++M.seq,kind:kind,el:el,far:!!sp.far,sp:sp,zone:sp.zone||'',note:'',pic:'',bk:null,blob:null,url:''};
    if(kind==='area'){p.fixed=area.fixed;p.r=toR({left:area.v.x,top:area.v.y,width:area.v.w,height:area.v.h},area.fixed);p.selector=sp.selector;p.said=area.said;}
    else if(el){p.fixed=p.far||fixedOf(el);p.r=toR(sp.r,p.fixed);p.selector=sp.selector;p.said=sp.said||excerpt(el);}
    else{p.fixed=true;p.r=null;p.selector='';p.said='';}
    if(p.r)anchor(p,el);
    M.places.push(p);M.cur=p;
    bake(p);                         /* 틀을 그리기 전에 — 굽기는 `.markui` 를 빼고 읽는다 */
    unplace();
    if(p.far){far.place(sp.r);far.fold(true);}else far.unplace();
    M.adding=false;
    openBox();
  }

  /* ── 틀(판단 36·43·51) — 고른 자리는 실선 + 옅은 채움 + 번호, 지금 자리만 손잡이. 셸 자리는 셸 창의 테(far.place)가 든다 ── */
  function paintFrames(){
    if(!layer){layer=mk('div','markui mklayer');layer.setAttribute('aria-hidden','true');D.body.appendChild(layer);}
    clear(layer);
    if(!M)return;
    var cur=M.open&&!M.adding&&!view;
    M.places.forEach(function(p){
      if(p.kind==='whole'||p.far)return;
      var fr=mk('div','mkfr'+(p===M.cur&&cur?' cur':'')+(p.fixed?' fx':'')+(nowR(p).y<28?' nb':''));
      fr.setAttribute('data-n',String(p.n));fr.mkp=p;
      setFr(fr,p);
      fr.appendChild(mk('span','mkno',String(p.n)));
      layer.appendChild(fr);
    });
    paintHandles();
  }
  /* 틀 하나의 자리 — 붙박이는 창 좌표, 나머지는 문서 좌표. 둘 다 닻이 따로 움직인 만큼 더한다 */
  function setFr(fr,p){
    var d=drift(p);
    fr.style.left=(p.r.x+d.x)+'px';fr.style.top=(p.r.y+d.y)+'px';fr.style.width=p.r.w+'px';fr.style.height=p.r.h+'px';
  }
  function placeFrames(){
    if(!layer)return;
    for(var i=0;i<layer.children.length;i++){var fr=layer.children[i];if(fr.mkp)setFr(fr,fr.mkp);}
  }
  var CORNER={nw:'왼쪽 위',ne:'오른쪽 위',sw:'왼쪽 아래',se:'오른쪽 아래'};
  /* 손잡이(판단 15·16·42) — 지금 자리에만 넷. DOM 에서는 메모 칸 바로 앞이라 메모 칸에서 Shift+Tab 으로 닿는다. 창 좌표(fixed)로 선다 */
  function paintHandles(){
    var hs=box&&box.hs;if(!hs)return;
    var p=M&&M.cur,show=p&&M.open&&!M.adding&&!view&&p.kind!=='whole'&&!p.far&&p.r;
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
    var r=nowR(p);
    for(var i=0;i<hs.children.length;i++){
      var h=hs.children[i],c=h.getAttribute('data-c');
      h.style.left=(c[1]==='w'?r.x:r.x+r.w)+'px';h.style.top=(c[0]==='n'?r.y:r.y+r.h)+'px';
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
    clearTimeout(T.cut);
    paintRow(p);
    if(p.bk&&p.bk.img)T.cut=setTimeout(function(){if(p.bk){p.pic='wait';paintRow(p);p.job={};cut(p);}},120);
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
  function openBox(){
    M.open=true;M.adding=false;
    if(!box)buildBox();
    paint();
    var ta=box&&box.ta;
    if(M.cur&&M.cur.far)try{window.focus();}catch(e){}       /* 초점이 셸에 있으면 칸으로 — 안 옮기면 친 글이 셸로 간다 */
    if(ta&&!(phone()&&M.fold))ta.focus();
  }
  function buildBox(){
    box=mk('div','markui markbox');box.setAttribute('role','dialog');box.setAttribute('aria-label','마크 메모');
    var head=mk('div','markhead'),where=mk('div','markwhere');head.appendChild(where);
    var fold=null;
    if(phone()){
      fold=ib('btn sm ghost mkfold','expand_more','메모 칸 접기 — 화면을 본다','접기',function(){M.fold=!M.fold;paintBox();if(!M.fold)box.ta.focus();});
      head.appendChild(fold);
    }
    var list=mk('ol','mklist');list.setAttribute('aria-label','이 마크의 자리');
    var none=mk('p','mknone','자리가 없다 — 메모와 화면 주소만 간다');
    var more=btn('btn sm mkadd','자리 더하기','add',startAdd);
    var cap=mk('p','mknone','');
    var hs=mk('div','mkhs');
    var lab=mk('label','mklab','메모 — 첫 줄이 제목이 된다');
    var ta=mk('textarea','markmemo');ta.rows=3;ta.placeholder='무엇이 불편한가 — 첫 줄이 제목이 된다';ta.id='mkmemo';lab.setAttribute('for','mkmemo');
    ta.value=M.memo||'';
    var err=mk('div','markerr');err.setAttribute('aria-live','polite');
    /* 단추 꼴(docs/console-screens.md) — 채운 단추는 주 동작 「담기」 하나, 나머지는 ghost. 상자 안 동작이라 sm. */
    var row=mk('div','btns');
    var save=mk('button','btn sm','담기');save.type='button';
    /* 세션 갈래의 대상은 상자를 연 순간이 아니라 지금 화면의 이슈다(이슈 #1232) — 상자가 열린 뒤에도 패널은 바뀔 수 있다
       (flow.js 의 키보드 포커스 고르기. 올려 놓기로는 고르지 않는다, 이슈 #20090). 그래서 단추는 늘 만들어 두고, 패널이 바뀔 때마다
       글(대상 번호)과 보임을 다시 맞추고, 누를 때 한 번 더 읽는다. 패널 안 자리는 그 패널의 이슈만 대상이 된다 —
       다른 이슈 패널로 바뀌었으면 그 마크를 남의 세션에 보내지 않는다. */
    var toS=mk('button','btn sm ghost','');toS.type='button';
    var cancel=mk('button','btn sm ghost','취소');cancel.type='button';
    row.appendChild(save);row.appendChild(toS);row.appendChild(cancel);
    /* 팀원 콘솔에만(#20110 판단 52) — 마크는 팀 이슈가 되지 않는다. 담당자에게 간 줄 알고 기다리지 않게 */
    var note=mate?mk('p','marknote','담은 마크는 내 인박스에만 남는다. 담당자에게는 「화면 보내기」로 보낸다.'):null;
    [head,list,none,more,cap,hs,lab,ta].forEach(function(x){box.appendChild(x);});
    if(note)box.appendChild(note);
    box.appendChild(err);box.appendChild(row);
    box.where=where;box.list=list;box.none=none;box.more=more;box.cap=cap;box.hs=hs;box.ta=ta;box.err=err;box.save=save;box.toS=toS;box.fold=fold;
    D.body.appendChild(box);
    var busyS=false;
    function target(){
      var i=liveIssue(),sc=M&&M.scope;
      return sc&&sc.getAttribute('data-panel')!==i?'':i;
    }
    function aim(){
      if(busyS)return;
      var i=target();
      /* .btn 의 display 가 [hidden] 을 덮는다 — 스타일로도 숨긴다 */
      toS.hidden=!i;toS.style.display=i?'':'none';
      if(!i)return;
      toS.textContent='#'+i+' 세션에 보내기';
      toS.title='#'+i+' 의 산 세션에 메모와 자리 그림을 보낸다 — 인박스에는 안 담는다';
    }
    aim();
    var MO=window.MutationObserver,pn=D.querySelector('[data-pane=detail]');
    if(MO&&pn){
      watch=new MO(aim);
      watch.observe(pn,{subtree:true,childList:true,attributes:true,attributeFilter:['hidden','data-live','data-iid','data-panel']});
    }
    cancel.addEventListener('click',function(){discard();});
    ta.addEventListener('input',function(){err.textContent='';if(M)M.memo=ta.value;});
    ta.addEventListener('keydown',function(e){
      if(e.key==='Escape'){e.preventDefault();e.stopPropagation();escLayer();}
      else if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();save.click();}
    });
    function memoOf(){
      var memo=ta.value.trim();
      if(!memo){err.textContent='메모를 한 줄 적어라';ta.focus();return null;}
      return memo;
    }
    /* 두 갈래가 같은 폼(token·payload, 그림이 있으면 pic<n>)·같은 응답 꼴({error} 또는 결과)을 쓴다. 도는 동안 두 단추를 다 막고, 누른
       단추 글을 busy 로 바꿔 둔다(.markerr 는 빨강이라 진행 글을 거기 쓰지 않는다). 찍는 중인 자리가 있으면 그 자리의 남은 시간만 기다린다(판단 49) */
    function post(url,memo,btn0,busy,fail,done){
      var label=btn0.textContent,mm=M;
      save.disabled=true;toS.disabled=true;err.textContent='';
      function again(t){save.disabled=false;toS.disabled=false;btn0.textContent=label;busyS=false;aim();err.textContent=t;}
      function go(){
        if(M!==mm)return;
        var m=payload(memo),pics=M.places.filter(function(p){return p.pic==='ok'&&p.blob;}),body,hd={'Accept':'application/json'};
        if(busy)btn0.textContent=pics.length?'보내는 중…':busy;    /* 그림이 없으면 서버가 그 자리를 찍는다 */
        if(pics.length){
          body=new FormData();body.append('token',tog.dataset.token||'');body.append('payload',JSON.stringify(m));
          pics.forEach(function(p){body.append('pic'+p.n,p.blob,'pic'+p.n+'.jpg');});
        }else{
          body='token='+encodeURIComponent(tog.dataset.token||'')+'&payload='+encodeURIComponent(JSON.stringify(m));
          hd['Content-Type']='application/x-www-form-urlencoded';
        }
        fetch(url,{method:'POST',credentials:'same-origin',headers:hd,body:body})
          .then(function(res){return res.json().then(function(j){return {ok:res.ok,j:j};});})
          .then(function(x){
            if(!x.ok){again((x.j&&x.j.error)||fail);return;}
            var n=M?M.places.length:0;
            closeMark(true);done(x.j,n);
          })
          .catch(function(){again(fail+' — 연결을 확인해라');});
      }
      var waits=M.places.filter(function(p){return p.pic==='wait'&&p.done;});
      if(!waits.length){go();return true;}
      btn0.textContent='그림 기다리는 중…';
      Promise.all(waits.map(function(p){return p.done;})).then(go,go);
      return true;
    }
    save.addEventListener('click',function(){
      var m=memoOf();if(!m)return;
      post(WDB+'/inbox/mark',m,save,'',"담지 못했다",function(j,n){
        showPill(j);
        tell('인박스 「관제소 화면 마킹」 묶음 #'+j.group+'에 담았다 — 자리 '+n+'곳, 묶음 '+j.n+'건',WDB+'/inbox/'+j.group);
        if(pill){pill.classList.add('bump');setTimeout(function(){if(pill)pill.classList.remove('bump');},600);}
      });
    });
    toS.addEventListener('click',function(){
      var m=memoOf();if(!m)return;
      aim();
      var siid=target();
      if(!siid){err.textContent='이 화면 이슈에 산 세션이 없어 보내지 못했다 — 「담기」로 인박스에 담아라';return;}
      busyS=true;
      post(WDB+'/issues/'+siid+'/sessionchat/mark',m,toS,'찍어서 보내는 중…','세션에 보내지 못했다',
        function(j){tell((j&&j.note)||'세션에 보냈다');});
    });
  }
  /* 보내는 몸 — 여덟 칸(1번째 자리를 비춘다, 옛 서버·옛 본문과 같다) + `places`(설계 3.1). 자리가 없으면 `places` 를 빼 화면 전체 마크로 간다(판단 23) */
  function payload(memo){
    var p1=M.places[0],m={path:M.path,title:M.title,vw:M.vw,vh:M.vh,memo:memo,selector:'',excerpt:''};
    function rect(p){var r=vr(p);return {x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.w),h:Math.round(r.h)};}
    if(p1&&p1.kind!=='whole'&&p1.selector){m.selector=p1.selector;m.excerpt=p1.said;m.rect=rect(p1);}
    if(M.places.length)m.places=M.places.map(function(p){
      var ok=p.pic==='ok'&&!!p.blob,o={n:p.n,kind:p.kind,selector:p.kind==='whole'?'':p.selector,excerpt:p.kind==='whole'?'':p.said,
        note:p.note||'',pic:ok?'pic'+p.n:'',nopic:CFG.shot!=='off'&&!ok?'fail':'',shell:null};
      if(p.kind!=='whole')o.rect=rect(p);
      if(p.far)o.shell={vw:p.bk?p.bk.vw:p.sp.vw,vh:p.bk?p.bk.vh:p.sp.vh};
      return o;
    });
    return m;
  }
  function paintBox(){
    if(!box)return;
    var open=M&&M.open&&!M.adding&&!view;
    box.classList.toggle('mkaway',!open);
    if(!M)return;
    var n=M.places.length,multi=n>1;
    box.where.textContent=(M.title||'화면')+' · '+(n?'자리 '+n+'곳':'자리 없음');
    box.classList.toggle('fold',!!M.fold);
    if(box.fold){
      var fi=box.fold.querySelector('.msr');if(fi)fi.textContent=M.fold?'expand_less':'expand_more';
      var fl=M.fold?'메모 칸 펴기':'메모 칸 접기 — 화면을 본다';box.fold.setAttribute('aria-label',fl);box.fold.title=fl;
      box.fold.setAttribute('aria-expanded',M.fold?'false':'true');
    }
    /* 자리 줄은 자리가 바뀔 때만 다시 세운다 — 자리 메모를 쓰는 중에 그림이 와도 글 칸이 안 바뀐다 */
    var ids=M.places.map(function(p){return p.n;}).join(',')+(multi?'m':'');
    if(box.list.ids!==ids){
      clear(box.list);box.list.ids=ids;
      M.places.forEach(function(p){p.row=mk('li','mkpl');p.row.setAttribute('data-n',String(p.n));box.list.appendChild(p.row);paintRow(p);});
    }
    box.list.style.display=n?'':'none';
    box.none.style.display=n?'none':'';
    box.more.style.display=n<CFG.cap?'':'none';
    box.cap.textContent=n<CFG.cap?'':'자리는 한 마크에 '+CFG.cap+'곳까지다';
    box.cap.style.display=n<CFG.cap?'none':'';
    paintGone();
    dock();
  }
  /* 자리 한 줄 — 그림, 「자리 n · 종류 · w×h」, 누른 곳의 글, 자리가 둘 이상이면 자리 메모, 빼기(판단 11·13·21·22) */
  function paintRow(p){
    var row=p.row;if(!row||!M||M.places.indexOf(p)<0)return;
    var multi=M.places.length>1,lab='자리 '+p.n,r=vr(p),th=null;
    clear(row);
    if(p.pic==='wait'){th=mk('div','mkth wait');th.setAttribute('role','img');th.setAttribute('aria-label',lab+' 그림 찍는 중');var i1=icon('hourglass_top');if(i1)th.appendChild(i1);th.appendChild(mk('span',null,'찍는 중'));}
    else if(p.pic==='bad'){th=btn('mkth bad','다시 찍기','report_problem',function(){retake(p);});th.setAttribute('aria-label',lab+' 그림 못 찍음 — 다시 찍기');}
    else if(p.pic==='ok'&&p.url){
      th=mk('button','mkth');th.type='button';th.setAttribute('aria-label',lab+' 그림 크게 보기');th.title='크게 보기';
      var im=mk('img');im.src=p.url;im.alt='';th.appendChild(im);th.addEventListener('click',function(){openView(p);});
    }
    if(th){th.appendChild(mk('span','mkno',String(p.n)));row.appendChild(th);}
    var bd=mk('div','mkpb');
    bd.appendChild(mk('div','mkpm',lab+' · '+kindOf(p)+(p.zone?' · '+p.zone:'')+' · '+Math.round(r.w)+'×'+Math.round(r.h)));
    if(p.said)bd.appendChild(mk('div','mkps','「'+p.said+'」'));
    if(multi||p.note){
      if(!p.noteEl){
        var t=mk('textarea','mkpn');t.rows=1;t.maxLength=200;t.placeholder='이 자리 한 줄 — 안 적어도 된다';t.setAttribute('aria-label',lab+' 메모');
        t.value=p.note||'';
        t.addEventListener('input',function(){p.note=t.value;});
        t.addEventListener('keydown',function(e){
          if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();if(box)box.save.click();}
          else if(e.key==='Escape'){e.preventDefault();e.stopPropagation();escLayer();}
        });
        p.noteEl=t;
      }
      bd.appendChild(p.noteEl);
    }
    row.appendChild(bd);
    row.appendChild(ib('btn sm ghost mkx','delete_outline',lab+' 빼기','빼기',function(){removePlace(p);}));
    p.thumb=th;
  }
  /* 데스크톱 — 화면 네 모서리 가운데 지금 자리를 덜 가리는 곳, 기본 오른쪽 아래(판단 20). 폰 — 아래 시트(판단 41) */
  function dock(){
    if(!box||!M||!M.open||M.adding)return;
    if(phone()){reveal();return;}
    var p=M.cur,bw=box.offsetWidth,bh=box.offsetHeight,vw=window.innerWidth,vh=window.innerHeight,G=16,best=null;
    var c=p&&p.kind!=='whole'&&p.r?nowR(p):null,cur=c?{l:c.x,t:c.y,r:c.x+c.w,b:c.y+c.h}:null;
    function over(a,b){var w=Math.min(a.r,b.r)-Math.max(a.l,b.l),h=Math.min(a.b,b.b)-Math.max(a.t,b.t);return w>0&&h>0?w*h:0;}
    [['br',vw-bw-G,vh-bh-G],['bl',G,vh-bh-G],['tr',vw-bw-G,64],['tl',G,64]].forEach(function(k){
      var t=Math.max(8,k[2]),l=Math.max(8,k[1]),sc=cur?over({l:l,t:t,r:l+bw,b:t+bh},cur):0;
      if(!best||sc<best.sc)best={sc:sc,k:k[0],l:l,t:t};
    });
    box.style.left=best.l+'px';box.style.top=best.t+'px';box.setAttribute('data-corner',best.k);
  }
  /* 폰 시트 — 열려 있는 동안 문서 끝에 시트 높이만큼 빈자리를 두고, 지금 자리가 시트에 덮이면 시트 위로 올린다 */
  function reveal(){
    if(padB===null)padB=D.body.style.paddingBottom||'';
    var bh=box.offsetHeight;D.body.style.paddingBottom=bh+'px';
    var p=M.cur;if(!p||p.kind==='whole'||!p.r||M.fold||!window.scrollBy)return;
    var top=box.getBoundingClientRect().top,c=nowR(p),G=16;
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
  function removePlace(p){
    var i=M.places.indexOf(p);if(i<0)return;
    if(view)closeView(true);
    M.places.splice(i,1);if(M.cur===p)M.cur=M.places[M.places.length-1]||null;
    if(gone)drop(gone.p);
    gone={p:p,i:i};clearTimeout(T.gone);
    T.gone=setTimeout(function(){if(gone){drop(gone.p);gone=null;paintGone();}},K('undo',10000));
    paint();
    if(box&&box.more)box.more.focus();
  }
  function undoRemove(){
    if(!gone||!M)return;
    /* 뺀 뒤 새 자리를 채워 상한이면 되살리지 않는다 — 7곳이 되면 서버가 마크째 400 으로 거절한다. 되돌리기 줄은 남겨 다른 자리를 빼면 쓸 수 있게 한다 */
    if(M.places.length>=CFG.cap){tell('자리는 '+CFG.cap+'곳까지다');return;}
    var g=gone;gone=null;clearTimeout(T.gone);
    M.places.splice(Math.min(g.i,M.places.length),0,g.p);M.cur=g.p;
    paint();
    if(g.p.thumb)g.p.thumb.focus();else if(box)box.ta.focus();
  }
  function startAdd(){
    if(!M||M.places.length>=CFG.cap)return;
    M.adding=true;far.fold(false);far.unplace();
    paint();
    var f=bar&&bar.querySelector('.btn');if(f)f.focus();
  }
  function backToBox(){
    if(!M)return;
    M.adding=false;
    var p=M.cur;if(p&&p.far){far.place(p.sp.r);far.fold(true);}
    paint();
    if(box&&box.more)back(bar,box.more,box.ta);
  }
  /* 취소·Esc — 바로 닫고, 자리나 메모가 있었으면 띠에 10초 되돌리기(판단 24) */
  function discard(){
    if(!M)return;
    var had=M.places.length||(box&&box.ta.value.trim());
    if(box)M.memo=box.ta.value;
    var last=M.places.length?M.places[M.places.length-1]:null,m=M;
    if(gone){drop(gone.p);gone=null;}
    closeMark(false);
    if(had){
      dropped=m;clearTimeout(T.drop);
      T.drop=setTimeout(function(){endDrop();paintBar();},K('undo',10000));
    }else m.places.forEach(drop);
    paintBar();
    back(null,last&&last.el&&!last.far&&last.el.tabIndex>=0?last.el:null,snd||tog);
  }
  function undoDrop(){
    if(!dropped)return;
    M=dropped;dropped=null;clearTimeout(T.drop);
    openBox();
  }
  function endDrop(){if(dropped){dropped.places.forEach(drop);dropped=null;clearTimeout(T.drop);}}
  /* 마크를 닫는다 — sent 면 그림 주소도 놓는다(담았다·보냈다) */
  function closeMark(sent){
    if(view)closeView(true);
    if(sent&&M){M.places.forEach(drop);if(gone)drop(gone.p);gone=null;}
    M=null;far.fold(false);far.unplace();
    if(watch){watch.disconnect();watch=null;}
    if(box){box.remove();box=null;}
    unpad();unplace();
    if(drag)cancelDrag();
    paint();
  }
  /* 「다시 찍기」(판단 48) — 그 틀이 창 밖이면 먼저 창 가운데로 넘기고 지금 창을 새로 굽는다. 좌표와 손잡이 끝은 새 구운 창 기준 */
  function retake(p){
    rebase(p);
    if(p.kind!=='whole'&&p.r&&!p.fixed&&window.scrollTo){
      var c=nowR(p),vw=window.innerWidth,vh=window.innerHeight;
      if(c.x<0||c.y<0||c.x+c.w>vw||c.y+c.h>vh)window.scrollTo(Math.max(0,p.r.x+p.r.w/2-vw/2),Math.max(0,p.r.y+p.r.h/2-vh/2));
    }
    if(CFG.shot==='off'){p.pic='';paintRow(p);return;}
    bake(p);paint();
    if(p.row){var t=p.row.querySelector('.mkth');if(t)t.focus();}
  }

  /* ── 크게 보기(판단 14) — 사진 덮개. 좌표는 보내는 것과 같은 숫자 ── */
  function openView(p){
    if(!p.url)return;
    view={p:p,el:mk('div','markui mkview')};
    var v=view.el,r=vr(p),W=p.bk?p.bk.vw:M.vw,H=p.bk?p.bk.vh:M.vh;
    v.setAttribute('role','dialog');v.setAttribute('aria-modal','true');v.setAttribute('aria-label','자리 '+p.n+' 그림');
    var hd=mk('header'),tt=mk('div','mkvt');
    tt.appendChild(mk('b',null,'자리 '+p.n+' · '+kindOf(p)));
    tt.appendChild(mk('div','mkvs','좌표 '+Math.round(r.x)+','+Math.round(r.y)+' · '+Math.round(r.w)+'×'+Math.round(r.h)+' ('+W+'×'+H+' 창 기준)'));
    var x=ib('btn sm ghost mkvx','close','닫기','닫기',function(){closeView();});
    hd.appendChild(tt);hd.appendChild(x);
    var st=mk('div','mkvstage'),im=mk('img');im.src=p.url;im.alt='자리 '+p.n+' 그림';st.appendChild(im);
    var ft=mk('footer');ft.appendChild(btn('btn sm ghost','자리 빼기','delete_outline',function(){removePlace(p);}));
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
    T.say=setTimeout(function(){say=null;paintBar();},6000);
    paintBar();
  }
  function paintBar(){
    if(!bar)return;
    var show=on&&(!M||!M.open||M.adding)&&!view;
    bar.classList.toggle('mkaway',!show);
    clear(bar);toSend=null;
    var ph=phone(),hint,kids=[];
    function off(){return btn('btn ghost','끄기',null,function(){setMode(false);});}
    function whole(){return btn('btn ghost','화면 전체 고르기',null,function(){pick(null);});}
    if(M&&M.adding){
      hint=say?say.t:'자리 '+(M.seq+1)+' — '+(ph?'눌러서 고른다':'눌러서 고르거나 끌어서 그린다');
      kids=[whole(),btn('btn ghost','메모로 돌아가기',null,backToBox)];
    }else if(dropped&&!say){
      hint='마크를 버렸다 — 자리 '+dropped.places.length+'곳'+((dropped.memo||'').trim()?'과 메모':'');
      kids=[btn('btn','되돌리기',null,undoDrop),off()];
    }else{
      hint=say?say.t:ph?'고칠 자리를 누르세요':'눌러서 고르거나 끌어서 그린다';
      if(say&&say.link){var a=mk('a','btn ghost','묶음 열기');a.href=say.link;kids=[a,off()];}
      else kids=[whole(),null,off()];
    }
    /* 「화면 보내기」로 돌아가기(#20110 판단 42) — 마킹을 끄고 새로 찍는 것은 web/screensend.js 의 입구(`data-ss-open`)가 한다. 마크를 쓰는 동안은
       꺼 둔다 — `p`(wdScreenSend.press)가 이 단추를 보고 적던 메모를 안 잃는다. 자리 더하는 중에는 숨긴다(판단 54) */
    if(snd){
      toSend=btn('btn ghost','화면 보내기',null,null);toSend.setAttribute('data-ss-open','.topsend');toSend.disabled=!!(M&&M.open);
      if(kids[1]===null)kids[1]=toSend;else{toSend.style.display='none';kids.push(toSend);}
    }
    kids=kids.filter(function(k){return k;});
    bar.appendChild(mk('span','markhint',hint));
    kids.forEach(function(k){bar.appendChild(k);});
  }
  function paint(){paintFrames();paintBox();paintBar();}

  /* 머리 단추의 꼴 — 마킹 중에는 눌린 「화면 마킹」이고 누르면 꺼진다. 글은 이름뿐이다 — 글쇠 `m` 은 툴팁 끝 상자가 키 표에서 싣는다(web/tip.js, #20278) */
  function face(v){
    if(!snd)return;
    var t=v?'화면 마킹 끄기':sndTip,ic=snd.querySelector('.msr');
    snd.classList.toggle('on',v);
    if(v)snd.setAttribute('aria-pressed','true');else snd.removeAttribute('aria-pressed');
    snd.setAttribute('aria-label',v?'화면 마킹':'화면 보내기');
    snd.setAttribute('data-tip',t);snd.title=t;
    if(ic)ic.textContent=v?'ads_click':'screenshot_monitor';
  }
  function setMode(v){
    on=v;tog.setAttribute('aria-pressed',v?'true':'false');tog.classList.toggle('on',v);
    D.documentElement.classList.toggle('marking',v);face(v);
    far.set(v?{pick:function(el){pick(el);},esc:escLayer,busy:function(){return !canPick();}}:null);
    if(!v){
      if(M){M.places.forEach(drop);}
      endDrop();closeMark(false);say=null;
      if(bar){bar.remove();bar=null;toSend=null;}
      if(layer){layer.remove();layer=null;}
      return;
    }
    bar=mk('div','markui markbar');bar.setAttribute('role','status');
    D.body.appendChild(bar);
    paintBar();
  }

  /* 구석 알약 「마킹 N」 → 묶음 상세. 패널(iframe) 안에는 띄우지 않는다 — 바깥 화면과 겹친다. */
  function showPill(st){
    if(D.body.classList.contains('nochrome'))return;
    if(!st||!st.group||!st.n){if(pill){pill.remove();pill=null;}return;}
    if(!pill){pill=mk('a','markui markpill');D.body.appendChild(pill);}
    pill.href=WDB+'/inbox/'+st.group;
    pill.textContent='마킹 '+st.n;
    var t='인박스 화면 마킹 묶음 #'+st.group+' — 마크 '+st.n+'건';
    pill.setAttribute('aria-label',t+', 열기');pill.title=t;pill.setAttribute('data-tip',t);
  }

  /* 화면 보내기가 찍는 동안(길면 5초)은 켜지 않는다(#20110) — 다 찍으면 창이 마킹을 덮어, 그새 적던 메모를 잃는다 */
  tog.addEventListener('click',function(e){e.preventDefault();if(!on&&window.wdScreenSend&&wdScreenSend.shooting())return;if(keeper){keeper.toggle();return;}setMode(!on);});
  /* 화면 보내기 창이 쓰는 문(#20110) — where 는 마크에 싣는 것과 같은 주소(열린 패널이면 `#sel=`, 이슈 정보 면이면 `#info`)·제목, iid 는 산 세션이 붙은 이슈 */
  window.wdMark={
    on:function(){return keeper?keeper.on():on;},
    set:function(v){if(keeper){keeper.set(!!v);return;}if(!!v!==on)setMode(!!v);},
    where:function(){
      var pn=D.querySelector('[data-pane=detail] [data-panel]');
      return {path:markPath(pn&&!pn.closest('[hidden]')?panelOf(pn):null),title:screenTitle(),iid:liveIssue()};
    },
    live:liveIssue
  };
  D.addEventListener('mousemove',function(e){
    if(!canPick()||drag)return;
    far.unplace();
    var el=D.elementFromPoint(e.clientX,e.clientY);
    if(!el||ours(el)||el===D.body||el===D.documentElement){unplace();return;}
    place(el.getBoundingClientRect());
  },true);

  /* ── 누름과 끌기(판단 1·2·18) — 데스크톱은 8px(`K.slop`) 넘게 끌면 그린 넓이, 폰은 끌기가 없다(세로 긁기는 스크롤) ──
     찍는 동안 화면의 원래 동작(링크 이동·단추·<details> 열기)은 막는다 — 잡기 단계에서 가로챈다. */
  function down(e){
    if(!on)return;
    var t=e.target,hd=t&&t.closest&&t.closest('.mkh'),fr=!hd&&t&&t.closest&&t.closest('.mkfr.cur');
    if(e.type==='pointerdown'&&(hd||fr)&&M&&M.cur){
      var p=M.cur;grab={p:p,c:hd?hd.getAttribute('data-c'):'move',x0:e.clientX,y0:e.clientY,r0:{x:p.r.x,y:p.r.y,w:p.r.w,h:p.r.h}};
      try{(hd||fr).setPointerCapture(e.pointerId);}catch(x){}
      e.preventDefault();e.stopPropagation();return;
    }
    if(ours(t))return;
    e.preventDefault();e.stopPropagation();
    if(e.type==='pointerdown'&&canPick()&&!e.button&&e.pointerType!=='touch'&&!phone())
      drag={x0:e.clientX,y0:e.clientY,on:false,fixed:fixedOf(t),t:t,id:e.pointerId};
  }
  function cancelDrag(){drag=null;if(draw)draw.style.display='none';}
  /* 끌기·손잡이 취소 — 저장하지 않는다(tests/test_issue149.py 그물이 이름으로 잰다) */
  function cancel(){grab=null;cancelDrag();}
  D.addEventListener('pointerdown',down,true);
  D.addEventListener('mousedown',down,true);
  D.addEventListener('pointermove',function(e){
    if(grab){moveBy(grab.p,grab.c,grab.r0,e.clientX-grab.x0,e.clientY-grab.y0);return;}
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
    if(grab){var g=grab;grab=null;recut(g.p);return;}
    if(!drag)return;
    var d=drag,dx=e.clientX-d.x0,dy=e.clientY-d.y0,mn=K('mkMin',8);
    cancelDrag();
    if(!d.on)return;               /* 누름 — 뒤따르는 click 이 고른다 */
    eat=true;setTimeout(function(){eat=false;},0);
    pickArea({x:Math.min(e.clientX,d.x0),y:Math.min(e.clientY,d.y0),w:Math.max(mn,Math.abs(dx)),h:Math.max(mn,Math.abs(dy))},d.fixed);
  },true);
  D.addEventListener('pointercancel',cancel,true);
  D.addEventListener('click',function(e){
    if(!on||ours(e.target))return;
    e.preventDefault();e.stopPropagation();
    if(eat){eat=false;return;}     /* 끌기로 끝난 뒤 오는 click 은 먹는다 */
    if(!canPick())return;
    /* 키보드가 낸 click(Tab 으로 초점을 옮겨 Enter)은 좌표가 0,0 이다 — 그때는 초점 둔 요소를 고른다(설계 8절) */
    var el=e.detail===0?e.target:(D.elementFromPoint(e.clientX,e.clientY)||e.target);
    if(ours(el))return;
    pick(el===D.body||el===D.documentElement?null:el);
  },true);
  onWin('scroll',function(){if(M){placeFrames();if(M.open)paintHandles();}},true);   /* 안쪽 판의 스크롤도 잡는다(capture) */
  onWin('resize',function(){if(M&&M.open){dock();paintHandles();}});

  /* ── Esc 는 층마다 하나(설계 8절) — 크게 보기 → 끄는 중인 넓이 → 자리 더하기 → 메모 칸 → 마킹. 닫은 층을 연 자리로 초점을 돌린다 ── */
  function back(lay,opener,fallback){
    if(window._kb0&&window._kb0.giveBack){window._kb0.giveBack(lay,opener,fallback);return;}
    var t=opener&&opener.isConnected!==false?opener:fallback;
    if(t&&t.focus)t.focus();
  }
  function escLayer(){
    if(view){closeView();return;}
    if(drag){cancelDrag();return;}
    if(M&&M.adding){backToBox();return;}
    if(M&&M.open){discard();return;}
    /* 마킹 끄기 — 초점이 띠 안에 있었을 때만 머리 단추로 돌린다(띠는 초점을 가두는 층이 아니다) */
    var a=D.activeElement,inBar=!!(bar&&a&&bar.contains&&bar.contains(a));
    setMode(false);
    if(inBar)back(null,snd,tog);
  }
  D.addEventListener('keydown',function(e){
    if(!on||e.key!=='Escape')return;
    if(window._kb0){if(!window._kb0.takeEsc(e))return;}
    else{if(e.defaultPrevented)return;e.preventDefault();}
    escLayer();
  });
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
    e.preventDefault();if(keeper)keeper.toggle();else setMode(!on);
  });

  /* 패널(nochrome)도 묻는다 — 담당자에게 가는 갈래인지 알아야 한다. 지금 갈래의 패널은 종전대로 알약을 안 띄운다(showPill).
     마킹 자리의 그림(`shot`, 설정 mark.shot)과 자리 상한(`cap`)도 여기서 읽는다(이슈 #20485 판 2) */
  function load(){
    fetch(WDB+'/inbox/mark',{credentials:'same-origin',headers:{'Accept':'application/json'}})
      .then(function(r){return r.ok?r.json():null;}).then(function(j){
        if(j&&j.to==='keeper'&&window.wdMarkKeeper){
          if(on)setMode(false);
          keeper=wdMarkKeeper.start({tog:tog,token:tog.dataset.token||'',face:face,ours:ours,panelOf:panelOf,spotOf:spotOf,far:far,liveIssue:liveIssue,float:tog.classList.contains('markfloat'),
            nochrome:D.body.classList.contains('nochrome'),send:!!(snd&&window.wdScreenSend),batch:j.batch});
          return;
        }
        if(j&&/^(crop|ring|off)$/.test(j.shot||''))CFG.shot=j.shot;
        if(j&&j.cap>0)CFG.cap=j.cap;
        if(D.body.classList.contains('nochrome'))return;
        mate=!!(j&&j.keeper);showPill(j);
      }).catch(function(){});
  }
  if(D.readyState==='complete')load();else onWin('load',load);
})();
