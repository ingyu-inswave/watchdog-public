(function(){
  /* 예약 창(이슈 #20018 판 4, `resv_view.py`) — `a[data-resv]` 를 누르면 그 주소의 조각(`&frag=1`)을 받아 `<dialog class="rsv">` 로 띄운다. 데스크톱은
     오른쪽 판, 폰은 아래 시트 꼴(CSS)이고 지금 화면의 시트와 판 위에도 뜬다. 같은 주소를 새 탭으로 열면 화면 한 장이고 거기서도 아래 `init` 이 돈다.
     서버 마크업의 손잡이:
       .rsv-in[data-rs="N"]     뿌리. 링크 `[data-rs-x]` 는 닫기
       form[data-rs-do=book]    `at`(날짜 또는 pick)·`day`·`cond`. 속성 — data-min 가장 이른 날, data-busy 그날 예약 수, data-was-text 지금 예약,
                                data-was-at·data-was-cond 변경 창의 지금 값(둘 다 그대로면 단추가 잠긴다), data-other(·-k) 이보다 늦게 잡아도 먼저 뜨는 판
       form[data-rs-do=cancel]  취소. 지금 띄우기는 머리 줄과 같은 띄우기 폼(`data-launch`)이라 여기서 안 보낸다
       [data-rs-to]·[data-rs-cond]·[data-rs-lab]·[data-rs-day]   고른 것을 따라 바뀌는 글
     보내기는 `fmt=json` 이다. 받아졌으면 창을 닫고 `wdDiag.said` 로 머리 줄과 시트에 한 일을 남긴다. 거절은 창 안에 서고 고른 것은 그대로다.
     폰 뒤로 가기는 창만 닫는다 — 열 때 기록 칸(`{rsv:1}`)을 하나 쌓고 다른 길로 닫으면 걷는다(web/talkmedia.js 와 같은 방법). */
  if(window.wdResv)return;
  var WEEK='일월화수목금토',AT='08:00',LOST='보냈는지 모른다 — 다시 열어 지금 예약을 본다';
  function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function ic(n){return '<span class="msr" aria-hidden="true">'+n+'</span>';}
  function q(r,s){return r.querySelector(s);}
  function isDay(v){return /^\d{4}-\d{2}-\d{2}$/.test(v||'');}
  /* 「12-13(일) 08:00」 — 서버 `diagnose.at_text` 와 같은 글 */
  function text(day){return day.slice(5)+'('+WEEK.charAt(new Date(day+'T00:00:00Z').getUTCDay())+') '+AT;}
  function squash(s){return String(s||'').replace(/\s+/g,' ').trim();}

  /* ── 고른 것에 글과 단추를 맞춘다 ── */
  function chosen(f){
    var r=q(f,'input[name=at]:checked'),v=r?r.value:'';
    if(v==='pick')v=q(f,'input[name=day]').value;
    return isDay(v)&&v>=f.getAttribute('data-min')?v:'';
  }
  function sync(f){
    var at=chosen(f),day=q(f,'input[name=day]').value,busy={};
    try{busy=JSON.parse(f.getAttribute('data-busy')||'{}');}catch(e){}
    var was=f.getAttribute('data-was-at'),edit=was!==null,said=f.getAttribute('data-was-text'),go=q(f,'[data-rs-go]'),lab=q(f,'[data-rs-lab]');
    q(f,'[data-rs-day]').textContent=q(f,'input[value=pick]').checked&&isDay(day)?text(day)+(busy[day]?' · 그날 예약 '+busy[day]+'건':''):'';
    var moved=!edit||at!==was,cond=edit&&squash(f.elements.cond.value)!==squash(f.getAttribute('data-was-cond'));
    var other=f.getAttribute('data-other'),first=at&&other&&other<at?text(other)+' · 판 '+f.getAttribute('data-other-k'):at?text(at):'';
    q(f,'[data-rs-to]').innerHTML=!at?esc(said)+' '+ic('arrow_right_alt')+'<span class="sr">에서</span><b>아직 안 고름</b>'
      :first===said?'<span>'+esc(said)+' 그대로</span>'
      :esc(said)+' '+ic('arrow_right_alt')+'<span class="sr">에서</span><b>'+esc(first)+'</b>';
    var c=q(f,'[data-rs-cond]');if(c)c.innerHTML=cond?'<b>적은 글로 바뀐다</b>':'<span>그대로</span>';
    lab.textContent=!at?'날짜를 고른다':moved?text(at)+' 예약':cond?'먼저 잴 것 바꾸기':'바꾼 것이 없다';
    go.disabled=!!f._busy||!at||!(moved||cond);
  }
  function init(root){
    var f=q(root,'form[data-rs-do=book]');if(!f)return;
    var up=function(){sync(f);};
    f.addEventListener('input',up);f.addEventListener('change',up);
    /* 날짜 고르기를 고르면 그 칸으로 이어 간다 — 줄을 화살표로 지나갈 때는 초점을 안 뺏는다 */
    q(f,'input[value=pick]').addEventListener('click',function(e){
      if(!e.detail)return;
      var d=q(f,'input[name=day]');d.focus({preventScroll:true});try{d.showPicker();}catch(x){}
    });
    sync(f);
  }

  /* ── 창 ── */
  var D=null,opener=null,open=false,skip=0,timer=0,turn=0,src='';
  function mine(){try{return !!(history.state&&history.state.rsv);}catch(e){return false;}}
  function dur(){
    if(window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches)return 0;
    var v=parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--t-med'));return isNaN(v)?300:v;
  }
  function build(){
    if(D)return;
    D=document.createElement('dialog');D.className='rsv';D.setAttribute('aria-labelledby','rsv-t');
    document.body.appendChild(D);
    D.addEventListener('cancel',function(e){e.preventDefault();hide();});          /* Esc 와 안드로이드의 뒤로 가기 */
    D.addEventListener('click',function(e){if(e.target===D)hide();});              /* 막 — 창 안 여백은 `.rsv-in` 이 차지한다 */
    D.addEventListener('close',function(){if(open)hide(false,true);});             /* 브라우저가 바로 닫았다(Esc 두 번) */
  }
  function focusFirst(){
    var i=q(D,'input[name=at]:checked')||q(D,'#rsv-t');if(i)i.focus({preventScroll:true});
  }
  function fill(html){D.innerHTML=html;init(D);focusFirst();}
  function fail(html){
    fill('<div class="rsv-in"><div class="rsv-h"><h2 id="rsv-t" tabindex="-1">예약</h2><a class="rsv-x" data-rs-x href="'+esc(src)+'">닫기</a></div>'
      +(html||'<p class="dgn-fail">예약 창을 읽지 못했다 — 관제소에 닿지 않는다</p>')
      +'<div class="rsv-foot"><button type="button" class="btn ghost" data-rs-again>'+ic('refresh')+' 다시 받기</button></div></div>');
  }
  function load(){
    var me=++turn;
    fetch(src+(src.indexOf('?')<0?'?':'&')+'frag=1',{credentials:'same-origin',cache:'no-store'})      /* 다시 챙길 날 창(web/recheck.js)의 주소는 물음표가 없을 수 있다 */.then(function(r){
      return r.text().then(function(h){return {ok:r.ok,html:h};});
    }).then(function(x){
      if(me!==turn||!open)return;
      if(x.html.indexOf('rsv-in')<0){fail(x.html.indexOf('dgn-fail')>=0?x.html:'');return;}
      fill(x.html);
    }).catch(function(){if(me===turn&&open)fail('');});
  }
  function show(a){
    build();clearTimeout(timer);
    /* 행 메뉴에서 열었으면 메뉴를 닫고, 닫은 뒤에는 그 메뉴 단추로 돌아온다 */
    var m=a.closest('details.rowmenu');if(m)m.open=false;
    opener=m&&q(m,'summary')||a;src=a.href;
    D.innerHTML='<div class="rsv-in"><p class="dgn-fail" id="rsv-t" tabindex="-1">예약을 읽는 중</p></div>';
    if(!D.open)D.showModal();
    if(!open){open=true;if(!mine())try{history.pushState({rsv:1},'');}catch(e){}}
    q(D,'#rsv-t').focus({preventScroll:true});
    void D.offsetWidth;D.classList.add('on');      /* 처음 꼴을 한 번 재게 한 뒤 켜야 들어오는 전환이 돈다 */
    load();
  }
  /* 닫기 — 뒤로 가기(`pop`)가 아니면 열 때 쌓은 기록 칸을 걷는다. 그 popstate 는 늦게 와서 하나 거른다 */
  function hide(pop,now,after){
    if(!open){if(after)after();return;}
    open=false;turn++;D.classList.remove('on');
    if(!pop&&mine()){skip++;try{history.back();}catch(e){skip--;}}
    var fin=function(){
      var to=opener&&opener.isConnected?opener:null;opener=null;
      if(D.open)D.close();D.innerHTML='';if(to)to.focus({preventScroll:true});if(after)after(to);
    };
    clearTimeout(timer);
    var ms=now?0:dur();if(ms)timer=setTimeout(fin,ms);else fin();
  }
  window.addEventListener('popstate',function(){
    if(skip>0){skip--;return;}
    if(open&&!mine())hide(true);
  });
  /* 창을 연 채 떠났다가(지금 띄우기) 뒤로 가기로 돌아왔다 — 창 없는 빈 칸이라 걷는다 */
  window.addEventListener('pageshow',function(){
    if(!mine())return;
    if(open)hide(false,true);else{skip++;history.back();}
  });

  document.addEventListener('click',function(e){
    var t=e.target;if(!t.closest||e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    var a=t.closest('a[data-resv]');
    if(a){if(window.fetch&&window.HTMLDialogElement){e.preventDefault();show(a);}return;}
    if(!D||!D.contains(t))return;
    if(t.closest('[data-rs-x]')){e.preventDefault();hide();}
    else if(t.closest('[data-rs-again]')){t.closest('[data-rs-again]').disabled=true;load();}
  });

  /* 글 칸의 Ctrl+Enter — 창이 떠 있는 동안 셸 단축키(web/keys.js)는 쉰다 */
  document.addEventListener('keydown',function(e){
    var t=e.target;if(e.key!=='Enter'||!(e.ctrlKey||e.metaKey)||e.defaultPrevented||!t.matches||!t.matches('dialog.rsv textarea'))return;
    e.preventDefault();t.form.requestSubmit();
  });

  /* ── 보내기 ── */
  function lock(root,on){
    [].forEach.call(root.querySelectorAll('form[data-rs-do]'),function(f){
      f._busy=on;
      if(f.getAttribute('data-rs-do')==='book')sync(f);else q(f,'[data-rs-go]').disabled=on;
    });
  }
  /* 거절은 누른 단추 위에 선다. 그새 바뀌었으면 낡은 창이라 지금 값으로 다시 열게 한다 */
  function refuse(f,said,stale){
    var ft=q(f,'.rsv-foot')||f,old=q(f.closest('.rsv-in'),'.rsv-err');if(old)old.remove();
    var p=document.createElement('div');p.className='rsv-err';p.setAttribute('role','alert');
    p.innerHTML=ic('priority_high')+'<span class="t"></span>'+(stale&&D&&D.contains(f)?'<button type="button" class="btn sm ghost nx-b" data-rs-again>다시 열기</button>':'');
    q(p,'.t').textContent=said;
    ft.insertBefore(p,ft.firstChild);
  }
  function said(n,j){
    if(window.wdDiag){
      hide(false,false,function(to){          /* 누른 단추가 새 조각과 함께 사라졌으면 초점은 그 줄로 */
        var r=q(document,'[data-dg="'+n+'"][data-src]')||q(document,'[data-dg="'+n+'"]');
        if(r&&!to){if(!r.hasAttribute('tabindex'))r.tabIndex=-1;r.focus({preventScroll:true});}
      });
      window.wdDiag.said(n,j);return;
    }
    /* 진단이 없는 화면(이슈 목록) — 창이 닫힌 뒤 목록을 다시 받게 알린다(web/flow.js 가 받으면 기본 동작을 막는다). 받는 쪽이 없으면 쪽을 다시 연다 */
    hide(false,false,function(){
      var ev=new CustomEvent('wd:diag',{cancelable:true,detail:{iid:+n,ok:!!j.ok,said:j.said,undo:false}});
      if(!document.dispatchEvent(ev))return;
      if(j.lost){if(window.wdFresh&&wdFresh.toast)wdFresh.toast('#'+n+' '+j.said);return;}      /* 닿지 않는 쪽을 다시 열면 보던 화면까지 잃는다 */
      if(window.wdFresh&&wdFresh.note)wdFresh.note('#'+n+' '+j.said);
      (function go(){if(mine())setTimeout(go,20);else location.reload();})();      /* 기록 칸을 걷은 뒤에 */
    });
  }
  document.addEventListener('submit',function(e){
    var f=e.target;if(e.defaultPrevented||!f.matches||!f.matches('form[data-rs-do]')||!window.fetch)return;
    e.preventDefault();if(f._busy||q(f,'[data-rs-go]').disabled)return;
    var root=f.closest('.rsv-in'),n=root.getAttribute('data-rs'),fd=new FormData(f);
    fd.set('fmt','json');lock(root,true);
    fetch(f.action,{method:'POST',credentials:'same-origin',body:new URLSearchParams(fd)}).then(function(r){
      return r.json().then(function(j){return {code:r.status,j:j};});
    }).then(function(x){
      if(x.j.ok&&root.closest('.rsv-pg')){location.href=q(root,'[data-rs-x]').href;return;}
      if(x.j.ok||!root.isConnected){said(n,x.j);return;}      /* 답이 오기 전에 창을 닫았으면 거절도 머리 줄에 남긴다 */
      lock(root,false);refuse(f,x.j.said,x.code===409);
      if(x.code===409&&window.wdDiag)window.wdDiag.again(n);      /* 뒤 화면도 낡았다 */
    },function(){if(root.isConnected){lock(root,false);refuse(f,LOST,true);}else said(n,{ok:false,said:LOST,lost:true});});
  });

  var pg=document.querySelector('.rsv-pg .rsv-in');if(pg)init(pg);
  window.wdResv={show:show,hide:function(after){hide(false,false,after);}};      /* after: 닫히고 난 뒤(다시 챙길 날 창, web/recheck.js) */
})();
