/* 통화를 쥐는 맨 위 문서(이슈 #20871) — `window.wdCall` 과 그것을 찾는 `window.WDCallTop()`. 마이크와 소리는 web/callaudio.js 가 한다.
   폰은 화면을 옮기면 칸(iframe) 문서가 갈리므로 껍데기의 맨 위 문서가 쥔다. 칸 문서도 이 파일을 싣지만, 같은 출처의 바깥 문서에 `wdCall` 이 있으면
   제 것을 만들지 않는다(마이크가 둘 열린다). 칸은 늘 `WDCallTop()` 으로 부른다 — 바깥이 없는 문서에서는 제 것이 나온다.

     can()                      이 기기에서 걸 수 있나(보안 주소, WebCodecs, 마이크)
     start(iid, label, take, o) 건다. `o.miss` 가 `text` 면 잇달아 못 들어도 소리를 안 낸다(설정 `call.miss`). `take` 는 다른 기기의 통화를 이리로 옮긴다. `s` 가 `paused` 일 때 같은 번호로 부르면 「이어 하기」다. 사람의 누름 안에서 부른다
     act(name, fields)          `stop`(대답 멈춤) · `send`(지금 보내기 — 말을 여기서 끝낸다) · `drop {line}`(맡기기 취소) · `give {line}`(맡기기, 다시 보내기) ·
                                `edit {line}`(고치는 판을 열었거나 친다) · `shut {line}`(판을 닫았다) · `write {line, text}`(고친 글) → 약속 {ok, why}.
                                뒤의 다섯은 끝난 통화에도 간다 — 관제소는 세던 말을 마저 센다
     mute(참거짓) · end() · level()   level 은 지금 마이크 소리 0~1(소리 막대)
     state() → {on, s, muted, iid, label, t0, n_hand, err, why, other, voice, voice_at, words, miss, miss_at, nosay_at, wait:{k, what, n, still, tone, at}|null, look:{what, tone, at}|null, lines:[{line, who:"me|call", text, done, kind, upto, at, said}],
                 turns:[{line, lines, s, mean, heard, exact, typed, due, sub, why, mid, of, when}], ended}
     settle()                   끝난 통화의 세던 말이 기록에 정해졌다 — 더 그리지 않는다
     sounds()                   누름 없이 소리를 낼 수 있나 → 약속(참거짓)
     on(fn) / off(fn)           바뀔 때마다 fn(state()). 칸 문서는 떠날 때 `off` 한다

   `s` 는 off dial listen think speak relink paused. 끝난 뒤에도 `lines`·`err` 는 다음에 걸 때까지 남는다.
   들었는지: `voice` 는 서버가 지금 사람 소리로 듣나, `voice_at` 은 그렇게 친 때, `words` 는 지금 하는 말의 글이 나왔나다. `miss` 는 글 없이 끝난 말이 잇달아 몇 번째인가,
   `miss_at` 은 「못 들었다」를 말할 때(이 기기의 ms, 말하지 않을 것이면 0), `nosay_at` 은 말 없이 「지금 보내기」를 누른 답이 온 때다.
   `err`: mic(마이크가 막혔다) · lost(망이 끊겼거나 관제소가 다시 켜졌다) · busy(다른 기기에서 통화 중 — `other` 가 {device, iid, secs}) · other(다른 기기로 옮겨 갔다) ·
   engine(엔진을 못 쓴다). `why` 는 서버가 준 사람이 읽을 한 줄이다. `upto` 는 끊긴 대답에서 들은 글자 수(안 끊겼으면 null).
   `at` 은 그 줄을 처음 본 때(이 기기의 ms), `said` 는 지금 소리 내는 문장까지의 글자 수다(아직 안 읽은 뒷말을 가른다).

   `wait` 는 맡긴 일이 지금 어떤가다(없으면 null). `k` 는 queue wake work ask ended limit fail halt unk done 이고 뜻은 `web/callwait.js` 의 표에 있다. `what` 은 둘째 줄의 글(비면 표의 글),
   `n` 은 안 끝난 일의 수, `still` 은 도구 하나가 오래 도나, `tone` 은 대기음의 이름, `at` 은 마지막에 맡긴 때(이 기기의 ms)다. 기다리라는 말(`say` 의 `kind` 가 `wait`)은
   소리만 내고 `lines` 에 안 준다 — 대화에 남지 않는 말이다.
   `look` 은 아르고가 지금 찾아보는 것이다(안 찾으면 null). `what` 은 무엇을 보나(이슈 목록, 지난 기록), `tone` 은 대기음의 이름, `at` 은 찾기 시작한 때(이 기기의 ms)다.

   `turns` 는 내 말 한 차례마다의 지금이다. 서버가 통째로 보내고 뒤엣것이 앞엣것을 덮는다. 상태 이름 `s` 와 까닭 `sub` 의 뜻은 `web/talkcall.js` 의 표에 있다.
   `due` 는 맡기는 때(이 기기의 ms), null 은 아직 안 센다(되짚는 중), -1 은 다시 들은 글을 기다린다. `when` 은 그 상태가 된 때다. 끝난 뒤(`ended` 가 그 때)에는
   내려오는 줄이 없어 이 기기가 이어 센다(`stand`).

   아이디어 통화(이슈 #20896) — 이슈 없이 거는 통화다. `start(0, '아이디어 통화', take, {idea: true, cue: 설정 idea.cue})` 로 걸고 `state().idea` 가 참이며 `iid` 는 0 이다. 거는 자리는
   이것을 직접 부르지 않고 `WDCallIdea()` 를 부른다(바로 아래). 맡기기가 없어 `drop`~`write`·`send` 는 거절하고 셋이 는다:
     act('ask')               「의견 묻기」. 듣는 동안만이고 음소거여도 된다
     act('back')              끝낸 뒤 10초 안의 「이어 하기」. `start(0, …)` 도 같다(통화 띠가 그렇게 부른다)
     end()                    10초를 둔다. 관제소의 답(`park` 나 `end`)이 올 때까지 `s` 는 `ending` 이다. 다른 통화를 `start` 하면 10초 없이 끝난다
   `s` 에는 quiet(말을 기다린다) ending park(끝낸 뒤 10초) resuming(이어 하기를 눌러 마이크를 여는 중)이 는다. 상태 글에는 `s_at`(`s` 가 된 때), `seen`(마지막으로 줄을 받은 때),
   `idle`(말이 없어 끝나는 때, 아니면 0), `park` {until, how}, `linked`(이어진 적이 있나), `rid`(끝난 뒤 남긴 항목, 아직 모르면 빈 글), `fin` {why, how, kept, secs, at}(끝난 까닭, 말한 것이 어떻게 됐나, 길이)이 는다.
   `finds` 는 뒤에서 찾아본 것이다(판 2) — [{id, s:"look|titles|done", q, rows:[{kind, title, href, text}], text, miss, at}] 를 번호 차례로 쥔다. 방은 다시 붙은 화면에 지금까지의 것을 또
   보내므로 같은 번호는 덮고, 앞 단계로 되돌리지 않는다. `at` 은 끝난 것을 이 기기가 그 자리에서 들은 때이고, 다시 받은 것이면 0 이다(「비슷한 것이 없다」를 또 보이지 않는다).
   `from` 은 이어 가는 글의 번호(`start` 의 같은 이름으로 받아 `/call/start` 에 싣는다)이고 `seed` 는 관제소가 준 그 글 {ref, kind:"rec|call|unit", line, head} 이다. 새로 고친 뒤에는
   `/call/now` 에서 다시 받는다 — 글은 기기에 안 적는다. `err` 의 `seed` 는 그 글로는 걸 수 없다는 뜻이고 `why` 가 까닭이다.
     hang()                   10초 없이 바로 끝낸다. 관제소가 끝내기를 받으면 풀리는 약속을 준다 — 문서를 떠나기 전에 기다린다
   `keep` 은 끝나도 정리하지 않는 설정인가다(`start` 의 같은 이름으로 받는다. 끊기 전에 묻는 창의 글이 갈린다). 때는 모두 이 기기의 ms 다. 「똑」(`cue`)은 통화를 쥔 여기가 낸다. 방과의 약속은 plans/2027-01-01-idea-call-20896-plan.md 의 「방, 플러그인, 화면 사이의 약속」이다.

   앱이 쥔 통화(판 2) — 폰의 관제소 앱이 마이크 서비스로 쥐어 주면 화면을 꺼도 이어진다. 걸 때 앱에 묻고(`ask`) 앱이 쥔다고 답한 통화만 `state().app` 이 참이며, 그 밖의 통화(데스크톱, 폰 Chrome,
   옛 앱)는 아래의 것이 하나도 안 걸린다. 들리는 것과 보이는 것의 정본은 specs/2026-12-31-voice-call-20871-mockups/background/decisions.md 의 상태표이고, 앱과 오가는 말은
   docs/console-screens.md 「통화」의 「앱과 쪽의 약속」이다. 쥔 통화에서 달라지는 것:
     가려져도 안 멎는다. 까닭(다른 통화 `phone`, 녹음 `rec`, 이어폰 끊김 `ear`)이 서면 멎고(`s` 는 paused, `by` 는 빈 글), 다 풀리면 저절로 잇는다. 멎은 동안에도 소리 통로는 안 재운다 — 재우면
     60초 뒤 폰이 쪽을 얼려 「풀렸다」는 말을 못 듣는다. 그래서 들리지 않는 소리(`floor`)를 통화 내내 내고, 나던 대답은 줄만 세웠다가 끊긴 문장부터 다시 튼다.
     소리 길이 이어폰에 없는 동안에는 아무 소리도 안 낸다(`astray`) — 마이크가 열려도 폰은 0.5~0.7초 더 제 수화기로 낸다. 길은 앱이 `way` 로 알리고, 돌아오면 터치의 답과 끊긴 문장을 차례로 낸다.
     쪽이 하는 말과 대답은 한 줄에 선다(`utter` → `player.aside`). 터치와 단추의 음소거는 음만 나고, 음소거하고 있는 동안에는 그 음이 되풀이된다(설정 `call.mute_tone`, 관제소의 답 `mute_tone`: 8|30|off).
     망은 2분 기다린다. 끊긴 끝의 소리는 앱이 내고(쪽은 조용하다), 아는 끝은 쪽이 `over` 음을 낸다.
     `start` 의 `o.card` {kind, who, title, path} 는 알림에 설 것이다(없는 칸은 번호로 채운다). `err` 의 `hold` 는 녹음이나 다른 통화 중이라 걸지 않은 것이고 `why` 가 까닭이다.
     state() 의 칸: app, asking(앱에 묻고 답을 기다린다. 마이크 허용을 받아 한 번 더 물을 때까지다), mic(ear|phone|speaker — 소리와 마이크를 어디에 두었나. 이어폰이 없으면 speaker), mic_at(걸거나 바꾼 때), mic_no(못 바꾼 때), ear(이어진 이어폰의 이름), hold(멎은 까닭 가운데 가장 위의 것),
     hold_at(그것이 가장 위가 된 때), broke_at(다시 잇기 시작한 때). 앱이 안 쥔 통화에서는 거짓, 빈 글, 0 이다.
     `appset` 은 통화와 상관없이 앱이 설정을 보냈는가다(통화를 쥘 수 있는 폰). 통화가 없을 때 와도 듣개를 부른다
     pick(at)                 소리와 마이크를 바꾼다(ear, phone 은 앱 설정에도 남고 speaker 는 이 통화만이다). 못 바꾸면 앞의 것으로 돌아가고 `mic_no` 가 선다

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
  /* 아이디어 통화를 건다 — 거는 자리(＋ 판, Shift+C, 목록의 단추 — web/calldial.js)가 부르는 하나뿐인 길이다(이슈 #20896). 어느 문서에서든 사람의 누름 안에서 부른다.
       'open'  통화 쪽을 연다. 아이디어 통화 중이면 그 통화이고, 이 기기에서 처음이면 걸기 전의 쪽이며, 아니면 그 쪽이 서자마자 건다
       'busy'  이 기기에서 이슈와 통화 중이라 아무것도 안 했다. 사람이 끝내고 걸겠다고 하면 `WDCallIdea(true)` 로 다시 부른다
       ''      걸 수 없는 관제소다(통화 도구가 없다)
     남긴 글로 거는 「통화하기」는 `WDCallIdea({from, line, kind})` 다(판 2) — `from` 은 녹음이나 지난 통화의 번호나 정리한 글의 uid, `line` 은 「오늘 13:10 녹음」, `kind` 는 rec·call·unit(둘은 없어도 된다.
     관제소가 다시 준다). 늘 새 통화라 하던 통화가 있으면 아이디어 통화라도 작은 창을 여기서 세우고 'busy' 를 준다. 「끝내고 새로 걸기」면 스스로 이어 건다 — 부르는 쪽은 더 할 일이 없다 */
  window.WDCallIdea=function(o){
    var W=window.WDCallTop(),st=W&&W.state(),over=o===true||!!o&&!!o.over,g=o&&o.from?{from:String(o.from),line:o.line||'',kind:o.kind||'',over:true}:null,D=window.wdCallDial,cut=null;
    if(!W)return '';
    if(st.on&&(!st.idea||g)){
      if(!over&&(!g||D&&D.ask('from',null,function(){window.WDCallIdea(g);})))return 'busy';
      cut=W.hang();
    }
    function go(){
      var F=window.WDCallFront(),P=window.wdIdeaPage||F&&F.wdIdeaPage,ruled=null,q=[];
      if(P){P.go(g);return;}                               /* 이미 그 쪽이다 */
      /* `idea:from` — 화면 안에서 걸었다. 거는 중의 「그만」이 이 화면으로 돌아온다(주소나 알림으로 연 쪽은 돌아갈 화면이 없다) */
      try{ruled=localStorage.getItem('idea:crule');sessionStorage.setItem('idea:from',String(Date.now()));}catch(x){}
      if(g)q.push('from='+encodeURIComponent(g.from));
      if(ruled&&(g||!(st.idea&&st.on)))q.push('go=1');
      window.WDCallGo('/thoughts/call'+(q.length?'?'+q.join('&'):''));
    }
    /* 아이디어 통화는 마지막 소리까지 올린 뒤에 끝내기가 나간다. 껍데기가 없는 문서는 떠나면 그것이 끊겨 관제소가 제 옛 통화에 「통화 중」이라 한다 */
    if(cut&&st.idea)Promise.race([cut,new Promise(function(ok){setTimeout(ok,3000);})]).then(go,go);else go();
    return 'open';
  };
  /* 통화의 면으로 간다 — 폰 껍데기에서는 껍데기가 그 탭의 기록에 맞춰 열고, 그 밖에는 링크를 누른 것과 같다(데스크톱 셸의 칸은 링크 누름을 받아 제 칸에서 연다) */
  window.WDCallGo=function(path){
    var to=(window.WD_BASE||'')+path,S,a;
    try{S=window.wdStageShell||window.parent!==window&&window.parent.wdStageShell;}catch(x){S=null;}
    if(S&&S.over&&S.over(to))return;
    a=document.createElement('a');a.href=to;a.hidden=true;document.body.appendChild(a);a.click();a.remove();
  };
  /* 껍데기 문서에서 본 맨 앞 칸의 창. 껍데기가 아니거나 칸이 없으면 null — 껍데기에서 누른 것도 이미 그 쪽이면 그 쪽이 받는다 */
  window.WDCallFront=function(){
    var D=window.wdDesk,f=null,l;
    try{
      if(D&&D.front)f=document.querySelector('#desk-slots iframe[data-id="'+D.front()+'"]');
      else if(window.wdStageShell){l=document.querySelectorAll('#sg-slots .sg-slot:not(.off)>iframe');f=l[l.length-1];}
      return f&&f.contentWindow.document?f.contentWindow:null;
    }catch(x){return null;}
  };
  if(window.wdCall||outer())return;

  var A=window.WDCallAudio,B=window.WDCallApp,BACK=[300,1000,2000,4000],KEEP=30000,PAUSE=120000,SILENT=22000,JAM=5000,LEFT=3000,FLY=4,BEAT=10000;
  var LATE={drop:1,give:1,edit:1,shut:1,write:1},WAITS={hold:1,ask:1,redo:1,talkover:1,fixing:1};      /* 끝난 통화에도 보내는 동작 · 맡길 차례를 기다리는 상태 */
  var PUSH=6000,REST=60000,REST_MS=300;      /* 「지금 보내기」 뒤 서버의 말을 기다리는 만큼 · 못 들었다를 두 번 말한 뒤 쉬는 만큼 · `rest` 소리가 나갈 만큼 */
  var ACT=3000,HALT=4000,CALM=1000,SEEK=800;      /* 활동 낱말 하나가 적어도 서 있기 · 내가 멈춘 일이 서 있기 · 조용해지고 대기음을 내기까지(낱말 사이마다 켜졌다 꺼지지 않게) · 찾는 동안은 앞말 뒤 이만큼 */
  var TICKS=20000,PARK=10000,LEAVE=10000,DRAIN=1000,FIND=[0,2000,5000,10000,20000,30000];      /* 아이디어 통화: 「똑」 사이 · 끝낸 뒤 이어 할 시간 · 끝냈다는 답을 기다리는 만큼 · 마이크에 남은 소리를 기다리는 만큼 · 못 들은 끝을 찾아보는 간격 */
  var ALIVE=60000,NAP=300,PROOF=3000,TOPS=['phone','rec','ear'],WHERE=['ear','phone','speaker'];      /* 앱이 쥔 통화: 조용할 때 알리는 사이 · 마이크를 바꿀 때 통로를 재우는 만큼 · 이만큼 안 끊겨야 이어진 것이다 · 멎은 까닭(앞이 이긴다) · 고를 수 있는 자리 */
  var WAY=3000,BLIND=900,TAPPED=600,MUM=4000;      /* 소리 길을 기다리는 만큼 · 길을 모르는 앱이면(갤럭시에서 잰 0.74초에 여유를 더했다) · 어긋난 뒤 앱이 터치인지 가르기까지(앱은 0.5초) · 음소거의 소리는 이만큼 조용한 뒤부터 */
  var REFUSED={rec:'녹음 중이라 걸 수 없다',phone:'다른 통화 중이라 걸 수 없다'},KNOWN={user:1,bye:1,idle:1,moved:1};      /* 앱이 안 쥐어 주면 걸지 않는다 · 내가 끝냈거나 미리 말한 끝 */
  var TIMEUP='2분 동안 다시 잇지 못했다',CUTS={net:TIMEUP,restart:'관제소가 다시 켜졌다',engine:'통화 엔진이 멎었다',long:'한 시간이 되어 끝났다',mic:'마이크를 못 열었다'};      /* 끊김 알림에 서는 까닭 */
  var NOIDEA={send:1,drop:1,give:1,edit:1,shut:1,write:1};
  var GONE='관제소가 다시 켜졌거나 통화가 이미 끝났다.';      /* 410 — 관제소가 모르는 통화다. 다시 잇다 진 것이 아니다 */
  var OLD='화면이 오래돼 받지 않았다. 화면을 다시 연다',OUT='로그인이 풀렸다. 화면을 다시 연다';      /* 403 은 화면의 쓰기 토큰이 낡은 것, 돌려보낸 답은 로그인 화면이다. 글은 web/stuck.js 와 web/sessionchat.js 의 것이다 */
  var C=null,last={err:'',why:'',other:null,lines:[],turns:[]},fns=[],gone=Promise.resolve(),ghost='';      /* `gone` 은 마지막에 보낸 끝내기, `ghost` 는 망이 끊겨 끝내기를 못 보낸 통화 */

  function base(){return window.WD_BASE||'';}
  function key(){return 'wd:call'+base();}
  /* 앱이 쥔 통화의 번호 — 앱이 죽거나 치워지면 쪽이 말없이 없어져 관제소가 2분쯤 그 방을 쥔다. 적어 둔 것을 다음 걸기가 끝낸다 */
  function left(){try{return localStorage.getItem(key()+':held')||'';}catch(x){return '';}}
  function leftover(cid){try{if(cid)localStorage.setItem(key()+':held',cid);else localStorage.removeItem(key()+':held');}catch(x){}}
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
    var c=C,v=c||last,w=c&&c.wait;
    return {
      on:!!c,s:c?face(c):'off',muted:!!(c&&c.muted),by:c&&c.paused?c.by:'',iid:v.iid==null?null:v.iid,label:v.label||'',t0:v.t0||0,n_hand:v.n_hand||0,
      err:c?'':v.err,why:c?'':v.why,other:c?null:v.other,
      voice:!!(c&&c.voice),voice_at:c&&c.voice||0,words:!!(c&&c.open),miss:c?c.deaf:0,miss_at:c?c.deafsay:0,nosay_at:c?c.nosay:0,
      wait:w?{k:w.k,what:w.what,n:w.n,still:w.still,tone:w.tone,at:w.at}:null,
      look:c&&c.look&&!c.broke?{what:c.look.what,tone:c.look.tone,at:c.look.at}:null,       /* 쥔 것은 끊겨도 둔다 — 다시 이으면 놓친 줄만 온다 */
      lines:v.lines.filter(function(l){return l.kind!=='wait'&&l.kind!=='bye';}).map(function(l){return {line:l.line,who:l.who,text:l.text,done:l.done,kind:l.kind,upto:l.upto,at:l.at,said:said(c,l)};}),
      turns:v.turns.map(function(t){var o={},k;for(k in t)o[k]=t[k];return o;}),ended:c?0:v.ended||0,
      idea:!!v.idea,keep:!!v.keep,s_at:c?c.faced:0,seen:c?c.seen:0,idle:c?c.idle:0,park:c&&c.park?{until:c.park.until,how:c.park.how}:null,linked:!!v.cid,
      finds:(v.finds||[]).slice(),from:v.from||'',seed:v.seed||null,rid:c?'':v.rid||'',fin:c?null:v.fin||null,
      app:!!(c&&c.app),appset:!!(B&&B.now()),asking:!!(c&&(c.asking||c.permit)),mic:c&&c.app?c.at:'',mic_at:c&&c.app?c.at_at:0,mic_no:c&&c.app?c.at_no:0,ear:c&&c.app?prefs().ear||'':'',
      hold:c?c.top:'',hold_at:c?c.top_at:0,broke_at:c&&c.app&&cutoff(c)?c.since||c.stuck:0
    };
  }
  function face(c){
    if(c.ending)return 'ending';
    if(c.park)return c.waking?'resuming':'park';
    if(c.paused)return 'paused';
    if(!c.cid)return 'dial';
    if(cutoff(c))return 'relink';
    if(c.waking)return 'resuming';
    if(c.sound&&c.sound.busy()&&c.sound.line())return 'speak';             /* 서버가 다 보냈어도 소리가 나는 동안은 말하는 중이다 */
    return c.push&&hears(c.s)?'think':c.s;             /* 「지금 보내기」를 눌렀다 — 서버의 답을 기다리지 않는다 */
  }
  function cutoff(c){return c.broke||!!c.stuck&&Date.now()-c.stuck>JAM;}
  function hears(s){return s==='listen'||s==='quiet';}
  function tell(){
    var k;
    if(C){
      k=face(C);
      if(C.facek!==k){C.facek=k;C.faced=Date.now();}
      if(C.app)path(C);
      ring(C);cue(C);
      if(C.app){show(C);wire(C);minute(C);}
    }
    fns.slice().forEach(function(f){try{f(state());}catch(x){/* 떠난 칸의 듣개다 */}});
  }
  /* 되풀이하는 소리 둘 — 대기음(`c.tune`)과 음소거의 소리(`c.low`). 켤지는 상태가 바뀔 때마다 여기 한 곳에서 다시 본다. 안 되는 때면 바로 끄고, 되는 때가 이어지면 켠다:
     대기음은 CALM(찾는 동안은 SEEK, 늦는다는 줄이 막 왔으면 `now` 라 바로), 음소거의 소리는 MUM 뒤다 */
  function ring(c,now){
    var s=face(c),talks=c.sound.line()!==null||c.sound.saying(),free=c.ctx.state==='running'&&!c.reop&&!c.sound.held(),look=c.look||(c.late?{tone:c.late}:null),on;
    on=free&&window.WDCallWait.rings(c.wait,{s:s,look:look,voice:c.voice,words:c.open,busy:talks});
    if(on)c.tune.set((s==='think'?look:c.wait).tone);
    drone(c,c.tune,on,now?0:s==='think'?SEEK:CALM);
    on=free&&c.app&&c.muted&&c.mum!=='off'&&!talks&&s!=='speak'&&!still(c);
    if(on)c.low.set('mute',+c.mum);
    drone(c,c.low,on,MUM);
  }
  function drone(c,h,on,ms){
    if(on){if(!h.due)h.due=setTimeout(function(){h.on(true);},ms);return;}
    if(h.due)c.loud=Math.max(c.loud,Date.now());
    clearTimeout(h.due);h.due=0;h.on(false);
  }
  /* 「똑」 — 말을 기다리기 시작한 때와 그 뒤 TICKS 마다. 음소거했거나 곧 끝나는 때, 말소리가 들리는 때는 건너뛴다 — 「똑」은 늘 「듣고 있다」는 뜻이다 */
  function cue(c){
    clearTimeout(c.cueing);c.cueing=0;
    if(!c.idea||face(c)!=='quiet'){c.cued=0;return;}
    if(c.cue==='off'||c.cue==='once'&&c.cued)return;
    var now=Date.now(),left=Math.max(c.cued+TICKS,c.app?c.loud:0)-now;      /* 앱이 쥔 통화는 말도 낸다 — 그 위에 겹치지 않는다 */
    if(left<=0){if(!c.muted&&!c.idle&&!c.voice)beep(c,'tick');c.cued=now;left=TICKS;}
    if(c.cue!=='once'||!c.cued)c.cueing=setTimeout(function(){c.cueing=0;if(C===c)cue(c);},left);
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
    if(!l){l={line:n,who:who,text:'',done:false,kind:'',upto:null,at:c.ats[n]||Date.now(),parts:[]};c.lines.push(l);}
    return l;
  }

  /* ── 올리기: 조각은 차례로, 동시에 넷까지. 못 보낸 것은 30초까지 쥔다 ── */
  function piece(c,data){
    if(C!==c&&!c.last||!c.cid||c.paused)return;          /* 음소거는 마이크가 막는다 — 누르기 앞의 마지막 조각은 나간다 */
    c.q.push({seq:c.seq++,data:data,at:Date.now()});
    pump(c);
  }
  function pump(c){
    var now=Date.now();
    while(c.q.length&&now-c.q[0].at>KEEP)c.q.shift();
    if(c.app&&c.stuck&&!c.q.length&&!c.fly){c.stuck=0;c.healed=Date.now();tell();}      /* 막혔던 조각을 다 버렸다 — 멎은 동안 묵은 막힘으로 통화를 끝내지 않는다 */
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
      if(c.stuck){c.stuck=0;c.healed=Date.now();tell();}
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
      if(Date.now()-c.stuck>patience(c)){finish(c,'lost',c.app?TIMEUP:'내 말이 관제소에 닿지 않는다.');return;}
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
      if(c.cid&&!c.park&&!c.tells.length&&Date.now()-c.sent>=BEAT)act(c,'beat');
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
    if((a.b.name==='send'||a.b.name==='ask')&&Date.now()-a.at>PUSH){next({ok:false,why:''});return;}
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
      if(r.status===410||r.status===403){finish(c,'lost',r.status===410?GONE:OLD);return;}
      if(r.status===404){finish(c,'engine','');return;}
      if(r.redirected){finish(c,'lost',OUT);return;}      /* 로그인 화면도 200 이다 — 그 글을 이어진 것으로 읽으면 기다림이 영영 안 찬다 */
      if(!r.ok||!r.body)throw new Error('down');
      c.broke=false;c.seen=Date.now();watch(c,ctl,SILENT);tell();
      if(c.said&&!c.app){c.said=false;beep(c,'link');}
      var rd=r.body.getReader();
      return (function next(){
        return rd.read().then(function(v){
          if(v.done||C!==c||c.ctl!==ctl)return;
          /* 줄이 하나라도 와야 이어진 것이다. 머리나 첫 줄만 주고 끊는 길에서 0.3초마다 영영 두드리지 않는다 */
          c.seen=Date.now();if(c.seen-c.born>3000)c.tries=0;
          c.since=0;clearTimeout(c.dead);watch(c,ctl,SILENT);
          if(c.app)wire(c);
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
    if(!c.app&&c.tries===1&&!c.said){c.said=true;beep(c,'lost');}     /* 첫 다시 잇기도 안 됐다 — 0.3초에 붙은 것은 소리 내지 않는다 */
    c.again=setTimeout(function(){c.again=0;link(c);},BACK[Math.min(c.tries++,BACK.length-1)]);
    tell();
  }
  function patience(c){return c.app?PAUSE:KEEP;}
  function grave(c){clearTimeout(c.dead);c.dead=setTimeout(function(){finish(c,'lost',c.app?TIMEUP:'');},Math.max(0,c.since+patience(c)-Date.now()));}
  function hurry(c){                                       /* 망이 돌아왔다 — 남은 간격을 기다리지 않는다 */
    if(!c.cid)return;
    if(c.again){clearTimeout(c.again);c.again=0;link(c);}
    if(c.rest){clearTimeout(c.rest);c.rest=0;pump(c);}
  }

  /* ── 내려온 줄 하나 ── */
  var ENDS={net:'lost',restart:'lost',moved:'other',engine:'engine'};
  function hear(c,d){
    var l,old=false;
    if(typeof d.n==='number'){
      if(d.n<=c.n)return;
      c.n=d.n;old=d.n<=c.was;                              /* 새로 고치기 전에 이미 겪은 줄 — 글만 채우고 소리는 다시 내지 않는다 */
    }
    if(d.t==='state'){
      c.s=d.s;
      if(!old)c.live=true;
      if(d.s==='think'||d.s==='speak')c.idle=0;
      if(d.s!=='think')c.late='';
      if(d.s!=='listen'){c.push=0;c.open=0;}else c.look=null;        /* 사람 차례다 — 끝 줄(`look` 의 빈 `what`)을 놓쳐도 다음 `think` 에 옛것이 서지 않게 */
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
      c.late='';l=line(c,d.line,'call');l.kind=d.kind||l.kind;
      if(l.upto!==null)return;                             /* 멈춘 대답의 뒷말이 늦게 왔다 */
      l.parts.push({i:d.i,text:d.text||'',heard:d.n<=c.played});
      l.text=l.parts.map(function(p){return p.text;}).join(' ');l.done=!!d.last;
      if(d.n>c.played)c.sound.add(d.line,d.i,d.n,d.snd);
    }
    else if(d.t==='unduck'){if(!old){c.barge.calm();c.sound.unduck();}return;}
    else if(d.t==='hush')hush(c,d.line,d.heard);
    else if(d.t==='turn')turn(c,d,old);
    else if(d.t==='count')c.n_hand=d.n_hand||0;
    else if(d.t==='wait')wait(c,d,old);
    else if(d.t==='look')c.look=d.what?{what:d.what,tone:d.tone||'',at:Date.now()-(d.gone_ms||0)}:null;      /* 다시 받은 줄도 지금의 상태다 — `wait` 와 같다 */
    else if(d.t==='find')hit(c,d,old);
    else if(d.t==='tone'){if(!old&&!(c.app&&c.paused))beep(c,d.k);return;}
    else if(d.t==='late'){if(!old&&c.s==='think'){c.late=d.tone||'';ring(c,true);}}      /* 대답이 늦는다 — 첫 문장이 오거나 생각이 끝날 때까지 대기음을 낸다 */
    else if(d.t==='idle')c.idle=d.left_ms>0?Date.now()+d.left_ms:0;
    else if(d.t==='park')park(c,d);
    else if(d.t==='unpark')unpark(c);
    else if(d.t==='end'){finish(c,c.idea&&d.why==='engine'&&d.idea?'':ENDS[d.why]||'',d.text||'',null,d);return;}
    else return;
    tell();
  }
  /* 찾아본 것 하나 — 제목이 먼저 오고 코드를 읽은 두 문장이 뒤따른다. 같은 번호가 또 와도 뒤로 물리지 않는다. 더 새 것에 밀려난 것은 못 찾은 것도 없는 것도 아니라 지운다 */
  var STEP={look:1,titles:2,done:3};
  function hit(c,d,old){
    var f=c.finds.filter(function(x){return x.id===d.id;})[0];
    if(!STEP[d.s]||f&&(f.s==='done'||STEP[d.s]<STEP[f.s]))return;
    if(!f){f={id:d.id,q:'',rows:[],text:'',miss:''};c.finds.push(f);c.finds.sort(function(a,b){return a.id-b.id;});}
    f.s=d.s;f.q=d.q||f.q;f.rows=d.rows||f.rows;f.text=d.text||f.text;f.miss=d.miss||'';f.at=old||!c.live?0:Date.now();
  }
  /* 끝난 통화에는 더 안 온다 — 찾던 것은 걷고, 제목까지 온 것은 그것으로 마친다 */
  function halt(c){return c.finds.filter(function(f){return f.s!=='look';}).map(function(f){return {id:f.id,s:'done',q:f.q,rows:f.rows,text:f.text,miss:f.miss,at:0};});}
  /* 맡긴 일의 지금 — 앞엣것을 덮는다. 다시 받은 줄(`old`)도 지금의 상태다: 서버가 `gone_ms` 를 보내는 때로 다시 재고 마지막 것만 준다. 건수는 `jobs` 로 온다(`n` 은 줄의 차례다).
     활동 낱말은 ACT 를 채우고 바뀐다. 그사이 지나간 것은 건너뛰고 가장 새것이 선다 */
  function wait(c,d,old){
    var now=Date.now(),was=c.wait,w=null,next,left;
    clearTimeout(c.turning);c.turning=0;
    function later(ms,f){c.turning=setTimeout(function(){c.turning=0;if(C===c&&c.wait===w){f();tell();}},ms);}
    if(d.k)w={k:d.k,what:d.what||'',n:d.jobs||0,still:!!d.still,tone:d.tone||'',at:now-(d.gone_ms||0),since:now};
    c.wait=w;
    if(!w)return;
    if(w.k==='halt')later(HALT,function(){c.wait=null;});
    if(old||!was||was.k!=='work'||w.k!=='work')return;
    next=w.what;left=was.since+ACT-now;
    if(next===was.what||left>0){w.what=was.what;w.since=was.since;}
    if(next!==w.what)later(left,function(){w.what=next;w.since=Date.now();});
  }
  /* 내 말 한 차례의 지금 — 앞엣것을 덮는다. 이어 한 말이 한 말풍선이 되면(`lines`) 앞 토막의 것은 걷는다. 진동은 화면을 안 볼 때도 알게 여기서 울린다:
     뜻이 고쳐진 때와 맡겨진 때 */
  function mended(t){return JSON.stringify(t.mean.filter(function(m){return m.was!==undefined;}));}
  function turn(c,d,old){
    var ls=d.lines&&d.lines.length?d.lines:[d.line],was=null,l=find(c,ls[0]),k=c.whens[d.line],t,i;
    t={line:d.line,lines:ls,s:d.s,mean:d.mean||[],heard:d.heard||'',exact:!!d.exact,typed:!!d.typed,sub:d.sub||'',why:d.why||'',mid:d.mid||'',of:d.of||0,old:old,
      due:typeof d.due_ms!=='number'?null:d.due_ms<0?-1:Date.now()+d.due_ms,when:Date.now()};
    for(i=c.turns.length;i--;)if(ls.indexOf(c.turns[i].line)>=0){if(c.turns[i].line===d.line)was=c.turns[i];c.turns.splice(i,1);}
    t.when=was&&was.s===t.s?was.when:k&&k[0]===t.s?k[1]:old&&l?l.at:t.when;
    c.turns.push(t);c.turns.sort(function(a,b){return a.line-b.line;});
    if(old)return;
    if(t.s==='sent'?!was||was.s!=='sent':(WAITS[t.s]||t.s==='held')&&mended(t)!=='[]'&&(!was||mended(was)!==mended(t)))buzz();
  }
  function buzz(){try{navigator.vibrate(10);}catch(x){}}
  /* 통화가 끝났다 — 세던 말은 관제소가 마저 센다(되짚는 중이었으면 지금부터). 사람을 기다리던 말은 안 간다. `gone` 이면 관제소가 그 통화를 모른다 */
  function stand(c,gone){
    var now=Date.now();
    c.turns.forEach(function(t){
      if(t.s==='hear'||t.s==='catch'||t.s==='held'||gone&&WAITS[t.s]){t.s='over';t.when=now;t.due=null;}
      else if(WAITS[t.s]&&t.s!=='fixing'){
        if(t.s==='talkover'){t.s=t.of?'redo':'hold';t.due=null;}
        if(t.due===null)t.due=now+c.hold;
      }
    });
  }
  /* 끝난 통화의 동작 — 내려오는 줄이 없으니 받아들여진 것을 여기서 그린다 */
  function late(v,name,f){
    return put('/call/act/'+v.cid,JSON.stringify(Object.assign({name:name},f)),8000,'application/json').then(function(r){
      if(r.status===410)return {ok:false,why:'',gone:true};
      return json(r).then(function(d){return {ok:r.ok&&!!d.ok,why:d.why||''};});
    },function(){return {ok:false,why:'관제소에 닿지 못했다'};}).then(function(d){
      var t=v.turns.filter(function(x){return x.line===f.line;})[0],now=Date.now();
      if(!d.ok||!t||v!==last)return d;
      if(name==='drop'){t.s=t.of?'keep':'drop';t.when=now;}
      else if(name==='edit'){if(WAITS[t.s])t.s='fixing';}
      else if(name==='shut'){if(t.s==='fixing')t.s=t.of?'redo':'hold';}
      else{
        t.s='hold';t.sub='';
        if(name==='write'){t.mean=String(f.text||'').split('\n').filter(function(x){return x.trim();}).map(function(x){return {t:x.trim(),k:''};});t.typed=true;}
      }
      t.due=name==='shut'&&t.s!=='fixing'?now+v.hold:null;
      tell();
      return d;
    });
  }
  /* 글 없이 끝난 말 — 저절로 안 것이라 소리는 잇달아 두 번째에만 낸다. 그 뒤로는 글이 한 번 나오거나 REST 가 지날 때까지 말하지 않는다(소음마다 되묻는 통화가 된다) */
  function deaf(c){
    var now=Date.now();
    if(!hears(face(c)))return;                             /* 생각하거나 대답하는 동안의 소음이다 */
    c.voice=0;c.open=0;
    if(c.deaf>1){if(now-c.deaf2<REST)return;c.deaf=0;}
    c.deafsay=now;
    if(++c.deaf<2)return;
    c.deaf2=now;
    if(c.still)return;
    beep(c,'miss');
    try{navigator.vibrate([10,60,10]);}catch(x){}
  }
  /* 지금 보내기(`how` 가 `ask` 면 의견 묻기) — 줄은 누른 자리에서 바뀌고, 싸던 소리까지 내보낸 뒤 그 번호를 알린다. 방은 그 번호까지 받고 말을 끝낸다 */
  function push(c,how){
    var at=c.push=Date.now();
    function back(){if(C===c&&c.push===at){c.push=0;tell();}}
    c.voice=c.open=c.deaf=c.deafsay=c.nosay=0;
    c.barge.calm();                                        /* 이어지는 둘레 소음이 곧 올 대답을 줄이지 않게 */
    clearTimeout(c.pushing);c.pushing=setTimeout(back,PUSH);
    tell();
    return (c.mic?c.mic.flush():Promise.resolve()).then(function(){return act(c,how||'send',{seq:c.seq-1});}).then(function(d){
      if(!d.ok)back();
      return d;
    });
  }
  function stop(c,fields){                                 /* 대답 멈춤 — 서버의 답을 기다리지 않고 바로 멎는다 */
    var n=c.sound.line();
    if(n){hush(c,n);tell();}
    return act(c,'stop',fields);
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
    if(astray(c)||!fresh(c,k))return;
    c.loud=Math.max(c.loud,Date.now());
    try{A.tone(c.ctx,k);}catch(x){}
  }
  /* 이어짐은 이 화면도 서버도 안다 — 둘이 잇달아 울리지 않게 2초 안의 같은 음은 한 번이다 */
  function fresh(c,k){
    var now=Date.now();
    if(c.beeps[k]&&now-c.beeps[k]<2000)return false;
    c.beeps[k]=now;return true;
  }

  /* ── 마이크 ── */
  /* `at` 은 앱이 쥔 통화가 고른 자리, `no` 는 그 통화에서 몇 번째 열기인가다 — 마지막에 부른 것만 산다. 쓰인 마이크면 참인 약속 */
  function open(c,at,no){
    no=no||++c.opens;
    function late(){return C!==c||c.paused||c.ending||c.park&&!c.waking||c.app&&no!==c.opens;}
    return A.mic(c.ctx,{
      piece:function(u){piece(c,u);},
      level:function(db,dt){
        if(C!==c)return;
        c.db=db;
        var r=c.barge.feed(db,dt,c.sound.busy());
        if(r==='duck')c.sound.duck();else if(r==='back')c.sound.unduck();
      },
      /* 이어폰을 뽑는 때처럼 장치가 바뀌면 한 번 다시 열어 본다 */
      lost:function(){
        if(C!==c||c.paused||c.park||c.ending)return;
        c.mic=null;
        if(c.app)reopen(c,{on:true});else open(c).catch(function(){finish(c,'mic','');});
      }
    },at).then(function(m){
      if(late()){m.close();return false;}
      if(c.mic)c.mic.close();
      c.mic=m;
      if(c.muted)m.mute(true);
      if(c.app)opened(c,at,m.at);
      return true;
    },function(x){if(c.app&&late())return false;throw x;});
  }
  function make(iid,label){
    var c={iid:iid,label:label||'',cid:'',s:'dial',t0:Date.now(),muted:false,paused:false,broke:false,stuck:0,by:'',n:0,was:0,played:0,seq:1,n_hand:0,lines:[],turns:[],whens:{},hold:5000,q:[],acts:[],tells:[],sent:Date.now(),born:0,pulse:0,
      fly:0,miss:0,rest:0,tries:0,since:0,seen:0,said:false,beeps:{},voice:0,open:0,push:0,pushing:0,deaf:0,deafsay:0,deaf2:0,nosay:0,live:false,still:false,wait:null,look:null,turning:0,late:'',idea:false,cue:'',cued:0,cueing:0,idle:0,park:null,parked:0,ending:0,leaving:0,waking:false,asleep:0,facek:'',faced:Date.now(),finds:[],from:'',seed:null,cuts:{},ats:{},
      app:false,asking:false,permit:false,spoke:false,card:null,holds:[],top:'',top_at:0,knew:[],opens:0,reop:0,napping:false,work:Promise.resolve(),owed:{},at:'',at_at:0,at_no:0,mine:'',sure:'',picking:'',tried:'',pref:'',plug:'',words:{},loud:Date.now(),stir:0,mum:'8',path:0,stray:false,bent:0,lax:false,
      floor:null,knock:0,pip:0,sleep:0,proof:0,healed:0,facea:'',dropped:false,db:-99,barge:A.barge(),mic:null,lock:null,ctx:A.context()};
    c.tune=A.holder(c.ctx);c.low=A.holder(c.ctx);
    c.sound=A.player(c.ctx,{
      heard:function(it){
        var l=find(c,it.line);
        c.played=Math.max(c.played,it.n);
        if(l)l.parts.forEach(function(p){if(p.i===it.i)p.heard=true;});
        if(C===c)tell();
        if(C===c&&!it.none)act(c,'heard',{line:it.line,i:it.i});      /* 빈 소리는 서버가 스스로 넘긴다. 옮겨 받은 화면에는 옛 문장이 모두 빈 소리로 온다 */
      },
      busy:function(b){if(!b)c.loud=Math.max(c.loud,Date.now());else if(c.said&&!cutoff(c))c.spoke=true;if(C===c)tell();},
      aside:function(left){c.loud=Math.max(c.loud,Date.now()+1000*left);if(C===c){if(left)ring(c);else tell();}}
    });
    /* 전화가 걸려 와 소리가 멎는 때 — 끝나면 스스로 잇는다 */
    beat(c);
    here(c);
    c.ctx.onstatechange=function(){if(C===c)ring(c);if(C===c&&(c.app?!c.napping:!c.paused&&!c.park&&c.cid&&!hidden())&&c.ctx.state!=='running'&&c.ctx.state!=='closed')c.ctx.resume().catch(function(){});};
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
    var c,other,said='',idea=!!o&&!!o.idea;
    if(C){
      if(String(C.iid)===String(iid)){if(C.paused){if(!C.app)again(C);}else if(C.park)resume(C);return Promise.resolve(true);}
      hang(C);
    }
    if(!A||!A.can()){last={iid:iid,idea:idea,label:label||'',err:'mic',why:'',other:null,lines:[],turns:[]};tell();return Promise.resolve(false);}
    other=take&&last.err==='busy'&&last.other&&String(last.other.iid)===String(iid)?last.other:null;      /* 같은 이슈의 통화만 이어진다 */
    if(ghost){said=ghost;bye(ghost);ghost='';}                        /* 관제소는 아직 그 통화를 쥐고 있을 수 있다 — 안 끝내면 제 옛 통화에 「통화 중」을 받는다 */
    c=C=make(iid,label);c.still=!!o&&o.miss==='text';if(o&&o.hold>=0)c.hold=o.hold;c.idea=idea;c.cue=o&&o.cue||'every';c.keep=!!o&&!!o.keep;c.from=idea&&o.from||'';c.card=card(c,o&&o.card);
    c.ctx.resume().catch(function(){});                    /* 누름 안에서 불러야 소리가 난다 */
    c.asking=!!(B&&B.has());                               /* 묻는 것은 아래의 `enter` 다 — 그 앞의 `tell` 도 누가 쥘 통화인지 모른다고 말한다 */
    tell();
    return enter(c).then(function(){
      if(C!==c)return false;
      var old=c.app?left():'';                             /* 앱이 쥐었다고 했으니 이 폰에 산 통화는 없다 — 남은 번호는 쪽이 없어진 통화다 */
      awake(c);
      if(old&&old!==said){bye(old);return Promise.race([gone,new Promise(function(ok){setTimeout(ok,LEFT);})]);}
      return gone;                                         /* 이 기기의 앞 통화가 끝나야 제 통화에 「통화 중」을 안 받는다 */
    }).then(function(){
      if(C!==c)return false;
      return put('/call/start',JSON.stringify({iid:idea?undefined:iid,idea:idea||undefined,from:c.from||undefined,device:phone()?'폰':'데스크톱',take:!!take,mic:c.mic&&c.mic.info?c.mic.info():undefined,app:c.app||undefined}),30000,'application/json').then(function(r){
        return json(r).then(function(d){
          if(C!==c){if(d.call)bye(d.call);return false;}
          if(d.call){
            if(d.seed){c.seed=d.seed;c.from=d.seed.ref||c.from;}
            c.cid=d.call;c.mum=d.mute_tone||'8';if(c.app)leftover(c.cid);
            c.t0=Date.now()-(other&&other.secs?other.secs*1000:0);
            link(c);
            if(c.muted||c.paused)act(c,'mute',c.paused?{paused:true}:null);      /* 거는 중에 누른 음소거, 그사이 앱이 멎으라고 한 것 */
            if(c.app){settle(c);follow(c);}
            else if(hidden()&&phone())pause(c,'hidden');
            tell();return true;
          }
          if(r.redirected)finish(c,'lost',OUT);
          else finish(c,d.error==='busy'||idea&&d.error==='seed'?d.error:r.status===403?'lost':'engine',d.why||(r.status===403?OLD:''),d.other);
          return false;
        });
      },function(){if(C===c)finish(c,'lost','');return false;});
    },function(){if(C===c)finish(c,'mic','');return false;});
  }
  function sayend(cid){return put('/call/act/'+cid,JSON.stringify({name:'end'}),8000,'application/json').then(json).then(function(){},function(){});}
  function bye(cid){gone=sayend(cid);}
  /* 마이크에 남은 소리를 낸다. 그 답이 안 오는 기기에서도 마이크는 1초 안에 꺼진다 */
  function drain(m){
    return Promise.race([m.flush().catch(function(){}),new Promise(function(ok){setTimeout(ok,DRAIN);})]).then(function(){m.close();});
  }
  function shut(c,late){
    C=null;
    [c.dog,c.dead,c.again,c.rest,c.nap,c.pulse,c.pushing,c.typing,c.turning,c.tune.due,c.low.due,c.cueing,c.leaving,c.asleep,c.knock,c.pip,c.path,c.sleep,c.proof].forEach(function(t){clearTimeout(t);});
    if(c.ctl)c.ctl.abort();
    if(c.mic)c.mic.close();
    if(c.floor)c.floor.stop();
    c.tune.on(false);c.low.on(false);c.sound.close();c.ctx.onstatechange=null;
    if(c.lock)c.lock.release().catch(function(){});
    quit(c);
    setTimeout(function(){c.ctx.close().catch(function(){});},late);
  }
  function finish(c,err,why,other,d){                      /* `d` 는 관제소가 보낸 끝 줄. 없으면 이 화면이 스스로 그친 것이다 */
    if(C!==c)return;
    var mine=c.app||c.asking,loud=mine?parted(c,err,why,d):err==='lost'||!!d&&d.kept==='off'?'lost':'';
    var nap=c.napping;
    if(loud&&c.cid){if(nap)wake(c).then(function(){beep(c,loud);});else beep(c,loud);}      /* 마이크를 바꾸느라 재운 통로는 깨운 뒤에 낸다 */
    if(err==='lost'&&c.cid&&(!d||!c.idea))ghost=c.cid;
    if(mine&&c.cid&&(d||err!=='lost'))leftover('');        /* 망에 잃은 통화는 관제소가 아직 쥐고 있을 수 있다 */
    if((err==='mic'||err==='hold')&&c.cid)bye(c.cid);      /* 마이크를 못 연 화면이 통화를 붙들지 않는다 */
    c.lines.forEach(function(l){l.done=true;});
    if(err==='other'){                                     /* 다른 기기가 이어 간다 — 기다리던 말은 거기서 정해진다 */
      c.turns=c.turns.filter(function(t){
        if(!WAITS[t.s]&&t.s!=='held'&&t.s!=='hear'&&t.s!=='catch')return true;
        c.lines=c.lines.filter(function(l){return t.lines.indexOf(l.line)<0;});
      });
    }else stand(c,why===GONE);
    last={cid:c.cid,iid:c.iid,label:c.label,t0:c.t0,n_hand:c.n_hand,err:err,why:why||'',other:other||null,lines:c.lines,turns:c.turns,hold:c.hold,ended:Date.now()};
    if(c.idea){
      last.idea=true;last.n=c.n;last.finds=halt(c);last.from=c.from;last.seed=c.seed;last.rid=d&&d.idea||'';
      last.fin={why:d?d.why:err==='lost'?'net':err||'user',how:c.park?c.park.how:'',kept:d&&d.kept||'',secs:Math.max(0,Math.round(((c.parked||Date.now())-c.t0)/1000)),at:Date.now()};
      if(!d&&err!=='mic'&&c.cid&&c.lines.some(function(l){return l.who==='me'&&l.text;}))seek(last,0);
    }
    shut(c,loud?nap?1200:700:0);
    tell();
  }
  /* 끝 줄을 못 듣고 그친 아이디어 통화 — 관제소가 어디에 남겼는지를 뒤늦게 찾는다(「정리」가 그것을 쓴다). 먼저 끝내라고 한다: 그냥 이으면 관제소는 화면이 돌아온 줄 안다 */
  function seek(v,k){
    setTimeout(function(){
      if(last!==v||v.rid||C)return;
      put('/call/act/'+v.cid,JSON.stringify({name:'end',why:'net'}),8000,'application/json').then(function(r){
        if(r.status===410)return 'gone';
        return tail(v);
      }).catch(function(){return '';}).then(function(d){
        if(last!==v||d==='gone')return;
        if(d){v.rid=d.idea||'';v.fin.kept=d.kept||'';tell();}
        else if(k+1<FIND.length)seek(v,k+1);
      });
    },FIND[k]);
  }
  function tail(v){
    var ctl=new AbortController(),t=setTimeout(function(){ctl.abort();},8000);
    return fetch(base()+'/call/down/'+v.cid+'?after='+v.n,{headers:{'X-Watchdog-Token':token()},credentials:'same-origin',cache:'no-store',signal:ctl.signal}).then(function(r){
      if(r.status===410)return 'gone';
      if(!r.ok||!r.body)return '';
      var rd=r.body.getReader(),dec=new TextDecoder(),rest='';
      return (function next(){
        return rd.read().then(function(x){
          var l,i,d;
          if(x.done)return '';
          rest+=dec.decode(x.value,{stream:true});l=rest.split('\n');rest=l.pop();
          for(i=0;i<l.length;i++){try{d=JSON.parse(l[i]);}catch(e){d=null;}if(d&&d.t==='end'){ctl.abort();return d;}}
          return next();
        });
      })();
    }).then(function(x){clearTimeout(t);return x;},function(e){clearTimeout(t);throw e;});
  }
  function hang(c){
    var m=c.mic,cid=c.cid;
    if(c.idea&&cid&&m&&!c.paused){                         /* 아이디어 통화는 말한 것이 곧 남길 것이다 — 마지막 소리와 못 올린 조각을 올린 뒤에 끝낸다. 새로 거는 쪽이 `gone` 을 기다린다 */
      c.mic=null;c.last=true;
      gone=drain(m).then(function(){
        c.last=false;
        return Promise.all(c.q.splice(0).map(function(p){return put('/call/up/'+cid+'/'+p.seq,p.data,5000,'application/octet-stream').then(function(r){return r.text();}).catch(function(){});}));
      }).then(function(){return sayend(cid);});
    }else if(cid)bye(cid);
    finish(c,'','');
  }
  function end(){
    var c=C;
    if(!c)return;
    if(c.idea&&c.cid)leave(c,'');else hang(c);
  }

  /* ── 아이디어 통화의 끝내기와 10초 ── 마이크는 누른 자리에서 닫는다. 「통화를 끝냈다」고 보이는 동안 듣고 있으면 안 된다 */
  function leave(c,why){
    var m=c.mic,n=c.sound.line();
    if(c.ending||c.park)return;
    c.ending=Date.now();c.idle=c.voice=c.open=c.push=0;c.waking=false;c.mic=null;
    if(c.paused){c.paused=false;clearTimeout(c.nap);if(!why)c.ctx.resume().catch(function(){});}
    if(n)hush(c,n);
    if(c.app)letgo(c);
    clearTimeout(c.leaving);c.leaving=setTimeout(function(){if(C===c&&c.ending)finish(c,'lost','');},LEAVE);
    tell();
    (c.work=m?drain(m):Promise.resolve()).then(function(){if(C===c)act(c,'end',why?{why:why}:null);});
  }
  function park(c,d){
    var left=Math.max(0,d.left_ms||0);
    clearTimeout(c.leaving);clearTimeout(c.nap);
    if(!c.park){c.parked=Date.now()-Math.max(0,PARK-left);c.waking=false;}
    c.park={until:Date.now()+left,how:d.how||'tidy'};
    c.ending=c.idle=c.voice=c.open=c.push=0;c.paused=false;
    if(c.mic&&!c.waking){c.mic.close();c.mic=null;}
  }
  function unpark(c){
    if(!c.park)return;
    c.t0+=Date.now()-c.parked;c.park=null;c.parked=0;      /* 쉰 시간은 통화 시간이 아니다 */
    if(!c.waking&&!c.mic)again(c);
  }
  function resume(c){
    if(!c.park||c.waking)return Promise.resolve({ok:false,why:''});
    c.waking=true;c.ctx.resume().catch(function(){});
    tell();
    return act(c,'back').then(function(d){
      if(C!==c)return d;
      if(!d.ok){c.waking=false;tell();return d;}          /* 그새 10초가 지났다 — 끝 줄이 뒤따라온다 */
      unpark(c);again(c);
      return d;
    });
  }
  function mute(b){
    var c=C;
    b=!!b;
    if(!c||c.muted===b)return;
    if(c.app)utter(c,b?'mute':'unmute',[]);else beep(c,b?'mute':'unmute');
    flip(c,b);
  }
  function flip(c,b){
    c.muted=b;c.db=-99;c.voice=0;
    if(c.app)c.beeps[b?'unmute':'mute']=0;                          /* 답이 음 하나뿐이다 — 2초 안에 되돌린 것도 난다 */
    if(c.mic)c.mic.mute(b);
    c.barge.calm();c.sound.unduck();                       /* 줄여 둔 대답을 되돌릴 마이크 소리가 더 안 온다 */
    if(c.cid)act(c,b?'mute':'unmute',c.paused?{paused:true}:null);
    tell();
  }

  /* ── 화면이 가려진 폰 ── 뒤로 간 브라우저의 마이크는 언제 멎을지 모른다. 멎은 채 「듣는 중」이라 하지 않고 서 두고, 사람이 돌아와 누르면 잇는다.
     긴 응답은 열어 둔다 — 관제소는 30초 동안 아무것도 안 닿은 통화를 끝낸다. */
  function pause(c,by){                                    /* by: hidden 화면이 가려졌다 · sound 누름 없이는 소리를 못 연다 */
    if(c.paused||!c.cid||c.park||c.ending)return;
    c.paused=true;c.by=by;c.napped=Date.now();c.waking=false;
    if(c.mic){c.mic.close();c.mic=null;}
    /* 가려져 멎은 것도 귀로 안다 — 조용하면 듣고 있는 것과 안 갈린다. 소리가 나갈 만큼만 늦게 재운다 */
    if(by==='hidden'){
      beep(c,'rest');
      c.asleep=setTimeout(function(){c.asleep=0;if(C===c&&c.paused)c.ctx.suspend().catch(function(){});},REST_MS);
    }else c.ctx.suspend().catch(function(){});
    act(c,'mute',{paused:true});
    c.nap=setTimeout(function(){if(C===c&&c.paused)over(c);},PAUSE);
    tell();
  }
  function over(c){if(c.idea)leave(c,'hidden');else end();}      /* 멎은 채 2분이 지났다 */
  function again(c){
    if(c.app){goon(c,'link');return;}
    c.paused=false;clearTimeout(c.nap);clearTimeout(c.asleep);c.asleep=0;c.waking=c.idea;
    c.ctx.resume().catch(function(){});
    tell();
    open(c).then(function(){
      if(C===c){
        act(c,quiet(c).name);
        if(c.waking){c.waking=false;beep(c,'link');tell();}
      }
      awake(c);
    },function(){finish(c,'mic','');});
  }
  document.addEventListener('visibilitychange',function(){
    var c=C;
    if(!c)return;
    if(hidden()){if(c.app)covered(c);else if(phone())pause(c,'hidden');return;}
    if(!c.app&&c.paused&&Date.now()-c.napped>PAUSE){over(c);return;}
    if(!c.paused&&!c.park){awake(c);if(c.ctx.state!=='running'&&!c.napping)c.ctx.resume().catch(function(){});}
    if(c.ctl&&Date.now()-c.seen>SILENT)c.ctl.abort();     /* 잠든 사이 조용히 죽은 연결 */
    else hurry(c);
  });
  window.addEventListener('online',function(){if(C)hurry(C);});

  /* ── 앱이 쥔 통화 ── 걸기의 앞(`card`·`enter`·`claim`) 말고는 `c.app` 일 때만 불린다. 마이크를 여는 길은 `reopen` 하나이고, 열린 뒤에 할 말은 `c.owed` 에 적어 두었다가 `ready` 가 한다 */
  function prefs(){return B&&B.now()||{};}
  function card(c,o){
    o=o||{};
    return {kind:c.idea?'idea':o.kind||'issue',iid:c.iid,who:o.who||'아르고',title:o.title||c.label,path:o.path||(c.idea?base()+'/thoughts/call':base()+'/issues/'+c.iid+'/talk')};
  }
  /* 걸기의 앞 — 앱이 있으면 누름 안에서 먼저 묻고, 답을 들은 뒤 마이크를 연다. 마이크 허용이 없다고 하면 여기서 열어 허용을 받고 한 번 더 묻는다 */
  function enter(c){
    if(!B||!B.has())return open(c);
    return claim(c,false).then(function(why){
      if(C!==c)return;
      if(c.app)return reopen(c);
      return open(c).then(function(){if(C===c&&why==='mic')return claim(c,false);});
    });
  }
  function claim(c,again){
    c.asking=true;
    return B.ask(Object.assign({again:again},c.card)).then(function(r){
      if(C!==c)return '';
      c.asking=false;c.app=r.ok;c.permit=r.why==='mic'&&!again&&!c.permit;      /* 처음의 `mic` 만 다시 묻는다(`enter`) */
      if(r.ok){
        c.pref=prefs().mic;c.plug=prefs().ear;c.facea='';
        knock(c);
        if(c.mic)opened(c,'ear',c.mic.at||'ear');
      }else{
        if(again)leftover('');
        if(REFUSED[r.why])finish(c,'hold',REFUSED[r.why]);
      }
      tell();
      return r.why||'';
    });
  }
  function knock(c){c.knock=setTimeout(function(){if(C===c){B.say('beat');knock(c);}},BEAT);}
  /* 통화가 섰다 — 들리지 않는 소리를 깔고, 낼 말을 뒤에서 받는다. 엔진이 식어 있으면 45초까지 걸려 기다리지 않는다. 못 받으면 음만 난다 */
  function settle(c){
    c.floor=A.floor(c.ctx);c.at_at=Date.now();
    fetch(base()+'/call/words',{headers:{'X-Watchdog-Token':token()},credentials:'same-origin',cache:'no-store'}).then(function(r){return r.ok?json(r):{};}).then(function(d){
      Object.keys(d).forEach(function(k){if(C===c)A.decode(c.ctx,d[k]).then(function(f){c.words[k]=f;},function(){});});
    }).catch(function(){});
  }
  /* 앱이 알림에 그리는 얼굴 — 바뀔 때만. 멎은 까닭은 앱이 안다 */
  function asks(c){return !!c.wait&&c.wait.k==='ask';}
  function show(c){
    var o={s:c.ending||c.park?'ending':cutoff(c)?'relink':asks(c)?'mine':'on',muted:c.muted,hand:c.n_hand},k=JSON.stringify(o);
    if(c.asking||c.facea===k)return;
    c.facea=k;B.say('face',o);
  }

  /* 음 하나와 말들을 낸다. 말이 있으면 대답의 줄에 끼운다 — 한 번에 한 목소리만 난다. 음뿐이면 바로 낸다(눌렀다는 답은 늦으면 안 된다). 줄이 서 있으면 그것도 끼워 풀릴 때 낸다 */
  function utter(c,k,says){
    var bufs=says.map(function(w){return c.words[w];}).filter(Boolean),run=c.ctx.state==='running'?null:c.ctx.resume().catch(function(){});
    if(bufs.length||c.sound.held()&&!c.paused)c.sound.aside(k&&fresh(c,k)?k:'',bufs);
    else if(!k)return;
    else if(run)run.then(function(){if(C===c)beep(c,k);});
    else beep(c,k);
  }
  function joined(c){utter(c,'link',['back']);}
  /* 끊김과 이어짐을 한 번씩만 말한다 — 상태가 바뀔 때마다 여기서 본다. 내려받기의 첫 끊김은 0.3초에 붙곤 하므로 둘째부터고, 올리기만 막힌 것은 `relink` 로 보이는 때부터다.
     이어졌다는 말은 줄이 오고 올리기도 풀린 채 PROOF 를 버틴 뒤다: 머리나 첫 줄만 주고 끊는 길에서 두 마디를 되풀이하지 않는다 */
  function wire(c){
    var left;
    clearTimeout(c.proof);c.proof=0;
    if(cutoff(c)){c.spoke=false;if(!c.broke||c.tries>1)waitup(c);return;}
    if(!c.said||c.since||c.stuck)return;
    left=Math.max(c.born,c.healed)+PROOF-Date.now();
    if(left>0){c.proof=setTimeout(function(){c.proof=0;if(C===c)wire(c);},left);return;}
    c.said=false;c.tries=0;
    if(!c.spoke&&!c.sound.busy())rejoined(c);      /* 그사이 대답이 나기 시작했다 — 대답이 이어졌다는 말이고, 두 목소리가 겹치면 못 알아듣는다 */
  }
  /* 다시 잇기가 길어진다 — 한 번만 말한다. 멎었거나 마이크를 여는 중이면 그 뒤로 미룬다 */
  function waitup(c){
    if(c.said||c.paused||c.ending||c.park||c.reop)return;
    c.said=true;utter(c,'rest',['cut']);
  }
  function rejoined(c){
    if(c.paused||c.ending||c.park)return;
    if(c.reop)c.owed.back=true;else joined(c);
  }
  /* 지금 상태를 한 번 알린다. 말을 못 받았으면 음으로 갈음한다 */
  function report(c){
    if(asks(c))utter(c,c.words.card?'':'tick',['card']);
    else if(c.muted)utter(c,'mute',[]);
    else utter(c,'tick',[]);
  }
  function still(c){return !c.cid||c.paused||!!c.ending||!!c.park||!!c.reop||c.sound.held()||cutoff(c);}      /* 상태를 알릴 때가 아니다 */
  function covered(c){                                     /* 화면이 가려졌다 */
    if(!still(c)&&c.sound.line()===null)report(c);
    minute(c);
  }
  /* 가려진 채 ALIVE 동안 조용하면 한 번 — 상태가 바뀔 때마다 여기서 다시 건다. 내 말이 막 끝난 숨 사이에는 안 낸다(CALM).
     음소거의 소리가 나는 동안은 그것이 산 표시라 쉰다. 내 차례라는 말은 그래도 한다 */
  function minute(c){
    var now=Date.now(),s,left;
    clearTimeout(c.pip);c.pip=0;
    if(!hidden()||prefs().alive===false||c.idea&&c.cue!=='off'||still(c))return;
    s=face(c);
    if(c.voice||c.open||s==='think'||s==='speak'||c.tune.due||c.low.due&&!asks(c)||c.sound.line()!==null||c.sound.saying()){c.stir=now;return;}
    left=Math.max(c.loud+ALIVE,c.stir+CALM)-now;
    if(left<=0){report(c);left=c.loud+ALIVE-now;}
    c.pip=setTimeout(function(){c.pip=0;if(C===c)minute(c);},left);
  }

  /* 마이크 자리 — 고른 것, 없으면 앱 설정의 것. 이어폰이 없으면 스피커를 고른 때 말고는 브라우저에 맡긴다 */
  function want(c){return prefs().ear?c.mine||prefs().mic||'ear':c.mine==='speaker'?'speaker':undefined;}
  /* 마이크가 열렸다. 앱에 먼저 말한다 — 늦으면 앱이 길의 바뀜을 터치로 센다 */
  function opened(c,asked,got){
    var at=prefs().ear?got||'ear':'speaker',p=c.picking,now=Date.now();
    B.say('mic',{at:at});
    if(at!==c.at||p)c.at_at=now;
    c.at=at;c.tried=at===(asked||'speaker')?'':asked;c.picking='';
    if(p&&at!==p){c.at_no=now;c.mine=c.sure;c.owed.link=false;c.owed.mum=true;return;}
    c.sure=c.mine;
    if(p)chosen(c,p);
  }
  function chosen(c,p){                                    /* 고른 대로 됐다 — 스피커는 이 통화만의 것이라 앱이 안 적는다 */
    c.sure=c.mine;c.picking='';c.at_no=0;c.at_at=Date.now();
    if(p!=='speaker')B.say('pick',{mic:p});
  }
  /* 소리 길 — 이어폰 마이크를 쓰는데 앱이 듣는 장치가 이어폰이 아니라고 했나(`bent`). 첫 마이크를 여는 동안은 청한 자리로 본다. 마이크를 닫아 둔 때(멎음, 끝낸 뒤, 새로 고쳐 앱의 답을 기다리는 동안)에는 통화 길을 안 쓴다.
     `astray` 는 지금 내면 폰으로 샐 수 있나다: 길을 모르는 앱이면 마이크를 여는 동안이 그렇다 */
  function eared(c){return c.app&&!!prefs().ear&&(c.at||want(c))==='ear'&&!c.lax&&!c.asking&&!c.paused&&!c.ending&&!c.park;}
  function bent(c){return eared(c)&&prefs().way===false;}
  function astray(c){return bent(c)||!!c.reop&&typeof prefs().way!=='boolean'&&eared(c);}
  /* 상태가 바뀔 때마다 길을 본다. 어긋나면 그 자리에서 줄을 세우고, 돌아오면 푼다 — 어긋난 지 TAPPED 까지는 기다린다: 그 안에 터치가 오면 그 답이 하던 말보다 먼저다.
     마이크를 여는 중이면 푸는 것은 `ready` 다. WAY 가 지나도 안 돌아오면 그냥 내고, 한 번 돌아올 때까지는 더 안 막는다(`lax`) */
  function path(c){
    var b;
    if(prefs().way)c.lax=false;
    b=bent(c);
    if(c.reop){
      if(b)c.sound.hold(true,true);else if(c.path&&!astray(c))ready(c);
      return;
    }
    if(b===c.stray)return;
    c.stray=b;clearTimeout(c.path);
    if(b){c.bent=Date.now();c.sound.hold(true,true);c.path=setTimeout(function(){c.path=0;c.lax=true;tell();},WAY);}
    else c.path=setTimeout(function(){c.path=0;c.sound.hold(false);tell();},Math.max(0,c.bent+TAPPED-Date.now()));
  }
  function unpath(c){clearTimeout(c.path);c.path=0;c.stray=false;}
  /* 쥔 마이크를 닫고 다시 연다 → 마이크가 열리거나 그만둔 약속(소리 길은 안 기다린다 — 걸기가 이 뒤를 잇는다). `o.nap` 은 통로를 잠깐 재운다(자리를 바꿀 때 — 안 재우면 소리가 옛 길로 나간다), `o.on` 은 나던 대답을 안 세운다.
     또 부르면 앞의 것은 그 자리에서 그만둔다 */
  function reopen(c,o){
    var no=++c.opens,m=c.mic,at=want(c);
    function mine(){return C===c&&no===c.opens;}
    wake(c);
    unpath(c);
    c.mic=null;c.reop=no;c.lax=false;
    if(!o||!o.on||bent(c))c.sound.hold(true,true);
    return c.work=(m?drain(m):Promise.resolve()).then(function(){
      if(!mine()||!o||!o.nap)return;
      c.napping=true;c.ctx.suspend().catch(function(){});
      return new Promise(function(ok){c.sleep=setTimeout(ok,NAP);});
    }).then(function(){return mine()?open(c,at,no):false;}).then(function(ok){
      if(!ok||!mine())return;
      return wake(c).then(function(){if(mine())landed(c);});
    },function(){
      if(!mine())return;
      wake(c);
      if(!c.picking){finish(c,'mic','');return;}
      c.at_no=Date.now();c.mine=c.sure;c.picking='';c.owed.link=false;
      return reopen(c);
    });
  }
  function wake(c){
    if(!c.napping)return Promise.resolve();
    c.napping=false;return c.ctx.resume().catch(function(){});
  }
  /* 마이크가 열렸다 — 듣는 것은 바로 잇고, 소리는 길이 이어폰에 설 때까지 미룬다. `c.reop` 은 그때까지 선다 */
  function landed(c){
    c.waking=false;
    if(c.owed.on){c.owed.on=false;act(c,quiet(c).name);awake(c);}
    if(astray(c)){c.path=setTimeout(function(){c.lax=true;ready(c);},bent(c)?WAY:BLIND);tell();}
    else ready(c);
  }
  function ready(c){
    var o=c.owed;
    unpath(c);
    c.reop=0;c.owed={};c.knew=[];
    if(o.back){if(cutoff(c))waitup(c);else if(!c.said)joined(c);}      /* 끊겼다고 말해 둔 것이면 이어졌다는 말은 `wire` 가 한다 */
    else if(o.tap)o.tap();
    else if(o.link)utter(c,'link',[]);
    c.sound.hold(false);                                   /* 답이 먼저, 하던 말이 뒤다 */
    tell();
    follow(c,o.mum);
  }
  /* 앱의 설정이나 이어폰이 바뀌어 자리가 어긋났으면 옮긴다. 새로 고친 뒤 앱의 답(`up`)을 기다리는 동안에는 마이크를 안 건드린다 — 녹음 중일 수 있다. 한 번 안 된 자리(`tried`)는 또 두드리지 않는다 */
  function follow(c,mum){
    var w=want(c);
    if(!c.cid||c.asking||!prefs().ear||c.paused||c.ending||c.park||c.reop||w===c.at||w===c.tried)return;
    c.owed.link=!mum;reopen(c,{nap:true});
  }
  function pick(at){
    var c=C;
    if(!c||!c.app||WHERE.indexOf(at)<0||c.ending||c.park||at!=='speaker'&&!prefs().ear)return;
    c.mine=c.picking=at;
    if(at==='speaker'&&c.holds.indexOf('ear')>=0)free(c,'ear');      /* 「스피커로」 — 이어폰을 더 기다리지 않는다. 뒤따라 오는 `free` 는 빈 말이 된다 */
    else if(!c.paused){
      if(at===c.at&&!c.reop)chosen(c,at);
      else{c.owed.link=true;reopen(c,{nap:true});}
    }
    tell();
  }

  /* 멎기와 잇기 — 까닭은 쌓이고 다 풀려야 잇는다 */
  function letgo(c){c.opens++;c.reop=0;c.owed={};unpath(c);if(!c.holds.length)c.sound.hold(false);return wake(c);}
  function freeze(c){
    var m=c.mic;
    letgo(c);
    c.paused=true;c.by='';c.waking=false;c.voice=0;c.db=-99;c.mic=null;
    if(m)m.close();
    c.sound.hold(true);c.barge.calm();
    act(c,'mute',{paused:true});
  }
  function rank(c){
    var k=TOPS.filter(function(x){return c.holds.indexOf(x)>=0;})[0]||'';
    if(k!==c.top){c.top=k;c.top_at=k?Date.now():0;}
  }
  function hold(c,by){
    var off;
    if(TOPS.indexOf(by)<0)return;
    if(c.holds.indexOf(by)<0)c.holds.push(by);
    rank(c);
    if(!c.paused&&!c.ending&&!c.park){
      off=bent(c);freeze(c);
      if(by!=='ear'&&!off&&c.knew.indexOf(by)<0)utter(c,'rest',[]);      /* 새로 고치기 전에 이미 멎어 있던 것이면 또 내지 않는다 */
    }else{unpath(c);c.sound.hold(true);}      /* 끝내는 중이거나 끝낸 뒤 10초 — 길이 돌아와 줄을 풀려던 시계가 멎은 동안 풀지 않게 */
    /* 열던 마이크가 있으면 그것이 닫힌 뒤에 답한다 — 녹음기가 이 말을 듣고 마이크를 연다 */
    c.work.then(function(){if(C===c&&c.holds.indexOf(by)>=0)B.say('quiet',{by:by});});
    tell();
  }
  function free(c,by){
    var i=c.holds.indexOf(by);
    if(i<0)return;
    c.holds.splice(i,1);rank(c);
    if(c.holds.length){tell();return;}
    if(c.paused)goon(c,'back');else{c.sound.hold(false);tell();}      /* 끝낸 뒤 10초면 마이크는 안 열고 하는 말만 들린다 */
  }
  /* `how` 는 이어진 뒤에 낼 것 — back 음과 말(저절로 이어졌다), link 음만(사람이 눌렀다) */
  function goon(c,how){
    if(c.holds.length){freeze(c);tell();return;}
    c.paused=false;c.waking=c.idea;
    c.ctx.resume().catch(function(){});
    c.owed.on=c.owed[how]=true;
    reopen(c);tell();
  }

  /* 이어폰 터치 — 할 일은 그 자리에서 하고 답은 마이크가 선 뒤에 한다. 쪽이 스스로 마이크를 닫고 여는 중에 온 것은 터치가 아니다. `dup` 은 한 터치가 둘로 온 것이라 마이크만 다시 연다 */
  function tap(c,m){
    var say=null;
    if(c.paused||c.reop||c.ending||c.park)return;
    if(!m.dup)say=touch(c,prefs().touch);
    if(m.open){c.owed.tap=say;reopen(c);tell();}
    else if(say)say();
  }
  function touch(c,what){
    if(what==='mute'){
      flip(c,!c.muted);
      return function(){utter(c,c.muted?'mute':'unmute',[]);};
    }
    if(what!=='send')return null;
    if(!c.idea&&face(c)==='listen'&&!c.muted&&(c.voice||c.open)){push(c);return function(){utter(c,'tick',[]);};}
    if(c.sound.line()!==null||face(c)==='speak'){stop(c);return null;}      /* 대답이 멎는 것이 답이다 */
    return function(){if(cutoff(c)){c.said=true;utter(c,'rest',['cut']);}else report(c);};
  }

  /* 끝을 앱에 알린다 → 쪽이 낼 음. 모르는 끝(끊김)의 소리와 알림은 앱의 것이다 — 다른 통화가 끝난 뒤로 미룰 줄 안다 */
  function parted(c,err,why,d){
    var lost=!c.ending&&!c.park&&(d?!KNOWN[d.why]:err==='lost'||err==='engine'||err==='mic');
    if(c.dropped)return '';
    if(!c.cid){B.say('end',{how:'none'});return '';}
    if(!lost){B.say('end',{how:'over'});return 'over';}
    B.say('end',{how:'lost',text:d&&CUTS[d.why]||why||CUTS[err]||''});
    return '';
  }
  function dropped(c,text){                                /* 앱이 끊었다(이어폰 2분) — 답하지 않는다 */
    var cid=c.cid;
    c.dropped=true;finish(c,'lost',text);
    if(cid&&!c.idea){bye(cid);ghost='';leftover('');}
  }
  /* 앱이 이 대화에 걸라고 한다 — 보이는 쪽의 통화 단추를 누른 것과 같다. 단추가 없는 쪽이면 버린다 */
  function dial(){
    var F=window.WDCallFront()||window,r=F.document.querySelector('#sessionchat');
    if(C)return;
    if(r&&r.tkCall&&r.tkCall.toggle)r.tkCall.toggle();else if(F.wdIdeaPage)F.wdIdeaPage.go();
  }
  function told(c,m){
    if(m.t==='hold')hold(c,m.by);
    else if(m.t==='free')free(c,m.by);
    else if(m.t==='tap')tap(c,m);
    else if(m.t==='way')tell();                            /* 값은 `prefs()` 에 들었다 — `path` 가 본다 */
    else if(m.t==='set'){
      if(c.asking)return;                                  /* `up` 이 같은 칸을 준다 */
      if(m.mic!==c.pref||m.ear!==c.plug)c.tried='';
      if(m.mic!==c.pref&&!c.picking&&c.mine!=='speaker')c.mine=c.sure='';      /* 앱 설정이 바뀌었다 — 이 통화도 따른다. 스피커는 이 통화만의 것이라 남는다 */
      c.pref=m.mic;c.plug=m.ear;
      follow(c);tell();
    }
    else if(m.what==='mute')mute(!c.muted);
    else if(m.what==='end')end();
    else if(m.what==='speaker')pick('speaker');
    else if(m.what==='drop')dropped(c,m.text||'');
  }
  if(B)B.on(function(m){
    if(m.t==='dial')dial();
    /* 통화 중인 알림이나, 통화 중에 누른 다른 알림 — 통화가 막 끝났어도 누른 쪽으로 간다(web/callbar.js) */
    else if(m.t==='do'&&m.what==='open'){if(window.wdCallBar)window.wdCallBar.open(m.path);}
    else if(C&&C.app)told(C,m);
    else if(m.t==='set')tell();      /* 통화가 없어도 걸기 전의 쪽은 설정이 온 것을 안다 */
  });

  /* ── 떠나고 돌아오기 ── */
  function cuts(c){var o={};c.lines.forEach(function(l){if(l.upto!==null)o[l.line]=l.upto;});return o;}
  function whens(c){var o={};c.turns.forEach(function(t){o[t.line]=[t.s,t.when];});return o;}
  function ats(c){var o={};c.lines.forEach(function(l){o[l.line]=l.at;});return o;}
  window.addEventListener('pagehide',function(){
    var c=C;
    if(!c)return;
    if(c.cid)try{
      sessionStorage.setItem(key(),JSON.stringify({cid:c.cid,iid:c.iid,label:c.label,t0:c.t0,muted:c.muted,seq:c.seq,n:c.n,played:c.played,still:c.still,deaf:c.deaf,deaf2:c.deaf2,cuts:cuts(c),ats:ats(c),whens:whens(c),hold:c.hold,
        idea:c.idea,cue:c.cue,keep:c.keep,from:c.from,park:c.park,parked:c.parked,left:Date.now(),app:c.app,mum:c.mum,card:c.card,holds:c.holds,mine:c.sure}));
    }catch(x){}
    else if(c.app||c.asking)B.say('end',{how:'none'});      /* 걸다 만 것 — 새 문서는 이을 통화가 없다 */
    /* 쪽을 닫거나 새로 고친다 — 안 돌아오면 까닭이 망이 아니라 이것이다. 머리에 토큰이 들어 sendBeacon 은 못 쓰고, `put` 은 떠나는 쪽에서도 나간다(keepalive) */
    if(c.idea&&c.cid)put('/call/act/'+c.cid,JSON.stringify({name:'leaving'}),8000,'application/json').catch(function(){});
    last={iid:c.iid,idea:c.idea,label:c.label,err:'',why:'',other:null,lines:[],turns:[]};
    shut(c,0);
  });
  window.addEventListener('pageshow',function(e){if(e.persisted)back();});
  function back(){
    var k=null,c;
    if(C)return;
    try{k=JSON.parse(sessionStorage.getItem(key())||'null');sessionStorage.removeItem(key());}catch(x){}
    if(!k||!k.cid||!A||!A.can()||Date.now()-k.left>KEEP)return;
    c=C=make(k.iid,k.label);
    c.cid=k.cid;c.t0=k.t0;c.muted=!!k.muted;c.seq=k.seq;c.was=k.n;c.played=k.played;c.cuts=k.cuts||{};c.ats=k.ats||{};c.whens=k.whens||{};c.hold=k.hold>=0?k.hold:5000;c.s='listen';
    c.still=!!k.still;c.deaf=k.deaf||0;c.deaf2=k.deaf2||0;c.live=true;
    c.idea=!!k.idea;c.cue=k.cue||'every';c.keep=!!k.keep;c.from=k.from||'';c.mum=k.mum||'8';
    if(k.park&&k.park.until>Date.now()){c.park=k.park;c.parked=k.parked;}
    c.card=card(c,k.card);
    if(k.app&&B&&B.has()){                                 /* 앱이 쥔 통화였다 — 이어 달라고 먼저 말한다. 답이 올 때까지 대답은 세워 둔다 */
      c.app=true;c.mine=c.sure=k.mine||'';c.knew=k.holds||[];c.sound.hold(true);
      claim(c,true).then(function(){
        if(C!==c)return;
        if(!c.app){unheld(c);return;}
        settle(c);
        if(!c.paused&&!c.park){c.owed.on=true;reopen(c);}
      });
    }
    c.broke=true;c.since=k.left;grave(c);
    c.ctx.resume().catch(function(){});
    link(c);tell();
    if(c.from)recall(c);
    if(!c.app)listen(c);
  }
  function unheld(c){                                      /* 앱이 더는 안 쥔다 — 여느 통화로 잇는다 */
    c.holds=[];rank(c);c.sound.hold(false);
    if(c.since)grave(c);
    if(hidden()&&phone())pause(c,'hidden');else listen(c);
  }
  function listen(c){
    if(c.park)return;                                      /* 끝낸 뒤 10초다 — 「이어 하기」를 눌러야 마이크를 연다 */
    open(c).then(function(){
      if(C!==c)return;
      awake(c);
      /* 누름 없이 연 문서라 브라우저가 소리를 막을 수 있다 — 대답이 안 들리는 통화로 두지 않고 「이어 하기」를 세운다 */
      setTimeout(function(){if(C===c&&c.ctx.state!=='running')pause(c,'sound');},800);
    },function(){finish(c,'mic','');});
  }

  /* 이어 가는 글을 다시 받는다 — 못 받으면 그 글 없이 통화만 이어진다 */
  function recall(c){
    fetch(base()+'/call/now',{headers:{'X-Watchdog-Token':token()},credentials:'same-origin',cache:'no-store'}).then(json).then(function(d){
      if(d.idea&&d.seed&&d.seed.ref===c.from){c.seed=d.seed;if(C!==c&&last.cid===c.cid)last.seed=d.seed;tell();}
    }).catch(function(){});
  }

  window.wdCall={
    can:function(){return !!A&&A.can();},
    /* 누름 없이도 이 문서가 소리를 낼 수 있나 → 약속(참거짓). 막는 브라우저는 `resume` 을 끝내지 않아 잠깐만 기다린다. 걸 수 없는 기기면 참이다 — 까닭은 걸어야 나온다 */
    sounds:function(){
      var x;
      if(!A||!A.can())return Promise.resolve(true);
      try{x=A.context();}catch(e){return Promise.resolve(false);}
      return Promise.race([x.resume().catch(function(){}),new Promise(function(ok){setTimeout(ok,500);})]).then(function(){
        var ok=x.state==='running';
        x.close().catch(function(){});
        return ok;
      });
    },
    start:start,end:end,hang:function(){if(C)hang(C);return gone;},mute:mute,state:state,pick:pick,
    act:function(name,fields){
      var c=C;
      if(!c&&last.cid&&LATE[name])return late(last,name,fields||{});
      if(!c||!c.cid)return Promise.resolve({ok:false,why:''});
      if(name==='back')return c.idea?resume(c):Promise.resolve({ok:false,why:''});
      if(name==='ask')return c.idea&&hears(face(c))?push(c,'ask'):Promise.resolve({ok:false,why:''});
      if(c.idea&&NOIDEA[name])return Promise.resolve({ok:false,why:''});
      if(name==='end'){end();return Promise.resolve({ok:true,why:''});}
      if(name==='mute'||name==='unmute'){mute(name==='mute');return Promise.resolve({ok:true,why:''});}
      if(name==='send')return face(c)==='listen'&&!c.muted?push(c):Promise.resolve({ok:false,why:''});
      if(name==='stop')return stop(c,fields);
      return act(c,name,fields);
    },
    settle:function(){last.turns=last.turns.filter(function(t){return !WAITS[t.s];});},
    level:function(){return C&&!C.muted&&!C.paused?Math.max(0,Math.min(1,(C.db+60)/50)):0;},
    on:function(f){if(fns.indexOf(f)<0)fns.push(f);},
    off:function(f){var i=fns.indexOf(f);if(i>=0)fns.splice(i,1);}
  };
  if(document.querySelector('[data-token]')||document.readyState!=='loading')back();
  else document.addEventListener('DOMContentLoaded',back);
})();
