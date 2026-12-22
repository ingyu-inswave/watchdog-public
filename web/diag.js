(function(){
  /* 이슈 진단(이슈 #20018 판 3) — 이슈 상세의 머리 줄(`.nx-line`)과 이슈 목록 시트·판의 진단 조각(`.dgn`, `/issues/N/diag?on=flow`)이 같이 쓴다.
     듣기는 document 에 위임하고 새로 끼운 뿌리는 MutationObserver 가 잡는다 — 조각을 끼우는 쪽은 innerHTML 만 하면 된다.
     서버 마크업의 손잡이:
       [data-dg="N"]        뿌리. 다시 받을 주소 `data-src`, 아직 다 모르면 `data-frag`, 갈래 `data-dgk`
       details.dg-d         근거. 사람이 펴고 접은 것을 기억해 조각이 바뀌고 쪽을 다시 읽어도 지킨다(같은 탭)
       form[data-dg-do]     close(끝난 방식 `name=end`) · unhold — `fmt=json` 으로 보낸다
       [data-dg-foot="N"]   시트 조각의 바닥 단추 묶음. 뿌리 밖으로 옮겨도 되고, 옮겨 두면 조각이 바뀔 때 그 자리에서 함께 바뀐다
       [data-dg-btn]        상세 머리의 「완료」 뿌리(이슈 #20074) — 다시 받을 주소가 없고, 한 일 글은 진단 줄에 맡기고 닫힌 동안 제 단추를 숨긴다
       [data-dg-go="N"]     닫기 단추. `form=` 으로 폼을 가리키므로 뿌리 밖(시트 바닥)에 있어도 된다. [data-dg-hint="N"] 은 옆 한 줄
     닫으면 「완료로 닫았다 · 취소」가 뿌리 안에 남고 쪽을 다시 읽으면 사라진다. 취소 값은 서버가 준 `undo` 를 그대로 되보낸다.
     한 일은 document 의 `wd:diag` 이벤트({iid, ok, said, undo})로도 알린다 — 목록을 든 화면이 행을 다시 받는다.
     머리 「완료」를 떠 있는 메뉴 「이 화면」 칸으로 눌렀으면(폰은 머리 단추가 걷혀 그려지지 않는다, 이슈 #20111 판 4 결정 47) 한 일을 아래
     알림 줄에도 낸다 — 취소가 있으면 10초 「되돌리기」이고, 누르면 진단 줄 「취소」와 같은 길이다.
     스크립트가 없으면 폼이 보통으로 나간다(안 고르면 `required` 가 막는다). */
  if(window.wdDiag)return;
  var WORD={'완료':'완료로','절단':'절단으로','인계':'인계로'},WAITS=[0,1000,2000,4000,8000,16000];
  var pick={},note={},tries={},busy={},seq={},gen={},shut={},cell={},own={},GUARD_MS=1000,UNDO_MS=10000,SAY_MS=4000;
  function ss(k,v){try{if(v===undefined)return sessionStorage.getItem(k);sessionStorage.setItem(k,v);}catch(e){}return null;}
  function idOf(el){return el.getAttribute('data-dg');}
  function roots(n){return [].slice.call(document.querySelectorAll('[data-dg'+(n?'="'+n+'"':'')+']'));}

  /* ── 펴 둔 것 · 고른 것 ── */
  /* 편 것은 갈래가 바뀌어도 편 채로, 접은 것은 같은 갈래일 때만 접는다 — 새로 어긋난 이슈는 다시 펴져 있어야 한다 */
  var code=location.hash==='#code';      /* 주소로 온 「코드」 줄 — 사람이 접기 전까지 접은 기억보다 앞선다(이슈 #20621) */
  function fold(root){
    var d=root.querySelector('details.dg-d'),v=d&&ss('dg:'+idOf(root));
    if(d&&code&&d.querySelector('#code')){d.open=true;return;}
    if(!v)return;
    if(v==='1')d.open=true;
    else if(v==='0:'+root.getAttribute('data-dgk'))d.open=false;
  }
  window.addEventListener('hashchange',function(){code=location.hash==='#code';if(code)roots().forEach(fold);});
  document.addEventListener('click',function(e){
    var s=e.target.closest&&e.target.closest('summary.dg-t');if(!s||e.defaultPrevented)return;
    var r=s.closest('[data-dg]');if(!r)return;
    code=false;
    ss('dg:'+idOf(r),s.parentNode.open?'0:'+r.getAttribute('data-dgk'):'1');      /* 눌러서 바뀌기 전 값이다 */
  });
  /* 고른 방식에 단추 글·「누르면 바뀌는 것」을 맞추고, 고르기 전에는 단추를 잠근다 */
  function sync(form){
    if(!form.querySelector('input[type=radio][name=end]'))return;      /* 방식이 정해진 폼(머리 「완료」)은 고를 것이 없다 — 진단 줄 단추를 잠그지 않는다 */
    var root=form.closest('[data-dg]'),n=root&&idOf(root),c=form.querySelector('input[name=end]:checked'),v=c?c.value:'';
    var to=form.querySelector('[data-dg-to]');if(to)to.textContent=v?'닫힘('+v+')':'닫힘';
    [].forEach.call(document.querySelectorAll('[data-dg-go="'+n+'"]'),function(b){
      b.disabled=!v||!!busy[n];
      var l=b.querySelector('[data-dg-lab]');if(l)l.textContent=v?WORD[v]+' 닫기':'닫기';
    });
    [].forEach.call(document.querySelectorAll('[data-dg-hint="'+n+'"]'),function(h){h.hidden=!!v;});
  }
  document.addEventListener('change',function(e){
    var i=e.target;if(!i.matches||!i.matches('form[data-dg-do=close] input[name=end]'))return;
    pick[idOf(i.closest('[data-dg]'))]=i.value;sync(i.form);
  });

  /* ── 한 일 알림 ── */
  /* 취소나 거절 글이 서 있는 동안은 화면이 스스로 다시 읽지 않는다(`data-fresh-hold`, web/fresh.js) — 읽으면 그 글이 사라진다.
     시트 조각(`.dgn`)은 붙들지 않는다 — 지금 화면은 목록 조각만 다시 받고 열린 판은 web/rowpanel.js 가 지킨다 */
  /* 다시 받을 주소가 있는 뿌리(진단 줄·시트 조각) — 상세 머리의 「완료」(`[data-dg-btn]`, 이슈 #20074)는 주소 없이 진단 줄보다 앞에 선다 */
  function fed(n){return roots(n).filter(function(r){return r.hasAttribute('data-src');})[0];}
  function paint(root){
    var n=idOf(root),x=note[n],old=root.querySelector('.dg-note');
    if(old)old.remove();
    /* 머리 단추 뿌리: 닫혀 취소를 기다리는 동안 단추를 숨기고, 한 일 글은 진단 줄이 있으면 그쪽에만 선다(「취소」가 두 벌 서지 않게) */
    if(root.hasAttribute('data-dg-btn')){
      var bf=root.querySelector('form');if(bf)bf.hidden=!!(x&&x.undo);
      if(fed(n))return;
    }
    if(!x)return;
    var p=document.createElement('div');
    p.className='dg-note'+(x.bad?' bad':'');p.setAttribute('role',x.bad?'alert':'status');
    if((x.bad||x.undo)&&!root.matches('.dgn'))p.setAttribute('data-fresh-hold','');
    p.innerHTML='<span class="msr" aria-hidden="true">'+(x.bad?'priority_high':'check')+'</span><span class="t"></span>';
    p.querySelector('.t').textContent=x.said;
    if(x.undo){
      var b=document.createElement('button');b.type='button';b.className='btn sm ghost nx-b';b.setAttribute('data-dg-undo',n);
      b.disabled=!!busy[n];b.innerHTML='<span class="msr" aria-hidden="true">undo</span> 취소';p.appendChild(b);
    }
    if(root.matches('.dgn'))root.querySelector('.dg-c').after(p);else root.appendChild(p);      /* 시트는 긴 근거가 편 채라 결론 바로 아래 */
  }

  /* 시트가 바닥 자리로 옮겨 둔 단추(`data-dg-foot`)는 새 조각의 것으로 바꾼다 — 낡은 단추가 남으면 닫힌 이슈에 닫기가 선다 */
  function foot(root){
    var n=idOf(root),sel='[data-dg-foot="'+n+'"]',mine=root.querySelector(sel);
    var out=[].filter.call(document.querySelectorAll(sel),function(x){return !x.closest('[data-dg="'+n+'"]');})[0];
    if(out&&mine)out.replaceWith(mine);
  }

  function apply(root){
    fold(root);foot(root);
    var f=root.querySelector('form[data-dg-do=close]'),n=idOf(root);
    if(f){
      var i=pick[n]&&f.querySelector('input[name=end][value="'+pick[n]+'"]');if(i)i.checked=true;
      sync(f);
    }
    paint(root);
  }

  /* ── 다시 받기 ── */
  /* 아직 다 모르는 답(`data-frag`)이면 1·2·4·8·16초 뒤 이어 받는다 — 닫은 직후에는 세션 목록을 새로 모으는 중이다. 이미 채워진
     줄은 「확인 중」으로 바꾸지 않고 둔 채 기다린다 */
  /* 받는 중에 또 다시 받기를 부르면(`again`) 앞 답은 버린다 — 늦게 온 「끝났다」가 취소한 뒤의 줄을 덮는다 */
  function load(n,url,k,keep,g){
    if(g===undefined)g=gen[n];
    return fetch(url,{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok)throw new Error(r.status);return r.text();
    }).then(function(h){
      if(g!==gen[n])return;
      var t=document.createElement('template');t.innerHTML=h;
      var nw=t.content.firstElementChild,root=fed(n);if(!nw||!root)return;
      var more=nw.getAttribute('data-frag'),i=k+1;
      if(more&&nw.matches('.none')&&keep&&i<WAITS.length)
        return new Promise(function(ok){setTimeout(ok,WAITS[i]);}).then(function(){if(g===gen[n])return load(n,more,i,keep,g);});
      tries[n]=i;
      swap(root,nw);
    }).catch(function(){});
  }
  function swap(root,nw){
    var a=document.activeElement,had=root.contains(a),sel=!had?'':a.matches('summary.dg-t')?'summary.dg-t':
      a.matches('input[name=end]')?'input[name=end][value="'+a.value+'"]':'';
    var fk=had&&!sel&&window._focusKeep&&window._focusKeep.key(root);
    nw._dg=1;root.replaceWith(nw);apply(nw);follow(nw);      /* 아래 관찰자가 또 그리면 초점이 풀린다 */
    if(sel){var el=nw.querySelector(sel);if(el)el.focus({preventScroll:true});}
    else if(fk)window._focusKeep.restore(nw,fk);
    else if(had)focusIn(nw);
  }
  function focusIn(root){
    var u=root.querySelector('[data-dg-undo]')||root;
    if(u===root&&!root.hasAttribute('tabindex'))root.tabIndex=-1;
    u.focus({preventScroll:true});
  }
  function follow(root){
    var url=root.getAttribute('data-frag'),n=idOf(root),k=tries[n]||0;
    if(!url||k>=WAITS.length)return;
    setTimeout(function(){if(root.isConnected)load(n,url,k,false);},WAITS[k]);
  }
  function again(n){
    var root=fed(n),src=root&&root.getAttribute('data-src');
    tries[n]=0;gen[n]=(gen[n]||0)+1;
    return src?load(n,src,0,true):Promise.resolve();
  }

  /* ── 보내기 ── */
  function post(url,fd){
    return fetch(url,{method:'POST',credentials:'same-origin',body:new URLSearchParams(fd)}).then(function(r){return r.json();});
  }
  /* 화면 신선도 표(이슈 #20299) — 보내기를 잠글 때 받고, 상세 머리를 다시 그리면(head) 그 쪽과 함께 돌려준다. 다른 화면이나 실패면 그냥 푼다 */
  function ticket(n){
    if(own[n])fresh(own[n],null);
    own[n]=window.wdFresh&&wdFresh.mine?wdFresh.mine():null;
  }
  function fresh(t,doc){if(t&&window.wdFresh&&wdFresh.adopt)wdFresh.adopt(t,doc);}
  function lock(n,on){
    if(on)ticket(n);
    busy[n]=on;if(on)seq[n]=(seq[n]||0)+1;
    roots(n).forEach(function(r){
      if(on&&!r.matches('.dgn'))r.setAttribute('data-fresh-hold','');else r.removeAttribute('data-fresh-hold');
      [].forEach.call(r.querySelectorAll('form[data-dg-do=unhold] button,[data-dg-undo]'),function(b){b.disabled=on;});
      var f=r.querySelector('form[data-dg-do=close]');if(f)sync(f);
    });
  }
  function done(n,j,url,token){
    note[n]=j.ok?{said:j.said,undo:j.undo||null,url:url,token:token}:{said:j.said,bad:true};
    if(j.ok)delete pick[n];
    shut[n]=j.ok&&j.undo?Date.now():0;
    busy[n]=false;
    /* 머리 「완료」 폼의 `was` 를 지금 상태로 — 진단 줄로 보류를 풀거나 닫은 뒤 머리로 누르면 그새 바뀌었다고 거절된다(머지 전 리뷰) */
    if(j.ok&&j.state)[].forEach.call(document.querySelectorAll('[data-dg="'+n+'"][data-dg-btn] input[name=was]'),function(w){w.value=j.state;});
    roots(n).forEach(paint);
    var t=own[n];delete own[n];
    if(!(j.ok&&head(n,t)))fresh(t,null);
    if(cell[n])tell(n,j);
    /* 누른 단추는 잠기며 초점을 놓는다 — 키보드로 이어 취소할 수 있게 한 일 자리로 옮긴다 */
    var a=document.activeElement,r0=fed(n)||roots(n)[0];if(r0&&(!a||a===document.body||a.disabled||(a.closest&&a.closest('[hidden]'))))focusIn(r0);      /* 숨긴 머리 단추에 남은 초점도 옮긴다 */
    var q=seq[n],fin=function(){if(q===seq[n])lock(n,false);};      /* 그새 취소를 눌렀으면 그쪽이 푼다 */
    document.dispatchEvent(new CustomEvent('wd:diag',{detail:{iid:+n,ok:!!j.ok,said:j.said,undo:!!j.undo}}));
    return again(n).then(fin,fin);
  }
  /* 이 이슈의 상세 화면이면 상태가 서는 자리 — 꼬리 줄과 설정 칸의 상태 값·고르기 — 를 서버가 다시 그린 것으로 바꾼다(이슈 #20144).
     머리 「완료」·진단 줄 닫기·보류 풀기·취소가 다 여기를 지난다. 바꾸기는 설정 시트와 같은 `wdParts.redraw`(web/repopick.js)다.
     설정의 다른 줄은 친 글이 있을 수 있어 두고, 진단 줄은 again 이 받는다. 어느 이슈의 상세인지는 상태 줄 폼 주소로 가린다 */
  var HEAD=['tail','state-v','state'];
  function head(n,t){
    var f=document.querySelector('#iset form[data-rk-part="state"]'),m=f&&/\/issues\/(\d+)\/set$/.exec(f.getAttribute('action')||'');
    if(!(m&&m[1]===String(n)&&window.wdParts))return false;
    wdParts.redraw(HEAD,t);return true;
  }
  /* 칸으로 누른 머리 「완료」의 아래 알림 줄(web/swipe.js 토스트 — 화면에 하나) */
  function tell(n,j){
    var say=window.nxToast||(window.esqSwipe&&esqSwipe.toast);if(!say)return;
    var u=j.ok&&j.undo;
    say(j.said,u?function(){undo(n);}:null,0,null,u?UNDO_MS:SAY_MS);
  }
  var LOST='보냈는지 모른다 — 아래가 지금 상태다. 그대로면 다시 누른다';
  document.addEventListener('submit',function(e){
    var f=e.target;if(e.defaultPrevented||!f.matches||!f.matches('form[data-dg-do]')||!window.fetch)return;
    var root=f.closest('[data-dg]'),n=root&&idOf(root);if(!n)return;
    e.preventDefault();if(busy[n])return;
    var fd=new FormData(f);fd.set('fmt','json');
    /* 그려지지 않은 머리 단추가 제출됐다 — 「이 화면」 칸이 대신 누른 것이다 */
    var sb=e.submitter||f.querySelector('button[type=submit]');
    cell[n]=root.hasAttribute('data-dg-btn')&&!!sb&&!sb.getClientRects().length;
    lock(n,true);
    post(f.action,fd).then(function(j){
      if(j.page){lock(n,false);f.submit();return;}          /* 판 밖 등록 경고는 화면으로 거친다 */
      return done(n,j,f.action,fd.get('token'));
    },function(){return done(n,{ok:false,said:LOST});});
  });
  /* 길게 누른 Enter·Space 는 새로 초점을 받은 「취소」를 누르지 않는다 */
  document.addEventListener('keydown',function(e){
    if(e.repeat&&(e.key==='Enter'||e.key===' ')&&e.target.closest&&e.target.closest('[data-dg-undo]'))e.preventDefault();
  });
  document.addEventListener('click',function(e){
    var t=e.target.closest&&e.target.closest('[data-dg-undo],a[data-dg-again]');if(!t||e.button||e.metaKey||e.ctrlKey||e.shiftKey)return;
    if(t.matches('a')){
      var r=t.closest('[data-dg]');if(!r)return;
      e.preventDefault();if(t.getAttribute('aria-disabled')==='true')return;
      t.setAttribute('aria-disabled','true');again(idOf(r)).then(function(){if(t.isConnected)t.removeAttribute('aria-disabled');});
      return;
    }
    var n=t.getAttribute('data-dg-undo'),x=note[n];if(!x||!x.undo||busy[n])return;
    if(!e.detail&&Date.now()-(shut[n]||0)<GUARD_MS)return;      /* 닫기에 두 번 친 Enter — 초점이 「취소」로 와 있어 방금 닫은 것을 푼다 */
    undo(n);
  });
  function undo(n){
    var x=note[n];if(!x||!x.undo||busy[n])return;
    var fd=new FormData();
    Object.keys(x.undo).forEach(function(k){fd.set(k,x.undo[k]);});
    fd.set('token',x.token);fd.set('fmt','json');
    lock(n,true);
    post(x.url,fd).then(function(j){return done(n,j,x.url,x.token);},function(){return done(n,{ok:false,said:LOST});});
  }

  /* ── 끼워진 조각 ── */
  roots().forEach(function(r){if(r.hasAttribute('data-frag'))tries[idOf(r)]=1;apply(r);});      /* 첫 그림의 data-frag 는 web/frag.js 가 받는다 */
  if(window.MutationObserver)new MutationObserver(function(ms){
    ms.forEach(function(m){[].forEach.call(m.addedNodes,function(x){
      if(x.nodeType!==1)return;
      (x.matches('[data-dg]')?[x]:[].slice.call(x.querySelectorAll('[data-dg]'))).forEach(function(r){
        if(r._dg)return;r._dg=1;apply(r);follow(r);
      });
    });});
  }).observe(document.documentElement,{childList:true,subtree:true});
  /* 조각을 새로 여는 쪽(시트·판)이 부른다 — 앞에 열었을 때의 알림과 고른 방식을 새 조각에 잇지 않는다. 보내는 중인 것은 둔다 */
  function forget(n){if(busy[n])return;delete note[n];delete pick[n];tries[n]=0;}
  /* 이 이슈에 한 일을 밖(예약 창 web/resv.js)에서 했다 — j 는 `{ok, said}`. 닫기와 똑같이 남기고 다시 받는다 */
  window.wdDiag={apply:apply,again:again,forget:forget,said:function(n,j){cell[n]=false;lock(n,true);return done(n,j);}};
})();
