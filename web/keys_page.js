/* /keys 화면 전용(이슈 #2345 판단 19·42) — keys_page 가 인라인으로 싣는다. 키 자산(keys.js) 밖이라 단축키를 꺼도 돈다.
   · 거르기 칸([data-wd-filter], 공용 `ui.filter_box`) — 공용 거르기 모듈(`window.wdFilter`, web/filterbox.js — 이 스크립트 앞에
     실린다, 이슈 #20007 판 3)에 엔진만 넘긴다. 지우기·Esc(한 번 지움, 두 번 칸을 나감)·칸 안 「키 n건」·0건 줄(`filter_zero`)·
     주소 `q`·거르는 동안 「켜고 끄기」와 고칠 수 있는 키 카드 접기(`data-wd-fhide`)는 모듈 몫이다. 엔진(`apply`)은 고정 키 카드의
     줄(묶음 section·접이 details 안의 p)을 숨긴다 — 맞춤은 공용 규칙(`wdFilter.match`, 띄어 쓴 낱말 모두 — 판 3 앞에는 통째
     글 하나였다). 치면 걸린 줄이 있는 접이가 열리고, 지우면 처음(접이 닫힘)으로 돌아간다. g 글자 칸은 거르지 않는다(시안
     proto.html 802행). Enter 는 아무것도 안 한다(`top` → false, 결정 이력 3) — 칸이 폼 안이라 그대로 두면 「저장」이
     눌리고, 이 화면 줄에는 열 링크가 없다. 저장 오류 화면은 POST `/keys/save` 의 응답이라 그 주소엔 `q` 를 싣지 않는다(`url`
     → false) — 실으면 그 기록이 GET `/keys/save?q=…` 가 돼 새로고침이 404 다(/db 결과 화면과 같은 가드).
   · 저장하는 중 — 제출이 시작되면 「저장」 단추를 「저장하는 중」(progress_activity)·aria-busy 로 잠근다. 제출 가드
     (submit_guard.js)와 어느 쪽이 먼저 돌아도 같은 끝이다: 가드가 먼저면 그 잠금 위에 글만 바꾸고, 이쪽이 먼저면 가드가
     잠긴 단추를 건너뛴다. 어느 쪽이든 data-guard·wasHtml 을 남겨 가드의 pageshow 가 되돌린다. */
(function(){
  /* 폼은 거르기 칸으로 찾는다 — 저장 주소 글자를 JS 에 두면 접두(WD_BASE) 밑 콘솔에서 어긋난다(tests/test_base_path.py) */
  var q=document.querySelector('form [data-wd-filter]'),F=q&&q.form;if(!F)return;
  var sec=F.querySelector('section'),fix=sec&&sec.parentElement,W=window.wdFilter;
  /* 줄의 찾을 글 — 글쇠는 사이를 띄워(Ctrl K), 하는 일·긴 설명, 묶음·접이 이름 */
  function hay(p,head){
    var ks=[];p.querySelectorAll('kbd, .or').forEach(function(k){ks.push(k.textContent);});
    var last=p.lastElementChild;
    return ks.join(' ')+' '+(last?last.textContent:'')+' '+head;
  }
  /* 착지(이슈 #20485 6-1, 판단 31·58) — 검색 창에서 고른 바로 그 줄(`data-kr`=주소 `at`)을 필터와 상관없이 보이고 표시·초점을 준다.
     검색 창은 이름 색인으로, 이 화면은 낱말로 맞춰 둘이 갈릴 수 있어서다. 친 글을 고치기 전까지 그 줄은 필터가 가려도 선다 */
  var at=(fix&&fix.getAttribute('data-kr-at'))||'',pin=null,pinT=null;
  function apply(t){
    var hit=0;
    if(!fix)return {n:0};
    if(pin&&pinT===null)pinT=t;else if(pin&&t!==pinT)pin=null;
    fix.querySelectorAll(':scope>section, :scope>details').forEach(function(box){
      var h=box.querySelector('h3, summary>span:not(.msr)'),head=h?h.textContent:'',n=0,keep=false;
      box.querySelectorAll(':scope>p').forEach(function(p){
        var ok=!t||W.match(t,[],hay(p,head)),pinned=p===pin;
        p.style.display=ok||pinned?'':'none';if(ok)n++;
        if(pinned)keep=true;
      });
      box.style.display=n||keep?'':'none';hit+=n;
      if(box.tagName==='DETAILS')box.open=(!!t&&n>0)||keep;
    });
    return {n:hit};
  }
  var api=W&&W.mount(q,{apply:apply,top:function(){return false;},url:function(){return !/\/keys\/save$/.test(location.pathname);},zero:function(){return fix?fix.querySelector('[data-wd-fzero]'):null;}});
  if(at&&fix&&window.wdLand){
    var row=Array.prototype.filter.call(fix.querySelectorAll('p[data-kr]'),function(p){return p.getAttribute('data-kr')===at;})[0];
    if(row){
      pin=row;pinT=null;
      if(api&&api.run)api.run();else apply('');
      window.wdLand.mark(row);
    }
  }
  var save=F.querySelector('button.pri');
  F.addEventListener('submit',function(e){
    var s=e.submitter;
    if(!save||(s&&s!==save))return;
    var was=save.innerHTML;
    setTimeout(function(){
      if(e.defaultPrevented)return;
      save.disabled=true;save.dataset.guard='1';
      save.dataset.wasHtml=was;delete save.dataset.was;
      save.setAttribute('aria-busy','true');
      save.innerHTML='<span class="msr spin" aria-hidden="true">progress_activity</span> 저장하는 중';
    },0);
  });
  window.addEventListener('pageshow',function(){if(save)save.removeAttribute('aria-busy');});
})();
