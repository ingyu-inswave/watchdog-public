/* 메뉴 숫자(이슈 #20115) — 이슈·결정·머지 큐 칸에 「내가 볼 건수」를 묻고 그린다. 정본은
   specs/2026-12-08-menu-badge-20115-mockups/decisions.md 3.2·3.3 이다. `ui._drawer_wrap` 이 드로어 바로 뒤에 싣는 자산이라 드로어를 그리는
   화면이면 어디나 따라온다. HTML 에는 숫자가 없고, 화면 머리에 그려진 수도 읽지 않는다 — 늘 서버(`GET /menu-counts`)가 센 값이다.
     1. 실릴 때 `localStorage` 의 마지막 답(60초 안)을 첫 그림 전에 그리고 바로 묻는다. 이때 하단 탭은 아직 문서에 없어, 들어오는 때 그린다.
     2. 묻는 때 — 실릴 때, 뒤로가기로 되살아날 때, 보이거나 포커스를 받을 때, 이 창에서 답이 저장된 때(`ask(true)` — fresh.js 의 pendDone 과
        sessionchat.js 의 질문 카드), 보이는 동안 5초마다(포커스가 없으면 30초). 가려진 창은 묻지 않는다. 물을 때마다 `window` 에
        `wd:ask` 사건을 낸다 — 조수 단추(web/secretary.js)가 같은 때 묻는다.
     3. 답에 없는 칸은 지금 그린 것을 두고, `null` 은 「?」, 0 은 아무것도 없다. 묻기가 60초 이어 실패하면 모두 「?」다.
     3-1. 답의 `b`({경로: 문제 수})는 센 건수 가운데 고장이 든 칸의 표지다(이슈 #20145 판 3, 8.2 끝 줄). 수 앞에 빨간 경고가 서고 읽는 글에
        「 · 문제 n」이 붙는다. 수는 그대로다. 0 이거나 `b` 가 없으면(옛 저장값) 지금 꼴 그대로, 못 센 칸(「?」)에는 안 단다.
     3-2. 답의 `s`(이 기기가 기억한 보는 저장소의 범위 키, 이슈 #20179 판 4)가 있으면 칸의 수는 `by[경로][s]`(없으면 0), 문제 수는
        `bby[경로][s]` 다. 숫자는 주소의 잠시 보기(`?repo=`)를 따르지 않는다(판단 47). 「다른 저장소 n」은 `pure.other` 다.
     3-3. 보는 저장소를 고른 동안(작업 7, 판단 9·78·80·83) — 접힌 레일 고르개의 작은 배지와 빨간 테(`.dscope`), 펼친 레일 고르개의 빨간 배지(`.dscr` — 다른 범위에
        문제·줄 정지가 있을 때만, 이슈 #20485 4-2: 레일의 「다른 저장소 n」 줄은 걷었다), 폰 「다른」 칩(`.topother`), 메뉴 시트의
        「보는 저장소」 줄 끝 「· 다른 n」(`[data-scope-otxt]`)을 같은 값으로 그린다. 고르개의 툴팁과 aria-label 이 수와 「<이름> 문제 n」·「<이름> 줄 정지」를 말한다.
        이름은 답의 `nm`(범위 키 → 이름)이다. 모두 누르면 고르개다.
     3-4. 서브탭 「기술지원」(`/field`, 이슈 #20243 판단 5)도 같은 칸 하나다 — 레일·시트·서브탭 줄의 그 칩에 선다. 작업 수와 겹치지 않아 대신
        말하는 합에 그대로 더한다.
     3-5. 대화(`/talk`, 이슈 #20544 판단 14)의 `fresh`({경로: [안 본 새 답이 선 범위 키…]})는 수가 아니라 아이콘 몫이다 — 그 칸의 아이콘이 채워지고(`msr--fill`)
        읽는 글에 「새 답」이 붙는다. 기억한 범위가 있으면 그 범위의 새 답만 센다. 대화 화면에 있는 동안은 칠하지 않는다(목록이 그 말을 한다).
     3-6. 폰 하단 끝 단추(이슈 #20544·#20564)에 둔 것 하나의 수는 단추가 말하고 「메뉴」 칸은 나머지 둘을 더한다 — 대화나 지원을 두면 그 수를 빼고 조수의
        볼 것을 더하며, 시트의 조수 줄에 그 수가 선다.
     3-7. 답의 `load`(타워 부하, 이슈 #20679 설계 5.1·6.1)는 숫자가 아니라 ＋ 단추 몫이다 — 그대로 옮기고 새 답의 것만 쓴다(없으면 없음).
        `wdMenuCnt.load()` 가 {v, t 받은 때, lost} 를 내고, 그리는 것은 web/fabload.js 다(`paint()` 끝에서 부른다).
     3-8. 할 일(`/todos`, 이슈 #20787)의 수는 앞에 선 것(내가 할 일 + 접히지 않은 리포트 할 일)이고 제 칸에만 선다 — 급하지 않아 4 의 합에 안 들고,
        그 화면이 보는 저장소를 따르지 않으므로 범위를 골라도 전체 수다.
     4. 안 보이는 칸은 「메뉴」와 닫힌 「도구 모두」가, 「메뉴」 칸이 없는 기본 메뉴는 「업무」 탭이 대신 말한다(결정 8, 이슈 #20141). 펼친 「도구 모두」의 숫자는 team.css 가 감춘다.
   숨은 글까지 `.mcnt` 안에 두어 keys.js `keyName` 과 sheet.js `labelOf` 의 이름에 개수가 섞이지 않는다. 움직임도 `aria-live` 도 없다(결정 17).
   DOM 없는 판정은 `pure` 에 모았다(tests/test_menucnt_js.py 가 node 로 잰다). */
(function(){
  if(window.wdMenuCnt)return;
  var ISSUES=/*app*/'/issues',FIELD=/*app*/'/field',DECS=/*app*/'/decisions',TALK=/*app*/'/talk',SECP=/*app*/'/secretary',TODOS=/*app*/'/todos',WORD={},OWN={};
  OWN[TODOS]=1;
  WORD[ISSUES]='내 차례';WORD[DECS]='답할 결정';WORD[/*app*/'/merge']='손댈 것';
  WORD[TODOS]='앞에 선 할 일';   /* 할 일(이슈 #20787) — 급한 것이 아니라 제 칸만 말한다. 「메뉴」·닫힌 「도구 모두」의 합에는 안 든다(`OWN`) */
  WORD[TALK]='나를 기다림';   /* 대화(이슈 #20544 판단 14) — 「나를 기다림」 묶음의 행 수. 안 본 새 답은 수에 안 들고 답의 `fresh` 가 아이콘을 채운다 */
  WORD[FIELD]='손댈 창';      /* 서브탭 「기술지원」(이슈 #20243 판단 5) — 답이 왔거나 탈 난 기술지원 창. 이슈 칸 셈이 함께 낸다 */
  var ASK_MS=5000,AWAY_MS=30000,STALE_MS=60000,LIMIT_MS=10000;
  var UNK='개수를 못 셌다';

  /* ── 순수 판정. 든 값 held = {at 서버 시각, n {경로: 수|null}, t 받은 때(이 기기 시각)[, b, by, bby, s, halt]} ──
     판 4 작업 3(이슈 #20179)의 칸 — by {경로: {범위 키: 수}|null}, bby {경로: {범위 키: 문제 수}}, s 기기가 기억한 범위 키(전체면 없다 —
     「안 정함」은 빈 글이라 typeof 로 가른다), halt 지금 선 머지 줄 키. 배지는 s 가 있으면 by[경로][s] 다 */
  function within(now,t){return typeof t==='number'&&now-t>=0&&now-t<STALE_MS;}
  /* {범위 키: min 이상의 정수} 만 남긴 사본 — 객체가 아니면 null, min 이 1 이상인데 하나도 없으면 null */
  function cnt(m,min){
    var o={},k,has=false;
    if(!m||typeof m!=='object'||Array.isArray(m))return null;
    for(k in m)if(Object.prototype.hasOwnProperty.call(m,k)&&typeof m[k]==='number'&&m[k]>=min&&m[k]%1===0){o[k]=m[k];has=true;}
    return has||!min?o:null;
  }
  function obj(m){return !!m&&typeof m==='object'&&!Array.isArray(m);}
  /* 답 글 → {at, n[, b, by, bby, s, halt]} 또는 null(실패). 로그인 화면 같은 HTML 도 여기서 실패가 된다. 모양이 틀린 칸은 빠진 칸으로 친다.
     `b` 는 1 이상의 정수만 받고, 하나도 없으면 키째 뺀다(옛 저장값과 같은 꼴). 판 4 칸도 없거나 틀리면 키째 빠진다 — `s` 가 null(전체)이면 없다 */
  function fr(a){var o={};o[TALK]=a.filter(function(x){return typeof x==='string';});return o;}
  function parse(text){
    var j=null,n={},b={},by={},bby={},k,has=false,hasBy=false,hasBby=false,o,m;
    try{j=JSON.parse(text);}catch(e){return null;}
    if(!j||typeof j.at!=='number'||!j.n||typeof j.n!=='object')return null;
    for(k in WORD)if(j.n[k]===null||(typeof j.n[k]==='number'&&j.n[k]>=0))n[k]=j.n[k];
    if(j.b&&typeof j.b==='object')for(k in WORD)if(typeof j.b[k]==='number'&&j.b[k]>=1&&j.b[k]%1===0){b[k]=j.b[k];has=true;}
    if(obj(j.by))for(k in WORD){
      if(j.by[k]===null){by[k]=null;hasBy=true;}
      else if((m=cnt(j.by[k],0))){by[k]=m;hasBy=true;}
    }
    if(obj(j.bby))for(k in WORD)if((m=cnt(j.bby[k],1))){bby[k]=m;hasBby=true;}
    o={at:j.at,n:n};
    if(has)o.b=b;
    if(hasBy)o.by=by;
    if(hasBby)o.bby=bby;
    if(typeof j.s==='string')o.s=j.s;
    if(obj(j.load))o.load=j.load;
    if(Array.isArray(j.halt))o.halt=j.halt.filter(function(x){return typeof x==='string';});
    if(obj(j.fresh)&&Array.isArray(j.fresh[TALK]))o.fresh=fr(j.fresh[TALK]);
    if(obj(j.nm)){m={};for(k in j.nm)if(Object.prototype.hasOwnProperty.call(j.nm,k)&&typeof j.nm[k]==='string')m[k]=j.nm[k];o.nm=m;}
    return o;
  }
  /* 저장해 둔 답 — 60초 안의 것만 */
  function saved(raw,now){
    var h=parse(raw),j;
    if(!h)return null;
    j=JSON.parse(raw);
    if(!within(now,j.t))return null;
    h.t=j.t;
    return h;
  }
  /* 엇갈린 두 답은 서버 시각이 늦은 쪽이 이긴다. 든 값을 받은 지 60초가 넘었으면 새 답이 이긴다(서버 시계가 뒤로 간 때 붙들리지 않게).
     새 답에 없는 칸은 든 값을 둔다. 문제 수와 범위별 수는 그 칸의 수를 따라 간다 — 새 답이 수를 주면 그 답의 `b`·`by`·`bby` 가(없으면
     없음), 안 주면 든 것이. `halt` 는 새 답에 있으면 새 답, 없으면(머지 칸을 못 셌다) 든 것이다. `s` 는 늘 새 답의 것이다 — 서버가 답마다
     싣고 전체면 null(parse 가 뺀다)이라, 든 값을 두면 전체로 바꾼 창이 옛 범위를 그린다 */
  function merge(held,got,now){
    var n={},b={},by={},bby={},k,has=false,hasBy=false,hasBby=false,o,src;
    if(held&&held.at>got.at&&within(now,held.t))return held;
    for(k in WORD){
      src=got.n[k]!==undefined?got:held&&held.n[k]!==undefined?held:null;
      if(!src)continue;
      n[k]=src.n[k];
      if(src.b&&src.b[k]){b[k]=src.b[k];has=true;}
      if(src.by&&src.by[k]!==undefined){by[k]=src.by[k];hasBy=true;}
      if(src.bby&&src.bby[k]){bby[k]=src.bby[k];hasBby=true;}
    }
    o={at:got.at,n:n,t:now};
    if(has)o.b=b;
    if(hasBy)o.by=by;
    if(hasBby)o.bby=bby;
    if(typeof got.s==='string')o.s=got.s;
    if(got.load)o.load=got.load;      /* 부하는 늘 새 답의 것 — 든 값을 두면 묵은 부하가 선다 */
    if(got.fresh)o.fresh=got.fresh;else if(got.n[TALK]===undefined&&held&&held.fresh)o.fresh=held.fresh;   /* 대화 칸을 못 셌으면 든 것 */
    if(got.halt)o.halt=got.halt;else if(held&&held.halt)o.halt=held.halt;
    if(got.nm||held&&held.nm)o.nm=got.nm||held.nm;
    return o;
  }
  /* 든 값에서 그 칸의 수 — 기억한 범위가 있으면 그 범위 몫(없으면 0), 없으면 전체. 못 셈(null)·모름(undefined)은 그대로 */
  function pick(held,path){
    var v=held.n[path],m;
    if(typeof v!=='number'||typeof held.s!=='string'||OWN[path])return v;     /* 할 일 화면은 보는 저장소를 따르지 않는다 */
    m=held.by&&held.by[path];
    return obj(m)?(m[held.s]||0):undefined;     /* 범위 몫을 모른다 — 전체 수를 범위 몫으로 그리지 않고 그린 것을 둔다 */
  }
  /* 칸에 그릴 값 — 수, null(「?」), undefined(아직 모른다: 그린 것을 둔다). lost 는 묻기가 이어 실패한 길이(첫 실패에서 마지막 실패까지 ms,
     실패 중이 아니면 null). 지금 시각으로 재지 않는다 — 가려졌다 돌아온 창이 묻기도 전에 「?」를 그린다 */
  function shown(held,lost,path){
    var v=held?pick(held,path):undefined;
    if(lost!=null&&(v===undefined||lost>=STALE_MS))return null;
    return v;
  }
  /* 안 보이는 칸들을 대신 말하는 값(결정 8) — 세 칸은 같은 일을 겹쳐 세지 않아(이슈 #20141) 그대로 더한다. 못 센 칸이 있으면 「?」, 아직
     모르는 칸이 있으면 모자란 합을 그리지 않는다 */
  function speak(paths,val){
    var sum=0,i,v,wait=false;
    for(i=0;i<paths.length;i++){
      v=val(paths[i]);
      if(v===null)return null;
      if(v===undefined)wait=true;else sum+=v;
    }
    return wait?undefined:sum;
  }
  /* 칸 글 — {t 보이는 글, say 읽는 글, cls[, bad]}, 0 이면 null. bad 는 센 것 가운데 문제 수(1 이상)이고 못 센 칸(「?」)에는 안 단다 */
  function label(v,word,bad){
    if(v===0)return null;
    if(v===null)return {t:'?',say:UNK,cls:'mcnt unk'};
    var t=v>99?'99+':String(v),o;
    o={t:t,say:(word?word+' ':'')+v+'건',cls:'mcnt'+(t.length>1?' w'+t.length:'')};
    if(bad>0){o.say+=' · 문제 '+bad;o.cls+=' bad';o.bad=bad;}
    return o;
  }
  /* 여러 칸을 대신 말하는 자리의 문제 수 — 든 칸 가운데 문제가 하나라도 있으면 그 합(8.2 끝 줄), 없으면 0 */
  function speakBad(paths,badOf){
    var sum=0,i;
    for(i=0;i<paths.length;i++)sum+=badOf(paths[i])||0;
    return sum;
  }
  /* 그 칸의 문제 수 — 기억한 범위가 있으면 `bby[경로][s]`, 없으면 `b[경로]`. 없으면 0 */
  function badOf(held,path){
    var m;
    if(!held)return 0;
    if(typeof held.s==='string'){m=held.bby&&held.bby[path];return m&&m[held.s]>0?m[held.s]:0;}
    return held.b&&held.b[path]>0?held.b[path]:0;
  }
  /* 「다른 저장소 n」(판단 64) — 이슈·결정 두 칸의 `n - by[경로][s]` 합(이슈 칸은 이미 결정 묶 행을 뺀 수다). 전체면 0, 못 센 칸이 있으면
     null, 아직 모르는 칸이 있으면 undefined */
  function other(held){
    var sum=0,ps=[ISSUES,DECS],i,v,m;
    if(!held)return undefined;
    if(typeof held.s!=='string')return 0;
    for(i=0;i<ps.length;i++){
      v=held.n[ps[i]];
      if(v===null)return null;
      if(v===undefined)return undefined;
      m=held.by&&held.by[ps[i]];
      if(!obj(m))return undefined;
      sum+=v-(m[held.s]||0);
    }
    return sum;
  }
  /* 다른 범위의 급한 것(판단 80) — 이슈 칸의 문제(`bby`)와 선 머지 줄(`halt`) 가운데 기억한 범위 밖의 것, 글 목록. 이름은 `nm`, 차례는
     `nm` 의 차례(서버가 등록 차례로 싣는다) — 문제 먼저, 줄 정지 뒤(표시줄 첫 칸 `statusbar._scope_val` 과 같다). 전체면 빈 목록 */
  function reds(held){
    var out=[],nm=held&&held.nm||{},order=Object.keys(nm),k,m,i;
    if(!held||typeof held.s!=='string')return out;
    m=held.bby&&held.bby[ISSUES]||{};
    var ks=Object.keys(m).filter(function(x){return x!==held.s;});
    ks.sort(function(a,b){var x=order.indexOf(a),y=order.indexOf(b);return (x<0?1e9:x)-(y<0?1e9:y);});
    for(i=0;i<ks.length;i++)out.push((nm[ks[i]]||ks[i])+' 문제 '+m[ks[i]]);
    for(i=0;i<(held.halt||[]).length;i++){k=held.halt[i];if(k!==held.s)out.push((nm[k]||k)+' 줄 정지');}
    return out;
  }
  /* 「다른 저장소」 자리의 값 — {n 수|null(못 셈)|undefined(아직), red 글 목록}. 전체면 null(그리지 않는다). 묻기가 60초 넘게 실패하면 「?」 */
  function others(held,lost){
    if(!held||typeof held.s!=='string')return null;
    var n=other(held);
    if(lost!=null&&(n===undefined||lost>=STALE_MS))n=null;
    return {n:n,red:reds(held)};
  }
  /* 대화 칸의 안 본 새 답 — 기억한 범위가 있으면 그 범위에 선 것만(없으면 어느 범위든). 못 셌거나 답에 없으면 거짓 */
  function freshOf(held,path){
    var a=held&&held.fresh&&held.fresh[path];
    if(path!==TALK||!Array.isArray(a)||!a.length)return false;
    return typeof held.s==='string'?a.indexOf(held.s)>=0:true;
  }
  /* 다음 물음까지의 간격 — 가려졌으면 -1(묻지 않는다) */
  function gap(visible,focus){return !visible?-1:focus?ASK_MS:AWAY_MS;}
  /* 링크 주소 → 세는 칸의 경로, 아니면 ''. 경로 접두(WD_BASE)를 떼고 본다 */
  function pathOf(href,base){
    var p=String(href||'');
    if(base){if(p.indexOf(base+'/')!==0)return '';p=p.slice(base.length);}
    p=p.split(/[?#]/)[0];
    return WORD.hasOwnProperty(p)?p:'';
  }

  /* ── 든 값 ── */
  var held=null,since=null,lost=null;      /* since 첫 실패 때 */
  function base(){return window.WD_BASE||'';}
  function key(){return 'wd.menucnt'+base();}      /* 사외 길은 한 출처에 콘솔이 여럿일 수 있다 */
  function load(){var raw=null;try{raw=localStorage.getItem(key());}catch(e){}return raw?saved(raw,Date.now()):null;}
  function newer(){var s=load();if(s&&(!held||s.at>held.at))held=s;}      /* 다른 창이 받은 더 늦은 답 */
  function val(p){return shown(held,lost,p);}
  /* 칸의 문제 수 — 못 센 칸(「?」)과 0 에는 안 센다. 옛 저장값에는 b 가 없다. 기억한 범위가 있으면 그 범위 몫이다 */
  function bad(p){var v=val(p);return typeof v==='number'&&v>0?badOf(held,p):0;}

  /* ── 그리기 ── */
  /* 폰 하단 끝 단추에 둔 것(web/phoneslot.js)이 세는 칸 — 대화 `/talk`, 지원 `/field`, 조수면 ''. 자리에 선 것의 수는 단추가 말하고, 없는 둘이 부르는
     것은 「메뉴」 칸이 더해 말한다(이슈 #20564 판단 15). 조수의 볼 것은 이 답에 없어 조수 상태에서 읽는다 */
  function slotPath(doc){var b=doc.querySelector('.secbtn[data-slot]');return b&&{chat:TALK,field:FIELD}[b.getAttribute('data-slot')]||'';}
  function secSee(doc){var b=slotPath(doc)&&window.wdSec&&window.wdSec.state();return b&&b.see>0?b.see:0;}
  function has(el,c){return !!(el.classList&&el.classList.contains(c));}
  function each(list,f){Array.prototype.forEach.call(list||[],f);}
  function put(el,v,word,nbad){
    var old=null,m=null,o;
    if(v===undefined)return;
    each(el.children,function(c){if(has(c,'mcnt'))old=c;});
    o=label(v,word,nbad);
    if(old&&o&&old.getAttribute('data-say')===o.say)return;
    if(o){
      m=document.createElement('span');m.className=o.cls;m.setAttribute('data-say',o.say);
      var a=document.createElement('span'),b=document.createElement('span');
      a.setAttribute('aria-hidden','true');a.textContent=o.t;
      b.className='srlive';b.textContent=' '+o.say;
      m.appendChild(a);m.appendChild(b);
      /* 문제 표지 — 열린 글자(msr)로 `warning` 채움. 뒤에 붙이고 보이는 자리는 CSS order 가 앞으로 옮긴다(`.mcnt` 의 첫째 자식이 수다) */
      if(o.bad){
        var w=document.createElement('i');
        w.className='msr msr--fill';w.setAttribute('aria-hidden','true');w.textContent='warning';
        m.appendChild(w);
      }
    }
    if(old)el.removeChild(old);
    if(m)el.appendChild(m);
  }
  function link(a){return pathOf(a.getAttribute('href'),base());}
  /* 대화 칸의 새 답 표지(판단 14) — 아이콘 채움과 읽는 글. 대화 화면 안(`#pc`)에서는 칠하지 않는다. 같은 값이면 건드리지 않는다.
     「대화 화면 안」은 이 문서에 `#pc` 가 있거나 그 칸 자체가 켜진 칸(`on` — 레일·하단 탭이 지금 화면으로 표시)일 때다. 탭 셸은 레일이 셸 문서에 있고
     /talk 는 칸 iframe 안이라 `#pc` 만으로는 못 가린다 */
  function mark(el,p){
    if(p!==TALK)return;
    var on=freshOf(held,p)&&!document.getElementById('pc')&&!has(el,'on'),ic=null,old=null;
    each(el.children,function(c){if(has(c,'msr')&&!ic)ic=c;if(has(c,'mnew'))old=c;});
    if(ic)ic.classList.toggle('msr--fill',on);
    if(on&&!old){
      var m=document.createElement('span');m.className='mnew srlive';m.textContent=' 새 답';el.appendChild(m);
    }else if(!on&&old)el.removeChild(old);
  }
  /* 칸 하나 꼴 셸(web/desk.js `wdDesk.solo`)은 드로어만 들고 하단 탭 줄과 서브탭 줄은 칸 문서에 있다(이슈 #20445 판 2) — 셸이 받은 답을 살아
     있는 칸마다 그린다. 칸 문서는 실리는 때 `paint` 를 불러 받는다(web/slot.js). 탭 줄 셸의 칸은 하단 탭이 없어 그대로 둔다 */
  function slots(){
    var out=[];
    if(window.wdDesk&&window.wdDesk.solo)each(document.querySelectorAll('#desk-app iframe'),function(f){
      var d=null;
      try{d=f.contentDocument;}catch(e){}
      if(d&&d.documentElement&&d.documentElement.hasAttribute('data-wd-solo'))out.push(d);
    });
    return out;
  }
  function paint(){
    draw(document);
    each(slots(),draw);
    paintScope();
    if(window.wdSlot)window.wdSlot.paint();
    if(window.wdFabLoad&&window.wdFabLoad.paint)window.wdFabLoad.paint();
  }
  function draw(doc){
    var nav=doc.querySelector('body > nav:not(.faces)'),dr=document.querySelector('aside.drawer');
    var tabs={},all=[],fold=[],menu=null,tools=null,p;
    each(nav&&nav.children,function(el){
      if(has(el,'nmenu')){menu=el;return;}
      var p=link(el);
      if(p)tabs[p]=el;
    });
    each(dr&&dr.children,function(el){
      if(has(el,'ritem'))el=el.querySelector('a.ditem')||el;    /* 지금 줄은 `div.ritem` 이 싼다(이슈 #20485 판단 29) — 수는 그 안 줄에 단다 */
      if(has(el,'dtools')){tools=el;return;}
      var p=has(el,'ditem')?link(el):'';
      if(!p)return;
      all.push(p);put(el,val(p),WORD[p],bad(p));mark(el,p);
      if(has(el,'tfold')&&!has(el,'on')&&!OWN[p])fold.push(p);      /* 켜진 화면 줄은 닫혀도 남는다(team.css) */
    });
    if(tools)put(tools,speak(fold,val),'',speakBad(fold,bad));
    var slot=slotPath(doc),see=secSee(doc);
    var rest=all.filter(function(p){return !tabs[p]&&p!==slot&&!OWN[p];});
    function plus(v){return typeof v==='number'?v+see:v;}
    if(menu)put(menu,plus(speak(rest,val)),'',speakBad(rest,bad));
    /* 기본 메뉴는 「메뉴」 칸이 없어 폰에서 결정·머지 큐 칸이 안 보인다 — 그 칸들이 든 묶음의 「업무」 탭이 함께 말한다 */
    for(p in tabs){
      if(p===ISSUES&&!menu&&rest.length)put(tabs[p],plus(speak([p].concat(rest),val)),'',speakBad([p].concat(rest),bad));
      else put(tabs[p],val(p),WORD[p],bad(p));
      mark(tabs[p],p);
    }
    /* 폰 시트의 화면 칸 — 「최근」 칩과 대화 줄에는 달지 않는다. 서브탭 줄(`.chips[data-subnav]`)은 「기술지원」 칩에만 단다(이슈 #20243
       판단 5) — 그 칸은 하단 탭이 없어 폰에서 수가 보이는 자리가 이 줄이다. 다른 칩의 수는 하단 탭·레일이 말한다 */
    each(doc.querySelectorAll('.sheet a.sgi, .sheet a.sli, .chips[data-subnav] a.chip'),function(el){
      var p=link(el);if(p&&(!has(el,'chip')||p===FIELD))put(el,val(p),WORD[p],bad(p));
      if(p&&!has(el,'chip'))mark(el,p);
      if(!p&&(el.getAttribute('href')||'')===base()+SECP)put(el,see,'볼 것',0);      /* 조수가 끝 단추가 아닌 동안 첫 단에 서는 조수 줄 */
    });
  }
  /* 보는 저장소 자리(3-3) — 값이 같으면 다시 그리지 않는다 */
  function esc(t){return String(t).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function msr(n){return '<span class="msr" aria-hidden="true">'+n+'</span>';}
  function num(n){return n===null?'<span class="mcnt unk" aria-hidden="true">?</span>':'<span class="mcnt" aria-hidden="true">'+(n>99?'99+':n)+'</span>';}
  /* 자리마다 그린 값을 `data-scope-said` 로 단다 — 같은 값이면 다시 그리지 않는다. 드로어 뒤에서 먼저 그릴 때는 머리(`.top`)와 시트가 아직 없어
     값이 같아도 뒤에 선 자리는 그 자리대로 그린다 */
  function fresh(el,key){if(!el||el.getAttribute('data-scope-said')===key)return false;el.setAttribute('data-scope-said',key);return true;}
  /* 고르개의 툴팁(우리 상자 `data-tip` 과 브라우저 `title`) — 처음 실린 글 뒤에 무엇이 있는지 잇는다. 끝 글쇠 「 (g r)」 앞에 넣는다(상자가 글쇠를 따로 읽는다).
     메뉴 칸에는 달지 않는다 — 그 칸은 이름에 개수가 섞이지 않게 `tip()` 이 접힌 레일 상자에만 잇는다 */
  function scopeTip(t,said){
    var base=t.getAttribute('data-tip-base');
    if(base===null&&t.hasAttribute('data-tip')){base=t.getAttribute('data-tip');t.setAttribute('data-tip-base',base);}
    if(base===null)return;
    var bm=/^([\s\S]*?)( \([^)]*\))?$/.exec(base),tx=bm[1]+(said?' — '+said:'')+(bm[2]||'');
    t.setAttribute('data-tip',tx);t.setAttribute('title',tx);
  }
  function paintScope(){
    var v=others(held,lost),key=JSON.stringify(v);
    var count=v&&(v.n===null||v.n>0),said=v?[count?(v.n===null?'다른 저장소 '+UNK:'다른 저장소에 손댈 것 '+v.n+'건'):''].concat(v.red).filter(Boolean).join(', '):'';
    var t=document.querySelector('.dscope'),b=t&&t.querySelector('.dscb'),r=t&&t.querySelector('.dscr');
    if(fresh(t,key)){
      var isred=!!(v&&v.red.length);
      t.classList.toggle('hot',isred);
      if(b){b.textContent=count?(v.n===null?'?':v.n>99?'99+':String(v.n)):'';b.hidden=!count;}
      if(r){r.textContent='!';r.hidden=!isred;}      /* 펼친 레일의 빨간 배지 — 접힌 꼴은 CSS 가 감춘다 */
      var nm=t.querySelector('[data-scope-name]');
      t.setAttribute('aria-label','보는 저장소: '+(nm?nm.textContent:'')+(said?' · '+said:'')+' — 바꾸기');
      scopeTip(t,said);
    }
    each([document].concat(slots()),function(d){      /* 칸 하나 꼴 셸의 칸 문서도 머리 칩을 든다(레일 없는 창 폭) */
      var c=d.querySelector('.topother'),hot=!!(v&&v.red.length);
      if(!fresh(c,key))return;
      c.classList.toggle('hot',hot);
      c.innerHTML=(hot?msr('report_problem'):'')+'<span class="lb">다른</span>'+(count?num(v.n):'');
      c.setAttribute('aria-label',(said||'다른 저장소')+' — 눌러서 저장소별로 본다');
      c.hidden=!(count||hot);
    });
    /* 메뉴 시트의 「보는 저장소」 줄(이슈 #20679)은 껍데기 칩이 걷힌 폰 단계 화면에서 「다른」 칩의 빨간 표지(문제·줄 정지)도 맡는다 — 줄에 `hot` 을 칠한다. ＋ 판에 저장소 칸이 남은 콘솔은 그 칸도 같다 */
    var red=!!(v&&v.red.length);
    Array.prototype.forEach.call(document.querySelectorAll('[data-scope-otxt]'),function(el){
      if(!fresh(el,key))return;
      el.textContent=count?(v.n===null?' · 다른 ?':' · 다른 '+v.n):' ';
      var row=el.closest?el.closest('.fabscope,.sheet [data-scope-open]'):null;
      if(row)row.classList.toggle('hot',red);
    });
  }
  /* 접힌 레일 툴팁에 잇는 글(tip.js) — 「 · 답할 결정 3건」. data-tip 으로 달면 keyName 이 이름으로 읽는다 */
  function tip(el){
    var p=document.documentElement.classList.contains('navfold')&&has(el,'ditem')?link(el):'';
    var v=p?val(p):undefined,o=v===undefined?null:label(v,WORD[p],bad(p));
    return o?' · '+o.say:'';
  }

  /* ── 묻기 — 한 번에 하나 ── */
  var cur=null,again=false,last=0,timer=0;
  function visible(){return document.visibilityState!=='hidden';}
  function focused(){try{return document.hasFocus?document.hasFocus():true;}catch(e){return true;}}
  function plan(){
    clearTimeout(timer);timer=0;
    var g=gap(visible(),focused());
    if(g>=0&&!cur)timer=setTimeout(function(){ask();},Math.max(0,last+g-Date.now()));
  }
  function take(got){
    if(!got){
      if(since==null)since=Date.now();
      lost=Date.now()-since;
      return;
    }
    since=lost=null;
    newer();
    held=merge(held,got,Date.now());
    try{localStorage.setItem(key(),JSON.stringify(held));}catch(e){}
  }
  /* after 가 true 면 이 창에서 답이 저장된 뒤다 — 묻는 중인 답은 저장 앞의 수일 수 있어 끝나고 한 번 더 묻는다 */
  function ask(after){
    if(!visible()||!window.fetch)return;
    if(cur){if(after===true)again=true;return;}
    clearTimeout(timer);timer=0;
    last=Date.now();
    var me=cur={ctl:window.AbortController?new AbortController():null,to:0};
    function done(got){
      if(cur!==me)return;
      clearTimeout(me.to);cur=null;
      take(got);
      paint();
      if(again){again=false;ask();}else plan();
    }
    me.to=setTimeout(function(){var c=me.ctl;done(null);if(c)c.abort();},LIMIT_MS);
    var o={cache:'no-store',credentials:'same-origin'};
    if(me.ctl)o.signal=me.ctl.signal;
    /* 같은 때 묻는 이웃(조수 단추 — web/secretary.js)에게 알린다 */
    try{if(window.dispatchEvent&&typeof Event==='function')window.dispatchEvent(new Event('wd:ask'));}catch(e){}
    fetch(base()+'/menu-counts',o).then(function(r){return r.ok?r.text():'';})
      .then(function(t){done(parse(t));},function(){done(null);});
  }
  /* 가려지거나 떠난다 — 묻던 것을 버린다. 끊긴 묻기도, 묻지 않고 가려져 있던 시간도 실패로 세지 않는다. 이미 「?」가 섰으면 첫 실패 때를
     둔다 — 지우면 돌아와 또 실패한 때 옛 수가 다시 선다 */
  function stop(){
    var c=cur&&cur.ctl;
    if(lost!=null&&lost<STALE_MS)since=null;
    if(cur)clearTimeout(cur.to);
    cur=null;again=false;clearTimeout(timer);timer=0;
    if(c)try{c.abort();}catch(e){}
  }
  function back(){newer();paint();ask();}
  /* 메뉴를 고쳐 저장한 뒤 드로어 줄(머리 `.dhead` 와 바닥 `.drfeet` 사이)을 서버가 새로 그린 `now` 의 것으로 간다 — 데스크톱 셸의 레일(web/desk.js
     `remenu`)과 폰 단계 셸이 살려 둔 칸(web/sheet.js `remenu`)이 함께 쓴다. 숫자와 켜진 줄은 부른 쪽이 다시 단다. 「도구 모두」 단추는 듣개가 달려
     있어 지금 것을 둔다. 내 메뉴를 처음 채웠거나 다 비워 접힌 꼴이 갈리면(`.dtools` 가 한쪽에만 있다) 문서의 꼴과 자산까지 달라 갈지 않고 false 다 */
  function rows(dr,now){
    var keep=dr.querySelector('.dtools'),at=now.querySelector('.dtools'),foot=dr.querySelector('.drfeet');
    if(!foot||!keep!==!at)return false;
    function mid(x){return Array.prototype.filter.call(x.children,function(n){return !has(n,'dhead')&&!has(n,'drfeet');});}
    var a=document.activeElement,h=a&&dr.contains(a)&&!foot.contains(a)?a.getAttribute('href'):null,top=dr.scrollTop;
    mid(dr).forEach(function(n){if(n!==keep)dr.removeChild(n);});
    mid(now).forEach(function(n){dr.insertBefore(n===at?keep:document.importNode(n,true),foot);});
    dr.scrollTop=top;
    if(h)Array.prototype.some.call(dr.querySelectorAll('a.ditem'),function(x){if(x.getAttribute('href')!==h)return false;x.focus({preventScroll:true});return true;});
    return true;
  }

  window.wdMenuCnt={ask:ask,paint:paint,tip:tip,rows:rows,
    load:function(){return {v:held&&held.load||null,t:held?held.t:null,lost:lost};},      /* ＋ 단추의 부하(web/fabload.js) */
    marks:function(){return {wait:val(TALK)||0,fresh:freshOf(held,TALK),n:val(FIELD)||0,bad:bad(FIELD)};},      /* 폰 하단 끝 단추와 고르개(web/phoneslot.js)가 메뉴 줄과 같은 값을 쓴다 */
    pure:{parse:parse,saved:saved,merge:merge,shown:shown,badOf:badOf,other:other,reds:reds,others:others,speak:speak,speakBad:speakBad,label:label,gap:gap,pathOf:pathOf,freshOf:freshOf}};

  document.addEventListener('visibilitychange',function(){if(visible())back();else stop();});
  window.addEventListener('focus',function(){ask();});
  window.addEventListener('blur',function(){setTimeout(plan,0);});
  window.addEventListener('pagehide',stop);
  window.addEventListener('pageshow',function(e){if(e&&e.persisted)back();});

  held=load();
  paint();
  if(document.readyState==='loading'){
    /* 하단 탭과 그 뒤 형제가 문서에 들어오는 때마다 — 첫 그림에 숫자가 있게 */
    var mo=held&&window.MutationObserver&&document.body?new MutationObserver(paint):null;
    if(mo)mo.observe(document.body,{childList:true});
    document.addEventListener('DOMContentLoaded',function(){if(mo)mo.disconnect();paint();});
  }
  ask();
})();
