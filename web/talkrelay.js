(function(){
  /* 새 세션으로 넘어가기(이슈 #20300) — 대화 면의 확인 칸·여는 길·단계 동안 돌려놓기·강제 이음매 인계문. `talkview` 페이지가 `TALKMENU_JS`
     뒤, `TALKSCHED_JS` 앞에 인라인으로 싣는다. 이 앞부분은 DOM·타이머를 모르는 순수 판단이고 `window.WDTalkRelay` 로 내놓는다(시험:
     tests/test_talkrelay_js.py). 서버 계약은 `forcerelay.handle_post`(POST `…/relay-now`, 202 / 409 code)·`preview`(GET
     `…/relay-now/preview`)·`brief_of`(GET `…/relay-now/brief?sid8=`). 정본: specs/2026-12-11-20253-pan3-mockups/decisions.md 판단 1~13·
     33~36 과 같은 폴더 proto.html 의 `confirmHtml`. 글자는 시안과 같다. */
  var STARTED = '그새 세션이 일을 시작했다 — 끊기는 일 줄을 더했다';
  var RESTED = '그새 세션이 쉬기 시작했다 — 끊기는 일 줄을 걷었다';
  var ALREADY = '이미 넘기는 중이다';
  var LOST = '관제소에 닿지 않았다';
  var PV_FAIL = '인계문 미리 보기를 못 받았다';
  var KEEP_BUSY = '쓴 글은 글 칸에 돌려놓지 못했다 — 글 칸에 다른 글이 있다';
  var FOLD = '접기';

  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  /* 아이콘은 `icon('…')` 리터럴로 쓴다 — 아이콘 폰트 재생성 걷기(`icon_scan`)가 이 이름을 보고 subset 에 넣는다 */
  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function num(n){ return String(n | 0).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
  function known(v){ return v !== null && v !== undefined; }

  /* 확인 칸(시안 `confirmHtml`) — st = {n(끌 회차), busy, tool(끊기는 것의 이름), since(HH:MM), sec(조수), dirty(커밋 안 한 파일 수 —
     모르면 null), box(API 세션이면 가져온 브랜치의 앞부분, 아니면 빈 글), cwd, model(새 회차 모델 라벨), textLen(글 칸의 글자 수), pv(미리 보기 응답 | null 받는 중 | false 못 받음), detOpen,
     fullOpen, moved(그새 바뀜 줄), err(붉은 줄), going(보내는 중 — 확인 단추를 쉰다)}. 첫 초점이 될 [취소]가 확인 단추 앞이다(판단 5) */
  function confirmHtml(st){
    st = st || {};
    var n = st.n | 0, m = n + 1, pv = st.pv, li = [];
    if (st.busy) li.push('<li class="loss">' + icon('warning') + '<span>하던 일이 결과 없이 끊긴다' + (st.tool ? ' — ' + esc(st.tool) : '')
      + (st.since ? ' <span class="dim">· ' + n + '회차는 ' + esc(st.since) + '부터 일하는 중</span>' : '') + '</span></li>');
    li.push('<li><span>' + (st.sec ? '원장(조수 이슈 본문 표)은 관제소가 접어 ' + m + '회차 발사문에 싣는다. 조수에게 묻지 않는다.'
      : '인계문은 관제소가 기록으로 짓는다. ' + n + '회차에게 묻지 않는다.') + '</span></li>');
    /* 미리 보기를 못 받았으면(pv === false) 「…」 자리표시를 남기지 않는다 — 수를 뺀 꼴, 모델 줄은 없다 */
    if (!st.sec && st.box) li.push('<li><span>옛 세션이 커밋한 것은 원래 저장소의 ' + esc(st.box) + '… 브랜치에 있다. 커밋 안 한 것은 옛 상자에만 남아 '
      + m + '회차가 잇지 못한다</span></li>');      /* API 구동기의 세션(이슈 #20643) — 원래 저장소의 고친 파일은 이 세션의 것이 아니다 */
    else if (!st.sec) li.push('<li><span>커밋 안 한 파일' + (known(st.dirty) ? ' ' + (st.dirty | 0) + '개는' : pv === false ? '은' : ' …개는')
      + ' 작업 폴더에 그대로 남아 ' + m + '회차가 잇는다' + (st.cwd ? ' <span class="dim">' + esc(st.cwd) + '</span>' : '') + '</span></li>');
    li.push('<li><span>' + (st.textLen > 0 ? '쓴 글 ' + num(st.textLen) + '자는 ' + m + '회차의 첫 글로 간다.'
      : '글 칸에 쓰면 ' + m + '회차의 첫 글로 간다. 비워 두면 인계문만.') + '</span></li>');
    if (st.model || pv !== false)
      li.push('<li><span>' + m + '회차는 ' + esc(st.model || '…') + ' 로 뜬다 <span class="dim">— 이 이슈의 발사 옵션</span></span></li>');
    var det = '';
    if (!st.sec && pv === false) det = '<p class="rl-pvx">' + icon('report_problem') + '<span>' + PV_FAIL + '</span></p>';
    else if (!st.sec) {
      det = '<details' + (st.detOpen ? ' open' : '') + ' data-rl="det"><summary>' + icon('expand_more') + '<span>인계문에 드는 것 · 약 '
        + (pv ? num(pv.len) : '…') + '자</span></summary>' + (pv && pv.parts ? table(pv.parts, st.textLen | 0) : '')
        + (!pv ? '' : st.fullOpen ? '<pre class="hand">' + esc(pv.text) + '</pre>'
          : '<button type="button" class="btn ghost sm" data-rl="full">전문 보기</button>') + '</details>';
    }
    /* 그새 바뀜·이미 넘기는 중(판단 35)과 실패는 머리 바로 아래 한 줄 */
    var mv = st.err ? '<div class="cfmv bad" role="alert">' + icon('report_problem') + '<span>' + esc(st.err) + '</span></div>'
      : st.moved ? '<div class="cfmv" role="alert">' + icon('priority_high') + '<span>' + esc(st.moved) + '</span></div>' : '';
    return '<div class="confirm rl-cf" role="alertdialog" aria-labelledby="rl-cf-t" aria-describedby="rl-cf-d">'
      + '<p id="rl-cf-t"><b>' + n + '회차를 끄고 ' + m + '회차를 새로 띄운다</b></p>' + mv + '<ul id="rl-cf-d">' + li.join('') + '</ul>' + det
      + '<div class="acts"><button type="button" class="btn" data-rl="cancel">취소</button>'
      + '<button type="button" class="btn' + (st.busy ? ' risk' : '') + '" data-rl="go"' + (st.going ? ' aria-disabled="true"' : '') + '>'
      + icon('forward') + '새 세션으로 넘어가기</button></div></div>';
  }
  /* 인계문 칸 표(`forcerelay.build_brief` 의 parts — [이름, 설명, 글자 | null]). 글자가 null 인 「새 세션에 줄 말」은 글 칸을 따라 보이기만
     하고 머리의 합(`pv.len`)에 세지 않는다(설계서 3.3 — 같은 글이 두 번 가지 않는다) */
  function table(parts, textLen){
    return '<table><thead><tr><th>드는 것</th><th></th><th class="n">글자</th></tr></thead><tbody>' + parts.map(function(p){
      var d = p[1], len = p[2];
      if (!known(len)) { d = textLen > 0 ? '글 칸의 글' : '없음'; len = textLen; }
      return '<tr><td>' + esc(p[0]) + '</td><td>' + esc(d) + '</td><td class="n">' + (len ? num(len) : '—') + '</td></tr>';
    }).join('') + '</tbody></table>';
  }
  /* 연 때 상태 → 지금 상태의 한 줄(판단 35) — 끊기는 일 줄은 「일하는 중」 여부만 가르므로 그 여부가 바뀔 때만 */
  function movedNote(before, after){
    if (before !== 'busy' && after === 'busy') return STARTED;
    if (before === 'busy' && after && after !== 'busy') return RESTED;
    return '';
  }
  /* `WDTalkMenu.cls` 의 갈래 → 서버 `confirm_state`(busy·idle·wait), 그 밖은 null(넘길 산 세션이 없거나 모른다) */
  function stateOf(c){ return {busy: 'busy', idle: 'idle', wait: 'wait'}[c] || null; }
  function menuDim(n){ return (n | 0) + '회차를 끄고 ' + ((n | 0) + 1) + '회차로'; }
  function sendDim(n){ return '쓴 글은 ' + ((n | 0) + 1) + '회차 첫 글로'; }
  function ph(phase, n){ return phase === 'confirm' ? ((n | 0) + 1) + '회차의 첫 글 — 안 써도 된다' : '다음 회차에 보낼 글'; }
  /* POST 응답 → 할 일. 202 단계로, 409 moved 그 상태로 다시 그림, 409 busy_relay 이미 넘기는 중, 그 밖 붉은 줄 */
  function answer(status, j){
    j = j || {};
    if (status === 202) return {act: 'stage'};
    if (status === 409 && j.code === 'moved') return {act: 'moved', state: j.state};
    if (status === 409 && j.code === 'busy_relay') return {act: 'already', t: ALREADY};
    return {act: 'error', t: j.error || (status ? 'HTTP ' + status : LOST)};
  }
  /* 넘어가기 줄이 서나(판단 2·13) — st = {c(메뉴 갈래), fr(넘기는 중), coord(조정 이슈)} */
  function can(st){ st = st || {}; return !st.coord && !st.fr && !st.term && !!stateOf(st.c); }     /* `term` 사람 터미널에 켜져 있는 세션 — 관제소가 못 끈다(이슈 #20544) */
  /* 끄기 실패·끄기 전 실패의 쓴 글 돌려놓기(판단 6) — fr(조각 `data-fr`), text(글 칸의 글), seen(돌려놓은 relay id), n(글 칸에 든
     파일 수) → 'fill' 글 칸에 돌려놓는다, 'busy' 글 칸이 차 있어 알림 줄만, '' 할 일 없음. 글 칸에 같은 글이 그대로 있고 돌려놓을
     파일이 더 없으면 할 일이 없다(끄기 전 실패는 202 가 아니라 글 칸을 걷지 않았다). 띄우기 실패는 글이 받아 둔 채 다음 세션으로 간다 */
  function keepPlan(fr, text, seen, n){
    if (!fr || fr.st !== 'failed' || (fr.fail !== 'stop' && fr.fail !== 'begin') || !fr.keep || (seen || {})[fr.id]) return '';
    var kn = (fr.keep.files || []).length, t = String(text || '').trim();
    n = n | 0;
    if (!fr.keep.text && !kn) return '';
    if (String(fr.keep.text || '').trim() === t && kn <= n) return '';
    return t || n ? 'busy' : 'fill';
  }

  window.WDTalkRelay = {confirmHtml: confirmHtml, movedNote: movedNote, stateOf: stateOf, menuDim: menuDim, sendDim: sendDim, ph: ph,
                        answer: answer, can: can, keepPlan: keepPlan, bind: bind};

  /* ── 화면에 붙이기 ───────────────────────────────────────────────────────────────────────────────────────────
     대화 면 뿌리(`root.scApi` 가 있는 id `sessionchat` 의 `.talk`)에 한 번(`root.tkRelay`). 여는 길은 둘 — ⋮ 「새 세션으로 넘어가기」
     (`data-act="relay-now"`, 이 아래)와 보내는 때 메뉴 맨 위 줄(`data-lp="relay"`, web/sessionchat.js 가 `open` 을 부른다). 확인 칸
     자리는 끄기 확인 칸과 같은 `.sc-confirmslot`(작성 줄 바로 위)이고 글 칸은 접지 않는다 — 쓴 만큼 줄을 다시 그린다 */
  function q1(el, s){ return el && typeof el.querySelector === 'function' ? el.querySelector(s) : null; }
  function qa(el, s){ return el && typeof el.querySelectorAll === 'function' ? Array.prototype.slice.call(el.querySelectorAll(s)) : []; }
  function z(n){ return (n < 10 ? '0' : '') + n; }
  function hhmm(ms){ var d = new Date(+ms); return isNaN(d.getTime()) ? '' : z(d.getHours()) + ':' + z(d.getMinutes()); }
  function json(r){ return r.text().then(function(t){ var j = null; try { j = JSON.parse(t); } catch (x) { j = null; }
    return {status: r.status, j: j && typeof j === 'object' ? j : {}}; }); }
  var PHONEQ = '(max-width:1179px) and (pointer:coarse),(max-width:767px)';
  function phone(){ try { return !!(window.matchMedia && window.matchMedia(PHONEQ).matches); } catch (x) { return false; } }

  function bind(root){
    if (!root || root.tkRelay || !root.scApi || !root.classList || !root.classList.contains('talk')) return;
    var api = root.scApi, M = window.WDTalkMenu, menu = q1(root, '.tk-menu'), slot = api.confirmSlot ? api.confirmSlot() : null;
    var ta = q1(root, 'textarea[data-wd-compose]'), iid = String(root.dataset.iid || '');
    if (!M || !slot) return;
    var cf = null, pvCtl = null;
    /* `redraw` — 글 칸을 코드로 바꾼 뒤(보낸 것 걷기·고치기 채우기, `input` 이 안 온다) 「쓴 글 n자」 줄을 맞춘다 */
    root.tkRelay = {open: open, close: close, isOpen: function(){ return !!cf; }, focusGo: function(){ focusRl('go'); }, redraw: draw,
                    can: function(){ var s = api.state(); return can({c: M.cls(s), fr: !!s.fr, term: s.term, coord: coord()}); },
                    sendDim: function(){ return sendDim(rounds()); }};
    /* 주소는 뿌리 `data-flow`(접두가 박힌 서버 글 `<접두>/issues/<id>/talk/flow`)에서 짓는다 — `tail` 은 아래 마디(`preview`) */
    function url(tail){ return String(root.dataset.flow || '').replace(/\/talk\/flow$/, '/relay-now') + (tail ? '/' + tail : ''); }
    function coord(){ return !!(menu && menu.dataset.coord === '1'); }
    /* 끌 회차 — ⋮ 메뉴와 같다(라이브 회차가 앞선다, talkmenu.js `rounds`) */
    function rounds(){ var r = api.state().round | 0, mr = menu ? parseInt(menu.dataset.rounds, 10) || 0 : 0; return Math.max(r, mr); }
    function tok(){ var t = q1(root, 'form.sc-form input[name=token]'); return t ? t.value : ''; }
    function K(){ return (window.esqFeel && window.esqFeel.K) || {note: 4000}; }
    function n(){ return cf.pv && cf.pv.n_old ? cf.pv.n_old | 0 : cf.n; }
    function facts(){
      var s = api.state(), c = cf, pv = c.pv || null, comp = api.compose ? api.compose() : {text: ''}, busy = c.state === 'busy';
      return {n: n(), busy: busy, tool: busy ? M.cutWhat(s.tools, s.bgN, s.shell) : '', since: busy && s.turn ? hhmm(s.turn) : '',
              sec: pv ? !!pv.sec : c.sec, dirty: pv ? pv.dirty : null, box: pv ? pv.box : '', cwd: pv ? pv.cwd : '', model: pv ? pv.model : '',
              textLen: String(comp.text || '').trim().length, pv: c.pv, detOpen: c.detOpen, fullOpen: c.fullOpen, moved: c.moved,
              err: c.err, going: c.going};
    }
    /* 다시 그리기 — 초점이 칸 안이면 같은 자리로 돌린다(판단 35 「초점 그대로」) */
    function draw(){
      if (!cf) return;
      var a = typeof document !== 'undefined' ? document.activeElement : null, keep = null;
      if (a && slot.contains && slot.contains(a)) keep = a.tagName === 'SUMMARY' ? 'sum' : a.getAttribute('data-rl');
      var h = confirmHtml(facts());
      if (h === cf.h) return;
      cf.h = h;
      slot.innerHTML = h;
      if (keep) focusRl(keep);
    }
    function focusRl(k){
      var el = k === 'sum' ? q1(q1(slot, '[data-rl=det]'), 'summary') : q1(slot, '[data-rl="' + k + '"]');
      if (el && el.focus) try { el.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ }
    }
    function open(){
      if (cf) { focusRl('cancel'); return; }
      var s = api.state(), st = stateOf(M.cls(s));
      if (!st || s.fr || s.term || coord()) return;
      cf = {n: rounds(), state: st, sec: root.dataset.role === 'sec', pv: null, detOpen: false, fullOpen: false, moved: '', err: '',
            going: false, h: ''};
      api.relayConfirm(true, ph('confirm', cf.n));
      draw();
      focusRl('cancel');
      preview();
    }
    /* 미리 보기 한 번 — 앞 요청은 거둔다. 못 받으면 표 자리에 한 줄(넘어가기는 된다) */
    function preview(){
      var c = cf;
      if (pvCtl) try { pvCtl.abort(); } catch (x) { /* 이미 끝났다 */ }
      pvCtl = typeof AbortController === 'function' ? new AbortController() : null;
      fetch(url('preview'), {credentials: 'same-origin', headers: {'Accept': 'application/json'}, signal: pvCtl ? pvCtl.signal : undefined})
        .then(json)
        .then(function(res){
          if (cf !== c) return;
          c.pv = res.status === 200 && res.j.ok ? res.j : false;
          if (c.pv && c.pv.n_old) api.relayConfirm(true, ph('confirm', c.pv.n_old));
          draw();
        }, function(e){ if (cf === c && !(e && e.name === 'AbortError')) { c.pv = false; draw(); } });
    }
    function close(quiet){
      if (!cf) return;
      var back = !quiet && slot.contains && typeof document !== 'undefined' && slot.contains(document.activeElement);
      cf = null;
      if (pvCtl) { try { pvCtl.abort(); } catch (x) { /* 이미 끝났다 */ } pvCtl = null; }
      slot.textContent = '';
      api.relayConfirm(false);
      /* 초점은 글 칸으로(연 메뉴 줄은 메뉴와 함께 숨었다) — 폰은 자판을 띄우지 않는다 */
      if (back && ta && ta.focus && !phone()) try { ta.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ }
    }
    /* [새 세션으로 넘어가기] — 글 칸의 글·고른 파일·고친 글 첨부와 연 때 상태를 싣는다. 202 면 보낸 것만 글 칸에서 걷는다(보내는
       동안 더 쓴 글은 남는다, `schedSend` 와 같은 규칙) */
    function go(){
      if (!cf || cf.going) return;
      var p = api.parts(), some = !!(p.text.trim() || p.files.length || p.kf.length);
      if (some && api.lock && !api.lock(true)) { cf.err = '앞서 누른 것의 답을 기다리는 중이다'; draw(); return; }      /* 글 칸의 글이 다른 길로 나가는 중이다(이슈 #20705) */
      var c = cf, s = api.state(), fd = new FormData();
      fd.append('token', tok());
      fd.append('sid', s.sid || '');
      fd.append('text', p.text);
      p.files.forEach(function(f){ fd.append('img', f, f.name || 'image.png'); });
      if (p.kf.length) fd.append('fids', p.kf.map(function(f){ return f.id; }).join(','));
      fd.append('confirm_state', c.state);
      if (some && api.press) api.press(fd, p);
      c.going = true; c.err = '';
      draw();
      if (window.esqFeel && window.esqFeel.buzz) window.esqFeel.buzz(K().buzz);
      fetch(url(''), {method: 'POST', body: fd, credentials: 'same-origin', headers: {'Accept': 'application/json'}})
        .then(json)
        .catch(function(){ return {status: 0, j: {}}; })
        .then(function(res){
          var a = answer(res.status, res.j);
          c.going = false;
          if (some && api.lock) api.lock(false);
          /* 받아들였다 — 그새 칸이 닫혔어도(조각이 단계를 먼저 그렸다) 보낸 글은 걷는다 */
          /* 초점은 취소처럼 글 칸으로 — 눌렀던 확인 단추가 없어지며 body 로 떨어지지 않게 */
          if (a.act === 'stage') { api.clearSent(p); if (cf === c) close(); api.refresh(); return; }
          if (api.unsent) api.unsent(p, res);
          if (cf !== c) return;
          if (a.act === 'moved') {
            var was = c.state;
            if (stateOf(a.state)) c.state = a.state;
            c.moved = movedNote(was, c.state) || (res.j.error || '');
          } else if (a.act === 'already') {
            c.moved = a.t; c.going = true;          /* 닫힐 때까지 다시 못 누른다 */
            setTimeout(function(){ if (cf === c) close(true); api.refresh(); }, K().note);
          } else c.err = a.t;
          draw();
        });
    }

    slot.addEventListener('click', function(e){
      if (!cf) return;
      var b = e.target && e.target.closest ? e.target.closest('[data-rl]') : null, k = b ? b.getAttribute('data-rl') : '';
      if (k === 'cancel') close();
      else if (k === 'go') { if (b.getAttribute('aria-disabled') !== 'true') go(); }
      else if (k === 'full') { cf.fullOpen = true; cf.detOpen = true; draw(); }
    });
    slot.addEventListener('keydown', function(e){
      if (!cf || e.key !== 'Escape') return;
      e.preventDefault(); e.stopPropagation();
      close();
    });
    /* 펼침 상태는 칸 바깥 값으로 쥔다 — 다시 그려도 그대로(토글은 거품이 안 올라와 잡는 단계로 듣는다) */
    slot.addEventListener('toggle', function(e){
      var d = e.target;
      if (!cf || !d || !d.getAttribute || d.getAttribute('data-rl') !== 'det') return;
      cf.detOpen = !!d.open;
      cf.h = confirmHtml(facts());
    }, true);
    if (ta) ta.addEventListener('input', function(){ if (cf) draw(); });
    /* 판단 9 「Esc 취소」 — 첫 글을 쓰는 중(초점이 글 칸)에도 닫는다. 앞 듣개(「/」 목록 닫기)가 먹었거나 조합 중이면 그 몫이다 */
    if (ta) ta.addEventListener('keydown', function(e){
      if (!cf || e.key !== 'Escape' || e.defaultPrevented || e.isComposing || e.keyCode === 229) return;
      e.preventDefault(); if (e.stopPropagation) e.stopPropagation();
      close();
    });
    /* ⋮ 「새 세션으로 넘어가기」 — 메뉴는 sessionchat.js 의 여닫기 듣개가 먼저 닫는다 */
    if (menu) menu.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-act=relay-now]') : null;
      if (b && !b.hidden && b.getAttribute('aria-disabled') !== 'true') open();
    });
    /* 상태가 바뀌면(판단 35) — 「일하는 중」 여부가 갈리면 줄을 다시 맞추고 한 줄 알린다. 산 세션이 없어졌거나 넘기는 중이 되면 닫는다 */
    root.addEventListener('tk:state', function(){
      if (!cf || cf.going) return;
      var s = api.state(), c = M.cls(s), now = stateOf(c);
      if (c === 'off' || s.fr) { close(true); return; }
      if (!now || now === cf.state) return;                /* 불러오는 중·깨우는 중은 모른다 — 연 때 꼴을 둔다 */
      var note = movedNote(cf.state, now);
      cf.state = now;
      if (note) cf.moved = note;
      draw();
    });

    /* 조각마다 — 끄기 실패의 쓴 글 돌려놓기(relay id 마다 한 번, 탭 저장소에도 적는다)와 펴 둔 강제 이음매의 인계문 */
    var SEEN = 'talk:relaykeep:' + iid, seen = {};
    try { seen = JSON.parse(window.sessionStorage.getItem(SEEN) || '{}') || {}; } catch (x) { seen = {}; }
    function frOf(){
      var f = q1(api.body, '.sc-frag'), v = f && f.getAttribute ? f.getAttribute('data-fr') : '';
      try { return v ? JSON.parse(v) : null; } catch (x) { return null; }
    }
    function giveBack(){
      var fr = frOf(), comp = api.compose ? api.compose() : {text: '', n: 0};
      var plan = keepPlan(fr, comp.text, seen, comp.n);
      if (!plan) return;
      seen[fr.id] = 1;
      try { window.sessionStorage.setItem(SEEN, JSON.stringify(seen)); } catch (x) { /* 기억만 못 한다 — 이 페이지 동안은 메모리 */ }
      if (plan === 'fill') api.fill(fr.keep.text || '', (fr.keep.files || []).map(function(f){ return {id: f.id, name: f.name || '', img: !!f.img}; }));
      else if (root.tkMenu && root.tkMenu.note) root.tkMenu.note(M.noteText('error', {t: KEEP_BUSY}));
    }
    /* 받은 인계문은 주소마다 쥔다. 실패 글은 `.full` 에 보이되 표지(`wdBad`)를 달아 다음에 펼 때(`again` — 펼침 토글만, 조각마다는
       아니다) 비우고 다시 받는다 */
    var briefs = {};
    function brief(d, again){
      var sm = q1(d, 'summary'), full = q1(d, '.full');
      if (sm && sm.wdT === undefined) sm.wdT = sm.innerHTML;
      var want = sm ? (d.open ? icon('article') + FOLD : sm.wdT) : '';
      if (sm && sm.innerHTML !== want) sm.innerHTML = want;
      if (!d.open || !full || d.wdGet || (full.textContent && !(again && d.wdBad))) return;
      var u = d.getAttribute('data-brief') || '';
      d.wdBad = false;
      if (briefs[u] !== undefined) { full.textContent = briefs[u]; return; }
      full.textContent = '';
      d.wdGet = true;
      fetch(u, {credentials: 'same-origin', headers: {'Accept': 'application/json'}}).then(json)
        .catch(function(){ return {status: 0, j: {}}; })
        .then(function(res){
          var ok = res.status === 200 && res.j.ok;
          d.wdGet = false;
          if (ok) briefs[u] = String(res.j.text || '');
          if (d.open && !full.textContent) { full.textContent = ok ? briefs[u] : (res.j.error || LOST); d.wdBad = !ok; }
        });
    }
    root.addEventListener('toggle', function(e){
      var d = e.target;
      if (d && d.classList && d.classList.contains('tk-brief')) brief(d, true);
    }, true);
    root.addEventListener('tk:frag', function(){
      (api.ready ? api.ready() : Promise.resolve()).then(giveBack);
      qa(api.body, 'details.tk-brief').forEach(function(d){ if (d.open) brief(d); });
    });
  }

  if (typeof document === 'undefined') return;
  bind(document.getElementById('sessionchat'));
})();
