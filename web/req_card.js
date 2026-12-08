(function(){
  /* 요건 카드(이슈 #1556) — 이슈 상세 사이드 열의 요건 카드·달린 이슈 카드·지정 제안 줄·계보 카드 입구.
     ① 조작 폼(form[data-rq])은 JS 없이 PRG 로 돈다. 여기서는 fmt=json 으로 가로채 셸 되돌리기 알림(web/next.js 의
        window.nxToast — 10초, .toast.nx-toast)을 달고 사이드 열과 머리 표지 줄을 다시 받는다. 되돌리기는 서버가 준 undo 칸을
        같은 주소로 보낸다(시안 판단 37 — 내리기의 되돌리기는 뗀 번호 only 칸까지 그대로 싣는다). JSON 이 실패하면 폼을 그대로 보낸다(PRG — next.js seen() 과 같다).
        서버가 거절 사유를 JSON 으로 주면 아무것도 안 바뀐 것이라 그 사유만 알림에 띄운다.
     ② 「물음 전문 펼치기/접기」 단추 하나만 JS 다 — 물음 하나하나는 details 라 JS 없이 열린다. 단추는 JS 가 없으면 숨어 있다.
     새 움직임은 없다. 주소는 폼 action 과 지금 주소에서 읽어 접두 글자가 없다. */
  if(window._rq)return;window._rq=1;

  function arm(root){
    (root||document).querySelectorAll('.rq-all[hidden]').forEach(function(b){b.hidden=false;});
  }
  arm(document);

  /* 사이드 열·머리 표지 줄 다시 받기 — 카드는 서버가 그린다. 표지 줄(`.id-marks`)은 표지가 있을 때만 서므로 생기면 꼬리 줄 뒤에
     세우고 없어지면 걷는다. 못 받으면 그대로 둔다(새로 고침이 답이다) */
  function refresh(){
    var u=location.pathname+location.search;
    return fetch(u,{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok)throw new Error(r.status);return r.text();
    }).then(function(h){
      var doc=new DOMParser().parseFromString(h,'text/html');
      ['aside.id-side','.id-marks'].forEach(function(sel){
        var cur=document.querySelector(sel),got=doc.querySelector(sel),at=document.querySelector('.id-tail');
        if(got)got=document.importNode(got,true);
        if(cur&&got)cur.replaceWith(got);
        else if(sel==='.id-marks'){if(cur)cur.remove();else if(got&&at)at.after(got);}
      });
      arm(document);
    }).catch(function(){});
  }

  function send(action,body){
    return fetch(action,{method:'POST',credentials:'same-origin',body:body}).then(function(r){
      return r.json();
    });
  }
  function say(text,undo){
    if(window.nxToast)window.nxToast(text,undo);
  }

  function run(form){
    if(form.dataset.busy)return;form.dataset.busy='1';
    var fd=new FormData(form);fd.set('fmt','json');
    send(form.action,new URLSearchParams(fd)).then(function(j){
      delete form.dataset.busy;
      if(j&&j.ok===false&&j.error){say(j.error);return;}
      if(!j||!j.ok)throw new Error('refused');
      refresh();
      var undo=j.undo;
      say(j.msg||'바꿨다',undo?function(){
        var b=new URLSearchParams();
        b.set('token',(form.elements.token||{}).value||'');
        b.set('back',(form.elements.back||{}).value||'');
        b.set('fmt','json');
        Object.keys(undo).forEach(function(k){b.set(k,undo[k]);});
        send(form.action,b).then(function(k){
          if(k&&k.ok===false&&k.error){say('되돌리지 못했다 — '+k.error);return;}   /* 서버 사유 그대로 */
          if(!k||!k.ok)throw new Error('refused');
          refresh();say('되돌렸다 — '+(k.msg||''));
        }).catch(function(){say('되돌리지 못했다 — 새로고침해 확인해라');});
      }:null);
    }).catch(function(){delete form.dataset.busy;form.submit();});
  }
  document.addEventListener('submit',function(e){
    var f=e.target;if(!f.matches||!f.matches('form[data-rq]'))return;
    if(!window.fetch||!window.nxToast||!window.URLSearchParams)return;   /* 알림을 못 띄우면 PRG 그대로 */
    e.preventDefault();run(f);
  });

  document.addEventListener('click',function(e){
    var b=e.target.closest&&e.target.closest('.rq-all');if(!b)return;
    var sec=b.closest('.rq-sec');if(!sec)return;
    var on=b.dataset.on!=='1';
    sec.querySelectorAll('.rq-q,.rq-fold').forEach(function(d){d.open=on;});
    b.dataset.on=on?'1':'';b.textContent=on?'물음 전문 접기':'물음 전문 펼치기';
  });
})();
