(function(){
  /* 대화 면 글자 크기·보기 설정 손잡이(이슈 2245 판 2 결정 9, 이슈 2295, 이슈 #20317 작업 6) — `talkview` 페이지가 `SESSIONCHAT_JS` 뒤에
     인라인으로 싣는다. 값은 관제소 전체 보기 값 하나(`window.wdView`, `web/view.js`)다 — 여기서 바꾸면 그 값이 바뀌어 문서 뿌리 `--fz`·
     곱 토큰 `--uz`·`--uzr`·`data-big`(판 2)·`data-theme` 이 걸리고 관제소에 남는다. 다른 입구(보기 설정 판·설정 화면·다른 창)에서 바뀌어도 `wdView.on` 으로 손잡이 글이 따라간다.
     CSS(`web/talk.css` 「흐름 글자 크기」)는 뿌리 `--fz` 를 물려받아 흐름 상자·올리는 중 칸 안에서만 `--fs-*` 를 그 비율로 다시 정한다
     — 머리 줄·바닥 칸 글자는 그대로다. 크기를 바꾸는 길은 넷: 머리 줄 [−][100%][+](좁은 창·폰은 백분율 단추 하나가 그 세 칸을 연다),
     흐름 위 Ctrl+휠, 대화 면 어디서든 두 손가락 집기(이슈 #20394), 머리 줄 「보기 설정」 단추가 여는 판(`wdView.openPanel`, 테마도
     거기서 고른다). 흐름 밖 Ctrl+휠·Ctrl+± 는 브라우저 확대 그대로다(viewport `user-scalable=no` 는 쓰지 않는다).
     싣는 차례 — 이 스크립트는 `wdView` 를 짓는 셸 번들(몸 끝)보다 먼저 돈다. 그래서 `wdView` 는 쓸 때마다 찾고, 따라가기는 지금 있으면
     바로, 없으면 문서가 다 실린 뒤(`DOMContentLoaded`) 건다. 끝내 없으면(셸 번들이 없는 문서) 크기만 이 문서 뿌리에 걸고(`--fz` 와 곱
     토큰 — 셈은 `web/view.js` `rootFz` 와 같다) 남기지 않는다. */
  var STEPS = [8, 10, 12, 14, 16, 18, 20, 22, 24], DEF = 14, BIG = 18;
  /* 손맛 값(decisions.md 10절) — 집기 거리 비, 크기 표시 시간, Ctrl+휠 한 단계 deltaY, 진동 */
  var PINCH = 1.15, ZIND_MS = 1000, WHEEL = 100, BUZZ = 10;
  /* Ctrl+휠 모은 양을 비우는 쉼(ms) — 한 손짓 안의 휠 이벤트 사이는 이보다 짧다 */
  var WHEEL_IDLE = 300;
  /* 맨 아래로 보는 문턱 — `sessionchat.js` `SC_BOTTOM_PX` 와 같은 값 */
  var BOTTOM = 48;
  /* 테마 이름 — `talkTheme.THEMES`(⋮ 메뉴가 읽던 꼴 그대로). 정본은 `view.THEMES`(`tests/test_talk_theme.py` 가 견준다) */
  var THEMES = {'default': '기본', 'term-dark': '터미널 어두움', 'term-light': '터미널 밝음', 'term-teal': '바랜 청록 어두움',
                'term-paper': '바랜 미색 밝음', 'term-phosphor': '녹색 인광', 'term-amber': '호박색 단말', 'term-hc': '고대비 어두움',
                'term-warm': '따뜻한 어두움', 'term-cool': '차가운 회청'};
  var TAIL = ' (관제소 전체)';
  function W(){ var w = window.wdView; return w && typeof w.setFz === 'function' ? w : null; }
  function own(o, k){ return Object.prototype.hasOwnProperty.call(o, k); }
  function pct(px){ return Math.round(px / DEF * 100) + '%'; }

  function bind(root){
    if (!root || !root.classList.contains('talk') || window.talkZoom) return;
    var fz = DEF, theme = 'default', zt = 0, acc = 0, wt = 0, pin = null, hooked = false, R = document.documentElement;
    /* 첫 값 — 머리 인라인(`view.boot_script`)이 문서 뿌리에 걸어 둔 값. `wdView` 가 붙으면 그 값으로 다시 맞춘다 */
    try { var f0 = parseFloat(R.style.getPropertyValue('--fz')); if (STEPS.indexOf(f0) >= 0) fz = f0; } catch (x) { /* 뿌리가 없다 */ }
    try { var t0 = R.getAttribute('data-theme'); if (own(THEMES, t0)) theme = t0; } catch (x) { /* 뿌리가 없다 */ }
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
      var pc = pct(fz), r = btn('reset'), p = btn('pop'), dn = btn('down'), up = btn('up'), th = root.querySelector('.tk-th');
      if (r) { r.textContent = pc; r.setAttribute('aria-label', '글자 크기 ' + pc + ', 누르면 기본 크기로'); }
      if (p) { p.textContent = pc; p.setAttribute('aria-label', '글자 크기 ' + pc + TAIL + ', 조정 칸 열기'); }
      /* 폰 ⋮ 메뉴·＋ 서랍의 「글자 크기 N%」(#2395) */
      if (root.querySelectorAll) Array.prototype.forEach.call(root.querySelectorAll('.tk-fzpct'), function(x){ if (x.textContent !== pc) x.textContent = pc; });
      if (dn) dn.disabled = fz <= STEPS[0];
      if (up) up.disabled = fz >= STEPS[STEPS.length - 1];
      if (th) {
        var t = '보기 설정 — ' + pc + ' · ' + THEMES[theme] + TAIL;
        th.setAttribute('aria-label', t);
        th.setAttribute('title', t);
      }
    }
    /* 다른 입구·다른 창에서 바뀐 값 — 손잡이 글만 맞춘다(알약은 이 면의 단추·휠·집기로 바꿀 때만, 판단 28) */
    function sync(g){
      if (!g) return;
      if (STEPS.indexOf(g.fz) >= 0) fz = g.fz;
      if (own(THEMES, g.theme)) theme = g.theme;
      label();
    }
    function hook(){
      var w = W();
      if (hooked || !w || typeof w.on !== 'function') return;
      hooked = true;
      w.on(sync);
      sync(w.get());
    }
    /* 「글자 nn% · 모든 화면」 알약(판단 16·28 — 바뀐 범위가 보이게) — 빈 글이면 CSS 가 숨긴다(알림 자리는 처음부터 서 있어야 화면 읽기
       프로그램이 바뀜을 읽는다). 전역 키 `-`·`=`(키 층 `web/keys.js`)도 대화 면에서는 이 `step(d, true)` 를 불러 이 알약을 띄운다 */
    var zind = root.querySelector('.tk-zind');
    if (!zind) {
      zind = document.createElement('div');
      zind.setAttribute('class', 'tk-zind');
      zind.setAttribute('role', 'status');
      root.appendChild(zind);
    }
    function show(px){
      zind.textContent = '글자 ' + pct(px) + ' · 모든 화면';
      clearTimeout(zt);
      zt = setTimeout(function(){ zind.textContent = ''; }, ZIND_MS);
    }
    function set(px, sh){
      if (STEPS.indexOf(px) < 0) return;
      hook();
      var back = hold(), w = W();
      if (w) { w.setFz(px); fz = w.get().fz; }
      else {
        fz = px;
        try {
          var z = '' + Math.round(px / DEF * 1e6) / 1e6;
          R.style.setProperty('--fz', px + 'px');
          R.style.setProperty('--uz', z);
          R.style.setProperty('--uzr', z);
          if (px >= BIG) R.setAttribute('data-big', ''); else R.removeAttribute('data-big');
        } catch (x) { /* 뿌리가 없다 */ }
      }
      back();
      label();
      if (sh) show(px);
    }
    function step(d, sh){
      hook();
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
      else if (v === 'pop') {
        /* 이 단추에 붙은 보기 설정 판(아래 「보기 설정」 줄이 연다)이 열려 있으면 다시 누름은 판을 닫는다 */
        var w = W();
        if (w && w.opener && w.opener() === b) { w.closePanel(); return; }
        pop(!root.classList.contains('fzpop'));
      }
    });
    /* 뜬 칸은 바깥 누름·Esc 로 닫는다 — 좁은 창에서 같이 뜨는 「보기 설정」 줄(`.tk-thm`) 누름은 안쪽이다 */
    document.addEventListener('click', function(e){
      if (!root.classList.contains('fzpop')) return;
      var t = e.target;
      if (t && t.closest && t.closest('.tk-fz,.tk-fz1,.tk-thm,[data-fzopen]')) return;
      pop(false);
    });

    /* 보기 설정 단추(이슈 #20317 판단 9) — 넓은 창은 머리 줄 `tune` 단추, 좁은 창·폰은 글자 크기 뜬 칸 아래 「보기 설정」 줄(`.tk-thm`)이
       보기 설정 판을 연다. 판 끝에는 머리 줄 틀(`template.tk-thx`)의 「새 창으로 열기」를 싣는다(좁은 창·폰만 보인다 — 넓은 창은 머리 줄
       단추가 있다). 같은 단추를 다시 누르면 닫는다. 뜬 칸 아래 줄은 뜬 칸을 닫고 판을 백분율 단추에 붙인다(줄은 뜬 칸과 함께 숨는다) */
    function tail(){ var t = root.querySelector('.tk-thx'); return t ? t.innerHTML || '' : ''; }
    root.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-th]') : null, w = W();
      if (!b || !w || !w.openPanel) return;
      hook();
      var a = b, p = btn('pop');
      if (b.getAttribute('data-th') === 'row') { pop(false); if (p && p.offsetParent !== null) a = p; }
      if (w.opener && w.opener() === a) w.closePanel();
      else w.openPanel(a, tail());
    });
    /* 판 끝 「새 창으로 열기」 — 판은 뿌리 밖(몸·셸 시트)이라 `sessionchat.js` 의 뿌리 위임(`newWin`)이 못 받는다. 같은 따로 창으로 띄우고
       판을 닫는다. 막히면 링크 기본 동작(같은 이름 창·새 탭)에 맡긴다. 수정키·가운데 버튼은 브라우저 몫이다 */
    document.addEventListener('click', function(e){
      var a = e.target && e.target.closest ? e.target.closest('.tk-win1') : null;
      if (!a || root.contains(a) || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
      var r = null, w = W();   /* 공용 부품(`web/popout.js`)으로 연다 — 같은 화면을 든 같은 이름 창이면 다시 싣지 않고 앞으로 가져온다(이슈 #20297) */
      try { r = window.wdPopout ? window.wdPopout.open(a.getAttribute('href'), a.getAttribute('target') || '_blank', 'narrow') : null; } catch (x) { r = null; }
      if (w && w.closePanel) w.closePanel();
      if (!r) return;
      e.preventDefault();
    });
    function setTheme(v){
      var w = W();
      if (!own(THEMES, v) || !w) return;
      hook();
      w.setTheme(v);
      theme = w.get().theme;
      label();
    }
    window.talkTheme = {THEMES: THEMES, get: function(){ return theme; }, set: setTheme};
    /* Esc 는 문서 잡기 단계에서 받는다 — 셸 번들의 문서 듣개(`keys.js`·`fab.js`)가 먼저 달려 있어, 뜬 칸을 닫는 Esc 가 그쪽
       Esc 동작(서랍 닫기 등)까지 하지 않게 여기서 멈춘다. 칸이 닫혀 있으면 손대지 않는다. 칸을 연 채 창을 넓혀 백분율 단추가
       숨었으면(`offsetParent` 가 null) 뜬 칸도 없다 — 남은 표만 지우고 Esc 는 셸로 보낸다 */
    document.addEventListener('keydown', function(e){
      if (e.key !== 'Escape' || !root.classList.contains('fzpop') || e.defaultPrevented) return;   /* 앞 층이 받았으면 비킨다(이슈 #20292) */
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

    /* 두 손가락 — 한 손가락이라도 대화 면(이 뿌리) 안에 닿은 집기를 가로챈다(이슈 #20394 — 흐름 위에서만 받던 때는 머리 줄·결정 띠·
       작성 줄 위 집기가 브라우저 확대로 페이지 전체를 키워, 같은 손짓이 자리마다 다른 일을 했다). 손가락마다 닿은 자리
       `Touch.target` 으로 잰다 — CSS(`web/talk.css` 「대화 면 두 손가락」)가 뿌리 전체의 브라우저 확대를 끄고, Chromium 은 손가락들의
       touch-action 을 겹쳐 재므로 한 손가락만 뿌리에 있어도 브라우저 확대는 없다. 이미 브라우저로 확대된 채면(`visualViewport.scale`
       > 1, 셸이 `html.sw-zoom` 을 단다 — `web/swipe.js`) 가로채지 않고 CSS 도 확대를 브라우저에 돌려준다 — 되돌릴 길이 남아야 한다.
       그림 덮개(`web/talkmedia.js`)는 몸에 단 `<dialog>` 라 뿌리 밖이고 제 두 손가락(1~4배)을 쓴다. 그 밖 touchstart(한 손가락·
       셋 이상·뿌리 밖)는 집기 상태만 비우고 막지 않는다. 손을 떼거나 손짓이 취소되면(두 손가락 미만) 비운다 — 집기 뒤 다음
       누르기가 먹어야 한다(설계 8절). 막기는 막을 수 있는 이벤트에서만(`cancelable` — 굴리기가 이미 시작된 touchmove 는 막을 수
       없고 막으려 하면 콘솔 경고가 남는다). 듣개는 뿌리에 단다(문서에 `passive:false` 로 달면 그 페이지의 모든 터치 이동이
       비수동이 된다) */
    function zoomed(){ var v = window.visualViewport; return !!(v && v.scale > 1.01); }
    function inTalk(t){ return !!t && root.contains(t); }
    function dist(ts){ return Math.hypot(ts[0].clientX - ts[1].clientX, ts[0].clientY - ts[1].clientY); }
    function onTalk(ts){ return [].some.call(ts, function(t){ return inTalk(t.target); }); }
    root.addEventListener('touchstart', function(e){
      if (e.touches.length === 2 && !zoomed() && onTalk(e.touches)) {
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
    /* iOS Safari 는 집기를 gesture* 로도 낸다 — 대화 면 안에서 막는다(브라우저로 확대된 채면 두고) */
    function gesture(e){ if (inTalk(e.target) && !zoomed()) e.preventDefault(); }
    root.addEventListener('gesturestart', gesture);
    root.addEventListener('gesturechange', gesture);

    window.talkZoom = {STEPS: STEPS, get: function(){ return fz; }, set: set, step: step};
    label();
    hook();
    if (!hooked && document.addEventListener) document.addEventListener('DOMContentLoaded', hook);
  }
  bind(document.getElementById('sessionchat'));
})();
