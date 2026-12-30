/* 「지난번 이야기」(이슈 #20789) — 접고 펴기, 판 열기, 치는 대로 거르기, 보내기, 몸 갈아 끼우기. 글과 자리는 `premeet_page.py` 가 그린다.
   - 뜨는 판의 속은 서버가 `<template data-pm-tpl="<이름>">` 에 싣고 `[data-pm-open="<이름>"]` 이 연다. 폰은 셸의 상세 시트(`esqSheet` — 끌어 닫기,
     뒤로 한 번, Esc 를 시트가 맡는다), 그 밖은 단추 둘레(`.pm-at`)에 뜨는 판이다.
     기록의 줄은 판을 싣지 않고 `data-pm-get` 의 조각을 받아 연다. 고객을 고치는 판(`edit:<고객>`)은 데스크톱에서 목록 위의 카드다 — 바깥을 눌러도
     닫히지 않는다. 쓰던 이름은 폼의 `data-draft`(web/keep.js)가 남긴다.
   - 고친 뒤에는 `#pm` 의 `data-pm-frag` 가 낸 몸으로 `#pm` 을 간다(`data-frag` 는 web/frag.js 가 서자마자 갈아 끼우는 이름이라 쓰지 않는다).
     되돌리기를 세울 자리(`undo`)는 주소에도 남겨 새로 읽어도 그 줄이 있다.
   - 메일 카드가 받는 중(`data-pm-mail="load"`)이면 `/fragment/premeet-mail` 을 불러 그 카드만 간다. 받는 사이 몸이 갈리면 그 답은 버린다. */
(function(){
  'use strict';
  var W=window,D=document,WDB=W.WD_BASE||'',pop=null,busy=false;
  function pm(){return D.getElementById('pm');}
  function one(s,r){return (r||D).querySelector(s);}
  function all(s,r){return [].slice.call((r||D).querySelectorAll(s));}
  function phone(){return !!(W.esqSheet&&W.esqFeel&&esqFeel.phone());}
  function byAttr(name,v){return all('['+name+']',pm()).filter(function(x){return x.getAttribute(name)===v;})[0];}
  function get(path){return fetch(path,{credentials:'same-origin',cache:'no-store'}).then(function(r){
    if(!r.ok)throw new Error('');
    return r.text();
  });}

  /* ── 판 ── */
  function open(btn,finger){
    var name=btn.getAttribute('data-pm-open'),t=byAttr('data-pm-tpl',name),edit=/^edit:/.test(name),label;
    if(!t){if(btn.hasAttribute('data-pm-get'))bring(btn);return;}
    shut();
    if(pm().hasAttribute('data-tab'))say('');      /* 앞에 못 연 까닭이 새로 연 판 위에 남지 않게 */
    if(edit)tab('names');
    label=t.content.firstElementChild.getAttribute('data-label');
    if(phone()){
      esqSheet.open(t.innerHTML,{label:label,from:btn,hold:finger,onClose:function(){btn.setAttribute('aria-expanded','false');}});
      if(edit)ready(one('.sheet [data-pm-name]'));
    }else if(edit){
      pop={btn:btn,el:D.createElement('section'),stay:true};
      pop.el.className='card pm-card';pop.el.setAttribute('aria-label',label);
      pop.el.appendChild(D.importNode(t.content,true));
      one('[data-pm-seat]',pm()).appendChild(pop.el);
      ready(one('[data-pm-name]',pop.el));
      one('[name=name]',pop.el).focus({preventScroll:true});
      pop.el.scrollIntoView({block:'nearest'});
    }else{
      pop={btn:btn,el:D.createElement('div')};
      pop.el.className='pm-pop';pop.el.setAttribute('role','dialog');pop.el.setAttribute('aria-label',label);
      pop.el.appendChild(D.importNode(t.content,true));
      pop.el.addEventListener('keydown',keys);
      btn.parentNode.appendChild(pop.el);
      (one('[data-pm-q]',pop.el)||one('.pm-mi',pop.el)).focus({preventScroll:true});
      pop.el.scrollIntoView({block:'nearest'});
    }
    btn.setAttribute('aria-expanded','true');
  }
  /* 기록의 줄 — 고객 판을 받아 와서 연다 */
  function bring(btn){
    if(btn.hasAttribute('aria-busy'))return;
    btn.setAttribute('aria-busy','true');say('');
    get(btn.getAttribute('data-pm-get')).then(function(html){
      if(!btn.isConnected)return;
      btn.removeAttribute('aria-busy');btn.parentNode.insertAdjacentHTML('beforeend',html);open(btn);
    },function(){
      if(!btn.isConnected)return;
      btn.removeAttribute('aria-busy');say('고객 목록을 못 읽었다. 관제소가 답하지 않았다');
    });
  }
  function shut(back){
    if(!pop)return;
    var p=pop;pop=null;
    p.el.remove();p.btn.setAttribute('aria-expanded','false');
    if(back&&W._kb0)_kb0.giveBack(p.el,p.btn,null);
  }
  function shutAny(){if(pop)shut(true);else if(W.esqSheet&&esqSheet.isOpen())esqSheet.close();}
  /* 화살표는 줄 사이를 걷고, 찾기 칸의 Enter 는 맨 위 고객이다. 판이 떠 있는 동안 화면의 글자 키는 쉰다 */
  function keys(e){
    if(!pop||e.ctrlKey||e.metaKey||e.altKey)return;      /* Esc 는 창이 먼저 받아 이미 닫았다 */
    if(e.key!=='Escape'&&e.key!=='Tab')e.stopPropagation();
    if(e.isComposing||e.keyCode===229)return;
    var rows=all('.pm-mi',pop.el).filter(function(x){return !x.hidden;}),i=rows.indexOf(D.activeElement),step=e.key==='ArrowDown'?1:e.key==='ArrowUp'?-1:0;
    if(step&&rows.length){
      e.preventDefault();
      rows[i<0?(step>0?0:rows.length-1):(i+step+rows.length)%rows.length].focus();
    }else if(e.key==='Enter'&&D.activeElement.matches('[data-pm-q]')){
      e.preventDefault();
      if(!e.repeat&&rows[0]&&rows[0].hasAttribute('data-find'))rows[0].click();
    }else if(e.key==='Enter'&&e.repeat)e.preventDefault();      /* 판을 연 Enter 를 누른 채면 바로 골라진다 */
  }
  function filter(q){
    var list=q.closest('.pm-pan'),want=fold(q.value),left=0;
    all('[data-find]',list).forEach(function(b){b.hidden=fold(b.getAttribute('data-find')).indexOf(want)<0;if(!b.hidden)left++;});
    one('.pm-none',list).hidden=left>0;
  }
  function fold(s){return s.normalize('NFKC').toLowerCase().replace(/\s/g,'');}

  /* ── 탭(좁은 화면) ── */
  function tab(name){
    var root=pm(),was=root.getAttribute('data-tab');
    if(!was||was===name)return;
    ['data-url','data-pm-frag'].forEach(function(k){root.setAttribute(k,root.getAttribute(k).replace('tab='+was,'tab='+name));});
    root.setAttribute('data-tab',name);
    all('[data-pm-tab]',root).forEach(function(b){b.setAttribute('aria-selected',String(b.getAttribute('data-pm-tab')===name));});
    mark('');
  }

  /* ── 고치기 ── */
  function post(path,given){
    var body=new URLSearchParams(given);
    body.set('token',pm().getAttribute('data-token'));
    return fetch(path,{method:'POST',credentials:'same-origin',cache:'no-store',body:body}).then(function(r){
      return r.json().catch(function(){return {};}).then(function(j){if(!r.ok||!j.ok)throw new Error(j.error||j.why||'');return j;});
    });
  }
  /* 서버가 말한 까닭, 못 들었으면 빈 글 */
  function why(e){return e instanceof TypeError?'':e.message;}
  /* 고침이 적힌 뒤 — 새 몸으로 갈고 `at()` 이 낸 자리에 선다. 새 몸만 못 받았으면 화면째 다시 읽는다 */
  function renew(undo,keep,at){
    return get(pm().getAttribute('data-pm-frag')+'&undo='+encodeURIComponent(undo)).then(function(html){
      busy=false;put(html,keep);mark(undo);
      (at()||one('.pm-why',pm())||one('[data-pm-open]',pm())||pm()).focus();
    },function(){location.replace(undoUrl(undo));});
  }
  function send(b){
    if(busy)return;
    var root=pm(),kind=b.getAttribute('data-pm-fix'),undo=b.getAttribute('data-undo'),key=b.getAttribute('data-key'),f=b.closest('form');
    var home=f?'edit:'+f.elements.cid.value:'';      /* 고객 판의 「다시 넣기」는 그 고객의 줄로 돌아간다 */
    busy=true;shutAny();root.setAttribute('aria-busy','true');say('');
    post(WDB+'/assist/meet/fix',{id:root.getAttribute('data-id'),kind:kind,key:key,to:b.getAttribute('data-to')}).then(function(){
      return renew(undo,kind==='meeting',function(){return home?byAttr('data-pm-open',home):kind==='meeting'?(undo?byAttr('data-pm-fix','meeting'):one('.pm-ib',pm())):byAttr('data-pm-row',key);});
    },function(e){
      busy=false;root.removeAttribute('aria-busy');say('고치지 못했다. '+(why(e)||'관제소가 답하지 않았다'));
    });
  }
  /* 못 고친 까닭 — 다음에 고칠 때까지 고객 줄 바로 아래에 남는다 */
  function say(text){
    var old=one('[data-pm-say]',pm()),p;
    if(old)old.remove();
    if(!text)return;
    p=D.createElement('p');p.className='card pm-card pm-flat pm-bad';p.setAttribute('role','alert');p.setAttribute('data-pm-say','');p.textContent=text;
    one('.pm-whyat,.pm-lead',pm()).after(p);p.scrollIntoView({block:'nearest'});
  }
  function put(html,keep){
    var on=keep?all('[data-pm-fold][aria-expanded=true]',pm()).map(function(b){return b.getAttribute('aria-controls');}):[];
    pm().outerHTML=html;
    all('[data-pm-fold]',pm()).forEach(function(b){if(on.indexOf(b.getAttribute('aria-controls'))>=0)toggle(b);});
    mail();
  }
  function undoUrl(undo){var url=pm().getAttribute('data-url');return url+(undo?(url.indexOf('?')<0?'?':'&')+'undo='+encodeURIComponent(undo):'');}
  /* 주소에 되돌리기 자리를 남긴다. 닫힌 시트가 제 기록 칸을 걷는 중이면 그 뒤에 — 먼저 적으면 걷히는 칸에 적힌다 */
  function mark(undo){
    var done=false,url=undoUrl(undo);
    function go(){if(!done){done=true;history.replaceState(history.state,'',url);}}
    if(!(history.state&&history.state.esqSheet)){go();return;}
    W.addEventListener('popstate',function(){setTimeout(go,0);},{once:true});
    setTimeout(go,1000);
  }
  function toggle(b){
    var on=b.getAttribute('aria-expanded')!=='true',word=b.firstElementChild,was=word.textContent;
    b.setAttribute('aria-expanded',String(on));D.getElementById(b.getAttribute('aria-controls')).hidden=!on;
    word.textContent=b.getAttribute('data-less');b.setAttribute('data-less',was);
  }

  /* ── 고객 이름 ── 칩과 더하기는 `web/nameform.js` 가 한다 */
  var ready=wdNameForm.ready,no=wdNameForm.no;
  /* 저장 — 더하기를 안 누르고 남긴 이름도 함께 보낸다. 거절당하면 판과 쓰던 글을 그대로 두고 까닭만 세운다 */
  function save(f){
    if(busy)return;
    busy=true;no(f,'');f.setAttribute('aria-busy','true');
    post(WDB+'/assist/meet/names',wdNameForm.values(f)).then(function(j){
      if(W.wdKeep)wdKeep.done(f);
      shutAny();
      return renew('',false,function(){return byAttr('data-pm-open','edit:'+j.id);});
    },function(e){busy=false;f.removeAttribute('aria-busy');no(f,why(e)||'저장하지 못했다. 관제소가 답하지 않았다');});
  }
  /* 고객 빼기는 한 번 더 눌러야 한다. 다른 데로 가면 도로 선다 */
  function drop(b){
    var f=b.closest('form');
    if(!wdNameForm.sure(b))return;
    if(busy)return;
    busy=true;no(f,'');
    post(WDB+'/assist/meet/names/delete',{cid:f.elements.cid.value}).then(function(){
      if(W.wdKeep)wdKeep.del(f.getAttribute('data-draft'));
      shutAny();
      return renew('',false,function(){return byAttr('data-pm-open','edit:0');});
    },function(e){busy=false;no(f,why(e)||'빼지 못했다. 관제소가 답하지 않았다');});
  }

  /* ── 메일 ── */
  /* `old` 는 다시 받기 전의 카드 — 관제소가 답하지 않으면 읽던 메일을 도로 세운다 */
  function mail(old){
    var card=one('[data-pm-mail=load]',pm());
    if(!card)return;
    get(WDB+'/fragment/premeet-mail?id='+encodeURIComponent(pm().getAttribute('data-id'))).then(function(html){
      if(!card.isConnected)return;
      var had=D.activeElement===card,next;
      card.insertAdjacentHTML('afterend',html);next=card.nextElementSibling;card.remove();
      if(had)stand(one('[data-pact=mail]',next),next);
    }).catch(function(){
      if(!card.isConnected)return;
      var said=one('div.pm-fail',card),had=D.activeElement===card,head=old&&one('.pm-sh',old);
      said.hidden=false;
      if(head){
        all('.pm-fail',old).forEach(function(x){x.remove();});
        head.after(said);card.replaceWith(old);
      }else one('p.pm-fail',card).remove();
      if(had)one('[data-pm-mailgo]',said).focus();
    });
  }
  /* 폰은 카드의 「다시 받기」가 없다 — 그때는 카드에 선다 */
  function stand(btn,box){
    if(!btn||!btn.getClientRects().length){btn=box;box.tabIndex=-1;}
    btn.focus({preventScroll:true});
  }
  function again(){
    var card=one('[data-pm-mail]',pm()),had=card.contains(D.activeElement),wait=D.importNode(one('[data-pm-wait]',pm()).content,true).firstElementChild;
    card.replaceWith(wait);
    if(had)stand(null,wait);
    mail(card);
  }

  D.addEventListener('click',function(e){
    var t=e.target,b=t.closest&&t.closest('[data-pm-open],[data-pm-fix],[data-pm-shut],[data-pm-fold],[data-pm-mailgo],[data-pm-reload],[data-pm-tab],[data-pm-names],[data-pm-drop]');
    if(pop&&!pop.stay&&!pop.el.contains(t)&&!pop.btn.contains(t))shut();
    if(!b)return;
    if(b.hasAttribute('data-pm-open')){if(pop&&pop.btn===b)shut(true);else open(b);}
    else if(b.hasAttribute('data-pm-fix'))send(b);
    else if(b.hasAttribute('data-pm-shut'))shutAny();
    else if(b.hasAttribute('data-pm-fold'))toggle(b);
    else if(b.hasAttribute('data-pm-mailgo'))again();
    else if(b.hasAttribute('data-pm-tab'))tab(b.getAttribute('data-pm-tab'));
    else if(b.hasAttribute('data-pm-drop'))drop(b);
    else if(b.hasAttribute('data-pm-names')){
      if(!pm().hasAttribute('data-tab'))return;      /* 다른 화면에서는 그리로 가는 링크다 */
      e.preventDefault();shutAny();tab('names');one('[data-pact=pm-new]',pm()).focus();
    }
    else location.reload();
  });
  D.addEventListener('input',function(e){if(e.target.matches('[data-pm-q]'))filter(e.target);});
  D.addEventListener('submit',function(e){if(e.target.matches('[data-pm-name]')){e.preventDefault();save(e.target);}});
  D.addEventListener('focusin',function(e){if(pop&&!pop.stay&&!pop.el.contains(e.target)&&e.target!==pop.btn)shut();});      /* Tab 으로 판을 나갔다 */
  W.addEventListener('keydown',function(e){if(pop&&W._kb0&&_kb0.takeEsc(e))shut(true);},true);
  /* 폰 — 회의록 줄을 길게 누르면 「더 보기」와 같은 시트다 */
  if(W.esqSwipe)esqSwipe.detail('#pm','[data-pm-long]',{tap:'hold',lift:function(row,finger){
    esqFeel.buzz();open(byAttr('data-pm-open',row.getAttribute('data-pm-long')),finger);return true;
  }});

  if(/[?&]fresh=1/.test(location.search))mark(new URLSearchParams(location.search).get('undo')||'');      /* 새로 읽을 때마다 메일을 받지 않게 */
  if(location.hash==='#pick'&&one('.pm-why',pm())){      /* 비서의 「고객 고르기」 — 셸의 시트(web/sheet.js)가 이 스크립트보다 늦게 선다 */
    history.replaceState(history.state,'',location.pathname+location.search);
    D.addEventListener('DOMContentLoaded',function(){open(one('.pm-why',pm()));});
  }
  mail();
})();
