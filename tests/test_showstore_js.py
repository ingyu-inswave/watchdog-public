"""web/showstore.js — 보기 주소 폴더·파일 등록이 낸 HTML 의 메모리 저장소 대역(이슈 #20166).

콘솔(`LiveConsole`)이 실제로 낸 `/show/<열쇠>/proto.html` 응답(본문과 격리 CSP 머리 그대로)을 브라우저에 다시 실어, 저장소를 쓰는
시제품이 끝까지 그려지는지 잰다. 대조로 대역 없는 등록 파일 원본을 같은 머리로 실으면 저장소 줄에서 멈춘다(정말 격리 장면이다).
격리 머리 없이 실으면 대역은 진짜 저장소를 건드리지 않는다. Playwright·node 가 없으면 건너뛴다."""
import json
import os
import subprocess

from helpers import LiveConsole
from test_decpanel_js import PW, needs_browser
from test_showroute import _inside, _register, area  # noqa: F401 — area 는 fixture 다

PROTO = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>p</title></head><body>
<p id="st">그리는 중</p><ul id="list"></ul>
<script>
var saved = localStorage.getItem('items');
var items = saved ? JSON.parse(saved) : ['가', '나', '다'];
localStorage.setItem('items', JSON.stringify(items));
localStorage.n = '7';
sessionStorage.setItem('seen', '1');
document.getElementById('list').innerHTML = items.map(function (t) { return '<li>' + t + '</li>'; }).join('');
document.getElementById('st').textContent = 'n=' + localStorage.n + ' len=' + localStorage.length +
  ' seen=' + sessionStorage.getItem('seen') + ' real=' + (localStorage instanceof Storage);
</script></body></html>"""

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const out = {};
try {
  for (const [name, scene] of Object.entries(P.scenes)) {
    const ctx = await b.newContext();
    await ctx.route('**/*', (route) => route.fulfill({ status: 200, headers: scene.headers, body: scene.body }));
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', (e) => errors.push(String(e.name || e)));
    await page.goto('http://t/show/k/proto.html');
    out[name] = await page.evaluate(() => ({
      origin: self.origin,
      items: [...document.querySelectorAll('#list li')].map((li) => li.textContent),
      st: document.getElementById('st').textContent,
    }));
    out[name].errors = errors;
    await ctx.close();
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_prototype_using_storage_renders_through_show(area, tmp_path):  # noqa: F811
    (area["site"] / "proto.html").write_text(PROTO, encoding="utf-8")
    k = _register(area["site"])["key"]
    with LiveConsole() as lc:
        s, h, body = _inside(lc, "GET", f"/show/{k}/proto.html")
    assert s == 200 and "allow-same-origin" not in h["content-security-policy"]
    sandboxed = {"content-type": h["content-type"], "content-security-policy": h["content-security-policy"]}
    scenes = {
        "served": {"headers": sandboxed, "body": body.decode("utf-8")},
        "raw": {"headers": sandboxed, "body": PROTO},                                  # 대조 — 대역 없는 원본
        "open": {"headers": {"content-type": h["content-type"]}, "body": body.decode("utf-8")},   # 격리 없는 문서
    }
    (tmp_path / "p.json").write_text(json.dumps({"scenes": scenes}), encoding="utf-8")
    js = tmp_path / "store.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-3000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])

    served = out["served"]
    assert served["origin"] == "null"                                  # 정말 격리 문서다
    assert served["errors"] == [] and served["items"] == ["가", "나", "다"]
    assert served["st"] == "n=7 len=2 seen=1 real=false"              # 메모리 대역 — 속성 쓰기·길이도 산다

    raw = out["raw"]
    assert raw["origin"] == "null" and raw["items"] == [] and raw["st"] == "그리는 중"
    assert raw["errors"] == ["SecurityError"]                          # 고치기 전 모습 — 저장소 첫 줄에서 멈춘다

    opened = out["open"]
    assert opened["origin"] != "null" and opened["errors"] == []
    assert opened["st"].endswith("real=true")                          # 격리가 없으면 진짜 저장소를 그대로 둔다
