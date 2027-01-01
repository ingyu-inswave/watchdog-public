/* 보낸 글 하나의 취소·멈춤·다시 쓰기(이슈 #20705) — 앞부분은 DOM 을 모르는 순수 판단(`window.WDSent.pure`), 뒤는 내 말풍선 옆 그림 하나
   (`.sa-one`)와 점 셋 메뉴(`.sa-menu`)의 누름·글쇠·남은 초다. 꼴은 서버(`sessionchat._look_html`)가 그리고, 올리는 중인 말풍선만
   `web/sessionchat.js` `pendHtml` 이 같은 꼴로 그린다. `talkview` 페이지가 `SESSIONCHAT_JS` 앞에 인라인으로 싣고 그 `bind` 가 끝에
   `WDSent.bind(root, api)` 를 부른다. 정본은 `specs/2026-12-24-unsend-20705-mockups/decisions.md` 2·3·6·8절.

   - 판정은 누른 때 서버가 한다. 멈춤은 답을 기다리지 않고 「멈추는 중」으로 그리고(`draw`), 답이 다르면 그 답대로, 끝은 다음 조각이 고친다 —
     손댄 줄은 지문(`data-h`)을 비워 같은 지문이 와도 서버의 줄로 갈린다. 취소는 답을 보고 그린다: 화면이 「취소했다」고 먼저 말하지 않는다.
   - 취소와 다시 쓰기는 부르기 전에 저장소에 적고(`api.owe`) 돌아온 글을 쓰던 글로 저장한 뒤에 지운다. 답을 잃었거나 그 사이 새로 읽었으면
     적어 둔 것으로 같은 조작을 다시 불러 글을 받는다(`chase`) — 서버에서 취소한 글은 두 번 불러도 같은 답이다.
   - 결과와 못 한 까닭은 그 글의 상태 줄에만 선다. 대화 위에 뜨는 것은 사람이 연 메뉴뿐이다(결정 20705.7 의 답). 읽기 프로그램에는
     숨은 칸(`.sa-live`)으로 상태가 바뀔 때 한 번 말하고 남은 초는 말하지 않는다.
   - 둘째 누름(`esqFeel.K.again`)은 그림이 아니라 자리로 막는다. 취소하면 말풍선이 사라져 그 자리에 다른 줄이 오고, 멈추면 점 셋이 온다.
   - 그림을 누르고 있는 동안에는 대화를 안 그린다(`S.after`) — 눌린 노드가 갈리거나 자리가 밀리면 브라우저가 click 을 안 낸다. 미룬 그리기는
     click 뒤에 한다(`web/issuewin.js` 의 넘김 줄과 같은 막이, 이슈 #20635).
   - 1초 갱신이 말풍선 노드를 갈아도 초점과 연 메뉴가 남는다: `carry`(열쇠 맞추기가 노드를 갈 때)가 초점을 새 노드에 적고 `tk:frag` 에서 되살린다. */
(function(){
  var W = window, FULL = [3, 5, 10], DEBOUNCE = 200, NEAR = 48, WAIT = 15000, SHOWN = 10000, OWN = WAIT + 5000, RETRY = [0, 1000, 3000, 9000], REST = 30000, KEEP = 600000;
  var T = {undo: '보내기 취소', stop: '이 글 멈춤', more: '더 보기 — 이 글', stopping: '멈추는 중', dropped: '이 글은 빼라고 보냈다',
           lateUndo: '취소는 늦었다 · ', lateStop: '답함 · 멈춤은 늦었다', tail: ' · 멈춤은 늦었다', back: '보내기를 취소했다. 글은 글 칸에 있다', copy: '글을 글 칸에 가져왔다',
           resent: '이 글은 이미 다시 보냈다', noStop: '멈춤 취소는 늦었다 · 턴은 이미 섰다', all: '모두 멈춤', unstop: '멈춤 취소', going: '멈춤을 취소했다',
           /* 옮길 대화를 고르는 창 */
           move: '어느 대화로 옮길까', send: '어느 대화로 보낼까', hint: '이름이나 이슈 번호', find: '옮길 대화 찾기', close: '닫기',
           reading: '대화를 읽는 중', none: '맞는 대화가 없다', empty: '옮길 대화가 없다', clear: '찾은 말 지우기', unread: '대화 목록을 못 읽었다', retry: '다시 읽기',
           draft: '글 칸의 글이 그 대화로 간다', running: '고르면 여기 일은 멈추거나 이 글만 빼라고 보낸다', upload: '아직 올리는 중이다', going2: '앞서 고른 것을 아직 옮기는 중이다', wait: '앞서 누른 것의 답을 기다리는 중이다', unsure: '여기 세션이 받았을 수도 있다',
           noMove: '못 옮겼다. ', noSend: '못 보냈다. ', kept: '. 글은 여기 그대로 있다',
           lostMove: '답이 안 왔다. 옮겼을 수도 있다 — 같은 대화를 다시 눌러도 두 번 안 간다', lostSend: '답이 안 왔다. 갔을 수도 있다 — 이 대화를 보고 다시 누른다. 글은 여기 그대로 있다',
           both: '여기 일은 못 세웠다', before: '앞서 옮긴 대화에도 갔다'};
  var GROUP = {sec: '조수', talk: '최근 대화'};
  var NAME = {undo: '취소', stop: '멈춤', again: '다시 쓰기', move: '다른 대화로', resend: '다시 보내기', give: '임시 조수에게 보내기', all: '모두 멈춤', unstop: '멈춤 취소'};

  /* ── 순수 판단 ── */
  /* 남은 초 — 올림. 때가 지났는데 아직 안 넘어갔으면 1 이다(서버의 `sentact.look` 과 같다) */
  function left(due, now){ return Math.max(1, Math.ceil((due - now) / 1000)); }
  /* 테의 온 몫(ms) — 말풍선에는 끝나는 때만 있다. 지금 설정(`hold` 초) 안이면 그 값, 아니면 처음 본 남은 시간이 드는 가장 짧은 설정
     값(3·5·10초). 화면 시계는 조각을 그려 받는 동안만큼 서버보다 늦어 남은 시간이 설정보다 조금 길게 보인다 */
  function full(ms, hold){
    if (hold && ms <= hold * 1000 + 2000) return hold * 1000;
    for (var i = 0; i < FULL.length; i++) if (ms <= FULL[i] * 1000 + 300) return FULL[i] * 1000;
    return ms;
  }
  /* 돌아온 글은 쓰던 글 앞에 줄을 바꿔 붙는다 — 어느 쪽도 버리지 않는다 */
  function join(text, cur){ text = String(text || ''); cur = String(cur || ''); return text && cur ? text + '\n' + cur : text || cur; }
  /* ↑↓ 한 걸음 — 맨 앞의 ↑ 는 그 자리, 맨 끝의 ↓ 는 null(글 칸). 목록 밖에서 온 ↑ 는 맨 끝 */
  function next(list, cur, key){
    var i = list.indexOf(cur);
    if (!list.length) return null;
    if (key === 'ArrowUp') return i < 0 ? list[list.length - 1] : list[Math.max(0, i - 1)];
    return i < 0 || i === list.length - 1 ? null : list[i + 1];
  }
  /* 목적격이 아니라 주격 조사 — 「취소가」·「멈춤이」 */
  function subj(w){ var c = String(w).charCodeAt(w.length - 1) - 0xAC00; return w + (c >= 0 && c < 11172 && c % 28 ? '이' : '가'); }
  function unreached(op){ return subj(NAME[op] || NAME.undo) + ' 안 닿았다 · 다시 누른다'; }
  /* 빈 글 칸의 ↑ 인가 — 수정자가 없고, 앞 듣개(「/」 목록)가 안 먹었고, 한글 조합 중이 아닐 때만 */
  function fromEmpty(e, text){
    return e.key === 'ArrowUp' && !text && !e.defaultPrevented && !e.isComposing && e.keyCode !== 229
      && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey;
  }

  function q1(el, s){ return el && typeof el.querySelector === 'function' ? el.querySelector(s) : null; }
  function qa(el, s){ return el && typeof el.querySelectorAll === 'function' ? Array.prototype.slice.call(el.querySelectorAll(s)) : []; }
  function has(el, c){ return !!(el && el.classList && el.classList.contains(c)); }
  /* 올리는 중 말풍선(`web/sessionchat.js` `pendHtml`)의 시각과 그림 칸, 점 셋 메뉴 — 서버 `sessionchat._look_html` 과 같은 꼴 */
  function side(k, hms, busy){
    var ic = k === 'undo' ? icon('undo') : k === 'stop' ? '<span class="msr msr--fill" aria-hidden="true">stop</span>' : icon('more_horiz');
    return '<div class="sa-side"><time title="' + hms + '">' + hms.slice(0, 5) + '</time><button type="button" class="sa-one" data-sa="' + k + '" aria-label="' + T[k]
      + '" title="' + T[k] + '"' + (k === 'more' ? ' aria-haspopup="menu" aria-expanded="false"' : '') + (busy ? ' aria-busy="true"' : '') + '>' + ic + '</button></div>';
  }
  function menuHtml(keys, foot){
    return '<div class="sa-menu" role="menu" aria-label="' + T.more + '" data-notail hidden>' + keys.map(function(k){
      return '<button type="button" role="menuitem" data-sa="' + k + '">' + NAME[k] + '</button>'; }).join('') + (foot ? '<p class="sa-foot">' + foot + '</p>' : '') + '</div>';
  }
  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function K(){ return W.esqFeel && W.esqFeel.K ? W.esqFeel.K : {again: 600}; }
  function still(){ return !!(W.esqFeel && W.esqFeel.still && W.esqFeel.still()); }

  /* 열쇠 맞추기가 내 말풍선 노드를 갈기 직전 — 초점이 그 안에 있었으면 새 노드에 적는다. 되살리는 것은 `tk:frag` 다 */
  function carry(o, n){
    var a = typeof document !== 'undefined' ? document.activeElement : null;
    if (!a || !n || !has(o, 'mine') || typeof o.contains !== 'function' || !o.contains(a)) return;
    var k = a.getAttribute ? a.getAttribute('data-sa') : null;
    n.saFocus = has(a, 'sa-one') ? 'one' : has(a, 'sa-menu') ? 'menu' : k || '';
  }

  /* api = {post(url, data), url(조작), refresh(), compose(), body, iid, sid(), now()(서버 시계 ms), ta, touch()(손으로 누르는 기기 — 자판을 안 띄운다), hold()(지금 설정의 초),
     owed() 답을 기다리는 취소·다시 쓰기 {mid: {op, at, born, by}}(`born` 누른 때, `at` 마지막으로 부른 때), owe(mid, 값|null) 적기·지우기, fill(글, 첨부, 대신할 mid, 새 파일, 저장한 뒤 부를 것),
     focus(글자 자리), pend(번호, 조작), unpend(mid), op(조작, data, sid), give(mid), kill(), live} */
  function bind(root, api){
    if (!root || root.tkSent) return root && root.tkSent;
    var S = root.tkSent = {};
    var open = null;             /* 연 메뉴 {id, row, btn, menu, up} */
    var hot = null;              /* 마지막 누름 {at, x, y, key 글쇠, id, more} */
    var lastKey = '', keyDown = '';            /* 그림이나 메뉴를 누른 글쇠가 아직 눌려 있다 — 되풀이를 삼킨다 */
    var fly = {}, marks = {};    /* mid → 답을 기다리는 중 · 그동안 그려 둔 겉 */
    var late = {};               /* mid → 늦은 취소(1)·늦은 멈춤(2)이었다. 서버의 줄에 「취소는 늦었다」·「멈춤은 늦었다」를 단다 */
    var ME = Math.random().toString(36).slice(2), tries = {}, lastTry = {}, chaseT = 0, framed = false;      /* `chase` 의 것 */
    var down = 0, waiting = [];  /* 그림을 누르고 있다(풀 타이머) · 그동안 미룬 그리기 */
    var looks = {}, words = {};  /* mid → {look, was, at} · 마지막에 말한 줄 */
    var dues = [], fulls = {}, iv = 0;
    var live = document.createElement('div');
    live.className = 'srlive sa-live';
    live.setAttribute('role', 'status');
    root.appendChild(live);

    function all(s){ return qa(root, s); }
    function rowOf(mid){
      var hit = null;
      all('.ln.mine[data-mid]').forEach(function(r){ if (r.getAttribute('data-mid') === mid) hit = r; });
      return hit;
    }
    function idOf(row){ return row ? row.getAttribute('data-mid') || 'p:' + row.getAttribute('data-p') : ''; }
    function shown(el){ return typeof el.getClientRects !== 'function' || el.getClientRects().length > 0; }
    function icons(){ return all('.sa-one').filter(shown); }
    /* 같은 말을 또 할 때는 빈칸 하나를 붙인다 — 글이 안 바뀌면 읽기 프로그램이 다시 읽지 않는다 */
    function say(t){ if (t) live.textContent = live.textContent === t ? t + ' ' : t; }

    /* ── 겉 — 서버의 줄 위에 잠깐 그리기 ── */
    /* 그린 것은 노드에 앞 꼴을 남겨(`saWas`) 못 한 조작이면 되돌린다 */
    function keep(row){
      if (row.saWas) return;
      var ln = q1(row, '.sa-line'), b = q1(row, '.sa-one');
      row.saWas = {h: row.getAttribute('data-h'), due: row.getAttribute('data-due'), look: row.getAttribute('data-look'),
                   line: ln ? ln.innerHTML : '', cls: ln ? ln.className : '', icon: b ? b.innerHTML : '', sa: b ? b.getAttribute('data-sa') : '',
                   pop: b ? b.getAttribute('aria-haspopup') : null};
    }
    function attr(el, k, v){ if (v === null || v === undefined) el.removeAttribute(k); else el.setAttribute(k, v); }
    function name(b, t){ b.setAttribute('aria-label', t); if (b.getAttribute('data-tip') !== null) b.setAttribute('data-tip', t); else b.setAttribute('title', t); }
    function line(row, t, cls){
      var ln = q1(row, '.sa-line');
      if (ln) { ln.textContent = t; ln.className = 'sa-line' + (cls ? ' ' + cls : ''); }
    }
    /* m = {line, cls, more(그림을 점 셋으로)} */
    function draw(row, m){
      if (!row) return;
      keep(row);
      line(row, m.line, m.cls);
      var b = q1(row, '.sa-one');
      if (b && m.more && b.getAttribute('data-sa') !== 'more') {
        b.innerHTML = icon('more_horiz');
        b.setAttribute('data-sa', 'more'); b.setAttribute('aria-haspopup', 'menu'); b.setAttribute('aria-expanded', 'false');
        name(b, T.more);
        row.setAttribute('data-look', 'more');
        row.removeAttribute('data-due');
        looks[idOf(row)] = {look: 'more', was: '', at: 0};      /* 사람이 바꾼 것이다 — 저절로 바뀐 그림의 막이는 안 건다 */
        dues = dues.filter(function(r){ return r !== row; });
      }
      row.setAttribute('data-h', '');
    }
    function restore(row){
      var w = row && row.saWas;
      if (!w) return;
      var ln = q1(row, '.sa-line'), b = q1(row, '.sa-one');
      row.saWas = null;
      if (ln) { ln.innerHTML = w.line; ln.className = w.cls; }
      if (b) { b.innerHTML = w.icon; b.setAttribute('data-sa', w.sa); attr(b, 'aria-haspopup', w.pop); if (w.pop === null) b.removeAttribute('aria-expanded'); name(b, T[w.sa] || T.more); }
      attr(row, 'data-due', w.due); attr(row, 'data-look', w.look); attr(row, 'data-h', w.h);
      sync();
    }
    function busy(row, on){ var b = q1(row, '.sa-one'); if (b) { if (on) b.setAttribute('aria-busy', 'true'); else b.removeAttribute('aria-busy'); } }
    /* 못 한 까닭을 그 글의 줄에 빨갛게 — 그림은 누르던 그대로라 다시 누를 수 있다. 메뉴에서 고른 것이면 잠시 뒤 제 줄로 돌아간다: 답한 옛
       글의 줄은 다음 조각이 바꾸지 않는다 */
    function bad(mid, t, brief){
      var row = rowOf(mid);
      say(t);
      if (!row) return;
      restore(row);
      keep(row);
      line(row, t, has(q1(row, '.sa-line'), 'ok') ? 'ok bad' : 'bad');      /* `ok` 는 색만이 아니다 — 답한 글의 그림 크기가 거기 달렸다(`web/talk.css`) */
      words[mid] = t;
      if (!brief) return;
      setTimeout(function(){ var ln = q1(row, '.sa-line'); if (row.saWas && ln && ln.textContent === t) restore(row); }, SHOWN);
    }

    /* ── 남은 초와 테 — 든 글이 있을 때만 도는 시계 하나. 늘 때에서 다시 재니 탭이 자다 깨도 맞다 ── */
    function beat(){
      if (root.isConnected === false) { off(); return; }
      var now = api.now(), calm = still();
      dues = dues.filter(function(r){ return root.contains(r) && r.getAttribute('data-due') !== null; });
      if (!dues.length) { off(); return; }
      dues.forEach(function(r){
        var due = +r.getAttribute('data-due'), ms = due - now, n = q1(r, '.sa-n'), b = q1(r, '.sa-one'), t;
        if (!fulls[due]) fulls[due] = full(ms, api.hold ? api.hold() : 0);
        t = String(Math.min(left(due, now), Math.ceil(fulls[due] / 1000)));      /* 서버보다 늦은 화면 시계가 5초를 「6초 뒤」로 시작하지 않게 */
        if (n && n.textContent !== t) n.textContent = t;
        if (b && !calm) b.style.setProperty('--p', Math.max(0, Math.min(1, ms / fulls[due])).toFixed(3));
      });
    }
    function off(){ if (iv) { clearInterval(iv); iv = 0; } }
    /* 든 글을 다시 찾아 그 자리에서 한 번 채운다 — 숫자 없는 첫 그림이 보이지 않게. 탭이 숨은 동안은 시계를 세운다 */
    function sync(){
      dues = all('.ln.mine[data-due]');
      if (dues.length) beat();
      if (!dues.length || document.hidden) off(); else if (!iv) iv = setInterval(beat, 100);
      var l = icons(), a = document.activeElement, at = l.indexOf(a) >= 0 ? a : l[l.length - 1], ph = api.touch();
      /* Tab 자리는 그림 가운데 하나뿐이다 — 마지막 것이나 초점이 있는 것. 나머지는 ↑↓ 로 간다 */
      l.forEach(function(b){
        var v = b === at ? '0' : '-1';
        if (b.getAttribute('tabindex') !== v) b.setAttribute('tabindex', v);
        if (ph && b.getAttribute('data-tip') === null) { b.setAttribute('data-tip', b.getAttribute('aria-label') || ''); b.removeAttribute('title'); }   /* 길게 눌러 이름 보기(web/tip.js) */
      });
    }

    /* ── 조작 ── */
    /* 멎은 길에서 그 글이 잠긴 채 남지 않게 시한을 둔다 — 안 닿은 것과 같이 다룬다 */
    function ask(p){
      return new Promise(function(res){
        var t = setTimeout(function(){ res({status: 0, j: {}}); }, WAIT);
        p.then(function(r){ clearTimeout(t); res(r || {status: 0, j: {}}); }, function(){ clearTimeout(t); res({status: 0, j: {}}); });
      });
    }
    /* 조작 하나 — `op` 는 이름, `p` 는 보내는 일을 하는 함수, `m` 은 기다리지 않고 그릴 겉, `ok(답, 줄)` 는 받아들여졌을 때 */
    function run(op, mid, p, m, ok, brief){
      if (!mid || fly[mid]) return;
      var row = rowOf(mid);
      fly[mid] = 1; delete late[mid];
      if (op === 'undo' || op === 'stop' || op === 'again') { owe(mid, op === 'again' ? op : 'undo'); delete tries[mid]; delete lastTry[mid]; }
      if (row && has(q1(row, '.sa-line'), 'bad')) restore(row);
      if (m) { marks[mid] = m; draw(row, m); words[mid] = m.line; say(m.line); }
      busy(row, true);
      ask(p()).then(function(res){ after(function(){
        var j = res.j || {}, r = rowOf(mid);
        delete fly[mid]; delete marks[mid];
        busy(r, false);
        if (res.status === 200 && !j.error) { ok(j, r); api.refresh(); return; }
        if (res.status && res.status < 500) api.owe(mid, null);
        bad(mid, res.status && j.error ? j.error : unreached(op), brief);
        if (res.status) api.refresh();
        chase();                                       /* 그 글이 이미 흐름에 없으면 다음 조각을 안 기다린다 — 바뀐 것이 없으면 조각이 안 온다 */
      }); });
    }
    function mine(how, mid, data){ return function(){ var d = {mid: mid}; Object.keys(data || {}).forEach(function(k){ d[k] = data[k]; }); return api.post(api.url('mine/' + how), d); }; }
    /* 말풍선을 걷는다 — 글은 이미 글 칸에 있다. 옮기기를 취소한 글은 여기 세션이 알 수도 있어 다음 조각에 맡긴다 */
    function leave(mid, row){
      var ln = q1(row, '.sa-line'), moved = !!ln && String(ln.textContent).indexOf('「') >= 0;
      if (open && open.id === mid) shut(false);
      api.unpend(mid);
      if (row && !moved && row.parentNode) row.parentNode.removeChild(row);
      sync();
    }
    function mark(mid, t, cls){ draw(rowOf(mid), {line: t, cls: cls, more: true}); words[mid] = t; say(t); }
    function fate(mid, j, op){
      var pre = j.late === 'read' ? T.lateUndo : '';
      if (pre) late[mid] = 1; else if (j.late === 'answered') late[mid] = 2;
      if (j.did === 'stop') mark(mid, pre + T.stopping);
      else if (j.did === 'drop') mark(mid, pre + T.dropped);
      else if (j.late === 'answered') mark(mid, T.lateStop, 'ok');
      else if (j.late === 'moved') { if (j.moved && j.moved.st === 'sent') mark(mid, '「' + j.moved.name + '」로 옮겼다'); }
      else if (!j.did && j.state) say(unreached(op));      /* 물음의 답 — 처음 누름이 안 닿아 그 글은 그대로다 */
    }
    /* 돌아온 글을 글 칸에 — 적어 둔 것이 이미 없으면 같은 대화를 연 다른 창이 받아 넣었다. 쓰던 글로 저장한 뒤에 지운다: 그 사이 창이 닫히면
       다시 받으면 되지만, 먼저 지우면 글이 사라진다 */
    function fill(mid, j){
      if (!api.owed()[mid]) return;
      if (root.isConnected === false) { drop(mid, 0); return; }      /* 이 대화는 이미 걷혔다 — 다시 연 쪽이 받는다 */
      api.fill(j.text || '', (j.files || []).map(function(f){ return {id: f.id, name: f.name, img: !!f.img}; }), j.swap || '', [], function(){ api.owe(mid, null); });
    }
    function owe(mid, op, born){ var n = Date.now(); api.owe(mid, {op: op, at: n, born: born === undefined ? n : born, by: ME}); }
    /* 기다리던 것을 놓는다 — 다른 창이 `at` 을 보고 잇는다. 누른 때(`born`)는 그대로다 */
    function drop(mid, at){ var r = api.owed()[mid]; if (r) api.owe(mid, {op: r.op, at: at, born: r.born, by: ''}); }
    /* 취소 — 돌아온 것이 있을 때만 글 칸에 넣는다. `did` 가 비었으면 아무 일도 안 한 것이다. 폰에서는 자판을 안 띄운다 */
    /* saw — 1 취소 그림을 눌렀다, 2 취소 그림이 막 멈춤으로 바뀐 자리를 눌렀다(늦은 취소로 말한다), 0 멈춤을 눌렀다 */
    function undo(mid, saw){
      return run(saw === 1 ? 'undo' : 'stop', mid, mine('undo', mid, saw ? {saw: 'undo'} : null), saw === 2 || !saw ? {line: T.stopping, more: true} : null, function(j, row){
        if (undone(mid, j, row) && !api.touch()) api.focus(String(j.text || '').length);
      });
    }
    function undone(mid, j, row, op){
      if (j.did !== 'cancel' && j.did !== 'copy') { api.owe(mid, null); fate(mid, j, op); return false; }
      fill(mid, j);
      if (j.did === 'cancel') leave(mid, row);
      say(j.did === 'cancel' ? T.back : T.copy);
      return true;
    }
    /* 다시 쓰기 — 어느 답이든 글이 글 칸에 온다. 고쳐 쓰려고 누른 것이라 폰에서도 글 칸으로 간다 */
    function take(mid){
      return run('again', mid, mine('take', mid), null, function(j, row){ taken(mid, j, row); api.focus(String(j.text || '').length); }, true);
    }
    function taken(mid, j, row){
      fill(mid, j);
      if (j.did === 'cancel') leave(mid, row); else if (j.did === 'stop') mark(mid, T.stopping);
      say(j.did === 'cancel' ? T.back : T.copy);
    }
    /* 답을 못 받은 취소와 다시 쓰기 — 그 글이 흐름에 없으면 서버는 취소했고 글만 못 받은 것일 수 있다. 어떻게 됐는지 묻는다(`ask`): 서버는 이미 거둔
       글이면 글을 주고, 아니면 아무것도 안 한다. 흐름에 없는 까닭은 화면 밖이라서일 수도 있어, 누름을 되풀이하면 몇 시간 뒤의 턴을 멈춘다. 흐름에
       있는 글은 사람이 보고 다시 누를 수 있어 두고, 오래되면 지운다. 다시 쓰기는 `KEEP` 이 지나면 잊는다 — 옛 글이 지금 쓰는 글 앞에 끼지 않게. 다른 창이 부르는 중이면(`by`) 그 창이 끝냈을 시간(`OWN`)을 준다. 거듭 못 받으면
       간격을 벌리다 멈추고, 그 뒤로는 조각이 오거나 창이 다시 보일 때만 본다 */
    function chase(){
      clearTimeout(chaseT); chaseT = 0;
      if (!framed || root.isConnected === false) return;
      var o = api.owed(), now = Date.now(), wait = 0;
      Object.keys(o).forEach(function(mid){
        var r = o[mid], n = tries[mid] || 0, till;
        if (fly[mid]) return;
        if (r.op === 'again' && now - (r.born || 0) > KEEP) { api.owe(mid, null); return; }
        if (rowOf(mid)) { if (now - r.at > OWN) api.owe(mid, null); return; }
        till = r.by && r.by !== ME ? r.at + OWN : (lastTry[mid] || 0) + (n < RETRY.length ? RETRY[n] : REST);
        if (now < till) { if (n < RETRY.length) wait = wait ? Math.min(wait, till - now) : till - now; return; }
        fly[mid] = 1; tries[mid] = n + 1; owe(mid, r.op, r.born);
        ask((r.op === 'again' ? mine('take', mid, {ask: 1}) : mine('undo', mid, {ask: 1, saw: 'undo'}))()).then(function(res){ after(function(){
          var j = res.j || {};
          delete fly[mid]; lastTry[mid] = Date.now();
          if (res.status === 200 && !j.error) { undone(mid, j, rowOf(mid), r.op); api.refresh(); return; }
          if (res.status && res.status < 500) { api.owe(mid, null); say(j.error || unreached(r.op)); return; }
          chase();
        }); });
      });
      if (wait) chaseT = setTimeout(chase, wait);
    }
    function go(href){
      if (!href) return;
      var a = document.createElement('a');            /* 링크 누름으로 — 창 모드·칸 모드의 링크 손잡이가 갈 곳을 정한다 */
      a.setAttribute('href', href); a.hidden = true;
      root.appendChild(a);
      a.click();
      root.removeChild(a);
    }
    /* ── 어느 대화로 옮길까(decisions 2·4절 7·10·22·23) ── */
    /* 창은 대화 면 안 아래에 선다. 고르기 전에는 아무것도 안 건드린다 — 닫거나 새로 읽거나 거절당해도 글은 있던 자리(그 말풍선, 글 칸)에 있다.
       받아들여진 답(`ok`)이 온 뒤에만 걷고 비우며, 그 일은 창을 닫았어도 한다. 거절은 창 안에, 창이 닫혔으면 그 글의 줄이나 글 칸 안내 줄에 */
    var pk = null;
    var also = {};               /* mid → 옮긴 줄 끝에 붙일 말(여기 일이 안 섰다, 앞 대화에도 갔다) */
    var flying = {};             /* 답을 기다리는 옮기기(글 mid, 못 간 말풍선, 글 칸) — 창을 닫고 다시 열어도 같은 것은 안 겹쳐 보낸다. 글 칸은 `api.lock`, 말풍선은
                                    `pend(n, 'hold')` 로도 잡아 보내기·예약·다시 보내기가 같은 글을 또 보내지 않는다 */
    function cut(t){ return String(t || '').replace(/\s+/g, ' ').trim(); }
    function esc(s){ return String(s === null || s === undefined ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
    /* 옮길 것 — 고를 때 읽는다(올리는 중이던 글은 그새 행이 섰을 수 있다). `mid` 면 서버의 글, `local` 이면 글 칸이나 못 간 말풍선의 글 */
    function source(ctx, rec){
      var mid = rec ? (rec.mid && /^[\w-]+$/.test(rec.mid) && rec.state !== 'up' ? rec.mid : '') : ctx.mid || '';
      if (mid) return {mid: mid};
      if (rec) return rec.state === 'bad' ? {local: {text: rec.text, kf: rec.kf, files: rec.files, sid: rec.sid, n: rec.n, dr: rec.dr}, rec: true} : {wait: true};
      return {local: api.parts(), compose: true};
    }
    function about(ctx, rec){
      if (rec) return {text: rec.text, n: rec.kf.length + rec.files.length, here: rec.unsure ? T.unsure : ''};
      if (ctx.mid) {
        var t = ctx.row ? q1(ctx.row, '.txt') : null, f = ctx.row ? q1(ctx.row, '.files') : null;
        return {text: t ? t.textContent : '', n: f ? f.children.length : 0, here: ctx.row && ctx.row.getAttribute('data-look') === 'stop' ? T.running : ''};
      }
      var c = api.parts();
      return {text: c.text, n: c.kf.length + c.files.length, here: T.draft};
    }
    function pickOpen(ctx){
      ctx = ctx || {};
      pickShut(false);
      shut(false);
      var rec = ctx.p === null || ctx.p === undefined ? null : api.pend(ctx.p, 'peek');
      if (!rec && !ctx.mid && ctx.p !== null && ctx.p !== undefined) return;      /* 그새 걷힌 말풍선 — 글 칸의 글로 바꿔 보내지 않는다 */
      var compose = !ctx.mid && !rec, a = about(ctx, rec), from = document.activeElement;
      var title = compose ? T.send : T.move, box = document.createElement('div');
      box.className = 'sa-pkw';
      box.innerHTML = '<div class="sa-scr" data-pk="close"></div><dialog class="sa-pk" tabindex="-1" aria-modal="true" aria-label="' + title + '"><div class="sa-h"><b>' + title + '</b>'
        + '<button type="button" class="sa-x" data-pk="close" aria-label="' + T.close + '" title="' + T.close + ' (Esc)">' + icon('close') + '</button></div>'
        + '<p class="sa-what"><span>' + (cut(a.text) ? '「' + esc(cut(a.text)) + '」' : '') + (a.n ? ' 파일 ' + a.n + '개' : '') + '</span>' + (a.here ? '<span class="sa-wr">' + a.here + '</span>' : '') + '</p>'
        + '<input class="sa-find" type="text" autocomplete="off" enterkeyhint="go" role="combobox" aria-expanded="true" aria-controls="sa-pk-list" aria-label="' + T.find + '" placeholder="' + T.hint + '">'
        + '<p class="sa-why" role="alert" hidden></p><div class="sa-list" id="sa-pk-list" role="listbox" aria-label="' + T.find + '"></div></dialog>';
      root.appendChild(box);
      var me = pk = {ctx: ctx, rec: rec, box: box, dlg: q1(box, '.sa-pk'), find: q1(box, '.sa-find'), list: q1(box, '.sa-list'), why: q1(box, '.sa-why'),
                     compose: compose, mid: ctx.mid || '', from: from, at: Date.now(), q: '', seq: 0, rows: null, cur: 0, stale: true, want: false, arrow: false, busy: false, t: 0, off: []};
      if (api.raise) api.raise();
      if (me.dlg.show) me.dlg.show(); else me.dlg.setAttribute('open', '');
      if (W.wdBack) W.wdBack.modal(me.dlg);                /* 폰의 뒤로는 이 창만 닫는다 */
      me.dlg.addEventListener('close', function(){ if (pk === me) pickShut(true); });
      me.find.addEventListener('input', function(){
        me.q = String(me.find.value || ''); me.seq++; me.stale = true; me.want = me.arrow = false;
        clearTimeout(me.t); me.t = setTimeout(load, DEBOUNCE);
      });
      box.addEventListener('click', function(e){
        var t = e.target && e.target.closest ? e.target.closest('[data-pk],[data-to]') : null;
        if (!t || pk !== me) return;
        var k = t.getAttribute('data-pk');
        e.preventDefault();
        if (t.getAttribute('data-to')) { me.cur = +t.getAttribute('data-i'); hl(false); pickGo(); return; }
        if (k === 'close') { if (has(t, 'sa-scr') && Date.now() - me.at < again()) return; pickShut(true); return; }
        me.want = me.arrow = false;
        if (k === 'clear') { me.q = ''; me.find.value = ''; }
        load();
        if (!api.touch()) me.find.focus();
      });
      /* 폰은 여는 순간 자판을 안 띄운다 — 찾기 칸을 누르면 뜬다 */
      home(me);
      /* 뒤의 대화와 글 칸은 못 닿는다(읽기 프로그램도). 말하는 칸은 둔다 */
      Array.prototype.forEach.call(root.children, function(x){
        if (x === box || x === live || x.getAttribute('inert') !== null) return;
        x.setAttribute('inert', '');
        me.off.push(x);
      });
      load();
    }
    function home(me){ (api.touch() ? me.dlg : me.find).focus({preventScroll: true}); }
    function load(){
      var me = pk;
      if (!me) return;
      var n = ++me.seq;
      me.stale = true;
      clearTimeout(me.t);
      if (!me.rows || !me.rows.length) paint(T.reading);
      ask(api.dests(me.q)).then(function(res){
        if (pk !== me || me.seq !== n) return;                 /* 앞 물음의 늦은 답 */
        var rows = res.status === 200 && res.j ? res.j.rows : null;
        me.stale = false;
        /* ↑↓ 로 고른 줄은 새 목록에서도 고른 채다. 없으면 아무 줄도 안 고른 것이다 — 보지 않은 첫 줄로 옮겨 가지 않게 */
        var was = me.arrow && me.rows && me.rows[me.cur] ? me.rows[me.cur].iid : null, at = -1;
        (rows || []).forEach(function(r, i){ if (r.iid === was) at = i; });
        me.cur = me.arrow ? at : 0;
        me.rows = rows || null;
        if (!rows) { me.want = false; paint(T.unread, 'retry', T.retry); return; }
        if (!rows.length) { me.want = false; if (me.q) paint(T.none, 'clear', T.clear); else paint(T.empty, 'retry', T.retry); return; }
        paint();
        if (me.want) { me.want = false; pickGo(); }
      });
    }
    function paint(msg, act, label){
      var me = pk, h = '', kind = '';
      if (msg) h = '<p class="sa-none">' + msg + '</p>' + (act ? '<button type="button" class="sa-opt act" data-pk="' + act + '">' + label + '</button>' : '');
      else me.rows.forEach(function(r, i){
        /* 찾는 중에는 번호가 맞는 줄이 앞이라 갈래가 섞인다 — 머리를 안 단다 */
        if (!me.q && r.kind !== kind) { kind = r.kind; h += '<div class="sa-sub" role="presentation">' + (GROUP[kind] || '') + '</div>'; }
        h += '<button type="button" class="sa-opt" role="option" id="sa-pk-' + i + '" data-i="' + i + '" data-to="' + esc(r.iid) + '" aria-selected="false">'
           + '<span class="sa-nm">' + esc(r.name) + '</span><span class="sa-wd">' + esc(r.word) + '</span></button>';
      });
      if (me.list.contains(document.activeElement)) home(me);      /* 초점이 있던 줄이 사라진다 */
      me.list.innerHTML = h;
      if (!msg) hl(false); else me.find.removeAttribute('aria-activedescendant');
    }
    function opts(){ return qa(pk.list, '[role=option]'); }
    function hl(scroll){
      var l = opts();
      l.forEach(function(x, i){
        x.setAttribute('aria-selected', i === pk.cur ? 'true' : 'false');
        if (i === pk.cur && scroll && x.scrollIntoView) x.scrollIntoView({block: 'nearest'});
      });
      if (l[pk.cur]) pk.find.setAttribute('aria-activedescendant', l[pk.cur].getAttribute('id')); else pk.find.removeAttribute('aria-activedescendant');
    }
    function refused(me, src, t){
      if (pk === me) { me.why.textContent = t; me.why.hidden = false; return; }
      if (src.mid) bad(src.mid, t, true); else { api.line(t); say(t); }      /* 창을 닫은 뒤 — 그 글의 줄, 글 칸의 글이면 글 칸 안내 줄 */
    }
    function pickGo(){
      var me = pk, r = me && me.rows ? me.rows[me.cur] : null;
      if (!r || me.busy || Date.now() - me.at < again()) return;      /* 연 누름의 둘째 누름, 답을 기다리는 동안의 둘째 누름 */
      var src = source(me.ctx, me.rec), head = src.mid ? T.noMove : T.noSend, p;
      me.why.hidden = true;
      me.want = false;
      if (src.wait) { refused(me, src, head + T.upload + T.kept); return; }
      var key = src.mid || (src.compose ? 'compose' : 'p:' + me.ctx.p);
      if (flying[key]) { refused(me, src, head + T.going2 + T.kept); return; }
      if (src.compose && !api.lock(true)) { refused(me, src, head + T.wait + T.kept); return; }      /* 예약이나 임시저장을 거는 중이다 */
      me.busy = flying[key] = true;
      if (me.rec) api.pend(me.ctx.p, 'hold');
      var row = opts()[me.cur];
      if (row) row.setAttribute('aria-busy', 'true');
      try {
        if (src.mid) p = ask(api.post(api.url('mine/move'), {mid: src.mid, to: r.iid}));
        else p = src.local.files.length ? api.sendOn(r.iid, src.local) : ask(api.sendOn(r.iid, src.local));   /* 큰 파일을 올리는 데에는 시한을 안 둔다 */
      } catch (x) { p = Promise.resolve(null); }
      p.then(null, function(){ return null; }).then(function(res){ after(function(){
        var j = res && res.j || {};
        res = res || {status: 0};
        /* 어느 끝이든 먼저 놓는다 — 잡힌 채 남으면 그 글은 다시 못 보낸다 */
        me.busy = false; delete flying[key];
        if (src.compose) api.lock(false);
        if (me.rec) api.pend(me.ctx.p, 'free');
        if (row) row.removeAttribute('aria-busy');
        if (res.status === 200 && j.ok) { moved(me, src, j, r); return; }
        /* 답이 없으면 갔는지 모른다 — 서버의 글은 다시 눌러도 한 번만 가고, 글 칸의 글은 옮겼다면 여기 흐름에 「옮겼다」 줄이 선다 */
        if (!res.status || !j.error) { if (src.mid) unsay(src.mid); refused(me, src, src.mid ? T.lostMove : T.lostSend); api.refresh(); return; }
        refused(me, src, head + String(j.error).replace(/[.\s]+$/, '')
          + (j.files ? ' — ' + j.files.map(function(f){ return f.name + ': ' + f.reason; }).join(' · ') : '') + T.kept);
        api.refresh();
      }); });
    }
    /* 앞 옮기기의 말을 지운다 — 서버의 줄이 그대로면 노드도 그대로라 붙여 둔 글까지 뗀다 */
    function unsay(mid){
      var t = also[mid] && ' · ' + also[mid], row = t && rowOf(mid), ln = row && q1(row, '.sa-line'), h = ln ? ln.innerHTML : '';
      delete also[mid];
      if (t && h.slice(-t.length) === t) { ln.innerHTML = h.slice(0, -t.length); delete words[mid]; }
    }
    function moved(me, src, j, r){
      var mine = pk === me;
      if (src.compose) api.clearSent(src.local);
      else if (!src.mid) api.pend(me.ctx.p, 'gone');
      else {
        if (me.ctx.p !== null && me.ctx.p !== undefined) api.unpend(src.mid);
        unsay(src.mid);
        var w = [];
        if (j.did === 'copy' && j.late !== 'answered') w.push(T.both);
        if (j.late === 'moved') w.push(T.before);
        if (w.length) also[src.mid] = w.join(' · ');
      }
      say('「' + (j.name || r.name) + '」로 옮긴다');
      api.refresh();
      if (!mine) return;
      pickShut(false);
      if (!api.touch()) api.focus();                        /* 보던 대화에 머문다 */
    }
    /* `back` — 연 자리로 초점을 돌린다. 그 줄이 그새 다시 그려졌으면 같은 글의 그림, 그것도 없으면 글 칸(손가락 기기는 자판이 뜨니 안 간다) */
    function pickShut(back){
      var me = pk;
      if (!me) return;
      pk = null;
      clearTimeout(me.t);
      try { if (me.dlg.close) me.dlg.close(); else me.dlg.removeAttribute('open'); } catch (x) { /* 이미 닫혔다 */ }
      me.off.forEach(function(x){ x.removeAttribute('inert'); });
      if (me.box.parentNode) me.box.parentNode.removeChild(me.box);
      if (!back) return;
      var to = me.from, row = me.mid ? rowOf(me.mid) : me.rec ? me.rec.el : null;
      if (!to || to === document.body || !root.contains(to) || !shown(to)) to = row ? q1(row, '.sa-one') : null;
      if (to && !(api.touch() && to === api.ta)) to.focus({preventScroll: true});
      else if (!api.touch()) api.focus();
    }
    /* 창의 글쇠 — ↑↓ 줄, Enter 고르기, Esc 닫기, Tab 은 창 안에서 돈다. 아래 화면의 키는 안 받는다 */
    function pickKey(e){
      var me = pk, t = e.target, k = e.key, l;
      if (k === 'Escape') { if (W._kb0 && W._kb0.takeEsc(e)) { pickShut(true); e.stopPropagation(); } return; }
      if (!me.dlg.contains(t)) return;
      e.stopPropagation();
      if (e.isComposing || e.keyCode === 229) return;              /* 한글 조합을 끝내는 Enter 는 고르기가 아니다 */
      if (k === 'ArrowUp' || k === 'ArrowDown') {
        e.preventDefault();
        l = opts();
        if (!l.length) return;
        me.arrow = true; me.want = false;
        me.cur = Math.max(0, Math.min(l.length - 1, me.cur + (k === 'ArrowDown' ? 1 : -1)));
        hl(true);
        if (t !== me.find) l[me.cur].focus();
      } else if (k === 'Enter') {
        /* 창을 연 Enter 의 둘째 누름도 버린다 — 아직 안 온 목록의 첫 줄을 고르게 두지 않는다 */
        if (e.repeat || Date.now() - me.at < again() || (hot && hot.key === 'Enter' && Date.now() - hot.at < again())) { e.preventDefault(); return; }
        if (t !== me.find) return;                                 /* 단추 위의 Enter 는 누름이 된다 */
        e.preventDefault();
        /* 새 목록을 기다리는 중이면 — ↑↓ 로 고른 줄은 보고 고른 것이라 그 줄, 친 글이 있으면 그 글의 첫 줄(목록이 선 뒤). 둘 다 아니면
           아직 아무것도 안 보인 것이라 버린다 */
        if (!me.stale || me.arrow) pickGo(); else if (cut(me.q)) me.want = true;
      } else if (k === 'Tab') {
        l = qa(me.dlg, 'button, input').filter(shown);
        var i = l.indexOf(t), n = l.length;
        if (!n) return;
        e.preventDefault();
        l[i < 0 ? 0 : (i + (e.shiftKey ? n - 1 : 1)) % n].focus();
      }
    }
    document.addEventListener('keydown', function(e){ if (pk && root.isConnected !== false) pickKey(e); }, true);

    function choose(k, row, item){
      var mid = row.getAttribute('data-mid') || '', n = row.getAttribute('data-p'), href = item.getAttribute('data-href') || '';
      shut(true);
      if (flying[mid] && /^(again|resend|give)$/.test(k)) { bad(mid, T.going2, true); return; }
      if (k === 'move') { if (S.pick) S.pick({mid: mid, p: n, row: row}); return; }
      if (k === 'kill') { api.kill(); return; }
      if (k === 'open') { if (W.wdBack && W.wdBack.after) W.wdBack.after(function(){ go(href); }); else go(href); return; }
      if (n !== null && (!mid || has(row, 'bad'))) { if (api.pend(n, k) && k === 'again') { say(T.copy); api.focus(); } return; }
      if (k === 'again') take(mid);
      else if (k === 'resend') run('resend', mid, function(){ return api.op('resend', {mid: mid}, row.getAttribute('data-sid') || undefined); }, null,
                                   function(j){ if (j.late === 'resent') say(T.resent); }, true);
      else if (k === 'give') run('give', mid, function(){ return api.give(mid); }, null, function(){}, true);
      else if (k === 'all') run('all', mid, mine('undo', mid, {how: 'all'}), null, function(){ say(T.stopping); }, true);
      else if (k === 'unstop') run('unstop', mid, function(){ return api.op('stop/cancel', {}); }, null,
                                   function(j){ say(j.late === 'stopped' ? T.noStop : T.going); }, true);
    }

    /* ── 점 셋 메뉴 ── */
    /* 세션이 정하는 끝줄은 말풍선이 아니라 조각 뿌리가 든다(`data-sa-tail`) — 열 때와, 열린 동안 그 값이 바뀔 때 다시 붙인다. 바뀌었으면 true */
    function tail(menu){
      var f = q1(api.body, '.sc-frag'), v = menu.hasAttribute('data-notail') || !f ? '' : f.getAttribute('data-sa-tail') || '';
      var old = q1(menu, '[data-tail]');
      if ((old ? old.getAttribute('data-sa') : '') === v) return false;
      if (old) menu.removeChild(old);
      if (v !== 'all' && v !== 'unstop') return true;
      var b = document.createElement('button');
      b.setAttribute('type', 'button'); b.setAttribute('role', 'menuitem'); b.setAttribute('data-sa', v); b.setAttribute('data-tail', '1');
      b.textContent = T[v];
      menu.insertBefore(b, q1(menu, '.sa-foot'));
      return true;
    }
    /* 그 글 아래, 모자라면 위. 둘 다 모자라면(폰의 낮은 시트, 화면보다 긴 글) 보이는 칸 안으로 밀어 넣고 넘치면 메뉴가 구른다. 한 번 정한
       쪽은 연 동안 안 바꾼다 — 상태가 바뀌어도 줄이 손 밑에서 안 움직인다 */
    function place(){
      var m = open.menu, st = m.style, row = open.row;
      if (!row.getBoundingClientRect || !api.body.getBoundingClientRect) return;
      st.top = st.bottom = st.maxHeight = st.overflowY = '';
      var r = row.getBoundingClientRect(), v = api.body.getBoundingClientRect(), h = m.offsetHeight || 0, bot;
      if (open.box) v = open.box.getBoundingClientRect();
      bot = open.box ? v.bottom : api.body.contains(row) ? v.bottom : r.bottom;      /* 올리는 중 자리는 흐름 상자 아래다 */
      if (open.up === null) open.up = bot - r.bottom >= h + 4 ? false : r.top - v.top >= h + 4 ? true : 0;
      if (open.up === true) { st.top = 'auto'; st.bottom = '100%'; }
      else if (open.up === 0) {
        var b = open.btn.getBoundingClientRect();
        st.top = Math.round(Math.max(v.top + 4, Math.min(b.bottom, bot - h - 4)) - r.top) + 'px';
        if (h > bot - v.top - 8) { st.maxHeight = Math.round(bot - v.top - 8) + 'px'; st.overflowY = 'auto'; }
      }
    }
    function back(){ if (W.wdBack && open) W.wdBack.panel(open.menu, function(){ shut(false); }); }      /* 폰의 뒤로는 이 메뉴만 닫는다(이슈 #20682) */
    function roll(p){ all('.tk-out').forEach(function(x){ if (x !== p) x.classList.remove('tk-out'); }); if (p) p.classList.add('tk-out'); }
    function menuOn(row, up){
      var menu = q1(row, '.sa-menu'), b = q1(row, '.sa-one');
      if (!menu || !b) return false;
      /* 올리는 중 자리는 구르는 상자다 — 다 보이면 메뉴가 넘치게 두고(`tk-out`), 구르는 중이면(`box`) 그 안에 세운다 */
      var pend = row.closest('.tk-pend'), rolls = !!pend && pend.scrollHeight > pend.clientHeight + 1;
      open = {id: idOf(row), row: row, btn: b, menu: menu, up: up, box: rolls ? pend : null};
      roll(rolls ? null : pend);
      tail(menu);
      menu.hidden = false;
      if (b.getAttribute('aria-haspopup')) b.setAttribute('aria-expanded', 'true');
      place();
      back();
      return true;
    }
    function items(){ return open ? qa(open.menu, '[role=menuitem]') : []; }
    function focusIn(k){                                /* k — 메뉴 줄 열쇠. 없으면 그릇: 손으로 열면 첫 줄이 고른 것처럼 보이지 않게 */
      var it = k && k !== 'menu' ? items().filter(function(x){ return x.getAttribute('data-sa') === k; })[0] : null, to = it || open.menu;
      if (!it) open.menu.setAttribute('tabindex', '-1');
      if (to.focus) to.focus({preventScroll: true});
    }
    function show(row, key){
      shut(false);
      if (!menuOn(row, null)) return;
      if (key) { var f = items()[0]; focusIn(f ? f.getAttribute('data-sa') : ''); }
      else if (!api.touch()) focusIn('');
    }
    function shut(refocus){
      if (!open) return;
      var o = open;
      open = null;
      o.menu.hidden = true;
      roll();
      if (o.btn.getAttribute('aria-haspopup')) o.btn.setAttribute('aria-expanded', 'false');
      if (W.wdBack) W.wdBack.panel(o.menu, function(){});
      if (!refocus) return;
      if (W._kb0 && W._kb0.giveBack) W._kb0.giveBack(o.menu, o.btn, api.ta); else if (o.btn.focus) o.btn.focus();
    }

    /* ── 조각을 그린 뒤 ── */
    function onFrag(){
      var seen = {}, news = '';
      all('.ln.mine[data-mid]').forEach(function(r){
        var mid = r.getAttribute('data-mid');
        if (!mid) return;
        seen[mid] = r;
        if (marks[mid]) { r.saWas = r.getAttribute('data-h') ? null : r.saWas; draw(r, marks[mid]); busy(r, true); return; }
        if (fly[mid]) busy(r, true);
        var look = r.getAttribute('data-look') || '', ln = q1(r, '.sa-line'), w;
        turn(mid, look);
        if (!ln) return;
        if (r.getAttribute('data-h') === '' || (r.saWas && has(ln, 'bad'))) return;      /* 아직 우리가 그린 줄이다 */
        w = String(ln.textContent);
        if (also[mid] && w.indexOf('「') >= 0 && w.indexOf(also[mid]) < 0) { ln.innerHTML += ' · ' + also[mid]; w = String(ln.textContent); }
        if (late[mid] === 2) {                         /* 서버는 늦은 멈춤을 안 적는다 — 「답함 9초」 뒤에 붙인다 */
          if (/^답함/.test(w) && w.indexOf(T.tail) < 0) { ln.innerHTML += T.tail; w = String(ln.textContent); }
        } else if (late[mid] && w.indexOf(T.lateUndo) !== 0) {
          if (w === T.stopping || w === T.dropped) { w = T.lateUndo + w; ln.textContent = w; } else delete late[mid];
        }
        w = w.replace(/^\d+/, '');
        if (words[mid] !== undefined && words[mid] !== w && w) news = r.getAttribute('data-due') !== null ? '' : w;
        words[mid] = w;
      });
      if (news) say(news);
      if (open) {
        var row = open.row, up = open.up;
        if (!root.contains(row) || seen[open.id] && seen[open.id] !== row) {
          row = seen[open.id];
          var o = open;
          open = null; roll();
          if (!row || !menuOn(row, up)) { if (W.wdBack) W.wdBack.panel(o.menu, function(){}, function(){ return false; }); if (!api.touch() && lostFocus()) api.focus(); }
        } else if (tail(open.menu)) { if (lostFocus() && !api.touch()) focusIn(''); place(); }
      }
      all('.ln.mine').forEach(function(r){
        var k = r.saFocus;
        if (k === undefined) return;
        delete r.saFocus;
        if (k !== 'one' && k && open && open.row === r) focusIn(k);
        else { var b = q1(r, '.sa-one'); if (b && b.focus) b.focus({preventScroll: true}); }
      });
      sync();
      framed = true;
      chase();
    }
    /* 그림이 바뀐 때를 적는다 — 손이 가는 사이 바뀐 그림을 가른다(누름의 `turned`). `from` 은 이 글을 앞서 부르던 이름이다: 올리는 중 말풍선에
       행 번호가 서면 부르는 이름이 바뀌는데, 막 바뀐 그림은 그대로 막 바뀐 것이다 */
    function turn(id, look, from){ if (!looks[id] && looks[from]) looks[id] = looks[from]; var was = looks[id]; if (!was || was.look !== look) looks[id] = {look: look, was: was ? was.look : '', at: was ? Date.now() : 0}; }
    function lostFocus(){ var a = document.activeElement; return !a || a === document.body; }

    /* ── 누름 ── */
    function again(){ return K().again || 600; }
    /* 방금 누른 자리의 둘째 누름인가 — 같은 글이거나, 손이 그 자리에 있거나, 자판으로 이어 누른 것이다. 메뉴를 연 누름은 그 그림만 막는다:
       바로 아래 줄을 빨리 고르는 손을 삼키지 않는다 */
    function twice(e){
      if (!hot || Date.now() - hot.at >= again()) return false;
      var t = e.target, b = t && t.closest ? t.closest('[data-sa]') : null, same = !!b && idOf(b.closest('.ln.mine')) === hot.id;
      if (hot.more) return same && has(b, 'sa-one');
      if (same) return true;
      if (e.type === 'click' && !e.detail) return !!hot.key && !!b;
      return !hot.key && Math.abs(e.clientX - hot.x) <= NEAR && Math.abs(e.clientY - hot.y) <= NEAR;
    }
    /* 누르고 있는 동안 그리기를 미룬다. 손을 뗀 뒤 click 이 올 때까지이고, 안 오면(길게 눌러 이름 보기, 밖에서 뗌) 스스로 풀린다 */
    function hold(ms){ clearTimeout(down); down = setTimeout(free, ms); }
    function free(){ clearTimeout(down); down = 0; var l = waiting; waiting = []; l.forEach(function(f){ f(); }); }
    function after(f){ if (down) waiting.push(f); else f(); }
    function onOne(e){ return !!(e.target && e.target.closest && e.target.closest('[data-sa],.ln.turn button')); }      /* 통화의 말풍선 단추도 — 눌린 채 갈리면 누름이 사라진다(이슈 #20871) */
    root.addEventListener('pointerdown', function(e){ if (onOne(e)) hold(3000); }, true);
    document.addEventListener('pointerup', function(){ if (down) hold(400); }, true);
    function cancel(){ if (down) hold(0); }
    document.addEventListener('pointercancel', cancel, true);
    document.addEventListener('click', function(){ if (down) hold(0); }, true);
    root.addEventListener('keydown', function(e){ if (e.key === ' ' && onOne(e)) hold(3000); }, true);      /* Space 의 click 은 뗄 때 온다 */
    document.addEventListener('keyup', function(e){ if (down && e.key === ' ') hold(0); }, true);
    function eat(e){ e.preventDefault(); e.stopPropagation(); if (e.stopImmediatePropagation) e.stopImmediatePropagation(); }
    root.addEventListener('mousedown', function(e){
      if (twice(e)) { eat(e); return; }
      /* 폰에서 쓰던 중이면 그림을 눌러도 글 칸의 초점(자판)을 지킨다 — 접혔다 다시 올라오지 않게 */
      var b = e.target && e.target.closest ? e.target.closest('.sa-one') : null;
      if (b && api.touch() && api.ta && document.activeElement === api.ta) e.preventDefault();
    }, true);
    root.addEventListener('click', function(e){ if (twice(e)) eat(e); }, true);
    root.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-sa]') : null, row = b ? b.closest('.ln.mine') : null;
      if (!row || e.defaultPrevented) return;
      var one = has(b, 'sa-one'), k = b.getAttribute('data-sa'), id = idOf(row), mid = row.getAttribute('data-mid') || '', c = looks[id];
      var turned = one && !!c && !!c.was && Date.now() - c.at < again() ? c.was : '';
      e.preventDefault();
      if (turned && k === 'more') return;              /* 누르려던 그림이 막 점 셋으로 바뀌었다(그새 옮겼거나 답했다) */
      hot = {at: Date.now(), x: e.clientX, y: e.clientY, key: e.detail ? '' : lastKey || 'Enter', id: id, more: one && k === 'more'};
      if (!one || k === 'resend') { choose(k, row, b); return; }      /* 「다시 보내기」가 그림 자리에 서는 것은 통화에서 맡긴 글뿐이다 */
      if (k === 'more') { if (open && open.id === id) shut(true); else show(row, !e.detail); return; }
      shut(false);
      if (!mid) { if (api.pend(row.getAttribute('data-p'), k)) gave(); return; }
      undo(mid, k === 'undo' ? 1 : turned === 'undo' ? 2 : 0);
    });
    /* 올리는 중이던 글이 글 칸에 돌아왔다(서버는 모르는 글이라 답을 기다리지 않는다). `maybe` 면 서버가 받았을 수도 있어 취소했다고 안 한다. `quiet` 는
       여기서 누른 것이 아니라 초점을 안 옮긴다 */
    function gave(maybe, quiet){ say(maybe ? T.copy : T.back); if (!quiet && !api.touch()) api.focus(); sync(); }
    document.addEventListener('pointerdown', function(e){
      if (open && !open.menu.contains(e.target) && !open.btn.contains(e.target)) shut(false);
    }, true);

    /* ── 글쇠 ── */
    /* 누르고 있는 Enter·Space 는 한 번이다 — 그림이 바뀌거나 초점이 글 칸으로 옮겨 간 뒤에도 뗄 때까지 삼킨다. 600ms 안에 다시 누른 것도 */
    root.addEventListener('keydown', function(e){
      if (e.key !== 'Enter' && e.key !== ' ') return;
      var b = e.target && e.target.closest ? e.target.closest('[data-sa]') : null;
      if ((e.repeat && (b || keyDown === e.key)) || (hot && hot.key === e.key && Date.now() - hot.at < again())) { eat(e); return; }
      if (b) keyDown = lastKey = e.key;
    }, true);
    document.addEventListener('keyup', function(e){ if (e.key === keyDown) keyDown = ''; }, true);
    function focusOne(b){
      if (!b) return;
      b.focus({preventScroll: true});
      if (b.scrollIntoView) b.scrollIntoView({block: 'nearest'});
      sync();
    }
    root.addEventListener('keydown', function(e){
      if (e.defaultPrevented || e.isComposing || e.keyCode === 229) return;
      var t = e.target, k = e.key, l, i;
      if (t === api.ta) {
        if (!fromEmpty(e, String(api.ta.value || ''))) return;
        l = icons();
        if (!l.length) return;
        e.preventDefault(); e.stopPropagation();
        focusOne(next(l, null, 'ArrowUp'));
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (open && open.menu.contains(t)) {
        if (k === 'Tab') { shut(true); return; }
        l = items(); i = l.indexOf(t);
        if (!l.length || !/^(ArrowUp|ArrowDown|Home|End)$/.test(k)) return;
        i = k === 'Home' ? 0 : k === 'End' ? l.length - 1 : k === 'ArrowDown' ? (i + 1) % l.length : i < 0 ? l.length - 1 : (i - 1 + l.length) % l.length;
        e.preventDefault(); e.stopPropagation();
        hot = null;                                    /* 줄을 옮겼으면 다음 Enter 는 둘째 누름이 아니다 */
        l[i].focus();
        return;
      }
      if (!has(t, 'sa-one')) return;
      var ch = W._kb0 && W._kb0.ch ? W._kb0.ch(e) : k;
      if (k === 'ArrowUp' || k === 'ArrowDown') {
        var to = next(icons(), t, k);
        if (to !== t) hot = null;                      /* 메뉴와 같다 — 다른 글로 옮겼으면 다음 Enter 는 그 글의 첫 누름이다 */
        if (to) focusOne(to); else api.focus();
      } else if (ch === '.') {
        if (e.repeat) { eat(e); return; }
        show(t.closest('.ln.mine'), true);
      } else if (k === 'Escape' && !open) api.focus();
      else return;
      e.preventDefault(); e.stopPropagation();
    });
    document.addEventListener('keydown', function(e){
      if (e.key === 'Escape' && open && W._kb0 && W._kb0.takeEsc(e)) { shut(true); e.stopPropagation(); }
    }, true);

    root.addEventListener('tk:frag', onFrag);
    document.addEventListener('visibilitychange', function(){ sync(); if (!document.hidden) chase(); });
    /* 창을 떠난다 — 기다리던 것을 놓아 새로 읽은 창이 곧바로 잇게 한다 */
    if (W.addEventListener) W.addEventListener('pagehide', function(){
      var o = api.owed();
      Object.keys(o).forEach(function(mid){ if (o[mid].by === ME) drop(mid, o[mid].at); });
    });
    S.undo = function(mid){ return undo(mid, 1); };      /* 올리는 중에 누른 취소 — 다 올라가 행이 선 뒤 `web/sessionchat.js` 가 부른다 */
    /* 통화의 말풍선(`web/talkcall.js`)이 부른다 — 이 글 멈춤(`late` 면 막 멈춤으로 바뀐 취소를 누른 것이다), 다시 쓰기, 다시 보내기 */
    S.stop = function(mid, late){ return undo(mid, late ? 2 : 0); }; S.again = take; S.shut = shut;
    S.after = after; S.held = function(){ return !!down; };
    S.turn = turn; S.chase = chase;
    S.gave = gave; S.sync = sync; S.bad = bad; S.say = say; S.pick = pickOpen;
    S.isOpen = function(){ return !!open; };
    return S;
  }

  W.WDSent = {pure: {left: left, full: full, join: join, next: next, unreached: unreached, fromEmpty: fromEmpty, side: side, menu: menuHtml}, carry: carry, bind: bind};
})();
