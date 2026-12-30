(function(){
  /* 대화 면 「내 글」 오가기(이슈 #20071 Task 4) — `talkview` 페이지가 `TALKMENU_JS` 뒤에 인라인으로 싣는다.
     이 앞부분은 DOM·타이머를 모르는 순수 판단이고 `window.WDTalkMine` 로 내놓는다(시험: tests/test_talkmine_js.py). 화면에 붙이는
     `bind` 는 이 아래가 잇는다. 정본: specs/2026-12-08-talk-mine-20071-mockups/decisions.md 12절 3~15·결정 4·7~12 와 같은 폴더
     src/app.js 의 오가기 줄(`.mn-bar`). 글자는 시안과 같다.

     항목(서버 `talkmine.items`): mid · n(회차, 없으면 null) · sid8 · created · text · files[{id,name,img}] · who · key(흐름 `data-k`) ·
     gone(보관 지남) · round_at(그 회차 시작 시각). 보내는 중 말풍선은 `merge` 가 `pending: true` 로 더한다(12절 7). */

  /* 도착 자리 — 흐름 위 끝에서 이만큼 아래(결정 12, 즉시 건너뜀) */
  var LAND = 16;
  /* 잘린 앞부분(설계 6.4) 넓히기 걸음 한도(12절 10) */
  var WIDEN = 3;
  var T = {
    loading: '회차 받는 중', outside: '회차 밖', noRound: '이 글이 어느 회차인지 못 찾았다',
    tooLong: '이 글이 있는 앞부분이 길어 흐름에 다 못 실었다 — 목록에서 글을 읽는다',
    failPress: '내 글 목록을 못 받았다 — 다시 누른다',
    noAnswer: '이 답이 있는 앞부분은 흐름에 안 실렸다 — 정보 면의 결정에서 본다'
  };
  /* 주소 조각 도착(이슈 #20161) — 바깥에서 온 링크가 내 글은 `#m-<mid>`(결정 카드에 쓴 글은 `#m-dec-<결정 id>`, 이슈 #20260), 보기만 고른 결정 답은 `#da-<첫 결정 id>`(흐름 답 줄 열쇠
     `h:dec_a:<id>`)로 온다. 그 밖(`#dec-…` 열린 결정 카드, `#s-…` 회차 이음매)은 그쪽 처리기 몫이라 null */
  function hashTarget(h){
    var s = String(h == null ? '' : h), m = /^#m-(c[0-9a-f]{8}|dec-\d{1,9})$/.exec(s);
    if (m) return {kind: 'm', mid: m[1]};
    m = /^#da-(\d{1,9})$/.exec(s);
    return m ? {kind: 'da', id: m[1]} : null;
  }

  /* 서버 목록 ∪ 보내는 중(`scApi.pends()` — {mid, text, files}). `mid` 가 겹치면 서버 것, 보내는 중은 맨 뒤(가장 새 글).
     아직 서버가 `mid` 를 안 준 말풍선은 `pend:<차례>` 를 이름으로 쓰고 열쇠가 없다(흐름 줄이 아니다) */
  function merge(server, pends){
    var out = [], seen = {};
    (server || []).forEach(function(x){ out.push(x); if (x && x.mid) seen[x.mid] = 1; });
    (pends || []).forEach(function(p, i){
      if (!p || (p.mid && seen[p.mid])) return;
      out.push({mid: p.mid || 'pend:' + i, n: null, sid8: '', created: '', text: String(p.text || ''), files: p.files || [],
                who: '내 글', key: p.mid ? 'm:' + p.mid : '', gone: false, round_at: null, pending: true});
    });
    return out;
  }
  /* 새 것이 앞 — 번호 1 이 마지막 내 글(결정 9). 아래 판단은 모두 이 차례의 목록을 받는다 */
  function seq(items){ return (items || []).slice().reverse(); }
  function at(items, mid){
    for (var i = 0; i < items.length; i++) if (items[i].mid === mid) return i;
    return -1;
  }
  /* 한 걸음 — `up` 은 더 앞(옛) 글, `down` 은 더 뒤 글. 보관 지남은 건너뛰고, 끝이면 null(잠김, 결정 10). `cur` 가 null 이면
     `up` 은 마지막(가장 새) 내 글이다 */
  function step(items, cur, dir){
    var d = dir === 'up' ? 1 : -1, i = -1;
    if (cur != null) { i = at(items, cur); if (i < 0) return null; }
    else if (d < 0) return null;
    for (var k = i + d; k >= 0 && k < items.length; k += d) if (!items[k].gone) return items[k].mid;
    return null;
  }
  /* 위치 — 분모 m 은 보관 지남을 뺀 수, n 은 새 것부터(없거나 보관 지남이면 0) */
  function pos(items, mid){
    var n = 0, m = 0;
    items.forEach(function(x){ if (x.gone) return; m++; if (x.mid === mid) n = m; });
    return {n: n, m: m};
  }
  /* 글 없이 보낸 글(12절 3). 첨부가 다 지워진 글은 「파일만 보냄」(원장 판정) */
  function emptyLabel(files){
    var p = 0, f = 0;
    (files || []).forEach(function(x){ if (x && x.img) p++; else f++; });
    if (p && f) return '그림 ' + p + '장 · 파일 ' + f + '개만 보냄';
    if (p) return '그림 ' + p + '장만 보냄';
    if (f) return '파일 ' + f + '개만 보냄';
    return '파일만 보냄';
  }
  /* 거르기 맞춤(12절 14) — 대소문자 무시, 띄어 쓴 낱말이 모두 들어야, 글자 그대로(정규식 아님). 첨부 이름도 본다(선택 항목) */
  function match(item, q){
    var words = String(q || '').toLowerCase().split(/\s+/).filter(Boolean);
    var hay = (String(item.text || '') + '\n' + (item.files || []).map(function(f){ return f.name || ''; }).join('\n')).toLowerCase();
    return words.every(function(w){ return hay.indexOf(w) >= 0; });
  }
  /* 회차 머리 「n회차 · MM-DD HH:MM 시작」(12절 15, 항목의 `round_at`) */
  function head(n, at){
    var s = String(at || '');
    return n + '회차' + (s.length >= 16 ? ' · ' + s.slice(5, 10) + ' ' + s.slice(11, 16) + ' 시작' : '');
  }
  /* 회차 묶음(새 것 차례 그대로) — 회차를 못 찾은 글(n null)은 「회차 밖」 묶음으로 맨 아래. 보내는 중 글은 회차를 아직 모르니
     가장 새 회차 묶음 맨 위에 선다(그 묶음이 없으면 「회차 밖」). 줄 번호 `no` 는 입력 차례(새 것부터, 보관 지남은 건너뜀)로 세어
     오가기 줄의 n(`pos`)과 같은 수다 — 묶음 차례가 달라도 번호는 그대로. 줄은 얕은 복사다(받은 목록을 건드리지 않는다) */
  function groups(items){
    var out = [], by = {}, outside = null, sending = [], k = 0;
    (items || []).forEach(function(src){
      var x = Object.assign({}, src);
      if (!x.gone) x.no = ++k;
      if (x.pending) { sending.push(x); return; }
      if (x.n == null) { if (!outside) outside = {n: null, head: T.outside, items: []}; outside.items.push(x); return; }
      if (!by[x.n]) { by[x.n] = {n: x.n, head: head(x.n, x.round_at), items: []}; out.push(by[x.n]); }
      by[x.n].items.push(x);
    });
    if (sending.length) {
      if (out.length) out[0].items = sending.concat(out[0].items);
      else { if (!outside) outside = {n: null, head: T.outside, items: []}; outside.items = sending.concat(outside.items); }
    }
    if (outside) out.push(outside);
    return out;
  }
  /* 지금 가리킨 내 글(결정 4) — 뿌리 안 `<style>` 한 줄이 열쇠로 고른다. 말풍선은 그 칸(`>div`), 이력 줄로만 남은 글은 줄 전체.
     열쇠는 CSS 문자열로 이스케이프한다 */
  function cssStr(s){ return String(s).replace(/[\\"]/g, '\\$&').replace(/\n/g, '\\a '); }
  function pointCss(key, histOnly){
    return '#sessionchat .sc-log>[data-k="' + cssStr(key) + '"]' + (histOnly ? '' : '>div')
      + '{outline:2px solid var(--accent);outline-offset:2px}';
  }

  /* ── 모아 보기 목록 꼴(결정 19~21, 시안 `drawList` 와 같은 꼴) — 머리 · 거르기 칸 · 회차 묶음 · 줄. 그린 뒤 거르기만 고칠 때 칸의
     초점을 잃지 않게 안쪽 목록(`bodyHtml`)만 따로 다시 그린다. `st` 는 '' | 'loading' | 'error' */
  function hm(s){ s = String(s || ''); return s.length >= 16 ? s.slice(11, 16) : ''; }
  function md(s){ s = String(s || ''); return s.length >= 10 ? s.slice(5, 10) : ''; }
  /* 거른 낱말이 글에 있으면 첫 낱말을 표시 — 두 줄 안에 안 보이는 먼 자리면 앞을 잘라 낱말을 보이게 한다 */
  function snip(text, q){
    var words = String(q || '').toLowerCase().split(/\s+/).filter(Boolean), low = text.toLowerCase(), i = -1, w = '', k;
    for (k = 0; k < words.length && i < 0; k++) { i = low.indexOf(words[k]); w = words[k]; }
    if (i < 0) return esc(text);
    var s = i > 24 ? i - 4 : 0;
    return (s > 0 ? '…' : '') + esc(text.slice(s, i)) + '<mark>' + esc(text.slice(i, i + w.length)) + '</mark>' + esc(text.slice(i + w.length));
  }
  function rowHtml(x, cur, q){
    var blank = !String(x.text || '').trim(), files = x.files || [], pics = files.some(function(f){ return f && f.img; });
    var t1 = (x.who && x.who !== '내 글' ? '<span class="who">' + esc(x.who) + '</span>' : '')
      + (pics && !blank ? icon('image') : '')
      + (blank ? '<span class="only">' + esc(emptyLabel(files)) + '</span>' : snip(String(x.text), q));
    var tm = x.pending ? '<span>보내는 중</span>' : x.gone ? '<span>보관 지남</span><span>' + md(x.created) + '</span>'
      : '<span>' + hm(x.created) + '</span><span>' + md(x.created) + '</span>';
    var no = '<span class="no">' + (x.no || '') + '</span>', mid = '<span class="t1">' + t1 + '</span><span class="tm">' + tm + '</span>';
    if (x.gone) return '<div class="ml-row gone">' + no + mid + '</div>';
    return '<button type="button" class="ml-row" data-mid="' + esc(x.mid) + '"' + (x.mid === cur ? ' aria-current="true"' : '') + '>' + no + mid + '</button>';
  }
  function bodyHtml(gs, cur, q, st){
    if (st === 'loading') return '<div class="ml-state">' + icon('progress_activity') + '<span>내 글을 받는 중</span></div>';
    if (st === 'error') return '<div class="ml-state err">' + icon('report_problem') + '<span>내 글 목록을 못 받았다</span>'
      + '<button type="button" class="ml-b" data-mla="retry" data-keep-label="next">' + icon('refresh') + '다시 받기</button></div>';
    var out = [];
    (gs || []).forEach(function(g){
      var rows = g.items.filter(function(x){ return match(x, q); });
      if (!rows.length) return;
      out.push('<h3 class="ml-gh">' + esc(g.head) + '</h3>');
      rows.forEach(function(x){ out.push(rowHtml(x, cur, q)); });
    });
    if (out.length) return out.join('');
    var qv = String(q || '').trim();
    return qv ? '<div class="ml-state"><span>「' + esc(qv) + '」 든 내 글이 없다</span><button type="button" class="ml-b" data-mla="clear" data-keep-label="next">' + icon('filter_list_off') + '필터 지우기</button></div>'
              : '<div class="ml-state"><span>내 글이 없다</span></div>';
  }
  function listHtml(gs, cur, q, st){
    return '<div class="tk-ml"><div class="ml-top"><div class="ml-sh"><h2>내 글 목록</h2>'
      + '<button type="button" class="ml-x" data-mla="close" aria-label="닫기" title="닫기 (Esc)">' + icon('close') + '</button></div>'
      + '<div class="ml-flt"><input type="search" class="ml-q" data-mlq="1" name="mine-q" aria-label="내 글 필터" placeholder="내 글 필터"'
      + ' autocomplete="off" value="' + esc(q) + '"></div></div>'
      + '<div class="ml-body" data-mlb="1">' + bodyHtml(gs, cur, q, st) + '</div></div>';
  }

  window.WDTalkMine = {LAND: LAND, T: T, merge: merge, seq: seq, step: step, pos: pos, emptyLabel: emptyLabel, match: match,
                       groups: groups, pointCss: pointCss, listHtml: listHtml, bodyHtml: bodyHtml, hashTarget: hashTarget, bind: bind,
                       seeker: seeker};

  /* ── 화면에 붙이기 ──────────────────────────────────────────────────────────────────────────────────────────────────
     대화 면 뿌리(id 가 sessionchat 이고 class 가 talk)에 `root.scApi`(web/sessionchat.js)가 있을 때 한 번 묶는다(`root.tkMine`).
     고르개는 하나짜리 꼴만 쓴다. 상태는 메모리에만(12절 12 — 면을 떠나면 끝). 쓰는 사건: `tk:state`(상태가 바뀔 때)와
     `tk:frag`(흐름 조각을 그릴 때마다) — 서랍 칸 수 맞춤·판 표시 바뀜·앞 회차 받기를 거기서 본다.
     모아 보기(Task 5): 「내 글 목록」 누름(서랍 칸·넓은 창 단추·오가기 줄 「목록」)은 뿌리 `tk:mine-list` 사건이고, 이 파일이 받아 폰 시트·
     넓은 창 판을 연다(`openList` — 줄 누름은 `go(mid)`). 목록 꼴은 순수 `listHtml`·`bodyHtml` 이다 */
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  /* 아이콘은 `icon('…')` 리터럴로 쓴다 — 아이콘 폰트 재생성 걷기(`icon_scan`)가 이 이름을 보고 subset 에 넣는다 */
  /* 「받는 중」 아이콘(progress_activity)은 돈다 — 서버 `ui.icon` 과 같은 규칙(이슈 #20252) */
  function icon(n){ return '<span class="msr' + (n === 'progress_activity' ? ' spin' : '') + '" aria-hidden="true">' + n + '</span>'; }
  function q1(el, s){ return el && typeof el.querySelector === 'function' ? el.querySelector(s) : null; }
  function hide(el, off){ if (el && el.hidden !== !!off) el.hidden = !!off; }
  function aria(el, k, v){ if (el && el.getAttribute(k) !== v) el.setAttribute(k, v); }
  var PHONEQ = '(max-width:1179px) and (pointer:coarse),(max-width:767px)';

  /* ── 흐름의 한 줄로 가기(이슈 #20301) — 「내 글」 오가기와 「이 대화에서 찾기」 오가기가 함께 쓴다. 전에는 `bind()` 안 클로저가
     내 글 목록 mid 로만 항목을 찾았다(`find(L.mid)`). 항목 출처를 받게 밖으로 뺐다.
     `o` — state: 상태 그릇(`loading`·`frags`·`warn` 을 여기 둔다 — 부르는 쪽이 `frags` 를 `tk:frag` 마다 늘린다) · find(id) → 항목|null ·
     land() → 도착 자리(흐름 위 끝에서 px) · ring(key) → 가리킴 CSS · styleId(가리킴 `<style>` id) · paint() 오가기 줄 다시 그리기 ·
     gone() 받는 동안 항목이 사라졌을 때 · onArrive(el, it) 도착해 굴리기 바로 전(도구 칸 펴기 따위, `it` 은 null 일 수 있다).
     항목: id(find 의 열쇠) · key(흐름 `data-k`) · n(회차, 없으면 null) · sid8 · mid(내 글이면 — 말풍선 `m:<mid>` 로 한 번 더 찾는다) · pending ·
     from(회차가 없는 곳의 지역 시각 — 찾기의 첫 회차 전 이력 줄, #20301. 있으면 회차 대신 그 시각부터 흐름을 받는다) */
  function seeker(root, o){
    var api = root.scApi, S = o.state, warnEl = q1(root, '.tk-mwarn'), ptEl = null;
    function byKey(k){
      var l = q1(api.body, '.sc-log');
      return k && l ? q1(l, '[data-k="' + String(k).replace(/["\\]/g, '\\$&') + '"]') : null;
    }
    /* 그 글의 흐름 줄 — 서버가 준 열쇠, 없으면 말풍선 `m:<mid>` 로 한 번 더. `?session=` 으로 본 면은 같은 sid 실 글을 말풍선으로
       그리는데 서버 목록(`talkmine._keys`)은 세션을 모르고 이력 줄 열쇠를 줄 수 있다 */
    function lineOf(it){
      if (!it) return null;
      var el = byKey(it.key);
      if (!el && it.mid && !it.pending && it.key !== 'm:' + it.mid) el = byKey('m:' + it.mid);
      return el;
    }
    /* 경고 줄 — 작성 줄 바로 위(12절 6·10). 받기 실패 글은 다음 동작에서 걷힌다 */
    function warn(t){
      S.warn = t;
      if (!warnEl) return;
      warnEl.innerHTML = t ? icon('warning_amber') + '<span>' + esc(t) + '</span>' : '';
      hide(warnEl, !t);
    }
    function point(it){
      if (!ptEl && typeof document !== 'undefined' && document.createElement) {
        ptEl = document.createElement('style');
        ptEl.id = o.styleId;
        root.appendChild(ptEl);
      }
      var css = it && it.key ? o.ring(it.key) : '';
      if (ptEl && ptEl.textContent !== css) ptEl.textContent = css;
    }
    /* 가리킴은 찾은 줄의 열쇠로(말풍선이면 칸, 이력 줄이면 줄 전체) */
    function pointAt(el){ point(el && el.getAttribute ? {key: el.getAttribute('data-k')} : null); }
    function seek(it){
      S.loading = null;
      if (it.pending) { point(null); o.paint(); return; }          /* 보내는 중 말풍선은 흐름 아래 제자리에 늘 보인다 */
      var el = lineOf(it);
      if (el) { arrive(el, it); return; }
      if (it.n == null && !it.from) { point(null); warn(T.noRound); o.paint(); return; }
      S.loading = {id: it.id, sid8: it.sid8, n: it.n, from: it.n == null ? it.from : '', stage: 0, steps: 0, based: false, after: S.frags};
      point(null);
      o.paint();
      advance(true);
    }
    /* 흐름에서 못 찾은 글(12절 10) — 그 회차부터 받고(`from`), 이음매는 있는데 줄이 없으면 잘린 앞부분을 세 걸음까지 넓힌다. 다음
       걸음은 새 조각이 온 뒤에만 딛는다(상태만 바뀐 `tk:state` 로는 안 딛는다). 줄이 생기면 어느 사건에서든 도착.
       이음매가 있어도 그 회차를 처음부터 받았다는 뜻은 아니다(이슈 #20263) — 창이 뒤 회차부터면 그 뒤에도 기록이 쓰인 앞 회차(겹쳐 돈
       세션)는 이음매와 창 시작 뒤 줄만 실린다(`talkflow.window` 의 `_written_after`). 그때는 잘린 앞부분 단추도 없으니, 넓힐 단추가
       없으면 그 회차부터 한 번 받고(`based`) 다시 본다 */
    function advance(now){
      var L = S.loading;
      if (!L) return;
      var it = o.find(L.id);
      if (!it) { S.loading = null; if (o.gone) o.gone(); return; }
      var el = lineOf(it);
      if (el) { S.loading = null; arrive(el, it); return; }
      if (!now && S.frags <= L.after) return;
      /* 회차가 없는 곳(첫 회차 전) — 그 시각부터 한 번 받고, 그래도 줄이 없으면 경고 */
      if (L.from) {
        if (L.stage < 1 && api.from) { L.stage = 1; L.after = S.frags; api.from(L.from); return; }
        miss(null); return;
      }
      var seam = byKey('s:' + L.sid8);
      if (!seam) {
        if (L.stage < 1 && api.from) { L.stage = 1; L.based = true; L.after = S.frags; api.from('s:' + L.sid8); return; }
        miss(null); return;
      }
      if (L.steps < WIDEN && api.earlier && api.earlier(L.sid8)) { L.steps++; L.stage = 2; L.after = S.frags; return; }
      if (L.steps < WIDEN && !L.based && api.from) { L.based = true; L.steps = 0; L.after = S.frags; api.from('s:' + L.sid8); return; }
      miss(seam);
    }
    function miss(seam){
      S.loading = null;
      point(null);
      warn(T.tooLong);
      if (seam && api.toLine) api.toLine(seam, o.land());
      o.paint();
    }
    /* 흐름 바로 아래 줄(`.sc-log` 의 자식) — 묶음 안 도구 줄은 그 묶음이다. 못 찾으면 그 줄 */
    function topOf(el){
      for (var x = el; x && x.parentNode; x = x.parentNode) {
        var p = x.parentNode;
        if (p.classList && p.classList.contains('sc-log')) return x;
      }
      return el;
    }
    /* 도착 — 접힌 배치 세션 줄이면 먼저 편다(묶음 안 줄이면 그 묶음의 접힘). 도착 자리는 `o.land()`, 즉시 */
    function arrive(el, it){
      var f = el.getAttribute ? el.getAttribute('data-fold') : null, t = topOf(el);
      if (!f && t !== el && t.getAttribute) f = t.getAttribute('data-fold');
      if (f && api.unfold) api.unfold(f);
      if (o.onArrive) o.onArrive(el, it);
      pointAt(el);
      if (api.toLine) api.toLine(el, o.land());
      o.paint();
    }
    /* 흐름 상자 위 끝에 걸친 첫 줄의 열쇠와 어긋남(줄 위 끝 − 상자 위 끝) — 면을 떠날 때 남기는 자리(`sessionchat.js` `leave`)와 같은 꼴 */
    function topRow(){
      var b = api.body, l = q1(b, '.sc-log');
      if (!l || !b.getBoundingClientRect) return null;
      var top = b.getBoundingClientRect().top, kids = l.children || [];
      for (var i = 0; i < kids.length; i++) {
        var x = kids[i], k = x.getAttribute ? x.getAttribute('data-k') : null, r = k && x.getBoundingClientRect ? x.getBoundingClientRect() : null;
        if (r && r.bottom > top) return {k: k, off: r.top - top};
      }
      return null;
    }
    /* 제자리 — 굴린 값만으로는 앞 회차를 받거나 넓힌 뒤(`keepView` 가 끼운 높이만큼 옮긴다) 다른 줄이 된다. 보던 첫 줄을 열쇠로 남긴다 */
    function here(){
      var b = api.body;
      return {top: b.scrollTop, end: b.scrollHeight - b.scrollTop - b.clientHeight <= 8, row: topRow()};
    }
    /* 「제자리로」 — 맨 아래였으면 맨 아래, 보던 줄이 있으면 같은 어긋남으로, 없으면 처음 굴린 값 */
    function back(h){
      if (!h) return;
      var row = h.row && !h.end ? byKey(h.row.k) : null;
      if (h.end && api.toEnd) api.toEnd();
      else if (!(row && api.toLine && api.toLine(row, h.row.off))) api.body.scrollTop = h.top;
    }
    return {byKey: byKey, lineOf: lineOf, warn: warn, point: point, pointAt: pointAt, seek: seek, advance: advance, arrive: arrive,
            here: here, back: back};
  }
  /* 오가기 줄(결정 8) — [× ][제자리로][목록] · 「내 글 n/m」 · [↑][↓]. 엄지 쪽(오른쪽)에 ↑ ↓ */
  var NAV = '<button type="button" class="tk-mb tk-mi1" data-mn="close" aria-label="오가기 끄기 — 이 자리에 머문다" title="끄기 — 이 자리에 머문다 (Esc)">'
    + icon('close') + '</button>'
    + '<button type="button" class="tk-mb" data-mn="home" title="오가기 전에 읽던 자리로">제자리로</button>'
    + '<button type="button" class="tk-mb" data-mn="list" title="내 글 모아 보기">목록</button>'
    + '<span class="tk-mpos" aria-live="polite"></span>'
    + '<button type="button" class="tk-mb tk-mi1 tk-mwalk" data-mn="up" aria-label="더 앞 내 글" title="더 앞 내 글 (Enter)">' + icon('arrow_upward') + '</button>'
    + '<button type="button" class="tk-mb tk-mi1 tk-mwalk" data-mn="down" aria-label="더 뒤 내 글" title="더 뒤 내 글 (Shift+Enter)">' + icon('arrow_downward') + '</button>';

  function bind(root){
    if (!root || root.tkMine || !root.scApi || !root.classList || !root.classList.contains('talk')) return;
    var api = root.scApi, nav = q1(root, '.tk-mnav'), mined = q1(root, '.tk-mined');
    var drawer = q1(root, '.tk-drawer'), plus = q1(root, '.tk-plus');
    /* on 오가는 중 · cur 가리킨 글 mid · home 오가기 전 자리 · list 서버 목록 · v 그 판 표시 · busy 받는 중 · loading 앞 회차
       받는 중({id, sid8, n, stage, steps, after} — `seeker` 가 쓴다) · frags 본 조각 수 · warn 경고 글 · order 마지막에 그린 차례(사라진 글 옮기기) ·
       keep 목록이 열린 동안(모아 보기가 켠다 — 그동안도 판 표시가 바뀌면 다시 받는다, 12절 5) · waits 받는 중에 온 다른 받기 요청 */
    var S = {on: false, cur: null, home: null, list: null, v: '', busy: false, loading: null, frags: 0, warn: '', order: [], keep: false, waits: []};
    /* 줄로 가기(`seeker`) — 항목은 내 글 목록에서 mid 로 찾는다(항목의 `id` 가 mid) */
    var K = seeker(root, {state: S, styleId: 'tk-minept', land: function(){ return LAND; },
                          ring: function(k){ return pointCss(k, !/^m:/.test(k)); },
                          find: function(id){ var it = find(id); return it ? Object.assign({id: it.mid}, it) : null; },
                          paint: function(){ paint(); }, gone: function(){ reconcile(); }});
    var byKey = K.byKey, lineOf = K.lineOf, warn = K.warn, point = K.point, pointAt = K.pointAt, arrive = K.arrive;
    /* 찾기 오가기(`web/talkfind.js`)·찾기 판과 한 번에 하나(#20301 판단 24·44) — `quiet` 는 초점을 옮기지 않고 끈다 */
    root.tkMine = {go: go, last: last, close: function(){ off('x'); }, quiet: function(){ off('auto'); }, fetch: fetchList, items: all, state: S,
                   closeList: function(){ closeList('choose'); }};
    if (nav) nav.innerHTML = NAV;
    var posEl = q1(nav, '.tk-mpos'), upB = q1(nav, '[data-mn=up]'), downB = q1(nav, '[data-mn=down]');

    function url(){ return String(root.dataset.flow || '').replace(/\/flow$/, '/mine'); }
    function frag(){ return q1(api.body, '.sc-frag') || q1(root, '.sc-frag'); }
    function mineN(){ var f = frag(); return f ? parseInt(f.getAttribute('data-mine'), 10) : NaN; }
    function mineV(){ var f = frag(); return f ? f.getAttribute('data-mine-v') || '' : ''; }
    function all(){ return seq(merge(S.list || [], api.pends ? api.pends() : [])); }
    function find(mid){ var l = all(), i = at(l, mid); return i < 0 ? null : l[i]; }
    function phone(){ try { return !!(window.matchMedia && window.matchMedia(PHONEQ).matches); } catch (x) { return false; } }
    function focus(el){ if (el && el.focus) try { el.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ } }

    /* 목록 받기 — 처음은 빈 `v`, 다음부터는 가진 판 표시(같으면 304). 가진 목록의 판이 조각의 판과 같으면 받지 않는다 */
    function fetchList(cb){
      var fv = mineV();
      if (S.list && (!fv || S.v === fv)) { cb(true); return; }
      if (S.busy) { S.waits.push(cb); return; }             /* 받는 중에 온 요청은 그 받기가 끝날 때 같이 답한다(목록 열기) */
      var u = url();
      if (!/\/mine$/.test(u) || typeof fetch !== 'function') { cb(false); return; }
      S.busy = true;
      var done = function(ok){ var w = S.waits; S.waits = []; cb(ok); w.forEach(function(f){ f(ok); }); };
      fetch(u + '?v=' + encodeURIComponent(S.list ? S.v : ''), {cache: 'no-store', credentials: 'same-origin'})
        .then(function(r){
          if (r.status === 304) return null;
          if (!r.ok) throw new Error('HTTP ' + r.status);
          return r.json();
        })
        .then(function(j){
          S.busy = false;
          if (j) { S.list = Array.isArray(j.items) ? j.items : []; S.v = String(j.v || ''); }
          else if (!S.list) S.list = [];
          tiles();
          done(true);
        }, function(){ S.busy = false; done(false); });
    }

    function paint(){
      if (!nav) return;
      hide(nav, !S.on);
      if (!S.on) return;
      var items = all(), p = pos(items, S.cur);
      S.order = items.map(function(x){ return x.mid; });
      var h = S.loading ? icon('progress_activity') + '<span>' + S.loading.n + T.loading + '</span>'
                        : '<span>내 글 <b>' + p.n + '</b>/' + p.m + '</span>';
      if (posEl && posEl._h !== h) { posEl.innerHTML = h; posEl._h = h; }
      aria(upB, 'aria-disabled', !S.loading && step(items, S.cur, 'up') ? 'false' : 'true');
      aria(downB, 'aria-disabled', !S.loading && step(items, S.cur, 'down') ? 'false' : 'true');
    }
    /* 서랍 칸 수 맞춤 — 내 글이 0 이면 두 칸과 넓은 창 단추를 숨기고, 생기면 보인다(첫 글을 보낸 뒤 새로 읽지 않아도 — 서버는 내 글이
       0 이어도 두 칸을 `hidden` 으로 그려 둔다). 받은 목록이 모두 보관 지남이면 「마지막 내 글」만 숨긴다 */
    function tiles(){
      var n = mineN(), zero = n === 0, fv = mineV(), items = S.list && (!fv || S.v === fv) ? all() : null;
      var gone = !!items && items.length > 0 && items.every(function(x){ return x.gone; });
      if (!isNaN(n)) { hide(q1(drawer, '[data-d=list]'), zero); hide(mined, zero); }
      hide(q1(drawer, '[data-d=last]'), zero || gone);
      hide(q1(mined, '[data-act=mine-last]'), gone);
    }

    /* 음성을 녹음하는 동안에는 켜지 않는다(이슈 #20347) — 같은 자리에 두 줄이 서고, 녹음을 닫으면 말을 잃는다 */
    function taken(){ return !!(root.tkRec && root.tkRec.busy && root.tkRec.busy()); }
    function start(){
      if (S.on) return;
      S.home = K.here();
      S.on = true;
      /* 찾은 자리 칩·찾기 오가기와 한 번에 하나(결정 11, #20301 판단 24) */
      var inf = window._inf;
      try { if (inf && inf.state && inf.state().chip && inf.hide) inf.hide(); } catch (x) { /* 칩 없는 화면 */ }
      if (root.tkFind && root.tkFind.quiet) root.tkFind.quiet();
      if (api.composeHold) api.composeHold(true);
    }
    /* 끄기 — `home` 은 오가기 전 자리로(제자리로), `x` 는 지금 자리에서(× ·Esc), `auto` 는 남은 글이 없어 꺼질 때(초점 안 옮김) */
    function off(how){
      if (!S.on) return;
      var h = S.home;
      S.on = false; S.cur = null; S.loading = null; S.home = null;
      point(null); warn(''); paint();
      if (api.composeHold) api.composeHold(false);
      if (how === 'home') K.back(h);
      if (how !== 'auto') focus(phone() ? plus : q1(mined, '[data-act=mine-last]'));
    }
    /* 그 글로 간다 — 오가기를 켠다(목록 줄·마지막 내 글이 부른다) */
    function go(mid){
      var x = find(mid);
      if (!x || taken()) return;
      start();
      S.cur = mid;
      warn('');
      K.seek(Object.assign({id: x.mid}, x));
    }
    function walk(dir){
      if (!S.on || S.loading) return;
      var mid = step(all(), S.cur, dir);
      if (!mid) return;
      S.cur = mid;
      warn('');
      var x = find(mid);
      K.seek(Object.assign({id: x.mid}, x));
    }
    /* 「마지막 내 글」(서랍 칸·넓은 창 단추) — 목록을 받고(처음이면) 마지막 내 글로. 받는 중·앞 회차 받는 중의 둘째 누름은 버린다 */
    function last(){
      if (S.busy || S.loading || taken()) return;
      fetchList(function(ok){
        if (!ok) { warn(T.failPress); return; }
        var mid = step(all(), null, 'up');
        tiles();
        if (!mid) return;
        go(mid);
        focus(upB);
      });
    }
    /* 판 표시가 바뀐 뒤 가리킨 글이 사라졌으면 더 앞(없으면 더 뒤) 글로 가리킴만 옮긴다. 남은 글이 없으면 끈다(12절 8) */
    function reconcile(){
      if (!S.on) return;
      var items = all(), it = find(S.cur);
      if (it && !it.gone) { paint(); return; }
      var i = S.order.indexOf(S.cur), to = null, k;
      for (k = i + 1; i >= 0 && k < S.order.length && !to; k++) { var a = find(S.order[k]); if (a && !a.gone) to = a; }
      for (k = i - 1; k >= 0 && !to; k--) { var b = find(S.order[k]); if (b && !b.gone) to = b; }
      if (!to) { var m = step(items, null, 'up'); to = m ? find(m) : null; }
      if (!to) { off('auto'); return; }
      S.cur = to.mid; S.loading = null;
      pointAt(lineOf(to));
      paint();
    }
    function listHook(){
      if (typeof root.dispatchEvent === 'function' && typeof window.CustomEvent === 'function') root.dispatchEvent(new window.CustomEvent('tk:mine-list'));
    }
    /* ── 모아 보기(결정 21·22) — 폰 판정이면 셸 시트(`esqSheet`, 뿌리 밖), 아니면 머리 줄 아래 오른쪽 판(`.tk-mlist`, 뿌리 안, 바깥 누름·
       Esc·× 로 닫힘). 여는 일은 흐름을 안 움직인다. 줄을 누르면 그릇을 닫고 그 글로 가서(`go`) 초점은 ↑. 목록이 열린 동안 `S.keep`
       이 서서 판 표시가 바뀌면 다시 받고, 안쪽 목록만 다시 그린다(거르기 칸의 초점·굴린 자리를 지킨다) */
    var L = null;        /* 열린 목록 {mode: 'sheet'|'panel', q, fail, html, opener, el} */
    /* 셸 시트는 손가락 1179px 이하에서만 화면에 선다(`web/shell.css` — 폰 판정의 `max-width:767px` 만 맞는 마우스 창에선 안 보인다) —
       그런 창은 판으로 연다 */
    function sheetOk(){
      var mq = '(max-width:1179px) and (pointer:coarse)';
      try { return !!(window.esqSheet && typeof window.esqSheet.open === 'function' && window.matchMedia && window.matchMedia(mq).matches); } catch (x) { return false; }
    }
    function sheetHost(){
      try { return typeof document !== 'undefined' && document.querySelector ? document.querySelector('.sheet .tk-ml') : null; } catch (x) { return null; }
    }
    function host(){ return !L ? null : L.mode === 'sheet' ? sheetHost() : L.el; }
    function panel(){
      var p = q1(root, '.tk-mlist');
      if (!p && typeof document !== 'undefined' && document.createElement) {
        p = document.createElement('div');
        p.setAttribute('class', 'tk-mlist');
        p.setAttribute('role', 'dialog');
        p.setAttribute('aria-label', '내 글 목록');
        p.hidden = true;
        root.appendChild(p);
      }
      return p;
    }
    function listState(){ return L.fail ? 'error' : S.list ? '' : 'loading'; }
    function drawList(){
      if (!L) return;
      var h = host(), body = h ? q1(h, '[data-mlb]') : null;
      if (!body) { if (L.mode === 'sheet') { L = null; S.keep = false; } return; }           /* 남이 셸 시트를 갈아 끼웠다 — 손을 뗀다 */
      var html = bodyHtml(groups(all()), S.on ? S.cur : null, L.q, listState());
      if (L.html === html) return;
      var top = body.scrollTop;
      body.innerHTML = html;
      body.scrollTop = top;
      L.html = html;
    }
    /* 처음 그린 뒤 가리킨 글 줄이 가운데 오게 굴린다 */
    function centerCur(){
      var h = host(), body = h ? q1(h, '[data-mlb]') : null, c = body ? q1(body, '[aria-current=true]') : null;
      if (c && typeof c.offsetTop === 'number' && body.clientHeight) body.scrollTop = Math.max(0, c.offsetTop - (body.clientHeight - c.offsetHeight) / 2);
    }
    /* 닫은 뒤 초점 — 연 손잡이로. 닫힌 서랍 안 칸이었으면(칸을 누르면 서랍이 닫힌다) ＋ 로 */
    function back(op){
      if (op && drawer && drawer.hidden && drawer.contains && drawer.contains(op)) op = plus;
      focus(op);
    }
    /* 닫기 — `how` 가 'choose'(줄을 골랐다)면 초점은 오가기 줄 몫이라 건드리지 않고, 'out'(바깥 누름)이면 누른 자리가 초점을 가진다 */
    function closeList(how){
      var l = L;
      if (!l) return;
      L = null; S.keep = false;
      if (l.mode === 'sheet') { if (sheetHost() && window.esqSheet.isOpen && window.esqSheet.isOpen()) window.esqSheet.close(); }
      else { var p = q1(root, '.tk-mlist'); if (p) { p.hidden = true; p.innerHTML = ''; } }
      if (how !== 'choose' && how !== 'out') back(l.opener);
    }
    function openList(){
      if (taken()) return;
      if (L) { if (L.mode === 'panel' && host()) focus(q1(L.el, '[data-mlq]')); return; }
      if (root.tkFind && root.tkFind.closePanel) root.tkFind.closePanel();     /* 찾기 판과 한 번에 하나(#20301 판단 44) */
      var sheet = phone() && sheetOk(), mine = {mode: sheet ? 'sheet' : 'panel', q: '', fail: false, html: '', el: null,
        opener: typeof document !== 'undefined' ? document.activeElement : null};
      var st = S.list ? '' : 'loading', cur = S.on ? S.cur : null, gs = groups(all());
      mine.html = bodyHtml(gs, cur, '', st);
      var html = listHtml(gs, cur, '', st);
      L = mine; S.keep = true;
      if (sheet) {
        var ok = window.esqSheet.open(html, {label: '내 글 목록', onClose: function(){
          if (L !== mine) return;                                /* 우리가 닫았거나(closeList) 남이 갈아 끼웠다 */
          L = null; S.keep = false; back(mine.opener);
        }});
        if (ok === false) { L = null; S.keep = false; return; }
      } else {
        var p = panel();
        if (!p) { L = null; S.keep = false; return; }
        p.innerHTML = html; p.hidden = false;
        mine.el = q1(p, '.tk-ml');
        focus(q1(p, '[data-mlq]'));
      }
      fetchList(function(ok){
        if (L !== mine) return;
        mine.fail = !ok;
        drawList();
        if (ok) centerCur();
      });
    }
    function listAct(t, e){
      var row = t.closest('[data-mid]');
      if (row) {
        var mid = row.getAttribute('data-mid');
        closeList('choose');
        go(mid);
        focus(upB);
        return;
      }
      var a = t.closest('[data-mla]'), k = a ? a.getAttribute('data-mla') : '';
      if (k === 'close') closeList();
      else if (k === 'retry') { L.fail = false; drawList(); fetchList(function(ok){ if (!L) return; L.fail = !ok; drawList(); if (ok) centerCur(); }); }
      else if (k === 'clear') {
        var inp = q1(host(), '[data-mlq]');
        L.q = '';
        if (inp) { inp.value = ''; focus(inp); }
        drawList();
      }
    }
    function sync(){
      tiles();
      var fv = mineV();
      if ((S.on || S.keep) && S.list && fv && fv !== S.v && !S.busy) fetchList(function(ok){ if (ok) reconcile(); drawList(); });
      if (S.on && !S.loading && !find(S.cur)) reconcile();
      else if (S.loading) K.advance(false);
      else paint();
      drawList();
    }

    root.addEventListener('click', function(e){
      if (S.warn === T.failPress) warn('');                     /* 받기 실패 글은 다음 동작에서 걷힌다 */
      var b = e.target && e.target.closest ? e.target.closest('[data-act]') : null;
      if (!b || (root.contains && !root.contains(b))) return;
      var act = b.getAttribute('data-act');
      if (act === 'mine-last') last();
      else if (act === 'mine-list') listHook();
    });
    if (nav) {
      nav.addEventListener('click', function(e){
        var b = e.target && e.target.closest ? e.target.closest('[data-mn]') : null;
        if (!b || b.getAttribute('aria-disabled') === 'true') return;
        var m = b.getAttribute('data-mn');
        if (m === 'up' || m === 'down') walk(m);
        else if (m === 'close') off('x');
        else if (m === 'home') off('home');
        else if (m === 'list') listHook();
      });
      /* 글쇠는 오가기 줄 안에서만(결정 23) — Esc = ×, ↑ ↓ 단추에서 Enter 더 앞·Shift+Enter 더 뒤 */
      nav.addEventListener('keydown', function(e){
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); off('x'); return; }
        var b = e.target && e.target.closest ? e.target.closest('[data-mn]') : null, m = b ? b.getAttribute('data-mn') : '';
        if (e.key === 'Enter' && (m === 'up' || m === 'down')) { e.preventDefault(); walk(e.shiftKey ? 'down' : 'up'); }
      });
    }
    root.addEventListener('tk:mine-list', openList);
    /* 목록 안 누름·입력·Esc — 셸 시트는 뿌리 밖이라 문서에 하나씩 건다. 판은 바깥 누름·Esc 로 닫힌다(열쇠가 된 손잡이 누름은 바깥이 아니다) */
    if (typeof document !== 'undefined' && document.addEventListener) {
      document.addEventListener('click', function(e){
        if (!L) return;
        var t = e.target, h = host();
        if (!t || !t.closest) return;
        if (h && t.closest('.tk-ml') === h) { listAct(t, e); return; }
        if (L.mode === 'panel' && !t.closest('[data-act=mine-list]') && !t.closest('[data-mn=list]')) closeList('out');
      });
      document.addEventListener('input', function(e){
        var t = e.target;
        if (!L || !t || !t.closest || !t.closest('[data-mlq]') || t.closest('.tk-ml') !== host()) return;
        L.q = String(t.value || '');
        drawList();
      });
      document.addEventListener('keydown', function(e){
        if (e.key !== 'Escape' || !L || L.mode !== 'panel' || e.defaultPrevented) return;   /* 앞 층이 받았으면 비킨다(이슈 #20292) */
        e.preventDefault(); e.stopPropagation();
        closeList();
      }, true);
    }
    /* 주소 조각 도착(이슈 #20161) — 첫 그림(첫 `tk:frag`, 처음 자리를 잡은 뒤) 한 번과 `hashchange`. 내 글은 목록을 받아 `go`(오가기 줄·
       맨 아래 따라가기 멈춤·앞 회차 받기·못 찾으면 그 경고), 결정 답은 흐름의 답 줄로 가서 줄 전체에 테를 두르고 없으면 경고 한 줄.
       주소 조각은 지우지 않는다(뒤로 가기·새로 고침이 같은 자리) */
    var landed = false;
    function hashNow(){ try { return typeof location !== 'undefined' && location ? String(location.hash || '') : ''; } catch (x) { return ''; } }
    function land(){
      var h = hashTarget(hashNow());
      if (!h) return;
      if (h.kind === 'm') { fetchList(function(ok){ if (ok) go(h.mid); }); return; }
      var el = byKey('h:dec_a:' + h.id);
      if (!el) { warn(T.noAnswer); return; }
      warn('');
      arrive(el, null);
    }
    root.addEventListener('tk:frag', function(){ S.frags++; sync(); if (!landed) { landed = true; land(); } });
    root.addEventListener('tk:state', sync);
    if (typeof window.addEventListener === 'function') window.addEventListener('hashchange', land);
    tiles();
  }

  if (typeof document === 'undefined') return;
  bind(document.getElementById('sessionchat'));
})();
