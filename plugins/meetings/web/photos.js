/* 찍은 사진(이슈 #20792) — 사진과 글 견주기, 글 고치기, 다른 회의록으로 옮기기, 복사, 이슈로. `photo_page.py` 의 표식(`data-act`·`data-ph`·`data-n`)이
   누르는 자리이고, 글과 키의 정본은 `specs/2027-01-01-photo-note-20792-mockups/decisions.md` 3·4·9절이다. `web/photoadd.js` 뒤에 싣고 도우미와 누름을 거기서
   빌린다. 듣개는 문서에 한 벌이라 카드가 갈려도 산다.
   - 견주기(`dialog.ph-cmp`)와 옮기기(`dialog.ph-mv`)는 초점을 가두고, 닫히면 연 자리로 돌린다. 폰의 뒤로는 `wdBack` 이 창 하나를 닫는다. 어느 길로
     닫혀도(단추, Esc, 뒤로) 뒷일은 `close` 사건 하나가 한다.
   - 창이 열린 동안은 `data-fresh-hold` 를 달아 화면이 스스로 다시 받지 않는다(web/fresh.js, 「정리 중」 회의록의 30초 갱신).
   - 저장은 고치기 시작한 글의 지문(`was`)을 함께 보낸다. 그새 글이 바뀌었으면 서버가 안 적고, 친 글은 초안에 둔 채 「지금 글 보기」가 선다.
   - 쓰던 글은 치는 대로 `wdKeep` 의 `photo:<묶음>:<번호>` 에 남는다. 스스로 버리거나 저장될 때만 지운다 — 뒤로 닫거나 새로 고친 것은 버린 것이 아니다.
   - 옮기는 중인 사진이 있으면 5초마다 카드를 받되, 창이 열렸거나 카드의 글을 긁는 중이거나 방금 눌렀으면 갈지 않는다. 받는 사이에 바뀔 수 있어
     갈기 직전에 본다. 열린 견주기는 받은 것으로 제 글만 새로 한다.
   - 폼은 스크립트 없이도 된다. 여기서 받는 까닭은 진 까닭을 그 자리에 보이려는 것이다. */
(function(){
  var W=window,D=document,U=W.wdPhotoKit;
  if(W.wdPhotos||!U)return;
  var all=U.all,ask=U.ask,base=U.base,esc=U.esc,go=U.go,here=U.here,icon=U.icon,lock=U.lock,locked=U.locked,one=U.one,post=U.post,root=U.root,say=U.say,touch=U.touch;

  /* ── 순수 함수 ── 표식은 `photos.py` 의 `UNREAD`·`_GUESS_RE` 와 같다. 보드에 적힌 `(?)` 와 `[못 읽음]` 은 여느 글자다 */
  var GAP='[[못 읽음]]',GUESS=/\[\[\?([^\[\]\n]+)\]\]/g;
  function marks(s){return [s.split(GAP).length-1,(s.match(GUESS)||[]).length];}
  function plain(s){return s.split(GAP).join('(못 읽음)').replace(GUESS,'$1(?)');}
  /* i 번째(0부터) 못 읽은 곳의 [처음, 끝]. 고치던 글이라 앞의 것이 채워져 그만큼 없으면 마지막 것, 하나도 없으면 null */
  function spot(s,i){
    var at=-1,k;
    for(k=0;k<=i;k++){
      var next=s.indexOf(GAP,at<0?0:at+GAP.length);
      if(next<0)break;
      at=next;
    }
    return at<0?null:[at,at+GAP.length];
  }
  /* `photo_page.words_html` 과 같은 글자를 낸다 — 저장한 글을 서버의 답을 안 기다리고 보인다 */
  function html(s,ph,n){
    var i=0;
    return esc(s).split(GAP).map(function(x){return x.replace(GUESS,'<span class="ph-q">$1(?)</span>');}).reduce(function(a,b){
      return a+'<button type="button" class="ph-gap" data-act="gap" data-ph="'+ph+'" data-n="'+n+'" data-i="'+(i++)+'" aria-label="못 읽음, 눌러서 적기">못 읽음</button>'+b;
    });
  }
  function count(s){var m=marks(s);return [m[0]?'못 읽은 곳 '+m[0]:'',m[1]?'헷갈린 곳 '+m[1]:''].filter(Boolean).join(' · ');}

  /* ── 도우미 ── */
  function K(){return W.esqFeel.K;}
  function desk(){return W.matchMedia('(min-width:768px) and (pointer:fine)').matches;}      /* `web/photos.css` 의 넓은 꼴과 같은 질의 */
  function calm(){return W.esqFeel.still();}
  function keep(){return W.wdKeep||{get:function(){return null;},set:function(){return false;},del:function(){},own:function(){},line:null};}

  /* ── 카드에서 읽기 ── */
  function items(r){
    return all('.ph-one',r).map(function(o){
      var raw=one('[data-raw]',o),tx=one('.ph-in>.ph-tx',o),st=one('.ph-st',o);
      return {ph:o.dataset.ph,n:o.dataset.n,at:o.dataset.at,read:o.dataset.read,edited:o.hasAttribute('data-edited'),sum:o.dataset.sum||'',
              text:raw?raw.textContent:'',say:raw||!tx?'':tx.textContent,state:st?(st.lastChild.textContent||''):''};
    });
  }
  function parse(s){return new DOMParser().parseFromString(s,'text/html').getElementById('photos');}
  function fetchCard(ph){
    var c=new AbortController(),t=setTimeout(function(){c.abort();},30000);
    return fetch(base()+'/photos/'+ph+'/card',{credentials:'same-origin',cache:'no-store',signal:c.signal}).then(function(r){return r.ok?r.text():'';}).then(parse)
      .catch(function(){return null;}).then(function(card){clearTimeout(t);return card;});
  }
  /* 누른 자리 — 카드가 갈려도 다시 찾게 요소가 아니라 표식으로 든다 */
  function keyOf(b){return {act:b.dataset.act,ph:b.dataset.ph,n:b.dataset.n,i:b.dataset.i,thumb:b.classList.contains('ph-thm')};}
  function find(k){
    function q(act,more){return '[data-act="'+act+'"][data-ph="'+k.ph+'"]'+(k.n?'[data-n="'+k.n+'"]':'')+(more||'');}
    var r=k.thumb?D:root()||D,skip=function(e){return !e.closest('dialog');};
    return all(q(k.act,k.i?'[data-i="'+k.i+'"]':''),r).filter(skip)[0]||all(q('cmp'),r).filter(skip)[0]||root();
  }
  function focusAt(k){var e=k&&find(k);if(e)e.focus({preventScroll:true});}

  /* ── 카드 새로 받기 ── */
  var timer=0,pressed=0,stale=false;
  D.addEventListener('pointerdown',function(e){if(e.target.closest&&e.target.closest('#photos'))pressed=Date.now();},true);
  function moving(){var r=root();return !!r&&!!one('[data-read=run]',r);}
  function open(d){return !!d&&d.open;}
  function busy(r){
    var s=W.getSelection&&W.getSelection();
    return open(cmp)||open(mv)||Date.now()-pressed<K().again||!!s&&!s.isCollapsed&&r.contains(s.anchorNode)||r.querySelector('[aria-disabled=true]')!==null;
  }
  function swap(card){
    var r=root(),a=D.activeElement,k;
    if(!r||busy(r))return false;
    if((card.dataset.mid||'')!==(r.dataset.mid||'')){      /* 그새 다른 창이 옮겼거나 저절로 붙었다 — 붙은 메모의 주소는 서버가 그 회의록으로 보낸다 */
      go(here());
      return true;
    }
    k=r.contains(a)&&a!==r&&a.dataset.act?keyOf(a):null;
    if(!card.isEqualNode(r)){r.replaceWith(card);U.decorate();if(k)focusAt(k);}
    stale=false;
    return true;
  }
  function pull(){
    var r=root(),o=r&&one('.ph-set',r),thumb=open(cmp)&&C.from.thumb,ph=thumb?cur().ph:o?o.dataset.ph:'';
    if(!ph){stale=false;return Promise.resolve();}
    return fetchCard(ph).then(function(card){
      if(card&&(thumb||!swap(card))){
        if(!thumb)stale=true;
        if(open(cmp)&&!C.ed&&!C.busy)renew(items(card));
      }
      arm();
    });
  }
  function arm(){
    clearTimeout(timer);timer=0;
    if(D.visibilityState==='visible'&&(moving()||stale||open(cmp)&&C.list.some(function(x){return x.read==='run';})))timer=setTimeout(pull,5000);
  }
  D.addEventListener('visibilitychange',function(){if(moving()&&D.visibilityState==='visible')pull();else arm();});
  function closed(k){
    focusAt(k);
    if(stale)pull();else arm();
  }

  /* ── 창 ── */
  function trap(d,e){
    var l=all('button,input,textarea,a[href]',d).filter(function(x){return !x.disabled&&x.tabIndex>=0&&x.getClientRects().length;}),a=D.activeElement,i=l.indexOf(a);
    if(!l.length)return;
    if(e.shiftKey?i>0:i>=0&&i<l.length-1||i<0&&d.contains(a)&&a!==d)return;
    e.preventDefault();l[e.shiftKey?l.length-1:0].focus();
  }
  function show(d){
    d.setAttribute('data-no-ptr','');      /* 당겨서 새로 읽기를 끈다(web/sheet.js) */
    d.setAttribute('data-fresh-hold','');
    d.showModal();
    if(W.wdBack)W.wdBack.modal(d);
  }
  /* 껍데기 밖의 폰에서는 자판이 화면을 줄이지 않고 덮는다 — 보이는 높이에 맞춘다 */
  function fit(e){
    var v=W.visualViewport,d=open(cmp)?cmp:open(mv)?mv:null,on=d&&v&&!desk()&&v.scale<1.01&&v.height<W.innerHeight-1;
    if(!d)return;
    d.style.setProperty('--ph-h',on?v.height+'px':'');d.style.setProperty('--ph-y',on?v.offsetTop+'px':'');
    if(d===cmp&&C.ed&&C.fresh&&e&&e.type==='resize')reach(C.ed.ta);      /* 자판이 올라오며 고른 자리를 덮었다 */
  }
  if(W.visualViewport)['resize','scroll'].forEach(function(t){W.visualViewport.addEventListener(t,fit);});

  /* ── 견주기 ── */
  var cmp=null,E={},C={list:[],i:0,ed:null,ask:null,busy:false,from:null,round:0},ZOOM=4,DBL=2,STEP=1.5;      /* 배율의 값은 `web/talkmedia.js` 와 같다 */
  function btn(act,label,cls,ic,tip){
    return '<button type="button" class="'+(cls||'btn sm ph-out')+'" data-do="'+act+'"'+(label&&!ic||cls!=='ph-ib'?'':' aria-label="'+label+'"')+(tip?' title="'+tip+'"':'')+'>'
      +(ic?icon(ic):'')+(cls==='ph-ib'?'':label)+'</button>';
  }
  function build(){
    cmp=D.createElement('dialog');cmp.className='ph-cmp';cmp.setAttribute('aria-label','사진과 글 견주기');
    cmp.innerHTML='<div class="ph-ct"><b class="ph-no" tabindex="-1"></b><span class="ph-m ph-sub" aria-live="polite"></span><span class="ph-sp"></span><span class="ph-zm">'
      +btn('out','작게','ph-ib','remove','작게 (-)')+btn('zone','100%','btn sm ph-txt','','원래 크기 (0)')+btn('in','크게','ph-ib','add','크게 (+)')+'</span>'
      +'<span class="ph-nav">'+btn('prev','앞 사진','ph-ib','chevron_left','앞 사진')+btn('next','다음 사진','ph-ib','chevron_right','다음 사진')+'</span>'
      +btn('x','닫기','ph-ib','close','닫기 (Esc)')+'</div>'
      +'<div class="ph-two"><div class="ph-big"><img alt="" draggable="false"></div><div class="ph-bx"><div class="ph-tb"></div></div></div>'
      +'<div class="ph-bar"><p class="ph-err" role="alert" hidden></p>'+btn('close','닫기')+'<span class="ph-m ph-key"></span><span class="ph-sp"></span>'
      +btn('again','다시 옮기기','','replay')+btn('edit','글 고치기','','edit')
      +btn('now','지금 글 보기')+btn('no','그만')+btn('save','저장','btn sm ph-cta')
      +'<b class="ph-qs"></b>'+btn('askno','그만')+btn('askyes','다시 옮기기','btn sm ph-cta')+'</div>';
    D.body.appendChild(cmp);
    all('[data-do]',cmp).forEach(function(b){E[b.dataset.do]=b;});
    ['no','sub','nav','big','bx','tb','bar','key','qs','err'].forEach(function(c){E['_'+c]=one('.ph-'+c,cmp);});
    E.img=one('img',E._big);
    cmp.addEventListener('click',function(e){
      var b=e.target.closest('[data-do],[data-act=gap]');
      if(e.target===cmp&&!inside(cmp,e)){esc1();return;}
      if(!b||locked(b))return;
      if(b.dataset.act)edit(+b.dataset.i);else DO[b.dataset.do]();
    });
    cmp.addEventListener('close',function(){
      C.ed=C.ask=null;C.busy=false;lock(E.now,false);P.clear();G=null;E.img.removeAttribute('src');E._tb.textContent='';cmp.removeAttribute('data-no-ptr');cmp.removeAttribute('data-fresh-hold');
      closed(C.from);
    });
    gestures();
  }
  /* 창의 상자 안을 눌렀나 — 창 안의 여백도 누른 자리가 창 자신이다 */
  function inside(d,e){var r=d.getBoundingClientRect();return e.clientX>=r.left&&e.clientX<=r.right&&e.clientY>=r.top&&e.clientY<=r.bottom;}
  function cur(){return C.list[C.i];}
  function look(list,i,from,card,gap){
    if(!list.length)return;
    if(!cmp)build();
    C.round++;C.list=list;C.i=i;C.from=from;C.ed=C.ask=null;C.can=card.hasAttribute('data-again');
    layout();turn(i);
    if(!cmp.open)show(cmp);
    fit();
    if(gap===undefined)E._no.focus();else edit(gap);
    arm();
  }
  /* 폭마다 자리가 다른 단추 — 넘기기는 폰에서 엄지가 닿는 아래 줄, 데스크톱에서 머리 줄이다. 폰의 아래 줄에는 넷이 안 들어 「다시 옮기기」가 글 끝에 선다 */
  function layout(){
    if(desk()){E.x.parentNode.insertBefore(E._nav,E.x);E._bar.insertBefore(E.again,E.edit);}
    else{E._bar.insertBefore(E._nav,E.edit);E._bx.appendChild(E.again);}
  }
  W.matchMedia('(min-width:768px) and (pointer:fine)').addEventListener('change',function(){if(open(cmp)){layout();paint();fit();}});
  function turn(i){
    var x=C.list[i],u=base()+'/photos/'+x.ph+'/'+x.n+'.jpg';
    C.i=i;Z={s:1,x:0,y:0};
    if(E.img.getAttribute('src')!==u)E.img.src=u;
    E.img.alt='사진 '+(i+1);E._bx.scrollTop=0;
    place(false);paint();
  }
  function step(d){
    var j=C.i+d;
    if(C.ed||C.ask||C.busy||j<0||j>=C.list.length){place(true);return false;}
    err('');turn(j);
    return true;
  }
  function err(why){E._err.textContent=why;E._err.hidden=!why;}
  /* 지금 상태로 단추와 글을 맞춘다. 단추는 새로 만들지 않는다 — 밀어 넘긴 직후의 누름이 사라진 단추에 떨어지지 않게 */
  function paint(){
    var x=cur(),ed=!!C.ed,q=!!C.ask,run=x.read==='run',done=x.read==='done',had=cmp.contains(D.activeElement),on,wide=desk();
    E._no.textContent='사진 '+(C.i+1)+' / '+C.list.length;
    E._sub.textContent=x.at+' · '+(done&&count(x.text)||(done&&x.edited?'사람이 고쳤다':x.state));
    E.prev.disabled=C.i<1||ed;E.next.disabled=C.i>=C.list.length-1||ed;
    if(!ed)E._tb.innerHTML=done?'<div class="ph-tx">'+html(x.text,x.ph,x.n)+'</div>':'<p class="ph-tx ph-m">'+esc(x.say)+'</p>';
    E.edit.lastChild.textContent=done?'글 고치기':'직접 적기';E.again.lastChild.textContent=x.read==='wait'?'글로 옮기기':'다시 옮기기';
    if(q){E._qs.textContent=C.ask.text;E.askyes.textContent=C.ask.yes;E.askno.textContent=C.ask.no;}
    on={again:!ed&&!q&&!run&&C.can,edit:!ed&&!q&&!run,close:!wide&&!ed&&!q,no:ed&&!q,now:ed&&!q&&!!C.ed.clash,save:ed&&!q,askno:q,askyes:q};
    Object.keys(on).forEach(function(k){E[k].hidden=!on[k];});
    E._qs.hidden=!q;E._nav.hidden=(ed||q)&&!wide;
    E._key.hidden=q||!wide;
    E._key.textContent=ed?'Ctrl+Enter 저장 · Esc 그만':(run?'':'E 고치기 · ')+'왼쪽 오른쪽 사진 넘기기 · + - 크기 · Esc 닫기';
    lock(E.save,C.busy);lock(E.again,C.busy);
    cmp.classList.toggle('ph-ed',ed);
    if(had)refocus();
  }
  /* 초점을 쥔 단추가 사라지거나 잠겼다 — 잠긴 단추에서는 글쇠가 안 온다 */
  function refocus(){var a=D.activeElement;if(open(cmp)&&(a===D.body||a.disabled||cmp.contains(a)&&!a.getClientRects().length))E._no.focus();}
  /* 창이 열린 동안 받은 카드 — 보고 있는 것들의 글만 새로 한다 */
  function renew(got){
    C.list.forEach(function(x,i){
      var y=got.filter(function(g){return g.ph===x.ph&&g.n===x.n;})[0];
      if(!y||y.read===x.read&&y.text===x.text)return;
      C.list[i]=y;if(i===C.i)paint();
    });
  }
  function question(text,yes,no,fn){
    C.ask={text:text,yes:yes,no:no,fn:fn};paint();E.askno.focus();
  }
  function unask(yes){
    var q=C.ask;C.ask=null;paint();
    if(yes)q.fn();else if(C.ed)C.ed.ta.focus();else E._no.focus();
  }

  /* ── 고치기 ── */
  function name(x){return 'photo:'+x.ph+':'+x.n;}
  /* `gap` 은 고를 못 읽은 곳이다(없으면 글 끝) */
  function edit(gap){
    var x=cur(),was=x.read==='done'?x.text:'',k=keep().get(name(x)),v=was,ta,at,ln=null;
    if(C.ed||C.busy||x.read==='run')return;
    ta=D.createElement('textarea');ta.setAttribute('aria-label','사진 '+(C.i+1)+'의 글');ta.spellcheck=false;
    if(k&&typeof k.v==='string'&&k.v!==was){
      v=k.v;
      if(keep().line)ln=keep().line(k.at,function(){ta.value=was;typed();if(!touch())ta.focus();},k.base!==undefined&&k.base!==was?'쓰는 사이 바뀌었다':'');
    }
    ta.value=v;
    C.ed={ta:ta,was:was,sum:x.sum,line:ln,x:x};err('');paint();
    E._tb.textContent='';if(ln)E._tb.appendChild(ln);E._tb.appendChild(ta);
    ta.addEventListener('input',typed);
    at=gap>=0?spot(v,gap):null;
    ta.setSelectionRange(at?at[0]:v.length,at?at[1]:v.length);
    ta.focus();reach(ta);C.fresh=true;       /* 아직 안 쳤다 — 칠 때 값을 갈면 브라우저의 되돌리기가 끊긴다 */
  }
  /* 고른 자리가 보이게 굴린다 — 브라우저는 칠 때만 그렇게 한다. 그 자리까지만 담아 높이를 잰다 */
  function reach(ta){
    var v=ta.value,a=ta.selectionStart,b=ta.selectionEnd,h;
    ta.value=v.slice(0,b);h=ta.scrollHeight;ta.value=v;ta.setSelectionRange(a,b);
    ta.scrollTop=h>ta.clientHeight?h-ta.clientHeight/2:0;
  }
  function changed(){return !!C.ed&&C.ed.ta.value!==C.ed.was;}
  function typed(){
    var d=C.ed;
    if(!d)return;
    C.fresh=false;
    if(changed())keep().own(d.ta,keep().set(name(d.x),d.ta.value,d.was));
    else{keep().del(name(d.x));keep().own(d.ta,true);if(d.line){d.line.remove();d.line=null;}}
  }
  function leave(){C.ed=null;C.busy=false;err('');paint();E.edit.focus();}
  function quit(){
    var d=C.ed;
    if(C.busy)return;
    function out(){leave();if(d.clash)pull();}      /* 저장이 부딪친 뒤다 — 그새 바뀐 글을 받아 보여 준다 */
    if(!changed()){out();return;}
    question('고친 글을 버릴까','버리기','계속 고치기',function(){keep().del(name(d.x));out();});
  }
  function save(){
    var d=C.ed,x=d&&d.x,v;
    if(!d||C.busy||C.ask)return;
    if(!changed()){leave();return;}
    v=d.ta.value;C.busy=true;d.ta.readOnly=true;err('');lock(E.save,true);
    var body=v?{n:x.n,words:v}:{n:x.n,empty:'1'};
    if(d.sum)body.was=d.sum;
    post(x.ph,'text',body).then(function(j){
      if(j.ok){
        var k=keep().get(name(x));
        if(k&&k.v===v)keep().del(name(x));      /* 그새 다시 열고 더 친 초안은 둔다 */
        landed(d,v,j.sum);stale=true;
        if(C.ed===d)leave();else if(!open(cmp))pull();else if(!C.ed&&!C.ask&&!C.busy)paint();
        return;
      }
      if(j.word==='changed'){stale=true;if(C.ed!==d)pull();}
      if(C.ed!==d){if(W.wdFresh&&W.wdFresh.toast)W.wdFresh.toast('저장하지 못했다. 적은 글은 글 고치기를 누르면 그대로 있다');return;}      /* 그새 닫았다 */
      C.busy=false;d.ta.readOnly=false;lock(E.save,false);
      if(j.word==='changed'){d.clash=true;paint();}
      err('저장하지 못했다. 적은 글은 이 화면에 그대로 있다. '+j.why);
      d.ta.focus();
    });
  }
  /* 저장이 적혔다 — 보던 목록을 맞춘다. 닫았다 다시 열어 같은 글에서 고치기 시작한 칸은 방금 적힌 글 위에 선 것으로 친다(제 저장과 안 부딪치게) */
  function landed(d,v,sum){
    var key=name(d.x),e=C.ed;
    C.list.concat(d.x).forEach(function(y){if(name(y)===key){y.text=v;y.sum=sum;y.read='done';y.edited=true;}});
    if(e&&e!==d&&name(e.x)===key&&e.sum===d.sum){e.sum=sum;e.was=v;}
  }
  /* 그새 바뀐 글을 받는다. 친 글은 초안에 남겨 「글 고치기」가 되살린다 — 못 남기면 바꾸지 않는다 */
  function now(){
    var d=C.ed,x=d&&d.x,v,k,round=C.round;
    if(!d||C.busy||C.ask)return;
    v=d.ta.value;
    if(changed()&&v){
      keep().set(name(x),v,d.was);k=keep().get(name(x));
      if(!k||k.v!==v){err('적은 글을 담아 두지 못해 바꾸지 않았다. 글을 복사해 둔다');return;}
    }
    C.busy=true;lock(E.now,true);
    fetchCard(x.ph).then(function(card){
      var y=card&&items(card).filter(function(g){return name(g)===name(x);})[0];
      if(round!==C.round||C.ed!==d)return;
      C.busy=false;lock(E.now,false);
      if(!y){err('지금 관제소에 안 닿는다');return;}
      C.list[C.i]=y;leave();err('적은 글은 글 고치기를 누르면 그대로 있다');
    });
  }
  function redo(force){
    var x=cur(),round=C.round;
    if(C.busy)return;
    if(x.edited&&!force){question('다시 옮기면 고친 글이 사라진다','다시 옮기기','그만',function(){redo(true);});return;}
    C.busy=true;err('');lock(E.again,true);
    post(x.ph,'again',force?{n:x.n,force:'1'}:{n:x.n}).then(function(j){
      if(round!==C.round||!open(cmp)||name(cur())!==name(x)){pull();return;}      /* 그새 창을 닫았거나 다시 열었다 — 지금 보는 사진의 답이 아니다 */
      C.busy=false;
      if(j.word==='edited'&&!force){x.edited=true;redo();return;}      /* 다른 창에서 고쳤다 */
      if(!j.ok){paint();err(j.why);return;}
      x.read='run';x.text=x.say='';x.edited=false;x.state='글로 옮기는 중';stale=true;
      paint();arm();
    });
  }
  function shut(){if(open(cmp))cmp.close();}
  /* 한 층 물러선다 — 물음, 고치기, 창 차례 */
  function esc1(){if(C.ask)unask(false);else if(C.ed)quit();else shut();}
  var DO={x:function(){if(C.ask)unask(false);if(changed()&&!C.busy)quit();else shut();},close:shut,prev:function(){step(-1);},next:function(){step(1);},out:function(){zoom(Z.s/STEP,null,true);},in:function(){zoom(Z.s*STEP,null,true);},
          zone:function(){zoom(1,null,true);},edit:function(){edit();},again:function(){redo();},no:quit,now:now,save:save,askno:function(){unask(false);},askyes:function(){unask(true);}};

  /* ── 크기와 넘기기 ── */
  var Z={s:1,x:0,y:0},P=new Map(),G=null,tap=0,spotAt=null;
  function place(smooth,dx){
    E.img.style.transition=smooth&&!calm()?'transform var(--t-med) var(--ease-std)':'none';
    E.img.style.transform='translate('+(Z.x+(dx||0))+'px,'+Z.y+'px) scale('+Z.s+')';
    E.zone.textContent=Math.round(Z.s*100)+'%';
    E.out.disabled=Z.s<=1;E.in.disabled=Z.s>=ZOOM;
    refocus();
    E._big.classList.toggle('ph-z',Z.s>1);
  }
  /* 배율을 바꿔도 `at`(화면의 점, 없으면 가운데) 아래의 자리는 그대로다 */
  function zoom(s,at,smooth){
    var r=E._big.getBoundingClientRect(),k,px=at?at.x-r.left-r.width/2:0,py=at?at.y-r.top-r.height/2:0;
    s=Math.max(1,Math.min(ZOOM,s));k=s/Z.s;
    Z=s<=1.001?{s:1,x:0,y:0}:{s:s,x:px-k*(px-Z.x),y:py-k*(py-Z.y)};
    bound();place(smooth);
  }
  /* 키운 사진이 창을 벗어나 빈칸을 내지 않게 */
  function bound(){
    var mx=Math.max(0,(E.img.offsetWidth*Z.s-E._big.clientWidth)/2),my=Math.max(0,(E.img.offsetHeight*Z.s-E._big.clientHeight)/2);
    Z.x=Math.max(-mx,Math.min(mx,Z.x));Z.y=Math.max(-my,Math.min(my,Z.y));
  }
  function two(){var l=Array.from(P.values());return {d:Math.hypot(l[0].x-l[1].x,l[0].y-l[1].y)||1,c:{x:(l[0].x+l[1].x)/2,y:(l[0].y+l[1].y)/2}};}
  function start(p,finger){G={x:p.x,y:p.y,ox:Z.x,oy:Z.y,axis:'',pts:[[p.x,performance.now()]],tap:true,finger:finger};}
  function gestures(){
    var b=E._big;
    b.addEventListener('pointerdown',function(e){
      if(e.button||P.size>1)return;
      P.set(e.pointerId,{x:e.clientX,y:e.clientY});
      try{b.setPointerCapture(e.pointerId);}catch(_){}
      if(P.size===2){G=two();G.s=Z.s;}else start({x:e.clientX,y:e.clientY},e.pointerType!=='mouse');
    });
    b.addEventListener('pointermove',function(e){
      var p=P.get(e.pointerId),dx,dy,t;
      if(!p||!G)return;
      p.x=e.clientX;p.y=e.clientY;
      if(P.size===2){if(G.s){t=two();zoom(G.s*t.d/G.d,t.c,false);}return;}
      dx=p.x-G.x;dy=p.y-G.y;
      G.pts.push([p.x,performance.now()]);if(G.pts.length>5)G.pts.shift();
      if(!G.axis&&Math.hypot(dx,dy)>K().slop){G.axis=Math.abs(dx)>Math.abs(dy)?'x':'y';G.tap=false;}
      if(!G.axis)return;
      if(Z.s>1){Z.x=G.ox+dx;Z.y=G.oy+dy;bound();place(false);}
      else if(G.axis==='x'&&G.finger&&!C.ed&&!C.ask)place(false,dx);
    });
    function off(e){      /* 손가락 하나를 거둔다 → 끝난 한 손가락 손짓, 아니면 null */
      var g=G;
      if(!P.delete(e.pointerId))return null;
      if(P.size){start(Array.from(P.values())[0],true);G.tap=false;return null;}      /* 두 손가락 가운데 하나를 뗐다 — 남은 손가락이 이어 끈다 */
      G=null;
      return g&&!g.s?g:null;
    }
    function cancel(e){if(off(e))place(true);}      /* 브라우저가 손짓을 가져갔다 — 넘기지 않고 제자리로 */
    function up(e){
      var p=P.get(e.pointerId),g=off(e),dx,sec,v,l;
      if(!g)return;
      if(g.tap){
        var now=Date.now(),near=spotAt&&Math.hypot(p.x-spotAt.x,p.y-spotAt.y)<K().gkDblNear;
        if(now-tap<K().gkDbl&&near){tap=0;zoom(Z.s>1?1:DBL,p,true);}else{tap=now;spotAt=p;}
        return;
      }
      if(Z.s>1||g.axis!=='x'||!g.finger)return;
      dx=p.x-g.x;l=g.pts;sec=Math.max(1,performance.now()-l[0][1])/1000;v=(p.x-l[0][0])/sec;
      if((Math.abs(dx)>b.clientWidth*K().swipe||Math.abs(v)>K().flingV&&Math.abs(dx)>K().flingMin&&v*dx>0)&&step(dx<0?1:-1))W.esqFeel.buzz();
      else place(true);
    }
    b.addEventListener('pointerup',up);b.addEventListener('pointercancel',cancel);
    b.addEventListener('wheel',function(e){
      e.preventDefault();
      zoom(Z.s*Math.exp(-(e.deltaMode===1?e.deltaY*16:e.deltaY)*0.002),{x:e.clientX,y:e.clientY},false);
    },{passive:false});
  }

  /* ── 견주기의 글쇠 ── 창 잡기 단계라 뒤 화면이 움직이지 않는다. `?` 는 키 층이 받아 이 창의 키를 보인다. 위에 뜬 다른 창의 것은 두고 비킨다 */
  W.addEventListener('keydown',function(e){
    var B=W._kb0,c,t=e.target;
    if(!open(cmp)||!B||t!==D.body&&!(t.closest&&cmp.contains(t)))return;
    if(e.key==='Tab'){trap(cmp,e);e.stopPropagation();return;}
    if(e.key==='Escape'){if(B.takeEsc(e)){esc1();if(!open(cmp))B.giveBack(cmp,find(C.from),root());}e.stopPropagation();return;}
    if(C.ed){
      if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)&&!e.isComposing){e.preventDefault();save();}
      e.stopPropagation();return;
    }
    if(!e.ctrlKey&&!e.metaKey&&!e.altKey&&!e.isComposing&&!C.ask){
      c=B.ch(e);
      if(e.shiftKey&&e.key==='?')return;
      if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();step(e.key==='ArrowLeft'?-1:1);}
      else if(c==='+'||c==='='||e.code==='NumpadAdd')DO.in();
      else if(c==='-'||e.code==='NumpadSubtract')DO.out();
      else if(c==='0')DO.zone();
      else if(c==='e'&&!e.repeat){e.preventDefault();edit();}
    }
    e.stopPropagation();
  },true);

  /* ── 옮기기 ── */
  var mv=null,M={ph:'',from:null,seq:0,wait:0,busy:false};
  function mvBuild(){
    mv=D.createElement('dialog');mv.className='ph-mv';mv.setAttribute('aria-labelledby','ph-mv-t');
    mv.innerHTML='<h2 id="ph-mv-t" tabindex="-1">어느 회의록에 붙일까</h2><p class="ph-m"></p><label class="ph-fnd">'+icon('search')
      +'<input type="search" aria-label="회의록 찾기" placeholder="회의 제목이나 날짜" autocomplete="off"></label><div class="ph-rows"></div><p class="ph-err" role="alert" hidden></p>'
      +'<div class="ph-sf"><button type="button" class="btn sm ph-out" data-to="">'+icon('sticky_note_2')+'메모로 떼기</button><button type="button" class="btn sm ph-out" data-no>그만</button></div>';
    D.body.appendChild(mv);
    one('input',mv).addEventListener('input',function(){clearTimeout(M.wait);M.wait=setTimeout(near,K().findWait);});
    mv.addEventListener('click',function(e){
      var b=e.target.closest('button');
      if(e.target===mv&&!inside(mv,e)||b&&b.hasAttribute('data-no')){mv.close();return;}
      if(b&&!locked(b)&&b.dataset.to!==undefined)move(b);
    });
    mv.addEventListener('keydown',mvKey);
    mv.addEventListener('close',function(){clearTimeout(M.wait);M.seq++;mv.removeAttribute('data-no-ptr');mv.removeAttribute('data-fresh-hold');closed(M.from);});
  }
  function mvKey(e){
    var l=all('.ph-rows button:not([aria-disabled=true])',mv),i=l.indexOf(D.activeElement),q=one('input',mv),d=e.key==='ArrowDown'?1:e.key==='ArrowUp'?-1:0;
    if(e.key==='Tab')trap(mv,e);
    else if(e.key==='Escape'){if(W._kb0.takeEsc(e))mv.close();}
    else if((d>0||e.key==='Enter'&&!e.isComposing)&&D.activeElement===q&&l.length){e.preventDefault();l[0].focus();}      /* 찾기 칸의 Enter 는 첫 줄로 가기만 한다 — 안 보고 옮기지 않게 */
    else if(d&&i>=0){e.preventDefault();(l[i+d]||(d<0?q:l[i])).focus();}
    e.stopPropagation();
  }
  function mvOpen(b){
    var ph=b.dataset.ph,r=root(),n=all('.ph-one[data-ph="'+ph+'"]',r||D).length;
    if(!mv)mvBuild();
    M.ph=ph;M.from=keyOf(b);M.busy=false;
    one('p',mv).textContent='사진 '+n+'장을 함께 옮긴다. 고친 글도 따라간다. 찍은 때와 가까운 것부터다.';
    one('[data-to=""]',mv).hidden=!(r&&r.dataset.mid);
    one('input',mv).value='';one('.ph-rows',mv).innerHTML='<p class="ph-m">찾는 중</p>';mvErr('');
    show(mv);fit();
    if(touch())one('h2',mv).focus();else one('input',mv).focus();      /* 폰에서는 자판이 목록을 덮는다 */
    near();
  }
  function mvErr(why){var p=one('.ph-err',mv);p.textContent=why;p.hidden=!why;}
  function near(){
    var seq=++M.seq,q=one('input',mv).value.trim(),box=one('.ph-rows',mv);
    ask('/photos/near?id='+M.ph+'&q='+encodeURIComponent(q)).then(function(j){
      if(seq!==M.seq||!open(mv)||M.busy)return;
      var had=box.contains(D.activeElement);
      box.innerHTML=!j.ok?'<p class="ph-m">'+esc(j.why)+'</p>':!j.rows.length?'<p class="ph-m">'+(q?'「'+esc(q)+'」에 맞는 회의록이 없다':'붙일 회의록이 없다')+'</p>'
        :j.rows.map(function(r){
          return '<button type="button" class="jn-l ph-cand" data-to="'+esc(r.mid)+'"'+(r.here?' aria-disabled="true"':'')+'>'+icon('mic')+'<span><b>'+esc(r.title)+'</b><span class="jn-m">'+esc(r.line)+'</span></span>'
            +icon(r.here?'check':'chevron_right')+'</button>';
        }).join('');
      if(had)one(touch()?'h2':'input',mv).focus();
    });
  }
  function move(b){
    var ph=M.ph;
    if(M.busy)return;
    M.busy=true;mvErr('');b.setAttribute('aria-busy','true');all('.ph-rows button',mv).forEach(function(x){if(x!==b)x.classList.add('ph-dim');});
    post(ph,'move',{to:b.dataset.to}).then(function(j){
      M.busy=false;b.removeAttribute('aria-busy');all('.ph-dim',mv).forEach(function(x){x.classList.remove('ph-dim');});
      if(!j.ok){mvErr(j.why);near();return;}      /* 그새 목록이 달라졌을 수 있다 */
      /* 메모에서 붙였으면 그 회의록으로 간다. 회의록에서 보냈으면 보던 회의록에 남고 간 곳은 줄이 가리킨다 */
      var to=root()&&root().dataset.mid?here()+'#photos':j.go,list=U.moved().filter(function(m){return m.ph!==ph;});
      list.push({ph:ph,line:j.line,go:j.go,back:j.back});
      U.stash(to.split('#')[0],list);
      if(open(mv))mv.close();
      go(to);
    });
  }

  /* ── 복사, 이슈 ── */
  function copy(b){
    var o=b.closest('.ph-one'),raw=one('[data-raw]',o),w=b.lastChild,was='글 복사';
    function tell(s){w.textContent=s;clearTimeout(b.__t);b.__t=setTimeout(function(){w.textContent=was;},1500);}
    function pick(){
      var r=D.createRange(),s=W.getSelection();
      r.selectNodeContents(one('.ph-tx',o));s.removeAllRanges();s.addRange(r);tell('복사하지 못해 골라 뒀다');
    }
    try{navigator.clipboard.writeText(plain(raw.textContent)).then(function(){tell('복사했다');},pick);}catch(_){pick();}
  }
  /* 새 이슈 창에 글(서버의 씨앗)과 사진을 채운다. 사진을 먼저 받는다 — 창이 선 뒤에 못 받으면 사진이 빠진 줄 모르고 만든다 */
  function issue(b){
    var ph=b.dataset.ph,l=items(root()).filter(function(x){return x.ph===ph;}),line=b.closest('.ph-foot'),S=W.wdSecWin;
    if(locked(b))return;
    lock(b,true);say(line,'');
    Promise.all(l.map(function(x,i){
      return fetch(base()+'/photos/'+x.ph+'/'+x.n+'.jpg',{credentials:'same-origin'}).then(function(r){if(!r.ok)throw 0;return r.blob();})
        .then(function(d){return new File([d],'photo-'+x.at.replace(':','')+'-'+(i+1)+'.jpg',{type:'image/jpeg'});});
    })).then(function(fs){
      lock(b,false);
      if(!S||!S.newIssue||!S.newIssue({q:'seed=p-'+ph,files:fs,origin:b}))throw 0;
    }).catch(function(){lock(b,false);say(line,'사진을 받지 못해 새 이슈 창을 열지 않았다. 다시 누른다');});
  }
  /* ── 누름 ── */
  var ACT={copy:copy,issue:issue,move:mvOpen,
    cmp:function(b){
      var k=keyOf(b),l=root()&&!k.thumb?items(root()):[],i;
      if(l.length){for(i=0;i<l.length&&!(l[i].ph===k.ph&&l[i].n===k.n);)i++;look(l,i%l.length,k,root());return;}
      /* 머리의 물음에 선 작은 사진 — 이 화면에 글이 없다 */
      if(locked(b))return;
      lock(b,true);
      fetchCard(k.ph).then(function(card){
        var got=card?items(card).filter(function(x){return x.ph===k.ph;}):[];
        lock(b,false);
        if(!got.length){location.href=b.href;return;}
        look(got,0,k,card);
      });
    },
    edit:function(b){at(b);},gap:function(b){at(b,+b.dataset.i);}};
  function at(b,gap){
    var k=keyOf(b),l=items(root()),i=0;
    while(i<l.length-1&&!(l[i].ph===k.ph&&l[i].n===k.n))i++;
    look(l,i,k,root(),gap===undefined?-1:gap);
  }
  /* 누르면 끝나는 폼 — 진 까닭을 그 자리에 보이고 단추를 되살린다. 지우기의 물음(`onsubmit`)에서 그만뒀으면 이미 막혀 있다 */
  D.addEventListener('submit',function(e){
    var f=e.target,b=e.submitter||one('button',f),m=/\/photos\/([0-9a-f]{32})\/(\w+)$/.exec(String(f.getAttribute('action')||'').split('?')[0]),o={},at;
    if(!m||e.defaultPrevented)return;
    e.preventDefault();
    if(locked(b))return;
    new FormData(f).forEach(function(v,k){if(k!=='page')o[k]=v;});
    at=f.closest('.jn-2,.ph-acts')||f;
    lock(b,true);say(at,'');
    ask('/photos/'+m[1]+'/'+m[2],o).then(function(j){
      if(!j.ok){lock(b,false);say(at,j.why);return;}
      if(m[2]==='again'){lock(b,false);pressed=0;pull();return;}      /* 방금 누른 것이 이 단추다 — 바뀐 카드를 5초 미루지 않는다 */
      /* 「아니다」로 다른 회의록에 붙었으면 다시 선 화면에 간 곳을 적는다 — 되돌릴 앞자리가 없어 단추는 없다 */
      if(m[2]==='no'&&j.line)U.stash(j.go,U.moved().filter(function(x){return x.ph!==m[1];}).concat({ph:m[1],line:j.line,go:j.there}));
      go(j.go);
    });
  });

  W.wdPhotos={pure:{marks:marks,plain:plain,spot:spot,html:html,count:count}};
  Object.keys(ACT).forEach(function(k){U.ACT[k]=ACT[k];});
  if(D.readyState==='loading')D.addEventListener('DOMContentLoaded',arm);else arm();
})();
