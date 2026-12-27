
/* 늘 실리는 키 바탕(이슈 #2345 판단 26·27·28) — 단축키를 꺼도 남는 키만 여기 둔다. 셸 번들 끝 쪽 조각이라(뒤는 palette.js 하나)
   키 자산(keys.js — 켬일 때만 실린다)보다 먼저 돌고, 그 문서 keydown 듣개보다 먼저 달린다.
     · 행 모집단(ROWSEL·rowEntry·rows …) — keys.js 에서 글자 그대로 옮겼다. j/k 가 걷는 행과 거르기 칸 ↓ 가 가는
       행이 같은 판정이어야 해서(ESQD-141) 한 곳에만 둔다. keys.js 는 window._kb0 에서 받아 쓴다.
     · Esc 복귀(판단 26) — 글 칸에서 Esc 는 들어오기 전 자리로 포커스를 돌린다(지금까지는 blur 로 body). 목록 거르기 칸
       ([data-wd-filter])의 Esc 는 공용 모듈(web/filterbox.js, 이슈 #20007 판 3 판단 28) 몫이다 — 한 번 지우고 두 번째에 칸을
       나간다. 모듈이 칸 자리에서 기본 동작을 막으므로 여기는 비킨다(모듈을 안 붙인 칸만 글 칸처럼 복귀).
     · 거르기 칸([data-wd-filter]) 안 ↓·Enter(판단 27) — 걸린 첫 행으로 가기·열기. 모듈을 붙인 칸의 Enter 는 모듈이 먼저 막는다.
     · a.kjump — 겹친 칸으로 뛰는 링크(/keys).
     · 키 글자 읽기 ch(e)(한글 자판은 물리 자리로)와 Shift 두 번(검색 창) — keys.js 에서 옮겼다. Ctrl+K(palette.js, 셸
       번들에서 이 조각 바로 뒤)도 ch 로 읽는다. 판단 28 이 이 둘을 끔에서도 남는 키로 정했다.
   글자 하나 키는 여기 두지 않는다 — WCAG 2.1.4 가 끌 수 있어야 한다는 것은 그쪽이다(판단 28). */
(function(){
  if(window._kb0)return;
  var EDIT='input,textarea,select,[contenteditable]';
  var ROWSEL='.rows .row, a.row, .row.drow, [data-rows] > *, .tilegrid > *, [data-nav-item]';
  /* 스스로 포커스를 받는 항목(이슈 #1077, 계획서 #1055 §3.4 roving tabindex) — 타일과 data-nav-item.
     행 안 첫 링크에 포커스를 두면 Enter 가 엉뚱한 곳을 연다(행의 주 동작이 그 링크가 아닐 때).
     이 항목들은 항목 자체가 포커스를 받고 Enter 가 주 링크(data-nav-main, 없으면 첫 링크)를 누른다. */
  var SELF='.tilegrid > *, [data-nav-item]';
  /* Esc 를 제 층이 받는 곳 — 대화 상자와 검색 창(뜬 창·시트·/search 페이지 꼴). 그 안의 칸은 손대지 않는다. */
  var LAYER='dialog, .sw-layer, .sw-sheet, [data-swpage]';
  function vis(el){return !!el&&el.offsetParent!==null;}
  /* 접힌 details 안쪽은 이 브라우저에서 offsetParent 도 좌표도 살아 있다(안 그려질 뿐이다) —
     그릴지는 checkVisibility 가 안다. 행 모집단(rows)이 접힌 곳의 행·링크를 거르는 데 쓴다. */
  function shown(el){return vis(el)&&(!el.checkVisibility||el.checkVisibility());}
  /* 키 이벤트를 글자로 — key 가 출력 가능한 ASCII 한 글자면 그 값, 아니면(Process·자모) e.code 물리 키로(keys.js·palette.js 가 쓴다) */
  var CODES={Comma:',',Period:'.',Semicolon:';',Slash:'/',BracketLeft:'[',BracketRight:']'};
  function ch(e){
    var k=e.key||'';
    if(k.length===1){var c=k.charCodeAt(0);if(c>=32&&c<127)return k.toLowerCase();}
    var code=e.code||'';
    if(code.indexOf('Key')===0&&code.length===4)return code.charAt(3).toLowerCase();
    if(code.indexOf('Digit')===0&&code.length===6)return code.charAt(5);
    if(code==='Slash'&&e.shiftKey)return '?';
    return CODES[code]||'';
  }
  /* 글을 쓰는 칸인가 — 요소로 잰다(keys.js inEdit 가 e.target 으로 부른다). */
  function isEdit(t){
    var el=t&&t.closest&&t.closest(EDIT);
    if(!el)return false;
    /* 체크박스·라디오는 글을 쓰는 칸이 아니다 — 접기·토글에 포커스가 있어도 j/k·g·Esc 가 제 일을 한다(#780 3f) */
    return !(el.tagName==='INPUT'&&/^(checkbox|radio)$/i.test(el.type||''));
  }
  function linkOf(r){
    return r.matches('a[href]')?r:(r.querySelector('.row-name a[href]')||r.querySelector('a[href]'));
  }
  /* 후보 하나가 목록 행인가 — 행과 포커스 대상(link)을 돌려준다, 아니면 null. rows() 와
     rowHolding() 이 같은 이 판정을 쓴다(따로 적으면 j/k 가 안 걷는 자식을 행으로 세게 된다).
     .row.drow(결정 행, 이슈 #404 R14)와 tabindex="-1" 행은 상세로 이어지는
     링크가 없어 행 자체가 포커스 대상이다. 접힌 곳의 행은 모집단에서 빠지고,
     접힌 곳의 링크는 포커스를 못 받아 j 가 거기서 멈추므로 링크로 치지 않는다 —
     그때 스스로 포커스를 받는 행은 행 자체로 가고 나머지는 건너뛴다. */
  function rowEntry(r){
    if(!shown(r))return null;
    /* 타일 안의 행(배치 타일의 지난 실행 등)은 항목이 아니다 — 타일이 항목이다(#1078). 세면 cur() 가 바깥 타일을
       먼저 잡아 j 가 그 안 첫 행에 갇힌다. 카드 안 행이 항목인 화면은 .tilegrid 대신 .cardgrid 를 쓴다. */
    if(!r.matches(SELF)&&r.parentElement&&r.parentElement.closest('.tilegrid > *'))return null;
    var a=linkOf(r);
    if(a&&!shown(a))a=null;
    if(r.matches(SELF)||(!a&&(r.matches('.drow')||r.getAttribute('tabindex')==='-1')))a=r;
    return a?{row:r,link:a}:null;
  }
  function rows(){
    var out=[];
    /* [data-rows] 는 자식 하나하나가 행인 목록(이슈 #780 3k)이다. querySelectorAll 은
       원소를 한 번만 내므로 선택자가 겹쳐도(.rows 안의 .drow, [data-rows] 안의 .row)
       중복되지 않는다. */
    document.querySelectorAll(ROWSEL).forEach(function(r){
      var e=rowEntry(r);
      if(e)out.push(e);
    });
    return out;
  }
  /* el 을 품은 목록 행 — rows() 가 걷는 것 가운데 가장 바깥(cur() 이 고르는 행과 같다).
     걷지 않는 자식(추가 폼, 접기의 summary)은 후보 선택자에 걸려도 행이 아니다. */
  function rowHolding(el){
    var hit=null;
    for(var c=el&&el.closest?el.closest(ROWSEL):null;c;c=c.parentElement?c.parentElement.closest(ROWSEL):null)
      if(rowEntry(c))hit=c;
    return hit;
  }
  /* 이름 충돌 수리(2026-09-08, Task 9 라이브 게이트 실측) — 이 함수는 원래
     `go(rs,i)` 였다. 아래쪽 화면 이동용 `go(u)`(커밋 338931d7b, PANEL_JS
     오프셋)가 **같은 스코프에 같은 이름**으로 또 선언되면서, 함수 선언은
     이름이 겹치면 나중 것이 스코프 전체를 덮어써 `move()` 안의 호출도
     전부 `go(u)` 로 갔다 — `i+d`(정수)가 `u` 자리에 들어가 무시되고
     `rs`(행 배열)가 `location.href` 에 배정돼 `[object Object],...` 로
     내비게이션했다. pytest 는 문자열만 재 못 잡았고(그물이 이름값을 하는지
     기록: mutation 이 아니라 실제 결함), 브라우저 게이트(decision-keys.mjs
     시나리오 a)가 처음으로 잡았다 — 이 화면(#404)뿐 아니라 j/k 를 쓰는
     **모든** 화면이 같은 결함이었다(제자리 실측: /issues 에서도 재현).
     이름만 갈라 재발을 막는다(호출부도 2곳 함께). */
  function focusRow(rs,i){
    if(i<0||i>=rs.length)return;
    var l=rs[i].link;
    if(l===rs[i].row&&!l.hasAttribute('tabindex'))l.setAttribute('tabindex','-1');
    l.focus({preventScroll:true});
    rs[i].row.scrollIntoView({block:'nearest'});
  }
  /* 거르기 칸이 걸러 남긴 첫 행 — DOM 순서(rows() 의 첫 항목). 거른 행은 숨어 shown 에서 빠진다. */
  function firstRow(){
    var rs=rows();
    return rs.length?rs[0]:null;
  }
  /* 글 칸에 들어오기 전 자리 — 칸마다 하나(키는 칸 요소 closest(EDIT)). 칸에서 칸으로 옮겨 다니면(Tab) 처음 들어오기
     전 자리를 물려받는다. 창을 떠났다 돌아오면(relatedTarget 이 null 인 focusout·focusin) 기억을 지우지 않는다 — 다른 창에
     다녀온 뒤 Esc 가 칸에 들어오기 전 자리를 잃지 않게. */
  var before=new WeakMap();
  function box(t){return t.closest(EDIT);}
  document.addEventListener('focusout',function(e){
    var t=e.target,r=e.relatedTarget;
    if(!r||!isEdit(t))return;
    var k=box(t);
    if(isEdit(r))before.set(box(r),before.has(k)?before.get(k):null);
    before.delete(k);
  },true);
  document.addEventListener('focusin',function(e){
    var t=e.target,r=e.relatedTarget;
    if(!isEdit(t)||(r&&isEdit(r)))return;
    var k=box(t);
    if(!r&&before.has(k))return;
    before.set(k,r||null);
  },true);
  /* Esc 복귀 차례 — 기억한 자리(문서 안이고 보이는 것) → 목록의 고른 행(.sel) → 그냥 칸에서 나오기(blur).
     조각 갈아 끼우기로 기억한 자리가 문서에서 빠졌으면 다음 차례로 간다. 옮겼으면 true. */
  function back(el){
    var m=before.get(box(el));
    if(m&&m!==document.body&&document.contains(m)&&shown(m)&&!isEdit(m)){
      m.focus({preventScroll:true});
      if(document.activeElement===m)return true;
    }
    var ss=document.querySelectorAll('.sel');
    for(var i=0;i<ss.length;i++){
      if(!ss[i].matches(ROWSEL))continue;
      var en=rowEntry(ss[i]);if(!en)continue;
      var l=en.link;
      if(l===en.row&&!l.hasAttribute('tabindex'))l.setAttribute('tabindex','-1');
      l.focus({preventScroll:true});
      if(document.activeElement===l)return true;
    }
    if(el.blur)el.blur();
    return false;
  }
  /* 행 열기 — keys.js enter() 와 같은 규칙: 스스로 포커스를 받는 항목은 주 링크, 나머지는 행의 대표 링크.
     누를 링크가 없는 행(결정 행 등)은 그 행으로 간다. */
  function openRow(f){
    var r=f.row,m=r.matches(SELF)?(r.querySelector('[data-nav-main]')||(r.matches('.tilegrid > *')?null:linkOf(r))):linkOf(r);
    if(m&&m!==r){m.click();return;}
    focusRow([f],0);
  }
  function mods(e){return e.ctrlKey||e.metaKey||e.altKey;}
  function onEsc(e){
    if(e.key!=='Escape'||e.defaultPrevented||e.isComposing||e.keyCode===229||mods(e))return;
    var t=e.target;
    if(!isEdit(t)||(t.closest&&t.closest(LAYER)))return;
    var el=t.closest(EDIT);
    e.preventDefault();
    back(el);
  }
  /* 거르기 칸 안 ↓ = 걸린 첫 행으로, Enter = 그 행 열기(판단 27). 걸린 행이 없으면 아무것도 안 하고 막지도 않는다
     (판단 47 — Enter 는 폼의 제 일을 한다). 화면 칸이 먼저 쓰면(defaultPrevented) 비킨다. */
  function onFilterKey(e){
    if((e.key!=='ArrowDown'&&e.key!=='Enter')||e.defaultPrevented||e.isComposing||e.keyCode===229||mods(e)||e.shiftKey)return;
    var t=e.target;
    if(!t||!t.matches||!t.matches('[data-wd-filter]'))return;
    var f=firstRow();if(!f)return;
    e.preventDefault();
    if(e.key==='ArrowDown')focusRow([f],0);
    else openRow(f);
  }
  document.addEventListener('keydown',function(e){
    try{onEsc(e);onFilterKey(e);}catch(x){/* 키 바탕이 죽어도 화면 키는 산다 */}
  });
  /* 겹친 칸으로 뛰기(a.kjump) — 대상을 품은 접이를 열고 그 자리로 포커스·스크롤 */
  document.addEventListener('click',function(e){
    if(e.defaultPrevented||e.button!==0||mods(e)||e.shiftKey)return;
    var a=e.target&&e.target.closest&&e.target.closest('a.kjump[href^="#"]');
    if(!a)return;
    var id=a.getAttribute('href').slice(1),t=null;
    try{t=id&&document.getElementById(decodeURIComponent(id));}catch(x){t=null;}
    if(!t)return;
    e.preventDefault();
    for(var d=t.closest('details');d;d=d.parentElement?d.parentElement.closest('details'):null)d.open=true;
    if(t.tabIndex<0&&!t.hasAttribute('tabindex'))t.setAttribute('tabindex','-1');
    t.focus({preventScroll:true});
    t.scrollIntoView({block:'center'});
  });
  /* Shift 두 번(#1409 결정 2·23) — 창이 닫혀 있으면 검색 창을 열고, 열려 있으면 「사본까지」를 켜고 끈다. 판정(350ms·사이에
     다른 글쇠·한글 조합)은 search.js 의 shiftShift 한 곳이다. 입력 칸 안에서도 산다(IntelliJ 와 같다).
     window 잡기 단계에서 듣는다(이슈 #20257) — 화면이 window 잡기 단계에서 다른 글쇠를 stopPropagation 하면(Git 화면 행 메뉴의
     F10·Tab) document 에서는 그 글쇠가 안 보여 Shift+F10 → Shift+Tab 이 「Shift 두 번」이 됐다. 같은 자리의 듣개는 stopPropagation
     뒤에도 돈다. 그래서 같은 자리에서 글쇠를 다 갖는 화면 보내기 창(screensend.js key)의 stopPropagation 도 이 듣개를 못 막는다 —
     창이 열린 동안은 여기서 비킨다(이슈 #20409). 누름과 뗌을 함께 비켜야 판정 상태가 반쪽으로 남지 않는다. */
  if(window._srch){
    var dbl=window._srch.shiftShift(350);
    var owned=function(){var n=window.wdScreenSend;return !!(n&&n.isOpen&&n.isOpen());};
    /* 누른 채 마우스를 누르는 것(사이까지 고르기, 새 창으로 열기)도 수정키로 쓴 것이다 — 안 보면 잇단 Shift+클릭 둘이 「Shift 두 번」이 된다 */
    ['keydown','pointerdown'].forEach(function(t){window.addEventListener(t,function(e){if(!owned())dbl.down(e);},true);});
    window.addEventListener('keyup',function(e){
      if(owned()||!dbl.up(e,Date.now())||!window._sw)return;
      if(window._sw.isOpen())window._sw.toggleInc();else window._sw.open();
    },true);
  }
  /* 겹친 층 Esc(이슈 #20292, docs/dev-standards.md 1절) — 열린 층이 부른다. 앞 층이 이미 받았으면(defaultPrevented) 비키고,
     받으면 막아 다음 층(과 키 바탕·키 층의 Esc)을 비키게 한다. 한 번에 층 하나만 닫힌다. 쓰는 꼴:
       if (isOpen() && window._kb0 && _kb0.takeEsc(e)) { close(); _kb0.giveBack(panel, opener, fallback); } */
  function takeEsc(e){
    if(!e||e.key!=='Escape'||e.defaultPrevented||e.isComposing||e.keyCode===229)return false;
    e.preventDefault();return true;
  }
  /* 그려졌나 — vis(offsetParent)는 position:fixed 요소(FAB·떠 있는 단추)를 안 보인다고 친다. 상자가 있으면 그려진 것이다 */
  /* visibility:hidden(닫힌 FAB 메뉴의 단추 등)은 상자가 있어도 포커스를 못 받는다 — 그려지지 않은 것으로 친다 */
  function drawn(el){
    if(!(el.getClientRects?el.getClientRects().length>0:vis(el)))return false;
    try{return getComputedStyle(el).visibility!=='hidden';}catch(x){return true;}
  }
  /* 닫은 뒤 포커스(이슈 #20292) — 포커스가 닫은 층 안이나 body 에 떨어졌으면 연 자리로, 연 자리가 문서에서 빠졌거나 안 그려졌으면
     fallback 으로. 포커스가 이미 다른 데 있으면(층이 스스로 옮겼다) 손대지 않는다. 옮겼으면 true. */
  function giveBack(layer,opener,fallback){
    var a=document.activeElement;
    if(a&&a!==document.body&&a!==document.documentElement&&!(layer&&layer.contains&&layer.contains(a)))return false;
    /* 연 자리도 대신 갈 자리도 그려진 것만 — 숨은 요소에 focus() 하면 조용히 실패해 body 에 남는다. 실제로 옮겨졌는지 보고 답한다 */
    var ok=function(x){return x&&x!==document.body&&x.isConnected&&x.focus&&drawn(x);};
    var t=ok(opener)?opener:(ok(fallback)?fallback:null);
    if(!t)return false;
    t.focus({preventScroll:true});return document.activeElement===t;
  }
  window._kb0={ROWSEL:ROWSEL,SELF:SELF,EDIT:EDIT,shown:shown,vis:vis,linkOf:linkOf,rowEntry:rowEntry,rows:rows,
    rowHolding:rowHolding,focusRow:focusRow,isEdit:isEdit,back:back,firstRow:firstRow,ch:ch,takeEsc:takeEsc,giveBack:giveBack};
})();
