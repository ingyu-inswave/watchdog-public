/* 이슈의 저장소 고르기(이슈 #20028 판 2, 결정 26) — `repo_pick.form` 이 그린 폼(`form[data-repo-pick]`)에 붙는다. 스크립트가 없으면 라디오와
   단추가 있는 폼 그대로 보내고 302 로 돌아온다.
   - 행을 누르면 바로 보낸다. 화살표 키는 옮길 때마다 값이 바뀌므로 보내지 않고 단추를 세운다(`rk-keyed`) — Enter 나 그 단추가 보낸다.
   - 되면 시트(`[data-sheet-target]` 이 `:target` 일 때)를 닫고 `[data-rk-part="<이름>"]` 자리를 서버가 다시 그린 것으로 바꾼 뒤 알림과
     「되돌리기」 10초를 낸다. 저장소 값을 보이는 자리마다 그 표지를 단다 — 값이 바뀌어도 자리 자체는 늘 있어야 한다(안이 비는 것은 된다).
   - 안 되면 라디오를 앞 값(서버가 그린 값)으로 돌리고 까닭을 말한다.
   - 데스크톱(1000px 이상)은 시트 대신 설정 칸의 줄을 쓴다. 「바꾸기」와 시트 주소(`#irepo`)가 그 줄(`#irepo-row`)을 편다.
   - 다른 화면이 바꾸고 보낸 길이면 서버가 숨은 칸(`[data-rk-moved]`, `repo_pick.moved_note`)을 싣고 여기서 같은 알림을 낸다.
   - 보내는 동안과 「되돌리기」가 서 있는 동안 화면 스스로 다시 받기를 미룬다(`wdFresh.hold`) — 내 저장이 부른 새로 고침이 알림을 걷는다.
   알림은 밀기 엔진(`SWIPE_JS`) 하나다. 주소는 폼과 지금 주소에서 읽는다.
   다시 그리기는 `window.wdParts.redraw(이름들)` 로 내놓는다 — 설정 시트(web/idhead.js)가 고친 줄만 바꿀 때 쓴다. 이름을 안 주면 저장소 값이
   보이는 자리(`OWN`)만이다: 설정의 다른 줄도 표지를 달고 있어, 다 바꾸면 거기 친 값이 지워진다. 되면 true 로 풀린다. */
(function(){
  if(window._rk||!window.fetch||!window.URLSearchParams)return;window._rk=1;
  var UNDO_MS=10000,SAY_MS=4000,WAIT_MS=30000,FAIL='저장소를 바꾸지 못했다. 다시 고른다',NOUNDO='되돌리지 못했다',keyed=false;
  var OWN=['tail','line','fold','promote','sheet','row','row-v','tags','tags-v','edit-tags'];

  /* 답 → {ok, say, undo}. `undo` 는 되돌리기가 보낼 키(빈 글은 「안 고름」)이고 바뀐 것이 없으면 null */
  function outcome(d,fail){
    if(!d||!d.ok)return {ok:false,say:(d&&d.toast)||fail,undo:null};
    return {ok:true,say:d.toast||'',undo:d.changed?d.prev:null};
  }
  /* 고르기를 끝낸다 — 저장됐으면 고른 값이 이제 앞 값이고, 아니면 앞 값으로 돌린다 */
  function settle(form,saved){
    [].forEach.call(form.querySelectorAll('input[type=radio]'),function(r){
      if(saved)r.defaultChecked=r.checked;else r.checked=r.defaultChecked;
    });
    form.classList.remove('rk-keyed');form.removeAttribute('aria-busy');
  }
  /* `doc` 의 `names` 자리마다 `fresh` 의 같은 이름으로 바꾼다. 초점이 그 안의 라디오에 있었으면 새 목록의 고른 행으로, 가로로 민 칩 줄은 그 자리로.
     늦게 받는 조각(`data-frag`)이 든 자리는 첫 화면에서만 채우므로(web/frag.js) 여기서 부른다 */
  function swap(doc,fresh,names){
    var got={};
    [].forEach.call(fresh.querySelectorAll('[data-rk-part]'),function(n){got[n.getAttribute('data-rk-part')]=n;});
    [].forEach.call(doc.querySelectorAll('[data-rk-part]'),function(o){
      var n=got[o.getAttribute('data-rk-part')],a=doc.activeElement,on=a&&a.type==='radio'&&o.contains(a),x=o.scrollLeft;
      if(!n||names.indexOf(o.getAttribute('data-rk-part'))<0)return;
      n=doc.importNode(n,true);
      /* 저장이 세션 목록 캐시를 지워 머리 줄이 「확인 중」으로 온다 — 있던 줄을 두고 저장소 칸만 바꾼 뒤 다 지어지면 통째로 받는다 */
      if(n.hasAttribute('data-refetch')&&!o.hasAttribute('data-refetch')&&window.nxRefetch){
        a=o.querySelector('.rk-where');x=n.querySelector('.rk-where');
        if(a&&x){a.replaceWith(x);nxRefetch(o);return;}
      }
      o.replaceWith(n);
      if(x)n.scrollLeft=x;
      if(on){a=n.querySelector('input:checked');if(a)a.focus({preventScroll:true});}
      if(n.hasAttribute('data-frag')&&window.nxRefetch)nxRefetch(n);
    });
  }
  document.documentElement.classList.add('rk-js');
  function toast(text,undo,ms){
    var say=window.nxToast||(window.esqSwipe&&esqSwipe.toast);
    if(text&&say)say(text,undo,0,null,ms);
  }
  function hold(ms){if(window.wdFresh&&wdFresh.hold)wdFresh.hold(ms);}
  function post(action,body){
    var ctl=window.AbortController?new AbortController():null,t=ctl&&setTimeout(function(){ctl.abort();},WAIT_MS);
    return fetch(action,{method:'POST',body:body,credentials:'same-origin',cache:'no-store',headers:{Accept:'application/json'},
      signal:ctl?ctl.signal:undefined}).then(function(r){return r.json();}).then(null,function(){return null;})
      .then(function(d){clearTimeout(t);return d;});
  }
  function redraw(names){
    return fetch(location.pathname+location.search,{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok)throw new Error(r.status);return r.text();
    }).then(function(h){swap(document,new DOMParser().parseFromString(h,'text/html'),names||OWN);return true;}).catch(function(){return false;});
  }
  window.wdParts={redraw:redraw,own:OWN};
  function close(form){
    var s=form.closest('[data-sheet-target]');
    if(s&&s.matches(':target'))location.replace('#_');
  }
  function undoer(action,token,key){
    return function(){
      hold(WAIT_MS);
      post(action,new URLSearchParams({token:token,key:key,undo:'1'})).then(function(d){
        var r=outcome(d,NOUNDO);
        return (r.ok?redraw():Promise.resolve()).then(function(){hold(0);toast(r.say);});
      });
    };
  }
  function send(form){
    if(form.getAttribute('aria-busy')==='true')return;
    var action=form.getAttribute('action'),body=new URLSearchParams(new FormData(form));
    form.setAttribute('aria-busy','true');hold(WAIT_MS);
    post(action,body).then(function(d){
      var r=outcome(d,FAIL);
      settle(form,r.ok);
      if(!r.ok){hold(0);toast(r.say);return;}
      close(form);
      if(r.undo===null){hold(0);return;}
      return redraw().then(function(){hold(UNDO_MS);toast(r.say,undoer(action,body.get('token'),r.undo));});
    });
  }
  function mine(el){return el&&el.closest?el.closest('form[data-repo-pick]'):null;}
  document.addEventListener('keydown',function(e){keyed=/^Arrow/.test(e.key||'');},true);
  document.addEventListener('pointerdown',function(){keyed=false;},true);
  document.addEventListener('change',function(e){
    var f=mine(e.target);if(!f||e.target.type!=='radio')return;
    if(keyed)f.classList.add('rk-keyed');else send(f);
  });
  document.addEventListener('submit',function(e){
    if(e.defaultPrevented||!mine(e.target))return;
    e.preventDefault();send(e.target);
  });

  /* 설정 칸의 줄을 편다 — 주소로 가면 브라우저가 그 줄을 화면 맨 위로 올려 띄우기 줄이 밀려나므로 조금만 굴린다. 스크립트가 없으면
     링크가 접힌 `details` 안을 가리켜 브라우저가 편다 */
  function side(){
    var r=document.getElementById('irepo-row'),d=r&&r.closest('details');
    if(!d)return false;
    d.open=true;d.scrollIntoView({block:'nearest'});
    var on=r.querySelector('input:checked:not(:disabled)')||r.querySelector('input:not(:disabled)');
    if(on)on.focus({preventScroll:true});
    return true;
  }
  function arrive(){
    if(location.hash==='#irepo'&&window.matchMedia&&matchMedia('(min-width:1000px)').matches&&side())
      history.replaceState(null,'',location.pathname+location.search);
  }
  document.addEventListener('click',function(e){
    if(!e.defaultPrevented&&e.target&&e.target.closest&&e.target.closest('a[href="#irepo-row"]')&&side())e.preventDefault();
  });
  window.addEventListener('hashchange',arrive);
  arrive();

  var moved=document.querySelector('[data-rk-moved]'),back=moved&&moved.getAttribute('data-undo');
  if(moved){
    moved.remove();
    if(back===null)toast(moved.getAttribute('data-rk-moved'),null,SAY_MS);
    else{hold(UNDO_MS);toast(moved.getAttribute('data-rk-moved'),undoer(moved.getAttribute('data-action'),moved.getAttribute('data-token'),back));}
  }
})();
