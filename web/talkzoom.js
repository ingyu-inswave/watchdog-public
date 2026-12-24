(function(){
  /* 대화 면 글자 크기·보기 설정 손잡이(이슈 2245 판 2 결정 9, 이슈 2295, 이슈 #20317 작업 6) — `talkview` 페이지가 `SESSIONCHAT_JS` 뒤에
     인라인으로 싣는다. 값은 관제소 전체 보기 값 하나(`window.wdView`, `web/view.js`)다 — 여기서 바꾸면 그 값이 바뀌어 문서 뿌리 `--fz`·
     곱 토큰 `--uz`·`--uzr`·`data-big`(판 2)·`data-theme` 이 걸리고 관제소에 남는다. 다른 입구(보기 설정 판·설정 화면·다른 창)에서 바뀌어도 `wdView.on` 으로 손잡이 글이 따라간다.
     CSS(`web/talk.css` 「흐름 글자 크기」)는 뿌리 `--fz` 를 물려받아 흐름 상자·올리는 중 칸 안에서만 `--fs-*` 를 그 비율로 다시 정한다
     — 머리 줄·바닥 칸 글자는 그대로다. 크기를 바꾸는 길은 넷: 머리 줄 [−][100%][+](좁은 창·폰은 백분율 단추 하나가 그 세 칸을 연다),
     흐름 위 Ctrl+휠, 폰 어느 화면에서든 두 손가락 집기(이슈 #20394 — 셈은 `web/view.js`, 이 면은 `step` 을 불리고 막기만 한다), 머리 줄 「보기 설정」 단추가 여는 판(`wdView.openPanel`, 테마도
     거기서 고른다). 흐름 밖 Ctrl+휠·Ctrl+± 는 브라우저 확대 그대로다(viewport `user-scalable=no` 는 쓰지 않는다).
     싣는 차례 — 이 스크립트는 `wdView` 를 짓는 셸 번들(몸 끝)보다 먼저 돈다. 그래서 `wdView` 는 쓸 때마다 찾고, 따라가기는 지금 있으면
     바로, 없으면 문서가 다 실린 뒤(`DOMContentLoaded`) 건다. 끝내 없으면(셸 번들이 없는 문서) 크기만 이 문서 뿌리에 걸고(`--fz` 와 곱
     토큰 — 셈은 `web/view.js` `rootFz` 와 같다) 남기지 않는다. */
  var STEPS = [8, 10, 12, 14, 16, 18, 20, 22, 24], DEF = 14, BIG = 18;
  /* 손맛 값(decisions.md 10절) — 크기 표시 시간, Ctrl+휠 한 단계 deltaY (집기 거리 비·진동은 `web/view.js` 로 옮겼다) */
  var ZIND_MS = 1000, WHEEL = 100;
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
  /* 팀이 글자 크기를 잠갔나(이슈 #20575) — 이 문서가 뜰 때의 값이라 풀리면 다음에 열 때 돌아온다 */
  function lockedFz(){ var w = W(), g = w && w.get ? w.get() : null; return !!(g && g.lock && g.lock.fz); }
  function own(o, k){ return Object.prototype.hasOwnProperty.call(o, k); }
  function pct(px){ return Math.round(px / DEF * 100) + '%'; }

  function bind(root){
    if (!root || !root.classList.contains('talk') || window.talkZoom) return;
    var fz = DEF, theme = 'default', zt = 0, acc = 0, wt = 0, hooked = false, R = document.documentElement;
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
      /* 긴 답 한 줄은 화면 몇 장이라 그 안의 문단으로 좁힌다(이슈 #20662) — 줄 윗끝만 지키면 읽던 문단이 바뀐 간격만큼 밀린다 */
      var ps = line.querySelectorAll ? line.querySelectorAll('.md p,.md li,.md h3,.md h4,.md h5,.md h6,.md pre,.md tr') : [];
      for (var j = 0; j < ps.length; j++) {
        var q = ps[j].getBoundingClientRect();
        if (q.height && q.bottom > top) { line = ps[j]; off = q.top - top; break; }
      }
      return function(){ body.scrollTop += line.getBoundingClientRect().top - body.getBoundingClientRect().top - off; };
    }
    /* 글꼴 파일이 늦게 오면 그때 글이 다시 꺾여 읽던 줄이 화면 밖으로 밀린다(이슈 #20662, 폭 900px 에서 462px) — 받는 동안 되돌리는 함수를
       쥐고 있다가 흐름의 높이가 바뀌면 그리기 전에 되돌린다. 그 사이 사람이 굴리면 굴린 자리로 다시 잰다(우리가 되돌린 굴림 `mine` 은 뺀다 —
       굵기마다 파일이 따로 와서, 그것을 다시 재면 다음 파일에 이미 밀린 자리를 잰다). 받기가 끝나면 놓는다 */
    var F = document.fonts, keep = null, kro = null, kt = 0, mine = -1;
    function drop(){ keep = null; clearTimeout(kt); if (kro) { kro.disconnect(); kro = null; } }
    function redo(){ if (!keep) return; keep(); var b = flow(); mine = b ? b.scrollTop : -1; }
    function guard(back){
      var log = root.querySelector('.sc-log');
      if (!F || !F.addEventListener || !log || !window.ResizeObserver) return;
      drop();
      keep = back; mine = flow() ? flow().scrollTop : -1;
      kro = new window.ResizeObserver(redo);
      kro.observe(log);
      kt = setTimeout(function(){ if (F.status !== 'loading') drop(); }, 1000);      /* 받을 것이 없던 바꿈 */
    }
    function held(){
      var back = hold();
      return function(){ back(); guard(back); };
    }
    if (F && F.addEventListener) {
      F.addEventListener('loading', function(){ if (!keep) guard(hold()); });
      F.addEventListener('loadingdone', function(){ redo(); if (F.status !== 'loading') drop(); });
      root.addEventListener('scroll', function(e){
        if (e.target !== flow() || e.target.scrollTop === mine) return;
        if (keep) keep = hold(); else if (F.status === 'loading') guard(hold());      /* 첫 열기는 묶을 때 흐름이 아직 없다 — 첫 굴림이 세운다 */
      }, {capture: true, passive: true});
      if (F.status === 'loading') guard(hold());
    }
    function label(){
      var pc = pct(fz), r = btn('reset'), p = btn('pop'), dn = btn('down'), up = btn('up'), th = root.querySelector('.tk-th');
      if (r) { r.textContent = pc; r.setAttribute('aria-label', '글자 크기 ' + pc + ', 누르면 기본 크기로'); }
      if (p) { p.textContent = pc; var pn = '글자 크기 ' + pc + ' — 누르면 작게·크게 칸이 뜬다'; p.setAttribute('aria-label', pn); p.setAttribute('title', pn); }
      /* 폰 ⋮ 메뉴·＋ 서랍의 「글자 크기 N%」(#2395) */
      if (root.querySelectorAll) Array.prototype.forEach.call(root.querySelectorAll('.tk-fzpct'), function(x){ if (x.textContent !== pc) x.textContent = pc; });
      if (dn) dn.disabled = fz <= STEPS[0];
      if (up) up.disabled = fz >= STEPS[STEPS.length - 1];
      if (lockedFz()) [dn, r, up].forEach(function(x){ if (x) { x.disabled = true; x.setAttribute('title', '팀이 잠갔다'); } });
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
      if (w.holdBy) w.holdBy(held);   /* 판·키·다른 창에서 크기·줄 간격·글꼴이 바뀌어도 읽던 줄이 그 높이에 남는다(이슈 #20662) */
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
      if (lockedFz()) return;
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
       단추가 있다). 같은 단추를 다시 누르면 닫는다. 뜬 칸 아래 줄은 뜬 칸을 닫고 판을 백분율 단추에 붙인다(줄은 뜬 칸과 함께 숨는다).
       ⋮ 메뉴의 「보기 설정」 줄(이슈 #20502 — `tune` 단추가 숨은 마우스 창)도 메뉴와 함께 숨으므로 판을 ⋮ 단추에 붙인다 */
    function tail(){ var t = root.querySelector('.tk-thx'); return t ? t.innerHTML || '' : ''; }
    root.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-th]') : null, w = W();
      if (!b || !w || !w.openPanel) return;
      hook();
      var a = b, p = btn('pop'), how = b.getAttribute('data-th');
      if (how === 'row') { pop(false); if (p && p.offsetParent !== null) a = p; }
      else if (how === 'menu') a = root.querySelector('.tk-dmore') || b;
      if (w.opener && w.opener() === a) w.closePanel();
      else w.openPanel(a, tail());
    });
    /* ⋮ 에 붙은 판이 열린 채 ⋮ 를 누르면 판을 걷고 메뉴가 선다 — 메뉴가 `aria-expanded` 를 달기 전이어야 해서 잡기 단계다 */
    root.addEventListener('click', function(e){
      var m = e.target && e.target.closest ? e.target.closest('.tk-dmore') : null, w = W();
      if (m && w && w.opener && w.opener() === m) w.closePanel(true);
    }, true);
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

    /* 두 손가락 — 셈(거리 비·단계·진동·iOS gesture)은 공용 `web/view.js` 「두 손가락」이 문서 하나로 한다(이슈 #20394 판 2 — 대화 면만
       받던 판 1 과 달리 폰 모든 화면이 같은 손짓이다). 크기를 바꾸는 쪽은 `talkZoom.step(d, true)` 를 부르므로 이 면의 읽던 줄 지킴과
       제 알약을 그대로 쓴다. 여기 남기는 것은 막기뿐이다: 공용 듣개는 수동이라 막지 못하니, 뿌리의 비수동 `touchstart`·`touchmove` 가 두
       손가락이고 뿌리에 `vz-pinch`(터치 기기이고 브라우저로 확대 안 됨 — view.js 가 건다)가 서 있으면 막는다 — 집는 동안 흐름이 굴러가지
       않게. 확대된 채면 표지가 떨어져 막지 않는다(되돌릴 길이 남아야 한다). 막기는 막을 수 있는 이벤트에서만(`cancelable` — 굴리기가 이미
       시작된 touchmove 는 막을 수 없고 막으려 하면 콘솔 경고가 남는다). 듣개는 문서가 아니라 뿌리에 단다(문서에 `passive:false` 로 달면 그
       페이지의 모든 터치 이동이 비수동이 된다). `wdView` 가 없는 문서는 표지도 없어 집기가 브라우저 몫이다 */
    function blockPinch(e){
      if (e.touches.length === 2 && e.cancelable && R.classList.contains('vz-pinch')) e.preventDefault();
    }
    root.addEventListener('touchstart', blockPinch, {passive: false});
    root.addEventListener('touchmove', blockPinch, {passive: false});

    window.talkZoom = {STEPS: STEPS, get: function(){ return fz; }, set: set, step: step};
    label();
    hook();
    if (!hooked && document.addEventListener) document.addEventListener('DOMContentLoaded', hook);
  }
  bind(document.getElementById('sessionchat'));
})();
