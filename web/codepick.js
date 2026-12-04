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
   **찾기 칸**(이슈 #1374 결정 21·22·77·78): `input.pkfind` 하나가 저장소마다의 칸(`.pkpane`)을 `WDFind`(codefind.js)
   로 거른다 — input 이벤트마다, 한글 조합 중에도. 칸 안 키는 칸에 따로 단다: ↓↑ 는 보이는 줄 사이(치면 맨 위가
   골라진다), Enter 는 고른 줄을 연다, Esc 는 비우기이고 빈 칸에서 한 번 더면 칸을 떠난다. 조합 중(isComposing)인
   키는 칸 안이라도 비킨다. 자동 포커스하지 않는다 — `/`(keys.js focusSearch, `input[name=q]`)로 간다.
   탭 이름 곁 `.pkcnt` 는 칠 때 그 저장소의 걸린 수다. 다른 탭에만 걸리면 그 칸의 빈 상태 대신 `.pkother` 한 줄로
   알린다(탭은 저절로 안 바꾼다 — 결정 21). 어디에도 없을 때만 빈 상태(결정 44)다. 1~9 번호는 **보이는 워크트리 줄**에만 다시 매긴다. 친 값은 `?q=` 로 `history.replaceState` 하고 첫
   로드에 되살린다. 받기 조각을 갈아 끼운 뒤(`wd:fetch-swapped`)에는 다시 걸러 친 값과 고른 줄(`data-ref`·
   `data-slug`)을 지킨다. */
(function(){
  var tabs=[].slice.call(document.querySelectorAll('.pktab')),
      panes=[].slice.call(document.querySelectorAll('.pkpane'));
  if(!tabs.length)return;
  var KEY='wd.codepick.tab',ti=0,ri=0,selId='',F=window.WDFind,find=document.querySelector('input.pkfind'),wires=[];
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
  function keepQ(q){
    try{
      var u=new URL(location.href);
      if(q)u.searchParams.set('q',q);else u.searchParams.delete('q');
      history.replaceState(history.state,'',u.pathname+u.search+u.hash);
      [].slice.call(document.querySelectorAll('form.pkfetch input[name=back]')).forEach(function(b){
        b.value=/*app*/'/o'+(q?'?q='+encodeURIComponent(q):'');
      });
    }catch(e){}
  }
  function filter(q,keep){
    if(!F)return;
    var hits=wires.map(function(w){return w.apply(q);}),typing=F.terms(q).length>0;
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
  if(find){
    find.addEventListener('input',function(){filter(find.value);});
    find.addEventListener('keydown',function(e){
      if(e.isComposing||e.keyCode===229)return;
      var k=e.key,n=rows().length;
      if(k==='ArrowDown'){ri=Math.min(n-1,ri+1);paint();}
      else if(k==='ArrowUp'){ri=Math.max(0,ri-1);paint();}
      else if(k==='Enter'){open(rows()[ri]);}
      else if(k==='Escape'||k==='Esc'){
        if(find.value){find.value='';filter('');}
        else if(find.blur)find.blur();
      }
      else return;
      e.preventDefault();e.stopPropagation();
    });
  }
  document.addEventListener('wd:fetch-swapped',function(e){
    var d=e.detail||{},i=panes.indexOf(d.el);
    if(i<0||!wires[i])return;
    var want=i===ti?selId:'';           // 줄은 이미 갈렸다 — 자리(ri)가 아니라 갈기 전에 칠한 줄의 이름으로 다시 찾는다(C34)
    if(d.frag&&typeof d.frag.tabs_html==='string')tabs[i].innerHTML=d.frag.tabs_html;
    wires[i].refresh();
    filter(find?find.value:'',true);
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
  var q0='';
  try{q0=new URLSearchParams(location.search).get('q')||'';}catch(e){}
  if(find&&(q0||find.value)){
    if(q0)find.value=q0;
    filter(find.value);
  }else paint();
})();
