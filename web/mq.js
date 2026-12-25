(function(){
  /* 머지 큐 고른 것 — 판·시트·주소 조각(이슈 #2413 판 2). 행(.mq-item[data-mpkeep])은 머리 단추(.mq-row)와 몸통 template
     (template.mq-sheet — 시트·판 머리 + 지금 카드 몸통)을 싣는다. 누르면 그 template 을 복제해
     · 폰((max-width:1179px) and (pointer:coarse) — 셸 sheet.js·rowpanel.js 와 같은 질의)은 셸 상세 시트(window.esqSheet)에,
     · 그 밖은 오른쪽 판(aside.mq-panel)에 싣는다. 판은 `.mq` 900px 이상이면 목록 옆(.mq-side), 그 아래는 목록 아래다 —
       시안의 1040 은 레일을 품은 폭이라 레일 밖 `.mq` 에는 900 이 같은 문턱이다(계획 코드 대조 1행).
     판은 늘 무언가를 고른다(판단 21) — 주소 조각의 행, 없으면 손댈 것 첫 행 → 정지한 줄 → 줄 절 첫 행. 사람이 고른 것만
     주소 조각(#mq<id>·#lane-<키>, replaceState — 이력을 안 쌓는다)에 남겨 30초 갱신·「지금 처리」 돌려보내기를 넘어 잇는다.
     j/k(셸 kbdbase 의 [data-rows])가 행에 초점을 주면 판이 따라간다 — 줄 행은 data-rows 밖이라 j/k 에 안 걸린다(판단 41).
     Enter 는 판의 게이트 로그 링크, 없으면 메타 줄 첫 링크(판단 41 — 몸통의 첫 링크는 #이슈라 게이트 로그를 먼저 찾는다).
     시트는 셸이 pushState 로 칸을 쌓으므로 연 뒤에 조각을 쓰고, 닫히면(뒤로 가기·막·Esc·닫기 단추) 조각을 지운다 —
     지우지 않으면 30초 갱신이 시트를 다시 연다.
     4초 조각(merge_band.js)이 자리를 바꾸면 mp:swapped 가 온다 — 고른 행이 남아 있으면 판·시트를 새 몸통으로 다시 싣되
     둘째 걸음이 열려 있으면 그대로 둔다(고른 칸·초점을 지킨다). 고른 행이 사라지면 판은 판단 21 로 옮기고, 폰 시트는
     손가락 밑에서 닫지 않는다.
     30초 갱신은 meta refresh 가 아니라 이 타이머다(.mq[data-mqreload]) — meta refresh 는 문서에 들어갈 때 예약돼 미룰 길이
     없어 둘째 걸음·되돌리기 유예를 날린다(코드 대조 4행). 바쁘면(busy) 미룬다. 셸 sheet.js 는 이 스크립트 뒤에 실리므로
     시트 갈래는 그때그때 window.esqSheet 를 본다. 순수 함수(key·pick·busy)는 window.esqMq 로 내놓는다(node 시험).
     확인 둘째 걸음(판단 22·25) — 승인·재시도·정지 해제·지금 push·확인 불가 풀기는 서버가 form.mq-cf[data-mqcf] 로 그린다.
     첫 단추([data-mqcf-go])가 그 자리에서 상자를 열고(원래 주 단추를 갈음 — 판·시트의 주 단추는 늘 하나), 「그만」·Esc 가
     닫는다. Esc 는 창 잡기 단계에서 먹는다 — 셸 시트의 Esc 가 시트째 닫지 않게(다음 Esc 가 시트를 닫는다, 시안 12절).
     다만 다른 겹창(검색 창 등)이 위에 있고 Esc 가 판·시트 밖에서 왔으면 그 겹창 몫이다. 「열린 둘째 걸음」은 보이는 자리
     (열린 시트·숨지 않은 판, CF_ON)만 센다 — 셸 closeSheet 는 시트 글을 지우지 않아 닫힌 시트에 남은 상자가 30초 갱신을
     영영 미루던 결함(판 2 리뷰 Important 1). 그래서 시트가 닫히거나 판이 숨으면(회전) 남은 상자를 초점 없이 닫는다.
     빈 몸통(data-mpbody="0")의 「지금 새로 고침」은 같은 문서 조각 링크라 누름을 받아 진짜로 새로 고친다(조각은 남는다).
     칸을 골라야 하는 갈래(강행)는 그 칸이 확인 단추를 켠다. 제출은 브라우저 기본(PRG) 그대로라 브라우저 confirm() 이 없다.
     내리기 10초 되돌리기(판단 24) — form[data-mqundo] 제출을 막고 셸 공용 지연 실행 엔진(esqSwipe.defer)에 맡긴다: 행을
     접고 토스트 「큐 N 를 내렸다」+되돌리기, 10초 뒤 urlencoded fetch(handle_dismiss 는 Content-Type 을 안 보고 parse_qs 로만
     읽는다 — FormData(multipart) beacon 이면 token 을 못 찾아 403, 코드 대조 2행), 떠나면 beacon. 유예 중엔 30초 갱신을 미룬다.
     조각이 유예 중인 행을 되살리면 다시 숨기고, 손댈 것·도는 중이 비면 절째 숨긴다(시안 12절). 「수리 중」(오늘 끝남 —
     30초 화면 몫)이 「실패」(손댈 것 — 4초 조각 몫)로 돌아가 id 가 둘이 되면 자리 밖 것을 숨긴다(판 1 리뷰 Minor ④).
     둘째 걸음이 열린 채 조각이 고른 행의 상태 서명(data-mpsig)을 바꾸면(판 3, 판 2 넘김) — 열린 상자는 다시 그리지 않으므로
     옛 확인이 바뀐 상태 위에서 나가지 않게 상자에 「상태가 바뀌었다 — 지금 새로 고침」을 세우고 확인 단추를 끈다. 실을 때
     서명을 자리(_mqsig)에 둔다. 상자를 닫은 뒤 다음 조각이 다시 그리면 새 복제라 표지가 저절로 사라진다.
     손댈 것 맨 위 정지 행(이슈 #20115) — 몸통 없이 data-mqlane 으로 줄 행을 가리킨다. 누름·j/k·Enter·기본 고르기는 goOf 로 그
     줄(lane-<키>)을 고르고, 제 열쇠(data-mpkeep="halt-<키>")는 초점을 돌려줄 때만 쓴다. 고른 표시는 줄 행과 정지 행에 함께 선다. */
  if(window._mq)return;window._mq=1;
  var RE=/^(mq\d+|lane-[\w-]+)$/,PHONE='(max-width:1179px) and (pointer:coarse)',SIDE_MIN=900,LABEL='머지 큐 — 고른 것';
  var CF_ON='.sheet.on .mq .mq-cf.is-on,#mq-panel:not([hidden]) .mq-cf.is-on',OVERLAY='dialog[open],[aria-modal=true],.scp-pop';
  function key(hash){
    var h=String(hash||'');if(h.charAt(0)==='#')h=h.slice(1);
    try{h=decodeURIComponent(h)}catch(e){}
    return RE.test(h)?h:'';
  }
  /* m = {hash, ids, needs, halt, first} — ids 는 지금 문서에 보이는 열쇠 */
  function pick(m){
    m=m||{};var k=key(m.hash);
    if(k&&(m.ids||[]).indexOf(k)>=0)return k;
    return m.needs||m.halt||m.first||'';
  }
  /* s = {cf: 둘째 걸음 열림, pend: 되돌리기 유예 수, editing: 글 칸 초점} */
  function busy(s){s=s||{};return !!(s.cf||s.editing||(s.pend>0));}
  window.esqMq={key:key,pick:pick,busy:busy};

  var root=null,panel=null,cur='',opened='',from='',t0=Date.now(),pend={};
  function mode(){return window.matchMedia&&window.matchMedia(PHONE).matches&&window.esqSheet?'sheet':'panel';}
  function sheetEl(){return document.querySelector('.sheet');}
  function keyOf(el){return el?el.getAttribute('data-mpkeep')||'':'';}
  function goOf(el){return el?el.getAttribute('data-mqlane')||keyOf(el):'';}   /* 이 행을 누르면 고르는 열쇠 */
  function vis(el){return !el.hidden&&!el.closest('[hidden]')&&!el.closest('[data-wd-fout]')&&el.style.display!=='none';}   /* 필터가 숨긴 행(web/rowfind.js)도 안 보이는 행이다 */
  function rows(){return [].filter.call(root.querySelectorAll('.mq-col [data-mpkeep]'),function(el){return vis(el)&&!pend[keyOf(el)]&&!el.closest('.mq-line')});}   /* 시험 줄의 행은 web/line.js 몫이다 */
  function rowOf(k){
    if(!k)return null;
    var r=rows();
    for(var i=0;i<r.length;i++)if(keyOf(r[i])===k)return r[i];
    return null;
  }
  function model(){
    var r=rows();
    function first(sel){for(var i=0;i<r.length;i++)if(r[i].matches(sel))return goOf(r[i]);return '';}
    return {hash:location.hash,ids:r.map(keyOf),needs:first('[data-sec="needs"] [data-mpkeep]'),
            halt:first('.mq-lane.halt'),first:first('[data-sec="lanes"] [data-mpkeep]')};
  }
  function setHash(k){try{history.replaceState(history.state,'',k?'#'+k:location.pathname+location.search)}catch(e){}}
  function content(k){
    var r=rowOf(k),t=r&&r.querySelector('template.mq-sheet');
    if(!t||!RE.test(k))return null;
    var d=document.createElement('div');d.appendChild(t.content.cloneNode(true));
    return '<div class="mq-sh" data-mqfor="'+k+'">'+d.innerHTML+'</div>';
  }
  function mark(k){
    root.querySelectorAll('.mq-item.is-sel').forEach(function(el){el.classList.remove('is-sel');el.removeAttribute('aria-current')});
    if(k)rows().forEach(function(r){if(goOf(r)===k){r.classList.add('is-sel');r.setAttribute('aria-current','true')}});
  }
  /* 판에 싣는다 — 같은 열쇠면 스크롤을 지키고, 같은 글이면 다시 쓰지 않는다(초점을 지킨다) */
  function sigOf(k){var r=rowOf(k);return r?r.getAttribute('data-mpsig')||'':'';}
  function fill(k,html){
    panel._mqsig=sigOf(k);
    if(panel._mqh===html)return;
    var same=panel._mqk===k,st=panel.scrollTop;
    panel.innerHTML=html;panel._mqh=html;panel._mqk=k;panel.scrollTop=same?st:0;
  }
  function select(k,how){
    var html=k?content(k):null;if(html===null)return;
    cur=k;mark(k);
    if(mode()==='sheet'){
      opened=k;
      var wrap='<div class="mq">'+html+'</div>';
      window.esqSheet.open(wrap,{label:LABEL});
      if(sheetEl()){sheetEl()._mqh=wrap;sheetEl()._mqsig=sigOf(k);}
      setHash(k);   /* 연 뒤에 쓴다 — 셸이 쌓은 칸에 조각이 붙고, 뒤로 가기는 조각 없는 칸으로 간다 */
      var x=sheetEl()&&sheetEl().querySelector('.mq-sh .mq-x');if(x)x.focus({preventScroll:true});
      return;
    }
    panel.hidden=false;fill(k,html);
    if(how==='user'||how==='keys')setHash(k);
    if(how==='user'&&!root.classList.contains('mq-side'))panel.scrollIntoView({block:'nearest'});
  }
  function place(){
    var lanes=root.querySelector('.mq-col [data-sec="lanes"]'),grid=root.querySelector('.mq-grid');
    if(!root.classList.contains('mq-side')||!lanes||!grid){panel.style.marginTop='';return;}
    var m=Math.ceil((lanes.getBoundingClientRect().bottom-grid.getBoundingClientRect().top+8)/4)*4;   /* 여백 4의 배수(점검표 ③) */
    panel.style.marginTop=Math.max(0,m)+'px';
  }
  function layout(){
    var pm=mode()==='panel';
    root.classList.toggle('mq-pmode',pm);
    panel.hidden=!pm;
    if(!pm)cfQuiet(panel);   /* 회전으로 판이 숨었다 — 남은 상자가 갱신을 미루지 않게 */
    root.classList.toggle('mq-side',pm&&root.clientWidth>=SIDE_MIN);
    place();
  }
  function cfOpen(){return !!document.querySelector(CF_ON);}
  /* 겹창이 위에 떠 있나 — 보이는 것만 센다(검색 창 층은 닫힌 뒤에도 hidden + aria-modal 로 남는다, rowpanel.js 와 같은 까닭) */
  function overlay(f){
    if(document.documentElement.classList.contains('sw-open'))return true;
    return [].some.call(document.querySelectorAll(OVERLAY),function(el){return !el.contains(f)&&el.getClientRects().length>0;});
  }
  function editing(){
    var a=document.activeElement;
    /* 필터 칸(이슈 #20485 I1)은 갈아 끼워도 산다(web/fresh.js swapRoot) — 거기 치는 글은 갱신을 안 막고, 한글 조합 중만 미룬다 */
    if(a&&a.closest&&a.closest('[data-wd-fbar]'))return !!(window.wdFresh&&window.wdFresh.composing&&window.wdFresh.composing());
    return !!(a&&a.matches&&a.matches('input:not([type=checkbox]):not([type=hidden]),textarea,select'));
  }
  function pendN(){return Object.keys(pend).length;}
  function sheetOurs(){return !!(opened&&window.esqSheet&&window.esqSheet.isOpen());}
  function fromHash(){
    if(/^#line(-\d+)?$/.test(location.hash)&&cur&&rowOf(cur))return;   /* 시험 줄의 주소다(web/line.js) — 고른 것을 지킨다 */
    if(mode()==='panel'){select(pick(model()),'auto');return;}
    var k=key(location.hash);if(k&&rowOf(k))select(k,'user');
  }
  /* 셸 시트가 닫혔다 — 고른 것을 풀고 연 행 단추로 초점을 돌린다. 조각은 popstate 때, 그리고 닫힌 뒤 350ms 에 지운다
     (셸 closeSheet 가 history.back() 을 비동기로 친다 — 둘 다 걸어야 어느 닫기 길에서도 지워진다) */
  function sheetClosed(){
    var k=opened,f=from;opened='';cur='';from='';mark('');
    cfQuiet(sheetEl());
    var r=rowOf(f)||rowOf(k),b=r&&r.querySelector('.mq-row');if(b)b.focus({preventScroll:true});   /* 내린 행이면 rowOf 가 없다 */
    setTimeout(function(){
      if(!(window.esqSheet&&window.esqSheet.isOpen())&&key(location.hash)===k)setHash('');
    },350);
  }
  /* 둘째 걸음 열고 닫기 — 닫으면 고른 칸을 풀고 확인 단추를 다시 끈다 */
  /* 열린 상자 밖 주 단추를 테두리 단추로 — 같은 판·시트(.mq-sh, 밖이면 그 카드)에 주 단추는 상자 안 확인 하나다
     (판 2 점검기: 관제소 줄 판에서 「지금 push」를 열면 「확인 불가 풀기」와 둘이었다). 닫으면 표지(data-mqcf-dim)로 되돌린다 */
  function cfDim(f,on){
    var sc=f.closest('.mq-sh')||f.closest('.card');if(!sc)return;
    sc.querySelectorAll('[data-mqcf-dim]').forEach(function(b){b.classList.remove('ghost');b.removeAttribute('data-mqcf-dim')});
    if(on)sc.querySelectorAll('.btn:not(.ghost)').forEach(function(b){
      if(!f.contains(b)){b.classList.add('ghost');b.setAttribute('data-mqcf-dim','')}
    });
  }
  function cfShow(f,on,quiet){
    var box=f.querySelector('.mq-cf-box'),go=f.querySelector('[data-mqcf-go]'),need=f.querySelector('[data-mqcf-need]');
    f.classList.toggle('is-on',on);if(box)box.hidden=!on;cfDim(f,on);
    if(on){var st=f.querySelector('[data-mqcf-stop]');if(st)st.focus({preventScroll:true});return;}
    /* 고른 칸(강행)·게이트 생략 모두 꺼짐으로 — 다시 열 때 되싣지 않는다(_push_confirm_page 와 같은 규칙) */
    f.querySelectorAll('.mq-cf-box input[type=checkbox]').forEach(function(c){c.checked=false});
    if(need||f.hasAttribute('data-mqcf-stale')){var b=f.querySelector('button[type=submit]');if(b)b.disabled=true;}
    if(go&&!quiet)go.focus({preventScroll:true});
  }
  /* 열린 상자 아래 상태가 바뀌었다 — 안내 한 번, 확인 단추 끔(고른 칸 change·cfShow 가 되켜지 않게 표지를 단다) */
  function stale(f){
    if(!f||f.hasAttribute('data-mqcf-stale'))return;
    f.setAttribute('data-mqcf-stale','');
    var box=f.querySelector('.mq-cf-box');
    if(box)box.insertAdjacentHTML('afterbegin','<p class="mq-cf-stale" role="status">상태가 바뀌었다 — <a href="#">지금 새로 고침</a></p>');
    var b=f.querySelector('button[type=submit]');if(b)b.disabled=true;
  }
  /* 자리(시트·판) 안 열린 상자를 초점 없이 닫는다 — 닫힌 시트·숨은 판에 남은 상자 */
  function cfQuiet(where){
    if(where)where.querySelectorAll('.mq-cf.is-on').forEach(function(f){cfShow(f,false,true)});
  }
  /* 손댈 것 머리 수 — 되돌리기 유예 중인 행은 뺀다(서버 수는 data-n0 에 둔다, 다음 30초 갱신이 서버 수로 그린다) */
  function recount(){
    root.querySelectorAll('.mq-col .mq-sec[data-sec="needs"]').forEach(function(sec){
      var n=sec.querySelector('.mq-sec-h .n');if(!n)return;
      if(!n.hasAttribute('data-n0')){if(!/^\d+$/.test(n.textContent.trim()))return;n.setAttribute('data-n0',n.textContent.trim())}
      var seen={},gone=0;
      sec.querySelectorAll('.mq-item[data-mpkeep]').forEach(function(el){var k=keyOf(el);if(pend[k]&&!seen[k]){seen[k]=1;gone++}});
      n.textContent=String(Math.max(0,+n.getAttribute('data-n0')-gone));
    });
  }
  function unpend(k){
    delete pend[k];
    root.querySelectorAll('.mq-col [data-mqhid="undo"][data-mpkeep="'+k+'"]').forEach(function(el){
      el.hidden=false;el.removeAttribute('data-mqhid');
    });
    /* tidy 가 비었다고 숨긴 절을 다시 연다 — rowOf 는 숨은 조상을 거르므로 행에서 바로 절을 찾는다(겹쳐 숨긴 행은 그대로) */
    root.querySelectorAll('.mq-col .mq-item[data-mpkeep="'+k+'"]').forEach(function(el){
      var sec=el.closest('.mq-sec');if(sec&&!el.hidden)sec.hidden=false;
    });
    recount();
  }
  /* 조각 뒤 숨김 — ① 유예 중인 열쇠의 새 행 ② 조각 자리 안 id 와 겹치는 자리 밖 행(Minor ④ — 다음 30초 화면이 정리한다)
     ③ 보이는 행이 없는 손댈 것·도는 중 절 */
  function tidy(){
    Object.keys(pend).forEach(function(k){
      root.querySelectorAll('.mq-col [data-mpkeep="'+k+'"]').forEach(function(el){
        if(!el.hidden){el.hidden=true;el.setAttribute('data-mqhid','undo')}
      });
    });
    var slot=root.querySelector('.mp-slot[data-mpk="queue"]'),ids={};
    if(slot)slot.querySelectorAll('.mq-item[id]').forEach(function(el){ids[el.id]=1});
    /* 겹쳐 숨긴 행 — 조각 자리에서 그 id 가 빠졌으면 되살린다(아니면 다음 30초 화면까지 행이 통째로 사라진다) */
    root.querySelectorAll('.mq-col .mq-item[data-mqhid="dup"]').forEach(function(el){
      if(!ids[el.id]&&!pend[keyOf(el)]){el.hidden=false;el.removeAttribute('data-mqhid')}
    });
    if(slot){
      root.querySelectorAll('.mq-col .mq-item[id]').forEach(function(el){
        if(ids[el.id]&&!slot.contains(el)&&!el.closest('.mq-line')&&!el.hidden){el.hidden=true;el.setAttribute('data-mqhid','dup')}
      });
    }
    root.querySelectorAll('.mq-col .mq-sec[data-sec="needs"],.mq-col .mq-sec[data-sec="live"]').forEach(function(sec){
      if(![].some.call(sec.querySelectorAll('.mq-item'),function(el){return vis(el)&&!pend[keyOf(el)]}))sec.hidden=true;
    });
    recount();
  }
  /* 전부 보기 주소의 `at` 이 「전부」 절 밖의 행(손댈 실패·산 요청)이면 여기서 닿는다 — 절 안의 행은 web/rowfind.js 몫이다. 통합검색은
     상태를 안 가리고 모든 요청을 싣는다(이슈 #20485) */
  function landAbove(q){
    var m=/[?&]at=(\d+)(&|$)/.exec(q),r=m&&/[?&]all=1(&|$)/.test(q)&&rowOf('mq'+m[1]);
    if(r&&window.wdLand&&!r.closest('.mq-sec[data-sec="done"]'))window.wdLand.mark(r);
  }
  function init(){
    root=document.querySelector('.mq');panel=document.getElementById('mq-panel');
    if(!root||!panel)return;
    /* 옛 `?all=1#mq<번호>` 링크 — 전부 보기가 쪽으로 나뉘어(이슈 #20252) 그 행이 이 쪽에 없으면 그 행이 든 쪽(`at=`)으로 다시 연다 */
    var hk=/^#mq(\d+)$/.exec(location.hash),sq=location.search;
    if(hk&&/[?&]all=1(&|$)/.test(sq)&&!/[?&](at|page)=/.test(sq)&&!rowOf('mq'+hk[1])){location.replace(location.pathname+sq+'&at='+hk[1]+location.hash);return;}
    layout();
    fromHash();
    landAbove(sq);
    window.esqMq.now=function(){return {cf:cfOpen(),pend:pendN(),editing:editing()};};   /* 점검기가 갱신 미룸을 읽는다 */
    window.addEventListener('hashchange',fromHash);
    /* 시험 줄 시트의 「큐 N」(web/line.js) — 그 행이 이 쪽에 있나, 열린 시트를 그 요청으로 갈아 끼운다 */
    window.esqMq.has=function(k){return !!rowOf(k);};
    window.esqMq.open=function(k){from='';select(k,'user');};
    window.addEventListener('popstate',function(){
      if(mode()==='sheet'&&!sheetOurs()&&key(location.hash))setHash('');
    });
    window.addEventListener('resize',function(){layout()});
    var ro=null,col=root.querySelector('.mq-col');
    if(window.ResizeObserver){
      ro=new ResizeObserver(function(){layout()});ro.observe(root);
      if(col)ro.observe(col);
    }
    var sh=sheetEl();
    if(sh&&window.MutationObserver){
      var wasOn=sh.classList.contains('on');
      new MutationObserver(function(){
        var on=sh.classList.contains('on');
        if(wasOn&&!on)cfQuiet(sh);   /* 셸은 닫을 때 글을 남긴다 — 어느 닫기 길이든 상자를 닫는다 */
        if(wasOn&&!on&&opened)sheetClosed();
        else if(on&&opened&&!sh.querySelector('.mq-sh'))opened='';   /* 남의 시트가 그 자리를 갈아 끼웠다 */
        wasOn=on;
      }).observe(sh,{attributes:true,attributeFilter:['class']});
    }
    document.addEventListener('click',function(e){
      var b=e.target.closest&&e.target.closest('.mq .mq-item > .mq-row');
      if(!b||!root.contains(b)||b.closest('.mq-line'))return;
      from=keyOf(b.parentElement);
      select(goOf(b.parentElement),'user');
    });
    /* j/k(셸 focusRow)가 목록 행에 초점을 주면 판이 따라간다 — 시트 갈래는 초점으로 열지 않는다 */
    document.addEventListener('focusin',function(e){
      var it=e.target;
      if(mode()!=='panel'||!it.matches||!it.matches('.mq [data-rows] > .mq-item')||!root.contains(it))return;
      var k=goOf(it);if(k&&k!==cur)select(k,'keys');
    });
    document.addEventListener('keydown',function(e){
      if(e.key!=='Enter'||e.defaultPrevented||e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;
      var a=document.activeElement;
      if(!a||!a.matches||!a.matches('.mq .mq-item')||a.closest('.mq-line')||!root.contains(a))return;
      var k=goOf(a);
      if(mode()==='sheet'){e.preventDefault();from=keyOf(a);select(k,'user');return;}
      if(k!==cur)select(k,'keys');
      var l=panel.querySelector('a[href$="/gate"]')||panel.querySelector('.mq-sh .meta.links a[href]');
      if(l){e.preventDefault();l.click();}
    });
    /* 조각 뒤 — 고른 행이 남았으면 다시 싣고(둘째 걸음이 열려 있으면 그대로), 사라졌으면 판은 판단 21 로 옮긴다 */
    document.addEventListener('mp:swapped',function(){
      tidy();
      var held=cfOpen(),r=cur&&rowOf(cur);
      if(held){
        /* 열린 상자는 다시 그리지 않는다 — 고른 행의 서명이 실을 때와 다르거나 행이 사라졌으면 옛 확인을 막는다 */
        var hf=document.querySelector(CF_ON),place_=hf&&(hf.closest('#mq-panel')||hf.closest('.sheet'));
        var was=place_?place_._mqsig:undefined,now_=r?r.getAttribute('data-mpsig')||'':null;
        if(hf&&was!==undefined&&(now_===null||now_!==was))stale(hf);
      }
      if(r){
        mark(cur);
        if(!held){
          var html=content(cur);
          if(html!==null&&mode()==='sheet'){
            var sh=sheetEl(),wrap='<div class="mq">'+html+'</div>';
            if(sheetOurs()&&sh&&sh._mqh!==wrap){var st=sh.scrollTop;window.esqSheet.swap(wrap);sh.scrollTop=st;sh._mqh=wrap;}
            if(sh)sh._mqsig=sigOf(cur);
          }else if(html!==null)fill(cur,html);
        }
      }else if(mode()==='panel'&&!held)select(pick(model()),'auto');
      place();
    });
    /* 필터 칸이 전부 보기 목록을 갈았다(web/rowfind.js) — 고른 행 표시만 다시 단다. 판은 그대로 둔다(행이 걸러졌어도 사람이 고른 것이다) */
    document.addEventListener('wd:refilled',function(){if(cur)mark(cur);});
    /* 둘째 걸음 — 문서 위임(판·시트 모두) */
    document.addEventListener('click',function(e){
      var t=e.target.closest&&e.target.closest('[data-mqcf-go],[data-mqcf-stop]');if(!t)return;
      var f=t.closest('form.mq-cf[data-mqcf]');if(!f||!f.closest('.mq'))return;
      e.preventDefault();
      if(t.hasAttribute('data-mqcf-go')){
        document.querySelectorAll('.mq .mq-cf.is-on').forEach(function(o){if(o!==f)cfShow(o,false)});
        cfShow(f,true);
      }else cfShow(f,false);
    });
    document.addEventListener('change',function(e){
      var n=e.target;if(!n.matches||!n.matches('.mq [data-mqcf-need]'))return;
      var b=n.form&&n.form.querySelector('button[type=submit]');
      if(b)b.disabled=!n.checked||n.form.hasAttribute('data-mqcf-stale');   /* 상태가 바뀐 상자는 끈 채 */
    });
    window.addEventListener('keydown',function(e){
      if(e.key!=='Escape')return;
      var f=document.querySelector(CF_ON);if(!f)return;
      var t=e.target,inside=!!(t&&t.closest&&(t.closest('#mq-panel')||t.closest('.sheet')));
      if(!inside&&overlay(f))return;   /* 위에 뜬 겹창(검색 창 등)의 Esc 다 */
      /* 겹친 층 Esc(이슈 #20292) — 앞 층이 받았으면 비킨다. 닫으면 포커스는 cfShow 가 연 단추로 돌린다 */
      if(window._kb0?!_kb0.takeEsc(e):(e.defaultPrevented||(e.preventDefault(),false)))return;
      e.stopPropagation();cfShow(f,false);
    },true);
    /* 빈 몸통·바뀐 상태 상자의 「지금 새로 고침」 — href 가 같은 문서 조각이라 그냥 두면 아무것도 안 고친다 */
    document.addEventListener('click',function(e){
      var a=e.target.closest&&e.target.closest('.mq [data-mpbody="0"] a[href], .mq .mq-cf-stale a');if(!a)return;
      e.preventDefault();location.reload();
    });
    /* 내리기 — 10초 되돌리기. 엔진이 없으면 막지 않는다(그냥 제출 — 판 1 동작) */
    document.addEventListener('submit',function(e){
      var f=e.target;
      if(!f.matches||!f.matches('form[data-mqundo]')||!f.closest('.mq')||!(window.esqSwipe&&window.esqSwipe.defer))return;
      var m=/\/merge\/(\d+)\/dismiss(?:$|[?#])/.exec(f.getAttribute('action')||'');if(!m)return;
      e.preventDefault();
      var k='mq'+m[1],row=rowOf(k);   /* 묶인 실패(「앞선 실패」 덩이)는 제 행이 없다 — 접기 없이 토스트만 */
      if(mode()==='sheet'&&sheetOurs())window.esqSheet.close();
      pend[k]=1;recount();
      window.esqSwipe.defer(f,{row:row,card:row&&row.closest('.mq-sec'),rows:'.mq-item',
        text:f.dataset.mqundo,sentText:f.dataset.mqundoSent,
        onUndo:function(){unpend(k);settled()},onFail:function(){unpend(k);settled()},
        onSent:function(){delete pend[k];settled()}});   /* 행은 숨긴 채 — 다음 30초 갱신이 서버 상태로 그린다 */
      if(mode()==='panel'){
        if(cur===k)cur='';
        select(pick(model()),'auto');
        panel.focus({preventScroll:true});
      }
    },true);
    /* 목록 칸 갈기(이슈 #20200 판 1) — 문서를 다시 싣지 않고 같은 주소를 받아 `.mq-col` 하나만 간다(셸 web/fresh.js F.regrow).
       `#mq-panel` 은 산다 — 고른 것·판·시트는 mp:swapped(4초 조각과 같은 길)가 새 칸에 다시 맞추고, 크기 지켜보기는 새 칸에
       다시 건다. 30초 틱과 셸 신선도의 받기(wdFresh.refresh — 되살아난 뒤 등)가 같은 길이고 미루는 조건도 같다. 받는 중이면
       겹쳐 받지 않고, 끝나면(성공·미룸·실패 모두) 30초를 다시 센다 — 실패한 폰 망에서 1초마다 두드리지 않는다. 받기가 실패해도
       다시 싣지 않는다(셸이 옛 칸 위에 경고를 세운다). 셸이 없는 창(옛 자리)만 지금처럼 다시 싣는다.
       forced(사람이 「새 변경 있음」 줄·「다시 받기」를 누름)는 옛 다시 싣기처럼 미루지 않는다 — 확인 상자·편집·시트도 넘는다. 받는
       중이면 그 받기를 forced 로 올린다(셸이 한 받기로 묶는다). 하나만 예외다: 내리기를 보내는 중(pendN)이면 칸을 갈아 그 행이
       되살아나므로, 줄을 세워 둔 채 보내기가 끝나면(보냄·되돌림·실패) 그때 받는다 — 누른 줄이 받지도 않고 사라지지 않게 */
    var growing=null,growP=null,afterSend=false;
    /* 셸 받기 p 를 탄다 — 끝나면(성공·미룸·실패·시한) 쥔 것을 놓고 30초를 다시 센다. 새 받기가 이 자리를 갈았으면 놓지 않는다 */
    function ride(p){
      var g=p.then(function(ok){
        if(growing===g){growing=null;growP=null;}
        t0=Date.now();
        if(!ok)return false;
        var nu=root.querySelector('.mq-col');
        if(ro&&nu!==col){if(col&&ro.unobserve)ro.unobserve(col);if(nu)ro.observe(nu);}
        col=nu;
        document.dispatchEvent(new CustomEvent('mp:swapped'));
        return true;
      },function(){if(growing===g){growing=null;growP=null;}t0=Date.now();return false;});
      growing=g;growP=p;
      return g;
    }
    function regrow(w,forced){
      var F=window.wdFresh;
      if(growing){
        /* 누른 받기 — 셸이 받는 중인 받기를 forced 로 올리거나(같은 약속), 오래 멈춘 것을 끊고 새로 받는다(다른 약속 — 그것을 탄다) */
        if(forced&&F&&F.regrow){var np=F.regrow('.mq-col',true,w==='scope');if(np!==growP)return ride(np);}
        return growing;
      }
      /* 미룸은 'later' 다 — 실패(false)와 가른다: 보는 저장소를 바꾼 뒤의 받기(web/scope.js)가 미룸을 실패로 읽고 범위를 되돌리지 않게(이슈 #20179 판 4) */
      if(pendN()>0&&(forced||afterSend)){afterSend=true;if(F&&F.bar)F.bar(w);return Promise.resolve('later');}
      if(!forced){
        if(busy({cf:cfOpen(),pend:pendN(),editing:editing()}))return Promise.resolve(false);
        if(document.querySelector('dialog.nover[open]'))return Promise.resolve(false);   /* 알림 판에서 답하는 중(이슈 #20043) */
        if((window.wdScreenSend&&window.wdScreenSend.hold())||document.querySelector('body [data-fresh-hold]'))return Promise.resolve(false);   /* 화면 보내기 창(이슈 #20110) — 읽으면 그림과 보내던 글이 끊긴다 */
        if(window.wdFresh&&window.wdFresh.leaving&&window.wdFresh.leaving())return Promise.resolve(false);   /* 떠나는 중(이슈 #20132) — 읽으면 낸 폼·눌린 링크의 이동이 취소된다 */
        if(sheetOurs())return Promise.resolve(false);   /* 폰 시트를 손가락 밑에서 닫았다 다시 열지 않는다 — 닫으면 다음 초에 갱신한다 */
      }
      if(!F||typeof F.regrow!=='function'){
        try{sessionStorage.setItem('wd.move.auto',location.pathname+location.search);}catch(e){}   /* fresh.js 의 표지 — 사람이 연 화면으로 안 세게 */
        location.reload();return Promise.resolve(false);
      }
      return ride(F.regrow('.mq-col',forced,w==='scope'));   /* 보는 저장소를 바꾼 뒤(web/scope.js)는 받는 중인 옛 범위 받기를 끊는다 */
    }
    /* 보내기가 끝났다 — 누른 받기가 기다리고 있었으면 지금 받는다 */
    function settled(){if(afterSend&&!pendN()){afterSend=false;regrow('send',true);}}
    window.wdFresh=window.wdFresh||{};
    window.wdFresh.refresh=regrow;
    /* 뒤로가기 캐시에서 되살아났다 — 되살아난 그림 뒤 받기는 셸 신선도 몫이라 30초 틱은 지금부터 다시 센다 */
    window.addEventListener('pageshow',function(e){if(e&&e.persisted)t0=Date.now();});
    if(root.hasAttribute('data-mqreload')){
      var per=(parseFloat(root.getAttribute('data-mqreload'))||30)*1000;
      setInterval(function(){
        if(Date.now()-t0<per||document.visibilityState==='hidden')return;
        regrow('tick',false);
      },1000);
    }
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})();
