/* 화면 ↔ 앱 다리(이슈 #20594 판 1) — 관제소 앱이 WebView 로 이 화면을 열면 맨 위 창에 `window.wdNative = {v: 1}` 을 심는다.
   앱이 아니면(`wdNative` 가 없으면) 아무것도 안 하고 전역도 안 만든다. 앱이면 둘을 한다.
   ① `window.wdAppLink()` — 앱이 부르면 `POST /api/app/code`(머리 `X-Watchdog-Token`)로 폰 잇기 코드를 받아
      `{wd:1, name:"code", code}` 를 앱에 보낸다. 실패면 `{wd:1, name:"code", error:"token"|"net"|"server"}` 다.
      referrer 도 credentials 도 안 건드린다 — 팀 서버 중계(`/c/<login>/`)가 Referer 없는 같은 출처 POST 를 거절한다.
      앱은 맨 위 창만 부르므로 맨 위 문서에만 선다.
   ② 빠른 액션 「어디서나」 끝의 「앱 설정」 칸(`[data-app-settings]`, 처음엔 `hidden`)을 세우고, 누르면 `{wd:1, name:"settings"}` 를 보낸다.
   맨 위 문서는 셋이다 — 보통 화면(셸 번들), 폰 단계 껍데기(`stageshell`)와 데스크톱 셸(`desk`)은 이 파일을 따로 싣는다. 껍데기의 빠른 액션은
   칸(iframe) 문서가 그리므로, 칸 문서도 맨 위 창의 `wdNative` 와 다리를 쓴다. 맨 위가 다른 출처면 읽을 때 던지고, 그때는 앱이 아닌 것으로 본다.
   칸이 아직 안 그려졌거나 앱이 주입을 늦게 하면 문서가 다 읽힌 뒤에 한 번 더 본다. */
(function(){
  var T=window.top,cell=null;
  function app(){try{var n=T.wdNative;return !!n&&n.v===1;}catch(e){return false;}}
  function bridge(){try{var r=T.ReactNativeWebView;return r&&r.postMessage?r:null;}catch(e){return null;}}
  function post(o){
    var r=bridge();
    if(!r)return;
    o.wd=1;
    try{r.postMessage(JSON.stringify(o));}catch(e){}
  }
  function link(){
    if(!bridge())return Promise.resolve();
    var el=document.querySelector('[data-token]'),tok=el&&el.getAttribute('data-token');
    if(!tok){post({name:'code',error:'token'});return Promise.resolve();}
    return fetch((window.WD_BASE||'')+'/api/app/code',{method:'POST',headers:{'X-Watchdog-Token':tok}})
      .then(function(r){
        if(r.status===403){post({name:'code',error:'token'});return;}
        if(!r.ok){post({name:'code',error:'server'});return;}
        return r.json().then(function(d){
          if(d&&typeof d.code==='string'&&d.code)post({name:'code',code:d.code});
          else post({name:'code',error:'server'});
        },function(){post({name:'code',error:'server'});});
      },function(){post({name:'code',error:'net'});});
  }
  function start(){
    if(!app())return;
    if(T===window)window.wdAppLink=link;
    if(cell||!(cell=document.querySelector('[data-app-settings]')))return;
    cell.hidden=false;
    cell.addEventListener('click',function(e){e.preventDefault();post({name:'settings'});});
  }
  start();
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start);
})();
