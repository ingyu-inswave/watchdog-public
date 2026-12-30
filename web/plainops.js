/* 대화(`/talk`, 이슈 #20544) 한 건에 하는 일 — 이름, 보관, 고정, 읽음. 대화 면(목록 옆 칸·폰·새 창)과 목록 화면이 같이 싣는다.
   길은 `POST /talk/<번호>/<동작>`(`plainchat.OPS`)이고 토큰은 몸에만 싣는다. 안 되는 까닭은 서버 글을 그대로 세운다.

   `wdPlainOps.run(이름, ctx)` → Promise<bool>. ctx 는 부르는 화면이 준다:
     id, url(`/talk/<번호>/…` 꼴이면 끝 마디는 무엇이든), token, title(지금 이름),
     note(글, {bad, undo, retry, ms}) — 알림 한 줄. `undo`·`retry` 는 부를 함수,
     done(이름, 답) — 됐을 때(행·메뉴·머리를 맞춘다),
     rename 만: host(글 칸이 설 자리), buttons(「그만두기」·「이름 바꾸기」 단추를 세우나), closed() — 칸이 걷혔다.
     promote 만: anchor(판이 설 자리의 단추, 없으면 초점이 있던 것). 판의 글은 서버가 그린다(`GET /talk/<번호>/promote`).
     place 는 `data.repo`(폴더 키)가 있어야 한다 — 폴더를 고르는 판은 부르는 화면이 세운다.
   표 `OPS` 에 줄을 더하면 동작이 는다. 띄우는 동작(`retry`·`startnow`·`place`)은 못 띄웠어도 `done` 을 부른다 — 까닭은 대화 안의 안내 칸이 말한다.

   목록 옆 칸의 문서 → 목록: `postMessage({wd: 'wd-plain', what, id, …}, 같은 출처)`. what 은
     'changed'(행을 새로 받는다), 'archived'(새 대화 칸으로, 10초 되돌리기 줄 — title), 'key'(key: 'back' ←·'esc' — 초점을 목록으로,
     'next' j·'prev' k — 옆 대화로, 'undo' Ctrl+Z — 떠 있는 되돌리기 줄), 'recalled'(거둔 글을 새 대화 칸으로 — title, data 는 서버 답),
     'fresh'(새 대화 칸과 폴더 판).
   칸이 아닌 문서 → 목록: `localStorage['wd.talk.changed']`(때)와 `sessionStorage['wd.talk.undo']`({id, title, until}, 거둔 글이면 `back` 에 서버 답). */
(function () {
  var MSG = 'wd-plain', UNDO = 'wd.talk.undo', CHANGED = 'wd.talk.changed', UNDO_MS = 10000, STAY = 1000;
  var NAME_MAX = 80;                                             /* `plainchat.NAME_MAX` 와 같다(tests/test_plain_card.py) */
  var D = document, W = window;

  /* ── 순수 판단 ── */
  function opUrl(url, op) { return String(url || '').replace(/[^\/]*$/, op); }
  function refusal(r) {
    if (r && r.j && r.j.error) return String(r.j.error);
    return r && r.status ? '하지 못했다(' + r.status + ')' : '관제소에 닿지 않아 하지 못했다';
  }
  /* 「계정 여유가 생기면」으로 거는 글의 칸 — `p` 는 글 칸의 것(`scApi.parts()`). 고쳐 쓴 글이면 대신할 앞 글(`swap`, 이슈 #20705)도 싣는다. 기다리는
     첫 글에 보태거나 새로 시작하는 길에는 없다: 그 세션은 앞 글을 모른다 */
  function roomParts(p, sid) {
    var l = [['sid', sid || ''], ['when', 'sched'], ['due', 'room']];
    if (p.kf.length) l.push(['fids', p.kf.map(function (f) { return f.id; }).join(',')]);
    if (p.swap) l.push(['swap', p.swap]);
    return l;
  }
  /* 요청 시한 — 콘솔이 답 없이 붙들어도 단추가 브라우저 기본 시한(분 단위)까지 걸려 있지 않게 한다. 발사는 20초까지 걸리니 그 위로 둔다.
     시한이 지나면 요청이 끊겨 `fetch` 가 거절되고 부르는 쪽은 「닿지 않았다」로 다룬다. 돌려주는 함수를 부르면 시한을 거둔다 */
  var FETCH_MS = 45000;
  function guard(init, ms) {
    var c = typeof AbortController === 'function' ? new AbortController() : null, t = 0;
    if (c) { init.signal = c.signal; t = setTimeout(function () { c.abort(); }, ms || FETCH_MS); }
    return function () { clearTimeout(t); };
  }
  /* 덧붙이기·새로 시작의 보내기 열쇠 — 같은 내용(`sig`)을 다시 보내면 앞 열쇠를 쓴다(답이 유실돼 사람이 다시 눌러도 서버가 한 번만 한다), 내용이 바뀌었으면 새로 짓는다 */
  /* 실린 파일의 신원들 — 답을 기다리는 사이 미리 올라가 자리(`files` → `kf`)가 바뀐 파일도 같은 파일이다. `src` 는 web/sessionchat.js `srcOf` 의 꼴이다 */
  function sameFiles(p) {
    return p.files.map(function (f) { return [f.name, f.size, f.lastModified].join('|'); }).concat(p.kf.map(function (f) { return f.src || String(f.id); })).sort().join('\u0002');
  }
  function sendKey(prev, sig, mk) { return prev && prev.sig === sig ? prev : { sig: sig, n: mk() }; }
  /* 보관을 쉬게 하나 — `c` 는 ⋮ 메뉴의 갈래(`WDTalkMenu.cls`), `kind` 는 상태. 도는 중과 권한 요청·질문 카드가 떠 있는 동안이면 쉰다. 턴이 끝나고
     백그라운드 명령만 남은 것(`shell`), 글로 묻고 쉬는 것(이슈 #20618), 계정 한도·붙든 세션은 서버가 잰다 */
  function archiveRests(c, kind) { return c === 'busy' ? kind !== 'shell' : c === 'wait' && (kind === 'perm' || kind === 'perm_term' || kind === 'card'); }
  /* 읽음의 열쇠 — 답 하나에 하나. 도는 중이면 빈 글이다(아직 답이 아니다) */
  function seenKey(sig, c) { return !sig || c === 'busy' ? '' : 'k' + (sig.ended || 0); }
  /* 탭 이름의 대화 이름 자리(맨 앞 하나)만 바꾼다 — 이름이 「대」처럼 짧아도 나머지 글을 건드리지 않게 */
  function retitle(doc, old, now) { var i = old ? doc.indexOf(old) : -1; return i < 0 ? doc : doc.slice(0, i) + now + doc.slice(i + old.length); }
  /* Ctrl+Z 를 목록의 되돌리기 줄로 보내나 — 글 칸이면 되돌릴 것이 없을 때(비었고 그동안 쓴 적이 없다)만 */
  function undoGoes(field, value, typed) { return !field || (!value && !typed); }
  /* 폰에서 보관하고 목록으로 왔을 때 남은 되돌리기 시간(ms) */
  /* 고치다 만 글 — 바탕 글이 그대로일 때만 잇는다 */
  function keepLeft(left, old) { return left && left.old === old ? left : null; }
  function undoLeft(raw, now) {
    var o = null;
    try { o = JSON.parse(raw || ''); } catch (e) { return null; }
    if (!o || !(+o.id > 0)) return null;
    var ms = Math.min(UNDO_MS, (+o.until || 0) - now);
    if (ms <= 500) return null;
    var u = { id: +o.id, title: String(o.title || ''), ms: ms };
    if (o.back && typeof o.back === 'object') u.back = o.back;
    if (o.gone) u.gone = true;
    return u;
  }

  /* 「이 됐다」·「가 됐다」 — 번호 끝 숫자를 읽는 소리의 받침 */
  function became(id) { return '이슈 #' + id + (/[013678]$/.test(String(id)) ? ' 이' : ' 가') + ' 됐다'; }

  function post(url, data, token) {
    var parts = ['token=' + encodeURIComponent(token || '')];
    Object.keys(data || {}).forEach(function (k) { parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(data[k])); });
    var init = { method: 'POST', body: parts.join('&'), credentials: 'same-origin',
      headers: { 'Accept': 'application/json', 'Content-Type': 'application/x-www-form-urlencoded' } }, done = guard(init);
    return fetch(url, init).then(function (r) {
      return r.json().then(function (j) { done(); return { status: r.status, j: j || {} }; }, function () { done(); return { status: r.status, j: {} }; });
    }, function () { done(); return { status: 0, j: {} }; });
  }

  /* ── 동작 표 ── */
  var flying = {};
  function send(op, ctx, data) {
    var key = ctx.id + '/' + op;
    if (flying[key]) return Promise.resolve(null);               /* 겹쳐 누름 */
    flying[key] = true;
    return post(opUrl(ctx.url, op), data, ctx.token).then(function (r) {
      delete flying[key];
      if (r.status === 200 && r.j.ok) { if (ctx.done) ctx.done(op, r.j); return r.j; }
      ctx.note(refusal(r), { bad: true, retry: r.status ? null : function () { run(op, ctx, data); } });
      return null;
    });
  }
  function simple(op, said, back) {
    return function (ctx, data, quiet) {
      return send(op, ctx, data).then(function (j) {
        if (j && !quiet && said) ctx.note(said, back ? { undo: function () { run(back, ctx, null, true); }, ms: j.undo_sec ? j.undo_sec * 1000 : UNDO_MS } : {});
        return !!j;
      });
    };
  }
  /* 세션을 띄우는 동작 — 못 띄운 것도 200 이고 안내 칸이 새 까닭으로 바뀐다. 발사는 20초까지 걸린다 */
  function launch(op, said) {
    return function (ctx, data, quiet) {
      var key = ctx.id + '/launch';
      if (flying[key]) return Promise.resolve(false);
      flying[key] = true;
      return post(opUrl(ctx.url, op), data, ctx.token).then(function (r) {
        delete flying[key];
        var j = r.j, sat = r.status === 200 && (j.ok || j.fail_kind);
        if (!sat) { ctx.note(refusal(r), { bad: true, retry: r.status ? null : function () { run(op, ctx, data); } }); return false; }
        if (ctx.done) ctx.done(op, j);
        if (!j.ok) ctx.note('세션이 또 안 떴다. 쓴 글은 그대로 있다', { bad: true }); else if (said && !quiet) ctx.note(said);
        return !!j.ok;
      });
    };
  }
  function saveName(ctx, title, quiet) {
    var old = ctx.title;
    return send('rename', ctx, { title: title }).then(function (j) {
      if (!j) return false;
      ctx.title = j.title;
      if (!quiet) ctx.note('이름을 바꿨다', { ms: UNDO_MS, undo: function () { saveName(ctx, old, true); } });
      return true;
    });
  }

  /* ── 판 — 폰은 셸 시트(`esqSheet`, 끌어 닫기·뒤로 가기), 넓은 창은 연 단추 곁의 칸. 속은 서버가 그린 조각이다 ── */
  var PHONEQ = '(max-width:1179px) and (pointer:coarse),(max-width:767px)', pane = null;
  function shut(quiet) {
    var p = pane;
    if (!p) return;
    pane = null;
    if (p.sheet) { if (W.esqSheet.isOpen()) W.esqSheet.close(); } else { D.removeEventListener('keydown', p.key, true); D.removeEventListener('pointerdown', p.out, true); p.el.remove(); }
    if (!quiet && p.from && p.from.isConnected) p.from.focus({ preventScroll: true });
  }
  function place(el, a) {
    var r = a && a.getClientRects().length ? a.getBoundingClientRect() : null, w = D.documentElement.clientWidth, h = W.innerHeight;
    if (!r) { el.style.top = '64px'; el.style.right = '16px'; return; }
    var tall = el.offsetHeight, left = Math.min(Math.max(8, r.right > w / 2 ? r.right - el.offsetWidth : r.left), w - el.offsetWidth - 8);
    var under = h - r.bottom - 16, over = r.top - 16, down = tall <= under || under >= over;
    el.style.left = Math.max(8, left) + 'px';
    el.style.maxHeight = Math.max(160, down ? under : over) + 'px';
    if (down) el.style.top = (r.bottom + 8) + 'px'; else el.style.bottom = (h - r.top + 8) + 'px';
  }
  function panel(html, label, from) {
    var p = { from: from, sheet: W.matchMedia(PHONEQ).matches && !!W.esqSheet }, box;
    shut(true);
    if (p.sheet) {
      pane = p;
      W.esqSheet.open('<div class="po-sh">' + html + '</div>', { label: label, from: from, onClose: function () { if (pane === p) pane = null; } });
      box = D.querySelector('.sheet .po-sh');
    } else {
      box = p.el = D.createElement('div');
      box.className = 'po-pop';
      box.setAttribute('role', 'dialog');
      box.setAttribute('aria-label', label);
      box.innerHTML = html;
      D.body.appendChild(box);
      place(box, from);
      p.key = function (e) {                                     /* 열린 판이 Esc 를 먼저 받는다 — 흐름이나 목록으로 가지 않게 */
        if (e.key !== 'Escape' || e.isComposing || e.keyCode === 229) return;
        e.preventDefault(); e.stopImmediatePropagation(); shut();
      };
      p.out = function (e) { if (!box.contains(e.target)) shut(true); };
      D.addEventListener('keydown', p.key, true);
      D.addEventListener('pointerdown', p.out, true);
      pane = p;
    }
    if (!box) return null;
    box.addEventListener('keydown', function (e) { if (e.key !== 'Escape' && e.key !== 'Tab') e.stopPropagation(); });      /* 화면의 글쇠가 같이 듣지 않게 */
    box.addEventListener('click', function (e) { if (e.target.closest('[data-po-close]')) shut(); });
    var first = box.querySelector('input,a[href]') || box.querySelector('.po-h');
    if (first) first.focus({ preventScroll: true });
    return box;
  }
  /* 판의 속을 받아 연다 → Promise<그릇 또는 null>. 겹쳐 누르면 처음 것만 */
  var asking = false;
  function openPanel(url, label, from, note) {
    if (asking) return Promise.resolve(null);
    asking = true;
    /* 가 닿지 않는 서버에서 `asking` 이 영영 안 풀리지 않게 시간을 건다 */
    var lim = W.AbortSignal && W.AbortSignal.timeout ? { signal: W.AbortSignal.timeout(10000) } : {};
    return fetch(url, Object.assign({ credentials: 'same-origin' }, lim)).then(function (r) {
      return r.text().then(function (t) { return t.indexOf('class="po-pn"') >= 0 ? t : Promise.reject(r.status); });
    }).then(function (t) { asking = false; return panel(t, label, from); }, function (s) {
      asking = false;
      note(typeof s === 'number' ? '열지 못했다(' + s + ')' : '관제소에 닿지 않아 열지 못했다', { bad: true, retry: function () { openPanel(url, label, from, note); } });
      return null;
    });
  }

  function toIssue(ctx, title, quiet) {
    var t0 = Date.now();
    return send('promote', ctx, { title: title }).then(function (j) {
      if (!j) return false;
      /* 서버는 요청을 처리한 때부터 10초를 잰다 — 응답이 오는 데 든 시간을 빼야 끝자락에 눌러도 서버가 받는다 */
      var ms = Math.max(0, j.undo_sec * 1000 - (Date.now() - t0));
      ctx.title = j.title;
      if (!quiet) ctx.note(became(ctx.id), { ms: ms, undo: function () {
        send('unpromote', ctx).then(function (b) {
          if (!b) return;
          ctx.title = b.title;
          ctx.note('대화로 되돌렸다');
        });
      } });
      return true;
    });
  }
  /* 「이슈로 바꾸기」 확인 판 — 제목을 고치고 채운 단추 하나로 바꾼다. 거절은 판 안에 적고 쓴 제목을 남긴다(시트가 알림 줄을 가린다) */
  function askIssue(ctx) {
    var from = ctx.anchor || D.activeElement;
    return openPanel(opUrl(ctx.url, 'promote'), '이슈로 바꾸기', from, ctx.note).then(function (box) {
      var f = box && box.querySelector('form.po-pf');
      if (!f) return !!box;
      var i = f.elements.title, err = f.querySelector('.po-err'), go = f.querySelector('[type=submit]');
      if (W.wdKeep) W.wdKeep.restore(f);                          /* 고치던 제목 — 폼의 `data-draft`(web/keep.js) */
      i.setSelectionRange(i.value.length, i.value.length);
      f.addEventListener('keydown', function (e) { if (e.key === 'Enter' && (e.isComposing || e.keyCode === 229)) e.preventDefault(); });
      f.addEventListener('submit', function (e) {
        var c = Object.create(ctx), v = i.value.trim();
        e.preventDefault();
        if (go.disabled) return;
        function bad(t) { err.textContent = t; err.hidden = false; i.focus(); }
        if (!v) { bad('제목이 비었다'); return; }
        go.disabled = true;
        c.note = function (t, o) { if (o && o.bad) bad(t); else ctx.note(t, o); };
        c.done = function (op, j) { c.note = ctx.note; c.done = ctx.done; if (W.wdKeep) W.wdKeep.done(f); shut(); if (ctx.done) ctx.done(op, j); };      /* 판을 닫는 것은 바꾼 한 번뿐 — 되돌릴 때 떠 있는 다른 판을 닫지 않는다 */
        toIssue(c, v).then(function () { go.disabled = false; });
      });
      return true;
    });
  }

  /* 「지우기」 확인 판(이슈 #20618) — 되돌릴 수 없어 늘 묻는다. 지운 뒤의 자리와 알림은 `ctx.done` 이 맡는다. 거절은 판 안에 적는다 */
  function askDelete(ctx) {
    return openPanel(opUrl(ctx.url, 'delete'), '대화 지우기', ctx.anchor || D.activeElement, ctx.note).then(function (box) {
      var f = box && box.querySelector('form.po-df');
      if (!f) return !!box;
      var err = f.querySelector('.po-err'), go = f.querySelector('[type=submit]');
      f.addEventListener('submit', function (e) {
        var c = Object.create(ctx);
        e.preventDefault();
        if (go.disabled) return;
        go.disabled = true;
        err.hidden = true;
        c.note = function (t) { err.textContent = t; err.hidden = false; };
        c.done = function (op, j) { shut(true); if (ctx.done) ctx.done(op, j); };
        send('delete', c).then(function () { go.disabled = false; });
      });
      return true;
    });
  }

  var OPS = {
    'delete': function (ctx) { return askDelete(ctx); },
    /* `data.title` 을 주면 묻지 않고 바꾼다 */
    promote: function (ctx, data, quiet) { return data ? toIssue(ctx, data.title, quiet) : askIssue(ctx); },
    pin: simple('pin', '고정했다', 'unpin'),
    unpin: simple('unpin', '고정을 풀었다', 'pin'),
    archive: simple('archive', '대화를 보관했다', 'unarchive'),
    unarchive: simple('unarchive', '목록으로 되돌렸다'),
    retry: launch('retry'),
    startnow: launch('startnow'),
    place: function (ctx, data, quiet) { return data && data.repo ? launch('place', '폴더를 바꿨다')(ctx, data, quiet) : Promise.resolve(false); },
    unrecall: simple('unrecall', ''),
    edit: function (ctx, data) { return send('edit', ctx, data).then(Boolean); },
    seen: function (ctx) { return send('seen', ctx).then(Boolean); },
    /* `data.title` 을 주면 바로 고치고, 안 주면 제자리에 글 칸을 세운다 */
    rename: function (ctx, data, quiet) {
      if (data) return saveName(ctx, data.title, quiet);
      edit(ctx);
      return Promise.resolve(true);
    }
  };
  function run(op, ctx, data, quiet) {
    var f = Object.prototype.hasOwnProperty.call(OPS, op) ? OPS[op] : null;
    return f ? f(ctx, data || null, !!quiet) : Promise.resolve(false);
  }

  /* 이름 칸 — Enter 저장, Esc 그만두기. 글자를 조합하는 중의 Enter·Esc 는 자판 것이다. 단추가 없는 꼴(머리 제목 자리)은 칸을 떠나면 저장한다
     (되돌리기 줄이 선다). 거절되면 칸과 쓴 글이 그대로 남는다 */
  function edit(ctx) {
    var host = ctx.host, old = ctx.title, f, i, over = false, going = false;
    if (!host) return;
    f = host.querySelector('form.po-rn');
    if (f) { f.querySelector('input').focus(); return; }
    f = D.createElement('form');
    f.className = 'po-rn';
    f.noValidate = true;
    f.innerHTML = '<input type="text" aria-label="대화 이름" maxlength="' + NAME_MAX + '" autocomplete="off" enterkeyhint="done">'
      + (ctx.buttons ? '<button type="button" class="btn ghost" data-po-no>그만두기</button><button type="submit" class="btn pri">이름 바꾸기</button>' : '');
    i = f.querySelector('input');
    /* 쓰던 이름을 이 기기에 남긴다 — 그새 이름이 바뀌었으면 버린다 */
    var K = W.wdKeep, KEY = 'plain-name:' + ctx.id, left = K && K.get(KEY);
    i.value = left && left.base === old ? left.v : old;
    i.addEventListener('input', function () { if (K) K.own(f, i.value === old ? (K.del(KEY), true) : K.set(KEY, i.value, old)); });
    if (K) K.own(f, true);
    host.appendChild(f);
    host.classList.add('po-on');
    function close() {
      if (over) return;
      over = true;
      if (K) K.del(KEY);
      var had = f.contains(D.activeElement);
      f.remove();
      host.classList.remove('po-on');
      if (ctx.closed) ctx.closed(had);
    }
    function save(leaving) {
      var v = i.value.trim();
      if (over || going) return;
      if (v === old || (leaving && !v)) { close(); return; }
      going = true;
      saveName(ctx, v).then(function (ok) {
        going = false;
        if (ok) close(); else if (!leaving) i.focus();
      });
    }
    f.addEventListener('submit', function (e) { e.preventDefault(); save(false); });
    f.addEventListener('keydown', function (e) {
      e.stopPropagation();                                       /* 화면의 글쇠(Esc 로 흐름·목록 가기)가 같이 듣지 않게 */
      if (e.isComposing || e.keyCode === 229) { if (e.key === 'Enter') e.preventDefault(); return; }
      if (e.key === 'Escape') { e.preventDefault(); close(); }
    });
    f.addEventListener('click', function (e) {
      e.stopPropagation();
      if (e.target.closest('[data-po-no]')) close();
    });
    if (!ctx.buttons) i.addEventListener('blur', function () { if (!D.hidden) save(true); });
    i.focus();
    i.select();
  }

  var API = W.wdPlainOps = { OPS: OPS, run: run, post: post, edit: edit, panel: openPanel, framed: false, send: function () {}, mirror: function () {}, undo: function () { return false; }, MSG: MSG, UNDO_MS: UNDO_MS,
    _p: { opUrl: opUrl, refusal: refusal, archiveRests: archiveRests, seenKey: seenKey, undoLeft: undoLeft, keepLeft: keepLeft, became: became, retitle: retitle, undoGoes: undoGoes, sendKey: sendKey, sameFiles: sameFiles, guard: guard, roomParts: roomParts } };

  /* 칸 문서 `w` 의 Esc 가운데 그 문서의 층들이 안 먹은 것만 `send('esc')` */
  function escKey(w, send) {
    w.addEventListener('keydown', function (e) {
      var kb = w._kb0;
      if (e.key !== 'Escape' || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.repeat || !kb || kb.isEdit(e.target) || w.document.querySelector('dialog[open]')) return;
      if (kb.takeEsc(e)) send('esc');
    });
  }

  /* ── 목록 화면 ── */
  function list(pc) {
    var frame = pc.querySelector('#pc-frame');
    function sel() { return +pc.getAttribute('data-sel') || 0; }
    function row(id) { return pc.querySelector('.pc-row[data-id="' + (+id || 0) + '"]'); }
    function again() { return W.wdPlain.list(); }
    function ctx(id, title) {
      var tok = pc.querySelector('input[name=token]');
      return { id: id, title: title, token: tok ? tok.value : '', url: pc.getAttribute('data-item').replace(/0$/, id + '/'), note: toast,
        done: function (op, j) { if (op === 'delete') { deleted(id); return; } again(); mirror(id, op, j); } };
    }
    /* 목록에서 고친 것을 열린 칸의 머리와 메뉴에도 */
    function mirror(id, op, j) {
      if (sel() !== id) return;
      try { frame.contentWindow.wdPlainOps.mirror(id, op, j); } catch (e) { /* 아직 안 실린 칸 — 실리면 새 값이다 */ }
    }
    function toast(t, o) {
      o = o || {};
      if (!W.esqSwipe) return;
      W.esqSwipe.toast(t, o.undo || null, 0, null, o.ms || (o.bad ? 6000 : 4000));
      /* 새 대화의 글 칸(폰은 그 위 폴더 줄까지)을 덮지 않게 그 위에 세운다 */
      var els = D.querySelectorAll('body>.nx-toast'), el = els[els.length - 1];
      var opts = pc.querySelector('.pc-opts'), text = pc.querySelector('#pc-text');
      var r = opts && opts.getClientRects()[0] || text && text.getClientRects()[0];
      if (el && r && r.top > 80) el.style.bottom = (D.documentElement.clientHeight - r.top + 8) + 'px';
    }
    function archived(id, title, ms) {
      var c = ctx(id, title), opened = sel() === id;
      if (opened) W.wdPlain.fresh();
      again();
      toast('대화를 보관했다', { ms: ms || UNDO_MS, undo: function () {
        run('unarchive', c, null, true).then(function (ok) {
          var t = pc.querySelector('#pc-text');
          if (ok && opened && !sel() && t && !t.value.trim()) W.wdPlain.open(id);      /* 그새 새 글을 쓰고 있으면 자리를 안 뺏는다 */
        });
      } });
    }
    /* 지운 대화가 옆 칸에 열려 있으면 새 대화 칸으로 — 되돌리기는 없다 */
    function deleted(id) {
      if (sel() === id) W.wdPlain.fresh();
      again();
      toast('대화를 지웠다');
    }
    /* 거둔 글을 새 대화 칸으로 — 10초 안에 되돌리면 칸은 앞 글로, 대화는 다시 여유를 기다린다(판단 37) */
    function recalled(id, title, j, ms) {
      var c = ctx(id, title), back = W.wdPlain.take(id, j);
      again();
      toast('보내지 않고 거뒀다. 글은 글 칸에 있다', { ms: ms || UNDO_MS, undo: function () {
        run('unrecall', c, null, true).then(function (ok) { if (ok && back()) W.wdPlain.open(id); });
      } });
    }
    /* 초점을 목록으로 — 두 칸이면 고른 행, 한 칸이면 「뒤로」 와 같다 */
    function toList() {
      var back = pc.querySelector('[data-pc-back]'), r = row(sel()) || pc.querySelector('.pc-row');
      if (back && back.getClientRects().length) back.click();
      else if (r) { r.focus({ preventScroll: true }); r.scrollIntoView({ block: 'nearest' }); }
    }
    function key(k) {
      if (k === 'back' || k === 'esc') toList();
      else if (k === 'undo') { if (W.wdPlainRow) W.wdPlainRow.undo(); }
      else if (W.wdPlainRow) W.wdPlainRow.step(k === 'next' ? 1 : k === 'prev' ? -1 : 0);
    }
    W.addEventListener('message', function (e) {
      var m = e.data;
      if (!m || m.wd !== MSG || e.origin !== location.origin || !frame || e.source !== frame.contentWindow) return;
      if (m.what === 'changed') again();
      else if (m.what === 'archived') archived(+m.id, String(m.title || ''));
      else if (m.what === 'deleted') deleted(+m.id);
      else if (m.what === 'recalled') recalled(+m.id, String(m.title || ''), m.data || {});
      else if (m.what === 'fresh') W.wdPlain.fresh(true);
      else if (m.what === 'key') key(m.key);
    });
    API.list = { ctx: ctx, toast: toast, archived: archived, key: key, escKey: escKey };      /* 행 메뉴와 밀기(web/plainrow.js) */
    function arrived() {
      var raw = null, u;
      try { raw = sessionStorage.getItem(UNDO); } catch (e) {}
      if (!raw || D.hidden) return;
      try { sessionStorage.removeItem(UNDO); } catch (e) {}
      u = undoLeft(raw, Date.now());
      if (u && u.gone) deleted(u.id); else if (u && u.back) recalled(u.id, u.title, u.back, u.ms); else if (u) archived(u.id, u.title, u.ms);
    }
    W.addEventListener('storage', function (e) {
      if (e.key === UNDO) arrived(); else if (e.key === CHANGED && !D.hidden) again();
    });
    W.addEventListener('pageshow', arrived);
    D.addEventListener('visibilitychange', arrived);
  }

  /* ── 대화 면 ── */
  /* 커밋 줄의 「바뀐 파일」 — 이슈가 된 대화의 화면에도 선다(그 화면에는 대화의 ⋮ 줄이 없다) */
  function panels(root) {
    root.addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('[data-pc-panel]') : null;
      if (b) openPanel(b.getAttribute('data-pc-panel'), '바뀐 파일', b, function (t, o) {
        if (root.tkMenu) root.tkMenu.note({ t: t, bad: true, retry: true }, o);
        else if (W.esqSwipe) W.esqSwipe.toast(t, null, 0, null, 6000);       /* 알림 줄이 없는 화면(이슈가 된 대화)도 열기 실패를 말한다 */
      });
    });
  }
  function talk(root) {
    var api = root.scApi, menu = root.querySelector('.tk-menu'), first = root.querySelector('[data-pc-op]');
    if (!api || !menu || !first) return;
    /* 목록 옆 칸인가 — 이슈 창도 같은 표지(`iwin`)로 이 문서를 싣는다. 거기에는 ← 와 보관을 받아 줄 목록이 없다 */
    function inList() { try { return W.parent !== W && !!W.parent.document.getElementById('pc'); } catch (e) { return false; } }
    var framed = D.body.classList.contains('iwin') && inList(), id = +root.getAttribute('data-iid');
    var tt = root.querySelector('.tk-title'), head = root.querySelector('.hd'), tok = root.querySelector('input[name=token]');
    function coarse() { return W.matchMedia('(pointer:coarse)').matches; }
    function cls() { return W.WDTalkMenu.cls(api.state()); }
    function tell(what, more) {
      var m = { wd: MSG, what: what, id: id };
      Object.keys(more || {}).forEach(function (k) { m[k] = more[k]; });
      W.parent.postMessage(m, location.origin);
    }
    function changed() {
      if (framed) tell('changed');
      else try { localStorage.setItem(CHANGED, String(Date.now())); } catch (e) {}
    }
    API.framed = framed;
    API.send = function (key) { if (framed) tell('key', { key: key }); };

    var ctx = { id: id, url: first.getAttribute('data-pc-url'), token: tok ? tok.value : '', title: tt ? tt.textContent : D.title };
    ctx.note = function (t, o) {
      o = o || {};
      if (root.tkMenu) root.tkMenu.note({ t: t, bad: !!o.bad, undo: !!o.undo, retry: !!o.retry }, o);
      else if (W.esqSwipe) W.esqSwipe.toast(t, o.undo || null, 0, null, o.ms || (o.bad ? 6000 : 4000));
    };
    function took(op, j) {
      if (op === 'pin' || op === 'unpin') pinRow(op === 'pin');
      else if (op === 'rename') named(j.title);
      else if (op === 'place') placed(j.place);
      else if (op === 'archive' || op === 'unarchive') archRow(op === 'archive');
      else if (op === 'promote' || op === 'unpromote') { named(j.title); issue(op === 'promote' ? j.undo_sec * 1000 : 0); }
    }
    API.mirror = function (n, op, j) { if (n === id) took(op, j); };
    /* 이 칸 문서에 떠 있는 되돌리기 줄(`.tk-note` 의 「되돌리기」)을 누른다 — 칸 안에서 바꾼 것(이슈로 바꾸기·이름·고정 …)의 줄은 칸 문서에 선다.
       목록 문서의 Ctrl+Z 도 이 길로 온다(`web/plainrow.js` `K.undo`). 누를 줄이 없으면 거짓 */
    API.undo = function () {
      var b = D.querySelector('.tk-note [data-tn=undo]');
      if (!b) return false;
      b.click();
      return true;
    };
    ctx.done = function (op, j) {
      if (op === 'delete') { if (framed) tell('deleted'); else { changed(); leave(null, true); } return; }
      took(op, j);
      if (op === 'archive' && (framed || coarse())) return;       /* 옮겨 가는 쪽이 알린다 */
      changed();
    };
    ctx.closed = function (had) {
      var b = [root.querySelector('.tk-dmore'), root.querySelector('.tk-hmore')].filter(function (x) { return x && x.getClientRects().length; })[0];
      if (had && b) b.focus({ preventScroll: true });
    };

    /* 화면 맞추기 */
    function item(a, b) { return menu.querySelector('[data-pc-op="' + a + '"],[data-pc-op="' + b + '"]'); }
    function turn(b, op, label) {
      b.setAttribute('data-pc-op', op);
      b.setAttribute('data-pc-url', opUrl(ctx.url, op));
      b.querySelector('.l').textContent = label;
    }
    function pinRow(on) {
      var b = item('pin', 'unpin');
      if (!b) return;
      turn(b, on ? 'unpin' : 'pin', on ? '고정 풀기' : '고정');
      b.setAttribute('aria-checked', String(on));
      b.querySelector('.msr').classList.toggle('msr--fill', on);
    }
    function archRow(on) {
      var b = item('archive', 'unarchive');
      if (!b) return;
      turn(b, on ? 'unarchive' : 'archive', on ? '목록으로 되돌리기' : '보관');
      b.querySelector('.msr').textContent = on ? 'undo' : 'inventory_2';
      var x = menu.querySelector('[data-pc-op="delete"]');
      if (x) x.hidden = !on;
      rest();
    }
    function rehead() { try { if (W.parent !== W && W.parent.wdStage && W.parent.wdStage.reread) W.parent.wdStage.reread(W); } catch (e) {} }
    function named(t) {
      var one = root.querySelector('.tk-tt1');
      if (tt) {
        tt.title = t;
        if (tt.firstChild && tt.firstChild.nodeType === 3) tt.firstChild.nodeValue = t; else tt.insertBefore(D.createTextNode(t), tt.firstChild);
      }
      if (one) one.textContent = t;
      D.title = retitle(D.title, ctx.title, t);
      ctx.title = t;
      if (D.body.hasAttribute('data-stage-title')) {              /* 폰 단계 껍데기의 머리는 칸이 실릴 때만 읽는다 */
        D.body.setAttribute('data-stage-title', t);
        rehead();
      }
    }
    /* 머리의 폴더 글 — 넓은 창은 제목 앞, 폰은 부제(뿌리의 `data-place` 를 읽는다) */
    function placed(t) {
      var p = root.querySelector('.tk-plc');
      if (!t) return;
      root.setAttribute('data-place', t);
      if (p) p.lastChild.nodeValue = t;
      face();
    }
    /* 이슈가 된 뒤 — 되돌릴 수 있는 동안은 이 화면 그대로 두고(되돌리기 줄이 선다) 지나면 다시 실어 이슈의 대화 화면(머리의 번호, 정보·대화 탭)으로
       선다. 글을 쓰는 중이거나 판·창이 떠 있으면 손이 쉴 때까지 미룬다. 쓰던 글은 기기에 남아 새 화면이 되살린다 */
    var turning = 0, typed = 0;
    root.addEventListener('input', function () { typed = Date.now(); });
    /* 저장하지 않는 칸(결정 카드 답 글, 이름 바꾸기, 다시 챙길 날 폼)에 쓰던 글이 있나 — 글 칸(`.sc-form`)은 기기에 남으니 뺀다 */
    function unsaved() {
      return [].some.call(root.querySelectorAll('textarea,input[type=text]'), function (x) { return x.value && !x.closest('.sc-form'); });
    }
    function issue(left) {
      clearTimeout(turning);
      [].forEach.call(root.querySelectorAll('[data-pc-op=promote]'), function (b) { if (left) b.setAttribute('aria-disabled', 'true'); else b.removeAttribute('aria-disabled'); });
      if (!left) return;
      turning = setTimeout(function again() {
        if (Date.now() - typed < 3000 || pane || D.querySelector('dialog[open]') || unsaved()) { turning = setTimeout(again, 1000); return; }
        location.reload();
      }, left + 300);
    }
    /* 「보관」은 답을 마친 뒤에만 — 메뉴를 열 때와 상태가 바뀔 때 정한다 */
    function rest() {
      var b = menu.querySelector('[data-pc-op=archive]'), any = menu.querySelector('.po-why'), c = cls(), off = !!b && archiveRests(c, api.state().kind);
      var word = c === 'wait' ? '답한 뒤에' : '답을 마친 뒤에';
      if (any) any.textContent = word;
      if (any && (!off || any.parentNode !== b)) any.remove();
      if (!b) { var u = menu.querySelector('[data-pc-op=unarchive]'); if (u) u.removeAttribute('aria-disabled'); return; }
      if (!off) { b.removeAttribute('aria-disabled'); return; }
      b.setAttribute('aria-disabled', 'true');
      if (!b.querySelector('.po-why')) {
        var s = D.createElement('span');
        s.className = 'dim po-why';
        s.textContent = word;
        b.appendChild(s);
      }
    }

    /* 폰은 보관하면 목록으로 간다. 되돌리기 줄은 목록이 세운다. 앞 화면이 목록이면 뒤로, 아니면 목록을 연다 */
    function leave(back, gone) {
      var a = root.querySelector('a.tk-back[href]'), S = W.wdStage, home = a ? a.pathname : opUrl(ctx.url, '').replace(/\/\d+\/$/, '');
      var base = W.WD_BASE || '', ref = S && S.ref ? base + String(S.ref).split(/[?#]/)[0] : '';
      try { sessionStorage.setItem(UNDO, JSON.stringify({ id: id, title: ctx.title, until: Date.now() + UNDO_MS, back: back || null, gone: !!gone })); } catch (e) {}
      var under = '';
      try { if (W.parent !== W && W.parent.wdStage && W.parent.wdStage.under) under = base + W.parent.wdStage.under(W); } catch (e) {}
      if (under === home) W.history.back();                      /* 폰 껍데기 — 바로 아래가 목록이면 한 단계 나간다(목록을 또 쌓지 않게) */
      else if (a && ref === home) a.click(); else location.replace(a ? a.href : home);
    }
    function act(op, b) {
      if (op === 'promote' || op === 'delete') {                                    /* 메뉴와 서랍은 누르면 닫힌다 — 판은 보이는 손잡이 곁에 선다 */
        ctx.anchor = b && b.classList.contains('po-lnk') ? b : [root.querySelector('.tk-dmore'), root.querySelector('.tk-hmore'), root.querySelector('.tk-plus')]
          .filter(function (x) { return x && x.getClientRects().length; })[0];
        return run(op, ctx);
      }
      if (op === 'rename') {
        var wide = tt && tt.getClientRects().length, bar = root.querySelector('.po-bar');
        if (!wide && !bar) { bar = D.createElement('div'); bar.className = 'po-bar'; head.parentNode.insertBefore(bar, head.nextSibling); }
        ctx.host = wide ? tt : bar;
        ctx.buttons = !wide;
        return run('rename', ctx);
      }
      if (op === 'place') return pick(b);
      if (op !== 'archive' || !(framed || coarse())) return run(op, ctx);
      return run('archive', ctx, null, true).then(function (ok) {
        if (ok) { if (framed) tell('archived', { title: ctx.title }); else leave(); }
        return ok;
      });
    }
    root.addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('[data-pc-op]') : null;
      if (!b || b.getAttribute('aria-disabled') === 'true') return;
      act(b.getAttribute('data-pc-op'), b);
    });
    /* ── 세션이 없는 대화 — 안내 칸의 단추와 글 칸(서버 `talkview._card_html`·`_card_send`) ── */
    var form = root.querySelector('form.sc-form'), roomLine = null, was = null, going = false, sentKey = null;
    function frag() { var f = root.querySelector('.sc-frag'); return f ? f.dataset : {}; }
    function handle(b) { return b && b.getClientRects().length && !b.closest('.tk-menu') ? b : root.querySelector('[data-pc-do=place]') || root.querySelector('.tk-hmore'); }
    /* 폴더를 고르는 판 — 고르면 바로 다시 간다(판단 23). 시작한 대화의 폴더는 못 바꾸니 새 대화 칸으로 간다 */
    function pick(b) {
      var t = root.querySelector('template.po-places'), box;
      if (!t) { if (framed) tell('fresh'); else location.href = opUrl(ctx.url, '').replace(/\/\d+\/$/, '') + '#new'; return Promise.resolve(true); }
      box = panel('<div class="po-pn"><h3 class="po-h" tabindex="-1">어느 폴더에서 시작하나</h3><div class="po-pl">' + t.innerHTML + '</div></div>', '폴더 바꾸기', handle(b));
      if (box) box.addEventListener('click', function (e) {
        var x = e.target.closest('[data-repo]');
        if (x && !x.disabled) { shut(); work('place', { repo: x.getAttribute('data-repo') }); }
      });
      return Promise.resolve(!!box);
    }
    /* 띄우는 동안 안내 칸의 단추를 쉰다 — 조각이 새로 오면 새 단추다 */
    function work(op, data) {
      var bs = root.querySelectorAll('.pc-card [data-pc-do]');
      going = true;
      [].forEach.call(bs, function (x) { x.setAttribute('aria-disabled', 'true'); });
      root.classList.add('pc-going');
      return run(op, ctx, data).then(function (ok) {
        going = false;
        root.classList.remove('pc-going');
        [].forEach.call(bs, function (x) { x.removeAttribute('aria-disabled'); });
        api.refresh();
        return ok;
      });
    }
    /* 고치다 만 글 `{old, t}` — 바깥 누름, Esc, 시트 끌어 닫기는 판만 닫고 글은 다음에 열 때 되살린다. 「그만두기」와 저장이 비우고, 바탕 글이 그새 바뀌었으면
       버린다. 화면을 떠나도 남게 기기에 적는다(web/keep.js, 이슈 #20683) — `left` 는 못 적었을 때만 든다 */
    var left = null, KEEP = 'plain-send:' + ctx.id;
    function saved() {
      var e = W.wdKeep && W.wdKeep.get(KEEP);
      return e ? { old: e.base, t: e.v, at: e.at } : left;
    }
    function forget() { left = null; if (W.wdKeep) W.wdKeep.del(KEEP); }
    function stash(old, t) {
      if (t === old) { forget(); return true; }
      var ok = !!W.wdKeep && W.wdKeep.set(KEEP, t, old);
      left = ok ? null : { old: old, t: t };
      return ok;
    }
    function rewrite(b) {
      var mine = root.querySelector('[data-pc-mine]'), old = mine ? mine.textContent : '';
      var box = panel('<div class="po-pn"><form class="po-pf"><label class="po-fl"><span>보낼 글</span><textarea name="text" rows="6"></textarea></label><p class="po-err" role="alert" hidden></p>'
        + '<div class="po-acts"><button type="button" class="btn ghost" data-po-close>그만두기</button><button type="submit" class="btn pri">글 고치기</button></div></form></div>', '글 고치기', b);
      var f = box && box.querySelector('form'), t, err, go;
      if (!f) return;
      t = f.elements.text; err = f.querySelector('.po-err'); go = f.querySelector('[type=submit]');
      var was = keepLeft(saved(), old);
      if (!was) forget();
      t.value = was ? was.t : old; t.focus(); t.setSelectionRange(t.value.length, t.value.length);
      if (W.wdKeep) {
        W.wdKeep.own(f, true);                                              /* 남긴 칸 — 화면을 떠날 때 묻지 않는다 */
        if (was && was.at) {
          var ln = W.wdKeep.line(was.at, function () { forget(); t.value = old; ln.remove(); W.wdKeep.own(f, true); if (!coarse()) t.focus(); });
          f.insertBefore(ln, f.firstChild);
        }
      }
      t.addEventListener('input', function () { var ok = stash(old, t.value); if (W.wdKeep) W.wdKeep.own(f, ok); });
      box.querySelector('[data-po-close]').addEventListener('click', forget);
      t.addEventListener('keydown', function (e) { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); f.requestSubmit(); } });
      f.addEventListener('submit', function (e) {
        var c = Object.create(ctx), sent = t.value;
        e.preventDefault();
        if (go.disabled) return;
        go.disabled = true;
        c.note = function (x) { err.textContent = x; err.hidden = false; };      /* 거절은 판 안에 — 고친 글이 남는다 */
        run('edit', c, { text: sent }).then(function (ok) {
          go.disabled = false;
          if (!ok) return;
          var now = saved();
          if (now && now.t === sent) forget();                                /* 보내는 사이 고친 글은 새 글이다 */
          shut(); api.refresh();
        });
      });
    }
    function recall() {
      return send('recall', ctx).then(function (j) {
        if (!j) { api.refresh(); return; }
        if (framed) tell('recalled', { title: ctx.title, data: j }); else leave(j);
      });
    }
    root.addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('[data-pc-do]') : null, op = b && b.getAttribute('data-pc-do');
      if (!b || going || b.getAttribute('aria-disabled') === 'true') return;
      if (op === 'place') pick(b); else if (op === 'edit') rewrite(b); else if (op === 'recall') recall(); else work(op);
    });
    /* 글 칸이 보내는 길 — 기다리는 글에는 보태고(`add`), 기록이 지워졌으면 새로 시작하고(`restart`), 멈춘 대화에 여유가 없으면 지금 예약 발송의
       「계정 여유가 생기면」(`due=room`)으로 건다. 그 밖은 건드리지 않는다 */
    function mine() { var d = frag(); return d.card === 'hold' || d.card === 'gone' || d.later === '1'; }
    function sendHere() {
      var d = frag(), p = api.parts(), fd = new FormData(), url = form.getAttribute('action'), sched = !d.card;
      if (going) return;
      if (!p.text.trim() && !p.files.length && !p.kf.length) { ctx.note('보낼 글이나 파일이 없다', { bad: true }); return; }
      if (api.hasty && api.hasty()) return;             /* 다른 기기에만 있는 첨부가 있다 — 한 줄이 섰다(이슈 #20783) */
      if (api.lock && !api.lock(true)) { ctx.note('앞서 누른 것의 답을 기다리는 중이다', { bad: true }); return; }      /* 글 칸의 글이 다른 길로 나가는 중이다(이슈 #20705) */
      fd.append('token', ctx.token); fd.append('text', p.text);
      p.files.forEach(function (f) { fd.append(sched ? 'img' : 'files', f, f.name || 'image.png'); });
      if (sched) {
        roomParts(p, d.sid).forEach(function (x) { fd.append(x[0], x[1]); });
        if (api.press) api.press(fd, p);
      } else {
        url = opUrl(ctx.url, d.card === 'gone' ? 'restart' : 'add'); if (d.later === '1') fd.append('hold', '1');
        /* 열쇠 — 못 받은 답을 사람이 다시 눌러도 서버가 한 번만 하게. 같은 내용이면 앞 열쇠를 쓴다 */
        sentKey = sendKey(sentKey, [url, d.later, p.text, sameFiles(p)].join('\u0001'),
          function () { return W.crypto && W.crypto.randomUUID ? W.crypto.randomUUID() : 'n' + Date.now().toString(36) + Math.random().toString(36).slice(2, 12); });
        fd.append('nonce', sentKey.n);
        if (p.kf.length) fd.append('fids', p.kf.map(function (f) { return f.id; }).join(','));
        /* 초안의 표(이슈 #20783) — 앞 열쇠를 다시 쓰면 누름도 앞의 것이다 */
        if (api.press) { api.press(fd, p, sentKey.f); sentKey.f = p.dr && p.dr.fields; }
      }
      going = true;
      root.classList.add('pc-going');
      var init = { method: 'POST', body: fd, headers: { 'Accept': 'application/json' }, credentials: 'same-origin' }, done = guard(init);
      fetch(url, init).then(function (r) {
        return r.json().then(function (j) { done(); return { status: r.status, j: j || {} }; }, function () { done(); return { status: r.status, j: {} }; });
      }, function () { done(); return { status: 0, j: {} }; }).then(function (r) {
        going = false;
        root.classList.remove('pc-going');
        if (api.lock) api.lock(false);
        if (r.status === 200 && (r.j.ok || r.j.fail_kind)) { sentKey = null; api.clearSent(p); changed(); } else {
          if (api.unsent) api.unsent(p, r);
          ctx.note(refusal(r) + (r.j.spent ? '' : '. 글은 글 칸에 그대로 있다'), { bad: true });
        }
        api.refresh();
      });
    }
    function grab(e) {
      if (e.type === 'keydown' && !(e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.isComposing)) return;
      if (!form || !form.contains(e.target) || !mine()) return;
      e.preventDefault(); e.stopImmediatePropagation();
      sendHere();
    }
    root.addEventListener('submit', grab, true);
    root.addEventListener('keydown', grab, true);
    /* 조각이 바뀔 때마다 — 뿌리의 갈래(`data-card`, CSS 가 글 칸을 접는다), 보내기 단추 이름, 글 칸 위 여유 줄 */
    function face() {
      var d = frag(), b = form && form.querySelector('.btns button[type=submit]'), l = b && b.querySelector('.sc-lab'), i = b && b.querySelector('.msr'), r = (d.room || '').split('\n');
      if (d.card === undefined) return;
      if (root.dataset.card !== d.card) root.dataset.card = d.card;
      if (l && d.send && l.textContent !== d.send) {
        if (!was) was = { l: l.textContent, i: i ? i.textContent : '', a: b.getAttribute('aria-label') };
        l.textContent = d.send; b.setAttribute('aria-label', d.send);
        if (i) i.textContent = d.later === '1' && !W.matchMedia(PHONEQ).matches ? 'token' : 'send';
      } else if (l && !d.send && was) {
        l.textContent = was.l; if (i) i.textContent = was.i;
        if (was.a === null) b.removeAttribute('aria-label'); else b.setAttribute('aria-label', was.a);
        was = null;
      }
      if (!roomLine && d.room) {
        roomLine = D.createElement('p');
        roomLine.className = 'pc-room'; roomLine.setAttribute('role', 'status');
        roomLine.innerHTML = root.querySelector('template[data-pc-roomt]').innerHTML;
        var m = root.querySelector('.sc-midslot');
        m.parentNode.insertBefore(roomLine, m.nextSibling);
      }
      if (roomLine) {
        roomLine.hidden = !d.room;
        if (d.room) { roomLine.querySelector('b').textContent = r[0]; roomLine.querySelector('[data-t]').textContent = r[1] || ''; }
      }
      root.classList.toggle('pc-full', !!d.room);
      /* 폰 단계 껍데기의 머리 둘째 줄 — 껍데기는 몸통 속성만 읽어 상태 낱말(「못 띄움」·「계정 여유 기다림」)을 여기서 넣는다 */
      var sub = [d.word, root.dataset.place].filter(Boolean).join(' · ');
      if (D.body.hasAttribute('data-stage-sub') && D.body.getAttribute('data-stage-sub') !== sub) {
        D.body.setAttribute('data-stage-sub', sub);
        rehead();
      }
    }
    if (W.MutationObserver) new MutationObserver(face).observe(root.querySelector('.sc-body'), { childList: true, subtree: true, attributes: true, attributeFilter: ['data-card', 'data-send', 'data-room', 'data-later'] });
    root.addEventListener('tk:state', face);
    face();

    /* Ctrl+Z — 목록에 떠 있는 되돌리기 줄로. 되돌릴 글이 있는 글 칸의 것은 그 칸 몫이다 */
    var wrote = typeof WeakSet === 'function' ? new WeakSet() : null;
    D.addEventListener('input', function (e) { if (wrote) wrote.add(e.target); }, true);       /* 문서 전체 — 글 고치기 판의 글 칸은 뿌리 밖(body)에 선다 */
    if (framed) W.addEventListener('keydown', function (e) {
      if (e.defaultPrevented || e.isComposing || !(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey) return;
      var k = W._kb0 && W._kb0.ch ? W._kb0.ch(e) : String(e.key || '').toLowerCase(), t = e.target;
      var f = t && t.closest ? t.closest('textarea,select,[contenteditable],input:not([type=radio]):not([type=checkbox]):not([type=button]):not([type=submit])') : null;
      if (k === 'z' && undoGoes(!!f, f ? f.value || f.textContent : '', !!(f && wrote && wrote.has(f)))) {
        if (API.undo()) e.preventDefault();                 /* 칸 안의 줄이 먼저 — 없으면 목록의 알림 줄로 */
        else API.send('undo');
      }
    });

    [].forEach.call(root.querySelectorAll('[data-d=menu],.tk-dmore,.tk-hmore'), function (b) { b.addEventListener('click', rest); });
    root.addEventListener('tk:state', rest);
    if (root.tkMenu) root.tkMenu.pin = function () {              /* 키 `t`(web/keys.js `pinKey`) — 이슈 고정이 아니라 이 대화의 고정이다 */
      var b = item('pin', 'unpin');
      if (b) act(b.getAttribute('data-pc-op'));
      return true;
    };
    rest();

    /* Esc — 글 칸·메뉴·찾기·대화 흐름(web/sessionchat.js)이 다 받은 뒤의 것만 목록으로 보낸다. ← 는 web/keys.js `talkBack` 이 부른다 */
    if (framed) escKey(W, API.send);

    /* 읽음 — 보이는 채로 1초 머물면 답마다 한 번. 부모가 감춘 iframe 도 `hidden` 이 거짓이라 겹침으로도 잰다 */
    var seen = '', want = '', timer = 0, shown = !W.IntersectionObserver;
    function key() {
      var f = root.querySelector('.sc-frag'), sig = null;
      try { sig = f && JSON.parse(f.getAttribute('data-sig') || 'null'); } catch (e) {}
      return seenKey(sig, cls());
    }
    function look() {
      var k = shown && !D.hidden ? key() : '';
      if (k === want) return;
      clearTimeout(timer);
      want = k;
      if (!k || k === seen) return;
      timer = setTimeout(function () {
        seen = k;
        post(opUrl(ctx.url, 'seen'), null, ctx.token).then(function (r) {
          if (r.status === 200) changed(); else if (!r.status && seen === k) { seen = ''; want = ''; }      /* 안 닿았다 — 다음 기회에 */
        });
      }, STAY);
    }
    if (W.IntersectionObserver) new IntersectionObserver(function (es) { shown = es[es.length - 1].isIntersecting; look(); }).observe(root);
    root.addEventListener('tk:state', look);
    D.addEventListener('visibilitychange', look);
    if (W.MutationObserver) new MutationObserver(look).observe(root.querySelector('.sc-body'), { childList: true, subtree: true, attributes: true, attributeFilter: ['data-sig'] });
    look();
  }

  var pc = D.getElementById && D.getElementById('pc'), sc = D.getElementById && D.getElementById('sessionchat');
  if (pc) list(pc);
  if (sc) { panels(sc); talk(sc); }
})();
