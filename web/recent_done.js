(function(){
  /* 「방금 처리」 줄(이슈 #1229 D2, 결정 32·53) — 밀어서 보낸 동작을 같은 탭 `sessionStorage['dlg-recent']`(앞에 넣기, 최대 5)에
     두고 화면의 `.dlg-recent` 자리(서버가 숨긴 채 그린다 — `delegate_view.recent_slot`)에 그린다. 맡길 거리(web/delegate.js)와
     결정 판(web/next.js·web/decpanel.js)이 같이 쓴다 — 그 셋보다 먼저 실린다. 밀기 엔진(web/swipe.js)은 이 파일을 모른다.
       window.esqRecent.add(iid, kind, extra) — kind 'give'|'later'|'resume'|'park'|'archive'|'answer'|'seen'.
         extra 는 기록에 함께 담는다 — answer 의 `dids`(답한 결정 id 목록), seen 의 `prev`(봤음 전 값). draw() — 자리를 다시 그린다.
       window.esqRecent.drop(iid, dids) — 방금 적은 답함에서 이 결정들을 뺀다. 떠나며 낸 답을 서버가 거절한 것이다(이슈 #20765).
     맡길 거리 자리: 단추 줄 — 맡김·다시 띄우기 → 대화 보기, 나중에(보관) → 되살리기(보관 해제 폼 — 토큰은 이 화면의 폼에서 읽는다),
     대기로·보관 → 이슈 열기.
     「지금」 자리(`data-rp="1"` — 절 「방금 처리」·한 줄 행)는 「지금」 쪽과 함께 걷었다(#20145 판 2).
     자리의 data-issues 는 접두 품은 이슈 주소 머리, data-back 은 되살리기 뒤 돌아올 곳이다. */
  if(window.esqRecent)return;
  var KEY='dlg-recent',WORD={give:'맡김',later:'보관',resume:'다시 띄움',park:'대기로',archive:'보관',answer:'답함',seen:'봤음'};
  function list(){try{return JSON.parse(sessionStorage.getItem(KEY)||'[]')||[];}catch(e){return [];}}
  function save(l){try{sessionStorage.setItem(KEY,JSON.stringify(l.slice(0,5)));}catch(e){}}
  function add(iid,kind,extra){
    var it={iid:parseInt(iid,10),kind:kind,at:Date.now()};
    if(extra&&typeof extra==='object')Object.keys(extra).forEach(function(k){if(!(k in it))it[k]=extra[k];});
    var l=list();l.unshift(it);save(l);draw();
  }
  function drop(iid,dids){
    var l=list(),it=l.filter(function(x){return x.iid===+iid&&x.kind==='answer'&&(x.dids||[]).some(function(d){return dids.indexOf(d)>=0;});})[0];
    if(!it)return;
    it.dids=it.dids.filter(function(d){return dids.indexOf(d)<0;});
    save(it.dids.length?l:l.filter(function(x){return x!==it;}));draw();
  }
  function hm(t){var d=new Date(t);return ('0'+d.getHours()).slice(-2)+':'+('0'+d.getMinutes()).slice(-2);}
  function ic(n){var e=document.createElement('span');e.className='msr';e.setAttribute('aria-hidden','true');e.textContent=n;return e;}
  function form(action,at,fields,cls,icon,label){
    var f=document.createElement('form');f.method='post';f.action=action;f.setAttribute('data-at',String(at));
    fields.forEach(function(kv){
      var i=document.createElement('input');i.type='hidden';i.name=kv[0];i.value=kv[1];f.appendChild(i);});
    var b=document.createElement('button');b.type='submit';b.className=cls;b.appendChild(ic(icon));
    b.appendChild(document.createTextNode(label));f.appendChild(b);
    return f;
  }
  function link(href,cls,icon,label){
    var a=document.createElement('a');a.className=cls;a.href=href;
    a.appendChild(ic(icon));a.appendChild(document.createTextNode(label));return a;
  }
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
        go=form(base+it.iid+'/unarchive',it.at,[['token',tok.value],['back',box.getAttribute('data-back')||'']],
                'btn sm ghost','undo','되살리기');
      }else{
        var talk=it.kind==='give'||it.kind==='resume';
        go=link(base+it.iid+(talk?'/talk':''),'btn sm ghost',talk?'forum':'open_in_new',talk?'대화 보기':'이슈 열기');
      }
      ln.appendChild(go);box.appendChild(ln);
    });
  }
  /* 되살리기·다시 열기·안 봄으로를 보내면 그 줄은 목록에서 뺀다(평범한 폼 제출 — 돌아오면 줄이 없다) */
  document.addEventListener('submit',function(e){
    var f=e.target;if(!f.matches||!f.matches('.dlg-recent form[data-at]'))return;
    var at=f.getAttribute('data-at');save(list().filter(function(x){return String(x.at)!==at;}));
  });
  window.addEventListener('pageshow',function(e){if(e.persisted)draw();});
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',draw);else draw();
  window.esqRecent={add:add,drop:drop,draw:draw};
})();
