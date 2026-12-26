"""파일 보기 머리(이슈 #2310 판 1, 시안 C 판단 3·12·13·21) — 폰은 경로와 보기 단추 한 줄 다음이 본문이고 동작은 떠 있는 메뉴의
「이 화면」 칸(이슈 #20111 판 3 — 머리 「더 보기」 판을 걷었다).

동작을 두 벌 그리지 않으므로 마크업은 링크가 한 번씩만 있는지, 칸의 표식(`data-pact`)이 맞는지를 보고, 한 줄·앞 말줄임·칸이 가는
곳은 진짜 브라우저(Playwright)로 잰다."""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import codeview  # noqa: E402
import remotebranch  # noqa: E402
import ui  # noqa: E402
from helpers import inline_assets  # noqa: E402
from test_code_range_follow import _get, _push, rc  # noqa: E402,F401 — 원격 브랜치 픽스처
from test_codecache import _commit, _g  # noqa: E402
from test_codeview import changes_wt, repo  # noqa: E402,F401 — 픽스처
from test_shell_2308 import PHONE_TOUCH, PW, _blocks, _decls, _rule, needs_browser  # noqa: E402

pytestmark = pytest.mark.usefixtures("code_server_base")

A_SIZE = len(b"class A {\n  int getName() { return 2; }\n}\n")


def _page(path, q=None):
    codeview._BRANCH_MAP_CACHE.clear()
    r = codeview.handle(path, q or {})
    assert r.code == 200, (r.code, str(r.body)[-600:])
    return r.body


def _head(body):
    """파일 머리 카드 — `(카드 클래스, 경로 HTML, .meta HTML, .acts HTML)`."""
    m = re.search(r'<div class="(card filehead[^"]*)"><div class="crumbs">(.*?)</div><p class="meta">(.*?)</p>'
                  r'<div class="acts">(.*?)</div>', body, re.S)
    assert m
    return m.groups()


def _rows(acts):
    """칸이 될 글 — 동작 무리 둘의 링크·단추 글자(문서 순서)."""
    groups = re.split(r'<span class="agrp[^"]*" role="group" aria-label="[^"]*">', acts)[1:]
    assert len(groups) == 2
    return [re.sub(r'<span class="msr".*?</span>|<[^>]+>', "", x).strip()
            for g in groups for x in re.findall(r'<(?:a|button)\b.*?</(?:a|button)>', g, re.S)]


def _sub(body):
    return re.sub(r"<[^>]+>", "", re.search(r'<p class="sub">(.*?)</p>', body).group(1))


# ── 마크업 ──────────────────────────────────────────────────────────────

def _here(body):
    """떠 있는 메뉴 「이 화면」 칸의 대신 누를 열쇠(문서 순서 — `ui.seat` 자리)."""
    i = body.index('<div class="fabsec fabhere"')
    return re.findall(r'data-fab-pact="([a-z]+)"', body[i:body.index('<label class="fabmain"', i)])


def test_acts_are_the_floating_menu_cells(repo):
    body = _page("/code/edge/main/blob/src/A.java")
    cls, _c, _m, acts = _head(body)
    assert cls == "card filehead titled" and "data-more" not in acts
    assert _rows(acts) == ["기록", "문자열 기록", "직전 diff", "원문", "이 폴더 검색", "편집↗"]
    assert re.findall(r'data-pact="([a-z]+)"', acts) == ["log", "pick", "diff", "raw", "dir", "edit"]
    assert acts.index('class="seg"') < acts.index('class="agrp"')        # 보기 단추는 칸이 안 된다
    assert sorted(_here(body)) == sorted(["ask", "log", "pick", "diff", "raw", "dir", "edit"])
    assert body.count('href="/code/edge/main/log/src/A.java') == 1        # 동작을 두 벌 그리지 않는다


def test_every_file_screen_has_the_cells(repo):
    for act in ("blob", "log", "blame", "pick", "diff"):
        body = _page(f"/code/edge/main/{act}/src/A.java")
        assert "log" in _here(body) and "topmore" not in body, act


def test_binary_has_no_view_buttons_but_keeps_the_cells(repo):
    for p in ("img/x.png", "bin/blob.bin"):
        body = _page(f"/code/edge/main/blob/{p}")
        _cls, _c, _m, acts = _head(body)
        assert 'class="seg"' not in acts
        assert _rows(acts) == ["기록", "직전 diff", "원문", "이 폴더 검색"]
        assert sorted(_here(body)) == ["diff", "dir", "log", "raw"]


def test_uncommitted_new_file_has_no_commit_actions(changes_wt):
    _cls, _c, meta, acts = _head(_page("/code/edge/feat/blob/new.txt"))
    assert _rows(acts) == ["원문", "이 폴더 검색", "편집↗"]
    assert '<span class="fwt"><span class="wtstate"' in meta


def test_gone_file_has_the_sheet_and_no_size(changes_wt):
    _repo, work = changes_wt
    (work / "src/keep.py").unlink()
    body = _page("/code/edge/feat/blob/src/keep.py")
    cls, _c, meta, _acts = _head(body)
    assert "작업 트리에서 지웠다" in body and _here(body) and cls == "card filehead titled"
    assert _sub(body) == "EdgeSquare · feat" and "이 시점엔 없음" in meta


def test_remote_branch_form_is_a_sheet_row(rc):
    _push(rc, {"src/a.txt": "1\n"})
    acts = _head(_get("blob", "src/a.txt"))[3]
    tools = acts[acts.index('class="agrp tools"'):]
    assert 'data-pact="rv"' in tools and '<form method="post" action="/o/remote-view/edge/switch"' in tools
    assert _rows(acts)[-1] == "원격 보기 바꿔 이 파일 열기" and "rv" in _here(_get("blob", "src/a.txt"))


def test_subtitle_carries_size_and_lines(repo):
    assert _sub(_page("/code/edge/main/blob/src/A.java")) == f"EdgeSquare · main · {A_SIZE} B · 3줄"
    assert _sub(_page("/code/edge/main/blob/img/x.png")) == "EdgeSquare · main · 9 B"        # 줄 수가 없는 파일
    assert _sub(_page("/code/edge/main/log/src/A.java")) == "EdgeSquare · main · A.java"     # 하위 화면은 그대로


def test_only_the_file_view_marks_its_title_as_the_file_name(repo):
    """쪽 제목이 파일 이름인 화면만 `titled` — 폰은 그때만 경로 끝 마디를 감춘다. 하위 화면은 제목이 화면 이름이라 남긴다."""
    for act in ("log", "blame", "pick", "diff"):
        assert _head(_page(f"/code/edge/main/{act}/src/A.java"))[0] == "card filehead", act
    assert _head(_page("/code/edge/main/diff/src/A.java", {"a": ["main"], "b": ["feature/x"]}))[0] == "card filehead"
    assert _head(_page("/code/edge/main/blob/doc/r.md", {"v": ["src"]}))[0] == "card filehead titled"


def test_path_is_isolated_left_to_right(repo):
    crumbs = _head(_page("/code/edge/main/blob/src/A.java"))[1]
    assert re.fullmatch(r'<bdi dir="ltr">.*<b>A\.java</b></bdi>', crumbs)


def test_worktree_state_is_its_own_part_of_the_meta_line(changes_wt):
    """폰은 브랜치·sha·크기를 감추고 작업 트리 상태만 남긴다 — 데스크톱에서 읽히는 글자는 종전 그대로다."""
    _repo, work = changes_wt
    sha, size = _g(work, "rev-parse", "feat")[:10], len("# 제목\n\n본문 고침\n".encode())
    meta = _head(_page("/code/edge/feat/blob/doc/r.md"))[2]
    base, wt = re.fullmatch(r'<span class="fbase">(.*)</span><span class="fwt">(.*)</span>', meta).groups()
    assert re.sub(r"<[^>]+>", "", meta) == f"feat {sha} · {size} B · 3줄 · 작업 트리 · 미커밋 · 방금 갱신 · 커밋본 보기"
    assert base.endswith(" · ") and wt.startswith('<span class="wtstate"')
    assert '<span class="fwt"><a ' in _head(_page("/code/edge/feat/blob/doc/r.md", {"wt": ["0"]}))[2]
    assert "fwt" not in _head(_page("/code/edge/main/blob/doc/r.md"))[2]


def test_failed_worktree_lookup_stays_on_the_phone(changes_wt, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("git 이 죽었다")
    monkeypatch.setattr(codeview, "_wt_view", boom)
    assert re.search(r'<span class="fwt">.*작업 트리 조회 실패.*git 이 죽었다', _head(_page("/code/edge/feat/blob/doc/r.md"))[2])


def test_reading_width_is_only_for_rendered_md(repo):
    assert _rule(ui.CSS, ".mdread>.md")["max-width"] == "880px"
    # 줄 닻·머리글 id 로 닿은 블록(이슈 #20571) — `.mdread` 범위 안에서만 칠하고 맨 위에 붙지 않게 간격을 둔다
    assert _rule(ui.CSS, ".mdread .mdln,.mdread :is(h3,h4,h5,h6)[id]")["scroll-margin-top"] == "16px"
    hit = _rule(ui.CSS, ".mdread :is(p,li,blockquote,h3,h4,h5,h6):has(>.mdln:target),.mdread :is(h3,h4,h5,h6):target")
    assert hit["background"] == "var(--mark-bg)"
    assert _page("/code/edge/main/blob/doc/r.md").count('class="card mdread"') == 1
    for p in ("src/A.java", "data/d.json", "data/t.csv", "notes.txt", "img/x.png"):
        assert "mdread" not in _page(f"/code/edge/main/blob/{p}"), p
    assert "mdread" not in _page("/code/edge/main/blame/doc/r.md")


def test_worktree_md_keeps_the_swap_marks(changes_wt):
    assert 'class="card wtcode wtmd mdread"' in _page("/code/edge/feat/blob/doc/r.md")


# ── 꼴 ──────────────────────────────────────────────────────────────────

def test_phone_rules_live_in_the_phone_query_and_spare_the_panel(repo):
    phone = "".join(_blocks(ui.CSS, PHONE_TOUCH))
    hide = "body:not(.nochrome,.slot) .filehead .agrp"
    assert ui.CSS.count(hide + "{display:none}") == 1 and _decls(phone, hide)["display"] == "none"
    assert _decls(phone, ".filehead .crumbs")["direction"] == "rtl"
    assert _decls(phone, ".filehead.titled .crumbs b")["display"] == "none"
    # 동작을 본문에 되살리는 줄은 스크립트가 없을 때만이고 같은 폰 판정 안이다
    ns = re.findall(r"<noscript>.*?</noscript>", _page("/code/edge/main/blob/src/A.java"))
    ns = [x for x in ns if "filehead" in x]
    assert len(ns) == 1 and PHONE_TOUCH in ns[0] and ".agrp{display:" in ns[0] and ".fabhere{display:none" in ns[0]


# ── 브라우저 ────────────────────────────────────────────────────────────

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = { m: {} };
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
const b = await chromium.launch();
async function open(name, opts){
  const ctx = await b.newContext(opts), seen = [];
  await ctx.route('**/*', (route) => {
    const req = route.request(), u = new URL(req.url()), nav = req.isNavigationRequest();
    if (nav && u.pathname !== '/start') seen.push(req.method() + ' ' + decodeURIComponent(u.pathname));
    if (u.origin !== ORIGIN) return route.fulfill({ status: 200, body: '' });
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: u.pathname === '/start' ? P[name] : '<p>away</p>' });
  });
  const page = await ctx.newPage(); await page.goto(ORIGIN + '/start');
  return { ctx, page, seen };
}
function look(){
  const q = (s) => document.querySelector(s), de = document.documentElement;
  const R = (e) => { if (!e) return null; const r = e.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; };
  const cr = q('.filehead .crumbs'), box = R(cr), seg = q('.filehead .seg'), y = (box.t + box.b) / 2;
  const links = [...cr.querySelectorAll('a')].map((a) => { const r = R(a), x = (Math.max(r.l, box.l) + r.r) / 2;
    return { t: a.textContent, l: r.l, r: r.r, x, y, hit: document.elementFromPoint(x, y) === a }; });
  const md = q('.mdread > .md'), code = q('.card > .code');
  return { over: de.scrollWidth - de.clientWidth, head: R(q('.filehead')), box, seg: R(seg), links, text: cr.textContent,
    leaf: R(cr.querySelector('b')).w, agrp: [...document.querySelectorAll('.filehead .agrp')].filter((e) => e.getClientRects().length).length,
    segH: seg ? Math.min(...[...seg.children].map((a) => a.getBoundingClientRect().height)) : 0,
    base: R(q('.fbase')).w, wt: R(q('.fwt')), here: !!(q('.fabhere') && getComputedStyle(q('.fabhere')).display !== 'none'),
    md: R(md), mdScroll: md && [...md.querySelectorAll('.mdt,pre')].map((e) => e.scrollWidth - e.clientWidth), code: code && R(code.parentNode) };
}
/* 「여기서 묻기」 단추 밑에 깔린 글(이슈 #20738) — 둘째 줄이 짧을 때와, 상태 글이 붙어 길어졌을 때 */
function covered(){
  const btn = document.querySelector('.filehead .askopen'), meta = document.querySelector('.filehead .meta');
  if (!btn || !btn.getClientRects().length) return null;
  btn.querySelector('.msr').style.cssText = 'width:17px;overflow:hidden';      /* 여기엔 아이콘 폰트가 없어 이름이 글자로 선다 */
  const under = () => { const a = btn.getBoundingClientRect(), out = [];
    for (const e of [document.querySelector('.filehead .crumbs'), meta, document.querySelector('.filehead .acts')]) {
      const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
      for (let t; (t = w.nextNode());) { if (!t.data.trim() || t.parentElement.closest('style')) continue;
        const r = document.createRange(); r.selectNodeContents(t);
        for (const q of r.getClientRects()) if (q.width && q.left < a.right && q.right > a.left && q.top < a.bottom && q.bottom > a.top) out.push(t.data.trim().slice(0, 20)); } }
    return out; };
  const now = under(); meta.append(' · 커밋본 — 다른 PC 가 닿지 않는다'.repeat(8)); return { now, long: under() };
}
try {
  const W = { phone: PHONE, nojs: { ...PHONE, javaScriptEnabled: false }, m390: { viewport: { width: 390, height: 844 } }, desk: { viewport: { width: 1600, height: 900 } } };
  for (const name of Object.keys(P)) for (const [k, o] of Object.entries(W)) {
    const { ctx, page } = await open(name, o); out.m[name + '_' + k] = await page.evaluate(look);
    (out.cover ||= {})[name + '_' + k] = await page.evaluate(covered); await ctx.close(); }
  /* 앞이 잘린 경로에서 보이는 마지막 폴더를 손가락으로 누른다 */
  { const { ctx, page, seen } = await open('deep', PHONE), l = (await page.evaluate(look)).links.pop();
    await page.touchscreen.tap(l.x, l.y); await page.waitForURL((u) => u.pathname !== '/start'); out.crumbTap = seen; await ctx.close(); }
  /* 떠 있는 메뉴의 「이 화면」 칸 — 칸마다 본문의 원래 링크·폼이 가는 곳으로 한 번 간다 */
  { const { ctx, page } = await open('remote', PHONE);
    await page.tap('label.fabmain'); await page.waitForTimeout(400);
    out.sheet = await page.evaluate(() => { const cells = [...document.querySelectorAll('.fabhere .fabact')];
      return { rows: cells.map((c) => c.querySelector('.fabn').textContent), keys: cells.map((c) => c.getAttribute('data-fab-pact')),
        want: Object.fromEntries([...document.querySelectorAll('.filehead [data-pact]:not(.askopen)')].map((e) => [e.getAttribute('data-pact'),
          e.matches('button') ? 'POST ' + new URL(e.form.action).pathname : 'GET ' + decodeURIComponent(new URL(e.href).pathname)])) }; });
    await ctx.close(); }
  out.rows = [];
  for (const k of out.sheet.keys) {
    if (k === 'ask') continue;                    /* 가는 곳이 없는 칸 — 판이 그 자리에서 선다(tests/live/herask.mjs) */
    const { ctx, page, seen } = await open('remote', PHONE);
    await page.tap('label.fabmain'); await page.waitForTimeout(400); await page.tap(`.fabhere [data-fab-pact="${k}"]`);
    for (let n = 0; n < 100 && !seen.length; n++) await page.waitForTimeout(50);
    out.rows.push([k, seen]); await ctx.close();
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""

DEEP = "src/한글 폴더/.hidden.d/아주-긴-이름의-폴더-하나/gamma/M.py"
LONG_BR = "worktree-i2310-a-very-long-branch-name-for-the-header-subtitle-check"
WIDE_MD = ("# 제목\n\n" + "긴 문단 " * 200 + "\n\n| " + " | ".join(f"넓은 열 이름 {i}" for i in range(16)) + " |\n|" + "---|" * 16
           + "\n| " + " | ".join("값" for _ in range(16)) + " |\n\n```\n" + "x" * 400 + "\n```\n")


def _shots(changes_wt, tmp_path, monkeypatch):
    """브라우저 한 번에 모든 장면을 돈다."""
    root, work = changes_wt
    _g(work, "branch", "-m", LONG_BR)
    _commit(work, "깊은 파일", **{DEEP: "x = 1\n" * 50, "wide.md": WIDE_MD})
    _commit(root, "원격 몫", **{DEEP: "x = 1\n" * 50})
    _g(root, "update-ref", "refs/remotes/origin/mate", "main")
    (work / "wide.md").write_text(WIDE_MD + "\n미커밋\n")
    remotebranch.invalidate()
    urls = {"md": (f"/code/edge/{LONG_BR}/blob/wide.md", {}), "deep": (f"/code/edge/{LONG_BR}/blob/{DEEP}", {"wt": ["0"]}),
            "log": (f"/code/edge/{LONG_BR}/log/{DEEP}", {}), "png": ("/code/edge/main/blob/img/logo.png", {}),
            "remote": (codeview.url("edge", "origin/mate", "blob", DEEP), {})}
    pages = {name: inline_assets(_page(u, q)) for name, (u, q) in urls.items()}
    monkeypatch.setattr(ui, "chrome_on", lambda: False)
    pages["panel"] = inline_assets(_page(*urls["md"]))
    (tmp_path / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    js = tmp_path / "head.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "pages.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_in_a_real_browser(changes_wt, tmp_path, monkeypatch):
    out = _shots(changes_wt, tmp_path, monkeypatch)
    _check_phone_head(out["m"])
    assert out["crumbTap"] == [f"GET /code/edge/{LONG_BR}/tree/" + DEEP.rsplit("/", 1)[0]]
    _check_sheet(out)
    _check_ask_button(out["cover"])
    _check_reading_width(out["m"]["md_desk"], out["m"]["deep_desk"])


def _check_phone_head(m):
    assert {k: v["over"] for k, v in m.items() if v["over"]} == {}                   # 어느 폭, 패널, 긴 브랜치에서도 문서 넘침 0
    for name in ("md", "deep", "log", "png", "remote"):
        x = m[f"{name}_phone"]
        assert x["agrp"] == 0 and x["here"] and x["base"] == 0, name
        assert x["box"]["h"] == 44, name                                           # 경로는 한 줄
        if x["seg"]:                                                               # 보기 단추는 같은 줄이고 안 겹친다
            assert x["segH"] >= 44 and x["seg"]["t"] < x["box"]["b"] and x["box"]["r"] <= x["seg"]["l"], name
        assert m[f"{name}_nojs"]["agrp"] == 2 and not m[f"{name}_nojs"]["here"], name   # 스크립트가 없으면 동작이 본문에
        for w in ("m390", "desk"):
            y = m[f"{name}_{w}"]
            assert y["agrp"] == 2 and not y["here"] and y["base"] > 0 and y["leaf"] > 0, (name, w)
    assert m["png_phone"]["head"]["h"] < 60 and m["log_phone"]["head"]["h"] < 60
    assert m["png_phone"]["box"]["w"] > 330                                        # 나눔 단추가 없으면 경로가 폭 전부
    assert m["panel_phone"]["agrp"] == 2 and not m["panel_phone"]["here"]          # 패널은 동작이 본문에 남는다
    assert m["md_phone"]["wt"]["h"] < 32 and m["md_phone"]["wt"]["w"] > 100        # 작업 트리 상태 한 줄
    # 앞 말줄임 — 마디는 왼쪽부터 제 차례이고 끝이 보이며 앞이 잘린다. 파일 이름은 파일 보기에서만 감춘다
    for name in ("deep", "log", "remote"):
        x = m[f"{name}_phone"]
        ls = [(a["l"], a["r"]) for a in x["links"]]
        assert x["text"] == "EdgeSquare/" + DEEP and [a["t"] for a in x["links"]] == ["EdgeSquare"] + DEEP.split("/")[:-1]
        assert all(p[1] <= n[0] + 1 for p, n in zip(ls, ls[1:])) and ls[0][0] < x["box"]["l"], name
        assert x["links"][-1]["hit"] and x["links"][-1]["r"] <= x["box"]["r"] + 1, name
        assert (x["leaf"] > 0) == (name == "log")


def _check_sheet(out):
    """칸은 본문 링크가 가는 곳으로 한 번 간다 — 원격 보기는 POST 폼 하나. 칸 자리는 `ui.seat`(앞 넷이 아랫줄, 첫째가 오른쪽 끝)."""
    s = out["sheet"]
    assert s["rows"] == ["원격 보기", "이 폴더 검색", "원문", "직전 diff", "문자열 기록", "기록", "여기서 묻기"]
    assert out["rows"] == [[k, [s["want"][k]]] for k in s["keys"] if k != "ask"] and s["want"]["rv"] == "POST /o/remote-view/edge/switch"


def _check_ask_button(cover):
    """마우스 창에서 단추가 글을 덮지 않는다(이슈 #20738). 폰은 단추가 없다."""
    for name in ("md", "deep", "remote"):
        assert cover[f"{name}_phone"] is None, name
        for w in ("m390", "desk"):
            assert cover[f"{name}_{w}"] == {"now": [], "long": []}, (name, w)


def _check_reading_width(d, c):
    """렌더만 880px, 왼쪽 맞춤이고 넓은 표와 코드 블록은 제 안에서 구른다. 코드 카드는 폭 전부다."""
    assert d["md"]["w"] == 880 and d["md"]["l"] - d["head"]["l"] < 20
    assert len(d["mdScroll"]) == 2 and all(x > 0 for x in d["mdScroll"])
    assert c["code"]["w"] == c["head"]["w"] > 1000
