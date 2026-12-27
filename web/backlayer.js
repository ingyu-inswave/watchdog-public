/* 뜬 것이 쌓는 기록 한 칸(이슈 #20682) — `window.wdBack`. 폰의 뒤로 한 번은 맨 위에 뜬 창 하나만 닫는다.
   - `modal(창)` 은 `showModal()` 바로 뒤에, `fold(details)` 는 접이에 한 번, `panel(판, 닫기, 열렸나)` 는 `hidden` 으로 여닫는 판에 여닫을 때마다 부른다. 열리면 `{bk:<깊이>}` 를 쌓고, 뒤로면 닫고, 다른 길로
     닫히면(단추·Esc·안드로이드가 스스로 닫음 — `close`·`toggle` 만 온다) 그 칸을 걷는다. 폰(`esqFeel.phone`)이 아니면 아무 일도 안 한다.
   - `after(fn)` 은 걷는 중이면 그 popstate 뒤에, 아니면 바로 부른다 — 닫자마자 제출하거나 `history.back()` 하는 자리가 쓴다. 안 기다리면
     되감기가 새 이동을 되돌린다. `leave(fn)` 은 열린 것을 모두 닫고서 그렇게 한다.
   - 걷기는 한 틱 모아 `history.go(-n)` 한 번이다. 그 틱 앞에 선 창은 남은 칸을 물려받고(새로 쌓지 않는다), `go` 를 낸 뒤에 선 창은 popstate 를
     기다렸다 쌓는다 — 바로 쌓으면 앞 창의 되감기가 새 창까지 닫는다.
   - 열린 것이 있는 동안 뿌리에 `bk-open` 이 붙는다(폰 껍데기의 겹침 표 `web/stage.js` `OPEN_SEL.bk`). 칸이 껍데기 안이면 `history.go` 는
     갈고리(web/pane.js `hookHistory`)를 지나 이 문서의 남은 칸을 걷는다.
   - 펴진 접이는 화면을 안 막는다. 그 채로 링크나 폼을 누르면 접고 칸을 걷은 뒤에 다시 누른다 — 안 걷으면 앞 화면과의 사이에 빈 칸이 남아 뒤로가 헛돈다.
   - 우리 칸에 내려앉은 popstate 는 다른 듣개에 안 넘긴다 — 셸 시트와 ＋ 는 제가 남긴 칸이 있으면 아무 popstate 에나 한 칸 더 물러선다. */
(function(){
  if(typeof window==='undefined'||window.wdBack)return;
  var W=window, L=[], wait=[], going=false, tick=0, late=0, cold=false;
  var LOST=1500;       /* popstate 가 안 오면(껍데기가 칸을 걷었다) 기다리던 일을 놓아 준다 */

  /* 열린 수와 지금 기록 칸의 깊이 → 뒤로가 닫을 수, 또는 걷을 칸 수 */
  function plan(open, at){ return at<open?{close:open-at}:at>open?{rewind:at-open}:{}; }

  function at(){ try{ var s=W.history.state; return s&&s.bk>0?+s.bk:0; }catch(e){ return 0; } }
  function phone(){ var F=W.esqFeel; return !!(F&&F.phone&&F.phone()); }
  function held(){ var n=0, i; for(i=0;i<L.length;i++)if(L[i].on)n++; return n; }
  function mark(){ document.documentElement.classList.toggle('bk-open', L.length>0); }
  /* 닫힌 것을 뺀다 — 창의 `close` 사건은 한 박자 늦어 사건이 아니라 창에 묻는다 */
  function sweep(){ L=L.filter(function(x){ return x.up()&&x.el.isConnected!==false; }); mark(); }

  /* 돌아올 칸은 굴림을 되살리지 않게 둔다(이슈 #20741) — 폰 껍데기에서 주소에 `#` 자리가 있으면(목록에서 연 대화) 칸을 걷을 때 브라우저가 그 자리로
     굴러가 읽던 줄을 잃는다. 다 걷고 나면 처음 값으로 돌린다 — 다른 화면에 갔다 오는 되살리기는 그대로다 */
  var sr=null;
  function still(k){ var H=W.history; if(!k||sr===null)sr=H.scrollRestoration||'auto'; H.scrollRestoration='manual'; }
  function ease(){ setTimeout(function(){ if(at()||held())return; try{ W.history.scrollRestoration=sr||'auto'; }catch(e){} sr=null; }, 0); }

  /* 칸 하나 — 닫힌 창이 남긴 칸이 있으면 그것을 물려받는다. 사람의 뒤로 뒤에 누름 없이 선 창(cold — 보낸 것의 답이 여는 확인 창)은 다음 누름이
     쌓는다: 누름 없이 쌓으면 안드로이드 Chrome 의 다음 뒤로가 이 문서의 칸을 모두 건너뛰어 관제소를 떠난다 */
  function place(x){
    var k=held();
    if(at()<=k&&cold)return;
    x.on=true;
    if(at()>k)return;
    try{ still(k);W.history.pushState({bk:k+1}, '');W.history.scrollRestoration=sr||'auto'; }catch(e){ L.splice(L.indexOf(x), 1); mark(); }
  }
  function add(el, shut, open, up){
    if(!el||!phone())return;
    up=up||function(){ return el.open; };
    if(!up())return;
    sweep();
    for(var i=0;i<L.length;i++)if(L[i].el===el)return;
    var x={el:el, shut:shut, fold:!!open, up:up, on:false};
    L.push(x);mark();
    if(!going)place(x);
  }
  function closed(){ sweep(); soon(); }

  /* 걷기 */
  function soon(){ if(!tick&&!going&&at()>held())tick=setTimeout(rewind, 0); }
  /* 앞의 n 칸이 이 문서의 것인가 — 새로 실린 문서가 `bk` 칸에 섰는데 앞 칸이 다른 문서면 물러서는 것이 화면을 바꾼다 */
  function kin(n){
    try{
      var N=W.navigation, es, c, i;
      if(!N||!N.entries||!N.currentEntry)return true;
      es=N.entries();c=N.currentEntry.index;
      for(i=1;i<=n;i++)if(!es[c-i]||!es[c-i].sameDocument)return false;
    }catch(e){}
    return true;
  }
  function rewind(){
    tick=0;sweep();
    var n=plan(held(), at()).rewind;
    if(n&&!kin(n)){ try{ W.history.replaceState(null, ''); }catch(e){} n=0; }
    if(!n){ settle(); return; }
    going=true;
    late=setTimeout(function(){ going=false;settle(); }, LOST);
    try{ W.history.go(-n); }catch(e){ clearTimeout(late);going=false;settle(); }
  }
  /* 다 걷었다 — 기다리던 창의 칸을 쌓고 기다리던 일을 부른다 */
  function settle(){
    var i, xs=L.slice(), f=wait;
    for(i=0;i<xs.length;i++)if(!xs[i].on)place(xs[i]);
    wait=[];
    for(i=0;i<f.length;i++)f[i]();
  }
  function after(fn){
    sweep();soon();
    if(going||tick)wait.push(fn);else fn();
  }

  /* 접이를 편 채 화면을 떠나는 누름 — 접고 걷은 뒤 다시 누른다(그때는 펴진 접이가 없어 그대로 지나간다) */
  function unfold(e, again){
    /* 서랍 순서 바꾸기 동안(`tk-dedit`)의 칸 누름은 고르기다 — web/talkdrawer.js 가 먹게 둔다 */
    var xs=L.filter(function(x){ return x.fold&&x.up()&&!(x.el.closest&&x.el.closest('.tk-dedit')); }), i;
    if(!xs.length)return;
    e.preventDefault();e.stopImmediatePropagation();
    for(i=0;i<xs.length;i++)xs[i].shut(xs[i].el);
    after(again);
  }
  document.addEventListener('click', function(e){
    var a=e.target&&e.target.closest?e.target.closest('a[href]'):null;
    if(!a||e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey||(a.target&&a.target!=='_self'))return;
    unfold(e, function(){ a.click(); });
  }, true);
  document.addEventListener('submit', function(e){
    var f=e.target, b=e.submitter;
    if(e.defaultPrevented||!f||!f.requestSubmit)return;
    unfold(e, function(){ f.requestSubmit(b||undefined); });
  }, true);

  /* 누름이 왔다 — 못 쌓은 칸을 이 누름 안에서 쌓는다 */
  function warm(e){
    if(!e||e.key!=='Escape')cold=false;
    if(e&&e.type==='click'&&!going){ sweep(); L.slice().forEach(function(x){ if(!x.on)place(x); }); }
  }
  ['pointerdown', 'keydown', 'click'].forEach(function(t){ W.addEventListener(t, warm, true); });

  /* 듣개가 다른 popstate 듣개보다 먼저 돌게 잡기 단계에 단다 */
  W.addEventListener('popstate', function(e){
    var ours=going, p, n, i, x;
    if(!ours)cold=true;
    sweep();
    p=plan(held(), at());
    if(at()&&(ours||p.close||p.rewind))e.stopImmediatePropagation();
    if(!at()&&(ours||p.close))ease();
    n=p.close||0;
    for(i=L.length-1;i>=0&&n>0;i--)if(L[i].on){ x=L.splice(i, 1)[0];n--;x.shut(x.el); }
    mark();
    /* 기다리던 일은 다음 틱에 — 이 popstate 를 듣는 다른 스크립트와 굴림 되살리기가 먼저 끝나게(web/fab.js 와 같다) */
    if(ours){ clearTimeout(late);late=setTimeout(function(){ going=false;if(plan(held(), at()).rewind)rewind();else settle(); }, 0); }
    else soon();
  }, true);
  /* 창을 연 채 떠났다가 돌아왔다 — 새로 실린 문서면 열린 것 없이 `bk` 칸에 서 있다 */
  W.addEventListener('pageshow', closed);

  W.wdBack={
    modal:function(d){
      if(!d)return;
      if(!d.__wdBack&&phone()){ d.__wdBack=1;d.addEventListener('close', closed); }
      add(d, function(el){ try{ el.close(); }catch(e){ el.removeAttribute('open'); } });
    },
    fold:function(d){
      if(!d)return;
      function see(){ if(d.open)add(d, function(el){ el.open=false; }, true);else closed(); }
      if(!d.__wdBack){ d.__wdBack=1;d.addEventListener('toggle', see); }
      if(d.open)see();
    },
    /* `up` 은 열렸는지 묻는 함수다(닫는 움직임 동안 `hidden` 이 늦는 판). 없으면 `hidden` 을 본다. `stay` 면 링크나 폼을 눌러 떠나도 닫지 않는다 —
       돌아온 문서가 다시 세우고 남은 칸을 물려받는 것(「녹음한 생각」의 고르기, 이슈 #20744)이 준다 */
    panel:function(el, shut, up, stay){
      if(!el)return;
      up=up||function(){ return !el.hidden; };
      if(up())add(el, shut, !stay, up);else closed();
    },
    after:after,
    /* 바깥이 이 문서를 갈기 전에 부른다(web/secwin.js) — 열린 것을 모두 닫고 그 칸을 걷은 뒤 `fn`. 연 채 갈면 칸이 남아 다음 뒤로가 헛돈다 */
    leave:function(fn){
      sweep();
      L.slice().forEach(function(x){ x.shut(x.el); });
      after(fn);
    },
    pure:{plan:plan}
  };
})();
