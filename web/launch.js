(function(){
  /* 이슈 상세 머리 줄 띄우기(이슈 #1487) — 이슈 상세 끝 인라인.
     ① 쉬는 세션 확인 창(결정 7·12): `form[data-stop-first]` 제출을 가로채 창을 거친 뒤에만 보낸다. 데스크톱은 가운데 창,
        폰(700px 이하)은 아래 시트 꼴(`web/sheet.js` 와 같은 아래 붙음·위 모서리·아래서 올라옴). 첫 초점은 「그대로 두기」.
        폼에 달린 네이티브 확인(`onsubmit="return confirm(…)"`)은 스크립트가 안 돌 때의 그물이다 — 여기서는 잡기 단계에서
        멈춰 그 확인에 닿지 않게 하고, 확정하면 그 속성을 걷은 뒤 다시 제출한다.
     ② 띄우기를 누르면 진동 한 번, 띄운 뒤(`.toast.lt`, 서버가 최신 세션 행과 맞을 때만 싣는다) 토스트를 잠깐 보인다(결정 10).
     ③ `#launch` 로 왔는데 산 세션이 없으면 머리 줄로 스크롤하고 초점(결정 9). 산 세션 판단은 머리 면 전환의
        `nav.faces[data-live]`(이슈 #2245)다.
     ④ 「다시 재기」는 조각을 받아 줄을 제자리에서 바꾼다(결정 28). 줄이 바뀌면(조각·다시 받기) 접이의 `pf_seen` 을 맞춘다.
     누른 단추와 머리 줄 「띄우는 중」 글은 셸의 submit_guard.js 몫이다. */
  if(window._lnch)return;window._lnch=1;
  /* 손맛 값은 공용 손맛 모듈 `esqFeel.K`(web/feel.js — 모든 문서 머리에 동기로 실린다) 한 곳이다(이슈 #20186) — 토스트 보이는
     시간 `note`(M3 Snackbar short), 띄우기를 누를 때 진동 `buzz`(iOS Safari 에는 없다, 머리 줄 글 바뀜이 주 신호다) */
  function K(){return window.esqFeel.K;}
  function still(){return !!(window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches);}
  function dur(){
    if(still())return 0;
    var v=parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--t-med'));
    return isNaN(v)?300:v;
  }
  function buzz(){window.esqFeel.buzz(K().buzz);}
  function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  var RISK='권한 확인 생략';
  function optHtml(t){
    var h=esc(t),r=esc(RISK);
    return h.split(r).join('<b class="danger">'+r+'</b>');
  }
  function line(){return document.getElementById('launch');}

  /* ── ① 확인 창 ─────────────────────────────────────────────────────── */
  var MODE={probe:'조사만',design:'설계까지',approve:'설계 확인',review:'머지 전 확인'};      /* `defaults.SESSION_MODE_WORD` 와 같은 표 */
  /* 접이 칸의 값으로 옵션 줄 글 — 서버 `next_view.opt_words` 와 같은 낱말·같은 차례 */
  function foldWords(f){
    function el(n){return f.elements?f.elements[n]:null;}
    function v(n){var e=el(n);return e?String(e.value||''):'';}
    function on(n){var e=el(n);return !!(e&&e.checked);}
    var pc=v('pc'),p=(pc&&pc!=='-'?[pc+' 에서']:[]).concat([v('model')==='-'?'기본 모델':v('model'),v('effort')==='-'?'effort 기본':v('effort'),'컨텍스트 '+v('ctx_max')+'%']);
    var pm=v('perm_mode');if(pm&&pm!=='-')p.push('권한 모드 '+pm);
    var md=v('mode');if(el('mode')&&pm==='plan'&&md!=='probe')md='design';      /* 서버도 내린다(`launchmode.with_perm`). 칸이 없으면 방향이 없는 이슈다 */
    if(MODE[md])p.push(MODE[md]);
    if(on('notify'))p.push('폰 알림');
    if(on('skip_perms'))p.push(RISK);
    return p.join(' · ');
  }
  function words(f){
    var rnd=f.getAttribute('data-round')||'';
    if(f.classList&&f.classList.contains('lform'))return rnd+'회차: '+foldWords(f)+' — 접이에서 고친 값';
    return f.getAttribute('data-next-opts')||'';
  }
  function texts(f){
    var cur=parseInt(f.getAttribute('data-cur-round')||'0',10),bg=f.getAttribute('data-bg8')||'';
    var who=(cur?cur+'회차 세션':'세션')+(bg?'('+bg+')':'');
    var rnd=f.getAttribute('data-round')||'';
    var first=f.getAttribute('data-first')||(f.getAttribute('data-nolaunch')==='1'?'이 세션은 남은 일을 넘기고 쉬는 중이다.':'지금 쉬는 중이고 남긴 물음이 없다.');
    return {title:who+'을 멈추고 '+rnd+'회차를 띄울까?',
      why:first+' 멈춰도 대화 기록은 남는다. 누르는 사이 일을 다시 시작하면 멈추지 않고 아무것도 띄우지 않는다.',
      opt:words(f)};
  }
  var dlg=null,pend=null,closing=0;
  function build(){
    if(dlg)return dlg;
    dlg=document.createElement('dialog');
    dlg.className='lconfirm';dlg.setAttribute('aria-labelledby','lc-t');dlg.setAttribute('aria-describedby','lc-why');
    dlg.innerHTML='<div class="lc-in"><h2 id="lc-t"></h2><p id="lc-why" class="lc-why"></p><p class="lc-opt"></p>'
      +'<div class="lc-acts"><button type="button" class="btn sm ghost nx-b sec lc-keep" data-keep>그대로 두기</button>'
      +'<button type="button" class="btn sm stop lc-go" data-go><span class="msr" aria-hidden="true">restart_alt</span>'
      +' 멈추고 다시 띄우기</button></div></div>';
    document.body.appendChild(dlg);
    dlg.querySelector('[data-keep]').addEventListener('click',function(){shut();});
    dlg.querySelector('[data-go]').addEventListener('click',go);
    /* Esc — 창이 저절로 닫히는 대신 같은 움직임으로 닫는다 */
    dlg.addEventListener('cancel',function(e){e.preventDefault();shut();});
    /* 막 위를 누르면 닫힌다(창 안 여백은 `.lc-in` 이 차지해 막으로 안 읽힌다) */
    dlg.addEventListener('click',function(e){if(e.target===dlg)shut();});
    /* 어떤 길로 닫혔든(Esc 두 번에 브라우저가 바로 닫는 경우 포함) 다음 열림이 처음부터 들어오게 */
    dlg.addEventListener('close',function(){dlg.classList.remove('on');});
    return dlg;
  }
  function open(f,sub){
    var d=build(),t=texts(f);
    d.querySelector('#lc-t').textContent=t.title;
    d.querySelector('.lc-why').textContent=t.why;
    d.querySelector('.lc-opt').innerHTML=optHtml(t.opt);
    pend={f:f,sub:sub||null};
    clearTimeout(closing);
    if(!d.open){if(d.showModal)d.showModal();else d.setAttribute('open','');if(window.wdBack)window.wdBack.modal(d);}      /* 폰의 뒤로는 이 창만 닫는다(이슈 #20682) */
    d.querySelector('[data-keep]').focus();
    /* 막 보이게 된 창의 처음 꼴을 한 번 재게 한 뒤 켜야 들어오는 전환이 돈다 */
    void d.offsetWidth;d.classList.add('on');
  }
  function shut(after){
    var d=dlg;if(!d)return;
    d.classList.remove('on');
    var fin=function(){if(d.open){if(d.close)d.close();else d.removeAttribute('open');}if(after)after();};
    var ms=after?0:dur();
    clearTimeout(closing);
    if(ms)closing=setTimeout(fin,ms);else fin();
  }
  function go(){
    var p=pend;pend=null;if(!p)return;
    /* 창이 쌓은 기록 칸을 걷은 뒤에 보낸다 — 걷는 중에 보내면 되감기가 새 이동을 되돌린다(`wdBack.after`) */
    function past(fn){if(window.wdBack)window.wdBack.after(fn);else fn();}
    shut(function(){past(function(){
      var f=p.f;
      f.dataset.lcOk='1';
      f.removeAttribute('onsubmit');f.onsubmit=null;     /* 네이티브 확인은 창이 이미 받았다 */
      if(f.requestSubmit)f.requestSubmit(p.sub&&p.sub.form===f?p.sub:undefined);
      else{buzz();f.submit();}
    });});
  }
  /* 잡기 단계 — 폼의 onsubmit(네이티브 확인)과 셸 제출 가드보다 먼저 받는다 */
  document.addEventListener('submit',function(e){
    var f=e.target;
    if(!f||f.__sgGo||!f.matches||!f.matches('form[data-stop-first="1"]'))return;      /* `__sgGo` — 확인을 거친 폼을 비밀값 문(web/secretgate.js)이 다시 낸 것이다 */
    if(f.dataset.lcOk){delete f.dataset.lcOk;return;}
    e.preventDefault();e.stopPropagation();
    open(f,e.submitter);
  },true);

  /* ── ⑤ 접이의 쓰던 글(이슈 #20683) ─────────────────────────────────── */
  /* 띄우지 못한 답도 다른 주소로 돌려보내져 web/keep.js 는 받아짐으로 읽고 초안을 지운다. 보낼 때 한 벌 적어 두고 돌아온 주소로 가른다 —
     `launched=` 면 지우고(발사 전 확인 화면을 거친 성공은 초안이 남아 있다) 아니면 되돌린다. 그새 고친 글은 새 글이라 건드리지 않는다.
     한 벌은 보낸 그 주소에서만 쓰고 지운다 — 같은 탭의 다른 화면(다른 이슈 상세)은 읽기만 한다 */
  var SLIP='wd.launch.kept:'+(window.WD_BASE||'');
  function slip(v){
    try{
      if(v===undefined)return JSON.parse(sessionStorage.getItem(SLIP)||'null');
      if(v===null)sessionStorage.removeItem(SLIP);else sessionStorage.setItem(SLIP,JSON.stringify(v));
    }catch(e){}
    return null;
  }
  document.addEventListener('submit',function(e){
    var f=e.target,K=window.wdKeep,n=f&&f.getAttribute?f.getAttribute('data-draft')||'':'';
    if(e.defaultPrevented||!K||n.indexOf('launch:')!==0)return;
    var d=K.get(n);
    slip(d?{n:n,p:location.pathname,d:d}:null);
  });
  function kept(){
    var K=window.wdKeep,m=slip();
    if(!K||!m||!m.d||m.p!==location.pathname)return;
    slip(null);
    /* 연 때의 주소로 본다 — `launched=`·`look=` 는 셸이 곧 걷는다(web/toast_url.js) */
    var now=K.get(m.n),nav=null,q=location.search;
    try{nav=performance.getEntriesByType('navigation')[0];if(nav)q+='&'+nav.name.split('#')[0];}catch(e){}
    if(/[?&]launched=/.test(q)){if(now&&now.at===m.d.at)K.del(m.n);return;}
    if(!now&&(/[?&]look=/.test(q)||location.hash==='#launch')){
      K.set(m.n,m.d.v,m.d.base);K.restore(document);
      /* 닫힌 접이 안이면 남은 줄 모르고 다시 쓴다 */
      [].forEach.call(document.querySelectorAll('form[data-draft]'),function(f){
        if(f.getAttribute('data-draft')===m.n)for(var d=f.closest('details');d;d=d.parentElement&&d.parentElement.closest('details'))d.open=true;
      });
    }
  }

  /* 초안에서 고른 다른 PC 가 없어지고 「PC」 칸까지 사라졌다(이슈 #20676) — 고를 것이 없으니 어디서 뜨는지 말한다. 칸이 있으면 web/keep.js 가 다시 고르게 한다 */
  function lone(){
    [].forEach.call(document.querySelectorAll('form.lform[data-launch][data-draft]'),function(f){
      var d=window.wdKeep&&window.wdKeep.get(f.getAttribute('data-draft')),pc=d&&d.v&&d.v.pc,at=f.querySelector('.acts');
      if(!pc||pc==='-'||f.elements.pc||!at)return;
      var p=document.createElement('p');p.className='pc-why';
      p.textContent=f.hasAttribute('data-pc-unread')?'쓰던 글에서 고른 PC('+pc+')를 지금 고를 수 있는지 못 읽었다 — 새로 열어 「PC」 칸을 보고 띄워라'
        :'쓰던 글에서 고른 PC('+pc+')는 목록에서 없어졌다 — 관제소 PC 에서 뜬다';
      at.parentNode.insertBefore(p,at);
    });
  }
  function drafts(){kept();lone();}

  /* ── ② 진동·토스트 ─────────────────────────────────────────────────── */
  document.addEventListener('submit',function(e){
    var f=e.target;
    if(e.defaultPrevented||!f||f.__sgGo||!f.matches||!f.matches('form[data-launch]'))return;
    buzz();
  });
  function toast(){
    var t=document.querySelector('.toast.lt[data-launched]');if(!t)return;
    t.hidden=false;void t.offsetWidth;t.classList.add('on');
    setTimeout(function(){t.classList.remove('on');setTimeout(function(){t.remove();},dur());},K().note);
    var ln=line();if(ln){try{ln.focus({preventScroll:true});}catch(e){ln.focus();}}
  }

  /* ── ③ 도착 ────────────────────────────────────────────────────────── */
  function noLive(){return !document.querySelector('nav.faces[data-live="1"]');}
  function arrive(){
    if(location.hash.slice(1)!=='launch')return false;
    var ln=line();if(!ln||!noLive())return false;
    try{ln.scrollIntoView({block:'center'});}catch(e){}
    try{ln.focus({preventScroll:true});}catch(e){ln.focus();}
    return true;
  }

  /* ── ④ 다시 재기·접이 pf_seen ──────────────────────────────────────── */
  function syncFold(){
    var ln=line(),fold=document.querySelector('.lfold form.lform[data-launch]');
    var lf=ln&&ln.querySelector('form[data-launch]');
    if(!lf||!fold)return;
    var v=lf.getAttribute('data-pf-seen')||'';
    fold.setAttribute('data-pf-seen',v);
    var h=fold.querySelector('input[name=pf_seen]');if(h)h.value=v;
  }
  document.addEventListener('click',function(e){
    var a=e.target.closest&&e.target.closest('a[data-remeasure]');if(!a||!window.fetch)return;
    if(e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    var ln=a.closest('.nx-line');if(!ln)return;
    e.preventDefault();
    if(a.getAttribute('aria-disabled')==='true')return;
    a.setAttribute('aria-disabled','true');
    var w=ln.querySelector('.warnrow');
    var p=document.createElement('p');p.className='pend';p.textContent='본문 자원 다시 재는 중';
    if(w)w.replaceWith(p);else{var what=ln.querySelector('.what');if(what)what.appendChild(p);}
    fetch(a.getAttribute('data-remeasure'),{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok)throw new Error(r.status);return r.text();
    }).then(function(h){
      var t=document.createElement('template');t.innerHTML=h;
      var n=t.content.firstElementChild;if(!n)throw new Error('empty');
      if(ln.isConnected)ln.replaceWith(n);
      syncFold();
    }).catch(function(){location.href=a.href;});
  });
  /* 접이가 다른 PC 때문에 잠긴 채 열려 있다(이슈 #20676 — 띄웠는지 모른다) → 잠긴 단추. 머리 줄만 조각으로 갈리므로, 줄이 달라지면 화면을 한 번 다시 받아
     풀렸을 때 「PC」 칸과 단추만 옮긴다. 쓰던 글과 초점은 그대로다. 쪽을 받으면 열람이 적히니 보고 있는 화면에서만 한다 */
  function walled(f){
    var b=f&&f.querySelector('.acts button[type=submit].rk-lock[disabled]'),w=b&&b.nextElementSibling;
    return w&&w.classList.contains('pc-why')?b:null;
  }
  function foldForm(root){return root.querySelector('.lfold form.lform[data-launch]');}
  var told='';
  function unwall(){
    var ln=line(),f=foldForm(document),now=ln?ln.outerHTML:'';
    if(!walled(f)||!now||now===told||document.hidden||!window.fetch)return;
    told=now;
    fetch(location.pathname,{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok||r.redirected)throw new Error(r.status);return r.text();
    }).then(function(h){
      var n=foldForm(new DOMParser().parseFromString(h,'text/html')),b=walled(f);
      if(!n||!b||!f.isConnected||walled(n))return;
      var go=n.querySelector('.acts button[type=submit]'),was=f.querySelector('.pc-f'),pc=n.querySelector('.pc-f');
      /* 산 세션이 생겨 멈추고 띄우는 폼이 됐거나 칸이 달라졌으면 잠긴 채 둔다 — 새로 열어야 맞는 폼이다 */
      if(!go||!was!==!pc||f.getAttribute('data-stop-first')!==n.getAttribute('data-stop-first'))return;
      f.setAttribute('data-round',n.getAttribute('data-round')||'');
      b.nextElementSibling.remove();b.replaceWith(document.adoptNode(go));
      if(pc)was.replaceWith(document.adoptNode(pc));
      if(window.wdKeep)window.wdKeep.restore(f);
      syncFold();
    }).catch(function(){told='';});
  }
  document.addEventListener('visibilitychange',unwall);
  /* 머리 줄의 「뜰 PC」(이슈 #20676) — 고르면 단추 이름과 그 줄의 글이 따라간다. 뜰 곳이 막혀 잠긴 단추(`data-pc-shut`)는 다른 PC 를 고르면 풀린다. 저장소를 먼저
     골라야 하는 잠금(`data-pick-lock`)은 그대로 두고 풀릴 때의 글만 바꾼다 */
  document.addEventListener('change',function(e){
    var r=e.target;
    if(!r||!r.matches||!r.matches('input[data-pc-pick]')||!r.checked||!r.form)return;
    var box=r.closest('.pc-go'),b=r.form.querySelector('button[type=submit]'),lab=r.getAttribute('data-lab'),t=b&&b.querySelector('.rk-lt');
    box.querySelector('.pc-gn').textContent=r.getAttribute('data-to');
    box.querySelector('.pc-gw').textContent=r.getAttribute('data-why');
    if(!t)return;
    if(b.hasAttribute('data-label'))b.setAttribute('data-label',lab);
    if(b.hasAttribute('data-pick-lock'))return;
    t.textContent=lab;
    if(b.hasAttribute('data-pc-shut')){b.disabled=false;b.classList.remove('rk-lock');b.removeAttribute('data-pc-shut');}
  });
  var head=document.querySelector('.id-head');
  if(head&&window.MutationObserver){
    new MutationObserver(function(){syncFold();unwall();var ln=line();if(ln&&window._keepTab)_keepTab(ln);}).observe(head,{childList:true});     /* 편 「바꾸기」는 줄이 갈려도 펴져 있다 */
  }

  syncFold();
  told=line()?line().outerHTML:'';
  /* 셸 번들(web/keep.js)이 이 조각보다 늦게 도는 화면이 있다 */
  if(window.wdKeep||document.readyState!=='loading')drafts();else document.addEventListener('DOMContentLoaded',drafts);
  toast();
  /* 문서 끝에서 한 번, load 뒤 한 번 더 — 브라우저의 조각 스크롤이 늦게 오면 그 뒤에 다시 맞춘다 */
  if(arrive())window.addEventListener('load',function(){setTimeout(arrive,0);},{once:true});
  window.addEventListener('hashchange',arrive);
})();
