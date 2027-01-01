/* 「사진 붙이기」와 옮긴 뒤의 줄(이슈 #20792) — 사진이 하나도 없는 회의록에도 실리는 몫이라, 사진 카드가 쓰는 것(`web/photos.js`)과 갈라 둔다. 그쪽은
   여기의 도우미(`window.wdPhotoKit`)를 빌려 쓰고 제 동작을 `ACT` 에 더한다. 듣개는 문서에 한 벌이라 카드가 갈려도 산다.
   - 자리가 바뀌는 동작은 화면을 다시 받는다 — 머리의 장수와 삭제의 물음이 함께 맞아야 한다. 옮긴 뒤의 「되돌리기」는 이 탭의 `wd.ph.moved` 에 적어 두고
     다시 선 화면이 그린다(마지막 사진을 옮긴 회의록에는 카드가 없어 여기서 세운다). 그 화면을 떠나면 버린다. */
(function(){
  var W=window,D=document;
  if(W.wdPhotoKit)return;

  /* ── 도우미 ── */
  function esc(s){return String(s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#x27;'}[c];});}
  function base(){return W.WD_BASE||'';}
  function all(q,r){return Array.prototype.slice.call((r||D).querySelectorAll(q));}
  function one(q,r){return (r||D).querySelector(q);}
  function icon(n){return '<span class="msr" aria-hidden="true">'+n+'</span>';}
  function here(){return location.pathname.slice(base().length);}      /* 이 화면의 접두 없는 주소 */
  function root(){return D.getElementById('photos');}
  function tok(){var i=one('input[name=token]');return i?i.value:'';}
  function touch(){return W.matchMedia('(pointer:coarse)').matches;}
  /* 부른다 → 답의 객체. 못 닿거나 JSON 이 아니면 {ok:false, why} 다. 던지지 않는다 */
  function ask(path,body){
    var c=new AbortController(),t=setTimeout(function(){c.abort();},30000),o={credentials:'same-origin',cache:'no-store',signal:c.signal};
    if(body){o.method='POST';o.body=new URLSearchParams(body);}
    return fetch(base()+path,o).then(function(r){return r.text().then(function(s){
      var j=null;
      try{j=JSON.parse(s);}catch(_){}
      if(!j||typeof j!=='object')return {ok:false,why:'관제소가 받지 못했다('+r.status+')'};
      if(!j.ok&&!j.why)j.why=j.message||j.error||'관제소가 받지 못했다('+r.status+')';
      return j;
    });}).catch(function(){return {ok:false,why:'지금 관제소에 안 닿는다'};}).then(function(j){clearTimeout(t);return j;});
  }
  function post(ph,verb,body){body=body||{};body.token=tok();return ask('/photos/'+ph+'/'+verb,body);}
  /* 화면을 옮긴다(접두 없는 주소). 같은 화면이면 다시 받는다. 셸의 칸이면 그 표지를 잇고, 아래에 덮인 목록이 드러날 때 새로 받게 때를 적는다(`web/joinnav.js`) */
  function go(to){
    var u=new URL(base()+to,location.href),here=new URLSearchParams(location.search);
    ['wdslot','wdstage'].forEach(function(k){if(here.has(k))u.searchParams.set(k,here.get(k));});
    try{sessionStorage.setItem('wd.jn.at',String(Date.now()));}catch(_){}
    function run(){
      if(u.pathname!==location.pathname){location.replace(u.href);return;}
      if(u.hash)history.replaceState(history.state,'',location.pathname+location.search+u.hash);
      location.reload();
    }
    if(W.wdBack)W.wdBack.after(run);else run();
  }
  /* 진 까닭 한 줄 — `after` 바로 뒤에 선다. 빈 글이면 걷는다 */
  function say(after,why){
    var p=after.nextElementSibling;
    if(!p||!p.classList.contains('ph-err')){
      if(!why)return;
      p=D.createElement('p');p.className='ph-err';p.setAttribute('role','alert');
      after.parentNode.insertBefore(p,after.nextSibling);
    }
    if(why)p.textContent=why;else p.remove();
  }
  function lock(b,on){if(on)b.setAttribute('aria-disabled','true');else b.removeAttribute('aria-disabled');}
  function locked(b){return b.getAttribute('aria-disabled')==='true';}

  /* ── 옮긴 뒤 ── */
  var MOVED='wd.ph.moved',moved=[];
  function stash(path,list){try{if(list.length)sessionStorage.setItem(MOVED,JSON.stringify({p:path,l:list,go:1}));else sessionStorage.removeItem(MOVED);}catch(_){}}
  /* 우리가 다시 받은 화면이거나 사람이 새로 고친 화면이면 되살린다. 떠났다 온 것이면 버린다 */
  function recall(){
    var o=null,how='';
    try{o=JSON.parse(sessionStorage.getItem(MOVED));how=performance.getEntriesByType('navigation')[0].type;}catch(_){}
    if(!o||o.p!==here()||!o.go&&how!=='reload'){stash('',[]);return;}
    moved=o.l;
    try{sessionStorage.setItem(MOVED,JSON.stringify({p:o.p,l:o.l}));}catch(_){}
    decorate();
    if(o.go)land();
  }
  /* 다 실린 뒤에 준다 — 주소의 `#photos` 를 브라우저가 실을 때 카드로 초점을 옮긴다 */
  function land(){
    if(D.readyState!=='complete'){W.addEventListener('load',function(){setTimeout(land,0);},{once:true});return;}
    var b=one('.ph-moved button')||one('.ph-moved a');
    if(!b)return;
    if(!touch())b.focus({preventScroll:true});
    b.closest('.ph-moved').scrollIntoView({block:'nearest'});
  }
  function decorate(){
    var r=root(),t;
    if(!moved.length)return;
    if(!r){                                 /* 붙어 있던 것이 다 떠났다 */
      r=D.createElement('section');r.className='card ph-card';r.id='photos';r.tabIndex=-1;
      t=one('.mt-two');
      if(t)t.appendChild(r);else if((t=D.getElementById('tools')))t.parentNode.insertBefore(r,t);else return;
    }
    all('.ph-moved',r).forEach(function(x){x.remove();});
    moved.slice().reverse().forEach(function(m){
      var d=D.createElement('div');d.className='ph-foot ph-moved';
      d.innerHTML=(m.go.split('#')[0]===here()?'<span class="ph-m">'+esc(m.line)+'</span>':'<a class="ph-m" href="'+esc(base()+m.go)+'">'+esc(m.line)+'</a>')+(m.back===undefined?'':'<button type="button" class="btn sm ph-out" data-act="unmove" data-ph="'+esc(m.ph)+'">'+icon('undo')+'되돌리기</button>');
      r.insertBefore(d,r.firstChild);
    });
  }
  function unmove(b){
    var m=moved.filter(function(x){return x.ph===b.dataset.ph;})[0],line=b.closest('.ph-moved');
    if(!m||locked(b))return;
    lock(b,true);say(line,'');
    post(m.ph,'move',{to:m.back}).then(function(j){
      if(!j.ok){lock(b,false);say(line,j.why);return;}
      /* 메모에서 붙인 것을 되돌리면 이 회의록에 없다 — 메모로 돌아간다 */
      var to=m.go.split('#')[0]===here()?j.go:here()+'#photos';
      stash(here(),moved.filter(function(x){return x!==m;}));
      go(to);
    });
  }

  /* ── 붙이기 ── */
  var A={files:null,busy:false,input:null};
  function add(b){
    if(A.busy)return;
    var i=A.input=D.createElement('input');i.type='file';i.accept='image/*';i.multiple=true;      /* 손을 놓으면 브라우저가 거둘 수 있어 들고 있는다 */
    i.addEventListener('change',function(){if(i.files.length)upload(b,Array.prototype.slice.call(i.files));});
    i.click();
  }
  /* 올리는 동안 연 창(견주기, 옮기기)이 있으면 닫힌 뒤에 부른다 — 화면을 새로 받으면 그 창이 닫힌다. 부르기 직전마다 다시 본다 */
  function idle(fn){if(one('dialog[open]'))setTimeout(function(){idle(fn);},300);else fn();}
  function upload(b,files){
    var w=one('span:last-child',b),row=b.parentNode,S=W.WdPhotoSend,old=one('.ph-re',row);
    if(old)old.remove();
    say(b,'');
    if(!S){say(b,'화면을 새로 고친 뒤 다시 누른다');return;}
    /* 「정리 중」 회의록은 30초마다 스스로 다시 받는다 — 표지가 선 동안은 안 받는다(web/fresh.js) */
    A.busy=true;lock(b,true);row.setAttribute('data-fresh-hold','');w.setAttribute('aria-live','polite');
    S.send(files,{to:'meet:'+b.dataset.mid,src:'file',token:tok(),onStep:function(i,n){w.textContent='관제소로 보내는 중 · '+n+'장 가운데 '+i+'장';}}).then(function(j){
      if(j.ok){idle(function(){A.busy=false;row.removeAttribute('data-fresh-hold');go(j.go.split('#')[0]+'#photos');});return;}
      A.busy=false;row.removeAttribute('data-fresh-hold');
      lock(b,false);w.textContent='사진 붙이기';
      say(b,j.why);
      var r=D.createElement('button');r.type='button';r.className='ph-re';r.innerHTML=icon('replay')+' <span>다시 보내기</span>';
      r.addEventListener('click',function(){upload(b,files);});
      row.appendChild(r);
    });
  }

  /* ── 누름 ── */
  var ACT={add:add,unmove:unmove};
  D.addEventListener('click',function(e){
    var b=e.target.closest?e.target.closest('[data-act]'):null,f=b&&ACT[b.dataset.act];
    if(!f||b.closest('dialog')||e.defaultPrevented||e.button||b.type==='submit'||!b.closest('.ph-card,.ph-ask,.mt-head,#tools'))return;
    if(b.tagName==='A'){if(e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;e.preventDefault();}
    f(b);
  });

  W.wdPhotoKit={ACT:ACT,all:all,ask:ask,base:base,decorate:decorate,esc:esc,go:go,here:here,icon:icon,lock:lock,locked:locked,moved:function(){return moved;},one:one,
                post:post,root:root,say:say,stash:stash,touch:touch};
  if(D.readyState==='loading')D.addEventListener('DOMContentLoaded',recall);else recall();
})();
