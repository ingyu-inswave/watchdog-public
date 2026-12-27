"""이슈 #20676 판 4 task 10 — 「옵션 바꿔 띄우기」의 쓰던 글이 되살아날 때: 고른 PC 가 그새 잠겼거나 없어졌으면 다시 고르게 하고, 발사문은 자리표시가
안 채워졌다는 표지(`prompt_raw`)를 제 것으로 지닌다. 관제소 PC 의 자리가 적힌 글은 다른 PC 로 안 간다.

폼은 서버가 그린 진짜 것이고 `web/keep.js`·`web/launch.js` 를 진짜 브라우저로 잰다(Playwright 가 없으면 건너뛴다)."""
import html
import json
import os
import re
import subprocess

import issues
import prompt_pieces
import sessguard
import tracker
import ui
from test_decpanel_js import PW, needs_browser
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import conn, cut, form, local, new, old, road, there  # noqa: F401 — 픽스처
from test_launch_pc_form import AWAY, UNSURE, head, hidden, sent, textarea
from test_mirror_read import signed

BROWSERS = os.path.expanduser("~/.cache/ms-playwright")         # `wd` 가 HOME 을 바꾸기 앞의 것
_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), out = {};
const b = await chromium.launch();
/* 한 기기 — `at` 이 지금 서버가 그릴 폼이고 낸 폼은 `posts` 에 쌓인다 */
async function device(at) {
  const ctx = await b.newContext(), d = { at, posts: [] };
  ctx.setDefaultTimeout(5000);
  await ctx.route('**/*', (r) => {
    if (r.request().method() === 'POST') { d.posts.push(Object.fromEntries(new URLSearchParams(r.request().postData()))); return r.fulfill({ status: 204 }); }
    r.fulfill({ contentType: 'text/html; charset=utf-8', body: `<!doctype html>${A.forms[d.at]}<script>window.esqFeel={K:{note:1,buzz:1},buzz(){}};</script><script>${A.keep}</script><script>${A.launch}</script>` });
  });
  d.open = async (at, q = '') => { if (at) d.at = at; const p = d.p || await ctx.newPage(); d.p = p; await p.goto('about:blank'); await p.goto('http://t/issues/7' + q);
    await p.evaluate(() => { document.querySelector('.lfold').open = true; }); return p; };
  d.tab = async (at) => { d.at = at; const p = await ctx.newPage(); await p.goto('http://t/issues/7'); await p.evaluate(() => { document.querySelector('.lfold').open = true; }); return p; };
  d.st = (p = d.p) => p.evaluate(() => { const f = document.querySelector('form.lform'), s = f.elements.pc, r = f.querySelector('input[name=prompt_raw]');
    return { pc: s ? s.value : null, shown: s ? s.selectedOptions[0].textContent : null, ok: f.checkValidity(), prompt: f.elements.prompt.value, raw: !!r && !r.disabled,
      whys: [...f.querySelectorAll('.pc-why')].map((e) => e.textContent), line: !!f.querySelector('.kp-line'), opts: s ? s.options.length : 0, said: s ? s.getAttribute('aria-describedby') : null }; });
  d.kept = () => d.p.evaluate(() => { const k = Object.keys(localStorage)[0]; return k ? JSON.parse(localStorage.getItem(k)) : null; });
  d.send = async (p = d.p) => { d.posts.length = 0; await p.click('form.lform button[type=submit]'); await p.waitForTimeout(150); return d.posts[0] || null; };
  d.type = (t, p = d.p) => p.evaluate((x) => { const e = document.querySelector('form.lform textarea'); e.value += x; e.dispatchEvent(new Event('input', { bubbles: true })); }, t);
  await d.open(at);
  return d;
}
const T = {
  async locked() {
    const d = await device('both'), o = {};
    await d.p.selectOption('[name=pc]', 'w1');
    await d.open('off'); o.off = await d.st(); o.offSent = await d.send();
    await d.type(' 더'); o.keptPc = (await d.kept()).v.pc;
    await d.open('off'); o.again = await d.st();
    await d.open('both'); o.back = await d.st(); o.backSent = await d.send();
    return o;
  },
  async chosen() {
    const d = await device('both'), o = {};
    await d.p.selectOption('[name=pc]', 'w1');
    await d.open('off'); await d.p.selectOption('[name=pc]', '-'); o.now = await d.st(); o.sent = await d.send();
    await d.open('off'); o.later = await d.st();
    return o;
  },
  async cleared() {
    const d = await device('both');
    await d.p.selectOption('[name=pc]', 'w1');
    await d.open('off'); await d.p.click('.kp-x');
    return { st: await d.st(), kept: await d.kept() };
  },
  async home() {          /* 처음 값(앞 회차의 PC)도 잠겨 값 없는 보기로 선 폼 */
    const d = await device('both');
    await d.p.selectOption('[name=pc]', 'w1');
    await d.open('stuck');
    return { st: await d.st(), sent: await d.send() };
  },
  async gone() {
    const d = await device('both'), o = {};
    await d.p.selectOption('[name=pc]', 'w1');
    await d.open('other'); o.st = await d.st(); o.sent = await d.send();
    await d.open('unread'); o.unread = await d.st();
    await d.open('none'); o.none = await d.st(); o.noneSent = await d.send();
    return o;
  },
  async filled() {          /* 채운 글의 초안이 채우지 않은 폼에 */
    const d = await device('none'), o = {};
    await d.type('\n고친 줄'); o.kept = await d.kept(); o.was = (await d.st()).prompt;
    await d.open('both'); o.st = await d.st();
    await d.p.selectOption('[name=pc]', 'w1'); o.sent = await d.send();
    await d.type('\n또'); await d.open('both'); o.again = await d.st();
    await d.p.click('.kp-x'); o.cleared = await d.st(); o.clearedSent = await d.send();
    return o;
  },
  async raw() {          /* 채우지 않은 글의 초안이 채운 폼에 */
    const d = await device('both'), o = {};
    await d.type('\n고친 줄'); o.kept = await d.kept(); o.was = (await d.st()).prompt;
    await d.open('none'); o.st = await d.st(); o.sent = await d.send();
    await d.type('\n또'); await d.open('none'); o.again = await d.st(); await d.open('both'); o.both = await d.st();
    await d.open('none'); await d.p.click('.kp-x'); o.cleared = await d.st(); o.clearedSent = await d.send();
    return o;
  },
  async refused() {          /* 띄우지 못해 머리 줄로 돌아온 글(web/launch.js 의 한 벌) */
    const d = await device('both');
    await d.type('\n고친 줄'); const was = (await d.st()).prompt; await d.send();
    await d.p.evaluate(() => localStorage.clear());
    await d.open('none', '?look=busy');
    return { was, st: await d.st() };
  },
  async tabs() {          /* 다른 창에 열어 둔 폼 */
    const d = await device('both'), p = await d.tab('none');
    await d.type('\n고친 줄'); await p.waitForTimeout(200);
    const got = await d.st(p); await d.open('both'); await d.p.click('.kp-x'); await p.waitForTimeout(200);
    return { was: got, after: await d.st(p) };
  },
  async settled() {          /* 떴는지 모르던 띄우기가 정산돼 머리 줄만 조각으로 갈렸다 */
    const d = await device('wall'), o = {}, swap = (at) => d.p.evaluate((h) => { const t = document.createElement('template'); t.innerHTML = h;
      document.querySelector('.nx-line').replaceWith(t.content.querySelector('.nx-line')); }, A.forms[at]);
    const shut = () => d.p.evaluate(() => document.querySelector('form.lform .acts button[type=submit]').disabled);
    await d.p.focus('form.lform textarea'); await d.p.keyboard.press('Control+Home'); await d.p.keyboard.type('쓰던 ');
    let n = 0; d.p.on('request', () => n++);
    await swap('wall'); await d.p.waitForTimeout(200); o.still = [await shut(), n];
    await d.p.evaluate(() => document.querySelector('.nx-line .what').append(' '));
    await swap('wall2'); await d.p.waitForTimeout(300); o.asked = [await shut(), n];
    d.at = 'free'; await swap('free'); await d.p.waitForTimeout(400);
    o.st = await d.st(); o.shut = await shut(); o.n = n;
    await d.p.keyboard.type('글 '); o.typed = (await d.st()).prompt.slice(0, 5);
    await d.p.selectOption('select[name=pc]', '-'); o.sent = await d.send();
    return o;
  },
  async alone() {
    const d = await device('none'), html = () => d.p.evaluate(() => document.querySelector('form.lform').innerHTML), was = await html();
    await d.type(' 더'); const kept = await d.kept(), typed = await html();
    await d.open(); const st = await d.st(); await d.p.click('.kp-x');
    return { kept, same: [typed === was, await html() === was], st };
  },
};
for (const k of A.run) out[k] = await T[k]();
console.log(JSON.stringify(out));
await b.close();
"""


def _forms(conn):  # noqa: F811
    """이슈 하나의 접이 — 다른 PC 가 없을 때, `w1` 을 고를 수 있을 때, 잠겼을 때, 앞 회차의 PC 라 처음 값이 잠겼을 때, `w2` 만 남았을 때."""
    iid = new(conn)
    none = head(conn, iid)[1]
    signed(conn, "w1")
    there()
    both = head(conn, iid)[1]
    here, w1, w2 = ("-", "관제소 PC", ""), ("w1", "w1", AWAY), ("w2", "w2", "")
    put = lambda *a: re.sub(r'<div class="pc-f">.*?</div>', lambda _m: issues._pc_field(issues.LaunchPcs(*a)), both, flags=re.S)  # noqa: E731
    got = {"none": none, "both": both, "off": put("", "", "", (here, w1), ""), "other": put("", "", "", (here, w2), ""),
           "stuck": put("w1", AWAY, "", (here, w1), ""), "unread": none.replace('data-draft="', 'data-pc-unread data-draft="', 1)}
    assert all('name="pc"' in h and 'value="w1"' in h for k, h in got.items() if k in ("both", "off"))
    return got


def _run(tmp_path, forms, *names):
    (tmp_path / "p.json").write_text(json.dumps({"forms": forms, "keep": str(ui.KEEP_JS), "launch": str(ui.LAUNCH_JS), "run": names}), encoding="utf-8")
    f = tmp_path / "s.mjs"
    f.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(f), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180,
                       env={"PLAYWRIGHT_BROWSERS_PATH": BROWSERS, **os.environ})
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    return got[names[0]] if len(names) == 1 else got


@needs_browser
def test_정산되면_접이의_잠금도_새로_열지_않고_풀린다(conn, road, tmp_path):  # noqa: F811
    signed(conn, "w1")
    there()
    iid = old(conn, new(conn))
    card = lambda: '<div class="card id-head">' + "".join(head(conn, iid)) + "</div>"  # noqa: E731
    cut(conn, road, iid)
    wall = card()
    conn.execute("UPDATE work SET state='failed'")
    conn.commit()
    free = card()
    assert UNSURE in wall and UNSURE not in free
    o = _run(tmp_path, {"wall": wall, "wall2": wall.replace('class="what"', 'class="what" data-x', 1), "free": free}, "settled")
    assert o["still"] == [True, 0] and o["asked"] == [True, 1]          # 줄이 달라졌을 때만 묻고, 아직 못 띄우면 그대로다
    assert not o["shut"] and o["n"] == 2 and o["st"]["pc"] == "*" and o["st"]["whys"] == [f"{issues.AUTO_GOES} w1 — {sessguard.LAST_WHY}"]
    assert o["typed"] == "쓰던 글 " and o["sent"]["pc"] == "-" and o["sent"]["prompt"].startswith("쓰던 글 ")


ASK = "PC 를 고른다"
GONE = "쓰던 글의 선택(w1)은 목록에서 없어졌다 — 다시 골라라"
HOME = f"{issues.AUTO_GOES} 관제소 PC"
SHUT = "쓰던 글의 선택(w1)은 지금 고를 수 없다 — 다시 골라라"


@needs_browser
def test_그새_잠긴_PC_는_다시_고르기_전에는_못_보낸다(conn, road, tmp_path):  # noqa: F811
    got = _run(tmp_path, _forms(conn), "locked", "chosen", "cleared", "home")
    o = got["locked"]
    for st in (o["off"], o["again"]):
        assert (st["pc"], st["shown"], st["ok"], st["line"]) == ("", ASK, False, True)
        assert SHUT in st["whys"] and AWAY in st["whys"] and st["said"]
    assert o["offSent"] is None and o["keptPc"] == "w1"
    assert o["back"]["pc"] == "w1" and o["back"]["ok"] and o["back"]["prompt"].endswith(" 더") and SHUT not in o["back"]["whys"]
    assert o["backSent"]["pc"] == "w1" and o["backSent"]["prompt_raw"] == "1"
    o = got["chosen"]
    assert (o["now"]["pc"], o["now"]["ok"], o["now"]["whys"], o["now"]["opts"], o["now"]["said"]) == ("-", True, [HOME, AWAY], 3, None)
    assert o["sent"]["pc"] == "-" and o["later"]["pc"] == "-" and o["later"]["whys"] == [HOME, AWAY]
    assert got["cleared"]["st"]["pc"] == "*" and got["cleared"]["st"]["whys"] == [HOME, AWAY] and got["cleared"]["kept"] is None
    st = got["home"]["st"]
    assert got["home"]["sent"] is None and (st["pc"], st["shown"], st["opts"], st["line"]) == ("", ASK, 4, True) and st["whys"] == [SHUT, AWAY]


@needs_browser
def test_없어진_PC_도_다시_고르게_하고_칸이_없으면_어디서_뜨는지_말한다(conn, road, tmp_path):  # noqa: F811
    o = _run(tmp_path, _forms(conn), "gone")
    assert (o["st"]["pc"], o["st"]["shown"], o["st"]["ok"]) == ("", ASK, False) and GONE in o["st"]["whys"] and o["sent"] is None
    assert o["unread"]["whys"] == ["쓰던 글에서 고른 PC(w1)를 지금 고를 수 있는지 못 읽었다 — 새로 열어 「PC」 칸을 보고 띄워라"]
    assert o["none"]["whys"] == ["쓰던 글에서 고른 PC(w1)는 목록에서 없어졌다 — 관제소 PC 에서 뜬다"] and "pc" not in o["noneSent"]


@needs_browser
def test_발사문의_초안은_제_표지를_지닌다(conn, road, tmp_path):  # noqa: F811
    forms = _forms(conn)
    here = prompt_pieces.paths()["wd_bin"] + "/issue-close"
    got = _run(tmp_path, forms, "filled", "raw", "refused", "tabs")
    o = got["filled"]
    assert here in o["was"] and set(o["kept"]["v"]) == {"prompt"}          # 이 판 앞에 남긴 초안과 같은 꼴이다
    assert o["st"]["prompt"] == o["was"] and not o["st"]["raw"] and "prompt_raw" not in o["sent"] and o["sent"]["pc"] == "w1"
    assert o["again"]["prompt"] == o["was"] + "\n또" and not o["again"]["raw"]
    assert o["cleared"]["prompt"] == textarea(forms["both"]) and o["clearedSent"]["prompt_raw"] == "1"
    o = got["raw"]
    assert "{wd_bin}/issue-close" in o["was"] and o["kept"]["v"] == {"prompt": o["was"], "prompt_raw": "1"}
    assert o["st"]["prompt"] == o["was"] and o["sent"]["prompt_raw"] == "1"
    assert o["again"]["prompt"] == o["both"]["prompt"] == o["was"] + "\n또" and o["again"]["raw"] and o["both"]["raw"]
    assert o["cleared"]["prompt"] == textarea(forms["none"]) and "prompt_raw" not in o["clearedSent"]
    assert got["refused"]["st"]["prompt"] == got["refused"]["was"] and got["refused"]["st"]["raw"]
    assert got["tabs"]["was"]["raw"] and "{wd_bin}/issue-close" in got["tabs"]["was"]["prompt"]
    assert not got["tabs"]["after"]["raw"] and here in got["tabs"]["after"]["prompt"]


@needs_browser
def test_다른_PC_가_없으면_남기는_글과_폼이_그대로다(conn, tmp_path):  # noqa: F811
    o = _run(tmp_path, {"none": head(conn, new(conn))[1]}, "alone")
    assert set(o["kept"]) == {"v", "at", "base"} and set(o["kept"]["v"]) == set(o["kept"]["base"]) == {"prompt"}
    assert o["same"] == [True, True] and o["st"]["line"] and not o["st"]["raw"] and o["st"]["whys"] == []


# ── 서버 ──────────────────────────────────────────────────────────────────

def _far(conn):  # noqa: F811
    """다른 PC 가 없을 때 그린 폼에서 고친 글과 그 지문. 그 뒤 `w1` 이 섰다."""
    iid = new(conn)
    was = issues._launch_textarea(tracker.get(conn, iid))
    signed(conn, "w1")
    there()
    return iid, textarea(was) + "\n고친 <줄>", hidden(was, "prompt_base")[0]


def _forms_of(page):
    """화면의 폼 → {단추 글: 보낼 값}."""
    out = {}
    for body in re.findall(r'<form action="/issues/\d+/session"[^>]*>(.*?)</form>', page, re.S):
        label = re.sub(r"<span.*?</span>|<[^>]+>", "", re.search(r"<button.*?</button>", body, re.S).group(0)).strip()
        out[label] = {html.unescape(k): [html.unescape(v)] for k, v in re.findall(r'<input type="hidden" name="([^"]*)" value="([^"]*)">', body)}
    return out


SWAP, KEEP = "w1 의 자리로 바꿔 띄우기", "관제소 PC 에 그대로 띄우기"
MINE = "\n고친 <줄> {wd_bin} 과 {{wd_dir}} 과 ${wd_foo}"


def _w1(road):  # noqa: F811
    """w1 이 제 자리로 채운 발사문."""
    return prompt_pieces.fill_machine(sent(road), {**prompt_pieces.paths(), "wd_bin": "/W1/bin", "wd_dir": "/W1/code"})


def test_관제소_PC_의_자리가_적힌_글은_바뀔_곳을_보이고_누르면_바꿔_띄운다(conn, road):  # noqa: F811
    iid, text, base = _far(conn)
    here = prompt_pieces.paths()["wd_bin"]
    near = prompt_pieces.paths()["wd_dir"] + "-personal"
    text = text.removesuffix("\n고친 <줄>") + MINE + f"\n{here}/issue-log 7 와 {near}/x 와 /mnt{here}/y"
    old(conn, iid)          # 안 골라도 w1 에 뜬다
    for kw in ({"pc": "w1"}, {}, {"pc": "w1", "quick": "1", "fold": "1", "pf_seen": "unreach"}, {"pc": "w1", "stop_first": "1", "model": "sonnet"}):
        stop = "멈추고 " if kw.get("stop_first") else ""
        f = form(prompt=text.replace("\n", "\r\n"), prompt_base=base, **kw)
        code, page, loc = issues.handle_session_launch(iid, f)
        assert (code, loc) == (409, "") and road.did == [] and "비우기" not in page, kw
        got = _forms_of(page)
        assert set(got) == {stop + SWAP, stop + KEEP}, kw
        got = {k.removeprefix(stop): v for k, v in got.items()}
        assert got[SWAP]["pc"] == ["w1"] and got[KEEP]["pc"] == ["-"] and "to_places" not in got[KEEP]
        for g in got.values():
            assert {k: v for k, v in g.items() if k in f and k != "pc"} == {k: v for k, v in f.items() if k != "pc"}, kw
    assert page.count("<mark") == text.count(here + "/") - 1 and f"{here} — {page.count('<mark')}곳" in page
    code, _page, loc = issues.handle_session_launch(iid, _forms_of(page)[stop + SWAP])
    assert code == 200 and loc and len(road.did) == 1
    got = _w1(road)
    assert "{wd_bin}/issue-close" in sent(road) and "/W1/bin/issue-close" in got and "/W1/bin/issue-log 7" in got
    assert MINE in got and f"{near}/x 와 /mnt{here}/y" in got and here + "/issue-close" not in got


def test_채운_글을_안_채운_폼에_붙여도_묻는다(conn, road):  # noqa: F811
    iid, text, _base = _far(conn)
    here = prompt_pieces.paths()["wd_bin"]
    raw = issues._launch_textarea(tracker.get(conn, iid))
    f = form(pc="w1", prompt=text + "\n{wd_bin}/issue-close 는 원래 줄", prompt_base=hidden(raw, "prompt_base")[0], prompt_raw="1")
    code, page, _loc = issues.handle_session_launch(iid, f)
    assert code == 409 and road.did == []
    assert issues.handle_session_launch(iid, _forms_of(page)[SWAP])[2]
    assert here not in _w1(road) and "/W1/bin/issue-close 는 원래 줄" in _w1(road) and "고친 <줄>" in _w1(road)


def test_이슈_본문이_적은_경로는_묻지도_바꾸지도_않는다(conn, road):  # noqa: F811
    signed(conn, "w1")
    there()
    iid = new(conn)
    here = prompt_pieces.paths()["wd_bin"]
    tracker.update(conn, iid, body=f"{here}/deploy-console 이 진다")
    raw = issues._launch_textarea(tracker.get(conn, iid))
    f = form(pc="w1", prompt=textarea(raw) + "\n덧붙임", prompt_base=hidden(raw, "prompt_base")[0], prompt_raw="1")
    assert issues.handle_session_launch(iid, f)[2]
    assert f"{here}/deploy-console 이 진다" in _w1(road) and "덧붙임" in _w1(road)


def test_확인_화면을_거쳐도_바꾸기로_한_것이_남는다():
    assert hidden(issues._resubmit(form(to_places="1")), "to_places") == ["1"] and "to_places" not in issues._resubmit(form())


def test_묻는_동안에는_저장소를_안_정한다(conn, road, monkeypatch):  # noqa: F811
    iid, text, base = _far(conn)
    picked = []
    monkeypatch.setattr(issues, "_pick_on_launch", lambda *a: picked.append(1) or "")
    code, page, _loc = issues.handle_session_launch(iid, form(pc="w1", prompt=text, prompt_base=base, repo="aa"))
    assert code == 409 and picked == [] and _forms_of(page)[SWAP]["repo"] == ["aa"]


def test_등록부를_못_읽었으면_없어졌다고_안_한다(conn, road, monkeypatch):  # noqa: F811
    iid = new(conn)
    assert "data-pc-unread" not in head(conn, iid)[1]
    signed(conn, "w1")
    there()
    assert "data-pc-unread" not in head(conn, iid)[1]
    monkeypatch.setattr(issues, "launch_pcs", lambda *a, **k: None)
    assert "data-pc-unread" in head(conn, iid)[1]


def test_자리가_없는_글과_관제소_PC_로_가는_글은_그대로_간다(conn, road, local):  # noqa: F811
    iid, text, base = _far(conn)
    assert issues.handle_session_launch(iid, form(pc="w1", prompt="내 말만 적었다 curl", prompt_base=base))[2]
    assert "내 말만 적었다 curl" in sent(road)
    iid, text, base = _far(conn)
    assert issues.handle_session_launch(iid, form(pc="-", prompt=text, prompt_base=base))[2]
    assert len(road.did) == 1 and len(local) == 1


_CONFLICT_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
import http from 'http';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), out = {};
const feel = '<script>window.esqFeel={K:{note:1,buzz:1},buzz(){}};</script>';
let next = [];          /* 낸 차례대로의 답 — 'conflict' 는 그 자리에서 그린 409, 그 밖은 돌려보낼 주소 */
const srv = http.createServer((q, r) => {
  const page = (code, body) => { r.writeHead(code, { 'content-type': 'text/html; charset=utf-8' }); r.end(body); };
  if (q.method === 'POST') {
    q.resume();
    q.on('end', () => { const to = next.shift(); if (to === 'conflict') return page(409, `${feel}${A.conflict}<script>${A.keep}</script>`);
      r.writeHead(302, { location: to }); r.end(); });
    return;
  }
  if (!q.url.startsWith('/issues/7')) return page(404, '');
  page(200, `<!doctype html>${A.form}${feel}<script>${A.keep}</script><script>${A.launch}</script>`);
});
await new Promise((ok) => srv.listen(0, '127.0.0.1', ok));
const at = `http://127.0.0.1:${srv.address().port}/issues/7`;
const b = await chromium.launch();
for (const [name, then] of [['ok', '/issues/7?launched=abcd'], ['fail', '/issues/7#launch'], ['back', null], ['hop', '/issues/7?launched=abcd']]) {
  const ctx = await b.newContext(), p = await ctx.newPage();
  ctx.setDefaultTimeout(5000);
  next = ['conflict', then];
  const open = () => p.evaluate(() => { document.querySelector('.lfold').open = true; });
  await p.goto(at); await open();
  await p.focus('form.lform textarea'); await p.keyboard.press('Control+End'); await p.keyboard.type(' 고친');
  await Promise.all([p.waitForURL(at + '/session'), p.click('form.lform button[type=submit]')]);
  const swap = p.getByRole('button', { name: A.swap });
  await swap.waitFor();
  /* 같은 탭의 다른 칸(데스크톱 셸)에서 다른 이슈 상세의 launch.js 가 그사이 돈다 */
  if (name === 'hop') await p.evaluate(() => new Promise((ok) => { const f = document.createElement('iframe'); f.onload = ok; f.src = '/issues/78'; document.body.appendChild(f); }));
  if (then) await Promise.all([p.waitForURL('http://127.0.0.1:*' + then), swap.click()]);
  else await Promise.all([p.waitForURL(at), p.click('a[href="/issues/7"]')]);
  await p.waitForLoadState('load'); await open();
  out[name] = await p.evaluate(() => ({ kept: Object.entries(localStorage).filter(([k]) => k.startsWith('wd.draft')).map(([, v]) => JSON.parse(v).v.prompt),
    prompt: document.querySelector('form.lform textarea').value }));
  await ctx.close();
}
console.log(JSON.stringify(out));
await b.close();
srv.close();
"""


@needs_browser
def test_거절_화면에서_눌러_뜨면_초안이_지워지고_못_뜨거나_돌아오면_남는다(conn, road, tmp_path):  # noqa: F811
    iid, text, base = _far(conn)
    code, conflict, _loc = issues.handle_session_launch(iid, form(pc="w1", prompt=text, prompt_base=base))
    assert code == 409
    fold = head(conn, iid)[1].replace(f"/issues/{iid}/", "/issues/7/")
    data = {"form": fold, "conflict": conflict.replace(f"/issues/{iid}", "/issues/7"), "swap": SWAP,
            "keep": str(ui.KEEP_JS), "launch": str(ui.LAUNCH_JS)}
    (tmp_path / "c.json").write_text(json.dumps(data), encoding="utf-8")
    f = tmp_path / "c.mjs"
    f.write_text(_CONFLICT_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(f), str(tmp_path / "c.json")], capture_output=True, text=True, timeout=180,
                       env={"PLAYWRIGHT_BROWSERS_PATH": BROWSERS, **os.environ})
    assert p.returncode == 0, p.stderr
    o = json.loads(p.stdout.strip().splitlines()[-1])
    for name in ("ok", "hop"):
        assert o[name]["kept"] == [] and not o[name]["prompt"].endswith(" 고친"), name
    for name in ("fail", "back"):
        assert len(o[name]["kept"]) == 1 and o[name]["kept"][0].endswith(" 고친") and o[name]["prompt"] == o[name]["kept"][0], name
