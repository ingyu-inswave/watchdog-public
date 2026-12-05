(function(){
  /* 대화 면 흐름 글자 크기(이슈 2245 판 2, 결정 9) — `talkview` 페이지가 `SESSIONCHAT_JS` 뒤에 인라인으로 싣는다. 뿌리 style 에
     `--fz` 하나를 걸고 CSS(`web/talk.css` 「흐름 글자 크기」)가 흐름 상자·올리는 중 칸 안에서만 `--fs-*` 를 그 비율로 다시 정한다
     — 머리 줄·바닥 칸 글자는 그대로다. 바꾸는 길은 넷: 머리 줄 [−][100%][+](좁은 창·폰은 백분율 단추 하나가 그 세 칸을 연다),
     흐름 위 Ctrl+휠, 한 손가락이라도 흐름 위에 있는 두 손가락 집기. 머리 줄·바닥 칸 위 집기와 흐름 밖 Ctrl+휠·Ctrl+± 는 브라우저 확대
     그대로다(viewport `user-scalable=no` 는 쓰지 않는다). 기억은 기기에 한 값(`localStorage` `talk:fz`, 판단 47). */
  var STEPS = [8, 10, 12, 14, 16, 18, 20, 22, 24], KEY = 'talk:fz', DEF = 14;
  /* 손맛 값(decisions.md 10절) — 집기 거리 비, 크기 표시 시간, Ctrl+휠 한 단계 deltaY, 진동 */
  var PINCH = 1.15, ZIND_MS = 1000, WHEEL = 100, BUZZ = 10;
  /* Ctrl+휠 모은 양을 비우는 쉼(ms) — 한 손짓 안의 휠 이벤트 사이는 이보다 짧다 */
  var WHEEL_IDLE = 300;
  /* 맨 아래로 보는 문턱 — `sessionchat.js` `SC_BOTTOM_PX` 와 같은 값 */
  var BOTTOM = 48;

  function bind(root){
    if (!root || !root.classList.contains('talk') || window.talkZoom) return;
    var fz = DEF, zt = 0, acc = 0, wt = 0, pin = null;
    function btn(v){ return root.querySelector('[data-fz="' + v + '"]'); }
    function flow(){ return root.querySelector('.sc-body'); }
    /* 흐름 상자 안 대상인가 — 이 뿌리의 `.sc-body` 안일 때만 가로챈다 */
    function inFlow(t){
      var b = t && t.closest ? t.closest('.sc-body') : null;
      return !!b && root.contains(b);
    }
    /* 크기를 바꾸기 전 읽던 자리를 재 두고, 바꾼 뒤 되돌리는 함수를 돌려준다 — 맨 아래였으면 맨 아래로, 아니면 상자 위 끝에
       걸친 첫 줄(`.sc-log` 의 `data-k` 줄)이 같은 높이에 남게 `scrollTop` 을 고친다 */
    function hold(){
      var body = flow();
      if (!body || !body.clientHeight) return function(){};
      if (body.scrollHeight - body.scrollTop - body.clientHeight <= BOTTOM) {
        return function(){ body.scrollTop = body.scrollHeight; };
      }
      var log = body.querySelector('.sc-log'), top = body.getBoundingClientRect().top, line = null, off = 0;
      for (var i = 0; log && i < log.children.length; i++) {
        var x = log.children[i];
        if (!x.getAttribute('data-k')) continue;
        var r = x.getBoundingClientRect();
        if (r.bottom <= top) continue;
        line = x; off = r.top - top; break;
      }
      if (!line) return function(){};
      return function(){ body.scrollTop += line.getBoundingClientRect().top - body.getBoundingClientRect().top - off; };
    }
    function label(){
      var pct = Math.round(fz / DEF * 100) + '%', r = btn('reset'), p = btn('pop'), dn = btn('down'), up = btn('up');
      if (r) { r.textContent = pct; r.setAttribute('aria-label', '글자 크기 ' + pct + ', 누르면 기본 크기로'); }
      if (p) { p.textContent = pct; p.setAttribute('aria-label', '흐름 글자 크기 ' + pct + ', 조정 칸 열기'); }
      /* 폰 ⋮ 메뉴·＋ 서랍의 「글자 크기 N%」(#2395) */
      if (root.querySelectorAll) Array.prototype.forEach.call(root.querySelectorAll('.tk-fzpct'), function(x){ if (x.textContent !== pct) x.textContent = pct; });
      if (dn) dn.disabled = fz <= STEPS[0];
      if (up) up.disabled = fz >= STEPS[STEPS.length - 1];
    }
    /* 「글자 nnpx」 알약 — 빈 글이면 CSS 가 숨긴다(알림 자리는 처음부터 서 있어야 화면 읽기 프로그램이 바뀜을 읽는다) */
    var zind = root.querySelector('.tk-zind');
    if (!zind) {
      zind = document.createElement('div');
      zind.setAttribute('class', 'tk-zind');
      zind.setAttribute('role', 'status');
      root.appendChild(zind);
    }
    function show(px){
      zind.textContent = '글자 ' + px + 'px';
      clearTimeout(zt);
      zt = setTimeout(function(){ zind.textContent = ''; }, ZIND_MS);
    }
    function set(px, sh){
      if (STEPS.indexOf(px) < 0) return;
      var back = hold();
      fz = px;
      root.style.setProperty('--fz', px + 'px');
      back();
      label();
      try { localStorage.setItem(KEY, String(px)); } catch (x) { /* 저장소를 못 쓴다 — 이 면에서만 */ }
      if (sh) show(px);
    }
    function step(d, sh){
      var i = STEPS.indexOf(fz), j = Math.max(0, Math.min(STEPS.length - 1, i + d));
      set(STEPS[j], sh);
    }
    function pop(open){
      var p = btn('pop');
      if (open) root.classList.add('fzpop'); else root.classList.remove('fzpop');
      if (p) p.setAttribute('aria-expanded', open ? 'true' : 'false');
    }

    /* 머리 단추 — [−]·[+] 한 단계, 가운데 백분율은 기본 크기로, 좁은 창 백분율 단추는 세 칸을 열고 닫는다 */
    root.addEventListener('click', function(e){
      /* 폰 ⋮ 메뉴·＋ 서랍의 「글자 크기」(#2395, `data-fzopen`) — 백분율 단추가 숨어 있어도 같은 뜬 칸을 연다 */
      var o = e.target && e.target.closest ? e.target.closest('[data-fzopen]') : null;
      if (o) { pop(true); return; }
      var b = e.target && e.target.closest ? e.target.closest('[data-fz]') : null;
      if (!b) return;
      var v = b.getAttribute('data-fz');
      if (v === 'down') step(-1, true);
      else if (v === 'up') step(1, true);
      else if (v === 'reset') set(DEF, true);
      else if (v === 'pop') pop(!root.classList.contains('fzpop'));
    });
    /* 뜬 칸은 바깥 누름·Esc 로 닫는다 — 좁은 창에서 같이 뜨는 테마 메뉴(`.tk-thm`) 누름은 안쪽이다 */
    document.addEventListener('click', function(e){
      if (!root.classList.contains('fzpop')) return;
      var t = e.target;
      if (t && t.closest && t.closest('.tk-fz,.tk-fz1,.tk-thm,[data-fzopen]')) return;
      pop(false);
    });

    /* 대화 테마(이슈 2295) — 뿌리 `data-theme` 하나(기본이면 떼어 낸다)를 CSS(`web/talk.css` 「글꼴과 테마」)가 읽는다. 첫 값은
       `talkview` 인라인 한 줄이 그리기 전에 달아 두고, 여기서는 손잡이(체크·이름)를 맞추고 고르기·기억을 맡는다. 넓은 창은 머리 줄
       단추가 메뉴를 열고(뿌리 `thpop`), 좁은 창·폰은 글자 크기 뜬 칸과 함께 뜬다. 기억은 기기에 한 값(`talk:theme`, `talk:fz` 와 같은
       판단 47) */
    var THEMES = {'default': '기본', 'term-dark': '터미널 어두움', 'term-light': '터미널 밝음', 'term-teal': '바랜 청록 어두움',
                  'term-paper': '바랜 미색 밝음', 'term-phosphor': '녹색 인광', 'term-amber': '호박색 단말', 'term-hc': '고대비 어두움',
                  'term-warm': '따뜻한 어두움', 'term-cool': '차가운 회청'}, TKEY = 'talk:theme';
    var theme = 'default';
    function thBtn(){ return root.querySelector('[data-th="pop"]'); }
    function thPop(open){
      var b = thBtn();
      if (open) root.classList.add('thpop'); else root.classList.remove('thpop');
      if (b) b.setAttribute('aria-expanded', open ? 'true' : 'false');
    }
    function setTheme(v, keep){
      if (!Object.prototype.hasOwnProperty.call(THEMES, v)) v = 'default';
      theme = v;
      if (v === 'default') root.removeAttribute('data-theme'); else root.setAttribute('data-theme', v);
      for (var k in THEMES) {
        var it = root.querySelector('[data-th="' + k + '"]');
        if (it) it.setAttribute('aria-checked', k === v ? 'true' : 'false');
      }
      var b = thBtn();
      if (b) b.setAttribute('aria-label', '대화 테마: ' + THEMES[v]);
      if (keep) { try { localStorage.setItem(TKEY, v); } catch (x) { /* 저장소를 못 쓴다 — 이 면에서만 */ } }
    }
    root.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-th]') : null;
      if (!b) return;
      var v = b.getAttribute('data-th');
      if (v === 'pop') thPop(!root.classList.contains('thpop'));
      else { setTheme(v, true); thPop(false); }
    });
    document.addEventListener('click', function(e){
      if (!root.classList.contains('thpop')) return;
      var t = e.target;
      if (t && t.closest && t.closest('.tk-th,.tk-thm')) return;
      thPop(false);
    });
    /* 메뉴를 연 채 창을 좁혀 단추가 숨었으면 Esc 는 셸로 보낸다(위 글자 크기 칸과 같은 규칙) */
    document.addEventListener('keydown', function(e){
      if (e.key !== 'Escape' || !root.classList.contains('thpop')) return;
      var b = thBtn();
      if (b && b.offsetParent === null) { thPop(false); return; }
      e.preventDefault();
      e.stopPropagation();
      thPop(false);
      if (b && b.focus) b.focus();
    }, true);
    window.talkTheme = {THEMES: THEMES, get: function(){ return theme; }, set: function(v){ setTheme(v, true); }};
    var savedTh = null;
    try { savedTh = localStorage.getItem(TKEY); } catch (x) { /* 저장소를 못 쓴다 — 기본 */ }
    setTheme(savedTh, false);
    /* Esc 는 문서 잡기 단계에서 받는다 — 셸 번들의 문서 듣개(`keys.js`·`fab.js`)가 먼저 달려 있어, 뜬 칸을 닫는 Esc 가 그쪽
       Esc 동작(서랍 닫기 등)까지 하지 않게 여기서 멈춘다. 칸이 닫혀 있으면 손대지 않는다. 칸을 연 채 창을 넓혀 백분율 단추가
       숨었으면(`offsetParent` 가 null) 뜬 칸도 없다 — 남은 표만 지우고 Esc 는 셸로 보낸다 */
    document.addEventListener('keydown', function(e){
      if (e.key !== 'Escape' || !root.classList.contains('fzpop')) return;
      var p = btn('pop');
      if (p && p.offsetParent === null) { pop(false); return; }
      e.preventDefault();
      e.stopPropagation();
      pop(false);
      if (p && p.focus) p.focus();
    }, true);

    /* Ctrl+휠(맥은 Cmd) — 흐름 위에서만. 굴린 양을 모아 WHEEL 마다 한 단계(위로 굴리면 크게). 그 밖 휠은 건드리지 않는다.
       굴리는 방향이 바뀌거나 WHEEL_IDLE 넘게 쉬었으면 모은 양을 비운다 — 앞 손짓의 나머지가 다음 손짓을 앞당기지 않게 */
    document.addEventListener('wheel', function(e){
      if (!(e.ctrlKey || e.metaKey) || !inFlow(e.target)) return;
      e.preventDefault();
      var now = Date.now();
      if (now - wt > WHEEL_IDLE || (e.deltaY && acc && (e.deltaY < 0) !== (acc < 0))) acc = 0;
      wt = now;
      acc += e.deltaY;
      while (Math.abs(acc) >= WHEEL) {
        step(acc < 0 ? 1 : -1, true);
        acc += acc < 0 ? WHEEL : -WHEEL;
      }
    }, {passive: false});

    /* 두 손가락 — 한 손가락이라도 흐름 위에 있는 집기만 가로챈다(손가락마다 닿은 자리 `Touch.target` 으로 잰다). 흐름 상자의
       `touch-action:pan-x pan-y` 가 손가락 하나만 흐름에 있어도 브라우저 확대를 막으므로(Chromium 은 손가락들의 touch-action 을
       겹쳐 잰다), 둘째 손가락 자리만 보면 「흐름 먼저, 바닥 칸 다음」 집기가 아무 일도 안 하는 손짓이 된다. 머리 줄·바닥 칸에만
       닿은 집기는 브라우저 확대 그대로다. 그 밖 touchstart(한 손가락·셋 이상·흐름 밖)는 집기 상태만 비우고 막지 않는다. 손을
       떼거나 손짓이 취소되면(두 손가락 미만) 비운다 — 집기 뒤 다음 누르기가 먹어야 한다(설계 8절). 막기는 막을 수 있는 이벤트
       에서만(`cancelable` — 굴리기가 이미 시작된 touchmove 는 막을 수 없고 막으려 하면 콘솔 경고가 남는다). 듣개는 뿌리에
       단다(문서에 `passive:false` 로 달면 그 페이지의 모든 터치 이동이 비수동이 된다) */
    function dist(ts){ return Math.hypot(ts[0].clientX - ts[1].clientX, ts[0].clientY - ts[1].clientY); }
    function onFlow(ts){ return [].some.call(ts, function(t){ return inFlow(t.target); }); }
    root.addEventListener('touchstart', function(e){
      if (e.touches.length === 2 && onFlow(e.touches)) {
        if (e.cancelable) e.preventDefault();
        pin = {d0: dist(e.touches)};
      }
      else pin = null;
    }, {passive: false});
    root.addEventListener('touchmove', function(e){
      if (!pin || e.touches.length !== 2) return;
      if (e.cancelable) e.preventDefault();
      var d = dist(e.touches), was = fz;
      if (!pin.d0) { pin.d0 = d; return; }
      if (d / pin.d0 >= PINCH) step(1, true);
      else if (d / pin.d0 <= 1 / PINCH) step(-1, true);
      else return;
      pin.d0 = d;
      if (fz !== was) { try { navigator.vibrate(BUZZ); } catch (x) { /* 진동이 없는 기기 */ } }
    }, {passive: false});
    function lift(e){ if (e.touches.length < 2) pin = null; }
    root.addEventListener('touchend', lift);
    root.addEventListener('touchcancel', lift);
    /* iOS Safari 는 집기를 gesture* 로도 낸다 — 흐름 위에서만 막는다 */
    function gesture(e){ if (inFlow(e.target)) e.preventDefault(); }
    root.addEventListener('gesturestart', gesture);
    root.addEventListener('gesturechange', gesture);

    window.talkZoom = {STEPS: STEPS, get: function(){ return fz; }, set: set, step: step};
    var saved = NaN;
    try { saved = Number(localStorage.getItem(KEY)); } catch (x) { /* 저장소를 못 쓴다 — 기본 크기 */ }
    set(STEPS.indexOf(saved) < 0 ? DEF : saved, false);
  }
  bind(document.getElementById('sessionchat'));
})();
