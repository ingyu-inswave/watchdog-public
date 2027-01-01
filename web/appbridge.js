/* 화면 ↔ 앱 다리(이슈 #20594 판 1) — 관제소 앱이 WebView 로 이 화면을 열면 맨 위 창에 `window.wdNative = {v: 1}` 을 심는다.
   앱이 아니면(`wdNative` 가 없으면) 아무것도 안 하고 전역도 안 만든다. 앱이면 둘을 한다.
   ① `window.wdAppLink()` — 앱이 부르면 `POST /api/app/code`(머리 `X-Watchdog-Token`)로 폰 잇기 코드를 받아
      `{wd:1, name:"code", code}` 를 앱에 보낸다. 실패면 `{wd:1, name:"code", error:"token"|"net"|"server"}` 다.
      referrer 도 credentials 도 안 건드린다 — 팀 서버 중계(`/c/<login>/`)가 Referer 없는 같은 출처 POST 를 거절한다.
      앱은 맨 위 창만 부르므로 맨 위 문서에만 선다.
   ② 빠른 액션 「어디서나」 끝의 「앱 설정」 칸(`[data-app-settings]`, 처음엔 `hidden`)을 세우고, 누르면 `{wd:1, name:"settings"}` 를 보낸다.
      앱의 새 버전이 나왔고 사람이 그 버전을 안 치웠으면(`wdNative.news === true`, 판 5) 그 칸의 이름 아래 「새 버전」(`[data-app-news]`)을 푼다. 누르면 하는
      일은 같다. 값이 없는 옛 앱이면 `hidden` 그대로다.
   ③ 앱이 이은 관제소가 둘 이상이면(`wdNative.many === true`, 판 2) 머리 오른쪽 이름표(`[data-app-name]`)에 이 폰에서 부르는 이름(`wdNative.name`,
      없으면 PC 이름 `data-app-host`)을 적어 세우고, 「관제소 바꾸기」 칸(`[data-app-consoles]`)을 세워 누르면 `{wd:1, name:"consoles"}` 를 보낸다.
      이름은 폰이 준 글이라 믿지 않는다 — `textContent` 로만 넣고 스무 자(앱이 받는 이름의 끝)를 넘으면 자른다. 이름표는 누르는 것이 아니다(자리는 아래 「이름표 자리」가 잰다 — 두 글자 폭도 안 남으면 감춘다). `many` 가 참이 아니면
      (없거나 거짓이거나 판 1 앱이면) 둘 다 `hidden` 그대로다. 문서가 뒤로 가기 캐시에서 살아나거나(`pageshow`) 앱이 이미 뜬 문서의 값을 갈아 끼우고
      맨 위 창에 `wdnative` 이벤트를 쏘면 값을 다시 읽어 맞춘다. 앱이 `pageshow` 를 흉내 내지 않는 까닭은 다른 화면의 `pageshow` 듣개(열린 예약 창 닫기 등)까지 깨우기 때문이다.
   ④ 녹음을 쓰는 앱(`wdNative.rec === true`, 판 4)이면 빠른 액션의 「폰 녹음」 칸(`[data-app-rec]`, 「앱 설정」 앞)을 세워 누르면 `{wd:1, name:"rec"}` 를 보내고, 메뉴·검색·하단 탭의
      `/app/rec` 링크 누름도 같은 말로 바꾼다. 검색 결과처럼 화면 스크립트가 그 주소로 옮기려는 자리는
      `window.wdAppRec(href)` 를 먼저 묻는다(web/searchwin.js `go`) — 말했으면 참이고 옮기지 않아 녹음 화면에서 돌아오면 보던 화면이다. 앱인데 `rec` 가 참이 아니면 문서 뿌리에 `wd-norec` 를 달아 그 링크를 모두 감춘다(CSS). 브라우저는 아무것도 안 바꾼다.
   ⑤ 앱이면 `window.wdShare = {sent(자리)}` 를 낸다(이슈 #20652). 「어디에 넣을까」(web/share.js)가 넣은 것(`sessionStorage['wd:share'+WD_BASE]` 의 `to`)이 그 자리에서
      실제로 나갔을 때 작성 칸들이 부른다. 앱에 `{wd:1, name:"share", act:"sent"}` 를 보내 들고 있던 것을 비우고, 대화면 `POST /app/share/sent` 로 보낸 기록을 남기고, 적은
      것을 지운다. 앱이 그새 다른 공유를 들었으면(`no` 가 다르다) 앱에는 말하지 않는다 — 새것이 지워진다. 넣은 자리에 닿은 뒤의 마무리 둘도 한다: 첨부 폼
      (`form[data-share-at]`)의 파일 칸에 `share:file` 을 넣고 접이를 편다(올리기는 사람이 누른다), 대화의 글 칸에 커서를 한 번 둔다.
   ⑥ 앱이 들려주면(`wdNative.say === true`, 이슈 #20349) `window.wdSay = {can(cb), say(text, rate, on), stop()}` 를 낸다 — 앱의 웹뷰에는 `speechSynthesis` 가 없다. 앱은 답을
      `window.wdSayBack({id, ev, why})` 로 부른다. `ev:"away"` 는 말하기와 상관없이 그 관제소가 다른 화면에 덮였다는 소식이고, 맨 위 창의 `wdaway` 사건으로 낸다. 앱이 맨 위 창만 부르므로 맨 위 문서에만 서고, 음성 대화(web/talkvoice.js)는 칸(iframe)이어도 맨 위 창의 것을 쓴다. 값이 없는
      옛 앱이면 둘 다 없다. 약속은 plans/2026-12-29-voice-talk-20349-plan.md 「화면과 앱의 약속」이다.
   ⑦ 카메라를 쓰는 앱(`wdNative.photo === true`, 이슈 #20792)이면 빠른 액션의 「사진 찍기」 칸(`[data-app-photo]`, 「폰 녹음」 다음)을 세워 누르면
      `{wd:1, name:"photo"}` 를 보내고 시트를 닫는다. 값이 없는 옛 앱이면 `hidden` 그대로다.
   맨 위 문서는 셋이다 — 보통 화면(셸 번들), 폰 단계 껍데기(`stageshell`)와 데스크톱 셸(`desk`)은 이 파일을 따로 싣는다. 껍데기의 빠른 액션은
   칸(iframe) 문서가 그리므로, 칸 문서도 맨 위 창의 `wdNative` 와 다리를 쓴다. 맨 위가 다른 출처면 읽을 때 던지고, 그때는 앱이 아닌 것으로 본다.
   칸이 아직 안 그려졌거나 앱이 주입을 늦게 하면 문서가 다 읽힌 뒤에 한 번 더 본다. */
(function(){
  var T=window.top,cell=null,cons=null,rec=null,shot=null,nameEl=null;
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
  function many(){try{return T.wdNative.many===true;}catch(e){return false;}}
  function records(){try{return T.wdNative.rec===true;}catch(e){return false;}}
  /* 「폰 녹음」 칸과 메뉴 링크를 지금 값에 맞춘다. `inApp` 은 관제소 앱 안인가 */
  function recording(inApp){
    var yes=inApp&&records(),root=document.documentElement;
    if(root&&root.classList){
      root.classList.toggle('wd-norec',inApp&&!yes);
      root.classList.toggle('wd-app',inApp);         /* 안전 여백 끄기(이슈 #20651) — 머리 인라인(`view.boot_script`)이 먼저 달고, 값이 늦게 온 문서는 여기서 단다 */
    }
    if(rec)rec.hidden=!yes;
    else if(yes&&(rec=document.querySelector('[data-app-rec]')))arm(rec,'rec');
  }
  /* 메뉴·검색·하단 탭의 `/app/rec` 링크. 앱은 이 주소를 가로채지만 폰 단계 껍데기·데스크톱 셸은 링크를 칸(iframe)에 싣고 그 이동은 앱이 못 잡을 수
     있어, 누름을 여기서 먼저 받는다. 누름은 두 번 듣는다.
     ① window capture(`claimRec`) — 링크의 이동을 막고 누름에 표 `wdRec` 를 단다. 껍데기의 하단 탭(문서 capture, web/stage.js `onNavClick`)은 표를 보고 비켜선다.
     ② window bubble(`tapRec`) — 여기까지 온 누름만 녹음 화면을 연다. 손짓이 삼킨 누름(고르개·시트·가장자리 끌기)은 전파가 끊겨 안 온다.
     길게 눌렀다 뗀 것은 누름이 아니다(`held` — 이동만 막는다). 이미 막혔거나 가운데·보조 글쇠 누름은 건드리지 않는다. */
  var down=null;
  function isRec(href){return href===(window.WD_BASE||'')+'/app/rec';}
  function recLink(e){
    var a=e.target&&e.target.closest?e.target.closest('a[href]'):null;
    return a&&isRec(a.getAttribute('href'))?a:null;
  }
  function pressRec(e){var a=recLink(e);down=a?{a:a,at:Date.now()}:null;}
  function claimRec(e){
    var a=recLink(e),d=down,k=window.esqFeel&&window.esqFeel.K;
    down=null;
    if(!a||e.defaultPrevented||e.button>0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||!app()||!records()||!bridge())return;
    e.preventDefault();
    e.wdRec=d&&d.a===a&&e.detail!==0&&Date.now()-d.at>=((k&&k.hold)||500)?'held':'tap';      // detail 0 은 자판 누름이다
  }
  function tapRec(e){if(e.wdRec==='tap')openRec();}
  function openRec(){openApp('rec');}
  /* 앱의 화면(녹음·카메라)을 연다 */
  function openApp(name){
    post({name:name});
    var s=window.esqSheet,m=document.getElementById&&document.getElementById('mtog');      // 앱 화면에서 돌아오면 메뉴가 닫혀 있어야 한다
    if(s&&s.isOpen&&s.isOpen())s.close();
    if(m)m.checked=false;
  }
  /* 「사진 찍기」 칸을 지금 값에 맞춘다 */
  function camera(inApp){
    var yes=false;
    try{yes=inApp&&T.wdNative.photo===true;}catch(e){}
    if(shot)shot.hidden=!yes;
    else if(yes&&(shot=document.querySelector('[data-app-photo]'))){
      shot.hidden=false;
      shot.addEventListener('click',function(e){e.preventDefault();openApp('photo');});
    }
  }
  /* 화면 스크립트가 옮기려는 주소가 녹음 화면이면 앱에 말하고 참 — 부른 쪽은 옮기지 않는다. 값은 부를 때 읽는다 */
  function takeRec(href){
    if(!isRec(href)||!app()||!records()||!bridge())return false;
    openRec();
    return true;
  }
  function label(){
    var n=T.wdNative,t=n&&typeof n.name==='string'?n.name.trim():'',a;
    if(!t)t=(nameEl.getAttribute('data-app-host')||'').trim();
    a=Array.from(t);
    return a.length>20?a.slice(0,20).join('')+'…':t;
  }

  /* ── 이름표 자리 ── 머리 줄 높이를 안 늘리고 아무것도 안 덮는 자리를 잰다. 두 글자 폭(MIN)도 못 얻으면 감춘다.
     ① 폰 단계 껍데기(`#sg-head` 가 있는 문서): 머리가 서 있으면(둘째 단계부터) 머리 오른쪽 끝(CSS 가 108px 을 비워 두고, 제목이 짧아 더 남으면 그만큼 넓힌다), 아니면(첫 단계) 면 줄(`nav.sg-faces`)의 마지막 탭
        오른쪽 남는 자리, 모자라면 그 아래 요약 줄(`#sg-sum`)의 마지막 글줄 오른쪽 남는 자리.
     ② 보통 화면(`.top`): 탭 머리(`.wf-tabs`, 이슈 화면)면 탭 줄 오른쪽 남는 자리(같은 줄의 칩 오른쪽 끝까지 잰다), 모자라면 요약 줄(`.sub`),
        그것도 없으면 표지 줄(`data-app-name-room`, 이슈 화면 작업 탭의 첫 묶음 머리) 오른쪽 남는 자리.
        그 밖의 머리는 줄 흐름 안(`.appname`, CSS)이라 폭이 0 으로 셈해져 줄이 안 갈리고 남는 만큼만 선다.
     자리는 `data-nm`(`ab` = 잰 자리에 놓음, `head` = 껍데기 머리, 없음 = 줄 흐름)와 인라인 top·right·maxWidth·lineHeight 로 준다. */
  var MIN=26,GAP=8,HEAD=108,on=false,watched=false,paged=false,timer=0,sg=false;
  function shown(e){return !!e&&!e.hidden&&(!e.getClientRects||e.getClientRects().length>0);}
  function rect(e){return e.getBoundingClientRect();}
  function line(el){try{var r=document.createRange(),l;r.selectNodeContents(el);l=r.getClientRects();return l.length?l[l.length-1]:null;}catch(e){return null;}}
  function pick(c){for(var i=0;i<c.length;i++)if(c[i].room>=MIN)return c[i];return null;}
  function headMark(v){
    var b=document.body;
    if(!b||!b.classList||!sg)return;
    if(b.classList.contains('sg-nm')!==v)b.classList.toggle('sg-nm',v);
  }
  /* 껍데기 머리에서 제목과 부제 글이 끝난 뒤 남는 폭. CSS 가 이름 몫으로 비워 둔 HEAD 보다 넓을 때만 준다(칩 무리가 머리에 선 때는 안 넓힌다).
     말줄임된 글은 글줄 상자에 「…」 가 안 들어 짧게 재진다 — 그때는 칸의 끝이 글의 끝이다 */
  function headRoom(head){
    var b=document.body.classList,lim=rect(head).right-(b.contains('sg-m')?52:16),end=0;
    if(!head.querySelector||b.contains('sg-sc'))return 0;
    ['.sg-t','.sg-s'].forEach(function(q){var e=head.querySelector(q),l=shown(e)?line(e):null;if(l)end=Math.max(end,e.scrollWidth>e.clientWidth?rect(e).right:l.right);});
    lim=end?Math.floor(lim-end-GAP):0;
    return lim>HEAD?lim:0;
  }
  function stageSlot(){
    var vw=document.documentElement.clientWidth,head=document.getElementById('sg-head'),faces=document.querySelector('nav.sg-faces'),
        sum=document.getElementById('sg-sum'),c=[],r,a,l;
    if(shown(head))return {m:'head',room:headRoom(head)};
    if(shown(faces)&&faces.lastElementChild){
      r=rect(faces);a=rect(faces.lastElementChild);
      c.push({m:'ab',top:r.top,h:r.height,right:vw-r.right+GAP,room:r.right-GAP-a.right-GAP});
    }
    if(shown(sum)&&(l=line(sum))){
      r=rect(sum);
      c.push({m:'ab',top:l.top,h:l.height,right:vw-r.right+16,room:r.right-16-l.right-GAP});
    }
    return pick(c);
  }
  /* 한 줄의 마지막 시각 줄 — `el` 안의 상자들 가운데 가장 아래에 있는 줄(세로로 겹치는 것 모두)의 {top, height, right}. end 가 있으면 그 앞까지만 */
  function lastRow(el,end){
    try{
      var r=document.createRange(),l,i,b=null,right=0;
      r.selectNodeContents(el);if(end)r.setEndBefore(end);l=r.getClientRects();
      for(i=0;i<l.length;i++)if(l[i].width&&(!b||l[i].bottom>b.bottom))b=l[i];
      if(!b)return null;
      for(i=0;i<l.length;i++)if(l[i].width&&l[i].top<b.bottom-2&&l[i].bottom>b.top+2&&l[i].right>right)right=l[i].right;
      return {top:b.top,height:b.bottom-b.top,right:right};
    }catch(e){return null;}
  }
  /* 표지 줄(`data-app-name-room`)의 오른쪽 남는 자리 — 창 좌표 {top, h, lim(오른쪽 끝), room}. 줄이 없거나 안 보이면 null. 줄이 여럿이면(이슈 목록의
     「세 열」은 열마다 하나다) 보이는 첫 줄이고, 이슈 목록의 묶음 머리는 줄 끝의 단추(「모두 보기」·「n건 더」)가 있으면 그 앞까지가 남는 자리다 */
  function rowRoom(){
    var row=Array.prototype.filter.call(document.querySelectorAll('[data-app-name-room]'),shown)[0],end,r,lim;
    if(!row)return null;
    end=row.matches('[data-pane=list] section > *')?row.querySelector(':scope > a, :scope > button'):null;if(!shown(end))end=null;
    r=lastRow(row,end);
    if(!r)return null;
    lim=end?rect(end).left-GAP:rect(row).right-(parseFloat(getComputedStyle(row).paddingRight)||0);
    return {top:r.top,h:r.height,lim:lim,room:lim-r.right-GAP};
  }
  /* 폰 단계 칸 문서(`data-app-cell`) — 껍데기 첫 단계에 이름이 설 자리가 없는 화면(결정·머지 큐·이슈 화면의 작업 탭과 만든 순)은 칸 문서가 제 쪽 안에서 이미 그리는 줄 하나
     (`data-app-name-room` 표지)의 오른쪽 남는 자리에 이름표를 놓는다. `wdNative` 는 위층 창(껍데기)에 있다(`T`). 껍데기 머리가 서 있거나 껍데기가 이미
     이름을 보이면(첫 단계 이슈 화면) 안 놓는다 — 이름은 하나만 보인다. 이름표는 문서(스크롤) 좌표의 `absolute` 라 그 줄과 함께 스크롤한다 */
  function cellSlot(){
    var r=rowRoom(),td,sh,sl,b;
    if(!r)return null;
    try{
      td=T.document;sh=td.getElementById('sg-head');sl=td.querySelector('[data-app-name]');
      if(shown(sh)||shown(sl))return null;
    }catch(e){return null;}
    b=document.body&&getComputedStyle(document.body).position!=='static'?rect(document.body)
      :{top:-(window.pageYOffset||0),right:document.documentElement.clientWidth};
    return pick([{m:'ab',top:r.top-b.top,h:r.h,right:b.right-r.lim,room:r.room}]);
  }
  function topSlot(){
    var top=document.querySelector('.top'),tabs=null,sub=null,i,k,q,r,t,pr,lim,occ,l,c=[];
    if(!top)return {m:''};
    for(i=0;i<top.children.length;i++){
      k=top.children[i];
      if(k.classList&&k.classList.contains('wf-tabs'))tabs=k;
      else if(k.classList&&k.classList.contains('sub'))sub=k;
    }
    if(!tabs)return {m:''};
    t=rect(top);pr=parseFloat(getComputedStyle(top).paddingRight)||0;lim=t.right-pr;
    if(shown(tabs)){
      r=rect(tabs);occ=r.right;
      for(i=0;i<top.children.length;i++){
        k=top.children[i];
        if(k===nameEl||!shown(k))continue;
        q=rect(k);
        if(q.width&&q.top<r.bottom&&q.bottom>r.top&&q.right>occ)occ=q.right;
      }
      c.push({m:'ab',top:r.top-t.top,h:r.height,right:pr,room:lim-occ-GAP});
    }
    if(shown(sub)&&(l=line(sub)))c.push({m:'ab',top:l.top-t.top,h:l.height,right:pr,room:lim-l.right-GAP});
    if((l=rowRoom()))c.push({m:'ab',top:l.top-t.top,h:l.h,right:t.right-l.lim,room:l.room});
    return pick(c);
  }
  /* 줄 흐름 안의 이름표는 남는 자리가 MIN 이 안 되면 도로 감춘다. 머리가 아직 안 그려진 동안은(안 그려진 머리 안에서는 폭이 0 이다) 재지 않고 서 있게 둔다 */
  function fit(){
    nameEl.hidden=false;
    var w=nameEl.clientWidth,r=nameEl.getClientRects;
    if(r&&!nameEl.getClientRects().length)return;
    nameEl.hidden=typeof w==='number'&&w<MIN;
  }
  function park(s){
    var st=nameEl.style;
    if(!s){nameEl.hidden=true;headMark(false);return;}
    nameEl.hidden=false;
    if(s.m==='ab'){
      nameEl.setAttribute('data-nm','ab');
      st.top=Math.round(s.top)+'px';st.lineHeight=Math.round(s.h)+'px';st.right=Math.round(s.right)+'px';st.maxWidth=Math.floor(s.room)+'px';
    }else{
      if(s.m)nameEl.setAttribute('data-nm',s.m);else nameEl.removeAttribute('data-nm');
      st.top=st.lineHeight=st.right='';
      st.maxWidth=s.room?s.room+'px':'';
    }
    headMark(s.m==='head');
  }
  function place(){
    if(!nameEl||!on)return;
    var cellDoc=nameEl.getAttribute('data-app-cell')!==null;
    sg=!cellDoc&&!!(document.getElementById&&document.getElementById('sg-head'));
    var s=cellDoc?cellSlot():sg?stageSlot():topSlot();
    park(s);
    if(s&&s.m==='')fit();
  }
  function later(){
    if(timer)return;
    timer=setTimeout(function(){timer=0;place();},30);
  }
  /* 머리 안 내용이 늦게 바뀌어도(늦게 서는 칩·요약 줄 글·단계 이동) 다시 잰다 — 크기가 바뀔 때(ResizeObserver)와 자식·글이 바뀔 때(MutationObserver) */
  function watch(){
    if(watched)return;
    watched=true;
    window.addEventListener('resize',place);
    try{
      var ro=typeof ResizeObserver==='function'?new ResizeObserver(later):null,
          mo=typeof MutationObserver==='function'?new MutationObserver(later):null,els=[],i,k,top;
      ['#sg-head','nav.sg-faces','#sg-sum','.top','[data-app-name-room]'].forEach(function(q){var e=document.querySelector(q);if(e)els.push(e);});
      top=document.querySelector('.top');
      if(top)for(i=0;i<top.children.length;i++){k=top.children[i];if(k!==nameEl)els.push(k);}
      if(ro)els.forEach(function(e){ro.observe(e);});
      if(mo){
        if(sg&&document.body)mo.observe(document.body,{attributes:true,attributeFilter:['class']});
        if(document.body&&document.querySelector('[data-app-name-room]')){
          mo.observe(document.body,{childList:true,subtree:true});                        // 표지 줄은 화면이 다시 받아 갈아 끼운다
          mo.observe(document.documentElement,{attributes:true,attributeFilter:['data-wc']});  // 이슈 목록의 「세 열」은 탭을 고르면 보이는 줄이 바뀐다
        }
        if(nameEl.getAttribute('data-app-cell')!==null){
          k=T!==window&&T.document&&T.document.querySelector('[data-app-name]');
          if(k)mo.observe(k,{attributes:true,attributeFilter:['hidden']});               // 껍데기의 이름표가 늦게 서거나 감춰지면 칸도 다시 잰다 — 둘이 서지도, 다 빠지지도 않게
        }
        els.forEach(function(e){mo.observe(e,{childList:true,subtree:true,characterData:true});});
      }
    }catch(e){}
  }
  /* 칸 하나를 세우고 누르면 앱에 `name` 을 보낸다. 이미 세웠으면(`start` 가 두 번 돌아도) 다시 안 단다 */
  function arm(el,name){
    el.hidden=false;
    el.addEventListener('click',function(e){e.preventDefault();post({name:name});});
  }
  /* 이은 관제소가 하나가 됐거나(앱이 문서를 되살릴 때 값이 바뀌었다) 앱이 아니면 둘 다 감춘다 */
  function off(){
    on=false;
    if(nameEl){nameEl.hidden=true;headMark(false);}
    if(cons)cons.hidden=true;
  }
  /* 「앱 설정」 칸의 「새 버전」 — 치우거나 새 버전을 깔면 앱이 값을 갈아 끼우므로 부를 때마다 다시 맞춘다 */
  function news(){
    var el=document.querySelector('[data-app-news]'),v=false;
    if(!el)return;
    try{v=app()&&T.wdNative.news===true;}catch(e){}
    el.hidden=!v;
  }
  /* ── 폰의 「공유」로 넣은 것 ── */
  var SK='wd:share'+(window.WD_BASE||'');
  function shared(){try{return JSON.parse(window.sessionStorage.getItem(SK)||'null');}catch(e){return null;}}
  function jot(r){try{window.sessionStorage.setItem(SK,JSON.stringify(r));}catch(e){}}
  function shareSent(to){
    var r=shared(),s=null,el,tok='';
    if(!r||!to||String(r.to)!==String(to))return false;
    try{window.sessionStorage.removeItem(SK);window.sessionStorage.setItem(SK+':done',String(r.no));}catch(e){}
    try{s=T.wdNative.share;}catch(e){}
    if(s&&s.no===r.no)post({name:'share',act:'sent'});
    if(/^\d+$/.test(String(to))){
      if((el=document.querySelector('[data-token]')))tok=el.getAttribute('data-token');
      else if((el=document.querySelector('input[name=token]')))tok=el.value;
      fetch((window.WD_BASE||'')+'/app/share/sent',{method:'POST',keepalive:true,headers:{'X-Watchdog-Token':tok,'Content-Type':'application/json'},body:JSON.stringify({to:String(to)})}).catch(function(){});
    }
    return true;
  }
  /* 초안 저장소에서 `share:file` 을 꺼내며 지운다 */
  function takeFiles(to,f){
    try{
      var rq=window.indexedDB.open('watchdog-talk'+(window.WD_BASE||''),1);
      rq.onupgradeneeded=function(){rq.result.createObjectStore('draft');};
      rq.onsuccess=function(){
        try{
          var db=rq.result,t=db.transaction('draft','readwrite'),st=t.objectStore('draft'),q=st.get('share:file'),v=null;
          q.onsuccess=function(){v=q.result;if(v)st['delete']('share:file');};
          t.onabort=function(){db.close();};
          t.oncomplete=function(){db.close();if(v&&v.to===to&&Array.isArray(v.files)&&v.files.length)f(v.files);};
        }catch(e){}
      };
    }catch(e){}
  }
  function byBack(){try{return window.performance.getEntriesByType('navigation')[0].type==='back_forward';}catch(e){return false;}}
  function shareLand(){
    var r=shared(),form,box,ta,inp;
    if(!r||!r.to)return;
    if(/^file:/.test(r.to)){
      /* 프로젝트 폼은 보통 제출이라 다시 뜬 화면이 올랐음을 안다. 못 올린 답은 제출 주소(`…/file`)에 그대로 서고 폼이 없다 */
      if(r.up&&/\/file$/.test(location.pathname)){delete r.up;jot(r);return;}
      form=document.querySelector('form[data-share-at="'+r.to+'"]');
      if(!form)return;
      if(r.up){
        if(!byBack()){shareSent(r.to);return;}
        delete r.up;jot(r);                              // 로그인이 풀려 로그인 화면으로 갔다가 물러났다 — 안 올랐다
      }
      if(!form.classList.contains('upload-form'))window.addEventListener('submit',function(e){if(e.target!==form||e.defaultPrevented)return;var x=shared();if(x&&x.to===r.to){x.up=1;jot(x);}});      /* 창에서 듣는다 — 비밀값 문이 막은 것은 안 올랐다 */
      if(r.put)return;
      r.put=1;jot(r);
      inp=form.querySelector('input[type=file]');
      takeFiles(r.to,function(fs){
        try{var d=new DataTransfer();fs.forEach(function(f){d.items.add(f);});inp.files=d.files;}catch(e){return;}
        for(box=form.closest('details');box;box=box.parentElement&&box.parentElement.closest('details'))box.open=true;
        inp.dispatchEvent(new Event('change',{bubbles:true}));
        form.scrollIntoView({block:'center'});
      });
      return;
    }
    if(r.put||!/^\d+$/.test(r.to))return;               // 새 대화와 새 이슈는 제 화면이 커서를 둔다. 결정은 보기부터 고르니 자판을 안 올린다
    ta=document.querySelector('#sessionchat[data-iid="'+r.to+'"] form textarea');
    if(!ta)return;
    r.put=1;jot(r);
    function focus(){try{ta.focus({preventScroll:true});ta.setSelectionRange(ta.value.length,ta.value.length);}catch(e){}}
    focus();
    setTimeout(function(){var a=document.activeElement;if(!a||a===document.body)focus();},400);      // 폰 단계 껍데기에서는 칸이 늦게 선다
  }
  /* 넣은 자리의 글 칸에 처음 커서가 가면 앱에 자판을 올려 달라고 한다 — 웹뷰는 스크립트가 준 커서에 자판을 안 올린다. 결정은 보기부터 고르니 뺀다 */
  function typing(e){
    var r=shared();
    if(!r||r.typed||!/^(\d+|newtalk|newissue)$/.test(r.to||'')||!e.target||e.target.tagName!=='TEXTAREA')return;
    r.typed=1;jot(r);post({name:'share',act:'type'});
  }
  /* ── 들려주기 ── 한 번에 하나다: `say` 는 앞의 말을 끊는다(앱이 끊는다). 지금 부른 `id` 가 아닌 답은 버린다. `can` 은 한 번만 답하고 3초 안에 안 오면 거짓이다 */
  var PROBE_MS=3000,probes=[],saying=null,sayN=0,sayTag=Math.random().toString(36).slice(2,10),mouth=null;
  function sayId(){return 's'+sayTag+(++sayN);}
  function canSay(cb){
    if(!bridge()){cb(false);return;}
    var p={id:sayId(),cb:cb};
    p.t=setTimeout(function(){probed(p.id,false);},PROBE_MS);
    probes.push(p);
    post({name:'say',act:'probe',id:p.id});
  }
  function probed(id,v){
    var p=probes.filter(function(x){return x.id===id;})[0];
    if(!p)return;
    probes=probes.filter(function(x){return x!==p;});
    clearTimeout(p.t);
    p.cb(v);
  }
  function saySay(text,rate,on){
    if(!bridge()){saying=null;if(on&&on.error)on.error('bridge');return;}
    saying={id:sayId(),on:on||{}};
    post({name:'say',act:'say',id:saying.id,text:String(text),rate:rate});
  }
  function sayStop(){if(!saying)return;saying=null;post({name:'say',act:'stop'});}
  function sayBack(o){
    var ev=o&&o.ev,s=saying;
    if(ev==='away'){window.dispatchEvent(new Event('wdaway'));return;}
    if(ev==='ready'||ev==='none'){probed(o.id,ev==='ready');return;}
    if(!s||!o||o.id!==s.id||(ev!=='start'&&ev!=='end'&&ev!=='error'))return;
    if(ev!=='start')saying=null;
    if(s.on[ev])s.on[ev](ev==='error'?String(o.why||''):undefined);
  }
  function voice(){
    var v=false;
    try{v=T===window&&app()&&T.wdNative.say===true;}catch(e){}
    if(v){window.wdSay=mouth=mouth||{can:canSay,say:saySay,stop:sayStop};window.wdSayBack=sayBack;}
    else if(mouth){delete window.wdSay;delete window.wdSayBack;}
  }
  function start(){
    news();
    voice();
    if(!app()){recording(false);camera(false);off();return;}
    if(!window.wdShare)window.wdShare={sent:shareSent};
    shareLand();
    if(document.activeElement)typing({target:document.activeElement});      // 이 스크립트보다 먼저 커서를 둔 화면
    if(T===window)window.wdAppLink=link;
    window.wdAppRec=takeRec;      // 검색 창은 칸(iframe) 문서에서도 돈다
    if(!paged){paged=true;
      window.addEventListener('focusin',typing);
      window.addEventListener('pageshow',start);      // 뒤로 가기 캐시(bfcache)에서 살아난 문서는 앱이 심은 값이 바뀌었을 수 있다
      window.addEventListener('pointerdown',pressRec,true);window.addEventListener('click',claimRec,true);window.addEventListener('click',tapRec);}
    recording(true);
    camera(true);
    if(!cell&&(cell=document.querySelector('[data-app-settings]')))arm(cell,'settings');
    on=many();
    if(!on){off();return;}
    if(!nameEl)nameEl=document.querySelector('[data-app-name]');
    if(nameEl){
      var t=label();
      if(nameEl.textContent!==t)nameEl.textContent=t;
      place();
      watch();
    }
    if(!cons){if((cons=document.querySelector('[data-app-consoles]')))arm(cons,'consoles');}
    else cons.hidden=false;
  }
  /* 앱이 값을 갈아 끼웠다 — 앱은 맨 위 창에만 쏘므로 칸(iframe) 문서에는 여기서 물려준다(칸도 위층 창의 `wdNative` 를 읽는다). 다른 출처의 칸은 건너뛴다 */
  function changed(){
    start();
    for(var i=0,w;i<(window.length||0);i++){
      try{w=window[i];w.dispatchEvent(new w.Event('wdnative'));}catch(e){}
    }
  }
  start();
  window.addEventListener('wdnative',changed);      // 앱만 쏜다 — 첫 문서에 값이 늦게 온 때에도 서도록 `wdNative` 가 없어도 듣는다
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start);
})();
