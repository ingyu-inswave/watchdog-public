/* 회의록 한 건에서 할 일을 고르는 자리(이슈 #20788) — 자리와 판 JSON 은 `picks_page.py` 가 싣고, 화면의 말과 차례는
   `specs/2026-12-29-meeting-picks-20788-mockups/decisions.md` 가 정한다. 상태의 정본은 서버의 판(`B`)이고 이 스크립트는 그 위에 「기다리는 고름」(`wait`)만 얹는다.
   - 고른 것은 10초(`esqFeel.K.undo`) 뒤나 화면이 가려질 때 간다. 가려질 때 보낸 것은 답을 못 받을 수 있어 `s` 를 달아 두고, 돌아오면 한 번 더 보낸다 —
     서버는 같은 요청을 두 번 받아도 이슈를 하나만 만든다.
   - `wait` 는 `localStorage` 에 있어 같은 기기의 창들이 함께 본다. 보내는 것은 고른 창(`mine`)이고, 그 창이 없어진 것만 다른 창이 대신 보낸다.
   - 다시 그릴 때는 바뀐 조각만 간다(`part`). 누르는 사이에 온 답은 손을 뗀 뒤에 그린다 — 눌린 단추를 갈면 누름이 사라진다. */
(function(){
  'use strict';
  var root=document.querySelector('[data-mp]'),src=document.getElementById('mp-board');
  if(!root||!src||root.__mp)return;
  root.__mp=1;
  var W=window,D=document,WDB=W.WD_BASE||'',F=W.esqFeel,K=F.K,B=JSON.parse(src.textContent),KEY='wd.mtpick.'+B.mid,AT='wd.mtpick.at';
  var DWELL=200;                          /* 고른 것을 보이는 시간(ms) — 결정 카드(web/deccard.js)와 같다 */
  var POLL=5000,LOST=5000,BACK=3000,BACKMAX=30000;      /* 초안을 묻는 간격 · 없어진 창의 고름을 대신 보내기까지 더 기다리는 시간 · 못 보냈을 때 다시 보내는 간격(ms) */
  var pickEl=root.querySelector('#pick'),repEl=root.querySelector('#reply'),dockEl=root.querySelector('.mtp-dock'),sayEl=root.querySelector('[role=status]');
  /* 이름, 아이콘, 데스크톱의 결과 한 줄, 폰의 짧은 말, 묶음 머리의 이름 */
  var ACT={issue:['이슈로','add_task','맡길 일. 이슈가 생기고 세션은 뜨지 않는다','맡길 일','이슈'],
    reply:['회신 초안','mail','메일로 답할 것. 모아서 초안 하나로 쓴다','메일로 답함','회신 초안'],
    todo:['내 할 일로','assignment','내가 직접 할 일. 「내가 할 일」에 선다','내가 직접','내 할 일'],
    drop:['버림','do_not_disturb_alt','안 하기로 한 것. 다시 묻지 않는다','안 하기로','버림'],
    done:['끝났다','check_circle','이미 끝낸 일. 다시 묻지 않는다','이미 끝냄','끝남']};
  var ORD=['issue','reply','todo','drop','done'];

  var wait=read(),mine={},fly={},queued={},bad={},other={},nope={},undo=[];
  var cur=null,dock=false,shutd=false,done=false,multi=null,ot=false,oldop=false,op={},quote=false,just=false,flash=null,busy='',copied='';
  var moving=0,last=0,timer=0,poll=0,ending=0,retry=0,gap=BACK,off=false,refused='',denied='',saved=false,failed='',line=Promise.resolve(),turn=0,seen=0,touched=false,down=false,dirty=false,items=[];

  /* ── 작은 도우미 ── */
  function one(s){return root.querySelector(s);}
  function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function ic(n,c){return '<span class="msr'+(c?' '+c:'')+'" aria-hidden="true">'+n+'</span>';}
  function iss(c){return c==='issue'||c==='todo';}
  function phone(){return F.phone();}
  function visible(){return D.visibilityState==='visible'&&!D.prerendering;}
  function say(t){sayEl.textContent=t;}
  function keys(o){return Object.keys(o);}
  function json(store,k){try{return JSON.parse(store.getItem(k));}catch(_){return null;}}
  function read(){var v;try{v=json(localStorage,KEY);}catch(_){}return v&&v.w&&typeof v.w==='object'?v.w:{};}
  function store(){try{if(keys(wait).length)localStorage.setItem(KEY,JSON.stringify({w:wait}));else localStorage.removeItem(KEY);saved=true;}catch(_){saved=false;}}
  function row(k){return B.items.filter(function(b){return b.k===k;})[0];}
  function it(k){return items.filter(function(i){return i.k===k;})[0];}

  /* 판 위에 기다리는 고름을 얹은 줄들. `c` 는 고른 것(빈 글이면 안 골랐다), `end` 는 더 물을 것이 없는 줄이다 */
  function look(){
    items=B.items.map(function(b){
      var e=wait[b.k],c=e?e.a:b.act;
      return {k:b.k,g:b.g,owner:b.owner,text:b.text,at:b.at,anchor:b.anchor,who:b.who,quote:b.quote,field:b.field,fixed:b.done,c:c,end:!!c||b.done,no:b.issue,
        keep:!!b.issue&&!iss(c),pend:!!e&&iss(c)&&!b.issue,bad:!!e&&!!bad[b.k],other:!e&&!!other[b.k],nope:!e&&nope[b.k]||'',used:b.used&&c===b.act};
    });
  }
  function need(){return items.filter(function(i){return i.g!=='ot';});}
  function left(){return need().filter(function(i){return !i.end;});}
  function reps(){return items.filter(function(i){return i.c==='reply'&&!i.used;});}
  function draftState(){return B.draft?B.draft.state:'';}

  /* ── 고른 것을 얹고 보내기 ── */
  /* `at` 은 함께 고른 것들의 한 시각이다. `x` 는 보냈는데 답을 못 받은 값들 — 서버가 이미 적었을 수 있어, 처음 값으로 돌아와도 걷지 않고 다시 보내 맞춘다 */
  function put(k,a,group,now,at){
    var b=row(k),old=wait[k],e;
    if(!b)return;
    delete bad[k];delete other[k];delete nope[k];
    if(a===b.act&&!fly[k]&&!(old&&(old.s||old.x))){delete wait[k];return;}      /* 서버의 값으로 돌아왔다 */
    e=wait[k]={i:Date.now()+Math.random(),a:a,r:b.rev,t:now?0:at||Date.now(),g:group||''};
    if(now)e.n=1;
    if(old&&old.x)e.x=old.x;
    mine[k]=1;
  }
  /* 고른 줄을 다시 눌러 보는 동안은 시계를 세운다. 묶은 것은 하나만 보고 있어도 함께 선다 */
  function held(k){
    var e=wait[k];
    if(!mine[k]||!e.a||e.n||flash||!cur||!wait[cur]||(phone()&&!dock))return false;
    return cur===k||!!e.g&&wait[cur].g===e.g;
  }
  function due(k){
    var e=wait[k];
    if(e.s)return 0;
    if(mine[k])return e.t+(e.n?0:K.undo);
    return e.t+(e.h?600000:K.undo+LOST);
  }
  /* 묶은 것은 함께 간다 — 두 요청으로 갈리면 이슈도 갈린다 */
  function ready(k){
    var g=wait[k].g;
    return Math.max.apply(null,[due(k),retry].concat(keys(wait).filter(function(o){return g&&wait[o].g===g&&!fly[o]&&!queued[o];}).map(due)));
  }
  function arm(){
    var now=Date.now(),next=Infinity;
    keys(wait).forEach(function(k){
      var e=wait[k],h=held(k);
      if(fly[k]||queued[k])return;
      if(mine[k]){
        if(h&&!e.s){e.h=1;return;}
        if(e.h){delete e.h;if(!e.n)e.t=now;}
      }
      next=Math.min(next,ready(k));
    });
    store();clearTimeout(timer);
    if(next<Infinity)timer=setTimeout(fire,Math.max(0,next-now));
  }
  function fire(){
    var now=Date.now();
    if(!visible())return;
    send(keys(wait).filter(function(k){return !fly[k]&&!queued[k]&&!(held(k)&&!wait[k].s)&&ready(k)<=now;}));
  }
  /* 차례로 하나씩 — 앞 요청의 답을 받고 다음을 보낸다 */
  function send(ks){
    ks.forEach(function(k){queued[k]=1;});
    line=line.then(function(){return go(ks);});
    return line;
  }
  function post(path,args){
    var b=new URLSearchParams();
    b.set('token',root.dataset.token);
    keys(args).forEach(function(k){b.set(k,args[k]);});
    return answer(fetch(WDB+'/meetings/'+B.mid+path,{method:'POST',credentials:'same-origin',cache:'no-store',keepalive:true,body:b}));
  }
  function answer(p){
    return p.then(function(r){
      return r.json().catch(function(){return {};}).then(function(j){
        if(!r.ok||j.ok===false)throw {code:r.status,why:j.why||j.error||'서버가 '+r.status+' 로 답했다'};
        return j;
      });
    },function(){throw {code:0,why:''};});
  }
  function go(ks){
    var sent={},tried={},list=[],n=++turn,whole=undo,kept;
    ks.forEach(function(k){
      var e=wait[k];
      delete queued[k];
      if(!e||fly[k])return;
      sent[k]=e.i;fly[k]=1;tried[k]=e.x;e.x=(e.x||[]).concat(e.a);list.push({key:k,act:e.a,rev:e.r,group:e.g||''});
    });
    if(!list.length)return Promise.resolve(true);
    store();trim(sent);kept=whole.slice(0,whole.length-undo.length);
    return post('/picks',{picks:JSON.stringify(list)}).then(function(j){
      gap=BACK;retry=0;off=false;refused='';
      landed(j,sent,n);
      return true;
    },function(x){
      var ks=keys(sent),parts={},sure=x.code>=400&&x.code<500;
      undo=kept.concat(undo);             /* 안 갔으니 되돌리기도 남는다 */
      ks.forEach(function(k){
        delete fly[k];
        if(sure&&wait[k]){if(tried[k])wait[k].x=tried[k];else delete wait[k].x;}
      });
      if(x.code===400||x.code===404){
        list.forEach(function(p){var g=p.group||'\n'+p.key;(parts[g]=parts[g]||[]).push(p.key);});
        if(x.code===400&&keys(parts).length>1){      /* 무엇이 걸렸는지 모른다 — 나눠 보내 나머지는 가게 한다 */
          ks.forEach(function(k){queued[k]=1;});
          return keys(parts).reduce(function(p,g){return p.then(function(ok){return go(parts[g]).then(function(y){return y&&ok;});});},Promise.resolve(true));
        }
        return drop(sent,x.why);
      }
      ks.forEach(function(k){if(wait[k]){bad[k]=1;mine[k]=1;}});
      off=!x.code;refused=x.why;
      retry=Date.now()+gap;gap=Math.min(gap*2,BACKMAX);
      arm();draw();
      return false;
    });
  }
  /* 다시 보내도 안 될 것 — 걷고 그 줄이 말한다 */
  function drop(sent,why){
    denied=why;
    keys(sent).forEach(function(k){
      if(!wait[k]||wait[k].i!==sent[k])return;
      nope[k]=wait[k].a?ACT[wait[k].a][0]:'풀기';
      delete wait[k];delete mine[k];delete bad[k];
    });
    forget(keys(nope));aim();arm();draw();
    return false;
  }
  function landed(j,sent,n){
    var was=B,now=j.board,issues={},ours={},lost=[];
    function find(b,k){return b.items.filter(function(i){return i.k===k;})[0];}
    keys(sent).forEach(function(k){
      var e=wait[k],b=find(now,k),raced=(j.raced||[]).indexOf(k)>=0;
      delete fly[k];delete bad[k];
      if(!raced&&b&&b.issue&&iss(b.act))issues[b.issue]=b.act;
      if(raced&&e&&b&&e.x.length>1&&e.x.indexOf(b.act)>=0&&b.rev>e.r&&b.rev-e.r<e.x.length){
        ours[k]=1;e.r=b.rev;e.n=1;e.t=0;delete e.x;delete e.s;      /* 답을 잃었던 내 것이 먼저 닿아 있었다 — 남의 것이 아니다 */
        return;
      }
      if(!e||e.i===sent[k])delete mine[k];
      if(raced){lost.push(k);delete wait[k];if(b)other[k]=1;return;}
      ours[k]=1;
      if(e&&e.i===sent[k])delete wait[k];
      else if(e&&b){delete e.x;if(e.a===b.act)delete wait[k];else e.r=b.rev;}       /* 가는 사이에 또 바꿨다 */
    });
    forget(lost);
    /* 묶은 이슈의 담당을 바꾸면 같은 이슈의 다른 줄도 서버에서 한 번 바뀐다 — 그것만 내가 바꾼 것으로 본다 */
    now.items.forEach(function(b){
      var a=find(was,b.k);
      if(!a||ours[b.k]||!b.issue||b.act!==issues[b.issue]||b.rev!==a.rev+1)return;
      ours[b.k]=1;
      if(wait[b.k]&&wait[b.k].r===a.rev)wait[b.k].r=b.rev;
    });
    turn++;
    if(n>=seen){seen=n;take(now,ours);}else{arm();draw();line=line.then(reload);}
  }
  /* 남이 바꿨거나 못 보낸 줄은 되돌릴 것이 아니다 — 되돌리면 남의 고름이 지워진다 */
  function forget(ks){
    undo=undo.map(function(u){
      var at=u.ks.map(function(k,n){return n;}).filter(function(n){return ks.indexOf(u.ks[n])<0;});
      return {ks:at.map(function(n){return u.ks[n];}),was:at.map(function(n){return u.was[n];})};
    }).filter(function(u){return u.ks.length;});
  }
  /* 고르는 칸이 서 있는데 지금 줄이 없고 고를 것이 다시 생겼다 */
  function aim(){
    look();
    if(!cur&&!multi&&left().length&&(!phone()||dock)){cur=first();done=false;clearTimeout(ending);}
  }
  /* 새 판 — 없어진 줄의 고름과 이미 그 값인 고름을 걷는다 */
  function take(b,ours){
    var old=B;
    B=b;
    forget(old.items.filter(function(i){var r=row(i.k);return !r||r.rev!==i.rev&&!(ours&&ours[i.k]);}).map(function(i){return i.k;}));
    keys(wait).forEach(function(k){
      var r=row(k);
      if(!r||!fly[k]&&!wait[k].s&&!wait[k].x&&wait[k].a===r.act&&(!iss(r.act)||r.issue)){delete wait[k];delete mine[k];}
    });
    if(cur&&!row(cur)){look();cur=first();}
    if(multi)multi=multi.filter(row);
    aim();arm();draw();watch();
  }
  function reload(){
    var n=turn;
    return answer(fetch(WDB+'/meetings/'+B.mid+'/picks',{credentials:'same-origin',cache:'no-store'})).then(function(j){
      if(j&&j.items&&n===turn&&!keys(fly).length)take(j);else watch();
    },watch);
  }
  /* 초안을 쓰는 동안만 스스로 묻는다. 가려지면 쉰다 */
  function watch(){
    clearTimeout(poll);
    if(draftState()==='run'&&visible())poll=setTimeout(reload,POLL);
  }
  /* 화면이 가려지거나 떠난다 — 기다리던 것을 지금 보낸다. 들여다보던 것도 보낸다 */
  function leave(){
    var ks=keys(wait).filter(function(k){return mine[k];});
    clearTimeout(poll);clearTimeout(timer);keep();
    if(!ks.length)return;
    ks.forEach(function(k){wait[k].s=1;delete wait[k].h;});
    store();go(ks);
  }
  function wake(){
    if(!visible())return;
    sync();                               /* 뒤로가기 캐시에 있던 문서는 그동안의 storage 사건을 못 받았다 */
    keys(wait).forEach(function(k){if(wait[k].s&&!fly[k])mine[k]=1;});
    retry=0;arm();
    line=line.then(reload);
  }
  /* 같은 기기의 다른 창이 적어 둔 것을 읽는다. 다른 창이 걷은 것이 있으면 참 */
  function sync(){
    var old=wait,gone=false;
    if(!saved)return false;               /* 저장소를 못 쓰는 기기에서는 이 창의 것이 전부다 */
    wait=read();
    keys(old).forEach(function(k){if(!wait[k]){gone=true;delete mine[k];}else if(wait[k].i!==old[k].i)delete mine[k];});
    return gone;
  }

  /* ── 되돌리기 ── 깨끗이 돌아가는 것만 든다. 이슈가 생기는 고름을 보내면 그것과 그 앞의 것이 빠진다 */
  function was(k){var e=wait[k],b=row(k);return {a:e?e.a:b.act,g:e?e.g:'',r:b.rev};}
  function trim(sent){
    var at=-1;
    undo.forEach(function(u,x){
      if(u.ks.some(function(k){var b=row(k);return sent[k]&&b&&(iss(wait[k].a)&&!b.issue||b.act==='field');}))at=x;
    });
    undo=undo.slice(at+1);
  }
  function back(still){
    var u=undo.pop(),at=Date.now();
    if(!u)return;
    clearTimeout(moving);moving=0;clearTimeout(ending);F.buzz();
    u.ks.forEach(function(k,n){           /* 이미 서버에 간 것(판 번호가 올랐다)만 곧바로 되보낸다. 안 간 것과 아직 없는 이슈는 처음처럼 기다린다 */
      var o=u.was[n],b=row(k);
      if(b)put(k,o.a,o.g,(!!fly[k]||!wait[k]&&b.rev!==o.r)&&(!iss(o.a)||!!b.issue),at);
    });
    flash=null;cur=u.ks[0];last=0;done=false;
    say('되돌렸다');
    if(phone()&&!dock)show(cur);else{arm();draw();see(still);}
  }

  /* ── 고르기 ── */
  function first(){var l=left()[0];return l?l.k:null;}
  function next(from){
    var q=from.g==='ot'?items.filter(function(i){return i.g==='ot';}):need(),at=q.indexOf(from),n;
    if(from.g==='ot'&&!ot)return null;
    n=q.slice(at+1).concat(q.slice(0,at)).filter(function(i){return !i.end;})[0];
    return n?n.k:from.g==='ot'?first():null;
  }
  function choose(c,still){
    var i=it(cur),now=Date.now(),k=cur;
    if(!i||moving||multi||now-last<K.again)return;
    last=now;F.buzz();clearTimeout(ending);
    undo.push({ks:[k],was:[was(k)]});
    if(i.c===c){
      put(k,'');arm();draw();
      say('골랐던 것을 풀었다'+(i.no?'. 이슈 #'+i.no+' 은 남아 있다':''));
      return;
    }
    put(k,c);done=false;flash=k;arm();draw();
    say(ACT[c][0]+' 골랐다. '+left().length+'건 남음');
    moving=setTimeout(function(){
      moving=0;flash=null;quote=false;cur=next(it(k)||i);
      if(!cur)finish();
      arm();draw();see(still);
    },DWELL);
  }
  /* 다 골랐고 쓸 초안도 없다 — 되돌리는 시간 뒤에 고르는 칸이 내려간다 */
  function finish(){
    clearTimeout(ending);
    ending=setTimeout(function(){
      if(cur||multi||reps().length)return;
      undo=[];if(dock)lower();else draw();
    },K.undo);
  }
  function bulk(){
    var r=left().filter(function(i){return i.g==='un';}),at=Date.now();
    if(!r.length||moving)return;
    F.buzz();clearTimeout(ending);
    undo.push({ks:r.map(function(i){return i.k;}),was:r.map(function(i){return was(i.k);})});
    r.forEach(function(i){put(i.k,'drop','',false,at);});
    look();cur=first();last=Date.now();
    if(!cur)finish();
    say(r.length+'건을 버렸다');
    if(phone()&&!dock)show(cur);else{arm();draw();see();}
  }
  function bind(){
    var ks=multi,at=Date.now();
    if(!ks||ks.length<2)return;
    F.buzz();
    undo.push({ks:ks,was:ks.map(was)});
    ks.forEach(function(k){put(k,'issue','g'+ks[0]+at,false,at);});
    multi=null;look();cur=first();last=Date.now();
    if(!cur)finish();
    say(ks.length+'건을 이슈 하나로 담는다');
    arm();draw();see();
  }
  function whoami(name){
    if(busy)return;
    busy='me';failed='';draw();
    line=line.then(function(){turn++;return post('/me',{name:name});}).then(function(j){
      turn++;busy='';just=true;
      say(name+' 의 몫을 앞에 세웠다');take(j.board);cur=first();arm();draw();see();
    }).catch(function(x){
      busy='';failed=x.why||'연결이 끊겨 저장하지 못했다';draw();
      if(x.code===409)return reload();
    });
  }
  /* 회신 초안 — 기다리는 고름을 먼저 보내고 답을 받은 뒤에 쓰게 한다. `n` 이 있으면 써 둔 글을 임시보관함에 다시 넣는 것이다 */
  function draft(n){
    var ids={};
    if(busy)return;
    busy=n?'save':'draft';failed='';clearTimeout(ending);
    if(!n){
      keys(wait).forEach(function(k){ids[k]=wait[k].i;});
      send(keys(wait).filter(function(k){return !fly[k]&&!queued[k];}));
    }
    draw();
    line=line.then(function(){            /* 그사이 새로 고른 것은 다음 초안의 몫이라 기다리지 않는다 */
      if(keys(ids).some(function(k){return wait[k]&&wait[k].i===ids[k];}))throw {why:'고른 것을 아직 못 보냈다. 이어진 뒤에 다시 누른다'};
      turn++;
      return post('/reply',n?{save:n}:{});
    }).then(function(j){
      turn++;busy='';
      if(!n){
        undo=undo.filter(function(u){return u.ks.every(function(k){return wait[k];});});
        if(!left().length&&!multi&&!keys(wait).length){cur=null;if(dock){shutd=true;lower();scrollTo(0,0);}}
      }
      take(j.board);
      say(draftState()==='run'?'회신 초안을 쓰는 중이다':draftState()==='done'?'임시보관함에 넣었다':'');
    }).catch(function(x){
      busy='';failed=x.why||'연결이 끊겨 누르지 못했다. 다시 누른다';draw();
      if(x.code===409)return reload();
    });
  }
  function copy(){
    var text=B.draft?B.draft.text:'',pv=one('.mtp-pv');
    function tell(t){copied=t;draw();setTimeout(function(){copied='';draw();},1500);}
    function mark(){var r=D.createRange(),s=getSelection();r.selectNodeContents(pv);s.removeAllRanges();s.addRange(r);tell('글을 골라 두었다');}
    try{navigator.clipboard.writeText(text).then(function(){tell('복사했다');},mark);}catch(_){mark();}
  }

  /* ── 폰의 고르는 칸 ── 하단 줄과 ＋ 를 비키게 하고 그 자리에 선다. 뒤로 한 번과 「나중에」는 같은 일이다 */
  function show(k,quiet){
    cur=k;dock=true;shutd=done=false;quote=false;
    if(!quiet){dockEl.classList.remove('in');void dockEl.offsetWidth;dockEl.classList.add('in');}
    arm();draw();see();
  }
  function lower(){dock=false;cur=null;multi=null;arm();draw();}
  function shut(){
    var had=dockEl.contains(D.activeElement)||pickEl.contains(D.activeElement);
    shutd=true;lower();
    scrollTo(0,0);                        /* 접힌 한 줄은 회의 제목 바로 밑이다 */
    say('고른 것은 그대로 있다');
    var o=one('[data-a=open]');
    if(o&&had)o.focus({preventScroll:true});
  }
  function foot(){
    var on=dock&&phone(),h=D.documentElement.classList;
    if(h.contains('foot-off')===on)return;
    h.toggle('foot-off',on);nudge();
  }
  function nudge(){try{if(W.parent!==W)W.parent.wdStage.here();}catch(_){}}
  /* 알림에서 바로 온 문서는 첫 누름 뒤에 기록 칸을 쌓는다 — 누름 없이 쌓으면 안드로이드 Chrome 의 뒤로가 이 문서를 건너뛴다(web/backlayer.js) */
  function hold(){
    var S=history.state;
    if(W.wdBack&&(touched||S&&S.bk>0))W.wdBack.panel(dockEl,shut,function(){return dock&&phone();},true);
  }

  /* ── 굴리기 ── */
  function roof(){                        /* 위에 붙박이로 선 줄의 아랫변 */
    var t=D.querySelector('body>.top'),p=t&&getComputedStyle(t);
    return p&&p.display!=='none'&&/fixed|sticky/.test(p.position)?t.getBoundingClientRect().bottom:0;
  }
  function floor(){                       /* 아래에 붙은 것의 높이 — 폰은 고르는 칸, 좁은 창은 하단 줄 */
    var n=phone()&&dock?dockEl:D.querySelector('body>nav'),r=n&&n.getBoundingClientRect();
    return r&&(n===dockEl||getComputedStyle(n).position==='fixed'&&r.height&&r.top>innerHeight/2)?innerHeight-r.top:0;
  }
  function calm(){return matchMedia('(prefers-reduced-motion: reduce)').matches;}
  /* `still` 은 고르는 칸을 마우스로 누른 뒤다 — 칸이 위에 붙기 전에 쪽을 굴리면 누르던 단추가 달아난다. 지금 줄의 글은 칸이 들고 있다 */
  function see(still){
    var c=one('.mtp-it.cur'),p=one('.mtp-panel'),r,top,bot,to=null;
    if(!c||still&&!phone()&&p&&p.getBoundingClientRect().top>9)return;
    r=c.getBoundingClientRect();bot=innerHeight-floor()-16;
    if(phone()){
      top=roof();
      if(r.bottom>bot)to=scrollY+r.top-top-Math.min((bot-top)*.35,120);else if(r.top<top+8)to=scrollY+r.top-top-64;
      if(to!==null)scrollTo({top:Math.max(0,to),behavior:calm()?'auto':'smooth'});
      return;
    }
    if(r.bottom>bot)scrollBy(0,r.bottom-bot);
    r=c.getBoundingClientRect();top=p?p.getBoundingClientRect().bottom+8:roof()+8;
    if(r.top<top)scrollBy(0,r.top-top);
  }

  /* ── 그리기 ── */
  function setl(t){return '<a class="mtp-setl" href="'+WDB+'/settings#sec-g-meetings">'+t+'</a>';}
  function sum(g){
    var out=ORD.concat('field','').map(function(c){
      var n=items.filter(function(i){return i.end&&i.c===c&&(g?i.g===g:i.g!=='ot'||c);}).length;
      return n?(c==='field'?'현장 마무리':c?ACT[c][4]:'완료 표시')+' '+n:'';
    });
    return out.filter(Boolean).join(' · ');
  }
  /* 단추가 지금 하는 일 — 고른 줄을 바꿀 때는 이미 생긴 이슈가 어떻게 되는지 말한다. [폰, 데스크톱] */
  function cap(i,c){
    var d=[ACT[c][3],ACT[c][2]];
    if(flash)return d;
    if(i.c===c)return i.no&&!i.keep?['풀면 이슈 남음','다시 누르면 풀린다. 이슈 #'+i.no+' 은 남는다']:['누르면 풀림','다시 누르면 풀린다'];
    if(!i.no)return d;
    if(iss(c))return i.keep?['남은 이슈 잇기','이슈 #'+i.no+' 을 다시 잇는다. 새로 안 생긴다']:['담당만 바뀜','이슈 #'+i.no+' 의 담당만 바뀐다'];
    return i.keep?d:['이슈는 남음','이슈 #'+i.no+' 은 닫히지 않고 남는다'];
  }
  function tail(i,on){
    var p=[],h=i.c&&i.c!=='field'?ic(ACT[i.c][1])+'<b>'+ACT[i.c][0]+'</b>':'';
    if(i.fixed&&!i.c)return ic('check_circle')+'회의록에 완료 표시';
    if(i.bad)return ic('warning','mtp-need')+'<b>'+(i.c?ACT[i.c][0]:'풀기')+'</b> 아직 못 보냈다';
    if(i.nope)return ic('warning','mtp-need')+'<b>'+i.nope+'</b> 서버가 받지 않았다';
    if(i.other)return ic('warning','mtp-need')+'<b>'+(i.c==='field'?'현장 마무리':i.c?ACT[i.c][0]:'안 고름')+'</b> · 다른 화면에서 먼저 골랐다';
    if(i.c==='field')return ic('hourglass_top')+'<span>현장 마무리 #'+i.field+' 에서 정한다</span>';
    if(!i.c){
      if(i.keep)return '고르기 전 · 이슈가 남아 있다';
      if(i.owner&&!(i.g==='me'&&i.owner===B.me))p.push(esc(i.owner));      /* 내 몫 묶음에서 내 이름은 되풀이다 */
      if(!on&&i.at)p.push('원문 '+i.at);
      return p.length?'<span>'+p.join(' · ')+'</span>':'';
    }
    if(i.keep)return h+' · 이슈가 남아 있다';
    if(i.pend)return h+' · 이슈는 아직 안 생겼다';
    if(i.c==='reply')return h+(i.used?' · 초안에 들었다':' · 담았다');
    return h;
  }
  function link(no,t,name){return '<a class="mtp-no" href="'+WDB+'/issues/'+no+'"'+(name?' aria-label="'+name+'"':'')+'>'+t+'</a>';}
  function item(i,ph){
    var on=cur===i.k&&(!ph||dock),t,h,lk;
    if(multi){
      if(i.end||i.no)return '';
      on=multi.indexOf(i.k)>=0;
      return '<li class="mtp-it mu'+(on?' on':'')+'"><button type="button" class="mtp-hit" data-a="mark" data-k="'+esc(i.k)+'" role="checkbox" aria-checked="'+on+'"><span class="mtp-box">'
        +(on?ic('check'):'')+'</span><span><span class="mtp-tx">'+esc(i.text)+'</span><span class="mtp-tl">'+tail(i)+'</span></span></button></li>';
    }
    lk=i.no?link(i.no,'이슈 #'+i.no):i.c==='field'?link(i.field,'열기','현장 마무리 이슈 열기'):'';
    t=tail(i,on&&ph);
    h='<span class="mtp-tx">'+esc(i.text)+'</span>'+(t?'<span class="mtp-tl">'+t+'</span>':'');
    if(i.fixed)return '<li class="mtp-it got'+(lk?' lk':'')+'"><div class="mtp-hit ro">'+h+'</div>'+lk+'</li>';
    h='<li class="mtp-it'+(on?' cur':'')+(i.c?' got':'')+(i.bad||i.nope?' bad':'')+(lk?' lk':'')+'"><button type="button" class="mtp-hit" data-a="cur" data-k="'+esc(i.k)+'"'
      +(on?' aria-current="true"':'')+'>'+h+'</button>'+lk;
    if(on&&ph&&i.at&&i.quote){
      h+='<button type="button" class="mtp-src" data-a="src" aria-expanded="'+quote+'">'+ic('schedule')+'<span>원문 '+i.at+(quote?' 접기':' 보기')+'</span></button>';
      if(quote)h+='<div class="mtp-quote"><span class="mtp-meta">'+(i.who?esc(i.who)+' · ':'')+i.at+'</span>'+esc(i.quote)+'<a class="mtp-go" data-a="raw" href="#t'+i.anchor+'">원문 전체에서 보기</a></div>';
    }
    return h+'</li>';
  }
  function fold(a,v,open,html){
    return '<button type="button" class="mtp-fold" data-a="'+a+'"'+(v?' data-v="'+v+'"':'')+' aria-expanded="'+open+'"><span>'+html+'</span>'+ic(open?'expand_less':'expand_more')+'</button>';
  }
  function list(a,ph){return '<ul>'+a.map(function(i){return item(i,ph);}).join('')+'</ul>';}
  function group(g,name,ph){
    var a=items.filter(function(i){return i.g===g;}),n=a.filter(function(i){return !i.end;}).length,b='';
    if(!a.length||multi&&!n)return '';
    /* 넷이 넘는 묶음은 다 고르고 다음 묶음으로 넘어가면 한 줄로 접힌다 */
    if(!n&&a.length>3&&!op[g]&&!a.some(function(i){return i.k===cur;}))return '<section class="mtp-grp">'+fold('og',g,false,'<b>'+name+'</b> <span class="mtp-meta">'+sum(g)+'</span>')+'</section>';
    if(g==='un'&&n>=3&&!multi)b='<div class="mtp-bk"><button type="button" class="btn sm ghost mtp-out" data-a="bulk">'+ic('do_not_disturb_alt')+'남은 '+n+'건 모두 버림</button><span class="mtp-meta">되돌리기 한 번으로 모두 돌아온다</span></div>';
    return '<section class="mtp-grp"><div class="mtp-gh"><h3>'+name+'</h3><span>'+(n?n+'건 남음':sum(g))+'</span></div>'+list(a,ph)+b+'</section>';
  }
  function others(ph){
    var a=items.filter(function(i){return i.g==='ot';}),names=[];
    if(!a.length)return '';
    a.forEach(function(i){if(names.indexOf(i.owner)<0)names.push(i.owner);});
    return '<section class="mtp-grp">'+fold('ot','',ot,'<b>남의 몫 '+a.length+'건</b> <span class="mtp-meta">'+esc(names.slice(0,2).join(', '))+(names.length>2?' 외 '+(names.length-2):'')+'</span>')+(ot?list(a,ph):'')+'</section>';
  }
  function olds(){                        /* 다시 정리한 뒤 짝을 못 찾은 기록 — 읽기만 한다 */
    var a=B.old;
    if(!a.length||multi)return '';
    return '<section class="mtp-grp">'+fold('old','',oldop,'<b>앞 정리에서 고른 것 '+a.length+'건</b> <span class="mtp-meta">읽기만</span>')
      +(oldop?'<p class="mtp-meta mtp-oldw">다시 정리하며 글이 바뀌어 위의 줄과 짝을 못 찾았다. 기록과 이슈는 그대로 있다.</p><ul>'+a.map(function(o){
        var i={c:o.act,no:o.issue,keep:!!o.issue&&!iss(o.act),used:o.used,field:o.field||''};
        return '<li class="mtp-it got'+(o.issue?' lk':'')+'"><div class="mtp-hit ro"><span class="mtp-tx">'+esc(o.text)+'</span><span class="mtp-tl">'
          +(o.act==='field'?ic('hourglass_top')+'현장 마무리에서 정한다':tail(i))+'</span></div>'+(o.issue?link(o.issue,'이슈 #'+o.issue):'')+'</li>';
      }).join('')+'</ul>':'')+'</section>';
  }
  function notes(ph){
    var where='이 '+(ph?'폰':'기기'),no=keys(nope).length?'<div class="mtp-note warn" role="status">'+ic('warning')+'<div><b>서버가 받지 않은 것이 있다</b><p>'+esc(denied)+'. 그 줄은 고르기 전 값으로 돌아왔다.</p></div></div>':'';
    if(!keys(bad).length)return no;
    return no+(off?'<div class="mtp-note warn" role="status">'+ic('warning')+'<div><b>연결이 끊겼다</b><p>고른 것은 '+where+'에 남아 있고, 이어지면 저절로 보낸다.</p></div></div>'
      :'<div class="mtp-note warn" role="status">'+ic('warning')+'<div><b>고른 것을 적지 못했다</b><p>'+esc(refused)+'. 고른 것은 '+where+'에 남아 있고 다시 보낸다.</p></div></div>');
  }
  function picks(ph){
    var L=left(),N=need(),got=N.filter(function(i){return i.end;}).length,h=notes(ph),t,u;
    if(!items.length)return B.old.length?h+'<section class="card mtp-card">'+olds()+'</section>':'';
    if(ph?shutd||!L.length&&done:!L.length&&done){
      t=L.length?'<b class="mtp-st mtp-need">'+ic('priority_high')+'고를 할 일 '+L.length+'건</b>'
        :N.length?(reps().length||draftState()==='fail'?'<b>고른 할 일 '+N.length+'건</b>':'<b class="mtp-st mtp-ok">'+ic('check_circle')+'할 일을 다 골랐다</b>')
        :'<b>남의 몫 '+items.length+'건</b>';
      u=L.length?['me','un'].map(function(g){
        var c=L.filter(function(i){return i.g===g;}).length;
        return c?(g==='me'?(B.named?'내 몫 ':'안 고른 것 '):'담당 미정 ')+c:'';
      }).filter(Boolean).join(' · ')+(got?'<br>고른 '+got+'건은 그대로 있다':''):N.length?sum():esc(B.me)+'의 몫과 담당 미정은 없다';
      return h+'<section class="card mtp-card"><h2 class="mtp-vh">할 일 고르기</h2>'+fold('open','',false,t+'<br><span class="mtp-meta">'+u+'</span>')+'</section>';
    }
    h+='<section class="card mtp-card"><h2 class="mtp-vh">할 일 고르기</h2>';
    if(failed&&!B.draft&&!reps().length)h+='<p class="mtp-err" role="alert">'+esc(failed)+'</p>';
    if(!B.named){
      if(!multi)h+='<div class="mtp-who"><b>나는 누구인가</b> <span class="mtp-meta">한 번 고르면 다음부터 내 몫이 먼저 선다</span><div class="mtp-opts">'+B.people.map(function(n){
        return '<button type="button" data-a="me" data-v="'+esc(n)+'"'+(busy?' disabled':'')+'>'+esc(n)+'</button>';
      }).join('')+setl('여기 없다. 설정에서 적기')+'</div></div>';
      h+=group('me','할 일',ph);
    }else{
      if(just)h+='<div class="mtp-who" role="status"><b>'+esc(B.me)+'</b> 을 나로 저장했다. 다음 회의록부터 묻지 않는다.<br>'+setl('잘못 골랐으면 설정에서 고치기')+'</div>';
      h+=group('me','내 몫',ph)+group('un','담당 미정',ph)+(multi?multiOthers(ph):others(ph));
    }
    h+=olds();
    if(!multi&&items.filter(function(i){return !i.end&&!i.no;}).length>1)h+='<section class="mtp-grp"><button type="button" class="mtp-bulk" data-a="multi">여럿을 이슈 하나로 묶기</button></section>';
    if(B.named&&!just&&!multi)h+='<section class="mtp-grp mtp-mew"><span class="mtp-meta">'+esc(B.me)+(items.some(function(i){return i.g==='me';})?'의 몫을 앞에 세웠다':'의 몫은 없다')+'</span>'+setl('이름 고치기')+'</section>';
    return h+'</section>';
  }
  function multiOthers(ph){return ot?group('ot','남의 몫',ph):'';}       /* 접어 둔 것은 묶을 때도 접힌 채다 */
  function mbtn(){return '<button type="button" class="btn mtp-cta" data-a="one"'+(multi.length<2?' disabled':'')+'>이슈 하나로 담기 · '+multi.length+'건</button>';}
  function press(t,cls){return '<button type="button" class="btn '+cls+'" data-a="draft"'+(busy?' disabled aria-busy="true"':'')+'>'+(busy==='draft'?'쓰기를 시작하는 중':t)+'</button>';}
  function cta(){                         /* 다 고른 자리의 채운 단추 — 담아 두고 안 쓴 초안이 있을 때만 */
    var n=reps().length,t=draftState();
    return n&&t!=='run'&&t!=='fail'?press((t?'새 초안 쓰기':'회신 초안 쓰기')+' · '+n+'건','mtp-cta'):'';
  }
  function ctaInPlace(ph){return !!cta()&&(ph?dock&&!cur&&!multi:!left().length&&!cur&&!done&&!multi);}
  function reply(ph){
    var r=reps().length,d=B.draft||{},t=d.state,b='',taken=ctaInPlace(ph),main=taken?'ghost mtp-out':'mtp-cta';
    if(!t&&(!r||taken&&!failed))return '';      /* 고르는 칸이 같은 말과 단추를 들고 있으면 카드를 겹쳐 세우지 않는다 */
    function title(icon,cls,text,role){return '<h3'+(role?' role="'+role+'"':'')+(cls==='mtp-bad'?' class="mtp-bad"':'')+'>'+ic(icon,cls)+text+'</h3>';}
    function body(){return (d.subject?'<p class="mtp-sj">'+esc(d.subject)+'</p>':'')+'<p class="mtp-pv">'+esc(d.text)+'</p>';}
    var pics=B.pics?'<p class="mtp-meta">'+esc(B.pics)+'</p>':'';      /* 보내기 전에 읽는 말이라 단추 앞이다 */
    function cp(cls){return '<button type="button" class="btn '+cls+'" data-a="copy">'+ic('content_copy')+(copied||'글 복사')+'</button>';}
    if(t==='run')b=title('progress_activity','spin mtp-mut','회신 초안을 쓰는 중','status')+'<p class="mtp-meta">보통 1분에서 3분 걸린다. 화면을 닫아도 된다. 다 되면 알림이 온다.</p>';
    else if(t==='done')b=title('mail','mtp-ok','회신 초안이 임시보관함에 있다')+body()+'<p class="mtp-meta">보내기 전에 읽어 본다. 보내는 것은 사람이다.</p>'+pics+'<div class="mtp-bt">'
      +(d.url?'<a class="btn '+main+'" href="'+esc(d.url)+'" target="_blank" rel="noopener">Gmail 에서 열기</a>':cp(main))+'</div>';
    else if(t==='kept'&&d.nomail)b=title('mail','mtp-ok','회신 글을 써 두었다')+body()+'<p class="mtp-meta">보내기 전에 읽어 본다. 보내는 것은 사람이다.</p>'+pics+'<div class="mtp-bt">'+cp(main)+'</div>';
    else if(t==='kept')b=title('warning','mtp-need','글은 썼는데 임시보관함에 못 넣었다','status')+'<p>'+esc(d.why)+'</p>'+body()
      +'<p class="mtp-meta">글은 이 회의록에 남아 있다. 다시 넣어도 글을 새로 쓰지 않는다.</p>'+pics+'<div class="mtp-bt"><button type="button" class="btn '+main+'" data-a="resave"'+(busy?' disabled aria-busy="true"':'')+'>'
      +(busy==='save'?'넣는 중':'임시보관함에 다시 넣기')+'</button>'+cp('ghost mtp-out')+'</div>';
    else if(t==='fail')b=title('warning','mtp-bad','회신 글을 못 썼다','alert')+'<p>'+esc(d.why)+'</p>'+(r?'<p class="mtp-meta">고른 '+r+'건은 그대로 있다.</p><div class="mtp-bt">'+press('다시 쓰기','mtp-cta')+'</div>':'');
    if(r&&t!=='run'&&t!=='fail')b=(b?'<div class="mtp-part">'+b+'</div>':'')+title('mail','mtp-mut',t?'초안에 안 든 것 '+r+'건':left().length?'회신 초안에 담은 것 '+r+'건':'회신 초안 '+r+'건을 아직 안 썼다')
      +(taken?'':(t?'':pics)+'<div class="mtp-bt">'+press(t?'새 초안 쓰기':'회신 초안 쓰기',left().length||t?'ghost mtp-out':'mtp-cta')+'</div>');
    if(r&&t==='run')b+='<p class="mtp-meta">'+r+'건은 다음 초안에 든다.</p>';
    if(failed)b+='<p class="mtp-err" role="alert">'+esc(failed)+'</p>';
    return b;
  }
  function undoBtn(kbd){
    var u=undo[undo.length-1];
    return u?'<button type="button" class="mtp-undo" data-a="undo"'+(kbd?' aria-keyshortcuts="Control+Z"':'')+'>'+ic('undo')+(u.ks.length>1?u.ks.length+'건 ':'')+'되돌리기'+(kbd?' <kbd>Ctrl+Z</kbd>':'')+'</button>':'';
  }
  function word(i){                       /* 고르는 칸의 한마디 — 고른 줄을 다시 눌렀을 때는 그 줄의 말이다 */
    var n=left().length,r=reps().length,u=undo[undo.length-1],w='';
    if(i&&!flash){
      if(i.c==='field')return '여기서 고르면 현장 마무리에서는 안 묻는다';
      if(i.no)return '이슈 #'+i.no+(i.keep?' 이 남아 있다':' 이 이미 있다');
      if(i.pend)return '이슈는 아직 안 생겼다';
      if(i.c)return '바꾸거나 푼다';
    }
    if(u&&items.some(function(x){return x.pend&&u.ks.indexOf(x.k)>=0;}))w='<br>이슈는 아직 안 생겼다';
    if(n)return n+'건 남음'+w;
    if(r)return draftState()==='run'?r+'건은 다음 초안에 든다':'<b class="mtp-st mtp-need">'+ic('mail')+'회신 초안 '+r+'건을 아직 안 썼다</b>';
    return '다 골랐다'+w;
  }
  function dockHtml(){
    var i=it(cur),later=left().length||reps().length;
    if(multi)return '<div class="mtp-dh"><button type="button" class="mtp-x" data-a="unmulti">'+ic('close')+'그만</button><span class="mtp-n">묶을 줄을 둘 이상 누른다</span></div>'+mbtn();
    return '<div class="mtp-dh"><button type="button" class="mtp-x" data-a="close" aria-label="'+(later?'나중에 — 고른 것은 그대로 남는다':'닫기')+'">'+ic('close')+(later?'나중에':'닫기')+'</button><span class="mtp-n">'+word(i)+'</span>'+undoBtn()+'</div>'
      +(i?'<div class="mtp-ch4">'+ORD.map(function(c){return '<button type="button" data-a="pick" data-v="'+c+'" aria-pressed="'+(i.c===c)+'">'+ic(ACT[c][1])+ACT[c][0]+'<small>'+cap(i,c)[0]+'</small></button>';}).join('')+'</div>':cta());
  }
  function panel(){
    var i=it(cur),q;
    if(!items.length||done&&!left().length&&!cur)return '';
    if(multi)return '<section class="card mtp-card mtp-panel"><div class="mtp-ph"><span>묶을 줄을 둘 이상 누른다</span><button type="button" class="mtp-undo" data-a="unmulti">그만</button></div>'+mbtn()+'</section>';
    if(!i)return left().length?'':'<section class="card mtp-card mtp-panel"><div class="mtp-ph"><span>'+word()+(reps().length?'':' · '+sum())+'</span>'+undoBtn(1)+'</div>'+cta()+'</section>';
    q=i.at&&i.quote?(i.who?esc(i.who)+' ':'')+'<a href="#t'+i.anchor+'">'+i.at+'</a> '+esc(i.quote):'';
    return '<section class="card mtp-card mtp-panel" aria-label="고르기"><div class="mtp-ph"><span>'+word(i)+'</span>'+undoBtn(1)+'</div><p class="mtp-cur">'+esc(i.text)+'</p><div class="mtp-cq"><span class="mtp-tx">'+q+'</span></div><div class="mtp-chl">'
      +ORD.map(function(c,n){return '<button type="button" data-a="pick" data-v="'+c+'" aria-pressed="'+(i.c===c)+'" aria-keyshortcuts="'+(n+1)+'">'+ic(ACT[c][1])+'<span>'+ACT[c][0]+'<small>'+cap(i,c)[1]+'</small></span><kbd>'+(n+1)+'</kbd></button>';}).join('')+'</div></section>';
  }
  /* 바뀐 조각만 간다. 누른 단추가 갈리면 같은 단추로 초점을 돌려준다 */
  function part(el,html){
    var f=D.activeElement,d=f&&el.contains(f)?f.dataset:null,t;
    if(el.__h===html)return;
    el.__h=html;el.innerHTML=html;
    if(!d||!d.a)return;
    t=Array.prototype.filter.call(el.querySelectorAll('[data-a="'+d.a+'"]'),function(b){return b.dataset.v===d.v&&b.dataset.k===d.k;})[0]||el.querySelector('button:not([disabled])');
    if(t)t.focus({preventScroll:true});
  }
  function draw(){
    var ph=phone(),R,ahead;
    if(down){dirty=true;return;}
    dirty=false;look();
    R=reply(ph);
    part(pickEl,ph?picks(ph):panel()+picks(ph));
    part(repEl,R);repEl.hidden=!R;
    ahead=!left().length&&(shutd||done)&&reps().length>0;      /* 안 쓴 초안이 남은 일이면 그것이 먼저 선다 */
    if(ahead!==(repEl.nextElementSibling===pickEl))root.insertBefore(ahead?repEl:pickEl,ahead?pickEl:repEl);
    dockEl.hidden=!(dock&&ph);
    if(!dockEl.hidden)part(dockEl,dockHtml());
    root.classList.toggle('docked',!dockEl.hidden);
    buttons();foot();hold();
  }
  /* 「확인함으로」 — 다 고르고 안 쓴 초안이 없으면 저절로 확인된 것이라 거둔다. 못 고르는 회의록(내 몫과 미정이 없다)과 이 판 전의
     회의록(`since` 가 비었다)은 저절로 확인되지 않아 늘 선다 */
  function buttons(){
    var more=left().length||reps().length,gone=!!B.since&&need().length>0&&!more,w=D.querySelector('.mt-seen>.meta');
    Array.prototype.forEach.call(D.querySelectorAll('.mt-pc,.mt-seen,.fabact[data-fab-pact="seen"]'),function(f){f.hidden=gone;});
    if(w)w.textContent=more?'남은 할 일은 버리지 않고 그대로 둔다':'다 읽었으면 누른다';
  }

  /* ── 누르기 ── */
  var DO={
    pick:function(b){choose(b.dataset.v,true);},
    undo:function(){back(true);},
    cur:function(b){
      if(moving||multi)return;
      if(phone()&&!dock){show(b.dataset.k);return;}
      if(cur!==b.dataset.k)quote=false;
      cur=b.dataset.k;done=false;clearTimeout(ending);arm();draw();see();
    },
    src:function(){quote=!quote;draw();see();},
    raw:function(b){                      /* 칸을 걷은 뒤에 뛴다 — 겹치면 되감기가 뛴 자리를 되돌린다 */
      var h=b.getAttribute('href');
      shut();
      (W.wdBack?W.wdBack.after:function(f){f();})(function(){location.hash=h;});
    },
    close:shut,
    open:function(){
      var k=first();
      shutd=done=false;
      if(!need().length)ot=true;
      if(phone()&&(k||cta()))show(k);else{cur=k;arm();draw();see();}
    },
    ot:function(){ot=!ot;draw();},
    old:function(){oldop=!oldop;draw();},
    og:function(b){op[b.dataset.v]=1;draw();},
    bulk:bulk,
    me:function(b){whoami(b.dataset.v);},
    multi:function(){
      multi=[];
      if(phone()&&!dock)show(null);else{cur=null;arm();draw();}
    },
    unmulti:function(){multi=null;cur=first();if(!cur&&!cta()&&dock)lower();else{arm();draw();see();}},
    mark:function(b){var x=multi.indexOf(b.dataset.k);if(x<0)multi.push(b.dataset.k);else multi.splice(x,1);draw();},
    one:bind,
    draft:function(){draft();},
    resave:function(){draft(B.draft.n);},
    copy:copy
  };
  function free(){down=false;if(dirty)draw();}
  root.addEventListener('pointerdown',function(e){if(!e.button)down=true;});
  ['pointerup','pointercancel'].forEach(function(n){W.addEventListener(n,function(){if(down)setTimeout(free,60);},true);});
  root.addEventListener('click',function(e){
    var b=e.target.closest('[data-a]');
    down=false;
    if(!b||b.disabled){if(dirty)draw();return;}
    if(b.tagName==='A'){if(e.ctrlKey||e.metaKey||e.shiftKey)return;e.preventDefault();}
    touched=true;DO[b.dataset.a](b);
    if(dirty)draw();
  });
  D.addEventListener('click',function(){if(!touched){touched=true;hold();}},true);

  /* ── 키보드 ── 넓은 창에서만. 고르는 칸이 화면 밖이면 첫 누름은 칸을 데려오기만 한다 — 안 보이는 줄을 고르지 않게 */
  function over(){var Z=W._kb0;return Z.layered?Z.layered():!!D.querySelector('dialog[open],details.rowmenu[open],html.sw-open,.sheet.on');}
  function step(d){
    var v=Array.prototype.slice.call(root.querySelectorAll('.mtp-hit[data-a=cur]')),at=v.findIndex(function(b){return b.dataset.k===cur;}),n;
    n=v[at<0?0:Math.max(0,Math.min(v.length-1,at+d))];
    if(!n||moving)return;
    cur=n.dataset.k;done=false;clearTimeout(ending);arm();draw();
    n=Array.prototype.filter.call(root.querySelectorAll('.mtp-hit[data-a=cur]'),function(b){return b.dataset.k===cur;})[0];
    n.focus({preventScroll:true});see();
  }
  W.addEventListener('keydown',function(e){
    var Z=W._kb0,t=e.target,h=D.body.classList,c,p,r;
    if(e.defaultPrevented||e.isComposing||phone()||!Z||Z.isEdit(t)||h.contains('hk-g')||h.contains('hinting')||over())return;
    c=Z.ch(e);
    if((e.ctrlKey||e.metaKey)&&!e.altKey&&!e.shiftKey&&c==='z'){if(undo.length){e.preventDefault();e.stopPropagation();back();}return;}
    if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey||multi||!items.length)return;
    if((e.key==='ArrowDown'||e.key==='ArrowUp')&&pickEl.contains(t)){e.preventDefault();e.stopPropagation();step(e.key==='ArrowDown'?1:-1);return;}
    if(!D.documentElement.classList.contains('hkon'))return;
    if(c==='j'||c==='k'){if(one('.mtp-hit[data-a=cur]')){e.preventDefault();e.stopPropagation();step(c==='j'?1:-1);}return;}
    if(/^[1-5]$/.test(c)&&cur){
      e.preventDefault();e.stopPropagation();
      if(e.repeat)return;
      p=one('.mtp-panel');r=p.getBoundingClientRect();
      if(r.top<-1||r.bottom>innerHeight&&r.top>innerHeight/2)p.scrollIntoView({block:'nearest'});else choose(ORD[c-1]);
    }
  },true);

  /* ── 오가기 ── */
  D.addEventListener('visibilitychange',function(){if(D.visibilityState==='hidden')leave();else wake();});
  W.addEventListener('pagehide',leave);
  W.addEventListener('pageshow',function(e){if(e.persisted)wake();});
  D.addEventListener('prerenderingchange',wake);
  W.addEventListener('online',function(){retry=0;gap=BACK;arm();});
  W.addEventListener('storage',function(e){           /* 같은 기기의 다른 창이 고르거나 되돌리거나 보냈다 */
    var gone;
    if(e.key!==KEY)return;
    gone=sync();arm();draw();
    if(gone)line=line.then(reload);
  });
  /* 칸을 편 채 새로 읽거나 다녀오면 보던 줄로 돌아온다. 목록에서 다시 들어온 것은 처음부터다 */
  function keep(){try{sessionStorage.setItem(AT,JSON.stringify({m:B.mid,c:cur,o:dock,t:Date.now()}));}catch(_){}}
  function land(){
    var id=location.hash,el=id==='#reply'&&!repEl.hidden?repEl:id==='#pick'?pickEl:null;
    if(!el)return;
    if(el===pickEl){                      /* 화면 위쪽이 자리라 굴리지 않는다 — 회의 제목이 함께 보인다. 지금 줄이 가릴 때만 굴린다 */
      if(phone()&&!dock&&(first()||cta()))show(first(),true);else see();
      return;
    }
    scrollTo(0,Math.max(0,scrollY+el.getBoundingClientRect().top-roof()-16));
  }
  W.addEventListener('hashchange',land);

  (function(){
    var a,nav,again,k;
    try{a=json(sessionStorage,AT);nav=performance.getEntriesByType('navigation')[0];}catch(_){}
    if(!a||a.m!==B.mid)a=null;
    again=a&&(nav&&nav.type!=='navigate'||Date.now()-a.t<LOST);
    look();k=first();
    if(!k)done=shutd=true;
    if(again&&a.c&&row(a.c)&&!row(a.c).done)k=a.c;
    if(!phone())cur=done?null:k;
    else{
      dock=again?a.o:location.hash==='#pick';
      if(dock&&!k&&!cta())dock=false;
      if(dock){cur=k;shutd=done=false;}else shutd=true;
    }
    draw();
    function landing(){
      buttons();hold();nudge();             /* 요약 끝의 단추와 ＋ 칸은 이 스크립트보다 뒤에 있다 */
      if(!again)land();else if(dock)see();
      /* 막 그린 문서의 판은 새것이다 — 다녀온 문서만 다시 묻는다 */
      if(again)wake();
      else if(visible()){keys(wait).forEach(function(k){if(wait[k].s)mine[k]=1;});arm();watch();}
    }
    if(D.readyState==='loading')D.addEventListener('DOMContentLoaded',landing);else landing();
    matchMedia('(max-width:1179px) and (pointer:coarse)').addEventListener('change',function(){
      if(!phone()){dock=false;shutd=false;look();if(!cur&&!done)cur=first();}
      arm();draw();
    });
  })();
})();
