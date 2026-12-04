
(function(){
  if(window._blband)return;window._blband=1;
  /* 조각 한 벌을 받아 put 에 넘긴다 — 실패하면 진짜 링크(href)로 간다 */
  function frag(u,href,put){
    fetch(u).then(function(r){
      if(!r.ok)throw new Error(r.status);
      return r.text();
    }).then(function(h){
      var t=document.createElement('template');t.innerHTML=h;
      var node=t.content.firstElementChild;
      if(!node)throw new Error('empty');
      put(node);
    }).catch(function(){location.href=href;});
  }
  /* 줄 blame 의 띠(`.l > .bl`) — 그 줄의 diff 를 **그 줄 아래**에 연다(두 번째는 접는다). 이어지는
     줄의 빈 띠는 앞 줄의 첫 띠(`data-diff`)에서 목적지를 빌리고, 띠의 `data-o`(그 커밋 판에서 이
     줄의 자리)를 `at=` 로 얹어 누른 줄 둘레만 받는다(#717 16회차). ANNOT_JS 의 Enter 도 이 길. */
  /* 조각 닫기 — 커서(.fcur, BLOB_JS)가 그 안이면 **먼저** 소유 줄로 옮긴다(#717 17회차: 조각 행도 걷게
     되자, 안 옮기면 커서가 조각과 함께 사라졌다). 소유 줄 = 조각 앞 형제 중 첫 `.l`. blame 페이지엔
     BLOB_JS 가 없어 _codeCaret 도 없다 — 그땐 지우기만. */
  function close(fr){
    var o=fr,c=window._codeCaret;
    while(o&&(o=o.previousElementSibling)&&!o.classList.contains('l'));
    if(c&&o&&fr.querySelector('.l.fcur'))c.set(o);
    fr.remove();
  }
  window._blclose=close;
  function open(row){
    var b=row.querySelector(':scope > .bl'),a=b&&b.hasAttribute('data-diff')?b:null,r=row;
    while(b&&!a&&(r=r.previousElementSibling)){if(r.classList.contains('l'))a=r.querySelector(':scope > .bl[data-diff]');}
    if(!a)return false;
    var nx=row.nextElementSibling;
    if(nx&&nx.classList.contains('diff-frag')){close(nx);return true;}
    var u=a.getAttribute('data-diff'),o=b.getAttribute('data-o');
    if(o){var x=new URL(u,location.href);x.searchParams.set('at',o);u=x.pathname+x.search;}
    frag(u,a.getAttribute('href'),function(node){
      row.after(node);
      var t=node.querySelector('.l.tgt');if(t)t.scrollIntoView({block:'nearest'});
    });
    return true;
  }
  window._blopen=open;
  /* 조각 안의 「더」 — 넓힌 조각으로 갈아 끼우고, 누른 줄(.tgt)은 화면에서 제자리에 둔다. 커서가 조각 행이면
     표적에서 떨어진 행 수와 캐럿 열을 지켜 새 조각의 같은 행에 다시 세운다(#717 17회차 — 조각이 통째로
     갈리므로 안 그러면 커서가 사라진다). 받는 중에 또 누르면 흘린다(같은 창을 두 번 받는다). */
  function more(fr,m){
    if(fr.hasAttribute('data-busy'))return;
    fr.setAttribute('data-busy','1');
    var c=window._codeCaret,rs=fr.querySelectorAll('.diff > .l'),t0=fr.querySelector('.l.tgt'),
        y0=t0?t0.getBoundingClientRect().top:null,cur=fr.querySelector('.diff > .l.fcur'),
        k=c&&cur&&t0?Array.prototype.indexOf.call(rs,cur)-Array.prototype.indexOf.call(rs,t0):null,
        col=k===null?-1:c.col();
    frag(m.getAttribute('data-more'),m.getAttribute('href'),function(node){
      fr.replaceWith(node);
      var t1=node.querySelector('.l.tgt');
      if(t1&&y0!==null)window.scrollBy(0,t1.getBoundingClientRect().top-y0);
      if(k===null||!t1)return;
      var rs1=node.querySelectorAll('.diff > .l'),j=Array.prototype.indexOf.call(rs1,t1)+k,
          to=rs1[Math.max(0,Math.min(rs1.length-1,j))];
      while(to&&to.classList.contains('h'))to=to.nextElementSibling;
      if(to)c.set(to,col>=0?col:null);
    });
  }
  /* [ ] 키(ANNOT_JS)의 입구 — dir 은 서버가 「더」 링크에 얹는 data-dir(up·dn). 그 방향이 없으면(남은 행 0) false. */
  window._blmore=function(fr,dir){
    var m=fr.querySelector('a.dmore[data-dir="'+dir+'"]');
    if(!m)return false;
    more(fr,m);return true;
  };
  document.addEventListener('click',function(e){
    if(!e.target.closest)return;
    var m=e.target.closest('[data-more]');
    if(m){
      var fr=m.closest('.diff-frag');if(!fr)return;
      e.preventDefault();more(fr,m);
      return;
    }
    var bl=e.target.closest('.l > .bl');
    if(bl){e.preventDefault();open(bl.parentNode);return;}
    /* 목록(기록·문자열 기록)의 「이 커밋 diff」 — 행 아래에 통째로(at 없음) */
    var a=e.target.closest('[data-diff]');
    if(!a)return;
    var row=a.closest('.l')||a.closest('.row');if(!row)return;
    e.preventDefault();
    var nx=row.nextElementSibling;
    if(nx&&nx.classList.contains('diff-frag')){nx.remove();return;}
    frag(a.getAttribute('data-diff'),a.getAttribute('href'),function(node){row.after(node);});
  });
})();
