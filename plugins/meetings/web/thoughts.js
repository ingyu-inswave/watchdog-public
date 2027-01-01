/* 「아이디어」(`/thoughts`, 이슈 #20744) — 고르기와 「정리」, 여럿 지우기, 저절로 다시 받기. 마크업과 조각의 계약은 `thoughts_page.py`, 화면 판단은
   `specs/2026-12-26-quick-rec-20744-mockups/decisions.md` 다. 행 메뉴(web/rowmenu.js), 필터 칸(web/filterbox.js), 길게 누르기(web/swipe.js
   `detail`), 행 옮기기·`.`·`f`(web/keys.js)는 셸 것이고 여기는 이 화면의 뜻만 넘긴다.
   - 고른 것(`picks`)은 화면에 선 행이 아니라 rid 로 든다. 다른 쪽에 있거나 필터에 가린 것도 고른 채고, `wdKeep` 이 이 기기에 남겨 「계정 바꾸기」로
     나갔다 와도 있다. `once` 도 함께 남긴다 — 답을 못 받은 「정리」를 다시 눌러도 서버가 같은 메모를 준다. 몇 건으로 만들지(`many`)도 남긴다.
   - 다시 받기(`refresh`)는 목록을 갈지 않고 rid 로 짝지어 바뀐 칸만 간다. 행과 `audio` 는 자리를 옮기지도 않는다(옮기면 소리가 멈춘다).
   - 고르는 것은 녹음, 통화(`data-call`, 이슈 #20896), 정리한 주제(`data-kind="unit"`, `thoughts_work.unit_row`, 이슈 #20856) 셋이고 섞어도 된다. 줄의 단추 자리는 안 움직인다 —
     셋째만 주제가 들면 「일 아님」, 아니면 「지우기」다.
   - 폰에서 길게 누르면 시트가 아니라 고르기가 시작된다(이슈 #20897). 하나를 자세히 보는 일은 눌러 펼친 행이 이미 하고, 여기서는 여럿을 골라 넘기는 일이
     주된 일이다. 행에 할 일을 더하면 펼친 행이나 그 ⋯ 에 둔다.
   - 「이슈 글 쓰기」와 「살펴보고 만들기」는 고른 것을 묶음으로 적고(`send('make')`) 살펴보는 화면(`make_page.py`)으로 간다. 같은 것을 다시 눌러도
     서버가 같은 묶음을 주니 여기는 누름의 표를 안 든다. 저절로 여는 길은 없다 — 알림으로 온 것(`arrive`, `data-make`)만 그리 보낸다.
   - 메모 상세의 「이슈로」와 옛 이슈 글의 「받아쓴 그대로 열기」는 새 이슈 창을 연다(`issue`). 이슈가 생기거나 거절당하면(`filed`) 그 창이 이 문서에
     `wd:issue-made` 를, 창이 서고 닫히면 `web/secwin.js` 가 `wd:newwin` 을 알린다.
   - 같은 행을 쓰는 다른 화면은 뿌리의 `data-keep` 으로 고른 것의 저장 이름을 가른다. 그게 없어야 목록(`LIST`)이다.
   - 「새로」의 기준은 이번에 보기 시작한 때의 것이다(`seen=` 으로 되돌려 준다). 본 때는 화면이 보일 때만 적는다. */
(function(){
  var root=document.getElementById('th');
  if(!root||root.__th)return;
  root.__th=1;
  var W=window,D=document,BASE=W.WD_BASE||'',K=W.esqFeel.K,NAME=root.dataset.keep||'thoughts';
  var CA=root.classList.contains('ca');       /* 끝난 통화의 쪽(`ideacall_page.py`, 이슈 #20896) — 고르기가 없고, 맨 위 칸과 주제만 행이다 */
  var BUSY=4000,IDLE=20000,EMPTY=6000;        /* 다시 받는 간격(ms) — 옮기거나 정리하는 것이 있을 때, 없을 때, 첫 녹음을 기다리는 빈 목록 */
  var AWAY=300000;                            /* 이만큼 안 보다 돌아오면 새로 보기 시작한 것이다 — 「새로」의 기준을 다시 잡는다 */
  var STALE=10,CAP=90000;                     /* 그린 지 이만큼(초) 지난 문서는 바로 다시 받는다 · 「정리」의 답을 기다리는 시한(ms) */
  var picks=new Map(),once='',mode=false,err='',warn=false,busy=false,told=0,touched=false,anchor='',last='';
  var dead={},from='',seq=0,timer=0,hid=0,looked=false,posted='',down=false,held=null,moving=null,box=null,owed=false;
  var make=(root.dataset.make||'').split(',').filter(Boolean),whoWas=null;      /* 알림이 가져온 주제 · 칠하기 전의 계정 칸 */
  var LIST=!root.hasAttribute('data-keep'),MANY='wd:idea-many',many='',room=LIST?W.wdPick.room(function(){paint();}):null,soon=null;      /* 사람이 고른 쪽 · 세션 자리 · 지우기까지의 줄 */
  var cleanSay='',cleanWarn=false,cleanLost=false;             /* 「녹음 n건 지우기」 줄의 둘째 줄에 남기는 말 — 다음 누름까지, 줄이 갈려도 */
  var grip=null,eat=false,eating=0;            /* 길게 누르고 아직 안 뗀 손가락 · 그 손가락을 뗀 뒤의 click 을 먹나 · 그 시한 */
  var redo=null,cutoff={},pop=null,chased=false;      /* 행 하나를 보내다 진 것(`again`) · 답을 잃은 「다시 하기」의 주소 · 앞의 popstate · 지금 것이 그 되감기인가(`hold`) */

  function one(s,r){return (r||root).querySelector(s);}
  function all(s,r){return Array.prototype.slice.call((r||root).querySelectorAll(s));}
  function rowOf(el){return el&&el.closest?el.closest('.th-it'):null;}
  function shown(){return all('.th-it').filter(function(r){return r.getClientRects().length>0;});}      /* 접힌 「할 일」은 화면에 없다 */
  function unit(id){return /^u-/.test(id);}
  function rowAt(rid){var e=rid?D.getElementById(rid):null;return e&&e.matches('.th-it')?e:null;}
  function phone(){return W.esqFeel.phone();}
  function visible(){return D.visibilityState==='visible'&&!D.prerendering;}
  function listed(){return root.hasAttribute('data-reader');}      /* 빈 목록과 못 읽은 화면에는 없다 */
  function say(text){if(W.esqSwipe)W.esqSwipe.toast(text,null,null,null,K.note);else if(W.wdFresh&&W.wdFresh.toast)W.wdFresh.toast(text);}
  function post(path,args,ctl){
    var b=new URLSearchParams(),t=one('input[name=token]');
    b.set('token',t?t.value:'');
    Object.keys(args).forEach(function(k){[].concat(args[k]).forEach(function(v){b.append(k,v);});});
    return fetch(BASE+path,{method:'POST',credentials:'same-origin',cache:'no-store',body:b,signal:ctl?ctl.signal:undefined});
  }

  /* ── 고르기 ── */
  function save(){
    if(!W.wdKeep)return;
    if(picks.size)W.wdKeep.set(NAME,{p:Array.from(picks.values()),once:once,m:many});else W.wdKeep.del(NAME);
  }
  function load(k){
    var v=k&&k.v;
    picks=new Map();once=many='';
    if(v&&Array.isArray(v.p))v.p.forEach(function(x){if(Array.isArray(x)&&x[0])picks.set(String(x[0]),x);});
    if(v&&typeof v.once==='string')once=v.once;
    if(v&&(v.m==='each'||v.m==='one'))many=v.m;
  }
  function quiet(){err='';warn=false;redo=null;}
  function changed(){once='';if(!picks.size)many='';quiet();save();paint();}      /* 고른 것이 바뀌면 다른 「정리」다 */
  function put(row,on){
    if(!row||row.dataset.pick!=='1')return;
    var id=row.dataset.rid;
    if(on)picks.set(id,entry(row));else picks.delete(id);
  }
  function call(row){return !!row&&row.hasAttribute('data-call');}
  function kind(row){return row.dataset.kind==='unit'?2:call(row)?3:row.dataset.kind==='text'?1:0;}
  /* 하루 칸의 `data-ids` 와 같은 꼴 — 화면 밖에 있어도 이름, 갈래, 만든 이슈의 번호, 몇 건이 되나(`wdPick.count`)를 안다 */
  function entry(row){
    var m=(row.dataset.made||'').split(',').filter(Boolean).map(Number);
    return [row.dataset.rid,row.dataset.when,+row.dataset.at,kind(row)].concat(row.dataset.own?[m,row.dataset.own]:m.length?[m]:[]);
  }
  function toggle(row){if(!row||row.dataset.pick!=='1')return;put(row,!picks.has(row.dataset.rid));anchor=row.dataset.rid;changed();}
  function range(row,on){
    var rs=shown(),a=rs.indexOf(rowAt(anchor)),b=rs.indexOf(row);
    if(a<0)a=b;
    rs.slice(Math.min(a,b),Math.max(a,b)+1).forEach(function(r){put(r,on);});
    changed();
  }
  function days(input){try{return JSON.parse(input.dataset.ids);}catch(_){return [];}}
  function stop(){
    if(busy)return;                             /* 보낸 것의 답이 고른 것을 다시 본다 */
    var bar=one('[data-th-bar]'),had=!!bar&&bar.contains(D.activeElement);
    picks.clear();mode=false;changed();
    if(had)focusRow(rowAt(last)||one('.th-it'));
  }
  function units(){return Array.from(picks.keys()).filter(unit);}
  /* 고른 것 가운데 글이 있는 것(녹음과 주제) — 「정리」가 읽는다. 나머지는 지우기만 된다(이슈 #20838) */
  function ready(){return Array.from(picks.values()).filter(function(x){return x[3]!==0;}).map(function(x){return x[0];});}
  /* n 모두 · u 주제 · c 통화 · k 글이 된 녹음과 통화 · bare 글이 없는 녹음 · m 글이 있는 것 · lone 주제 하나뿐이라 묶을 것이 없다 */
  function tally(){var n=picks.size,u=units().length,m=ready().length,c=Array.from(picks.values()).filter(function(x){return x[3]===3;}).length;return {n:n,u:u,c:c,k:m-u,bare:n-m,m:m,lone:m===1&&u===1};}
  function raw(){return root.dataset.text==='raw';}
  /* 목록에서 보던 차례 — 살펴보는 화면의 건도 이 차례로 선다. 같은 때의 주제는 화면의 차례다 */
  function order(){
    var rs=all('.th-it').map(function(r){return r.dataset.rid;});
    return Array.from(picks.values()).sort(function(a,b){return b[2]-a[2]||rs.indexOf(a[0])-rs.indexOf(b[0]);});
  }
  function names(){return order().map(function(x){return x[1];}).join(', ');}
  function jobs(){try{return JSON.parse(root.dataset.jobs);}catch(_){return [];}}
  /* 지금 누르면 어떻게 되나 — `side` 는 켜진 쪽의 `{n, first, write}` 이고 `two` 는 두 쪽을 견줄 것이 있나다 */
  function side(){
    var c=W.wdPick.count(Array.from(picks.values()),jobs(),raw()),was='',two=c.k>1;
    if(!many&&root.dataset.many==='last')try{was=localStorage.getItem(MANY)||'';}catch(_){}
    c.many=!two?'each':many||(was||root.dataset.many)==='one'&&'one'||'each';
    c.two=two;c.side=c[c.many];
    return c;
  }
  function choose(v){many=v;try{localStorage.setItem(MANY,v);}catch(_){}save();paint();}
  function seg(x,at){return at?W.wdMake.seatWords(at,x.n,x.first,0).seg:'이슈 '+x.n+'건';}      /* 자리를 아직 모르면 이슈 수만 */
  function paint(){
    var bar=one('[data-th-bar]'),n=picks.size,on=mode||n>0||!!err;
    if(!bar)return;
    all('.th-it .th-pk>input').forEach(function(i){i.checked=!i.disabled&&picks.has(i.value);});
    all('[data-th-day]').forEach(function(i){
      var ids=days(i),k=ids.filter(function(x){return picks.has(x[0]);}).length;
      i.checked=k>0&&k===ids.length;i.indeterminate=k>0&&k<ids.length;
    });
    bar.hidden=!on;
    root.classList.toggle('pick',on);
    root.classList.toggle('has',n>0);           /* 고른 것이 있으면 행의 만드는 단추를 감춘다 — 한 건짜리로 잘못 누르지 않게 */
    var N=tally(),u=N.u,k=N.k,m=N.m,mix=u>0&&u<n,top=n?u>0:root.dataset.view==='done'||root.hasAttribute('data-keep'),lost=root.hasAttribute('data-broken');
    var c=one('[data-th-cnt]'),b=one('b',c),s=one('span',c),t=n?names():'행을 누르면 골라진다';
    var P=LIST?side():null;
    b.textContent=n?n+'건 고름':LIST?'아이디어를 고른다':top?'정리한 것을 고른다':'녹음을 고른다';
    if(LIST)s.textContent=P.skip?P.skip+'건은 이미 이슈이거나 글이 없어 빠진다':n?t:'';
    else s.textContent=mix?(n-u>N.c?'녹음 '+(n-u-N.c)+' · ':'')+(N.c?'통화 '+N.c+' · ':'')+'정리한 것 '+u+(N.bare?' · 글이 없는 '+N.bare+'건은 빠진다':''):!N.bare?t:k?'글이 없는 '+N.bare+'건은 정리와 이슈로에서 빠진다':'글이 없어 지우기만 된다';
    s.title=n?t:'';c.classList.toggle('say',LIST?P.skip>0:!!N.bare);
    if(LIST)paintMany(P,lost,on);
    /* 누가 읽나 — 목록은 글 쓰는 세션이 뜰 때 「글을 쓴다」고 하고, 안 뜨는데 「정리」가 켜지면 「정리하면 … 읽는다」고 한다. 메모 상세는 정리할 때만 읽으니 앞에 그 말을 붙인다 */
    var tell=one('[data-th-say]'),who=one('[data-th-who]'),pre=one('[data-th-if]',who),stuck=lost&&(u>0||LIST&&n>0);
    tell.textContent=stuck?'이슈로 간 기록을 읽지 못해 지금은 만들 수 없다':LIST?'글이 이미 있어 바로 살펴본다':'이슈로는 세션 없이 바로 열린다';
    var reads=LIST&&!P.side.write&&!!m&&!N.lone&&!(lost&&u>0);      /* 계정을 쓰는 것이 「정리」뿐이다 */
    if(LIST){
      tell.hidden=!stuck&&(!P.side.n||P.side.write);who.hidden=!reads&&(!tell.hidden||!P.side.write);
      var by=one('b',who),tail=by&&by.nextSibling;
      if(tail)tail.nodeValue=tail.nodeValue.replace(reads?'이 글을 쓴다':'이 읽는다',reads?'이 읽는다':'이 글을 쓴다');
    }else{tell.hidden=!stuck&&!N.lone;who.hidden=!tell.hidden;}
    if(pre){pre.textContent=!LIST||reads?'정리하면':'';pre.hidden=!pre.textContent;}
    var e=one('[data-th-err]');
    e.hidden=!err;e.textContent=err;e.classList.toggle('w',warn);
    /* 폰에서 행 하나를 보내다 졌다 — 고르는 동안에는 행이 안 펴지니 여기서 다시 보낸다. 고른 것과 섞이지 않게 제 단추다 */
    var rd=one('[data-do=redo]');
    rd.hidden=!redo||!err||!phone();
    if(!rd.hidden){rd.textContent=redo.name+'만 '+redo.word;rd.classList.toggle('ghost',n>0);}
    var go=one('[data-do=go]'),mk=one('[data-do=makeall],[data-do=issueall]');
    mk.hidden=lost;
    all('[data-do=wipe]').forEach(function(rm){rm.hidden=u>0;rm.disabled=!n||!!busy;rm.lastChild.nodeValue=busy==='wipe'?'지우는 중':'지우기';});      /* 폰의 ⋯ 에도 있다 */
    all('[data-do=offall]').forEach(function(off){off.hidden=!u||lost;off.disabled=!n||!!busy;off.lastChild.nodeValue=busy==='off'?'바꾸는 중':'일 아님';});
    var bm=one('.th-bm');if(bm){bm.classList.toggle('no',!n||u>0&&lost);if(!n)bm.open=false;}
    go.disabled=!m||N.lone||lost&&u>0;go.textContent=busy==='tidy'?'시작하는 중':'정리';
    go.title=!go.disabled?'고른 것을 주제로 나눠 적는다':stuck&&u?tell.textContent:N.lone?'둘부터 묶는다 — 하나는 이미 정리한 것이다':n?'글이 된 것이 없다':'먼저 고른다';
    mk.disabled=LIST?!P.side.n:!m;mk.textContent=!LIST?'이슈로':busy==='make'?'시작하는 중':P.side.write||!n&&!raw()?'이슈 글 쓰기':'살펴보고 만들기';
    mk.classList.toggle('ghost',making());      /* 새 이슈 창이 서면 채운 단추는 그 창의 것 하나다 — 눌리기는 한다 */
    [go,mk].forEach(function(b){if(busy)b.setAttribute('aria-busy','true');else b.removeAttribute('aria-busy');});      /* 잠그지 않는다 — 초점을 잃는다 */
    /* 폰 단계 껍데기의 하단 줄도 비킨다 — 이 문서의 하단 줄은 thoughts.css 가 `.pick` 으로 감춘다 */
    var low=(on||CA)&&phone(),h=D.documentElement.classList;
    if(h.contains('foot-off')!==low){
      h.toggle('foot-off',low);
      try{if(W.parent!==W)W.parent.wdStage.here();}catch(_){}
    }
    cleanPaint();
    hold();
  }
  /* 몇 건으로 만드나 — 둘을 견줄 것이 없으면 한 줄로 말한다. 지우기까지의 줄은 고르는 동안 이 줄의 머리로 옮긴다 — 세는 동안 늘 멈출 수 있어야 한다 */
  function paintMany(P,lost,on){
    var two=one('[data-th-two]'),line=one('[data-th-one]'),at=on&&picks.size?room():null,host=one('[data-th-soon]'),bar=one('[data-th-bar]'),f=D.activeElement;
    two.hidden=!P.two||lost;line.hidden=P.two||lost;
    all('input',two).forEach(function(i){i.checked=i.value===P.many;one('[data-th-seg='+i.value+']').textContent=seg(P[i.value],at);});
    line.textContent=!picks.size?'행을 누르면 골라진다':P.side.n?seg(P.side,at):'이슈로 만들 것이 없다';
    if(host&&on!==bar.contains(host)){
      if(on)bar.insertBefore(host,bar.firstChild);else root.insertBefore(host,bar);
      if(host.contains(f)&&f!==D.activeElement)f.focus({preventScroll:true});
    }
  }
  /* 폰의 뒤로 한 번은 고르기만 그만둔다. 남긴 고르기를 되살린 문서는 첫 누름을 기다린다 — 누름 없이 기록 칸을 쌓으면 안드로이드 Chrome 의 뒤로가 이
     문서를 통째로 건너뛴다(web/backlayer.js). 남은 칸에 선 문서는 물려받을 뿐이라 바로 한다.
     앞서 쓴 시트나 ＋ 가 남긴 칸은 새 이슈 창이 닫힐 때 함께 되감긴다(`e.wdStep`, web/sheet.js·web/fab.js). 그 되감기가 이 줄의 칸까지 걷은 것은 사람의
     뒤로가 아니라 고른 것을 둔다. 내려앉은 그 남은 칸을 이 줄의 칸으로 삼는다 — 새로 쌓으려면 누름을 기다려야 해서, 바로 온 뒤로가 헛돈다 */
  function hold(){
    var S=history.state;
    if(grip)return;                             /* 길게 누른 손가락을 뗀 뒤에 다시 온다(`ungrip`) */
    if(W.wdBack&&(touched||S&&S.bk>0))W.wdBack.panel(one('[data-th-bar]'),function(){
      if(!chased&&!making()){if(!busy)stop();return;}
      var at=history.state;
      if(chased&&at&&(at.esqSheet||at.fab))try{history.replaceState({bk:1},'');}catch(_){}
      setTimeout(hold,0);
    },null,true);
  }
  /* 셸의 듣개보다 먼저 달려야 한다 — `hold` 가 부르는 닫기는 셸의 잡기 단계에서 온다 */
  W.addEventListener('popstate',function(e){chased=!!(pop&&pop.wdStep);pop=e;setTimeout(function(){chased=false;},0);},true);

  /* ── 보내기 ── 「정리」(`tidy`)와 「이슈 글 쓰기」·「살펴보고 만들기」(`make`)가 이 길 하나다 */
  function word(key){var i=String(key||'').indexOf(':');return i<0?'':key.slice(i+1);}
  function moved(a,b){
    var both=/^acct:/.test(a)&&/^acct:/.test(b);
    return (both?'읽을 계정이':'읽을 계정이나 모델이')+' 바뀌었다('+(word(a)||'모름')+' → '+(word(b)||'모름')+').';
  }
  function stamp(){return Date.now().toString(36)+Math.random().toString(36).slice(2);}
  function whoIs(html){                         /* 계정 칸을 갈고, 견줄 글은 칠하기 전의 것으로 적어 둔다 — 갈린 칸의 앞말(`data-th-if`)은 `paint` 가 다시 채운다 */
    var w=one('[data-th-who]');
    if(!w)return;                               /* 빈 목록에는 고른 것 줄이 없다 */
    if(html!==null)w.innerHTML=html;
    whoWas=w.innerHTML;
  }
  /* 행 하나를 보내다 졌다 — 폰에서 다시 보낼 단추의 말과 할 일을 적어 둔다(`paint`) */
  function again(id,word,go){var r=rowAt(id);redo={id:id,word:word,go:go,name:unit(id)||!r?'이 주제':r.dataset.when+(call(r)?' 통화':' 녹음')};}
  /* `solo` 면 그 행만 보낸다 — 고른 것은 그대로다. `o` 는 만들 때의 `{many, write(글 쓰는 세션이 뜨나), word(단추의 말)}` 다 */
  function send(what,ids,solo,o){
    if(busy||!ids.length||Date.now()-told<K.again)return;      /* 방금 바뀐 계정을 못 본 채 이어 누른 것은 치지 않는다 */
    var row=solo?rowAt(ids[0]):null,mk=what==='make',was=root.dataset.reader,ctl=W.AbortController?new AbortController():null,no=(mk?'이슈 글을':'정리를')+' 시작하지 못했다(HTTP ';
    var cap=setTimeout(function(){if(ctl)ctl.abort();},CAP),had=!!row&&row.contains(D.activeElement),kept=solo?'':' 고른 것은 그대로다.';
    if(!mk){once=once||stamp();save();}
    if(row)row.setAttribute('aria-busy','true');
    busy=solo?'row':what;quiet();paint();
    post(mk?'/thoughts/make':'/thoughts/tidy',mk?{pick:ids,many:o.many,who:was}:{pick:ids,who:was,once:once},ctl).then(function(r){
      return r.json().then(function(j){return j&&(j.mid||j.href||j.message)?j:{message:no+r.status+')'};},
        function(){return {message:no+r.status+')'};});
    },function(){return {lost:1};}).then(function(j){
      clearTimeout(cap);busy=false;
      if(solo&&(row=rowAt(ids[0])))row.removeAttribute('aria-busy');
      if(j.href)return made(ids,j.href,!!kept,had,o.write);
      if(j.mid)return sent(ids,j.mid,had);
      warn=j.error==='who';
      if(solo&&j.error!=='gone')again(row?row.dataset.rid:ids[0],mk?o.word:'정리',function(){send(what,ids,true,o);});
      if(j.lost)err='관제소의 답을 받지 못했다.'+kept+' 다시 눌러도 두 번 시작하지 않는다.';
      else if(j.error==='who'&&j.reader){
        root.dataset.reader=j.reader.key;whoIs((j.who_html||'').replace(LIST?'이 읽는다':/$^/,'이 글을 쓴다'));
        err='그 사이 '+moved(was,j.reader.key)+' 아직 시작하지 않았다. 이대로 '+(mk?'이슈 글을 쓰려면':'정리하려면')+' 한 번 더 누른다.';told=Date.now();
      }else if(j.error==='gone'){
        var out=(j.ids||[]).filter(function(id){return picks.delete(id);}).length;
        if(out)once='';
        err=j.message+'.'+(out?' 고른 것에서 뺐고':'')+' 아직 시작하지 않았다.';
      }else err=j.message+'.'+kept;
      save();paint();
      if(had)back(row);
      if(CA||j.lost||j.error==='gone')refresh();      /* 통화의 쪽은 맨 위 칸이 읽을 계정을 말한다 */
    });
  }
  function press(){var N=tally();if(N.m&&!N.lone)send('tidy',ready());}
  /* 고른 것을 모두 보낸다 — 빠질 것도 함께 보내야 살펴보는 화면이 몇 건이 빠졌는지 말한다 */
  function makeAll(){var P=side();if(P.side.n)send('make',order().map(function(x){return x[0];}),false,{many:P.many,write:P.side.write});}
  function makeRow(b,row){
    var ids=b.dataset.ids?b.dataset.ids.split(','):[row.dataset.rid];
    send('make',ids,true,{many:'each',write:!b.dataset.ids&&W.wdPick.count([entry(row)],jobs(),raw()).each.write,word:b.lastChild.nodeValue,row:row.dataset.rid});
  }
  function drop(ids){                           /* 고르기를 끝낸다 — 보낸 단추에 있던 초점은 그 첫 행으로 간다 */
    var bar=one('[data-th-bar]'),had=!!bar&&bar.contains(D.activeElement);
    picks.clear();mode=false;changed();
    if(had)focusRow(ids.map(rowAt).filter(Boolean)[0]||one('.th-it'));
  }
  function sent(ids,mid,had){                   /* `had` 는 행 하나(통화의 쪽의 「정리」)에서 눌러 초점이 거기 있었다 */
    drop(ids);
    refresh().then(function(){
      if(had)back(rowAt(ids[0]));
      /* 도는 줄이 이 화면에 서면 그것이 답이다. 메모 상세와, 재료의 행이 없는 보기에서는 말로 한다 */
      if(!CA&&(!LIST||!one('.th-m[data-memo="'+mid+'"]')))say('정리를 시작했다');
    });
  }
  /* 묶음이 섰다 — 살펴보는 화면으로 간다. 설정이 「목록에 남는다」여도 글이 이미 다 있으면 기다릴 것이 없어 간다 */
  function made(ids,href,picked,had,write){
    if(picked)drop(ids);else paint();
    if(!write||root.dataset.open!=='row')return leave(href);
    refresh().then(function(){
      if(!picked&&had)back(rowAt(ids[0]));
      if(!one('a[href="'+href+'"]'))say('이슈 글을 쓰기 시작했다');
    });
  }
  /* 고르기가 쌓은 기록 칸을 걷은 뒤에 떠난다 — 걷는 되감기가 새 이동을 되돌린다 */
  function leave(href){function go(){location.assign(href);}if(W.wdBack)W.wdBack.after(go);else go();}

  /* ── 새 이슈 창 ── `ids` 의 글로 채워 연다 — 주제(uid), 녹음(rid), 쓰는 중이거나 못 쓴 이슈 글(`r-<mid>`). 만드는 것은 그 창에서 사람이 한다.
     못 여는 까닭(이미 이슈가 됐다 …)은 창이 말한다. `row` 는 누른 행이다 — 초점이 그리 돌아온다 */
  function issue(ids,b,row){
    var S=W.wdSecWin;
    if(busy||!ids.length)return;
    from=row?row.dataset.rid:ids.indexOf(last)>=0?last:ids[0];
    quiet();
    if(!S||!S.newIssue||!S.newIssue({q:'seed='+ids.join(','),origin:b})){err='새 이슈 창을 열지 못했다.'+(picks.size?' 고른 것은 그대로다.':'');if(row)again(row.dataset.rid,'이슈로',function(){issue(ids,b,rowAt(row.dataset.rid));});}
    paint();
  }
  /* 「이슈 글이 됐다」 알림으로 왔다(`?make=`) — 묶음이 있으면 서버가 벌써 그리 보냈다. 없으면 남은 주제로 묶음을 지어 간다. 주소에서 `make` 를 떼어
     뒤로 와도 다시 가지 않는다 */
  function unmake(){
    var u=new URL(location.href);
    if(!u.searchParams.has('make'))return;
    u.searchParams.delete('make');u.searchParams.set('view','done');
    try{history.replaceState(history.state,'',u.pathname+u.search+u.hash);}catch(_){}
  }
  function arrive(){
    var ids=make,r=rowAt(ids[0]);
    if(!ids.length||!visible())return;          /* 미리 그린 문서는 보일 때 간다 */
    make=[];
    if(r)r.scrollIntoView({block:'nearest'});
    send('make',ids,true,{many:'each',write:false,word:'살펴보고 만들기'});
  }
  function making(){try{return !!(W.wdSecWin&&W.wdSecWin.isNewOpen&&W.wdSecWin.isNewOpen());}catch(_){return false;}}
  /* 셸의 초점이 바탕에 떨어져 있다 — 창이 돌려줄 단추를 못 찾았다 */
  function loose(){try{var P=W.parent.document;return P.hasFocus()&&P.activeElement===P.body;}catch(_){return false;}}
  /* `filed` 는 만들지 않고 거절한 것이다(하나가 이미 이슈였거나 없어졌다) — 그것(`gone`)만 빼고 나머지는 고른 채 둔다. 화면에 있는 것은 다시 받을 때도 걸러진다 */
  D.addEventListener('wd:issue-made',function(e){
    var d=e.detail||{},ids=typeof d.seed==='string'?d.seed.split(',').filter(function(id){return /^(u-.+|r-.+|[0-9a-f]{32})$/.test(id);}):[],hit=false;
    if(!ids.length)return;
    (d.filed?[].concat(d.gone||[]):ids).forEach(function(id){
      if(!/^r-/.test(id)){if(picks.delete(id))hit=true;return;}
      all('[data-mid="'+id.slice(2)+'"]').forEach(function(b){if(picks.delete(rowOf(b).dataset.rid))hit=true;});
    });
    if(hit){if(!picks.size)mode=false;changed();}
    refresh().then(function(){
      if(making())owed=true;else back(rowAt(from)||rowAt(ids[0]));      /* 창이 아직 서 있다(차례의 다음 것, 거절, 첨부 실패) — 닫힌 뒤에 돌려준다 */
    });
  });
  D.addEventListener('wd:newwin',function(){
    paint();
    if(making()||!owed)return;
    owed=false;
    setTimeout(function(){if(!making()&&(D.hasFocus()||loose()))back(rowAt(from));},60);      /* 창이 먼저 제 자리로 돌려 본다 */
  });
  /* 누르던 단추가 사라졌으면 그 행으로 — 창의 글 칸처럼 딴 데서 쓰고 있으면 두고, 폰에서는 초점을 옮기지 않는다 */
  function back(row){
    var a=D.activeElement,bar=one('[data-th-bar]');
    if(phone()||a&&a!==D.body&&a.isConnected&&!(bar&&bar.contains(a)&&!a.getClientRects().length))return;
    focusRow(row||shown()[0]);
  }

  /* ── 일 아님과 되돌리기 ── 되돌릴 수 있어 묻지 않는다. 못 하면 고른 것 줄이 까닭을 말하고 고른 것은 그대로다 */
  function aside(ids,on,b){
    var bar=one('[data-th-bar]'),had=D.activeElement,ctl=W.AbortController?new AbortController():null,cap=setTimeout(function(){if(ctl)ctl.abort();},CAP),row=rowOf(b),many=b.dataset.do==='offall';
    if(busy||!ids.length){clearTimeout(cap);return;}
    had=!!had&&(!!bar&&bar.contains(had)||had===b);
    busy='off';quiet();paint();
    post(on?'/thoughts/back':'/thoughts/off',{pick:ids},ctl).then(function(r){
      return r.json().catch(function(){return {};}).then(function(j){return Array.isArray(j.done)?j:{message:j.message||'바꾸지 못했다(HTTP '+r.status+')'};});
    }).catch(function(){return {message:'관제소의 답을 받지 못했다'};}).then(function(j){
      clearTimeout(cap);busy=false;
      if(!j.done){
        err=j.message+'.'+(picks.size?' 고른 것은 그대로다.':'');
        if(!many)again(ids[0],on?'되돌리기':'일 아님',function(){aside(ids,on,b);});
      }
      else{
        var left=ids.filter(function(id){return j.done.indexOf(id)<0;}),kept=0;
        /* 건너뛴 주제는 이미 갈 곳이 있거나 지운 것이라 더 고를 것이 아니다. 건너뛴 녹음은 지우거나 정리할 수 있어 고른 채 둔다 */
        ids.forEach(function(id){if(left.indexOf(id)<0||unit(id))picks.delete(id);else if(picks.has(id))kept++;});
        if(!picks.size)mode=false;
        once='';
        if(left.length&&many){
          err=left.length+'건은 「일 아님」으로 두지 않았다 — 이미 이슈가 됐거나 정리했거나 아직 글이 아니다.'+(kept?' 녹음 '+kept+'건은 고른 채로 두었다.':'');
          warn=true;
        }else if(left.length)say('이미 이슈가 됐거나 정리했거나 지운 것이라 그대로다');
      }
      save();paint();
      if(j.done)refresh().then(function(){if(had)back(row||rowAt(ids[0]));});
    });
  }

  /* ── 여럿 지우기 ── 되돌릴 수 없어 몇 건인지 묻는다. 필터에 가렸거나 다른 쪽에 있는 것도 고른 채라 그 수를 함께 말한다 */
  function wipe(){
    if(busy||!picks.size)return;
    var ids=Array.from(picks.keys()),bar=one('[data-th-bar]'),had=!!bar&&bar.contains(D.activeElement);      /* 잠그면 초점을 잃으니 먼저 잰다 */
    if(units().length)return;                   /* 정리한 주제는 지우지 않는다 — 그때 이 단추는 없다 */
    var made=[];
    picks.forEach(function(x){(x[4]||[]).forEach(function(i){if(made.indexOf(i)<0)made.push(i);});});
    var ctl=W.AbortController?new AbortController():null,cap,away=ids.filter(function(id){return !rowAt(id);}).length;
    var c=tally().c,r=ids.length-c,what=c?(r?'녹음 '+r+'건과 통화 '+c:'통화 '+c):'녹음 '+r;
    if(!W.confirm('고른 '+what+'건을 지울까요?\n'+(away?'지금 화면에 안 보이는 '+away+'건도 함께 지운다. ':'')
      +(!c?'글과 소리를 함께 지운다.':r?'녹음은 글과 소리를, 통화는 오간 말을 지운다.':'오간 말을 지운다.')+' 되돌릴 수 없다. 이미 정리한 메모는 남는다.'
      +(made.length?' 이미 만든 이슈 '+made.map(function(i){return '#'+i;}).join(', ')+' 는 남는다.':'')))return;
    cap=setTimeout(function(){if(ctl)ctl.abort();},CAP);        /* `clean` 과 같다 */
    busy='wipe';quiet();paint();
    post('/thoughts/delete',{pick:ids},ctl).then(function(r){return r.ok?r.json():null;}).catch(function(){return null;}).then(function(j){
      clearTimeout(cap);busy=false;
      var left=j&&Array.isArray(j.left)?j.left.length:0,done=j&&Array.isArray(j.done)?j.done:[],rs=all('.th-it'),at=-1;
      done.forEach(function(id){
        var r=rowAt(id);
        dead[id]=1;picks.delete(id);
        if(r){if(at<0)at=rs.indexOf(r);r.remove();}
      });
      once='';if(j)mode=false;
      if(!j)err='관제소의 답을 받지 못했다. 고른 것은 그대로다. 다시 눌러도 된다.';
      else if(left)err=left+'건은 지우지 못했다. 고른 채로 두었다.';
      save();paint();
      if(had&&!phone()){rs=all('.th-it');focusRow(rs[Math.min(Math.max(at,0),rs.length-1)]);}
      refresh();
    });
  }

  /* ── 이슈가 된 녹음 지우기 ── 서버가 지우기 바로 앞에 다시 재서, 그새 바뀐 것은 `left` 로 남는다 */
  function cleanPaint(){
    var box=one('[data-th-clean]'),b=box&&one('[data-do=clean]',box),kept=one('.th-kept');
    if(b){
      b.textContent=busy==='clean'?'지우는 중':'녹음 '+b.dataset.ids.split(',').length+'건 지우기';
      if(busy==='clean')b.setAttribute('aria-busy','true');else b.removeAttribute('aria-busy');      /* 잠그지 않는다 — 초점을 잃는다 */
    }
    if(!cleanSay||root.dataset.view!=='issue')return;
    if(cleanLost&&!b){cleanSay='';cleanLost=false;return;}      /* 답만 잃고 지워졌다 — 누를 것이 없고, 서버가 그린 줄이 맞다 */
    var line=box?one('[data-th-clean-say]',box):kept;
    if(!line){                                  /* 지운 뒤 줄이 통째로 없어졌다 — 말할 자리만 세운다 */
      line=D.createElement('p');line.className='th-kept';line.setAttribute('data-wd-foot','');
      root.insertBefore(line,one('[data-th-bar]'));
    }
    line.textContent=cleanSay;line.dataset.say=cleanWarn?'warn':'err';      /* 못 지웠으면 err, 일부만 남았으면 warn */
  }
  function clean(b){
    if(busy)return;
    var ids=b.dataset.ids.split(','),kept=+b.closest('[data-th-clean]').dataset.kept;
    if(!W.confirm('이슈가 된 녹음 '+ids.length+'건을 지울까요?\n글과 소리를 지운다. 되돌릴 수 없다. 만든 이슈와 정리한 메모는 남는다.'
      +(kept?' 빠진 '+kept+'건은 그대로 둔다.':'')))return;
    var ctl=W.AbortController?new AbortController():null,cap=setTimeout(function(){if(ctl)ctl.abort();},CAP);      /* 물은 뒤에 — 창을 오래 띄워 두면 보내자마자 끊긴다 */
    busy='clean';cleanSay='';cleanWarn=cleanLost=false;paint();
    post('/thoughts/clean',{pick:ids},ctl).then(function(r){
      return r.json().catch(function(){return {};}).then(function(j){return Array.isArray(j.done)?j:{message:j.message||'지우지 못했다(HTTP '+r.status+')'};});
    }).catch(function(){cleanLost=true;return {message:'관제소의 답을 받지 못했다. 다시 눌러도 된다'};}).then(function(j){
      clearTimeout(cap);busy=false;
      if(!j.done)cleanSay=j.message;
      else{
        var had=picks.size;
        j.done.forEach(function(id){dead[id]=1;picks.delete(id);});
        if(picks.size<had){once='';if(!picks.size)mode=false;save();}
        if(j.left.length){cleanSay=j.left.length+'건은 그새 바뀌어 지우지 않았다';cleanWarn=true;}
        if(j.done.length)say('녹음 '+j.done.length+'건을 지웠다. 이슈는 그대로다');
      }
      paint();
      refresh();
    });
  }

  /* ── 다시 받기 ── */
  /* 도는 것이 있나 — 옮기는 녹음, 도는 정리와 이슈 글, 묶는 중인 주제(메모 상세에는 그 행뿐이다) */
  function turning(){return one('.th-it[data-kind=wait],.th-m.run')||!root.hasAttribute('data-broken')&&one('.th-u[data-pick="0"]:not(.gone)');}
  function plan(){
    clearTimeout(timer);
    if(!visible())return;
    timer=setTimeout(function(){refresh();},!listed()?EMPTY:turning()?BUSY:IDLE);
  }
  function refresh(o){
    o=o||{};
    var me=++seq,d=root.dataset,q=o.q===undefined?d.q||'':o.q,same=q===(d.q||''),a=['frag=1'];
    function arg(k,v){if(v)a.push(k+'='+encodeURIComponent(v));}
    arg('view',d.view);arg('q',q);arg('only',d.only);
    if(same&&+d.page>1)arg('page',d.page);
    if(!o.look)arg('seen',d.seen);
    if(same)arg('stay',all('.th-it').map(function(r){return r.dataset.rid;}).join(','));
    clearTimeout(timer);
    return fetch(location.pathname+'?'+a.join('&'),{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok)throw new Error(r.status);
      return r.text();
    }).then(function(t){
      return new Promise(function(done){
        function go(){done(me===seq&&apply(t,same,o.look));}
        if(down)held=go;else go();              /* 누르는 손 밑에서 갈지 않는다 */
      });
    }).then(function(ok){if(me===seq)plan();return ok;},function(){
      if(me===seq)plan();
      if(o.q!==undefined&&me===seq)say('다시 받지 못했다. 앞의 목록이다');
      return false;
    });
  }
  function letgo(){down=false;if(moving){focusRow(moving,true);moving=null;}if(held){var f=held;held=null;setTimeout(f,60);}}      /* 뗀 뒤의 click 이 먼저다 */
  function bare(h){return h.replace(/ open=""/g,'').replace(/ style="[^"]*"/g,'');}
  function part(sel,nu,before){
    var a=one(sel),b=one(sel,nu);
    if(a&&b){if(a.outerHTML!==b.outerHTML)a.replaceWith(b);}
    else if(a)a.remove();
    else if(b)root.insertBefore(b,before());
  }
  function sound(a,b){                          /* 펼친 줄 — 있던 소리는 그대로 두고 곁의 단추만 간다 */
    var x=one('audio',a),y=one('audio',b);
    if(a.innerHTML===b.innerHTML)return;
    if(!x||!y||x.getAttribute('src')!==y.getAttribute('src')){a.innerHTML=b.innerHTML;return;}
    Array.prototype.slice.call(a.children).forEach(function(e){if(e!==x)e.remove();});
    Array.prototype.slice.call(b.children).forEach(function(e){if(e!==y)a.appendChild(e);});
  }
  function patch(a,b){
    if(!one('.th-op',b)){if(a.outerHTML!==b.outerHTML)a.replaceWith(b);return false;}      /* 이슈 행 — 펼치는 것도 듣는 것도 없다 */
    var came=a.dataset.kind!=='text'&&b.dataset.kind==='text',x=one('.th-en',a),y=one('.th-en',b);
    Array.prototype.forEach.call(b.attributes,function(t){if(t.name!=='class'&&a.getAttribute(t.name)!==t.value)a.setAttribute(t.name,t.value);});
    Array.prototype.slice.call(a.attributes).forEach(function(t){if(/^data-/.test(t.name)&&!b.hasAttribute(t.name))a.removeAttribute(t.name);});
    if(b.classList.contains('gone')&&!a.classList.contains('gone'))one('.th-op',a).open=false;      /* 갈 곳을 찾은 주제는 한 줄로 물러선다 */
    ['tidied','gone'].forEach(function(c){a.classList.toggle(c,b.classList.contains(c));});
    ['.th-pk','.th-tm','.th-bd'].forEach(function(s){var p=one(s,a),q=one(s,b);if(p&&q&&bare(p.outerHTML)!==bare(q.outerHTML))p.replaceWith(q);});
    sound(one('.th-pl',a),one('.th-pl',b));
    if(bare(x.innerHTML)!==bare(y.innerHTML)&&!one('.th-mn[open]',a))x.innerHTML=y.innerHTML;      /* 연 메뉴는 다음 번에 */
    return came;
  }
  function key(e){return e.dataset.rid?'r'+e.dataset.rid:e.dataset.g?'g'+e.dataset.g:e.dataset.k?'k'+e.dataset.k
    :e.matches('.th-day')?'d'+(one('input',e)?one('input',e).getAttribute('aria-label'):''):'b'+e.textContent;}
  /* 접힌 「할 일」 줄 — 펴 둔 것은 편 채 둔다. 거르는 말이 걸려 서버가 편 것은 편다 */
  function refold(a,b){
    if(b.open)a.open=true;
    if(one('summary',a).innerHTML!==one('summary',b).innerHTML)one('summary',a).innerHTML=one('summary',b).innerHTML;
  }
  function list(L,N,same){
    var old={},at=L.firstElementChild,came=[];
    Array.prototype.slice.call(L.children).forEach(function(e){old[key(e)]=e;});
    var next=Array.prototype.slice.call(N.children),has={};
    next.forEach(function(e){has[key(e)]=1;});
    Object.keys(old).forEach(function(k){if(!has[k]){if(at===old[k])at=at.nextElementSibling;old[k].remove();}});
    next.forEach(function(e){
      var o=old[key(e)];
      if(!o){
        L.insertBefore(e,at);
        if((e.dataset.rid||e.dataset.g)&&W._keepTab)W._keepTab(e);
        if(same&&e.dataset.rid&&one('.th-new',e))came.push(e);
        return;
      }
      if(o!==at)L.insertBefore(o,at);else at=at.nextElementSibling;
      if(e.dataset.rid){if(patch(o,e))came.push(o);}
      else if(e.dataset.g)came=came.concat(list(o,e,same));
      else if(e.matches('.th-fold'))refold(o,e);
      else if(o.outerHTML!==e.outerHTML)o.replaceWith(e);
    });
    return came;
  }
  function apply(text,same,look){
    var t=D.createElement('template'),nu;
    t.innerHTML=text;nu=t.content.querySelector('[data-th]');
    if(!nu)return false;
    if(!listed()||!nu.hasAttribute('data-reader')){
      if(listed()&&!nu.hasAttribute('data-empty'))return false;      /* 이번에 못 읽었다 — 앞의 목록을 둔다 */
      if(listed()||nu.hasAttribute('data-reader')){save();location.reload();return false;}      /* 첫 녹음이 왔거나 다 지웠다 — 틀이 다르다 */
      if(root.innerHTML!==nu.innerHTML)root.innerHTML=nu.innerHTML;
      root.toggleAttribute('data-empty',nu.hasAttribute('data-empty'));
      return true;
    }
    if(!same)cleanSay='';                       /* 다른 필터의 줄이다 */
    Object.keys(dead).forEach(function(id){var r=t.content.getElementById(id);if(r)r.remove();});      /* 지우기 앞에 떠난 답이 늦게 왔다 */
    var f=D.activeElement,row=rowOf(f),rid=row&&row.dataset.rid,rs=all('.th-it'),i=rs.indexOf(row),chip=f&&f.matches&&f.matches('.wf-seg [data-view]')?f.dataset.view:null;
    var was=root.dataset.reader,now=nu.dataset.reader,came;
    function top(){return one('.th-tools')||one('[data-th-list]');}      /* 메모 상세에는 도구 줄이 없다 */
    part('.th-note:not(.th-lost)',nu,function(){return one('.th-lost')||top();});
    part('.th-lost',nu,top);
    part('.th-fl',nu,function(){return one('[data-th-list]');});
    part('.wf-seg',nu,function(){return one('.th-tools').firstChild;});
    if(CA){
      var lg=one('.ca-log'),nl=one('.ca-log',nu),bar=function(){return one('[data-th-bar]');};
      if(lg&&nl)nl.open=lg.open;                /* 펴 둔 오간 말은 편 채 둔다 */
      part('.ca-log',nu,function(){return one('.ca-acts');});part('.ca-acts',nu,bar);part('.ca-bot',nu,bar);
      root.classList.toggle('one',nu.classList.contains('one'));
    }
    part('.th-last',nu,function(){return null;});
    part('.th-only',nu,function(){return one('[data-th-list]');});
    part('p.pgl',nu,function(){return one('[data-th-clean]')||one('.th-kept')||one('[data-th-bar]');});
    var cleaning=!!(f&&f.matches&&f.matches('[data-do=clean]'));
    if(busy!=='clean'){                         /* 보낸 것의 답이 오기 전에는 누른 줄을 둔다 */
      part('[data-th-clean]',nu,function(){return one('.th-kept')||one('[data-th-bar]');});
      part('.th-kept',nu,function(){return one('[data-th-bar]');});
    }
    came=list(one('[data-th-list]'),one('[data-th-list]',nu),same);
    if(soon)soon.take(one('[data-th-soon]',nu),nu.dataset.view==='issue');
    var now2=false;                             /* 고른 채 글이 된 것은 이제 「정리」도 된다 */
    picks.forEach(function(x,id){
      var r=rowAt(id);
      if(!r)return;
      if(unit(id)){if(r.dataset.pick!=='1'&&!nu.hasAttribute('data-broken')){picks.delete(id);now2=true;}return;}      /* 다른 창에서 이슈가 됐다 */
      var k=(x[3]===0)!==(kind(r)===0);
      if(k||String(x[4]||'')!==(r.dataset.made||'')||(x[5]||'')!==(r.dataset.own||'')){if(k)now2=true;picks.set(id,entry(r));}
    });
    root.toggleAttribute('data-broken',nu.hasAttribute('data-broken'));
    if(now2){if(!busy)once='';save();}          /* 「정리」가 읽을 것이 늘었다 — 앞에 보낸 것과 다른 정리다 */
    var w2=one('[data-th-who]',nu).innerHTML;
    if(w2!==whoWas&&!busy)whoIs(w2);
    Array.prototype.forEach.call(nu.attributes,function(a){
      if(!/^data-/.test(a.name)||(a.name==='data-seen'&&!look)||(a.name==='data-reader'&&busy))return;
      root.setAttribute(a.name,a.value);
    });
    var N=tally();
    if(was!==now&&!busy&&N.m&&!N.lone){err=moved(was,now)+' 고른 것은 그대로다.';warn=true;told=Date.now();}
    paint();
    if(chip!==null&&!f.isConnected){f=one('.wf-seg [data-view="'+chip+'"]');if(f)f.focus({preventScroll:true});}
    else if(rid&&!f.isConnected){rs=all('.th-it');focusRow(rowAt(rid)||rs[Math.min(i,rs.length-1)],true);}
    else if(cleaning&&!f.isConnected&&!phone()){f=one('[data-do=clean]');if(f)f.focus({preventScroll:true});else focusRow(shown()[0]);}
    if(box){box.defaultValue=root.dataset.q;box._wdFilter.redraw();}      /* 받은 글은 친 것이 아니다 — 당겨서 다시 읽기가 이 칸 탓에 막히지 않는다 */
    came.forEach(function(r){r.classList.add('came');setTimeout(function(){r.classList.remove('came');},1300);});
    if(came.length)seen();
    return true;
  }

  /* ── 본 때 ── */
  function seen(){
    var at=root.dataset.now;
    if(!visible()||!listed()||posted===at||!root.hasAttribute('data-seen'))return;
    posted=at;
    post('/thoughts/seen',{at:at}).catch(function(){posted='';});
  }
  function look(stale){looked=true;if(stale)refresh({look:1}).then(seen);else{seen();plan();}}
  function wake(){
    if(!visible()){hid=hid||Date.now();clearTimeout(timer);return;}
    var gone=hid?Date.now()-hid:0;
    hid=0;arrive();
    if(soon)soon.look();
    if(!looked)look(Math.abs(Date.now()/1000-root.dataset.now)>STALE);
    else if(gone>AWAY)look(true);
    else refresh();
  }
  D.addEventListener('visibilitychange',wake);
  D.addEventListener('prerenderingchange',wake);
  W.wdFresh=W.wdFresh||{};
  W.wdFresh.refresh=function(){refresh();};      /* 셸의 다시 받기(뒤로 와 되살아난 문서)도 이 길이다 */

  /* ── 누르기 ── */
  function focusRow(row,quiet){
    var s=row&&(one('.th-op>summary,.th-hit',row)||(CA?row:null));
    if(!s)return;
    s.focus({preventScroll:true});
    if(!quiet)row.scrollIntoView({block:'nearest'});
  }
  function flash(b,ok){                         /* 누른 단추가 답한다. 그새 접혀 단추가 안 보이면 알림으로 말한다 */
    var t=ok?'복사했다':'복사하지 못했다';
    if(!b.getClientRects().length){say(t);return;}
    var was=b.__was||(b.__was=b.innerHTML),i=one('.msr',b);
    if(!i)b.textContent=t;
    else{i.textContent=ok?'check':'warning_amber';if(b.matches('.mi'))b.lastChild.nodeValue=t;}
    b.setAttribute('aria-label',t);
    clearTimeout(b.__t);
    b.__t=setTimeout(function(){
      var m=b.closest('details.rowmenu');
      b.innerHTML=was;
      if(b.matches('.th-ib'))b.setAttribute('aria-label','글 복사');else b.removeAttribute('aria-label');
      if(m&&m.open){m.open=false;one('summary',m).focus({preventScroll:true});}
    },1200);
  }
  function copy(text,b){
    function old(){
      var a=D.createElement('textarea'),ok=false;
      a.value=text;a.style.cssText='position:fixed;opacity:0';
      D.body.appendChild(a);a.select();
      try{ok=D.execCommand('copy');}catch(_){}
      a.remove();b.focus({preventScroll:true});flash(b,ok);
    }
    if(navigator.clipboard&&W.isSecureContext)navigator.clipboard.writeText(text).then(function(){flash(b,true);},old);else old();
  }
  /* 남긴 아이디어로 새 통화를 건다(이슈 #20896, 시안 판단 20). 거는 일과 통화 중에 묻는 작은 창은 web/call.js 의 몫이고, 마이크가 열리려면 사람의
     누름에서 이어져야 한다. ⋯ 에서 눌렀으면 메뉴가 쌓은 기록 칸을 걷은 뒤에 간다(web/backlayer.js `after`) — 걷는 중에 가면 되감기가 새 화면을 되돌린다 */
  function talk(b){
    var ref=b.dataset.ref,line=b.dataset.line;
    function go(){
      if(W.WDCallIdea)W.WDCallIdea({from:ref,line:line});
      else W.location.href=BASE+'/thoughts/call?from='+encodeURIComponent(ref)+'&go=1';
    }
    if(W.wdBack)W.wdBack.after(go);else go();
  }
  function act(b){
    var row=rowOf(b)||rowAt(b.dataset.for),a=b.dataset.do,m=b.closest('details.rowmenu');
    if(a==='talk'){if(m)m.open=false;return talk(b);}      /* 끝난 통화의 쪽에서는 행 밖이다 */
    if(a==='copy'&&one('[data-copy]',row))return copy(one('[data-copy]',row).dataset.copy,b);
    if(a==='copy')return copy(['.th-ti','.th-tx'].map(function(s){var e=one(s,row);return e?e.textContent:'';}).filter(Boolean).join('\n'),b);
    if(a==='issue'){                            /* 이 행만이다 — 고른 것은 그대로 둔다 */
      var id=row.dataset.rid;
      if(m)m.open=false;
      return issue([id],b,row);
    }
    if(a==='make'){if(m)m.open=false;return makeRow(b,row);}      /* 이것도 */
    if(a==='tidy')return send('tidy',[row.dataset.rid],true);
    if(a==='raw')return issue(['r-'+b.dataset.mid],b,row);
    if(a==='issueall')return issue(ready(),b);
    if(a==='makeall')return makeAll();
    if(a==='off'||a==='on'){if(m)m.open=false;return aside([row.dataset.rid],a==='on',b);}
    if(m&&(a==='offall'||a==='wipe'))m.open=false;
    if(a==='offall')return aside(Array.from(picks.keys()),false,b);
    if(a==='pick'){if(m)m.open=false;mode=true;put(row,true);anchor=row.dataset.rid;return changed();}
    if(a==='mode'){if(root.dataset.view==='issue')return;mode=true;return paint();}      /* 이슈 행은 고를 것이 아니다 */
    if(a==='stop')return stop();
    if(a==='go')return press();
    if(a==='redo')return redo?redo.go():undefined;
    if(a==='wipe')return wipe();
    if(a==='clean')return clean(b);
    if(a==='reload')return refresh();
  }
  /* 폰에서 고르는 동안은 행 전체가 누르는 자리다 — 펼침과 링크보다 먼저 받는다. 고를 수 없는 행(이슈, 이미 간 주제)의 링크는 그대로 간다 */
  root.addEventListener('click',function(e){
    var r=rowOf(e.target);
    if(!r||!root.classList.contains('pick')||!phone()||e.target.closest('.th-pk,[data-do],.th-mn,audio')||r.dataset.pick!=='1'&&e.target.closest('a[href]'))return;
    e.preventDefault();e.stopPropagation();toggle(r);
  },true);
  root.addEventListener('click',function(e){
    var t=e.target,b=t.closest('[data-do]'),c=t.closest('[data-copy]'),r=rowOf(t);
    if(c)return copy(c.dataset.copy,c);
    if(b)return b.type==='submit'?undefined:act(b);
    if(t.matches('[name=th-many]'))return choose(t.value);
    if(t.matches('[data-th-day]')){
      var on=t.checked;
      days(t).forEach(function(x){if(on)picks.set(x[0],x);else picks.delete(x[0]);});
      return changed();
    }
    if(!r)return;
    if(t.matches('input[name=pick]')){
      if(e.shiftKey&&anchor)range(r,t.checked);else{put(r,t.checked);changed();}
      anchor=r.dataset.rid;return;
    }
    /* 덮은 자리 위의 글(펼친 행의 글, 메모 상세의 글)을 누르면 펼침 머리를 대신 누른다. 글을 긁거나 두 번 눌러 낱말을 고르는 것은 펴기도 접기도 아니다 */
    if(t.closest('.th-bd')&&!t.closest('a')&&one('.th-op',r)&&!e.defaultPrevented){
      var was=one('.th-op',r).open,flip=function(){if(!String(getSelection())&&one('.th-op',r).open===was)one('.th-op>summary',r).click();};
      clearTimeout(r.__flip);
      if(e.pointerType==='touch'||!was&&e.detail<2)flip();else if(e.detail<2)r.__flip=setTimeout(flip,250);      /* 접기만 두 번째 누름을 기다린다 */
    }
  });
  root.addEventListener('mousedown',function(e){if(e.shiftKey&&e.target.closest('.th-pk'))e.preventDefault();});      /* 사이까지 고를 때 글이 긁히지 않게 */
  /* 오른쪽 단추는 세지 않는다 — 메뉴가 뗌을 삼키면 다시 받기가 다음 누름까지 선다. 놓친 뗌은 단추 없이 움직이는 것으로 안다 */
  D.addEventListener('pointerdown',function(e){if(!e.button)down=true;},true);
  D.addEventListener('pointermove',function(e){if(down&&!e.buttons)letgo();},true);
  D.addEventListener('click',function(){if(!touched){touched=true;if(one('[data-th-bar]'))hold();}},true);
  ['pointerup','pointercancel'].forEach(function(n){D.addEventListener(n,letgo,true);});
  D.addEventListener('dragend',letgo,true);

  /* 거절한 쪽이 적은 까닭 — `ui.alert` 의 설명이나 「없는 메모다」. 없으면 빈 글 */
  function reason(page){
    var a=new DOMParser().parseFromString(page,'text/html').querySelector('.alert,.empty');
    if(a)all('b,.why,a,button',a).forEach(function(x){x.remove();});
    return a?a.textContent.trim():'';
  }
  /* 다시 옮기기, 다시 하기, 지우기 — 폼을 그 자리에서 보낸다. 묻는 창은 폼의 `onsubmit` 이 먼저 띄운다 */
  root.addEventListener('submit',function(e){
    var f=e.target,r=rowOf(f),does=(/\/(\w+)$/.exec(f.getAttribute('action'))||[])[1],del=does==='delete',rid=r&&r.dataset.rid;
    if(e.defaultPrevented||!r)return;
    e.preventDefault();
    try{sessionStorage.removeItem('esq:sy');sessionStorage.removeItem('esq:fk');}catch(_){}      /* 쪽을 안 떠난다 — 제출이 적은 되돌아올 자리를 걷는다 */
    if(f.__busy)return;
    f.__busy=1;
    var m=one('.th-mn',r);if(m)m.open=false;      /* 도는 묶음의 행에는 ⋯ 가 없다 */
    /* 「다시 하기」는 표가 없어 도는 것을 또 띄운다. 답을 잃었으면 지금 상태를 다시 받아, 아직 못 한 채일 때만 보낸다 */
    var url=f.getAttribute('action'),body=new URLSearchParams(new FormData(f)),rerun=does==='rerun';
    function still(){return !!one('form[action="'+url+'"]');}
    (rerun&&cutoff[url]?refresh():Promise.resolve(true)).then(function(ok){
      if(!ok)throw new Error('stale');
      if(rerun&&cutoff[url]){delete cutoff[url];if(!still())return null;}
      return fetch(url,{method:'POST',credentials:'same-origin',cache:'no-store',body:body}).catch(function(e){if(rerun)cutoff[url]=1;throw e;});
    }).then(function(x){
      if(!x)return;
      if(W.wdKeep&&W.wdKeep.pure.away(x.url))throw new Error(x.status);
      if(!x.ok||!x.redirected)return x.text().then(function(t){
        var why=reason(t);
        if(!why)throw new Error(x.status);
        say(why);return refresh();                  /* 딴 데서 바뀐 것이 까닭이다 — 못 누르는 단추를 두지 않는다 */
      });
      if(!del)return refresh();
      var rs=all('.th-it'),i=rs.indexOf(rowAt(rid)),near=!D.activeElement||D.activeElement===D.body||rs[i]&&rs[i].contains(D.activeElement);
      dead[rid]=1;
      if(picks.delete(rid))changed();
      if(rs[i])rs[i].remove();
      if(near&&!phone())focusRow(rs[i+1]||rs[i-1]);
      return refresh();
    }).catch(function(){
      return (rerun&&cutoff[url]?refresh():Promise.resolve()).then(function(ok){
        if(ok){delete cutoff[url];if(!still())return;}      /* 답만 잃었다 — 행이 이미 쓰는 중이다 */
        say(del?'지우지 못했다. '+(call(r)?'오간 말은':'녹음은')+' 그대로다':(rerun?'다시 하기':'다시 옮기기')+'를 보내지 못했다');
      });
    }).then(function(){f.__busy=0;});
  });

  /* 소리는 한 번에 하나이고, 접으면 멈춘다 */
  root.addEventListener('play',function(e){all('audio').forEach(function(a){if(a!==e.target)a.pause();});},true);
  root.addEventListener('toggle',function(e){var d=e.target;if(d.matches('.th-op')&&!d.open)all('audio',d).forEach(function(a){a.pause();});},true);

  /* ── 키보드 ── 행 옮기기·행 메뉴·필터는 키 층(web/keys.js)이 한다. 초점은 행이 아니라 그 행의 펼침 머리에 둔다 — Enter 가 펼치고 화면
     낭독기가 펼침을 읽는다 */
  root.addEventListener('focusin',function(e){
    var r=rowOf(e.target);
    if(r)last=r.dataset.rid;
    if(e.target===r){if(down)moving=r;else focusRow(r,true);}      /* 누르는 사이에 옮기면 글이 안 긁힌다 — 뗀 뒤에 옮긴다 */
  });
  function over(){
    var B=W._kb0;
    return B.layered?B.layered():!!D.querySelector('dialog[open],details.rowmenu[open],html.sw-open,.sheet.on');
  }
  W.addEventListener('keydown',function(e){
    var B=W._kb0,t=e.target,h=D.body.classList,r,rs,n;
    if(e.defaultPrevented||e.isComposing||e.ctrlKey||e.metaKey||e.altKey||!B||B.isEdit(t)||h.contains('hk-g')||h.contains('hinting')||over())return;
    if(t.closest&&t.closest('.niw'))return;      /* 새 이슈 창 안에서 누른 키는 그 창의 것이다 — Esc 는 창을 닫는다 */
    if(e.key==='Escape'){if((mode||picks.size||err)&&!busy&&B.takeEsc(e))stop();return;}
    /* 세션을 띄우는 단추는 누름마다 손을 떼야 한다 — Enter 를 누르고 있으면 자동 반복이 방금 바뀐 계정을 못 본 채 한 번 더 누른다 */
    if(e.repeat&&e.key==='Enter'&&t.closest('[data-do=go],[data-do=makeall],[data-do=issueall],[data-do=make],[data-do=issue],[data-do=tidy],[data-do=redo],[data-do=talk]')){e.preventDefault();return;}
    r=rowOf(t);
    if(e.key===' '&&r&&t.matches('.th-op>summary,.th-hit')){e.preventDefault();if(!e.repeat)toggle(r);return;}
    if(e.shiftKey&&r&&(e.key==='ArrowUp'||e.key==='ArrowDown')){
      e.preventDefault();
      rs=shown();n=rs[rs.indexOf(r)+(e.key==='ArrowDown'?1:-1)];
      put(r,true);put(n,true);anchor=(n||r).dataset.rid;changed();
      if(n)focusRow(n);
      return;
    }
    if(e.shiftKey||!D.documentElement.classList.contains('hkon')||!picks.size&&!CA)return;
    n=CA?B.ch(e)==='i'?all('[data-do=issue]').filter(function(x){return x.getClientRects().length;})[0]:null:B.ch(e)==='c'?one('[data-do=go]'):B.ch(e)==='i'?one('[data-do=makeall],[data-do=issueall]'):null;
    if(n&&!n.hidden){e.preventDefault();n.focus();}
  },true);

  /* ── 폰의 길게 누르기 ── 고르기를 시작한다. 펼친 행은 뺀다 — 거기서는 글을 긁는 손짓이다 */
  function whyNot(row){
    var k=row.dataset.kind;
    if(k==='issue')return '이슈는 고르지 않는다. 녹음은 「모두」에서 고른다';
    if(k==='run')return !one('.th-m.bad',row)?'정리하는 중이라 고를 수 없다':'정리하지 못한 것은 고를 수 없다'+(one('[data-do=rerun]',row)?'. 「다시 하기」를 누른다':'');
    if(k!=='unit')return '다 받은 뒤에 고를 수 있다';
    if(root.hasAttribute('data-broken'))return '이슈로 간 기록을 읽지 못해 지금은 고를 수 없다';
    if(one('[data-do=on]',row))return '「되돌리기」를 누르면 고를 수 있다';
    return row.classList.contains('gone')?'이미 이슈가 된 주제라 고를 수 없다':'묶는 중이라 고를 수 없다';
  }
  function grab(row,pid){
    grip={pid:pid,eat:true};
    if(row.dataset.pick!=='1'){say(whyNot(row));return true;}
    W.esqFeel.buzz();
    if(!root.classList.contains('pick'))mode=true;
    toggle(row);
    return true;
  }
  /* 뒤로의 칸은 손가락을 뗀 다음에 쌓는다 — 누르는 중은 사람의 누름으로 치는지가 브라우저마다 달라서, 안 치는 곳에서 쌓은 칸은 뒤로가 이 문서째
     건너뛴다. 뗌을 못 받은 채 남으면 뒤로가 영영 안 먹으니 빼앗긴 손짓과 가려진 문서도 뗀 것으로 친다 */
  function ungrip(){grip=null;setTimeout(function(){touched=true;hold();},0);}
  ['pointerup','pointercancel'].forEach(function(n){W.addEventListener(n,function(e){
    if(!grip||e.pointerId!==grip.pid)return;
    if(n==='pointerup'&&grip.eat){eat=true;clearTimeout(eating);eating=setTimeout(function(){eat=false;},K.eat);}
    ungrip();
  },true);});
  D.addEventListener('visibilitychange',function(){if(grip&&!visible()){clearTimeout(eating);eat=!!grip.eat;ungrip();}});      /* 돌아와 떼면 click 이 늦게 온다 — 다음 누름까지 먹는다 */
  W.addEventListener('pointerdown',function(e){
    eat=false;
    if(grip&&e.isPrimary)grip={pid:e.pointerId};      /* 앞 손가락의 뗌을 놓쳤다 — 이 누름을 뗄 때 쌓는다 */
  },true);
  /* 뗀 뒤의 click 은 기기에 따라 오기도 안 오기도 한다. 오면 방금 고른 행을 도로 풀거나 링크를 연다 */
  W.addEventListener('click',function(e){
    if(!eat||!e.detail)return;
    eat=false;e.preventDefault();e.stopImmediatePropagation();
  },true);
  if(W.esqSwipe)W.esqSwipe.detail('#th:not(.ca)','.th-it:not(:has(>.th-op[open]))',{tap:'hold',lift:grab});

  /* ── 필터 칸 ── 치는 대로 서버가 거른다. 폰에서는 접혀 있고 하단 「검색」·＋ 「필터 칸」·`f` 가 편다(web/issuefind.js 와 같은 손잡이) */
  box=one('[data-wd-filter]');
  if(box&&W.wdFilter){
    var line=box.closest('[data-wf-fold]'),fold=function(open){all('.th-tools [data-wf-fold]').forEach(function(e){e.setAttribute('data-wf-fold',open?'open':'closed');});};      /* 줄은 폼과 그 안의 칸 두 겹이다 — 하나만 펴면 바깥이 감춘 채다(이슈 #20838) */
    W.wdFilter.mount(box,{
      apply:function(q){return {n:+root.dataset.total||0,more:(root.dataset.q||'')!==q};},
      server:function(q){return refresh({q:q});},
      url:function(q){
        var u=W.wdFilter.withQ(location.pathname+location.search,q);
        return q===(root.dataset.q||'')?u:u.replace(/([?&])(page|at)=[^&]*(?=&|$)/g,'$1').replace(/\?&+/,'?').replace(/&{2,}/g,'&').replace(/[?&]$/,'');
      },
      zero:function(){return null;},
      /* Enter — 걸린 첫 행으로. 없으면 셸이 통합 검색을 연다 */
      top:function(q){
        return box._wdFilter.flush().then(function(){
          var r=one('.th-it');
          if(box._wdFilter.q()!==q)return false;
          if(!r)return null;
          if(phone())box.blur();else focusRow(r);
          return false;
        });
      }
    });
    if(box.value.trim())fold(true);
    W._wfUnfold=function(t){if(t===box)fold(true);};
    W._wfFold=function(t){if(t===box&&!box.value.trim())fold(false);};
    line.addEventListener('click',function(e){
      if(!e.target.closest('[data-wd-fclear],[data-wf-fclose]')||box.value.trim()||!phone())return;
      box.blur();fold(false);
    });
  }

  /* ── `#<rid>` 착지 ── 뒤로 와 선 문서는 보던 자리를 그대로 둔다 */
  function land(first){
    var id=location.hash.slice(1),r=rowAt(id),nav=null;
    if(!/^[0-9a-f]{32}$/.test(id)||!listed())return;
    if(!r){
      /* 다른 쪽에 있거나 필터에 가렸다. 이미 그 주소로 왔는데 없으면 지운 것이다 — 조용히 목록 */
      if(new URLSearchParams(location.search).get('at')!==id)location.replace(BASE+'/thoughts?at='+id+'#'+id);
      return;
    }
    try{nav=performance.getEntriesByType('navigation')[0];}catch(_){}
    if(first&&nav&&nav.type!=='navigate')return;
    one('.th-op',r).open=true;
    r.scrollIntoView({block:'center'});
    if(!phone())focusRow(r,true);
  }
  W.addEventListener('hashchange',function(){land(false);});

  /* 셸 번들(`wdKeep`)은 본문 뒤에 실린다 — 남긴 것을 되살리는 일은 문서를 다 읽은 뒤다 */
  function boot(){
    var S=W.wdKeep;
    if(S){
      if(!picks.size)load(S.get(NAME));
      S.own(root,true);
      S.on(NAME,function(k){if(!busy){load(k);if(!picks.size)mode=false;paint();}});      /* 다른 창에서 고르거나 정리했다 */
    }
    if(LIST&&one('[data-th-soon]'))soon=W.wdPick.strip(one('[data-th-soon]'),{token:one('input[name=token]').value,say:say,post:post,
      /* 셸의 겹침 판정(`over`)은 폰에서 덮은 것이 없어도 참이라 못 쓴다 */
      hidden:function(){return making()||!!D.querySelector('dialog[open],details.rowmenu[open],html.sw-open,.sheet.on');},changed:function(st){if(st!=='count')refresh();}});
    whoIs(null);unmake();paint();land(true);wake();
  }
  matchMedia(W.esqSwipe?W.esqSwipe.PHONE:'(pointer:coarse)').addEventListener('change',paint);
  if(D.readyState==='loading')D.addEventListener('DOMContentLoaded',boot);else boot();
})();
