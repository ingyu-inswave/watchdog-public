(function(){
  /* 다시 챙길 날 창(이슈 #20147, `recheck_view.py`) — 창 여닫기는 web/resv.js 의 것이다(`a[data-resv]` 가 조각을 `<dialog class="rsv">` 에
     싣고 `[data-rs-x]`·Esc·뒤로 가기가 닫는다). 여기는 폼만 맡는다. resv.js **뒤**에 싣는다.
     서버 마크업의 손잡이:
       form[data-rc-do=set]    `at`(keep·날짜·pick)·`day`·`note`·`since`. 속성 — data-today·data-min(내일)·data-busy(그날 챙길 것 수)·
                               data-was-at(「지금 날짜 그대로」의 날짜)·data-was-note·data-was-since·data-on(다시 챙길 날이 걸렸다)
       form[data-rc-do=clear]  날짜 지우기
       form[data-rc-do=done]   판·시트의 「완료로」 — 지금 닫기 폼(`/issues/N/state`, end=완료). data-rc-head 가 알림 첫 줄
       [data-rc-lab]·[data-rc-day]·[data-rc-sn]   단추 글, 고른 날 글, 「첫날 고치기」
     보내기는 `fmt=json` 이다. 받아지면 창을 닫고 알림 막대(셸 `nxToast`·`esqSwipe.toast`, 10초)에 두 줄 — 첫 줄 `#N 제목`, 둘째 줄 한 일 — 과
     「되돌리기」를 단다. 되돌리기는 서버가 준 `undo` 칸을 그대로 같은 주소로 보낸다(완료는 `/state` 의 `undo=1`). 목록은 `wd:diag` 로
     다시 받게 하고(web/flow.js), 받는 쪽이 없으면 알림이 걷힌 뒤 쪽을 다시 연다. 알림 함수가 없는 쪽이나 화면 한 장(`.rsv-pg`)은 PRG 그대로다. */
  if(window.wdRecheck)return;
  var WEEK='일월화수목금토',EARLY='내일부터 고를 수 있다',SAME='바꾼 것이 없다',DONE='완료로 닫았다',
      LOST='보냈는지 모른다 — 다시 열어 지금 값을 본다';
  function q(r,s){return r.querySelector(s);}
  function isDay(v){return /^\d{4}-\d{2}-\d{2}$/.test(v||'');}
  /* 「12-16(수)」 — 서버 `recheck.day` 와 같은 글 */
  function say(d){return d.slice(5)+'('+WEEK.charAt(new Date(d+'T00:00:00Z').getUTCDay())+')';}
  function squash(s){return String(s||'').replace(/\s+/g,' ').trim();}
  function ic(n){return '<span class="msr" aria-hidden="true">'+n+'</span>';}

  /* ── 고른 것에 단추 글을 맞춘다(서버 `recheck_view.go_label` 과 같은 규칙) ── */
  function chosen(f){
    var r=q(f,'input[name=at]:checked'),v=r?r.value:'';
    if(v==='keep')return f.getAttribute('data-was-at')||'';
    if(v==='pick')v=q(f,'input[name=day]').value;
    return isDay(v)&&v>=f.getAttribute('data-min')?v:'';
  }
  function go(f){
    var at=chosen(f),cur=f.getAttribute('data-was-at')||'';
    if(!at)return [EARLY,false];
    if(!f.hasAttribute('data-on')||at!==cur)return [say(at)+'에 다시 챙긴다',true];
    var since=q(f,'input[name=since]').value;
    var moved=squash(f.elements.note.value)!==squash(f.getAttribute('data-was-note'))||(isDay(since)&&since!==f.getAttribute('data-was-since'));
    return moved?['적은 것만 바꾸기',true]:[SAME,false];
  }
  function sync(f){
    var g=go(f),b=q(f,'[data-rc-go]'),busy={},at=chosen(f),d=q(f,'[data-rc-day]');
    try{busy=JSON.parse(f.getAttribute('data-busy')||'{}');}catch(e){}
    if(d)d.textContent=q(f,'input[value=pick]').checked&&at?(busy[at]?'그날 챙길 것 '+busy[at]+'건 · ':'')+say(at):'';
    var s=q(f,'input[name=since]'),in_=q(f,'[data-rc-sn-in]');
    if(in_.hidden&&s.value!==s.defaultValue){in_.hidden=false;q(f,'[data-rc-sn]').parentNode.hidden=true;}      /* 되살린 첫날 — 고친 날이 숨지 않게 */
    q(f,'[data-rc-lab]').textContent=g[0];
    b.disabled=!!f._busy||!g[1];
  }
  function up(e){var f=e.target.closest&&e.target.closest('form[data-rc-do=set]');if(f)sync(f);}
  document.addEventListener('input',up);document.addEventListener('change',up);
  /* 기기에 남은 글(web/keep.js)은 사건 없이 서고 걷힌다 — 되살린 뒤(창은 web/resv.js `fill` 이, 화면 한 장은 `pageshow`)와 「비우기」 뒤에 다시 맞춘다 */
  function all(){[].forEach.call(document.querySelectorAll('form[data-rc-do=set]'),sync);}
  document.addEventListener('click',function(e){if(e.target.closest&&e.target.closest('form[data-rc-do=set] .kp-x'))setTimeout(all,0);},true);
  window.addEventListener('pageshow',function(){setTimeout(all,0);});
  document.addEventListener('click',function(e){
    var t=e.target;if(!t.closest)return;
    var sn=t.closest('[data-rc-sn]');
    if(sn){      /* 「첫날 고치기」 — 글 줄을 접고 날짜 칸을 편다 */
      var f=sn.closest('form'),box=q(f,'[data-rc-sn-in]');sn.parentNode.hidden=true;box.hidden=false;
      q(box,'input').focus({preventScroll:true});return;
    }
    /* 날짜 고르기를 고르면 그 칸으로 이어 간다 — 줄을 화살표로 지나갈 때는 초점을 안 뺏는다 */
    var pk=t.closest('form[data-rc-do=set] input[value=pick]');
    if(pk&&e.detail){var dd=q(pk.form,'input[name=day]');dd.focus({preventScroll:true});try{dd.showPicker();}catch(x){}}
  });

  /* ── 알림 막대와 되돌리기 ── */
  function toaster(){return window.nxToast||(window.esqSwipe&&window.esqSwipe.toast)||null;}
  function bar(text,undo){
    var T=toaster();if(!T)return null;
    T(text,undo||null);
    var all=document.querySelectorAll('.toast.nx-toast'),el=all[all.length-1]||null;
    if(el)el.setAttribute('data-fresh-hold','');      /* 막대가 선 동안 셸이 쪽을 다시 받지 않는다(web/fresh.js) — 받는 쪽이 없으면 걷힌 뒤 연다 */
    return el;
  }
  /* 목록을 든 쪽(web/flow.js)이 받으면 기본 동작을 막는다. 받은 쪽이 없으면 false */
  function tell(n,said,undo){
    var ev=new CustomEvent('wd:diag',{cancelable:true,detail:{iid:+n,ok:true,said:said,undo:!!undo,quiet:true}});
    return !document.dispatchEvent(ev);
  }
  var waiting=0;
  function reload(){(function again(){try{if(history.state&&history.state.rsv){setTimeout(again,20);return;}}catch(e){}location.reload();})();}
  /* 받는 쪽이 없는 화면 — 알림이 걷히면 쪽을 다시 연다. 되돌리기를 눌렀으면(`took`) 그 답의 알림이 이어 맡는다 */
  function afterBar(el,took){
    if(!el)return reload();
    var t=setInterval(function(){if(el.isConnected||waiting)return;clearInterval(t);if(!(took&&took()))reload();},300);
  }
  function post(url,fields){
    var b=new URLSearchParams();
    Object.keys(fields).forEach(function(k){if(fields[k]!=null)b.set(k,fields[k]);});
    return fetch(url,{method:'POST',credentials:'same-origin',body:b}).then(function(r){
      return r.json().then(function(j){return {code:r.status,j:j};});
    });
  }
  /* 받아졌다 — 막대를 세우고, 창이 다 닫힌 뒤에 목록에 알린다(창이 열린 동안 목록은 바쁘다고 갈지 않는다, web/flow.js `busy`) */
  function land(n,head,said,undo,url,token,inWin){
    var took=false;
    var el=bar(head+'\n'+said,undo?function(){
      took=true;waiting++;
      post(url,Object.assign({},undo,{token:token,fmt:'json'})).then(function(x){
        waiting--;
        var h=tell(n,x.j.said,false),el2=bar(head+'\n'+x.j.said);
        if(!h&&x.j.ok)afterBar(el2);
      },function(){waiting--;bar(head+'\n'+LOST);});
    }:null);
    function after(){if(!tell(n,said,undo))afterBar(el,function(){return took;});}
    if(inWin&&window.wdResv)window.wdResv.hide(after);else after();
  }

  /* ── 보내기 ── */
  function lock(f,on){
    f._busy=on;
    if(f.getAttribute('data-rc-do')==='set')sync(f);
    else [].forEach.call(f.querySelectorAll('button[type=submit]'),function(b){b.disabled=on;});
  }
  /* 거절은 창 안 누른 단추 위에 선다(web/resv.js 의 `.rsv-err` 꼴). 창 밖(판·시트의 「완료로」)이면 알림 막대다 */
  function refuse(f,head,said,stale){
    var root=f.closest('.rsv-in');
    if(!root){bar((head?head+'\n':'')+said);return;}
    var ft=q(f,'.rsv-foot')||f,old=q(root,'.rsv-err');if(old)old.remove();
    var p=document.createElement('div');p.className='rsv-err';p.setAttribute('role','alert');
    p.innerHTML=ic('priority_high')+'<span class="t"></span>'+(stale&&root.closest('dialog.rsv')?'<button type="button" class="btn sm ghost nx-b" data-rs-again>다시 열기</button>':'');
    q(p,'.t').textContent=said;
    ft.insertBefore(p,ft.firstChild);
  }
  document.addEventListener('submit',function(e){
    var f=e.target;
    if(e.defaultPrevented||!f.matches||!f.matches('form[data-rc-do]')||!window.fetch||!window.URLSearchParams||!toaster()||f.closest('.rsv-pg'))return;
    e.preventDefault();
    var b=q(f,'[data-rc-go]')||q(f,'button[type=submit]');if(f._busy||(b&&b.disabled))return;
    var kind=f.getAttribute('data-rc-do'),root=f.closest('.rsv-in'),n=root?root.getAttribute('data-rs'):f.getAttribute('data-rc-iid'),
        head=f.getAttribute('data-rc-head')||'',fd=new FormData(f),token=fd.get('token');
    fd.set('fmt','json');lock(f,true);
    fetch(f.action,{method:'POST',credentials:'same-origin',body:new URLSearchParams(fd)}).then(function(r){
      return r.json().then(function(j){return {code:r.status,j:j};});
    }).then(function(x){
      lock(f,false);
      if(x.j.page){HTMLFormElement.prototype.submit.call(f);return;}      /* 판 밖 등록 경고 — 폼 그대로 보내 경고 화면을 거친다 */
      if(x.j.ok&&window.wdKeep)window.wdKeep.done(f);
      if(!x.j.ok){refuse(f,head,x.j.said,x.code===409);return;}
      land(n,x.j.head||head,kind==='done'?DONE:x.j.said,x.j.undo,f.action,token,!!root);
    },function(){
      if(f.isConnected){lock(f,false);refuse(f,head,LOST,true);}else bar((head?head+'\n':'')+LOST);
    });
  });

  window.wdRecheck={sync:sync,go:go,all:all};
})();
