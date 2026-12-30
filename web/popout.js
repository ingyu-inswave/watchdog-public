/* 따로 창(이슈 #20297, 설계 specs/2026-12-11-popout-20297-design.md) — 관제소 화면 하나를 셸 없이(`chrome=0`) 띄운 작은 창을 여는 공용 부품.
     window.wdPopout  {open(href, name, size), follow(a), dock(), typing(), features(size?), SIZES, pure}
       open  — `window.open('', 이름, 꼴)` 로 먼저 창을 잡고 {win, how} 를 돌려준다(막히면 null — 링크 기본 동작에 맡긴다). 빈 창
               (`about:blank`)이면 주소를 싣고(`opened`), 같은 화면을 든 창이면 다시 싣지 않고 앞으로만(`same`), 다른 화면을 든 창이면
               그 창에 쓰던 글이 없을 때만 옮기고(`moved`) 있으면 앞으로만 가져온다(`kept`).
       follow — 파일 링크·새 창 링크를 따로 창으로 연다(아래 두 단락). 열었으면 참.
       typing — 이 창에 쓰던 글이 있나. 같은 출처의 다른 창이 `open` 에서 읽는다.
       dock  — 다시 붙이기(설계 3.3). ① 이 창을 연 창이 셸이면(`opener.top.wdDesk.dock`) 거기 붙이고 ② 아니면 `wd-desk` 채널로 셸을 찾아
               (`dock-ask` → 250ms 안의 `dock-here` 가운데 `seen` 이 가장 늦은 셸에 `dock`) ③ 셸이 없으면 같은 주소를 크롬 있는 새 창으로 연다.
               그 뒤 이 창을 닫는다(③ 이 막히면 닫지 않는다). 쓰던 글이 있으면 먼저 `confirm` 으로 묻는다.
       features — `window.open` 셋째 인자. size 를 안 주면 이 문서가 든 「따로 창 크기」 설정을 읽는다(이슈 #20445 따로 창).
       SIZES — 창 크기 표. 서버 `ui.POPOUT_SIZES` 와 같은 값이다.
       pure  — DOM 없는 조각(tests/test_popout.py 가 node 로 잰다).
   파일 링크(이슈 #20581) — `<body data-codewin="<크기>">` 인 문서에서 저장소 파일(`/code/<저장소>/<판>/blob|preview/…`)로 가는 링크를 그냥
   누르면 그 파일만 든 따로 창으로 연다. 창은 파일마다 하나고 같은 파일의 다른 줄이면 그 창에서 줄만 옮긴다. 코드 화면 안과 폰은 링크 그대로다.
   새 창 링크(이슈 #20665) — `<body data-linkwin="<크기>">` 인 문서에서 새 창(`target=_blank`)으로 열리는 관제소 화면 링크를 그냥 누르면 셸 없이
   그 화면만 든 따로 창으로 연다. 받는 링크는 `linkWin` 이 정하고, 셸 문서의 메뉴 「바로가기」도 같다. 스크립트가 여는 새 탭(`window.open`)은 건드리지 않는다.
   「따로 창」은 `chrome=0` 이고 최상위 창(iframe 아님)이며 `secwin` 이 아닌 문서다 — 알림 판(`web/noteover.js`)·조수 창(`web/secwin.js`) iframe 도
   `chrome=0` 을 달지만 따로 창이 아니다. 다시 붙이기 단추(`[data-dock]`)는 서버가 `hidden` 으로 그리고 이 부품이 따로 창이며 폰 꼴이 아닐 때만
   보인다. 따로 창이 아닌 문서는 셸 채널(`wd-desk`)에 답하지 않는다.
   따로 창은 채널에 답한다 — `pop-ask` 에 `pop-here`, `close-all` 에 쓰던 글이 있으면 `pop-kept`(why `typing`, 남는다), 없으면 닫아 보고
   닫혔으면 `pop-closed`, 스크립트가 닫지 못했으면 `pop-kept`(why `blocked`). 모든 채널 글은 `base`(접두)를 싣고 같은 접두 글만 받는다. */
(function(){
  'use strict';
  var W = window, D = document;
  var SIZES = {narrow: [560, 860], mid: [960, 860], wide: [1280, 900]};
  var ABS = /^([a-z][a-z0-9+.\-]*:)?\/\//i;
  var TALK = /^\/(?:issues\/(\d+)\/talk|secretary\/(\d+))$/;      /* 대화 면(서버 `ui._TALK_PATH_RE`) — 앱 경로 전체 */
  var TALK_END = /\/(?:issues\/\d+\/talk|secretary\/\d+)$/;        /* 접두가 붙었을 수도 있는 경로의 끝 */
  var CHANNEL = 'wd-desk';
  var DOCK_WAIT = 250;                                              /* 다시 붙이기 2단계 — 셸 답을 기다리는 ms(코드 상수, 설계 4절) */
  var DOCK_ASK = '쓰던 글이 있다 — 붙이면 그 글은 본 창으로 옮겨지지 않는다';

  function own(o, k){ return Object.prototype.hasOwnProperty.call(o, k); }

  function feat(size){
    var s = own(SIZES, size) ? SIZES[size] : SIZES.mid;
    return 'popup,width=' + s[0] + ',height=' + s[1];
  }

  /* 이 문서가 든 「따로 창 크기」 설정(`desk.popout_size`)으로 창 꼴 — 따로 연 창을 여는 다른 부품(이슈 목록의 따로 창, web/issuewin.js)이
     읽는다. 크기는 서버가 그린 자리에서 — 뿌리 표지 `data-popout-size`(셸 몸·이슈 목록 뿌리), 없으면 머리 「따로 열기」 단추의 `data-size` */
  function features(size){
    if(!size){
      var el = D.querySelector('[data-popout-size]'), a = el ? null : D.querySelector('a[data-popout][data-size]');
      size = el ? el.getAttribute('data-popout-size') : a ? a.getAttribute('data-size') : '';
    }
    return feat(size);
  }

  /* 질의 고치기 — `drop` 이름을 떼고 `add`([이름, 값])가 있으면 그 값 하나만 남긴다(이미 있으면 그 자리 그대로, 없으면 끝에).
     입력이 절대 주소면 절대 주소, 경로면 `pathname+search+hash` 로 돌려준다. 나머지 질의 글자는 그대로 둔다 */
  function edit(href, drop, add){
    var x;
    try{ x = new URL(String(href), 'https://popout.invalid/'); }catch(e){ return href; }
    var parts = x.search.replace(/^\?/, '').split('&'), out = [], has = false;
    for(var i = 0; i < parts.length; i++){
      var p = parts[i];
      if(!p)continue;
      var k = p.split('=')[0];
      try{ k = decodeURIComponent(k.replace(/\+/g, ' ')); }catch(e){}
      if(drop.indexOf(k) >= 0)continue;
      if(add && k === add[0]){
        if(!has && p === add[0] + '=' + add[1]){ has = true; out.push(p); }
        continue;
      }
      out.push(p);
    }
    if(add && !has)out.push(add[0] + '=' + add[1]);
    var tail = x.pathname + (out.length ? '?' + out.join('&') : '') + x.hash;
    return ABS.test(String(href)) ? x.origin + tail : tail;
  }

  var POP_DROP = ['wdslot', 'wdstage', 'desk', 'stage', 'nx'];
  function popHref(href){ return edit(href, POP_DROP, ['chrome', '0']); }
  function dockHref(href){ return edit(href, ['chrome', 'secwin'], null); }

  function isPop(href, isTop){
    if(!isTop)return false;
    try{
      var q = new URL(String(href), 'https://popout.invalid/').searchParams;
      return q.get('chrome') === '0' && q.get('secwin') !== '1';
    }catch(e){ return false; }
  }

  /* 다시 붙이기 2단계 — 답한 셸 가운데 마지막으로 앞에 온(`seen` 이 가장 늦은) 셸 */
  function pickShell(replies){
    var best = null;
    for(var i = 0; i < (replies || []).length; i++){
      var r = replies[i];
      if(r && r.id != null && (best === null || (+r.seen || 0) > (+best.seen || 0)))best = r;
    }
    return best ? best.id : null;
  }

  function slug(s){ return String(s).replace(/[^A-Za-z0-9]+/g, '-').replace(/^-+|-+$/g, ''); }

  /* 창 이름 — 서버 `ui.popout_name` 과 같은 규칙. `path` 는 접두 뗀 앱 경로, `key` 는 화면 열쇠(`desk.screen_key`, 없으면 null) */
  function name(path, key){
    path = String(path || '').split(/[?#]/)[0];
    var m = TALK.exec(path);
    if(m)return 'wd-talk-' + (m[1] || m[2]);
    if(key === 'issue'){
      var i = /^\/issues\/(\d+)$/.exec(path);
      if(i)return 'wd-pop-i' + i[1];
      key = null;          /* 이슈 둘레(#20806) — 이슈의 창과 이름이 같으면 하나가 다른 하나를 바꿔 싣는다 */
    }
    return 'wd-pop-' + slug(key || path);
  }

  /* 대화 면은 늘 좁게(560×860) — 대화 면 꼴에 묶인 크기다 */
  function sizeFor(path, size){
    return TALK_END.test(String(path || '').split(/[?#]/)[0]) ? 'narrow' : size;
  }

  /* 같은 화면인가 — 두 주소의 경로+질의를 셸 표지(`wdslot`·`wdstage`·`desk`·`stage`)와 `chrome`·`secwin` 을 떼고 견준다(조각은 안 본다) */
  var SHOW_DROP = ['wdslot', 'wdstage', 'desk', 'stage', 'chrome', 'secwin'];
  function showKey(href, here){
    var x = new URL(String(href), here);
    return edit(x.pathname + x.search, SHOW_DROP, null);
  }
  function sameScreen(a, b, here){
    try{ return showKey(a, here) === showKey(b, here); }catch(e){ return false; }
  }

  /* 그 창에 쓰던 글이 있나 — 그 창의 `wdPopout.typing`. 읽을 수 없거나 부품이 없으면 있는 것으로 본다(옮기면 글이 사라진다) */
  function busy(w){
    try{ return !(w.wdPopout && typeof w.wdPopout.typing === 'function') || !!w.wdPopout.typing(); }catch(e){ return true; }
  }

  /* 연다 → {win, how} 또는 null(막힘). how — `opened` 빈 창에 실었다 · `same` 같은 화면을 든 창이라 앞으로만 · `moved` 다른 화면을 든 창에
     쓰던 글이 없어 새 주소로 옮겼다 · `kept` 다른 화면을 든 창에 쓰던 글이 있거나(읽을 수 없거나) 해서 앞으로만 가져오고 옮기지 않았다.
     창 이름은 화면 열쇠마다라(`/code/blob/a`·`/code/blob/b` 가 같은 이름) 같은 이름 창이 같은 화면이라고 볼 수 없다 */
  function open(href, nm, size, apart){
    var w = null;
    try{ w = W.open('', nm || '_blank', feat(size)); }catch(e){ w = null; }
    if(!w)return null;
    var cur = null, how = 'kept';
    try{ cur = String(w.location.href); }catch(e){ cur = null; }          /* 읽기가 막히면(다른 출처로 옮겨 간 창) 싣지 않는다 */
    var to = null;
    try{ to = new URL(String(href), W.location.href).href; }catch(e){ to = null; }
    if(cur === 'about:blank'){
      how = 'opened';
      if(apart)try{ w.opener = null; }catch(e){}          /* 출처를 끊은 문서(코드 미리보기)에는 연 창을 건네지 않는다 — 링크의 `noopener` 와 같다 */
      try{ if(to)w.location.href = to; }catch(e){}
    }else if(cur !== null && to && sameScreen(cur, to, W.location.href)){
      how = 'same';
      try{ var hash = new URL(to).hash; if(hash)w.location.hash = hash; }catch(e){}          /* 같은 파일의 다른 줄 — 다시 싣지 않고 그 줄로 */
    }else if(cur !== null && to && !busy(w)){
      how = 'moved';
      try{ w.location.href = to; }catch(e){ how = 'kept'; }
    }
    try{ w.focus(); }catch(e){}
    return {win: w, how: how};
  }

  /* 쓰던 글이 있나 — 셸의 `wdPane.typing` 과 같은 꼴(`pane.js` 는 셸 자산이라 따로 창에 없다) */
  function typing(){
    try{
      var F = W.wdFresh && W.wdFresh.pure;
      if(!F || !F.dirty)return false;
      var els = D.querySelectorAll('input, textarea, select');
      for(var i = 0; i < els.length; i++){
        var el = els[i];
        if(el.closest && el.closest('[data-fresh-ignore]'))continue;
        if(el.hasAttribute && el.hasAttribute('data-wd-filter'))continue;      /* 필터 칸에 친 글은 쓰던 글이 아니다(이슈 #20485) */
        if(F.dirty(el) && !(W.wdKeep && W.wdKeep.held && W.wdKeep.held(el)))return true;      /* 이 기기에 남겨 둔 칸은 떠나도 된다 */
      }
    }catch(e){}
    return false;
  }

  /* 채널 글에는 접두(`WD_BASE`)를 싣고 같은 접두 글만 받는다 — 같은 출처에 접두가 다른 관제소가 둘이면 채널이 둘 사이에 닿는다 */
  function base(){ return String(W.WD_BASE || ''); }
  function say(m){ m.base = base(); ch.postMessage(m); }

  var ch = null, replies = null;          /* ch — 따로 창만 여는 `wd-desk` 채널. replies — 다시 붙이기 2단계가 모으는 셸 답(기다리는 동안만 배열) */

  /* 이 창을 연 창의 셸 — 살아 있고 같은 출처이며 `wdDesk.dock` 이 있을 때만. 다른 출처면 읽기가 던진다 */
  function openerShell(){
    try{
      var o = W.opener;
      if(!o || o.closed)return null;
      var t = o.top;
      return t && t.wdDesk && typeof t.wdDesk.dock === 'function' ? t : null;
    }catch(e){ return null; }
  }

  function shut(){ try{ W.close(); }catch(e){} }

  function dock(){
    if(typing() && !W.confirm(DOCK_ASK))return;
    var href = dockHref(W.location.href);
    var sh = openerShell();
    if(sh){
      var ok = false;
      try{ ok = sh.wdDesk.dock(href) !== false; }catch(e){ ok = false; }
      if(ok){
        try{ sh.focus(); }catch(e){}
        shut();
        return;
      }
    }
    function fresh(){                          /* 3단계 — 셸이 없다. 크롬 있는 새 창(앱 창이면 그 창이 셸로 선다) */
      var w = null;
      try{ w = W.open(href, '_blank'); }catch(e){ w = null; }
      if(w)shut();
    }
    if(!ch){ fresh(); return; }
    replies = [];
    say({type: 'dock-ask'});
    setTimeout(function(){
      var got = replies || [];
      replies = null;
      var id = pickShell(got);
      if(id == null){ fresh(); return; }
      say({type: 'dock', id: id, url: href});
      shut();
    }, DOCK_WAIT);
  }

  /* 저장소 파일로 가는 링크인가 → {name, href, apart} 또는 null. `here` 는 지금 문서 주소 — 코드 화면 안(`/code…`)의 이동과 다른 출처는 받지 않는다.
     창 이름은 파일마다다(주소의 경로 그대로 — `slug` 는 한글 이름을 지워 다른 파일이 한 창에 겹친다). 미리보기는 출처를 끊은 문서라 `chrome=0` 을 안 단다 */
  var FILE = /^\/code\/[^\/]+\/[^\/]+\/(blob|preview)\/./;
  function app(path){
    var b = base();
    return b && (path === b || path.indexOf(b + '/') === 0) ? path.slice(b.length) || '/' : path;
  }
  function fileWin(href, here){
    var x, h;
    try{ x = new URL(String(href), here); h = new URL(String(here)); }catch(e){ return null; }
    var m = x.origin === h.origin ? FILE.exec(app(x.pathname)) : null;
    if(!m || /^\/code(\/|$)/.test(app(h.pathname)))return null;
    var iso = m[1] === 'preview';
    return {name: 'wd-file-' + app(x.pathname), apart: iso, href: iso ? edit(x.href, POP_DROP, null) : popHref(x.href)};
  }

  /* 새 창(`target=_blank`)으로 여는 관제소 화면 링크인가 → {name, href, size?, apart?, link} 또는 null. 셸이 설 화면만 받는다 — 셸이 안 서는
     것(결과 리포트·첨부 같은 이슈 하위 주소, 출처를 끊은 문서 `APART`)은 지금도 그 화면만 뜨고, 들머리(`/`)와 다른 곳으로 넘기는 주소(`/o`)는 뺀다.
     다른 출처와 접두 밖도 링크 그대로다. 파일 링크는 설정 「파일 링크 열기」의 몫이라 코드 화면 안의 것만 받는다. 창 이름은 이슈·대화면 머리
     「따로 열기」와 같고, 그 밖은 경로와 질의마다다. `APART` 는 `web/pane.js` 의 `apart` 와 같은 꼴이다(코드 미리보기는 `FILE` 이 받는다) */
  var APART = /^\/(issues\/\d+\/report\/\d+\/a|show\/[^\/]+|screen\/[^\/]+\/[0-9a-f]{40}|offsite)\//;
  var CHAT = /^\/talk\/\d+$/;          /* 따로 창에서는 대화 면이 되는 주소 */
  function linkWin(href, here){
    var x, h, b = base();
    try{ x = new URL(String(href), here); h = new URL(String(here)); }catch(e){ return null; }
    if(x.origin !== h.origin || (b && x.pathname.indexOf(b + '/') !== 0))return null;
    var p = app(x.pathname), m = FILE.exec(p), talk = TALK.test(p);
    if(m){
      if(!/^\/code(\/|$)/.test(app(h.pathname)))return null;
      var iso = m[1] === 'preview';
      return {name: 'wd-file-' + p, apart: iso, link: !iso, href: iso ? edit(x.href, POP_DROP, null) : popHref(x.href)};
    }
    if(p === '/' || /^\/(o|login)(\/|$)/.test(p) || APART.test(p) || (/^\/issues\/\d+\//.test(p) && !talk && !/^\/issues\/\d+\/around$/.test(p)))return null;
    var issue = /^\/issues\/\d+$/.test(p), q = issue || talk ? '' : edit(x.search, SHOW_DROP, null).replace(/^\/?/, '');
    return {name: name(p, issue ? 'issue' : null) + q, link: true, size: talk || CHAT.test(p) ? 'narrow' : null, href: popHref(x.href)};
  }

  var P = {linkWin: linkWin, fileWin: fileWin, feat: feat, popHref: popHref, dockHref: dockHref, isPop: isPop, pickShell: pickShell, name: name, sizeFor: sizeFor, sameScreen: sameScreen};
  W.wdPopout = {open: open, follow: follow, dock: dock, typing: typing, features: features, SIZES: SIZES, pure: P};

  /* 「따로 열기」 링크 — 수정키 없는 왼쪽 누름만 연다(수정키·가운데 버튼은 브라우저 몫). 창이 떴을 때만 링크 기본 동작을 막는다 */
  D.addEventListener('click', function(e){
    if(e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)return;
    var a = e.target && e.target.closest ? e.target.closest('a[data-popout]') : null;
    if(!a)return;
    if(open(a.href, a.target, a.getAttribute('data-size')))e.preventDefault();      /* 막혔으면(null) 링크 기본 동작 */
  });

  /* 파일 링크(이슈 #20581)와 새 창 링크(이슈 #20665) — 따로 창으로 열었으면 참. 자기 할 일이 있는 링크(`data-popout`, 내려받기, 이름 붙은 창, 그림
     덮개 `data-shot`)와 폰은 건드리지 않는다. 누름과 메뉴 글쇠(`web/keys.js` `chord`)가 부른다. 거짓이면(창이 막힌 때도) 부른 쪽이 링크대로 연다 */
  function follow(a){
    var tg = (a.getAttribute('target') || '').toLowerCase();
    if(!D.body || a.hasAttribute('data-popout') || a.hasAttribute('download') || (tg && tg !== '_blank' && tg !== '_self'))return false;
    var here = W.location.href, size = D.body.getAttribute('data-codewin'), f = size ? fileWin(a.href, here) : null;
    if(!f && tg === '_blank' && !a.hasAttribute('data-shot')){
      size = D.body.getAttribute('data-linkwin');
      f = size ? linkWin(a.href, here) : null;
    }
    if(!f || (W.matchMedia && W.matchMedia(PHONE_Q).matches))return false;
    var r = open(f.href, f.name, f.size || size, f.apart);
    /* 그 이름의 창이 그새 다른 화면으로 가 글을 쓰는 중이다 — 누른 화면은 새 창으로 */
    if(r && r.how === 'kept' && f.link)r = open(f.href, '_blank', f.size || size) || r;
    return !!r;
  }
  D.addEventListener('click', function(e){
    if(e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)return;
    var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    if(a && follow(a))e.preventDefault();
  });

  var pop = false;
  try{ pop = isPop(W.location.href, W.top === W); }catch(e){ pop = false; }

  /* 다시 붙이기 단추는 서버가 `hidden` 으로 그린다 — 데스크톱 따로 창에서만 보인다. 폰(터치 폭, 폰 CSS 꼴과 같은 조건)의 최상위 `chrome=0`
     문서(대화 면 테마 메뉴 「새 창으로 열기」가 연 탭)는 따로 창 꼴이어도 숨긴다 — 폰은 단추 없이 그대로다(설계 합격선). 좁은 마우스 창(560px)은 보인다 */
  var PHONE_Q = '(max-width:1179px) and (pointer:coarse)';
  var mq = null;
  try{ mq = pop && W.matchMedia ? W.matchMedia(PHONE_Q) : null; }catch(e){ mq = null; }
  function setDock(){
    var on = pop && !(mq && mq.matches);
    var els = D.querySelectorAll('[data-dock]');
    for(var i = 0; i < els.length; i++)els[i].hidden = !on;
  }
  if(D.readyState === 'loading')D.addEventListener('DOMContentLoaded', setDock);
  else setDock();
  try{ if(mq && mq.addEventListener)mq.addEventListener('change', setDock); }catch(e){}

  if(!pop)return;

  /* 「다시 붙이기」 단추 — 데스크톱 따로 창에서만 보인다(위 setDock) */
  D.addEventListener('click', function(e){
    if(e.defaultPrevented || e.button !== 0)return;
    var b = e.target && e.target.closest ? e.target.closest('[data-dock]') : null;
    if(!b)return;
    e.preventDefault();
    dock();
  });

  try{ ch = typeof BroadcastChannel === 'function' ? new BroadcastChannel(CHANNEL) : null; }catch(e){ ch = null; }
  if(!ch)return;
  ch.addEventListener('message', function(e){
    var m = e && e.data;
    if(!m || typeof m !== 'object' || m.base !== base())return;
    if(m.type === 'dock-here'){ if(replies)replies.push(m); return; }
    if(m.type === 'pop-ask'){ say({type: 'pop-here'}); return; }
    if(m.type === 'close-all'){
      if(typing()){ say({type: 'pop-kept', why: 'typing'}); return; }
      /* 닫힘은 닫은 뒤에 잰다 — 스크립트가 열지 않은 창(링크로 뜬 탭)은 close() 가 듣지 않는다. 듣는 닫기는 `closed` 를 곧바로 참으로 세운다
         (닫는 중 표지) — 같은 처리기 안이라 문서가 아직 살아 있어 답이 나간다 */
      var gone = false;
      try{ W.close(); gone = !!W.closed; }catch(er){ gone = false; }
      say(gone ? {type: 'pop-closed'} : {type: 'pop-kept', why: 'blocked'});
    }
  });
})();
