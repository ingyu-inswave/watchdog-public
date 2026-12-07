/* 이슈 화면 거르기 엔진(이슈 #2344 판단 4·5·31·33·41, r1 점검 문항 15·17 → 이슈 #20007 판 3) — 차례별·만든 순·상태별이 같이 쓴다.
   칸(`[data-wd-filter]`, `ui.filter_box`)은 `flow_view.toolbar` 가 그리고, 칸 일(수·지우기·Esc·주소 `q`·`data-keepq`·0건 줄·Enter
   의 검색 창 넘김)은 공용 모듈 `window.wdFilter`(web/filterbox.js — 이 스크립트 **앞**에 실린다)가 한다. 여기는 「무엇을 거르나」만
   넘긴다(`wdFilter.mount(input, eng)`). 규칙은 번호 앞자리·제목 낱말 모두(대소문자 무시, `wdFilter.match`)이고 본문은 안 본다.
   - apply(곧바로): 화면의 행을 거른다(`localFilter`) — 서버 조각은 2~4초 걸려 그것만 기다리면 「치는 대로」가 아니다.
     행의 `data-ids`(번호, 차례별은 사슬 구성원까지)·`data-title` 을 보고, 안 맞는 행·빈 묶음을 숨기고 묶음 개수를 고치고 정지
     행·길잡이 줄(`data-guides`)을 켜고 끈다. 그렇게 거른 목록은 뿌리에 `data-lq` 를 단다. 차례별 길잡이의 「끝난 이슈까지 만든
     순에서 보기 — n건」(판단 7·41)은 n 을 서버만 센다 — 글이 바뀌면 n 자리(`data-mn`, 그 수의 글 `data-mq`)를 숨겼다가 서버
     맞춤이 새 n 으로 채운다. 차례별 대기는 앞 `issues.WAIT_FOLD_AFTER` 건 뒤를 숨긴 채(`data-wover`) 싣고 「대기 n건 모두」 줄
     (`data-wmore`, 판단 40)로 넘긴다 — 거를 때만 그 뒤 행에서 맞는 것을 켜고 줄은 숨긴다. 만든 순은 행이 빈 만든 날 머리
     (`data-mv-day`)와 표(`data-mv-tbl`)도 숨긴다. 0건이면 길잡이의 「본문까지 찾기」 줄은 숨는다(0건 줄 단추가 같은 일).
   - 수(판단 45): 차례별은 화면에 서는 행 수. 만든 순·상태별(더 받는 목록)은 서버 몸통 뿌리의 `data-wd-total`(그 `q` 로 센 전체
     수)을 그 뿌리의 `data-q` 가 지금 글과 같을 때만 쓰고, 아니면 화면 수 + 「+」(조회 상한에 닿은 몸통은 수 표지가 없다).
     0건 줄(`ui.filter_zero`)은 몸통 안에 있어 몸통과 함께 갈린다. 상태별에서 칩이 걸렸거나 완료만 걸렸거나 요건 거르기인
     0건은 뿌리에 `data-wd-nozero` 가 서고 서버 빈 카드가 말한다.
   - server(150ms 쉰 뒤, 모듈이 주소를 고친 다음): 차례별은 flow.js 의 조각 갱신(`window._wfRefresh`, 30초 갱신과 같은 길
     `/issues/flow?q=`)을, 만든 순은 madelist.js 의 몸통 맞춤(`window._mvRefresh` — `/issues/made/rows?<지금 쿼리>`, 뿌리
     `[data-pane=made]`)을, 상태별은 목록 몸통 조각(`…&frag=rows`, 뿌리 `[data-pane=ilist]`)을 받아 갈아 낀다(화면에 없던 행도
     온다). 서버가 거른 목록은 뿌리에 `data-q` 가 선다. 칸은 갈지 않으니 포커스가 남는다. 몸통 밖 빠른 등록 폼의 돌아올 자리
     (`input[name=back]`)도 지금 글로 고친다.
   - 차례별에서 화면 거르기가 고른 행을 숨기면 flow.js 의 `window._wfFollow` 가 고름·상세 칸을 걸린 첫 행으로 옮긴다
     (0건이면 상세 칸에 안내 한 줄, 이슈 #2368) — 서버 조각을 기다리는 동안 상세 칸이 목록에 없는 이슈에 남지 않는다.
   - 번호 주소 꼴(`#12`·`1.2`·`r 3` …, 칸의 `data-jump`)은 거르지도, 주소에 싣지도(`eng.url` → false), 몸통을 받지도 않는다 —
     `/issues?q=%2312` 는 서버가 그 대상으로 302 하므로 실으면 새로 고침·뒤로 가기가 상세에 떨어진다. Enter 만 그 글을 서버의
     번호 바로 가기에 맡긴다.
   - top(Enter): 그 밖의 글은 화면에서 그 글로 거른 행(`data-lq`/`data-q` 가 그 글)의 맨 위 보이는 행이 여는 곳(좁은 화면의 세션 있는 행은 대화, 그 밖은 상세 — `tapHref`)으로 곧바로 간다. 화면에
     맞는 행이 없으면 서버 결과를 받아(화면 밖 행이 있을 수 있다 — 모듈의 `flush()`) 고르고, 그래도 없으면 null(모듈이 관제소
     검색 창을 그 글로 연다). 서버 결과가 그 글로 걸러진 목록이 아니면(건너뜀·실패) 옛 목록에서 고르지 않고 그 글을 실은 쪽으로 간다.
   - 길잡이 「본문까지 찾기」 줄(`[data-guides] a[data-sw-q]`)은 그 자리에서 검색 창(`window._sw`)을 연다. 창이 없으면 링크대로 간다.
     0건 줄의 단추는 모듈 몫이다.
   - 상태별에서 받은 몸통이 끌기 목록(뿌리 `data-drag` — 거르기가 풀린 기본 목록)이면 갈아 끼우지 않고 쪽을 새로 연다 —
     끌기 스크립트(reorder.js)는 처음 연 목록에만 붙는다. 새 쪽에서 칸에 포커스를 되돌린다.
   자리는 data 속성(data-wd-filter, data-pane, data-guides, data-sw-q, data-wd-fzero)으로 찾는다 — 클래스 이름에 기대지 않는다.
   주소는 모두 지금 쪽 주소(`location.pathname`)에서 만든다 — 경로 접두가 있는 배포 사본에서도 그대로 맞다. */
(function(){
  if (window._wfind) return;
  window._wfind = 1;
  var F = window.wdFilter;
  var inp = document.querySelector('[data-wd-filter]');
  if (!inp || !F) return;
  var view = inp.getAttribute('data-view');
  var JUMP = null;
  try { JUMP = new RegExp(inp.getAttribute('data-jump') || '(?!)', 'i'); } catch (_) { JUMP = /(?!)/; }
  var seq = 0, FOCUS_KEY = 'wd.wfind', api = null, ready = false;

  function val(){ return inp.value.trim(); }
  function here(q){ return F.withQ(location.pathname + location.search, q); }
  function root(){ return document.querySelector('[data-pane=list],[data-pane=ilist],[data-pane=made]'); }
  function each(list, f){ Array.prototype.forEach.call(list || [], f); }
  function guideLink(r){ var g = r && r.querySelector('[data-guides]'); return g ? g.querySelector('a[data-sw-q]') : null; }
  /* 화면 거르기(머리말) — 서버 조각이 오면 그것이 정본으로 갈린다. 걸린 행 수를 돌려준다 */
  function localFilter(q){
    var r = root();
    if (!r) return 0;
    var hit = 0;
    each(r.querySelectorAll('[data-title]'), function(x){
      var ok = !q || F.match(q, (x.getAttribute('data-ids') || '').split(' ').filter(Boolean), x.getAttribute('data-title'));
      /* 대기 「모두」 줄 뒤 행(`data-wover`)은 거를 때 맞는 것만 선다 — 안 거르면 숨은 채다 */
      x.hidden = !ok || (!q && x.getAttribute('data-wover') !== null);
      if (!ok) return;
      hit++;
      /* 차례별 접이(내 차례 「오래 끊긴 회차」) 안의 맞는 행은 접이를 편다 */
      var d = q && view === 'turn' && x.closest ? x.closest('details') : null;
      if (d && r.contains(d)) d.open = true;
    });
    each(r.querySelectorAll('[data-key^="halt-"]'), function(x){ x.hidden = !!q; });    /* 정지 행은 이슈가 아니다 */
    /* 차례별 접이 — 안에 보이는 행이 없으면 손잡이째 숨긴다 */
    if (view === 'turn') each(r.querySelectorAll('details'), function(d){
      var rs = d.querySelectorAll('[data-title]'), on = false;
      each(rs, function(x){ if (!x.hidden) on = true; });
      if (rs.length) d.hidden = !!q && !on;
    });
    /* 묶음(차례별 뿌리 바로 아래 section) — 보이는 행이 없으면 숨기고, 개수 알약은 보이는 행 수(비우면 처음 값) */
    each(r.children, function(sec){
      if (sec.tagName !== 'SECTION') return;
      var n = 0;
      each(sec.querySelectorAll('[data-title], [data-key^="halt-"]'), function(x){ if (!x.hidden) n++; });
      sec.hidden = !!q && !n;
      var pill = sec.querySelector('h2 .pill');
      if (!pill) return;
      if (!pill.hasAttribute('data-n0')) pill.setAttribute('data-n0', pill.textContent);
      pill.textContent = q ? String(n) : pill.getAttribute('data-n0');
    });
    /* 만든 순 — 보이는 행이 없는 만든 날 머리는 숨기고(머리 다음 행들이 그날 행이다), 다 숨으면 표(열 머리째)를 숨긴다 */
    if (view === 'made') {
      var day = null, seen = false;
      each(r.querySelectorAll('[data-mv-rows] > *'), function(x){
        if (x.hasAttribute('data-mv-day')) { if (day) day.hidden = !!q && !seen; day = x; seen = false; }
        else if (!x.hidden) seen = true;
      });
      if (day) day.hidden = !!q && !seen;
      var tbl = r.querySelector('[data-mv-tbl]');
      if (tbl) tbl.hidden = !!q && !hit;
    }
    var g = r.querySelector('[data-guides]'), a = guideLink(r);
    /* 차례별 「끝난 이슈까지 만든 순에서 보기」 줄의 수(`data-mn`)는 그 글(`data-mq`)의 수일 때만 — 글이 바뀌면 서버 맞춤이 새
       수를 채울 때까지 숨긴다(링크 주소는 `data-keepq` 라 모듈이 고친다). 대기 「모두」 줄은 거르는 동안 숨는다 */
    var mn = r.querySelector('[data-mn]');
    if (mn) mn.hidden = mn.getAttribute('data-mq') !== q;
    each(r.querySelectorAll('[data-wmore]'), function(x){ x.hidden = !!q; });
    if (a) {
      a.hidden = !!q && !hit;                              /* 0건이면 0건 줄 단추가 같은 일이다 */
      if (q) {
        a.setAttribute('data-sw-q', q);
        a.setAttribute('href', (a.getAttribute('data-search') || '') + F.enc(q));
        var sp = a.querySelector('[data-gt]');             /* 글 자리 — 맨 span 은 앞의 아이콘(글꼴 리거처)이다 */
        if (sp) sp.textContent = '본문까지 찾기 — 검색 창에서 「' + q + '」';
      }
    }
    /* 길잡이 상자 — 거를 때만, 보이는 줄이 하나라도 있을 때만(빈 상자를 세우지 않는다) */
    if (g) {
      var any = false;
      each(g.children, function(c){ if (!c.hidden) any = true; });
      g.hidden = !q || !any;
    }
    if (q) r.setAttribute('data-lq', q); else r.removeAttribute('data-lq');
    return hit;
  }
  /* 칸 안 수(판단 45) — 차례별은 화면 수, 더 받는 목록은 그 글로 센 서버 수(아니면 화면 수 + 「+」) */
  function count(q, hit){
    if (view === 'turn') return {n: hit};
    var r = root(), t = r ? r.getAttribute('data-wd-total') : null;
    if (t !== null && (r.getAttribute('data-q') || '') === q) return {n: parseInt(t, 10) || 0};
    return {n: hit, more: true};
  }
  /* 지금 목록이 그 글로 걸러졌나 — 서버(`data-q`)든 화면(`data-lq`)이든 */
  function filteredFor(r, q){ return !!r && ((r.getAttribute('data-q') || '') === q || (r.getAttribute('data-lq') || '') === q); }
  /* 상태별 — 목록 몸통 조각을 받아 갈아 낀다. 늦게 온 옛 응답은 버린다 */
  function swapList(q){
    var n = ++seq, url = here(q);
    url += (url.indexOf('?') < 0 ? '?' : '&') + 'frag=rows';
    return fetch(url, {credentials: 'same-origin'}).then(function(res){
      if (!res.ok) throw new Error(res.status);
      return res.text();
    }).then(function(h){
      if (n !== seq) return;
      var t = document.createElement('template');
      t.innerHTML = h;
      var node = t.content.firstElementChild, old = document.querySelector('[data-pane=ilist]');
      if (!node || !old || !node.matches('[data-pane=ilist]')) return;
      if (node.hasAttribute('data-drag')) { reopen(q); return; }
      old.replaceWith(node);
    }).catch(function(){});
  }
  function reopen(q){
    try { sessionStorage.setItem(FOCUS_KEY, '1'); } catch (_) {}
    location.replace(here(q) + location.hash);
  }
  function server(q){
    if (JUMP.test(q)) return null;                       /* 번호 주소 꼴 — Enter 만 서버에 맡긴다(머리말) */
    /* 몸통 밖 빠른 등록 폼의 돌아올 자리도 지금 글로(목록 안 폼은 몸통 조각이 함께 갈린다) */
    each(document.querySelectorAll('form input[name=back]'), function(b){
      if (!b.closest('[data-pane]') && /^\/issues\?/.test(b.value || '')) b.value = F.withQ(b.value, q);
    });
    if (view === 'list') return swapList(q);
    if (view === 'made') return window._mvRefresh ? window._mvRefresh() : Promise.resolve();
    return window._wfRefresh ? window._wfRefresh() : Promise.resolve();
  }
  /* 맨 위 행의 이슈 상세 — 번호를 그대로 친 이슈가 목록에 있으면 그 행(판단 39), 아니면 보이는 행이 먼저, 없으면 접힌
     자리(접힌 「오래 끊긴 회차」 등)의 첫 행. 행은 차례별 `[data-nav-item]`·상태별 `.row` 이고 열쇠(`data-key`)가 있는 것만 — 상태별의
     번호 후보 카드(`#jump`)는 행이 아니다. 누르면 대화인 행(`data-tap="talk"`, 이슈 #20027)은 본문 링크가 `/talk` 라 글로 찾으면 숨은
     행 동작(`#launch`·다른 이슈의 `#idec`)이 잡힌다 — 행이 든 주소를 쓴다: 넓은 화면은 상세, 좁은 화면은 행 누름과 같은 대화 */
  function tapHref(r){ return r.getAttribute(window.matchMedia('(min-width:1180px)').matches ? 'data-go-info' : 'data-go-talk'); }
  function topIssue(q){
    var r = root(), rows = r ? r.querySelectorAll('[data-nav-item][data-key], .row[data-key]') : [], hid = null;
    var m = /^#?(\d+)$/.exec(q), exact = m && r ? r.querySelector('[data-key="issue-' + m[1] + '"]') : null;
    if (exact && !exact.hidden) rows = [exact];
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].hidden) continue;                        /* 화면 거르기가 숨긴(안 맞는) 행 */
      /* 만든 순 행은 행 자체가 상세 링크다(`a.mv-row`) */
      var links = rows[i].matches('a[href]') ? [rows[i]] : rows[i].querySelectorAll('a[href]'), to = '';
      for (var j = 0; j < links.length && !to; j++) {
        if (links[j].getAttribute('data-tap') === 'talk') to = tapHref(rows[i]);
        else if (/\/issues\/\d+(?:[?#]|$)/.test(links[j].getAttribute('href'))) to = links[j].getAttribute('href');
      }
      if (!to) continue;
      if (rows[i].offsetParent !== null) return to;
      if (!hid) hid = to;
    }
    return hid;
  }
  /* 서버 결과에서 고른다 — 그 글로 걸러진 목록이 아니면 그 글을 실은 쪽으로, 맞는 행이 없으면 null(검색 창) */
  function pick(q){
    var r = root();
    if (!r || (r.getAttribute('data-q') || '') !== q) return here(q);
    return topIssue(q);
  }
  function top(q){
    if (JUMP.test(q)) return here(q);                    /* 서버가 번호 주소로 302 한다(jump) */
    /* 화면에서 그 글로 거른 맨 위 행이 있으면 곧바로 간다(서버 결과를 기다리지 않는다) */
    if (!filteredFor(root(), q)) localFilter(q);
    var href = filteredFor(root(), q) ? topIssue(q) : null;
    if (href) return href;
    /* 화면에 맞는 행이 없다 — 서버만 아는 행이 있을 수 있어 받은 뒤 고른다. 이미 서버가 그 글로 거른 목록이면 그대로 고른다.
       아니면 모듈의 쉬는 시간을 건너뛰어(`flush` — 남은 타이머를 지워 같은 글을 두 번 받지 않는다) 받은 뒤 고른다 */
    if ((root() && root().getAttribute('data-q') || '') === q) return pick(q);
    return Promise.resolve(api.flush()).then(function(){ return pick(q); });
  }

  api = F.mount(inp, {
    apply: function(q){
      if (JUMP.test(q)) return {n: null};                /* 번호 주소 꼴은 목록을 그대로 둔다 */
      var hit = localFilter(q);
      /* 고른 행을 숨겼으면 상세 칸이 따라온다(flow.js, 이슈 #2368) — 주소 q 로 그린 쪽을 처음 붙일 때는 안 부른다 */
      if (ready && window._wfFollow) window._wfFollow();
      return count(q, hit);
    },
    server: server,
    top: top,
    url: function(q){ return !JUMP.test(q); },
    /* 칠할 이름 — 보이는(걸린) 행 안 `data-wd-name`(차례별 제목 칸·만든 순 첫 줄·상태별 이름 링크와 └ 줄). 걸린 낱말을
       모듈이 `wd-filter`(--mark-bg)로 칠한다. 서버 조각이 갈려도 모듈이 apply 뒤 다시 부른다 */
    names: function(){
      var r = root(), out = [];
      if (r) each(r.querySelectorAll('[data-title]'), function(x){
        if (!x.hidden) each(x.querySelectorAll('[data-wd-name]'), function(e){ out.push(e); });
      });
      return out;
    },
    /* 0건 줄은 몸통 안에 있다(몸통과 함께 갈린다). 상태별에서 칩·완료만·요건 거르기가 걸린 0건(뿌리 `data-wd-nozero`)은
       서버 빈 카드 몫이라 켜지 않는다 */
    zero: function(){ var r = root(); return !r || r.hasAttribute('data-wd-nozero') ? null : r.querySelector('[data-wd-fzero]'); }
  });
  ready = true;
  /* 덧붙인 행에도 지금 글로 화면 거르기를 건다(madelist.js 「다음 100건」) */
  window._wfindApply = function(){ if (val() && !JUMP.test(val())) localFilter(val()); };

  /* 길잡이 「본문까지 찾기」 줄 — 그 자리에서 검색 창(0건 줄 단추는 모듈이 한다) */
  document.addEventListener('click', function(e){
    var a = e.target && e.target.closest ? e.target.closest('[data-guides] a[data-sw-q]') : null;
    if (!a || e.defaultPrevented || !window._sw || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    window._sw.open(null, {q: a.getAttribute('data-sw-q')});
  });
  try {
    if (sessionStorage.getItem(FOCUS_KEY)) {
      sessionStorage.removeItem(FOCUS_KEY);
      inp.focus();
      var n = inp.value.length;
      inp.setSelectionRange(n, n);
    }
  } catch (_) {}
})();
