/* 비밀값 넣는 화면(이슈 #20726, `secret_page.py`) — 「보기」, 한 줄·여러 줄 칸 바꾸기, 줄 있는 글 붙여넣기, 되살아난 화면의 칸 비우기.
   친 값은 두 칸(DOM) 밖 어디에도 두지 않는다: 전역, 이력 상태, 저장소, 주소에 싣지 않는다. */
(function(){
  var f=document.getElementById('sec-put');
  if(!f)return;
  var one=document.getElementById('sec-one'),many=document.getElementById('sec-many');
  var eye=f.querySelector('[data-sec-eye]'),box=f.querySelector('[data-sec-many]');
  function show(on){
    one.type=on?'text':'password';
    many.classList.toggle('on',on);
    eye.setAttribute('aria-pressed',on?'true':'false');
    eye.textContent=on?'가리기':'보기';
  }
  /* 안 쓰는 칸은 비우고 잠근다 — 잠긴 칸은 폼에 실리지 않아 값이 하나만 간다 */
  function pick(lines){
    var on=lines?many:one,off=lines?one:many;
    off.value='';off.disabled=true;off.hidden=true;
    on.disabled=false;on.hidden=false;
    show(false);
  }
  function wipe(){one.value='';many.value='';box.checked=false;pick(false);}
  /* 한 줄 칸은 줄바꿈을 조용히 버려 열쇠 파일이 깨진 채 저장된다 — 줄이 있는 글을 붙이거나 끌어 놓으면 여러 줄 칸으로 옮겨 넣는다.
     끝의 줄바꿈뿐이면 브라우저에 맡긴다 */
  function carry(e){
    var data=e.clipboardData||e.dataTransfer,t=data?data.getData('text'):'';
    if(!/[\r\n]/.test(t.replace(/\s+$/,'')))return;
    e.preventDefault();
    var all=one.value.slice(0,one.selectionStart)+t+one.value.slice(one.selectionEnd);
    box.checked=true;pick(true);
    many.value=all;many.focus();
  }
  one.addEventListener('paste',carry);
  one.addEventListener('drop',carry);
  eye.addEventListener('click',function(){show(eye.getAttribute('aria-pressed')!=='true');});
  box.addEventListener('change',function(){pick(box.checked);(box.checked?many:one).focus();});
  f.addEventListener('submit',function(){show(false);});      /* 풀린 채(text) 보내면 브라우저가 자동 완성 기록에 남길 수 있다 */
  window.addEventListener('pageshow',function(e){
    var n=performance.getEntriesByType&&performance.getEntriesByType('navigation')[0];
    if(e.persisted||(n&&n.type==='back_forward'))wipe();
  });
  f.querySelectorAll('[data-sec-js]').forEach(function(el){el.hidden=false;});
  pick(box.checked);
})();
