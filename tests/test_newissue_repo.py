"""새 이슈 판의 저장소 칸(이슈 #20179 판 5 작업 5) — 보는 저장소로 미리 채우고, 팀 저장소 줄이면 팀 안내 한 줄을 세운다.

재는 것: ① 범위별 미리 채우기(저장소·저장소 없음·안 정함·전체, 잠시 보기가 이긴다, 못 띄우거나 모르는 저장소는 「안 정함」)
② 팀 안내 글은 합류한 콘솔에서만 서고 팀 저장소 줄을 골랐을 때만 보인다 ③ 「저장소 없음」 줄로 만들면 `repo:none` 이 달린다
④ 저장소를 바꾸면 안내 줄이 따라 바뀐다(진짜 브라우저 — 안 되면 건너뜀)."""
import json
import os
import re
import subprocess

import pytest

import config
import helpers
import newissue
import repos
import team_fixture
import tracker
import ui
from test_decpanel_js import PW, needs_browser

REAL_HOME = os.path.expanduser("~")            # `w` 가 HOME 을 갈아 끼우므로 브라우저 자리는 미리 잡는다
NOTE = "팀 이슈로 만든다 — 팀 서버 기록은 지우지 못한다. 혼자 보는 메모면 저장소 없음"


@pytest.fixture
def w(tmp_path, monkeypatch):
    """저장소 셋 — `aa`·`bb` 는 뜨고 `nt` 는 폴더 신뢰가 없다. 접이 재료의 기억(`_PICK_MEMO`)은 시험마다 비운다(합류 여부는 지문이 아니다)."""
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "neutral"))
    monkeypatch.setitem(newissue._PICK_MEMO, "key", None)
    conn = tracker.connect()
    for key, name in (("aa", "Alpha"), ("bb", "관제소"), ("nt", "새것")):
        (tmp_path / key).mkdir()
        repos.add(conn, key, github=f"own/{key}", base="main", label=name)
        repos.bind(conn, key, "local", str(tmp_path / key))
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {
        str(tmp_path / k): {"hasTrustDialogAccepted": True} for k in ("aa", "bb", "neutral")}}), encoding="utf-8")
    yield conn
    ui.clear_scope()
    conn.close()


def fold(html):
    return html[html.index('<details class="rk-fold"'):html.index('<div class="ni-drop"')]


def checked(html):
    """접이에서 골라져 있는 라디오의 값(없으면 None)."""
    got = re.findall(r'<input type="radio" name="repo" value="([^"]*)" checked', html)
    assert len(got) <= 1, got
    return got[0] if got else None


def block(scope, peek=None):
    """판 폼 HTML — 스크립트(그 안 글에도 `data-ni-team` 이 있다)는 뗀다."""
    ui.set_scope(scope, peek)
    return newissue.block("TOK", "/issues").split("<script>")[0]


def test_보는_범위로_저장소_칸을_미리_채운다(w):
    for scope, want in (("aa", "aa"), ("bb", "bb"), ("none", "none"), ("", ""), (None, "")):
        assert checked(fold(block(scope))) == want, scope
    assert checked(fold(block("aa", "bb"))) == "bb"                         # 잠시 보기가 이긴다
    assert checked(fold(block("aa", "*"))) == ""                            # 잠시 전체는 「안 정함」(판단 28)
    assert checked(fold(block(None, "none"))) == "none"


def test_고른_저장소의_띄우기_줄이_머리에_선다(w):
    head = lambda s: re.sub(r"<[^>]+>", " ", fold(block(s)).split("</summary>")[0])      # noqa: E731
    assert "Alpha" in head("aa") and "폴더에서 뜬다" in head("aa") and "안 정함" not in head("aa")
    assert "저장소 없음" in head("none") and "안 정함" not in head("none")
    assert "안 정함" in head("") and "안 정함" in head(None)
    assert "<details class=\"rk-fold\">" in block("aa")                      # 접힌 채 선다


def test_못_띄우거나_모르는_저장소_범위는_안_정함으로_채운다(w):
    assert checked(fold(block("nt"))) == ""                                 # 폴더 신뢰가 없어 줄이 잠겨 있다
    assert checked(fold(block("ghost"))) == ""
    assert 'value="nt" disabled' in fold(block("nt"))


def test_저장소_줄_뒤에_저장소_없음과_안_정함_줄이_선다(w):
    got = re.findall(r'<input type="radio" name="repo" value="([^"]*)"', fold(block(None)))
    assert got == ["aa", "bb", "nt", "none", ""]                           # 저장소 · 저장소 없음 · 안 정함


def test_팀_안내는_합류한_콘솔에서_팀_저장소_줄일_때만_보인다(w):
    w.execute("UPDATE repo SET team=1 WHERE key='aa'")
    w.commit()
    plain = block("aa")
    assert "data-ni-team" not in plain and NOTE not in plain                # 합류 안 한 콘솔 — 서지 않는다
    team_fixture.joined(w)
    note = lambda h: re.search(r'<p class="[^"]*" data-ni-team="([^"]*)"( hidden)?>([^<]*)</p>', h)      # noqa: E731
    on = note(block("aa"))
    assert on and on.group(1) == "aa" and on.group(2) is None and on.group(3) == NOTE
    assert block("aa").index("</details>") < block("aa").index("data-ni-team")                  # 접이 밖 — 접혀도 보인다
    for scope in ("bb", "none", "", None):
        off = note(block(scope))
        assert off and off.group(2) == " hidden" and off.group(1) == "aa", scope


def test_저장소_없음으로_만들면_꼬리표가_repo_none(w):
    code, out, _loc = newissue.handle_post({"text": ["혼자 보는 메모"], "fmt": ["json"], "back": ["/issues"], "repo": ["none"]}, [])
    assert code == 200 and out["issue"] and "repo:none" in tracker.get(w, out["issue"])["tags"].split(",")


def test_맡기기_판은_범위로_바뀌지_않는다(w):
    """저장소 화면의 판(`preset`)은 그 저장소를 정해 둔다 — 보는 범위가 달라도 같은 글이다."""
    pre = newissue.preset([{"key": "aa", "name": "Alpha", "path": "~/aa", "team": False, "can_launch": True, "state": "ok", "word": "", "tail": "",
                      "more": 0, "caps": {"session": {"text": ""}}, "fixes": [{"todo": None}]}], "aa", "")
    ui.set_scope("bb", None)
    a = newissue.block("TOK", "/repos", pre).split("<script>")[0]
    ui.set_scope(None, None)
    assert a == newissue.block("TOK", "/repos", pre).split("<script>")[0] and "data-ni-team" not in a


_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const page = await b.newPage({ viewport: { width: 1280, height: 900 } });
await page.route('**/*', (route) => {
  const u = new URL(route.request().url());
  if (u.pathname === '/issues/new' && u.searchParams.get('frag') === '1') return route.fulfill({ contentType: 'text/html', body: A.frag });
  if (u.pathname !== '/issues') return route.fulfill({ status: 404, body: '' });
  return route.fulfill({ contentType: 'text/html', body: '<!doctype html><meta charset=utf-8><div class="niw"><div id="slot"></div></div>' });
});
await page.goto('http://t.test/issues');
// 새 이슈는 창 속에서 쓴다(#20485 판 2) — 창 틀이 하듯 창 속 스크립트를 싣고 조각을 받아 붙인다
await page.addScriptTag({ content: A.js });
await page.evaluate(() => window.WdNewIssue.attach(document.getElementById('slot'), { q: '', base: '' }));
await page.waitForSelector('#slot form.ni [data-ni-team]', { state: 'attached' });
const state = () => page.evaluate(() => ({ hidden: document.querySelector('[data-ni-team]').hidden,
  head: document.querySelector('.rk-fold summary').textContent.replace(/\s+/g, ' ').trim() }));
const out = { start: await state() };
await page.evaluate(() => { document.querySelector('.rk-fold').open = true; });
await page.check('input[name=repo][value=bb]');  out.bb = await state();
await page.check('input[name=repo][value=aa]');  out.aa = await state();
await page.check('input[name=repo][value=none]'); out.none = await state();
await b.close();
console.log(JSON.stringify(out));
"""


@needs_browser
def test_저장소를_바꾸면_팀_안내_줄이_따라_바뀐다(w, tmp_path):
    w.execute("UPDATE repo SET team=1 WHERE key='aa'")
    w.commit()
    team_fixture.joined(w)
    ui.set_scope("bb", None)
    code, frag = newissue.frag("TOK", {"back": ["/issues"]})
    assert code == 200 and "data-ni-team" in frag
    (tmp_path / "p.json").write_text(json.dumps({"frag": frag, "js": str(ui.NEWDRAFT_JS + ui.NEWISSUE_JS)}), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "HOME": REAL_HOME})
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["start"]["hidden"] is True and "관제소" in got["start"]["head"]
    assert got["bb"]["hidden"] is True
    assert got["aa"]["hidden"] is False and "Alpha" in got["aa"]["head"]
    assert got["none"]["hidden"] is True and "저장소 없음" in got["none"]["head"]
