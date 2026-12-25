/* 쓰던 글을 이 기기에 남긴다(이슈 #20683) — `window.wdKeep`. 셸 번들에 들어 모든 화면이 쓴다.

   규칙: 사람이 쓰거나 고른 것은 보내거나 스스로 버릴 때까지 이 기기에 남는다. 폼에 `data-draft="<이름>"` 을 달면 치는 대로
   기기 저장소에 적고, 폼이 다시 서면 되살리고, 받아지면 지운다. 폼 꼴이 아닌 화면은 `get`·`set`·`del` 을 바로 부른다.

     get(이름) → {v, at, base?} | null     set(이름, v, base?) → 이 기기에 적었나     del(이름)     kept(이름) → 기기에 있나
     names(머리)       이 기기에 남은 이름 가운데 머리로 시작하는 것
     on(이름, fn)      다른 창·칸이 바꾸면 fn(글 | null). 걷는 함수를 준다
     bind(form) · restore(root) · done(form)      묶기 · 뿌리 안의 폼을 묶고 되살리기(두 번 불러도 같다) · 받아졌다
     own(root, ok) · held(el)      이 뿌리의 칸은 화면이 스스로 남겼다 · 남겨 둔 칸인가(셸과 새로 받기가 묻는다)
     line(at, onClear, note?)      되살린 줄 `p.kp-line`
     pure      node 시험이 부르는 순수 함수

   받아짐은 둘뿐이다 — 낸 폼의 답이 다른 주소로 돌려보내져 새 문서가 섰거나(`settle`), 스크립트가 성공 답을 받아 `done` 을 불렀거나.
   그 자리에서 그린 답과 끊긴 것, 로그인 화면으로 돌려보낸 것(`pure.away`)은 거절이라 글이 남는다. 거절하며 친 글을 처음 값으로 다시 그린 폼에는 서버가 `data-draft-redrawn` 을
   단다 — 처음 값이 초안과 같아도 받아진 것이 아니다(`again`). 받아졌는데 그 자리에서 그리는 답(뒷일만 실패)에는 서버가 `ui.draft_taken` 을
   싣는다. 고르는 칸의 `data-draft-must="<값 없는 보기의 글>"` 은 초안이 고른 보기가 잠겼거나 없어졌을 때 처음 값으로 두지 않고 다시 고르게 한다(`ask`).
   숨은 칸 `<글 칸>_raw` 는 그 글의 표지라 글과 함께 적고 되살린다(`raw`). 값의 꼴은 폼이면 {이름: 값}이고, 스스로 부르는 화면은 마음대로다. */
(function(){
  var W=window,D=document;
  if(W.wdKeep)return;                       /* 셸 번들과 따로 실은 자산이 한 문서에서 만나면 손잡이가 두 벌이 된다 */
  var asks=0,DAYS=14,MAX=40,BIG=200000;            /* 저장소가 커지지 않게 하는 안전 막이 — 대화 글(web/sessionchat.js)과 같은 기한과 수 */
  function each(l,fn){Array.prototype.forEach.call(l||[],fn);}
  function same(a,b){return JSON.stringify(a)===JSON.stringify(b);}
  function has(o,k){return !!o&&Object.prototype.hasOwnProperty.call(o,k);}

  /* ── 순수 함수 ── */
  function pack(v,now,base){
    var o={v:v,at:+now||0};
    if(base!==undefined)o.base=base;
    return JSON.stringify(o);
  }
  function unpack(raw,now){
    var o=null;
    try{o=JSON.parse(raw);}catch(e){o=null;}
    if(!o||typeof o!=='object'||!has(o,'v')||!(+o.at>=(+now||0)-DAYS*86400000))return null;
    return o;
  }
  /* 버릴 열쇠 — entries: [[열쇠, 저장 글]…]. 기한이 지났거나 못 읽는 것, 그리고 MAX 를 넘는 만큼 오래된 것부터. mine 은 지금 화면이
     쓰는 열쇠라 수로는 버리지 않는다(되살리기 전에 사라지면 안 된다) */
  function prune(entries,now,mine){
    var drop=[],keep=[];
    each(entries,function(e){var d=unpack(e[1],now);if(d)keep.push([e[0],+d.at]);else drop.push(e[0]);});
    keep.sort(function(a,b){return a[1]-b[1];});
    var over=keep.length-MAX;
    keep.forEach(function(k){if(over>0&&(mine||[]).indexOf(k[0])<0){drop.push(k[0]);over--;}});
    return drop;
  }
  /* 닿은 주소가 이 관제소 밖(주소 접두 밖)이거나 로그인 화면인가 — 팀 서버의 문지기는 로그인이 끊긴 요청을 `302 /login` 으로 돌려보내고
     그 화면은 200 이다. 돌려보내졌다고 받아진 것이 아니다. 접두가 없으면 로그인 화면도 안쪽 주소라 이름까지 본다 */
  function away(url){
    var base=W.WD_BASE||'',p='';
    try{p=new URL(url).pathname.replace(/\/+$/,'');}catch(e){return false;}
    return p!==base&&p.indexOf(base+'/')!==0||p===base+/*app*/'/login';
  }
  /* 저장하지 않는 칸 — 비밀번호, 파일, 숨은 칸, 단추 */
  var NEVER={password:1,file:1,hidden:1,submit:1,button:1,reset:1,image:1};
  function type(el){return String(el.type||'').toLowerCase();}
  function tag(el){return String(el.tagName||'').toUpperCase();}
  /* 비밀번호 칸은 「보기」로 `type` 이 `text` 가 돼도 비밀이다 — 한 번 본 것을 칸에 적어 두고, `autocomplete` 의 `*-password` 도 본다 */
  function secret(el){
    if(type(el)==='password')el.__kpPw=true;
    return !!el.__kpPw||/-password(\s|$)/i.test(String((el.getAttribute&&el.getAttribute('autocomplete'))||''));
  }
  function ours(el){return !secret(el)&&!!el.name&&/^(INPUT|TEXTAREA|SELECT)$/.test(tag(el))&&!NEVER[type(el)];}
  /* ── 처음 값과 달라졌나 — 규칙은 여기 하나고 `web/fresh.js` 가 부른다. 데스크톱 셸처럼 fresh.js 가 없는 문서에서도 이 파일은 돈다 ── */
  var NOVAL={hidden:1,submit:1,button:1,file:1,reset:1,image:1};
  /* 서버가 selected 를 안 단 홑 고르기 칸에서 브라우저가 대신 고르는 보기 — 첫 고를 수 있는 것, 대신 고르지 않는 칸은 -1(이슈 #20045) */
  function autoPick(el,op){
    if(el.multiple||el.size>1)return -1;
    var first=-1;
    for(var i=0;i<op.length;i++){
      if(op[i].defaultSelected)return -1;
      var g=op[i].parentNode;
      if(first<0&&!op[i].disabled&&!(g&&g.tagName==='OPTGROUP'&&g.disabled))first=i;
    }
    return first;
  }
  /* 입력란에 친 것이 있는가 — 기본값(서버가 그린 값)과 다르면 친 것이다 */
  function dirty(el){
    if(!el)return false;
    var tag=String(el.tagName||'').toUpperCase();
    if(tag==='SELECT'){
      var op=el.options||[],base=autoPick(el,op);
      for(var i=0;i<op.length;i++)if(!!op[i].selected!==(!!op[i].defaultSelected||i===base))return true;
      return false;
    }
    var type=String(el.type||'').toLowerCase();
    if(tag==='INPUT'&&NOVAL[type])return false;
    if(type==='checkbox'||type==='radio')return !!el.checked!==!!el.defaultChecked;
    return String(el.value==null?'':el.value)!==String(el.defaultValue==null?'':el.defaultValue);
  }
  function groups(els){
    var g={};
    each(els,function(el){if(ours(el))(has(g,el.name)?g[el.name]:(g[el.name]=[])).push(el);});
    return g;
  }
  function picked(el){return Array.prototype.filter.call(el.options||[],function(o){return o.selected;}).map(function(o){return o.value;});}
  /* 초안이 고른 보기 v 를 지금 못 고른다 — 값 없는 첫 보기로 세워(`required` 가 제출을 막는다) 까닭을 붙인다. 사람이 다시 고를 때까지 이 칸의
     값은 여전히 v 라(`value`) 초안에 남고, 다음에 열 때 고를 수 있으면 되돌아온다 */
  function ask(el,v){
    var o=el.options[0]&&el.options[0].value===''?el.options[0]:null,own=!o,p=D.createElement('span'),at=el.closest('label')||el,had=Array.prototype.filter.call(el.options,function(x){return x.value===v;})[0];
    if(own){o=D.createElement('option');o.value='';o.disabled=true;o.textContent=el.getAttribute('data-draft-must')||'다시 고르기';el.insertBefore(o,el.firstChild);}
    p.className='pc-why';p.id='kp-ask-'+(++asks);
    p.textContent='쓰던 글의 선택('+(had?had.textContent:v)+')은 '+(had?'지금 고를 수 없다':'목록에서 없어졌다')+' — 다시 골라라';
    el.selectedIndex=0;
    el.setAttribute('aria-describedby',p.id);
    at.parentNode.insertBefore(p,at.nextSibling);
    el.__kpAsk={v:v,o:own?o:null,p:p};
  }
  function unask(el){
    var a=el.__kpAsk;if(!a)return;
    el.__kpAsk=null;if(a.o)a.o.remove();a.p.remove();el.removeAttribute('aria-describedby');
  }
  /* 글 칸 n 의 표지(이슈 #20676 — 발사문의 자리표시가 안 채워졌다). on 이 null 이면 서버가 그린 대로 돌린다. 표지는 글을 따라다녀야 한다:
     채운 글을 안 채운 폼에, 안 채운 글을 채운 폼에 되살리면 명령 자리가 틀린 채 뜬다 */
  function rawOf(form,n){return Array.prototype.filter.call(form.elements,function(x){return x.name===n+'_raw'&&type(x)==='hidden';})[0]||null;}
  function raw(form,n,on){
    var el=rawOf(form,n);
    if(on===null)on=!!el&&!el.__kpNew;
    if(!el){
      if(!on)return;
      el=D.createElement('input');el.type='hidden';el.name=n+'_raw';el.value='1';el.__kpNew=true;form.appendChild(el);
    }
    el.disabled=!on;
  }
  /* 초안의 열쇠 n 이 이 폼의 글 칸의 표지인가 */
  function isRaw(g,n){return /_raw$/.test(n)&&!has(g,n)&&has(g,n.slice(0,-4));}
  /* 한 이름의 값 — 라디오는 고른 값, 체크 하나는 켬·끔, 같은 이름이 여럿이면 목록 */
  function value(l){
    var t=type(l[0]);
    if(t==='radio')return l.filter(function(x){return x.checked;}).map(function(x){return x.value;})[0]||'';
    if(t==='checkbox')return l.length>1?l.filter(function(x){return x.checked;}).map(function(x){return x.value;}):!!l[0].checked;
    if(l.length>1)return l.map(function(x){return x.value;});
    if(t==='select-multiple')return picked(l[0]);
    if(l[0].__kpAsk&&l[0].value==='')return l[0].__kpAsk.v;
    return String(l[0].value==null?'':l[0].value);
  }
  function changed(l){return l.some(function(x){return dirty(x)||!!x.__kpAsk&&x.value==='';});}
  function fields(els){
    var g=groups(els),v={};
    Object.keys(g).forEach(function(n){if(changed(g[n]))v[n]=value(g[n]);});
    return v;
  }
  /* 초안을 쓰기 시작한 처음 값(entry.base)이 지금 처음 값과 다른가 — 그새 서버 값이 바뀌었다 */
  function stale(entry,base){
    if(!entry||entry.base===undefined||entry.base===null)return false;
    var b=entry.base;
    if(typeof b!=='object'||!base||typeof base!=='object')return !same(b,base);
    return Object.keys(b).some(function(k){return !same(b[k],base[k]);});
  }

  /* ── 저장소 — 기기(localStorage)가 먼저, 못 쓰면 탭(sessionStorage). 탭에만 있으면 되살리기는 하되 남긴 것으로 치지 않는다: 창을 닫으면
     사라진다 ── */
  function store(k){try{return W[k]||null;}catch(e){return null;}}
  function pre(){return 'wd.draft:'+(W.WD_BASE||'')+':';}
  function prs(){return 'wd.draft.sent:'+(W.WD_BASE||'')+':';}
  function read(s,name){
    var raw=null;
    try{raw=s?s.getItem(pre()+name):null;}catch(e){raw=null;}
    return raw?unpack(raw,Date.now()):null;
  }
  function rm(s,k){try{if(s)s.removeItem(k);}catch(e){}}
  function get(name){return read(store('localStorage'),name)||read(store('sessionStorage'),name);}
  function onDevice(name){return !!read(store('localStorage'),name);}
  function keysOf(s,p){
    var out=[];
    try{for(var i=0;s&&i<s.length;i++){var k=s.key(i);if(k&&k.indexOf(p)===0)out.push(k);}}catch(e){}
    return out;
  }
  var used={};                              /* 이 문서가 쓰는 이름 — 수로 버릴 때 뺀다 */
  function sweep(){
    var s=store('localStorage'),mine=Object.keys(used);
    each(D.querySelectorAll('form[data-draft]'),function(f){mine.push(f.getAttribute('data-draft'));});
    var es=keysOf(s,pre()).map(function(k){try{return [k,s.getItem(k)];}catch(e){return [k,''];}});
    prune(es,Date.now(),mine.map(function(n){return pre()+n;})).forEach(function(k){rm(s,k);});
  }
  function empty(v){return v==null||v===''||(typeof v==='object'&&!Object.keys(v).length);}
  function tooBig(v){
    if(typeof v==='string')return v.length>BIG;
    return !!v&&typeof v==='object'&&Object.keys(v).some(function(k){return tooBig(v[k]);});
  }
  /* 빈 것을 적으면 지운다. 거짓이면 이 기기에 못 남겼다(너무 길거나 꽉 찼다) — 부르는 쪽은 나가기 전에 물어야 한다 */
  function set(name,v,base){
    if(empty(v)){del(name);return true;}
    if(tooBig(v))return false;
    used[name]=1;
    var ls=store('localStorage'),ss=store('sessionStorage'),k=pre()+name,old=get(name),kept=false,fresh=!read(ls,name);
    /* 쓴 때는 늘 앞으로 간다 — 보낸 글과 그새 고친 글을 이것으로 가른다(`accept`) */
    var raw=pack(v,Math.max(Date.now(),old?+old.at+1:0),base);
    try{if(ls){ls.setItem(k,raw);kept=true;}}catch(e){kept=false;}
    if(kept)rm(ss,k);
    else{
      /* 탭에라도 두고, 그랬으면 기기 쪽의 지난 글은 걷는다(읽기는 기기가 먼저라 옛 글이 이긴다) */
      try{if(ss){ss.setItem(k,raw);rm(ls,k);}}catch(e){}
    }
    if(kept&&fresh)sweep();
    follow(name);
    return kept;
  }
  function del(name){rm(store('localStorage'),pre()+name);rm(store('sessionStorage'),pre()+name);follow(name);}

  /* ── 폼 ── */
  var heard={},writing=null;                /* writing: 지금 스스로 적는 폼 — 제 글을 되받지 않는다 */
  /* 행 속 숨은 원본(`rowpanel.acts`)은 판과 시트가 베껴 가는 본이다 — 거기 되살리면 판의 Enter 가 보이지 않는 폼을 보낸다 */
  function template(f){return !!(f.closest&&f.closest('.rp-acts'));}
  function nameOf(f){return f.getAttribute('data-draft')||'';}
  function bind(form){
    if(!form||form.__kp||!nameOf(form))return;
    form.__kp={name:nameOf(form),seen:{},first:true,line:null,sent:null,gone:'',again:null};      /* sent: 낸 때의 초안(쓴 때). 0 은 초안 없이 냈다, null 은 낸 적 없다 */
    used[nameOf(form)]=1;
    each(form.elements,secret);             /* 「보기」를 누르기 전에 알아 둔다 */
    /* 브라우저도 뒤로·새로 고침에 칸의 글을 되살린다 — 끄지 않으면 받아진 글이 그 길로 돌아온다 */
    if(!form.hasAttribute('autocomplete'))form.setAttribute('autocomplete','off');
  }
  /* 처음 값 — 날짜와 시각 칸은 뺀다: 서버가 「오늘」을 넣어 두는 칸이라 날만 바뀌어도 달라진다 */
  function baseOf(l){
    if(/^(date|time|month|week|datetime-local)$/.test(type(l[0])))return undefined;
    return brief(l.map(function(x){
      if(tag(x)==='SELECT')return Array.prototype.filter.call(x.options,function(o){return o.defaultSelected;}).map(function(o){return o.value;}).join('\n');
      return /^(radio|checkbox)$/.test(type(x))?(x.defaultChecked?x.value:''):x.defaultValue;
    }).join('\n'));
  }
  /* 견주기만 하는 값이라 긴 글은 길이와 셈으로 줄인다 — 본문을 두 벌 적지 않는다 */
  function brief(t){
    if(t.length<=200)return t;
    for(var h=5381,i=0;i<t.length;i++)h=(h*33^t.charCodeAt(i))>>>0;
    return t.length+'#'+h.toString(36);
  }
  function bases(g){var b={};Object.keys(g).forEach(function(n){var x=baseOf(g[n]);if(x!==undefined)b[n]=x;});return b;}
  /* 값을 칸에 넣는다. 그 보기가 없어졌으면 두고 거짓이다. 체크 목록은 남은 보기만 켜고 거짓이다. 칸이 하나이던 때의 켬·끔은 여러 칸
     가운데 누구 것인지 몰라 아무 칸도 안 바꾼다 */
  function put(l,v){
    var t=type(l[0]);
    if(t==='radio'){
      if(v!==''&&!l.some(function(x){return x.value===v;}))return false;
      l.forEach(function(x){x.checked=x.value===v;});
    }else if(t==='checkbox'){
      if(l.length>1&&!Array.isArray(v))return false;
      l.forEach(function(x){x.checked=Array.isArray(v)?v.indexOf(x.value)>=0:!!v;});
    }else if(tag(l[0])==='SELECT'&&l.length===1){
      var want=Array.isArray(v)?v:[v],op=Array.prototype.slice.call(l[0].options);
      if(l[0].hasAttribute('data-draft-must')&&v){
        var hit=op.filter(function(o){return o.value===v;})[0];
        unask(l[0]);
        if(!hit||hit.disabled){ask(l[0],v);return true;}
      }
      if(!want.every(function(w){return op.some(function(o){return o.value===w;});}))return false;
      if(t==='select-multiple')op.forEach(function(o){o.selected=want.indexOf(o.value)>=0;});else l[0].value=v;
    }else if(l.length>1){
      if(!Array.isArray(v)||v.length!==l.length)return false;
      l.forEach(function(x,i){x.value=v[i];});
    }else l[0].value=v;
    return same(value(l),v);
  }
  function reset(l){
    l.forEach(function(x){
      if(tag(x)==='SELECT'){
        unask(x);
        var op=Array.prototype.slice.call(x.options),any=op.some(function(o){return o.defaultSelected;});
        op.forEach(function(o){o.selected=o.defaultSelected;});
        if(!any&&type(x)!=='select-multiple')x.selectedIndex=op.findIndex(function(o){return !o.disabled&&!(o.parentNode&&o.parentNode.tagName==='OPTGROUP'&&o.parentNode.disabled);});
      }else if(/^(radio|checkbox)$/.test(type(x)))x.checked=x.defaultChecked;
      else x.value=x.defaultValue;
    });
  }
  /* 저장된 글(e, 없으면 null)에 폼을 맞춘다. 화면의 글이 마지막으로 본 저장 글과 같으면 여기서 따로 쓴 것이 없으니 따르고, 다르면
     (적지 못한 글, 이 조각보다 먼저 친 글) 그대로 둔다 — 화면에 보이는 글을 말없이 바꾸지 않는다. 따로 쓴 것이 있으면 참 */
  function fill(form,e){
    var kp=form.__kp,g=groups(form.elements),v=e&&e.v&&typeof e.v==='object'?e.v:{},mine=false,shown=false,lost=false,still=false,left={};
    Object.keys(g).forEach(function(n){
      var l=g[n],cur=changed(l)?value(l):undefined;
      if(cur!==undefined&&!same(cur,v[n])&&!same(cur,kp.seen[n])){mine=true;left[n]=1;return;}
      if(has(v,n)){
        if(same(cur,v[n])){if(kp.first)shown=true;still=true;return;}      /* 이미 그 글이다 — 다시 넣으면 캐럿이 끝으로 튄다 */
        if(!put(l,v[n]))lost=true;
        if(changed(l))shown=true;           /* 고른 것 가운데 일부만 섰어도 되살린 것이다 — 줄이 없으면 사람이 안 고른 줄로 안다 */
      }
      else if(cur!==undefined)reset(l);
    });
    Object.keys(g).forEach(function(n){if(!has(left,n))raw(form,n,has(v,n)&&changed(g[n])?has(v,n+'_raw'):null);});
    kp.seen=v;kp.first=false;
    if(!e)letgo(kp);                        /* 다른 창이 보냈거나 버렸다 */
    if(e&&!kp.again&&!shown&&!still&&!mine&&!lost&&Object.keys(v).every(function(n){return has(g,n)||isRaw(g,n);})&&Object.keys(v).some(function(n){return has(g,n)&&baseOf(g[n])!==undefined;})){
      /* 처음 값이 이미 초안과 같다 — 남길 것이 없다(받아졌는데 그 답을 못 본 고치기 폼). 날짜뿐이면 날이 바뀐 것일 수 있어 둔다 */
      kp.seen={};del(kp.name);e=null;
    }
    var b=bases(g);
    if(e&&e.base&&typeof e.base==='object')Object.keys(e.base).forEach(function(n){if(!has(g,n))b[n]=e.base[n];});      /* 이 폼에 없는 칸은 견줄 것이 없다 */
    mark(form,shown?e:null,!!e&&!shown,stale(e,b));
    return mine;
  }
  function mark(form,e,keepLine,old){
    var kp=form.__kp;
    if(!e){if(!keepLine&&kp.line){kp.line.remove();kp.line=null;}return;}
    var ln=line(e.at,function(){clear(form);},old?'쓰는 사이 바뀌었다':'');
    if(kp.line&&kp.line.parentNode){
      if(kp.line.contains(D.activeElement))return;      /* 줄의 단추에 초점이 있다 — 갈면 초점이 사라진다 */
      kp.line.replaceWith(ln);
    }else form.insertBefore(ln,form.firstChild);
    kp.line=ln;
  }
  /* 같은 이름의 다른 폼들(이 문서)이 저장소를 따른다 */
  function follow(name){
    each(D.querySelectorAll('form[data-draft]'),function(f){
      if(!f.__kp||f.__kp.name!==name||f===writing)return;
      var e=get(name);
      /* 지워졌는데 여기 따로 쓴 글이 있으면 다시 적는다 — 그 글은 보낸 적도 버린 적도 없다 */
      if(fill(f,e)&&!e)write(f);
    });
  }
  /* 폼의 바뀐 칸을 적는다. 그대로면 쓴 때를 당기지 않는다 — 보낸 뒤 늦은 change 가 「그새 고친 글」로 읽히지 않게 */
  function write(form){
    var kp=form.__kp;if(!kp)return;
    each(form.elements,function(x){if(x.__kpAsk&&x.value!=='')unask(x);});      /* 다시 골랐다 */
    var cur=fields(form.elements),g=groups(form.elements),old=get(kp.name),v={},b={};
    if(kp.gone&&kp.gone===JSON.stringify(cur))return;      /* 받아진 글 그대로다 — 되살리지 않는다 */
    kp.gone='';
    /* 초안의 값 그대로인 칸은 처음 값과 같아졌어도 남긴다 — 서버의 처음 값이 따라온 것이다(내일로 고른 날짜). 사람이 되돌린 칸은
       초안의 값과 달라서 빠진다. 폼의 차례를 지켜야 아래의 「그대로면」이 맞는다 */
    Object.keys(g).forEach(function(n){
      if(has(cur,n))v[n]=cur[n];
      else if(kp.again&&kp.again[n]===1){if(!empty(value(g[n])))v[n]=value(g[n]);}      /* 고쳤다 되돌려도 아직 안 받아진 글이다 */
      else if(old&&has(old.v,n)&&same(old.v[n],value(g[n])))v[n]=old.v[n];
    });
    Object.keys(v).forEach(function(n){
      if(tooBig(v[n])){delete v[n];return;}
      /* 쓰기 시작한 때의 처음 값을 지킨다 — 이어 쓴다고 「쓰는 사이 바뀌었다」가 지워지지 않게 */
      var x=old&&has(old.v,n)&&has(old.base,n)?old.base[n]:kp.again&&has(kp.again,n)?undefined:baseOf(g[n]);
      if(x!==undefined)b[n]=x;
    });
    Object.keys(v).forEach(function(n){var r=rawOf(form,n);if(r&&!r.disabled)v[n+'_raw']='1';});
    if(old&&same(old.v,v)&&read(store('localStorage'),kp.name)){kp.seen=v;return;}
    var was=writing;writing=form;
    try{set(kp.name,v,b);}finally{writing=was;}
    kp.first=false;
    var now=get(kp.name);
    if(empty(v)||now&&same(now.v,v))kp.seen=v;      /* 못 적은 글은 본 것으로 치지 않는다 — 다른 창이 비울 때 함께 비워진다 */
    if(empty(v))mark(form,null);
  }
  /* 거절하며 다시 그린 폼 — 처음 값이 곧 친 글이다. 초안에 있던 칸(초안이 없으면 글이 든 글 칸)을 그 글로 다시 적는다. 처음 값은
     서버의 값이 아니니 `base` 로 적지 않고, 이 화면에 없는 칸의 글은 그대로 둔다 */
  function again(form,e){
    var kp=form.__kp,g=groups(form.elements),v={};
    kp.again={};kp.first=false;
    Object.keys(e&&e.v||{}).forEach(function(n){v[n]=e.v[n];});
    Object.keys(g).forEach(function(n){
      if(e?!has(e.v,n):tag(g[n][0])!=='TEXTAREA')return;
      kp.again[n]=1;
      if(empty(value(g[n])))delete v[n];else v[n]=value(g[n]);
    });
    if(!e||!same(e.v,v)){var was=writing;writing=form;try{set(kp.name,v,e?e.base:undefined);}finally{writing=was;}}
    kp.seen=v;
  }
  function restore(root){
    root=root||D;
    if(!root.querySelectorAll)return;
    var l=Array.prototype.slice.call(root.querySelectorAll('form[data-draft]'));
    if(root.matches&&root.matches('form[data-draft]'))l.unshift(root);
    l.forEach(function(f){
      if(template(f)||!nameOf(f))return;
      bind(f);
      var e=get(f.__kp.name);
      if(f.hasAttribute('data-draft-redrawn')&&!f.__kp.again){again(f,e);return;}
      if(e)fill(f,e);                       /* 저장된 것이 없으면 칸을 건드리지 않는다 — 화면이 미리 넣은 값일 수 있다 */
    });
  }
  /* 다시 그린 폼의 글이 받아졌거나 버려졌다 — 처음 값 그대로인 글을 더는 초안으로 적지 않는다. 이름은 남긴다: 그 처음 값은 여전히
     서버의 값이 아니라 `base` 가 못 되고, `restore` 가 이 폼을 또 `again` 하면 지운 글이 돌아온다 */
  function letgo(kp){if(kp.again)Object.keys(kp.again).forEach(function(n){kp.again[n]=0;});}
  function calm(form){var kp=form.__kp;kp.seen={};kp.sent=null;letgo(kp);mark(form,null);}
  function clear(form){
    var g=groups(form.elements),kp=form.__kp,first=null;
    Object.keys(g).forEach(function(n){if(!first&&changed(g[n]))first=g[n][0];reset(g[n]);raw(form,n,null);});
    var had=kp.line&&kp.line.contains(D.activeElement),was=writing;
    kp.gone='';calm(form);
    writing=form;try{del(kp.name);}finally{writing=was;}
    /* 누른 단추가 사라졌다 — 초점을 칸으로 옮긴다. 터치에서는 자판이 올라와 두지 않는다 */
    if(had&&first&&!(W.matchMedia&&W.matchMedia('(pointer:coarse)').matches))first.focus();
  }
  /* 보낸 때의 글(at)이 그대로일 때만 지운다 — 보내는 사이 고친 글은 새 글이다 */
  function accept(name,at){var e=get(name);if(e&&at!=null&&+e.at!==+at)return false;del(name);return true;}
  function done(form){
    if(!form)return;
    bind(form);
    var kp=form.__kp,was=writing,ok;if(!kp)return;
    writing=form;try{ok=accept(kp.name,kp.sent);}finally{writing=was;}
    if(!ok){kp.sent=null;letgo(kp);return;}      /* 보낸 글은 받아졌다 — 남은 것은 그새 고친 글뿐이다 */
    kp.gone=JSON.stringify(fields(form.elements));calm(form);
  }

  /* ── 받아짐 — 낸 문서가 `sessionStorage` 에 표지를 두고, 이 칸(iframe·창)의 다음 문서가 읽어 가른다. 이름마다 하나다: 한 탭의 칸들은
     탭 저장소를 함께 쓴다. 표지에 칸 표(`f`)를 적어 다른 칸의 문서가 남의 표지를 판정하지 않는다 ── */
  function frame(){
    try{var el=W.frameElement;if(!el)return 'top';return el.__wdKeep||(el.__wdKeep=Date.now().toString(36)+Math.random().toString(36).slice(2,8));}
    catch(e){return 'top';}
  }
  function here(){return W.location.pathname+W.location.search;}
  /* 이 칸의 표지를 모두 걷으며 fn(표지)을 부른다 */
  function slips(fn){
    var s=store('sessionStorage'),me=frame();
    keysOf(s,prs()).forEach(function(k){
      var m=null;
      try{m=JSON.parse(s.getItem(k));}catch(e){m=null;}
      if(m&&m.f!==me&&Date.now()-m.at<86400000)return;      /* 다른 칸의 것 — 그 칸이 사라졌으면 하루 뒤 걷는다 */
      rm(s,k);
      if(m&&m.f===me&&fn)fn(m);
    });
  }
  var SOON=2000;                            /* 낸 때와 새 문서의 이동이 시작된 때의 틈 — 답이 3초 늦어도 8~52ms 였다(부하 85, 맨 창과 셸 칸) */
  function settle(){
    var nav=null,ref='',t0=W.performance&&W.performance.timeOrigin;
    try{nav=W.performance.getEntriesByType('navigation')[0];}catch(e){nav=null;}
    try{var u=new URL(D.referrer);ref=u.origin===W.location.origin?u.pathname+u.search:'';}catch(e){ref='';}
    var sent=!!nav&&nav.redirectCount>0&&nav.type!=='back_forward'&&!away(W.location.href);
    /* 한참 뒤에 시작된 이동은 그 보내기가 아니다 — `submit` 없이 스크립트가 낸 폼이나 옮긴 주소다 */
    slips(function(m){if(sent&&m.from===ref&&!(t0-m.at>SOON))accept(m.name,m.d);});
  }
  function onSubmit(e){
    var f=e.target;
    if(!e.defaultPrevented&&f&&f.target!=='_blank')slips();      /* 이 문서는 이제 이 폼의 답으로 바뀐다 — 앞서 낸 글의 표지가 그 답을 제 것으로 읽지 않게 */
    if(!f||!f.matches||!f.matches('form[data-draft]')||template(f))return;
    bind(f);if(!f.__kp)return;
    write(f);                               /* 스크립트가 넣어 사건 없이 선 글까지 */
    var n=f.__kp.name,ent=get(n),k=prs()+n,s=store('sessionStorage');
    f.__kp.sent=ent?ent.at:0;
    rm(s,k);
    if(e.defaultPrevented||!ent||String(f.method).toLowerCase()!=='post')return;      /* 막은 스크립트가 `done` 을 부른다 */
    try{s.setItem(k,JSON.stringify({name:n,from:here(),at:Date.now(),d:ent.at,f:frame()}));}catch(x){}
    setTimeout(function(){if(e.defaultPrevented)rm(s,k);},0);      /* 우리보다 뒤에 단 손잡이가 막았다 */
  }

  /* ── 남긴 칸 ── */
  function own(root,ok){if(root)root.__kpOwn=!!ok;}
  function held(el){
    for(var n=el;n;n=n.parentNode)if(n.__kpOwn!==undefined)return n.__kpOwn;
    var f=el&&el.form;
    if(!f||!f.__kp||!ours(el))return false;
    var e=read(store('localStorage'),f.__kp.name);
    return !!e&&has(e.v,el.name)&&same(e.v[el.name],value(groups(f.elements)[el.name]));
  }
  function two(n){return (n<10?'0':'')+n;}
  function line(at,onClear,note){
    var p=D.createElement('p'),d=new Date(+at),b=D.createElement('button');
    p.className='kp-line';
    p.appendChild(D.createTextNode('이어 쓰는 중 · '+two(d.getMonth()+1)+'-'+two(d.getDate())+' '+two(d.getHours())+':'+two(d.getMinutes())+' · '+(note?note+' · ':'')));
    b.type='button';b.className='kp-x';b.textContent='비우기';
    b.addEventListener('click',function(e){
      e.preventDefault();e.stopPropagation();      /* 폰 시트와 판은 안의 단추 누름을 동작으로 읽어 닫힌다 */
      if(onClear)onClear();
    });
    p.appendChild(b);
    return p;
  }
  function on(name,fn){
    used[name]=1;(heard[name]=heard[name]||[]).push(fn);
    return function(){heard[name]=(heard[name]||[]).filter(function(x){return x!==fn;});};
  }
  function tell(name){
    follow(name);
    (heard[name]||[]).slice().forEach(function(fn){try{fn(get(name));}catch(e){if(W.console)console.warn('keep',e);}});
  }

  function names(p){return keysOf(store('localStorage'),pre()+p).map(function(k){return k.slice(pre().length);});}

  W.wdKeep={get:get,set:set,del:del,kept:onDevice,names:names,on:on,bind:bind,restore:restore,done:done,own:own,held:held,line:line,
            pure:{away:away,pack:pack,unpack:unpack,prune:prune,fields:fields,stale:stale,dirty:dirty}};

  function typed(e){
    var el=e.target,f=el&&el.form;
    if(!f||!f.matches||!f.matches('form[data-draft]')||template(f)||!ours(el))return;
    if(!f.__kp)restore(f);
    if(f.__kp)write(f);
  }
  /* 늦게 끼워진 조각의 폼 — 화면이 `restore` 를 안 불렀어도 치기 전에 되살린다(안 그러면 첫 글자가 초안을 덮는다) */
  W.addEventListener('focusin',function(e){
    var f=e.target&&e.target.form;
    if(!f||!f.matches||!f.matches('form[data-draft]'))return;
    if(!f.__kp)restore(f);else each(f.elements,secret);      /* 묶은 뒤 끼워진 비밀번호 칸 */
  });
  W.addEventListener('input',typed,true);
  W.addEventListener('change',typed,true);
  W.addEventListener('submit',onSubmit);
  W.addEventListener('reset',function(e){
    var f=e.target;
    if(e.defaultPrevented||!f||!f.__kp)return;
    setTimeout(function(){if(!e.defaultPrevented)clear(f);},0);      /* 칸은 사건이 다 돈 뒤 처음 값으로 간다 */
  });
  /* 보내기가 문서를 바꾸지 않고 끝났다(끊김·204) — 그 뒤 누른 링크가 돌려보내져도 받아짐으로 읽지 않는다 */
  W.addEventListener('click',function(e){
    var a=e.target&&e.target.closest&&e.target.closest('a[href]');
    if(!a||e.defaultPrevented||e.ctrlKey||e.metaKey||e.shiftKey||a.target==='_blank'||a.getAttribute('href').charAt(0)==='#')return;      /* 이 문서를 떠나지 않는다 */
    slips();
  });
  W.addEventListener('storage',function(e){
    var p=pre();
    if(e.key==null){each(D.querySelectorAll('form[data-draft]'),function(f){if(f.__kp)follow(f.__kp.name);});Object.keys(heard).forEach(tell);return;}
    if(e.key.indexOf(p)===0)tell(e.key.slice(p.length));
  });
  /* 뒤로가기 캐시에서 되살아났다 — 얼어 있는 동안 storage 사건을 못 받았다. 이 문서가 낸 글이 받아졌으면 칸이 비워진다 */
  W.addEventListener('pageshow',function(e){
    if(!e.persisted)return;
    slips();
    var names={};
    each(D.querySelectorAll('form[data-draft]'),function(f){if(f.__kp)names[f.__kp.name]=1;});
    Object.keys(heard).forEach(function(n){names[n]=1;});
    Object.keys(names).forEach(tell);
  });
  settle();
  function start(){sweep();restore(D);}
  if(D.readyState==='loading')D.addEventListener('DOMContentLoaded',start);else start();
})();
