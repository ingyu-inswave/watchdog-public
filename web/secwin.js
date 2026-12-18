/* 조수 창(이슈 #20243 판 2) — 어느 화면에서나 오른쪽(폰은 아래)에서 여는 작은 창 하나. 정본은 specs/2026-12-11-windows-20243-mockups/
   decisions.md 판단 10~23·41·51 과 6절 손맛 값이다. 셸 번들(`ui.SHELL_JS_PARTS`, 조수 공용 스크립트 `web/secretary.js` 바로 뒤)과 셸 문서
   (`desk.render_shell`)에 실린다. 칸 문서(`body.slot`)·패널 문서(`body.nochrome` — 창 모드 문서 포함)에서는 창을 짓지 않는다 — 칸의 누름은
   셸이 받고, 창 속 문서는 부모의 `wdSecWin` 을 부른다(web/sessionchat.js).
     1. 자리 — 셸이면 격자 여섯째 열의 `#secwin`(폭 `--secw` 를 `#desk-app` 에 쓴다 — 칸 자리 폭이 바뀌면 web/desk.js 의 ResizeObserver 가
        배치를 다시 맞춘다). 보통 쪽이면 `body` 끝에 `aside.secwin` 을 지어 오른쪽에 붙이고 `body.secopen` 이 그 폭만큼 본문을 민다. 덮지 않는다.
     2. 좁을 때(판단 15) — 본문이 560 밑이면 ① 창이 320 까지 준다 ② 그래도 모자라면 레일을 56 으로 접는다(`html.navfold` 가 없을 때만, 내가 접은
        것만 기억해 창을 닫거나 폭이 넉넉해지면 뗀다 — `wd.navfold` 기억은 안 쓴다) ③ 그래도 모자라면 본문이 좁은 꼴 그대로.
     3. 폭(판단 16) — 시작 400, 320~640, 경계 손잡이 끌기(포인터 붙잡기)와 왼쪽·오른쪽 화살표 16px, Home·End 끝값. 기기마다 기억한다
        (`localStorage['wd.secwin.w' + 접두]`). 열림은 탭마다(`sessionStorage['wd.secwin.on']`) — 데스크톱은 화면을 옮겨도 열린 채다(판단 22).
     4. 창 속 — 조수 대화를 창 모드(`?chrome=0&secwin=1`)로 싣는 iframe. 닫으면 `about:blank` 로 비운다 — 닫힌 창이 열람을 적지 않게.
     5. 포커스(판단 21) — 열면 창 속 글 칸, `blurOut()` 은 셸이면 지금 칸, 보통 쪽이면 본문.
     6. 머리(판단 17) — 저장소 칩(「<이름> · <저장소>」 ▾), 상태 점·낱말(조수 판 낱말 그대로, 판단 51), 크게 보기, 닫기. 칩은 저장소 고르개
        (판단 10·41 — 위·아래·Enter·Esc)를 연다. 고르면 창의 조수만 바뀐다(`sessionStorage['wd.secwin.repo']`, 판단 10). 판에 없는 저장소
        조수(`repo:` 없는 옛 조수, 열쇠 "")는 끝 줄 — 이름은 서버가 싣는 `secs[].label`(「안 정함」, 갈림길 F1).
        창의 조수는 열 때 정해 창 안에 묶어 둔다(`pin`) — 연 동안 판이 고른 조수가 바뀌어도 창은 그대로이고, 칩으로만 바뀐다(판단 10·45).
     7. 빈 꼴(판단 12) — 고른 저장소에 조수가 없으면 한 줄과 「<저장소> <이름> 시작」 단추 — `POST /secretary/start`(JSON). 성공이면 그 대화를
        싣고, 실패면 답의 `error` 를 그 자리(`role=status`)에 적는다.
     8. 임시 조수 줄(판단 19) — 고른 조수의 안 끝난 자식이 있을 때만 「임시 <이름> n ▾」. 고르면 그 대화를 싣고 머리에 「돌아가기」.
     9. 크게 보기(판단 23) — 셸이면 그 대화를 새 칸으로 열고 창을 닫는다. 보통 쪽이면 창을 닫고 그 대화로 간다.
   상태는 조수 공용 스크립트가 받은 판(`wdSec.state()`·`wdSec.on`)을 읽는다 — 창이 따로 묻는 고리는 없고, 열 때 한 번 `wdSec.ask()` 만 부른다.
  10. 폰(판단 24~30·47~49, 작업 10) — 같은 창이 아래 시트다. 낮은 높이 58%·높은 높이 92%(`visualViewport` 높이 기준 — 자판이 오르면 다시
        잰다), 하단 줄 위에 서고 막이 없다(뒤 화면 누름이 그대로 산다). 손잡이 24px 와 머리 48px 이 한 손잡이 — 끌면 따라오고 놓으면 `snap`,
        누르면 두 높이를 오간다. 글 칸에 초점이 가면 높은 높이(`raise`, 판단 26). 열린 동안 떠 있는 ＋ 는 숨는다(판단 29). 조수 단추를 길게
        누르면(500ms·8px 안, 진동 10ms) 저장소 고르개만 뜬다 — 막은 고르개에만 깐다. 뒤로 가기 규칙은 `historyPlan` 이 정본이다(판단 48·49·47):
        시트는 기록 한 칸(`{sheet:1}`), 고르개는 한 칸 더(`{pick:1}`), 뒤로 가기는 맨 위 한 겹만 닫고 쪽은 그대로, × ·끌어 닫기는 제 칸을
        스스로 걷는다. 남의 기록 칸(검색 창 `{sw:1}`·메뉴 시트 `{esqSheet}`)이 걷히는 중이면 그 뒤에 쌓는다. 폰은 열림을 기억하지 않는다.
  11. 새 이슈 창(이슈 #20485 판 2 3-1, 설계서 `specs/2026-12-18-newissue-popup-design.md` 5·8·14절) — 같은 열에 창 속 종류가 둘이다(`kind`:
        `sec` 조수, `new` 새 이슈). 열·폭·좁을 때 차례·이슈 창 몫·폰 시트·기록 칸은 하나이고 두 종류가 함께 쓴다. 한 번에 한 종류만 보인다 —
        조수가 앞일 때 새 이슈를 열면 조수는 실린 채 숨고(`under`), 새 이슈를 닫으면 돌아온다(표는 `kindPlan`). 새 이슈 창을 짓는 문서는
        `hostNew`(셸·셸 없는 크롬 문서·단계 칸 문서·위층 따로 창)이고, 칸 문서와 iframe 안 크롬 끈 문서는 위 문서로 건넨다(`upper`). 창 속은
        새 이슈 스크립트(`web/newissue.js`, 따로 자산 `window.wdNewIssueUrl`)가 처음 열 때 한 번 실려 `WdNewIssue.attach(자리, 환경)` 으로 붙는다.
        모든 문서에서 `[data-wd-new]` 누름(켬끔, 채운 링크 `data-ni-q` 는 늘 열기)과 열린 창으로 건네는 파일 놓기를 받는다.
   움직임 줄이기면 전환 0. DOM 없는 판정은 `pure` 에 모았다(tests/test_secwin_js.py 가 node 로 잰다). */
(function(){
  if (typeof window === 'undefined' || window.wdSecWin) return;
  var W = window, D = document;
  var WDB = W.WD_BASE || '';
  var START = /*app*/'/secretary/start';
  var MIN = 320, MAX = 640, START_W = 400, STEP = 16, MIN_BODY = 560, RAIL_FOLD = 56, GLOW_MS = 1200;
  /* 폰 시트 손맛 값(6절, 시제품 실측) — 두 높이, 닫힘 문턱(낮은 높이의 25%), 튕김(px/ms), 전환(ms), 방향·취소 문턱(px), 진동(ms) */
  var LOW = 0.58, HIGH = 0.92, CUT = 0.25, FLING = 0.28, DUR = 300, SLOP = 8, BUZZ = 10, TOP_GAP = 8, STILL_MS = 100, EAT_MS = 400;
  var KW = 'wd.secwin.w' + WDB, KON = 'wd.secwin.on', KREPO = 'wd.secwin.repo';
  var BIG = '크게 보기', BACK = '돌아가기', WAITING = '받는 중';
  var MQ_PHONE = W.matchMedia ? W.matchMedia('(max-width:1179px) and (pointer:coarse)') : null;
  var MQ_CALM = W.matchMedia ? W.matchMedia('(prefers-reduced-motion: reduce)') : null;

  /* ── 순수 판정 ── */
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function ic(n, fill){ return '<span class="msr' + (fill ? ' msr--fill' : '') + '" aria-hidden="true">' + n + '</span>'; }
  /* 상태 낱말 → 점(web/shell.css `.mk`) — 조수 공용 스크립트의 표(secretary_board.DOT 와 같다)를 쓴다 */
  function dot(word){ var S = W.wdSec, p = S && S.pure; return p && p.dot ? p.dot(word) : 'mk open'; }
  function clampW(w){
    var n = Math.round(Number(w));
    if (!isFinite(n)) return START_W;
    return Math.max(MIN, Math.min(MAX, n));
  }
  /* 판단 15 의 차례 — vw 창 폭, rail 지금 레일 폭(접기 전), w 바라는 창 폭 */
  function fit(vw, rail, w, o){
    o = o || {};
    var minBody = o.minBody || MIN_BODY, minW = o.minW || MIN, railFold = o.railFold || RAIL_FOLD, fold = false, narrow = false;
    rail = Math.max(0, Number(rail) || 0);
    if (vw - rail - w < minBody) w = Math.max(minW, vw - rail - minBody);
    if (vw - rail - w < minBody && rail > railFold) { fold = true; rail = railFold; }
    if (vw - rail - w < minBody) narrow = true;
    return {w: w, fold: fold, narrow: narrow};
  }
  /* 손잡이는 창 왼쪽 경계라 왼쪽이 넓힘이다 */
  function keyStep(w, key){
    if (key === 'ArrowLeft') return clampW(w + STEP);
    if (key === 'ArrowRight') return clampW(w - STEP);
    if (key === 'Home') return MIN;
    if (key === 'End') return MAX;
    return null;
  }
  function secOf(b, key){
    var s = b && b.secs || [];
    for (var i = 0; i < s.length; i++) if (s[i].repo === key) return s[i];
    return null;
  }
  function rowOf(b, key){
    var r = b && b.repos || [];
    for (var i = 0; i < r.length; i++) if (r[i].key === key) return r[i];
    return null;
  }
  /* 고를 줄 — 판의 저장소 줄 차례, 그 뒤 판에 없는 열쇠의 조수(옛 조수 「안 정함」, 갈림길 F1) */
  function lines(b){
    var out = (b && b.repos || []).map(function(r){ return {key: r.key, name: r.name, sec: secOf(b, r.key)}; });
    (b && b.secs || []).forEach(function(s){
      if (!rowOf(b, s.repo)) out.push({key: s.repo, name: s.label || s.repo, sec: s});
    });
    return out;
  }
  /* 창 머리가 말할 것 — `repo` 는 창에서 고른 열쇠(없으면 null: 판이 고른 조수). 판에 없는 열쇠면 판을 따른다 */
  function head(b, repo){
    var none = {sec: null, label: '', word: '', empty: false, temps_n: 0, repo: null}, sec = null, key = repo, ln = null;
    if (!b) return none;
    if (key != null) {
      lines(b).forEach(function(l){ if (l.key === key) ln = l; });
      if (!ln) key = null;
    }
    if (key == null) { sec = b.sec || null; key = sec ? sec.repo : null; }
    else sec = ln.sec;
    if (sec) return {sec: sec, label: sec.label || sec.repo || '', word: sec.word || '', empty: false,
                     temps_n: sec.temps_n || 0, repo: key};
    return {sec: null, label: ln ? ln.name : '', word: '', empty: true, temps_n: 0, repo: key};
  }
  /* 창에 묶을 열쇠(I1) — 열 때 받은 열쇠(볼 것으로 연 조수), 그 탭에서 고른 열쇠, 판이 고른 조수 차례. 판이 아직 없거나 판이 고른 조수도
     없으면 undefined(아직 못 정했다 — 판이 오면 다시 정한다) */
  function pinOf(b, picked, want){
    if (want != null) return want;
    if (picked != null) return picked;
    return b && b.sec ? b.sec.repo : undefined;
  }
  /* 저장소 고르개 — 줄마다 이름·상태 낱말·볼 것 수, 고른 줄은 채운 `check` */
  function pickHtml(b, repo, name){
    var cur = head(b, repo).repo;
    name = name || (b && b.name) || '';
    return lines(b).map(function(l){
      var on = l.key === cur, s = l.sec, second;
      if (s) second = '<i class="' + dot(s.word) + '" aria-hidden="true"></i><span>' + esc(s.word) + '</span>';
      else second = '<span>' + esc(name) + ' 없음</span>';
      return '<button type="button" class="secmi" role="menuitemradio" data-key="' + esc(l.key) + '" aria-checked="' + on + '" tabindex="-1">'
        + '<span class="secmi-ck">' + (on ? ic('check', true) : '') + '</span>'
        + '<span class="secmi-t"><span class="secmi-l1">' + esc(l.name) + '</span><span class="secmi-l2">' + second + '</span></span>'
        + (s && s.see ? '<b class="secsee" aria-label="볼 것 ' + s.see + '">' + (s.see > 99 ? '99+' : s.see) + '</b>' : '') + '</button>';
    }).join('');
  }
  /* 임시 조수 줄을 펼친 목록 — 고른 조수가 판의 `sec` 면 판의 `temps`(낱말까지), 아니면 그 조수의 `kids`(링크만, 낱말은 비움) */
  function tempRows(b, sec){
    if (!b || !sec) return [];
    if (b.sec && b.sec.id === sec.id) return (b.temps || []).map(function(t){ return {id: t.id, ask: t.ask, url: t.url, word: t.word || ''}; });
    return (sec.kids || []).map(function(t){ return {id: t.id, ask: t.ask, url: t.url, word: ''}; });
  }
  function tempHtml(rows, now){
    return rows.map(function(t){
      return '<button type="button" class="secmi" role="menuitemradio" data-temp="' + t.id + '" aria-checked="' + (t.id === now) + '" tabindex="-1">'
        + '<span class="secmi-ck">' + (t.id === now ? ic('check', true) : '') + '</span>'
        + '<span class="secmi-t"><span class="secmi-l1">' + esc(t.ask) + '</span>'
        + (t.word ? '<span class="secmi-l2"><i class="' + dot(t.word) + '" aria-hidden="true"></i><span>' + esc(t.word) + '</span></span>' : '')
        + '</span></button>';
    }).join('');
  }
  /* 시트를 놓을 때(판단 27) — `h` 보이는 높이, `vh` 보이는 창 높이, `vy` 놓기 직전 속도(px/ms, 아래가 +). 아래로 튕김이면 높은 높이에서는
     낮은 높이로 한 칸, 낮은 높이(근처)에서는 닫힘. 위로 튕김이면 높은 높이. 튕김이 아니면 낮은 높이의 75% 밑은 닫힘, 아니면 가까운 높이 */
  function snap(h, vh, vy){
    var low = LOW * vh, high = HIGH * vh;
    if (vy > FLING) return h < low + SLOP ? 'close' : 'low';
    if (vy < -FLING) return 'high';
    if (h < low * (1 - CUT)) return 'close';
    return Math.abs(h - low) <= Math.abs(h - high) ? 'low' : 'high';
  }
  /* 길게 누르기(판단 28) — 500ms 를 채우고 8px 안에서만 움직였다 */
  /* 길게 누르기 시간은 공용 손맛 모듈 `esqFeel.K.hold`(web/feel.js) 한 곳이다 — 모듈 없는 대역(node 시험)에서만 같은 값으로 물러선다 */
  function holdMs(){ var f = W.esqFeel; return f ? f.K.hold : 500; }
  function hold(ms, dx, dy){ return ms >= holdMs() && Math.sqrt(dx * dx + dy * dy) <= SLOP; }
  /* 뒤로 가기 규칙(판단 48·49·47 — 결정 문서가 정본) → 할 일. `st` 는 {state: history.state, open: 시트가 열렸나, pick: 고르개가 떴나,
     ignore: 스스로 걷어 무시할 popstate 수}. push — 그 칸을 쌓는다, back+ignorePop — 제 칸을 걷고 그 popstate 는 무시, ignored — 무시한
     popstate, close — 시트만 닫는다(쪽 그대로), closePick — 고르개만, replace — 지금 칸을 바꿔 끼운다(쪽을 다시 읽었으면 칸 비우기,
     크게 보기면 그 대화 주소로) */
  function historyPlan(ev, st){
    st = st || {};
    var s = st.state || null;
    if (ev === 'open') return st.open ? {} : {push: {sheet: 1}};
    if (ev === 'close') return s && s.sheet ? {back: true, ignorePop: true} : {};
    if (ev === 'pickOpen') return {push: {pick: 1}};
    if (ev === 'pickClose') return s && s.pick ? {back: true, ignorePop: true} : {};
    if (ev === 'pop') {
      if (st.ignore) return {ignored: true};
      /* 내려앉은 칸이 제 칸이면 그 위에 쌓였던 남의 칸(검색 창 `{sw}`·메뉴/상세 시트 `{esqSheet}`)이 걷힌 것이다 — 그대로 둔다
         (web/sheet.js 의 같은 판정, 이슈 #20007 판 3). 닫힌 채 제 칸에 내려앉았으면 남이 위에 있는 동안 × 로 닫아 남은 고아 칸이다 — 걷는다 */
      if (st.pick) return s && s.pick ? {} : {closePick: true};
      if (st.open) return s && (s.sheet || s.pick) ? {} : {close: true};
      return s && (s.sheet || s.pick) ? {back: true, ignorePop: true} : {};
    }
    if (ev === 'load') return s && (s.sheet || s.pick) ? {replace: true} : {};
    if (ev === 'big') return s && s.sheet ? {replace: true} : {};
    return {};                                       /* 'height' — 높이를 바꿔도 칸을 더 쌓지 않는다 */
  }
  /* 탭에 남은 열림을 이 쪽에서 되살리나(판단 22·49) — 데스크톱만. 조수 대화 쪽 자체(주소 `/secretary…`·조수 태그 대화 — `secPage`)에서는
     안 살린다: 같은 대화가 본문과 창에 두 벌 서고, 단추가 창 닫기와 돌아가기 사이에서 갈린다(판 2 전체 리뷰 Important). 열림 기억은 그대로
     두어 다음 보통 쪽에서 되살아난다. 셸은 주소가 앞 칸 주소라 늘 살린다 */
  function restoreHere(stored, phone, shell, secPage){ return stored === '1' && !phone && (shell || !secPage); }
  /* 초점을 바란 뒤 사람이 초점을 옮겼나(이슈 #20495) — 바란 때 `a` 와 대화가 실린 때 `b` 를 견준다. 자리는 {el: 초점 든 원소(바탕이면 null),
     fr: 그 원소가 든 iframe(위층이면 null)}. 옮겼으면 실린 조수 창이 초점을 가져오지 않는다. 창 속(`sec`)을 누른 것은 창을 바란 것이라 글 칸으로
     보내되, 창 속의 다른 것을 골랐으면 둔다. 바란 자리가 사라져(`live` 거짓 — 칸이 다시 실림, 시작 단추가 숨음) 바탕으로 떨어진 것은 옮긴 것이 아니다 */
  function moved(a, b, sec, ta, live){
    if (b.el && b.el === a.el) return false;
    if (b.fr === sec) return !!b.el && b.el !== ta;
    if (b.el || b.fr !== a.fr) return true;
    return !!a.el && live;
  }
  /* 한 열의 두 종류(설계서 8절 표) — `st = {on, kind, under}`, `ev` 는 openNew·closeNew·openSec·closeSec·toggleSec. 돌려주는 것은 다음 상태와
     열을 어떻게 할지(`column`: open 연다 · close 닫는다 · keep 그대로 두고 앞 종류만 바꾼다) */
  function kindPlan(ev, st){
    st = st || {};
    var on = !!st.on, k = st.kind === 'new' ? 'new' : 'sec', u = !!st.under;
    if (ev === 'toggleSec') ev = on && k === 'sec' ? 'closeSec' : 'openSec';
    if (ev === 'openNew') return on ? {on: true, kind: 'new', under: k === 'sec' ? true : u, column: 'keep'} : {on: true, kind: 'new', under: false, column: 'open'};
    if (ev === 'closeNew') {
      if (!on || k !== 'new') return {on: on, kind: k, under: u, column: 'keep'};
      return u ? {on: true, kind: 'sec', under: false, column: 'keep'} : {on: false, kind: 'sec', under: false, column: 'close'};
    }
    if (ev === 'openSec') return {on: true, kind: 'sec', under: false, column: on ? 'keep' : 'open'};
    if (ev === 'closeSec') return on && k === 'sec' ? {on: false, kind: 'sec', under: false, column: 'close'} : {on: on, kind: k, under: u, column: 'keep'};
    return {on: on, kind: k, under: u, column: 'keep'};
  }
  /* 새 이슈 창을 짓는 문서인가(설계서 5절 「창 주인」) — `c` 는 몸 클래스 판정, `top` 은 위층 창인가. 칸 문서는 아니고, 크롬 끈 문서는 위층
     따로 창일 때만이다(iframe 안 이슈 창·알림 판·조수 창 속 대화는 위로 건넨다) */
  function newHost(c, top){ return !c('slot') && (!c('nochrome') || !!top); }
  /* 보던 화면 앱 경로 — 칸·단계·창 모드 표지를 뗀다(설계서 12절). `path`·`search` 는 location 의 것, `base` 는 접두 */
  function appPath(path, search, base){
    path = String(path || '/'); base = base || '';
    if (base && path.indexOf(base) === 0) path = path.slice(base.length) || '/';
    var q = String(search || '').replace(/^\?/, '').split('&').filter(function(kv){
      var k = kv.split('=')[0];
      return kv && ['wdslot', 'wdstage', 'chrome', 'secwin', 'wdiw', 'desk', 'stage'].indexOf(k) < 0;
    }).join('&');
    return path + (q ? '?' + q : '');
  }
  var pure = {fit: fit, keyStep: keyStep, head: head, pickHtml: pickHtml, tempRows: tempRows, pinOf: pinOf, snap: snap, hold: hold,
              historyPlan: historyPlan, restoreHere: restoreHere, moved: moved, kindPlan: kindPlan, newHost: newHost, appPath: appPath};
  /* 열쇠 `clampW` 는 따옴표로 쓴다 — 맨 꼴 `…pW: 값` 은 커밋 비밀 가림(secret-scrub `PW:` 대입 규칙)에 걸려 커밋본만 깨진다 */
  pure['clampW'] = clampW;

  /* ── 기억(모두 try/catch — 사생활 창·막힌 저장소에서도 창은 선다) ── */
  function lsGet(k){ try { return W.localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v){ try { W.localStorage.setItem(k, String(v)); } catch (e) { /* 기억 못 함 */ } }
  function ssGet(k){ try { return W.sessionStorage.getItem(k); } catch (e) { return null; } }
  function ssSet(k, v){ try { if (v == null) W.sessionStorage.removeItem(k); else W.sessionStorage.setItem(k, String(v)); } catch (e) { /* 기억 못 함 */ } }

  /* 창을 짓는 문서인가 — 칸 문서·패널(창 모드 포함) 문서는 아니다. 셸 문서는 이 스크립트를 머리에서 싣는다 — 몸이 선 뒤에 가른다 */
  var host = null, shell = false;
  function isHost(){
    if (host !== null) return host;
    var cl = D.body && D.body.classList;
    if (!cl) return false;
    host = !cl.contains('slot') && !cl.contains('nochrome');
    shell = cl.contains('desk');
    return host;
  }

  /* 새 이슈 창을 짓는 문서인가(`newHost`) — 조수 종류의 짓는 규칙(`isHost`)은 그대로다 */
  function hostNew(){
    var cl = D.body && D.body.classList, top;
    if (!cl) return false;
    isHost();
    try { top = W.parent === W; } catch (e) { top = false; }
    return newHost(function(c){ return cl.contains(c); }, top);
  }
  /* 새 이슈 창 주인 창 — 이 창부터 같은 출처 부모를 올라가며 처음 짓는 창. 다른 출처에서 끊기면 null */
  function hostW(){
    var w = W;
    for (var i = 0; i < 5 && w; i++) {
      try {
        var s = w.wdSecWin;
        if (s && s.hostsNew && s.hostsNew()) return w;
        if (!w.parent || w.parent === w) return null;
        w = w.parent;
      } catch (e) { return null; }
    }
    return null;
  }
  function upper(){ var w = hostW(); return w && w !== W ? w.wdSecWin : null; }

  /* 이 쪽이 조수 대화 쪽인가 — 조수 공용 스크립트의 판정(주소)과 조수 태그 대화의 뿌리 표지(`#sessionchat[data-role]`) */
  function secPage(){
    var S = W.wdSec, p = S && S.pure;
    if (D.querySelector('#sessionchat[data-role]')) return true;
    return !!(p && p.isSec && p.appPath && p.isSec(p.appPath(location.href, WDB, location.href)));
  }

  /* ── 든 값 ── */
  var on = false, want = clampW(lsGet(KW) || START_W), used = 0, folded = false, box = null, grip = null, frame = null, src = '';
  var origin = null, focusWant = null, drag = null, frameT = 0, tview = null, started = {}, menu = null, starting = false, why = '';
  var pin, pinWant = null, expect = null, handsOff = false, glowWant = false;      /* 창에 묶은 열쇠·열 때 받은 열쇠, 레일 접힘을 마지막으로 둔 값·사람이 손댐 */
  /* 폰 시트 — 시트 꼴인가, 지금 높이 이름·보이는 높이, 끌기, 무시할 popstate 수와 그 뒤에 할 일, 고르개, 길게 누르기, 숨기기 타이머 */
  var sheet = false, det = 'low', shownH = 0, sd = null, ignore = 0, queue = [], pk = null, hd = null, swallow = null, eatTill = 0, hideT = 0;
  var el = {};
  /* 새 이슈 창 — 앞 종류, 새 이슈 뒤에 조수가 열려 있나, 몸·붙는 자리, 연 자리, 조수 시트 높이(되돌릴 값), 스크립트 싣기, 지금 채운 조각 질의 */
  var kind = 'sec', under = false, nbox = null, nbody = null, nOrigin = null, secDet = 'low', nLoad = 0, nWait = [], nQ = null, nPend = null;
  function phone(){ return !!(MQ_PHONE && MQ_PHONE.matches); }
  function calm(){ return !!(MQ_CALM && MQ_CALM.matches); }
  function board(){ var S = W.wdSec; return S && S.state ? S.state() : null; }
  function NAME(){
    var b = board(), x;
    if (b && b.name) return b.name;
    x = D.querySelector('[data-sec=""] .bn, [data-sec=""] .lbl, [data-sec=""] .tslbl');
    return x ? String(x.textContent || '').trim() : '';
  }
  function picked(){ var v = ssGet(KREPO); return v == null ? null : v; }
  function token(){ var e = D.querySelector('[data-token]'); return e ? e.getAttribute('data-token') : ''; }

  /* ── 뼈대 ── */
  function build(){
    if (box) return box;
    box = shell ? D.getElementById('secwin') : null;
    if (!box) {
      box = D.createElement('aside');
      box.id = 'secwin'; box.className = 'secwin'; box.hidden = true;
      D.body.appendChild(box);
    }
    var nm = esc(NAME());
    box.setAttribute('aria-label', NAME() + ' 창');
    box.innerHTML = '<div class="secgrip" role="separator" aria-orientation="vertical" tabindex="0" aria-label="창 폭"'
      + ' aria-valuemin="' + MIN + '" aria-valuemax="' + MAX + '" aria-valuenow="' + want + '"'
      + ' title="창 폭 — 끌거나 왼쪽·오른쪽 화살표 키, Home·End"></div>'
      + '<div class="sechandle" aria-hidden="true"></div>'
      + '<div class="sechead">'
      + '<button type="button" class="secchip" data-secwin-chip aria-haspopup="menu" aria-expanded="false" title="다른 저장소의 ' + nm + ' — 저장소마다 하나">'
      + ic('room_service', true) + '<span class="secchip-t"></span>' + ic('expand_more') + '</button>'
      + '<span class="secst" data-secwin-st hidden><i class="mk" aria-hidden="true"></i><span></span></span>'
      + '<span class="secsp"></span>'
      + '<button type="button" class="secbk" data-secwin-back hidden>' + BACK + '</button>'
      + '<button type="button" class="secib" data-secwin-big aria-label="' + BIG + '" title="' + BIG + '">' + ic('open_in_new') + '</button>'
      + '<button type="button" class="secib" data-secwin-x aria-label="닫기" title="닫기">' + ic('close') + '</button></div>'
      + '<div class="sectemps" hidden><button type="button" class="sectemp" data-secwin-temps aria-haspopup="menu" aria-expanded="false">'
      + '<span></span>' + ic('expand_more') + '</button></div>'
      + '<div class="secempty" hidden><p class="secempty-t"></p>'
      + '<button type="button" class="secgo" data-secwin-start></button><p class="secwhy" role="status"></p></div>'
      + '<iframe class="secframe" title="' + nm + ' 대화" src="about:blank"></iframe>'
      + '<div class="secmenu" role="menu" hidden></div>'
      + '<div class="niw" hidden><div class="niw-head"><div class="niw-hx"><h2 class="niw-t">새 이슈</h2><p class="niw-t2">첫 줄은 제목, 둘째 줄부터는 세션이 처음 읽을 말</p></div>'
      + '<button type="button" class="secib" data-niw-x aria-label="새 이슈 닫기 — 쓰던 글과 첨부는 남는다" title="닫기 — 쓰던 글과 첨부는 남는다">' + ic('close') + '</button></div>'
      + '<div class="niw-body" data-niw-body></div></div>';
    grip = box.querySelector('.secgrip');
    frame = box.querySelector('iframe');
    el = {chip: box.querySelector('[data-secwin-chip]'), chipT: box.querySelector('.secchip-t'), st: box.querySelector('[data-secwin-st]'),
          back: box.querySelector('[data-secwin-back]'), temps: box.querySelector('.sectemps'), tempB: box.querySelector('[data-secwin-temps]'),
          empty: box.querySelector('.secempty'), emptyT: box.querySelector('.secempty-t'), go: box.querySelector('[data-secwin-start]'),
          why: box.querySelector('.secwhy'), menu: box.querySelector('.secmenu')};
    nbox = box.querySelector('.niw'); nbody = box.querySelector('[data-niw-body]');
    frame.addEventListener('load', function(){ glow(); landed(); });
    wire();
    wireSheet();
    return box;
  }

  /* ── 자리와 폭 ── */
  function rootEl(){ return D.documentElement; }
  function railW(){
    var v = '';
    try { v = W.getComputedStyle(D.body).getPropertyValue('--rail'); } catch (e) { v = ''; }
    return parseFloat(v) || 0;
  }
  function setVar(w){
    var x = shell ? D.getElementById('desk-app') : rootEl();
    if (!x) return;
    if (w) x.style.setProperty('--secw', w + 'px'); else x.style.removeProperty('--secw');
    /* 셸은 폭 변수가 `#desk-app` 에만 있어 몸통 아래 알약(`.markpill`)이 못 읽는다 — 뿌리에도 같은 값을 둔다(`secwin.css` 의 알약 규칙) */
    if (shell) { if (w) rootEl().style.setProperty('--secw', w + 'px'); else rootEl().style.removeProperty('--secw'); }
  }
  function unfold(){ if (folded) { rootEl().classList.remove('navfold'); folded = false; } }
  function mark(){ expect = rootEl().classList.contains('navfold'); }
  function layout(){
    if (!box) return;
    if (on && sheet) { used = 0; setVar(0); D.body.classList.remove('secopen'); return; }      /* 폰 시트는 본문을 밀지 않는다 */
    if (!on) { used = 0; setVar(0); unfold(); mark(); handsOff = false; if (!shell) D.body.classList.remove('secopen'); return; }
    unfold();                                   /* 접기 전 레일로 다시 잰다 — 넉넉해졌으면 접은 것을 뗀 채 둔다 */
    var vw = rootEl().clientWidth || W.innerWidth || 0, f = fit(vw, railW(), want, reserved ? {minBody: Math.max(MIN_BODY, reserved)} : undefined);
    if (f.fold && !handsOff && !rootEl().classList.contains('navfold')) { rootEl().classList.add('navfold'); folded = true; }
    mark();
    used = f.w;
    setVar(used);
    if (!shell) D.body.classList.add('secopen');
    if (grip) grip.setAttribute('aria-valuenow', String(used));
  }
  var reserved = 0;                               /* 목록 띠·이슈 창이 쓸 몫(`reserve`) — 본문이 이만큼은 남게 창을 줄인다 */
  function relayout(){ if (!on) return; cancelAnimationFrame(frameT); frameT = requestAnimationFrame(layout); }
  /* 레일 접힘을 남(사람의 레일 손잡이·셸의 나란히 접기)이 바꿨다(M3) — 창이 접은 것이 아니게 되니 닫을 때 떼지 않고, 연 동안 다시 접지 않으며,
     바뀐 레일로 다시 잰다. 창이 마지막으로 둔 값(`expect`)과 같으면 제 몫이라 건너뛴다 — 안 그러면 다시 재기가 다시 알림을 부른다 */
  function watchRail(){
    if (typeof MutationObserver !== 'function') return;
    new MutationObserver(function(){
      if (!on || expect === null || rootEl().classList.contains('navfold') === expect) return;
      folded = false; handsOff = true; mark();
      relayout();
    }).observe(rootEl(), {attributes: true, attributeFilter: ['class']});
  }

  /* ── 창 속 ── */
  function chatUrl(url){ return WDB + url + (url.indexOf('?') >= 0 ? '&' : '?') + 'chrome=0&secwin=1'; }
  /* 창 속을 옮긴다 — 기록을 쌓지 않는다(`location.replace`). iframe 의 `src` 를 바꾸면 창의 이동이 탭 기록에 한 칸씩 쌓여 브라우저 뒤로 가기가
     쪽 대신 창 속을 되돌린다(같은 출처라 바꿔 끼울 수 있다 — 안 되면 `src`) */
  function goFrame(to){
    try { frame.contentWindow.location.replace(to); } catch (e) { frame.src = to; }
  }
  function load(url){
    var to = url ? chatUrl(url) : 'about:blank';
    frame.hidden = !url;
    if (to === src) { if (focusWant) landed(); return; }
    src = to;
    goFrame(to);
  }
  function compose(){
    try { var d = frame && frame.contentDocument; return d && d.querySelector ? d.querySelector('textarea[data-wd-compose]') : null; }
    catch (e) { return null; }
  }
  /* 열 때 한 번 — 마지막 조수 답 말풍선(`.ln.say`)에 테두리를 1.2초(판단 54 「열면 그 답에 테두리 한 번」) */
  function glow(){
    if (!glowWant || !on) return;
    glowWant = false;
    try {
      var d = frame.contentDocument, all = d ? d.querySelectorAll('.ln.say') : [], x = all[all.length - 1];
      if (!x) return;
      x.classList.add('secnew');
      setTimeout(function(){ x.classList.remove('secnew'); }, GLOW_MS);
    } catch (e) { /* 다른 출처 */ }
  }
  /* 지금 초점 — 같은 출처 iframe(셸의 칸·이슈 창) 속까지 따라 들어간다. `focusWant` 는 바란 순간의 이 값이다(안 바라면 null) */
  function here(){
    var d = D, fr = null, e = null, x;
    try {
      while (d) {
        e = d.activeElement;
        x = e && e.tagName === 'IFRAME' ? e.contentDocument : null;
        if (!x) break;
        fr = e; d = x;
      }
    } catch (err) { /* 다른 출처 — 그 iframe 까지만 */ }
    return {el: e && e !== d.body && e !== d.documentElement ? e : null, fr: fr};
  }
  function shown(e){ return !!(e && e.isConnected && e.ownerDocument.defaultView && (!e.checkVisibility || e.checkVisibility())); }
  /* 대화가 실렸다 — 바란 초점을 글 칸에 준다. 실리는 동안 사람이 다른 곳으로 옮겼으면 그대로 두고 바란 것을 거둔다 */
  function landed(){
    if (!focusWant || !on) return;
    var t = compose(), a = focusWant;
    if (!t) return;
    focusWant = null;
    if (moved(a, here(), frame, t, shown(a.el))) return;
    try { frame.focus(); t.focus({preventScroll: true}); } catch (e) { /* 다른 출처면 못 옮긴다 */ }
  }
  /* 지금 머리 — 판의 머리에, 이 창에서 막 시작한 조수(판이 아직 모르는 것)를 덧댄다 */
  function now(){
    var b = board(), id, h;
    if (pin === undefined) pin = pinOf(b, picked(), pinWant);
    h = head(b, pin === undefined ? null : pin);
    if (!h.empty && h.sec) delete started[h.repo == null ? '' : h.repo];     /* 판이 그 조수를 안다 — 막 시작한 기억은 다 썼다(M1) */
    id = h.empty && h.repo != null ? started[h.repo] : (h.empty ? started[''] : 0);
    if (id) h = {sec: {id: id, url: /*app*/'/secretary/' + id, word: '', repo: h.repo, kids: []}, label: h.label, word: '', empty: false,
                 temps_n: 0, repo: h.repo};
    return h;
  }
  function render(){
    if (!on || !box || kind !== 'sec') return;        /* 새 이슈가 앞이면 조수 대화를 싣지 않는다 — 닫힌 창처럼 열람을 적지 않게 */
    var b = board(), h = now(), nm = NAME(), temp = tview, rows, tw = '';
    if (temp && (!h.sec || temp.parent !== h.sec.id)) temp = tview = null;     /* 다른 조수로 옮겼다 */
    el.chipT.textContent = (nm ? nm + ' · ' : '') + (h.label || '');
    if (temp) { rows = tempRows(b, h.sec); rows.forEach(function(t){ if (t.id === temp.id) tw = t.word; }); }
    var word = temp ? tw : h.word;
    el.st.hidden = !word;
    if (word) { el.st.firstChild.className = dot(word); el.st.lastChild.textContent = word; }
    el.back.hidden = !temp;
    el.temps.hidden = !h.sec || !h.temps_n;
    if (h.temps_n) el.tempB.firstChild.textContent = '임시 ' + nm + ' ' + h.temps_n;
    el.empty.hidden = !!h.sec || !b;
    if (!b && !h.sec) {                       /* 판을 아직 못 받았다 — 받으면 다시 그린다 */
      el.empty.hidden = false; el.emptyT.textContent = WAITING; el.go.hidden = true; el.why.textContent = '';
      load('');
      return;
    }
    if (h.empty) {
      var who = (h.label ? h.label + ' ' : '') + nm;
      el.emptyT.textContent = who + '가 아직 없다';
      el.go.hidden = false; el.go.textContent = who + ' 시작'; el.go.disabled = starting;
      el.why.textContent = why;
      load('');
      return;
    }
    load(temp ? temp.url : h.sec.url);
  }

  /* ── 빈 꼴의 시작(판단 12) ── */
  function start(){
    var h = now(), key = h.repo, fd, from = here();      /* 초점은 누른 때로 잰다 — 답을 기다리는 동안 옮긴 것도 옮긴 것이다 */
    if (starting || !W.fetch || !W.URLSearchParams) return;
    starting = true; why = ''; render();
    fd = new URLSearchParams();          /* 라우트는 urlencoded 폼을 읽는다(`_post_secretary_start`) — multipart 면 토큰을 못 찾는다 */
    fd.append('token', token());
    if (key != null) fd.append('repo', key);
    W.fetch(WDB + START, {method: 'POST', body: fd, credentials: 'same-origin', headers: {Accept: 'application/json'}})
      .then(function(r){ return r.text().then(function(t){ var j = {}; try { j = JSON.parse(t) || {}; } catch (e) { j = {}; } j.status = r.status; return j; }); })
      .then(function(j){
        starting = false;
        if (j.ok && j.issue) { started[key == null ? '' : key] = j.issue; why = ''; focusWant = from; if (W.wdSec && W.wdSec.ask) W.wdSec.ask(); }
        else why = j.error || ('시작하지 못했다(' + j.status + ')');
        render();
      }, function(){ starting = false; why = '시작하지 못했다 — 연결을 확인한다'; render(); });
  }

  /* ── 고르개(저장소·임시 조수) — 창 안에 뜨는 판 하나 ── */
  function items(){ return el.menu ? Array.prototype.slice.call(el.menu.querySelectorAll('.secmi')) : []; }
  function openMenu(kind){
    var b = board(), h = now(), opener = kind === 'repo' ? el.chip : el.tempB, html;
    if (menu && menu.kind === kind) { closeMenu(true); return; }
    closeMenu(false);
    if (!b) return;
    html = kind === 'repo' ? pickHtml(b, h.repo, NAME()) : tempHtml(tempRows(b, h.sec), tview ? tview.id : 0);
    if (!html) return;
    el.menu.innerHTML = html;
    el.menu.setAttribute('aria-label', kind === 'repo' ? '저장소 고르기' : '임시 ' + NAME() + ' 고르기');
    el.menu.style.top = (opener.offsetTop + opener.offsetHeight + 4) + 'px';
    el.menu.hidden = false;
    opener.setAttribute('aria-expanded', 'true');
    menu = {kind: kind, opener: opener, sec: h.sec};
    var list = items(), at = 0;
    list.forEach(function(x, i){ if (x.getAttribute('aria-checked') === 'true') at = i; });
    if (list[at]) list[at].focus();
  }
  function closeMenu(back){
    if (!menu) return;
    var m = menu;
    menu = null;
    el.menu.hidden = true; el.menu.innerHTML = '';
    m.opener.setAttribute('aria-expanded', 'false');
    if (back && m.opener.focus) m.opener.focus();
  }
  function choose(x){
    var m = menu;
    if (!m) return;
    if (m.kind === 'repo') {
      pin = x.getAttribute('data-key');
      ssSet(KREPO, pin);
      tview = null; why = '';
    } else {
      var id = Number(x.getAttribute('data-temp')), hit = null;
      tempRows(board(), m.sec).forEach(function(t){ if (t.id === id) hit = t; });
      if (hit) tview = {id: hit.id, url: hit.url, parent: m.sec.id};
    }
    closeMenu(true);
    focusWant = here();
    render();
  }

  /* ── 폰 시트 ── */
  function vv(){ return W.visualViewport || null; }
  function vvH(){ var v = vv(); return v && v.height ? v.height : (W.innerHeight || 0); }
  /* 자판 높이 — 확대 중이면 0(screensend.js `fit` 꼴) */
  function kbH(){ var v = vv(); if (!v || (v.scale || 1) > 1.01) return 0; return Math.max(0, Math.round((W.innerHeight || 0) - v.height - v.offsetTop)); }
  /* 하단 줄(과 그 줄 끝 조수 단추)의 높이 — 시트는 그 위에 선다 */
  function barH(){
    var ih = W.innerHeight || 0, top = ih;
    [D.querySelector('body > nav'), D.querySelector('.secbtn')].forEach(function(x){
      if (!x || !x.getClientRects || !x.getClientRects().length) return;
      var r = x.getBoundingClientRect();
      if (r.height && r.top < ih) top = Math.min(top, r.top);
    });
    return Math.max(0, Math.round(ih - top));
  }
  function bottomOf(){ var kb = kbH(); return kb > 0 ? kb : barH(); }
  function roomOf(){ return Math.max(0, (W.innerHeight || vvH()) - bottomOf() - TOP_GAP); }
  function heightOf(d){ return Math.min(Math.round((d === 'high' ? HIGH : LOW) * vvH()), roomOf()); }
  function setH(h){ shownH = Math.max(0, Math.round(h)); box.style.height = shownH + 'px'; box.style.bottom = bottomOf() + 'px'; }
  function setDet(d){ det = d; setH(heightOf(d)); }
  /* 자판이 오르내리거나 창 높이가 바뀌었다 — 지금 높이 이름으로 다시 잰다(끄는 중이면 두고) */
  function refit(){ if (on && sheet && !sd) setH(heightOf(det)); }
  function raiseSheet(){ if (on && sheet && det !== 'high') setDet('high'); }

  /* 기록 — 남이 쌓은 칸이 걷히는 중이거나 스스로 걷은 뒤로 가기가 아직 안 왔으면 그 뒤에(web/secretary.js `settle` 꼴) */
  function after(fn){
    var s = W.history && history.state;
    if (ignore > 0) { queue.push(fn); return; }
    if (!(s && (s.sw || s.esqSheet))) { fn(); return; }
    var ran = false, t = 0;
    function go(){ if (ran) return; ran = true; clearTimeout(t); W.removeEventListener('popstate', go); fn(); }
    W.addEventListener('popstate', go); t = setTimeout(go, 400);
  }
  function hist(ev){
    var plan = historyPlan(ev, {state: W.history ? history.state : null, open: ev === 'open' ? false : on && sheet, pick: !!pk, ignore: ignore});
    if (plan.push) after(function(){ try { history.pushState(plan.push, ''); } catch (e) { /* 기록 못 씀 */ } });
    if (plan.back) { ignore++; try { history.back(); } catch (e) { ignore--; } }
    if (plan.replace && ev === 'load') { try { history.replaceState(null, ''); } catch (e) { /* 기록 못 씀 */ } }
    return plan;
  }
  function onPop(){
    var plan = historyPlan('pop', {state: history.state, open: on && sheet, pick: !!pk, ignore: ignore});
    if (plan.ignored) { ignore--; if (!ignore) queue.splice(0).forEach(function(f){ f(); }); return; }
    if (plan.closePick) { shutPick(); return; }
    if (plan.close) { under = false; shut('pop'); return; }     /* 뒤로 가기는 시트째 닫는다 — 기록 칸은 하나다 */
    if (plan.back) { ignore++; try { history.back(); } catch (e) { ignore--; } }      /* 고아 칸 — 한 칸 더 물러선다 */
  }

  /* 저장소 고르개(폰, 판단 28·25) — 길게 누르기나 시트 머리 칩이 연다. 아래에서 뜨는 판 하나와 그 막 */
  function openPick(from){
    var b = board();
    if (!b || pk) return;
    build();
    var scrim = D.createElement('div'), root = D.createElement('div'), list, at = 0;
    scrim.className = 'secscrim';
    root.className = 'secpick'; root.setAttribute('role', 'menu'); root.setAttribute('aria-label', '저장소 고르기');
    root.innerHTML = '<div class="sechandle" aria-hidden="true"></div>' + pickHtml(b, now().repo, NAME());
    D.body.appendChild(scrim); D.body.appendChild(root);
    D.body.classList.add('secpicking');            /* 떠 있는 ＋ 가 고르개 줄을 가리지 않게 */
    pk = {root: root, scrim: scrim, from: from || null};
    hist('pickOpen');
    list = Array.prototype.slice.call(root.querySelectorAll('.secmi'));
    list.forEach(function(x, i){ if (x.getAttribute('aria-checked') === 'true') at = i; });
    if (list[at]) list[at].focus({preventScroll: true});
    scrim.addEventListener('click', function(){ dropPick(); });
    root.addEventListener('click', function(e){
      var x = e.target && e.target.closest ? e.target.closest('.secmi') : null;
      if (x) { e.preventDefault(); pickKey(x.getAttribute('data-key')); }
    });
    root.addEventListener('keydown', function(e){ if (e.key === 'Escape') { e.preventDefault(); dropPick(); } });
  }
  /* 고르개만 닫는다(뒤로 가기가 이미 칸을 걷었다) */
  function shutPick(){
    var p = pk;
    pk = null;
    if (!p) return;
    if (p.root.parentNode) p.root.parentNode.removeChild(p.root);
    if (p.scrim.parentNode) p.scrim.parentNode.removeChild(p.scrim);
    D.body.classList.remove('secpicking');
    if (p.from && p.from.isConnected && p.from.focus) p.from.focus({preventScroll: true});
  }
  /* 막·Esc — 고르개와 그 칸을 걷는다 */
  function dropPick(){ if (!pk) return; shutPick(); hist('pickClose'); }
  /* 골랐다 — 고르개의 칸을 걷은 뒤 그 조수를 시트에 세운다(닫혀 있었으면 연다) */
  function pickKey(key){
    shutPick();
    hist('pickClose');
    ssSet(KREPO, key);
    after(function(){
      if (on) { pin = key; tview = null; why = ''; render(); return; }
      open('pick', {repo: key});
    });
  }

  /* 끌기(판단 27·30) — 손잡이와 머리의 빈 곳. 방향 판정 8px, 가로가 먼저면 놓아준다. 안 움직이고 떼면 두 높이를 오간다 */
  function dragStart(e){
    if (!on || !sheet || e.button > 0 || sd) return;
    var t = e.target;
    if (t && t.closest && t.closest('button,a,input,textarea,select')) return;
    sd = {y0: e.clientY, x0: e.clientX, h0: shownH, t: [[e.timeStamp, e.clientY]], lock: false, moved: false, id: e.pointerId, el: e.currentTarget};
    try { e.currentTarget.setPointerCapture(e.pointerId); } catch (x) { /* 붙잡기 못 함 */ }
  }
  function dragMove(e){
    if (!sd || e.pointerId !== sd.id) return;
    var dy = e.clientY - sd.y0, dx = e.clientX - sd.x0;
    if (!sd.lock) {
      if (Math.abs(dy) < SLOP && Math.abs(dx) < SLOP) return;
      if (Math.abs(dx) > Math.abs(dy)) { sd = null; return; }
      sd.lock = true; box.classList.add('drag');
    }
    sd.moved = true;
    e.preventDefault();
    setH(Math.max(0, Math.min(roomOf(), sd.h0 - dy)));
    sd.t.push([e.timeStamp, e.clientY]);
    if (sd.t.length > 6) sd.t.shift();
  }
  function dragEnd(e){
    if (!sd || (e && e.pointerId !== sd.id)) return;
    var s = sd, a, b, v, r;
    sd = null;
    box.classList.remove('drag');
    if (!s.moved) { setDet(det === 'low' ? 'high' : 'low'); hist('height'); return; }
    a = s.t[0]; b = s.t[s.t.length - 1];
    v = (b[1] - a[1]) / Math.max(1, b[0] - a[0]);
    if (e && typeof e.timeStamp === 'number' && e.timeStamp - b[0] > STILL_MS) v = 0;      /* 멈췄다 뗐다 — 튕김이 아니다 */
    r = snap(shownH, vvH(), v);
    if (r === 'close') { shut('drag'); return; }
    setDet(r);
    hist('height');
  }
  function dragCancel(){ if (!sd) return; sd = null; box.classList.remove('drag'); setDet(det); }
  function wireSheet(){
    [box.querySelector('.sechandle'), box.querySelector('.sechead'), box.querySelector('.niw-head')].forEach(function(t){
      t.addEventListener('pointerdown', dragStart);
      t.addEventListener('pointermove', dragMove);
      t.addEventListener('pointerup', dragEnd);
      t.addEventListener('pointercancel', dragCancel);
    });
  }

  /* 조수 단추 길게 누르기(판단 28) — 고르개만 뜨고(시트는 안 연다) 진동 10ms. 그 누름의 click 은 먹는다 */
  function holdWire(){
    D.addEventListener('pointerdown', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-sec-hold]') : null;
      swallow = null; eatTill = 0;                 /* 새 누름 — 길게 누른 뒤의 click 은 이미 지났다(손가락이 고르개 위에서 떼면 단추에 안 온다) */
      if (!b || !phone() || e.button > 0) return;
      clearTimeout(hd && hd.tm);
      hd = {el: b, x: e.clientX, y: e.clientY, dx: 0, dy: 0, at: Date.now(), fired: false, tm: 0};
      var me = hd;
      me.tm = setTimeout(function(){
        if (hd !== me || !hold(Math.max(holdMs(), Date.now() - me.at), me.dx, me.dy)) return;      /* 타이머가 500ms 를 채웠다 — 시계 눈금에 지지 않게 */
        me.fired = true; swallow = me.el;
        try { if (W.navigator && navigator.vibrate) navigator.vibrate(BUZZ); } catch (x) { /* 진동 없음 */ }
        openPick(me.el);
      }, holdMs());
    }, true);
    D.addEventListener('pointermove', function(e){
      if (!hd || hd.fired) return;
      hd.dx = e.clientX - hd.x; hd.dy = e.clientY - hd.y;
      if (Math.sqrt(hd.dx * hd.dx + hd.dy * hd.dy) > SLOP) { clearTimeout(hd.tm); hd = null; }
    }, true);
    /* 길게 누른 손가락을 뗄 때 뒤따르는 click 은 어디에 떨어지든 먹는다 — 고르개가 손가락 밑에서 올라오므로 그 click 이 고르개 줄을 고른다
       (사본 하네스 실측 — 터치 650ms 누름 뒤 click 이 `.secmi` 에 떨어져 저장소를 고르고 시트를 열었다). 뗀 뒤 잠깐만 먹는다 */
    function up(){ if (hd) { if (hd.fired) eatTill = Date.now() + EAT_MS; clearTimeout(hd.tm); hd = null; } }
    D.addEventListener('pointerup', up, true);
    function holdCancel(){ up(); swallow = null; eatTill = 0; }      /* OS 가 손짓을 가져갔다 — 타이머만 걷고 먹을 click 도 없다 */
    D.addEventListener('pointercancel', holdCancel, true);
    D.addEventListener('click', function(e){
      var late = Date.now() < eatTill, hit = !!swallow && e.target && e.target.closest && e.target.closest('[data-sec-hold]') === swallow;
      if (!swallow && !late) return;
      swallow = null; eatTill = 0;
      if (hit || late) { e.preventDefault(); e.stopImmediatePropagation(); }
    }, true);
    D.addEventListener('contextmenu', function(e){
      if (phone() && e.target && e.target.closest && e.target.closest('[data-sec-hold]')) e.preventDefault();
    }, true);
  }

  /* ── 열고 닫기 ── */
  /* 앞 종류를 칠한다 — 조수 부분과 새 이슈 몸을 가른다(web/secwin.css `.k-new`) */
  function setKind(){
    if (!box) return;
    box.classList.toggle('k-new', kind === 'new');
    if (nbox) nbox.hidden = kind !== 'new';
    box.setAttribute('aria-label', kind === 'new' ? '새 이슈 창' : NAME() + ' 창');
  }
  /* 열을 연다 — 데스크톱은 오른쪽 패널, 폰은 아래 시트 `d` 높이(조수 낮은·새 이슈 높은) */
  function openCol(d){
    on = true;
    sheet = phone();
    clearTimeout(hideT);
    box.hidden = false;
    box.classList.remove('in');
    box.classList.toggle('secsh', sheet);           /* `.sheet` 은 메뉴 시트(web/sheet.js)의 이름이라 쓰지 않는다 */
    if (sheet) {                                 /* 아래에서 — 막 없이, 떠 있는 ＋ 는 숨긴다(판단 24·25·29) */
      D.body.classList.add('secsheet');
      det = d;
      box.classList.add('drag'); setH(0); void box.offsetWidth; box.classList.remove('drag');
      setDet(d);
      hist('open');
    } else {
      box.style.height = ''; box.style.bottom = '';
      if (!calm()) { void box.offsetWidth; box.classList.add('in'); }
    }
    layout();
  }
  /* 열을 닫는다 — 조수·새 이슈 공용 몸. 초점은 부른 쪽이 돌린다 */
  function shutCol(how){
    var wasSheet = sheet;
    closeMenu(false);
    if (wasSheet && how !== 'pop' && how !== 'leave') hist('close');      /* × ·끌어 닫기·단추 — 제 칸을 스스로 걷는다(판단 48) */
    on = false;
    focusWant = null;
    tview = null;
    pin = undefined; pinWant = null;
    ssSet(KON, null);
    kind = 'sec'; under = false;
    if (wasSheet) {                               /* 아래로 내려간 뒤 감춘다 — 움직임 줄이기면 바로 */
      D.body.classList.remove('secsheet');
      setH(0);
      hideT = setTimeout(function(){ if (!on) { box.hidden = true; box.classList.remove('secsh'); sheet = false; setKind(); } }, calm() ? 0 : DUR);
    } else { box.hidden = true; setKind(); }
    box.classList.remove('in');
    src = 'about:blank';
    if (frame) goFrame('about:blank');
    layout();
    tell();
  }
  function open(how, opts){
    opts = opts || {};
    if (!isHost()) return false;
    build();
    if (opts.repo != null) { pin = opts.repo; pinWant = opts.repo; tview = null; }       /* 볼 것으로 연 조수 — 탭 기억은 안 바꾼다 */
    if (!on) {
      if (opts.repo == null) { pin = undefined; pinWant = null; }          /* 열 때 정한다(now) */
      kind = 'sec'; under = false; setKind();
      openCol('low');
      if (!sheet) ssSet(KON, '1');
      origin = opts.origin || null;
      glowWant = true;
      tell();
    } else if (kind === 'new') {                  /* 새 이슈가 앞 — 닫고(글 남음) 조수를 앞에 세운다(설계서 8절 넷째 줄) */
      endNew('swap');
      kind = 'sec'; under = false; setKind();
      if (sheet) setDet('low');
      else ssSet(KON, '1');
      origin = opts.origin || origin;
      glowWant = true;
      layout();
      tell();
    }
    focusWant = opts.focus && !sheet ? here() : null;           /* 폰은 열 때 자판을 부르지 않는다 — 글 칸을 누르면 높은 높이로 오른다(판단 26) */
    render();
    if (W.wdSec && W.wdSec.ask) W.wdSec.ask();      /* 열 때 한 번 — 묻기는 한 번에 하나이고 새 고리를 두지 않는다 */
    return true;
  }
  /* 조수를 닫는다 — 앞 종류가 조수일 때만 열을 닫는다 */
  function close(how){
    if (!on || !box || kind !== 'sec') return;
    var had = box.contains(D.activeElement) || D.activeElement === frame;
    shutCol(how);
    if (how !== 'leave' && (had || how === 'key')) {
      if (origin && origin.isConnected && origin.focus) origin.focus({preventScroll: true}); else blurOut();
    }
    origin = null;
  }
  function toggle(how, opts){ if (on && kind === 'sec') { close(how); return false; } return open(how, opts); }
  /* 앞 종류를 닫는다(끌어 닫기·뒤로 가기·떠나기) */
  function shut(how){ if (kind === 'new') closeNew(how); else close(how); }

  /* ── 새 이슈 창(이슈 #20485 판 2 3-1) ── */
  /* 문서 `d` 를 든 iframe — 이 문서부터 같은 출처 iframe 을 두 겹까지 찾는다 */
  function frameOf(d, root, depth){
    var fs = (root || D).querySelectorAll('iframe'), i, x;
    for (i = 0; i < fs.length; i++) {
      try {
        x = fs[i].contentDocument;
        if (x === d) return fs[i];
        if (x && (depth || 0) < 2) { var y = frameOf(d, x, (depth || 0) + 1); if (y) return y.ownerDocument === D ? y : fs[i]; }
      } catch (e) { /* 다른 출처 */ }
    }
    return null;
  }
  /* 보던 화면 문서 — 셸이면 앞 칸, 아니면 이 문서 */
  function screenDoc(){
    if (shell) {
      var dk = W.wdDesk, id = dk && dk.front ? dk.front() : null, f = id != null ? D.getElementById('desk-f-' + id) : null;
      try { if (f && f.contentDocument && f.contentDocument.body) return f.contentDocument; } catch (e) { /* 다른 출처 */ }
    }
    return D;
  }
  function screenPath(){
    var d = screenDoc(), l;
    try { l = d.defaultView.location; } catch (e) { l = location; }
    return appPath(l.pathname, l.search, WDB);
  }
  /* 새 이슈 스크립트를 한 번 싣는다 — 셸 문서·화면 문서 어디서나 같은 자산 */
  function loadNew(done){
    if (W.WdNewIssue && W.WdNewIssue.attach) { done(); return; }
    nWait.push(done);
    if (nLoad) return;
    var url = W.wdNewIssueUrl, sc;
    function fail(){ nLoad = 0; nWait = []; if (nbody) nbody.innerHTML = '<p class="ni-hint niw-err" role="alert">새 이슈 창을 받지 못했다 — 새로 고친 뒤 다시 연다</p>'; }
    if (!url) { fail(); return; }
    nLoad = 1;
    sc = D.createElement('script');
    sc.src = WDB + url;
    sc.onload = function(){ nLoad = 2; var q = nWait.splice(0); if (W.WdNewIssue && W.WdNewIssue.attach) q.forEach(function(f){ f(); }); else fail(); };
    sc.onerror = fail;
    (D.head || D.body).appendChild(sc);
  }
  function envOf(opts){
    return {base: WDB, screen: screenDoc, back: screenPath, close: closeNew, open: follow, shell: shell, doc: D,
            origin: function(){ return nOrigin; }, phone: phone, sheet: function(){ return on && sheet; }, raise: raiseSheet,
            q: opts.q || '', files: opts.files || null, how: opts.how || ''};
  }
  function openNew(opts){
    opts = opts || {};
    if (!hostNew()) { var u = upper(); return u && u.newIssue ? u.newIssue(opts) : false; }
    build();
    var was = on && kind === 'new', q = opts.q || '', plan = kindPlan('openNew', {on: on, kind: kind, under: under}), at;
    if (!was) {
      at = here();
      if (opts.origin && opts.origin !== at.el && opts.origin.ownerDocument) {
        at = {el: opts.origin, fr: opts.origin.ownerDocument === D ? null : frameOf(opts.origin.ownerDocument)};
      }
      nOrigin = at;
      if (plan.column === 'open') openCol('high');
      else { secDet = det; if (sheet) setDet('high'); }
      kind = 'new'; under = plan.under; setKind();
      if (!sheet) layout();
      tell();
    }
    if (was && q === nQ && W.WdNewIssue && W.WdNewIssue.focus) { W.WdNewIssue.focus(); return true; }   /* 열린 채 — 글 칸으로만(판단 15) */
    nQ = q;
    if (opts.files) nPend = opts.files;
    loadNew(function(){
      if (!(on && kind === 'new')) return;
      var en = envOf(opts);
      en.files = nPend; nPend = null;           /* 창 속이 서기 전에 놓은 파일 */
      W.WdNewIssue.attach(nbody, en);
    });
    return true;
  }
  /* 창 속에 닫힘을 알린다 — 글 남김 알림·실패 상태 끝내기는 창 속 몫이다 */
  function endNew(how){ try { if (W.WdNewIssue && W.WdNewIssue.onClose) W.WdNewIssue.onClose(how); } catch (e) { /* 창 속 오류가 닫기를 막지 않는다 */ } }
  function closeNew(how){
    if (!hostNew()) { var u = upper(); if (u && u.closeNew) u.closeNew(how); return; }
    if (!on || !box || kind !== 'new') return;
    var had = box.contains(D.activeElement), plan = kindPlan('closeNew', {on: on, kind: kind, under: under});
    endNew(how);
    nQ = null;
    if (plan.column === 'keep') {                 /* 조수가 뒤에 있었다 — 앞으로 돌아온다. 폰은 앞 높이로 */
      kind = 'sec'; under = false; setKind();
      if (sheet) setDet(secDet || 'low');
      layout(); tell(); render();
    } else shutCol(how);
    giveBackNew(had, how);
  }
  /* 닫은 뒤 초점(설계서 11절) — 초점이 창 안이었거나 바탕으로 떨어졌을 때만. 연 자리, 보이는 「새 이슈」 단추, 앞 칸 차례 */
  function giveBackNew(had, how){
    var o = nOrigin, a = D.activeElement, fb, f;
    nOrigin = null;
    if (how === 'leave' || how === 'swap' || how === 'done' && !had) return;
    if (!(had || how === 'key' || !a || a === D.body)) return;
    try {
      if (o && o.el && shown(o.el)) {
        if (o.fr) { o.fr.focus(); if (o.fr.contentWindow) o.fr.contentWindow.focus(); }
        o.el.focus({preventScroll: true});
        return;
      }
      fb = seenNew(D) || seenNew(screenDoc());
      if (fb) {
        f = fb.ownerDocument === D ? null : frameOf(fb.ownerDocument);
        if (f) { f.focus(); if (f.contentWindow) f.contentWindow.focus(); }
        fb.focus({preventScroll: true});
        return;
      }
    } catch (e) { /* 다른 출처 — 아래로 */ }
    blurOut();
  }
  function seenNew(d){
    var xs = d && d.querySelectorAll ? d.querySelectorAll('[data-wd-new]:not([data-ni-q])') : [], i;
    for (i = 0; i < xs.length; i++) if (shown(xs[i]) && xs[i].getClientRects().length) return xs[i];
    return null;
  }
  function toggleNew(o){
    if (!hostNew()) { var u = upper(); return u && u.toggleNew ? u.toggleNew(o) : false; }
    if (on && kind === 'new') { closeNew(o && o.how); return false; }
    return openNew(o);
  }
  function isNewOpen(){
    if (!hostNew()) { var u = upper(); return !!(u && u.isNewOpen && u.isNewOpen()); }
    return on && kind === 'new';
  }
  /* 놓은 파일을 열린 창에 건넨다 — 닫힌 창을 놓기로 여는 것은 이슈 목록의 갈고리 몫이다 */
  function newFiles(fs){
    if (!hostNew()) { var u = upper(); if (u && u.newFiles) u.newFiles(fs); return; }
    if (!(on && kind === 'new')) return;
    if (W.WdNewIssue && W.WdNewIssue.files) W.WdNewIssue.files(fs); else nPend = fs;      /* 창 속이 아직 실리는 중 — 붙을 때 건넨다 */
  }
  /* 「새 이슈」 단추를 칠한다 — 열린 동안 눌린 꼴(`aria-pressed`·`on`). 채운 링크(`data-ni-q`)는 켬끔이 아니라 칠하지 않는다 */
  function paintNew(){
    var hw = hostW(), open = false;
    try { open = !!(hw && hw.wdSecWin.isNewOpen()); } catch (e) { open = false; }
    Array.prototype.forEach.call(D.querySelectorAll('[data-wd-new]:not([data-ni-q])'), function(a){
      a.setAttribute('role', 'button');
      a.setAttribute('aria-pressed', open ? 'true' : 'false');
      a.classList.toggle('on', open);
    });
  }
  function hasFiles(e){ var t = e.dataTransfer && e.dataTransfer.types; return !!t && Array.prototype.indexOf.call(t, 'Files') >= 0; }
  /* 모든 문서에서 도는 몫 — `[data-wd-new]` 누름, 열린 창으로 건네는 놓기, 칠하기(번들이 모든 화면에 싣는다) */
  function newWire(){
    D.addEventListener('click', function(e){
      if (e.defaultPrevented || e.button > 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
      var a = e.target && e.target.closest ? e.target.closest('[data-wd-new]') : null;
      if (!a || shell) return;                     /* 셸 문서의 레일·＋ 판은 셸(`web/desk.js` `fabAct`)이 받는다 */
      var how = e.detail === 0 ? 'key' : 'click', q = a.getAttribute('data-ni-q');
      var fab = D.getElementById('fabtog'); if (fab) fab.checked = false;
      e.preventDefault();
      if (q != null) openNew({origin: a, q: q, how: how}); else toggleNew({origin: a, how: how});
    }, true);
    function over(e){
      if (e.defaultPrevented || !hasFiles(e) || !isNewOpen()) return;      /* 제 놓는 칸이 먼저 받았으면 비킨다(설계서 14절) */
      e.preventDefault();
      if (e.type === 'drop') newFiles(e.dataTransfer.files);
    }
    W.addEventListener('dragover', over);
    W.addEventListener('drop', over);
    var hw = hostW();
    try { if (hw && hw !== W) hw.addEventListener('wd:secwin', paintNew); } catch (e) { /* 다른 출처 */ }
    W.addEventListener('wd:secwin', paintNew);
    paintNew();
  }

  /* 여닫음을 알린다 — 조수 단추가 눌린 꼴을 칠한다(작업 9) */
  function tell(){
    try { if (typeof W.dispatchEvent === 'function' && typeof CustomEvent === 'function') W.dispatchEvent(new CustomEvent('wd:secwin', {detail: {open: on, kind: kind, newOpen: on && kind === 'new'}})); }
    catch (e) { /* 알릴 곳이 없다 */ }
  }
  /* 포커스를 본문 쪽으로 — 창은 그대로(판단 21) */
  /* 글 칸 Esc(web/sessionchat.js) — 본문으로 나온 뒤, 이슈 창이 열려 있으면 다음 Esc 한 번은 창을 닫지 않고 초점을 그리로 옮긴다(web/issuewin.js
     `fromSec`, 이슈 #20445 — 「Esc 두 번이면 이슈 창으로」). 닫을 때의 `blurOut` 갈래는 표시를 달지 않는다 */
  function escOut(){
    blurOut();
    try {
      /* 칸 하나 꼴 셸(`wdDesk.solo`)이면 이슈 창은 앞 칸의 문서에 있다 */
      var dk = shell && W.wdDesk, f = dk && dk.solo ? D.getElementById('desk-f-' + dk.front()) : null, iw = (f ? f.contentWindow : W).wdIssueWin;
      if (iw && iw.isOpen && iw.isOpen() && iw.fromSec) iw.fromSec();
    } catch (e) { /* 이슈 창 없음 */ }
  }
  function blurOut(){
    if (shell) {
      var dk = W.wdDesk, id = dk && dk.front ? dk.front() : null, f = id != null ? D.getElementById('desk-f-' + id) : null;
      if (f) { try { f.focus(); if (f.contentWindow) f.contentWindow.focus(); } catch (e) { /* 다른 출처 */ } return; }
    }
    var m = D.querySelector('main') || D.body;
    if (!m) return;
    if (!m.hasAttribute('tabindex')) {
      m.setAttribute('tabindex', '-1');
      m.addEventListener('blur', function drop(){ m.removeAttribute('tabindex'); m.removeEventListener('blur', drop); });
    }
    m.focus({preventScroll: true});
  }
  /* 창 속 링크(`/secretary` 밖)는 본문 쪽에서 연다 — 셸이면 칸, 보통 쪽이면 이 창 */
  function follow(href){
    var dk = W.wdDesk;
    if (shell && dk && dk.open) { dk.open(new URL(href, location.href).href, 'link'); return; }
    /* 폰 시트의 기록 칸 위에서 떠나면 그 칸을 갈 곳으로 바꿔 끼운다(크게 보기와 같은 꼴) — 안 그러면 같은 쪽 두 칸이 남는다 */
    var plan = sheet && on ? historyPlan('big', {state: W.history ? history.state : null, open: true}) : {};
    if (plan.replace) { under = false; shut('leave'); location.replace(href); return; }
    location.href = href;
  }
  function raise(){ raiseSheet(); }                /* 글 칸 초점(web/sessionchat.js) — 폰 시트는 높은 높이로, 데스크톱 패널은 할 일이 없다 */
  /* 크게 보기(판단 23) — 지금 창에 선 대화. 조수가 없으면 그 저장소의 시작 화면 */
  function big(){
    var h = now(), url = tview ? tview.url : h.sec ? h.sec.url : START + (h.repo != null ? '?repo=' + encodeURIComponent(h.repo) : ''), dk = W.wdDesk;
    if (shell && dk && dk.open) { close('leave'); dk.open(new URL(WDB + url, location.href).href, 'link'); return; }
    /* 폰(판단 47) — 시트의 기록 칸을 그 대화로 바꿔 끼운다: 뒤로 가면 보던 화면, 시트는 닫힌 채 */
    var plan = sheet ? historyPlan('big', {state: W.history ? history.state : null, open: true}) : {};
    close('leave');
    if (plan.replace) location.replace(WDB + url); else location.href = WDB + url;
  }

  /* ── 손잡이·머리 누름·키 ── */
  function wire(){
    grip.addEventListener('pointerdown', function(e){
      if (e.button > 0) return;
      drag = {x: e.clientX, w: used || want};
      try { grip.setPointerCapture(e.pointerId); } catch (x) { /* 붙잡기 못 함 */ }
      grip.classList.add('drag');
      e.preventDefault();
    });
    grip.addEventListener('pointermove', function(e){
      if (!drag) return;
      want = clampW(drag.w + (drag.x - e.clientX));
      layout();
    });
    function end(){
      if (!drag) return;
      drag = null;
      grip.classList.remove('drag');
      want = used || want;                 /* 좁아 묶인 폭을 그대로 남긴다 — 보이지 않던 값을 적지 않는다(M2) */
      lsSet(KW, want);
    }
    /* OS 가 손짓을 가져갔다(pointercancel) — 끌던 폭을 적지 않고 끌기 전 폭으로 되돌린다(이슈 #149 그물, #20276).
       뒤따르는 lostpointercapture 는 `drag` 가 비어 아무것도 안 한다 */
    function cancel(){
      if (!drag) return;
      want = drag.w;
      drag = null;
      grip.classList.remove('drag');
      layout();
    }
    grip.addEventListener('pointerup', end);
    grip.addEventListener('pointercancel', cancel);
    grip.addEventListener('lostpointercapture', end);
    grip.addEventListener('keydown', function(e){
      var n = keyStep(used || want, e.key);
      if (n === null || e.altKey || e.ctrlKey || e.metaKey) return;
      e.preventDefault(); e.stopPropagation();
      want = n; layout(); want = used || want; lsSet(KW, want);
    });
    box.addEventListener('click', function(e){
      var t = e.target, x;
      if (!t || !t.closest) return;
      if (t.closest('[data-secwin-x]')) { e.preventDefault(); close(e.detail === 0 ? 'key' : 'click'); return; }
      if (t.closest('[data-niw-x]')) { e.preventDefault(); closeNew(e.detail === 0 ? 'key' : 'click'); return; }
      if (t.closest('[data-secwin-chip]')) { e.preventDefault(); if (sheet) openPick(el.chip); else openMenu('repo'); return; }
      if (t.closest('[data-secwin-temps]')) { e.preventDefault(); openMenu('temp'); return; }
      if (t.closest('[data-secwin-back]')) { e.preventDefault(); tview = null; el.chip.focus(); focusWant = here(); render(); return; }
      if (t.closest('[data-secwin-big]')) { e.preventDefault(); big(); return; }
      if (t.closest('[data-secwin-start]')) { e.preventDefault(); start(); return; }
      x = t.closest('.secmi');
      if (x && menu) { e.preventDefault(); choose(x); }
    });
    /* 고르개 키(판단 21) — 위·아래(끝에서 돈다)·Home·End, Enter·Space 는 단추 누름, Esc·Tab 은 닫기. 셸·화면 키로 새지 않게 여기서 멈춘다 */
    /* 새 이슈 창 안의 `n`(셸 문서는 키 층이 없다) — 글 칸 밖이면 글 칸으로. 화면 문서는 키 층이 같은 일을 한다 — 여기서 막아 두 번 안 받게 */
    box.addEventListener('keydown', function(e){
      if (kind !== 'new' || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.defaultPrevented) return;
      var t = e.target, kb = W._kb0, c = kb && kb.ch ? kb.ch(e) : (e.code === 'KeyN' ? 'n' : '');
      if (c !== 'n' || (t && t.closest && t.closest('input,textarea,select,[contenteditable]'))) return;
      e.preventDefault(); e.stopPropagation();
      if (W.WdNewIssue && W.WdNewIssue.focus) W.WdNewIssue.focus();
    });
    box.addEventListener('keydown', function(e){
      if (!menu || e.isComposing) return;
      var list = items(), i = list.indexOf(D.activeElement), n = -1;
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeMenu(true); return; }
      if (e.key === 'Tab') { closeMenu(false); return; }
      if (e.key === 'ArrowDown') n = i < 0 ? 0 : (i + 1) % list.length;
      else if (e.key === 'ArrowUp') n = i < 0 ? list.length - 1 : (i - 1 + list.length) % list.length;
      else if (e.key === 'Home') n = 0;
      else if (e.key === 'End') n = list.length - 1;
      else return;
      e.preventDefault(); e.stopPropagation();
      if (list[n]) list[n].focus();
    });
    /* 판 밖을 누르면 닫는다 — 연 단추의 누름은 그 단추가 닫는다 */
    D.addEventListener('pointerdown', function(e){
      if (!menu || !e.target || el.menu.contains(e.target) || menu.opener.contains(e.target)) return;
      closeMenu(false);
    }, true);
  }

  W.wdSecWin = {
    open: open, close: close, toggle: toggle,
    isOpen: function(){ return on; },                /* 열이 열렸다(종류 무관) — 이슈 창 `reserve` 가 본다 */
    isSecOpen: function(){ return on && kind === 'sec'; },
    newIssue: openNew, closeNew: closeNew, toggleNew: toggleNew, isNewOpen: isNewOpen, newFiles: newFiles, hostsNew: hostNew,
    host: isHost,                                   /* 창을 짓는 문서인가 — 조수 공용 스크립트의 누름이 묻는다(web/secretary.js `win`) */
    blurOut: blurOut, escOut: escOut, follow: follow, raise: raise,
    width: function(){ return on ? used : 0; },
    reserve: function(px){ reserved = Math.max(0, Number(px) || 0); relayout(); },   /* 0 이면 되돌린다 */
    pure: pure
  };

  function boot(){
    newWire();
    if (!isHost() && !hostNew()) return;
    /* 쪽을 다시 읽었는데 시트·고르개 칸에 서 있다 — 칸을 비우고 다시 열지 않는다(판단 49) */
    hist('load');
    W.addEventListener('popstate', onPop);
    W.addEventListener('pageshow', function(e){
      if (!e || !e.persisted || !on || !sheet) return;     /* 뒤로 돌아온 쪽(bfcache)에 시트가 열린 채다 — 닫고 칸을 비운다 */
      under = false; shut('leave'); hist('load');
    });
    if (vv()) vv().addEventListener('resize', refit);
    holdWire();
    W.addEventListener('resize', function(){ if (sheet) refit(); else relayout(); });
    watchRail();
    /* 고르개가 열린 채 창 속(iframe)을 누르면 — 문서의 누름 잡기는 iframe 안을 못 본다. 포커스가 그리로 간 것으로 안다(M4) */
    W.addEventListener('blur', function(){
      setTimeout(function(){ if (menu && frame && D.activeElement === frame) closeMenu(false); }, 0);
    });
    if (W.wdSec && W.wdSec.on) W.wdSec.on(function(){ render(); });
    /* 탭에 남은 열림(판단 22) — 데스크톱만. 폰은 다음 쪽에서 다시 열지 않는다(판단 49). 조수 대화 쪽에서는 안 살린다(`restoreHere`) */
    if (isHost() && restoreHere(ssGet(KON), phone(), shell, secPage())) open('restore', {});
  }
  if (D.body) boot(); else D.addEventListener('DOMContentLoaded', boot);
})();
