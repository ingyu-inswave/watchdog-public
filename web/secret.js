/* 비밀값 넣는 화면(이슈 #20726, `secret_page.py`) — 「보기」, 한 줄·여러 줄 칸 바꾸기, 줄 있는 글 붙여넣기, 파일에서 읽기(이슈 #20765),
   되살아난 화면의 칸 비우기. 친 값은 두 칸(DOM) 밖 어디에도 두지 않는다: 전역, 이력 상태, 저장소, 주소에 싣지 않는다. */
(function(){
  var f=document.getElementById('sec-put');
  if(!f)return;
  var one=document.getElementById('sec-one'),many=document.getElementById('sec-many');
  var eye=f.querySelector('[data-sec-eye]'),box=f.querySelector('[data-sec-many]');
  var file=document.getElementById('sec-file'),why=document.getElementById('sec-why');
  var turn=0;      /* 읽는 동안 화면이 비워지거나 다른 파일을 고르면 늦게 온 글은 버린다 */
  var reading=false;      /* 고른 파일을 읽는 중 — 그동안 보내면 앞서 친 값이 대신 간다 */
  function tell(text){if(!why)return;why.querySelector('span').textContent=text;why.hidden=!text;}
  function hush(){tell('');}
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
  function wipe(){turn++;reading=false;one.value='';many.value='';box.checked=false;pick(false);if(file){file.value='';tell('');}}
  /* 파일은 이 브라우저 안에서만 읽는다 — 파일 칸에는 `name` 이 없어 폼에 안 실리고, 읽은 글은 여러 줄 칸으로만 간다. 글이 아닌 것을
     받아 주면 깨진 채 저장되므로 UTF-8 이 아니거나 NUL 이 든 파일은 물린다. 크기는 서버(`secretstore.clean`)처럼 줄바꿈을 맞춘 뒤의
     UTF-8 바이트로 잰다 — 줄바꿈 맞추기는 절반보다 더 줄이지 못하니 상한의 두 배를 넘으면 읽지 않는다 */
  function load(){
    var got=file.files&&file.files[0];
    if(!got)return;
    var mine=++turn,max=Number(file.getAttribute('data-max')),big='파일이 '+max+'바이트를 넘어 넣지 않았다';
    file.value='';      /* 같은 파일을 다시 골라도 change 가 난다 */
    reading=false;
    tell('');
    if(got.size>2*max){tell(big);return;}
    reading=true;
    got.arrayBuffer().then(function(buf){
      if(mine!==turn)return;
      reading=false;
      var text=null;
      try{text=new TextDecoder('utf-8',{fatal:true}).decode(buf);}catch(e){}
      if(text===null||text.indexOf('\0')>=0){tell('글 파일이 아니라 넣지 않았다. 이진 키 파일은 세션이 도는 PC 에 직접 놓는다');return;}
      var body=text.replace(/\r\n?/g,'\n').replace(/\n+$/,'');
      if(body.indexOf('\n')>=0)body+='\n';
      if(!body){tell('빈 파일이라 넣지 않았다');return;}
      if(new TextEncoder().encode(body).length>max){tell(big);return;}
      box.checked=true;pick(true);many.value=text;
    },function(){if(mine===turn){reading=false;tell('파일을 읽지 못했다');}});
  }
  if(file){
    f.querySelector('[data-sec-pick]').addEventListener('click',function(){file.click();});
    file.addEventListener('change',load);
  }
  /* 한 줄 칸은 줄바꿈을 조용히 버려 열쇠 파일이 깨진 채 저장된다 — 줄이 있는 글을 붙이거나 끌어 놓으면 여러 줄 칸으로 옮겨 넣는다.
     끝의 줄바꿈뿐이면 브라우저에 맡긴다 */
  function carry(e){
    var data=e.clipboardData||e.dataTransfer,t=data?data.getData('text'):'';
    if(!/[\r\n]/.test(t.replace(/\s+$/,'')))return;
    e.preventDefault();
    var all=one.value.slice(0,one.selectionStart)+t+one.value.slice(one.selectionEnd);
    box.checked=true;pick(true);hush();
    many.value=all;many.focus();
  }
  one.addEventListener('paste',carry);
  one.addEventListener('drop',carry);
  one.addEventListener('input',hush);      /* 손으로 고치기 시작하면 앞 파일의 거절 까닭은 지난 말이다 */
  many.addEventListener('input',hush);
  eye.addEventListener('click',function(){show(eye.getAttribute('aria-pressed')!=='true');});
  box.addEventListener('change',function(){pick(box.checked);hush();(box.checked?many:one).focus();});
  f.addEventListener('submit',function(e){
    if(reading){e.preventDefault();return;}
    show(false);      /* 풀린 채(text) 보내면 브라우저가 자동 완성 기록에 남길 수 있다 */
  });
  window.addEventListener('pageshow',function(e){
    var n=performance.getEntriesByType&&performance.getEntriesByType('navigation')[0];
    if(e.persisted||(n&&n.type==='back_forward'))wipe();
  });
  f.querySelectorAll('[data-sec-js]').forEach(function(el){el.hidden=false;});
  pick(box.checked);
})();
