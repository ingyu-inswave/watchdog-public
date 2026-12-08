"""web/mq.js 의 순수 함수(이슈 #2413 판 2 Task 5·6) — 주소 조각 열쇠(`key`), 판단 21 고르기(`pick`), 갱신 미룸(`busy`).

node 위에서 `window`·`document` 를 빈 값을 주는 최소 가짜로 두고 스크립트를 실은 뒤 `window.esqMq` 를 부른다
(`tests/test_decpanel_js.py` 와 같은 방식). node 가 없으면 건너뛴다. DOM 연결(판·시트·둘째 걸음·되돌리기)은
`tests/test_merge_queue.py` 의 글자 그물과 라이브 점검기(`tests/live/merge-queue-r1.mjs`)가 잰다."""
import json
import os
import shutil
import subprocess

import pytest

import merge_worker
import tracker
import ui
from helpers import LiveConsole
from test_decpanel_js import PW, needs_browser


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


# ── 정지 행(이슈 #20115 결정 4) — 실제 브라우저 ────────────────────────────────

_HALT_JS = r"""
import { chromium } from '__PW__';
const [BASE, FAIL] = process.argv.slice(2), out = {};
const b = await chromium.launch();
const wait = ms => new Promise(r => setTimeout(r, ms));
const st = pg => pg.evaluate(() => ({ for: (document.querySelector('#mq-panel .mq-sh') || {dataset: {}}).dataset.mqfor || '', hash: location.hash,
  sel: [...document.querySelectorAll('.mq-item.is-sel')].map(e => e.id), act: (document.activeElement.closest('.mq-item') || {}).id || '',
  n: (document.querySelector('[data-sec="needs"] .n') || {}).textContent }));
let ctx = await b.newContext({ viewport: { width: 1280, height: 900 } }), pg = await ctx.newPage();
await pg.goto(BASE + '/merge'); await wait(300);
out.first = await st(pg);
await pg.evaluate(() => document.getElementById('halt-edge').focus());
await pg.keyboard.press('j'); await wait(150);
out.j = await st(pg);
await pg.keyboard.press('k'); await wait(150);
out.k = await st(pg);
await pg.locator('#' + FAIL + ' > .mq-row').click(); await wait(100);
await pg.locator('#halt-edge > .mq-row').click(); await wait(100);
out.click = await st(pg);
/* 조각 받기 — 정지 행 단추에 초점이 있어도 자리가 갈리고 초점과 고른 것이 남는다 */
await pg.evaluate(() => { document.querySelector('.mp-slot').dataset.old = '1'; document.dispatchEvent(new Event('visibilitychange')); });
await pg.waitForFunction(() => !document.querySelector('.mp-slot').dataset.old, null, { timeout: 8000 });
await wait(100);
out.swap = await st(pg);
out.resume = await pg.locator('#mq-panel form[action*="/merge/resume"]').count();
/* 실패 행 내리기 유예 — 머리 수는 그 행만 빼고 정지 행은 남는다 */
await pg.locator('#' + FAIL + ' > .mq-row').click(); await wait(100);
await pg.locator('#mq-panel form[data-mqundo] button').click(); await wait(600);
out.pend = await st(pg);
await ctx.close();
ctx = await b.newContext({ viewport: { width: 390, height: 800 }, hasTouch: true, isMobile: true }); pg = await ctx.newPage();
await pg.goto(BASE + '/merge'); await wait(300);
await pg.locator('#halt-edge > .mq-row').tap();
await pg.waitForSelector('.sheet.on .mq-sh', { timeout: 5000 }); await wait(400);
out.sheet = await pg.evaluate(() => ({ for: document.querySelector('.sheet.on .mq-sh').dataset.mqfor, hash: location.hash }));
await pg.keyboard.press('Escape'); await wait(700);
out.closed = await st(pg);
await b.close();
console.log(JSON.stringify(out));
"""


@needs_browser
def test_halt_row_opens_its_lane_in_a_browser(tmp_path):
    """정지 행을 누르거나 j/k 로 걸으면 그 저장소 줄(`lane-edge`)이 판·시트에 선다. 기본 고르기(판단 21)도 같은 줄이고, 4초
    조각이 자리를 갈아도 초점·고른 것이 남고, 내리기 유예 중인 행만 머리 수에서 빠진다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "실패 감", size="M")
        rid = tracker.merge_req_create(conn, iid, "i9-f", "초록")
        tracker.merge_req_mark(conn, rid, "failed", "게이트 종료코드 1")
        tracker.setting_set(conn, merge_worker.halt_key("edge"), "2026-12-08T18:16:00 · 큐 1 게이트 red")
    finally:
        conn.close()
    js = tmp_path / "halt.mjs"
    js.write_text(_HALT_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    with LiveConsole() as lc:
        p = subprocess.run(["node", str(js), lc.base, f"mq{rid}"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    both = ["lane-edge", "halt-edge"]
    assert got["first"] == {"for": "lane-edge", "hash": "", "sel": both, "act": "", "n": "2"}
    assert (got["j"]["for"], got["j"]["act"], got["j"]["sel"]) == (f"mq{rid}", f"mq{rid}", [f"mq{rid}"])
    assert (got["k"]["for"], got["k"]["act"], got["k"]["hash"]) == ("lane-edge", "halt-edge", "#lane-edge")
    for at in ("click", "swap"):
        assert got[at] == {"for": "lane-edge", "hash": "#lane-edge", "sel": both, "act": "halt-edge", "n": "2"}, at
    assert got["resume"] == 1
    assert got["pend"]["n"] == "1" and got["pend"]["for"] == "lane-edge"
    assert got["sheet"] == {"for": "lane-edge", "hash": "#lane-edge"}
    assert (got["closed"]["hash"], got["closed"]["act"], got["closed"]["sel"]) == ("", "halt-edge", [])
