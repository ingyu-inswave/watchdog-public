/* 이슈 상세 머리의 동작(이슈 #2309 판 1) — 설정 시트, 더 보기(⋯), 본문 「모두 보기」. `issues.render_issue_detail` 이 그 화면에만 싣는다.
   스크립트가 없으면 설정은 `#iset`(CSS `:target`), ⋯ 는 `details`, 저장은 줄마다의 폼 그대로다.
   - 폰은 살아 있는 노드(`#iset`·`.id-mpanel`)를 셸 시트(web/sheet.js `esqSheet`)에 옮겨 담고 닫히면 제자리로 돌린다. 끌어 닫기, 뒤 막, 뒤로
     가기, Esc 는 그 시트 것이다. 열린 동안 화면이 스스로 다시 받지 않게 노드에 `data-fresh-hold` 를 단다(web/fresh.js).
   - 설정 시트 안의 고르는 칸은 고르면 저장이다. 답(`fmt=json`)의 `undo` 를 그대로 되보내는 「되돌리기」가 10초 선다. 상태는 `/state`, 나머지는
     `/set` 이다. 바뀐 자리만 다시 그리고(`wdParts`, web/repopick.js) 본문 편집 폼의 같은 칸도 맞춘다 — 그 폼은 전 칸을 다시 써서, 옛 값이
     남으면 다음 저장이 방금 고른 것을 되돌린다.
   - 주소가 접힌 것을 가리키면 편다: `#iset`·`#summary`·`#docs`. `#irepo` 는 web/repopick.js 와 CSS 몫이고 여기서는 그 위를 덮는 시트만 비킨다. */
(function(){
  if(window._idh)return;window._idh=1;
  var UNDO_MS=10000,SAY_MS=4000,WAIT_MS=30000,SLIDE_MS=320,EAT_MS=400,LOST='저장했는지 모른다. 지금 값을 보고 다시 고른다';
  var TIP='<p class="idh-tip">고르면 바로 저장된다. 10초 안에 되돌릴 수 있다.</p>';
  var more=document.getElementById('imore');
  function one(s){return document.querySelector(s);}
  function here(){return location.pathname+location.search;}
  function phone(){return !!(window.esqSheet&&window.esqSwipe&&esqSwipe.phone());}
  function narrow(){return phone()&&!matchMedia('(min-width:1000px)').matches;}      /* 이상이면 설정 칸이 옆에 늘 선다 */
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
      +'<span class="msr" aria-hidden="true">close</span></button></div>'+(o.tip||'')+'<i data-idh-here></i>',{full:o.full,label:label,onClose:function(how){
      if(cur!==c)return;
      if(up&&Date.now()-up.t<50)shut=up;
      if(how==='menu'){home();return;}                    /* 메뉴가 같은 시트를 곧바로 쓴다 */
      c.t=setTimeout(home,SLIDE_MS);                      /* 내려가는 동안은 담긴 채로 — 바로 빼면 빈 시트가 내려간다 */
      var at=how==='act'||c.quiet?null:one(o.from);
      if(at)at.focus({preventScroll:true});
    }});
    one('.sheet [data-idh-here]').replaceWith(node);
    node.setAttribute('data-fresh-hold','');
    one('.sheet>.shead>b').focus({preventScroll:true});
  }
  function shown(node){return !!(cur&&cur.node===node&&esqSheet.isOpen());}
  function openSet(){
    if(!narrow())return false;
    if(location.hash==='#iset')clean();
    if(shown(document.getElementById('iset')))return true;
    home();
    var s=document.getElementById('iset');if(!s)return false;
    lift(s,'설정',{full:true,tip:TIP,from:'.id-set',fits:narrow});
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
  function arrive(){
    var h=location.hash,d;
    if(h==='#iset')openSet();
    else if(h==='#summary'){if(!(cur&&cur.node.contains(document.getElementById('summary'))))openSummary();}
    else if(h==='#docs'&&(d=one('#docs details[data-keep-tab]')))d.open=true;      /* 「리포트 N개 모두」가 여기로 온다 — 이전 리포트는 그 접이 안이다 */
  }
  window.addEventListener('hashchange',arrive);
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){setTimeout(arrive,0);});      /* 셸 시트와 펼침 기억이 실린 뒤 */
  else setTimeout(arrive,0);
  window.addEventListener('resize',function(){if(cur&&!cur.fits()&&esqSheet.isOpen())esqSheet.close();});      /* 돌린 화면에는 셸 시트가 없다 */

  /* 시트 링크는 web/fresh.js 가 문서에서 먼저 받아 주소를 바꾼다 — 그보다 앞서 볼 것 둘 */
  window.addEventListener('pointerup',function(e){up={id:e.pointerId,t:Date.now()};},true);
  window.addEventListener('click',function(e){
    var a=e.target&&e.target.closest?e.target.closest('a[href^="#"]'):null,to=a&&a.getAttribute('href');
    if(!a||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    /* 막을 눌러 닫은 손가락의 click 이 막 밑 꼬리 줄에 떨어진 것 — 시트가 삼키는 손짓이다(web/sheet.js `eaten`) */
    if(shut&&a.matches('[data-sheet]')&&e.pointerId===shut.id&&Date.now()-shut.t<EAT_MS){e.preventDefault();return;}
    if(to!=='#irepo'&&to!=='#irepo-row')return;
    if(cur&&cur.node.contains(a)&&esqSheet.isOpen()){      /* 저장소 고르기가 이 시트 밑에 깔린다 — 닫고 간다. 주소는 시트의 기록 칸을 걷은 뒤에 바꾼다 */
      cur.quiet=true;
      if(to==='#irepo'){
        e.preventDefault();
        window.addEventListener('popstate',function(){setTimeout(function(){location.replace('#irepo');},0);},{once:true});
      }
      esqSheet.close();
    }else if(more&&more.contains(a))more.open=false;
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
    /* 설정 시트의 고르는 줄 — 펴면서 고르는 판까지 연다. 못 여는 브라우저에서는 펴진 칸을 누른다 */
    s=t.closest('.sheet>#iset>details.kvr>summary');d=s&&s.parentNode;f=d&&d.querySelector('form.kvform select');
    if(f){
      e.preventDefault();d.open=!d.open;
      if(!d.open||f.disabled)return;
      d.scrollIntoView({block:'nearest'});
      try{f.focus({preventScroll:true});f.showPicker();}catch(x){}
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

  /* ── 설정 시트 — 고르면 저장 ── */
  var line=Promise.resolve();      /* 다시 그리기는 한 줄로 — 먼저 받은 옛 화면이 나중 것을 덮지 않게 */
  function hold(ms){if(window.wdFresh&&wdFresh.hold)wdFresh.hold(ms);}
  /* 화면 신선도 표(이슈 #20299) — 보내기 전에 받아 다시 그리기(`wdParts.redraw`)에 넘긴다. 다시 그리지 않는 갈래는 `free` 로 푼다 */
  function ticket(){return window.wdFresh&&wdFresh.mine?wdFresh.mine():null;}
  function free(t){if(t&&window.wdFresh&&wdFresh.adopt)wdFresh.adopt(t,null);}
  function say(text,undo){if(window.nxToast)nxToast(text,undo||null,0,null,undo?UNDO_MS:SAY_MS);}
  function row(key){return one('#iset form.kvform[data-rk-part="'+key+'"]');}
  function post(url,body){
    var ctl=window.AbortController?new AbortController():null,t=ctl&&setTimeout(function(){ctl.abort();},WAIT_MS),b=new URLSearchParams(body);
    b.set('fmt','json');
    return fetch(url,{method:'POST',body:b,credentials:'same-origin',cache:'no-store',signal:ctl?ctl.signal:undefined})
      .then(function(r){return r.json();}).then(null,function(){return null;}).then(function(d){clearTimeout(t);return d;});
  }
  /* 경고 화면을 거쳐야 하는 닫기(판 밖 등록 물음) — 같은 칸을 보통 폼으로 보낸다 */
  function leave(url,body){
    var f=document.createElement('form');f.method='post';f.action=url;f.hidden=true;
    body.forEach(function(v,k){
      if(k==='undo_any')return;
      var i=document.createElement('input');i.type='hidden';i.name=k;i.value=v;f.appendChild(i);
    });
    document.body.appendChild(f);f.submit();
  }
  function lock(form,on){
    if(!form)return;
    if(on)form.setAttribute('aria-busy','true');else form.removeAttribute('aria-busy');
    [].forEach.call(form.querySelectorAll('select,input:not([type=hidden]),button'),function(c){c.disabled=on;});
  }
  /* 서버가 그린 값(되돌릴 앞 값)을 지금 고른 값으로 */
  function settle(c){
    if(c.tagName==='SELECT')[].forEach.call(c.options,function(o){o.defaultSelected=o.selected;});
    else if(c.type==='checkbox')c.defaultChecked=c.checked;
    else if(c.type!=='hidden'&&c.tagName==='INPUT')c.defaultValue=c.value;
  }
  function was(sel){var o=[].filter.call(sel.options,function(x){return x.defaultSelected;})[0];return o?o.value:'';}
  function mirror(key){
    var from=row(key),to=one('.pane.edit form');if(!from||!to)return;
    [].forEach.call(from.elements,function(a){
      if(!a.name||a.type==='hidden')return;
      [].forEach.call(to.elements,function(b){
        if(b.name!==a.name||a.type==='checkbox'&&b.value!==a.value)return;
        if(a.type==='checkbox')b.checked=a.defaultChecked;else b.value=a.tagName==='SELECT'?was(a):a.defaultValue;
        settle(b);                                 /* 그 칸만 — 폼의 다른 칸에 친 글은 친 글로 남아야 화면이 스스로 다시 받지 않는다 */
      });
    });
  }
  function redraw(key,form,t){
    var names=['tail','work','line','acts',key+'-v'].concat(form?[key]:[]);
    if(key==='owner')names.push('assignee-v','assignee');      /* 담당을 정하면 비어 있던 assignee 가 함께 채워진다 */
    if(key==='proj')names.push('edit-ms');
    if(key==='tags')names=names.concat(wdParts.own);           /* 저장소 태그를 손으로 고쳤을 수 있다 */
    return line=line.then(function(){return wdParts.redraw(names,t);});
  }
  /* 답을 받은 뒤 — 알리고, 다시 그리고, 잠근 줄을 푼다. `fix` 는 폼까지 다시 그릴지(친 글이 든 줄의 실패는 그 글을 둔다) */
  function after(key,d,undo,fix,focus,t){
    hold(undo?UNDO_MS:0);say(d&&d.said||LOST,undo);
    return redraw(key,fix,t).then(function(){
      var f=row(key),a=document.activeElement;
      lock(f,false);
      if(d&&d.ok)mirror(key);
      if(focus&&f&&f.elements[focus]&&(!a||a===document.body))f.elements[focus].focus({preventScroll:true});
    });
  }
  function undoer(key,url,token,undo){
    return function(){
      var body=new URLSearchParams(undo),t=ticket();body.set('token',token);
      lock(row(key),true);hold(WAIT_MS);
      post(url,body).then(function(d){
        if(d&&d.page){free(t);leave(url,body);return;}
        return after(key,d,null,true,'',t);
      });
    };
  }
  function save(form){
    if(form.getAttribute('aria-busy')==='true')return;
    var key=form.getAttribute('data-rk-part'),pick=!!form.querySelector('select'),url=form.getAttribute('action'),
        body=new URLSearchParams(new FormData(form)),a=document.activeElement,focus=a&&form.contains(a)?a.name:'';
    if(key==='state'){
      url=url.replace(/\/set$/,'/state');
      body.delete('set');body.set('was',was(form.elements.state));body.set('undo_any','1');
      if(body.get('state')==='done')body.set('end','완료');
    }
    var t=ticket();lock(form,true);hold(WAIT_MS);
    post(url,body).then(function(d){
      var ok=!!(d&&d.ok);
      if(ok)[].forEach.call(form.elements,settle);else if(pick)form.reset();
      if(d&&d.page){free(t);lock(form,false);leave(url,body);return;}
      return after(key,d,ok&&d.undo?undoer(key,url,body.get('token'),d.undo):null,ok||pick,focus,t);
    });
  }
  document.addEventListener('change',function(e){
    if(e.target.matches&&e.target.matches('.sheet>#iset form.kvform select'))save(e.target.form);
  });
  window.addEventListener('submit',function(e){
    if(!e.target.matches||!e.target.matches('.sheet>#iset form.kvform'))return;
    e.preventDefault();save(e.target);
  },true);

  /* ── 본문 「모두 보기」·「접기」 — 세 줄을 넘지 않으면 라벨이 없다 ── */
  var tog=one('.pane.view>.bodytog'),clip=one('.pane.view>.id-clip');
  function fit(){
    var on=tog.checked;
    if(!clip.clientWidth)return;                  /* 고치는 중이라 안 보인다 */
    tog.checked=false;
    tog.parentNode.classList.toggle('idh-fit',clip.scrollHeight<=clip.clientHeight+1);
    tog.checked=on;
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
