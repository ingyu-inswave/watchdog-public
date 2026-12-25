"""관제소 채팅방 보기(이슈 #605) — 채팅 방 화면(`/assist/chat`, 옛 `/chat`) 전용 CSS·JS.

`chat.render_page` 가 화면 본문에 `CHAT_CSS`(style 태그 통째)와 `<script>{CHAT_JS}</script>` 를
싣는다. 셸 번들(`ui.SHELL_JS_PARTS`)에 넣지 않는 이유는 모든 화면이 이 짐을 지고 가기
때문이다 — `livediff.py`·`issue_file.py` 의 화면 전용 상수와 같은 자리다.
계약은 `specs/2026-09-15-chat-room-view.md`.
"""
import ui

# ── 설계 메모(JS 안에 한국어 `//` 주석을 두지 않는 이유는 livediff.LIVE_JS 머리 주석과 같다 —
#    설명은 여기, 화면에 나갈 한국어는 스크립트 맨 위 `T` 표 한 곳) ─────────────────────────
#
# 실리는 순서: `chat.render_page` 가 본문 끝에 이 스크립트를 싣고, 셸 번들(`ui.SHELL_JS_URL` —
# SUBMIT_GUARD_JS·FRAG_JS)은 그 **뒤** `</body>` 앞에 선다. 그래서
# - 공간 목록은 FRAG_JS 가 나중에 바꿔 끼운다 → 거르기는 document 위임이다. SWR 재조회가
#   카드를 통째로 갈아 끼우면 친 글자가 사라지므로, `.chat-cols` 의 자식 교체를 지켜보다
#   새 입력칸에 마지막 값을 되살리고 고른 공간 행을 목록 스크롤 안으로 끌어온다.
# - `pageshow` 재계산은 setTimeout 0 으로 미룬다 — 가드의 pageshow 가 뒤에 등록돼 나중에
#   돌며 `.chat-send` 를 풀어 버리므로, 그 뒤에 0건이면 다시 끈다. 가드가 잠근 동안
#   (`data-guard`)은 손대지 않는다 — 전송 중 버튼을 되살리면 연타가 된다.
# - 체크 상태는 뒤로가기 폼 복원으로 change 없이 돌아올 수 있어 시작·load·pageshow 에 센다.
#
# 스크롤은 전부 `.chat-log` 안에서 계산한다(scrollIntoView·focus 스크롤 금지 — 페이지를
# 끌고 간다). 첫 자리는 rAF·fonts.ready·load 에서 다시 잡되, 사람이 로그를 만지면
# (wheel·touch·pointer·key) 또는 검색·더 보기가 자리를 옮기면 멈춘다.
#
# 검색: 정규식을 쓰지 않는다 — 사용자 글자를 패턴으로 옮기면 이스케이프 실수가 곧 결함이다.
# toLowerCase 가 길이를 바꾸는 글자(İ 등)는 원래 글자로 두어 인덱스를 맞춘다. 표시는 텍스트
# 노드를 쪼개 `mark.chat-mark` 로 감싸고, 지울 때 텍스트 노드로 되돌린 뒤 normalize 한다.
# 첫 현재 결과는 **지금 보이는 창 가운데에 가장 가까운** 맞은 메시지다(맨 아래에 있으면
# 최신) — 글자를 더 쳐도 현재 결과가 여전히 맞으면 자리를 옮기지 않는다. IME 조합 중
# Enter(isComposing·229)는 무시한다 — 한글 확정 Enter 가 결과 이동으로 먹히면 안 된다.
#
# 이전 더 보기: 창 위에 보이던 첫 메시지를 앵커로 잡고 DOM 을 다 바꾼 뒤(이음새 날짜선
# 제거·chat-cont·버튼 자리 교체·검색 재적용) 앵커의 화면 위치 차이만큼 scrollTop 을 더한다
# — 늘어난 높이만 더하면 이음새에서 지운 날짜선 높이만큼 어긋난다. 이미 있는 이름의
# 메시지는 버리고(짝 없는 날짜선도) 그만큼 건수 증가에서 뺀다.
#
# 드래그로 글자를 고른 뒤의 클릭은 체크를 토글하지 않는다. `e.detail` 이 0 인 클릭
# (키보드 Space)은 막지 않는다 — 다른 곳에 선택이 남아 있어도 키보드 고르기는 산다.
#
# 전송 줄이기: 폼은 불러온 메시지마다 hidden 넷(msg_all·at·sender·text)을 싣는데 POST 상한이
# 64KB(`MAX_POST_BYTES`)라 「이전 더 보기」 몇 번이면 413 으로 아무것도 저장되지 않는다
# (50건×한글 400자 ≈ 167KB 실측). submit 순간에 **안 고른 메시지의 넷을 disabled** 로 빼고
# (서버는 msg_all 인덱스로 짝을 맞추므로 고른 것끼리 순서가 그대로 남는다), 구독 버튼이면
# 체크박스까지 메시지 입력을 전부 뺀다. 엔트리 목록은 submit 이벤트 뒤에 만들어지므로 여기서
# 빼면 된다. 되살림은 setTimeout 0 과 pageshow(bfcache 복귀) — 우리가 끈 것만
# (`data-chat-off`) 되살린다: 서버가 disabled 로 그린 전달됨 체크박스를 풀면 안 된다.
# `e.submitter` 가 없는 브라우저는 전달로 본다(안 고른 넷만 빠진다 — 전달은 그대로 된다).
CHAT_CSS = """<style>
/* 채팅방 보기(이슈 #605) — 새 이름은 전부 chat- 접두다. 공용 클래스(row·btn·meta…)는
   chat- 셀렉터 **안의 한정자로만** 쓴다: 맨 규칙으로 두면 전 화면이 영향을 받는다. */
.chat-cols{display:grid;grid-template-columns:minmax(0,1fr);column-gap:10px;align-items:start}
@media (min-width:900px){
  .chat-cols{grid-template-columns:minmax(220px,300px) minmax(0,1fr)}
}
/* 빈 방 안내(#760 G1-25)는 두 칸일 때만 선다 — 한 칸이면 공간 목록 맨 끝에 붙어
   가리킬 옆 칸이 없고, 목록 끝까지 내려야 보이는 자리라 안내 노릇도 못 한다. */
@media (max-width:899.98px){
  .chat-noroom{display:none}
}
/* ── 공간 목록 ─────────────────────────────────────────────── */
/* 공간 거르기 칸은 공용 `.fbox`(ui.filter_box, 이슈 #20007 판 3) — 카드 머리 아래 숨 한 줄만 여기서 */
.chat-cols .fbox{margin:6px 0 2px}
/* 목록 뒤에 수집 밑줄(.meta)이 온다 — `.rows` 의 음수 아래여백(-11px)은 카드의
   마지막 목록을 전제한 값이라 그대로 두면 밑줄이 마지막 행 위로 올라탄다. */
.chat-spaces.rows{margin:6px -12px 0;border-bottom:1px solid var(--border);overflow-y:auto}
.chat-spaces.rows~.meta{margin-top:8px}
.chat-spaces .chat-space{gap:8px;padding:7px 12px}
/* `.row{display:flex}` 가 UA 의 [hidden] 을 이긴다 — 거르기가 숨긴 행은 여기서 끈다. */
.chat-spaces .chat-space[hidden]{display:none}
.chat-space .row-main{display:flex;align-items:baseline;gap:6px;min-width:0}
.chat-space-name{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
  font-size:calc(13.5px * var(--uz, 1));font-weight:600}
.chat-space-type{flex:none;padding:0 6px;border:1px solid var(--border);border-radius:999px;
  color:var(--muted);font-size:calc(10.5px * var(--uz, 1));font-weight:650;line-height:1.5}
.chat-space-at{flex:none;margin-left:auto;color:var(--muted);font-size:calc(11.5px * var(--uz, 1));
  white-space:nowrap;font-variant-numeric:tabular-nums}
.chat-spaces .chat-space.sel{background:var(--surface-2);box-shadow:inset 3px 0 0 var(--accent)}
.chat-space.sel .chat-space-name{color:var(--accent)}
/* 좁은 화면(한 칸)에서 방이 열려 있으면 목록이 방을 화면 밖으로 밀지 않게 조인다.
   :has() 를 모르는 브라우저는 상한 없이 종전처럼 선다. 좁은 쿼리 밖에 두지 마라 —
   :has(.chat-room) 가 명시도를 하나 더 얹어 넓은 화면의 뷰포트 기준 상한까지 이긴다. */
@media (max-width:899.98px){
  .chat-cols:has(.chat-room) .chat-spaces{max-height:34vh}
}
@media (min-width:900px){
  .chat-cols .chat-spaces{max-height:max(200px,calc(100vh - 250px))}
}
/* ── 방 머리·검색 ───────────────────────────────────────────── */
.chat-room>.card-head{flex-wrap:wrap;row-gap:6px}
.chat-room>.card-head>.card-title{flex:1 1 180px}
.chat-search{display:flex;align-items:center;gap:4px;flex:0 1 330px;min-width:0;margin-left:auto}
.chat-search .chat-q{flex:1 1 auto;width:auto;min-width:0;margin:0;padding:6px 10px;font-size:calc(14px * var(--uz, 1))}
.chat-hits{flex:none;min-width:3.4em;text-align:center;color:var(--muted);font-size:calc(12px * var(--uz, 1));
  white-space:nowrap;font-variant-numeric:tabular-nums}
.chat-search .btn{flex:none;display:inline-flex;align-items:center;justify-content:center;
  min-width:34px;min-height:34px;padding:0;border:1px solid var(--border);
  background:var(--surface-2);color:var(--text);font-size:calc(16px * var(--uz, 1))}
@media (max-width:560px){.chat-search{flex:1 1 100%}}
/* 16px 미만 입력은 iOS 가 포커스 때 확대한다 · 터치 표적은 44px(ui.CSS 머리말 계약) */
@media (pointer:coarse){
  .chat-search .chat-q{font-size:calc(16px * var(--uz, 1))}
  .chat-search .btn{min-width:44px;min-height:44px}
}
.chat-ctx{margin:6px 0 0;padding:6px 10px;border-radius:8px;background:var(--surface-2)}
.chat-ctx:empty{display:none}
.chat-ctx a{color:var(--accent);font-weight:650}
/* ── 대화 창 ────────────────────────────────────────────────── */
.chat-form{margin:0}
/* 높이는 뷰포트 기준 — 방 카드(머리·막대 포함)가 한 화면에 들도록 뺀다.
   overflow-anchor:none — 브라우저 스크롤 앵커링이 '이전 더 보기' 뒤의 수동 보정과
   겹쳐 두 번 밀지 않게 끈다(사파리는 원래 앵커링이 없다 — 동작을 한 가지로 맞춘다). */
.chat-log{position:relative;height:calc(100vh - 300px);height:calc(100dvh - 300px);
  min-height:320px;overflow-y:auto;overflow-anchor:none;margin:8px -12px 0;
  padding:4px 12px 12px;background:var(--bg);
  border-top:1px solid var(--border);border-bottom:1px solid var(--border)}
@media (min-width:1180px){
  .chat-log{height:calc(100vh - 262px);height:calc(100dvh - 262px)}
}
.chat-empty-log{margin:0;padding:40px 0;text-align:center}
.chat-older-bar,.chat-newer-bar{display:flex;justify-content:center;padding:8px 0 2px}
.chat-older-bar .btn,.chat-newer-bar .btn{flex:none;display:inline-flex;align-items:center;gap:4px;
  min-height:32px;padding:5px 14px;border:1px solid var(--border);border-radius:999px;
  background:var(--surface);color:var(--text);font-size:calc(13px * var(--uz, 1));font-weight:600;text-decoration:none}
.chat-older-end{padding:6px 0;color:var(--muted);font-size:calc(12px * var(--uz, 1))}
.chat-day{display:flex;align-items:center;gap:10px;margin:16px 0 4px;
  color:var(--muted);font-size:calc(11.5px * var(--uz, 1));font-weight:650}
.chat-day::before,.chat-day::after{content:"";flex:1;border-top:1px solid var(--border)}
.chat-msg{display:flex;margin-top:10px}
.chat-msg.chat-cont{margin-top:3px}
.chat-msg.chat-mine{justify-content:flex-end}
.chat-bubble{position:relative;display:block;max-width:78%;min-width:0;padding:6px 10px 7px;
  border:1px solid var(--border);border-radius:12px;background:var(--surface);
  cursor:pointer;overflow-wrap:anywhere}
.chat-mine .chat-bubble{background:color-mix(in srgb,var(--accent) 13%,var(--surface));
  border-color:color-mix(in srgb,var(--accent) 30%,var(--border))}
.chat-cont .chat-bubble{border-top-left-radius:4px}
.chat-mine.chat-cont .chat-bubble{border-top-left-radius:12px;border-top-right-radius:4px}
/* 체크박스는 안 보이게 두되 포커스는 산다 — hidden 이면 키보드로 고를 길이 없다.
   윤곽선은 키보드 포커스에만(:focus-visible) — 마우스 클릭마다 테두리가 남으면
   선택 표시(chat-on)와 헷갈린다. :has() 미지원이면 전역 :focus-visible 만 남는다. */
.chat-bubble .chat-pick{position:absolute;top:0;left:0;width:1px;height:1px;margin:0;
  opacity:0;pointer-events:none}
.chat-bubble:has(.chat-pick:focus-visible){outline:2px solid var(--accent);outline-offset:2px}
.chat-meta{display:flex;flex-wrap:wrap;align-items:baseline;gap:0 6px;margin-bottom:1px;
  color:var(--muted);font-size:calc(11.5px * var(--uz, 1))}
.chat-sender{color:var(--text);font-size:calc(12.5px * var(--uz, 1));font-weight:650}
.chat-meta time{font-variant-numeric:tabular-nums}
.chat-tag{padding:0 6px;border:1px solid var(--border);border-radius:999px;
  background:var(--surface-2);font-size:calc(10.5px * var(--uz, 1))}
.chat-cont .chat-meta{display:none}
.chat-text{display:block;white-space:pre-wrap;font-size:calc(14px * var(--uz, 1));line-height:1.45}
.chat-text.chat-empty{color:var(--muted);font-size:calc(12.5px * var(--uz, 1));font-style:italic}
.chat-att{display:inline-block;margin-top:4px;padding:0 6px;border:1px solid var(--border);
  border-radius:6px;color:var(--muted);font-size:calc(11.5px * var(--uz, 1))}
/* 전달됨 — 옅게(본문만 muted) + 작은 알약. 알약은 링크라 누르면 이슈로 간다. */
.chat-done .chat-bubble{border-style:dashed;background:transparent;cursor:default}
.chat-done .chat-text{color:var(--muted)}
.chat-done-badge{display:inline-block;margin-top:5px;padding:1px 8px;border-radius:999px;
  background:var(--ok-bg);color:var(--ok);font-size:calc(11px * var(--uz, 1));font-weight:650;text-decoration:none}
@media (hover:hover){
  .chat-bubble:hover{border-color:var(--muted)}
  .chat-done .chat-bubble:hover{border-color:var(--border)}
}
/* 고른 말풍선 — 테두리 + 모서리 체크 표시(MSR ligature, 채움) */
.chat-on .chat-bubble{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
.chat-on .chat-bubble::after{content:"check_circle";position:absolute;top:-8px;right:-8px;
  border-radius:50%;background:var(--surface);color:var(--accent);
  font-family:'Material Symbols Rounded';font-size:calc(18px * var(--uz, 1));line-height:1;font-weight:normal;
  font-style:normal;font-variation-settings:'FILL' 1,'wght' 500,'GRAD' 0,'opsz' 20;
  pointer-events:none}
.chat-mine.chat-on .chat-bubble::after{right:auto;left:-8px}
/* 검색 — 맞은 메시지는 옅은 윤곽, 현재 결과는 진한 윤곽. 선택(box-shadow)과 겹쳐도
   둘 다 보이게 outline 을 쓴다. */
.chat-hit .chat-bubble{outline:1px solid color-mix(in srgb,var(--warn) 55%,transparent);outline-offset:2px}
.chat-cur .chat-bubble{outline:2px solid var(--warn);outline-offset:2px}
mark.chat-mark{padding:0;border-radius:3px;background:var(--warn-bg);color:inherit;
  box-shadow:inset 0 -2px 0 var(--warn)}
/* 이슈에서 연 원문 — 2초 남짓 번쩍인 뒤 옅은 표시가 남는다 */
.chat-hl .chat-bubble{background:color-mix(in srgb,var(--warn-bg) 65%,var(--surface));
  animation:chat-hlbg 2.2s ease-out}
.chat-hl .chat-bubble::before{content:"";position:absolute;inset:-5px;border:2px solid var(--warn);
  border-radius:16px;opacity:.35;pointer-events:none;animation:chat-hlring 2.2s ease-out}
@keyframes chat-hlbg{0%,40%{background:var(--warn-bg)}}
@keyframes chat-hlring{0%,40%{opacity:1;inset:-7px}}
@media (prefers-reduced-motion:reduce){
  .chat-hl .chat-bubble,.chat-hl .chat-bubble::before{animation:none}
}
/* ── 전달 막대 ───────────────────────────────────────────────── */
/* 폼 안 `.btn` 의 전역 flex:1 을 끈다 — 안 끄면 버튼 둘이 막대 폭을 나눠 먹는다.
   이슈 칸은 type 이 없어 전역 입력 규칙(input[type=text]…)이 안 먹으므로 여기서 세운다. */
.chat-bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding-top:9px}
.chat-bar .btn{flex:none;width:auto;display:inline-flex;align-items:center;gap:5px;
  padding:8px 14px;white-space:nowrap}
.chat-bar .btn.chat-sub{border:1px solid var(--border);background:var(--surface-2);color:var(--text)}
.chat-bar .btn.chat-send[disabled]{background:var(--surface-2);color:var(--muted)}
.chat-selcount{flex:1 1 auto;min-width:5em;color:var(--muted);font-size:calc(13px * var(--uz, 1));font-weight:600;
  font-variant-numeric:tabular-nums}
.chat-selcount.chat-some{color:var(--accent)}
.chat-bar input[name=issue]{flex:0 1 110px;width:110px;min-width:0;margin:0;padding:8px 10px;
  border:1px solid var(--border);border-radius:9px;background:var(--surface-2);color:var(--text);
  font-family:inherit;font-size:calc(16px * var(--uz, 1));line-height:1.3}
@media (max-width:560px){.chat-bar .chat-selcount{flex-basis:100%}}
</style>"""

CHAT_JS = ui.BasedJS("""
(function(){
  var T={sel:'건 선택',none:'없음',end:'처음까지 다 불러왔다',retry:'불러오지 못했다 — 다시 시도',cnt:'건'};
  function up(el,sel){return el&&el.closest?el.closest(sel):null;}
  function has(el,cls){return !!(el&&el.classList&&el.classList.contains(cls));}

  /* 공간 거르기는 공용 칸(ui.filter_box + web/filterbox.js 기본 엔진, 이슈 #20007 판 3) — 지우기·Esc·수·0건 줄·Enter(맨 위
     공간 열기)·주소 q 는 모듈 몫이다. 조각이 캐시·뒤 갱신으로 바꿔 끼워지므로 새 칸이 올 때마다 여기서 붙이고, 칸은 빈 채로
     오니 글은 주소 q 에서 되살린다(set → 행 거르기 + 쉰 뒤 행 링크의 q 고침). */
  function urlQ(){
    try{return (new URLSearchParams(location.search).get('q')||'').trim();}catch(_){return '';}
  }
  function adopt(){
    var inp=document.querySelector('.chat-cols [data-wd-filter]');
    if(!inp||inp.hasAttribute('data-chat-seen'))return;
    inp.setAttribute('data-chat-seen','1');
    var sel=document.querySelector('.chat-spaces .chat-space.sel'),box=up(sel,'.chat-spaces');
    if(box&&box.scrollHeight>box.clientHeight){
      var d=sel.getBoundingClientRect().top-box.getBoundingClientRect().top;
      if(d<0||d+sel.offsetHeight>box.clientHeight)box.scrollTop+=d-(box.clientHeight-sel.offsetHeight)/2;
    }
    var f=window.wdFilter&&window.wdFilter.mount(inp),q=urlQ();
    if(f&&q&&!inp.value)f.set(q);
  }
  adopt();
  var cols=document.querySelector('.chat-cols');
  if(window.MutationObserver)new MutationObserver(adopt).observe(cols||document.body,
    cols?{childList:true}:{childList:true,subtree:true});

  var room=document.querySelector('[data-chat-room]'),log=room&&room.querySelector('.chat-log');
  if(!log)return;
  var send=room.querySelector('.chat-send'),selcount=room.querySelector('[data-chat-selcount]');
  var q=room.querySelector('.chat-q'),hits=room.querySelector('.chat-hits');
  var settled=false,target=null,list=[],idx=-1,timer=null,i;

  function relTop(el){
    return el.getBoundingClientRect().top-log.getBoundingClientRect().top-log.clientTop+log.scrollTop;
  }
  function center(el){
    var h=el.offsetHeight,top=relTop(el);
    log.scrollTop=h>=log.clientHeight?top-8:top-(log.clientHeight-h)/2;
  }
  var want=log.getAttribute('data-chat-target');
  if(want){
    var all=log.querySelectorAll('.chat-msg');
    for(i=0;i<all.length;i++)if(all[i].getAttribute('data-msg')===want){target=all[i];break;}
  }
  if(target)target.classList.add('chat-hl');
  function place(){
    if(settled)return;
    if(target)center(target);else log.scrollTop=log.scrollHeight;
  }
  function settle(){settled=true;}
  ['wheel','touchstart','pointerdown','keydown'].forEach(function(n){
    log.addEventListener(n,settle,{passive:true});
  });
  place();
  if(window.requestAnimationFrame)requestAnimationFrame(place);
  if(document.fonts&&document.fonts.ready)document.fonts.ready.then(place);

  function recount(){
    var picks=log.querySelectorAll('.chat-pick'),n=0;
    for(var i=0;i<picks.length;i++){
      var c=picks[i].checked&&!picks[i].disabled,m=up(picks[i],'.chat-msg');
      if(m)m.classList.toggle('chat-on',c);
      if(c)n++;
    }
    if(selcount){selcount.textContent=n+T.sel;selcount.classList.toggle('chat-some',n>0);}
    if(send&&!send.hasAttribute('data-guard'))send.disabled=!n;
  }
  log.addEventListener('change',function(e){if(has(e.target,'chat-pick'))recount();});
  log.addEventListener('click',function(e){
    var t=e.target;
    if(!e.detail||!up(t,'.chat-bubble')||has(t,'chat-pick')||up(t,'a'))return;
    var s=window.getSelection?String(window.getSelection()):'';
    if(s)e.preventDefault();
  });
  recount();
  var form=up(log,'form');
  function restore(){
    var off=room.querySelectorAll('[data-chat-off]');
    for(var i=0;i<off.length;i++){off[i].disabled=false;off[i].removeAttribute('data-chat-off');}
  }
  function trim(e){
    var s=e.submitter,fa=s&&s.getAttribute?s.getAttribute('formaction')||'':'';
    var sub=has(s,'chat-sub')||/\\/chat\\/subscribe(?:[?#]|$)/.test(fa);
    var ms=log.querySelectorAll('.chat-msg');
    for(var i=0;i<ms.length;i++){
      var pick=ms[i].querySelector('.chat-pick');
      if(!sub&&pick&&pick.checked&&!pick.disabled)continue;
      var els=ms[i].querySelectorAll('input');
      for(var j=0;j<els.length;j++){
        var el=els[j],nm=el.name;
        if(el.disabled)continue;
        if(el===pick?!sub:!(nm==='msg_all'||nm==='at'||nm==='sender'||nm==='text'))continue;
        el.disabled=true;el.setAttribute('data-chat-off','1');
      }
    }
    setTimeout(restore,0);
  }
  if(form)form.addEventListener('submit',trim);
  /* 「비우기」(web/keep.js)는 사건 없이 고른 것을 되돌린다 */
  if(form)form.addEventListener('click',function(e){if(up(e.target,'.kp-x'))setTimeout(recount,0);},true);
  window.addEventListener('pageshow',function(){restore();setTimeout(recount,0);});

  function low(s){
    var l=s.toLowerCase();
    if(l.length===s.length)return l;
    var o='';
    for(var i=0;i<s.length;i++){var c=s.charAt(i),d=c.toLowerCase();o+=d.length===1?d:c;}
    return o;
  }
  function unmark(){
    var ms=log.querySelectorAll('mark.chat-mark'),ps=[],i;
    for(i=0;i<ms.length;i++){
      var p=ms[i].parentNode;if(!p)continue;
      p.replaceChild(document.createTextNode(ms[i].textContent),ms[i]);
      if(ps.indexOf(p)<0)ps.push(p);
    }
    for(i=0;i<ps.length;i++)ps[i].normalize();
    var hs=log.querySelectorAll('.chat-hit,.chat-cur');
    for(i=0;i<hs.length;i++)hs[i].classList.remove('chat-hit','chat-cur');
  }
  function markIn(el,ql){
    var w=document.createTreeWalker(el,NodeFilter.SHOW_TEXT,null),nodes=[],n;
    while((n=w.nextNode()))nodes.push(n);
    for(var i=0;i<nodes.length;i++){
      var tx=nodes[i].nodeValue,lt=low(tx),at=lt.indexOf(ql),from=0;
      if(at<0)continue;
      var fr=document.createDocumentFragment();
      while(at>=0){
        if(at>from)fr.appendChild(document.createTextNode(tx.slice(from,at)));
        var mk=document.createElement('mark');
        mk.className='chat-mark';mk.textContent=tx.slice(at,at+ql.length);fr.appendChild(mk);
        from=at+ql.length;at=lt.indexOf(ql,from);
      }
      if(from<tx.length)fr.appendChild(document.createTextNode(tx.slice(from)));
      nodes[i].parentNode.replaceChild(fr,nodes[i]);
    }
  }
  function nearest(){
    var lr=log.getBoundingClientRect(),mid=lr.top+log.clientTop+log.clientHeight/2;
    var best=list.length-1,bd=Infinity;
    for(var i=0;i<list.length;i++){
      var r=list[i].getBoundingClientRect(),d=Math.abs((r.top+r.bottom)/2-mid);
      if(d<=bd){bd=d;best=i;}
    }
    return best;
  }
  function show(scroll){
    for(var i=0;i<list.length;i++)list[i].classList.toggle('chat-cur',i===idx);
    if(hits)hits.textContent=(idx+1)+'/'+list.length;
    if(scroll&&list[idx]){settled=true;center(list[idx]);}
  }
  function run(quiet){
    clearTimeout(timer);timer=null;
    var prev=idx>=0?list[idx]:null,query=q?q.value.trim():'';
    unmark();list=[];idx=-1;
    if(!query){if(hits)hits.textContent='';return;}
    var ql=low(query),ms=log.querySelectorAll('.chat-msg');
    for(var i=0;i<ms.length;i++){
      var parts=ms[i].querySelectorAll('.chat-text,.chat-sender'),hit=false;
      for(var j=0;j<parts.length;j++){
        if(low(parts[j].textContent).indexOf(ql)<0)continue;
        hit=true;markIn(parts[j],ql);
      }
      if(hit){ms[i].classList.add('chat-hit');list.push(ms[i]);}
    }
    if(!list.length){if(hits)hits.textContent=T.none;return;}
    idx=prev?list.indexOf(prev):-1;
    var moved=idx<0;
    if(moved)idx=nearest();
    show(moved&&!quiet);
  }
  function step(d){
    if(timer){run(false);return;}
    if(!list.length)return;
    idx=(idx+d+list.length)%list.length;
    show(true);
  }
  if(q){
    q.addEventListener('input',function(){
      clearTimeout(timer);timer=setTimeout(function(){run(false);},120);
    });
    q.addEventListener('search',function(){if(!q.value)run(false);});
    q.addEventListener('keydown',function(e){
      if(e.isComposing||e.keyCode===229||e.altKey||e.ctrlKey||e.metaKey)return;
      var k=e.key;
      if(k==='ArrowDown'||(k==='Enter'&&!e.shiftKey)){e.preventDefault();step(1);}
      else if(k==='ArrowUp'||(k==='Enter'&&e.shiftKey)){e.preventDefault();step(-1);}
    });
  }
  var pb=room.querySelector('.chat-prev'),nb=room.querySelector('.chat-next');
  if(pb)pb.addEventListener('click',function(){step(-1);});
  if(nb)nb.addEventListener('click',function(){step(1);});
  window.addEventListener('load',function(){
    place();recount();
    if(q&&q.value.trim())run(true);
  });

  function tsMs(s){
    var m=/^(\\d{4}-\\d\\d-\\d\\dT\\d\\d:\\d\\d:\\d\\d)(\\.\\d+)?(Z|[+-]\\d\\d:\\d\\d)?$/.exec(s||'');
    return m?Date.parse(m[1]+(m[2]?m[2].slice(0,4):'')+(m[3]||'Z')):NaN;
  }
  function topVisible(){
    var lim=log.getBoundingClientRect().top+log.clientTop,ms=log.querySelectorAll('.chat-msg');
    for(var i=0;i<ms.length;i++)if(ms[i].getBoundingClientRect().bottom>lim)return ms[i];
    return null;
  }
  function attach(bar,b,chunk){
    var firstOld=log.querySelector('.chat-msg'),anchor=topVisible(),i;
    var aTop=anchor?anchor.getBoundingClientRect().top:0;
    var seen={},olds=log.querySelectorAll('.chat-msg'),dropped=0;
    for(i=0;i<olds.length;i++)seen[olds[i].getAttribute('data-msg')]=1;
    var news=chunk.querySelectorAll('.chat-msg');
    for(i=0;i<news.length;i++){
      if(!seen[news[i].getAttribute('data-msg')])continue;
      news[i].parentNode.removeChild(news[i]);dropped++;
    }
    var days=chunk.querySelectorAll('.chat-day');
    for(i=0;i<days.length;i++){
      if(!has(days[i].nextElementSibling,'chat-msg'))days[i].parentNode.removeChild(days[i]);
    }
    news=chunk.querySelectorAll('.chat-msg');
    var lastNew=news.length?news[news.length-1]:null,fr=document.createDocumentFragment();
    while(chunk.firstChild)fr.appendChild(chunk.firstChild);
    bar.parentNode.insertBefore(fr,bar.nextSibling);
    if(lastNew&&firstOld&&lastNew.getAttribute('data-day')===firstOld.getAttribute('data-day')){
      var pd=firstOld.previousElementSibling,day=firstOld.getAttribute('data-day');
      if(has(pd,'chat-day')&&pd.getAttribute('data-day')===day)pd.parentNode.removeChild(pd);
      var who=firstOld.getAttribute('data-sender');
      var gap=tsMs(firstOld.getAttribute('data-ts'))-tsMs(lastNew.getAttribute('data-ts'));
      if(who&&who===lastNew.getAttribute('data-sender')&&gap>=0&&gap<=300000)
        firstOld.classList.add('chat-cont');
    }
    var n=parseInt(chunk.getAttribute('data-count'),10);
    n=(isNaN(n)?news.length+dropped:n)-dropped;
    var cnt=room.querySelector('[data-chat-count]'),c=cnt?parseInt(cnt.textContent,10):NaN;
    if(n>0&&!isNaN(c))cnt.textContent=(c+n)+T.cnt;
    var before=chunk.getAttribute('data-before')||'';
    if(chunk.getAttribute('data-more')==='1'&&before){
      b.setAttribute('data-before',before);
      b.textContent=b.getAttribute('data-chat-label');
      b.disabled=false;
    }else{
      var end=document.createElement('span');
      end.className='chat-older-end';end.textContent=T.end;
      bar.replaceChild(end,b);
    }
    if(q&&q.value.trim())run(true);
    if(anchor)log.scrollTop+=anchor.getBoundingClientRect().top-aTop;
    settled=true;
  }
  function older(b){
    var bar=up(b,'.chat-older-bar');
    if(!bar||!window.fetch)return;
    if(!b.hasAttribute('data-chat-label'))b.setAttribute('data-chat-label',b.textContent);
    b.disabled=true;
    var u='/fragment/chat-older?space='+encodeURIComponent(log.getAttribute('data-space')||'')
      +'&label='+encodeURIComponent(log.getAttribute('data-label')||'')
      +'&before='+encodeURIComponent(b.getAttribute('data-before')||'');
    fetch(u,{credentials:'same-origin'}).then(function(r){
      if(!r.ok)throw new Error('HTTP '+r.status);
      return r.text();
    }).then(function(h){
      var tpl=document.createElement('template');
      tpl.innerHTML=h;
      var chunk=tpl.content.querySelector('.chat-chunk');
      if(!chunk||chunk.hasAttribute('data-error'))throw new Error('chunk');
      attach(bar,b,chunk);
    }).catch(function(){
      if(!b.isConnected)return;
      b.textContent=T.retry;b.disabled=false;
    });
  }
  room.addEventListener('click',function(e){
    var b=up(e.target,'.chat-older');
    if(b&&!b.disabled)older(b);
  });
})();
""",
    # 접두가 있을 때만 싣는 주소 조각(`ui.BasedJS`) — 원문은 개인 모드 글자 그대로다.
    (("var u='/fragment/chat-older?space='", "var u=@B@+'/fragment/chat-older?space='"),))
