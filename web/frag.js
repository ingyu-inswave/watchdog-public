
(function(){
  function load(el,n){
    fetch(el.dataset.frag).then(function(r){
      if(!r.ok)throw new Error(r.status);
      return r.text();
    }).then(function(h){
      var t=document.createElement('template');
      t.innerHTML=h;
      var node=t.content.firstElementChild;
      if(!node){el.remove();return;}
      /* 포커스가 이 자리 안에 있었으면 같은 항목으로 되돌린다(#1077) */
      var fk=window._focusKeep&&window._focusKeep.key(el);
      el.replaceWith(node);
      if(fk)window._focusKeep.restore(node,fk);
      var again=node.getAttribute('data-refetch');
      if(!again)return;
      if(n<4){
        setTimeout(function(){
          node.dataset.frag=again;
          load(node,n+1);
        },4000*Math.pow(2,n));
      }else{
        var b=node.querySelector('.busy');
        if(b)b.textContent=' · 갱신 지연 — 새로고침으로 확인';
        /* 끝내 못 받은 자리가 스스로 말할 글(이슈 #1327 B10) — 「모으는 중」을 그 글 + 새로고침으로 바꾼다 */
        var g=node.querySelector('[data-giveup]');
        if(g){g.textContent=g.getAttribute('data-giveup')+' · ';var a=document.createElement('a');a.href='';
          a.textContent='새로고침';g.appendChild(a);}
      }
    }).catch(function(){
      if(n>0)return;
      /* 자리가 스스로 실패 글을 든 경우(이슈 #1964 계보 카드 띄우기 자리) — 경고 상자 대신 그 글을 링크로 그린다 */
      var fb=el.getAttribute('data-fail');
      if(fb){
        var p=document.createElement('p');p.className='cs-pend';
        var l=document.createElement('a');l.href=el.getAttribute('data-fail-href')||'';l.textContent=fb;
        p.appendChild(l);el.removeAttribute('data-frag');el.textContent='';el.appendChild(p);
        return;
      }
      el.className='alert';
      el.innerHTML='<b><span class="msr" aria-hidden="true">warning</span> 카드를 불러오지 못했다</b>'
        +'<a href="">새로고침</a>';
    });
  }
  document.querySelectorAll('[data-frag]').forEach(function(el){load(el,0)});
})();
