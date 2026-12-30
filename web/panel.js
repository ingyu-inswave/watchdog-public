(function(){
  /* 조수 창 모드 문서(이슈 #20243 — 주소에 `secwin=1`) 안의 `/secretary…` 이동은 창 모드를 잇는다. 링크·폼·`__off` 를 거치는 이동
     (web/sessionchat.js `goTo`, web/secretary.js `nav`)이 모두 여기를 지난다 — 안 이으면 창 안 임시 조수 대화가 거르지 않은 흐름으로 선다 */
  var sw=false,iw=false;try{var q=new URL(location.href).searchParams;sw=q.get('secwin')==='1';iw=q.get('wdiw')==='1';}catch(e){sw=iw=false;}
  function app(p){var b=window.WD_BASE||'';if(b){if(p!==b&&p.indexOf(b+'/')!==0)return null;p=p.slice(b.length)||'/';}return p;}
  function secPath(p){p=app(p);return p!==null&&/^\/secretary(\/|$)/.test(p);}
  /* 이슈 창·따로 창 안 이슈 문서(이슈 #20445 — 주소에 `wdiw=1`)는 `chrome=0` 을 잇지 않는다(붙으면 web/popout.js `isPop`·web/keys.js
     `panelFrame` 이 따로 창·알림 판으로 읽는다). 이슈 경로(`/issues/<n>` 과 그 `/talk`·`/around`)면 표지를 이어 같은 틀에서 가고, 그 밖은
     표지 없이 바깥(온전한 화면)으로 간다. POST 는 늘 표지를 단다 — 302 착지가 표지를 잇고(console.py `_slot_location`) 판 안에 선다 */
  function issuePath(p){p=app(p);return p!==null&&/^\/issues\/\d+(\/talk|\/around)?$/.test(p);}
  function picture(p){p=app(p);return p!==null&&/^\/issues\/\d+\/around$/.test(p);}   /* 이슈 둘레(이슈 #20806) */
  function off(u,post){try{var x=new URL(u,location.href);if(x.origin!==location.origin)return u;
    if(iw){if(post||issuePath(x.pathname))x.searchParams.set('wdiw','1');else x.searchParams.delete('wdiw');}
    else if(x.searchParams.get('chrome')!=='0')x.searchParams.set('chrome','0');
    if(sw&&secPath(x.pathname))x.searchParams.set('secwin','1');
    return x.pathname+x.search+x.hash;}catch(e){return u;}}
  /* 앞서 선 이동 고치기(사외 길의 탭 범위 잇기 — web/scope.js, 머리에서 먼저 실린다)를 이어 부른다 — 덮으면 패널 안 이동이 범위를 잃는다 */
  var prevOff=window.__off;
  window.__off=prevOff?function(u){return prevOff(off(u));}:off;
  document.addEventListener('click',function(e){
    var a=e.target&&e.target.closest?e.target.closest('a[href]'):null;if(!a)return;
    if(a.target||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey||e.button)return;
    var h=a.getAttribute('href')||'';
    if(!h||h[0]==='#'||h.indexOf('//')===0||/^[a-z][a-z0-9+.-]*:/i.test(h))return;
    a.setAttribute('href',off(h));
  },true);
  document.addEventListener('submit',function(e){
    var f=e.target;if(!f||f.tagName!=='FORM')return;
    if((f.getAttribute('method')||'get').toLowerCase()==='get'){
      if(!f.querySelector(iw?'input[name="wdiw"]':'input[name="chrome"]')){var i=document.createElement('input');i.type='hidden';
        if(iw){i.name='wdiw';i.value='1';}else{i.name='chrome';i.value='0';}f.appendChild(i);}
    }else{f.setAttribute('action',off(f.getAttribute('action')||(location.pathname+location.search),true));}
  },true);
  if(!iw)return;
  /* 이슈 창 판(목록 문서의 iframe) 안이면 그 판의 `wdIssueWin` — 따로 창(맨 위 창)이면 없다 */
  function host(){try{var p=window.parent;if(p&&p!==window&&p.wdIssueWin&&p.wdIssueWin.isOpen())return p.wdIssueWin;}catch(e){}return null;}
  /* 판 안 이동은 기록 칸을 쌓지 않는다 — 쌓으면 뒤로 가기·닫기(×)가 판을 닫기 전에 판 안을 먼저 되돌린다(web/issuewin.js 머리). 그래서 다른 처리기가
     다 돈 뒤(창 bubble) 막히지 않은 누름만 받아 이슈 경로·같은 문서 조각은 `location.replace` 로, 그 밖은 판을 연 목록 문서에 맡긴다
     (쓰던 글이 있으면 묻고 맨 위 창을 옮긴다). 따로 창은 손대지 않는다 — 그 창이 그대로 그 화면으로 간다. `a.tk-win`(대화 면 새 창,
     target 있음)은 새 창을 열게 두고 판은 닫는다 — 목록의 그 행에 초점이 간다(설계 「닫기와 복원」) */
  window.addEventListener('click',function(e){
    var a=e.target&&e.target.closest?e.target.closest('a[href]'):null,w=a&&host();if(!w)return;
    /* 대화 면 새 창은 조합 키·막힘과 상관없이 새 창으로 열리니(target) 판은 늘 닫는다 */
    if(a.matches('.tk-win, .tk-win1')){setTimeout(function(){w.close('win');},0);return;}
    if(e.defaultPrevented||a.target||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey||e.button)return;
    var h=a.getAttribute('href')||'',x;
    if(!h||h.indexOf('//')===0||/^[a-z][a-z0-9+.-]*:/i.test(h))return;
    try{x=new URL(h,location.href);}catch(err){return;}
    if(x.origin!==location.origin)return;
    e.preventDefault();
    /* 그림과 이슈 사이는 칸을 쌓는다 — 그림은 가운데를 옮길 때마다 뒤로 갈 자리를 남기므로, 여기서 칸을 바꿔 쓰면 뒤로가 보던 그림이나 이슈를 건너뛴다 */
    if(issuePath(x.pathname)&&picture(x.pathname)!==picture(location.pathname))location.assign(h);
    else if(h[0]==='#'||issuePath(x.pathname))location.replace(h);else w.leave(x.pathname+x.search+x.hash);
  });
})();
