
(function(){
  /* 조수 창 모드 문서(이슈 #20243 — 주소에 `secwin=1`) 안의 `/secretary…` 이동은 창 모드를 잇는다. 링크·폼·`__off` 를 거치는 이동
     (web/sessionchat.js `goTo`, web/secretary.js `nav`)이 모두 여기를 지난다 — 안 이으면 창 안 임시 조수 대화가 거르지 않은 흐름으로 선다 */
  var sw=false;try{sw=new URL(location.href).searchParams.get('secwin')==='1';}catch(e){sw=false;}
  function secPath(p){var b=window.WD_BASE||'';if(b){if(p!==b&&p.indexOf(b+'/')!==0)return false;p=p.slice(b.length)||'/';}
    return /^\/secretary(\/|$)/.test(p);}
  function off(u){try{var x=new URL(u,location.href);if(x.origin!==location.origin)return u;
    if(x.searchParams.get('chrome')!=='0')x.searchParams.set('chrome','0');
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
      if(!f.querySelector('input[name="chrome"]')){var i=document.createElement('input');i.type='hidden';i.name='chrome';i.value='0';f.appendChild(i);}
    }else{f.setAttribute('action',off(f.getAttribute('action')||(location.pathname+location.search)));}
  },true);
})();
