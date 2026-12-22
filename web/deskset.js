/* 설정 화면 「데스크톱 창」 카드(이슈 #20433, `settings_page._desk_card`) — 고르면 그 키 하나를 바로 남기고(부분 POST, `_live=1`, 204 만 성공)
   이 창을 그 꼴로 바꾼다. 못 남기면 고른 값을 되돌리고 말한다.
     한 화면씩 — 탭 셸의 칸 안이면 셸에 맡긴다(`wdDesk.single`, `web/desk.js`): 쓰던 글을 묻고 떠나는 것은 셸의 일이고, 값은 셸이 떠나기로 한 때에 남긴다.
     탭으로    — 창 꼴이 맞으면 셸 주소(`desk=1`)로 갈아탄다. 이 화면에 적던 값이 있으면 갈아타지 않는다 — 다음에 여는 화면부터 선다.
                 칸 하나 꼴 셸(`wdDesk.solo`)의 칸 안이면 거꾸로 셸에 맡긴다 — 값을 남긴 뒤 셸이 이 주소를 새로 읽어 탭 줄이 선다.
   「지금 이 창」 줄은 이 창이 왜 그 꼴인지를 적는다. 조건은 서버(`desk._gate`)·부트(`web/deskboot.js`)와 같다. */
(function(){
  var card=document.getElementById('sec-desk'), s=card&&card.querySelector('select'), row=document.getElementById('desk-now');
  if(!s||!row)return;
  var AT=(window.WD_BASE||'')+'/settings#sec-desk', set='tabs', D=null, line=Promise.resolve(), extra='', sent, teamLocked=false;
  /* 새로 읽으면 브라우저가 전에 고른 값을 칸에 되살린다 — 서버가 그린 값이 정본이다 */
  [].forEach.call(s.options, function(o){ if(o.defaultSelected)set=o.value; });
  s.value=sent=set;                                  /* sent — 마지막으로 보낸 값. 답이 오기 전에 되돌리면 set 은 아직 옛 값이라 이것과 견준다 */
  try{ if(window.top!==window&&window.top.wdDesk)D=window.top.wdDesk; }catch(e){}

  var SAY={
    shell:['탭으로', '이 창에 탭 줄이 서 있다'],
    stale:['탭으로', '설정은 한 화면씩이다 — 이 창은 새로 읽으면 바뀐다'],
    touch:['한 화면씩', '터치로 쓰는 기기라서다. 이 값은 PC 의 창에만 걸린다'],
    plain:['한 화면씩', '이 브라우저에서는 탭 줄이 서지 않는다 — Chrome 이나 Edge 로 연 창에 선다'],
    single:['한 화면씩', '설정을 따랐다'],
    pop:['한 화면씩', '따로 연 창이라서다. 따로 창에는 늘 화면 하나만 둔다'],
    narrow:['한 화면씩', '창 폭이 768px 보다 좁아서다 — 넓힌 뒤 여는 화면부터 탭 줄이 선다'],
    later:['한 화면씩', '다음에 여는 화면부터 탭 줄이 선다']
  };
  var ASK_TABS={q:'쓰던 글이 있는 칸이 있다 — 탭으로 바꾸면 그 글이 사라질 수 있다', yes:'바꾸기', no:'그대로 두기'};
  function media(q){ try{ return matchMedia(q).matches; }catch(e){ return false; } }
  function kind(){
    if(D)return D.solo?'single':set==='tabs'?'shell':'stale';     /* 칸 하나 꼴 셸은 이미 「한 화면씩」이다 */
    if(!media('(pointer:fine)'))return 'touch';
    if(!navigator.userAgentData||navigator.userAgentData.mobile)return 'plain';      /* 서버가 보는 `Sec-CH-UA-Mobile: ?0` 의 짝 */
    if(set==='single')return 'single';
    if(document.body.classList.contains('nochrome'))return 'pop';
    return innerWidth<768?'narrow':'later';
  }
  function draw(){
    var k=SAY[kind()];
    row.querySelector('b').textContent=k[0];
    row.querySelector('.meta').textContent=extra||k[1];
    row.hidden=false;
  }
  function say(t){ extra=t||'';draw(); }
  /* 칸 아래 「걸었다 — 전 값 X」(이슈 #20485 6-1 판단 29) — 남긴 뒤에만 쓴다 */
  function was(v){
    var r=s.closest&&s.closest('.set-row'), p=r&&r.querySelector('.set-was'), t='';
    if(!p)return;
    [].forEach.call(s.options, function(o){ if(o.value===v)t=o.textContent; });
    p.textContent='걸었다 — 전 값 '+t;p.hidden=false;
  }
  /* 차례로 하나씩 보낸다 — 닿는 차례가 고른 차례와 같아야 마지막 값이 남는다 */
  function post(v){
    var tk=document.querySelector('.set-form input[name=token]'), at=document.querySelector('.set-form');
    sent=v;
    line=line.then(function(){
      return fetch(at.getAttribute('action'), {method:'POST', credentials:'same-origin', cache:'no-store', redirect:'manual',
        body:new URLSearchParams({token:tk?tk.value:'', _live:'1', desk_window:v})});
    }).then(function(r){ teamLocked=r.status===409; return r.status===204; }, function(){ teamLocked=false; return false; }).then(function(ok){
      if(ok){
        if(v!==set)was(set);
        set=v;say('');
        if(s.dispatchEvent&&window.CustomEvent)s.dispatchEvent(new CustomEvent('wd:kept',{bubbles:true}));   /* 팀 줄이 「내 값」으로 바뀐다(`web/teamset.js`) */
      }
      else{
        if(sent===v)sent=set;
        if(s.value===v)s.value=set;                    /* 그새 다시 골랐으면 그 값은 제 답을 기다린다 */
        say((teamLocked?'팀이 잠갔다':'저장하지 못했다')+' — 값은 그대로다');   /* 409 — 그새 팀이 잠갔다(이슈 #20575). 이 화면이 설정이라 링크는 없다 */
      }
      return ok;
    });
    return line;
  }
  function hop(){
    if(kind()!=='later')return;
    if(window.wdPopout&&window.wdPopout.typing()){ say('이 화면에 적던 값이 있어 그대로 두었다 — 다음에 여는 화면부터 탭 줄이 선다'); return; }
    location.replace(location.pathname+'?desk=1#sec-desk');
  }
  s.addEventListener('change', function(){
    var v=s.value;
    if(D&&D.single){
      /* 셸에 맡기는 쪽 — 탭 셸에서는 한 화면씩(다른 주소로 떠남), 칸 하나 꼴 셸에서는 탭으로(`to` 없이 — 같은 주소를 새로 읽음) */
      if(v===(D.solo?'tabs':'single')){
        say('보내는 중인 것과 쓰던 글을 살피고 바꾼다');
        D.single({to:D.solo?undefined:AT, ask:D.solo?ASK_TABS:undefined, win:window, save:function(){ return post(v); }, back:function(){ s.value=set;say(''); }});
        return;
      }
      D.single(null);
      if(v===sent){ say(''); return; }
    }
    post(v).then(function(ok){ if(ok&&s.value===v)hop(); });
  });
  window.addEventListener('resize', draw);
  draw();
})();
