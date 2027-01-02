/* 관제소 앱과 말하는 다리(이슈 #20871) — `window.WDCallApp`. 통화가 무엇인지는 모른다. 그것은 web/call.js 가 안다.
   앱(WebView)이 `window.wdCallApp` 을 심는다: 쪽은 `postMessage(글)` 로 보내고 `onmessage` 의 `.data` 로 받는다. 글은 JSON 객체 하나이고 갈래는 `t` 다.
   깨진 글과 모르는 `t` 는 버린다. 앱은 맨 위 문서의 말만 듣는다. 데스크톱, 폰 Chrome, 옛 앱에는 다리가 없고 칸 문서도 마찬가지라 아무것도 하지 않는다. */
(function(){
  if(window.WDCallApp)return;
  var LATE=30000,KINDS=['set','hold','free','tap','do','dial','way'],last=null,asks=[],heard=[];
  function has(){var b=window.wdCallApp;return !!(b&&b.postMessage&&window.parent===window);}
  function say(t,o){
    if(!has())return;
    var m={t:t},k;
    for(k in o)if(k!=='t')m[k]=o[k];
    try{window.wdCallApp.postMessage(JSON.stringify(m));}catch(x){}
  }
  /* 설정 셋, 이어폰 이름, 듣는 장치가 이어폰인가(`way` — 옛 앱과 안드로이드 11 은 칸이 없다) — 모르는 칸은 버린다 */
  function keep(m){last={mic:m.mic,touch:m.touch,alive:m.alive,ear:m.ear,way:m.way};}
  /* 앱은 `ask` 마다 `up` 이나 `no` 하나를 차례로 답한다. LATE 안에 답이 없으면 쪽은 앱이 안 쥔 통화로 건다 — 앱이 늦게 서면 산 표시가 없어 거짓 「끊김」이 나므로
     그 자리에서 `end none` 을 보낸다(말은 차례로 닿는다). 늦게 온 답은 기다리는 `ask` 가 없으면 버려진다 */
  function answer(r){var a=asks.shift();if(a){clearTimeout(a.t);a.done(r);}}
  function ask(o){
    if(!has())return Promise.resolve({ok:false,why:'old'});
    return new Promise(function(done){
      var a={done:done};
      a.t=setTimeout(function(){asks.splice(asks.indexOf(a),1);say('end',{how:'none'});done({ok:false,why:'late'});},LATE);
      asks.push(a);
      say('ask',o);
    });
  }
  function hear(e){
    var m;
    try{m=JSON.parse(e.data);}catch(x){return;}
    if(!m)return;
    if(m.t==='up'){keep(m);answer({ok:true,mic:m.mic,touch:m.touch,alive:m.alive,ear:m.ear});return;}
    if(m.t==='no'){answer({ok:false,why:m.why});return;}
    if(KINDS.indexOf(m.t)<0)return;
    if(m.t==='set')keep(m);else if(m.t==='way'&&last)last.way=m.ear;
    heard.forEach(function(f){try{f(m);}catch(x){}});
  }
  window.WDCallApp={has:has,now:function(){return last;},ask:ask,say:say,on:function(fn){heard.push(fn);}};
  if(has()){window.wdCallApp.onmessage=hear;say('hi',{v:1});}
})();
