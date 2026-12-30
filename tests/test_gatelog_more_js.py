"""끝난 게이트의 로그가 받기 하나의 상한(`CHUNK_MAX`)을 넘어도 화면이 끝까지 받는다(이슈 #20819) — 진짜 콘솔을 브라우저로 연다.

EdgeSquare 의 함께 도는 게이트 로그는 판정 블록이 맨 끝에 있어, 나머지를 안 받으면 「판정 줄」 본문이 통째로 빈다.
Playwright·node 가 없으면 건너뛴다."""
import json
import subprocess

import gate_stages
from helpers import LiveConsole
from test_decpanel_js import PW, needs_browser
from test_merge_gate_view import EDGE_HEAD, EDGE_TEST, EDGE_WAR, _edge_running, _finish, conn  # noqa: F401 — conn 은 픽스처다

pytestmark = needs_browser

_JS = r"""
import { chromium } from '__PW__';
const [url, last] = process.argv.slice(2);
const b = await chromium.launch();
const page = await b.newPage({ viewport: { width: 1280, height: 800 } });
const asks = [];
page.on('request', (r) => { if (r.url().includes('/gate.json')) asks.push(new URL(r.url()).searchParams.get('live')); });
await page.goto(url);
const pre = page.locator('[data-gl-key=verdict] [data-gl-text]');
await page.waitForFunction((t) => document.querySelector('[data-gl-body]').textContent.includes(t), last, { timeout: 20000 }).catch(() => {});
await page.waitForTimeout(500);
const out = { asks, verdict: await pre.textContent(), top: await page.locator('[data-gl-body]').evaluate((e) => e.scrollTop),
  text: await page.locator('[data-gl-text]').evaluateAll((a) => a.map((e) => e.textContent).join('')) };
await b.close();
console.log(JSON.stringify(out));
"""


def _open(tmp_path, rid, last):
    js = tmp_path / "more.mjs"
    js.write_text(_JS.replace("__PW__", f"{PW}/index.mjs"), encoding="utf-8")
    with LiveConsole() as c:
        r = subprocess.run(["node", str(js), f"{c.base}/merge/{rid}/gate?desk=0", last],
                           capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_a_finished_long_log_is_read_to_the_verdict(conn, tmp_path):  # noqa: F811
    rid = _edge_running(conn)
    body = EDGE_HEAD + EDGE_WAR + EDGE_TEST + "".join(f"줄 {i:06d} {'x' * 90}\n" for i in range(12_000))
    full = _finish(conn, rid, text=body, verdict="BUILD SUCCESSFUL in 4m\n마지막 줄\n")
    got = _open(tmp_path, rid, "마지막 줄")
    assert got["verdict"] == "BUILD SUCCESSFUL in 4m\n마지막 줄\n"
    assert got["text"] == gate_stages.strip_ansi(full)
    assert len(got["asks"]) == len(full.encode()) // (512 * 1024), "나머지 조각만큼만 묻고 멈춘다"
    assert set(got["asks"]) == {"0"} and got["top"] == 0, "이미 끝난 로그를 연 사람의 자리는 옮기지 않는다"


def test_a_finished_short_log_asks_nothing(conn, tmp_path):  # noqa: F811
    rid = _edge_running(conn)
    _finish(conn, rid)
    assert _open(tmp_path, rid, "BUILD SUCCESSFUL")["asks"] == []
