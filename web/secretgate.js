/* 비밀값으로 보여 막힌 사람이 보는 알림(이슈 #20765 설계 4.3) — `window.wdSecret`. 콘솔은 저장하지 않고 422 와 `secret_gate`(자리, 줄, 종류 — 값은 없다)를
   낸다. 이 파일이 그것을 읽어 알림을 띄우고, 「그대로」를 고르면 서버에 적은 뒤 같은 요청을 한 번 더 보낸다.

     answered(status, 글) → gate | null      422 답에서 `secret_gate` 를 꺼낸다(JSON, 또는 화면 속 `#wd-secret-gate`). 서버의 한 줄은 `gate.said`
     ask(gate, {verb, token, n}) → Promise<"allow" | "edit">      알림. `verb` 는 저장·보낸다·붙인다, `n` 은 함께 고른 파일 수. 겹치면 차례로 뜬다.
                    「그대로」는 `/secret/allow` 가 200 을 낸 뒤에 "allow" 다
     asking() → 알림이 떠 있나(차례를 기다리는 것까지). 답을 기다리는 화면은 그동안 제 시한을 세지 않는다
     check(url, body, wanted) → Promise<"ok" | "allow" | "edit">      보내기 전에 묻는다(`/secret/check`). 물을 글이 없거나 못 닿으면 "ok" — 서버의 문이 뒤에
                    있다. `wanted()` 가 거짓이면(묻는 동안 거둔 답) 알림을 띄우지 않고 "edit" 다

   나가는 길 셋을 여기서 받는다.
     ① `fetch` — 감싼다. 막히면 묻고, 「그대로」면 새 `signal` 로 다시 보낸 답을, 아니면 처음 422 를 부른 쪽에 준다. 부른 쪽은 그 답으로 제 실패 글 하나를
        낸다. 알림이 떠 있는 동안 부른 쪽의 시한이 지나도 「그대로」는 나간다.
     ② 화면째 보내는 폼 — 막힌 뒤에는 화면이 넘어가 고른 파일을 잃는다. 보내기 전에 `check` 로 묻고 같은 폼을 다시 낸다. 다시 내는 동안 폼에
        `__sgGo` 가 선다. 한 번 쓰는 표식을 지닌 제출 듣개(web/launch.js·web/fresh.js·web/req_card.js)는 그때 물러난다 — 처음 낸 때 이미 지나갔다.
     ③ `XMLHttpRequest` — 부르는 쪽이 `answered`·`ask` 를 직접 부른다(`web/decsend.js`·`web/sessionchat.js`·`issue_file_view.UPLOAD_JS`).

   셸 묶음이 없는 별도 창(`ui.mark_float`)은 꾸밈을 `window.wdSecretCss` 로 먼저 적는다. 그때 알림은 섀도 뿌리에 선다 — 그 문서의 꾸밈이 안 섞인다.

   걸린 값은 알림, 기록, 주소 어디에도 싣지 않는다. 셸 번들 앞쪽에 둔다 — 맨 위에 뜨는 층이라 Esc 를 먼저 받아야 한다. */
(function(){
  if(typeof window==='undefined'||window.wdSecret)return;
  var W=window,D=document,raw=W.fetch;
  var K={scan:16*1024*1024,wait:8000,fileWait:60000,settle:400,keep:540000};
  /* scan 은 서버가 훑는 상한(`secretgate.SCAN_MAX`), settle 은 뜨자마자의 누름을 안 받는 사이, keep 은 지나간 글을 다시 안 묻는 사이(서버의 승인 10분보다 짧다) */
  function each(l,fn){Array.prototype.forEach.call(l||[],fn);}
  function base(){return W.WD_BASE||'';}
  function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}

  /* ── 순수 함수 ── */
  function answered(status,text){
    if(status!==422)return null;
    var s=String(text||''),j=null,m;
    try{j=JSON.parse(s);}catch(e){
      m=/<[s]cript\b[^>]*\bid="wd-secret-gate"[^>]*>([\s\S]*?)<\/script>/.exec(s);      /* `[s]` — 별도 창은 이 파일을 글로 싣는다. 태그처럼 보이는 글자를 안 남긴다 */
      if(m)try{j=JSON.parse(m[1]);}catch(x){}
    }
    var g=j&&j.secret_gate;
    if(!g||!g.hits||!g.hits.length)return null;
    g.said=String(j.error||'');
    return g;
  }
  var DID={'저장':['저장하지 않았다','저장'],'보낸다':['보내지 않았다','보낸다'],'붙인다':['붙이지 않았다','붙인다']};
  function whole(h){return !h.line&&h.kind==='비밀 키';}
  /* 「비밀번호로」·「토큰으로」 — 받침이 없거나 ㄹ 이면 「로」 */
  function as(w){var c=(String(w).charCodeAt(String(w).length-1)-0xAC00)%28;return w+(c===0||c===8?'로':'으로');}
  function words(g,verb){
    var d=DID[verb]||DID['저장'],text=g.hits.filter(function(h){return !whole(h);}),file=text.length<g.hits.length;
    var why=(file?'비밀 키 파일'+(text.length?'과 ':'이라 '):'')+(text.length?as(text[0].kind)+' 보이는 글이 있어 ':'');
    return {title:why+d[0],edit:text.length?'고쳐 쓴다':'닫는다',allow:'비밀값이 아니다, 그대로 '+d[1],file:!text.length};
  }
  function spots(hits){
    var out=[];
    each(hits,function(h){var s=h.where+(h.line?' '+h.line+'번째 줄':'')+' · '+h.kind;if(out.indexOf(s)<0)out.push(s);});
    return out.length>3?out.slice(0,3).concat('외 '+(out.length-3)+'곳'):out;
  }
  /* 주소가 이 관제소의 것이면 접두를 뗀 길, 아니면 null */
  function pathOf(url){
    var u,b=base();
    try{u=new URL(String(url),location.href);}catch(e){return null;}
    if(u.origin!==location.origin)return null;
    return b&&u.pathname.indexOf(b+'/')===0?u.pathname.slice(b.length):u.pathname;
  }
  function verbOf(url){
    var p=pathOf(url)||'';
    return /\/(sessionchat|chat|talk|answers?|accept-proposals|here)(\/|$)/.test(p)?'보낸다':/\/files?$/.test(p)?'붙인다':'저장';
  }
  function nameOk(s){return /^[A-Z][A-Z0-9_]{0,39}$/.test(s);}
  /* 요청 본문의 칸 [[이름, 값]…] — 읽을 수 없는 꼴이면 빈 목록 */
  function pairs(body){
    var out=[];
    try{(typeof body==='string'?new URLSearchParams(body):body).forEach(function(v,k){out.push([k,v]);});}catch(e){}
    return out;
  }
  function isFile(v){return !!v&&typeof v==='object';}
  function tokenIn(ps){var t='';ps.forEach(function(p){if(p[0]==='token'&&!isFile(p[1]))t=p[1];});return t;}
  function picked(ps){return ps.filter(function(p){return isFile(p[1])&&(p[1].size||p[1].name);}).length;}

  /* ── 서버 ── */
  function token(){
    var a=D.querySelector('input[name=token]'),b=a?null:D.querySelector('[data-token]');
    return a?a.value||'':b?b.getAttribute('data-token')||'':'';
  }
  function form(url,o){
    return raw.call(W,base()+url,{method:'POST',credentials:'same-origin',cache:'no-store',
      headers:{'Content-Type':'application/x-www-form-urlencoded','Accept':'application/json'},body:String(new URLSearchParams(o))})
      .then(function(r){return r.text().then(function(t){var j=null;try{j=JSON.parse(t);}catch(e){}return {ok:r.status===200&&!!j,j:j||{},status:r.status};});},
            function(){return {ok:false,j:{error:'연결이 끊겼다. 다시 누른다'}};});
  }

  /* ── 알림 ── */
  var line=Promise.resolve(),up=null,open=0;      /* 떠 있는 알림. 둘이 함께 막히면 앞의 것이 끝난 뒤에 다음 것이 뜬다 */
  function ask(gate,o){
    var p=line.then(function(){return o&&o.wanted&&!o.wanted()?'edit':new Promise(function(res){show(gate,o||{},res);});});
    open++;
    line=p.then(function(){open--;},function(){open--;});
    return p;
  }
  /* 알림이 뜨기 앞의 자리 — 보내는 동안 잠긴 단추는 포커스를 잃어 마지막에 있던 자리를 기억해 둔다. 아직 잠겨 있으면 그 폼의 글 칸으로 돌아간다 */
  var last=null;
  D.addEventListener('focusin',function(e){if(!up)last=e.target;},true);
  function opener(){var a=D.activeElement;return a&&a!==D.body&&a!==D.documentElement?a:last&&last.isConnected?last:null;}
  /* 앱과 폰은 새 창이 화면을 덮거나 막힌다 — 창을 바로 열지 않고 누를 링크를 보인다 */
  function handheld(){
    var F=W.esqFeel,c=D.documentElement&&D.documentElement.classList;
    return !!(F&&F.phone&&F.phone())||!!(c&&c.contains&&c.contains('wd-app'));
  }
  var HTML='<div class="sg-in"><h2 id="sg-t" data-sg="title"></h2><ul id="sg-hits" data-sg="hits"></ul>'
    +'<p class="sg-m" data-sg="rest" hidden></p><p data-sg="why" hidden></p><p class="sg-err" data-sg="err" role="alert" hidden></p><div class="sg-row">'
    +'<div class="sg-put" data-sg="put"><label for="sg-name">세션에 넘길 이름</label>'
    +'<input id="sg-name" data-sg="name" type="text" maxlength="40" autocapitalize="characters" autocomplete="off" spellcheck="false" enterkeyhint="go">'
    +'<button type="button" class="btn" data-sg="make">비밀값 화면에서 넣기</button></div>'
    +'<a class="btn" data-sg="link" target="_blank" hidden>값 넣는 화면 열기</a>'
    +'<button type="button" class="btn ghost" data-sg="edit"></button><button type="button" class="btn ghost sg-go" data-sg="allow"></button></div></div>';
  /* 알림을 세우고 걷을 것을 돌려준다 — 별도 창은 섀도 뿌리. 이름 칸에 치는 글자가 그 창의 단축키로 새지 않게 여기서 멈춘다 */
  function seat(d){
    var css=W.wdSecretCss,h,w,s;
    if(!css){D.body.appendChild(d);return d;}
    h=D.createElement('div');w=D.createElement('div');s=D.createElement('style');
    h.setAttribute('data-secgate','');h.style.cssText='all:initial!important;display:contents!important';
    w.className='sg';w.setAttribute('data-scheme',D.documentElement.getAttribute('data-scheme')||(W.matchMedia('(prefers-color-scheme:dark)').matches?'dark':'light'));
    w.addEventListener('keydown',function(e){if(e.key!=='Escape')e.stopPropagation();});
    s.textContent=css;w.appendChild(d);h.attachShadow({mode:'open'}).append(s,w);D.documentElement.appendChild(h);
    return h;
  }
  function show(gate,o,res){
    var root,d=D.createElement('dialog'),w=words(gate,o.verb),from=opener(),at=Date.now(),done=false,busy=false;
    function q(k){return d.querySelector('[data-sg='+k+']');}
    function put(k,t){q(k).textContent=t;q(k).hidden=!t;}
    d.className='secgate';
    d.setAttribute('role','alertdialog');d.setAttribute('aria-labelledby','sg-t');d.setAttribute('aria-describedby','sg-hits');d.setAttribute('tabindex','-1');
    d.innerHTML=HTML;
    q('title').textContent=w.title;q('edit').textContent=w.edit;q('allow').textContent=w.allow;
    q('hits').innerHTML=spots(gate.hits).map(function(s){return '<li>'+esc(s)+'</li>';}).join('');
    put('rest',w.file&&o.n>1?'함께 고른 파일도 '+(DID[o.verb]||DID['저장'])[0]+'. 고른 파일은 그대로 있다.':'');
    var make=gate.can==='make'&&!!gate.issue;
    q('put').hidden=!make;q('name').value=gate.name||'';
    put('why',make?'':gate.why||'');put('err','');q('link').hidden=true;

    function lock(on){busy=on;each(['make','edit','allow'],function(k){q(k).disabled=on;});}
    function say(t){put('err',t);}
    /* 어떤 길로 닫혀도 답은 하나다. 폰은 알림이 쌓은 기록 칸을 걷은 뒤에 답한다 — 걷는 중에 화면을 옮기면 되감기가 그것을 되돌린다 */
    function end(how){
      if(done)return;
      done=true;up=null;
      if(d.open)d.close();
      if(W._kb0&&W._kb0.giveBack)W._kb0.giveBack(d,from&&!from.disabled?from:null,from&&from.form?Array.prototype.filter.call(from.form.elements,typed)[0]:null);
      root.remove();
      if(W.wdBack&&W.wdBack.after)W.wdBack.after(function(){res(how);});else res(how);
    }
    function on(k,fn){q(k).addEventListener('click',function(e){if(busy||Date.now()-at<K.settle){e.preventDefault();return;}fn(e);});}
    function key(){return o.token||token();}
    function make1(){
      var n=q('name').value.trim();
      q('name').removeAttribute('aria-invalid');say('');
      if(!nameOk(n)){q('name').setAttribute('aria-invalid','true');say('이름은 영문 대문자로 시작하고 대문자, 숫자, 밑줄만 쓴다(40자까지)');q('name').focus();return;}
      lock(true);
      form('/secret/make',{token:key(),issue:gate.issue,name:n}).then(function(r){
        if(done)return;
        lock(false);
        if(!r.ok||!r.j.url){say(r.j.error||'값 넣는 화면을 만들지 못했다('+r.status+')');return;}
        /* 새 창이다 — 친 글이 이 화면에 남아야 한다 */
        if(!handheld()&&W.open(r.j.url,'_blank','popup,width=560,height=760')){end('edit');return;}
        q('link').setAttribute('href',r.j.url);q('link').hidden=false;q('put').hidden=true;q('link').focus();
      });
    }
    on('make',make1);
    q('name').addEventListener('keydown',function(e){if(e.key==='Enter'&&!e.isComposing&&!busy){e.preventDefault();make1();}});
    /* 폰 껍데기는 이 링크를 새 단계로 연다 — 알림의 기록 칸을 먼저 걷고 연다 */
    on('link',function(e){
      var u=q('link').getAttribute('href');
      e.preventDefault();end('edit');
      if(W.wdBack&&W.wdBack.after)W.wdBack.after(function(){W.open(u,'_blank');});else W.open(u,'_blank');
    });
    on('edit',function(){end('edit');});
    on('allow',function(){
      lock(true);say('');
      form('/secret/allow',{token:key(),sum:gate.sum}).then(function(r){
        if(done)return;
        lock(false);
        if(r.ok)end('allow');else say(r.j.error||'넘기지 못했다('+r.status+')');
      });
    });
    d.addEventListener('click',function(e){if(e.target===d&&!busy&&Date.now()-at>=K.settle)end('edit');});      /* 막을 누르면 닫힌다 */
    d.addEventListener('cancel',function(e){e.preventDefault();end('edit');});
    d.addEventListener('close',function(){end('edit');});
    root=seat(d);
    up={end:end};
    d.showModal();if(W.wdBack)W.wdBack.modal(d);      /* 폰의 뒤로는 이 알림만 닫는다 */
    d.focus();      /* 단추에 두지 않는다 — 보내려고 누르던 Enter 가 알림을 닫는다 */
  }
  W.addEventListener('keydown',function(e){
    if(e.key!=='Escape'||!up)return;
    if(!W._kb0){e.preventDefault();e.stopImmediatePropagation();up.end('edit');}      /* 별도 창 — 뒤의 마킹 칸과 묻기 판이 같은 Esc 를 받지 않게 */
    else if(W._kb0.takeEsc(e))up.end('edit');      /* 포커스는 `end` 가 `giveBack` 으로 돌린다 */
  },true);

  /* ── 보내기 전에 묻기 ── */
  /* 큰 파일은 서버가 읽는 만큼만 보낸다 — 두 번 올리는 시간을 줄인다. 한 바이트를 더 실어야 서버가 「잘린 글」로 읽는 것이 진짜 보낼 때와 같다 */
  function trimmed(body,ps){
    if(!ps.some(function(p){return isFile(p[1])&&p[1].size>K.scan;}))return body;
    var fd=new FormData();
    ps.forEach(function(p){
      if(isFile(p[1]))fd.append(p[0],p[1].size>K.scan?p[1].slice(0,K.scan+1,p[1].type):p[1],p[1].name);else fd.append(p[0],p[1]);
    });
    return fd;
  }
  function check(url,body,wanted){
    var ps=pairs(body),n=picked(ps),path=pathOf(url);
    if(path===null||!(n||ps.some(function(p){return p[0]!=='token'&&!isFile(p[1])&&/\S/.test(p[1]);})))return Promise.resolve('ok');
    var ac=W.AbortController||typeof AbortController!=='undefined'?new AbortController():null,h={'Accept':'application/json'};
    var stop=ac?setTimeout(function(){ac.abort();},n?K.fileWait:K.wait):0;
    if(typeof body==='string')h['Content-Type']='application/x-www-form-urlencoded';
    return raw.call(W,base()+'/secret/check?for='+encodeURIComponent(url),{method:'POST',credentials:'same-origin',cache:'no-store',headers:h,
      body:trimmed(body,ps),signal:ac?ac.signal:undefined})
      .then(function(r){return r.text().then(function(t){return r.status===422?t:'';});}).then(function(t){
        clearTimeout(stop);
        var g=answered(t?422:0,t);
        return g?ask(g,{verb:verbOf(url),token:tokenIn(ps),n:n,wanted:wanted}):'ok';
      },function(){clearTimeout(stop);return 'ok';});
  }

  /* ── ① fetch ── */
  /* `fmt=json` 으로 부르고 `Accept` 를 안 실은 화면은 화면 한 장을 받아 까닭을 못 읽는다(「응답 422」). 그런 부름에는 같은 422 를 그 화면들이 읽는 JSON 꼴로 준다 */
  function asJson(ps){return ps.some(function(p){return p[0]==='fmt'&&p[1]==='json';});}
  function refusal(g){
    return new Response(JSON.stringify({ok:false,error:g.said,said:g.said,why:g.said,secret_gate:g}),{status:422,headers:{'Content-Type':'application/json'}});
  }
  /* 처음 422 를 부른 쪽에 — 받아 둔 글로 새로 짓는다. 알림이 떠 있는 동안 부른 쪽의 시한이 지나면 처음 답의 본문은 못 읽는다 */
  function told(r,t,g,ps){return asJson(ps)?refusal(g):new Response(t,{status:422,headers:r.headers});}
  function wrap(){
    var f=W.fetch;
    if(typeof f!=='function'||f.wdSecret)return false;
    var g=function(input,init){
      var req=typeof Request==='function'&&input instanceof Request?input:null;
      var how=String((init&&init.method)||(req&&req.method)||'GET').toUpperCase(),url=req?req.url:String(input);
      if(how==='GET'||how==='HEAD'||pathOf(url)===null)return f.apply(W,arguments);
      var copy=req?req.clone():null;      /* 본문은 한 번 보내면 다시 못 읽는다 */
      return f.apply(W,arguments).then(function(r){
        if(r.status!==422)return r;
        return r.clone().text().then(function(t){
          var gate=answered(422,t),ps,tk;
          if(!gate)return r;
          ps=pairs(init&&init.body);tk=tokenIn(ps);
          try{tk=tk||new Headers((init&&init.headers)||(req&&req.headers)).get('X-Watchdog-Token')||'';}catch(e){}
          return (tk||!copy?Promise.resolve(tk):copy.clone().text().then(function(b){return tokenIn(pairs(b));},function(){return '';})).then(function(k){
            return ask(gate,{verb:verbOf(url),token:k,n:picked(ps)});
          }).then(function(a){
            if(a!=='allow')return told(r,t,gate,ps);
            var fresh={signal:new AbortController().signal};
            return f.call(W,copy?new Request(copy,fresh):input,Object.assign({},init,fresh)).then(function(z){      /* 또 막혔다(그새 관제소가 다시 떴다) — 다시 묻지 않고 까닭만 준다 */
              return z.status===422&&asJson(ps)?z.clone().text().then(function(y){var g2=answered(422,y);return g2?told(z,y,g2,ps):z;}):z;
            });
          });
        },function(){return r;});
      });
    };
    g.wdSecret=true;
    W.fetch=g;
    return true;
  }
  wrap();

  /* ── ② 화면째 보내는 폼 ── */
  var TYPED=/^(|text|search|url|email|tel)$/;
  function typed(el){
    if(!el.name||el.name==='token'||el.disabled)return false;
    var t=String(el.tagName).toUpperCase(),k=String(el.type||'').toLowerCase();
    if(t==='INPUT'&&k==='file')return !!(el.files&&el.files.length);
    return (t==='TEXTAREA'||(t==='INPUT'&&TYPED.test(k)))&&/\S/.test(el.value||'');
  }
  function to(f,b){return (b&&b.getAttribute&&b.getAttribute('formaction'))||f.getAttribute('action')||location.href;}
  /* 물을 폼인가 — 비밀값 화면(`/secret/…`)과 설정(`/settings/…`)의 값은 다른 길로 보내 보지 않는다. 서버도 그 길은 훑지 않는다(`secretgate.ROUTES`) */
  function asks(f,b){
    var p,how=String((b&&b.getAttribute&&b.getAttribute('formmethod'))||f.getAttribute('method')||(typeof f.method==='string'?f.method:'')).toLowerCase(),t=f.getAttribute('target');
    if(how!=='post'||(t&&t!=='_self'))return false;
    p=pathOf(to(f,b));
    return p!==null&&!/^\/(secret|login|settings)(\/|$)/.test(p)&&Array.prototype.some.call(f.elements||[],typed);
  }
  /* 사람이 한 번 낸 것은 한 번만 묻는다. 우리가 다시 낸 폼을 다른 듣개가 막고 또 내거나, 서버의 답을 보고 화면째 다시 내면 그 제출이 새 제출처럼
     온다. 주소마다 마지막 물음(`rounds`)을 두고, 그 뒤로 사람 손(`hand`)이 없었으면 같은 제출로 본다 — 지나간 것은 묻지 않고 보내고(서버의 문이
     뒤에 있다) 「고쳐 쓴다」로 닫은 것은 막는다. 손이 있었어도 지나간 글 그대로면(확인 창을 거쳐 다시 낸 것) 묻지 않는다 */
  var hand=0,rounds={};
  ['pointerdown','keydown','input','click'].forEach(function(t){W.addEventListener(t,function(e){if(e.isTrusted!==false)hand++;},true);});
  function sign(fd){return JSON.stringify(pairs(fd).map(function(p){var v=p[1];return isFile(v)?[p[0],v.name,v.size,v.lastModified]:p;}));}
  function onSubmit(e){
    var f=e.target,b=e.submitter||null,fd,s,p,r;
    if(e.defaultPrevented||!f||f.__sgGo||!asks(f,b))return;
    p=pathOf(to(f,b));r=rounds[p];
    if(r&&!r.how){e.preventDefault();return;}      /* 묻는 동안의 둘째 누름 */
    if(r&&r.hand===hand){if(r.how==='edit')e.preventDefault();return;}
    try{fd=new FormData(f);if(b&&b.name)fd.append(b.name,b.value);s=sign(fd);}catch(x){return;}
    if(r&&r.how!=='edit'&&r.sign===s&&Date.now()-r.at<K.keep)return;
    e.preventDefault();
    r=rounds[p]={sign:s,how:''};
    if(b){b.disabled=true;b.setAttribute('aria-busy','true');}      /* 파일이 크면 묻는 데도 몇 초가 든다 */
    check(to(f,b),fd).then(function(a){
      r.how=a;r.hand=hand;r.at=Date.now();
      if(b){b.disabled=false;b.removeAttribute('aria-busy');}
      if(a!=='edit')again(f,b);
    });
  }
  /* 처음 누른 그대로 다시 낸다. 폼의 `onsubmit` 확인 물음에는 이미 답했다 */
  function again(f,b){
    var was=f.onsubmit;
    if(f.isConnected===false){f.hidden=true;D.body.appendChild(f);}
    f.__sgGo=true;f.onsubmit=null;
    try{f.requestSubmit(b&&b.form===f&&b.isConnected&&!b.disabled?b:undefined);}
    finally{f.__sgGo=false;f.onsubmit=was;}
  }
  /* 문서 듣개의 맨 끝에 선다 — 화면 스크립트가 받은 폼은 ① 이 맡고, 창에서 듣는 것(남긴 글 지우기, 들고 있던 답 내보내기)은 진짜 나갈 때만 돌아야 한다 */
  W.addEventListener('submit',function(){D.removeEventListener('submit',onSubmit);D.addEventListener('submit',onSubmit);},true);

  W.wdSecret={answered:answered,ask:ask,check:check,asking:function(){return open>0;},
              pure:{words:words,spots:spots,verbOf:verbOf,nameOk:nameOk,wrap:wrap,K:K}};
})();
