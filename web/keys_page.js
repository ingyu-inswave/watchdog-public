/* /keys 화면 전용(이슈 #2345 판단 19·42) — keys_page 가 인라인으로 싣는다. 키 자산(keys.js) 밖이라 단축키를 꺼도 돈다.
   · 거르기 칸([data-wd-filter]) — 고정 키 카드의 줄(묶음 section·접이 details 안의 p)을 치는 대로 숨긴다. 치면 걸린 줄이 있는
     접이가 열리고, 지우면 처음(접이 닫힘)으로 돌아간다. g 글자 칸은 거르지 않는다(시안 proto.html 802행). 0건이면 한 줄.
     Enter 는 폼을 보내지 않는다 — 칸이 폼 안이라 그대로 두면 「저장」이 눌린다. 걸린 행으로 가는 ↓·Enter 는 kbdbase 몫인데
     이 화면에는 행이 없어 아무것도 안 한다. Esc 는 kbdbase 가 거르기를 둔 채 들어오기 전 자리로 돌린다(판단 26).
   · 저장하는 중 — 제출이 시작되면 「저장」 단추를 「저장하는 중」(progress_activity)·aria-busy 로 잠근다. 제출 가드
     (submit_guard.js)와 어느 쪽이 먼저 돌아도 같은 끝이다: 가드가 먼저면 그 잠금 위에 글만 바꾸고, 이쪽이 먼저면 가드가
     잠긴 단추를 건너뛴다. 어느 쪽이든 data-guard·wasHtml 을 남겨 가드의 pageshow 가 되돌린다. */
(function(){
  /* 폼은 거르기 칸으로 찾는다 — 저장 주소 글자를 JS 에 두면 접두(WD_BASE) 밑 콘솔에서 어긋난다(tests/test_base_path.py) */
  var q=document.querySelector('form [data-wd-filter]'),F=q&&q.form;if(!F)return;
  var sec=F.querySelector('section'),fix=sec&&sec.parentElement,empty=null;
  function low(s){return String(s||'').toLowerCase();}
  /* 줄의 찾을 글 — 글쇠는 사이를 띄워(Ctrl K), 하는 일·긴 설명, 묶음·접이 이름 */
  function hay(p,head){
    var ks=[];p.querySelectorAll('kbd, .or').forEach(function(k){ks.push(k.textContent);});
    var last=p.lastElementChild;
    return low(ks.join(' ')+' '+(last?last.textContent:'')+' '+head);
  }
  function apply(){
    if(!q||!fix)return;
    var raw=q.value.trim(),t=low(raw),hit=0;
    fix.querySelectorAll(':scope>section, :scope>details').forEach(function(box){
      var h=box.querySelector('h3, summary>span:not(.msr)'),head=h?h.textContent:'',n=0;
      box.querySelectorAll(':scope>p').forEach(function(p){
        var ok=!t||hay(p,head).indexOf(t)>=0;
        p.style.display=ok?'':'none';if(ok)n++;
      });
      box.style.display=n?'':'none';hit+=n;
      if(box.tagName==='DETAILS')box.open=!!t&&n>0;
    });
    if(!empty){empty=document.createElement('p');empty.setAttribute('role','status');fix.appendChild(empty);}
    empty.style.display=t&&!hit?'':'none';
    empty.textContent=t&&!hit?'「'+raw+'」 에 맞는 키가 없다 — 거르기를 지우면 전체가 보인다':'';
  }
  if(q){
    q.addEventListener('input',apply);
    q.addEventListener('keydown',function(e){if(e.key==='Enter'&&!e.isComposing)e.preventDefault();});
    if(q.value)apply();   /* 뒤로 가기로 돌아와 칸에 글이 남아 있으면 */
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
      save.innerHTML='<span class="msr" aria-hidden="true">progress_activity</span> 저장하는 중';
    },0);
  });
  window.addEventListener('pageshow',function(){if(save)save.removeAttribute('aria-busy');});
})();
