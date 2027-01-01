/* 살펴보고 만들기(`make_page.py`, 이슈 #20897 판 2). 아이디어 목록도 이 파일을 실어 `seatWords` 와 `soon` 을 쓴다 — 뿌리 `#im` 이 없으면 화면 몫은 안 돈다.
   - 몸통은 서버가 그린다. 답마다 통째로 오는 것을 건 번호로 짝지어 바뀐 건만 간다. 고치는 중이거나 아직 못 담은 글이 있는 건은 저장소 칸과 상태 줄만 간다.
   - 못 담은 글(`pend`)은 치는 대로 `wdKeep` 의 `idea-make:<묶음>:<건>` 에도 남고, 서버가 받았을 때만 지운다.
   - 만들 때와 글을 다시 쓸 때 보내는 `see` 는 답의 `data-see` 가 아니라, 답의 글이 화면에 떠 있는 글과 모두 같을 때만 받아 둔 값이다(`S.see`). 사람이 못 읽은 글로 이슈가
     생기지 않는다.
   - 누름은 하나씩 나가고, 누름 앞에 부른 조각의 답은 버린다(옛 글이다). */
(function(){
  "use strict";
  // 누르기 전의 말 — 서버의 `make_page.words` 와 한 글자도 다르지 않아야 한다(tests/test_make_js.py 가 같은 표로 잰다).
  // room={state,free,until} 은 `/thoughts/make/room` 의 답, n 은 생길 이슈, first 는 처음 묶음의 건수, norepo 는 그 가운데 저장소를 안 고른 건.
  function seatWords(room,n,first,norepo){
    if(!n) return {seg:"이슈로 만들 것이 없다",foot:"이슈로 만들 것이 없다"};
    var m=n-norepo,head="이슈 "+n+"건",made=head+"이 생긴다. ",state=room.state;
    if(first!==1&&state==="off") return {seg:head+" · 세션은 안 뜬다",foot:made+"이 관제소는 세션을 저절로 띄우지 않는다. 만들기만 된다"};
    if(!m) return {seg:head+" · 세션은 안 뜬다",foot:made+"저장소를 골라야 세션이 뜬다"};
    var now=first===1?m:state==="ok"||state==="stop"?Math.min(m,room.free):0,later=m-now,seg,foot;
    if(!later){ seg="세션 "+m; foot="세션 "+m+"개가 지금 뜬다"; }
    else if(state==="acct"){ seg="세션 "+m+" · 여유가 돌아오면"; foot="세션 "+m+"개는 계정 여유가 "+(room.until?"돌아오는 "+room.until+" 뒤에 뜬다":"돌아오면 뜬다"); }
    else if(state==="unknown"){ seg="세션 "+m+" · 차례대로"; foot="세션 "+m+"개가 차례대로 뜬다. 지금 몇 개가 뜨는지는 알 수 없다"; }
    else{
      seg="세션 지금 "+now+", 나중 "+later;
      if(state==="stop") foot=now?"세션은 지금 "+now+"개가 뜬다. 나머지 "+later+"개는 처리량 단계를 풀면 뜬다":"세션 "+m+"개는 처리량 단계를 풀면 뜬다";
      else foot=now?"세션은 지금 "+now+"개, "+later+"개는 자리가 나면 뜬다":"세션 "+m+"개는 자리가 나면 뜬다";
    }
    return {seg:head+" · "+seg,foot:made+foot+(norepo?". "+norepo+"건은 저장소가 없어 안 뜬다":"")};
  }

  var W=window,D=document,K={ask:2000,first:700,save:1000,again:600,note:4000,cap:20000};

  /* ── 순수 함수 ── */
  /* k 번째로 헛물었을 때 다음까지 — 0초에 선 채 안 지워지는 것이 몇 시간 갈 수 있다 */
  function pause(k){return k<=0?1000:Math.min(60000,2500*Math.pow(2,Math.min(k,5)));}
  function fresh(st,m){return !st.busy&&st.m===m;}
  /* `keepalive` 로 보낼 수 있나 — 한 쪽이 함께 보내는 몸통은 64KB 까지다. 폼 글자로 재지 않고 글의 바이트로 재 여유를 둔다 */
  function small(s){for(var i=0,n=0;i<s.length;i++){n+=s.charCodeAt(i)<128?1:3;if(n>63000)return false;}return true;}
  function norm(t){return String(t||'').split(/\s+/).filter(Boolean).join(' ');}
  /* 기기에 남은 글을 어찌하나. `sent` 는 이 기기가 마지막으로 보낸 글이다 — 답을 못 받고 떠났으면 서버의 글이 남의 것이 아니라 제 앞 글일 수 있다 */
  function draft(e,now){
    var v=e.v;
    if(!now)return 'shut';
    if(norm(v.t)===norm(now.t)&&v.b===now.b)return 'drop';
    return e.base===now.sum||v.sent&&norm(v.sent.t)===norm(now.t)&&v.sent.b===now.b?'send':'ask';
  }
  function esc(t){return String(t).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  /* 서버의 `make_page._text` 와 같은 꼴 */
  function lines(body){
    return esc(body).split('(녹음 확인)').join('<mark>(녹음 확인)</mark>').split('\n').map(function(l){
      return l.slice(0,2)==='- '?'<span class="im-li">'+l.slice(2)+'</span>':'<span class="im-ln">'+l+'</span>';}).join('');
  }

  function all(q,el){return Array.prototype.slice.call((el||D).querySelectorAll(q));}
  function one(q,el){return (el||D).querySelector(q);}
  function icon(n){return '<span class="msr" aria-hidden="true">'+n+'</span>';}
  function visible(){return D.visibilityState==='visible';}
  function parse(html){var t=D.createElement('template');t.innerHTML=html;return t.content;}

  /* 답 하나 — 폼이면 POST, 없으면 조각. 로그인 화면으로 밀려났거나 읽을 수 없는 답은 던진다. `{code, j}` 나 `{code, html}` */
  function call(url,form,quick){
    var ctl=W.AbortController&&!quick?new AbortController():null,t=ctl?setTimeout(function(){ctl.abort();},K.cap):0,o={credentials:'same-origin',cache:'no-store'},body;
    if(ctl)o.signal=ctl.signal;
    if(form){body=new URLSearchParams();Object.keys(form).forEach(function(k){if(form[k]!==undefined&&form[k]!=='')body.append(k,form[k]);});o.method='POST';o.body=body;if(quick)o.keepalive=small(body.toString());}
    return fetch(url,o).then(function(x){
      if(W.wdKeep&&W.wdKeep.pure.away(x.url))throw new Error('away');
      return x.text().then(function(s){return form?{code:x.status,j:JSON.parse(s)}:{code:x.status,html:s};});
    }).then(function(r){clearTimeout(t);return r;},function(e){clearTimeout(t);throw e;});
  }

  /* ── 지우기까지의 줄(`make_page.strip`) ── `host` 안의 `.im-soon` 을 모두 맡는다. 초를 세고, 0이 되면 다시 묻고(안 지워졌으면 점점 뜸하게), 「남겨 두기」와
     「지금 지우기」를 보낸다. `o.token` 이면 스스로 부른다(목록). 살펴보는 화면은 제 길을 `o.send(묶음, 동작)`·`o.ask(묶음)` 으로 준다 — 약속(Promise)을 돌려주고,
     그 값이 글이면 그 줄을 갈고 아니면 이미 갈린 것이다. `o.say(글, 나쁜가)` 는 말할 자리. 줄이 바뀌면 `sync()` 를 부른다.
     `o.changed(묶음, 상태)` 는 서 있던 줄의 상태가 바뀔 때 부른다. */
  function soon(host,o){
    var rows={},timer=0,live=D.createElement('p');
    live.className='im-hear';live.setAttribute('role','status');host.appendChild(live);
    function url(bid){return (W.WD_BASE||'')+/*app*/'/thoughts/make/'+bid;}
    function strip(html){var e=parse(html).querySelector('[data-part=strip]');return e?e.innerHTML:'';}
    var send=o.send||function(bid,what){return call(url(bid),{token:o.token,do:what}).then(function(r){
      if(r.j.message&&o.say)o.say(r.j.message,!r.j.ok);
      if(r.code===404)return '';
      if(r.j.strip===undefined)throw new Error(r.code);
      return r.j.strip;});};
    var ask=o.ask||function(bid){return call(url(bid)+'?frag=1').then(function(r){if(r.code===404)return '';if(r.code!==200)throw new Error(r.code);return strip(r.html);});};
    function left(x){return Math.max(0,Math.ceil((x.end-Date.now())/1000));}
    function paint(x){
      var n=left(x),s=one('[data-sec]',x.el),b;
      x.el.style.setProperty('--p',x.all?n/x.all:0);
      if(!s)return;
      if(n){if(s.textContent!==String(n))s.textContent=n;}
      else{b=s.parentNode;b.textContent=b.textContent.replace(/\d+초 뒤/,'곧');}
    }
    function swap(x,html){
      if(typeof html!=='string')return;
      var had=x.el.contains(D.activeElement),n=one('.im-soon',parse(html)),p=x.el.parentNode;
      if(!p)return;
      if(n){p.replaceChild(n,x.el);if(had){n.tabIndex=-1;n.focus({preventScroll:true});}}else p.removeChild(x.el);
      sync();
    }
    function sync(){
      var on={},now=Date.now(),more=false;
      all('.im-soon',host).forEach(function(el){
        var id=el.dataset.bid,st=el.dataset.soon,was=rows[id],x=was,n=+el.dataset.left||0;
        on[id]=1;
        if(!was||was.el!==el){
          x=rows[id]={bid:id,el:el,st:st,at:was&&was.st===st?was.at:now,end:now+n*1000,all:+el.dataset.all||n,k:was&&was.st==='count'&&st==='count'&&!n?was.k:0,
            next:was&&was.st==='count'&&!n?was.next:0,busy:!!was&&was.busy};
          if(st!=='new'&&(!was||was.st!==st))live.textContent=one('p',el).textContent;      /* 처음과 끝만 읽는다 — 줄어드는 초는 안 읽는다 */
          if(st==='count')paint(x);
          if(was&&was.st!==st&&o.changed)o.changed(id,st);
        }
        if(st==='count')more=true;
      });
      Object.keys(rows).forEach(function(id){if(!on[id])delete rows[id];});
      if(more&&!timer)timer=setInterval(tick,250);
      if(!more&&timer){clearInterval(timer);timer=0;}
    }
    function tick(){
      var now=Date.now();
      Object.keys(rows).forEach(function(id){
        var x=rows[id];
        if(x.st!=='count')return;
        paint(x);
        if(x.busy||!visible()||now<x.end)return;
        if(!x.next){x.next=x.end+pause(0);return;}
        if(now<x.next)return;
        x.busy=true;x.k++;x.next=now+pause(x.k);
        ask(id).then(function(h){done(id);swap(rows[id]||x,h);},function(){done(id);});
      });
    }
    function done(id){if(rows[id])rows[id].busy=false;}
    /* 「남겨 두기」는 지우기 전에 닿아야 한다 — 못 보냈으면 스스로 몇 번 더 보낸다 */
    function press(x,what,n){
      x.busy=true;
      send(x.bid,what).then(function(h){done(x.bid);swap(rows[x.bid]||x,h);},function(){
        if(what==='keep'&&n<5){setTimeout(function(){press(rows[x.bid]||x,what,n+1);},600);return;}
        done(x.bid);
        if(o.say)o.say(what==='keep'?'「남겨 두기」를 보내지 못했다. 다시 누른다':'「지금 지우기」를 보내지 못했다. 다시 누른다',true);
      });
    }
    host.addEventListener('click',function(e){
      var b=e.target.closest&&e.target.closest('.im-soon [data-do]'),x=b&&rows[b.closest('.im-soon').dataset.bid];
      if(!x)return;
      e.preventDefault();
      /* 「남겨 두기」가 있던 자리에 「지금 지우기」가 선다 — 두 번 누른 둘째가 지우지 않게 */
      if(x.busy&&x.sent===b.dataset.do||b.dataset.do==='wipe'&&Date.now()-x.at<K.again)return;
      x.sent=b.dataset.do;b.setAttribute('aria-busy','true');
      press(x,x.sent,0);
    });
    sync();
    return {sync:sync,rows:rows};
  }

  window.wdMake={seatWords:seatWords,soon:soon,pure:{pause:pause,fresh:fresh,small:small,draft:draft,norm:norm,lines:lines}};

  /* ── 살펴보는 화면 ── */
  function start(){
    var root=D.getElementById('im');
    if(!root||root.__im)return;
    root.__im=1;
    var host=one('[data-im-body]',root),sheet=one('[data-im-repos]',root),URL_=root.dataset.url,TOKEN=one('input[name=token]',root).value;
    var S={m:0,busy:0,q:Promise.resolve(),see:'',open:Date.now()+K.again,miss:0,poll:0,going:false,lost:false,dead:false,down:false,late:'',seeK:0,seeAt:0,seeing:false};
    var src={},pend={},E=null,count=null,noteT=0,pick={no:0,from:null,arrow:false};
    function cur(){return one('.im-b',host);}
    function bid(){return cur().dataset.bid;}
    function part(n,el){return one('[data-part='+n+']',el||host);}
    function art(no,el){return one('.im-it[data-no="'+no+'"]',el||host);}
    function no(el){var a=el&&el.closest?el.closest('.im-it'):null;return a?+a.dataset.no:0;}
    function phone(){var F=W.esqFeel;return !!(F&&F.phone&&F.phone());}
    function key(n){return 'idea-make:'+bid()+':'+n;}

    /* ── 말하는 자리 ── 아래 줄 위의 한 줄. 나쁜 말은 다음 누름이 잘될 때까지 남는다 */
    var note=D.createElement('p'),hear=D.createElement('p');
    note.className='im-note';note.hidden=true;
    hear.className='im-hear';hear.setAttribute('role','status');root.appendChild(hear);
    function say(t,bad){
      var dock=one('.im-dock',host);
      clearTimeout(noteT);
      if(note.parentNode!==dock)dock.insertBefore(note,dock.firstChild);
      note.setAttribute('role',bad?'alert':'status');
      note.className='im-note'+(bad?' im-bad':'');note.textContent=t;note.hidden=!t;
      if(t&&!bad)noteT=setTimeout(function(){note.hidden=true;},K.note);
    }

    /* ── 부르기 ── */
    function post(f,quick){
      S.busy++;S.m++;
      function run(){f.token=TOKEN;return call(URL_,f,quick);}
      var p=quick?run():S.q.then(run,run);
      if(!quick)S.q=p.then(function(){},function(){});
      function end(){S.busy--;S.m++;wait();}
      return p.then(function(r){end();if(r.code===404)dead(r.j.message);return r;},function(e){end();throw e;});
    }
    /* 답의 몸통을 그리고 말을 전한다. 됐으면 참 */
    function take(r){
      if(r.j.html)draw(r.j.html);
      if(r.j.message)say(r.j.message,!r.j.ok);else if(r.j.ok)say('');
      return !!r.j.ok;
    }
    function act(f,lost){return post(f).then(take,function(){say(lost||'보내지 못했다. 연결을 보고 다시 누른다',true);return false;});}
    function dead(t){S.dead=true;clearTimeout(S.poll);say(t||'없는 묶음이다',true);}

    /* ── 다시 받기 ── 쓰는 중과 만드는 중에는 2초마다, 그 밖에는 화면이 다시 보일 때 */
    function turning(){var p=cur().dataset.phase;return p==='writing'||p==='making';}
    function wait(){
      clearTimeout(S.poll);
      if(S.dead||S.busy||!(turning()||S.lost)||!visible())return;
      S.poll=setTimeout(refresh,S.miss?pause(S.miss):S.first?K.first:K.ask);S.first=false;
    }
    function refresh(){
      var m=S.m;
      clearTimeout(S.poll);
      if(S.dead||S.busy){wait();return Promise.resolve(false);}
      return call(URL_+'?frag=1').then(function(r){
        if(r.code===404){dead('없는 묶음이다. 다 만든 묶음은 14일 뒤 지워진다');return false;}
        if(r.code!==200)throw new Error(r.code);
        var was=S.lost,miss=S.miss;
        S.miss=0;
        if(!fresh(S,m)){wait();return false;}
        if(was){
          S.lost=false;
          say(/data-phase="(ready|cut)"/.test(r.html)?'만들기가 닿지 않았다. 다시 누른다':'',true);
        }else if(miss>1)say('');
        if(S.down){S.late=r.html;S.lateM=m;}else draw(r.html);
        wait();
        return true;
      }).catch(function(){
        S.miss++;
        if(S.miss===2)say(S.lost?'답을 받지 못했다. 만들어졌는지 확인하는 중이다':'관제소에 닿지 않는다. 이어지면 저절로 다시 받는다',true);
        wait();
        return false;
      });
    }
    /* 손가락이 눌린 동안은 안 간다 — 뗄 때 다른 단추가 눌린다 */
    W.addEventListener('pointerdown',function(){S.down=true;},true);
    ['pointerup','pointercancel'].forEach(function(n){W.addEventListener(n,function(){
      S.down=false;
      if(S.late)setTimeout(function(){var h=S.late;S.late='';if(h&&!S.down&&fresh(S,S.lateM))draw(h);},60);
    },true);});

    /* ── 그리기 ── */
    function text(a){return {t:a.dataset.title,b:a.dataset.body,sum:a.dataset.sum};}
    /* 화면에 떠 있는 만들 글과 저장소를 한 줄로 — `el` 을 주면 그 답의 것. 고치는 건은 친 글로 센다 */
    function shown(el){
      return JSON.stringify(all('.im-it',el||host).filter(function(a){return !a.matches('.im-made,.im-out');}).map(function(a){
        var n=+a.dataset.no,x=!el&&pend[n],b=one('.im-rb',a);
        return [n,norm(x?x.t:a.dataset.title),x?x.b:a.dataset.body,b?b.dataset.repo:''];
      }));
    }
    function html(el){return el.outerHTML;}
    function draw(h){
      var n=one('.im-b',parse(h)),o=cur(),a=D.activeElement,an=no(a),what=a&&a.dataset?a.dataset.do:'',inFoot=part('foot').contains(a),phase,moved,theirs;
      if(!n)return;
      theirs=shown(n);phase=o.dataset.phase;moved=phase!==n.dataset.phase;
      ['lead','foot'].forEach(function(k){var x=part(k),y=part(k,n);if(x.innerHTML!==y.innerHTML)x.innerHTML=y.innerHTML;});
      strip(part('strip'),part('strip',n));
      var list=part('list'),hd=one('.im-hd',list),nh=part('list',n).firstElementChild;
      if(hd&&!nh.matches('.im-hd'))list.removeChild(hd);else if(!hd&&nh.matches('.im-hd'))list.insertBefore(nh,list.firstChild);
      all('.im-it',n).forEach(put);      /* 바뀐 건은 답에서 이 화면으로 옮겨 온다 — `theirs` 는 그 앞에 쟀다 */
      ['phase','seen'].forEach(function(k){if(n.dataset[k]===undefined)delete o.dataset[k];else o.dataset[k]=n.dataset[k];});
      /* 답의 글이 떠 있는 글과 모두 같을 때만 그 요약값을 받는다 */
      if(theirs===shown())S.see=n.dataset.see;
      if(moved){S.open=Date.now()+K.again;S.first=n.dataset.phase==='making';      /* 한두 건은 2초가 안 걸린다 */
        hear.textContent=one('.im-ld>span:last-child',part('lead')).textContent;if(E&&!art(E.no).dataset.sum&&!pend[E.no])shut(true);}
      if(a&&a!==D.body&&!a.isConnected||inFoot&&D.activeElement===D.body)refocus(an,what,inFoot);
      if(count)count.sync();
      Object.keys(pend).forEach(function(k){if(pend[k].st==='wait'&&!turning()&&art(k).dataset.sum)save(+k);});
      wait();
      setTimeout(look,0);
    }
    function refocus(n,what,foot){
      var box=foot?part('foot'):n?art(n):null,t=box&&what?one('[data-do="'+what+'"]:not([disabled])',box):null;
      if(t||box)(t||box).focus({preventScroll:true});
    }
    /* 남은 초만 다르면 두고 센다 — 갈면 줄어드는 띠가 처음부터 다시 선다 */
    function strip(x,y){
      function bare(e){return e.innerHTML.replace(/ style="[^"]*"| tabindex="-1"| aria-busy="true"/g,'').replace(/data-left="\d+"|<span data-sec="">\d+<\/span>초 뒤|곧(?= 지운다)/g,'');}
      var a=one('.im-soon',x),b=one('.im-soon',y),r=count&&a?count.rows[a.dataset.bid]:null,had=x.contains(D.activeElement);
      if(a&&b&&r&&bare(x)===bare(y)&&(b.dataset.soon!=='count'||Math.abs(Math.max(0,(r.end-Date.now())/1000)-(+b.dataset.left||0))<1.5&&+b.dataset.left>0)){
        all('[aria-busy]',x).forEach(function(e){e.removeAttribute('aria-busy');});return;}
      x.innerHTML=y.innerHTML;
      b=one('.im-soon',x);
      if(had&&b){b.tabIndex=-1;b.focus({preventScroll:true});}
    }
    /* 건 하나를 간다 */
    function put(a){
      var n=+a.dataset.no,old=art(n),h=html(a),x=pend[n],on=E&&E.no===n,t=text(a);
      if(!old){part('list').appendChild(a);src[n]=h;return;}
      if(src[n]===h&&!x&&(!on||t.sum))return;
      src[n]=h;
      if(x&&!x.job&&t.sum&&x.st!=='ask'&&mineIs(x.sent,t))x.base=t.sum;      /* 답을 못 받은 제 앞 글이 서 있다 */
      if(x&&!x.job&&t.sum&&mineIs(x,t)){forget(n);x=null;if(on)E.sum=t.sum;}      /* 서버의 글이 친 글과 같아졌다 */
      if(x&&a.matches('.im-made')){x.st='shut';if(on)shut(true);else view(n);return;}
      if(!x&&!on){old.parentNode.replaceChild(a,old);return;}
      if(!on){view(n);return;}
      /* 고치는 중 — 글 칸은 건드리지 않고 둘레만 맞춘다 */
      if(!t.sum){if(!x)shut(true);else patch(old,a);return;}
      if(!x){E.ti.value=t.t;E.ta.value=t.b;E.sum=t.sum;}      /* 아직 안 쳤다 — 다른 창이 고친 글로 바꾼다 */
      patch(old,a);
    }
    function patch(old,a){
      var rp=one('.im-rp',old),np=one('.im-rp',a),st=one('.im-st',old),ns=a.querySelector('.im-it>.im-st')||one('.im-st',a);
      if(np&&rp.innerHTML!==np.innerHTML)rp.innerHTML=np.innerHTML;
      if(st&&st.parentNode===old)old.removeChild(st);
      if(ns&&ns.parentNode===a)old.insertBefore(ns.cloneNode(true),old.firstChild);
      old.classList.toggle('im-err',a.classList.contains('im-err'));
      ['sum','seed','title','body'].forEach(function(k){if(a.dataset[k]===undefined)delete old.dataset[k];else old.dataset[k]=a.dataset[k];});
    }
    /* 안 고치는 건의 모습 — 서버가 준 것에, 못 담은 글이 있으면 그 글과 까닭을 얹는다 */
    function view(n){
      var old=art(n),a=one('.im-it',parse(src[n])),x=pend[n],had=old.contains(D.activeElement),tx;
      if(x){
        tx=one('.im-tx',a);
        if(x.st==='shut'&&a.matches('.im-made'))tx.insertAdjacentHTML('beforeend','<div class="im-mine"><b>'+esc(x.t)+'</b><p class="im-body">'+lines(x.b)+'</p></div>');
        else if(tx)tx.innerHTML='<h3>'+(esc(norm(x.t))||'제목 없음')+'</h3><p class="im-body">'+lines(x.b)+'</p>';
      }
      old.parentNode.replaceChild(a,old);
      own(n);
      if(had)a.focus({preventScroll:true});
      return a;
    }

    /* ── 못 담은 글 ── */
    function mineIs(x,t){return !!x&&norm(x.t)===norm(t.t)&&x.b===t.b;}
    function forget(n){var x=pend[n];if(x)clearTimeout(x.t1);delete pend[n];if(W.wdKeep)W.wdKeep.del(key(n));own(n);}
    function remember(n){var x=pend[n];if(W.wdKeep)W.wdKeep.set(key(n),{t:x.t,b:x.b,sent:x.sent||null},x.base);}
    /* 그 건 안의 까닭 줄 — 못 담은 글이 있을 때만 */
    function own(n){
      var a=art(n),x=pend[n],on=E&&E.no===n,box=a&&one('.im-own',a),h='';
      if(!a||a.matches('.im-out'))return;
      function b(what,label){return '<button type="button" class="im-lk" data-do="'+what+'">'+label+'</button>';}
      function st(t){return '<p class="im-st im-bad">'+icon('warning_amber')+'<span>'+t+'</span></p>';}
      if(x){
        if(x.st==='blank')h=st('제목이 비어 저장하지 않았다. 제목을 적는다');
        else if(x.st==='fail')h=st('저장하지 못했다. 글은 이 기기에 있다')+'<div class="im-acts">'+b('save','다시 저장')+'</div>';
        else if(x.st==='wait')h=st(esc(x.why));
        else if(x.st==='ask')h=st('다른 창에서 이 글을 고쳤다. 덮어쓰지 않았다')+'<div class="im-mine"><b>'+esc(x.now.t)+'</b><p class="im-body">'+lines(x.now.b)+'</p></div><div class="im-acts">'
          +b('mine','내가 친 글로')+b('theirs','위의 글로')+'</div>';
        else if(x.st==='shut')h=st('이미 이슈가 되어 친 글을 담지 못했다')+'<div class="im-acts">'+b('copy','친 글 복사')+b('drop','친 글 버리기')+'</div>';
      }
      if(!h){if(box)box.parentNode.removeChild(box);return;}
      if(!box){
        box=D.createElement('div');box.className='im-own';box.setAttribute('role','status');
        var at=one(':scope>.im-ed,:scope>.im-tx',a);
        if(a.matches('.im-made'))at.appendChild(box);else a.insertBefore(box,at.nextSibling);
      }
      if(box.__h!==h){box.__h=h;box.innerHTML=h;}
    }
    function typed(){
      var n=E.no,x=pend[n],t=E.ti.value,b=E.ta.value;
      if(!x){
        if(norm(t)===norm(E.t0)&&b===E.b0&&art(n).dataset.sum===E.sum)return;
        x=pend[n]={base:E.sum,st:'',k:0};
      }
      x.t=t;x.b=b;
      remember(n);
      if(x.st==='ask'||x.st==='shut')return;
      if(!norm(t)){x.st='blank';own(n);return;}
      if(x.st==='blank'||x.st==='fail'){x.st='';own(n);}
      later(n,K.save);
    }
    function later(n,ms){var x=pend[n];if(x.t1&&ms===K.save&&x.ms===ms)return;clearTimeout(x.t1);x.ms=ms;x.t1=setTimeout(function(){x.t1=0;save(n);},ms);}
    /* 그 건의 글을 담는다. 다 담겼으면 참 */
    function save(n){
      var x=pend[n],t,b,prev;
      if(!x)return Promise.resolve(true);
      clearTimeout(x.t1);x.t1=0;
      if(x.job)return x.job.then(function(){return pend[n]===x&&!x.st?save(n):!pend[n];});
      if(x.st==='ask'||x.st==='shut')return Promise.resolve(false);
      if(!norm(x.t)){x.st='blank';own(n);return Promise.resolve(false);}
      t=x.t;b=x.b;prev=x.sent;x.sent={t:t,b:b};remember(n);
      x.job=post({do:'edit',no:n,title:t,body:b,sum:x.base}).then(function(r){
        var a=r.j.html?art(n,parse(r.j.html)):null,more;
        x.job=null;
        if(r.j.ok){
          x.st='';x.k=0;
          if(a&&a.dataset.sum)x.base=a.dataset.sum;
          more=x.t!==t||x.b!==b;
          if(E&&E.no===n){E.sum=x.base;E.t0=t;E.b0=b;}
          if(more)remember(n);else{delete pend[n];if(W.wdKeep)W.wdKeep.del(key(n));}
          draw(r.j.html);own(n);
          return more?save(n):true;
        }
        if(r.j.now&&mineIs(prev,{t:r.j.now.title||'',b:r.j.now.body||''})){x.base=r.j.now.sum;return save(n);}      /* 남의 글이 아니라 답을 잃은 제 앞 글이다 */
        if(r.j.now){x.st='ask';x.now={t:r.j.now.title||'',b:r.j.now.body||'',sum:r.j.now.sum};}
        else if(a&&a.matches('.im-made'))x.st='shut';
        else if(a&&a.dataset.sum){x.st='fail';say(r.j.message,true);}
        else{x.st='wait';x.why=(r.j.message||'지금은 저장할 수 없다')+'. 글은 이 기기에 있다';}
        if(r.j.html)draw(r.j.html);
        own(n);
        return false;
      },function(){
        x.job=null;x.st='fail';own(n);
        later(n,pause(++x.k));
        return false;
      });
      return x.job;
    }
    function flush(){return Object.keys(pend).reduce(function(p,n){return p.then(function(ok){return save(+n).then(function(y){return ok&&(y||art(n).matches('.im-out,.im-made'));});});},Promise.resolve(true));}
    /* 떠난다 — 답을 기다리지 못해도 보내 둔다. 이미 나가 있는 저장이 있으면 안 겹친다(뒤의 글은 이 기기에 남았다) */
    function parting(){
      Object.keys(pend).forEach(function(n){
        var x=pend[n];
        if(x.job||x.st==='ask'||x.st==='shut'||!norm(x.t))return;
        x.sent={t:x.t,b:x.b};remember(+n);
        post({do:'edit',no:n,title:x.t,body:x.b,sum:x.base},true).then(function(){setTimeout(refresh,0);},function(){});
      });
    }
    /* 이 기기에 남은 글을 되살린다 */
    function revive(){
      if(!W.wdKeep)return;
      W.wdKeep.names('idea-make:'+bid()+':').forEach(function(name){
        var n=+name.split(':').pop(),e=W.wdKeep.get(name),a=art(n),now=a&&a.dataset.sum?text(a):null,how,x;
        if(!e||!e.v||!a||pend[n])return;
        how=draft(e,now);
        if(how==='drop'){W.wdKeep.del(name);return;}
        x=pend[n]={t:e.v.t||'',b:e.v.b||'',base:e.base,sent:e.v.sent,st:'',k:0};
        if(how==='ask'){x.st='ask';x.now=now;}
        else if(how==='shut'){x.st=a.matches('.im-made')?'shut':'wait';x.why='지금은 저장할 수 없다. 글은 이 기기에 있다';}
        else x.base=now.sum;
        view(n);
        if(how==='send')save(n);
      });
    }

    /* ── 고치기 ── */
    function edit(n,f){
      var a=art(n),x=pend[n],tx,ed,ac;
      if(!a||!a.dataset.sum||E&&E.no===n)return;
      if(E)shut();
      tx=one('.im-tx',a);ac=one('.im-ac',a);
      ed=D.createElement('div');ed.className='im-ed';
      ed.innerHTML='<label><span>제목</span><input type="text" data-f="title" autocomplete="off"></label><label><span>글</span><textarea data-f="body" rows="3"></textarea></label>';
      a.replaceChild(ed,tx);
      ac.innerHTML='<button type="button" class="im-lk im-q" data-do="win" title="첨부나 프로젝트가 필요할 때">새 이슈 창에서 열기</button><button type="button" class="im-lk" data-do="fin">고침 끝</button>';
      a.classList.add('im-eding');
      E={no:n,ti:one('input',ed),ta:one('textarea',ed),sum:x?x.base:a.dataset.sum};
      E.ti.value=x?x.t:a.dataset.title;E.ta.value=x?x.b:a.dataset.body;
      E.t0=a.dataset.title;E.b0=a.dataset.body;
      own(n);
      var to=f==='body'?E.ta:E.ti;
      to.focus({preventScroll:true});
      try{to.setSelectionRange(to.value.length,to.value.length);}catch(_){}
      a.scrollIntoView({block:'nearest'});
      if(W.wdBack)W.wdBack.panel(host,function(){shut();},function(){return !!E;});
    }
    /* 고치기를 닫는다 — 친 글은 그대로 서고 담기는 뒤에서 한다 */
    function shut(quiet){
      var n=E&&E.no;
      if(!n)return;
      E=null;
      var a=view(n);
      if(pend[n]&&!quiet)save(n);
      if(W.wdBack)W.wdBack.panel(host,function(){},function(){return !!E;});
      return a;
    }
    function finish(){
      var x=pend[E.no],n=E.no;
      if(x&&!norm(x.t)){x.st='blank';own(n);E.ti.focus();return;}
      shut().focus({preventScroll:true});
    }
    host.addEventListener('input',function(e){if(E&&(e.target===E.ti||e.target===E.ta))typed();});

    /* ── 만들기 ── */
    /* 「안 읽은 글이 선다」를 막는 세 겹: 막 열렸거나 바뀐 화면의 누름은 안 받고, 못 담은 글을 먼저 담고, 그 사이 다른 건이 바뀌었으면 멈춘다 */
    function make(b){
      var was,nos=b.dataset.nos,launch=b.dataset.launch;
      if(S.going||b.disabled||Date.now()<S.open)return;
      S.going=true;b.setAttribute('aria-busy','true');was=shown();
      function stop(){S.going=false;all('[data-do=go][aria-busy]',part('foot')).forEach(function(x){x.removeAttribute('aria-busy');});}
      flush().then(function(ok){
        var bad;
        if(!ok){
          stop();
          bad=Object.keys(pend).filter(function(k){return !art(k).matches('.im-out,.im-made');})[0];
          say('아직 담지 못한 글이 있어 만들지 않았다',true);
          if(bad){bad=art(bad);bad.scrollIntoView({block:'nearest'});if(!E)bad.focus({preventScroll:true});}
          return;
        }
        if(shown()!==was){stop();S.open=Date.now()+K.again;say('화면을 연 뒤에 글이 바뀌었다. 다시 읽고 누른다',true);return;}
        if(E)shut(true);
        return post({do:'go',no:nos,launch:launch,see:S.see}).then(function(r){
          take(r);stop();
          if(!r.j.ok)S.open=Date.now()+K.again;
        },function(){
          /* 답만 잃었을 수 있다 — 못 만들었다고 말하지 않고 먼저 묻는다. 그대로 다시 눌러도 또 안 생긴다 */
          stop();S.lost=true;S.miss=0;
          say('답을 받지 못했다. 만들어졌는지 확인하는 중이다',true);
          refresh();
        });
      });
    }

    /* ── 봤다 ── 끝난 결과가 화면에 떠 있고 위를 덮은 것이 없을 때만. 이때부터 녹음을 지울 초를 센다 */
    function bare(x,y){
      var w=W,el=D.elementFromPoint(x,y),f,r;
      if(!el||!root.contains(el))return false;
      try{
        while(w.parent!==w&&(f=w.frameElement)){
          r=f.getBoundingClientRect();x+=r.left;y+=r.top;w=w.parent;
          if(w.document.elementFromPoint(x,y)!==f)return false;
        }
      }catch(_){}
      return true;
    }
    function onTop(){
      var p=one('.im-foot>p',host).getBoundingClientRect(),l=part('list').getBoundingClientRect(),t=Math.max(l.top,0),b=Math.min(l.bottom,p.top);
      if(D.querySelector('dialog[open]')||b-t<24||!p.height)return false;
      return bare(p.left+4,p.top+p.height/2)&&bare(l.left+l.width/2,(t+b)/2);
    }
    function look(){
      clearTimeout(S.lookT);
      if(S.dead||!cur().dataset.seen)return;
      if(S.seeing||!visible())return;
      if(Date.now()<S.seeAt||!onTop()){S.lookT=setTimeout(look,1000);return;}
      S.seeing=true;
      function end(){S.seeing=false;if(cur().dataset.seen){S.seeAt=Date.now()+pause(++S.seeK);S.lookT=setTimeout(look,1000);}else S.seeK=S.seeAt=0;}
      post({do:'seen'}).then(function(r){if(r.j.html)draw(r.j.html);end();},end);
    }

    /* ── 저장소 ── 판 하나를 건마다 쓴다. 마우스와 손가락은 누르면 바로 정하고, 화살표는 옮기기만 하고 Enter 나 Space 로 정한다 */
    function repos(n,b){
      var a=art(n),also=one('[data-also]',sheet),rest=0,picked=0,r,x=pend[n];
      if(!b||b.disabled||S.going)return;
      all('.im-it:not(.im-made):not(.im-out)',host).forEach(function(o){var v=one('.im-rb',o).dataset.repo;if(v)picked++;else if(o!==a)rest++;});
      pick={no:n,arrow:false};
      one('h2',sheet).textContent='저장소 · '+norm(x?x.t:a.dataset.title||one('.im-raw,h3',a).textContent.split('\n')[0]);
      also.hidden=!rest;one('input',also).checked=!picked;
      all('input[name=im-repo]',sheet).forEach(function(i){i.checked=i.value===b.dataset.repo;});
      sheet.setAttribute('data-no-ptr','');sheet.setAttribute('data-fresh-hold','');
      sheet.style.left=sheet.style.top='';
      sheet.showModal();
      if(W.wdBack)W.wdBack.modal(sheet);
      if(!phone()&&W.innerWidth>767){
        r=b.getBoundingClientRect();
        sheet.style.left=Math.max(8,Math.min(r.left,W.innerWidth-sheet.offsetWidth-8))+'px';
        sheet.style.top=Math.max(8,r.bottom+4+sheet.offsetHeight<W.innerHeight-8?r.bottom+4:r.top-4-sheet.offsetHeight)+'px';
      }
      b=one('input[name=im-repo]:checked',sheet)||one('input[name=im-repo]:not([disabled])',sheet);
      if(b){b.focus({preventScroll:true});b.closest('li').scrollIntoView({block:'nearest'});}
    }
    function chosen(i){
      var also=one('[data-also]',sheet),n=pick.no;
      if(!sheet.open||i.disabled)return;
      sheet.close();
      act({do:'edit',no:n,repo:i.value,fill:!also.hidden&&one('input',also).checked?'1':''});
    }
    sheet.addEventListener('close',function(){
      var a=art(pick.no),b=a&&one('.im-rb',a);
      if(b&&!phone())b.focus({preventScroll:true});
      setTimeout(look,0);
    });
    sheet.addEventListener('click',function(e){
      var r=sheet.getBoundingClientRect();
      if(e.target.matches('input[name=im-repo]')){if(!pick.arrow)chosen(e.target);return;}
      if(e.target===sheet&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))sheet.close();
    });
    sheet.addEventListener('keydown',function(e){
      if(/^Arrow/.test(e.key)){pick.arrow=true;setTimeout(function(){pick.arrow=false;},0);}
      else if(e.key==='Enter'&&!e.isComposing&&e.target.matches('input[name=im-repo]')){e.preventDefault();if(!e.repeat)chosen(e.target);}
      else if(e.key==='Escape'&&W._kb0&&W._kb0.takeEsc(e))sheet.close();
    });

    /* ── 누르기 ── */
    function flip(n,what){save(n).then(function(ok){if(ok||!pend[n]||pend[n].st==='blank')act({do:what,no:n}).then(function(y){if(y&&!phone()&&!D.querySelector('dialog[open]'))art(n).focus({preventScroll:true});});});}
    function win(n,b){
      save(n).then(function(ok){
        var w=W.wdSecWin;
        if(!ok)return;
        if(E)shut(true);
        if(!w||!w.newIssue||!w.newIssue({q:'seed='+art(n).dataset.seed,origin:one('[data-do=edit]',art(n))||b}))say('새 이슈 창을 열지 못했다. 글은 그대로다',true);
      });
    }
    function copy(x){
      var t=x.t+'\n\n'+x.b;
      if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(t).then(function(){say('친 글을 복사했다');},function(){say('복사하지 못했다. 글을 긁어서 복사한다',true);});
      else say('복사하지 못했다. 글을 긁어서 복사한다',true);
    }
    host.addEventListener('click',function(e){
      var b=e.target.closest('[data-do]'),n=no(e.target),x=pend[n],a;
      if(e.target.closest('.im-soon'))return;
      if(!b){
        /* 글을 누르면 고친다 — 긁는 중이거나 링크면 아니다 */
        a=e.target.closest('.im-tx');
        if(a&&n&&!e.target.closest('a')&&!String(W.getSelection?W.getSelection():'')&&art(n).dataset.sum)edit(n,e.target.closest('h3')?'title':'body');
        return;
      }
      if(b.disabled)return;
      switch(b.dataset.do){
        case 'go':make(b);break;
        case 'repo':repos(n,b);break;
        case 'edit':edit(n,x&&x.st==='blank'?'title':phone()?'body':'title');break;
        case 'fin':finish();break;
        case 'win':win(n,b);break;
        case 'out':case 'back':if(!S.going)flip(n,b.dataset.do);break;
        case 'save':save(n);break;
        case 'mine':x.base=x.now.sum;x.st='';own(n);save(n);break;
        case 'theirs':forget(n);if(E&&E.no===n){E=null;}view(n).focus({preventScroll:true});if(W.wdBack)W.wdBack.panel(host,function(){},function(){return !!E;});refresh();break;
        case 'copy':copy(x);break;
        case 'drop':forget(n);view(n);break;
        case 'raw':if(Date.now()>=S.open&&!b.getAttribute('aria-busy')){b.setAttribute('aria-busy','true');act({do:'raw'}).then(function(){b.removeAttribute('aria-busy');});}break;
        case 'rewrite':
          if(Date.now()<S.open||b.getAttribute('aria-busy'))break;
          if((b.dataset.edited||Object.keys(pend).length)&&!W.confirm('고친 글 '+(b.dataset.edited||Object.keys(pend).length)+'건도 새로 쓴 글로 바뀐다. 다시 쓸까요?'))break;
          b.setAttribute('aria-busy','true');
          flush().then(function(ok){return ok?act({do:'rewrite',who:b.dataset.reader,see:S.see}):say('아직 담지 못한 글이 있어 다시 쓰지 않았다',true);}).then(function(){b.removeAttribute('aria-busy');});
          break;
      }
    });

    /* ── 키보드 ── ↑↓ 건, Enter 고치기, o 저장소, Delete 빼기와 되돌리기, Ctrl+Enter 채운 단추, Esc 한 겹 */
    function over(){var B=W._kb0;return B&&B.layered?B.layered():!!D.querySelector('dialog[open]');}
    W.addEventListener('keydown',function(e){
      var B=W._kb0,t=e.target,h=D.body.classList,rows,k,a,b;
      if(e.defaultPrevented||e.isComposing||!B||!t.closest||t.closest('.niw,.im-sheet')||h.contains('hk-g')||h.contains('hinting')||over())return;
      if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)&&!e.altKey&&!e.shiftKey){
        b=one('.im-b2>.btn:not(.ghost):not([disabled])',host);
        if(b){e.preventDefault();if(!e.repeat&&Date.now()>=S.open)b.click();}
        return;
      }
      if(e.ctrlKey||e.metaKey||e.altKey)return;
      if(e.key==='Escape'){if(E&&B.takeEsc(e))shut().focus({preventScroll:true});return;}
      if(E&&t===E.ti&&e.key==='Enter'){e.preventDefault();E.ta.focus();return;}
      if(e.shiftKey||B.isEdit(t))return;
      /* 누르고 있는 Enter 의 되풀이가 방금 바뀐 단추를 또 누르지 않게 */
      if(e.repeat&&(e.key==='Enter'||e.key===' ')&&root.contains(t)&&t.closest('button,a')){e.preventDefault();return;}
      if(!root.contains(t)&&t!==D.body)return;
      a=t.closest('.im-it');
      if(e.key==='ArrowDown'||e.key==='ArrowUp'){
        rows=all('.im-it',host);k=rows.indexOf(a);
        if(!rows.length)return;
        e.preventDefault();
        b=k<0?rows[e.key==='ArrowDown'?0:rows.length-1]:rows[Math.max(0,Math.min(rows.length-1,k+(e.key==='ArrowDown'?1:-1)))];
        b.focus({preventScroll:true});b.scrollIntoView({block:'nearest'});
        return;
      }
      if(!a||t!==a)return;
      if(e.key==='Enter'){
        b=one('.im-no a',a);
        e.preventDefault();
        if(b)b.click();else edit(+a.dataset.no,'title');
      }else if(e.key==='Delete'){b=one('[data-do=out],[data-do=back]',a);if(b){e.preventDefault();if(!e.repeat)b.click();}}
      else if(B.ch(e)==='o'&&D.documentElement.classList.contains('hkon')){b=one('.im-rb:not([disabled])',a);if(b){e.preventDefault();b.click();}}
    },true);

    /* ── 오가기 ── */
    D.addEventListener('visibilitychange',function(){if(visible()){refresh();look();}else parting();});
    W.addEventListener('pagehide',parting);
    W.addEventListener('pageshow',function(e){if(e.persisted)refresh();});
    W.addEventListener('online',function(){S.miss=0;refresh();flush();});
    D.addEventListener('wd:issue-made',function(){refresh();});
    D.addEventListener('wd:newwin',function(){setTimeout(function(){refresh();look();},60);});

    /* ── 처음 ── */
    var top=one('.top h1'),a;
    if(top&&!one('.im-bk')){
      a=D.createElement('a');a.className='im-bk';a.href=one('[data-do=list]',host)?one('[data-do=list]',host).href:(W.WD_BASE||'')+/*app*/'/thoughts';
      a.title='아이디어 목록으로';a.setAttribute('aria-label','아이디어 목록으로');a.innerHTML=icon('arrow_back');
      top.parentNode.insertBefore(a,top);
    }
    all('.im-it',host).forEach(function(x){src[+x.dataset.no]=html(x);});
    S.see=cur().dataset.see;
    count=soon(part('strip').parentNode,{say:say,send:function(_b,what){return post({do:what}).then(function(r){take(r);});},ask:function(){return refresh().then(function(ok){if(!ok)throw new Error('ask');});}});
    /* 셸의 하단 메뉴와 ＋ 는 이 화면의 아래 줄에 자리를 내준다 */
    if(phone()){
      D.documentElement.classList.add('foot-off');
      try{if(W.parent!==W)W.parent.wdStage.here();}catch(_){}
    }
    if(W.ResizeObserver)new ResizeObserver(function(l){D.documentElement.style.setProperty('--im-dock',Math.ceil(l[0].target.offsetHeight)+'px');}).observe(one('.im-dock',host));
    revive();wait();look();
  }
  if(D.readyState==='loading')D.addEventListener('DOMContentLoaded',start);else start();
})();
