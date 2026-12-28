"""화면째 나가는 폼을 먼저 묻는 길(이슈 #20765, `web/secretgate.js` ②)이 이미 있던 폼 듣개와 부딪히지 않는지 — 진짜 셸 묶음과 `web/launch.js`·
`web/req_card.js`·`web/sessions.js` 를 진짜 브라우저에 싣고 서버의 답만 시험이 준다. 묻고 나서 같은 폼을 다시 내므로, 한 번 쓰는 표식을 지닌
듣개는 둘째 제출을 새 제출로 읽는다. Playwright 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui
from test_decpanel_js import PW, needs_browser

pytestmark = needs_browser

_JS = r"""
import { chromium } from '__PW__/index.mjs';
import fs from 'fs';
import http from 'http';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), out = {}, errs = [];
const b = await chromium.launch(), wait = (ms) => new Promise((r) => setTimeout(r, ms));
const TK = '<input type="hidden" name="token" value="tk">';
const page = (body, js = '') => `<!doctype html><html><body><main>${body}</main><script src="/shell.js"></script><script src="/page.js"></script><script>${js}</script></body></html>`;
const G = { sum: 'a'.repeat(32), hits: [{ where: '글', line: 3, kind: '비밀번호' }], can: 'no', issue: 0, name: '', why: '번호가 없다' };
/* 서버 — `d.check` 가 `/secret/check` 의 답, `say(답, 화면인가)` 가 그 밖 POST 의 답. 화면째 온 POST 는 `nav`, 스크립트의 것은 `xhr` 에 쌓인다 */
async function open(body, o = {}) {
  const ctx = await b.newContext(), d = { nav: [], xhr: [], checks: 0, allows: 0, asked: 0, check: o.check || (() => null) };
  ctx.setDefaultTimeout(6000);
  const srv = http.createServer(async (q, r) => {
    let body1 = ''; for await (const c of q) body1 += c;
    const path = q.url.split('?')[0], send = (status, type, t, more) => { r.writeHead(status, { 'content-type': type + '; charset=utf-8', ...more }); r.end(t); };
    const html = (t, status = 200) => send(status, 'text/html', `<!doctype html><h1>${t}</h1>`), json = (x, status = 200) => send(status, 'application/json', JSON.stringify(x));
    const js = /^\/(shell|page)\.js$/.exec(path), whole = q.headers['sec-fetch-mode'] === 'navigate';
    if (js) return send(200, 'text/javascript', A[js[1]]);
    if (q.method !== 'POST') return path === '/issues/1' ? send(200, 'text/html', page(body, o.js)) : path === '/login' ? html('로그인') : html('없다', 404);
    if (path === '/secret/check') { d.checks++; const g = d.check(); return g ? json({ error: '글 3번째 줄', secret_gate: g }, 422) : json({ ok: true }); }
    if (path === '/secret/allow') { d.allows++; return json({ ok: true }); }
    (whole ? d.nav : d.xhr).push([path, body1]);
    if (d.nav.length + d.xhr.length > 12) return r.destroy();
    return o.say ? o.say({ html, json, send }, whole) : html('저장됐다');
  });
  await new Promise((go) => srv.listen(0, '127.0.0.1', go)); srv.unref();
  const p = d.p = await ctx.newPage();
  p.on('pageerror', (e) => errs.push(e.message));
  p.on('dialog', (x) => { d.asked++; x.accept(); });
  await p.goto(`http://127.0.0.1:${srv.address().port}/issues/1`); await wait(150);
  d.head = () => p.evaluate(() => { const h = document.querySelector('h1'); return h && h.textContent; });
  d.sum = async () => ({ nav: d.nav.map((x) => x[0]), xhr: d.xhr.map((x) => x[0]), checks: d.checks, asked: d.asked, head: await d.head() });
  d.press = async (k) => { await p.locator('dialog.secgate[open]').waitFor(); await wait(450); await p.click(`dialog.secgate [data-sg=${k}]`); await wait(300); };
  return d;
}
const T = {
"""
_TAIL = r"""
};
try { out.got = await T[process.argv[3]](); } catch (e) { out.error = String(e && e.stack || e); }
out.errs = errs;
console.log(JSON.stringify(out));
await b.close();
process.exit(0);
"""


def _run(tmp_path, name, js):
    """장면 하나 — `js` 는 `async 이름() {…}` 의 몸이다."""
    f, a = tmp_path / "t.mjs", tmp_path / "a.json"
    f.write_text((_JS + f"async {name}() {{\n{js}\n}}" + _TAIL).replace("__PW__", PW), encoding="utf-8")
    a.write_text(json.dumps({"shell": "\n;\n".join(ui.SHELL_JS_PARTS), "page": "\n;\n".join((ui.FEEL_JS, ui.LAUNCH_JS, ui.REQ_CARD_JS, ui.SESSIONS_JS))}),
                 encoding="utf-8")
    p = subprocess.run([shutil.which("node"), str(f), str(a), name], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert "error" not in got, got["error"]
    assert got["errs"] == []
    return got["got"]


_LAUNCH = """`<form class="lform" data-launch data-stop-first="1" data-round="2" data-cur-round="1" data-bg8="aaaaaaaa" action="/issues/1/session" method="post"
  onsubmit="return confirm('x')">${TK}<textarea name="prompt">발사 전문</textarea><button type="submit" name="how" value="now">띄우기</button></form>`"""


@pytest.mark.parametrize("gated", [False, True])
def test_stop_and_launch_asks_once_and_goes(tmp_path, gated):
    """`web/launch.js` 의 확인 창은 한 번 쓰는 표식(`lcOk`)으로 지나간다 — 묻고 다시 낸 폼을 처음 누름으로 읽으면 창이 끝없이 다시 뜬다."""
    got = _run(tmp_path, "launch", f"""
      const d = await open({_LAUNCH}, {{ check: () => {'G' if gated else 'null'} }}); let rounds = 0;
      await d.p.click('form button[type=submit]');
      for (let i = 0; i < 3; i++) {{ if (!(await d.p.locator('dialog.lconfirm[open]').waitFor({{ timeout: 1500 }}).then(() => 1, () => 0))) break; rounds++;
        await wait(200); await d.p.click('dialog.lconfirm [data-go]'); {"await d.press('allow');" if gated else ""} await wait(600); }}
      return {{ rounds, how: d.nav[0] && d.nav[0][1].includes('how=now'), ...await d.sum() }};""")
    assert got == {"rounds": 1, "how": True, "nav": ["/issues/1/session"], "xhr": [], "checks": 1, "asked": 0, "head": "저장됐다"}


_STAY = """`<form data-stay action="/issues/1/log" method="post">${TK}<textarea name="text">보통 글</textarea><button type="submit">남기기</button></form>`"""


@pytest.mark.parametrize("login", [False, True])
def test_a_stay_form_shows_the_page_the_server_drew(tmp_path, login):
    """`web/fresh.js` 는 302 가 아닌 답과 로그인 화면이면 폼을 화면째 한 번 더 낸다. 그 제출을 새 제출로 읽으면 같은 POST 가 끝없이 되풀이된다."""
    say = ("s.send(302, 'text/html', '', { location: '/login' })" if login else "s.html('서버가 그린 화면')")
    got = _run(tmp_path, "stay", f"""
      const d = await open({_STAY}, {{ say: (s) => {say} }}); await d.p.click('form button[type=submit]'); await wait(1500); return d.sum();""")
    assert got == {"nav": ["/issues/1/log"], "xhr": ["/issues/1/log"], "checks": 1, "asked": 0, "head": "로그인" if login else "서버가 그린 화면"}


def test_a_requirement_form_falls_back_to_the_page_once(tmp_path):
    got = _run(tmp_path, "rq", """
      const d = await open(`<form data-rq action="/issues/1/req" method="post">${TK}<textarea name="text">물음</textarea><button type="submit">담기</button></form>`,
        { js: 'window.nxToast = window.nxToast || function(){};', say: (s, whole) => s.html('화면', whole ? 200 : 500) });
      await d.p.click('form button[type=submit]'); await wait(1500); return d.sum();""")
    assert got == {"nav": ["/issues/1/req"], "xhr": ["/issues/1/req"], "checks": 1, "asked": 0, "head": "화면"}


_SL = """`<div id="sl" data-list="/sessions/list"><div class="sl-dec"><form action="/decisions/3/answer" method="post">${TK}<input type="text" name="text" value="시연 서버로"><button type="submit" class="go">직접</button></form>
  <form action="/decisions/3/answer" method="post">${TK}<button type="submit" class="opt" name="opt" value="1">1) 하나</button></form></div></div>`"""


def test_the_answer_box_of_the_session_list_is_sent_and_reopens_when_refused(tmp_path):
    """`web/sessions.js` 는 답 상자를 한 번만 받게 잠근다 — 묻는 동안의 제출은 나간 것이 아니다. 고쳐 쓰기로 닫으면 상자가 풀려 있어야 한다."""
    got = _run(tmp_path, "sl", f"""
      const d = await open({_SL}), plain = (await d.p.click('.go'), await wait(700), await d.sum());
      const e = await open({_SL}, {{ check: () => e2.g }}); await e.p.click('.go'); await e.press('edit');
      const shut = await e.p.evaluate(() => [...document.querySelectorAll('.sl-dec button')].map((x) => x.disabled)), sent = e.nav.length;
      e2.g = null; await e.p.fill('input[name=text]', '고친 답'); await e.p.click('.go'); await wait(700);
      return {{ plain, shut, sent, after: await e.sum() }};""".replace("const d = await", "const e2 = { g: G }, d = await"))
    assert got["plain"] == {"nav": ["/decisions/3/answer"], "xhr": [], "checks": 1, "asked": 0, "head": "저장됐다"}
    assert got["shut"] == [False, False] and got["sent"] == 0
    assert got["after"]["nav"] == ["/decisions/3/answer"] and got["after"]["checks"] == 2


_PLAIN = """`<form action="/issues/1" method="post" onsubmit="return confirm('바꿀까')">${TK}<textarea name="body">글</textarea><button type="submit" name="b" value="1">저장</button></form>`"""


def test_an_ordinary_form_goes_once_and_a_confirm_asks_once(tmp_path):
    got = _run(tmp_path, "plain", f"const d = await open({_PLAIN}); await d.p.click('form button'); await wait(700); return {{ b: d.nav[0][1].endsWith('b=1'), ...await d.sum() }};")
    assert got == {"b": True, "nav": ["/issues/1"], "xhr": [], "checks": 1, "asked": 1, "head": "저장됐다"}


def test_a_refused_form_can_be_edited_and_then_passed(tmp_path):
    got = _run(tmp_path, "gate", f"""
      const d = await open({_PLAIN}, {{ check: () => G }}); await d.p.click('form button'); await d.press('edit');
      const kept = [d.nav.length, await d.p.inputValue('textarea'), await d.p.isEnabled('form button')];
      await d.p.click('form button'); await d.press('allow'); await wait(400); return {{ kept, allows: d.allows, ...await d.sum() }};""")
    assert got == {"kept": [0, "글", True], "allows": 1, "nav": ["/issues/1"], "xhr": [], "checks": 2, "asked": 2, "head": "저장됐다"}


def test_settings_are_not_asked(tmp_path):
    """서버가 안 훑는 길이다 — 알림 주소 같은 값을 헛되이 한 번 더 보내지 않는다."""
    got = _run(tmp_path, "settings", """
      const d = await open(`<form action="/settings/save" method="post">${TK}<input type="text" name="ntfy" value="값"><button type="submit">저장</button></form>`);
      await d.p.click('form button'); await wait(500); return d.sum();""")
    assert got == {"nav": ["/settings/save"], "xhr": [], "checks": 0, "asked": 0, "head": "저장됐다"}


_ROGUE = """`document.addEventListener('submit', function(e){ var f = e.target; if (window.__pass) return; e.preventDefault();
  fetch(f.action, { method: 'POST', body: 'n=' + Math.random() }).catch(function(){}).then(function(){ f.elements.stamp.value = Math.random(); window.__pass = 1; f.requestSubmit(); window.__pass = 0; }); });`"""


@pytest.mark.parametrize("how", ["ok", "allow", "edit"])
def test_one_press_is_asked_at_most_once_whatever_other_scripts_do(tmp_path, how):
    """약속(`__sgGo` 면 물러난다)을 모르는 듣개가 제 표식을 잃고 폼을 되풀이해 내도 묻기는 한 번이다. 고쳐 쓰기로 닫은 뒤의 제출은 사람이 낸 것이 아니라 막는다."""
    got = _run(tmp_path, "rogue", f"""
      const d = await open(`<form action="/issues/1/x" method="post">${{TK}}<input type="hidden" name="stamp"><textarea name="t">글</textarea><button type="submit">보내기</button></form>`,
        {{ js: {_ROGUE}, check: () => {'null' if how == 'ok' else 'G'} }});
      await d.p.click('form button'); {"" if how == "ok" else f"await d.press('{how}');"} await wait(900);
      if ('{how}' === 'edit') await d.p.evaluate(() => {{ window.__pass = 1; document.querySelector('form').requestSubmit(); window.__pass = 0; }});
      await wait(300); return {{ shown: await d.p.locator('dialog.secgate[open]').count(), ...await d.sum() }};""")
    assert got["checks"] == 1 and got["shown"] == 0
    assert got["nav"] == ([] if how == "edit" else ["/issues/1/x"])


@pytest.mark.parametrize("json_caller", [False, True])
def test_the_reason_is_readable_after_the_callers_deadline(tmp_path, json_caller):
    """알림이 떠 있는 동안 부른 쪽의 시한이 지나면 처음 답의 본문은 못 읽는다 — 받아 둔 글로 새 답을 지어 준다."""
    got = _run(tmp_path, "late", f"""
      const d = await open('<p>글</p>', {{ say: (s) => s.json({{ error: '글 3번째 줄', secret_gate: G }}, 422) }});
      const p = d.p.evaluate(async (fmt) => {{ const a = new AbortController(); setTimeout(() => a.abort(), 200);
        const r = await fetch('/issues/1/chat', {{ method: 'POST', body: new URLSearchParams(Object.assign({{ token: 'tk', text: 'x' }}, fmt)), signal: a.signal }}); return [r.status, (await r.json()).error, wdSecret.asking()]; }},
        {"{ fmt: 'json' }" if json_caller else "{}"});
      await d.press('edit'); return {{ got: await p, n: d.xhr.length }};""")
    assert got == {"got": [422, "글 3번째 줄", False], "n": 1}
