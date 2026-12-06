/* code-server 워크트리 선택 창(`/o`, 이슈 #1015·#1374) — ←→ 저장소 탭 · ↑↓ 줄 · Enter/Space 열기 ·
   1~9 그 번호 바로 열기. 워크트리 줄을 고르면 이 탭을 code-server 로 넘긴다(`location.replace` — 뒤로 가기에
   선택 창이 안 남는다). 원격 브랜치 줄(`data-nav="push"`)은 변경 화면으로 간다(`location.href` — 원격 보기를 안
   바꾼다, 결정 91). window 의 capture 단계에서 듣는 이유: 전역 키(KEYS_JS)가 document 에서
   Enter·숫자를 다른 뜻으로 듣는다 — 여기서 먼저 먹고 멈춘다.
   **먹지 않는 때가 셋이다**(리뷰 Important 1): 입력칸·열린 대화상자(Ctrl+K 팔레트) 안에서 친
   키는 그쪽 몫이다 — 안 비키면 팔레트에 `#1015` 를 치다 `1` 에서 본체가 열린다. `g` 대기
   중(body.hk-g)의 글자는 화면 이동 chord 몫이다. 탭 버튼에 포커스가 있으면 Enter/Space 는
   그 버튼을 누른다(브라우저 기본 동작).
   j/k(KEYS_JS 가 `a.row` 사이 포커스를 옮긴다)로 옮긴 포커스는 선택 줄로 따라온다 — 안
   따라오면 Enter 가 포커스한 줄이 아니라 옛 선택 줄을 연다.
   마지막에 본 탭은 저장소 이름으로 이 브라우저에 기억한다(`wd.codepick.tab` — 순서가 바뀌거나
   저장소 하나가 빠져도 다른 탭이 안 열린다. 못 쓰면 첫 탭).
   **거르기 칸**(이슈 #1374 결정 21·22·77·78 → 이슈 #20007 판 3): 공용 거르기 칸(`[data-wd-filter]`, `ui.filter_box`) 하나가
   공용 모듈(`window.wdFilter`, web/filterbox.js — 이 스크립트 앞에 실린다)에 붙어 저장소마다의 칸(`.pkpane`)을
   `WDFind`(codefind.js)로 거른다 — 치는 순간마다, 한글 조합 중에도. 지우기·Esc(비우기, 빈 칸에서 한 번 더면 칸을 떠남)·
   주소 `?q=`(replaceState)·칸 안 수(「워크트리 n건」 — 모든 탭의 보이는 워크트리 줄 합)는 모듈이 한다. 여기는 칸 안
   ↓↑(보이는 줄 사이, 치면 맨 위가 골라진다)와 Enter(고른 줄을 연다 — 글이 있으면 모듈의 `top` 이 부르고, 빈 칸 Enter 는
   여기서)를 모듈보다 먼저 단다. 조합 중(isComposing)인 키는 칸 안이라도 비킨다. 자동 포커스하지 않는다 —
   `/`(keys.js focusSearch, `input[data-wd-find]`)·`f`(focusFind)로 간다.
   탭 이름 곁 `.pkcnt` 는 칠 때 그 저장소의 걸린 수다. 다른 탭에만 걸리면 그 칸의 빈 상태 대신 `.pkother` 한 줄로
   알린다(탭은 저절로 안 바꾼다 — 결정 21). 어디에도 없을 때만 빈 상태(결정 44)다 — 「「q」에 맞는 워크트리가 없다」와 검색 창
   단추는 칸 바로 뒤 공용 0건 줄(판단 29) 하나가, 받기 상태와 「지금 받기」는 칸마다 빈 상태가 말한다. 1~9 번호는 **보이는 워크트리 줄**에만
   다시 매긴다. 「지금 받기」 뒤 돌아올 자리(`form.pkfetch input[name=back]`)는 친 값을 따른다. 받기 조각을 갈아 끼운
   뒤(`wd:fetch-swapped`)에는 다시 걸러 친 값과 고른 줄(`data-ref`·`data-slug`)을 지킨다. */
(function(){
  var tabs=[].slice.call(document.querySelectorAll('.pktab')),
      panes=[].slice.call(document.querySelectorAll('.pkpane'));
  if(!tabs.length)return;
  var KEY='wd.codepick.tab',ti=0,ri=0,selId='',F=window.WDFind,find=document.querySelector('[data-wd-filter]'),wires=[],api=null,
      zrow=document.querySelector('[data-wd-fzero]'),anyHit=false;
  try{
    var s=localStorage.getItem(KEY);
    tabs.forEach(function(t,i){if((t.getAttribute('data-label')||t.textContent)===s)ti=i;});
  }catch(e){}
  function rid(r){return r?r.getAttribute('data-ref')||r.getAttribute('data-slug')||'':'';}
  function vis(r){return !(r.closest&&r.closest('[hidden],details:not([open])'));}
  function rows(){return [].slice.call(panes[ti].querySelectorAll('.pkrow')).filter(vis);}
  function wts(){return [].slice.call(panes[ti].querySelectorAll('.pkrow.pkwt')).filter(vis);}
  function paint(){
    tabs.forEach(function(t,i){t.classList.toggle('on',i===ti);t.setAttribute('aria-selected',i===ti?'true':'false');});
    panes.forEach(function(p,i){p.classList.toggle('on',i===ti);});
    var rs=rows();
    if(ri>=rs.length)ri=Math.max(0,rs.length-1);
    selId=rid(rs[ri]);
    [].slice.call(panes[ti].querySelectorAll('.pkrow')).forEach(function(r){r.classList.toggle('on',r===rs[ri]);});
    if(rs[ri]&&rs[ri].scrollIntoView)rs[ri].scrollIntoView({block:'nearest'});
  }
  function tab(i){
    ti=(i+tabs.length)%tabs.length;ri=0;
    try{localStorage.setItem(KEY,tabs[ti].getAttribute('data-label')||tabs[ti].textContent);}catch(e){}
    paint();
  }
  function open(r){
    if(!r)return;
    var h=r.getAttribute('data-href')||r.href;
    if(!h)return;
    if(r.getAttribute('data-nav')==='push')location.href=h;
    else location.replace(h);
  }
  function renumber(){
    panes.forEach(function(p){
      var n=0;
      [].slice.call(p.querySelectorAll('.pkrow.pkwt')).forEach(function(r){
        var b=r.querySelector('.pknum');if(!b)return;
        if(vis(r)){n++;b.textContent=n<=9?String(n):'';}else b.textContent='';
      });
    });
  }
  /* 주소 `q` 는 공용 모듈이 고친다 — 여기는 「지금 받기」 뒤 돌아올 자리만 */
  function keepQ(q){
    [].slice.call(document.querySelectorAll('form.pkfetch input[name=back]')).forEach(function(b){
      b.value=/*app*/'/o'+(q?'?q='+encodeURIComponent(q):'');
    });
  }
  /* 칸 안 수 — 모든 탭의 보이는(걸린) 워크트리 줄 합 */
  function wtCount(){
    var n=0;
    panes.forEach(function(p){[].slice.call(p.querySelectorAll('.pkrow.pkwt')).forEach(function(r){if(vis(r))n++;});});
    return n;
  }
  function filter(q,keep){
    if(!F)return;
    var hits=wires.map(function(w){return w.apply(q);}),typing=F.terms(q).length>0;
    anyHit=hits.some(function(h){return h>0;});
    tabs.forEach(function(t,i){
      var c=t.querySelector('.pkcnt');if(c)c.textContent=typing?' · '+hits[i]:'';
    });
    panes.forEach(function(p,i){
      var o=p.querySelector('.pkother');if(!o)return;
      var parts=[];
      tabs.forEach(function(t,j){if(j!==i&&hits[j])parts.push((t.getAttribute('data-label')||'')+' 탭에 '+hits[j]+'개');});
      var only=typing&&!hits[i]&&parts.length;
      o.hidden=!only;
      o.textContent=only?'이 저장소에는 없다 — '+parts.join(' · ')+'. 탭을 바꿔 보라':'';
      if(only)[].slice.call(p.querySelectorAll('[data-fempty]')).forEach(function(e){e.hidden=true;});
    });
    renumber();
    if(!keep)ri=0;
    paint();
    keepQ(q);
  }
  if(F)wires=panes.map(function(p){return F.wire(p);});
  tabs.forEach(function(t,i){t.addEventListener('click',function(){tab(i);});});
  document.addEventListener('focusin',function(e){
    var r=e.target&&e.target.closest&&e.target.closest('.pkpane.on .pkrow');
    if(!r)return;
    var i=rows().indexOf(r);
    if(i>=0&&i!==ri){ri=i;paint();}
  });
  var keeping=false;
  if(find){
    /* 모듈보다 먼저 단다 — ↑↓ 와 빈 칸 Enter 는 여기서 끝낸다(글이 있는 Enter 는 모듈이 `top` 으로 부른다) */
    find.addEventListener('keydown',function(e){
      if(e.isComposing||e.keyCode===229||e.ctrlKey||e.metaKey||e.altKey)return;
      var k=e.key,n=rows().length;
      if(k==='ArrowDown'){ri=Math.min(n-1,ri+1);paint();}
      else if(k==='ArrowUp'){ri=Math.max(0,ri-1);paint();}
      else if(k==='Enter'&&!String(find.value||'').trim()){open(rows()[ri]);}
      else return;
      e.preventDefault();e.stopPropagation();
    });
    /* Enter 의 고른 줄 열기는 `top` 이 직접 한다(`false` — 모듈은 더 하지 않는다). 워크트리 줄은 `location.replace` 라
       뒤로 가기에 선택 창이 안 남는다 — 모듈에 주소를 돌려주면 `location.href` 로 가서 그 뜻이 깨진다 */
    if(window.wdFilter)api=window.wdFilter.mount(find,{
      apply:function(q){filter(q,keeping);return {n:wtCount()};},
      /* 0건 줄(칸 바로 뒤 하나, `ui.filter_zero`)은 어느 탭에도 걸린 줄이 없을 때만 — 원격 브랜치 줄만 걸리면 워크트리는
         0건이어도 줄이 서 있으니 숨긴다(모듈은 돌려받은 줄만 켜고 끈다) */
      zero:function(){if(anyHit&&zrow){zrow.hidden=true;return null;}return zrow;},
      top:function(){open(rows()[ri]);return false;}
    });
  }
  document.addEventListener('wd:fetch-swapped',function(e){
    var d=e.detail||{},i=panes.indexOf(d.el);
    if(i<0||!wires[i])return;
    var want=i===ti?selId:'';           // 줄은 이미 갈렸다 — 자리(ri)가 아니라 갈기 전에 칠한 줄의 이름으로 다시 찾는다(C34)
    if(d.frag&&typeof d.frag.tabs_html==='string')tabs[i].innerHTML=d.frag.tabs_html;
    wires[i].refresh();
    if(api){keeping=true;try{api.run();}finally{keeping=false;}}else filter(find?find.value:'',true);
    if(want){
      var rs=rows();
      for(var j=0;j<rs.length;j++){if(rid(rs[j])===want){ri=j;break;}}
      paint();
    }
  });
  window.addEventListener('keydown',function(e){
    if(e.ctrlKey||e.metaKey||e.altKey||e.isComposing)return;
    var t=e.target;
    if(t&&t.closest&&t.closest('input,textarea,select,[contenteditable],dialog[open]'))return;
    if(document.body.classList.contains('hk-g'))return;
    var k=e.key,n=rows().length,hit=true;
    if((k==='Enter'||k===' ')&&t&&t.closest&&t.closest('.pktab'))return;
    if(k==='ArrowLeft')tab(ti-1);
    else if(k==='ArrowRight')tab(ti+1);
    else if(k==='ArrowUp'){ri=Math.max(0,ri-1);paint();}
    else if(k==='ArrowDown'){ri=Math.min(n-1,ri+1);paint();}
    else if(k==='Enter'||k===' '||k==='Spacebar')open(rows()[ri]);
    else if(/^[1-9]$/.test(k))open(wts()[parseInt(k,10)-1]);
    else hit=false;
    if(hit){e.preventDefault();e.stopImmediatePropagation();}
  },true);
  /* 주소 q 로 그린 칸은 모듈이 붙일 때 거른다(`mount`) — 빈 칸이면 고른 줄만 칠한다 */
  if(!(find&&api&&String(find.value||'').trim()))paint();
})();
