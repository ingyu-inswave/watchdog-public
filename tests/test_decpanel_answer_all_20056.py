"""공유 결정 판에서 여럿을 골라 한 번에 보내기(이슈 #20056 판단 14~17·25·26·32, 문항 11·12) — 진짜 브라우저로 잰다.

사본 결정은 지어낸 글이다. 브라우저가 낸 요청 본문을 그대로 `decisions.handle_answers` 에 넣어 화면과 끝점이 같은 칸 이름을 쓰는지도
본다. 순수 함수는 tests/test_decpanel_js.py, 서버가 그리는 처음 꼴은 tests/test_decision_panel.py 가 잰다."""
import json
import os
import shutil
import subprocess
import urllib.parse

import pytest

import decision_panel
import decisions
import rowpanel
import tracker
import ui

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

NONE = "기본값(답 없으면): 없음 — 기다린다"
TEXTS = [
    "목록 차례 — 1) 고친 차례 2) 만든 차례 · 기본값(답 없으면): 1",
    f"알림 간격 — 1) 5분마다 묶는다 (권장, 이어 오는 것을 덮는다) 2) 30분마다 묶는다 · {NONE}",
    "사진 이름 — 1) 날짜로 짓는다 2) 사람으로 짓는다",
    f"옮길 범위 — 1) 원본 크기: A 그대로 (권장) / B 줄인다 · 2) 휴지통: A 옮긴다 / B 두고 간다 (권장) · {NONE}",
    f"밤 알림 — 1) 아침에 모은다 (권장, 밤에 안 연다) 2) 바로 보낸다 · {NONE}",
]

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test', out = {}, D = P.dids;
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(f){ for (let i = 0; i < 60 && !f(); i++) await wait(50); }
async function open(body){
  const ctx = await b.newContext({ viewport: { width: 1280, height: 600 } });
  const log = { posts: [], back: '/issues' };
  /* 가로챈 응답의 303 은 fetch 가 따라가지 못한다 — 돌아온 주소만 흉내 낸다(tests/test_decpanel_js.py 와 같은 길) */
  await ctx.exposeFunction('_back', () => log.back);
  await ctx.addInitScript(() => { const f = window.fetch.bind(window);
    window.fetch = (u, o) => (o && o.method === 'POST')
      ? f(u, o).then(() => window._back()).then((p) => ({ ok: true, status: 200, redirected: true, url: location.origin + p })) : f(u, o); });
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (req.method() === 'POST') log.posts.push({ path: u.pathname, body: req.postData() || '' });
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: req.method() === 'POST' ? 'ok' : body });
  });
  const page = await ctx.newPage();
  await page.clock.install();
  await page.goto(ORIGIN + '/issues');
  /* 그림 올리기는 보내기 공용의 것이라 여기서는 받아진 것으로 친다 */
  await page.evaluate(() => { window._ups = []; const X = window.esqDecSend; X.check = (s, d, then) => then(true);
    X.upload = (o) => { window._ups.push([o.url, o.pairs, o.files.length]); setTimeout(o.onOk, 0); return { stop(){} }; }; });
  await page.clock.runFor(100);
  return { ctx, page, log };
}
const look = (page, box) => page.evaluate((box) => { const r = document.querySelector(box), f = r.querySelector('form.dp');
  const all = f.querySelector('[data-dp-all]'), go = document.querySelector(box + ' [data-dp-go]'), s = f.querySelector('[data-send]');
  const q = s.getBoundingClientRect();
  return { picked: [...f.querySelectorAll('input:checked')].map((x) => x.name + '=' + x.value),
           head: all && !all.hidden ? all.textContent : null, go: go ? [go.textContent, go.disabled] : null,
           send: s.innerHTML.split('<br>').map((x) => x.replace(/<[^>]+>/g, '')), seen: q.top >= 0 && q.bottom <= innerHeight }; }, box);
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.nx-toast span'); return t ? t.textContent : null; });
const opt = (box, name, v) => `${box} .dp-opt:has(input[name="${name}"][value="${v}"])`;
const R = '[data-dp-root]', ALL = R + ' [data-dp-all]', GO = R + ' [data-dp-go]';
try {
  /* 이슈 화면 판(폼이 곧 원본) — 밀어 두지 않은 넷과 밀어 둔 하나 */
  { const { ctx, page, log } = await open(P.root);
    out.first = await look(page, R);
    await page.click(opt(R, `d${D[0]}_opt`, 2)); await page.click(opt(R, `d${D[3]}_b0`, 1));
    out.mine = await look(page, R);
    /* 빠른 두 번 누름 — 둘째는 「비우기」로도, 굴러온 자리의 보기로도, 보내기로도 닿지 않는다 */
    await page.click(ALL);
    await page.evaluate(([all, o, go]) => [all, o, go].forEach((q) => document.querySelector(q).click()), [ALL, opt(R, `d${D[2]}_opt`, 1), GO]);
    out.filled = await look(page, R);
    await page.clock.runFor(11000); await wait(100);
    out.filledPosts = log.posts.length;
    /* 채워진 보기를 사람이 그대로 다시 누르면 사람이 고른 것이다 */
    await page.click(opt(R, `d${D[3]}_b1`, 1));
    out.repicked = await look(page, R);
    await page.click(ALL); await page.clock.runFor(700);
    out.cleared = await look(page, R);
    await page.click(ALL); await page.clock.runFor(700);
    await page.click(GO); await page.clock.runFor(300);
    out.deferToast = await toast(page);
    await page.clock.runFor(10500); await until(() => log.posts.length >= 1); await wait(100);
    await page.clock.runFor(2100); await wait(50);
    out.posts = log.posts; out.partToast = await toast(page);
    await ctx.close(); }
  /* 서버가 일부를 받지 않았다 — 「받지 않은 답이 있다」가 남는다 */
  { const { ctx, page, log } = await open(P.root);
    log.back = '/issues?nx=refused';
    await page.click(ALL); await page.clock.runFor(700); await page.click(GO);
    await page.clock.runFor(10500); await until(() => log.posts.length >= 1); await wait(150);
    out.refused = { toast: await toast(page), posts: log.posts.length };
    await ctx.close(); }
  /* 그림 답이 섞임 — 그림 답은 제 요청으로 바로, 나머지는 10초 뒤 한 요청 */
  { const { ctx, page, log } = await open(P.root);
    const ph = `${R} fieldset.dp-d[data-did="${D[2]}"]`;
    await page.click(ph + ' details.dp-phd > summary');
    await page.setInputFiles(ph + ' input[data-dp-pick]:not([capture])', { name: 'a.png', mimeType: 'image/png', buffer: Buffer.from('x') });
    await page.click(ALL); await page.clock.runFor(700);
    out.photoMixed = await look(page, R);
    await page.click(GO); await page.clock.runFor(100); await wait(50);
    out.photoUps = await page.evaluate(() => window._ups); out.photoBefore = log.posts.length;
    await page.clock.runFor(10500); await until(() => log.posts.length >= 1);
    out.photoPosts = log.posts;
    await ctx.close(); }
  /* 둘 다 제안 — 다 보내면 세션이 이어 뜬다고 말한다 */
  { const { ctx, page, log } = await open(P.two);
    await page.click(ALL); await page.clock.runFor(700);
    out.two = await look(page, R);
    await page.click(GO); await page.clock.runFor(10500); await until(() => log.posts.length >= 1); await wait(100);
    await page.clock.runFor(2100); await wait(50);
    out.twoToast = await toast(page);
    await ctx.close(); }
  /* 옛 「지금」 화면 판(복제본) — 되돌리면 고른 것과 채운 표식이 원본으로 돌아와 다시 열었을 때 그대로다 */
  { const { ctx, page, log } = await open(P.row);
    const B = '.rp-panel';
    await page.click('.rp-row .rp-cue');
    await page.click(opt(B, `d${D[0]}_opt`, 2)); await page.click(B + ' [data-dp-all]'); await page.clock.runFor(700);
    out.clone = await look(page, B);
    await page.click(B + ' [data-dp-go]'); await page.clock.runFor(1200);
    await page.click('.nx-toast button:has-text("되돌리기")'); await page.clock.runFor(11000); await wait(100);
    await page.click('.rp-row .rp-cue'); await page.clock.runFor(100);
    out.undone = await look(page, B); out.undonePosts = log.posts.length;
    await page.click(B + ' [data-dp-all]'); await page.clock.runFor(700);
    out.undoneCleared = await look(page, B);
    /* 채워 보냈다 되돌리고, 사람이 그 물음을 손으로 바꿔 보냈다 되돌린다 — 채운 표식이 원본에 남으면 사람이 고른 것을 비운다 */
    const back = async () => { await page.click(B + ' [data-dp-go]'); await page.clock.runFor(1200); await page.click('.nx-toast button:has-text("되돌리기")'); await page.clock.runFor(700);
      await page.click('.rp-row .rp-cue'); await page.clock.runFor(100); };
    await page.click(B + ' [data-dp-all]'); await page.clock.runFor(700); await back();
    out.markKept = await look(page, B);
    await page.click(opt(B, `d${D[1]}_opt`, 2)); await back();
    out.markGone = await look(page, B);
    await page.click(B + ' [data-dp-all]'); await page.clock.runFor(700);
    out.markCleared = await look(page, B);
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _page(body):
    scripts = "".join(f"<script>{s}</script>" for s in (ui.FEEL_JS, ui.SWIPE_JS, ui.ROWPANEL_JS, ui.DECSEND_JS, ui.DECPANEL_JS, ui.KEEP_JS, ui.FRESH_JS))
    return f'<!doctype html><meta charset="utf-8"><style>{ui.CSS}</style><body>{body}{scripts}</body>'


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    import batch
    told = []
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: told.append((a, k)) or "")
    import issues
    conn = tracker.connect()
    iid = tracker.create(conn, "여럿을 묻는 이슈", size="S")
    dids = []
    for t in TEXTS:
        text = f"{tracker.DECISION_PREFIX} {t}"
        dids.append(issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, text), text))
    tracker.defer_decision(conn, dids[4], True)
    conn.commit()
    yield conn, iid, dids, told
    conn.close()


@needs_browser
def test_pick_all_then_send_once_in_a_browser(seeded, tmp_path):
    conn, iid, dids, told = seeded
    rows = tracker.decisions(conn, iid, state="open")
    issue = tracker.get(conn, iid)

    def root(rs):
        return _page('<section class="wf-dec" data-dp-root>' + decision_panel.render("TOK", issue, rs, prior={}, back="flow", wait_tag=True)
                     + f'<div class="wf-dgo">{decision_panel.go(iid, rs)}</div></section>')
    row = rowpanel.row(key=f"nw-ask-{iid}", icon="", icon_html="", title_html=f"#{iid}", tail_html="",
                       acts_html=rowpanel.acts(decision_panel.lines("TOK", iid, rows), decision_panel.go(iid, rows)),
                       info_html=decision_panel.render("TOK", issue, rows, prior={}),
                       attrs=f' data-kind="ask" data-iid="{iid}"' + rowpanel.FULL + rowpanel.KEEP)
    (tmp_path / "p.json").write_text(json.dumps({"dids": dids, "root": root(rows), "two": root(rows[:2]),
                                                 "row": _page(f'<section class="nw-todo">{row}</section>')}), encoding="utf-8")
    js = tmp_path / "all.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    a, r, n, b, k = dids

    # 처음은 비었다 — 기본값이 있는 결정도(판단 8). 밀어 둔 결정은 일괄 수에 없다(문항 12)
    f = got["first"]
    assert f["picked"] == [] and f["head"] == "제안대로 3건 고르기" and f["go"] == ["답하기 (결정 5 중 0)", True]
    assert f["send"] == ["보낼 답 0건", "안 보내는 결정 — 목록 차례, 알림 간격, 사진 이름, 옮길 범위, 밤 알림"]
    # 사람이 하나를 다르게 고르고 묶음의 한 물음을 골랐다 — 다 고른 결정만 일괄에서 빠진다
    m = got["mine"]
    assert m["head"] == "제안대로 2건 고르기" and m["go"] == ["답하기 (결정 5 중 1)", False]
    # 채우기 — 손댄 것은 그대로, 빈 물음만, 밀어 둔 것은 밖. 안 나가고 「보낼 답」이 보인다(판단 14·16·21·32)
    f = got["filled"]
    assert f["picked"] == [f"d{a}_opt=2", f"d{r}_opt=1", f"d{b}_b0=1", f"d{b}_b1=1"]
    assert f["head"] == "채운 2건 비우기" and f["go"] == ["답하기 (결정 5 중 3)", False] and f["seen"] is True
    assert f["send"] == ["보낼 답 3건", "목록 차례: 만든 차례", "알림 간격: 5분마다 묶는다", "옮길 범위: 줄인다 · 두고 간다",
                         "안 보내는 결정 — 사진 이름, 밤 알림"]
    assert got["filledPosts"] == 0
    # 사람이 다시 고른 물음은 표식이 떨어지고, 비우기는 채운 것만 비운다(판단 17)
    assert got["repicked"]["head"] == "채운 1건 비우기"
    c = got["cleared"]
    assert c["picked"] == [f"d{a}_opt=2", f"d{b}_b0=1", f"d{b}_b1=1"] and c["head"] == "제안대로 1건 고르기"
    # 보내기 — 요청 하나, 세션에도 한 번. 본문을 진짜 끝점이 받는다(판단 26)
    (post,) = got["posts"]
    assert post["path"] == f"/issues/{iid}/decisions/answers"
    code, obj, loc = decisions.handle_answers(iid, urllib.parse.parse_qs(post["body"]))
    assert (code, obj["ok"], obj["fail"], obj["open_left"], loc) == (200, [a, r, b], [], 2, "/issues") and len(told) == 1
    assert [tracker.get_decision(conn, d)["answer_opt"] for d in (a, r)] == [2, 1]
    assert tracker.get_decision(conn, b)["answer"] == "1) 원본 크기: B 줄인다 · 2) 휴지통: B 두고 간다"
    assert got["deferToast"].startswith(f"#{iid} 고른 대로 답했다 — ")
    assert "세션이 이어 뜬다" not in got["partToast"]                 # 남은 결정이 있다
    assert got["refused"] == {"toast": "받지 않은 답이 있다 — 제안이 바뀌었거나 이미 답했다", "posts": 1}

    # 그림 답은 따로 바로, 나머지는 한 요청(판단 25) — 그림이 붙은 결정은 일괄이 건드리지 않는다
    assert "사진 이름: 글·파일 · 그림 1장" in got["photoMixed"]["send"]
    assert got["photoUps"] == [[f"/decisions/{n}/answer", [["token", "TOK"]], 1]] and got["photoBefore"] == 0
    (post,) = got["photoPosts"]
    assert urllib.parse.parse_qs(post["body"])["d"] == [str(a), str(r), str(b)]

    assert got["two"]["go"] == ["제안대로 답하기 (결정 2)", False] and got["two"]["send"][-1] == "안 보내는 결정 없음"
    assert "세션이 이어 뜬다. " in got["twoToast"]

    # 복제본 판 — 되돌린 뒤 다시 열어도 고른 것과 채운 표식이 그대로다
    assert got["undonePosts"] == 0 and got["undone"]["picked"] == got["clone"]["picked"]
    assert got["undone"]["head"] == "채운 2건 비우기" and got["undone"]["send"] == got["clone"]["send"]
    assert got["undone"]["go"] == ["답하기 (결정 5 중 3)", False]
    assert got["undoneCleared"]["picked"] == [f"d{a}_opt=2"]
    # 채운 표식은 두 폼 사이를 양쪽으로 옮긴다 — 손대지 않은 채움은 남고, 사람이 바꾼 물음에서는 떨어진다
    assert got["markKept"]["head"] == "채운 2건 비우기" and got["markGone"]["head"] == "채운 1건 비우기"
    assert got["markCleared"]["picked"] == [f"d{a}_opt=2", f"d{r}_opt=2"]
