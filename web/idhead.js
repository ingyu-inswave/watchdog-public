/* 이슈 상세 머리의 동작(이슈 #2309 판 1) — 설정 시트, 더 보기(⋯), 본문 「모두 보기」. `issues.render_issue_detail` 이 그 화면에만 싣는다.
   스크립트가 없으면 설정은 `#iset`(CSS `:target`), ⋯ 는 `details`, 저장은 줄마다의 폼 그대로다. 설정 줄을 눌러 값을 고르고 저장하는 것은
   web/idvals.js 다 — 시트 안에서는 한 걸음 들어간 판이고, 여기서는 시트가 닫힐 때 그 판을 걷게 부르고 못 바꾼 까닭이 설 자리를 맨 위에 둔다.
   - 폰은 살아 있는 노드(`#iset`·`.id-mpanel`)를 셸 시트(web/sheet.js `esqSheet`)에 옮겨 담고 닫히면 제자리로 돌린다. 끌어 닫기, 뒤 막, 뒤로
     가기, Esc 는 그 시트 것이다. 열린 동안 화면이 스스로 다시 받지 않게 노드에 `data-fresh-hold` 를 단다(web/fresh.js).
   - 주소가 접힌 것을 가리키면 편다: `#iset`·`#summary`·`#docs`, 본문의 절 `#sec-…`(이슈 #20839). `#irepo` 는 web/idvals.js 몫이다. */
(function(){
  if(window._idh)return;window._idh=1;
  var SLIDE_MS=320,EAT_MS=400;
  var TIP='<p class="idh-tip">고르면 바로 저장된다. 10초 안에 되돌릴 수 있다.</p>';
  var more=document.getElementById('imore');
  function one(s){return document.querySelector(s);}
  function here(){return location.pathname+location.search;}
  function phone(){return !!(window.esqSheet&&window.esqSwipe&&esqSwipe.phone());}
  /* 주소 조각을 걷는다 — `replaceState` 는 `:target` 을 바꾸지 않는다. 남으면 제자리로 돌아온 설정 칸이 화면 아래에 뜬다(700px 아래의 CSS 시트) */
  function clean(){location.replace('#_');history.replaceState(null,'',here());}

  /* ── 시트에 옮겨 담기 ── */
  var cur=null,up=null,shut=null;      /* cur: 담은 노드와 돌아갈 자리. up: 마지막 손 뗌, shut: 시트를 닫은 손 뗌 */
  function home(){
    var c=cur;if(!c)return;
    cur=null;clearTimeout(c.t);c.node.removeAttribute('data-fresh-hold');
    if(c.spot.isConnected)c.spot.replaceWith(c.node);else c.node.remove();      /* 그새 둘레가 새로 그려졌으면(web/req_card.js) 새 것이 제자리에 있다 */
  }
  function lift(node,label,o){
    var c=cur={node:node,spot:document.createComment(''),fits:o.fits};
    node.replaceWith(c.spot);
    esqSheet.open('<div class="shead"><b tabindex="-1">'+label+'</b><button type="button" class="sclose" aria-label="닫기">'
      +'<span class="msr" aria-hidden="true">close</span></button></div>'+'<div class="iv-msg" data-iv-msg hidden></div>'+(o.tip||'')+'<i data-idh-here></i>',{full:o.full,label:label,onClose:function(how){
      if(cur!==c)return;
      if(window.wdVals)wdVals.close(false);              /* 안에 연 판이 있었으면 함께 닫혔다 */
      if(up&&Date.now()-up.t<50)shut=up;
      if(how==='menu'){home();return;}                    /* 메뉴가 같은 시트를 곧바로 쓴다 */
      c.t=setTimeout(home,SLIDE_MS);                      /* 내려가는 동안은 담긴 채로 — 바로 빼면 빈 시트가 내려간다 */
      var at=how==='act'?null:one(o.from);
      if(at)at.focus({preventScroll:true});
    }});
    one('.sheet [data-idh-here]').replaceWith(node);
    if(window.wdVals)wdVals.tell(one('.sheet>[data-iv-msg]'));
    node.setAttribute('data-fresh-hold','');
    one('.sheet>.shead>b').focus({preventScroll:true});
  }
  function shown(node){return !!(cur&&cur.node===node&&esqSheet.isOpen());}
  function openSet(){
    if(!phone())return false;
    if(location.hash==='#iset')clean();
    if(shown(document.getElementById('iset')))return true;
    home();
    var s=document.getElementById('iset');if(!s)return false;
    lift(s,'설정',{full:true,tip:TIP,from:'.id-set',fits:phone});
    return true;
  }
  function openMore(full){
    if(!more||!phone())return false;
    home();
    var p=more.querySelector('.id-mpanel');if(!p)return false;
    lift(p,'더 보기',{full:full,from:'#imore>summary',fits:phone});
    more.open=false;
    return true;
  }
  /* `#summary` — ⋯ 를 열고 요약설명을 편다. 요약이 끝나면 화면이 저절로 다시 읽으므로(`issue_summary`) 열린 동안은 주소에 남겨 둔다 */
  function openSummary(){
    var f=document.getElementById('summary');if(!f||!more)return;
    f.open=true;
    if(phone()){
      clean();openMore(true);
      history.replaceState(history.state,'',here()+'#summary');
    }else more.open=true;
    f.scrollIntoView({block:'nearest'});
  }
  /* 기록 줄로 왔다(`#log<id>`) — 그 줄을 담은 접이를 다 펴고, 폭 때문에 감춘 줄이면 기록이 다 보이게 한다(web/idinfo.css `data-all`) */
  function reveal(el){
    var moved=false,d,tl=el.closest('.tl');
    for(d=el.parentElement&&el.parentElement.closest('details');d;d=d.parentElement&&d.parentElement.closest('details'))if(!d.open)d.open=moved=true;
    if(tl&&!el.getClientRects().length){tl.setAttribute('data-all','');moved=true;}
    if(moved)el.scrollIntoView();
  }
  /* 본문의 한 절로 왔다(`#sec-…`, 이슈 #20839) — 접힌 본문을 펴고 그 절(같은 단이나 윗단의 다음 머리글 앞까지, `issuesec.split` 과 같은 규칙)을
     한 칸에 담아 칠한다. 칠은 읽기 시작하면 걷힌다: 사람이 굴리거나 글쇠를 누른 때다. 위의 기록과 리포트가 늦게 서며 밀어내는 동안은 자리를 다시
     맞추고, 사람 손이 닿으면 그만둔다. 절이 없으면 맨 위를 말없이 여는 대신 없어졌다고 말한다. */
  var HAND=['wheel','touchmove','keydown','pointerdown'],hitStop=null;
  function unmark(){
    var b=one('.sec-hit'),g=one('.sec-gone'),r=one('.sec-room');
    if(r)r.remove();
    if(hitStop)hitStop();
    if(b){while(b.firstChild)b.parentNode.insertBefore(b.firstChild,b);b.remove();}
    if(g)g.remove();
  }
  function secNode(id){
    var c=one('.pane.view>.id-clip');
    return c&&[].filter.call(c.querySelectorAll('h3,h4,h5,h6'),function(x){return x.id===id||x.getAttribute('data-sec')===id;})[0]||null;
  }
  function level(h){return +h.getAttribute('data-lv')||+h.tagName.slice(1)-2;}      /* 원문의 단 — 렌더는 `####` 부터 모두 h6 이다 */
  function gone(id){
    var p=document.createElement('p'),at=one('.id-wrap')||one('.pane.view'),i,t,b;
    if(!at)return;
    p.className='sec-gone';p.setAttribute('role','status');
    i=document.createElement('span');i.className='msr';i.setAttribute('aria-hidden','true');i.textContent='link_off';
    t=document.createElement('span');t.textContent='「'+id.slice(4).replace(/-/g,' ')+'」 절이 지금 이슈 본문에 없다. 링크를 만든 뒤에 지워졌거나 이름이 바뀌었다.';
    b=document.createElement('button');b.type='button';b.className='btn ghost sm';b.textContent='본문 보기';
    b.addEventListener('click',function(){
      var tog=one('.pane.view>.bodytog'),c=one('.bodycard');
      if(tog)tog.checked=true;
      if(c)c.scrollIntoView();
    });
    p.appendChild(i);p.appendChild(t);p.appendChild(b);
    at.parentNode.insertBefore(p,at);
    p.scrollIntoView();
  }
  /* `back` 은 읽던 화면을 다시 읽은 때다 — 굴리지도 칠하지도 않고 왼쪽 줄과 아래 자리만 되살린다 */
  function toSec(id,back){
    unmark();
    var h=secNode(id),tog=one('.pane.view>.bodytog'),lv=h&&level(h),box,n,ro,end;
    if(!h){if(!back)gone(id);return;}
    if(tog&&!back)tog.checked=true;
    box=document.createElement('div');box.className='sec-hit';
    h.parentNode.insertBefore(box,h);
    do{n=box.nextSibling;box.appendChild(n);n=box.nextSibling;}while(n&&!(n.nodeType===1&&/^H[3-6]$/.test(n.tagName)&&level(n)<=lv));
    /* 절이 화면의 끝 가까이면 굴릴 자리가 모자라 위쪽까지 못 온다(넓은 화면은 본문이 마지막 칸이다) — 모자란 만큼만 아래에 자리를 둔다 */
    var room=document.createElement('div');room.className='sec-room';room.setAttribute('aria-hidden','true');
    (one('.id-wrap')||box.parentNode).appendChild(room);
    function fill(){
      var d=document.scrollingElement||document.documentElement,top=parseFloat(getComputedStyle(box).scrollMarginTop)||0;
      room.style.height='0px';
      room.style.height=Math.max(0,Math.ceil(box.getBoundingClientRect().top+d.scrollTop-top+d.clientHeight-d.scrollHeight))+'px';
    }
    if(back){
      box.classList.add('read');fill();
      /* 브라우저는 아래 자리가 서기 전에 자리를 되돌려 짧은 쪽 끝에서 잘린다 — 떠날 때 적은 자리로 맞춘다. 떠나는 순간의
         `replaceState` 는 남지 않아 이 탭의 저장소에 적는다 */
      try{n=JSON.parse(sessionStorage.getItem('wd.sec')||'null');}catch(_){n=null;}
      if(n&&n.p===location.pathname&&n.y>scrollY+4)scrollTo(0,n.y);
      return;
    }
    function settle(){fill();box.scrollIntoView();}
    function hand(e){
      if(e.type==='keydown'&&/^(Shift|Control|Alt|Meta)$/.test(e.key))return;
      if(ro){ro.disconnect();ro=null;}
      if(e.type==='pointerdown')return;      /* 누르기만 한 것은 아직 읽는 것이 아니다 */
      box.classList.add('read');hitStop();
      /* 주소에서 절을 걷는다 — 남으면 화면이 스스로 다시 읽을 때(web/fresh.js) 읽던 자리에서 절 머리로 도로 끌려간다. 읽던 절은 기록 칸(`sec`)에 적어 둔다. 편 본문은 기억해 둔다
         (`change` 를 듣는 web/scroll_keep.js) — 안 그러면 다시 읽은 화면이 본문을 접는다 */
      history.replaceState(Object.assign({},history.state,{sec:id}),'',here());
      if(tog)tog.dispatchEvent(new Event('change',{bubbles:true}));
    }
    hitStop=function(){
      hitStop=null;clearTimeout(end);
      if(ro){ro.disconnect();ro=null;}
      HAND.forEach(function(k){window.removeEventListener(k,hand,true);});
    };
    HAND.forEach(function(k){window.addEventListener(k,hand,{capture:true,passive:true});});
    settle();
    if(window.ResizeObserver){ro=new ResizeObserver(settle);ro.observe(document.body);end=setTimeout(function(){if(ro){ro.disconnect();ro=null;}},5000);}
  }
  window.addEventListener('pagehide',function(){
    try{if(one('.sec-hit.read'))sessionStorage.setItem('wd.sec',JSON.stringify({p:location.pathname,y:Math.round(scrollY)}));}catch(_){}
  });
  function arrive(){
    var h=location.hash,d;
    if(h.indexOf('#sec-')===0){try{d=decodeURIComponent(h.slice(1));}catch(_){d=h.slice(1);}toSec(d);return;}
    unmark();
    if(!h&&history.state&&history.state.sec){toSec(history.state.sec,true);return;}
    if(h==='#iset')openSet();
    else if(h==='#summary'){if(!(cur&&cur.node.contains(document.getElementById('summary'))))openSummary();}
    else if((d=h.match(/^#((?:log|round)\d+)$/))&&(d=document.getElementById(d[1])))reveal(d);
    else if(h==='#ledger'&&(d=document.getElementById('ledger'))){var bt=(d.closest('.pane.view')||d).querySelector('.bodytog');if(bt)bt.checked=true;d.scrollIntoView();}      /* 조수 원장(대화 면 인계 이음매가 보낸다) — 좁은 화면은 본문이 세 줄로 접혀 있다 */
    else if(h==='#docs'&&(d=one('#docs details[data-keep-tab]')))d.open=true;      /* 「리포트 N개 모두」가 여기로 온다 — 이전 리포트는 그 접이 안이다 */
  }
  window.addEventListener('hashchange',arrive);
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){setTimeout(arrive,0);});      /* 셸 시트와 펼침 기억이 실린 뒤 */
  else setTimeout(arrive,0);
  window.addEventListener('resize',function(){if(cur&&!cur.fits()&&esqSheet.isOpen())esqSheet.close();});      /* 돌린 화면에는 셸 시트가 없다 */

  /* 시트 링크는 web/fresh.js 가 문서에서 먼저 받아 주소를 바꾼다 — 그보다 앞서 본다 */
  window.addEventListener('pointerup',function(e){up={id:e.pointerId,t:Date.now()};},true);
  window.addEventListener('click',function(e){
    var a=e.target&&e.target.closest?e.target.closest('a[href^="#"]'):null,to=a&&a.getAttribute('href');
    if(!a||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    /* 막을 눌러 닫은 손가락의 click 이 막 밑 꼬리 줄에 떨어진 것 — 시트가 삼키는 손짓이다(web/sheet.js `eaten`) */
    if(shut&&a.matches('[data-sheet]')&&e.pointerId===shut.id&&Date.now()-shut.t<EAT_MS){e.preventDefault();return;}
    if((to==='#irepo'||to==='#irepo-row')&&more&&more.contains(a))more.open=false;      /* 저장소 판이 꼬리 줄에서 열린다(web/idvals.js) — ⋯ 가 덮지 않게 */
  },true);

  document.addEventListener('click',function(e){
    var t=e.target,a=t&&t.closest?t.closest('a[href="#iset"]'):null,s,d,f;
    if(!t||!t.closest||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    if(a){if(openSet())e.preventDefault();return;}
    if(e.defaultPrevented)return;
    if(more&&t.closest('#imore>summary')){if(openMore(false))e.preventDefault();return;}
    if((a=t.closest('.id-mpanel a[href$="#summary"]'))){      /* 「새로고침」 — 같은 주소라 링크만으로는 다시 안 읽는다 */
      e.preventDefault();history.replaceState(history.state,'',here()+'#summary');location.reload();return;
    }
  });

  /* ── 넓은 화면의 ⋯ — 바깥 누름과 Esc 로 닫는다 ── */
  function shutMore(back){
    var a=document.activeElement,lost=back||!a||a===document.body||more.contains(a);
    more.open=false;
    if(lost)more.querySelector('summary').focus({preventScroll:true});
  }
  if(more){
    more.addEventListener('toggle',function(){
      if(phone()){if(more.open){more.open=false;if(!cur)openMore(false);}return;}      /* 주소 조각이나 되살린 화면이 편 것 */
      if(more.open)more.setAttribute('data-fresh-hold','');
      else{more.removeAttribute('data-fresh-hold');if(location.hash==='#summary')history.replaceState(history.state,'',here());}      /* 닫은 것이 자동 갱신에 다시 펴지지 않게 */
    });
    document.addEventListener('click',function(e){
      if(more.open&&!phone()&&e.composedPath().indexOf(more)<0&&!(e.target.closest&&e.target.closest('dialog,.toast')))shutMore(false);
    });
    document.addEventListener('keydown',function(e){
      if(e.key!=='Escape'||e.defaultPrevented||e.isComposing||!more.open||phone()||one('dialog[open]'))return;
      e.preventDefault();shutMore(true);
    });
  }
  /* ⋯ 시트에서 띄웠으면 시트를 걷어 머리 줄의 「띄우는 중」을 보인다(web/submit_guard.js). 'act' 는 떠나는 화면의 기록을 건드리지 않는 닫기다 */
  document.addEventListener('submit',function(e){
    var f=e.target;if(!cur||!cur.node.contains(f)||!f.matches('form[data-launch]'))return;
    setTimeout(function(){if(!e.defaultPrevented&&esqSheet.isOpen())esqSheet.close('act');},0);
  });

  /* ── 본문 「모두 보기」·「접기」 — 세 줄을 넘지 않으면 라벨이 없다 ── */
  var tog=one('.pane.view>.bodytog'),clip=one('.pane.view>.id-clip');
  function fit(){
    var on=tog.checked,y=scrollY;
    if(!clip.clientWidth)return;                  /* 고치는 중이라 안 보인다 */
    tog.checked=false;
    tog.parentNode.classList.toggle('idh-fit',clip.scrollHeight<=clip.clientHeight+1);
    tog.checked=on;
    if(on&&scrollY!==y)scrollTo(0,y);             /* 펴 둔 본문을 접어 재는 동안 쪽이 짧아져 굴린 자리가 잘린다 */
  }
  if(tog&&clip){
    fit();
    if(window.ResizeObserver)new ResizeObserver(fit).observe(clip.firstElementChild||clip);else window.addEventListener('resize',fit);
  }
  /* ── 편집을 켜면 폼으로 간다(이슈 #20621) ── 본문 카드가 기록 아래라 머리의 「편집」을 누르면 폼이 화면 밖에서 열린다. 초점은 체크 칸에 두어
     (폰 자판이 바로 안 올라온다) Tab 한 번이면 첫 칸이다. */
  document.addEventListener('change',function(e){
    var t=e.target;if(!t||!t.matches||!t.matches('input.edittog')||!t.checked)return;
    var c=t.closest('.bodycard'),r=c&&c.getBoundingClientRect();
    if(r&&(r.top<0||r.top>120))c.scrollIntoView({block:'start'});
  });
  /* ── 기록 쓰기(이슈 #20621 결정 10) ── 펴고 접는 것은 접이(`details.logw`) 몫이고 여기서는 닫는 길 둘과 초점만 본다. 접어도 칸이 DOM 에
     남아 글이 산다 — 「쓰던 글 있음」은 web/idinfo.css 가 고른다. `r` 은 web/keys.js `toCompose` 다. */
  var logw=one('details.logw');
  if(logw){
    var head=logw.firstElementChild;
    var shutW=function(){logw.open=false;head.focus({preventScroll:true});};
    logw.addEventListener('keydown',function(e){      /* 한글 조합 중의 Esc 는 `takeEsc` 가 안 받는다 */
      if(logw.open&&window._kb0&&_kb0.takeEsc(e))shutW();
    });
    [].forEach.call(logw.querySelectorAll('[data-logw-close]'),function(b){b.hidden=false;b.addEventListener('click',shutW);});
    /* 눌러 편 마우스 창은 글 칸으로 — 손가락 창은 자판이 덮으니 둔다 */
    head.addEventListener('click',function(){
      if(logw.open||!matchMedia('(pointer:fine)').matches)return;
      setTimeout(function(){
        var to=[].filter.call(logw.querySelectorAll('textarea,input[type=text]'),function(n){return n.getClientRects().length;})[0];
        if(to&&logw.open)to.focus({preventScroll:true});
      },0);
    });
  }

  /* ── 안 하고 닫기(이슈 #20442) ── 받은 요청의 머리 줄 접이(`details.rq-close`, `next_view.close_slot`). 열려 있는 동안은 화면이 스스로 다시 읽지 않는다 —
     읽으면 쓰던 까닭이 사라진다(`data-fresh-hold`, web/fresh.js). 열면 까닭 칸으로, 「취소」는 접이를 닫고 단추로 돌아간다. */
  document.addEventListener('toggle',function(e){
    var d=e.target;if(!d||!d.matches||!d.matches('details.rq-close'))return;
    if(d.open){d.setAttribute('data-fresh-hold','');var i=d.querySelector('input[name=why]');if(i)i.focus();}
    else d.removeAttribute('data-fresh-hold');
  },true);
  document.addEventListener('click',function(e){
    var b=e.target.closest&&e.target.closest('[data-rq-cancel]'),d=b&&b.closest('details.rq-close');
    if(!d)return;
    e.preventDefault();d.open=false;var s=d.querySelector('summary');if(s)s.focus();
  });
})();
