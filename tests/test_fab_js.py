"""web/fab.js — 떠 있는 ＋ 판이 칸 누름을 넘기는 차례(이슈 #20111 판 4, #20806). 진짜 파일을 node 로 돌린다.

본문을 대신 누르는 칸(`data-fab-pact`)은 ＋ 의 기록 칸을 걷은 뒤(뒤로의 popstate 뒤)에 누른다. 그 전에 누르면 방금 연 판을 늦게 온 뒤로가 닫는다.
가짜 시계와 가짜 `history` 는 `test_graphkit_js` 의 것이다 — popstate 를 진짜처럼 늦게 쏜다. node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui
from test_graphkit_js import _ENV

_DIAL = r"""
phone = true; set('localStorage', {getItem: () => '1', setItem() {}});
const make = (tag, attrs) => { const e = new Element0(tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); e.querySelector = () => null; e.querySelectorAll = () => []; return e; };
const tog = make('input', {id: 'fabtog'}), plus = make('label', {class: 'fabmain'}), box = make('div', {class: 'fabacts'});
const cell = make('button', {class: 'fabact', 'data-fab-pact': 'find'}), find = make('button', {'data-pact': 'find'});
box.append(cell); D.body.append(tog, plus, box, find);
D.getElementById = id => (id === 'fabtog' ? tog : null);
D.querySelector = s => ({'label.fabmain': plus, '.fabacts': box, '[data-pact="find"]': find})[s] ?? null;
"""
_TOOLS = r"""
/* 본문의 단추가 눌린 때마다 그때 선 기록 칸 — 1 이 이 화면, 2 는 ＋ 가 쌓은 칸이다 */
const at = []; find.addEventListener('click', () => at.push(H.i));
const back = H.go, press = async () => { tog.checked = true; fire(tog, 'change'); await advance(10); fire(cell, 'click'); };
"""


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — fab.js 동작 검사를 건너뛴다")
    js = "\n;\n".join([_ENV, _DIAL, str(ui.FAB_JS), _TOOLS,
                       "(async function(){" + body + "})().then(v => { console.log(JSON.stringify(v ?? null)); process.exit(0); },"
                       " e => { console.error(e); process.exit(1); });"])
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_the_same_cell_pressed_again_a_second_later_still_waits_for_its_own_back():
    """앞 누름의 늦은 길(popstate 가 안 올 때 1초 뒤에 누른다)이 남아, 같은 칸을 1초쯤 뒤에 또 누르면 새 누름의 뒤로가 끝나기 전에 눌렀다.
    폰의 「이슈 찾기」가 열리자마자 닫혔다(30번에 2번)."""
    got = _run("""await press(); await advance(980); const first = [...at]; H.go = n => setTimeout(() => back(n), 60);
      await press(); await advance(3000); return [first, at, H.i];""")
    assert got == [[1], [1, 1], 1]


def test_a_back_that_never_answers_is_pressed_once_a_second_later():
    """popstate 가 안 오는 브라우저에서는 1초 뒤에 한 번 누른다."""
    got = _run("H.go = () => {}; await press(); await advance(990); const early = at.length; await advance(3000); return [early, at.length];")
    assert got == [0, 1]
