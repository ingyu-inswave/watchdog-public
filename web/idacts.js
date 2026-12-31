/* 이슈 상세의 떠 있는 메뉴 「이 화면」 칸(이슈 #20111 판 4, 시안 결정 47) — `issues.render_issue_detail` 이 그 화면에만 싣는다.
   서버가 칸(`issues.detail_acts`)을 짓고 머리의 손잡이에 `data-pact="id-<열쇠>"` 를 단다. 칸은 web/fab.js 가 그 손잡이를 대신 누른다.
   여기서는 둘을 더한다.
   ① 칸이 화면을 따라간다 — 머리 줄(`data-rk-part="line"`)이 조각으로 바뀌면 「지금 할 일」 칸의 이름·아이콘을 그 줄의 표식
      (`data-pact-name`·`data-pact-icon`, `next_view.mark_go`)에서 다시 읽고, 단추가 없어지면 칸을 빼고 생기면 넣는다. 완료는 그 단추가
      숨은 동안(닫혀 취소를 기다리는 동안, web/diag.js) 빠진다. 고정과 지켜보기(이슈 #20791) 칸은 머리 단추의 `data-on` 을 따라 이름과 `aria-pressed`(켜진 바탕)가 바뀐다.
      칸이 빠지거나 들면 `ui.seat` 과 같은 규칙으로 다시 앉힌다 — 첫째(대화)가 아랫줄 오른쪽 끝이고 왼쪽으로, 넷이 차면 윗줄이다.
   ② 칸으로 누른 고정 — 폰에서는 머리 단추가 걷혀(`data-pc`) 그려지지 않는다. 그 단추가 제출되면 쪽을 떠나지 않고 같은 폼을 fetch 로
      보내고, 칸 이름·제목 앞 핀을 바꾼 뒤 아래 알림 줄에 10초 「되돌리기」를 세운다. 되돌리기는 반대 뜻(`on`)의 같은 POST 다.
      보이는 머리 단추로 누르면 지금처럼 폼이 나간다. 칸으로 누른 완료의 알림 줄은 web/diag.js 몫이다.
   스크립트가 없으면 걷은 머리 단추가 `noscript` 로 되살아나 폼이 보통으로 나간다. */
(function(){
  if(window._idacts)return;window._idacts=1;
  var KEYS=['talk','pin','go','close','edit','more','set','cu','done','watch'],MADE={done:['완료로 닫기','check_circle'],close:['안 하고 닫기','do_not_disturb_alt'],cu:['고객 고치기','person_search']},WATCH=['이 일 지켜보기','그만 지켜보기'];
  var PIN=['고정','고정 해제'],PINTIP=['고정 — 상태와 무관하게 목록 맨 위에 고정한다 — 미뤄도 까먹지 않는다','고정 — 고정돼 있다. 누르면 풀려 목록 정렬이 원래대로 돌아간다'],UNDO_MS=10000,SAY_MS=4000,WAIT_MS=30000;
  var cells=document.querySelector('.fabhere .fabcells');
  if(!cells)return;

  /* ── ① 칸이 화면을 따라간다 ── */
  var pool={};
  [].forEach.call(cells.querySelectorAll('.fabact[data-fk]'),function(c){pool[c.getAttribute('data-fk')]=c;});
  function target(k){return document.querySelector('[data-pact="id-'+k+'"]');}
  function shown(k){
    if(k==='talk')return !!pool.talk;
    var t=target(k);return !!t&&!t.closest('[hidden]');
  }
  function paint(c,name,ic){
    var n=c.querySelector('.fabn'),i=c.querySelector('.msr');
    if(n&&n.textContent!==name)n.textContent=name;
    if(i&&ic&&i.textContent!==ic)i.textContent=ic;
  }
  function make(k,name,ic){
    var b=document.createElement('button');b.type='button';b.className='fabact';
    b.setAttribute('data-fab-pact','id-'+k);b.setAttribute('data-fk',k);
    b.innerHTML='<span class="msr" aria-hidden="true"></span><span class="fabn"></span>';
    paint(b,name,ic);return b;
  }
  /* `ui.seat` — 첫째가 오른쪽 아래 끝(엄지 쪽)이고 왼쪽으로, 넷이 차면 윗줄 오른쪽부터. 윗줄이 먼저인 DOM 차례이고 빈 자리는 null */
  function seat(list){
    var out=[],i,row;
    for(i=0;i<list.length;i+=4){
      row=list.slice(i,i+4).reverse();
      while(row.length<4)row.unshift(null);
      out=row.concat(out);
    }
    return out;
  }
  function sync(){
    var go=target('go'),pin=target('pin'),want=[];
    if(go){
      var name=go.getAttribute('data-pact-name')||'',ic=go.getAttribute('data-pact-icon')||'flag';
      if(!pool.go)pool.go=make('go',name,ic);else paint(pool.go,name,ic);
    }
    if(!pool.done&&target('done'))pool.done=make('done',MADE.done[0],MADE.done[1]);
    if(!pool.close&&target('close'))pool.close=make('close',MADE.close[0],MADE.close[1]);      /* 받은 요청의 「안 하고 닫기」(이슈 #20442) */
    if(!pool.cu&&target('cu'))pool.cu=make('cu',MADE.cu[0],MADE.cu[1]);      /* 방금 고객을 정했다(web/cupick.js) */
    if(pin&&pool.pin){
      var on=pin.getAttribute('data-on')==='1';
      paint(pool.pin,PIN[on?1:0]);
      if(pool.pin.getAttribute('aria-pressed')!==String(on))pool.pin.setAttribute('aria-pressed',String(on));      /* 서버 `act_pressed` 와 같은 꼴 */
    }
    var eye=target('watch'),out=document.querySelector('.id-mwatch');
    if(eye){
      var watching=eye.getAttribute('data-on')==='1';
      if(!pool.watch)pool.watch=make('watch',WATCH[0],'mobile_lock_portrait');      /* 서버가 자리가 없어 안 지었다 */
      paint(pool.watch,WATCH[watching?1:0]);
      if(pool.watch.getAttribute('aria-pressed')!==String(watching))pool.watch.setAttribute('aria-pressed',String(watching));
    }
    KEYS.forEach(function(k){if(pool[k]&&shown(k))want.push(pool[k]);});
    /* `issues.detail_acts` 와 같다 — 여덟이 끝이고 고객, 지켜보기 차례로 물러난다. 고객은 더 보기에도 있고, 지켜보기의 더 보기 줄은 물러난 동안만 선다 */
    if(want.length>8)want=want.filter(function(c){return c!==pool.cu;});
    if(want.length>8)want=want.filter(function(c){return c!==pool.watch;});
    if(out&&out.hidden===(!!eye&&want.indexOf(pool.watch)<0))out.hidden=!out.hidden;
    /* 앉힌 차례(빈칸 포함)와 지금 격자가 같으면 손대지 않는다 — 칸과 무관한 바뀜에 다시 지으면 누르는 손가락 밑의 칸·초점이 사라진다 */
    var seated=seat(want),now=cells.children;
    if(now.length===seated.length&&seated.every(function(c,i){return c?now[i]===c:now[i].matches('.fabgap');}))return;
    var frag=document.createDocumentFragment();
    seated.forEach(function(c){
      if(c){frag.appendChild(c);return;}
      var g=document.createElement('span');g.className='fabgap';g.setAttribute('aria-hidden','true');frag.appendChild(g);
    });
    cells.textContent='';cells.appendChild(frag);
  }
  var queued=false;
  function later(){if(queued)return;queued=true;setTimeout(function(){queued=false;sync();},0);}
  sync();
  if(window.MutationObserver)new MutationObserver(function(ms){
    for(var i=0;i<ms.length;i++){if(!cells.contains(ms[i].target)){later();return;}}      /* 다시 앉힌 제 칸의 바뀜은 넘긴다 */
  }).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden','data-on','data-pact-name','data-pact']});

  /* ── ② 칸으로 누른 고정 ── */
  function hold(ms){if(window.wdFresh&&wdFresh.hold)wdFresh.hold(ms);}
  function say(text,undo){
    var f=window.nxToast||(window.esqSwipe&&esqSwipe.toast);
    if(f)f(text,undo||null,0,null,undo?UNDO_MS:SAY_MS);
  }
  /* 머리 단추와 제목 앞 핀을 새 값으로 — 서버가 다음에 그리는 것과 같은 꼴(`issues.render_issue_detail`) */
  function put(b,on){
    b.setAttribute('data-on',on?'1':'0');b.classList.toggle('ghost',!on);
    /* 머리 단추는 아이콘만이다(#20278) — 이름 「고정」은 그대로, 고정됨은 aria-pressed·FILL·툴팁 글이 말한다 */
    b.setAttribute('aria-pressed',on?'true':'false');
    b.setAttribute('data-tip',PINTIP[on?1:0]);b.setAttribute('title',PINTIP[on?1:0]);
    b.innerHTML='<span class="msr'+(on?' msr--fill':'')+'" aria-hidden="true">push_pin</span>';
    var t=document.querySelector('.id-head .card-title'),m=t&&t.firstChild;
    if(t){
      var has=m&&m.nodeType===1&&m.matches('.msr');
      if(on&&!has)t.insertAdjacentHTML('afterbegin','<span class="msr msr--fill" aria-hidden="true">push_pin</span> ');
      if(!on&&has){var nx=m.nextSibling;m.remove();if(nx&&nx.nodeType===3)nx.nodeValue=nx.nodeValue.replace(/^ /,'');}
    }
    sync();
    return on;
  }
  var busy=false;
  function toggle(){
    var b=target('pin'),f=b&&b.form;if(!f||busy)return;
    busy=true;hold(WAIT_MS);
    /* 토글이 아니라 뜻(`on`)을 보낸다 — 다른 창이 먼저 바꿨어도 알림 글과 실제 값이 같고 되돌리기도 여러 번 눌러 안전하다
       (`issues.handle_pin`: `on=1` 은 이 이슈를 고정, `on=0` 은 같은 사슬의 고정을 푼다). 폼 자체(스크립트 없는 길)는 토글 그대로다 */
    var on=b.getAttribute('data-on')!=='1',body=new URLSearchParams(new FormData(f));body.set('on',on?'1':'0');
    var ctl=window.AbortController?new AbortController():null,t=ctl&&setTimeout(function(){ctl.abort();},WAIT_MS);
    /* 성공은 이 상세 쪽으로 돌아온 302 다 — 로그인 쪽 같은 다른 200 에 내려앉았으면 실패로 본다 */
    fetch(f.action,{method:'POST',body:body,credentials:'same-origin',cache:'no-store',
      signal:ctl?ctl.signal:undefined}).then(function(r){
        var to='';try{to=new URL(r.url).pathname;}catch(x){}
        return r.ok&&r.redirected&&to===location.pathname;
      },function(){return false;}).then(function(ok){
      clearTimeout(t);busy=false;
      if(!ok){hold(0);say('고정을 바꾸지 못했다. 다시 누른다');return;}
      put(b,on);hold(UNDO_MS);
      say(on?'고정했다':'고정을 풀었다',toggle);
    });
  }
  window.addEventListener('submit',function(e){
    var b=target('pin');
    if(!b||b.form!==e.target||e.defaultPrevented||!window.fetch||b.getClientRects().length)return;      /* 보이는 머리 단추는 폼 그대로 */
    e.preventDefault();toggle();
  },true);
})();
