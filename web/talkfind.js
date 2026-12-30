(function(){
  /* 대화 면 「이 대화에서 찾기」(이슈 #20301) — `talkview` 페이지가 `TALKMINE_JS` 뒤에 인라인으로 싣는다. 이 앞부분은 DOM·타이머를 모르는
     순수 판단이고 `window.WDTalkFind` 로 내놓는다(시험: tests/test_talkfind_js.py). 화면에 붙이는 `bind` 는 이 아래가 잇는다.
     정본: specs/2026-12-11-20253-pan3-relay-and-find.md 4절, 같은 폴더 시안 decisions.md 판단 14~32·37~45(글자는 시안과 같다). 범위 칩은
     결정 20253.11 답대로 켬끔 칩 둘(「글」·「도구 호출·결과」)이다.

     서버(`GET /issues/<id>/talk/find?q=&scope=text|tool|all`, `talkfind.py`) 응답: hits[{round, sid8, k(흐름 `data-k`), at, who(me|session|log|tool),
     tool_name, excerpt(약 160자), body(1,200자까지)}] — 새 것부터 200곳까지 · total(전체 수) · text_hits · tool_hits(범위와 상관없이 늘) · capped ·
     partial(5초 상한) · unread_rounds(못 읽은 회차). 고른 뒤 오가기는 내 글 오가기와 같은 줄로 가기(`WDTalkMine.seeker`)를 쓴다. */

  var SCOPE_KEY = 'talk:find-scope';   /* 범위 칩 — 기기마다 마지막 값(보기 설정과 같이, 설계 5절) */
  var NOTE_KEY = 'talk:ctrlf';         /* Ctrl+F 알림 — 탭마다 한 번(sessionStorage, 판단 43) */
  var T = {
    title: '이 대화에서 찾기', ph: '찾을 말', text: '글', tool: '도구 호출·결과',
    loading: '찾는 중', err: '관제소에 닿지 않아 찾지 못했다', retry: '다시 찾기',
    global: '통합 검색에서 찾기', toolGo: '도구 호출·결과까지 찾기', notDrawn: '· 흐름에 아직 없음', outside: '회차 밖',
    partial: '5초 안에 다 못 찾았다 — 온 데까지다. 낱말을 더 넣어 좁힌다.',
    ctrlF: '브라우저 찾기는 그려진 글만 본다 — 안 불러온 회차까지는 f',
    navName: '찾은 곳 오가기', navPhone: '찾은 곳', roundLoading: '회차 받는 중', earlyLoading: '첫 회차 전 기록 받는 중'
  };

  function words(q){ return String(q == null ? '' : q).toLowerCase().split(/\s+/).filter(Boolean); }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  /* 아이콘은 `icon('…')` 리터럴로 쓴다 — 아이콘 폰트 재생성 걷기(`icon_scan`)가 이 이름을 보고 subset 에 넣는다. 「찾는 중」은 돈다(#20252) */
  function icon(n){ return '<span class="msr' + (n === 'progress_activity' ? ' spin' : '') + '" aria-hidden="true">' + n + '</span>'; }
  function num(n){ return String(n | 0).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
  function hm(s){ s = String(s || ''); return s.length >= 16 ? s.slice(11, 16) : ''; }
  function md(s){ s = String(s || ''); return s.length >= 10 ? s.slice(5, 10) : ''; }

  /* ── 범위 칩(결정 20253.11) — {text, tool}. 처음은 글만. 둘 다 끌 수는 없다 — 마지막 하나를 끄면 다른 하나가 켜진다 ── */
  function scopeOf(sc){ return sc && sc.text && sc.tool ? 'all' : sc && sc.tool ? 'tool' : 'text'; }
  function scopeFrom(v){ return v === 'all' ? {text: true, tool: true} : v === 'tool' ? {text: false, tool: true} : {text: true, tool: false}; }
  function toggle(sc, which){
    var o = {text: !!(sc && sc.text), tool: !!(sc && sc.tool)}, other = which === 'tool' ? 'text' : 'tool';
    o[which] = !o[which];
    if (!o.text && !o.tool) o[other] = true;
    return o;
  }

  /* 누가(판단 22) — 발췌 앞 흐린 글. 도구는 맞은 쪽(서버 `tool_part` — input 호출·result 결과·both 둘 다)으로 가르고, 내 글은 서버 이름표
     (`label` — 결정 카드에 쓴 글 「결정 … 답」 따위)가 있으면 그것 */
  function who(h){
    var w = h && h.who;
    if (w === 'me') return h.label || '나';
    if (w === 'session') return '세션';
    if (w === 'tool') {
      var part = h.tool_part === 'input' ? '호출' : h.tool_part === 'both' ? '호출·결과' : '결과';
      return '도구 ' + (h.tool_name ? h.tool_name + ' ' : '') + part;
    }
    return '기록';
  }
  /* 글에 낱말 자리를 칠한다 — 겹친 자리는 합친다. `from` 이 있으면 그 앞을 「…」로 자른다(시안 `paint`) */
  function paint(text, q, from){
    var w = words(q), t = String(text == null ? '' : text), low = t.toLowerCase(), rs = [], m = [];
    w.forEach(function(x){ var i = 0; while ((i = low.indexOf(x, i)) >= 0) { rs.push([i, i + x.length]); i += x.length; } });
    rs.sort(function(a, b){ return a[0] - b[0]; });
    rs.forEach(function(r){ if (m.length && r[0] <= m[m.length - 1][1]) m[m.length - 1][1] = Math.max(m[m.length - 1][1], r[1]); else m.push(r.slice()); });
    var s = from || 0, out = s > 0 ? '…' : '', at = s;
    m.forEach(function(r){
      if (r[1] <= s) return;
      var a = Math.max(r[0], s);
      out += esc(t.slice(at, a)) + '<mark>' + esc(t.slice(a, r[1])) + '</mark>';
      at = r[1];
    });
    return out + esc(t.slice(at));
  }
  /* 발췌(판단 40) — 세 줄(CSS), 줄 머리 꼬리표(「[...]」 16자 안)는 늘 남기고, 첫 맞은 자리가 41자 뒤면 그 앞 16자부터 「…」 */
  function snip(text, q){
    var t = String(text == null ? '' : text), w = words(q), low = t.toLowerCase(), i = -1;
    for (var k = 0; k < w.length && i < 0; k++) i = low.indexOf(w[k]);
    var tag = /^\[[^\]]{1,16}\]\s{0,8}/.exec(t), tl = tag ? tag[0].length : 0;
    if (i <= 40) return paint(t, q, 0);
    return (tag ? esc(tag[0].trim()) + ' ' : '') + paint(t, q, Math.max(tl, i - 16));
  }

  /* 회차 묶음(판단 21) — 새 것 차례 그대로 회차마다 묶고 번호 `no` 는 새 것부터(목록 번호 = 오가기 번호, 판단 37). 회차가 없는 곳은 맨 아래
     「회차 밖」. `drawn(sid8)` 이 거짓이면 머리에 「· 흐름에 아직 없음」. 회차 시작 시각은 곳의 `round_at` 이 있을 때만 단다 */
  function groups(hits, drawn){
    var out = [], by = {}, outside = null;
    (hits || []).forEach(function(src, i){
      var x = Object.assign({}, src, {no: i + 1}), n = src.round == null ? null : src.round;
      if (n == null) {
        /* 첫 회차 전 곳(이력 줄 따위) — 흐름 창이 마지막 회차부터라 그 줄이 안 그려졌으면 「· 흐름에 아직 없음」 */
        if (!outside) outside = {n: null, sid8: '', head: T.outside, drawn: !drawn || !!drawn('', null, src.k), items: []};
        outside.items.push(x); return;
      }
      if (!by[n]) {
        var at = String(src.round_at || '');
        by[n] = {n: n, sid8: src.sid8 || '', head: n + '회차' + (at.length >= 16 ? ' · ' + at.slice(5, 10) + ' ' + at.slice(11, 16) + ' 시작' : ''),
                 drawn: !drawn || !!drawn(src.sid8 || '', n), items: []};
        out.push(by[n]);
      }
      by[n].items.push(x);
    });
    if (outside) out.push(outside);
    return out;
  }
  /* 요약 글(판단 17) — 「7곳 · 2·1회차」(회차는 큰 것부터) */
  function summary(hits){
    var hs = hits || [], rs = {};
    hs.forEach(function(h){ if (h.round != null) rs[h.round] = 1; });
    var ks = Object.keys(rs).map(Number).sort(function(a, b){ return b - a; });
    return num(hs.length) + '곳' + (ks.length ? ' · ' + ks.join('·') + '회차' : '');
  }
  function unreadList(u){
    if (Array.isArray(u)) return u.filter(function(x){ return x != null && x !== ''; });
    return u ? [u] : [];
  }
  /* 판 위 노란 줄(판단 41·45) — 상한(전체 수 `total` 과 실린 회차), 시간 넘음, 못 읽은 회차. 결과는 그대로 보인다 */
  function notices(r){
    if (!r) return [];
    var out = [], hs = r.hits || [];
    if (r.capped) {
      var oldest = null;
      hs.forEach(function(h){ if (h.round != null && (oldest == null || h.round < oldest)) oldest = h.round; });
      var head = (r.total ? num(r.total) + '곳 중 ' : '') + '새 것부터 ' + num(hs.length) + '곳에서 멈췄다';
      var where = oldest == null ? '' : oldest > 1
        ? ' — ' + oldest + '회차까지 실렸고 ' + (oldest - 1 === 1 ? '1회차' : '1~' + (oldest - 1) + '회차') + '는 안 봤다'
        : ' — 1회차까지 실렸고 더 옛 곳이 남았다';
      out.push(head + where + '. 낱말을 더 넣어 좁힌다.');
    }
    if (r.partial) out.push(T.partial);
    var u = unreadList(r.unread_rounds);
    if (u.length) out.push(u.join('·') + '회차 기록을 읽지 못했다 — 그 회차는 빠졌다.');
    return out;
  }
  /* 무엇에서 찾았나(빈 칸 안내·0곳 글) */
  function what(sc, tail){
    var s = scopeOf(sc);
    if (tail) return s === 'all' ? '글·도구 호출·결과가' : s === 'tool' ? '도구 호출·결과가' : '글이';
    return s === 'all' ? '내 글·세션 글·기록 줄·도구 호출·결과' : s === 'tool' ? '도구 호출·결과' : '내 글·세션 글·기록 줄';
  }
  /* 칩(판단 39) — 끔: 흐린 아이콘 + 테두리, 켬: 강조 `check` + 고른 바탕 + 강조 테 + 굵게(CSS). 수는 받은 값이 있으면 늘 단다 */
  function chipHtml(which, on, n){
    var ic = on ? icon('check') : which === 'tool' ? icon('build') : icon('chat');
    return '<button type="button" class="fd-chip" data-fda="chip-' + which + '" aria-pressed="' + (on ? 'true' : 'false') + '">' + ic
      + '<span>' + (which === 'tool' ? T.tool : T.text) + '</span>' + (n != null ? '<span class="n">' + num(n) + '곳</span>' : '') + '</button>';
  }
  function zeroTool(st){
    var r = st.res;
    return !!(r && st.q && !(r.hits || []).length && st.sc.text && !st.sc.tool && (r.tool_hits | 0) > 0);
  }
  /* 칩 줄 — 칩 둘과 요약 글. 다시 찾는 동안(앞 결과가 있다)은 요약 자리에 도는 아이콘만(구현 몫 6.2) */
  function ctlHtml(st){
    var r = st.res, has = !!(r && st.q);
    var chips = zeroTool(st) ? '' : chipHtml('text', st.sc.text, has ? r.text_hits | 0 : null) + chipHtml('tool', st.sc.tool, has ? r.tool_hits | 0 : null);
    var sum = st.status === 'loading' && r ? icon('progress_activity') : has && (r.hits || []).length ? esc(summary(r.hits)) : '';
    return chips + '<span class="fd-sum" aria-live="polite">' + sum + '</span>';
  }
  function notesHtml(st){
    if (!st.q || st.status === 'err') return '';
    return notices(st.res).map(function(t){ return '<div class="fd-note">' + icon('warning') + '<span>' + esc(t) + '</span></div>'; }).join('');
  }
  function rowHtml(x, st){
    var op = !!(st.open && st.open[x.k]);
    var txt = op ? paint(x.body || x.excerpt || '', st.q, 0) : snip(x.excerpt || '', st.q);
    return '<button type="button" class="ml-row fd-row' + (op ? ' open' : '') + '" data-fk="' + esc(x.k) + '" data-no="' + x.no + '"'
      + (st.cur === x.k ? ' aria-current="true"' : '') + ' aria-expanded="' + (op ? 'true' : 'false') + '">'
      + '<span class="no">' + x.no + '</span><span class="t1"><span class="who">' + esc(who(x)) + '</span>' + txt + '</span>'
      + '<span class="tm"><span>' + esc(hm(x.at)) + '</span><span>' + esc(md(x.at)) + '</span></span></button>';
  }
  /* 목록 칸(판단 21·28) — 빈 칸 안내 · 찾는 중 · 오류 · 0곳 · 회차 묶음 */
  function bodyHtml(st){
    var q = String(st.q || '').trim(), r = st.res, N = st.rounds;
    if (!q) {
      return '<div class="fd-hint">' + (N ? '이 이슈의 ' + N + '개 회차' : '이 이슈의 모든 회차') + ' — 흐름에 아직 안 불러온 회차까지 — '
        + what(st.sc) + '에서 찾는다. 낱말을 띄어 쓰면 모두 든 줄만 남는다.'
        + (st.desk ? '<br>내려가기 <kbd>↓</kbd> · 고른 곳으로 <kbd>Enter</kbd> · 펼쳐 보기 <kbd>Space</kbd> · 닫기 <kbd>Esc</kbd>' : '') + '</div>';
    }
    if (st.status === 'err') return '<div class="ml-state err">' + icon('report_problem') + '<span>' + T.err + '</span>'
      + '<button type="button" class="ml-b" data-fda="retry" data-keep-label="next">' + icon('refresh') + '<span>' + T.retry + '</span></button></div>';
    var hs = r ? r.hits || [] : [];
    /* 첫 요청과 앞 결과가 빈 다시 찾기는 「찾는 중」 — 앞 결과가 있으면 그대로 두고 요약 자리만 돈다(구현 몫 6.2) */
    if (!r || (st.status === 'loading' && !hs.length)) return '<div class="ml-state">' + icon('progress_activity') + '<span>' + T.loading + '</span></div>';
    if (!hs.length) {
      var all = !r.partial && !unreadList(r.unread_rounds).length, z = zeroTool(st);
      return '<div class="ml-state"><span>「' + esc(q) + '」 든 ' + what(st.sc, true) + ' 없다' + (all && N ? ' — ' + N + '개 회차 모두 봤다' : '') + '.'
        + (z ? ' 도구 호출·결과에는 ' + num(r.tool_hits) + '곳 있다.' : '') + '</span>'
        + (z ? '<button type="button" class="ml-b" data-fda="tool" data-keep-label="next">' + icon('build') + '<span>' + T.toolGo + '</span></button>'
             : '<button type="button" class="ml-b" data-fda="global" data-keep-label="next">' + icon('search') + '<span>' + T.global + '</span></button>') + '</div>';
    }
    var out = [];
    groups(hs, st.drawn).forEach(function(g){
      out.push('<h3 class="ml-gh">' + esc(g.head) + (g.drawn ? '' : '<span class="nl">' + T.notDrawn + '</span>') + '</h3>');
      g.items.forEach(function(x){ out.push(rowHtml(x, st)); });
    });
    return out.join('');
  }
  /* 판 전체(판단 17) — 머리 · 찾을 말 칸 · 칩 줄 · 노란 줄 · 목록. 그린 뒤에는 칸의 초점을 잃지 않게 칩 줄·노란 줄·목록만 다시 그린다 */
  function panelHtml(st){
    return '<div class="tk-ml tk-fd"><div class="ml-top"><div class="ml-sh"><h2>' + T.title + '</h2>'
      + '<button type="button" class="ml-x" data-fda="close" aria-label="닫기" title="닫기 (Esc)">' + icon('close') + '</button></div>'
      + '<div class="ml-flt"><input type="search" class="ml-q" data-fdq="1" name="talk-find-q" aria-label="' + T.ph + '" placeholder="' + T.ph + '"'
      + ' autocomplete="off" enterkeyhint="search" value="' + esc(st.qv != null ? st.qv : st.q) + '"></div>'
      + '<div class="fd-ctl" data-fdc="1">' + ctlHtml(st) + '</div><div class="fd-notes" data-fdn="1">' + notesHtml(st) + '</div></div>'
      + '<div class="ml-body" data-fdb="1">' + bodyHtml(st) + '</div></div>';
  }
  /* 오가기 줄 위치 글(판단 24) — 폰 「찾은 곳 5/7」(찾은 말은 줄 이름에), 데스크톱 「「말」 5/7」, 회차를 받는 동안 「n회차 받는 중」 */
  function posHtml(n, m, q, ph, loading){
    if (loading) return icon('progress_activity') + '<span>' + (typeof loading === 'number' ? loading + T.roundLoading : esc(loading)) + '</span>';
    return (ph ? '<span>' + T.navPhone + '</span>' : '<span class="fd-q">「' + esc(q) + '」</span>') + '<span><b>' + n + '</b>/' + m + '</span>';
  }
  /* 지금 곳 테(판단 25) — 줄 둘레 2px 강조 테. 내 글 말풍선은 그 칸(`>div`). 묶음 안 도구 줄도 고르게 자식 고르개가 아니다 */
  function cssStr(s){ return String(s).replace(/[\\"]/g, '\\$&').replace(/\n/g, '\\a '); }
  function ringCss(key){
    return '#sessionchat .sc-log [data-k="' + cssStr(key) + '"]' + (/^m:/.test(key) ? '>div' : '')
      + '{outline:2px solid var(--accent);outline-offset:2px}';
  }

  window.WDTalkFind = {T: T, words: words, scopeOf: scopeOf, scopeFrom: scopeFrom, toggle: toggle, who: who, paint: paint, snip: snip,
                       groups: groups, summary: summary, notices: notices, panelHtml: panelHtml, bodyHtml: bodyHtml, ctlHtml: ctlHtml,
                       posHtml: posHtml, ringCss: ringCss, bind: bind};

  /* ── 화면에 붙이기 ──────────────────────────────────────────────────────────────────────────────────────────────────
     대화 면 뿌리(id 가 sessionchat 이고 class 가 talk)에 `root.scApi`(web/sessionchat.js)와 `WDTalkMine.seeker` 가 있을 때 한 번 묶는다
     (`root.tkFind`). 여는 길은 셋 — 머리 단추·서랍 칸·⋮ 줄(모두 `data-act="find"`, ⋮ 메뉴 `web/talkmenu.js` 가 `open` 을 부른다)과 키 `f`
     (`web/keys.js`). 판 자리(판단 38): 폰은 셸 시트 92%, 데스크톱은 대화 칸 폭 960 이상이면 흐름 오른쪽에 붙는 칸(480), 그 밑은 머리 아래 뜬 판.
     「내 글 목록」 판·내 글 오가기·찾은 자리 칩과 한 번에 하나(판단 24·44). 상태는 메모리에만(면을 떠나면 끝). */
  function q1(el, s){ return el && typeof el.querySelector === 'function' ? el.querySelector(s) : null; }
  function hide(el, off){ if (el && el.hidden !== !!off) el.hidden = !!off; }
  function aria(el, k, v){ if (el && el.getAttribute(k) !== v) el.setAttribute(k, v); }
  function has(el, c){ return !!(el && el.classList && el.classList.contains(c)); }
  function feel(k, d){ var F = window.esqFeel; return F && F.K && typeof F.K[k] === 'number' ? F.K[k] : d; }
  var PHONEQ = '(max-width:1179px) and (pointer:coarse),(max-width:767px)';
  var DOCK_MIN = 960;                   /* 대화 칸 폭이 이만큼이면 붙는 칸(판단 38 — 흐름이 464px 이상 남는 값, 경험값) */
  /* 오가기 줄(판단 24) — [× ][제자리로][목록] · 위치 · [↑][↓]. 내 글 오가기 줄과 같은 꼴(`.tk-mb` 등) */
  var NAV = '<button type="button" class="tk-mb tk-mi1" data-fn="close" aria-label="오가기 끄기 — 이 자리에 머문다" title="끄기 — 이 자리에 머문다 (Esc)">'
    + icon('close') + '</button>'
    + '<button type="button" class="tk-mb" data-fn="home" title="찾기 전에 읽던 자리로">제자리로</button>'
    + '<button type="button" class="tk-mb" data-fn="list" title="찾은 곳 목록">목록</button>'
    + '<span class="tk-mpos" aria-live="polite"></span>'
    + '<button type="button" class="tk-mb tk-mi1 tk-mwalk" data-fn="up" aria-label="더 앞 찾은 곳" title="더 앞 찾은 곳 (Enter)">' + icon('arrow_upward') + '</button>'
    + '<button type="button" class="tk-mb tk-mi1 tk-mwalk" data-fn="down" aria-label="더 뒤 찾은 곳" title="더 뒤 찾은 곳 (Shift+Enter)">' + icon('arrow_downward') + '</button>';

  function bind(root){
    var M = window.WDTalkMine;
    if (!root || root.tkFind || !root.scApi || !root.classList || !root.classList.contains('talk') || !M || !M.seeker) return;
    var api = root.scApi, nav = q1(root, '.tk-fnav'), plus = q1(root, '.tk-plus'), headB = q1(root, '.tk-find');
    /* on 오가는 중 · cur 가리킨 곳 열쇠 · home 오가기 전 자리 · loading 앞 회차 받는 중(seeker) · frags 본 조각 수 · warn 경고 글 ·
       qv 칸의 글 · q 찾은 말 · sc 범위 칩 · status ''|'loading'|'err' · res 받은 결과 · resAt 그 결과를 받을 때의 조각 수(판단 30) ·
       open 펼친 행 · list 오가는 곳 목록(고를 때의 결과) · navQ 그 말 · opened 찾기가 편 도구 칸(떠날 때 다시 접는다, 판단 27) */
    var S = {on: false, cur: null, home: null, loading: null, frags: 0, warn: '', qv: '', q: '', sc: loadScope(), status: '', res: null,
             resAt: 0, open: {}, list: [], navQ: '', opened: []};
    var K = M.seeker(root, {state: S, styleId: 'tk-findpt', land: land, ring: ringCss, find: hitOf, paint: paintNav,
                            gone: function(){ off('auto'); }, onArrive: onArrive});
    root.tkFind = {open: openPanel, closePanel: function(){ closePanel('quiet'); }, quiet: function(){ off('auto'); }, go: go, state: S};
    if (nav) nav.innerHTML = NAV;
    var posEl = q1(nav, '.tk-mpos'), upB = q1(nav, '[data-fn=up]'), downB = q1(nav, '[data-fn=down]');

    function url(){ var f = String(root.dataset.flow || ''); return /\/flow$/.test(f) ? f.replace(/\/flow$/, '/find') : ''; }
    function phone(){ try { return !!(window.matchMedia && window.matchMedia(PHONEQ).matches); } catch (x) { return false; } }
    function focus(el){ if (el && el.focus) try { el.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ } }
    function loadScope(){ try { return scopeFrom(window.localStorage.getItem(SCOPE_KEY)); } catch (x) { return scopeFrom(''); } }
    function saveScope(){ try { window.localStorage.setItem(SCOPE_KEY, scopeOf(S.sc)); } catch (x) { /* 저장소를 못 쓴다 — 이 면에서만 */ } }
    function rounds(){ var m = q1(root, '.tk-menu'), n = m ? parseInt(m.getAttribute('data-rounds'), 10) : NaN; return n > 0 ? n : null; }
    /* 그 회차가 흐름에 있나 — 회차가 없는 곳은 그 줄이 있나 */
    function drawn(sid8, n, k){ return n == null ? !!K.byKey(k) : !!sid8 && !!K.byKey('s:' + sid8); }
    /* 도착 자리 — 흐름 높이 33%(판단 25, 손맛 `esqFeel.K.findLand`) */
    function land(){ return Math.round((api.body && api.body.clientHeight || 0) * feel('findLand', 0.33)); }
    function hitOf(k){
      for (var i = 0; i < S.list.length; i++) {
        var h = S.list[i];
        if (h.k === k) return {id: k, key: k, n: h.round == null ? null : h.round, sid8: h.sid8 || '', who: h.who,
                               from: h.round == null ? String(h.at || '') : ''};
      }
      return null;
    }
    function at(k){ for (var i = 0; i < S.list.length; i++) if (S.list[i].k === k) return i; return -1; }

    /* ── 오가기 ── */
    function paintNav(){
      if (!nav) return;
      hide(nav, !S.on);
      if (!S.on) return;
      var i = at(S.cur), m = S.list.length;
      var L = S.loading, h = posHtml(i + 1, m, S.navQ, phone(), !L ? 0 : L.n != null ? L.n : T.earlyLoading);
      if (posEl && posEl._h !== h) { posEl.innerHTML = h; posEl._h = h; }
      aria(nav, 'aria-label', T.navName + ' — ' + S.navQ);
      aria(upB, 'aria-disabled', !S.loading && i >= 0 && i < m - 1 ? 'false' : 'true');
      aria(downB, 'aria-disabled', !S.loading && i > 0 ? 'false' : 'true');
    }
    /* 음성을 녹음하는 동안에는 켜지 않는다(이슈 #20347) — 내 글 오가기와 같은 까닭 */
    function taken(){ return !!(root.tkRec && root.tkRec.busy && root.tkRec.busy()); }
    function start(){
      if (S.on) return;
      if (root.tkMine && root.tkMine.quiet) root.tkMine.quiet();      /* 내 글 오가기와 한 번에 하나(판단 24) */
      S.home = K.here();
      S.on = true;
      var inf = window._inf;
      try { if (inf && inf.state && inf.state().chip && inf.hide) inf.hide(); } catch (x) { /* 칩 없는 화면 */ }
      if (api.composeHold) api.composeHold(true);
    }
    /* 끄기 — `home` 은 찾기 전 자리로(제자리로), `x` 는 지금 자리에서(× ·Esc), `auto` 는 초점을 옮기지 않는다(다른 오가기가 섰다).
       찾기가 편 도구 칸은 자리를 떠날 때(제자리로)만 접는다 — 이 자리에 머물면(× ·Esc) 읽던 칸을 접지 않는다 */
    function off(how){
      if (!S.on) return;
      var h = S.home;
      if (how === 'home') refold(); else S.opened = [];
      S.on = false; S.cur = null; S.loading = null; S.home = null;
      K.point(null); K.warn(''); unmark(); paintNav();
      if (api.composeHold) api.composeHold(false);
      if (how === 'home') K.back(h);
      if (how !== 'auto') focus(phone() ? plus : headB);
    }
    function go(k){
      var it = hitOf(k);
      if (!it || taken()) return;
      start();
      refold();
      S.cur = k;
      K.warn('');
      K.seek(it);
      mark();
    }
    /* ↑ 더 앞(옛, 수가 커진다) · ↓ 더 뒤 — 끝이면 잠긴다(판단 37) */
    function walk(dir){
      if (!S.on || S.loading) return;
      var i = at(S.cur) + (dir === 'up' ? 1 : -1);
      if (i < 0 || i >= S.list.length) return;
      go(S.list[i].k);
    }

    /* 도구 안에서 찾은 곳(판단 27) — 묶음 보기여도 그 묶음과 도구 칸 하나만 펴고, 떠날 때 다시 접는다(사람이 만진 칸은 둔다). 보기 설정은
       그대로. 펴도 낱말이 안 보이면(결과가 잘렸다) 그 칸의 [다 보기]를 누른다 */
    var selfClick = false;
    function onArrive(el, it){
      if (it && /^t:/.test(it.key || '')) openTool(el);
      mark();
    }
    function openTool(el){
      var tv = has(root, 'tv-a') ? 'a' : has(root, 'tv-l') ? 'l' : 'b';
      var tb = el.closest ? el.closest('.tb') : null;
      if (tv === 'b' && tb && !has(tb, 'open')) {
        tb.classList.add('open');
        var tg = q1(tb, '.tg');
        if (tg) tg.setAttribute('aria-expanded', 'true');
        S.opened.push({k: tb.getAttribute('data-k'), tb: true});
      }
      if (tv !== 'a' && has(el, 'tool') && !has(el, 'open')) {
        el.classList.add('open');
        el.setAttribute('aria-expanded', 'true');
        S.opened.push({k: el.getAttribute('data-k'), tb: false});
      }
      var ws = words(S.navQ), txt = String(el.textContent || '').toLowerCase(), all = q1(el, '[data-act=tool-all]');
      if (all && all.click && !ws.every(function(w){ return txt.indexOf(w) >= 0; })) {
        selfClick = true;
        try { all.click(); } finally { selfClick = false; }
      }
    }
    function refold(){
      S.opened.forEach(function(o){
        var el = K.byKey(o.k);
        if (!el || !el.classList) return;
        el.classList.remove('open');
        var t = o.tb ? q1(el, '.tg') : el;
        if (t && t.setAttribute) t.setAttribute('aria-expanded', 'false');
      });
      S.opened = [];
    }
    /* 사람이 만진 칸은 다시 접지 않는다 — 도구 줄·묶음 머리를 누르거나 Enter·Space */
    function touched(e){
      if (selfClick || !S.opened.length) return;
      var t = e.target, b = t && t.closest ? t.closest('.tg') || t.closest('.tool') : null, ks = [];
      if (!b) return;
      /* 묶음 머리면 그 묶음, 도구 줄이면 그 줄과 그 줄을 품은 묶음(묶음을 접으면 만진 줄도 숨는다) */
      var tb = has(b, 'tg') ? b.parentNode : b.closest ? b.closest('.tb') : null;
      if (!has(b, 'tg')) ks.push(b.getAttribute('data-k'));
      if (tb && tb.getAttribute) ks.push(tb.getAttribute('data-k'));
      S.opened = S.opened.filter(function(o){ return ks.indexOf(o.k) < 0; });
    }
    /* 여는 손잡이 셋(머리 단추·서랍 칸·⋮ 줄)은 모두 `data-act="find"` — 뿌리 위임 하나 */
    root.addEventListener('click', function(e){
      touched(e);
      var b = e.target && e.target.closest ? e.target.closest('[data-act=find]') : null;
      if (b && (!root.contains || root.contains(b))) openPanel(b);
    });
    root.addEventListener('keydown', function(e){ if (e.key === 'Enter' || e.key === ' ') touched(e); });

    /* 화면 안 다른 찾은 곳(판단 42) — 오가는 동안 흐름의 맞은 줄은 모두 낱말 칠(CSS Highlight `tk-find`), 지금 곳은 테까지. 칠할 길이
       없는 브라우저는 테만(`web/infind.js` 와 같다). 1초 갱신이 줄 노드를 갈면 조각마다 다시 칠한다 */
    function hlOk(){ return !!(window.CSS && window.CSS.highlights && window.Highlight && typeof document !== 'undefined' && document.createTreeWalker); }
    function mark(){
      if (!S.on || !hlOk()) return;
      var ws = words(S.navQ), h = new window.Highlight();
      S.list.forEach(function(x){
        var el = K.byKey(x.k);
        if (!el) return;
        var tw = document.createTreeWalker(el, 4), n;                  /* NodeFilter.SHOW_TEXT */
        while ((n = tw.nextNode())) {
          var low = String(n.nodeValue || '').toLowerCase();
          ws.forEach(function(w){
            for (var i = low.indexOf(w); i >= 0; i = low.indexOf(w, i + w.length)) {
              var r = document.createRange();
              r.setStart(n, i); r.setEnd(n, i + w.length);
              h.add(r);
            }
          });
        }
      });
      window.CSS.highlights.set('tk-find', h);
    }
    function unmark(){ if (hlOk()) window.CSS.highlights.delete('tk-find'); }

    /* ── 찾기 판(판단 17·38) ── */
    var P = null;          /* 열린 판 {mode: 'sheet'|'float'|'dock', el, opener} */
    var timer = null, ctl = null, req = null, comp = false;
    function sheetOk(){
      var mq = '(max-width:1179px) and (pointer:coarse)';
      try { return !!(window.esqSheet && typeof window.esqSheet.open === 'function' && window.matchMedia && window.matchMedia(mq).matches); } catch (x) { return false; }
    }
    function sheetHost(){
      try { return typeof document !== 'undefined' && document.querySelector ? document.querySelector('.sheet .tk-fd') : null; } catch (x) { return null; }
    }
    function host(){ return !P ? null : P.mode === 'sheet' ? sheetHost() : P.el; }
    function panel(){
      var p = q1(root, '.tk-fpanel');
      if (!p && typeof document !== 'undefined' && document.createElement) {
        p = document.createElement('div');
        p.setAttribute('class', 'tk-fpanel');
        p.setAttribute('role', 'dialog');
        p.setAttribute('aria-label', T.title);
        p.hidden = true;
        root.appendChild(p);
      }
      return p;
    }
    function wide(){ var w = root.clientWidth || (root.getBoundingClientRect ? root.getBoundingClientRect().width : 0); return (w || 0) >= DOCK_MIN; }
    /* 붙는 칸은 흐름 상자와 같은 위·높이 — 흐름은 그만큼 좁아진다(뿌리 `tk-fdock`) */
    function place(){
      if (!P || P.mode === 'sheet') return;
      var p = q1(root, '.tk-fpanel');
      if (!p) return;
      var dock = wide();
      if (dock !== (P.mode === 'dock')) P.mode = dock ? 'dock' : 'float';
      if (dock) { p.classList.add('dock'); root.classList.add('tk-fdock'); }
      else { p.classList.remove('dock'); root.classList.remove('tk-fdock'); }
      var b = api.body, st = p.style;
      if (!st) return;
      if (dock && b && typeof b.offsetTop === 'number') { st.top = b.offsetTop + 'px'; st.height = b.offsetHeight + 'px'; }
      else { st.top = ''; st.height = ''; }
    }
    function state(){
      return {q: S.q, qv: S.qv, sc: S.sc, status: S.status, res: S.res, open: S.open, cur: S.on ? S.cur : null, rounds: rounds(),
              desk: !phone(), drawn: drawn};
    }
    function draw(){
      var h = host();
      if (!h) { if (P && P.mode === 'sheet') P = null; return; }          /* 남이 셸 시트를 갈아 끼웠다 — 손을 뗀다 */
      var st = state(), c = q1(h, '[data-fdc]'), n = q1(h, '[data-fdn]'), b = q1(h, '[data-fdb]');
      var a = typeof document !== 'undefined' ? document.activeElement : null;
      var fk = a && a.getAttribute && b && b.contains && b.contains(a) ? a.getAttribute('data-fk') : null;
      var fa = a && a.getAttribute && c && c.contains && c.contains(a) ? a.getAttribute('data-fda') : null;
      if (c) c.innerHTML = ctlHtml(st);
      if (n) n.innerHTML = notesHtml(st);
      if (b) {
        var top = b.scrollTop;
        b.innerHTML = bodyHtml(st);
        b.scrollTop = top;
        if (fk) focus(q1(b, '[data-fk="' + cssStr(fk) + '"]'));
      }
      if (fa) focus(q1(c, '[data-fda=' + fa + ']'));
    }
    function centerCur(){
      var h = host(), b = q1(h, '[data-fdb]'), c = q1(b, '[aria-current=true]');
      if (c && typeof c.offsetTop === 'number' && b.clientHeight) b.scrollTop = Math.max(0, c.offsetTop - (b.clientHeight - c.offsetHeight) / 2);
    }
    /* 닫은 뒤 초점 — 연 손잡이로. 닫힌 서랍 칸이면 ＋, 닫힌 ⋮ 메뉴 줄이면 폰 ＋·데스크톱 ⋮ */
    function back(op){
      if (op && op.closest) {
        var dr = op.closest('.tk-drawer'), mn = op.closest('.tk-menu');
        if (dr && dr.hidden) op = plus;
        else if (mn && mn.hidden) op = phone() ? plus : q1(root, '.tk-dmore');
      }
      focus(op || (phone() ? plus : headB));
    }
    /* 닫기 — 'choose'(곳을 골랐다 — 초점은 오가기 줄 몫)·'out'(바깥 누름 — 누른 자리가 초점)·'quiet'(다른 판이 선다)는 초점을 안 옮긴다 */
    function closePanel(how){
      var p = P;
      if (!p) return;
      P = null;
      if (timer) { clearTimeout(timer); timer = null; }
      if (p.mode === 'sheet') { if (sheetHost() && window.esqSheet.isOpen && window.esqSheet.isOpen()) window.esqSheet.close(); }
      else {
        var el = q1(root, '.tk-fpanel');
        if (el) { el.hidden = true; el.innerHTML = ''; el.classList.remove('dock'); if (el.style) { el.style.top = ''; el.style.height = ''; } }
        root.classList.remove('tk-fdock');
      }
      aria(headB, 'aria-expanded', 'false');
      if (how !== 'choose' && how !== 'out' && how !== 'quiet') back(p.opener);
    }
    function openPanel(opener){
      if (taken()) return;
      if (P) { var h0 = host(); if (h0) { focus(q1(h0, '[data-fdq]')); return; } P = null; }   /* 남이 셸 시트를 갈아 끼웠으면 새로 연다 */
      if (root.tkMine && root.tkMine.closeList) root.tkMine.closeList();   /* 내 글 목록 판과 한 번에 하나(판단 44) */
      var op = opener || (typeof document !== 'undefined' ? document.activeElement : null);
      var sheet = phone() && sheetOk(), me = {mode: sheet ? 'sheet' : wide() ? 'dock' : 'float', el: null, opener: op};
      var html = panelHtml(state());
      P = me;
      if (sheet) {
        var ok = window.esqSheet.open(html, {label: T.title, full: true, onClose: function(){
          if (P !== me) return;                                  /* 우리가 닫았거나(closePanel) 남이 갈아 끼웠다 */
          P = null; aria(headB, 'aria-expanded', 'false'); back(me.opener);
        }});
        if (ok === false) { P = null; return; }
      } else {
        var p = panel();
        if (!p) { P = null; return; }
        p.innerHTML = html; p.hidden = false;
        me.el = q1(p, '.tk-fd');
        place();
      }
      aria(headB, 'aria-expanded', 'true');
      var h = host();
      focus(q1(h, '[data-fdq]'));
      /* 결과가 낡으면(판단 30) — 다시 열 때 흐름에 새 조각이 왔으면 같은 말로 다시 찾는다. 판이 열린 동안에는 바꾸지 않는다 */
      if (S.q && S.res && S.frags > S.resAt) search();
      else if (S.on) centerCur();
    }

    /* 찾기 — 한글 조합이 끝나고 쉼(손맛 `esqFeel.K.findWait`, 200ms) 뒤에 부르고 앞 요청은 거둔다(판단 20). 범위 칩·다시 찾기는 바로 */
    function kick(){
      if (timer) clearTimeout(timer);
      timer = setTimeout(function(){ timer = null; search(); }, feel('findWait', 200));
    }
    function search(){
      var q = String(S.qv || '').trim();
      if (timer) { clearTimeout(timer); timer = null; }
      if (ctl) { try { ctl.abort(); } catch (x) { /* 이미 끝났다 */ } ctl = null; }
      S.q = q; S.open = {};
      if (!q) { req = null; S.res = null; S.status = ''; draw(); return; }
      var u = url();
      if (!u || typeof fetch !== 'function') { S.status = 'err'; draw(); return; }
      var mine = req = {};
      ctl = typeof AbortController === 'function' ? new AbortController() : null;
      S.status = 'loading';
      draw();
      var o = {cache: 'no-store', credentials: 'same-origin'};
      if (ctl) o.signal = ctl.signal;
      fetch(u + '?q=' + encodeURIComponent(q) + '&scope=' + scopeOf(S.sc), o)
        .then(function(r){ if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
        .then(function(j){
          if (req !== mine) return;
          req = null; ctl = null;
          var r = j && typeof j === 'object' ? j : {};
          S.res = {q: q, hits: Array.isArray(r.hits) ? r.hits : [], total: r.total | 0, text_hits: r.text_hits | 0, tool_hits: r.tool_hits | 0,
                   capped: !!r.capped, partial: !!r.partial, unread_rounds: r.unread_rounds || []};
          S.status = ''; S.resAt = S.frags;
          if (S.on && S.navQ === q) relist(S.res.hits);                 /* 같은 말로 다시 찾았다 — 오가는 곳도 새 결과로 */
          draw();
          if (S.on) { paintNav(); centerCur(); }
        }, function(e){
          if (req !== mine || (e && e.name === 'AbortError')) return;
          req = null; ctl = null;
          S.status = 'err';
          draw();
        });
    }
    /* 오가는 동안 다시 찾은 결과로 갈아 끼운다 — 가리킨 곳이 남았으면 그대로, 없어졌으면 그 시각보다 옛 곳 가운데 가장 새 곳(없으면 맨 옛
       곳)을 가리킨다. 흐름은 움직이지 않는다. 남은 곳이 없으면 오가기를 끈다 */
    function relist(hs){
      var old = S.list[at(S.cur)], list = hs.slice();
      S.list = list;
      if (at(S.cur) >= 0) return;
      if (!list.length) { off('auto'); return; }
      var t = old ? String(old.at || '') : '', i = 0;
      while (i < list.length - 1 && String(list[i].at || '') > t) i++;
      S.cur = list[i].k;
      K.point({key: S.cur});
    }
    /* 고르기 — 판을 닫고 그곳으로(판단 24), 초점은 ↑ */
    function choose(k){
      if (!S.res) return;
      S.list = S.res.hits.slice();
      S.navQ = S.res.q;
      closePanel('choose');
      go(k);
      focus(upB);
    }
    function expand(k){
      if (S.open[k]) delete S.open[k]; else S.open[k] = 1;
      draw();
    }
    function act(a, el){
      if (a === 'close') closePanel();
      else if (a === 'retry') search();
      else if (a === 'chip-text' || a === 'chip-tool' || a === 'tool') {
        S.sc = a === 'tool' ? {text: S.sc.text, tool: true} : toggle(S.sc, a === 'chip-tool' ? 'tool' : 'text');
        saveScope();
        if (S.q) search(); else draw();
        if (a === 'tool') focus(q1(host(), '[data-fdq]'));
      } else if (a === 'global') {
        var q = S.q;
        closePanel('quiet');
        if (window._sw && window._sw.open) window._sw.open('all', {q: q});
      }
    }

    /* 길게 누르기·Space — 그 행을 그 자리에서 펼친다(판단 23, `esqFeel.K.hold`·`slop`·`buzz`). 움직인 누름은 누름으로도 치지 않는다 */
    var press = null, eat = false;
    function rowOf(t){ var h = host(), r = t && t.closest ? t.closest('[data-fk]') : null; return r && h && h.contains && h.contains(r) ? r : null; }
    function inHost(t){ var h = host(); return !!(h && t && h.contains && h.contains(t)); }

    if (typeof document !== 'undefined' && document.addEventListener) {
      document.addEventListener('click', function(e){
        if (!P) return;
        var t = e.target;
        if (!t || !t.closest) return;
        if (inHost(t)) {
          if (eat) { eat = false; if (e.preventDefault) e.preventDefault(); return; }
          var r = rowOf(t);
          if (r) { choose(r.getAttribute('data-fk')); return; }
          var a = t.closest('[data-fda]');
          if (a) act(a.getAttribute('data-fda'), a);
          return;
        }
        /* 뜬 판은 바깥 누름에 닫힌다(붙는 칸은 흐름 곁의 칸이라 둔다). 여는 손잡이·오가기 줄 「목록」은 바깥이 아니다 */
        if (P.mode === 'float' && !t.closest('[data-act=find]') && !t.closest('[data-fn=list]')) closePanel('out');
      });
      document.addEventListener('input', function(e){
        var t = e.target;
        if (!P || !t || !t.closest || !t.closest('[data-fdq]') || !inHost(t)) return;
        S.qv = String(t.value || '');
        if (e.isComposing || comp) return;
        kick();
      });
      document.addEventListener('compositionstart', function(e){ if (P && inHost(e.target)) comp = true; });
      document.addEventListener('compositionend', function(e){
        if (!P || !inHost(e.target)) return;
        comp = false;
        S.qv = String(e.target.value || '');
        kick();
      });
      document.addEventListener('pointerdown', function(e){
        var r = P ? rowOf(e.target) : null;
        if (!r || (e.button != null && e.button !== 0)) return;
        var me = press = {r: r, x: e.clientX, y: e.clientY, id: e.pointerId, moved: false};
        me.t = setTimeout(function(){
          if (press !== me) return;
          press = null; eat = true;
          try { if (window.navigator && window.navigator.vibrate) window.navigator.vibrate(feel('buzz', 10)); } catch (x) { /* 진동 없음 */ }
          expand(r.getAttribute('data-fk'));
        }, feel('hold', 500));
      });
      document.addEventListener('pointermove', function(e){
        var p = press;
        if (!p || (p.id != null && e.pointerId != null && e.pointerId !== p.id)) return;
        var dx = e.clientX - p.x, dy = e.clientY - p.y;
        if (Math.sqrt(dx * dx + dy * dy) > feel('slop', 8)) { clearTimeout(p.t); press = null; eat = true; }
      });
      ['pointerup', 'pointercancel'].forEach(function(n){
        document.addEventListener(n, function(){ if (press) { clearTimeout(press.t); press = null; } });
      });
      /* 판 키(판단 29) — 칸: ↓ 첫 행 · Enter 1번으로. 행: ↑↓ · Enter 그곳으로 · Space 펼침. Esc 닫기(연 손잡이로). 먹은 키는 화면 키가 안 본다 */
      document.addEventListener('keydown', function(e){
        if (!P || e.isComposing || e.altKey || e.ctrlKey || e.metaKey) return;
        var t = e.target, h = host();
        var stop = function(){ e.preventDefault(); e.stopPropagation(); };
        /* 뜬 판은 초점이 판 밖이어도 Esc 로 닫힌다(내 글 목록 판과 같다) */
        if (e.key === 'Escape' && (inHost(t) || P.mode === 'float')) { if (!e.defaultPrevented) { stop(); closePanel(); } return; }   /* 앞 층이 받았으면 비킨다(#20292) */
        if (!inHost(t)) return;
        var rows = h.querySelectorAll ? Array.prototype.slice.call(h.querySelectorAll('[data-fk]')) : [];
        if (t.closest && t.closest('[data-fdq]')) {
          if (e.key === 'ArrowDown' && rows.length) { stop(); focus(rows[0]); }
          else if (e.key === 'Enter' && !e.shiftKey) {
            stop();
            if (timer) search();                                          /* 쉼 중이면 지금 찾는다 */
            else if (!req && rows.length) choose(rows[0].getAttribute('data-fk'));
          }
          return;
        }
        var r = rowOf(t);
        if (!r) return;
        var i = rows.indexOf(r);
        if (e.key === 'ArrowDown') { stop(); if (i < rows.length - 1) focus(rows[i + 1]); }
        else if (e.key === 'ArrowUp') { stop(); focus(i > 0 ? rows[i - 1] : q1(h, '[data-fdq]')); }
        else if (e.key === 'Enter') { stop(); choose(r.getAttribute('data-fk')); }
        else if (e.key === ' ') { stop(); expand(r.getAttribute('data-fk')); }
      }, true);
      /* Ctrl+F(판단 43) — 가로채지 않는다. 대화 면에서 누르면 탭마다 한 번 4초(`esqFeel.K.note`) 알림 */
      document.addEventListener('keydown', function(e){
        if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || String(e.key || '').toLowerCase() !== 'f') return;
        try { if (window.sessionStorage.getItem(NOTE_KEY)) return; window.sessionStorage.setItem(NOTE_KEY, '1'); } catch (x) { return; }
        var sw = window.esqSwipe;
        if (sw && sw.toast) sw.toast(T.ctrlF, null, 0, null, feel('note', 4000));
      });
    }

    if (nav) {
      nav.addEventListener('click', function(e){
        var b = e.target && e.target.closest ? e.target.closest('[data-fn]') : null;
        if (!b || b.getAttribute('aria-disabled') === 'true') return;
        var m = b.getAttribute('data-fn');
        if (m === 'up' || m === 'down') walk(m);
        else if (m === 'close') off('x');
        else if (m === 'home') off('home');
        else if (m === 'list') openPanel(b);
      });
      /* 글쇠는 오가기 줄 안에서만 — Esc = ×, ↑ ↓ 단추에서 Enter 더 앞·Shift+Enter 더 뒤(내 글 오가기와 같다, 판단 29·37) */
      nav.addEventListener('keydown', function(e){
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); off('x'); return; }
        var b = e.target && e.target.closest ? e.target.closest('[data-fn]') : null, m = b ? b.getAttribute('data-fn') : '';
        if (e.key === 'Enter' && (m === 'up' || m === 'down')) { e.preventDefault(); walk(e.shiftKey ? 'down' : 'up'); }
      });
    }
    function sync(){
      if (S.loading) K.advance(false);
      else if (S.on) mark();
      place();
    }
    root.addEventListener('tk:frag', function(){ S.frags++; sync(); });
    root.addEventListener('tk:state', function(){ if (S.loading) K.advance(false); });
    if (typeof window.ResizeObserver === 'function') {
      try { var ro = new window.ResizeObserver(function(){ place(); }); ro.observe(root); if (api.body) ro.observe(api.body); } catch (x) { /* 재지 못한다 — 열 때 한 번 */ }
    }
  }

  if (typeof document === 'undefined') return;
  bind(document.getElementById('sessionchat'));
})();
