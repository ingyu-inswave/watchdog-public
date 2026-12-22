"""검색 창 「이 행」·「이 화면」의 재료(web/palette.js `collect`·`run`)를 ⋯ 메뉴가 선 목록의 진짜 행으로 잰다(이슈 #20619).

⋯ 는 열 때 채워지고(web/rowacts.js), 만든 순은 행이 링크라 ⋯ 가 그 형제다 — 행을 링크로만 보면 행마다의 「#N 동작」이 「이 화면」에 섰다.
Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길)."""
import json
import os
import subprocess

import delegate_view as dv
import flow_view as fv
import keytable
import made_view as mv
import rowacts
import ui
from test_decpanel_js import PW, needs_browser
from test_delegate_view import _row as _drow
from test_flow_page import _fact, _issue, _rows

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {}, posts = [];
const b = await chromium.launch();
try {
  const page = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  await page.route('**/*', (r) => { const u = new URL(r.request().url());
    if (r.request().method() === 'POST') { posts.push(u.pathname + ' ' + r.request().postData()); return r.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true,"said":"완료"}' }); }
    return r.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: u.pathname === '/issues' ? P.page : '<p>쪽</p>' }); });
  await page.goto(ORIGIN + '/issues');
  const at = (sel) => page.evaluate((s) => { const el = s && document.querySelector(s);
    return window._palette.collect(el).map((a) => [a._grp, a.title, a.tail]); }, sel);
  out.none = await at(null);
  for (const [k, sel] of Object.entries(P.at)) out[k] = (await at(sel)).filter((a) => a[0] === '이 행').map((a) => a.slice(1));
  out.filled = await page.evaluate(() => document.querySelectorAll('.ra .rmenu').length);
  /* 고르는 사이 목록이 갈려도 같은 이슈의 새 ⋯ 에서 눌린다 */
  await page.evaluate((s) => { const a = window._palette.collect(document.querySelector(s))[0], l = document.querySelector(s).closest('.mv-line');
    l.replaceWith(l.cloneNode(true)); window._palette.run(a._act); }, P.at.made);
  await page.waitForTimeout(200);
  out.posts = posts; out.open = await page.evaluate(() => document.querySelectorAll('.ra[open]').length);
  await page.evaluate((s) => { window._palette.run(window._palette.collect(document.querySelector(s)).find((a) => a.title.startsWith('리포트 열기'))._act); }, P.at.work);
  await page.waitForURL('**/report/5'); out.rep = new URL(page.url()).pathname;
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _made(iid, **kw):
    return mv.row_html({"id": iid, "title": f"만든 {iid}", "state": "open", "st": "open", "created": "2026-12-03T09:00:00", **kw}, "2026-12-04")


@needs_browser
def test_row_actions_follow_the_menu_and_never_leak_into_the_screen_group(tmp_path):
    work = _rows([_issue(7, title="일곱")], ffacts={7: {**_fact(7, sess_n=1), "sid8": "77777777"}})[0]
    work.update(rep_n=1, rep_last=5, rep_title="결과")
    ready, tidy = _drow(31), _drow(32)
    page = ('<!doctype html><meta charset="utf-8"><button type="button">화면 단추</button>'
            f'<div data-pane="list">{fv.row_html(work, token="T")}</div><div data-pane="made">{_made(21)}{_made(22, pinned=1)}</div>'
            f'<table>{dv._desk_row(ready, "ready", "T")}{dv._desk_row(tidy, "tidy", "T")}</table>' + rowacts.template("T", "/issues")
            + "<script>window._keyActs={keyFor:function(el){var a=" + json.dumps(keytable.ACTS)
            + ".filter(function(x){return el.matches(x[0]);})[0];return a?{key:a[1]}:null;}};</script>"
            + "".join(f"<script>{s}</script>" for s in (ui.ROWMENU_JS, ui.ROWACTS_JS, ui.KBDBASE_JS, ui.PALETTE_JS)))
    at = {"work": '[data-key="issue-7"]', "made": '[data-key="issue-21"]', "pinned": '[data-key="issue-22"]',
          "dots": '.mv-line details.ra[data-iid="21"]>summary', "ready": '[data-key="dlg-d-31"]', "tidy": '[data-key="dlg-d-32"]'}
    (tmp_path / "p.json").write_text(json.dumps({"page": page, "at": at}), encoding="utf-8")
    js = tmp_path / "t.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    name = {k: t for k, _i, t, _s in rowacts.LINES}

    def want(iid, *ks):
        return [[f"{name.get(k, k)} (#{iid})", "단축키 x" if k == "done" else None] for k in ks]

    assert got["none"] == [["이 화면", "화면 단추", None]]                       # 포커스한 행이 없으면 행의 것은 하나도 안 선다
    assert got["work"][:4] == want(7, "done", "rep", "pin", "resv")          # 메뉴 차례 그대로 맨 앞
    rest = [t for t, _k in got["work"][4:]]
    assert rest and not {name["done"], name["pin"], name["resv"]} & {t.rsplit(" (", 1)[0] for t in rest}      # 같은 일은 한 번, 판의 나머지는 그 뒤
    assert any(t.startswith("다음으로") for t in rest) and not any(t.startswith("결과") for t in rest)
    dots = ["동작 (#21)", "단축키 ."]
    assert got["made"] == want(21, "done", "pin", "resv") + [dots] == got["dots"]        # ⋯ 에 선 초점도 그 행이다
    assert got["pinned"][1] == ["고정 해제 (#22)", None]
    assert got["ready"] == want(31, "done", "pin", "resv", "later") + [["맡기기 (#31)", None], ["동작 (#31)", "단축키 ."]]
    assert got["tidy"][:5] == want(32, "done", "give", "pin", "resv", "later")
    assert got["filled"] == 0                                                 # 모으기는 목록을 안 바꾼다
    assert [x.split(" ")[0] for x in got["posts"]] == ["/issues/21/state"] and "state=done" in got["posts"][0] and got["open"] == 0
    assert got["rep"] == "/issues/7/report/5"
