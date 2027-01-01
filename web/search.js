/* 통합검색 창 — DOM 없는 순수 부분(이슈 #1409 T10, 계획 결정 4·6·13, UX 결정 4·5·6·12·16·48·63, B1·B6·B7).
   NDJSON 줄 읽기, 조각 합치기(같은 키 접기), 순위 열쇠, 위쪽 행 고정, 상한·더 보기, 강조 자리, 시각 표기.
   화면(T11)은 window._srch 의 함수만 부른다. 순위 열쇠는 파이썬 `searchrank.key` 와 같은 고정 표
   (tests/fixtures/search_rank_cases.json)로 맞추고, 고른 항목 규칙은 `searchrecent.promoted`·`picked_counts`·
   `norm_q` 와 한 벌이다 — 한쪽을 고치면 다른 쪽과 그 표를 같이 고친다. */
(function(window){
  'use strict';
  var PIN = 3, CAP_ALL = 15, CAP_BOTTOM = 5, CAP_TAB = 30, CAP_GROUP = 15;
  /* 전체 탭 위쪽 목록의 문서 행 상한(#2203 문서 설계 10.3) — 문서 기여자 행과 이름 색인의 문서 제목 행을 합쳐 센다.
     서버 `searchstream.DOC_ALL_MAX` 와 같은 값이다(서버는 문서 기여자 몫만 막는다) */
  var DOC_ALL = 5;
  /* 화면 목록 행(이슈 #20485 6-1, 서버 `searchstream.list_rows`) — 「전체」 탭 위쪽 목록이 보장하는 줄 수(판단 72)와 「동작」 탭의
     원천 머리 이름. 이름 표의 차례가 원천이 서는 차례다(판단 34, 파이썬 `findlist.ORDER` 와 한 벌) */
  var LIST_ALL_MIN = 2;
  var LIST_NAMES = {customers: '고객', settings: '설정', keys: '단축키', batch: '배치', todos: '할 일', merge: '머지 큐 요청', live: '관전 워크트리'};
  function isSeeAll(row){ return /^l:[^:]*:all$/.test(String(row && row.key || '')); }
  function comma(n){ return num(n, 0).toLocaleString('en-US'); }
  var PICKED_MIN = 3, PREFIX_MIN = 2, Q_MAX = 200;          // searchrecent 의 같은 이름 상수

  /* ── 정규화(searchrecent.norm_q): 호환 자모(U+3131~318E) 밖만 NFKC, 소문자, 공백 하나, 앞뒤 공백 제거 ── */
  function normQ(q){
    var s = String(q == null ? '' : q).replace(/[^\u3131-\u318E]+/g, function(m){ return m.normalize('NFKC'); });
    s = s.toLowerCase().replace(/\s+/g, ' ').trim();
    return Array.from(s).slice(0, Q_MAX).join('');
  }

  /* ── 고른 항목(UX 판단 threshold-1409 결정 4·6, 계획 결정 이력 9) — 창이 열릴 때 받은 사본으로만 정한다 ── */
  function matching(snap, q){
    var qn = normQ(q);
    if (Array.from(qn).length < PREFIX_MIN) return [];
    return (snap || []).filter(function(r){ return String(r.q || '').indexOf(qn) === 0; });
  }
  function pickedCounts(snap, q){
    var sids = {}, out = {};
    matching(snap, q).forEach(function(r){
      var s = sids[r.key] || (sids[r.key] = {});
      (r.sids || []).forEach(function(x){ s[x] = 1; });
    });
    Object.keys(sids).forEach(function(k){ var n = Object.keys(sids[k]).length; if (n) out[k] = n; });
    return out;
  }
  function promoted(snap, q){
    var rows = matching(snap, q), last = null;
    rows.forEach(function(r){
      if (!last || r.last > last.last || (r.last === last.last && r.key > last.key)) last = r;
    });
    if (!last) return null;
    return (pickedCounts(snap, q)[last.key] || 0) >= PICKED_MIN ? last.key : null;
  }

  /* ── 질의 꼴(결정 48)과 종류 묶음 ── */
  var NAME_KINDS = {name: 1, type: 1, symbol: 1, screen: 1, method: 1, func: 1, table: 1, config: 1};
  var REC_KINDS = {issue: 1, decision: 1, report: 1, meeting: 1, memo: 1, project: 1, nightly: 1};
  function classOf(kind){
    kind = String(kind || '');
    if (kind === 'jump') return 'jump';
    if (kind === 'file') return 'file';
    if (kind === 'act' || kind === 'pc') return 'act';     // 붙을 PC(이슈 #20898)도 「동작」 탭에 선다 — Ctrl+K 가 여는 탭이다
    if (kind === 'talk' || kind === 'session') return 'talk';
    if (kind === 'code') return 'body';
    if (kind === 'branch') return 'branch';            // 브랜치·워크트리 변경분 줄(이슈 #1722 D7·D10)
    if (kind.indexOf('doc:') === 0) return 'doc';      // 문서 절·매뉴얼 절(이슈 #2203) — 종류는 doc:<묶음>
    if (NAME_KINDS[kind]) return 'name';
    if (REC_KINDS[kind] || kind.indexOf('plugin:') === 0) return 'rec';
    return 'other';
  }
  var SHAPES = {
    jump: ['rec', 'act', 'name', 'file'],
    file: ['file', 'name', 'rec', 'act'],
    name: ['name', 'file', 'rec', 'act'],
    hangul: ['act', 'rec', 'name', 'file'],
    plain: ['name', 'file', 'rec', 'act']
  };
  var SEP = /[-_./ :#\s]+/g;
  function squash(s){ return normQ(s).replace(SEP, ''); }
  function qshape(q){
    var raw = String(q == null ? '' : q).trim().replace(/(?::|#L)\d+$/, '');
    var tail = raw.indexOf('/') >= 0 ? raw.slice(raw.lastIndexOf('/') + 1) : raw;
    var shape = 'plain';
    if (/^(#\d+|[mrq]\d+|\d+(\.\d+)?|리포트\s*\d+)$/i.test(raw)) shape = 'jump';
    else if (!/\s/.test(tail) && /\.[A-Za-z0-9]{1,8}$/.test(tail)) shape = 'file';
    else if (/[a-z][A-Z]/.test(raw) || /^[A-Z]{2,}/.test(raw)) shape = 'name';
    else if (/[\uAC00-\uD7A3\u3131-\u318E]/.test(raw)) shape = 'hangul';
    return {shape: shape, order: SHAPES[shape], exact: squash(tail)};
  }
  /* 종류 순 칸의 문서 묶음 자리(설계 10.2절 3항, 결정 14) — 질의 꼴 순서의 rec 바로 앞에 안내서·매뉴얼·운영 문서, 바로
     뒤에 정본·감사 기록·그 밖 문서(rec 가 없으면 끝에 여섯). 파이썬 searchrank.kind_order 와 한 벌 */
  var DOC_GROUPS = ['guide', 'manual', 'ops', 'canon', 'record'];
  var DOC_BEFORE = ['doc:guide', 'doc:manual', 'doc:ops'], DOC_AFTER = ['doc:canon', 'doc:record', 'doc:other'];
  function kindOrder(order){
    var i = order.indexOf('rec');
    if (i < 0) return order.concat(DOC_BEFORE, DOC_AFTER);
    return order.slice(0, i).concat(DOC_BEFORE, ['rec'], DOC_AFTER, order.slice(i + 1));
  }
  function kindRank(qs, row){
    var ko = kindOrder(qs.order), kind = String(row.kind || ''), i;
    if (kind.indexOf('doc:') === 0) return ko.indexOf(ko.indexOf(kind) >= 0 ? kind : 'doc:other');
    i = ko.indexOf(classOf(kind));
    return i < 0 ? ko.length : i;
  }
  function isExact(row, qs){ return !!qs.exact && squash(row.title) === qs.exact; }

  var TEST_PATH = /(^|[/:])(src\/test|tests?|__tests__|e2e|evidence)\/|\.(spec|test)\.[A-Za-z]+$/i;
  function whenSec(w){
    if (typeof w === 'number') return w;
    var t = Date.parse(w || '');
    return isNaN(t) ? 0 : t / 1000;
  }
  function num(v, d){ return typeof v === 'number' && !isNaN(v) ? v : d; }

  /* 결정 12 ①~⑩ 의 사전식 열쇠. 고른 항목은 행 picked 가 아니라 사본의 promoted 키로 정한다(결정 이력 9 —
     셋째로 연 그 창 안에서 순서가 다시 섞이지 않는다). 질의 꼴 종류 순은 정확 일치끼리는 mru 보다 앞(③ 「이름이
     정확히 같은 것(질의 꼴 종류 순)」), 그 밖에서는 mru 뒤(⑦). gap 바로 뒤 칸은 자리 행(places 가 있는
     브랜치·워크트리 행)이면 1 — 같은 등급이면 develop 행이 앞(1722 B9, 파이썬 searchrank.key 와 한 벌). */
  function rankKey(row, qs, promotedKey){
    var exact = isExact(row, qs), kr = kindRank(qs, row);
    return [row.kind === 'jump' ? 0 : 1,
            promotedKey != null && row.key === promotedKey ? 0 : 1,
            exact ? 0 : 1,
            exact ? kr : 0,
            num(row.grade, 9),
            num(row.gap, 0),
            row.places && row.places.length ? 1 : 0,
            -num(row.mru, 0),
            kr,
            TEST_PATH.test(String(row.loc || '')) ? 1 : 0,
            -whenSec(row.when),
            Array.from(String(row.title || '')).length,
            String(row.key || '')];
  }
  function cmpKey(a, b){
    for (var i = 0; i < a.length; i++){
      if (a[i] < b[i]) return -1;
      if (a[i] > b[i]) return 1;
    }
    return 0;
  }

  /* ── NDJSON 줄 읽기 — 덩어리가 줄 중간에서 끊겨도 잇는다. 깨진 줄은 bad 로 세고 버린다 ── */
  function ndjson(){
    var buf = '', rd = {bad: 0};
    function take(lines){
      var out = [];
      lines.forEach(function(l){
        l = l.replace(/\r$/, '');
        if (!l.trim()) return;
        try { out.push(JSON.parse(l)); } catch (_) { rd.bad++; }
      });
      return out;
    }
    rd.push = function(text){
      buf += text;
      var parts = buf.split('\n');
      buf = parts.pop();
      return take(parts);
    };
    rd.end = function(){ var rest = buf; buf = ''; return take([rest]); };
    return rd;
  }

  /* ── 창 하나의 상태 — 조각 합치기·고정·상한 ── */
  var ISSUE_BODY = 10;                                 // 이슈 조각의 본문 맞음은 등급이 이 값부터다(서버 `searchstream.ISSUE_BODY`)
  function bandOf(row){
    var c = classOf(row.kind);
    if (row._c === 'issue') return num(row.grade, 0) >= ISSUE_BODY ? 'body' : 'top';
    if (c === 'talk') return 'talk';
    if (c === 'branch') return 'branch';
    if (c === 'body' || (row._c === 'text' && num(row.grade, 0) >= 2)) return 'body';
    if (c === 'doc' && row._c === 'doc' && num(row.grade, 0) >= 2) return 'body';   // 문서 본문 맞음 — 전체 탭 본문 묶음(#2203)
    return 'top';
  }
  function isIssue(row){ return row.kind === 'issue' || row.kind === 'log' || row.kind === 'decision'; }
  /* 전체 탭의 거르기 칸 — 서버 `searchstream._text_plan`·`_name_drop` 과 한 벌이다. 어느 탭에 서는지는 `inTab` 이 정한다 */
  function tabOf(row){
    if (classOf(row.kind) === 'doc') return 'doc';     // 본문 맞음도 문서 탭이다 — 본문 탭에 안 선다(#2203)
    var b = row._band || bandOf(row);
    if (b === 'branch') return 'body';                 // 브랜치 줄은 본문 탭의 둘째 묶음이다(B1)
    if (b !== 'top') return b;
    if (isIssue(row)) return 'issue';
    var c = classOf(row.kind);
    return c === 'file' || c === 'name' || c === 'rec' || c === 'act' ? c : 'all';
  }
  /* 그 탭에 서는 행인가(이슈 #20646). 이슈 탭은 이슈 조각의 행(한 이슈 한 줄)과 이슈로 바로 가기, 기록 탭은 이슈 아닌 기록의
     제목과 본문, 본문 탭은 코드 줄과 브랜치 줄이다 */
  function inTab(row, tab){
    var c = classOf(row.kind);
    if (tab === 'all') return true;
    if (tab === 'issue') return row._c === 'issue' || row.key === 'jump:l0' || String(row.key).indexOf('jump:issue') === 0;
    if (tab === 'rec') return c === 'rec' && !isIssue(row);
    if (tab === 'body') return c === 'body' || c === 'branch';
    return tabOf(row) === tab;
  }
  /* 0건 화면의 종류별 수 — 눌러서 가면 그 행이 보이는 탭으로 센다. 이슈는 기록이 여럿 맞아도 한 번이다 */
  function tabCounts(rows){
    var out = {}, seen = {};
    rows.forEach(function(r){
      var t = isIssue(r) ? 'issue' : classOf(r.kind) === 'rec' ? 'rec' : tabOf(r), m;
      if (t === 'issue'){
        m = /\/issues\/(\d+)/.exec(r.href || '');
        if (seen[m ? m[1] : r.key]) return;
        seen[m ? m[1] : r.key] = 1;
      }
      if (t !== 'all') out[t] = (out[t] || 0) + 1;
    });
    return out;
  }
  function empty(v){ return v == null || v === '' || (Array.isArray(v) && !v.length); }

  function put(st, item, contrib){
    if (!item || item.key == null) return;
    var have = st.rows[item.key];
    if (!have){
      var row = {};
      Object.keys(item).forEach(function(k){ row[k] = item[k]; });
      row._c = contrib;
      row._band = bandOf(row);
      st.rows[item.key] = row;
      return;
    }
    /* 이슈 조각의 행은 어디서 먼저 섰든 통째로 갈음한다 — 등급과 맞은 자리가 이슈 탭의 두 무리를 가른다(#20646) */
    if (contrib === 'issue'){
      Object.keys(item).forEach(function(k){ have[k] = item[k]; });
      have._c = contrib; have._band = bandOf(have);
      return;
    }
    /* 자주 고른 행이 지난 주소로 먼저 서 있으면 화면 목록 조각의 것으로 바꾼다 — 주소에 그때 친 글(`q`)이 들어 있다(#20485 판단 31) */
    var fresh = contrib === 'list' && have._c === 'picks';
    Object.keys(item).forEach(function(k){ if ((fresh || empty(have[k])) && !empty(item[k])) have[k] = item[k]; });
    /* 문서 탭에서 문서 행 아래에 펼친 절(#2203 결정 24) — 먼저 온 같은 절 행에도 「어느 문서 아래」 를 단다 */
    if (have.doc && item.doc && item.doc.of && !have.doc.of){
      var d = {};
      Object.keys(have.doc).forEach(function(k){ d[k] = have.doc[k]; });
      d.of = item.doc.of;
      have.doc = d;
    }
  }

  function newView(o){
    o = o || {};
    var st = {q: o.q || '', tab: o.tab || 'all', gen: o.gen == null ? null : o.gen, qs: qshape(o.q || ''),
              promoted: promoted(o.picks || [], o.q || ''), rows: {}, here: null, pin: [], open: {}, contrib: {}};
    if (st.promoted){
      var p = (o.picks || []).filter(function(r){ return r.key === st.promoted; });
      var src = p.reduce(function(a, r){ return !a || r.last > a.last ? r : a; }, null);
      put(st, {key: src.key, kind: src.kind, title: src.title, href: src.href}, 'picks');
    }
    (o.seed || []).forEach(function(r){ put(st, r, 'layer0'); });
    return st;
  }

  /* 「화면 안」 — 창을 연 목록의 이슈(이슈 #20646). 순위 행에 섞지 않고 따로 든다. 행은 이슈 탭의 제목 행과 같은 꼴이다. 오류가 났거나
     수를 못 받았으면 n 은 null 이다 — 「0건」 이라 말하지 않는다 */
  var HERE_BAND = 5;                                   // 「전체」 맨 위 띠의 줄 수
  function hereOf(ch){
    var ok = !ch.error && !!ch.note && typeof ch.note.n === 'number';
    return {n: ok ? ch.note.n : null, error: ch.error || null, rows: !ok ? [] : (ch.items || []).map(function(it){
      var r = {};
      Object.keys(it).forEach(function(k){ r[k] = it[k]; });
      r._c = 'issue'; r._band = 'top'; r._here = true;
      return r;
    })};
  }

  function addChunk(st, ch){
    if (!ch || (st.gen != null && ch.gen != null && ch.gen !== st.gen)) return false;
    var c = ch.contrib || '';
    st.contrib[c] = {done: !!ch.done, error: ch.error || null, asof: ch.asof || null, note: ch.note || null};
    /* 자판 변환이 원 결과를 대신했으면(note.primary) 질의 꼴을 바꾼 말로 잰다 — 파이썬 searchrank.shape_query 와 한 벌(B13) */
    var n = ch.note;
    if (c === 'here'){ st.here = hereOf(ch); return true; }
    if (n && n.kind === 'layout' && n.primary && n.to) st.qs = qshape(n.to);
    (ch.items || []).forEach(function(it){ put(st, it, c); });
    return true;
  }

  function sortRows(st, rows){
    var keys = {};
    rows.forEach(function(r){ keys[r.key] = rankKey(r, st.qs, st.promoted); });
    return rows.slice().sort(function(a, b){ return cmpKey(keys[a.key], keys[b.key]); });
  }

  /* 구 행(이슈 #1720 ②) — 서버가 질의 전체(끝 문장부호를 떼고, 낱말 둘 이상)가 글자 그대로 든 행에 `phrase` 를 단다.
     전체 탭에서만 어느 묶음에서 왔든 위쪽 목록 맨 앞(바로 가기 다음)으로 올리고, 그 안은 코드 > 브랜치·워크트리 > 기록 >
     대화(이슈 #1722 B10), 다음은 열쇠 순 */
  function phraseRank(row){
    var c = classOf(row.kind);
    return c === 'body' ? 0 : c === 'branch' ? 1 : c === 'talk' ? 3 : 2;
  }
  /* 이름이 꼭 맞는 PC(이슈 #20898 판단 7) — 바로 가기와 고정한 행보다도 위다: Ctrl+K, 이름, Enter 가 늘 그 PC 를 연다 */
  function pcExact(row, q){ return !!row._pc && normQ(row._pc.name) === normQ(unprefix(q)); }
  function topKey(row, st){
    var ph = st.tab === 'all' && !!row.phrase;
    return [pcExact(row, st.q) ? 0 : 1, row.kind === 'jump' ? 0 : 1, row.src === 'customers' ? 0 : 1, ph ? 0 : 1, ph ? phraseRank(row) : 0].concat(rankKey(row, st.qs, st.promoted));
  }

  /* 위쪽 목록: 고정한 행은 그 순서 그대로 맨 앞에 두고, 고정 밖의 바로 가기·정확 일치·구 행만 열쇠 자리를 찾아 그
     사이에 끼운다(B6 — 250ms 에 늦게 오는 코드 구 행도 맨 앞에 닿는다). 고객 행(#20796)은 바로 가기 다음이 제자리다. 나머지는 그 뒤에 열쇠 순. 맨 아래 묶음(본문 →
     브랜치·워크트리 → 대화, 이슈 #1722 B1)은 위쪽 목록 밑이다(결정 5·16) — 전체 탭의 구 행만 예외로 위쪽 목록에 선다. */
  /* 문서 행(#2203): 전체 탭은 보인 문서 행과 같은 파일의 파일 행을 뺀다(결정 13 — 파일 탭·코드 이름 탭은 그대로). 문서 탭도
     본문 맞음은 아래 「본문」 묶음이다(결정 41). 문서 행 아래에 펼친 절(`doc.of`)은 맞음 등급과 무관하게 그 문서 행 바로 뒤에
     온 순서(절 순서)대로 서고 `CAP_TAB` 셈에 넣지 않는다(결정 24) */
  /* 화면 목록 행이 「전체」 탭에서 묻히지 않게(#20485 판단 72) — 위쪽 `CAP_ALL` 줄에 `LIST_ALL_MIN` 줄이 안 들면 모자란 만큼 다음
     순위 행을 고정 머리(`PIN` 줄과 바로 가기) 바로 뒤로 올리고, 보인 줄의 끝에서 다른 행을 그만큼 내린다 */
  function keepList(top, nHead){
    var shown = top.slice(0, CAP_ALL), rest = top.slice(CAP_ALL), isList = function(r){ return !!r.src; };
    var need = Math.min(LIST_ALL_MIN, top.filter(isList).length) - shown.filter(isList).length;
    if (need <= 0) return top;
    var up = rest.filter(isList).slice(0, need), down = [];
    for (var i = shown.length - 1; i >= 0 && down.length < need; i--) if (!isList(shown[i])) down.unshift(shown.splice(i, 1)[0]);
    var nJump = top.filter(function(r){ return r.kind === 'jump'; }).length;
    shown.splice.apply(shown, [Math.min(Math.max(nHead, PIN + nJump), shown.length), 0].concat(up));
    return shown.concat(down, rest.filter(function(r){ return up.indexOf(r) < 0; }));
  }
  /* 「전체」 탭 끝 줄 — 맞은 화면 목록 행이 보인 것보다 많으면 「동작」 탭으로 가는 행 하나 */
  function goTabRow(top, shown){
    var by = {}, n = 0;
    top.forEach(function(r){ if (r.src) by[r.src] = num(r.srcn, 0); });
    Object.keys(by).forEach(function(k){ n += by[k]; });
    if (n <= shown.filter(function(r){ return r.src; }).length) return [];
    return [{_gotab: 'act', kind: 'act', key: 'gotab:act', title: '동작 탭에서 ' + comma(n) + '건 모두 보기'}];
  }
  /* 「동작」 탭의 화면 목록 행 — 원천마다 머리 「<이름> n건」, 그 밑에 순위 순, 「모두 보기」 행은 원천 끝(판단 34) */
  function listGroups(st, rows){
    var by = {}, out = [];
    rows.forEach(function(r){ (by[r.src] = by[r.src] || []).push(r); });
    var names = Object.keys(LIST_NAMES), extra = Object.keys(by).filter(function(k){ return names.indexOf(k) < 0; });
    names.concat(extra).forEach(function(k){
      if (!by[k]) return;
      out.push({_head: true, key: 'head:' + k, title: (LIST_NAMES[k] || k) + ' ' + comma(by[k][0].srcn) + '건'});
      out = out.concat(sortRows(st, by[k].filter(function(r){ return !isSeeAll(r); })), by[k].filter(isSeeAll));
    });
    return out;
  }
  function layout(st){
    var top = [], body = [], branch = [], talk = [], all = st.tab === 'all', docTab = st.tab === 'doc';
    var srcs = {}, kids = {}, band = {};
    /* 띠에 선 이슈의 제목 행은 아래에 또 세우지 않는다 — 본문이 맞은 행은 다른 것을 말하니 둔다 */
    if (all && st.here) st.here.rows.slice(0, HERE_BAND).forEach(function(r){ band[r.key] = 1; });
    if (all) Object.keys(st.rows).forEach(function(k){ var d = st.rows[k].doc; if (d && d.src) srcs[d.src] = 1; });
    Object.keys(st.rows).forEach(function(k){
      var r = st.rows[k];
      if (!inTab(r, st.tab)) return;
      if (all && r.kind === 'file' && srcs[r.key]) return;
      if (band[k] && r._band === 'top') return;
      var of = docTab && r.doc && r.doc.of;
      if (of && of !== r.key && st.rows[of]){ (kids[of] = kids[of] || []).push(r); return; }
      if (all && r.phrase){ top.push(r); return; }
      (r._band === 'body' ? body : r._band === 'branch' ? branch : r._band === 'talk' ? talk : top).push(r);
    });
    var pinned = {}, head = [], rest = [], tk = {};
    top.forEach(function(r){ tk[r.key] = topKey(r, st); });
    st.pin.forEach(function(k){ if (st.rows[k]) pinned[k] = 1; });
    st.pin.forEach(function(k){ var r = st.rows[k]; if (r && top.indexOf(r) >= 0) head.push(r); });
    top.filter(function(r){ return !pinned[r.key]; }).sort(function(a, b){ return cmpKey(tk[a.key], tk[b.key]); }).forEach(function(r){
      if (!st.pin.length || !(r.kind === 'jump' || r.src === 'customers' || isExact(r, st.qs) || (all && r.phrase))) { rest.push(r); return; }
      var rk = tk[r.key], i = 0;
      while (i < head.length && cmpKey(tk[head[i].key], rk) <= 0) i++;
      head.splice(i, 0, r);
    });
    top = head.concat(rest);
    if (all){
      /* 문서 행은 순위 순으로 `DOC_ALL` 줄까지 — 넘는 행은 위쪽 목록에서 빠진다(「더 보기」 셈 밖, 문서 탭에는 그대로) */
      var nDoc = 0;
      top = top.filter(function(r){ return classOf(r.kind) !== 'doc' || ++nDoc <= DOC_ALL; });
      top = top.filter(function(r){ return !isSeeAll(r); });
      if (!st.open.top) top = keepList(top, head.length);
    }
    /* 「동작」 탭의 화면 목록 행은 서버가 원천마다 이미 잘랐다 — `CAP_TAB` 은 지금 화면 행에만 건다 */
    var lists = st.tab === 'act' ? top.filter(function(r){ return r.src; }) : [];
    if (lists.length) top = top.filter(function(r){ return !r.src; });
    body = sortRows(st, body);
    branch = sortRows(st, branch);
    talk = sortRows(st, talk);
    var more = {};
    function cap(name, rows, n){
      var k = st.open[name] ? rows.length : Math.min(rows.length, n);
      more[name] = rows.length - k;
      return rows.slice(0, k);
    }
    var phr = function(rows){ return rows.filter(function(r){ return r.phrase; }).concat(rows.filter(function(r){ return !r.phrase; })); };
    if (st.tab === 'issue' || st.tab === 'rec') body = phr(body);
    /* 브랜치·워크트리 묶음(이슈 #1722 B11·B12) — 구 행 먼저, 그다음 develop 코드 줄과 같은 열쇠(같으면 대표 자리가 최근인 것 —
       행 `when` 이 대표 자리의 시각이다). 접기는 전체 탭 `CAP_BOTTOM`, 본문 탭 `CAP_GROUP` */
    var out = {top: cap('top', top, all ? CAP_ALL : CAP_TAB), body: cap('body', body, all ? CAP_BOTTOM : CAP_TAB),
               branch: cap('branch', phr(branch), all ? CAP_BOTTOM : CAP_GROUP),
               talk: cap('talk', talk, all ? CAP_BOTTOM : CAP_TAB), more: more, head: head.length};
    if (all) out.top = out.top.concat(goTabRow(top, out.top));
    if (lists.length) out.top = out.top.concat(listGroups(st, lists));
    if (docTab) out.top = out.top.reduce(function(a, r){ return a.concat([r], kids[r.key] || []); }, []);
    if (st.tab === 'body'){
      /* 본문 탭은 「코드 줄」 과 「브랜치·워크트리」 두 묶음(이슈 #1720 D10·D25, #20646), 묶음마다 `CAP_GROUP` 행 뒤 접기.
         묶음 안은 통째 맞은 행(구)이 먼저다(사용자 결정 2) */
      out.body = out.code = cap('code', phr(body), CAP_GROUP);
      more.body = more.code;
    }
    return out;
  }

  /* 코드 줄 행의 꼬리 칸(이슈 #1720 D26) — 파일이 든 폴더의 끝 칸부터 `max` 글자 안에서, 잘리면 앞에 「…/」 */
  function folderTail(path, max){
    max = max || 24;
    var parts = String(path || '').split('/').filter(Boolean);
    parts.pop();
    var out = '';
    for (var i = parts.length - 1; i >= 0; i--){
      var next = parts[i] + (out ? '/' + out : '');
      if (Array.from(next).length + (i > 0 ? 2 : 0) > max){
        if (!out) out = Array.from(parts[i]).slice(-(max - 2)).join('');
        return '…/' + out;
      }
      out = next;
    }
    return out;
  }

  /* 그린 뒤 부른다 — 보인 위쪽 목록의 앞 PIN 행(끼어든 정확 일치로 고정 묶음이 길어졌으면 그만큼)을 고정한다. */
  function pinTop(st, lay){
    if (!lay.top.length) return;
    st.pin = lay.top.slice(0, Math.max(PIN, st.pin.length ? lay.head : 0)).map(function(r){ return r.key; });
  }
  function expand(st, group){ st.open[group] = true; }

  /* 본문 묶음 머리의 코드 안내(이슈 #1720 ①③) — 코드 갈래가 끝났을 때만 말한다. 오류(마감·정규식)가 서면 그 오류가
     말하므로 안내는 없다. → null | {kind: 'none'}(코드에는 없다) | {kind: 'loose', words}(정확히 맞는 줄은 없고 낱말이 모두
     든 줄) | {kind: 'strip', from, to}(끝 문장부호를 떼고 찾았다) */
  function codeNote(st){
    var c = st.contrib.code;
    if (!c || !c.done || c.error) return null;
    var n = c.note;
    if (n && (n.kind === 'loose' || n.kind === 'strip')) return n;
    var any = Object.keys(st.rows).some(function(k){ return st.rows[k]._c === 'code'; });
    return any ? null : {kind: 'none'};
  }

  /* 경로 칸(이슈 #1720 후보 2·3) — 서버가 경로가 켜진 요청 맨 앞에 내는 조각(`contrib: 'path'`, `searchstream.path_note`).
     → null | {text, files(경로가 맞는 파일 수, 모르면 null), error(경로 말 오류 D30 — 첫 줄 한국어, 둘째 줄 rg 원문)} */
  function pathInfo(st){
    var c = st && st.contrib && st.contrib.path;
    if (!c) return null;
    var n = c.note || {};
    return {text: String(n.text || ''), files: typeof n.files === 'number' ? n.files : null, error: c.error || null,
            recent: Array.isArray(n.recent) ? n.recent : null};
  }
  /* 경로가 켜진 알림 줄(시안 D8·D20) — 전체·파일·코드 이름·본문 탭에서만, 파일 수 0(빈 화면이 말한다)이면 없다 */
  function pathNotice(tab, info){
    if (!info || info.error || info.files === 0 || !{all: 1, file: 1, name: 1, body: 1}[tab]) return null;
    var t = '경로 「' + info.text + '」' + (info.files == null ? ' 안에서 찾았다' : ' — 파일 ' + info.files + '개 안에서 찾았다');
    return tab === 'all' ? t + '. 이슈·기록·대화는 뺐다' : t;
  }
  /* 경로가 켜진 이슈·기록·대화 탭(시안 D19) — 탭은 그대로, 고르면 빈 화면 하나 */
  function pathOffTab(tab){
    if (tab === 'issue') return {head: '경로가 켜져 있어 이슈는 찾지 않았다', items: ['이슈에는 경로가 없다.'],
                                 acts: [{act: 'path-clear', label: '경로 풀고 이슈에서 찾기'}]};
    if (tab === 'rec') return {head: '경로가 켜져 있어 기록은 찾지 않았다', items: ['리포트·프로젝트·회의록·메모에는 경로가 없다.'],
                               acts: [{act: 'path-clear', label: '경로 풀고 기록에서 찾기'}]};
    if (tab === 'talk') return {head: '경로가 켜져 있어 대화는 찾지 않았다', items: ['대화에는 경로가 없다.'],
                                acts: [{act: 'path-clear', label: '경로 풀고 대화에서 찾기'}]};
    return null;
  }
  /* 경로가 켜진 0건(시안 D7) — (가) 경로가 어느 파일에도 안 맞음: 검색어는 찾지 않았다, (나) 맞는 파일 N개 안에 없음.
     파일 수를 모르면 null(부르는 쪽이 옛 0건 화면을 그린다). 단추는 하나 — 채운 단추다 */
  function pathZero(o){
    if (o.files == null) return null;
    if (o.files === 0) return {kind: 'none', head: '경로 「' + o.text + '」 에 맞는 폴더·파일이 없다',
                               items: ['경로 칸의 글자를 확인한다. 「' + o.q + '」 는 찾지 않았다.'],
                               acts: [{act: 'path-fix', label: '경로 고치기', key: 'Alt+K'}]};
    /* 갈래가 상한·실패로 덜 왔으면 「없다」 고 단정하지 않는다 — 덜 온 까닭을 그대로 보이고 경로를 좁히게 한다(머지 전 확인) */
    if (o.partial && o.partial.length)
      return {kind: 'partial', head: '경로 「' + o.text + '」 안 파일 ' + o.files + '개를 다 찾지 못했다',
              items: o.partial.concat(['경로를 좁히면 끝까지 찾는다.']), acts: [{act: 'path-fix', label: '경로 고치기', key: 'Alt+K'}]};
    return {kind: 'empty', head: '경로 「' + o.text + '」 안 파일 ' + o.files + '개에 「' + o.q + '」 가 없다',
            items: ['경로를 풀면 이 탭에서 다시 찾는다.'], acts: [{act: 'path-clear', label: '경로 풀고 찾기'}]};
  }
  /* 조각 오류 글 가르기(이슈 #1720 D11·D12, 시안 15.4) — 서버는 여러 안내를 「 · 」 로 잇는다(`searchstream._run`·`search.index_notes`).
     「더 있다」(`search.INDEX_CUT_NOTICE`)는 정상 잘림이라 상자가 아니라 묶음 머리 숫자의 「+」(cut), 상한·짓는 중·색인이 아직
     없음은 곧 지나가는 상태라 경고 줄(warn), 그 밖만 진짜 실패(fail — 빨간 상자)다 */
  var CUT_NOTICE = '더 있다 — 낱말을 좁히면 더 나온다';
  var WARN_ERR = /^(2분까지만 찾았다|이 종류에서는 이 정규식을 못 읽는다|이름 색인을 짓는 중|본문 색인을 짓는 중|본문 색인이 아직 없다|문서의 절과 본문을 색인에 싣는 중|색인을 다시 짓)/;
  function splitErr(e){
    var out = {cut: false, warn: [], fail: []};
    String(e || '').split(' · ').forEach(function(p){
      p = p.trim();
      if (!p) return;
      if (p === CUT_NOTICE) out.cut = true;
      else if (WARN_ERR.test(p)) out.warn.push(p);
      else out.fail.push(p);
    });
    return out;
  }
  /* 잘못 친 정규식(rg 글)은 여러 갈래가 같은 글을 낸다 — 화면은 한 번만 낸다(#1722 B18, 이슈 #20646). 파이썬이 훑는 종류만 못
     읽는 식(`searchscan.BAD_REGEX`)은 그 종류의 안내로 남는다 */
  var BAD_RE = /^정규식 오류:/, UNREAD = '이 종류에서는 이 정규식을 못 읽는다';
  function errParts(e){ return String(e || '').split(' · ').map(function(p){ return p.trim(); }).filter(Boolean); }
  function noBad(e){ return errParts(e).filter(function(p){ return !BAD_RE.test(p); }).join(' · '); }
  /* → {bad: [글(겹침 없음)], unread: [못 읽은 기여자]} */
  function regexErrors(contrib){
    var bad = [], unread = [];
    Object.keys(contrib).forEach(function(c){
      errParts(contrib[c] && contrib[c].error).forEach(function(p){
        if (BAD_RE.test(p)){ if (bad.indexOf(p) < 0) bad.push(p); }
        else if (p === UNREAD && unread.indexOf(c) < 0) unread.push(c);
      });
    });
    return {bad: bad, unread: unread};
  }
  /* 「+」 풀이(D11) — 머리 숫자와 같은 수를 말한다 */
  function cutTitle(n){ return n + '개보다 많다 — 낱말을 더 치면 좁혀진다'; }

  /* 경로 말 오류 글(D30) → [한국어 줄, rg 원문 줄] */
  function pathError(e){
    var s = String(e || ''), i = s.indexOf('\n');
    return i < 0 ? [s, ''] : [s.slice(0, i), s.slice(i + 1)];
  }

  /* ── 강조 자리: 파이썬 코드 포인트 [s,e) → JS UTF-16 단위(1단계 결정 이력 42). 제목 밖은 자르고 빈 것은 버린다 ── */
  function hlUtf16(title, hl){
    var cps = Array.from(String(title || '')), at = [0];
    cps.forEach(function(c, i){ at.push(at[i] + c.length); });
    var out = [];
    (hl || []).forEach(function(p){
      var s = Math.max(0, Math.min(p[0], cps.length)), e = Math.max(0, Math.min(p[1], cps.length));
      if (e > s) out.push([at[s], at[e]]);
    });
    return out;
  }

  /* ── 시각 표기(결정 63): 24시간 안은 상대, 그 밖은 날짜(해가 다르면 해까지). when 은 epoch 초 또는 ISO 글자 ── */
  function timeLabel(when, nowMs){
    var sec = typeof when === 'number' ? when : Date.parse(when || '') / 1000;
    if (when == null || isNaN(sec)) return '';
    var now = nowMs == null ? Date.now() : nowMs, d = now / 1000 - sec;
    if (d < 60) return '방금';
    if (d < 3600) return Math.floor(d / 60) + '분 전';
    if (d < 86400) return Math.floor(d / 3600) + '시간 전';
    var t = new Date(sec * 1000), p = function(n){ return (n < 10 ? '0' : '') + n; };
    var md = p(t.getMonth() + 1) + '-' + p(t.getDate());
    return t.getFullYear() === new Date(now).getFullYear() ? md : t.getFullYear() + '-' + md;
  }

  /* ── 화면 층(T11)이 부르는 순수 부분 — 접두 칩·키·Shift 두 번·Enter 가 여는 곳·0건 원인·0층 맞춤 ── */

  var TAB_LABEL = {all: '전체', issue: '이슈', file: '파일', name: '코드 이름', body: '본문', rec: '기록', doc: '문서', talk: '대화', act: '동작'};
  var TAB_ORDER = ['all', 'issue', 'file', 'name', 'body', 'rec', 'doc', 'talk', 'act'];

  /* 접두 칩(결정 29) — 접두를 치면 입력 앞에 칩이 서고 그 탭이 켜진다. `#`+숫자는 이슈 번호(바로 가기)라 칩이 없다 */
  var PREFIX = {'#': ['name', '코드 이름 #'], '@': ['name', '화면 @'], '?': ['rec', '기록 ?'], '~': ['talk', '대화 ~'],
                '/': ['file', '경로 /'], '>': ['act', '동작 >']};
  /* 접두 글자와 그 뒤 공백을 뗀다(정규식 `\s*` 다음 `/` 를 쓰지 않는다 — CSS 위생 그물이 그 두 글자를 주석 끝으로 읽는다) */
  function unprefix(q){ return String(q == null ? '' : q).replace(/^\s*[#@?~\/>]/, '').replace(/^\s+/, ''); }
  function prefix(q){
    var s = String(q == null ? '' : q).replace(/^\s+/, '');
    if (s.length > 1 && s.charAt(0) === '"' && s.charAt(s.length - 1) === '"') return {tab: 'body', label: '정확히 "…"', exact: true};
    if (/^#\d/.test(s)) return null;
    /* `@` 뒤가 대문자로 시작하는 Java 이름이면 화면 이름에 코드 본문 애너테이션을 더한다(이슈 #1435 D5) — 전체 탭으로 세워야
       서버가 두 갈래를 다 고른다(이름 탭이면 본문이 교집합에서 빠진다). 판정은 `searchq._ANNOTATION` 과 짝이다(줄 꼬리 포함) */
    if (/^@\s*[A-Z][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*(?:(?::|#L)\d{1,7})?$/.test(s)) return {tab: 'all', label: '화면·애너테이션 @'};
    var p = PREFIX[s.charAt(0)];
    return p ? {tab: p[0], label: p[1]} : null;
  }

  /* 키(결정 23, B21) — 키 이벤트 하나를 동작 이름으로. 한글 조합 중이면 아무것도 안 한다 */
  /* 창 안 Alt 키(이슈 #1449 — IntelliJ 의 라벨 니모닉 단축키): 본문 손잡이 Alt+C 대소문자·W 낱말·X 정규식, Alt+K 경로 칸(어느
     탭에서나 경로 칸 ↔ 검색 칸, 이슈 #1720 D13 — IntelliJ `File mas&k`),
     Alt+N 사본까지(IntelliJ 「프로젝트 밖 항목 포함」), Alt+T 이슈의 대화 면, Alt+↑·↓ 검색어 기록. 글자는 물리 키(e.code)로 읽는다 — 맥의 Option
     조합·한글 자판에서도 같은 키다 */
  var ALT_CODE = {KeyC: {act: 'opt', o: 'c'}, KeyW: {act: 'opt', o: 'w'}, KeyX: {act: 'opt', o: 're'},
                  KeyK: {act: 'path'}, KeyN: {act: 'inc'}, KeyP: {act: 'preview'}, KeyG: {act: 'filters'},   /* Alt+G 거르기(이슈 #20278) — 창 안의 Tab 은 종류를 바꿔 단추에 닿지 않는다 */
                  KeyT: {act: 'talk'}};   /* Alt+T 대화 면(이슈 #2348 판단 81) — 이슈 결과에서만 열린다 */
  function keyAct(e){
    if (!e || e.isComposing) return null;
    var k = e.key, mod = !!(e.ctrlKey || e.metaKey);
    if (e.altKey && !mod && !e.shiftKey && (k === 'ArrowDown' || k === 'ArrowUp')) return {act: 'hist', d: k === 'ArrowUp' ? 1 : -1};
    if (e.altKey && !mod && !e.shiftKey && ALT_CODE[e.code]) return ALT_CODE[e.code];
    if ((k === 'ArrowDown' || k === 'ArrowUp') && mod) return {act: k === 'ArrowDown' ? 'last' : 'first'};
    if (k === 'ArrowDown' || k === 'ArrowUp') return {act: 'move', d: k === 'ArrowDown' ? 1 : -1};
    if (k === 'Tab' && !mod && !e.altKey) return {act: 'tab', d: e.shiftKey ? -1 : 1};
    if (k === 'Enter') return {act: e.altKey ? 'copy' : (e.shiftKey || mod) ? 'newtab' : 'open'};
    if (k === 'Escape') return {act: 'esc'};
    return null;
  }

  /* 종류로 바로 여는 키(이슈 #1449 — IntelliJ Ctrl+N 클래스·Ctrl+Shift+N 파일·Ctrl+Alt+Shift+N 심볼·Ctrl+Shift+A 동작).
     클래스는 코드 이름 탭의 타입만, 심볼은 코드 이름 탭 전체다. 일반 브라우저 탭에서는 Ctrl+N·Ctrl+Shift+N 을 브라우저가
     먼저 가져간다 — 설치형 앱 창에서 산다 */
  function jumpKey(e){
    if (!e || e.isComposing || !(e.ctrlKey || e.metaKey)) return null;
    if (e.code === 'KeyN'){
      if (!e.shiftKey && !e.altKey) return {id: 'class', tab: 'name', only: 'type'};
      if (e.shiftKey && !e.altKey) return {id: 'file', tab: 'file'};
      if (e.shiftKey && e.altKey) return {id: 'symbol', tab: 'name'};
    }
    if (e.code === 'KeyA' && e.shiftKey && !e.altKey) return {id: 'act', tab: 'act'};
    return null;
  }

  /* Shift 두 번(결정 2·23, 손맛 12절) — 350ms 안에 Shift 를 두 번 떼면 참. 사이에 다른 글쇠가 끼거나 Shift 를 수정키로
     썼거나 한글 조합 중이면 취소. 창이 닫혀 있으면 열고, 열려 있으면 「사본까지」를 켜고 끈다(부르는 쪽 몫).
     다른 글쇠는 대기 중인 첫 타를 지우고, Shift 를 누른 채 친 것일 때만 그 Shift 를 무효로 한다 — 다른 글쇠 직후의 첫
     Shift 를 버리면 Esc → Shift → Shift 가 한 번 헛돈다(이슈 #2363) */
  function shiftShift(gap){
    gap = gap || 350;
    var last = 0, held = false, other = false;
    return {
      down: function(e){
        if (e.key === 'Shift'){ if (!held){ held = true; other = false; } return; }
        last = 0;
        if (held) other = true;
      },
      up: function(e, now){
        if (e.key !== 'Shift') return false;
        held = false;
        if (other || e.isComposing){ other = false; last = 0; return false; }
        if (last && now - last < gap){ last = 0; return true; }
        last = now;
        return false;
      }
    };
  }

  /* 행 종류 → 종류 글·아이콘(UX 10절 아이콘 표 — 한 아이콘 한 뜻) */
  var KIND_WORD = {file: '파일', type: '타입', method: '메서드', func: '함수', screen: '화면', table: 'DB 테이블',
                   config: '설정 키', name: '코드 이름', issue: '이슈', decision: '결정', report: '리포트',
                   meeting: '회의록', memo: '메모', project: '프로젝트', log: '이슈 기록', act: '관제소 화면',
                   talk: '대화', session: '대화', code: '본문', branch: '본문', jump: '바로 가기', nightly: '야간'};
  var JUMP_ICON = {url: 'open_in_new', issue: 'tag', decision: 'call_split', report: 'article', merge: 'account_tree',
                   meeting: 'mic'};
  function kindWord(row){
    var k = String(row && row.kind || '');
    if (row && row._act) return row._grp || '이 화면';
    if (k.indexOf('plugin:') === 0) return row.tail || k.slice(7);
    if (classOf(k) === 'doc') return (row.doc && row.doc.word) || '문서';     // 안내서·매뉴얼·운영 문서·정본·감사 기록(결정 15)
    if (k === 'pc') return 'PC';
    return KIND_WORD[k] || k;
  }
  function kindIcon(row){
    var k = String(row && row.kind || '');
    if (row && row._rq) return 'history';
    if (row && row._goall) return 'search';
    if (row && (row._gotab || isSeeAll(row))) return 'filter_list';    // 화면 목록 행(#20485 판단 33·34)
    if (row && row.src === 'settings') return 'tune';
    if (row && row._skip) return row._skip === 'head' ? 'expand_more' : 'search';   // 안 본 곳 접힌 행·펼친 행(#1722 6절)
    if (k === 'jump') return JUMP_ICON[String(row.key || '').split(':')[1]] || 'arrow_right_alt';
    if (k === 'pc') return row._pc && row._pc.kind === 'windows' ? 'computer' : 'terminal';
    var c = classOf(k);
    if (c === 'doc') return 'menu_book';               // 문서 행과 절 행은 같은 아이콘(결정 15)
    if (c === 'file' || k === 'code') return 'description';
    if (c === 'name') return 'code';
    if (c === 'talk') return 'forum';
    if (c === 'act') return 'arrow_right_alt';
    if (k === 'issue' || k === 'log') return 'tag';
    if (k === 'decision') return 'call_split';
    if (k === 'report') return 'article';
    if (k === 'meeting') return 'mic';
    return 'description';
  }

  /* Enter 가 여는 곳과 그 이름(결정 39·47) — 바닥 줄·미리보기 머리·폰 시트가 같은 글로 말한다 */
  var BIN = /\.(mp4|mov|webm|mkv|avi|mp3|wav|m4a|xlsx?|docx?|pptx?|hwpx?|png|jpe?g|gif|webp|bmp|ico|heic|zip|gz|tgz|tar|7z|rar|jar|war|ear|class|exe|msi|dll|so|bin|iso|pdf|woff2?|ttf|otf|db|sqlite)$/i;
  var CODE_HREF = /^\/code\/([^/]+)\/([^/]+)\/blob\/([^?#]+)[^#]*(?:#L(\d+))?/;
  function dest(row){
    if (!row) return null;
    if (row._more) return {label: row.title, inplace: true};
    if (row._rq) return {label: '「' + row.title + '」 다시 찾기', inplace: true};
    if (row._goall) return {label: '전체에서 찾기', inplace: true};
    if (row._gotab) return {label: TAB_LABEL[row._gotab] + ' 탭에서 보기', inplace: true};
    if (row._act) return {label: '이 화면의 「' + row.title + '」 누르기', run: true};
    if (row._run) return {label: row.title, run: true};
    if (row._pc) return {label: row.title, run: true, path: row._pc.rdp ? row._pc.rdp.addr : '', href: row.href, copy: '주소 복사'};
    if (row._skip) return skipDest(row);
    if (row.places && row.places.length){
      var p0 = row.places[0], pl = row.kind === 'file' ? null : (p0.line == null ? row.line : p0.line);
      return {label: placeDest(p0, pl), href: p0.href || row.href, path: placePath(p0, rowPath(row), pl)};
    }
    var href = String(row.href || ''), key = String(row.key || ''), k = row.kind, m;
    if (classOf(k) === 'doc') return docDest(row, href, key);
    if (k === 'jump' && key.indexOf('jump:url:') === 0) return {label: '이 주소', href: href, newtab: true, path: href};
    if (/^\/f\//.test(href)){
      var bin = BIN.test(String(row.title || '')) || BIN.test(href.split(/[?#]/)[0]);
      return {label: bin ? '파일 받기' : '파일 보기', href: href, dl: bin, path: row.loc || href};
    }
    m = CODE_HREF.exec(href);
    if (m){
      var ln = m[4], ref = decodeURIComponent(m[2]);
      var d = {label: '코드 화면' + (row.stale ? ' ' + ref.slice(0, 8) + ' 기준' : '') + (ln ? ' ' + ln + '행' : ''),
               href: href, path: decodeURIComponent(m[3]) + (ln ? ':' + ln : '')};
      if (row.stale) d.alt = {label: 'develop 에서 열기', href: /*app*/'/code/' + m[1] + '/develop/blob/' + m[3]};
      return d;
    }
    if ((m = /^\/issues\/(\d+)\/report\/(\d+)/.exec(href))) return {label: '리포트 ' + m[2], href: href};
    if ((m = /^\/issues\/(\d+)/.exec(href))){
      var di = {label: '이슈 #' + m[1], href: href};
      /* 이슈 결과(번호 바로가기 포함)는 대화 면도 연다(판단 81) — 앵커 없이 `/issues/<id>/talk`, 검색 결과는 sid 를 모른다.
         별도 이름(`talk`)으로 표시해 「develop 에서 열기」 같은 다른 결과의 alt 와 섞이지 않는다 */
      if (/^\/issues\/\d+(?:[?#]|$)/.test(href)) di.alt = {label: '대화 면', href: /*app*/'/issues/' + m[1] + '/talk', talk: true};
      return di;
    }
    if (/^\/decisions/.test(href)) return {label: '결정 화면', href: href};
    if (/^\/meetings/.test(href)) return {label: '회의록', href: href};
    if (/^\/merge/.test(href) && k === 'jump') return {label: '머지 큐', href: href};
    if (row.src) return {label: isSeeAll(row) ? '필터를 건 화면' : '「' + (row.title || '') + '」 자리', href: href};
    if (k === 'act') return {label: '관제소 ' + (row.title || '') + ' 화면', href: href};
    if (k === 'talk' || k === 'session') return href ? {label: '대화 기록', href: href} : {label: '대화 기록(아직 색인 안 됨)', href: ''};
    return {label: row.title || '', href: href};
  }
  /* Alt+T 가 여는 대화 면(판단 81) — 이슈 결과(번호 바로가기 포함, 리포트·그 밖의 결과·가짜 행 제외)면 `/issues/<n>/talk`, 아니면 null.
     화면은 null 이면 이동 없이 알림만 띄운다(`dest` 의 `alt.talk` 표식 하나가 판정 근거다) */
  function talkDest(row){
    var d = row ? dest(row) : null;
    return d && d.alt && d.alt.talk ? d.alt.href : null;
  }
  /* 문서 행이 여는 곳(#2203 결정 39·판단 기록 11절) — 「<종류 낱말> 「<문서>」(의 이 절)」. 절 행은 관제소 문서의 `#` 절과
     매뉴얼 행(매뉴얼 행은 모두 절이다). 복사는 절 닻까지 든 읽는 주소, 단추 이름 「주소 복사」 */
  function docDest(row, href, key){
    var d = row.doc || {}, sec = key.indexOf('#') >= 0 || key.indexOf('doc:m:') === 0;
    var loc = window.location, base = window.WD_BASE || '';
    var abs = href.charAt(0) === '/' && base && href.indexOf(base + '/') !== 0 ? base + href : href;
    return {label: kindWord(row) + ' 「' + (d.title || row.title || '') + '」' + (sec ? ' 의 이 절' : ''), href: href,
            path: href ? (loc && loc.origin ? loc.origin : '') + abs : '', copy: '주소 복사'};
  }
  function say(d){
    if (!d) return '';
    if (d.inplace || d.run) return d.label;
    if (d.dl) return '파일을 받는다';
    if (!d.href) return d.label;
    return (d.newtab ? '새 탭에서 ' : '이 탭에서 ') + d.label + ' 열기';
  }

  /* ── 브랜치·워크트리(이슈 #1722 spec D10, 시안 decisions.md 5절 B1~B45·9절 글귀) ── */

  var REFS_ALL = 9;                                   // 「모두에서 찾기」 한 행이 넘기는 곳 — 코드 화면 REFS_MAX(8) + 첫 ref
  var CHIP_MAX = 14;
  /* 칩 이름(B25) — 14자를 넘으면 가운데를 줄인다(앞 8 + 「…」 + 끝 5). 앞이 같은 이름(i887-…·i885-…)도 갈린다 */
  function chipLabel(s){
    var a = Array.from(String(s == null ? '' : s));
    return a.length <= CHIP_MAX ? a.join('') : a.slice(0, CHIP_MAX - 6).join('') + '…' + a.slice(-5).join('');
  }
  /* 자리 종류 글(B21) — 미커밋 > 로컬 > 원격 */
  function placeWord(p){
    if (p && p.kind === 'worktree') return '미커밋';
    return String(p && p.ref || '').indexOf('refs/heads/') === 0 ? '로컬' : '원격';
  }
  function shortRef(ref, label){
    var r = String(ref || '');
    return r ? r.replace(/^refs\/(heads|remotes)\//, '') : String(label || '');
  }
  function commas(n){ return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }

  /* 브랜치 조각의 사정(서버 `branchsearch.note`) → null | {state, built, searched, over, pending, retry, error, done, skip}.
     skip(안 본 곳 수)은 `over` 와 `pending` 전부다 — 묶음 머리 「안 본 N곳」(D10). */
  function branchInfo(st){
    var c = st && st.contrib && st.contrib.branch;
    if (!c) return null;
    var n = c.note || {}, over = Array.isArray(n.over) ? n.over : [], pending = Array.isArray(n.pending) ? n.pending : [];
    return {state: n.state || null, built: n.built == null ? null : n.built,
            searched: n.searched || {branch: 0, worktree: 0}, over: over, pending: pending, retry: n.retry || null,
            error: c.error || null, done: !!c.done, skip: over.length + pending.length};
  }
  /* 브랜치 칸이 이번에 다 찾지 못했다 — 처음 모으는 중, 마감을 넘겨 일부만 옴, 또는 찾기 실패(정규식·glob 오류 — 그 글은
     본문 탭 빨간 줄이 말한다). 그때는 「없다」 고 말하지 않는다 */
  function partial(info){ return !!(info && (info.state === 'building' || info.error)); }
  /* 다 찾지 못한 0건 머리(9절 말투) — 처음 모으는 중 「이번에 찾지 않았다」, 찾기 실패 「찾지 못했다 — <사정>」(사정은 오류
     글의 `:` 앞 — 정규식 오류·glob 오류·rg 실패), 마감 넘김 「일부만 찾았다」 */
  function partialHead(info){
    if (info.state === 'building') return '브랜치·워크트리는 이번에 찾지 않았다';
    var fail = splitErr(info.error).fail;
    return fail.length ? '브랜치·워크트리는 찾지 못했다 — ' + fail[0].split(':')[0].trim() : '브랜치·워크트리는 일부만 찾았다';
  }
  /* 묶음 머리(9절) — 「브랜치·워크트리 N · 안 본 9곳」, 0줄이면 「… 0 · 찾은 곳에는 없음 · 안 본 9곳」(다 찾지 못했으면 「없음」 없이) */
  function groupHead(info, n){
    var skip = info && info.skip || 0;
    return '브랜치·워크트리 ' + n + (n || partial(info) ? '' : ' · 찾은 곳에는 없음') + (skip ? ' · 안 본 ' + skip + '곳' : '');
  }
  /* 「코드에는 없음」 뒤에 잇는 말(B29) */
  function branchNote(n, phone){
    if (!n) return '';
    return phone ? '· 아래에 ' + n + '줄' : '· 아래 브랜치·워크트리에 ' + n + '줄';
  }
  function kinds(list, kind){ return (list || []).filter(function(x){ return x.kind === kind; }); }
  /* 안 본 곳 접힌 행(B14·B39, 9절) → null | {title, sub}. 제목 수는 브랜치 `over` + 브랜치 `pending`(워크트리는 둘째 칸에만,
     controller 판정 F8). 둘째 칸의 워크트리·아직 모으지 못함 조각은 9절에 없는 자리라 계획이 정한 글이다. 수가 0 인 조각은 쓰지 않는다 */
  function skipHead(info){
    if (!info || !info.skip) return null;
    var bo = kinds(info.over, 'branch'), wo = kinds(info.over, 'worktree'), bp = kinds(info.pending, 'branch');
    var cap = bo.filter(function(o){ return o.reason === 'cap'; }).length, nob = bo.length - cap;
    var ln = wo.filter(function(o){ return o.reason === 'link'; }), big = wo.length - ln.length;
    var parts = [];
    if (cap) parts.push('변경 파일 400개 넘음 ' + cap);
    if (nob) parts.push('develop 과 공통 조상 없음 ' + nob);
    if (big) parts.push('커밋 안 된 파일 400개 넘음 ' + big);
    if (ln.length) parts.push('심링크 폴더 아래라 일부를 안 모음 ' + ln.length);
    if (info.pending.length) parts.push('아직 모으지 못함 ' + info.pending.length);
    var nb = bo.length + bp.length;
    return {title: nb ? '안 본 브랜치 ' + nb + '곳' : '안 본 워크트리 ' + info.skip + '곳', sub: parts.join(' · ')};
  }
  /* 코드 화면 검색 주소(B16·B36) — 손잡이 g·c·w·mode 중 빈 것 아닌 것, 「모두에서 찾기」 는 끝에 refs.
     `/hits` 조각이 아니라 페이지다: 조각은 틀(제목·폼·스타일) 없는 HTML 이라 누르면 맨 결과 줄만 선다.
     페이지(`codeview.render_search`)는 같은 질의로 조각을 안에 싣고 폼에 값을 되살린다(D9, 계획 결정 이력 20) */
  function codePageHref(ref, q, o, rest){
    var u = /*app*/'/code/edge/' + encodeURIComponent(ref) + '?q=' + encodeURIComponent(q == null ? '' : q);
    ['g', 'c', 'w', 'mode'].forEach(function(k){ if (o && o[k]) u += '&' + k + '=' + encodeURIComponent(o[k]); });
    if (rest && rest.length) u += '&refs=' + rest.map(encodeURIComponent).join(',');
    return u;
  }
  /* 펼친 안 본 목록의 행(B36·B16·B41, 9절). 브랜치 `over` 를 9곳씩 끊은 「모두에서 찾기」 행들, 브랜치마다 한 행, 워크트리
     `over` 마다 한 행(「모두에서 찾기」 묶음에는 넣지 않는다). `pending` 은 링크가 없어 행이 없다(B39). o = 본문 손잡이 */
  function skipRows(info, q, o){
    if (!info) return [];
    var bo = kinds(info.over, 'branch'), out = [];
    var refs = bo.map(function(b){ return shortRef(b.ref, b.label); });
    for (var i = 0; i < refs.length; i += REFS_ALL){
      var part = refs.slice(i, i + REFS_ALL);
      out.push({_skip: 'all', key: 'skip:all:' + i, title: '안 본 ' + part.length + '곳 모두에서 「' + q + '」 찾기',
                sub: '코드 화면 · 한 번에', refs: part, href: codePageHref(part[0], q, o, part.slice(1))});
    }
    bo.forEach(function(b, j){
      var cap = b.reason === 'cap' && b.changed != null;
      out.push({_skip: 'ref', key: 'skip:ref:' + j + ':' + b.label, title: b.label, files: cap ? b.changed : null,
                sub: cap ? '코드 화면에서 찾기' : 'develop 과 공통 조상이 없다 · 코드 화면에서 찾기',
                tail: cap ? commas(b.changed) + '개' : '', href: codePageHref(refs[j], q, o)});
    });
    kinds(info.over, 'worktree').forEach(function(w, j){
      var dir = w.dir || w.label;
      out.push({_skip: 'wt', key: 'skip:wt:' + j + ':' + dir, title: dir + ' 미커밋', dir: dir,
                sub: (w.reason === 'link' ? '관제소 PC 에서 심링크인 폴더 아래의 새 파일 ' + commas(w.changed) + '개는 안 모았다'
                                          : '커밋 안 된 파일 ' + commas(w.changed) + '개') + ' · 워크트리 화면에서 보기', tail: '',
                href: /*app*/'/live/' + encodeURIComponent(dir)});
    });
    return out;
  }
  function skipDest(row){
    if (row._skip === 'head') return {label: row.title, inplace: true};
    if (row._skip === 'all') return {label: '코드 화면 ' + row.refs.length + '곳 동시 검색', href: row.href};
    if (row._skip === 'wt') return {label: '워크트리 화면 ' + row.dir, href: row.href};
    return {label: '코드 화면 ' + row.title + ' 검색', href: row.href};      // 한 곳짜리 — 9절에 없는 자리, 계획이 정한 글
  }
  /* 0건(B37) — 안 본 곳이 있으면 「찾은 곳에는 없다」 와 찾은 곳·안 본 곳 수, 채운 단추는 첫 「모두에서 찾기」 와 같은 곳.
     안 본 곳이 없으면 null(부르는 쪽이 지금 「맞는 것이 없다」 를 그린다). 안 본 곳이 워크트리·아직 못 모은 곳뿐이면 단추 없이
     접힌 행의 둘째 칸 글을 항목으로. 브랜치 칸이 다 찾지 못했으면(처음 모으는 중·마감 넘김·찾기 실패) 「없다」 머리·항목을 쓰지 않는다.
     zi = zeroInfo 결과 — 그 까닭(다른 종류·사본·이름 색인)은 항목 뒤에, 그 단추는 채우지 않은 단추로 뒤에 붙인다(결정 21).
     채운 단추는 하나 — `act` 가 있으면 그것, 없으면 `acts` 의 첫째(`primary`) */
  function branchZero(info, q, o, zi){
    if (!info || !info.skip) return null;
    var s = info.searched || {}, bo = kinds(info.over, 'branch'), part = partial(info);
    var items = part ? [] : ['develop 과 브랜치 ' + (s.branch || 0) + '곳·워크트리 ' + (s.worktree || 0) + '곳의 변경분에 없다'];
    var act = null;
    if (bo.length){
      items.push('큰 브랜치 ' + bo.length + '곳은 이 창이 찾지 않았다 — 코드 화면에서 한 번에 찾을 수 있다');
      var first = skipRows(info, q, o)[0];
      act = {label: '안 본 ' + first.refs.length + '곳에서 찾기 — 코드 화면', href: first.href};
    } else {
      items.push(skipHead(info).sub);
    }
    var acts = ((zi && zi.acts) || []).map(function(a, i){
      var b = {}; Object.keys(a).forEach(function(k){ b[k] = a[k]; }); b.primary = !act && i === 0; return b;
    });
    var head = !part ? '찾은 곳에는 없다' : partialHead(info);
    return {head: '「' + q + '」 — ' + head, items: items.concat((zi && zi.items) || []), act: act, acts: acts};
  }
  /* 시계 시각 HH:MM(B40 — 「N분 전」 이 아니라 시계 시각) */
  function clockLabel(sec){
    if (sec == null || isNaN(sec)) return '';
    var t = new Date(sec * 1000), p = function(n){ return (n < 10 ? '0' : '') + n; };
    return p(t.getHours()) + ':' + p(t.getMinutes());
  }
  /* 묶음 머리 아래 경고 줄(B39·B40) → null | {state, text, act} */
  function stateLine(info){
    if (!info) return null;
    if (info.state === 'building')
      return {state: 'building', text: '브랜치·워크트리는 이번에 찾지 않았다 — 관제소가 뜬 뒤 변경분을 처음 모으는 중이다(1분 남짓).',
              act: {act: 'retry', label: '다시 찾기'}};
    if (info.state === 'stale')
      return {state: 'stale', act: null,
              text: '브랜치·워크트리 결과는 ' + clockLabel(info.built) + ' 에 모은 것이다 — 그 뒤 모으기가 실패했다. 그 뒤 바뀐 것은 빠졌을 수 있다'};
    return null;
  }
  /* 자리가 여는 곳의 이름(B20) — 브랜치 「코드 화면 <이름> <N>행」, 워크트리 「… 작업 트리 …」, detached 「워크트리 화면 <디렉터리>」 */
  function placeDest(p, line){
    if (p.kind === 'worktree' && !p.ref) return '워크트리 화면 ' + (p.dir || p.label);
    return '코드 화면 ' + p.label + (p.kind === 'worktree' ? ' 작업 트리' : '') + (line ? ' ' + line + '행' : '');
  }
  function rowPath(row){ return String(row.kind === 'file' ? row.loc || '' : row.tail || ''); }
  function placePath(p, path, line){
    return path + (line && !(p.kind === 'worktree' && !p.ref) ? ':' + line : '');
  }
  /* 미리보기 자리 줄(9절) — 「edge · <자리> (<커밋 8자>) · <경로>」, 미커밋 「edge · <워크트리> 작업 트리 · <경로>:<줄>」 */
  function placeWhere(p, path, line){
    var at = p.kind === 'worktree' ? p.label + ' 작업 트리' : p.label + ' (' + String(p.sha || '').slice(0, 8) + ')';
    return 'edge · ' + at + ' · ' + path + (line ? ':' + line : '');
  }
  /* 자리 목록(B21·B42) — 대표가 맨 앞, 자리마다 제 줄 번호와 여는 곳 */
  function placeRows(row){
    var file = row && row.kind === 'file';
    return ((row && row.places) || []).map(function(p){
      return {label: p.label, line: file ? null : p.line, word: placeWord(p), aliases: p.aliases || [], when: p.when,
              href: p.href, kind: p.kind, dir: p.dir || null};
    });
  }

  /* 0건(결정 21, B20) — 실제 원인만. o = {q, tab, inc, copies(사본까지 켠 수, 모르면 null), others({탭: 수}, 모르면
     null), building(이름 색인을 짓는 중), cut(안전 상한에 걸린 기여자), opts(단추가 켜졌나), bad(정규식 오류), unread(정규식을 못
     읽은 기여자)}. 단추는 결과가 있는 곳으로만 — 단추가 켜졌으면 「단추 끄고 찾기」가 첫째다(이슈 #20646). 채운 단추는 첫째 하나(부르는
     쪽이 첫째를 채운다) */
  var OPTS_OFF = {act: 'opts-off', label: '단추 끄고 찾기'};
  function zeroInfo(o){
    /* 잘못 친 정규식 — 같은 식으로는 사본·다른 종류에서도 못 찾으니 재 본 것을 말하지 않는다. 까닭(rg 글)은 위 안내 줄에 있다 */
    if (o.bad) return {head: '「' + o.q + '」 — 정규식을 고쳐야 찾는다', items: [], acts: [OPTS_OFF]};
    var unread = !!(o.unread && o.unread.length);                     // 못 읽은 종류가 있으면 「없다」 로 끊지 않는다
    var cut = !!(o.cut && o.cut.length), all = o.tab === 'all';     // 2분 상한에 걸린 기여자 — 다 못 봤으니 「없다」 로 끊지 않는다
    var head = '「' + o.q + '」 — ' + (cut ? '2분 안에 ' + (all ? '' : TAB_LABEL[o.tab] + '에서 ') + '찾은 것이 없다'
                                          : unread ? (all ? '' : TAB_LABEL[o.tab] + '에서 ') + '찾은 것이 없다'
                                          : (all ? '' : TAB_LABEL[o.tab] + '에는 ') + '맞는 것이 없다');
    var items = cut ? [capLine(o.cut)] : [], acts = o.opts ? [OPTS_OFF] : [];
    if (unread) items.push(waitWords(o.unread) + '에서는 이 정규식을 못 읽는다');
    if (!o.inc && o.copies != null){
      items.push(o.copies ? '스냅샷 사본에는 ' + o.copies + '개 있다' : '스냅샷 사본에도 없다');
      if (o.copies) acts.push({act: 'inc', label: '사본까지 찾기'});
    }
    if (o.tab !== 'all' && o.others){
      var parts = TAB_ORDER.filter(function(t){ return t !== 'all' && t !== o.tab && o.others[t] > 0; });
      items.push(parts.length ? '다른 종류에는 있다: ' + parts.map(function(t){ return TAB_LABEL[t] + ' ' + o.others[t]; }).join(' · ')
                              : '다른 종류에도 없다');
      parts.forEach(function(t){ acts.push({act: 'tab', tab: t, label: TAB_LABEL[t] + '에서 보기 (' + o.others[t] + ')'}); });
    }
    if (o.building) items.push('이름 색인을 짓는 중이다 — 몇 초 뒤에 다시 찾으면 이름이 나온다');
    return {head: head, items: items, acts: acts};
  }

  /* 0층 맞춤(계획 결정 9, UX 결정 33) — 페이지에 실린 화면·열린 이슈·최근·이 화면의 동작을 네트워크 없이 첫 글자부터
     그린다. 등급은 이름 매처와 같은 눈금(0 같음·1 앞머리·3 낱말 머리·4 낱말 속)이고 서버 행이 같은 키로 오면 그
     행이 이긴다(부르는 쪽이 0층 행을 지우고 넣는다). */
  var HEAD_SEP = /[\s_\-.\/:#()·,「」]/;
  function l0grade(title, q){
    var t = normQ(title), n = normQ(q);
    if (!n || !t) return null;
    if (t === n) return 0;
    var i = t.indexOf(n);
    if (i === 0) return 1;
    if (i < 0) return null;
    for (var j = i; j >= 0; j = t.indexOf(n, j + 1)) if (HEAD_SEP.test(t.charAt(j - 1))) return 3;
    return 4;
  }
  function l0span(title, q){
    var t = String(title || ''), i = t.toLowerCase().indexOf(String(q || '').trim().toLowerCase());
    return i < 0 ? [] : [[Array.from(t.slice(0, i)).length, Array.from(t.slice(0, i)).length + Array.from(String(q).trim()).length]];
  }
  function jumpRow(pats, t, base){
    for (var i = 0; i < (pats || []).length; i++){
      var re;
      try { re = new RegExp(pats[i].re, 'i'); } catch (_) { continue; }
      var m = re.exec(t);
      if (m) return {kind: 'jump', key: 'jump:l0', grade: 0, href: (base || '') + /*app*/'/go?q=' + encodeURIComponent(t),
                     title: String(pats[i].name).replace('{0}', m[1] || '').replace('{1}', m[2] || '')};
    }
    var mi = /^#(\d{1,9})$/.exec(t);
    if (mi) return {kind: 'jump', key: 'jump:l0', grade: 0, href: (base || '') + /*app*/'/issues/' + mi[1], title: '#' + mi[1] + ' 열기'};
    return null;
  }
  /* 붙을 PC 한 줄(이슈 #20898 판단 7·28·31·32) — p 는 `places` 의 줄, app 은 관제소 앱 안인가(앱은 원격 데스크톱 링크를 안 넘긴다) */
  function pcRow(p, app){
    var win = p.kind === 'windows';
    return {kind: 'pc', key: 'pc:' + p.name, title: p.name + ' ' + (win ? '원격 데스크톱 ' + (app ? '주소 복사' : '열기') : '터미널 열기'),
            href: win ? '' : /*app*/'/term?pc=' + encodeURIComponent(p.name),
            loc: p.lock ? '이 기기는 허락 전' : [p.label, p.state].filter(Boolean).join(' · '), _pc: p};
  }
  var PC_WORDS = '터미널 원격 데스크톱 붙기 pc rdp ssh terminal';
  /* l0 = /search/layer0 자료, acts = 이 화면의 동작 행(palette.js 가 모은다). tab 이 act 면 동작만. */
  var STATE_WORD = {open: '열림', doing: '진행', hold: '보류', done: '완료'};
  /* scoped — 경로가 켜졌다(이슈 #1720 D4): 경로 없는 0층 행(열린 이슈)과 경로를 서버가 재지 않은 최근 행은 내지 않는다.
     화면·동작 행과 번호 바로 가기는 늘 남는다 */
  function layer0Rows(l0, q, tab, acts, scoped){
    var out = [], t = String(q == null ? '' : q).trim(), pf = prefix(t), text = pf ? unprefix(t) : t;
    if (!t) return out;
    tab = pf ? pf.tab : (tab || 'all');
    function add(row, title){
      var g = l0grade(title, text);
      if (g == null) return;
      row.grade = g; row.gap = 0; row.hl = l0span(row.title, text);
      out.push(row);
      return true;
    }
    if (tab === 'all' && l0){
      var j = jumpRow(l0.jump, t, '');
      if (j) out.push(j);
    }
    if (tab === 'issue'){
      var ji = jumpRow([], t, '');                                   // 이슈 탭은 `#12` 만 — 큐·커밋 번호는 전체 탭 몫이다
      if (ji) out.push(ji);
    }
    if (tab === 'all' || tab === 'act'){
      (acts || []).forEach(function(a){ var r = {}; Object.keys(a).forEach(function(k){ r[k] = a[k]; }); add(r, a.title); });
      ((l0 && l0.screens) || []).forEach(function(s){
        var row = {kind: 'act', key: 'a:' + s.path, title: s.name, href: s.path, loc: s.path, tail: s.group && s.group !== s.name ? s.group : null, _hk: s.key || null};
        /* 바꾼 화면은 공장 이름(alias)으로도 걸린다 — 줄 제목은 내 이름 그대로(이슈 #20485) */
        /* 옛 공장 이름(was)도 같다 — 외운 이름으로 찾는 사람이 있다(이슈 #20838) */
        if (!add(row, s.name) && !(s.alias && add(row, s.alias)) && s.was) add(row, s.was);
      });
    }
    /* 붙을 PC — 이름이 먼저고, 주소와 일의 이름으로도 걸린다 */
    if (tab === 'all' || tab === 'act'){
      var T = window.wdTermOpen, app = !!(T && T.app());
      ((l0 && l0.places) || []).forEach(function(p){
        var row = pcRow(p, app);
        if (!add(row, p.name) && !add(row, row.title) && add(row, [p.label, PC_WORDS].join(' '))) row.grade = 4;
      });
    }
    /* 열린 이슈는 전체 탭에서만 — 이슈 탭은 서버의 한 이슈 한 줄을 기다린다(#20646) */
    if (tab === 'all' && !scoped){
      ((l0 && l0.issues) || []).forEach(function(x){
        add({kind: 'issue', key: 'i:' + x.id, title: x.title, href: /*app*/'/issues/' + x.id, loc: STATE_WORD[x.state] || ''}, x.title);
      });
    }
    var recent = scoped ? [] : (l0 && l0.recent) || [];
    recent.forEach(function(r, i){
      var row = {kind: r.kind, key: r.key, title: r.title, href: r.href, mru: (recent.length - i) / recent.length};
      // 브랜치·워크트리 새 파일(`bf:`, #1722 B28 — palette 가 자리 목록을 단다): 칩·거르기가 서버 행과 같게
      if (Array.isArray(r.places) && r.places.length) row.places = r.places;
      if (!inTab(row, tab)) return;
      add(row, r.title);
    });
    return out;
  }

  /* 같아 보이는 대화 행 가르기(UX 결정 55) — 한 묶음 안에서 제목이 같은 대화·세션 행에 세션 id 앞 8자를 단다.
     id 는 행 키(`session:<sid>`)나 주소 끝 마디(`…/<sid>`, `agent-` 머리 뗌)에서 읽는다. → {키: 8자} */
  function idTag(row){
    var k = String(row.key || ''), h = String(row.href || '').split(/[?#]/)[0];
    var sid = k.indexOf('session:') === 0 ? k.slice(8) : h.slice(h.lastIndexOf('/') + 1);
    return sid.replace(/^agent-/, '').slice(0, 8);
  }
  function dupIdTags(rows){
    var seen = {}, out = {};
    rows.forEach(function(r){ var t = String(r.title || ''); seen[t] = (seen[t] || 0) + 1; });
    rows.forEach(function(r){
      if (classOf(r.kind) !== 'talk' || seen[String(r.title || '')] < 2) return;
      var tag = idTag(r);
      if (tag) out[r.key] = tag;
    });
    return out;
  }

  /* 「찾는 중」 줄의 갈래(이슈 #20646) — 아직 안 온 기여자를 종류 이름으로 말한다. 화면도 어느 기여자를 띄웠는지 알아야
     해서 서버 `searchstream.select` 와 한 벌을 둔다(시험이 견준다) */
  var WAIT_WORD = {jump: '바로 가기', name: '이름', list: '목록', text: '본문', issue: '이슈', doc: '문서', talk: '대화', session: '대화', code: '코드',
                   branch: '브랜치·워크트리', here: '이슈 목록'};
  var TAB_CONTRIB = {issue: ['issue'], file: ['name', 'branch'], name: ['name'], rec: ['name', 'text'], act: ['name', 'list'],
                     body: ['code', 'branch'], talk: ['talk', 'session'], doc: ['name', 'doc']};
  var ALL_CONTRIB = {issue: ['name', 'text'], body: ['text', 'code', 'branch']};      // 전체 탭에서만 다르다 — 이슈와 기록 본문을 이름·본문 색인이 낸다
  var EXACT_TABS = {all: 1, issue: 1, rec: 1, doc: 1, talk: 1};                       // 정확히 「"…"」 가 그 탭에 남는 탭
  var SCOPE_OFF = {issue: 1, rec: 1, talk: 1, doc: 1, text: 1, session: 1};     // 경로가 켜지면 안 찾는 탭과 기여자
  /* o = {q, tab(접두를 반영한 탭), drop(끈 거르기 열쇠), scope(경로가 켜졌나), team, opts(단추가 켜졌나), here(창을 연 목록도 찾게 했나)} → 기여자 이름 */
  function expected(o){
    var pf = prefix(o.q), anno = !!pf && pf.tab === 'all', drop = o.drop || [], scope = !!o.scope && o.tab !== 'act';
    var num = /^\s*#\d/.test(o.q);                      // `#12` 는 접두 칩이 없지만 서버는 코드 이름만 본다
    var tabs = anno ? ['name', 'body'] : num ? ['name'] : TAB_ORDER.slice(1), out = [], all = o.tab === 'all';
    if (pf && pf.exact) tabs = tabs.filter(function(t){ return t === 'body' || EXACT_TABS[t]; });
    if (!all) tabs = tabs.indexOf(o.tab) >= 0 ? [o.tab] : [];
    /* 동작·화면 목록은 메뉴를 고르는 줄이라 단추가 닿지 않는다 — 서버 `eff_tabs` 처럼 갈래째 뺀다 */
    if (o.opts && o.tab !== 'act') tabs = tabs.filter(function(t){ return t !== 'act'; });
    tabs.forEach(function(t){
      if ((all && drop.indexOf(t) >= 0) || (scope && SCOPE_OFF[t])) return;
      ((all && ALL_CONTRIB[t]) || TAB_CONTRIB[t] || []).forEach(function(c){ if (out.indexOf(c) < 0) out.push(c); });
    });
    if (all || o.tab === 'issue') out.push('jump');
    if (o.here && (o.tab === 'page' || (all && !scope))) out.push('here');      // 이슈에는 경로가 없다
    return out.filter(function(c){
      return !((c === 'text' && anno) || (c === 'name' && pf && pf.exact) || (scope && SCOPE_OFF[c]) ||
               (c === 'branch' && (o.team || drop.indexOf('branch') >= 0)));
    });
  }
  function waitWords(cs){
    var words = [];
    (cs || []).forEach(function(c){ var w = WAIT_WORD[c]; if (w && words.indexOf(w) < 0) words.push(w); });
    return words.join(', ');
  }
  function notAll(s){                                                // 「 — 본문, 대화는 다 못 봤다」
    var last = s.charCodeAt(s.length - 1) - 0xAC00;
    return s ? ' — ' + s + (last >= 0 && last % 28 ? '은' : '는') + ' 다 못 봤다' : '';
  }
  /* 안전 상한(2분, 서버 `searchstream.STOP_ERROR`)에 걸린 조각인가 · 그 글 */
  function capHit(e){ return /(^| · )2분까지만 찾았다/.test(e || ''); }
  function capLine(cs){ return '2분까지만 찾았다' + notAll(waitWords(cs)); }
  /* o = {sec, left(기여자 이름), stopped} → 줄의 글 */
  function waitLine(o){
    var s = waitWords(o.left);
    if (!o.stopped) return '찾는 중 ' + o.sec + '초' + (s ? ' — ' + s : '');
    return o.sec + '초에서 그만 찾았다' + notAll(s);
  }

  window._srch = {PIN: PIN, HERE_BAND: HERE_BAND, CAP_ALL: CAP_ALL, LIST_ALL_MIN: LIST_ALL_MIN, LIST_NAMES: LIST_NAMES, isSeeAll: isSeeAll, DOC_ALL: DOC_ALL, CAP_BOTTOM: CAP_BOTTOM, CAP_TAB: CAP_TAB, CAP_GROUP: CAP_GROUP, folderTail: folderTail,
                  normQ: normQ, pickedCounts: pickedCounts, promoted: promoted, qshape: qshape, classOf: classOf,
                  DOC_GROUPS: DOC_GROUPS, kindOrder: kindOrder,
                  rankKey: rankKey, cmpKey: cmpKey, ndjson: ndjson, bandOf: bandOf, tabOf: tabOf, inTab: inTab, tabCounts: tabCounts, EXACT_TABS: EXACT_TABS,
                  newView: newView, addChunk: addChunk, layout: layout, pinTop: pinTop, expand: expand, codeNote: codeNote,
                  splitErr: splitErr, OPTS_OFF: OPTS_OFF, noBad: noBad, regexErrors: regexErrors, cutTitle: cutTitle, CUT_NOTICE: CUT_NOTICE, WAIT_WORD: WAIT_WORD, expected: expected, waitLine: waitLine, capHit: capHit, capLine: capLine,
                  pathInfo: pathInfo, pathZero: pathZero, pathError: pathError, pathNotice: pathNotice, pathOffTab: pathOffTab,
                  hlUtf16: hlUtf16, timeLabel: timeLabel,
                  TAB_LABEL: TAB_LABEL, TAB_ORDER: TAB_ORDER, prefix: prefix, unprefix: unprefix, keyAct: keyAct, talkDest: talkDest, jumpKey: jumpKey, shiftShift: shiftShift,
                  kindWord: kindWord, kindIcon: kindIcon, dest: dest, say: say, zeroInfo: zeroInfo, l0grade: l0grade,
                  layer0Rows: layer0Rows, pcRow: pcRow, pcExact: pcExact, jumpRow: jumpRow, dupIdTags: dupIdTags,
                  chipLabel: chipLabel, placeWord: placeWord, branchInfo: branchInfo, groupHead: groupHead, skipHead: skipHead,
                  skipRows: skipRows, branchZero: branchZero, stateLine: stateLine, clockLabel: clockLabel, branchNote: branchNote,
                  placeDest: placeDest, placeWhere: placeWhere, placeRows: placeRows};
})(window);
