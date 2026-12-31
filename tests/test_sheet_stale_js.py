"""web/sheet.js·web/fab.js — 남은 기록 칸 위에 폰 껍데기의 칸이 놓인 때의 뒤로(이슈 #20863). node 가 없으면 건너뛴다.

동작으로 닫힌 시트는 기록 칸을 남긴다. 주소로 바로 연 화면은 껍데기가 모자란 칸을 그 뒤의 누름에 채워 남은 칸 위에 놓는다. 거기서 시트가 한 칸 더
물러서면 걷히는 것은 껍데기의 칸이라 화면이 떠났다. 가짜 기록은 진짜처럼 칸 문서와 껍데기가 한 줄을 나눠 쓴다. 화면에서는
`tests/live/sheet-stale.mjs` 가 잰다."""
import json
import pathlib
import shutil
import subprocess

import pytest

from test_fab_js import _run as _fab

SRC = (pathlib.Path(__file__).resolve().parents[1] / "web/sheet.js").read_text(encoding="utf-8")


def _cut(a, b):
    i = SRC.index(a)
    return SRC[i:SRC.index(b, i)]


# 합쳐진 기록 한 줄 — who 는 그 칸을 쌓은 문서다. 껍데기 칸이 걷히면 left(떠난 화면 수)가 는다
_ENV = r"""
let J = [{who: 'pane', st: null}], i = 0, left = 0, q = [], pop = null;
const mineAt = () => { let k = i; while (k > 0 && J[k].who !== 'pane') k--; return k; };
const idx = () => J.slice(0, mineAt() + 1).filter(x => x.who === 'pane').length - 1;
const put = (who, st) => { J = J.slice(0, i + 1); J.push({who, st}); i++; };
const step = n => { const was = mineAt(); for (; n > 0 && i > 0; n--) { if (J[i].who === 'shell') left++; i--; } if (mineAt() !== was) pop({state: history.state}); };
const history = {get state(){ return J[mineAt()].st; }, pushState(s){ put('pane', s); }, back(){ q.push(1); }, go(n){ q.push(-n); }};
const run = () => { while (q.length) step(q.shift()); };
const shell = () => put('shell', null), back = () => { q.push(1); run(); };
const top = {wdStage: {tier: () => ({top: J[i].who === 'pane'})}};
const window = {navigation: {get currentEntry(){ return {index: idx()}; }}, addEventListener: (t, f) => { pop = f; }, parent: top};
let on = false, spr = null, peek = null, det = null;
const cls = {add(){ on = true; }, remove(){ on = false; }, contains: () => on}, sheet = {classList: cls}, scrim = {classList: {add(){}, remove(){}}}, unsize = () => {};
"""


def _sheet(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — sheet.js 동작 검사를 건너뛴다")
    js = "\n".join([_ENV, _cut("  var hist = 0, backing", "  function plain()"), _cut("  function isOpen()", "  function openSheet("),
                    _cut("  function stepBack()", "  function swapDetail("), _cut("  window.addEventListener('popstate'", "  function openGroup("),
                    "const open = () => { on = true; claim(); }, act = () => { closeSheet('act'); run(); }, x = () => { closeSheet(); run(); };",
                    "console.log(JSON.stringify((function(){" + body + "})()));"])
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout)


def test_a_back_onto_a_covered_leftover_keeps_the_screen():
    """시트의 「고르기」 — 남은 칸, 껍데기 칸, 고르기 칸 차례다. 뒤로 한 번은 고르기 칸만 걷고 둘째가 화면을 떠난다."""
    assert _sheet("open(); act(); shell(); history.pushState({bk: 1}); back(); const one = left; back(); return [one, left];") == [0, 1]


def test_a_leftover_on_top_is_still_skipped():
    """남은 칸이 맨 위면 앞처럼 함께 걷는다 — 뒤로가 헛돌지 않는다."""
    assert _sheet("shell(); open(); act(); history.pushState({bk: 1}); back(); return [left, i, history.state];") == [0, 1, None]


@pytest.mark.parametrize("close", ["back()", "x()"])
def test_a_new_sheet_over_a_covered_leftover_closes_alone(close):
    """묻힌 남은 칸을 새 시트가 다시 쓰면 뒤로나 × 가 껍데기의 칸을 걷었다."""
    assert _sheet(f"open(); act(); shell(); open(); {close}; const a = [on, left]; back(); return [a, left];") == [[False, 0], 1]


@pytest.mark.parametrize("under", ["", "open(); act(); shell();"])
def test_a_back_that_drops_an_entry_over_the_open_sheet_keeps_the_sheet(under):
    """시트 위에 쌓인 남의 칸(폰 검색 창 `{sw:1}`, 이슈 #20007 판 3)이 걷히면 시트는 남고, 다음 뒤로가 시트만 닫는다. 묻힌 남은 칸 위에 선 시트도 같다."""
    got = _sheet(under + "open(); history.pushState({sw: 1}); back(); const a = [on, left]; back(); return [a, [on, left]];")
    assert got == [[True, 0], [False, 0]]


def test_two_covered_leftovers_do_not_waste_a_back_after_the_shell_entry_goes():
    """남은 칸, 껍데기 칸이 두 겹이다. 껍데기의 칸이 걷힌 뒤 남은 칸만 걷는 뒤로는 헛돌지 않고 그 밑의 껍데기 칸까지 걷는다."""
    got = _sheet("open(); act(); shell(); open(); act(); shell(); history.pushState({bk: 1}); back(); const a = left; back(); const b = left; back(); return [a, b, left, i];")
    assert got == [0, 1, 2, 1]


_OVER = """let over = true; W.parent = {on: [], wdStage: {tier: () => ({top: !over})}};
      const add = make('button', {class: 'fabact'}); box.append(add); tog.checked = true; fire(tog, 'change'); await advance(10); fire(add, 'click'); await advance(10); const n = H.i;"""


def test_the_dial_does_not_reuse_or_leave_a_covered_leftover():
    """＋ 의 칸을 눌러 남은 칸(`{fab:2}`)이 묻혔다 — 다시 열면 새 칸을 쌓고, 그 칸이 걷혀 남은 칸에 내려앉아도 더 물러서지 않는다."""
    got = _fab(_OVER + """tog.checked = true; fire(tog, 'change'); await advance(10); const m = H.i; H.go(-1); await advance(50); const shut = !tog.checked;
      H.pushState({bk: 1}, ''); H.go(-1); await advance(50); return [m - n, shut, H.i - n];""")
    assert got == [1, True, 0]


def test_the_dial_still_skips_a_leftover_on_top():
    got = _fab(_OVER + "over = false; H.pushState({bk: 1}, ''); H.go(-1); await advance(50); return H.i - n;")
    assert got == -1
