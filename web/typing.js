/* 글 쓰는 중 신호(이슈 #20877 설계 4절) — 글 칸에 글자가 들어오면 `GET /fresh?typing=1` 을 20초에 한 번까지 보낸다. 콘솔은 때 하나만 적고
   (`typingmark.py`), 새 버전을 저절로 까는 일이 그때부터 10분 동안 미뤄진다. 글, 이슈 번호, 사람 이름은 싣지 않는다.
   셸 번들과, 번들을 안 싣는 셸 문서 둘(`desk`·`stageshell`)과 공유 화면(`share_page`)에 선다. 통화(call.js)와 음성 녹음(talkrec.js)은 도는 동안 `window.wdTyping()` 을 부른다. */
(function(){
  if(window.wdTyping)return;
  var GAP_MS=20000,last=null;
  var NOTEXT={checkbox:1,radio:1,range:1,file:1,color:1,button:1,submit:1,reset:1,image:1,hidden:1};   /* 글을 받지 않는 input */

  window.wdTyping=function(){
    var now=Date.now();
    if(last!==null&&now>=last&&now-last<GAP_MS)return;
    last=now;
    try{
      var p=fetch((window.WD_BASE||'')+'/fresh?typing=1',{cache:'no-store',credentials:'same-origin'});
      if(p&&p.catch)p.catch(function(){});                 /* 답도 실패도 버린다 — 다음 글자가 다시 보낸다 */
    }catch(e){}
  };

  function writes(t){
    if(!t)return false;
    if(t.isContentEditable||t.tagName==='TEXTAREA')return true;
    return t.tagName==='INPUT'&&!NOTEXT[String(t.type||'').toLowerCase()];
  }
  /* 잡기 단계 — 화면 스크립트가 `input` 을 멈춰 세워도 듣는다 */
  document.addEventListener('input',function(e){if(writes(e.target))window.wdTyping();},true);
})();
