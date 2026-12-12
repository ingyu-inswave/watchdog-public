/* /code 코드 추적(이슈 #749 명세 §7.5·§7.6) — 커서 낱말로 정의(d)·사용처(r)·구현(i)·상위(u).
   Ctrl+클릭(맥은 Cmd+클릭)은 누른 낱말로 커서를 옮기고 정의를 부른다. 낱말 위 우클릭은 네 동작
   메뉴를 띄운다(Shift+우클릭·고른 글 위 우클릭·터치 길게 누르기는 브라우저 몫). 결과는 서버
   조각(`…/trace/<경로>`, codeview.render_trace)이다 — 대상이 하나면(`data-jump`) 그 줄로 바로
   가고, 여럿이면 커서 낱말 아래 목록(↓↑ 고르기 · Enter 열기 · Esc·바깥 누르기 닫기). 다른 파일로
   가면 도착 화면이 그 줄에 커서를 둔다 — 페이지를 새로 읽으면 #L 로 커서가 서지 않아서
   sessionStorage 한 칸(`wd.trace.go`)으로 넘긴다. 대상이 하나(`data-jump`)여도 목록 머리글
   (주석·「커밋 기준」 등)은 상태 줄로 낸다(R-T3-1) — 같은 파일은 즉시, 다른 파일은 그
   sessionStorage 칸의 `n` 필드로 도착 화면이 낸다.

   키 가드는 BLOB_JS `e` 의 선례다. 이 스크립트는 본문 인라인이라 전역 KEYS_JS(d·u 는 결정 행
   키)보다 먼저 듣는다 — defaultPrevented·isComposing·입력 칸·수정키·g 무장(body.hk-g, 그동안
   g d·g i·g u 는 전역 화면 이동, g r 은 전역 보는 저장소 고르개)을 보고 물러난 뒤에만 stopImmediatePropagation 으로
   가져간다. 목록이 떠 있는 동안의 ↓↑·Enter·Esc 는 window 캡처로 먼저 받는다 — 문서 리스너
   (BLOB_JS 의 캐럿 걷기·ANNOT_JS 의 Enter·Esc)보다 앞선다. 받기(fetch)는 이 파일에만 산다
   (BLOB_JS 는 fetch 금지 — test_blob_js_contract). */
(function(){
  var me=document.currentScript,base=me&&me.getAttribute('data-trace'),
      code=document.querySelector('.code'),C=window._codeCaret;
  if(!base||!code||!C)return;
  var OPS={d:'def',r:'ref',i:'impl',u:'super'},NAMES={def:'정의',ref:'사용처',impl:'구현',super:'상위'},
      CODES={KeyD:'d',KeyR:'r',KeyI:'i',KeyU:'u'},EDIT='input,textarea,select,[contenteditable]',
      GO='wd.trace.go',pop=null,cur=-1,st=null,stTimer=0,seq=0,opener=null;
  /* 낱말 글자 — BLOB_JS isW 와 같은 판정(영숫자 · _ · $ · U+00C0 이상)을 코드값으로 잰다. */
  function isW(t,i){var c=t.charCodeAt(i);return c>=192||c===36||c===95||(c>=48&&c<=57)||(c>=65&&c<=90)||(c>=97&&c<=122);}
  /* 줄 글자 — 줄 번호(.ln)·blame 띠(.bl) 글자는 안 센다(BLOB_JS tn 과 같은 셈). */
  function texts(l){var out=[],w=document.createTreeWalker(l,NodeFilter.SHOW_TEXT),n;while((n=w.nextNode())){if(n.parentNode&&n.parentNode.closest&&n.parentNode.closest('.ln,.bl'))continue;out.push(n);}return out;}
  function lineText(l){return texts(l).map(function(n){return n.nodeValue;}).join('');}
  function colOf(l,node,off){
    if(node===l){var t=0;for(var k=0;k<Math.min(off,l.childNodes.length);k++){var c=l.childNodes[k];if(!(c.closest&&c.closest('.ln,.bl')))t+=(c.textContent||'').length;}return t;}
    var ns=texts(l),acc=0;for(var i=0;i<ns.length;i++){if(ns[i]===node)return acc+off;acc+=ns[i].nodeValue.length;}return acc;
  }
  function spot(l,col){var ns=texts(l),acc=0;for(var i=0;i<ns.length;i++){var len=ns[i].nodeValue.length;if(col<=acc+len)return [ns[i],col-acc];acc+=len;}return ns.length?[ns[ns.length-1],ns[ns.length-1].nodeValue.length]:[l,l.childNodes.length];}
  /* 커서 낱말 — 커서 줄(C.cur)의 캐럿 열(C.col) 둘레. 줄 번호는 조각 행이면 소유 파일 줄의 것. */
  function wordAt(){
    var l=C.cur(),col=C.col();if(!l||col<0)return null;
    var t=lineText(l),s=col,e=col;
    while(s>0&&isW(t,s-1))s--;
    while(e<t.length&&isW(t,e))e++;
    if(e<=s)return null;
    var o=C.own(l),m=/^L(\d+)$/.exec(o&&o.id||'');
    return {l:l,s:s,e:e,w:t.slice(s,e),n:m?+m[1]:0};
  }
  function rectOf(w){
    try{var a=spot(w.l,w.s),b=spot(w.l,w.e),r=document.createRange();r.setStart(a[0],a[1]);r.setEnd(b[0],b[1]);
        var q=r.getBoundingClientRect();if(q.height)return q;}catch(err){}
    return w.l.getBoundingClientRect();
  }
  /* 상태 줄 — 찾기 띠(.codebar) 안 한 칸, 4초 뒤 스스로 비운다. */
  function say(msg){
    if(!st){var bar=document.querySelector('.codebar');if(!bar)return;
      st=document.createElement('span');st.id='codetrace';st.className='opt';st.setAttribute('role','status');bar.appendChild(st);}
    st.textContent=msg||'';st.hidden=!msg;clearTimeout(stTimer);
    if(msg)stTimer=setTimeout(function(){st.hidden=true;},4000);
  }
  function rows(){return pop?Array.prototype.slice.call(pop.querySelectorAll('a.trow')):[];}
  function pick(i){var rs=rows();if(!rs.length)return;cur=(i+rs.length)%rs.length;for(var k=0;k<rs.length;k++)rs[k].classList.toggle('on',k===cur);rs[cur].scrollIntoView({block:'nearest'});}
  function shut(){if(pop){pop.remove();pop=null;cur=-1;}}
  /* 목록은 문서 좌표로 낱말 바로 아래(모자라면 위)에 선다 — .code 안에 두면 그 상자에 잘리고
     작업 트리 자동 갱신(wt.js)이 줄을 갈 때 함께 지워진다. 가로는 보이는 코드 칸(lo~hi)
     안에 묶고 폭 상한도 그 칸 폭이다 — 칸 밖으로 나가면 왼쪽 메뉴·트리를 덮고, 그 아래 FAB
     흰 판(.fab::before, z 47 쌓임 안)에 끝 행이 덮이고, 긴 행을 따라 페이지가 가로로
     넘쳤다(#749 눈 게이트). 세로는 화면 안에 든다 — 아래·위 중 들어가는 쪽에, 둘 다
     모자라면 넓은 쪽에 높이를 줄여 선다. */
  function show(root,w){
    shut();
    opener=document.activeElement;     /* 닫은 뒤 포커스(이슈 #20292) — 목록 행을 눌러 포커스가 목록에 갔다 닫히면 이리로 */
    pop=document.createElement('div');pop.className='tracepop';pop.appendChild(root);
    document.body.appendChild(pop);
    var r=rectOf(w),de=document.documentElement,c=code.getBoundingClientRect(),
        lo=Math.max(c.left,8),hi=Math.min(c.right,de.clientWidth-8);
    pop.style.maxWidth=Math.max(hi-lo,0)+'px';
    var h=pop.offsetHeight,below=de.clientHeight-r.bottom-12,above=r.top-12;
    if(h>below&&h>above){h=Math.max(below,above);pop.style.maxHeight=h+'px';}
    pop.style.left=(Math.max(lo,Math.min(r.left,hi-pop.offsetWidth))+window.scrollX)+'px';
    pop.style.top=((h<=below?r.bottom+4:r.top-h-4)+window.scrollY)+'px';
    if(rows().length)pick(0);
  }
  /* 가기 — 같은 파일이면 다시 싣지 않고 커서만 옮긴다(pushState 로 쌓아 뒤로 가기가 돌아온다).
     다른 파일이면 도착 화면이 그 줄에 커서를 두도록 한 칸 남기고 떠난다. `note`(R-T3-1)는
     data-jump 뒤에서만 오는 목록 머리글 글 — 같은 파일이면 바로 상태 줄에, 다른 파일이면
     sessionStorage 의 `n` 으로 넘겨 도착 화면(arrive)이 낸다. */
  function go(href,note){
    var u=new URL(href,location.href),m=/^#L(\d+)$/.exec(u.hash),n=m?+m[1]:0;
    shut();
    var l=n&&u.pathname===location.pathname?document.getElementById('L'+n):null;
    if(l){
      if(C.cur()===l){say('지금 줄이 그 자리다');return;}
      try{history.pushState(null,'',location.pathname+location.search+'#L'+n);}catch(err){}
      C.set(l);l.scrollIntoView({block:'center'});
      say(note||'');
      return;
    }
    try{sessionStorage.setItem(GO,JSON.stringify({p:u.pathname,l:n,n:note||''}));}catch(err){}
    location.href=u.toString();
  }
  function trace(op){
    var w=wordAt();
    if(!w){say('커서가 낱말 위에 있지 않다');return;}
    var u=new URL(base,location.href);
    u.searchParams.set('op',op);u.searchParams.set('w',w.w);if(w.n)u.searchParams.set('l',String(w.n));
    var my=++seq;say(NAMES[op]+' 찾는 중 — '+w.w);
    fetch(u.toString(),{cache:'no-store'}).then(function(r){return r.text().then(function(t){return {ok:r.ok,code:r.status,t:t};});})
    .then(function(res){
      if(my!==seq)return;          /* 그 사이 다른 추적을 불렀다 — 옛 응답은 버린다 */
      var tp=document.createElement('template');tp.innerHTML=res.t;
      var root=tp.content.firstElementChild;
      if(!root||!root.classList.contains('trace')){say('추적 실패 — 응답 '+res.code);return;}
      var j=res.ok&&root.getAttribute('data-jump');
      if(j){
        var head=root.querySelector('.trhead'),note=head?head.textContent.trim():'';
        go(j,note);               /* R-T3-1: data-jump 뒤에도 목록 머리글(주석·「커밋 기준」)이 살아야 한다 */
        return;
      }
      say('');
      show(root,w);                /* 실패 조각(404·알림)도 같은 자리에 — 조용히 삼키지 않는다 */
    },function(){if(my===seq)say('추적 실패 — 콘솔에 닿지 못했다');});
  }
  function menu(w){
    var tp=document.createElement('template');
    tp.innerHTML='<div class="trace trmenu"><p class="trhead"><code></code></p><div class="trrows">'+
      ['d','r','i','u'].map(function(k){return '<a class="trow" href="#" data-k="'+k+'"><kbd>'+k+'</kbd><span class="trtext">'+NAMES[OPS[k]]+'</span></a>';}).join('')+
      '</div></div>';
    var root=tp.content.firstElementChild;root.querySelector('code').textContent=w.w;
    show(root,w);
  }
  function take(a){var k=a.getAttribute('data-k');if(k){trace(OPS[k]);return;}go(a.getAttribute('href'));}
  window.addEventListener('keydown',function(e){
    if(!pop||e.isComposing)return;
    if(e.target&&e.target.closest&&e.target.closest(EDIT)){shut();return;}
    var k=e.key;
    /* 겹친 층 Esc(이슈 #20292) — 앞 층이 받았으면 비킨다. 닫으면 연 자리(코드 칸)로 포커스를 돌린다 */
    if(k==='Escape'){
      if(window._kb0?_kb0.takeEsc(e):!e.defaultPrevented&&(e.preventDefault(),true)){
        var was=pop;e.stopImmediatePropagation();shut();if(window._kb0)_kb0.giveBack(was,opener,code);
      }
      return;
    }
    if(k!=='ArrowDown'&&k!=='ArrowUp'&&k!=='Enter')return;
    var rs=rows();if(!rs.length)return;
    e.preventDefault();e.stopImmediatePropagation();
    if(k==='Enter'){if(!e.repeat&&cur>=0)take(rs[cur]);return;}
    pick(cur+(k==='ArrowDown'?1:-1));
  },true);
  document.addEventListener('keydown',function(e){
    if(e.defaultPrevented||e.isComposing)return;
    if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;
    if(e.target&&e.target.closest&&e.target.closest(EDIT))return;
    if(document.body.classList.contains('hk-g'))return;
    var k=e.key||'';k=k.length===1&&k.charCodeAt(0)<127?k:(CODES[e.code]||k);
    var op=OPS[k];if(!op)return;
    e.preventDefault();e.stopImmediatePropagation();
    if(!e.repeat)trace(op);
  });
  document.addEventListener('mousedown',function(e){if(pop&&!pop.contains(e.target))shut();},true);
  document.addEventListener('click',function(e){
    var a=pop&&e.target.closest&&e.target.closest('.tracepop a.trow');if(!a)return;
    if(!a.getAttribute('data-k')&&(e.ctrlKey||e.metaKey||e.shiftKey||e.button))return;   /* 새 탭은 브라우저 몫 */
    e.preventDefault();take(a);
  });
  /* 누른 자리 → {l, col} — 파일 줄·조각 행의 글자 위일 때만(.ln·.bl·링크 위는 아니다). */
  function hit(e){
    var n=null,o=0,p,r;
    if(document.caretPositionFromPoint){p=document.caretPositionFromPoint(e.clientX,e.clientY);if(p){n=p.offsetNode;o=p.offset;}}
    else if(document.caretRangeFromPoint){r=document.caretRangeFromPoint(e.clientX,e.clientY);if(r){n=r.startContainer;o=r.startOffset;}}
    var el=n&&(n.nodeType===1?n:n.parentNode);
    if(!el||!el.closest||el.closest('.ln,.bl,a,button'))return null;
    var l=el.closest('.l');
    if(!l||!code.contains(l)||!(l.parentNode===code||C.row(l)))return null;
    return {l:l,col:colOf(l,n,o)};
  }
  code.addEventListener('click',function(e){
    if(!(e.ctrlKey||e.metaKey)||e.shiftKey||e.altKey||e.button!==0)return;
    var h=hit(e);if(!h)return;
    e.preventDefault();C.set(h.l,h.col);trace('def');
  });
  code.addEventListener('contextmenu',function(e){
    if(e.shiftKey||!matchMedia('(pointer:fine)').matches)return;
    var sel=window.getSelection();if(sel&&!sel.isCollapsed)return;   /* 고른 글이 있으면 복사 메뉴가 먼저다 */
    var h=hit(e);if(!h)return;
    C.set(h.l,h.col);
    var w=wordAt();if(!w)return;
    e.preventDefault();menu(w);
  });
  code.addEventListener('scroll',shut,{passive:true});
  window.addEventListener('resize',shut);
  document.addEventListener('wt:swapped',shut);
  /* 같은 파일 안에서 간 뒤의 뒤로 가기 — 주소의 #L 로 커서를 되돌린다. */
  window.addEventListener('popstate',function(){
    var m=/^#L(\d+)$/.exec(location.hash),l=m&&document.getElementById('L'+m[1]);
    if(l&&C.cur()!==l){C.set(l);l.scrollIntoView({block:'center'});}
  });
  /* 도착 — 추적이 남긴 한 칸이 이 주소(경로·#L)를 가리키면 그 줄에 커서. load 뒤라야 브라우저의
     #L 스크롤보다 늦다(sticky 찾기 띠 밑에 숨지 않게 가운데로 다시 민다). `n`(R-T3-1)이 있으면
     목록 머리글을 상태 줄에 낸다 — 다른 파일로 건너간 data-jump 의 note. */
  function arrive(){
    var g=null;
    try{g=JSON.parse(sessionStorage.getItem(GO)||'null');sessionStorage.removeItem(GO);}catch(err){}
    var l=g&&g.p===location.pathname&&g.l&&location.hash==='#L'+g.l?document.getElementById('L'+g.l):null;
    if(l){C.set(l);l.scrollIntoView({block:'center'});if(g.n)say(g.n);}
  }
  if(document.readyState==='complete')arrive();else window.addEventListener('load',arrive);
})();
