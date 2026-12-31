/* 이 일 지켜보기(이슈 #20791) — 이슈 화면의 머리 단추(`[data-pact="id-watch"]`), 더 보기의 줄(`[data-lw-name]`), 꼬리 줄 아래의 켜짐 줄(`[data-lw-at]`).
   마크업은 `livewatch_view` 가 짓는다.
   ① 켜고 끄기 — 폼(`form[data-lw]`)을 fetch 로 보내고 답의 글로 단추와 줄을 바꾼다. 쪽은 안 떠난다. 토글이 아니라 뜻(`act`)을 보내므로 다른
      화면이 먼저 바꿨어도 안전하다. 폰의 칸은 web/fab.js 가 머리 단추를 대신 누르고, 칸의 이름과 켜짐은 단추의 `data-on` 을 보고 web/idacts.js 가 맞춘다.
   ② 알림 막대 — 폰은 켤 때도 끌 때도 되돌리기 10초를 단다(＋ 는 내려 읽는 중에도 눌러 위쪽의 줄이 안 보일 수 있다). 데스크톱은 단추와 줄이
      보이므로 켤 때는 다른 이슈를 밀어냈을 때만이고, 끌 때는 늘이다.
   ③ 못 켜는 까닭의 창 — `wdWatch.why({head,text,go,href})`. 대화 면 ⋮ 메뉴(web/talkmenu.js)도 부른다. 꼴은 `dialog.lconfirm`(web/launch.js 와 같다)이다.
   ④ 줄을 다시 묻는다 — 켜진 동안 답의 `next` 초마다(폰에 세우는 중 3초, 그 밖 60초). 화면이 숨으면 쉬고, 다시 보이면 꺼져 있어도 한 번 묻는다.
      폰에서 그만둔 것, 시간이 다 된 것, 다른 기기에서 켠 것을 이 길로 안다. 값을 바꿔 머리의 자리들이 새로 오면(`wd:parts`) 줄의 자리도 새것이라 다시 잰다.
   스크립트가 없으면 폼이 보통으로 나가고 이 화면으로 돌아온다. */
(function(){
  if(window.wdWatch)return;
  var UNDO_MS=10000,SAY_MS=4000,WAIT_MS=30000,AGAIN_MS=400,NAME=['이 일 지켜보기','그만 지켜보기'],
      TIP=['이 일 지켜보기 — 단계를 폰 잠금 화면에 세운다','그만 지켜보기 — 폰에 세운 알림을 내린다'];

  /* ── ③ 까닭의 창 ── */
  var dlg=null,from=null;
  function past(fn){if(window.wdBack)window.wdBack.after(fn);else fn();}
  function shut(){
    if(!dlg||!dlg.open)return;
    dlg.classList.remove('on');dlg.close();
    if(window._kb0)_kb0.giveBack(dlg,from,document.querySelector('.fabmain'));
  }
  function why(w){
    if(!dlg){
      dlg=document.createElement('dialog');dlg.className='lconfirm';
      dlg.setAttribute('aria-labelledby','lw-t');dlg.setAttribute('aria-describedby','lw-w');
      dlg.innerHTML='<div class="lc-in"><h2 id="lw-t"></h2><p id="lw-w"></p><div class="lc-acts">'
        +'<button type="button" class="btn sm ghost lc-keep">닫기</button><a class="btn sm"></a></div></div>';
      document.body.appendChild(dlg);
      dlg.querySelector('button').addEventListener('click',shut);
      dlg.addEventListener('cancel',function(e){e.preventDefault();shut();});
      dlg.addEventListener('click',function(e){
        if(e.target===dlg){shut();return;}
        var a=e.target.closest('a');
        if(!a||a._go){if(a)a._go=0;return;}
        if(e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
        /* 창이 쌓은 기록 칸을 걷은 뒤에 간다 — 걷는 중에 가면 되감기가 새 이동을 되돌린다 */
        e.preventDefault();shut();past(function(){a._go=1;a.click();});
      });
    }
    from=document.activeElement;
    dlg.querySelector('h2').textContent=w.head;dlg.querySelector('p').textContent=w.text;
    var a=dlg.querySelector('a');a.textContent=w.go;a.setAttribute('href',w.href);
    if(!dlg.open){dlg.showModal();if(window.wdBack)window.wdBack.modal(dlg);}
    a.focus();void dlg.offsetWidth;dlg.classList.add('on');
  }
  window.wdWatch={why:why,NAME:NAME};

  /* 줄의 자리와 머리 단추는 값을 바꾸면 새로 온다(web/idvals.js) — 쓸 때마다 찾는다 */
  function box(){return document.querySelector('[data-lw-at]');}
  function head(){return document.querySelector('[data-pact="id-watch"]');}
  if(!box()||!window.fetch||!window.URLSearchParams)return;
  function all(s){return [].slice.call(document.querySelectorAll(s));}
  function phone(){return !!(window.esqSwipe&&esqSwipe.phone());}
  function hold(ms){if(window.wdFresh&&wdFresh.hold)wdFresh.hold(ms);}
  function say(text,undo){
    var f=window.nxToast||(window.esqSwipe&&esqSwipe.toast);
    if(f)f(text,undo||null,0,null,undo?UNDO_MS:SAY_MS);
  }

  /* ── 서버가 말한 지금으로 바꾼다 ── */
  function face(on){
    var b=head();
    all('form[data-lw] input[name=act]').forEach(function(i){i.value=on?'off':'on';});
    all('form[data-lw] [data-lw-name]').forEach(function(n){n.textContent=NAME[on?1:0];});
    all('form[data-lw] .msr').forEach(function(n){n.classList.toggle('msr--fill',on);});
    if(b){
      b.classList.toggle('ghost',!on);b.setAttribute('aria-pressed',String(on));
      b.setAttribute('data-tip',TIP[on?1:0]);b.setAttribute('title',TIP[on?1:0]);
      if(window.wdTip)wdTip.again();
      if(b.getAttribute('data-on')!==(on?'1':'0'))b.setAttribute('data-on',on?'1':'0');
    }
  }
  function put(j){
    var at=box(),line=j.line||'';
    face(!!j.on);
    if(at){
      if(at.innerHTML!==line)at.innerHTML=line;      /* 같은 글을 다시 넣으면 화면 읽기가 또 읽는다 */
      at.setAttribute('data-next',j.next||0);
    }
    arm();
  }

  /* ── ④ 다시 묻기 ── */
  var timer=0,turn=0,busy=false;
  function wait(){var at=box();return at?+at.getAttribute('data-next')||0:0;}
  function arm(){
    clearTimeout(timer);timer=0;
    var s=wait();
    if(s&&document.visibilityState!=='hidden')timer=setTimeout(pull,s*1000);
  }
  function pull(){
    clearTimeout(timer);timer=0;
    if(busy||!box())return;
    var mine=++turn;
    fetch(box().getAttribute('data-lw-at'),{credentials:'same-origin',cache:'no-store'}).then(function(r){return r.ok?r.json():null;})
      .then(function(j){if(mine!==turn||busy)return;if(j&&j.ok)put(j);else arm();},function(){if(mine===turn)arm();});
  }
  document.addEventListener('visibilitychange',function(){if(document.visibilityState==='hidden'){clearTimeout(timer);timer=0;}else seen();});
  window.addEventListener('pageshow',function(e){if(e.persisted)seen();});
  /* 다시 보였다 — 단추가 있으면 꺼져 있어도 한 번 묻는다. 닫혀서 단추가 걷힌 이슈는 켜져 있을 때만이다 */
  function seen(){if(head()||wait())pull();}
  document.addEventListener('wd:parts',function(e){
    if(e.detail.names.indexOf('watch')<0||busy)return;
    var b=head();if(b)face(b.getAttribute('data-on')==='1');      /* 더 보기의 줄은 새로 오지 않는다 */
    turn++;arm();
  });

  /* ── ① 누름 ── */
  var till=0;      /* 답이 두 번 누름 사이에 오면 둘째 누름이 방금 한 것을 되돌린다 — 답 뒤 잠깐은 안 받는다. 알림 막대의 「되돌리기」는 답 뒤에 서는 딴 단추라 받는다 */
  function press(f,act){
    if(busy||(act!=='undo'&&Date.now()<till))return;
    busy=true;turn++;hold(WAIT_MS);
    var body=new URLSearchParams(new FormData(f));body.set('act',act);body.set('fmt','json');
    var ctl=window.AbortController?new AbortController():null,t=ctl&&setTimeout(function(){ctl.abort();},WAIT_MS);
    fetch(f.action,{method:'POST',body:body,credentials:'same-origin',cache:'no-store',headers:{Accept:'application/json'},signal:ctl?ctl.signal:undefined})
      .then(function(r){return r.json();}).then(null,function(){return null;}).then(function(j){
        clearTimeout(t);busy=false;till=Date.now()+AGAIN_MS;hold(0);
        if(!j||typeof j.on!=='boolean'){say(j&&j.said||'지켜보기를 바꾸지 못했다. 다시 누른다');arm();return;}
        put(j);
        if(j.why){why(j.why);return;}
        if(j.ok&&!phone()&&!(act==='on'?j.swapped:act==='off'?j.undo:/·/.test(j.said)))return;      /* ② 데스크톱은 보이는 것을 되풀이해 말하지 않는다 */
        if(j.undo)hold(UNDO_MS);
        say(j.said,j.undo?function(){press(f,'undo');}:null);
      });
  }
  window.addEventListener('submit',function(e){
    var f=e.target;
    if(e.defaultPrevented||!f||f.__sgGo||!f.matches||!f.matches('form[data-lw]'))return;
    e.preventDefault();
    if(phone()&&window.esqFeel)esqFeel.buzz();
    if(f.closest('.sheet')&&window.esqSheet)esqSheet.close();      /* 폰의 더 보기 시트 — 결과는 그 밑의 줄과 막대에 선다 */
    press(f,f.elements.act.value);
  },true);
  arm();
})();
