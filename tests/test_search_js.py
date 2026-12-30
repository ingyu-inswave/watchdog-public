"""web/search.js 의 DOM 없는 순수 부분(이슈 #1409 T10 — 계획 결정 4·6·13, UX 결정 4·5·6·12·16·63, B1·B6·B7).

node 위에서 스크립트 원문을 그대로 돌린다(`tests/test_decide_js.py` 와 같은 방식 — 원문을 함수로 감싸 가짜 `window`
에 심는다). 순위 열쇠는 파이썬(`searchrank.key`, T5)과 같은 고정 표 `tests/fixtures/search_rank_cases.json` 으로 맞춘다.
고른 항목(`promoted`)·정규화(`normQ`)는 이미 있는 파이썬 `searchrecent` 와 같은 입력으로 대 본다. node 가 없으면 건너뛴다."""
import json
import os
import shutil
import subprocess

import pytest

import search
import searchq
import searchrecent
import searchstream
import ui

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(HERE, "tests", "fixtures", "search_rank_cases.json")


def _node(body, data=None):
    """`S` = window._srch, `D` = data 로 `body` 를 돌리고 마지막 줄 JSON 을 돌려준다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — search.js 검사를 건너뛴다")
    js = ("var W = {}; (new Function('window', %s))(W); var S = W._srch; var D = %s;\n%s"
          % (json.dumps(ui.SEARCH_JS), json.dumps(data), body))
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30,
                       env={**os.environ, "TZ": "Asia/Seoul"})
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _fixture():
    with open(FIXTURE, encoding="utf-8") as f:
        return json.load(f)


def test_search_js_has_no_dom_or_network_in_the_pure_part():
    """이 Task 의 몫은 순수 함수다 — 원문에 DOM·네트워크·저장소 손잡이가 없다(T11 이 그 층을 더한다)."""
    for needle in ("document.", "fetch(", "XMLHttpRequest", "localStorage", "sessionStorage", "sendBeacon"):
        assert needle not in ui.SEARCH_JS, needle


# ── 순위 열쇠(결정 6·12, 고정 표) ───────────────────────────────────────────────

def test_rank_key_matches_python_fixture():
    cases = _fixture()["cases"]
    rules = {c["rule"].split()[0] for c in cases}
    assert {f"12-{n}" for n in range(1, 11)} <= rules            # 결정 12 ①~⑩ 각각 한 쌍 이상
    got = _node("""
      var out = D.map(function(c){
        var pk = S.promoted(c.picks || [], c.q), qs = S.qshape(c.q);
        var rows = c.rows.slice().sort(function(a, b){ return S.cmpKey(S.rankKey(a, qs, pk), S.rankKey(b, qs, pk)); });
        return {name: c.name, got: rows.map(function(r){ return r.key; })};
      });
      console.log(JSON.stringify(out));""", cases)
    assert [g["got"] for g in got] == [c["want"] for c in cases], [
        (g["name"], g["got"], c["want"]) for g, c in zip(got, cases) if g["got"] != c["want"]]


def test_promoted_and_counts_match_searchrecent():
    """고른 항목 규칙은 파이썬 `searchrecent.promoted`·`picked_counts` 와 한 벌이다(결정 이력 9 — 창은 사본에 같은 규칙을
    적용한다). 정규화(`norm_q`)도 같다 — 호환 자모를 남긴 NFKC, 소문자, 공백 하나."""
    snap = [
        {"q": "합격선", "key": "m:58", "kind": "meeting", "title": "t", "href": "/m", "sids": ["a", "b", "c"], "last": 30.0},
        {"q": "합격선 정리", "key": "i:7", "kind": "issue", "title": "t", "href": "/i", "sids": ["d"], "last": 20.0},
        {"q": "team-slot-deploy", "key": "i:672", "kind": "issue", "title": "t", "href": "/i",
         "sids": ["x", "y"], "last": 5.0},
        {"q": "team-", "key": "i:672", "kind": "issue", "title": "t", "href": "/i", "sids": ["z"], "last": 1.0},
        {"q": "ㅎㄱ선", "key": "i:9", "kind": "issue", "title": "t", "href": "/i", "sids": ["p", "q", "r"], "last": 2.0},
        {"q": "ab", "key": "k:1", "kind": "file", "title": "t", "href": "/k", "sids": ["1", "2", "3"], "last": 9.0},
        {"q": "ab", "key": "k:0", "kind": "file", "title": "t", "href": "/k", "sids": ["4", "5", "6"], "last": 9.0},
    ]
    qs = ["합격", "합격선", "합격선 정", "  합격선  ", "합", "team", "TEAM-", "team-slot", "ㅎㄱ", "ＡＢ", "a", "ab", "",
          "Ａb c", "x"]
    got = _node("""
      console.log(JSON.stringify(D.qs.map(function(q){
        return [S.normQ(q), S.promoted(D.snap, q), S.pickedCounts(D.snap, q)];
      })));""", {"snap": snap, "qs": qs})
    want = [[searchrecent.norm_q(q), searchrecent.promoted(snap, q), searchrecent.picked_counts(snap, q)] for q in qs]
    assert got == want
    picked = [w[1] for w in want]
    assert "m:58" in picked and "i:672" in picked and None in picked      # 대비 — 서는 것과 안 서는 것이 다 있다


# ── B6 위쪽 행 고정 · 결정 5·16 맨 아래 묶음 ─────────────────────────────────────

_RUN_STEPS = """
  function run(c){
    var st = S.newView({q: c.q, gen: c.gen, picks: c.picks || []}), out = [];
    c.steps.forEach(function(s){
      S.addChunk(st, s.chunk);
      var lay = S.layout(st);
      if (s.shown) S.pinTop(st, lay);
      out.push({top: lay.top.map(function(r){ return r.key; }),
                bottom: lay.body.concat(lay.talk).map(function(r){ return r.key; })});
    });
    return out;
  }
"""


def test_top_three_pinned_against_late_chunks():
    """9.3 위쪽 행 고정 — 첫 그림 뒤 늦은 text·talk·code 조각은 상위 3을 안 바꾸고, 정확 일치 행만 맨 앞 묶음에
    들어간다(B6). 정확 일치가 끼어 들어도 이미 고정한 행은 고정된 채다. 첫 그림 전에는 아무것도 고정하지 않는다."""
    cases = _fixture()["pin_cases"]
    got = _node(_RUN_STEPS + "console.log(JSON.stringify(D.map(run)));", cases)
    want = [[{"top": s["top"], "bottom": s["bottom"]} for s in c["steps"]] for c in cases]
    assert got == want


def test_body_and_talk_only_at_bottom():
    """본문(text 의 본문 등급·code)과 대화(talk·session)는 아무리 좋은 등급·mru 여도 위쪽 목록 밑의 제 묶음에만 선다
    (결정 5·16). 본문 묶음이 대화 묶음보다 위다. 같은 키가 먼저 위쪽으로 왔으면 위쪽에 남는다(결정 4 접기)."""
    got = _node("""
      var st = S.newView({q: 'abc', gen: 3});
      S.addChunk(st, {contrib: 'talk', gen: 3, items: [{key: 't:1', kind: 'talk', title: 'abc', grade: 0, mru: 99}]});
      S.addChunk(st, {contrib: 'session', gen: 3, items: [{key: 'session:s', kind: 'session', title: 'abc', grade: 0}]});
      S.addChunk(st, {contrib: 'code', gen: 3, items: [{key: 'c:1', kind: 'code', title: 'abc', grade: 0, mru: 50}]});
      S.addChunk(st, {contrib: 'text', gen: 3, items: [
        {key: 'i:1', kind: 'issue', title: 'x abc', grade: 1},
        {key: 'i:2', kind: 'issue', title: 'body', grade: 2, mru: 70}]});
      S.addChunk(st, {contrib: 'name', gen: 3, items: [{key: 'f:z', kind: 'file', title: 'zabc', grade: 4}]});
      S.addChunk(st, {contrib: 'name', gen: 3, items: [{key: 'i:3', kind: 'issue', title: 'abc 3', grade: 1}]});
      S.addChunk(st, {contrib: 'text', gen: 3, items: [{key: 'i:3', kind: 'issue', title: 'abc 3', grade: 3, loc: '발췌'}]});
      var lay = S.layout(st);
      console.log(JSON.stringify([lay.top, lay.body, lay.talk].map(function(g){
        return g.map(function(r){ return [r.key, S.bandOf(r)]; }); })));""")
    top, body, talk = got
    assert [k for k, _b in top] == ["i:1", "i:3", "f:z"]
    assert {b for _k, b in top} == {"top"}
    assert [k for k, _b in body] == ["c:1", "i:2"] and {b for _k, b in body} == {"body"}
    assert [k for k, _b in talk] == ["t:1", "session:s"] and {b for _k, b in talk} == {"talk"}


# ── 상한·더 보기(결정 6, B7) ──────────────────────────────────────────────────────

def test_caps_and_more():
    got = _node("""
      function mk(tab){
        var st = S.newView({q: 'q', gen: 1, tab: tab}), items = [], body = [], talk = [];
        for (var i = 0; i < 40; i++) items.push({key: 'f:' + (100 + i), kind: 'file', title: 'f' + (100 + i), grade: 1});
        for (var j = 0; j < 8; j++) body.push({key: 'b:' + j, kind: 'issue', title: 'b' + j, grade: 3});
        for (var k = 0; k < 7; k++) talk.push({key: 't:' + k, kind: 'talk', title: 't' + k, grade: 0});
        S.addChunk(st, {contrib: 'name', gen: 1, items: items});
        S.addChunk(st, {contrib: 'text', gen: 1, items: body});
        S.addChunk(st, {contrib: 'talk', gen: 1, items: talk});
        return st;
      }
      function shape(lay){ return [lay.top.length, lay.body.length, lay.talk.length, lay.more]; }
      var all = mk('all'), r = [shape(S.layout(all))];
      S.expand(all, 'top'); r.push(shape(S.layout(all)));
      S.expand(all, 'talk'); r.push(shape(S.layout(all)));
      var one = mk('file'); r.push(shape(S.layout(one)));
      S.expand(one, 'top'); r.push(shape(S.layout(one)));
      var b = mk('body'); r.push(shape(S.layout(b)));
      console.log(JSON.stringify([r, [S.CAP_ALL, S.CAP_BOTTOM, S.CAP_TAB, S.PIN]]));""")
    rows, caps = got
    assert caps == [15, 5, 30, 3]
    assert rows[0] == [15, 5, 5, {"top": 25, "body": 3, "branch": 0, "talk": 2}]       # 전체: 15 + 본문 5 + 대화 5, 나머지는 더 보기
    assert rows[1] == [40, 5, 5, {"top": 0, "body": 3, "branch": 0, "talk": 2}]        # 「N개 더 보기」는 그 묶음을 제자리에 다 편다
    assert rows[2] == [40, 5, 7, {"top": 0, "body": 3, "branch": 0, "talk": 0}]
    assert rows[3] == [30, 0, 0, {"top": 10, "body": 0, "branch": 0, "talk": 0}]       # 단일 탭 30, 그 탭 종류만
    assert rows[4] == [40, 0, 0, {"top": 0, "body": 0, "branch": 0, "talk": 0}]
    assert rows[5] == [0, 0, 0, {"top": 0, "body": 0, "branch": 0, "talk": 0, "code": 0}]   # 본문 탭에 관제소 기록 본문은 없다(#20646)


# ── 조각 합치기(결정 4·34·35) ───────────────────────────────────────────────────

def test_merge_folds_same_key():
    """같은 키는 한 행 — 먼저 온 행을 살리고 나중 행의 칸으로 비어 있는 칸만 채운다. 옛 gen 조각은 버린다. 조각의
    `done`·`error`·`asof`·`note` 는 기여자마다 남는다. 고른 항목은 서버 조각이 없어도 사본의 행으로 선다(threshold 7)."""
    got = _node("""
      var st = S.newView({q: '합격', gen: 2, picks: [
        {q: '합격선', key: 'm:58', kind: 'meeting', title: '합격선 회의', href: '/meetings/58', sids: ['a','b','c'], last: 9}]});
      var a = S.addChunk(st, {contrib: 'name', gen: 2, asof: 'abc', items: [
        {key: 'i:1', kind: 'issue', title: '합격 이슈', hl: [], loc: null, href: '/issues/1', grade: 1, mru: 0}]});
      var b = S.addChunk(st, {contrib: 'text', gen: 2, done: true, note: {kind: 'typo', from: 'a', to: 'b'}, items: [
        {key: 'i:1', kind: 'issue', title: '다른 제목', hl: [[0, 2]], loc: '발췌', href: '/x', grade: 3, mru: 5},
        {key: 'i:2', kind: 'issue', title: '합격 둘째 줄', grade: 1}]});
      var c = S.addChunk(st, {contrib: 'name', gen: 1, items: [{key: 'i:9', kind: 'issue', title: 'old', grade: 0}]});
      var d = S.addChunk(st, {contrib: 'code', gen: 2, error: '색인을 짓는 중', items: []});
      var lay = S.layout(st), one = lay.top.filter(function(r){ return r.key === 'i:1'; })[0];
      console.log(JSON.stringify({acc: [a, b, c, d], keys: lay.top.map(function(r){ return r.key; }),
        one: [one.title, one.hl, one.loc, one.href, one.grade, one.mru],
        contrib: st.contrib, rows: Object.keys(st.rows).length}));""")
    assert got["acc"] == [True, True, False, True]
    assert got["keys"] == ["m:58", "i:1", "i:2"]
    assert got["one"] == ["합격 이슈", [[0, 2]], "발췌", "/issues/1", 1, 0]
    assert got["rows"] == 3
    assert got["contrib"] == {"name": {"done": False, "error": None, "asof": "abc", "note": None},
                              "text": {"done": True, "error": None, "asof": None,
                                       "note": {"kind": "typo", "from": "a", "to": "b"}},
                              "code": {"done": False, "error": "색인을 짓는 중", "asof": None, "note": None}}


def test_ndjson_reader_handles_split_lines():
    """흘려보내기 본문은 조각마다 한 줄(NDJSON)이다. 네트워크 덩어리는 줄 중간에서 끊긴다 — 남은 토막을 다음 덩어리에
    잇고, 빈 줄은 건너뛰고, 깨진 줄은 세기만 한다. 끝(`end`)에 줄바꿈 없는 마지막 줄도 낸다."""
    got = _node("""
      var rd = S.ndjson(), out = [];
      ['{"a":1}\\n{"b"', ':2}\\r\\n\\n{bad}\\n{"c":', '"한글 😀"}\\n{"d":4}'].forEach(function(t){ out.push(rd.push(t)); });
      out.push(rd.end());
      console.log(JSON.stringify({out: out, bad: rd.bad}));""")
    assert got["out"] == [[{"a": 1}], [{"b": 2}], [{"c": "한글 😀"}], [{"d": 4}]]
    assert got["bad"] == 1


# ── 강조 자리·시각 표기 ─────────────────────────────────────────────────────────

def test_hl_code_points_to_utf16():
    """서버 `hl` 은 파이썬 코드 포인트 자리다. JS 문자열은 UTF-16 단위라 이모지(서로게이트 둘) 뒤의 자리가 밀린다 —
    바꾼 자리로 자른 글자가 서버가 뜻한 글자와 같아야 한다(1단계 결정 이력 42)."""
    title = "😀 a😀Cluster 합격선"
    spans = [[2, 3], [4, 11], [12, 15]]
    want = [title[s:e] for s, e in spans]
    got = _node("""
      var t = D.title, u = S.hlUtf16(t, D.spans);
      console.log(JSON.stringify({cut: u.map(function(p){ return t.slice(p[0], p[1]); }), u: u,
        plain: S.hlUtf16('abc', [[0, 2]]), clip: S.hlUtf16('ab', [[1, 9], [5, 6]]), none: S.hlUtf16('ab', null)}));""",
                {"title": title, "spans": spans})
    assert got["cut"] == want
    assert got["u"] == [[3, 4], [6, 13], [14, 17]]
    assert got["plain"] == [[0, 2]]
    assert got["clip"] == [[1, 2]]
    assert got["none"] == []


def test_time_label():
    """결정 63 — 24시간 안은 상대(「7시간 전」), 그 밖은 날짜(「10-26」). 해가 다르면 해까지. 받는 꼴은 epoch 초(최근 기록
    `at`)와 ISO 글자(기록 `when`) 둘. 시각은 지금에서 잰 상대값으로만 만든다(고정 날짜를 박지 않는다)."""
    got = _node("""
      var now = Date.now(), H = 3600, n = now / 1000;
      function iso(sec){ return new Date(sec * 1000).toISOString(); }
      function md(sec){ var d = new Date(sec * 1000);
        return (d.getFullYear() !== new Date(now).getFullYear() ? d.getFullYear() + '-' : '')
          + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
      var old = n - 400 * 86400;
      console.log(JSON.stringify([
        S.timeLabel(n - 20, now), S.timeLabel(n + 30, now), S.timeLabel(n - 5 * 60, now), S.timeLabel(iso(n - 7 * H), now),
        S.timeLabel(n - 23.9 * H, now), [S.timeLabel(n - 25 * H, now), md(n - 25 * H)],
        [S.timeLabel(iso(old), now), md(old)], S.timeLabel(null, now), S.timeLabel('nope', now)]));""")
    assert got[:5] == ["방금", "방금", "5분 전", "7시간 전", "23시간 전"]
    assert got[5][0] == got[5][1]
    assert got[6][0] == got[6][1] and got[6][0].count("-") == 2         # 해가 다르면 해까지
    assert got[7:] == ["", ""]


def test_primary_layout_note_switches_query_shape_like_python():
    """자판 변환이 원 결과를 대신한 조각(`note.primary`)을 받으면 질의 꼴을 바꾼 말로 잰다 — 파이썬
    `searchrank.shape_query`·`rank` 와 같은 순서(이슈 #1409 T5, B13). 원 결과가 있으면(primary 거짓) 친 말 그대로."""
    import searchrank
    rows = [{"key": "f:edge:bin/dev-up", "kind": "file", "title": "dev-up", "grade": 1, "gap": 0, "mru": 0},
            {"key": "i:7", "kind": "issue", "title": "dev 서버 정리", "grade": 1, "gap": 0, "mru": 0},
            {"key": "f:edge:b/dev", "kind": "file", "title": "dev", "grade": 0, "gap": 0, "mru": 0}]
    cases = []
    for primary in (True, False):
        note = {"kind": "layout", "from": "ㅇㄷㅍ", "to": "dev", "primary": primary}
        cases.append({"note": note, "want": [r["key"] for r in searchrank.rank(rows, "ㅇㄷㅍ", note=note)]})
    got = _node("""
      console.log(JSON.stringify(D.cases.map(function(c){
        var st = S.newView({q: 'ㅇㄷㅍ'});
        S.addChunk(st, {contrib: 'name', note: c.note, items: D.rows});
        return S.layout(st).top.map(function(r){ return r.key; });
      })));""", {"cases": cases, "rows": rows})
    assert got == [c["want"] for c in cases]
    assert got[0] != got[1]                       # 대비 — 친 말(한글 꼴)이면 기록이, 바꾼 말(dev)이면 파일이 먼저


# ── 화면 층의 순수 부분(이슈 #1409 T11 — UX 결정 2·14·21·23·29·39·47, B16·B20·B21) ─────────────────────────────

def test_keys_b21():
    """B21·결정 23 — ↑↓ 옮김, Ctrl/Cmd+↑↓ 처음·끝, Enter 열기, Shift+Enter·Ctrl/Cmd+Enter 새 탭, Alt+Enter 경로 복사,
    Tab/Shift+Tab 종류, Esc, Alt+P 미리보기. 한글 조합 중이면 아무것도 안 한다. 그 밖의 글쇠는 입력 칸 몫(null)."""
    got = _node("""
      var E = function(k, o){ var e = {key: k}; Object.keys(o || {}).forEach(function(x){ e[x] = o[x]; }); return e; };
      console.log(JSON.stringify([
        S.keyAct(E('ArrowDown')), S.keyAct(E('ArrowUp')), S.keyAct(E('ArrowDown', {ctrlKey: true})),
        S.keyAct(E('ArrowUp', {metaKey: true})), S.keyAct(E('Enter')), S.keyAct(E('Enter', {shiftKey: true})),
        S.keyAct(E('Enter', {ctrlKey: true})), S.keyAct(E('Enter', {metaKey: true})), S.keyAct(E('Enter', {altKey: true})),
        S.keyAct(E('Tab')), S.keyAct(E('Tab', {shiftKey: true})), S.keyAct(E('Escape')),
        S.keyAct(E('π', {altKey: true, code: 'KeyP'})), S.keyAct(E('Enter', {isComposing: true})), S.keyAct(E('a')),
        S.keyAct(E('p', {code: 'KeyP'})), S.keyAct(E('©', {altKey: true, code: 'KeyG'}))]));""")
    assert got == [{"act": "move", "d": 1}, {"act": "move", "d": -1}, {"act": "last"}, {"act": "first"},
                   {"act": "open"}, {"act": "newtab"}, {"act": "newtab"}, {"act": "newtab"}, {"act": "copy"},
                   {"act": "tab", "d": 1}, {"act": "tab", "d": -1}, {"act": "esc"}, {"act": "preview"},
                   None, None, None, {"act": "filters"}]


def test_shift_shift_detector():
    """결정 2·12절 — 350ms 안에 Shift 를 두 번 떼면 참. 사이에 다른 글쇠가 끼면(수정키로 쓴 Shift 포함) 취소, 한글 조합 중이면
    취소, 간격이 넘으면 첫 번째로 다시 센다."""
    got = _node("""
      function run(seq){
        var d = S.shiftShift(350), out = [];
        seq.forEach(function(s){
          var e = {key: s[1], isComposing: !!s[3]};
          if (s[0] === 'd') d.down(e); else out.push(d.up(e, s[2]));
        });
        return out;
      }
      console.log(JSON.stringify({
        plain: run([['d','Shift'],['u','Shift',1000],['d','Shift'],['u','Shift',1200]]),
        slow: run([['d','Shift'],['u','Shift',1000],['d','Shift'],['u','Shift',1400],['d','Shift'],['u','Shift',1600]]),
        modifier: run([['d','Shift'],['d','A'],['u','Shift',1000],['d','Shift'],['u','Shift',1100]]),
        between: run([['d','Shift'],['u','Shift',1000],['d','a'],['d','Shift'],['u','Shift',1100]]),
        ime: run([['d','Shift'],['u','Shift',1000],['d','Shift'],['u','Shift',1100,true]]),
        triple: run([['d','Shift'],['u','Shift',1000],['d','Shift'],['u','Shift',1100],['d','Shift'],['u','Shift',1200]]),
        afterKey: run([['d','Escape'],['u','Escape',900],['d','Shift'],['u','Shift',1000],['d','Shift'],['u','Shift',1100]]),
        keyBetween: run([['d','Shift'],['u','Shift',1000],['d','Escape'],['u','Escape',1050],['d','Shift'],['u','Shift',1100]]),
        afterModifier: run([['d','Shift'],['d','A'],['u','Shift',1000],['d','Shift'],['u','Shift',1100],['d','Shift'],['u','Shift',1200]])
      }));""")
    assert got["plain"] == [False, True]
    assert got["slow"] == [False, False, True]          # 1000→1400 은 넘음, 1400→1600 은 안
    assert got["modifier"] == [False, False]            # Shift+A 의 Shift 는 첫 번째로 안 센다
    assert got["between"] == [False, False]
    assert got["ime"] == [False, False]
    assert got["triple"] == [False, True, False]        # 켠 뒤 세 번째는 새로 센다
    # 이슈 #2363 — 다른 글쇠 직후의 첫 Shift 도 첫 타로 센다(Esc → Shift → Shift = 뜸), 두 Shift 사이에 끼면 무효
    assert got["afterKey"] == [False, False, True]
    assert got["keyBetween"] == [False, False, False]
    assert got["afterModifier"] == [False, False, True]   # Shift+A 의 Shift 만 버리고 다음 두 번은 산다


def test_prefix_chip():
    """결정 29 — 접두를 치면 칩이 서고 그 탭이 켜진다. `#`+숫자는 이슈 번호(칩 없음), `#`+글자는 코드 이름."""
    got = _node("""console.log(JSON.stringify(['#Foo', '#12', '@main', '?합격', '~대화', '/src/A', '>머지', '"정확"', 'plain', '"',
      '@Scheduled', '@ Scheduled:12', '@Scheduled(x', '@Schéduled']
      .map(function(q){ var p = S.prefix(q); return p && p.tab; })));""")
    # 대문자 `@` 꼴은 전체 탭(이슈 #1435 D5) — 이름 탭이면 서버가 코드 본문을 교집합에서 뺀다. 판정은 `searchq._ANNOTATION` 과 짝
    assert got == ["name", None, "name", "rec", "talk", "file", "act", "body", None, None, "all", "all", "name", "name"]


def test_dest_and_say():
    """결정 39·47 — Enter 가 여는 곳과 그 이름. 옛 색인 행은 그 기준의 줄을 열고 「develop 에서 열기」를 덧붙인다, 밖 자리
    이진 파일은 받는다, 붙여 넣은 주소는 새 탭이다."""
    got = _node("""
      var rows = [
        {kind: 'type', key: 's:edge:src/A.java:65:A', href: '/code/edge/07cf70dc11ab/blob/src/A.java#L65', stale: true},
        {kind: 'file', key: 'f:edge:src/A.java', href: '/code/edge/develop/blob/src/A.java'},
        {kind: 'file', key: 'x:downloads:a.xlsx', title: 'a.xlsx', href: '/f/downloads/a.xlsx', loc: '~/Downloads/a.xlsx'},
        {kind: 'file', key: 'x:documents:n.md', title: 'n.md', href: '/f/documents/n.md'},
        {kind: 'jump', key: 'jump:url:http://x/', href: 'http://x/'},
        {kind: 'issue', key: 'i:12', href: '/issues/12'},
        {kind: 'report', key: 'r:12:3', href: '/issues/12/report/3'},
        {kind: 'act', key: 'a:/merge', title: '머지 큐', href: '/merge'},
        {kind: 'talk', key: 't:1', href: ''},
        {_rq: true, title: '합격선'}];
      console.log(JSON.stringify(rows.map(function(r){ var d = S.dest(r); return [S.say(d), d.path || null, d.alt ? d.alt.href : null]; })));""")
    assert got[0] == ["이 탭에서 코드 화면 07cf70dc 기준 65행 열기", "src/A.java:65", "/code/edge/develop/blob/src/A.java"]
    assert got[1] == ["이 탭에서 코드 화면 열기", "src/A.java", None]
    assert got[2] == ["파일을 받는다", "~/Downloads/a.xlsx", None]
    assert got[3][0] == "이 탭에서 파일 보기 열기"
    assert got[4] == ["새 탭에서 이 주소 열기", "http://x/", None]
    assert [g[0] for g in got[5:]] == ["이 탭에서 이슈 #12 열기", "이 탭에서 리포트 3 열기", "이 탭에서 관제소 머지 큐 화면 열기",
                                       "대화 기록(아직 색인 안 됨)", "「합격선」 다시 찾기"]


def test_zero_info_only_real_causes():
    """결정 21·B20 — 원인은 재 본 것만. 사본까지 켠 수(꺼져 있을 때만), 다른 종류의 수(한 종류 탭일 때만), 이름 색인을 짓는
    중. 단추는 결과가 있는 곳으로만."""
    got = _node("""console.log(JSON.stringify([
      S.zeroInfo({q: 'X', tab: 'all', inc: false, copies: 0, others: null}),
      S.zeroInfo({q: 'X', tab: 'file', inc: false, copies: 3, others: {name: 2, talk: 1, file: 0}}),
      S.zeroInfo({q: 'X', tab: 'name', inc: true, copies: null, others: {}, building: true}),
      S.zeroInfo({q: 'X', tab: 'doc', inc: true, copies: null, others: null, cut: ['doc']})]));""")
    assert got[0] == {"head": "「X」 — 맞는 것이 없다", "items": ["스냅샷 사본에도 없다"], "acts": []}
    assert got[1]["head"] == "「X」 — 파일에는 맞는 것이 없다"
    assert got[1]["items"] == ["스냅샷 사본에는 3개 있다", "다른 종류에는 있다: 코드 이름 2 · 대화 1"]
    assert [a["label"] for a in got[1]["acts"]] == ["사본까지 찾기", "코드 이름에서 보기 (2)", "대화에서 보기 (1)"]
    assert got[2]["items"] == ["다른 종류에도 없다", "이름 색인을 짓는 중이다 — 몇 초 뒤에 다시 찾으면 이름이 나온다"]
    assert got[2]["acts"] == []
    assert got[3] == {"head": "「X」 — 2분 안에 문서에서 찾은 것이 없다", "items": ["2분까지만 찾았다 — 문서는 다 못 봤다"], "acts": []}   # 다 못 봤으니 「없다」 로 끊지 않는다


def test_layer0_rows_first_paint():
    """B16·결정 33 — 0층 자료(화면·열린 이슈·최근·번호 문법)로 첫 글자부터 그린다. 행 키는 서버 이름 색인과 같은 꼴
    (`a:경로`·`i:번호`)이라 서버 행이 오면 같은 키로 접힌다. 「동작」 탭은 동작만, 접두는 그 탭으로."""
    data = {"screens": [{"path": "/merge", "name": "머지 큐", "group": "작업", "key": "q"},
                        {"path": "/issues", "name": "이슈", "group": "작업", "key": "i"}],
            "issues": [{"id": 7, "title": "머지 큐 고치기", "state": "doing"}],
            "recent": [{"key": "f:edge:src/MergeQueue.java", "kind": "file", "title": "MergeQueue.java",
                        "href": "/code/edge/develop/blob/src/MergeQueue.java"}],
            "jump": [{"re": "^(?:q|큐)\\s*(\\d+)$", "name": "큐 {0} 열기"}, {"re": "(", "name": "깨진"}]}
    got = _node("""
      var acts = [{kind: 'act', key: 'p:/x\\n머지 승인', title: '머지 승인', _grp: '이 화면'}];
      function keys(rows){ return rows.map(function(r){ return [r.key, r.grade]; }); }
      console.log(JSON.stringify({
        all: keys(S.layer0Rows(D, '머지', 'all', acts)),
        act: keys(S.layer0Rows(D, '머지', 'act', acts)),
        rec: keys(S.layer0Rows(D, '?머지', 'all', acts)),
        iss: keys(S.layer0Rows(D, '머지', 'issue', acts)),
        issNum: S.layer0Rows(D, '#7', 'issue', []).map(function(r){ return [r.key, r.href]; }),
        issMerge: keys(S.layer0Rows(D, 'q12', 'issue', [])),
        jump: S.layer0Rows(D, 'q12', 'all', []).map(function(r){ return [r.key, r.title, r.href]; }),
        issue: S.layer0Rows(D, '#7', 'all', []).map(function(r){ return r.href; }),
        merge: keys(S.layer0Rows(D, 'merge', 'all', [])),
        empty: S.layer0Rows(D, '  ', 'all', acts).length}));""", data)
    assert got["all"] == [["p:/x\n머지 승인", 1], ["a:/merge", 1], ["i:7", 1]]
    assert got["act"] == [["p:/x\n머지 승인", 1], ["a:/merge", 1]]
    assert got["rec"] == []                                        # 열린 이슈는 전체 탭에서만 — 이슈 탭은 서버 한 줄이 선다
    assert got["iss"] == [] and got["issMerge"] == [] and got["issNum"] == [["jump:l0", "/issues/7"]]
    assert got["jump"] == [["jump:l0", "큐 12 열기", "/go?q=q12"]]
    assert got["issue"] == ["/issues/7"]
    assert got["merge"] == [["f:edge:src/MergeQueue.java", 1]]
    assert got["empty"] == 0


def test_search_js_pure_part_still_has_no_dom():
    """화면 층은 `web/searchwin.js` 다 — search.js 는 T11 뒤에도 DOM·네트워크·저장소 손잡이가 없다(node 로 도는 몫)."""
    for needle in ("document.", "fetch(", "localStorage", "sessionStorage", "sendBeacon"):
        assert needle not in ui.SEARCH_JS, needle


def test_same_title_talk_rows_get_8_char_id():
    """UX 결정 55 — 제목이 같은 대화·세션 행에 세션 id 앞 8자를 단다(열어 보지 않고 고른다). 제목이 하나뿐인 행·대화가
    아닌 행은 달지 않는다. id 는 `session:<sid>` 키나 주소 끝 마디에서 읽고 `agent-` 머리는 뗀다."""
    rows = [{"kind": "session", "key": "session:3ab3087a-1c33-45c7", "title": "검색 판", "href": "/ai/s/claude-code/3ab3087a-1c33-45c7"},
            {"kind": "talk", "key": "t:9", "title": "검색 판", "href": "/ai/s/claude-code/agent-abe4f702cadaeac12?q=x"},
            {"kind": "talk", "key": "t:10", "title": "홀로 제목", "href": "/ai/s/claude-code/ffff0000aaaa"},
            {"kind": "issue", "key": "i:1", "title": "검색 판", "href": "/issues/1"}]
    got = _node("console.log(JSON.stringify(S.dupIdTags(D)));", rows)
    assert got == {"session:3ab3087a-1c33-45c7": "3ab3087a", "t:9": "abe4f702"}
    with open(os.path.join(HERE, "web", "searchwin.js"), encoding="utf-8") as f:
        win = f.read()
    assert "S.dupIdTags(rows)" in win and "r._id8" in win


def test_alt_keys_follow_intellij_mnemonics():
    """이슈 #1449 — 창 안 Alt 키는 IntelliJ 라벨 니모닉과 같다(물리 키로 읽는다: 맥 Option·한글 자판). Alt+↑·↓ 는 검색어
    기록이고, 맨 ↑·↓ 와 Ctrl+↑·↓ 는 종전 그대로 이동이다(반대 상태)."""
    got = _node("""
    function k(o){ return S.keyAct(Object.assign({key: '', code: '', altKey: false, ctrlKey: false, metaKey: false, shiftKey: false}, o)); }
    console.log(JSON.stringify([
      k({altKey: true, code: 'KeyC', key: 'ç'}), k({altKey: true, code: 'KeyW', key: 'ㅈ'}), k({altKey: true, code: 'KeyX'}),
      k({altKey: true, code: 'KeyK'}), k({altKey: true, code: 'KeyN'}), k({altKey: true, code: 'KeyP'}),
      k({altKey: true, key: 'ArrowUp'}), k({altKey: true, key: 'ArrowDown'}),
      k({key: 'ArrowUp'}), k({ctrlKey: true, key: 'ArrowDown'}), k({code: 'KeyC', key: 'c'}),
      k({altKey: true, ctrlKey: true, code: 'KeyC'}), k({altKey: true, key: 'ArrowUp', isComposing: true})
    ]));""")
    assert got == [{"act": "opt", "o": "c"}, {"act": "opt", "o": "w"}, {"act": "opt", "o": "re"},
                   {"act": "path"}, {"act": "inc"}, {"act": "preview"},
                   {"act": "hist", "d": 1}, {"act": "hist", "d": -1},
                   {"act": "move", "d": -1}, {"act": "last"}, None, None, None]


def test_jump_keys_open_the_intellij_kinds():
    """이슈 #1449 — Ctrl+N 클래스(코드 이름 탭 타입만)·Ctrl+Shift+N 파일·Ctrl+Alt+Shift+N 심볼(코드 이름 전체)·Ctrl+Shift+A
    동작. Ctrl 없는 N·Ctrl+A(전체 선택)·Ctrl+K(팔레트 몫)는 잡지 않는다."""
    got = _node("""
    function j(o){ return S.jumpKey(Object.assign({key: '', code: '', altKey: false, ctrlKey: false, metaKey: false, shiftKey: false}, o)); }
    console.log(JSON.stringify([
      j({ctrlKey: true, code: 'KeyN'}), j({ctrlKey: true, shiftKey: true, code: 'KeyN'}),
      j({ctrlKey: true, altKey: true, shiftKey: true, code: 'KeyN'}), j({ctrlKey: true, shiftKey: true, code: 'KeyA'}),
      j({metaKey: true, code: 'KeyN'}),
      j({code: 'KeyN'}), j({ctrlKey: true, code: 'KeyA'}), j({ctrlKey: true, code: 'KeyK'}), j({ctrlKey: true, altKey: true, code: 'KeyN'})
    ]));""")
    assert got == [{"id": "class", "tab": "name", "only": "type"}, {"id": "file", "tab": "file"},
                   {"id": "symbol", "tab": "name"}, {"id": "act", "tab": "act"},
                   {"id": "class", "tab": "name", "only": "type"},
                   None, None, None, None]


def test_window_filter_keys_match_server_drop_keys():
    """거르기 칸 열쇠는 서버 `searchstream.DROP_KEYS` 와 같아야 한다 — 다르면 칸을 눌러도 서버가 모르는 열쇠라 안 걸러진다
    (옛 기록 탭 칸 「결정·회의록·메모」 가 그랬다)."""
    import re
    import searchstream
    src = ui.SEARCHWIN_JS
    body = src[src.index("var FILT = {"):src.index("};", src.index("var FILT = {"))]
    for tab, keys in searchstream.DROP_KEYS.items():
        m = re.search(r"\b%s: \[(.*?)\]\]" % tab, body)
        assert m, tab
        got = [k.replace("all:", "") for k in re.findall(r"\['([^']+)'", m.group(1) + "]")]
        assert tuple(got) == keys, (tab, got)


def _win_methods(names):
    """searchwin.js 의 `P.<이름> = function…` 원문과 FILT·repoOf·filtRows·isTeam·stayExact·docNote 를 잘라 DOM 없이 돌린다(창 거르기
    판정만). `TEAM` 을 참으로 두면 팀 콘솔(`<html class="team">`)이다(이슈 #1722)."""
    src = ui.SEARCHWIN_JS
    def cut(start):
        i = src.index(start)
        return src[i:src.index("\n  };\n", i) + 5]
    def fn(start):
        i = src.index(start)
        return src[i:src.index("\n  }\n", i) + 4]
    parts = [fn("  function repoOf(key){"), cut("  var FILT = {"), fn("  function filtRows(tab, note){"),
             src[src.index("  function isTeam(){"):src.index("\n", src.index("  function isTeam(){"))],
             src[src.index("  function stayExact("):src.index("\n", src.index("  function stayExact("))]]
    parts += [cut("  P.%s = function" % n) for n in ["docNote"] + [x for x in names if x != "docNote"]]
    return ("var P = {}, SAVED = [], TEAM = false; function ls(k, v){ SAVED.push(JSON.parse(JSON.stringify(v))); }\n"
            "var document = {documentElement: {classList: {contains: function(c){ return c === 'team' && TEAM; }}}};\n"
            + "\n".join(parts))


def test_local_rows_obey_filters_and_jump_override_stays_out_of_memory():
    """이슈 #1449 리뷰 — 서버 행은 색인 안에서 걸러져 오지만 0층(동작·L0 이슈·최근 연 것)과 고른 행은 화면이 거른다(반대 상태:
    끄지 않은 종류는 남는다). Ctrl+N 의 「타입만」 은 덧씌운 층이라 다른 칸을 눌러 기억할 때 그 칸만 기억으로 접히고, 탭을 바꾸기 전
    기억(keep)에는 덧씌운 층이 따로 새지 않는다."""
    got = _node(_win_methods(["keep", "filtNow", "dropKeys", "passes", "setFilt"]) + """
    function mk(tab, filt, over){ var o = Object.create(P); o.st = {tab: tab, q: 'x', filt: filt, over: over || {}, bo: {}}; o.effTab = function(){ return this.st.tab; }; o.kick = function(){}; return o; }
    var rec = mk('rec', {report: false}), all = mk('all', {'all:act': false, 'all:issue': false}), file = mk('file', {edge: false}), name = mk('name', {}, {method: false, func: false});
    var out = [rec.passes({kind: 'report', key: 'r:1'}), rec.passes({kind: 'project', key: 'pj:1'}), rec.passes({kind: 'plugin:memo', key: 'p:1'}),
               all.passes({kind: 'act', key: 'a:1'}), all.passes({kind: 'issue', key: 'i:2'}), all.passes({kind: 'file', key: 'f:edge:x'}),
               file.passes({kind: 'file', key: 'f:edge:a'}), file.passes({kind: 'file', key: 'f:claude:a'}), file.passes({kind: 'file', key: 'f:watchdog:a'}),
               name.passes({kind: 'method', key: 's:1'}), name.passes({kind: 'type', key: 's:2'}), name.dropKeys('name')];
    name.keep(); out.push(SAVED[SAVED.length - 1].filt);
    name.setFilt('screen', false); out.push(SAVED[SAVED.length - 1].filt, name.st.over);
    var free = mk('rec', {}); out.push(free.passes({kind: 'report', key: 'r:3'}));
    var pre = mk('name', {}, {method: false, func: false}); pre.effTab = function(){ return 'rec'; };
    pre.setFilt('report', false); out.push(SAVED[SAVED.length - 1].filt, pre.st.over);
    console.log(JSON.stringify(out));""")
    assert got == [False, True, True,
                   False, False, True,
                   False, True, True,                        # edge 를 끄면 claude-home·watchdog 파일은 남는다(밖 자리로 접지 않는다)
                   False, True, ["method", "func"],
                   {},
                   {"method": False, "func": False, "screen": False}, {},
                   True,
                   {"report": False}, {"method": False, "func": False}]


# ── 구 행 맨 위(이슈 #1720 ②) · 본문 묶음 머리 코드 안내(①③) ─────────────────────────

_PHRASE_CHUNKS = """
  function chunks(){
    return {
      text: {contrib: 'text', gen: 1, done: true, items: [
        {key: 'i:1720', kind: 'issue', title: '#1720 통합검색', grade: 2, phrase: true},
        {key: 'r:1', kind: 'report', title: '켜진 사이트', grade: 2, phrase: false},
        {key: 'i:9', kind: 'issue', title: '주변기기 공유가 꺼져 있다 이슈', grade: 1, phrase: true},
        {key: 'i:8', kind: 'issue', title: '주변기기 메모', grade: 1, phrase: false}]},
      talk: {contrib: 'talk', gen: 1, done: true, items: [
        {key: 't:1', kind: 'talk', title: '대화', grade: 2, phrase: true},
        {key: 't:2', kind: 'talk', title: '대화 둘', grade: 2, phrase: false}]},
      name: {contrib: 'name', gen: 1, done: true, items: [
        {key: 'f:a', kind: 'file', title: 'a.txt', grade: 4}, {key: 'f:b', kind: 'file', title: 'b.txt', grade: 4},
        {key: 'f:c', kind: 'file', title: 'c.txt', grade: 4}]},
      jump: {contrib: 'jump', gen: 1, done: true, items: [{key: 'jump:x', kind: 'jump', title: '바로'}]},
      code: {contrib: 'code', gen: 1, done: true, items: [
        {key: 'c:Hold.java:97', kind: 'code', title: 'Hold.java:97', phrase: true},
        {key: 'c:Ctl.java:90', kind: 'code', title: 'Ctl.java:90', phrase: true}]}
    };
  }
  function keys(g){ return g.map(function(r){ return r.key; }); }
"""


def test_phrase_rows_lead_the_all_tab_code_records_talk():
    """전체 탭: 구 행은 어느 묶음(본문·대화·위쪽)에서 왔든 위쪽 목록 맨 앞, 바로 가기 다음이다 — 코드 > 기록 > 대화, 그
    안은 열쇠 순. 구가 아닌 행은 제 묶음에 남는다. 본문 탭은 구를 따지지 않는다(코드 줄은 등급이 없어 본문 묶음 끝)."""
    got = _node(_PHRASE_CHUNKS + """
      function run(tab){
        var st = S.newView({q: '주변기기 공유가 꺼져 있다', gen: 1, tab: tab}), c = chunks();
        ['jump', 'name', 'text', 'talk', 'code'].forEach(function(k){ S.addChunk(st, c[k]); });
        var lay = S.layout(st);
        return {top: keys(lay.top), body: keys(lay.body), talk: keys(lay.talk)};
      }
      console.log(JSON.stringify({all: run('all'), body: run('body')}));""")
    assert got["all"]["top"][:6] == ["jump:x", "c:Ctl.java:90", "c:Hold.java:97", "i:9", "i:1720", "t:1"]
    assert got["all"]["top"][6:] == ["i:8", "f:a", "f:b", "f:c"]
    assert got["all"]["body"] == ["r:1"] and got["all"]["talk"] == ["t:2"]
    assert got["body"]["body"] == ["c:Ctl.java:90", "c:Hold.java:97"]       # 관제소 기록 본문은 본문 탭에 안 선다(#20646)


def test_late_code_phrase_rows_cut_into_pinned_head():
    """위쪽 행 고정(B6)과 함께: 첫 그림 뒤 고정한 앞 세 행 앞으로 250ms 에 늦게 온 코드 구 행이 끼어든다(바로 가기 다음).
    고정한 행끼리의 차례는 그대로다. 구가 아닌 늦은 행은 고정 묶음 뒤다."""
    got = _node(_PHRASE_CHUNKS + """
      var st = S.newView({q: '주변기기 공유가 꺼져 있다', gen: 1, tab: 'all'}), c = chunks(), out = [];
      ['jump', 'name', 'text'].forEach(function(k){ S.addChunk(st, c[k]); });
      var lay = S.layout(st); S.pinTop(st, lay); out.push(keys(lay.top).slice(0, 4));
      S.addChunk(st, c.code);
      lay = S.layout(st); S.pinTop(st, lay); out.push(keys(lay.top).slice(0, 6));
      S.addChunk(st, {contrib: 'talk', gen: 1, done: true, items: [{key: 't:9', kind: 'talk', title: '늦은 대화', grade: 0, phrase: true},
                                                                    {key: 't:8', kind: 'talk', title: '구 아닌 대화', grade: 0}]});
      lay = S.layout(st); out.push(keys(lay.top).slice(0, 7)); out.push(keys(lay.talk));
      console.log(JSON.stringify(out));""")
    assert got[0] == ["jump:x", "i:9", "i:1720", "i:8"]
    assert got[1] == ["jump:x", "c:Ctl.java:90", "c:Hold.java:97", "i:9", "i:1720", "i:8"]
    assert got[2] == ["jump:x", "c:Ctl.java:90", "c:Hold.java:97", "i:9", "i:1720", "t:9", "i:8"]
    assert got[3] == ["t:8"]


def test_single_word_query_has_no_phrase_rows_and_keeps_order():
    """한 낱말 질의는 서버가 `phrase` 를 싣지 않는다(null) — 맨 아래 묶음은 종전대로 아래다."""
    got = _node("""
      var st = S.newView({q: 'abc', gen: 1});
      S.addChunk(st, {contrib: 'code', gen: 1, done: true, items: [{key: 'c:1', kind: 'code', title: 'abc', phrase: false}]});
      S.addChunk(st, {contrib: 'text', gen: 1, done: true, items: [{key: 'i:1', kind: 'issue', title: 'abc x', grade: 1, phrase: null}]});
      var lay = S.layout(st);
      console.log(JSON.stringify([lay.top.map(function(r){ return r.key; }), lay.body.map(function(r){ return r.key; })]));""")
    assert got == [["i:1"], ["c:1"]]


def test_code_note_none_loose_strip_and_silences():
    """본문 묶음 머리 안내 — 코드 갈래가 끝나 0줄이고 오류가 없으면 「코드에는 없음」(none), 낱말 줄·뗀 말이면 그 note.
    아직 안 왔거나, 오류(마감·정규식)가 섰거나, 줄이 있으면 말하지 않는다."""
    got = _node("""
      function mk(chs){ var st = S.newView({q: 'a b', gen: 1}); chs.forEach(function(c){ S.addChunk(st, c); }); return S.codeNote(st); }
      var text = {contrib: 'text', gen: 1, done: true, items: [{key: 'i:1', kind: 'issue', title: 'x', grade: 2}]};
      console.log(JSON.stringify([
        mk([text]),
        mk([text, {contrib: 'code', gen: 1, done: true, items: []}]),
        mk([{contrib: 'code', gen: 1, done: true, items: []}]),
        mk([{contrib: 'code', gen: 1, done: true, error: '마감 250ms 초과 — 일부만', items: []}]),
        mk([{contrib: 'code', gen: 1, done: true, items: [{key: 'c:1', kind: 'code', title: 'A:1'}]}]),
        mk([{contrib: 'code', gen: 1, done: true, note: {kind: 'loose', words: ['a', 'b']},
             items: [{key: 'c:1', kind: 'code', title: 'A:1', loose: true}]}]),
        mk([{contrib: 'code', gen: 1, done: true, note: {kind: 'strip', from: 'a b.', to: 'a b'},
             items: [{key: 'c:1', kind: 'code', title: 'A:1', phrase: true}]}])]));""")
    assert got == [None, {"kind": "none"}, {"kind": "none"}, None, None,
                   {"kind": "loose", "words": ["a", "b"]}, {"kind": "strip", "from": "a b.", "to": "a b"}]


# ── 문서 탭(이슈 #2203 Task 7, 문서 설계 6.3·10절, 판단 기록 결정 11·13·15·24·35·39) ─────────────────────

def test_doc_rows_get_their_own_tab_and_body_band():
    """문서 행은 여덟째 탭 「문서」(기록 다음)에 선다. 문서 기여자의 본문 맞음(등급 2 이상)은 전체 탭의 본문 묶음이고, 탭은
    본문 맞음도 문서 탭이다 — 본문 탭에 안 선다. 이름 기여자가 낸 문서 제목 행은 등급과 무관하게 위쪽이다."""
    got = _node("""
      var rows = [{key: 'doc:g.html', kind: 'doc:guide', grade: 1, _c: 'doc'},
                  {key: 'doc:c.md#x', kind: 'doc:canon', grade: 3, _c: 'doc'},
                  {key: 'i:1', kind: 'issue', grade: 1, _c: 'text'},
                  {key: 'doc:o.md', kind: 'doc:ops', grade: 3, _c: 'name'}];
      console.log(JSON.stringify([rows.map(function(r){ return S.tabOf(r); }), rows.map(S.bandOf), S.TAB_ORDER, S.TAB_LABEL.doc]));""")
    tabs, bands, order, label = got
    assert tabs == ["doc", "doc", "issue", "doc"]
    assert bands == ["top", "body", "top", "top"]
    assert order == ["all", "issue", "file", "name", "body", "rec", "doc", "talk", "act"]
    assert order.index("doc") == order.index("rec") + 1 and label == "문서"


def test_all_tab_hides_the_file_row_of_a_shown_doc():
    """결정 13 — 같은 파일이 파일 행으로도 걸리면 전체 탭에는 문서 행 하나만 남는다. 파일 탭에는 파일 행이 그대로다."""
    got = _node("""
      function mk(tab){
        var st = S.newView({q: 'a', gen: 1, tab: tab});
        S.addChunk(st, {contrib: 'name', gen: 1, items: [
          {key: 'f:claude:tools/watchdog/docs/a.md', kind: 'file', title: 'a.md', grade: 1},
          {key: 'f:claude:tools/watchdog/docs/b.md', kind: 'file', title: 'b.md', grade: 1}]});
        S.addChunk(st, {contrib: 'doc', gen: 1, items: [
          {key: 'doc:a.md', kind: 'doc:ops', title: 'A', grade: 1, doc: {src: 'f:claude:tools/watchdog/docs/a.md'}}]});
        return S.layout(st).top.map(function(r){ return r.key; });
      }
      console.log(JSON.stringify([mk('all'), mk('file')]));""")
    assert "f:claude:tools/watchdog/docs/a.md" not in got[0]
    assert {"doc:a.md", "f:claude:tools/watchdog/docs/b.md"} <= set(got[0])
    assert got[1] == ["f:claude:tools/watchdog/docs/a.md", "f:claude:tools/watchdog/docs/b.md"]


def test_all_tab_top_caps_doc_rows_across_contributors():
    """문서 설계 10.3 — 전체 탭 위쪽 목록의 문서 행은 기여자를 합쳐 `DOC_ALL` 줄까지다. 이름 기여자의 문서 제목 행 1 + 문서
    기여자 5 → 위쪽에 문서 5줄, 순위가 가장 낮은 문서 행이 빠진다(문서 탭에서는 그대로 보인다). 같은 문서(같은 키)를 두
    기여자가 내면 한 행이다."""
    got = _node("""
      function mk(tab){
        var st = S.newView({q: '설치', gen: 1, tab: tab}), docs = [], recs = [];
        for (var i = 0; i < 5; i++) docs.push({key: 'doc:m:' + i, kind: 'doc:manual', title: '설치 ' + i, grade: 1});
        docs.push({key: 'doc:a.md', kind: 'doc:ops', title: '설치 A', grade: 1});
        for (var j = 0; j < 12; j++) recs.push({key: 'i:' + j, kind: 'issue', title: '설치 이슈 ' + j, grade: 1});
        S.addChunk(st, {contrib: 'name', gen: 1, items: [
          {key: 'doc:o.md', kind: 'doc:ops', title: '설치형 앱', grade: 1},
          {key: 'doc:a.md', kind: 'doc:ops', title: '설치 A', grade: 1}]});
        S.addChunk(st, {contrib: 'doc', gen: 1, items: docs.slice(0, 5)});
        S.addChunk(st, {contrib: 'doc', gen: 1, items: docs.slice(5)});
        S.addChunk(st, {contrib: 'text', gen: 1, items: recs});
        return S.layout(st);
      }
      var all = mk('all'), doc = mk('doc');
      function keys(rows){ return rows.map(function(r){ return r.key; }); }
      var isDoc = function(r){ return r.kind.indexOf('doc:') === 0; };
      console.log(JSON.stringify([S.DOC_ALL, keys(all.top.filter(isDoc)), all.top.length, keys(doc.top)]));""")
    cap, all_docs, all_n, doc_tab = got
    assert cap == 5
    assert len(all_docs) == 5 and len(set(all_docs)) == 5
    assert all_docs == ["doc:m:0", "doc:m:1", "doc:m:2", "doc:m:3", "doc:m:4"]   # 매뉴얼이 운영 문서보다 앞(결정 14)
    assert all_n == 15                       # 빠진 문서 자리는 이슈가 채운다
    assert sorted(doc_tab) == sorted(["doc:m:%d" % i for i in range(5)] + ["doc:o.md", "doc:a.md"])


def test_doc_tab_children_follow_their_doc_uncapped():
    """결정 24 — 문서 탭에서 제목이 맞은 안내서 문서 행 아래에 그 문서의 절이 모두 선다(온 순서 = 절 순서, `CAP_TAB` 셈 밖,
    본문으로 맞은 절도). 그 밖의 본문 맞음 문서 행은 문서 탭에서도 아래 「본문」 묶음이다(결정 41)."""
    got = _node("""
      var st = S.newView({q: '머지', gen: 1, tab: 'doc'}), items = [];
      items.push({key: 'doc:g.html', kind: 'doc:guide', title: '머지 큐 안내', grade: 1, doc: {of: null}});
      for (var i = 0; i < 40; i++) items.push({key: 'doc:g.html#s' + i, kind: 'doc:guide', title: 'z절 ' + (39 - i), grade: i === 5 ? 3 : 1,
                                                 doc: {of: 'doc:g.html'}});
      items.push({key: 'doc:h.html', kind: 'doc:guide', title: '머지 둘째 안내서', grade: 1, doc: {of: null}});
      items.push({key: 'doc:c.md#q', kind: 'doc:canon', title: '정본 절', grade: 3, doc: {of: null}});
      S.addChunk(st, {contrib: 'doc', gen: 1, items: items});
      var lay = S.layout(st);
      console.log(JSON.stringify([lay.top.map(function(r){ return r.key; }), lay.more.top, lay.body.map(function(r){ return r.key; })]));""")
    top, more, body = got
    assert top[0] == "doc:g.html"
    assert top[1:41] == ["doc:g.html#s%d" % i for i in range(40)]
    assert top[41:] == ["doc:h.html"]
    assert more == 0 and body == ["doc:c.md#q"]


def test_doc_dest_says_where_it_goes():
    """결정 39 — 문서 행 Enter 는 이 탭에서 그 문서(의 그 절)를 연다. 복사 단추 이름은 「주소 복사」, 복사는 주소다."""
    got = _node("""
      var sec = {key: 'doc:g.html#b', kind: 'doc:guide', title: '멈춘 큐', href: '/docs/console/g.html#b',
                 doc: {word: '안내서', title: '머지 큐 안내', of: 'doc:g.html'}};
      var head = {key: 'doc:g.html', kind: 'doc:guide', title: '머지 큐 안내', href: '/docs/console/g.html',
                  doc: {word: '안내서', title: '머지 큐 안내'}};
      var man = {key: 'doc:m:1', kind: 'doc:manual', title: '설치', href: '/docs/edgesquare/a.html#i',
                 doc: {word: '매뉴얼', title: '설치 안내'}};
      var bare = {key: 'doc:x.md', kind: 'doc:ops', title: 'X', href: '/docs/console/x.md'};
      var ds = [sec, head, man, bare].map(function(r){ return S.dest(r); });
      console.log(JSON.stringify([ds.map(S.say), ds[0].copy, ds[0].path, ds[0].href,
                                  [sec, head, man, bare].map(S.kindWord), [sec, head].map(S.kindIcon)]));""")
    says, copy, path, href, words, icons = got
    assert says == ["이 탭에서 안내서 「머지 큐 안내」 의 이 절 열기", "이 탭에서 안내서 「머지 큐 안내」 열기",
                    "이 탭에서 매뉴얼 「설치 안내」 의 이 절 열기", "이 탭에서 문서 「X」 열기"]
    assert copy == "주소 복사" and path == "/docs/console/g.html#b" and href == "/docs/console/g.html#b"
    assert words == ["안내서", "안내서", "매뉴얼", "문서"]
    assert icons == ["menu_book", "menu_book"]


def test_doc_tab_filter_rows_follow_the_chunk_note():
    """결정 35·설계 10.2 2항 — 문서 탭 거르기 칸은 색인에 있는 묶음만(「분류 안 됨」은 그 묶음이 있을 때만) + 매뉴얼 브랜드 칸.
    note 가 아직 없으면 고정 칸. 끈 브랜드는 note 가 오기 전 요청(새 질의의 첫 요청)에도 `x=` 에 실린다."""
    got = _node(_win_methods(["filtNow", "dropKeys", "passes"]) + """
    var note = {kind: 'doc', groups: ['guide', 'canon'], brands: [{key: 'b1', label: 'B1'}]};
    var o = Object.create(P); o.st = {tab: 'doc', q: 'x', filt: {canon: false, 'brand:b1': false}, over: {}, bo: {}};
    o.effTab = function(){ return 'doc'; };
    console.log(JSON.stringify([filtRows('doc', note).map(function(x){ return x[0]; }), filtRows('doc', note)[2][1],
                                filtRows('doc', null).map(function(x){ return x[0]; }), o.dropKeys('doc').sort()]));""")
    keys, label, bare, drop = got
    assert keys == ["guide", "canon", "brand:b1"] and label == "B1"
    assert bare == ["guide", "manual", "ops", "canon", "record", "unsorted"]
    assert drop == ["brand:b1", "canon"]


def test_quoted_query_stays_where_exact_search_works():
    """정확히 「"…"」 는 전체·이슈·기록·문서·대화 탭에서는 그 탭에 남고(거기서 정확히 찾는다), 나머지는 본문 탭을 켠다(#20646)."""
    got = _node(_win_methods(["effTab"]) + """
    function mk(tab, q){ var o = Object.create(P); o.st = {tab: tab, q: q}; return o.effTab(); }
    console.log(JSON.stringify([S.TAB_ORDER.map(function(t){ return mk(t, '"머지"'); }), mk('doc', '?머지'), mk('issue', '?머지'), S.prefix('"머지"').exact]));""")
    assert got == [["all", "issue", "body", "body", "body", "rec", "doc", "talk", "body"], "rec", "rec", True]


# ── 이슈 탭과 다시 나눈 기록·본문 탭(이슈 #20646) ─────────────────────────────────

def test_issue_tab_shows_only_issue_chunk_rows_and_issue_jumps():
    """이슈 탭은 이슈 조각의 행과 이슈로 바로 가기만 선다. 본문 맞음(등급 10 이상)은 아래 묶음이고 그 안은 구 행이 먼저다.
    자주 고른 행이 먼저 서 있어도 이슈 조각의 것으로 갈린다."""
    got = _node("""
      var st = S.newView({q: '메뉴 묶음', gen: 1, tab: 'issue', picks: [
        {q: '메뉴 묶음', key: 'i:5', kind: 'issue', title: '옛 제목', href: '/old', last: 9, days: [1, 2, 3], n: 9}]});
      st.promoted = 'i:5'; st.rows['i:5'] = {key: 'i:5', kind: 'issue', title: '옛 제목', href: '/old', _c: 'picks', _band: 'top'};
      S.addChunk(st, {contrib: 'jump', gen: 1, done: true, items: [
        {key: 'jump:issue:#12', kind: 'jump', title: '#12'}, {key: 'jump:commit:ab', kind: 'jump', title: 'ab'}]});
      S.addChunk(st, {contrib: 'issue', gen: 1, done: true, items: [
        {key: 'i:3', kind: 'issue', title: '제목 맞음', grade: 1},
        {key: 'i:5', kind: 'issue', title: '새 제목', href: '/issues/5', grade: 11, loc: '기록 · 메뉴 묶음'},
        {key: 'i:6', kind: 'issue', title: '느슨', grade: 11}, {key: 'i:7', kind: 'issue', title: '구', grade: 12, phrase: true}]});
      S.addChunk(st, {contrib: 'text', gen: 1, done: true, items: [{key: 'i:9', kind: 'issue', title: '남의 조각', grade: 1}]});
      var lay = S.layout(st), k = function(g){ return g.map(function(r){ return r.key; }); };
      console.log(JSON.stringify([k(lay.top), k(lay.body), st.rows['i:5'].title, st.rows['i:5'].href]));""")
    assert got[0] == ["jump:issue:#12", "i:3"]
    assert got[1][0] == "i:7" and sorted(got[1]) == ["i:5", "i:6", "i:7"]
    assert got[2:] == ["새 제목", "/issues/5"]


def test_record_and_body_tabs_are_split_by_kind():
    """기록 탭은 이슈 아닌 기록(본문 맞음도 여기 아래 묶음), 본문 탭은 코드 줄과 브랜치 줄뿐이다."""
    got = _node("""
      var rows = {issue: ['i:1', 'issue', 'name', 1], log: ['l:1', 'log', 'text', 1], dec: ['d:1', 'decision', 'name', 1], rep: ['r:1', 'report', 'name', 1],
                  repBody: ['r:2', 'report', 'text', 3], memo: ['p:1', 'plugin:memo', 'text', 2], issBody: ['i:2', 'issue', 'text', 3],
                  code: ['c:1', 'code', 'code', null], br: ['b:1', 'branch', 'branch', null], file: ['f:1', 'file', 'name', 1]};
      function mk(tab){
        var st = S.newView({q: 'x', gen: 1, tab: tab});
        Object.keys(rows).forEach(function(n){ var r = rows[n]; S.addChunk(st, {contrib: r[2], gen: 1, done: true, items: [{key: r[0], kind: r[1], title: 'x', grade: r[3]}]}); });
        var lay = S.layout(st), k = function(g){ return g.map(function(r){ return r.key; }).sort(); };
        return [k(lay.top), k(lay.body), k(lay.branch), lay.btext === undefined];
      }
      console.log(JSON.stringify([mk('rec'), mk('body'), mk('issue')]));""")
    assert got == [[["r:1"], ["p:1", "r:2"], [], True], [[], ["c:1"], ["b:1"], True], [[], [], [], True]]


def test_zero_counts_go_to_the_tab_that_shows_the_row():
    """0건의 종류별 수는 눌러서 가면 보이는 탭으로 센다 — 리포트 본문 맞음은 본문이 아니라 기록, 이슈 기록은 이슈(같은 이슈는 한 번)."""
    got = _node("""console.log(JSON.stringify(S.tabCounts([
      {key: 'i:7', kind: 'issue', _c: 'name', grade: 1, href: '/issues/7'}, {key: 'g:91', kind: 'log', _c: 'text', grade: 3, href: '/issues/7#log-91'},
      {key: 'g:92', kind: 'log', _c: 'text', grade: 3, href: '/issues/8#log-92'}, {key: 'r:1', kind: 'report', _c: 'text', grade: 3},
      {key: 'c:1', kind: 'code', _c: 'code'}, {key: 'b:1', kind: 'branch', _c: 'branch'}, {key: 't:1', kind: 'talk', _c: 'talk'},
      {key: 'f:1', kind: 'file', _c: 'name', grade: 1}, {key: 'doc:a', kind: 'doc:ops', _c: 'doc', grade: 3}])));""")
    assert got == {"issue": 2, "rec": 1, "body": 2, "talk": 1, "file": 1, "doc": 1}


# ── 화면 목록 행(이슈 #20485 6-1, 판단 34·72) ─────────────────────────────────────

def _rows_for_burial():
    iss = [{"kind": "issue", "key": f"i:{i}", "title": f"모델 고치기 {i}", "grade": 1, "gap": 0} for i in range(20)]
    lst = [{"kind": "act", "key": f"l:settings:k{i}", "title": f"세션 모델 {i}", "grade": 4, "gap": 0, "src": "settings", "srcn": 5}
           for i in range(5)]
    return iss + lst


_ADD = ("var v = S.newView({q: '고치기', tab: 'all'}); D.forEach(function(r){ "
        "S.addChunk(v, {contrib: r.src ? 'list' : 'name', done: true, items: [r]}); });")


def test_all_tab_keeps_two_list_rows_after_head_and_adds_go_tab_row():
    out = _node(_ADD + "var L = S.layout(v); console.log(JSON.stringify({keys: L.top.map(function(r){ return r.key; }), n: L.top.length}));",
                _rows_for_burial())
    keys = out["keys"]
    listed = [k for k in keys if k.startswith("l:settings:")]
    assert len(listed) >= 2 and keys.index(listed[0]) <= 4
    assert keys[-1] == "gotab:act"


def test_all_tab_guarantee_keeps_pins_count_and_visible_list_rows():
    """고정한 세 줄은 그대로고, 보인 줄 수는 `CAP_ALL` 이며, 이미 보이던 화면 목록 행은 밀려나지 않는다. 펼치면 순위대로 다 나온다."""
    rows = [dict(r, grade=0) if r["key"] == "i:0" else r for r in _rows_for_burial()[:14]]
    rows += [{"kind": "act", "key": "l:keys:a", "title": "고치기 열쇠 가", "grade": 2, "src": "keys", "srcn": 2},
             {"kind": "issue", "key": "i:90", "title": "고치기 끝", "grade": 3},
             {"kind": "act", "key": "l:keys:b", "title": "고치기 열쇠 나", "grade": 4, "src": "keys", "srcn": 2},
             {"kind": "act", "key": "l:keys:all", "title": "단축키 2건 모두 보기", "grade": 9, "src": "keys", "srcn": 2}]
    out = _node(_ADD + """
      var K = function(L){ return L.top.map(function(r){ return r.key; }); };
      var a = S.layout(v); S.pinTop(v, a); var b = S.layout(v); S.expand(v, 'top'); var c = S.layout(v);
      console.log(JSON.stringify({a: K(a), b: K(b), more: b.more.top, c: K(c)}));""", rows)
    assert out["a"] == out["b"] and len(out["a"]) == 15 and out["more"] == 2
    assert out["a"][3] == "l:keys:b" and out["a"][-1] == "l:keys:a"        # 둘 다 보였으니 「동작 탭에서 …」 행이 없다
    assert len(out["c"]) == 17 and "l:keys:all" not in out["c"] and out["c"][-1] == "l:keys:b"


def test_go_tab_row_counts_each_source_once():
    rows = [{"kind": "act", "key": f"l:{s}:{i}", "title": "글자", "grade": 1, "src": s, "srcn": n}
            for s, n in (("settings", 1200), ("keys", 9)) for i in range(2)]
    out = _node(_ADD + "console.log(JSON.stringify(S.layout(v).top.slice(-1)[0]));", rows)
    assert out == {"_gotab": "act", "kind": "act", "key": "gotab:act", "title": "동작 탭에서 1,209건 모두 보기"}


def test_act_tab_groups_by_source_with_heads():
    rows = [{"kind": "act", "key": "a:/settings", "title": "설정", "grade": 1},
            {"kind": "act", "key": "l:keys:x", "title": "글자 크게", "grade": 0, "src": "keys", "srcn": 1},
            {"kind": "act", "key": "l:settings:a", "title": "글자 크기", "grade": 0, "src": "settings", "srcn": 1}]
    out = _node("var v = S.newView({q: '글자', tab: 'act'}); S.addChunk(v, {contrib: 'list', done: true, items: D});"
                "var L = S.layout(v); console.log(JSON.stringify(L.top.map(function(r){ return r.key; })));", rows)
    assert out == ["a:/settings", "head:settings", "l:settings:a", "head:keys", "l:keys:x"]


def test_act_tab_shows_every_source_row_and_see_all_last():
    """원천 행은 서버가 원천마다 이미 잘랐다 — `CAP_TAB` 으로 또 자르면 머리 수와 「모두 보기」 행이 어긋난다."""
    srcs = ("live", "merge", "todos", "batch", "keys", "settings")
    rows = [{"kind": "act", "key": f"l:{s}:{k}", "title": "글자", "grade": 9 if k == "all" else 1, "src": s, "srcn": 1200}
            for s in srcs for k in ("all", *range(8))]
    out = _node("var v = S.newView({q: '글자', tab: 'act'}); S.addChunk(v, {contrib: 'list', done: true, items: D});"
                "console.log(JSON.stringify(S.layout(v).top));", rows)
    assert [r["title"] for r in out if r.get("_head")] == [
        "설정 1,200건", "단축키 1,200건", "배치 1,200건", "할 일 1,200건", "머지 큐 요청 1,200건", "관전 워크트리 1,200건"]
    assert len(out) == 6 * 10 and out[9]["key"] == "l:settings:all" and out[-1]["key"] == "l:live:all"


def test_list_row_icons_dest_and_errors():
    out = _node("""console.log(JSON.stringify({ic: D.map(S.kindIcon), say: D.map(function(r){ return S.say(S.dest(r)); }),
      e: S.splitErr('2분까지만 찾았다 — 일부만 · 색인을 다시 짓는 중 — 방금 켠 화면은 곧 나온다 · 색인을 다시 짓지 못했다 — 12-18 09:05에').warn.length}));""",
                [{"kind": "act", "key": "l:settings:a", "src": "settings", "title": "세션 모델", "href": "/settings?q=a&at=a"},
                 {"kind": "act", "key": "l:keys:x", "src": "keys", "title": "열기", "href": "/keys?q=a&at=x"},
                 {"kind": "act", "key": "l:settings:all", "src": "settings", "title": "설정 9건 모두 보기", "href": "/settings?q=a"},
                 {"kind": "act", "key": "gotab:act", "_gotab": "act", "title": "동작 탭에서 9건 모두 보기"}])
    assert out["ic"] == ["tune", "arrow_right_alt", "filter_list", "filter_list"] and out["e"] == 3
    assert out["say"] == ["이 탭에서 「세션 모델」 자리 열기", "이 탭에서 「열기」 자리 열기", "이 탭에서 필터를 건 화면 열기", "동작 탭에서 보기"]


def test_promoted_list_row_takes_the_new_landing_address():
    """자주 고른 행은 지난 주소로 먼저 선다 — 화면 목록 조각이 오면 지금 친 글의 주소로 바뀐다(판단 31)."""
    picks = [{"q": "모델", "key": "l:settings:a", "kind": "act", "title": "모델", "href": "/settings?q=old&at=a",
              "sids": ["1", "2", "3"], "last": 1}]
    out = _node("""var v = S.newView({q: '모델', tab: 'act', picks: D});
      S.addChunk(v, {contrib: 'list', done: true, items: [{kind: 'act', key: 'l:settings:a', title: '모델', href: '/settings?q=new&at=a', src: 'settings', srcn: 1}]});
      console.log(JSON.stringify(S.layout(v).top.map(function(r){ return [r.key, r.href || null]; })));""", picks)
    assert out == [["head:settings", None], ["l:settings:a", "/settings?q=new&at=a"]]


# ── 끝까지 찾기(이슈 #20646) — 찾는 중 줄 ──────────────────────────────────────

def test_early_chunk_stays_unfinished():
    got = _node("""var st = S.newView({q: 'a', gen: 1});
      S.addChunk(st, {contrib: 'text', gen: 1, done: false, items: []});
      console.log(JSON.stringify(st.contrib.text.done));""")
    assert got is False


def test_wait_line_words():
    """아직 안 온 갈래를 종류 이름으로 — 같은 이름은 한 번, 그만둔 글의 조사는 마지막 낱말의 받침을 따른다."""
    got = _node("""console.log(JSON.stringify([
      S.waitLine({sec: 3, left: ['text', 'talk'], stopped: false}),
      S.waitLine({sec: 3, left: ['text', 'talk'], stopped: true}),
      S.waitLine({sec: 5, left: ['talk', 'session'], stopped: false}),
      S.waitLine({sec: 2, left: ['text', 'code'], stopped: true}),
      S.waitLine({sec: 4, left: [], stopped: false}),
      S.waitLine({sec: 4, left: [], stopped: true}),
      Object.keys(S.WAIT_WORD)]));""")
    assert got[:6] == ["찾는 중 3초 — 본문, 대화", "3초에서 그만 찾았다 — 본문, 대화는 다 못 봤다",
                       "찾는 중 5초 — 대화", "2초에서 그만 찾았다 — 본문, 코드는 다 못 봤다", "찾는 중 4초", "4초에서 그만 찾았다"]
    assert got[6] == ["jump", "name", "list", "text", "issue", "doc", "talk", "session", "code", "branch", "here"]


def test_silent_connection_is_cut_after_twenty_seconds():
    """빈 줄조차 20초 넘게 안 오면 끊긴 것이다 — 요청을 끊고 「연결이 끊겼다」 로 끝낸다. 그 안이면 글만 고치고, 새 질의가 섰거나
    이미 끝났으면 아무것도 안 한다."""
    import re
    silent = re.search(r"\bSILENT_MS = \d+", ui.SEARCHWIN_JS).group(0)
    got = _node(_win_methods(["tick", "waitState"]) + "\nvar " + silent + ";" + """
    Date.now = function(){ return NOW; };
    var NOW = 0;
    function run(now, gen, done, ended){
      var o = Object.create(P), log = []; NOW = now;
      o.gen = 3; o.done = done; o.ended = ended; o.lost = false; o.heard = 1000; o.t0 = 0; o.stopped = null;
      o.ctl = {abort: function(){ log.push('abort'); }}; o.finish = function(g){ this.done = true; log.push('finish ' + g); };
      o.waitDraw = function(){ log.push('draw'); }; o.groupWait = function(){ return ''; };
      o.list = {querySelectorAll: function(){ return []; }};
      o.tick(gen);
      return [log, o.lost, o.lost ? o.waitState() : null];
    }
    console.log(JSON.stringify([run(21000, 3, false), run(21001, 3, false), run(21001, 2, false), run(21001, 3, true), run(21001, 3, false, true)]));""")
    assert got == [[["draw"], False, None],
                   [["abort", "finish 3"], True, {"act": "retry", "text": "연결이 끊겼다 — 온 데까지다"}],
                   [[], False, None], [[], False, None],
                   [["abort", "finish 3"], False, None]]          # 끝 표시가 온 뒤의 조용함은 끊김이 아니다


def test_stop_cap_is_a_warning_and_old_deadline_text_is_gone():
    got = _node("console.log(JSON.stringify(D.map(S.splitErr)));",
                ["2분까지만 찾았다 — 일부만", "마감 250ms 초과 — 일부만"])
    assert got[0]["warn"] == ["2분까지만 찾았다 — 일부만"] and not got[0]["fail"]
    assert not got[1]["warn"]                                   # 서버가 더는 내지 않는 글 — 걷었다


def test_expected_contributors_match_server_select():
    """「찾는 중」 줄의 갈래는 화면이 센다 — 서버 `searchstream.select` 와 갈리면 띄우지도 않은 갈래를 찾는 중이라 말한다."""
    cases = []
    qs = ["abc", '"abc"', "@Scheduled", "@화면", "#12", "#abc", "?abc", "~abc", "/abc", ">abc"]
    tabs = [t for t, _l in search.WINDOW_TABS]
    for q in qs:
        pf_tab = _node("var p = S.prefix(D[0]); console.log(JSON.stringify(p ? p.tab : null));", [q])
        for tab in tabs:
            eff = tab if pf_tab is None or (q.startswith('"') and tab in search.EXACT_TABS | {"all"}) else pf_tab
            drops = [[]] + [[k] for k in searchstream.DROP_KEYS.get(eff, ())]
            if eff == "all":
                drops.append([k for k in searchstream.DROP_KEYS["all"] if k != "body"])
            for drop in drops:
                for scope, opts in ((s, o) for s in (False, True) for o in (False, True)):
                    cases.append({"q": q, "tab": eff, "drop": drop, "scope": scope, "opts": opts})
    got = []
    for n in range(0, len(cases), 300):                  # node 에 인자 글로 넘겨 길이에 끝이 있다
        got += _node("console.log(JSON.stringify(D.map(function(c){ return S.expected(c).sort(); })));", cases[n:n + 300])
    assert len(got) == len(cases)
    for c, js in zip(cases, got):
        py = searchstream.select(searchq.parse(c["q"]), c["tab"], frozenset(c["drop"]), ["x"] if c["scope"] else None, c["opts"])
        assert js == sorted(py), c
    team = _node("console.log(JSON.stringify(S.expected({q: 'abc', tab: 'all', team: true})));")
    assert "branch" not in team and "code" in team


def test_window_replaces_early_chunks_wholesale_and_keeps_pin_and_open():
    """먼저 온 조각은 여러 번 올 수 있다(early → early → final). 뒤 조각이 앞 조각을 통째로 갈음하고(옛 등급·지운 행이 안 남는다),
    고정한 행(`pin`)과 펼친 묶음(`open`)은 그대로다. 끝 조각 전에는 그 기여자를 「왔다」 고 치지 않는다."""
    got = _node(_win_methods(["optsOn", "view", "take", "add", "pending"]) + """
    var FIRST = ['jump', 'name'], ALT_GRADE = 7, END_C = 'end', L0 = null, renders = 0;
    function newIssueRow(){ return []; }
    var o = Object.create(P);
    o.st = {q: 'a', tab: 'all', filt: {}, over: {}, bo: {}}; o.gen = 3; o.acts = []; o.done = false;
    o.effTab = function(){ return 'all'; }; o.pathOn = function(){ return false; }; o.schedule = function(){ renders++; };
    o.view();
    function ch(done, items){ return {contrib: 'text', gen: 3, done: done, items: items}; }
    function r(k, g){ return {key: k, kind: 'issue', title: k, grade: g}; }
    function snap(){ return {rows: Object.keys(o.v.rows).sort().map(function(k){ return k + ':' + o.v.rows[k].grade; }),
                             n: o.chunks.length, done: o.v.contrib.text.done, pend: o.pending(['text']), pin: o.v.pin, open: o.v.open}; }
    var out = [];
    o.take([ch(false, [r('i:1', 2), r('r:gone', 2)])], 3);
    o.v.pin = ['i:1']; S.expand(o.v, 'body');
    out.push(snap());
    o.take([ch(false, [r('i:1', 1), r('r:gone', 2), r('i:2', 2)])], 3); out.push(snap());
    o.take([ch(true, [r('i:1', 0), r('i:2', 2)])], 3); out.push(snap());
    o.take([{contrib: 'text', gen: 2, done: true, items: []}], 3); out.push(snap());
    o.take([{contrib: 'end', gen: 2, done: true, items: []}], 3); out.push(!!o.ended);
    o.take([{contrib: 'end', gen: 3, done: true, items: []}], 3); out.push([o.ended, o.chunks.length, 'end' in o.v.contrib]);
    console.log(JSON.stringify(out));""")
    kept = {"pin": ["i:1"], "open": {"body": True}}
    assert got[0] == {"rows": ["i:1:2", "r:gone:2"], "n": 1, "done": False, "pend": True, **kept}
    assert got[1] == {"rows": ["i:1:1", "i:2:2", "r:gone:2"], "n": 1, "done": False, "pend": True, **kept}
    assert got[2] == {"rows": ["i:1:0", "i:2:2"], "n": 1, "done": True, "pend": False, **kept}
    assert got[3] == got[2]                                      # 옛 gen 조각은 버린다
    assert got[4] is False and got[5] == [True, 1, False]      # 끝 표시는 표시일 뿐 — 조각에도 기여자에도 안 들어간다


def test_opts_change_expected_contributors_and_zero_screen():
    """단추 셋이 모든 탭에 닿는다(이슈 #20646 5절). 켜지면 화면 목록은 띄우지 않고(동작 탭은 단추와 무관하다), 0건 화면은
    「단추 끄고 찾기」가 첫 단추다. 못 읽은 정규식은 「없다」 로 끊지 않는다."""
    got = _node("""console.log(JSON.stringify([
      S.expected({q: 'abc', tab: 'all', opts: true}), S.expected({q: 'abc', tab: 'all'}), S.expected({q: 'abc', tab: 'act', opts: true}),
      S.zeroInfo({q: 'X', tab: 'file', inc: false, copies: 3, others: {}, opts: true}),
      S.zeroInfo({q: 'X', tab: 'talk', inc: true, copies: null, others: null, opts: true, unread: ['talk']}),
      S.zeroInfo({q: 'X', tab: 'all', inc: false, copies: 0, others: null, opts: true, bad: true})]));""")
    on, off, act, z, unread, bad = got
    assert "list" in off and "list" not in on and "name" in on and "list" in act, got[:3]
    assert z["acts"][0] == {"act": "opts-off", "label": "단추 끄고 찾기"} and [a["act"] for a in z["acts"]][1:] == ["inc"], z
    assert unread["head"] == "「X」 — 대화에서 찾은 것이 없다", unread
    assert unread["items"] == ["대화에서는 이 정규식을 못 읽는다"], unread
    # 잘못 친 정규식은 사본·다른 종류를 말하지 않는다 — 같은 식으로는 거기서도 못 찾는다
    assert bad == {"head": "「X」 — 정규식을 고쳐야 찾는다", "items": [], "acts": [{"act": "opts-off", "label": "단추 끄고 찾기"}]}, bad


# ── 화면 안 — 지금 목록의 이슈(이슈 #20646 3절) ─────────────────────────────────────────
_HERE_VIEW = """
    function r(k, kind, g, loc){ return {key: k, kind: kind || 'issue', title: k, href: '/issues/' + k.slice(2), grade: g || 0, loc: loc || null}; }
    var v = S.newView({q: 'a b', tab: 'all', gen: 1});
    S.addChunk(v, {contrib: 'name', gen: 1, done: true, items: [r('i:1'), r('i:6'), r('i:9'), r('f:x', 'file')]});
    S.addChunk(v, {contrib: 'text', gen: 1, done: true, items: [r('i:2', 'issue', 2, '본문 글'), r('l:1', 'log', 2, '기록 글')]});
"""


def test_here_chunk_stays_out_of_the_ranked_rows():
    """「화면 안」 조각은 순위 행에 섞이지 않고 따로 든다. 오류나 `note` 가 없는 조각의 수는 0 이 아니라 모름(null)이다."""
    got = _node(_HERE_VIEW + """
    var before = Object.keys(v.rows).sort().join();
    S.addChunk(v, {contrib: 'here', gen: 1, done: true, note: {kind: 'here', n: 7}, items: [r('i:1'), r('i:50')]});
    var out = [before === Object.keys(v.rows).sort().join(), v.here.n, v.here.rows.map(function(x){ return [x.key, x._c, x._here]; }), v.contrib.here.done];
    [{note: null}, {note: {kind: 'here', n: 0}, error: '내 요청을 못 읽었다'}, {note: {kind: 'here', n: 0}}].forEach(function(o){
      var w = S.newView({q: 'a', tab: 'all', gen: 1});
      S.addChunk(w, {contrib: 'here', gen: 1, done: true, items: [], note: o.note, error: o.error});
      out.push([w.here.n, w.here.rows.length, w.here.error]);
    });
    S.addChunk(v, {contrib: 'here', gen: 2, done: true, note: {kind: 'here', n: 1}, items: []}); out.push(v.here.n);
    console.log(JSON.stringify(out));""")
    assert got == [True, 7, [["i:1", "issue", True], ["i:50", "issue", True]], True,
                   [None, 0, None], [None, 0, "내 요청을 못 읽었다"], [0, 0, None], 7]


def test_title_rows_shown_in_the_band_leave_the_list_below():
    """띠에 선(앞 5행) 이슈의 제목 행만 아래에서 빠진다. 본문이 맞은 행과 기록 행, 띠에 안 선 이슈의 제목 행은 남는다."""
    got = _node(_HERE_VIEW + """
    function keys(){ var l = S.layout(v); return [l.top.map(function(x){ return x.key; }).sort(), l.body.map(function(x){ return x.key; }).sort()]; }
    var out = [keys()];
    S.addChunk(v, {contrib: 'here', gen: 1, done: true, note: {kind: 'here', n: 6}, items: ['i:1', 'i:2', 'i:3', 'i:4', 'i:5', 'i:6'].map(function(k){ return r(k); })});
    out.push(keys());
    v.tab = 'issue'; Object.keys(v.rows).forEach(function(k){ v.rows[k]._c = 'issue'; }); out.push(keys()[0].indexOf('i:1') >= 0);
    console.log(JSON.stringify(out));""")
    assert got[0] == [["f:x", "i:1", "i:6", "i:9"], ["i:2", "l:1"]]
    assert got[1] == [["f:x", "i:6", "i:9"], ["i:2", "l:1"]]
    assert got[2] is True                                      # 띠는 「전체」 에만 선다


def test_here_is_expected_only_when_it_will_come():
    """부르지 않은 갈래를 「찾는 중」 이라 말하지 않는다 — 경로가 켜진 「전체」 에는 서버가 이 조각을 안 보낸다."""
    got = _node("""console.log(JSON.stringify([
      S.expected({q: 'abc', tab: 'page', here: true}), S.expected({q: 'abc', tab: 'page'}),
      S.expected({q: 'abc', tab: 'all', here: true}).indexOf('here') >= 0, S.expected({q: 'abc', tab: 'all'}).indexOf('here') >= 0,
      S.expected({q: 'abc', tab: 'all', here: true, scope: true}).indexOf('here') >= 0, S.expected({q: 'abc', tab: 'file', here: true}).indexOf('here') >= 0,
      S.waitLine({sec: 2, left: ['here'], stopped: false}), S.waitLine({sec: 2, left: ['here'], stopped: true})]));""")
    assert got == [["here"], [], True, False, False, False, "찾는 중 2초 — 이슈 목록", "2초에서 그만 찾았다 — 이슈 목록은 다 못 봤다"]


def test_window_asks_the_list_only_where_the_band_can_stand():
    """`here` 는 이슈 목록에서 연 창의 「전체」·「화면 안」 에서만 싣는다. 번호 글(목록이 정한다)·접두·경로가 켜진 「전체」·페이지 꼴은
    싣지 않는다. 잠시 보는 저장소와 「내 요청」 칩은 목록이 말하는 그대로다."""
    got = _node(_win_methods(["hereList", "hereOn", "hereParams", "pathOn", "effTab"]) + """
    var window = {_wfHere: {name: '이슈 목록', asked: function(){ return ASKED; }, repo: function(){ return REPO; }, finds: function(q){ return !/^\d+$/.test(q); }}};
    var ASKED = false, REPO = '';
    function on(q, tab, path, mode){ var o = Object.create(P); o.mode = mode || 'win'; o.st = {q: q, tab: tab, path: path || ''}; return o.hereOn(o.effTab()); }
    function ps(){ var p = new URLSearchParams(); Object.create(P, {mode: {value: 'win'}}).hereParams(p); return p.toString(); }
    var out = [on('감사', 'all'), on('감사', 'page'), on('"감사"', 'all'), on('감사', 'issue'), on('12', 'all'), on('?감사', 'all'), on('@감사', 'all'), on(' ', 'all'),
               on('감사', 'all', 'a/b'), on('감사', 'page', 'a/b'), on('감사', 'all', '', 'page')];
    out.push(ps()); ASKED = true; REPO = 'edge'; out.push(ps());
    window._wfHere = null; out.push(on('감사', 'all'), on('감사', 'page'));
    console.log(JSON.stringify(out));""")
    assert got == [True, True, True, False, False, False, False, False, False, True, False,
                   "here=issues", "here=issues&asked=1&repo=edge", False, False]


def test_customer_row_is_the_first_line_even_when_late():
    """고객 이름을 치면 그 고객이 첫 줄이다(이슈 #20796) — 먼저 그려 고정한 행 뒤에 늦게 와도. 바로 가기는 그 앞이다."""
    out = _node("""var st = S.newView({q: '가온', gen: 1, tab: 'all'});
      S.addChunk(st, {contrib: 'name', gen: 1, done: true, items: [{key: 'i:1', kind: 'issue', title: '가온', grade: 0},
                                                                    {key: 'jump:x', kind: 'jump', title: 'x', grade: 0}]});
      var lay = S.layout(st); S.pinTop(st, lay);
      S.addChunk(st, {contrib: 'list', gen: 1, done: false, items: [{key: 'l:customers:1', kind: 'act', title: '가온물산', src: 'customers', srcn: 1, grade: 0, href: '/customers/1'}]});
      S.addChunk(st, {contrib: 'list', gen: 1, done: true, items: [{key: 'l:customers:1', kind: 'act', title: '가온물산', src: 'customers', srcn: 1, grade: 0, href: '/customers/1', loc: '고객 · 안 끝났다 2'}]});
      lay = S.layout(st);
      console.log(JSON.stringify([lay.top.map(function(r){ return r.key; }), lay.top[1].loc]));""")
    assert out == [["jump:x", "l:customers:1", "i:1"], "고객 · 안 끝났다 2"]
