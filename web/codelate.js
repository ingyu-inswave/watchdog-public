/* 아직 안 푼 판으로 먼저 그린 파일 화면을 뒤에 채우기(이슈 #20668) — `codeview.render_blob` 이 본문 끝에 인라인으로 싣는다.
   조각 주소는 제 태그의 `data-late-src` 다. 뿌리에 `data-again` 이 있으면 아직 푸는 중이라 잠시 뒤 다시 묻는다(1분까지).
   다 풀렸으면 빈자리(`[data-late]`)에 조각의 글을 넣고, 자리만 먼저 선 단추(`[data-late-btn]`, 값이 제 이름)를 눌리게 푼다.
   풀기가 졌으면 뿌리의 `data-why` 가 까닭이라 단추는 잠근 채 그렇게 적는다. */
(function(){
  var src=document.currentScript&&document.currentScript.getAttribute('data-late-src'),n=0,EVERY=1000,MAX=60;
  if(!src||!window.fetch)return;
  function each(sel,f){document.querySelectorAll(sel).forEach(f);}
  function done(html,why,tail){
    each('[data-late]',function(el){el.innerHTML=html;el.removeAttribute('data-late');});
    each('[data-late-btn]',function(b){
      b.textContent=b.getAttribute('data-late-btn')+(why?' — '+tail:'');
      b.title=why;
      b.disabled=!!why;
      if(!why)b.removeAttribute('data-late-btn');
    });
  }
  function ask(){
    fetch(src,{credentials:'same-origin'}).then(function(r){
      if(!r.ok)throw new Error(String(r.status));
      return r.text();
    }).then(function(h){
      var t=document.createElement('template');t.innerHTML=h;
      var root=t.content.firstElementChild;
      if(root&&root.classList.contains('late-frag')&&!root.hasAttribute('data-again'))
        done(root.innerHTML,root.getAttribute('data-why')||'','스냅샷을 못 만들었다');
      else again();
    }).catch(again);
  }
  function again(){
    if(++n<MAX)setTimeout(ask,EVERY);
    else done('<p class="meta">스냅샷 준비가 오래 걸린다 — 새로고침으로 확인한다.</p>','새로고침으로 확인한다','준비가 오래 걸린다');
  }
  setTimeout(ask,EVERY);
})();
