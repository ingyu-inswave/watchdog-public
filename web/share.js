/* 「어디에 넣을까」(이슈 #20652, `/app/share`) — 폰의 「공유」로 관제소 앱에 온 파일과 글을 고른 작성 칸의 초안에 넣고 그 자리를 연다. 앱이 아니면 안내
   몸만 남긴다. 몸 바로 뒤에서 돌아 첫 그림 전에 고른다. 글과 상태의 정본은 `specs/2026-12-23-share-image-20652-mockups/decisions.md`(맨 위 상자가
   이긴다)와 같은 자리 `src/view.js`, 앱과의 약속은 `plans/2026-12-23-share-image-20652.md` 「계약」이다.
   - 들고 있는 공유는 맨 위 창의 `wdNative.share` 다. 앱은 바뀔 때마다 `wdnative` 를 쏘고 같은 값으로 또 쏠 수 있어, 그리기는 몇 번을 불러도 같다.
   - 고르는 것만으로는 관제소로 아무것도 안 나간다. 파일은 앱이 가로채는 주소에서 하나씩 읽어(큰 파일이 여럿이어도 한 번에 하나) 브라우저의 초안에
     넣고, 작성 칸(web/sessionchat.js·plainchat.js·deccard.js)이 열리며 되살린다. 새 이슈만 이 문서 위의 창(web/secwin.js)에 바로 건넨다.
   - 넣는 차례: 적기(`wd:share`) → 파일 → 글 → 이동. 적어 둔 것(`marks` 이름·크기·고친 때, `text` 넣은 글)만 도로 빼므로, 중간에 실패하거나 뒤로 가기로
     돌아오면 `undo` 하나로 되돌린다. 있던 초안은 덮지 않고 뒤에 잇는다. 고친 때는 넣은 때로 새로 적는다 — 같은 파일이 이미 있어도 새것만 빠진다.
   - 보낸 뒤는 web/appbridge.js 의 `wdShare.sent` 가 맡는다(적은 것을 지우고 앱에 말한다).
   - 사진 받는 곳이 있고(`#share[data-photo]`) 들고 있는 것이 모두 그림이면 「회의」 묶음, 「새 메모」, 찾기의 회의록이 선다. 글이나 다른 파일이 섞이면
     그것이 말없이 빠지게 되어 감춘다. 이 셋은 초안에 넣지 않고 누르는 즉시 올려(web/photosend.js) 답이 말한 화면으로 간다. 올리는 동안 다른 자리는
     안 먹고, 닫거나 물러나거나 새 공유가 오면 다음 장부터 멈춘다. 「넣기」가 나간 뒤에는 못 물려, 닫기는 답을 기다린다(됐으면 앱에 `sent` 와 `close`,
     졌으면 `close`). 된 뒤에는 다시 고르게 풀지 않는다 — 옮겨 가기가 늦으면 그 줄이 다시 가기만 한다.
   - 앱의 카메라에서 온 공유(`share.cam`, 이슈 #20792)면 닫기 단추의 글이 「카메라로」다. 하는 일은 같고, 카메라로 돌아가는 것은 앱이 한다.
   - 「회의」 묶음은 늦게 온다. 처음부터 머리와 한 줄의 자리를 잡아 두고, 답이 줄 수를 바꾸면 손가락이 뗀 뒤에 바꾸고 잠깐 목록의 누름을 안 받는다
     (누르려던 자리에 바로 보내는 줄이 오지 않게. 이슈 #20792).
   - 들고 있는 것이 없는데 뒤로 가기로 돌아왔으면 한 번 더 물러난다.
   - 파일 이름, 공유한 글, 열쇠는 콘솔 로그에 적지 않는다. */
(function(){
  'use strict';
  var B=window.WD_BASE||'',DB='watchdog-talk'+B,SK='wd:share'+B,HK='talk:draft:',NEWK='talk:draft:new',DAY=86400000;
  var ASK_MS=1500,SLOW_MS=250,AGAIN_MS=600,PEEK=40*1048576,BYE_MS=8000,MEETS_MS=8000;      // 아직 받나 묻는 시한 · 고른 줄에 기다린다고 적기까지 · 못 받은 파일을 다시 부르기까지 · 미리보기로 미리 읽는 크기 · 「넣기」 뒤에 닫고 답을 기다리기 · 「회의」 묶음을 기다리기
  var FAIL='넣지 못했다. 다시 누르거나 다른 곳을 고른다',WAIT='다 받으면 넣는다';
  var SAY_PHOTO='회의록과 메모는 누르면 바로 붙는다. 대화와 이슈는 넣은 자리에서 보낸다',FIND_PHOTO='다른 대화나 회의록 찾기';
  var DEAF=500,AFTER_UP=100;                           // 줄이 밀린 뒤 목록의 누름을 안 받는 동안 · 손을 뗀 뒤 그 누름이 먼저 가게 두는 동안
  /* 「회의」 묶음의 답이 오기 전 자리 — 회의 줄 하나와 높이가 같고 누를 수 없다 */
  var SLOT='<h2 class="sh-gh">회의</h2><div class="sh-row sh-wait" role="status"><span class="msr" aria-hidden="true">hourglass_top</span>'
    +'<span class="sh-t">맞는 회의록을 찾는 중</span></div>';

  /* ── 순수 판단 ── */
  function addText(cur,add){cur=String(cur||'');return cur.trim()?cur.replace(/\s+$/,'')+'\n\n'+add:add;}
  /* 끝이 넣은 글 그대로일 때만 뗀다 */
  function cutText(cur,add){
    cur=String(cur||'');
    if(!add||cur.slice(-add.length)!==add)return cur;
    return cur.slice(0,-add.length).replace(/\n\n$/,'');
  }
  function marksOf(files){return files.map(function(f){return [f.name,f.size,f.lastModified];});}
  /* 적어 둔 것만 뺀다 — 표 하나에 파일 하나 */
  function dropMarks(files,marks){
    var left=(marks||[]).slice();
    return (files||[]).filter(function(f){
      for(var i=0;i<left.length;i++)if(f&&left[i][0]===f.name&&left[i][1]===f.size&&left[i][2]===f.lastModified){left.splice(i,1);return false;}
      return true;
    });
  }
  /* 대화의 글 초안(web/sessionchat.js `draftPack`) — 맨 글로 남은 옛 초안도 읽는다. `f`(고치기로 돌아온 첨부)는 그대로 둔다 */
  function talkOf(raw){
    var o=null;
    if(raw==null||raw==='')return {t:''};
    try{o=JSON.parse(raw);}catch(e){}
    return o&&typeof o==='object'&&typeof o.t==='string'?o:{t:String(raw)};
  }
  /* 새 대화의 초안(web/plainchat.js `draftPack`) — 열나흘 지난 것은 그 화면도 안 되살린다 */
  function freshOf(raw,now){
    var o=null;
    try{o=JSON.parse(raw||'');}catch(e){}
    return o&&typeof o.t==='string'&&(+o.at||0)>=now-14*DAY?o:{t:''};
  }
  function nonce(){
    var c=window.crypto,s='n'+Date.now().toString(36)+'-';
    if(c&&c.randomUUID)return c.randomUUID();
    while(s.length<32)s+=Math.random().toString(36).slice(2,10);
    return s.slice(0,40);
  }
  /* 이름 뒤의 토씨 — 한글은 받침, 영문자와 숫자는 읽는 소리로 가린다(mp4 는, xlsm 은) */
  function josa(name,yes,no){
    var c=String(name).slice(-1),n=c.charCodeAt(0);
    var on=n>=0xAC00&&n<=0xD7A3?(n-0xAC00)%28>0:/[lmnr013678]/i.test(c);
    return name+' '+(on?yes:no);
  }
  var LEFT=[['many','20개까지라 뺀 것'],['read','읽지 못한 것'],['big','200MB 를 넘는 것'],['sum','합쳐 300MB 를 넘는 것'],['full','폰에 자리가 없어 못 받은 것'],['jam','앞서 공유한 앱이 답을 안 줘 막힌 것']];
  var ONE={read:['을','를','읽지 못해 뺐다'],big:['은','는','200MB 를 넘어 뺐다'],sum:['은','는','합쳐 300MB 를 넘어 뺐다'],full:['은','는','폰에 자리가 없어 뺐다'],
    jam:['은','는','앞서 공유한 앱이 답을 안 줘 막혔다. 폰 설정에서 이 앱을 강제로 멈췄다 다시 연 뒤 공유한다']};
  /* 뺀 까닭 한 줄 — 하나면 그 이름으로, 여럿이거나 이름을 모르면 까닭별 개수로 */
  function leftText(s){
    var L=s.left||{},why=LEFT.filter(function(x){return L[x[0]]>0;}),n=why.reduce(function(a,x){return a+L[x[0]];},0),o=n===1&&s.first?ONE[why[0][0]]:null;
    if(!n)return '';
    if(o)return josa(s.first,o[0],o[1])+' '+o[2];
    return n+'개를 뺐다. '+why.map(function(x){return x[1]+' '+L[x[0]]+'개';}).join(', ');
  }
  /* 미리보기 옆의 두 줄 */
  function sayText(s){
    var n=s.files.length;
    if(s.busy)return ['파일을 받는 중',s.total+'개 가운데 '+n+'개 · 기다리지 않고 골라도 된다'];
    return [n?'파일 '+n+'개'+(s.text?'와 글':''):'글','보내기는 넣은 자리에서 누른다'];
  }
  /* 미리보기 칸 — 셋까지는 모두, 넷부터는 둘과 「+n」. 다 받기 전에는 아직 안 온 자리가 빈 칸이다 */
  function tiles(s){
    var n=s.files.length,L=s.left||{},out=[],i,t=s.busy?Math.max(n,s.total-Object.keys(L).reduce(function(a,k){return a+(L[k]||0);},0)):n,max=t>3?2:t;
    for(i=0;i<max;i++)out.push(i<n?i:'wait');
    if(t>3)out.push('+'+(t-2));
    return out;
  }
  function isPic(f){return /^image\//.test(f.type||'')&&!/hei[cf]/i.test(f.type||'');}
  /* 여태 든 것이 사진뿐인가 — 미리보기(`isPic`)와 달리 HEIC 도 사진이다. 받는 중이면 뒤에 다른 것이 올 수 있다 */
  function picsSoFar(s){return !!s&&!s.text&&s.files.length>0&&s.files.every(function(f){return /^image\//.test(f.type||'');});}
  /* 사진으로 올릴 수 있는 것만 들고 있나 — 다 받기 전에는 모른다 */
  function photosOnly(s){return picsSoFar(s)&&!s.busy;}
  function ext(name){var m=/\.([A-Za-z0-9]{1,5})$/.exec(name);return m?m[1].toUpperCase():'';}
  /* 자리의 글자 → 갈래와 초안 열쇠(결정이면 이슈 번호) */
  function place(to){
    var m;
    if(to==='newtalk'||to==='newissue')return {k:to};
    if(/^file:/.test(to))return {k:'file'};
    if((m=/^(\d+)\.\d+$/.exec(to)))return {k:'dec',key:m[1]};
    return {k:'talk',key:String(to)};
  }
  window.wdSharePick={_p:{addText:addText,cutText:cutText,marksOf:marksOf,dropMarks:dropMarks,leftText:leftText,sayText:sayText,tiles:tiles,josa:josa,place:place,photosOnly:photosOnly}};

  var root=document.getElementById('share');
  if(!root)return;

  var DR=window.esqDecSend.draft,PHOTO=root.hasAttribute('data-photo');

  /* ── 저장소 ── */
  function local(){try{return window.localStorage;}catch(e){return null;}}
  function tab(){try{return window.sessionStorage;}catch(e){return null;}}
  function read(k){var a=[local(),tab()],i,v;for(i=0;i<2;i++)try{v=a[i]&&a[i].getItem(k);if(v)return v;}catch(e){}return null;}
  /* 기기 저장소에 쓰고 탭 쪽 옛 글은 걷는다. 꽉 찼으면 탭에 쓴다(web/sessionchat.js `dset` 과 같다). 어디에도 못 쓰면 던진다 */
  function write(k,v){
    var L=local(),S=tab();
    if(v===null){try{L&&L.removeItem(k);}catch(e){}try{S&&S.removeItem(k);}catch(e){}return;}
    try{L.setItem(k,v);}catch(e){S.setItem(k,v);try{L.removeItem(k);}catch(x){}return;}
    try{S&&S.removeItem(k);}catch(e){}
  }
  function rec(){try{return JSON.parse(tab().getItem(SK)||'null');}catch(e){return null;}}
  function note(r){tab().setItem(SK,JSON.stringify(r));}
  function forget(){try{tab().removeItem(SK);}catch(e){}}
  /* 초안의 파일 칸을 한 번에 — `f(칸)` 이 건 일이 모두 끝나야 이행한다. 저장소가 꽉 차면 거절된다 */
  function store(mode,f){
    return new Promise(function(res,rej){
      var rq=window.indexedDB.open(DB,1);
      rq.onerror=function(){rej(new Error('db'));};
      rq.onupgradeneeded=function(){rq.result.createObjectStore('draft');};
      rq.onsuccess=function(){
        var db=rq.result,t;
        try{
          t=db.transaction('draft',mode);
          t.oncomplete=function(){db.close();res();};
          t.onabort=function(){db.close();rej(new Error('db'));};
          f(t.objectStore('draft'));
        }catch(e){db.close();rej(new Error('db'));}
      };
    });
  }
  /* 한 열쇠를 읽어 고쳐 쓴다 — `f(값)` 이 undefined 를 주면 지운다 */
  function turn(key,f){
    return store('readwrite',function(st){
      var q=st.get(key);
      q.onsuccess=function(){var v=f(q.result);if(v===undefined)st['delete'](key);else st.put(v,key);};
    });
  }
  function list(v){return Array.isArray(v)?v:[];}
  /* 대화의 작성 칸에 든 파일 — 여기서 넣는 `<이슈>` 칸(목록)과, 그 대화를 연 창마다의 칸(`<이슈>:<창의 열쇠>`, {f, up}, web/sessionchat.js `fkey`). 칸마다 `f(열쇠, 값)` */
  function eachFiles(st,key,f){
    var q=st.getAllKeys();
    q.onsuccess=function(){list(q.result).map(String).forEach(function(k){if(k===key||k.indexOf(key+':')===0){var g=st.get(k);g.onsuccess=function(){f(k,g.result);};}});};
  }
  /* 표와 맞는 파일을 그 칸들에서 뺀다 */
  function dropTalk(key,marks){
    return store('readwrite',function(st){eachFiles(st,key,function(k,v){
      if(!v)return;
      var a=Array.isArray(v),f=dropMarks(list(a?v:v.f),marks),up=a?[]:list(v.up).filter(function(x){return dropMarks([x.f],marks).length;});
      if(!f.length&&!up.length)st['delete'](k);else st.put(a?f:{at:v.at,f:f,up:up},k);
    });});
  }

  /* ── 넣기와 되돌리기 ── 둘이 같은 자리를 만진다 */
  /* `ids` 는 뺄 첨부 번호들. 관제소와 맞춘 적이 있으면(`g`) 다 비어도 남긴다 — 지우면 그 대화를 열 때 관제소의 옛 글이 다시 선다(이슈 #20783) */
  function setTalk(key,f,ids){
    var o=talkOf(read(HK+key));
    o.t=f(o.t);o.at=Date.now();delete o.e;      /* 지금 고쳤다 — 앞서 친 때(`e`)로 읽히지 않게 */
    if(ids&&o.f)o.f=o.f.filter(function(x){return ids.indexOf(x.id)<0;});
    write(HK+key,o.t||o.f&&o.f.length||o.g?JSON.stringify(o):null);
  }
  /* 대화 화면이 이미 관제소로 올린 첨부 가운데 표와 맞는 것의 번호 — 신원 `src` 는 web/sessionchat.js `srcOf` 의 꼴이다 */
  function upIds(key,marks){
    return list(talkOf(read(HK+key)).f).filter(function(x){return x.src&&marks.some(function(m){return m.join('|')===x.src;});}).map(function(x){return x.id;});
  }
  /* 관제소의 초안에서도 뺀다(이슈 #20783) — 그 대화를 다시 안 열어도 다른 기기에 안 남게. 못 닿으면 다음에 그 대화를 열 때 맞춰진다. 새로 넣는
     글과 엇갈리지 않게 끝나기를 기다리되 3초까지다 */
  function unsync(key,cut,ids){
    var url=B+'/issues/'+key+'/talk/draft',c=window.AbortController?new window.AbortController():null,sig=c?c.signal:undefined,t=setTimeout(function(){if(c)c.abort();},3000);
    function json(r){return r.json().then(function(j){return {status:r.status,j:j};});}
    function put(st,again){
      var text=cut(String(st.t||'')),f=list(st.f).filter(function(x){return ids.indexOf(x.id)<0;});
      if(!st.rev||text===st.t&&f.length===st.f.length)return null;
      return fetch(url,{method:'POST',credentials:'same-origin',signal:sig,headers:{'Accept':'application/json','Content-Type':'application/x-www-form-urlencoded'},
        body:'token='+encodeURIComponent(root.getAttribute('data-token')||'')+'&d='+encodeURIComponent(JSON.stringify({rev:st.rev,t:text,s:text||f.length?st.s:'',f:f,ago:0,kind:'phone'}))})
        .then(json).then(function(r){return r.status===409&&r.j.now&&!again?put(r.j.now,true):null;});
    }
    return fetch(url,{credentials:'same-origin',cache:'no-store',signal:sig,headers:{'Accept':'application/json'}}).then(json)
      .then(function(r){return r.status===200?put(r.j):null;}).catch(function(){}).then(function(){clearTimeout(t);});
  }
  /* 새 대화 — 글이 바뀌면 보내기 열쇠 `n` 도 새로 짓는다. 같은 열쇠면 서버가 앞 답을 준다 */
  function setFresh(f,names){
    var o=freshOf(read(NEWK),Date.now());
    o.t=f(o.t);o.f=names(list(o.f));o.at=Date.now();o.n=nonce();o.r=o.r||'';
    if(!o.f.length)delete o.f;
    write(NEWK,o.t||o.f||o.g?JSON.stringify(o):null);
  }
  /* 결정 — 초안은 결정 카드와 행 판이 읽는 하나다(web/decsend.js `draft`). 저장소에 못 적으면 자리로 옮긴 뒤 사라지니 던진다 */
  function setDec(iid,did,f){
    var d=DR.load(iid)[did]||{sel:null,touched:false,fill:{},mode:''};
    d.text=f(String(d.text||''));
    if(DR.save(iid,did,d)===false)throw new Error('full');
  }
  function putFiles(r,files){
    var p=place(r.to);
    if(!files.length)return Promise.resolve();
    if(p.k==='file')return store('readwrite',function(st){st.put({to:r.to,at:Date.now(),files:files},'share:file');});
    /* 글 초안에 이름이 없으면 새 대화 화면이 안 되살린 옛 파일이다 — 그 뒤에 잇지 않는다 */
    if(p.k==='newtalk')return turn('new',function(v){return {at:Date.now(),files:(freshOf(read(NEWK),Date.now()).f&&v?list(v.files):[]).concat(files)};});
    if(p.k==='dec')return DR.putFiles(p.key,r.did,function(v){return v.concat(files);});
    return turn(p.key,function(v){return list(v).concat(files);});
  }
  function putText(r,files,text){
    var p=place(r.to),add=function(t){return text?addText(t,text):t;};
    if(p.k==='newtalk')setFresh(add,function(n){return n.concat(files.map(function(f){return f.name;}));});
    else if(text&&p.k==='dec')setDec(p.key,r.did,add);
    else if(text&&p.k==='talk')setTalk(p.key,add);
    else return;
    if(text){r.text=text;note(r);}
  }
  /* 적어 둔 것만 도로 뺀다. 다시 불러도 같다 */
  function undo(r){
    if(!r||!r.to)return Promise.resolve();
    var p=place(r.to),marks=r.marks||[],cut=function(t){return cutText(t,r.text);},left=null,done=Promise.resolve(),ids=p.k==='talk'?upIds(p.key,marks):[],synced=p.k==='talk'&&!!talkOf(read(HK+p.key)).g;
    function fail(){}
    if(p.k==='newissue'){
      if(!lent)dropNew(r);
      else if(!unlend())return done;      // 보내는 중에 닫았다 — 담기면 앱에 말해야 하니 적은 것도 둔다
      lent=false;forget();return done;
    }
    if(p.k==='file')done=store('readwrite',function(st){st['delete']('share:file');}).catch(fail);
    else if(marks.length&&p.k==='newtalk')done=turn('new',function(v){left=dropMarks(v&&list(v.files),marks);return left.length?{at:v.at,files:left}:undefined;}).catch(fail);
    else if(marks.length&&p.k==='dec')done=DR.putFiles(p.key,r.did,function(v){return dropMarks(v,marks);}).catch(fail);
    else if(marks.length)done=dropTalk(p.key,marks).catch(fail);
    return done.then(function(){
      try{
        if(p.k==='newtalk'&&(left||r.text)&&read(NEWK))setFresh(cut,function(n){return left?left.map(function(f){return f.name;}):n;});
        else if(r.text&&p.k==='dec')setDec(p.key,r.did,cut);
        else if((r.text||ids.length)&&p.k==='talk')setTalk(p.key,cut,ids);
      }catch(e){}
      forget();
      if(synced&&(r.text||ids.length))return unsync(p.key,cut,ids);
    });
  }
  function unlend(){var N=window.WdNewIssue;return !N||N.unlend();}
  /* 새 이슈 창 — 이 문서에서 닫은 것은 창 속(web/newissue.js `lent`)이 이미 뺐다. 창을 둔 채 문서를 새로 읽었으면 남겨 둔 글과 개수(web/newdraft.js)에서 뺀다 */
  function dropNew(r){
    var N=window.wdNewDraft,t=cutText(N.get(N.TEXT),r.text);
    N.set(N.TEXT,t.trim()?t:null);
    N.set(N.FILES,Math.max(0,(+N.get(N.FILES)||0)-(r.marks||[]).length)||null);
  }

  /* ── 앱이 든 것 ── */
  function native(){try{var n=window.top.wdNative;return n&&n.v===1?n:null;}catch(e){return null;}}
  /* 보낸 뒤 앱이 아직 안 치웠거나 되살아난 문서의 묵은 값이면 없는 것으로 친다 */
  function held(){
    var n=native(),s=n&&n.share,was=null;
    if(!s||typeof s.key!=='string'||!Array.isArray(s.files))return null;
    try{was=tab().getItem(SK+':done');}catch(e){}
    if(was===String(s.no))return null;
    return {no:s.no,key:s.key,busy:!!s.busy,total:+s.total||0,text:String(s.text||'').replace(/\r\n?/g,'\n'),cam:s.cam===true,files:s.files,left:s.left||{},first:String(s.first||'')};
  }

  /* ── 파일 읽기 ── 한 번에 하나씩 줄을 선다. 받은 것은 이 문서에 두어 자리를 바꿔 골라도 다시 안 읽는다 */
  var S=null,got={},pend={},line=Promise.resolve(),stop=null,waits=[],lent=false;
  function pull(s,f,again){
    return fetch((window.WD_BASE||'')+'/app/share/file/'+s.key+'/'+f.i,{cache:'no-store',signal:stop?stop.signal:undefined}).then(function(r){
      if(!r.ok)throw new Error('file');
      return r.blob();
    }).catch(function(e){
      if(again||S===null||S.no!==s.no)throw e;
      /* 로그인을 거쳐 막 열린 문서는 앱이 아직 이 주소를 모를 수 있다 — 조금 뒤 한 번 더 */
      return new Promise(function(r){setTimeout(r,AGAIN_MS);}).then(function(){return pull(s,f,true);});
    });
  }
  function load(s,f){
    if(got[f.i])return Promise.resolve(got[f.i]);
    if(pend[f.i])return pend[f.i];
    var p=line.then(function(){
      if(!S||S.no!==s.no)throw new Error('gone');
      return pull(s,f,false);
    }).then(function(b){if(S&&S.no===s.no)got[f.i]=b;return b;});
    pend[f.i]=p;
    line=p.catch(function(){});
    p.then(function(){if(pend[f.i]===p)delete pend[f.i];},function(){if(pend[f.i]===p)delete pend[f.i];});
    return p;
  }
  /* 앱이 다 받을 때까지 기다렸다 모두 읽는다 */
  function all(no){
    return new Promise(function(res,rej){
      function go(){
        if(!S||S.no!==no){rej(new Error('gone'));return true;}
        if(S.busy)return false;
        var s=S,out=[];
        s.files.reduce(function(p,f){return p.then(function(){return load(s,f);}).then(function(b){out.push([f,b]);});},Promise.resolve()).then(function(){res(out);},rej);
        return true;
      }
      if(!go())waits.push(go);
    });
  }

  /* ── 그리기 ── */
  var pickEl=root.querySelector('[data-sh=pick]'),listEl=pickEl.querySelector('.sh-list'),input=pickEl.querySelector('.sh-find input'),
      made=false,docks={list:pickEl.querySelector('[data-dock-at=list]'),find:pickEl.querySelector('[data-dock-at=find]')},tileEls={},drawn='',backT=0;
  function q(s,el){return (el||pickEl).querySelector(s);}
  function qa(s,el){return Array.prototype.slice.call((el||pickEl).querySelectorAll(s));}
  function icon(n){var e=document.createElement('span');e.className='msr';e.setAttribute('aria-hidden','true');e.textContent=n;return e;}
  function show(name){root.querySelectorAll('[data-sh]').forEach(function(m){m.hidden=m.getAttribute('data-sh')!==name;});}
  function docTile(li,name){
    li.textContent='';li.appendChild(icon('description'));
    var x=ext(name),e;
    if(x){e=document.createElement('small');e.textContent=x;li.appendChild(e);}
  }
  /* 그림은 읽어서 그 바이트로 보인다. 못 읽거나 웹뷰가 못 그리는 꼴이면 문서 칸이다 */
  function tile(s,f){
    if(tileEls[f.i])return tileEls[f.i];
    var li=tileEls[f.i]=document.createElement('li');
    li.className='sh-pic';
    docTile(li,f.name);
    if(isPic(f)&&f.size<=PEEK)load(s,f).then(function(b){
      if(!S||S.no!==s.no)return;
      var im=document.createElement('img'),u=URL.createObjectURL(b);
      im.alt='';
      im.onload=function(){li.textContent='';li.appendChild(im);URL.revokeObjectURL(u);};
      im.onerror=function(){URL.revokeObjectURL(u);};
      im.src=u;
    },function(){});
    return li;
  }
  function head(s){
    var ul=q('.sh-pics'),t=sayText(s),out=leftText(s),ln=q('.sh-line'),sig;
    if(pics())t=[t[0],SAY_PHOTO];
    sig=JSON.stringify([s.no,tiles(s),t,out]);
    if(sig===drawn)return;
    drawn=sig;
    ul.textContent='';
    tiles(s).forEach(function(x){
      var li;
      if(typeof x==='number'){ul.appendChild(tile(s,s.files[x]));return;}
      li=document.createElement('li');li.className='sh-pic'+(x==='wait'?' wait':'');
      if(x!=='wait')li.textContent=x;
      ul.appendChild(li);
    });
    if(!s.files.length&&!s.busy){t=document.createElement('li');t.className='sh-pic';t.appendChild(icon('description'));ul.appendChild(t);t=sayText(s);}
    q('.sh-say b').textContent=t[0];q('.sh-say small').textContent=t[1];
    ln.hidden=!out;ln.querySelector('span:not(.msr)').textContent=out;
  }
  /* 지금 값에 맞춘다. `back` 은 뒤로 가기로 이 화면에 돌아왔나다 */
  function draw(back){
    var s=held(),was=S,n;
    if(leaving&&!s)return;                             // 보냈다고 말해 앱이 치웠다 — 옮겨 가는 중이라 「들고 있는 파일이 없다」를 안 비친다
    if(backT&&!s)return;                               // 물러나는 중이다
    clearTimeout(backT);backT=0;
    if(!s||!was||was.no!==s.no){                       // 다른 공유다 — 앞의 것을 읽던 일과 고른 것은 버린다
      if(stop)stop.abort();
      stop=typeof AbortController==='function'?new AbortController():null;
      got={};pend={};line=Promise.resolve();tileEls={};drawn='';
      if(job){if(job.direct){job.committing=false;bye=false;}unpick();}
      sent=null;leaving=false;painted=false;
    }
    S=s;
    qa('[data-act=close]',root).forEach(function(b){b.textContent=s&&s.cam?'카메라로':'닫기';});
    waits=waits.filter(function(f){return !f();});
    if(!native()){show('noapp');return;}
    if(sends()){hold();return;}
    if(!s){
      n=back?0:+(mark()==='send');
      if(finding&&mark())n++;
      if(n)history.go(-n);
      if(made&&!back){show('done');return;}
      if(!back){show('gone');return;}
      show('');history.back();                         // 보낸 뒤의 뒤로 가기는 이 화면을 건너뛴다. 물러날 데가 없으면 앱이 첫 화면을 두고, 그것도 아니면 안내가 선다
      backT=setTimeout(function(){backT=0;if(!S)show('gone');},400);
      return;
    }
    made=false;
    if(!s.busy&&!s.files.length&&!s.text){
      root.querySelector('[data-sh=refused] [data-why]').textContent=leftText(s)||'보낸 앱이 파일을 안 줬다';
      show('refused');return;
    }
    show('pick');head(s);offer();
  }

  /* 「자료로」는 파일이 있을 때만. 프로젝트의 첨부는 한 번에 하나만 받아 하나일 때만 선다 */
  function offer(){
    var n=S?S.busy?S.total:S.files.length:0,left=0;
    qa('.sh-two',listEl).forEach(function(w){
      var prj=w.classList.contains('prj'),yes=n>0&&(!prj||n===1);
      if(prj)w.hidden=!yes;else w.querySelector('.sh-att').hidden=!yes;
    });
    qa('.sh-row,.sh-two',listEl).forEach(function(x){if(!x.hidden)left++;});
    var z;
    offerPhoto();
    z=q('.sh-zero[data-mine]',listEl);
    if(z)z.hidden=left>0;
    else if(!left&&finding&&shownQ&&!q('.sh-zero',listEl)&&q('.sh-two',listEl)){
      z=document.createElement('p');z.className='sh-zero';z.setAttribute('role','status');z.setAttribute('data-mine','');
      z.textContent='「'+shownQ+'」에 맞는 대화나 '+(shownMeet?'회의록':'결정')+'이 없다';
      listEl.appendChild(z);
      var t=root.querySelector('template[data-sh-bad]').content;
      ['.sh-gh','.sh-new'].forEach(function(c){var e=t.querySelector(c);if(e)listEl.appendChild(document.importNode(e,true));});
      offerPhoto();
    }
  }
  function pics(){return PHOTO&&photosOnly(S);}
  /* 사진일 때만 서는 것을 지금 값에 맞춘다. 찾는 중이면 회의록을 넣고 빼는 것은 서버라 다시 받는다 */
  function offerPhoto(){
    if(!PHOTO)return;
    var on=pics(),b=q('[data-act=find] span:not(.msr)',listEl);
    qa('[data-k=memo]',listEl).forEach(function(m){m.hidden=!on;});
    qa('.sh-new',listEl).forEach(function(n){n.classList.toggle('n3',on);});
    if(b){
      if(b._was===undefined)b._was=b.textContent;
      b.textContent=on?FIND_PHOTO:b._was;
    }
    if(finding&&shownMeet!==on&&!job&&!putting){fetchList(input.value);return;}      // 고른 것이 있으면 그것이 지거나 풀린 뒤다(`resume`)
    meets();
  }
  /* 고른 것이 지거나 풀렸다 — 그동안 미룬 찾기를 다시 받는다. 줄에 적은 까닭은 목록과 함께 갈리니 바닥 단추 위에 세운다 */
  function resume(why){
    var again=finding&&(typedLate||PHOTO&&shownMeet!==pics()),f;
    typedLate=false;
    if(!again)return;
    f=q('.sh-fail');
    if(f)f.remove();
    if(why)bar(why,true,docks.find);
    fetchList(input.value);
  }
  /* 「회의」 묶음 — 첫 사진의 찍은 때로 따로 받아 목록 맨 위에 세운다. 못 받으면 묶음 없이 그대로다. 한 공유에 한 번 받고, 오기 전에는 그 자리
     (`SLOT`)가 선다. 새로 그린 목록(`painted` 전)은 그냥 바꾸고, 보이던 목록은 손가락이 닿아 있으면 뗀 뒤에 바꾼다 */
  function lines(html){return html===SLOT?1:(html.match(/data-k="meet"/g)||[]).length;}
  function meets(){
    var s=S,w,have,want,may;
    if(finding||!s)return;
    w=q('.sh-meets',listEl);
    if(w&&w.getAttribute('data-no')!==String(s.no)){w.remove();w=null;}
    may=picsSoFar(s);
    if(may&&M.no!==s.no)M={no:s.no,html:null,asked:false};
    if(may&&pics()&&!M.asked)askMeets(s,M);
    want=!may?'':M.html===null?SLOT:M.html;
    have=w&&w._html||'';
    if(want!==have){
      if(painted&&touching){waiting=true;return;}
      if(painted&&lines(want)!==lines(have))deaf=Date.now()+DEAF;
      if(!want)w.remove();
      else{
        if(!w){w=document.createElement('div');w.className='sh-meets';w.setAttribute('data-no',String(s.no));listEl.insertBefore(w,listEl.firstChild);}
        w.innerHTML=w._html=want;
      }
    }
    painted=true;
  }
  function askMeets(s,m){
    function end(html){m.html=html;if(M===m)meets();}
    m.asked=true;
    load(s,s.files[0]).then(function(b){return window.WdPhotoSend.takenAt(shotOf(s,s.files[0],b));}).then(function(at){
      return new Promise(function(res){      /* 답이 안 오면 자리를 걷는다 — 「찾는 중」이 끝없이 서 있지 않게. 늦은 답은 버린다 */
        var c=typeof AbortController==='function'?new AbortController():null,t=setTimeout(function(){if(c)c.abort();res('');},MEETS_MS);
        function done(html){clearTimeout(t);res(html);}
        fetch(B+'/app/share/meets?at='+encodeURIComponent(at),{credentials:'same-origin',cache:'no-store',signal:c?c.signal:undefined})
          .then(function(r){return r.ok&&!r.redirected?r.text():'';}).then(done,function(){done('');});
      });
    }).then(end,function(){end('');});
  }
  /* 올릴 파일 — 한 공유에 한 벌이다. 다시 눌렀을 때 같은 객체여야 `WdPhotoSend` 가 같은 묶음을 잇는다. 고친 때는 파일 안에 찍은 때가 없을 때
     쓰인다 — 앱은 원본의 때를 안 줘 처음 읽은 때다 */
  function shotOf(s,f,b){
    if(shots.no!==s.no)shots={no:s.no,at:Date.now(),list:{}};
    return shots.list[f.i]||(shots.list[f.i]=new File([b],f.name,{type:f.type||b.type||'',lastModified:shots.at+f.i}));
  }
  /* 「붙여 둔 파일 n개」 — 그 작성 칸에 이미 든 파일 수. 새 파일은 그 뒤에 붙는다 */
  function tally(){
    var rows=qa('.sh-row[data-to]',listEl).filter(function(b){return !b.hasAttribute('data-had')&&b.getAttribute('data-k')!=='meet';}),n=[];
    if(!rows.length||!window.indexedDB)return;
    rows.forEach(function(b){b.setAttribute('data-had','');});
    store('readonly',function(st){
      rows.forEach(function(b,i){
        var p=place(b.getAttribute('data-to')),g;
        if(p.k!=='dec'){n[i]=list(talkOf(read(HK+p.key)).f).length;eachFiles(st,p.key,function(k,v){n[i]+=list(Array.isArray(v)?v:v&&v.f).length;});return;}
        g=st.get(p.key);
        g.onsuccess=function(){var v=g.result;n[i]=list(v&&v[b.getAttribute('data-did')]).length;};
      });
    }).then(function(){
      rows.forEach(function(b,i){var s=q('.sh-s',b);if(n[i]&&s&&!b._was)s.appendChild(document.createTextNode(' · 붙여 둔 파일 '+n[i]+'개'));else if(n[i]&&s)b._was+=' · 붙여 둔 파일 '+n[i]+'개';});
    },function(){});
  }

  /* ── 고르기 ── */
  var job=null,failed=null,ready=Promise.resolve(),putting=false,going=false,bye=false,finding=false,shownQ='',
      leaving=false,shownMeet=false,M={no:null},shots={no:null},
      sent=null,typedLate=false,painted=false,touching=false,waiting=false,deaf=0;
  /* 줄의 둘째 글을 갈아 끼운다(null 이면 처음 글로). 줄이 아닌 단추는 그 위에 한 줄이 선다 */
  function word(el,text,bad){
    var two=el.closest('.sh-two'),row=el.classList.contains('sh-row')?el:two,s=row&&q('.sh-s',row),at,p;
    if(s){
      if(text===null){if(row._was!==undefined){s.innerHTML=row._was;delete row._was;s.removeAttribute('role');}return;}
      if(row._was===undefined)row._was=s.innerHTML;
      s.setAttribute('role','status');s.textContent=text;
      return;
    }
    p=q('.sh-fail');
    if(p)p.remove();
    if(text===null)return;
    bar(text,bad,el.closest('.sh-dock,.sh-new'));
  }
  function bar(text,bad,at){
    var p=document.createElement('p');p.className='sh-fail'+(bad?'':' ok');p.setAttribute('role',bad?'alert':'status');
    if(bad)p.appendChild(icon('warning'));
    p.appendChild(document.createElement('span')).textContent=text;
    at.parentNode.insertBefore(p,at);
  }
  function unpick(){
    var j=job;
    if(j&&j.committing)return;                         // 「넣기」가 나갔다 — 답이 올 때까지 그 고름은 산다
    job=null;
    if(!j)return;
    if(j.direct&&!going)putting=false;                 // 올리던 것은 `job!==j` 를 보고 다음 장부터 멈춘다
    clearTimeout(j.slow);
    j.el.removeAttribute('aria-busy');
    word(j.el,null);
  }
  function lock(el,why){
    var two=el.closest('.sh-two');
    word(el,why,true);
    (two?qa('.sh-row,.sh-att',two):[el]).forEach(function(b){
      b.setAttribute('aria-disabled','true');
      if(!b.classList.contains('sh-row'))return;
      q('.msr',b).textContent='warning';
      var t=q('.sh-tm',b);if(t)t.remove();
    });
    if(two&&two.classList.contains('prj'))two.classList.add('shut');
  }
  /* 아직 받나 — 답이 없으면 그대로 간다(그 자리가 말한다) */
  function ask(to){
    return new Promise(function(res){
      var c=typeof AbortController==='function'?new AbortController():null,t=setTimeout(function(){if(c)c.abort();res('');},ASK_MS);
      fetch((window.WD_BASE||'')+'/app/share/ok?to='+encodeURIComponent(to),{credentials:'same-origin',cache:'no-store',signal:c?c.signal:undefined})
        .then(function(r){return r.json();}).then(function(j){clearTimeout(t);res(j&&j.ok===false&&typeof j.why==='string'?j.why:'');},function(){clearTimeout(t);res('');});
    });
  }
  function buzz(){var F=window.esqFeel;try{navigator.vibrate(F&&F.K&&F.K.buzz||10);}catch(e){}}
  function nav(go){if(finding)location.replace(go);else location.href=go;}
  function choose(el){
    /* 사진은 이미 붙었다 — 옮겨 가기가 늦었을 뿐이라 그 자리는 다시 가기만 하고 다른 자리는 안 먹는다 */
    if(sent){if(el.getAttribute('data-to')===sent.to){buzz();nav(sent.go);}return;}
    if(putting||!S||el.getAttribute('aria-disabled')==='true'||job&&job.el===el)return;
    unpick();
    if(failed)word(failed,null);
    failed=null;
    var f=q('.sh-fail'),k=el.getAttribute('data-k'),
        j=job={el:el,no:S.no,to:el.getAttribute('data-to')||el.getAttribute('data-att'),go:el.getAttribute('data-go'),did:el.getAttribute('data-did'),
               direct:k==='meet'||k==='memo'};
    if(f)f.remove();
    buzz();
    el.setAttribute('aria-busy','true');
    j.slow=setTimeout(function(){if(job===j)word(el,WAIT);},S.busy?0:SLOW_MS);
    var asked=j.direct?null:ask(j.to).then(function(why){
      if(!why||job!==j)return;
      unpick();lock(el,why);resume(why);
      throw new Error('shut');
    });
    Promise.all([all(j.no),asked,ready]).then(function(x){
      if(job!==j)return;
      if(!x[0].length&&(!S.text||/^file:/.test(j.to)))throw new Error('empty');
      return j.direct?send(j,x[0]):put(j,x[0]);
    }).catch(function(){
      if(job!==j)return;                               // 다른 자리를 골랐거나 잠갔다
      unpick();word(el,FAIL,true);failed=el;resume(FAIL);
    });
  }
  /* 회의와 새 메모 — 초안을 거치지 않고 바로 올린다. 실패하면 까닭이 바닥 단추 위에 서고 다시 누를 수 있다(받은 것은 건너뛴다) */
  function send(j,x){
    var files=x.map(function(p){return shotOf(S,p[0],p[1]);});
    if(!pics())throw new Error('mixed');
    putting=true;clearTimeout(j.slow);
    seq++;clearTimeout(typeT);                          // 늦게 온 목록이 누른 줄을 갈아 끼우지 않게
    return window.WdPhotoSend.send(files,{to:j.to,src:'share',token:root.getAttribute('data-token')||'',stop:function(){return job!==j;},
      onStep:function(i,n){if(job===j)word(j.el,n+'장 가운데 '+i+'장');},onCommit:function(){if(job===j)j.committing=true;}}).then(function(r){
      if(job!==j)return;
      if(!r.ok){
        j.committing=false;unpick();
        if(bye){shut();return;}
        failed=j.el;
        bar(r.why,true,finding?docks.find:docks.list);
        resume(r.why);
        return;
      }
      var go=B+r.go+(/^\/meetings\//.test(r.go)?'#photos':'');
      return undo(rec()).catch(function(){}).then(function(){
        if(job!==j)return;
        j.committing=false;j.go=go;sent={to:j.to,go:go,line:r.line};
        leaving=true;
        /* 보냈다고 말한다 — `wdShare.sent`(web/appbridge.js)는 적어 둔 자리와 맞을 때만 앱에 말한다. 못 적어도 옮겨 간다 */
        try{note({no:j.no,to:j.to,marks:[],text:''});if(window.wdShare)window.wdShare.sent(j.to);}catch(e){}
        if(bye)shut();                                  // 닫으려던 것이다 — `sent` 는 이미지만 비워 `close` 를 잇는다
        else leave(j);
      });
    });
  }
  function put(j,x){
    var at=Date.now(),text=/^file:/.test(j.to)?'':S.text,r,files;
    files=x.map(function(p,i){return new File([p[1]],p[0].name,{type:p[0].type||p[1].type||'',lastModified:at+i});});
    r={no:j.no,to:j.to,marks:marksOf(files),text:''};
    if(j.did)r.did=j.did;
    if(finding)r.q=input.value;
    putting=true;clearTimeout(j.slow);
    return undo(rec()).then(function(){
      note(r);
      if(j.to==='newissue'){openNew(j,r,files,text);return;}
      return putFiles(r,files).then(function(){
        if(bye||!S||S.no!==j.no)throw new Error('bye');      // 넣는 사이 닫았다(앱의 뒤로 가기는 공유만 비운다)
        putText(r,files,text);leave(j);
      });
    }).catch(function(e){
      return undo(r).then(function(){putting=false;if(bye)shut();throw e;});
    });
  }
  function shut(){
    bye=false;
    try{window.top.ReactNativeWebView.postMessage(JSON.stringify({wd:1,name:'share',act:'close'}));}catch(x){}
  }
  /* 「넣기」 뒤의 닫기 — 답은 `BYE_MS` 만 기다리고 닫는다. 관제소가 답하지 않으면 다시 부르기까지 몇 분 동안 안 닫히기 때문이다. 그 뒤에 온 답은
     버린다(`send` 의 `job!==j`). 답이 먼저 왔으면(`committing` 이 내려갔다) 그 길이 닫는다 */
  function quit(j){
    setTimeout(function(){
      if(!bye||job!==j||!j.committing)return;
      j.committing=false;unpick();shut();
    },BYE_MS);
  }
  function leave(j){
    going=true;
    /* 찾던 칸은 갈아 끼운다(`nav`) — 쌓아 두면 보낸 뒤의 뒤로 가기가 이 화면에 두 번 닿는다. 돌아오면 `q` 로 찾던 글을 다시 편다 */
    nav(j.go);
    setTimeout(function(){
      putting=going=false;
      if(!sent)leaving=false;                           // 못 옮겼으면 다시 고를 수 있게
      if(job!==j)return;
      unpick();
      if(sent&&sent.line)word(j.el,sent.line);          // 붙은 것은 다시 안 고른다 — 그 줄이 된 일을 말하고 다시 간다(`choose`)
    },10000);
  }
  function openNew(j,r,files,text){
    var w=window.wdSecWin;
    lent=true;
    if(text){r.text=text;note(r);}
    if(!w||!w.newIssue||!w.newIssue({files:files,text:text,lend:true,how:'click',origin:j.el}))throw new Error('new');
    putting=false;unpick();
  }
  /* 새 이슈 창을 안 담고 닫았다 — 건넨 것은 창 속이 뺐으니 적은 것만 지운다. 담았으면 이미 지워졌고, 보내는 중이면 둘 다 둔다(`undo`) */
  window.addEventListener('wd:secwin',function(e){
    var r=rec();
    if(e.detail&&e.detail.newOpen===false&&r&&r.to==='newissue')ready=undo(r);
    if(sends())draw(false);else if(PHOTO&&S)offer();      // 새 이슈 창에 건넨 고름이 풀렸다 — 미룬 찾기를 받는다
  });

  /* ── 새 이슈를 보내는 중에 창을 닫았다 ── 고르는 자리 대신 보내는 중이라고 말한다. 이 문서가 사라지면(다른 자리로 가기, 앱의 닫기와 뒤로 가기)
     올리던 것이 끊기기 때문이다. 앱의 뒤로 가기는 기록이 있으면 그것부터 걷으니 한 칸을 쌓아 한 번은 붙든다 */
  var SEND_WHY=root.querySelector('[data-sh=sending] [data-why]'),sendWas=SEND_WHY.textContent;
  function sends(){var N=window.WdNewIssue;return !!(N&&N.sends()&&!N.isOpen());}
  function mark(){return history.state&&history.state.wdShare||'';}
  function hold(){
    SEND_WHY.textContent=sendWas;show('sending');
    setTimeout(function(){if(sends()&&mark()!=='send')history.pushState({wdShare:'send'},'');},500);      // 창이 제 기록 칸을 걷은 뒤에
  }
  document.addEventListener('wd:issue-late',function(e){
    var b;
    e.preventDefault();
    if(mark()==='send')history.back();
    draw(false);
    if(!S)return;
    b=q('[data-to=newissue]')||q('[data-act=unfind]');
    word(b,e.detail.why,true);
    b=q('.sh-fail');
    if(b)b.scrollIntoView({block:'nearest'});
  });

  /* 새 이슈를 담았다 — 결과와 그 이슈로 가는 단추를 이 화면이 말한다(web/newissue.js 는 알림을 안 띄운다). 담는 사이 새 공유가 왔으면 알림에 맡긴다 */
  document.addEventListener('wd:issue-done',function(e){
    var d=e.detail,m=root.querySelector('[data-sh=done]'),a=m.querySelector('a');
    if(held())return;
    e.preventDefault();
    m.querySelector('.sh-none b').textContent=d.head;m.querySelector('[data-why]').textContent=d.line;
    a.setAttribute('href',d.href);a.textContent=d.label;
    made=true;draw(false);
  });

  /* ── 목록과 찾기 ── */
  var seq=0,typeT=0,kept=null,ctl=null;
  function fill(html){listEl.innerHTML=html;listEl.scrollTop=0;painted=false;offer();tally();}
  function fetchList(word){
    var my=++seq;
    if(ctl)ctl.abort();
    ctl=typeof AbortController==='function'?new AbortController():null;
    var meet=word!==null&&pics();
    return fetch((window.WD_BASE||'')+'/app/share/list'+(word===null?'':'?q='+encodeURIComponent(word)+(meet?'&meet=1':'')),{credentials:'same-origin',cache:'no-store',signal:ctl?ctl.signal:undefined}).then(function(r){
      if(r.redirected||!r.ok&&r.status!==500)throw new Error('list');      // 로그인 화면이나 남의 오류 쪽을 목록에 넣지 않는다
      return r.text();
    }).catch(function(){return my===seq?root.querySelector('template[data-sh-bad]').innerHTML:'';}).then(function(html){
      if(my!==seq)return;
      unpick();shownQ=(word||'').trim();shownMeet=meet;
      fill(html);
    });
  }
  function dock(on){
    finding=on;typedLate=false;
    pickEl.classList.toggle('find',on);
    docks.list.hidden=on;docks.find.hidden=!on;
    var f=q('.sh-fail');if(f)f.remove();
  }
  function openFind(word){
    if(finding)return;
    unpick();
    kept={at:listEl.scrollTop,nodes:document.createDocumentFragment()};
    while(listEl.firstChild)kept.nodes.appendChild(listEl.firstChild);
    dock(true);
    input.value=word||'';q('[data-act=wipe]').hidden=!input.value;
    try{input.focus({preventScroll:true});}catch(e){}
    fetchList(input.value);
  }
  function find(word){history.pushState({wdShare:'find'},'');openFind(word);}
  function unfind(){
    var k=kept;
    if(!finding)return;
    unpick();seq++;clearTimeout(typeT);kept=null;shownQ='';
    dock(false);input.blur();
    listEl.textContent='';listEl.appendChild(k.nodes);listEl.scrollTop=k.at;
    offer();tally();
    var b=q('[data-act=find]',listEl);if(b)b.focus({preventScroll:true});
  }
  window.addEventListener('popstate',function(){
    var on=mark()==='find';
    if(mark()==='send'){if(!window.WdNewIssue.sends())history.back();return;}      // 보내기가 끝난 뒤 남은 칸이다. 이 듣개는 창이 닫히기 전에 돌아 `sends` 로는 못 가른다
    if(sends())SEND_WHY.textContent='한 번 더 물러나면 보내던 것이 끊긴다.';
    if(finding&&!on)unfind();else if(!finding&&on&&S)openFind('');      // 앞으로 가기로 찾던 칸에 닿았다
  });
  input.addEventListener('input',function(){
    q('[data-act=wipe]').hidden=!input.value;
    if(putting&&job&&job.direct){typedLate=true;return;}      // 올리는 중에 치는 것이 그것을 끊지 않게. 지면 그때 찾는다
    unpick();clearTimeout(typeT);
    typeT=setTimeout(function(){fetchList(input.value);},120);
  });
  root.addEventListener('click',function(e){
    var b=e.target.closest('[data-to],[data-att],[data-act]'),a,l;
    if(!b||!root.contains(b))return;
    if(Date.now()<deaf&&listEl.contains(b))return;     // 방금 줄이 밀렸다 — 누르려던 것이 아닐 수 있다
    if(!b.hasAttribute('data-act')){choose(b);return;}
    a=b.getAttribute('data-act');
    if(a==='close'){
      if(job&&job.committing){if(!bye)quit(job);bye=true;return;}
      unpick();
      if(!putting)shut();
      else if(!going)bye=true;                         // 넣는 중이다 — 넣기가 끝나면 도로 빼고 닫는다(`put`)
      else{going=false;try{window.stop();}catch(x){}undo(rec()).then(function(){putting=false;shut();});}
    }else if(putting)return;
    else if(a==='resume')window.wdSecWin.newIssue({lend:true,how:'click',origin:b});
    else if(a==='find')find('');
    else if(a==='unfind')history.back();
    else if(a==='wipe'){input.value='';b.hidden=true;input.focus();unpick();clearTimeout(typeT);fetchList('');}
    else if(a==='reload'){b.setAttribute('aria-busy','true');fetchList(finding?input.value:null);}
    else if(a==='more'){
      l=qa('[data-late]',listEl);
      l.forEach(function(r){r.hidden=false;});
      b.remove();
      if(l[0])l[0].focus({preventScroll:true});
    }
  });

  /* ── 손가락 ── 닿아 있는 동안에는 「회의」 묶음을 안 바꾼다 */
  function down(){touching=true;}
  function up(e){
    if(e&&e.touches&&e.touches.length)return;
    touching=false;
    if(waiting){waiting=false;setTimeout(meets,AFTER_UP);}
  }
  listEl.addEventListener('touchstart',down,{passive:true});
  listEl.addEventListener('mousedown',down);
  ['touchend','touchcancel','mouseup'].forEach(function(t){window.addEventListener(t,up);});

  /* ── 처음과 돌아온 때 ── */
  function start(back){
    var r=rec(),word;
    putting=going=bye=leaving=touching=waiting=false;sent=null;
    if(job){job.committing=false;unpick();}
    draw(back);
    if(!S)return;                                      // 들고 있는 것이 없으면 넣은 것도 그대로 둔다 — 빼면 어디에도 안 남는다
    if(r&&r.no===S.no){word=r.q;ready=undo(r);}
    else if(r)forget();                                // 앞 공유는 넣은 채로 둔다 — 같은 대화에 이어 붙이려는 것일 수 있다
    ready=ready.then(tally);
    if(typeof word==='string'&&!finding)find(word);
    else if(!finding&&history.state&&history.state.wdShare)try{history.replaceState(null,'');}catch(e){}
  }
  function byBack(){try{return performance.getEntriesByType('navigation')[0].type==='back_forward';}catch(e){return false;}}
  start(byBack());
  window.addEventListener('pageshow',function(e){if(e.persisted)start(true);});
  window.addEventListener('wdnative',function(){draw(false);});
})();
