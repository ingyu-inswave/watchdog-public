/* 이슈 화면 거르기 엔진(이슈 #2344 판단 4·5·31·33·41, r1 점검 문항 15·17 → 이슈 #20007 판 3) — 차례별·만든 순이 같이 쓴다.
   칸(`[data-wd-filter]`, `ui.filter_box`)은 `flow_view.toolbar` 가 그리고, 칸 일(수·지우기·Esc·주소 `q`·`data-keepq`·0건 줄·Enter
   의 검색 창 넘김)은 공용 모듈 `window.wdFilter`(web/filterbox.js — 이 스크립트 **앞**에 실린다)가 한다. 여기는 「무엇을 거르나」만
   넘긴다(`wdFilter.mount(input, eng)`). 규칙은 번호 앞자리·제목 낱말 모두(대소문자 무시, `wdFilter.match`)이고, 치는 동안 본문은 안 본다(본문은 서버 끝 층).
   - apply(곧바로): 화면의 행을 거른다(`localFilter`) — 서버 조각은 2~4초 걸려 그것만 기다리면 「치는 대로」가 아니다.
     행의 `data-ids`(번호, 차례별은 사슬 구성원까지)·`data-first`(그 행이 든 일의 처음 이슈 번호 — 칸 글과 **같을** 때만 그 일의 행이 모두
     걸린다, 이슈 #20134 판단 46)·`data-title` 을 보고, 안 맞는 행·빈 묶음을 숨기고 묶음 개수를 고치고 정지
     행·길잡이 줄(`data-guides`)을 켜고 끈다. 그렇게 거른 목록은 뿌리에 `data-lq` 를 단다. 차례별 길잡이의 「끝난 이슈까지 만든
     순에서 보기 — n건」(판단 7·41)은 n 을 서버만 센다 — 글이 바뀌면 n 자리(`data-mn`, 그 수의 글 `data-mq`)를 숨겼다가 서버
     맞춤이 새 n 으로 채운다. 작업 탭의 묶음(이슈 #20762)은 거를 때 접이를 다 펴고 「대기 모두」
     줄(`data-wmore`, 판단 40)과 접힌 것의 작은 머리(`data-gsub`)를 숨긴다. 비춘 묶음(`[data-mirror]` — 끝남 줄과 접이 둘)의 행은 이 탭의 이슈가 아니라
     칸 안 수에 안 들고, 서버 조각이 오면 「끝남 탭에서 n」 층이 그 자리를 잇는다. 만든 순은 행이 빈 만든 날 머리
     (`data-mv-day`)와 표(`data-mv-tbl`)도 숨긴다. 0건이면 길잡이의 「통합 검색에서 더 찾기」 줄은 숨는다(0건 줄 단추가 같은 일).
   - 번호 주소 꼴 가운데 `#N` 이 목록 행의 `data-first` 와 같으면(`firstJump`, 판단 46 — 앞 `#` 있어도) 화면이 그 일을 거르고 한 줄을 낸다. 서버 조각·주소 싣기·
     Enter 는 그대로 번호 바로 가기다.
   - 칸 아래 일 상태 한 줄(판단 46·56): 칸 글이 이슈 둘 이상인 일의 처음 이슈 번호면 뿌리의 `[data-wline]` 자리에 「#N · 일 아직 — 막는 것 … ·
     이 일 S건 가운데 목록에 k건」을 낸다 — 앞부분과 S 는 뿌리 `data-works`(서버가 싣는다), k 는 보이는 행에서 센다(`wdFilter.workLine`).
   - 수(판단 45): 차례별은 화면에 서는 행 수. 만든 순(더 받는 목록)은 서버 몸통 뿌리의 `data-wd-total`(그 `q` 로 센 전체
     수)을 그 뿌리의 `data-q` 가 지금 글과 같을 때만 쓰고, 아니면 화면 수 + 「+」(조회 상한에 닿은 몸통은 수 표지가 없다).
     0건 줄(`ui.filter_zero`)은 몸통 안에 있어 몸통과 함께 갈린다. 「내 요청」 칩을 못 읽은 몸통은 뿌리에 `data-wd-nozero` 가 서서
     0건 줄을 켜지 않는다.
   - server(150ms 쉰 뒤, 모듈이 주소를 고친 다음): 차례별은 flow.js 의 조각 갱신(`window._wfRefresh`, 30초 갱신과 같은 길
     `/issues/flow?q=`)을, 만든 순은 madelist.js 의 몸통 맞춤(`window._mvRefresh` — `/issues/made/rows?<지금 쿼리>`, 뿌리
     `[data-pane=made]`)을 받아 갈아 낀다(화면에 없던 행도 온다). 서버가 거른 목록은 뿌리에 `data-q` 가 선다. 칸은 갈지 않으니 포커스가 남는다. 몸통 밖 폼의 돌아올 자리(`input[name=back]`)도 지금 글로 고친다.
   - 목록 밖 층(이슈 #20145 판 3 16절 → #20243 판 3 → #20525) — 글로 거른 서버 조각은 앞에 「번호가 같은 이슈」(`data-same`)와 끝에 「조수·기술지원에서 n」
     (`data-xtab`)·「본문·대화·결정에서 맞은 이슈 n건」(`data-xbody`) 층을 싣는다. 치는 순간 거르기는 목록(작업) 행만 본다: 그 층은 뿌리
     `data-q` 가 지금 글일 때만 서고(서버가 맞춘 행이라 다시 안 거른다), 글이 바뀌면 새 조각이 올 때까지 숨는다. 칸 안 수에는 「번호가 같은
     이슈」 행이 든다(이슈 #20659 — 그 층 머리에는 수가 없다). 제 머리가 수를 말하는 뒤의 두 층은 안 든다(`beside`). Enter 는 `data-same` 행이 있으면 그 행으로, 목록 행이 없으면 층 첫 행(DOM 차례)으로 간다. 0건 줄은 목록 행과 층 행이
     모두 0일 때만 선다. 내 글로 맞은 목록 행(`data-said`, 행 아래 줄 `data-said-line`)은 서버가 그 글로 거른 목록이면 다시 안 거르고, 치는
     동안은 제목 + 그 줄 글로 거른다.
   - 차례별에서 화면 거르기가 동작 판을 연 행을 숨기면 flow.js 의 `window._wfFollow` 가 판을 닫는다
     (이슈 #20145) — 서버 조각을 기다리는 동안 판이 목록에 없는 이슈에 남지 않는다.
   - 번호 주소 꼴(`#12`·`1.2`·`r 3` …, 칸의 `data-jump`)은 거르지도, 주소에 싣지도(`eng.url` → false), 몸통을 받지도 않는다 —
     `/issues?q=%2312` 는 서버가 그 대상으로 302 하므로 실으면 새로 고침·뒤로 가기가 상세에 떨어진다. Enter 만 그 글을 서버의
     번호 바로 가기에 맡긴다.
   - top(Enter): 그 밖의 글은 화면에서 그 글로 거른 행(`data-lq`/`data-q` 가 그 글)의 맨 위 보이는 행이 여는 곳(행 누름과 같다)으로 곧바로 간다. 화면에
     맞는 행이 없으면 서버 결과를 받아(화면 밖 행이 있을 수 있다 — 모듈의 `flush()`) 고르고, 그래도 없으면 null(모듈이 관제소
     검색 창을 그 글로 연다). 서버 결과가 그 글로 걸러진 목록이 아니면(건너뜀·실패) 옛 목록에서 고르지 않고 그 글을 실은 쪽으로 간다.
   - 「내 요청」 칩(이슈 #20525 판 2) — ⋯ 의 「내 요청만 보기」(`button[data-asked-set]`)를 받아 주소와 링크의 `asked` 를 고치고 그 보기의 목록 조각을
     받는다(쪽을 새로 열지 않는다). 받는 동안 뿌리에 `aria-busy`. 다 받았는데 뿌리 `data-asked` 가 바란 상태가 아니면 칩·주소·링크를 되돌리고
     알린다(`settled`). 칩이 켜진 목록은 글이 비어도 거르는 중이다(`on`) — 목록 밖 층이 서고 칸 안에 수가 선다. 보내기 전 묶음
     (`[data-unsent-box]`)은 글이 비었을 때만 선다. 목록 맨 위 줄과 빈 목록의 끄기(`a[data-asked-off]`)는 그 항목을 다시 누른 것과 같다.
   - 길잡이 「통합 검색에서 더 찾기 — 「q」」 줄(`[data-guides] a[data-sw-q]`)은 그 자리에서 검색 창(`window._sw`)을 연다. 창이 없으면 링크대로 간다.
     0건 줄의 단추는 모듈 몫이다.
   - 글을 지우면 거르기 전 목록이 바로 선다(이슈 #20685) — 서버가 거른 목록으로 갈릴 때 떼어 낸 목록(`plain`)을 들고 있다가 되돌리고, 거르지
     않은 새 목록은 평소처럼 받아 갈아 낀다. 들고 있던 것이 없거나(주소 `q` 로 연 쪽) 맞지 않으면(짜임·「내 요청」·보는 저장소가 바뀌었다)
     「받는 중」 줄(`data-wf-busy`)이 선다 — 만든 순은 madelist.js 가 제 줄을 세운다.
   - 검색 창의 「화면 안」(이슈 #20646) — 이 목록에서 연 창은 `window._wfHere` 를 보고 목록의 이슈를 서버에 찾게 하고, 끝 줄을 누르면 `apply(글)` 이 그 글로
     거른 목록을 세운다. 그 줄의 수는 만든 순 「전체」의 수라(차례별은 사슬로 접힌 행을 하나로 세고, 상태·리포트·날짜 필터는 좁힌다) 늘 거기로 데려간다.
   자리는 data 속성(data-wd-filter, data-pane, data-guides, data-sw-q, data-wd-fzero)으로 찾는다 — 클래스 이름에 기대지 않는다.
   주소는 모두 지금 쪽 주소(`location.pathname`)에서 만든다 — 경로 접두가 있는 배포 사본에서도 그대로 맞다. */
(function(){
  if (window._wfind) return;
  window._wfind = 1;
  var F = window.wdFilter;
  var TAIL = ['data-xname', 'data-xbody', 'data-xpart'];      /* 목록 끝 층 셋(`flow_view.near_section`·`body_section`·`part_section`) */
  var FIRST_FRAG = '처음 이슈 #';      /* 구성원 행 꼬리 「처음 이슈」 값의 머리(`flow_view.tail_values`) — 칠하기가 이 값만 고른다 */
  var inp = document.querySelector('[data-wd-filter]');
  if (!inp || !F) return;
  var view = inp.getAttribute('data-view');
  var JUMP = null;
  try { JUMP = new RegExp(inp.getAttribute('data-jump') || '(?!)', 'i'); } catch (_) { JUMP = /(?!)/; }
  var api = null, ready = false, aside = 0;

  function val(){ return inp.value.trim(); }
  /* 폰의 필터 접기(이슈 #20619 §4 → #20645) — 찾기 줄의 `data-wf-fold` 가 closed 면 폰에서만 CSS 가 줄을 감춘다. 글이 있으면 접지 않는다 —
     걸린 필터가 안 보이면 안 된다. 「내 요청만 보기」는 목록 맨 위 줄이 말한다 */
  var fold = document.querySelector('[data-wd-fline][data-wf-fold]');
  function setFold(open){ if (fold) fold.setAttribute('data-wf-fold', open ? 'open' : 'closed'); }
  function here(q){ return F.withQ(location.pathname + location.search, q); }
  function root(){ return document.querySelector('[data-pane=list],[data-pane=made]'); }
  function each(list, f){ Array.prototype.forEach.call(list || [], f); }
  /* 단계 칸의 면 줄(`data-faces`) — 만든 순 면은 늘, 작업 면은 탭 밖 보기(만든 순)에서 지금 글을 싣는다(제목 줄 탭의
     `data-keepq` 와 같은 일, 이슈 #20619). 바뀐 때만 써서 껍데기가 머리를 다시 그린다 */
  function faceQ(q){
    var b = document.body, f = b && b.getAttribute ? b.getAttribute('data-faces') : null, out, away;
    if (!f) return;
    away = /[?&]view=/.test(location.search || '');
    try {
      out = JSON.stringify(JSON.parse(f).map(function(x){
        return /^\/issues\?view=made/.test(x[1]) || (away && /^\/issues\?t=work/.test(x[1])) ? [x[0], F.withQ(x[1], q)].concat(x.slice(2)) : x;
      }));
    } catch (_) { return; }
    if (out !== f) b.setAttribute('data-faces', out);
  }
  function chipped(r){ return !!r && r.getAttribute('data-asked') === '1'; }      /* 「내 요청」 칩을 켠 채 서버가 거른 목록인가 */
  /* 번호 주소 꼴 가운데 `#N` 이 지금 목록의 어느 행 `data-first`(그 행이 든 일의 처음 이슈 번호)와 **같으면**(이슈 #20134 판단 46) 화면은 그 일을
     거르고 한 줄을 낸다 — 그 밖의 번호 주소 꼴은 그대로 바로 가기다. 서버 맞춤·주소 싣기·Enter 는 그대로 번호 바로 가기(아래 `server`·`url`·`top`) */
  function firstJump(q){
    var m = JUMP.test(q) ? /^#(\d+)$/.exec(q) : null, r = m ? root() : null, hit = false;
    if (r) each(r.querySelectorAll('[data-title]'), function(x){ if (x.getAttribute('data-first') === m[1]) hit = true; });
    return hit;
  }
  /* 펼친 자리(이슈 #20284) — 행 바로 뒤 형제 `[data-rel-of]` 는 그 행과 함께 숨고, 다시 설 때는 그 행 칸(aria-controls 가 그 자리)의
     aria-expanded 대로 선다. 자식 행은 `data-title`·`data-ids` 가 없어 제 번호로 걸리지 않는다 — 부모와 함께만 선다 */
  function relFollow(x){
    var a = x.nextElementSibling;
    if (!a || !a.hasAttribute('data-rel-of')) return;
    var c = a.id ? x.querySelector('[aria-controls="' + a.id + '"]') : null;
    if (!c) return;                                   /* 이 행의 자리가 아니다 — 남의 자리를 숨기거나 세우지 않는다 */
    a.hidden = x.hidden || c.getAttribute('aria-expanded') !== 'true';
  }
  /* ── 거르기 전 목록(이슈 #20685) ── 떼어 낸 뿌리를 그대로 든다(펼친 자리·「다음 100건」까지 남는다) */
  var plain = null, seen = null, lost = null, sameN = 0, LAYER = '[data-same],[data-xtab],[data-xname],[data-xbody],[data-xpart]';
  function dq(r){ return r.getAttribute('data-q') || ''; }
  /* 목록을 갈기 직전에 받는 쪽(flow.js·madelist.js)이 부른다. 거짓이면 갈지 않는다 — 글을 지운 뒤에 온 앞 글의 목록이다 */
  window._wfindKeep = function(old, node){
    if (!dq(node)) plain = seen = null;                           /* 새 목록이 거르지 않은 것이다 — 그것이 정본이다 */
    else if (!dq(old)) {
      if (!val()) return false;
      plain = old;
    }
    if (plain) gone(node);
    return true;
  };
  /* 보는 저장소가 바뀐다(flow.js) — 든 목록은 앞 범위의 것이다 */
  window._wfindDrop = function(){ plain = seen = null; };
  /* 거른 채 다시 받은 목록에서 빠진 행(완료·보관했다)은 든 목록에서도 뺀다 — 글을 지울 때 되살아나 보이면 안 된다. 같은 거르기로 받은 목록에
     선 적이 있는 행(`seen`)과 견준다 — 화면의 옛 목록과 견주면 누르는 순간 flow.js 가 떼어 낸 행을 놓친다. 만든 순은 끝난 이슈도 싣는다 */
  function gone(node){
    if (view !== 'turn') return;
    var now = {}, by = [dq(node), chipped(node), node.getAttribute('data-layout')].join(' ');
    each(node.querySelectorAll('[data-title][data-key]'), function(x){ if (!x.closest(LAYER)) now[x.getAttribute('data-key')] = 1; });
    if (!seen || seen.by !== by) { seen = {by: by, keys: now}; return; }
    each(plain.querySelectorAll('[data-title][data-key]'), function(x){
      var k = x.getAttribute('data-key'), a = x.nextElementSibling;
      if (!seen.keys[k] || now[k]) return;
      if (a && a.hasAttribute('data-rel-of')) a.remove();
      x.remove();
    });
    for (var k in now) seen.keys[k] = 1;
  }
  /* 글을 지웠는데 서버가 거른 목록이 서 있다 — 든 목록으로 되돌린다. 없으면 「받는 중」 줄 */
  function unfilter(q){
    var r = root(), p = plain, b = r && r.querySelector('[data-wf-busy]');
    if (b && q) b.remove();
    if (q) lost = null;
    if (q || !r || !dq(r)) return;
    if (p && chipped(p) === want && p.getAttribute('data-layout') === r.getAttribute('data-layout')) {
      plain = seen = null;
      if (view === 'made') p.setAttribute('data-sel', r.getAttribute('data-sel') || '');
      r.replaceWith(p);
      if (window._wfSeat) window._wfSeat(p); else document.dispatchEvent(new CustomEvent('mv:rows'));
    } else if (view === 'turn' && !b && lost !== r) {      /* lost: 못 받고 끝난 목록 — 경고(flow.js `setStale`)가 말한다 */
      r.insertAdjacentHTML('afterbegin', '<p class="mv-state" data-wf-busy role="status"><span class="mv-mut"><span class="msr" aria-hidden="true">hourglass_top</span></span>'
        + '<span class="mv-grow">받는 중 — 필터를 푼 목록</span></p>');
    }
  }
  function guideLink(r){ var g = r && r.querySelector('[data-guides]'); return g ? g.querySelector('a[data-sw-q]') : null; }
  /* 묶음 접이의 상자(`[data-sfbox]`)는 거르는 동안 다 펴서 맞는 행이 어디에 있든 보이게 하고(기억은 안
     바꾼다 — 처음 `hidden` 은 `data-sf0` 에 둔다), 접이 단추(`[data-sf]`)는 편 것으로 적고(폰에서만 접히는 줄은 CSS 가 그것만 본다) 숨긴다. 머리
     전체가 단추인 묶음(`data-sfhead`)은 이름과 수가 그 안에 있어 숨기지 않고 못 누르게만 한다. 글을 지우면 처음 값으로 돌리고
     서버가 편 채 그린 표지(`data-sfq`)를 떼어 `_wfFolds` 가 그 기기 기억을 다시 입힌다(표지가 남으면 기억을 건너뛴다) — 이슈 #20361 설계 7.3 */
  function foldsWhileFiltering(r, on){
    each(r.querySelectorAll('[data-sfbox],[data-sf]'), function(x){
      var open = x.hasAttribute('data-sfbox');
      if (on) {
        if (!x.hasAttribute('data-sf0')) x.setAttribute('data-sf0', x.hidden ? '1' : '0');
        if (x.hasAttribute('data-sfhead')) x.disabled = true; else x.hidden = !open;
        if (!open) x.setAttribute('aria-expanded', 'true');
      } else if (x.hasAttribute('data-sf0')) {
        x.hidden = x.getAttribute('data-sf0') === '1';
        x.disabled = false;
        x.removeAttribute('data-sf0');
      }
    });
    if (on) return;
    each(r.querySelectorAll('[data-sfq]'), function(b){ b.removeAttribute('data-sfq'); });
    if (window._wfFolds) window._wfFolds(r);
  }
  /* 화면 거르기(머리말) — 서버 조각이 오면 그것이 정본으로 갈린다. 걸린(목록) 행 수를 돌려주고, 목록 밖 층의 보이는 행 수는 `aside` 에,
     그 가운데 칸 안 수에 드는 「번호가 같은 이슈」 행 수는 `sameN` 에 둔다 */
  function localFilter(q){
    var r = root();
    aside = sameN = 0;
    if (!r) return 0;
    /* 거르는 중(`on`) — 글이 있거나 「내 요청」 칩을 켠 목록이다 */
    var hit = 0, shownRows = [], on = !!q || chipped(r), fresh = on && (r.getAttribute('data-q') || '') === q;
    each(r.querySelectorAll('[data-unsent-box]'), function(x){ x.hidden = !!q; });
    /* 「바로 가기」 카드(`flow_view.jump_card`) — 서버가 그 글로 지은 후보라 글이 바뀌면 새 조각이 올 때까지 숨긴다 */
    var jc = r.querySelector('#jump');
    if (jc) jc.hidden = !fresh;
    each(r.querySelectorAll('[data-title]'), function(x){
      /* 목록 밖 서버 층(「번호가 같은 이슈」 `data-same`·「조수·기술지원에서 n」 `data-xtab`, 판단 28·16절) — 그 글로 서버가 거른
         조각일 때만 서 있고(서버가 이미 맞춘 행이라 다시 안 거른다), 글이 바뀌면 새 조각이 올 때까지 숨긴다. 단 「번호가 같은 이슈」
         행은 고친 글에도 맞으면 선 채 둔다 — 서버도 그 행을 어딘가(구획이나 끝 층)에 싣는다(이슈 #20145 판 3 리뷰). 「조수·
         기술지원에서 n」은 머리의 n 이 옛 글의 수라 숨긴다. 「번호가 같은 이슈」 행은 칸 안 수에 든다(이슈 #20659). 고친 글에도 맞아 남은
         행은 이 탭의 행(`data-same="tab"`)일 때만 든다 — 다른 탭·조수·기술지원 행은 새 조각에서 수 밖의 층으로 간다 */
      var lay = x.closest ? x.closest(LAYER) : null;
      if (lay) {
        var up = fresh || (!!q && !!lay.hasAttribute && lay.hasAttribute('data-same')
          && F.match(q, (x.getAttribute('data-ids') || '').split(' ').filter(Boolean), x.getAttribute('data-title')));
        lay.hidden = !up; x.hidden = !up;
        relFollow(x);
        if (up && lay.hasAttribute('data-same') && (fresh || lay.getAttribute('data-same') === 'tab')) sameN++;
        if (up) { aside++; shownRows.push(x); }   /* 일 한 줄의 「목록에 k건」은 보이는 층 행도 센다(서버 `work_filter` 와 같은 셈) */
        return;
      }
      /* 내 글로 선 행(`data-said`)은 서버가 그 글로 거른 목록이면 다시 거르지 않고, 치는 동안은 제목 + 줄 글로 거른다 */
      var ok = !q || (fresh && x.hasAttribute('data-said'))
        || F.match(q, (x.getAttribute('data-ids') || '').split(' ').filter(Boolean),
                   (x.getAttribute('data-title') || '') + ' ' + (x.getAttribute('data-said') || ''), x.getAttribute('data-first'));
      /* 비춘 묶음의 행 — 끝남 탭의 이슈라 수 밖이다. 같은 이슈가 위에 이미 섰으면(`data-panel-iid`) 거르는 동안 한 번만 보인다 */
      var mir = on && x.closest && !!x.closest('[data-mirror]');
      if (mir && x.getAttribute('data-panel-iid')) ok = false;
      x.hidden = !ok;
      relFollow(x);
      if (!ok) return;
      if (mir) aside++; else hit++;
      if (!x.hidden) shownRows.push(x);
      /* 차례별 접이(내 차례 「오래 끊긴 회차」) 안의 맞는 행은 접이를 편다 */
      var d = on && view === 'turn' && x.closest ? x.closest('details') : null;
      if (d && r.contains(d)) d.open = true;
    });
    each(r.querySelectorAll('[data-noiid],[data-gsub]'), function(x){ x.hidden = on; });    /* 멈춘 머지 큐와 안 닿는 PC 는 이슈가 아니다 */
    /* 묶음 머리의 갈래 수(「결정 1 · 이슈 3」·「오늘 2건 …」)는 서버가 센 것이라 그 글로 거른 목록일 때만 */
    each(r.querySelectorAll('[data-gby]'), function(x){ x.hidden = on && !fresh; });
    foldsWhileFiltering(r, on);
    /* 차례별 접이 — 안에 보이는 행이 없으면 손잡이째 숨긴다 */
    if (view === 'turn') each(r.querySelectorAll('details'), function(d){
      var rs = d.querySelectorAll('[data-title]'), some = false;
      each(rs, function(x){ if (!x.hidden) some = true; });
      if (rs.length) d.hidden = on && !some;
    });
    /* 묶음(뿌리 바로 아래 section 과 작업 탭의 `[data-groups]` 안 section) — 보이는 행이 없으면 숨기고, 수는 보이는 행 수(비우면 처음 값) */
    each([].concat([].slice.call(r.children || []), [].slice.call(r.querySelectorAll('[data-groups] section'))), function(sec){
      if (sec.tagName !== 'SECTION' || sec.hasAttribute('data-same') || sec.hasAttribute('data-xtab') || TAIL.some(function(a){ return sec.hasAttribute(a); })) return;
      var n = 0;
      each(sec.querySelectorAll('[data-title]'), function(x){ if (!x.hidden) n++; });
      sec.hidden = on && !n;
      /* 층 머리 — 그 아래(다음 머리 전까지) 보이는 행이 없으면 숨긴다 */
      each(sec.querySelectorAll('[aria-level="3"]'), function(h){
        var x = h.nextElementSibling, some = false;
        for (; x && !x.hasAttribute('aria-level'); x = x.nextElementSibling) if (!x.hidden) some = true;
        h.hidden = on && !some;
      });
      var pill = sec.querySelector('h2 .pill') || sec.querySelector('[data-gn]');
      if (!pill) return;
      if (!pill.hasAttribute('data-n0')) pill.setAttribute('data-n0', pill.textContent);
      pill.textContent = q ? String(n) : pill.getAttribute('data-n0');
    });
    /* 만든 순 — 보이는 행이 없는 만든 날 머리는 숨기고(머리 다음 행들이 그날 행이다), 다 숨으면 표(열 머리째)를 숨긴다 */
    if (view === 'made') {
      var day = null, seen = false;
      each(r.querySelectorAll('[data-mv-rows] > *'), function(x){
        if (x.hasAttribute('data-mv-day')) { if (day) day.hidden = !!q && !seen; day = x; seen = false; }
        else if (!(x.querySelector && x.querySelector('.mv-row') || x).hidden) seen = true;      /* 행은 감싸는 칸(`.mv-line`) 안의 링크다 */
      });
      if (day) day.hidden = !!q && !seen;
      var tbl = r.querySelector('[data-mv-tbl]');
      if (tbl) tbl.hidden = !!q && !hit;
    }
    var g = r.querySelector('[data-guides]'), a = guideLink(r);
    /* 차례별 「끝난 이슈까지 만든 순에서 보기」 줄의 수(`data-mn`)는 그 글(`data-mq`)의 수일 때만 — 글이나 칩이 바뀌면 서버 맞춤이 새
       수를 채울 때까지 숨긴다(링크 주소는 `data-keepq` 라 모듈이 고친다). 대기 「모두」 줄은 거르는 동안 숨는다 */
    var mn = r.querySelector('[data-mn]');
    if (mn) mn.hidden = mn.getAttribute('data-mq') !== q || chipped(r) !== want;
    each(r.querySelectorAll('[data-wmore]'), function(x){ x.hidden = on; });
    if (a) {
      /* 서버도 0건이면 0건 줄 단추가 같은 일이다(층 행만 서거나 답이 아직이면 0건 줄이 없다). 칩만 켜졌으면 찾을 글이 없다 */
      a.hidden = q ? fresh && !hit && !aside : on;
      if (q) {
        a.setAttribute('data-sw-q', q);
        a.setAttribute('href', (a.getAttribute('data-search') || '') + F.enc(q));
        var sp = a.querySelector('[data-gt]');             /* 글 자리 — 맨 span 은 앞의 아이콘(글꼴 리거처)이다 */
        if (sp) sp.textContent = '통합 검색에서 더 찾기 — 「' + q + '」';
      }
    }
    /* 길잡이 상자 — 거를 때만, 보이는 줄이 하나라도 있을 때만(빈 상자를 세우지 않는다) */
    if (g) {
      var any = false;
      each(g.children, function(c){ if (!c.hidden) any = true; });
      /* 칩만 켜진 서버 조각은 서버가 정한 대로(만든 순에도 0건이면 숨긴 채 온다) — 처음 값을 `data-h0` 에 둔다 */
      if (fresh && !q && g.getAttribute('data-h0') === null) g.setAttribute('data-h0', g.hidden ? '1' : '0');
      g.hidden = !on || !any || (fresh && !q && g.getAttribute('data-h0') === '1');
    }
    F.workLine(r, q, shownRows);                           /* 칸 아래 일 상태 한 줄(이슈 #20134 판단 46·56) */
    if (q) r.setAttribute('data-lq', q); else r.removeAttribute('data-lq');
    return hit;
  }
  /* 칸 안 수(판단 45) — 차례별은 화면 수(0건이면 서버가 그 글로 거르기 전엔 「+」), 더 받는 목록은 그 글로 센 서버 수(아니면 화면 수 + 「+」). 「번호가 같은
     이슈」 행(`sameN`)은 함께 센다(이슈 #20659). 목록 밖 층에 보이는 행이 있으면 `beside` 를 달아 모듈이 0건 줄을 켜지 않게 한다 */
  function count(q, hit){
    hit += sameN;
    var r = root(), t = view === 'turn' || !r ? null : r.getAttribute('data-wd-total'), o;
    if (chipped(r) && r.querySelector('[data-asked-fail]')) return {n: null};      /* 못 읽은 목록이다 — 0건이 아니다 */
    if (t !== null && (r.getAttribute('data-q') || '') === q) o = {n: parseInt(t, 10) || 0};
    /* 차례별도 화면에 맞는 행이 없고 서버가 이 글로 아직 안 걸렀으면 「0건+」 — 끝난 이슈는 서버만 아니, 답이 오기 전에 「없다」고 하지 않는다(이슈 #20645) */
    else o = view === 'turn' && (hit || !q || (r && (r.getAttribute('data-q') || '') === q)) ? {n: hit} : {n: hit, more: true};
    /* 제목이 맞는 다른 이슈(`data-xname` — 그 층에 맞은 전체 수, 이슈 #20645)는 목록에 행이 없을 뿐 맞은 이슈라 함께 센다 */
    var near = r && r.querySelector('[data-xname]');
    if (near && !near.hidden && (r.getAttribute('data-q') || '') === q) o.n += parseInt(near.getAttribute('data-xname'), 10) || 0;
    if (aside) o.beside = aside;
    if (chipped(r)) o.on = true;                           /* 글이 비어도 수를 낸다 */
    return o;
  }
  /* 지금 목록이 그 글로 걸러졌나 — 서버(`data-q`)든 화면(`data-lq`)이든 */
  function filteredFor(r, q){ return !!r && ((r.getAttribute('data-q') || '') === q || (r.getAttribute('data-lq') || '') === q); }
  /* ── 「내 요청」 칩(이슈 #20525 판 2) ── */
  /* 주소 쿼리 한 칸 — 값은 주소에 있던 글 그대로(`%XX`) 다룬다. 빈 값이면 뺀다 */
  function get(href, k){ var m = new RegExp('[?&]' + k + '=([^&#]*)').exec(href); return m ? m[1] : ''; }
  function param(href, k, v){
    href = href || '';
    var h = href.indexOf('#'), hash = h < 0 ? '' : href.slice(h);
    if (h >= 0) href = href.slice(0, h);
    var i = href.indexOf('?'), path = i < 0 ? href : href.slice(0, i);
    var ps = (i < 0 ? '' : href.slice(i + 1)).split('&').filter(function(p){ return p && p.split('=')[0] !== k; });
    if (v) ps.push(k + '=' + v);
    return path + (ps.length ? '?' + ps.join('&') : '') + hash;
  }
  /* want: 사람이 바란 칩 상태(주소와 같다). back: 되돌릴 자리 — 첫 누름 때의 목록 뿌리와 그 상태·주소 */
  var want = get(location.search || '', 'asked') === '1', back = null, pulls = 0;
  /* 주소와 링크의 `asked` 를 on 으로. k 는 되돌릴 자리(없으면 새로 켜거나 끈다). 만든 순은 차례를 안 적은 주소면 날 축이 만든 날 ↔ 보낸 날로
     바뀌니 `from` 을 빼고, 덧붙임 자리 `offset` 은 늘 뺀다. 번호 주소 꼴 글이 칸에 있으면 목록을 글 없이 받으니 주소의 `q` 도 뺀다 */
  function setAsked(on, k){
    var v = on ? '1' : '', u = param(location.pathname + (location.search || ''), 'asked', v);
    want = on;
    each(document.querySelectorAll('button[data-asked-set]'), function(b){ b.setAttribute('aria-pressed', on ? 'true' : 'false'); });
    if (view === 'made') {
      u = param(u, 'offset', k ? get(k.href, 'offset') : '');
      if (!get(u, 'order')) u = param(u, 'from', k ? get(k.href, 'from') : '');
    }
    if (JUMP.test(val())) u = param(u, 'q', k ? get(k.href, 'q') : '');
    /* 단계 칸 머리의 면 줄(web/stage.js 가 이 속성이 바뀌면 다시 읽는다) — 목록 탭 주소만 */
    var b = document.body, f = b && b.getAttribute ? b.getAttribute('data-faces') : null;
    if (f) try {
      b.setAttribute('data-faces', JSON.stringify(JSON.parse(f).map(function(x){
        return /^\/issues\?(t=|view=made)/.test(x[1]) ? [x[0], param(x[1], 'asked', v)].concat(x.slice(2)) : x;
      })));
    } catch (_) {}
    try { history.replaceState(history.state, '', u + (location.hash || '')); } catch (_) {}
    /* 거르기 글을 싣는 링크(`data-keepq`)와, 글은 안 싣는 제목 줄 탭·폰 「이 화면」의 보기 칸 */
    each(document.querySelectorAll('[data-keepq],a[data-wtab],a[data-fk=turn],a[data-fk=made],a[data-fk=list]'), function(x){
      if (x.tagName === 'A') x.setAttribute('href', param(x.getAttribute('href'), 'asked', v));
      else if (x.tagName === 'OPTION') x.value = param(x.value, 'asked', v);
    });
    each(document.querySelectorAll('form input[name=back]'), function(x){
      if (!x.closest('[data-pane]') && /^\/issues\?/.test(x.value || '')) x.value = param(x.value, 'asked', v);
    });
  }
  function toggle(on){
    var r = root();
    /* 그새 다른 받기가 칩 목록을 세웠으면 그 목록이 되돌릴 자리다 — 첫 누름 때를 들고 있으면 못 받았을 때 걸러진 목록 위에 꺼진 칩이 남는다 */
    if (!back || back.root !== r) back = {root: r, on: chipped(r), href: location.pathname + (location.search || '')};
    setAsked(on);
    if (r) r.setAttribute('aria-busy', 'true');
    api.redraw();                                          /* 옛 수(「만든 순에서 보기 — n건」)를 숨긴다 */
    /* 쉬는 시간을 건너뛴다 — 주소·링크의 글도 지금 글로 맞고, 받기는 한 번이다. 번호 주소 꼴은 모듈이 안 받으니 글 없이 직접 받는다 */
    if (JUMP.test(val())) pull('').then(function(){ api.redraw(); }); else api.flush();
  }
  /* 목록 받기가 끝났고 더 새 받기가 없다 — 바란 목록이 섰나 본다. 안 섰으면 첫 누름 앞으로 되돌린다 */
  function settled(){
    var k = back, r = root();
    if (!k) return;
    back = null;
    if (r) r.removeAttribute('aria-busy');
    if (r !== k.root && chipped(r) === want) return;
    var lost = k.on !== want;                              /* 켰다 끈 뒤 못 받았으면 칩은 이미 처음 상태다 — 주소(`from`)만 되돌린다 */
    setAsked(k.on, k);
    if (lost && window.wdFresh && window.wdFresh.toast) window.wdFresh.toast('내 요청 필터를 못 받았다');
  }
  /* 그 보기의 목록 받기 — 약속은 목록이 갈렸거나 못 받은 뒤에 풀린다 */
  function pull(q){
    var n = ++pulls, p = view === 'made' ? window._mvRefresh && window._mvRefresh(q) : window._wfRefresh && window._wfRefresh(q);
    return Promise.resolve(p).then(function(){
      if (n !== pulls) return;
      if (!q) lost = root();
      settled();
    });
  }
  function server(q){
    if (JUMP.test(q)) return null;                       /* 번호 주소 꼴 — Enter 만 서버에 맡긴다(머리말) */
    /* 몸통 밖 빠른 등록 폼의 돌아올 자리도 지금 글로(목록 안 폼은 몸통 조각이 함께 갈린다) */
    each(document.querySelectorAll('form input[name=back]'), function(b){
      if (!b.closest('[data-pane]') && /^\/issues\?/.test(b.value || '')) b.value = F.withQ(b.value, q);
    });
    return pull(q);
  }
  /* 맨 위 행의 이슈 상세 — 번호를 그대로 친 이슈가 목록에 있으면 그 행(판단 39), 아니면 보이는 행이 먼저, 없으면 접힌
     자리(접힌 「오래 끊긴 회차」 등)의 첫 행. 행은 차례별 `[data-nav-item]`·그 밖 `.row` 이고 열쇠(`data-key`)가 있는 것만. 차례별 행은 본문 링크(`data-nav-main`)의 주소를 그대로 쓴다 — 대화(`/talk`)나
     다른 이슈의 결정 카드(`/talk#dec`)일 수 있어 상세 꼴로만 찾으면 숨은 행 동작(`#launch`·다른 이슈의 `#idec`)이 잡힌다(이슈 #20027 →
     #20145). 이슈로 안 가는 본문 링크(세션 목록·머지 큐)는 고르지 않는다 */
  function topIssue(q){
    var r = root(), rows = r ? r.querySelectorAll('[data-nav-item][data-key], .row[data-key]') : [], hid = null, mir = null;
    var m = /^#?(\d+)$/.exec(q), exact = m && r ? r.querySelector('[data-key="issue-' + m[1] + '"]') : null;
    /* 서버 조각의 「번호가 같은 이슈」 층(`data-same`)은 사슬 표시 이슈처럼 번호가 달라도 그 번호의 이슈다 — 정확 일치보다 먼저 */
    var same = m && r ? r.querySelector('[data-same] [data-key]') : null;
    if (same && !same.hidden) exact = same;
    if (exact && !exact.hidden) rows = [exact];
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].hidden) continue;                        /* 화면 거르기가 숨긴(안 맞는) 행 */
      /* 펼친 자리의 자식 행(이슈 #20284) — 부모의 관련 이슈지 걸린 행이 아니다. 숨은 자리 안에 있으면 남의 부모 아래 이슈로 간다 */
      if (rows[i].closest && rows[i].closest('[data-rel-of]')) continue;
      /* 「낱말 일부만 맞는 이슈」는 추측이라 Enter 가 고르지 않는다 — 다른 맞는 행이 없으면 통합 검색 창이다(이슈 #20645) */
      if (rows[i].closest && rows[i].closest('[data-xpart]')) continue;
      /* 비춘 묶음의 끝난 이슈는 이 탭의 행이 다 안 맞을 때만 — 서버 조각에서도 뒤의 층이다 */
      var far = rows[i].closest && rows[i].closest('[data-mirror]');
      if (far && mir) continue;
      /* 만든 순 행은 행 자체가 상세 링크다(`a.mv-row`) */
      var links = rows[i].matches('a[href]') ? [rows[i]] : rows[i].querySelectorAll('a[href]'), to = '';
      for (var j = 0; j < links.length && !to; j++) {
        var h = links[j].getAttribute('href'), main = links[j].getAttribute('data-nav-main') !== null || !!(links[j].closest && links[j].closest('[data-xname],[data-xbody]'));   /* 본문 층 행은 본문 링크 표식이 없어도 본문 링크다 */
        if (/\/issues\/\d+(?:[?#]|$)/.test(h) || (main && /\/issues\/\d+\/talk(?:[?#]|$)/.test(h))) to = h;
      }
      if (!to) continue;
      if (far) { mir = to; continue; }
      if (rows[i].offsetParent !== null) return to;
      if (!hid) hid = to;
    }
    return hid || mir;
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
      if (q) setFold(true);                                  /* 걸린 필터는 접지 않는다 */
      if (JUMP.test(q) && !firstJump(q)) return {n: null};   /* 번호 주소 꼴은 목록을 그대로 둔다(처음 이슈 번호 `#N` 만 화면이 거른다) */
      unfilter(q);
      var hit = localFilter(q);
      /* 동작 판을 연 행을 숨겼으면 판을 닫는다(flow.js, 이슈 #20145) — 주소 q 로 그린 쪽을 처음 붙일 때는 안 부른다 */
      if (ready && window._wfFollow) window._wfFollow();
      return count(q, hit);
    },
    server: server,
    top: top,
    url: function(q){ if (JUMP.test(q)) return false; faceQ(q); return true; },
    /* 칠할 이름 — 보이는(걸린) 행 안 `data-wd-name`(차례별 제목 칸·만든 순 첫 줄). 걸린 낱말을
       모듈이 `wd-filter`(--mark-bg)로 칠한다. 서버 조각이 갈려도 모듈이 apply 뒤 다시 부른다.
       칸의 번호 낱말이 그 행이 든 일의 처음 이슈 번호(`data-first`, 글자 그대로 같을 때만)면 구성원 행의 꼬리 값 「처음 이슈 #N」
       (`.wf-v[data-v="first"]`, 이슈 #20284)도 칠한다 — 제목·번호에 그 글자가 없는 행이 왜 걸렸는지 줄마다 보이게(이슈 #20134 판단 46·58). 처음 이슈 행 제 번호는 제목 칸이 칠한다 */
    names: function(q){
      var r = root(), out = [], ws = F.words(q);
      if (r) each(r.querySelectorAll('[data-title]'), function(x){
        if (x.hidden) return;
        each(x.querySelectorAll('[data-wd-name]'), function(e){ out.push(e); });
        var f = x.getAttribute('data-first');
        if (f && ws.indexOf(f) >= 0) each(x.querySelectorAll('.wf-v[data-v="first"]'), function(e){
          if (String(e.textContent || '').indexOf(FIRST_FRAG + f) === 0) out.push(e);
        });
      });
      return out;
    },
    /* 서버가 느슨하게 맞춘 낱말(뿌리 `data-qw` — 조사를 떼고 붙여 쓴 말을 가른 글, 이슈 #20645)도 칠한다 — 그 글로 거른 목록일 때만 */
    words: function(q){
      var r = root(), w = r && (r.getAttribute('data-q') || '') === q ? r.getAttribute('data-qw') : null;
      return w ? F.words(w) : [];
    },
    /* 0건 줄은 몸통 안에 있다(몸통과 함께 갈린다). 뿌리 `data-wd-nozero`(「내 요청」 칩을 못 읽은 몸통)면 켜지 않는다 */
    zero: function(){ var r = root(); return !r || r.hasAttribute('data-wd-nozero') ? null : r.querySelector('[data-wd-fzero]'); }
  });
  if (want && !val()) api.redraw();                        /* 주소 `asked=1` 로 연 쪽 — 모듈은 글이 있을 때만 처음 수를 낸다 */
  ready = true;
  if (val()) setFold(true);                       /* 브라우저가 되살린 글 — 서버는 빈 칸으로 그렸다 */
  window._wfUnfold = function(t){ if (t === inp) setFold(true); };      /* `f`(web/keys.js)·하단 「검색」(web/findpress.js)·＋ 「필터 칸」(web/fab.js)이 접힌 칸을 편 뒤 초점을 준다 */
  window._wfFold = function(t){ if (t === inp && !val()) setFold(false); };   /* 빈 채 끝난 찾기가 되접는다(web/findpress.js) */
  document.addEventListener('click', function(e){
    /* 칸 끝의 지우기·닫기 — 지우기는 공용 모듈(web/filterbox.js)이 글을 비운 뒤라, 폰이면 줄까지 접는다(한 번에 끝난다) */
    var b = e.target && e.target.closest ? e.target.closest('[data-wf-fold] [data-wd-fclear],[data-wf-fclose]') : null;
    if (!b || val() || !window.matchMedia || !window.matchMedia('(max-width:1179px) and (pointer:coarse)').matches) return;
    inp.blur();
    setFold(false);
  });
  /* 덧붙인 행·갈아 낀 뿌리에도 지금 글로 화면 거르기를 건다(madelist.js 「다음 100건」, flow.js 조각 갱신). 글이 비어도 돈다 —
     앞 글의 서버 층(`data-same`·`data-xtab`)을 숨겨야 한다 */
  window._wfindApply = function(){
    if (JUMP.test(val()) && !firstJump(val())) return;
    unfilter(val());
    localFilter(val());
  };

  /* 만든 순 「전체」인가 — 글로 센 수가 검색 창이 말한 수와 같은 곳이다(처리된 순은 처리 사건이 있는 이슈만 선다) */
  function madeAll(){
    var s = location.search || '';
    return view === 'made' && !['state', 'archived', 'report', 'from'].some(function(k){ return get(s, k); }) && get(s, 'order') !== 'done';
  }
  window._wfHere = {
    name: '이슈 목록',
    asked: function(){ return want; },
    /* 잠시 보는 저장소(`?repo=`) — 기억한 저장소는 쿠키가 싣는다 */
    repo: function(){ try { return decodeURIComponent(get(location.search || '', 'repo').replace(/\+/g, ' ')); } catch (_) { return ''; } },
    /* 이 목록이 그 글로 거르나 — 번호 주소 꼴과 번호뿐인 글은 바로 가기 몫이다(서버 `searchstream._here` 와 같은 갈래) */
    finds: function(q){ return !JUMP.test(q) && q.split(/\s+/).some(function(w){ return w && !/^#?\d+$/.test(w); }); },
    apply: function(q){
      if (madeAll()) { setFold(true); api.set(q); return; }
      var u = param(location.pathname + '?view=made', 'repo', get(location.search || '', 'repo'));
      /* 제목 줄 탭처럼 링크를 누른다 — 폰 단계 껍데기 안에서 주소만 바꾸면 이력이 안 쌓여 뒤로 가기가 보던 목록을 건너뛴다 */
      var a = document.createElement('a');
      a.href = F.withQ(param(u, 'asked', want ? '1' : ''), q);
      a.hidden = true;
      document.body.appendChild(a);
      a.click();
      a.remove();
    }
  };

  /* ⋯ 의 「내 요청만 보기」, 켜진 목록 맨 위 줄과 빈 목록의 끄기(새 탭·가운데 단추는 링크대로) */
  document.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target : null, b = t && t.closest('button[data-asked-set]'), a = !b && t && t.closest('a[data-asked-off]');
    if ((!b && !a) || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    var d = b && b.closest('details.rowmenu'), s = d && d.querySelector('summary');
    if (d) { d.removeAttribute('open'); if (s) s.focus({preventScroll: true}); }      /* 열린 메뉴는 목록 갈기를 세운다 */
    toggle(b ? !want : false);
  });
  /* 길잡이 「통합 검색에서 더 찾기」 줄 — 그 자리에서 검색 창(0건 줄 단추는 모듈이 한다) */
  document.addEventListener('click', function(e){
    var a = e.target && e.target.closest ? e.target.closest('[data-guides] a[data-sw-q]') : null;
    if (!a || e.defaultPrevented || !window._sw || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    window._sw.open(null, {q: a.getAttribute('data-sw-q')});
  });
})();
