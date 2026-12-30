(function(){
  /* 예약 창(이슈 #20018 판 4, 이슈 #20485 3-2, `resv_view.py`) — `a[data-resv]` 를 누르면 그 주소의 조각(`&frag=1`)을 받아 `<dialog class="rsv">` 로
     띄운다. 데스크톱은 오른쪽 판, 폰은 아래 시트 꼴(CSS)이고 지금 화면의 시트와 판 위에도 뜬다. 같은 주소를 새 탭으로 열면 화면 한 장이고 거기서도
     아래 `init` 이 돈다. 창 안의 `a[data-resv]`(취소 창으로, 새로 예약하기)는 창 안에서 다시 열리고 닫으면 처음 연 자리로 초점이 돌아온다.
     서버 마크업의 손잡이:
       .rsv-in[data-rs="N"]     뿌리. 링크 `[data-rs-x]` 는 닫기. `.rsv-st` 계정 여유 상태 줄
       form[data-rs-do=book]    `at`(room·날짜·pick)·`day`·`time`·`early`·`cond`. 속성 — data-mode(book·edit), data-now 서버 시각(기기 시계와의 차를 한 번
                                잰다), data-hm 기본 시각, data-min 오늘, data-busy 그날 예약 수, data-room {state,pct,name,floor,reset,next}(계정 여유 판정),
                                data-was 지금 예약(`YYYY-MM-DDTHH:MM`·room·""), data-was-text 그 글, data-was-early·data-was-cond 지금 「더 일찍」·먼저 잴 것,
                                data-keep 지금 예약을 지난 때여도 그대로 둘 수 있나, data-early-off 머지 워커 멈춤, data-tick·data-early-tick 10·5,
                                data-other(·-k) 이보다 늦게 잡아도 먼저 뜨는 판의 때
       form[data-rs-do=cancel]  취소. 지금 띄우기는 머리 줄과 같은 띄우기 폼(`data-launch`)이라 여기서 안 보낸다
       [data-rs-to]·[data-rs-say]·[data-rs-early]·[data-rs-cond]·[data-rs-lab]·[data-rs-day]·[data-rs-d]·[data-rs-room]·[data-rs-tmd]·[data-rs-ev]
                                고른 것을 따라 바뀌는 글. [data-rs-err=time|early] 칸 아래 빨간 줄, [data-rs-fnote] 못 읽음 덧글
     시각 칸은 치는 동안 오류를 안 띄우고 떠날 때 HH:MM 으로 고친다(서버 `resvtime.parse_hm` 과 같은 표). 위·아래 키는 10분 걸음. 계정 여유를 고른 채
     시각을 고치면 오늘(지금+5분 뒤면)이나 내일로 옮긴다. 열려 있는 동안 30초마다 오늘 잠김과 지난 시각을 다시 잰다.
     보내기는 `fmt=json` 이다. 받아졌으면 창을 닫고 `wdDiag.said` 로 머리 줄과 시트에 한 일을 남긴다. 칸이 붙은 거절(`field`)은 그 칸 아래에, 그 밖의
     거절과 닿지 않음은 거절 띠 + 「다시 열기」(서버에서 다시 받는다) 주 단추다.
     폰 뒤로 가기는 창만 닫는다 — 열 때 기록 칸(`{rsv:1}`)을 하나 쌓고 다른 길로 닫으면 걷는다(web/talkmedia.js 와 같은 방법). */
  if(window.wdResv)return;
  var WEEK='일월화수목금토',ROOM='계정 여유가 돌아오면',LOST='보냈는지 모른다 — 다시 열어 지금 예약을 본다',AHEAD=5;
  var TIME_NOTE='24시간 · 1830 처럼 써도 된다',TIME_KEYS=' · 위아래 키 10분',TIME_ROOM='24시간 · 고치면 날짜 줄로 옮긴다';
  var TIME_BAD='시각 꼴이 아니다 — 18:30 이나 1830 처럼 쓴다',EARLY_BAD='꼴을 못 읽었다 — #번호, #번호 판 k, 큐 번호 가운데 하나씩';
  function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function ic(n,cls){return '<span class="msr'+(cls?' '+cls:'')+'" aria-hidden="true">'+n+'</span>';}
  function q(r,s){return r.querySelector(s);}
  function qa(r,s){return [].slice.call(r.querySelectorAll(s));}
  function isDay(v){return /^\d{4}-\d{2}-\d{2}$/.test(v||'');}
  function pad(n){return ('0'+n).slice(-2);}
  function hhmm(m){return pad(Math.floor(m/60))+':'+pad(m%60);}
  function mins(t){return (+t.slice(0,2))*60+(+t.slice(3,5));}
  /* 「12-13(일) 18:30」 — 서버 `resvtime.text` 와 같은 글 */
  function text(day,hm){return day.slice(5)+'('+WEEK.charAt(new Date(day+'T00:00:00Z').getUTCDay())+') '+hm;}
  function squash(s){return String(s||'').replace(/\s+/g,' ').trim();}
  /* 「18:30」「1830」「830」「18」 → HH:MM, 못 읽으면 null — `resvtime.parse_hm` */
  function parseHm(raw){
    var t=String(raw||'').trim(),m,h,mi;
    if((m=/^(\d{1,2}):(\d{2})$/.exec(t))){h=+m[1];mi=+m[2];}
    else if(/^\d{1,4}$/.test(t)){if(t.length<=2){h=+t;mi=0;}else{h=+t.slice(0,-2);mi=+t.slice(-2);}}
    else return null;
    return h<24&&mi<60?hhmm(h*60+mi):null;
  }
  /* 「더 일찍」 칸 — `condwake.parse_items`(쉼표·「·」·띄어쓰기로 잇는다). 빈 글은 [], 항목 밖 글이 남으면 null */
  function items(raw){
    var out=[],seen={};
    var rest=String(raw||'').replace(/#\s*(\d+)(?:\s*판\s*(\d+))?|큐\s*(\d+)/g,function(_m,n,k,r){
      var it=r?{t:'큐 '+(+r),say:'큐 '+(+r)+' 머지'}:+k?{t:'#'+(+n)+' 판 '+(+k),say:'#'+(+n)+' 판 '+(+k)+' 착지'}:{t:'#'+(+n),say:'#'+(+n)+' 닫힘'};
      if(!seen[it.t]){seen[it.t]=1;out.push(it);}return ' ';
    });
    return rest.replace(/[\s,·]+/g,'')?null:out;
  }
  function ts(xs){return xs.map(function(x){return x.t;}).join(' · ');}
  function says(xs){return xs.map(function(x){return x.say;}).join(' · ');}
  function json(f,k,d){try{return JSON.parse(f.getAttribute(k)||'');}catch(e){return d;}}

  /* ── 서버 시계 — 그릴 때 한 번 차를 재고 기기 시계에 더한다 ── */
  function clock(f){
    var d=new Date(Date.now()+(f._skew||0)),m=d.getHours()*60+d.getMinutes();
    return {day:d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate()),m:m,next:hhmm(Math.min(1430,Math.floor(m/10)*10+10)%1440)};
  }
  function future(f,day,hm){
    var c=clock(f);if(!day||!hm)return false;
    return day>c.day||(day===c.day&&mins(hm)>=c.m+AHEAD);
  }
  /* 계정 여유 줄 덧글 — `resv_view._room_desc` */
  function roomDesc(R,cur,next){
    if(R.state==='unknown')return cur?'사용량이 읽히고 '+R.floor+'% 밑이면 10분 안에 뜬다':'사용량을 못 읽어 고를 수 없다';
    if(R.state==='strange')return '쓴 양을 알 수 없는 계정이라 기다리지 않고 다음 차례 '+next+' 에 뜬다';
    if(R.state==='off')return cur?'다음 차례 '+next+' 에 뜬다':'계정 여유 기준이 꺼져 있어 고를 수 없다';
    if(R.state==='full')return '시각 없이 — '+(R.reset?'늦어도 '+R.reset+' 초기화 뒤 ':R.floor+'% 밑이 되면 ')+'10분 안에 뜬다';
    return '시각 없이 — 지금 여유가 있어 다음 차례 '+next+' 에 뜬다';
  }
  /* 「결국 언제 뜨나」 한 문장 — `resv_view._say` */
  function say(f,R,room,day,hm,xs,next){
    var tick=f.getAttribute('data-tick')||'10',et=f.getAttribute('data-early-tick')||'5';
    if(room){
      if(R.state==='unknown')return '사용량이 읽히고 '+R.floor+'% 밑이면 '+tick+'분 안에 뜬다.';
      if(R.state==='strange')return '쓴 양을 알 수 없는 계정이라 기다리지 않고 다음 차례 '+next+' 에 뜬다.';
      if(R.state==='off')return '계정 여유 기준이 꺼져 있어 다음 차례 '+next+' 에 뜬다.';
      if(R.state==='full')return '쓴 양이 '+R.floor+'% 밑이 되면(초기화나 계정 전환) '+tick+'분 안에 뜬다'+(R.reset?' — 늦어도 '+R.reset+' 뒤':'')+'.';
      return '지금 여유가 있어 다음 차례 '+next+' 에 뜬다.';
    }
    if(!day||!hm)return '';
    var s=text(day,hm)+' 부터 '+tick+'분 안에 뜬다.';
    if(xs.length&&f.getAttribute('data-early-off')!=='1')s+=xs.length>1?' 그 전이라도 다음이 모두 끝나면 '+et+'분 안에 뜬다: '+says(xs)+'.':' 그 전이라도 '+says(xs)+' 뒤 '+et+'분 안에 뜬다.';
    if(R.state==='unknown')s+=' 그때도 사용량을 못 읽으면 여유를 보지 않고 띄운다.';
    else if(R.state!=='off'&&R.state!=='strange')s+=' 그때 '+R.floor+'% 이상 썼으면 여유가 돌아올 때까지 미룬다.';
    return s;
  }
  function arrow(a,b){return esc(a)+' '+ic('arrow_right_alt')+'<span class="sr">에서</span><b>'+esc(b)+'</b>';}
  function errRow(f,k,msg){
    var e=q(f,'[data-rs-err='+k+']'),i=q(f,'input[name='+k+']');if(!e||!i)return;
    e.hidden=!msg;q(e,'.t').textContent=msg||'';
    if(msg)i.setAttribute('aria-invalid','true');else i.removeAttribute('aria-invalid');
  }

  /* ── 고른 것에 글과 단추를 맞춘다(시안 render.js `state`) ── */
  function sync(f){
    if(f.getAttribute('data-rs-do')!=='book'){q(f,'[data-rs-go]').disabled=!!f._busy;return;}
    var R=json(f,'data-room',{state:'off',floor:0}),busy=json(f,'data-busy',{}),c=clock(f);
    var mode=f.getAttribute('data-mode'),was=f.getAttribute('data-was')||'',keep=f.getAttribute('data-keep')==='1';
    var r=q(f,'input[name=at]:checked'),v=r?r.value:'',room=v==='room',dayIn=q(f,'input[name=day]');
    var day=room?'':v==='pick'?(isDay(dayIn.value)?dayIn.value:''):(isDay(v)?v:'');
    var tm=q(f,'input[name=time]'),hm=parseHm(tm.value),stamp=room?'room':day&&hm?day+'T'+hm:'';
    var wasEarly=f.getAttribute('data-was-early')||'',eRaw=(q(f,'input[name=early]')||{}).value||'';
    var oldXs=items(wasEarly),oldTs=oldXs?ts(oldXs):wasEarly,same=squash(eRaw)===squash(wasEarly),xs=items(eRaw);
    var earlyOk=same||xs!==null,useXs=same?(oldXs||[]):(xs||[]),newTs=room?'':same?oldTs:(xs?ts(xs):oldTs);
    var ok=true,label='';
    if(room&&(R.state==='unknown'||R.state==='off')&&was!=='room'){ok=false;label=R.state==='off'?'계정 여유 기준이 꺼져 있어 고를 수 없다':'계정 사용량을 못 읽어 고를 수 없다';}
    else if(v==='pick'&&!day){ok=false;label='날짜를 고른다';}
    else if(!v){ok=false;label='날짜를 고른다';}
    else if(!room&&!hm){ok=false;label='시각 꼴을 고친다';}
    else if(!room&&!future(f,day,hm)&&!(keep&&stamp===was)){ok=false;label='지난 시각이다 — 시각을 고친다';}
    else if(!room&&!earlyOk){ok=false;label='조건 꼴을 고친다';}
    var other=f.getAttribute('data-other'),said=f.getAttribute('data-was-text')||'없음';
    var to=room?ROOM:stamp?text(day,hm):'',shown=!stamp?'아직 안 고름':!room&&other&&other<stamp?text(other.slice(0,10),other.slice(11,16))+' · 판 '+f.getAttribute('data-other-k'):to;
    var cond=mode==='edit'&&squash(f.elements.cond.value)!==squash(f.getAttribute('data-was-cond'));
    var moved=mode!=='edit'||was!==stamp||newTs!==oldTs;
    if(ok&&!moved&&!cond){ok=false;label='바꾼 것이 없다';}
    if(ok)label=moved?to+' 예약':'먼저 잴 것 바꾸기';
    /* 누르면 바뀌는 것 */
    var line=q(f,'[data-rs-to]');
    if(line)line.innerHTML=(shown===said?'<span>'+esc(said)+' 그대로</span>':arrow(said,shown))
      +'<span class="say" data-rs-say>'+esc(stamp?say(f,R,room,day,hm,useXs,c.next):'')+'</span>';
    var el=q(f,'[data-rs-early]');
    if(el){
      var show=!!(newTs||oldTs);el.hidden=!show;if(el.previousElementSibling)el.previousElementSibling.hidden=!show;
      el.innerHTML=newTs===oldTs?'<span>'+esc(newTs)+' 그대로</span>':arrow(oldTs||'없음',newTs||'없음');
    }
    var cl=q(f,'[data-rs-cond]');if(cl)cl.innerHTML=cond?'<b>적은 글로 바뀐다</b>':'<span>그대로</span>';
    /* 언제 — 줄 덧글과 잠김 */
    var rd=q(f,'[data-rs-room]');if(rd)rd.textContent=roomDesc(R,was==='room',c.next);
    qa(f,'input[name=at]').forEach(function(i){
      if(!isDay(i.value))return;
      var lab=i.closest('label'),d=q(lab,'[data-rs-d]'),n=busy[i.value];
      if(i.value===c.day){
        var off=!!hm&&!future(f,i.value,hm)&&!(keep&&was===i.value+'T'+hm);
        i.disabled=off&&!i.checked;lab.classList.toggle('off',i.disabled);
        if(hm)d.textContent=off?hm+' 은 지났다 — 위 시각을 늦추면 고른다':text(i.value,hm)+(n?' · 그날 예약 '+n+'건':'');
      }else if(hm)d.textContent=text(i.value,hm)+(n?' · 그날 예약 '+n+'건':'');
    });
    var pd=q(f,'[data-rs-day]');if(pd)pd.textContent=v==='pick'&&day&&hm?text(day,hm)+(busy[day]?' · 그날 예약 '+busy[day]+'건':''):'';
    var tmd=q(f,'[data-rs-tmd]');if(tmd)tmd.innerHTML=esc(room?TIME_ROOM:TIME_NOTE)+'<span class="kb">'+(room?'':esc(TIME_KEYS))+'</span>';
    var det=q(f,'details.rsv-early');if(det)det.hidden=room;
    var ev=q(f,'[data-rs-ev]');if(ev){var vv=earlyOk&&useXs.length?says(useXs):'';ev.className=vv?'v':'d';ev.textContent=vv||'다른 이슈·머지가 끝나면';}
    var fn=q(f,'[data-rs-fnote]');if(fn)fn.hidden=room;
    var srv=f._srv||{};
    errRow(f,'time',f._tmBad?TIME_BAD:srv.time||'');
    errRow(f,'early',f._earlyBad&&!earlyOk?EARLY_BAD:srv.early||'');
    var go=q(f,'[data-rs-go]'),lb=q(f,'[data-rs-lab]');
    if(lb)lb.textContent=label;
    if(go)go.disabled=!!f._busy||!ok;
  }
  function syncAll(root){qa(root,'form[data-rs-do]').forEach(sync);}
  /* 시각을 고쳤다 — HH:MM 으로 적고, 계정 여유를 고른 채면 오늘(지금+5분 뒤면)이나 내일로 옮긴다(판단 16) */
  function commitTime(f){
    var tm=q(f,'input[name=time]'),n=parseHm(tm.value);
    f._tmBad=!n;if(f._srv)f._srv.time='';
    if(!n)return;
    tm.value=n;
    var r=q(f,'input[name=at]:checked');
    if(r&&r.value==='room'){
      var c=clock(f),d=new Date(c.day+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+1);
      var to=future(f,c.day,n)?c.day:d.toISOString().slice(0,10),i=q(f,'input[name=at][value="'+to+'"]');
      if(i){i.disabled=false;i.checked=true;}
    }
  }
  function init(root){
    var f=q(root,'form[data-rs-do=book]');if(!f)return;
    var t=Date.parse(f.getAttribute('data-now')||'');f._skew=isNaN(t)?0:t-Date.now();
    f._filling=true;
    var up=function(e){
      if(f._filling||!f.isConnected)return;
      var n=e.target.name;
      if(e.type==='input'&&n==='time'){f._tmBad=false;if(f._srv)f._srv.time='';}
      if(n==='early'){if(f._srv)f._srv.early='';f._earlyBad=e.type==='change';}
      if(e.type==='change'&&n==='time')commitTime(f);
      sync(f);
    };
    f.addEventListener('input',up);f.addEventListener('change',up);
    var tm=q(f,'input[name=time]');
    /* 위·아래 키 10분 — 23:50 위로, 00:00 아래로는 넘기지 않는다 */
    if(tm)tm.addEventListener('keydown',function(e){
      if((e.key!=='ArrowUp'&&e.key!=='ArrowDown')||e.altKey||e.ctrlKey||e.metaKey)return;
      e.preventDefault();
      var h=parseHm(tm.value)||f.getAttribute('data-hm')||'08:00',m=mins(h);
      m=e.key==='ArrowUp'?(m<1430?Math.min(m+10,1430):m):(m>0?Math.max(m-10,0):m);
      tm.value=hhmm(m);commitTime(f);sync(f);
    });
    /* 날짜 고르기를 고르면 그 칸으로 이어 간다 — 줄을 화살표로 지나갈 때는 초점을 안 뺏는다 */
    q(f,'input[value=pick]').addEventListener('click',function(e){
      if(!e.detail)return;
      var d=q(f,'input[name=day]');d.focus({preventScroll:true});try{d.showPicker();}catch(x){}
    });
    sync(f);
    /* 「비우기」는 사건 없이 칸을 되돌린다(web/keep.js) — 되살린 줄이 서고 걷힐 때 단추와 표를 다시 맞춘다 */
    if(window.MutationObserver)new MutationObserver(function(ms){
      if(ms.some(function(m){return [].concat([].slice.call(m.addedNodes),[].slice.call(m.removedNodes)).some(function(x){return x.nodeType===1&&x.classList.contains('kp-line');});})){f._tmBad=f._earlyBad=false;sync(f);}
    }).observe(f,{childList:true});
    setTimeout(function(){f._filling=false;},0);      /* 갈아 끼운 칸이 내는 change 는 거른다(시안 15절) */
  }

  /* ── 창 ── */
  var D=null,opener=null,open=false,skip=0,timer=0,turn=0,src='',tick=0,slow=0;
  function mine(){try{return !!(history.state&&history.state.rsv);}catch(e){return false;}}
  function dur(){
    if(window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches)return 0;
    var v=parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--t-med'));return isNaN(v)?300:v;
  }
  function build(){
    if(D)return;
    D=document.createElement('dialog');D.className='rsv';D.setAttribute('aria-labelledby','rsv-t');
    document.body.appendChild(D);
    D.addEventListener('cancel',function(e){e.preventDefault();hide();});          /* Esc 와 안드로이드의 뒤로 가기 */
    D.addEventListener('click',function(e){if(e.target===D)hide();});              /* 막 — 창 안 여백은 `.rsv-in` 이 차지한다 */
    D.addEventListener('close',function(){if(open)hide(false,true);});             /* 브라우저가 바로 닫았다(Esc 두 번) */
  }
  function focusFirst(){
    var i=q(D,'input[name=at]:checked')||q(D,'#rsv-t');if(i)i.focus({preventScroll:true});
  }
  function fill(html){clearTimeout(slow);D.innerHTML=html;if(window.wdKeep)window.wdKeep.restore(D);init(D);if(window.wdRecheck&&window.wdRecheck.all)window.wdRecheck.all();focusFirst();}      /* 쓰던 것을 먼저 세워야 창이 그 값으로 말을 맞춘다 */
  function fail(html){
    fill('<div class="rsv-in"><div class="rsv-h"><h2 id="rsv-t" tabindex="-1">예약</h2><a class="rsv-x" data-rs-x href="'+esc(src)+'">닫기</a></div>'
      +(html||'<p class="dgn-fail">예약 창을 읽지 못했다 — 관제소에 닿지 않는다</p>')
      +'<div class="rsv-foot"><button type="button" class="btn ghost" data-rs-again data-keep-label="next">'+ic('refresh')+' 다시 받기</button></div></div>');
  }
  function load(){
    var me=++turn;
    fetch(src+(src.indexOf('?')<0?'?':'&')+'frag=1',{credentials:'same-origin',cache:'no-store'})      /* 다시 챙길 날 창(web/recheck.js)의 주소는 물음표가 없을 수 있다 */.then(function(r){
      return r.text().then(function(h){return {ok:r.ok,html:h};});
    }).then(function(x){
      if(me!==turn||!open)return;
      if(x.html.indexOf('rsv-in')<0){fail(x.html.indexOf('dgn-fail')>=0?x.html:'');return;}
      fill(x.html);
    }).catch(function(){if(me===turn&&open)fail('');});
  }
  function show(a){
    build();clearTimeout(timer);
    /* 행 메뉴에서 열었으면 메뉴를 닫고, 닫은 뒤에는 그 메뉴 단추로 돌아온다 */
    var m=a.closest('details.rowmenu');if(m)m.open=false;
    if(!(open&&D.contains(a)))opener=m&&q(m,'summary')||a;      /* 창 안 링크(취소 창으로, 새로 예약하기)로 다시 열어도 처음 연 자리로 돌아온다 */
    src=a.href;
    /* 읽는 중(판단 47) — 5초가 넘으면 한 줄을 더한다 */
    D.innerHTML='<div class="rsv-in"><p class="rsv-load" id="rsv-t" tabindex="-1">'+ic('progress_activity','spin')+'예약을 읽는 중</p>'
      +'<p class="rsv-why" data-rs-slow hidden>오래 걸린다 — 관제소에 닿는 중이다</p></div>';
    clearTimeout(slow);slow=setTimeout(function(){var w=D&&q(D,'[data-rs-slow]');if(w)w.hidden=false;},5000);
    if(!D.open)D.showModal();
    if(!open){open=true;if(!mine())try{history.pushState({rsv:1},'');}catch(e){}}
    clearInterval(tick);tick=setInterval(function(){if(open)syncAll(D);},30000);      /* 열린 동안 오늘 잠김과 지난 시각을 다시 잰다 */
    q(D,'#rsv-t').focus({preventScroll:true});
    void D.offsetWidth;D.classList.add('on');      /* 처음 꼴을 한 번 재게 한 뒤 켜야 들어오는 전환이 돈다 */
    load();
  }
  /* 닫기 — 뒤로 가기(`pop`)가 아니면 열 때 쌓은 기록 칸을 걷는다. 그 popstate 는 늦게 와서 하나 거른다 */
  function hide(pop,now,after){
    if(!open){if(after)after();return;}
    open=false;turn++;D.classList.remove('on');clearInterval(tick);clearTimeout(slow);
    if(!pop&&mine()){skip++;try{history.back();}catch(e){skip--;}}
    var fin=function(){
      var to=opener&&opener.isConnected?opener:null;opener=null;
      if(D.open)D.close();D.innerHTML='';if(to)to.focus({preventScroll:true});if(after)after(to);
    };
    clearTimeout(timer);
    var ms=now?0:dur();if(ms)timer=setTimeout(fin,ms);else fin();
  }
  window.addEventListener('popstate',function(){
    if(skip>0){skip--;return;}
    if(open&&!mine())hide(true);
  });
  /* 창을 연 채 떠났다가(지금 띄우기) 뒤로 가기로 돌아왔다 — 창 없는 빈 칸이라 걷는다. 쪽이 처음 실릴 때도 오는 사건이라, 되살아난 쪽이 아닌데
     열려 있으면 다 실리기 전에 사람이 연 창이다 — 둔다(이슈 #20816) */
  window.addEventListener('pageshow',function(e){
    if(!mine())return;
    if(!open){skip++;history.back();}else if(e.persisted)hide(false,true);
  });

  document.addEventListener('click',function(e){
    var t=e.target;if(!t.closest||e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    var a=t.closest('a[data-resv]');
    if(a){if(window.fetch&&window.HTMLDialogElement){e.preventDefault();show(a);}return;}
    var again=t.closest('.rsv-pg [data-rs-again]');if(again){again.disabled=true;location.reload();return;}      /* 화면 한 장 — 쪽을 다시 받는다 */
    if(!D||!D.contains(t))return;
    if(t.closest('[data-rs-x]')){e.preventDefault();hide();}
    else if(t.closest('[data-rs-again]')){t.closest('[data-rs-again]').disabled=true;load();}
  });

  /* 글 칸의 Ctrl+Enter — 창이 떠 있는 동안 셸 단축키(web/keys.js)는 쉰다 */
  document.addEventListener('keydown',function(e){
    var t=e.target;if(e.key!=='Enter'||!(e.ctrlKey||e.metaKey)||e.defaultPrevented||!t.matches||!t.matches('dialog.rsv textarea'))return;
    e.preventDefault();t.form.requestSubmit();
  });

  /* ── 보내기 ── */
  function lock(root,on){
    [].forEach.call(root.querySelectorAll('form[data-rs-do]'),function(f){
      f._busy=on;
      if(f.getAttribute('data-rs-do')==='book')sync(f);else q(f,'[data-rs-go]').disabled=on;
    });
  }
  /* 칸이 붙은 거절(`field` time·early)은 그 칸 아래에 서고 단추는 남는다(칸을 고치면 풀린다). 그 밖의 거절과 닿지 않음은 거절 띠를 세우고
     걸기 단추를 걷어 「다시 열기」를 채운 주 단추로 세운다(판단 36) — 서버 값이 정본이라 다시 받으면 입력을 버린다 */
  function refuse(f,said,field){
    if(field&&q(f,'input[name='+field+']')){
      f._srv={};f._srv[field]=said;sync(f);
      if(field==='early'){var d=q(f,'details.rsv-early');if(d)d.open=true;}
      q(f,'input[name='+field+']').focus({preventScroll:true});return;
    }
    var ft=q(f,'.rsv-foot')||f,old=q(f.closest('.rsv-in'),'.rsv-err');if(old)old.remove();
    var p=document.createElement('div');p.className='rsv-err';p.setAttribute('role','alert');
    p.innerHTML=ic('priority_high')+'<span class="t"></span>';
    q(p,'.t').textContent=said;
    ft.insertBefore(p,ft.firstChild);
    var go=q(f,'[data-rs-go]'),fn=q(f,'[data-rs-fnote]');if(go)go.hidden=true;if(fn)fn.hidden=true;
    var b=q(ft,'[data-rs-again]');
    if(!b){b=document.createElement('button');b.type='button';b.className='btn';b.setAttribute('data-rs-again','');b.innerHTML=ic('refresh')+'<span>다시 열기</span>';ft.appendChild(b);}
    b.disabled=false;b.focus({preventScroll:true});
  }
  function said(n,j){
    if(window.wdDiag){
      hide(false,false,function(to){          /* 누른 단추가 새 조각과 함께 사라졌으면 초점은 그 줄로 */
        var r=q(document,'[data-dg="'+n+'"][data-src]')||q(document,'[data-dg="'+n+'"]');
        if(r&&!to){if(!r.hasAttribute('tabindex'))r.tabIndex=-1;r.focus({preventScroll:true});}
      });
      window.wdDiag.said(n,j);return;
    }
    /* 진단이 없는 화면(이슈 목록) — 창이 닫힌 뒤 목록을 다시 받게 알린다(web/flow.js 가 받으면 기본 동작을 막는다). 받는 쪽이 없으면 쪽을 다시 연다 */
    hide(false,false,function(){
      var ev=new CustomEvent('wd:diag',{cancelable:true,detail:{iid:+n,ok:!!j.ok,said:j.said,undo:false}});
      if(!document.dispatchEvent(ev))return;
      if(j.lost){if(window.wdFresh&&wdFresh.toast)wdFresh.toast('#'+n+' '+j.said);return;}      /* 닿지 않는 쪽을 다시 열면 보던 화면까지 잃는다 */
      if(window.wdFresh&&wdFresh.note)wdFresh.note('#'+n+' '+j.said);
      (function go(){if(mine())setTimeout(go,20);else location.reload();})();      /* 기록 칸을 걷은 뒤에 */
    });
  }
  document.addEventListener('submit',function(e){
    var f=e.target;if(e.defaultPrevented||!f.matches||!f.matches('form[data-rs-do]')||!window.fetch)return;
    e.preventDefault();
    var tm=q(f,'input[name=time]');if(tm&&parseHm(tm.value)&&tm.value!==parseHm(tm.value)){commitTime(f);sync(f);}      /* Enter 로 바로 보냈다 */
    if(f._busy||q(f,'[data-rs-go]').disabled||q(f,'[data-rs-go]').hidden)return;
    var root=f.closest('.rsv-in'),n=root.getAttribute('data-rs'),fd=new FormData(f);
    fd.set('fmt','json');lock(root,true);
    fetch(f.action,{method:'POST',credentials:'same-origin',body:new URLSearchParams(fd)}).then(function(r){
      return r.json().then(function(j){return {code:r.status,j:j};});
    }).then(function(x){
      if(x.j.ok&&window.wdKeep)window.wdKeep.done(f);      /* 받아졌다 — 남겨 둔 것을 지운다 */
      if(x.j.ok&&root.closest('.rsv-pg')){location.href=q(root,'[data-rs-x]').href;return;}
      if(x.j.ok||!root.isConnected){said(n,x.j);return;}      /* 답이 오기 전에 창을 닫았으면 거절도 머리 줄에 남긴다 */
      lock(root,false);refuse(f,x.j.said,x.j.field||'');
      if(x.code===409&&window.wdDiag)window.wdDiag.again(n);      /* 뒤 화면도 낡았다 */
    },function(){if(root.isConnected){lock(root,false);refuse(f,LOST,'');}else said(n,{ok:false,said:LOST,lost:true});});
  });

  var pg=document.querySelector('.rsv-pg .rsv-in');if(pg)init(pg);
  window.wdResv={show:show,hide:function(after){hide(false,false,after);}};      /* after: 닫히고 난 뒤(다시 챙길 날 창, web/recheck.js) */
})();
