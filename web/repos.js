/* 저장소 화면(`/repos`, 이슈 #20028) — `repos_page.render_page` 가 밀기 엔진·행 판 스크립트 뒤에 인라인으로 싣는다.
   판과 시트는 행 안 내용(`.rs-k`)의 복제라 단추와 폼을 문서에서 받는다.
   - 「명령 복사」(`[data-copy]`)는 클립보드에 담기만 한다 — 실행하지 않는다.
   - 「점검 다시」(`form[data-repo-check]`)와 「모두 점검」(`[data-repo-check-all]`, 폰은 당기기도 — web/sheet.js `data-ptr-press`)은 저장소마다
     요청 하나다. 기다리는 동안 `rs-busy` 가 「점검 중 · 앞 점검 …」을 켜고 앞 결과를 남긴다(결정 43). 답의 `list` 에서 그 저장소의 행만
     바꾼다. 못 쟀으면(`ok` 거짓·끊김) 앞 결과를 두고 `rs-undone` 이 그 행에서 「점검하지 못했다」를 켠다(8.10절).
   - 판과 시트: 답이 왔을 때 **그 저장소를 보이며 열려 있는** 것만 새 내용으로 바꾼다(`views`). 여는 일은 하지 않으므로 그새 닫았거나 다른
     행을 열었으면 손대지 않는다. 행 요소를 갈지 않고 속만 바꿔, 행 판의 고른 표식과 포커스가 그대로다. 펼친 접이와 스크롤 자리도 잇는다.
   - `#repo-<키>` 로 열면 그 판을 열고 조각을 주소에서 지운다 — 남겨 두면 닫은 판이 뒤로가기 때마다 다시 열린다. 모르는 키면 아무 일도 없다.
   DOM 없는 판정은 `window.esqRepos` 로 내놓는다(tests/test_repos_js.py). */
(function(){
  var OPEN='.rp-panel:not([hidden]) .rs-k,.sheet.on .rs-k',WAIT_MS=60000,FAIL='점검하지 못했다';

  /* ── 판정 ── */
  function hashKey(h){
    h=String(h||'').replace(/^#/,'');
    try{h=decodeURIComponent(h);}catch(x){}
    var m=/^repo-([A-Za-z0-9-]+)$/.exec(h);
    return m?m[1]:'';
  }
  function shownKey(k){var f=k.querySelector('form[data-repo-check]');return f?f.getAttribute('data-repo-check'):'';}
  function views(doc,key){return [].filter.call(doc.querySelectorAll(OPEN),function(k){return shownKey(k)===key;});}
  /* 접이를 다시 찾는 이름 — 요약 글에서 수를 뺀다(「사람 없이 도는 일 5」). 검사 원문은 손볼 것마다 있어 그 제목을 함께 본다 */
  function foldName(summary,title){return (title?title+'|':'')+String(summary||'').replace(/\s*\d+\s*$/,'').trim();}
  /* 답 → {ok, net, say}. 답이 없거나 다른 저장소의 것이면 못 잰 것이다 */
  function outcome(d,key){
    if(!d||!d.ok||d.key!==key||!d.list)return {ok:false,net:true,say:(d&&d.toast)||FAIL};
    return {ok:true,net:d.net!==false,say:d.toast||''};
  }
  /* 「모두 점검」의 알림 하나 — rs = [{name, ok, net}] */
  function tally(rs){
    var bad=rs.filter(function(r){return !r.ok;}),far=rs.filter(function(r){return r.ok&&!r.net;}),n=rs.length-bad.length,out=[];
    if(!rs.length)return '';
    if(n)out.push(n+'곳 점검했다');
    if(far.length)out.push('GitHub 에 못 닿은 '+far.length+'곳은 받아 둔 선언으로 봤다');
    if(bad.length)out.push(bad.map(function(r){return r.name;}).join(', ')+' '+FAIL);
    return out.join('. ');
  }
  window.esqRepos={hashKey:hashKey,views:views,foldName:foldName,outcome:outcome,tally:tally};

  /* ── 화면 ── */
  var on={},all=false,headAt=0,asideText=null;
  function say(text){if(text&&window.esqSwipe&&esqSwipe.toast)esqSwipe.toast(text);}
  function find(root,key){
    return [].filter.call(root.querySelectorAll('.rp-row[data-key]'),function(r){return r.getAttribute('data-key')===key;})[0]||null;
  }
  function rowOf(key){return find(document,'repo-'+key);}
  function nameOf(row){var b=row.querySelector('.rs-nm b');return b?b.textContent:'';}
  function one(root,sel){return root.querySelector('[data-repos] '+sel);}

  /* 행, 행 안 원본, 열린 판·시트에 함께 단다 — 점검하는 동안 연 판도 원본의 복제라 같은 꼴로 선다 */
  function mark(key,busy,undone){
    var row=rowOf(key);if(!row)return;
    [row].concat([].slice.call(row.querySelectorAll('.rs-k')),views(document,key)).forEach(function(el){
      el.classList.toggle('rs-busy',busy);el.classList.toggle('rs-undone',undone);
      [].forEach.call(el.querySelectorAll('form[data-repo-check] button'),function(b){b.disabled=busy;});
    });
  }
  function paintHead(){
    var a=one(document,'.rs-aside'),b=one(document,'[data-repo-check-all]'),busy=Object.keys(on).length>0;
    if(a){if(asideText===null)asideText=a.textContent;a.textContent=busy?'점검 중':asideText;}
    if(b)b.disabled=all;
  }
  function takeHead(d,fresh){
    if(!(d.at>=headAt))return;
    headAt=d.at;
    ['.rs-sum','.rs-net'].forEach(function(s){var o=one(document,s),n=one(fresh,s);if(o&&n)o.textContent=n.textContent;});
    var n=one(fresh,'.rs-aside');if(n)asideText=n.textContent;
    var o=find(document,'unpicked'),u=find(fresh,'unpicked');if(o&&u)takeRow(o,u);   /* 기본 저장소의 이름과 상태를 말한다 */
  }
  function takeRow(row,fresh){
    var sel=row.classList.contains('rp-sel');
    row.innerHTML=fresh.innerHTML;row.className=fresh.className;
    row.classList.toggle('rp-sel',sel);
  }
  function foldsOf(k){
    return [].map.call(k.querySelectorAll('details'),function(d){
      var s=d.querySelector('summary'),f=d.closest('.rs-fix'),t=f&&f.querySelector('h3');
      return {el:d,name:foldName(s&&s.textContent,t&&t.textContent)};
    });
  }
  function takeView(k,row){
    var src=row.querySelector('.rs-k'),box=k.closest('.rp-panel,.sheet'),t=row.querySelector('.rp-t');if(!src)return;
    var top=box.scrollTop,opened=foldsOf(k).filter(function(f){return f.el.open;}).map(function(f){return f.name;});
    var at=document.activeElement,inside=k.contains(at)&&at.closest('summary'),was=inside?foldsOf(k).filter(function(f){return f.el.contains(at);}):[];
    k.innerHTML=src.innerHTML;k.className=src.className;
    foldsOf(k).forEach(function(f){
      if(opened.indexOf(f.name)>=0)f.el.open=true;
      if(was.length&&was[0].name===f.name)f.el.querySelector('summary').focus({preventScroll:true});
    });
    var h=box.querySelector('.rp-ptitle .rp-t,.sd-t');if(h&&t)h.innerHTML=t.innerHTML;   /* 선언의 이름이 바뀌었을 수 있다 */
    box.scrollTop=top;
  }

  function send(form){
    var ctl=window.AbortController?new AbortController():null,t=ctl&&setTimeout(function(){ctl.abort();},WAIT_MS);
    return fetch(form.getAttribute('action'),{method:'POST',body:new URLSearchParams(new FormData(form)),credentials:'same-origin',
      cache:'no-store',headers:{Accept:'application/json'},signal:ctl?ctl.signal:undefined})
      .then(function(r){return r.json();}).then(null,function(){return null;})
      .then(function(d){clearTimeout(t);return d;});
  }
  /* 저장소 하나를 점검한다 — 이미 도는 중이면 null */
  function check(key){
    var row=rowOf(key),form=row&&row.querySelector('form[data-repo-check]');
    if(!form||on[key])return Promise.resolve(null);
    var held=document.activeElement,mine=!!(held&&held.closest&&held.closest('form[data-repo-check]'));
    on[key]=1;mark(key,true,false);paintHead();
    return send(form).then(function(d){
      var res=outcome(d,key),name=nameOf(row),fresh=null,next=null;
      delete on[key];
      if(res.ok){
        var t=document.createElement('template');t.innerHTML=d.list;fresh=t.content;next=find(fresh,'repo-'+key);
      }
      if(next){
        takeRow(row,next);views(document,key).forEach(function(k){takeView(k,row);});
        takeHead(d,fresh);
      }else mark(key,false,!res.ok);
      paintHead();
      /* 잠근 단추가 잃은 포커스를 돌려준다 — 그새 사람이 옮겼으면 두고, 그 저장소의 판이 닫혔으면 줄 데가 없다 */
      var a=document.activeElement,v=views(document,key)[0];
      if(mine&&v&&(!a||a===document.body)){var b=v.querySelector('form[data-repo-check] button');if(b)b.focus({preventScroll:true});}
      return {name:nameOf(row)||name,ok:res.ok,net:res.net,say:res.say};
    });
  }
  function checkAll(btn){
    if(all)return;
    all=true;
    var jobs=[].map.call(document.querySelectorAll('[data-repos] .rp-row form[data-repo-check]'),function(f){
      return check(f.getAttribute('data-repo-check'));
    });
    paintHead();
    Promise.all(jobs).then(function(rs){
      all=false;paintHead();
      if(document.activeElement===document.body)btn.focus({preventScroll:true});
      say(tally(rs.filter(Boolean)));
    });
  }

  document.addEventListener('submit',function(e){
    var f=e.target;
    if(e.defaultPrevented||!f.matches||!f.matches('form[data-repo-check]')||!window.fetch)return;   /* 못 받으면 폼이 그대로 간다(302) */
    e.preventDefault();
    check(f.getAttribute('data-repo-check')).then(function(r){if(r)say(r.say);});
  });
  document.addEventListener('click',function(e){
    var t=e.target,b=t&&t.closest&&t.closest('[data-repo-check-all]');
    if(b){checkAll(b);return;}
    b=t&&t.closest&&t.closest('.rs-k [data-copy]');if(!b)return;
    var p;
    try{p=navigator.clipboard.writeText(b.getAttribute('data-copy'));}catch(x){p=Promise.reject(x);}
    p.then(function(){say('명령을 복사했다');},function(){say('복사하지 못했다. 명령을 끌어 골라 복사한다');});
  });

  function fromHash(){
    var key=hashKey(location.hash),row=key&&rowOf(key);
    if(!row||!window.esqRowPanel)return;
    try{history.replaceState(history.state,'',location.pathname+location.search);}catch(x){}
    esqRowPanel.show(row);
  }
  window.addEventListener('hashchange',fromHash);
  /* 시트 껍데기(web/sheet.js)가 이 스크립트 뒤에 실린다 */
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',fromHash);else fromHash();
})();
