/* 고객을 고르고 고치는 판의 몸통(이슈 #20796) — 고객 화면(`web/customer.js`)과 다른 화면의 「고객 고치기」(`web/cupick.js`)가 함께 싣는다. 판을 열고 닫기,
   화살표와 찾기, 보내기와 그 까닭이 여기다. 무엇을 여는지와 답이 온 뒤의 모습은 화면의 몫이다.
     P=wdCuPan({base():「…/customers/」, token(), row(단추): 그것이 든 줄, host(단추): 뜨는 판이 매달릴 자리(없으면 줄), press(누른 것): 판 안에서 누른 것,
       save(폼), hunt(글): 찾기 조각의 약속, gone(판): 판이 닫혔다, free(): 보낸 것이 끝났다, sent(): 적혔다, lost(): 적혔는지 모른다,
       hush(): 까닭을 걷는다, fail(줄,오류,앞말): 판 밖에 까닭을 세운다, keys: Enter 를 누른 채 있어도 한 번만 눌릴 자리})
     P.pan 선 판 `{btn,row,el,box|sheet,…}` · P.busy 보내는 중인 것 */
(function(){
  'use strict';
  var W=window,D=document,WAIT=60000;
  function one(s,r){return (r||D).querySelector(s);}
  function all(s,r){return [].slice.call((r||D).querySelectorAll(s));}
  function head(){                     /* 화면 위에 붙은 머리의 아래 끝 — 그 밑에 가린 줄은 읽던 줄이 아니다 */
    var t=one('.top'),b=t&&/fixed|sticky/.test(getComputedStyle(t).position)?t.getBoundingClientRect().bottom:0;
    return Math.max(0,b);
  }
  /* 폰은 셸의 상세 시트(`esqSheet` 가 끌어 닫기, 뒤로, Esc 를 맡는다), 그 밖은 줄 곁의 뜨는 판이다. 이름 폼은 바깥을 눌러도 닫히지 않는다 */
  function phone(){return !!(W.esqSheet&&W.esqFeel&&esqFeel.phone());}
  /* 관제소에 묻는 길은 모두 여기다. 글을 다 읽을 때까지 `WAIT` 를 넘기면 끊는다 — 매달린 요청 하나가 나머지를 막지 않게 */
  function ask(url,read,more){
    var stop=new AbortController(),t=setTimeout(function(){stop.abort();},WAIT);
    return fetch(url,Object.assign({credentials:'same-origin',cache:'no-store',signal:stop.signal},more)).then(read).finally(function(){clearTimeout(t);});
  }
  function plain(s){return s.normalize('NFKC').toLowerCase().replace(/\s/g,'');}
  function bad(text){var p=D.createElement('p'),i=D.createElement('span'),s=D.createElement('span');p.className='cu-bad';p.setAttribute('role','alert');
    i.className='msr';i.setAttribute('aria-hidden','true');i.textContent='warning';s.textContent=text;p.append(i,s);return p;}
  W.wdCuPan=function(o){
  var P={pan:null,busy:false},asked=0;
  /* 관제소의 조각 한 장 — `tail` 은 `/customers/` 뒤의 주소다 */
  function piece(tail){
    return ask(o.base()+tail,function(r){
      if(!r.ok||r.redirected)throw new Error('');
      return r.text();
    }).then(function(html){var el=D.createElement('div');el.className='cu-pan';el.innerHTML=html;return el;});
  }
  function show(btn,el,finger){
    shut();
    var form=one('[data-pm-name]',el),label=(one('h2',el)||btn).textContent,mine={btn:btn,row:o.row(btn),host:(o.host||o.row)(btn),el:el,stay:!!form,dirty:false,moved:{}};
    if(phone()){
      mine.sheet=true;
      if(!esqSheet.open(el.outerHTML,{label:label,from:btn,hold:finger,onClose:function(){gone(mine);}}))return;
      mine.el=one('.sheet .cu-pan',D);
    }else{
      mine.box=D.createElement('div');mine.box.className='cu-pop';mine.box.setAttribute('role','dialog');mine.box.setAttribute('aria-label',label);
      mine.box.appendChild(el);mine.box.addEventListener('keydown',keys);mine.host.appendChild(mine.box);
    }
    P.pan=mine;btn.setAttribute('aria-expanded','true');
    if(form)wdNameForm.ready(one('[data-pm-name]',mine.el));
    if(!mine.sheet){seatPop();enter();}
  }
  /* 아래가 좁고 위가 더 넓으면 위로 선다 */
  function seatPop(){
    var b=P.pan.box,r=P.pan.host.getBoundingClientRect(),low=W.innerHeight-r.bottom,up=r.top-head();
    b.classList.toggle('cu-up',b.offsetHeight+8>low&&up>low);
    b.style.maxHeight=Math.max(200,Math.min(480,Math.max(low,up)-12))+'px';
    b.scrollIntoView({block:'nearest',behavior:'instant'});
  }
  function enter(){(one('[data-cu-find],[name=name]',P.pan.el)||one('.cu-mi',P.pan.el)||P.pan.el).focus({preventScroll:true});}
  /* 판의 속만 간다 — 「다른 고객의 것이다」 */
  function step(el){
    if(P.pan.sheet){esqSheet.swap(el.outerHTML);P.pan.el=one('.sheet .cu-pan',D);}
    else{P.pan.el.replaceWith(el);P.pan.el=el;seatPop();}
    P.pan.stepped=true;enter();
  }
  function gone(p){
    p.btn.setAttribute('aria-expanded','false');
    if(P.pan===p)P.pan=null;
    o.gone(p);
  }
  function shut(back){
    if(!P.pan)return;
    var p=P.pan,on=D.activeElement;
    if(p.sheet){P.pan=null;gone(p);esqSheet.close();return;}
    p.box.remove();gone(p);
    if(back&&(p.box.contains(on)||D.activeElement===D.body))p.btn.focus({preventScroll:true});
  }
  /* 화살표는 줄 사이를 걷고, 고객 찾기 칸의 Enter 는 맨 위 고객이다. 판이 떠 있는 동안 화면의 글자 키는 쉰다 */
  function keys(e){
    if(!P.pan||e.ctrlKey||e.metaKey||e.altKey)return;
    if(e.key!=='Escape'&&e.key!=='Tab')e.stopPropagation();
    if(e.isComposing||e.keyCode===229)return;
    var rows=all('.cu-mi',P.pan.el).filter(function(x){return !x.hidden;}),i=rows.indexOf(D.activeElement),by1=e.key==='ArrowDown'?1:e.key==='ArrowUp'?-1:0;
    if(by1&&rows.length){
      e.preventDefault();rows[i<0?(by1>0?0:rows.length-1):(i+by1+rows.length)%rows.length].focus();
    }else if(e.key==='Enter'&&D.activeElement.matches('[data-cu-find]')){
      e.preventDefault();
      if(!e.repeat&&D.activeElement.value.trim()&&rows[0]&&rows[0].getAttribute('data-to')!=='0')rows[0].click();
    }else if(e.key==='Enter'&&e.repeat)e.preventDefault();      /* 판을 연 Enter 를 누른 채면 바로 골라진다 */
  }
  function filter(q){
    var left=0,want=plain(q.value),n;
    if(q.getAttribute('data-cu-find')==='name'){
      all('.cu-lst .cu-mi',P.pan.el).forEach(function(b){b.hidden=plain(b.lastElementChild.textContent).indexOf(want)<0;if(!b.hidden)left++;});
      one('[data-cu-nohit]',P.pan.el).hidden=left>0;return;
    }
    n=++asked;
    o.hunt(q.value.trim()).then(function(el){
      if(n===asked&&P.pan&&P.pan.el.contains(q)){one('[data-cu-hits]',P.pan.el).innerHTML=one('[data-cu-hits]',el).innerHTML;no(P.pan,'');}
    }).catch(function(){if(n===asked&&P.pan&&P.pan.el.contains(q))no(P.pan,'못 찾았다. 관제소가 답하지 않았다');});
  }


  /* ── 보내기 ── 거절은 누른 자리에 선다. 진 줄은 그대로다 */
  function send(tail,given){
    var b=new URLSearchParams(given);
    b.set('token',o.token());
    return ask(o.base()+tail,function(r){return r.json().then(function(j){return [r.ok&&j.ok,j];});},{method:'POST',body:b}).then(function(a){
      if(!a[0]&&!a[1].why&&!a[1].error)throw 0;
      return a;
    }).catch(function(){      /* 끊겼거나 까닭 없이 졌다 — 적혔을 수도 있다 */
      var e=new Error('관제소가 답하지 않았다');
      e.lost=true;o.lost();throw e;
    }).then(function(a){
      if(!a[0])throw new Error(a[1].why||a[1].error);
      o.sent();return a[1];
    });
  }
  /* 하나씩만 보낸다 — 두 번 눌러도 요청은 하나다. `b` 는 누른 것, `p` 는 그것이 든 판(없으면 null), `w` 는 줄. `f()` 가 약속을 낸다.
     지면 까닭은 그 판이 아직 서 있을 때만 판 안에, 아니면 줄 아래에 선다. `head` 는 줄 아래의 까닭 앞에 붙는 말이다 */
  function once(b,p,w,f,head){
    var marks=[b,one('.cu-row',w)].filter(Boolean);      /* 거르기의 「잇기」는 줄에 누르는 꼴이 없다 */
    function mark(on){marks.forEach(function(x){if(on)x.setAttribute('aria-busy','true');else x.removeAttribute('aria-busy');});}
    if(P.busy){if(P.busy!==(p||w)&&p)no(p,'앞에 누른 것의 답을 기다린다. 오면 다시 누른다');return;}
    P.busy=p||w;o.hush();mark(true);
    if(p)no(p,'');
    f().catch(function(e){
      if(p&&P.pan===p){no(p,e.message+(e.lost?'. 적혔는지 몰라 닫으면 새로 읽는다':''));return;}
      o.fail(w,e,head||'');
    }).finally(function(){P.busy=false;mark(false);o.free();});
  }
  /* 답이 온 지금 초점을 옮겨도 되나 — 누른 판이 서 있거나 손이 그 줄을 안 떠났다 */
  function here(p,w){var a=D.activeElement;return p&&P.pan===p||!P.pan&&(!a||a===D.body||w.contains(a));}
  /* 판 `at` 안의 까닭 */
  function no(at,text){
    var f=one('[data-pm-name]',at.el),old=one('.cu-pan>.cu-bad',at.el.parentNode),p;
    if(f){wdNameForm.no(f,text);return;}
    if(old)old.remove();
    if(!text)return;
    p=bad(text);one('.cu-shd',at.el).after(p);if(at.box)at.box.scrollIntoView({block:'nearest'});
  }

  D.addEventListener('click',function(e){
    var p=P.pan,t=p&&e.target.closest&&e.target.closest('[data-cu-do],[data-cu-fix],[data-pm-drop]');
    if(p&&p.box&&!p.stay&&!p.box.contains(e.target)&&!p.btn.contains(e.target)&&e.target.isConnected)shut();
    if(t&&P.pan&&p.el.contains(t))o.press(t);
  });
  D.addEventListener('input',function(e){if(P.pan&&e.target.matches('[data-cu-find]'))filter(e.target);});
  D.addEventListener('submit',function(e){if(P.pan&&e.target.matches('[data-pm-name]')){e.preventDefault();o.save(e.target);}});
  D.addEventListener('focusin',function(e){var p=P.pan;if(p&&p.box&&!p.stay&&!P.busy&&!p.box.contains(e.target)&&e.target!==p.btn)shut();});      /* Tab 으로 판을 나갔다 */
  /* 누른 채인 Enter 는 한 번이다 — 끝낸 줄에 선 되돌리기까지 누르지 않게 */
  W.addEventListener('keydown',function(e){if(e.key==='Enter'&&e.repeat&&e.target.matches&&e.target.matches(o.keys))e.preventDefault();},true);
  W.addEventListener('keydown',function(e){if(P.pan&&P.pan.box&&W._kb0&&_kb0.takeEsc(e))shut(true);},true);
  return Object.assign(P,{head:head,ask:ask,bad:bad,piece:piece,show:show,step:step,shut:shut,send:send,once:once,here:here,no:no});
  };
})();
