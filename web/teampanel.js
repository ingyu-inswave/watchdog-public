/* 거는 판(이슈 #20575, #20622 에서 `web/teamset.js` 를 갈랐다) — 팀에 걸 값과 방식을 고르는 판 하나를 두 화면이 쓴다: 설정 화면의 칸 값(`web/teamset.js`)과
   내 메뉴 고치기의 메뉴·묶음 이름(`web/teamnames.js`). 팀 관리자 화면에만 실리고 두 스크립트보다 앞이다. 꾸밈은 `web/teampanel.css`.
   - 데스크톱은 오른쪽 440px 판, 폰은 셸 시트(`esqSheet`)다. 단계 껍데기의 데스크톱 칸처럼 시트가 없는 문서는 폭과 상관없이 제 판이다.
   - 무엇을 거는지 모른다. 부르는 쪽이 자료와 부름을 준다:
     `title` 제목 · `field` 값 칸의 HTML(원소 `#tp-v`, `aria-describedby="tp-vh"`) · `facts` 칸 밑 글 · `help` 접은 칸 설명의 HTML · `def`·`lock` 방식 글 둘 ·
     `value`·`mode` 처음 값과 방식 · `select` 열 때 칸의 글을 고르나 · `effect(value)` 확인받는 칸의 결과 문장(있으면 확인 칸이 선다, 빈 글이면 앞 문장을 둔다) ·
     `under(value)` 칸 밑 한 줄 `{text, warn}` 이나 null
     `button(state)` 거는 단추 `{text, off}` · `send(state)` 보내기(늘 답을 주는 약속) · `why(답)` 못 한 까닭의 글 · `landed(답, state)` 걸린 뒤(판은 이미 닫혔다) ·
     `keep` 이 기기에 남길 이름(web/keep.js) — 적은 값과 방식이 걸릴 때까지 남고 판을 다시 열면 선다 ·
     `from()` 초점이 돌아갈 자리 · `fall()` 그 자리가 없을 때
     `state` 는 `{value, mode, ack, busy}` 다.
   - 답에 `bad` 가 있으면 그 글을 칸 밑에 보이고 칸으로 초점을 보낸다(서버 400). 나머지 실패는 판 머리의 「걸지 못했다 — …」다. */
(function(){
  if(window.wdTeamPanel)return;
  var p=null,box=null;                               /* p — 열린 판의 상태, box — 판이 선 원소(제 판이나 셸 시트) */
  function esc(t){return String(t).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function ic(n,cls){return '<span class="msr'+(cls||'')+'" aria-hidden="true">'+n+'</span>';}
  function feel(){return window.esqFeel||null;}
  function still(){var f=feel();return !!(f&&f.still&&f.still());}
  function phone(){return !!(window.matchMedia&&window.matchMedia('(max-width:1179px) and (pointer:coarse)').matches);}
  function drawn(el){return !!el&&el.getClientRects().length>0;}
  function focusTo(el){if(el)el.focus({preventScroll:true});}
  function q(sel){return box?box.querySelector(sel):null;}

  function opt(v,name,text){
    return '<label class="opt"><input type="radio" name="tpm" value="'+v+'"'+(p.mode===v?' checked':'')+'><span><b>'+name+'</b> — '+text+'</span></label>';
  }
  function html(){
    var o=p.o;
    return '<div class="shead tp-head"><h2 id="tp-h" tabindex="-1">'+esc(o.title)+'</h2>'
      +'<button type="button" class="tp-x" data-tp="close" aria-label="닫기" title="닫기">'+ic('close')+'</button></div>'
      +'<div class="tp-body"><p class="tp-err" role="alert" hidden>'+ic('report_problem')+'<span></span></p>'
      +'<div class="tp-sec">'+o.field+'<p class="set-err" id="tp-ve" role="alert" hidden>'+ic('report_problem')+'<span></span></p>'
      +'<p class="meta" id="tp-vh">'+esc(o.facts)+'</p>'+(o.under?'<p class="fitn" hidden></p>':'')
      +(o.help?'<button type="button" class="tp-hb" data-tp="help" aria-expanded="false" aria-controls="tp-hp">칸 설명'+ic('expand_more')
        +'</button><div class="meta" id="tp-hp" hidden>'+o.help+'</div>':'')+'</div>'
      +'<fieldset class="tp-sec"><legend class="srlive">방식</legend>'+opt('default','팀 기본값',o.def)+opt('lock','잠금',o.lock)+'</fieldset>'
      +(o.effect?'<div class="risk"><p>'+ic('warning_amber')+'<span id="tp-rk"></span></p><label><input type="checkbox" id="tp-ack" aria-describedby="tp-rk">'
        +'<span>확인했다</span></label></div>':'')+'</div>'
      +'<div class="tp-foot"><button type="button" class="btn ghost" data-tp="close">취소</button><button type="button" class="btn" data-tp="submit"></button></div>';
  }
  /* 상태 → 판. 치는 칸은 건드리지 않는다(이어지는 누름을 잃지 않게) */
  function paint(){
    if(!p||!box)return;
    var o=p.o,b=o.button(p),go=q('[data-tp=submit]'),v=q('#tp-v'),err=q('.tp-err'),bad=q('#tp-ve'),ack=q('#tp-ack'),fit=q('.fitn'),t=o.effect?o.effect(p.value):'',u;
    if(!go)return;                                   /* 시트에 다른 것이 실렸다 */
    go.disabled=b.off;
    go.innerHTML=(p.busy?ic('progress_activity',' spin'):'')+b.text;
    q('.tp-foot .ghost').hidden=q('.tp-x').disabled=v.disabled=q('fieldset').disabled=p.busy;
    err.hidden=!p.err;err.querySelector('span:last-child').textContent=p.err?'걸지 못했다 — '+p.err:'';
    bad.hidden=!p.bad;bad.querySelector('span:last-child').textContent=p.bad;
    q('#tp-vh').hidden=!!p.bad;
    if(p.bad)v.setAttribute('aria-invalid','true');else v.removeAttribute('aria-invalid');
    v.setAttribute('aria-describedby',p.bad?'tp-ve':'tp-vh');
    if(fit){
      u=p.bad?null:o.under(p.value);
      fit.hidden=!u;fit.innerHTML=u?(u.warn?ic('warning_amber'):'')+'<span>'+esc(u.text)+'</span>':'';
    }
    if(ack){ack.checked=p.ack;ack.disabled=p.busy;if(t)q('#tp-rk').textContent=t;}
  }
  function back(o,layer){
    var to=o.from();
    if(window._kb0)window._kb0.giveBack(layer,to,o.fall?o.fall():null);else focusTo(to);
  }
  /* 판을 연다 → 열었나. 열린 판이 있으면(보내는 중에 닫은 시트도) 그대로 둔다 */
  function open(o){
    if(p)return false;
    var K=window.wdKeep,e=o.keep&&K&&K.get(o.keep),v=e&&e.v;
    p={o:o,value:v?v.value:o.value,mode:v?v.mode:o.mode,ack:false,busy:false,err:'',bad:'',from:e||null};
    stand();
    return true;
  }
  /* 선 판에 지금 값을 넣고 되살린 줄을 세운다 — 칸의 HTML 은 부르는 쪽이 처음 값으로 그렸다 */
  function fill(){
    var K=window.wdKeep,v=q('#tp-v'),ln;
    if(v.value!==p.value)v.value=p.value;
    if(p.o.keep&&K)K.own(box,true);
    if(!p.from||!K)return;
    ln=K.line(p.from.at,function(){
      p.value=v.value=p.o.value;p.mode=p.o.mode;p.from=null;p.ack=false;p.bad='';
      [].forEach.call(box.querySelectorAll('input[name=tpm]'),function(x){x.checked=x.value===p.mode;});
      K.del(p.o.keep);ln.remove();paint();focusTo(v);
    },p.from.base===first()?'':'쓰는 사이 바뀌었다');
    q('.tp-body').insertBefore(ln,q('.tp-body').firstChild);
  }
  function first(){return p.o.value+'\n'+p.o.mode;}
  function stash(){
    var K=window.wdKeep,o=p.o;
    if(!o.keep||!K)return;
    if(p.value===o.value&&p.mode===o.mode)K.del(o.keep);
    else K.own(box,K.set(o.keep,{value:p.value,mode:p.mode},p.from?p.from.base:first()));
  }
  function stand(){
    var st=p,sheet=phone()&&window.esqSheet;
    if(sheet){
      window.esqSheet.open(html(),{label:p.o.title,from:p.o.from(),onClose:function(){
        /* 시트는 닫기를 막을 길이 없다 — 보내는 중에 닫혔으면 상태는 남겨 두고(실패하면 다시 연다) 화면만 내려간다 */
        var layer=box;
        if(p!==st||!box)return;
        box=null;if(!st.busy)p=null;
        back(st.o,layer);
      }});
      box=document.getElementById('tp-h').closest('.sheet');
      fill();paint();focusTo(q('#tp-h'));
      return;
    }
    box=document.createElement('div');
    box.className='tp-wrap';
    box.innerHTML='<div class="tp-scrim" data-tp="close"></div><div class="tp" role="dialog" aria-modal="true" aria-labelledby="tp-h">'+html()+'</div>';
    document.body.appendChild(box);
    q('.tp-scrim').addEventListener('wheel',function(e){e.preventDefault();},{passive:false});
    fill();paint();focusTo(q('#tp-v'));
    if(p.o.select)q('#tp-v').select();
    if(!still()&&q('.tp').animate)q('.tp').animate([{transform:'translateX(100%)'},{transform:'none'}],{duration:300,easing:'cubic-bezier(0.05,0.7,0.1,1)'});
  }
  /* 판을 걷는다. `quiet` 면 초점을 안 돌려준다(건 뒤 — 초점은 되돌리기로 간다) */
  function close(quiet){
    if(!p||(p.busy&&!quiet))return;
    var b=box,o=p.o;
    p=box=null;
    if(!b)return;
    if(b.classList.contains('sheet')){window.esqSheet.close();if(!quiet)back(o,b);return;}
    if(!quiet)back(o,b);
    var tp=b.querySelector('.tp');
    b.className='tp-wrap gone';                      /* 나가는 동안은 눌리지 않고, 글쇠 층도 닫힌 판으로 본다 */
    tp.removeAttribute('role');tp.removeAttribute('aria-modal');
    if(still()||!tp.animate){b.remove();return;}
    tp.animate([{transform:'none'},{transform:'translateX(100%)'}],{duration:180,easing:'cubic-bezier(0.2,0,0,1)'}).onfinish=function(){b.remove();};
    setTimeout(function(){b.remove();},400);         /* 숨은 창에서는 움직임이 끝나지 않는다 */
  }
  function submit(){
    var st=p;
    if(!st||st.busy||st.o.button(st).off)return;
    st.busy=true;st.err=st.bad='';
    paint();focusTo(q('#tp-h'));                     /* 누른 단추가 꺼진다 — 초점이 판 밖으로 빠지지 않게 */
    st.o.send(st).then(function(r){
      st.busy=false;
      if(r.ok){
        close(true);p=null;
        if(st.o.keep&&window.wdKeep)window.wdKeep.del(st.o.keep);
        st.o.landed(r,st);
        if(phone()&&feel()&&feel().buzz)feel().buzz();
        return;
      }
      st.bad=r.bad||'';st.err=r.bad?'':st.o.why(r);
      if(box)paint();else stand();                   /* 보내는 중에 시트를 닫았다 — 오류와 함께 다시 연다 */
      focusTo(q(st.bad?'#tp-v':'[data-tp=submit]'));
    });
  }
  window.wdTeamPanel={open:open};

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
      stash();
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
