(function(){
  /* 「방금 처리」 줄(이슈 #1229 D2, 결정 32·53) — 밀어서 보낸 동작을 같은 탭 `sessionStorage['dlg-recent']`(앞에 넣기, 최대 5)에
     두고 화면의 `.dlg-recent` 자리(서버가 숨긴 채 그린다 — `delegate_view.recent_slot`)에 그린다. 맡길 거리(web/delegate.js)와
     「지금」(web/next.js)이 같이 쓴다 — 그 둘보다 먼저 실린다. 밀기 엔진(web/swipe.js)은 이 파일을 모른다.
       window.esqRecent.add(iid, kind) — kind 'give'|'later'|'resume'|'park'|'archive'. draw() — 자리를 다시 그린다.
     맡김·이어 실행 → 대화 보기, 나중에(보관) → 되살리기(보관 해제 폼 — 토큰은 이 화면의 폼에서 읽는다), 대기로·보관 → 이슈 열기.
     자리의 data-issues 는 접두 품은 이슈 주소 머리, data-back 은 되살리기 뒤 돌아올 곳이다. */
  if(window.esqRecent)return;
  var KEY='dlg-recent',WORD={give:'맡김',later:'보관',resume:'이어 실행',park:'대기로',archive:'보관'};
  function list(){try{return JSON.parse(sessionStorage.getItem(KEY)||'[]')||[];}catch(e){return [];}}
  function save(l){try{sessionStorage.setItem(KEY,JSON.stringify(l.slice(0,5)));}catch(e){}}
  function add(iid,kind){var l=list();l.unshift({iid:parseInt(iid,10),kind:kind,at:Date.now()});save(l);draw();}
  function hm(t){var d=new Date(t);return ('0'+d.getHours()).slice(-2)+':'+('0'+d.getMinutes()).slice(-2);}
  function ic(n){var e=document.createElement('span');e.className='msr';e.setAttribute('aria-hidden','true');e.textContent=n;return e;}
  function draw(){
    var box=document.querySelector('.dlg-recent');if(!box)return;
    var l=list(),base=box.getAttribute('data-issues'),tok=document.querySelector('form input[name=token]');
    box.textContent='';box.hidden=!(l.length&&base);if(box.hidden)return;
    var h=document.createElement('h3');h.textContent='방금 처리';box.appendChild(h);
    l.forEach(function(it){
      var ln=document.createElement('div');ln.className='ln';
      var sp=document.createElement('span');sp.textContent='#'+it.iid+' '+(WORD[it.kind]||'')+' '+hm(it.at);ln.appendChild(sp);
      var go;
      if(it.kind==='later'&&tok){
        go=document.createElement('form');go.method='post';go.action=base+it.iid+'/unarchive';go.setAttribute('data-at',String(it.at));
        [['token',tok.value],['back',box.getAttribute('data-back')||'']].forEach(function(kv){
          var i=document.createElement('input');i.type='hidden';i.name=kv[0];i.value=kv[1];go.appendChild(i);});
        var b=document.createElement('button');b.type='submit';b.className='btn sm ghost';b.appendChild(ic('undo'));
        b.appendChild(document.createTextNode('되살리기'));go.appendChild(b);
      }else{
        var talk=it.kind==='give'||it.kind==='resume';
        go=document.createElement('a');go.className='btn sm ghost';go.href=base+it.iid+(talk?'/talk':'');
        go.appendChild(ic(talk?'forum':'open_in_new'));go.appendChild(document.createTextNode(talk?'대화 보기':'이슈 열기'));
      }
      ln.appendChild(go);box.appendChild(ln);
    });
  }
  /* 되살리면 그 줄은 목록에서 뺀다(보관 해제 POST 는 평범한 폼 제출 — 돌아오면 줄이 없다) */
  document.addEventListener('submit',function(e){
    var f=e.target;if(!f.matches||!f.matches('.dlg-recent form[data-at]'))return;
    var at=f.getAttribute('data-at');save(list().filter(function(x){return String(x.at)!==at;}));
  });
  window.addEventListener('pageshow',function(e){if(e.persisted)draw();});
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',draw);else draw();
  window.esqRecent={add:add,draw:draw};
})();
