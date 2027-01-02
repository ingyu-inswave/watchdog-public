/* 아이디어 통화의 쪽(`/thoughts/call`, `ideacall_live.py`, 이슈 #20896) — 걸기 전, 거는 중, 통화 중, 끝낸 뒤 10초를 그린다. 통화를 쥔 것은 맨 위 문서의
   `wdCall`(web/call.js)이고 여기는 그 상태를 읽어 그리기만 한다. 글과 차례의 정본은 specs/2027-01-01-idea-call-20896-mockups/decisions.md 판단 15·16·22 와 3.2·3.3·4.1·4.3·5.5절.

   앞은 DOM 없는 판단이다(`window.wdIdeaPure`, 시험: plugins/meetings/tests/test_ideacall_live.py). 뒤는 묶기 — `window.wdIdeaPage = {go({from, line, kind})}` 는 `WDCallIdea` 가 이미 이 쪽일 때 부른다.

   주소: `?go=1` 은 서자마자 떼고 건다(새로 고쳐도 다시 안 건다). `?from=<번호>` 는 남긴 글로 건다는 뜻이고 함께 뗀다 — 그 글은 뼈대의 `data-from*` 에 실려 온다. 남긴 자리를 알면 `/thoughts/call/<rid>` 로 바꾸는데 기록 칸은 안 늘린다. 두 껍데기는 칸의 `replaceState` 를 따라온다.
   그 뒤 끝난 쪽의 조각(`?frag=1`)을 받아 이 몸통을 갈고 그 쪽의 스크립트(`template[data-cp-late]`)를 돌린다 — 거기부터는 `web/thoughts.js` 몫이다. */
(function(){
  var TICK=120,GUARD=400,PARK=10000,SLOW=5000,LIVE=6500,KEEPUP=24;      /* 누름을 안 받는 만큼 · 점이 번지는 만큼(방은 4초마다 줄을 보낸다) · 이만큼 안이면 맨 아래에 있는 것이다 */
  var HUM=0.2,HUM_MS=1500,DIP_MS=400,STUCK_MS=4000,MISS_MS=4000,YIELD_MS=1500;      /* 이슈 통화(web/talkcall.js)와 같은 값 */
  var DEAF='내 말이 안 들린다',TRIES=8,FROM='idea:from',RULE='idea:crule';
  var NONE_MS=4000,SIDE='(min-width:1180px)';      /* 「비슷한 것이 없다」가 서 있는 만큼(8절) · 찾은 것이 오른쪽 칸이 되는 폭(판단 34) */

  /* ── 순수 판단 ── */
  function mmss(ms){var s=Math.max(0,Math.floor(ms/1000));return Math.floor(s/60)+':'+('0'+s%60).slice(-2);}
  function esc(t){return String(t==null?'':t).replace(/[&<>"']/g,function(c){return '&#'+c.charCodeAt(0)+';';});}
  function icon(n,fill){return '<span class="msr'+(fill?' msr--fill':'')+'" aria-hidden="true">'+n+'</span>';}
  function bare(t){return String(t||'').trim().replace(/\.$/,'');}
  function left(until,now){return Math.max(1,Math.ceil((until-now)/1000));}

  /* 열쇠 → [그림('.' 은 점, '' 은 목소리 막대뿐), 첫 줄, 둘째 줄, 색, 가운데 단추, 음소거 단추가 눌리나, 오른쪽 시간(all 통화 시간 · gone 그 상태의 시간)] — 4.1절의 표 */
  var X={dial:['call','거는 중','이어지면 소리가 난다','','',1,''],dialslow:['call','거는 중','받을 준비를 한다 · 20초쯤 걸린다','','',1,''],
    listen:['','듣는 중','편하게 말하면 된다','','ask',1,'all'],noise:['','듣는 중','소음만 들린다','','ask',1,'all'],
    voice:['','말이 들린다','끝까지 듣는다','go','ask',1,'all'],words:['','받아쓰는 중','끝까지 듣는다','go','ask',1,'all'],stuck:['','말이 들린다','글이 안 나온다','go','ask',1,'all'],
    miss:['warning','못 들었다','한 번 더 말한다','warn','ask',1,'all'],give:['.','말을 기다리는 중','천천히 이어 말하면 된다','ok','ask',1,'all'],
    idle:['call_end','곧 통화를 끝낸다','말하면 이어진다','warn','ask',1,'all'],think:['progress_activity','생각하는 중','','','stop',1,'all'],
    speak:['volume_up','대답하는 중','말하거나 누르면 멎는다','go','stop',1,'all'],relink:['sync','다시 잇는 중','말한 데까지 남아 있다','bad','',1,'gone'],
    paused:['pause_circle','통화가 멎었다','화면이 가려져서 · 2분이 지나면 끝난다','warn','resume',0,'gone'],reload:['pause_circle','통화가 멎었다','새로 고쳐서 · 2분이 지나면 끝난다','warn','resume',0,'gone'],
    resuming:['sync','다시 잇는 중','마이크를 켠다','','',1,'all'],ending:['call_end','끝내는 중','말한 것을 남긴다','','',0,'all']};
  var WAITS={listen:1,noise:1,voice:1,words:1,stuck:1,miss:1,give:1};      /* 내 말을 기다리는 때 — 음소거면 모두 「음소거」다 */
  var MID={speaker:['스피커로',''],'':['의견 묻기',''],ask:['의견 묻기','의견 묻기 — Alt+Enter'],stop:['대답 멈춤','대답 멈춤 — Esc'],resume:['이어 하기','']};

  /* 상태의 열쇠 — st 는 `wdCall.state()`, o = {now, noise 소음이 이어지나, wrote 글이 마지막으로 나온 때}. 차례: 멎음·끊김·거는 중, 대답과 생각, 음소거, 내 말소리, 곧 끝남, 기다림 */
  function keyOf(st,o){
    if(st.s==='paused')return st.by==='sound'?'reload':'paused';
    if(st.s==='dial')return o.now-(st.s_at||o.now)>=SLOW?'dialslow':'dial';
    if(st.s!=='listen'&&st.s!=='quiet')return X[st.s]?st.s:'listen';
    if(st.muted)return st.idle?'idle':'listen';
    if(st.words)return 'words';
    if(st.miss_at&&o.now-st.miss_at<(st.voice?YIELD_MS:MISS_MS))return 'miss';
    if(st.voice)return o.now-Math.max(st.voice_at||0,st.s_at||0,o.wrote||0)>=STUCK_MS?'stuck':'voice';
    if(st.idle)return 'idle';
    if(st.s==='quiet')return 'give';
    return o.noise?'noise':'listen';
  }
  /* 통화 줄에 보일 것 {k, i, b, s, c, m, mu, no 음소거가 아예 없나, e 끝 단추가 눌리나, x 끝 단추의 글, t} — o 에는 tap(눌러야 멎나)과 soon(생각하는 중의 둘째 줄)도 든다 */
  function face(st,o){
    var k=keyOf(st,o),w=X[k],f={k:k,i:w[0],b:w[1],s:w[2],c:w[3],m:w[4],mu:!!w[5],e:k!=='ending',x:k.slice(0,4)==='dial'?'그만':'끝내기',t:''},
      H=window.WDCallWait,h=H&&H.held?H.held(st,o.now):null,at=H&&H.mic&&!st.muted?H.mic(st,o.now):'',
      end=k==='ending'?st.s_at:st.park?st.park.until-PARK:o.now,sec=k==='idle'?' · '+left(st.idle,o.now)+'초':'';
    if(k==='think')f.s=o.soon||'곧 대답한다';
    if(k==='speak'&&(o.tap||st.muted))f.s='누르면 멎는다';
    if(st.muted){
      if(WAITS[k]||k==='think'){f.i='mic_off';f.b='음소거';f.s=DEAF+(k==='think'?' · 곧 대답한다':'');f.c='warn';}
      else if(k==='idle')f.s=DEAF;
      else if(k==='dial'||k==='dialslow')f.s='음소거로 시작한다';
      else if(k==='resuming')f.s='음소거인 채로 이어진다';
    }
    /* 앱이 쥔 통화 — 멎으면 저절로 이어져 「이어 하기」도 음소거도 없고, 걸거나 바꾼 뒤 4초는 둘째 줄이 마이크를 말한다. 글은 이슈 통화와 같은 자리에서 온다(web/callwait.js) */
    if(h){f.i=h.icon;f.b=h.word;f.s=h.sub;f.c=h.tone;if(h.k!=='net'){f.m=h.k==='ear'?'speaker':'';f.mu=false;f.no=true;}return f;}
    if(at&&(k==='listen'||k==='noise'||k==='give'||k==='think'))f.s=at;
    f.s+=sec;
    if(w[6]==='gone')f.t=mmss(o.now-(st.s_at||o.now));
    else if(w[6]&&st.t0)f.t=mmss(end-st.t0);
    return f;
  }
  /* 소리가 이어지나 — m 은 부르는 쪽이 쥐는 기억, lv 는 0~1 */
  function hum(m,lv,now){
    if(lv>HUM){m.from=m.from||now;m.at=now;}
    else if(m.from&&now-m.at>DIP_MS)m.from=0;
    return !!m.from&&now-m.from>=HUM_MS;
  }

  /* 아이디어로 못 남긴 말이 어떻게 됐나 — 끝 줄의 `kept`. 관제소가 적었다고 한 것만 남았다고 한다. 모르면 빈 글 */
  var KEPT={off:'아이디어를 담는 기능이 꺼졌다. 다시 켜면 말한 데까지 남는다',held:'말한 것은 관제소에 남아 있다. 목록에는 뒤늦게 생긴다',lost:'말한 것을 다 적지 못했다. 이 화면을 떠나면 없어질 수 있다'};
  /* 남긴 글로 거는 통화(판단 22) — g = {ref, kind, line, text}. 온 곳의 그림은 6절 */
  var KIND={rec:'mic',call:'call',unit:'sticky_note_2'};
  function banner(g){return g&&(g.line||g.text)?'<p class="ic-fh">'+icon(KIND[g.kind]||'sticky_note_2')+'<span>이 글로 통화한다'+(g.line?' · '+esc(g.line):'')+'</span></p>'+(g.text?'<p class="ic-ft">'+esc(g.text)+'</p>':''):'';}
  /* 지금 그릴 글 — 통화에는 관제소가 준 것이 먼저다. 아직 안 왔으면 거는 쪽이 쥔 것(`g`)이고, 그 글로 건 것이 아니면 없다 */
  function seedOf(st,g){var s=st.seed;return s?{ref:s.ref,kind:s.kind,line:s.line||'',text:s.head||''}:st.from?g&&g.ref===st.from?g:{ref:st.from,kind:'',line:'',text:''}:null;}

  /* 찾은 것(판단 15·16) ── 여는 주소는 이 관제소의 것만이다. 접두는 있으면 그대로 두고 없으면 붙인다 */
  function local(h,base){
    h=String(h==null?'':h);
    if(!/^\/(?![\/\\])[^\x00-\x20\\]*$/.test(h))return '';
    return base&&h!==base&&h.indexOf(base+'/')?base+h:h;
  }
  /* 「막힌 이슈」로, 「배포 줄임」으로 — 한글의 받침(ㄹ 은 뺀다)과 숫자의 소리로 고른다 */
  function ro(t){var c=t.slice(-1),n=c.charCodeAt(0)-0xac00;return n>=0&&n<11172?n%28&&n%28!==8?'으로':'로':/[036]/.test(c)?'으로':'로';}
  /* → {groups:[{id, q, s:'look|titles|done|none|miss', rows, text}], n 찾은 수, has 펼 것이 있나, line:{b, s}|null}. 새것부터이고, 같은 것이 여러 번 나왔으면 새 묶음에만 둔다.
     아무것도 못 찾은 것은 잠깐 섰다 걷히고, 그러면 줄은 앞서 찾은 것으로 돌아간다 */
  function found(st,now){
    var seen={},n=0,gs=(st.finds||[]).slice().sort(function(a,b){return b.id-a.id;}).map(function(f){
      var g={id:f.id,q:String(f.q||''),s:f.s,rows:f.s==='look'?[]:(f.rows||[]).filter(function(r){if(r.href&&seen[r.href])return false;if(r.href)seen[r.href]=1;return true;}),text:f.s==='done'?String(f.text||''):''};
      if(f.s==='done'&&!g.rows.length&&!g.text){
        if(f.miss==='밀림'||(f.rows||[]).length||!(now-f.at<NONE_MS))return null;
        g.s=f.miss?'miss':'none';
      }
      n+=g.rows.length||(g.text?1:0);
      return g;
    }).filter(Boolean),t=gs[0],l=null;
    if(t){
      if(t.s==='none'||t.s==='miss')l={b:t.s==='miss'?'지금은 못 찾아봤다':'비슷한 것이 없다',s:t.q};
      else if(!t.rows.length&&t.s!=='done')l={b:'찾는 중',s:(t.s==='titles'?'코드를 읽는 중 · ':'')+t.q};
      else l={b:'찾은 것 '+n,s:(t.s==='titles'?'코드도 읽는 중 · ':'')+(t.rows.length?t.rows[0].title:t.text)};
    }
    return {groups:gs,n:n,has:n>0,line:l};
  }
  function group(g,base){
    var q='「'+esc(g.q)+'」',w={look:'찾는 중 · '+q,none:'비슷한 것이 없다 · '+q,miss:'지금은 못 찾아봤다 · '+q}[g.s]||(g.rows.length||g.text?q+ro(g.q)+' 찾았다':'찾는 중 · '+q);
    return '<div class="ic-hg" role="group" aria-label="'+esc(g.q)+'"><p class="ic-fq">'+w+'</p>'+(g.text?'<p class="ic-fa">'+esc(g.text)+'</p>':g.s==='titles'?'<p class="ic-fq">코드를 읽는 중</p>':'')+g.rows.map(function(r){
      var h=local(r.href,base),b='<b>'+esc(r.title)+'</b><span>'+esc(r.kind)+'</span>'+(r.text?'<p>'+esc(r.text)+'</p>':'');
      return h?'<a class="ic-fc" href="'+esc(h)+'">'+b+'</a>':'<div class="ic-fc">'+b+'</div>';
    }).join('')+'</div>';
  }

  /* 통화 줄이 없는 때의 판 {i, c, b, s, a:[[이름, 하는 일]], go 끝난 쪽으로 바로 바뀐다} — 4.3절. o = {now, phone, keep 끝나면 남기기만 하나, app 관제소 앱 안인가, memo 음성메모로 갈 수 있나} */
  function mineOf(st){return (st.lines||[]).some(function(l){return l.who==='me'&&l.text;});}
  function pan(st,o){
    var why=bare(st.why),x=st.other||{},here=o.phone?'이 폰으로 옮기기':'이 컴퓨터로 옮기기',again=['다시 걸기','again'],same=!st.from||(x.seed||{}).ref===st.from,cut=x.iid&&!x.idea||!same,said=mineOf(st),fin=st.fin||{},kept=said&&KEPT[fin.kept]||'',n;
    function and(s){return kept?s+'. '+kept:s;}
    if(st.on){
      if(st.s!=='park'||!st.park)return null;
      n=left(st.park.until,o.now);
      return {k:'park',i:'check_circle',c:'ok',b:'통화를 끝냈다',a:[['이어 하기','resume']],
        s:st.park.how==='short'?'짧아서 정리하지 않고 남긴다. '+n+'초 안에 이어 할 수 있다':st.park.how==='keep'?n+'초 안에 이어 할 수 있다':n+'초 뒤 정리한다. 떠나도 된다'};
    }
    if(st.err==='mic')return {k:'mic',i:'mic_off',c:'bad',b:'마이크가 막혀 있다',a:[again],
      s:why||(o.app?'폰 설정의 관제소 앱 권한에서 마이크를 허용하면 바로 걸 수 있다':'주소 줄 왼쪽 사이트 정보에서 마이크를 허용하면 바로 걸 수 있다')};
    if(st.err==='busy')return {k:'busy',i:'computer',c:'warn',b:(x.device||'다른 기기')+'에서 통화 중이다',a:[cut?['끝내고 새로 걸기','take']:[here,'take']],
      s:[x.iid&&!x.idea?'#'+x.iid:'아이디어 통화',x.secs!=null?mmss(x.secs*1000)+'째':'',x.iid&&!x.idea?'끝내도 맡긴 일은 계속된다':same?'':o.keep?'끝내면 말한 것은 남겨 둔다':'끝내면 말한 것은 정리해 남긴다'].filter(Boolean).join(' · ')};
    if(st.err==='seed')return {k:'seed',i:'info',c:'warn',b:'이 글로는 걸 수 없다',s:why||'그 글을 읽지 못했다',a:[['아이디어로','list'],again]};
    if(st.err==='hold')return {k:'hold',i:'warning',c:'warn',b:st.why,s:'끝나면 걸 수 있다',a:(st.rid?[['정리','tidy']]:[]).concat([again])};
    if(st.err==='other')return {k:'other',i:'computer',c:'warn',b:'다른 기기로 옮겼다',s:'통화는 그 기기에서 이어진다',a:[[here,'take']]};
    if(st.err==='lost')return {k:'lost',i:'cloud_off',c:'bad',b:'통화가 끊겼다',a:(st.rid?[['정리','tidy']]:[]).concat([again]),
      s:why?st.rid?why+'. 말한 데까지 남겼다':and(why):!st.linked?'관제소에 닿지 못했다':!kept&&said?'30초 동안 다시 잇지 못했다. 말한 데까지 남겼다':and('30초 동안 다시 잇지 못했다')};
    if(st.rid)return fin.how==='short'?{k:'short',i:'sticky_note_2',c:'',b:'짧아서 그대로 남겼다',s:'필요하면 지금 정리할 수 있다',a:[['정리','tidy']]}:{k:'go',go:true};
    if(st.err==='engine')return {k:'engine',i:'warning',c:'warn',b:'지금은 통화를 받을 수 없다',s:and(why||'받아쓰기와 목소리를 못 불러왔다'),a:(o.memo?[['음성메모로','memo']]:[]).concat([again])};
    if(!said||fin.kept==='none')return {k:'none',i:'info',c:'',b:'통화를 끝냈다',s:'들린 말이 없어 남긴 것이 없다',a:[again]};
    /* 사람이 끝낸 통화의 까닭(「통화를 끝냈어요」)은 말할 것이 아니다. 저절로 끝난 것은 까닭부터 말한다 */
    return {k:'unkept',i:fin.kept==='held'?'info':'cloud_off',c:fin.kept==='held'?'warn':'bad',b:fin.kept==='off'?'통화가 끊겼다':'통화를 끝냈다',
      s:fin.why!=='user'&&why?and(why):kept||'말한 것을 남겼는지 아직 모른다',a:fin.kept==='held'?[again]:[]};
  }

  /* 오간 말의 줄 [{k, who, cls, html}] — 이어진 내 줄은 한 말풍선이고, 하나도 못 들은 대답은 없는 것이다. 마지막 대답만 크고, 마지막 내 말만 끝 네 줄을 보인다 */
  function flow(st,name){
    var out=[],last=null,now=-1,tail=-1;
    (st.lines||[]).forEach(function(l){
      if(!l.text||l.who==='call'&&l.upto===0)return;
      if(l.who==='me'&&last&&last.who==='me'){last.ls.push(l);return;}
      last={k:l.line,who:l.who,ls:[l]};out.push(last);
      if(l.who==='me')tail=out.length-1;else now=out.length-1;
    });
    return out.map(function(r,i){
      var l=r.ls[0],t,n;
      if(r.who==='me')return {k:r.k,who:'me',cls:'ic-me'+(i===tail?' tail':''),html:'<span><span class="ic-vh">나 </span><span>'+
        r.ls.map(function(p){return p.done?esc(p.text):'<span class="wr">'+esc(p.text)+'</span>';}).join(' ')+'</span></span>'};
      t=l.text;n=l.upto!=null?l.upto:st.on&&l.said!=null?l.said:t.length;
      return {k:r.k,who:'call',cls:'ic-you'+(i===now?' now':''),html:icon('call')+'<p><span class="ic-vh">'+esc(name)+' </span>'+esc(t.slice(0,n))+(n<t.length?'<span class="rest">'+esc(t.slice(n))+'</span>':'')+'</p>'};
    });
  }
  /* 끝낸 뒤의 머리 `오늘 18:05 · 7분 20초` — 서버의 `ideacall_page._sub` 와 같은 꼴. 이어진 적이 없으면 빈 글 */
  function when(st,now){
    var s=st.park?Math.round((st.park.until-PARK-st.t0)/1000):(st.fin||{}).secs,d=new Date(st.t0),m;
    if(!st.t0||!st.linked||s==null)return '';
    s=Math.max(0,s);m=Math.floor(s/60);
    return (d.toDateString()===new Date(now).toDateString()?'오늘':'어제')+' '+('0'+d.getHours()).slice(-2)+':'+('0'+d.getMinutes()).slice(-2)+' · '+(m?m+'분'+(s%60?' '+s%60+'초':''):s+'초');
  }
  /* 글쇠 — 물리 자리로 읽는다(한글 자판). f 는 통화 줄의 지금, 없으면 null. 답은 'end'·'mute'·'mid'·'' */
  function press(e,f){
    var c=e.code;
    if(!f||e.ctrlKey||e.metaKey)return '';
    if(e.altKey&&e.shiftKey&&c==='KeyC')return f.e?'end':'';
    if(e.altKey&&!e.shiftKey&&c==='KeyM')return f.mu?'mute':'';
    if(e.altKey&&!e.shiftKey&&(c==='Enter'||c==='NumpadEnter'))return f.m==='ask'?'mid':'';
    return !e.altKey&&!e.shiftKey&&e.key==='Escape'&&f.m==='stop'?'mid':'';
  }
  /* 끝난 쪽을 곧 정리할 것인가 — 그러면 정리가 시작될 때까지 「정리하는 중」을 보이며 다시 받는다 */
  function tidies(st,end){var f=st.fin||{};return f.how?f.how==='tidy':/^(idle|long|moved)$/.test(f.why||'')&&end!=='keep';}

  window.wdIdeaPure={X:X,MID:MID,keyOf:keyOf,face:face,hum:hum,pan:pan,flow:flow,found:found,group:group,banner:banner,seedOf:seedOf,local:local,ro:ro,when:when,press:press,tidies:tidies,mmss:mmss};
  if(typeof document==='undefined'||!document.getElementById)return;

  /* ── 묶기 ── */
  var root=document.getElementById('ic');
  if(!root)return;
  var D=root.dataset,W=null,timer=0,mine=false,gone=false,from=false,want='',mem={},wrote=0,cur=null,turned=0,panAt=0,shown='',nodes={},busy=false,G=null,bad='',open=false,fromN=null;
  function q(s){return root.querySelector(s);}
  function base(){return window.WD_BASE||'';}
  function hide(e,b){if(e&&e.hidden!==b)e.hidden=b;}
  function text(e,t){if(e.textContent!==t)e.textContent=t;}
  function attr(e,k,v){if(e.getAttribute(k)!==v)e.setAttribute(k,v);}
  function tip(e,v){if(v)attr(e,'title',v);else e.removeAttribute('title');}
  function html(e,h){if(e._h!==h){e._h=h;e.innerHTML=h;}}
  function focus(e){try{e.focus({preventScroll:true});}catch(x){}}
  function buzz(){try{navigator.vibrate(10);}catch(x){}}
  function inApp(){return document.documentElement.classList.contains('wd-app');}
  function phone(){var u=navigator.userAgentData;return u&&typeof u.mobile==='boolean'?u.mobile:/Android|iPhone|Mobile/.test(navigator.userAgent||'');}
  function ruled(){try{return !!localStorage.getItem(RULE);}catch(x){return false;}}
  function free(){var a=document.activeElement;return !a||a===document.body||root.contains(a);}      /* 초점을 옮겨도 사람이 쓰던 자리를 안 뺏나 */
  var cols=q('[data-cp-cols]'),hits=q('[data-cp-hits]'),note=q('[data-cp-note]'),shelf=q('[data-cp=found]'),heard=q('[data-cp-heard]'),side=window.matchMedia(SIDE);
  var pre=q('[data-cp-pre]'),box=q('[data-cp-flow]'),dock=q('[data-cp-dock]'),low=q('[data-cp-pan]'),sub=q('[data-cp-sub]'),say=q('.ic-low>[role=status]:not([data-cp-heard])');
  if(!pre)return;                                          /* 통화 도구를 안 깐 관제소다 */
  var st0=dock.querySelector('.ic-st'),lv=st0.querySelector('.ic-lv'),ic=st0.querySelector('.ic-ic'),word=st0.querySelector('b'),line=st0.querySelector('.ic-g>span'),clock=st0.querySelector('time'),
    mute=q('[data-cp=mute]'),mid=q('[data-cp=mid]'),end=q('[data-cp=end]'),ph=pre.querySelector('.ic-ph'),PH=ph?ph.textContent:'';
  attr(mute,'title','음소거 — Alt+M');
  /* 스스로 옮긴 초점에도 브라우저가 테를 그린다 — 손가락이나 마우스로 쓰는 동안은 안 그린다 */
  function by(t){root.classList.toggle('ic-tap',t);}
  by(!!window.matchMedia&&window.matchMedia('(pointer:coarse)').matches);
  document.addEventListener('pointerdown',function(){by(true);},true);

  /* 주소만 바꾼다 — 기록 칸을 안 늘리고, 껍데기가 단 표지(`wdstage`·`wdslot`)는 남긴다 */
  function addr(path,keep){                  /* keep — 아직 안 걸었다. 새로 고쳐도 그 글로 걸게 `from` 은 둔다 */
    var u=new URL(location.href);
    u.pathname=base()+path;u.searchParams.delete('go');if(!keep)u.searchParams.delete('from');
    if(u.href!==location.href)try{history.replaceState(history.state,'',u.pathname+u.search+u.hash);}catch(x){}
  }
  /* 머리의 둘째 줄 — 폰 단계에서는 껍데기가 머리를 그린다 */
  function head(t){
    var b=document.body;
    text(sub,t);hide(sub,!t);
    if(!b.hasAttribute('data-stage-sub')||b.getAttribute('data-stage-sub')===t)return;
    b.setAttribute('data-stage-sub',t);
    try{window.parent.wdStage.reread(window);}catch(x){}
  }

  function opts(st){var now=Date.now();return {now:now,noise:hum(mem,st.on?W.level():0,now),wrote:wrote,tap:D.barge==='tap',soon:D.soon,keep:D.end==='keep',phone:phone(),app:inApp(),memo:inApp()&&!!window.wdAppRec};}
  /* 폰 단계의 하단 탭 자리를 통화 줄이 쓴다(시안의 폰 꼴) — 끝난 쪽도 같아 몸통을 갈 때 그대로 둔다. 통화 도구가 없는 관제소의 쪽은 여기까지 안 온다 */
  if(document.body.classList.contains('stage')){
    document.documentElement.classList.add('foot-off');
    try{window.parent.wdStage.here();}catch(x){}
  }
  /* 어느 얼굴인가 — pre 걸기 전 · call 통화 줄 · pan 판 */
  function stand(k){
    if(shown===k)return false;
    shown=k;
    var calm=k==='pre';
    if(calm){                                              /* 처음 한 번의 다섯 줄은 이 기기에서 처음일 때만 */
      [].forEach.call(root.querySelectorAll('[data-cp-first]'),function(e){hide(e,ruled());});
      hide(q('[data-cp-again]'),!ruled());
    }
    hide(pre,!calm);hide(cols,calm);hide(box,calm);hide(dock,k!=='call');hide(low,k!=='pan');
    if(k!=='pan')head(calm?'':D.sub);                      /* 판의 머리는 `drawPan` 이 적는다 */
    return true;
  }
  /* 오간 말의 높이를 바꾸는 일 — 맨 아래를 보던 사람은 맨 아래에 남는다 */
  function stick(fn){
    var at=box.scrollHeight-box.scrollTop-box.clientHeight<KEEPUP;
    fn();if(at)box.scrollTop=box.scrollHeight;
  }
  function drawFrom(e,g){var h=banner(g);html(e,h);hide(e,!h);}
  /* 찾은 것 — 좁으면 통화 줄 위 한 줄이고 누르면 그 자리에 펴진다. 넓으면 오른쪽 칸이다. 칸은 하나이고 초점의 차례(3.2절)에 맞춰 통화 줄 앞뒤로 옮긴다 */
  function drawHits(st){
    var f=found(st,Date.now()),wide=side.matches&&f.has,up=f.has&&(wide||open),l=f.line,key=JSON.stringify([f.groups,f.n,wide,up]),was=document.activeElement,t=l?l.b+(l.b.indexOf('찾은')===0?'':'. '+l.s):'';
    if(heard.textContent!==t)heard.textContent=t;
    if(drawHits.key===key)return;
    drawHits.key=key;
    if(!f.has)open=false;
    if(wide&&open){open=false;if(window.wdBack)window.wdBack.panel(hits,shut,function(){return open;});}
    stick(function(){
      var old=hits.contains(was)?was.getAttribute('href')||was.getAttribute('data-cp'):'',box2=hits.querySelector('.ic-hl'),at=box2.scrollTop;
      if((hits.previousElementSibling===box)===wide)cols.insertBefore(hits,wide?null:box.nextSibling);
      if(wide)hits.removeAttribute('role');else attr(hits,'role','dialog');
      text(hits.querySelector('h2'),'찾은 것 '+f.n);
      html(box2,f.groups.map(function(g){return group(g,base());}).join(''));
      hide(hits,!up);
      [note,shelf].forEach(function(e){
        hide(e,up||!l||(e===shelf)!==f.has);
        if(l){text(e.querySelector('b'),l.b);text(e.querySelector('.ic-sg>span'),l.s);}
      });
      box2.scrollTop=at;
      /* 다시 그리며 사라진 자리에 섰던 초점 — 같은 것이 있으면 거기, 없으면 목록의 머리 쪽 */
      if(old&&document.activeElement!==was&&up)focus([].filter.call(hits.querySelectorAll('a,button'),function(e){return (e.getAttribute('href')||e.getAttribute('data-cp'))===old&&e.getClientRects().length;})[0]||hits.querySelector('a')||dock);
      else if(was===shelf&&wide)focus(hits.querySelector('a')||dock);
    });
  }
  function unfold(){
    if(open)return;
    open=true;draw(false);
    if(window.esqFeel&&window.esqFeel.phone()&&!window.esqFeel.still())hits.animate([{transform:'translateY(100%)'},{transform:'none'}],{duration:300,easing:'cubic-bezier(0.05,0.7,0.1,1)'});
    focus(hits.querySelector('[data-cp=nofound]'));
    if(window.wdBack)window.wdBack.panel(hits,shut,function(){return open;});      /* 폰의 뒤로는 이것만 닫는다 */
  }
  function shut(){
    if(!open)return;
    open=false;draw(false);
    hits.style.transform='';
    if(window._kb0)window._kb0.giveBack(hits,shelf,dock);
    if(window.wdBack)window.wdBack.panel(hits,shut,function(){return open;});
  }
  /* 폰에서는 머리를 잡아 내려도 닫힌다(8절 「시트 닫기」). 묶는 법은 web/screensend.js 와 같다 — 누를 때 묶고 손짓이 끝나면 푼다 */
  var grip=null;
  root.addEventListener('pointerdown',function(e){
    var F=window.esqFeel,top=e.target.closest&&e.target.closest('[data-cp-grab]'),f,g;
    if(!F||!top||!open||e.button||e.isPrimary===false||e.pointerType==='mouse'||e.target.closest('button'))return;
    if(grip)grip.un();
    f=F.follow(hits,'y');f.set(0);
    function land(off,v,lost){
      var h=hits.offsetHeight||1,out=!lost&&(off>h*F.K.close||v>=F.K.flingV&&off>=F.K.flingMin);
      if(g.done)return;
      g.done=true;
      f.to(out&&open?h:0,{velocity:lost?0:v}).then(function(ok){if(ok&&grip===g){if(out)shut();hits.style.transform='';}});
    }
    g=grip={id:e.pointerId,on:false,done:false,land:land,un:function(){}};
    g.un=F.drag(top,{axis:'y',follow:f,min:0,onStart:function(){g.on=true;},onEnd:function(off,v){land(off,v,false);},onCancel:function(){land(0,0,true);}});
  },true);
  function ungrip(e){
    var g=grip;
    if(!g||e.pointerId!==g.id)return;
    requestAnimationFrame(function(){requestAnimationFrame(function(){g.un();if(g.on&&!g.done)g.land(0,0,true);});});      /* 끝 소식(다음 프레임)보다 뒤에 푼다 */
  }
  window.addEventListener('pointerup',ungrip,true);window.addEventListener('pointercancel',ungrip,true);
  function drawPre(){
    drawFrom(pre.querySelector('[data-cp-from]'),G);
    if(ph)text(ph,W.state().appset?'화면을 꺼도 이어진다':PH);      /* 앱이 설정을 보냈으면 통화를 쥘 수 있는 폰이다 */
    if(stand('pre')){cur=null;text(say,'');if(free())focus(q('[data-cp=dial]'));}
  }
  function drawDock(f,st){
    var held=document.activeElement===mid,n=stand('call'),m=MID[f.m];
    attr(st0,'data-c',f.c);
    dock.dataset.s=f.k;
    html(ic,f.i==='.'?'<i class="ic-mk'+(Date.now()-(st.seen||0)<LIVE?' go':'')+'"></i>':f.i?icon(f.i):'');
    text(word,f.b);text(line,f.s);text(clock,f.t);
    hide(lv,!!st.muted);lv.style.setProperty('--lv',W.level().toFixed(2));      /* 음소거면 막대를 걷는다 — 폭만 0 으로 줄이면 브라우저가 앞 그림을 그대로 둬 그림을 덮었다 */
    attr(mute,'aria-pressed',st.muted?'true':'false');html(mute,icon(st.muted?'mic_off':'mic'));mute.disabled=!f.mu;hide(mute,!!f.no);
    if(window.wdCallBar&&window.wdCallBar.mic)window.wdCallBar.mic(mute,st);
    if(cur&&cur.m&&cur.m!==f.m)turned=Date.now();            /* 잠겨 있던 단추가 풀린 것은 뜻이 바뀐 것이 아니다 */
    text(mid,m[0]);tip(mid,m[1]);mid.classList.toggle('go',f.m==='resume'||f.m==='speaker');mid.disabled=!f.m;
    text(end.querySelector('span:last-child'),f.x);tip(end,f.x==='그만'?'':'끝내기 — Alt+Shift+C');end.disabled=!f.e;
    text(say,f.b);
    if(n&&free()||held&&!f.m)focus(dock);
    cur=f;
  }
  function drawPan(p,t){
    var n=stand('pan')||low._k!==p.k,bt;
    cur=null;low._k=p.k;
    attr(low,'data-c',p.c);
    html(low,'<div class="ic-pg">'+icon(p.i)+'<div><b>'+esc(p.b)+'</b><span></span></div></div>'+(p.a.length?'<div class="ic-bt">'+p.a.map(function(a){return '<button type="button" class="btn" data-cp="'+a[1]+'">'+esc(a[0])+'</button>';}).join('')+'</div>':''));
    text(low.querySelector('.ic-pg div>span'),p.s);
    head(t||D.sub);
    if(!n)return;
    panAt=Date.now();text(say,p.b+'. '+p.s);
    if((bt=low.querySelector('button'))&&free())focus(bt);
  }
  function drawFlow(st){
    var rows=flow(st,D.name||'통화 답'),seen={},at=box.scrollHeight-box.scrollTop-box.clientHeight<KEEPUP,prev=null,ch=false,g=st.err==='seed'?null:seedOf(st,G);
    if(!fromN){fromN=document.createElement('div');fromN.className='ic-from';}
    drawFrom(fromN,g);
    if(!fromN.hidden){if(box.firstChild!==fromN){box.insertBefore(fromN,box.firstChild);ch=true;}prev=fromN;}else if(fromN.parentNode)fromN.remove();
    rows.forEach(function(r){
      var e=nodes[r.k],cls;
      if(!e||e._w!==r.who){
        if(e)e.remove();
        e=nodes[r.k]=document.createElement(r.who==='me'?'button':'div');e._w=r.who;ch=true;
        if(r.who==='me'){e.type='button';e.title='누르면 모두 보인다';e.setAttribute('data-cp','all');}
      }
      cls=r.cls+(e._all?' all':'');if(e.className!==cls){e.className=cls;ch=true;}
      if(e._h!==r.html){html(e,r.html);ch=true;}
      if((prev?prev.nextSibling:box.firstChild)!==e)box.insertBefore(e,prev?prev.nextSibling:box.firstChild);
      prev=e;seen[r.k]=1;
    });
    Object.keys(nodes).forEach(function(k){if(!seen[k]){nodes[k].remove();delete nodes[k];}});
    if(ch&&at||st._first)box.scrollTop=box.scrollHeight;
  }

  function draw(all){
    var st,p;
    if(!W||gone)return;
    st=W.state();
    if(st.words)wrote=Date.now();
    if(st.on&&st.idea){if(!mine){mine=true;st._first=true;}}
    else if(st.on||!mine){                                 /* 이슈와 통화 중이거나 여기서 건 것이 없다 — 지난 통화의 끝은 안 그린다 */
      mine=false;
      if(bad){drawPan(pan({err:'seed',why:bad},opts(st)),'');run(false);return;}
      drawPre();run(false);return;
    }
    p=pan(st,opts(st));
    if(p&&p.go){run(false);land(st,false);return;}
    if(p)drawPan(p,when(st,Date.now()));else drawDock(face(st,opts(st)),st);
    if(all!==false||st._first)drawFlow(st);
    drawHits(st);
    if(!st.on&&st.rid)addr('/thoughts/call/'+st.rid);      /* 판에 머문다 — 새로 고치면 끝난 쪽이다 */
    run(st.on);
  }
  function run(b){if(b&&!timer)timer=setInterval(function(){draw(false);},TICK);else if(!b&&timer){clearInterval(timer);timer=0;}}

  /* ── 걸기와 단추 ── */
  function dial(take,over){
    var st=W.state();
    if(st.on){
      /* 이 기기에서 이슈와 통화 중이거나, 아이디어 통화 중에 다른 글로 건다 — 말없이 끊지 않는다(5.3절). 묻는 동안은 걸기 전의 쪽이나 하던 통화 그대로다 */
      if(!over&&window.wdCallDial.ask(G?'from':'idea',null,function(){dial(take,true);})){if(st.idea||shown!=='pre')draw();return;}
      W.hang();                                            /* 그 통화의 끝을 이 쪽의 끝으로 그리지 않게 먼저. 새로 거는 쪽이 그 끝내기를 기다린다 */
    }
    bad='';open=false;
    mine=true;mem={};wrote=0;
    Object.keys(nodes).forEach(function(k){nodes[k].remove();});nodes={};
    addr('/thoughts/call');
    try{localStorage.setItem(RULE,'1');}catch(x){}
    W.start(0,'아이디어 통화',!!take,{idea:true,cue:D.cue,miss:D.miss,keep:D.end==='keep',from:G?G.ref:'',
      card:{kind:'idea',who:D.name==='통화 답'?'':D.name,title:'아이디어 통화',path:base()+'/thoughts/call'}});
    addr('/thoughts/call');draw();
  }
  /* 거는 중의 「그만」 — 걸던 화면으로 돌아간다. 주소나 알림으로 바로 열었으면 걸기 전의 쪽이다 */
  function quit(){
    mine=false;W.end();
    if(from&&window.wdStage)window.wdStage.go(null,q('[data-cp=back]'));
    draw();
  }
  function act(k,b){
    var st=W.state();
    if(k==='dial')dial(false);
    else if(k==='again'){if(mine)G=seedOf(st,G);dial(false);}      /* 같은 글로 다시 건다 */
    else if(k==='take'){                                   /* 하던 통화가 어느 글의 것이면 그것을 옮긴다 */
      if(!st.from&&(st.other||{}).seed)G=seedOf({seed:st.other.seed});else if(mine)G=seedOf(st,G);
      dial(true);
    }
    else if(k==='found')unfold();
    else if(k==='nofound')shut();
    else if(k==='list')q('[data-cp=back]').click();
    else if(k==='resume')W.start(0,st.label,false,{idea:true});       /* 사람의 누름 안에서만 소리를 다시 연다 */
    else if(k==='mute')W.mute(!st.muted);
    else if(k==='end'){buzz();if(st.s==='dial')quit();else W.end();}
    else if(k==='tidy')land(st,true);
    else if(k==='memo')window.wdAppRec(base()+'/app/rec');
    else if(k==='all'){b._all=!b._all;b.classList.toggle('all',b._all);}
    else if(k==='mid'&&cur){
      buzz();
      if(cur.m==='ask')W.act('ask');else if(cur.m==='stop')W.act('stop');else if(cur.m==='resume')act('resume');else if(cur.m==='speaker')W.pick('speaker');
    }
  }
  root.addEventListener('click',function(e){
    var b=e.target.closest&&e.target.closest('[data-cp]'),k=b&&b.getAttribute('data-cp');
    if(!b||!W||gone)return;
    if(k==='back'){
      if(e.button>0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||!window.wdStage)return;
      window.wdStage.go(e,b);return;
    }
    /* 두 번 누른 「끝내기」가 그 자리에 선 「이어 하기」가, 두 번 누른 「의견 묻기」가 「대답 멈춤」이 되지 않게 */
    if(low.contains(b)&&Date.now()-panAt<GUARD||b===mid&&Date.now()-turned<GUARD)return;
    act(k,b);
  });
  /* 그 위에 또 뜬 것이 있나 — 폰에서는 닫힌 메뉴 시트가 숨은 채 자리를 가져 `layered()` 가 늘 참이다. 보이는 것만 센다(web/findpress.js 와 같다) */
  function atop(K,skip){
    return !!K.layered&&K.layered(skip)&&[].some.call(document.querySelectorAll('html.sw-open,details.rowmenu[open],.sheet.on,[role=menu]:not([hidden]),[role=dialog]:not([hidden])'),function(e){
      return e!==skip&&e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
    });
  }
  document.addEventListener('keydown',function(e){
    var k,K=window._kb0;
    by(false);
    if(!W||gone||e.isComposing||e.keyCode===229||e.defaultPrevented)return;
    /* 눌린 채인 Enter 는 누름을 되풀이한다 — 끝낸 통화를 다시 잇지 않게 */
    if(e.repeat&&(e.key==='Enter'||e.key===' ')&&e.target.closest&&e.target.closest('button[data-cp]')){e.preventDefault();return;}
    /* 펴 놓은 찾은 것이 대답 멈춤보다 먼저다. 그 위에 또 뜬 것이 있으면 그쪽 것이다 */
    if(open&&e.key==='Escape'&&K&&!document.querySelector('dialog[open]')&&!atop(K,hits)&&K.takeEsc(e)){e.stopImmediatePropagation();shut();return;}
    k=press(e,shown==='call'?cur:null);
    if(!k||document.querySelector('dialog[open]'))return;
    if(e.key==='Escape'&&K&&(atop(K)||!K.takeEsc(e)))return;      /* 앞에 열린 층이 있으면 그쪽 것이다 */
    e.preventDefault();e.stopImmediatePropagation();
    if(!e.repeat&&!(k==='mid'&&Date.now()-turned<GUARD))act(k);
  },true);

  /* ── 끝난 쪽으로 ── */
  function land(st,tidy){
    var tries=0,due=!tidy&&tidies(st,D.end),pre0={idle:'말이 없어 통화를 끝냈다. ',long:'60분이 되어 통화를 끝냈다. ',moved:'다른 통화를 걸어 이 통화를 끝냈다. '}[(st.fin||{}).why]||'';
    if(busy)return;
    busy=true;addr('/thoughts/call/'+st.rid);
    if(due)drawPan({k:'tidying',i:'hourglass_top',c:'',b:'정리하는 중',s:pre0+D.reads+'보통 1~3분. 떠나도 된다. 다 되면 폰으로 알린다',a:[]},when(st,Date.now()));
    (function get(){
      tries++;
      fetch(base()+'/thoughts/call/'+st.rid+'?frag=1',{credentials:'same-origin',cache:'no-store'}).then(function(r){
        if(!r.ok)throw new Error(r.status);
        return r.text();
      }).then(function(t){
        var d=document.createElement('template'),top;
        d.innerHTML=t;top=d.content.querySelector('#th');
        if(!top)throw new Error('frag');
        /* 관제소가 아직 정리를 안 띄웠다 — 안 정리한 칸을 잠깐 보였다 바꾸지 않는다 */
        if(due&&tries<TRIES&&top.querySelector('[data-do=tidy]')){setTimeout(get,1000);return;}
        swap(d.content,top,tidy);
      }).catch(function(){if(tries<TRIES)setTimeout(get,1000);else location.reload();});      /* 주소는 이미 끝난 쪽이다 */
    })();
  }
  function swap(frag,top,tidy){
    var late=document.querySelector('template[data-cp-late]'),up=document.querySelector('.ca-back'),h=document.querySelector('.top .sub'),t=top.getAttribute('data-sub')||'',mark=root.contains(document.activeElement)||document.activeElement===document.body;
    gone=true;leave();delete window.wdIdeaPage;
    head(t);
    root.replaceWith(frag);
    if(up)up.hidden=false;
    if(!h&&(h=document.querySelector('.top h1'))){h.insertAdjacentHTML('afterend','<p class="sub"></p>');h=h.nextElementSibling;}
    if(h)h.textContent=t;
    /* 조각 안의 스크립트는 안 돈다 — 하나씩 새로 지어 실린 차례대로 돌린다 */
    [].slice.call(late.content.querySelectorAll('script')).reduce(function(p,s){
      return p.then(function(){return new Promise(function(ok){
        var n=document.createElement('script');
        if(s.src||s.getAttribute('src')){n.src=s.getAttribute('src');n.onload=n.onerror=ok;document.body.appendChild(n);}
        else{n.textContent=s.textContent;document.body.appendChild(n);ok();}
      });});
    },Promise.resolve()).then(function(){
      var c=document.querySelector('#th .ca-top')||document.querySelector('#th .th-it'),b;
      if(tidy&&(b=document.querySelector('#th [data-do=tidy]')))b.click();
      if(c&&mark)focus(c);
    });
  }

  /* ── 들고 나기 ── */
  function onState(){draw(true);}
  function join(){
    if(W||gone)return;
    W=window.WDCallTop?window.WDCallTop():null;
    if(!W)return;
    W.on(onState);
    if(W.state().on&&W.state().idea&&(bad||!want)){G=null;bad=want='';addr('/thoughts/call');}      /* 주소로 연 것뿐이거나 못 거는 글이면 하던 통화다 */
    if(bad)want='';
    if(want&&!W.state().on){
      want='';
      /* 누름 없이 열려 소리를 못 여는 브라우저면 걸기 전의 쪽에 선다 */
      W.sounds().then(function(ok){if(ok&&W&&!W.state().on)dial(false);else draw();});
      return;
    }
    if(want&&(!W.state().idea||G&&G.ref!==W.state().from)){want='';dial(false);return;}
    want='';draw();
  }
  function leave(){run(false);if(W)W.off(onState);W=null;}
  want=new URL(location.href).searchParams.get('go')==='1'?'go':'';
  if(D.from){G={ref:D.from,kind:D.fromKind||'',line:D.fromLine||'',text:D.fromText||''};bad=D.fromWhy||'';}
  if(want||new URL(location.href).searchParams.has('from'))addr('/thoughts/call',true);
  side.addEventListener('change',function(){if(W&&!gone)draw(false);});
  try{from=Date.now()-Number(sessionStorage.getItem(FROM)||0)<30000;sessionStorage.removeItem(FROM);}catch(x){}
  window.wdIdeaPage={go:function(g){
    var st=W&&W.state();
    if(!W)return;
    if(g&&g.from){                                         /* 남긴 글로 건다 — 묻는 것은 부른 쪽이 마쳤다 */
      G={ref:g.from,kind:g.kind||'',line:g.line||'',text:''};bad='';
      if(ruled())dial(false,true);else{mine=false;draw();}
      return;
    }
    if(mine&&!st.on)G=null;                                /* 지난 통화의 글은 새 통화의 것이 아니다 */
    if(st.on&&st.idea){draw();focus(shown==='call'?dock:low.querySelector('button')||dock);}
    else if(ruled())dial(false);
    else{mine=false;draw();}
  }};
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',join);else join();
  window.addEventListener('pagehide',leave);
  window.addEventListener('pageshow',function(e){if(e.persisted)join();});
})();
