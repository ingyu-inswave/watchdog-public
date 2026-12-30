
(function(){
  if(window._codetree)return;window._codetree=1;
  /* 트리 필터(#717 눈 게이트 2·3) — 입력이 오면 서버에 `tree?frag=1&q=` 를 물어
     스냅샷 **전체**(닫힌 폴더 안까지)의 이름 일치를 트리로 받아 `.railbody` 를 통째로
     갈아 끼운다. 비우면 처음 몸통(펼침 상태 그대로)으로 되돌린다. 120ms 디바운스 +
     순번 대조(늦게 온 옛 응답은 버린다). 서버가 죽으면 아래 `filt()` — 펼쳐진 DOM 만
     이름으로 거르는 종전 방식 — 으로 떨어진다. 찾기 모드에선 `sync()` 를 안 한다:
     결과의 펼친 폴더가 주소 `x=` 에 실리면 안 된다. */
  var finding=0,saved=null,seq=0,tmr=null;
  function leaf(s){s=s||'';var i=s.lastIndexOf('/');return (i<0?s:s.slice(i+1)).toLowerCase();}
  /* 폴백 거름의 패턴 — 서버 `_name_matcher` 와 같은 규칙(`*`=아무 글자, `|`=또는). */
  function rx(q){
    var alts=q.split('|').map(function(a){return a.trim();}).filter(Boolean);
    if(!alts.length)return null;
    var esc=function(t){return t.replace(/[.+?^${}()[\]\\]/g,'\\$&');};
    return new RegExp(alts.map(function(a){return a.split('*').map(esc).join('.*');}).join('|'),'i');
  }
  function filt(){
    var inp=document.querySelector('.coderail .treefind');if(!inp)return;
    var rail=inp.closest('.coderail'),q=rx(inp.value.trim());
    var files=rail.querySelectorAll('.tfile'),nodes=rail.querySelectorAll('.tnode');
    if(!q){
      files.forEach(function(f){f.classList.remove('tf-off');});
      nodes.forEach(function(n){n.classList.remove('tf-off');});
      return;
    }
    files.forEach(function(f){
      f.classList.toggle('tf-off',!q.test(leaf(f.getAttribute('title'))));
    });
    Array.prototype.slice.call(nodes).reverse().forEach(function(n){
      var a=n.firstElementChild;
      var own=!!a&&q.test(leaf(a.getAttribute('data-dir')));
      var kid=!!n.querySelector('.tfile:not(.tf-off),.tnode:not(.tf-off)');
      n.classList.toggle('tf-off',!(own||kid));
    });
  }
  function find(){
    var inp=document.querySelector('.coderail .treefind');if(!inp)return;
    var rail=inp.closest('.coderail'),body=rail.querySelector('.railbody');
    var head=rail.querySelector('.railhead a');if(!body||!head)return;
    var q=inp.value.trim(),my=++seq;
    if(!q){
      if(saved!==null){body.innerHTML=saved;saved=null;}
      finding=0;filt();sync();return;
    }
    if(saved===null)saved=body.innerHTML;
    finding=1;
    var u=new URL(head.getAttribute('href'),location.href);
    u.searchParams.set('frag','1');u.searchParams.set('q',q);
    fetch(u.toString()).then(function(r){
      if(!r.ok)throw new Error(r.status);
      return r.text();
    }).then(function(h){
      if(my!==seq)return;
      body.innerHTML=h;
    }).catch(function(){
      if(my!==seq)return;
      body.innerHTML=saved;filt();
    });
  }
  document.addEventListener('input',function(e){
    if(!(e.target&&e.target.classList&&e.target.classList.contains('treefind')))return;
    if(tmr)clearTimeout(tmr);
    tmr=setTimeout(find,120);
  });
  /* 칸에 처음 값이 있으면(트리 화면 `?q=` — 랜딩 파일 찾기의 「트리에서 N개 모두 보기」, 이슈 #1374 C33) 로드 때
     한 번 곧바로 거른다(120ms 를 기다리지 않는다). 뒤로 가기로 브라우저가 되살린 값도 같다. */
  (function(){var i0=document.querySelector('.coderail .treefind');if(i0&&i0.value.trim())find();})();
  /* 필터 칸에서 키보드로 고른다(#717 눈 게이트 2차 — "방향키로 이동하고 엔터로 선택").
     ↓/↑ 는 보이는 행(.tdir/.tfile) 사이를 오가며 .tcur 로 표시하고 화면 안에 붙든다 —
     포커스는 칸에 남아 계속 칠 수 있다. Enter 는 표시된 행(없으면 첫 행)을 연다: 파일은
     이동, 폴더는 클릭(제자리 펼침·접힘). 결과가 갈아 끼워지면 표시는 함께 사라진다. */
  function rowsOf(inp){
    var rail=inp.closest('.coderail');if(!rail)return [];
    return Array.prototype.filter.call(rail.querySelectorAll('.railbody .tdir,.railbody .tfile'),
      function(el){return el.offsetParent!==null;});
  }
  document.addEventListener('keydown',function(e){
    var inp=e.target;
    if(!(inp&&inp.classList&&inp.classList.contains('treefind')))return;
    if(e.altKey||e.ctrlKey||e.metaKey||e.isComposing)return;
    var k=e.key;
    if(k!=='ArrowDown'&&k!=='ArrowUp'&&k!=='Enter')return;
    var rows=rowsOf(inp);if(!rows.length)return;
    var i=rows.findIndex(function(r){return r.classList.contains('tcur');});
    if(k==='Enter'){
      e.preventDefault();
      var cur=rows[i<0?0:i];
      if(cur.classList.contains('tfile'))location.href=cur.href;else cur.click();
      return;
    }
    e.preventDefault();
    var n=k==='ArrowDown'?(i<0?0:Math.min(i+1,rows.length-1)):(i<0?rows.length-1:Math.max(i-1,0));
    rows.forEach(function(r){r.classList.remove('tcur');});
    rows[n].classList.add('tcur');
    if(rows[n].scrollIntoView)rows[n].scrollIntoView({block:'nearest'});
  });
  /* 트리 칸 폭 손잡이(#717 3차) — pointer capture 로 띠 밖에서도 끌린다. */
  var grip=document.querySelector('.railgrip'),railEl=document.querySelector('.coderail'),drag=false;
  if(grip&&railEl){
    var treeW=function(w){                               /* 키로 옮긴 폭 — 끌 때와 같은 상한·하한, 같은 자리에 남긴다(이슈 #20799) */
      w=Math.max(160,Math.min(640,w));
      document.documentElement.style.setProperty('--tree',w+'px');
      grip.setAttribute('aria-valuenow',String(w));
      try{localStorage.setItem('wd.treew',String(w));}catch(err){}
    };
    var treeReset=function(){
      document.documentElement.style.removeProperty('--tree');grip.removeAttribute('aria-valuenow');
      try{localStorage.removeItem('wd.treew');}catch(err){}
    };
    /* 조수 창 손잡이(web/secwin.js `keyStep`)와 같은 꼴 — 화살표 16px, Home·End 끝까지, Enter 기본 폭 */
    grip.addEventListener('keydown',function(e){
      if(e.altKey||e.ctrlKey||e.metaKey||e.isComposing)return;
      var k=e.key,w=Math.round(railEl.getBoundingClientRect().width);
      if(k==='ArrowLeft')treeW(w-16);else if(k==='ArrowRight')treeW(w+16);
      else if(k==='Home')treeW(160);else if(k==='End')treeW(640);
      else if(k==='Enter')treeReset();else return;
      e.preventDefault();e.stopPropagation();
    });
    grip.addEventListener('pointerdown',function(e){
      drag=true;grip.classList.add('on');grip.setPointerCapture(e.pointerId);e.preventDefault();
    });
    grip.addEventListener('pointermove',function(e){
      if(!drag)return;
      var w=Math.max(160,Math.min(640,Math.round(e.clientX-railEl.getBoundingClientRect().left)));
      document.documentElement.style.setProperty('--tree',w+'px');
    });
    grip.addEventListener('pointerup',function(){
      if(!drag)return;drag=false;grip.classList.remove('on');
      var w=parseInt(document.documentElement.style.getPropertyValue('--tree'));
      try{if(w>0)localStorage.setItem('wd.treew',String(w));}catch(err){}
    });
    grip.addEventListener('dblclick',treeReset);
  }
  /* 켜진 행을 레일 안에 세운다(#760 G4-1 · G5-16 · F3-g) — 레일의 파일 링크는 페이지를
     통째로 옮겨 새 레일이 늘 scrollTop 0 에서 선다. 조상 폴더는 서버가 펼쳐 두지만
     (`codeview._open_dirs`) 켜진 행이 수십 행 아래라 첫 화면에 없었다. 로드 때 한 번,
     **레일 상자만** 굴린다 — scrollIntoView 는 창까지 굴린다. 이미 보이면(붙박이 머리
     아래 ~ 레일 바닥) 안 굴리고, 사람이 먼저 굴렸으면(scrollTop≠0) 손대지 않는다.
     파일이 아닌 화면(트리)은 주소와 같은 폴더 행을 세운다. 레일이 안 서는 폭(<1180,
     display:none)은 clientHeight 0 이라 아무것도 안 한다. */
  function reveal(){
    var rail=document.querySelector('.coderail');
    if(!rail||!rail.clientHeight||rail.scrollTop)return;
    var el=rail.querySelector('.tfile.on');
    if(!el)el=Array.prototype.find.call(rail.querySelectorAll('.railbody .tdir[href]'),
      function(a){return a.pathname===location.pathname;});
    if(!el||!el.offsetParent)return;
    var box=rail.getBoundingClientRect(),r=el.getBoundingClientRect();
    var head=rail.querySelector('.railtop'),top=head?head.getBoundingClientRect().bottom:box.top;
    if(r.top>=top&&r.bottom<=box.bottom)return;
    rail.scrollTop=Math.max(0,r.top-box.top-(rail.clientHeight-r.height)/2);
  }
  reveal();
  function sync(){
    if(finding)return;
    try{
      var u=new URL(location.href);
      u.searchParams.delete('x');
      document.querySelectorAll('.coderail .tdir.on[data-dir]').forEach(function(a){
        u.searchParams.append('x',a.getAttribute('data-dir'));
      });
      history.replaceState(null,'',u.pathname+u.search+u.hash);
    }catch(err){}
  }
  document.addEventListener('click',function(e){
    var a=e.target.closest&&e.target.closest('.coderail .tdir[data-tree]');
    if(!a)return;
    var node=a.closest('.tnode');if(!node)return;
    e.preventDefault();
    var open=a.nextElementSibling;
    if(open&&open.classList.contains('tree-frag')){
      open.remove();a.classList.remove('on');sync();return;
    }
    fetch(a.getAttribute('data-tree')).then(function(r){
      if(!r.ok)throw new Error(r.status);
      return r.text();
    }).then(function(h){
      var t=document.createElement('template');t.innerHTML=h;
      var frag=t.content.firstElementChild;
      if(!frag)throw new Error('empty');
      a.after(frag);a.classList.add('on');sync();
      /* 폴백(로컬 거름) 모드에서만 — 찾기 모드의 결과 트리에서 접힌 폴더 히트를 누르면
         서버가 낸 자식은 이름이 안 맞아도 **다 보여야** 한다(리포트 594 의 약속). */
      if(!finding)filt();
    }).catch(function(){location.href=a.getAttribute('href');});
  });
})();
