/* 아이디어 통화를 거는 자리와, 통화가 끊길 때 묻는 작은 창(이슈 #20896, 시안 decisions.md 3·3.1·5.3절). `call.js` 와 한 자산이라 문서마다 실린다.
   거는 길은 모두 `WDCallIdea(over)`(web/call.js) 하나를 지난다 — 여기는 누름을 받고, 그것이 `'busy'` 라고 하면 창을 세운다.
     - `[data-idea-call]` 누름: 폰과 데스크톱의 ＋ 칸(`ui.fab_html`), 「아이디어」 목록의 단추(plugins/meetings/thoughts_page.py)
     - Shift+C: 글 칸 밖이면 어느 화면에서나. 물리 자리(`code`)로 읽어 한글 자판에서도 먹는다. 화면마다의 `c` 보다 먼저 받게 창의 잡기 단계다. 껍데기 문서는
       키를 앞 칸에 넘기지 않으므로(web/desk.js) 여기서 바로 받는다. 단축키를 끄면 쉰다
   글쇠는 아이디어를 담는 자리(`idea_call` 제공자)가 있는 관제소에서만 산다 — 서버가 통화 스타일의 link 태그에 `data-idea-on` 을 단다(`ui.call_tag`).

   `window.wdCallDial` = {
     dial(온 자리)        누름 안에서 부른다. 아이디어 통화 중이면 그 통화, 이슈 통화 중이면 창, 아니면 건다
     ask(무엇, 온 자리, 하기)  걸려는 것(`'idea'`·`'issue'`, 남긴 글로 거는 `'from'`)이 하던 통화를 끊으면 창을 세우고 참. 「끝내고 새로 걸기」에서만 `하기()` 를 부른다. 안 끊기면
                          거짓이고 아무것도 안 한다. 끝낸 뒤 10초에는 안 묻는다 — 그 통화는 이미 끝났다
   } */
(function(){
  if(window.wdCallDial)return;
  var GUARD=400;      /* ＋ 의 칸을 두 번 누른 것이 그 자리에 선 단추를 누르지 않게 */

  /* ── 순수 판단 ── */
  /* 하려는 통화 `want`('idea'|'issue'|'from')가 하던 통화를 끊나 → 'idea'·'sec'·'issue'(하던 것)·''. 이슈에서 이슈로 거는 것은 묻지 않는다. 남긴 글로 거는 것(`from`)은
     늘 새 통화라 아이디어 통화 중에도 묻는다 */
  function kind(st,want,sec){
    if(!st||!st.on)return '';
    if(st.idea)return want!=='idea'&&st.s!=='park'&&st.s!=='ending'?'idea':'';
    return want!=='issue'?sec?'sec':'issue':'';
  }
  function words(k,st){
    if(k==='idea')return {b:'아이디어 통화 중이다',s:st.keep?'끝내면 말한 것은 남겨 둔다':'끝내면 말한 것은 정리해 남긴다',a:['하던 통화 열기','끝내고 새로 걸기']};
    return {b:k==='sec'?'조수와 통화 중이다':'#'+st.iid+' 통화 중이다',s:st.n_hand?'끝내도 맡긴 일은 계속된다':'통화는 한 번에 하나만 한다',a:['그 통화 열기','끝내고 새로 걸기']};
  }
  /* Shift+C 인가 — o 는 {edit 글 칸인가} */
  function hit(e,o){
    return e.code==='KeyC'&&!!e.shiftKey&&!e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.isComposing&&!e.defaultPrevented&&!o.edit;
  }
  window.wdCallDial={pure:{kind:kind,words:words,hit:hit}};
  if(typeof document==='undefined'||!document.addEventListener)return;

  function top(){return window.WDCallTop?window.WDCallTop():null;}
  function past(fn){if(window.wdBack)window.wdBack.after(fn);else fn();}

  /* ── 작은 창 ── */
  var dlg=null,from=null,run=null,at=0;
  function shut(){
    if(!dlg||!dlg.open)return;
    dlg.close();run=null;
    if(window._kb0){window._kb0.giveBack(dlg,from,document.getElementById('fabtog'));return;}
    if(from&&from.isConnected&&from.getClientRects().length)from.focus({preventScroll:true});      /* 껍데기 문서에는 키 바탕이 없다 */
  }
  /* 하던 통화로 — 그 통화의 대화가 바로 이 화면이면 다시 읽지 않고 통화 줄에 초점만 준다 */
  function open(st){
    var t=document.querySelector('#sessionchat.talk[data-iid="'+st.iid+'"]'),r=!st.idea&&t&&t.getClientRects().length&&t.querySelector('.tk-call');
    if(r)r.focus({preventScroll:true});
    else if(st.idea)window.WDCallIdea();
    else window.WDCallGo(/*app*/'/issues/'+st.iid+'/talk');
  }
  function build(){
    dlg=document.createElement('dialog');dlg.className='cask';
    dlg.setAttribute('role','alertdialog');dlg.setAttribute('aria-labelledby','cask-t');dlg.setAttribute('aria-describedby','cask-s');
    dlg.innerHTML='<div class="cask-in"><h2 id="cask-t"></h2><p id="cask-s"></p><div class="cask-bt"><button type="button" class="pri"></button><button type="button"></button></div></div>';
    dlg.addEventListener('cancel',function(e){e.preventDefault();shut();});
    dlg.addEventListener('click',function(e){
      var b=e.target.closest('button'),fn=run,st=top()&&top().state();
      if(e.detail&&Date.now()-at<GUARD)return;
      if(e.target===dlg){shut();return;}
      if(!b)return;
      shut();
      /* 창이 쌓은 기록 칸을 걷은 뒤에 간다 — 걷는 중에 가면 되감기가 새 이동을 되돌린다 */
      past(b.classList.contains('pri')?function(){if(st&&st.on)open(st);}:fn||function(){});
    });
    document.body.appendChild(dlg);
  }
  function write(k,st){
    var w=words(k,st),b=dlg.querySelectorAll('button');
    dlg.querySelector('h2').textContent=w.b;dlg.querySelector('p').textContent=w.s;b[0].textContent=w.a[0];b[1].textContent=w.a[1];
  }
  function ask(want,el,fn){
    var W=top(),st=W&&W.state(),B=window.wdCallBar,k=kind(st,want,B&&B.sec&&B.sec(st));
    if(!k)return false;
    if(!dlg)build();
    from=el||document.activeElement;run=fn;at=Date.now();
    write(k,st);
    /* 조수의 통화인가는 관제소만 안다 — 통화 띠가 이미 물어 두었고, 막 실린 문서면 답이 온 뒤에 고쳐 적는다 */
    if(k==='issue'&&B&&B.know)B.know(st,function(sec){if(sec&&dlg.open&&run===fn)write('sec',st);});
    if(!dlg.open){dlg.showModal();if(window.wdBack)window.wdBack.modal(dlg);}
    dlg.querySelector('button').focus();
    return true;
  }

  /* ── 누름과 글쇠 ── */
  function dial(el){
    if(window.WDCallIdea()==='busy')ask('idea',el,function(){window.WDCallIdea(true);});
  }
  window.wdCallDial.dial=dial;
  window.wdCallDial.ask=ask;
  document.addEventListener('click',function(e){
    var b=e.target&&e.target.closest?e.target.closest('[data-idea-call]'):null,t;
    if(!b||e.defaultPrevented)return;
    e.preventDefault();
    t=b.closest('.fab')&&document.getElementById('fabtog');
    if(t&&t.checked)t.checked=false;                       /* 데스크톱의 ＋ 는 칸을 눌러도 스스로 안 닫힌다. 폰은 web/fab.js 가 이미 닫았다 */
    dial(t||b);
  });

  /* 단축키를 켰나 — 키 층이 산 문서의 표지(`html.hkon`). 껍데기 문서에는 키 층이 없어 앞 칸에 묻고, 앞 칸이 없으면 켠 것으로 본다 */
  function keys(){
    var w=window.WDCallFront&&window.WDCallFront();
    if(window.wdDesk&&window.wdDesk.front||window.wdStageShell)return !w||w.document.documentElement.classList.contains('hkon');
    return document.documentElement.classList.contains('hkon');
  }
  function edit(t){
    if(window._kb0&&window._kb0.isEdit)return window._kb0.isEdit(t);
    return !!(t&&t.closest&&t.closest('input:not([type=checkbox]):not([type=radio]),textarea,select,[contenteditable]'));
  }
  if(document.querySelector('link[data-idea-on]'))window.addEventListener('keydown',function(e){
    var b=document.body,r=document.documentElement;
    if(!b||!hit(e,{edit:edit(e.target)})||!keys())return;
    /* 창이나 검색이 떠 있거나 다른 키를 기다리는 동안은 그쪽 것이다 */
    if(document.querySelector('dialog[open]')||b.classList.contains('hk-g')||b.classList.contains('hinting')||r.classList.contains('sw-open'))return;
    e.preventDefault();e.stopImmediatePropagation();
    if(!e.repeat)dial(document.activeElement);
  },true);
})();
