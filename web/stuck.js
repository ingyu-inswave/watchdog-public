/* stuck — 「막힌 이슈」 화면(이슈 #20795)의 단추. 짝은 stuck_page.py 와 web/stuck.css 다.

   폼 둘(띄우기 `form[data-launch]`, 앞 이슈 빼기 `form[data-sk-undep]`)을 화면을 떠나지 않고 보낸다. 받아졌으면 단추 자리에 결과 한 줄이 서고,
   거절이면 서버가 준 까닭이 서고 단추가 살아난다. 이 파일이 안 실리면 폼이 그대로 가서 이슈 상세로 간다.

   띄우기는 `fmt=json` 을 얹어 보내고 이번 누름의 결과를 JSON 으로 받는다(`issues.handle_session_press` — 떴다, 안 떴다, 경고부터 본다, 모른다). 이슈 머리
   줄의 글로는 가르지 않는다: 안 본 리포트처럼 다른 일이 머리를 차지하면 실패가 거기 없다. 선행은 돌려보냈으면 받아진 것이고 400 이면 거절이다
   (`issues.handle_dep`).

   다른 화면이나 세션이 이슈를 바꾸면 목록만 다시 받는다(web/fresh.js 의 `refresh` 자리). 누른 결과와 까닭, 보내는 중인 단추에는 `data-fresh-hold` 가
   붙어 저절로는 갈리지 않고 「새 변경 있음」 줄이 선다. 그 줄을 눌러 받아도 셋은 새 목록으로 옮긴다(`carry`) — 「다시 넣기」(되돌릴 길이 그 단추뿐이다),
   보내는 중인 단추, 받기를 건 뒤에 선 결과(새 목록은 그 전에 지은 것일 수 있다). 새 목록에도 있는 이슈면 그 줄의 단추 자리로, 없으면 맨 위 「방금 누른 것」으로. */
(function(){
  var D=document,W=window;
  if(W._stuck||!W.fetch||!W.URLSearchParams||!W.FormData||!W.DOMParser)return;
  W._stuck=1;
  /* 모른다는 글(LOST)은 답을 못 받았거나 답이 됐는지 말하지 않을 때만이다 */
  var LOST='보냈는지 모른다. 이슈를 열어 확인한다',OUT='로그인이 풀려 보내지 못했다. 화면을 다시 연다',
      OLD='화면이 오래돼 받지 않았다. 화면을 다시 연다',NO='받지 않았다. 이슈를 열어 확인한다';

  function fresh(){return W.wdFresh||{};}
  function squeeze(n){return n?(n.textContent||'').replace(/\s+/g,' ').trim():'';}
  /* 서버가 받지 않았다고 그린 화면의 까닭 한 줄 — 경고 상자의 글(제목은 뺀다). 돌려보낸 쪽의 경고 상자는 이 누름의 까닭이 아니다 */
  function reason(r){
    var a=r.moved?null:r.doc.querySelector('.alert'),b=a&&a.querySelector('b');
    if(b)b.remove();
    return squeeze(a);
  }
  /* 안 된 까닭 한 줄. 돌려보내지 않은 4xx 는 서버가 받지 않은 것이다 — 403 에 까닭 글이 없으면 쓰기 토큰이 낡았다(`console` 의 「토큰 불일치」) */
  function why(r){
    return r.out?OUT:reason(r)||(r.moved||r.code<400||r.code>499?LOST:r.code===403?OLD:NO);
  }
  /* 답에 실린 변경 번호를 `adopt` 가 읽는 꼴로 */
  function seqs(j){
    var n=D.createElement('i');
    n.setAttribute('data-fresh-boot',j.fresh[0]);n.setAttribute('data-fresh-seq',j.fresh[1]);
    return n;
  }
  /* late — 답이 온 때 화면의 목록이 이 쓰기를 못 담았나. 그러면 내 쓰기로 삼지 않아 「새 변경 있음」이 선다 */
  function post(f,over,late){
    var F=fresh(),t=F.mine?F.mine([+(/\/issues\/(\d+)\//.exec(f.action)||[])[1]]):null;
    function mine(doc){if(t)F.adopt(t,doc);}      /* 내가 바꾼 것은 「새 변경」이 아니다 — 결과가 그 줄에 선다 */
    var body=new URLSearchParams(new FormData(f));
    Object.keys(over||{}).forEach(function(k){body.set(k,over[k]);});
    return fetch(f.action,{method:'POST',body:body,credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(r.redirected&&W.wdKeep&&W.wdKeep.pure.away(r.url))return {out:true};
      return r.text().then(function(h){
        var j=null;
        if(/json/.test(r.headers.get('Content-Type')||''))try{j=JSON.parse(h);}catch(e){}
        return {code:r.status,moved:r.redirected,j:j,doc:new DOMParser().parseFromString(j?'':h||'','text/html')};
      });
    }).then(function(r){mine(late&&late()||r.out?null:r.j&&r.j.fresh?seqs(r.j):r.moved?r.doc:null);return r;},function(e){mine(null);throw e;});
  }
  function clear(at,what){[].slice.call(at.children).forEach(function(n){if(n.matches(what))n.remove();});}
  /* 빈 알림 자리를 먼저 세우고 글을 넣어야 화면 낭독기가 읽는다. at 은 단추 자리(`.sk-a`)나 뺀 일 하나의 자리(`.sk-did`)다 */
  var turn=0;                                 /* 결과와 받기의 앞뒤를 가르는 번호 */
  function say(at,text,cls,role){
    clear(at,cls==='sk-no'?'.sk-no':'.sk-no,.sk-done');      /* 거절이 이미 된 일의 글을 지우지 않는다 */
    var n=D.createElement(cls==='sk-no'?'p':'span');
    n.className=cls;n.setAttribute('role',role);n.setAttribute('data-fresh-hold','');n.tabIndex=-1;at.appendChild(n);n.textContent=text;
    at.closest('.sk-a')._turn=++turn;
    return n;
  }
  function refuse(box,text){say(box,text,'sk-no','alert');}
  function lock(b,text){
    if(text&&b.dataset.skWas===undefined){b.dataset.skWas=b.innerHTML;b.textContent=text;}
    b.disabled=!!text;
    if(text){b.setAttribute('aria-busy','true');b.setAttribute('data-fresh-hold','');}
    else{b.removeAttribute('aria-busy');b.removeAttribute('data-fresh-hold');if(b.dataset.skWas!==undefined){b.innerHTML=b.dataset.skWas;delete b.dataset.skWas;}}
  }
  function acts(box){return [].filter.call(box.children,function(n){return !n.matches('.sk-did');});}
  /* 단추와 도움말을 감춘다 — 감춘 것을 돌려준다 */
  function hide(box){return acts(box).map(function(n){n.hidden=true;return n;});}

  function launch(f,b,box){
    lock(b,'띄우는 중');
    if(W.esqFeel)W.esqFeel.buzz(W.esqFeel.K.buzz);
    return post(f,{fmt:'json'}).then(function(r){
      var j=r.j||{};
      if(j.how==='launched'||j.how==='queued'){      /* 뒤쪽은 API 자리를 기다리는 줄에 섰다 — 자리가 나면 저절로 뜬다 */
        lock(b,'');hide(box);
        say(box,j.said,'sk-done','status').focus({preventScroll:true});
        return;
      }
      /* 이 화면이 말하지 않은 경고가 새로 섰다 — 이슈 머리 줄에서 보고 다시 누른다. 폰 껍데기와 데스크톱 한 창은 이 문서를 살려 두니 단추부터 푼다 */
      if(j.how==='confirm'){lock(b,'');location.assign(j.loc);return;}
      back(b);
      refuse(box,j.said||why(r));
    },function(){back(b);refuse(box,LOST);});
  }
  function back(b){lock(b,'');b.focus({preventScroll:true});}

  /* 뺀 일 하나는 `.sk-did` 한 자리(결과 글과 「다시 넣기」)다 — 새 목록의 같은 줄로 통째로 옮길 수 있다 */
  function undep(f,b,box){
    lock(b,'빼는 중');
    return post(f).then(function(r){
      if(!r.moved||r.out||r.code!==200){back(b);refuse(box,why(r));return;}
      lock(b,'');
      var was=hide(box),d=D.createElement('div'),u=D.createElement('button');
      d.className='sk-did';d.setAttribute('data-did',f.getAttribute('data-did'));box.appendChild(d);
      say(d,f.getAttribute('data-said'),'sk-done','status');
      u.type='button';u.className='btn sm ghost nx-b sk-undo';u.textContent='다시 넣기';
      u.addEventListener('click',function(){redo(f,b,was,d,u);});
      d.appendChild(u);u.focus({preventScroll:true});
    },function(){back(b);refuse(box,LOST);});
  }
  /* 다시 넣으면 처음 단추가 선다. 새 목록으로 옮겨진 뒤면 그 줄의 단추는 뺀 뒤의 것이라 걷는다 */
  function redo(f,b,was,d,u){
    lock(u,'넣는 중');
    post(f,{op:'add'},function(){return !d.parentNode.contains(f)||!!d.closest('[data-sk-kept]');}).then(function(r){
      if(!r.moved||r.out||r.code!==200){back(u);refuse(d,why(r));return;}
      var box=d.parentNode,top;
      acts(box).forEach(function(n){if(was.indexOf(n)<0)n.remove();});
      top=box.firstChild;
      was.forEach(function(n){n.hidden=false;if(n.parentNode!==box)box.insertBefore(n,top);});
      d.remove();
      say(box,f.getAttribute('data-undone'),'sk-done','status');
      b.focus({preventScroll:true});
    },function(){back(u);refuse(d,LOST);});
  }

  /* ── 목록 다시 받기 ── */
  var SEC=30000,TOUCH=2000,job=null,touched=0;
  D.addEventListener('pointerdown',function(){touched=Date.now();},{capture:true,passive:true});
  function root(){var l=D.querySelector('[data-sk-list]');return l&&l.firstElementChild;}
  function held(){return !!D.querySelector('[data-sk-list] [data-fresh-hold]')||Date.now()-touched<TOUCH;}
  function rows(el){return [].slice.call(el.querySelectorAll('.sk-r'));}
  function key(r){return r.getAttribute('data-key').replace(/^kept-/,'');}
  function find(el,k){return rows(el).filter(function(r){return key(r)===k;})[0];}
  function shown(n){return n.getClientRects().length>0;}
  /* 「새 변경 있음」을 누르면 포커스가 그 줄로 갔다가 줄과 함께 사라진다 — 누르기 전에 목록 안 어디 있었나 */
  var last=null;
  D.addEventListener('focusin',function(e){
    var el=root();
    if(el&&el.contains(e.target))last=e.target;
    else if(!e.target.closest||!e.target.closest('.fr-bar'))last=null;
  });
  /* 갈기 전에 포커스가 있던 자리를 적고 간 뒤 되돌린다 */
  function spot(el,forced){
    var a=D.activeElement;
    if(!el.contains(a))a=forced&&(!a||a===D.body)&&last&&el.contains(last)?last:null;
    if(!a)return null;
    var r=a.closest('.sk-r'),all=rows(el),i=all.indexOf(r),near=[],n;
    if(r)for(n=1;n<all.length;n++)[i+n,i-n].forEach(function(x){if(all[x])near.push(key(all[x]));});
    return {el:a,key:r?key(r):'',near:near,text:squeeze(a),at:a===r?'':!r?'summary':a.matches('.sk-t')?'.sk-t':'.sk-a :is(button,a)'};
  }
  function on(n){
    if(!n||!shown(n))return false;
    if(n.tabIndex<0)n.tabIndex=-1;
    n.focus({preventScroll:true});
    return D.activeElement===n;
  }
  /* 같은 것(옮긴 단추), 같은 줄의 같은 자리, 그 줄의 제목, 가까운 줄, 묶음 머리 차례다. 단추의 글이 바뀌었으면 제목으로 간다 — 누르려던 것과 다른 일을
     하지 않게 */
  function put(el,s){
    if(!s||el.contains(s.el)&&on(s.el))return;
    var r=s.key?find(el,s.key):el,n=r&&(s.at?[].filter.call(r.querySelectorAll(s.at),shown)[0]:r);
    if(n&&s.key&&s.at&&s.at!=='.sk-t'&&squeeze(n)!==s.text)n=null;
    if(on(n)||s.key&&r&&on(r.querySelector('.sk-t')))return;
    if(s.near.some(function(k){return on(find(el,k));}))return;
    on(el.querySelector('h2,summary,.sk-none')||el);
  }
  /* 새 목록이 지우면 안 되는 것을 옮긴다. 이슈 하나는 한 번만 선다. since 는 받기를 건 번호다 — 그 뒤에 선 결과와 보내는 중인 단추는 새 줄의 단추를
     대신한다(새 목록이 누르기 전에 지은 것일 수 있다). 그 전에 뺀 일은 새 줄의 단추 곁에 붙는다 */
  function carry(el,nu,since){
    var left=[];
    rows(el).forEach(function(r){
      var box=r.querySelector('.sk-a'),did=box?box.querySelectorAll('.sk-did'):[],hot=box&&(box._turn>since||!!box.querySelector('[aria-busy=true]'));
      if(!hot&&!did.length)return;
      var x=find(nu,key(r)),to=x&&x.querySelector('.sk-a'),d=x&&x.closest('details');
      if(!x){left.push(r);return;}
      if(!to){to=D.createElement('div');to.className='sk-a';x.appendChild(to);}
      if(hot)to.replaceWith(box);
      else [].forEach.call(did,function(n){n.querySelector('.sk-done').textContent=n.getAttribute('data-did');to.appendChild(n);});      /* 「예약대로 뜬다」는 이제 틀렸다 */
      if(d)d.open=true;
    });
    if(!left.length)return;
    var s=D.createElement('section'),h=D.createElement('h2');
    s.setAttribute('aria-label','방금 누른 것');s.setAttribute('data-sk-kept','');h.textContent='방금 누른 것';s.appendChild(h);
    left.forEach(function(r){r.setAttribute('data-key','kept-'+key(r));s.appendChild(r);});
    nu.insertBefore(s,nu.querySelector('section,.sk-none'));
  }
  function swap(el,nu,me){
    var at=spot(el,me.forced),d=el.querySelector('details[open]'),e=nu.querySelector('details');
    if(d&&e)e.open=true;
    carry(el,nu,me.turn);el.replaceWith(nu);put(nu,at);
  }
  /* 못 받았으면 옛 목록을 두고 그렇다고 말한다 — 「지금 기준」이 거짓이 되지 않게 */
  function stale(el){
    if(!el.matches('.sk')||el.querySelector('.fresh-stale'))return;
    var a=D.createElement('div'),t=D.createElement('b'),b=D.createElement('button');
    a.className='alert fresh-stale';a.setAttribute('role','alert');t.textContent='새 목록을 받지 못했다';
    b.type='button';b.className='btn ghost sm';b.textContent='다시 받기';
    b.addEventListener('click',function(){fresh().check('stale',true);});
    a.appendChild(t);a.appendChild(b);el.insertBefore(a,el.firstChild);
  }
  function refresh(w,forced){
    if(job){job.again=true;job.forced=job.forced||forced;return job.p;}      /* 받는 중에 또 바뀌었다 — 이 답 뒤에 한 번 더 청한다 */
    var me=job={again:false,forced:!!forced,turn:++turn},ctl=W.AbortController?new AbortController():null,t=ctl&&setTimeout(function(){ctl.abort();},SEC);
    me.p=fetch(D.querySelector('[data-sk-list]').getAttribute('data-sk-list'),{credentials:'same-origin',cache:'no-store',signal:ctl?ctl.signal:undefined}).then(function(r){
      if(!r.ok||r.redirected)throw new Error('list '+r.status);
      return r.text();
    }).then(function(h){
      var x=D.createElement('template'),el=root(),nu;
      x.innerHTML=h;nu=x.content.firstElementChild;
      if(!el||!nu)throw new Error('list empty');
      if(!me.forced&&held()){fresh().bar(w);return false;}      /* 받는 사이 눌렀다 */
      if(!nu.matches('.sk')&&el.matches('.sk'))throw new Error('list unread');
      swap(el,nu,me);
      return true;
    }).catch(function(e){
      if(W.console)console.warn('stuck',e);
      if(root())stale(root());
      return false;
    }).then(function(ok){
      clearTimeout(t);job=null;
      if(me.again&&ok)fresh().check(w);      /* 사람이 누른 것은 이 답까지다. 다음 것은 다른 변경처럼 간격과 미루기를 지킨다 */
      return ok;
    });
    return me.p;
  }
  (W.wdFresh=W.wdFresh||{}).refresh=refresh;

  /* 낡은 세션 목록으로 지은 조각(`data-sk-old`) — 그 받기가 뒤에서 목록을 다시 모으게 했으니 잠시 뒤 한 번 더 받는다. 위의 받기 길이라 누른 뒤와
     보내는 중의 미루기를 그대로 지킨다. 연 화면마다 한 번뿐이라 또 낡은 답이 와도 되풀이하지 않는다 */
  var LATER=5000,asked=false,list=D.querySelector('[data-sk-list]');
  function olden(){return !!(root()&&root().hasAttribute('data-sk-old'));}
  function again(){
    if(asked||!olden())return;
    asked=true;
    setTimeout(function(){if(olden()&&fresh().check)fresh().check('old');},LATER);
  }
  if(list&&W.MutationObserver){new MutationObserver(again).observe(list,{childList:true});again();}

  D.addEventListener('submit',function(e){
    var f=e.target,box=f&&f.closest&&f.closest('.sk-a'),b=box&&f.querySelector('button[type=submit]');
    if(e.defaultPrevented||!b)return;
    var go=f.hasAttribute('data-sk-undep')?undep:f.hasAttribute('data-launch')?launch:null;
    if(!go)return;
    e.preventDefault();
    if(b.disabled)return;
    clear(box,'.sk-no,.sk-done');
    go(f,b,box);
  });
})();
