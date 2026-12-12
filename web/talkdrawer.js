(function(){
  /* 대화 면 ＋ 서랍 순서 바꾸기(이슈 #20071 Task 6) — `talkview` 페이지가 `TALKMINE_JS` 뒤에 인라인으로 싣는다.
     이 앞부분은 DOM·타이머를 모르는 순수 판단이고 `window.WDTalkDrawer` 로 내놓는다(시험: tests/test_talkdrawer_js.py). 화면에 붙이는
     `bind` 는 이 아래가 잇는다. 정본: specs/2026-12-08-talk-mine-20071-mockups/decisions.md 결정 32~35·10절·12절 22·24~28 과 같은 폴더
     src/app.js 의 서랍 순서 바꾸기(`dr-bar`·`editOn`). 글자는 시안과 같다.

     칸 열쇠 표는 서버(`talkview._drawer_tiles`)가 정하고 여기서는 다시 적지 않는다 — 칸은 `data-d`, 그릇은 `data-order`(저장값 원본 —
     모르는 열쇠 포함), `data-save`(저장 주소, 사외 길 접두 포함), `data-dflt`(기본 차례)를 싣는다. 붙박이 「순서 바꾸기」(`data-d=edit`)는
     차례 밖이다. */

  var T = {hint: '끌어서 옮기거나, 칸을 고른 뒤 ‹ › 로 옮긴다', enter: '순서 바꾸기 — 칸을 끌거나 고른 뒤 ‹ › 로 옮긴다',
           fail: '순서를 저장하지 못했다 — 이 화면에서만 바뀌었다', done: '완료', reset: '기본 순서로', undo: '되돌리기'};
  /* 손맛 값(7절)은 공용 손맛 모듈 `esqFeel.K` 한 곳이다(이슈 #20186, web/feel.js — 모든 문서 머리에 동기로 실린다). 쓰는 것:
     길게 누르기 `K.hold`(ms)·움직이면 취소이자 끌기 시작 `K.slop`(px, 넘으면)·들 때 진동 `K.buzz`·길게 누르기·끌기 뒤 click 막기 `K.eat` */
  function K(){ return window.esqFeel.K; }
  var EDIT = 'edit';

  /* `order` 에서 `key` 를 `to` 자리로(끝을 넘으면 끝) — 새 배열. 없는 열쇠면 그대로 */
  function move(order, key, to){
    var a = (order || []).slice(), i = a.indexOf(key);
    if (i < 0) return a;
    a.splice(i, 1);
    a.splice(Math.max(0, Math.min(a.length, to)), 0, key);
    return a;
  }
  /* 한 걸음(← → 한 칸, ↑ ↓ 한 줄 = 네 칸) — 끝을 넘는 걸음이면 그대로 */
  function stepMove(order, key, d){
    var i = (order || []).indexOf(key), to = i + d;
    if (i < 0 || to < 0 || to >= order.length) return order.slice();
    return move(order, key, to);
  }
  /* 저장할 값 — 보이는 차례에 `saved` 의 보이지 않는 열쇠를 더한다. 아는 칸(`known` — 기본 차례 표, 내 글 0 으로 숨은 두 칸)은
     `saved` 에서 바로 앞 이웃(이미 자리를 잡은 칸) 뒤에 넣어 제자리를 지키고(앞 이웃이 없으면 맨 앞, 결정 38 「저장값의 자리는
     남는다」), 모르는 열쇠(걷힌 칸·꺼진 플러그인)만 원래 차례로 끝에(10절). 모르는 열쇠는 이웃이 되지 않는다. 붙박이는 넣지 않는다 */
  function toSaved(visible, saved, known){
    var out = (visible || []).slice(), src = (saved || []).filter(function(k){ return typeof k === 'string' && k && k !== EDIT; });
    var kn = known || [], rest = [];
    src.forEach(function(k, i){
      if (out.indexOf(k) >= 0) return;
      if (kn.indexOf(k) < 0) { if (rest.indexOf(k) < 0) rest.push(k); return; }
      var at = 0;
      for (var j = i - 1; j >= 0; j--) { var p = out.indexOf(src[j]); if (p >= 0) { at = p + 1; break; } }
      out.splice(at, 0, k);
    });
    return out.concat(rest.filter(function(k){ return out.indexOf(k) < 0; }));
  }
  function picked(name){ return '「' + name + '」 골랐다'; }
  function moved(name, n){ return '「' + name + '」 ' + n + '번째로 옮겼다'; }

  window.WDTalkDrawer = {T: T, move: move, stepMove: stepMove, toSaved: toSaved, bind: bind};

  /* ── 화면에 붙이기 ──────────────────────────────────────────────────────────────────────────────────────────────────
     대화 면 뿌리(class talk, `root.scApi` 있음)에 한 번 묶는다(`root.tkDrawer`). 모드는 뿌리 class `tk-dedit` 이고 서랍은 열린 채,
     작성 줄 자리는 손잡이 줄(`.tk-dbar`)이 빌린다(`scApi.composeHold` — 오가기 줄과 같은 길). 서랍 click 은 잡기 단계에서 먼저 받아
     모드 동안·길게 누르기 뒤에는 칸 동작(파일 고르기·⋮ 메뉴·내 글 오가기·목록·시트·이슈 정보·서랍 닫기)까지 사건이 가지 않게 한다.
     포인터는 `web/reorder.js`·`web/sheet.js` 꼴 — 칸을 들면 포인터를 잡고, 놓은 뒤 450ms 안의 click 은 먹는다. 상태는 메모리에만.

     움직임(이슈 #20186, 공용 손맛 모듈 `esqFeel`) — 판정은 이 파일의 포인터 코드 그대로다(길게 누른 그 손가락을 넘겨받는 길이
     Motion `drag()` 에 없다 — 설계 2.1 표). 길게 누르는 동안 `esqFeel.hold(칸)` 진행(발동은 이 타이머), 차례가 바뀌면 자리를 옮긴
     칸들이 옛 자리에서 새 자리로 스프링(FLIP — `esqFeel.glide`, 칸 하나는 x·y 를 함께 움직여 `follow` 가 아니다), 놓거나 취소하면
     끌던 칸이 손가락 자리에서 제자리로 스프링, 손잡이 줄은 `enter`/`leave`. 움직임 줄이기면 모두 끝자리로 바로 간다. */
  function q1(el, s){ return el && typeof el.querySelector === 'function' ? el.querySelector(s) : null; }
  function qa(el, s){ return el && typeof el.querySelectorAll === 'function' ? Array.prototype.slice.call(el.querySelectorAll(s)) : []; }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  /* 아이콘은 `icon('…')` 리터럴로 쓴다 — 아이콘 폰트 재생성 걷기(`icon_scan`)가 이 이름을 보고 subset 에 넣는다 */
  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function now(){ return Date.now(); }
  var BAR = '<button type="button" class="btn pri" data-e="done">' + T.done + '</button>'
    + '<button type="button" class="btn ghost" data-e="reset">' + T.reset + '</button>'
    + '<span class="tk-dsp"></span>'
    + '<button type="button" class="tk-dbn" data-e="prev" aria-label="고른 칸을 앞으로" title="고른 칸을 앞으로 (←)">' + icon('navigate_before') + '</button>'
    + '<button type="button" class="tk-dbn" data-e="next" aria-label="고른 칸을 뒤로" title="고른 칸을 뒤로 (→)">' + icon('navigate_next') + '</button>';
  var STEP = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -4, ArrowDown: 4};

  function bind(root){
    if (!root || root.tkDrawer || !root.scApi || !root.classList || !root.classList.contains('talk') || !window.esqFeel) return;
    var api = root.scApi, drawer = q1(root, '.tk-drawer'), bar = q1(root, '.tk-dbar'), hint = q1(root, '.tk-dhint');
    if (!drawer || !bar) return;
    /* on 모드 · pick 고른 칸 · prev 「기본 순서로」 직전 보이는 차례와 저장값({vis, base}, 「되돌리기」 동안만) · base 마지막으로 보낸 저장값(보이지 않는 열쇠 보존) ·
       press 누르는 중({t, x, y, pid, ev, timer, fired, H — esqFeel.hold 손잡이}) · drag 든 칸({el, key, dx, dy, pid, start}) ·
       eatUntil 이때까지 click 을 먹는다 · kbAt 글쇠로 고른 때(뒤따르는 click 을 다시 고르지 않게) · flight 저장 요청이 도는 중 ·
       queued 그 뒤 보낼 마지막 값 · failed 저장 실패 · bye 나가는 중인 손잡이 줄의 표(`leave` 가 끝나기 전) */
    var S = {on: false, pick: '', prev: null, base: savedRaw(), press: null, drag: null, eatUntil: 0, kbAt: 0,
             flight: false, queued: null, failed: false, said: '', bye: null};
    root.tkDrawer = {enter: enter, exit: exit, state: S};
    bar.innerHTML = BAR;
    var doneB = q1(bar, '[data-e=done]'), resetB = q1(bar, '[data-e=reset]'), prevB = q1(bar, '[data-e=prev]'), nextB = q1(bar, '[data-e=next]');

    function savedRaw(){
      try { var v = JSON.parse(drawer.getAttribute('data-order') || '[]'); return Array.isArray(v) ? v : []; } catch (x) { return []; }
    }
    function tiles(){ return qa(drawer, '[data-d]').filter(function(t){ return t.getAttribute('data-d') !== EDIT; }); }
    function shown(){ return tiles().filter(function(t){ return !t.hidden; }); }
    function visible(){ return shown().map(function(t){ return t.getAttribute('data-d'); }); }
    function tileOf(k){ var l = tiles().filter(function(t){ return t.getAttribute('data-d') === k; }); return l[0] || null; }
    function editTile(){ return q1(drawer, '[data-act=drawer-edit]'); }
    function tileFrom(t){ var x = t && t.closest ? t.closest('[data-d]') : null; return x && drawer.contains(x) ? x : null; }
    function isEdit(t){ return !!t && t.getAttribute('data-d') === EDIT; }
    /* 칸 이름 — 아이콘(`.msr`)·덧글(`.tk-dn`, 「n회차」)이 아닌 첫 span */
    function nameOf(t){
      var l = (t && t.children ? Array.prototype.slice.call(t.children) : []).filter(function(c){
        return c.tagName === 'SPAN' && !c.classList.contains('msr') && !c.classList.contains('tk-dn');
      });
      return l.length ? String(l[0].textContent || '').trim() : '';
    }
    function focus(el){ if (el && el.focus) try { el.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ } }
    function known(){ return String(drawer.getAttribute('data-dflt') || '').split(',').filter(Boolean); }
    function dflt(vis){
      var d = known().filter(function(k){ return vis.indexOf(k) >= 0; });
      return d.concat(vis.filter(function(k){ return d.indexOf(k) < 0; }));
    }
    /* 저장할 값(보이는 차례 + 저장값 `base` 의 보이지 않는 열쇠) */
    function saving(order, base){ return toSaved(order, base, known()); }

    /* 안내 줄 — 눈에 보이는 글(`.tk-dhm`, 읽어 주지 않는다)과 읽어 주는 숨은 칸(`.srlive` — 알림)을 따로 둔다. 저장 실패면 경고 꼴 */
    function paintHint(){
      if (!hint) return;
      var warn = S.failed;
      if (warn) hint.classList.add('warn'); else hint.classList.remove('warn');
      hint.innerHTML = '<span class="tk-dhm" aria-hidden="true">' + (warn ? icon('warning_amber') : '')
        + '<span class="tk-dht">' + esc(warn ? T.fail : S.on ? T.hint : '') + '</span></span><span class="srlive">' + esc(S.said) + '</span>';
    }
    function say(t){ S.said = t || ''; paintHint(); }
    function sync(){
      var vis = visible(), i = S.pick ? vis.indexOf(S.pick) : -1;
      if (i < 0) S.pick = '';
      tiles().forEach(function(t){
        if (S.on) t.setAttribute('aria-pressed', t.getAttribute('data-d') === S.pick ? 'true' : 'false');
        else t.removeAttribute('aria-pressed');
      });
      prevB.setAttribute('aria-disabled', i <= 0 ? 'true' : 'false');
      nextB.setAttribute('aria-disabled', i < 0 || i >= vis.length - 1 ? 'true' : 'false');
      resetB.textContent = S.prev ? T.undo : T.reset;
    }
    /* 보이는 차례대로 칸 노드를 붙박이 칸 앞에 다시 세운다. 숨은 칸(내 글 0)도 저장할 값의 자리(`saving`)에, 저장값에 없는 숨은 칸은
       기본 차례로 뒤에(서버 `talkdrawer.order` 와 같은 꼴) — 다시 보이면 새로 읽은 그림과 같은 자리다. 든 칸은 옮기면 포인터 잡기가
       풀리니 다시 잡는다 */
    function apply(order){
      var e = editTile(), all = saving(order, S.base);
      all = all.concat(known().filter(function(k){ return all.indexOf(k) < 0; }));
      all.forEach(function(k){ var t = tileOf(k); if (t) drawer.insertBefore(t, e); });
      if (S.drag && S.drag.el.setPointerCapture && S.drag.pid != null) try { S.drag.el.setPointerCapture(S.drag.pid); } catch (x) { /* 손을 뗐다 */ }
    }

    /* ── 칸 움직임 — 칸마다 지금 transform 으로 비킨 거리 {x, y} 와 도는 스프링(`esqFeel.glide` 약속, `.stop()`). 칸의 제자리(판정·FLIP 이
       재는 자리)는 보이는 자리에서 이 거리를 뺀 것이다 */
    var off = new Map();
    function offOf(t){ return off.get(t) || {x: 0, y: 0}; }
    function slot(t){ var r = t.getBoundingClientRect(), o = offOf(t); return {x: r.left - o.x, y: r.top - o.y, vx: r.left, vy: r.top}; }
    function r1(v){ return Math.round(v * 10) / 10; }
    function paint(t, x, y){ t.style.transform = x || y ? 'translate(' + r1(x) + 'px,' + r1(y) + 'px)' : ''; }
    /* 그 자리에 바로 — 도는 스프링은 멈춘다(손가락이 칸을 다시 잡았다) */
    function place(t, x, y){
      var o = off.get(t);
      if (o && o.g) o.g.stop();
      t.classList.remove('tk-dback');
      if (!x && !y) { off.delete(t); paint(t, 0, 0); return; }
      off.set(t, {x: x, y: y, g: null});
      paint(t, x, y);
    }
    /* 지금 비킨 거리에서 제자리(0)로 스프링 — 거리(px)를 굴려 x·y 를 같은 비로 줄인다(멈춤 문턱이 px 눈금이라 0~1 로 굴리지 않는다).
       `back` 이면 도는 동안 위에 선다(놓은 칸). 끝나면 inline transform 을 걷는다 */
    function home(t, back){
      var o = off.get(t);
      if (!o) return;
      if (o.g) o.g.stop();
      var x = o.x, y = o.y, d = Math.sqrt(x * x + y * y), me = {x: x, y: y, g: null};
      off.set(t, me);
      if (back) t.classList.add('tk-dback'); else t.classList.remove('tk-dback');
      me.g = window.esqFeel.glide(d, 0, function(v){
        if (off.get(t) !== me) return;
        var k = d ? v / d : 0;
        me.x = x * k; me.y = y * k;
        paint(t, me.x, me.y);
      });
      me.g.then(function(ok){
        if (!ok || off.get(t) !== me) return;
        off.delete(t); paint(t, 0, 0); t.classList.remove('tk-dback');
      });
    }
    /* 차례 바꾸기 + FLIP — `order` 로 다시 세우고, 제자리가 바뀐 칸은 보이던 자리에서 새 제자리로 스프링. 제자리가 그대로인 칸(도는
       스프링 포함)은 건드리지 않는다. `skip` 은 손가락이 따라가는 칸 */
    function shift(order, skip){
      var els = shown().filter(function(t){ return t !== skip; }), was = els.map(slot);
      apply(order);
      els.forEach(function(t, i){
        var b = was[i], n = slot(t);
        if (n.x === b.x && n.y === b.y) return;
        place(t, b.vx - n.x, b.vy - n.y);
        home(t);
      });
    }

    /* 저장 — 앞 요청이 도는 중이면 마지막 값만 남겨 두었다가 끝난 뒤 한 번 보낸다. 결과는 마지막 요청의 것으로 판다 */
    function save(arr){
      S.base = arr;
      if (S.flight) { S.queued = arr; return; }
      send(arr);
    }
    function send(arr){
      S.flight = true;
      var p;
      try { p = Promise.resolve(api.post(drawer.getAttribute('data-save'), {order: JSON.stringify(arr)})); } catch (x) { p = Promise.reject(x); }
      p.then(function(r){ return !!r && r.status === 200; }, function(){ return false; }).then(function(ok){
        S.flight = false;
        var nx = S.queued;
        S.queued = null;
        if (nx) { send(nx); return; }
        if (!ok) { S.failed = true; say(T.fail); }
        else if (S.failed) { S.failed = false; paintHint(); }
      });
    }
    /* 옮기기 하나 — 차례가 바뀌었으면 그리고 알리고 저장한다. `keepPrev` 는 「기본 순서로」·「되돌리기」 */
    function commit(order, key, keepPrev){
      var vis = visible();
      if (order.join(',') === vis.join(',')) { sync(); return false; }
      shift(order);
      if (!keepPrev) S.prev = null;
      if (key) say(moved(nameOf(tileOf(key)), order.indexOf(key) + 1));
      save(saving(order, S.base));
      sync();
      return true;
    }

    function inputs(off){
      qa(drawer, 'input').forEach(function(x){
        if (x.type !== 'file' && x.getAttribute('type') !== 'file') return;
        var l = x.closest ? x.closest('label') : null;
        /* 나가면 원래 값 — 잠금(`sessionchat.js` `lockSync`)이 label 에 `aria-disabled` 를 함께 단다 */
        x.disabled = off ? true : !!(l && l.getAttribute('aria-disabled') === 'true');
      });
      /* label 칸은 글쇠로 닿지 않는다 — 모드 동안만 단추처럼 초점·이름을 준다 */
      tiles().forEach(function(t){
        if (t.tagName !== 'LABEL') return;
        if (off) { t.setAttribute('tabindex', '0'); t.setAttribute('role', 'button'); }
        else { t.removeAttribute('tabindex'); t.removeAttribute('role'); }
      });
    }
    function enter(pick, how){
      if (S.on) return;
      S.bye = null; bar.classList.remove('tk-dbye');                    /* 나가는 도중 다시 — 줄은 그대로 남는다 */
      S.on = true; S.pick = pick || ''; S.prev = null;
      root.classList.add('tk-dedit');
      if (api.composeHold) api.composeHold(true);
      bar.hidden = false;
      window.esqFeel.enter(bar);
      inputs(true);
      sync();
      say(T.enter);
      if (how === 'tile') focus(shown()[0]);
    }
    /* 손잡이 줄을 숨기고 작성 줄을 돌려준다 — 나가는 움직임(`leave`)이 끝난 뒤, 움직임 줄이기면 바로 */
    function shut(){
      S.bye = null; bar.classList.remove('tk-dbye');
      bar.hidden = true;
      if (api.composeHold) api.composeHold(false);
    }
    function exit(how){
      if (!S.on) return;
      if (S.drag) drop();
      cancelPress();
      S.on = false; S.pick = ''; S.prev = null;
      root.classList.remove('tk-dedit');
      inputs(false);
      sync();
      say('');
      var EF = window.esqFeel;
      if (EF.still()) shut();
      else {
        /* 나가는 동안 줄은 작성 줄 자리를 빌린 채 보인다(`tk-dbye` — 누름은 받지 않는다). 그새 다시 들어오면(`enter`) 표가 바뀌어 아무것도 안 한다 */
        var me = S.bye = {};
        bar.classList.add('tk-dbye');
        EF.leave(bar).then(function(){ if (S.bye === me) shut(); });
      }
      if (how === 'done' || how === 'esc') focus(editTile());
    }
    function toggle(t){
      var k = t.getAttribute('data-d');
      S.pick = S.pick === k ? '' : k;
      sync();
      if (S.pick) say(picked(nameOf(t)));
    }

    /* ── 길게 누르기·끌기 ── 모드 밖은 500ms 길게 눌러야 들고(8px 넘게 움직이면 취소), 모드 안은 8px 넘게 끌면 든다 */
    /* 누름 걷기 — 발동 전이면 진행을 그 자리에서 되감는다(`esqFeel.hold` cancel) */
    function cancelPress(){
      var p = S.press;
      if (!p) return;
      clearTimeout(p.timer); S.press = null;
      if (p.H && !p.fired) p.H.cancel();
    }
    function lift(t, ev){
      place(t, 0, 0);                                                   /* 제자리로 돌아가던 칸을 다시 잡았다 */
      var r = t.getBoundingClientRect(), k = t.getAttribute('data-d');
      S.drag = {el: t, key: k, dx: ev.clientX - r.left, dy: ev.clientY - r.top, pid: ev.pointerId, start: visible().join(',')};
      t.classList.add('tk-dlift');
      if (t.setPointerCapture && ev.pointerId != null) try { t.setPointerCapture(ev.pointerId); } catch (x) { /* 손을 뗐다 */ }
      S.pick = k;
      sync();
    }
    /* 손가락 아래 가장 가까운 칸 자리로 든 칸을 옮긴다(다른 칸은 스프링으로 비킨다). 든 칸 자기 자리가 가장 가까우면 그대로.
       가까움은 칸의 제자리로 잰다 — 비키는 중인 칸의 보이는 자리가 아니다(전과 같은 판정) */
    function follow(ev){
      var d = S.drag, el = d.el, best = null, bd = Infinity;
      place(el, 0, 0);
      shown().forEach(function(x){
        var r = x.getBoundingClientRect(), o = offOf(x), cx = r.left - o.x + r.width / 2, cy = r.top - o.y + r.height / 2;
        var dd = (cx - ev.clientX) * (cx - ev.clientX) + (cy - ev.clientY) * (cy - ev.clientY);
        if (dd < bd) { bd = dd; best = x; }
      });
      if (best && best !== el) {
        var vis = visible();
        shift(move(vis, d.key, vis.indexOf(best.getAttribute('data-d'))), el);
        S.prev = null;
        sync();
      }
      var lr = el.getBoundingClientRect();
      place(el, Math.round(ev.clientX - d.dx - lr.left), Math.round(ev.clientY - d.dy - lr.top));
    }
    /* 놓기 — 서랍 밖에서 놓아도 마지막으로 비킨 자리(손가락 자리에서 스프링으로 간다). 차례가 바뀌었으면 한 번 저장 */
    function drop(){
      var d = S.drag;
      if (!d) return;
      S.drag = null;
      d.el.classList.remove('tk-dlift');
      home(d.el, true);
      S.pick = d.key;
      var vis = visible();
      if (vis.join(',') !== d.start) {
        S.prev = null;
        say(moved(nameOf(d.el), vis.indexOf(d.key) + 1));
        save(saving(vis, S.base));
      }
      sync();
    }

    drawer.addEventListener('pointerdown', function(e){
      if (S.drag) return;
      var t = tileFrom(e.target);
      if (!t || isEdit(t) || t.hidden || (e.pointerType === 'mouse' && e.button !== 0)) return;
      cancelPress();
      var p = S.press = {t: t, x: e.clientX, y: e.clientY, pid: e.pointerId, ev: e, timer: 0, fired: false, H: null};
      if (S.on) return;                                                 /* 모드 안 누름은 끌기·고르기 — 진행 없음 */
      p.H = window.esqFeel.hold(t, K().hold);
      p.timer = setTimeout(function(){
        if (S.press !== p) return;
        p.fired = true;
        p.H.end();
        enter(t.getAttribute('data-d'), 'press');
        lift(t, p.ev);
        window.esqFeel.buzz(K().buzz);
      }, K().hold);
    });
    if (typeof document !== 'undefined' && document.addEventListener) {
      document.addEventListener('pointermove', function(e){
        if (S.drag) {
          if (S.drag.pid != null && e.pointerId != null && e.pointerId !== S.drag.pid) return;
          if (e.preventDefault) e.preventDefault();
          follow(e);
          return;
        }
        var p = S.press;
        if (!p || (p.pid != null && e.pointerId != null && e.pointerId !== p.pid)) return;
        if (Math.abs(e.clientX - p.x) <= K().slop && Math.abs(e.clientY - p.y) <= K().slop) return;
        cancelPress();
        if (!S.on) return;                                              /* 모드 밖 — 길게 누르기 취소 */
        lift(p.t, p.ev);
        follow(e);
      });
      var up = function(e){
        var p = S.press;
        if (p && p.pid != null && e.pointerId != null && e.pointerId !== p.pid && !S.drag) return;
        cancelPress();
        if (S.drag) { drop(); S.eatUntil = now() + K().eat; }
        else if (p && p.fired) S.eatUntil = now() + K().eat;
      };
      /* 취소는 놓기가 아니다(이슈 #149) — 브라우저·OS 가 손짓을 가져갔다. 든 칸을 들기 전 차례로 되돌리고 저장하지 않는다(모드는 남는다).
         돌아가는 움직임은 스프링 — 이웃은 FLIP, 끌던 칸은 손가락 자리에서 들기 전 제자리로 */
      var cancel = function(e){
        var p = S.press, d = S.drag;
        if (d && d.pid != null && e.pointerId != null && e.pointerId !== d.pid) return;
        cancelPress();
        if (d) {
          S.drag = null;
          d.el.classList.remove('tk-dlift');
          var was = slot(d.el);
          shift(d.start.split(','), d.el);
          var n = slot(d.el);
          place(d.el, was.vx - n.x, was.vy - n.y);
          home(d.el, true);
          sync();
        }
        if (d || (p && p.fired)) S.eatUntil = now() + K().eat;
      };
      document.addEventListener('pointerup', up);
      document.addEventListener('pointercancel', cancel);
      /* 바깥(흐름·머리 줄) 누름 — 나간다. 서랍·손잡이 줄·안내 줄 안은 아니다 */
      document.addEventListener('pointerdown', function(e){
        var t = e.target;
        if (!S.on || S.drag || drawer.contains(t) || bar.contains(t) || (hint && hint.contains(t))) return;
        exit('out');
      }, true);
      /* Esc — 문서 잡기 단계에서 먹는다(서랍 닫기·셸 Esc 보다 먼저) */
      document.addEventListener('keydown', function(e){
        if (!S.on || e.key !== 'Escape' || e.defaultPrevented) return;   /* 겹친 층 Esc(이슈 #20292) — 앞 층이 받았으면 비킨다 */
        e.preventDefault(); e.stopPropagation();
        exit('esc');
      }, true);
    }
    /* 칸 click — 잡기 단계. 길게 누르기·끌기 뒤 450ms 안이면 먹고(모드 밖이어도), 붙박이 칸이면 들어가고, 모드 동안은 고르기만 */
    drawer.addEventListener('click', function(e){
      var t = tileFrom(e.target);
      if (S.bye && t && !isEdit(t)) shut();                             /* 나가는 줄은 칸 동작 전에 끝낸다(작성 줄을 빌리는 동작이 있다) */
      if (S.eatUntil && now() < S.eatUntil) { S.eatUntil = 0; e.preventDefault(); e.stopPropagation(); return; }
      if (!t) return;
      if (isEdit(t)) {
        if (S.on) return;
        e.preventDefault(); e.stopPropagation();
        enter('', 'tile');
        return;
      }
      if (!S.on) return;
      e.preventDefault(); e.stopPropagation();
      if (!e.detail && now() - S.kbAt < 400) return;                    /* Enter·Space 로 이미 골랐다 */
      toggle(t);
    }, true);
    drawer.addEventListener('keydown', function(e){
      if (!S.on) return;
      var t = tileFrom(e.target);
      if (!t || isEdit(t)) return;
      var k = t.getAttribute('data-d'), d = STEP[e.key];
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); S.kbAt = now(); toggle(t); return; }
      if (!d) return;
      e.preventDefault();
      S.pick = k;
      commit(stepMove(visible(), k, d), k);
      focus(t);
    });
    drawer.addEventListener('keyup', function(e){ if (S.on && e.key === ' ' && tileFrom(e.target)) e.preventDefault(); });
    /* 칸 꾹 누르기 메뉴·링크 끌기(이슈 정보 칸)를 끈다 — 길게 누르기와 끌기가 이 손짓을 쓴다 */
    drawer.addEventListener('contextmenu', function(e){ if (tileFrom(e.target)) e.preventDefault(); });
    drawer.addEventListener('dragstart', function(e){ if (tileFrom(e.target)) e.preventDefault(); });

    bar.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-e]') : null;
      if (!b || !S.on || b.getAttribute('aria-disabled') === 'true') return;
      var w = b.getAttribute('data-e'), vis = visible();
      if (w === 'done') { exit('done'); return; }
      if (w === 'prev' || w === 'next') { commit(stepMove(vis, S.pick, w === 'prev' ? -1 : 1), S.pick); return; }
      if (w !== 'reset') return;
      if (S.prev) {
        var back = S.prev.vis.filter(function(k){ return vis.indexOf(k) >= 0; });
        back = back.concat(vis.filter(function(k){ return back.indexOf(k) < 0; }));
        S.base = S.prev.base;                                         /* 숨은 칸의 자리도 바로 전 저장값 그대로 */
        S.prev = null;
        shift(back);
        save(saving(back, S.base));
      } else {
        /* 기본 차례 — 숨은 아는 칸은 저장값에서 빼 서버가 기본 자리에 그리게 한다(모르는 열쇠는 남긴다) */
        var d = dflt(vis), kn = known();
        S.prev = {vis: vis, base: S.base};
        S.base = S.base.filter(function(k){ return kn.indexOf(k) < 0; });
        shift(d);
        save(saving(d, S.base));
      }
      sync();
    });
    /* 면을 떠나면 나간다(저장은 이미 됐다) */
    if (window.addEventListener) window.addEventListener('pagehide', function(){ exit('leave'); });
    paintHint();
    sync();
  }

  if (typeof document === 'undefined') return;
  bind(document.getElementById('sessionchat'));
})();
