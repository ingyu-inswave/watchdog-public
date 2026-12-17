(function(){
document.addEventListener('submit',function(e){
  var f=e.target,s=e.submitter;
  setTimeout(function(){
    if(e.defaultPrevented)return;
    /* 띄우기 폼(이슈 #1487 결정 18) — 누른 단추는 말줄임 대신 「띄우는 중」·「멈추고 띄우는 중」, 머리 줄 글도 같은 순간 */
    var L=f.hasAttribute&&f.hasAttribute('data-launch'),stop=L&&f.getAttribute('data-stop-first')==='1';
    f.querySelectorAll('button[type=submit]').forEach(function(b){
      if(b.disabled)return;
      b.disabled=true;b.dataset.guard='1';
      if(b===s||!s){
        if(L){b.dataset.wasHtml=b.innerHTML;b.textContent=stop?'멈추고 띄우는 중':'띄우는 중'}
        else{b.dataset.was=b.textContent;b.textContent='…'}
      }
    });
    if(L)launchBusy(f,stop);
  },0);
});
/* 머리 줄을 「N회차를 띄우는 중 — 길면 20초」로(멈추고 띄우기는 「…을 멈추고 N회차를 띄우는 중 — 길면 35초」 —
   정지 확인 최대 15초 + 띄우기 최대 20초). 다른 단추는 숨기고 잠긴 단추 하나만 둔다. 접이는 숨긴다(상태별 머리 줄 표).
   bfcache 로 돌아오면 아래 pageshow 가 줄을 서버에서 다시 받는다 */
function launchBusy(f,stop){
  var ln=document.getElementById('launch');if(!ln||ln.dataset.busy)return;
  var n=f.getAttribute('data-round')||'',cur=parseInt(f.getAttribute('data-cur-round')||'0',10);
  var bg=f.getAttribute('data-bg8')||'';
  var who=(cur?cur+'회차 세션':'세션')+(bg?'('+bg+')':'');
  var t=stop?who+'을 멈추고 '+n+'회차를 띄우는 중 — 길면 35초':n+'회차를 띄우는 중 — 길면 20초';
  ln.dataset.busy='1';ln.setAttribute('aria-busy','true');
  var dg=ln.querySelector('.dg-d');if(dg)dg.remove();      /* 결론은 누르기 전 이야기다(이슈 #20018 판 3) */
  var what=ln.querySelector('.what');
  if(what){what.textContent='';var p=document.createElement('p');p.textContent=t;what.appendChild(p)}
  var ic=ln.querySelector('.nx-ic');
  if(!ic){ic=document.createElement('span');if(what)ln.insertBefore(ic,what);ln.classList.remove('none')}
  ic.className='nx-ic k-launch';
  ic.innerHTML='<span class="msr spin" aria-hidden="true">progress_activity</span>';
  var go=ln.querySelector('.go');
  if(go){
    var mine=ln.contains(f);
    Array.prototype.forEach.call(go.children,function(c){if(!(mine&&c===f))c.style.display='none'});
    if(!mine){var b=document.createElement('button');b.type='button';b.className='btn sm';b.disabled=true;
      b.textContent=stop?'멈추고 띄우는 중':'띄우는 중';go.appendChild(b)}
  }
  var fold=document.querySelector('.lfold');
  if(fold){
    fold.style.display='none';fold.dataset.busyHid='1';
    var more=fold.closest&&fold.closest('.id-more');if(more)more.open=false;      /* ⋯ 안에서 띄웠으면 칸을 걷어 위 글을 보인다(이슈 #2309) */
  }
}
/* 잠긴 단추를 풀고 띄우는 중으로 바꿔 둔 머리 줄을 서버에서 다시 받는다. bfcache 로 돌아온 때(pageshow)와, 칸 하나 꼴 셸(web/desk.js)이 GET 폼의
   이동을 새 칸으로 넘겨 이 문서가 그대로 남은 때(뒤로 오면 이 문서가 다시 보인다 — pageshow 가 안 온다)가 부른다. 제출 직후 0ms 에 잠그니
   부르는 쪽이 같은 창의 setTimeout(0) 으로 불러야 그 잠금보다 뒤에 선다 */
function release(){
  document.querySelectorAll('button[type=submit][data-guard]').forEach(function(b){
    b.disabled=false;delete b.dataset.guard;
    if(b.dataset.wasHtml){b.innerHTML=b.dataset.wasHtml;delete b.dataset.wasHtml}
    else if(b.dataset.was){b.textContent=b.dataset.was;delete b.dataset.was}
  });
  /* 띄우는 중으로 바꿔 둔 머리 줄 — 서버에서 지금 상태를 다시 받는다(못 받으면 줄 그대로, 새로 고침이 답이다) */
  var ln=document.querySelector('.nx-line[data-busy][data-src]');
  if(ln&&window.fetch){
    fetch(ln.getAttribute('data-src'),{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok)throw new Error(r.status);return r.text();
    }).then(function(h){
      var t=document.createElement('template');t.innerHTML=h;
      var n=t.content.firstElementChild;if(n&&ln.isConnected)ln.replaceWith(n);
    }).catch(function(){});
  }
  document.querySelectorAll('.lfold[data-busy-hid]').forEach(function(d){d.style.display='';delete d.dataset.busyHid});
}
window.wdSubmitGuard={release:release};
window.addEventListener('pageshow',release);
})();
