/* 나뉜 녹음 합치기의 손맛(이슈 #20811) — 잇단 누름 막기, 고른 것 치우기, 회의록 목록에서 고르기. `joinnav.js` 바로 뒤에 붙어 같은 화면들에 실리고
   (`join_page.JS`), 조각마다 제 자리가 없는 화면에서는 아무 일도 안 한다. 고른 것은 `wdKeep` 의 `mtjoin` 하나에 둔다 — `{p:[회의록…]}`. */

/* 잇단 누름 — 권하는 줄이나 「2건 합치기」를 빠르게 두 번 누르면 둘째 누름이 방금 선 확인 화면의 「이대로 합치기」에 떨어지고, 되돌리기를 두 번
   누르면 같은 자리에 선 「다시 합치기」가 눌린다. 누른 때를 탭에 적어 화면이 바뀌어도 센다. Enter 를 누르고 있을 때의 되풀이도 같다. */
(function(){
  var W=window,KEY='wd.jn.press',PATH=/\/meetings\/(join|[^\/]+\/(unjoin|rejoin))$/;
  if(W.__jnPress)return;      /* 두 번 실리면 첫 누름을 제 둘째 누름으로 읽어 다 막는다 */
  W.__jnPress=1;
  function ours(t){
    var b=t&&t.closest?t.closest('a[href],button'):null,to=b&&(b.tagName==='A'?b.href:b.type==='submit'&&b.form?b.form.action:'');
    try{return !!to&&PATH.test(new URL(to,location.href).pathname)}catch(_){return false}
  }
  function stop(e){e.preventDefault();e.stopImmediatePropagation()}
  W.addEventListener('click',function(e){
    if(!ours(e.target)||document.documentElement.classList.contains('jp-pick')&&e.target.closest('.mt-row'))return;
    var now=Date.now(),last=0;
    try{last=+sessionStorage.getItem(KEY)||0}catch(_){}
    if(now-last>=0&&now-last<W.esqFeel.K.again)return stop(e);
    try{sessionStorage.setItem(KEY,String(now))}catch(_){}
  },true);
  W.addEventListener('keydown',function(e){if(e.repeat&&e.key==='Enter'&&ours(e.target))stop(e)},true);
})();

/* 고른 것 치우기 — 합쳐서 온 회의록(`#join`)에 고른 것이 하나라도 들었으면 다 쓴 것이고, 「따로 두기」를 누르고 온 화면도 그렇다. 확인 화면에서 「빼기」를
   누르면 고른 것에서도 빠진다 — 「그만」 뒤의 목록이 확인 화면과 같은 것을 든다. */
(function(){
  var NAME='mtjoin',joined=location.hash==='#join',f=document.querySelector('form[data-jn-make]');      /* 조각은 `joinnav.js` 가 곧 뗀다 */
  function ids(q,get){return Array.prototype.map.call(document.querySelectorAll(q),get)}
  function went(){try{return performance.getEntriesByType('navigation')[0].type==='navigate'}catch(_){return false}}
  function run(){
    var K=window.wdKeep,k=K&&K.get(NAME),p=k&&k.v&&Array.isArray(k.v.p)?k.v.p:null,here;
    if(!p)return;
    if(joined){
      here=ids('.jn-d a.jn-nm',function(a){return a.pathname.split('/').pop()}).concat(location.pathname.split('/').pop());
      if(p.some(function(m){return here.indexOf(m)>=0}))K.del(NAME);
    }else if(/[?&]apart=/.test(location.search)&&went())K.del(NAME);
    else if(f){
      here=ids('form[data-jn-make] input[name=m]',function(i){return i.value});
      if(here.length<p.length&&here.every(function(m){return p.indexOf(m)>=0}))K.set(NAME,{p:here});
    }
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',run);else run();
})();

/* 확인 화면의 Esc — 「그만」을 누른 것과 같다(온 화면으로, 고른 것은 그대로). 겹친 층이 있으면 그것이 먼저 닫힌다 */
(function(){
  if(!document.querySelector('a[data-jn-stop]'))return;
  window.addEventListener('keydown',function(e){
    var B=window._kb0,a=document.querySelector('a[data-jn-stop]');   /* 거절되면 `joinnav.js` 가 카드를 갈아 끼운다 */
    if(!a||e.key!=='Escape'||e.ctrlKey||e.metaKey||e.altKey||e.shiftKey||!B||B.isEdit(e.target)||document.body.classList.contains('hinting')||document.body.classList.contains('hk-g')||B.layered&&B.layered())return;
    if(B.takeEsc(e))a.click();
  },true);
})();

/* 목록에서 고르기 — 고르는 동안 행 전체가 누르는 자리이고, 밀기와 「확인함으로」, 권하는 줄, 받은 녹음 카드는 비킨다(`web/meetings.css` 「고르는 동안」).
   - 고른 것은 행이 아니라 회의록 번호로 든다. 필터에 가린 것도 고른 채다. 목록에 없는 것(그새 합쳤거나 지웠다)과 못 고르게 된 것은 뺀다 — 뺐다고 따로 말한다.
   - 마지막으로 고른 지 30분이 지났으면 목록이 설 때 버린다. `wdKeep` 의 기한(14일)대로 두면 다음 날 연 목록이 고르는 중으로 서서 받은 녹음 카드가
     안 보인다. 새로 고치거나 회의록 하나를 보고 오는 동안은 남는다.
   - 폰의 뒤로 한 번은 고르기만 그만둔다(`wdBack.panel`). 되살린 고르기는 첫 누름을 기다렸다 칸을 쌓는다(`web/thoughts.js` `hold` 와 같은 까닭).
   - 셈(`sum`)은 확인 화면의 합계 줄(`join_page._total`)과 같은 글을 낸다. */
(function(){
  var W=window,D=document,NAME='mtjoin',OLD=30*60000,root=D.querySelector('[data-wd-meets]'),bar=D.querySelector('[data-jp-bar]');
  if(!root||!bar||bar.__jp)return;
  bar.__jp=1;
  var H=D.documentElement,go=bar.querySelector('[data-jp-go]'),mode=false,picks=[],lost=0,shut=0,anchor='',touched=false,last=null;

  function all(q){return Array.prototype.slice.call(root.querySelectorAll(q))}
  function rowOf(t){var r=t&&t.closest?t.closest('.mt-row[data-mid]'):null;return r&&root.contains(r)?r:null}
  function rowAt(mid){return all('.mt-row[data-mid]').filter(function(r){return r.dataset.mid===mid})[0]||null}
  function data(r){try{return r&&r.dataset.jp?JSON.parse(r.dataset.jp):null}catch(_){return null}}
  function phone(){return W.esqFeel.phone()}
  function on(){return mode||picks.length>0}

  /* ── 글 ── */
  function dur(sec){var n=Math.floor(sec/60);return n<60?(n?n+'분':'1분 미만'):Math.floor(n/60)+'시간'+(n%60?' '+n%60+'분':'')}
  function sum(its,max,secs,hid){
    var n=0,len=0,dim=0,base=null,days={},a,z,t,cover=hid?hid+'건은 필터에 가려 있다':'';
    its=its.slice().sort(function(x,y){return x.at-y.at});
    its.forEach(function(it){n+=it.n;len+=it.len;if(!it.s||!it.len)dim++;else days[it.s.slice(0,5)]=1;if(it.j&&!base)base=it});
    if(n>max)return {bad:1,t:'녹음이 '+n+'개다. '+max+'개까지 합친다'};
    if(len>secs)return {bad:1,t:'이으면 '+dur(len)+'이다. '+secs/3600+'시간까지 합친다'};
    if(its.length<2)t='둘부터 합칠 수 있다';
    else if(base)t=base.no+' 에 합친다';
    else if(dim)t=(len?'말한 시간 '+dur(len)+' 넘음':'말한 시간을 모른다')+(cover?'':' · 시작이나 길이를 모르는 녹음 '+dim+'개');
    else{
      a=its[0].s;z=its[its.length-1].e;
      if(Object.keys(days).length<2){a=a.slice(6);z=z.slice(6)}
      t=a+' ~ '+z+(cover?'':' · 말한 시간 '+dur(len));
    }
    return {bad:0,t:t+(cover?' · '+cover:'')};
  }
  bar.__sum=sum;

  /* ── 고른 것 ── */
  function save(){if(W.wdKeep){if(picks.length)W.wdKeep.set(NAME,{p:picks});else W.wdKeep.del(NAME)}}
  function load(){
    var k=W.wdKeep&&W.wdKeep.get(NAME),p=k&&k.v&&Array.isArray(k.v.p)?k.v.p:[];
    if(p.length&&!(Date.now()-k.at<OLD)){W.wdKeep.del(NAME);p=[]}
    picks=p.filter(function(m){return !!data(rowAt(m))});
    lost=p.filter(function(m){return !rowAt(m)}).length;shut=p.length-picks.length-lost;
    if(lost||shut)save();
  }
  function put(r,yes){
    if(!data(r))return;
    var i=picks.indexOf(r.dataset.mid);
    if(yes&&i<0)picks.push(r.dataset.mid);else if(!yes&&i>=0)picks.splice(i,1);
  }
  function changed(){mode=true;lost=shut=0;save();paint()}
  function toggle(r){put(r,picks.indexOf(r.dataset.mid)<0);anchor=r.dataset.mid;changed()}
  function range(r){
    var rs=all('.mt-row[data-mid]:not([hidden])'),a=rs.indexOf(rowAt(anchor)),b=rs.indexOf(r),yes=picks.indexOf(r.dataset.mid)<0;
    if(a<0)a=b;
    rs.slice(Math.min(a,b),Math.max(a,b)+1).forEach(function(x){put(x,yes)});
    anchor=r.dataset.mid;changed();
  }
  function stop(){
    var had=bar.contains(D.activeElement)||D.activeElement===D.body;
    picks=[];mode=false;lost=shut=0;save();paint();
    if(had&&!phone())focus(last&&last.isConnected&&!last.hidden?last:all('.mt-row:not([hidden])')[0]);
  }
  function focus(r){
    if(!r)return;
    if(!r.hasAttribute('tabindex'))r.setAttribute('tabindex','-1');
    r.focus({preventScroll:true});r.scrollIntoView({block:'nearest'});
  }

  /* ── 그리기 ── */
  function paint(){
    var yes=on(),its=[],hid=0,was=H.classList.contains('jp-pick'),mark=was!==yes?rowOf(D.activeElement)||all('.mt-row:not([hidden])').filter(function(r){return r.getBoundingClientRect().bottom>0})[0]:null,
      y=mark?mark.getBoundingClientRect().top:0,b=D.querySelector('[data-jp-do=mode]'),s,ok;
    H.classList.toggle('jp-pick',yes);bar.hidden=!yes;
    if(b)b.setAttribute('aria-pressed',String(yes));
    all('.mt-row[data-mid]').forEach(function(r){
      var it=data(r),a=r.querySelector('.rp-txt'),i=picks.indexOf(r.dataset.mid)>=0;
      if(i){its.push(it);if(r.hidden)hid++}
      r.classList.toggle('jp-y',yes&&i);r.classList.toggle('jp-n',yes&&!it);
      if(yes){a.setAttribute('role','checkbox');a.setAttribute('aria-checked',String(i))}else{a.removeAttribute('role');a.removeAttribute('aria-checked')}
      if(yes&&!it)a.setAttribute('aria-disabled','true');else a.removeAttribute('aria-disabled');
    });
    if(yes){
      s=sum(its,+bar.dataset.max,+bar.dataset.secs,hid);ok=its.length>1&&!s.bad;
      bar.querySelector('b').textContent=its.length<2?(its.length?'하나 더 고른다':'합칠 회의록을 고른다'):its.length+'건을 골랐다';
      var said=[lost?'고른 '+lost+'건은 이제 목록에 없다':'',shut?'고른 '+shut+'건은 이제 못 고른다':''].filter(Boolean).join(' · ');
      bar.querySelector('.jp-w>span').textContent=said||s.t;
      bar.classList.toggle('jp-bad',!!s.bad||!!said);
      go.textContent=its.length>1?its.length+'건 합치기':'합치기';
      if(ok){
        go.href=(W.WD_BASE||'')+'/meetings/join?'+picks.map(function(m){return 'm='+encodeURIComponent(m)}).join('&');
        go.removeAttribute('aria-disabled');
      }else{go.removeAttribute('href');go.setAttribute('aria-disabled','true')}
    }
    /* 위의 카드와 권하는 줄이 비키거나 돌아와도 보던 행은 제자리다 */
    if(mark&&(s=mark.getBoundingClientRect().top-y))W.scrollBy(0,s);
    /* 폰 껍데기의 하단 줄은 이 문서 밖에 있다(`web/stage.js` `hereSync`) */
    s=yes&&phone();
    if(H.classList.contains('foot-off')!==s){
      H.classList.toggle('foot-off',s);
      try{if(W.parent!==W)W.parent.wdStage.here()}catch(_){}
    }
    hold();
  }
  function hold(){
    var S=history.state;
    if(W.wdBack&&(touched||S&&S.bk>0))W.wdBack.panel(bar,stop,null,true);
  }

  /* ── 누름 ── */
  root.addEventListener('click',function(e){
    var r=rowOf(e.target);
    if(!r||!on()||e.button||e.metaKey||e.ctrlKey||e.altKey)return;
    e.preventDefault();e.stopPropagation();
    if(e.shiftKey)range(r);else toggle(r);
  },true);
  root.addEventListener('mousedown',function(e){if(e.shiftKey&&on())e.preventDefault()});       /* 사이까지 고를 때 글이 긁히지 않게 */
  D.addEventListener('click',function(e){
    var b=e.target&&e.target.closest?e.target.closest('[data-jp-do]'):null;
    if(!touched){touched=true;hold()}
    if(!b)return;
    if(b.dataset.jpDo==='stop'||on())stop();else{mode=true;paint()}
  },true);
  root.addEventListener('focusin',function(e){last=rowOf(e.target)||last});

  /* ── 글쇠 ── 「녹음한 생각」과 같다. 행 옮기기·필터·Enter 는 키 층의 것이고, 고르는 동안의 Enter 는 행의 링크를 누른 것이라 위의 누름이 받는다 */
  function over(){
    var B=W._kb0;
    return B.layered?B.layered():!!D.querySelector('dialog[open],details.rowmenu[open],html.sw-open,.sheet.on');
  }
  W.addEventListener('keydown',function(e){
    var B=W._kb0,t=e.target,h=D.body.classList,r,rs,n;
    if(e.defaultPrevented||e.isComposing||e.ctrlKey||e.metaKey||e.altKey||!B||B.isEdit(t)||h.contains('hk-g')||h.contains('hinting')||over())return;
    if(e.key==='Escape'){if(on()&&B.takeEsc(e))stop();return}
    r=t.closest&&t.closest('button')?null:rowOf(t);
    if(e.key===' '&&r){e.preventDefault();if(!e.repeat)toggle(r);return}
    if(e.shiftKey&&r&&(e.key==='ArrowUp'||e.key==='ArrowDown')){
      e.preventDefault();
      rs=all('.mt-row[data-mid]:not([hidden])');n=rs[rs.indexOf(r)+(e.key==='ArrowDown'?1:-1)];
      put(r,true);if(n)put(n,true);
      anchor=(n||r).dataset.mid;changed();focus(n);
      return;
    }
    if(!e.shiftKey&&B.ch(e)==='c'&&H.classList.contains('hkon')&&on()){e.preventDefault();if(go.hasAttribute('href'))go.focus()}
  },true);

  /* ── 서고 돌아올 때 ── 회의록 한 건에서 왔으면(`#pick-<번호>`) 그것 하나만 골라진 채로 선다. 조각은 떼어 새로 고침이 고른 것을 되돌리지 않게 한다 */
  function land(){
    var m=/^#pick-([\w-]+)$/.exec(location.hash),r;
    if(!m)return false;
    history.replaceState(history.state,'',location.pathname+location.search);
    r=rowAt(m[1]);picks=[];mode=true;
    if(r){put(r,true);anchor=m[1];last=r}
    lost=r?0:1;shut=r&&!data(r)?1:0;save();paint();
    if(r){if(phone())r.scrollIntoView({block:'center'});else{focus(r);r.scrollIntoView({block:'center'})}}
    return true;
  }
  /* 가려진 동안에는 손대지 않는다 — 폰 껍데기에서 덮인 목록이 고른 것 줄을 접으면 제 기록 칸을 걷는 되감기가 위에 선 합친 회의록을 닫는다 */
  function again(){
    if(D.visibilityState!=='visible')return;
    var had=picks.length;
    load();if(had&&!picks.length&&!lost&&!shut)mode=false;
    paint();
  }
  function boot(){
    if(!land()){load();paint()}
    if(W.wdKeep)W.wdKeep.on(NAME,again);         /* 다른 창이나 위에 쌓인 확인 화면이 고른 것을 바꾸거나 다 썼다 */
  }
  W.addEventListener('hashchange',land);
  W.addEventListener('pageshow',function(e){if(e.persisted)again()});
  D.addEventListener('visibilitychange',again);
  new MutationObserver(function(){if(on())paint()}).observe(root,{subtree:true,attributes:true,attributeFilter:['hidden']});      /* 필터가 가린 수 */
  matchMedia('(max-width:1179px) and (pointer:coarse)').addEventListener('change',paint);      /* 폰 판정(`esqFeel.phone`) — 창 폭이 바뀌어도 */
  if(D.readyState==='loading')D.addEventListener('DOMContentLoaded',boot);else boot();
})();
