/* 화면 보내기 창(이슈 #20110, 판단표 specs/2026-12-08-screen-send-20110-mockups/decisions.md) — 지금 화면을 찍고(web/bake.js `wdBake`) 요청 글을
   받아 기술지원 세션·지금 보는 이슈의 세션·새 이슈 가운데 한 곳으로 보낸다. 팀원의 창은 관제소 담당자(`keeper`)가 먼저다 — 담당자에게 맡긴 팀
   이슈가 되고, 누구에게 갈지는 서버가 정한다(`newissue._to_keeper`). 보낼 곳은 `GET /screensend/dests`, 보내는 길은 있던 것 그대로다.
     window.wdScreenSend      {open(btn?), press(), close(), isOpen(), busy(), shooting(), hold(), kept()} — btn 은 누른 단추(도는 아이콘, 닫은 뒤 돌아갈 자리). busy 는 찍는 중·보내는 중,
                              shooting 은 찍는 중만. press 는 키와 셸의 빠른 액션이 부르는 문. hold 는 「지금 이 문서를 다시 읽거나 걷으면 안 된다」,
                              kept 는 「이 칸을 닫으면 잃는 글이 있다」
     window.wdScreenSendPure  DOM 없는 조각(tests/test_screensend_js.py 가 node 로 잰다)
   화면에 서는 뿌리는 셋이다 — `.ss`(막과 창), `.ss-view`(크게 보기), `.ss-toast`(알림). 셋 다 `wdBake` 가 그림에서 뺀다.
   지금 화면의 주소(접두를 뗀 앱 경로)·머리 제목·이슈 번호는 화면 마킹이 읽는 것과 같다(`wdMark.where`, web/mark.js — 크롬 화면에는 늘 함께 실린다).
   한 창 여러 칸(#20088)의 칸 안이면(`SLOT`) 그 칸을 찍고 창도 그 칸에 선다. 쓰던 글은 칸마다 따로다(탭에 적는 이름에 칸 번호가 붙고 셸이 칸을 닫을 때 지운다).
   기기에는 여벌을 하나 둔다(`spare`) — 셸 창이 닫히면 다음에 여는 빈 창이 받는다(`take`).
   칸이 뒤에 있는 동안은(`D.hidden`) 초점을 안 옮긴다 — 앞 칸에서 치던 글이 이리로 온다. 알림의 10초도 앞에 선 때부터 센다.
   지키는 것
     · 답을 못 받으면 저절로 다시 보내지 않는다. 서버에 이미 담긴 글(`S.kept`)은 새로 보내지 않고 그 글을 이어 보낸다.
     · 글 칸은 한 번 만들고 다시 만들지 않는다 — 쓰는 동안 목록이 와도 한글 조합과 커서가 안 깨진다. 나머지 자리는 `put` 이 바뀐 것만 갈아 끼운다.
     · 사람 글과 서버 글은 `esc` 를 거친다.
     · 폰의 기록 칸은 열린 층 수(창·보낼 곳 목록·크게 보기)와 늘 같다(`sync`). 뒤로 가기 한 번이 맨 위 층 하나를 닫는다. 층마다 손이 닿은 때
       쌓는다 — 뒤로 간 자리에서 다시 쌓으면 손이 안 닿은 칸이라 크롬이 다음 뒤로 가기에 건너뛰고 쪽을 떠난다. */
(function(){
  'use strict';
  var W = window, HEAD = '[화면 보내기]', MAX = 7000, PATH_MAX = 700;
  /* 손맛 값(판단표 10절)은 공용 손맛 모듈 `esqFeel.K`(web/feel.js — 모든 문서 머리에 동기로 실린다) 한 곳이다(이슈 #20186) — 찍기 시한
     `shot`·알림 머무는 10초 `undo`·진동 `buzz`·둘째 누름 막이 `again`·끌어 닫기 문턱 `close`·튕김 `flingV`/`flingMin`. 부를 때 읽는다 */
  function K(){ return W.esqFeel.K; }
  /* 관제소 저장소를 모르면 새 이슈는 「안 정함」이다 — 발사 자리가 사람 앞 띄우기를 거절하므로(이슈 #20179 판 2) 만들기만 한다.
     목록을 못 읽은 목록(`guess`)은 저장소를 모를 뿐이라 종전대로 띄우기를 청하고 서버가 정한다(등록 기본 태그) — 못 정하면 서버가 띄우기를
     거절하고 창은 「만들었지만 세션을 못 띄웠다」와 그 까닭을 말한다 */
  var UNDECIDED = '안 정함 — 띄우기 전에 저장소를 고른다', GUESS = '목록을 못 읽어 모른다 — 관제소가 정한다';
  function launches(list){ return !!(list && (list.repo || list.guess)); }

  /* ── DOM 없는 조각 ── */
  function iidOf(key){ var m = /^(?:field|here):(\d+)$/.exec(key || ''); return m ? +m[1] : 0; }
  function rowOf(list, key){
    var n = iidOf(key);
    if (!list || !n) return null;
    if (key.indexOf('here:') === 0) return list.here && list.here.iid === n ? list.here : null;
    return (list.fields || []).filter(function(f){ return f.iid === n; })[0] || null;
  }
  function has(list, key){ return key === 'new' || (key === 'keeper' ? !!(list && list.keeper) : !!rowOf(list, key)); }
  /* 보내는 글의 틀(7절). 새 이슈와 담당자에게 가는 이슈는 첫 줄이 제목이라 글머리가 없다. `file` 은 담당자에게 가는 그림의 이름 —
     받는 쪽이 그림이 올 것을 알아야 「아직 안 왔다」와 「그림 없이 보냈다」를 가른다 */
  function bodyText(o){
    var pic = o.pic === 'dropped' ? '그림 없음(사람이 뺐다)' : o.pic === 'failed' ? '그림 없음(찍지 못했다)'
      : o.masked ? '그림에서 입력칸 ' + o.masked + '곳의 값을 가렸다' : '';
    return (o.kind === 'issue' ? '' : HEAD + ' ') + String(o.text || '').trim() + '\n\n화면: ' + String(o.path || '').slice(0, PATH_MAX)
      + (o.title ? ' (' + o.title + ')' : '') + ' · ' + o.w + '×' + o.h + '\n자리: (화면 전체)' + (pic ? '\n' + pic : '')
      + (o.file ? '\n그림: ' + o.file : '');
  }
  /* 쓰던 글의 보낼 곳이 아직 있으면 그것, 아니면 서버가 정한 기본값. 지금 보는 이슈(`here`)는 화면을 옮기면 다른 이슈라 안 이어받는다 */
  function pickDest(list, draft){
    var k = draft && draft.dest;
    return k && k.indexOf('here:') !== 0 && has(list, k) ? k : list.default || null;
  }
  /* 보낼 곳 한 줄의 글. `start` 는 「세션 바로 띄우기」(이슈 #20485, 안 주면 켬) — 단추 말은 새 이슈 화면(`newissue.py`)과 같다 */
  function labels(list, key, start){
    if (key === 'keeper') return list.keeper ? {kind: 'keeper', iid: 0, name: '관제소 담당자 ' + list.keeper, tail: '팀 이슈로 만들어 넘긴다', send: '담당자에게 보내기', team: true} : null;
    var go = launches(list) && start !== false;
    if (key === 'new') return {kind: 'new', iid: 0, name: '새 이슈', team: list.new_team === null ? null : !!list.new_team,
                               tail: launches(list) ? (list.keeper ? '내 콘솔에 ' : list.repo ? list.repo + ' 저장소에 ' : '') + (go ? '만들고 바로 띄운다' : '만들기만 한다') : '만들기만 한다 · ' + UNDECIDED,
                               send: go ? '담고 세션 시작' : '담기만'};
    var r = rowOf(list, key);
    if (!r) return null;
    var o = {iid: r.iid, send: '#' + r.iid + ' 세션에 보내기', team: !!r.team};
    if (key.indexOf('here:') === 0) { o.kind = 'here'; o.name = '#' + r.iid + ' 세션'; o.tail = r.title; return o; }
    var said = r.last ? r.last + (r.quote ? ' 「' + r.quote + '」' : '') : '아직 보낸 글 없음';
    /* 조수(이슈 #20111 결정 56) — 이름은 서버가 준 것(`secretary_ledger.NAME`), 조사는 받침 없는 이름에 맞췄다 */
    if (r.sec) { o.kind = 'sec'; o.name = r.name; o.tail = ['#' + r.iid, said].join(' · '); o.send = r.name + '에게 보내기'; return o; }
    o.kind = 'field'; o.name = r.name + ' #' + r.iid;
    o.tail = [r.repo, said].filter(Boolean).join(' · ');
    return o;
  }
  /* 못 보낸 까닭(8절) → 창이 하는 말과 다음에 할 일. `body` 는 JSON 답(JSON 이 아니면 null), `net` 은 답을 못 받음, `pic` 은 그림을 실었나,
     `kept` 는 이미 서버에 담긴 것({iid, mid} 대화 글 · {iid} 이슈), `bare` 는 새 이슈를 띄우지 않고 만들기만 하는 길(「안 정함」, 「세션 바로 띄우기」를 끔)이다.
     `main` 이 null 이면 주 단추는 보내기 그대로다 */
  function errorOf(a){
    var b = a.body || {}, k = a.kept || null, neu = a.dest === 'new', keep = a.dest === 'keeper', again = ['다시 보내기', 'send'];
    var what = a.pic === false ? '글은' : '글과 그림은', at = k && (k.mid ? ['대화 열기', 'talk'] : ['이슈 열기', 'issue']);
    function out(code, title, text, main, side, lock, why){ text += why ? ' 까닭: ' + why : ''; return {code: code, title: title, text: text, main: main, side: side || null, lock: !!(lock || k)}; }
    if (a.empty) return out('empty', '요청이 비었다', '무엇을 고치면 좋을지 한 줄 적는다.', null);
    var gone = a.status === 500 && b.mid && b.state !== 'failed';      /* 세션에는 갔는데 기록을 못 남겼다 — 서버도 둘째를 못 거른다 */
    var unsure = keep && a.status === 500;                             /* 팀 서버가 이슈를 만든 뒤 콘솔이 못 적었을 수 있다 */
    var lost = a.net || gone || unsure || (!a.body && (a.status < 400 || (a.status >= 500 && a.status !== 503)));      /* 까닭을 적은 답이 아니다 — 갔는지 모른다 */
    if (lost) return out('lost', '보내졌는지 모른다', (gone ? '보낸 뒤에 관제소에서 오류가 났다. ' : a.status === 500 ? '관제소가 오류로 답했다(500). ' : '답을 받기 전에 연결이 끊겼다. ')
      + (!k || gone ? '다시 보내면 두 번 갈 수 있다.' : k.mid ? '다시 눌러도 같은 글이 두 번 가지 않는다.' : '다시 눌러도 이슈를 또 만들지 않는다.'),
      k ? (k.mid ? ['대화에서 확인', 'talk'] : ['이슈에서 확인', 'issue']) : neu || keep ? ['이슈 목록에서 확인', 'list'] : ['대화에서 확인', 'talk'], again, false, gone ? b.error : unsure && b.why);
    var bad = (b.failed || []).map(function(f){ return f.why; }).filter(Boolean).join(' · ');
    if (neu && b.issue) {
      if ((b.failed || []).length || (a.pic && !k && !(b.uploaded || []).length))
        return out('upload', '#' + b.issue + ' 를 만들었지만 그림을 못 올렸다', '글은 그 이슈에 담겼고 세션은 아직 띄우지 않았다. 다시 눌러도 이슈를 또 만들지 않는다.',
          [a.bare ? '그림 올리기' : '그림 올리고 띄우기', 'send'], ['이슈 열기', 'issue'], true, bad);
      return out('launch', '#' + b.issue + ' 를 만들었지만 세션을 못 띄웠다', what + ' 그 이슈에 담겼다. 다시 눌러도 이슈를 또 만들지 않는다.',
        ['세션 다시 띄우기', 'send'], ['이슈 열기', 'issue'], true, b.why);
    }
    /* 담당자에게 — 이슈는 이미 있다. 다시 보내는 단추를 두지 않는다 */
    if (keep && b.issue && b.team === 'refused') return out('refused', '담당자에게 가지 않았다',
      '팀 서버가 받지 않았다. ' + (bad ? '글은' : what) + ' 내 콘솔의 이슈로 남았고 저절로 다시 가지 않는다. 담당자에게 직접 알린다.', ['이슈 열기', 'issue'], null, true, b.why);
    if (keep && b.issue && b.team === 'picrefused') return out('nopic', '#' + b.issue + ' 로 글만 보냈다',
      '팀 서버가 그림을 받지 않았다. 그림은 저절로 다시 가지 않는다.', ['이슈 열기', 'issue'], null, true, b.why);
    if (keep && b.issue) return out('nopic', '그림을 담지 못했다',
      (b.team === 'queued' ? (b.why ? '글은 내 콘솔에 담아 두었다. ' + b.why : '글은 내 콘솔에 담아 두었고, 팀 서버에 닿으면 저절로 간다.') : '글은 #' + b.issue + ' 로 담당자에게 보냈다.') + ' 그림은 그 이슈를 열어 붙인다.',
      ['이슈 열기', 'issue'], null, true, bad);
    if (a.status === 503) return out('busy', '보내지 못했다', '연결이 몰려 있거나 관제소가 연결돼 있지 않다. ' + what + ' 그대로다. 저절로 다시 보내지 않는다.', again);
    if (a.status === 403) return k ? out('token', '화면이 낡았다', '글은 ' + (k.mid ? '대화' : '이슈') + '에 남아 있다. 거기서 이어 간다.', at)
      : out('token', '화면이 낡았다', '화면을 새로고침한 뒤 다시 보낸다. 글은 남는다.', ['새로고침', 'reload']);
    if (a.status === 502 && b.state === 'failed' && b.mid) return out('relay', '#' + iidOf(a.dest) + ' 세션이 아직 읽지 못한다',
      '세션이 바뀌는 중이다. ' + what + ' 대화에 남겨 두었고, 새 세션이 뜬 뒤 「다시 보내기」를 누르면 넘어간다.', ['대화 열기', 'talk'], again, true);
    var why = b.error || b.why || '서버가 받지 않았다(' + a.status + ')';
    (b.files || []).forEach(function(f){ why += ' · ' + f.reason; });
    return out('other', '보내지 못했다', why, at || ['다른 곳 고르기', 'other'], again);
  }
  /* 창에 보이는 주소 — 사람이 친 글이 들었는지 보내기 전에 알아보게 푼다. 못 푸는 조각과 보이지 않는 글자(줄바꿈, 글 방향 바꿈)는 적힌 그대로 둔다 */
  function readable(path){
    var m = /^([^?#]*)(\?[^#]*)?(.*)$/.exec(String(path || '').slice(0, PATH_MAX));
    return (m ? m[1] + (m[2] || '').replace(/\+/g, ' ') + m[3] : '').replace(/(?:%[0-9a-f]{2})+/gi, function(x){
      try { var t = decodeURIComponent(x); return /[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/.test(t) ? x : t; } catch (e) { return x; }
    });
  }
  W.wdScreenSendPure = {readable: readable, bodyText: bodyText, errorOf: errorOf, pickDest: pickDest, labels: labels};

  if (typeof document === 'undefined' || W.wdScreenSend) return;
  var D = document, H = D.documentElement, WDB = W.WD_BASE || '';
  /* 칸 하나 꼴 셸의 칸이면 열쇠에 `s` 를 붙인다 — 같은 창에서 설정을 바꾸면 두 꼴의 칸 번호(t1)가 겹쳐 서로의 초안을 보고 지운다(web/desk.js `draftKey`) */
  function soloShell() { try { return !!(W.parent && W.parent !== W && W.parent.wdDesk && W.parent.wdDesk.solo); } catch (e) { return false; } }
  var SLOT = W.__wdDeskAdopted ? W.frameElement.getAttribute('data-id') : '', PART = SLOT ? (soloShell() ? 's' : '') + SLOT : '', KEY = 'wd-ss-draft' + (PART ? ':' + PART : '');
  /* 목록을 못 읽었을 때 남는 보낼 곳 — 새 이슈 하나. 관제소 저장소 키를 몰라 저장소를 안 싣고, 그러면 서버가 등록의 기본 태그로 저장소를
     정한다. 못 정하면 「안 정함」으로 만들고 띄우기는 거절한다.
     그 저장소의 이슈가 팀 이슈가 되는지도 모른다(`new_team` null) */
  var BARE = {fields: [], here: null, default: null, repo: '', new_team: null, launch: '', guess: true};
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]; }); }
  function icon(n, cls){ return '<span class="msr' + (cls ? ' ' + cls : '') + '" aria-hidden="true">' + n + '</span>'; }
  function coarse(){ return W.matchMedia('(pointer:coarse)').matches; }
  function squash(t){ return String(t || '').replace(/\s+/g, ' ').trim(); }
  function focus(e){ if (!(SLOT && D.hidden)) e.focus({preventScroll: true}); }
  function drop(shot){ if (shot && shot.url) try { URL.revokeObjectURL(shot.url); } catch (e) {} }

  /* ── 상태 ── */
  function blank(){
    return {text: '', dest: null, picked: false, open: false, destOpen: false, view: false, sending: false, list: 'load', data: null,
            shot: null, pic: 'ok', at: null, err: null, kept: null, tap: 0, btn: null, main: 'send', start: true};
  }
  var S = blank(), root = null, box, ta, view, toast, R = {}, shooting = false, turn = 0, hideT = 0, toastT = 0, memo = false;
  function locked(){ return S.sending || !!(S.err && S.err.lock); }
  function starts(list){ return launches(list) && S.start; }          /* 새 이슈를 띄우기까지 하나 */
  function listNow(){ return S.list === 'ok' ? S.data : S.list === 'fail' ? BARE : null; }

  /* ── 쓰던 글 — 기기에 남는다(web/keep.js, 이슈 #20683. 탭 저장소는 폰 앱이 창을 바꾸면 사라진다). 그림은 안 남긴다(판단 36) ── */
  var last = '', own = '', typed = false;      /* last: 마지막으로 본 저장 글, own: 그중 이 창이 읽어 들였거나 적은 글, typed: 연 뒤 이 창에서 손댔나 */
  /* 한 창 여러 칸의 칸은 탭 저장소에 둔다 — 칸 번호는 창마다 t1 부터라 기기에 두면 다른 창의 칸에 이 글이 선다. 셸도 거기서 읽어 닫을 때 묻고
     지운다(web/desk.js `left`·`forget`) */
  var KEEP = SLOT ? null : W.wdKeep;
  function oldTab(){ try { return JSON.parse(sessionStorage.getItem(KEY) || 'null'); } catch (e) { return null; } }
  function dropTab(){ try { sessionStorage.removeItem(KEY); } catch (e) {} }
  function load(){
    var K = KEEP, d = oldTab(), e = K && K.get(KEY);
    if (K && !e && d && K.set(KEY, d)) { dropTab(); e = K.get(KEY); }          /* 옛 탭 초안은 한 번 옮겨 온다 */
    if (e) d = e.v;
    return d && typeof d.text === 'string' ? d : null;
  }
  /* 다른 창이 쓴 더 새 글을 밀어내는 것은 여기서 글을 칠 때(typing)뿐이다 — 보낼 곳만 고른 것은 새 글이 아니라, 이미 나간 글을 되살리지도 않는다 */
  function save(typing){
    var d = load(), k = S.dest || (d && d.dest) || null, K = KEEP, v = S.text || S.picked ? {text: S.text, dest: k} : null, had = d ? d.text : '';
    if (!typing && had !== own && had !== S.text) return;
    last = own = S.text;
    spare(v);
    if (K) {
      if (!v) K.del(KEY);
      if (!v || K.set(KEY, v)) { dropTab(); memo = false; return; }
      K.del(KEY);                              /* 기기에 못 적었다 — 남은 옛 글이 이 글을 이기지 않게 */
    }
    try { if (v) sessionStorage.setItem(KEY, JSON.stringify(v)); else sessionStorage.removeItem(KEY); memo = false; } catch (e) { memo = true; }
  }
  /* 창의 글과 고른 곳을 적힌 것으로 맞춘다 — 뒤로 가기로 되살아난 문서는 떠날 때의 글을 들고 있는데, 그새 다른 화면에서 고쳤거나 보냈을
     수 있다. 적힌 것이 없으면 빈 글이다. 못 적는 브라우저(`memo`)에서는 이 문서의 것이 정본이다 */
  function adopt(){
    var d = load();
    if (memo) return;
    S.text = last = own = d ? d.text : '';
    if (!d || d.dest !== S.dest) { S.dest = null; S.picked = false; }
  }
  /* 보냈다 — 그새 다른 창이 고친 글은 새 글이라 둔다 */
  function forget(text){
    var d = load();
    if (d && d.text !== text) return;
    if (KEEP) KEEP.del(KEY);
    dropTab(); spare(null);
  }
  /* 칸 글의 여벌 — 이름은 `ss-left:<셸 창의 표>:<칸>` 이다. 표는 셸이 탭 저장소에 적고, 살아 있는 동안 같은 이름의 잠금을 쥔다(web/desk.js `alive`) */
  var LEFT = 'ss-left:', GAP = 5000;           /* GAP: 새로 읽는 셸은 잠깐 잠금이 없다 — 방금 떠난 창의 글은 이만큼 기다렸다 다시 묻는다 */
  function uid(){ try { return sessionStorage.getItem('wd-ss-uid' + WDB) || ''; } catch (e) { return ''; } }
  function spare(v){
    var u = SLOT && W.wdKeep ? uid() : '';
    if (!u) return;
    /* v.sent — 보냈는데 답을 모른다. 이 글을 받는 창이 그렇게 말한다 */
    if (v && v.text.trim()) W.wdKeep.set(LEFT + u + ':' + PART, v); else W.wdKeep.del(LEFT + u + ':' + PART);
  }
  /* 임자 없는 여벌 가운데 가장 새 것을 빈 창에 세우고 제 것으로 옮긴다. 두 창이 함께 받지 않게 잠금 안에서 한다 */
  function take(){
    var K = W.wdKeep, L = navigator.locks, me = S;
    if (!K || !L || !L.query) return;
    function free(){ return S === me && S.open && !typed && !S.text && !memo && !S.sending && !S.err && !(load() || {text: ''}).text; }
    function look(){
      if (free()) L.request('wd-ss-take:' + WDB, function(){ return L.query().then(pick); }).catch(function(){});
    }
    function pick(q){
      var live = {}, best = null, bye = [];
      if (!free()) return;
      (q.held || []).concat(q.pending || []).forEach(function(l){ live[l.name] = 1; });
      K.names(LEFT).forEach(function(n){
        var u = n.split(':')[1], e = !live['wd-ss:' + WDB + ':' + u] && !(SLOT && u === uid()) && K.get(n);
        if (e && e.v && typeof e.v.text === 'string' && (!best || e.at > best.at)) best = {name: n, uid: u, at: e.at, v: e.v};
      });
      if (!best) return;
      try { bye = (localStorage.getItem('wd-ss-bye' + WDB) || '').split(' '); } catch (e) {}
      var gone = Date.now() - bye[1];
      if (bye[0] === best.uid && gone >= 0 && gone < GAP) { setTimeout(look, GAP - gone + 50); return; }
      S.text = best.v.text;
      if (!S.picked) S.dest = best.v.dest || null;
      save(true);
      if (!memo) {
        K.del(best.name);
        /* 셸을 떠난 같은 탭이다 — 탭 저장소의 원본도 걷어야 셸로 돌아갔을 때 두 번 서지 않는다 */
        if (best.uid === uid()) try { sessionStorage.removeItem('wd-ss-draft:' + best.name.split(':')[2]); } catch (e) {}
      }
      if (!S.picked) S.dest = S.data ? pickDest(S.data, load()) : null;
      ta.value = S.text; back(best.at, best.v.sent && '보내졌는지 모른다'); render(); grow();
      if (D.activeElement === ta) ta.setSelectionRange(ta.value.length, ta.value.length);
    }
    look();
  }
  function back(at, note){
    R.back.textContent = '';
    if (at) R.back.appendChild(W.wdKeep.line(at, function(){ S.text = ta.value = ''; typed = true; save(true); back(0); render(); grow(); focus(ta); }, note));
  }
  /* 다른 창이 고치거나 보냈다. 펴 둔 창에서 손댄 글은 갈아 끼우지 않는다. 저장된 글이 사라졌을 때 이 창의 글이 그 글이거나 앞부분이면 나간
     것이라 두고, 아니면 화면에만 있는 글이라 다시 적는다(web/newissue.js 와 같은 규칙) */
  function follow(e){
    var now = e && e.v ? String(e.v.text || '') : '', was = last;
    last = now;
    if (memo || (S.err && S.err.lock)) return;
    if (typed && was && !now && was.indexOf(S.text.replace(/\s+$/, '')) !== 0) { save(true); return; }
    if (S.sending || (S.open && (typed || ta.value !== was))) return;
    adopt();
    if (!S.open) return;
    ta.value = S.text;
    if (S.data && !S.dest) S.dest = pickDest(S.data, load());
    render(); grow();
  }
  if (KEEP) KEEP.on(KEY, follow);

  /* ── 짓기 — 처음 열 때 한 번 ── */
  function build(){
    if (root) return;
    root = D.createElement('div'); root.className = 'ss'; root.hidden = true;
    root.setAttribute('data-fresh-ignore', '');          /* 닫힌 창에 남은 글이 쪽을 「바쁨」으로 굳히지 않게 — 열린 동안은 fresh.js 가 `isOpen` 을 본다 */
    root.innerHTML = '<div class="ss-scrim"></div><section class="ss-box" role="dialog" aria-modal="true" aria-label="화면 보내기" tabindex="-1">'
      + '<div class="ss-top"><div class="ss-grip"><i></i></div><div class="ss-h"><div class="ss-modes" role="group" aria-label="무엇을 할까" data-r="modes"></div>'
      + '<button class="ss-ib" type="button" data-a="close" aria-label="닫기" title="닫기 (Esc) — 쓴 글은 남는다">' + icon('close') + '</button></div></div>'
      + '<div class="ss-body"><div data-r="pic"></div><div class="ss-meta" data-r="meta"></div><div class="ss-full" data-r="cap"></div>'
      + '<div class="ss-full"><label class="ss-lbl" for="ssText">요청</label><div data-r="back"></div><textarea id="ssText" rows="3" maxlength="' + MAX + '"></textarea></div>'
      + '<div class="ss-full" data-r="dest"></div><div class="ss-full" data-r="err"></div></div><div class="ss-f" data-r="foot"></div></section>';
    view = D.createElement('div'); view.className = 'ss-view'; view.hidden = true;
    view.setAttribute('role', 'dialog'); view.setAttribute('aria-modal', 'true'); view.setAttribute('aria-label', '그림 크게 보기');
    view.innerHTML = '<div class="ss-vh" data-r="vh"></div><div class="ss-vb" data-r="vb" tabindex="0" aria-label="나갈 그림"></div>';
    D.body.appendChild(root); D.body.appendChild(view);
    box = root.querySelector('.ss-box'); ta = root.querySelector('textarea');
    [root, view].forEach(function(p){
      Array.prototype.forEach.call(p.querySelectorAll('[data-r]'), function(e){ R[e.getAttribute('data-r')] = e; });
      p.addEventListener('click', click);
      /* 뒤 화면의 손짓·바깥 누르기·끌어 놓기가 이 창의 누름을 제 것으로 읽지 않게 여기서 멈춘다 */
      ['click', 'pointerdown', 'mousedown', 'touchstart', 'dragover', 'drop', 'paste'].forEach(function(t){
        p.addEventListener(t, function(e){ e.stopPropagation(); }, {passive: true});
      });
    });
    ta.addEventListener('input', function(){
      typed = true; S.text = ta.value; grow(); save(true);
      if (S.err && S.err.code === 'empty') S.err = null;
      render();
    });
    drag();
    if (W.visualViewport) ['resize', 'scroll'].forEach(function(t){ W.visualViewport.addEventListener(t, fit); });
  }

  /* ── 그리기 ── */
  function keyOf(e){ return e.getAttribute('data-a') + '|' + (e.getAttribute('data-k') || ''); }
  /* 한 자리를 갈아 끼운다 — 글이 같으면 손대지 않고, 초점이 그 안이었으면 같은 단추로(없거나 꺼졌으면 창으로) 돌린다 */
  function put(name, html){
    var el = R[name], a = D.activeElement, k;
    if (el._h === html) return;
    k = a && a !== el && el.contains(a) && a.hasAttribute('data-a') ? keyOf(a) : '';
    el._h = html; el.innerHTML = html;
    if (!k) return;
    a = Array.prototype.filter.call(el.querySelectorAll('[data-a]'), function(x){ return !x.disabled && keyOf(x) === k; })[0];
    focus(a || (S.view ? R.vb : box));
  }
  function btn(cls, a, label, off, ic){ return '<button class="ss-btn' + cls + '" type="button" data-a="' + a + '"' + (off ? ' disabled' : '') + '>' + (ic || '') + esc(label) + '</button>'; }
  function mode(a, on, ic, name, tail, key, off){
    return '<button class="ss-mode" type="button" data-a="' + a + '" aria-pressed="' + on + '"' + (off ? ' disabled' : '') + '>' + ic
      + who(name, tail) + (key ? '<kbd>' + key + '</kbd>' : '') + '</button>';
  }
  function who(name, tail){ return '<span class="ss-who"><span class="ss-nm">' + esc(name) + '</span>' + (tail ? '<span class="ss-tl">' + esc(tail) + '</span>' : '') + '</span>'; }
  function destIcon(kind){ return kind === 'keeper' ? icon('group') : kind === 'new' ? icon('note_add') : kind === 'here' ? icon('forum')
    : kind === 'sec' ? icon('room_service') : icon('support_agent'); }
  function opt(list, key){
    var i = labels(list, key, S.start);
    return '<button class="ss-opt" type="button" role="radio" data-a="pick" data-k="' + esc(key) + '" aria-checked="' + (S.dest === key) + '">' + destIcon(i.kind)
      + who(i.name, i.tail) + icon('check', 'ss-ck') + '</button>';
  }
  function errBox(title, text, role, acts){
    return '<div class="ss-err"' + (role ? ' role="' + role + '"' : '') + '>' + icon('report_problem') + '<div class="ss-m"><b>' + esc(title) + '</b><span>' + esc(text) + '</span>' + (acts || '') + '</div></div>';
  }
  function optsHtml(list){
    var all = list.fields || [], secs = all.filter(function(f){ return f.sec; }), fields = all.filter(function(f){ return !f.sec; });
    /* 열린 조수는 소제목 없이 맨 첫 줄이다(결정 56) */
    var h = secs.map(function(f){ return opt(list, 'field:' + f.iid); }).join('')
      + (list.keeper ? '<div class="ss-sub">관제소 개선</div>' + opt(list, 'keeper') : '')
      + (list.here ? '<div class="ss-sub">지금 보는 이슈</div>' + opt(list, 'here:' + list.here.iid) : '');
    h += '<div class="ss-sub">' + (list.keeper ? '내 기술지원 세션' : '기술지원') + '</div>';
    if (S.list === 'fail') h += '<div class="ss-none"><span>목록을 못 읽었다</span><button class="ss-btn" type="button" data-a="relist" data-keep-label="next">'
      + icon('refresh') + '다시 읽기</button></div>';                                /* 못 읽은 목록의 다음 동작 — 아이콘+글자(1-8) */
    else h += fields.map(function(f){ return opt(list, 'field:' + f.iid); }).join('') || '<div class="ss-none">열린 기술지원이 없다</div>';
    return '<div class="ss-list" role="radiogroup" aria-labelledby="ssDest">' + h + '<div class="ss-sub">따로 시작</div>' + opt(list, 'new') + '</div>';
  }
  function destHtml(list, i, off){
    var cur = !list ? icon('progress_activity', 'spin') + who('보낼 곳을 찾는 중') : i ? destIcon(i.kind) + who(i.name, i.tail)
      : S.list === 'fail' ? icon('report_problem') + who('기술지원 목록을 못 읽었다', '다시 읽거나 새 이슈로 보낸다') : icon('report_problem') + who('보낼 곳을 고른다');
    var h = '<span class="ss-lbl" id="ssDest">보낼 곳</span><button class="ss-cur" type="button" data-a="dest" aria-expanded="' + S.destOpen + '" aria-describedby="ssDest"'
      + (off || !list ? ' disabled' : '') + '>' + cur + (S.destOpen ? icon('expand_less') : icon('expand_more')) + '</button>';
    if (S.destOpen && list) return h + optsHtml(list);
    if (!i || (i.kind !== 'new' && i.kind !== 'keeper') || (S.err && S.err.code === 'refused')) return h;      /* 안 갔다고 말하면서 간 뒤의 일을 적지 않는다 */
    h += '<dl class="ss-plan"><dt>제목</dt><dd class="ss-two">' + esc(squash(S.text.trim().split('\n')[0]) || '요청의 첫 줄') + '</dd>';
    if (i.kind === 'keeper') return h + '<dt>보는 사람</dt><dd>팀원 모두(' + (S.shot ? '글과 그림' : '글') + '). 보낸 뒤에는 지울 수 없다</dd>'
      + '<dt>그다음</dt><dd>담당자가 알림을 받고 시작한다. 진행은 이 이슈에서 본다</dd></dl>';
    if (!launches(list)) return h + '<dt>저장소</dt><dd>' + esc(UNDECIDED) + '</dd><dt>세션</dt><dd>띄우지 않는다. 이슈에서 저장소를 고른 뒤 띄운다</dd></dl>';
    var ses = S.start ? list.launch : '띄우지 않는다. 이슈에서 띄운다';
    return h + '<dt>저장소</dt><dd>' + esc(list.repo || GUESS) + '</dd>' + (ses ? '<dt>세션</dt><dd>' + esc(ses) + '</dd>' : '') + '</dl>'
      + '<button class="ss-start" type="button" role="checkbox" data-a="start" aria-checked="' + S.start + '"' + (off ? ' disabled' : '') + '><span class="ss-tick">' + icon('check') + '</span>세션 바로 띄우기</button>';
  }
  function render(){
    sync();
    if (!S.open) return;
    var list = listNow(), i = S.dest && list ? labels(list, S.dest, S.start) : null, off = locked(), e = S.err, s = S.shot, at = S.at;
    var team = !i || i.team === false ? '' : (i.team ? '' : '팀 이슈가 되면 ') + '이 그림은 팀원 모두가 볼 수 있다';
    var main = S.sending ? ['보내는 중', ''] : e && e.main ? e.main : [i ? (S.pic === 'failed' ? '그림 없이 보내기' : i.send) : '보내기', 'send'];
    S.main = main[1];
    var lostMark = W.wdMark.dropped();                   /* 버린 지 하루 안이고 쓰는 마크가 없을 때만 글이 온다(이슈 #20568 판단 22) */
    put('modes', mode('stay', true, icon('screenshot_monitor'), '화면 보내기', '그림 한 장과 요청', D.querySelector('.topsend[data-nokey]') ? '' : 'p', false)
      + mode('mark', false, icon('ads_click'), '화면 마킹', W.wdMark.using() ? '쓰는 마크에 자리를 더한다' : '자리를 찍어 모은다', 'm', off)
      + (lostMark ? '<button class="ss-mode ss-revive" type="button" data-a="revive"' + (off ? ' disabled' : '') + '>' + icon('undo') + who('버린 마크 되살리기', lostMark) + '</button>' : ''));
    put('pic', s ? '<div class="ss-shot"><img src="' + esc(s.url) + '" alt="지금 화면을 찍은 그림">'
      + '<button class="ss-zoom" type="button" data-a="view" aria-label="그림 크게 보기" title="크게 보기"></button>'
      + '<button class="ss-del" type="button" data-a="drop" aria-label="그림 빼기" title="그림 빼기"' + (off ? ' disabled' : '') + '>' + icon('delete_outline') + '</button></div>'
      : '<div class="ss-shot ss-nopic">' + icon('image') + '<span>그림 없음</span></div>');
    put('meta', '<span class="ss-scr">' + esc(at.title) + '</span><span class="ss-url">' + esc(readable(at.path)) + '</span><span class="ss-note">'
      + (!s ? '화면 이름과 주소는 함께 간다.' : (s.masked ? '입력칸 ' + s.masked + '곳의 값은 가렸다. ' + (s.inAddr ? '주소에는 그 값이 있다. ' : '') + '필요한 값은 요청에 적는다. ' : '')
        + (team ? '<b>' + team + '.</b> ' : s.masked ? '나머지는 ' : '') + '보이는 대로 나가니 그림을 눌러 확인한다.') + '</span>');
    put('cap', S.pic === 'failed' ? errBox('화면을 찍지 못했다', '다시 찍거나 글만 보낸다.', '', '<div class="ss-acts">' + btn('', 'again', '다시 찍기', off) + '</div>') : '');
    ta.readOnly = off;
    put('dest', destHtml(list, i, off));
    put('err', e && !S.sending ? errBox(e.title, e.text, 'alert') : '');
    put('foot', (S.sending ? '<span class="ss-kb ss-on">' + (SLOT ? '창을 닫거나 다른 칸으로 옮겨도 된다. 이 칸을 닫으면 끊길 수 있다.' : '창은 닫아도 된다. 다른 화면으로 옮기면 끊길 수 있다.') + '</span>'
      : e && e.side ? btn('', e.side[1], e.side[0]) : '<span class="ss-kb"><kbd>Ctrl</kbd>+<kbd>Enter</kbd> 보내기</span>')
      + btn(' ss-pri', main[1], main[0], S.sending || (main[1] === 'send' && !S.kept && !i), S.sending ? icon('progress_activity', 'spin') : main[1] === 'send' ? icon('send') : ''));
    if (S.view && s) {
      put('vh', '<span>' + (team ? '나갈 그림 그대로다. ' + team : '나갈 그림 그대로다') + '</span>' + btn('', 'drop', '그림 빼기', off)
        + '<button class="ss-ib" type="button" data-a="vclose" aria-label="크게 보기 닫기" title="닫기 (Esc)">' + icon('close') + '</button>');
      put('vb', '<img src="' + esc(s.url) + '" alt="나갈 그림" width="' + (+s.w || 0) + '">');
    }
    view.hidden = !S.view;
  }
  /* 글 칸은 글만큼 자란다(3~8줄) */
  function grow(){ ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight + 2, 24 * 8 + 18) + 'px'; }
  /* 폰 자판 — 브라우저는 자판만큼 보이는 창만 줄이고 쪽 높이는 그대로 둔다. 시트를 자판 위로 올리고 글 칸을 보이게 한다 */
  function fit(){
    var v = W.visualViewport, kb;
    if (!S.open || !v || (v.scale || 1) > 1.01) return;
    kb = Math.max(0, Math.round(W.innerHeight - v.height - v.offsetTop));
    root.style.setProperty('--ss-kb', kb + 'px'); root.style.setProperty('--ss-vh', Math.round(v.height) + 'px');
    if (kb > 80 && D.activeElement === ta) ta.scrollIntoView({block: 'nearest'});
  }
  /* 데스크톱 자리 — 누른 머리 단추 아래, 오른쪽 끝은 머리 줄 끝. 단추가 머리에 없거나 안 보이면 CSS 의 기본 자리다 */
  function place(){
    var b = S.btn, t = b && b.closest && b.closest('.top'), r = t && b.getBoundingClientRect(), x = t && t.getBoundingClientRect();
    root.style.removeProperty('--ss-t'); root.style.removeProperty('--ss-r');
    if (!r || !r.width || r.top < 0 || r.bottom > W.innerHeight / 3) return;
    root.style.setProperty('--ss-t', Math.round(r.bottom + 8) + 'px');
    root.style.setProperty('--ss-r', Math.max(16, Math.round(H.clientWidth - x.right)) + 'px');
  }

  /* ── 열고 닫기 ── */
  function dur(){ return W.matchMedia('(prefers-reduced-motion:reduce)').matches ? 0 : 300; }
  function show(){
    build(); clearTimeout(hideT); hush(); stopDrag();
    S.open = true; S.view = S.destOpen = false; typed = false;
    root.hidden = false; ta.value = S.text; back(0); place();
    void root.offsetWidth;                               /* 처음 꼴을 한 번 재게 한 뒤 켜야 들어오는 전환이 돈다 */
    root.classList.add('on'); H.classList.add('ss-open');
    if (S.list === 'fail') S.destOpen = true;
    render(); grow(); fit(); box.scrollTop = S.err ? 1e5 : 0;
    if (coarse()) focus(box);                            /* 폰은 자판이 그림을 가리기 전에 본다(판단 37) */
    else { focus(ta); ta.setSelectionRange(ta.value.length, ta.value.length); }
    take();
  }
  function hide(){
    if (!S.open) return;
    var back = S.btn;
    S.open = S.view = S.destOpen = false;
    stopDrag();
    root.classList.remove('on'); H.classList.remove('ss-open'); view.hidden = true; box.style.transform = '';
    clearTimeout(hideT); hideT = setTimeout(function(){ root.hidden = true; }, dur());
    sync();
    if (!S.sending) {
      if (S.err && S.err.lock) reset();                  /* 글이 이미 서버에 담겼다 — 남기면 같은 글을 또 보낸다 */
      else { S.err = null; drop(S.shot); S.shot = null; }
    }
    if (back && back.isConnected) focus(back.control || back);   /* 여는 단추가 label(＋)이면 그 토글이 초점 앵커다 */
    if (box.contains(D.activeElement)) D.activeElement.blur();
  }
  function reset(){ var t = S.text; drop(S.shot); S = blank(); forget(t); }
  /* 맨 위 층 하나 — 크게 보기, 보낼 곳 목록, 창 차례(판단 39) */
  function closeTop(){
    if (S.view) unview();
    else if (S.destOpen) { S.destOpen = false; render(); focusOn('.ss-cur'); }
    else hide();
  }
  function unview(){ S.view = false; render(); focusOn('.ss-zoom'); }
  function focusOn(sel){ var e = box.querySelector(sel); (e && !e.disabled ? e : box).focus({preventScroll: true}); }

  /* 폰의 기록 칸을 열린 층 수에 맞춘다. 걷기(`history.go`)는 늦게 끝나므로 끝난 뒤 한 번 더 맞춘다 */
  var hist = 0, going = false, goT = 0;
  function landed(){ clearTimeout(goT); going = false; sync(); }
  function sync(){
    if (going) return;
    var n = S.open ? 1 + (S.destOpen ? 1 : 0) + (S.view ? 1 : 0) : 0, k = hist - n;
    if (k < 0 && coarse()) { while (hist < n) { try { history.pushState({ss: hist + 1}, ''); } catch (e) { return; } hist++; } }
    if (k > 0 && !D.querySelector('dialog.nover[open]')) {        /* 알림 판이 위에 제 칸을 쌓았으면 그 판이 걷힌 뒤다 */
      going = true; hist = n; goT = setTimeout(landed, 1000); history.go(-k);
    }
  }
  function mine(){ try { return (history.state && history.state.ss) || 0; } catch (e) { return 0; } }
  W.addEventListener('popstate', function(e){
    var k = hist - mine();
    if (going) { e.stopImmediatePropagation(); landed(); return; }
    if (k <= 0) return;
    e.stopImmediatePropagation();                        /* 밑에 열린 시트는 제 칸이 걷힌 것이 아니다 */
    hist -= k; going = true;
    while (k--) closeTop();
    landed();
  }, true);
  /* 창을 연 채 새로고침했거나 떠났다가 돌아왔다 — 창 없는 빈 칸이라 걷는다 */
  W.addEventListener('pageshow', function(e){
    if (mine() && !S.open) history.go(-mine());
    if (e.persisted && S.open && !locked()) { adopt(); ta.value = S.text; if (!S.text) S.err = null; if (S.data && !S.dest) S.dest = pickDest(S.data, load()); render(); grow(); }
  });
  /* 다른 화면으로 — 창 몫의 칸 위라면 그 칸을 갈아 끼워 뒤로 가기가 보던 화면으로 온다 */
  function leave(url){ if (hist) location.replace(url); else location.href = url; }

  /* ── 찍기 — 도는 것은 누른 단추의 아이콘뿐이다(판단 7) ── */
  function spin(b, on){
    var m = b && b.querySelector('.msr');
    if (on && m) { b._ss = [m, m.textContent]; m.textContent = 'progress_activity'; m.classList.add('spin'); b.setAttribute('aria-busy', 'true'); }
    if (!on && b && b._ss) { b._ss[0].textContent = b._ss[1]; b._ss[0].classList.remove('spin'); b.removeAttribute('aria-busy'); b._ss = null; }
  }
  /* 보이는 여는 단추(시안 결정 58) — 고른 단추가 그려지지 않았으면(폰 머리의 `.topsend` 는 `data-pc` 로 걷혔다) 떠 있는 메뉴의 여는 단추다.
     그것도 없으면 고른 단추 그대로다(돌아도 안 보일 뿐 지금과 같다) */
  function shown(e){ return !!(e && e.isConnected && e.getClientRects().length); }
  function seen(b){ var f = D.querySelector('label.fabmain'); return shown(b) || !shown(f) ? b : f; }
  function open(b){
    if (shooting || S.open) return;
    S.btn = seen(b || D.querySelector('.topsend') || (D.activeElement !== D.body ? D.activeElement : null));
    if (S.sending || (S.err && S.err.lock)) { show(); return; }   /* 닫아 둔 것을 다시 편다 — 새로 찍으면 담긴 글을 또 보낸다 */
    shoot();
  }
  function shoot(){
    var fab = D.getElementById('fabtog'), b = S.btn, over = false, job, t;
    shooting = true; hush(); drop(S.shot);
    S.shot = null; S.err = null; S.start = true; S.at = W.wdMark.where(); S.at.when = new Date();
    adopt();
    if (fab) fab.checked = false;                        /* 빠른 액션만 닫고 찍는다(판단 6) */
    dests(false);
    try { job = Promise.resolve(W.wdBake()); } catch (e) { job = Promise.reject(e); }       /* 화면은 이 줄에서 다 읽힌다 — 도는 아이콘은 그림에 안 든다 */
    spin(b, true);
    function end(s){
      if (over) { drop(s); return; }                     /* 상한 뒤에 온 그림은 버린다 */
      over = true; clearTimeout(t); shooting = false; spin(b, false);
      S.shot = s; S.pic = s ? 'ok' : 'failed';
      if (s) W.esqFeel.buzz(K().buzz);
      show();
    }
    t = setTimeout(function(){ end(null); }, K().shot);
    job.then(end, function(){ end(null); });
  }
  /* 보낼 곳 목록 — 찍기와 함께 읽는다(판단 24). `spread` 면 온 뒤 펴 둔다 */
  function dests(spread){
    var me = ++turn, n = S.at.iid;
    S.list = 'load'; S.destOpen = false; render();
    fetch(WDB + '/screensend/dests' + (n ? '?iid=' + encodeURIComponent(n) : ''), {credentials: 'same-origin', cache: 'no-store', headers: {Accept: 'application/json'}})
      .then(function(r){ if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function(j){
        if (me !== turn) return;
        S.data = j; S.list = 'ok'; S.dest = S.picked && has(j, S.dest) ? S.dest : pickDest(j, load()); S.destOpen = !!spread && S.open;
        render(); if (S.destOpen) toDest();
      }).catch(function(){
        if (me !== turn) return;
        S.data = null; S.list = 'fail'; S.dest = null; S.destOpen = S.open; render();
      });
  }
  function toDest(){ box.scrollTop = R.dest.offsetTop - box.querySelector('.ss-top').offsetHeight - 8; }

  /* ── 보내기 ── */
  function post(url, body){
    return fetch(url, {method: 'POST', body: body, credentials: 'same-origin', headers: {Accept: 'application/json'}}).then(function(r){
      /* 사외 길의 로그인이 풀리면 요청이 로그인 화면(200)으로 돌려보내진다 — 관제소에 닿지 않았다. 화면이 낡은 것과 같이 말한다 */
      return r.json().catch(function(){ return null; }).then(function(j){ return {status: !j && r.redirected ? 403 : r.status, body: j}; });
    }, function(){ return {net: true, status: 0, body: null}; });
  }
  function form(o){
    var f = new FormData(), t = D.querySelector('.topmark[data-token]');
    f.append('token', t ? t.getAttribute('data-token') : '');
    Object.keys(o).forEach(function(k){ f.append(k, o[k]); });
    return f;
  }
  function urlenc(o){ return new URLSearchParams(form(o)); }
  function fileName(d){
    function p(n){ return (n < 10 ? '0' : '') + n; }
    return 'screen-' + d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + '-' + p(d.getHours()) + p(d.getMinutes()) + p(d.getSeconds()) + '.jpg';
  }
  function pack(f, name){ if (S.shot) f.append(name, S.shot.blob, fileName(S.at.when)); return f; }
  function ask(){
    var k = S.kept, neu = S.dest === 'new', keep = S.dest === 'keeper', s = S.shot, row = rowOf(S.data, S.dest), list = listNow(), o, f;
    if (k && k.mid) return post(WDB + '/issues/' + k.iid + '/sessionchat/resend', urlenc({sid: k.sid, mid: k.mid}));
    if (k && k.up) return post(WDB + '/issues/' + k.iid + '/file', pack(form({fmt: 'json', once: '1'}), 'file')).then(function(x){
      if (x.status !== 200 || !x.body || !x.body.ok) { if (x.body && x.status !== 403 && x.status !== 503) x.body = {issue: k.iid, failed: (x.body.failed || []).length ? x.body.failed : [{why: x.body.error || x.body.why}]}; return x; }
      k.up = false;                                      /* 그림은 올랐다 — 남은 일은 띄우기뿐이다(만들기만 하는 길이면 끝났다) */
      return neu && !starts(list) ? {status: 200, body: {ok: true, issue: k.iid, launched: false}} : ask();
    });
    if (k) return post(WDB + '/issues/' + k.iid + '/session', urlenc({fmt: 'json'}));
    o = bodyText({kind: neu || keep ? 'issue' : 'chat', file: keep && s ? fileName(S.at.when) : '', text: S.text, path: S.at.path, title: S.at.title, pic: S.pic,
                  w: s ? s.w : W.innerWidth, h: s ? s.h : W.innerHeight, masked: s ? s.masked : 0});
    if (keep) return post(WDB + '/issues/new', pack(form({fmt: 'json', to: 'keeper', text: o}), 'files'));
    if (!neu) return post(WDB + '/issues/' + row.iid + '/sessionchat', pack(form({sid: row.sid, text: o}), 'img'));
    f = form({fmt: 'json', to: 'new', text: o});
    if (starts(list)) f.append('launch', '1');
    if (list.repo) f.append('repo', list.repo);
    return post(WDB + '/issues/new', pack(f, 'files'));
  }
  function send(){
    var now = Date.now(), list = listNow();
    if (S.sending || now - S.tap < K().again || (S.kept && S.dest === 'keeper') || (!S.kept && !(S.dest && list && has(list, S.dest)))) return;
    S.tap = now;
    if (!S.kept && !S.text.trim()) { S.err = errorOf({empty: true}); render(); box.scrollTop = 1e5; ta.focus(); return; }
    S.sending = true; S.err = null; S.destOpen = false; render();
    if (!S.kept) spare({text: S.text, dest: S.dest, sent: 1});      /* 답이 오기 전에 셸 창이 닫힐 수 있다 */
    ask().then(function(x){ S.sending = false; got(x); });
  }
  function got(x){
    var b = x.body || {}, neu = S.dest === 'new', keep = S.dest === 'keeper', bare = neu && !starts(listNow()), sid;
    if (x.status === 200 && (neu && !bare ? b.launched || b.waiting : keep || bare ? b.ok && b.issue : b.ok || b.late)) { done(b, neu, keep); return; }
    S.err = errorOf({dest: S.dest, status: x.status, body: x.body, net: x.net, pic: !!S.shot, kept: S.kept, bare: bare});
    if (S.err.code === 'relay') { sid = b.sid || (S.kept && S.kept.sid) || rowOf(S.data, S.dest).sid; S.kept = {iid: iidOf(S.dest), sid: sid, mid: b.mid}; }
    if (S.err.code === 'launch' || S.err.code === 'upload') S.kept = {iid: b.issue, up: S.err.code === 'upload'};
    if (S.err.code === 'refused' || S.err.code === 'nopic') S.kept = {iid: b.issue};
    if (S.err.lock) forget(S.text);                      /* 새로고침한 뒤 같은 글로 또 보내지 않게 */
    else spare({text: S.text, dest: S.dest, sent: S.err.code === 'lost' ? 1 : 0});
    if (S.open) { render(); box.scrollTop = 1e5; }
    else say(icon('report_problem'), ' ss-bad', S.err.title, S.err.lock ? '' : '글은 남아 있다', '열기', show);
  }
  function done(b, neu, keep){
    var made = neu && !b.launched, off = made && launches(listNow()), iid = neu || keep ? b.issue : iidOf(S.dest), pic = !!S.shot;
    var url = WDB + '/issues/' + iid + (keep || made ? '' : '/talk'), go = function(){ leave(url); }, was = S.open;
    var first = squash(S.text.trim().split('\n')[0]), what = pic ? '글과 그림을' : '글을';
    S.err = null; if (was) hide();
    reset();
    if (b.late) { say(icon('forum'), ' ss-wait', '이미 다시 보냈다', '대화에서 확인한다', '대화 열기', go); return; }      /* 앞서 누른 것이 갔다 — 지금 또 보낸 것이 아니다 */
    /* 담당자에게(판단 46) — 안 간 것을 갔다고 하지 않는다. 못 닿은 것은 올라가며 번호가 바뀌어 번호를 안 적는다 */
    if (keep && b.team === 'queued') say(icon('schedule'), ' ss-wait', '아직 보내지 못했다', b.why || '팀 서버에 닿지 않는다. 내 콘솔에 담아 두었고, 닿으면 저절로 간다.', '이슈 열기', go);
    else if (keep && b.team === 'piclate') say(icon('schedule'), ' ss-wait', '#' + iid + ' 로 글만 보냈다', '그림은 아직 못 올렸다. 팀 서버에 닿으면 저절로 붙는다.', '이슈 열기', go);
    else if (keep) say(icon('check_circle', 'msr--fill'), '', '#' + iid + ' 로 담당자에게 보냈다', b.keeper + ' 에게 알림이 간다. 진행은 이 이슈에서 본다.', '이슈 열기', go);
    else if (b.waiting) say(icon('schedule'), ' ss-wait', '#' + iid + ' 를 만들었다', 'API 자리가 나면 세션을 띄운다.', '이슈 열기', go);
    else if (made) say(icon('check_circle', 'msr--fill'), '', '#' + iid + ' 를 만들었다', off ? '세션은 띄우지 않았다. 이슈에서 띄운다.' : '저장소를 안 정했다. 이슈에서 저장소를 고른 뒤 띄운다.', '이슈 열기', go);
    else if (neu) say(icon('check_circle', 'msr--fill'), '', '#' + iid + ' 를 만들고 띄웠다', b.title || first, '대화 열기', go);
    else if (b.state === 'waking') say(icon('hourglass_top'), ' ss-wait', '#' + iid + ' 세션을 깨우는 중', '깨면 ' + what + ' 읽는다. 못 깨우면 대화에 표시된다.', '대화 열기', go);
    else if (b.state === 'held') say(icon('hourglass_top'), ' ss-wait', '#' + iid + ' 세션을 깨우는 중', '앞 글 다음에 읽는다. 못 깨우면 대화에 표시된다.', '대화 열기', go);
    /* 받는 세션이 계정 한도라 보내지 않고 들고 있다(이슈 #20289 판단 27) — 보냈다고 하지 않는다 */
    else if (b.state === 'sched' && b.reason === 'limit') say(icon('token'), ' ss-wait', '#' + iid + ' 계정 한도로 미뤘다', '계정 여유가 생기면 보낸다', '대화 열기', go);
    else if (b.state === 'after') say(icon('schedule'), ' ss-wait', '#' + iid + ' 하던 일이 끝나면 보낸다', pic ? '그림과 화면 주소를 함께 보낸다' : '화면 주소를 함께 보낸다', '대화 열기', go);      /* 멈춘 턴이 아직 돈다(이슈 #20705) */
    else say(icon('check_circle', 'msr--fill'), '', '#' + iid + ' 세션에 보냈다', pic ? '그림과 화면 주소를 함께 보냈다' : '화면 주소를 함께 보냈다', '대화 열기', go);
  }

  /* ── 알림 — 10초. 못 보냈다는 알림은 누를 때까지 선다(창이 닫혀 있어 다른 데에는 안 보인다) ── */
  function say(ic, cls, title, sub, label, act){
    if (!toast) {
      toast = D.createElement('div'); toast.setAttribute('role', 'status'); toast.className = 'ss-toast'; D.body.appendChild(toast);
      toast.addEventListener('click', function(e){ e.stopPropagation(); var t = e.target.closest('button'), f = toast._act; if (t) { hush(); if (t.getAttribute('data-a') === 'go') f(); } });
      void toast.offsetWidth;
    }
    toast._act = act;
    toast.innerHTML = ic + '<div class="ss-m"><span>' + esc(title) + '</span>' + (sub ? '<span class="ss-two">' + esc(sub) + '</span>' : '') + '</div>' + btn(' ss-go', 'go', label)
      + (cls === ' ss-bad' ? '<button class="ss-ib" type="button" data-a="hush" aria-label="알림 치우기" title="알림 치우기">' + icon('close') + '</button>' : '');
    toast.className = 'ss-toast on' + cls; toast.setAttribute('data-fresh-hold', '');       /* 서 있는 동안 쪽이 스스로 다시 받으면 걷힌다 */
    fade();
  }
  function fade(){ clearTimeout(toastT); if (toast.className === 'ss-toast on ss-bad' || (SLOT && D.hidden)) return; toastT = setTimeout(hush, K().undo); }
  if (SLOT) D.addEventListener('visibilitychange', function(){
    if (toast && toast.classList.contains('on')) fade();
    /* 셸이 칸을 앞에 세운 뒤에 — 가려진 칸의 요소는 초점을 못 받는다. 칸 줄의 화살표 키로 온 것이면 초점은 칸 줄에 남는다 */
    setTimeout(function(){ if (S.open && D.hasFocus() && D.activeElement === D.body) focus(ta); }, 0);
  });
  function hush(){ clearTimeout(toastT); if (toast) { toast.classList.remove('on'); toast.removeAttribute('data-fresh-hold'); } }

  /* ── 누름·키·끌기 ── */
  function click(e){
    var t = e.target.closest('[data-a]'), a = t && t.getAttribute('data-a');
    if (!S.open) return;
    if (!t) { if (e.target.classList.contains('ss-scrim')) hide(); return; }
    /* 빠른 답에 주 단추의 일이 바뀌어도 둘째 누름이 그 일을 하지 않게 */
    if (a !== 'send' && R.foot.contains(t) && Date.now() - S.tap < K().again) return;
    var iid = S.kept ? S.kept.iid : iidOf(S.dest);
    if (a === 'close') hide();
    else if (a === 'send') send();
    else if (a === 'dest') { S.destOpen = !S.destOpen; render(); if (S.destOpen) toDest(); }
    else if (a === 'pick') { S.dest = t.getAttribute('data-k'); S.picked = true; S.destOpen = false; S.err = null; save(); render(); focusOn('.ss-cur'); }
    else if (a === 'start') { S.start = !S.start; render(); focusOn('[data-a=start]'); }
    else if (a === 'relist') dests(false);
    else if (a === 'other') { S.err = null; dests(true); }           /* 목록이 낡아 못 보냈을 수 있다 — 새로 읽어 편다 */
    else if (a === 'again') { hide(); shoot(); }
    else if (a === 'view') { S.view = true; render(); view.querySelector('[data-a=vclose]').focus({preventScroll: true}); }
    else if (a === 'vclose') unview();
    else if (a === 'drop') { drop(S.shot); S.shot = null; S.pic = 'dropped'; S.view = false; render(); box.focus({preventScroll: true}); }
    else if (a === 'mark') { hide(); W.wdMark.set(true); }
    else if (a === 'revive') { hide(); W.wdMark.undoDrop(); }
    else if (a === 'talk') leave(WDB + '/issues/' + iid + '/talk');
    else if (a === 'issue') leave(WDB + '/issues/' + iid);
    else if (a === 'list') leave(WDB + '/issues');
    else if (a === 'reload') location.reload();
  }
  function tab(e, p){
    var l = Array.prototype.filter.call(p.querySelectorAll('button,textarea,[tabindex="0"]'), function(x){ return !x.disabled && x.getClientRects().length; });
    var i = l.indexOf(D.activeElement), to = e.shiftKey ? (i <= 0 ? l[l.length - 1] : null) : (i < 0 || i === l.length - 1 ? l[0] : null);
    if (to) { e.preventDefault(); to.focus(); }
  }
  /* 열린 동안의 키는 모두 이 창 몫이다 — 뒤 화면의 한 글자 키와 검색 창(Shift 두 번)까지 닿기 전에 여기서 멈춘다.
     위에 뜬 `<dialog>`(알림 판)의 키는 그쪽 몫이다 */
  function key(e){
    if (!S.open || (e.target.closest && e.target.closest('dialog'))) return;
    e.stopPropagation();
    if (e.type !== 'keydown' || e.isComposing || e.keyCode === 229) return;
    /* 겹친 층 Esc(이슈 #20292) — 앞 층이 받았으면 비킨다. 닫으면 hide 가 연 단추로 포커스를 돌린다 */
    if (e.key === 'Escape') { if ((W._kb0 ? W._kb0.takeEsc(e) : !e.defaultPrevented && (e.preventDefault(), true)) && !e.repeat) closeTop(); }
    else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); if (!e.repeat && !S.view && S.main === 'send') send(); }
    else if (e.key === 'Tab') tab(e, S.view ? view : box);
    else if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && e.target.getAttribute('role') === 'radio') {
      var l = Array.prototype.slice.call(box.querySelectorAll('.ss-opt')), n = l.indexOf(e.target) + (e.key === 'ArrowDown' ? 1 : -1);
      e.preventDefault(); if (l[n]) l[n].focus();
    }
  }
  W.addEventListener('keydown', key, true);
  W.addEventListener('keyup', key, true);
  /* 아래로 끌어 닫기(폭 600 미만, 이슈 #20186) — 창 머리(`.ss-top`, 단추 밖)를 누르면 그때(뿌리 잡기 단계 pointerdown — 머리의 리스너보다
     먼저라 그 누름부터 받는다) `esqFeel.drag` 를 묶고, 손짓이 끝나면(끌기가 안 일어난 누름 포함) 다음 틱에 푼다(Motion 의 onEnd 는 같은
     떼기의 뒤쪽 리스너에서 온다). 창은 값 하나(`esqFeel.follow(box, 'y')`, 0 = 제자리)를 따라간다. 놓으면 창 높이의 `K.close`(25%)를
     넘었거나 튕김(놓는 순간 초당 `K.flingV` 이상이고 `K.flingMin` 이상 — 누른 때부터의 평균이 아니다)이면 창 높이까지, 아니면 0 까지
     놓은 속도를 이어 스프링으로 간다. 닫힘은 스프링이 끝까지 내려온 뒤에만 숨긴다 — 끊긴 스프링(되돌아가는 창을 다시 잡음·다른 길로
     닫음)은 숨기지 않는다. 끝나면 inline transform 을 걷어 CSS 에 돌려준다. 브라우저가 가져간 손짓(`onCancel`)은 닫지 않는다 */
  var dg = null, spr = null;
  function BF(){ return W.esqFeel.follow(box, 'y'); }
  function unpin(){ box.classList.remove('dragging'); box.style.transform = ''; }
  function unbind(){ var g = dg; dg = null; if (!g) return; g.done = true; if (g.un) g.un(); }
  /* 묶음과 도는 스프링을 걷는다 — 열 때·다른 길로 닫을 때 */
  function stopDrag(){
    unbind();
    if (spr) { spr = null; BF().stop(); }
    unpin();
  }
  function settle(to, v, shut){
    var my = spr = {shut: shut};
    box.classList.add('dragging');
    BF().to(to, {velocity: v}).then(function(ok){
      if (spr !== my) return;
      spr = null;
      if (!ok) return;
      if (shut) hide();
      unpin();
    });
  }
  function land(g, off, v, cancelled){
    if (g.done) return;
    g.done = true;
    if (!S.open) { unpin(); return; }                     /* 끄는 사이 다른 길(Esc·뒤로 가기)이 닫았다 — CSS 가 내린다 */
    var h = box.offsetHeight || 1, k = K();
    var shut = !cancelled && (off > h * k.close || (v >= k.flingV && off >= k.flingMin));
    settle(shut ? h : 0, cancelled ? 0 : v, shut);
  }
  function drag(){
    root.addEventListener('pointerdown', function(e){
      var top = e.target.closest && e.target.closest('.ss-top');
      if (W.innerWidth >= 600 || e.button || e.isPrimary === false || !top || !box.contains(top) || e.target.closest('button') || !W.esqFeel) return;
      unbind();
      var F = BF();
      if (!spr) { F.set(0); box.style.transform = ''; }  /* 도는 스프링이 있으면 그 자리에서 다시 잡는다(drag 가 시작 때 세운다) */
      var g = dg = {pid: e.pointerId, on: false, done: false};
      g.un = W.esqFeel.drag(top, {axis: 'y', follow: F, min: 0,
        onStart: function(){ if (dg !== g) return; spr = null; g.on = true; box.classList.add('dragging'); },
        onEnd: function(off, v){ if (dg === g) land(g, off, v, false); },
        onCancel: function(){ if (dg === g) land(g, 0, 0, true); }});
    }, true);
    function done(e){
      var g = dg;
      if (!g || (e.pointerId != null && e.pointerId !== g.pid)) return;
      var r = W.requestAnimationFrame, fin = function(){
        if (g.un) g.un();
        if (dg === g) dg = null;
        if (g.on && !g.done) land(g, 0, 0, true);        /* 끝 소식 없이 끝난 끌기 — 제자리로 */
      };
      if (r) r(function(){ r(fin); }); else setTimeout(fin, 0);   /* Motion onEnd(다음 프레임 postRender)보다 뒤에 — 0ms 는 엔진에 따라 앞선다 */
    }
    /* 브라우저가 가져간 손짓도 같은 걷기다 — 끝 소식이 없었으면 제자리로 물러설 뿐 닫지 않는다(`land(…, true)`). 저장이 없는 취소
       처리기라는 이름으로 건다(그물 `test_issue149.TestNoScreenSlipsBack`) */
    function cancel(e){ done(e); }
    W.addEventListener('pointerup', done, true);
    W.addEventListener('pointercancel', cancel, true);
  }

  /* 입구 — 머리 단추, 빠른 액션, 마킹 띠, 대화 면의 서랍 칸과 ⋮ 줄(`data-ss-open`). 값은 찍는 동안 돌고 닫은 뒤 초점이 돌아갈 단추의 고르개다 —
     누른 칸은 제 판과 함께 닫혀 안 보인다. 문서에서 받으므로 그 판을 닫는 일이 먼저다. 마킹 중이면 끄고 찍고, 머리 단추는 끄기만 한다 */
  D.addEventListener('click', function(e){
    var t = e.target.closest && e.target.closest('[data-ss-open]'), m = W.wdMark, q;
    if (!t) return;
    if (m.on()) { m.set(false); if (t.classList.contains('topsend')) return; }
    q = t.getAttribute('data-ss-open');
    open(q ? D.querySelector(q) : t);
  });

  /* 머리 단추를 누른 것과 같다. 마킹 중이면 마킹 띠의 같은 이름 단추다 — 메모 상자가 열려 있으면 꺼져 있어 적던 메모를 안 잃는다. 맨 위 층(`showModal` —
     그림 덮개·띄우기 창·받는 세션 시트·알림 판)이나 검색 창·그 시트(창보다 높은 층)가 떠 있으면 창이 그 밑에 깔리므로 안 누르고 거짓이다 */
  function press(){
    var b = D.querySelector('.markbar [data-ss-open]') || D.querySelector('.topsend');
    if (!b || b.disabled || D.querySelector('dialog[open], .sw-layer:not([hidden]), .sw-sheet.open')) return false;
    b.click();
    return true;
  }
  function busy(){ return shooting || S.sending; }
  /* 닫은 창에 남은 글은 화면을 붙들지 않는다 — 기기에 적혀 있어 다시 읽어도 돌아온다 */
  function hold(){ return S.open || busy(); }
  /* 보내는 중이거나 안 보낸 글이 있다. 빈 창과, 글이 이미 서버에 담긴 뒤(`lock`)는 잃을 것이 없다 */
  function kept(){ return S.sending || (!(S.err && S.err.lock) && !!(S.text || (load() || {text: ''}).text).trim()); }
  W.wdScreenSend = {open: open, press: press, close: hide, isOpen: function(){ return S.open; }, busy: busy, shooting: function(){ return shooting; }, hold: hold, kept: kept};
})();
