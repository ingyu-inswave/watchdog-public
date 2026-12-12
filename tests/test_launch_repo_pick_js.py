"""「안 정함」 이슈 띄우기 판의 미리 고름이 같은 화면의 범위 바꾸기를 따른다(이슈 #20179 판 6 작업 3) — 진짜 브라우저로 잰다.

서버는 그릴 때의 보이는 범위로 라디오를 미리 고른다(`repo_pick.launch_pick`). 화면을 다시 싣지 않고 보는 저장소를 바꾸면(`wd:scope`, web/scope.js —
고르개에서 골랐거나 다른 칸을 따라갔다) `web/repopick.js` 가 같은 규칙으로 다시 고른다: 저장소·「저장소 없음」이고 띄울 수 있으면 그 줄, 아니면 비우고
단추를 「저장소를 고르면 띄운다」로 잠근다. 줄 글(「보는 저장소(X)를 미리 골라 두었다」)도 같다. 사람이 이미 고른 판은 건드리지 않는다.
판단은 서버가 그 범위로 그린 화면과 같은지로 한다. Playwright·node 가 없으면 건너뛴다."""
import json
import os
import pwd
import subprocess

import repo_pick
import repos
import ui
from test_decpanel_js import PW, needs_browser
from test_launch_repo_pick import _quiet, detail, fold, part  # noqa: F401 — 대역 fixture
from test_repo_pick import issue, w  # noqa: F401 — 저장소 다섯을 세우는 fixture

pytestmark = needs_browser

_JS = r"""
import { chromium } from '__PW__';
const PAGES = __PAGES__, CASES = __CASES__, out = {};
const b = await chromium.launch();
/* 띄우기 판마다 — 고른 라디오, 줄 글, 그 판이 딸린 폼의 띄우기 단추(잠김·잠금 표지·글) */
const look = (page) => page.evaluate(() => [...document.querySelectorAll('[data-launch-pick]')].map((box) => {
  const rs = [...box.querySelectorAll('input[type=radio]')], on = rs.find((r) => r.checked), f = rs[0] && rs[0].form;
  const btn = f && f.querySelector('button[type=submit]'), lt = btn && btn.querySelector('.rk-lt');
  const lead = [...box.querySelectorAll(':scope > p.rk-tail')].pop();
  return { on: on ? on.value : null, lead: lead ? lead.textContent : null,
           btn: btn ? { disabled: btn.disabled, lock: btn.hasAttribute('data-pick-lock'), cls: btn.classList.contains('rk-lock'), text: lt ? lt.textContent : null } : null };
}));
async function open(html){
  const page = await b.newPage();
  await page.setContent('<!doctype html><html><body>' + html + '<script>' + PAGES.js + '</script></body></html>');
  return page;
}
/* 머리 줄 조각 다시 받기(web/frag.js·web/next.js 가 `data-rk-part="line"` 자리를 서버가 새로 그린 것으로 갈아 끼운다)를 흉내 낸다 */
const refetch = async (page, html) => { await page.evaluate((h) => { const t = document.createElement('template'); t.innerHTML = h;
  document.querySelector('[data-rk-part="line"]').replaceWith(t.content.querySelector('[data-rk-part="line"]')); }, html); await page.waitForTimeout(50); };
const scope = (page, word, by) => page.evaluate(([w, by]) => document.dispatchEvent(new CustomEvent('wd:scope', { detail: { word: w, name: w, by } })), [word, by]);
try {
  for (const c of CASES) {
    const want = await open(PAGES[c.to]);
    const page = await open(PAGES[c.from]);
    if (c.human) await page.locator(`[data-launch-pick] input[value="${c.human}"]`).first().click();
    for (const step of c.steps) {
      if (step === '@refetch') await refetch(page, PAGES[c.from]);
      else await scope(page, step, c.by || 'pick');
    }
    out[c.name] = { want: await look(want), got: await look(page) };
    await want.close(); await page.close();
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""

_KEY = {"all": None, "undecided": "", "none": repos.NO_REPO}      # 낱말 → 범위 키(그 밖은 낱말이 키)


def _pages(w):
    iid = issue(w)
    pages = {"js": str(ui.REPOPICK_JS)}
    for word in ("all", "undecided", "none", "bb", "aa", "off"):
        ui.set_scope(_KEY.get(word, word), None)
        html = detail(iid)
        pages[word] = part(html, "line") + fold(html)
    ui.clear_scope()
    return pages


def _run(pages, cases):
    js = _JS.replace("__PW__", PW + "/index.mjs").replace("__PAGES__", json.dumps(pages)).replace("__CASES__", json.dumps(cases))
    env = {**os.environ, "HOME": pwd.getpwuid(os.getuid()).pw_dir}     # fixture `w` 가 HOME 을 임시 자리로 돌린다 — 브라우저는 진짜 집에 있다
    p = subprocess.run(["node", "--input-type=module", "-"], input=js, capture_output=True, text=True, timeout=120, env=env)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_launch_pick_follows_a_scope_change_like_the_server_draws_it(w):
    """범위를 바꾸면 띄우기 판 둘(머리 줄 아래 칸·접이)이 서버가 그 범위로 그린 것과 같아진다 — 미리 고름, 단추 잠김, 줄 글. 잠긴 단추가 풀리는 길
    (전체 → 저장소), 열린 단추가 다시 잠기는 길(저장소 → 전체·안 정함·못 띄우는 저장소), 줄을 옮기는 길(저장소 → 다른 저장소 → 저장소 없음).
    다른 칸을 따라간 알림(by 'follow')도 같다."""
    pages = _pages(w)
    cases = [{"name": "all>bb", "from": "all", "to": "bb", "steps": ["bb"]},
             {"name": "bb>all", "from": "bb", "to": "all", "steps": ["all"]},
             {"name": "bb>undecided", "from": "bb", "to": "undecided", "steps": ["undecided"]},
             {"name": "bb>off", "from": "bb", "to": "off", "steps": ["off"]},
             {"name": "aa>bb>none", "from": "aa", "to": "none", "steps": ["bb", "none"]},
             {"name": "all>bb>all", "from": "all", "to": "all", "steps": ["bb", "all"]},
             {"name": "follow", "from": "all", "to": "aa", "steps": ["aa"], "by": "follow"}]
    got = _run(pages, cases)
    for c in cases:
        g = got[c["name"]]
        assert len(g["want"]) == 2, c["name"]
        assert g["got"] == g["want"], c["name"]
    # 줄 글과 잠금 글은 서버 글 그대로다
    assert got["bb>all"]["got"][0]["btn"]["text"] == repo_pick.LAUNCH_LOCKED and got["all>bb"]["got"][0]["btn"]["disabled"] is False
    assert got["all>bb"]["got"][0]["lead"].startswith("보는 저장소(관제소)를 미리 골라 두었다.")


def test_launch_pick_keeps_what_the_person_chose(w):
    """사람이 고른 판은 범위가 바뀌어도 그대로다 — 고른 라디오·풀린 단추. 고르지 않은 다른 판(접이)은 따라간다."""
    pages = _pages(w)
    got = _run(pages, [{"name": "human", "from": "all", "to": "bb", "steps": ["bb", "none"], "human": "aa"}])["human"]
    head, fold_box = got["got"]
    assert head["on"] == "aa" and head["btn"]["disabled"] is False and head["btn"]["lock"] is False
    assert fold_box == _run(pages, [{"name": "n", "from": "all", "to": "none", "steps": ["none"]}])["n"]["want"][1]


def test_launch_pick_keeps_the_choice_across_a_head_line_refetch(w):
    """머리 줄 조각을 다시 받아도(세션 목록 「확인 중」 뒤 다시 받기) 사람이 고른 라디오와 풀린 단추가 그대로다 — 서버가 그린 미리 고름으로 돌아가지
    않는다(이슈 #20332). 다시 받은 뒤 범위를 바꿔도 고른 것이 이긴다."""
    pages = _pages(w)
    got = _run(pages, [{"name": "re", "from": "all", "to": "bb", "steps": ["@refetch"], "human": "aa"},
                       {"name": "re2", "from": "all", "to": "bb", "steps": ["@refetch", "none"], "human": "aa"}])
    for name in ("re", "re2"):
        head = got[name]["got"][0]
        assert head["on"] == "aa" and head["btn"]["disabled"] is False and head["btn"]["lock"] is False, name
