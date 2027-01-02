/* 통화 띠와 상태 칸(이슈 #20871, 판단 19·20) — 통화를 쥔 맨 위 문서(`window.wdCall`)의 상태만 읽어 그린다. `call.js` 와 한 자산이라 문서마다 실리고,
   문서마다 제 화면에 설 몫만 짓는다.
     - 데스크톱 셸: 상태 표시줄 끝 칸(`.sb-callg`). 이 창이 통화를 쥐면 표시줄의 5초 묻기를 기다리지 않고 `wdCall` 을 바로 따른다. 다른 기기의
       통화는 서버가 지은 칸(`statusbar.py` `_c_call`)이 그대로다.
     - 폰 껍데기: 대화가 아닌 화면이면 하단 탭 위 띠. 칸 자리는 `--wd-call` 만큼 준다(web/stage.css).
     - 다른 대화 면(칸 문서나 낱장): 작성 줄 바로 위.
     - 낱장(껍데기 없음): 하단 탭 위, 본문 끝에 같은 높이의 빈 자리.
   통화한 대화의 면이 보이면 아무것도 안 선다 — 그 면의 통화 줄은 web/talkcall.js 몫이다.

   밖에서 부르는 것(`window.wdCallBar`):
     back()       그 대화로 간다. 띠를 누른 것과 같고, 이미 보이면 아무 일도 없다. 앱이 통화 중인 알림을 눌렀다고 하면 `call.js` 가 부른다
     open(path)   통화 중에 누른 다른 알림이나 바로가기의 주소로, 맨 위 문서를 새로 싣지 않고 간다. 이 관제소의 주소가 아니면 `back()` 이다
     stepBack()   폰의 뒤로. 통화를 쥔 앱이 뒤로를 받을 때마다 먼저 부른다 → 쪽이 물러섰나. 거짓이면 앱이 하던 대로 웹의 기록을 거스른다
     mic(b, s)    음소거 단추 `b` 의 귀퉁이에 지금 듣는 마이크를 그리고, 길게 누르거나 아래 화살표를 누르면 「소리와 마이크」 시트를 연다. 앱이 쥔 통화에 이어폰이 있을 때만이고 아니면 걷는다.
                  통화 줄(web/talkcall.js)과 아이디어 통화(plugins/meetings/web/ideacall.js)가 그릴 때마다 부른다
     sec·know     조수의 통화인가 */
(function(){
  if(window.wdCallBar)return;
  var W=null,el=null,gap=null,timer=0,wasOn=false,quiet=0,sec={},asked={},waits=[];

  /* ── 순수 판정 ── */
  /* 어디에 서나 — e = {bar 'self'(이 문서에 보이는 표시줄)|'outer'(바깥 문서에)|'', shell 'stage'(폰 껍데기)|'stageslot'(그 칸)|'deskslot'(데스크톱 셸의
     칸)|'page', talk 이 문서에 보이는 대화 번호|null, front 껍데기 맨 앞 칸의 대화 번호|null, iid 통화의 번호}. 답은 'cell'·'form'·'nav'·'' */
  function place(e){
    if(e.bar==='self')return 'cell';
    if(e.bar==='outer'||e.shell==='deskslot')return '';
    if(e.talk!==null)return String(e.talk)===e.iid?'':'form';
    if(e.shell==='stageslot')return '';
    if(e.shell==='stage')return e.front===null?'nav':'';
    return 'nav';
  }
  function mmss(sec){
    sec=Math.max(0, Math.floor(sec));
    return Math.floor(sec/60)+':'+(sec%60<10?'0':'')+sec%60;
  }
  var WORD={dial:'거는 중',listen:'듣는 중',think:'생각하는 중',speak:'대답하는 중',relink:'다시 잇는 중',paused:'통화가 멎었다'};
  /* 아이디어 통화(이슈 #20896, 시안 4.4절) — 제목과 둘째 줄은 통화 쪽(plugins/meetings/web/ideacall.js)의 첫 줄과 같은 낱말이다 */
  var IDEA={quiet:'말을 기다리는 중',resuming:'다시 잇는 중',ending:'끝내는 중'}, BARE={dial:1,relink:1,resuming:1,paused:1}, MISS_MS=4000, YIELD_MS=1500;      /* 통화 쪽과 같은 값 */
  function held(s, now){ var CW=window.WDCallWait; return CW&&CW.held?CW.held(s, now):null; }      /* 앱이 쥔 통화의 멎음과 다시 잇는 중 */
  function named(s, now){ var CW=window.WDCallWait; return CW&&CW.mic&&!s.muted?CW.mic(s, now):''; }      /* 걸거나 바꾼 뒤 4초 */
  function ideaWords(s, now){
    var st=s.s, mine=st==='listen'||st==='quiet', mute=!!s.muted&&(mine||st==='think'), line=mute?'음소거':WORD[st]||IDEA[st]||'', miss=false, n;
    if(st==='park'&&s.park){
      n=Math.max(1, Math.ceil((s.park.until-now)/1000));
      return {title:'통화를 끝냈다', line:n+(s.park.how==='tidy'?'초 뒤 정리한다':'초 안에 이어 할 수 있다'), tone:''};
    }
    if(st==='paused'&&s.by)line=(s.by==='hidden'?'화면이 가려져서':'새로 고쳐서')+' 멎었다';
    if(mine&&!mute){
      miss=!s.words&&!!s.miss_at&&now-s.miss_at<(s.voice?YIELD_MS:MISS_MS);
      if(s.words)line='받아쓰는 중';
      else if(miss)line='못 들었다';
      else if(s.voice)line='말이 들린다';
    }
    if(s.idle&&mine&&(mute||!(s.words||miss||s.voice)))line='곧 통화를 끝낸다';
    if(named(s, now)&&(line===WORD.listen||line===WORD.think||line===IDEA.quiet))line+=' · '+named(s, now);
    else if(!BARE[st])line+=' · '+mmss(((st==='ending'&&s.s_at||now)-s.t0)/1000);
    return {title:'아이디어 통화 중', line:line, tone:st==='relink'?'bad':mute||miss||st==='paused'||line.indexOf('곧')===0?'warn':st==='quiet'&&line.indexOf('말을')===0?'ok':''};
  }
  /* 적는 글 — s 는 `wdCall.state()`, now 는 ms. tone 은 ''·'warn'(음소거, 멎음)·'bad'(다시 잇는 중, 맡긴 일이 멈췄다)·'me'(맡긴 일이 나를 기다린다)·'ok'(기다리면 된다).
     맡긴 일을 기다리는 동안과 찾아보는 동안은 통화 줄의 가운데 칸과 같은 낱말이다 */
  function words(s, now, isSec){
    var h=held(s, now), at=named(s, now);
    if(h)return {title:s.idea?'아이디어 통화 중':isSec?'조수와 통화 중':'통화 중 · #'+s.iid, line:window.WDCallWait.bar(h), tone:h.tone};
    if(s.idea)return ideaWords(s, now);
    var CW=window.WDCallWait, o={now:now, muted:s.muted}, lk=s.s==='think'&&s.look&&CW?CW.seek(s.look, o):null, v=s.s==='listen'&&s.wait&&CW?CW.show(s.wait, o):null, title=isSec?'조수와 통화 중':'통화 중 · #'+s.iid;
    if(lk&&at)lk.sub=at;
    if(v&&at&&v.tone==='ok')v.sub=at;
    if(lk)return {title:title, line:CW.bar(lk)+(s.n_hand?' · 맡긴 일 '+s.n_hand:''), tone:lk.tone};
    if(v)return {title:title, line:CW.bar(v), tone:v.tone==='none'?'':v.tone};
    var st=s.s, mute=!!s.muted&&(st==='listen'||st==='think'), line=mute?'음소거':WORD[st]||'';
    if(st==='paused'&&s.by)line=(s.by==='hidden'?'화면이 가려져서':'새로 고쳐서')+' 멎었다';
    if(at&&(st==='listen'||st==='think'))line+=' · '+at;
    else if(st!=='dial'&&st!=='paused')line+=' · '+mmss((now-s.t0)/1000);
    if(s.n_hand&&st!=='paused')line+=' · 맡긴 일 '+s.n_hand;
    return {title:title, line:line, tone:st==='relink'?'bad':(mute||st==='paused')?'warn':''};
  }
  /* 앱이 준 주소 → 이 관제소의 주소(경로·질의·조각), 아니면 ''. `/` 로 시작하는 것만 받는다. 접두 아래에 사는 관제소는 접두가 붙은 꼴(`ask` 의 `path`)과
     안 붙은 꼴(알림의 주소)이 다 오므로, 없을 때만 붙인다 */
  function inner(path, here, base){
    var h, u;
    function ours(x){ return x.origin===h.origin&&(x.pathname+'/').indexOf(base+'/')===0; }
    if(typeof path!=='string'||path.charAt(0)!=='/')return '';
    try{
      h=new URL(here);u=new URL(path, h);
      if(u.origin!==h.origin)return '';
      if(!ours(u))u=new URL(base+path, h);
    }catch(x){ return ''; }
    return ours(u)&&u.pathname.slice(0,2)!=='//'?u.pathname+u.search+u.hash:'';      /* `..` 로 접두를 벗어난 것도 여기서 걸린다. `/.//바깥` 은 출처가 우리인 채 `//바깥` 으로 풀린다 */
  }
  window.wdCallBar={pure:{place:place, mmss:mmss, words:words, inner:inner}};
  if(typeof document==='undefined')return;

  /* ── 문서 읽기 ── */
  function seen(d){ var f=d&&d.querySelector('footer.sb'); return !!(f&&f.getClientRects().length); }
  function bar(){
    if(seen(document))return 'self';
    var w=window;
    while(w.parent&&w.parent!==w){
      w=w.parent;
      try{ if(seen(w.document))return 'outer'; }catch(x){ /* 출처가 다른 문서다 */ }
    }
    return '';
  }
  function shell(){
    if(document.body.classList.contains('stage-shell'))return 'stage';
    try{
      if(window.parent!==window){
        if(window.parent.wdStageShell)return 'stageslot';
        if(window.parent.wdDesk)return 'deskslot';
      }
    }catch(x){ /* 출처가 다른 문서다 */ }
    return 'page';
  }
  function talkOf(d){
    var t=d&&d.querySelector('#sessionchat.talk[data-iid]');
    return t&&t.getClientRects().length?t.getAttribute('data-iid'):null;
  }
  /* 통화의 면이 이 문서에 보이나 — 아이디어 통화의 면은 대화가 아니라 그 쪽(`#ic`)이고 번호는 0 이다 */
  function faceOf(d, s){
    var i=s.idea&&d&&d.getElementById('ic');
    return i&&i.getClientRects().length?'0':talkOf(d);
  }
  function front(s){
    var f=document.querySelectorAll('#sg-slots .sg-slot:not(.off)>iframe');
    try{ return f.length?faceOf(f[f.length-1].contentDocument, s):null; }catch(x){ return null; }
  }

  /* ── 그리기 ── */
  function icon(n){ return '<span class="msr msr--fill" aria-hidden="true">'+n+'</span>'; }
  function put(e, html){ if(e.h!==html){ e.h=html; e.innerHTML=html; } }
  function text(e, s){ if(e.textContent!==s)e.textContent=s; }
  function attr(e, k, v){ if(e.getAttribute(k)!==v)e.setAttribute(k, v); }
  function make(){
    var d=document.createElement('div');
    d.className='cb';
    d.setAttribute('role','group');d.setAttribute('aria-label','통화');
    d.innerHTML='<button type="button" class="cb-rd" data-cb="mute" aria-label="음소거" title="음소거"></button>'
      +'<button type="button" class="cb-go" data-cb="resume">이어 하기</button>'
      +'<button type="button" class="cb-go" data-cb="speaker" hidden>스피커로</button>'
      +'<a class="cb-st" data-cb="back" title="통화로 돌아가기"><span class="cb-w">'+icon('call')+'<span class="cb-t"></span></span><span class="cb-l"></span></a>'
      +'<button type="button" class="cb-end" data-cb="end">'+icon('call_end')+'<span class="cb-e"></span></button>';
    /* 누름이 작성 줄의 초점(폰 자판)을 뺏지 않는다 */
    d.addEventListener('mousedown', function(ev){ if(ev.target.closest('button'))ev.preventDefault(); });
    d.addEventListener('click', press);
    return d;
  }
  function draw(s){
    var w=words(s, Date.now(), !!sec[s.iid]), park=s.s==='park', paused=s.s==='paused'||park, m=el.querySelector('.cb-rd'), a=el.querySelector('.cb-st'), e=el.querySelector('.cb-end');
    if(s.hold)el.setAttribute('data-held','');else el.removeAttribute('data-held');
    /* 앱이 쥔 통화가 멎었으면 저절로 이어진다 — 「이어 하기」가 없고, 이어폰을 기다리는 동안만 「스피커로」가 선다 */
    m.hidden=paused;el.querySelector('[data-cb=resume]').hidden=!paused||!!s.hold&&!park;el.querySelector('[data-cb=speaker]').hidden=park||s.hold!=='ear'||!paused;
    /* 아이디어 통화를 끝낸 뒤 10초 — 몸통은 글이고 단추는 「이어 하기」 하나다(시안 4.4절) */
    if(park)el.setAttribute('data-over','');else el.removeAttribute('data-over');
    if(a.pk!==park){ a.pk=park;a.querySelector('.msr').outerHTML=icon(park?'check_circle':'call'); }
    m.disabled=e.disabled=s.s==='ending';
    put(m, s.muted?icon('mic_off'):icon('mic'));
    attr(m,'aria-pressed',s.muted?'true':'false');
    if(park){ a.removeAttribute('href');a.removeAttribute('title'); }
    else { attr(a,'href',home(s));attr(a,'title','통화로 돌아가기'); }
    e.hidden=park;
    attr(el,'data-tone',w.tone);
    if(s.idea)el.setAttribute('data-idea','');else el.removeAttribute('data-idea');
    text(el.querySelector('.cb-t'), w.title);
    text(el.querySelector('.cb-l'), w.line);
    text(el.querySelector('.cb-e'), s.s==='dial'?'그만':'끝내기');
  }
  function home(s){ var B=window.WD_BASE||''; return s.idea?B+'/thoughts/call':B+'/issues/'+s.iid+'/talk'; }
  /* 폰 껍데기에서는 껍데기가 그 탭의 기록에 맞춰 연다 → 껍데기가 맡았나 */
  function over(href, linked){
    var S=null;
    try{ S=shell()==='stage'?window.wdStageShell:shell()==='stageslot'?window.parent.wdStageShell:null; }catch(x){ /* 출처가 다른 문서다 */ }
    return !!(S&&S.over&&S.over(href, linked));
  }
  function go(to, linked){ if(!over(new URL(to, location.href).href, linked))location.assign(to); }
  function back(){
    var s=W&&W.state();
    if(!s||!s.on||s.s==='park'||(shell()==='stage'?front(s):faceOf(document, s))===String(s.iid))return;
    go(home(s));
  }
  window.wdCallBar.back=back;
  /* 사람이 고른 알림의 쪽이라 통화의 상태를 묻지 않는다 — 막 끝난 통화나 이어 하기를 기다리는 동안에도 간다 */
  window.wdCallBar.open=function(path){
    var to=inner(path, location.href, window.WD_BASE||'');
    if(to)go(to, true); else back();      /* 링크를 누른 것처럼 — 뒤로가 하던 대화로 온다(web/stage.js `follow`) */
  };
  window.wdCallBar.stepBack=function(){
    try{ return shell()==='stage'&&!!window.wdStageShell.stepBack(); }catch(x){ return false; }
  };
  function press(ev){
    var t=ev.target.closest('[data-cb]'), s=W.state(), k=t&&t.getAttribute('data-cb');
    if(!k||!s.on||k==='back'&&!t.href)return;
    if(k==='mute'){ W.mute(!s.muted); return; }
    if(k==='end'){ W.end(); return; }
    if(k==='speaker'){ W.pick('speaker'); return; }
    if(k==='resume'){ W.start(s.iid, s.label, false); return; }       /* 사람의 누름 안에서만 소리를 다시 연다 */
    /* 돌아가기 — 새 창 누름과 껍데기가 모르는 주소는 링크 그대로 */
    if(ev.button>0||ev.ctrlKey||ev.metaKey||ev.shiftKey||ev.altKey)return;
    if(over(t.href))ev.preventDefault();
  }

  /* ── 소리와 마이크 ── 음소거 단추의 귀퉁이 그림과 시트. 글의 정본은 specs/2026-12-31-voice-call-20871-mockups/background 의 시안이다 */
  var ROUTE=[['ear','이어폰으로 듣고 말한다','폰이 주머니에 있어도 말이 가까이서 들린다'],['phone','이어폰으로 듣고 폰에 말한다','폰을 꺼내 들고 말할 때 낫다'],
    ['speaker','스피커로 듣고 폰에 말한다','둘레에도 들린다. 이 통화에만 쓴다']], BADGE={ear:'headphones', phone:'smartphone', speaker:'smartphone'}, SOUND='소리와 마이크', from=null;
  function choosable(s){ return !!(s.on&&s.app&&s.ear&&s.mic&&s.s!=='paused'&&window.esqSheet&&window.esqFeel&&window.esqFeel.phone()); }
  function mic(b, s){
    var on=choosable(s), g=on?BADGE[s.mic]:'', e=b.querySelector('.cbd'), tip;
    if(!on){
      if(!b.cmic)return;
      b.cmic();b.cmic=null;
      if(e)e.remove();
      b.classList.remove('cmic');b.removeAttribute('aria-haspopup');b.removeAttribute('aria-keyshortcuts');attr(b,'aria-label','음소거');attr(b,'title','음소거 — Alt+M');
      return;
    }
    if(!b.cmic)b.cmic=reach(b);
    if(!e){ e=document.createElement('span');e.className='cbd';b.appendChild(e); }
    put(e, '<span class="msr" aria-hidden="true">'+g+'</span>');
    b.classList.add('cmic');attr(b,'aria-haspopup','dialog');attr(b,'aria-keyshortcuts','ArrowDown');
    tip='길게 누르면 '+SOUND;
    attr(b,'aria-label','음소거. '+(s.mic==='ear'?'이어폰 마이크':'폰 마이크')+'. '+tip);attr(b,'title','음소거 — '+tip);
  }
  /* 시트를 여는 두 길 — 길게 누르기와 아래 화살표 → 푸는 함수. 시트를 연 손가락을 떼는 누름은 막을 누른 것도 음소거를 누른 것도 아니다. 다음에 손이 닿을 때까지 그 누름을 먹는다 */
  function reach(b){
    var id=null, off=window.esqFeel.press(b, {onFire:function(){ window.addEventListener('click', eat, true);window.addEventListener('pointerdown', free, true);window.esqFeel.buzz();sheet(b, id); }});
    function down(ev){ id=ev.pointerId; }
    function eat(ev){ if(ev.detail){ ev.preventDefault();ev.stopImmediatePropagation(); } }
    function free(){ window.removeEventListener('click', eat, true);window.removeEventListener('pointerdown', free, true); }
    function menu(ev){ ev.preventDefault(); }              /* 길게 누르면 브라우저가 띄우는 것 */
    function key(ev){
      if(ev.key!=='ArrowDown'||ev.altKey||ev.ctrlKey||ev.metaKey||ev.shiftKey)return;
      ev.preventDefault();ev.stopPropagation();sheet(b, null);
    }
    b.addEventListener('pointerdown', down);b.addEventListener('contextmenu', menu);b.addEventListener('keydown', key);
    return function(){ off();b.removeEventListener('pointerdown', down);b.removeEventListener('contextmenu', menu);b.removeEventListener('keydown', key); };
  }
  function sheet(b, id){
    var s=W.state(), now=s.mic, all, at;
    /* 길게 누르는 500ms 사이에 통화가 끝났거나 통화 줄을 다시 지었을 수 있다 */
    if(!b.isConnected||!choosable(s)||s.s==='ending'||s.s==='park')return;
    if(!window.esqSheet.open('<div class="shead"><b>'+SOUND+'</b></div><div class="cms" role="radiogroup" aria-label="'+SOUND+'">'+ROUTE.map(function(r){
      var me=r[0]===now;
      return '<button type="button" role="radio" data-cbm="'+r[0]+'" aria-checked="'+me+'" tabindex="'+(me?0:-1)+'"><i></i><span><b>'+r[1]+'</b><span>'+r[2]+'</span></span></button>';
    }).join('')+'</div>', {label:SOUND, from:b, hold:id, onClose:function(){ from=null;if(window._kb0)window._kb0.giveBack(document.querySelector('.sheet'), b, null); }}))return;
    from=b;
    all=[].slice.call(document.querySelectorAll('.sheet [data-cbm]'));at=document.querySelector('.sheet [data-cbm][aria-checked=true]');
    if(at)at.focus({preventScroll:true});
    all.forEach(function(x, i){
      x.addEventListener('click', function(){ window.esqFeel.buzz();W.pick(x.getAttribute('data-cbm'));window.esqSheet.close(); });
      x.addEventListener('keydown', function(ev){
        var d={ArrowDown:1, ArrowRight:1, ArrowUp:-1, ArrowLeft:-1}[ev.key], n;
        if(!d)return;
        ev.preventDefault();ev.stopPropagation();
        n=all[(i+d+all.length)%all.length];all.forEach(function(y){ y.tabIndex=y===n?0:-1; });n.focus();
      });
    });
  }
  window.wdCallBar.mic=mic;

  /* ── 세우기와 걷기 ── */
  function room(h){
    var r=document.documentElement;
    if(h)r.style.setProperty('--wd-call', h+'px'); else { r.style.removeProperty('--wd-call'); r.style.removeProperty('--wd-fab'); }
  }
  function drop(){
    if(el&&el.parentNode){ el.parentNode.removeChild(el); }
    if(gap&&gap.parentNode)gap.parentNode.removeChild(gap);
    room(0);
    var f=document.querySelector('footer.sb');
    if(f)f.classList.toggle('cb-own', Date.now()<quiet);
  }
  /* 낱장의 띠 — 바닥에 누운 하단 탭 위, 왼쪽에 선 메뉴(넓은 창의 `aside.drawer`, z 30)의 오른쪽 */
  function foot(){
    var root=document.documentElement, H=window.innerHeight, bottom=0, left=0, fab=document.querySelector('.fab'), r, b, up;
    [].forEach.call(document.querySelectorAll('body>nav:not(.sg-faces),body>aside.drawer'), function(n){
      var q=n.getBoundingClientRect();
      if(!q.height||!q.width)return;
      if(n.tagName==='NAV'&&q.bottom>=H-2&&q.top>H/2)bottom=Math.max(bottom, H-q.top);
      else if(q.left<=0&&q.right>0&&q.height>=H*0.6&&q.width<window.innerWidth/2)left=Math.max(left, q.right);
    });
    el.style.bottom=bottom+'px';el.style.left=left+'px';
    /* 떠 있는 ＋ 가 띠를 덮으면 띠 높이만큼 올린다 — 어디 서는지가 폭과 포인터마다 달라 자리로 잰다 */
    root.style.removeProperty('--wd-fab');
    r=fab&&fab.getBoundingClientRect();b=el.getBoundingClientRect();
    up=r&&r.width&&r.right>b.left&&r.left<b.right&&r.bottom>b.top&&r.top<b.bottom?Math.ceil(r.bottom-b.top)+8:0;
    if(up)root.style.setProperty('--wd-fab', up+'px');
  }
  function show(mode){
    var at;
    if(mode!=='cell'){ var f=document.querySelector('footer.sb'); if(f)f.classList.remove('cb-own'); }
    el.className='cb cb-'+mode;
    el.style.bottom=el.style.left='';
    if(mode==='cell'){
      at=document.querySelector('footer.sb .sb-callg');
      if(!at)return drop();
      document.querySelector('footer.sb').classList.add('cb-own');
      if(el.parentNode!==at)at.appendChild(el);
    } else if(mode==='form'){
      var t=document.querySelector('#sessionchat.talk'), f2=t.querySelector('form.sc-form');
      if(f2){ if(el.nextSibling!==f2)f2.parentNode.insertBefore(el, f2); }
      else { at=t.querySelector('.sc-dockwrap')||t; if(el.parentNode!==at)at.appendChild(el); }
    } else if(el.parentNode!==document.body)document.body.appendChild(el);
    if(mode!=='nav'){ if(gap&&gap.parentNode)gap.parentNode.removeChild(gap); room(0); return; }
    if(shell()==='page'){
      foot();
      if(!gap){ gap=document.createElement('div'); gap.className='cb-gap'; gap.setAttribute('aria-hidden','true'); }
      if(gap.nextSibling!==el)document.body.insertBefore(gap, el);
    }
    room(el.offsetHeight);
  }
  function render(){
    if(!W||!document.body)return;
    var s=W.state(), mode='';
    if(from&&!choosable(s))window.esqSheet.close();        /* 고를 것이 없어졌다 — 이어폰이 빠졌거나 통화가 멎거나 끝났다 */
    if(!s.on){
      if(wasOn){
        wasOn=false;
        /* 끝낸 뒤 표시줄의 다음 답(5초)까지는 서버의 낡은 칸이 「다른 기기의 통화」처럼 보인다. 다른 기기가 가져간 때(other·busy)는 바로 보인다 */
        if(s.err!=='other'&&s.err!=='busy'){
          quiet=Date.now()+6000;
          setTimeout(render, 6100);
          try{ if(window.wdDesk&&window.wdDesk.bar&&window.wdDesk.bar.refresh)window.wdDesk.bar.refresh(); }catch(x){}
        }
      }
      clearInterval(timer);timer=0;
      drop();
      return;
    }
    wasOn=true;quiet=0;
    if(!timer)timer=setInterval(render, 500);        /* 시계와, 앞 칸이 바뀌는 것 */
    mode=place({bar:bar(), shell:shell(), talk:faceOf(document, s), front:shell()==='stage'?front(s):null, iid:String(s.iid)});
    ask(s);
    if(!mode){ drop(); return; }
    if(!el)el=make();
    draw(s);
    show(mode);
  }
  /* 조수의 통화인가는 관제소만 안다 — 통화가 이어진 뒤 한 번 묻는다. 끊기 전에 묻는 창(web/calldial.js)도 이 답을 쓴다 — `sec` 은 지금 아는 것,
     `know(s, fn)` 은 모르면 답이 온 뒤에 부른다 */
  window.wdCallBar.sec=function(s){ return !!sec[s.iid]; };
  window.wdCallBar.know=function(s, fn){ if(s.idea||s.iid in sec)return; waits.push(fn); ask(s); };
  function ask(s){
    var k=s.iid+':'+s.t0, tok=document.querySelector('[data-token]');
    if(s.idea||s.s==='dial'||asked[k])return;
    asked[k]=1;
    fetch((window.WD_BASE||'')+'/call/now', {credentials:'same-origin', cache:'no-store', headers:{'X-Watchdog-Token':(tok&&tok.getAttribute('data-token'))||''}})
      .then(function(r){ return r.ok?r.json():null; })
      .then(function(j){ if(j&&String(j.iid)===String(s.iid)){ sec[s.iid]=!!j.sec; render();waits.splice(0).forEach(function(f){ f(!!j.sec); }); } })
      .catch(function(){ delete asked[k]; });
  }

  function boot(){
    W=window.WDCallTop&&window.WDCallTop();
    if(!W)return;
    W.on(render);
    window.addEventListener('pagehide', function(){ W.off(render); clearInterval(timer); timer=0; });
    window.addEventListener('pageshow', function(ev){ if(ev.persisted){ W.on(render); render(); } });
    window.addEventListener('resize', function(){ if(W.state().on)render(); });
    render();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
