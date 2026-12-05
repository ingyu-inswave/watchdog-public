(function(){
  /* 머지 큐 행 펼침과 주소 조각(이슈 #2413 판 1) — 행(.mq-item 안 details.mq-det)을 펼치면 주소를 그 열쇠(#mq<id>,
     줄은 #lane-<키>)로 바꾸고(history.replaceState — 뒤로 가기 이력은 안 쌓는다), 닫으면 조각 없는 주소로 되돌린다.
     30초 meta refresh 와 「지금 처리」가 돌려보내는 /merge#mq<id> 는 그 주소로 다시 열리므로, 로드·hashchange 때
     주소 조각의 행을 펼친다. 조각 받기(merge_band.js)가 옛 열림을 이어 붙이며 연 행(_mpCarry)은 주소를 안 바꾼다 —
     펼친 행이 여럿이면 4초마다 주소가 이 행 저 행으로 뛰지 않게. 시트·판(판 2)이 오면 열쇠는 그대로 그쪽 선택이 된다. */
  if(window._mq)return;window._mq=1;
  var RE=/^(mq\d+|lane-[\w-]+)$/;
  function key(){
    var h=(location.hash||'').slice(1);
    try{h=decodeURIComponent(h)}catch(e){}
    return RE.test(h)?h:'';
  }
  function openHash(){
    var k=key();if(!k)return;
    var d=document.querySelector('details.mq-det[data-mpkeep="'+k+'"]');
    if(d&&!d.open)d.open=true;
  }
  document.addEventListener('toggle',function(e){
    var d=e.target;
    if(!d||!d.matches||!d.matches('details.mq-det'))return;
    if(d._mpCarry){d._mpCarry=0;return}
    var k=d.getAttribute('data-mpkeep');if(!k||!RE.test(k))return;
    if(d.open){if(key()!==k)history.replaceState(null,'','#'+k)}
    else if(key()===k)history.replaceState(null,'',location.pathname+location.search);
  },true);
  window.addEventListener('hashchange',openHash);
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',openHash);else openHash();
})();
