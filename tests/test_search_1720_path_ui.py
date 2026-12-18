"""통합검색 경로 칸(이슈 #1720 후보 1~5) 화면 몫. 순수 부분(`web/search.js`)은 node 로 돌리고(`test_search_js._node`), DOM 층
(`web/searchwin.js`)은 원문 계약으로 본다 — 실행 화면은 사본 콘솔에서 캡처로 잰다."""
import json
import os
import shutil
import subprocess

import pytest

import ui
import helpers  # noqa: E402
from helpers import LiveConsole
from test_search_js import _node


def _slow(monkeypatch):
    """기여자 마감을 5초로 늘린다 — 머지 게이트(xdist 병렬) 부하에 30·250ms 마감이 잘려 「마감 초과 — 일부만」 으로 행이 덜
    오면 본문 탭은 행 수가, 「+」 시험은 개수 없는 「+」 가 진다(이슈 #1971 부하 재현). 다른 검색 시험의 `_slow`·`_only` 와 같은 꼴."""
    import searchstream
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", tuple(c._replace(deadline_ms=5000) for c in searchstream.CONTRIBUTORS))

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")


# ── 후보 2 — 빈 화면 둘(D7)과 경로 말 오류(D30) ──────────────────────────────────────

def test_path_info_reads_the_path_chunk():
    got = _node("""
      var st = S.newView({q: 'FEATURE_DISABLED', gen: 1, tab: 'body'});
      var none = S.pathInfo(st);
      S.addChunk(st, {contrib: 'path', gen: 1, done: true, error: null, note: {kind: 'path', text: 'devicerelay', files: 4}, items: []});
      var on = S.pathInfo(st);
      var st2 = S.newView({q: 'x', gen: 1});
      S.addChunk(st2, {contrib: 'path', gen: 1, done: true, error: '경로 말을 읽지 못했다 — x\\nrg: y', note: {kind: 'path', text: 'a/[b', files: null}, items: []});
      console.log(JSON.stringify([none, on, S.pathInfo(st2), S.pathError(S.pathInfo(st2).error), S.pathError('한 줄')]));""")
    none, on, err, two, one = got
    assert none is None
    assert on == {"text": "devicerelay", "files": 4, "error": None, "recent": None}
    assert err["files"] is None and err["error"].startswith("경로 말을")
    assert two == ["경로 말을 읽지 못했다 — x", "rg: y"] and one == ["한 줄", ""]


def test_path_zero_two_cases():
    """(가) 경로가 어느 파일에도 안 맞음 — 검색어는 찾지 않았다 + 「경로 고치기」. (나) 파일 N개 안에 없음 + 「경로 풀고
    찾기」. 파일 수를 모르면 null — 옛 0건 화면. 글은 시안 15.3절 그대로."""
    got = _node("""console.log(JSON.stringify([
      S.pathZero({q: 'FEATURE_DISABLED', text: 'devicerelai', files: 0}),
      S.pathZero({q: 'FEATURE_DISABLED', text: 'nitrite-shaded', files: 8}),
      S.pathZero({q: 'q', text: 'x', files: null})]));""")
    a, b, c = got
    assert a["head"] == "경로 「devicerelai」 에 맞는 폴더·파일이 없다"
    assert a["items"] == ["경로 칸의 글자를 확인한다. 「FEATURE_DISABLED」 는 찾지 않았다."]
    assert [x["label"] for x in a["acts"]] == ["경로 고치기"] and a["acts"][0]["act"] == "path-fix"
    assert b["head"] == "경로 「nitrite-shaded」 안 파일 8개에 「FEATURE_DISABLED」 가 없다"
    assert b["items"] == ["경로를 풀면 이 탭에서 다시 찾는다."]
    assert [x["label"] for x in b["acts"]] == ["경로 풀고 찾기"] and b["acts"][0]["act"] == "path-clear"
    assert c is None


def test_window_draws_path_error_and_zero():
    w = ui.SEARCHWIN_JS
    assert "P.pathErrHTML = function(e){" in w and "'<span class=\"sw-orig\">'" in w
    assert "var pe = pi && pi.error ? pi.error : cc && PATH_ERR.test(cc.error || '') ? cc.error : '';" in w
    assert "S.pathZero({q: q, text: pi.text, files: pi.files, partial: partial})" in w
    assert "else if (k === 'path-fix') this.pathFocus();" in w and "else if (k === 'path-clear') this.setPath('');" in w
    assert ".sw-err .sw-orig{display:block;color:var(--muted)" in ui.CSS


# ── 후보 3 — 알림 줄(D8·D20), 기록·대화 탭(D19), 0층과 빈 질의 최근(D4·D21) ─────────────────────────

def test_path_notice_per_tab():
    got = _node("""
      var on = {text: 'devicerelay', files: 263, error: null};
      console.log(JSON.stringify(['all', 'file', 'name', 'body', 'rec', 'talk', 'act'].map(function(t){ return S.pathNotice(t, on); })
        .concat([S.pathNotice('all', {text: 'x', files: 0}), S.pathNotice('all', {text: 'x', files: null}),
                 S.pathNotice('all', {text: 'x', files: 3, error: 'e'}), S.pathNotice('all', null)])));""")
    assert got[:7] == ["경로 「devicerelay」 — 파일 263개 안에서 찾았다. 이슈·기록·대화는 뺐다",
                       "경로 「devicerelay」 — 파일 263개 안에서 찾았다",
                       "경로 「devicerelay」 — 파일 263개 안에서 찾았다",
                       "경로 「devicerelay」 — 파일 263개 안에서 찾았다. 관제소 기록 본문은 뺐다",
                       None, None, None]
    assert got[7] is None                       # 파일 0 — 빈 화면(D7 가)이 말한다
    assert got[8] == "경로 「x」 안에서 찾았다. 이슈·기록·대화는 뺐다"                      # 색인 전 — 파일 수를 모른다
    assert got[9] is None and got[10] is None


def test_path_off_tabs():
    got = _node("console.log(JSON.stringify(['rec', 'talk', 'all'].map(S.pathOffTab)));")
    rec, talk, other = got
    assert rec["head"] == "경로가 켜져 있어 기록은 찾지 않았다" and rec["items"] == ["이슈·이슈 기록·리포트에는 경로가 없다."]
    assert [a["label"] for a in rec["acts"]] == ["경로 풀고 기록에서 찾기"]
    assert talk["head"] == "경로가 켜져 있어 대화는 찾지 않았다"
    assert [a["label"] for a in talk["acts"]] == ["경로 풀고 대화에서 찾기"] and other is None


def test_layer0_scoped_keeps_actions_and_jump_only():
    got = _node("""
      var l0 = {jump: [{re: '^#?([0-9]{1,9})$', name: '#{0} 열기'}], screens: [{path: '/issues', name: '이슈'}],
                issues: [{id: 1, title: '이슈 하나', state: 'open'}],
                recent: [{kind: 'file', key: 'f:edge:a/이슈.java', title: '이슈.java', href: '/x'}]};
      function keys(rows){ return rows.map(function(r){ return r.key; }).sort(); }
      console.log(JSON.stringify([keys(S.layer0Rows(l0, '이슈', 'all', [])), keys(S.layer0Rows(l0, '이슈', 'all', [], true)),
                                  keys(S.layer0Rows(l0, '#12', 'all', [], true))]));""")
    plain, scoped, jump = got
    assert plain == ["a:/issues", "f:edge:a/이슈.java", "i:1"]
    assert scoped == ["a:/issues"] and jump == ["jump:l0"]


def test_window_path_contract_candidate3():
    w = ui.SEARCHWIN_JS
    assert "if (tab !== 'act' && g) p.g = g;" in w                                         # 경로는 동작 탭 밖 모든 탭에
    assert "if (!q && !scoped) return;" in w                                              # 빈 질의 + 경로도 경로 조각을 받는다
    assert "S.layer0Rows(L0, st.q, tab, this.acts.concat(newIssueRow()), scoped)" in w
    assert "'<div class=\"sw-note sw-pathnote\">' + icon('folder_open')" in w and "data-act=\"path-clear\">경로 풀기</button>" in w
    assert w.index("sw-pathnote") < w.index("note.kind === 'layout' && !st.noAlt")             # 경로 알림 줄이 맨 위
    assert "var off = this.pathOn(tab) ? S.pathOffTab(tab) : null;" in w
    assert "최근 연 것 — 경로 안" in w and "안에서 최근 연 것이 없다" in w


# ── 후보 1 — 경로 칸 자체(D2·D5·D6·D13·D22·D23·D29·D32) ────────────────────────────────────

def test_window_path_field_contract():
    w, css = ui.SEARCHWIN_JS, ui.CSS
    assert ("'<input class=\"sw-path\" type=\"search\" data-act=\"path\" aria-label=\"경로\" title=\"' + PATH_TITLE + '\" "
            "placeholder=\"경로 — devicerelay, *.java\"") in w
    assert "var PATH_TITLE = '경로 (Alt+K) — 폴더 이름 앞부분만 쳐도 그 밑 전부';" in w
    assert ("var PATH_HELP = '폴더 이름 앞부분만 쳐도 그 밑 전부 · / 를 섞으면 그 폴더 차례 · 쉼표로 여럿 · ! 로 빼기 · "
            "/ 로 시작하면 저장소 맨 위부터 · 대소문자 안 가림';") in w
    assert "'<span class=\"sw-pathbox\">' + icon('folder_open')" in w
    assert "pbox.hidden = phone || tab === 'page';" in w and "placeholder=\"파일 마스크" not in w  # 「화면 안」 밖 모든 탭(데스크톱, 이슈 #20007)
    # 폭 200 이 기본, 좁은 데스크톱 꼴에선 종류 탭 대신 경로 칸이 줄어든다(이슈 #1724 — 768 에서 「동작」 탭이 굴림 뒤로 숨었다)
    assert ".sw-pathbox{position:relative;display:inline-flex;align-items:center;flex:0 1 200px;width:200px;min-width:96px" in css
    assert ".sw:not(.sw-phone) .sw-tabs{flex:1 0 auto}" in css
    assert "@media (max-width:899px){.sw:not(.sw-phone) .sw-tab{padding:0 8px}}" in css
    # 커서 자리(D23) — 검색 칸은 머리 밑줄 2px, 경로 칸은 테두리 2px, 찬 칸은 회색 바탕 + 강조색 폴더 그림
    assert ".sw-head:focus-within{box-shadow:inset 0 -2px 0 var(--accent)}" in css
    assert ".sw .sw-bar input.sw-path:focus{outline:none;border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}" in css
    assert ".sw-pathbox.sw-filled input.sw-path:not(:focus){background:var(--surface-2)}" in css
    assert ".sw-pathbox.sw-filled .msr{color:var(--accent)}" in css


def test_window_path_memory_contract():
    """D6·D32 — 이 브라우저 탭 동안만(sessionStorage `sw.path`), 옛 `sw.opts.bo.g` 는 옮기지 않고 지운다, 페이지 꼴은 주소
    `g=` 가 이긴다."""
    w = ui.SEARCHWIN_JS
    assert "function savedPath(){ var g = ss('sw.path');" in w
    assert "if (o && o.bo && typeof o.bo === 'object' && 'g' in o.bo){ delete o.bo.g; ls('sw.opts', o); }" in w
    assert "function boFrom(o){ return {c: !!o.c, w: !!o.w, re: !!o.re}; }" in w
    assert "P.keepPath = function(){ if (this.mode === 'win') ss('sw.path', this.st.path); else this.urlSync(); };" in w
    assert "var up = new URLSearchParams(location.search), ug = up.get('g');" in w
    assert "if ((this.st.path || '').trim()) p.g = this.st.path.trim();          /* 페이지 꼴은 주소에 경로를 남긴다(D32) */" in w
    # 본문 손잡이도 같은 규칙(UX 결정 42, 이슈 #20137) — 주소에 하나라도 있으면 셋 다 주소가, 없으면 기억한 값. 본문 탭 주소는
    # 흘려보내기 요청과 같은 함수(`boParams`)로 쓴다. 동작은 사본 콘솔 점검기 tests/live/code-find.mjs [29]·[41] 이 잰다
    assert "if (!p.has('c') && !p.has('w') && !p.has('mode')) return null;" in w
    assert "var ub = urlBo(up);\n    if (ub) sw.st.bo = ub;" in w
    assert "if (this.st.tab === 'body') this.boParams(p);" in w and "if (tab === 'body') this.boParams(p);" in w


def test_window_path_keys_contract():
    w, s = ui.SEARCHWIN_JS, ui.SEARCH_JS
    assert "KeyK: {act: 'path'}" in s
    assert "if (a.act === 'path'){ this.pathFocus(); return; }" in w                          # 탭을 가리지 않는다
    assert "본문 탭의 손잡이다" in w and "a.act === 'opt' || a.act === 'mask'" not in w
    assert "if (a.act === 'esc' || a.act === 'path'){ e.preventDefault(); me.inp.focus(); return; }" in w
    assert "var PATH_PASS = {move: 1, first: 1, last: 1, tab: 1, open: 1, newtab: 1, copy: 1, talk: 1};" in w
    assert "'<span class=\"sw-k3\"><kbd>Esc</kbd> 검색 칸으로</span>'" in w and "<kbd>K</kbd> 경로</span>'" in w
    # `?` 도움말 줄은 keys.js helpRows 에서 키 표 하나(keytable, #2345 판단 18)의 「검색 창 안에서만」 접이로 옮겼다 — 같은 두 줄을 거기서 잰다.
    import keytable
    find = dict(keytable.FOLDS)["검색 창 안에서만"]
    assert any(r.keys == ("Alt", "C", "W", "X") and r.d == "대소문자·낱말·정규식" for r in find)
    assert any(r.keys == ("Alt", "K") and r.d == "경로" for r in find)
    assert any(r.keys == ("Alt", "G") and r.d == "거르기" for r in find)      # 아이콘만 단추의 키보드 길(이슈 #20278)


def test_phone_sheet_and_chip_contract():
    w = ui.SEARCHWIN_JS
    assert "'<button class=\"sw-pchip sw-pathchip\" type=\"button\" data-act=\"path-sheet\" hidden></button>'" in w
    assert "chip.hidden = !phone || !path;" in w
    assert ("'<input class=\"sw-spath\" type=\"search\" aria-label=\"경로\" placeholder=\"경로 — devicerelay, *.java\" "
            "enterkeyhint=\"search\" autocapitalize=\"off\" autocomplete=\"off\" spellcheck=\"false\" maxlength=\"200\">'") in w
    assert "var PATH_SHEET_HELP = '폴더 이름 앞부분만 쳐도 그 밑 전부 · 쉼표로 여럿 · ! 로 빼기';" in w
    assert "data-sheet=\"path-clear\">경로 풀기</button>" in w
    assert "if (isPhone()){ this.filterSheet(true); return; }" in w


_PATH_FIELD_JS = r"""
import { chromium } from '__PW__';
const base = process.argv[2];
const out = {};
const b = await chromium.launch();
try {
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.addInitScript(() => {
    if (!sessionStorage.getItem('seeded')) {
      sessionStorage.setItem('seeded', '1');
      localStorage.setItem('sw.opts', JSON.stringify({ filt: { edge: false }, bo: { c: true, g: 'old-mask' } }));
    }
  });
  const page = await ctx.newPage();
  await page.goto(base + '/batch');
  await page.evaluate(() => window._sw.open('all', { q: '' }));
  out.optsAfterOpen = await page.evaluate(() => JSON.parse(localStorage.getItem('sw.opts')));
  out.pathAfterOpen = await page.$eval('.sw-path', (e) => e.value);
  const tabs = ['all', 'file', 'name', 'body', 'rec', 'talk', 'act'];
  out.altk = [];
  for (const t of tabs) {
    await page.click(`#sw-win .sw-tab[data-tab="${t}"]`);
    await page.focus('#sw-win .sw-q');
    await page.keyboard.press('Alt+KeyK');
    const inPath = await page.evaluate(() => document.activeElement && document.activeElement.classList.contains('sw-path'));
    const visible = await page.isVisible('#sw-win .sw-path');
    const help = await page.isVisible('#sw-win .sw-pathhelp');
    const foot = await page.$eval('#sw-win .sw-keys', (e) => e.textContent);
    await page.keyboard.press('Alt+KeyK');
    const back = await page.evaluate(() => document.activeElement && document.activeElement.classList.contains('sw-q'));
    const foot2 = await page.$eval('#sw-win .sw-keys', (e) => e.textContent);
    out.altk.push({ t, inPath, visible, help, foot, back, foot2 });
  }
  await page.click('#sw-win .sw-tab[data-tab="all"]');
  await page.focus('#sw-win .sw-path');
  await page.keyboard.type('devicerelay');
  await page.keyboard.press('Escape');
  out.escToSearch = await page.evaluate(() => document.activeElement.classList.contains('sw-q'));
  out.stillOpen = await page.evaluate(() => window._sw.isOpen());
  out.session = await page.evaluate(() => sessionStorage.getItem('sw.path'));
  out.filled = await page.$eval('#sw-win .sw-pathbox', (e) => e.classList.contains('sw-filled'));
  const box = await page.$eval('#sw-win .sw-pathbox', (e) => e.getBoundingClientRect().width);
  out.width = box;
  await page.reload();
  await page.evaluate(() => window._sw.open('all', { q: '' }));
  out.afterReload = await page.$eval('.sw-path', (e) => e.value);
  const p2 = await ctx.newPage();
  await p2.goto(base + '/batch');
  await p2.evaluate(() => window._sw.open('all', { q: '' }));
  out.newTab = await p2.$eval('.sw-path', (e) => e.value);
  const p3 = await ctx.newPage();
  await p3.goto(base + '/search?q=abc&tab=file&g=' + encodeURIComponent('nitrite'));
  await p3.waitForSelector('#sw-page .sw-path');
  out.pageG = await p3.$eval('#sw-page .sw-path', (e) => e.value);
  await p3.fill('#sw-page .sw-path', 'share/');
  await p3.waitForTimeout(100);
  out.pageUrl = p3.url();
  // 폰(D5) — 경로가 차면 머리 칩, 누르면 거르기 시트 맨 위 경로 칸에 커서, 「경로 풀기」 는 비운다
  const pc = await b.newContext({ viewport: { width: 390, height: 800 }, hasTouch: true, isMobile: true });
  const ph = await pc.newPage();
  await ph.goto(base + '/batch');
  await ph.evaluate(() => sessionStorage.setItem('sw.path', JSON.stringify('devicerelay')));
  await ph.evaluate(() => window._sw.open('all', { q: '' }));
  out.phoneBox = await ph.isVisible('#sw-win .sw-pathbox');
  out.phoneChip = await ph.$eval('#sw-win .sw-pathchip', (e) => !e.hidden && e.textContent);
  await ph.click('#sw-win .sw-pathchip');
  await ph.waitForSelector('#sw-sheet.open .sw-spath');
  // 시트는 translateY 300ms 로 올라온다 — 옮기는 도중 소수점 위치에서 칸 높이가 43.99997 로 잡혀(이슈 #1971 실측) 다 선 뒤에 잰다
  await ph.waitForFunction(() => document.getElementById('sw-sheet').getAnimations().length === 0);
  out.sheetFocus = await ph.evaluate(() => document.activeElement && document.activeElement.classList.contains('sw-spath'));
  out.sheetFirst = await ph.$eval('#sw-sheet', (s) => s.querySelector('.sw-spath').compareDocumentPosition(s.querySelector('.sw-filters')) & 4 ? 1 : 0);
  out.sheetAttrs = await ph.$eval('#sw-sheet .sw-spath', (e) => [e.getAttribute('enterkeyhint'), e.getAttribute('autocapitalize'), e.getAttribute('spellcheck'), e.getBoundingClientRect().height]);
  await ph.click('#sw-sheet [data-sheet=path-clear]');
  out.cleared = await ph.evaluate(() => sessionStorage.getItem('sw.path'));
  out.chipAfter = await ph.$eval('#sw-win .sw-pathchip', (e) => e.hidden);
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")
def test_path_field_in_a_real_browser(tmp_path):
    """후보 1 의 다 됐다고 보는 기준 — 일곱 탭 모두에서 Alt+K 가 경로 칸에 커서를 두고(다시 누르면 검색 칸), 새로 고쳐도
    같은 탭이면 경로가 남고 새 탭이면 비며, `sw.opts` 에 `bo.g` 가 없다. 페이지 꼴은 주소 `g=` 가 이기고 주소에 남는다.
    시험 콘솔(LiveConsole, 임시 자료)에 진짜 브라우저로 — 운영 콘솔은 건드리지 않는다."""
    js = tmp_path / "path_field.mjs"
    js.write_text(_PATH_FIELD_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as c:
        p = subprocess.run(["node", str(js), c.base], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["optsAfterOpen"] == {"filt": {"edge": False}, "bo": {"c": True}}           # 옛 마스크는 지웠다
    assert out["pathAfterOpen"] == ""
    for row in out["altk"]:
        assert row["inPath"] and row["visible"] and row["back"], row
        assert row["help"] and "Esc 검색 칸으로" in row["foot"], row
        assert "Alt+K 경로" in row["foot2"], row
    assert out["escToSearch"] and out["stillOpen"] and out["session"] == '"devicerelay"' and out["filled"]
    assert out["width"] == 200
    assert out["afterReload"] == "devicerelay" and out["newTab"] == ""
    assert out["pageG"] == "nitrite" and "g=share%2F" in out["pageUrl"]
    assert out["phoneBox"] is False and "devicerelay" in out["phoneChip"]
    assert out["sheetFocus"] and out["sheetFirst"] == 1
    assert out["sheetAttrs"][:3] == ["search", "off", "false"] and out["sheetAttrs"][3] >= 44
    assert out["cleared"] == '""' and out["chipAfter"] is True


# ── 후보 4 — 본문 탭 두 묶음(D10·D25), 코드 줄 행 꼴(D26), 발췌 시작(D27) ────────────────────────

def test_body_tab_two_groups_code_first_fifteen_each():
    got = _node("""
      var st = S.newView({q: 'FEATURE_DISABLED', gen: 1, tab: 'body'}), code = [], text = [];
      for (var i = 0; i < 20; i++) code.push({key: 'c:f' + (10 + i) + '.java:1', kind: 'code', title: 'f' + (10 + i) + '.java:1', line: 1});
      for (var j = 0; j < 27; j++) text.push({key: 'i:' + (100 + j), kind: 'issue', title: 'issue ' + j, grade: 2});
      text.push({key: 'i:999', kind: 'issue', title: '구', grade: 4, phrase: true});
      S.addChunk(st, {contrib: 'text', gen: 1, done: true, items: text});
      S.addChunk(st, {contrib: 'code', gen: 1, done: true, items: code});
      var lay = S.layout(st), r = [lay.code.length, lay.btext.length, lay.more.code, lay.more.btext, lay.more.body, lay.body.length,
                                   lay.code[0].key, lay.btext[0].key];
      S.expand(st, 'code'); lay = S.layout(st); r.push(lay.code.length, lay.btext.length);
      var all = S.newView({q: 'FEATURE_DISABLED', gen: 1, tab: 'all'});
      S.addChunk(all, {contrib: 'text', gen: 1, done: true, items: text});
      S.addChunk(all, {contrib: 'code', gen: 1, done: true, items: code});
      r.push(S.layout(all).code === undefined, S.CAP_GROUP);
      console.log(JSON.stringify(r));""")
    assert got[:6] == [15, 15, 5, 13, 18, 30]                      # 묶음마다 15행 뒤 접기, 합 30 = CAP_TAB
    assert got[6].startswith("c:") and got[7] == "i:999"            # 코드 줄이 먼저, 묶음 안은 구가 먼저
    assert got[8:10] == [20, 15]                                    # 「코드 줄 N개 더 보기」 는 그 묶음만 편다
    assert got[10] is True and got[11] == 15                        # 전체 탭은 그대로(한 묶음)


def test_folder_tail():
    got = _node("""console.log(JSON.stringify([
      'webapp-manager/src/main/java/com/inswave/edgesquare/devicerelay/share/service/HoldService.java',
      'a/b/C.java', 'C.java', 'x/averyveryveryveryverylongfoldername/C.java', '', null].map(function(p){ return S.folderTail(p); })));""")
    assert got == ["…/share/service", "a/b", "", "…/veryverylongfoldername", "", ""]
    assert all(len(t) <= 24 for t in got)


def test_window_code_row_shape_contract():
    w, css = ui.SEARCHWIN_JS, ui.CSS
    assert "nm = esc(p.split('/').pop()) + (r.line ? '<span class=\"sw-lnum\">:' + r.line + '</span>' : '');" in w
    assert "loc = snip(r.loc, this.st.q);" in w and "tl = esc(S.folderTail(r.tail || ''));" in w
    assert "var SNIP_LEAD = 4;" in w and "var a = Math.max(0, i - SNIP_LEAD);" in w           # D27 — 맞은 낱말 앞 4글자부터
    assert ".sw-list{container-type:inline-size}" in css
    assert "@container (max-width:599px){.sw-code .sw-tail{display:none}}" in css
    assert ".sw-lnum{color:var(--muted)" in css
    # 본문 탭 묶음 머리 — 둘째 묶음(관제소 기록 본문)이 목록 아래 끝에 붙는다
    assert "{key: 'code', word: '코드 줄', rows: lay.code, cs: ['code'], dock: false}" in w
    # 브랜치·워크트리 묶음이 서면(개인 콘솔) 둘째 묶음은 그것이다(#1722 B13) — 관제소 기록 본문은 그때 붙지 않는다
    assert "{key: 'branch', word: '브랜치·워크트리', rows: lay.branch, cs: BRANCH_C, dock: true, off: !brOn}" in w
    assert ("{key: 'btext', word: '관제소 기록 본문', rows: lay.btext, cs: ['text'], dock: !brOn, "
            "off: this.optOn() || this.pathOn('body')}") in w


_BODY_TAB_JS = r"""
import { chromium } from '__PW__';
const base = process.argv[2];
const out = {};
const b = await chromium.launch();
try {
  for (const w of [1280, 1024]) {
    const page = await (await b.newContext({ viewport: { width: w, height: 900 } })).newPage();
    await page.goto(base + '/batch');
    await page.evaluate(() => window._sw.open('body', { q: 'FEATURE_DISABLED' }));
    await page.waitForSelector('#sw-win[data-done]', { timeout: 20000 });
    const r = await page.evaluate(() => {
      const rows = [...document.querySelectorAll('#sw-win .sw-row:not(.sw-more)')];
      const clipped = [];
      let seen = 0;
      for (const row of rows) {
        const loc = row.querySelector('.sw-loc'), bb = loc && loc.querySelector('b');
        if (!bb) continue;
        seen++;
        const a = loc.getBoundingClientRect(), c = bb.getBoundingClientRect();
        if (c.right > a.right + 0.5 || c.left < a.left - 0.5) clipped.push(row.textContent.slice(0, 60));
      }
      return { first: rows[0] && rows[0].classList.contains('sw-code'), seen, clipped,
               heads: [...document.querySelectorAll('#sw-win .sw-grp[data-grp]')].map((g) => g.getAttribute('data-grp')),
               names: rows.filter((x) => x.classList.contains('sw-code')).map((x) => x.querySelector('.sw-nm').textContent),
               tails: rows.filter((x) => x.classList.contains('sw-code')).map((x) => x.querySelector('.sw-tail').textContent) };
    });
    out[w] = r;
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")
def test_body_tab_in_a_real_browser(tmp_path, monkeypatch):
    """후보 4 의 다 됐다고 보는 기준 — 본문 탭 `FEATURE_DISABLED` 의 1행이 코드 줄이고 두 묶음 머리가 보이며, 1280·1024 창에서
    행 안 맞은 낱말이 잘린 행이 0. 시험 콘솔(임시 자료)에 작은 코드 트리와 본문 색인을 실어 진짜 브라우저로 잰다."""
    import search
    from helpers import index_docs
    from test_search_1720_path import FILES, _Src
    if not os.path.exists("/usr/bin/rg"):
        pytest.skip("rg 없음")
    for p, body in FILES.items():
        f = tmp_path / "tree" / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(("주석 " * 30 + body) if p.endswith("Other.java") else body, encoding="utf-8")
    monkeypatch.setattr(search, "_code_source", lambda: _Src(str(tmp_path / "tree")))
    _slow(monkeypatch)
    pad = "관제소 기록 본문 앞머리 " * 20
    index_docs([dict(kind="issue", key=f"i:{n}", title=f"이슈 {n}", body=f"{pad} FEATURE_DISABLED 를 던진다 {n}",
                     label=f"#{n}", href=f"/issues/{n}") for n in range(1, 21)])
    js = tmp_path / "body_tab.mjs"
    js.write_text(_BODY_TAB_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as c:
        p = subprocess.run(["node", str(js), c.base], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    for w in ("1280", "1024"):
        r = out[w]
        assert r["first"] is True, r
        assert r["heads"] == ["code", "branch", "btext"], r          # 개인 콘솔은 둘 사이에 브랜치·워크트리(#1722 B1)
        assert r["seen"] >= 20 and r["clipped"] == [], r
        assert "HoldService.java:97" in r["names"] and "…/share/service" in r["tails"], r


# ── 후보 5 — 「더 있다」 는 「+」, 곧 지나가는 상태는 경고 줄, 빨강은 진짜 실패만(D11·D12, 15.4) ──────────────

def test_split_err_follows_the_15_4_table():
    import search
    import searchstream
    cases = [
        search.INDEX_CUT_NOTICE,                                                        # 더 있다 → +
        searchstream.DEADLINE_ERROR.format(ms=30),                                      # 마감 → 경고 줄
        searchstream.DEADLINE_ERROR.format(ms=30) + " · " + search.INDEX_CUT_NOTICE,    # 앞은 경고 줄, 뒤는 +
        searchstream.NAME_BUILDING,
        search.INDEX_BUILDING_NOTICE + " · " + search.INDEX_CUT_NOTICE,
        search.INDEX_MISSING_NOTICE,                                                    # 빨간 상자 → 경고 줄
        f"{search.INDEX_ERROR_NOTICE} — OperationalError: x",                           # 그대로 빨강
        searchstream.NO_EDGE,
        search._NO_LATEST,
        "정규식 오류: unclosed group",
    ]
    got = _node("console.log(JSON.stringify([D.map(S.splitErr), S.CUT_NOTICE, S.cutTitle(6)]));", cases)
    out, cut_text, title = got
    assert cut_text == search.INDEX_CUT_NOTICE
    assert title == "6개보다 많다 — 낱말을 더 치면 좁혀진다"
    shape = [(o["cut"], len(o["warn"]), len(o["fail"])) for o in out]
    assert shape == [(True, 0, 0), (False, 1, 0), (True, 1, 0), (False, 1, 0), (True, 1, 0), (False, 1, 0),
                     (False, 0, 1), (False, 0, 1), (False, 0, 1), (False, 0, 1)]


def test_window_cut_plus_contract():
    w = ui.SEARCHWIN_JS
    assert "var sp = S.splitErr(info.error), h = '';" in w
    assert "' <span class=\"sw-n sw-cut\" title=\"' + t + '\" aria-label=\"' + t + '\">' + (n || '') + '+</span>'" in w
    assert "var t = esc(n ? S.cutTitle(n) : '더 있다 — 낱말을 더 치면 좁혀진다');" in w
    assert "me.countHTML(n, cut)" in w
    assert "/마감|짓는 중/.test(e)" not in w


_CUT_JS = r"""
import { chromium } from '__PW__';
const base = process.argv[2];
const b = await chromium.launch();
const out = {};
try {
  const page = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  await page.goto(base + '/batch');
  await page.evaluate(() => window._sw.open('all', { q: '주변기기 공유가 꺼져 있다' }));
  await page.waitForSelector('#sw-win[data-done]', { timeout: 20000 });
  out.err = await page.$$eval('#sw-win .sw-err', (xs) => xs.map((x) => x.textContent));
  out.cut = await page.$$eval('#sw-win .sw-cut', (xs) => xs.map((x) => [x.textContent, x.getAttribute('title'), x.getAttribute('aria-label')]));
  out.warn = await page.$$eval('#sw-win .sw-warnline', (xs) => xs.map((x) => x.textContent));
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")
@pytest.mark.parametrize("edge", [True, False])
def test_cut_is_a_plus_not_a_red_box_in_a_real_browser(tmp_path, monkeypatch, edge):
    """후보 5 의 다 됐다고 보는 기준 — 문장 질의 `주변기기 공유가 꺼져 있다` 전체 탭에 `.sw-err` 0개, 묶음 머리에 「+」,
    가짜 `NO_EDGE`(코드 원천 없음)는 여전히 빨간 상자다. 본문 색인에 맞는 문서를 상한(`BODY_K`)보다 많이 실어 「더 있다」 를 낸다."""
    import search
    import searchstream
    from helpers import index_docs
    from test_search_1720 import _Src
    if edge:
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "Ctl.java").write_text('throw of(404, "FEATURE", "주변기기 공유가 꺼져 있다");\n', encoding="utf-8")
        monkeypatch.setattr(search, "_code_source", lambda: _Src(str(tmp_path)))
    else:
        monkeypatch.setattr(search, "_code_source", lambda: None)
    import textindex
    _slow(monkeypatch)
    monkeypatch.setattr(textindex, "BODY_K", 20)              # 「더 있다」 는 맞은 문서가 이 상한에 닿을 때다
    # 구가 글자 그대로 든 문서 몇(위쪽 목록으로 오른다)과 낱말만 흩어진 문서 많이(본문 묶음에 남는다) — 라이브 꼴
    index_docs([dict(kind="issue", key=f"i:{n}", title=f"이슈 {n}", body=f"현장에서 주변기기 공유가 꺼져 있다 했다 {n}",
                     label=f"#{n}", href=f"/issues/{n}") for n in range(1, 4)]
               + [dict(kind="issue", key=f"i:{n}", title=f"이슈 {n}", body=f"공유가 안 되면 주변기기를 보고, 꺼져 있다면 켠다 {n}",
                       label=f"#{n}", href=f"/issues/{n}") for n in range(4, 81)])
    js = tmp_path / "cut.mjs"
    js.write_text(_CUT_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as c:
        p = subprocess.run(["node", str(js), c.base], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["cut"] and all(t[:-1].isdigit() and t.endswith("+") and ti == al and ti == f"{t[:-1]}개보다 많다 — 낱말을 더 치면 좁혀진다"
                              for t, ti, al in out["cut"]), out
    assert not any(search.INDEX_CUT_NOTICE in x for x in out["err"] + out["warn"]), out
    if edge:
        assert out["err"] == [], out
    else:
        assert len(out["err"]) == 1 and searchstream.NO_EDGE in out["err"][0], out


def test_path_zero_does_not_claim_absence_when_partial():
    """갈래가 마감을 넘겨 0행으로 왔으면 「파일 N개에 없다」 가 거짓이다 — 덜 온 까닭을 싣고 「경로 고치기」 를 준다(머지 전
    사본 콘솔 확인: 첫 기동 직후 경로 「devicerelay, a, b, c, !test」 에서 코드 갈래가 마감 250ms 를 넘겨 0행)."""
    got = _node("""console.log(JSON.stringify([
      S.pathZero({q: 'FEATURE_DISABLED', text: 'a, b', files: 47817, partial: ['마감 250ms 초과 — 일부만']}),
      S.pathZero({q: 'FEATURE_DISABLED', text: 'a, b', files: 47817, partial: []}),
      S.pathZero({q: 'FEATURE_DISABLED', text: 'zz', files: 0, partial: ['마감 250ms 초과 — 일부만']})]));""")
    part, whole, none = got
    assert part["kind"] == "partial" and "없다" not in part["head"]
    assert part["items"][0] == "마감 250ms 초과 — 일부만" and part["acts"][0]["act"] == "path-fix"
    assert whole["kind"] == "empty"
    assert none["kind"] == "none"
