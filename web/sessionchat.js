/* 이슈 화면 세션 대화(이슈 #769 → #807 → #2112) — 입력, 이미지 붙여넣기·끌어다 놓기·고르기, 미리보기, 보내기,
   답 조각 다시 받기. 조각(`/issues/<id>/sessionchat?sid=&stamp=`)은 서버가 세션 기록 파일에서 그린다. 입력칸은 조각
   밖이라 쓰던 글이 안 지워진다. 파일은 형식으로 거르지 않는다 — 이미지 판별은 서버가 앞 바이트로 하고, 이미지가 아닌
   파일(로그·압축)도 받는다(이슈 #2022). 미리보기는 이미지만 그림, 그 밖은 이름 칩이다.
   그리기(이슈 #2112 설계 5.11): 첫 조각과 `.sc-log` 없는 옛 꼴은 통째로 갈아 끼운다. 그 뒤로는 줄마다 열쇠(`data-k`)와
   지문(`data-h`)으로 맞춰(`merge`) 같은 줄은 노드째 두고, 바뀐 줄은 사람 상태(펼침·고른 보기·보는 물음·카드 안 스크롤)를
   옮겨(`carry`) 바꾼다. 머리 칸 `.sc-headx`·지금 줄 자리 `.sc-mid`·모델 줄 `.sc-subx` 는 패널의
   `.sc-headslot`·`.sc-midslot`·`.sc-subslot` 으로 옮긴다.
   조작(판 2, 설계 5.10): 지금 줄·카드·사다리의 `data-act` 단추가 `POST …/sessionchat/<조작>`(`op`)을 부른다. 안 닿음과
   늦음은 붙박이 알림 줄(`.sc-noteslot`, 결정 59), 끄기는 확인 칸(`.sc-confirmslot`, 결정 21)을 거친다. 카드·확인 칸이 선
   동안 작성칸은 접힌다(`.sc-unfold`, 결정 17).
   다시 받기(설계 5.1): 마지막 조각이 `data-wait="1"` 이고 탭이 보이면 `&wait=1` 로 바뀔 때까지 기다리는 요청을 건다 —
   200·304 를 받으면 곧바로 다음 기다림이다(꺼진 세션도 기다린다 — 다른 기기가 깨우면 1초 안에 본다). 아니면(상한 넘김·
   팀 모드) 5초 폴링이고, 탭이 보이고 (세션이 살아 있거나, 보낸 뒤 120초 안이거나, 조각이 직전과 달라졌거나, 세션 목록을
   못 물어봤을 때) 돈다. 보낸 직후는 즉시·2초·5초. 실패하면 5초 뒤 폴링 한 번, 그 답이 다시 `data-wait` 를 정한다. 탭이 숨으면 기다리는 요청을 끊는다.
   지난 조각의 stamp 를 같이 보내 같으면 304 다. 이벤트 스트림은 없다.
   연결 확인(이슈 #20026): 응답이 25초 없으면 걸린 요청을 끊고 기다리지 않는 요청으로 다시 묻고, 5초 안에 안 오면 끊김(`lost`)이다.
   탭에 돌아온 첫 요청도 기다리지 않는 요청이고 5초를 준다. 숨은 동안은 기다린 시간으로 세지 않는다.
   초 세기: 서버는 시작·마감 시각만 `data-t0` 로 주고 여기서 1초마다 센다(그린 직후에도 한 번). 「지금」은 서버 시계로 고친 값이고
   확인이 끊기면 걸린 시간은 그 자리에서 선다(마감은 안 선다).
   지금 상태(이슈 #20026): 조각 뿌리의 신호(`data-sig`)와 연결 상태를 `WDBusy.judge`(`web/busy.js`)에 넣어 판정 하나(`verdict`)를
   얻는다. 초마다, 응답마다, 연결이 바뀔 때마다 `look` 이 다시 판정하고 지금 줄과 폰 부제, 상태 점(`.mk`)을 맞춘다. 점은 넓은 창이면
   지금 줄에, 폰이면 머리 부제와 흐름 끝(도는 도구 줄, 없으면 `.sc-log` 바로 뒤 끝줄)에 서고 움직이는 것은 그 가운데 하나다(`motion`).
   백그라운드 작업 줄(이슈 #20124): 신호에 도는 작업(`sig.bg`)이 있으면 폰은 흐름 맨 끝, 넓은 창은 바닥 칸 `.tk-bgslot` 에 단추 하나가
   선다(`bgSync`). 글은 `web/talkbg.js`(`WDTalkBg`)가 짓고, 폰에서 세션이 그 작업을 기다리는 동안은 그 단추가 끝줄이라 점도 거기 선다.
   묶기는 뿌리(`.sc[data-iid]`)마다 한 번이다(이슈 #1181). 대화 면은 실린 자리에서 뿌리(id `sessionchat`)를 바로
   묶는다 — 흐름 상세 패널에는 세션 대화가 없고 /issues 는 이 스크립트를 싣지 않는다(이슈 #2245). 문서에서 떨어진
   뿌리는 다시 받기·초 세기를 멈춘다(안 멈추면 뿌리를 갈아 끼울 때마다 주기가 하나씩 쌓인다). `window.scBind` 는
   시험이 뿌리를 직접 묶는 길이다.
   대화 면(이슈 #2245, 뿌리 `.sc.talk` — id 는 옛 그대로 `sessionchat`): 흐름 조각을 `data-flow` 에서 받고(`from`·`before`·
   `session` 커서 — `data-frag` 는 전 화면 `frag.js` 가 처음에 받아 갈아 끼우는 이름이라 쓰지 않는다), 흐름 상자 `.sc-body` 가 굴린다. 앞 회차 줄·잘린 앞부분 단추는 커서를 바꿔 stamp 없이 곧바로 받고 보던 줄을
   그대로 둔다. 처음 자리는 `#s-<sid8>` 해시 이음매 아니면 맨 아래(판단 30), 끊기면 지금 줄이 「상태 모름」 + [다시 받기](판단
   40), 받는 세션은 작성 줄 맨 앞 칩(조각의 `.sc-whox` → `.tk-whoslot`)이 여는 시트(`.tk-sheet`)에서 고르고 흐름은 비우지
   않는다. 조각의 탭 상태(`.sc-tabx`)는 머리 `.tk-tabslot` 으로 가고 그 상태 낱말이 대화 링크 이름(「대화 — 종료됨」)이 된다.
   `data-lock` 은 글 칸·보내기를 잠그고, `data-ph` 가 있으면(종료됨·보관 지남) 그것이 입력칸 안내다(#2291). 자판이 올라오면 뿌리를 `visualViewport` 에 맞춘다(판단 39). 면을 오갈 때 흐름 자리·편
   줄·커서를 `sessionStorage` `talk:<iid>` 에 남긴다(16절 29). 팀 모드 대화 면은 폼이 없다 — 보기만 돈다. */
(function(){
  if (typeof window !== 'undefined') { window.scBind = bind; window.scMerge = merge; }

/* 열쇠 맞추기(설계 5.11) — 옛 기록(`old`)을 새 기록(`neu`)의 차례로 맞춘다. 같은 열쇠·같은 지문은 옛 노드를 그대로
   두고(초점·펼침·스크린리더 알림이 흔들리지 않게), 지문이 다르면 사람 상태를 옮겨 새 노드로 바꾼다. 새 열쇠 수를 돌려준다 */
function merge(old, neu){
  var keep = {}, prev = null, added = 0;
  Array.prototype.slice.call(old.children).forEach(function(n){
    var k = n.getAttribute('data-k'); if (k && !keep[k]) keep[k] = n; else n.remove(); });
  Array.prototype.slice.call(neu.children).forEach(function(n){
    var k = n.getAttribute('data-k'), o = k ? keep[k] : null, put = n;
    if (o) { delete keep[k]; if (o.getAttribute('data-h') === n.getAttribute('data-h')) put = o; else carry(o, n); }
    else added++;
    var at = prev ? prev.nextSibling : old.firstChild;
    if (put !== at) old.insertBefore(put, at);
    if (o && put !== o) o.remove();
    prev = put;
  });
  Object.keys(keep).forEach(function(k){ keep[k].remove(); });
  return added;
}
/* 카드 안 스크롤은 문서에 붙은 뒤에야 먹는다 — 그린 쪽이 노드를 넣은 뒤 비운다(`settle`) */
var later = [];
function each(el, s, f){ if (el && typeof el.querySelectorAll === 'function') Array.prototype.forEach.call(el.querySelectorAll(s), f); }
function has(el, c){ return !!(el && el.classList && el.classList.contains(c)); }
/* 한 쌍(같은 열쇠의 옛·새 노드)의 펼침 — `details` 의 open, 도구 줄의 `.open` 과 `aria-expanded`, 대화 면 묶음(`.tb`)의
   `.open` 과 머리 `.tg` 의 `aria-expanded`(묶음에 줄이 더 붙으면 지문이 바뀐다, #2245 판단 8) */
function same(a, b){
  if ('open' in a && 'open' in b && a.tagName === b.tagName) b.open = !!a.open;
  if ((has(a, 'tool') || has(a, 'tb')) && b.classList) {
    var on = has(a, 'open'), t = has(a, 'tb') ? (b.querySelector ? b.querySelector('.tg') : null) : b;
    if (on) b.classList.add('open'); else b.classList.remove('open');
    if (t && t.setAttribute) t.setAttribute('aria-expanded', on ? 'true' : 'false');
  }
}
/* 바뀐 줄로 사람 상태를 옮긴다 — 자기와 안쪽 열쇠 줄의 펼침, 고른 보기(이름·값 짝), 「다른 답」 글(`data-q`), 보는 물음,
   카드 안 스크롤. 없는 API(가짜 DOM)는 건너뛴다 */
function carry(o, n){
  if (typeof window !== 'undefined' && window.WDSent) window.WDSent.carry(o, n);      /* 내 글 옆 그림의 초점(이슈 #20705) */
  same(o, n);
  if (typeof o.querySelectorAll !== 'function' || typeof n.querySelectorAll !== 'function') return;
  var byK = {}, picked = {}, other = {};
  each(n, '[data-k]', function(x){ byK[x.getAttribute('data-k')] = x; });
  each(o, '[data-k]', function(x){ var y = byK[x.getAttribute('data-k')]; if (y) same(x, y); });
  /* 고른 보기는 이름·값 짝으로 옮긴다 — 이름(`cq-<도구 id>-<물음>`)에 카드가 들어 있어 다른 카드로 새지 않는다 */
  each(o, 'input[name]', function(x){ picked[x.name + '\n' + x.value] = x.checked; });
  each(n, 'input[name]', function(x){ var k = x.name + '\n' + x.value; if (k in picked) x.checked = picked[k]; });
  /* 「다른 답」 글·보는 물음·카드 안 스크롤은 같은 카드(`data-tid`)일 때만 — 다른 카드(다른 세션·새 질문)로 새면 첫 물음을
     놓치고 남의 글이 들어간다 */
  var oc = has(o, 'cq') ? o : o.querySelector('.cq'), nc = has(n, 'cq') ? n : n.querySelector('.cq');
  var tid = oc && oc.getAttribute('data-tid');
  if (!tid || !nc || nc.getAttribute('data-tid') !== tid) return;
  each(oc, '.other[data-q]', function(x){ other[x.getAttribute('data-q')] = x.value; });
  each(nc, '.other[data-q]', function(x){ var q = x.getAttribute('data-q'); if (q in other) x.value = other[q]; });
  var tab = oc.querySelector('[role=tab][aria-selected=true]'), qi = tab && tab.getAttribute('data-qi');
  if (qi !== null && qi !== undefined && nc.querySelector('[role=tab][data-qi="' + qi + '"]')) {
    each(nc, '[role=tab]', function(x){ x.setAttribute('aria-selected', x.getAttribute('data-qi') === qi ? 'true' : 'false'); });
    each(nc, '.qpane[data-qi]', function(x){ x.hidden = x.getAttribute('data-qi') !== qi; });
  }
  if (oc.scrollTop) { var top = oc.scrollTop; later.push(function(){ nc.scrollTop = top; }); }
  refocus(oc, nc);
}
/* 갈린 카드 노드에 초점·캐럿을 옮긴다(합격 측정 D1) — 「다른 답」 글(`.other[data-q]`)이나 보기(이름·값 짝)에 초점이 있었으면
   새 노드의 같은 칸에 초점과 고른 범위를 되살린다. 옛 노드가 빠지면 초점이 BODY 로 가니 새 노드를 넣고 카드 맞추기(`cards` —
   서버는 「다른 답」 칸을 숨긴 채 그리고 `cardSync` 가 편다)가 끝난 뒤(`refocused`) 한다 — 숨은 칸에는 초점이 안 간다 */
function refocus(oc, nc){
  var ae = typeof document !== 'undefined' ? document.activeElement : null;
  if (!ae || typeof oc.contains !== 'function' || !oc.contains(ae)) return;
  var to = null, q = ae.getAttribute ? ae.getAttribute('data-q') : null;
  if (has(ae, 'other') && q !== null) to = nc.querySelector('.other[data-q="' + q + '"]');
  else if (ae.name) each(nc, 'input[name]', function(x){ if (!to && x.name === ae.name && x.value === ae.value) to = x; });
  if (!to || typeof to.focus !== 'function') return;
  var s = typeof ae.selectionStart === 'number' ? [ae.selectionStart, ae.selectionEnd] : null;
  focusLater.push(function(){
    to.focus();
    if (s && typeof to.setSelectionRange === 'function') { try { to.setSelectionRange(s[0], s[1]); } catch (x) { /* 고를 수 없는 칸 */ } }
  });
}
function settle(){ var l = later; later = []; l.forEach(function(f){ f(); }); }
var focusLater = [];
function refocused(){ var l = focusLater; focusLater = []; l.forEach(function(f){ f(); }); }

/* 걸린 시간 — 10초 미만은 소수 한 자리, 1분 넘으면 분·초(시안 `sec`) */
function sec(s){ if(s==null) return ''; if(s<10) return (Math.round(s*10)/10).toFixed(1)+'초'; if(s<60) return Math.floor(s)+'초';
  var m=Math.floor(s/60), r=Math.floor(s%60); return m+'분'+(r?' '+r+'초':''); }
function mins(s){ return s>=60 ? Math.floor(s/60)+'분' : Math.max(0,Math.floor(s))+'초'; }
function z(n){ return (n < 10 ? '0' : '') + n; }
function clock(ms, withSec){ var d = new Date(ms); return z(d.getHours()) + ':' + z(d.getMinutes()) + (withSec ? ':' + z(d.getSeconds()) : ''); }
function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
/* 상태 점(`web/shell.css` `.mk`, 서버 `sessionchat.MARK`) — 모양 클래스는 `marks` 가 단다 */
var MARK = '<i class="mk" aria-hidden="true"></i>';
function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }

/* 작성칸 안내(시안 `phText` — 긴 것, 붙박이 줄의 짧은 것)와 힌트(시안 `cmpHint`) */
var PH = {busy: ['지금 보내면 도는 도구가 끝난 뒤 이 턴에 끼어 읽힌다', '도구 뒤에 끼어 읽힌다'],
          gone: ['보내면 세션을 이어 띄운다 — Ctrl+Enter 로 보낸다', '보내면 이어 띄운다'],
          waking: ['지금 보내면 관제소가 들고 있다가 앞 글 다음에 넘긴다', '앞 글 다음에 읽힌다'],      /* 결정 25 */
          card: ['카드와 따로 가는 글 — Ctrl+Enter 로 보낸다', '카드와 따로 가는 글']};
PH.perm = ['권한 요청과 따로 가는 글 — Ctrl+Enter 로 보낸다', '따로 가는 글'];
PH.relay = ['다음 회차에 보낼 글', '다음 회차에 보낼 글'];      /* 대화 면 인계 중(#2245 Task 9) */
var HINT_CARD = '이 글은 카드 답이 아니다 — 카드가 끝난 뒤 읽힌다',
    HINT_PERM = '이 글은 권한 요청의 답이 아니다 — 승인·거절은 승인 화면에서 한다',
    HINT_OFF = '관제소에 닿지 않는 동안 보내면 실패할 수 있다 — 실패하면 글은 칸에 그대로 남는다',
    HINT_UNKNOWN = '상태를 모른 채 보낸다 — 살아 있으면 바로, 멈췄으면 이어 띄운다';
/* 못 불러옴(결정 35, 시안 `ALERT_FETCH`) — 기록 위 알림 상자와 「상태 모름」 지금 줄 */
function alertFetch(at, raw){
  return '<div class="h">' + icon('report_problem') + '대화를 못 불러왔다</div><div class="meta" title="원문: ' + esc(raw) + '">'
    + '관제소에 닿지 못했다(네트워크). 저절로 다시 보는 중이다 — 아래는 ' + at + ' 에 받은 기록이다.</div>'
    + '<button class="btn sm ghost" type="button" data-act="reload" data-keep-label="next">' + icon('refresh') + '지금 다시 보기</button>';
}
var NOW_OFF = '<div class="now" data-kind="unknown"><span class="k idle">' + icon('priority_high')
  + '상태 모름</span><span class="d"><span class="txt">관제소에 닿지 못해 세션 상태를 모른다</span></span></div>';
var NOW_LOADING = '<div class="now" data-kind="loading"><span class="k idle">' + icon('sync')
  + '불러오는 중</span><span class="d"><span class="txt">기록과 상태를 받는 중</span></span></div>';
var NO_ANSWER = '서버가 답하지 않는다(시간 초과)';
var SEND_LOST = '못 보냈다 — 관제소에 닿지 못했다. 글은 칸에 그대로 있다';
/* 대화 면 끊김(판단 40) — 지금 줄 「상태 모름」 + 마지막 200 을 받은 때 + [다시 받기]. 받는 세션 칩은 작성 줄에 그대로 있다.
   대화 탭은 같은 낱말(`TAB_OFF`, 서버 `talkview.tab_html("unknown")` 꼴 — 점 없음) */
function nowLost(at){
  return '<div class="now" data-kind="unknown"><span class="k idle">' + icon('priority_high')
    + '상태 모름</span><span class="d"><span class="txt">'
    + (at ? at + ' 뒤로 새 줄을 못 받았다 — 다시 받는 중. 보내기는 된다' : '관제소에 닿지 못해 세션 상태를 모른다 — 다시 받는 중. 보내기는 된다')
    + '</span></span><span class="acts"><button class="btn sm ghost" type="button" data-act="reload" data-keep-label="next">' + icon('refresh')
    + '다시 받기</button></span></div>';
}
var TAB_OFF = '<span class="st idle" data-kind="unknown" data-word="상태 모름"></span>';
/* 잠긴 입력칸(판단 26, 서버 `talkview.LOCK_FORM`) — 보내기 자리의 띄우기 링크 글과 안내 */
var LOCK_FORM = {none: ['세션 띄우기', '보낼 세션이 없다'], expired: ['새 회차 띄우기', '새 회차로 시작한다'],
                 away: ['', ''],        /* 닿지 않는 PC 의 세션(이슈 #20676) — 띄우기 링크 없이 조각의 `data-lock-why` 만 선다 */
                 shut: ['', '']};       /* 이어 띄울 수도 새 회차를 띄울 수도 없다(이슈 #20808) — 까닭만 선다. 꺼진 조수면 「조수 시작」도(`startSync`) */

/* 조작(판 2) — 손잡이 이름(알림 줄이 「<손잡이> 요청이 …」로 부른다), 알림 줄 글(결정 59), 끄기 확인 칸(시안 `confirmKill`) */
var HANDLE = {stop: '모두 멈춤', 'stop/cancel': '멈춤 취소', kill: '세션 끄기', 'kill-answer': '끄고 답 보내기', card: '답 보내기',
              resend: '다시 보내기', withdraw: '취소'};
/* 조수 대화(이슈 #20111 판 3, 시안 10절 「화면 글(확정)」) — 이름이 든 글은 서버가 그리거나 뿌리 속성으로 준다(이름의 정본은
   `secretary_ledger.NAME`). 손맛은 시안 10절 둘째 표 — 보냈다는 표시 1초, 보내기 둘째 누름 막기 600ms */
var SEC_PH = {sec: '부탁을 쓴다', full: '지금 보내면 차례를 기다린다', gone: '보내면 깨어난다', temp: '이 부탁에 덧붙일 말'};
var SEC_BACK = '돌아가기 · ', SEC_HOME = '이슈', SEC_KEEP = '쓰던 글은 남는다', SEC_SENT = '보냈다', SEC_FROM = 'wd.sec.from';
var SEC_UNKNOWN = '상태 모름', SEC_NOT_YET = '시작 전', SEC_SEE = '볼 것 ';
var SENT_MS = 1000, TWICE_MS = 600;
var MAX_FILES = 20;                 /* 한 번에 붙이는 파일 수 — 서버 `issue_file.MAX_UPLOAD_FILES` 와 같다 */
var FOLD_WAIT = {perm: 1, card: 1, perm_term: 1, wait: 1, ask: 1, still: 1, held: 1, limit: 1};
/* 닫힌 임시 조수의 쓰던 글을 조수 글 칸으로(결정 35) — 거기 글이 있으면 빈 줄 하나 뒤에 덧붙인다. 사진은 붙일 수 있는 만큼만 옮긴다 */
function draftJoin(cur, add){ cur = String(cur || ''); return cur.trim() ? cur.replace(/\s+$/, '') + '\n\n' + add : add; }
function draftTake(nCur, nAdd){ return Math.max(0, Math.min(nAdd, MAX_FILES - nCur)); }
/* 쓰던 글은 기기 저장소(이슈 #20252) — `localStorage` `talk:draft:<이슈>` 에 `{t: 글, at: 쓴 시각 ms}`. 탭 저장소(sessionStorage)에
   두던 것은 폰 설치 앱이 창을 바꾸거나 알림으로 새 창을 열면 사라졌다. 커지지 않게 `DRAFT_DAYS` 일 동안 안 쓴 것과 `DRAFT_MAX` 넘는
   오래된 것은 처음 열 때 버린다(지금 연 이슈 것은 빼고 — 나이는 마지막으로 쓴 때다). 옛 탭 저장소의 맨 글(JSON 아님)은 막 쓴 것으로
   읽는다(한 번 옮긴다) */
var DRAFT_PFX = 'talk:draft:', DRAFT_DAYS = 14, DRAFT_MAX = 40;
/* `f` 는 고치기로 글 칸에 돌아온 첨부 [{id, name, img}](이슈 #20289 판 1 갈림길 8) — 글과 함께 두어 새로 읽어도 돌아온다. 비면 안 싣는다.
   `s` 는 이 글이 대신할 앞 글의 mid(이슈 #20705 「다시 쓰기」), `o` 는 보냈는데 아직 답을 못 받은 글의 열쇠(이슈 #20714) — 있을 때만 싣는다.
   `mark` 는 기기 사이에 잇는 글이 관제소와 마지막으로 맞춘 것 {r 판, g 그때의 꼴, k 열쇠, e 친 때, a 아직 관제소에 없는 진 글}(이슈 #20783,
   `web/draftsync.js`)이다. `at` 은 적은 때라 맞출 때마다 새로워지고 14일 기한에만 쓴다. `press` 는 `once` 로
   보낸 누름의 표, `went` 는 그때 실은 첨부 번호들(그 뒤에 붙인 것과 가른다)이고, 새 파일도 실었으면
   끝에 `+` 가 붙는다(그 파일은 못 되살리니 그대로 다시 보내도 같은 글이 아니다) — 새로 읽은 뒤의 물음과 다시 보내기도 같은 표를 싣는다. 이을 때 답을 기다리는 글은 이 칸이 아니라 말풍선마다의 열쇠(`SENT_PFX`)에
   같은 꼴로 있다 — 창마다 제 것만 적고 지우니 서로 안 덮는다 */
var SENT_PFX = 'talk:sent:';
function draftPack(t, now, f, s, once, mark, press, went){
  var o = {t: String(t), at: +now || 0};
  if (f && f.length) o.f = f.map(draftFile);
  if (s) o.s = String(s);
  if (once) o.o = String(once);
  if (once && press) o.p = press;
  if (once && went) o.w = went;
  if (mark) { o.r = +mark.r || 0; o.g = String(mark.g || ''); o.k = String(mark.k || ''); o.e = +mark.e || 0; if (mark.a) o.a = mark.a; }
  return JSON.stringify(o);
}
/* 글 칸의 첨부 하나 — 번호가 수면 이슈 첨부, `d…` 면 관제소의 초안 자리에 있는 것이다(이슈 #20783, `talkdraft.FID_RE`). `src` 는 이 기기가 올린
   파일의 신원(`srcOf`)이다 — 같은 파일을 든 다른 창이나 새로 읽은 창이 또 올리지 않게 */
/* `talkdraft.GONE` 과 같은 글 */
var FILE_GONE = '글 칸의 첨부가 관제소에 없다. 빼거나 다시 붙인 뒤 보낸다';
var FID = /^(\d+|d[0-9a-f]{16})$/;
function draftFile(x){
  var o = {id: /^d/.test(String(x.id)) ? String(x.id) : +x.id, name: String(x.name || ''), img: !!x.img};
  if (x.size) o.size = +x.size;
  if (x.type) o.type = String(x.type);
  if (x.src) o.src = String(x.src);
  return o;
}
function srcOf(f){ return [f.name, f.size, f.lastModified].join('|'); }
/* 저장된 누름의 표 — 꼴이 틀리면 없는 것으로 친다(서버가 거절해 못 보내게 된다) */
function pressOf(p){
  var hex = /^[0-9a-f]{20}$/, num = /^\d{1,16}$/;
  return p && hex.test(p.dn) && hex.test(p.scr) && (p.dv === undefined || num.test(p.dv)) && num.test(p.pn) && (!p.draft || hex.test(p.draft)) ? p : null;
}
function loserOf(x){ return x && typeof x.t === 'string' && x.t.trim() ? {t: x.t, kind: String(x.kind || ''), at: +x.at || 0} : null; }
function draftUnpack(raw, now){
  if (raw == null || raw === '') return null;
  var o = null;
  try { o = JSON.parse(raw); } catch (x) { o = null; }
  if (o && typeof o === 'object' && typeof o.t === 'string') {
    var f = Array.isArray(o.f) ? o.f.filter(function(x){ return x && FID.test(String(x.id)); }) : [];
    var d = {t: o.t, at: +o.at || 0, f: f};
    if (typeof o.s === 'string' && /^[\w-]+$/.test(o.s)) d.s = o.s;
    if (typeof o.o === 'string' && /^[0-9a-f]{16,32}$/.test(o.o)) d.o = o.o;
    if (d.o && pressOf(o.p)) d.p = o.p;
    if (d.o && Array.isArray(o.w)) d.w = o.w.map(String);
    if (typeof o.g === 'string' && o.g) { d.g = o.g; d.r = +o.r || 0; d.k = String(o.k || ''); if (typeof o.e === 'number') d.e = o.e; if (o.a && (loserOf(o.a.o) || loserOf(o.a.l))) d.a = {o: loserOf(o.a.o), l: loserOf(o.a.l)}; }
    return d;
  }
  return {t: String(raw), at: +now || 0, f: []};
}
/* 버릴 열쇠 — entries: [[열쇠, 저장 글]…](`talk:draft:` 와 `talk:sent:` 것만 본다), now: ms. 빈 글·`DRAFT_DAYS` 일 지난 것, 남은 것이 `DRAFT_MAX` 를
   넘으면 오래된 것부터 */
function draftPrune(entries, now){
  var drop = [], keep = [], old = (+now || 0) - DRAFT_DAYS * 86400000;
  (entries || []).forEach(function(e){
    if (String(e[0]).indexOf(DRAFT_PFX) !== 0 && String(e[0]).indexOf(SENT_PFX) !== 0) return;
    var d = draftUnpack(e[1], now);
    if (!d || (!d.t.trim() && !d.f.length && !d.s && !d.g) || d.at < old) drop.push(e[0]); else keep.push([e[0], d.at]);
  });
  keep.sort(function(a, b){ return b[1] - a[1]; });
  return drop.concat(keep.slice(DRAFT_MAX).map(function(k){ return k[0]; }));
}
/* 버릴 파일 칸(IndexedDB) — entries: [[열쇠, {at}]…], 창마다의 칸(`<이슈>:<창의 열쇠>`, 이슈 #20783)만 본다. 기한과 상한은 쓰던 글과 같다 */
var FILES_KEY = /^\d+:[0-9a-f]{20}$/;
function filePrune(entries, now){
  var old = (+now || 0) - DRAFT_DAYS * 86400000, l = (entries || []).filter(function(e){ return FILES_KEY.test(e[0]); }).map(function(e){ return [e[0], +(e[1] || {}).at || 0]; });
  l.sort(function(a, b){ return b[1] - a[1]; });
  return l.filter(function(e, i){ return i >= DRAFT_MAX || e[1] < old; }).map(function(e){ return e[0]; });
}
/* 임시 조수 끝줄의 갈래(결정 36) — 일하는 중이면 빈 글(줄이 없다), 쉼·답 기다림·끝남·상태 모름 */
function foldWord(o){
  if (!o) return '';
  var k = o.kind;
  if (o.lost || k === 'unknown') return 'unknown';
  if (k === 'idle' || k === 'merge' || k === 'push' || k === 'peer') return 'idle';
  if (FOLD_WAIT[k]) return 'wait';
  return k === 'gone' || k === 'none' ? 'gone' : '';
}
/* 글 칸 안내 고르기(이슈 #20289 판단 5·27) — 앞에서부터 먼저 선 것: 조수 대화 안내(`sec`), 받는 세션이 계정 한도면 그 안내(`lim`),
   판정의 안내(`verdict`), 조각의 안내(`frag` — 종료됨 등), 지금 줄 종류의 안내(`kind`), 폰 빈 칸이면 「보내기 길게 눌러 예약」(`hold`),
   그 밖은 처음 안내(`base`). 잠긴 칸은 잠금 글이 `kind` 로 온다 */
function phPick(o){
  o = o || {};
  return o.relay || o.sec || (!o.locked && o.lim) || (!o.locked && o.verdict) || o.frag || o.kind || (!o.locked && o.hold) || o.base;
}
/* 보내는 때 메뉴의 첫 초점(세션 결정, 이슈 #20300) — 여는 길 `how` 로 가른다. Ctrl+Shift+Enter(`keys`)는 「임시저장」(#20289 판단 18),
   펼침 칸·서랍 칸·보내기 길게 누르기(`open`)는 보이는 「지금 …」 줄(#20300 판단 36 — 일하는 중 「지금 끼워 넣기」, 쉬는 중 「지금 보내기」).
   넘어가기 줄은 그 위라 ↑ 로 간다. 조수 대화는 키로 열면 일하는 중 바닥 「보내고 기다리기」, 쉬는 중 「임시저장」 그대로다. 빈 글은 null(옮기지 않는다) */
function lpFirst(sec, mode, how){
  if (sec) return how ? (mode === 'busy' ? '[data-when=after]' : '[data-when=kept]') : null;
  return how === 'keys' ? '[data-when=kept]' : how ? '[data-when=now]' : null;
}
if (typeof window !== 'undefined') window.scSec = {join: draftJoin, take: draftTake, fold: foldWord, pack: draftPack, unpack: draftUnpack,
                                                   prune: draftPrune, ph: phPick, lpFirst: lpFirst};
var NOTE_UNSTOPPED = '멈춤을 풀고 이 글을 지금 턴에 넣었다 — 세션이 다음 도구 전에 읽는다';
var WD_LATE = '취소하지 못했다 — 이미 세션에 넘어갔다({at}). ';
var NOHOOK_STOP = '이 세션은 「다음 도구 전 멈춤」을 못 받는다(관제소 밖에서 띄웠거나 이 기능 전에 떴다) — 끄는 길만 있다.';
var SEEN_NOTE = '(지금 보이는 것 기준)';      /* 확인 칸의 안 읽은 글은 조각이 읽은 기록 꼬리에서 센다 — 끄기는 기록 전체를 본다 */
/* 목적격 조사 — 끝 글자에 받침이 있으면 「을」 */
function obj(w){ var c = String(w).charCodeAt(w.length - 1) - 0xAC00; return c >= 0 && c < 11172 && c % 28 ? '을' : '를'; }
function unreached(h){
  return esc(h) + ' 요청이 관제소에 닿지 못했다 — 세션은 하던 대로 일한다. 「' + esc(h) + '」' + obj(h) + ' 다시 누른다';
}
function lateNote(name, j){
  var at = esc(j.at || '');
  if (name === 'stop/cancel' && j.late === 'stopped')
    return '「멈춤 취소」가 늦었다 — 턴은 ' + at + ' 에 이미 섰다. 이어 가려면 글을 보낸다';
  if (name === 'stop' && j.late === 'idle')
    return '「모두 멈춤」이 늦었다 — 세션은 ' + (j.at ? clock(j.at, true) + ' 에 ' : '') + '이미 쉬고 있다';
  if (name === 'stop' && j.late === 'waiting') return '「모두 멈춤」이 늦었다 — 세션은 카드·권한 요청의 답을 기다리는 중이다';
  if (j.late === 'gone') return '「' + esc(HANDLE[name]) + '」' + (name === 'stop' ? '이' : '가') + ' 늦었다 — 세션은 이미 꺼졌다';
  if (name === 'resend' && j.late === 'resent') return '「다시 보내기」가 늦었다 — 이 글은 이미 아래에 다시 보냈다';
  if (name === 'withdraw' && j.late === 'failed')
    return '취소할 것이 없다 — 이 글은 이미 전달 안 됨이다' + (at ? '(' + at + ')' : '') + '. 「다시 보내기」로 보낸다';
  return '';
}
/* 카드 — 보이는 보기 이름(시안 `recOf` — 「(Recommended)」·신호등 머리를 뗀다), 물음이 답을 다 갖췄나(시안 `qDone`) */
function recName(l){
  var m = /^(.*?)\s*\((Recommended|권장|추천)\)\s*$/i.exec(l);
  if (m) return m[1];
  var heads = ['\uD83D\uDFE2', '\uD83D\uDFE1', '\uD83D\uDD34'];
  for (var i = 0; i < heads.length; i++) if (l.indexOf(heads[i]) === 0) return l.slice(heads[i].length).replace(/^\s+/, '');
  return l;
}
function qDone(p, other){ return p.length > 0 && (p.indexOf('__other') < 0 || String(other || '').trim().length > 0); }
function confirmHtml(c, kd){
  var q = kd.unread, li = [];
  if (c.nohookStop) li.push(NOHOOK_STOP);
  if (c.card) li.push('질문 카드는 답 없이 닫힌다. 고른 답 「' + esc(c.answer) + '」 는 세션을 이어 띄워 새 글로 넣는다(뜬 뒤 30초쯤).');
  else if (kd.tool) li.push('지금 도는 ' + esc(kd.tool) + ' 은 결과 없이 끊긴다.');
  li.push(q.length ? '아직 안 읽은 글 ' + q.length + '건이 사라진다: ' + q.map(function(m){
      var t = String(m.text || '');
      return (m.who ? esc(m.who) + ' ' : '') + '<q>' + esc(t.length > 40 ? t.slice(0, 40) + '…' : t) + '</q>';
    }).join(', ') + ' — 끈 뒤 그 글에 「다시 보내기」가 붙는다' + SEEN_NOTE + '.'
    : '아직 안 읽은 글은 없다' + SEEN_NOTE + '.');
  if (!c.card) li.push('다음 글은 세션을 이어 띄워 읽는다(뜬 뒤 30초쯤).');
  return '<div class="confirm" role="alertdialog" aria-label="세션 끄기 확인"><p><b>'
    + (c.card ? '세션을 끄고 답을 새 글로 보낸다.' : '세션을 끈다.') + '</b></p><ul>'
    + li.map(function(x){ return '<li>' + x + '</li>'; }).join('') + '</ul>'
    + '<div class="acts"><button class="btn" type="button" data-act="kill-cancel">취소</button>'
    + '<button class="btn risk" type="button" data-act="kill-go">' + icon('stop_circle') + (c.card ? '끄고 답 보내기' : '세션 끄기')
    + '</button></div></div>';
}
/* 맨 아래로 보는 문턱(결정 27) — 기록 끝이 보이는 아래 끝에서 이만큼 안이면 맨 아래를 보고 있는 것이다 */
var SC_BOTTOM_PX = 48;
/* 상태 점의 움직임(이슈 #20026, 손맛 값은 `specs/2026-12-07-busy-motion-mockups/decisions.md` 7절) — 점에서 테가 나와 머물다 옅어진다.
   크기(transform)를 키우지 않고 선 테 둘(안쪽 12px `::before`, 바깥 16px `::after`)의 opacity 만 이어 바꾼다. 화면에 IntersectionObserver 가
   하나라도 있으면(앞 회차 줄, 아직 안 받은 `loading=lazy` 그림, Chrome 의 링크 표본) Chrome 은 transform 움직임을 프레임마다 메인 스레드에서
   다시 계산한다 — 2026-12-07 실측 10초에 스타일 계산 11번이 210번이 됐고 opacity 는 그대로 11번이었다.
   흐름 끝이 `END_PX` 넘게 가려지면 머리 점이 이어받는다 */
var PULSE_MS = 2000, END_PX = 24;
var PULSE = {'::before': [{opacity: 0, offset: 0}, {opacity: 0, offset: .05}, {opacity: 1, offset: .1}, {opacity: 1, offset: .13}, {opacity: 0, offset: .2}, {opacity: 0, offset: 1}],
             '::after': [{opacity: 0, offset: 0}, {opacity: 0, offset: .12}, {opacity: 1, offset: .2}, {opacity: 1, offset: .86}, {opacity: 0, offset: 1}]};
/* 확인 맥박의 사이 — 「20초에 한 번」인데 서버가 붙드는 시간도 20초다. 딱 20초로 묶으면 응답이 조금만 일찍 와도 한 번을 통째로 건너뛴다 */
var BEAT_GAP_MS = 19000;

function bind(root){
  /* 대화 면 뿌리는 팀 모드에 폼이 없다(보기만, 설계 5.13) — 그래도 흐름은 받는다 */
  var talk = has(root, 'talk');
  if (!root || root.dataset.ready || (!talk && !root.querySelector('form.sc-form'))) return;
  root.dataset.ready = '1';
  /* 보낸 직후 보내기⇄멈춤 유예(#2395 리뷰 I3, `stopSync`) — 첫 그리기 전에도 읽히니 맨 위에서 값을 둔다 */
  var SEND_GRACE_MS = 1500, graceAt = 0, graceFrag = false;
  var iid = root.dataset.iid;
  /* 조수 대화(이슈 #20111 판 3) — 뿌리 `data-role`(`sec` 조수·`temp` 임시 조수, 다른 이슈 대화는 없다)과 `data-sec`(조수 번호).
     아래 「조수」 묶음의 일은 모두 `role` 이 있을 때만이고, 다른 이슈 대화는 서랍 줄과 ＋ 수만 더한다 */
  var role = talk ? String(root.dataset.role || '') : '', secN = role ? String(root.dataset.sec || '') : '';
  /* 조수 창 모드(이슈 #20243 작업 6) — 뿌리 `data-secwin`. 흐름 받기 주소에 창 질의를 잇고 본문 쪽(`parent.wdSecWin`)과 손을 잡는다 */
  var secwin = talk && !!root.dataset.secwin;
  var closedNow = false;
  var sel = root.querySelector('[name=sid]');
  var body = root.querySelector('.sc-body');
  var form = root.querySelector('form.sc-form');
  var ta = form ? form.querySelector('textarea[name=text]') : null;
  var pick = form ? form.querySelector('input[type=file]') : null;
  var prev = form ? form.querySelector('.sc-prev') : null;
  var err = form ? form.querySelector('.sc-err') : null;
  var btn = form ? form.querySelector('button[type=submit]') : null;
  var headslot = root.querySelector('.sc-headslot'), midslot = root.querySelector('.sc-midslot');
  var subslot = root.querySelector('.sc-subslot');
  var noteslot = root.querySelector('.sc-noteslot'), confirmslot = root.querySelector('.sc-confirmslot');
  var unfoldBtn = root.querySelector('.sc-unfold');
  var newc = root.querySelector('.sc-newc'), dock = root.querySelector('.sc-dockwrap');
  var files = [];
  var win = typeof window !== 'undefined' ? window : {};
  var BUSY = win.WDBusy, NET = BUSY.NET, BG = win.WDTalkBg;
  /* 붙박이 줄(1180px 미만, shell.css 와 같은 문턱)은 짧은 안내를 쓴다 — 390 폭에서 긴 안내가 잘렸다(이슈 #1181).
     폭이 문턱을 넘나들면 따라 바꾼다. 뿌리에 data-ph-dock 이 있을 때만(전체 화면의 dock) */
  var phDock = root.dataset.phDock, phLong = ta ? ta.placeholder : '', mq = null, block = '';
  function ph(){
    if (!ta) return;
    var narrow = !!(mq && mq.matches) || !!(phone && phone.matches), p = locked() ? null : PH[block];
    var tp = talk && frag ? ((phone && phone.matches && frag.getAttribute('data-ph-n')) || frag.dataset.ph || '') : '';
    /* 판정의 안내가 먼저다(이슈 #20026 판단 12) — 조용하거나 끊긴 세션에 「도구 뒤에 끼어 읽힌다」가 서지 않게. 잠긴 칸은 잠금의 글 */
    /* 조수 대화의 안내(이슈 #20111 시안 10절)가 판정의 안내를 이긴다 */
    /* 받는 세션이 계정 한도면 「계정 여유가 생기면 보낸다」, 폰 빈 칸은 「보내기 길게 눌러 예약」(이슈 #20289 판단 5·27 — `phPick`) */
    var lim = talk && frag && frag.getAttribute && frag.getAttribute('data-lim') === '1' ? root.dataset.phLim || '' : '';
    var hold = talk && !role && phone && phone.matches ? root.dataset.phHold || '' : '';
    /* 넘어가기 확인 칸 동안 「n회차의 첫 글 — 안 써도 된다」, 넘기는 단계 동안 「다음 회차에 보낼 글」(이슈 #20300 판단 7) */
    var rl = relayOn ? relayPh : block === 'frelay' ? PH.relay[narrow ? 1 : 0] : '';
    var v = phPick({relay: rl, sec: secPh(), locked: locked(), lim: lim, verdict: verdict && verdict.ph, frag: tp, kind: p ? p[narrow ? 1 : 0] : '',
                    hold: hold, base: (narrow && phDock) || phLong});
    if (v !== undefined && ta.placeholder !== v) ta.placeholder = v;
  }
  /* 대화 면 폰(판단 32 문턱)과 좁은 창은 짧은 안내 — `PH` 의 둘째 글과 조각의 `data-ph-n`(#2291). 390 폭 글 칸 한 줄에 든다 */
  var phone = talk && win.matchMedia ? win.matchMedia('(max-width:1179px) and (pointer:coarse),(max-width:767px)') : null;
  if (phone && phone.addEventListener) phone.addEventListener('change', look);      /* 안내 글과 점이 서는 자리가 폭을 따른다 */
  if (phDock && win.matchMedia) {
    mq = win.matchMedia('(max-width:1179px)');
    ph();
    if (mq.addEventListener) mq.addEventListener('change', ph);
  }
  var timer = 0, seq = 0, loadErr = false, shown = null, stamp = '', sentPlan = [], drawnAt = 0;
  var frag = null, ctl = null, pollOnce = false, off = false, offMid = null, offSub = null, alertEl = null, okAt = 0;
  var hint = null, newLines = 0, iv = 0;
  /* 연결 확인(이슈 #20026) — `since` 응답을 기다리기 시작한 때(대개 마지막 응답), `pending` 걸린 요청이 있나, `waiting` 그것이 서버가
     붙들어 두는 요청인가, `quick` 다시 묻는 중이라 5초만 기다리나, `resting` 더 물을 것이 없어 주기를 멈췄나(기다리는 시간이 아니다),
     `limT` 요청의 시간 제한, `awayT`·`ret` 탭을 떠난 때와 돌아와 첫 응답을 기다리는 동안({at, t 떠난 때}), `retT` 그 1초 타이머,
     `offT` 끊긴 때. 떠난 때와 끊긴 때는 서버 시계이고 나머지는 화면 시계다 */
  var since = Date.now(), pending = false, waiting = false, quick = false, resting = false, limT = 0;
  var coming = false;                                  /* 응답 머리는 왔고 본문을 받는 중 */
  var awayT = null, ret = null, retT = 0, offT = null;
  /* 판정 재료와 결과 — `sig` 마지막 조각의 신호(`data-sig`, 없으면 null), `gap` 화면 시계와 서버 시계의 차이(모르면 null) */
  /* 집중 보기(이슈 #20741, `web/talkfocus.js` 가 `scApi.focus` 로 넣고 뺀다) — {dot 아래 줄의 점, look(판정, 신호, 시계)}. `swayEl` 은 옮겨 그리는 흐름 */
  var foc = null, swayEl = null, callDot = null;
  var sig = null, gap = null, verdict = null;
  /* 점과 움직임 — `mo` 지금 도는 하나({el, a 테 둘, t0 시작, n 되풀이 수}), `fresh` 방금 응답이 왔다, `beatAt` 마지막 확인 맥박, `endSeen` 흐름 끝이
     보이나, `tailEl` 흐름 끝줄, `bgt`·`bgl` 폰과 넓은 창의 백그라운드 작업 줄, `rm` 기기의 움직임 줄이기,
     `live` 첫 낱말을 읽어 주는 숨은 칸(페이지가 그려 온다), `said` 마지막에 읽은 낱말 */
  var mo = null, fresh = false, beatAt = 0, endSeen = true, tailEl = null, live = root.querySelector('.sc-live'), said = '불러오는 중';
  var bgt = null, bgl = null, bgWait = false, bgslot = talk ? root.querySelector('.tk-bgslot') : null;
  var rm = win.matchMedia ? win.matchMedia('(prefers-reduced-motion:reduce)') : null;
  if (rm && rm.addEventListener) rm.addEventListener('change', look);
  /* 조작 상태 — 도는 조작(하나씩), 알림 줄의 기준 상태(띄운 뒤 첫 조각이 다시 잡는다), 열린 확인 칸, 편 작성칸,
     카드에서 고른 차례(`pickOrder[tid][qi]`, 노드가 갈려도 남는다), 취소하지 못한 글(mid → 시각), 답을 보낸 카드(`sentCard[tid]`) */
  var opBusy = false, noteOn = false, noteBase = null, confirmC = null, confirmShown = '';
  /* 새 세션으로 넘어가기 확인 칸(이슈 #20300, `web/talkrelay.js`)이 섰나와 그동안의 글 칸 안내 */
  var relayOn = false, relayPh = '';
  var unfolded = false, foldWhy = '', foldLabel = '';
  var pickOrder = {}, wdLate = {}, sentCard = {};
  /* 대화 면 — 흐름 커서(`from` 시각 또는 `s:<sid8>`, `before` sid8 → 바이트 위치), 마지막 200 을 받은 때(끊김 글), 커서를 바꿔
     받은 조각이 오면 보던 줄을 지킨다(`keepView`), 처음 자리를 아직 안 잡았다(`placed`)·해시 이음매를 찾아 한 번 더 받는 중
     (`anchor`), 머리 탭 상태 자리·시트·잠금 상태 */
  var from = '', before = {}, got200 = 0, keepView = false, placed = false, anchor = '';
  var tabslot = talk ? root.querySelector('.tk-tabslot') : null, sheet = talk ? root.querySelector('.tk-sheet') : null;
  var whoslot = talk && form ? form.querySelector('.tk-whoslot') : null;
  var lockNow = null, offTab = null, io = null, ioOn = null, launchA = null, lockNote = null, awayWhy = '', awayPc = null;
  /* 처음 자리 재료(판단 30·16절 29) — 주소 해시의 회차(`#s-<sid8>`)와 이 탭에 남긴 자리. 해시를 따라 새로 온 면은 남긴 자리를
     안 쓴다 — 돌아온 면(뒤로 가기·새로 고침)만 쓴다. 남긴 커서는 첫 받기부터 싣는다 */
  var KEY = 'talk:' + iid, saved = null, hashSid = '';
  if (talk) {
    try { hashSid = (/^#s-([0-9a-f]{8})$/.exec(win.location.hash || '') || ['', ''])[1]; } catch (x) { hashSid = ''; }
    try { saved = JSON.parse(win.sessionStorage.getItem(KEY) || 'null'); } catch (x) { saved = null; }
    if (!saved || typeof saved !== 'object' || (saved.session || '') !== (root.dataset.session || '')) saved = null;
    if (saved && hashSid && !revisit()) saved = null;
    if (saved && typeof saved.from === 'string') from = saved.from;
    if (saved && saved.before && typeof saved.before === 'object') before = saved.before;
  }
  function locked(){ return talk && !!form && Object.prototype.hasOwnProperty.call(LOCK_FORM, lockNow || ''); }
  /* 잠긴 채 그린 대화 면 폼에는 보내기 단추가 없다 — 잠금이 풀리면 보일 단추를 숨겨 지어 둔다(`lockSync`) */
  if (talk && form && !btn) {
    btn = document.createElement('button');
    btn.type = 'submit';
    btn.className = 'btn pri';
    btn.innerHTML = icon('send') + ' <span class="sc-lab">보내기</span>';
    btn.hidden = true;
    (form.querySelector('.btns') || form).appendChild(btn);
  }

  /* 뿌리가 문서에서 떨어졌다 — 주기·기다리는 요청·초 세기와 문서 쪽 리스너를 걷는다(떨어진 패널을 붙잡아 두지 않게) */
  function gone(){
    if (root.isConnected !== false) return false;
    clearTimeout(timer); clearTimeout(limT); clearTimeout(retT);
    seq++;                                             /* 여기서 끊는 요청은 실패가 아니다 — 떨어진 패널에 끊김을 그리지 않게 */
    cut();
    moStop();
    if (rm && rm.removeEventListener) rm.removeEventListener('change', look);
    if (iv && win.clearInterval) { win.clearInterval(iv); iv = 0; }
    if (document.removeEventListener) {
      document.removeEventListener('visibilitychange', onVis);
      document.removeEventListener('scroll', onScroll, {capture: true});
    }
    if (io) { io.disconnect(); io = null; }
    if (ro) { ro.disconnect(); ro = null; }
    if (vv && vv.removeEventListener) { vv.removeEventListener('resize', fit); vv.removeEventListener('scroll', fit); }
    if (win.removeEventListener) win.removeEventListener('pagehide', leave);
    seenOff();
    return true;
  }
  function base(){ return '/issues/' + iid + '/sessionchat'; }
  function sid(){ return sel ? sel.value : ''; }
  /* 대화 면 받는 세션 — 사람이 시트·[그 세션 보기]로 고른 적이 없으면(`pinned` false) 숨은 칸은 서버를 따른다: 흐름은 빈 sid 로
     받아 서버 `default_sid` 가 고르게 하고, 그린 조각의 `data-sid` 로 칸을 맞춘다(열어 둔 면에 세션이 새로 뜨거나 인계가 와도
     보내기·카드 답·멈춤이 그 세션으로 간다). `?session=` 보기는 처음부터 고른 것이다 */
  var pinned = talk && !!root.dataset.session;
  function flowSid(){ return talk && !pinned ? '' : sid(); }
  function track(){
    if (!talk || pinned || !sel || !frag) return;
    var s = frag.dataset.sid;
    if (typeof s !== 'string' || s === sel.value) return;
    sel.value = s;
    confirmC = null;                                   /* 옛 받는 세션에 연 끄기 확인 칸이 새 세션을 끄지 않게 */
  }
  /* 받기 주소 — 옛 뿌리는 세션 조각, 대화 면은 흐름 조각(`data-flow`)과 커서 */
  function fragUrl(s){
    if (!talk) return base() + '?sid=' + encodeURIComponent(s);
    var bs = Object.keys(before).map(function(k){ return k + ':' + before[k]; }).join(','), ses = root.dataset.session || '';
    /* 창 모드 흐름 GET 은 쪽 주소의 질의를 물려받지 않는다 — 창 질의를 이어야 서버가 사람 몫 줄로 좁힌다(`ui.secwin_on`) */
    return root.dataset.flow + '?sid=' + encodeURIComponent(s) + (from ? '&from=' + encodeURIComponent(from) : '')
      + (bs ? '&before=' + encodeURIComponent(bs) : '') + (ses ? '&session=' + encodeURIComponent(ses) : '')
      + (secwin ? '&chrome=0&secwin=1' : '');
  }
  function isHeic(f){ return /hei[cf]/i.test(f.type || '') || /\.hei[cf]$/i.test(f.name || ''); }
  function say(msg, fromLoad){ loadErr = !!fromLoad; if (!err) return; err.textContent = msg || ''; err.title = ''; }
  /* 걸린 요청을 끊는다(숨은 탭·세션 바꿈·보낸 뒤 다시 걸기·시간 제한). 부르는 쪽이 먼저 `seq` 를 올린다 — 안 올리면 끊은 것이
     실패로 보인다 */
  function cut(){ if (ctl) { var c = ctl; ctl = null; try { c.abort(); } catch (x) { /* 이미 끝났다 */ } } }

  var SENT_WINDOW = 120;
  function again(ms){ clearTimeout(timer); if (!document.hidden && !gone()) timer = setTimeout(load, ms); }
  function schedule(f, changed){
    clearTimeout(timer);
    if (document.hidden || gone()) return;
    if (f && f.dataset.wait === '1') { sentPlan = []; load(); return; }      /* 기다림 갈래 — 곧바로 다음 기다림 */
    if (sentPlan.length) { again(sentPlan.shift()); return; }
    if (!f) { again(5000); return; }
    // data-sent 는 그릴 때의 값이다. 304 로 같은 조각이 이어지는 동안에도 시간은 흐르니 그린 뒤
    // 지난 초를 더해야 120초 창이 닫힌다.
    var sent = parseInt(f.dataset.sent || '1000000', 10) + (drawnAt ? Math.floor((Date.now() - drawnAt) / 1000) : 0);
    if (changed || f.dataset.live === '1' || f.dataset.asked === '0' || sent <= SENT_WINDOW) again(5000);
    else resting = true;                               /* 안 묻는 동안을 「응답이 없다」로 세지 않는다 */
  }

  /* 연결 상태(`WDBusy` 가 받는 꼴, 서버 시계) — 숨은 탭은 막 돌아온 것과 같다: 떠날 때의 글과 초를 세워 둔다 */
  function conn(){
    var n = Date.now(), g = gap || 0, away = document.hidden && awayT !== null;
    return {t: n - g, ok: (resting ? n : since) - g, lost: off, lostT: offT,
            back: ret ? (coming ? Math.min(n - ret.at, NET.load) : n - ret.at) : away ? 0 : null, backT: ret ? ret.t : awayT};
  }
  /* 응답 머리가 왔다 — 서버는 답했고 본문이 오는 중이다. 본문 몫으로 25초를 새로 준다: 긴 대화의 조각은 커서 느린 신호에서는 10초를 넘기고,
     본문까지 앞 제한으로 재면 매번 처음부터 다시 받아 「상태 모름」에서 못 나온다. 머리만 오고 멎은 길은 이 25초 뒤에 끊긴다 */
  function heads(){
    clearTimeout(limT); clearTimeout(timer);
    since = Date.now(); pending = true; quick = false; coming = true;
    if (!document.hidden) limT = setTimeout(overdue, NET.ask);
  }
  /* 응답이 왔다(200·304, 자리가 없어 `data-wait="0"` 으로 온 200 도) — 기다린 시간을 새로 센다 */
  function heard(){
    clearTimeout(limT); clearTimeout(retT);
    since = okAt = Date.now(); pending = false; quick = false; pollOnce = false; ret = null; coming = false;
    fresh = true;                                      /* 확인 맥박은 이 응답을 얹은 판정이 정한다 — 여기의 `verdict` 는 아직 옛것이다 */
    if (document.hidden) awayT = since - (gap || 0);
  }
  /* 시간 제한이 됐다 — 처음(25초)은 끊고 기다리지 않는 요청으로 다시 묻는다. 다시 물은 것도 5초 안에 안 오면 끊김인데, 그 요청은 다음
     받기까지 살려 둔다(느린 길이면 그 사이에 온다) */
  function overdue(){
    if (document.hidden || gone()) return;
    /* 머리만 오고 본문이 멎은 요청도 곧바로 끊김이다 — 다시 물으면 또 머리만 와서 받지 못하는 채로 「연결은 이어져 있다」가 선다 */
    if (pending && (quick || coming)) { fail(NO_ANSWER); return; }
    since = Date.now() - NET.ask;
    load();
  }
  function fail(raw){
    clearTimeout(limT); clearTimeout(retT);
    if (document.hidden) return;                       /* 돌아오면 어차피 새로 묻는다 — 그려 두면 돌아온 순간 「상태 모름」이 번쩍인다 */
    lost(raw);
    /* 끊긴 동안의 요청은 서버가 붙들지 않으니 10초면 바꿔 건다 — 25초를 다 주면 길이 돌아와도 죽은 연결에 걸린 요청이 그동안 막는다 */
    since = Date.now() - (NET.ask - 15000); pending = false; ret = null;
    pollOnce = true;                                   /* 실패 뒤는 기다리지 않고 5초 뒤 폴링 한 번 */
    again(5000);
  }

  /* 초 세기 — `[data-tk=up]` 은 시작 뒤 지난 초, `[data-tk=due]` 는 마감까지(지나면 「마감 지남 · HH:MM」 + 카드 `late`) */
  function tick(){
    if (gone()) return;
    if (talk && form) pendSweep();                     /* 서버 줄이 선 올리는 중 말풍선을 걷는다(판단 36) — 그린 뒤에도 부른다 */
    /* 탭이 안 숨은 채 타이머째 멈췄다 깼다(노트북 덮개) — 제한 타이머는 남은 만큼 더 늦으니 시계로 알아채고 탭에 돌아온 것과 같이 한다 */
    if (!document.hidden && !resting && !off && Date.now() - since >= (quick ? NET.lost : NET.ask) + 1000) {
      comeBack(BUSY.still(conn()));
      return;
    }
    look();
    if (typeof root.querySelectorAll !== 'function') return;
    var c = conn(), now = c.t, at = BUSY.still(c);     /* 걸린 시간은 확인이 끊기면 서고, 마감은 연결과 상관없이 다가온다 */
    Array.prototype.forEach.call(root.querySelectorAll('[data-tk]'), function(el){
      var t0 = parseInt(el.getAttribute('data-t0'), 10), tk = el.getAttribute('data-tk');
      if (isNaN(t0)) return;
      if (tk === 'up') { var t = sec(Math.max(0, (at - t0) / 1000)); if (el.textContent !== t) el.textContent = t; return; }
      if (tk !== 'due') return;
      var left = (t0 - now) / 1000, h;
      if (left > 0) h = '마감까지 <b>' + mins(left) + '</b>';
      else {
        h = '<b>마감 지남</b> · ' + clock(t0);
        if (el.classList) el.classList.add('late');
        var card = el.closest ? el.closest('.cq') : null;
        if (card) card.classList.add('late');
      }
      if (el.innerHTML !== h) el.innerHTML = h;
    });
  }
  if (win.setInterval) iv = win.setInterval(tick, 1000);

  /* 스크롤(결정 27) — 기록 끝(`.sc-body` 아래 끝)이 보이는 아래 끝(가장 가까운 스크롤 조상, 없으면 문서 — 붙박이가
     그 위를 덮으면 붙박이 위 끝)보다 얼마나 아래에 있나. 그릴 수 없는 자리(숨은 탭·가짜 DOM)면 null */
  function scroller(){
    if (talk) return body;                             /* 대화 면은 흐름 상자만 굴린다(문서는 안 굴린다) */
    for (var el = root.parentElement; el && win.getComputedStyle; el = el.parentElement) {
      var oy = win.getComputedStyle(el).overflowY;
      if ((oy === 'auto' || oy === 'scroll') && el.scrollHeight > el.clientHeight) return el;
    }
    return document.scrollingElement || document.documentElement;
  }
  function view(){
    if (talk) {
      if (!body.clientHeight) return null;              /* 그릴 수 없는 자리(숨은 탭) */
      return {sc: body, gap: body.scrollHeight - body.scrollTop - body.clientHeight - sway(), seen: true};
    }
    if (!body.getBoundingClientRect || !dock) return null;
    var b = body.getBoundingClientRect(), d = dock.getBoundingClientRect();
    if (!b.height && !d.height) return null;
    var sc = scroller(), isDoc = sc === document.scrollingElement || sc === document.documentElement;
    var bottom = Math.min(isDoc ? win.innerHeight : sc.getBoundingClientRect().bottom, d.top);
    return {sc: sc, gap: b.bottom - bottom, seen: b.top < bottom};
  }
  /* 집중 보기가 흐름을 옮겨 그리는 동안(`swayEl`, 0.3초) 아래로 밀린 만큼은 `scrollHeight` 에 더해진다 — 빼지 않으면 맨 아래가 아닌 것으로 읽힌다 */
  function sway(){
    var x = swayEl;
    if (!x || !win.DOMMatrix) return 0;
    try { return Math.max(0, new win.DOMMatrix(win.getComputedStyle(x).transform).m42); } catch (e) { return 0; }
  }
  function toEnd(by){                                 /* by — 사람이 시켰거나 첫 자리다. 읽는 동안(`reading`)의 저절로 내리기만 막는다 */
    if (reading && !by) return;
    stand = null;
    var v = view(); if (talk && !reading) stick = true; held = false; if (v && v.gap > 0) v.sc.scrollTop += v.gap;
  }
  /* 맨 아래 붙들기(대화 면, 이슈 #2293) — 맨 아래로 굴린 뒤 흐름이 늦게 커져도(썸네일·글꼴·카드) 사람이 흐름을 손으로
     만지기 전까지는 맨 아래에 붙어 있다. 붙듦(`stick`)은 맨 아래로 굴릴 때(`toEnd`) 서고, 흐름 상자 안의 손(휠·터치·누르기·
     자판)에 풀리며, 그 뒤 굴림이 맨 아래 문턱 안에 닿으면 다시 선다. 손으로 굴리기 시작한 자리도 아직 문턱 안이라 다시 서니, 손 뒤로(`held`)
     문턱을 벗어나면 또 푼다 — 폰에서 한 번 쓸어 조금 위를 읽는데 바닥 칸 높이가 바뀌면 맨 아래로 튀었다(이슈 #20435). 브라우저 스크롤 앵커링이 낸 굴림은 풀지 않는다(손이 아니다).
     흐름 상자(보이는 칸)와 그 안 조각(내용 높이)의 크기가 바뀌면 붙어 있을 때만 맨 아래로 다시 굴린다 */
  var stick = false, held = false, ro = null, roOn = null;
  /* 집중 보기(이슈 #20741)를 들고 나며 본문이 늘어, 위를 읽던 자리가 맨 아래 문턱 안에 들어왔다 — 사람이 내려온 것이 아니니 다시 굴릴 때까지 맨 아래로
     치지 않는다(`stand` 는 그때의 굴림 자리) */
  var stand = null;
  function standing(){ if (stand !== null && Math.abs(body.scrollTop - stand) > 2) stand = null; return stand !== null; }
  function low(v){ return !!v && v.gap <= SC_BOTTOM_PX && !standing(); }
  function hand(){ stick = false; held = true; }
  /* 여기서 묻기 판(이슈 #20628, web/herask.js)이 열린 동안 — 새 줄이 와도 맨 아래로 따라가지 않고, 조각이 바뀌어도 읽던 줄을 그 높이에 둔다.
     `reading` 은 {key(): 읽던 줄의 열쇠, moved(d): 우리가 굴린 만큼}. 브라우저 스크롤 앵커링에만 맡기지 않는 까닭 — 사파리에는 없고,
     기준 줄이 갈리거나 빠지면 크롬도 놓친다 */
  var reading = null;
  function read(o){
    if (o) { reading = o; stick = false; return; }
    if (!reading) return;
    reading = null;
    var v = view();
    if (v && v.gap < 2) { stick = true; quiet(); }      /* 맨 아래에서 읽던 사람이고 그사이 새 줄이 없었다 */
    endLook(v);
  }
  function spots(){                                    /* 읽던 줄, 그다음은 보이는 줄 — 앞엣것이 없어지면 다음 것으로 잰다 */
    var l = logEl(), b = body.getBoundingClientRect(), out = [], k = reading && reading.key(), x = k && byKey(k);
    if (x) out.push([k, x.getBoundingClientRect().top]);
    each(l, ':scope>[data-k]', function(n){
      var r = n.getBoundingClientRect();
      if (r.height && r.bottom > b.top && r.top < b.bottom) out.push([n.getAttribute('data-k'), r.top]);
    });
    return out;
  }
  function respot(was){
    for (var i = 0, x, d; i < was.length; i++) {
      x = byKey(was[i][0]);
      if (!x || !x.getClientRects().length) continue;
      d = x.getBoundingClientRect().top - was[i][1];
      if (Math.abs(d) >= 0.5) { x = body.scrollTop; body.scrollTop += d; if (reading && reading.moved) reading.moved(body.scrollTop - x); }
      return true;
    }
    return false;
  }
  function onBodyScroll(){
    var v = view();
    if (reading) { endLook(v); return; }
    if (low(v)) stick = true; else if (v && held) stick = false;
    endLook(v);
  }
  /* 흐름 끝이 보이나 — 바뀐 때만 점의 자리를 다시 정한다. 굴림·크기 바뀜·조각을 그린 뒤에만 잰다(초마다 재면 그때마다 배치를 시킨다) */
  function endLook(v){
    if (!v || (v.gap < END_PX) === endSeen) return;
    endSeen = !endSeen;
    look();
  }
  function watchSize(){
    if (!talk || !win.ResizeObserver) return;
    if (!ro) {
      ro = new win.ResizeObserver(function(){ if (gone()) return; if (stick) toEnd(); endLook(view()); });
      ro.observe(body);
    }
    var f = body.firstElementChild;
    if (f === roOn) return;
    if (roOn) ro.unobserve(roOn);
    roOn = f;
    if (f) ro.observe(f);
  }
  if (talk && body.addEventListener) {
    ['wheel', 'touchstart', 'touchmove', 'pointerdown', 'keydown'].forEach(function(t){ body.addEventListener(t, hand, {passive: true}); });
    body.addEventListener('scroll', onBodyScroll, {passive: true});
  }
  function quiet(){ newLines = 0; if (newc) newc.hidden = true; delete root.dataset.scrolled; }
  function follow(was, added){
    if (!was) return;
    if (low(was) && !reading) { toEnd(); quiet(); return; }
    if (was.seen) root.dataset.scrolled = '1';                 /* 흐름 패널 30초 갱신이 이 뿌리를 갈지 않게(flow.js dirty) */
    if (added && newc) {
      newLines += added;
      if (talk) newc.innerHTML = icon('arrow_downward') + '새 줄 ' + newLines;      /* 16절 16 — 흐름 오른쪽 아래 */
      else newc.textContent = '새 줄 ' + newLines + '개';
      newc.hidden = false;
    }
  }
  if (newc) newc.addEventListener('click', function(){ toEnd(true); quiet(); });
  /* 손으로 맨 아래까지 내렸다 — 표지와 칩을 걷는다(안 걷으면 흐름 패널 30초 갱신이 그 뒤로 영영 멈춘다). 스크롤은
     버블되지 않으니 문서에서 capture 로 받고, 표지가 있을 때만 한 프레임에 한 번 잰다 */
  var scrollPend = false;
  function onScroll(){
    if (scrollPend || (root.dataset.scrolled !== '1' && !(newc && !newc.hidden))) return;
    scrollPend = true;
    (win.requestAnimationFrame || function(f){ f(); })(function(){
      scrollPend = false;
      var v = view();
      if (low(v)) quiet();
    });
  }
  if (document.addEventListener) document.addEventListener('scroll', onScroll, {capture: true, passive: true});

  /* 패널 자리로 옮긴다 — 열쇠·지문이 같으면 있던 노드를 두고, 다르면 사람 상태를 옮겨 바꾼다 */
  function slot(s, n){
    if (!s || !n) return;
    var o = s.firstElementChild, k = n.getAttribute('data-k');
    if (o && o.getAttribute('data-k') === k) {
      if (o.getAttribute('data-h') === n.getAttribute('data-h')) { if (n.parentNode) n.parentNode.removeChild(n); return; }
      carry(o, n);
    }
    s.textContent = '';
    s.appendChild(n);
  }
  /* 통째로 갈아 끼우기 — 첫 조각, 세션을 바꾼 뒤, `.sc-log` 없는 옛 꼴 */
  function full(html){
    // 끝난 세션의 대화 접이(#802) — 직전에 대화가 보이고 있었으면(접이가 없었거나 펴
    // 있었으면) 새로 온 접이도 편다. 보던 대화가 다시 그리는 순간 접히면 안 된다.
    var old = body.firstElementChild, of = body.querySelector('details.scfold');
    var wasShown = !!old && (!of || of.open);
    body.innerHTML = html;
    if (wasShown) { var fd = body.querySelector('details.scfold'); if (fd) fd.open = true; }
    frag = body.firstElementChild;
    alertEl = null;
    if (frag && body.querySelector('.sc-log')) {
      slot(headslot, body.querySelector('.sc-headx'));
      slot(midslot, body.querySelector('.sc-mid'));
      slot(subslot, body.querySelector('.sc-subx'));
    }
    if (talk && frag) talkSlots(body);
  }
  /* 대화 면 조각의 받는 세션 칩·시트 몸통·탭 상태를 작성 줄·시트·머리 자리로. 칩 자리가 없으면(팀 모드는 폼이 없다) 흐름에
     남지 않게 떼어 낸다 */
  function talkSlots(f){
    var wx = f.querySelector('.sc-whox');
    if (whoslot) slot(whoslot, wx); else if (wx && wx.parentNode) wx.parentNode.removeChild(wx);
    var sx = f.querySelector('.sc-sheetx');
    /* 열린 시트는 갈지 않는다 — 상태 글이 바쁨·쉼마다 바뀌어 몸통을 갈면 고르던 라디오의 초점이 body 로 빠진다(GC 「열린 시트」).
       닫힌 뒤 오는 조각이 바꾼다. 안 옮긴 몸통은 흐름에 남지 않게 떼어 낸다 */
    if (sheet && sheet.open) { if (sx && sx.parentNode) sx.parentNode.removeChild(sx); }
    else slot(sheet, sx);
    slot(tabslot, f.querySelector('.sc-tabx'));
    tabName();
  }
  /* 대화 링크 이름(#2291) — 탭 상태 칸의 `data-word` 로 「대화 — <상태>」를 `title`·`aria-label` 에 둔다(보이는 것은 점뿐이다) */
  function tabName(){
    var a = tabslot ? tabslot.parentNode : null;
    if (!a || typeof a.setAttribute !== 'function') return;
    var st = typeof tabslot.querySelector === 'function' ? tabslot.querySelector('[data-word]') : null;
    var w = st ? st.getAttribute('data-word') : '', t = '대화' + (w ? ' — ' + w : '');
    if (a.getAttribute && a.getAttribute('aria-label') === t) return;
    a.setAttribute('aria-label', t);
    a.setAttribute('title', t);
  }
  function paint(html){
    var olog = frag ? body.querySelector('.sc-log') : null, was = olog ? view() : null, added = 0, tpl = null, nf = null;
    /* 커서를 바꿔 받은 조각 — 위에 붙은 줄 높이만큼 내려 보던 줄을 그대로 둔다(새 줄 칩은 세지 않는다) */
    var hold = talk && keepView && olog ? {h: body.scrollHeight, t: body.scrollTop} : null;
    /* 새 꼴 판별은 글자 찾기가 아니라 풀어 본 뒤 `.sc-log` 가 있는가로 한다(속성 순서·따옴표에 안 흔들린다) */
    var held0 = talk && placed && olog && !reading && standing();      /* 흐름 끝에 딱 닿은 채면 브라우저 스크롤 앵커링이 조각을 그리며 자리를 옮긴다 — 읽던 줄로 되돌린다 */
    var seat = talk && (reading || held0) && placed && olog ? spots() : null;
    if (olog) {
      tpl = document.createElement('template');
      if (tpl.content) { tpl.innerHTML = html; nf = tpl.content.querySelector('.sc-log') ? tpl.content.firstElementChild : null; }
    }
    var nlog = nf ? nf.querySelector('.sc-log') : null, P = talk && root.tkPair || null, pin = P && olog ? P.pin() : null;
    if (nlog) {
      added = merge(olog, nlog);
      slot(headslot, nf.querySelector('.sc-headx'));
      slot(midslot, nf.querySelector('.sc-mid'));
      slot(subslot, nf.querySelector('.sc-subx'));
      if (talk) talkSlots(nf);
      ['data-at-pc', 'data-hub-pc', 'data-lock-why', 'data-relaunch-pc', 'data-round', 'data-nowhen', 'data-sec-start'].forEach(function(k){ if (nf.getAttribute(k) === null && frag.getAttribute(k) !== null) frag.removeAttribute(k); });      /* 이 PC 의 세션에는 없는 칸 */
      Array.prototype.forEach.call(nf.attributes, function(a){ frag.setAttribute(a.name, a.value); });
    } else full(html);
    if (root.tkCall && root.tkCall.place) root.tkCall.place();      /* 도는 통화의 말은 조각에 없다(이슈 #20871, `web/talkcall.js`) — 자리를 재기 전에 다시 끼운다 */
    if (P) P.place(nlog ? nf : frag, low(was));                  /* 흐름 끝의 내 글과 답(이슈 #20883, `web/talkpair.js`) — 조각 뒤 그릇으로 옮긴다. 높이가 바뀌니 역시 재기 전이다 */
    track();
    settle();
    drawnAt = Date.now();
    graceFrag = false;                                 /* 보낸 뒤 첫 조각이 섰다 — 보내기⇄멈춤 유예의 한 조건(#2395 리뷰 I3) */
    stamp = frag ? (frag.dataset.stamp || '') : '';
    block = frag ? (frag.dataset.block || '') : '';
    sigRead();
    lockSync();
    givenSync();
    noteAge();
    cards();
    refocused();                                       /* 카드 맞추기가 「다른 답」 칸을 편 뒤에 초점을 되살린다(D1) */
    wdMark();
    drawConfirm();
    ph();
    hints();
    fold();
    names();
    foldSync();                                        /* 갈린 배치 이음매에 편 상태를 다시 단다(판단 58) */
    allSync();                                         /* 갈린 도구 줄에 [다 보기]로 받은 전문을 다시 단다(설계 6.5) */
    tick();
    if (!talk) { follow(was, added); return; }
    /* 펴서 읽는 답은 위에 줄이 늘어도 위 끝이 제자리다 — 맨 아래였어도 따라 내리지 않는다 */
    if (pin && pin()) { keepView = false; if (low(was)) quiet(); else if (!hold) follow(was, added); }
    else if (seat && respot(seat)) { if (held0) stand = body.scrollTop; keepView = false; if (!hold) follow(was, added); }      /* 자리는 되굴림이 지키고 `follow` 는 새 줄만 센다(닫으면 칩이 선다). 위에 붙은 앞 줄은 새 줄이 아니다 */
    else if (hold) { keepView = false; body.scrollTop = hold.t + (body.scrollHeight - hold.h); }
    else if (placed) follow(was, added);
    var first = !placed;
    if (first) place();
    if (P && placed) P.arrive(first ? low(view()) : !pin && !hold && !reading && low(was), first);      /* 처음 연 자리가 맨 아래거나, 맨 아래를 보는데 답이 왔다 */
    endLook(view());
    watchSize();
    /* 앞 회차 줄 저절로 받기는 처음 자리를 잡은 뒤에 켠다 — 해시 이음매를 찾는 받기(`from=s:<sid8>`) 동안 흐름은 맨 위라 그 줄이
       보이고, 먼저 켜면 관찰자가 커서를 바꿔 이음매 조각을 낡은 것으로 버린다 */
    if (placed) watchOlder();
    /* 조수 대화를 보는 동안 새 줄이 왔다 — 본 것으로 적는다(이슈 #20111 시안 7절, 「볼 것」이 걷힌다). 처음 그린 조각은 페이지 GET 이 이미 적었다 */
    if (role && added > 0 && seenOk()) secSeen();
    /* 조각을 그렸다 — 내 글 오가기(`web/talkmine.js`, 이슈 #20071)가 앞 회차를 받은 뒤 줄이 섰는지·조각 뿌리 `data-mine` 을 여기서
       본다. `tk:state` 는 상태가 바뀔 때만이라(⋮ 메뉴가 모델 시트를 다시 그린다) 따로 낸다 */
    if (talk && typeof root.dispatchEvent === 'function' && typeof win.CustomEvent === 'function') root.dispatchEvent(new win.CustomEvent('tk:frag'));
  }

  /* ── 대화 면(이슈 #2245) — 처음 자리·커서·잠금·자판·면을 오갈 때 남기기 ─────────────────────────────────────────────── */
  function logEl(){ return body.querySelector('.sc-log'); }
  function byKey(k){ var l = logEl(); return l ? l.querySelector('[data-k="' + String(k).replace(/["\\]/g, '\\$&') + '"]') : null; }
  /* 흐름 상자 안에서 그 줄 머리가 상자 위 끝에서 `off` 만큼 아래에 오게 굴린다 */
  function toLine(el, off){
    if (!el || !el.getBoundingClientRect || !body.getBoundingClientRect) return false;
    stick = false;                                     /* 그 줄에 선다 — 맨 아래에 붙들지 않는다(#2293) */
    body.scrollTop += el.getBoundingClientRect().top - body.getBoundingClientRect().top - (off || 0);
    return true;
  }
  /* 처음 자리(판단 30) — 돌아온 면(뒤로 가기·새로 고침)은 남긴 자리, 해시 `#s-<sid8>` 은 그 회차 이음매(첫 조각에 없으면
     `from=s:<sid8>` 로 한 번 더 받고 거기로), 아니면 맨 아래. 해시가 흐름의 마지막 회차를 가리키면 맨 아래다(이슈 #2377) —
     세션 링크·권한 알림(옛 「지금」 화면도)이 지금 회차 해시를 싣는데, 그 이음매는 회차 첫머리라 방금 일어난 줄이 화면 밖에 남는다 */
  function place(){
    if (anchor) {
      var a = anchor; anchor = ''; placed = true;
      if (!toLine(seamOf(a))) { toEnd(true); quiet(); }
      return;
    }
    if (saved) { var st = saved; saved = null; placed = true; restore(st); return; }
    if (hashSid) {
      var sm = seamOf(hashSid);
      if (sm && lastSeam() === sm) { placed = true; toEnd(true); quiet(); return; }
      if (toLine(sm)) { placed = true; return; }
      if (from !== 's:' + hashSid) { anchor = hashSid; from = 's:' + hashSid; stamp = ''; load(); return; }
    }
    placed = true;
    toEnd(true); quiet();
  }
  function seamOf(s8){ return body.querySelector('[id="s-' + s8 + '"]') || byKey('s:' + s8); }
  /* 흐름의 마지막 이음매(가장 최근 회차) — 없으면 null */
  function lastSeam(){ var l = logEl(), all = l && l.querySelectorAll ? l.querySelectorAll('.seam') : []; return all.length ? all[all.length - 1] : null; }
  function revisit(){
    try { var n = win.performance.getEntriesByType('navigation')[0]; return n.type === 'back_forward' || n.type === 'reload'; }
    catch (x) { return false; }
  }
  /* 편 줄·묶음 — `details` 의 open, 도구 줄·묶음의 `.open`, 이음매 접힘의 `aria-expanded` */
  function isOpen(x){
    return (x.tagName === 'DETAILS' && !!x.open) || has(x, 'open') || (x.getAttribute && x.getAttribute('aria-expanded') === 'true');
  }
  function reopen(x){
    if (x.tagName === 'DETAILS') { x.open = true; return; }
    if (x.classList) x.classList.add('open');
    var t = x.getAttribute('aria-expanded') !== null ? x : (x.querySelector ? x.querySelector('[aria-expanded]') : null);
    if (t) t.setAttribute('aria-expanded', 'true');
  }
  function restore(st){
    (Array.isArray(st.open) ? st.open : []).forEach(function(k){ var x = byKey(k); if (x) reopen(x); });
    if (!st.bottom && st.top && toLine(byKey(st.top), st.off)) return;
    toEnd(true); quiet();
  }
  /* 면을 떠난다(`pagehide`) — 흐름 자리(맨 아래인가, 아니면 상자 맨 위에 걸친 줄 열쇠와 그 어긋남)·편 줄 열쇠·커서 */
  function leave(){
    if (!frag) return;
    var st = {session: root.dataset.session || '', from: from, before: before, open: []}, v = view(), l = logEl();
    /* 배치 세션 펼침은 남기지 않는다(판단 58 「기억 안 함」 — 메모리의 편 sid8 이 정본이다) */
    each(l, '[data-k]', function(x){ if (isOpen(x) && !has(x, 'sfold')) st.open.push(x.getAttribute('data-k')); });
    if (!v || low(v) || !l || !body.getBoundingClientRect) st.bottom = true;
    else {
      var top = body.getBoundingClientRect().top;
      Array.prototype.some.call(l.children, function(x){
        var r = x.getBoundingClientRect ? x.getBoundingClientRect() : null;
        if (!r || r.bottom <= top || !x.getAttribute('data-k')) return false;
        st.top = x.getAttribute('data-k'); st.off = r.top - top; return true;
      });
      if (!st.top) st.bottom = true;
    }
    try { win.sessionStorage.setItem(KEY, JSON.stringify(st)); } catch (x) { /* 저장소를 못 쓴다 — 남기지 않는다 */ }
  }
  /* 커서를 바꿨다 — 기다리던 요청을 끊고 stamp 없이 곧바로 받는다. 그 조각이 오면 보던 줄을 지킨다 */
  function cursor(){ keepView = true; stamp = ''; load(); }
  /* 앞 회차 줄(`[data-act=older]`) — 그 `data-from` 으로. 같은 커서를 거듭 받지 않는다(줄이 보일 때마다 부른다) */
  function older(b){
    var f = b.getAttribute('data-from') || '';
    if (!f || f === from) return;
    from = f; cursor();
  }
  /* 잘린 앞부분 단추(`[data-before]` = `<sid8>:<위치>`) — sid8 마다 작은 값. 받기를 걸었으면 참 */
  function earlier(b){
    var m = /^([0-9a-f]{8}):(\d+)$/.exec(b.getAttribute('data-before') || ''), n = m ? parseInt(m[2], 10) : 0;
    if (!m || (m[1] in before && before[m[1]] <= n)) return false;
    before[m[1]] = n; cursor();
    return true;
  }
  /* 앞 회차 줄이 보이면 저절로 받는다(없으면 누름만) */
  function watchOlder(){
    if (!win.IntersectionObserver) return;
    var b = body.querySelector('[data-act=older]');
    if (b === ioOn) return;
    if (!io) io = new win.IntersectionObserver(function(es){
      es.forEach(function(e){ if (e.isIntersecting && e.target === ioOn && !keepView) older(e.target); });
    }, {root: body});
    if (ioOn) io.unobserve(ioOn);
    ioOn = b;
    if (b) io.observe(b);
  }
  /* 잠금(판단 26) — 조각의 `data-lock` 이 바뀌면 글 칸·클립을 막고 보내기 단추와 띄우기 링크·안내 가운데 하나만 보인다.
     서버는 처음 잠금에 맞는 한 꼴만 그리니 없는 쪽은 여기서 짓는다 */
  function lockSync(){
    if (!talk || !form || !frag) return;
    var lk = frag.dataset.lock || '';
    awaySync(lk);
    roundSync();
    startSync();
    if (lk === lockNow) return;
    lockNow = lk;
    var on = locked(), lf = on ? LOCK_FORM[lk] : null, box = form.querySelector('.btns') || form;
    /* 쓰는 중에 끊겼으면 읽기만 되게 한다 — 못 쓰는 칸은 초점을 잃어 다음 글쇠가 화면의 단축키로 간다 */
    var hold = lk === 'away' && (document.activeElement === ta || ta.readOnly === true);
    ta.disabled = on && !hold;
    if (ta.readOnly !== hold && (hold || ta.readOnly)) ta.readOnly = hold;
    if (hold && bar) quickReset();
    if (pick) pick.disabled = on;
    var clip = pick && pick.closest ? pick.closest('label') : null;
    if (clip) { if (on) clip.setAttribute('aria-disabled', 'true'); else clip.removeAttribute('aria-disabled'); }
    each(q1(form, '.tk-drawer'), 'input[type=file]', function(x){      /* ＋ 서랍의 파일 셋(#2395)도 같이 막는다 */
      x.disabled = on;
      var l = x.closest ? x.closest('label') : null;
      if (l) { if (on) l.setAttribute('aria-disabled', 'true'); else l.removeAttribute('aria-disabled'); }
    });
    btn.hidden = on;
    var a = launchA || form.querySelector('a.btn.pri'), note = lockNote || form.querySelector('.tk-lock');
    if (on && !a && lf[0]) {
      a = document.createElement('a');
      a.className = 'btn pri';
      a.href = base().replace(/\/sessionchat$/, '') + '#launch';
      a.innerHTML = icon('play_arrow') + ' <span class="sc-lab">' + esc(lf[0]) + '</span>';
      box.appendChild(a);
      launchA = a;
    } else if (on && lf[0]) { var lab = a.querySelector('.sc-lab'); if (lab) lab.textContent = lf[0]; }
    if (on && !note) { note = document.createElement('span'); note.className = 'meta tk-lock'; box.appendChild(note); lockNote = note; }
    if (a) a.hidden = !on || !lf[0];
    if (note) { note.hidden = !on; if (on) note.textContent = lf[1] || awayWhy; }
    closedSet(lk === 'closed');
    ph();
  }
  /* 보내면 새 회차가 뜨는 대화(이슈 #20808) — 까닭 한 줄(조각 `data-round`, 서버 `newround.Need.note`)이 글 칸 위에 선다. 받을 수 있게 되면 걷는다 */
  function roundSync(){
    var n = q1(form, '.tk-round'), t = frag.dataset.round || '';
    if (!n) return;
    if (n.textContent !== t) n.textContent = t;
    if (n.hidden !== !t) n.hidden = !t;
  }
  /* 꺼진 조수 대화의 「조수 시작」(이슈 #20914) — 조각의 `data-sec-start` 가 여닫는다. 누르면 이 이슈에 새 세션을 띄우고 이 대화를 다시 싣는다.
     주소의 `session` 은 꺼진 세션을 가리키니 뗀다. 띄우는 동안(길면 20초) 단추는 초점을 지킨 채 누름만 안 받는다 */
  function startSync(){
    var b = q1(form, '.tk-start');
    if (b && b.hidden !== !frag.dataset.secStart) b.hidden = !frag.dataset.secStart;
  }
  function secStart(b){
    var lab = q1(b, '.sc-lab'), was = lab ? lab.textContent : '';
    if (b.getAttribute('aria-disabled') === 'true') return;
    b.setAttribute('aria-disabled', 'true');
    if (lab) lab.textContent = '띄우는 중';
    say('');
    post(b.getAttribute('data-url'), {issue: root.dataset.iid}).then(function(res){
      if (res.status === 200 && res.j.ok) {
        var u = new URL(location.href);
        u.searchParams.delete('session');
        location.replace(u.href);
        return;
      }
      b.removeAttribute('aria-disabled');
      if (lab) lab.textContent = was;
      say(res.status ? (res.j.error || '띄우지 못했다(' + res.status + ')') + (res.j.maybe ? ' — 떠 있을 수도 있다' : '') : '관제소에 닿지 못했다 — 잠시 뒤 다시 누른다');
    });
  }
  /* 닿지 않는 PC 의 세션(이슈 #20676) — 까닭 글은 끊긴 시간이 들어 조각마다 바뀐다. 멈춤·끄기 단추를 잠그고, 넓은 창 머리의 제목 앞에 그 PC 이름을
     세운다(폰은 부제가 말한다). 이 PC 의 세션이면 만들지 않는다 */
  function awaySync(lk){
    var pc = frag.dataset.atPc || '', hd = q1(root, '.hd'), at = q1(hd, '.tk-title'), was = awayWhy;
    awayWhy = lk === 'away' || lk === 'shut' ? frag.dataset.lockWhy || '' : '';
    var note = lockNote || form.querySelector('.tk-lock');
    if (awayWhy && lk === lockNow && note && note.textContent !== awayWhy) note.textContent = awayWhy;
    if (awayWhy || was) each(midslot, '[data-act=stop],[data-act=unstop],[data-act=kill]', function(b){ b.disabled = !!awayWhy; });
    if (pc && !awayPc && at && at.insertAdjacentElement) {
      awayPc = document.createElement('span');
      awayPc.className = 'pc-n tk-pc';
      at.insertAdjacentElement('beforebegin', awayPc);
    }
    if (awayPc) { awayPc.hidden = !pc; if (awayPc.textContent !== pc) awayPc.textContent = pc; }
  }
  /* 도구 보기 세 방식(판단 4·6·47·57) — 묶음(`b`)·줄마다(`l`)·전부 펼침(`a`). 뿌리 class `tv-<값>` 하나를 달면 `talk.css` 가
     고른다. 값은 기기(그 브라우저)에 하나 `talk:view`(묶을 때의 `win.localStorage`), 기본 묶음. 머리 손잡이 — 넓은 창 아이콘
     세 칸(`[data-act=view-set]`, `aria-pressed`)과 폰·좁은 창 단추 하나(`.tk-view1`, 지금 방식 아이콘 + 「도구 보기: <방식>」
     이름 — 누르면 무엇이 되는지도 말한다, #2291·#20278). 값마다 [이름, 다음 값, 아이콘(서버 `talkview.VIEWS` 와 같다)]. 글쇠 `o` 는 keys.js 가 `window.talkView.cycle()`
     로 부른다 */
  var VIEWS = {b: ['묶음', 'l', 'unfold_less'], l: ['줄마다', 'a', 'density_small'], a: ['전부 펼침', 'b', 'unfold_more']};
  var VIEW_KEY = 'talk:view', tv = '';
  function viewSet(v, keep){
    if (!talk || !VIEWS.hasOwnProperty(v)) return;
    var was = tv ? view() : null;
    tv = v;
    Object.keys(VIEWS).forEach(function(k){ if (k === v) root.classList.add('tv-' + k); else root.classList.remove('tv-' + k); });
    each(root, '[data-act=view-set]', function(x){ x.setAttribute('aria-pressed', x.getAttribute('data-v') === v ? 'true' : 'false'); });
    var one = root.querySelector('.tk-view1'), ic = one && one.querySelector ? one.querySelector('.msr') : null;
    if (ic) ic.textContent = VIEWS[v][2];
    if (one) { one.title = '도구 보기: ' + VIEWS[v][0] + ' — 누르면 ' + VIEWS[VIEWS[v][1]][0]; one.setAttribute('aria-label', one.title); }
    foldSync();
    if (low(was)) toEnd();       /* 맨 아래를 보고 있었으면 보기를 바꾼 뒤에도 맨 아래 */
    if (keep) { try { win.localStorage.setItem(VIEW_KEY, v); } catch (x) { /* 저장소를 못 쓴다 — 이 면에서만 */ } }
  }
  if (talk) {
    var tv0 = '';
    try { tv0 = win.localStorage.getItem(VIEW_KEY) || ''; } catch (x) { tv0 = ''; }
    /* ⋮ 메뉴 「보기 설정」 값과 시트(이슈 #20061)가 지금 값(`get`)과 이름표(`VIEWS`)를 읽는다 */
    win.talkView = {cycle: function(){ viewSet(VIEWS[tv || 'b'][1], true); }, set: function(v){ viewSet(v, true); },
                    get: function(){ return tv || 'b'; }, VIEWS: VIEWS};
  }
  /* 묶음 하나 펴기(판단 8) — 그 묶음(`.tb`)의 `open` 만 바꾼다(`aria-expanded` 는 머리 `.tg`). 보기 방식은 그대로, 기억 안 함 */
  function bundleToggle(tg){
    var tb = tg.parentNode;
    if (!tb || !tb.classList) return;
    var on = !has(tb, 'open');
    if (on) tb.classList.add('open'); else tb.classList.remove('open');
    tg.setAttribute('aria-expanded', on ? 'true' : 'false');
  }
  /* 배치 세션 펼침(판단 58) — 묶음 보기는 배치 세션 줄(`[data-fold="<sid8>"]`)을 숨기고, 접힌 이음매(`.seam.sfold`, 열쇠
     `s:<sid8>`)를 누르면 그 세션만 편다. 편 sid8 은 메모리에만(기억 안 함) 두고 뿌리 안 `<style id="tk-unfold">` 의 숨김 규칙
     하나를 다시 쓴다 — 줄 노드를 안 건드리니 1초 갱신이 접지 않는다. 숨김을 `display:revert` 로 되살리면 줄의 격자(`.ln`)가
     브라우저 기본 block 으로 풀려, 숨김 규칙에서 편 sid8 을 `:not()` 으로 빼는 꼴로 쓴다. 줄마다·전부 펼침은 접지 않는다 */
  var unfoldSids = {}, unfoldEl = null;
  function sfoldSid(x){ var m = /^s:([\w-]+)/.exec(x.getAttribute('data-k') || ''); return m ? m[1] : ''; }
  function foldSync(){
    if (!talk) return;
    /* 고르개는 `.talk.tv-b#sessionchat ` 꼴(무게는 `#sessionchat.talk.tv-b` 와 같다) — `#sessionchat ` 뒤 공백 꼴이라 링크
       그물(Task 15, 「CSS 고르개 글은 뺀다」)이 링크로 읽지 않는다. 숨김이 셸 `.ln` 격자(id 한 개)를 이기려면 id 가 든다 */
    var css = '.talk.tv-b#sessionchat .sc-log>[data-fold]'
      + Object.keys(unfoldSids).map(function(s){ return ':not([data-fold="' + s + '"])'; }).join('') + '{display:none}';
    if (!unfoldEl && document.createElement) {
      unfoldEl = document.createElement('style');
      unfoldEl.id = 'tk-unfold';
      root.appendChild(unfoldEl);
    }
    if (unfoldEl && unfoldEl.textContent !== css) unfoldEl.textContent = css;
    each(logEl(), '.seam.sfold', function(x){
      x.setAttribute('aria-expanded', tv !== 'b' || unfoldSids[sfoldSid(x)] ? 'true' : 'false');
    });
  }
  /* [다 보기](설계 6.5) — 「전부 펼침」에서 200줄을 넘는 결과의 전문을 `talk/tool` 로 받아 그 결과 칸(`.blk.res`)에 class `all` 과
     `.tk-all` 하나로 세운다. 주소는 뿌리 `data-flow` 끝 `/flow` 를 `/tool` 로 바꿔 짓는다(콘솔 주소를 글자로 안 짓는다). 받은
     전문은 메모리 표(`alls`, 열쇠는 단추의 `data-call`)에만 두고(기억 안 함) 열쇠 맞추기 뒤마다 다시 단다 — 1초 갱신이 줄 노드를
     갈아도 남는다. 받는 동안 다시 누르면 받지 않는다(`allBusy`). 실패면 단추 옆 「전문을 못 받았다」 하나, 다시 누를 수 있다 */
  var alls = {}, allBusy = {};
  function toolAll(b){
    var call = b.getAttribute('data-call') || '', i = call.indexOf(':'), flow = root.dataset.flow || '';
    if (allBusy[call]) return;
    if (i < 1 || !/\/flow$/.test(flow)) { allFail(call); return; }     /* sid 없는 단추·주소 못 짓는 뿌리 — 조용히 서지 않는다 */
    allBusy[call] = true;
    var url = flow.replace(/\/flow$/, '/tool') + '?sid=' + encodeURIComponent(call.slice(0, i))
      + '&tid=' + encodeURIComponent(call.slice(i + 1));
    fetch(url, {cache: 'no-store', credentials: 'same-origin'})
      .then(function(r){ if (!r.ok) throw new Error('HTTP ' + r.status); return r.text(); })
      .then(function(html){ delete allBusy[call]; alls[call] = html; allSync(); },
            function(){ delete allBusy[call]; allFail(call); });
  }
  function allSync(){
    if (!talk) return;
    each(logEl(), '[data-call]', function(b){
      var call = b.getAttribute('data-call'), res = b.closest ? b.closest('.blk.res') : null;
      if (!res || !Object.prototype.hasOwnProperty.call(alls, call) || res.querySelector('.tk-all')) return;
      var box = document.createElement('div');
      box.setAttribute('class', 'tk-all');
      box.innerHTML = alls[call];
      res.appendChild(box);
      res.classList.add('all');
    });
  }
  function allFail(call){
    each(logEl(), '[data-call]', function(b){
      var at = b.getAttribute('data-call') === call && b.closest ? b.closest('.more200') : null;
      if (!at || at.querySelector('.meta')) return;
      var n = document.createElement('span');
      n.setAttribute('class', 'meta');
      n.textContent = '전문을 못 받았다';
      at.appendChild(n);
    });
  }
  function unfoldToggle(seam){
    var s = sfoldSid(seam);
    if (tv !== 'b' || !s) return;                       /* 줄마다·전부 펼침은 이미 다 보인다 */
    if (unfoldSids[s]) delete unfoldSids[s]; else unfoldSids[s] = true;
    foldSync();
  }
  if (talk) viewSet(VIEWS.hasOwnProperty(tv0) ? tv0 : 'b', false);
  /* 자판(판단 39) — 보이는 칸(`visualViewport`)의 높이·위치에 뿌리를 맞춘다. 자판 몫이 120 을 넘으면 `kbd`(CSS 가 지금 줄
     설명을 숨긴다). 맨 아래를 보고 있었으면 맞춘 뒤에도 맨 아래. 손가락으로 키운 동안(`scale` > 1)은 두지 않는다 */
  var vv = talk ? win.visualViewport : null;
  /* 폰 단계 껍데기의 칸(이슈 #20200 판 3)은 iframe 안이라 `innerHeight` 와 `vv.height` 가 같다 — 자판은 껍데기가 잰다
     (`parent.wdStage.kbd()`). 위층 창이 저 자신이거나 `kbd` 가 없으면(끈 폰·데스크톱 칸) null — 지금처럼 높이 차로 잰다 */
  function stageKbd(){
    try {
      var PW = win.parent, G = PW && PW !== win ? PW.wdStage : null;
      return G && typeof G.kbd === 'function' ? !!G.kbd() : null;
    } catch (x) { return null; }
  }
  function fit(){
    var end = low(view());
    if (size() && end) toEnd();
  }
  function size(){
    if (!vv || gone() || (vv.scale && vv.scale > 1.01)) return false;
    var sk = stageKbd();
    root.style.height = vv.height + 'px';
    root.style.transform = vv.offsetTop ? 'translateY(' + vv.offsetTop + 'px)' : '';
    if (sk !== null ? sk : (win.innerHeight || 0) - vv.height > 120) root.classList.add('kbd'); else root.classList.remove('kbd');
    return true;
  }
  if (vv && vv.addEventListener) { vv.addEventListener('resize', fit); vv.addEventListener('scroll', fit); fit(); }
  if (talk && win.addEventListener) win.addEventListener('pagehide', leave);
  /* 보는 중 신호(이슈 #20173) — 대화 면을 보고 있으면 15초마다 `<흐름 주소 끝 /flow → /seen>` 에 한 번 알린다. 서버는 이 신호가
     30초 안에 왔으면 이 이슈의 새 결정을 폰에 울리지 않는다(카드가 이 화면에 열린다). 「보고 있다」는 탭이 보이고 5분 안에
     손이 닿았다(누르기·자판·굴리기·터치)는 뜻이다 — 흐름 받기는 쉬는 동안 멈추니 신호가 못 된다. 보내기는 `sendBeacon`
     하나(답을 안 읽고 실패도 버린다)이고, 없는 브라우저는 신호 없이 늘 울린다. 탭에 돌아오면 손이 닿은 것으로 치고 곧 알린다 */
  var SEEN_MS = 15000, SEEN_IDLE_MS = 300000, seenIv = 0, inputAt = Date.now();
  var seenUrl = talk && /\/flow$/.test(root.dataset.flow || '') ? root.dataset.flow.replace(/\/flow$/, '/seen') : '';
  var nav = win.navigator, SEEN_IN = ['pointerdown', 'keydown', 'wheel', 'touchstart'];
  function touched(){ inputAt = Date.now(); }
  function seenPing(){
    if (gone() || document.hidden || Date.now() - inputAt >= SEEN_IDLE_MS) return;
    var tok = (form || root).querySelector('input[name=token]');
    try { nav.sendBeacon(seenUrl, new URLSearchParams('token=' + encodeURIComponent(tok ? tok.value : ''))); } catch (x) { /* 신호는 버려도 된다 */ }
  }
  function seenVis(){ if (!document.hidden) { touched(); seenPing(); } }
  function seenOff(){                                  /* 리스너는 주기를 걸 때만 단다 — 주기가 없으면 걷을 것도 없다 */
    if (!seenIv) return;
    if (win.clearInterval) win.clearInterval(seenIv);
    seenIv = 0;
    document.removeEventListener('visibilitychange', seenVis);
    SEEN_IN.forEach(function(t){ document.removeEventListener(t, touched, {passive: true}); });
  }
  if (seenUrl && nav && nav.sendBeacon && win.setInterval && document.addEventListener) {
    SEEN_IN.forEach(function(t){ document.addEventListener(t, touched, {passive: true}); });
    document.addEventListener('visibilitychange', seenVis);
    seenIv = win.setInterval(seenPing, SEEN_MS);
    seenPing();
  }
  /* 세션 고르기 상자의 줄마다 그 세션의 상태(결정 51) — 「이름 · 상태」, 값은 그대로 */
  function names(){
    var raw = frag && frag.dataset.sessions, m = null;
    if (!raw || !sel || !sel.options) return;
    try { m = JSON.parse(raw); } catch (x) { return; }
    Array.prototype.forEach.call(sel.options, function(o){
      if (!o.hasAttribute('data-name')) o.setAttribute('data-name', o.textContent);
      var t = o.getAttribute('data-name') + (m && m[o.value] ? ' · ' + m[o.value] : '');
      if (o.textContent !== t) o.textContent = t;
    });
  }
  function hints(){
    if (!form) return;
    var t = off ? HINT_OFF : awayWhy ? '' : block === 'card' ? HINT_CARD : block === 'perm' ? HINT_PERM
      : block === 'unknown' && !locked() ? HINT_UNKNOWN : '';
    if (!t && !hint) return;
    if (!hint) {
      hint = document.createElement('div');
      hint.className = 'sc-hint meta';
      hint.style.cssText = 'flex:1 0 100%;margin:4px 0 0';
      form.appendChild(hint);
    }
    hint.textContent = t;
    hint.hidden = !t;
  }
  /* 못 불러옴 — 그린 기록이 있으면 그 위에 알림 상자(원문은 title)와 「상태 모름」 지금 줄, 없으면 오류 줄.
     대화 면은 알림 상자 없이 지금 줄이 마지막 200 시각과 [다시 받기]를 진다(판단 40 — 위로 올려 읽는 중에도 보이게) */
  function lost(raw){
    var drawn = frag && midslot && body.querySelector('.sc-log');
    if (!drawn) say(raw, true);
    /* 그린 기록이 없어도 지금 줄은 「상태 모름」이다 — 세션을 바꾼 뒤 첫 조각이 실패하면 「불러오는 중」에 머물렀다.
       모델 줄도 걷는다 — 다시 닿으면 둘 다 되돌린다(백그라운드 작업 줄은 `look` 이 걷고 세운다) */
    if (midslot && !off) {
      offT = BUSY.still(conn());
      off = true; offMid = midslot.firstElementChild;
      midslot.innerHTML = talk ? nowLost(got200 ? clock(got200, true) : '') : NOW_OFF;
      if (subslot) { offSub = subslot.firstElementChild; subslot.textContent = ''; }
      if (tabslot) { offTab = tabslot.firstElementChild; tabslot.innerHTML = TAB_OFF; tabName(); }
      hints(); fold(); look();
    }
    if (!drawn || talk) return;
    var at = clock(okAt || drawnAt, true), key = at + '\n' + raw;
    if (!alertEl) {
      alertEl = document.createElement('div');
      alertEl.className = 'sc-alert';
      alertEl.setAttribute('role', 'alert');
    }
    if (alertEl.parentNode !== body) body.insertBefore(alertEl, body.firstChild);
    if (alertEl.getAttribute('data-raw') !== key) { alertEl.setAttribute('data-raw', key); alertEl.innerHTML = alertFetch(at, raw); }
  }
  /* 다시 닿았다 — 알림 상자를 걷고 지금 줄·모델 줄을 되돌린다. 판정은 부르는 쪽이 새 조각까지 얹은 뒤 한 번 한다(여기서 하면
     끊기기 전 상태가 한 번 스친다) */
  function back(){
    if (alertEl && alertEl.parentNode) alertEl.parentNode.removeChild(alertEl);
    if (!off) return;
    off = false;
    midslot.textContent = '';
    if (offMid) midslot.appendChild(offMid);
    if (subslot && offSub) { subslot.textContent = ''; subslot.appendChild(offSub); }
    if (tabslot) { tabslot.textContent = ''; if (offTab) tabslot.appendChild(offTab); tabName(); }
    offMid = null; offSub = null; offTab = null; offT = null;
    hints(); fold();
  }
  function load(){
    var my = ++seq, s = flowSid(), t = Date.now();
    clearTimeout(timer); clearTimeout(limT);
    cut();
    /* 대화 면은 빈 sid 면 서버가 기본 받는 세션을 고른다 */
    if ((!s && !talk) || gone()) { pending = false; resting = true; return; }
    /* 주기를 멈췄다 다시 묻거나, 답을 기다리던 요청을 우리가 바꿨으면(보낸 뒤·커서) 그 요청의 몫을 처음부터 준다 — 서버가 20초 붙드는
       요청을 19초에 새로 걸고 앞 시각으로 재면 멀쩡한 연결이 끊긴 것이 된다 */
    if (resting || (pending && t - since < NET.ask)) since = t;
    resting = false; pending = true; coming = false;
    quick = t - since >= NET.ask;
    waiting = !quick && !off && !pollOnce && !document.hidden && !!stamp && !!frag && frag.dataset.wait === '1';
    pollOnce = false;
    var q = (stamp ? '&stamp=' + encodeURIComponent(stamp) : '') + (waiting ? '&wait=1' : '')
      + (sync && sync.seen() !== null ? '&dv=' + sync.seen() : '');
    var opt = {cache: 'no-store', credentials: 'same-origin'}, mine = null;
    var AC = win.AbortController || (typeof AbortController !== 'undefined' ? AbortController : null);
    if (AC) { mine = ctl = new AC(); opt.signal = mine.signal; }
    if (!document.hidden)
      limT = setTimeout(function(){ if (my === seq) overdue(); },
                        Math.max(0, Math.min(NET.ask, since + (quick ? NET.lost : NET.ask) - t)));
    fetch(fragUrl(s) + q, opt)
      .then(function(r){
        if (sync && r.headers) sync.hint(r.headers.get('X-Draft'));
        if (r.status === 304) return null;
        if (!r.ok) throw new Error('HTTP ' + r.status);
        if (my === seq) heads();
        return r.text();
      })
      .then(function(html){                            /* 내 글 옆 그림을 누르고 있으면 뗀 뒤에 그린다(이슈 #20705) */
        return html !== null && root.tkSent && root.tkSent.held() ? new Promise(function(res){ unpressed(function(){ res(html); }); }) : html;
      })
      .then(function(html){
        if (my !== seq) return;
        if (ctl === mine) ctl = null;
        heard();
        if (loadErr) say('');
        back();
        if (html === null) { tick(); schedule(frag, false); if (sync) sync.look(); return; }
        got200 = Date.now();                               /* 끊김 글의 시각은 마지막 200 — 304 는 세지 않는다 */
        // 지난번 조각과 글자가 다르면 5초 뒤 한 번 더 본다 — 세션이 도구를 부르고 답을 쓰는 동안은
        // 조각이 계속 바뀌고, 끝나는 순간의 조각은 목록만으로는 알 수 없다.
        var changed = shown !== null && html !== shown;
        shown = html;
        paint(html);
        if (my !== seq) return;                            /* 그리다가 커서를 바꿔 다시 받았다(대화 면 처음 자리) */
        schedule(frag, changed);
        if (sync) sync.look();
      })
      .catch(function(x){
        if (my !== seq) return;
        if (ctl === mine) ctl = null;
        pending = false;
        fail(String(x && x.message || x));
      });
  }
  function draw(){
    prev.textContent = '';
    root.dataset.unsent = files.length ? '1' : '';     /* 흐름 패널 30초 갱신이 이 뿌리를 갈지 않게(flow.js dirty) */
    if (talk) { chips(); stopSync(); return; }
    files.forEach(function(f, i){
      var chip = document.createElement('span');
      chip.className = 'pill';
      chip.style.cssText = 'display:inline-flex;align-items:center;gap:4px;margin:2px';
      if (isHeic(f) || !/^image\//.test(f.type || '')) {
        chip.appendChild(document.createTextNode(isHeic(f) ? 'HEIC — 보낼 때 JPEG 로 바뀐다' : (f.name || '파일')));
      } else {
        var im = document.createElement('img');
        im.alt = '';
        im.style.cssText = 'max-height:56px;max-width:96px;border-radius:4px';
        look1(im, f);
        chip.appendChild(im);
      }
      var x = document.createElement('button');
      x.type = 'button';
      x.className = 'btn ghost';
      x.title = '지우기';
      x.innerHTML = icon('close') + '<span class="srlive">지우기</span>';
      x.onclick = function(){ files.splice(i, 1); draw(); };
      chip.appendChild(x);
      prev.appendChild(chip);
    });
  }
  function add(list){
    if (!form) return;
    for (var i = 0; i < (list ? list.length : 0); i++) files.push(list[i]);
    draw();
  }

  /* ── 대화 면 첨부·보내기(판단 35~37)와 쓰던 것 남기기(16절 29) ─────────────────────────────────────────────────────────── */
  /* 올리는 중·실패한 내 말풍선은 `.sc-log` 밖 `.tk-pend` 에 둔다 — 열쇠 맞추기가 모르는 줄을 지운다. `pends[n]` = {n, text, files,
     fd(같은 FormData 로 다시 보낸다), sid(보낸 받는 세션, 실패 응답이 `sid` 를 주면 그 행의 sid), urls(미리보기 주소), state(`up` 올리는 중·`sent` 받았다·`bad` 전달 안 됨),
     loaded, mid(서버가 행을 쓴 글 — `bad` 여도 있으면 [다시 보내기]는 #2112 `resend`), why} */
  var pend = talk && form ? root.querySelector('.tk-pend') : null, pends = {}, pn = 0;
  /* 받은(`sent`) 글의 줄이 이만큼 지나도 흐름에 안 서면 걷는다 — `?session=` 보기에 다른 세션으로 넘긴 글(retarget)은 안 선다.
     전달 안 된(`bad`) 말풍선은 시간으로 걷지 않는다 — 그 줄이 흐름에 안 서는 실(기록 없는 새 세대·나눈 세션)이면 [다시 보내기]가 사라진다 */
  var PEND_LINGER = 30000, ASK_MS = 1000, UNREACHED = '관제소에 닿지 못했다';
  var DRAFT = DRAFT_PFX + iid;
  /* 쓰던 글 저장소 — 기기(localStorage)가 먼저, 못 쓰면 탭(sessionStorage). 읽기는 둘 차례로, 지우기는 둘 다(옛 탭 글도 걷힌다).
     `dsync` 는 이 창이 저장소와 마지막으로 맞춘 글 칸 글이다 — 글 칸이 그것과 같으면 이 창에서 고친 것이 없으니 다른 창의 바뀜을
     따른다(`dfollow`). `dsent` 는 보냈지만 아직 받아짐(mid)을 못 받은 글 — 그때까지 저장소에 남겨 두고(실패하면 창을 바꿔도 남는다),
     받아지면 저장소 글이 그 글 그대로일 때만 지운다(이슈 #20252 리뷰) */
  var dsync = '', dsent = [];
  /* 이을 때는(이슈 #20783) 다른 창을 따르지 않는다 — 다른 창도 관제소를 거쳐 맞는다. `dmine` 은 이 창이 저장소에서 마지막으로 읽거나 적은 그대로다(그 밖의
     것이 적혀 있으면 다른 창의 것이다). 보낸 글의 기록은 `p.rec` 이 가리킨다 */
  var dmine = '';
  function syncing(){ return !!sync && sync.live(); }
  /* 고치기로 글 칸에 돌아온 서버 첨부 [{id, name, img}](이슈 #20289) — 칩으로 보이고, 보낼 때 `fids` 로 싣고, 쓰던 글과 함께 저장소에 둔다 */
  var kfids = [];
  /* 글 칸의 글이 대신할 앞 글의 mid(이슈 #20705) — 「다시 쓰기」가 채우고, 보낼 때 `swap` 으로 싣고, 글 칸이 비면 사라진다. 쓰던 글과 함께
     저장소에 둔다 */
  var swapMid = '';
  /* 쓰던 글을 기기 사이에 잇는 손(이슈 #20783, `web/draftsync.js`) — 설정이 꺼졌으면 null 이고 글은 이 기기에만 있다 */
  var sync = null;
  /* 이 기기가 올린 첨부의 원본 {번호: {f 파일, safe 초안에 적혔나}}(이슈 #20783) — 미리보기와, 관제소가 잃었을 때 다시 올리기에 쓴다. 적히기 전의 것은
     새로 읽어도 남게 IndexedDB 에도 둔다(`draftFiles`). `theirs` 는 다른 창에만 있는 첨부 */
  var blobs = {}, theirs = [];
  /* 고른 파일의 주인은 창이다(이슈 #20783) — 창마다 제 칸(`fkey`)에 {at, f 안 올린 파일, up 올렸지만 아직 초안에 안 적힌 것 [{id, f}]} 를 두고, 살아 있는 동안 그 이름의
     잠금(`flocks`, 놓는 손)을 쥔다. 잠금이 없는 칸은 죽은 창의 것이라 먼저 쥔 창 하나가 이어받는다(`ftook` 은 제 칸에 옮겨 적기 전까지의 옛 열쇠, `fheirs` 는 이어받은 칸 모두 — 그 창의 소식을 걷는 데 쓴다). 잇기가 꺼졌으면
     전처럼 `<이슈>` 한 칸이다 */
  var fkey = iid, fput = false, flocks = {}, ftook = [], fheirs = [];
  /* 글 칸의 글이 답을 못 받은 채 이미 보낸 글이면 그 열쇠 {k, t: 그 글, f: 그때 함께 간 올라간 첨부, p: 누름의 표}(이슈 #20714) — 새로 읽거나 다른 창을 따라오며 저장소에서 안다. 그대로 다시
     보내면 같은 열쇠로 가서 서버가 받은 글이면 두 번 안 간다. 글을 지우면 사라진다 — 나중에 똑같이 쓴 글은 새 글이다 */
  var sentOnce = null;
  /* 쓰던 파일 되살리기가 끝났나(`draftReady`·`draftDone`), 고치기가 글 칸을 채웠나(`filled`) */
  var draftReady = Promise.resolve(), draftDone = !(talk && ta), filled = false;
  function dstores(){
    var out = [];
    try { if (win.localStorage) out.push(win.localStorage); } catch (x) { /* 막힘 */ }
    try { if (win.sessionStorage) out.push(win.sessionStorage); } catch (x) { /* 막힘 */ }
    return out;
  }
  /* {t, i(몇째 저장소 — 0 이 기기)} 또는 null */
  function dread(k){
    var got = null;
    dstores().some(function(s, i){
      try { var raw = s.getItem(k); got = draftUnpack(raw, Date.now()); if (got) got.raw = raw; } catch (x) { got = null; }
      if (got) got.i = i;
      return !!got;
    });
    return got;
  }
  /* 답을 기다리는 취소와 다시 쓰기 {mid: {op, at, born, by}}(이슈 #20705, 쓰는 쪽은 `web/sentact.js`) — 쓰던 글과 같은 저장소라 새로 읽어도, 다른
     창에서도 보인다. 못 쓰는 브라우저에서는 이 창의 기억만 있다 */
  var OWED = 'talk:owed:' + iid, owedMem = {};
  function owedAll(){
    var got = null;
    dstores().some(function(s){ try { got = JSON.parse(s.getItem(OWED)); } catch (x) { got = null; } return !!got; });
    return got && typeof got === 'object' ? got : owedMem;
  }
  function owedSet(mid, r){
    var o = owedAll();
    if (r) o[mid] = r; else delete o[mid];
    ddel(OWED);
    owedMem = !Object.keys(o).length || dstores().some(function(s){ try { s.setItem(OWED, JSON.stringify(o)); return true; } catch (x) { return false; } }) ? {} : o;
  }
  function dget(k){ var d = dread(k); return d ? d.t : ''; }
  function ddel(k){ dstores().forEach(function(s){ try { s.removeItem(k); } catch (x) { /* 못 쓴다 */ } }); }
  function onceOf(d){ return d && d.o && dsent.indexOf(d.t) < 0 ? {k: d.o, t: d.t, f: d.w ? d.w.filter(function(i){ return i !== '+'; }).map(function(i){ return {id: i}; }) : d.f, p: d.p, more: moreOf(d)} : null; }
  function moreOf(d){ return !!d.w && d.w.indexOf('+') >= 0; }
  function dset(k, t, once, press){
    var went = null;
    if (k === DRAFT && !once && sentOnce && sentOnce.t === t) { once = sentOnce.k; press = sentOnce.p; if (sync) went = (sentOnce.f || []).map(function(x){ return String(x.id); }).concat(sentOnce.more ? ['+'] : []); }
    var kf = k === DRAFT ? kfids : null;
    if (!t && !(kf && kf.length) && !(kf && swapMid && (files.length || !draftDone)) && !(kf && sync && !sync.clean())) { ddel(k); if (kf) dmine = ''; return; }     /* 새 파일만 든 고친 글도 대신할 글을 안다(이슈 #20705). 지운 것을 아직 못 올렸으면 지웠다는 표시를 남긴다(이슈 #20783) */
    var v = draftPack(t, Date.now(), kf, kf ? swapMid : '', once, kf && sync ? sync.mark() : null, press, went);
    if (kf) dmine = v;
    dput(k, v);
  }
  function dput(k, v){
    var ss = dstores(), at = -1;
    ss.some(function(s, i){ try { s.setItem(k, v); at = i; return true; } catch (x) { return false; } });
    /* 쓴 곳 밖의 낡은 글은 걷는다 — 옛 탭 글, 기기 저장소가 꽉 차 탭에 썼으면 기기 쪽의 지난 글 */
    if (at >= 0) ss.forEach(function(s, i){ if (i !== at) { try { s.removeItem(k); } catch (x) { /* 못 쓴다 */ } } });
  }
  /* 처음 한 번 — 오래된·넘치는 쓰던 글을 버린다(기기 저장소만) */
  function dprune(){
    var ls = null;
    try { ls = win.localStorage; } catch (x) { ls = null; }
    if (!ls || typeof ls.key !== 'function') return;
    var es = [];
    try { for (var i = 0; i < ls.length; i++) { var k = ls.key(i); if (k && (k.indexOf(DRAFT_PFX) === 0 || k.indexOf(SENT_PFX) === 0)) es.push([k, ls.getItem(k)]); } }
    catch (x) { return; }
    /* 지금 연 이슈의 글은 버리지 않는다 — 되살리기 전에 사라지면 안 된다(나이는 마지막으로 쓴 때다) */
    draftPrune(es, Date.now()).forEach(function(k){ if (k !== DRAFT && k.indexOf(SENT_PFX + iid + ':') !== 0) { try { ls.removeItem(k); } catch (x) { /* 못 쓴다 */ } } });
  }
  function mb(n){ return (n / 1048576).toFixed(1) + 'MB'; }
  /* 서버 알약의 크기 글(`issue_file._size_label`)과 같다 */
  function sizeWord(n){ return n < 1024 ? n + 'B' : n < 1048576 ? Math.floor(n / 1024) + 'KB' : mb(n); }
  /* 이 이슈 첨부의 그림 주소 — 접두는 서버가 박은 흐름 주소에서 뗀다(`B` 와 같은 셈 — 그 정의보다 먼저 돌 수 있다) */
  function fileUrl(id){
    var at = String(root.dataset.flow || '').replace(/\/talk\/flow$/, '');
    return /^d/.test(String(id)) ? at + '/talk/draft/file/' + id + '?small=1' : at + '/file/' + id + '/img';
  }
  function total(fl){ return fl.reduce(function(a, f){ return a + (f.size || 0); }, 0); }
  function isPic(f){ return !isHeic(f) && /^image\//.test(f.type || ''); }
  /* 고른 파일 칩(판단 35) — 64px, 그림은 미리보기·그 밖은 문서 아이콘 + 크기, 오른쪽 위 [빼기], 끝에 「n개 · 합계 x.xMB」 */
  function chips(){
    /* 이을 때는 올라간 것이 앞이다 — 붙인 차례로 올라가니 그래야 차례가 안 바뀐다(이슈 #20783) */
    if (sync) { chipsUp(); chipsNew(); chipsAway(); } else { chipsNew(); chipsUp(); }
    var all = sync ? files.concat(kfids.filter(function(x){ return /^d/.test(String(x.id)); })) : files;
    if (all.length) {
      var sum = document.createElement('span');
      sum.className = 'tk-fsum';
      sum.textContent = all.length + '개 · 합계 ' + mb(total(all));
      prev.appendChild(sum);
    }
    draftFiles();
    if (sync) { blobTrim(); sync.picked(); }
    if (swapMid && !dhold) draftText();                /* 마지막 파일을 빼면 대신할 글도 없다 */
  }
  /* 다른 창에만 있는 첨부(이슈 #20783, `near` 는 이 기기의 창이다) — 올리는 중이거나 커서 미리 안 올린 것이다. 여기서는 못 뺀다 */
  function chipsAway(){
    theirs.forEach(function(f){
      var chip = document.createElement('span'), who = f.near ? '다른 창' : f.kind === 'desk' ? '데스크톱' : f.kind === 'phone' ? '폰' : '다른 기기', up = f.why === 'up';
      chip.className = 'tk-fc tk-faway';
      chip.title = f.name || '파일';
      chip.innerHTML = up ? '<span class="tk-spin" aria-hidden="true"></span><span>' + who + '에서 올리는 중</span>'
        : (f.kind === 'desk' ? icon('computer') : icon('smartphone')) + '<span>' + who + '에만 있다</span><span class="nm"><span>' + esc(f.name || '파일') + '</span> ' + mb(f.size || 0) + '</span>';
      prev.appendChild(chip);
    });
  }
  /* 고른 파일의 미리보기 — 그렸든 못 그렸든 주소를 놓는다(안 놓으면 파일이 메모리에 남는다). 원본을 못 읽으면(폰의 사진 고르기가 준 파일이 가끔 그렇다)
     올라간 사본 `alt` 로 그린다 */
  function look1(im, f, alt){
    var u = URL.createObjectURL(f);
    im.onload = function(){ URL.revokeObjectURL(u); };
    im.onerror = function(){ URL.revokeObjectURL(u); im.onload = im.onerror = null; if (alt) im.src = alt; };
    im.src = u;
  }
  function chipsNew(){
    files.forEach(function(f, i){
      var chip = document.createElement('span');
      chip.className = 'tk-fc';
      chip.title = (f.name || '파일') + (isHeic(f) ? ' — HEIC 는 보낼 때 JPEG 로 바뀐다' : '');
      if (isPic(f)) {
        var im = document.createElement('img');
        im.alt = '';
        look1(im, f);
        chip.appendChild(im);
      } else {
        var d = document.createElement('span');
        d.className = 'fi';
        d.innerHTML = icon('description') + '<span class="sz">' + mb(f.size || 0) + '</span>';
        chip.appendChild(d);
      }
      var x = document.createElement('button');
      x.type = 'button';
      x.className = 'x';
      x.title = '빼기';
      x.innerHTML = icon('close') + '<span class="srlive">빼기</span>';
      x.onclick = function(){ files.splice(i, 1); draw(); };
      chip.appendChild(x);
      prev.appendChild(chip);
    });
  }
  function chipsUp(){
    kfids.forEach(function(f, i){
      var up = blobs[f.id], pic = up && isPic(up.f), chip = document.createElement('span');
      chip.className = 'tk-fc tk-fk';
      chip.title = f.name || '파일';
      if (f.img) {
        var im = document.createElement('img');
        im.alt = '';
        if (pic) look1(im, up.f, fileUrl(f.id)); else im.src = fileUrl(f.id);
        chip.appendChild(im);
      } else {
        var d = document.createElement('span');
        d.className = 'fi';
        d.innerHTML = icon('description') + '<span class="sz">' + (/^d/.test(String(f.id)) && f.size ? mb(f.size) : esc(f.name || '파일')) + '</span>';
        chip.appendChild(d);
      }
      var x = document.createElement('button');
      x.type = 'button';
      x.className = 'x';
      x.title = '빼기';
      x.innerHTML = icon('close') + '<span class="srlive">빼기</span>';
      x.onclick = function(){ kfids.splice(i, 1); draw(); draftText(); };
      chip.appendChild(x);
      prev.appendChild(chip);
    });
  }
  /* 쓰던 것 남기기 — 글은 기기 저장소(`dset`, 이슈 #20252 — 창이 바뀌어도 남는다), 고른 파일은 IndexedDB(`File` 은 못 든다). 입력칸을 그대로 비춘다
     (보내면 칸이 비니 둘 다 지워진다). 못 쓰는 브라우저는 조용히 건너뛴다 */
  /* 길게 쓰면 넓게(#2390) — 글이 두 줄을 넘으면(높이가 최소 높이를 넘으면) 폼에 `wide` 를 달아 CSS(`web/talk.css`, 폰만)가 글 칸을
     작성 줄 폭 전부로 펴고 단추를 아래 줄로 내린다. 비울 때까지 떼지 않는다 — 넓어져 한 줄로 줄었다고 떼면 다시 좁아져 두 줄이 되고
     꼴이 오간다. 데스크톱은 CSS 가 없어 클래스만 붙는다 */
  function widen(){
    if (!talk || !ta || !form || !form.classList || !form.classList.remove) return;   /* 시험 대역 DOM 은 classList 가 반쪽이다 */
    if (!ta.value) { form.classList.remove('wide'); return; }
    if (has(form, 'wide') || !win.getComputedStyle) return;
    var min = parseFloat(win.getComputedStyle(ta).minHeight) || 0;
    if (min && ta.offsetHeight > min + 2) form.classList.add('wide');
  }
  function draftText(){
    if (!talk || !ta) return;
    widen();
    dsync = String(ta.value || '');
    if (!dsync) sentOnce = null;
    if (!dsync && !kfids.length && !files.length && draftDone) swapMid = '';      /* 글 칸을 비웠다 — 다음 글은 새 글이다 */
    if (syncing()) sync.changed(); else dsave();
  }
  /* 칸이 비었는데 저장소 글이 아직 받아짐을 못 받은 보낸 글이면 그대로 둔다(보내는 중 — `dsentDone` 이 지운다) */
  function dsave(){
    if (!dsync && !kfids.length && dsent.indexOf(dget(DRAFT)) >= 0) return;
    dset(DRAFT, dsync);
  }
  /* 말풍선의 글을 받아질 때까지 저장소에 남긴다(이슈 #20252 리뷰). 이을 때는 이 말풍선만의 열쇠에 첨부째 적는다 */
  function dsentKeep(p){
    if (syncing() && p.dr) { p.rec = SENT_PFX + iid + ':' + onceKey(); p.kept = Date.now(); recPut(p); }
    else if (p.text) { dsent.push(p.text); dset(DRAFT, p.text, p.once); }
  }
  /* 보낸 글이 받아졌다(mid) — 저장소 글이 그 글 그대로면 지운다. 그새 다른 글을 썼으면 둔다 */
  function dsentDone(p){
    var i = dsent.indexOf(p.text);
    if (p.rec || i < 0) { dsentDrop(p); return; }
    dsent.splice(i, 1);
    if (p.text && dget(DRAFT) === p.text) ddel(DRAFT);
  }
  /* 보낸 글을 놓는다(취소, 못 보낸 뒤의 다시 쓰기) — 저장소에는 남긴다. 글 칸으로 돌아오면 `draftText` 가 다시 쓴다 */
  function dsentDrop(p){
    var i = dsent.indexOf(p.text);
    if (p.rec) ddel(p.rec); else if (i >= 0) dsent.splice(i, 1);
    p.rec = '';
  }
  /* 새로 연 창이 되살리며 이 창의 산 말풍선의 기록을 지웠으면 다시 적는다 — 창이 살아 있는 동안 그 글은 이 창의 것이다 */
  function recHold(k){ Object.keys(pends).forEach(function(n){ var p = pends[n]; if (p.rec && p.rec === k) recPut(p); }); }
  function recPut(p){ dput(p.rec, draftPack(p.text, p.kept, p.kf, p.swap, p.once, null, p.dr.fields, p.kf.map(function(x){ return String(x.id); }).concat(p.files.length ? ['+'] : []))); }
  /* 답을 못 받은 채 남은 이 대화의 기록 — 오래된 것부터 */
  function sentRecs(){
    var l = [];
    dstores().forEach(function(s){
      try { for (var i = 0; i < s.length; i++) { var k = s.key(i), d = k && k.indexOf(SENT_PFX + iid + ':') === 0 ? draftUnpack(s.getItem(k), Date.now()) : null; if (d) { d.rec = k; l.push(d); } } }
      catch (x) { /* 못 읽는다 */ }
    });
    return l.sort(function(a, b){ return a.at - b.at; });
  }
  /* 폰의 「공유」로 이 대화에 넣은 것이 나갔다(이슈 #20652) — 앱이 들고 있던 것을 비우고 보낸 기록을 남긴다. 그런 것이 아니면 아무 일도 없다 */
  function shared(){ if (win.wdShare) win.wdShare.sent(iid); }
  /* 다른 창의 바뀜을 따른다 — 이 창 글 칸이 마지막으로 맞춘 글 그대로일 때만(고친 것이 있으면 이 창 글이 앞선다). 이 창이 보내는 중인
     글은 다시 끌어오지 않는다. 폰 앱이 알림으로 새 창을 열어 보낸 뒤 돌아왔을 때 옛 창에 남은 글이 다시 저장되어 두 번 나가지 않게 */
  function dfollow(){
    if (!talk || !ta || syncing()) return;
    var cur = String(ta.value || '');
    if (cur !== dsync) return;
    var d = dread(DRAFT), t = d ? d.t : '';
    if (dsent.indexOf(t) >= 0) t = '';
    sentOnce = onceOf(d);
    var own = !!d && dsent.indexOf(d.t) < 0, kf = own ? (d.f || []) : [];      /* 첨부만 남은 초안({t:'', f})도 따른다 — 처음 되살리기와 같다 */
    /* 새 파일만 든 글의 표지는 안 가져온다 — 그 파일은 저쪽 창에 있다. 이 창에 고른 파일이 있으면 이 창의 표지를 지킨다 */
    var sw = t || kf.length ? d.s || '' : files.length ? swapMid : '';
    if (t !== cur || sw !== swapMid || JSON.stringify(kf) !== JSON.stringify(kfids)) put(t, kf, sw);
  }
  function put(t, kf, sw){
    var was = kfids;
    ta.value = t; dsync = t; kfids = kf.map(draftFile); swapMid = sw;
    kfids.forEach(function(x){ was.forEach(function(y){ if (y.src && y.id === x.id) x.src = y.src; }); });      /* 관제소는 신원을 모른다 */
    quickReset();
    widen();
    if (sync) drawOnly(); else draw();                 /* 기기 사이에서 따라온 것을 이 창이 고친 것으로 다시 적지 않는다(이슈 #20783) */
  }
  function drawOnly(){ var h = dhold; dhold = true; draw(); dhold = h; }
  function idb(mode, f, done){
    try {
      if (!win.indexedDB) return;
      var rq = win.indexedDB.open('watchdog-talk', 1);
      rq.onupgradeneeded = function(){ rq.result.createObjectStore('draft'); };
      rq.onsuccess = function(){
        try {
          var db = rq.result, t = db.transaction('draft', mode);
          t.onabort = t.onerror = function(){ db.close(); };
          t.oncomplete = function(){ db.close(); if (done) done(); };
          f(t.objectStore('draft'));
        } catch (x) { /* 못 쓴다 */ }
      };
    } catch (x) { /* 못 쓴다 */ }
  }
  /* `dhold` — 저장된 파일을 읽기 전의 그리기다. 아직 빈 `files` 로 쓰면 되살릴 파일이 지워진다(고치기로 돌아온 첨부와 고른 파일이 함께 든 초안) */
  var dhold = false;
  function draftFiles(){
    if (!talk || dhold) return;
    var fl = files.slice(), up = !sync ? [] : kfids.filter(function(x){ return blobs[x.id] && !blobs[x.id].safe; }).map(function(x){ return {id: x.id, f: blobs[x.id].f}; });
    var some = !!(fl.length || up.length), took = ftook;
    if (sync && !some && !fput && !took.length) return;      /* 적은 적이 없으니 지울 것도 없다 */
    fput = some;
    if (sync && some) fileLock(fkey, 1000);
    idb('readwrite', function(st){
      if (some) st.put(sync ? {at: Date.now(), f: fl, up: up} : fl, fkey); else st['delete'](fkey);
      took.forEach(function(k){ st['delete'](k); });
    }, function(){ ftook = ftook.filter(function(k){ return took.indexOf(k) < 0; }); took.forEach(fileFree); });
  }
  /* 칸의 잠금을 쥔다 → 쥐었나(Promise). 새로 읽기는 앞 문서가 놓기 전에 새 문서가 물을 수 있어 `ms` 만큼 기다린다. 이름의 앞은 흐름 주소다(한 주소를 나눠
     쓰는 관제소끼리 안 겹친다) */
  function fileLock(k, ms){
    var L = win.navigator && win.navigator.locks;
    if (flocks[k]) return Promise.resolve(true);
    if (!L || !L.request || !win.AbortController) return Promise.resolve(fileBeat(k));
    flocks[k] = function(){};
    return new Promise(function(res){
      var c = new win.AbortController(), t = setTimeout(function(){ c.abort(); }, ms);
      L.request('talk:files:' + root.dataset.flow + ':' + k, {signal: c.signal}, function(){ clearTimeout(t); res(true); return new Promise(function(free){ flocks[k] = free; }); })
        .then(null, function(){ delete flocks[k]; res(false); });
    });
  }
  /* 잠금이 없는 주소(https 가 아니다)에서는 저장소에 때를 적어 살아 있다고 알린다. 숨은 창의 타이머는 1분에 한 번까지 늦어지니 90초를 산 것으로 본다. 말없이 죽은
     창의 파일은 그 뒤에 여는 창이 이어받는다 */
  function fileBeat(k){
    var m = 'talk:win:' + k, t;
    function beat(){ try { win.localStorage.setItem(m, String(Date.now())); } catch (x) { /* 못 쓴다 */ } }
    try { t = +win.localStorage.getItem(m); if (t && Math.abs(Date.now() - t) < 90000) return false; } catch (x) { /* 못 읽는다 */ }
    beat(); t = setInterval(beat, 20000);
    /* 표만 걷는다 — 뒤로 가기로 되살아난 문서는 다음 박자에 다시 적는다 */
    if (win.addEventListener) win.addEventListener('pagehide', function(){ ddel(m); });
    flocks[k] = function(){ clearInterval(t); ddel(m); };
    return true;
  }
  function fileFree(k){ var f = flocks[k]; delete flocks[k]; if (f) f(); }
  /* 이 이슈의 임자 없는 칸들을 읽는다 → [[열쇠, 값]…] 오래된 것부터. 옛 꼴(`<이슈>`, 공유가 넣는 것과 잇기를 켜기 전의 것)은 목록이다. 읽은 칸은 제 칸에 옮겨 적을 때 지운다 */
  function fileRecs(){
    return new Promise(function(res){
      idb('readonly', function(st){
        var q = st.getAllKeys();
        q.onsuccess = function(){ res((q.result || []).map(String).filter(function(k){ return k === iid || k.indexOf(iid + ':') === 0; })); };
        q.onerror = function(){ res([]); };
      });
    }).then(function(ks){
      return Promise.all(ks.map(function(k){ return k === fkey ? true : fileLock(k, 1000); })).then(function(ok){ return ks.filter(function(k, i){ return ok[i]; }); });
    }).then(function(ks){
      if (!ks.length) return [];
      return new Promise(function(res){
        var l = [], n = ks.length, end = function(){ if (!--n) res(l.sort(function(a, b){ return (a[1].at || 0) - (b[1].at || 0); })); };
        idb('readonly', function(st){ ks.forEach(function(k){ var q = st.get(k); q.onsuccess = function(){ if (q.result) l.push([k, q.result]); else if (k !== fkey) fileFree(k); end(); }; q.onerror = end; }); });
      });
    });
  }
  /* 되살린다 — 이미 올라가 글 칸에 있는 것은 뺀다. 올렸는데 초안에 적혔다는 답을 못 받은 것은 번호째 되살리고, 관제소가 안다던 것(`sync.has`)이 글 칸에 없으면 사람이 뺀 것이다 */
  function filesBack(l){
    var old = [], had = files.length || filled, old14 = Date.now() - DRAFT_DAYS * 86400000, was = kfids.length;
    if (filled) { l.forEach(function(e){ if (e[0] !== fkey) fileFree(e[0]); }); return; }      /* 고치기가 글 칸을 채웠다 — 다음에 열 때 되살린다 */
    l.forEach(function(e){
      var v = Array.isArray(e[1]) ? {f: e[1], up: []} : e[1];
      if (e[0] !== fkey) { ftook.push(e[0]); fheirs.push(e[0]); }
      if (v.at && v.at < old14) return;
      (v.up || []).forEach(function(x){
        var on = kfids.some(function(y){ return y.id === x.id; });
        if (!sync) { if (!on) old.push(x.f); return; }
        if (!on && sync.has(x.id)) return;
        if (!on) kfids.push(draftFile({id: x.id, name: x.f.name, img: isPic(x.f), size: x.f.size, type: x.f.type, src: srcOf(x.f)}));
        blobs[x.id] = {f: x.f, safe: sync.has(x.id)};
      });
      old = old.concat(v.f || []);
    });
    if (sync) old = old.filter(function(f){
      return !kfids.some(function(x){ if (x.src !== srcOf(f)) return false; blobs[x.id] = blobs[x.id] || {f: f, safe: sync.has(x.id)}; return true; });      /* 칸이 못 따라온 채 닫혔다 — 원본은 쥔다 */
    });
    else if (had) old = [];
    files = old.concat(files);
    if (old.length || kfids.length > was) draw(); else if (ftook.length) draftFiles();
    if (kfids.length > was) draftText();
  }
  /* 처음 한 번 — 다른 이슈의 오래되고 넘치는 파일 칸을 버린다 */
  function filesPrune(){
    idb('readwrite', function(st){
      var q = st.getAllKeys();
      q.onsuccess = function(){
        var ks = (q.result || []).map(String).filter(function(k){ return FILES_KEY.test(k) && k.indexOf(iid + ':') !== 0; }), l = [];
        ks.forEach(function(k){ var g = st.get(k); g.onsuccess = function(){ l.push([k, g.result]); if (l.length === ks.length) filePrune(l, Date.now()).forEach(function(x){ st['delete'](x); }); }; });
      };
    });
  }
  /* 글 칸에도 올리는 중 말풍선에도 없는 첨부의 원본은 놓는다 */
  function blobTrim(){
    var on = {};
    [kfids].concat(Object.keys(pends).map(function(n){ return pends[n].kf; })).forEach(function(l){ l.forEach(function(x){ on[x.id] = true; }); });
    Object.keys(blobs).forEach(function(id){ if (!on[id]) delete blobs[id]; });
  }
  /* 관제소에 없다는 첨부를 목록에서 빼며, 원본이 있는 것은 파일로 돌려준다 */
  function blobBack(list, l){
    var back = [];
    list.forEach(function(x){ if (l.indexOf(String(x.id)) >= 0 && blobs[x.id]) back.push(blobs[x.id].f); });
    return back;
  }
  function goneFrom(l){ return function(x){ return l.indexOf(String(x.id)) < 0; }; }
  function lostFiles(l){
    var back = blobBack(kfids, l);
    if (kfids.some(function(x){ return l.indexOf(String(x.id)) >= 0 && !blobs[x.id]; })) say(FILE_GONE);      /* 원본이 여기 없어 되돌리지 못한다 */
    kfids = kfids.filter(goneFrom(l)); files = files.concat(back);
    draw();
    return back;
  }
  /* 처음 세운 글 — 되살린 글들(`parts`)과 그 뒤의 `late` */
  function whole(){ var t = parts.join('\n'); return late ? draftJoin(t, late) : t; }
  /* 커서는 친 자리에 둔다. 그대로면 안 쓴다 — 쓰면 자판의 조합이 끊긴다 */
  function refill(){
    var t = whole();
    if (ta.value === t) return;
    ta.value = t;
    if (late && document.activeElement === ta && ta.setSelectionRange) ta.setSelectionRange(t.length - lateEnd, t.length - lateEnd);
  }
  if (talk && ta) {
    dprune();
    /* `late` 는 이 스크립트가 오기 전에 친 글이다(이슈 #20851, 칸의 `autocomplete="off"` 가 브라우저의 되살리기와 가른다) — 남긴 글 뒤에 잇는다 */
    var d0 = dread(DRAFT), recs = sentRecs(), parts = [], asks = [], late = d0 && d0.t === ta.value ? '' : String(ta.value || ''), lateEnd = late.length - (ta.selectionStart || 0);
    if (d0) { swapMid = d0.s || ''; kfids = (d0.f || []).slice(); }
    if (d0 && d0.t && late.indexOf(d0.t) !== 0) parts.push(d0.t);
    if (d0 && !late) sentOnce = onceOf(d0);
    var c0 = sentOnce || (parts.length ? onceOf(d0) : null), had0 = parts.length;
    if (c0) { c0.late = !!late; asks.push(c0); }
    /* 답을 못 받은 글을 글 칸에 되살린다 — 먼저 보낸 것이 앞이다. 하나뿐이고 다른 글이 없으면 그대로 다시 보낼 때 같은 열쇠로 간다 */
    recs.forEach(function(d, i){
      if (!asks.some(function(c){ if (c.k === d.o) c.rec = d.rec; return c.k === d.o; })) asks.push({k: d.o, t: d.t, f: d.f, p: d.p, more: moreOf(d), rec: d.rec});
      if (d.t && !parts.some(function(t){ return t.indexOf(d.t) >= 0; })) parts.splice(parts.length - had0, 0, d.t);
      kfids = kfids.concat(d.f.filter(function(x){ return !kfids.some(function(y){ return y.id === x.id; }); }));
      swapMid = swapMid || d.s || '';
    });
    if (recs.length === 1 && !had0 && !late) sentOnce = asks[0];
    if (kfids.length || recs.length) { dhold = true; draw(); dhold = false; }
    refill();
    dsync = String(ta.value || '');
    var asked = asks.length ? Promise.all(asks.map(onceAsk)) : null;
    widen();
    syncBind();
    /* 같은 문서에서 앞서 묶였다 떨어진 면은 올리던 것을 끊고 제 칸을 놓는다 */
    win.wdTalkFiles = (win.wdTalkFiles || []).filter(function(o){ if (o.gone()) o.leave(); else return true; }).concat({gone: gone, leave: function(){ if (sync) sync.land(); Object.keys(flocks).forEach(fileFree); }});
    if (sync) fkey = iid + ':' + onceKey();
    if (late) draftText(); else if (d0 && d0.i > 0) dset(DRAFT, d0.t);            /* 옛 탭 저장소의 글이면 기기 저장소로 한 번 옮긴다(기기 글은 쓴 때를 그대로 둔다). 맞춘 표시도 함께 가게 묶은 뒤에 한다 */
    ta.addEventListener('input', draftText);
    /* 다른 창이 쓰던 글을 바꾸거나 지웠다 — `storage` 는 같은 기기의 다른 창에만 온다. 폰 앱은 창이 가려진 동안 놓칠 수 있어 다시
       보일 때도 한 번 읽는다 */
    if (win.addEventListener) win.addEventListener('storage', function(e){ if (!e || e.key == null || e.key === DRAFT) dfollow(); else if (e.newValue == null) recHold(e.key); });
    if (document.addEventListener) document.addEventListener('visibilitychange', function(){ if (document.visibilityState !== 'hidden') dfollow(); });
    /* 고른 파일 되살리기는 비동기다 — 끝나면 `draftReady` 가 풀린다(이슈 목록 묶음의 고치기 `?edit=` 가 그 뒤에 돈다, 이슈 #20289). 고치기가
       먼저 글 칸을 채웠으면(`filled`) 늦게 온 옛 파일을 그 글에 붙이지 않는다. IndexedDB 가 없거나 답이 없으면 1.5초 뒤 풀린다 */
    draftReady = new Promise(function(res){
      var done = false, fin = function(){ if (!done) { done = draftDone = true; if (swapMid) draftText(); res(); } };
      setTimeout(fin, 1500);
      if (!win.indexedDB) { fin(); return; }
      fileRecs().then(function(l){ filesBack(l); fin(); filesPrune(); });
    });
    /* 저장된 파일이 되살아나고, 답을 못 받은 글이 갔는지 안 뒤에 맞춘다 — 이미 받은 글을 초안으로 다시 올리지 않게. 물음의 답은 5초까지만 기다린다 */
    if (sync) Promise.all([draftReady, asked && Promise.race([asked, new Promise(function(res){ setTimeout(res, 5000); })])]).then(sync.start);
  }
  /* 기기 사이에 잇기(이슈 #20783) — 글 칸을 읽고 쓰는 손을 준다. 맞추는 규칙과 요청은 `web/draftsync.js` 에 있다 */
  function syncBind(){
    if (root.dataset.sync !== '1' || !win.WDDraft) return;
    var slot = document.createElement('div');
    slot.className = 'tk-dline';
    slot.setAttribute('role', 'status');
    prev.parentNode.insertBefore(slot, prev.nextSibling);
    sync = win.WDDraft.bind(root, {
      url: String(root.dataset.flow || '').replace(/\/talk\/flow$/, '/talk/draft'), ta: ta, slot: slot, join: draftJoin, gone: gone,
      token: function(){ return form.querySelector('input[name=token]').value; },
      /* 대신할 글의 표지는 글이나 올라간 첨부가 있을 때만 다른 기기로 간다 — 새 파일만 든 글의 것은 그 파일과 함께 이 기기에 있다 */
      get: function(){ var t = String(ta.value || ''); return {t: t, s: t || kfids.length ? swapMid : '', f: kfids.map(function(x){ var o = draftFile(x); delete o.src; return o; })}; },
      set: function(d){ put(d.t, d.f, d.s || (!d.t && !d.f.length && files.length ? swapMid : '')); relayDraw(); },
      lost: lostFiles,
      max: (parseInt(root.dataset.syncMb, 10) || 0) * 1048576, files: function(){ return files.slice(); },
      shed: function(l, n){ return lostFiles(l.filter(function(i){ return blobs[i]; }).slice(0, n)); },
      landed: function(f, x){
        files = files.filter(function(y){ return y !== f; });
        kfids.push(draftFile(Object.assign({}, x, {src: srcOf(f)}))); blobs[x.id] = {f: f, safe: false};
        draw(); draftText();
      },
      safe: function(l){
        var on = l.filter(function(id){ return blobs[id] && !blobs[id].safe; });
        on.forEach(function(id){ blobs[id].safe = true; });
        if (on.length) draftFiles();
      },
      theirs: function(l){ theirs = l; drawOnly(); }, win: function(){ return fkey; }, heirs: function(){ return fheirs; },
      save: dsave, late: !!late, since: recs.length ? recs[recs.length - 1].at : 0, held: [].concat.apply([], recs.map(function(d){ return d.f.map(function(x){ return String(x.id); }); })),
      stored: function(first){ var d = dread(DRAFT); if (first && d) dmine = d.raw; return d && (first || d.raw !== dmine) ? d : null; },
      /* 좁은 창(조수 창)도 마우스를 쓰면 데스크톱이다 */
      kind: function(){ return win.matchMedia && win.matchMedia('(pointer:coarse)').matches ? 'phone' : 'desk'; },
      now: function(){ return conn().t; }, waits: function(){ return !!frag && frag.dataset.wait === '1' && !off; }});
  }
  /* 글 칸의 글을 내보내는 폼(FormData 나 사전)에 초안의 표를 싣고 `sent.dr` 에 남긴다 — 다른 기기와 겹쳐 눌러도 한 번만 간다 */
  function pressed(fd, sent, again){
    if (!sync) return;
    sent.dr = sync.press(again);
    stamped(fd, sent.dr.fields);
  }
  function stamped(fd, f){ Object.keys(f).forEach(function(k){ if (fd.append) fd.append(k, f[k]); else fd[k] = f[k]; }); }
  /* 글이 글 칸에 남은 채 나간 보내기가 안 됐다. 다른 기기가 같은 글을 먼저 보냈으면 걷는다 */
  function unsent(sent, res){
    var j = res.j || {};
    if (!sync || !sent.dr) return;
    if (j.spent && j.same) { sentClear(sent); return; }
    if (j.gone) { lostFiles(j.gone); draftText(); }
    sync.done(sent.dr, j.spent ? 'new' : 'back');
  }
  /* 새로 읽었더니 답을 못 받은 글이 글 칸에 있다(이슈 #20714) — 그 열쇠로 묻기만 한다(`question`). 이을 때는 글과 첨부 번호도 실어, 다른 기기에서 이미
     나간 글인지까지 듣는다(`same`). 물음은 무엇을 실어도 아무것도 안 만든다. 서버가 받은 글이면 글 칸을
     비운다: 그 줄은 대화에 선다(못 갔으면 거기서 다시 보낸다). 서버가 모르거나 답이 없으면 글과 열쇠를 둔다. 다른 창이 취소한 글이면 열쇠만 버린다 — 그
     열쇠로는 다시 안 간다. 기다리는 사이 보냈으면 그 보내기가 답을 받고, 고쳤으면 고친 글은 둔다 */
  function onceAsk(c){
    var fd = question({sid: sid(), once: c.k, dr: c.p && {fields: c.p}});
    if (c.p) { fd.append('text', c.t); if ((c.f || []).length) fd.append('fids', idsOf(c.f)); }
    return post(base(), fd).then(function(res){
      var j = res.j, same = !!sentOnce && sentOnce.k === c.k, own = same || c.late, at = parts.indexOf(c.t);
      if (!j.mid && !(j.spent && j.same)) {
        if (c.rec && res.status && res.status < 500) { draftText(); ddel(c.rec); }      /* 이제 글 칸의 글이다 */
        return;
      }
      if (c.rec) ddel(c.rec);
      if (!own && !c.rec) return;
      if (same) sentOnce = null;
      if (String(ta.value || '') === whole() && (at >= 0 || !c.t) && (j.state !== 'withdrawn' || j.moved)) {
        if (at >= 0) parts.splice(at, 1);
        refill(); if (!ta.value) swapMid = '';
        kfids = kfids.filter(goneFrom((c.f || []).map(function(x){ return String(x.id); })));      /* 그 글과 함께 갔다 */
        drawOnly();
        quickReset();
        graceAt = Date.now() + SEND_GRACE_MS; graceFrag = true;      /* 보내려던 손이 [멈춤]을 누르지 않게(`sendTalk` 과 같다) */
        relayDraw(); shared(); refresh();
      }
      draftText();
    });
  }
  /* 파일마다 막대 채움 — 올린 바이트를 FormData 차례의 파일 크기로 나눈다 */
  function fills(p){
    var left = p.loaded;
    return p.files.map(function(f){
      var sz = f.size || 0, r = sz ? Math.min(1, Math.max(0, left) / sz) : (p.state === 'sent' ? 1 : 0);
      left -= sz;
      return Math.round(r * 100);
    });
  }
  /* 말풍선의 겉 — 서버의 내 글(`sessionchat._look_html`)과 같은 꼴이라 그 줄이 서며 걷혀도 그림이 안 움직인다(이슈 #20705) */
  function pct(p){ var sz = total(p.files); return sz ? Math.floor(p.loaded / sz * 100) : 0; }
  function pendLook(p){
    if (p.moving) return {sa: 'more', menu: null, line: MOVE_LINE};
    if (p.state === 'bad') return {sa: 'more', cls: ' bad', menu: ['again', 'move', 'resend'], foot: p.unsure ? '세션이 받았을 수도 있다' : '세션은 아직 이 글을 모른다',
                                   line: (p.unsure ? '들어갔는지 모름' : '전달 안 됨') + ' · ' + esc(p.why)};
    if (p.due) return {sa: 'undo', menu: ['again', 'move'], line: '<span class="sa-n" aria-hidden="true"></span>초 뒤 ' + (p.to ? esc(p.to) + '에게' : '보냄')};
    return {sa: p.state === 'sent' && p.told ? 'stop' : 'undo', menu: p.mid && p.state === 'sent' ? ['again', 'move'] : null,
            line: p.state === 'up' && p.files.length ? '올리는 중 <span class="tk-upn">' + pct(p) + '</span>%' : '보내는 중'};
  }
  function pendHtml(p){
    var bad = p.state === 'bad', fl = fills(p), k = pendLook(p), H = win.WDSent.pure;
    /* 칸도 서버와 같다 — 그림 64px(답하기 전의 내 글, `web/talk.css`)이 앞, 파일 알약이 뒤. 돌아온 첨부(`kf`)는 이미 올라간 파일이다 */
    function pic(src, bar){ return '<span class="pf"><img alt="" src="' + esc(src) + '">' + bar + '</span>'; }
    function pill(name, sz, bar){ return '<span class="pill tm-file">' + icon('attach_file') + ' ' + esc(name || '파일') + (sz ? ' <span class="sub">' + sz + '</span>' : '') + bar + '</span>'; }
    var a = [], b = [];
    p.kf.forEach(function(f){ if (f.img) a.push(pic(p.kurls && p.kurls[f.id] || fileUrl(f.id), '')); else b.push(pill(f.name, '', '')); });
    p.files.forEach(function(f, i){
      var bar = bad ? '' : '<span class="bar"><i data-i="' + i + '" style="width:' + fl[i] + '%"></i></span>';
      if (p.urls[i]) a.push(pic(p.urls[i], bar)); else b.push(pill(f.name, sizeWord(f.size || 0), bar));
    });
    var pics = a.concat(b).join('');
    return '<div><span class="who">내 글</span>' + (p.head ? '<div class="sa-swap">' + esc(p.head) + '</div>' : '')
      + (p.text ? '<div class="txt">' + esc(p.text) + '</div>' : '') + (pics ? '<div class="files">' + pics + '</div>' : '')
      + '<div class="sa-line' + (k.cls || '') + '">' + k.line + '</div></div>' + H.side(k.sa, clock(p.born, true), p.want || p.moving) + (k.menu ? H.menu(k.menu, k.foot || '') : '');
  }
  function pendDraw(p){
    if (!p.el) {
      p.el = document.createElement('div');
      p.el.dataset.k = 'p:' + p.n;
      p.el.dataset.p = String(p.n);
      if (pend) pend.appendChild(p.el);
    }
    var d = p.el.dataset, at = inside(p.el);
    p.el.className = 'ln mine pend' + (p.state === 'bad' && !p.moving ? ' bad' : '');
    /* 서버가 아는 글이면 누름이 서버로 간다 — 다시 보내는 동안의 옛 mid 는 아니다 */
    if (p.mid && p.state !== 'up') { d.mid = p.mid; d.sid = p.sid || ''; d.look = pendLook(p).sa; } else { delete d.mid; delete d.look; }
    if (p.due) d.due = String(p.due); else delete d.due;
    p.el.innerHTML = pendHtml(p);
    if (at) oneFocus(p.el);
    if (!root.tkSent) return;
    root.tkSent.turn('p:' + p.n, pendLook(p).sa);      /* 「못 갔다」로 바뀌며 취소가 점 셋이 되는 순간 누른 손이 메뉴를 열지 않게 */
    if (d.mid) root.tkSent.turn(p.mid, pendLook(p).sa, 'p:' + p.n);
    root.tkSent.sync();
  }
  function inside(el){ var a = document.activeElement; return !!(a && typeof el.contains === 'function' && el.contains(a)); }
  function oneFocus(el){ var b = el && el.querySelector ? el.querySelector('.sa-one') : null; if (b && b.focus) b.focus({preventScroll: true}); }
  /* 올리는 중 — 막대와 몫(%)만 고친다(그림을 다시 그리지 않는다) */
  function pendProgress(p){
    var fl = fills(p), n = p.el && p.el.querySelector ? p.el.querySelector('.tk-upn') : null;
    each(p.el, '.bar>i', function(b){ b.style.width = fl[+b.getAttribute('data-i')] + '%'; });
    if (n) n.textContent = String(pct(p));
  }
  /* 그림을 누르고 있으면 뗀 뒤에 한다 — 눌린 말풍선을 갈면 click 이 안 온다(`web/sentact.js` `S.after`) */
  function unpressed(f){ if (root.tkSent) root.tkSent.after(f); else f(); }
  /* `ask` — 답을 못 받은 보내기가 어떻게 됐는지 묻는다(`lostSend`). 열쇠만 싣고 글과 파일은 안 싣는다: 서버는 이 폼으로 아무것도 안 만든다. 이미
     받았을 수 있어 끊어서 취소하지 않고, 막대도 처음부터 다시 안 채운다 */
  function upload(p, ask){
    var x = new XMLHttpRequest();
    p.xhr = x; p.state = 'up'; p.why = '';
    if (!ask) { p.loaded = 0; p.out = false; p.unsure = false; }
    pendDraw(p);
    x.open('POST', base());
    x.setRequestHeader('Accept', 'application/json');
    if (x.upload) x.upload.onprogress = function(e){
      if (p.xhr !== x || ask) return;
      var sz = total(p.files), head = e.lengthComputable ? Math.max(0, e.total - sz) : 0;      /* 파일 앞 글 칸 몫은 뺀다 */
      p.loaded = Math.max(0, Math.min(sz, e.loaded - head));
      pendProgress(p);
    };
    /* 본문이 다 나갔다 — 여기서부터는 끊어도 서버가 받는다(취소는 답을 기다려 서버에 묻는다, `pendAct`) */
    if (x.upload) x.upload.onload = function(){ if (p.xhr === x) p.out = true; };
    x.onload = function(){ unpressed(function(){
      if (p.xhr !== x) return;
      var j = null;
      try { j = JSON.parse(x.responseText); } catch (y) { j = null; }
      j = j && typeof j === 'object' ? j : {};
      /* 비밀값으로 보여 막혔다(이슈 #20765) — 아무것도 저장되지 않았다. 「그대로 보낸다」면 같은 글을 다시 올리고, 「고쳐 쓴다」면 글과 파일을 글 칸에 돌려준다 */
      var S = window.wdSecret, gate = S && !ask ? S.answered(x.status, x.responseText) : null;
      if (gate) {
        if (p.want) { pendBack(p); return; }
        S.ask(gate, {verb: '보낸다', token: form.querySelector('input[name=token]').value, n: p.files.length}).then(function(how){
          if (p.xhr !== x) return;
          if (how === 'allow') upload(p); else pendBack(p);
        });
        return;
      }
      if (ask && !j.mid) { p.xhr = null; lostSend(p); return; }      /* 물음이 거절됐거나 기록이 없다 — 글이 안 갔다는 답이 아니다 */
      if (loggedOut(x.responseURL)) landed(p, 403, {error: LOGIN_NOTE}); else landed(p, x.status, j);
    }); };
    x.onerror = function(){ unpressed(function(){ if (p.xhr === x) { p.xhr = null; lostSend(p, UNREACHED); } }); };
    x.send(ask ? question(p) : p.fd);
  }
  function question(p){
    var fd = new FormData();
    fd.append('token', form.querySelector('input[name=token]').value);
    fd.append('sid', p.sid);
    fd.append('once', p.once);
    fd.append('again', '1');
    if (p.dr) stamped(fd, p.dr.fields);
    return fd;
  }
  /* 보냈거나 다시 보냈는데 답을 못 받았다 — 본문이 다 나갔으면 서버가 받았을 수 있다. 1초 뒤 한 번, 어떻게 됐는지 묻는다(`again=1` —
     `sessionchat.send`, `sessionacts` 의 `resend`). 저절로 다시 보내지 않는다. 그 답도 못 받거나 서버에 기록이 없으면 말풍선에 「들어갔는지
     모름」과 처음 까닭으로 남고, 「다시 보내기」는 사람이 누른다 */
  function lostSend(p, why){
    if (p.out && !p.asked) {
      p.asked = true; p.lost = why;
      setTimeout(function(){ if (pends[p.n] === p && p.state === 'up' && !p.xhr) { if (p.mid) pendResend(p, true); else upload(p, true); } }, ASK_MS);
      return;
    }
    p.unsure = p.out;
    failed(p, p.out ? p.lost : why, p.out);
  }
  /* 응답 — mid 가 있으면 그 글은 기록에 섰다: 다음 조각에 그 줄이 서면 말풍선을 걷는다(서버 줄이 대신한다). `failed`(502 + mid,
     인계 중 새 세대 소켓 없음 등)는 그 줄이 설 때까지 「전달 안 됨」 + [다시 보내기](mid 로 `resend`) — 그 실이 대화를 안 그리면
     서버 줄이 영영 안 선다. mid 없이 실패면 그 자리에서 「전달 안 됨」. `retarget` 이면 받는 세션을 그 세션으로 바꾼다(설계 6.7) */
  function landed(p, status, j){
    p.xhr = null;
    p.unsure = !!j.unsure;                             /* 세션이 답하지 않아 들어갔는지 모른다 */
    /* 그새 닫힌 임시 조수다(409 `closed`, 결정 35) — 보내지 않았다. 그 글과 사진은 조수 글 칸으로 옮기고 끝난 대화 꼴이 된다 */
    if (j.closed && role === 'temp' && p.dr && sync.live()) { pendBack(p); if (closedNow) closeMove(); else closedSet(true); refresh(); return; }
    if (j.closed && role === 'temp') { var back = blobBack(p.kf, p.kf.map(function(x){ return String(x.id); })), left = p.kf.filter(function(x){ return !blobs[x.id]; }); pendDrop(p); dsentDrop(p); closeMove({text: p.text, files: back.concat(p.files), kf: left}); closedSet(true); refresh(); return; }
    /* 이 열쇠의 글은 다른 기기에서 나갔거나 지워졌다(이슈 #20783) — 그것이 이 글이라고 관제소가 말할 때만 걷고, 아니면 글과 첨부를 글 칸에 돌려준다 */
    if (j.spent && p.dr) {
      if (j.same) { pendDrop(p); dsentDone(p); sync.done(p.dr, 'sent'); } else pendBack(p, 'new');
      say(j.error || ''); refresh();
      return;
    }
    /* 다른 기기에서 보내는 중이라 안 보냈다 — 글을 돌려준다. 그 보내기가 되면 맞추며 비고, 안 되면 다시 누른다 */
    if (j.busy && p.dr) { pendBack(p); say(j.error || ''); return; }
    /* 관제소에 없는 첨부가 있다 — 보내지 않았다. 그것을 뺀 글을 돌려준다 */
    if (j.gone && p.dr) {
      p.files = blobBack(p.kf, j.gone).concat(p.files);
      p.kf = p.kf.filter(goneFrom(j.gone));
      pendBack(p); say(j.error || '');
      return;
    }
    if (j.mid && p.dr) sync.done(p.dr, 'sent');
    /* 답을 못 받은 사이 다른 창이 취소하거나 옮긴 글이다 — 취소했으면 여기에도 돌려준다. 그 창이 넣은 글을 이미 따라왔으면 또 넣지 않는다 */
    if (j.mid && j.state === 'withdrawn') {
      var cur = String(ta.value || ''), here = !!p.text && (cur + '\n').indexOf(p.text + '\n') === 0;
      if (j.moved) dsentDone(p);
      if (j.moved || here) { pendDrop(p); dsentDrop(p); } else { p.unsure = false; pendBack(p); }
      if (!j.moved && root.tkSent) { if (p.want) root.tkSent.gave(); else root.tkSent.gave(false, true); }
      refresh();
      return;
    }
    if (j.mid) { dsentDone(p); shared(); }        /* 받아졌다 — 남겨 둔 쓰던 글을 걷는다(이슈 #20252 리뷰) */
    if (j.mid && p.when === 'temp' && j.state === 'temp') giveMids[String(j.mid)] = 1;     /* 뜨면 그 대화로(결정 31, `givenSync`) */
    if (j.unstopped && p.stopping) note(NOTE_UNSTOPPED);
    if (j.retarget && j.retarget.sid && sel && sel.value !== String(j.retarget.sid)) { sel.value = String(j.retarget.sid); switched(); }
    if (j.retarget && j.retarget.note) note(esc(j.retarget.note));
    if (j.mid && j.state === 'failed') {
      p.mid = String(j.mid); p.at = Date.now();
      if (j.sid) p.sid = String(j.sid);                 /* 행을 쓴 sid — 인계 중 소켓 실패는 새 세대 sid 로 섰다 */
      failed(p, j.error || j.note || 'HTTP ' + status);
      pendSweep();
      refresh();
      return;
    }
    if (j.mid) {
      var want = p.want;
      p.mid = String(j.mid); p.state = 'sent'; p.loaded = total(p.files); p.at = Date.now(); p.want = false;
      if (j.sid) p.sid = String(j.sid);
      p.told = j.state === 'sent' || j.state === 'waking';                  /* 세션이 이미 받았다 — 그림은 멈춤이다 */
      p.due = +j.due_ms || 0; p.to = j.state === 'temp' ? root.dataset.tname || '' : '';
      pendDraw(p);
      say(j.error || j.note || j.stop_note || '');     /* 멈춤이 안 걸렸거나(#2395) 안 풀렸다(#20676) */
      pendSweep();
      refresh();
      if (want && root.tkSent) root.tkSent.undo(p.mid);      /* 올리는 중에 누른 취소 — 이제 서버가 판정한다 */
      return;
    }
    var why = j.error || j.note || 'HTTP ' + status;
    if (j.files) why += ' — ' + j.files.map(function(f){ return f.name + ': ' + f.reason; }).join(' · ');
    /* 관제소가 까닭을 적은 답이면 안 받은 것이다 — 취소를 눌렀던 글이면 글 칸으로 온다. 중계나 앞단이 낸 5xx 와, 취소를 눌렀는데 들어갔는지 모른다는
       답은 답을 잃은 것과 같다 */
    if (status >= 500 && (!j.error || (p.want && j.unsure))) { lostSend(p, why); return; }
    failed(p, why);
  }
  /* 못 보냈다. 올리는 중에 취소를 눌렀던 글이면 글 칸으로 돌려준다. 들어갔는지 모르면(`lost`) 돌려주지 않는다 — 세션이 받았으면 같은 글이 글
     칸에도 있어 두 번 간다. 말풍선에 남기고 사람이 고른다 */
  function failed(p, why, lost){
    why = String(why).replace(/^들어갔는지 모른다 · /, '');   /* 다른 PC 의 모름 까닭(`sessionchat.UNSURE_FAR`) — 줄 머리가 이미 말한다 */
    p.state = 'bad'; p.why = why; p.due = 0;
    if (p.want && !lost) { pendBack(p); if (root.tkSent) root.tkSent.gave(p.unsure); return; }
    p.want = false;
    pendDraw(p);
    if (lost && root.tkSent) root.tkSent.say('들어갔는지 모름 · ' + why);
  }
  /* 서버 행이 있는 실패 글의 [다시 보내기] — 같은 FormData 를 다시 올리면 실패 행이 둘 남는다. #2112 사다리 [다시 보내기]와 같은
     `resend`(그 행의 sid·mid)로 보낸다. 이미 다시 보냈으면(늦음 `resent`) 말풍선을 걷는다 — 새 글이 흐름에 선다. `ask` 는 보내지 않고 묻기만
     한다(`lostSend`) */
  function pendResend(p, ask){
    p.state = 'up'; p.why = ''; p.loaded = total(p.files); p.out = true;
    pendDraw(p);
    op('resend', ask ? {mid: p.mid, again: 1} : {mid: p.mid}, p.sid).then(function(res){ unpressed(function(){
      if (pends[p.n] !== p) return;
      var j = res.j || {}, want = p.want;
      if (!j.mid && (ask || !res.status || (res.status >= 500 && !j.error))) { lostSend(p, res.status ? 'HTTP ' + res.status : UNREACHED); return; }
      if (j.late === 'resent') { pendDrop(p); refresh(); if (want && j.mid && root.tkSent) root.tkSent.undo(String(j.mid)); return; }
      landed(p, res.status, j);
    }); });
  }
  function pendDrop(p){
    delete pends[p.n];
    if (p.el && pend) pend.removeChild(p.el);
    p.el = null;
    p.urls.concat(Object.keys(p.kurls || {}).map(function(id){ return p.kurls[id]; })).forEach(function(u){ if (u) URL.revokeObjectURL(u); });
  }
  /* 취소가 받아들여졌다 — 그 글의 말풍선을 걷는다 */
  function pendOff(mid){ Object.keys(pends).forEach(function(n){ if (pends[n].mid === mid && pends[n].state !== 'up') pendDrop(pends[n]); }); }
  /* 서버 줄이 섰나 — 섰으면(또는 mid 를 받고 PEND_LINGER 가 지났으면) 걷는다. 초 세기(`tick`, 그린 뒤에도 부른다)마다 */
  function pendSweep(){
    var S = root.tkSent, gone1 = false;
    if (S && S.held()) return;
    Object.keys(pends).forEach(function(n){
      var p = pends[n];
      if (!p.mid || p.state === 'up') return;
      /* 넘길 때가 지났는데 서버 줄이 안 선다 — 이제 넘어갔다고 본다. 「1초 뒤 보냄」과 취소로 서 있지 않게. 사람이 이미 눌러 그린 줄은 둔다 */
      if (p.due && conn().t > p.due + 1500) { p.due = 0; p.told = true; if (!p.el.saWas) pendDraw(p); }
      var ok = /^[\w-]+$/.test(p.mid), ln = ok ? body.querySelector('[data-k="m:' + p.mid + '"]') : null;
      if (!ln && (p.state !== 'sent' || (ok && Date.now() - p.at <= PEND_LINGER))) return;
      var at = !!p.el && inside(p.el);
      pendDrop(p); gone1 = true;
      if (at) oneFocus(ln);                            /* 그림에 있던 초점은 서버 줄의 같은 그림으로 */
    });
    if (gone1 && S) S.chase();                         /* 걷은 말풍선의 취소가 답을 못 받았으면 글을 받아 온다 */
  }
  /* 글과 파일을 글 칸으로 — 들어갔는지 모르는 글이면 고쳐 보낼 때 그 글을 대신한다고 함께 보낸다 */
  function pendBack(p, how){
    pendDrop(p);
    dsentDrop(p);
    composeBack(p.text, p.kf, p.unsure && p.mid ? p.mid : p.swap, p.files);
    if (p.dr) sync.done(p.dr, how || (p.unsure ? 'new' : 'back'));      /* 들어갔는지 모르는 글은 새 글로 친다 — 서버가 비웠어도 글 칸에 남는다 */
  }
  /* 말풍선의 조작(누름과 메뉴는 `web/sentact.js` 가 받는다) — `resend` 다시 보내기(같은 FormData, 서버 행이 있으면 그 행을), `again` 다시
     쓰기, `undo` 취소. 글 칸에 돌려줬으면 참이다. 본문이 다 나간 뒤의 취소는 끊지 않는다 — 서버가 받아 보낼 글을 글 칸에도 두면 두 번
     간다. 표지만 남겨 답이 온 뒤 서버에 취소를 묻는다(`landed`·`failed`) */
  function pendAct(n, k){
    var p = pends[n || ''];
    if (k === 'peek') return p || null;                /* 다른 대화로 옮기는 창이 읽는다 — 말풍선은 그대로다. 산 물건이라 `mid` 가 나중에 선다 */
    if (!p) return false;
    /* 옮기는 답을 기다린다 — 그동안 이 글은 다시 보내지도 글 칸으로 가져오지도 못한다(두 번 가지 않게) */
    if (k === 'hold' || k === 'free') { p.moving = k === 'hold'; pendDraw(p); return true; }
    if (k !== 'gone' && p.moving) return false;
    if (k === 'gone') { dsentDone(p); pendDrop(p); draftText(); if (p.dr) sync.done(p.dr, 'sent'); return true; }      /* 다른 대화가 받았다 */
    if (k === 'undo') {
      if (p.state !== 'up' || p.want) return false;
      if (!p.xhr || p.out) { p.want = true; pendDraw(p); return false; }
      var x = p.xhr;
      p.xhr = null;
      try { x.abort(); } catch (y) { /* 이미 끝났다 */ }
    } else if (p.state !== 'bad') return false;
    else if (k === 'resend') { p.asked = false; if (p.mid && /^[\w-]+$/.test(p.mid)) pendResend(p); else upload(p); return false; }
    else if (k !== 'again') return false;
    pendBack(p);
    return true;
  }
  /* 대신할 앞 글의 한 줄(서버 `sentact.swap_line` 과 같은 글) — 그 글이 화면에 있을 때만 안다. 없으면 서버가 그린 줄에만 선다 */
  function swapHead(mid){
    var ln = mid ? body.querySelector('[data-k="m:' + mid + '"]') : null, t = ln && ln.querySelector ? ln.querySelector('.txt') : null;
    var h = t ? String(t.textContent).replace(/\s+/g, ' ').trim().slice(0, 60).trim() : '';
    return h ? '「' + h + '」 대신 이 글을 따른다.' : '';
  }
  /* 보내기(판단 36) — 누르는 즉시 말풍선을 세우고 입력칸·칩을 비운다(다음 글을 곧바로 쓴다). 여럿이 함께 올라갈 수 있다 */
  function sendTalk(fd, stopping, s, when, once, dr){
    var fl = files.slice(), p = {n: ++pn, text: String(ta.value || ''), files: fl, fd: fd, once: once, stopping: stopping, sid: s, when: when || '',
                                 kf: kfids.slice(), swap: swapMid, head: swapHead(swapMid), born: conn().t, dr: dr, urls: fl.map(function(f){ return isPic(f) ? URL.createObjectURL(f) : ''; })};
    pends[p.n] = p;
    if (root.tkPair) root.tkPair.sent();               /* 다음 글을 보냈다 — 흐름 끝의 앞 글과 답은 걷는다(이슈 #20883) */
    if (sync) { p.kurls = {}; p.kf.forEach(function(x){ var b = blobs[x.id]; if (b && isPic(b.f)) p.kurls[x.id] = URL.createObjectURL(b.f); }); }
    kfids = [];
    dsentKeep(p);                                      /* 대신할 글도 함께 남으니 그 뒤에 지운다 */
    ta.value = ''; files = []; kfids = []; swapMid = '';
    if (dr) sync.cut(dr);
    quickReset();                                      /* 코드가 칸을 바꾸면 input 이 안 온다 — 열린 「/」 목록이 다음 Enter 를 먹는다 */
    graceAt = Date.now() + SEND_GRACE_MS; graceFrag = true;     /* 비운 칸이 곧바로 [멈춤]이 되지 않게(`stopSync`) */
    if (role) { sentAt = Date.now(); setTimeout(stopSync, SENT_MS + 20); }     /* 조수 대화 폰 보내기 자리의 체크 1초(결정 59) */
    draw(); draftText(); say('');
    upload(p);
  }
  function idsOf(l){ return l.map(function(f){ return f.id; }).join(','); }
  /* 보내기 한 번의 열쇠(서버 `sessionchat.ONCE_RE`, 16~32자 16진) — 실패 말풍선의 다시 보내기는 같은 FormData 를 다시 올리지만, 처음 글이 갔으면
     또 가지 않고 임시 조수도 하나만 뜬다. 답을 못 받은 뒤의 물음도 이 열쇠로 한다 */
  function onceKey(){
    var h = '', c = win.crypto, a = null;
    try { if (c && c.getRandomValues) { a = new Uint8Array(10); c.getRandomValues(a); } } catch (x) { a = null; }
    for (var i = 0; i < 10; i++) h += ('0' + (a ? a[i] : Math.floor(Math.random() * 256)).toString(16)).slice(-2);
    return h;
  }
  /* `when`(#2395) — 길게 누르기 메뉴가 고른 보내는 때(`now`·`after`·`stop`). 짧게 누름·Ctrl+Enter 는 싣지 않는다(지금처럼) */
  function send(e, when){
    if (e && e.preventDefault) e.preventDefault();
    /* 넘어가기 확인 칸이 선 동안(판단 7·9) — 보내지 않고 확인 단추로 초점만 옮긴다(Ctrl+Enter 도 여기로 온다) */
    if (relayOn) { relayFocus(); return; }
    if (btn.disabled) return;
    if (locked() || closedNow) return;                 /* 대화 면 잠금(판단 26) — 보낼 세션이 없다. 닫힌 임시 조수(결정 35) */
    if (schedBusy) { busySay(); return; }              /* 임시저장·예약을 거는 중이거나 옮기는 중이다 — 같은 글이 두 번 나가지 않게(이슈 #20289) */
    if (!ta.value.trim() && !files.length && !kfids.length) {
      if (talk && root.dcApi && root.dcApi.ask()) { say(''); return; }      /* 남은 결정이 있으면 그 카드를 편다(이슈 #20825) */
      say('보낼 글이나 파일이 없다'); return;
    }
    /* 조수가 턴을 도는 중이다 — 짧게 눌러도, Ctrl+Enter 도 「보내는 때」 메뉴를 연다. 글은 고를 때까지 안 나간다(결정 25) */
    if (!when && secAsk()) { lpPress(e && e.type === 'keydown' ? 'keys' : ''); return; }
    if (sync && sync.hasty()) return;                  /* 다른 기기에만 있는 첨부가 있다(이슈 #20783) */
    var fd = new FormData(), s = sid();
    fd.append('token', form.querySelector('input[name=token]').value);
    fd.append('sid', s);
    fd.append('text', ta.value);
    if (when) fd.append('when', when);
    /* 답을 못 받은 그 글 그대로면 앞 열쇠다(이슈 #20714) — 새로 읽으면 새 파일은 못 되살리니 그런 것이 있으면 다른 글이고, 올라간 첨부는 같아야 같은 글이다 */
    var same = sentOnce && !sentOnce.more && sentOnce.t === ta.value && !files.length && idsOf(kfids) === idsOf(sentOnce.f || []);
    var once = talk || when === 'temp' ? same ? sentOnce.k : onceKey() : '';
    if (once) fd.append('once', once);
    files.forEach(function(f){ fd.append('img', f, f.name || 'image.png'); });
    if (kfids.length) fd.append('fids', idsOf(kfids));     /* 고치기로 돌아온 첨부(이슈 #20289) */
    if (swapMid) fd.append('swap', swapMid);           /* 이 글이 대신할 앞 글(이슈 #20705) */
    /* 「멈추는 중」([멈춤 취소]가 선 지금 줄)에 보내면 서버가 멈춤을 푼다(풀림 1) — 알림 줄로 말한다 */
    var stopping = !!(midslot && midslot.querySelector('[data-act=unstop]'));
    if (talk) { var sent = {}; pressed(fd, sent, same ? sentOnce.p : null); sendTalk(fd, stopping, s, when, once, sent.dr); return; }
    var label = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = '보내는 중…';
    say('');
    fetch(base(), {method: 'POST', body: fd, headers: {'Accept': 'application/json'}, credentials: 'same-origin'})
      .then(function(r){
        return r.text().then(function(t){
          var j = null;
          try { j = JSON.parse(t); } catch (x) { j = null; }
          return {status: r.status, j: j || {}};
        });
      })
      .then(function(res){
        var j = res.j;
        if (j.unstopped && stopping) note(NOTE_UNSTOPPED);
        // 기다리는 중이면 끊고 곧바로 다시 건다(load 가 끊는다). 폴링 갈래는 즉시·2초·5초. 실패(`state` failed)도 mid 가
        // 있으면 비운다 — 그 글은 기록에 「전달 안 됨」으로 서고 거기서 다시 보낸다
        if (j.mid) { ta.value = ''; files = []; draw(); widen(); refresh(); }
        var msg = j.error || j.note || j.stop_note || (j.mid ? '' : 'HTTP ' + res.status);
        if (j.files) msg += ' — ' + j.files.map(function(f){ return f.name + ': ' + f.reason; }).join(' · ');
        say(msg);
      })
      .catch(function(x){ say(SEND_LOST); err.title = '원문: ' + String(x && x.message || x); })     /* 결정 49 */
      .then(function(){ btn.disabled = false; btn.innerHTML = label; });
  }

  if (form) {
    /* 폰 멈춤 꼴(#2395) — 보내기 단추가 [멈춤]이면 누름은 지금 줄 [멈춤]과 같은 조작이다(확인·알림 줄 그대로) */
    form.addEventListener('submit', function(e){
      if (relayOn) { send(e); return; }                /* 확인 칸 동안은 [멈춤] 꼴도 돌지 않는다 */
      if (stopOn && e && e.type === 'submit') { e.preventDefault(); handle('stop', btn); return; }
      /* 조수 대화 폰의 빈 보내기 자리는 돌아가기, 보낸 직후 1초는 체크 표시라 눌러도 아무 일 없다(이슈 #20111 결정 59) */
      var m = role ? secMode() : 'send';
      if (m !== 'send') { if (e && e.preventDefault) e.preventDefault(); if (m === 'back') secLeave(); return; }
      send(e);
    });
    ta.addEventListener('keydown', function(e){
      /* 대화 면(이슈 #20289 판단 18) — Ctrl+Shift+Enter 는 「보내는 때」 메뉴(첫 초점 「임시저장」), Ctrl+S 는 임시저장 */
      if (talk && e.key === 'Enter' && (e.ctrlKey || e.metaKey) && e.shiftKey) { e.preventDefault(); whenOpen('keys'); return; }
      var isS = e.code ? e.code === 'KeyS' : (e.key === 's' || e.key === 'S');     /* 한글 자판에서도 S 자리(이슈 #20289) */
      if (talk && isS && (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey) {
        e.preventDefault();
        if (relayOn) { relayFocus(); return; }        /* 넘어가기 확인 칸 동안 글은 첫 글 자리다 — 임시저장으로 빼지 않는다(판단 7·9) */
        schedSend('kept', ''); return;
      }
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) send(e);
    });
    ta.addEventListener('paste', function(e){
      if (awayWhy) { e.preventDefault(); return; }     /* 읽기만 되는 칸도 이 일은 받는다 — 파일이 붙지 않게 */
      var cd = e.clipboardData;
      if (!cd || !cd.files || !cd.files.length) return;
      add(cd.files);
      if (!cd.getData('text/plain')) e.preventDefault();
    });
    /* 고르거나 그만두면 글 칸으로 — 안 보이는 파일 칸에 초점이 남으면 Enter 가 고르기 창을 또 연다(이슈 #20799) */
    var home = function(){ if (document.activeElement === pick && ta) ta.focus(); };
    pick.addEventListener('change', function(){ add(pick.files); pick.value = ''; home(); });
    pick.addEventListener('cancel', home);
  }
  root.addEventListener('dragover', function(e){
    if (e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') >= 0) e.preventDefault();
  });
  root.addEventListener('drop', function(e){
    if (!e.dataTransfer || !e.dataTransfer.files.length) return;
    e.preventDefault();
    if (awayWhy) return;
    add(e.dataTransfer.files);
  });
  /* 세션을 바꿨다 — 그 세션의 첫 조각을 stamp 없이 곧바로 받는다(기다리던 요청은 load 가 끊는다). 대화 면은 흐름을 비우지
     않는다 — 흐름은 받는 세션과 무관하고 지금 줄·입력칸 안내만 바뀐다(16절 19) */
  function switched(){
    if (!talk) { body.textContent = ''; frag = null; }
    alertEl = null; off = false; offMid = null; offSub = null; offTab = null;
    /* 옛 세션의 머리 칸·카드·알림 줄·확인 칸을 걷는다 — 새 세션 첫 조각이 옛 카드와 맞춰지지 않게(지금 줄은 「불러오는 중」) */
    if (headslot) headslot.textContent = '';
    if (subslot) subslot.textContent = '';
    if (midslot) midslot.innerHTML = NOW_LOADING;
    shown = null; stamp = ''; block = ''; sentPlan = []; drawnAt = 0; pollOnce = false; wdLate = {}; sentCard = {};
    sig = null; offT = null; ret = null; since = Date.now();      /* 새 세션의 첫 조각을 처음부터 기다린다 — 옛 신호로 판정하지 않는다 */
    unnote(); confirmC = null; drawConfirm(); unfolded = false;
    quiet(); say(''); ph(); hints(); fold(); look(); load();
  }
  /* 사람이 받는 세션을 골랐다 — 열린 백그라운드 작업 판은 앞 세션의 것이라 닫는다(저절로 넘어간 회차는 판이 남는다, 이슈 #20124 판단 26) */
  function picked(){ BG.swap(); switched(); }
  if (sel) sel.addEventListener('change', picked);
  /* 받는 세션 시트(판단 23) — 조각이 시트 몸통을 `.tk-sheet` 로 옮겨 둔다. 고르면 시트를 닫고 그 세션으로 받는다 */
  function openSheet(){
    if (!sheet || sheet.open) return;
    if (sheet.showModal) sheet.showModal(); else sheet.setAttribute('open', '');
    if (window.wdBack) window.wdBack.modal(sheet);        /* 폰의 뒤로는 이 시트만 닫는다(이슈 #20682) */
  }
  function pickSid(v){
    if (sheet && sheet.open && sheet.close) sheet.close();
    if (!v || !sel) return;
    if (!pinned) { pinned = true; if (sel.value === v) { stamp = ''; load(); return; } }    /* 고른 세션은 1초 갱신이 안 바꾼다 */
    if (sel.value === v) return;
    sel.value = v;
    picked();
  }
  /* 도구 줄 펼치기 — 누름·Enter·Space 로 `.open` 을 바꾼다(입력 전문과 결과는 늘 실려 있고 CSS 가 펼 때만 보인다) */
  function toggle(b){
    var on = !has(b, 'open');
    if (on) b.classList.add('open'); else b.classList.remove('open');
    b.setAttribute('aria-expanded', on ? 'true' : 'false');
  }
  /* 물음이 여럿인 카드의 물음 줄 — 고른 물음의 칸만 보인다 */
  function qgo(b){
    var cq = b.closest ? b.closest('.cq') : null, qi = b.getAttribute('data-qi');
    each(cq, '[role=tab]', function(x){ x.setAttribute('aria-selected', x.getAttribute('data-qi') === qi ? 'true' : 'false'); });
    each(cq, '.qpane[data-qi]', function(x){ x.hidden = x.getAttribute('data-qi') !== qi; });
    if (cq) cq.scrollTop = 0;
    cues();
  }

  /* ── 조작(판 2, 설계 5.10) ─────────────────────────────────────────────────────────────────────────────────────── */
  /* 곧바로 다시 받는다 — 기다리는 중이면 load 가 끊고 다시 걸고, 폴링 갈래는 즉시·2초·5초 */
  function refresh(){ if (!(frag && frag.dataset.wait === '1')) sentPlan = [2000, 5000]; load(); }
  /* 조작 한 번 — `POST …/sessionchat/<name>`(폼 토큰·sid + data, urlencoded) → {status, j}. 안 닿으면 status 0. `s` 를 주면
     받는 세션 대신 그 sid(올리는 중 말풍선의 다시 보내기 — 그 글을 쓴 세션) */
  function op(name, data, s){
    var all = {sid: s === undefined ? sid() : s};
    Object.keys(data || {}).forEach(function(k){ all[k] = data[k]; });
    return post(base() + '/' + name, all);
  }
  /* POST 한 번(폼 토큰 + data, urlencoded, JSON 응답) → {status, j} — `op` 와 대화 ⋮ 메뉴(`root.scApi.post`, 이슈 #20061)가 쓴다. `data` 가
     FormData 면 그대로 싣는다 — 보내기 주소(`base()`)는 multipart 만 받는다 */
  function post(url, data){
    var form1 = !!data && typeof data.append === 'function', head = {'Accept': 'application/json'};
    if (!form1) head['Content-Type'] = 'application/x-www-form-urlencoded';
    var tok = form ? form.querySelector('input[name=token]') : null, parts = ['token=' + encodeURIComponent(tok ? tok.value : '')];
    if (!form1) Object.keys(data || {}).forEach(function(k){ parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(data[k])); });
    return fetch(url, {method: 'POST', body: form1 ? data : parts.join('&'), credentials: 'same-origin', headers: head})
      .then(function(r){
        var off = r.redirected && loggedOut(r.url);      /* 로그인 화면으로 돌려보낸 답도 200 이다 — 안 닿은 것이다 */
        return r.text().then(function(t){
          var j = null;
          try { j = JSON.parse(t); } catch (x) { j = null; }
          return {status: off ? 0 : r.status, j: j && typeof j === 'object' ? j : {}};
        });
      })
      .catch(function(){ return {status: 0, j: {}}; });   /* fetch 도, 몸통 읽기 끊김도 안 닿음 — 조작이 잠긴 채 남지 않게 */
  }
  /* 알림 줄(결정 59, 시안 `dockNote`) — `html` 은 이미 이스케이프한 글. 띄운 뒤 첫 조각이 기준 상태를 잡고, 그 뒤 조각의
     `data-stamp` 앞부분(상태)이 바뀌면 걷는다 — 띄운 직후 조각은 그 사건(먼저 답함·이미 섬)을 이미 담고 올 수 있다 */
  function note(html, raw){
    if (!noteslot) return;
    noteslot.innerHTML = '<div class="dnote" role="status">' + icon('report_problem') + '<span class="txt"'
      + (raw ? ' title="원문: ' + esc(raw) + '"' : '') + '>' + html + '</span></div>';
    noteOn = true; noteBase = null;
  }
  function unnote(){ if (noteOn && noteslot) noteslot.textContent = ''; noteOn = false; noteBase = null; }
  function noteAge(){
    if (!noteOn) return;
    var head = stamp.split('|')[0];
    if (noteBase === null) noteBase = head;
    else if (head !== noteBase) unnote();
  }
  /* 조작 응답 가름 — 안 닿음(0·5xx)은 지금 줄을 그대로 두고 알림 줄, 늦음(200 + late)은 그 사건의 알림 줄, 오류(4xx)는
     서버 글 그대로(R2). 그 밖은 곧바로 다시 받는다. 늦음을 따로 다루는 갈래는 `late(j)` 가 true 를 돌려준다 */
  function settled(name, res, late){
    var j = res.j || {};
    /* 글이 기록에 섰다(mid) — 깨우기·소켓이 실패해도 그 글은 「전달 안 됨」으로 서고 거기서 다시 보낸다 */
    if (j.mid) { if (j.error) note(esc(j.error)); refresh(); return; }
    if (!res.status || res.status >= 500) { note(unreached(HANDLE[name] || name), j.error); return; }
    if (j.late) {
      if (!(late && late(j))) { var t = lateNote(name, j); if (t) note(t); }
      refresh();
      return;
    }
    if (j.error) { note(esc(j.error)); return; }
    refresh();
  }
  /* 한 번에 조작 하나 — 누른 단추는 답이 올 때까지 닫는다(두 번 누름). 도는 동안 세션을 바꿨으면 돌아온 결과(알림 줄·작성칸에
     남길 글)는 버린다 — 옛 세션의 결과가 새 세션 화면에 앉지 않게 */
  function run(name, data, b, done){
    if (opBusy) return;
    opBusy = true;
    if (b) b.disabled = true;
    var s0 = sid();
    op(name, data).then(function(res){
      opBusy = false;
      if (b) b.disabled = false;
      /* 질문 카드의 답이 저장됐다 — 메뉴의 결정 숫자를 바로 다시 묻는다(web/menucnt.js, 이슈 #20115) */
      if ((name === 'card' || name === 'kill-answer') && window.wdMenuCnt) window.wdMenuCnt.ask(true);
      if (sid() === s0) done(res);
      cards();
    });
  }
  /* 끄고 답 보내기가 돌려준 답 글을 작성칸에 남긴다 — 쓰던 글이 있으면 지우지 않고 그 뒤에 덧붙인다 */
  function keepText(t){
    if (!ta) return;
    var cur = String(ta.value || '');
    ta.value = cur.trim() ? cur.replace(/\s+$/, '') + '\n\n' + t : t;
    quickReset();
    draftText();
    unfolded = true; fold();
  }

  /* 질문 카드(시안 `cardState`·`cardAct`) — 보기 바뀜마다 답 줄 글과 단추 열림을 고친다. 고른 차례는 `pickOrder` 가 쥔다 */
  function tidOf(cq){ return cq.getAttribute('data-tid') || ''; }
  function qInputs(cq, qi){
    var out = [];
    each(cq, 'input[data-q="' + qi + '"]', function(x){ if (!has(x, 'other')) out.push(x); });
    return out;
  }
  function picksOf(cq, qi){
    var ord = (pickOrder[tidOf(cq)] || {})[qi] || [], on = [];
    qInputs(cq, qi).forEach(function(x){ if (x.checked) on.push(x.value); });
    var out = ord.filter(function(v){ return on.indexOf(v) >= 0; });
    on.forEach(function(v){ if (out.indexOf(v) < 0) out.push(v); });
    return out;
  }
  function otherOf(cq, qi){ var o = cq.querySelector('input.other[data-q="' + qi + '"]'); return o ? String(o.value || '') : ''; }
  function nq(cq){ return cq.querySelectorAll('.qpane[data-qi]').length; }
  /* 서버에 보낼 고름 `{"<qi>": {labels, other?, none?}}` — labels 는 고른 차례 */
  function picksJson(cq){
    var o = {};
    for (var qi = 0; qi < nq(cq); qi++) {
      var p = picksOf(cq, qi), e = {labels: p.filter(function(v){ return v !== '__none' && v !== '__other'; })};
      if (p.indexOf('__other') >= 0) e.other = otherOf(cq, qi);
      if (p.indexOf('__none') >= 0) e.none = true;
      o[String(qi)] = e;
    }
    return JSON.stringify(o);
  }
  /* 사람이 읽는 고른 답 — 물음 안은 「, 」, 물음 사이는 「 / 」(시안 `pickText`) */
  function pickText(cq){
    var out = [];
    for (var qi = 0; qi < nq(cq); qi++) {
      out.push(picksOf(cq, qi).map(function(v){
        return v === '__other' ? otherOf(cq, qi).trim() : v === '__none' ? '하나도 안 고름' : recName(v);
      }).join(', '));
    }
    return out.join(' / ');
  }
  function cardSync(cq){
    var btn = cq.querySelector('[data-act=answer]') || cq.querySelector('[data-act=answer-kill]');
    if (!btn) return;                                  /* 팀 모드·이미 답을 보낸 카드 — 고칠 답 줄이 없다 */
    var n = nq(cq), done = 0, left = [];
    for (var qi = 0; qi < n; qi++) {
      var p = picksOf(cq, qi), oth = otherOf(cq, qi), ok = qDone(p, oth), box = cq.querySelector('input.other[data-q="' + qi + '"]');
      if (box) { var show = p.indexOf('__other') >= 0; if (box.hidden === show) box.hidden = !show; }
      if (ok) done++; else left.push(qi);
      var tab = cq.querySelector('.qt[data-qi="' + qi + '"]');
      if (tab && tab.classList) {
        if (ok) tab.classList.add('done'); else tab.classList.remove('done');
        var mark = tab.querySelector ? tab.querySelector('.msr') : null;
        if (ok && !mark && tab.insertAdjacentHTML) tab.insertAdjacentHTML('afterbegin', icon('check_circle'));
        else if (!ok && mark && mark.remove) mark.remove();
      }
    }
    var full = n > 0 && done === n, line;
    if (n > 1) {
      line = full ? '물음 ' + n + '개 모두 답함' : '물음 ' + n + '개 중 <b>' + done + '개</b> 답함 — 남은 물음 ' + left.map(function(i){
        var t = cq.querySelector('.qt[data-qi="' + i + '"]'), h = t ? String(t.textContent || '').trim() : String(i + 1);
        return '<button class="btn quiet go" type="button" data-act="qgo" data-qi="' + i + '">' + esc(h) + '</button>';
      }).join('');
    } else line = full ? '고른 답: <b>' + esc(pickText(cq)) + '</b>' : '보기를 고르면 「답 보내기」가 열린다';
    var pk = cq.querySelector('.pick');
    if (pk && pk.getAttribute('data-line') !== line) { pk.setAttribute('data-line', line); pk.innerHTML = line; }
    /* 답이 받아진 카드는 그려져 있는 동안 닫아 둔다 — 훅이 읽기 전까지 같은 카드가 남고, 다시 보내면 「먼저 답했다」가 거짓으로 선다 */
    btn.disabled = !full || opBusy || (!!awayWhy && btn.getAttribute('data-act') === 'answer-kill') || !!sentCard[tidOf(cq)];
  }
  /* 카드 안이 넘치고 끝까지 안 내렸으면 답 줄에 「카드 안에서 아래로 내리면 보기가 더 있다」(시안 `cueCards`) */
  function cues(){
    each(midslot, '.cq', function(cq){
      var cue = cq.querySelector('.cue');
      if (!cue) return;
      function upd(){
        var v = !(cq.scrollHeight > cq.clientHeight + 2 && cq.scrollTop + cq.clientHeight < cq.scrollHeight - 8);
        if (cue.hidden !== v) cue.hidden = v;
      }
      upd();
      if (!cq.scCue && cq.addEventListener) { cq.scCue = true; cq.addEventListener('scroll', upd, {passive: true}); }
    });
  }
  /* 그린 뒤 — 갈린 카드 노드도 고른 것은 carry 가 옮겼다. 「다른 답」 칸·물음 표시·단추 열림을 다시 맞춘다 */
  function cards(){
    Object.keys(sentCard).forEach(function(t){
      var up = false;
      each(midslot, '.cq', function(cq){ if (tidOf(cq) === t) up = true; });
      if (!up) delete sentCard[t];                    /* 카드가 내려갔다 — 같은 tid 가 다시 서면 다시 연다 */
    });
    each(midslot, '.cq', function(cq){ cardRevive(cq); cardSync(cq); }); cues();
  }
  /* 고르던 답을 이 기기에 남긴다(이슈 #20683, web/keep.js) — 카드(`data-tid`)마다 `card:<tid>` 에 {o: {물음: 「다른 답」 글}, p: {물음: 고른 차례}}.
     되살리기는 카드가 처음 설 때 한 번이고(그 뒤로는 노드가 갈려도 `carry` 가 옮긴다), 답이 받아지면 지운다 */
  var cardBack = {}, cardFrom = {};
  function cardKeep(){ return win.wdKeep || null; }
  /* 로그인 화면으로 돌려보낸 답도 200 이다(이슈 #20683) — 서버는 그 글을 안 받았다 */
  var LOGIN_NOTE = '로그인이 풀렸다. 화면을 다시 연다';
  function loggedOut(url){ var K = cardKeep(); return !!(url && K && K.pure && K.pure.away(url)); }
  function cardStash(cq){
    var K = cardKeep(), v = {o: {}, p: {}}, any = false;
    if (!K || typeof K.set !== 'function') return;
    for (var qi = 0; qi < nq(cq); qi++) {
      var p = picksOf(cq, qi), t = otherOf(cq, qi);
      if (p.length) { v.p[qi] = p; any = true; }
      if (t) { v.o[qi] = t; any = true; }
    }
    if (any) K.own(cq, K.set('card:' + tidOf(cq), v)); else K.del('card:' + tidOf(cq));
  }
  function cardPut(cq, v){
    var tid = tidOf(cq), byQ = pickOrder[tid] = {};
    for (var qi = 0; qi < nq(cq); qi++) {
      var p = (v.p || {})[qi] || [], o = cq.querySelector('input.other[data-q="' + qi + '"]');
      byQ[qi] = p.slice();
      qInputs(cq, qi).forEach(function(x){ x.checked = p.indexOf(x.value) >= 0; });
      if (o) o.value = (v.o || {})[qi] || '';
    }
    cardSync(cq);
  }
  function cardRevive(cq){
    var K = cardKeep(), tid = tidOf(cq), head = cq.querySelector('.cq-head'), e, ln;
    if (!K || typeof K.get !== 'function' || !cq.querySelector('input.other') || sentCard[tid]) return;
    if (!cardBack[tid]) {
      cardBack[tid] = true;
      e = K.get('card:' + tid);
      if (e && e.v) { cardPut(cq, e.v); cardFrom[tid] = e.at; }
    }
    K.own(cq, true);
    if (!cardFrom[tid] || !head || !head.appendChild || head.querySelector('.kp-line')) return;
    ln = K.line(cardFrom[tid], function(){ cardGone(tid); ln.remove(); cardPut(cq, {}); });
    head.appendChild(ln);
  }
  function cardGone(tid){ var K = cardKeep(); delete cardFrom[tid]; if (K && typeof K.del === 'function') K.del('card:' + tid); }
  root.addEventListener('change', function(e){
    var x = e.target;
    if (talk && x && x.name === 'tk-sid') { pickSid(x.value); return; }
    var cq = x && x.closest ? x.closest('.cq') : null;
    if (!cq || has(x, 'other') || !x.getAttribute || x.getAttribute('data-q') === null) return;
    var qi = x.getAttribute('data-q'), tid = tidOf(cq), byQ = pickOrder[tid] = pickOrder[tid] || {};
    var ord = byQ[qi] = byQ[qi] || [];
    /* 「하나도 안 고름」은 다른 보기와 서로 푼다 */
    if (x.type === 'checkbox' && x.checked)
      qInputs(cq, qi).forEach(function(y){ if (y !== x && (x.value === '__none' || y.value === '__none')) y.checked = false; });
    var i = ord.indexOf(x.value);
    if (i >= 0) ord.splice(i, 1);
    if (x.type === 'radio') ord.length = 0;
    if (x.checked) ord.push(x.value);
    cardSync(cq); cardStash(cq);
    if (x.value === '__other' && x.checked) { var o = cq.querySelector('input.other[data-q="' + qi + '"]'); if (o && o.focus) o.focus(); }
    cues();
  });
  root.addEventListener('input', function(e){
    var x = e.target, cq = has(x, 'other') && x.closest ? x.closest('.cq') : null;
    if (cq) { cardSync(cq); cardStash(cq); }
  });

  /* 카드 답의 취소가 늦었다 — 그 글의 뜻 줄 머리에 「취소하지 못했다 …」를 단다. 다시 그려도 그 글 사다리가 「답함」이 될 때까지 단다 */
  function wdMark(){
    Object.keys(wdLate).forEach(function(mid){
      var ln = body.querySelector('.ln.mine[data-k="m:' + mid + '"]');
      if (!ln) return;
      if (ln.querySelector('.st.cur.ok')) { delete wdLate[mid]; return; }
      var g = ln.querySelector('.gloss'), f = g && g.firstChild;
      if (!g || has(f, 'sc-wdlate')) return;
      var s = document.createElement('span');
      s.setAttribute('class', 'sc-wdlate');
      s.textContent = WD_LATE.replace('{at}', wdLate[mid]);
      g.insertBefore(s, g.firstChild);
    });
  }

  /* 끄기 확인 칸(결정 21·42) — 자료는 지금 줄 조각의 숨은 칸 `.sc-killdata`(안 읽은 글·도는 도구·멈춤 문) */
  function killData(){
    var el = midslot ? midslot.querySelector('.sc-killdata') : null, unread = [];
    if (el) { try { unread = JSON.parse(el.getAttribute('data-unread') || '[]'); } catch (x) { unread = []; } }
    return {unread: Array.isArray(unread) ? unread : [], tool: el ? el.getAttribute('data-tool') || '' : '',
            gate: el ? el.getAttribute('data-gate') : null};
  }
  function drawConfirm(){
    if (!confirmslot) return;
    if (!confirmC) { if (confirmShown) { confirmslot.textContent = ''; confirmShown = ''; } return; }
    var kd = killData(), c = {card: confirmC.card, answer: confirmC.answer,
                              nohookStop: !confirmC.card && (confirmC.nohookStop || kd.gate === '0')};
    var h = confirmHtml(c, kd);
    if (h === confirmShown) return;
    var first = !confirmShown;
    confirmslot.innerHTML = h;
    confirmShown = h;
    var cancel = first ? confirmslot.querySelector('[data-act=kill-cancel]') : null;
    if (cancel && cancel.focus) cancel.focus();
  }
  function openConfirm(c){
    if (relayOn && root.tkRelay) root.tkRelay.close(true);       /* 끄기와 넘어가기는 한 자리를 나눠 쓴다 */
    confirmC = c; drawConfirm(); fold();
  }
  function closeConfirm(){ confirmC = null; drawConfirm(); fold(); }
  /* 새 세션으로 넘어가기 확인 칸(이슈 #20300 판단 7, `web/talkrelay.js` 가 그 칸을 그린다) — 선 동안 보내기 단추와 데스크톱 펼침 칸은
     `aria-disabled` + `tk-off`(회색 바탕·흐린 아이콘)이고, 글 칸 안내는 `p`(「n회차의 첫 글 — 안 써도 된다」). 글 칸은 접지 않는다 —
     카드가 접어 두었으면 편다. 끄기 확인 칸은 같은 자리라 걷는다 */
  function relayConfirm(on, p){
    relayOn = !!on; relayPh = on ? String(p || '') : '';
    if (on && confirmC) closeConfirm();
    if (on) unfolded = true;
    fold(); relaySync(); stopSync(); ph();
  }
  function relaySync(){
    [btn, chev].forEach(function(b){
      if (!b || typeof b.setAttribute !== 'function' || !b.classList || !b.classList.add) return;
      if (relayOn || schedBusy === 'move') { b.setAttribute('aria-disabled', 'true'); b.classList.add('tk-off'); }
      else { b.classList.remove('tk-off'); if (b === btn) b.removeAttribute('aria-disabled'); }
    });
    chevSync();
  }
  function relayFocus(){ if (root.tkRelay && root.tkRelay.focusGo) root.tkRelay.focusGo(); }
  /* 글 칸을 코드로 바꾼 뒤(`input` 이 안 온다) 확인 칸의 「쓴 글 n자」 줄을 다시 맞춘다 */
  function relayDraw(){ if (relayOn && root.tkRelay && root.tkRelay.redraw) root.tkRelay.redraw(); }

  /* 작성칸 접기(결정 17) — 카드·권한 요청(`data-block` 또는 붙박이의 `.cq`)이나 확인 칸이 서면 폼을 숨기고 한 줄 단추를
     보인다. 펴면 접을 까닭이 걷힐 때까지 편 채다. 쓰던 글·고른 파일이 있거나 글 칸에 초점이 있으면 접지 않는다 */
  function fold(){
    if (!unfoldBtn) return;
    var cardUp = block === 'card' || block === 'perm' || !!(midslot && midslot.querySelector('.cq'));
    var why = block === 'perm' ? 'perm' : cardUp ? 'card' : confirmC ? 'plain' : '';
    if (!why) unfolded = false;
    else if (why !== foldWhy && !unfolded && (String(ta.value || '').trim() || files.length || document.activeElement === ta))
      unfolded = true;                                /* 쓰던 글을 숨기지 않는다 — 카드가 서는 순간 쓰고 있었다 */
    foldWhy = why;
    if (awayWhy) why = '';                             /* 닿지 않는 PC 의 세션(이슈 #20676) — 펴도 쓸 수 없다. 잠근 칸과 까닭이 그대로 선다 */
    var shut = !!why && !unfolded && !relayOn;         /* 넘어가기 확인 칸 동안 글 칸은 첫 글을 쓰는 자리다(이슈 #20300 판단 7) */
    if (form.hidden !== shut) form.hidden = shut;
    if (unfoldBtn.hidden !== !shut) unfoldBtn.hidden = !shut;
    if (shut && foldLabel !== why) {
      foldLabel = why;
      unfoldBtn.innerHTML = icon('edit_note') + (why === 'card' ? '카드와 따로 글 쓰기' : '글 쓰기');
      unfoldBtn.title = why === 'card' ? '카드 답과 따로 세션에 글을 보낸다' : '세션에 보낼 글을 쓴다';
    }
  }
  function unfold(){ unfolded = true; fold(); if (ta.focus) ta.focus(); }

  /* 손잡이 — 지금 줄([멈춤]·[멈춤 취소]·[세션 끄기]), 카드([답 보내기]·[끄고 답 보내기]), 확인 칸, 사다리([다시 보내기]·[거두기]) */
  function handle(a, b){
    if (awayWhy && /^(stop|unstop|kill)$/.test(a)) return;       /* 메뉴의 잠근 줄 — 까닭은 그 줄 위에 서 있다 */
    if (a === 'stop') {
      run('stop', null, b, function(res){
        if (res.status === 200 && res.j.nogate) { openConfirm({nohookStop: true}); return; }     /* 결정 42 */
        settled('stop', res);
      });
    } else if (a === 'unstop') run('stop/cancel', null, b, function(res){ settled('stop/cancel', res); });
    else if (a === 'kill') openConfirm({});
    else if (a === 'kill-cancel') closeConfirm();
    else if (a === 'kill-go') {
      var c = confirmC;
      if (!c || opBusy) return;
      closeConfirm();
      if (!c.card) { run('kill', null, null, function(res){ settled('kill', res); }); return; }
      run('kill-answer', {picks: c.picks}, null, function(res){
        var j = res.j || {};
        /* 안 꺼졌거나(409) 끈 뒤 보내기가 거절됐다(가드·깨우기 자리·세션 목록 못 물어봄) — 답 글은 작성칸에 남긴다(설계 5.7, 최종 리뷰 I1) */
        if ((res.status < 200 || res.status >= 300) && j.keep) { keepText(String(j.keep)); say(j.error || ''); return; }
        if (res.status === 200 && !j.error) cardGone(c.tid);
        settled('kill-answer', res);
      });
    } else if (a === 'answer' || a === 'answer-kill') {
      var cq = b.closest ? b.closest('.cq') : null;
      if (!cq || b.disabled) return;
      if (a === 'answer-kill') { openConfirm({card: true, answer: pickText(cq), picks: picksJson(cq), tid: tidOf(cq)}); return; }
      var tid = tidOf(cq), said = pickText(cq);
      run('card', {picks: picksJson(cq)}, b, function(res){
        settled('card', res, function(j){
          if (j.late !== 'answered') return false;
          /* 먼저 답했다 — 고른 것은 그대로 두고 누가 언제 답했는지 말한다(결정 59) */
          note('이 카드는 ' + (j.by === 'terminal' ? '터미널' : '다른 화면') + '에서 ' + esc(j.at || '') + ' 에 먼저 답했다 — 여기서 고른 「'
               + esc(said) + '」는 보내지 않았다');
          return true;
        });
        if ((res.status === 200 && !res.j.late && !res.j.error) || res.j.mid) { delete pickOrder[tid]; sentCard[tid] = true; cardGone(tid); }
      });
    } else if (a === 'resend' || a === 'withdraw') {
      var mid = b.getAttribute('data-mid') || '';
      if (!/^[\w-]+$/.test(mid)) return;
      run(a, {mid: mid}, b, function(res){
        settled(a, res, function(j){
          if (a !== 'withdraw' || j.late !== 'delivered') return false;
          wdLate[mid] = String(j.at || ''); wdMark();
          return true;
        });
      });
    } else if (a === 'unfold') unfold();
    else if (a === 'pass') secAct('pass', b);                  /* 떴는지 모르는 글을 조수에게(이슈 #20111 결정 34) */
    else if (a === 'fold') secAct('fold', b);                  /* 임시 조수 대화 끝줄의 「부탁 접기」(결정 36) */
    else if (a === 'sec-start') secStart(b);                   /* 꺼진 조수 대화의 「조수 시작」(이슈 #20914) */
    else if (a === 'sec') secPress(b);                         /* 다른 이슈 대화 서랍의 「조수」 줄(결정 4) */
    else if (a === 'sec-leave') secLeave();                    /* 조수 대화의 돌아가기(결정 59) */
    else if (a === 'sec-pick') secPick(b);                     /* 「대화 고르기」(결정 5) */
  }
  /* 새 창으로 열기(이슈 #2399) — 머리 줄 단추와 좁은 창 메뉴 항목은 링크다(`talkview.win_href`, 셸 없는 `chrome=0` 대화 면,
     이름 붙은 창 `wd-talk-<id>`). 크기를 준 따로 창으로 띄우고, 막히면(팝업 차단·폰) 링크 기본 동작(같은 이름 창·새 탭)에 맡긴다.
     같은 이슈를 다시 누르면 이름이 같아 그 창이 앞으로 온다. 수정키·가운데 버튼은 브라우저 몫이다. 뜬 칸(좁은 창)은 닫는다.
     공용 부품(`web/popout.js`)으로 연다 — 같은 화면을 든 같은 이름 창이면 다시 싣지 않는다(이슈 #20297) */
  function newWin(e, a){
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    var r = null;          /* {win, how} — 같은 이름 창이 다른 세션 보기를 들었으면 쓰던 글이 없을 때만 옮긴다(how 는 web/popout.js 머리말). 앞으로 가져오기도 부품이 한다 */
    try { r = win.wdPopout ? win.wdPopout.open(a.href, a.target || '_blank', 'narrow') : null; } catch (x) { r = null; }
    if (!r) return;
    e.preventDefault();
    var p = root.querySelector('[data-fz=pop]');
    root.classList.remove('fzpop');
    if (p) p.setAttribute('aria-expanded', 'false');
  }
  root.addEventListener('click', function(e){
    var t = e.target, b = t && t.closest ? t.closest('[data-act], .ln.tool, .tb > .tg, .seam.sfold') : null;
    if (!b || (root.contains && !root.contains(b))) return;
    var act = b.getAttribute('data-act');
    if (act === 'goto-session') {                         /* 머리의 다른 세션 줄 [그 세션 보기](R19) */
      var s = b.getAttribute('data-sid');
      if (s && sel) { pinned = true; sel.value = s; picked(); }
    } else if (act === 'reload') load();                  /* 못 불러옴 상자의 [지금 다시 보기]·대화 면 지금 줄의 [다시 받기] */
    else if (talk && act === 'sheet') openSheet();        /* 작성 줄 받는 세션 칩(판단 23, #2291) */
    else if (talk && act === 'older') older(b);           /* 앞 회차 줄(판단 29) */
    else if (talk && act === 'before') earlier(b);        /* 잘린 앞부분(설계 6.4) */
    else if (talk && act === 'view-set') viewSet(b.getAttribute('data-v'), true);   /* 도구 보기 세 칸(판단 4) */
    else if (talk && act === 'view') win.talkView.cycle();                         /* 폰·좁은 창 단추 — 다음 보기 */
    else if (talk && act === 'tl-open') tlOpen();         /* 폰 ⋮ 메뉴의 「대화 목록」(#2395) — 숨은 머리 단추와 같은 길 */
    else if (talk && act === 'newwin') newWin(e, b);      /* 새 창으로 열기(이슈 #2399) */
    else if (act === 'qgo') qgo(b);
    else if (talk && act === 'tool-all') toolAll(b);      /* [다 보기] — 단추가 도구 줄 안이라도 줄은 접고 펴지 않는다 */
    else if (act) handle(act, b);                         /* 조작 손잡이 */
    else if (talk && has(b, 'tg')) bundleToggle(b);      /* 묶음 머리(판단 8) */
    else if (talk && has(b, 'sfold')) unfoldToggle(b);   /* 배치 세션 접힌 줄(판단 58) */
    else if (has(b, 'tool')) {
      if (win.getSelection && String(win.getSelection())) return;      /* 글을 고르는 중이면 접지 않는다 */
      toggle(b);
    }
  });
  root.addEventListener('keydown', function(e){
    var b = e.target;
    if (e.key !== 'Enter' && e.key !== ' ') return;
    if (talk && has(b, 'tg')) { e.preventDefault(); bundleToggle(b); return; }
    if (talk && has(b, 'sfold')) { e.preventDefault(); unfoldToggle(b); return; }
    if (!has(b, 'ln') || !has(b, 'tool')) return;
    e.preventDefault();
    toggle(b);
  });
  /* ── 폰 메신저 꼴(이슈 #2395) ─────────────────────────────────────────────────────────────────────────────────────
     머리줄 [‹] 제목·부제 [⋮] 와 작성 줄 [＋] 글 칸 [보내기⇄멈춤]. 조각은 서버(`talkview._bar_html`·`_menu_html`·`_form_html`)가
     모든 폭에 그리고 CSS 가 폰에서만 보인다. 폰에서 숨는 지금 줄·모델 줄·회차 칩은 노드째 그 자리에 남는다 — 여기서는 거기서
     글을 읽어 ⋮ 메뉴 글·서랍의 「n회차」를 고치고, 부제(「상태 · #번호 · 컨텍스트 N%」)는 판정(`verdict`)으로 쓴다(`barSync`). 숨은 지금 줄에
     [멈춤]이 있고 쓴 글·파일이 없으면 보내기 단추를 [멈춤]으로 바꾼다(`stopSync`, 폰만). 보내기 길게 누르기(모든 폭)는 세션이
     일하는 중이고 보낼 것이 있을 때 「지금 끼워 넣기 / 끝난 뒤 보내기 / 멈추고 보내기」를 연다. 「/」 목록은 기술지원 빠른 명령(뿌리
     `data-quick`)과 받는 세션 스킬(`data-slash`, 이슈 #20099)이다. 없는 자리(시험 대역 DOM·팀 모드)는 조용히 건너뛴다 */
  /* 고르개는 하나짜리 꼴만 쓴다(자손·쉼표 없이) — 시험 대역 DOM 이 그 꼴만 맞춘다. 자손은 `q1(q1(…))` 로 내려간다 */
  function q1(el, s){ return el && typeof el.querySelector === 'function' ? el.querySelector(s) : null; }
  function qa(el, s){ return el && typeof el.querySelectorAll === 'function' ? el.querySelectorAll(s) : []; }
  var bar = {subw: talk ? q1(root, '.tk-subw') : null, dot: talk ? q1(root, '.tk-dot') : null, hd: talk ? q1(root, '.hd') : null,
             more: talk ? q1(q1(form, '.tk-drawer'), '[data-d=menu]') : null, menu: talk ? q1(root, '.tk-menu') : null,
             back: talk ? q1(root, '.tk-back') : null, foot: talk ? q1(root, '.tk-mfoot') : null,
             plus: talk ? q1(form, '.tk-plus') : null, drawer: talk ? q1(form, '.tk-drawer') : null,
             lp: talk ? q1(form, '.tk-lp') : null, quick: talk ? q1(form, '.tk-quick') : null};
  /* 보내기 단추가 [멈춤]이 될 때 — 받는 세션이 일하는 중(지금 줄 `busy`)이고 [멈춤]이 서 있고(멈추는·끄는 중이 아님), 쓴 글도 고른
     파일도 없고, 잠기지 않았다. 순수 함수(`scBar.stopMode`) */
  function stopWanted(busy, stopBtn, text, nfiles, lockd){ return !!(busy && stopBtn && !text && !nfiles && !lockd); }
  if (win) win.scBar = {stopMode: stopWanted};
  /* ── 지금 상태(이슈 #20026) — 판정은 `verdict` 하나이고 여기(`look`)서만 바뀐다. 1초마다(`tick`), 응답마다(304 도), 끊김·세션 바꿈·
     탭 오감마다, 움직임 줄이기·폭·흐름 끝이 보이는지가 바뀔 때 부른다 ── */
  function sigRead(){
    var d = frag ? frag.dataset : {}, now = parseInt(d.now, 10);
    try { sig = JSON.parse(d.sig || 'null'); } catch (x) { sig = null; }
    if (!isNaN(now)) gap = BUSY.skew(gap, Date.now(), now);
  }
  function look(){
    var s = conn(), g = sig || {kind: block || 'loading'}, n = off ? null : nowOf();
    Object.keys(g).forEach(function(k){ s[k] = g[k]; });
    s.card = !!q1(midslot, '.cq');
    s.text = n ? n.wd.text : '';
    s.word = frag && frag.dataset ? frag.dataset.word || '' : '';
    s.bgs = BG.sum(s.bg);
    verdict = BUSY.judge(s);
    if (n) nowSync(n, verdict);
    barSync();
    ph();
    tempSync();
    bgSync(verdict, s);
    marks(verdict);
    tell(verdict);
    stateTell();
    if (talk) BG.look({root: root, sid: sid(), n: whoN(), items: s.bg || null, ends: s.ends || null, t: BUSY.still(s), lost: verdict.lost,
                       gone: g.kind === 'gone'});
    if (foc) foc.look(verdict, s, BUSY.still(s));
  }
  /* 백그라운드 작업 줄(이슈 #20124) — 도는 작업을 이름으로 말하고 누르면 판이 열리는 단추. 폰은 흐름 맨 끝(끝줄이 서면 그 아래), 넓은 창은
     지금 줄 아래 `.tk-bgslot` 이고 폭마다 하나만 선다. 끊겼거나 목록이 비었거나 모르면 없다(판단 18). 노드는 하나를 계속 쓴다 — 갈면
     초점과 `aria-expanded` 를 잃는다. 탭에 돌아와 답을 기다리는 동안(불러오는 중)은 아직 모르니 앞말(`bgWait`)을 지키고 점만 빈 고리가 된다 */
  function bgSync(o, s){
    if (o.kind !== 'loading') bgWait = o.bgw;
    var small = !!(phone && phone.matches), g = o.lost ? null : s.bgs, log = g && small ? logEl() : null;
    var t = !!(log && frag && typeof frag.insertBefore === 'function'), l = !!(g && !small && bgslot);
    if (t) {
      if (!bgt) bgt = bgBtn('tk-tail tk-bgt');
      var at = tailEl && log.nextSibling === tailEl ? tailEl : log;
      if (at.nextSibling !== bgt) frag.insertBefore(bgt, at.nextSibling);
      if (bgt.getAttribute('title') !== g.first.name) bgt.setAttribute('title', g.first.name);
      bgPut(bgt, BG.tailHtml(g, bgWait));
    }
    if (l) {
      if (!bgl) bgslot.appendChild(bgl = bgBtn('tk-bgl'));
      bgPut(bgl, BG.lineHtml(g, BG.tops(s.bg), BUSY.still(s)));
    }
    if (bgt) bgt.hidden = !t;
    if (bgl) bgl.hidden = !l;
  }
  function bgBtn(cls){
    var b = document.createElement('button'), at = {'class': cls, type: 'button', 'data-bgo': '', 'aria-haspopup': 'dialog', 'aria-expanded': 'false'};
    Object.keys(at).forEach(function(k){ b.setAttribute(k, at[k]); });
    return b;
  }
  /* 초(`.tm`)만 바뀌었으면 그 글만 고친다 — 속을 통째로 갈면 누르고 있던 노드가 사라져 누름이 먹지 않는다 */
  function bgPut(b, h){
    var tm = '', k = h.replace(/(<span class="tm"[^>]*>)([^<]*)/, function(_, a, x){ tm = x; return a; });
    if (b.wdH !== k) { b.wdH = k; b.innerHTML = h; }
    else setText(q1(b, '.tm'), tm);
  }
  /* 대화 ⋮ 메뉴에 알린다(이슈 #20061, `web/talkmenu.js`) — 메뉴가 보는 것(판정 종류·첫 낱말·끄는 중 같은 덧말·받는 세션·띄우기
     갈래·저장 옵션·이슈에 산 세션·백그라운드 작업 수)이 바뀔 때만 `tk:state`. 사건을 못 내는 자리(시험 대역 DOM)는 건너뛴다 */
  var stateKey = null;
  function bgCount(){
    var g = BG.sum(sig && sig.bg);
    return sig && sig.bg ? (g ? g.n : 0) : sig && sig.subs ? sig.subs.n : 0;
  }
  function stateTell(){
    if (!talk || !verdict) return;
    var d = frag ? frag.dataset : {};
    var k = [verdict.kind, verdict.w, sig && sig.sub, sid(), d.relaunch, d.relaunchPc, d.opts, d.term, d.ilive, bgCount(), !!awayWhy].join('|');
    if (k === stateKey) return;
    stateKey = k;
    if (typeof root.dispatchEvent === 'function' && typeof win.CustomEvent === 'function') root.dispatchEvent(new win.CustomEvent('tk:state'));
  }
  /* 통화 줄의 기다리는 칸에 선 점(이슈 #20871, `web/talkcall.js`) — 꼴은 통화가 들은 것을 따른다: 번진다, 도구 하나가 오래 돈다(돈다고 확인한 때만 한 번), 모른다 */
  var WAITS = {go: {tone: 'ok', shape: 'prog', work: true, move: true, left: 60000}, still: {tone: 'ok', shape: 'alive', work: true, beat: true}, open: {tone: '', shape: 'open'}};
  /* 점 — 모양은 어디서나 같고 움직이는 자리는 하나다. 넓은 창은 지금 줄, 폰은 흐름 끝이 보이면 흐름 끝, 올려 읽는 중이거나 흐름 끝에
     점이 없으면 머리다. 통화 줄이 맡긴 일의 기다림을 보이는 동안은 그 칸이다. 안 움직이는 자리는 점과 테를 선 채로 둔다 — 어느 순간에 봐도 모양이 보인다 */
  function marks(o){
    var small = !!(phone && phone.matches), inFlow = flowMark(o, small), inNow = q1(q1(q1(midslot, '.now'), '.k'), '.mk');
    var fdot = foc && foc.dot;                         /* 집중 보기에서는 위 세 자리가 모두 걷혀 있거나 흐름 끝줄이 없다 */
    var cdot = fdot ? null : callDot && callDot.el, v = cdot ? WAITS[callDot.k] : o;
    var at = fdot || cdot || (!small ? inNow : inFlow && endSeen ? inFlow : bar.dot), can = !!at && moves(at);
    [[inNow, ''], [inFlow, ''], [bar.dot, 'tk-dot '], [fdot, '']].forEach(function(x){
      var c = x[0] ? x[1] + BUSY.mkCls(o, !can || x[0] !== at) : '';
      if (x[0] && x[0].getAttribute('class') !== c) x[0].setAttribute('class', c);
    });
    if (cdot) cdot.setAttribute('class', BUSY.mkCls(v, !can));
    motion(can ? at : null, v);
    fresh = false;
  }
  function moves(el){ return !(rm && rm.matches) && typeof el.animate === 'function' && !!document.timeline; }
  /* 흐름 끝의 점 — 폰에만 선다(넓은 창은 지금 줄이 흐름 바로 아래다). 맨 아래 도는 도구 줄의 「도는 중」 앞, 도구가 없으면 끝줄(백그라운드
     작업을 기다리면 그 단추)이고 둘이 함께 서지 않는다. 한 흐름에 여러 세션의 도구가 돌 수 있어 받는 세션의 도구(`sig.tools`)만
     본다. 도는 줄의 글도 판정을 따른다 — 끊기면 모든 도는 줄이 「상태 모름」, 조용하면 초록이 아니다. 선 점을 돌려준다(없으면 null) */
  function flowMark(o, small){
    var log = logEl(), mine = {}, at = null, rows = [];
    /* 세션을 막 바꾼 때의 「불러오는 중」(신호 없음)은 그려 둔 흐름을 못 믿을 까닭이 아니다 */
    var blind = o.lost || (sig && (o.kind === 'loading' || o.kind === 'unknown')) ? o.w : '';
    ((sig && sig.tools) || []).forEach(function(t){ mine['t:' + t.id] = true; });
    each(log, '.run', function(r){
      if (!has(r, 'tool')) return;
      rows.push(r);
      if (small && o.tool && mine[r.getAttribute('data-k')] && !folded(r)) at = r;
    });
    rows.forEach(function(r){
      var d = q1(r, '.dur'), my = !!mine[r.getAttribute('data-k')], q = my && o.quiet;
      if (!d) return;
      if (!d.wd) d.wd = d.was = esc(d.textContent);                  /* 서버가 그린 글(「도는 중」) — 다시 닿으면 되돌린다 */
      var h = blind && (o.lost || my) ? '<span class="off">' + esc(blind) + '</span>'
        : r === at ? '<span class="rn' + (q ? ' tk-q' : '') + '">' + MARK + d.was + '</span>' : q ? '<span class="tk-q">' + d.was + '</span>' : d.was;
      if (d.wd !== h) { d.wd = h; d.innerHTML = h; }
    });
    if (tailSync(log, small && o.work ? o.tail : '', o.quiet)) return q1(tailEl, '.mk');
    if (bgt && !bgt.hidden && bgWait) return q1(bgt, '.mk');
    return at ? q1(q1(at, '.dur'), '.mk') : null;
  }
  /* 묶음 보기가 숨긴 배치 세션 줄(판단 58) — 거기 단 점은 안 보인다 */
  function folded(r){ var f = r.getAttribute('data-fold'); return !!f && tv === 'b' && !unfoldSids[f]; }
  /* 흐름 끝줄 — `.sc-log` 밖 바로 뒤다(열쇠 맞추기가 모르는 줄을 지운다). 노드 하나를 계속 쓰고 글만 바꾼다. 서 있으면 true */
  function tailSync(log, text, q){
    if (!text || !log || !frag || typeof frag.insertBefore !== 'function') { if (tailEl) tailEl.hidden = true; return false; }
    if (!tailEl) {
      tailEl = document.createElement('div');
      tailEl.innerHTML = '<span class="ic">' + MARK + '</span><span class="tx"></span>';
    }
    if (log.nextSibling !== tailEl) frag.insertBefore(tailEl, log.nextSibling);
    var c = 'tk-tail' + (q ? ' tk-q' : '');
    if (tailEl.getAttribute('class') !== c) tailEl.setAttribute('class', c);
    setText(q1(tailEl, '.tx'), text);
    tailEl.hidden = false;
    return true;
  }
  /* 움직임은 늘 하나(`mo`)다. 시작 시각(`t0`)을 노드가 아니라 여기 두어, 줄이 갈려 점의 노드가 바뀌거나 자리가 머리로 옮겨도 같은 박자로
     이어진다. 끝나는 때는 되풀이 수로 미리 정해 둔다 — 신호가 오면 수만 늘고, 안 오면 이 스크립트가 멈춰 있어도 저절로 선다(마지막 맥박은
     마친다). 나아감이 안 보이게 되면 도는 맥박까지만 마치고, 조용해지거나 끊기거나 탭이 숨으면 바로 걷는다 */
  function moCut(){ ((mo && mo.a) || []).forEach(function(a){ a.cancel(); }); }
  function moStop(){ moCut(); mo = null; }
  function motion(el, o){
    if (!el || !o.work || o.quiet || document.hidden || root.isConnected === false) { moStop(); return; }
    var now = document.timeline.currentTime || 0, n = 0;
    if (mo && now >= mo.t0 + mo.n * PULSE_MS) moStop();
    if (o.move) {
      if (!mo) mo = {t0: now, n: 0};
      /* 서버 시계를 다시 잰 몇십 밀리초 차이로는 늘리지 않는다 */
      n = mo.n && mo.n * PULSE_MS >= now - mo.t0 + o.left - 500 ? mo.n : Math.max(1, mo.n, Math.ceil((now - mo.t0 + o.left) / PULSE_MS));
    } else if (mo) n = Math.min(mo.n, Math.max(1, Math.ceil((now - mo.t0) / PULSE_MS)));
    else if (o.beat && fresh && Date.now() - beatAt >= BEAT_GAP_MS) {      /* 확인 맥박 — 서버가 「아직 돈다」고 답한 때 한 번 */
      beatAt = Date.now();
      mo = {t0: now, n: 0}; n = 1;
    }
    if (!mo) return;
    var more = mo.n !== n;
    mo.n = n;
    if (mo.el !== el) {
      moCut();                                                       /* 앞 자리를 먼저 걷는다 — 둘이 함께 움직이지 않게 */
      mo.el = el;
      mo.a = Object.keys(PULSE).map(function(ps){
        var a = el.animate(PULSE[ps], {duration: PULSE_MS, iterations: n, pseudoElement: ps});
        a.startTime = mo.t0;
        return a;
      });
    } else if (more) mo.a.forEach(function(a){ a.effect.updateTiming({iterations: n}); });
  }
  /* 화면 읽기 — 첫 낱말이 바뀔 때만 한 번. 초, 점의 모양, 확인 맥박은 안 읽는다. 읽는 칸은 이것 하나다 — 지금 줄은 폰에서 숨어 있고, 넓은
     창에서는 도구가 바뀔 때마다 같은 낱말을 다시 읽어 알림 영역에서 뺐다 */
  function tell(o){
    if (!live || o.w === said) return;
    said = o.w;
    live.textContent = o.w + (o.quiet ? ' — 새 줄이 없다' : '');
  }
  /* 서버가 그린 지금 줄과 거기 적혀 온 것(`wd` — 아이콘·이름·색, 도구 이름과 명령 또는 글, 그 도구의 시작). 판정이 글을 바꾼 뒤에도
     되돌릴 것이 있어야 해 노드에 한 번 적어 둔다(지문이 같은 동안 노드가 그대로다) */
  function nowOf(){
    var n = q1(midslot, '.now'), k = q1(n, '.k'), d = q1(n, '.d');
    if (!n || !k || !d) return null;
    if (!n.wd) {
      var ic = q1(k, '.msr'), icn = ic ? ic.textContent : '', tn = q1(d, '.tn'), cmd = q1(d, '.cmd'), up = q1(q1(n, '.sec'), '[data-tk=up]');
      n.wd = {icon: icn, mark: !!q1(k, '.mk'), word: String(k.textContent || '').slice(icn.length),
              tone: ['ok', 'warn', 'bad'].filter(function(t){ return has(k, t); })[0] || 'idle',
              tool: tn ? tn.textContent : '', cmd: cmd ? cmd.textContent : '', text: tn ? '' : String(d.textContent || ''),
              t0: tn && up ? parseInt(up.getAttribute('data-t0'), 10) : null};
      n.wdK = [n.wd.tone, n.wd.word, nowIcon(n.wd, {})].join('\n');
      n.wdD = srvD(n.wd);
    }
    return n;
  }
  /* 일하는 세션은 아이콘 자리에 상태 점이 선다 — 도는 고리 그림이 서 있으면 고장으로 읽힌다(이슈 #20026 판단 15) */
  function nowIcon(wd, o){ return o.kind === 'loading' ? icon('sync') : o.work || o.held || wd.mark ? MARK : wd.icon ? icon(esc(wd.icon)) : ''; }
  function textHtml(t){ return '<span class="txt">' + esc(t) + '</span>'; }
  function toolHtml(name, cmd){ return '<span class="tn">' + esc(name) + '</span><code class="cmd">' + esc(cmd) + '</code>'; }
  function srvD(wd){ return wd.tool ? toolHtml(wd.tool, wd.cmd) : textHtml(wd.text); }
  /* 도구 이름과 명령 — 서버의 지금 줄은 나중에 부른 도구를 싣고 세는 것은 가장 오래 도는 도구다. 둘이 다르면 흐름의 그 도구 줄에서
     명령을 읽는다 */
  function toolD(wd, t){
    if (wd.tool && wd.t0 === t.t0) return srvD(wd);
    var cmd = q1(byKey('t:' + t.id), '.cmd');
    return toolHtml(t.name, cmd ? cmd.textContent : '');
  }
  /* 지금 줄을 판정에 맞춘다 — 일하는 세션과 불러오는 중만 바꾸고 나머지는 서버가 그린 글이다. 바뀐 칸만 쓴다 */
  function nowSync(n, o){
    var wd = n.wd, ours = o.work || o.held || o.kind === 'loading', word = ours ? o.w : wd.word, tone = ours ? (o.tone || 'idle') : wd.tone;
    var d = !ours ? srvD(wd) : o.d || !o.tool ? textHtml(o.d) : toolD(wd, o.tool);
    var ic = nowIcon(wd, o), key = [tone, word, ic].join('\n');
    if (n.wdK !== key) {
      var k = q1(n, '.k');
      n.wdK = key;
      k.setAttribute('class', 'k ' + tone);
      k.innerHTML = ic + esc(word);
    }
    if (n.wdD !== d) { n.wdD = d; q1(n, '.d').innerHTML = d; }
    var el = q1(n, '.sec'), h = ours ? esc(o.ds).replace(/\d+분( \d+초)?|\d+초/g, '<b>$&</b>') : '';
    if (!el && h) { el = document.createElement('span'); el.setAttribute('class', 'sec'); n.appendChild(el); }
    if (!el || n.wdS === h) return;
    n.wdS = h;
    el.innerHTML = h;
  }
  function ctxOf(){
    var out = '';
    Array.prototype.some.call(qa(q1(subslot, '.sc-sl'), '.sl-u'), function(u){
      var t = String(u.textContent || '').trim();
      if (t.indexOf('컨텍스트') === 0) { out = t; return true; }
      return false;
    });
    return out;
  }
  /* ⋮ 메뉴 아래 줄 — 모델 줄(`.sc-sl`)의 사용량(모델 이름은 「모델 바꾸기」 줄이 진다 — 이슈 #20061, 추가·삭제 줄 수도 뺀다) */
  function footText(){
    var sl = q1(subslot, '.sc-sl'), parts = [];
    Array.prototype.forEach.call(sl ? sl.children || [] : [], function(c){
      var t = String(c.textContent || '').trim();
      if (t && !has(c, 'sl-ln') && !has(c, 'sl-m')) parts.push(t);
    });
    return parts.join(' · ');
  }
  function setText(el, t){ if (el && el.textContent !== t) el.textContent = t; }
  /* 받는 세션의 회차 글(「2회차」) — 작성 줄 맨 앞 칩에서 읽는다 */
  function whoN(){ var w = q1(q1(whoslot, '.tk-who'), '.n'); return w ? String(w.textContent || '').trim() : ''; }
  function barSync(){
    if (!talk) return;
    if (bar.subw && verdict) {
      /* 「컨텍스트 N%」는 따로 싼다 — 자리가 모자라면 CSS(`.tk-subw`)가 그 덩이를 통째로 뺀다(판단 20). 여기서 폭을 재면 초마다 배치를 시킨다 */
      var s = BUSY.subtitle(verdict, iid, ctxOf(), root.dataset.place);
      if (!s[0] && verdict.kind === 'none' && frag) s[0] = frag.dataset.word || '';      /* 세션이 없는 일반 대화(이슈 #20544) — 「못 띄움」·「계정 여유 기다림」 */
      /* 조수 대화는 안 끝난 임시 조수 수를 글로 말한다(「임시 조수 2」, 이슈 #20111 결정 5) — 폰 머리에 누르는 것을 더하지 않는다 */
      if (frag && (frag.dataset.atPc || frag.dataset.hubPc)) s[1] = [s[1], frag.dataset.atPc || frag.dataset.hubPc].filter(Boolean).join(' · ');
      if (role && nTemps && root.dataset.tname) s[1] = [s[1], root.dataset.tname + ' ' + nTemps].filter(Boolean).join(' · ');
      var h = '<span class="s1">' + [s[0] ? '<b class="' + verdict.tone + '">' + esc(s[0]) + '</b>' : '', esc(s[1])].filter(Boolean).join(' · ')
        + '</span>' + (s[2] ? '<span class="cx"> · ' + esc(s[2]) + '</span>' : '');
      if (bar.subh !== h) { bar.subh = h; bar.subw.innerHTML = h; }
    }
    var n = whoN();
    each(root, '.tk-mn', function(x){ setText(x, n); });
    each(root, '[data-d=sid] .tk-dn', function(x){ setText(x, n); });
    if (bar.foot && bar.menu && !bar.menu.hidden) { var ft = footText(); setText(bar.foot, ft); bar.foot.hidden = !ft; }
    stopSync();
  }
  /* 보내기 ⇄ 멈춤(폰만) — 단추 노드는 그대로 두고 아이콘·이름·툴팁만 바꾼다(잠금·접기·두 번 누름 막기가 같은 단추를 본다).
     보낸 직후 유예(리뷰 I3) — 보내기가 칸을 비우는 순간 단추가 [멈춤]이 되면 폰의 두 번 누름이 보내고 곧바로 세션을 멈춘다.
     보낸 뒤 `SEND_GRACE_MS` 가 지나고 그 뒤 흐름 조각이 한 번 설 때까지(둘 다 — 늦은 쪽) [멈춤]으로 바꾸지 않는다. 그 사이 빈 칸
     누름은 이 갈래 전과 같다(「보낼 글이나 파일이 없다」). 다시 재기는 초 세기(1초)·조각 그리기의 `barSync` 가 한다 */
  var stopOn = false, sendLook = null;
  function stopSync(){
    if (!talk || !btn || typeof btn.setAttribute !== 'function' || !btn.classList || !btn.classList.add) return;
    chevSync();
    if (role) { secBtn(); return; }                  /* 조수 대화의 보내기는 멈춤으로 바뀌지 않는다(이슈 #20111 결정 30) */
    var n = q1(midslot, '.now[data-kind=busy]');
    var want = !!(phone && phone.matches) && stopWanted(!!n, !!q1(n, '[data-act=stop]'), !!(ta && ta.value), files.length + kfids.length, locked())
      && !graceFrag && Date.now() >= graceAt && !relayOn;
    if (want === stopOn) return;
    stopOn = want;
    /* 아이콘은 `icon('…')` 리터럴로 쓴다 — 아이콘 폰트 재생성 걷기(`icon_scan`)가 이 이름을 보고 subset 에 넣는다 */
    if (want) {
      sendLook = {tip: btn.getAttribute('data-tip'), title: btn.getAttribute('title'), aria: btn.getAttribute('aria-label')};
      var t = '모두 멈춤 — 도는 도구가 끝나면 세운다';
      btn.setAttribute('data-tip', t); btn.setAttribute('title', t); btn.setAttribute('aria-label', t);
      btn.classList.add('tk-stopbtn');
      btn.innerHTML = icon('stop') + ' <span class="sc-lab">모두 멈춤</span>';
    } else {
      var s = sendLook || {};
      ['data-tip', 'title', 'aria-label'].forEach(function(a, i){
        var v = [s.tip, s.title, s.aria][i];
        if (v === null || v === undefined) btn.removeAttribute(a); else btn.setAttribute(a, v);
      });
      btn.classList.remove('tk-stopbtn');
      btn.innerHTML = icon('send') + ' <span class="sc-lab">보내기</span>';
    }
  }
  /* 머리 줄 높이 → 뿌리 `--hdh`(⋮ 메뉴·글자 크기 뜬 칸이 그 아래에 선다 — 제목이 두 줄이면 머리 줄이 자란다) */
  if (bar.hd && win.ResizeObserver && root.style && root.style.setProperty) {
    new win.ResizeObserver(function(){ var h = bar.hd.offsetHeight; if (h) root.style.setProperty('--hdh', h + 'px'); }).observe(bar.hd);
  }
  /* [‹] — 같은 출처에서 왔으면 뒤로 가기(보던 목록 자리 그대로), 아니면 링크(이슈 목록). 셸 번들의 단계 뒤로 단추(`web/stageback.js`,
     이슈 #20200)가 있으면 그것에 넘긴다 — 알림 판 닫기도, 바로 들어왔을 때 부모로 바꿔 가기도 그쪽이 한다. 없을 때는 아래 옛 길이다 */
  if (bar.back) bar.back.addEventListener('click', function(e){
    if (win.wdStage) { win.wdStage.go(e, bar.back); return; }
    /* 알림 판 안이면 판을 닫는다(이슈 #20043) — iframe 의 뒤로 가기는 밑의 보던 화면을 떠나게 한다 */
    var nover = win.parent && win.parent !== win && win.parent.esqNoteOver;
    if (nover && nover.shut(win)) { e.preventDefault(); return; }
    var ref = '';
    try { ref = document.referrer ? new URL(document.referrer).origin : ''; } catch (x) { ref = ''; }
    if (ref && ref === win.location.origin && win.history && win.history.length > 1) { e.preventDefault(); win.history.back(); }
  });
  /* 숨은 「대화 목록」 머리 단추가 하던 일 — 그 단추를 누른다(열기·닫기·시트는 `web/talklist.js` 몫) */
  function tlOpen(){ var b = q1(root, '.tk-tl'); if (b && b.click) b.click(); }
  /* ⋮ 메뉴 — 바깥 누름·Esc·항목 고름에 닫힌다. 폰 ＋ 서랍 「메뉴」 칸(`[data-d=menu]`, 이슈 #20071 결정 18 — 머리 줄 ⋮ 는 걷었다)과
     데스크톱 머리 ⋮(`.tk-dmore`, 이슈 #20061 결정 19)가 같은 메뉴를 열고, 연 단추에 `aria-expanded` 를 달아 닫을 때 그 단추로 초점을
     돌린다 — 서랍 칸은 닫힌 서랍 안이라 그 대신 ＋ 다(12절 13). 서랍 칸으로 열면 서랍을 먼저 닫고(그래야 작성 줄 자리가 정해진다)
     작성 줄 위에서 위로 연다(`menuPlace`). 순서 바꾸기 모드(뿌리 `tk-dedit`) 동안은 칸을 눌러도 열지 않는다. 손가락·마우스로 열면
     (`click` 의 `detail > 0`) 초점은 메뉴 그릇, 자판으로 열면(`detail === 0`) 보이는 첫 줄이다 — 첫 줄이 「골라진 것」으로 읽히지
     않게(10절). ↑↓ 로 옮긴다. 줄은 `.tk-mi` 가운데 `hidden` 이 아닌 것이고, 넓은 창은 CSS 가 숨기는 옮겨 가기 묶음(`.tk-mg2`)을
     뺀다(초점이 안 가는 줄에서 ↑↓ 가 멈추지 않게). 폰이 숨기는 줄은 「화면 보내기」(`.tk-mgd`, 이슈 #20110)다 */
  bar.dmore = talk ? q1(root, '.tk-dmore') : null;
  /* 폰 머리 줄 ⋮(`.tk-hmore`, 이슈 #20420 ③) — 서랍 칸과 같은 메뉴를 머리 줄 아래 오른쪽에서 연다(`data-at="top"`). 폰 단계 껍데기의
     머리 ⋮ 는 칸 창 `wdTalkMore`(web/talkbody.js)를 거쳐 이 단추를 누른다 */
  bar.hmore = talk ? q1(root, '.tk-hmore') : null;
  bar.opener = null;
  function items(){
    var wide = !(phone && phone.matches);
    /* 넓은 창은 폰 몫 줄(`.tk-mgp` — 조수 대화의 멈춤, 이슈 #20111)도 CSS 가 숨긴다 */
    return Array.prototype.filter.call(qa(bar.menu, '.tk-mi'), function(x){
      return !x.hidden && !(wide ? has(x, 'tk-mg2') || has(x, 'tk-mgp') : has(x, 'tk-mgd'));
    });
  }
  /* 서랍 칸으로 연 메뉴의 자리 — 아래 끝은 작성 줄(폼) 위 4px, 높이 한도는 머리 줄 아래 8px 까지(넘으면 메뉴 안에서 굴린다). 값은
     뿌리 기준이고 CSS 변수(`--tk-mb`·`--tk-mh`)로 넘겨 폰 꼴 CSS 만 쓴다(넓은 창 ⋮ 자리를 건드리지 않는다) */
  function menuPlace(){
    var st = bar.menu.style;
    if (!st || !st.setProperty || !form || !form.getBoundingClientRect || !root.getBoundingClientRect) return;
    var f = form.getBoundingClientRect(), r = root.getBoundingClientRect(), h = bar.hd ? bar.hd.offsetHeight || 0 : 0;
    if (!f.height) return;
    st.setProperty('--tk-mb', Math.round(r.bottom - f.top + 4) + 'px');
    st.setProperty('--tk-mh', Math.max(0, Math.round(f.top - r.top - h - 12)) + 'px');
  }
  function menuSet(on, refocus, key, by){
    if (!bar.menu || bar.menu.hidden === !on) return;
    var b = on ? (by || bar.more || bar.dmore) : bar.opener;
    bar.menu.hidden = !on;
    if (bar.opener && bar.opener !== b) bar.opener.setAttribute('aria-expanded', 'false');
    if (b) b.setAttribute('aria-expanded', on ? 'true' : 'false');
    bar.opener = on ? b : null;
    if (on) {
      if (b && b === bar.hmore) bar.menu.setAttribute('data-at', 'top');
      else if (bar.menu.removeAttribute) bar.menu.removeAttribute('data-at');
      if (b && b === bar.more) menuPlace();
      barSync();
      var f = key ? items()[0] : bar.menu;
      if (f && f.focus) f.focus();
    } else if (refocus) {
      var to = b && b === bar.more ? bar.plus : b;
      if (to && to.focus) to.focus();
    }
    if (win.wdBack) win.wdBack.panel(bar.menu, function(){ menuSet(false); });      /* 폰의 뒤로는 이 메뉴만 닫는다(이슈 #20682) */
  }
  function opener(b){
    if (b) b.addEventListener('click', function(e){
      if (b === bar.more) {
        if (has(root, 'tk-dedit')) return;
        drawerSet(false);
      }
      var open = bar.menu.hidden || bar.opener !== b;
      if (!bar.menu.hidden) menuSet(false);
      if (open) menuSet(true, false, !(e && e.detail > 0), b);
    });
  }
  function inOpener(t){ return [bar.more, bar.dmore, bar.hmore].some(function(b){ return b && b.contains && b.contains(t); }); }
  if (bar.menu) {
    opener(bar.more);
    opener(bar.dmore);
    opener(bar.hmore);
    /* 항목을 고르면 닫는다 — 항목의 일은 뿌리 위임(`data-act` — `web/talkmenu.js` 도 뿌리에서 받는다)·링크가 한다. 쉬는 줄
       (`aria-disabled`)은 닫지 않는다 */
    bar.menu.addEventListener('click', function(e){
      var it = e.target && e.target.closest ? e.target.closest('[role=menuitem],[role=menuitemcheckbox]') : null;
      if (it && it.getAttribute('aria-disabled') !== 'true') menuSet(false);
    });
    bar.menu.addEventListener('keydown', function(e){
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      var l = items(), i = l.indexOf(document.activeElement);
      e.preventDefault();
      if (!l.length) return;
      /* 그릇에 초점이 있으면(손가락으로 열었다) ↓ 는 첫 줄, ↑ 는 끝 줄 */
      i = e.key === 'ArrowDown' ? (i + 1) % l.length : i < 0 ? l.length - 1 : (i - 1 + l.length) % l.length;
      if (l[i] && l[i].focus) l[i].focus();
    });
  }
  /* ＋ 서랍 — ＋ 다시 누름(아이콘이 ×), Esc, 무엇을 고른 뒤 닫힌다. 파일 셋은 고른 파일을 `add` 로 — `input[name=img]` 와 같은 길 */
  function drawerSet(on){
    if (!bar.drawer || !bar.plus || bar.drawer.hidden === !on) return;
    bar.drawer.hidden = !on;
    bar.plus.setAttribute('aria-expanded', on ? 'true' : 'false');
    if (on) { var sw = secWin(); if (sw && sw.raise) sw.raise(); }      /* 서랍이 네 줄이면 낮은 시트에선 대화가 안 남는다(이슈 #20705) */
    var ic = q1(bar.plus, '.msr');
    if (ic) ic.textContent = on ? 'close' : 'add';
    /* 폰의 뒤로는 서랍만 닫는다(이슈 #20682) — 순서 바꾸기 중이면 모드도 함께 끝낸다 */
    if (win.wdBack) win.wdBack.panel(bar.drawer, function(){ if (root.tkDrawer) root.tkDrawer.exit('back'); drawerSet(false); });
  }
  if (bar.plus && bar.drawer) {
    bar.plus.addEventListener('click', function(){ drawerSet(bar.drawer.hidden); });
    each(bar.drawer, 'input[type=file]', function(x){
      x.addEventListener('change', function(){ add(x.files); x.value = ''; drawerSet(false); });
    });
    bar.drawer.addEventListener('click', function(e){
      var t = e.target && e.target.closest ? e.target.closest('button,a') : null;
      /* 받는 세션·글자 크기·이슈 정보 — 파일 칸(label)은 고른 뒤(change) 닫는다. 순서 바꾸기 동안(뿌리 `tk-dedit`)과 그 자리에서 켜고
         끄는 칸(`data-dkeep`, 이슈 #20125)은 열어 둔다 */
      if (t && !has(root, 'tk-dedit') && !(t.hasAttribute && t.hasAttribute('data-dkeep'))) drawerSet(false);
    });
  }
  /* 보내기 길게 누르기(모든 폭, 마우스 포함 — 이슈 #20186) — 시계와 움직임 문턱은 `esqFeel.press`(web/feel.js — Motion press 의
     hold 진행, `K.hold` 500ms, 대체 경로는 직선 `K.slop` 8px)가 정한다. 다 차면 일하는 중이고 보낼 글·파일이 있을 때만 진동하고
     메뉴가 스프링으로 든다(`enter`). 진행 테는 그 누름이 메뉴를 열 수 있을 때만 보인다 — 누름 시작(`onStart`)에 판정해 단추에
     `tk-lpon` 을 단다(talk.css). 연 뒤 손을 뗄 때의 click 은 먹는다(보내지 않는다). 셸 툴팁(`web/tip.js`)의 길게 누르기 상자가 같이
     뜨지 않게 그 동안 `data-tip` 을 뗐다가 손을 떼면 돌려 둔다. 닫기는 `leave` 뒤에 숨긴다 — 나가는 동안의 항목 누름은 버린다 */
  var feel = win.esqFeel || null, lpEat = false, lpEatT = 0, lpTip = null;
  var lpOpen = !!bar.lp && !bar.lp.hidden, lpGone = false;
  function lpEatOff(){ lpEat = false; if (lpEatT) { clearTimeout(lpEatT); lpEatT = 0; } }
  /* 보낼 것이 있나 — 글(빈칸만이면 없다)·고른 파일·고치기로 돌아온 첨부 */
  function hasSome(){ return !!((ta && String(ta.value || '').trim()) || files.length || kfids.length); }
  /* 세션이 없는 일반 대화(이슈 #20544) — 기다리는 글에 덧붙이거나 새로 시작하는 글은 그 길(web/plainops.js `sendHere`)로만 간다. 받는 세션이
     없어 예약·임시저장을 걸 곳이 없다 */
  function noWhen(){ var c = root.dataset ? root.dataset.card : ''; return c === 'hold' || c === 'gone' || !!(frag && frag.dataset && frag.dataset.nowhen); }
  /* 「보내는 때」 메뉴는 보낼 글·파일이 있으면 늘 연다(이슈 #20289 판단 4 — 전에는 일하는 중만). 조수 대화도 쉬는 중이면 지금 보내기·
     예약 발송·임시저장 셋으로 연다(빈칸 14) */
  function lpWanted(){
    if (noWhen() || schedBusy === 'move') return false;
    if (role === 'sec') return !!bar.lp && !locked() && !closedNow && hasSome();
    return !!bar.lp && !locked() && !stopOn && !relayOn && hasSome();
  }
  /* 메뉴의 꼴 — 받는 세션이 일하는 중이면 `busy`(멈추고 보내기·지금 끼워 넣기·끝난 뒤 보내기), 아니면 `idle`(지금 보내기) */
  function lpMode(){ return role === 'sec' ? (secAsk() ? 'busy' : 'idle') : (q1(midslot, '.now[data-kind=busy]') ? 'busy' : 'idle'); }
  function limHeld(){ return !!(frag && frag.getAttribute && frag.getAttribute('data-lim') === '1'); }
  function lpTipBack(){ if (lpTip !== null && btn) { btn.setAttribute('data-tip', lpTip); lpTip = null; } }
  /* 조수 대화의 메뉴(이슈 #20111 결정 26·27)는 열 때마다 「다른 방법」을 접고 셋이 찼는지 다시 본다 — 연 동안은 그대로 둔다(결정 29,
     고른 때 서버가 다시 잰다). 키로 열면 첫 초점은 바닥 「보내고 기다리기」다. 열리면 보내기에 위쪽 화살표가 붙는다(`secBtn`) */
  var lpOpenAt = 0;
  function lpSet(on, how){
    if (!bar.lp || lpOpen === on) return;
    lpOpen = on;
    var mode = on ? lpMode() : '';
    /* 열 때마다 지금 상태·지금 시각으로 줄을 가른다(`web/talksched.js` `prep` — 프리셋 시각, 한도 줄, 시각 고르개 범위) */
    if (on && win.WDTalkSched) win.WDTalkSched.prep(bar.lp, {mode: mode, lim: limHeld(), now: Date.now()});
    if (on) { lpOpenAt = Date.now(); lpGone = false; bar.lp.hidden = false; if (feel && feel.enter) feel.enter(bar.lp); }
    else if (!feel || !feel.leave) bar.lp.hidden = true;
    else { lpGone = true; feel.leave(bar.lp).then(function(){ if (!lpOpen) { lpGone = false; bar.lp.hidden = true; } }); }   /* 닫는 움직임 동안 hidden 은 아직 false — 열림 판정은 lpOpen */
    chevSync();
    if (role === 'sec' && on) { lpOther(false); if (mode === 'busy') lpFull(); }
    if (role === 'sec') secBtn();
    if (on) relayRow();
    /* 첫 초점 — 여는 길로 가른다(`lpFirst`). 「지금 …」 줄은 둘(일하는 중·쉬는 중)이라 보이는 것을 고른다 */
    var fs = on ? lpFirst(role === 'sec', mode, how) : null, a = null;
    if (fs) lpRows().some(function(el){ if (el.matches ? el.matches(fs) : el === q1(bar.lp, fs)) { a = el; return true; } return false; });
    if (!a && fs) a = q1(bar.lp, fs);
    if (a && a.focus) a.focus();
    if (win.wdBack) win.wdBack.panel(bar.lp, function(){ lpSet(false); }, function(){ return lpOpen; });      /* 폰의 뒤로는 이 메뉴만 닫는다(이슈 #20682) */
  }
  /* 「새 세션으로 넘어가기」 줄(이슈 #20300 판단 2·3) — 산 세션이 있고 넘기는 중이 아니며 조정 이슈가 아닐 때만(`WDTalkRelay.can`). 묶음 머리와
     아래 가름줄이 함께 숨는다. 덧글은 지금 회차로 고쳐 쓴다 */
  function relayRow(){
    var rr = q1(bar.lp, '[data-lp=relay]');
    if (!rr) return;
    var ok = !!(root.tkRelay && root.tkRelay.can());
    [rr.previousElementSibling, rr, rr.nextElementSibling].forEach(function(el){
      if (el && (el === rr || (el.classList && el.classList.contains('tk-lpg')) || el.tagName === 'HR')) el.hidden = !ok;
    });
    if (ok) setText(q1(rr, '.tk-lprn'), root.tkRelay.sendDim());
  }
  /* 보내기 누름(짧게·Ctrl+Enter)이 메뉴를 여닫는다 — 연 뒤 600ms 안의 누름은 닫지 않는다(두 번 누름) */
  function lpPress(key){
    if (!lpOpen) { lpSet(true, key); return; }
    if (Date.now() - lpOpenAt < TWICE_MS) return;
    lpSet(false);
  }
  function lpOther(open){
    var x = q1(bar.lp, '.tk-lpx'), o = q1(bar.lp, '[data-lp=other]');
    if (x) x.hidden = !open;
    if (o) { o.hidden = open; o.setAttribute('aria-expanded', open ? 'true' : 'false'); }
  }
  function lpFull(){
    var full = secFull(), t = q1(bar.lp, '[data-when=temp]'), w = q1(bar.lp, '.tk-lpwhy');
    if (t) t.hidden = full;
    if (w) w.hidden = !full;
  }
  /* 메뉴 줄 차례(위 → 아래) — 보이는 것만(숨은 묶음 안 줄은 뺀다). 위·아래 화살표가 이 차례로 옮긴다 */
  function lpRows(){
    if (win.WDTalkSched) return win.WDTalkSched.rows(bar.lp);
    var x = q1(bar.lp, '.tk-lpx'), open = !!(x && !x.hidden);
    return (open ? ['[data-when=stop]', '[data-when=now]'] : ['[data-lp=other]']).concat(['[data-when=temp]', '[data-when=after]'])
      .map(function(s){ return q1(bar.lp, s); }).filter(function(el){ return el && !el.hidden; });
  }
  if (talk && btn && bar.lp && btn.addEventListener && feel && feel.press) {
    if (win.addEventListener) {
      win.addEventListener('pointerdown', function(e){
        if (e.pointerType === 'mouse' || !btn.contains || !btn.contains(e.target) || !lpWanted()) return;
        if (lpTip === null && btn.hasAttribute('data-tip')) { lpTip = btn.getAttribute('data-tip'); btn.removeAttribute('data-tip'); }
      }, true);
      ['pointerup', 'pointercancel'].forEach(function(t){ win.addEventListener(t, function(){ setTimeout(lpTipBack, 0); }, true); });
    }
    feel.press(btn, {
      onStart: function(){
        lpEatOff();                                  /* 새 누름 — 앞 길게 누르기의 먹기가 남았으면(click 없이 끝남) 이 누름을 삼키지 않는다 */
        /* 누름이 끝나도 떼지 않는다 — 다음 누름이 다시 정하고, talk.css 의 쓰임은 모두 `.holding.tk-lpon` 이다(`tk-lpon` 만으로
           거는 규칙을 만들지 마라) */
        if (lpWanted()) btn.classList.add('tk-lpon'); else btn.classList.remove('tk-lpon');
      },
      onFire: function(){
        if (!lpWanted()) return;
        lpEat = true;
        lpSet(true, 'open');
        if (feel.buzz) feel.buzz();
      },
      onCancel: function(){}
    });
    /* 메뉴를 연 뒤 뗀 손이 click 을 안 낼 때가 있다(Android 길게 누름, 마우스를 메뉴 위로 끌어 뗌) — 그러면 먹기 표지가 남아 다음
       짧은 누름(키보드 Enter 포함)을 말없이 삼켰다(리뷰 I2). 뗀 뒤 `K.eatLong` 안에 click 이 없으면 표지를 내린다 */
    ['pointerup', 'pointercancel'].forEach(function(t){
      btn.addEventListener(t, function(){ if (lpEat && !lpEatT) lpEatT = setTimeout(lpEatOff, feel.K.eatLong); });
    });
    btn.addEventListener('contextmenu', function(e){ e.preventDefault(); });
    btn.addEventListener('click', function(e){
      if (!lpEat) return;
      lpEatOff(); e.preventDefault(); e.stopPropagation();
    }, true);
    bar.lp.addEventListener('click', function(e){
      var x = e.target && e.target.closest ? e.target.closest('[data-lp]') : null, lp = x && x.getAttribute('data-lp');
      /* 「새 세션으로 넘어가기」 — 보내지 않고 확인 칸을 연다(글 칸의 글은 확인 칸이 첫 글로 싣는다) */
      if (lp === 'relay') { lpSet(false); if (root.tkRelay) root.tkRelay.open(); return; }
      if (lp === 'to') { lpSet(false); if (ta && ta.focus && !phoneTouch()) ta.focus(); toOpen(); return; }
      if (lp) {                                      /* 조수 대화의 닫기·「다른 방법」 */
        if (lp === 'other') { lpOther(true); var nw = q1(bar.lp, '[data-when=now]'); if (nw && nw.focus) nw.focus(); }
        else { lpSet(false); if (ta && ta.focus) ta.focus(); }
        return;
      }
      var it = e.target && e.target.closest ? e.target.closest('[data-when]') : null;
      if (!it || lpGone) return;
      var w = it.getAttribute('data-when');
      if (w === 'pick') { pickToggle(it); return; }          /* 시각 고르기 — 메뉴 안 날짜·시각 칸을 펴고 접는다(판단 8) */
      if (w === 'at') {
        var due = pickedDue();
        if (!due) { say(win.WDTalkSched ? win.WDTalkSched.T.pickBad : ''); return; }
        lpSet(false); schedSend('sched', due); return;
      }
      lpSet(false);
      if (w === 'sched') schedSend('sched', it.getAttribute('data-due') || '');
      else if (w === 'kept') schedSend('kept', '');
      else send(null, w);
    });
    bar.lp.addEventListener('keydown', function(e){
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); lpSet(false); if (ta && ta.focus) ta.focus(); return; }
      if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
      if (e.target && e.target.tagName === 'INPUT') return;
      var l = lpRows(), i = l.indexOf(document.activeElement);
      e.preventDefault();
      if (!l.length) return;
      i = i < 0 ? l.length - 1 : e.key === 'ArrowUp' ? Math.max(0, i - 1) : Math.min(l.length - 1, i + 1);
      if (l[i].focus) l[i].focus();
    });
  }
  /* ── 보내는 때 — 예약 발송·임시저장(이슈 #20289 판 2) ──────────────────────────────────────────────────────────────
     메뉴를 여는 길(판단 5·18·20·41): 보내기 길게 누르기(위), 데스크톱 보내기 옆 펼침 칸(`.tk-lpchev`), Ctrl+Shift+Enter(첫 초점
     「임시저장」), ＋ 서랍 끝 「보내는 때」 칸(`[data-lpo]`). 빈 글 칸이면 열지 않고 작성 줄 안내 줄(`.sc-err`, role=status)에 「보낼 글을
     먼저 쓴다」 2초. Ctrl+S 는 바로 임시저장. 폰 보내기 단추는 글이 있으면 작은 펼침 표지(`tk-lpmk`, talk.css)를 단다.
     임시저장·예약은 올리는 중 말풍선 없이 곧바로 POST 하고(`schedSend`), 서버가 받아들인(`ok`) 뒤에만 글 칸과 쓰던 글 저장소를 비운다
     (빈칸 10 — 실패면 남긴다). 걸린 글은 다음 흐름 조각의 보내기 전 말풍선으로 선다. 실패는 안내 줄에 까닭과(닿지 못했으면) [다시 걸기] */
  var chev = talk && form ? q1(form, '.tk-lpchev') : null;
  var EMPTY_NOTE = chev && chev.getAttribute('data-empty') || '보낼 글을 먼저 쓴다', emptyT = 0;
  var NOWHEN_NOTE = '이 글은 보내는 때를 고르지 않는다 — 보내기로 보낸다';
  function sayEmpty(){
    say(EMPTY_NOTE);
    clearTimeout(emptyT);
    emptyT = setTimeout(function(){ if (err && err.textContent === EMPTY_NOTE) say(''); }, 2000);
  }
  /* 옮길 대화를 고르는 창(이슈 #20705, `web/sentact.js`) — 글 칸이 비었으면 서랍 칸과 메뉴 줄이 흐리고, 눌러도 안내 줄만 선다 */
  function phoneTouch(){ return !!(win.matchMedia && win.matchMedia('(pointer:coarse)').matches); }
  function toOpen(){
    if (!root.tkSent || !root.tkSent.pick) return;
    if (!hasSome()) { sayEmpty(); return; }
    if (schedBusy) { say(schedBusy === 'move' ? MOVE_NOTE : BUSY_NOTE); return; }
    root.tkSent.pick({});
  }
  function toSync(){
    var v = hasSome() ? 'false' : 'true';
    [q1(bar.drawer, '[data-pkopen]'), q1(bar.lp, '[data-lp=to]')].forEach(function(el){ if (el && el.setAttribute) el.setAttribute('aria-disabled', v); });
  }
  function chevSync(){
    if (!bar) return;                                  /* 처음 그리기(쓰던 글 되살리기)가 이 묶음보다 먼저 돈다 */
    if (talk) toSync();
    var on = talk && hasSome() && !locked() && !relayOn && !noWhen() && schedBusy !== 'move';
    if (chev && chev.setAttribute) {
      chev.setAttribute('aria-disabled', on ? 'false' : 'true');
      chev.setAttribute('aria-expanded', lpOpen ? 'true' : 'false');
    }
    if (talk && btn && btn.classList && btn.classList.add) {
      if (on && !stopOn && lpWanted()) btn.classList.add('tk-lpmk'); else btn.classList.remove('tk-lpmk');
    }
  }
  /* 키·펼침 칸·서랍 칸으로 연다 — 열려 있으면 닫는다 */
  function whenOpen(how){
    if (!bar.lp) return;
    if (lpOpen) { lpSet(false); return; }
    if (relayOn) { relayFocus(); return; }             /* 넘어가기 확인 칸 동안 펼침 칸은 쉰다(판단 7) */
    if (awayWhy) return;                               /* 까닭은 글 칸 위에 서 있다 */
    if (!hasSome() || locked()) { sayEmpty(); return; }
    if (noWhen()) { say(NOWHEN_NOTE); return; }
    if (schedBusy === 'move') { busySay(); return; }
    if (lpWanted()) lpSet(true, how);
  }
  function pickToggle(it){
    var dt = q1(bar.lp, '.tk-lpdt'), on = !!(dt && dt.hidden);
    if (dt) dt.hidden = !on;
    if (it && it.setAttribute) it.setAttribute('aria-expanded', on ? 'true' : 'false');
    var inp = q1(dt, 'input');
    if (on && inp && inp.focus) { try { inp.focus(); if (inp.showPicker) inp.showPicker(); } catch (x) { /* 고르개를 못 연다 — 칸에 친다 */ } }
  }
  function pickedDue(){
    var inp = q1(bar.lp, '.tk-lpdt input'), S = win.WDTalkSched;
    if (!inp || !S) return null;
    var r = S.range(Date.now(), +inp.getAttribute('data-min') || 300, +inp.getAttribute('data-max') || 604800);
    return S.inRange(inp.value, r) ? inp.value : null;
  }
  /* 글 칸의 글이 나가는 중인가 — `sched` 예약·임시저장, `move` 다른 대화로, `other` 넘어가기(`web/talkrelay.js`)와 일반 대화의 글 칸(`web/plainops.js`).
     그동안 그 글은 다른 길로 못 나간다. 받아들여져야 글 칸이 비므로, 창이나 확인 칸이 닫혀도 답이 올 때까지 잡고 있다 */
  var schedBusy = '', schedLast = null, MOVE_NOTE = '다른 대화로 보내는 중이다', BUSY_NOTE = '앞서 누른 것의 답을 기다리는 중이다', MOVE_LINE = '다른 대화로 옮기는 중';
  function busySay(){ if (schedBusy === 'move') say(MOVE_NOTE); else if (schedBusy === 'other') say(BUSY_NOTE); }
  /* 잡기(`w`)와 놓기(빈 값) — 이미 잡혔으면 거짓. 옮기는 동안은 단추가 흐리고 안내 줄이 말한다: 글이 글 칸에 남아 취소된 듯 보인다 */
  function composeLock(w){
    if (w && schedBusy) return false;
    var was = schedBusy;
    schedBusy = w || '';
    if (w === 'move') say(MOVE_NOTE);
    else if (!w && err && (err.textContent === MOVE_NOTE || err.textContent === BUSY_NOTE)) say('');
    if (w === 'move' || was === 'move') relaySync();
    return true;
  }
  function schedSend(when, due){
    if (noWhen()) { say(NOWHEN_NOTE); return Promise.resolve({ok: false}); }
    if (!talk || !form || !ta || locked() || closedNow) return Promise.resolve({ok: false});
    if (!hasSome()) { sayEmpty(); return Promise.resolve({ok: false}); }
    if (schedBusy) { busySay(); return Promise.resolve({ok: false}); }
    if (sync && sync.hasty()) return Promise.resolve({ok: false});
    schedBusy = 'sched'; schedLast = [when, due];
    var fd = new FormData(), sent = {text: String(ta.value || ''), files: files.slice(), kf: kfids.slice(), swap: swapMid};
    fd.append('token', form.querySelector('input[name=token]').value);
    fd.append('sid', sid());
    fd.append('text', sent.text);
    fd.append('when', when);
    if (when === 'sched') fd.append('due', due || '');
    sent.files.forEach(function(f){ fd.append('img', f, f.name || 'image.png'); });
    if (sent.kf.length) fd.append('fids', sent.kf.map(function(f){ return f.id; }).join(','));
    if (sent.swap) fd.append('swap', sent.swap);
    pressed(fd, sent);
    say('');
    return postForm(base(), fd).then(function(res){
        composeLock('');
        var j = res.j || {};
        if (res.status === 200 && j.ok) {
          sentClear(sent); refresh();
          return {ok: true, j: j};
        }
        unsent(sent, res);
        if (sync && (j.spent || j.gone)) say(j.error || ''); else schedFail(when, res);
        return {ok: false, j: j, status: res.status};
      });
  }
  /* multipart POST 한 번 → {status, j}. 안 닿으면 status 0 */
  function postForm(url, fd){
    return fetch(url, {method: 'POST', body: fd, headers: {'Accept': 'application/json'}, credentials: 'same-origin'})
      .then(function(r){ return r.text().then(function(t){ var j = null; try { j = JSON.parse(t); } catch (x) { j = null; }
        if (r.redirected && loggedOut(r.url)) return {status: 403, j: {error: LOGIN_NOTE}};
        return {status: r.status, j: j && typeof j === 'object' ? j : {}}; }); })
      .catch(function(){ return {status: 0, j: {}}; });
  }
  /* 옮길 대화 목록(`GET /talk/dests`)과, 글 칸이나 못 간 말풍선의 글을 그 대화로(`mine/move`) — 새 파일이 있으면 multipart */
  function toDests(q){
    return fetch(B + '/talk/dests?q=' + encodeURIComponent(q) + '&here=' + encodeURIComponent(iid), {credentials: 'same-origin', headers: {'Accept': 'application/json'}})
      .then(function(r){ return r.text().then(function(t){ var j = null; try { j = JSON.parse(t); } catch (x) { j = null; }
        return {status: r.status, j: j && typeof j === 'object' ? j : {}}; }); })
      .catch(function(){ return {status: 0, j: {}}; });
  }
  function toSend(to, sent){
    var d = {to: to, text: sent.text}, s = sent.sid || sid();
    if (s) d.sid = s;
    if (sent.kf.length) d.fids = sent.kf.map(function(f){ return f.id; }).join(',');
    /* 못 간 말풍선은 보낼 때의 표 그대로에 누름만 새것이고, 글 칸의 글은 여기서 누른 것이다 */
    if (sent.n && sent.dr) stamped(d, sync.fresh(sent.dr)); else if (!sent.n) pressed(d, sent);
    var back = function(res){
      if (sent.n || !sent.dr) return res;
      if (res.status === 200 && res.j.ok) setTimeout(function(){ sync.done(sent.dr, 'back'); }, 1000);      /* 보통은 `sentClear` 가 먼저 끝낸다 — 창이 그새 기다리기를 그만뒀으면 안 부른다 */
      else unsent(sent, res);
      return res;
    };
    if (!sent.files.length) return post(base() + '/mine/move', d).then(back);
    var fd = new FormData();
    fd.append('token', form.querySelector('input[name=token]').value);
    Object.keys(d).forEach(function(k){ fd.append(k, d[k]); });
    sent.files.forEach(function(f){ fd.append('img', f, f.name || 'image.png'); });
    return postForm(base() + '/mine/move', fd).then(back);
  }
  /* 보낸 것만 걷는다 — 기다리는 동안 더 쓴 글·고른 파일은 남는다(임시저장·예약, 새 세션으로 넘어가기 `web/talkrelay.js`) */
  function sentClear(sent){
    if (String(ta.value || '') === sent.text) ta.value = '';
    files = files.filter(function(f){ return sent.files.indexOf(f) < 0; });
    kfids = kfids.filter(function(k){ return !sent.kf.some(function(x){ return x.id === k.id; }); });
    if (swapMid === sent.swap) swapMid = '';
    quickReset(); draw(); draftText(); widen(); relayDraw(); shared();
    if (sync && sent.dr) sync.done(sent.dr, 'sent');
  }
  /* 실패 안내(점검표 12) — 상한(`chatsched.CAP_FULL`)은 그 글 그대로, 다른 400 은 까닭만, 닿지 못함·서버 오류는 [다시 걸기] */
  function schedFail(when, res){
    if (!err) return;
    var j = res.j || {}, bad = res.status === 400, head = when === 'kept' ? '임시저장하지 못했다' : '예약을 걸지 못했다';
    var why = res.status ? (j.error || 'HTTP ' + res.status) : '관제소에 닿지 않는다';
    var cap = bad && /^이 이슈에 보내기 전 글이/.test(j.error || '');
    err.innerHTML = esc(cap ? j.error : head + ' — ' + why + (bad ? '' : '. 글은 글 칸에 그대로 있다'))
      + (bad ? '' : ' <button type="button" class="btn ghost" data-sretry>' + icon('refresh') + '다시 걸기</button>');
  }
  if (talk && err) err.addEventListener('click', function(e){
    var b = e.target && e.target.closest ? e.target.closest('[data-sretry]') : null;
    if (b && schedLast) schedSend(schedLast[0], schedLast[1]);
  });
  if (chev) chev.addEventListener('click', function(e){ e.preventDefault(); whenOpen('open'); });
  var lpo = talk ? q1(bar.drawer, '[data-lpo]') : null;
  if (lpo) lpo.addEventListener('click', function(){ drawerSet(false); whenOpen('open'); });
  var pko = talk ? q1(bar.drawer, '[data-pkopen]') : null;
  if (pko) pko.addEventListener('click', function(){ if (has(root, 'tk-dedit')) return;
    drawerSet(false);
    if (bar.plus && bar.plus.focus) bar.plus.focus({preventScroll: true});      /* 창을 닫으면 ＋ 로 돌아간다 */
    toOpen(); });
  if (talk && ta) ta.addEventListener('input', chevSync);
  /* 「/」 목록 — 커서 앞 낱말이 「/」로 시작하고(글 처음이거나 앞이 빈칸·줄바꿈) 그 사이에 빈칸이 없으면 위에 목록, 「/」 뒤
     글자로 거른다(「이거 보고 /gri|」 → gri. 「a/b」·「http://x」 는 안 연다). 누름·Enter 로 고르면 그 낱말(「/」부터 커서까지)만
     항목의 글(`text`)로 바뀌고 나머지 글은 그대로, 커서는 넣은 글 바로 뒤다(보내지는 않는다). Esc 는 그 낱말만 닫는다(새 「/」
     낱말이 서면 다시 열린다). ↑↓ 로 옮긴다. 목록은 받는 세션이 부를 수 있는 스킬·명령(이슈 #20099)이고, 「/」 낱말이 글 전부일 때만
     기술지원 빠른 명령(뿌리 `data-quick` — 글이 문장이라 글 전부를 바꾼다)이 앞에 선다. 스킬은 뿌리 `data-slash?sid=` 에서 sid 마다
     첫 「/」 에 한 번 받고(페이지 동안 기억), 받는 동안은 있는 것만 보이고 받으면 다시 거른다. 못 받으면 조용히 빠른 명령만 두고
     새 「/」 낱말이 서거나 `SLASH_RETRY_MS` 뒤 글자에 다시 받는다(글자마다 쏘지 않는다). 강조는 낱말 자리나 거르는 글자가 바뀌면 첫
     줄로, 같은 글자로 다시 그릴 때(받기 도착)는 고르던 항목에 남는다. 보낸 글은 친 그대로 간다 */
  var QUICK = [];
  if (talk && bar.quick) { try { QUICK = JSON.parse(root.dataset.quick || '[]') || []; } catch (x) { QUICK = []; } }
  var qList = [], qAt = 0, qOffAt = -1, qTok = null, slashes = {}, SLASH_RETRY_MS = 5000;
  function quickShut(){ qList = []; if (bar.quick && !bar.quick.hidden) { bar.quick.hidden = true; bar.quick.textContent = ''; } }
  /* 코드가 글 칸을 바꿨다(보내기·취소·답 남기기) — 목록을 닫고 앞 낱말·Esc 표지를 잊는다 */
  function quickReset(){ qOffAt = -1; qTok = null; quickShut(); }
  /* 커서 앞 「/」 낱말 → {s: 「/」 자리, e: 커서, q: 「/」 뒤 글자, whole: 낱말이 글 전부}, 아니면 null */
  function slashTok(){
    var v = String(ta.value || ''), e = typeof ta.selectionStart === 'number' ? ta.selectionStart : v.length, i = e;
    while (i > 0 && !/\s/.test(v.charAt(i - 1))) i--;
    if (v.charAt(i) !== '/' || i >= e) return null;
    return {s: i, e: e, q: v.slice(i + 1, e), whole: i === 0 && e === v.length};
  }
  /* 지금 받는 세션의 목록 — 글 전부가 「/」 낱말이면 빠른 명령 뒤에, 아니면 받은 스킬만(같은 `cmd` 는 앞이 이긴다). 처음 묻는 sid 면
     받기를 띄운다 */
  function quickSrc(whole, fresh){
    var sid = sel ? String(sel.value || '') : '', url = root.dataset.slash || '', got = slashes[sid];
    if (got && got.bad && (fresh || Date.now() - got.bad >= SLASH_RETRY_MS)) got = null;      /* 못 받은 것은 다시 묻는다 */
    if (!got && url && typeof fetch === 'function') {
      got = slashes[sid] = {items: null};
      fetch(url + '?sid=' + encodeURIComponent(sid), {cache: 'no-store', credentials: 'same-origin'})
        .then(function(r){ if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
        .then(function(j){ got.items = j && j.items && j.items.length ? j.items : [];
                           if (ta && slashTok()) quickSync(); },
              function(){ got.items = []; got.bad = Date.now(); });
    }
    var seen = {}, out = [], qc = {};
    QUICK.forEach(function(c){ if (c && c.cmd) qc[c.cmd] = 1; });
    (whole ? QUICK : []).concat(got && got.items ? got.items : []).forEach(function(c){
      /* 서버 목록도 빠른 명령을 앞에 싣는다 — 「/」 낱말이 글 일부면 그 줄은 뺀다(스킬만) */
      if (c && c.cmd && !seen[c.cmd] && (whole || !qc[c.cmd] || String(c.text || '').charAt(0) === '/')) { seen[c.cmd] = 1; out.push(c); }
    });
    return out;
  }
  /* 거르기 차례 — 0 앞부분, 1 「:」 뒤 앞부분, 2 이름 안, 3 설명 안(대소문자 무시). 빈 글자면 원래 차례(빠른 명령이 위) */
  function quickRank(c, q){
    var cmd = String(c.cmd || '').toLowerCase(), k = cmd.indexOf(':');
    if (!q || cmd.indexOf(q) === 0) return 0;
    if (k >= 0 && cmd.slice(k + 1).indexOf(q) === 0) return 1;
    if (cmd.indexOf(q) >= 0) return 2;
    return String(c.desc || '').toLowerCase().indexOf(q) >= 0 ? 3 : -1;
  }
  function quickSync(){
    if (!bar.quick || !ta || ta.readOnly) return;
    var t = slashTok(), was = qTok, at = qList[qAt], fresh = !was || !t || was.s !== t.s;
    if (!t || t.s !== qOffAt) qOffAt = -1;
    qTok = t;
    if (!t || qOffAt >= 0) { quickShut(); return; }
    var q = t.q.toLowerCase();
    qList = quickSrc(t.whole, fresh).map(function(c, i){ return {c: c, r: quickRank(c, q), i: i}; })
      .filter(function(x){ return x.r >= 0; })
      .sort(function(a, b){ return a.r - b.r || a.i - b.i; })
      .map(function(x){ return x.c; });
    if (!qList.length) { quickShut(); return; }
    var same = !fresh && was.q === t.q && at;
    qAt = 0;
    if (same) qList.forEach(function(c, i){ if (c.cmd === at.cmd) qAt = i; });
    bar.quick.innerHTML = qList.map(function(c, i){
      return '<div class="tk-qi" role="option" data-qi="' + i + '" aria-selected="' + (i === qAt ? 'true' : 'false') + '"><b>/'
        + esc(c.cmd) + '</b><span>' + esc(c.desc) + '</span></div>';
    }).join('');
    bar.quick.hidden = false;
    if (same) quickMark(); else bar.quick.scrollTop = 0;
  }
  function quickMark(){
    each(bar.quick, '.tk-qi', function(x){
      var on = x.getAttribute('data-qi') === String(qAt);
      x.setAttribute('aria-selected', on ? 'true' : 'false');
      if (on && x.scrollIntoView) x.scrollIntoView({block: 'nearest'});   /* 긴 목록 — 고른 줄을 보이게 */
    });
  }
  function quickPick(i){
    var c = qList[i], t = qTok;
    if (!c || !t) return;
    quickShut();
    if (locked()) return;
    var v = String(ta.value || ''), text = String(c.text || ''), at = t.s + text.length, e = t.e;
    /* 커서 뒤에 이어진 글자가 고른 이름의 나머지면 함께 바꾼다(「/gri|lling」, 「:」 뒤 이름도 — 「/brain|storming」).
       아니면, 그리고 「/」만 끼웠으면 사람이 쓴 글이니 둔다(「/|고쳐 줘」, 「/|code 봐줘」) */
    var rest = v.slice(e).split(/\s/)[0], word = (t.q + rest).toLowerCase(), cmd = String(c.cmd).toLowerCase();
    if (rest && t.q && (cmd.indexOf(word) === 0 || cmd.slice(cmd.indexOf(':') + 1).indexOf(word) === 0)) e += rest.length;
    if (/ $/.test(text) && v.charAt(e) === ' ') e++;                       /* 빈칸 둘이 되지 않게 */
    ta.value = v.slice(0, t.s) + text + v.slice(e);
    if (ta.focus) ta.focus();
    try { ta.setSelectionRange(at, at); } catch (x) { /* 고를 수 없는 칸 */ }
    draftText();
    barSync();
  }
  if (talk && ta && ta.addEventListener) {
    ta.addEventListener('input', function(){ quickSync(); barSync(); });
    if (bar.quick) {
      ta.addEventListener('keydown', function(e){
        if (!qList.length) return;
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          qAt = (qAt + (e.key === 'ArrowDown' ? 1 : qList.length - 1)) % qList.length;
          quickMark();
        } else if (e.key === 'Enter' && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.isComposing) {
          e.preventDefault(); quickPick(qAt);
        } else if (e.key === 'Escape') {
          e.preventDefault(); e.stopPropagation(); qOffAt = qTok ? qTok.s : -1; quickShut();
        }
      });
      /* 커서만 옮겨도(가로 화살표·Home·End·누름) 커서 앞 낱말을 다시 본다 */
      ta.addEventListener('keyup', function(e){
        if (/^(ArrowLeft|ArrowRight|Home|End)$/.test(e.key || '')) quickSync();
      });
      ta.addEventListener('click', function(){ quickSync(); });
      bar.quick.addEventListener('pointerdown', function(e){ e.preventDefault(); });   /* 글 칸 초점(자판)을 지킨다 */
      bar.quick.addEventListener('click', function(e){
        var it = e.target && e.target.closest ? e.target.closest('[data-qi]') : null;
        if (it) quickPick(parseInt(it.getAttribute('data-qi'), 10));
      });
    }
  }
  /* 조수 창 모드(이슈 #20243 작업 6) — 창 iframe 안 대화 면의 손잡이 셋: 글 칸 Esc 는 창 밖(본문 쪽)으로 초점을 돌리고
     (`blurOut`), 글 칸 초점은 폰 시트를 높은 높이로 올리고(`raise`, 판단 26), `/secretary` 밖 같은 출처 링크는 본문 쪽에서 연다
     (`follow`). 넘기는 주소에서는 `chrome`·`secwin` 질의를 뗀다 — 패널 스크립트(`web/panel.js`)가 잡기 단계에서 `chrome=0` 을
     이미 덧썼다. 부모에 `wdSecWin` 이 없으면(창 밖에서 연 문서) 아무것도 안 한다 */
  function secWin(){
    try { var p = win.parent; return p && p !== win && p.wdSecWin ? p.wdSecWin : null; } catch (x) { return null; }   /* 다른 출처 부모 */
  }
  /* 같은 출처 경로 링크 → 본문 쪽에서 열 주소(창 질의를 뗀다), 창 안에 둘 링크(`/secretary`·조각·다른 출처)는 null */
  function secFollow(h){
    var o = win.location && win.location.origin ? String(win.location.origin) : '';
    if (o && h.indexOf(o + '/') === 0) h = h.slice(o.length);
    if (h.charAt(0) !== '/' || h.charAt(1) === '/') return null;
    var hash = '', i = h.indexOf('#');
    if (i >= 0) { hash = h.slice(i); h = h.slice(0, i); }
    var qs = '', j = h.indexOf('?');
    if (j >= 0) { qs = h.slice(j + 1); h = h.slice(0, j); }
    var at = B && h.indexOf(B + '/') === 0 ? h.slice(B.length) : h;   /* 경로 접두 `B` 는 아래 조수 묶음 머리에 있다(같은 bind 안, 누를 때는 이미 섰다) */
    if (/^\/secretary(\/|$)/.test(at)) return null;
    qs = qs.split('&').filter(function(kv){ var k = kv.split('=')[0]; return kv && k !== 'chrome' && k !== 'secwin'; }).join('&');
    return h + (qs ? '?' + qs : '') + hash;
  }
  if (secwin && ta && ta.addEventListener) {
    ta.addEventListener('keydown', function(e){
      if (e.key !== 'Escape' || e.defaultPrevented || e.isComposing || e.keyCode === 229) return;   /* 「/」 목록 닫기가 먼저 먹었다, 조합 중 Esc(Safari 229)는 조합 몫 */
      if (relayOn) return;                             /* 넘어가기 확인 칸 동안 Esc 는 칸 닫기다(web/talkrelay.js, 판단 9) */
      var w = secWin();
      if (!w || !w.blurOut) return;
      e.preventDefault(); if (w.escOut) w.escOut(); else w.blurOut();
    });
    /* 글 칸을 누르면 폰 시트가 높이 오른다. 이 스크립트가 서기 전에 누른 글 칸은 초점을 이미 들고 있어 `focus` 가 다시 안 온다 — 설 때 한 번
       보고, 누를 때마다도 올린다(이슈 #20835). 안 그러면 자판 위에 납작하게 남는다 */
    var lift = function(){ var w = secWin(); if (w && w.raise) w.raise(); };
    ta.addEventListener('focus', lift);
    ta.addEventListener('click', lift);
    if (document.activeElement === ta) lift();
  }
  /* Esc 는 대화 흐름으로(이슈 #20252 판 4) — 글 칸에서도(쓰던 글은 그대로다 — 지우지 않는다), 화면의 다른 자리에서도 흐름 상자(`.sc-body`)에
     포커스를 준다. 흐름 상자에서는 PageUp·PageDown·Home·End 가 흐름을 굴리고(브라우저 몫 — 흐름 상자가 굴리는 상자다) ← 가 목록으로 간다
     (web/keys.js `talkBack`). 겹친 층(메뉴·결정 카드·찾기 판·뜬 칸)의 Esc 가 먼저다 — 층은 잡기 단계에서 받아 막으니 여기서는 막히지 않은
     것만 받는다. 글 칸은 칸 듣개로(앞의 「/」 목록 닫기·조수 창의 창 밖으로 뒤 — 막혔으면 비킨다, 넘어가기 확인 칸 동안은 칸 닫기 몫),
     그 밖은 창 거품 단계로(셸 키 바탕·키 층의 Esc 뒤) 받는다. 흐름 상자의 tabindex 는 처음 줄 때 단다 — 폰은 Esc 를 칠 일이 없어
     누름이 흐름 상자에 포커스를 주는 일이 생기지 않는다. 알림 판(web/noteover.js) 안의 대화 면은 둘 다 비킨다 — 판도 층이라 Esc 는 판이
     닫는다(종전 그대로, web/stageback.js `inOver`) */
  function inOver(){ var S = typeof window !== 'undefined' && window.wdStage; return !!(S && S.inOver && S.inOver()); }
  var FLOW_NAME = '대화 흐름';
  function flowFocus(){
    if (!body || typeof body.focus !== 'function') return false;
    if (!body.hasAttribute('tabindex')) body.setAttribute('tabindex', '-1');
    if (!body.hasAttribute('aria-label')) { body.setAttribute('role', 'region'); body.setAttribute('aria-label', FLOW_NAME); }
    body.focus({preventScroll: true});
    return document.activeElement === body;
  }
  if (talk && body && ta && ta.addEventListener) {
    ta.addEventListener('keydown', function(e){
      if (e.key !== 'Escape' || e.defaultPrevented || e.isComposing || e.keyCode === 229 || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
      if (relayOn || inOver()) return;
      e.preventDefault();
      flowFocus();
    });
  }
  if (talk && body && typeof window !== 'undefined' && window.addEventListener) {
    window.addEventListener('keydown', function(e){
      if (e.key !== 'Escape' || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.isComposing || root.isConnected === false) return;
      var a = document.activeElement, K0 = window._kb0;
      if (!K0 || a === body || (a && K0.isEdit(a)) || document.querySelector('dialog[open]') || inOver()) return;
      if (K0.takeEsc(e)) flowFocus();
    });
  }
  if (secwin && document.addEventListener) {
    document.addEventListener('click', function(e){
      if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      var a = e.target && e.target.closest ? e.target.closest('a[href]') : null, w = a ? secWin() : null;
      if (!w || !w.follow || a.getAttribute('target') || a.getAttribute('download') !== null) return;
      var to = secFollow(a.getAttribute('href') || '');
      if (to === null) {
        /* 창 안에 두는 `/secretary…` 이동은 바꿔 끼운다 — push 면 iframe 칸이 탭 기록에 쌓여 바깥 뒤로 가기가 창 속을 되돌리고,
           닫은 뒤(about:blank)에도 뒤로 가기가 감춘 창에 옛 대화를 실어 열람을 적는다(9-10 리뷰 M2). 조각(#)만 다른 링크는 그대로 */
        var x = null;
        try { x = new win.URL(a.href); } catch (_) { x = null; }
        var lo = win.location, at = x && x.origin === lo.origin ? x.pathname : '';
        if (B && at.indexOf(B + '/') === 0) at = at.slice(B.length);
        if (!/^\/secretary(\/|$)/.test(at) || (x.pathname === lo.pathname && x.search === lo.search)) return;
        e.preventDefault(); lo.replace(x.pathname + x.search + x.hash);
        return;
      }
      e.preventDefault(); w.follow(to);
    });
  }
  /* 뜬 것 닫기 — 바깥 누름(⋮ 메뉴·길게 누르기 메뉴·서랍)과 Esc(문서 잡기 단계 — 셸의 Esc 동작보다 먼저, 닫을 것이 있을 때만 먹는다).
     순서 바꾸기 동안(뿌리 `tk-dedit`)의 서랍은 건드리지 않는다 — 바깥 누름·Esc 는 `web/talkdrawer.js` 가 모드에서 나가는 데 쓴다 */
  if (talk && document.addEventListener) {
    document.addEventListener('pointerdown', function(e){
      var t = e.target;
      if (bar.menu && !bar.menu.hidden && !bar.menu.contains(t) && !inOpener(t)) menuSet(false);
      if (bar.lp && lpOpen && !bar.lp.contains(t) && !(btn && btn.contains(t)) && !(chev && chev.contains(t))) lpSet(false);
      if (bar.drawer && !bar.drawer.hidden && !has(root, 'tk-dedit') && !bar.drawer.contains(t) && !bar.plus.contains(t)
          && !(sheet && sheet.contains && sheet.contains(t))) drawerSet(false);
    }, true);
    document.addEventListener('keydown', function(e){
      if (e.key !== 'Escape' || e.defaultPrevented) return;        /* 겹친 층 Esc(이슈 #20292) — 앞 층이 받았으면 비킨다 */
      if (bar.menu && !bar.menu.hidden) menuSet(false, true);
      else if (bar.lp && lpOpen) { lpSet(false); if (btn && btn.focus) btn.focus(); }
      else if (bar.drawer && !bar.drawer.hidden && !has(root, 'tk-dedit')) { drawerSet(false); if (bar.plus.focus) bar.plus.focus(); }
      else return;
      e.preventDefault(); e.stopPropagation();
    }, true);
    /* Ctrl+S 는 대화 면 어디서나 임시저장이다 — 글 칸 밖(흐름을 누른 뒤 등)에서 누르면 브라우저의 「페이지 저장」이 떴다(사용성 시험
       답, 결정 20289.6). 글 칸 안은 위 글 칸 keydown 이 먼저 받아 막으니 여기선 막히지 않은 것만 받는다. 빈 글 칸이면 「보낼 글을 먼저
       쓴다」(판단 41) */
    document.addEventListener('keydown', function(e){
      if (e.defaultPrevented || !(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey) return;
      if (!(e.code ? e.code === 'KeyS' : (e.key === 's' || e.key === 'S'))) return;
      e.preventDefault();
      if (form && form.inert) return;                 /* 묻기 판이 작성 줄을 덮고 있다(이슈 #20628) — 안 보이는 글을 임시저장하지 않는다 */
      if (relayOn) { relayFocus(); return; }          /* 넘어가기 확인 칸 동안은 글 칸 Ctrl+S 와 같다(#20300 판단 7·9) */
      if (form && ta) schedSend('kept', '');
    });
  }
  /* 대화 ⋮ 메뉴가 쓰는 손(이슈 #20061, `web/talkmenu.js`) — 대화 면 뿌리에만. `post` 는 폼 토큰을 싣는 POST, `op` 는 받는 세션의
     조작(`…/sessionchat/<name>`), `kill` 은 있는 끄기 확인 칸(첫 초점 [취소]), `state` 는 메뉴가 판단할 지금 사실이다 — 판정
     (`kind`·`w`·`lost`), 신호 덧말(`sub` — 끄는 중·멈추는 중), 받는 세션, 받는 세션 칩의 회차 수(`round`), 조각 뿌리 사실(저장 옵션
     `opts`·띄우기 갈래 `relaunch`·그 회차가 뜰 다른 PC `relaunchPc`·세션 모델 `sm`·`se`·이슈에 산 세션 `ilive`), 바닥 모델 글(`head`), 도는 도구 이름(`tools`), 백그라운드
     작업 수(`bgN` — 작업 줄과 같은 수, 목록을 모르면 하위 작업만), 백그라운드 작업 중(`shell`), 안 읽은 글 수(`unread`) */
  function menuState(){
    var v = verdict || {}, d = frag ? frag.dataset : {};
    var rn = parseInt(whoN().replace(/[^0-9]/g, ''), 10);
    var slm = q1(subslot, '.sl-m'), kd = q1(midslot, '.sc-killdata'), unread = [];
    if (kd && typeof kd.getAttribute === 'function') { try { unread = JSON.parse(kd.getAttribute('data-unread') || '[]'); } catch (x) { unread = []; } }
    return {kind: v.kind || '', w: v.w || '', sub: (sig && sig.sub) || '', lost: !!v.lost, sid: sid(), round: isNaN(rn) ? 0 : rn,
            opts: d.opts || '', term: d.term === '1', plain: !!root.dataset.place, relaunch: d.relaunch || '', relaunchPc: d.relaunchPc || '', away: awayWhy, sm: d.sm || '', se: d.se || '', ilive: d.ilive === '1',
            head: slm ? String(slm.textContent || '').trim() : '',
            tools: ((sig && sig.tools) || []).map(function(t){ return t.name; }),
            bgN: bgCount(),
            shell: v.kind === 'shell', unread: unread && unread.length ? unread.length : 0,
            /* 새 세션으로 넘기는 중(이슈 #20300) — 조각 `data-fr` 의 단계가 진행 중이면 참. `turn` 은 지금 턴 시작(서버 시계 ms) */
            fr: frActive(d.fr), turn: sig && sig.turn ? sig.turn : null};
  }
  function frActive(v){
    var f = null;
    try { f = v ? JSON.parse(v) : null; } catch (x) { f = null; }
    return !!(f && f.st && f.st !== 'failed');
  }
  /* 내 글 오가기가 쓰는 손(이슈 #20071, `web/talkmine.js`) — `from` 은 앞 회차 커서(`s:<sid8>`)로 바꿔 곧바로 받고, `unfold` 는 배치
     세션을 편다(접지 않는다), `earlier` 는 그 세션의 잘린 앞부분 단추를 한 걸음 누른다(단추가 없으면 거짓), `pends` 는 보내는 중
     말풍선(`{mid, text, files[{name, img}]}`, 서버가 아직 mid 를 안 줬으면 빈 글), `composeHold` 는 폰 작성 줄을 잠시 숨기는 뿌리
     class `tk-hold`(순서 바꾸기도 쓴다), `toLine` 은 그 줄을 흐름 위 끝에서 `off` 아래에(맨 아래 붙들기를 푼다), `toEnd` 는 맨 아래 */
  function mineFrom(c){ if (!c) return; from = String(c); cursor(); }
  function mineUnfold(s){ if (!s || unfoldSids[s]) return; unfoldSids[s] = true; foldSync(); }
  function mineEarlier(s){
    var hit = null;
    each(logEl(), '[data-before]', function(b){ if (!hit && String(b.getAttribute('data-before') || '').indexOf(s + ':') === 0) hit = b; });
    return !!hit && earlier(hit);
  }
  function minePends(){
    return Object.keys(pends).map(Number).sort(function(a, b){ return a - b; }).map(function(n){
      var p = pends[n];
      return {mid: p.mid || '', text: p.text || '', files: p.kf.filter(function(f){ return /^d/.test(String(f.id)); }).map(function(f){ return {name: f.name || '', img: !!f.img}; })
        .concat(p.files.map(function(f){ return {name: f.name || '', img: isPic(f)}; }))};
    });
  }
  /* 고치기(이슈 #20289 판단 11) — 글 칸을 그 글로 채우고 돌아온 첨부를 칩으로(`kf`, 보낼 때 `fids`). 쓰던 글은 부르는 쪽이 먼저
     임시저장했다. 저장소에도 곧바로 둔다(새로 읽어도 돌아온다, 갈림길 8) */
  function composeFill(text, kf){
    if (!ta) return;
    filled = true;
    ta.value = String(text || '');
    kfids = (kf || []).slice(); swapMid = '';
    quickReset(); draw(); draftText(); widen(); relayDraw();
    unfolded = true; fold();
    try { ta.focus(); } catch (x) { /* 초점 못 줌 */ }
  }
  /* 보낸 글을 글 칸으로 돌려준다(이슈 #20705 — 취소와 다시 쓰기) — 쓰던 글 앞에 줄을 바꿔 붙이고, 돌아온 첨부(`kf` 이미 있는 파일, `fl` 아직
     안 올린 파일)도 쓰던 것 앞에 둔다. `swap` 은 있을 때만 바꾼다. 새로 읽은 직후에는 저장된 쓰던 파일이 되살아난 뒤에 한다 — 먼저
     그리면 아직 빈 `files` 가 저장된 파일을 지운다. `saved` 는 쓰던 글로 저장한 뒤에 부른다 */
  function onDraft(f){ if (draftDone) f(); else draftReady.then(f); }
  function composeBack(text, kf, swap, fl, saved){
    if (!ta) return;
    onDraft(function(){
      ta.value = win.WDSent.pure.join(text, ta.value);
      kf = kf || [];
      kfids = kf.concat(kfids.filter(function(x){ return !kf.some(function(y){ return y.id === x.id; }); }));
      files = (fl || []).concat(files);
      if (swap) swapMid = String(swap);
      unfolded = true;                                 /* 접힌 폼에 되돌려 숨기지 않는다 */
      quickReset(); draw(); draftText(); widen(); relayDraw(); fold();
      if (saved) saved();
    });
  }
  /* 글 칸에 초점 — `at` 글자 자리, 없으면 끝 */
  function composeFocus(at){
    if (!ta) return;
    onDraft(function(){
      var n = String(ta.value || '').length;
      try { ta.focus({preventScroll: true}); ta.setSelectionRange(at === undefined ? n : Math.min(at, n), at === undefined ? n : Math.min(at, n)); }
      catch (x) { /* 못 옮긴다 */ }
    });
  }
  function composeHold(on){ if (on) root.classList.add('tk-hold'); else root.classList.remove('tk-hold'); }

  /* ── 조수 대화(이슈 #20111 판 3) ─────────────────────────────────────────────────────────────────────────────────
     조수 판(`web/secretary.js` 의 `wdSec.state()` — 없거나 못 받았으면 null)을 읽어 서랍 줄·＋ 수·「대화 고르기」·폰 부제·글 칸 안내를 맞추고
     (`secSync`, 판이 올 때마다), 보내기 자리(`secBtn` — 폰의 빈 칸은 돌아가기, 보낸 직후 1초는 체크), 보내는 때 메뉴(`secAsk`), 말풍선의
     「임시 조수에게 보내기」·「조수에게 넘기기」·「부탁 접기」(`secAct`), 닫힌 임시 조수(`closedSet`·`closeMove`), 준 뒤 넘어가기
     (`givenSync`), 보는 동안 온 줄의 열람(`secSeen`)을 맡는다. 다른 이슈 대화에서는 서랍 「조수」 줄과 ＋ 의 볼 것 수만 한다 */
  var giveMids = {}, nTemps = 0, sentAt = 0, btnKey = '', btnLook = null, moved = false;
  /* 경로 접두(사외 길 포함) — 서버가 접두를 붙여 박은 흐름 주소(`data-flow`)에서 뗀다 */
  var B = String(root.dataset.flow || '').replace(/\/issues\/\d+\/talk\/flow$/, '');
  function secState(){ var S = win.wdSec; return S && S.state ? S.state() : null; }
  function secFull(){ var b = secState(); return !!(b && b.full); }
  function secAsk(){ return role === 'sec' && !!bar && !!bar.lp && !locked() && !closedNow && !!(verdict && verdict.turn); }
  function secPh(){
    if (!role || locked() || closedNow) return '';
    if (role === 'temp') return SEC_PH.temp;
    if (verdict && verdict.kind === 'gone') return SEC_PH.gone;
    return verdict && verdict.turn && secFull() ? SEC_PH.full : SEC_PH.sec;
  }
  /* 들어오기 전 화면(`wd.sec.from` — `wdSec.from()` 이 적는다) — 없거나 꼴이 아니면 null, 그때 갈 곳은 이슈 목록이다 */
  function secFrom(){
    var f = null;
    try { f = JSON.parse(win.sessionStorage.getItem(SEC_FROM) || 'null'); } catch (x) { f = null; }
    return f && typeof f.url === 'string' && f.url.charAt(0) === '/' && f.url.charAt(1) !== '/' ? f : null;
  }
  function backName(){ var f = secFrom(); return f && f.name ? String(f.name) : SEC_HOME; }
  function goTo(url, replace){
    var L = win.location, u = win.__off ? win.__off(url) : url;
    if (!L) return;
    if (replace && L.replace) L.replace(u); else L.href = u;
  }
  /* 돌아가기 — 쓰던 글은 대화마다 남으므로 묻지 않고 나간다(결정 59) */
  function secLeave(){ var f = secFrom(); goTo(f ? f.url : B + '/issues'); }
  function secPress(b){ var S = win.wdSec; if (S && S.press) S.press('drawer', b); else goTo(B + '/secretary'); }
  function secPick(b){ var S = win.wdSec; if (S && S.pick) S.pick(has(b, 'tk-srow') ? 'drawer' : 'click', b); else goTo(B + '/secretary'); }
  /* 폰 보내기 자리(결정 30·59) — 쓴 글(빈칸·줄바꿈만이면 빈 것)·파일이 있으면 보내기, 없으면 돌아가기, 보낸 직후 `SENT_MS` 는 체크. 데스크톱은 늘 보내기다 */
  function secMode(){
    /* 창 모드(이슈 #20243)는 늘 보내기 — 창 밑 화면이 그대로 있어 「← 이슈」 돌아가기가 할 일이 없고, 누르면 창 속이 그 화면으로 바뀐다 */
    if (secwin || !(phone && phone.matches) || locked() || closedNow || (ta && String(ta.value || '').trim()) || files.length || kfids.length) return 'send';
    return Date.now() - sentAt < SENT_MS ? 'sent' : 'back';
  }
  function secBtn(){
    if (!role || !bar || !btn || typeof btn.setAttribute !== 'function' || !btn.classList || !btn.classList.add) return;
    var m = secMode(), open = role === 'sec' && !!bar.lp && lpOpen, nm = backName(), menu = role === 'sec' && (open || secAsk());
    var k = [m, open, nm, menu].join('|');
    if (k === btnKey) return;
    btnKey = k;
    if (!btnLook) btnLook = {tip: btn.getAttribute('data-tip'), title: btn.getAttribute('title'), aria: btn.getAttribute('aria-label')};
    var t = m === 'back' ? SEC_BACK + nm : m === 'sent' ? SEC_SENT : null;
    [['data-tip', btnLook.tip], ['title', btnLook.title], ['aria-label', btnLook.aria]].forEach(function(a){
      var v = t === null ? a[1] : a[0] === 'aria-label' || a[1] !== null ? t : null;
      if (v === null || v === undefined) btn.removeAttribute(a[0]); else btn.setAttribute(a[0], v);
    });
    if (m === 'back') btn.classList.add('tk-bkbtn'); else btn.classList.remove('tk-bkbtn');
    if (m === 'sent') btn.classList.add('tk-sentbtn'); else btn.classList.remove('tk-sentbtn');
    if (menu && m === 'send') { btn.setAttribute('aria-haspopup', 'menu'); btn.setAttribute('aria-expanded', open ? 'true' : 'false'); }
    else { btn.removeAttribute('aria-haspopup'); btn.removeAttribute('aria-expanded'); }
    btn.innerHTML = m === 'back' ? icon('arrow_back') + ' <span class="sc-lab">' + esc(nm) + '</span>'
      : m === 'sent' ? icon('check')
      : icon('send') + ' <span class="sc-lab">보내기</span>' + (open ? '<i class="tk-up" aria-hidden="true">' + icon('expand_less') + '</i>' : '');
  }
  /* 판 → 서랍 줄·＋ 수·고르기 손잡이·갈 곳 이름·부제·안내 */
  function secSay(b){
    if (!b) return {k: '', n: 0, t: SEC_UNKNOWN};
    if (b.see > 0) return {k: 'see', n: b.see, t: SEC_SEE + b.see};
    if (!b.sec) return {k: '', n: 0, t: SEC_NOT_YET};
    return {k: b.busy ? 'busy' : '', n: 0, t: b.sec.word || SEC_UNKNOWN};
  }
  var plusAria = null;
  function secSync(){
    if (!talk || !bar || root.isConnected === false) return;     /* 문서에서 떨어진 뿌리(갈아 끼운 면)는 칠하지 않는다 */
    var b = secState(), v = secSay(b);
    nTemps = b && b.temps ? b.temps.length : 0;
    if (!role) {
      var r = q1(q1(bar.drawer, '.tk-srow'), '.r'), c = q1(bar.plus, '.tk-pcnt'), n = v.k === 'see' ? v.n : 0;
      if (r) {
        var h = (v.k === 'busy' ? '<i class="mk ok" aria-hidden="true"></i>' : '') + esc(v.t);
        if (r.wdH !== h) { r.wdH = h; r.innerHTML = h; r.className = 'r' + (v.k === 'see' ? ' hot' : v.k === 'busy' ? ' ok' : ''); }
      }
      if (c) { c.hidden = !n; setText(c, n ? (n > 99 ? '99+' : String(n)) : ''); }
      if (bar.plus && bar.plus.setAttribute) {
        if (plusAria === null) plusAria = bar.plus.getAttribute('aria-label') || '';
        var al = plusAria + (n && b && b.name ? ', ' + b.name + ' ' + v.t : '');
        if (bar.plus.getAttribute('aria-label') !== al) bar.plus.setAttribute('aria-label', al);
      }
    } else {
      var nm = backName();
      [q1(bar.drawer, '.pk1'), q1(root, '.tk-secpick')].forEach(function(x){ if (x) x.hidden = !nTemps; });
      [q1(bar.drawer, '.tk-bkn'), q1(q1(root, '.tk-closed'), '.tk-bkn')].forEach(function(x){ setText(x, nm); });
      var lv = q1(bar.drawer, '[data-act=sec-leave]'), cb = q1(root, '.tk-cback');      /* 머리 뒤로 단추의 이름은 web/secretary.js 가 칠한다 */
      if (lv && lv.setAttribute) lv.setAttribute('aria-label', SEC_BACK + nm + ', ' + SEC_KEEP);
      if (cb && cb.setAttribute) cb.setAttribute('aria-label', SEC_BACK + nm);
    }
    barSync();
    ph();
  }
  /* 임시 조수 끝줄(결정 36) — 일하는 중이 아니면 상태 글과 「부탁 접기」, 상태 모름은 단추만 */
  function tempSync(){
    var box = role === 'temp' ? q1(root, '.tk-tfold') : null;
    if (!box) return;
    var w = closedNow ? '' : foldWord(verdict);
    if (box.hidden !== !w) box.hidden = !w;
    ['idle', 'wait', 'gone'].forEach(function(k){ var t = q1(box, '[data-w=' + k + ']'); if (t && t.hidden !== (k !== w)) t.hidden = k !== w; });
  }
  /* 말풍선·끝줄 조작 — `POST <접두>/secretary/<이 이슈>/<give|pass|fold>`. 한 번에 하나, 답이 올 때까지 단추를 닫는다. 받은 답은
     다른 조작과 같은 가름(`settled`)이고 조수 판을 곧바로 다시 묻는다 */
  function secAct(a, b){
    var mid = b && b.getAttribute ? b.getAttribute('data-mid') || '' : '';
    if (opBusy || (a !== 'fold' && !/^[\w-]+$/.test(mid))) return;
    opBusy = true;
    if (b) b.disabled = true;
    var label = String((b && b.textContent) || a).replace(/^[a-z_]+/, '');     /* 앞 아이콘 이름을 뗀 단추 이름 */
    post(B + '/secretary/' + iid + '/' + a, a === 'fold' ? {} : {mid: mid}).then(function(res){
      opBusy = false;
      if (b) b.disabled = false;
      settled(label, res);
      if (win.wdSec && win.wdSec.ask) win.wdSec.ask();
    });
  }
  /* 점 셋의 「임시 조수에게 보내기」 — 결과는 부른 쪽이 그 글의 줄에 말한다. 뜨면 그 대화로 간다(`givenSync`) */
  function secGive(mid){
    return post(B + '/secretary/' + iid + '/give', {mid: mid}).then(function(res){
      if (res.status === 200 && res.j && res.j.mid) giveMids[String(res.j.mid)] = 1;
      if (win.wdSec && win.wdSec.ask) win.wdSec.ask();
      return res;
    });
  }
  /* 본 때(시안 7절) — 그 대화가 앞에 보이는 동안이다. 가려진 창과 셸의 뒤 칸(`data-fresh-hold`, web/desk.js)은 본 것이 아니다 */
  function seenOk(){
    var vs = document.visibilityState, de = document.documentElement, bd = document.body;
    if (vs ? vs !== 'visible' : document.hidden) return false;
    return !(bd && bd.classList && bd.classList.contains('slot') && de && de.hasAttribute && de.hasAttribute('data-fresh-hold'));
  }
  function secSeen(){
    post(B + '/secretary/' + iid + '/seen', {}).then(function(){ if (win.wdSec && win.wdSec.ask) win.wdSec.ask(); });
  }
  /* 준 뒤(결정 31) — 이 기기에서 임시 조수에게 준 글이 `given` 이 되는 순간, 조수 대화가 앞에 보이고 글 칸이 비었으면 그 대화로
     넘어간다(방문 기록을 쌓지 않는다, 결정 14). 아니면 「임시 조수에게 줌」 줄만 남는다 */
  function givenSync(){
    var g = role === 'sec' && frag ? String(frag.dataset.given || '') : '';
    if (!g) return;
    g.split(' ').forEach(function(x){
      var i = x.lastIndexOf(':'), mid = x.slice(0, i), child = x.slice(i + 1);
      if (!giveMids[mid] || !/^\d+$/.test(child)) return;
      delete giveMids[mid];
      if (!moved && seenOk() && !String(ta.value || '').trim() && !files.length && !kfids.length) { moved = true; goTo(B + '/secretary/' + child, true); }
    });
  }
  /* 닫힌 임시 조수(결정 35) — 글 칸 자리에 끝난 대화 한 줄(서버가 그린 `.tk-closed`)이 서고, 쓰던 글과 사진은 조수의 초안으로 옮긴다.
     저절로 보내지 않는다 */
  function closedSet(on){
    if (role !== 'temp' || !form) return;
    if (on) { ta.disabled = true; btn.hidden = true; }
    if (on === closedNow) return;
    closedNow = on;
    if (root.classList && root.classList.add) { if (on) root.classList.add('tk-closedon'); else root.classList.remove('tk-closedon'); }
    var cp = q1(root, '.tk-closed');
    if (cp) cp.hidden = !on;
    if (on) { lpSet(false); closeMove(); }
    tempSync();
  }
  /* 쓰던 글(과 `extra` — 409 로 돌아온 보낸 글)을 조수 글 칸의 초안으로 — 글은 `talk:draft:<조수>`(기기 저장소, #20252), 사진은 IndexedDB
     `draft` 의 조수 번호 열쇠. 옮길 것이 없으면 아무것도 안 한다 */
  function closeMove(extra){
    if (role !== 'temp' || !secN || !ta) return;
    if (sync && sync.live()) { closeSync(); return; }
    /* 이 창에서 고친 것이 없으면 저장소 글이 정본이다(이슈 #20252 리뷰) — 같은 대화를 연 창이 둘이면 둘 다 닫힘을 받는데, 먼저 옮긴 창이
       저장소를 비웠으면 뒤 창은 옮길 글이 없다(조수 초안에 같은 글이 두 번 붙지 않게). 보내는 중인 글·409 로 돌아온 글은 여기서 빼고
       `extra` 로만 센다 */
    var cur = String(ta.value || ''), own = cur;
    if (cur === dsync) {
      own = dget(DRAFT);
      if (dsent.indexOf(own) >= 0 || (extra && own === String(extra.text || ''))) own = '';
    }
    var t = own, fl = files.slice();
    if (extra) { t = [extra.text || '', t].filter(function(s){ return s.trim(); }).join('\n'); fl = (extra.files || []).concat(fl); }
    /* 잇기가 도중에 꺼졌다(이슈 #20783) — 올라간 첨부도 원본이 여기 있으면 파일로 옮기고, 없으면 이 대화에 남기고 센다 */
    if (sync) {
      fl = blobBack(kfids, kfids.map(function(x){ return String(x.id); })).concat(fl);
      kfids = (extra && extra.kf || []).concat(kfids).filter(function(x){ return !blobs[x.id]; });
      if (kfids.length && !fl.length) keepSay(kfids.length);
    }
    if (!t.trim() && !fl.length) {
      if (cur) { ta.value = ''; dsync = ''; swapMid = ''; quickReset(); widen(); }        /* 다른 창이 이미 옮겼다 — 이 창 칸도 비운다 */
      return;
    }
    ta.value = ''; files = []; swapMid = '';
    quickReset();
    draw();
    ddel(DRAFT); dsync = '';
    if (sync && kfids.length) draftText();
    widen();
    textOver(t);
    filesOver(fl, sync ? kfids.length : 0);
  }
  /* 관제소의 초안이 함께 옮겨지는 대화(이슈 #20783) — 글과 올라간 첨부는 관제소가 한 번에 옮긴다. 닫힘은 연 기기마다 받지만 둘째는 옮길 것이 없다.
     아직 안 올린 파일은 이 기기에만 있으니 전처럼 기기 저장소로 옮긴다 */
  var closing = false, closeMore = false;
  function closeSync(){
    if (closing) { closeMore = true; return; }
    closing = true;
    draftReady.then(function(){
      var fl = files;
      if (fl.length) { files = []; draw(); filesOver(fl, 0); }
      return sync.flush();
    }).then(function(){ return closeAsk(0); }).then(function(){
      closing = false;
      if (closeMore) { closeMore = false; closeSync(); }
    });
  }
  function closeAsk(n){
    var t = String(ta.value || '');
    if (!t.trim() && !kfids.length) return null;       /* 다른 기기가 이미 옮겼다 */
    return post(String(root.dataset.flow || '').replace(/\/talk\/flow$/, '/talk/draft/move'), {to: secN, rev: (sync.mark() || {r: 0}).r, text: t}).then(function(res){
      var j = res.j || {}, wait = !res.status || res.status >= 500 || j.busy, kept;
      if (wait && n < 2) return new Promise(function(ok){ setTimeout(ok, 2000 * (n + 1)); }).then(function(){ return closeAsk(n + 1); });
      if (res.status !== 200 || !j.ok) { closeHere(); return null; }
      kept = j.kept && !sync.secret();                 /* 규칙을 못 읽었거나 합쳐서만 걸렸다 — 글이 관제소의 이 대화에 그대로 있다 */
      if ((j.held && !kept) || (j.none && sync.dirty())) textOver(t);      /* 관제소가 못 보았거나 안 받은 글이다 */
      if (!kept) { ta.value = ''; swapMid = ''; quickReset(); widen(); draftText(); }
      if (kept || (j.left && j.left.length)) keepSay(j.left ? j.left.length : 0, kept);
      sync.pull();
      return null;
    });
  }
  /* 관제소가 못 옮긴다 — 글과 원본이 있는 첨부는 기기 저장소로 옮기고, 원본이 없는 첨부는 이 대화에 남긴다 */
  function closeHere(){
    var up = kfids.filter(function(x){ return blobs[x.id]; }), fl = up.map(function(x){ return blobs[x.id].f; }), t = String(ta.value || '');
    textOver(t);
    ta.value = ''; swapMid = ''; kfids = kfids.filter(function(x){ return up.indexOf(x) < 0; });
    quickReset(); draw(); draftText(); widen();
    if (fl.length) filesOver(fl, kfids.length); else if (kfids.length) keepSay(kfids.length);
  }
  function textOver(t){
    if (!t.trim()) return;
    var key = DRAFT_PFX + secN;
    dset(key, draftJoin(dget(key), t));
  }
  /* 파일을 조수의 IndexedDB 칸으로 — `more` 는 이미 이 대화에 남은 첨부 수 */
  function filesOver(fl, more){
    if (!fl.length) return;
    if (!win.indexedDB) { files = fl; draw(); keepSay(fl.length + more); return; }     /* 옮길 곳이 없다 — 이 대화에 남는다 */
    idb('readwrite', function(st){
      var q = st.get(secN);
      q.onsuccess = function(){
        var cur = Array.isArray(q.result) ? q.result : [], n = draftTake(cur.length, fl.length), keep = fl.slice(n);
        if (n) st.put(cur.concat(fl.slice(0, n)), secN);
        if (keep.length) st.put(keep, iid);
        keepSay(keep.length + more);
      };
    });
  }
  function keepSay(n, text){
    var p = q1(root, '.tk-ckeep');
    if (!p) return;
    p.hidden = !n && !text;
    if (text) p.textContent = '쓰던 글은 이 대화에 있다';
    else if (n) p.textContent = String(p.getAttribute('data-t') || '').replace('{n}', n);
  }
  /* 조수 판 받기 — 이 스크립트는 대화 면 본문에 인라인이라 셸 번들(`web/secretary.js`)보다 먼저 돈다. `wdSec` 이 아직 없으면 그것이
     실리며 내는 `wd:sec`(문서를 다 읽은 때도 한 번 더 본다)에 묶는다 */
  var secHooked = false;
  function secHook(){
    if (secHooked || !talk || !win.wdSec || !win.wdSec.on) return;
    secHooked = true;
    win.wdSec.on(secSync);
    secSync();
  }
  secHook();
  if (talk && !secHooked) {
    if (win.addEventListener) win.addEventListener('wd:sec', secHook);
    if (document.addEventListener) document.addEventListener('DOMContentLoaded', secHook);
  }
  /* 열 때 초점(결정 15) — 데스크톱은 글 칸, 폰은 자판을 띄우지 않는다 */
  if (role && ta && ta.focus && !(phone && phone.matches)) { try { ta.focus({preventScroll: true}); } catch (x) { /* 못 옮긴다 */ } }

  if (talk) root.scApi = {post: post, op: function(name, data){ return op(name, data); }, refresh: refresh,
                          kill: function(){ openConfirm({}); }, state: menuState,
                          from: mineFrom, unfold: mineUnfold, earlier: mineEarlier, pends: minePends, composeHold: composeHold,
                          toLine: function(el, off){ return toLine(el, off); }, toEnd: function(){ toEnd(true); }, body: body,
                          /* 흐름 끝의 내 글과 답(이슈 #20883, `web/talkpair.js`) — `below` 는 지금 자리 아래에 글이 n 개 있다고 「새 줄」 칩으로 말한다, `shown` 은
                             이 대화가 사람 앞에 보이나 */
                          below: function(n){ quiet(); if (n > 0) follow({gap: Infinity, seen: false}, n); }, shown: seenOk,
                          /* 집중 보기(이슈 #20741, `web/talkfocus.js`) — 켤 때 {dot, look}, 풀 때 null. `atEnd` 는 맨 아래로 치는 자리인가, `refit` 은
                             뿌리 높이를 지금 창에 맞추기(resize 를 기다리지 않는다 — 맨 아래였으면 맨 아래로), `flow` 는 흐름 상자에 초점, `write` 는 지금 쓸 수 있는 글 칸 */
                          focus: function(o){ foc = o; look(); }, sway: function(el){ swayEl = el; },
                          /* 통화 줄의 기다리는 칸이 점을 맡긴다 — `k` 는 go·still·open, 칸이 비키면 null */
                          mark: function(el, k){ callDot = el ? {el: el, k: k} : null; if (verdict) marks(verdict); },
                          atEnd: function(){ return low(view()); }, standing: standing, stand: function(){ var v = view(); stand = v && v.gap <= SC_BOTTOM_PX ? body.scrollTop : null; }, refit: function(end){ size(); if (end) toEnd(true); else stick = false; }, flow: flowFocus, busy: function(){ return relayOn || !!(confirmslot && confirmslot.firstChild); },
                          write: function(){ return ta && !ta.disabled && !ta.readOnly && !closedNow ? ta : null; },
                          /* 여기서 묻기 판(이슈 #20628) — 열릴 때 {key, moved}, 굴린 자리를 되돌린 뒤 null */
                          reading: read,
                          /* 보내기 전 글(이슈 #20289, `web/talksched.js`) — 글 칸 사실, 글 칸 채우기(고치기), 쓰던 글 임시저장 */
                          compose: function(){ return {text: String(ta ? ta.value || '' : ''), n: files.length + kfids.length}; },
                          /* 받아쓴 글을 쓰던 글 뒤에 줄을 바꿔 붙인다(이슈 #20347, `web/talkrec.js`) — 저장된 쓰던 글이 되살아난 뒤에. 첨부는 그대로 둔다 */
                          append: function(t){
                            if (ta) onDraft(function(){ ta.value = win.WDSent.pure.join(ta.value, t); unfolded = true; quickReset(); draw(); draftText(); widen(); relayDraw(); fold(); });
                          },
                          fill: composeFill, keepCompose: function(){ return schedSend('kept', ''); },
                          ready: function(){ return draftReady; },
                          /* 새 세션으로 넘어가기(이슈 #20300, `web/talkrelay.js`) — 확인 칸 자리(끄기 확인 칸과 같은 자리), 작성 줄 접기 다시 재기,
                             확인 칸이 섰다·걷혔다(`relayConfirm(on, 안내)`), 보낼 글 셋(글·고른 파일·고친 글 첨부), 보낸 것만 걷기 */
                          confirmSlot: function(){ return confirmslot; }, fold: fold, relayConfirm: relayConfirm,
                          parts: function(){ return {text: String(ta ? ta.value || '' : ''), files: files.slice(), kf: kfids.slice(), swap: swapMid}; },
                          clearSent: sentClear,
                          /* 넘어가기 폼에 초안의 표를 싣기와 안 됐을 때(이슈 #20783) — 됐으면 `clearSent` 가 끝낸다 */
                          press: pressed, unsent: unsent,
                          /* 다른 기기에만 있는 첨부를 두고 보내려는가 — 참이면 한 줄이 섰으니 보내지 않는다 */
                          hasty: function(){ return !!sync && sync.hasty(); },
                          /* 글 칸의 글을 내보내는 동안 다른 길을 막는다 — 참이면 잡고(이미 잡혔으면 거짓) 거짓이면 놓는다(이슈 #20705) */
                          lock: function(on){ return composeLock(on ? 'other' : ''); },
                          /* 올리는 중·못 간 말풍선의 조작(이슈 #20705) — (번호, `undo`·`again`·`resend`) */
                          pend: pendAct};
  /* 내 말풍선 옆 그림(이슈 #20705, `web/sentact.js`) — 첫 조각(`load`) 앞에 묶어 남은 초가 첫 그림부터 선다 */
  if (talk && form && win.WDSent && typeof root.dispatchEvent === 'function')
    win.WDSent.bind(root, {post: post, op: op, url: function(k){ return base() + '/' + k; }, body: body, iid: iid, sid: sid, ta: ta,
                           now: function(){ return conn().t; }, hold: function(){ return sig && sig.hold || 0; }, 
                           /* 폭이 좁아도 마우스를 쓰는 창(조수 창 320px)은 자판이 있다 — `phone` 으로 가르면 취소한 뒤 초점을 잃는다 */
                           touch: function(){ return !!(win.matchMedia && win.matchMedia('(pointer:coarse)').matches); },
                           /* 도장을 비우고 받는다 — 304 면 기다리지 않고 그려 둔 줄이 서버의 줄인 척 남는다 */
                           refresh: function(){ stamp = ''; refresh(); },
                           compose: root.scApi.compose, fill: composeBack, owed: owedAll, owe: owedSet, focus: composeFocus, kill: function(){ openConfirm({}); },
                           pend: pendAct, unpend: pendOff, give: secGive,
                           dests: toDests, sendOn: toSend, parts: root.scApi.parts, clearSent: sentClear, line: say,
                           lock: function(on){ return composeLock(on ? 'move' : ''); },
                           raise: function(){ var w = secWin(); if (w && w.raise) w.raise(); }});
  secSync();
  look();

  /* 탭이 숨으면 주기와 시간 제한을 멈추고 기다리는 요청을 끊는다(기다리지 않는 요청은 곧 오니 둔다). 다시 보이면 기다리지 않는
     요청으로 곧바로 받는다(`comeBack`) — 앞 도장으로 기다리면 그새 바뀐 것이 없을 때 20초 뒤에야 답이 와 떠날 때의 상태가 그동안
     선다. 첫 응답까지는 떠날 때의 글과 초를 세워 두고 1초가 넘으면 「불러오는 중」, 5초가 넘으면 끊김이다 */
  function onVis(){
    var at = BUSY.still(conn());
    if (document.hidden) {
      clearTimeout(timer); clearTimeout(limT); clearTimeout(retT);
      awayT = at; ret = null;
      if (ctl && waiting) { seq++; cut(); pending = false; }
      look();
      return;
    }
    comeBack(awayT === null ? at : awayT);
  }
  function comeBack(t){
    ret = {at: Date.now(), t: t};
    awayT = null; resting = false;
    since = ret.at - NET.ask;                          /* 숨은 동안은 세지 않는다 — 돌아온 때부터 5초(`NET.lost` 까지)를 준다 */
    load();
    retT = setTimeout(tick, NET.load);
    tick();
  }
  document.addEventListener('visibilitychange', onVis);
  load();
}

/* 값(var)이 다 선 뒤에 묶는다 — 위의 상수가 묶기 전에 서야 한다 */
bind(document.getElementById('sessionchat'));
})();
