
(function(){
  var f=document.getElementById('codef');if(!f)return;
  var ls=document.querySelectorAll('.code > .l'),txt=[],timer=null,cnt=document.getElementById('codefn');
  /* 찾기 목록(`ls`/`txt`, 파일 줄 전용 — 조각 행은 안 걷는다) 채우기를 함수로 뺀다.
     작업 트리 자동 갱신(wt.js)이 `.code` 의 줄을 갈아 끼우면 이 목록이 옛 줄(끊긴
     노드)을 든 채로 낡는다 — 'wt:swapped' 로 다시 걷는다(#746 Task 7, 판정 P1). */
  function fillTxt(){for(var i=0;i<ls.length;i++){var n=ls[i].querySelector('.ln'),b=ls[i].querySelector('.bl');txt.push(ls[i].textContent.slice((n?n.textContent.length:0)+(b?b.textContent.length:0)).toLowerCase());}}
  fillTxt();
  function go(){
    var q=f.value.trim().toLowerCase(),n=0;
    for(var i=0;i<ls.length;i++){var on=!q||txt[i].indexOf(q)>=0;ls[i].hidden=!on;if(on)n++;}
    if(cnt)cnt.textContent=q?n+'줄 일치':'';
  }
  f.addEventListener('input',function(){clearTimeout(timer);timer=setTimeout(go,150);});
  document.addEventListener('wt:swapped',function(){ls=document.querySelectorAll('.code > .l');txt=[];fillTxt();if(f.value.trim())go();});
})();
(function(){
  /* 걸린 줄 사이 이동(이슈 #380 Task 10) — 걸린 줄이 있을 때만 키를 먹고, 없으면
     그대로 흘려 전역 층이 제 일을 한다. 이 조각은 페이지 본문 안이라 KEYS_JS 보다
     먼저 실린다(실측 오프셋 57,728 < 99,212) — 같은 document 리스너에서 앞서므로
     preventDefault(전역 층의 첫 가드가 defaultPrevented 다) + stopImmediatePropagation
     둘이면 전역 분기가 안 돈다. 대문자는 등재표에 없다 — 여기서 짝으로 파생한다. */
  var f=document.getElementById('codef'),code=document.querySelector('.code');
  function marks(){
    var v=f?f.value.trim():'';
    return Array.prototype.slice.call(document.querySelectorAll(
      v?'.code > .l:not([hidden])':'.code > .l[data-qhit]'));
  }
  function current(m){
    for(var i=0;i<m.length;i++)if(m[i].classList.contains('fcur'))return i;
    return -1;
  }
  /* 이동은 `location.hash=` 로 하지 않는다(2026-09-22 실측): 조각 이동이 ① 입력의 포커스를
     body 로 빼앗아 다음 ↓ 가 페이지 스크롤이 되고 ② 줄을 뷰포트 맨 위로 다시 끌어 sticky 찾기
     띠(67px) 밑에 숨긴다. 대신 표시 클래스(.fcur) + 스크롤 + replaceState 로 주소만
     맞추고, 편집 링크 조각이 듣는 hashchange 는 손으로 쏜다. */
  /* 주소는 파일 줄(id 가 있는 줄)만 싣는다 — diff 조각 행엔 id 가 없으니 주소를 안 바꾼다(`#` 로 비우지
     않는다, 17회차). */
  function hashTo(el){
    if(!el||!el.id)return;
    try{history.replaceState(null,'',location.pathname+location.search+'#'+el.id);
        window.dispatchEvent(new Event('hashchange'));}catch(err){}
  }
  var mseq=0;   /* mark() 순번 — 찾기 칸 Esc 의 되돌리기 타이머가 그 사이 옮긴 커서를 덮지 않게(19회차) */
  function mark(el,center){
    mseq++;
    Array.prototype.forEach.call(document.querySelectorAll('.code .l.fcur'),function(l){l.classList.remove('fcur');});
    el.classList.add('fcur');
    var r=el.getBoundingClientRect(),bar=document.querySelector('.codebar'),
        top=bar?bar.getBoundingClientRect().bottom:0;
    /* 걸린 줄 사이 점프는 가운데로, 한 줄씩 걸을 땐 띠·바닥에 닿을 때만 움직인다 —
       매 줄마다 가운데로 끌면 화면이 줄마다 튄다. */
    if(center||r.top<top+8||r.bottom>innerHeight-8)el.scrollIntoView({block:'center'});
    hashTo(el);
    /* 커서 줄이 바뀌었다 — 줄 blame 의 상태 줄(ANNOT_JS)이 듣는다. 캐럿 이동(code-caret)과 따로 둔다:
       찾기 칸의 ↓↑ 는 캐럿 없이 줄만 옮기고, code-caret 은 Enter 의 몫 판정·w 스택이 쓴다. */
    try{document.dispatchEvent(new Event('code-line'));}catch(err){}
  }
  var anchor='';   /* Ctrl+C 줄 선택용 — 아래 select() */
  /* 줄 = `.code` 의 직계 `.l`(파일 줄) + 줄 blame 이 연 diff 조각의 행(#717 17회차 — 16회차의 「↓ 는 조각을
     건너뛴다」를 뒤집었다: 사용자 답 「열린 diff 안도 ↓↑ 로 걷기」). 문서 순서가 곧 화면 순서다(조각은 소유
     줄 바로 뒤 형제, 좌우 보기가 아니다). 덩어리 머리(`.h`, @@)는 안 걷는다. 하위 선택자(`.code .l`)는
     여전히 안 된다 — blame 페이지·목록의 조각까지 줍는다. **파일 줄 전용으로 남는 곳**: 첫 조각의 찾기
     거름 · n/N 의 marks() · 셋째 조각(선택 확장)의 블록 계산 · ANNOT_JS 의 띠 끼우기. */
  var ROWS='.code > .l:not([hidden]), .code > .diff-frag .diff > .l:not(.h)';
  function lines(){return Array.prototype.slice.call(document.querySelectorAll(ROWS));}
  function isRow(l){return !!(l&&l.classList&&!l.classList.contains('h')&&l.parentNode&&l.parentNode.classList&&l.parentNode.classList.contains('diff')&&l.closest('.code > .diff-frag'));}
  /* 조각 행의 소유 파일 줄 — 조각은 그 줄 바로 뒤 형제다(BLAME_JS open). 파일 줄이면 그 자신. */
  function own(l){if(!isRow(l))return l;var r=l.closest('.diff-frag');while(r&&(r=r.previousElementSibling)){if(r.classList.contains('l'))return r;}return null;}
  /* diff 행 맨 앞 한 글자는 +/-/공백 표시다 — 캐럿·열(goal)은 그 뒤부터 센다(파일 줄과 같은 코드 열) */
  function pad(l){return isRow(l)?1:0;}
  function curEl(){return document.querySelector('.code > .l.fcur, .code > .diff-frag .diff > .l.fcur');}
  function idx(all,id){for(var i=0;i<all.length;i++)if(all[i].id===id)return i;return -1;}
  /* 줄 범위를 **진짜 DOM 선택**으로 잡는다(#717 눈 게이트 7차 2) — 그래야 Ctrl+C 가 그대로
     복사한다(http 오리진이라 clipboard API 가 없다). 줄 번호(.ln)는 user-select:none 이라
     복사본에 안 든다. */
  function select(all,a,b){
    var lo=Math.min(a,b),hi=Math.max(a,b),sel=window.getSelection();if(!sel)return;
    var r=document.createRange(),ln=all[lo].querySelector('.ln');   /* 띠(.bl)는 .ln 앞이라 함께 빠진다 */
    if(ln)r.setStartAfter(ln);else{var p0=pAt(all[lo],pad(all[lo]));r.setStart(p0[0],p0[1]);}   /* diff 행은 표시 글자 뒤부터 */
    r.setEnd(all[hi],all[hi].childNodes.length);
    sel.removeAllRanges();sel.addRange(r);
  }
  function pageLines(){
    var l=curEl()||document.querySelector('.code > .l');
    var h=l?(l.getBoundingClientRect().height||18):18,bar=document.querySelector('.codebar');
    var top=bar?bar.getBoundingClientRect().bottom:0;
    return Math.max(1,Math.floor((innerHeight-top-16)/h)-1);
  }
  /* ── 글자 커서(캐럿, #717 눈 게이트 10차) ───────────────────────────────────────
     낱말 선택(w)이 제대로 되려면 줄 **안**에서 좌우로 움직이는 캐럿이 있어야 한다. 읽기 전용
     본문이라 브라우저는 캐럿을 안 그리므로 접힌 DOM 선택을 캐럿으로 삼고 `.kcaret` 로 자리를
     그린다. ←/→ 글자 · Ctrl+←/→ 낱말 · Home/End 줄 끝 · ↓/↑/PgDn/PgUp 은 열(goal)을 지키며
     걷는다 · Shift 는 닻(anc)에서 캐럿까지 진짜 선택. 마우스 클릭도 캐럿이 된다. */
  var goal=-1,anc=null,kc=null;
  function tn(l){var out=[],w=document.createTreeWalker(l,NodeFilter.SHOW_TEXT),n;while((n=w.nextNode())){if(n.parentNode&&n.parentNode.closest&&n.parentNode.closest('.ln,.bl'))continue;out.push(n);}return out;}
  function ltext(l){return tn(l).map(function(n){return n.nodeValue;}).join('');}
  function pAt(l,col){var ns=tn(l),acc=0;for(var i=0;i<ns.length;i++){var len=ns[i].nodeValue.length;if(col<=acc+len)return [ns[i],col-acc];acc+=len;}return ns.length?[ns[ns.length-1],ns[ns.length-1].nodeValue.length]:[l,l.childNodes.length];}
  function offIn(l,node,off){
    if(node===l){var t=0;for(var k=0;k<Math.min(off,l.childNodes.length);k++){var c=l.childNodes[k];if(!(c.closest&&c.closest('.ln,.bl')))t+=(c.textContent||'').length;}return t;}
    var ns=tn(l),acc=0;for(var i=0;i<ns.length;i++){if(ns[i]===node)return acc+off;acc+=ns[i].nodeValue.length;}return acc;
  }
  function lineOfNode(n){var el=n&&n.nodeType===1?n:(n&&n.parentNode),l=el&&el.closest?el.closest('.l'):null;return l&&((l.parentNode&&l.parentNode.classList&&l.parentNode.classList.contains('code'))||isRow(l))?l:null;}
  function firstCol(l){var t=ltext(l),i=pad(l);while(i<t.length&&(t.charCodeAt(i)===32||t.charCodeAt(i)===9))i++;return i;}
  function isW(t,i){return /[A-Za-z0-9_$À-￿]/.test(t.charAt(i));}
  function caret(){var sel=window.getSelection();if(!sel||!sel.rangeCount)return null;var l=lineOfNode(sel.focusNode);if(!l)return null;return {l:l,col:offIn(l,sel.focusNode,sel.focusOffset)};}
  function drawCaret(l,col){
    if(!code)return;
    if(!kc){kc=document.createElement('div');kc.className='kcaret';code.appendChild(kc);}
    var p=pAt(l,col),r=document.createRange();r.setStart(p[0],p[1]);r.collapse(true);
    var rc=r.getBoundingClientRect(),lr=l.getBoundingClientRect(),cr=code.getBoundingClientRect();
    var x=rc.height?rc.left:lr.left+10,y=rc.height?rc.top:lr.top,h=rc.height||lr.height;
    kc.style.left=(x-cr.left+code.scrollLeft)+'px';kc.style.top=(y-cr.top+code.scrollTop)+'px';
    kc.style.height=h+'px';kc.style.display='block';
  }
  function setCaret(l,col,shift){
    col=Math.max(pad(l),Math.min(col,ltext(l).length));
    var sel=window.getSelection(),p=pAt(l,col);
    if(shift){
      if(!anc){var c0=caret();anc=c0?{l:c0.l,col:c0.col}:{l:l,col:col};}
      var a=pAt(anc.l,anc.col);sel.setBaseAndExtent(a[0],a[1],p[0],p[1]);
    }else{
      anc=null;var r=document.createRange();r.setStart(p[0],p[1]);r.collapse(true);
      sel.removeAllRanges();sel.addRange(r);
    }
    mark(l,false);drawCaret(l,col);
    try{document.dispatchEvent(new Event('code-caret'));}catch(err){}
  }
  function inFind(){return !!f&&document.activeElement===f;}
  function step(dir){
    var m=marks();if(!m.length)return false;
    var i=current(m),n=i<0?(dir>0?0:m.length-1):(i+dir+m.length)%m.length;
    mark(m[n],true);goal=-1;
    if(!inFind())setCaret(m[n],firstCol(m[n]),false);
    return true;
  }
  /* 커서가 없을 때 첫 커서 — 찾기 띠 아래 처음 보이는 줄(없으면 첫 줄). */
  function startCursor(){
    var all=lines();if(!all.length)return false;
    var bar=document.querySelector('.codebar'),top=bar?bar.getBoundingClientRect().bottom:0,pick=all[0];
    for(var i=0;i<all.length;i++){if(all[i].getBoundingClientRect().top>=top){pick=all[i];break;}}
    goal=-1;
    if(inFind())mark(pick,false);else setCaret(pick,firstCol(pick),false);
    return true;
  }
  /* 열(goal)은 **코드 열**로 센다(col - pad) — 파일 줄과 diff 행을 오가도 같은 글자 위에 선다(17회차). */
  function walk(dir,count,shift){
    var all=lines(),i=current(all);if(i<0)return false;
    var n=Math.max(0,Math.min(all.length-1,i+dir*(count||1)));
    var c=caret(),col=goal;
    if(col<0){col=Math.max(0,(c&&c.l===all[i]?c.col:firstCol(all[i]))-pad(all[i]));goal=col;}
    if(inFind()){mark(all[n],false);return true;}
    setCaret(all[n],col+pad(all[n]),shift);
    return true;
  }
  function hmove(dir,shift,word){
    var all=lines(),c=caret(),i;
    if(!c){i=current(all);if(i<0)return false;c={l:all[i],col:firstCol(all[i])};}else i=all.indexOf(c.l);
    if(i<0)return false;
    var t=ltext(c.l),col=c.col,l=c.l,lo=pad(c.l);
    if(word){
      if(dir>0){while(col<t.length&&!isW(t,col))col++;while(col<t.length&&isW(t,col))col++;}
      else{while(col>lo&&!isW(t,col-1))col--;while(col>lo&&isW(t,col-1))col--;}
      if(col===c.col){if(dir>0&&i+1<all.length){l=all[i+1];col=pad(l);}else if(dir<0&&i>0){l=all[i-1];col=ltext(l).length;}}
    }else{
      col+=dir;
      if(col<lo){if(i>0){l=all[i-1];col=ltext(l).length;}else col=lo;}
      else if(col>t.length){if(i+1<all.length){l=all[i+1];col=pad(l);}else col=t.length;}
    }
    goal=Math.max(0,col-pad(l));setCaret(l,col,shift);return true;
  }
  function hedge(end,shift){
    var all=lines(),c=caret(),i;
    if(!c){i=current(all);if(i<0)return false;c={l:all[i],col:pad(all[i])};}
    var t=ltext(c.l),fc=firstCol(c.l),col=end?t.length:(c.col===fc?pad(c.l):fc);
    goal=Math.max(0,col-pad(c.l));setCaret(c.l,col,shift);return true;
  }
  if(code){
    /* 마우스 클릭·끌기도 캐럿이다 — 선택의 focus 를 캐럿으로, anchor 를 닻으로 */
    code.addEventListener('mouseup',function(){
      setTimeout(function(){
        var c=caret();if(!c)return;var sel=window.getSelection();
        if(sel.isCollapsed)anc=null;else{var al=lineOfNode(sel.anchorNode);anc=al?{l:al,col:offIn(al,sel.anchorNode,sel.anchorOffset)}:null;}
        goal=Math.max(0,c.col-pad(c.l));mark(c.l,false);drawCaret(c.l,c.col);
      },0);
    });
  }
  /* 밖(ANNOT_JS·BLAME_JS)에서 커서를 다루는 입구(#717 17회차 — [ ] Esc . , 와 조각 닫기). 커서를 세우면
     캐럿·.fcur·주소·code-caret(w 스택 비우기)이 한 길로 간다. col 을 안 주면 그 줄 첫 글자.
     end(l) 은 그 줄 글자 끝의 화면 x(18회차 — 커서 줄 오른쪽 커밋 힌트가 그 뒤에 선다). 빈 줄이면 줄 번호 오른쪽. */
  window._codeCaret={cur:curEl,own:own,row:isRow,
    end:function(l){
      var p=pAt(l,ltext(l).length),r=document.createRange();r.setStart(p[0],p[1]);r.collapse(true);
      var q=r.getBoundingClientRect(),ln=l.querySelector('.ln');
      return q.height?q.right:(ln?ln.getBoundingClientRect().right:l.getBoundingClientRect().left);
    },
    set:function(l,col){goal=-1;setCaret(l,col==null?firstCol(l):col,false);},
    col:function(){var c=caret();return c?c.col:-1;}};
  /* 닿은 줄 고르기(이슈 #1720 ⑤) — 검색 결과 등 주소 `#L<n>` 으로 닿으면 그 줄을 커서 줄(.fcur)로 세워 가운데로 굴리고,
     닿은 줄 표시(.qland)를 달고, 그 줄 안의 `q` 글자를 **진짜 DOM 선택**으로 잡는다(Ctrl+C 가 그대로 복사한다). `q` 가
     없거나 그 줄에 없으면 줄 글자 전체(들여쓰기 뒤)를 고른다. 대소문자는 `c`(s 구분·i 무시·그 밖은 대문자가 있을 때만),
     `mode=re` 면 정규식으로 본다. 끝 문장부호를 뗀 꼴도 본다(창의 코드 갈래가 뗀 말로 찾았을 수 있다).
     첫 싣기, 주소 조각만 바뀐 이동(popstate·hashchange — 창이 같은 파일의 다른 줄로 보낼 때)을 다 받는다. popstate 는
     trace.js 의 되돌리기보다 먼저 등록돼 먼저 돈다. 커서를 옮길 때마다 hashTo 가 쏘는 hashchange 는 손으로 쏜 것이라
     (`isTrusted` 거짓) 받지 않는다. 브라우저의 조각 스크롤은 이 이벤트들 뒤에도 줄을 맨 위로 붙인다(사본 콘솔 실측:
     같은 파일 안 이동에서 줄 top 76px) — 다음 틈에 한 번 더 가운데로 민다. */
  function qcols(t,lo){
    var p=new URLSearchParams(location.search),q=p.get('q')||'',c=p.get('c');
    if(!q)return null;
    if(p.get('mode')==='re'){
      try{var m=new RegExp(q,c==='s'||(c!=='i'&&q!==q.toLowerCase())?'':'i').exec(t.slice(lo));
        if(m&&m[0])return [lo+m.index,lo+m.index+m[0].length];}catch(err){}
      return null;
    }
    var tries=[q,q.replace(/[.,!?。"'”’\s]+$/,'').replace(/^["'“‘\s]+/,'')];
    for(var k=0;k<tries.length;k++){
      var w=tries[k];if(!w)continue;
      var cs=c==='s'||(c!=='i'&&w!==w.toLowerCase()),i=(cs?t:t.toLowerCase()).indexOf(cs?w:w.toLowerCase(),lo);
      if(i>=0)return [i,i+w.length];
    }
    return null;
  }
  function land(){
    var m=/^#L(\d+)$/.exec(location.hash),l=m&&document.getElementById('L'+m[1]);
    if(!l||l.hidden||l.classList.contains('fcur'))return;
    Array.prototype.forEach.call(document.querySelectorAll('.code > .l.qland'),function(x){x.classList.remove('qland');});
    var t=ltext(l),lo=firstCol(l),se=qcols(t,lo)||[lo,t.length];
    mark(l,true);l.classList.add('qland');goal=-1;
    var sel=window.getSelection();if(!sel)return;
    if(se[1]>se[0]){
      var a=pAt(l,se[0]),b=pAt(l,se[1]);sel.setBaseAndExtent(a[0],a[1],b[0],b[1]);anc={l:l,col:se[0]};
      /* 긴 줄이면 고른 글자가 보이게 가로로도 민다 */
      var rr=sel.getRangeAt(0).getBoundingClientRect(),cr=code.getBoundingClientRect();
      if(rr.right>cr.right-8||rr.left<cr.left)code.scrollLeft+=rr.left-cr.left-Math.max(40,(cr.width-rr.width)/2);
    }else{setCaret(l,lo,false);}
    drawCaret(l,se[1]);
    try{document.dispatchEvent(new Event('code-caret'));}catch(err){}
  }
  function center(){var l=document.querySelector('.code > .l.qland.fcur');if(l)l.scrollIntoView({block:'center'});}
  function nav(e){if(e&&!e.isTrusted)return;land();setTimeout(center,0);}
  if(code){
    land();
    window.addEventListener('popstate',nav);window.addEventListener('hashchange',nav);
    /* 첫 싣기도 브라우저의 조각 스크롤이 우리 가운데 굴리기보다 늦을 수 있다 — load 뒤 한 번 더 */
    window.addEventListener('load',center);
  }
  document.addEventListener('keydown',function(e){
    /* `e.repeat` 를 여기서 통째로 거르지 않는다(#717 눈 게이트 6차 실측) — 화살표를 길게
       누르면 반복 keydown 이 이 처리기를 지나쳐 기본 동작(페이지 스크롤)으로 떨어졌다.
       화살표는 반복도 먹고(길게 누르면 줄이 흐른다), n/N 만 아래서 반복을 거른다. */
    if(e.defaultPrevented||e.isComposing)return;
    var editing=!!(e.target&&e.target.closest&&e.target.closest('input,textarea,select,[contenteditable]'));
    /* 글자는 물리 자리로 읽는다(kbdbase ch — 한글 자판의 ㄷ·ㅜ 도 e·n, 이슈 #20292). 대문자도 소문자로 오니 N 은 Shift 로 가른다 */
    var K0=window._kb0,kc=K0&&K0.ch?K0.ch(e):String(e.key||'').toLowerCase();
    /* Ctrl+C 에 선택이 없으면 커서 줄을 선택해 두고 기본 복사에 맡긴다(7차 2) — 막지 않는다. */
    if((e.ctrlKey||e.metaKey)&&!e.altKey&&kc==='c'&&!editing){
      var sel=window.getSelection(),all=lines(),i=current(all);
      if(i>=0&&(!sel||sel.isCollapsed))select(all,i,i);
      return;
    }
    /* ←/→ 는 Ctrl(낱말 단위)도 받으므로 수식키 가드 앞에서 본다 */
    if(!editing&&!e.altKey&&(e.key==='ArrowLeft'||e.key==='ArrowRight')){
      if(hmove(e.key==='ArrowRight'?1:-1,e.shiftKey,e.ctrlKey||e.metaKey)){e.preventDefault();e.stopImmediatePropagation();}
      return;
    }
    if(e.ctrlKey||e.metaKey||e.altKey)return;
    /* 찾기 칸 **안**에서는 ↓/↑ 가 걸린 줄 사이를 오간다(#717 눈 게이트 4차 — 트리 필터와
       같은 손). 포커스는 칸에 남아 계속 칠 수 있고, Enter 는 종전대로 서버(`?f=`) 제출이다.
       Esc 는 **필터를 풀되 커서를 그 줄에 남긴다**(5차) — 이어서 칸 밖 ↓/↑ 가 전 줄을 걷는다. */
    if(f&&e.target===f){
      if(e.key==='Escape'){
        if(e.repeat)return;
        e.preventDefault();e.stopImmediatePropagation();
        var keep=curEl();
        if(f.value){f.value='';f.dispatchEvent(new Event('input',{bubbles:true}));}
        f.blur();
        /* 거름 해제(150ms 디바운스) 뒤 다시 자리 잡기 — 그 사이 커서가 옮겨 갔으면(칸 밖 ↓·f 뒤 ↓·클릭) 그쪽이
           이긴다(19회차: 옛 줄로 되돌리면 방금 옮긴 커서가 사라진다 — r13 이 이 틈을 밟아 간헐 실패했다). */
        var at=mseq;
        if(keep)setTimeout(function(){if(mseq!==at)return;setCaret(keep,firstCol(keep),false);keep.scrollIntoView({block:'center'});},170);
        return;
      }
      if(e.key!=='ArrowDown'&&e.key!=='ArrowUp')return;
      /* 걸린 줄이 없으면(빈 칸·검색어 없음) 커서 줄 걷기로 — 커서가 없으면 화면 첫 줄에
         세운다(9차 답: "f 누른 뒤 아무 입력 없이 ↓ 가 동작 안 한다"는 막은 게 아니라 빈틈이었다). */
      var dir=e.key==='ArrowDown'?1:-1;
      if(step(dir)||walk(dir,1,false)||startCursor()){e.preventDefault();e.stopImmediatePropagation();f.focus({preventScroll:true});}
      return;
    }
    if(editing)return;
    /* 커서 걷기(5차)·페이지 단위(7차 1)·Shift 로 범위 선택(7차 2). */
    if(e.key==='ArrowDown'||e.key==='ArrowUp'||e.key==='PageDown'||e.key==='PageUp'){
      var down=e.key==='ArrowDown'||e.key==='PageDown',page=e.key==='PageDown'||e.key==='PageUp';
      if(walk(down?1:-1,page?pageLines():1,e.shiftKey)){e.preventDefault();e.stopImmediatePropagation();}
      return;
    }
    if(e.key==='Home'||e.key==='End'){
      if(hedge(e.key==='End',e.shiftKey)){e.preventDefault();e.stopImmediatePropagation();}
      return;
    }
    /* Esc: 선택을 캐럿으로 접는다(커서는 남는다) */
    if(e.key==='Escape'&&!e.repeat){
      var c2=caret(),s2=window.getSelection();
      if(c2&&s2&&!s2.isCollapsed){setCaret(c2.l,c2.col,false);e.preventDefault();}
      return;
    }
    /* g 를 누른 뒤 1.5초(body.hk-g) 동안의 글자는 전역 화면 이동(KEYS_JS) 몫이다(#749 결정 749.7 —
       이 자리가 g e·g n 을 가로챘다). 화살표·Home/End·Esc 는 위에서 이미 끝났다. */
    if(document.body.classList.contains('hk-g'))return;
    /* e: 커서 줄로 편집기(code-server)를 연다(7차 3) — 머리의 편집 링크(gotoLineMode)가 이미
       hashchange 로 :줄:1 을 물고 있다(위 apply). 링크가 없는 ref(워크트리 없음·sha 뷰)면 흘린다.
       이 주석에 그 링크의 라벨 글자를 쓰지 마라 — 「링크 없는 ref 엔 그 글자가 없다」 그물이 있다. */
    if(kc==='e'&&!e.shiftKey&&!e.repeat){
      var ed=document.querySelector('.acts a[href*="gotoLineMode"]');
      if(ed){
        e.preventDefault();e.stopImmediatePropagation();
        /* 커서가 diff 조각 행이면 그 조각의 소유 파일 줄로 연다(17회차) — 조각 행은 옛 커밋의 글자라
           지금 파일에 그 줄이 없다. 주소(#L)를 소유 줄로 맞추면 넷째 조각의 apply 가 링크의 :줄:1 을 고친다. */
        var ce=curEl();if(ce&&isRow(ce))hashTo(own(ce));
        window.open(ed.getAttribute('href'),'_blank','noopener');
      }
      return;
    }
    if(kc!=='n')return;
    if(e.repeat||!marks().length)return;
    e.preventDefault();e.stopImmediatePropagation();
    step(e.shiftKey?-1:1);
  });
})();
(function(){
  /* 선택 확장·축소(#717 눈 게이트 8차 — IntelliJ 의 Extend/Shrink Selection). 브라우저는
     Ctrl+W 를 탭 닫기로 예약해 가로챌 수 없으므로 w / Shift+W (+ Alt+Shift+→/←).
     구문 트리는 없다 — **글자로** 층을 만든다: 낱말 → 따옴표 안/밖 → 괄호 안/밖(바깥으로
     반복) → 줄(다듬은/전체) → 들여쓰기 블록(몸통/머리 포함, 바깥으로 반복) → 파일 전체.
     후보를 전부 만들고 **현재 선택을 품는 가장 작은 것**을 고른다 — 순서를 손으로 안 정한다.
     축소는 스택 pop(IntelliJ 와 같다). 캐럿은 마우스 클릭의 접힌 선택에서 읽고, 없으면 커서
     줄(.fcur)의 다듬은 줄에서 시작한다. */
  var code=document.querySelector('.code');if(!code)return;
  var stack=[];
  function lineEls(){return Array.prototype.slice.call(code.querySelectorAll(':scope > .l'));}
  function textNodes(l){
    var out=[],w=document.createTreeWalker(l,NodeFilter.SHOW_TEXT),n;
    while((n=w.nextNode())){if(n.parentNode&&n.parentNode.closest&&n.parentNode.closest('.ln,.bl'))continue;out.push(n);}
    return out;
  }
  function lineText(l){return textNodes(l).map(function(n){return n.nodeValue;}).join('');}
  function pointAt(l,col){
    var ns=textNodes(l),acc=0;
    for(var i=0;i<ns.length;i++){var len=ns[i].nodeValue.length;if(col<=acc+len)return [ns[i],col-acc];acc+=len;}
    return ns.length?[ns[ns.length-1],ns[ns.length-1].nodeValue.length]:[l,l.childNodes.length];
  }
  function offsetIn(l,node,off){
    if(node===l){var ns0=textNodes(l),t=0;for(var k=0;k<Math.min(off,l.childNodes.length);k++){var c=l.childNodes[k];if(!(c.closest&&c.closest('.ln,.bl')))t+=(c.textContent||'').length;}return t;}
    var ns=textNodes(l),acc=0;
    for(var i=0;i<ns.length;i++){if(ns[i]===node)return acc+off;acc+=ns[i].nodeValue.length;}
    return acc;
  }
  function isRow(l){var c=window._codeCaret;return !!(c&&c.row(l));}
  function lineOf(node){var el=node&&node.nodeType===1?node:(node&&node.parentNode),l=el&&el.closest?el.closest('.l'):null;return l&&((l.parentNode&&l.parentNode.classList&&l.parentNode.classList.contains('code'))||isRow(l))?l:null;}
  /* 모델 = 파일 줄 전부. 캐럿이 줄 blame 의 diff 조각 행이면(17회차) **그 행 하나짜리** — 층이 낱말·따옴표·
     괄호·줄까지만 선다(블록·파일 층은 안 만든다). lead 는 행 맨 앞 +/-/공백 표시 한 글자. */
  function model(row){
    var ls=row?[row]:lineEls(),texts=ls.map(lineText),pre=[0];
    for(var i=0;i<texts.length;i++)pre.push(pre[i]+texts[i].length+1);
    return {ls:ls,texts:texts,pre:pre,all:texts.join('\n'),lead:row?1:0};
  }
  function toAbs(m,li,col){return m.pre[li]+col;}
  function toPos(m,abs){var lo=0,hi=m.ls.length-1;while(lo<hi){var mid=(lo+hi+1)>>1;if(m.pre[mid]<=abs)lo=mid;else hi=mid-1;}return [lo,Math.min(abs-m.pre[lo],m.texts[lo].length)];}
  function current(m){
    var sel=window.getSelection();if(!sel||!sel.rangeCount)return null;
    var r=sel.getRangeAt(0),a=lineOf(r.startContainer),b=lineOf(r.endContainer);
    if(!a||!b)return null;
    var ai=m.ls.indexOf(a),bi=m.ls.indexOf(b);if(ai<0||bi<0)return null;
    return {s:toAbs(m,ai,offsetIn(a,r.startContainer,r.startOffset)),e:toAbs(m,bi,offsetIn(b,r.endContainer,r.endOffset))};
  }
  function apply(m,S){
    var p1=toPos(m,S.s),p2=toPos(m,S.e),r=document.createRange(),x=pointAt(m.ls[p1[0]],p1[1]),y=pointAt(m.ls[p2[0]],p2[1]);
    r.setStart(x[0],x[1]);r.setEnd(y[0],y[1]);
    var sel=window.getSelection();sel.removeAllRanges();sel.addRange(r);
    var top=m.ls[p1[0]].getBoundingClientRect(),bar=document.querySelector('.codebar'),
        lim=bar?bar.getBoundingClientRect().bottom:0;
    if(top.top<lim||top.bottom>innerHeight)m.ls[p1[0]].scrollIntoView({block:'center'});
  }
  var WORD=/[A-Za-z0-9_$À-￿]/;
  function candidates(m,S){
    var out=[],all=m.all,p=toPos(m,S.s),li=p[0],col=p[1],t=m.texts[li];
    function add(s,e){if(s<=S.s&&e>=S.e&&(e-s)>(S.e-S.s))out.push({s:s,e:e});}
    /* 낱말 → 이음표 식별자(`data-locations`) → 점 식별자(`a.b.c`) — S 를 품는 같은 줄의 연속
       (10차 답: `data-locations:` 의 `:` 는 낱말이 아니다). 키보드 커서 줄에서 시작한 S(fromLine)
       는 어느 낱말인지 모르므로 다듬은 줄부터다. */
    var p2=toPos(m,S.e);
    if(!S.fromLine&&p2[0]===li){
      var RUNS=[WORD,/[A-Za-z0-9_$À-￿-]/,/[A-Za-z0-9_$À-￿.-]/];
      for(var ri=0;ri<RUNS.length;ri++){
        var R=RUNS[ri],a=col,b=p2[1];
        while(a>0&&R.test(t.charAt(a-1)))a--;
        while(b<t.length&&R.test(t.charAt(b)))b++;
        /* 이음표·점은 안쪽에만 — 가장자리의 `-`·`.` 은 떼어 낸다 */
        while(b>a&&/[.-]/.test(t.charAt(b-1)))b--;
        while(b>a&&/[.-]/.test(t.charAt(a)))a++;
        if(b>a)add(toAbs(m,li,a),toAbs(m,li,b));
      }
      if(S.s===S.e){
        var a2=col,b2=col;
        while(a2>0&&!/\s/.test(t.charAt(a2-1))&&!WORD.test(t.charAt(a2-1)))a2--;
        while(b2<t.length&&!/\s/.test(t.charAt(b2))&&!WORD.test(t.charAt(b2)))b2++;
        if(b2>a2&&!(a2<col&&col<b2&&false))add(toAbs(m,li,a2),toAbs(m,li,b2));
      }
    }
    /* 따옴표(한 줄) — 캐럿을 품는 가장 안쪽 짝. 커서 줄 시작(fromLine)은 건너뛴다 —
       줄 첫 글자가 따옴표면 줄보다 그 문자열이 먼저 잡힌다(실측 `"false"`). */
    var qs=S.fromLine?[]:['"',"'",'`'];
    for(var qi=0;qi<qs.length;qi++){
      var q=qs[qi],idx=[],k=-1;
      while((k=t.indexOf(q,k+1))>=0){if(k>0&&t.charAt(k-1)==='\\')continue;idx.push(k);}
      for(var j=0;j+1<idx.length;j+=2){
        var o=toAbs(m,li,idx[j]),c=toAbs(m,li,idx[j+1]);
        if(o<=S.s&&c+1>=S.e){add(o+1,c);add(o,c+1);}
      }
    }
    /* 괄호 — 캐럿 앞으로 짝 안 맞는 여는 괄호를 찾고 그 닫는 짝까지, 바깥으로 반복 */
    var OPEN={'(':')','[':']','{':'}'},CLOSE={')':'(',']':'[','}':'{'};
    var from=S.s,guard=0;
    while(guard++<40){
      var depth=0,o2=-1;
      for(var i=from-1;i>=0;i--){var ch=all.charAt(i);if(CLOSE[ch])depth++;else if(OPEN[ch]){if(depth===0){o2=i;break;}depth--;}}
      if(o2<0)break;
      var want=OPEN[all.charAt(o2)],d2=0,c2=-1;
      for(var i2=o2+1;i2<all.length;i2++){var ch2=all.charAt(i2);if(ch2===all.charAt(o2))d2++;else if(ch2===want){if(d2===0){c2=i2;break;}d2--;}}
      if(c2<0)break;
      if(o2<=S.s&&c2+1>=S.e){add(o2+1,c2);add(o2,c2+1);}
      from=o2;
    }
    /* 줄 — 다듬은 줄, 전체 줄(diff 행은 표시 글자 뒤부터) */
    var lead=m.lead,tl=t.slice(lead),ls=lead+tl.length-tl.replace(/^\s+/,'').length,le=t.replace(/\s+$/,'').length;
    add(toAbs(m,li,ls),toAbs(m,li,le));add(toAbs(m,li,lead),toAbs(m,li,t.length));
    if(lead)return out;
    /* 들여쓰기 블록 — 현재 층부터 바깥 층으로 */
    function ind(x){var s2=m.texts[x];if(!s2.trim())return -1;return s2.length-s2.replace(/^\s+/,'').length;}
    var lvl=ind(li);if(lvl<0){for(var u=li-1;u>=0&&lvl<0;u--)lvl=ind(u);}
    /* 문장 — 현재 줄 + **더 깊이** 들여쓴 이어지는 줄(여러 줄 인자·체인). 이게 없으면
       전체 줄에서 곧장 바깥 블록으로 뛴다(실측: 한 줄 → enum 몸통 9만 자). */
    var e5=li;
    while(e5+1<m.texts.length&&(ind(e5+1)>lvl||ind(e5+1)<0))e5++;
    while(e5>li&&ind(e5)<0)e5--;
    /* 같은 깊이의 닫는 줄(`)`·`);`·`},`)은 문장의 꼬리다 */
    if(e5+1<m.texts.length&&ind(e5+1)===lvl&&/^[\s\])};,]*$/.test(m.texts[e5+1]))e5++;
    if(e5>li)add(toAbs(m,li,0),toAbs(m,e5,m.texts[e5].length));
    var seen={};
    while(lvl>=0&&!seen[lvl]){
      seen[lvl]=1;
      var s3=li,e3=li;
      while(s3>0&&(ind(s3-1)>=lvl||ind(s3-1)<0))s3--;
      while(e3+1<m.texts.length&&(ind(e3+1)>=lvl||ind(e3+1)<0))e3++;
      while(e3>s3&&ind(e3)<0)e3--;   /* 꼬리 빈 줄은 뺀다 */
      add(toAbs(m,s3,0),toAbs(m,e3,m.texts[e3].length));
      var h=s3-1;
      if(h>=0&&ind(h)>=0&&ind(h)<lvl){
        var e4=e3;
        if(e4+1<m.texts.length&&ind(e4+1)===ind(h)&&/^[\s\])}]*$/.test(m.texts[e4+1]))e4++;   /* 닫는 괄호 줄 */
        add(toAbs(m,h,0),toAbs(m,e4,m.texts[e4].length));
        li=h;lvl=ind(h);
      }else break;
    }
    add(0,all.length);
    return out;
  }
  function extend(){
    /* 어느 모델인가 — 선택의 시작이 조각 행이면 그 행, 선택이 없고 커서가 조각 행이어도 그 행 */
    var sel=window.getSelection(),r0=sel&&sel.rangeCount?sel.getRangeAt(0):null,a=r0?lineOf(r0.startContainer):null,
        c=window._codeCaret,cur=c?c.cur():code.querySelector(':scope > .l.fcur'),
        row=a?(isRow(a)?a:null):(isRow(cur)?cur:null);
    var m=model(row);if(!m.ls.length)return false;
    var S=current(m);
    if(!S){
      var l=row||cur;if(!l||m.ls.indexOf(l)<0)return false;
      var li=m.ls.indexOf(l),t=m.texts[li],tl=t.slice(m.lead),ls=m.lead+tl.length-tl.replace(/^\s+/,'').length;
      S={s:toAbs(m,li,ls),e:toAbs(m,li,ls),fromLine:true};
    }
    S.row=row;
    var cands=candidates(m,S);if(!cands.length)return false;
    cands.sort(function(a,b){return (a.e-a.s)-(b.e-b.s);});
    stack.push(S);apply(m,cands[0]);return true;
  }
  function shrink(){
    if(!stack.length)return false;
    var S=stack.pop();
    if(S.row&&!S.row.isConnected){stack=[];return false;}   /* 조각이 갈렸다 — 옛 행 기준 자리는 뜻을 잃었다 */
    apply(model(S.row),S);return true;
  }
  document.addEventListener('keydown',function(e){
    if(e.defaultPrevented||e.isComposing||e.repeat)return;
    if(e.target&&e.target.closest&&e.target.closest('input,textarea,select,[contenteditable]'))return;
    /* 글자는 물리 자리로 읽는다(kbdbase ch — 한글 자판의 ㅈ 도 w, 이슈 #20292). W 는 Shift 로 가른다 */
    var K0=window._kb0,kc=K0&&K0.ch?K0.ch(e):String(e.key||'').toLowerCase();
    var grow=(kc==='w'&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!e.shiftKey)||(e.key==='ArrowRight'&&e.altKey&&e.shiftKey),
        back=(kc==='w'&&e.shiftKey&&!e.ctrlKey&&!e.metaKey&&!e.altKey)||(e.key==='ArrowLeft'&&e.altKey&&e.shiftKey);
    if(!grow&&!back)return;
    if(!e.altKey&&document.body.classList.contains('hk-g'))return;   /* g w 는 전역 화면 이동(#749) */
    if(grow?extend():shrink()){e.preventDefault();e.stopImmediatePropagation();}
  });
  /* 마우스로 새 캐럿을 찍거나 키보드로 캐럿을 옮기면 스택은 뜻을 잃는다. 작업 트리
     자동 갱신(wt.js)이 줄을 갈아 끼워도 같다 — 쌓인 자리(문자 offset)가 이제는
     다른 내용을 가리키고, 조각 행 기준(`S.row`)이었다면 그 노드 자체가 끊긴다
     (#746 Task 7, 판정 P1). */
  code.addEventListener('mousedown',function(){stack=[];});
  document.addEventListener('code-caret',function(){stack=[];});
  document.addEventListener('wt:swapped',function(){stack=[];});
})();
(function(){
  /* 행 번호 전달(spec 4-4) — 서버는 #L<n> 을 못 본다(브라우저가 안 보낸다). 편집 링크
     (code-server payload 의 openFile)에 현재 앵커의 :행:1 을 끼운다. gotoLineMode 는
     code_url 이 항상 싣는다 — 없으면 ':12' 가 파일명 일부로 붙어 빈 파일이 열린다. */
  var a=document.querySelector('.acts a[href*="gotoLineMode"]');if(!a)return;
  var base=a.getAttribute('href');
  a.title='code-server 에서 커서 줄로 열기 (e)';   /* 단축키는 이 스크립트가 살아 있을 때만 — 서버 title 엔 없다 */
  function apply(){
    var m=/^#L(\d+)$/.exec(location.hash);
    if(!m){a.setAttribute('href',base);return;}
    try{
      var u=new URL(base,location.href),p=JSON.parse(u.searchParams.get('payload'));
      for(var i=0;i<p.length;i++){if(p[i][0]==='openFile')p[i][1]=p[i][1].replace(/(:\d+:\d+)?$/,':'+m[1]+':1');}
      u.searchParams.set('payload',JSON.stringify(p));a.setAttribute('href',u.toString());
    }catch(e){a.setAttribute('href',base);}
  }
  apply();window.addEventListener('hashchange',apply);
})();
