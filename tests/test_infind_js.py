"""web/infind.js 의 DOM 없는 순수 부분(이슈 #20007 판 2 — 화면 안 찾기 엔진).

node 위에서 스크립트 원문을 그대로 돌린다(`tests/test_search_js.py` 와 같은 방식 — 원문을 함수로 감싸 가짜 `window`·`document`
에 심는다). 실릴 때 닿는 것은 듣개 달기뿐이라 빈 가짜로 된다. 잴 것은 시험 손잡이 `window._inf._t`(makeRx·scanIdx) —
색인 꼴(덩이 글을 칸막이로 이은 큰 문자열 + 덩이 자리 표)을 여기서 직접 만들어 넣는다. 덩이 하나는 글 조각 여럿을 이은 것이라
(「고객 <b>사</b>」), 조각 경계를 건너는 공백 접기는 조각을 이어 붙인 덩이 글로 잰다. node 가 없으면 건너뛴다."""
import json
import os
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(HERE, "web", "infind.js")

# 가짜 window·document — 실릴 때 부르는 것(matchMedia·addEventListener)만 있다
PRE = """
var noop = function(){};
var W = {addEventListener: noop, matchMedia: function(){ return {matches: false}; }};
var DOC = {addEventListener: noop, documentElement: {}, body: null};
(new Function('window', 'document', %s))(W, DOC);
var T = W._inf._t;
/* blocks: 덩이마다 글 조각 배열(또는 글 하나) → 색인 꼴 {big, segs} */
function idx(blocks){
  var big = '', segs = [];
  blocks.forEach(function(b){
    var t = Array.isArray(b) ? b.join('') : b;
    segs.push({s: big.length, e: big.length + t.length});
    big += t + T.SEP;
  });
  return {big: big, segs: segs};
}
function hits(blocks, q, bo){
  var x = idx(blocks), r = T.scanIdx(x.big, x.segs, q, bo || {});
  return r.hs.map(function(s, i){ return x.big.slice(s, r.he[i]); });
}
"""


def _node(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — infind.js 검사를 건너뛴다")
    with open(SRC, encoding="utf-8") as f:
        src = f.read()
    p = subprocess.run([node, "-e", PRE % json.dumps(src) + body], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_regex_scans_each_block_separately():
    """`.`·`[^x]`·`\\D` 는 칸막이를 건넌다 — 덩이마다 따로 훑어 덩이마다 하나씩 맞고, 덩이를 걸친 맞음은 없다."""
    got = _node("""
      var bl = []; for (var i = 0; i < 2000; i++) bl.push('line ' + i + ' alpha #' + (i % 7));
      var t = Date.now();
      var a = hits(bl, 'e.*a', {re: true}), b = hits(bl, 'a.*q', {re: true}), c = hits(bl, '[^#]+7', {re: true});
      var d = hits(['ab', 'cd'], 'b.c', {re: true}), e = hits(['ab', 'cd'], '^c', {re: true}), f = hits(['ab', 'cd'], 'b$', {re: true});
      console.log(JSON.stringify({a: a.length, a0: a[0], b: b.length, c: c.length, d: d, e: e, f: f, ms: Date.now() - t}));""")
    assert got["a"] == 2000 and got["a0"] == "e 0 alpha"
    assert got["b"] == 0
    assert got["c"] == sum(1 for i in range(2000) if "7" in str(i))   # 「#」 앞에 7 이 있는 덩이(줄 번호에 7)만
    assert got["d"] == []                        # 덩이 걸침 없음
    assert got["e"] == ["c"] and got["f"] == ["b"]   # ^·$ 는 덩이 처음·끝
    assert got["ms"] < 2000


def test_plain_folds_whitespace_across_node_boundaries_but_not_blocks():
    """낱말의 공백은 접어 맞춘다 — 굵게·링크로 갈린 조각 경계의 줄바꿈·여러 공백도. 덩이(블록)는 건너지 않는다."""
    got = _node("""
      console.log(JSON.stringify([
        hits([['고객 ', '\\n   사']], '고객 사'),
        hits([['고객', ' <', '사']], '고객 사'),
        hits([['고객'], ['사']], '고객 사'),
        hits([['Push', 'ed']], 'pushed'),
        hits([['Push', 'ed']], 'pushed', {c: true})
      ]));""")
    assert got[0] == ["고객 \n   사"]
    assert got[1] == []
    assert got[2] == []
    assert got[3] == ["Pushed"]
    assert got[4] == []


def test_word_boundary_korean_and_latin():
    """낱말 경계 — 영숫자·한글이 앞뒤에 붙으면 빠진다. 경계는 덩이 안에서 잰다(덩이 끝은 경계다)."""
    got = _node("""
      console.log(JSON.stringify([
        hits(['push pusher re-push'], 'push', {w: true}).length,
        hits(['고객사 고객 고객님'], '고객', {w: true}).length,
        hits(['고객', '사'], '고객', {w: true}).length,
        hits(['a1 a 1a'], 'a', {w: true}).length,
        hits(['x.yz x'], 'x', {w: true, re: true}).length
      ]));""")
    assert got == [2, 1, 1, 1, 2]


def test_invalid_regex_and_prefix_give_zero():
    """틀린 정규식은 예외 없이 0, 접두(#·@·?·~·/·>)는 다른 범위를 고른 것이라 0, 빈 맞음만 내는 식도 0."""
    got = _node("""
      console.log(JSON.stringify([
        hits(['a(b'], 'a(', {re: true}).length,
        T.makeRx('a(', {re: true}),
        hits(['#12 issue'], '#12').length,
        hits(['@me'], '@me').length,
        hits(['abc'], 'x*', {re: true}).length,
        hits([], 'a').length
      ]));""")
    assert got == [0, None, 0, 0, 0, 0]


def test_chip_stands_above_the_talk_compose_row():
    """대화 화면은 작성 줄(바닥 칸) 위 8px 에 칩이 선다(#20061 결정 22) — 하단 탭·바닥 칸 가운데 화면 안의 더 위쪽."""
    r = _node("console.log(JSON.stringify([T.chipTop(844, null, 700), T.chipTop(844, 780, 700), "
              "T.chipTop(844, null, null), T.chipTop(844, 780, null), T.chipTop(844, null, 900)]))")
    assert r == [700, 700, 844, 780, 844]
