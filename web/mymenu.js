/* 내 메뉴 고치기(`/settings/menu`, 이슈 #1647 설계 6.6) — 이 화면에만 인라인으로 싣는다(셸 묶음 밖). `ROWMENU_JS` 뒤에 선다.
   서버(`mymenu_page.py`)가 두 목록을 다 그렸고, 이 스크립트는 행 요소를 두 목록 사이로 옮기며 초안을 든다. 초안은 「내 메뉴」
   목록 안 행의 차례 그 자체다 — 따로 든 배열이 없어 화면과 초안이 갈릴 자리가 없다. 저장값은 뿌리 `data-saved`.

   맡는 동작(decisions.md 판단 번호):
   - 초안과 저장값을 견줘 「바꾼 것 버리기」·저장 단추·저장 줄 글을 맞춘다. 초안은 이 기기에 남아 돌아오면 다시 선다(이슈 #20683) —
     떠날 때 `beforeunload` 경고(54)는 남기지 못한 때만이다.
   - 넣기는 내 메뉴 끝, 넣은 행 `.mm-just`(다음 동작 때 걷힘), 초점은 「도구 모두 안」의 같은 차례 「넣기」(59).
     빼기는 행을 `data-i` 차례로 제 묶음에 돌려놓고(꺼진 행은 떼어 메모리에 둔다 — 「바꾼 것 버리기」가 되살린다),
     초점은 내 메뉴의 같은 차례 「빼기」, 목록이 비면 빈 상태 첫 단추(59).
   - 매 변경 뒤 미리보기 줄·끊는 줄 둘·배지 둘·빈 상태와 제안을 다시 그린다(47·52·57·58·61). 끊는 줄 자리는 서버와 같은
     규칙이다(`cuts`) — 첫 줄은 하단 탭 넷째 행 바로 뒤, 꺼진 행은 세지 않고 저절로 행은 시트 바닥 칸으로 센다.
   - 저절로 선 대화·기술지원·녹음한 생각(이슈 #20485 판단 63, 대화는 #20544, 녹음한 생각은 #20744): 초안이 `autoOn` 을 채우면 그 행이 앞 화면
     (「이슈」, 녹음한 생각은 「회의록」) 바로 뒤 저절로 행(`.mm-auto`)으로 서고,
     초안·셈·하단 탭·끌기에 들지 않는다. 「숨기기」·「내 메뉴 끝에 넣기」는 숨기기·넣기와 같은 초안 바꿈이다. 꺼진 「넣기」(65)는
     까닭 줄을 펴고 접는다. 폰 판정에서는 행을 길게 눌러 행 메뉴를 연다(24·51).
   - 저장 줄(30): 바뀐 것이 없으면 제자리(`data-idle`), 상태 글은 「바꾼 것」 목록(`changes`·`statText`), 600 밑 폭은 펼침
     `details.mm-chg`. 마지막 동작 글은 읽기 칸 `.mm-say` 가 읽는다.
   - 「모두 빼기」는 초안만 비운다(34·56), 제안 단추는 30일 연 날로 초안을 채운다(16·17).
   - 행 메뉴(12): `ui.MOVE_ITEMS` 누름을 받아 옮기고 메뉴를 닫은 뒤 그 행의 ⋯ 로 초점. 끝 칸 `disabled` 는 `rowmenu.js` 가 열릴
     때 부르는 `window._reorder.sync` 고리로 잰다 — 이 화면엔 reorder.js 의 끌기 목록 표식이 없어 그쪽이 고리를 안 심으니 여기서
     심되, 이미 있으면 덮지 않는다.
   - 끌기(46): 손잡이를 누르는 즉시. 자리 옮김(옮기기·넣기·빼기)은 300ms FLIP, 줄인 움직임이면 끔.
   - 저장(33·49·63·64): 화면 안 요청. 성공하면 같은 주소를 `?saved=1` 로 다시 열고(설계 6.6 — 판단 63 좁힘), 실패면 초안을 둔 채
     연결 실패와 거절을 가른 실패 칸을 편다. 토스트(33·65·74)는 서버가 그리고, 한 번 쓰는 쿼리는 여기서 지운다(toast_url.js 는
     고치지 않는다).
   - 세는 중(50·60): 셈 JSON 을 다시 불러 숫자 칸만 제자리에 채운다(초안 보존 — 카드를 갈아 끼우지 않는다).
   - 「도구 모두 안」(이슈 #20252): 행을 끌거나 ⋯ 옮기기로 차례를 바꾼다. ↑·↓ 와 끌기는 묶음 끝을 넘어 옆 묶음으로 가고(묶음 옮김),
     맨 위로·맨 아래로는 제 묶음 안이다. 옮긴 행은 `data-g`·`data-gl` 을 새 묶음으로, `data-i` 를 이웃 사이 값으로 고친다 — 내 메뉴에
     든 행의 자리(`data-i`)를 흔들지 않아 빼기가 여전히 제자리로 돌아간다. 「도구 모두에서 숨기기」는 행을 숨긴 화면 목록으로,
     「되살리기」는 `putBack` 으로 제 묶음 자리로. 「기본 차례로」는 행마다 서버가 그린 기본 자리(`data-dg`·`data-di`)로 돌린다.
     묶음 고치기(이슈 #20514)는 묶음 머리와 카드 바닥에서 한다 — 이름 바꾸기, 위로·아래로, 더하기, 지우기(든 화면은 이웃 묶음 끝으로),
     행 메뉴 「다른 묶음으로」. 묶음 차례의 초안은 상자 차례, 이름의 초안은 목록의 `data-gl` 이고 지운 묶음은 상자가 없는 공장 열쇠다.
     차례 초안은 행의 `data-g`·`data-i` 를 묶음마다 모은 것(`toolsState`)이고, 처음 연 값과 다를 때만 저장 몸 `tools` 에 싣는다
     (기본 차례에 숨김이 없으면 빈 글 — 서버가 행을 지운다).

   `web/reorder.js`·ui.py 끌기 주석에서 옮긴 함정 다섯:
   1. 포인터 capture 는 손잡이가 아니라 목록(안정 노드)에 건다 — 행은 끄는 동안 DOM 에서 옮겨 다닌다.
   2. pointerId 를 대조한다 — 두 번째 손가락이 끌기를 가로채지 않게.
   3. move·up·cancel 은 window 에서 받는다 — capture 를 못 잡은 엔진에서도 window 는 받는다.
   4. `pointercancel` 은 되돌림이지 저장이 아니다(이슈 #149) — 브라우저·OS 가 손짓을 가져간 것이지 손을 뗀 게 아니다.
   5. 목록의 `lostpointercapture` 도 되돌림으로 받는다 — up 뒤에 오는 것은 끌기가 이미 끝나 아무 일도 안 한다.
   그 밖: 우클릭·보조 포인터는 무시, `touch-action:none` 은 손잡이에만(mymenu.css), 가장자리 자동 스크롤은 창 기준.

   주소 글자를 쓰지 않는다 — 저장은 서버가 그린 `form.action`, 셈은 뿌리 `data-days-url` 에서 읽는다(경로 접두 그물). */
(function(){
  'use strict';
  // 손맛 값 — decisions.md 8절(끌기 자동 스크롤은 web/reorder.js edge() 와 같은 값)
  var EDGE = 90, EDGE_MAX = 26, TICK = 16, HAP = 10;
  var GRACE = 10000;                 // 저장 되돌리기 유예 10초(판단 33)
  var POLL_MS = 600, POLL_N = 15;    // 세는 중 다시 부르기 — 약 9초 안에 안 끝나면 못 셈으로 본다
  var TAB = 4, LOW = 8;              // 폰 하단 탭 넷, 다섯째~여덟째는 메뉴 시트 바닥(판단 26·51)
  var NARROW = 600;                  // 뿌리 폭이 이보다 좁으면 짧은 글(판단 45·67)
  var Y_KEY = 'wd.mymenu.y', SKIP_KEY = 'wd.mymenu.skipped';
  // 서버(mymenu_page.CUT·NOTE·DAYS_SR)와 같은 글 — 서버가 안 그린 상태로 바뀔 때 여기서 세운다(시험이 짝을 잰다)
  var CUT = '폰 하단 탭은 여기까지 · 메뉴 시트 맨 아래 줄: ', CUT_TOP = '여기부터 메뉴 시트에서 그 위 줄';
  // 첫 화면(이슈 #20010) — mymenu_page.HOME_* 와 같은 글
  var HOME_ON = '첫 화면으로', HOME_OFF = '첫 화면 풀기';
  var HOME_TAIL_ON = '관제소 주소와 홈 화면 앱을 열면 이 화면이 뜬다', HOME_TAIL_OFF = '행 ⋯ 메뉴의 「첫 화면으로」로 고른다';
  var DAYS_FAIL = '30일 연 날을 세지 못했다 — 숫자 없이도 고르기와 저장은 된다', DAYS_SR_FAIL = '못 셌다';

  /* ── 순수 함수(DOM 없음 — tests/test_mymenu_js.py 가 node 로 잰다) ── */
  // 받침 판정은 마지막 글자가 한글이면 받침 유무, 아니면 「을(를)」
  function jo(label){
    var s = String(label), c = s.charCodeAt(s.length - 1);
    if (!(c >= 0xAC00 && c <= 0xD7A3)) return '을(를)';
    return (c - 0xAC00) % 28 ? '을' : '를';
  }
  // 시작 제안(판단 16·17) — 문턱 이상만, 연 날 많은 순, 같으면 지금 메뉴 차례(`i`)
  function suggest(rows, min){
    return rows.filter(function(r){ return typeof r.days === 'number' && r.days >= min; })
      .sort(function(a, b){ return (b.days - a.days) || (a.i - b.i); })
      .map(function(r){ return r.p; });
  }
  // 빈 상태 제안 칸(판단 61) — `min` 은 뿌리 `data-sug-min`(서버 SUGGEST_MIN)
  function sugCopy(state, picked, min){
    if (state === 'counting') return { btn: null, meta: '30일 연 날을 세는 중이라 제안은 아직 없다 — 아래 목록에서 넣을 수 있다' };
    if (state !== 'ok') return { btn: null, meta: '30일 연 날을 세지 못해 제안이 없다 — 아래 목록에서 넣는다' };
    if (!picked.length) return { btn: null, meta: '30일 중 ' + min + '일 이상 연 화면이 없다 — 아래 목록에서 넣는다' };
    return { btn: '30일 중 ' + min + '일 이상 연 ' + picked.length + '화면으로 채우기',
      meta: picked.map(function(x){ return x.label + ' ' + x.days + '일'; }).join(' · ') + ' — 채운 뒤 저장해야 메뉴가 바뀐다' };
  }
  function where(n){ return n <= TAB ? '폰 하단 탭 안' : n <= LOW ? '폰 하단 탭 밖, 메뉴 시트 맨 아래 줄' : '폰 하단 탭 밖, 메뉴 시트 맨 아래 줄 위'; }
  // 넣은 뒤 저장 줄 글 — `nth` 는 서는 칸 차례(꺼진 행은 세지 않는다)
  function msgIn(label, nth){
    return { short: label + jo(label) + ' ' + nth + '째에 넣었다',
      long: '「' + label + '」' + jo(label) + ' 내 메뉴 ' + nth + '째에 넣었다 — ' + where(nth) + '. 저장 전' };
  }
  // 뺀 뒤 저장 줄 글 — 묶음 이름이 없으면 꺼진 행 꼴
  function msgOut(label, groupLabel){
    return { short: label + jo(label) + ' 뺐다',
      long: '「' + label + '」' + jo(label) + ' 뺐다' + (groupLabel ? ' — 「도구 모두」 ' + groupLabel + ' 묶음으로 돌아간다' : '') + '. 저장 전' };
  }
  // 셋째 값은 저절로 선 기술지원 행 수(이슈 #20485 판단 63 — 서버 _mine_card 와 같은 글)
  function badge(standing, off, auto){ return standing + '칸' + (off ? ' · 꺼짐 ' + off : '') + (auto ? ' · 저절로 ' + auto : ''); }
  // 연결 실패와 5xx 둘 다(판단 74) — 남는 것과 할 일을 사람 말로
  function failConn(){ return '저장하지 못했다 — 관제소가 지금 저장을 받지 못했다. 고친 이름과 묶음은 이 화면에 그대로 있으니 다시 저장한다'; }
  function failReject(reason){ return '저장하지 못했다 — 콘솔이 받지 않았다(' + reason + '). 고친 것은 이 화면에 남아 있다.'; }
  // 첫 화면을 고른/푼 뒤 저장 줄 글(이슈 #20010)
  function msgHome(label, on){
    return on ? { short: label + jo(label) + ' 첫 화면으로', long: '「' + label + '」' + jo(label) + ' 첫 화면으로 골랐다 — ' + HOME_TAIL_ON + '. 저장 전' }
      : { short: '첫 화면을 풀었다', long: '첫 화면을 풀었다 — 관제소 주소를 열면 이슈 화면이 뜬다. 저장 전' };
  }
  // 저장 몸 — `p` 는 차례 있는 반복 칸, `n` 은 그 수(서버가 목록 꼴을 잰다, 설계 6.8), `home` 은 첫 화면(빈 값은 고르지 않음),
  // `tools` 는 「도구 모두」 차례·숨김 JSON(이슈 #20252 — 글자가 아니면 안 싣는다, 빈 글은 기본 차례로), `names` 는 메뉴 이름 JSON
  // (이슈 #20485 — 같은 규칙, 빈 글은 행을 지워 공장 이름으로)
  function body(token, paths, home, tools, names){
    var q = new URLSearchParams();
    q.append('token', token);
    q.append('n', String(paths.length));
    paths.forEach(function(p){ q.append('p', p); });
    if (typeof home === 'string') q.append('home', home);
    if (typeof tools === 'string') q.append('tools', tools);
    if (typeof names === 'string') q.append('names', names);
    return q.toString();
  }
  /* ── 이름(이슈 #20485 판단 5·6·49·67·68, 짧은 이름 칸과 「남겨 둔다」 사람 결정) ── */
  // 파이썬 `str.isspace()` 글자 — 서버 `" ".join(s.split())` 와 같은 갈래. JS `\s` 는 U+FEFF 도 공백으로 보아 쓰지 않는다
  var WS = /[\t\n\v\f\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/;
  var ODD = /[\p{Cc}\p{Cs}\p{Zl}\p{Zp}]/u;      // mylinks._odd 와 같은 갈래(제어·대리·줄 가름·문단 가름)
  var FIXED = ['검색', '메뉴'];                   // 하단 탭에 늘 서는 두 칸 — mymenu.FIXED_TAB_WORDS
  // 정규화(판단 68) — 서버 `mymenu.norm_name` 과 같은 결과. 거절이면 `err`
  function normName(raw){
    var s = String(raw == null ? '' : raw);
    var v = s.normalize('NFC').split(WS).filter(function(x){ return x; }).join(' ');
    return { v: v, err: ODD.test(s) ? '줄바꿈·제어 글자는 넣지 않는다' : '' };
  }
  function cp(v){ return Array.from(v).length; }
  function batchim(v){
    var s = String(v), c = s.charCodeAt(s.length - 1);
    return c >= 0xAC00 && c <= 0xD7A3 ? (c - 0xAC00) % 28 : -1;      // -1 한글 아님, 0 받침 없음, 8 ㄹ
  }
  function iga(v){ var b = batchim(v); return b < 0 ? '이(가)' : b ? '이' : '가'; }
  function ro(v){ var b = batchim(v); return b < 0 ? '(으)로' : b && b !== 8 ? '으로' : '로'; }
  // 서버 `str.casefold()` 와 같은 접기 — 겹침을 대소문자 없이 견줄 열쇠. JS `toLowerCase()` 는 ß·ẞ·ﬁ 를 펴지 않고 끝 시그마(ς)를
  // 남겨, 글자마다 작게·크게·작게 돌린 뒤 시그마를 하나로 모은다. 점 없는 ı 는 casefold 가 두고, 체로키 작은 글자는 큰 글자로 접는다
  var CHEROKEE = /[\uab70-\uabbf\u13f8-\u13fd]/g;
  function fold(v){
    return Array.from(String(v == null ? '' : v)).map(function(c){
      if (c === '\u0131') return c;
      return c.toLowerCase().toUpperCase().toLowerCase().replace(/\u03c2/g, '\u03c3').replace(CHEROKEE, function(y){
        var k = y.charCodeAt(0);
        return String.fromCharCode(k >= 0xab70 ? k - 0xab70 + 0x13a0 : k - 8);
      });
    }).join('');
  }
  function takenText(v){ return '「' + v + '」' + iga(v) + ' 이미 메뉴에 있다 — 다른 이름을 적는다'; }
  // 고치는 칸 하나의 잘못 — 길이, 다른 화면과 겹침(`taken` 은 `fold` 열쇠, `own` 과 대소문자 없이 같으면 겹침을 보지 않는다)
  function nameProblem(v, own, taken, max){
    if (cp(v) > max) return max + '자까지 적는다';
    var k = fold(v);
    if (v && k !== fold(own) && taken[k]) return takenText(v);
    return '';
  }
  // 이름 칸 아래 줄의 줄 수 알림(판단 49·67, 계획 「시안 밖」) — `o = {slot, lines, sheet, rail, short, tl, name}`. `lines` 는 하단 탭
  // 칸 줄 수, `sheet`·`rail` 은 메뉴 시트 칸·좁은 레일 줄 수, `short` 는 하단 탭 짧은 이름, `tl` 은 이 이름에 밀리는 공장 짧은 이름
  var SHORT_TIP = ' — 아래 짧은 이름 칸에 적으면 하단 탭에는 그 이름이 선다';
  var ALL_SEEN = '에서 두 줄로 선다 — 다 보인다';
  function fitNote(o){
    if (o.slot) {
      if (o.short) return ['', '하단 탭에는 짧은 이름 「' + o.short + '」' + iga(o.short) + ' 선다' + (o.rail > 1 ? ' · 좁은 레일' + ALL_SEEN : '')];
      var tl = o.tl && o.name !== o.tl ? ' — 공장 짧은 이름 「' + o.tl + '」 대신 이 이름이 선다' : '';
      if (!(o.lines > 1)) return ['', '폰 하단 탭 한 줄에 든다' + tl];
      return ['warn', (o.lines === 2 ? '폰 하단 탭에서 두 줄로 선다' : '폰 하단 탭에서는 두 줄까지만 보이고 뒤는 말줄임') + tl + SHORT_TIP];
    }
    var at = [];
    if (o.sheet > 1) at.push('폰 메뉴 시트');
    if (o.rail > 1) at.push('좁은 레일');
    return ['', at.length ? at.join('·') + ALL_SEEN : ''];
  }
  // 미리보기에서 두 줄이 된 이름들의 꼬리 글 — 팀이 잠근 이름에는 짧은 이름 칸이 안 열리니 그리로 보내지 않는다(이슈 #20622)
  function pvTail(open, locked){
    return '이 폰 하단 탭에서 두 줄로 선다 — 칸 한 줄에는 한글 4자 안팎이 든다. '
      + (!open ? '팀이 잠근 이름이라 여기서는 못 줄인다' : (locked ? '잠기지 않은 이름은 ' : '') + '짧은 이름 칸에 적거나 그대로 저장해도 된다');
  }
  // 짧은 이름 칸 아래 줄 — 0 은 빈 칸
  function shortNote(lines){ return !lines ? ['', ''] : lines > 1 ? ['warn', '폰 하단 탭에서 두 줄로 선다'] : ['', '한 줄에 든다']; }
  /* ── 팀에 건 이름(이슈 #20622) — 차례와 판정은 서버 `mymenu.heard`·`clashes`·`_tools_clashes`, 표지와 ⋯ 는 `teamnames_view.Seat`·`mymenu_page._name_mi`
     와 같다(짝 시험이 잰다). `own` 은 내 이름, `tn`·`tmode` 는 팀 이름과 방식(없으면 빈 글), `fac` 는 공장 이름이다 ── */
  // 서는 이름 — 잠금, 내 이름, 팀 기본값, 공장 이름
  function stand(own, tn, tmode, fac){ return tmode === 'lock' ? tn : own || (tmode ? tn : fac); }
  // 칸에 적은 글 → 담을 내 이름. 이미 담긴 글 그대로면 그대로, 비우면 설 이름(`base` — 팀 이름, 없으면 공장 이름)과 같으면 빈 글(따른다)
  function ownText(v, own, base){ return v === own || v !== base ? v : ''; }
  // 이름 곁 표지 `[클래스, 아이콘, 글]` — 팀 값이 없으면 null
  function markOf(own, tn, tmode){
    return !tmode ? null : tmode === 'lock' ? ['lock', 'lock', '팀이 잠갔다'] : !own ? ['def', 'group', '팀 기본값']
      : ['own', 'group', own === tn ? '팀 이름과 같다' : '팀 이름 ' + tn];
  }
  // ⋯ 의 이름 구획과 팀 구획 — 머리 글(빈 글이면 접는다), 「~ 이름으로」가 서나, 팀 구획의 상태와 단추 글
  function nameMenu(own, tn, tmode, fac, admin){
    var label = stand(own, tn, tmode, fac), locked = tmode === 'lock', wins = !!tmode && !locked && !!own;
    var back = !!fac && label !== fac && !(wins && tn === fac);
    return { locked: locked, tname: wins, unname: back && !locked,
      head: (wins && !admin && tn !== label ? ['팀 이름 ' + tn] : []).concat(back ? ['공장 이름 ' + fac] : []).join(' · '),
      st: tmode ? (locked ? '잠금' : '팀 기본값') + ' 「' + tn + '」' : '', set: tmode ? '팀 값 바꾸기' : '팀에 걸기' };
  }
  // 잠긴 까닭 줄 끝 — 풀리면 돌아올 내 이름과 짧은 이름
  function keepText(own, tn, tab){
    var t = (own && own !== tn ? ['내 이름 「' + own + '」'] : []).concat(tab ? ['짧은 이름 「' + tab + '」'] : []).join(', ');
    return t && t + ' — 풀리면 돌아온다';
  }
  // 그 화면에 서는 글 `v` 가 팀 이름인가(서버 `_from_team`)
  function fromTeam(r, v){ return !!r.tmode && fold(r.tn) === fold(v) && (r.tmode === 'lock' || !r.name); }

  // 겹침(판단 6·60, 짧은 이름은 앞 넷만 — 「남겨 둔다」 사람 결정) — 서버 `mymenu.clashes` 와 같은 결과 `[[겹친 글, 내가 지은 쪽, 다른 쪽]]`. `rows` 는 모집단 차례의
  // `{p, fl, name, tab, tl, tn, tmode}`(내 이름·짧은 이름·팀 값은 없으면 빈 글), `slots` 는 하단 탭 앞 넷. 「검색」·「메뉴」는 다른 쪽이 빈 글이다. 겹침은 서는 이름으로
  // 재고, 잠겨 쉬는 내 이름은 안 센다. 팀 값이 있는 칸에서 고른 공장 이름은 지은 것이지만 공장 이름만 서는 화면과는 재지 않는다
  function clashList(rows, slots){
    var low = fold, n = {}, t = {}, inSlot = {}, tab = {}, plain = {}, out = [], seen = {};
    slots.forEach(function(p){ inSlot[p] = 1; });
    rows.forEach(function(r){
      n[r.p] = stand(r.name, r.tn, r.tmode, r.fl);
      tab[r.p] = r.tmode === 'lock' ? '' : r.tab;
      plain[r.p] = !r.tmode && !r.name && !tab[r.p];
      if (inSlot[r.p]) t[r.p] = tab[r.p] || (r.tmode ? (n[r.p] !== r.fl ? n[r.p] : '') : r.name) || r.tl || r.fl;
    });
    rows.forEach(function(r){
      var mine = [], own = r.tmode === 'lock' ? '' : r.name, chose = own && r.tmode && low(own) === low(r.fl) ? own : '';
      if (own && (chose || low(own) !== low(r.fl))) mine.push(own);
      if (inSlot[r.p] && tab[r.p] && low(tab[r.p]) !== low(n[r.p])) mine.push(tab[r.p]);
      mine.forEach(function(v){
        var k = low(v), others = rows.filter(function(q){
          return q.p !== r.p && (low(n[q.p]) === k || (q.p in t && low(t[q.p]) === k)) && !(v === chose && plain[q.p]);
        }).map(function(q){ return q.p; });
        if (FIXED.indexOf(k) >= 0) others.unshift('');
        others.forEach(function(q){
          var key = JSON.stringify([k, r.p, q]);
          if (!seen[key]) { seen[key] = 1; out.push([v, r.p, q]); }
        });
      });
    });
    return out;
  }
  // 「도구 모두」 글(이슈 #20252) — 숨김·되살림·묶음 옮김·기본 차례 뒤 저장 줄 글. mymenu_page.HIDE_MI·TOOLS_RESET 과 같은 말
  function msgHide(label){
    return { short: label + jo(label) + ' 숨겼다',
      long: '「' + label + '」' + jo(label) + ' 「도구 모두」에서 숨겼다 — 주소·g 단축키·검색 창으로는 그대로 열린다. 저장 전' };
  }
  function msgShow(label, groupLabel){
    return { short: label + jo(label) + ' 되살렸다',
      long: '「' + label + '」' + jo(label) + ' 「도구 모두」 ' + groupLabel + ' 묶음으로 되살렸다. 저장 전' };
  }
  function msgGroup(label, groupLabel){
    return { short: label + jo(label) + ' ' + groupLabel + ' 묶음으로',
      long: '「' + label + '」' + jo(label) + ' 「도구 모두」 ' + groupLabel + ' 묶음으로 옮겼다. 저장 전' };
  }
  function msgReset(){ return { short: '도구 모두 기본 차례로', long: '「도구 모두」를 기본 차례로 돌렸다 — 화면 이름과 숨긴 화면은 그대로다. 저장 전' }; }
  // 이웃 사이 자리 — 앞·뒤 행의 `data-i`(없으면 null). 정수 자리를 피하려고 끝에서는 0.5 만큼 벗어난다
  function between(a, b){ return a === null && b === null ? 0 : a === null ? b - 0.5 : b === null ? a + 0.5 : (a + b) / 2; }
  function eun(v){ var b = batchim(v); return b < 0 ? '은(는)' : b ? '은' : '는'; }
  /* ── 저절로 행·끊는 줄·저장 줄(이슈 #20485 판단 30·58·63·65) ── */
  // 기술지원이 저절로 이슈 뒤에 서는가 — 서버 `ui.field_auto` 와 같은 규칙. `mine` 은 초안 내 메뉴(저절로 행 빼고), `hidden` 은 초안
  // 숨김, `present` 는 그 화면 행이 이 화면에 있는가(사이트가 숨긴 화면은 모집단 밖이라 행이 없다)
  function autoOn(mine, hidden, after, p, present){
    return !!present && mine.indexOf(after) >= 0 && mine.indexOf(p) < 0 && hidden.indexOf(p) < 0;
  }
  // 끊는 줄 둘(판단 58) — 서버 `_mine_card` 와 같은 자리. `seq` 는 내 메뉴 목록의 행 차례 `[경로, 'on'|'off'|'auto']`. 첫 줄은 하단 탭
  // 넷째 행 바로 뒤이고 시트 바닥 칸(하단 탭 넷을 뺀 서는 행과 저절로 행의 앞 넷 — `web/sheet.js` `menuHtml` 과 같은 셈)이 있을
  // 때만 선다. 둘째 줄은 바닥 넷 끝 행 뒤, 그 뒤 칸이 있을 때만. → `{at, foot, at2}`(자리는 그 행의 차례, 없으면 -1)
  function cuts(seq){
    var n = 0, at = -1, picks = [];
    seq.forEach(function(x, i){
      if (x[1] === 'off') return;
      if (x[1] === 'on' && n < TAB) { n += 1; if (n === TAB) at = i; return; }
      picks.push([x[0], i]);
    });
    if (at < 0 || !picks.length) return { at: -1, foot: [], at2: -1 };
    var foot = picks.slice(0, TAB);
    return { at: at, foot: foot.map(function(x){ return x[0]; }), at2: picks.length > TAB ? foot[TAB - 1][1] : -1 };
  }
  /* ── 묶음 고치기(이슈 #20514) — 글과 판정은 서버 `mymenu`·`mymenu_page` 와 같다(시험이 짝을 잰다) ── */
  // 새 묶음 열쇠 — 저장값과 초안(이 초안에서 지운 것까지)의 `+n` 최댓값 + 1. 경로가 아니라 주소 접두를 붙이지 않는다
  function nextKey(keys){
    return '+' + (keys.reduce(function(top, k){ var m = /^\+([1-9][0-9]*)$/.exec(k); return m ? Math.max(top, +m[1]) : top; }, 0) + 1);
  }
  // 이름 겹침 — 서버 `mymenu.group_clashes`. `groups` 는 서는 묶음 `[열쇠, 지금 이름, 공장 이름]`, `screens` 는 `{경로: 지금 이름}` →
  // `[[겹친 글, 묶음 열쇠, 'group'|'screen', 상대 열쇠]]`. 공장 이름 그대로인 묶음은 지은 것이 아니라 보지 않는다
  function groupClashes(groups, screens){
    var out = [];
    groups.forEach(function(g){
      var low = fold(g[1]);
      if (low === fold(g[2])) return;
      groups.forEach(function(q){ if (q[0] !== g[0] && fold(q[1]) === low) out.push([g[1], g[0], 'group', q[0]]); });
      Object.keys(screens).forEach(function(p){ if (fold(screens[p]) === low) out.push([g[1], g[0], 'screen', p]); });
    });
    return out;
  }
  function clashId(c){ return JSON.stringify([fold(c[0])].concat(c.slice(1))); }
  // 팀 값까지 넣은 묶음 겹침(이슈 #20622, 서버 `_tools_clashes`) — `groups` 는 서는 묶음 `{k, fac, own, tn, tmode}`, `screens` 는 `clashList` 의 `rows` 다. 팀 이름이
  // 서는 묶음은 지은 것으로 안 세고, 대신 내 화면 이름이 그 이름과 같은 자리를 `[화면 이름, 묶음 열쇠, 'screen', 경로]` 로 덧붙인다
  function teamStands(g){ return !!g.tmode && (g.tmode === 'lock' || !g.own); }
  function toolsClashes(groups, screens){
    var gs = [], sc = {}, plain = { group: {}, screen: {} }, chose = {}, out;
    groups.forEach(function(g){
      var v = stand(g.own, g.tn, g.tmode, g.fac), held = teamStands(g);
      if (!held && g.tmode && g.own === g.fac) chose[g.k] = 1;
      if (!g.tmode && !g.own) plain.group[g.k] = 1;
      gs.push([g.k, v, held ? v : chose[g.k] ? '' : g.fac]);
    });
    screens.forEach(function(q){
      sc[q.p] = stand(q.name, q.tn, q.tmode, q.fl);
      if (!q.tmode && !q.name) plain.screen[q.p] = 1;
    });
    out = groupClashes(gs, sc).filter(function(c){ return !(chose[c[1]] && plain[c[2]][c[3]]); });
    groups.filter(teamStands).forEach(function(g){
      screens.forEach(function(q){
        var mine = q.name && (q.tmode ? q.tmode !== 'lock' : fold(q.name) !== fold(q.fl));
        if (mine && fold(sc[q.p]) === fold(g.tn)) out.push([sc[q.p], g.k, 'screen', q.p]);
      });
    });
    return out;
  }
  // 그 겹침에서 팀 이름이 선 쪽과 내가 지은 쪽 `[[갈래, 열쇠], [갈래, 열쇠]]` — 팀 이름이 안 들었으면 null(서버 `_tools_team_side`)
  function toolsTeamSide(c, groups, screens){
    function held(k){ return groups.some(function(g){ return g.k === k && teamStands(g); }); }
    if (held(c[1])) return [['group', c[1]], ['name', c[3]]];
    if (c[2] === 'group') return held(c[3]) ? [['group', c[3]], ['group', c[1]]] : null;
    return screens.some(function(q){ return q.p === c[3] && fromTeam(q, c[0]); }) ? [['name', c[3]], ['group', c[1]]] : null;
  }
  // 팀 이름과 내가 지은 이름의 겹침 모두 `[[글, 팀 쪽 갈래, 팀 쪽 열쇠, 내 쪽 갈래, 내 쪽 열쇠]]` — 띠 `data-tclash` 의 꼴이다(서버 `_team_mine`)
  function teamHits(rows, slots, groups){
    var by = {}, out = [];
    rows.forEach(function(r){ by[r.p] = r; });
    clashList(rows, slots).forEach(function(c){ if (c[2] && fromTeam(by[c[2]], c[0])) out.push([c[0], 'name', c[2], 'name', c[1]]); });
    toolsClashes(groups, rows).forEach(function(c){
      var s = toolsTeamSide(c, groups, rows);
      if (s) out.push([c[0]].concat(s[0], s[1]));
    });
    return out;
  }
  // 관리자에게만 서는 띠가 아직 맞나 — 팀원이 보는 이름으로 잰다(내 이름은 안 본다). `low` 는 접은 글, `team`·`other` 는 `{own, tn, tmode, fac}`
  function memberClash(low, team, other){
    return !!team.tmode && fold(team.tn) === low && fold(other.tmode ? other.tn : other.fac) === low && !(!other.tmode && fold(team.tn) === fold(team.fac));
  }
  // 띠 글(서버 `teamnames_view.bands`) — `team`·`mine` 은 `[갈래, 공장 이름]`, 내가 더한 묶음은 공장 이름이 빈 글이다
  function teamBand(v, team, mine){
    function at(x){ return x[1] ? '「' + x[1] + '」' + (x[0] === 'group' ? ' 묶음' : '') : '내가 더한 묶음'; }
    return '이름 「' + v + '」' + iga(v) + ' 둘이다 — 팀이 ' + at(team) + '에, ' + (mine[1] ? '내가 ' : '나는 ') + at(mine) + '에 붙였다';
  }
  function groupClashText(c){
    return c[2] === 'group' ? '「' + c[0] + '」 묶음이 이미 있다 — 다른 이름을 적는다'
      : '「' + c[0] + '」' + eun(c[0]) + ' 화면 이름이다 — 묶음 이름은 화면 이름과 다르게 적는다';
  }
  // 고치는 묶음 이름 하나의 판정 → `{v: 정규화한 글, err: 거절 글}`. `own` 은 공장 이름(새 묶음은 빈 글), `groups` 는 서는 다른 묶음
  // `[열쇠, 지금 이름, 공장 이름]`, `had` 는 이미 저장된 겹침(`clashId` 열쇠 — 서버도 받는다). 공장 이름으로 돌아가다 남이 지은 이름과
  // 부딪치는 쪽도 본다. `touch` 면 Esc 대신 묶음 메뉴를 말한다. `team` 은 팀 사정이다(이슈 #20622) — `base` 비우면 설 이름, `hits` 그 글을 적은
  // 초안의 새 겹침(`toolsClashes`), `teamed` 그때 팀 이름이 서나(그러면 화면과 부딪친 쪽은 화면 이름이다)
  function groupProblem(raw, key, own, groups, screens, had, max, touch, team){
    var n = normName(raw), v = n.v;
    if (n.err) return { v: v, err: n.err };
    if (cp(v) > max) return { v: v, err: max + '자까지 적는다' };
    if (!v && !own) return { v: v, err: '새 묶음은 이름이 있어야 한다 — 적거나 ' + (touch ? '묶음 메뉴의 「묶음 지우기」로' : 'Esc 로') + ' 걷는다' };
    if (/묶음$/.test(v)) return { v: v, err: '끝의 「묶음」은 저절로 붙는다 — 빼고 적는다' };
    var found = team ? team.hits : groupClashes(groups.concat([[key, v || own, own]]), screens).filter(function(c){ return !had[clashId(c)]; });
    var hit = found.filter(function(c){ return c[1] === key; })[0] || found.filter(function(c){ return c[2] === 'group' && c[3] === key; })[0];
    if (hit && team && team.teamed && hit[2] === 'screen') return { v: v, err: takenText(hit[0]) };
    return { v: v, err: hit ? groupClashText([v || (team ? team.base : own), key, hit[2], '']) : '' };
  }
  // 서는 묶음 상한 — 저장값이 이미 넘었으면(사이트가 숨겼던 묶음이 돌아왔다) 그 수까지는 둔다. 서버 `_check_groups` 와 같은 판정이다
  function groupCap(max, stored){ return Math.max(max, stored); }
  // 상자가 없는 저장값(`data-gkeep`)을 저장에 실을까 — 「기본 차례로」를 눌렀을 때만 함께 걷는다. 이름 하나를 「공장 이름으로」 되돌린 저장이
  // 사이트가 숨긴 묶음의 이름까지 말없이 지우지 않게, 초안이 공장 꼴이 됐다는 것만으로는 걷지 않는다
  function keepAfter(keep, reset){ return reset ? { order: [], names: {}, gone: [] } : keep; }
  // 묶음 머리 셈 — 서는 칸 `n`, 이 묶음 화면 가운데 내 메뉴에 있는 수 `m`, 숨긴 화면 카드에 있는 수 `h`
  function groupCount(n, m, h){
    var extra = [m ? '내 메뉴 ' + m : '', h ? '숨김 ' + h : ''].filter(Boolean).join(' · ');
    return n + '칸' + (extra ? ' · 그 밖 ' + extra : '');
  }
  function whoText(names){ return names.length === 1 ? '「' + names[0] + '」' + eun(names[0]) : names.length + '개는'; }
  // 「묶음 지우기」 아래 글 — `dest` 는 든 화면이 가는 묶음의 지금 이름(null 이면 묶음이 하나뿐)
  function groupWhy(names, dest){
    if (dest === null) return '묶음이 하나뿐이라 지울 수 없다';
    if (!names.length) return '든 화면이 없다';
    return '든 화면 ' + whoText(names) + ' ' + destText(dest) + ' 끝으로 간다 — 저장 전에는 「바꾼 것 버리기」로 돌린다';
  }
  // 가는 묶음 말 — 이름 없는 새 묶음이 이웃이면 빈 「」 대신 「새 묶음」
  function destText(dest){ return dest ? '「' + dest + '」 묶음' : '새 묶음'; }
  function groupEmpty(names, inMine, inHid){
    if (!names.length) return '빈 묶음 — 행 메뉴의 「다른 묶음으로」나 끌기로 화면을 넣는다. 빈 묶음은 메뉴에 안 선다.';
    var place = inMine ? '내 메뉴' + (inHid ? '나 숨긴 화면' : '') : '숨긴 화면';
    return '든 화면 ' + names.map(function(x){ return '「' + x + '」'; }).join('·') + eun(names[names.length - 1]) + ' ' + place
      + '에 있다 — 이 묶음은 도구 모두에 안 선다.';
  }
  // 「기본 차례로」 앞 줄 — 사라질 것을 센 수로. 셀 것이 없으면 빈 글
  function groupLoss(fresh, renamed, removed){
    var t = [['내가 만든 묶음', fresh], ['바꾼 이름', renamed], ['지운 묶음', removed]].filter(function(x){ return x[1]; })
      .map(function(x){ return x[0] + ' ' + x[1]; }).join(' · ');
    return t && t + ' — 공장 꼴로 돌아간다';
  }
  function restBadge(total, n){ return badge(total, 0) + ' · 묶음 ' + n; }
  // 내 메뉴 행 「빼기」의 툴팁과 읽기 이름 꼬리 — 묶음 이름은 초안의 지금 이름이다
  function outTip(group, hid, auto, word){
    return hid ? '빼면 숨긴 화면으로 간다' : auto ? '빼면 「' + (word || '이슈') + '」 뒤에 저절로 선다' : '빼면 「' + group + '」 묶음으로 돌아간다';
  }
  function msgGDel(name, names, dest){
    return { short: name + ' 묶음을 지웠다',
      long: '「' + name + '」 묶음을 지웠다' + (names.length ? ' — 든 화면 ' + whoText(names) + ' ' + destText(dest) + ' 끝으로 갔다' : '') + '. 저장 전' };
  }
  function msgGMove(name, nth){
    return { short: name + ' 묶음을 ' + nth + '째로', long: '「' + name + '」 묶음을 ' + nth + '째로 옮겼다. 저장 전' };
  }
  // 묶음 바꿈 목록 — `a` 저장값, `b` 초안, 꼴 `{keys: [열쇠 차례], names: {열쇠: 지금 이름}}`, `fac` 는 공장 묶음 `{열쇠: 이름}`
  function groupChanges(a, b, fac){
    var out = [], both = function(x, y){ return x.keys.filter(function(k){ return y.keys.indexOf(k) >= 0; }).join('\n'); };
    a.keys.forEach(function(k){
      var o = a.names[k], n = b.names[k];
      if (b.keys.indexOf(k) < 0) out.push('「' + o + '」 묶음 지움');
      else if ((b.tn || {})[k] && a.own[k] && !b.own[k]) out.push('묶음 「' + o + '」' + jo(o) + ' 팀 이름으로');      // 서는 글이 그대로여도 이제 따른다
      else if (o !== n) out.push('묶음 「' + o + '」' + jo(o) + ' 「' + n + '」' + ro(n));
    });
    b.keys.forEach(function(k){
      if (a.keys.indexOf(k) < 0) out.push((b.names[k] ? '「' + b.names[k] + '」 묶음 ' : '새 묶음 ') + (k in fac ? '되살림' : '더함'));
    });
    if (both(a, b) !== both(b, a)) out.push('묶음 차례');
    return out;
  }
  // 한 묶음 안 차례가 바뀌었나 — `[[열쇠, [경로…]]…]` 둘. 묶음을 옮긴 화면은 화면마다 「바꾼 것」 줄이 말하니(`groupMoves`) 빼고,
  // 그 묶음에 남은 화면끼리의 차례만 견준다(지운 묶음을 따라간 화면도 옮긴 화면이다)
  function orderMoved(a, b){
    var was = {}, now = {}, inA = {}, inB = {};
    a.forEach(function(e){ was[e[0]] = e[1]; e[1].forEach(function(p){ inA[p] = e[0]; }); });
    b.forEach(function(e){ now[e[0]] = e[1]; e[1].forEach(function(p){ inB[p] = e[0]; }); });
    return b.some(function(e){
      var k = function(l){ return (l || []).filter(function(p){ return inA[p] === e[0] && inB[p] === e[0]; }).join('\n'); };
      return k(e[1]) !== k(was[e[0]]);
    });
  }
  // 묶음을 옮긴 화면 `[[경로, 가는 묶음 열쇠]…]`(초안 차례) — 지운 묶음이 끌고 간 화면은 빼되 그 화면이 간 묶음(지운 묶음 바로 앞, 앞이 없으면 다음
  // 서는 묶음 — 지울 때 `destOf` 가 고르는 이웃)에서만 뺀다. 지운 뒤 다른 묶음으로 보낸 화면은 남는다
  function groupMoves(a, b){
    var inA = {}, now = {}, keys = (a.groups || {}).keys || a.order.map(function(e){ return e[0]; });
    a.order.forEach(function(e){ e[1].forEach(function(p){ inA[p] = e[0]; }); });
    b.groups.keys.forEach(function(k){ now[k] = 1; });
    function dest(from){
      var i = keys.indexOf(from), j;
      for (j = i - 1; j >= 0; j--) if (now[keys[j]]) return keys[j];
      for (j = i + 1; j < keys.length; j++) if (now[keys[j]]) return keys[j];
      return null;
    }
    var out = [];
    b.order.forEach(function(e){
      e[1].forEach(function(p){
        var from = inA[p];
        if (from === undefined || from === e[0]) return;
        if (!now[from] && dest(from) === e[0]) return;
        out.push([p, e[0]]);
      });
    });
    return out;
  }
  // 「도구 모두」 저장 몸 — `keep` 은 이 화면에 상자가 없는 저장값(뿌리 `data-gkeep`)이라 그대로 합친다. `names`·`gone` 은 비면 싣지 않는다
  // (묶음을 안 고친 저장은 옛 꼴과 같다)
  function toolsBody(order, hide, names, gone, keep){
    var t = { order: order.concat(keep.order), hide: hide }, n = {}, g = gone.concat(keep.gone);
    [names, keep.names].forEach(function(x){ Object.keys(x).forEach(function(k){ n[k] = x[k]; }); });
    if (Object.keys(n).length) t.names = n;
    if (g.length) t.gone = g;
    return t;
  }
  // 「바꾼 것」 목록(판단 30) — `a` 저장값, `b` 초안, 꼴 `{mine, home, name, tab, tn, hide, order, groups, gfac, label, fl, slots}`(`tn` 은 화면의 팀 이름). 화면 이름은 초안의
  // 지금 이름(`label`, 없으면 `fl`). 앞 넷 밖으로 밀린 짧은 이름은 남으니(「남겨 둔다」 사람 결정) 밀려남은 지움이 아니다 — 짧은 이름 줄은
  // 값이 바뀐 것만 말하고 `slots` 는 읽지 않는다
  function changes(a, b){
    var out = [];
    function lab(p){ return (b.label || {})[p] || (b.fl || {})[p] || p; }
    function keys(x, y){
      var k = {};
      Object.keys(x || {}).concat(Object.keys(y || {})).forEach(function(q){ k[q] = 1; });
      return Object.keys(k).sort();
    }
    function has(l, p){ return (l || []).indexOf(p) >= 0; }
    keys(a.name, b.name).forEach(function(p){
      var o = (a.name || {})[p] || '', n = (b.name || {})[p] || '', tn = (b.tn || {})[p], was = o || tn || (a.fl || {})[p] || p;
      if (o === n) return;
      out.push('이름 「' + was + '」' + jo(was) + (n ? ' 「' + n + '」' + ro(n) : tn ? ' 팀 이름으로' : ' 공장 이름으로'));
    });
    keys(a.tab, b.tab).forEach(function(p){
      var o = (a.tab || {})[p] || '', n = (b.tab || {})[p] || '';
      if (o === n) return;
      out.push(n ? '짧은 이름 「' + n + '」' : '짧은 이름 「' + o + '」 지움');
    });
    if (a.groups) {
      out = out.concat(groupChanges(a.groups, b.groups, b.gfac));
      groupMoves(a, b).forEach(function(m){
        var n = b.groups.names[m[1]];
        out.push('「' + lab(m[0]) + '」' + jo(lab(m[0])) + ' ' + (n ? '「' + n + '」 묶음' : '새 묶음') + '으로');
      });
    }
    var add = b.mine.filter(function(p){ return !has(a.mine, p); }), del = a.mine.filter(function(p){ return !has(b.mine, p); });
    add.forEach(function(p){ out.push('「' + lab(p) + '」 내 메뉴에 넣음'); });
    del.forEach(function(p){ out.push('「' + lab(p) + '」 내 메뉴에서 뺌'); });
    if (!add.length && !del.length && a.mine.join('\n') !== b.mine.join('\n')) out.push('내 메뉴 차례');
    if ((a.home || '') !== (b.home || '')) out.push(b.home ? '첫 화면 「' + lab(b.home) + '」' : '첫 화면 풀기');
    (b.hide || []).forEach(function(p){ if (!has(a.hide, p)) out.push('「' + lab(p) + '」 숨김'); });
    (a.hide || []).forEach(function(p){ if (!has(b.hide, p)) out.push('「' + lab(p) + '」 되살림'); });
    if (orderMoved(a.order, b.order)) out.push('도구 모두 차례');
    return out;
  }
  // 저장 줄 상태 글(판단 30) — `state` 는 ''·'edit'(고치는 중)·'new'(이름이 빈 새 묶음)·'bad'(고칠 이름이 있다). 넓은 폭은 셋까지 말하고 「외 n건」, 600 밑 폭은
  // 한 줄을 지킨다(목록은 「바꾼 것 n」 펼침이, 오류 글은 고치는 칸 아래 줄이 든다). `touch` 면 적용 낱말이 「완료」다
  function statText(list, narrow, state, touch){
    if (state === 'bad') return '고칠 이름 1' + (narrow ? '' : ' — 그 칸 아래 줄을 본다');
    if (state === 'new') return narrow ? '이름을 적는다' : '새 묶음 — 이름을 적으면 저장할 수 있다';      // 좁은 줄은 한 줄에 들어야 「저장」이 뜬 ＋ 밑으로 안 밀린다
    if (state === 'edit' && !list.length) return narrow ? '고치는 중' : '고치는 중 — ' + (touch ? '완료' : 'Enter') + '로 적용하거나 바로 저장';
    if (!list.length) return '저장한 그대로';
    var n = list.length;
    return '바꾼 것 ' + n + (narrow ? '' : ' — ' + list.slice(0, 3).join(', ') + (n > 3 ? ' 외 ' + (n - 3) + '건' : ''));
  }
  // 첫 단에 못 넣는 화면의 까닭 줄(판단 65)
  function whyText(label){
    return '「' + label + '」' + eun(label) + ' 첫 단(내 메뉴)에 못 넣는다 — 세션에 딸린 목록이라 「도구 모두」에만 두는 제품 규칙이다(#2417). 이름과 묶음은 여기서 바꾼다';
  }
  // 저장 응답 → 성공이면 null, 거절이면 이유 한 줄. 이유는 평문 거절만 — 프록시·서버의 text/html(413 등) 첫 줄은
  // `<!doctype` 이라 'HTTP 상태'로 쓴다
  function reason(status, ctype, t){
    t = t || '';
    if (status === 200 && t.trim() === 'ok') return null;
    var plain = /^text\/plain\b/i.test(ctype || '');
    return (plain && t.split('\n')[0].trim().slice(0, 120)) || 'HTTP ' + status;
  }
  /* ── 고치는 사이 팀이 잠갔다(이슈 #20622) — 저장은 됐고 그 이름만 빠졌다 ── */
  // 서버 `handle_save` 의 `{"skipped": [[갈래, 열쇠, 적은 글]…]}` — 그 꼴의 200 이 아니면 null
  function skippedOf(status, t){
    try { t = status === 200 ? JSON.parse(t) : null; } catch (_) { t = null; }
    return t && Array.isArray(t.skipped) ? t.skipped : null;
  }
  // 빠진 이름을 뺀 「바꾼 것」의 수 — `a`·`b` 는 `changes` 의 저장값과 초안
  function savedCount(a, b, skipped){
    var c = JSON.parse(JSON.stringify(b));
    function back(to, from, k){ if (from && k in from) to[k] = from[k]; else if (to) delete to[k]; }
    skipped.forEach(function(x){
      if (x[0] === 'name') { back(c.name, a.name, x[1]); back(c.tab, a.tab, x[1]); }
      else if (c.groups) { back(c.groups.names, a.groups.names, x[1]); back(c.groups.own, a.groups.own, x[1]); }
    });
    return changes(a, c).length;
  }
  function doneText(n){ return n ? '저장했다 ' + n + '건' : '저장한 것이 없다'; }
  // `emptied` 는 적은 글이 빈 칸뿐일 때다 — 빠진 것은 이름이 아니라 비우기다
  function lostText(names, emptied){
    var more = names.length > 1 ? ' 외 ' + (names.length - 1) + '개는' : '';
    var what = emptied ? (more ? ' 이름 비우기를' : ' 이름 비우기는') : more ? '' : eun(names[0]);
    return '「' + names[0] + '」' + more + what + ' 저장하지 않았다';
  }
  /* ── 이 기기에 남긴 초안(이슈 #20683) — 조각마다 `{열쇠: 값}` 이고 바뀐 조각만 적는다. 열쇠는 `mine`·`home`·`order`(묶음마다 화면 차례)·`reset`(「기본 차례로」)·
     `hide:<경로>`·`name:<경로>`·`tab:<경로>`·`group:<묶음 열쇠>`(내 이름)·`edit`(적용 전 이름 칸) ── */
  function eq(a, b){ return JSON.stringify(a) === JSON.stringify(b); }
  function patch(now, base){
    var v = {};
    Object.keys(now).forEach(function(k){ if (!eq(now[k], base[k])) v[k] = now[k]; });
    // 새 묶음의 이름은 늘 싣는다 — 다른 곳에서 그 묶음을 지웠어도 다시 세울 수 있게
    if (v.order) Object.keys(now).forEach(function(k){ if (/^group:\+/.test(k)) v[k] = now[k]; });
    return v;
  }
  // 그새 저장값이 바뀌었나 — `b` 는 고치기 시작한 때의 조각, `now` 는 지금 저장값의 조각. 차례는 두 쪽에 다 있는 화면과 묶음으로만 견준다(새 화면이 생긴 것은 바뀐 것이 아니다)
  function staleAt(v, b, now){
    function only(o, q){
      var ps = {}, gs = {};
      q.forEach(function(e){ gs[e[0]] = 1; e[1].forEach(function(p){ ps[p] = 1; }); });
      return o.filter(function(e){ return gs[e[0]]; }).map(function(e){ return [e[0], e[1].filter(function(p){ return ps[p]; })]; });
    }
    return Object.keys(v).some(function(k){
      if (!(k in b) || k === 'edit') return false;
      if (k === 'order') return !eq(only(b[k], now[k]), only(now[k], b[k]));
      if (!(k in now)) return k.indexOf('group:') === 0 && b[k] !== null;      // 없어진 화면은 「뺐다」가 말한다
      return !eq(b[k], now[k]);
    });
  }
  function keptText(stale, lost){
    return [stale ? '쓰는 사이 바뀌었다' : '', lost ? lost + '건은 메뉴가 바뀌어 뺐다' : ''].filter(Boolean).join(' · ');
  }
  window._mymenu = { patch: patch, staleAt: staleAt, keptText: keptText, jo: jo, suggest: suggest, sugCopy: sugCopy, msgIn: msgIn, msgOut: msgOut, msgHome: msgHome, badge: badge,
    failConn: failConn, failReject: failReject, body: body, reason: reason, msgHide: msgHide, msgShow: msgShow, msgGroup: msgGroup,
    msgReset: msgReset, between: between, normName: normName, iga: iga, ro: ro, nameProblem: nameProblem, fitNote: fitNote,
    shortNote: shortNote, pvTail: pvTail, clashList: clashList, fold: fold, autoOn: autoOn, cuts: cuts, changes: changes, statText: statText,
    nextKey: nextKey, groupClashes: groupClashes, groupClashText: groupClashText, groupProblem: groupProblem, groupCount: groupCount,
    groupWhy: groupWhy, groupEmpty: groupEmpty, groupLoss: groupLoss, groupChanges: groupChanges, orderMoved: orderMoved, toolsBody: toolsBody,
    restBadge: restBadge, groupCap: groupCap, keepAfter: keepAfter, outTip: outTip, msgGDel: msgGDel, msgGMove: msgGMove,
    stand: stand, ownText: ownText, markOf: markOf, nameMenu: nameMenu, keepText: keepText, toolsClashes: toolsClashes, toolsTeamSide: toolsTeamSide,
    teamHits: teamHits, memberClash: memberClash, teamBand: teamBand, skippedOf: skippedOf, savedCount: savedCount, doneText: doneText, lostText: lostText };

  if (typeof document === 'undefined') return;
  var root = document.querySelector('section.mm');
  if (!root) return;

  /* ── 자리 ── */
  function one(sel, el){ return (el || root).querySelector(sel); }
  function all(sel, el){ return Array.prototype.slice.call((el || root).querySelectorAll(sel)); }
  var mine = one('ol.mm-list[data-list="mine"]');
  var mineCard = one('[data-card="mine"]'), restCard = one('[data-card="rest"]');
  var head = one('.mm-head > b[tabindex="-1"]', mineCard);
  var mBadge = one('.mm-badge', mineCard), mColh = one('.mm-colh', mineCard), rBadge = one('.mm-badge', restCard);
  var offTitle = mBadge.getAttribute('title') || '';
  var pv = one('.mm-tabpv'), pvList = one('.mm-tabpv ol'), pvMenu = one('.mm-tabpv li.mm-mn');
  var empty = one('.mm-empty'), sug = one('.mm-sug'), foot = one('.mm-cfoot');
  var stat = one('.mm-stat'), revertB = one('[data-act="revert"]'), err = one('.mm-err'), errt = one('.mm-errt');
  var barEl = one('.mm-bar'), say = one('.mm-say'), chg = one('details.mm-chg'), chgn = one('.mm-chgn'), chgl = one('ol.mm-chgl');
  var form = one('form.mm-save'), saveB = one('[data-act="save"]', form);
  // 묶음 목록들(이슈 #20514) — 더하기·지우기·차례 뒤에 `regroup()` 이 다시 읽는다. 묶음 이름의 초안은 목록의 `data-gl`, 차례는 상자 차례 그 자체다
  var gbands = all('.mm-warn[data-gclash]');          // 저장 뒤 생긴 묶음 이름 겹침 띠(서버) — 저장을 막지 않는다, 겹침이 풀리면 걷는다
  var groups = [], gfoot = one('.mm-gfoot', restCard), gtpl = one('template.mm-gtpl', restCard);
  function regroup(){ groups = all('.mm-grp > ul.mm-list[data-group]', restCard); }
  function rootJson(name, dflt){ try { return JSON.parse(root.getAttribute(name) || '') || dflt; } catch (_) { return dflt; } }
  var gfac = rootJson('data-gfactory', {}), gkeep = rootJson('data-gkeep', { order: [], names: {}, gone: [] });
  var gteam = rootJson('data-gteam', {});
  var GMAX = +root.getAttribute('data-group-max'), facKeys = Object.keys(gfac);
  regroup();
  /* 이름의 초안은 내 이름 `data-own`(행, 묶음 머리)이고 `data-label`(행)·`data-gl`(목록)은 서는 이름이다(이슈 #20622). 이름을 바꾸는 길은 모두 `setOwn` 을
     거친다 — `stand` 로 서는 이름을 다시 쓴다. 팀에 안 이어진 화면에는 `data-own` 이 없어 여기서 서는 이름으로 채운다 */
  var TEAM = root.hasAttribute('data-team'), ADMIN = root.hasAttribute('data-team-admin');
  function ownOf(s){ return s.getAttribute('data-own') || ''; }
  function tnOf(s){ return s.getAttribute('data-tn') || ''; }
  function tmOf(s){ return s.getAttribute('data-tmode') || ''; }
  function isLocked(s){ return tmOf(s) === 'lock'; }
  function facOf(s){ return named(s) ? fl(s) : gfac[s.getAttribute('data-g')] || ''; }
  function baseName(s){ return tmOf(s) ? tnOf(s) : facOf(s); }                 // 비우면 설 이름
  function ulOf(h){ return one('ul[data-group]', h.parentNode); }
  function setOwn(s, v){
    s.setAttribute('data-own', v);
    var x = stand(v, tnOf(s), tmOf(s), facOf(s));
    if (named(s)) s.setAttribute('data-label', x); else ulOf(s).setAttribute('data-gl', x);
  }
  nameRows().concat(groups.map(gHead)).forEach(function(s){
    if (s.hasAttribute('data-own')) return;
    var x = named(s) ? s.getAttribute('data-label') : gName(ulOf(s));
    s.setAttribute('data-own', x === facOf(s) ? '' : x);
  });
  var hidList = one('ul.mm-list[data-list="hidden"]'), hidCard = one('[data-card="hidden"]');
  var hBadge = hidCard ? one('.mm-hbadge', hidCard) : null, hEmpty = hidCard ? one('.mm-hempty', hidCard) : null;
  var tfoot = one('.mm-tfoot', restCard);
  var cut = one('li.mm-cut:not(.mm-cut2)', mine), cut2 = one('li.mm-cut2', mine);
  var saved = [];
  try { saved = JSON.parse(root.getAttribute('data-saved') || '[]'); } catch (_) { saved = []; }
  var savedHome = root.getAttribute('data-home') || '', homeP = savedHome;   // 첫 화면 — 저장값과 초안
  var homeLine = one('.mm-home', mineCard);
  var min = parseInt(root.getAttribute('data-sug-min'), 10);
  var gone = {};                     // 뺀 꺼진 행(경로 → 요소) — 돌아갈 묶음이 없다
  var busy = false, leaving = false, failed = false, msg = null;
  var reduce = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;

  function rowsIn(list){ return list ? Array.prototype.filter.call(list.children, function(n){ return n.classList.contains('mm-row'); }) : []; }
  // 저절로 선 기술지원 행(`.mm-auto`, 판단 63)은 내 메뉴 목록에 서도 초안이 아니다 — 저장값·셈·하단 탭·끌기·옮기기에서 뺀다
  function isAuto(r){ return r.classList.contains('mm-auto'); }
  function mineRows(){ return rowsIn(mine).filter(function(r){ return !isAuto(r); }); }
  function standing(){ return mineRows().filter(function(r){ return !r.classList.contains('off'); }); }
  function draft(){ return mineRows().map(function(r){ return r.getAttribute('data-p'); }); }
  function changed(){
    return draft().join('\n') !== saved.join('\n') || homeP !== savedHome || toolsState() !== tools0 || namesKey(namesDraft()) !== names0;
  }
  function narrow(){ return root.getBoundingClientRect().width < NARROW; }
  function usable(el){ return !!el && !el.disabled && !el.closest('[hidden]'); }
  function focusFirst(cands){
    for (var k = 0; k < cands.length; k++) if (usable(cands[k])) { cands[k].focus({ preventScroll: true }); return; }
    if (head) head.focus({ preventScroll: true });
  }
  function hap(){ try { if (navigator.vibrate) navigator.vibrate(HAP); } catch (_) {} }
  function home(r){
    var g = r.getAttribute('data-g');
    if (g === null) return null;
    for (var k = 0; k < groups.length; k++) if (gKey(groups[k]) === g) return groups[k];
    // 제 묶음이 없는 행도 화면에서 사라지지 않게 첫 묶음에 둔다(지우기가 소속을 옮기니 여기 올 일은 없다)
    r.setAttribute('data-g', gKey(groups[0]));
    return groups[0];
  }
  // 「도구 모두 안」으로 — 제 묶음 안 `data-i` 차례 자리. 꺼진 행(묶음 없음)은 떼어 둔다
  function putBack(r){
    unauto(r);
    // 숨긴 화면(`data-hid`)은 묶음이 아니라 숨긴 화면 목록으로 돌아간다 — 내 메뉴에 고른 채 숨겼던 화면을 빼도 숨김이 산다(이슈 #20252)
    if (r.getAttribute('data-hid') === '1' && hidList) { hidList.appendChild(r); return; }
    var ul = r.hasAttribute('data-i') ? home(r) : null;
    if (!ul) { if (r.parentNode) r.parentNode.removeChild(r); gone[r.getAttribute('data-p')] = r; return; }
    var i = +r.getAttribute('data-i'), at = null;
    rowsIn(ul).some(function(x){ if (+x.getAttribute('data-i') > i) { at = x; return true; } return false; });
    ul.insertBefore(r, at);
  }
  /* ── 묶음 상자(이슈 #20514) ── */
  function gKey(ul){ return ul.getAttribute('data-group'); }
  function gName(ul){ return ul.getAttribute('data-gl') || ''; }
  function gKeys(){ return groups.map(gKey); }
  function gHead(ul){ return one('.mm-ghead', ul.parentNode); }
  // 새 상자 — 서버 틀을 복제해 열쇠와 내 이름(공장 묶음은 빈 글), 열 때 지워져 있던 공장 묶음이면 팀 속성(뿌리 `data-gteam`)을 단다. 글과 읽기 이름은 `drawGroups` 가 textContent·setAttribute 로 쓴다(이름을 HTML 로 넣지 않는다)
  function makeBox(k, own){
    var b = gtpl.content.firstElementChild.cloneNode(true), ul = one('ul[data-group]', b);
    b.setAttribute('data-group-box', k);
    b.setAttribute('data-gfl', gfac[k] || '');
    one('.mm-ghead', b).setAttribute('data-g', k);
    ul.setAttribute('data-group', k);
    var h = one('.mm-ghead', b), t = gteam[k] || {};
    Object.keys(t).forEach(function(a){ h.setAttribute(a, t[a]); });      // `setOwn` 보다 먼저 — 서는 이름을 팀 속성으로 짓는다
    setOwn(h, own);
    return b;
  }
  // 상자를 이 차례·내 이름으로 세운다(`[[상자, 내 이름]…]`). 안 든 상자는 걷으니 그 안의 행은 부르는 쪽이 제자리로 옮긴다
  function setBoxes(list){
    var want = list.map(function(x){ return x[0]; }), now = all('.mm-grp', restCard);
    now.forEach(function(b){ if (want.indexOf(b) < 0) restCard.removeChild(b); });
    list.forEach(function(x){ setOwn(one('.mm-ghead', x[0]), x[1]); });
    if (now.length !== want.length || want.some(function(b, i){ return b !== now[i]; })) {
      want.forEach(function(b){ restCard.insertBefore(b, gfoot); });
    }
    regroup();
  }
  function boxes(){ return all('.mm-grp', restCard).map(function(b){ return [b, ownOf(one('.mm-ghead', b))]; }); }
  // 이 묶음에 속한 행(내 메뉴·숨긴 화면에 있는 것까지, 자리 차례) — 끄는 중인 행은 뺀다
  function members(ul){
    var k = gKey(ul);
    return all('.mm-row[data-g]').filter(function(r){ return r.getAttribute('data-g') === k && r !== drag; })
      .sort(function(a, b){ return iOf(a) - iOf(b); });
  }
  function labels(rs){ return rs.map(function(r){ return r.getAttribute('data-label'); }); }
  // 지우면 든 화면이 가는 묶음 — 위 묶음, 맨 위면 아래 묶음, 하나뿐이면 null
  function destOf(ul){ var i = groups.indexOf(ul); return groups.length < 2 ? null : groups[i > 0 ? i - 1 : 1]; }
  // 묶음 끝으로 — 내 메뉴·숨긴 화면에 있는 행은 소속만 바뀐다(빼거나 되살리면 새 묶음에 선다)
  function toEnd(r, ul){
    var top = members(ul).filter(function(x){ return x !== r; }).reduce(function(m, x){ return Math.max(m, iOf(x)); }, -1);
    if (inRest(r)) ul.appendChild(r);
    r.setAttribute('data-i', String(top + 1));
    r.setAttribute('data-g', gKey(ul));
    r.setAttribute('data-gl', gName(ul));
  }
  function delGroup(ul){
    var dest = destOf(ul), rs = members(ul);
    rs.forEach(function(r){ toEnd(r, dest); });
    restCard.removeChild(ul.parentNode);
    regroup();
    return rs;
  }
  // 겹침을 재는 재료 — 화면(`clashList` 의 꼴)과 묶음(`toolsClashes` 의 꼴). 내 이름은 초안이나 저장값을 건네받는다
  function nameRow(r, own, tab){
    return { p: pOf(r), fl: fl(r), name: own, tab: tab, tl: r.getAttribute('data-tl') || '', tn: tnOf(r), tmode: tmOf(r) };
  }
  function draftRows(){ return nameRows().map(function(r){ return nameRow(r, ownOf(r), r.getAttribute('data-tab') || ''); }); }
  function groupRow(h, own){ return { k: h.getAttribute('data-g'), fac: facOf(h), own: own, tn: tnOf(h), tmode: tmOf(h) }; }
  function draftGroups(){ return groups.map(function(ul){ var h = gHead(ul); return groupRow(h, ownOf(h)); }); }
  // 「바꾼 것」이 견줄 묶음 꼴 — `list` 는 `[[상자, 내 이름]…]`
  function groupShape(list){
    var o = { keys: [], names: {}, own: {}, tn: {} };
    list.forEach(function(x){
      var h = one('.mm-ghead', x[0]), k = h.getAttribute('data-g');
      o.keys.push(k);
      o.names[k] = stand(x[1], tnOf(h), tmOf(h), facOf(h));
      o.own[k] = x[1];
      if (tmOf(h)) o.tn[k] = tnOf(h);
    });
    return o;
  }
  // 저장 몸에 실을 내 이름인가 — 공장 이름과 다르거나, 팀 값이 있거나(공장 이름을 고른 것이다), 저장된 그대로다
  function sends(s, savedOwn){ var o = ownOf(s); return !!o && (!!tmOf(s) || o !== facOf(s) || o === savedOwn); }
  function savedGroup(k){ return snap0.boxes.reduce(function(v, x){ return x[0].getAttribute('data-group-box') === k ? x[1] : v; }, ''); }
  // 저장 몸에 실을 묶음 이름 — 새 묶음과 이름을 지은 공장 묶음. 서는 팀 이름은 싣지 않는다
  function customNames(){
    var out = {};
    groups.forEach(function(ul){ var k = gKey(ul), h = gHead(ul); if (sends(h, savedGroup(k))) out[k] = ownOf(h); });
    return out;
  }
  // 이번 초안이 새로 만든 겹침 — 이미 저장된 겹침은 서버도 받는다. `gHad` 는 묶음이 든 것, `nHad` 는 화면끼리(팀 이름과의 겹침만 받는다)
  var gHad = {}, nHad = {};
  function toolHits(gs, rows){ return toolsClashes(gs, rows).filter(function(c){ return !gHad[clashId(c)]; }); }
  function newHits(){ return toolHits(draftGroups(), draftRows()); }
  // 묶음 이름은 저장된 그대로이거나 팀 이름인데 화면 이름이 와서 부딪쳤으면 화면 이름을 고치는 말로(서버 `_refuse_group_clash` 와 같다)
  function hitText(c){
    var held = draftGroups().some(function(g){ return g.k === c[1] && teamStands(g); });
    return c[2] === 'screen' && (held || base0.groups.own[c[1]] === c[0]) ? takenText(c[0]) : groupClashText(c);
  }
  function flag(el, name, on, value){ if (el) { if (on) el.setAttribute(name, value); else el.removeAttribute(name); } }
  // 빈 묶음의 놓을 자리 줄 — 행이 없으면 목록을 접고 줄을 편다(끄는 동안에도 부른다)
  function drawEmpty(ul){
    var n = rowsIn(ul).length, e = one('.mm-gempty', ul.parentNode), rs = n ? [] : members(ul);
    ul.hidden = !n;
    e.hidden = !!n;
    e.textContent = n ? '' : groupEmpty(labels(rs), rs.some(function(r){ return r.parentNode === mine; }),
      rs.some(function(r){ return r.parentNode === hidList; }));
  }
  // 묶음 머리·빈 묶음 줄·카드 바닥·알림을 초안대로(서버 `_group_box`·`_rest_card` 와 같은 글)
  function drawGroups(){
    var fresh = 0, renamed = 0, full = groups.length >= groupCap(GMAX, snap0.boxes.length), total = 0, dr = draft();
    groups.forEach(function(ul, i){
      var k = gKey(ul), name = gName(ul), known = k in gfac, fac = gfac[k] || '', h = gHead(ul), mk0 = markOf(ownOf(h), tnOf(h), tmOf(h));
      var ren = known && name !== fac && !(mk0 && mk0[0] === 'own');              // 내 이름이 이기는 동안 공장 이름은 ⋯ 가 든다
      var rs = members(ul), n = rowsIn(ul).length, m = rs.filter(function(r){ return r.parentNode === mine; }).length;
      var hid = rs.filter(function(r){ return r.parentNode === hidList; }).length, dest = destOf(ul);
      var word = name ? name + ' 묶음' : '새 묶음', tag = ren ? NAME_FAC + fac : known ? '' : '새 묶음', note = facNote(h);
      total += n;
      if (!known) fresh += 1; else if (renamedG(h)) renamed += 1;
      ul.setAttribute('aria-label', word);
      var b = one('button.mm-lb', h), tg = one('.mm-gtag', h), bt = one('.mm-gbt', h), old = one('.mm-tm', h);
      one('.t', b).textContent = name;
      b.setAttribute('aria-label', word + (mk0 ? ', ' + mk0[2] : '') + (ren ? ', ' + NAME_FAC + fac : '') + (note ? ', ' + note : '') + does(h));
      drawWhy(h);
      if (old) old.parentNode.removeChild(old);
      if (mk0) { old = teamMark(h, mk0); old.hidden = !!(edit && edit.g === ul); tg.parentNode.insertBefore(old, tg); }
      tg.classList.toggle('mm-ofac', !!mk0 && ren && !note);
      tg.textContent = tag + (tag && note ? ' · ' : '');
      if (h.hasAttribute('data-fbad')) tg.appendChild(facMark(h)); else tg.textContent += note;
      tg.hidden = !(tag || note) || !!(edit && edit.g === ul);
      bt.textContent = groupCount(n, m, hid);
      bt.title = '도구 모두에 서는 칸' + (m || hid ? ' — 그 밖은 이 묶음 화면 가운데 내 메뉴·숨긴 화면 카드에 선 것' : '');
      one('details.rowmenu > summary', h).setAttribute('aria-label', word + ' 메뉴');
      drawMenu(h, 'g');
      flag(one('[data-act="gup"]', h), 'aria-disabled', !i, 'true');
      flag(one('[data-act="gdown"]', h), 'aria-disabled', i === groups.length - 1, 'true');
      flag(one('[data-act="gdel"]', h), 'aria-disabled', !dest, 'true');
      one('[data-act="gdel"]', h).nextElementSibling.textContent = groupWhy(labels(rs), dest ? gName(dest) : null);
      drawEmpty(ul);
      // 행이 든 묶음 이름과 「빼기」의 말은 초안의 지금 이름이다
      rs.forEach(function(r){
        r.setAttribute('data-gl', name);
        var out = one('[data-act="out"]', r), p = pOf(r), hd = r.getAttribute('data-hid') === '1';
        var tip = outTip(name, hd, AUTO_PS.indexOf(p) >= 0 && dr.indexOf(afterOf(p)) >= 0, afterWord(p));
        out.title = tip;
        out.setAttribute('aria-label', r.getAttribute('data-label') + ' 내 메뉴에서 빼기 — ' + tip);
      });
    });
    // 머리 표지는 저장 뒤 생긴 겹침(`gHad`)까지 지금 겹침 모두에 선다 — 저장을 막는 건 새 겹침(`newHits`)뿐이다
    var hits = {}, now = {};
    toolsClashes(draftGroups(), draftRows()).forEach(function(c){
      hits[c[1]] = 1; now[clashId(c)] = 1;
      if (c[2] === 'group') { hits[c[3]] = 1; now[clashId([c[0], c[3], 'group', c[1]])] = 1; }
    });
    teamSides('group').forEach(function(k){ hits[k] = 1; });
    groups.forEach(function(ul){ gHead(ul).classList.toggle('mm-dup', !!hits[gKey(ul)]); });
    gbands.forEach(function(x){ x.hidden = !now[x.getAttribute('data-gclash')]; });
    rBadge.textContent = restBadge(total, groups.length);
    var add = one('[data-act="gadd"]', gfoot), why = one('.mm-gwhy', gfoot), loss = one('.mm-tloss', gfoot);
    why.id = 'mm-gwhy';
    why.hidden = !full;
    flag(add, 'aria-disabled', full, 'true');
    flag(add, 'aria-describedby', full, 'mm-gwhy');
    loss.textContent = groupLoss(fresh, renamed, goneKeys().length);
    loss.hidden = !loss.textContent;
    var dflt = atDefault();
    tfoot.hidden = dflt;
    all('.mm-restnote').forEach(function(x){ x.hidden = dflt; });
  }
  /* ── 「도구 모두」 차례(이슈 #20252) ── */
  function inRest(r){ var l = r && r.parentNode; return !!l && l.nodeType === 1 && l.hasAttribute('data-group'); }
  // 보이는 묶음 목록의 행을 화면 차례로 — 옮기기 ↑·↓ 와 끌기가 묶음을 넘는 길
  function restRows(){
    var out = [];
    groups.forEach(function(ul){ if (!ul.hidden) out = out.concat(rowsIn(ul)); });
    return out;
  }
  // 끌기가 놓일 후보 — 묶음의 행(끄는 행 빼고), 행이 없는 묶음은 그 상자 자체(머리와 빈 묶음 줄 어디에 놓아도 그 묶음에 든다)
  function dropSlots(){
    var out = [];
    groups.forEach(function(ul){
      var rs = rowsIn(ul).filter(function(x){ return x !== drag; });
      if (rs.length) out = out.concat(rs); else out.push(ul.parentNode);
    });
    return out;
  }
  function iOf(r){ return r ? +r.getAttribute('data-i') : null; }
  // 옮긴 행을 지금 묶음과 이웃 사이 자리로 적는다 → 묶음이 바뀌었으면 true
  function slot(r){
    var ul = r.parentNode, rs = rowsIn(ul), k = rs.indexOf(r), was = r.getAttribute('data-g');
    r.setAttribute('data-i', String(between(k > 0 ? iOf(rs[k - 1]) : null, k < rs.length - 1 ? iOf(rs[k + 1]) : null)));
    r.setAttribute('data-g', ul.getAttribute('data-group'));
    r.setAttribute('data-gl', ul.getAttribute('data-gl') || '');
    return was !== r.getAttribute('data-g');
  }
  // 초안 — 묶음마다 그 묶음에 속한 행(내 메뉴·숨긴 화면에 있어도 제 자리를 든다)을 자리 차례로, 숨김은 글자 차례로
  function arrange(gk, ik){
    var by = {};
    all('.mm-row[' + gk + ']').forEach(function(r){
      var g = r.getAttribute(gk);
      (by[g] = by[g] || []).push([+r.getAttribute(ik), r.getAttribute('data-p')]);
    });
    return groups.map(function(ul){
      var g = ul.getAttribute('data-group');
      return [g, (by[g] || []).sort(function(x, y){ return x[0] - y[0]; }).map(function(x){ return x[1]; })];
    });
  }
  // 숨김 — 숨긴 표지(`data-hid`)가 선 행과, 이 화면에 행이 없는 저장된 숨김(사이트가 숨긴 화면·꺼진 플러그인 화면, 뿌리
  // `data-hide-keep`) — 화면에 안 보인다고 저장에서 떨어뜨리지 않는다
  var hideKeep = [];
  try { hideKeep = JSON.parse(root.getAttribute('data-hide-keep') || '[]'); } catch (_) { hideKeep = []; }
  function hiddenPaths(){
    var seen = {};
    all('.mm-row[data-hid="1"]').map(function(r){ return r.getAttribute('data-p'); }).concat(hideKeep)
      .forEach(function(p){ seen[p] = 1; });
    return Object.keys(seen).sort();
  }
  // 지운 공장 묶음 — 상자가 없는 공장 열쇠(글자 차례)
  function goneKeys(){ var ks = gKeys(); return facKeys.filter(function(k){ return ks.indexOf(k) < 0; }).sort(); }
  var greset = false;       // 「기본 차례로」를 눌렀나
  function keepNow(){ return keepAfter(gkeep, greset); }
  function toolsState(){ return JSON.stringify(toolsBody(arrange('data-g', 'data-i'), hiddenPaths(), customNames(), goneKeys(), keepNow())); }
  // 묶음 열쇠 차례와 이름이 공장 꼴이고 화면도 제 기본 자리일 때만 참(서버 `at_default` 와 같은 판정)
  function renamedG(h){ return tmOf(h) ? !isLocked(h) && !!ownOf(h) : gName(ulOf(h)) !== facOf(h); }     // 잠겨 쉬는 이름은 아니고, 고른 공장 이름은 그렇다
  function atDefault(){
    return gKeys().join('\n') === facKeys.join('\n') && !groups.some(function(ul){ return renamedG(gHead(ul)); })
      && JSON.stringify(arrange('data-g', 'data-i')) === JSON.stringify(arrange('data-dg', 'data-di'));
  }
  function keepsNone(){ var k = keepNow(); return !k.order.length && !Object.keys(k.names).length && !k.gone.length; }
  // 저장 몸의 `tools` — 처음 연 값 그대로면 안 싣고, 기본 차례에 숨김이 없으면 빈 글(행을 지운다). 팀 콘솔에서 내 묶음 이름이 바뀌었으면
  // 빈 차례의 몸을 보낸다 — 이름의 `namesSend` 와 같은 까닭이고, 서버에게 빈 차례는 행이 없는 것과 같다
  function toolsSend(){
    var t = toolsState();
    if (t === tools0) return undefined;
    if (!(atDefault() && !hiddenPaths().length && keepsNone())) return t;
    var names = JSON.parse(t).names;
    if (!TEAM || JSON.stringify(names) === JSON.stringify(JSON.parse(tools0).names)) return '';
    return JSON.stringify(toolsBody([], [], names || {}, [], keepNow()));
  }
  // ↑·↓ 는 묶음 처음·끝에서 앞·다음 묶음으로 넘어간다 — 빈 묶음도 건너뛰지 않고 들어간다
  function moveRest(r, how){
    var ul = r.parentNode, own = rowsIn(ul), k = own.indexOf(r), g = groups.indexOf(ul), n;
    if (how === 'up') {
      if (k > 0) ul.insertBefore(r, own[k - 1]);
      else if (g > 0) groups[g - 1].appendChild(r);                                                   // 앞 묶음 끝
    } else if (how === 'down') {
      if (k < own.length - 1) ul.insertBefore(r, own[k + 1].nextSibling);
      else if (g < groups.length - 1) { n = groups[g + 1]; n.insertBefore(r, rowsIn(n)[0] || null); }   // 다음 묶음 처음
    } else if (how === 'top') { if (own[0] !== r) ul.insertBefore(r, own[0]); }
    else if (own[own.length - 1] !== r) ul.appendChild(r);
  }
  // 「기본 차례로」 — 묶음을 공장 열쇠·이름·차례로 다시 세우고(지운 것은 처음 상자나 새 상자로), 자리를 기본 자리로 돌려 묶음 목록의 행을
  // 기본 차례로 다시 세운다(화면 이름과 숨긴 화면은 그대로). 상자가 없는 저장값(사이트가 숨긴 묶음의 이름·지움·차례)도 함께 걷는다(`keepAfter`)
  function resetTools(){
    greset = true;
    var rs = [], have = {};
    groups.forEach(function(ul){ rs = rs.concat(rowsIn(ul)); });
    boxes().concat(snap0.boxes).forEach(function(x){ have[x[0].getAttribute('data-group-box')] = x[0]; });
    setBoxes(facKeys.map(function(k){
      var b = have[k] || makeBox(k, ''), h = one('.mm-ghead', b);
      return [b, isLocked(h) ? ownOf(h) : ''];                      // 잠겨 쉬는 내 이름은 여기서 못 고친다
    }));
    all('.mm-row[data-dg]').concat(rs).forEach(function(r){
      if (!r.hasAttribute('data-dg')) return;
      r.setAttribute('data-g', r.getAttribute('data-dg'));
      r.setAttribute('data-i', r.getAttribute('data-di'));
    });
    rs.sort(function(a, b){ return iOf(a) - iOf(b); }).forEach(function(r){
      var ul = home(r);
      if (!ul) return;
      r.setAttribute('data-gl', ul.getAttribute('data-gl') || '');
      ul.appendChild(r);
    });
  }
  // 처음 연 차례(「바꾼 것 버리기」가 돌아갈 곳) — 묶음 상자의 차례와 이름, 행의 자리와 세 목록의 차례
  var snap0 = { at: {}, boxes: boxes(), lists: groups.map(function(ul){ return [ul, rowsIn(ul).map(function(r){ return r.getAttribute('data-p'); })]; }),
    hidden: rowsIn(hidList).map(function(r){ return r.getAttribute('data-p'); }) };
  all('.mm-row[data-g]').forEach(function(r){
    snap0.at[r.getAttribute('data-p')] = [r.getAttribute('data-g'), r.getAttribute('data-i'), r.getAttribute('data-gl'), r.getAttribute('data-hid')];
  });
  function restoreTools(){
    greset = false;
    var by = {};
    all('.mm-row').forEach(function(r){ by[r.getAttribute('data-p')] = r; });
    setBoxes(snap0.boxes);                          // 묶음을 먼저 다시 세운다 — 행이 돌아갈 목록이다
    Object.keys(snap0.at).forEach(function(p){
      var r = by[p], a = snap0.at[p];
      if (r) {
        r.setAttribute('data-g', a[0]); r.setAttribute('data-i', a[1]); r.setAttribute('data-gl', a[2]);
        if (a[3] === '1') r.setAttribute('data-hid', '1'); else r.removeAttribute('data-hid');
      }
    });
    snap0.lists.forEach(function(e){ e[1].forEach(function(p){ var r = by[p]; if (r && r.parentNode !== mine) e[0].appendChild(r); }); });
    snap0.hidden.forEach(function(p){ var r = by[p]; if (r && r.parentNode !== mine && hidList) hidList.appendChild(r); });
    // 처음에 저절로 행이었던 화면은 세 목록 어디에도 안 적혔다 — 걷은 상자와 함께 떨어졌으면 제 묶음으로(곧 `autoSync` 가 다시 세운다)
    Object.keys(by).forEach(function(p){ if (!root.contains(by[p])) putBack(by[p]); });
  }

  // 초안을 `paths` 차례로 다시 세운다(「바꾼 것 버리기」)
  function restore(paths){
    var by = {};
    all('.mm-row').forEach(function(r){ by[r.getAttribute('data-p')] = r; });
    Object.keys(gone).forEach(function(p){ by[p] = gone[p]; });
    rowsIn(mine).forEach(function(r){ if (paths.indexOf(r.getAttribute('data-p')) < 0) putBack(r); });
    paths.forEach(function(p){ var r = by[p]; if (r) { delete gone[p]; mine.appendChild(r); } });
  }
  function pool(){
    return all('.mm-row[data-i]').filter(function(r){
      return r.parentNode !== hidList && !isAuto(r) && !r.hasAttribute('data-nofirst');      // 첫 단에 못 넣는 화면은 제안하지 않는다
    }).map(function(r){
      var d = r.getAttribute('data-days');
      return { p: r.getAttribute('data-p'), days: d === '' || d === null ? NaN : +d, i: +r.getAttribute('data-i'),
        label: r.getAttribute('data-label'), r: r };
    });
  }

  /* ── 이름(이슈 #20485 판단 2·4·6·49·52·64·67, 짧은 이름 칸 — 계획 「시안 밖」) ──
     행의 `data-own`(내 이름)·`data-tab`(내 짧은 이름)이 이름 초안이다 — 차례 초안이 행 차례 그 자체인 것과 같다. `data-label` 은 서는 이름이다(이슈 #20622). 꺼진 행(`data-fl`
     없음)과 이 화면에 행이 없는 경로의 이름은 저장값(뿌리 `data-names`)을 그대로 든다 — 화면에 안 보인다고 저장에서 떨어뜨리지 않는다.
     고치기는 한 번에 행 하나(`edit`). 하단 탭 칸 행이면 아래 줄에 짧은 이름 칸이 함께 선다 — 두 칸을 한 번 열고 한 번 닫는다. */
  var NAME_MAX = +root.getAttribute('data-name-max'), TAB_MAX = +root.getAttribute('data-tab-max');
  var SEC_P = root.getAttribute('data-sec-p') || '', AUTO_PS = (root.getAttribute('data-auto-p') || '').split(' ').filter(Boolean);
  // 저절로 서는 화면의 앞 화면 — 보통 `data-auto-after`(「이슈」)이고, 다른 것만 `data-auto-at` 의 `화면:앞 화면:앞 화면을 부르는 말` 이 고친다
  var AUTO_AFTER = root.getAttribute('data-auto-after') || '', AUTO_AT = {};
  (root.getAttribute('data-auto-at') || '').split(' ').filter(Boolean).forEach(function(x){
    var k = x.split(':'); AUTO_AT[k[0]] = { after: k[1], word: k[2] }; AUTO_PS.push(k[0]);
  });
  function afterOf(p){ return AUTO_AT[p] ? AUTO_AT[p].after : AUTO_AFTER; }
  function afterWord(p){ return AUTO_AT[p] ? AUTO_AT[p].word : '이슈'; }
  var LOCKED = '팀이 잠갔다';                      // 서버 teamnames_view.LOCKED
  // 서버 mymenu_page.NAME_FAC·NAME_SAME·NAME_AUTO·NAME_SEC 와 같은 글(시험이 짝을 잰다)
  var NAME_FAC = '공장 이름 ', NAME_SAME = '공장 이름 그대로', NAME_AUTO = '저절로 · 이슈 뒤', NAME_SEC = '조수 단추는 남는다';
  var coarse = window.matchMedia ? window.matchMedia('(pointer:coarse)') : null;
  var savedNames = { name: {}, tab: {} };
  try {
    var sn = JSON.parse(root.getAttribute('data-names') || '{}');
    savedNames = { name: sn && sn.name || {}, tab: sn && sn.tab || {} };
  } catch (_) {}
  var bands = all('.mm-warn:not([data-gclash]):not([data-tclash])');     // 저장한 뒤에 생긴 겹침 띠(서버) — 초안 겹침이 풀리면 걷는다
  var tbands = all('.mm-warn[data-tclash]');                       // 팀 이름이 든 겹침 띠(이슈 #20622) — 저장을 막지 않는다
  var meas = {};
  all('.mm-meas span[data-k]').forEach(function(m){ meas[m.getAttribute('data-k')] = m; });
  var edit = null;

  function fl(r){ return r.getAttribute('data-fl'); }
  function named(r){ return r.hasAttribute('data-fl'); }
  function nameRows(){ return all('.mm-row').filter(named); }
  function pOf(r){ return r.getAttribute('data-p'); }
  // 하단 탭 칸 — 초안 내 메뉴에서 서는 앞 넷(저절로 행·첫 단에 못 넣는 화면 빼고, 서버 mymenu.tab_slots 와 같은 셈)
  function slotRows(){
    return standing().filter(function(r){ return named(r) && !r.classList.contains('mm-auto') && !r.hasAttribute('data-nofirst'); }).slice(0, TAB);
  }
  // 고치는 동안은 적는 값(정규화 뒤)이 그 행의 이름·짧은 이름이다 — 미리보기와 재기가 따라온다
  function liveName(r){ return edit && edit.r === r ? normName(edit.inp.value).v || baseName(r) : r.getAttribute('data-label'); }
  function liveTab(r){ return edit && edit.r === r && edit.tin ? normName(edit.tin.value).v : r.getAttribute('data-tab') || ''; }
  // 하단 탭 칸에 설 이름 — 내 짧은 이름(잠긴 화면에서는 쉰다) > 내 메뉴 이름 > 공장 짧은 이름 > 공장 이름(ui.tab_name)
  function tabText(r){
    var n = liveName(r);
    return (isLocked(r) ? '' : liveTab(r)) || (n !== fl(r) ? n : '') || r.getAttribute('data-tl') || n;
  }
  function clashes(){ return clashList(draftRows(), slotRows().map(pOf)); }
  // 저장을 막는 화면 이름 겹침 — 팀 이름과의 겹침은 저장된 상태에 이미 있던 것이면 서버도 받는다(이슈 #20622)
  function isTeamClash(c){ var q = c[2] && seat('name', c[2]); return !!q && fromTeam(nameRow(q, ownOf(q), ''), c[0]); }
  function blockers(){ return clashes().filter(function(c){ return !(nHad[clashId(c)] && isTeamClash(c)); }); }
  // 고치는 행 하나가 피할 글 — 다른 서는 행의 지금 이름, 앞 넷에 서는 하단 탭 이름, 「검색」·「메뉴」(`fold` 열쇠). 이미 저장된 팀 이름과의 겹침은 뺀다.
  // `v` 는 적은 글이다 — 팀 값이 있는 칸에서 공장 이름을 고르면 공장 이름만 서는 화면과는 재지 않는다
  function takenFor(r, v){
    var t = {}, slots = slotRows(), chose = tmOf(r) && v && fold(v) === fold(fl(r));
    nameRows().forEach(function(q){
      if (q === r) return;
      var l = q.getAttribute('data-label'), tab = isLocked(q) ? '' : q.getAttribute('data-tab') || '';
      if (chose && !tmOf(q) && !ownOf(q) && !tab) return;
      if (!(nHad[clashId([l, pOf(r), pOf(q)])] && isTeamClash([l, pOf(r), pOf(q)]))) t[fold(l)] = 1;
      if (slots.indexOf(q) < 0) return;
      var x = tab || (l === fl(q) ? q.getAttribute('data-tl') : '');
      if (x) t[fold(x)] = 1;
    });
    FIXED.forEach(function(w){ t[w] = 1; });
    return t;
  }
  function sortKeys(o){ var out = {}; Object.keys(o).sort().forEach(function(k){ out[k] = o[k]; }); return out; }
  function namesDraft(){
    var name = {}, tab = {}, seen = {};
    all('.mm-row').forEach(function(r){
      var p = pOf(r), t = r.getAttribute('data-tab') || '';
      seen[p] = 1;
      if (!named(r)) {
        if (savedNames.name[p]) name[p] = savedNames.name[p];
        if (savedNames.tab[p]) tab[p] = savedNames.tab[p];
        return;
      }
      if (sends(r, savedNames.name[p])) name[p] = ownOf(r);
      if (t) tab[p] = t;                       // 앞 넷 밖 짧은 이름도 싣는다 — 다시 들면 선다
    });
    Object.keys(savedNames.name).forEach(function(p){ if (!seen[p]) name[p] = savedNames.name[p]; });
    Object.keys(savedNames.tab).forEach(function(p){ if (!seen[p]) tab[p] = savedNames.tab[p]; });
    return { name: sortKeys(name), tab: sortKeys(tab) };
  }
  function namesKey(n){ return JSON.stringify({ name: sortKeys(n.name), tab: sortKeys(n.tab) }); }
  var names0 = namesKey(savedNames);
  // 저장 몸의 `names` — 이름을 바꿨을 때만 싣는다. 늘 실으면 낡은 탭의 차례 저장이 다른 탭이 바꾼 이름을 말없이 되돌린다. 짧은 이름을 새
  // 차례로 다시 재는 것은 서버(`mymenu.save`)가 한다. 두 칸이 다 비면 빈 글(행을 지운다) — 팀 콘솔은 빈 몸 그대로 보낸다. 빈 글에는 서버가
  // 그 사이 잠긴 칸을 `skipped` 에 안 적어 말없이 저장된 것처럼 보인다. 빈 몸도 서버는 행을 지운다(이슈 #20622)
  function namesSend(){
    var d = namesDraft();
    if (namesKey(d) === names0) return undefined;
    return TEAM || Object.keys(d.name).length || Object.keys(d.tab).length ? JSON.stringify(d) : '';
  }
  // 처음 연 이름(「바꾼 것 버리기」가 돌아갈 곳)
  var nm0 = {};
  nameRows().forEach(function(r){ nm0[pOf(r)] = [ownOf(r), r.getAttribute('data-tab') || '']; });
  function restoreNames(){
    nameRows().forEach(function(r){
      var x = nm0[pOf(r)];
      if (x) { setOwn(r, x[0]); r.setAttribute('data-tab', x[1]); }
    });
  }
  function ic(name){ var o = document.createElement('span'); o.className = 'msr'; o.setAttribute('aria-hidden', 'true'); o.textContent = name; return o; }
  function mk(tag, cls, text){ var o = document.createElement(tag); if (cls) o.className = cls; if (text != null) o.textContent = text; return o; }
  function orig(text, wrap, more){
    var o = mk('span', 'mm-orig' + (more || ''), text);
    if (!wrap) return o;
    var w = mk('span', wrap);
    w.appendChild(o);
    return w;
  }
  // 행 안 다른 단추의 읽기 이름(「X 내 메뉴에서 빼기」 등) 앞머리를 새 이름으로
  function relabel(r, label){
    if (r._al === undefined) { r._al = label; return; }
    var was = r._al;
    if (was === label) return;
    all('[aria-label]', r).forEach(function(el){
      var a = el.getAttribute('aria-label');
      if (!el.classList.contains('mm-lb') && a.indexOf(was + ' ') === 0) el.setAttribute('aria-label', label + a.slice(was.length));
    });
    r._al = label;
  }
  /* ── 공장값으로 담기(이슈 #20509) — 담고 거두는 일은 `web/factory.js` 가 하고 여기서는 이름 곁 글과 구획 접기만 그린다. `data-fb` 는 서버가 준
     글(담았다·올렸다)이고 `data-fbad` 는 방금 못 했다는 글이라 그것이 이긴다. 발행하지 않는 관제소에는 둘 다 없다 ── */
  function facNote(s){ return s.getAttribute('data-fbad') || s.getAttribute('data-fb') || ''; }
  function facMark(s){ return mk('span', 'mm-orig mm-fb' + (s.hasAttribute('data-fbad') ? ' bad' : ''), facNote(s)); }
  // ⋯ 의 구획 — 공장 이름 그대로(`data-same`)면 접고, 저장 전 이름이 다르면 펴서 까닭을 말한다
  function facFold(s, now){
    var f = one('.fac-mi', s);
    if (!f) return;
    f.hidden = f.hasAttribute('data-same') && now === f.getAttribute('data-cur');
    f.previousElementSibling.hidden = f.hidden;
    var me = one('.mm-meh', s);
    if (me && !ADMIN) me.hidden = f.hidden;                      // 이름 구획 머리는 닿는 곳이 다른 구획이 밑에 설 때만(서버 `_name_mi`)
  }
  // 행이나 묶음 머리의 지금 내 이름, 없으면 공장 이름(공장값이 견주는 값 — 팀 이름은 아니다). 고치는 중이면 적는 값
  function nowName(s){ return (edit && edit.r === s ? ownText(normName(edit.inp.value).v, ownOf(s), baseName(s)) : ownOf(s)) || facOf(s); }
  /* ── 팀에 건 이름의 그림(이슈 #20622) — 서버 `Seat.mark`·`Seat.section`·`_name_mi` 가 그린 것을 초안대로 다시 세운다 ── */
  function teamMark(s, m){
    var o = mk('span', 'mm-tm ' + m[0]);
    o.title = s.getAttribute('data-tby') || '';
    o.appendChild(ic(m[1]));
    o.appendChild(mk('span', '', m[2]));
    return o;
  }
  function does(s){ return isLocked(s) ? ' — 까닭 보기' : ' — 이름 바꾸기'; }
  function drawMenu(s, pre){
    var d = one('details.rowmenu', s), m = nameMenu(ownOf(s), tnOf(s), tmOf(s), facOf(s), ADMIN), h = one('.mi-head', d), x;
    if (!h) return;
    h.textContent = m.head || NAME_FAC + facOf(s);
    h.hidden = !m.head;
    flag(one('[data-act="' + pre + 'rename"]', d), 'aria-disabled', m.locked, 'true');
    if ((x = one('.mm-lockwhy', d))) x.hidden = !m.locked;
    if ((x = one('[data-act="' + pre + 'tname"]', d))) x.hidden = !m.tname;
    one('[data-act="' + pre + 'unname"]', d).hidden = !m.unname;
    if ((x = one('.tm-mi', d))) {
      var st = one('.tm-st', x);
      st.textContent = m.st;
      st.hidden = !m.st;
      one('[data-ts="set"]', x).textContent = m.set;
      one('[data-ts="clear"]', x).hidden = !m.st;
    }
    facFold(s, nowName(s));
  }
  // 「팀 관리자 X · 때」 — 토막마다 안 꺾이게(`.nb`)
  function byParts(s, to){
    (s.getAttribute('data-tby') || '').split(' · ').filter(Boolean).forEach(function(x, i){
      if (i) to.appendChild(document.createTextNode(' · '));
      to.appendChild(mk('span', 'nb', x));
    });
    return to;
  }
  /* 행·묶음 머리 밑 한 줄 — 잠긴 까닭(`why`), 저장하지 않았다, 걸었다·풀었다(`web/teamnames.js`). 한 자리에 하나이고, 행을 옮기면 따라간다 */
  var lines = [];
  function lineAt(s){ return lines.filter(function(x){ return x.s === s; })[0] || null; }
  function drawWhy(s){
    var x = lineAt(s);
    flag(nameBtn(s), 'aria-expanded', isLocked(s), String(!!(x && x.why)));
  }
  function placeLine(x){
    var at = edit && edit.r === x.s ? edit.li : x.s;
    if (at.parentNode && at.nextSibling !== x.el) at.parentNode.insertBefore(x.el, at.nextSibling);
  }
  function clearLine(s){
    var x = lineAt(s);
    if (!x) return;
    lines.splice(lines.indexOf(x), 1);
    if (x.el.parentNode) x.el.parentNode.removeChild(x.el);
    drawWhy(s);
  }
  function setLine(s, node, why){
    clearLine(s);
    if (!node) return;
    var x = { s: s, el: node, why: !!why };
    if (named(s)) { x.el = mk('li', 'mm-hintli mm-tmli'); x.el.appendChild(node); } else node.classList.add('g');
    lines.push(x);
    placeLine(x);
    drawWhy(s);
  }
  // 그 이름을 고치면 걸었다·풀었다·저장하지 않았다 줄은 걷힌다(시안 5절). 보내는 중인 줄은 답이 갈아 끼우니 둔다
  function dropLine(s){ var x = lineAt(s); if (x && !one('.spin', x.el)) clearLine(s); }
  function closeLocks(){ lines.filter(function(x){ return x.why; }).forEach(function(x){ clearLine(x.s); }); }
  function lockNote(head){
    var n = mk('div', 'mm-hint tmn lock'), t = mk('span', 'txt');
    t.setAttribute('role', 'status');
    t.appendChild(mk('b', '', head));
    n.appendChild(ic('lock'));
    n.appendChild(t);
    return n;
  }
  // 잠긴 이름을 누르면 칸 대신 까닭 한 줄이 여닫힌다(시안 4절). 초점은 이름 단추에 그대로다
  function toggleLock(s, open){
    var had = lineAt(s);
    closeLocks();
    if (had && had.why && !open) return;
    var n = lockNote(LOCKED), t = one('.txt', n), keep = keepText(ownOf(s), tnOf(s), s.getAttribute('data-tab') || '');
    t.appendChild(document.createTextNode(' · '));
    byParts(s, t);
    if (keep) t.appendChild(document.createTextNode(' · ' + keep));
    if (ADMIN && s.hasAttribute('data-tk')) {
      var b = mk('button', 'tm-x', '팀 값 바꾸기');
      b.type = 'button';
      b.setAttribute('data-ts', 'set');
      n.appendChild(b);
    }
    setLine(s, n, true);
    reveal(n);
  }
  /* 팀 이름이 든 겹침 띠 — 표지는 `[접은 글, 팀 쪽 갈래, 팀 쪽 열쇠, 다른 쪽 갈래, 다른 쪽 열쇠]`. 내 이름과의 겹침은 초안으로 재고, 관리자에게만 서는
     팀과 공장·팀과 팀의 띠는 팀원이 보는 이름으로 잰다 */
  function hitId(h){ return JSON.stringify([fold(h[0])].concat(h.slice(1))); }
  function bandOf(x){ try { return JSON.parse(x.getAttribute('data-tclash')); } catch (_) { return []; } }
  function mineBand(x){ return !!one('[data-act="tfix"]', x); }
  function memberSeat(kind, key){ var s = seat(kind, key); return s && { tn: tnOf(s), tmode: tmOf(s), fac: facOf(s) }; }
  function drawTeamBands(){
    if (!tbands.length) return;
    var now = {};
    teamHits(draftRows(), slotRows().map(pOf), draftGroups()).forEach(function(h){ now[hitId(h)] = 1; });
    tbands.forEach(function(x){
      var b = bandOf(x), t, o;
      if (mineBand(x)) { x.hidden = !now[JSON.stringify(b)]; return; }
      t = memberSeat(b[1], b[2]); o = memberSeat(b[3], b[4]);
      x.hidden = !!t && !!o && !memberClash(b[0], t, o);         // 이 화면에 행이 없는 쪽(사이트가 숨긴 화면)은 서버 말을 둔다
    });
  }
  // 띠가 말하는 자리의 열쇠 — 그 행과 머리에도 왼쪽 선이 선다
  function teamSides(kind){
    return tbands.filter(function(x){ return !x.hidden; }).reduce(function(l, x){
      var b = bandOf(x);
      return l.concat(b[1] === kind ? [b[2]] : [], b[3] === kind ? [b[4]] : []);
    }, []);
  }
  // 이름 단추·아래 줄·읽기 이름·행 메뉴 이름 칸·겹침 표지를 초안대로(서버 mymenu_page._name_parts·_clash_bands 와 같은 규칙)
  function drawNames(){
    var slots = slotRows(), cl = clashes(), dup = {}, plain = {};
    drawTeamBands();
    cl.forEach(function(c){ dup[c[1]] = 1; if (c[2]) { dup[c[2]] = 1; plain[c[2]] = 1; } });
    teamSides('name').forEach(function(p){ dup[p] = 1; });
    nameRows().forEach(function(r){
      var p = pOf(r), label = r.getAttribute('data-label'), f = fl(r), ren = label !== f, tab = isLocked(r) ? '' : r.getAttribute('data-tab') || '';
      var parts = [], aria = [label], b = r.querySelector('button.mm-lb'), m = markOf(ownOf(r), tnOf(r), tmOf(r)), otab = m ? ' mm-otab' : '';
      if (m) { parts.push(teamMark(r, m)); aria.push(m[2]); }
      if (ren && !(m && m[0] === 'own')) { parts.push(orig(NAME_FAC + f, '', m ? ' mm-ofac' : '')); aria.push(NAME_FAC + f); }
      if (facNote(r)) { parts.push(facMark(r)); aria.push(facNote(r)); }
      if (slots.indexOf(r) >= 0) {
        var t = tab || (ren ? label : '') || r.getAttribute('data-tl') || label;
        if (t !== label) { parts.push(orig('하단 탭 「' + t + '」', '', otab)); aria.push('하단 탭에서는 ' + t); }
      } else if (tab) { parts.push(orig('하단 탭에 들면 「' + tab + '」', '', otab)); aria.push('하단 탭에 들면 ' + tab); }
      if (AUTO_PS.indexOf(p) >= 0) parts.push(orig(NAME_AUTO.replace('이슈', afterWord(p)), 'mm-autol'));
      if (r.classList.contains('mm-auto')) aria.push('저절로 ' + afterWord(p) + ' 뒤에 선다');
      if (p === SEC_P) parts.push(orig(NAME_SEC, 'mm-secn'));
      if (plain[p] && !ren && !m) parts.push(orig(NAME_SAME));
      r.classList.toggle('mm-dup', !!dup[p]);
      if (b) {
        var tt = b.querySelector('.t'), sub = b.querySelector('.sub');
        if (tt) tt.textContent = label;
        if (sub) { sub.textContent = ''; parts.forEach(function(x){ sub.appendChild(x); }); }
        b.setAttribute('aria-label', aria.join(', ') + does(r));
        drawWhy(r);
      }
      drawMenu(r, '');
      relabel(r, label);
    });
    var some = cl.some(function(c){ return !isTeamClash(c); });
    bands.forEach(function(x){ x.hidden = !some; });
  }
  /* 재기(판단 49·57·64) — 글자 수로 어림하지 않고 제품 칸 CSS 로 그린 칸의 높이를 줄 높이로 나눈다. 하단 탭은 미리보기 칸 `.ntl`,
     시트·레일은 숨은 재기 칸 `.mm-meas`(둘 다 `--uz:1` 틀) */
  function linesOf(el){
    if (!el || !el.getClientRects().length) return 0;
    var cs = getComputedStyle(el), lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.25;
    return lh ? Math.max(1, Math.round(el.scrollHeight / lh)) : 1;
  }
  function measureText(k, text){
    var m = meas[k];
    if (!m) return 0;
    m.textContent = text || ' ';
    return linesOf(m);
  }
  function pvCell(p){
    var hit = null;
    all('li[data-pv]', pvList).forEach(function(li){ if (li.getAttribute('data-pv') === p) hit = li.querySelector('.ntl'); });
    return hit;
  }
  function setNote(el, note){
    el.className = (el.className.split(' ')[0]) + (note[0] ? ' ' + note[0] : '');
    el.textContent = '';
    if (note[0] && note[1]) el.appendChild(ic('warning'));
    if (note[1]) el.appendChild(document.createTextNode(note[1]));
  }
  // 미리보기 — 앞 넷(초안, 적는 동안은 적는 값) + 「검색」·「메뉴」(판단 27·52). 아이콘은 그 행의 것을 옮겨 쓴다
  function drawPv(){
    if (!pvList) return;
    all('li[data-pv]', pvList).forEach(function(li){ pvList.removeChild(li); });
    var before = one('li.mm-sr', pvList) || pvMenu;
    slotRows().forEach(function(r){
      var li = mk('li'), icn = r.querySelector('.mm-ic .msr');
      li.setAttribute('data-pv', pOf(r));
      if (icn) li.appendChild(icn.cloneNode(true));
      li.appendChild(mk('span', 'ntl', tabText(r)));
      pvList.insertBefore(li, before);
    });
    var pw = one('.mm-pvw', pv), wrapped = [], shut = 0;
    all('li[data-pv]', pvList).forEach(function(li){
      var t = li.querySelector('.ntl'), n = linesOf(t);
      li.classList.toggle('wrap', n > 1);
      if (n > 1) wrapped.push('「' + t.textContent + '」' + (n > 2 ? '(두 줄 뒤 말줄임)' : ''));
      if (n > 1 && isLocked(seat('name', li.getAttribute('data-pv')))) shut++;
    });
    if (!pw) return;
    pw.hidden = !wrapped.length;
    pw.textContent = '';
    if (wrapped.length) { pw.appendChild(ic('warning')); pw.appendChild(mk('span', '', wrapped.join(' ') + pvTail(wrapped.length - shut, shut))); }
  }
  // 600 밑 폭에서 이름이 두 줄이 된 행 — 그린 뒤 이름 높이로 단다(판단 64, 글자 수 어림 금지)
  function markTwo(){
    var n = narrow();
    all('.mm-row button.mm-lb').forEach(function(b){
      var t = b.querySelector('.t'), two = false;
      if (n && t && t.getClientRects().length) {
        var lh = parseFloat(getComputedStyle(t).lineHeight) || 0;
        two = lh > 0 && t.getBoundingClientRect().height > lh * 1.5;
      }
      b.classList.toggle('two', two);
    });
  }

  /* 고치기(판단 2·4) — 적용은 Enter·두 칸 밖으로 초점이 나감·저장 누름, 취소는 Esc. 잘못이면 칸이 남고 초점을 빼앗지 않는다 */
  function check(){
    var r = edit.r, n = normName(edit.inp.value), own = ownText(n.v, ownOf(r), baseName(r)), nm = stand(own, tnOf(r), tmOf(r), facOf(r));
    if (edit.g) {
      var k = gKey(edit.g), mine = groupRow(r, own), hits = toolHits(draftGroups().map(function(g){ return g.k === k ? mine : g; }), draftRows());
      var q = groupProblem(edit.inp.value, k, facOf(r), [], {}, {}, NAME_MAX, touch(), { base: baseName(r), hits: hits, teamed: teamStands(mine) });
      return { name: q.v, own: own, nm: nm, tab: null, e1: q.err, e2: '' };
    }
    // 내가 지은 묶음 이름과도 안 겹친다 — 공장 이름이나 팀 이름으로 돌아갈 때도 잰다(서버와 같다)
    var c = { name: n.v, own: own, nm: nm, tab: null, e1: n.err || nameProblem(n.v, !tmOf(r) ? fl(r) : own ? '' : n.v, takenFor(r, n.v), NAME_MAX)
      || (toolHits(draftGroups(), [nameRow(r, own, '')]).some(function(g){ return g[2] === 'screen'; }) ? takenText(nm) : ''), e2: '' };
    if (edit.tin) {
      var tv = normName(edit.tin.value);
      c.tab = tv.v;
      c.e2 = tv.err || nameProblem(tv.v, nm, takenFor(r, ''), TAB_MAX);
    }
    return c;
  }
  function paint(c){
    var e = edit, r = e.r, slot = slotRows().indexOf(r) >= 0, bad1 = e.shown && !!c.e1, bad2 = e.shown && !!c.e2;
    var short = c.tab && c.tab !== c.nm ? c.tab : '', cell = slot ? pvCell(pOf(r)) : null;
    e.bad = bad1 || bad2;
    e.cnt.textContent = cp(c.name) + '/' + NAME_MAX;
    var fresh = bad1 && !e.h.classList.contains('bad');
    e.h.classList.toggle('bad', bad1);
    if (bad1) e.inp.setAttribute('aria-invalid', 'true'); else e.inp.removeAttribute('aria-invalid');
    e.how.textContent = '';
    if (bad1) { e.how.appendChild(ic('report_problem')); e.how.appendChild(document.createTextNode(c.e1)); }
    else e.how.textContent = e.howText;
    if (e.by) e.by.hidden = bad1;
    if (fresh) reveal(e.h);                          // 거절 까닭이 막 섰다 — 붙은 저장 줄 밑에 숨지 않게
    if (e.g) return;                                 // 묶음 이름은 하단 탭·레일 칸에 안 서니 재지 않는다
    var o = { slot: slot, name: c.nm, short: short };
    if (slot) {
      o.lines = linesOf(cell);
      o.rail = measureText('rail', c.nm);
      var tl = r.getAttribute('data-tl') || '';
      if (c.nm !== fl(r)) o.tl = tl;
    } else {
      o.sheet = measureText('sheet', c.nm);
      o.rail = measureText('rail', c.nm);
    }
    setNote(e.fit, bad1 ? ['', ''] : fitNote(o));
    if (!e.tin) return;
    e.tcnt.textContent = cp(c.tab) + '/' + TAB_MAX;
    e.th.classList.toggle('bad', bad2);
    if (bad2) e.tin.setAttribute('aria-invalid', 'true'); else e.tin.removeAttribute('aria-invalid');
    e.ttail.textContent = '';
    if (bad2) { e.ttail.appendChild(ic('report_problem')); e.ttail.appendChild(document.createTextNode(c.e2)); }
    else e.ttail.textContent = '비우면 위 이름';
    setNote(e.tfit, bad2 ? ['', ''] : shortNote(short ? linesOf(cell) : 0));
  }
  // 적는 동안 — 글 수·미리보기·재기·(한 번 거절된 뒤면) 오류 줄을 바로 고친다
  function live(){ if (!edit) return; var c = check(); drawPv(); paint(c); facFold(edit.r, nowName(edit.r)); }
  function nameBtn(r){ return r.querySelector('button.mm-lb'); }       // `r` 은 행이나 묶음 머리
  function touch(){ return !!(coarse && coarse.matches); }
  function nameInput(value, aria, base){
    var inp = mk('input', 'mm-in');
    inp.type = 'text'; inp.value = value; inp.maxLength = 40; inp.spellcheck = false;
    if (base) inp.placeholder = base;                       // 비우면 설 이름
    inp.setAttribute('aria-label', aria);
    inp.setAttribute('enterkeyhint', 'done');
    inp.setAttribute('autocomplete', 'off');
    inp.setAttribute('aria-describedby', 'mm-hint');
    return inp;
  }
  function hintBox(cls){
    var h = mk('div', cls), how = mk('span', 'how'), fit = mk('span', 'fit'), cnt = mk('span', 'cnt');
    h.id = 'mm-hint';
    how.setAttribute('aria-live', 'polite');                // 오류 줄 — role 없이 알린다
    [how, fit, cnt].forEach(function(x){ h.appendChild(x); });
    return { h: h, how: how, fit: fit, cnt: cnt };
  }
  // 「비우면 …」과, 팀 값이 있는 칸의 누가·언제
  function backText(s){ return ' · 비우면 ' + (tmOf(s) ? '팀' : '공장') + ' 이름(' + baseName(s) + ')'; }
  function byHint(s, hint){
    if (!tmOf(s)) return null;
    var o = mk('span', 'tby');
    o.appendChild(ic('group'));
    o.appendChild(byParts(s, mk('span')));
    hint.h.insertBefore(o, hint.fit);
    return o;
  }
  function closeMenus(){ all('details.rowmenu[open]').forEach(function(d){ d.removeAttribute('open'); }); }
  function newBlank(){ return !!(edit && edit.g && !gName(edit.g)); }      // 이름을 아직 안 적은 새 묶음을 고치는 중
  // 묶음 이름 칸(이슈 #20514) — 행 이름 칸과 같은 키·정규화·오류 줄. `edit.r` 자리에 머리가, `edit.g` 에 그 목록이 든다
  function startGroupEdit(ul){
    var hd = gHead(ul);
    if (busy || drag) return;
    if (edit) {
      if (edit.g === ul) { edit.inp.focus({ preventScroll: true }); return; }
      if (!apply(true)) return;
    }
    closeMenus();
    if (isLocked(hd)) { toggleLock(hd); return; }
    dropLine(hd);
    var fac = gfac[gKey(ul)] || '', name = gName(ul), hint = hintBox('mm-hint g'), gh = one('.mm-gh', hd);
    var inp = nameInput(name, fac ? fac + ' 묶음 이름' : '새 묶음 이름', baseName(hd)), sfx = mk('span', 'gsx', '묶음');
    gh.hidden = true;
    gh.parentNode.insertBefore(inp, gh.nextSibling);
    gh.parentNode.insertBefore(sfx, inp.nextSibling);
    hd.classList.add('editing');
    hd.parentNode.insertBefore(hint.h, hd.nextSibling);
    var howText = (touch() ? '완료하면 적용' : 'Enter 적용 · Esc ' + (name ? '취소' : '는 새 묶음을 걷는다'))
      + (fac ? backText(hd) : name ? ' · 새 묶음은 이름이 있어야 한다' : ' · 머리는 「이름 묶음」으로 선다');
    edit = { r: hd, g: ul, inp: inp, li: hint.h, h: hint.h, how: hint.how, howText: howText, fit: hint.fit, cnt: hint.cnt, tin: null,
      sfx: sfx, shown: false, bad: false, by: byHint(hd, hint) };
    quiet();
    draw();
    bar();
    inp.focus({ preventScroll: true });
    inp.select();
    reveal(hd);
    reveal(hint.h);
  }
  // 초점이 간 자리를 보이게 — 저장 줄에 안 숨는 여백은 CSS `scroll-margin-bottom` 이 든다
  function reveal(el){ if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' }); }
  function startEdit(r){
    if (busy || drag || !r || !nameBtn(r)) return;
    if (edit) {
      if (edit.r === r) { edit.inp.focus({ preventScroll: true }); return; }
      if (!apply(true)) return;
    }
    closeMenus();
    if (isLocked(r)) { toggleLock(r); return; }
    dropLine(r);
    var b = nameBtn(r), f = fl(r), p = pOf(r), slot = slotRows().indexOf(r) >= 0;
    var inp = nameInput(r.getAttribute('data-label'), f + ' 메뉴 이름', baseName(r));
    b.hidden = true;
    b.parentNode.insertBefore(inp, b.nextSibling);
    r.classList.add('editing');
    var li = mk('li', 'mm-hintli'), hint = hintBox('mm-hint');
    var howText = (touch() ? '완료하면 적용' : 'Enter 적용 · Esc 취소') + backText(r)
      + (p === SEC_P ? ' · 조수 단추·조수 창은 「조수」 그대로' : '');
    li.appendChild(hint.h);
    edit = { r: r, inp: inp, li: li, h: hint.h, how: hint.how, howText: howText, fit: hint.fit, cnt: hint.cnt, tin: null, shown: false, bad: false,
      by: byHint(r, hint) };
    if (slot) {
      var th = mk('div', 'mm-hint mm-tabh'), lab = mk('label', 'tlab', '하단 탭 짧은 이름'), tin = mk('input', 'mm-tin');
      th.id = 'mm-thint';
      tin.type = 'text'; tin.id = 'mm-tin'; tin.value = r.getAttribute('data-tab') || ''; tin.maxLength = 40; tin.spellcheck = false;
      tin.setAttribute('enterkeyhint', 'done');
      tin.setAttribute('autocomplete', 'off');
      tin.setAttribute('aria-describedby', 'mm-thint');
      lab.htmlFor = 'mm-tin';
      var ttail = mk('span', 'how'), tfit = mk('span', 'fit'), tcnt = mk('span', 'cnt');
      ttail.setAttribute('aria-live', 'polite');
      [lab, tin, ttail, tfit, tcnt].forEach(function(x){ th.appendChild(x); });
      li.appendChild(th);
      edit.tin = tin; edit.th = th; edit.ttail = ttail; edit.tfit = tfit; edit.tcnt = tcnt;
    }
    r.parentNode.insertBefore(li, r.nextSibling);
    quiet();
    live();
    bar();
    inp.focus({ preventScroll: true });
    inp.select();
    if (li.scrollIntoView) li.scrollIntoView({ block: 'nearest' });
  }
  // 고치기 끝 — 칸·아래 줄을 걷고 이름 단추를 되살린다
  function close(){
    var e = edit;
    edit = null;
    if (e.li.parentNode) e.li.parentNode.removeChild(e.li);
    if (e.inp.parentNode) e.inp.parentNode.removeChild(e.inp);
    if (e.g) { e.sfx.parentNode.removeChild(e.sfx); one('.mm-gh', e.r).hidden = false; }
    e.r.classList.remove('editing');
    var b = nameBtn(e.r);
    if (b) b.hidden = false;
    return e;
  }
  function backTo(e){
    var b = nameBtn(e.r);
    if (window._kb0 && window._kb0.giveBack) window._kb0.giveBack(e.li, b, head);
    else if (b) b.focus({ preventScroll: true });
  }
  // 적용 → 맞으면 true. `soft` 는 초점이 이미 밖으로 나간 적용(흐림·다른 동작·저장) — 초점을 옮기지 않는다
  function apply(soft){
    if (!edit) return true;
    var c = check();
    if (c.e1 || c.e2) {
      edit.shown = true;
      drawPv();
      paint(c);
      bar();
      return false;
    }
    if (edit.g) {
      var ge = close(), was = gName(ge.g);
      setOwn(ge.r, c.own);
      quiet();
      if (was !== c.nm) ge.r.classList.add('mm-just');
      draw();
      bar();
      if (!soft) backTo(ge);
      return true;
    }
    var r = edit.r, label = c.nm, had = r.getAttribute('data-tab') || '', tab = c.tab === null ? had : c.tab;
    // 제 이름과 같은 짧은 이름은 지운 것(서버도 담지 않는다). 팀 이름과 같은 저장된 짧은 이름은 서버가 담아 두니 안 고쳤으면 그대로 둔다
    if (tab === label && !(tmOf(r) && !c.own && tab === had)) tab = '';
    var e = close();
    setOwn(r, c.own);
    r.setAttribute('data-tab', tab);
    quiet();
    draw();
    bar();
    if (!soft) backTo(e);
    return true;
  }
  function cancelEdit(){
    if (!edit) return;
    var blank = newBlank(), e = close();
    if (blank) dropBox(e.g);                          // 이름 없는 새 묶음은 걷는다
    draw();
    bar();
    if (blank) focusFirst([one('[data-act="gadd"]', gfoot)]); else backTo(e);
  }
  function dropBox(ul){ restCard.removeChild(ul.parentNode); regroup(); }
  // 묶음 「공장 이름으로」·「팀 이름으로」 — 그 이름을 다른 묶음이 쓰고 있으면 저장 줄이 까닭을 말하고 저장을 막는다
  function putGroup(ul, own){
    var hd = gHead(ul);
    if (busy || drag || isLocked(hd)) return;
    if (edit && edit.g !== ul && !apply(true)) return;
    if (edit) close();
    setOwn(hd, own);
    dropLine(hd);
    quiet();
    hd.classList.add('mm-just');
    draw();
    bar();
    focusFirst([nameBtn(hd)]);
  }
  // 「공장 이름으로」 — 내 이름을 지운다(짧은 이름은 그대로, 공장 이름과 같아지면 지운 것). 팀 기본값이 있으면 지우면 팀 이름이 서니 공장 이름을 내
  // 이름으로 담는다. 「팀 이름으로」는 내 이름을 지운다(이슈 #20622)
  function facOwn(s){ return tmOf(s) ? facOf(s) : ''; }
  function putName(r, own){
    if (busy || drag || isLocked(r)) return;
    if (edit && edit.r !== r && !apply(true)) return;
    if (edit) close();
    setOwn(r, own);
    dropLine(r);
    if (r.getAttribute('data-tab') === (own || fl(r))) r.setAttribute('data-tab', '');
    quiet();
    draw();
    bar();
    var b = nameBtn(r);
    if (b) b.focus({ preventScroll: true });
  }
  function editDirty(){
    return !!edit && (normName(edit.inp.value).v !== (edit.g ? gName(edit.g) : edit.r.getAttribute('data-label'))
      || (!!edit.tin && normName(edit.tin.value).v !== (edit.r.getAttribute('data-tab') || '')));
  }
  root.addEventListener('input', function(e){ if (edit && (e.target === edit.inp || e.target === edit.tin)) { live(); bar(); } });
  // 잠긴 까닭 줄은 Esc 로 접힌다 — 열린 ⋯ 안의 Esc 는 메뉴 몫이다
  root.addEventListener('keydown', function(e){
    if (edit || e.key !== 'Escape' || e.defaultPrevented || e.target.closest('details[open]')) return;
    var x = lines.filter(function(l){ return l.why && (l.s.contains(e.target) || l.el.contains(e.target)); })[0];
    if (!x) return;
    e.preventDefault();
    clearLine(x.s);
    focusFirst([nameBtn(x.s)]);
  });
  root.addEventListener('keydown', function(e){
    if (!edit || (e.target !== edit.inp && e.target !== edit.tin)) return;
    if (e.key === 'Escape') {
      // 두 칸 어디서든 취소 — 한 층만 닫는다(kbdbase.js 의 칸 Esc·keys.js 가 비켜 간다)
      if (window._kb0 && window._kb0.takeEsc ? window._kb0.takeEsc(e) : !e.defaultPrevented && (e.preventDefault(), true)) cancelEdit();
      return;
    }
    if (e.isComposing || e.keyCode === 229 || e.ctrlKey || e.metaKey || e.altKey) return;   // 한글 조합 중 Enter 는 조합 끝이다
    if (e.key === 'Enter') { e.preventDefault(); apply(false); }
    else if (e.key === 'Tab' && !e.shiftKey && e.target === edit.inp && edit.tin) { e.preventDefault(); edit.tin.focus(); }
    else if (e.key === 'Tab' && e.shiftKey && e.target === edit.tin) { e.preventDefault(); edit.inp.focus(); }
  });
  // 두 칸 밖(그 행·아래 줄 밖)으로 초점이 나가면 적용 — 창을 떠난 것(다른 창·탭)은 나간 것이 아니다
  root.addEventListener('focusout', function(e){
    if (!edit || (e.target !== edit.inp && e.target !== edit.tin)) return;
    var cur = edit, to = e.relatedTarget;
    if (to && (cur.r.contains(to) || cur.li.contains(to))) return;
    setTimeout(function(){
      if (edit !== cur || !document.hasFocus()) return;
      var a = document.activeElement;
      if (a && (cur.r.contains(a) || cur.li.contains(a))) return;
      apply(true);
    }, 0);
  });

  /* ── 다시 그리기 ── */
  function drawSug(){
    var st = root.getAttribute('data-state'), rows = pool(), by = {};
    rows.forEach(function(x){ by[x.p] = x; });
    var picked = st === 'ok' ? suggest(rows, min) : [];
    var c = sugCopy(st, picked.map(function(p){ return { label: by[p].label, days: by[p].days }; }), min);
    sug.textContent = '';
    if (c.btn) {
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'btn sm ghost'; b.setAttribute('data-act', 'suggest'); b.textContent = c.btn;
      sug.appendChild(b);
    }
    var m = document.createElement('span');
    m.textContent = c.meta;
    sug.appendChild(m);
  }
  // 끊는 줄 둘(판단 58) — 서버 `_mine_card` 와 같은 자리·글(`cuts`). 글의 이름은 초안의 지금 이름이다
  function cutLi(cls){ var li = mk('li', cls); li.setAttribute('aria-hidden', 'true'); return li; }
  function pastRow(r){
    var at = r.nextSibling;
    while (at && at.nodeType === 1 && at.classList.contains('mm-hintli')) at = at.nextSibling;   // 그 행의 아래 줄 뒤
    return at;
  }
  function drawCuts(){
    [cut, cut2].forEach(function(c){ if (c && c.parentNode) c.parentNode.removeChild(c); });
    var rs = rowsIn(mine), by = {}, c = cuts(rs.map(function(r){
      by[pOf(r)] = r;
      return [pOf(r), isAuto(r) ? 'auto' : r.classList.contains('off') ? 'off' : 'on'];
    }));
    if (c.at < 0) return;
    cut = cut || cutLi('mm-cut');
    cut.textContent = CUT + c.foot.map(function(p){ return by[p].getAttribute('data-label'); }).join('·');
    mine.insertBefore(cut, pastRow(rs[c.at]));
    if (c.at2 < 0) return;
    cut2 = cut2 || cutLi('mm-cut mm-cut2');
    cut2.textContent = CUT_TOP;
    mine.insertBefore(cut2, pastRow(rs[c.at2]));
  }
  /* 저절로 선 화면(판단 63, 앞 화면이 같으면 `data-auto-p` 의 차례로 잇달아 선다) — 초안이 서버 `ui.field_auto` 조건을 채우면 그 행을 내 메뉴 앞 화면 행 바로 뒤 저절로 행으로 세우고,
     풀리면 제 묶음 자리로 돌린다(내 메뉴에 넣었거나 숨겼으면 그 자리 그대로). 모든 바꿈 뒤 `draw()` 가 먼저 부른다 */
  function unauto(r){ r.classList.remove('mm-auto'); r.removeAttribute('data-auto'); }
  function autoSync(){
    var by = {}, leads = {}, dr = draft(), hid = hiddenPaths();
    all('.mm-row').forEach(function(x){ by[pOf(x)] = x; });
    mineRows().forEach(function(x){ leads[pOf(x)] = x; });
    AUTO_PS.forEach(function(p){
      var r = by[p], after = afterOf(p), lead = leads[after];
      if (!r) return;
      if (!autoOn(dr, hid, after, p, true)) {
        if (isAuto(r)) { unauto(r); if (r.parentNode === mine) putBack(r); }
        return;
      }
      if (!lead) return;
      r.classList.add('mm-auto');
      r.setAttribute('data-auto', '1');
      // 이미 앞 행(「이슈」나 앞 저절로 행) 바로 뒤(사이에 아래 줄·끊는 줄만)면 옮기지 않는다 — 다시 붙이면 그 행 안 초점이 떨어진다
      var prev = r.parentNode === mine ? r.previousElementSibling : null;
      while (prev && !prev.classList.contains('mm-row')) prev = prev.previousElementSibling;
      if (prev !== lead) mine.insertBefore(r, pastRow(lead));
      leads[after] = r;
    });
  }
  function draw(){
    autoSync();
    lines.forEach(placeLine);              // 옮긴 행을 따라간다 — 끊는 줄(`drawCuts`)이 그 뒤에 선다
    var rs = mineRows(), on = standing(), none = !rs.length, au = rowsIn(mine).filter(isAuto).length;
    mBadge.textContent = badge(on.length, rs.length - on.length, au);
    if (rs.length > on.length && offTitle) mBadge.setAttribute('title', offTitle); else mBadge.removeAttribute('title');
    [mBadge, mColh, pv, mine, foot].forEach(function(el){ if (el) el.hidden = none; });
    empty.hidden = !none;
    all('p[data-when]', empty).forEach(function(p){
      p.hidden = p.getAttribute('data-when') === 'fresh' ? saved.length > 0 : saved.length === 0;
    });
    drawCuts();
    if (hidList) {
      var nh = rowsIn(hidList).length;
      hidList.hidden = !nh;
      if (hEmpty) hEmpty.hidden = !!nh;
      if (hBadge) hBadge.textContent = badge(nh, 0);
    }
    if (none) drawSug();
    drawHome();
    // 이름(이슈 #20485) — 아래 줄·겹침을 초안대로, 미리보기를 다시 그리고 잰다(고치는 중이면 그 칸 아래 줄도)
    drawNames();
    drawGroups();                // `drawNames` 가 읽기 이름의 화면 이름을 바꾼 뒤 — 「빼기」의 말을 통째로 다시 쓴다
    drawPv();
    if (edit) paint(check());
    markTwo();
  }
  // 첫 화면 — 내 메뉴에서 빠진 화면은 첫 화면도 풀린다(서버 mymenu.save 와 같은 규칙). 표지·행 메뉴 글·첫 화면 줄을 초안대로
  function drawHome(){
    var hr = null;
    mineRows().forEach(function(r){ if (r.getAttribute('data-p') === homeP && !r.classList.contains('off')) hr = r; });
    if (!hr) homeP = '';
    all('.mm-row').forEach(function(r){
      var on = r === hr, b = r.querySelector('.mm-homeb'), mi = r.querySelector('[data-act="home"]');
      if (b) b.hidden = !on;
      if (mi) mi.textContent = on ? HOME_OFF : HOME_ON;
    });
    if (!homeLine) return;
    var n = one('.mm-homen', homeLine), t = one('.mm-homet', homeLine);
    if (n) n.textContent = hr ? hr.getAttribute('data-label') : (homeLine.getAttribute('data-home-none') || '');   // 서버 HOME_NONE
    if (t) t.textContent = ' — ' + (hr ? HOME_TAIL_ON : HOME_TAIL_OFF);
  }
  var lostBar = null, lostDone = '';       // 저장하는 사이 팀이 잠가 빠진 이름을 말하는 줄(이슈 #20622)과 그때의 상태 글
  function setStat(t){ if (stat.textContent !== t) stat.textContent = t; }
  // 「바꾼 것」을 견줄 초안 꼴(`changes` 의 `b`) — 저장값 꼴 `base0` 은 처음 연 값이다(끝의 시작 자리에서 짓는다)
  function shape(){
    var nd = namesDraft(), label = {}, tn = {};
    nameRows().forEach(function(r){ if (tmOf(r)) tn[pOf(r)] = tnOf(r); });
    all('.mm-row').forEach(function(r){ label[pOf(r)] = r.getAttribute('data-label'); });
    return { mine: draft(), home: homeP, name: nd.name, tab: nd.tab, tn: tn, hide: hiddenPaths(), order: arrange('data-g', 'data-i'),
      groups: groupShape(boxes()), gfac: gfac, label: label, fl: fl0, slots: slotRows().map(pOf) };
  }
  // 600 밑 폭의 「바꾼 것 n」 펼침 — `list` 가 없으면 접고 감춘다
  function drawChg(list){
    if (!chg) return;
    chg.hidden = !list;
    if (!list) { chg.removeAttribute('open'); return; }
    var t = statText(list, true, '');
    if (chgn.textContent !== t) chgn.textContent = t;
    var k = JSON.stringify(list);
    if (chgl._k === k) return;
    chgl._k = k;
    chgl.textContent = '';
    list.forEach(function(x){ chgl.appendChild(mk('li', '', x)); });
  }
  /* 저장 줄(판단 30) — 바뀐 것 없고 고치는 중이 아니면 카드 끝 제자리(`data-idle`), 아니면 바닥에 붙는다. 상태 글은 `statText`, 겹침으로
     저장이 막히면 늘 그 까닭을 말한다. 마지막 동작 글(`msg`)은 읽기 칸 `.mm-say` 가 읽어 준다(상태 글 자리에는 서지 않는다).
     붙은 줄의 높이는 4의 배수로 올려 `--mm-barh` 로 내린다 — 행이 초점을 받아 굴러올 때 줄 밑에 숨지 않는 여백이다 */
  function bar(){
    keep();
    hold();
    var ch = changed(), n = narrow(), list = changes(base0, shape());
    var idle = !ch && !edit && !failed && !busy && !lostBar && !noteBar;
    revertB.hidden = !ch;
    if (barEl) { if (idle) barEl.setAttribute('data-idle', ''); else barEl.removeAttribute('data-idle'); }
    var spoken = msg ? (n ? msg.short : msg.long) : '';
    if (say && say.textContent !== spoken) say.textContent = spoken;
    // 고치는 중이면 저장이 적용하고 저장한다(판단 4). 잘못된 칸·초안의 겹침(저장 뒤 생긴 겹침 띠 포함)은 풀릴 때까지 막는다
    var cl = edit || busy ? [] : blockers().map(function(c){ return takenText(c[0]); }).concat(newHits().map(hitText));
    var blank = newBlank() && !normName(edit.inp.value).v, blocked = !!(edit && edit.bad) || blank || cl.length > 0;
    var open = n && list.length && !busy && !edit && !cl.length;
    drawChg(open ? list : null);
    stat.hidden = !!open;
    if (busy) { saveB.disabled = true; setStat('저장하는 중'); }
    else {
      saveB.disabled = blocked || !(ch || failed || edit);
      saveB.textContent = failed ? '다시 저장' : '저장';
      setStat(cl.length ? cl[0] : lostBar && !list.length && !edit && lostDone ? lostDone : statText(list, n, edit ? (edit.bad ? 'bad' : blank ? 'new' : 'edit') : '', touch()));
    }
    root.style.setProperty('--mm-barh', idle || !barEl ? '0px' : Math.ceil(barEl.getBoundingClientRect().height / 4) * 4 + 'px');
    // 하단 탭 높이 — 칸 이름이 두 줄이면(판단 57) 52 를 넘는다. 줄이 그만큼 올라서야 탭에 안 덮인다(offsetHeight 는 숨김 이동을 안 탄다)
    var nv = document.querySelector('body > nav');
    root.style.setProperty('--mm-navh', nv && nv.offsetHeight ? nv.offsetHeight + 'px' : '');
  }

  /* ── 이 기기에 남기기(이슈 #20683, `web/keep.js` 이름 `mymenu`) ── */
  var K = null, KEEP = 'mymenu';                          // 셸 묶음은 문서 끝에 서서 이 스크립트보다 늦다 — `begin` 이 잡는다
  var piece0 = {}, mem = {}, memB = {}, memT = '{}';      // 저장값의 조각, 마지막으로 적었거나 받은 초안과 그 바탕, 그 글
  var kept = false, noteBar = null, behind = false;       // behind: 다른 창이 저장해 이 화면의 저장값이 옛것이다
  function editSeat(){ return edit.g ? ['group', gKey(edit.g)] : ['name', pOf(edit.r)]; }
  function pieces(){
    var o = { mine: draft(), home: homeP, order: arrange('data-g', 'data-i'), reset: greset ? 1 : 0 };
    all('.mm-row').forEach(function(r){
      var p = pOf(r);
      if (r.hasAttribute('data-g')) o['hide:' + p] = r.getAttribute('data-hid') === '1' ? 1 : 0;
      if (named(r)) { o['name:' + p] = ownOf(r); o['tab:' + p] = r.getAttribute('data-tab') || ''; }
    });
    groups.forEach(function(ul){ o['group:' + gKey(ul)] = ownOf(gHead(ul)); });
    if (editDirty()) o.edit = editSeat().concat(edit.inp.value, edit.tin ? edit.tin.value : null);
    else if (newBlank()) {                          // 이름을 한 글자도 안 적은 새 묶음은 남길 것이 없다
      var k = gKey(edit.g);
      delete o['group:' + k];
      o.order = o.order.filter(function(e){ return e[0] !== k; });
    }
    return o;
  }
  // 초안이 달라졌으면 적는다 — 그대로면 안 적는다(다른 창의 초안을 덮지 않고, 두 창이 서로 되받아 적지 않게)
  function keep(first){
    if (leaving || !K) return;
    var v = changed() || editDirty() ? patch(pieces(), piece0) : {}, b = {}, t = JSON.stringify(v);
    if (first || t !== memT) {
      Object.keys(v).forEach(function(k){ b[k] = k in mem && k in memB ? memB[k] : k in piece0 ? piece0[k] : null; });
      mem = v; memB = b; memT = t;
      kept = K.set(KEEP, v, b);
    }
    if (edit) [edit.inp, edit.tin].forEach(function(x){ if (x) K.own(x, kept); });
  }
  // 되살린 초안에 붙는 한 줄 — 저장 줄 맨 위
  function sayKept(stale, lost){
    var t = keptText(stale, lost);
    if (!t) { if (noteBar) noteBar.parentNode.removeChild(noteBar); noteBar = null; return; }
    if (!barEl) return;
    if (!noteBar) { noteBar = mk('div', 'mm-kept'); noteBar.setAttribute('role', 'status'); barEl.insertBefore(noteBar, barEl.firstChild); }
    noteBar.textContent = t;
  }
  function boxOf(k){ return groups.filter(function(ul){ return gKey(ul) === k; })[0] || null; }
  // 묶음과 화면 차례를 초안대로 세운다. `v` 의 새 묶음 열쇠를 그새 다른 곳이 썼으면 새 열쇠로 바꿔 돌려준다(`{옛 열쇠: 새 열쇠}`)
  function takeOrder(v, was, miss){
    var key = {}, list = [], have = {}, at = {}, cur = gKeys(), old = was.map(function(e){ return e[0]; });
    var from = {}, by = {}, rs = all('.mm-row[data-g]'), cap = groupCap(GMAX, snap0.boxes.length);
    var held = gkeep.order.map(function(e){ return e[0]; }).concat(Object.keys(gkeep.names), gkeep.gone);
    was.forEach(function(e){ e[1].forEach(function(p){ from[p] = e[0]; }); });
    rs.forEach(function(r){ by[pOf(r)] = 1; });
    boxes().concat(snap0.boxes).forEach(function(x){ var k = x[0].getAttribute('data-group-box'); have[k] = have[k] || x[0]; });
    v.order.forEach(function(e){
      var k = e[0], own = v['group:' + k] || '', custom = /^\+/.test(k), fresh = old.indexOf(k) < 0, nk = k;
      if (cur.indexOf(k) >= 0 && !(custom && fresh)) list.push([have[k], ownOf(one('.mm-ghead', have[k]))]);
      else {
        var typed = custom && v.edit && v.edit[0] === 'group' && v.edit[1] === k;
        if (held.indexOf(k) >= 0 || !(custom ? own || typed : k in gfac) || list.length >= cap) { if (fresh) miss('group:' + k); return; }
        if (custom && cur.indexOf(k) >= 0) nk = nextKey(gUsed);
        gUsed.push(nk);
        list.push([nk === k && have[k] || makeBox(nk, ''), own]);
      }
      key[k] = nk;
      e[1].forEach(function(p, i){
        at[p] = [nk, i];
        if (!by[p] && from[p] !== k) miss(p);          // 옮긴 화면이 없어졌다. 차례에만 든 화면은 사람이 고친 것이 아니라 안 센다
      });
    });
    groups.forEach(function(ul){ var k = gKey(ul); if (old.indexOf(k) < 0 && !list.some(function(x){ return x[0] === have[k]; })) list.push([have[k], ownOf(gHead(ul))]); });   // 그새 생긴 묶음
    if (!list.length) return key;
    setBoxes(list);
    rs.forEach(function(r){
      var a = at[pOf(r)];
      if (a) r.setAttribute('data-g', a[0]);
      r.setAttribute('data-i', String(a ? a[1] : 1e4 + iOf(r)));      // 그새 생긴 화면은 제 묶음 끝에
    });
    rs = rs.filter(function(r){ return r.parentNode !== mine && r.parentNode !== hidList; });
    rs.forEach(function(r){ if (r.parentNode) r.parentNode.removeChild(r); });
    rs.sort(function(a, b){ return iOf(a) - iOf(b); }).forEach(putBack);
    return key;
  }
  // 저장값 그대로인 화면에 초안을 놓는다 → 메뉴가 바뀌어 못 놓은 것의 수. 팀이 잠근 이름은 덮지 않는다
  function take(v, b){
    var lost = {}, by = {}, key = {}, ed = v.edit;
    function miss(k){ lost[k.replace(/^(hide|name|tab):/, '')] = 1; }
    all('.mm-row').forEach(function(r){ by[pOf(r)] = r; });
    if (v.reset) greset = true;
    if (v.order) key = takeOrder(v, b.order || v.order, miss);
    Object.keys(v).forEach(function(k){
      var m = /^(hide|name|tab|group):(.*)$/.exec(k), r = m && by[m[2]], h;
      if (!m) return;
      if (m[1] === 'group') {
        h = boxOf(key[m[2]] || m[2]);
        h = h && gHead(h);
        if (h && !isLocked(h)) setOwn(h, v[k]); else if (!eq(b[k], v[k]) && (h || k in b && b[k] !== null)) miss(k);
      } else if (!r || (m[1] === 'hide' ? !hidList || !r.hasAttribute('data-g') : !named(r) || isLocked(r))) miss(k);
      else if (m[1] === 'name') setOwn(r, v[k]);
      else if (m[1] === 'tab') r.setAttribute('data-tab', v[k]);
      else if (v[k]) { r.setAttribute('data-hid', '1'); if (r.parentNode !== mine || isAuto(r)) { unauto(r); hidList.appendChild(r); } }
      else { r.removeAttribute('data-hid'); if (r.parentNode === hidList) putBack(r); }
    });
    if (v.mine) restore(v.mine.filter(function(p){ var ok = !!by[p] && !by[p].hasAttribute('data-nofirst'); if (!ok) miss(p); return ok; }));
    if ('home' in v) { if (!v.home || draft().indexOf(v.home) >= 0) homeP = v.home; else miss(v.home); }
    if (ed && ed[0] === 'group') ed[1] = key[ed[1]] || ed[1];
    return lost;
  }
  // 적용 전이던 이름 칸 — 다시 열어 그 글을 넣고 적용한다(칸을 떠난 것과 같다). 못 쓰는 이름이면 까닭과 함께 연 채로 남는다
  function takeEdit(ed){
    var g = ed[0] === 'group' ? boxOf(ed[1]) : null, y = window.scrollY;
    var s = g ? gHead(g) : ed[0] === 'name' ? nameRows().filter(function(r){ return pOf(r) === ed[1]; })[0] : null;
    if (!s || isLocked(s)) return false;
    if (g) startGroupEdit(g); else startEdit(s);
    if (!edit || edit.r !== s) return false;
    edit.inp.value = ed[2];
    if (edit.tin && ed[3] !== null) edit.tin.value = ed[3];
    live();
    if (apply(true)) window.scrollTo(0, y);
    return true;
  }
  function toSaved(){ restore(saved); restoreTools(); homeP = savedHome; restoreNames(); }
  function returnDraft(){
    var e = K.get(KEEP), v = e && e.v, own, lost;
    if (!v || typeof v !== 'object') { keep(changed() || editDirty()); return; }
    if (changed() || editDirty()) {                  // 되살리기 전에 이미 고쳤다 — 그 조각이 이긴다
      own = patch(pieces(), piece0);
      Object.keys(own).forEach(function(k){ v[k] = own[k]; });
      if (edit) close();
      toSaved();
    }
    mem = v; memB = e.base || {};
    lost = take(v, memB);
    draw();
    if (v.edit && !takeEdit(v.edit)) lost[v.edit[1]] = 1;
    keep(true);
    sayKept(staleAt(mem, memB, piece0), Object.keys(lost).length);
    bar();
  }
  // 지금 다시 받으면 잃는 것이 있다 — 보내는 중, 끄는 중, 이 기기에 못 남긴 고침. `wdFresh` 가 이 표지를 보고 미룬다(행은 입력 칸이 아니라 스스로는 모른다)
  function hold(){
    if (busy || drag || !kept && (changed() || editDirty())) root.setAttribute('data-fresh-hold', ''); else root.removeAttribute('data-fresh-hold');
  }
  // 다른 창이 저장했다 — 서버에서 다시 받는다. 여기서 고친 것은 초안에 남아 새 저장값 위에 다시 선다
  function renew(now){
    behind = true;
    hold();
    if (window.wdFresh && window.wdFresh.check) window.wdFresh.check('keep', now);
  }
  // 다른 창이 초안을 바꿨다(저장했거나 버렸으면 null). 여기서 이름을 적거나 끄는 중이면 두고, 여기 것은 남기지 못한 것으로 친다 — 떠나기 전에 묻고, 다음 바꿈이 다시 적는다
  function followDraft(e){
    if (leaving) return;
    if (busy || drag || editDirty() || !kept && changed()) {
      kept = false; memT = '';
      if (edit) [edit.inp, edit.tin].forEach(function(x){ if (x) K.own(x, false); });
      if (!e) renew();
      return;
    }
    var v = e && e.v || {};
    if (edit) close();
    quiet();
    toSaved();
    mem = v; memB = e && e.base || {};
    take(v, memB);
    draw();
    kept = true; memT = JSON.stringify(changed() ? patch(pieces(), piece0) : {});
    sayKept(staleAt(mem, memB, piece0), 0);
    bar();
    if (!e) renew();
  }
  function quiet(){
    msg = null;
    all('.mm-just').forEach(function(r){ r.classList.remove('mm-just'); });
    all('li.mm-whyli').forEach(closeWhy);
    closeLocks();
    if (lostBar) { lostBar.parentNode.removeChild(lostBar); lostBar = null; }
    if (noteBar) sayKept(staleAt(mem, memB, piece0), 0);       // 「뺐다」는 한 번 읽히면 되고, 「쓰는 사이 바뀌었다」는 저장하거나 버릴 때까지 남는다
    if (failed) { failed = false; err.hidden = true; }
  }

  /* ── 자리 옮김 전환(FLIP, 300ms — 길이는 CSS `.mm-moving` 의 var(--t-med)) ── */
  function movers(){ return all('.mm-row, .mm-ghead, .mm-gempty:not([hidden])'); }       // 묶음을 옮기면 머리와 빈 묶음 줄도 행과 함께 미끄러진다
  function snap(){ return movers().map(function(r){ return { r: r, t: r.getBoundingClientRect().top, l: r.parentNode }; }); }
  function flip(before){
    if (reduce && reduce.matches) return;
    var moved = [];
    before.forEach(function(b){
      var r = b.r;
      if (b.l !== r.parentNode || !root.contains(r) || r.hidden) return;       // 목록을 건너간 행은 `.mm-just`·글이 알린다
      var d = b.t - r.getBoundingClientRect().top;
      if (!d) return;
      r.classList.remove('mm-moving');
      r.style.transform = 'translateY(' + d + 'px)';
      moved.push(r);
    });
    if (!moved.length) return;
    root.getBoundingClientRect();                    // 옛 자리를 먼저 확정한다 — 안 하면 두 값이 합쳐져 전환이 안 선다
    requestAnimationFrame(function(){
      moved.forEach(function(r){ r.classList.add('mm-moving'); r.style.transform = ''; });
      // 전환이 끝나지 않고 끊기는 길(행이 숨은 묶음에 들거나 다음 동작이 덮을 때)에도 표식을 걷는다
      setTimeout(function(){ moved.forEach(function(r){ r.classList.remove('mm-moving'); }); }, 400);
    });
  }
  function settled(e){
    var t = e.target;
    if (e.propertyName === 'transform' && t.classList && t.classList.contains('mm-moving')) t.classList.remove('mm-moving');
  }
  root.addEventListener('transitionend', settled);
  root.addEventListener('transitioncancel', settled);
  // 초안을 바꾸는 동작 하나 — 저장 중·끄는 중에는 받지 않는다
  function act(fn){
    if (busy || drag) return false;
    if (edit && !apply(true)) return false;          // 고치던 이름을 먼저 적용한다 — 잘못이면 그 칸이 남고 동작은 쉰다
    var before = snap();
    quiet();
    fn();
    draw();
    flip(before);
    bar();
    if (noteBar && !changed()) { sayKept(false, 0); bar(); }
    return true;
  }

  /* ── 행 메뉴 ── */
  var SUB_ONE = '묶음이 하나뿐이라 옮길 곳이 없다';
  // 「다른 묶음으로」가 갈 곳이 없으면 — `disabled` 가 아니라 초점을 받고 까닭 줄이 말한다(「묶음 지우기」와 같다)
  function subWhy(b, none){
    var w = b.nextElementSibling, had = w && w.classList.contains('mm-subwhy');
    flag(b, 'aria-disabled', none, 'true');
    if (none && !had) b.parentNode.insertBefore(mk('span', 'mi-why mm-subwhy', SUB_ONE), b.nextSibling);
    else if (!none && had) w.parentNode.removeChild(w);
  }
  function sync(d){
    var r = d.closest && d.closest('li.mm-row');
    if (!r) return;
    if (r.parentNode === mine) {
      var rs = mineRows(), i = rs.indexOf(r), last = rs.length - 1;
      all('button[data-mv]', d).forEach(function(b){
        var m = b.getAttribute('data-mv');
        b.disabled = ((m === 'up' || m === 'top') && i <= 0) || ((m === 'down' || m === 'bottom') && i >= last);
      });
    } else if (inRest(r)) {
      var sub = one('[data-act="sub"]', d);
      if (sub) subWhy(sub, groups.length < 2);
      // ↑·↓ 는 묶음을 넘으니 「도구 모두」 처음·끝에서만, 맨 위로·맨 아래로는 제 묶음 처음·끝에서 막힌다
      var own = rowsIn(r.parentNode), o = own.indexOf(r), g = groups.indexOf(r.parentNode);
      all('button[data-mv]', d).forEach(function(b){
        var m = b.getAttribute('data-mv');
        b.disabled = (m === 'up' && o <= 0 && g <= 0) || (m === 'down' && o >= own.length - 1 && g >= groups.length - 1)
          || (m === 'top' && o <= 0) || (m === 'bottom' && o >= own.length - 1);
      });
    }
  }
  if (!window._reorder) window._reorder = { sync: sync };
  function move(r, how){
    var rs = mineRows(), i = rs.indexOf(r), others = rs.filter(function(x){ return x !== r; });
    var j = how === 'up' ? i - 1 : how === 'down' ? i + 1 : how === 'top' ? 0 : others.length;
    if (j < 0 || j > others.length) return;          // 끝 칸 — sync() 가 단추를 꺼 두지만 키보드 연타도 막는다
    mine.insertBefore(r, others[j] || null);
  }

  /* ── 꺼진 「넣기」의 까닭 줄(판단 65) — 누르면 그 행 바로 뒤에 서고 다시 누르면 접힌다. 초안은 바뀌지 않고 초점은 그대로다 ── */
  function closeWhy(li){
    var r = li._row, wb = r && r.querySelector('[data-act="why"]');
    if (wb) wb.setAttribute('aria-expanded', 'false');
    if (li.parentNode) li.parentNode.removeChild(li);
  }
  function toggleWhy(r, b){
    var had = all('li.mm-whyli').some(function(x){ return x._row === r; });     // 그 행의 까닭 줄(사이에 다른 아래 줄이 있어도)
    all('li.mm-whyli').forEach(closeWhy);
    if (had) return;
    var li = mk('li', 'mm-hintli mm-whyli'), h = mk('div', 'mm-hint why');
    li._row = r;
    h.setAttribute('role', 'note');
    h.appendChild(ic('info'));
    h.appendChild(mk('span', '', whyText(r.getAttribute('data-label'))));
    li.appendChild(h);
    r.parentNode.insertBefore(li, r.nextSibling);
    b.setAttribute('aria-expanded', 'true');
  }
  function menuOf(r){ return r && r.querySelector('details.rowmenu > summary'); }

  /* ── 행 메뉴 둘째 층 「다른 묶음으로」(이슈 #20514 판단 44) — 같은 메뉴 상자 안에 묶음 목록 칸(`.mm-l2`)을 세우고 첫 층 칸은 CSS 가 감춘다
     (`.mm-l2on`). 첫 층 칸을 떼지 않는다 — 누른 칸이 문서에서 빠지면 `rowmenu.js` 가 바깥 누름으로 보고 메뉴를 닫는다 ── */
  function placeMenu(d){
    if (window._rowmenu && window._rowmenu.place) { one('.rmenu', d).scrollTop = 0; window._rowmenu.place(d); }
  }
  function openSub(r){
    var d = one('details.rowmenu', r), m = one('.rmenu', d), old = one('.mm-l2', m), l2 = mk('div', 'mm-l2'), label = r.getAttribute('data-label');
    if (old) m.removeChild(old);
    l2.setAttribute('role', 'group');
    l2.setAttribute('aria-label', label + ' 옮길 묶음');
    var item = function(act, icon, text){
      var b = mk('button', 'mi'), ck = mk('span', 'mi-ck');
      b.type = 'button';
      b.setAttribute('data-act', act);
      if (icon) ck.appendChild(ic(icon));
      b.appendChild(ck);
      b.appendChild(document.createTextNode(text));
      l2.appendChild(b);
      return b;
    };
    item('subback', 'arrow_back', '뒤로');
    l2.appendChild(mk('span', 'mi-head', '「' + label + '」' + jo(label) + ' 옮길 묶음'));
    groups.forEach(function(ul){
      var now = ul === r.parentNode, b = item('moveto', now ? 'check' : '', gName(ul) ? gName(ul) + ' 묶음' : '새 묶음');
      b.setAttribute('data-to', gKey(ul));
      if (now) { b.setAttribute('aria-current', 'true'); b.setAttribute('aria-disabled', 'true'); }
    });
    m.appendChild(l2);
    m.classList.add('mm-l2on');
    placeMenu(d);
    one('button', l2).focus({ preventScroll: true });
  }
  function closeSub(d, refocus){
    one('.rmenu', d).classList.remove('mm-l2on');
    if (!refocus) return;
    placeMenu(d);
    one('[data-act="sub"]', d).focus({ preventScroll: true });
  }
  root.addEventListener('toggle', function(e){            // 어떻게 닫혔든 다음에는 첫 층부터 연다
    var d = e.target;
    if (d.matches && d.matches('details.rowmenu') && !d.open && one('.mm-l2on', d)) closeSub(d, false);
  }, true);
  // Esc 는 둘째 층에서 첫 층으로 — 한 층만 닫는다(첫 층을 닫는 것은 `rowmenu.js` 몫, `defaultPrevented` 를 보고 비켜 간다)
  window.addEventListener('keydown', function(e){
    if (e.key !== 'Escape') return;
    var d = one('details.rowmenu[open]');
    if (d && one('.mm-l2on', d) && window._kb0 && window._kb0.takeEsc(e)) closeSub(d, true);
  }, true);

  /* ── 누르기 ── */
  function restIns(){ return all('ul.mm-list[data-group] [data-act="in"]'); }
  function mineOuts(){ return all('[data-act="out"]', mine).filter(function(b){ return !b.closest('.mm-auto'); }); }
  function emptyBtn(){ return one('button', empty); }
  root.addEventListener('click', function(e){
    var b = e.target.closest && e.target.closest('button');
    if (!b || !root.contains(b)) return;
    var r = b.closest('li.mm-row'), a = b.getAttribute('data-act'), idx, gh = b.closest('.mm-ghead'), gul = gh && one('ul[data-group]', gh.parentNode);
    if (b.getAttribute('aria-disabled') === 'true' && a !== 'why') {
      e.preventDefault();
      if (a === 'gadd' && say) say.textContent = one('.mm-gwhy', gfoot).textContent;      // 꺼진 「묶음 더하기」는 누르면 까닭을 읽어 준다
      return;
    }
    if (b.hasAttribute('data-mv') && r && inRest(r)) {
      if (b.disabled) return;
      e.preventDefault();
      var rd = b.closest('details.rowmenu');
      if (!act(function(){
        moveRest(r, b.getAttribute('data-mv'));
        if (slot(r)) msg = msgGroup(r.getAttribute('data-label'), r.getAttribute('data-gl') || '');
      })) return;
      if (rd) rd.removeAttribute('open');
      var rsum = r.querySelector('details.rowmenu > summary');
      if (rsum) rsum.focus({ preventScroll: true });
    } else if (b.hasAttribute('data-mv')) {
      if (b.disabled || !r || r.parentNode !== mine) return;
      e.preventDefault();
      var d = b.closest('details.rowmenu');
      if (!act(function(){ move(r, b.getAttribute('data-mv')); })) return;
      if (d) d.removeAttribute('open');
      var s = r.querySelector('details.rowmenu > summary');
      if (s) s.focus({ preventScroll: true });
    } else if (a === 'home' && r && r.parentNode === mine) {
      e.preventDefault();
      var hd = b.closest('details.rowmenu'), hp = r.getAttribute('data-p'), turnOn = homeP !== hp;
      if (!act(function(){ homeP = turnOn ? hp : ''; msg = msgHome(r.getAttribute('data-label'), turnOn); })) return;
      if (hd) hd.removeAttribute('open');
      var hs = r.querySelector('details.rowmenu > summary');
      if (hs) hs.focus({ preventScroll: true });
    } else if (a === 'in' && r && r.parentNode !== mine) {
      idx = restIns().indexOf(b);
      if (!act(function(){
        mine.appendChild(r);
        r.classList.add('mm-just');
        msg = msgIn(r.getAttribute('data-label'), standing().indexOf(r) + 1);
      })) return;
      var ins = restIns();
      focusFirst([ins[Math.min(idx, ins.length - 1)], emptyBtn(), saveB]);
    } else if (a === 'out' && r && r.parentNode === mine) {
      idx = mineOuts().indexOf(b);
      if (!act(function(){
        putBack(r);
        msg = msgOut(r.getAttribute('data-label'), r.getAttribute('data-hid') === '1' ? '' : r.getAttribute('data-gl') || '');
      })) return;
      var outs = mineOuts();
      focusFirst([outs[Math.min(idx, outs.length - 1)], emptyBtn(), saveB]);
    } else if (a === 'hide' && r && inRest(r) && hidList) {
      e.preventDefault();
      idx = restRows().indexOf(r);
      var hdd = b.closest('details.rowmenu');
      if (hdd) hdd.removeAttribute('open');
      if (!act(function(){ r.setAttribute('data-hid', '1'); hidList.appendChild(r); msg = msgHide(r.getAttribute('data-label')); })) return;
      var left = restRows(), nx = left[Math.min(idx, left.length - 1)];
      focusFirst([nx && nx.querySelector('details.rowmenu > summary'), one('[data-act="show"]', r)]);
    } else if (a === 'show' && r && r.parentNode === hidList) {
      idx = all('[data-act="show"]', hidList).indexOf(b);
      if (!act(function(){ r.removeAttribute('data-hid'); putBack(r); r.classList.add('mm-just'); msg = msgShow(r.getAttribute('data-label'), r.getAttribute('data-gl') || ''); })) return;
      var shows = all('[data-act="show"]', hidList);
      focusFirst([shows[Math.min(idx, shows.length - 1)], r.querySelector('details.rowmenu > summary')]);
    } else if (a === 'grename' && gul) {
      e.preventDefault();
      startGroupEdit(gul);
    } else if (a === 'gunname' && gul) {
      e.preventDefault();
      closeMenus();
      putGroup(gul, facOwn(gh));
    } else if (a === 'gtname' && gul) {
      e.preventDefault();
      closeMenus();
      putGroup(gul, '');
    } else if ((a === 'gup' || a === 'gdown') && gul) {
      e.preventDefault();
      if (!act(function(){
        var bx = gul.parentNode, at = groups.indexOf(gul) + (a === 'gup' ? -1 : 1), to = groups[at].parentNode;
        restCard.insertBefore(bx, a === 'gup' ? to : to.nextSibling);
        regroup();
        gh.classList.add('mm-just');
        msg = msgGMove(gName(gul), at + 1);
      })) return;
      closeMenus();
      focusFirst([menuOf(gh)]);
      reveal(gh);
    } else if (a === 'gdel' && gul) {
      e.preventDefault();
      if (edit && edit.g === gul) {                    // 고치던 묶음을 지우면 적던 이름은 버린다. 이름 없는 새 묶음은 걷기와 같다
        if (newBlank()) { closeMenus(); cancelEdit(); return; }
        close();
      }
      var dest = destOf(gul);
      if (!act(function(){
        var name = gName(gul), moved = delGroup(gul);
        gHead(dest).classList.add('mm-just');
        msg = msgGDel(name, labels(moved), gName(dest));
      })) return;
      focusFirst([nameBtn(gHead(dest))]);
      reveal(gHead(dest));
    } else if (a === 'gadd') {
      e.preventDefault();
      var nb = null;
      if (!act(function(){
        var k = nextKey(gUsed);
        gUsed.push(k);
        nb = makeBox(k, '');
        restCard.insertBefore(nb, gfoot);
        regroup();
      })) return;
      startGroupEdit(one('ul[data-group]', nb));
    } else if (a === 'sub' && r && inRest(r)) {
      e.preventDefault();
      openSub(r);
    } else if (a === 'subback') {
      e.preventDefault();
      closeSub(b.closest('details.rowmenu'), true);
    } else if (a === 'moveto' && r && inRest(r)) {
      e.preventDefault();
      var toUl = groups.filter(function(x){ return gKey(x) === b.getAttribute('data-to'); })[0];
      if (!toUl) { closeMenus(); return; }
      if (!act(function(){                               // 거절(잘못된 이름을 고치는 중)이면 메뉴를 닫지 않는다 — 초점이 몸으로 떨어진다
        toEnd(r, toUl);
        r.classList.add('mm-just');
        msg = msgGroup(r.getAttribute('data-label'), gName(toUl));
      })) return;
      closeMenus();
      focusFirst([menuOf(r)]);
      reveal(r);
    } else if (a === 'tools-reset') {
      if (act(function(){ resetTools(); msg = msgReset(); })) focusFirst([one('[data-act="gadd"]', gfoot)]);      // 숨는 단추 옆 — 화면이 안 움직인다
    } else if (a === 'clear') {
      if (act(function(){ rowsIn(mine).forEach(putBack); })) focusFirst([emptyBtn(), saveB]);
    } else if (a === 'suggest') {
      var by = {};
      pool().forEach(function(x){ by[x.p] = x.r; });
      if (act(function(){ suggest(pool(), min).forEach(function(p){ if (by[p]) mine.appendChild(by[p]); }); })) focusFirst([]);
    } else if (a === 'fhide' && r && isAuto(r) && hidList) {
      // 저절로 행 「숨기기」 — 「도구 모두」 숨기기와 같은 초안 바꿈(숨긴 화면 카드로). 초점은 아래 행의 ⋯(없으면 위 행)
      e.preventDefault();
      var fd = b.closest('details.rowmenu'), up = r.previousElementSibling, down = r.nextElementSibling;
      while (up && !up.classList.contains('mm-row')) up = up.previousElementSibling;
      while (down && !down.classList.contains('mm-row')) down = down.nextElementSibling;
      if (fd) fd.removeAttribute('open');
      if (!act(function(){ unauto(r); r.setAttribute('data-hid', '1'); hidList.appendChild(r); msg = msgHide(r.getAttribute('data-label')); })) return;
      focusFirst([down && down.parentNode === mine && menuOf(down), up && up.parentNode === mine && menuOf(up)]);
    } else if (a === 'fin' && r && isAuto(r)) {
      // 「내 메뉴 끝에 넣기」 — 넣기와 같다(내 메뉴 끝, `mm-just`, 「빼기」가 선다). 초점은 그 행의 ⋯
      e.preventDefault();
      var nd = b.closest('details.rowmenu');
      if (nd) nd.removeAttribute('open');
      if (!act(function(){
        unauto(r);
        mine.appendChild(r);
        r.classList.add('mm-just');
        msg = msgIn(r.getAttribute('data-label'), standing().indexOf(r) + 1);
      })) return;
      focusFirst([menuOf(r)]);
    } else if (a === 'why' && r) {
      e.preventDefault();
      toggleWhy(r, b);
    } else if (a === 'rename' && r) {
      e.preventDefault();
      startEdit(r);
    } else if ((a === 'unname' || a === 'tname') && r && named(r)) {
      e.preventDefault();
      var ud = b.closest('details.rowmenu');
      if (ud) ud.removeAttribute('open');
      putName(r, a === 'tname' ? '' : facOwn(r));
    } else if (a === 'revert') {
      if (edit) close();                               // 버리기는 고치던 칸도 버린다
      if (act(toSaved)) focusFirst([]);   // 「내 메뉴」 머리로
    }
  });

  /* ── 행·묶음 머리 길게 누르기(판단 24·51) — 폰 판정(`pointer:coarse`)에서만, 마우스 창에는 없다. 행과 묶음 머리 어디서나(이름 단추 위도) `esqFeel.K.hold`
     면 그 행 메뉴를 연다. 손잡이·다른 단추·입력 칸·행 메뉴에서는 시작하지 않고, `K.slop` 넘게 움직이거나 먼저 떼거나 굴리면 취소.
     누르는 동안 행에 공용 진행(`esqFeel.hold` — `.holding`·`--hold`). 연 뒤 떼는 손가락의 click 은 먹는다(시트와 같은 `K.eat`) —
     안 먹으면 이름 단추 위에서 뗀 손이 고치기를 연다 ── */
  var lp = null, eat = null;
  function lpCancel(){ if (lp) { clearTimeout(lp.t); lp.H.cancel(); lp = null; } }
  root.addEventListener('pointerdown', function(e){
    var F = window.esqFeel, t = e.target;
    if (!F || !coarse || !coarse.matches || e.pointerType === 'mouse' || e.button || e.isPrimary === false || busy || drag) return;
    var r = t.closest && t.closest('li.mm-row, .mm-ghead'), d = r && r.querySelector('details.rowmenu');
    if (!r || !root.contains(r) || !d || !d.getClientRects().length) return;           // 행 메뉴가 없는 자리(숨긴 화면 카드)
    if (t.closest('.mm-hdl, input, textarea, select, summary, .rmenu, a') || (t.closest('button') && !t.closest('button.mm-lb'))) return;
    lpCancel();
    var me = lp = { x: e.clientX, y: e.clientY, pid: e.pointerId, H: F.hold(r), t: setTimeout(function(){
      if (lp !== me) return;
      lp = null;
      me.H.end();
      if (busy || drag || edit) return;
      eat = { pid: me.pid, until: 0 };                 // 손을 뗄 때까지 먹고, 뗀 뒤 `K.eat` 안에 오는 click 하나를 먹는다
      F.buzz();
      d.setAttribute('open', '');
    }, F.K.hold) };
  });
  window.addEventListener('pointermove', function(e){
    if (lp && e.pointerId === lp.pid && Math.hypot(e.clientX - lp.x, e.clientY - lp.y) > window.esqFeel.K.slop) lpCancel();
  });
  ['pointerup', 'pointercancel'].forEach(function(n){
    window.addEventListener(n, function(e){
      lpCancel();
      if (eat && !eat.until && e.pointerId === eat.pid) eat.until = Date.now() + window.esqFeel.K.eat;
    }, true);
  });
  window.addEventListener('scroll', function(){ lpCancel(); }, true);
  window.addEventListener('click', function(e){
    if (!eat) return;
    var late = eat.until && Date.now() > eat.until;
    eat = null;
    if (late) return;
    e.preventDefault();
    e.stopPropagation();
  }, true);
  // 길게 누름이 글 고르기·바로 가기 메뉴를 열지 않게(입력 칸은 그대로)
  root.addEventListener('contextmenu', function(e){
    var t = e.target;
    if (coarse && coarse.matches && t.closest && t.closest('li.mm-row, .mm-ghead') && !t.closest('input')) e.preventDefault();
  });

  /* ── 끌기(판단 46) ── */
  var drag = null, pid = null, lastY = 0, sc = null, fromNext = null, fromList = null, area = null, order0 = '';
  function stopScroll(){ if (sc) { clearInterval(sc.t); sc = null; } }
  function edge(y){
    var h = window.innerHeight, d = 0;
    if (y < EDGE) d = -Math.min(EDGE_MAX, (EDGE - y) / 2.5);
    else if (y > h - EDGE) d = Math.min(EDGE_MAX, (y - (h - EDGE)) / 2.5);
    if (!d) { stopScroll(); return; }
    if (sc) { sc.d = d; return; }
    sc = { d: d };
    sc.t = setInterval(function(){
      if (!drag) { stopScroll(); return; }          // 끝났는데 틱만 남는 길을 틱 안에서도 닫는다
      window.scrollBy(0, sc.d);
      place(lastY);
    }, TICK);
  }
  // 놓일 자리 — 점선을 건너뛴 행의 중점으로 가른다. 점선은 놓은 뒤 draw() 가 다시 세운다. 「도구 모두 안」은 보이는 묶음 목록의
  // 행 전부가 후보라 묶음 머리를 넘어 옆 묶음에 놓인다(이슈 #20252)
  function place(y){
    if (!drag) return;
    var kids = area === mine ? mineRows().filter(function(x){ return x !== drag; }) : dropSlots();
    for (var k = 0; k < kids.length; k++) {
      var n = kids[k], b = n.getBoundingClientRect(), l = n.parentNode;
      if (y > b.bottom) continue;
      if (isBox(n)) { intoBox(n); return; }           // 빈 묶음 — 그 머리와 자리 어디든
      if (y < b.top + b.height / 2) { if (n.previousElementSibling !== drag) l.insertBefore(drag, n); }
      else if (n.nextElementSibling !== drag) l.insertBefore(drag, n.nextSibling);
      if (area !== mine) groups.forEach(drawEmpty);
      return;
    }
    var end = kids[kids.length - 1];
    if (area === mine) { if (mine.lastElementChild !== drag) mine.appendChild(drag); }
    else if (end && isBox(end)) intoBox(end);
    else if (end && end.nextElementSibling !== drag) { end.parentNode.insertBefore(drag, end.nextSibling); groups.forEach(drawEmpty); }
  }
  function isBox(n){ return n.classList.contains('mm-grp'); }
  function intoBox(b){
    var ul = one('ul[data-group]', b);
    if (drag.parentNode === ul) return;
    ul.appendChild(drag);
    groups.forEach(drawEmpty);
  }
  // 포인터 capture 는 행이 오가는 동안 그대로 있는 노드에 건다 — 내 메뉴는 그 목록, 「도구 모두 안」은 그 카드(묶음 목록을 건너간다)
  function grab(box){
    return function(e){
      if (drag || busy || e.button || e.isPrimary === false) return;   // 우클릭·보조 포인터로는 안 잡는다
      var h = e.target.closest && e.target.closest('.mm-hdl');
      var r = h && h.closest('li.mm-row');
      if (!r || isAuto(r) || (box === mine ? r.parentNode !== mine : !inRest(r))) return;
      if (edit && !apply(true)) return;              // 고치던 이름을 먼저 적용 — 아래 줄이 행에서 떨어져 남지 않게
      all('li.mm-whyli').forEach(closeWhy);          // 까닭 줄이 행에서 떨어져 남지 않게
      drag = r; area = box; pid = e.pointerId; lastY = e.clientY; fromList = r.parentNode; fromNext = r.nextSibling;
      if (box !== mine) restCard.classList.add('mm-dropping');       // 빈 묶음 줄이 놓을 자리 꼴로 선다(높이는 그대로)
      order0 = draft().join('\n');
      r.classList.add('mm-drag');
      hold();
      try { box.setPointerCapture(pid); } catch (_) {}
      hap();
      e.preventDefault();
    };
  }
  mine.addEventListener('pointerdown', grab(mine));
  restCard.addEventListener('pointerdown', grab(restCard));
  window.addEventListener('pointermove', function(e){
    if (!drag || e.pointerId !== pid) return;
    lastY = e.clientY;
    edge(lastY);
    place(lastY);
  });
  function finish(){
    var r = drag;
    drag = null; pid = null;
    restCard.classList.remove('mm-dropping');
    stopScroll();
    r.classList.remove('mm-drag');
    hold();
    return r;
  }
  window.addEventListener('pointerup', function(e){
    if (!drag || e.pointerId !== pid) return;
    var inMine = area === mine, r = finish();
    if (inMine) { if (draft().join('\n') !== order0) { quiet(); hap(); } }
    else if (r.parentNode !== fromList || r.nextSibling !== fromNext) {
      quiet(); hap();
      if (slot(r)) msg = msgGroup(r.getAttribute('data-label'), r.getAttribute('data-gl') || '');
    }
    draw();
    bar();
  });
  // 취소는 저장이 아니다 — 시작 자리로 되돌린다(점선은 끄는 동안 움직이지 않아 `fromNext` 가 그대로 유효하다)
  function cancel(e){
    if (!drag || e.pointerId !== pid) return;
    var r = finish();
    if (r.parentNode !== fromList || r.nextSibling !== fromNext) fromList.insertBefore(r, fromNext);
    draw();
    bar();
  }
  window.addEventListener('pointercancel', cancel);
  mine.addEventListener('lostpointercapture', function(e){ if (drag && e.target === mine) cancel(e); });
  restCard.addEventListener('lostpointercapture', function(e){ if (drag && e.target === restCard) cancel(e); });

  /* ── 팀 이름이 바뀌었다(이슈 #20622) ── */
  // 행이나 묶음 머리 — 묶음은 처음 연 상자에서 찾는다(초안에서 지운 묶음도 「바꾼 것 버리기」로 돌아온다)
  function seat(kind, key){
    var l = kind === 'group' ? snap0.boxes.map(function(x){ return one('.mm-ghead', x[0]); }) : nameRows();
    return l.filter(function(s){ return s.getAttribute(kind === 'group' ? 'data-g' : 'data-p') === key; })[0] || null;
  }
  function savedOwn(kind, key){ return kind === 'group' ? savedGroup(key) : savedNames.name[key] || ''; }
  function savedHits(){
    var rows = nameRows().map(function(r){ return nameRow(r, savedNames.name[pOf(r)] || '', savedNames.tab[pOf(r)] || ''); }), by = {};
    nameRows().forEach(function(r){ by[pOf(r)] = r; });
    return { rows: rows, slots: saved.filter(function(p){ return by[p] && !by[p].hasAttribute('data-nofirst'); }).slice(0, TAB),
      groups: snap0.boxes.map(function(x){ return groupRow(one('.mm-ghead', x[0]), x[1]); }) };
  }
  // 견줄 바탕을 지금 팀 값으로 다시 잰다 — 저장된 상태에 이미 있는 겹침(서버 `_check_names`·`_refuse_group_clash` 의 `had`)과 묶음의 서던 이름
  function rebase(){
    var b = savedHits();
    nHad = {}; gHad = {};
    clashList(b.rows, b.slots).forEach(function(c){ nHad[clashId(c)] = 1; });
    toolsClashes(b.groups, b.rows).forEach(function(c){ gHad[clashId(c)] = 1; });
    base0.groups = groupShape(snap0.boxes);
    return b;
  }
  // 서버가 그린 띠는 처음 연 때의 것이라, 방금 건 이름이 저장된 내 이름과 겹치면 여기서 세운다(서버 `teamnames_view.bands` 와 같은 꼴)
  function addTeamBands(b){
    var have = {};
    tbands.forEach(function(x){ if (mineBand(x)) have[JSON.stringify(bandOf(x))] = 1; });
    teamHits(b.rows, b.slots, b.groups).forEach(function(h){
      if (have[hitId(h)]) return;
      have[hitId(h)] = 1;
      var t = seat(h[1], h[2]), m = seat(h[3], h[4]), p = mk('p', 'mm-warn'), a = mk('a', 'mm-fix', '내 이름 바꾸기');
      if (!t || !m) return;
      p.setAttribute('role', 'status');
      p.setAttribute('data-tclash', hitId(h));
      a.href = h[3] === 'name' ? location.pathname + '?rename=' + encodeURIComponent(h[4]) : '#mm-tools';
      a.setAttribute('data-act', 'tfix');
      p.appendChild(ic('warning'));
      p.appendChild(mk('span', 'txt', teamBand(h[0], [h[1], facOf(t)], [h[3], facOf(m)])));
      p.appendChild(a);
      mineCard.parentNode.insertBefore(p, mineCard);
      tbands.push(p);
    });
  }
  // 서버 답의 `seat` 를 그 자리에 옮긴다 — 다른 행의 초안과 차례는 그대로다. 저장된 내 이름이 없고 저장 전 이름이 건 값과 같으면 걷어 따르게 두고(남기고 저장하면
  // 관리자만 옛 이름에 묶인다), 잠그면 초안을 저장된 내 이름으로 돌린다(시안 7절 판단 11)
  function setTeam(kind, key, v){
    var s = seat(kind, key);
    if (!s) return;
    if (edit && edit.r === s && !apply(true)) close();
    [['data-tn', 'value'], ['data-tmode', 'mode'], ['data-tby', 'by']].forEach(function(x){ flag(s, x[0], !!v, v && v[x[1]]); });
    var was = savedOwn(kind, key), own = ownOf(s);
    if (v && v.mode === 'lock') {
      own = was;
      if (named(s)) s.setAttribute('data-tab', savedNames.tab[key] || '');
    } else if (!was && own === (v ? v.value : facOf(s))) own = '';
    setOwn(s, own);
    closeLocks();
    addTeamBands(rebase());
    draw();
    bar();
  }
  // 하단 탭 칸에서 몇 줄로 서나 — 내 메뉴가 0칸이면 미리보기가 접혀 못 재니 숨은 재기 칸을 따로 둔다. 같은 여섯 칸이라 폭이 같다
  function fitTab(text){
    var m = meas.tab;
    if (!m) {
      var box = mk('div', 'mm-tabpv'), ol = mk('ol');
      for (var i = 0; i < 6; i++) { ol.appendChild(mk('li')); }
      m = meas.tab = mk('span', 'ntl');
      ol.firstChild.appendChild(m);
      box.appendChild(ol);
      one('.mm-meas').appendChild(box);
    }
    return Math.min(3, measureText('tab', text));
  }
  // 그 자리를 가운데로 굴리고 이름 단추에 초점을
  function landOn(s){
    if (!s) return;
    s.scrollIntoView({ block: 'center' });
    focusFirst([nameBtn(s)]);
  }
  // 띠의 「내 이름 바꾸기」 — 내 쪽 칸을 연다. 저장 줄의 「그 행 보기」 — 빠진 이름의 행으로
  root.addEventListener('click', function(e){
    var a = e.target.closest && e.target.closest('a[data-act]'), act = a && a.getAttribute('data-act'), b, s;
    if (!a || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    if (act === 'golost') { e.preventDefault(); landOn(a._seat); return; }
    if (act !== 'tfix') return;
    b = bandOf(a.closest('[data-tclash]'));
    s = seat(b[3], b[4]);
    if (!s || !nameBtn(s)) return;
    e.preventDefault();
    s.scrollIntoView({ block: 'center' });
    if (b[3] === 'group') startGroupEdit(ulOf(s)); else startEdit(s);
  });
  // 다시 연 화면 — 저장하는 사이 팀이 잠가 빠진 이름을 그 행 밑과 저장 줄에 말한다(시안 6절). 나머지는 저장됐으니 붉은 띠가 아니다
  function tellSkipped(){
    var got = null, names = [], first = null, emptied = true;
    try { got = JSON.parse(sessionStorage.getItem(SKIP_KEY)); sessionStorage.removeItem(SKIP_KEY); } catch (_) {}
    (got && got.skipped || []).forEach(function(x){
      var s = seat(x[0], x[1]);
      if (!s) return;
      var name = x[2] || ownOf(s) || baseName(s), n = lockNote(lostText([name], !x[2])), t = one('.txt', n);
      t.appendChild(document.createTextNode(' — ' + LOCKED + (s.getAttribute('data-tby') ? ' · ' : '')));
      byParts(s, t);
      setLine(s, n);
      names.push(name);
      emptied = emptied && !x[2];
      first = first || s;
    });
    if (!first || !barEl) return;
    var a = mk('a', '', '그 행 보기');
    a.href = '#';
    a.setAttribute('data-act', 'golost');
    a._seat = first;
    lostBar = mk('div', 'mm-err lk');
    lostBar.setAttribute('role', 'alert');
    lostBar.appendChild(ic('lock'));
    lostBar.appendChild(mk('span', '', lostText(names, emptied) + ' — ' + LOCKED));
    lostBar.appendChild(a);
    lostDone = got.n === null ? '' : doneText(got.n);
    barEl.insertBefore(lostBar, barEl.firstChild);
    draw();
    bar();
    a.focus({ preventScroll: true });
  }

  /* ── 저장(판단 33·49·63·64) ── */
  // `{why, skipped}` — `why` 는 성공이면 null, 거절이면 이유 한 줄. `skipped` 는 팀이 잠가 안 쓴 이름이다(이슈 #20622). 콘솔에 닿지 못하면 거부된 약속
  function post(paths, home, tools, names){
    var tok = form.querySelector('input[name="token"]');
    return fetch(form.action, { method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: body(tok ? tok.value : '', paths, home, tools, names) })
      .then(function(r){
        return r.text().then(function(t){
          var sk = skippedOf(r.status, t);
          return { why: sk ? null : reason(r.status, r.headers.get('Content-Type'), t), skipped: sk || [] };
        });
      });
  }
  // 같은 주소를 한 번 쓰는 쿼리로 다시 연다 — 0칸에서 처음 고르면 `<html>` 표식과 팀 자산이 새로 붙어야 한다(설계 6.6)
  // 데스크톱 셸의 레일은 위층 문서 것이라 이 칸만 다시 열어서는 안 바뀐다 — 채널로 알리면 셸마다(다른 창도) 새 메뉴를 받는다(web/desk.js `remenu`)
  function tellShells(){
    try { var c = new BroadcastChannel('wd-desk'); c.postMessage({ type: 'menu', base: window.WD_BASE || '' }); c.close(); } catch (_) {}
  }
  // `skipped` 가 있으면 저장한 건수 `n`(모르면 null)과 함께 두었다가 다시 연 화면이 말한다. 저장한 것이 하나도 없으면 「저장했다」 토스트가 안 서게 연다
  function reopen(q, skipped, n){
    leaving = true;
    try { if (skipped.length) sessionStorage.setItem(SKIP_KEY, JSON.stringify({ skipped: skipped, n: n })); } catch (_) {}
    if (skipped.length && n === 0) q = '0';
    tellShells();
    try { sessionStorage.setItem(Y_KEY, String(window.scrollY || window.pageYOffset || 0)); } catch (_) {}
    location.replace(location.pathname + '?saved=' + q);
  }
  function fail(text, refocus){
    busy = false; failed = true;
    errt.textContent = text;
    err.hidden = false;
    bar();
    if (refocus || document.activeElement === document.body) saveB.focus({ preventScroll: true });
  }
  // window capture 에서 막는다 — 셸의 스크롤·초점 보존(document capture)과 연타 가드가 `defaultPrevented` 를 보고 비켜 간다
  window.addEventListener('submit', function(e){
    if (e.target !== form) return;
    e.preventDefault();
    if (busy || drag) return;
    var refocus = document.activeElement === saveB;
    if (edit && !apply(true)) return;                  // 고치는 중이면 적용하고 저장한다 — 잘못이면 칸이 남고 저장은 쉰다
    if (blockers().length || newHits().length) { bar(); return; }
    keep();
    if (behind && kept) {                              // 메뉴는 통째로 저장된다 — 옛 저장값 위에서 보내면 다른 창의 저장이 되돌아간다
      if (window.wdFresh.note) window.wdFresh.note('다른 창이 바꾼 메뉴를 먼저 받았다 — 다시 저장해라');
      renew(true);
      return;
    }
    var now = shape();
    busy = true;
    bar();
    post(draft(), homeP, toolsSend(), namesSend()).then(function(a){
      if (a.why === null) { if (K) K.del(KEEP); reopen('1', a.skipped, savedCount(base0, now, a.skipped)); } else fail(failReject(a.why), refocus);
    }, function(){ fail(failConn(), refocus); });
  }, true);
  window.addEventListener('beforeunload', function(e){
    if (leaving || kept || !(changed() || editDirty())) return;       // 이 기기에 남긴 초안은 돌아오면 다시 선다
    e.preventDefault();
    e.returnValue = '';
  });
  window.addEventListener('resize', function(){ bar(); drawPv(); if (edit) paint(check()); markTwo(); });

  /* ── 다시 연 화면 — 한 번 쓰는 쿼리를 지우고 적어 둔 스크롤로 ── */
  // `?rename=<경로>`(판단 52) — 레일 지금 줄·메뉴 시트 「이름 바꾸기」가 연다. 행이 없으면 열지 않고, 둘 다 인자를 지운다
  // `?at=<서버 키>`(이슈 #20622) — 팀 포털의 걸린 칸 목록과 띠의 「팀 값 바꾸기」가 연다. 그 행을 가운데로 굴리고 이름 단추에 초점을 준다
  var renameP = null, atK = null;
  try {
    var u = new URL(location.href);
    renameP = u.searchParams.get('rename');
    atK = u.searchParams.get('at');
    if (['saved', 'rename', 'at'].some(function(k){ return u.searchParams.has(k); }) && history.replaceState) {
      ['saved', 'rename', 'at'].forEach(function(k){ u.searchParams.delete(k); });
      history.replaceState(history.state, '', u.pathname + u.search + u.hash);
    }
  } catch (_) {}
  var y0 = null;
  try { y0 = sessionStorage.getItem(Y_KEY); sessionStorage.removeItem(Y_KEY); } catch (_) {}
  if (y0 !== null && +y0 > 0) {
    var y = +y0;
    window.scrollTo(0, y);
    window.addEventListener('load', function(){ window.scrollTo(0, y); });
  }

  /* ── 토스트(판단 33·65·74) ── */
  var toast = document.querySelector('.toast.mm-toast');
  if (toast) {
    var undo = toast.querySelector('[data-act="undo"]'), tt = null;
    var drop = function(){
      if (!toast.parentNode) return;
      var had = toast.contains(document.activeElement);
      toast.parentNode.removeChild(toast);
      if (had) focusFirst([]);
    };
    var ms = parseInt(toast.getAttribute('data-ms'), 10);
    tt = setTimeout(drop, undo || !(ms > 0) ? GRACE : ms);
    if (undo) {
      // 키보드로 저장한 사람이 바로 되돌리기에 닿는다(계획의 판단)
      undo.focus({ preventScroll: true });
      var undoFail = function(why){
        busy = false;
        bar();
        var had = toast.contains(document.activeElement);
        toast.querySelector('span').textContent = '되돌리지 못했다 — ' + why;
        if (undo.parentNode) undo.parentNode.removeChild(undo);
        if (had) focusFirst([]);
        clearTimeout(tt);
        tt = setTimeout(drop, GRACE);
      };
      undo.addEventListener('click', function(){
        if (busy || drag) return;
        var prev = null;
        try { prev = JSON.parse(toast.getAttribute('data-prev') || 'null'); } catch (_) { prev = null; }
        if (!Array.isArray(prev)) { undoFail('직전 값을 읽지 못했다'); return; }
        // 요청 중에 유예 타이머가 토스트를 걷으면 되돌리기 실패가 안 보인다 — 결과가 올 때까지 멈춘다
        clearTimeout(tt);
        busy = true;
        undo.disabled = true;
        bar();
        var prevHome = toast.getAttribute('data-prev-home') || '';
        var prevTools = toast.getAttribute('data-prev-tools');     // 직전 저장이 「도구 모두」를 바꿨을 때만 있다(빈 글은 행 없음)
        var prevNames = toast.getAttribute('data-prev-names');     // 직전 저장의 이름 행 글(빈 글은 행 없음, 이슈 #20485)
        post(prev, prev.indexOf(prevHome) >= 0 ? prevHome : '', prevTools === null ? undefined : prevTools,
          prevNames === null ? undefined : prevNames).then(function(a){
          if (a.why === null) reopen('undo', a.skipped, null); else undoFail(a.why);
        }, function(){ undoFail('콘솔에 닿지 않는다'); });
      });
    }
  }

  /* ── 세는 중(판단 50·60) — 숫자 칸만 제자리에 채운다 ── */
  function cells(fn){
    all('.mm-row').concat(Object.keys(gone).map(function(p){ return gone[p]; })).forEach(fn);
  }
  function daysOk(j){
    root.setAttribute('data-state', 'ok');
    cells(function(r){
      var n = +(j.days && j.days[r.getAttribute('data-p')]) || 0, c = r.querySelector('.mm-days');
      r.setAttribute('data-days', String(n));
      if (c) { c.className = 'mm-days' + (n ? '' : ' lo'); c.textContent = n + '일'; }
    });
    var at = one('.mm-at');
    if (at) at.textContent = j.at ? ' · ' + j.at + ' 셈' : '';
    var note = one('.mm-note', mineCard);
    if (note) note.parentNode.removeChild(note);
    if (!rowsIn(mine).length) drawSug();
  }
  function daysFailed(){
    root.setAttribute('data-state', 'failed');
    cells(function(r){
      var c = r.querySelector('.mm-days'), s = document.createElement('span');
      r.setAttribute('data-days', '');
      if (!c) return;
      c.className = 'mm-days lo';
      c.textContent = '—';
      s.className = 'srlive'; s.textContent = DAYS_SR_FAIL;
      c.appendChild(s);
    });
    var note = one('.mm-note', mineCard), ic = one('.msr', err);
    if (!note) { note = document.createElement('div'); mineCard.insertBefore(note, mineCard.firstChild); }
    note.className = 'mm-note mm-fail';
    note.textContent = '';
    if (ic) note.appendChild(ic.cloneNode(true));       // 저장 실패와 같은 아이콘(report_problem, 판단 60)
    note.appendChild(document.createTextNode(DAYS_FAIL));
    if (!rowsIn(mine).length) drawSug();
  }
  function poll(k){
    if (k >= POLL_N) { daysFailed(); return; }
    setTimeout(function(){
      fetch(daysUrl, { credentials: 'same-origin', cache: 'no-store' })
        .then(function(r){ if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
        .then(function(j){
          if (j && j.state === 'ok') daysOk(j);
          else if (j && j.state === 'failed') daysFailed();
          else poll(k + 1);
        }, function(){ poll(k + 1); });
    }, POLL_MS);
  }
  var daysUrl = root.getAttribute('data-days-url');

  if (root.getAttribute('data-state') === 'counting' && daysUrl && window.fetch) poll(0);

  // 이 초안에서 쓴 묶음 열쇠 모두(저장값·지운 것까지) — 새 열쇠가 겹치지 않게
  var gUsed = gKeys().concat(gkeep.order.map(function(e){ return e[0]; }), Object.keys(gkeep.names));
  var tools0 = toolsState();
  var fl0 = {};
  all('.mm-row').forEach(function(r){ fl0[pOf(r)] = r.getAttribute('data-fl') || r.getAttribute('data-label'); });
  var base0 = { mine: saved.slice(), home: savedHome, name: savedNames.name, tab: savedNames.tab, hide: hiddenPaths(),
    order: arrange('data-g', 'data-i'), groups: groupShape(boxes()), label: {}, fl: fl0, slots: [] };
  piece0 = pieces();
  piece0.mine = saved.slice();
  rebase();
  draw();
  bar();
  /* 공장값 스크립트(`web/factory.js`)가 쓰는 고리 — `seat(갈래, 열쇠)` 는 그 행이나 묶음 머리, `now` 는 그 이름, `redraw(말)` 은 이름 곁 글과 구획을
     다시 그리고 말을 읽어 준다. 초안(차례·이름·고치던 칸)은 행의 속성과 자리 그대로라 다시 그려도 남는다 */
  window.wdMyMenu = {
    seat: seat,
    now: nowName,
    redraw: function(text){
      drawNames();
      drawGroups();
      markTwo();
      msg = { short: text, long: text };
      bar();
    },
    /* 팀에 거는 스크립트(`web/teamnames.js`, 이슈 #20622)의 몫 — 자리는 갈래(`name`·`group`)와 열쇠(경로·묶음 열쇠)로 말한다. `team` 은 그 자리의 이름들,
       `setTeam` 은 걸거나 푼 뒤 서버 답의 `seat`(`{value, mode, by}` 나 null)를 그 자리에만 옮기기, `line` 은 그 밑 한 줄(`div.mm-hint.tmn`), `fit` 은 하단 탭 칸에서
       몇 줄로 서나(1·2·3). `at` 은 그 원소가 든 행·묶음 머리·그 밑 한 줄의 자리 `[갈래, 열쇠]` 나 null, `settle` 은 고치던 칸을 먼저 적용하기(못 하면 false),
       `focus` 는 이름 단추로 초점 보내기, `tell` 은 위층 껍데기에 메뉴가 바뀌었다고 알리기 */
    team: function(kind, key){
      var s = TEAM && seat(kind, key);
      return s ? { own: ownOf(s), label: stand(ownOf(s), tnOf(s), tmOf(s), facOf(s)), tn: tnOf(s), tmode: tmOf(s), by: s.getAttribute('data-tby') || '',
        fac: facOf(s), savedOwn: savedOwn(kind, key) } : null;
    },
    setTeam: setTeam,
    line: function(kind, key, node){ var s = seat(kind, key); if (s) setLine(s, node); },
    at: function(el){
      var x = lines.filter(function(l){ return l.el.contains(el); })[0], s = x ? x.s : el.closest('li.mm-row,.mm-ghead');
      return s ? named(s) ? ['name', pOf(s)] : ['group', s.getAttribute('data-g')] : null;
    },
    settle: function(){ return !edit || apply(true); },
    focus: function(kind, key){ var s = seat(kind, key); if (s) focusFirst([nameBtn(s)]); },
    tell: tellShells,
    fit: fitTab
  };
  // 되살리기가 먼저다 — 이름 칸 열기(`?rename=`)와 착지는 초안이 선 화면에서 한다
  function begin(){
    K = window.wdKeep || null;
    if (K) { kept = true; returnDraft(); K.on(KEEP, followDraft); }
    if (renameP) {
      var rr = nameRows().filter(function(r){ return pOf(r) === renameP && nameBtn(r); })[0];
      if (rr) {
        rr.scrollIntoView({ block: 'center' });
        startEdit(rr);
        if (isLocked(rr)) focusFirst([nameBtn(rr)]);
      }
    }
    if (atK) landOn(all('[data-tk]').filter(function(s){ return s.getAttribute('data-tk') === atK; })[0]);
    tellSkipped();
  }
  if (window.wdKeep || document.readyState !== 'loading') begin(); else document.addEventListener('DOMContentLoaded', begin);
})();
