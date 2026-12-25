/* 메뉴 이름을 팀에 걸고 푼다(이슈 #20622, 시안 specs/2026-12-22-team-menu-names-20622-mockups 5절) — 내 메뉴 고치기의 `data-ts` 단추(⋯ 의 팀 구획, 잠긴 까닭 줄과
   관리자 겹침 띠의 「팀 값 바꾸기」, 행 밑 결과 줄의 「되돌리기」「다시 하기」)를 받는다. 팀 관리자 화면에만, `web/mymenu.js` 와 `web/teampanel.js` 뒤에 실린다.
   - 이름의 자리와 그림은 `wdMyMenu` 가 든다. 여기는 판에 줄 자료, 보내기(`POST /settings/team`, `kind=name|group`), 행 밑 한 줄의 글만 정한다.
   - 걸고 푼 뒤에는 그 자리만 바꾼다(`setTeam`) — 다른 행의 저장 전 이름과 끌어 놓은 차례가 남아야 한다. 위층 껍데기의 메뉴는 `tell` 이 새로 받게 한다.
   - 꼴과 겹침은 서버가 잰다. 여기 또 두지 않는다 — 400 의 `bad` 를 판이 칸 밑에 보인다.
   셈만 하는 함수는 `window.wdTeamNames` 로 낸다(시험). */
(function(){
  if(window.wdTeamNames)return;
  var WAIT=20000,NET='팀 서버가 답하지 않는다';

  /* ── 셈만 하는 것 ── `t` 는 `wdMyMenu.team` 의 답이다 */
  /* 칸 밑 한 줄 — 팀 이름은 건 이름만, 내 이름은 팀 이름과 다를 때만(안 건 이름의 내 이름은 칸의 처음 값이다) */
  function facts(t,max){
    return [max+'자까지',t.tn&&'지금 팀 이름 '+t.tn,t.tn&&t.own&&t.own!==t.tn&&'내 이름 '+t.own,'공장 이름 '+t.fac].filter(Boolean).join(' · ');
  }
  /* 폭 줄 — 하단 탭 칸에 두 줄까지 선다. 걸기를 막지 않는다 */
  function under(n){return n>2?{text:'폰 하단 탭에 들면 뒤가 잘린다',warn:true}:n===2?{text:'폰 하단 탭에 들면 두 줄로 선다',warn:false}:null;}
  function button(t,value,mode,busy){
    var same=!!t.tn&&t.tn===value&&t.tmode===mode;
    if(busy)return {text:'거는 중',off:true};
    return {text:same?'지금 팀 값과 같다':mode==='lock'?'잠금으로 걸기':'팀 기본값으로 걸기',off:same};
  }
  /* 되돌리기가 보낼 것 — 앞 행이 있으면 그 이름을 다시 걸고, 없으면 푼다 */
  function undoBody(prev){return prev&&prev.mode?{act:'set',value:String(prev.value),mode:prev.mode,undo:'1'}:{act:'clear',undo:'1'};}
  /* 된 뒤의 줄 `[굵은 글, 나머지]` — `mode` 가 비면 푼 것이다. `wins` 는 여기 내 이름이 서나 */
  function done(mode,prev,wins){
    return [mode==='lock'?'잠금으로 걸었다':mode?'팀 기본값으로 걸었다':'팀에서 풀었다',
      (prev&&prev.mode?' · 전 팀 이름 「'+prev.value+'」':'')+(wins?' · 여기는 내 이름이 선다':'')];
  }
  function why(r){return r&&r.msg?r.msg:NET;}
  /* 못 한 줄 `[굵은 글, 까닭, 다시 해 볼 만한가]` — 이름이 겹치거나 꼴이 틀린 거절은 다시 보내도 같다 */
  function failed(undo,r){return [undo?'되돌리지 못했다':'풀지 못했다',why(r),!(r&&(r.clash||r.bad))];}
  window.wdTeamNames={facts:facts,under:under,button:button,undoBody:undoBody,done:done,failed:failed};

  var M=window.wdMyMenu,root=document.querySelector('section.mm');
  if(!M||!root)return;
  var norm=window._mymenu.normName,prevs={},again={},busy={};       /* 자리마다 — 되돌릴 앞 행, 다시 할 일, 보내는 중 */
  function esc(t){return String(t).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function mk(tag,cls,text){var o=document.createElement(tag);if(cls)o.className=cls;if(text!=null)o.textContent=text;return o;}
  function focusTo(el){if(el)el.focus({preventScroll:true});}
  function idOf(at){return at.join(' ');}

  /* 늘 답을 준다 — 끊기거나 20초를 넘기면 `{ok: false}` 이고 까닭은 `why` 가 붙인다 */
  function send(at,o){
    var tk=document.querySelector('input[name=token]'),b=new URLSearchParams({token:tk?tk.value:'',kind:at[0],key:at[1]}),
        ab=window.AbortController?new AbortController():null;
    Object.keys(o).forEach(function(k){b.append(k,o[k]);});
    var t=setTimeout(function(){if(ab)ab.abort();},WAIT);
    busy[idOf(at)]=1;
    return fetch((window.WD_BASE||'')+'/settings/team',{method:'POST',credentials:'same-origin',cache:'no-store',body:b,
      signal:ab?ab.signal:undefined}).then(function(r){return r.json();}).catch(function(){return {ok:false};}).then(function(r){
      clearTimeout(t);delete busy[idOf(at)];return r&&typeof r==='object'?r:{ok:false};});
  }

  /* ── 행 밑 한 줄 ── */
  /* 세우고 그 줄의 단추를 돌려준다. `text` 는 `[굵은 글, 나머지]` 나 글 하나, `act` 는 `[data-ts, 글]` */
  function line(at,cls,icon,text,act){
    var n=mk('div','mm-hint tmn'+(cls?' '+cls:'')),i=mk('span','msr'+(icon==='progress_activity'?' spin':''),icon),t=mk('span','txt'),b=null;
    i.setAttribute('aria-hidden','true');
    t.setAttribute('role',cls==='bad'?'alert':'status');
    if(typeof text==='string')t.textContent=text;
    else{t.appendChild(mk('b','',text[0]));if(text[1])t.appendChild(document.createTextNode(text[1]));}
    n.appendChild(i);n.appendChild(t);
    if(act){b=mk('button','tm-x',act[1]);b.type='button';b.setAttribute('data-ts',act[0]);n.appendChild(b);}
    M.line(at[0],at[1],n);
    if(n.scrollIntoView)n.scrollIntoView({block:'nearest'});
    return b;
  }
  /* 기다리는 사이 사람이 다른 자리로 갔으면 초점을 뺏지 않는다 — 고치던 칸이 끊긴다 */
  function idle(at){
    var a=document.activeElement,w=a&&a!==document.body&&root.contains(a)?M.at(a):null;
    return !a||a===document.body||a===document.documentElement||!!w&&idOf(w)===idOf(at);
  }
  /* 걸거나 푼 뒤 — 그 자리의 이름을 바꾸고 줄을 세운 뒤 「되돌리기」로 초점을 보낸다 */
  function landed(at,mode,r,mine){
    var t,b;
    prevs[idOf(at)]=r.prev||null;
    M.setTeam(at[0],at[1],r.seat||null);
    t=M.team(at[0],at[1]);
    b=line(at,'ok','check_circle',done(mode,r.prev,!!t&&t.tmode==='default'&&!!t.own),['undo','되돌리기']);
    if(mine)focusTo(b);
    M.tell();
  }
  /* 풀기·되돌리기 — 행 밑에서 기다리고 행 밑에서 말한다 */
  function remote(at,undo){
    var id=idOf(at),prev=prevs[id];
    if(busy[id]||!M.settle())return;
    line(at,'','progress_activity',undo?'되돌리는 중':'푸는 중');
    if(undo)M.focus(at[0],at[1]);                    /* 누른 단추가 줄과 함께 걷혔다 */
    send(at,undo?undoBody(prev):{act:'clear'}).then(function(r){
      var mine=idle(at),f,b;
      if(!r.ok){
        f=failed(undo,r);
        again[id]=function(){prevs[id]=prev;remote(at,undo);};
        b=line(at,'bad','report_problem',[f[0],' — '+f[1]],f[2]?['retry','다시 하기']:null);
        if(mine)focusTo(b);
        return;
      }
      if(!undo)return landed(at,'',r,mine);
      delete prevs[id];
      M.setTeam(at[0],at[1],r.seat||null);
      M.line(at[0],at[1],null);
      if(mine)M.focus(at[0],at[1]);
      M.tell();
    });
  }

  /* ── 거는 판 ── */
  function open(at,from){
    var t,word=at[0]==='group'?' 묶음 이름':' 이름',max=root.getAttribute('data-name-max'),value;   /* 묶음 이름도 글자 상한은 같다 — data-group-max 는 묶음 수다 */
    if(busy[idOf(at)]||!M.settle())return;
    t=M.team(at[0],at[1]);
    if(!t)return;
    value=t.tn||t.label;
    window.wdTeamPanel.open({keep:'team-name:'+idOf(at),title:(t.tn?'팀 값 바꾸기':'팀에 걸기')+' — '+t.fac+word,
      field:'<input type="text" id="tp-v" aria-label="팀에 걸 이름" aria-describedby="tp-vh" value="'+esc(value)
        +'" maxlength="40" autocomplete="off" spellcheck="false" enterkeyhint="done">',
      facts:facts(t,max),def:'팀원이 지은 이름이 먼저다',lock:'나까지 모두 이 이름만 쓴다',value:value,mode:t.tmode||'default',select:true,
      under:at[0]==='name'?function(v){v=norm(v).v;return under(v?M.fit(v):0);}:null,
      button:function(st){return button(t,norm(st.value).v,st.mode,st.busy);},
      send:function(st){return send(at,{act:'set',value:norm(st.value).err?st.value:norm(st.value).v,mode:st.mode});},
      why:why,landed:function(r,st){landed(at,st.mode,r,true);},
      from:function(){return from&&from.isConnected!==false?from:null;},
      fall:function(){var s=M.seat(at[0],at[1]);return s&&(s.querySelector('button.mm-lb')||s.querySelector('details.rowmenu>summary'));}});
  }

  root.addEventListener('click',function(e){
    var b=e.target.closest?e.target.closest('[data-ts]'):null,act=b&&b.getAttribute('data-ts'),d,band,at,f,from;
    if(!b||b.getAttribute('aria-disabled')==='true')return;
    band=b.closest('[data-tclash]');
    if(band){
      /* 관리자 겹침 띠의 링크 — 새 탭으로 여는 누름과 이 화면에 행이 없는 이름은 링크 그대로 간다 */
      if(e.button||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
      try{at=JSON.parse(band.getAttribute('data-tclash')).slice(1,3);}catch(x){return;}
      if(!M.team(at[0],at[1]))return;
      e.preventDefault();
    }else at=M.at(b);
    if(!at)return;
    d=b.closest('details.rowmenu');from=b;
    if(d){d.removeAttribute('open');from=d.querySelector('summary');focusTo(from);}
    if(act==='set')open(at,from);
    else if(act==='clear')remote(at,false);
    else if(act==='undo')remote(at,true);
    else if(act==='retry'){f=again[idOf(at)];delete again[idOf(at)];if(f)f();}
  });
})();
