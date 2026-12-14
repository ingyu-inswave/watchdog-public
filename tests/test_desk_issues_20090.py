"""데스크톱 이슈 화면(이슈 #20090) — 판 머리 「대화」 바로 가기, 정보를 고른 링크의 표지(`#info`), 산 세션 이슈의 정보 면이
대화로 넘기는 규칙(`talkview.INFO_GO_JS`), 이슈 없는 세션 판의 동작 줄.

넓은 화면 올림 선택을 걷은 것과 폭마다 행 주소를 돌리지 않는 것은 `test_keys.test_flow_js_contract_strings`, 행 누름·두 번
누름·Enter 의 갈 곳은 `test_flow_click_js`, 누르면 대화인 행과 밀기 행(`had_session`)은 `test_swipe_go_2376` 이 잰다."""
import json
import os
import re
import subprocess

import pytest
from helpers import new_issue
from test_decpanel_js import PW, needs_browser
from test_flow_page import NOW, _issue, _rows, _sess

import flow_view as fv
import sessionlist as sl
import talkview
import tracker
import ui


@pytest.fixture
def no_sessions(monkeypatch):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


# ── 정보를 고른 링크의 표지 ──────────────────────────────────────────────────

def test_info_mark_sits_on_every_link_that_chose_the_info_face(monkeypatch):
    """정보 탭·폰 머리 제목·⋮ 「정보」·서랍 「정보」 — 대화 면 머리의 정보 링크는 다 표지를 단다. 대화 탭은 안 단다."""
    assert talkview.INFO_MARK == "#info"
    nav = talkview.faces_nav(5, [], {}, current="talk")
    assert '<a href="/issues/5#info">정보</a>' in nav and 'href="/issues/5/talk"' in nav
    assert 'href="/issues/5#info"' in talkview._bar_html(5, "제목")
    assert 'href="/issues/5#info"' in talkview._drawer_html(5, None, False)
    a = dict(re.findall(r'(data-go-\w+)="([^"]*)"', fv.swipe_go_attrs(7)))
    assert a == {"data-go-talk": "/issues/7/talk", "data-go-info": "/issues/7#info"}


def test_info_go_script_rides_only_on_the_info_face():
    """넘김 스크립트는 정보 면의 면 전환에만 붙는다 — 대화 면에 붙으면 대화가 대화로 다시 넘긴다."""
    assert talkview.INFO_GO_JS in talkview.faces_nav(5, [], {}, current="info")
    assert talkview.INFO_GO_JS not in talkview.faces_nav(5, [], {}, current="talk")
    assert "<script>" not in talkview.faces_nav(5, [], {}, current="talk")


# ── 정보 면 넘김 — 실제 브라우저 ──────────────────────────────────────────────

_GO_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
let live = '1';
const b = await chromium.launch();
const ctx = await b.newContext();
await ctx.route('**/*', (route) => {
  const u = new URL(route.request().url());
  if (u.origin !== ORIGIN) return route.abort();
  const body = /[?&]stage=1/.test(u.search) ? '<p>껍데기</p><a id="slot" href="/issues/5?wdstage=1">칸</a>'
    : u.pathname === '/issues/5' ? (live === '1' ? P.live : P.dead)
    : u.pathname === '/issues/5/talk' ? '<p id="talk">대화</p><a id="info" href="/issues/5">정보</a>'
    : u.pathname === '/issues/6/talk' ? '<a id="other" href="/issues/5">다른 이슈에서</a>'
    : u.pathname === '/issues/5/file/3' ? '<a id="sub" href="/issues/5">이 이슈로 돌아가기</a>'
    : u.pathname === '/issues/50' ? '<a id="near" href="/issues/5">번호가 닮은 이슈에서</a>'
    : '<p>목록</p><a id="go" href="/issues/5">들어가기</a>';
  return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
});
const page = await ctx.newPage();
const at = () => { const u = new URL(page.url()); return u.pathname + u.search + u.hash; };
const settle = async () => { await page.waitForLoadState('load'); await page.waitForTimeout(250); };
try {
  for (const [name, path] of [['bare', '/issues/5'], ['back', '/issues/5?back=%2Fissues'], ['mark', '/issues/5#info'],
                              ['section', '/issues/5#idec'], ['look', '/issues/5?look=3'], ['rq', '/issues/5?rq=1&back=x']]) {
    await page.goto(ORIGIN + path); await settle(); out[name] = at();
  }
  /* 목록에서 들어가면 대화로 넘기고, 뒤로 가기에 정보 면이 안 남는다(location.replace) */
  await page.goto(ORIGIN + '/issues'); await page.click('#go'); await settle(); out.enter = at();
  await page.goBack(); await settle(); out.enterBack = at();
  /* 같은 이슈 대화 면에서 정보 탭(표지를 뺀 옛 링크) — referrer 가 같은 이슈라 넘기지 않는다. 다른 이슈에서는 넘긴다 */
  await page.goto(ORIGIN + '/issues/5/talk'); await page.click('#info'); await settle(); out.fromTalk = at();
  await page.goto(ORIGIN + '/issues/6/talk'); await page.click('#other'); await settle(); out.fromOther = at();
  /* 같은 이슈 아래 화면(파일·리포트·처리 경고)에서 「이 이슈로 돌아가기」 — 정보에 머문다. 번호 앞자리만 같은 이슈는 다른 이슈다 */
  await page.goto(ORIGIN + '/issues/5/file/3'); await page.click('#sub'); await settle(); out.fromSub = at();
  await page.goto(ORIGIN + '/issues/50'); await page.click('#near'); await settle(); out.fromNear = at();
  /* 폰 단계 껍데기(이슈 #20200) — 칸 문서 주소의 표지 `wdstage=1` 은 질의가 아니다. 칸 referrer 는 껍데기 주소(`stage=1`)라
     껍데기로 바로 들어온 이슈(referrer 가 이 면 자신)는 넘기고, 껍데기 위 대화 면에서 정보 면을 고른 길은 정보에 머문다.
     여기는 위층 문서라 껍데기 표지(`wdStage.how`)는 없다 — 그 갈래는 test_info_go_skips_unless_open */
  await page.goto(ORIGIN + '/issues/5?stage=1'); await page.click('#slot'); await settle(); out.stageDeep = at();
  await page.goto(ORIGIN + '/issues?stage=1'); await page.click('#slot'); await settle(); out.stageList = at();
  await page.goto(ORIGIN + '/issues/5/talk?stage=1'); await page.click('#slot'); await settle(); out.stageFace = at();
  /* 산 세션이 없으면 넘기지 않는다. 그 뒤 세션이 살아도 다시 읽기는 넘기지 않는다(navigation type reload) */
  live = '0'; await page.goto(ORIGIN + '/issues/5'); await settle(); out.dead = at();
  live = '1'; await page.reload(); await settle(); out.reload = at();
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_info_face_hands_over_to_talk_only_on_a_plain_entry(tmp_path, monkeypatch):
    """산 세션 이슈의 정보 면은 들어가기(맨 주소, `back` 만 실은 주소)일 때만 대화로 넘긴다 — 표지·절 바로 가기 조각, 처리 뒤 돌아온
    질의(`?look=`·`?rq=`), 같은 이슈 면에서 온 길, 다시 읽기는 정보 그대로다(결정 20090.2 — 이슈 주소 직접 열기도 대화)."""
    pages = {}
    for k, v in (("live", 1), ("dead", 0)):
        monkeypatch.setattr(talkview, "face_live", lambda rows, agents, _v=v: _v)
        pages[k] = '<!doctype html><meta charset="utf-8"><p id="infoface">정보</p>' + talkview.faces_nav(5, [], {}, current="info")
    (tmp_path / "p.json").write_text(json.dumps(pages), encoding="utf-8")
    js = tmp_path / "go.mjs"
    js.write_text(_GO_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got == {"bare": "/issues/5/talk", "back": "/issues/5/talk", "mark": "/issues/5#info",
                   "section": "/issues/5#idec", "look": "/issues/5?look=3", "rq": "/issues/5?rq=1&back=x",
                   "enter": "/issues/5/talk", "enterBack": "/issues", "fromTalk": "/issues/5",
                   "fromOther": "/issues/5/talk", "fromSub": "/issues/5", "fromNear": "/issues/5/talk", "dead": "/issues/5", "reload": "/issues/5",
                   "stageDeep": "/issues/5/talk", "stageList": "/issues/5/talk", "stageFace": "/issues/5?wdstage=1"}, got


def _info_go_in(how, search="", ref="", nav="navigate", parent=True):
    """정보 면 넘김(`talkview.INFO_GO_JS`)을 가짜 창 위에서 돌린다 → replace 한 주소들. parent 면 칸 문서다 — 부모 창의
    `wdStage.how(window)` 가 how 를 답한다(None 이면 부모에 wdStage 가 없다 — 데스크톱 셸이나 다른 틀)."""
    import shutil
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    src = talkview.INFO_GO_JS[len("<script>"):-len("</script>")]
    par = ("{wdStage: {how: function(w){ asked.push(w === window); return " + json.dumps(how) + "; }}}" if how is not None
           else "{}") if parent else "null"
    js = ("var asked = [], went = [], st = {};\n"
          "var window = {WD_BASE: ''};\n"
          f"window.parent = {par} || window;\n"
          "var sessionStorage = {getItem: function(k){ return k in st ? st[k] : null; }, setItem: function(k, x){ st[k] = x; }};\n"
          f"var location = {{hash: '', search: {json.dumps(search)}, origin: 'https://h', pathname: '/issues/12',"
          " replace: function(u){ went.push(u); }};\n"
          "var history = {length: 2};\n"
          f"var performance = {{getEntriesByType: function(){{ return [{{type: {json.dumps(nav)}}}]; }}}};\n"
          f"var document = {{referrer: {json.dumps(ref)}, querySelector: function(){{ return {{}}; }}}};\n"
          + src + "\nconsole.log(JSON.stringify([went, asked]));")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_info_go_skips_unless_open():
    """폰 단계 껍데기의 칸(이슈 #20200 판 3 정한 것 3) — 칸 문서는 껍데기에 「어떻게 섰나」를 묻고(`parent.wdStage.how(window)`)
    'open'(새 칸·칸 안 이동)일 때만 대화로 넘긴다. 쉬던 칸 깨우기('wake')·다시 불러오기('reload')·뒤로로 다시 선 칸('back')은
    브라우저에는 새로 연 꼴(navigate)이지만 사람이 고른 정보 면을 다시 세운 것이다. 칸 표지 질의 `wdstage=1` 은 질의로 치지 않고,
    referrer 가 껍데기 주소(`stage=1`)면 같은 면으로 치지 않는다(374f4ef7 이 되돌린 두 고침)."""
    assert "wdStage" in talkview.INFO_GO_JS and "how(window)" in talkview.INFO_GO_JS
    shell = "https://h/issues?stage=1"
    assert _info_go_in("open", "?wdstage=1", shell) == [["/issues/12/talk"], [True]]
    assert _info_go_in("open", "?wdstage=1", "https://h/issues/12?stage=1") == [["/issues/12/talk"], [True]]   # 껍데기로 바로 든 이슈
    for how in ("wake", "reload", "back"):
        assert _info_go_in(how, "?wdstage=1", shell) == [[], [True]], how
    assert _info_go_in("open", "?wdstage=1&look=3", shell)[0] == []          # 표지 말고 다른 질의는 그대로 질의
    assert _info_go_in("open", "?wdstage=1", "https://h/issues/12/talk?wdstage=1")[0] == []   # 같은 이슈 대화 면에서 정보 탭
    # 끈 쪽 — 위층 창(부모 없음)·부모에 wdStage 가 없는 틀은 지금처럼: 맨 들어가기는 넘기고, 다시 읽기·질의는 안 넘긴다
    assert _info_go_in(None, parent=False) == [["/issues/12/talk"], []]
    assert _info_go_in(None, ref="https://h/issues") == [["/issues/12/talk"], []]
    assert _info_go_in(None, parent=False, nav="reload")[0] == []
    assert _info_go_in(None, "?look=3", parent=False)[0] == []


# ── 이슈 없는 세션 판의 동작 줄 ───────────────────────────────────────────────

_FREE_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const b = await chromium.launch();
let out = null;
try {
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.route('**/*', (route) => {
    const u = new URL(route.request().url());
    if (u.origin !== ORIGIN) return route.abort();
    const m = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);
    const body = m ? `<div class="wf-panel" data-panel="${m[1]}"><p>판 ${m[1]}</p></div>` : u.pathname === '/issues' ? P.page : '<p>쪽</p>';
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
  });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/issues');
  await page.click('[data-key="bg-bbbbbbbb"] [data-nav-main]');     // 데스크톱 한 번 누름이 판을 연다(이슈 #20255)
  await page.waitForSelector('[data-pane=detail] [data-panel="bg-bbbbbbbb"]');
  out = await page.evaluate(() => {
    const box = document.querySelector('[data-pane=detail] .wf-ls'), foot = document.querySelector('[data-pane=detail] [data-wf-foot] a');
    const vis = (x) => x.getClientRects().length > 0;
    return { path: location.pathname, box: !!box && vis(box), foot: foot && vis(foot) ? foot.getAttribute('href') : null,
      items: box ? [...box.children].map((x) => (x.matches('form') ? 'form ' + x.getAttribute('action') + ' ' : '')
        + x.textContent.replace(/^\s*[a-z_]+\s*/, '').replace(/\s+[a-z_]+\s+/, ' ').trim()) : [],
      token: box ? (box.querySelector('input[name=token]') || {}).value : null,
      stopVisible: box ? [...box.querySelectorAll('button')].some(vis) : false };
  });
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_issueless_session_panel_carries_the_sheet_actions(tmp_path):
    """이슈 없는 백그라운드 세션 행의 점 셋을 누르면 판에 폰 시트와 같은 줄(「세션 끄기」 폼 — 이슈 #20052)과 세션 목록으로 가는 단추가 선다. 재료는 그 행의 숨은 시트 덩이(`.rp-acts`)라 서버가 그린 토큰·복귀 그대로다."""
    rows = _rows([_issue(1)], sess=[{**_sess(None, "work", "working", bg="bbbbbbbb"), "stop": True}])
    lst = '<div class="wf-list" data-pane="list">' + "".join(fv.row_html(r, token="T") for r in rows) + "</div>"
    page = (f'<!doctype html><meta charset="utf-8"><style>{ui.CSS}body{{padding-left:40px}}</style>'
            f'<div>{lst}<div data-pane="detail" hidden></div></div><script>{ui.FLOW_JS}</script>')
    assert 'class="sl-stop"' in lst                               # 끌 수 있는 행이라 시트 덩이에 끄기 폼이 있다
    (tmp_path / "p.json").write_text(json.dumps({"page": page}), encoding="utf-8")
    js = tmp_path / "free.mjs"
    js.write_text(_FREE_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["path"] == "/issues" and got["box"] and got["stopVisible"] and got["token"] == "T", got
    assert len(got["items"]) == 1 and got["items"][0].startswith(f"form {sl.STOP_PATH} ") and sl.STOP_LABEL in got["items"][0], got
    assert got["foot"] == "/sessions?s=bbbbbbbb"


def test_every_open_issue_line_carries_the_info_mark():
    """판의 「이슈 열기」와 대화 목록 「정보 면」은 정보를 고른 링크다 — 표지가 빠지면 산 세션 이슈에서 대화로 튄다(리뷰 Important).
    만든 순의 「이슈 열기」 자리를 글자로 모두 센다(옛 「지금」 화면의 넷은 #20145 판 2 로 걷었다). 흐름 판과 시트의 「정보 열기」는
    test_flow_lines.py 가 잰다."""
    import pathlib
    root = pathlib.Path(fv.__file__).parent
    seen = 0
    for name in ("made_view.py",):
        for line in (root / name).read_text(encoding="utf-8").splitlines():
            if re.search(r'_(?:line|a)\(f["\']/issues/\{[^}]+\}', line) and "이슈 열기" in line:
                seen += 1
                assert "_info_mark()" in line, (name, line.strip())
    assert seen >= 1
    import talklist
    assert "/issues/{r.iid}{_info_mark()}" in (root / "talklist.py").read_text(encoding="utf-8")
