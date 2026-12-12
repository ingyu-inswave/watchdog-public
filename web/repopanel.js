/* 「안 정함」 정리 칸의 고르는 판(이슈 #20179 판 5 작업 3, r1 판단 18~21·33) — 정리 칸 행(`data-repo-iid`·`data-repo-pick`, 이슈 목록 세 보기가 같다)을
   누르면 `repo_panel.render_fragment` 가 지은 판 조각(`GET <이슈>/repopanel`)을 받아 연다. 데스크톱은 그 행 아래 판, 폰은 `esqSheet` 아래 시트.
   - 행 누름·Enter 는 이슈로 들어가지 않고 판을 연다(수정 키·가운데 단추는 링크대로). 판 안 「이슈 열기」(`o`)가 그 이슈로 간다.
   - 라디오를 누르거나(화살표로 옮긴 것은 고른 게 아니다 — `keyed`) 숫자 키 `1`~`9`·짚인 줄의 Enter 를 치면 `POST <이슈>/repo`(저장은 web/repopick.js 의
     `wdParts.post`·`outcome` 길 그대로, `where` 는 판 종류 `sort`·`mis`)로 정한다. 고른 줄을 `DWELL`(200ms) 보인 뒤 행이 목록에서 빠지고 「고르면 다음
     이슈로」(사람 설정 `repo.pick_advance` — 판 뿌리 `data-rp-adv`, 끄개가 같은 값을 `/settings/save` 로 바꾼다)가 켜져 있으면 다음 이슈가 같은 판에
     들어온다. 둘째 누름은 `esqFeel.K.again`(600ms) 안에는 받지 않는다. 꼬리표가 있는 이슈(`mis`)의 지금 저장소 줄을 다시 고르면 「맞다」다.
   - 거절(409 — 머지 요청이 줄에 선 이슈·팀 이슈의 팀 밖 줄)은 그 줄을 잠근 까닭으로 판 안에 보이고 넘어가지 않는다.
   - 판 밖: 10초 되돌리기 알림(`esqSwipe.toast`)과 `Ctrl z`(그 알림이 떠 있는 동안만 — 다른 화면의 `z` 집중 보기와 겹치지 않는다). 판 안 「방금 정한
     것」(최근 셋, 팀 저장소면 「(팀)」)에 줄마다 되돌리기가 판이 열려 있는 동안 선다.
   - 정리 칸 행에서 `1`~`9` 는 판 없이 바로 정한다(받아 둔 조각의 그 번호 줄). 판 안 Tab 은 안에서만 돈다(데스크톱).
   - 고르기·되돌리기는 보내기 전에 내 쓰기 표(`wdFresh.mine`)를 받고, 쓰기가 끝나면 목록 쪽을 한 번 받아 그 변경 번호로 돌려준다(`wdFresh.adopt`) — 제 쓰기가
     「새 변경」 띠로 돌아오지 않는다(이슈 #20179 판 6 작업 4, web/repopick.js 와 같은 꼴). 못 보냈거나 바뀐 것이 없으면 표만 푼다.
   키는 창 캡처에서 먼저 받아 키 층(web/keys.js)이 같은 키를 결정 답으로 읽지 않게 한다. */
(function(){
  if(window._rp||!window.fetch||!window.URLSearchParams)return;window._rp=1;
  var DWELL=200,ROW='[data-repo-pick][data-repo-iid]',PHONE='(max-width:1179px) and (pointer:coarse)';
  var FAIL='저장소를 바꾸지 못했다. 다시 고른다',NOUNDO='되돌리지 못했다',NOPANEL='고르는 판을 받지 못했다',NOSET='설정을 바꾸지 못했다',WAIT_MS=30000;
  var cur=null;                 /* 열린 판 {row, box, sheet, kind} */
  var recent=[];                /* 방금 정한 것 — 최근 셋 {iid, name, team, undo, action, token} */
  var gone={};                  /* 빠진 행 {이슈 번호: 요소} — 되돌리면 되살린다 */
  var lastAt=0,busy=false,keyed=false,undoEl=null,undoTo=0,adv=true,seq=0;

  function K(){return (window.esqFeel&&window.esqFeel.K)||{undo:10000,again:600};}
  function P(){return window.wdParts||{};}
  function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function phone(){return !!(window.esqSheet&&window.matchMedia&&window.matchMedia(PHONE).matches);}
  function hold(ms){if(window.wdFresh&&window.wdFresh.hold)window.wdFresh.hold(ms);}
  /* 내 쓰기 표(이슈 #20179 판 6 작업 4, web/repopick.js 와 같은 꼴) — 보내기 전에 받고, 쓰기가 끝나면 목록 쪽을 한 번 받아 그 변경 번호로 돌려준다.
     행은 이 판이 직접 빼므로(목록을 다시 그리지 않는다) 받은 쪽은 번호만 읽고 버린다. 못 보냈으면 표만 푼다 */
  function mine(){return window.wdFresh&&window.wdFresh.mine?window.wdFresh.mine():null;}
  function adopt(t,doc){if(t&&window.wdFresh&&window.wdFresh.adopt)window.wdFresh.adopt(t,doc);}
  function settle(t,ok){
    if(!t)return;
    if(!ok){adopt(t,null);return;}
    fetch(location.pathname+location.search,{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok)throw new Error(r.status);return r.text();
    }).then(function(h){adopt(t,new DOMParser().parseFromString(h,'text/html'));},function(){adopt(t,null);});
  }
  function ch(e){var k=window._kb0;return k&&k.ch?k.ch(e):String(e.key||'').toLowerCase();}
  function toast(text,undo,ms){
    var s=window.esqSwipe;
    if(!text||!s||!s.toast)return null;
    s.toast(text,undo||null,0,null,ms||K().undo);
    var all=document.querySelectorAll('.nx-toast');
    return all.length?all[all.length-1]:null;
  }

  /* ── 행 ── */
  function linkOf(row){
    return row.matches('a[href]')?row:(row.querySelector('a[data-nav-main][href]')||row.querySelector('.row-name a[href]')||row.querySelector('a[href]'));
  }
  function live(row){return !row.hidden&&!row.hasAttribute('data-rp-gone')&&!row.closest('[hidden]');}
  function rowsOf(kind){
    return [].filter.call(document.querySelectorAll('[data-repo-pick="'+kind+'"][data-repo-iid]'),live);
  }
  /* from 다음의 행(끝이면 처음으로 돌아 남은 첫 행) — 없으면 null. from 은 이미 빠졌어도 된다 */
  function nextOf(kind,from){
    var all=[].slice.call(document.querySelectorAll('[data-repo-pick="'+kind+'"][data-repo-iid]')),at=all.indexOf(from),i;
    for(i=at+1;i<all.length;i++)if(live(all[i]))return all[i];
    for(i=0;i<Math.max(at,0);i++)if(live(all[i]))return all[i];
    return null;
  }
  function focusRow(r){
    if(!r)return;
    var k=window._kb0,rs=k&&k.rows?k.rows():null,i;
    if(rs)for(i=0;i<rs.length;i++)if(rs[i].row===r){k.focusRow(rs,i);return;}
    if(r.focus){if(!r.hasAttribute('tabindex')&&!r.matches('a,button'))r.setAttribute('tabindex','-1');r.focus({preventScroll:true});}
  }
  /* 머리 글 「안 정함 n건」의 수를 한 건 줄이거나 늘린다 — 30초 조각이 서버 수로 다시 맞춘다 */
  function bump(by){
    var b=document.querySelector('[data-repo-sort] b');
    if(!b)return;
    b.textContent=b.textContent.replace(/[\d,]+/,function(m){
      var n=Math.max(0,parseInt(m.replace(/,/g,''),10)+by);return n>=1000?n.toLocaleString('en-US'):String(n);
    });
  }
  function drop(row,iid){
    row.hidden=true;row.style.display='none';row.setAttribute('data-rp-gone','');gone[iid]=row;
    if(row.getAttribute('data-repo-pick')==='sort')bump(-1);
  }
  function revive(iid){
    var row=gone[iid];delete gone[iid];
    if(row&&row.isConnected){
      row.hidden=false;row.style.display='';row.removeAttribute('data-rp-gone');
      if(row.getAttribute('data-repo-pick')==='sort')bump(1);
      return;
    }
    var F=window.wdFresh;                   /* 그새 목록이 새로 그려져 그 행이 없다 — 서버가 그린 것으로 다시 받는다 */
    if(F&&typeof F.refresh==='function')F.refresh('repo-undo',true);else location.reload();
  }

  /* ── 판 조각 ── */
  /* 주소는 행 링크가 아니라 행의 이슈 번호로 짓는다 — 세션이 있는 이슈 행은 링크가 대화(`/issues/N/talk`)라 링크 뒤에 잇으면 404 다 */
  function panelUrl(row){
    var iid=parseInt(row.getAttribute('data-repo-iid'),10);
    return iid>0?(window.WD_BASE||'')+'/issues/'+iid+'/repopanel':'';
  }
  function get(row){
    var url=panelUrl(row);
    if(!url)return Promise.reject(new Error('주소 없음'));
    return fetch(url,{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok)throw new Error(r.status);return r.text();
    });
  }
  function parse(html){var d=document.createElement('div');d.innerHTML=html;return d.querySelector('[data-rp]');}
  function rootOf(box){return box&&box.querySelector?box.querySelector('[data-rp]'):null;}
  function say(root,text){
    var s=root&&root.querySelector('.rp-say');
    if(!s)return;
    s.textContent=text||'';s.hidden=!text;
  }
  function radios(root){return [].slice.call(root.querySelectorAll('input[type=radio]'));}
  function nameOf(radio){var n=radio.closest('label'),b=n&&n.querySelector('.rk-nm b');return b?b.textContent:radio.value;}
  function lockText(radio){var n=radio.closest('label'),t=n&&n.querySelector('.rk-tail');return t?t.textContent:'';}
  function remain(){return cur?rowsOf(cur.kind).length:0;}
  function paintRecent(root){
    var box=root.querySelector('.rp-recent');
    if(!box)return;
    box.hidden=!recent.length;
    box.innerHTML=recent.map(function(x,i){
      return '<div class="rp-rc"><span class="msr rp-ok" aria-hidden="true">check</span><span class="rp-rcn">#'+x.iid+' — '+esc(x.name)
        +(x.team?' (팀)':'')+'</span><button type="button" class="rk-btn" data-rp-undo="'+i+'">되돌리기</button></div>';
    }).join('');
  }
  /* 판에 조각이 들어왔다 — 사람 설정을 받고, 짚인 줄(고르지 않는다)에 포커스를 두고, 남은 수와 방금 정한 것을 그린다 */
  function ready(root,focus){
    adv=root.getAttribute('data-rp-adv')!=='0';
    var c=root.querySelector('[data-rp-box]');if(c)c.checked=adv;
    var left=root.querySelector('[data-rp-left]');if(left)left.textContent='남은 '+remain()+'건';
    paintRecent(root);
    if(!focus)return;
    var sug=root.getAttribute('data-rp-sug'),rs=radios(root).filter(function(r){return !r.disabled;});
    var at=rs.filter(function(r){return sug&&r.value===sug;})[0]||rs.filter(function(r){return r.checked;})[0]||rs[0];
    if(at&&at.focus)at.focus({preventScroll:true});
  }
  function slot(box){return box.querySelector('[data-rp-slot]')||box;}

  /* ── 열고 닫기 ── */
  function shut(){
    var c=cur;if(!c)return;
    cur=null;
    if(c.sheet){if(window.esqSheet&&window.esqSheet.isOpen())window.esqSheet.close('act');}
    else if(c.box.remove)c.box.remove();
  }
  function close(back){
    var c=cur;if(!c)return;
    shut();
    if(back!==false)focusRow(live(c.row)?c.row:nextOf(c.kind,c.row));
  }
  function show(row,html,fresh){
    var root=parse(html),kind=root&&root.getAttribute('data-rp-kind');
    if(!root)return false;
    if(fresh){
      var sheet=phone(),box;
      shut();
      if(sheet){
        window.esqSheet.open('<div class="shead"><b tabindex="-1">저장소 정하기</b><button type="button" class="sclose" aria-label="닫기">'
          +'<span class="msr" aria-hidden="true">close</span></button></div><div class="rp-sheet" data-rp-slot></div>',
          {label:'저장소 정하기',onClose:function(){if(cur&&cur.sheet)cur=null;}});
        box=document.querySelector('.sheet [data-rp-slot]');
        if(!box)return false;
      }else{
        box=document.createElement('div');box.className='rp-pop';box.setAttribute('role','dialog');box.setAttribute('aria-label','저장소 정하기');
        box.innerHTML='<div class="rp-ttl"><b>저장소 정하기</b><button type="button" class="rp-x" aria-label="닫기" data-rp-close>'
          +'<span class="msr" aria-hidden="true">close</span></button></div><div data-rp-slot></div>';
        row.after(box);
      }
      cur={row:row,box:box,sheet:sheet,kind:kind};
    }else{
      cur.row=row;cur.kind=kind;
      if(!cur.sheet)row.after(cur.box);
    }
    var s=slot(cur.box);
    s.innerHTML=html;
    cur.box.removeAttribute&&cur.box.removeAttribute('aria-busy');
    var r=rootOf(cur.box);
    ready(r,!cur.sheet);
    if(!cur.sheet&&cur.box.scrollIntoView)cur.box.scrollIntoView({block:'nearest'});
    return true;
  }
  function open(row){
    if(cur&&cur.row===row&&!cur.sheet){close();return;}      /* 같은 행을 마우스로 다시 누르면 닫는다 */
    var n=++seq;
    get(row).then(function(html){
      if(n!==seq)return;
      if(!show(row,html,true))toast(NOPANEL,null,4000);
    },function(){if(n===seq)toast(NOPANEL,null,4000);});
  }

  /* ── 고르기 ── */
  function refuse(root,radio,d,text,panel){
    lastAt=0;
    if(!panel){toast(text,null,4000);return;}                /* 판 없이 행에서 바로 정한 것 — 받아 둔 조각은 화면에 없다. 까닭은 알림으로 */
    if(d&&d.ok===false){                                   /* 서버가 거절했다 — 그 줄을 잠근 까닭으로 둔다 */
      radio.checked=radio.defaultChecked;radio.disabled=true;
      var l=radio.closest('label'),t=l&&l.querySelector('.rk-tail');
      if(l)l.classList.add('rk-no');
      if(t)t.textContent=text;
    }else radio.checked=radio.defaultChecked;
    say(root,text);
    var f=radios(root).filter(function(r){return !r.disabled;})[0];      /* 잠근 줄이 가져간 포커스를 판 안에 둔다(데스크톱) */
    if(f&&f.focus&&cur&&!cur.sheet)f.focus({preventScroll:true});
  }
  function undoOne(item){
    if(item.busy||!P().post)return;
    item.busy=true;hold(WAIT_MS);
    var t=mine();
    P().post(item.action,new URLSearchParams({token:item.token,key:item.undo,undo:'1'})).then(function(d){
      var r=P().outcome(d,NOUNDO);
      settle(t,r.ok);
      hold(0);item.busy=false;
      if(r.ok){
        recent=recent.filter(function(x){return x!==item;});
        revive(item.iid);
        var root=cur&&rootOf(cur.box);
        if(root){paintRecent(root);if(!cur.sheet)ready(root,true);}      /* 누른 단추가 사라졌다 — 포커스를 판 안에 둔다 */
      }
      toast(r.say,null,4000);
    });
  }
  function live_undo(){return !!undoEl&&undoEl.isConnected&&Date.now()<undoTo&&!!undoEl.querySelector('button');}
  function advance(from,kind){
    var to=nextOf(kind,from);
    if(!to){close(false);return;}
    var n=++seq;
    cur.box.setAttribute&&cur.box.setAttribute('aria-busy','true');
    get(to).then(function(html){
      if(n!==seq||!cur)return;
      if(!show(to,html,false))close();
    },function(){if(n===seq&&cur){toast(NOPANEL,null,4000);close();}});
  }
  /* radio 를 골랐다. root 는 그 판 조각, row 는 정리 칸 행, panel 은 판에서 고른 것인가(아니면 행에서 숫자 키로 바로) */
  function choose(radio,root,row,panel){
    if(busy||Date.now()-lastAt<K().again)return;
    if(!P().post){toast(FAIL,null,4000);return;}
    var iid=root.getAttribute('data-rp-iid'),kind=root.getAttribute('data-rp-kind'),key=radio.value,
        form=root.querySelector('form'),tok=form&&form.querySelector('input[name=token]');
    if(radio.disabled){say(root,lockText(radio));return;}
    var back=kind==='mis'&&key===root.getAttribute('data-rp-cur'),body=new URLSearchParams();
    body.set('token',tok?tok.value:'');
    if(back)body.set('confirm','1');else{body.set('key',key);body.set('where',kind);}
    lastAt=Date.now();busy=true;say(root,'');
    if(root.setAttribute)root.setAttribute('aria-busy','true');
    hold(WAIT_MS);
    var action=form.getAttribute('action'),t=mine();
    P().post(action,body).then(function(d){
      root.removeAttribute('aria-busy');
      var r=P().outcome(d,FAIL);
      settle(t,r.ok&&r.undo!==null);      /* 바뀐 것 없는 성공(이미 그 저장소)은 쓴 것이 없어 받을 번호도 없다 — 표만 푼다(repopick.js 와 같다) */
      if(!r.ok){busy=false;hold(0);refuse(root,radio,d,r.say,panel);return;}
      lastAt=Date.now();      /* 둘째 누름 막기는 답이 온 때부터 잰다 — 느린 저장 뒤 DWELL 안의 누름도 받지 않는다. busy 는 다음으로 넘어갈 때까지 둔다 */
      radio.checked=true;
      var l=radio.closest('label');if(l)l.classList.add('rp-chose');
      var item=r.undo===null?null:{iid:+iid,name:nameOf(radio),team:(root.getAttribute('data-rp-team')||'').split(',').indexOf(key)>=0,
        undo:r.undo,action:action,token:tok?tok.value:''};
      if(item){recent.unshift(item);recent.length=Math.min(recent.length,3);}
      setTimeout(function(){
        busy=false;
        drop(row,+iid);
        hold(item?K().undo:0);
        var t=toast(r.say,item?function(){undoEl=null;undoOne(item);}:null,item?K().undo:4000);
        undoEl=item?t:null;undoTo=item?Date.now()+K().undo:0;
        if(panel&&cur&&cur.row===row){if(adv)advance(row,kind);else close(false);}
        else if(!panel)focusRow(nextOf(kind,row));
      },DWELL);
    });
  }
  /* 판 없이 행에서 숫자 키로 바로 — 받아 둔 조각의 그 번호 줄을 고른다 */
  function direct(row,n){
    if(busy||Date.now()-lastAt<K().again)return;
    busy=true;
    get(row).then(function(html){
      busy=false;
      var root=parse(html),r=root&&radios(root)[n-1];
      if(!r)return;
      if(r.disabled){toast(lockText(r),null,4000);return;}
      choose(r,root,row,false);
    },function(){busy=false;toast(NOPANEL,null,4000);});
  }

  /* ── 끄개 — 같은 값을 설정으로 바꾼다 ──
     내 쓰기 표(mine/settle)를 받지 않는다 — 사람 설정은 `setting` 표에 쓰이고 화면 신선도 감시기(changes.py)는 그 표를 변경 낱말로 세지 않아
     이 쓰기로는 「새 변경」 띠가 서지 않는다(이슈 #20330 실측: tests/live/fresh/own-write.mjs 장면 deskAdv, 끄고 켜기 20초씩 서버 변경 번호가 오르지 않았다) */
  function setAdv(box,on){
    var root=box.closest('[data-rp]'),form=root&&root.querySelector('form'),tok=form&&form.querySelector('input[name=token]'),
        at=root&&root.getAttribute('data-rp-set');
    var was=adv;adv=on;
    if(!at){return;}
    fetch(at,{method:'POST',credentials:'same-origin',cache:'no-store',redirect:'manual',
      body:new URLSearchParams({token:tok?tok.value:'',repo_pick_advance:on?'1':'0'})}).then(function(r){
      if(!(r.type==='opaqueredirect'||r.ok))throw new Error(r.status);
    }).then(null,function(){adv=was;box.checked=was;toast(NOSET,null,4000);});
  }

  /* ── 듣개 ── */
  document.addEventListener('pointerdown',function(){keyed=false;},true);
  document.addEventListener('click',function(e){
    var t=e.target;
    if(!t||!t.closest)return;
    if(t.closest('[data-rp-close]')){close();return;}
    var root=t.closest('[data-rp]');
    if(root){
      if(t.matches('input[type=radio]')){if(!keyed&&cur)choose(t,root,cur.row,true);return;}
      var u=t.closest('[data-rp-undo]');
      if(u){var it=recent[+u.getAttribute('data-rp-undo')];if(it)undoOne(it);}
      return;
    }
    var row=t.closest(ROW),a=t.closest('a[href]');
    if(!row||!a||a!==linkOf(row)||e.defaultPrevented||e.button||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
    e.preventDefault();e.stopPropagation();     /* 이슈로 들어가는 대신(flow.js 행 누름도 안 탄다) 판을 연다 */
    if(cur&&cur.row===row&&!cur.sheet&&!(e.detail>0)){ready(rootOf(cur.box),true);return;}      /* 키로 연 행의 Enter — 판 안으로 */
    open(row);
  },true);
  document.addEventListener('change',function(e){
    var t=e.target;
    if(t&&t.matches&&t.matches('[data-rp-box]'))setAdv(t,!!t.checked);
  });
  /* 판 안 Tab 은 안에서만 돈다(판단 33) — 라디오 묶음은 한 자리로 센다 */
  function stops(box){
    var seen={},out=[];
    [].forEach.call(box.querySelectorAll('input[type=radio]:not([disabled]),input[type=checkbox],a[href],button'),function(el){
      if(el.type==='radio'){if(seen[el.name])return;seen[el.name]=1;}
      out.push(el);
    });
    return out;
  }
  function stopOf(box,el){
    if(el&&el.type==='radio'){
      var g=box.querySelector('input[type=radio][name="'+el.name+'"]:checked:not([disabled])');
      return g||stops(box).filter(function(x){return x.type==='radio';})[0];
    }
    return el;
  }
  function trap(e,box){
    var ss=stops(box),at=ss.indexOf(stopOf(box,document.activeElement));
    if(!ss.length)return;
    if(e.shiftKey&&at<=0){e.preventDefault();ss[ss.length-1].focus();}
    else if(!e.shiftKey&&at===ss.length-1){e.preventDefault();ss[0].focus();}
  }
  function editing(t){
    return !!(t&&t.closest&&t.closest('textarea,select,[contenteditable],input:not([type=radio]):not([type=checkbox]):not([type=button]):not([type=submit])'));
  }
  window.addEventListener('keydown',function(e){
    keyed=/^Arrow/.test(e.key||'');
    if(e.defaultPrevented||e.isComposing)return;
    if(document.body.classList.contains('hk-g'))return;      /* g 대기 중의 글자는 화면 이동 몫(#20292 R4) */
    var t=e.target,c=ch(e),mod=e.ctrlKey||e.metaKey;
    /* Ctrl z — 되돌리기 알림이 떠 있는 동안만 알림의 되돌리기를 누른다. 글 칸의 Ctrl z 는 그 칸 몫이고 z 홑 키(집중 보기)는 건드리지 않는다 */
    if(mod&&!e.altKey&&!e.shiftKey&&c==='z'){
      if(!editing(t)&&live_undo()){e.preventDefault();e.stopPropagation();undoEl.querySelector('button').click();}
      return;
    }
    if(mod||e.altKey)return;
    var root=cur&&t&&cur.box.contains&&cur.box.contains(t)?rootOf(cur.box):null;      /* 판의 닫기 단추도 판 안이다 */
    if(root){
      if(e.key==='Tab'&&!cur.sheet){trap(e,cur.box);return;}
      if(e.key==='Escape'&&!cur.sheet){e.preventDefault();e.stopPropagation();close();return;}
      if(/^[1-9]$/.test(c)){
        var r=radios(root)[+c-1];
        if(r){e.preventDefault();e.stopPropagation();choose(r,root,cur.row,true);}
        return;
      }
      if(e.key==='Enter'&&t.matches&&t.matches('input[type=radio]')){e.preventDefault();e.stopPropagation();choose(t,root,cur.row,true);return;}
      if(c==='o'){var a=root.querySelector('[data-rp-open]');if(a){e.preventDefault();e.stopPropagation();a.click();}}
      return;
    }
    /* 정리 칸 행에서 1~9 — 판 없이 바로 정한다. 어긋남 절(`mis`)은 「맞다」와 갈려 바로 정하지 않는다(판에서) */
    if(/^[1-9]$/.test(c)&&!editing(t)){
      var row=document.activeElement&&document.activeElement.closest?document.activeElement.closest(ROW):null;
      if(row&&row.getAttribute('data-repo-pick')==='sort'&&!row.closest('[data-rp]')){e.preventDefault();e.stopPropagation();direct(row,+c);}
    }
  },true);
  window.wdRepoPanel={open:open,close:close,isOpen:function(){return !!cur;}};
})();
