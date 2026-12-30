// 게이트 로그 보기(이슈 #1328 라운드 2) — merge_gate_view.render_page 끝 인라인.
// 받기 하나(data-gl-poll, 4초)로 띠·단계 목록·단계 머리·덧붙일 로그 조각을 받는다. 띠는 공용 merge_band 꼴이지만
// merge_band.js 는 이 쪽에 싣지 않는다(쪽마다 받기 하나 — 띠도 이 받기의 band_html 로 갈아 끼운다). 그림은 서버가 그린 HTML 이고,
// 여기는 끼워 넣기·접기·따라가기만 한다. data-* 이름은 data-gl- 로 가둔다(data-frag 는 FRAG_JS 의 것이다).
(function () {
  var root = document.querySelector('[data-gl-root]');
  if (!root) return;
  function q(sel) { return root.querySelector(sel); }
  var body = q('[data-gl-body]'), bandSlot = q('[data-gl-band]'), idx = q('[data-gl-idx]'), menu = q('[data-gl-menu]'),
      pickl = q('[data-gl-pickl]'), sw = q('[data-gl-follow]'), swl = q('[data-gl-swl]'), endw = q('[data-gl-endw]'),
      tail = q('[data-gl-tail]'), fab = q('[data-gl-fab]');
  var ds = root.dataset;
  var POLL = (Number(ds.glPollSec) || 4) * 1000, STALE = Number(ds.glStaleAfter) || 2,
      BRK = Number(ds.glBreak) || 8, RES = Number(ds.glResume) || 48;
  var st = { end: Number(ds.glEnd) || 0, sig: ds.glSig || '', layout: ds.glLayout || '', live: ds.glLive === '1',
             more: ds.glMore === '1' };       // more — 로그가 받기 하나의 상한을 넘어 남은 조각이 있다(끝난 게이트도 끝까지 받는다, 이슈 #20819)
  var skew = (Number(ds.glNow) || Date.now() / 1000) * 1000 - Date.now();
  var follow = false, userFold = {}, fails = 0, staleAt = null, busy = false, prog = 0, lastTop = 0, seenAt = null;
  var tailHTML = tail ? tail.innerHTML : '', toVerdict = false;

  function now() { return (Date.now() + skew) / 1000; }
  function dur(s) {
    s = Math.max(0, Math.round(s)); var m = Math.floor(s / 60), r = s % 60;
    if (m >= 60) return Math.floor(m / 60) + '시간 ' + (m % 60) + '분';
    return m ? (r ? m + '분 ' + r + '초' : m + '분') : r + '초';
  }
  function two(n) { return (n < 10 ? '0' : '') + n; }
  function hms(t) { var d = new Date(t * 1000); return two(d.getHours()) + ':' + two(d.getMinutes()) + ':' + two(d.getSeconds()); }
  function block(key) { return body.querySelector('[data-gl-key="' + key + '"]'); }

  // ── 따라가기: 스위치는 상태, 「맨 아래로」는 동작(결정 23) ─────────────────────
  function quiet(fn) { prog++; try { fn(); } finally { requestAnimationFrame(function () { prog--; lastTop = body.scrollTop; }); } }
  function toBottom() { quiet(function () { body.scrollTop = body.scrollHeight; }); }
  function canFollow() { return !!sw && st.live; }
  function setFollow(v) {
    follow = v && canFollow();
    if (sw) sw.checked = follow;
    if (fab) fab.hidden = follow || !canFollow();
    if (follow) toBottom();
  }
  if (sw) sw.addEventListener('change', function () { setFollow(sw.checked); });
  if (fab) fab.addEventListener('click', function () { setFollow(true); body.focus({ preventScroll: true }); });
  var up = 0, ty = null;
  body.addEventListener('wheel', function (e) {
    if (e.deltaY < 0) { up += -e.deltaY; if (follow && up >= BRK) setFollow(false); } else up = 0;
  }, { passive: true });
  body.addEventListener('touchstart', function (e) { ty = e.touches[0].clientY; }, { passive: true });
  body.addEventListener('touchmove', function (e) {
    if (ty == null) return;
    if (follow && e.touches[0].clientY - ty >= BRK) setFollow(false);
  }, { passive: true });
  body.addEventListener('touchend', function () { ty = null; }, { passive: true });
  body.addEventListener('keydown', function (e) {
    if (follow && (e.key === 'ArrowUp' || e.key === 'PageUp' || e.key === 'Home')) setFollow(false);
  });
  body.addEventListener('scroll', function () {
    if (prog) { lastTop = body.scrollTop; return; }
    var top = body.scrollTop, gap = body.scrollHeight - top - body.clientHeight;
    // 스크롤 막대 끌기·관성 — 휠·터치 밖의 위로 밀기. 맨 아래에 붙은 채 줄어든 것(창 높이가 늘어 자리가 깎임 — 폰 주소창
    // 접힘, 전체 캡처)은 밀기가 아니다: 그때 틈은 0 이다
    if (follow && lastTop - top >= BRK && gap >= BRK) setFollow(false);
    // 다시 켜는 것은 아래로 내려와 48px 안에 들 때만 — 위로 조금(48px 미만) 민 것이 곧장 되켜지지 않게
    else if (!follow && top > lastTop && gap <= RES && canFollow()) setFollow(true);
    lastTop = top;
  });

  // ── 머리 접기: 사람이 손댄 머리는 그대로(결정 21) ──────────────────────────
  body.addEventListener('click', function (e) {
    var s = e.target.closest('summary');
    if (!s) return;
    var d = s.parentElement;
    if (d && d.dataset.glKey) userFold[d.dataset.glKey] = true;
  });
  root.addEventListener('click', function (e) {
    var a = e.target.closest('[data-gl-jump]');
    if (!a) return;
    e.preventDefault();
    var pick = q('.gl-pick');
    if (pick) pick.open = false;
    var key = a.getAttribute('data-gl-jump'), el = block(key);
    if (!el) return;
    if (!el.classList.contains('run')) setFollow(false);
    if (el.tagName === 'DETAILS') { el.open = true; userFold[key] = true; }
    quiet(function () { body.scrollTop += el.getBoundingClientRect().top - body.getBoundingClientRect().top; });
  });

  // ── 1초마다 「n째」 — 단계 머리·목록(data-gl-since)과 공용 띠의 경과(data-mpel) ────────
  function tick() {
    if (staleAt) return;
    var t = now();
    root.querySelectorAll('[data-gl-since]').forEach(function (n) {
      n.textContent = dur(t - Number(n.getAttribute('data-gl-since'))) + '째';
    });
    if (bandSlot) bandSlot.querySelectorAll('[data-mpel]').forEach(function (n) {
      n.textContent = dur(t - Number(n.getAttribute('data-mpel'))) + '째';
    });
  }

  // ── 갱신 끊김(결정 32) — 띠는 공용 꼴(merge_band.py)이라 끊김 글은 서버가 숨겨 그려 두었다(.mp-off).
  // 여기는 살아 있는 띠에 is-stale 를 달고 「HH:MM:SS에 본 값」만 채운다(merge_band.js 의 freeze 와 같은 일) ──
  function goStale() {
    staleAt = seenAt || now();
    if (bandSlot) bandSlot.querySelectorAll('.mp[data-mplive]').forEach(function (b) {
      b.classList.add('is-stale');
      b.querySelectorAll('.mp-seen').forEach(function (e) { e.textContent = hms(staleAt); });
    });
    if (tail) tail.textContent = hms(staleAt) + '에 받은 줄까지 · 받기 끊김, 다시 시도 중';
  }

  // ── 받은 것 끼우기 ─────────────────────────────────────────────────────────
  function apply(d) {
    quiet(function () {
      if (bandSlot) bandSlot.innerHTML = d.band_html;
      if (d.rebuild && d.skeleton != null) body.innerHTML = d.skeleton;
      (d.parts || []).forEach(function (p) {
        var el = block(p.key), pre = el && el.querySelector('[data-gl-text]');
        if (!pre) return;
        pre.appendChild(document.createTextNode(p.text));
        pre.hidden = false;
      });
      Object.keys(d.heads || {}).forEach(function (key) {
        var h = d.heads[key], el = block(key);
        if (!el) return;
        var sm = el.querySelector('summary');
        if (sm) sm.innerHTML = h.html;
        el.className = 'gl-s ' + h.state;
        if (!userFold[key]) el.open = !!h.open;
      });
      if (idx) idx.innerHTML = d.index_html;
      if (menu) menu.innerHTML = d.index_html;
      if (pickl) pickl.textContent = d.pick;
    });
    st.end = d.end; st.sig = d.sig; st.layout = d.layout; st.more = !!d.more;
    root.dataset.glState = d.state;
    if (d.now_epoch) skew = d.now_epoch * 1000 - Date.now();
    seenAt = now();
    if (d.remote_batch && swl) { setFollow(false); swl.hidden = true; if (fab) fab.hidden = true; }
    if (d.final) {
      if (st.live) toVerdict = true;                 // 보던 중에 끝났다 — 다 받으면 판정 줄로 간다
      st.live = false;
      follow = false;
      if (swl) swl.hidden = true;
      if (fab) fab.hidden = true;
      if (tail) tail.hidden = true;
      if (endw && d.end_html) { endw.innerHTML = d.end_html; endw.hidden = false; }
      var v = block('verdict');
      if (v && toVerdict && !d.more) quiet(function () { body.scrollTop += v.getBoundingClientRect().top - body.getBoundingClientRect().top; });
    } else if (tail) {
      tail.innerHTML = tailHTML;
      var seen = tail.querySelector('[data-gl-seen]');
      if (seen) seen.textContent = hms(seenAt);
      var wait = tail.querySelector('[data-gl-wait]');            // 끝났는데 작업자의 로그가 덜 왔다(이슈 #20676)
      if (wait) wait.textContent = d.wait ? d.wait + ' · ' : '';
    }
    tick();
    if (follow) toBottom();
  }

  function poll() {
    if (!(st.live || st.more) || busy || document.hidden) return;
    busy = true;
    var url = ds.glPoll + '?from=' + st.end + '&sig=' + encodeURIComponent(st.sig) +
              '&layout=' + encodeURIComponent(st.layout) + '&live=' + (st.live ? 1 : 0);
    fetch(url, { cache: 'no-store', credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (d) {
        busy = false; fails = 0; staleAt = null;
        apply(d);
        if (d.more) poll();
      })
      .catch(function () {
        busy = false; fails++;
        if (fails >= STALE && !staleAt) goStale();
        if (!st.live) setTimeout(poll, POLL);
      });
  }

  window.addEventListener('resize', function () { if (follow) toBottom(); });
  seenAt = now();
  if (tail) { var s0 = tail.querySelector('[data-gl-seen]'); if (s0) s0.textContent = hms(seenAt); }
  if (canFollow()) setFollow(true);
  setInterval(tick, 1000);
  if (st.live) setInterval(poll, POLL);
  else poll();
  if (st.live || st.more) document.addEventListener('visibilitychange', function () { if (!document.hidden) poll(); });
})();
