"""머리 「최근」 칩(web/recent.js) — 옛 「지금」 칩(#20145 판 2).

「지금」은 이슈 화면으로 합쳐 메뉴에서 빠졌고 `/` 는 첫 화면으로 302 하는 들머리다. 앞 판에서 저장된 `{p:"/", t:"지금"}` 칸이
칩으로 서면 누를 때마다 이슈로 튕기므로 읽을 때 버린다. node 위에서 원문을 그대로 돌린다(`test_repos_js` 의 최근 칩 시험과
같은 대역). node 가 없으면 건너뛴다."""
import json
import os
import shutil
import subprocess

import pytest

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")

_STUB = """
var box = {'wd.recent': %s};
var localStorage = {getItem: function(k){ return box[k] || null; }, setItem: function(k, v){ box[k] = v; }};
function mk(tag){ return {tag: tag, kids: [], appendChild: function(c){ this.kids.push(c); }}; }
var added = [];
var top = {querySelector: function(){ return {textContent: '이슈'}; }, getAttribute: function(){ return ''; },
           appendChild: function(c){ added.push(c); }};
var window = {};
var document = {querySelector: function(){ return top; }, createElement: mk};
var location = new URL('http://h/issues');
"""


def _run(saved):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — recent.js 동작 검사를 건너뛴다")
    with open(os.path.join(WEB, "recent.js"), encoding="utf-8") as fh:
        src = fh.read()
    js = (_STUB % json.dumps(json.dumps(saved, ensure_ascii=False)) + src
          + "\nvar chips = added.length ? added[0].kids.flatMap(function(k){ return k.className === 'rfirst' ? k.kids : [k]; })"
          ".filter(function(k){ return k.className === 'rchip'; }) : [];"
          "\nconsole.log(JSON.stringify({chips: chips.map(function(k){ return [k.href, k.textContent]; }),"
          " saved: JSON.parse(box['wd.recent'])}));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_old_now_chip_does_not_stand():
    got = _run([{"p": "/", "t": "지금"}, {"p": "/plan", "t": "일정"}, {"p": "/merge", "t": "머지 큐"}])
    assert got["chips"] == [["/plan", "일정"], ["/merge", "머지 큐"]]
    assert {"p": "/", "t": "지금"} not in got["saved"]                # 다시 쓸 때도 버린다
    assert got["saved"][0] == {"p": "/issues", "t": "이슈"}


def test_other_chips_unchanged():
    got = _run([{"p": "/plan", "t": "일정"}])
    assert got["chips"] == [["/plan", "일정"]]
