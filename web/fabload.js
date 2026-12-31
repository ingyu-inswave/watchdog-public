/* 폰 ＋ 단추의 부하(이슈 #20679) — 고리·낱말과 ＋ 판의 부하 줄이 타워 부하를 말한다. 정본은
   specs/2026-12-24-fab-load-20679-mockups/decisions.md 3·6절이고, 어디에 서는지(띠와 고리)는
   specs/2026-12-28-load-strip-20769-mockups/decisions.md 0·4.3·4.7·4.8절이다.
     - 정도(주의·위험)는 서버의 `statusbar` 판정(`load.lv`, `load.o`)을 그대로 쓴다. 여기서 다시 판정하지 않고 새 문턱을 두지 않는다. 코어 수는
       크기(고리 길이·두께, 막대)를 셈하는 데만 쓴다.
     - 값은 `wdMenuCnt.load()`(web/menucnt.js)가 `GET /menu-counts` 의 답에서 낸다. 새 요청은 없다.
     - 손맛 상수(숨·붙드는 시간)는 `esqFeel.K` 를 부른 쪽이 넘긴다.
   DOM 도 저장소도 안 보는 판정은 `pure` 에 모았다(tests/test_fabload_js.py 가 node 로 잰다). 돌려주는 것은 글자 그대로라 HTML 이스케이프는
   그리는 쪽이 한다(상자 이름, 이슈 제목).

   그리는 것(이 파일의 뒤쪽, tests/test_fabload_web.py) — 폰 판정에서만. `.fab` 에 `fl-on`(부하를 그린다, 낱말)·`fl-ring`(고리가 서는 값)·`fl-over`
   (닫힌 고리)·`fl-stop`·`fl-none`(값 없음, 점선)·`fl-breathe`(숨)·`fl-still`(첫 그림, 전환 없음)을 단다. 손가락이 쥔 단추는 다시 짓지 않는다.
   넘는 순간은 고리가 서면 숨, 띠만 서면 ＋ 위 낱말 「부하 넘침」이 6초 선다(`noting`). 띠가 서는 값의 ＋ 는 이름에 단추 위 낱말만 붙인다.
   숨의 기억 `localStorage` `wd.fab.over`+경로 접두는 그려지는 문서만 적는다 — 폰 단계 껍데기의 가려진 칸은 값을 받아도 숨을 써 버리지 않는다. `wdFabLoad.paint()` 는 menucnt.js 가 답마다 부르고, `opened()`·`closed()` 는 fab.js 가 판을 펴고 접을 때 부른다.

   판의 부하 줄(`.fabload`, 6.4) — 줄의 유무(부하 줄, 탈 난 값마다의 줄, 많이 쓰는 것)는 `opened()` 에서 한 번 정하고 `closed()` 까지 글·수·막대·
   정도만 고친다. 미는 손가락 밑에서 칸이 움직이면 안 된다. 값이 하나도 오기 전에 폈으면 다른 PC 의 줄만 첫 값이 온 때 더한다. 많이 쓰는 것은 넘은 채 펼 때만 서고 두 줄 높이를 처음부터 잡는다. 그 값
   `GET /issues/load?users=1` 은 펼 때 묻고, `ready` 가 아니면 2초 뒤 다시 묻되 다섯 번에 그친다. `hint()` 는 처음 안내의 고리·띠 줄 글이고
   `learned()` 는 띠 안내를 본 것을 적는다(`wd.load.strip`, fab.js).

   PC 여럿의 띠(이슈 #20848) — 정본은 specs/2026-12-30-load-layers-20848-mockups/decisions.md 4·5·7절. 답 `load.pcs[]` 의 `s`(띠에 선다)·
   `run`(시험만 받는 PC)·`out`(빼 둔 PC, 까닭은 `why`)과 설정 `.fab` 의 `data-pcs`(`side` 나란히 | `lay` 겹 | `one`, 없으면 `one`)를 읽는다.
   셈과 글(`boxes`·`zone`·`layout`·`sayAll`·`places`)은 `pure` 이고 그리기는 web/loadstrip.js 다. 띠에 둘 이상 서면 판의 줄마다 첫 줄 밑에
   자리 글(`.fabld-at`)이 서고(서는지는 줄을 지을 때 한 번), 처음 안내는 따로 본 것을 적는다(`wd.load.pcs`). 한 대면 지금과 같다. */
(function(){
  if(window.wdFabLoad)return;
  var STALE_MS=60000;                                   /* menucnt.js 의 STALE_MS 와 같다(설계 6.1) */
  var NAMES={temp:'온도',disk:'디스크',mem:'메모리',cpu:'CPU'};      /* 넷 다 받침이 없어 조사는 「가」다 */
  var NOTE='부하 넘침';                                  /* 띠만 설 때 넘는 순간 ＋ 위에 서는 낱말(이슈 #20769) */
  var BUTTON={temp:1,disk:1,mem:1};                     /* 단추 위에 낱말로 서는 값 — cpu 는 판에만(판단 5) */
  var HOT=2;                                            /* 많이 쓰는 것의 주의색 코어(web/issueload.js `WARN`) */
  var WHY={wait:'값을 받는 중이다',lost:'관제소에서 1분 넘게 답이 없다'};
  var RUN_ONLY='무거운 시험만 받는 PC',OUT='일을 안 받아 띠에 서지 않는다';
  var NONE='0.3코어 넘게 쓰는 이슈나 세션이 없다. 위 줄을 누르면 프로그램 이름까지 본다';

  function base(){return window.WD_BASE||'';}
  function f1(x){return Number(x).toFixed(1);}
  function degree(lv){return lv==='stop'?'위험':'주의';}
  function loud(o){return o[3]==='warn'||o[3]==='stop';}
  function waiting(l,c){return Math.ceil(Math.round((l-c)*10)/10);}
  /* 판의 둘째 줄 글 — 넘었으면 기다리는 작업, 아니면 빈 코어 */
  function queued(l,c){return '작업 '+waiting(l,c)+'개쯤이 차례를 기다린다';}
  function room(l,c){var free=Math.floor(c-l);return free>0?free+'코어쯤 비어 있다':'빈 코어가 거의 없다';}
  /* `o` 한 줄의 글 — 「온도 91° 위험」, 못 읽은 값은 「온도 못 읽음」 */
  function other(o){return o[1]+' '+o[2]+(loud(o)?' '+degree(o[3]):'');}

  /* 6.1 의 표 — info 는 `wdMenuCnt.load()` 의 {v, t, lost}. 'val' 값 있음, 'fail' 서버가 못 얻음, 'wait' 재는 중, 'lost' 1분 넘게 답 없음,
     'none' 답에 `load` 가 없음(옛 서버·링크 표 — 지금의 ＋) */
  function phase(info,now){
    var t=info&&info.t,v=info&&info.v;
    if(typeof t==='number'&&now-t>=0&&now-t<STALE_MS)return !v?'none':v.fail?'fail':'val';
    return info&&info.lost!=null&&info.lost>=STALE_MS?'lost':'wait';
  }
  /* 고리(3절) — held 는 내려온 뒤 붙드는 중. len 은 둘레의 %(넘지 않으면 96 에서 멈춰 틈이 남는다), t 는 두께 px */
  function ring(load,held){
    var l=load.l[0],c=load.cores,on=!!load.lv||!!held;
    return {on:on,stop:load.lv==='stop',len:on?100:Math.min(96,Math.floor(l*100/c)),t:l>c?4+12*(1-c/l):4};
  }
  /* 넘음을 붙드는 규칙과 숨(6.2) — mem 은 마지막으로 넘어 있던 때(ms) 또는 null. 풀려도 mem 은 남는다(다음 숨의 10분을 여기서 잰다) */
  function over(mem,now,lv,K){
    var m=typeof mem==='number'&&isFinite(mem)?mem:null,age=m===null?null:now-m;
    if(lv)return {mem:now,on:true,breathe:age===null||age>K.breathGap};
    return {mem:m,on:age!==null&&age>=0&&age<K.cool,breathe:false};
  }
  /* 단추 위 낱말(6.3) — {t, lv} 또는 null. `o` 의 주의·위험(서버가 위험부터 싣는다)이 부하의 「못 읽음」보다 먼저다 */
  function word(load,ph){
    if(ph==='lost')return {t:'못 읽음',lv:'off'};
    if(ph!=='val'&&ph!=='fail')return null;
    var i,o;
    for(i=0;i<load.o.length;i++){
      o=load.o[i];
      if(BUTTON[o[0]]&&loud(o))return {t:NAMES[o[0]],lv:o[3]};
    }
    return ph==='fail'&&load.fail[0]!=='재는 중'?{t:'못 읽음',lv:'off'}:null;
  }
  /* 읽는 이름의 「빠른 액션 — 」 뒤. 'none' 은 빈 글(이름을 안 바꾼다) */
  function say(load,ph){
    if(ph==='none')return '';
    if(ph==='wait')return '부하 재는 중';
    if(ph==='lost')return '부하 못 읽음';
    var head=ph==='fail'?'부하 '+load.fail[0]:'부하 '+f1(load.l[0])+', '+load.cores+'코어'
      +(load.lv?', '+degree(load.lv)+', 작업 '+waiting(load.l[0],load.cores)+'개쯤이 기다린다':'');
    return head+load.o.map(function(o){return '. '+other(o);}).join('');
  }
  /* 어디에 서나(이슈 #20769, 0.1 표) — 설정 `fab.load` 의 값마다 위 띠, 아래 띠, ＋ 고리 */
  function seats(m){return {top:m==='top'||m==='both'||m==='topfab'||m==='all',bot:m==='bot'||m==='both'||m==='all',ring:m==='topfab'||m==='all'||m==='fab'};}
  /* 띠(4.2) — c 는 칸 여덟(l 선, d 점, . 빈 자리), on 이면 이어진 윗줄, w 는 아랫줄 칸 수. 오른쪽 끝은 늘 코어 수다. 'none' 은 null(띠가 없다) */
  function strip(load,ph,held){
    if(ph==='none')return null;
    if(ph!=='val')return {c:ph==='wait'?'dddddddd':'ll....ll',on:false,stop:false,w:0};
    var l=load.l[0],c=load.cores,n=Math.max(1,Math.min(8,Math.ceil(l*8/c)));
    return {c:'llllllll'.slice(0,n)+'dddddddd'.slice(n),on:!!load.lv||!!held,stop:load.lv==='stop',
      w:load.lv&&l>c?Math.max(1,Math.min(8,Math.ceil((l-c)*8/c))):0};
  }
  /* 띠가 설 때 ＋ 의 이름 뒤에 붙는 글(4.7) — 단추 위 낱말만 말한다. 부하의 수는 띠의 이름이 말한다 */
  function tag(w){return !w?'':w.lv==='off'?'부하 '+w.t:w.t===NOTE?w.t:w.t+' '+degree(w.lv);}
  /* PC 여럿의 띠(이슈 #20848) — 띠에 서는 PC 들 {n, l, c, lv, ph}. 맨 앞이 관제소 PC, 뒤는 답의 차례다.
     ph 는 '' 값 있음, 'fail' 못 읽음, 'wait' 재는 중. 답이 묵었거나 아직이면 모두 그렇게 본다 */
  function boxes(load,ph,form){
    if(ph==='none')return [];
    var gone=ph==='lost'?'fail':ph==='wait'?'wait':'',v=load||{};
    var out=[{n:v.box||'',l:v.l&&v.l[0],c:v.cores,lv:v.lv||'',ph:gone||(ph==='fail'?(v.fail[0]==='재는 중'?'wait':'fail'):'')}];
    if(form==='side'||form==='lay')(v.pcs||[]).forEach(function(p){
      if(p.s)out.push({n:p.n,l:p.l,c:p.c,lv:p.lv||'',ph:gone||(p.why!==undefined||typeof p.l!=='number'||!p.c?'fail':'')});
    });
    return out;
  }
  /* 구역이 m 개일 때 한 구역의 칸 수 n 과 구역 사이 g px */
  function zone(m){return m>8?{n:1,g:12}:{n:m<4?4:m<5?3:2,g:28};}
  /* 두 대부터의 그림 — S 는 PC 마다의 조각(차례는 그리는 차례, i 가 ps 의 번호), Z 는 구역 사이의 금. l·r·x 는 [%, px], 나머지는 px.
     c 는 칸(l 선, d 점), y·t 칸의 자리와 두께, on 이면 이어진 줄(oy·oh), w 는 아랫줄 칸 수, un 이면 빗금(높이 uh). held 는 관제소 PC 만 붙든다.
     key 가 같으면 요소를 새로 짓지 않아도 된다 */
  function layout(ps,form,held){
    var S=[],Z=[],all=ps.map(function(p,i){return i;}),rest=all.slice(1);
    function over_(i){return !ps[i].ph&&(!!ps[i].lv||i===0&&!!held);}
    function put(i,l,r,n,y,t,oy,oh,two){
      var p=ps[i],on=over_(i),k=p.ph?0:Math.max(1,Math.min(n,Math.ceil(p.l*n/p.c))),c='',j;
      for(j=0;j<n;j++)c+=j<k?'l':'d';
      S.push({i:i,l:l,r:r,n:n,c:c,y:y,t:t,on:on,stop:on&&p.lv==='stop',oy:oy,oh:oh,
        w:two&&on&&p.lv&&p.l>p.c?Math.max(1,Math.min(n,Math.ceil((p.l-p.c)*n/p.c))):0,un:p.ph==='fail',uh:two?6:t});
    }
    function split(q,y,h,f){
      var m=q.length,z=zone(m);
      q.forEach(function(i,k){
        f(i,[100*k/m,z.g*k/m],[100*(m-1-k)/m,z.g*(m-1-k)/m],z.n);
        if(k)Z.push({x:[100*k/m,z.g*(k/m-.5)-1],y:y,h:h});
      });
    }
    if(form==='lay'){
      var A=over_(0),B=rest.some(over_);
      put(0,[0,0],[0,0],8,0,2,0,A?(B?2.5:3):2,false);
      split(rest,3.5,2.5,function(i,l,r,n){var h=over_(i)?(A?2.5:3):2;put(i,l,r,rest.length<2?8:n,4,2,6-h,h,false);});
    }else split(rest.concat([0]),0,6,function(i,l,r,n){put(i,l,r,n,0,2,0,4,true);});
    return {key:form+S.map(function(s){return s.n;}).join(),S:S,Z:Z};
  }
  /* 띠의 읽는 이름 — 관제소 PC, 다른 PC, 관제소 PC 의 다른 탈 차례. 한 대면 지금 글이다 */
  function sayAll(load,ph,form){
    var ps=boxes(load,ph,form),known=ph==='val'||ph==='fail';
    if(ps.length<2)return ps.length?(load&&load.box?load.box+' ':'')+say(load,ph):'';
    return ps.map(function(p){
      var v=p.ph==='wait'?'재는 중'
        :!p.ph?f1(p.l)+', '+p.c+'코어'+(p.lv?', '+degree(p.lv)+', 작업 '+waiting(p.l,p.c)+'개쯤이 기다린다':'')
        :known&&typeof p.l==='number'&&!p.c?f1(p.l)+', 코어 수 못 읽음':'못 읽음';
      return (p.n?p.n+' ':'')+'부하 '+v;
    }).concat(known?load.o.map(other):[]).join('. ');
  }
  /* 한 칸의 코어 수 */
  function per(c,n){return Math.round(c/n*10)/10+'코어'+(c%n?'쯤':'');}
  /* ＋ 판의 자리 글(7절) — boxes 차례의 글. 띠가 없거나 한 대면 []. 코어 수를 모르면 자리만 말한다 */
  function places(load,ph,mode,form){
    var s=seats(mode),ps=boxes(load,ph,form),k=ps.length;
    if(k<2||!(s.top||s.bot))return [];
    return ps.map(function(p,i){
      var nth='왼쪽에서 '+i+'번째',at,n;
      if(form==='lay'){
        at=!i?'위 겹':'아래 겹'+(k<3?'':'의 '+(k<4?(i<2?'왼쪽':'오른쪽'):nth));
        n=!i||k<3?8:zone(k-1).n;
      }else{
        at=!i?(k>3?'오른쪽 끝':'오른쪽'):k<3?'왼쪽':k<4?(i<2?'왼쪽':'가운데'):nth;
        n=zone(k).n;
      }
      return '띠의 '+at+(!i&&!p.ph&&s.ring?'과 ＋ 둘레':'')+(p.ph==='fail'?', 빗금은 못 읽었다는 뜻이다':p.c?', 한 칸 '+per(p.c,n):'');
    });
  }
  /* 처음 안내의 띠 줄(4.8, 0.2) — 띠가 없는 값이면 빈 글. 띠에 둘 이상 서면(form·ph 를 준 때) 구역을 말한다 */
  function guide(mode,load,form,ph){
    var s=seats(mode),at=s.top&&s.bot?(s.ring?'맨 위와 맨 아래 띠, ＋ 둘레가':'맨 위와 맨 아래 띠가'):s.top?(s.ring?'맨 위 띠와 ＋ 둘레가':'맨 위 띠가'):s.bot?'맨 아래 띠가':'';
    if(!at)return '';
    var ps=boxes(load,ph,form);
    if(ps.length>1&&(s.top||s.bot)){
      var me=ps[0].n,far=ps.slice(1).map(function(p){return p.n;}),lay=form==='lay';
      return (s.top&&s.bot?'맨 위와 맨 아래 띠':s.top?'맨 위 띠':'맨 아래 띠')+'는 PC 마다 한 '+(lay?'겹':'구역')+'이다. '
        +(lay?'위가 '+me+', 아래'+(far.length<2?'가 ':'는 왼쪽부터 ')+far.join(', '):far.length<2?'왼쪽이 '+far[0]+', 오른쪽이 '+me:'왼쪽부터 '+far.concat(me).join(', '))
        +' 부하다. 칸이 다 차면 그 PC 의 코어가 다 일하고, 넘으면 이어져 두꺼워진다. 빗금은 못 읽은 PC 다.'+(s.ring?' ＋ 둘레는 '+me+'만 말한다.':'');
    }
    return at+' '+(load&&load.box?load.box+' ':'')+'부하다. 여덟 칸이 다 차면 코어'+(load&&load.cores?' '+load.cores+'개':'')+'가 다 일한다. 넘으면 칸이 이어져 두꺼워지고, 그 아랫줄이 차례를 기다리는 작업이다.';
  }
  /* 판의 부하 줄(6.4) — {name, n, cores, lv, sub, trend, bar, mark, o}. 값이 없으면 n 은 「재는 중」·「못 읽음」, cores·bar·mark 는 null 이고
     sub 는 까닭이다(why 를 주면 그 글). wait·lost 의 load 는 묵은 것이라 상자 이름만 쓴다. o 의 차례는 `load.o` 그대로라 정도는 거기서 읽는다 */
  function row(load,ph,why){
    var out={name:load&&load.box?load.box+' 부하':'부하',n:'',cores:null,lv:'',sub:'',trend:'',bar:null,mark:null,o:[]};
    if(ph!=='val'){
      out.n=ph==='wait'?'재는 중':ph==='fail'?load.fail[0]:'못 읽음';
      out.sub=why||(ph==='fail'?load.fail[1]:WHY[ph]||'');
      if(ph==='fail')out.o=load.o.map(other);
      return out;
    }
    var l=load.l[0],c=load.cores,full=Math.max(l,c),d=Math.round(l)-Math.round(load.l[1]),bad=load.o.filter(loud)[0];
    out.n=f1(l);
    out.cores=c;
    out.lv=load.lv;
    out.sub=load.lv?queued(l,c)
      :bad?'부하는 안 넘었지만 '+NAMES[bad[0]]+'가 '+(bad[3]==='stop'?'위험이다':'주의다')
      :room(l,c);
    out.trend=d>0?'오르는 중':d<0?'내려가는 중':'그대로';
    out.bar=Math.round(l/full*1000)/10;
    out.mark=Math.round(c/full*1000)/10;
    out.o=load.o.map(other);
    return out;
  }
  /* `load.pcs[].o` 한 줄의 글 — 「디스크 96% 위험」 */
  function farValue(o){return o[0]+' '+o[1]+(o[2]?' '+degree(o[2]):'');}
  /* 다른 PC 마다 한 줄(이슈 #20676) — `load.pcs` 의 하나씩 {key, name, n, c, w, lv, bar, mark, sub, slv}. 관제소가 못 읽은 PC 는 「모름」과 까닭이다.
     답이 묵었으면(ph 가 val·fail 이 아니면) 옛 값을 지금 값으로 말하지 않는다.
     빼 둔 PC(`out`)는 까닭만 말한다. 시험만 받는 PC(`run`)의 셋째 줄은 탈 난 값(못 읽은 값 포함), 빈 코어나 기다리는 작업, 그 뜻이다(이슈 #20848) */
  function pcs(load,ph){
    var known=ph==='val'||ph==='fail';
    return (load&&load.pcs||[]).map(function(p){
      var out={key:p.n,name:p.n+' 부하',n:'',c:'',w:'',lv:'',bar:null,mark:null,sub:'',slv:''},full;
      if(!known){out.n=ph==='wait'?'재는 중':'못 읽음';out.sub=WHY[ph]||'';return out;}
      if(p.out){out.name=p.n;out.n=p.why;out.sub=OUT;out.out=true;return out;}
      if(p.why!==undefined){out.n='모름';out.sub=p.why;return out;}
      out.sub=p.o.map(farValue).join(' · ');
      out.slv=p.o.some(function(o){return o[2]==='stop';})?'stop':p.o.some(function(o){return o[2];})?'warn':'';
      if(typeof p.l!=='number'){out.n='못 읽음';return out;}
      out.n=f1(p.l);out.lv=p.lv;out.w=p.lv?degree(p.lv):'';
      if(p.c){
        full=Math.max(p.l,p.c);
        out.c='/ '+p.c+'코어';out.bar=Math.round(p.l/full*1000)/10;out.mark=Math.round(p.c/full*1000)/10;
        if(p.run)out.sub=p.o.filter(function(o){return o[2]||o[1]==='못 읽음';}).map(farValue)
          .concat(p.lv?queued(p.l,p.c):room(p.l,p.c),RUN_ONLY).join(' · ');
      }
      return out;
    });
  }
  /* 많이 쓰는 것(6.4) — `GET /issues/load?users=1` 의 답. {head, rows} 또는 {empty}, 아직이면(`ready` 아님, `top` 없는 옛 서버) null */
  function users(reply){
    if(!reply||reply.state!=='ready'||!Array.isArray(reply.top))return null;
    var top=reply.top.slice(0,2),sum=0;
    if(!top.length)return {empty:NONE};
    var rows=top.map(function(r){
      var issue=r.kind==='issue';
      sum+=r.cpu;
      return {href:issue?base()+'/issues/'+encodeURIComponent(r.n):base()+'/infra#cpu',n:issue?r.n:null,t:r.t||'',cpu:f1(r.cpu),hot:r.cpu>=HOT};
    });
    return {head:(rows.length>1?'둘이 ':'')+f1(sum)+(typeof reply.use==='number'?' / 전체 '+f1(reply.use):'')+'코어',rows:rows};
  }

  var API=window.wdFabLoad={pure:{phase:phase,ring:ring,over:over,word:word,say:say,row:row,pcs:pcs,users:users,
    seats:seats,strip:strip,tag:tag,guide:guide,boxes:boxes,zone:zone,layout:layout,sayAll:sayAll,places:places}};

  /* ── 그리기 ── */
  if(typeof document==='undefined'||!window.matchMedia)return;
  var fab=document.querySelector('.fab'),main=fab&&fab.querySelector('.fabmain'),tog=document.getElementById('fabtog');
  if(!main)return;
  var arc=fab.querySelector('.fabring .v'),wordEl=fab.querySelector('.fabword'),halo=fab.querySelector('.fabhalo');
  var MQ=window.matchMedia('(max-width:1179px) and (pointer:coarse)'),RM=window.matchMedia('(prefers-reduced-motion:reduce)');
  var K0={breaths:3,breath:2000,breathGap:600000,cool:30000,loadLen:600};        /* web/feel.js `K` 가 없는 문서의 같은 값 */
  var hot=false,pending=false,timer=0;            /* hot 지금 값이 넘었다, pending 숨(이나 낱말)을 빚졌다 */
  var noting=false,shown=null;                    /* noting 「부하 넘침」이 선 동안, shown 지금 그리는 {load, ph} — 낱말과 이름이 읽는다 */
  var SEEN='wd.load.strip',SEEN_PCS='wd.load.pcs';   /* 띠 안내를 본 기기 — 한 대의 것, PC 여럿의 것 */
  var toldPcs=false;                              /* 방금 고른 안내가 PC 여럿의 것이다 — 안 보여 준 안내를 본 것으로 적지 않는다 */
  function sat(){return seats(fab.getAttribute('data-load'));}
  function K(){var k=window.esqFeel&&window.esqFeel.K;return k&&k.breaths?k:K0;}
  function key(){return 'wd.fab.over'+base();}
  var OWE='wd.fab.owe'+base();
  function read(){try{var s=localStorage.getItem(key());return s===null?null:Number(s);}catch(e){return null;}}
  function write(ms){try{localStorage.setItem(key(),String(ms));}catch(e){}}
  /* 사람에게 그려지는 문서인가 — 폭 0 칸, 가려 둔 칸(단계 껍데기는 그 문서의 visibilityState 를 덮는다)은 아니다 */
  function rendered(){
    if(document.visibilityState==='hidden'||!(window.innerWidth>0&&window.innerHeight>0)||!document.documentElement.getClientRects().length)return false;
    try{var f=window.frameElement;if(f&&f.ownerDocument.defaultView.getComputedStyle(f).visibility==='hidden')return false;}catch(e){}
    return true;
  }
  /* ＋ 가 눈에 보이는가 — 판이 펴졌거나, 내려 읽는 중이거나, 대화·글 칸이 감췄으면 아니다 */
  function shows(){return !(tog&&tog.checked)&&!document.body.classList.contains('navhide')&&main.getClientRects().length>0&&rendered();}
  function cls(el,n,on){if(el)el.classList.toggle(n,!!on);}
  function still(){clearTimeout(timer);noting=false;fab.classList.remove('fl-breathe');}
  /* 빚진 숨은 화면을 옮겨도 남는다 — 대화처럼 ＋ 가 늘 숨은 화면에서 넘으면 다음 화면의 ＋ 가 쉰다 */
  function owe(on){try{if(on===undefined)return !!localStorage.getItem(OWE);if(on)localStorage.setItem(OWE,'1');else localStorage.removeItem(OWE);}catch(e){}return false;}
  /* 넘는 순간 — 고리가 서면 숨, 아니면 낱말. 낱말은 움직임이 아니라 움직임 줄이기에서도 선다 */
  function breathe(){
    if(!pending||!hot||!shows()||noting||fab.classList.contains('fl-breathe'))return;
    pending=false;owe(false);
    if(fab.getAttribute('data-breath')==='0')return;
    var k=K();
    if(!sat().ring){
      noting=true;label();
      timer=setTimeout(function(){still();label();},k.breaths*k.breath);
      return;
    }
    if(RM.matches)return;
    fab.style.setProperty('--fab-breath',k.breath+'ms');
    fab.style.setProperty('--fab-breaths',k.breaths);
    fab.classList.add('fl-breathe');
    timer=setTimeout(still,k.breaths*k.breath+100);        /* 도중에 감춰지면 animationend 가 안 온다 */
  }
  function name(said){
    var n=said?'빠른 액션 — '+said:'빠른 액션';
    [main,tog].forEach(function(el){if(el&&el.getAttribute('aria-label')!==n)el.setAttribute('aria-label',n);});
    if(main.hasAttribute('title')&&main.title!==n)main.title=n;
  }
  /* 단추 위 낱말과 읽는 이름 — 띠가 서는 값의 이름은 낱말만 말한다(부하의 수는 띠의 이름이 말한다) */
  function label(){
    if(!shown)return;
    var load=shown.load,ph=shown.ph,s=sat(),w=noting?{t:NOTE,lv:load.lv}:word(load,ph);
    wordEl.hidden=!w;
    wordEl.textContent=w?w.t:'';
    wordEl.className='fabword'+(w&&w.lv!=='warn'?' fl-'+w.lv:'');
    name(s.top||s.bot?tag(w):say(load,ph));
  }
  function clear(){
    hot=pending=false;shown=null;still();
    ['fl-on','fl-ring','fl-over','fl-stop','fl-none'].forEach(function(n){cls(fab,n,false);});
    wordEl.hidden=true;
    name('');
  }
  function paint(){
    var C=window.wdMenuCnt,info;
    if(!C||!C.load)return;
    info=C.load();
    draw(info);
    /* 띠(web/loadstrip.js)에 넘긴다 — 이 문서가 ＋ 를 안 그려도(폰이 아님, `off`) 넘기고, `wd.fab.over` 를 적은 뒤다 */
    if(window.wdLoadStrip&&window.wdLoadStrip.take)
      window.wdLoadStrip.take(info,{load:fab.getAttribute('data-load'),breath:fab.getAttribute('data-breath'),pcs:fab.getAttribute('data-pcs'),
        at:window.performance&&performance.timeOrigin||0});
  }
  function draw(info){
    var mode=fab.getAttribute('data-load');
    fill();
    var now=Date.now(),ph=mode==='off'||!MQ.matches?'none':phase(info,now);
    if(ph==='none'){clear();return;}
    var load=info.v,k=K(),live=ph==='val',r=null,ringed=sat().ring;
    hot=false;
    if(live){
      var before=read(),o=over(before,load.lv?info.t:now,load.lv,k);      /* 넘어 있던 때는 값을 받은 때다 */
      hot=!!load.lv;
      r=ring(load,o.on);
      if(hot&&rendered()){
        write(Math.max(o.mem,before||0));
        if(fab.getAttribute('data-breath')!=='0'&&(o.breathe||owe())){if(!pending)owe(true);pending=true;}
      }
      if(!hot&&(pending||owe())){pending=false;owe(false);}
      if(ringed?!r.on:!hot)still();        /* 낱말은 내려오면 바로 걷는다 — 붙드는 30초는 고리의 것이다 */
    }else still();
    var on=!!r&&r.on,stop=!!r&&r.stop;
    cls(fab,'fl-on',true);cls(fab,'fl-ring',ringed);cls(fab,'fl-over',on);cls(fab,'fl-stop',stop);cls(fab,'fl-none',!live);
    fab.style.setProperty('--fab-t',(on?r.t:0).toFixed(1)+'px');
    fab.style.setProperty('--fab-len',k.loadLen+'ms');
    arc.style.strokeDashoffset=live?String(100-r.len):'100';
    shown={load:load,ph:ph};
    label();
    breathe();
  }

  /* ── 판의 부하 줄 ── 짓는 것은 펼 때 한 번이고 그 뒤에는 글과 class 만 바꾼다 */
  var TRIES=5,EVERY=2000,LATE=5000;               /* 묻는 번수, 다시 묻는 사이, 답 하나를 기다리는 시한(ms) */
  var UWAIT='많이 쓰는 것을 재는 중',ULOST='누가 쓰는지 못 읽었다. 위 줄을 누르면 성능이다',UNSENT='이 관제소는 부하를 알려 주지 않는다';
  var seat=fab.querySelector('.fabload'),P=null;  /* P 는 지금 펴진 판 — 정한 줄과 그 요소, 묻는 시계 */
  function el(tag,cl,kids){
    var e=document.createElement(tag);if(cl)e.className=cl;
    (kids||[]).forEach(function(k){e.appendChild(k);});
    return e;
  }
  function ic(n){var e=el('span','msr');e.setAttribute('aria-hidden','true');e.textContent=n;return e;}
  function put(e,t){if(e.textContent!==t)e.textContent=t;}
  function kind(e,name,lv){var c=name+(lv?' '+lv:'');if(e.className!==c)e.className=c;}
  function stop(){
    if(!P)return;
    var p=P;P=null;clearTimeout(p.timer);clearTimeout(p.late);
    if(p.ctl)try{p.ctl.abort();}catch(e){}
  }
  /* 띠에서의 자리 글 — own 관제소 PC, far 는 {PC 이름: 글}. 띠가 없거나 한 대면 비어 있다 */
  function spots(load,ph){
    var form=fab.getAttribute('data-pcs'),t=places(load,ph,fab.getAttribute('data-load'),form),far=Object.create(null);
    if(t.length)boxes(load,ph,form).forEach(function(b,i){if(i)far[b.n]=t[i];});
    return {own:t[0]||'',far:far};
  }
  function farRow(r,at){
    var h={key:r.key,name:el('b'),fill:el('i'),mark:el('u'),n:el('span'),c:el('span','fabld-c'),w:el('span','fabld-w'),sub:el('span'),at:at?el('span','fabld-at'):null};
    h.bar=el('span','fabld-bar',[h.fill,h.mark]);h.v=el('span','fabld-v',[ic('priority_high'),h.n]);h.two=el('span','fabld-2',[h.sub]);
    h.row=el('a','fabact fabload-row',[el('span','fabld-t',[el('span','fabld-1',[h.name,h.bar,h.v,h.c,h.w])].concat(h.at||[],h.two)),ic('chevron_right')]);
    h.row.href=base()+'/infra?pc='+encodeURIComponent(r.key);
    seat.appendChild(h.row);
    return h;
  }
  function build(){
    stop();
    if(!seat)return;
    var C=window.wdMenuCnt,info=C&&C.load?C.load():null,ph=info&&MQ.matches?phase(info,Date.now()):'none',load=info&&info.v;
    seat.textContent='';seat.hidden=ph==='none';
    if(ph==='none')return;
    var p=P={timer:0,late:0,ctl:null,tries:0,o:[],early:!load};
    /* 탈 난 값의 줄 — 어느 값이 서는지는 여기서 정한다 */
    if(ph==='val'||ph==='fail')p.o=load.o.map(function(o){var t=el('span');return {key:o[0],name:o[1],t:t,el:el('span','fabld-o',[ic('priority_high'),t])};});
    p.name=el('b');p.fill=el('i');p.mark=el('u');p.bar=el('span','fabld-bar',[p.fill,p.mark]);
    p.n=el('span');p.v=el('span','fabld-v',[ic('priority_high'),p.n]);p.c=el('span','fabld-c');p.w=el('span','fabld-w');
    p.sub=el('span');p.tr=el('span','fabld-tr');
    var at=spots(load,ph);
    p.at=at.own?el('span','fabld-at'):null;p.two=el('span','fabld-2',[p.sub,p.tr]);
    p.row=el('a','fabact fabload-row',[
      el('span','fabld-t',p.o.map(function(o){return o.el;}).concat(el('span','fabld-1',[p.name,p.bar,p.v,p.c,p.w]),p.at||[],p.two)),
      ic('chevron_right')]);
    p.row.href=base()+'/infra#cpu';
    seat.appendChild(p.row);
    p.pcs=pcs(load,ph).map(function(r){return farRow(r,at.far[r.key]);});
    fill();
    if(ph!=='val'||!load.lv||fab.getAttribute('data-users')==='0')return;
    p.head=el('span');p.list=el('div','fabld-list');
    var title=el('span');title.textContent='많이 쓰는 것';
    var g=el('div','fabload-users',[el('div','fabld-uh',[title,p.head]),p.list]);
    g.setAttribute('role','group');g.setAttribute('aria-label','많이 쓰는 것');
    seat.appendChild(g);
    note(UWAIT,'fabld-wait',ic('sync'));
    ask();
  }
  /* 지금 값으로 글과 막대를 고친다. 편 뒤에 풀린 값의 줄은 자리를 지키되 지금 사정을 말한다 */
  function fill(){
    if(!P)return;
    var p=P,info=window.wdMenuCnt.load(),load=info.v,ph=phase(info,Date.now()),r=row(load,ph,ph==='none'?UNSENT:''),known=ph==='val'||ph==='fail';
    var far=pcs(load,ph),at=spots(load,ph);
    /* 첫 답 앞에 편 판 — 다른 PC 의 줄을 짓는 이때 자리 글이 서는지도 정한다. 관제소 PC 의 줄도 이때 함께 받는다(아래 줄이 어차피 밀린다) */
    if(p.early&&load){
      p.early=false;p.pcs=far.map(function(h){return farRow(h,at.far[h.key]);});
      if(at.own&&p.pcs.length&&!p.at){p.at=el('span','fabld-at');p.two.parentNode.insertBefore(p.at,p.two);}
    }
    p.o.forEach(function(h){
      var now=known?load.o.filter(function(o){return o[0]===h.key;})[0]:null;
      put(h.t,now?other(now):h.name+(known?' 지금은 주의가 아니다':ph==='wait'?' 재는 중':' 못 읽음'));
      kind(h.el,'fabld-o',now?now[3]:'');
    });
    put(p.name,r.name);
    kind(p.bar,'fabld-bar',r.bar===null?'none':r.lv);
    p.fill.style.width=(r.bar||0)+'%';p.mark.style.left=(r.mark||0)+'%';
    put(p.n,r.n);kind(p.v,'fabld-v',r.bar===null?'none':r.lv);
    put(p.c,r.cores===null?'':'/ '+r.cores+'코어');
    put(p.w,r.lv?degree(r.lv):'');kind(p.w,'fabld-w',r.lv);
    put(p.sub,r.sub);put(p.tr,r.trend?' · '+r.trend:'');
    var own=p.at?at.own:'';
    if(p.at)put(p.at,own);
    var a=r.name+say(load,ph==='none'?'lost':ph).slice(2)+'. '+(own?own+'. ':'')+(r.trend||r.sub)+'. 누르면 현황 성능';      /* say 의 머리 「부하」는 r.name 이 말한다 */
    if(p.row.getAttribute('aria-label')!==a)p.row.setAttribute('aria-label',a);
    p.pcs.forEach(function(h){
      var r=far.filter(function(x){return x.key===h.key;})[0]||{name:h.key+' 부하',n:'모름',c:'',w:'',lv:'',bar:null,mark:null,sub:'이제 목록에 없다',slv:''},say;
      var spot=h.at&&at.far[h.key]||'';
      if(h.at)put(h.at,spot);
      put(h.name,r.name);put(h.n,r.n);put(h.c,r.c);put(h.w,r.w);put(h.sub,r.sub);
      kind(h.bar,'fabld-bar',r.out?'gone':r.bar===null?'none':r.lv);kind(h.v,'fabld-v',r.bar===null?'none':r.lv);kind(h.w,'fabld-w',r.lv);kind(h.two,'fabld-2',r.slv);
      h.fill.style.width=(r.bar||0)+'%';h.mark.style.left=(r.mark||0)+'%';
      say=[r.name+' '+r.n+(r.c?' '+r.c:''),r.w,spot,r.sub].filter(Boolean).join(', ')+'. 누르면 현황 성능';
      if(h.row.getAttribute('aria-label')!==say)h.row.setAttribute('aria-label',say);
    });
  }
  function note(t,cl,icon){
    var s=el('span');s.textContent=t;
    var n=el('div','fabld-note'+(cl?' '+cl:''),icon?[icon,s]:[s]);
    n.setAttribute('role','status');
    P.list.textContent='';P.list.appendChild(n);
  }
  function drawUsers(u){
    if(!u){note(ULOST);return;}
    if(!u.rows){note(u.empty);return;}
    P.head.textContent=u.head;P.list.textContent='';
    u.rows.forEach(function(r){
      var n=el('span','fabld-n'),t=el('span','fabld-it'),c=el('span','fabld-ic'+(r.hot?' warn':''));
      n.textContent=r.n===null?'':'#'+r.n;t.textContent=r.t;c.textContent=r.cpu+'코어';
      var a=el('a','fabact fabload-iss',r.n===null?[t,c]:[n,t,c]);
      a.href=r.href;a.setAttribute('aria-label',(r.n===null?'':'#'+r.n+' ')+r.t+', '+r.cpu+'코어');
      P.list.appendChild(a);
    });
  }
  function ask(){
    var p=P,done=false;
    if(!p)return;
    if(!tog.checked){stop();return;}      /* 다른 스크립트가 체크박스만 끄면 closed() 가 안 온다 */
    p.tries++;
    p.ctl=window.AbortController?new AbortController():null;
    function end(j){
      if(done)return;
      done=true;clearTimeout(p.late);
      if(P!==p)return;
      if(j&&j.state==='ready'){drawUsers(users(j));return;}
      if(p.tries>=TRIES){drawUsers(null);return;}
      p.timer=setTimeout(ask,EVERY);
    }
    p.late=setTimeout(function(){end(null);if(p.ctl)try{p.ctl.abort();}catch(e){}},LATE);
    fetch(base()+'/issues/load?users=1',{credentials:'same-origin',cache:'no-store',headers:{Accept:'application/json'},signal:p.ctl?p.ctl.signal:undefined})
      .then(function(r){if(!r.ok)throw new Error(String(r.status));return r.json();}).then(end,function(){end(null);});
  }
  API.paint=paint;
  API.opened=function(){
    if(noting||fab.classList.contains('fl-breathe')){still();label();pending=true;owe(true);}      /* 닫으면 처음부터 */
    build();
  };
  API.closed=function(){stop();breathe();};
  /* 처음 안내의 고리·띠 줄 — 안 그리면(설정 끔, 옛 서버) 빈 글이다. 띠가 서는 값은 띠 안내를 아직 안 본 기기에(PC 여럿이 서면 그 안내를 따로
     센다), `fab` 은 `first`(옮긴 말을 아직 안 본 기기)에만 선다 */
  API.hint=function(first){
    var C=window.wdMenuCnt,info=C&&C.load?C.load():null,mode=fab.getAttribute('data-load'),s=seats(mode),ph=info?phase(info,Date.now()):'none';
    toldPcs=false;
    if(mode==='off'||ph==='none')return '';
    if(s.top||s.bot){
      var form=fab.getAttribute('data-pcs');
      toldPcs=boxes(info.v,ph,form).length>1;
      try{return localStorage.getItem(toldPcs?SEEN_PCS:SEEN)?'':guide(mode,info.v,form,ph);}catch(e){return '';}
    }
    if(!first)return '';
    return '＋ 둘레가 '+(info.v&&info.v.box?info.v.box+' ':'')+'부하다. 다 차면 코어 수만큼 일하는 중이다.';
  };
  API.learned=function(){
    var s=sat();
    if(s.top||s.bot)try{localStorage.setItem(SEEN,'1');if(toldPcs)localStorage.setItem(SEEN_PCS,'1');}catch(e){}
  };
  if(halo)halo.addEventListener('animationend',still);
  if(window.MutationObserver)new MutationObserver(function(){breathe();}).observe(document.body,{attributes:true,attributeFilter:['class']});
  if(MQ.addEventListener)MQ.addEventListener('change',paint);
  /* 첫 그림에는 전환을 걸지 않는다 — menucnt.js 가 이 파일보다 먼저 저장해 둔 답을 들고 있다 */
  cls(fab,'fl-still',true);
  paint();
  requestAnimationFrame(function(){requestAnimationFrame(function(){cls(fab,'fl-still',false);});});
})();
