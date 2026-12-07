/* 작업 흐름(이슈 #1082, spec 1055 §3.3 A·§5.4 태스크 7·8) — 상세 패널 바꿔 끼우기와 30초 조각 갱신.
   목록·패널은 서버가 그린다(`/issues/flow`·`/issues/<id>/panel`) — 여기서는 갈아 끼우기만 한다. 머지 큐 띠는 이 화면에서
   뺐다(이슈 #2344 판단 3).
   - 1180px 이상: 고른 행(누름, 포커스, 또는 150ms 머문 올려 놓기)의 패널을 `[data-pane=detail]` 에 끼우고 행에 `.sel` 을
     단다. 행을 누르면 상세가 아니라 패널이고, 두 번 누름·Enter 가 상세다(이슈 #2344 판 4).
     「답하기」(`…#idec`)는 상세로 가지 않고 패널의 결정 판(공유 결정 판 — web/decpanel.js 가 보낸다, 이슈 #2344 판 4)에
     포커스를 준다. 판에서 낸 답이 받아지면 decpanel.js 가 `window._wfAnswered` 로 패널과 목록을 다시 받게 한다.
   - 더 좁으면 패널은 숨은 채고 행 누름·Enter 가 링크대로 대화로 간다(세션이 없던 이슈는 상세, 이슈 #20027). 폰은 행을 길게 누르면 동작 시트다(`sheet`, 이슈 #2344 판 4).
   - 30초마다(탭이 보일 때만) 목록을 다시 받는다. 글을 쓰는 중이거나 접이·행 메뉴가 열려 있거나 결정 답이 유예 중이면 건너뛴다. 거르기 칸
     (`[data-wd-filter]`, issuefind.js)은 글 쓰는 칸으로 치지 않고, 받는 조각이 그 칸의 글(`?q=`)을 싣는다 — 거르기 칸도
     같은 함수(`window._wfRefresh`)로 목록을 받는다(이슈 #2344).
     패널 작성칸에 안 낸 글이 남아 있으면 패널만 그대로 둔다. 패널에는 세션 대화가 없다(대화 면, 이슈 #2245).
   - 거르기가 고른 행을 빼면 고름·상세 칸이 걸린 첫 행으로 옮겨 가고, 0건이면 상세 칸에 안내 한 줄만 선다(`follow`, 이슈 #2368).
   - 패널 뿌리는 `data-panel`(이슈 번호, 또는 이슈 없는 행의 열쇠)을 단다 — keys.js 의 → 가 그것으로 고른 행의 패널인지 본다.
     포커스와 `.sel`, 패널은 `_focusKeep`(scroll_keep.js)과 열쇠(data-key)로 지킨다. meta refresh 는 쓰지 않는다.
   클래스 이름에 기대지 않는다 — 자리는 data 속성(data-pane, data-key, data-slot)으로 찾는다. 시트 재료만 행 → 판 공용 부품의
   숨은 덩이 이름(`.rp-info`·`.rp-acts`, rowpanel.py)을 읽는다. */
(function(){
  if (window._wf) return;
  window._wf = 1;
  var WIDE = window.matchMedia('(min-width:1180px)');
  var EDIT = 'input,textarea,select,[contenteditable]';
  function list(){ return document.querySelector('[data-pane=list]'); }
  function pane(){ return document.querySelector('[data-pane=detail]'); }
  if (!list() || !pane()) return;

  /* 행을 누르면 대화로 바뀌었다는 한 번 알림(이슈 #20027, 서버 `flow_view.talk_hint`) — 폰 판정에서만 보이고, 「알았다」가 열쇠
     하나(`flow_view.HINT_KEY`)에 '1' 을 적어 다시 뜨지 않는다. 저장소가 막히면(사생활 창 등) 알림은 보이고 닫으면 이 쪽에서만 숨는다 */
  (function(){
    var h = document.querySelector('[data-talk-hint]'), KEY = 'wd:tap-talk-hint';
    if (!h || !window.matchMedia('(max-width:1179px) and (pointer:coarse)').matches) return;
    var seen = null;
    try { seen = window.localStorage.getItem(KEY); } catch (e) { seen = null; }
    if (seen === '1') return;
    h.hidden = false;
    var x = h.querySelector('[data-hint-x]');
    if (x) x.addEventListener('click', function(){
      h.hidden = true;
      try { window.localStorage.setItem(KEY, '1'); } catch (e) { /* 막힌 저장소 — 이 쪽에서만 숨는다 */ }
    });
  })();

  /* 목록 행 — 접이 손잡이(fold-…)는 행이 아니다 */
  function rowOf(el){
    var r = el && el.closest ? el.closest('[data-nav-item][data-key]') : null, l = list();
    return r && l && l.contains(r) && /^(issue|bg)-/.test(r.getAttribute('data-key')) ? r : null;
  }
  function selRow(){ var l = list(); return l ? l.querySelector('.sel[data-key]') : null; }
  function firstRow(){
    var l = list(), rs = l ? l.querySelectorAll('[data-nav-item][data-key]') : [];
    for (var i = 0; i < rs.length; i++) if (rowOf(rs[i]) && rs[i].offsetParent !== null) return rs[i];
    return null;
  }
  function setSel(r){
    var l = list();
    if (l) l.querySelectorAll('.sel').forEach(function(x){ if (x !== r) x.classList.remove('sel'); });
    if (r) r.classList.add('sel');
  }
  function show(on){
    var p = pane();
    p.hidden = !on;
    if (on) p.parentElement.setAttribute('data-two', '');
    else p.parentElement.removeAttribute('data-two');
  }
  function esc(t){ return String(t).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }

  var loaded = '', seq = 0;
  /* 패널을 행 r 의 것으로. 이미 그 행이면 다시 받지 않는다(force 면 받는다). then 은 패널이 선 뒤에 부른다. */
  function load(r, then, force){
    if (!WIDE.matches || !r) return;
    var key = r.getAttribute('data-key'), p = pane(), n = ++seq;
    setSel(r);
    if (key === loaded && !force) { show(true); if (then) then(); return; }
    if (key.indexOf('issue-') !== 0) {
      p.innerHTML = '<div class="card" data-panel="' + esc(key) + '"><p class="meta">이슈 없는 세션이라 상세가 없다 — <a href="/sessions?s='
        + encodeURIComponent(key.slice(3)) + '">세션 목록에서 보기</a></p></div>';
      loaded = key; show(true); return;
    }
    var id = key.slice(6), ok = false, kept = false;
    /* 30초 갱신(force, 같은 행)은 사람이 패널에 들어와 있거나 쓰기 시작했거나 이미지·보기를 골랐으면 갈지 않는다 — 받기 전과
       응답 사이에 패널 조회가 수 초 걸릴 수 있어 응답 때 다시 본다(이슈 #1181 리뷰). 그런 패널은 실패해도 경고 상자로 갈지 않는다 */
    function held(){ return force && key === loaded && (p.contains(document.activeElement) || dirty()); }
    fetch('/issues/' + encodeURIComponent(id) + '/panel', {credentials: 'same-origin'})
      .then(function(res){ ok = res.ok; return res.text(); })   /* 404 도 경고 상자 조각을 싣고 온다 */
      .then(function(t){
        if (n !== seq) return;                            /* 그 사이 다른 행을 골랐다 */
        /* 갈지 않는 패널 — 받은 것이 성한 패널 조각일 때만 결정 판이 그새 답해졌는지 본다(오류 쪽·경고 상자는 「없음」이 아니다) */
        if (held()) { kept = true; if (ok && okPanel(t)) gone(t); return; }
        /* 같은 행을 다시 받을 때(30초 갱신)는 사람이 고른 작성칸 탭을 되살린다 — 안 하면 「기록」으로 옮긴 탭이
           산 세션 기본(「세션에 보내기」)으로 튄다(이슈 #1181). 작성칸 탭은 자리(ptab<id>-N)가 아니라 종류(pane 의
           cp-send·cp-log)로 되살린다 — 갱신 사이에 세션이 죽으면 탭 순서가 바뀌어 자리로는 다른 탭이 골라진다.
           작성칸 밖 라디오는 종전대로 id 로. */
        var kinds = [], ids = [];
        if (key === loaded) Array.prototype.forEach.call(p.querySelectorAll('input[type=radio][id]:checked'), function(x){
          var pn = /(^| )ctab( |$)/.test(x.className) ? p.querySelector('.cpane[data-tab="' + x.id + '"]') : null;
          var m = pn && /(?:^| )(cp-[a-z]+)(?: |$)/.exec(pn.className);
          if (m) kinds.push(m[1]); else ids.push(x.id);
        });
        p.innerHTML = t; loaded = key; show(true);
        ids.forEach(function(id){ var x = document.getElementById(id); if (x && p.contains(x)) x.checked = true; });
        kinds.forEach(function(k){
          var pn = p.querySelector('.cpane.' + k), x = pn && document.getElementById(pn.getAttribute('data-tab'));
          if (x && p.contains(x)) x.checked = true;
        });
        if (then) then();
      })
      .catch(function(){
        if (n !== seq || kept || held()) return;          /* 지키는 패널(안 낸 글·고른 보기)은 그대로 둔다 */
        p.innerHTML = '<div class="alert" data-panel="' + esc(id) + '"><b>상세를 불러오지 못했다</b> <a href="/issues/' + esc(id) + '">전체 화면</a></div>';
        loaded = ''; show(true);
      });
  }
  function focusIn(el){
    if (!el) return false;
    /* 폼 칸·단추·링크는 제 자리에서 포커스를 받는다 — tabindex=-1 을 달면 Tab 순서에서 빠진다 */
    if (!el.hasAttribute('tabindex') && !el.matches('a[href],button,input,select,textarea')) el.setAttribute('tabindex', '-1');
    el.focus({preventScroll: true});
    el.scrollIntoView({block: 'nearest'});
    return true;
  }
  /* 패널의 결정 판(공유 결정 판, 이슈 #2344 판 4) — 고른 보기, 없으면 첫 보기 줄(자유 글 결정은 글 칸), 보기가 없으면 주
     단추. 판이 없으면(그새 답했다) 패널 첫 항목 */
  function focusDecision(){
    var p = pane(), d = p.querySelector('[data-dp-root]') || p, f = d.querySelector('form[data-dkey]');
    focusIn((f && (f.querySelector('input[type=radio]:checked, input[type=checkbox]:checked')
                   || f.querySelector('input[type=radio], input[type=checkbox], textarea')))
            || d.querySelector('[data-dp-go]') || p.querySelector('[data-nav-item]'));
  }
  /* 목록 행의 → (keys.js `across`) — 패널에 결정 판이 있으면 판 뿌리(`[data-dp-root]`)에 포커스를 주고 true. 없으면 false(키 층이
     패널 첫 항목으로). 보기(라디오)가 아니라 뿌리다 — 라디오 위 ← → 는 브라우저가 고른 보기를 바꾼다. 보기는 Tab 으로 들어간다 */
  window._wfFocusDecision = function(){
    var d = WIDE.matches && !pane().hidden ? pane().querySelector('[data-dp-root]') : null;
    return focusIn(d);
  };
  /* 판 뿌리에서 ← 는 목록의 고른 행으로 — 키 층은 판 뿌리를 항목으로 세지 않아 ← 를 흘린다 */
  document.addEventListener('keydown', function(e){
    if (e.key !== 'ArrowLeft' || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    var a = document.activeElement, r = selRow(), K = window._kb0;
    if (!a || !a.matches || !a.matches('[data-dp-root]') || !pane().contains(a) || !r || !K) return;
    var rs = K.rows();
    for (var i = 0; i < rs.length; i++) if (rs[i].row === r) { e.preventDefault(); K.focusRow(rs, i); return; }
  });

  var ft = null, ht = null;
  document.addEventListener('focusin', function(e){
    var r = rowOf(e.target);
    if (!r || !WIDE.matches) return;
    clearTimeout(ht); clearTimeout(ft);
    ft = setTimeout(function(){ if (r.isConnected) load(r); }, 80);
  });
  /* 올려 놓기 — 150ms 머물러야 바꾼다(패널로 가는 길에 스치는 행이 패널을 갈아 치우지 않게). 패널 안에 포커스가 있으면
     (결정에 답하는 중) 마우스가 목록을 지나가도 안 바꾼다. */
  document.addEventListener('mouseover', function(e){
    if (!WIDE.matches) return;
    var r = rowOf(e.target);
    clearTimeout(ht);
    if (!r || r.classList.contains('sel')) return;
    ht = setTimeout(function(){
      if (!r.isConnected || pane().contains(document.activeElement)) return;
      load(r);
    }, 150);
  });

  /* 행 누름(#2280 판단 42, 이슈 #2344 판 4) — 넓은 화면에서 행 본문 링크(`[data-nav-main]`)를 마우스로 누르면 상세로 가지
     않고 그 행의 패널을 열고 행을 고른다(.sel). 두 번 누르면 상세 — 같은 링크를 합성 누름으로 누른다(Enter 와 같은 길이라
     결정 판의 10초 유예도 swipe.js 가 떠나기 전에 보낸다). 합성·키보드 누름(detail 0 — keys.js·kbdbase.js 의 Enter)과
     수정 키·가운데 단추는 링크대로 간다. 머지 정지 행(halt-)은 행이 아니라(rowOf) 링크대로 머지 큐로 간다 */
  /* 누르면 대화인 행(`data-tap="talk"`, 이슈 #20027)의 링크는 대화 주소로 온다 — 폰에서 이 스크립트가 돌기 전에 눌러도 대화다.
     넓은 화면의 두 번 누름·Enter·새 탭은 이슈 상세라, 누르기 직전에 폭에 맞는 주소로 돌린다(창 폭이 바뀌어도 그때 폭대로) */
  ['mouseover', 'mousedown', 'click', 'contextmenu'].forEach(function(t){
    document.addEventListener(t, function(e){
      var a = e.target && e.target.closest ? e.target.closest('a[data-tap="talk"]') : null, r = rowOf(a);
      var to = r ? r.getAttribute(WIDE.matches ? 'data-go-info' : 'data-go-talk') : '';
      if (to && a.getAttribute('href') !== to) a.setAttribute('href', to);
    }, true);
  });
  function rowLink(e){
    if (!WIDE.matches || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return null;
    var a = e.target && e.target.closest ? e.target.closest('a[data-nav-main][href]') : null, r = rowOf(a);
    return r && !pane().contains(a) ? {a: a, r: r} : null;
  }
  document.addEventListener('click', function(e){
    var h = e.detail > 0 ? rowLink(e) : null;
    if (!h) return;
    e.preventDefault();
    load(h.r);
  });
  document.addEventListener('dblclick', function(e){
    var h = rowLink(e);
    if (h) h.a.click();
  });

  /* 「답하기」 가로채기 — 넓은 화면에서는 상세로 가지 않고 패널의 결정 판으로. 목록 행의 것(숨은 원본)이든 패널 상태 줄의
     것이든 같다 — 패널 안이면 지금 고른 행의 패널이다 */
  document.addEventListener('click', function(e){
    var a = e.target && e.target.closest ? e.target.closest('a[href$="#idec"]') : null;
    if (!a || !WIDE.matches || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
    var r = pane().contains(a) ? selRow() : rowOf(a);
    if (!r) return;
    e.preventDefault();
    load(r, focusDecision);
  });

  /* 좁은 화면의 행 Enter 는 행 본문 링크대로(세션이 있던 이슈는 대화, 없던 이슈는 상세) — 키 층(keys.js)보다 먼저 받는다(capture) */
  window.addEventListener('keydown', function(e){
    if (e.key !== 'Enter' || WIDE.matches || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.isComposing) return;
    var r = rowOf(document.activeElement);
    if (!r || r !== document.activeElement) return;
    var a = r.querySelector('a[href^="/issues/"]');
    e.preventDefault();
    location.href = a ? a.getAttribute('href') : '/sessions?s=' + encodeURIComponent(r.getAttribute('data-key').slice(3));
  }, true);

  /* 패널 안 폼(결정 답, 로그, 행 동작)을 내면 다음 화면에서 고른 목록 행으로 돌아온다 — scroll_keep 의 기록(capture)을
     고른 행의 열쇠로 덮어쓴다. 확인 창에서 취소한 제출(defaultPrevented)은 그대로 둔다. */
  document.addEventListener('submit', function(e){
    if (e.defaultPrevented || !pane().contains(e.target)) return;
    var r = selRow();
    if (r && window._focusKeep && window._focusKeep.save) window._focusKeep.save(r);
  });

  /* 30초 조각 갱신. 결정 판에서 낸 답이 10초 유예 중이면(esqSwipe.pending) 목록도 갈지 않는다 — 폰 시트로 낸 답은 목록의
     원본 행을 접어 두는데, 그 사이 서버는 결정을 아직 열린 것으로 내므로 갈면 접힌 행이 떨어지고 답할 수 있는 새 행이 되살아난다
     (#2280 판단 83·85). 보낸 뒤에는 decpanel.js 가 `_wfAnswered` 로 목록을 다시 받는다 */
  function busy(){
    var a = document.activeElement, el = a && a.closest ? a.closest(EDIT) : null;
    if (el && !(el.tagName === 'INPUT' && /^(checkbox|radio|hidden)$/i.test(el.type || ''))
        && !(el.matches && el.matches('[data-wd-filter]'))) return true;
    if (window.esqSwipe && window.esqSwipe.pending && window.esqSwipe.pending()) return true;
    /* 고정 구획을 끄는 중(`[data-pinsort].dnd`, web/pinsort.js — 이슈 #20011)이면 목록을 갈지 않는다 — 갈면 끌던 행이 사라진다 */
    return !!document.querySelector('[data-pane=list] details[open], [data-pane=detail] details[open],'
      + ' details.rowmenu[open], dialog[open], [data-pinsort].dnd');
  }
  /* 패널 작성칸에 아직 안 낸 글이 있다 — 포커스가 밖으로 나갔어도 30초 갱신이 패널을 갈아 그 글을 지우면 안 된다.
     뿌리에 `data-unsent="1"` 이 선 것(파일을 JS 가 쥐고 있어 입력값에 안 보이는 칸)과 바꿔 둔 고르기도 안 낸 것으로
     친다(이슈 #1181). 패널에는 세션 대화가 없다 — 대화 면(이슈 #2245)이 맡는다.
     except: 이 뿌리 안의 칸·고른 표지는 빼고 잰다(답한 결정 판 — 그 글과 고른 보기는 답으로 이미 나갔다, `_wfAnswered`) */
  function dirty(except){
    var p = pane(), fs = p.querySelectorAll('textarea, input:not([type=hidden]):not([type=checkbox]):not([type=radio])'
      + ':not([type=submit]):not([type=button]):not([type=file])');
    function mine(el){ return !except || !except.contains(el); }
    function any(sel){ return Array.prototype.some.call(p.querySelectorAll(sel), mine); }
    for (var i = 0; i < fs.length; i++) if (mine(fs[i]) && fs[i].value !== fs[i].defaultValue) return true;
    if (any('[data-unsent="1"]')) return true;
    /* 결정 판(web/decpanel.js)에서 고른 것을 바꿨거나, 판에서 낸 답이 10초 유예 중이다(접힌 판을 갈면 되돌리기가 판을 못
       되살린다) — #2280 판단 83·85 */
    if (any('[data-dirty]')) return true;
    if (window.esqSwipe && window.esqSwipe.pending && window.esqSwipe.pending()) return true;
    var ss = p.querySelectorAll('select');
    for (var j = 0; j < ss.length; j++) {               /* 처음 고른 칸 — selected 가 없으면 첫 칸 */
      if (!mine(ss[j])) continue;
      var d = 0, os = ss[j].options;
      for (var k = 0; k < os.length; k++) if (os[k].defaultSelected) { d = k; break; }
      if (os.length && ss[j].selectedIndex !== d) return true;
    }
    return false;
  }
  /* 갈지 않고 둔 패널의 결정 판 가운데 새로 받은 패널 조각(t)에 없는 것 — 그 사이 다른 곳에서 답했다(#2280 판단 85, 지금 쪽은
     rowpanel.js `gone`). 판 위에 「이미 답했다 — 다른 곳에서」 한 줄을 얹고 그 판의 주 단추를 잠근다(decpanel.js 가 잠금을 지킨다 —
     `handle_answer` 는 열린 결정인지 보지 않아 보내면 답한 결정을 고쳐 답한다). 고른 표지(data-dirty)는 떼어 다음 갱신이 패널을
     갈게 한다 */
  /* 받은 글이 성한 패널 조각인가 — 뿌리가 data-panel 을 달았고, 뿌리 바로 안이 경고 상자(`flow_view._panel_fail` — 조회 실패도 200
     으로 온다)가 아니다. 응답 코드(2xx)는 부르는 쪽이 본다 */
  function okPanel(t){
    var m = /^\s*<div\b[^>]*\sdata-panel="[^"]*"[^>]*>/.exec(String(t));
    return !!m && !/^\s*<div class="alert"/.test(String(t).slice(m[0].length));
  }
  function gone(t){
    Array.prototype.forEach.call(pane().querySelectorAll('form[data-dkey]'), function(f){
      var k = f.getAttribute('data-dkey'), root = f.parentNode;
      if (!k || String(t).indexOf('data-dkey="' + k + '"') >= 0) return;
      if (!root.querySelector('.rp-gone'))
        f.insertAdjacentHTML('beforebegin', '<p class="rp-gone" role="status">이미 답했다 — 다른 곳에서</p>');
      Array.prototype.forEach.call(root.querySelectorAll('[data-dp-go]'), function(b){ b.disabled = true; });
      f.removeAttribute('data-dirty');
    });
  }
  /* 목록 받기 실패(이슈 #2417 판단 31) — 마지막으로 받은 목록은 그대로 두고 목록 칸 앞에 경고 한 장: 받은 시각(gotAt — 쪽 첫
     그림도 한 번), 「다시 받기」, 「까닭」 접이 안 원문. 다시 실패하면 같은 장의 글만 고치고, 받으면 걷는다. 목록 뿌리는 갱신마다
     갈리니 장은 그 밖(목록 칸 앞)에 선다. 글은 모두 textContent 로 넣는다(원문은 서버·연결 오류 글이다) */
  function hm(d){ return ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2); }
  var gotAt = hm(new Date()), stale = null, staleHead = null, staleWhy = null;
  function el(tag, cls, text){
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function setStale(why){
    var l = list();
    if (why && l) {
      if (!stale) {
        stale = el('div', 'alert lst-stale');
        stale.setAttribute('role', 'alert');
        var head = el('p', 'lst-stale-h'), ic = el('span', 'msr', 'report_problem'), btn = el('button', 'btn', '다시 받기');
        ic.setAttribute('aria-hidden', 'true');
        staleHead = el('b');
        btn.setAttribute('type', 'button');
        btn.setAttribute('data-stale-retry', '');
        btn.addEventListener('click', function(){ refreshList(true); });
        head.appendChild(ic); head.appendChild(staleHead); head.appendChild(btn);
        var det = el('details');
        det.appendChild(el('summary', null, '까닭'));
        staleWhy = det.appendChild(el('p', 'meta'));
        stale.appendChild(head); stale.appendChild(det);
        l.parentElement.parentElement.insertBefore(stale, l.parentElement);
      }
      staleHead.textContent = '새 목록을 받지 못했다 — 아래는 ' + gotAt + ' 에 받은 목록이다';
      staleWhy.textContent = why;
    } else if (!why && stale) { stale.remove(); stale = staleHead = staleWhy = null; }
  }
  /* 까닭 글 — 목록이 아닌 조각이면 그 글(서버 경고 상자), 응답 코드가 2xx 밖이면 「응답 N」, 그 밖(연결 끊김)은 「연결 실패」 */
  function nodeWhy(node){
    var t = node ? String(node.textContent || '').replace(/\s+/g, ' ').trim() : '';
    return t ? t.slice(0, 400) : '목록이 아닌 응답';
  }
  function errWhy(e){
    var m = e && e.message ? String(e.message) : '';
    return /^\d{3}$/.test(m) ? '응답 ' + m : '연결 실패' + (m ? ' (' + m + ')' : '');
  }
  function setSub(text){
    var sub = document.querySelector('p.sub');
    if (!sub || !text) return;
    var parts = text.split(' · ');
    sub.textContent = '';
    parts.forEach(function(p, i){
      var s = document.createElement('span');
      s.className = 'subseg';
      s.textContent = p + (i < parts.length - 1 ? ' ·' : '');
      sub.appendChild(s);
      if (i < parts.length - 1) sub.appendChild(document.createTextNode(' '));
    });
  }
  function frag(url){
    return fetch(url, {credentials: 'same-origin'}).then(function(res){
      if (!res.ok) throw new Error(res.status);
      return res.text();
    }).then(function(h){
      var t = document.createElement('template');
      t.innerHTML = h;
      return t.content.firstElementChild;
    });
  }
  /* 거르기 칸의 글 — 조각 주소의 쿼리(`?q=…`). 칸이 없거나 비면 빈 글이라 주소는 종전 그대로다 */
  function fq(){
    var f = document.querySelector('[data-wd-filter]'), v = f ? f.value.trim() : '';
    return v ? '?q=' + encodeURIComponent(v) : '';
  }
  var lseq = 0;
  /* force: 거르기 칸이 부른 받기 — 목록 안 접이·행 메뉴가 열려 있어도 목록을 바꾼다(안 바꾸면 치는 글이 아무 일도 안 하고
     Enter 가 걸러지기 전 목록에서 고른다, 이슈 #2344 리뷰). 패널은 다시 받지 않는다 — 안 낸 글(dirty)을 지킬 일도 없다 */
  function refreshList(force, kept){
    var n = ++lseq;
    return frag('/issues/flow' + fq()).then(function(node){
      if (n !== lseq) return;                              /* 그 사이 더 새 요청이 나갔다(치는 중) */
      if (!force && busy()) return;                        /* 받는 사이 글을 쓰기 시작했다 */
      if (!node || !node.matches('[data-pane=list]')) { setStale(nodeWhy(node)); return; }
      var old = list(), fk = window._focusKeep && window._focusKeep.key(old), sel = selRow();
      var sk = sel && sel.getAttribute('data-key');
      old.replaceWith(node);
      if (sk) {
        var twin = null;
        node.querySelectorAll('[data-key]').forEach(function(x){ if (!twin && x.getAttribute('data-key') === sk) twin = x; });
        if (twin) twin.classList.add('sel');
      }
      if (fk) window._focusKeep.restore(node, fk);
      setSub(node.getAttribute('data-sub'));
      gotAt = hm(new Date());
      setStale('');
      if (force) follow();
      /* 패널도 새로 받는다 — 그 안에 포커스가 있거나 안 낸 글이 있으면 받기만 하고 갈지 않는다(load 의 force 검사). 받은
         조각은 결정 판이 그새 답해졌는지 보는 데 쓴다(`gone`). kept: 부른 쪽이 패널을 이미 다시 받았다 */
      var s2 = selRow();
      if (!force && !kept && s2 && WIDE.matches) load(s2, null, true);
      chase();
    }).catch(function(e){ setStale(errWhy(e)); });
  }
  /* 결정 판(web/decpanel.js)에서 낸 답이 받아졌거나 거절됐다(이슈 #2344 판 4, #2280 판단 83) — root 는 그 판의 뿌리
     (`[data-dp-root]`). 패널이 아직 그 판을 품고 있으면 고른 행의 패널을 다시 받는다 — 그 판 안의 글·고른 보기는 답으로 나갔으니
     빼고 재지만(dirty(root)), 판 밖 작성칸에 쓰던 글이 있거나 판 밖 칸에 포커스가 있으면 패널을 갈지 않고 받기만 해서 답한 판만
     「이미 답했다」로 잠근다(load force → held → gone). 목록 조각도 새로 받는다(행의 차례·꼬리가 바뀐다). 폰 시트에서 낸 답은
     패널이 없어 목록만 */
  window._wfAnswered = function(root){
    var r = selRow(), mine = !!root && pane().contains(root) && !!r && WIDE.matches;
    if (mine) {
      var a = document.activeElement;
      if (dirty(root) || (pane().contains(a) && !root.contains(a))) load(r, null, true);
      else { loaded = ''; load(r); }
    }
    refreshList(false, mine);
  };
  /* 세션 목록을 아직 못 모았다(서버 첫 기동 — 목록 안 `[data-pending]` 알림): 30초를 기다리지 않고 5초 뒤 다시 받는다.
     조립은 서버가 백그라운드로 하고 있다. 여섯 번(30초)까지만 — 그 뒤는 평소 30초 갱신이 맡는다. */
  var chased = 0;
  function chase(){
    var l = list();
    if (!l || !l.querySelector('[data-pending]') || chased >= 6) return;
    chased++;
    setTimeout(function(){ if (!busy()) refreshList(); else chase(); }, 5000);
  }
  /* 거르기가 고른 행을 뺐다(키보드 층 판단 36 앞 절, 이슈 #2368) — 고른 행이 목록에 없거나 거르기가 숨겼으면(`[hidden]`
     안) 걸린 첫 행으로 고름과 상세 칸을 옮기고, 걸린 행이 없으면 상세 칸을 안내 한 줄로 바꾼다. 안내에는 글 칸·결정 답
     단추가 없어 r·숫자 키가 목록에 없는 이슈로 가지 않는다(keys.js 는 보이는 글 칸이 없으면 상태 줄로 알린다). 고름도
     푼다 — 거르기를 풀면 다시 걸린 첫 행이 선다. 패널에 안 낸 글이 있으면 두고(지우지 않는다), 좁은 폭은 상세 칸이 없다.
     부르는 곳은 둘이다 — 거르기 칸의 받기(refreshList force)와 화면 거르기(issuefind.js localFilter, `window._wfFollow`). */
  var NOSEL = '고른 이슈가 없다 — 거른 목록에서 행을 고르면 여기 선다';
  function out(r){ return !r || !!(r.closest && r.closest('[hidden]')); }
  function follow(){
    if (!WIDE.matches || !out(selRow()) || dirty()) return;
    var l = list(), r = firstRow();
    if (!r && l) Array.prototype.some.call(l.querySelectorAll('[data-nav-item][data-key]'), function(x){
      return !out(x) && rowOf(x) ? (r = x) : false;              /* 보이는 행이 없으면 접이 안의 걸린 행 */
    });
    if (r) { load(r); return; }
    ++seq; setSel(null); loaded = '';                             /* 받는 중인 패널은 버린다 */
    pane().innerHTML = '<div data-panel="" data-nosel><p class="meta">' + NOSEL + '</p></div>';
    show(true);
  }
  window._wfFollow = follow;
  /* 예약 창(web/resv.js)에서 예약을 걸거나 바꿨다 — 한 일을 알리고 목록과 고른 패널을 다시 받는다 */
  document.addEventListener('wd:diag', function(e){
    e.preventDefault();
    if (window.wdFresh && window.wdFresh.toast) window.wdFresh.toast('#' + e.detail.iid + ' ' + e.detail.said);
    var r = selRow(), mine = !!r && WIDE.matches, had = pane().contains(document.activeElement);
    if (mine && dirty()) load(r, null, true);
    else if (mine) { loaded = ''; load(r, had ? function(){ focusIn(pane().querySelector('details.rowmenu summary') || pane()); } : null); }
    refreshList(false, mine);
  });
  window._wfRefresh = function(){ return refreshList(true); };
  /* 미는 변경·뒤로가기·탭 복귀(이슈 #20004, 셸의 web/fresh.js) — reload 대신 30초 갱신과 같은 길로 제자리에서 받는다. 고른 행은
     주소에 없어 reload 하면 열린 패널이 첫 행으로 돌아간다. 비강제라 받는 사이 바빠졌으면 갈지 않고, 패널도 다시 받되 안 낸 글은
     지킨다. 셸 번들이 이 파일 뒤에 실리니 이름 공간을 지우지 않고 잇는다 */
  (window.wdFresh = window.wdFresh || {}).refresh = function(){ return refreshList(); };
  setInterval(function(){
    if (document.visibilityState !== 'visible' || busy()) return;
    refreshList();
  }, 30000);

  /* 폭이 넘나들면 패널을 열고 닫는다 */
  WIDE.addEventListener('change', function(){
    if (WIDE.matches) { loaded = ''; load(selRow() || rowOf(document.activeElement) || firstRow()); }
    else { show(false); setSel(null); }
  });
  /* 주소 해시 `#sel=issue-<번호>` 가 가리키는 행(이슈 #1181 리뷰) — 화면 마킹이 패널 안 자리를 찍을 때 싣는다. 새로 연
     화면(세션의 capture shot, 서버 캡처)이 첫 행이 아니라 그 이슈의 패널을 열게 한다. 접이 안에 숨은 행도 받는다.
     쿼리가 아니라 해시다 — `q` 말고 다른 쿼리가 붙은 `/issues` 는 서버가 흐름 화면이 아니라 상태별 목록을 그린다. */
  function wanted(){
    var m = /^#sel=(issue-\d+)$/.exec(location.hash || ''), l = list();
    return m && l ? rowOf(l.querySelector('[data-key="' + m[1] + '"]')) : null;
  }
  /* 폰 길게 누름 → 동작 시트(#2280 판단 41, 이슈 #2344 판 4) — 공통 밀기 엔진의 상세 시트(web/swipe.js `detail`)에 흐름 행
     (`[data-lp]` — 서버 `flow_view._sheet`)을 알린다. 엔진은 폰 판정(`(max-width:1179px) and (pointer:coarse)`)에서만 손짓을
     받는다. 행 본문이 링크라 탭은 링크대로 이슈 상세고(엔진은 링크 위 탭을 건너뛴다), 500ms 길게 누르면 시트다. 시트는 행의 숨은
     덩이(`.rp-info` — 열린 결정이 있으면 공유 결정 판, `.rp-acts` — 행 동작·다음 회차·세션에 보내기·이슈 열기, 결정이면 주 단추)의
     복제이고, 줄을 누르면 엔진이 행의 원래 단추·링크를 누른다(결정 판 주 단추는 decpanel.js 가 받아 10초 유예로 보낸다). 30초
     갱신이 목록을 갈아도 시트와 그 안 고른 보기는 그대로다 — 시트는 목록 밖이고 엔진이 `data-key` 로 새 행을 다시 찾는다(판단 85).
     데스크톱 오른쪽 판(web/rowpanel.js)은 이 화면에 싣지 않는다. 엔진(SWIPE_JS)이 이 스크립트 뒤에 실리므로 문서를 다 읽은 뒤 알린다 */
  function sheet(){
    var S = window.esqSwipe;
    if (S && S.detail) S.detail('[data-pane=list]', '[data-lp][data-key]', {title: '[data-lp-t]', meta: '[data-lp-m]',
      extra: '.rp-info', acts: '', menu: '.rp-acts > *', primary: '[data-rp-primary]', lines: true, group: 'section',
      key: 'data-key', full: '[data-rp-full]'});
  }
  /* 처음 — 넓은 화면이면 주소가 고른 행, 포커스가 돌아온 행(scroll_keep), 아니면 첫 행의 패널을 연다 */
  function init(){
    if (!WIDE.matches || selRow()) return;
    load(wanted() || rowOf(document.activeElement) || firstRow());
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function(){ sheet(); setTimeout(init, 0); });
  else setTimeout(function(){ sheet(); init(); }, 0);
  chase();
})();
