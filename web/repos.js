/* 저장소 화면(`/repos`, 이슈 #20028) — `repos_page.render_page` 가 밀기 엔진·행 판 스크립트 뒤에 인라인으로 싣는다.
   판과 시트는 행 안 내용(`.rs-k`)의 복제라 단추와 폼을 문서에서 받는다.
   - 「명령 복사」(`[data-copy]`)는 클립보드에 담기만 한다 — 실행하지 않는다.
   - 「점검 다시」(`form[data-repo-check]`)와 「모두 점검」(`[data-repo-check-all]`, 폰은 당기기도 — web/sheet.js `data-ptr-press`)은 저장소마다
     요청 하나다. 기다리는 동안 `rs-busy` 가 「점검 중 · 앞 점검 …」을 켜고 앞 결과를 남긴다(결정 43). 답의 `list` 에서 그 저장소의 행만
     바꾼다. 못 쟀으면(`ok` 거짓·끊김) 앞 결과를 두고 `rs-undone` 이 그 행에서 「점검하지 못했다」를 켠다(8.10절).
   - 판과 시트: 답이 왔을 때 **그 저장소를 보이며 열려 있는** 것만 새 내용으로 바꾼다(`views`). 여는 일은 하지 않으므로 그새 닫았거나 다른
     행을 열었으면 손대지 않는다. 행 요소를 갈지 않고 속만 바꿔, 행 판의 고른 표식과 포커스가 그대로다. 펼친 접이와 스크롤 자리도 잇는다.
   - `#repo-<키>` 나 `#unpicked`(저장소를 안 정한 이슈)로 열면 그 판을 열고 조각을 주소에서 지운다 — 남겨 두면 닫은 판이 뒤로가기 때마다
     다시 열린다. 모르는 키면 아무 일도 없다.
   - 걸음(`repos_steps` — 폴더 찾기, 확인, 끄기, 프로젝트 기본): `form[data-repo-go]` 를 보내 답의 `step` 을 같은 판·시트에 세운다. 앞 걸음은 노드째 쥐고
     있어 뒤로(`[data-repo-back]`)가 적은 글과 스크롤을 그대로 되돌린다. 답은 **보낸 때 보이던 것이 그대로일 때만** 받는다(`shown`) — 그새 닫거나
     다른 행을 열었으면 손대지 않는다. 쓰기는 이미 일어난 일이라 그때도 목록과 알림은 새로 하고 판만 안 연다.
     걸음이 딸린 행은 `data-repo-row`, 쓰기를 마친 답이 말하는 행은 `row` 이고 둘 다 행의 `data-key` 다.
   - 고르는 걸음(`form[data-repo-now]`, 프로젝트 기본)은 행을 누르면 바로 보낸다. 화살표 키로 옮길 때는 보내지 않고 단추를 세운다(`rk-keyed`) —
     `web/repopick.js` 와 같은 규칙이다.
   - 확인 칸은 사람 없이 도는 일의 끝(`[data-repo-end]`)이 바닥 칸 위로 보일 때까지 잠근다(결정 15).
   - 스스로 새로 묻는 걸음(`form[data-repo-live]`, 저장소 놓기와 집 옮기기): 그 걸음이 보이는 동안만 적힌 때마다 보내 답의 걸음으로 간다. 고른 라디오, 포커스,
     스크롤은 그대로 둔다. 놓는 PC 가 있는 목록도 같은 폼으로 행을 새로 한다.
   DOM 없는 판정은 `window.esqRepos` 로 내놓는다(tests/test_repos_js.py). */
(function(){
  var OPEN='.rp-panel:not([hidden]) .rs-k,.sheet.on .rs-k',WAIT_MS=60000,SAY_MS=4000,FAIL='점검하지 못했다';
  var HOST='.rp-panel:not([hidden]),.sheet.on',STEP='[data-repo-step]';
  var CUT='연결이 끊겼다. 다시 누른다',LOST='연결이 끊겨 됐는지 모른다. 화면을 새로 열어 확인한다',FAILED='하지 못했다. 다시 누른다';

  /* ── 판정 ── */
  function hashRow(h){
    h=String(h||'').replace(/^#/,'');
    try{h=decodeURIComponent(h);}catch(x){}
    return /^(unpicked|repo-[A-Za-z0-9-]+)$/.test(h)?h:'';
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
  /* 걸음의 답 d 를 어떻게 하나 — write 는 쓰는 길인가, mine 은 보낸 때 보이던 것이 그대로인가.
     `done` 다 됐다(목록을 새로) · `step` 그 걸음을 세운다 · `tell` 그 걸음에서 까닭을 말한다 · `say` 떠난 뒤라 알림으로 말한다 · 빈 글 버린다 */
  function verdict(d,write,mine){
    if(d&&d.ok&&d.list)return {act:'done',why:''};
    if(d&&d.ok&&d.step&&!mine)return {act:'',why:''};     /* 시작한 것을 두고 떠났다 — 안 된 것이 아니다 */
    var why=(d&&d.error)||(d?FAILED:write?LOST:CUT);
    if(mine)return d&&d.step?{act:'step',why:''}:{act:'tell',why:why};
    return write?{act:'say',why:why}:{act:'',why:''};
  }
  function writes(action){return /\/repos\/(add|bind|enable|disable|default|lay|lay-stop|move)$/.test(String(action||''));}
  /* 목록 끝이 바닥 칸 위로 보이나 */
  function ended(end,foot){return end<=foot+8;}
  window.esqRepos={hashRow:hashRow,views:views,foldName:foldName,outcome:outcome,tally:tally,verdict:verdict,writes:writes,ended:ended};

  /* ── 화면 ── */
  var on={},all=false,headAt=0,asideText=null;
  function say(text,ms){if(text&&window.esqSwipe&&esqSwipe.toast)esqSwipe.toast(text,null,0,null,ms);}
  function find(root,key){
    return [].filter.call(root.querySelectorAll('.rp-row[data-key]'),function(r){return r.getAttribute('data-key')===key;})[0]||null;
  }
  function rowOf(key){return find(document,'repo-'+key);}
  function homeOf(step){return find(document,step.getAttribute('data-repo-row'));}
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
    var o=find(document,'unpicked'),u=find(fresh,'unpicked');if(!o||!u)return;       /* 「안 정함」 수와 프로젝트 기본을 말한다 */
    takeRow(o,u);
    [].forEach.call(document.querySelectorAll(OPEN),function(k){if(k.hasAttribute('data-repo-unpicked'))takeView(k,o);});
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

  /* ── 걸음 ── */
  var req=null;
  /* 지금 판이나 시트에 보이는 것 — 걸음이나 저장소 내용(`.rs-k`), 다른 것이 열렸으면 그 껍데기, 닫혔으면 null */
  function shown(){var h=document.querySelector(HOST);return h?h.querySelector('.rs-k')||h:null;}
  function title(node){return node.querySelector('h2');}
  function button(form){return form.querySelector('button[type=submit]');}
  function hold(form,busy){
    var box=form.closest('.rs-k')||form;
    form.classList.toggle('rs-send',busy);form.setAttribute('aria-busy',busy?'true':'false');
    [].forEach.call(box===form?[button(form)]:box.querySelectorAll('form[data-repo-go] button[type=submit]'),function(b){
      if(b.hasAttribute('data-repo-back'))return;
      if(busy&&!b.disabled){b.disabled=true;b._held=1;}else if(!busy&&b._held){b.disabled=false;b._held=0;}
    });
  }
  function slot(form){
    var near=form.closest('.rs-fix,.rs-end'),box=near||form.closest('.rs-k');
    return form.querySelector('[data-repo-say]')||(box&&box.querySelector('[data-repo-say]'));
  }
  function tell(form,why){
    var s=slot(form);
    if(!s){say(why);return;}
    s.textContent=why;s.scrollIntoView({block:'nearest'});
    var b=button(form);if(b&&!b.disabled)b.focus({preventScroll:true});
  }
  /* 확인 칸과 단추 — 칸을 켜야 단추가 열리고, 칸은 목록 끝이 보여야 열린다 */
  function guard(node){
    var foot=node.querySelector('.rs-foot'),box=foot&&foot.querySelector('.rs-agree input');if(!box)return;
    var lab=box.closest('.rs-agree'),btn=foot.querySelector('button[type=submit]'),end=node.querySelector('[data-repo-end]');
    var host=node.closest('.rp-panel,.sheet'),seen=!end||box.checked,ro=null;
    function sync(){btn.disabled=!box.checked;}
    function look(){
      if(seen||!node.isConnected)return;
      if(!ended(end.getBoundingClientRect().top,foot.getBoundingClientRect().top))return;
      seen=true;box.disabled=false;lab.classList.remove('rs-no');
      host.removeEventListener('scroll',look);if(ro)ro.disconnect();
    }
    box.addEventListener('change',sync);sync();
    if(seen)return;
    box.disabled=true;lab.classList.add('rs-no');
    host.addEventListener('scroll',look,{passive:true});
    if(window.ResizeObserver){ro=new ResizeObserver(look);ro.observe(host);ro.observe(node);}   /* 시트 높이는 움직여 커진다 */
    look();
  }
  /* 걸음을 세운다 — 걸음이 서 있으면 그 자리, 아니면 시트(폰)나 오른쪽 판. 돌아갈 데를 노드에 적어 둔다 */
  function put(node){
    var was=shown(),step=was&&was.matches(STEP)?was:null,host;
    if(step){
      var same=step.getAttribute('data-repo-step')===node.getAttribute('data-repo-step');
      step._top=step.closest('.rp-panel,.sheet').scrollTop;
      node._from=same?step._from:step;
      step.replaceWith(node);
    }else if(window.esqSheet&&window.esqSwipe&&esqSwipe.phone()){
      esqSheet.open('<i data-repo-here></i>',{full:true,label:title(node).textContent});
      document.querySelector('.sheet [data-repo-here]').replaceWith(node);
    }else{
      if(!node.getAttribute('data-repo-row')||!was)esqRowPanel.note('');          /* 더하기는 행이 없는 판이다 */
      var box=document.querySelector('.rp-panel .rp-pinfo');box.innerHTML='';box.appendChild(node);
    }
    host=node.closest('.rp-panel,.sheet');host.scrollTop=0;
    guard(node);picks(node);arm(node);
    var found=node.querySelector('[data-repo-one]');          /* 경로로 찾은 결과는 목록 아래라 화면 밖일 수 있다 */
    (node.querySelector('[aria-invalid=true]')||found||title(node)).focus({preventScroll:true});
    if(found)found.scrollIntoView({block:'center'});
  }
  /* 새 집을 고르는 걸음 — 고른 PC 의 「달라지는 것」만 보이고 단추가 그 이름을 부른다 */
  function picks(node){
    var f=node.querySelector('form[data-rh-picks]');if(!f)return;
    var on=f.querySelector('input[name=to]:checked'),go=f.querySelector('[data-rh-go]'),b=button(f);
    [].forEach.call(f.querySelectorAll('[data-rh-for]'),function(d){d.hidden=!on||d.getAttribute('data-rh-for')!==on.value;});
    if(go&&on)go.textContent=on.getAttribute('data-rh-label');
    if(!b.hasAttribute('data-rh-shut'))b.setAttribute('data-rh-shut',b.disabled?'1':'');
    b.disabled=!on||b.getAttribute('data-rh-shut')==='1';
  }
  /* 스스로 새로 묻는 걸음 — 떠났으면 그치고, 안 보이거나 보내는 중이면 다음 때로 미룬다 */
  var live=0,listed=0;
  function wait(node){return +node.getAttribute('data-repo-live')||2000;}
  function arm(node){
    clearTimeout(live);
    var f=node.querySelector('form[data-repo-live]');if(!f)return;
    live=setTimeout(function(){
      if(shown()!==node)return;
      if(document.hidden||req){arm(node);return;}
      send(f).then(function(d){
        if(d&&d.row_html)freshRow(d);
        if(shown()!==node)return;
        if(d&&d.error&&!d.step){say(d.error);return;}     /* 거절이다 — 다시 물어도 같다 */
        if(req||!d||!d.step||d.step===node._step){arm(node);return;}     /* 같은 답이면 안 간다 — 골라 둔 글자가 풀린다 */
        renew(node,stepNode(d.step));
      });
    },wait(f));
  }
  function stepNode(html){
    var t=document.createElement('template');t.innerHTML=html;
    var n=document.importNode(t.content.firstChild,true);n._step=html;return n;
  }
  function spot(node,el){return [].indexOf.call(node.querySelectorAll('a,button,input,summary,h2'),el);}
  function trait(el){return el.tagName+'|'+(el.name||'')+'|'+(el.value||'')+'|'+(el.type==='radio'?'':el.textContent);}
  function renew(node,next){
    var box=node.closest('.rp-panel,.sheet'),top=box.scrollTop,at=document.activeElement,on=node.querySelector('input[name=to]:checked');
    var held=node.contains(at)?trait(at):'',i=held?spot(node,at):-1;
    var folds=[].map.call(node.querySelectorAll('details'),function(d){return d.open;});
    next._from=node._from;node.replaceWith(next);
    [].forEach.call(next.querySelectorAll('details'),function(d,n){if(folds[n])d.open=true;});
    if(on)[].forEach.call(next.querySelectorAll('input[name=to]'),function(r){if(r.value===on.value&&!r.disabled)r.checked=true;});
    guard(next);picks(next);box.scrollTop=top;
    if(held){
      var all=[].slice.call(next.querySelectorAll('a,button,input,summary,h2')),same=all.filter(function(e){return trait(e)===held&&!e.disabled;})[0];
      (same||(all[i]&&!all[i].disabled&&all[i])||title(next)).focus({preventScroll:true});
    }
    arm(next);
  }
  /* 그 저장소의 행만 — 글이 그대로면 손대지 않는다 */
  function freshRow(d){
    var row=find(document,d.row),t=document.createElement('template');if(!row)return;
    t.innerHTML=d.row_html;var n=t.content.querySelector('.rp-row');
    if(n&&!on[d.row.slice(5)]&&n.innerHTML!==row.innerHTML)takeRow(row,n);
    /* 쪽을 그린 뒤에 도는 것이 생겼다 — 목록도 때마다 묻게 한다 */
    var list=document.querySelector('[data-repos]');
    if(d.live&&list&&!list.querySelector('form[data-repo-live]'))list.insertAdjacentHTML('beforeend',d.live);
    armList();
  }
  function armList(){
    clearTimeout(listed);
    var f=document.querySelector('[data-repos] form[data-repo-live]');if(!f)return;
    listed=setTimeout(function(){
      if(document.hidden||req){armList();return;}
      send(f).then(function(d){
        if(!d||!d.fresh){armList();return;}
        var t=document.createElement('template');t.innerHTML=d.fresh;
        [].forEach.call(t.content.querySelectorAll('.rp-row[data-key]'),function(n){
          var name=n.getAttribute('data-key'),row=find(document,name);
          if(row&&!on[name.slice(5)]&&row.innerHTML!==n.innerHTML){takeRow(row,n);views(document,name.slice(5)).forEach(function(k){takeView(k,row);});}
        });
        if(t.content.querySelector('form[data-repo-live]'))armList();else f.remove();
      });
    },wait(f));
  }
  /* 앞 걸음, 없으면 그 걸음이 딸린 행의 판. 둘 다 없으면 false — 단추가 제 주소로 간다 */
  function back(node){
    var from=node._from,row=homeOf(node);
    if(from){
      node.replaceWith(from);
      if(row&&shownKey(from)&&!on[shownKey(from)])takeView(from,row);     /* 떠나 있던 사이 행이 바뀌었을 수 있다 */
      from.closest('.rp-panel,.sheet').scrollTop=from._top||0;
      title(from).focus({preventScroll:true});arm(from);
      return true;
    }
    return !!row&&esqRowPanel.show(row);
  }
  function shut(row){
    var s=shown(),at=row||document.querySelector('[data-repo-add]');
    if(s&&s.closest('.sheet'))esqSheet.close();else esqRowPanel.close();
    if(!at)return;
    if(row&&!row.hasAttribute('tabindex'))row.setAttribute('tabindex','-1');
    at.focus({preventScroll:true});
  }
  /* 쓰기를 마친 답의 본문 — 있던 행은 속만, 새 행은 제 차례에. 점검 중인 행은 그 답이 바꾼다 */
  function takeList(d){
    var t=document.createElement('template'),list=one(document,'.rs-list'),last=null;t.innerHTML=d.list;
    if(!list){document.querySelector('.rs-wrap').innerHTML=d.list;headAt=d.at;asideText=null;return;}      /* 첫 저장소다 */
    [].forEach.call(t.content.querySelectorAll('[data-repos] .rp-row[data-key]'),function(n){
      var name=n.getAttribute('data-key'),key=name.slice(5),row=find(list,name);
      if(!row){row=document.importNode(n,true);list.insertBefore(row,last?last.nextSibling:list.firstChild);}
      else if(!on[key]&&(d.at>=headAt||name===d.row)){takeRow(row,n);views(document,key).forEach(function(k){takeView(k,row);});}
      last=row;
    });
    takeHead(d,t.content);paintHead();
  }
  function done(d,mine){
    takeList(d);
    var row=find(document,d.row);
    if(mine&&!(d.open&&row&&esqRowPanel.show(row)))shut(row);
    say(d.toast,SAY_MS);
  }
  /* 안 된 고르기는 앞 값으로 — 고른 채 두면 같은 행을 다시 눌러도 `change` 가 안 난다 */
  function unpick(form){if(form.matches('form[data-repo-now]')){form.reset();form.classList.remove('rk-keyed');}}
  function go(form){
    var at=shown(),write=writes(form.getAttribute('action')),me={at:at},s=slot(form);
    if(req&&req.at===at)return;                    /* 같은 자리에서 보낸 것이 아직 안 왔다 */
    req=me;
    var p=send(form);                              /* 잠그기 전에 칸을 읽는다 */
    if(s)s.textContent='';
    hold(form,true);
    p.then(function(d){
      var mine=req===me&&shown()===at,v=verdict(d,write,mine);
      if(req===me)req=null;
      hold(form,false);
      if(d&&d.row_html)freshRow(d);
      if(v.act==='done')done(d,mine);
      else if(v.act==='step')put(stepNode(d.step));
      else if(v.act==='tell'){unpick(form);tell(form,v.why);}
      else if(v.act==='say')say(v.why);
    });
  }

  var keyed=false;
  document.addEventListener('keydown',function(e){keyed=/^Arrow/.test(e.key||'');},true);
  document.addEventListener('pointerdown',function(){keyed=false;},true);
  document.addEventListener('change',function(e){
    var p=e.target&&e.target.closest&&e.target.closest('form[data-rh-picks]');
    if(p){picks(p.closest('.rs-k'));return;}
    var t=e.target,f=t&&t.type==='radio'&&t.closest('form[data-repo-now]');
    if(!f||!window.fetch||!window.esqRowPanel)return;
    if(keyed)f.classList.add('rk-keyed');else go(f);
  });
  document.addEventListener('submit',function(e){
    var f=e.target;
    if(!e.defaultPrevented&&f.matches&&f.matches('form[data-repo-go]')&&window.fetch&&window.esqRowPanel){e.preventDefault();go(f);return;}
    if(e.defaultPrevented||!f.matches||!f.matches('form[data-repo-check]')||!window.fetch)return;   /* 못 받으면 폼이 그대로 간다(302) */
    e.preventDefault();
    check(f.getAttribute('data-repo-check')).then(function(r){if(r)say(r.say);});
  });
  document.addEventListener('click',function(e){
    var t=e.target,b=t&&t.closest&&t.closest('[data-repo-check-all]');
    if(b){checkAll(b);return;}
    b=t&&t.closest&&t.closest('[data-repo-back]');
    if(b){if(back(b.closest(STEP)))e.preventDefault();return;}
    b=t&&t.closest&&t.closest('.rp-panel '+STEP+' .sclose');          /* 시트의 닫기는 시트(web/sheet.js)가 받는다 */
    if(b){e.preventDefault();shut(homeOf(b.closest(STEP)));return;}
    b=t&&t.closest&&t.closest('.rs-k [data-copy]');if(!b)return;
    var p;
    try{p=navigator.clipboard.writeText(b.getAttribute('data-copy'));}catch(x){p=Promise.reject(x);}
    p.then(function(){say('명령을 복사했다');},function(){say('복사하지 못했다. 명령을 끌어 골라 복사한다');});
  });

  /* 행이 없는 판(더하기)의 Esc — 행이 있는 판은 web/rowpanel.js 가 받는다. 글을 치는 칸과 겹창에서는 쉰다 */
  document.addEventListener('keydown',function(e){
    var s=e.key==='Escape'&&!e.defaultPrevented&&!e.isComposing?shown():null,t=e.target;
    if(!s||!s.matches('.rp-panel '+STEP)||esqRowPanel.isOpen()||(t.matches&&t.matches('input[type=text]')))return;
    if(document.documentElement.classList.contains('sw-open')||document.querySelector('dialog[open]'))return;
    e.preventDefault();shut(null);
  });

  function fromHash(){
    var name=hashRow(location.hash),row=name&&find(document,name);
    if(!row||!window.esqRowPanel)return;
    try{history.replaceState(history.state,'',location.pathname+location.search);}catch(x){}
    esqRowPanel.show(row);
  }
  window.addEventListener('hashchange',fromHash);
  /* 시트 껍데기(web/sheet.js)가 이 스크립트 뒤에 실린다 */
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){fromHash();armList();});else{fromHash();armList();}
})();
