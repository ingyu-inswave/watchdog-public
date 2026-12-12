/* 설정 화면 「머지 큐」 카드(`/settings#merge-<키>`, 이슈 #20168) — `settings_page.render_page` 가 밀기 엔진(web/swipe.js `esqSwipe`)과
   배치 화면 스크립트(web/batch.js) 뒤에 인라인으로 싣는다. 스위치 유예·되돌리기·떠날 때 보내기는 batch.js 가 같은 `[data-bt-sw]` 로
   돌린다 — 여기는 카드 몫만 한다. 스크립트가 없으면 작업 행은 `<details>` 로 펼쳐지고 폼은 그대로 나간다.
   ① 폰 — 작업 행을 누르면 펼치지 않고 상세 시트가 펼친 칸(`.mq-ed`)을 복제해 연다(배치 화면과 같은 시트·같은 값)
   ② 데스크톱 — 행을 펼치면(같은 `name` 의 다른 행은 브라우저가 닫는다) 그 칸의 스위치에 초점, Esc 는 접고 초점을 행으로
   ③ 폭 720px 밑에서는 선언 블록 둘(머지 게이트·내보내기)을 접은 채 연다 — 고치는 칸(시점)이 첫 화면에 닿게(판단 4)
   ④ `#merge-<키>` 로 오면 그 카드에 초점(다른 화면의 입구가 이 꼴로 잇는다) */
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
    }});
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
  land();
  window.addEventListener('hashchange',land);
})();
