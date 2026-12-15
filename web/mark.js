(function(){
  var WDB=window.WD_BASE||'';
  /* 앱 경로(접두 뗀) — 라우트 판정과 서버가 다시 접두를 붙이는 값(저장된 화면 주소)에 쓴다 */
  function ap(p){return WDB&&p.indexOf(WDB+'/')===0?p.slice(WDB.length):p;}
  /* 화면 마킹(이슈 #1120, #1113 설계 §9.5) — 토글(.topmark)을 켜면 고칠 자리를 콕 찍어
     메모와 함께 인박스 「화면 마킹」 묶음에 담는다. 마크 모양은 EdgeSquare tools/mark/core/overlay.js
     를 따랐다(요소 강조 → 클릭 → 메모 상자, 요소 없이 화면 전체 마크). 코드는 옮기지 않았다(D6 A).
     담는 칸은 화면 주소·화면 제목·CSS 선택자·요소 글 발췌 80자·뷰포트 폭·높이·요소 좌표·메모다.
     캡처는 찍지 않는다(D7 ①) — 발사된 세션이 선택자로 `capture shot` 을 다시 찍는다.
     사람 입력은 서버가 ui.esc 로 그린다. 여기서는 innerHTML 에 사람 글을 넣지 않는다(textContent 만).
     산 세션이 붙은 이슈 화면이면 상자에 「#<번호> 세션에 보내기」가 더 선다(이슈 #1181, 번호는 #1232) — 같은 마크를
     `POST /issues/<id>/sessionchat/mark` 로 보내면 서버가 그 자리를 `capture shot` 으로 찍어 PNG 를 붙인
     대화 글 하나로 그 세션에 보낸다. 그 갈래만은 서버가 캡처를 찍는다.
     크롬 화면의 토글은 감춰 두었다(이슈 #20110) — 머리에는 「화면 보내기」 단추(.topsend) 하나가 서고, 마킹은 그 창에서 고르거나 `m` 으로
     켠다. 마킹 중에는 그 단추가 이 토글 노릇을 하고(`face`), 띠에 「화면 보내기」가 서서 돌아간다. 창(web/screensend.js)은 `window.wdMark`
     로 켜고 끄고, 지금 화면의 주소·제목·이슈를 읽는다. */
  /* 별도 창(#1132)에선 우리가 붙인 `.topmark.markfloat` 를 먼저 집는다 — 리포트 본문이 `<html>`·head 요소에
     topmark 클래스를 달아도 그것을 토글로 잡지 않게. 셸 화면엔 markfloat 가 없어 종전대로 `.topmark`. */
  var tog=document.querySelector('.topmark.markfloat')||document.querySelector('.topmark');
  if(!tog)return;
  var snd=tog.classList.contains('markfloat')?null:document.querySelector('.topsend'),sndTip=snd?snd.getAttribute('data-tip')||'':'',toSend=null;
  var on=false,locked=false,hl=null,bar=null,box=null,pill=null,watch=null,mate=false;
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
    if(p&&p!==document.documentElement)s+=':nth-child('+(Array.prototype.indexOf.call(p.children,el)+1)+')';
    return {s:s,stop:false};
  }
  /* scope 를 주면(흐름 화면 상세 패널 안의 자리, 이슈 #1181 리뷰) 그 패널 뿌리에서 멈추고 선택자 앞에
     `[data-pane=detail] [data-panel="<번호>"]` 를 붙인다 — 새로 연 화면에 다른 이슈의 패널이 열려 있어도 그 패널의
     같은 꼴 요소가 잡히지 않는다(안 잡히면 캡처가 뷰포트로 물러선다). */
  function cssPath(el,scope){
    var parts=[],cur=el,sel='',pre=scope?'[data-pane=detail] [data-panel="'+scope.getAttribute('data-panel')+'"] ':'';
    while(cur&&cur.nodeType===1&&cur!==document.body&&cur!==document.documentElement&&cur!==scope&&parts.length<8){
      var g=seg(cur);parts.unshift(g.s);sel=pre+parts.join(' > ');
      if(g.stop)break;
      if(parts.length>=5){try{if(document.querySelector(sel)===el)break;}catch(e){}}
      cur=cur.parentElement;
    }
    /* 패널 뿌리 자체(자식 사이 틈)를 눌렀으면 루프가 안 돈다 — 그 패널의 범위 선택자만 준다 */
    return sel||pre.trim();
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
  /* 안내 띠 글을 잠깐 바꾼다 — 세션에 보낸 결과(상자는 이미 닫혔다) */
  function hint(t){
    var h=bar&&bar.querySelector('.markhint');if(!h)return;
    h.textContent=t;clearTimeout(hint.t);
    hint.t=setTimeout(function(){if(h)h.textContent='고칠 자리를 누르세요';},6000);
  }

  function place(r){
    if(!hl){hl=mk('div','markui markhl');document.body.appendChild(hl);}
    hl.style.left=r.left+'px';hl.style.top=r.top+'px';hl.style.width=r.width+'px';hl.style.height=r.height+'px';
    hl.style.display='block';
  }
  function unplace(){if(hl)hl.style.display='none';}

  function closeBox(){if(watch){watch.disconnect();watch=null;}if(box){box.remove();box=null;}if(toSend)toSend.disabled=false;locked=false;unplace();}
  /* 머리 단추의 꼴 — 마킹 중에는 눌린 「화면 마킹」이고 누르면 꺼진다 */
  function face(v){
    if(!snd)return;
    var t=v?'화면 마킹 끄기'+(/\(m\)/.test(sndTip)?' (m)':''):sndTip,ic=snd.querySelector('.msr');
    snd.classList.toggle('on',v);
    if(v)snd.setAttribute('aria-pressed','true');else snd.removeAttribute('aria-pressed');
    snd.setAttribute('aria-label',v?'화면 마킹':'화면 보내기');
    snd.setAttribute('data-tip',t);snd.title=t;
    if(ic)ic.textContent=v?'ads_click':'screenshot_monitor';
  }
  function setMode(v){
    on=v;tog.setAttribute('aria-pressed',v?'true':'false');tog.classList.toggle('on',v);
    document.documentElement.classList.toggle('marking',v);face(v);
    if(!v){closeBox();if(bar){bar.remove();bar=null;toSend=null;}return;}
    bar=mk('div','markui markbar');bar.setAttribute('role','status');
    bar.appendChild(mk('span','markhint','고칠 자리를 누르세요'));
    var whole=mk('button','btn ghost','화면 전체');whole.type='button';
    whole.addEventListener('click',function(){openBox(null);});
    var off=mk('button','btn ghost','끄기');off.type='button';
    off.addEventListener('click',function(){setMode(false);});
    bar.appendChild(whole);
    /* 「화면 보내기」로 돌아가기(#20110 판단 42) — 마킹을 끄고 새로 찍는 것은 web/screensend.js 의 입구(`data-ss-open`)가 한다 */
    if(snd){
      toSend=mk('button','btn ghost','화면 보내기');toSend.type='button';toSend.setAttribute('data-ss-open','.topsend');
      bar.appendChild(toSend);
    }
    bar.appendChild(off);
    document.body.appendChild(bar);
  }

  /* 메모 상자. el 이 null 이면 화면 전체 마크다. 저장 뒤에도 마킹 모드는 켜 둔다 — 「콕콕 찍어서
     모아뒀다가」라 연달아 찍는 것이 기본 동작이다. */
  function openBox(el){
    closeBox();locked=true;if(toSend)toSend.disabled=true;
    var r=el?el.getBoundingClientRect():null;
    if(r)place(r);
    box=mk('div','markui markbox');box.setAttribute('role','dialog');box.setAttribute('aria-label','마크 메모');
    /* 패널 안 자리인지는 연 순간에 정한다 — 30초 갱신이 패널을 갈아 끼우면 el 이 떨어져 나가 보낼 때는 못 찾는다 */
    var scope=panelOf(el);
    var where=mk('div','markwhere',el?(excerpt(el)||cssPath(el)):'화면 전체');
    var ta=mk('textarea');ta.rows=3;ta.placeholder='무엇이 불편한가 — 첫 줄이 제목이 된다';
    var err=mk('div','markerr');
    /* 단추 꼴(docs/console-screens.md) — 채운 단추는 주 동작 「담기」 하나, 나머지는 ghost. 상자 안 동작이라 sm. */
    var row=mk('div','btns');
    var save=mk('button','btn sm','담기');save.type='button';
    /* 세션 갈래의 대상은 상자를 연 순간이 아니라 지금 화면의 이슈다(이슈 #1232) — 상자가 열린 뒤에도 패널은 바뀔 수 있다
       (flow.js 의 키보드 포커스 고르기. 올려 놓기로는 고르지 않는다, 이슈 #20090). 그래서 단추는 늘 만들어 두고, 패널이 바뀔 때마다
       글(대상 번호)과 보임을 다시 맞추고, 누를 때 한 번 더 읽는다. 패널 안 자리는 그 패널의 이슈만 대상이 된다 —
       다른 이슈 패널로 바뀌었으면 그 마크를 남의 세션에 보내지 않는다. */
    var toS=mk('button','btn sm ghost','');toS.type='button';
    var busyS=false;
    function target(){
      var i=liveIssue();
      return scope&&scope.getAttribute('data-panel')!==i?'':i;
    }
    function aim(){
      if(busyS)return;
      var i=target();
      /* .btn 의 display 가 [hidden] 을 덮는다 — 스타일로도 숨긴다 */
      toS.hidden=!i;toS.style.display=i?'':'none';
      if(!i)return;
      toS.textContent='#'+i+' 세션에 보내기';
      toS.title='#'+i+' 의 산 세션에 메모와 이 자리 캡처를 보낸다 — 인박스에는 안 담는다';
    }
    aim();
    var cancel=mk('button','btn sm ghost','취소');cancel.type='button';
    row.appendChild(save);row.appendChild(toS);row.appendChild(cancel);
    /* 팀원 콘솔에만(#20110 판단 52) — 마크는 팀 이슈가 되지 않는다. 담당자에게 간 줄 알고 기다리지 않게 */
    var note=mate?mk('p','marknote','담은 마크는 내 인박스에만 남는다. 담당자에게는 「화면 보내기」로 보낸다.'):null;
    box.appendChild(where);box.appendChild(ta);if(note)box.appendChild(note);box.appendChild(err);box.appendChild(row);
    document.body.appendChild(box);
    if(r){
      /* 찍은 자리를 가리지 않게 — 아래에 들어가면 아래, 아니면 위, 둘 다 안 되면 화면 아래 끝. */
      box.style.transform='none';
      var bh=box.offsetHeight,vh=window.innerHeight,top;
      if(r.bottom+8+bh+8<=vh)top=r.bottom+8;
      else if(r.top-8-bh>=8)top=r.top-8-bh;
      else top=vh-bh-8;
      box.style.top=Math.max(8,top)+'px';
      box.style.left=Math.max(8,Math.min(r.left,window.innerWidth-box.offsetWidth-8))+'px';
    }
    var MO=window.MutationObserver;
    var pn=document.querySelector('[data-pane=detail]');
    if(MO&&pn){
      watch=new MO(aim);
      watch.observe(pn,{subtree:true,childList:true,attributes:true,attributeFilter:['hidden','data-live','data-iid','data-panel']});
    }
    cancel.addEventListener('click',closeBox);
    ta.addEventListener('input',function(){err.textContent='';});
    ta.addEventListener('keydown',function(e){
      if(e.key==='Escape'){e.preventDefault();e.stopPropagation();closeBox();}
      else if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();save.click();}
    });
    function mark(){
      var memo=ta.value.trim();
      if(!memo){err.textContent='메모를 한 줄 적어라';ta.focus();return null;}
      var m={path:markPath(scope),title:screenTitle(),
             vw:window.innerWidth,vh:window.innerHeight,memo:memo,selector:'',excerpt:''};
      if(el){
        var b=el.getBoundingClientRect();
        m.selector=cssPath(el,scope);m.excerpt=excerpt(el);
        m.rect={x:Math.round(b.left),y:Math.round(b.top),w:Math.round(b.width),h:Math.round(b.height)};
      }
      return m;
    }
    /* 두 갈래가 같은 폼(token·payload)·같은 응답 꼴({error} 또는 결과)을 쓴다. 도는 동안 두 단추를 다 막고, 누른
       단추 글을 busy 로 바꿔 둔다(.markerr 는 빨강이라 진행 글을 거기 쓰지 않는다). */
    function post(url,m,btn,busy,fail,done){
      var label=btn.textContent;
      save.disabled=true;toS.disabled=true;err.textContent='';if(busy)btn.textContent=busy;
      var body='token='+encodeURIComponent(tog.dataset.token||'')+'&payload='+encodeURIComponent(JSON.stringify(m));
      function again(t){save.disabled=false;toS.disabled=false;btn.textContent=label;busyS=false;aim();err.textContent=t;}
      fetch(url,{method:'POST',credentials:'same-origin',
        headers:{'Content-Type':'application/x-www-form-urlencoded','Accept':'application/json'},body:body})
        .then(function(res){return res.json().then(function(j){return {ok:res.ok,j:j};});})
        .then(function(x){
          if(!x.ok){again((x.j&&x.j.error)||fail);return;}
          closeBox();done(x.j);
        })
        .catch(function(){again(fail+' — 연결을 확인해라');});
    }
    save.addEventListener('click',function(){
      var m=mark();if(!m)return;
      post(WDB+'/inbox/mark',m,save,'',"담지 못했다",function(j){
        showPill(j);
        if(pill){pill.classList.add('bump');setTimeout(function(){if(pill)pill.classList.remove('bump');},600);}
      });
    });
    toS.addEventListener('click',function(){
      var m=mark();if(!m)return;
      aim();
      var siid=target();
      if(!siid){err.textContent='이 화면 이슈에 산 세션이 없어 보내지 못했다 — 「담기」로 인박스에 담아라';return;}
      busyS=true;
      post(WDB+'/issues/'+siid+'/sessionchat/mark',m,toS,'찍어서 보내는 중…','세션에 보내지 못했다',
        function(j){hint((j&&j.note)||'세션에 보냈다');});
    });
    ta.focus();
  }

  /* 구석 알약 「마킹 N」 → 묶음 상세. 패널(iframe) 안에는 띄우지 않는다 — 바깥 화면과 겹친다. */
  function showPill(st){
    if(document.body.classList.contains('nochrome'))return;
    if(!st||!st.group||!st.n){if(pill){pill.remove();pill=null;}return;}
    if(!pill){pill=mk('a','markui markpill');document.body.appendChild(pill);}
    pill.href=WDB+'/inbox/'+st.group;
    pill.textContent='마킹 '+st.n;
    pill.setAttribute('aria-label','화면 마킹 '+st.n+'건 — 묶음 열기');
  }

  /* 화면 보내기가 찍는 동안(길면 5초)은 켜지 않는다(#20110) — 다 찍으면 창이 마킹을 덮어, 그새 적던 메모를 잃는다 */
  tog.addEventListener('click',function(e){e.preventDefault();if(!on&&window.wdScreenSend&&wdScreenSend.shooting())return;if(keeper){keeper.toggle();return;}setMode(!on);});
  /* 화면 보내기 창이 쓰는 문(#20110) — where 는 마크에 싣는 것과 같은 주소(열린 패널이면 `#sel=`, 이슈 정보 면이면 `#info`)·제목, iid 는 산 세션이 붙은 이슈 */
  window.wdMark={
    on:function(){return keeper?keeper.on():on;},
    set:function(v){if(keeper){keeper.set(!!v);return;}if(!!v!==on)setMode(!!v);},
    where:function(){
      var pn=document.querySelector('[data-pane=detail] [data-panel]');
      return {path:markPath(pn&&!pn.closest('[hidden]')?panelOf(pn):null),title:screenTitle(),iid:liveIssue()};
    },
    live:liveIssue
  };
  document.addEventListener('mousemove',function(e){
    if(!on||locked)return;
    var el=document.elementFromPoint(e.clientX,e.clientY);
    if(!el||ours(el)||el===document.body||el===document.documentElement){unplace();return;}
    place(el.getBoundingClientRect());
  },true);
  /* 찍는 동안 화면의 원래 동작(링크 이동·단추·<details> 열기)은 막는다 — 캡처 단계에서 가로챈다. */
  function block(e){
    if(!on||ours(e.target))return;
    e.preventDefault();e.stopPropagation();
  }
  document.addEventListener('pointerdown',block,true);
  document.addEventListener('mousedown',block,true);
  document.addEventListener('click',function(e){
    if(!on||ours(e.target))return;
    e.preventDefault();e.stopPropagation();
    if(locked)return;
    var el=document.elementFromPoint(e.clientX,e.clientY)||e.target;
    if(ours(el))return;
    openBox(el===document.body||el===document.documentElement?null:el);
  },true);
  document.addEventListener('keydown',function(e){
    if(!on||e.key!=='Escape'||e.defaultPrevented)return;
    e.preventDefault();
    if(box)closeBox();else setMode(false);
  });
  /* 단축키 m(#1132) — 콘솔 화면은 keys.js 가 쥔다. 리포트 열람·문서 창처럼 keys.js 가 없는 별도 창은
     토글에 data-mkey 가 붙어 오고(단축키 켬일 때만) 여기서 받는다. 입력칸·조합키·한글 조합 중·눌러 둔 반복은
     건너뛴다. 글자는 keys.js ch() 와 같은 규칙 — ASCII 한 글자면 그 값, 아니면 e.code(한글 자판의 ㅡ). */
  document.addEventListener('keydown',function(e){
    if(!tog.dataset.mkey||e.defaultPrevented||e.isComposing||e.repeat)return;
    if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;
    var t=e.target;
    if(t&&(t.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName||'')))return;
    var k=e.key||'',c=(k.length===1&&k.charCodeAt(0)>=32&&k.charCodeAt(0)<127)?k.toLowerCase():(e.code==='KeyM'?'m':'');
    if(c!=='m')return;
    e.preventDefault();if(keeper)keeper.toggle();else setMode(!on);
  });

  /* 패널(nochrome)도 묻는다 — 담당자에게 가는 갈래인지 알아야 한다. 지금 갈래의 패널은 종전대로 알약을 안 띄운다(showPill) */
  function load(){
    fetch(WDB+'/inbox/mark',{credentials:'same-origin',headers:{'Accept':'application/json'}})
      .then(function(r){return r.ok?r.json():null;}).then(function(j){
        if(j&&j.to==='keeper'&&window.wdMarkKeeper){
          if(on)setMode(false);
          keeper=wdMarkKeeper.start({tog:tog,token:tog.dataset.token||'',face:face,ours:ours,cssPath:cssPath,panelOf:panelOf,markPath:markPath,
            screenTitle:screenTitle,liveIssue:liveIssue,float:tog.classList.contains('markfloat'),
            nochrome:document.body.classList.contains('nochrome'),send:!!(snd&&window.wdScreenSend),batch:j.batch});
          return;
        }
        if(document.body.classList.contains('nochrome'))return;
        mate=!!(j&&j.keeper);showPill(j);
      }).catch(function(){});
  }
  if(document.readyState==='complete')load();else window.addEventListener('load',load);
})();
