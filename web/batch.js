/* 배치 화면(`/batch`, 이슈 #2310 판 2) — `batch.render_page` 가 밀기 엔진(web/swipe.js `esqSwipe`) 뒤에 인라인으로 싣는다.
   엔진이 없거나 스크립트가 꺼졌으면 아무것도 막지 않는다 — 스위치는 폼 그대로 바로 나가고 타일은 `<details>` 로 펼쳐진다.
   ① 스위치 — 화면은 누른 순간 바뀌고 요청은 10초 뒤에 나간다(`S.defer`: 되돌리기 토스트, 다른 것을 누르거나 떠나면 바로).
      보이는 값은 적어 두지 않고 「서버가 받은 값 + 아직 답을 못 받은 누름들」에서 셈한다(`want`). 앞 누름이 나가는 중에 뒤
      누름을 되돌리거나 앞 것이 거절돼도 마지막으로 살아 있는 값이 선다. 잡 하나는 여러 자리(타일, 펼친 칸, 시트 속 복제)에
      서므로 `[data-job]` 마다 함께 그린다. 타일은 화면을 다시 읽기 전까지 자리를 옮기지 않는다.
      설정 화면 머지 큐 카드 행(`.mq-job`)도 같은 스위치를 쓴다 — 이름·새로 고침 확인은 `[data-job][data-title]` 로 찾는다(이슈 #20168).
   ② 폰 — 타일 머리를 누르면 펼치지 않고 상세 시트가 펼친 칸을 복제해 연다. 시트 속 폼은 저마다 제 값으로 나간다.
      타일 어디든 길게 눌러도 같은 시트다(엔진 `tap:'hold'`, 이슈 #20169) — 누름은 타일 자신의 몫(머리 → 시트, 스위치 → 켬·끔)이고,
      길게 눌러 연 뒤 손을 뗄 때의 누름은 시트가 삼켜 스위치가 바뀌지 않는다. */
(function(){
  var S=window.esqSwipe;if(!S)return;
  var LEFT='wd.batch.left',jobs={};   /* 잡 번호 → {got: 서버가 받은 값, ops: 아직 답을 못 받은 누름(오래된 것 먼저)} */
  function want(j){return j.ops.length?j.ops[j.ops.length-1].on:j.got;}
  function paint(id){
    var on=want(jobs[id]);
    Array.prototype.forEach.call(document.querySelectorAll('[data-job="'+id+'"]'),function(el){
      el.classList.toggle('off',!on);
      var sw=el.querySelector('[data-bt-sw]');if(!sw)return;
      sw.setAttribute('aria-checked',String(on));
      sw.form.elements.on.value=on?'0':'1';
    });
  }
  document.addEventListener('submit',function(e){
    var f=e.target,sw=!e.defaultPrevented&&f.querySelector&&f.querySelector('[data-bt-sw]'),own=sw&&f.closest('[data-job]');
    if(!own)return;
    e.preventDefault();
    var id=own.getAttribute('data-job'),tile=document.querySelector('[data-job="'+id+'"][data-title]'),name=tile?tile.getAttribute('data-title'):'';
    /* 보낼 값은 보이는 스위치에서 정한다 — 숨은 칸은 뒤로 가기 때 브라우저가 옛 글로 되살릴 수 있다 */
    var now=sw.getAttribute('aria-checked')==='true',j=jobs[id]||(jobs[id]={got:now,ops:[]}),op={on:!now};
    j.ops.push(op);
    f.elements.on.value=op.on?'1':'0';
    function undo(){j.ops=j.ops.filter(function(x){return x!==op;});paint(id);}
    function sent(how){
      var i=j.ops.indexOf(op);
      if(how==='beacon')try{sessionStorage.setItem(LEFT,JSON.stringify({id:id,on:op.on,t:Date.now()}));}catch(x){}
      if(i>=0){j.got=op.on;j.ops=j.ops.slice(i+1);}   /* 뒤 누름의 답이 먼저 왔으면 앞 것의 답은 값을 되돌리지 않는다 */
      paint(id);
    }
    var did=name+(op.on?' 켬':' 끔');
    S.defer(f,{keep:true,text:did+' — {s}초 뒤에 보낸다. 화면을 떠나면 바로 보낸다',sentText:did+' — 이미 보냈다',
      back:name+' 스위치를 되돌렸다',onUndo:undo,onFail:undo,onSent:sent});
    paint(id);
  });
  /* 새로 고침은 새 쪽을 받은 뒤에야 pagehide 가 온다 — 떠나기 전에 보낸다. 그래도 새 쪽 요청과 나란히 가서 서버가 옛 값으로 그릴 수
     있다(시험 콘솔 실측 열두 번에 네 번). 떠나며 보낸 값을 적어 두고, 새로 연 화면이 그 값이 아니면 한 번만 다시 받는다 */
  window.addEventListener('beforeunload',function(){S.leave();});
  try{
    var left=JSON.parse(sessionStorage.getItem(LEFT)||'null');
    sessionStorage.removeItem(LEFT);
    var seen=left&&Date.now()-left.t<10000&&document.querySelector('[data-job="'+left.id+'"][data-title]');
    if(seen&&seen.classList.contains('off')===left.on)setTimeout(function(){location.reload();},300);
  }catch(x){}

  S.detail('[data-wd-tiles]','.bt',{title:'.bt-name',meta:'.bt-tail',extra:'.bt-x',acts:'',menu:'',key:'data-key',tap:'hold',open:function(sheet,row){
    /* 꼬리는 글만 복제된다 — 상태 색과 꺼짐은 조상의 표식이 정하므로 시트 몸에 단다 */
    var body=sheet.querySelector('.sd-body'),m=body.querySelector('.sd-m'),ic=row.querySelector('.bt-ic');
    body.setAttribute('data-job',row.getAttribute('data-job'));
    Array.prototype.forEach.call(row.classList,function(c){if(c==='off'||c.indexOf('st-')===0)body.classList.add(c);});
    if(m&&ic)m.insertBefore(ic.cloneNode(true),m.firstChild);
  }});
  document.addEventListener('click',function(e){
    var h=e.target&&e.target.closest&&e.target.closest('.bt>details>summary');
    if(!h||e.defaultPrevented||!S.phone())return;
    var sh=window.esqSheet;
    if((sh&&sh.isOpen())||S.openRow(h.closest('.bt')))e.preventDefault();
  });
  /* 시트 안 편집 칸을 건드렸으면 좌우 넘김을 멈춘다(web/swipe.js `side`) — 넘기면 고친 것을 잃는다 */
  document.addEventListener('input',function(e){
    var f=e.target&&e.target.closest&&e.target.closest('.sheet .bt-form');
    if(f)f.setAttribute('data-dirty','');
  });
})();
