/* 통화를 쥐는 맨 위 문서(이슈 #20871) — `window.wdCall` 과 그것을 찾는 `window.WDCallTop()`. 마이크와 소리는 web/callaudio.js 가 한다.
   폰은 화면을 옮기면 칸(iframe) 문서가 갈리므로 껍데기의 맨 위 문서가 쥔다. 칸 문서도 이 파일을 싣지만, 같은 출처의 바깥 문서에 `wdCall` 이 있으면
   제 것을 만들지 않는다(마이크가 둘 열린다). 칸은 늘 `WDCallTop()` 으로 부른다 — 바깥이 없는 문서에서는 제 것이 나온다.

     can()                      이 기기에서 걸 수 있나(보안 주소, WebCodecs, 마이크)
     start(iid, label, take, o) 건다. `o.miss` 가 `text` 면 잇달아 못 들어도 소리를 안 낸다(설정 `call.miss`). `take` 는 다른 기기의 통화를 이리로 옮긴다. `s` 가 `paused` 일 때 같은 번호로 부르면 「이어 하기」다. 사람의 누름 안에서 부른다
     act(name, fields)          `stop`(대답 멈춤) · `drop {line}`(맡기기 취소) · `send`(지금 보내기 — 말을 여기서 끝낸다) → 약속 {ok, why}
     mute(참거짓) · end() · level()   level 은 지금 마이크 소리 0~1(소리 막대)
     state() → {on, s, muted, iid, label, t0, n_hand, err, why, other, voice, voice_at, words, miss, miss_at, nosay_at, lines:[{line, who:"me|call", text, done, kind, hand, due, why, mid, upto, at, said}]}
     on(fn) / off(fn)           바뀔 때마다 fn(state()). 칸 문서는 떠날 때 `off` 한다

   `s` 는 off dial listen think speak relink paused. 끝난 뒤에도 `lines`·`err` 는 다음에 걸 때까지 남는다.
   들었는지: `voice` 는 서버가 지금 사람 소리로 듣나, `voice_at` 은 그렇게 친 때, `words` 는 지금 하는 말의 글이 나왔나다. `miss` 는 글 없이 끝난 말이 잇달아 몇 번째인가,
   `miss_at` 은 「못 들었다」를 말할 때(이 기기의 ms, 말하지 않을 것이면 0), `nosay_at` 은 말 없이 「지금 보내기」를 누른 답이 온 때다.
   `err`: mic(마이크가 막혔다) · lost(망이 끊겼거나 관제소가 다시 켜졌다) · busy(다른 기기에서 통화 중 — `other` 가 {device, iid, secs}) · other(다른 기기로 옮겨 갔다) ·
   engine(엔진을 못 쓴다). `why` 는 서버가 준 사람이 읽을 한 줄이다. `due` 는 맡기는 때(이 기기의 ms), `upto` 는 끊긴 대답에서 들은 글자 수(안 끊겼으면 null).
   `at` 은 그 줄을 처음 본 때(이 기기의 ms), `said` 는 지금 소리 내는 문장까지의 글자 수다(아직 안 읽은 뒷말을 가른다).

   올리기는 0.2초 조각을 하나씩 POST 한다 — 도메인 길이 웹소켓도 끝없는 올리기도 못 지난다. 내려받기는 긴 응답 하나이고, 끊기면 마지막 번호 뒤부터 다시 잇는다.
   화면을 떠날 때(`pagehide`) 끝내기를 보내지 않는다. 새로 고침도 이 길이라, 30초 안에 돌아오면 `sessionStorage` 에 적어 둔 것으로 잇는다. 적는 때가 떠나는 때뿐이라
   통화 중에 연 새 창(저장소가 베껴진다)은 그 통화를 가로채지 않는다. 오간 말의 글은 적지 않고, 돌아오면 서버가 쥔 줄을 처음부터 다시 받아 채운다. */
(function(){
  function outer(){
    var w=window,got=null;
    while(w.parent&&w.parent!==w){
      w=w.parent;
      try{if(w.wdCall)got=w.wdCall;}catch(x){/* 출처가 다른 문서다 */}
    }
    return got;
  }
  window.WDCallTop=function(){return outer()||window.wdCall||null;};
  if(window.wdCall||outer())return;

  var A=window.WDCallAudio,BACK=[300,1000,2000,4000],KEEP=30000,PAUSE=120000,SILENT=22000,JAM=5000,FLY=4,BEAT=10000;
  var PUSH=6000,REST=60000;      /* 「지금 보내기」 뒤 서버의 말을 기다리는 만큼 · 못 들었다를 두 번 말한 뒤 쉬는 만큼 */
  var GONE='관제소가 다시 켜졌거나 통화가 이미 끝났다.';      /* 410 — 관제소가 모르는 통화다. 다시 잇다 진 것이 아니다 */
  var C=null,last={err:'',why:'',other:null,lines:[]},fns=[],gone=Promise.resolve(),ghost='';      /* `gone` 은 마지막에 보낸 끝내기, `ghost` 는 망이 끊겨 끝내기를 못 보낸 통화 */

  function base(){return window.WD_BASE||'';}
  function key(){return 'wd:call'+base();}
  function token(){var e=document.querySelector('[data-token]');return (e&&e.getAttribute('data-token'))||'';}
  function phone(){var u=navigator.userAgentData;return u&&typeof u.mobile==='boolean'?u.mobile:/Android|iPhone|Mobile/.test(navigator.userAgent||'');}
  function put(path,body,ms,type){
    var ctl=new AbortController(),t=setTimeout(function(){ctl.abort();},ms),h={'X-Watchdog-Token':token()};
    if(type)h['Content-Type']=type;
    function done(){clearTimeout(t);}
    /* keepalive — 화면을 떠나는 순간에 나가던 끝내기가 끊기지 않는다. 소리 조각에는 안 쓴다: 브라우저가 한 페이지에 64KB 만 주고 안 읽은 답도 거기 들어,
       HTTP/2 인 도메인 길에서 110번째 조각부터 모두 거절됐다(이슈 #20871) */
    var p=fetch(base()+path,{method:'POST',headers:h,credentials:'same-origin',cache:'no-store',keepalive:path.indexOf('/call/up/')!==0,signal:ctl.signal,body:body});
    p.then(done,done);
    return p;
  }
  function json(r){return r.json().then(function(d){return d||{};},function(){return {};});}

  /* ── 보이는 것 ── */
  function state(){
    var c=C,v=c||last;
    return {
      on:!!c,s:c?face(c):'off',muted:!!(c&&c.muted),by:c&&c.paused?c.by:'',iid:v.iid==null?null:v.iid,label:v.label||'',t0:v.t0||0,n_hand:v.n_hand||0,
      err:c?'':v.err,why:c?'':v.why,other:c?null:v.other,
      voice:!!(c&&c.voice),voice_at:c&&c.voice||0,words:!!(c&&c.open),miss:c?c.deaf:0,miss_at:c?c.deafsay:0,nosay_at:c?c.nosay:0,
      lines:v.lines.map(function(l){return {line:l.line,who:l.who,text:l.text,done:l.done,kind:l.kind,hand:l.hand,due:l.due,why:l.why,mid:l.mid,upto:l.upto,at:l.at,said:said(c,l)};})
    };
  }
  function face(c){
    if(c.paused)return 'paused';
    if(!c.cid)return 'dial';
    if(c.broke||c.stuck&&Date.now()-c.stuck>JAM)return 'relink';
    if(c.sound&&c.sound.busy())return 'speak';             /* 서버가 다 보냈어도 소리가 나는 동안은 말하는 중이다 */
    return c.push&&c.s==='listen'?'think':c.s;             /* 「지금 보내기」를 눌렀다 — 서버의 답을 기다리지 않는다 */
  }
  function tell(){
    fns.slice().forEach(function(f){try{f(state());}catch(x){/* 떠난 칸의 듣개다 */}});
  }
  /* 소리를 낸 글자 수 — 다 튼 문장에 지금 트는 문장을 더한다. 끝난 통화의 줄은 더 읽을 것이 없으니 그대로다 */
  function said(c,l){
    var at=0,k,on;
    if(l.who!=='call')return l.text.length;
    if(l.upto!==null)return l.upto;
    if(!c)return heard(l);
    on=c.sound&&c.sound.busy()&&c.sound.line()===l.line;
    at=heard(l);
    k=l.parts.filter(function(p){return p.heard;}).length;
    if(on&&k<l.parts.length)at+=l.parts[k].text.length;
    return Math.min(at,l.text.length);
  }
  function heard(l){                                       /* 문장 사이의 빈칸까지 — `text` 와 같은 셈이다 */
    var at=0,k;
    for(k=0;k<l.parts.length&&l.parts[k].heard;k++)at+=l.parts[k].text.length+(k<l.parts.length-1?1:0);
    return at;
  }
  function find(c,n){for(var i=c.lines.length;i--;)if(c.lines[i].line===n)return c.lines[i];return null;}
  function line(c,n,who){
    var l=find(c,n);
    if(!l){l={line:n,who:who,text:'',done:false,kind:'',hand:'',due:0,why:'',mid:null,upto:null,at:c.ats[n]||Date.now(),parts:[]};c.lines.push(l);}
    return l;
  }

  /* ── 올리기: 조각은 차례로, 동시에 넷까지. 못 보낸 것은 30초까지 쥔다 ── */
  function piece(c,data){
    if(C!==c||!c.cid||c.paused)return;                   /* 음소거는 마이크가 막는다 — 누르기 앞의 마지막 조각은 나간다 */
    c.q.push({seq:c.seq++,data:data,at:Date.now()});
    pump(c);
  }
  function pump(c){
    var now=Date.now();
    while(c.q.length&&now-c.q[0].at>KEEP)c.q.shift();
    /* 한 번 막히면 하나씩만 두드린다 — 넷이 함께 막혔다 함께 되살아나면 차례가 섞인다 */
    while(C===c&&c.q.length&&!c.rest&&c.fly<(c.miss?1:FLY))send(c,c.q.shift());
  }
  function send(c,p){
    c.fly++;
    put('/call/up/'+c.cid+'/'+p.seq,p.data,5000,'application/octet-stream').then(function(r){
      r.text().catch(function(){});      /* 답을 안 읽으면 연결이 그 스트림을 쥔 채 남는다 */
      c.fly--;
      if(C!==c)return;
      if(r.status===410){finish(c,'lost',GONE);return;}
      if(r.status>=500){again();return;}
      c.miss=0;c.sent=Date.now();
      if(c.stuck){c.stuck=0;tell();}
      pump(c);
    },function(){c.fly--;if(C===c)again();});
    function again(){
      var i=0;
      while(i<c.q.length&&c.q[i].seq<p.seq)i++;
      c.q.splice(i,0,p);
      /* 조각이 거푸 막히면 긴 응답도 죽은 것이다 — 조용히 죽은 연결은 스스로 알려 주지 않는다 */
      if(++c.miss===2&&c.ctl&&Date.now()-c.seen>3000)c.ctl.abort();
      /* 내려받기는 멀쩡한데 올리기만 막힐 수 있다 — 말이 안 닿는데 「듣는 중」이라 두지 않는다 */
      if(!c.stuck)c.stuck=Date.now();
      if(Date.now()-c.stuck>KEEP){finish(c,'lost','내 말이 관제소에 닿지 않는다.');return;}
      if(Date.now()-c.stuck>JAM)tell();
      if(c.rest)return;
      c.rest=setTimeout(function(){c.rest=0;if(C===c)pump(c);},500);
    }
  }

  /* ── 알리기: 하나씩 차례로. 망이 끊긴 동안의 것은 이어진 뒤에 나간다 ──
     다 틀었다는 소식과 산 표시는 줄이 따로다 — 그것이 멎거나 밀려도 취소와 멈춤은 바로 나간다. */
  function act(c,name,fields){
    return new Promise(function(ok){
      var b={name:name},q=name==='heard'||name==='beat'?c.tells:c.acts,k;
      for(k in fields||{})b[k]=fields[k];
      q.push({b:b,at:Date.now(),ok:ok});
      if(q.length===1)acts(c,q);
    });
  }
  function quiet(c){                                       /* 지금의 음소거 값. `paused` 면 소리가 서 있어 대답을 못 듣는다 */
    var b={name:c.muted||c.paused?'mute':'unmute'};
    if(c.paused)b.paused=true;
    return b;
  }
  /* 산 표시 — 조각이 안 올라가는 동안(음소거, 가려진 화면)에도 관제소가 이 화면이 사라진 것이 아님을 안다 */
  function beat(c){
    c.pulse=setTimeout(function(){
      if(C!==c)return;
      if(c.cid&&!c.tells.length&&Date.now()-c.sent>=BEAT)act(c,'beat');
      beat(c);
    },BEAT);
  }
  function acts(c,q){
    var a=q[0];
    if(!a)return;
    function next(d){if(q[0]===a)q.shift();a.ok(d);if(C===c)acts(c,q);else quit(c);}
    if(C!==c){quit(c);return;}
    if(!c.cid){next({ok:false,why:''});return;}
    /* 줄은 벌써 「듣는 중」으로 돌아왔다 — 늦게 닿은 보내기는 다음 말의 가운데를 끊는다 */
    if(a.b.name==='send'&&Date.now()-a.at>PUSH){next({ok:false,why:''});return;}
    /* 멈춤은 그때 들리던 대답의 것이다 — 늦게 닿으면 엉뚱한 대답을 끊는다 */
    if(a.b.name==='stop'&&Date.now()-a.at>3000){next({ok:false,why:''});return;}
    put('/call/act/'+c.cid,JSON.stringify(a.b.name==='beat'?quiet(c):a.b),8000,'application/json').then(function(r){
      if(C===c&&r.status===410){finish(c,'lost',GONE);return;}
      if(r.status>=500)throw new Error('server');
      c.sent=Date.now();
      return json(r).then(function(d){next({ok:!!d.ok,why:d.why||''});});
    }).catch(function(){if(C===c)setTimeout(function(){acts(c,q);},500);else quit(c);});
  }
  function quit(c){c.acts.splice(0).concat(c.tells.splice(0)).forEach(function(a){a.ok({ok:false,why:''});});}

  /* ── 내려받기와 다시 잇기 ── */
  function link(c){
    var ctl=new AbortController(),dec=new TextDecoder(),rest='';
    if(C!==c)return;
    c.ctl=ctl;c.born=Date.now();watch(c,ctl,8000);
    fetch(base()+'/call/down/'+c.cid+'?after='+c.n,{headers:{'X-Watchdog-Token':token()},credentials:'same-origin',cache:'no-store',signal:ctl.signal}).then(function(r){
      if(C!==c||c.ctl!==ctl)return;
      if(r.status===410||r.status===403){finish(c,'lost',r.status===410?GONE:'');return;}
      if(r.status===404){finish(c,'engine','');return;}
      if(!r.ok||!r.body)throw new Error('down');
      c.broke=false;c.seen=Date.now();watch(c,ctl,SILENT);tell();
      if(c.said){c.said=false;beep(c,'link');}
      var rd=r.body.getReader();
      return (function next(){
        return rd.read().then(function(v){
          if(v.done||C!==c||c.ctl!==ctl)return;
          /* 줄이 하나라도 와야 이어진 것이다. 머리나 첫 줄만 주고 끊는 길에서 0.3초마다 영영 두드리지 않는다 */
          c.seen=Date.now();if(c.seen-c.born>3000)c.tries=0;
          c.since=0;clearTimeout(c.dead);watch(c,ctl,SILENT);
          rest+=dec.decode(v.value,{stream:true});
          var l=rest.split('\n');rest=l.pop();
          for(var i=0;i<l.length&&C===c;i++){
            var d=null;
            try{d=JSON.parse(l[i]);}catch(x){}
            if(d)hear(c,d);
          }
          return next();
        });
      })();
    }).then(function(){cut(c,ctl);},function(){cut(c,ctl);});
  }
  function watch(c,ctl,ms){clearTimeout(c.dog);c.dog=setTimeout(function(){ctl.abort();if(C===c)cut(c,ctl);},ms);}
  function cut(c,ctl){
    if(C!==c||c.ctl!==ctl)return;
    c.ctl=null;clearTimeout(c.dog);
    var now=Date.now();
    if(!c.since){c.since=now;grave(c);}
    c.broke=true;
    if(c.tries===1&&!c.said){c.said=true;beep(c,'lost');}     /* 첫 다시 잇기도 안 됐다 — 0.3초에 붙은 것은 소리 내지 않는다 */
    c.again=setTimeout(function(){c.again=0;link(c);},BACK[Math.min(c.tries++,BACK.length-1)]);
    tell();
  }
  function grave(c){clearTimeout(c.dead);c.dead=setTimeout(function(){finish(c,'lost','');},Math.max(0,c.since+KEEP-Date.now()));}
  function hurry(c){                                       /* 망이 돌아왔다 — 남은 간격을 기다리지 않는다 */
    if(!c.cid)return;
    if(c.again){clearTimeout(c.again);c.again=0;link(c);}
    if(c.rest){clearTimeout(c.rest);c.rest=0;pump(c);}
  }

  /* ── 내려온 줄 하나 ── */
  var ENDS={net:'lost',restart:'lost',moved:'other',engine:'engine'};
  function hear(c,d){
    var l,h,old=false;
    if(typeof d.n==='number'){
      if(d.n<=c.n)return;
      c.n=d.n;old=d.n<=c.was;                              /* 새로 고치기 전에 이미 겪은 줄 — 글만 채우고 소리는 다시 내지 않는다 */
    }
    if(d.t==='state'){
      c.s=d.s;
      if(!old)c.live=true;
      if(d.s!=='listen'){c.push=0;c.open=0;}
    }
    else if(d.t==='hear'){
      l=line(c,d.line,'me');l.text=d.text||'';l.done=!!d.done;
      if(l.text&&!l.done)c.open=l.line;else if(c.open===l.line)c.open=0;
      if(l.text&&!old)c.deaf=c.deafsay=0;
    }
    else if(d.t==='voice'||d.t==='miss'||d.t==='nosay'){
      /* 옛 줄이다 — 옮겨 받은 화면에는 앞 기기의 것이 첫 `state` 앞에 몰려온다. 지금 들리는 것도 방금 못 들은 것도 아니다 */
      if(old||!c.live)return;
      if(d.t==='voice')c.voice=d.on?c.voice||Date.now():0;
      else if(d.t==='nosay'){c.push=0;c.deafsay=0;c.nosay=Date.now();}
      else deaf(c);
    }
    else if(d.t==='say'){
      l=line(c,d.line,'call');l.kind=d.kind||l.kind;
      if(l.upto!==null)return;                             /* 멈춘 대답의 뒷말이 늦게 왔다 */
      l.parts.push({i:d.i,text:d.text||'',heard:d.n<=c.played});
      l.text=l.parts.map(function(p){return p.text;}).join(' ');l.done=!!d.last;
      if(d.n>c.played)c.sound.add(d.line,d.i,d.n,d.snd);
    }
    else if(d.t==='unduck'){if(!old){c.barge.calm();c.sound.unduck();}return;}
    else if(d.t==='hush')hush(c,d.line,d.heard);
    else if(d.t==='hand'){
      l=find(c,d.line);
      if(l){l.hand=d.s;l.due=d.s==='hold'?Date.now()+(d.due_ms||0):0;l.why=d.why||'';if(d.mid!=null)l.mid=d.mid;}
    }
    else if(d.t==='count')c.n_hand=d.n_hand||0;
    else if(d.t==='tone'){if(!old)beep(c,d.k);return;}
    else if(d.t==='end'){finish(c,ENDS[d.why]||'',d.text||'');return;}
    else return;
    tell();
  }
  /* 글 없이 끝난 말 — 저절로 안 것이라 소리는 잇달아 두 번째에만 낸다. 그 뒤로는 글이 한 번 나오거나 REST 가 지날 때까지 말하지 않는다(소음마다 되묻는 통화가 된다) */
  function deaf(c){
    var now=Date.now();
    if(face(c)!=='listen')return;                          /* 생각하거나 대답하는 동안의 소음이다 */
    c.voice=0;c.open=0;
    if(c.deaf>1){if(now-c.deaf2<REST)return;c.deaf=0;}
    c.deafsay=now;
    if(++c.deaf<2)return;
    c.deaf2=now;
    if(c.still)return;
    beep(c,'miss');
    try{navigator.vibrate([10,60,10]);}catch(x){}
  }
  /* 지금 보내기 — 줄은 누른 자리에서 바뀌고, 싸던 소리까지 내보낸 뒤 그 번호를 알린다. 방은 그 번호까지 받고 말을 끝낸다 */
  function push(c){
    var at=c.push=Date.now();
    function back(){if(C===c&&c.push===at){c.push=0;tell();}}
    c.voice=c.open=c.deaf=c.deafsay=c.nosay=0;
    c.barge.calm();                                        /* 이어지는 둘레 소음이 곧 올 대답을 줄이지 않게 */
    clearTimeout(c.wait);c.wait=setTimeout(back,PUSH);
    tell();
    return (c.mic?c.mic.flush():Promise.resolve()).then(function(){return act(c,'send',{seq:c.seq-1});}).then(function(d){
      if(!d.ok)back();
      return d;
    });
  }
  function hush(c,n,far){
    var l=find(c,n),was=c.sound.hush(n),at=0,k,p;
    if(!l||l.upto!==null)return;
    for(k=0;k<l.parts.length;k++){
      p=l.parts[k];
      if(p.heard)at+=p.text.length+(k<l.parts.length-1?1:0);
      else{if(was&&was.i===p.i)at+=Math.round(p.text.length*was.part);break;}
    }
    if(!was&&far!=null)at=far;                             /* 여기서 튼 적 없는 대답(다른 기기에서 옮겨 왔다) — 들은 데는 서버가 안다 */
    /* 새로 고치기 전에 끊긴 대답 — 어느 문장의 어디였는지는 그때만 알았다 */
    l.done=true;l.upto=Math.min(c.cuts[n]!=null?c.cuts[n]:at,l.text.length);
  }
  function beep(c,k){
    var now=Date.now();
    /* 이어짐은 이 화면도 서버도 안다 — 둘이 잇달아 울리지 않게 */
    if(c.beeps[k]&&now-c.beeps[k]<2000)return;
    c.beeps[k]=now;
    try{A.tone(c.ctx,k);}catch(x){}
  }

  /* ── 마이크 ── */
  function open(c){
    return A.mic(c.ctx,{
      piece:function(u){piece(c,u);},
      level:function(db,dt){
        if(C!==c)return;
        c.db=db;
        var r=c.barge.feed(db,dt,c.sound.busy());
        if(r==='duck')c.sound.duck();else if(r==='back')c.sound.unduck();
      },
      /* 이어폰을 뽑는 때처럼 장치가 바뀌면 한 번 다시 열어 본다 */
      lost:function(){if(C===c&&!c.paused){c.mic=null;open(c).catch(function(){finish(c,'mic','');});}}
    }).then(function(m){
      if(C!==c||c.paused){m.close();return;}
      if(c.mic)c.mic.close();
      c.mic=m;
      if(c.muted)m.mute(true);
    });
  }
  function make(iid,label){
    var c={iid:iid,label:label||'',cid:'',s:'dial',t0:Date.now(),muted:false,paused:false,broke:false,stuck:0,by:'',n:0,was:0,played:0,seq:1,n_hand:0,lines:[],q:[],acts:[],tells:[],sent:Date.now(),born:0,pulse:0,
      fly:0,miss:0,rest:0,tries:0,since:0,seen:0,said:false,beeps:{},voice:0,open:0,push:0,wait:0,deaf:0,deafsay:0,deaf2:0,nosay:0,live:false,still:false,cuts:{},ats:{},db:-99,barge:A.barge(),mic:null,lock:null,ctx:A.context()};
    c.sound=A.player(c.ctx,{
      heard:function(it){
        var l=find(c,it.line);
        c.played=Math.max(c.played,it.n);
        if(l)l.parts.forEach(function(p){if(p.i===it.i)p.heard=true;});
        if(C===c)tell();
        if(C===c&&!it.none)act(c,'heard',{line:it.line,i:it.i});      /* 빈 소리는 서버가 스스로 넘긴다. 옮겨 받은 화면에는 옛 문장이 모두 빈 소리로 온다 */
      },
      busy:function(){if(C===c)tell();}
    });
    /* 전화가 걸려 와 소리가 멎는 때 — 끝나면 스스로 잇는다 */
    beat(c);
    here(c);
    c.ctx.onstatechange=function(){if(C===c&&!c.paused&&c.cid&&!hidden()&&c.ctx.state!=='running'&&c.ctx.state!=='closed')c.ctx.resume().catch(function(){});};
    return c;
  }
  /* 통화가 서 있는 동안 글 쓰는 중으로 알린다(이슈 #20877) — 새 버전을 저절로 까는 일이 통화를 끊지 않게. 20초 간격은 `wdTyping` 도 지킨다 */
  function here(c){
    if(window.wdTyping)window.wdTyping();
    c.typing=setTimeout(function(){if(C===c)here(c);},20000);
  }
  function awake(c){
    if(!navigator.wakeLock||hidden())return;
    navigator.wakeLock.request('screen').then(function(k){if(C===c){if(c.lock)c.lock.release().catch(function(){});c.lock=k;}else k.release().catch(function(){});},function(){});
  }
  function hidden(){return document.visibilityState==='hidden';}

  /* ── 걸기, 끝내기 ── */
  function start(iid,label,take,o){
    var c,other;
    if(C){
      if(String(C.iid)===String(iid)){if(C.paused)again(C);return Promise.resolve(true);}
      end();
    }
    if(!A||!A.can()){last={iid:iid,label:label||'',err:'mic',why:'',other:null,lines:[]};tell();return Promise.resolve(false);}
    other=take&&last.err==='busy'&&last.other&&String(last.other.iid)===String(iid)?last.other:null;      /* 같은 이슈의 통화만 이어진다 */
    if(ghost){bye(ghost);ghost='';}                        /* 관제소는 아직 그 통화를 쥐고 있을 수 있다 — 안 끝내면 제 옛 통화에 「통화 중」을 받는다 */
    c=C=make(iid,label);c.still=!!o&&o.miss==='text';
    c.ctx.resume().catch(function(){});                    /* 누름 안에서 불러야 소리가 난다 */
    tell();
    return open(c).then(function(){
      if(C!==c)return false;
      awake(c);
      return gone;                                         /* 이 기기의 앞 통화가 끝나야 제 통화에 「통화 중」을 안 받는다 */
    }).then(function(){
      if(C!==c)return false;
      return put('/call/start',JSON.stringify({iid:iid,device:phone()?'폰':'데스크톱',take:!!take,mic:c.mic&&c.mic.info?c.mic.info():undefined}),30000,'application/json').then(function(r){
        return json(r).then(function(d){
          if(C!==c){if(d.call)bye(d.call);return false;}
          if(d.call){
            c.cid=d.call;c.t0=Date.now()-(other&&other.secs?other.secs*1000:0);
            link(c);
            if(c.muted)act(c,'mute');                      /* 거는 중에 누른 음소거 */
            if(hidden()&&phone())pause(c,'hidden');
            tell();return true;
          }
          finish(c,d.error==='busy'?'busy':r.status===403?'lost':'engine',d.why||'',d.other);
          return false;
        });
      },function(){if(C===c)finish(c,'lost','');return false;});
    },function(){if(C===c)finish(c,'mic','');return false;});
  }
  function bye(cid){gone=put('/call/act/'+cid,JSON.stringify({name:'end'}),8000,'application/json').then(json).then(function(){},function(){});}
  function shut(c,late){
    C=null;
    [c.dog,c.dead,c.again,c.rest,c.nap,c.pulse,c.wait,c.typing].forEach(function(t){clearTimeout(t);});
    if(c.ctl)c.ctl.abort();
    if(c.mic)c.mic.close();
    c.sound.close();c.ctx.onstatechange=null;
    if(c.lock)c.lock.release().catch(function(){});
    quit(c);
    setTimeout(function(){c.ctx.close().catch(function(){});},late);
  }
  function finish(c,err,why,other){
    if(C!==c)return;
    if(err==='lost'&&c.cid){beep(c,'lost');ghost=c.cid;}
    if(err==='mic'&&c.cid)bye(c.cid);                      /* 마이크를 못 연 화면이 통화를 붙들지 않는다 */
    c.lines.forEach(function(l){l.done=true;});
    last={iid:c.iid,label:c.label,t0:c.t0,n_hand:c.n_hand,err:err,why:why||'',other:other||null,lines:c.lines};
    shut(c,err==='lost'?700:0);
    tell();
  }
  function end(){
    var c=C;
    if(!c)return;
    if(c.cid)bye(c.cid);
    finish(c,'','');
  }
  function mute(b){
    var c=C;
    b=!!b;
    if(!c||c.muted===b)return;
    c.muted=b;c.db=-99;c.voice=0;
    if(c.mic)c.mic.mute(b);
    c.barge.calm();c.sound.unduck();                       /* 줄여 둔 대답을 되돌릴 마이크 소리가 더 안 온다 */
    beep(c,b?'mute':'unmute');
    if(c.cid)act(c,b?'mute':'unmute',c.paused?{paused:true}:null);
    tell();
  }

  /* ── 화면이 가려진 폰 ── 뒤로 간 브라우저의 마이크는 언제 멎을지 모른다. 멎은 채 「듣는 중」이라 하지 않고 서 두고, 사람이 돌아와 누르면 잇는다.
     긴 응답은 열어 둔다 — 관제소는 30초 동안 아무것도 안 닿은 통화를 끝낸다. */
  function pause(c,by){                                    /* by: hidden 화면이 가려졌다 · sound 누름 없이는 소리를 못 연다 */
    if(c.paused||!c.cid)return;
    c.paused=true;c.by=by;c.napped=Date.now();
    if(c.mic){c.mic.close();c.mic=null;}
    c.ctx.suspend().catch(function(){});
    act(c,'mute',{paused:true});
    c.nap=setTimeout(function(){if(C===c&&c.paused)end();},PAUSE);
    tell();
  }
  function again(c){
    c.paused=false;clearTimeout(c.nap);
    c.ctx.resume().catch(function(){});
    tell();
    open(c).then(function(){if(C===c)act(c,quiet(c).name);awake(c);},function(){finish(c,'mic','');});
  }
  document.addEventListener('visibilitychange',function(){
    var c=C;
    if(!c)return;
    if(hidden()){if(phone())pause(c,'hidden');return;}
    if(c.paused&&Date.now()-c.napped>PAUSE){end();return;}
    if(!c.paused){awake(c);if(c.ctx.state!=='running')c.ctx.resume().catch(function(){});}
    if(c.ctl&&Date.now()-c.seen>SILENT)c.ctl.abort();     /* 잠든 사이 조용히 죽은 연결 */
    else hurry(c);
  });
  window.addEventListener('online',function(){if(C)hurry(C);});

  /* ── 떠나고 돌아오기 ── */
  function cuts(c){var o={};c.lines.forEach(function(l){if(l.upto!==null)o[l.line]=l.upto;});return o;}
  function ats(c){var o={};c.lines.forEach(function(l){o[l.line]=l.at;});return o;}
  window.addEventListener('pagehide',function(){
    var c=C;
    if(!c)return;
    if(c.cid)try{
      sessionStorage.setItem(key(),JSON.stringify({cid:c.cid,iid:c.iid,label:c.label,t0:c.t0,muted:c.muted,seq:c.seq,n:c.n,played:c.played,still:c.still,deaf:c.deaf,deaf2:c.deaf2,cuts:cuts(c),ats:ats(c),left:Date.now()}));
    }catch(x){}
    last={iid:c.iid,label:c.label,err:'',why:'',other:null,lines:[]};
    shut(c,0);
  });
  window.addEventListener('pageshow',function(e){if(e.persisted)back();});
  function back(){
    var k=null,c;
    if(C)return;
    try{k=JSON.parse(sessionStorage.getItem(key())||'null');sessionStorage.removeItem(key());}catch(x){}
    if(!k||!k.cid||!A||!A.can()||Date.now()-k.left>KEEP)return;
    c=C=make(k.iid,k.label);
    c.cid=k.cid;c.t0=k.t0;c.muted=!!k.muted;c.seq=k.seq;c.was=k.n;c.played=k.played;c.cuts=k.cuts||{};c.ats=k.ats||{};c.s='listen';
    c.still=!!k.still;c.deaf=k.deaf||0;c.deaf2=k.deaf2||0;c.live=true;
    c.broke=true;c.since=k.left;grave(c);
    c.ctx.resume().catch(function(){});
    link(c);tell();
    open(c).then(function(){
      if(C!==c)return;
      awake(c);
      /* 누름 없이 연 문서라 브라우저가 소리를 막을 수 있다 — 대답이 안 들리는 통화로 두지 않고 「이어 하기」를 세운다 */
      setTimeout(function(){if(C===c&&c.ctx.state!=='running')pause(c,'sound');},800);
    },function(){finish(c,'mic','');});
  }

  window.wdCall={
    can:function(){return !!A&&A.can();},
    start:start,end:end,mute:mute,state:state,
    act:function(name,fields){
      var c=C,n;
      if(!c||!c.cid)return Promise.resolve({ok:false,why:''});
      if(name==='end'){end();return Promise.resolve({ok:true,why:''});}
      if(name==='mute'||name==='unmute'){mute(name==='mute');return Promise.resolve({ok:true,why:''});}
      if(name==='send')return face(c)==='listen'&&!c.muted?push(c):Promise.resolve({ok:false,why:''});
      if(name==='stop'&&(n=c.sound.line())!==null){hush(c,n);tell();}   /* 서버의 답을 기다리지 않고 바로 멎는다 */
      return act(c,name,fields);
    },
    level:function(){return C&&!C.muted&&!C.paused?Math.max(0,Math.min(1,(C.db+60)/50)):0;},
    on:function(f){if(fns.indexOf(f)<0)fns.push(f);},
    off:function(f){var i=fns.indexOf(f);if(i>=0)fns.splice(i,1);}
  };
  if(document.querySelector('[data-token]')||document.readyState!=='loading')back();
  else document.addEventListener('DOMContentLoaded',back);
})();
