(function(){
  /* 대화 면을 보는 동안 폰 화면이 저절로 꺼지지 않게 한다(이슈 #20125) — `talkview` 페이지가 `TALKDRAWER_JS` 뒤에 인라인으로 싣는다.
     브라우저의 화면 꺼짐 막기(Screen Wake Lock)를 잡고, ＋ 서랍 「화면 켜 두기」 칸(`data-d=wake`)이 켜고 끈다. 기본은 켜짐이고 기억은
     기기에 한 값(`localStorage` `talk:wake`, `talk:fz` 와 같은 꼴 — 끈 것만 '0')이다.

     잡는 때는 손가락 폰이고, 켜 두었고, 문서가 보이고, 떠나지 않았을 때다. 손가락 폰만인 까닭: 좁은 데스크톱 창도 서랍이 서지만 거기서
     잡으면 컴퓨터의 화면 잠금이 안 걸린다 — 칸도 숨긴다. 앱을 내리면 브라우저가 스스로 풀고, 다시 보일 때 다시 잡는다. 떠날 때
     (`pagehide`) 손으로 푸는 까닭: 뒤로 가기 캐시에 든 문서는 죽지 않는다.

     칸은 원하는 값이 아니라 지금 실제로 잡혔는지를 말한다. 배터리 절약 등으로 거절되면 「기기가 막음」이고, 그동안 화면을 누를 때마다
     한 번 다시 청한다(누름 안에서만 받는 브라우저가 있다). 스스로 되풀이해 청하지는 않는다.

     다른 모듈은 `root.tkWake.hold(on, who)` 로 잠시 잡는다(음성 메시지 녹음 `rec`, 음성 대화 `voice`, 이슈 #20347·#20349) — 사람이 꺼 두었어도
     잡고, 잡은 이름이 모두 놓으면 사람이 정한 값으로 돌아간다. 이름을 안 대면 빈 이름 한 몫이다. 저장한 값은 안 바뀐다. */
  var KEY = 'talk:wake', PHONE = '(max-width:1179px) and (pointer:coarse)';
  var T = {on: '켜짐', off: '꺼짐', no: '기기가 막음', none: '지원 안 함'};

  function bind(root){
    if (!root || root.tkWake || !root.classList || !root.classList.contains('talk')) return;
    var tile = root.querySelector('.tk-drawer [data-d="wake"]');
    if (!tile) return;
    var note = tile.querySelector('.tk-dn'), api = navigator.wakeLock, mq = window.matchMedia ? window.matchMedia(PHONE) : null;
    /* lock 쥔 잠금 · busy 청하는 중 · again 청하는 동안 사정이 바뀌었다 · failed 거절됐거나 보는 중에 풀렸다 · gone 떠났다 ·
       mem 저장소를 못 쓸 때의 값 · held 다른 모듈이 잡아 달라고 했다(잡은 이름은 `who`) */
    var S = {lock: null, busy: false, again: false, failed: false, gone: false, mem: true, held: false};
    root.tkWake = S;

    function phone(){ return !!mq && mq.matches; }
    function want(){
      try { return S.mem && localStorage.getItem(KEY) !== '0'; } catch (x) { return S.mem; }
    }
    function keep(on){
      S.mem = on;
      try { localStorage.setItem(KEY, on ? '1' : '0'); S.mem = true; } catch (x) { /* 저장소를 못 쓴다 — 이 면에서만 */ }
    }
    function should(){ return !!api && phone() && (S.held || want()) && !S.gone && document.visibilityState === 'visible'; }
    function paint(){
      var t = !api ? T.none : S.lock ? T.on : (S.held || want()) && S.failed ? T.no : T.off;
      tile.hidden = !phone();
      tile.setAttribute('aria-checked', S.lock ? 'true' : 'false');
      if (!api) tile.setAttribute('aria-disabled', 'true');
      if (note && note.textContent !== t) note.textContent = t;
    }
    function letGo(l){ try { Promise.resolve(l.release()).catch(function(){}); } catch (x) { /* 이미 풀렸다 */ } }
    function drop(){
      var l = S.lock;
      S.lock = null;
      if (l) letGo(l);
    }
    function take(l){
      if (!should()) { letGo(l); return; }                              /* 청하는 동안 껐거나 떠났다 */
      S.lock = l;
      S.failed = false;
      /* 브라우저가 풀었다 — 앱을 내렸거나(다시 보일 때 잡는다) 보는 중에 기기가 거뒀다 */
      l.addEventListener('release', function(){
        if (S.lock !== l) return;
        S.lock = null;
        S.failed = document.visibilityState === 'visible';
        paint();
      });
    }
    function sync(){
      if (S.busy) { S.again = true; return; }
      if (!should()) { drop(); paint(); return; }
      if (S.lock) { paint(); return; }
      S.busy = true;
      var p;
      try { p = Promise.resolve(api.request('screen')); } catch (x) { p = Promise.reject(x); }
      p.then(take, function(){ S.failed = true; }).then(function(){
        S.busy = false;
        paint();
        if (S.again) { S.again = false; sync(); }
      });
    }

    var who = [];
    S.hold = function(on, name){
      name = String(name || '');
      who = who.filter(function(x){ return x !== name; });
      if (on) who.push(name);
      if (S.held === who.length > 0) return;
      S.held = who.length > 0;
      sync();
    };
    tile.addEventListener('click', function(){
      if (!api) return;
      keep(!want());
      S.failed = false;
      sync();
    });
    document.addEventListener('click', function(e){
      if (S.failed && !S.lock && !tile.contains(e.target)) sync();
    });
    document.addEventListener('visibilitychange', sync);
    window.addEventListener('pagehide', function(){ S.gone = true; sync(); });
    window.addEventListener('pageshow', function(){ S.gone = false; sync(); });
    /* 같은 기기의 다른 창에서 바꿨다 */
    window.addEventListener('storage', function(e){ if (!e.key || e.key === KEY) sync(); });
    if (mq && mq.addEventListener) mq.addEventListener('change', sync);
    paint();
    sync();
  }
  bind(document.getElementById('sessionchat'));
})();
