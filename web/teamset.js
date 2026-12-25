/* 설정 화면의 팀 값(이슈 #20575, 시안 specs/2026-12-21-team-settings-20575-mockups) — 칸의 팀 줄 여닫기, ⋯ 메뉴의 두 동작, 「팀에 걸기」 판의
   자료, 보내기(`POST /settings/team`)와 되돌리기. 마크업은 `teamset_view.py` 가 그리고, 팀에 이어진 콘솔에만 실린다.
   - 판의 자료는 `#team-specs`(칸 표)와 그 칸 줄의 `data-mine`·`data-tv`·`data-tm` 이다. 처음 값은 팀 값이고, 안 건 칸은 지금 컨트롤의 값이다(저장
     전 값도 — 고쳐 놓고 거는 길이다).
   - 판 자체는 `web/teampanel.js`(`wdTeamPanel`)다 — 팀 관리자 화면에만 실리고 메뉴 이름을 거는 판(`web/teamnames.js`)과 함께 쓴다. 팀원 화면에는 여는
     단추가 없다.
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
      /* 바로 거는 카드(보기·데스크톱 창)는 화면을 새로 그려야 팀 값이 걸린다 — 이 기기에 못 남긴 칸이 있으면 줄만 바꾸고 다음에 여는 화면부터 선다 */
      if(r.ok&&act==='follow'&&live&&!(window.wdSetBar&&window.wdSetBar.n&&window.wdSetBar.n())){
        location.href=landUrl(location.pathname,location.search,key);return;
      }
      var wide=!!rowOf(key).querySelector('.tm-b[aria-expanded=true]'),n=swap(key,r.row,false),b=n&&n.querySelector('.tm-b');
      if(wide&&b)fold(b,true);
      focusTo(n&&(n.querySelector(act==='own'?'[data-ts=follow]':'[data-ts=own]')||b));
    });
  }

  /* ── 거는 판 ── */
  function field(s,v){
    var at=' id="tp-v" aria-label="팀에 걸 값" aria-describedby="tp-vh"';
    if(s.b)return '<input type="number"'+at+' value="'+esc(v)+'" min="'+s.b[0]+'" max="'+s.b[1]+'" inputmode="numeric">';
    if(!s.o)return '<input type="text"'+at+' value="'+esc(v)+'" autocomplete="off">';
    return '<select'+at+'>'+s.o.map(function(o){return '<option value="'+esc(o[0])+'"'+(o[0]===v?' selected':'')+'>'+esc(o[1])+'</option>';}).join('')+'</select>';
  }
  function summary(key){var r=rowOf(key);return r&&r.querySelector('.set-tm>summary');}
  function open(key){
    var row=rowOf(key),s=specOf(key),seen,c,h,value;
    if(!row||!s||busy[key]||!window.wdTeamPanel)return;
    seen=seenOf(row);c=ctlOf(row);h=row.querySelector('.set-h div.meta');
    value=seen?seen.v:norm(s,c?valOf(c):s.f);
    window.wdTeamPanel.open({keep:'team-set:'+key,title:(seen?'팀 값 바꾸기':'팀에 걸기')+' — '+s.l,field:field(s,value),facts:facts(s,seen,row.getAttribute('data-mine')),
      help:h?h.innerHTML:'',def:'팀원이 고른 값이 먼저다',lock:'나까지 모두 이 값만 쓴다',value:value,mode:seen?seen.m:'default',
      effect:s.r?function(v){return effect(s,v);}:null,
      button:function(st){return button(s,{seen:seen,value:st.value,mode:st.mode,ack:st.ack,busy:st.busy});},
      send:function(st){
        var o={act:'set',value:norm(s,st.value),mode:st.mode};
        if(s.r)o.confirm='1';
        busy[key]=1;
        return send(key,o).then(function(r){delete busy[key];return r;});
      },
      why:why,landed:function(r){landed(key,r,overwrote(s,seen,r.prev),false);},
      from:function(){return summary(key);},fall:function(){return ctlOf(rowOf(key)||root);}});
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
})();
