/* 작업 흐름(이슈 #1082, spec 1055 §3.3 A·§5.4 태스크 7·8 → #20145) — 부를 때만 여는 동작 판과 30초 조각 갱신.
   목록·판은 서버가 그린다(`/issues/flow`·`/issues/<id>/panel`) — 여기서는 갈아 끼우기만 한다. 머지 큐 띠는 이 화면에서
   뺐다(이슈 #2344 판단 3).
   - 폰 판정이면 행을 한 번 누르면 행 링크(`[data-nav-main]`)대로 들어간다. 대화·정보·결정 카드 가운데 어디인지는 서버가 정한다
     (`flow_view.row_href`). 세션이 멈췄어도 안 끝난 이슈는 대화다. 두 번 누르던 손의 둘째 누름은 먹는다(이슈 #20145 판단 24).
   - 그 밖의 화면은 행을 한 번 누르면 그 행의 동작 판(`[data-pane=detail]`)이 열리고, 두 번 누르면 행 링크대로 들어간다(이슈 #20255,
     결정 20253.2 — 판단 24 를 뒤집었다). Enter·가운데 누름·Ctrl 누름은 링크대로다. 키 `.`·`r`(keys.js → `window._wfPanel`)도 판을 연다. `→` 는 판이 열려 있을 때만 판이고
     닫혀 있으면 Enter 처럼 링크대로 들어간다(이슈 #20252 판 4).
     닫힌 동안은 숨고 비어 있으며 고른 행(`.sel`)도 없다. 올림·포커스로는 열리지 않고, 열려 있으면 j·k 로 옮긴 행을 따라간다.
     닫기 단추(`[data-wf-close]`)·Esc 가 닫고 포커스를 그 행으로 돌린다. 판은 목록을 덮을 뿐 밀지 않는다.
     판의 결정 판(공유 결정 판, 이슈 #2344 판 4)은 web/decpanel.js 가 보내고, 받아지면 `window._wfAnswered` 로 판과 목록을 다시 받게 한다.
   - 판과 폰 시트 맨 아래의 채운 단추는 하나다(`prim`) — 편 밀어 둔 결정의 「답하기」, 300ms 안에 온 진단의 단추, 행이 가는 곳 차례다.
     멈춘 행의 진단(`[data-wf-diag]`)은 판이나 시트가 열린 뒤 받는다(`diag`). 진단 안의 닫기·취소는 web/diag.js 다.
   - 폰 판정이면 판이 없다 — 행을 길게 누르면 동작 시트다(`sheet`, 이슈 #2344 판 4).
   - 30초마다(탭이 보일 때만) 목록을 다시 받는다. 글을 쓰는 중이거나 접이·행 메뉴가 열려 있거나 결정 답이 유예 중이면 건너뛴다. 거르기 칸
     (`[data-wd-filter]`, issuefind.js)은 글 쓰는 칸으로 치지 않고, 받는 조각이 그 칸의 글(`?q=`)을 싣는다 — 거르기 칸도
     같은 함수(`window._wfRefresh`)로 목록을 받는다(이슈 #2344). 누르려는 순간 행이 바뀌지 않게 손이 목록에서 움직이는 동안은 갈기를
     미루고 간 직후의 누름을 먹는다(이슈 #20145 판단 33).
     판은 열려 있을 때만 다시 받고, 작성칸에 안 낸 글이 남아 있으면 그대로 둔다. 판에는 세션 대화가 없다(대화 면, 이슈 #2245).
   - 거르기가 판을 연 행을 빼면 판을 닫는다(`follow`). 30초 갱신으로 빠지면 판을 두고 「목록에서 빠졌다」를 세운다(`left`).
   - 판·시트에 쓴 기록 글과 고른 결정 보기는 이슈마다 이 기기에 남는다(web/keep.js·web/decpanel.js, 이슈 #20683). 완료·보관·고정·상태 줄은 JSON 으로 내고
     10초 되돌리기 알림을 세운다(판단 41·42).
   - 제목 줄 탭(작업·내가 할 일, 이슈 #20145 판 3 → #20243 판 3 → #20152 판 1)은 링크다. 갱신이 조각 뿌리의 `data-tabcount` 로 탭 옆 수를
     고치고(`tabNums`), 조각 주소는 지금 탭을 싣는다(`fq`). 탭 위 ← → 는 옆 탭으로 포커스를 옮긴다. 걷은 기술지원 탭(`/field` 로 옮겼다)의
     옛 기억은 실릴 때 지운다.
   - 판 뿌리는 `data-panel`(이슈 번호, 또는 이슈 없는 행의 열쇠)을 단다.
     포커스와 `.sel` 은 열쇠(data-key)로 지킨다(`_focusKeep`, scroll_keep.js). meta refresh 는 쓰지 않는다.
   클래스 이름에 기대지 않는다 — 자리는 data 속성(data-pane, data-key, data-panel)으로 찾고, 서버 조각이 없는 판을 지을 때만 판의 꼴을 옮겨 적는다. 시트 재료만 행 → 판 공용 부품의
   숨은 덩이 이름(`.rp-info`·`.rp-acts`, rowpanel.py)을 읽는다. */
(function(){
  if (window._wf) return;
  window._wf = 1;
  /* 탭 기억(탭 열쇠 + 경로 접두, `flow_view.TAB_KEY` — 읽고 쓰는 쪽은 서버 탭 맞춤 `tab_fit`)이 지금 탭(작업·내가 할 일·끝남)이 아니면 지운다 —
     걷은 기술지원 탭의 옛 기억(`field`, 이슈 #20243 판 3)이 남아 있어도 아무것도 옮기지 않게. 지금 탭이면 그대로 둔다(이슈 #20152 판 1).
     접두는 서버가 풀어 넣는다(ui `_WEB_BASE_EDITS`) */
  try {
    var IK = 'wd.itab', iv = window.localStorage.getItem(IK);
    if (iv !== null && iv !== 'work' && iv !== 'mine' && iv !== 'done') window.localStorage.removeItem(IK);
  } catch (x) { /* 막힌 저장소 */ }
  var PHONE = window.matchMedia('(max-width:1179px) and (pointer:coarse)');      /* 폰 판정 — 판 대신 시트 */
  var EDIT = 'input,textarea,select,[contenteditable]';
  function list(){ return document.querySelector('[data-pane=list]'); }
  function pane(){ return document.querySelector('[data-pane=detail]'); }
  /* ── 작업 탭 묶음의 접이(이슈 #20361 설계 7.3 S3 → #20762) ── 접이 단추 `button[data-sf=resv|fresh|later|pins|tail]` 는 `aria-expanded` 와 `aria-controls` 상자들
     (`hidden`)로 열고 닫는다. 고정한 행이 접힌 구간을 끊으면 상자가 여럿이라 id 가 띄어 적혀 있다. 폰에서만 접히는 줄은 상자가 없고 CSS 가 `aria-expanded` 만 본다. 연 열쇠는 기기마다(경로 접두는 서버가 풀어 넣는다) localStorage 'wd.sfold' 에 공백으로 이은 글로 적는다.
     거르는 동안 서버가 편 채 그린 접이(`data-sfq`)는 기억을 읽지도 적지도 않는다(거르기가 편 것까지 적으면 글을 지운 뒤에도 펴진 채 남는다). 30초 조각 갈이·거르기 뒤에는
     `window._wfFolds(뿌리)` 가 기억을 새 뿌리에 다시 입힌다. 첫 그림은 목록 뒤 작은 인라인 스크립트(`flow_view.FOLD_OPEN_JS`)가 같은 열쇠로 입힌다 */
  var SF_K = 'wd.sfold';
  function memGet(k){ try { return window.localStorage.getItem(k) || ''; } catch (x) { return ''; } }
  function memSet(k, v){
    try { if (v) window.localStorage.setItem(k, v); else window.localStorage.removeItem(k); } catch (x) { /* 막힌 저장소 — 이번 쪽만 */ }
  }
  function sfOpen(b, on, root){
    b.setAttribute('aria-expanded', on ? 'true' : 'false');
    (b.getAttribute('aria-controls') || '').split(' ').forEach(function(id){
      var x = id && (root || document).querySelector('#' + id);
      if (x) x.hidden = !on;
    });
  }
  window._wfFolds = function(root){
    root = root || document;
    var keys = memGet(SF_K).split(' ');
    root.querySelectorAll('[data-sf]').forEach(function(b){
      if (!b.hasAttribute('data-sfq')) sfOpen(b, keys.indexOf(b.getAttribute('data-sf')) >= 0, root);
    });
  };
  document.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target : null;
    var f = t && t.closest('[data-sf]');
    if (f && !e.defaultPrevented) {
      var k = f.getAttribute('data-sf'), want = f.getAttribute('aria-expanded') !== 'true';
      sfOpen(f, want);
      if (!f.hasAttribute('data-sfq')) {
        var rest = memGet(SF_K).split(' ').filter(function(x){ return x && x !== k; });
        memSet(SF_K, (want ? rest.concat(k) : rest).join(' '));
      }
    }
  });
  /* ── 짜임 「세 열」의 탭(이슈 #20762) ── 목록이 900px 보다 좁으면 열(`[data-c]`) 하나만 서고 탭(`[data-ct]`)이 고른다. 지금 선 열은 `<html data-wc>` 가
     들고(없으면 now) CSS 가 그것만 본다 — 목록을 갈아 끼워도 남는다. 기기의 기억은 탭을 고를 때만 적는다: 주소나 되돌아온 자리가 연 열(`_wfCol`)은 이번 쪽만이다.
     넓은 목록에서는 마지막으로 만진 열을 따라 두어, 옆 칸이 서서 목록이 좁아져도 보던 열이 선다 */
  var WC_K = 'wd.wcol';
  var HTML = document.documentElement;
  function colNow(){ return HTML.getAttribute('data-wc') || 'now'; }
  function colAria(root){
    if (!root.querySelector('[data-ct]')) return;            /* 다른 짜임이다 */
    root.querySelectorAll('[data-ct]').forEach(function(b){
      var on = b.getAttribute('data-ct') === colNow();
      b.setAttribute('aria-selected', on ? 'true' : 'false');
      if (on) b.removeAttribute('tabindex'); else b.setAttribute('tabindex', '-1');
    });
  }
  function colShow(k){
    if (k === colNow()) return false;
    if (k === 'now') HTML.removeAttribute('data-wc'); else HTML.setAttribute('data-wc', k);
    colAria(document);
    if (window._foldMem) window._foldMem.sync();             /* 「모두 펼치기 · 모두 접기」의 이름은 보이는 접이로 정한다 */
    return true;
  }
  function colPick(b){
    var k = b.getAttribute('data-ct');
    colShow(k);
    memSet(WC_K, k === 'now' ? '' : k);
  }
  /* el 이 든 열을 세운다 — 바꿨으면 참. 목록 밖이거나 다른 짜임이면 아무 일도 없다(화면 마킹의 모서리 손잡이도 `data-c` 를 쓴다, web/mark.js) */
  window._wfCol = function(el){
    var p = el && el.closest ? el.closest('[data-c]') : null, l = list();
    return !!p && !!l && l.contains(p) && colShow(p.getAttribute('data-c'));
  };
  /* 초점이 있던 행이 갱신으로 안 선 열에 옮겨 갔다 — 보던 열은 그대로 두고 초점만 고른 탭에 둔다. 두지 않으면 쪽 맨 앞으로 떨어진다 */
  function colFocus(node){
    var b = node.querySelector('[data-ct]:not([tabindex="-1"])'), a = document.activeElement;
    if (b && b.getClientRects().length && (!a || a === document.body)) b.focus({preventScroll: true});
  }
  /* 주소가 가리킨 행이나 묶음(`#sel=issue-<번호>`·묶음의 id)이 안 선 열에 있으면 그 열을 열고 간다 */
  function colHash(){
    var h = location.hash || '', m = /^#sel=(issue-\d+)$/.exec(h), l = list(), t = null;
    try { t = l && (m ? l.querySelector('[data-key="' + m[1] + '"]') : h.length > 1 && document.getElementById(decodeURIComponent(h.slice(1)))); } catch (x) { /* 못 읽는 주소 */ }
    if (t && l.contains(t) && window._wfCol(t)) t.scrollIntoView({block: m ? 'center' : 'start'});
  }
  document.addEventListener('focusin', function(e){ window._wfCol(e.target); });
  document.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target : null, b = t && t.closest('[data-ct]');
    if (b) colPick(b); else window._wfCol(t);
  });
  document.addEventListener('keydown', function(e){
    var b = e.target && e.target.closest ? e.target.closest('[data-ct]') : null, d = {ArrowLeft: -1, ArrowRight: 1}[e.key];
    if (!b || !d || e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    var ts = Array.prototype.slice.call(b.parentNode.querySelectorAll('[data-ct]')), t = ts[ts.indexOf(b) + d];
    e.preventDefault();
    if (t) { colPick(t); t.focus(); }
  });
  if (list()) { colAria(document); colHash(); window.addEventListener('hashchange', colHash); }
  if (!list() || !pane()) return;

  /* 목록 행 — 이슈가 아닌 줄(`halt-…`·`pc:…`)은 판이 없어 행으로 치지 않는다. 펼친 자리의 자식 행(`kid-<부모>-<번호>`, 이슈 #20284)과 같은
     이슈가 아래 묶음에 한 번 더 선 행(`pins-<번호>`·`tail-<번호>`, 이슈 #20762)은 행이다 */
  function rowOf(el){
    var r = el && el.closest ? el.closest('[data-nav-item][data-key]') : null, l = list();
    return r && l && l.contains(r) && /^(issue|bg|kid|done|pins|tail)-/.test(r.getAttribute('data-key')) ? r : null;
  }
  /* 열쇠가 가리키는 이슈 번호 — `issue-<번호>`·자식 행 `kid-<부모>-<번호>`(이슈 #20284 — 같은 이슈가 목록 행과 자식 행에 함께 서도 열쇠가
     겹치지 않게 부모를 싣는다). 이슈 없는 세션(`bg-…`)은 빈 글. 행이 있으면 `data-panel-iid` 가 먼저다 */
  var TWIN = /^(?:issue|done|pins|tail)-(\d+)$/;
  function keyIid(k){
    var m = TWIN.exec(k || '') || /^kid-\d+-(\d+)$/.exec(k || '');
    return m ? m[1] : '';
  }
  /* 같은 이슈의 행 열쇠인가 — 끝난 이슈는 끝남 줄과 접이 둘에 겹쳐 서고, 목록을 다시 받으면 먼저 선 자리가 `issue-<번호>` 를 가져가 열쇠가
     바뀔 수 있다. 자식 행은 제 부모 밑의 자리라 빼고 견준다 */
  function same(a, b){
    var x = TWIN.exec(a || ''), y = TWIN.exec(b || '');
    return a === b || (!!x && !!y && x[1] === y[1]);
  }
  function iidOf(r){
    if (!r || !r.getAttribute) return '';
    return r.getAttribute('data-panel-iid') || keyIid(r.getAttribute('data-key'));
  }
  function selRow(){ var l = list(); return l ? l.querySelector('.sel[data-key]') : null; }
  function setSel(r){
    var l = list();
    if (l) l.querySelectorAll('.sel').forEach(function(x){ if (x !== r) x.classList.remove('sel'); });
    if (r) r.classList.add('sel');
  }
  function esc(t){ return String(t).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }

  /* 판 닫기 단추 — 여기서 짓는 조각(이슈 없는 세션, 받기 실패)에 싣는다. 서버가 그린 판은 제 것을 달고 온다(flow_view.PANEL_X) */
  var X = '<button type="button" data-wf-close aria-label="판 닫기 (Esc)" title="판 닫기 (Esc)"><span class="msr" aria-hidden="true">close</span></button>';
  /* cur — 판을 부른 행의 열쇠, 닫혀 있으면 빈 글(받는 중에도 선다). loaded — 지금 판에 든 조각의 열쇠 */
  var cur = '', loaded = '', seq = 0, ft = null;
  function toRow(r){
    if (!r.hasAttribute('tabindex')) r.setAttribute('tabindex', '-1');
    r.focus({preventScroll: true});
  }
  /* 판을 닫는다 — back 이거나 포커스가 판 안이었으면 그 행으로 돌린다. 받는 중인 조각은 버린다 */
  function close(back){
    if (!cur) return;
    var r = selRow(), p = pane(), had = p.contains(document.activeElement);
    ++seq; clearTimeout(ft);
    cur = loaded = '';
    setSel(null);
    p.hidden = true; p.innerHTML = '';
    if (r && (back || had)) toRow(r);
  }
  /* 판을 행 r 의 것으로 열고, 열 수 있으면 true. 이미 그 행이면 다시 받지 않는다(force 면 받는다). then 은 판이 선 뒤에 부른다. */
  function load(r, then, force){
    if (PHONE.matches || !r) return false;
    var key = r.getAttribute('data-key'), id = iidOf(r), p = pane(), n = ++seq;
    clearTimeout(ft);
    setSel(r); cur = key;
    if (key === loaded && !force) { if (then) then(); return true; }
    if (!id) {
      /* 이슈 없는 세션 — 서버 조각이 없다. 그 행의 글과 숨은 시트 덩이(`.rp-acts`, flow_view._sheet — 「세션 끄기」 줄과 세션 목록 단추)로
         같은 꼴의 판을 짓는다. 폼은 서버가 그린 것(토큰·복귀) 그대로다(이슈 #20052·#20090) */
      p.innerHTML = '<div class="wf-panel" data-panel="' + esc(key) + '"><div class="wf-pb" data-wf-body><div class="wf-dh"><p class="wf-dm">'
        + html(r, '[data-lp-m]') + '</p>' + X + '</div><h2 class="wf-dt">' + html(r, '[data-lp-t]')
        + '</h2><div class="wf-ls"></div></div><div class="wf-pf" data-wf-foot></div></div>';
      var ls = p.querySelector('[data-wf-body]').lastElementChild, pf = p.querySelector('[data-wf-foot]');
      Array.prototype.forEach.call(r.querySelectorAll('.rp-acts > *'), function(x){
        if (x.hasAttribute('data-rp-primary')) pf.innerHTML = x.innerHTML; else ls.appendChild(x.cloneNode(true));
      });
      loaded = key; p.hidden = false;
      if (then) then();
      return true;
    }
    var ok = false, kept = false, t0 = Date.now();
    /* 30초 갱신(force, 같은 행)은 사람이 패널에 들어와 있거나 쓰기 시작했거나 이미지·보기를 골랐으면 갈지 않는다 — 받기 전과
       응답 사이에 패널 조회가 수 초 걸릴 수 있어 응답 때 다시 본다(이슈 #1181 리뷰). 그런 패널은 실패해도 경고 상자로 갈지 않는다.
       방금 진단에서 닫아 「취소」가 선 판도 그렇다. force 가 'hard' 면 판 안에서 한 일이라 포커스가 있어도 간다 */
    function held(){
      return force && key === loaded && ((force !== 'hard' && p.contains(document.activeElement)) || dirty() || !!p.querySelector('[data-dg-undo]'));
    }
    /* 자식 행(`data-panel-iid`)은 그 이슈 자신의 판 — 사슬에 접힌 구성원이어도 대표 판이 오지 않게 own=1(이슈 #20284) */
    fetch('/issues/' + encodeURIComponent(id) + '/panel' + (r.getAttribute('data-panel-iid') ? '?own=1' : ''), {credentials: 'same-origin'})
      .then(function(res){ ok = res.ok; return res.text(); })   /* 404 도 경고 상자 조각을 싣고 온다 */
      .then(function(t){
        if (n !== seq) return;                            /* 그 사이 다른 행을 골랐다 */
        /* 갈지 않는 패널 — 받은 것이 성한 패널 조각일 때만 결정 판이 그새 답해졌는지 본다(오류 쪽·경고 상자는 「없음」이 아니다) */
        if (held()) { kept = true; if (ok && okPanel(t)) gone(t); return; }
        var was = key === loaded ? snap(p) : null;
        p.__asked = t0;                                   /* 청한 때 — 결정 판이 답한 결정의 초안을 가려 지운다(web/decpanel.js `sweep`) */
        p.innerHTML = t; loaded = key; p.hidden = false;
        fill(p, was);
        if (ok && okPanel(t)) redraft(p.querySelector('[data-panel]'));
        if (then) then();
      })
      .catch(function(){
        if (n !== seq || kept || held()) return;          /* 지키는 패널(안 낸 글·고른 보기)은 그대로 둔다 */
        p.innerHTML = '<div class="wf-panel" data-panel="' + esc(id) + '" data-fail><div class="wf-pb" data-wf-body><div class="wf-dh"><p class="wf-dm">#' + esc(id)
          + '</p>' + X + '</div><div class="alert"><b>상세를 불러오지 못했다</b></div></div><div class="wf-pf" data-wf-foot><a data-wf-pri href="/issues/' + esc(id)
          + '#info">정보 열기</a></div></div>';
        loaded = ''; p.hidden = false;
      });
    return true;
  }
  function html(r, sel){ var x = r.querySelector(sel); return x ? x.innerHTML : ''; }
  /* 같은 판을 새 조각으로 갈 때 남길 것 — 굴린 자리, 펴 둔 접이(기록 쓰기·물음 전부 보기·밀어 둔 결정), 이미 선 진단과 그 단추 */
  function snap(p){
    var b = p.querySelector('[data-wf-body]'), d = p.querySelector('[data-wf-diag]'), root = p.querySelector('[data-panel]');
    return {top: b ? b.scrollTop : 0, diag: d && d.querySelector('[data-dg]') ? d : null, dfoot: p.querySelector('[data-dg-foot]'),
            fast: !!(root && root._fast),
            open: Array.prototype.map.call(p.querySelectorAll('details[data-wf-fold][open]'), function(x){ return x.getAttribute('data-wf-fold'); })};
  }
  function fill(p, was){
    var root = p.querySelector('[data-panel]'), b = p.querySelector('[data-wf-body]');
    if (!root) return;
    if (was) Array.prototype.forEach.call(p.querySelectorAll('details[data-wf-fold]'), function(x){
      if (was.open.indexOf(x.getAttribute('data-wf-fold')) >= 0) x.open = true;
    });
    diag(root, was);
    unseenLine(root, root.getAttribute('data-panel'));
    if (was && b) b.scrollTop = was.top;
  }

  /* ── 채운 단추와 진단(1회차 4.3절) — b 는 판 뿌리(`[data-panel]`)이거나 폰 시트의 몸(`.sd-body`)이다 ── */
  var FAST = 300;                                           /* 판이 서는 전환 안에 온 진단만 채운 단추가 된다 — 누르려던 단추가 바뀌지 않게 */
  function prim(b){
    var f = b.querySelector('[data-wf-foot], .sd-foot'), g = b.querySelector('[data-dg-foot]'), h = b.querySelector('[data-wf-dgl]'),
        go = b.querySelector('[data-wf-dgo]'), acts = b.querySelector('.sd-acts'), was = b.getAttribute('data-pri');
    if (!f) return;
    var open = Array.prototype.some.call(b.querySelectorAll('details[data-wf-fold^="dfr-"]'), function(d){ return d.open; });
    var want = was === 'answer' ? was : open ? 'dfr' : b._fast && g && g.querySelector('a,button:not([data-dg-dead])') ? 'diag' : '';      /* 눌러도 안 되는 단추(까닭만 선다)는 줄이다 */
    if (g && h) (want === 'diag' ? f : h).appendChild(g);
    if (go && acts) {                                       /* 시트 — 밀어 둔 결정의 「답하기」는 숨은 줄로 왔다가 펴면 바닥에 선다 */
      (want === 'dfr' ? f : acts).appendChild(go);
      go.querySelector('button,a').className = want === 'dfr' ? 'sd-b sd-pri' : 'sd-b sd-line';
    }
    if (want) b.setAttribute('data-pri', want); else b.removeAttribute('data-pri');
  }
  document.addEventListener('toggle', function(e){
    var d = e.target, b = d && d.matches && d.matches('details[data-wf-fold^="dfr-"]') ? d.closest('[data-panel], .sd-body') : null;
    if (b) prim(b);
  }, true);
  function diag(b, was){
    var s = b.querySelector('[data-wf-diag]'), D = window.wdDiag, iid = s && s.getAttribute('data-iid');
    if (s && was && was.diag) {                             /* 같은 판을 다시 받았다 — 선 진단을 옮겨 놓고 그 자리에서 다시 받는다 */
      s.replaceWith(was.diag);
      if (was.dfoot && !was.diag.contains(was.dfoot)) b.querySelector('[data-wf-dgl]').appendChild(was.dfoot);
      b._fast = was.fast;
      prim(b);
      if (D) D.again(iid);
      return;
    }
    prim(b);
    if (!s) return;
    if (D) D.forget(iid);                                   /* 앞에 열었을 때의 알림·고른 값을 잇지 않는다 */
    take(b, s, Date.now());
  }
  function take(b, s, at){
    fetch(s.getAttribute('data-wf-diag'), {credentials: 'same-origin', cache: 'no-store'}).then(function(res){
      if (!res.ok) throw new Error(res.status);
      return res.text();
    }).then(function(t){
      if (!s.isConnected) return;                           /* 그 사이 판을 닫았거나 다른 행으로 갔다 */
      s.innerHTML = t;
      b._fast = Date.now() - at <= FAST;
      prim(b);
    }).catch(function(){
      if (s.isConnected) s.innerHTML = '<p class="dgn-fail">진단을 읽지 못했다</p><button type="button" class="btn sm ghost nx-b" data-wf-again data-keep-label="next">'
        + '<span class="msr" aria-hidden="true">refresh</span> 다시 받기</button>';
    });
  }
  document.addEventListener('click', function(e){
    var a = e.target && e.target.closest ? e.target.closest('[data-wf-again]') : null, s = a && a.closest('[data-wf-diag]');
    if (!s) return;
    a.disabled = true;
    take(s.closest('[data-panel], .sd-body'), s, 0);
  });

  /* 사람이 판에서 이슈를 본 것은 그 이슈를 연 것이다(이슈 #20898 — `web/termopen.js` 가 「마지막에 연 PC」를 걷는다). `load` 안에서 부르지 않는다:
     30초 갱신과 새로고침 뒤의 되살리기도 `load` 를 지난다 */
  function looked(r){
    var id = iidOf(r);
    if (id && window.wdTermOpen) window.wdTermOpen.moved(/*app*/'/issues/' + id);      /* 접두는 `moved` 가 화면을 견줄 때 붙인다 */
  }

  /* 키 층(keys.js)이 여닫는 손잡이. open 은 폰 판정이면 false, key 는 판을 부른 행의 열쇠 */
  window._wfPanel = {open: function(r, then){ var ok = load(r, then); if (ok) looked(r); return ok; }, close: close, isOpen: function(){ return !!cur; },
                     key: function(){ return cur; }};
  function focusIn(el){
    if (!el) return false;
    /* 폼 칸·단추·링크는 제 자리에서 포커스를 받는다 — tabindex=-1 을 달면 Tab 순서에서 빠진다 */
    if (!el.hasAttribute('tabindex') && !el.matches('a[href],button,input,select,textarea')) el.setAttribute('tabindex', '-1');
    el.focus({preventScroll: true});
    el.scrollIntoView({block: 'nearest'});
    return true;
  }
  /* 목록 행의 → (keys.js `across`) — 패널에 결정 판이 있으면 판 뿌리(`[data-dp-root]`)에 포커스를 주고 true. 없으면 false(키 층이
     패널 첫 항목으로). 보기(라디오)가 아니라 뿌리다 — 라디오 위 ← → 는 브라우저가 고른 보기를 바꾼다. 보기는 Tab 으로 들어간다. 접힌 밀어 둔 결정은 줄 하나라 결정으로 치지 않는다 */
  window._wfFocusDecision = function(){
    return focusIn(Array.prototype.filter.call(pane().querySelectorAll('[data-dp-root]'), function(x){ return !x.closest('details:not([open])'); })[0]);
  };
  /* 판 안 키 둘 — ← 는 판을 둔 채 그 행으로, 글 칸의 Esc 는 판을 닫고 그 행으로. 글 칸의 ← 와 보기(라디오)의 ← 는 브라우저 몫이다.
     이 파일은 셸 번들 앞에 실려 키 바탕(kbdbase.js — 글 칸 Esc 를 칸 밖으로 나오는 데 쓴다)과 키 층보다 먼저 받는다. 펴 둔 행 메뉴가 먼저다 */
  document.addEventListener('keydown', function(e){
    var left = e.key === 'ArrowLeft';
    if ((!left && e.key !== 'Escape') || e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    var a = document.activeElement, r = selRow();
    if (!cur || !a || !a.closest || !pane().contains(a) || a.closest('details.rowmenu[open]') || !!a.closest(EDIT) === left) return;
    if (left) { if (r) { e.preventDefault(); toRow(r); } }
    else if (!/^(checkbox|radio)$/.test(a.type || '')) { e.preventDefault(); close(true); }
  });
  /* 단축키를 껐을 때(키 층 keys.js 가 없다)의 Esc 와 행 Enter — 켜져 있으면 키 층이 겹친 것(글자 표·숫자 답 유예)을 가려 같은 일을 한다.
     창에서 받는다 — 행 메뉴와 겹창이 문서에서 먼저 받고 막는다 */
  window.addEventListener('keydown', function(e){
    if (window._hk || e.defaultPrevented || e.repeat || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    if (e.key === 'Escape' && cur && !document.querySelector('dialog[open], html.sw-open')) { e.preventDefault(); close(true); return; }
    var a = document.activeElement, m = e.key === 'Enter' && a && rowOf(a) === a && a.querySelector('a[data-nav-main]');
    if (m) { e.preventDefault(); m.click(); }
  });

  /* 열린 판이 j·k 를 따라간다 — 마우스로 누른 행의 포커스는 따라가지 않는다(그 누름은 아래 행 누름이 판을 열거나 들어가는 중이다) */
  var byPtr = false;
  function own(t){ return !!(t && t.closest && t.closest('[data-mb-own]')); }
  document.addEventListener('pointerdown', function(){ byPtr = true; }, true);
  document.addEventListener('keydown', function(){ byPtr = false; }, true);
  document.addEventListener('focusin', function(e){
    var r = cur && !byPtr && !own(e.target) ? rowOf(e.target) : null;      /* 메모 글 칸에 들어간 포커스는 판을 옮기지 않는다 */
    if (!r) return;
    clearTimeout(ft);
    ft = setTimeout(function(){
      if (!r.isConnected || !cur) return;
      var was = cur;
      if (load(r) && cur !== was) looked(r);      /* 같은 행의 포커스는 창으로 돌아온 것일 수 있다 */
    }, 80);
  });

  /* 누름 막기(판단 33 → 이슈 #20255) — 목록을 간 뒤 400ms 와 들어가는 누름 뒤 400ms 는 목록의 누름을 먹는다. 막 바뀐 차례의 다른 이슈가
     열리지 않고, 세 번 누른 손의 셋째가 같은 곳을 또 열지 않는다. 판을 여는 첫 누름 뒤에는 먹지 않는다 — 둘째 누름이 들어가기다.
     키보드·스크립트가 낸 누름(detail 0)은 자리가 아니라 행을 고른 것이라 그대로 둔다. 들어간 쪽에 걸 시각은 `wd:entered` 에 적고
     web/entered.js 가 읽는다 */
  var EAT_MS = 400, eatTo = 0;
  function inList(t){ var l = list(); return !!l && !!t && l.contains(t); }
  ['click', 'auxclick'].forEach(function(n){
    window.addEventListener(n, function(e){
      if (e.detail > 0 && Date.now() < eatTo && inList(e.target)) { e.preventDefault(); e.stopPropagation(); }
    }, true);
  });
  function entering(){
    eatTo = Date.now() + EAT_MS;
    try { window.sessionStorage.setItem('wd:entered', String(Date.now())); } catch (x) { /* 막힌 저장소 — 들어간 쪽은 안 막는다 */ }
  }
  /* 행 누름(이슈 #20255, 결정 20253.2 — #20145 판단 24 를 뒤집었다) — 폰 판정이 아닌 화면에서 행 본문 링크(`[data-nav-main]`)를 마우스로
     한 번 누르면 들어가지 않고 그 행의 동작 판을 연다. 같은 행을 두 번 누르면(둘째 누름의 detail 2, 판이 그 행 것) 링크를 합성 누름으로
     눌러 들어간다 — Enter 와 같은 길이라 결정 판의 10초 유예도 swipe.js 가 떠나기 전에 보낸다. 판이 연 행을 한 번 더 눌러도 닫지 않는다
     (닫으면 두 번 누름의 첫 누름이 닫기가 된다) — 닫기는 판의 닫기 단추·Esc 다. 수정 키·가운데 단추·Enter(detail 0)는 링크대로 간다.
     이슈 없는 세션 행도 같다(판은 행 글로 짓는다). 머지 정지 행(halt-)은 행이 아니라(rowOf) 한 번 누름에 링크대로 간다.
     판은 목록 오른쪽을 덮는다(fixed 360px) — 첫 누름이 연 판이 둘째 누름 자리를 가리면 둘째가 판에 떨어진다. 그래서 첫 누름 뒤 DBL_MS
     동안 판이 누름을 지나 보낸다(`pointer-events:none`). 그새 포인터가 누른 자리에서 SLIP px 넘게 움직이면 두 번 누름이 아니니(두 번
     누름은 제자리다) 곧바로 판이 누름을 받는다 — 판으로 손을 옮기는 사람은 기다리지 않는다. 두 번 누름의 둘째 누름 때 아직 안 온 판
     조각은 버려(seq) 들어가기 전에 판이 새로 서지 않는다. 크롬은 링크 글을 두 번 눌러도 낱말을 고르지 않아(사본 실측) 막지 않는다 */
  /* 거르기 끝 층·「번호가 같은 이슈」 층의 조수 행(이슈 #20243 판 3 작업 12, 서버 `flow_view.row_html(hide=True)`) — 행의 `data-sec-repo` 가 그 조수의 열쇠다.
     누르면(한 번) 조수 창을 그 저장소로 연다 — 창은 이 문서(보통 쪽·폰)나 셸(칸 문서의 부모)이 짓는다. 창을 짓는 문서가 없거나(창 모드 문서)
     수정 키·가운데 단추면 링크(그 조수의 대화)대로 둔다. 임시 조수 행은 열쇠가 없어 대화로 간다. 판 누름(아래 press)보다 먼저 받는다 */
  function secWin(){
    var w = window.wdSecWin, p;
    if (w && w.host && w.host()) return w;
    try { p = window.parent; w = p && p !== window && p.wdSecWin; return w && w.host && w.host() ? w : null; } catch (x) { return null; }
  }
  window.addEventListener('click', function(e){
    if (e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    /* 행의 주 링크만 받는다 — 같은 행 안의 리포트·후속 링크는 제 주소로 간다(판 3 리뷰 M3) */
    var a = e.target && e.target.closest ? e.target.closest('a[data-nav-main]') : null, r = a && a.closest('[data-sec-repo]'), w;
    if (!r || !inList(r) || !(w = secWin())) return;
    e.preventDefault(); e.stopPropagation();
    w.open('click', {repo: r.getAttribute('data-sec-repo'), focus: true, origin: r});
  }, true);
  var DBL_MS = 500, SLIP = 6, thru = 0, at = null;
  function press(e){
    if (PHONE.matches || !(e.detail > 0) || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return null;
    /* 「내가 할 일」 행의 메모 자리(`[data-mb-own]` — 메모 펴기·쓰기·완료, web/minememo.js)는 판을 열지 않는다 */
    if (own(e.target)) return null;
    var a = e.target && e.target.closest ? e.target.closest('a[data-nav-main][href]') : null, r = rowOf(a);
    return r && !pane().contains(a) && !r.hasAttribute('data-direct') ? {a: a, r: r} : null;   /* 숨긴 창 행은 링크대로 */
  }
  function solid(){ clearTimeout(thru); at = null; pane().style.pointerEvents = ''; }
  function through(e){
    pane().style.pointerEvents = 'none';
    at = {x: e.clientX, y: e.clientY};
    clearTimeout(thru);
    thru = setTimeout(solid, DBL_MS);
  }
  document.addEventListener('pointermove', function(e){
    if (at && Math.abs(e.clientX - at.x) + Math.abs(e.clientY - at.y) > SLIP) solid();
  }, {capture: true, passive: true});
  document.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target : null, h = press(e);
    if (h) {
      e.preventDefault();
      if (e.detail > 1 && cur === h.r.getAttribute('data-key')) {
        /* 첫 누름이 부른 동작 판을 접는다 — 받는 중이던 조각은 버려져(seq) 판이 hidden 인 채 `cur` 만 남아 isOpen() 이 참이 되고, 보이지 않는
           층이 첫 Esc 를 받는다(이슈 #20445). 판이 이미 서 있었어도 들어가는 길에 판을 남기지 않는다 */
        close(false); solid();
        entering();
        h.a.click();
      } else { if (load(h.r)) looked(h.r); toRow(h.r); through(e); }
    } else if (t && cur && pane().contains(t.closest('[data-wf-close]'))) close(true);
    else if (t && e.detail > 0 && !e.defaultPrevented && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey
             && inList(t.closest('a[data-nav-main][href]'))) entering();
  });
  /* 목록에서 들어간 이슈(이슈 #20252 판 4) — 행 주 링크로 들어가면(두 번 누름·Enter·→ — 판을 여는 한 번 누름은 막혀 여기 안 온다) 그 이슈 번호·
     행 열쇠·목록 주소(경로+질의)를 이 탭에 적는다(`wd.talkfrom`). 대화 면의 ←(keys.js `talkBack`)가 읽어, 앞 화면이 이 목록이면 뒤로 가고
     아니면 머리 「‹」 의 목록을 열어 그 행으로 돌아온다 — 목록 주소는 뒤로 가기를 가를 때만 쓴다(묵은 거르기 주소로 가지 않게). 폰은 ← 가 없어 적지 않는다. 문서 거품 단계 — 위 판 누름(press)이 막은 누름은 비킨다 */
  document.addEventListener('click', function(e){
    if (PHONE.matches || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var a = e.target && e.target.closest ? e.target.closest('a[data-nav-main][href]') : null, r = inList(a) ? rowOf(a) : null;
    var m = r && /\/issues\/(\d+)(?:\/|$)/.exec(a.pathname || '');
    if (!m) return;
    try {
      window.sessionStorage.setItem('wd.talkfrom', JSON.stringify({iid: m[1], key: r.getAttribute('data-key'),
                                                                   list: location.pathname + location.search}));
    } catch (x) { /* 막힌 저장소 — ← 는 목록을 새로 연다 */ }
  });

  /* ── 펼친 자리(이슈 #20284 2회차 R1·R2-12·R2-14) ── 관련 이슈가 있는 목록 행(`[data-rel]`)은 본문 링크 밖 형제로 펼침 칸(행의 자식
     `button[aria-controls]`)을 달고, 행 바로 뒤 형제로 숨긴 펼친 자리(`[data-rel-of]`)를 둔다(서버 `flow_view.rel_html`). 열림의 정본은 칸의
     aria-expanded 다 — 거르기가 부모 행을 숨기면 자리도 숨고 다시 서면 칸대로 선다(issuefind.js). 칸 누름은 자리를 여닫을 뿐 위 한 번
     누름(판)·두 번 누름(들어가기) 판정에 들지 않는다. 폰 칸 위 길게 누름은 시트이고, 손을 뗀 click 은 web/sheet.js 의 「손짓 뒤 click 막기
     450ms」가 문서 캡처에서 먹는다 — 그래서 칸 누름은 문서 bubble 에서 받는다(창·캡처에서 받으면 막기보다 먼저 돈다). 칸은 끌기 자리
     (sheet.js OWNED)가 아니다 — 칸 위 길게 누름도 시트다. 「남겨 둔 것 n건」·「끝난 하위 이슈 n건」(자리의 자식 `button[data-fold]`)은 바로 뒤 둘째 층을 여닫는다.
     30초 갱신(refreshList)은 갈기 전에 연 자리를 적고(openKeys) 새 목록에서 다시 편다(restore). 사람이 여닫은 것은 이 기기에 기억해 다시 와도 그대로다
     (web/foldall.js `_foldMem`, 이슈 #20681 — 화면을 떠나면 접히던 R2-14 를 사람이 뒤집었다). 완료·보관·맡기기가 접는 것은 사람이 접은 것이 아니라
     적지 않는다. 키(keys.js)는 `window._wfRel` 로 같은 일을 한다 */
  var XP = 'button[aria-controls]', FOLD = 'button[data-fold]';   /* 행의 펼침 칸, 자리의 접이 줄(`left`·`done`) — 둘 다 직계 자식 */
  function relOf(row){
    var c = row && row.hasAttribute && row.hasAttribute('data-rel') ? row.querySelector(':scope > ' + XP) : null, a = c && row.nextElementSibling;
    /* 짝은 칸이 가리키는 id 로 확인한다 — 바로 뒤 형제가 남의 자리면(고정 행 끌기 등) 그것을 제 것으로 삼지 않는다 */
    if (c && (!a || !a.hasAttribute('data-rel-of') || a.id !== c.getAttribute('aria-controls'))) a = document.getElementById(c.getAttribute('aria-controls'));
    return c && a ? {c: c, a: a} : null;
  }
  /* 행의 펼친 자리를 연다(open 참)·닫는다(거짓)·뒤집는다(생략) — 돌려주는 값은 그 뒤 열려 있나(펼칠 것이 없는 행은 false) */
  function relSet(row, open){
    var p = relOf(row);
    if (!p) return false;
    var on = open == null ? p.c.getAttribute('aria-expanded') !== 'true' : !!open;
    p.c.setAttribute('aria-expanded', on ? 'true' : 'false');
    ['aria-label', 'title'].forEach(function(n){              /* 「관련 이슈 n건 펼치기」 ↔ 「… 접기」 */
      var v = p.c.getAttribute(n);
      if (v) p.c.setAttribute(n, v.replace(/(펼치기|접기)$/, on ? '접기' : '펼치기'));
    });
    /* 접는 자리 안에 초점이 있었으면 부모 행으로 — 숨은 자리에 초점이 남지 않게(칸 누름·← 어느 쪽이든) */
    if (!on && p.a.contains(document.activeElement)) {
      var g = row.querySelector(':scope > a[data-nav-main][href]');
      if (g) g.focus({preventScroll: true}); else toRow(row);
    }
    p.a.hidden = !on || row.hidden;
    return on;
  }
  function foldSet(f, open){
    var l = f && f.nextElementSibling;
    if (!l) return false;
    var on = open == null ? f.getAttribute('aria-expanded') !== 'true' : !!open;
    f.setAttribute('aria-expanded', on ? 'true' : 'false');
    l.hidden = !on;
    return on;
  }
  /* 자리의 접이 줄마다 fn(줄, 열쇠) — openKeys 의 둘째 층 열쇠는 「<행 열쇠> left」·「<행 열쇠> done」 */
  function eachFold(row, fn){
    var p = relOf(row), k = row.getAttribute('data-key');
    if (p) each(p.a, ':scope > ' + FOLD, function(f){ fn(f, k + ' ' + f.getAttribute('data-fold')); });
  }
  function openKeys(){
    var l = list(), out = [];
    if (l) each(l, '[data-rel] > button[aria-controls][aria-expanded="true"]', function(c){
      var row = c.getAttribute('aria-expanded') === 'true' ? c.closest('[data-rel][data-key]') : null;
      if (!row || !relOf(row)) return;
      out.push(row.getAttribute('data-key'));
      eachFold(row, function(f, k){ if (f.getAttribute('aria-expanded') === 'true') out.push(k); });
    });
    return out;
  }
  function relRestore(keys){
    var l = list();
    if (!l || !keys || !keys.length) return;
    each(l, '[data-rel][data-key]', function(row){
      if (keys.indexOf(row.getAttribute('data-key')) < 0) return;
      relSet(row, true);
      eachFold(row, function(f, k){ foldSet(f, keys.indexOf(k) >= 0); });   /* 닫은 것도 그대로 — 끝난 하위 이슈뿐인 자리는 서버가 펴서 낸다 */
    });
  }
  function kept(el, on){ if (window._foldMem) window._foldMem.note(el, on); return on; }
  /* 키로 여닫는 길 — 누름과 같이 기억한다 */
  function relKey(row, open){
    var p = relOf(row), on = relSet(row, open);
    return p ? kept(p.c, on) : on;
  }
  window._wfRel = {toggle: relKey, openKeys: openKeys, restore: relRestore};
  document.addEventListener('click', function(e){
    var c = e.target && e.target.closest ? e.target.closest('[data-rel] > ' + XP + ', [data-rel-of] > ' + FOLD) : null;
    if (!c || !inList(c) || e.defaultPrevented) return;
    e.preventDefault(); e.stopPropagation();
    var on = c.hasAttribute('aria-controls') ? relSet(c.closest('[data-rel]')) : foldSet(c);
    if (e.isTrusted) kept(c, on);                           /* 스크립트가 누른 것(web/rowacts.js 맡기기)은 적지 않는다 */
  });
  /* 읽던 자리 닻(판단 20) — 갈기 전 화면 맨 위에 보이는 첫 행의 열쇠와 화면 위치를 적고, 간 뒤 같은 열쇠의 행이 그 자리에 오도록 굴린다.
     행 높이(64↔75)·펼친 자리·경고 줄이 바뀌어도 읽던 행이 밀리지 않는다. 그 행이 없어졌으면 굴리지 않는다. 맨 위(굴리지 않은 쪽)는
     잡지 않는다 — 위에 새로 선 행이 보여야 한다(CSS overflow-anchor 와 같은 규칙) */
  function anchorOf(l){
    if (!l || (window.scrollY || window.pageYOffset || 0) <= 0) return null;
    var rs = l.querySelectorAll('[data-nav-item][data-key]');
    for (var i = 0; i < rs.length; i++) {
      if (!rs[i].getClientRects().length) continue;
      var b = rs[i].getBoundingClientRect();
      if (b.bottom > 0) return {key: rs[i].getAttribute('data-key'), top: b.top};
    }
    return null;
  }
  function keepAnchor(an){
    var r = an ? rowByKey(an.key) : null;
    if (!r || !r.getClientRects().length) return;
    var d = r.getBoundingClientRect().top - an.top;
    if (Math.abs(d) >= 1) window.scrollBy(0, d);
  }

  /* ── 판에서 한 일과 되돌리기(이슈 #20145 판단 41·42) ── 판과 폰 시트의 완료·보관·고정·상태 줄은 쪽을 옮기지 않고 JSON 으로 낸다.
     완료·보관은 행을 빼고 판을 닫는다. 고정·상태는 판이 그 행을 따라간다(목록을 다시 받고 판도 다시 받는다). 어느 것이든 10초 「되돌리기」
     알림을 세우되, 서버가 되돌릴 칸을 안 주면 알림만 선다. 서버가 거절하면 그 글이 알림으로 서고 행과 판이 그대로다. 닫기 전 경고(판 밖
     등록)는 폼을 그대로 내 화면을 거친다. 「다음으로」는 앞 값이 없어 폼대로 낸다. fetch 가 없으면 폼이 종전대로 쪽을 옮긴다.
     폼에 단 것 — 그릴 때의 상태 `data-wf-was`(완료·상태), 고정은 차례를 주고받는 길 `data-wf-json`(flow_view._pin_form).
     「내 목록으로」·「세션이 연 이슈로」(`asker`, 이슈 #20259 판단 10)는 고정처럼 판이 그 행을 따라가고 줄이 뒤집힌다 — 되돌리기 칸은 서버가 준다.
     「내가 할 일」 매주 하는 일의 「반복 그만두기 — 이슈를 닫는다」(`wstop`, 이슈 #20152 판 3)는 완료와 같은 닫기 폼이라 완료와 같이 다룬다.
     매주 쓰기 폼(`form[data-mw]`)은 여기 안 들어온다 — web/mineweek.js 가 받는다 */
  var ACTS = {done: 1, wstop: 1, state: 1, archive: 1, pin: 1, seen: 1, unseen: 1, asker: 1}, CLOSE = {done: 1, wstop: 1};
  /* ── 「봤음」 뒤 「안 봄으로」(1회차 4.2·4.3절) ── 「봤음」이 받아지면 그 탭에 `wd:seen:<행 번호>` = {prev: 그 전 열람 시각, to: 보낸 곳}을
     적는다. 판·시트를 채울 때 그 열쇠가 있으면 서버가 숨겨 그린 「안 봄으로」(`[data-pl=unseen]`, flow_view._seen_lines)를 펴고 prev·보낼
     곳을 채운다 — 10초 알림이 지난 뒤에도 그 탭에서는 되돌릴 수 있다. 다른 탭은 열쇠가 없어 숨은 채다. 사슬에서 다음 구성원의 「봤음」이
     서도 열쇠는 남는다(둘 다 선다). 「봤음」이 열쇠가 적은 바로 그 이슈를 다시 가리키면(그새 새 리포트) 낡은 열쇠라 지운다.
     「안 봄으로」를 내면 폼이 아니라 열쇠의 값을 보낸다 — 시트의 원본 행은 30초 갱신이 새로 그린 숨은 폼일 수 있다.
     열쇠의 보낼 곳은 같은 출처의 `…/issues/<번호>/seen` 일 때만 쓴다(`seenTo`) — 아니면 서버가 그린 폼의 주소대로다 */
  var SEEN = 'wd:seen:';
  function seenTo(to){
    try {
      var u = new URL(String(to || ''), location.href);
      if (to && u.origin === location.origin && /\/issues\/\d+\/seen$/.test(u.pathname)) return u.origin + u.pathname;
    } catch (x) { /* 못 읽는 값 — 버린다 */ }
    return '';
  }
  function unseenLine(box, id){
    if (!box || !id) return;
    var e = ssGet(SEEN + id), to = e ? seenTo(e.to) : '';
    if (to && Array.prototype.some.call(box.querySelectorAll('form[data-pl=seen]'), function(f){ return seenTo(f.action) === to; })) {
      ssSet(SEEN + id, null); e = null;
    }
    each(box, 'form[data-pl=unseen]', function(f){
      var pv = f.querySelector('input[name=prev]');
      if (e) { f.hidden = false; f.removeAttribute('data-wf-off'); if (pv) pv.value = e.prev || ''; if (to) f.action = to; }
      else { f.hidden = true; f.setAttribute('data-wf-off', ''); }
    });
  }
  /* 목록 행의 「안 본 리포트」 표지에서 방금 본 이슈를 뺀다 — 다음 30초 갱신은 서버 판정을 따른다. 같은 이슈의 목록 행과 자식 행(펼친 자리의
     복사본, `data-panel-iid`)도 함께 뺀다 — 자식 행이 연 판에서 보내도 목록 행이 낡지 않는다(이슈 #20284) */
  function unmark(r, url){
    var n = /\/issues\/(\d+)\/seen/.exec(url || ''), id = iidOf(r), l = list(), rs = r ? [r] : [];
    if (!r || !n) return;
    if (id && l) each(l, '[data-panel-iid="' + id + '"], [data-key="issue-' + id + '"]', function(k){ if (k !== r) rs.push(k); });
    rs.forEach(function(x){ dropUnseen(x, n[1]); });
  }
  /* 꼬리 값(`[data-v=unseen]`, flow_view.row_tail)은 값 span 만 붙어 서고 가운뎃점은 CSS `::before` 다(이슈 #20361 판단 8) — 값을 지우면 점도
     같이 사라진다. 폰 첫 보이는 값 표식 `m1` 이 지운 값에 있었으면 다음 보이는 값(`xm` 이 아닌 값)이 이어받는다 */
  function dropUnseen(r, n){
    var m = r.querySelector('[data-unseen]');
    if (!m) return;
    var left = m.getAttribute('data-unseen').split(' ').filter(function(x){ return x && x !== n; });
    if (left.length) { m.setAttribute('data-unseen', left.join(' ')); return; }
    var v = m.parentNode && m.parentNode.hasAttribute && m.parentNode.hasAttribute('data-v') ? m.parentNode : m;
    if (v.classList && v.classList.contains('m1')) {
      var x = v.nextElementSibling;
      while (x && !(x.hasAttribute('data-v') && !x.classList.contains('xm'))) x = x.nextElementSibling;
      if (x) x.classList.add('m1');
    }
    v.remove();
  }
  function say(text, undo){
    var S = window.esqSwipe, F = window.wdFresh;
    if (S && S.toast) S.toast(text, undo || null);
    else if (F && F.toast) F.toast(text);
  }
  /* 빈 값과 null 은 싣지 않는다 — 닫기 취소는 빈 칸을 폼에서 뺀다(`issues._undo_close`) */
  function send(url, fields){
    var body = new URLSearchParams();
    Object.keys(fields).forEach(function(n){ if (fields[n] != null && fields[n] !== '') body.set(n, fields[n]); });
    return fetch(url, {method: 'POST', credentials: 'same-origin', cache: 'no-store', body: body}).then(function(res){
      return res.json().catch(function(){ return {ok: false, said: '응답 ' + res.status}; });
    });
  }
  function refused(j){ return !j || j.ok === false || !!j.error; }
  /* 제 쓰기 표(web/fresh.js `wdFresh.mine`/`adopt`, 이슈 #20326) — 판·행 동작과 그 되돌리기는 보내기 전에 표를 받고, 쓰기 뒤 다시 받은
     목록 조각(뿌리가 `data-fresh-seq` 를 싣는다)을 돌려준다. 그 사이 밀려온 변경이 조각 번호 안이고 이 이슈 것뿐이면 내 쓰기가 부른 것이라
     「새 변경 있음」 줄을 세우지 않고, 그 뒤 번호거나 다른 이슈 번호가 섞였으면(남의 변경) 지금처럼 줄이 선다. 사슬 고정처럼 여러 이슈를 바꾸는
     쓰기는 남의 변경으로 읽혀 줄이 선다(종전 그대로). 조각을 못 받았으면 표만 푼다(null) */
  /* id — 쓰는 이슈 번호. 그 밖 이슈의 변경이 섞여 밀려오면(남이 같은 순간에 썼다) 표가 그것까지 덮지 않는다 */
  function ticket(id){ var F = window.wdFresh; return F && F.mine ? F.mine(id ? [+id] : null) : null; }
  function adopt(t, node){ var F = window.wdFresh; if (t && F && F.adopt) F.adopt(t, node || null); }
  /* 낸 폼의 행 열쇠 — 판이면 판을 부른 행, 목록 행 안 숨은 줄(폰 시트가 원래 단추를 누른다)이면 그 행, 시트 복제본이면 시트의 행 */
  function whose(f){
    if (pane().contains(f)) return cur;
    var l = list(), r = l && l.contains(f) ? f.closest('[data-key]') : null;
    if (r) return r.getAttribute('data-key');
    return f.closest('.sheet') && sid ? 'issue-' + sid : '';
  }
  function rowByKey(key){
    var l = list(), hit = null;
    if (l) l.querySelectorAll('[data-key]').forEach(function(x){ if (!hit && x.getAttribute('data-key') === key) hit = x; });
    return hit;
  }
  /* 판이 그 행에 남는다 — 목록을 다시 받고(행이 구획을 옮겼을 수 있다) 판도 다시 받는다. 판 안에 포커스가 있었으면(키보드로 낸 줄)
     다시 받은 판의 같은 자리로 돌린다 — 판을 통째 갈아 포커스가 `body` 로 떨어지지 않게(docs/dev-standards.md 1절, 이슈 #20152 판 3) */
  function stay(key, t){
    var a = document.activeElement, had = pane().contains(a), pl = had && a.closest ? a.closest('[data-pl]') : null;
    var spot = pl ? {pl: pl.getAttribute('data-pl'), v: a.value || ''} : null;
    return refreshList(false, true, t).then(function(){
      var t = selRow();
      if (!t || !cur || !same(cur, key)) return;
      if (t.scrollIntoView) t.scrollIntoView({block: 'nearest'});
      load(t, had ? function(){ refocus(spot); } : null, 'hard');
    });
  }
  /* 다시 받은 판에서 — 같은 줄(`data-pl`)의 같은 값 단추, 없으면 그 줄의 첫 단추, 줄이 없으면 판의 첫 자리(`wd:diag` 의 돌려주기와 같은 끝) */
  function refocus(spot){
    var p = pane(), f = spot && p.querySelector('[data-pl="' + spot.pl + '"]'), el = null;
    if (p.contains(document.activeElement)) return;
    if (f) el = (spot.v && f.querySelector('button[value="' + spot.v + '"]')) || f.querySelector('button, select, a[href]');
    focusIn(el || p.querySelector('[data-nav-item]') || p);
  }
  /* 빠진 행 다음의 보이는 행 — 키보드로 닫은 사람의 자리 */
  function seen(x){ return x.checkVisibility ? x.checkVisibility() : x.getClientRects().length > 0; }      /* 닫힌 details 속 행은 Chromium 에서 자리를 쥔 채 남는다 */
  function after(r){
    var l = list(), rs = l ? Array.prototype.slice.call(l.querySelectorAll('[data-nav-item][data-key]')) : [], i = rs.indexOf(r);
    for (var j = i + 1; i >= 0 && j < rs.length; j++) if (seen(rs[j]) && rowOf(rs[j])) return rs[j];
    return null;
  }
  function undoOf(k, id, j){
    if (k !== 'pin') return j.undo || null;
    if (j.pinned) return {on: '0'};
    var ids = j.ids || [];                                  /* 사슬의 다른 구성원까지 풀었으면 이 행 하나로는 못 되돌린다 */
    return ids.length === 1 && String(ids[0]) === id ? {on: '1', rank: (j.ranks || {})[id]} : null;
  }
  function pinSaid(j){ return j.pinned ? '고정했다' : '고정을 풀었다' + ((j.ids || []).length > 1 ? ' — 사슬 ' + j.ids.length + '건' : ''); }
  function lost(id, key, t){
    say('#' + id + ' 보냈는지 모른다 — 목록을 다시 받았다. 그대로면 다시 누른다');
    if (same(cur, key)) stay(key, t); else refreshList(false, true, t);
  }
  function undo(k, key, url, token, fields){
    var id = keyIid(key), fd = {token: token, fmt: 'json'};
    Object.keys(fields).forEach(function(n){ fd[n] = fields[n]; });
    var t = ticket(id);
    send(url, fd).then(function(j){
      if (refused(j)) say('#' + id + ' 되돌리지 못했다 — ' + (j.said || j.error));
      else {
        if (k === 'seen') ssSet(SEEN + id, null);             /* 알림에서 되돌렸다 — 판의 「안 봄으로」도 거둔다 */
        say('#' + id + ' ' + (k === 'pin' ? pinSaid(j) : j.said || '되돌렸다'));
      }
      if (same(cur, key)) stay(key, t); else refreshList(false, true, t);
    }, function(){ lost(id, key, t); });
  }
  document.addEventListener('submit', function(e){
    var f = e.target, k = f && f.getAttribute ? f.getAttribute('data-pl') : '';
    if (e.defaultPrevented || !ACTS[k] || f._wfBusy || !window.fetch || !window.URLSearchParams || !window.FormData) return;
    var key = whose(f);
    var id = keyIid(key);
    if (!id) return;
    var url = f.getAttribute('data-wf-json') || f.action, fd = {};
    new FormData(f).forEach(function(v, n){ fd[n] = v; });
    fd.fmt = 'json';
    if (CLOSE[k]) { fd.end = '완료'; fd.was = f.getAttribute('data-wf-was'); }
    if (k === 'state') { fd.undo_any = '1'; fd.was = f.getAttribute('data-wf-was'); }
    var se = k === 'unseen' ? ssGet(SEEN + id) : null;
    if (se) { fd.prev = se.prev || ''; url = seenTo(se.to) || url; }
    e.preventDefault();
    f._wfBusy = true;
    var t = ticket(id);
    send(url, fd).then(function(j){
      f._wfBusy = false;
      if (j && j.page) {                                    /* 닫기 전 경고 — 화면으로 거친다(web/diag.js 와 같다) */
        adopt(t, null);
        if (!f.isConnected) { f.hidden = true; document.body.appendChild(f); }
        ['end', 'was'].forEach(function(n){                  /* 경고 화면이 되싣는다 — 빠지면 「그래도 완료」가 끝난 방식 · 기록 · 되돌리기 · 그새 바뀜 막이를 잃는다 */
          var i = f.querySelector('input[name=' + n + ']') || f.appendChild(document.createElement('input'));
          i.type = 'hidden'; i.name = n; i.value = fd[n];
        });
        f.submit();
        return;
      }
      if (refused(j)) { adopt(t, null); say('#' + id + ' ' + (j.said || j.error)); return; }
      var leave = !!CLOSE[k] || (k === 'archive' && j.archived === true), back = undoOf(k, id, j), r = rowByKey(key);
      var token = fd.token, to = j.undo_to || url;
      if (k === 'seen') { ssSet(SEEN + id, {prev: j.prev || '', to: seenTo(url)}); unmark(r, url); }
      if (k === 'unseen') ssSet(SEEN + id, null);
      if (leave) {
        var here = document.activeElement, had = pane().contains(here) || (!PHONE.matches && !!r && r.contains(here)), next;   /* 행의 ⋯ 에서 했으면 초점이 행 안이다(이슈 #20619) */
        if (r) relSet(r, false);                            /* 펼친 자리도 함께 — 자식 행이 위 행 밑에 붙어 서지 않고, 다음 행이 그 자식이 되지 않게 */
        next = r && after(r);
        if (same(cur, key)) close(false);
        if (r) each(list(), '[data-nav-item][data-key]', function(x){ if (same(x.getAttribute('data-key'), key)) x.hidden = true; });   /* 아래 묶음에 한 번 더 선 행도 */
        if (had && next) toRow(next);
      }
      say('#' + id + ' ' + (k === 'pin' ? pinSaid(j) : j.said), back && function(){ undo(k, key, to, token, back); });
      if (!leave && same(cur, key)) stay(key, t); else refreshList(false, true, t);
    }, function(){ f._wfBusy = false; lost(id, key, t); });
  });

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
    /* 고정 구획을 끄는 중(`[data-pinsort].dnd`, web/pinsort.js — 이슈 #20011)이거나 「내가 할 일」 행을 들고 있으면(`[data-mine-board].dnd`,
       web/minedrag.js — 이슈 #20152) 목록을 갈지 않는다 — 갈면 끌던 행이 사라진다 */
    /* 판의 이름 있는 접이(`data-wf-fold`)는 펴 둔 채 갈아도 다시 펴지니(`fill`) 세지 않는다 — 세면 펴 둔 동안 목록이 멈춘다 */
    /* 정리 칸 고르는 판(`[data-rp]`, web/repopanel.js — 이슈 #20179 판 5)이 목록 안에 서 있는 동안도 갈지 않는다 — 갈면 판이 사라진다 */
    /* 목록의 이름 있는 접이(`data-keep-tab`)는 간 뒤 기억대로 다시 펴지니(web/foldall.js) 세지 않는다. 「내 요청」 칩을 켠 목록(이슈 #20525 판 2)의 보내기 전 묶음에서 펴 둔 줄이나 열린 「보내는 때」 메뉴(둘 다 `aria-expanded`)가 있으면 갈지 않는다 */
    return !!document.querySelector('[data-pane=list] details[open]:not([data-keep-tab]), [data-pane=list] [data-unsent-box]:not([hidden]) [aria-expanded="true"], [data-pane=detail] details[open]:not([data-wf-fold]),'
      + ' details.rowmenu[open], dialog[open], [data-pinsort].dnd, [data-mine-board].dnd, [data-pane=list] [data-rp]');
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
  /* ── 안 낸 글(이슈 #20145 판단 40) ── 여기서 따로 적지 않는다(이슈 #20683). 기록 칸의 글은 폼의 `data-draft`(web/keep.js), 고른 결정 보기와 글과
     파일은 결정의 초안(web/decpanel.js → `esqDecSend.draft`)이 이 기기에 남긴다. 그래서 닫기·Esc·다른 행의 판 옮기기·들어가기·거르기가 묻지 않고
     지나간다. 여기 몫은 판을 끼운 뒤 되살리라고 이르는 것과 「기록 쓰기」 줄의 「쓰던 글 있음」이다 */
  function ssGet(k){ try { return JSON.parse(window.sessionStorage.getItem(k) || 'null'); } catch (x) { return null; } }
  function ssSet(k, v){
    try { if (v) window.sessionStorage.setItem(k, JSON.stringify(v)); else window.sessionStorage.removeItem(k); } catch (x) { /* 막힌 저장소 — 이 쪽에서만 산다 */ }
  }
  function each(box, sel, f){ Array.prototype.forEach.call(box.querySelectorAll(sel), f); }
  function drafted(box){
    var ta = box.querySelector('[data-pl=log] textarea'), s = box.querySelector('[data-pl=log] > summary'), m = s && s.querySelector('[data-wf-draft]'),
        on = !!ta && !!ta.value.trim();
    if (on && s && !m) s.querySelector('.g').insertAdjacentHTML('afterend', '<small data-wf-draft>쓰던 글 있음</small>');
    else if (!on && m) m.remove();
  }
  /* 이 이슈 앞의 화면이 탭에 둔 기록 글(`wd:pd:<이슈>` 의 `log`)을 기기의 초안으로 한 번 옮긴다. 기기에 다른 글이 이미 있으면 덮지 않고 탭에
     그대로 둔다 — 그 글이 받아지거나 비워진 뒤 판을 열 때 옮긴다 */
  function carry(box){
    var K = window.wdKeep, f = box.querySelector('[data-pl=log] form[data-draft^="issue-log:"]'), n = f && f.getAttribute('data-draft'),
        k = n && 'wd:pd:' + n.slice(10), o = k && ssGet(k), e, t;
    if (!k) return;
    t = o && typeof o.log === 'string' && o.log.trim() ? o.log : '';
    if (t) {
      if (!K.get(n)) K.set(n, {text: t});
      e = K.get(n);
      if (!e || !e.v || e.v.text !== t) return;
    }
    ssSet(k, null);
  }
  function redraft(box){
    if (!box) return;
    if (window.wdKeep) { carry(box); window.wdKeep.restore(box); }
    drafted(box);
  }
  document.addEventListener('input', function(e){
    var b = e.target.closest && e.target.closest('[data-pane=detail] [data-panel]');
    if (b) drafted(b);
  });

  /* 갈지 않고 둔 패널의 결정 판 가운데 새로 받은 패널 조각(t)에 없는 것 — 그 사이 다른 곳에서 답했다(#2280 판단 85, 지금 쪽은
     rowpanel.js `gone`). 판 위에 「이미 답했다 — 다른 곳에서」 한 줄을 얹고 그 판의 주 단추를 잠근다(decpanel.js 가 잠금을 지킨다 —
     `handle_answer` 는 열린 결정인지 보지 않아 보내면 답한 결정을 고쳐 답한다). 고른 표지(data-dirty)는 떼어 다음 갱신이 패널을
     갈게 한다 */
  /* 받은 글이 성한 패널 조각인가 — 뿌리가 data-panel 을 달았고 실패 표식(`data-fail`, `flow_view._panel_fail` — 조회 실패도 200 으로
     온다)이 없다. 응답 코드(2xx)는 부르는 쪽이 본다 */
  function okPanel(t){
    var m = /^\s*<div\b[^>]*\sdata-panel="[^"]*"[^>]*>/.exec(String(t));
    return !!m && !/\sdata-fail[\s>]/.test(m[0]);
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
    var l = list(), wait = why && l && l.querySelector('[data-wf-busy]');
    if (wait) wait.remove();                               /* 못 받았다 — 거르기 칸의 「받는 중」 줄을 걷는다 */
    if (why && l) {
      if (!stale) {
        stale = el('div', 'alert lst-stale');
        stale.setAttribute('role', 'alert');
        var head = el('p', 'lst-stale-h'), ic = el('span', 'msr', 'report_problem'), btn = el('button', 'btn'), bic = el('span', 'msr', 'refresh');
        ic.setAttribute('aria-hidden', 'true');
        bic.setAttribute('aria-hidden', 'true');
        btn.appendChild(bic); btn.appendChild(document.createTextNode('다시 받기'));      /* 못 받은 목록의 다음 동작 — 아이콘+글자(1-8) */
        btn.setAttribute('data-keep-label', 'next');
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
    var t0 = Date.now();
    return fetch(url, {credentials: 'same-origin'}).then(function(res){
      if (!res.ok) throw new Error(res.status);
      return res.text();
    }).then(function(h){
      var t = document.createElement('template'), n;
      t.innerHTML = h;
      n = t.content.firstElementChild;
      if (n) n.__asked = t0;                              /* 청한 때(`load` 와 같다) */
      return n;
    });
  }
  /* 조각 주소의 쿼리 — 거르기 칸의 글(`q`)과 지금 탭(`t`, 목록 뿌리의 서버가 그린 `data-tab`). 작업 탭이고 칸이 없거나 비면 빈 글이라
     주소는 종전 그대로다. 탭을 안 실으면 `?t=mine` 쪽이 30초 갱신이나 거르기 첫 글자에 작업 탭으로 돌아간다(이슈 #20145 판 3,
     #20152 판 1). 지금 주소의 잠시 보기 `repo=` 도 잇는다 — 안 이으면 잠시 본 범위가 30초 뒤 기억한 범위로 돌아간다. 「내 요청」 칩
     (`asked=1`, 이슈 #20525 판 2)도 주소에만 있어 같다. q: 칸의 글 대신 실을 글(번호 주소 꼴이 칸에 있을 때 거르기 칸이 빈 글을 준다) */
  function fq(q){
    var f = document.querySelector('[data-wd-filter]'), v = typeof q === 'string' ? q : f ? f.value.trim() : '', l = list(), p = [],
        t = l ? l.getAttribute('data-tab') : '', rp = /[?&]repo=([^&#]*)/.exec(location.search || '');
    if (v) p.push('q=' + encodeURIComponent(v));
    if (t === 'mine' || t === 'done') p.push('t=' + t);
    if (rp && rp[1]) p.push('repo=' + rp[1]);            /* 잠시 보기(이슈 #20179 판 4) — 주소의 글 그대로. 기억한 범위는 쿠키가 싣는다 */
    if (/[?&]asked=1(?:&|$)/.test(location.search || '')) p.push('asked=1');
    if ((rp = /[?&]pc=([^&#]+)/.exec(location.search || ''))) p.push('pc=' + rp[1]);            /* 끊긴 PC 의 이슈(이슈 #20676) — 띠와 거른 목록이 30초 뒤에도 남는다 */
    return p.length ? '?' + p.join('&') : '';
  }
  /* 「내가 할 일」 탭 옆의 「오늘 n」(서버 `flow_view.tab_num` 과 같은 꼴) — 받은 목록 뿌리의 `data-tabcount`({"mine":[수, 문제 수], …}, 거르기 전 전체 셈)로
     다시 짓는다. 0 이면 칸이 없다. 앞 낱말은 탭 줄의 `data-todayword` 이고 폰은 CSS 가 숨긴다. 다른 탭에는 수가 없다(이슈 #20762) */
  function tabNums(node){
    var a = document.querySelector('a[data-wtab=mine]'), old = a && a.querySelector('[data-tn]'), n = 0;
    if (!a) return;
    try { n = +JSON.parse(node.getAttribute('data-tabcount')).mine[0] || 0; } catch (e) { return; }
    if (old) old.remove();
    if (n) a.insertAdjacentHTML('beforeend', '<span class="wf-tn" data-tn><span class="wf-tnw">'
      + esc(a.parentNode.getAttribute('data-todayword') || '') + '</span>' + n + '</span>');
    tabsFit();       /* 수 칸이 바뀌면 탭 폭이 바뀐다 */
  }
  /* 탭 줄 맞춤(이슈 #20485 5-3) — 좁은 폭에서는 탭 줄이 줄 안에서 옆으로 밀린다. 켜진 탭이 안 보이면 가운데로 옮기고, 더 밀 수 있는 쪽 끝을
     `data-ov`(`l`·`r`·`lr`)로 알려 CSS 가 흐리게 한다. `skyline.js` 가 같은 식을 쓴다 */
  var tabsMoved=false;      /* 사람이 줄을 밀었으면 다시 켜진 탭으로 되돌리지 않는다(수 칸이 갱신될 때마다 부르므로) */
  function tabsFit(){
    var n=document.querySelector('nav[data-viewbar=issues]');
    if(!n)return;
    var s=n.querySelector('a[aria-selected=true]');
    if(s&&!tabsMoved&&n.scrollWidth>n.clientWidth){
      var nr=n.getBoundingClientRect(),sr=s.getBoundingClientRect();
      if(sr.left<nr.left||sr.right>nr.right)n.scrollLeft+=(sr.left+sr.width/2)-(nr.left+nr.width/2);
    }
    tabsMark(n);
  }
  /* 더 밀 수 있는 쪽 끝 표시만 — 사람이 줄을 밀 때(`scroll`)는 켜진 탭으로 되돌리지 않는다 */
  function tabsMark(n){
    var l=n.scrollLeft>1,r=n.scrollLeft+n.clientWidth<n.scrollWidth-1;
    if(l||r)n.setAttribute('data-ov',(l?'l':'')+(r?'r':''));else n.removeAttribute('data-ov');
  }
  (function(){
    var n=document.querySelector('nav[data-viewbar=issues]');
    if(!n)return;
    n.addEventListener('scroll',function(){tabsMark(n);},{passive:true});
    ['wheel','touchstart','pointerdown'].forEach(function(t){n.addEventListener(t,function(){tabsMoved=true;},{passive:true});});
    window.addEventListener('resize',function(){tabsMoved=false;tabsFit();});
    /* 창 크기는 그대로인데 머리만 좁아지는 때(셸 없는 쪽에서 조수 창이 본문을 민다, 이슈 #20906) — 머리 폭이 바뀌면 창 크기가 바뀐 것과 같이 다시 맞춘다.
       탭 줄이 아니라 머리를 잰다: 탭 줄은 수 칸이 바뀔 때도 폭이 바뀌어, 사람이 밀어 둔 줄이 되돌아간다 */
    if(window.ResizeObserver){
      var wide=n.parentNode.clientWidth;
      new ResizeObserver(function(){
        var w=n.parentNode.clientWidth;
        if(w!==wide){wide=w;tabsMoved=false;tabsFit();}
      }).observe(n.parentNode);
    }
    tabsFit();
    if(document.fonts&&document.fonts.ready)document.fonts.ready.then(tabsFit);
  })();
  /* 탭 위 ← → (판단 30 — 새 키를 안 만든다) — 포커스를 옆 탭으로 옮기고, 끝에서는 멈춘 채 키를 먹는다. Enter 는 링크 그대로 연다.
     포커스가 탭 밖이면 손대지 않는다 — 본문의 ← → 는 키 층(keys.js)의 보기 바꾸기다. 이 파일이 키 층보다 먼저 받는다 */
  document.addEventListener('keydown', function(e){
    if ((e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') || e.defaultPrevented || e.isComposing
        || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    var a = document.activeElement, t = a && a.closest ? a.closest('nav[data-viewbar=issues]>a[role=tab]') : null;
    if (!t) return;
    var ts = Array.prototype.slice.call(t.parentNode.querySelectorAll('a[role=tab]')),
        j = ts.indexOf(t) + (e.key === 'ArrowRight' ? 1 : -1);
    e.preventDefault();
    if (j >= 0 && j < ts.length) ts[j].focus();
  });
  /* ⋯ 의 「안 정함 n · 어긋남 m」(이슈 #20179 판 5 작업 2) — 목록 뿌리의 `data-unpicked`·`data-mis` 로 글을 갈고 둘 다 0 이면 숨긴다(링크는 서버가
     숨은 채로도 세워 둔다 — 수가 생기면 켠다). 앞 낱말(「전체」)은 링크의 `data-unl`. 한 수라도 못 센 조각(속성 없음)이면 그대로 둔다. 링크가
     없는 화면(폰 머리, 「안 정함」을 보는 중)은 아무 일도 안 한다 */
  function unlink(node){
    var a = document.querySelector('a[data-unl]'), t = a && a.querySelector('[data-unl-t]'),
        n = node.getAttribute('data-unpicked'), m = node.getAttribute('data-mis');
    if (!t || n === null || m === null) return;
    n = +n || 0; m = +m || 0;
    t.textContent = (a.getAttribute('data-unl') || '') + '안 정함 ' + n.toLocaleString('en-US') + (m ? ' · 어긋남 ' + m.toLocaleString('en-US') : '');
    a.hidden = !n && !m;
  }
  var lseq = 0;
  /* 손이 목록에서 막 움직였으면(1초) 멈출 때까지 목록 갈기를 미룬다(판단 33). 길어도 5초 — 미루기 시작한 때부터 세어, 그새 더 새 요청이
     나가도 다시 5초를 벌지 않는다. 미루기 시작한 때(h.at)는 받는 쪽마다 따로 둔다 */
  var moved = 0, lh = {at: 0};
  ['pointermove', 'touchmove'].forEach(function(n){
    document.addEventListener(n, function(e){ if (inList(e.target)) moved = Date.now(); }, {capture: true, passive: true});
  });
  function still(h){
    if (!h.at) h.at = Date.now();
    return new Promise(function(done){
      (function look(){
        if (Date.now() - moved >= 1000 || Date.now() - h.at >= 5000) done();
        else setTimeout(look, 100);
      })();
    });
  }
  /* force: 거르기 칸이 부른 받기 — 목록 안 접이·행 메뉴가 열려 있어도 목록을 바꾼다(안 바꾸면 치는 글이 아무 일도 안 하고
     Enter 가 걸러지기 전 목록에서 고른다, 이슈 #2344 리뷰). 패널은 다시 받지 않는다 — 안 낸 글(dirty)을 지킬 일도 없다 */
  /* 약속은 갈았으면 참, 받지 못했으면(경고 줄이 선다) 거짓, 더 새 받기에 밀렸거나 바빠 미뤘으면 'later' 다 — 보는 저장소를 바꾼 뒤
     받기가 실패하면 앞 범위로 되돌리는 web/scope.js 가 읽는다(이슈 #20179 판 4 작업 7). 미룬 것은 실패도 성공도 아니다 */
  /* t: 제 쓰기 표(`ticket`) — 받은 조각을 돌려주고 푼다. 더 새 받기에 밀렸으면 그 받기가 이 조각보다 새 목록을 세우니 이 조각의 번호로 돌려주고,
     바빠 못 갈았거나 못 받았으면 표만 푼다(미룬 변경은 줄로 간다) */
  /* owed: 강제 받기가 아직 목록을 못 갈았다 — 그새 앞지른 보통 받기가 바쁘다고 물러서면 칩·글과 목록이 어긋난 채 남으니 그 받기가 대신 간다.
     newest: 가장 새 받기의 약속(`latest`) */
  var owed = false, newest = null;
  /* poll: 살피는 받기(30초 갱신, 밀려온 변경, 세션 목록 재조회) — 먼저 떠난 받기를 밀어내지 않는다(이슈 #20706). 밀어내면 목록을 짓는 데 몇 초
     걸리는 동안 사람이 기다리던 새 답을 버려 두 배 늦고, 변경이 이어지면 받기보다 자주 떠나는 살피기에 밀려 목록이 멈춘다. 그 밖(쓰기 뒤, 거르기 칸)은
     `floor` 를 올려 먼저 떠난 답(저장 전 차례, 앞 글의 목록)을 버린다. shown: 세운 답의 번호 — 늦게 온 옛 답은 버린다 */
  var floor = 0, shown = 0;
  function refreshList(force, kept, t, q, poll){
    if (force) owed = true;
    return (newest = pullList(force, kept, t, q, poll));
  }
  function pullList(force, kept, t, q, poll){
    var n = ++lseq;
    if (!poll) floor = n;
    return frag('/issues/flow' + fq(q)).then(function(node){
      return force ? node : still(lh).then(function(){ return node; });
    }).then(function(node){
      var ok = !!node && node.matches('[data-pane=list]');
      if (n < floor || n < shown || (!ok && n !== lseq)) { adopt(t, ok ? node : null); return 'later'; }   /* 그 사이 더 새 요청이 나갔다(치는 중) — 그 받기가 간다 */
      if (n === lseq) lh.at = 0;                             /* 뒤 받기가 손을 기다리는 중이면 그 시계는 둔다 */
      if (!force && !owed && busy()) { adopt(t, null); return 'later'; }        /* 받는 사이 글을 쓰기 시작했다 */
      owed = false;
      if (!ok) { adopt(t, null); setStale(nodeWhy(node)); return false; }
      /* 글을 지운 뒤에 온 앞 글의 목록이다(이슈 #20685) — 되돌린 목록을 둔다. 거르기 칸이 곧 거르지 않은 목록을 받는다 */
      if (window._wfindKeep && !window._wfindKeep(list(), node)) { owed = force || owed; adopt(t, null); return 'later'; }
      var old = list(), fk = window._focusKeep && window._focusKeep.key(old), rk = openKeys(), an = anchorOf(old);
      /* 표식 없던 목록에 표식이 새로 왔다 — 쓰기가 세션 목록 캐시를 비웠다(이슈 #20314). 5초 재조회 여섯 번을 이 일로 새로 센다 —
         안 세면 한 화면에서 여섯 번째 쓰기부터 재조회가 안 돌아 옛 세션 칸이 30초 갱신까지 남는다 */
      if (!old.querySelector('[data-pending]') && node.querySelector('[data-pending]')) chased = 0;
      old._gotAt = gotAt;
      shown = n;
      old.replaceWith(node);
      relRestore(rk);
      if (window._foldMem) window._foldMem.apply(node);    /* 이 기기의 기억 — 새로 들어온 행도 모두 펼친 채면 펴진다. 펼친 자리를 거르기보다 먼저 편다 — 거르기가 숨긴 부모의 자리는 거르기가 숨긴다 */
      colAria(node);
      window._wfFolds(node);                                 /* 묶음 접이의 그 기기 기억 — 서버가 편 채 그린 접이(거르는 중)는 안 건드린다 */
      /* 받는 사이 글이 더 바뀌었을 수 있다(거르기 모듈은 그때 apply 를 건너뛴다) — 새 뿌리에 지금 글로 화면 거르기를 다시 건다.
         안 걸면 앞 글의 「번호가 같은 이슈」·「다른 탭에서 n」·「조수·기술지원에서 n」 층이 다음 조각까지 남는다 */
      if (window._wfindApply) window._wfindApply();
      /* 「내가 할 일」 탭(web/minememo.js, 이슈 #20152 판 1) — 편 구획·편 행·쓰던 글을 새 뿌리에 다시 건다 */
      if (window._mineApply) window._mineApply(node);
      eatTo = Date.now() + EAT_MS;
      reSel(node);
      if (fk) window._focusKeep.restore(node, fk);
      if (fk) colFocus(node);
      setSub(node.getAttribute('data-sub'));
      tabNums(node);
      unlink(node);
      gotAt = hm(new Date());
      setStale('');
      keepAnchor(an);                                      /* 머리 줄·경고 줄까지 바뀐 뒤에 잰다 */
      if (force) follow();
      /* 목록을 갈았다 — 보는 저장소의 미룸 줄(web/scope.js)이 이것을 보고 걷힌다 */
      try { document.dispatchEvent(new CustomEvent('wf:swapped')); } catch (e) {}
      /* 패널도 새로 받는다 — 그 안에 포커스가 있거나 안 낸 글이 있으면 받기만 하고 갈지 않는다(load 의 force 검사). 받은
         조각은 결정 판이 그새 답해졌는지 보는 데 쓴다(`gone`). kept: 부른 쪽이 패널을 이미 다시 받았다 */
      var s2 = selRow();
      if (!force && !kept && s2) load(s2, null, true);
      chase();
      adopt(t, node);
      return true;
    }).catch(function(e){
      adopt(t, null);
      if (n !== lseq) return 'later';                        /* 뒤 받기가 아직 온다 — 알릴 것은 그 받기가 알린다 */
      lh.at = 0; setStale(errWhy(e)); owed = false; return false;
    });
  }
  /* 판을 부른 행이 한 번 빠졌다 돌아와도 다시 고른 행이다 */
  function reSel(node){
    if (!cur) return;
    var twin = null, other = null, k;
    node.querySelectorAll('[data-key]').forEach(function(x){
      k = x.getAttribute('data-key');
      if (!twin && k === cur) twin = x;
      if (!other && same(k, cur)) other = x;
    });
    if (!twin && other) {                                  /* 같은 이슈가 다른 묶음의 줄로 남았다 — 판은 그 줄을 따라간다 */
      twin = other; k = twin.getAttribute('data-key');
      if (loaded === cur) loaded = k;
      cur = k;
    }
    if (twin) twin.classList.add('sel');
    left(!twin);
  }
  /* 거르기 칸이 글을 지워 거르기 전 목록을 되돌렸다(issuefind.js `unfilter`, 이슈 #20685) — 떼어 둔 사이 바뀐 이 기기의 기억과 고른 행만 다시
     입힌다. 탭 수와 부제는 거르기와 상관없는 새 값이라 그대로 둔다. 못 받았을 때의 경고는 이 목록을 받은 때를 말한다 */
  window._wfSeat = function(node){
    node.querySelectorAll('.sel').forEach(function(x){ x.classList.remove('sel'); });
    if (window._foldMem) window._foldMem.apply(node);
    if (window._mineApply) window._mineApply(node);
    colAria(node);
    reSel(node);
    gotAt = node._gotAt || gotAt;
    try { document.dispatchEvent(new CustomEvent('wf:swapped')); } catch (e) {}
  };
  /* 목록을 못 갈았는데 앞지른 받기가 있으면 그 받기까지 기다린다 — 거르기 칸의 받기는 목록이 정말 갈렸는지(아니면 못 받았는지)를 알아야 한다 */
  function latest(p){
    return p.then(function(r){ return r !== true && newest !== p ? latest(newest) : r; });
  }
  /* 결정 판(web/decpanel.js)에서 낸 답이 받아졌거나 거절됐다(이슈 #2344 판 4, #2280 판단 83) — root 는 그 판의 뿌리
     (`[data-dp-root]`). 패널이 아직 그 판을 품고 있으면 고른 행의 패널을 다시 받는다 — 그 판 안의 글·고른 보기는 답으로 나갔으니
     빼고 재지만(dirty(root)), 판 밖 작성칸에 쓰던 글이 있거나 판 밖 칸에 포커스가 있으면 패널을 갈지 않고 받기만 해서 답한 판만
     「이미 답했다」로 잠근다(load force → held → gone). 목록 조각도 새로 받는다(행의 차례·꼬리가 바뀐다). 폰 시트에서 낸 답은
     패널이 없어 목록만 */
  window._wfAnswered = function(root){
    var r = selRow(), mine = !!root && pane().contains(root) && !!r;
    if (mine) {
      var a = document.activeElement;
      if (dirty(root) || (pane().contains(a) && !root.contains(a))) load(r, null, true);
      else { loaded = ''; load(r); }
    }
    refreshList(false, mine);
  };
  /* 세션 목록을 아직 못 모았다(서버 첫 기동 — 목록 안 `[data-pending]` 알림, 또는 상태 바꾸기 뒤 옛 세션 칸을 낸 숨은 표식 —
     `sessionlist.KEPT`, 이슈 #20314): 30초를 기다리지 않고 5초 뒤 다시 받는다. 조립은 서버가 백그라운드로 하고 있다.
     여섯 번(30초)까지만 — 그 뒤는 평소 30초 갱신이 맡는다. 표식이 새로 올 때마다 다시 센다(refreshList). */
  var chased = 0;
  function chase(){
    var l = list();
    if (!l || !l.querySelector('[data-pending]') || chased >= 6) return;
    chased++;
    setTimeout(function(){ if (!busy()) refreshList(false, false, null, null, true); else chase(); }, 5000);
  }
  /* 거르기가 판을 연 행을 뺐다(이슈 #20145 판단 41) — 그 행이 목록에 없거나 거르기가 숨겼으면(`[hidden]` 안) 판을 닫는다. 다른 행의 판을
     열지 않는다. 안 낸 글은 그 탭에 적혀 있어(`keep`) 닫아도 잃지 않는다. 부르는 곳은 둘이다 — 거르기 칸의 받기(refreshList force)와 화면
     거르기(issuefind.js localFilter, `window._wfFollow`). */
  function follow(){
    var r = selRow();
    if (cur && (!r || r.closest('[hidden]'))) close(false);
  }
  window._wfFollow = follow;
  /* 갱신으로 판을 연 행이 빠졌다(판단 41) — 판은 두고(남이 한 일로 읽던 것이 사라지지 않게) 머리에 한 줄을 세운다. 돌아오면 걷는다 */
  function left(on){
    var p = pane(), x = p.querySelector('[data-wf-close]'), h = x && x.parentNode, m = p.querySelector('[data-wf-left]');      /* 머리 = 닫기 단추의 줄 */
    if (on && h && !m) h.insertAdjacentHTML('afterend', '<p class="wf-left" data-wf-left role="status">목록에서 빠졌다</p>');
    else if (!on && m) m.remove();
  }
  /* 예약 창(web/resv.js)이나 진단(web/diag.js)에서 한 일 — 목록을 다시 받는다. 판에 그 이슈의 진단이 서 있으면 한 일과 「취소」는 그 안에 서니
     알림을 띄우지 않는다. 판도 새로 받되, 취소를 기다리거나 거절당한 판은 그대로 둔다 */
  document.addEventListener('wd:diag', function(e){
    e.preventDefault();
    var d = e.detail, r = selRow(), told = document.querySelector('[data-dg="' + d.iid + '"]'), had = pane().contains(document.activeElement);
    /* 다시 챙길 날(web/recheck.js)은 제 알림 막대(되돌리기)를 세운다 — 여기서 알리면 그 막대를 덮는다 */
    if (!told && !d.quiet && window.wdFresh && window.wdFresh.toast) window.wdFresh.toast('#' + d.iid + ' ' + d.said);
    if (r && d.ok && !d.undo) load(r, had ? function(){
      if (!pane().contains(document.activeElement)) focusIn(pane().querySelector('[data-dg]') || pane().querySelector('[data-nav-item]') || pane());
    } : null, 'hard');
    refreshList(false, true);
  });
  window._wfRefresh = function(q){ return latest(refreshList(true, false, null, q)); };
  /* 고정 차례 저장이 끝났다(web/pinsort.js) — 바쁨을 지키는 보통 받기를 새로 건다. 새 받기가 `lseq` 를 올려, 저장 전에 나가 저장 뒤에 닿는
     받기(옮기기 전·중간 차례)를 버린다 — 안 버리면 이어 친 Alt+↑↓ 뒤 그 늦은 응답이 `dnd` 가 떨어진 화면을 옛 차례로 덮는다(이슈 #20361 라이브 하네스) */
  window._wfRefreshSoft = function(){ return refreshList(); };
  /* 판 밖 스크립트가 판의 이슈를 바꿨다(「내가 할 일」 옮기기, web/minememo.js `_mineMove`) — 판이 그 행 것이면 판에서 한 일처럼 목록과 판을
     다시 받는다(`stay` — 판 안에 포커스가 있어도 간다). 아니면 false 이고 부른 쪽이 목록만 다시 받는다 */
  window._wfStay = function(key){ return cur && same(cur, key) ? stay(key) : false; };
  /* 미는 변경·뒤로가기·탭 복귀(이슈 #20004, 셸의 web/fresh.js) — reload 대신 30초 갱신과 같은 길로 제자리에서 받는다. 판을 연
     행은 주소에 없어 reload 하면 판이 닫힌다. 비강제면 받는 사이 바빠졌을 때 갈지 않고, 패널도 다시 받되 안 낸 글은
     지킨다. 강제(`forced` — 사람이 누른 받기, 보는 저장소를 바꾼 뒤의 받기 web/scope.js)면 거르기 칸의 받기처럼 열린 접이·행 메뉴가 있어도
     목록을 간다(안 그러면 범위 이름만 바뀌고 목록은 옛 범위로 남는다, 이슈 #20179 판 4 리뷰). 셸 번들이 이 파일 뒤에 실리니 이름 공간을
     지우지 않고 잇는다 */
  (window.wdFresh = window.wdFresh || {}).refresh = function(w, forced){
    if (w === 'scope' && window._wfindDrop) window._wfindDrop();      /* 보는 저장소가 바뀐다 — 거르기 칸이 든 앞 범위의 목록을 버린다 */
    return refreshList(!!forced, false, null, null, !!w && !forced);      /* 까닭(w) 없이 부른 받기는 제 쓰기 뒤의 받기다(web/minememo.js) */
  };

  /* 「못 읽었다 · 다시 읽기」(`[data-reread]`, 처리 중 머리) — 쪽을 새로 열지 않고 목록만 다시 받는다 */
  document.addEventListener('click', function(e){
    var a = e.target && e.target.closest ? e.target.closest('a[data-reread]') : null;
    if (!a || !inList(a) || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    refreshList(true);
  });

  setInterval(function(){
    if (document.visibilityState !== 'visible') return;
    if (!busy()) refreshList(false, false, null, null, true);
  }, 30000);

  /* 폰 판정으로 넘어가면 판을 닫는다 — 거기는 시트다 */
  PHONE.addEventListener('change', function(){ if (PHONE.matches) close(false); });
  /* 주소 해시 `#sel=issue-<번호>` 가 가리키는 행(이슈 #1181 리뷰) — 화면 마킹이 패널 안 자리를 찍을 때 싣는다. 새로 연
     화면(세션의 capture shot, 서버 캡처)이 그 이슈의 판을 연 채 서게 한다. 그 밖에는 닫힌 채 연다. 접이 안에 숨은 행도 받는다.
     쿼리가 아니라 해시다 — `q` 말고 다른 쿼리가 붙은 `/issues` 는 서버가 흐름 화면이 아니라 옛 주소 표로 302 한다. */
  function wanted(){
    var m = /^#sel=(issue-\d+)$/.exec(location.hash || ''), l = list();
    return m && l ? rowOf(l.querySelector('[data-key="' + m[1] + '"]')) : null;
  }
  /* 폰 길게 누름 → 동작 시트(#2280 판단 41, 이슈 #2344 판 4) — 공통 밀기 엔진의 상세 시트(web/swipe.js `detail`)에 흐름 행
     (`[data-lp]` — 서버 `flow_view._sheet`)을 알린다. 엔진은 폰 판정(`(max-width:1179px) and (pointer:coarse)`)에서만 손짓을
     받는다. 행 본문이 링크라 탭은 링크대로 이슈 상세고(엔진은 링크 위 탭을 건너뛴다), 500ms 길게 누르면 시트다. 시트는 행의 숨은
     덩이(`.rp-info` — 세션 줄·열린 결정·진단 자리, `.rp-acts` — 판과 같은 줄과 채운 단추)의 복제이고, 줄을 누르면 엔진이 행의 원래 단추·링크를 누른다(결정 판 주 단추는 decpanel.js 가 받아 10초 유예로 보낸다). 30초
     갱신이 목록을 갈아도 시트와 그 안 고른 보기는 그대로다 — 시트는 목록 밖이고 엔진이 `data-key` 로 새 행을 다시 찾는다(판단 85).
     데스크톱 오른쪽 판(web/rowpanel.js)은 이 화면에 싣지 않는다. 엔진(SWIPE_JS)이 이 스크립트 뒤에 실리므로 문서를 다 읽은 뒤 알린다 */
  var sbox = null, sid = '';                                /* 열린 시트의 몸, 그 행의 이슈 번호(닫힌 뒤에도 마지막 것 — 줄을 누르면 시트가 먼저 닫힌다) */
  function sheetOpen(s, row){
    sbox = s.querySelector('.sd-body');
    sid = iidOf(row);                                       /* 자식 행 시트는 그 이슈(`data-panel-iid`) */
    if (sbox.querySelector('.sd-foot [data-dp-go]')) sbox.setAttribute('data-pri', 'answer');
    diag(sbox);
    unseenLine(sbox, sid);
  }
  /* 시트는 내려가는 동안 보이므로 그 뒤에 진단을 뗀다 — 남으면 같은 id 의 폼이 둘이 되고 고른 칸이 화면 신선도(web/fresh.js)를 붙든다 */
  function sheetClose(){
    var b = sbox, d = b && b.querySelector('[data-wf-diag] [data-dg]');
    sbox = null;
    if (!d) return;
    d.removeAttribute('data-dg');
    setTimeout(function(){
      Array.prototype.forEach.call(b.querySelectorAll('[data-wf-diag], [data-dg-foot]'), function(x){ x.remove(); });
    }, 350);
  }
  function sheet(){
    var S = window.esqSwipe;
    /* 시트 머리에 행 꼬리(`[data-lp-m]`)를 복제하지 않는다 — 같은 값은 덧줄 맨 앞 값 표(flow_view.value_table)가 줄 제한 없이 싣는다(이슈 #20284 S4) */
    if (S && S.detail) S.detail('[data-pane=list]', '[data-lp][data-key]', {title: '[data-lp-t]',
      extra: '.rp-info', acts: '', menu: '.rp-acts > *', primary: '[data-rp-primary]', lines: true, group: 'section',
      key: 'data-key', full: '[data-rp-full]', open: sheetOpen, close: sheetClose,
      /* 「내가 할 일」 탭(이슈 #20152 r2 판단 16·35) — 길게 눌러 든다(web/minedrag.js `_mineLift`). 그 탭의 판 안 행만, 다른 탭은 시트 그대로 */
      lift: function(r, pid, x, y){ return !!(window._mineLift && r.closest('[data-mine-board]') && window._mineLift(r, pid, x, y)); }});
  }
  function init(){
    if (!cur) load(wanted());
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function(){ sheet(); setTimeout(init, 0); });
  else setTimeout(function(){ sheet(); init(); }, 0);
  chase();
})();
