/* 설정 화면의 팀 값(이슈 #20575, 시안 specs/2026-12-21-team-settings-20575-mockups) — 칸의 팀 줄 여닫기, ⋯ 메뉴의 두 동작, 「팀에 걸기」 판,
   보내기(`POST /settings/team`)와 되돌리기. 마크업은 `teamset_view.py` 가 그리고, 팀에 이어진 콘솔에만 실린다.
   - 판의 자료는 `#team-specs`(칸 표)와 그 칸 줄의 `data-mine`·`data-tv`·`data-tm` 이다. 처음 값은 팀 값이고, 안 건 칸은 지금 컨트롤의 값이다(저장
     전 값도 — 고쳐 놓고 거는 길이다).
   - 데스크톱은 오른쪽 440px 판, 폰은 셸 시트(`esqSheet`)다. 단계 껍데기의 데스크톱 칸처럼 시트가 없는 문서는 폭과 상관없이 제 판이다.
   - 꼴 검사를 여기 또 두지 않는다 — 서버 400 의 `bad` 를 그 칸 밑에 보인다. 관리자인지도 서버가 가린다.
   - 답의 `row` 로 칸 줄을 갈아 끼우는 것은 앞에 실린 `web/setrow.js`(`wdSetRow.swap`)다 — 폰의 칸 이름 길게 누르기도 거기 있다. 갈린 뒤 오는
     `wd:row` 를 받아 화면 머리를 다시 세운다.
   - 듣개는 뿌리(`[data-set-root]`)와 문서에 한 벌이다(위임) — 갈아 끼운 줄도 받는다. 셈만 하는 함수는 `window.wdTeamSet` 으로 낸다(시험). */
(function(){
  if(window.wdTeamSet)return;
  var CLIP=60,WAIT=20000,NET='팀 서버가 답하지 않는다';

  /* ── 셈만 하는 것 ── */
  /* 값 끝소리로 고르는 조사 — `teamset_notes._josa` 와 같은 규칙이다(한글은 받침, 숫자는 읽는 소리, 영문은 l·m·n·r) */
  function josa(word,yes,no){
    var cs=String(word).match(/[\p{L}\p{N}]/gu),c=cs?cs[cs.length-1]:'',n=c.charCodeAt(0)-0xAC00;
    if(n>=0&&n<11172)return n%28?yes:no;
    return /^[013678lmnr]$/i.test(c)?yes:no;
  }
  function clip(t){return t.length>CLIP?t.slice(0,CLIP)+'…':t;}
  function norm(s,v){
    v=v==null?'':String(v);
    if(s.k==='bool')return /^(1|true|on|yes)$/i.test(v)?'1':'0';
    return s.b?v.trim():v;
  }
  /* 사람이 읽는 값 — 보기의 글, 보기에 없는 수는 수+단위, 빈 글은 「빈 값」 */
  function shown(s,v){
    var n=norm(s,v),hit=null;
    (s.o||[]).forEach(function(o){if(o[0]===n)hit=o[1];});
    return clip(hit!==null?hit:s.b?n+(s.u||''):n||'빈 값');
  }
  /* 확인받는 칸의 결과 문장 — 적다 만 수(「-」, 빈 칸)에는 빈 글을 낸다(판은 앞 문장을 둔다) */
  function effect(s,v){
    if(!s.r||(s.b&&!/^-?\d+$/.test(norm(s,v))))return '';
    var t=s.r[norm(s,v)]||s.r['*']||'',w=shown(s,v);
    return t.split('{v}').join(w).split('{이가}').join(josa(w,'이','가'));
  }
  function facts(s,seen,mine){
    var out=[];
    if(s.b)out.push(s.b[0]+'~'+s.b[1]+(s.u||''));
    if(seen){out.push('지금 팀 값 '+shown(s,seen.v));if(mine!==null&&mine!==seen.v)out.push('내 값 '+shown(s,mine));}
    out.push('공장값 '+shown(s,s.f));
    return out.join(' · ');
  }
  /* 거는 단추 — {글, 꺼졌나}. 지금 팀 값과 같으면 걸 것이 없고, 확인받는 칸은 확인해야 눌린다 */
  function button(s,p){
    var same=!!p.seen&&p.seen.v===norm(s,p.value)&&p.seen.m===p.mode;
    if(p.busy)return {text:'거는 중',off:true};
    return {text:same?'지금 팀 값과 같다':p.mode==='lock'?'잠금으로 걸기':'팀 기본값으로 걸기',off:same||(!!s.r&&!p.ack)};
  }
  /* 서버가 낸 바로 앞 행 → {v, m}. 행이 없거나 풀린 자리면 null */
  function was(s,prev){return prev&&prev.mode?{v:norm(s,prev.value),m:prev.mode}:null;}
  /* 그새 다른 관리자가 바꾼 것을 덮었나 — 앞 행이 화면에 보이던 팀 값과 다르다 */
  function overwrote(s,seen,prev){
    var a=was(s,prev);
    return !a!==!seen||(!!a&&(a.v!==seen.v||a.m!==seen.m));
  }
  /* 되돌리기가 보낼 것 — 앞 행이 있으면 그 값을 다시 걸고(확인은 처음 걸 때 받았다), 없으면 푼다 */
  function undoBody(prev){
    return prev&&prev.mode?{act:'set',value:prev.value==null?'':String(prev.value),mode:prev.mode,confirm:'1',undo:'1'}:{act:'clear',undo:'1'};
  }
  /* 못 한 까닭 → 화면 글. 서버의 글이 있으면 그 글이다 */
  function why(r){return r&&r.msg?r.msg:NET;}
  /* 화면 머리 — 보기 단추 줄과 「⋯ 에서 팀에 건다」 안내 가운데 무엇이 서나 */
  function headShow(n,on,warn){return {seg:n>0||on,hint:!n&&!warn};}
  /* 「팀 기본값 따르기」가 화면을 다시 읽는 주소 — 그 칸으로 착지하고 필터는 남긴다 */
  function landUrl(path,search,key){
    var ps=String(search||'').replace(/^\?/,'').split('&').filter(function(p){return p&&!/^(at|done)(=|$)/.test(p);});
    return path+'?'+ps.concat('at='+encodeURIComponent(key)).join('&');
  }
  window.wdTeamSet={josa:josa,shown:shown,effect:effect,facts:facts,button:button,overwrote:overwrote,undoBody:undoBody,why:why,headShow:headShow,
    landUrl:landUrl};

  var root=document.querySelector('[data-set-root]'),form=root&&root.querySelector('.set-form');
  if(!form)return;
  var R=window.wdSetRow,rowOf=R.rowOf,ctlOf=R.ctlOf,valOf=R.valOf,swap=R.swap;
  var SPECS=null,prevs={},retry={},busy={};               /* 칸마다 — 되돌릴 앞 행, 다시 할 일, 보내는 중 */

  function specOf(key){
    if(!SPECS){
      try{SPECS=JSON.parse(document.getElementById('team-specs').textContent);}catch(e){SPECS={};}
    }
    return SPECS[key]||null;
  }
  function esc(t){return String(t).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function ic(n,cls){return '<span class="msr'+(cls||'')+'" aria-hidden="true">'+n+'</span>';}
  function seenOf(row){return row.hasAttribute('data-tv')?{v:row.getAttribute('data-tv'),m:row.getAttribute('data-tm')}:null;}
  function feel(){return window.esqFeel||null;}
  function still(){var f=feel();return !!(f&&f.still&&f.still());}
  function phone(){return !!(window.matchMedia&&window.matchMedia('(max-width:1179px) and (pointer:coarse)').matches);}
  function drawn(el){return !!el&&el.getClientRects().length>0;}
  function focusTo(el){if(el)el.focus({preventScroll:true});}

  /* ── 보내기 ── */
  /* 늘 답을 준다 — 끊기거나 20초를 넘기면 `{ok: false}` 이고 까닭은 `why` 가 붙인다 */
  function send(key,o){
    var tk=form.querySelector('input[name=token]'),b=new URLSearchParams({token:tk?tk.value:'',key:key}),ab=window.AbortController?new AbortController():null;
    Object.keys(o).forEach(function(k){b.append(k,o[k]);});
    var t=setTimeout(function(){if(ab)ab.abort();},WAIT);
    return fetch(form.getAttribute('action').replace(/\/save$/,'/team'),{method:'POST',credentials:'same-origin',cache:'no-store',body:b,
      signal:ab?ab.signal:undefined}).then(function(r){return r.json();}).catch(function(){return {ok:false};}).then(function(r){
      clearTimeout(t);return r&&typeof r==='object'?r:{ok:false};});
  }

  /* ── 칸 줄 ── */
  function fold(b,on){
    var d=b.closest('.tm').querySelector('.tm-d'),is=b.querySelectorAll('.msr'),x=is[is.length-1];
    if(on===undefined)on=b.getAttribute('aria-expanded')!=='true';
    b.setAttribute('aria-expanded',on?'true':'false');
    if(d)d.hidden=!on;
    if(x)x.textContent=on?'expand_less':'expand_more';
  }
  /* 팀 줄 자리에 기다림이나 실패를 세운다 — 답이 오면 줄째 갈린다 */
  function say(row,cls,html){
    var v=row.querySelector('.set-v'),t=v.querySelector('.tm'),n=document.createElement('div');
    n.className='tm '+cls;n.innerHTML=html;
    if(t)t.replaceWith(n);else v.appendChild(n);
    return n;
  }
  function waiting(row,text){
    say(row,'own','<div class="tm-l"><span class="tm-b">'+ic('progress_activity',' spin')+'<span class="tm-t" role="status">'+text+'</span></span></div>');
  }
  function failed(row,key,text,msg,again){
    retry[key]=again;
    focusTo(say(row,'bad','<div class="tm-l"><span class="tm-b">'+ic('report_problem')+'<span class="tm-t" role="alert">'+text+'</span></span>'
      +'<button type="button" class="tm-x" data-ts="retry">다시 하기</button></div><p class="tm-m">'+esc(msg)+'</p>').querySelector('button'));
  }
  /* 고르면 바로 걸리는 칸(보기·데스크톱 창)이 남았다 — 팀 줄만 새로 그린다. 칸은 두어 초점과 고르던 것을 지킨다 */
  var kept={};                                       /* `R.taking` 이면 줄을 갈면서 건 값이다 — 방금 그린 줄(「되돌리기」)을 다시 그리지 않는다 */
  root.addEventListener('wd:kept',function(e){
    var row=e.target.closest('.set-row'),key=row&&row.getAttribute('data-at'),n=kept[key]=(kept[key]||0)+1;
    if(R.taking||!key||!row.querySelector('.tm')||busy[key])return;
    send(key,{act:'see'}).then(function(r){
      var t=document.createElement('template'),now,o,x,b,had;
      row=rowOf(key);
      if(!r.ok||!r.row||!row||busy[key]||kept[key]!==n)return;
      t.innerHTML=r.row;now=t.content.firstElementChild;
      if(!ctlOf(now)){swap(key,r.row,false);return;}                /* 그새 팀이 잠갔다 */
      o=row.querySelector('.tm');x=now.querySelector('.tm');
      if(now.hasAttribute('data-mine'))row.setAttribute('data-mine',now.getAttribute('data-mine'));else row.removeAttribute('data-mine');
      if(!o||!x)return;
      had=o.contains(document.activeElement);b=o.querySelector('.tm-b[aria-expanded=true]');
      o.replaceWith(x);
      if(b&&x.querySelector('.tm-b'))fold(x.querySelector('.tm-b'),true);
      if(had)focusTo(x.querySelector('.tm-b'));
    });
  });
  /* 처음 걸고 마지막을 풀 때 — 보기 단추와 안내 글을 바꿔 세우고 수를 다시 적는다 */
  function heads(){
    var n=root.querySelectorAll('.set-row[data-ft]').length,line=root.querySelector('.tline');
    if(!line)return;
    var st=window.wdSetFind?window.wdSetFind.state():{},s=headShow(n,!!st.t,!!line.querySelector('.tl-w')),
        seg=line.querySelector('.tl-s'),hint=line.querySelector('.tl-c'),num=line.querySelector('[data-tl=team] .num'),m=root.querySelector('[data-fkey=t] .fmi-n');
    if(seg){
      if(!s.seg&&seg.contains(document.activeElement))focusTo(root.querySelector('[data-set-find]'));
      seg.hidden=!s.seg;
    }
    if(hint)hint.hidden=!s.hint;
    if(num)num.textContent=n;
    if(m)m.textContent=n;
  }
  /* 하나도 안 남은 채 「전체」로 돌아왔다 — 상태는 앞에 실린 `web/settingsfind.js` 가 먼저 바꾼다 */
  root.addEventListener('wd:fmenu',heads);
  root.addEventListener('wd:row',heads);             /* 칸 줄이 갈렸다(web/setrow.js) */
  root.addEventListener('click',function(e){if(e.target.closest&&e.target.closest('[data-tl],[data-tall],[data-pact=team]'))heads();});
  /* 건 뒤·푼 뒤 — 되돌리기로 초점을 보내고, 남의 결정을 지웠으면 줄을 편 채 세운다 */
  function landed(key,r,over,keep){
    prevs[key]=r.prev||null;
    var row=swap(key,r.row,keep),b=row&&row.querySelector('.tm-b');
    if(over&&b)fold(b,true);
    focusTo(row&&(row.querySelector('[data-ts=undo]')||b));
  }
  /* 풀기·되돌리기 — 칸 줄에서 기다리고 칸 줄에서 말한다 */
  function remote(key,undo){
    var row=rowOf(key),s=specOf(key)||{},seen,o;
    if(!row||busy[key])return;
    seen=seenOf(row);o=undo?undoBody(prevs[key]):{act:'clear'};
    busy[key]=1;
    waiting(row,undo?'되돌리는 중':'푸는 중');
    send(key,o).then(function(r){
      delete busy[key];
      if(!r.ok)return failed(rowOf(key),key,undo?'되돌리지 못했다':'풀지 못했다',why(r),function(){remote(key,undo);});
      if(!undo)return landed(key,r,overwrote(s,seen,r.prev),true);
      delete prevs[key];
      row=swap(key,r.row,true);
      focusTo(row&&(row.querySelector('.tm-b')||row.querySelector('.set-tm>summary')||ctlOf(row)));
    });
  }
  /* 이 콘솔에만 — 「이 값을 내 값으로」와 「팀 기본값 따르기」. 누르면 바로 저장된다 */
  function mine(key,act){
    var row=rowOf(key),live=row&&row.querySelector('[data-view-key]');
    if(!row||busy[key])return;
    busy[key]=1;
    send(key,{act:act}).then(function(r){
      delete busy[key];
      if(!r.ok&&!r.row)return failed(rowOf(key),key,'저장하지 못했다',why(r),function(){mine(key,act);});
      /* 바로 거는 카드(보기·데스크톱 창)는 화면을 새로 그려야 팀 값이 걸린다 — 저장 전 칸이 있으면 줄만 바꾸고 다음에 여는 화면부터 선다 */
      if(r.ok&&act==='follow'&&live&&!(window.wdSetBar&&window.wdSetBar.n&&window.wdSetBar.n())){
        location.href=landUrl(location.pathname,location.search,key);return;
      }
      var wide=!!rowOf(key).querySelector('.tm-b[aria-expanded=true]'),n=swap(key,r.row,false),b=n&&n.querySelector('.tm-b');
      if(wide&&b)fold(b,true);
      focusTo(n&&(n.querySelector(act==='own'?'[data-ts=follow]':'[data-ts=own]')||b));
    });
  }

  /* ── 거는 판 ── */
  var p=null,box=null;                               /* p — 열린 판의 상태, box — 판이 선 원소(제 판이나 셸 시트) */
  function q(sel){return box?box.querySelector(sel):null;}
  function field(s,v){
    var at=' id="tp-v" aria-label="팀에 걸 값" aria-describedby="tp-vh"';
    if(s.b)return '<input type="number"'+at+' value="'+esc(v)+'" min="'+s.b[0]+'" max="'+s.b[1]+'" inputmode="numeric">';
    if(!s.o)return '<input type="text"'+at+' value="'+esc(v)+'" autocomplete="off">';
    return '<select'+at+'>'+s.o.map(function(o){return '<option value="'+esc(o[0])+'"'+(o[0]===v?' selected':'')+'>'+esc(o[1])+'</option>';}).join('')+'</select>';
  }
  function opt(v,name,text){
    return '<label class="opt"><input type="radio" name="tpm" value="'+v+'"'+(p.mode===v?' checked':'')+'><span><b>'+name+'</b> — '+text+'</span></label>';
  }
  function html(){
    var s=p.s;
    return '<div class="shead tp-head"><h2 id="tp-h" tabindex="-1">'+(p.seen?'팀 값 바꾸기':'팀에 걸기')+' — '+esc(s.l)+'</h2>'
      +'<button type="button" class="tp-x" data-tp="close" aria-label="닫기" title="닫기">'+ic('close')+'</button></div>'
      +'<div class="tp-body"><p class="tp-err" role="alert" hidden>'+ic('report_problem')+'<span></span></p>'
      +'<div class="tp-sec">'+field(s,p.value)+'<p class="set-err" id="tp-ve" role="alert" hidden>'+ic('report_problem')+'<span></span></p>'
      +'<p class="meta" id="tp-vh">'+esc(facts(s,p.seen,p.mine))+'</p>'
      +(p.help?'<button type="button" class="tp-hb" data-tp="help" aria-expanded="false" aria-controls="tp-hp">칸 설명'+ic('expand_more')
        +'</button><div class="meta" id="tp-hp" hidden>'+p.help+'</div>':'')+'</div>'
      +'<fieldset class="tp-sec"><legend class="srlive">방식</legend>'+opt('default','팀 기본값','팀원이 고른 값이 먼저다')
      +opt('lock','잠금','나까지 모두 이 값만 쓴다')+'</fieldset>'
      +(s.r?'<div class="risk"><p>'+ic('warning_amber')+'<span id="tp-rk"></span></p><label><input type="checkbox" id="tp-ack" aria-describedby="tp-rk">'
        +'<span>확인했다</span></label></div>':'')+'</div>'
      +'<div class="tp-foot"><button type="button" class="btn ghost" data-tp="close">취소</button><button type="button" class="btn" data-tp="submit"></button></div>';
  }
  /* 상태 → 판. 치는 칸은 건드리지 않는다(이어지는 누름을 잃지 않게) */
  function paint(){
    if(!p||!box)return;
    var s=p.s,b=button(s,p),go=q('[data-tp=submit]'),v=q('#tp-v'),err=q('.tp-err'),bad=q('#tp-ve'),ack=q('#tp-ack'),t=effect(s,p.value);
    if(!go)return;                                   /* 시트에 다른 것이 실렸다 */
    go.disabled=b.off;
    go.innerHTML=(p.busy?ic('progress_activity',' spin'):'')+b.text;
    q('.tp-foot .ghost').hidden=q('.tp-x').disabled=v.disabled=q('fieldset').disabled=p.busy;
    err.hidden=!p.err;err.querySelector('span:last-child').textContent=p.err?'걸지 못했다 — '+p.err:'';
    bad.hidden=!p.bad;bad.querySelector('span:last-child').textContent=p.bad;
    q('#tp-vh').hidden=!!p.bad;
    if(p.bad)v.setAttribute('aria-invalid','true');else v.removeAttribute('aria-invalid');
    v.setAttribute('aria-describedby',p.bad?'tp-ve':'tp-vh');
    if(ack){ack.checked=p.ack;ack.disabled=p.busy;if(t)q('#tp-rk').textContent=t;}
  }
  function summary(key){var r=rowOf(key);return r&&r.querySelector('.set-tm>summary');}
  function back(key,layer){
    var to=summary(key);
    if(window._kb0)window._kb0.giveBack(layer,to,ctlOf(rowOf(key)||root));else focusTo(to);
  }
  function open(key){
    var row=rowOf(key),s=specOf(key),seen,c,h;
    if(!row||!s||p||busy[key])return;
    seen=seenOf(row);c=ctlOf(row);h=row.querySelector('.set-h div.meta');
    p={key:key,s:s,seen:seen,mine:row.getAttribute('data-mine'),value:seen?seen.v:norm(s,c?valOf(c):s.f),mode:seen?seen.m:'default',ack:false,busy:false,
      err:'',bad:'',help:h?h.innerHTML:''};
    stand();
  }
  function stand(){
    var st=p,sheet=phone()&&window.esqSheet;
    if(sheet){
      window.esqSheet.open(html(),{label:(p.seen?'팀 값 바꾸기':'팀에 걸기')+' — '+p.s.l,from:summary(p.key),onClose:function(){
        /* 시트는 닫기를 막을 길이 없다 — 보내는 중에 닫혔으면 상태는 남겨 두고(실패하면 다시 연다) 화면만 내려간다 */
        var layer=box;
        if(p!==st||!box)return;
        box=null;if(!st.busy)p=null;
        back(st.key,layer);
      }});
      box=document.getElementById('tp-h').closest('.sheet');
      paint();focusTo(q('#tp-h'));
      return;
    }
    box=document.createElement('div');
    box.className='tp-wrap';
    box.innerHTML='<div class="tp-scrim" data-tp="close"></div><div class="tp" role="dialog" aria-modal="true" aria-labelledby="tp-h">'+html()+'</div>';
    document.body.appendChild(box);
    q('.tp-scrim').addEventListener('wheel',function(e){e.preventDefault();},{passive:false});
    paint();focusTo(q('#tp-v'));
    if(!still()&&q('.tp').animate)q('.tp').animate([{transform:'translateX(100%)'},{transform:'none'}],{duration:300,easing:'cubic-bezier(0.05,0.7,0.1,1)'});
  }
  /* 판을 걷는다. `quiet` 면 초점을 안 돌려준다(건 뒤 — 초점은 되돌리기로 간다) */
  function close(quiet){
    if(!p||(p.busy&&!quiet))return;
    var b=box,key=p.key;
    p=box=null;
    if(!b)return;
    if(b.classList.contains('sheet')){window.esqSheet.close();if(!quiet)back(key,b);return;}
    if(!quiet)back(key,b);
    var tp=b.querySelector('.tp');
    b.className='tp-wrap gone';                      /* 나가는 동안은 눌리지 않고, 글쇠 층도 닫힌 판으로 본다 */
    tp.removeAttribute('role');tp.removeAttribute('aria-modal');
    if(still()||!tp.animate){b.remove();return;}
    tp.animate([{transform:'none'},{transform:'translateX(100%)'}],{duration:180,easing:'cubic-bezier(0.2,0,0,1)'}).onfinish=function(){b.remove();};
    setTimeout(function(){b.remove();},400);         /* 숨은 창에서는 움직임이 끝나지 않는다 */
  }
  function submit(){
    var st=p,o;
    if(!st||st.busy||button(st.s,st).off)return;
    o={act:'set',value:norm(st.s,st.value),mode:st.mode};
    if(st.s.r)o.confirm='1';
    st.busy=true;st.err=st.bad='';busy[st.key]=1;
    paint();focusTo(q('#tp-h'));                     /* 누른 단추가 꺼진다 — 초점이 판 밖으로 빠지지 않게 */
    send(st.key,o).then(function(r){
      delete busy[st.key];st.busy=false;
      if(r.ok){
        close(true);p=null;
        landed(st.key,r,overwrote(st.s,st.seen,r.prev),false);
        if(phone()&&feel()&&feel().buzz)feel().buzz();
        return;
      }
      st.bad=r.bad||'';st.err=r.bad?'':why(r);
      if(box)paint();else stand();                   /* 보내는 중에 시트를 닫았다 — 오류와 함께 다시 연다 */
      focusTo(q(st.bad?'#tp-v':'[data-tp=submit]'));
    });
  }

  var ACT={
    fold:function(k,b){fold(b);},set:open,clear:function(k){remote(k,false);},undo:function(k){remote(k,true);},
    own:function(k){mine(k,'own');},follow:function(k){mine(k,'follow');},
    retry:function(k){var f=retry[k];delete retry[k];if(f)f();}
  };
  root.addEventListener('click',function(e){
    var b=e.target.closest?e.target.closest('[data-ts]'):null,row=b&&b.closest('.set-row'),d=b&&b.closest('details.rowmenu'),f=b&&ACT[b.getAttribute('data-ts')];
    if(!row||!f)return;
    if(d){d.removeAttribute('open');focusTo(d.querySelector('summary'));}
    f(row.getAttribute('data-at'),b);
  });
  document.addEventListener('click',function(e){
    var b=box&&e.target.closest?e.target.closest('[data-tp]'):null,h,on;
    if(!b||!box.contains(b)||b.disabled)return;
    if(b.getAttribute('data-tp')==='submit')submit();
    else if(b.getAttribute('data-tp')==='close')close();
    else{
      h=q('#tp-hp');on=h.hidden;h.hidden=!on;
      b.setAttribute('aria-expanded',on?'true':'false');b.querySelector('.msr').textContent=on?'expand_less':'expand_more';
    }
  });
  /* 값이나 방식을 바꾸면 확인을 다시 받는다 — 문장이 바뀌었을 수 있다 */
  document.addEventListener('input',function(e){
    var t=e.target;
    if(!p||!box||!box.contains(t))return;
    if(t.id==='tp-ack')p.ack=t.checked;
    else{
      p.ack=false;
      if(t.id==='tp-v'){p.value=t.value;p.bad='';}else if(t.name==='tpm')p.mode=t.value;
    }
    paint();
  });
  document.addEventListener('keydown',function(e){
    if(!p||!box)return;
    if(e.key==='Enter'&&e.target.id==='tp-v'&&e.target.tagName==='INPUT'&&!e.isComposing&&e.keyCode!==229){e.preventDefault();submit();return;}
    if(e.key!=='Tab'||e.altKey||e.ctrlKey||e.metaKey)return;
    var l=[].filter.call(box.querySelectorAll('button,input,select'),function(x){return !x.disabled&&drawn(x)&&(x.type!=='radio'||x.checked);}),i=l.indexOf(document.activeElement);
    if(!l.length){e.preventDefault();return;}
    if(e.shiftKey?i<=0:i===l.length-1||!box.contains(document.activeElement)){e.preventDefault();l[e.shiftKey?l.length-1:0].focus();}
  });
  /* 겹친 층 Esc(docs/dev-standards.md 1절) — 제 판만. 셸 시트의 Esc 는 `web/sheet.js` 가 받는다. 보내는 동안은 먹기만 한다 */
  window.addEventListener('keydown',function(e){
    if(!box||e.key!=='Escape'||box.classList.contains('sheet'))return;
    if(window._kb0&&!window._kb0.takeEsc(e))return;
    e.stopPropagation();close();
  },true);
})();
