/* 설정 화면 「머지 큐」 카드(`/settings#merge-<키>`, 이슈 #20168) — `settings_page.render_page` 가 밀기 엔진(web/swipe.js `esqSwipe`)과
   배치 화면 스크립트(web/batch.js) 뒤에 인라인으로 싣는다. 스위치 유예·되돌리기·떠날 때 보내기는 batch.js 가 같은 `[data-bt-sw]` 로
   돌린다 — 여기는 카드 몫만 한다. 스크립트가 없으면 작업 행은 `<details>` 로 펼쳐지고 폼은 그대로 나간다.
   ① 폰 — 작업 행을 누르면 펼치지 않고 상세 시트가 펼친 칸(`.mq-ed`)을 복제해 연다(배치 화면과 같은 시트·같은 값)
   ② 데스크톱 — 행을 펼치면(같은 `name` 의 다른 행은 브라우저가 닫는다) 그 칸의 스위치에 초점, Esc 는 접고 초점을 행으로
   ③ 폭 720px 밑에서는 선언 블록 둘(머지 게이트·내보내기)을 접은 채 연다 — 고치는 칸(시점)이 첫 화면에 닿게(판단 4)
   ④ `#merge-<키>` 로 오면 그 카드에 초점(다른 화면의 입구가 이 꼴로 잇는다)
   ⑤ `?job=<잡>` 착지(이슈 #20223 판 1, r3 판단 61) — 서버가 그 행을 펼쳐 `data-landed` 로 그린다. 데스크톱은 행을 가운데로 굴리고
      스위치에 초점, 폰은 펼침을 곧바로 풀고(느린 폰에서 제자리 펼침이 load 까지 보이지 않게) 그 행의 상세 시트를 연다 — 시트가 착지라
      시트를 열면 행의 `data-landed`(테)를 뗀다. 굴리기·초점·시트는 load 뒤이고, 그 전에 사람이 누르거나 키를 치거나 굴렸으면 하지 않는다.
      어느 쪽이든 주소에서 `job` 만 뺀다 — 남기면 새로 고침이 다시 펼친다 */
(function(){
  var S=window.esqSwipe;
  function each(sel,f){Array.prototype.forEach.call(document.querySelectorAll(sel),f);}
  if(S){
    S.detail('[data-mq-jobs]','.mq-job',{title:'.mq-jn',meta:'.mq-jt',extra:'.mq-ed',acts:'',menu:'',key:'data-key',tap:false,open:function(sheet,row){
      /* 꼬리는 글만 복제된다 — 꺼짐(켜짐·꺼짐 두 벌 글)과 상태 아이콘은 행의 표식이 정하므로 시트 몸에 단다(web/batch.js 와 같다) */
      var body=sheet.querySelector('.sd-body'),m=body.querySelector('.sd-m'),ic=row.querySelector('.jic');
      body.setAttribute('data-job',row.getAttribute('data-job'));
      if(row.classList.contains('off'))body.classList.add('off');
      if(m&&ic)m.insertBefore(ic.cloneNode(true),m.firstChild);
      clampVals(body);
    }});
    /* 시트 속 값 줄(이슈 #20223 Task 8) — 「마지막 실패」 글 전부가 수백 자면 스위치·지금 실행이 첫 화면 밖으로 밀린다. 세 줄을 넘는
       값만 그 글을 `.vl-body` 로 싸 세 줄로 접고(web/settings.css `.vl-clamp`) 바로 밑에 「더 보기」 단추를 따로 둔다. 값 글 안의
       링크(세션·리포트·이슈 번호)는 단추 밖이라 접힘과 상관없이 그대로 간다. 데스크톱 행과 편 뒤는 #2310 「글 전부」 그대로다 */
    var vlSeq=0;
    function clampVals(body){
      Array.prototype.forEach.call(body.querySelectorAll('.mq-vals dd'),function(dd){
        if(dd.querySelector('.vl-body'))return;
        var w=document.createElement('div');w.className='vl-body vl-clamp';
        while(dd.firstChild)w.appendChild(dd.firstChild);
        dd.appendChild(w);
        if(w.scrollHeight<=w.clientHeight+1){w.classList.remove('vl-clamp');return;}
        w.id='vl-'+(++vlSeq);
        var b=document.createElement('button');b.type='button';b.className='vl-more';
        b.setAttribute('aria-expanded','false');b.setAttribute('aria-controls',w.id);b.textContent='더 보기';
        // 단추 이름에 값 이름(dt)을 붙인다 — 「더 보기」만으로는 화면 낭독기가 어느 값을 펴는지 모른다
        var dt=dd.previousElementSibling,nm=dt&&dt.tagName==='DT'?dt.textContent.trim():'';
        if(nm){b.setAttribute('data-vl-name',nm);b.setAttribute('aria-label',nm+' 더 보기');}
        dd.appendChild(b);
      });
    }
    document.addEventListener('click',function(e){
      var b=e.target&&e.target.closest&&e.target.closest('.sheet .mq-vals .vl-more');
      if(!b)return;
      var w=document.getElementById(b.getAttribute('aria-controls')),open=b.getAttribute('aria-expanded')!=='true';
      b.setAttribute('aria-expanded',String(open));b.textContent=open?'접기':'더 보기';
      var nm=b.getAttribute('data-vl-name');if(nm)b.setAttribute('aria-label',nm+' '+b.textContent);
      if(w)w.classList.toggle('vl-open',open);
    });
    document.addEventListener('click',function(e){
      var h=e.target&&e.target.closest&&e.target.closest('.mq-job>details>summary');
      if(!h||e.defaultPrevented||!S.phone())return;
      var sh=window.esqSheet;
      if((sh&&sh.isOpen())||S.openRow(h.closest('.mq-job')))e.preventDefault();
    });
    /* 시트 안 시각 칸을 건드렸으면 좌우 넘김을 멈춘다(web/swipe.js `side`) — 넘기면 고친 것을 잃는다 */
    document.addEventListener('input',function(e){
      var f=e.target&&e.target.closest&&e.target.closest('.sheet .mq-ed form');
      if(f)f.setAttribute('data-dirty','');
    });
  }
  /* toggle 은 거품이 일지 않는다 — 잡는 단계에서 듣는다 */
  document.addEventListener('toggle',function(e){
    var d=e.target;
    if(!d||!d.matches||!d.matches('.mq-job>details')||!d.open)return;
    var sw=d.querySelector('[data-bt-sw]');
    if(sw&&!(S&&S.phone()))sw.focus({preventScroll:true});
  },true);
  document.addEventListener('keydown',function(e){
    if(e.key!=='Escape'||e.defaultPrevented)return;
    if(window.esqSheet&&window.esqSheet.isOpen())return;          /* 시트는 시트가 닫는다 */
    var d=document.querySelector('.mq-job>details[open]');
    if(!d)return;
    e.preventDefault();
    d.open=false;
    d.querySelector('summary').focus();
  });
  if(window.matchMedia&&matchMedia('(max-width:719.98px)').matches)each('.mset details.blk',function(d){d.open=false;});
  function land(){
    var h=location.hash;
    if(h.indexOf('#merge-')!==0)return;
    var id;
    try{id=decodeURIComponent(h.slice(1));}catch(_){return;}              /* 손으로 친 깨진 `%` — 던지면 아래 듣개가 안 걸린다 */
    var card=document.getElementById(id);
    if(card&&card.matches('.mset .rc'))card.focus({preventScroll:true});
  }
  var landed=document.querySelector('.mq-job>details[data-landed]');
  function unjob(){
    try{
      var u=new URL(location.href);
      if(!u.searchParams.has('job'))return;
      u.searchParams.delete('job');
      history.replaceState(history.state,'',u.pathname+u.search+u.hash);
    }catch(_){}
  }
  var phone=!!(landed&&S&&S.phone()),touched=false,
      MOVES=['pointerdown','keydown','wheel','touchmove'];
  function touch(){touched=true;}
  function landRow(){
    MOVES.forEach(function(t){window.removeEventListener(t,touch,true);});
    if(touched)return;                                                 /* 사람이 먼저 움직였다 — 자리·초점을 뺏지 않는다 */
    if(phone){
      if(S.openRow(landed.closest('.mq-job')))landed.removeAttribute('data-landed');
      return;
    }
    landed.scrollIntoView({block:'center'});
    var sw=landed.querySelector('[data-bt-sw]');
    if(sw)sw.focus({preventScroll:true});
  }
  /* 착지는 load 뒤 — 주소의 `#merge-<키>` 로 브라우저가 스스로 하는 조각 이동(카드로 굴리고 tabindex 카드에 초점)이 그 전에 끝난다 */
  if(landed){
    if(phone)landed.open=false;
    MOVES.forEach(function(t){window.addEventListener(t,touch,{capture:true,passive:true});});
    if(document.readyState==='complete')setTimeout(landRow,0);
    else window.addEventListener('load',function(){setTimeout(landRow,0);});
  }else land();
  unjob();
  window.addEventListener('hashchange',land);
})();
