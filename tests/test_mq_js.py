"""web/mq.js 의 순수 함수(이슈 #2413 판 2 Task 5·6) — 주소 조각 열쇠(`key`), 판단 21 고르기(`pick`), 갱신 미룸(`busy`).

node 위에서 `window`·`document` 를 빈 값을 주는 최소 가짜로 두고 스크립트를 실은 뒤 `window.esqMq` 를 부른다
(`tests/test_decpanel_js.py` 와 같은 방식). node 가 없으면 건너뛴다. DOM 연결(판·시트·둘째 걸음·되돌리기)은
`tests/test_merge_queue.py` 의 글자 그물과 라이브 점검기(`tests/live/merge-queue-r1.mjs`)가 잰다."""
import json
import shutil
import subprocess

import pytest

import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — mq.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
var noop = function(){};
var document = {addEventListener: noop, querySelector: function(){ return null; },
                querySelectorAll: function(){ return []; }, getElementById: function(){ return null; },
                documentElement: {}, readyState: 'complete'};
var location = {hash: '', pathname: '/merge', search: ''};
var history = {replaceState: noop};
var window = {addEventListener: noop, matchMedia: function(){ return {matches: false, addEventListener: noop}; }};
var ResizeObserver = function(){ this.observe = noop; };
var MutationObserver = function(){ this.observe = noop; };
var setInterval = function(){ return 0; };
"""


def _call(expr):
    src = str(ui.MQ_JS)
    return _node(_HARNESS + src + "\nvar M = window.esqMq;\nconsole.log(JSON.stringify(" + expr + "));")


def test_mq_key_accepts_row_and_lane_keys_only():
    got = _call("['#mq12', '#lane-edge', '#lane-%ED%95%9C', '#x', '', '#mq', 'mq7', '#%E0%A4%A'].map(M.key)")
    assert got == ["mq12", "lane-edge", "", "", "", "", "mq7", ""]


def test_mq_pick_falls_back_by_rule_21():
    cases = [
        # 주소 행이 목록에 있으면 그것
        {"hash": "#mq5", "ids": ["lane-edge", "mq5", "mq9"], "needs": "mq9", "halt": "lane-edge", "first": "lane-edge"},
        # 주소 행이 없으면(사라졌거나 숨김) 손댈 것 첫 행
        {"hash": "#mq5", "ids": ["lane-edge", "mq9"], "needs": "mq9", "halt": "lane-edge", "first": "lane-edge"},
        # 손댈 것이 없으면 정지한 줄
        {"hash": "", "ids": ["lane-edge", "lane-claude"], "needs": "", "halt": "lane-claude", "first": "lane-edge"},
        # 그것도 없으면 줄 절 첫 행
        {"hash": "#junk", "ids": ["lane-edge"], "needs": "", "halt": "", "first": "lane-edge"},
        # 아무것도 없으면 빈 글
        {"hash": "", "ids": [], "needs": "", "halt": "", "first": ""},
    ]
    assert _call(f"{json.dumps(cases)}.map(M.pick)") == ["mq5", "mq9", "lane-claude", "lane-edge", ""]


def test_mq_busy_blocks_reload():
    got = _call("[M.busy({cf:false,pend:0,editing:false}), M.busy({cf:true,pend:0,editing:false}),"
                " M.busy({cf:false,pend:0,editing:true}), M.busy({cf:false,pend:2,editing:false})]")
    assert got == [False, True, True, True]


def test_mq_busy_counts_pending_undo():
    assert _call("M.busy({cf:false, pend:1, editing:false})") is True
