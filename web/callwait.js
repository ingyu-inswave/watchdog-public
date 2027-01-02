/* 맡긴 일을 기다리는 동안과 찾아보는 동안, 앱이 쥔 통화가 멎은 동안의 낱말(이슈 #20871) — `window.WDCallWait`. 통화 줄(web/talkcall.js)과 통화 띠(web/callbar.js)가 이 표 하나를 읽고, 통화(web/call.js)가 대기음을
   낼 때인지를 여기에 묻는다. DOM 도 시계도 모른다. 글의 정본은 specs/2026-12-31-voice-call-20871-mockups/waiting/decisions.md 의 상태표이고, 목소리의 글은
   `plugins/call/call_wait.py` 가 쥔다 — 한쪽의 낱말을 바꾸면 다른 쪽도 바꾼다(귀와 눈이 같은 말을 해야 한다).

     show(w, o) → 보일 것 {k, mark, icon, word, sub, tone, time, n, live, say}, 기다리는 것이 없으면 null. `w` 는 `wdCall.state().wait`, `o` = {now, muted}
     seek(l, o) → 찾아보는 중의 같은 꼴. `l` 은 `wdCall.state().look`, `o` 는 위와 같다
     bar(v)     → 통화 띠의 한 줄. 낱말, 활동, 시간, 건수 차례라 좁으면 뒤부터 잘린다
     held(st, now) → 앱이 쥔 통화가 멎었거나 다시 잇는 중의 꼴 {k, icon, word, sub, tone}, 아니면 null. `st` 는 `wdCall.state()`
     mic(st, now)  → 걸거나 바꾼 뒤 4초의 둘째 줄(「이어폰 마이크」, 못 바꿨으면 「못 바꿨다」), 아니면 빈 글.
                  이 둘의 정본은 specs/2026-12-31-voice-call-20871-mockups/background/decisions.md 의 상태표 「통화 줄」 칸이다
     rings(w, o)→ 대기음을 낼 때인가. `o` = {s 통화의 지금, voice, words, busy 대답이나 쪽의 말이 나거나 곧 난다, look 찾는 것이나 늦는 대답}.
                  듣는 동안은 `w` 의, 생각하는 동안은 `look` 의 것이다 */
(function(){
  if(window.WDCallWait)return;
  var TOLD=4000,LONG=600;      /* 맡긴 바로 뒤 「말해도 듣는다」가 서 있기(ms) · 이만큼부터는 분만 적는다(초 — 폭 320 에 네 자리가 안 든다) */
  /* k → [표지, 첫 줄, 둘째 줄, 색]. 표지 `dot` 은 살아 있는 상태 점, `open` 은 빈 고리, 나머지는 그림 이름이다. 색은 ok 기다리면 된다 · me 내가 누른다 · bad 기다려도 안 온다 · none 모른다 */
  var SHOW={queue:['dot','시작하는 중','하던 일 끝내는 중','ok'],wake:['dot','시작하는 중','준비하는 중','ok'],work:['dot','확인 중','생각하는 중','ok'],
    ask:['rule','내 차례','카드를 누른다','me'],ended:['stop_circle','일이 멈췄다','다시 맡기면 된다','bad'],limit:['stop_circle','일이 멈췄다','계정 한도','bad'],
    fail:['stop_circle','일이 멈췄다','시작하지 못했다','bad'],halt:['stop_circle','일이 멈췄다','내가 멈췄다','none'],unk:['open','상태 모름','다시 알아보는 중','none'],
    done:['check_circle','답이 나왔다','곧 말한다','ok']};
  var DEAF='내 말이 안 들린다',HEARS='말해도 듣는다';

  function gone(ms){
    var s=Math.max(0,Math.floor(ms/1000));
    return s<LONG?Math.floor(s/60)+':'+('0'+s%60).slice(-2):Math.floor(s/60)+'분';
  }
  function show(w,o){
    var d=w&&SHOW.hasOwnProperty(w.k)?SHOW[w.k]:null,live,ms,sub;
    if(!d)return null;
    live=d[0]==='dot';ms=o.now-w.at;
    /* 음소거는 기다리면 되는 때에만 둘째 줄을 가져간다 — 나머지는 둘째 줄이 내가 할 일이다 */
    sub=live&&o.muted?DEAF:live&&ms<TOLD?HEARS:w.what||d[2];
    return {k:w.k,mark:live?'dot':d[0]==='open'?'open':'',icon:live||d[0]==='open'?'':d[0],word:d[1],sub:sub,tone:d[3],time:live?gone(ms):'',n:live&&w.n>1?w.n:0,live:live,
      /* 읽어 주는 글에는 시간도 활동도 없다 — 첫 줄이 바뀔 때만 읽는다 */
      say:d[1]+'. '+(live?o.muted?DEAF:HEARS:sub)};
  }
  /* 무엇을 보는지가 처음부터 선다 — 기다림의 「말해도 듣는다」(TOLD)로 덮지 않는다. 보는 것은 몇 초 만에 바뀐다 */
  function seek(l,o){
    var w='찾아보는 중';
    return {k:'look',mark:'dot',icon:'',word:w,sub:o.muted?DEAF:l.what,tone:'ok',time:gone(o.now-l.at),n:0,live:true,say:w+'. '+(o.muted?DEAF:HEARS)};
  }
  /* 까닭 → [첫 줄, 둘째 줄]. 둘째 줄이 비면 2분까지 센다 — 언제 풀릴지 모르는 까닭이다 */
  var HELD={phone:['잠시 멎었다','다른 통화 중'],rec:['잠시 멎었다','녹음 중'],ear:['이어폰 끊김','']};
  function until(from,now){return gone(now-(from||now))+' · 2분까지';}
  function held(st,now){
    var h=st.app&&st.s==='paused'&&HELD.hasOwnProperty(st.hold)?HELD[st.hold]:null;
    if(h)return {k:st.hold,icon:'pause_circle',word:h[0],sub:h[1]||until(st.hold_at,now),tone:'warn'};
    return st.app&&st.s==='relink'?{k:'net',icon:'sync',word:'다시 잇는 중',sub:until(st.broke_at,now),tone:'bad'}:null;
  }
  var NAMED=4000;      /* 둘째 줄이 마이크를 말하는 동안(ms) */
  function mic(st,now){
    if(!st.app)return '';
    if(st.mic_no&&now-st.mic_no<NAMED)return '못 바꿨다';
    return st.ear&&st.mic&&now-st.mic_at<NAMED?st.mic==='ear'?'이어폰 마이크':'폰 마이크':'';
  }
  function bar(v){return [v.word,v.sub,v.time,v.n?'맡긴 일 '+v.n:''].filter(Boolean).join(' · ');}
  /* 음소거는 안 본다 — 시끄러워 음소거한 사람이야말로 오래 기다린다 */
  function rings(w,o){
    if(o.voice||o.words||o.busy)return false;
    if(o.s==='think')return !!(o.look&&o.look.tone);
    return !!(w&&w.tone&&SHOW.hasOwnProperty(w.k)&&SHOW[w.k][0]==='dot'&&o.s==='listen');
  }

  window.WDCallWait={show:show,seek:seek,bar:bar,held:held,mic:mic,rings:rings,gone:gone};
})();
