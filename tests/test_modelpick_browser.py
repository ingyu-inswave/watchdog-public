"""web/modelpick.js 의 스스로 도는 부분(이슈 #20644) — 고르기·되돌리기·뒤로 가기·갈아 끼운 조각을 진짜 브라우저로 잰다.
순수 판단과 `bind` 는 tests/test_modelpick_js.py. Playwright 나 node 가 없으면 건너뛴다."""
import json
import os
import shutil
import subprocess

import pytest

import claude_run
import ui

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

LEVELS = list(claude_run.EFFORT_LEVELS)
DATA = {"levels": LEVELS, "pick": "", "instead": "", "labels": {},
        "rows": [["opus", "Opus", "claude", LEVELS], ["fake-small", "fake-small", "api", ["low", "high"]]]}


def _select(what, values, cur):
    opts = "".join(f'<option value="{v}"{" selected" if v == cur else ""}>{v}</option>' for v in values)
    return f'<select name="{what}" data-mp-{what}="k" data-mp-use="session">{opts}</select>'


# 서버가 그리는 처음 값이 「안 받는 단계를 고른 짝」이다 — 되돌리면 그 짝으로 돌아온다
FORM = (f'<form>{_select("model", ["opus", "fake-small"], "fake-small")}{_select("effort", LEVELS, "max")}'
        '<button type="reset">되돌리기</button></form>')

_SCRIPT = r"""
const { chromium } = require(__PW__);
(async () => {
  const b = await chromium.launch(), p = await b.newPage(), errs = [], out = {};
  p.on('pageerror', (e) => errs.push(String(e)));
  await p.route('http://t.test/**', (r) => r.fulfill({ contentType: 'text/html; charset=utf-8', body: __HTML__ }));
  await p.goto('http://t.test/');
  const state = () => p.evaluate(() => {
    const f = document.querySelector('form'), e = f.querySelector('[name=effort]'), n = f.querySelectorAll('.mp-note');
    return { off: [...e.options].filter((o) => o.disabled).map((o) => o.value), sent: new FormData(f).get('effort'),
             notes: n.length, note: n.length && !n[0].hidden ? n[0].textContent : '' };
  });
  const settle = () => p.evaluate(() => new Promise((r) => setTimeout(r, 30)));
  out.load = await state();
  await p.selectOption('[name=model]', 'opus'); out.opus = await state();
  await p.selectOption('[name=model]', 'fake-small'); out.small = await state();
  await p.selectOption('[name=effort]', 'low'); out.low = await state();
  await p.click('button[type=reset]'); await settle(); out.reset = await state();
  await p.selectOption('[name=effort]', 'low');
  await p.evaluate(() => { document.querySelector('[name=effort]').value = 'max'; window.dispatchEvent(new PageTransitionEvent('pageshow')); });
  out.shown = await state();
  await p.evaluate((h) => { document.querySelector('#frag').innerHTML = h; }, __FORM__);
  await settle(); out.swapped = await state();
  console.log(JSON.stringify({ out, errs })); await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
"""


@needs_browser
def test_the_page_keeps_the_pair_in_step(tmp_path):
    html = f'<!doctype html><meta charset="utf-8"><body><div id="frag">{FORM}</div>{ui.modelpick_tags(DATA)}</body>'
    js = tmp_path / "r.cjs"
    js.write_text(_SCRIPT.replace("__PW__", json.dumps(PW)).replace("__HTML__", json.dumps(html)).replace("__FORM__", json.dumps(FORM)))
    p = subprocess.run(["node", str(js)], capture_output=True, text=True, timeout=90)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["errs"] == []
    o = got["out"]
    greyed = {"off": ["medium", "xhigh"], "sent": "max", "notes": 1, "note": "이 모델은 max 를 안 받아 high 로 돈다"}
    assert o["load"] == greyed
    assert o["opus"] == {"off": [], "sent": "max", "notes": 1, "note": ""}
    assert o["small"] == greyed
    assert o["low"] == {"off": ["medium", "xhigh", "max"], "sent": "low", "notes": 1, "note": ""}
    assert o["reset"] == greyed          # 되돌아온 max 는 다시 켜져 폼에 실린다
    assert o["shown"] == greyed          # 뒤로 가기로 값만 바뀌어도 같다
    assert o["swapped"] == greyed        # 갈아 끼운 조각도 묶인다


_LOCKED = r"""
const { chromium } = require(__PW__);
(async () => {
  const b = await chromium.launch(), p = await b.newPage(), errs = [];
  p.on('pageerror', (e) => errs.push(String(e)));
  await p.setContent(__HTML__);
  const out = await p.evaluate(() => ({ off: [...document.querySelector('[name=effort]').options].filter((o) => o.disabled).map((o) => o.value),
                                       note: (document.querySelector('.mp-note') || {}).textContent || '' }));
  console.log(JSON.stringify({ out, errs })); await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
"""


@needs_browser
def test_a_locked_model_cell_still_pairs_with_the_effort_select(tmp_path):
    """팀이 모델 칸만 잠근 줄 — select 가 아닌 칸도 짝으로 찾는다(대역 DOM 은 선택자를 안 봐 여기서 잰다)."""
    cell = '<div class="lockv" data-mp-model="k" data-mp-use="session" data-mp-value="fake-small">fake-small</div>'
    body = f'<form>{cell}{_select("effort", LEVELS, "max")}</form>'
    html = f'<!doctype html><meta charset="utf-8"><body>{body}{ui.modelpick_tags(DATA)}</body>'
    js = tmp_path / "l.cjs"
    js.write_text(_LOCKED.replace("__PW__", json.dumps(PW)).replace("__HTML__", json.dumps(html)))
    p = subprocess.run(["node", str(js)], capture_output=True, text=True, timeout=90)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got == {"errs": [], "out": {"off": ["medium", "xhigh"], "note": "이 모델은 max 를 안 받아 high 로 돈다"}}

