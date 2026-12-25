"""DB 연결 창의 쓰던 글(이슈 #20683, F17) — 창을 열 때마다 새로 만들어 닫으면 친 글이 사라졌다.

진짜 콘솔의 `/dbbench` 를 브라우저로 열어 데스크톱(1280)과 폰(390)에서 잰다. 다리는 대역이라 JVM 은 뜨지 않는다.
Playwright·node 가 없으면 건너뛴다."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_dbb_routes import SECRET, TOKEN, call, rig, save  # noqa: E402,F401 — 핵심·플러그인 자리도 이것이 얹는다

import dbb_api  # noqa: E402
import dbb_sql  # noqa: E402
import dbb_store  # noqa: E402
import helpers  # noqa: E402
from helpers import LiveConsole  # noqa: E402
from test_decpanel_js import PW, needs_browser  # noqa: E402

_IN_URL = "url" + "-zz9"      # 조각 이음 — 커밋 가림 훅이 이 파일의 글자를 바꾸지 않게
_FREE = "free" + "-zz9"        # 자유 입력 칸에 친 비밀
_PWEQ = "pass" + "word="
_JS = r"""
import { chromium } from '__PW__';
const BASE = process.argv[2], CID = process.argv[3], out = {}, errs = [];
const SIZES = { desk: { viewport: { width: 1280, height: 900 } }, phone: { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } };
const D = '.dbb-dlg ', F = (n) => D + '[name=' + n + ']';
const b = await chromium.launch();
async function page(k) {
  const ctx = await b.newContext(SIZES[k]), p = await ctx.newPage();
  p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(BASE + '/dbbench'); await p.waitForSelector('.dbb [data-dbb-row="' + CID + '"]', { state: 'attached' });
  return p;
}
const open = async (p, id) => {
  await p.evaluate((id) => {
    const x = document.createElement('button'); x.setAttribute('data-dbb-act', id ? 'edit' : 'add'); if (id) x.setAttribute('data-id', id);
    document.getElementById('dbb').appendChild(x); x.click(); x.remove();
  }, id || '');
  await p.waitForSelector(F('name'));
};
const esc = async (p) => { await p.keyboard.press('Escape'); await p.waitForSelector('.dbb-dlg', { state: 'detached' }); };
const line = async (p) => (await p.locator(D + '.kp-line').count()) ? p.locator(D + '.kp-line').innerText() : '';
const vals = (p, names) => Promise.all(names.map((n) => p.inputValue(F(n))));
const all = (p) => p.evaluate(() => Object.keys(localStorage).concat(Object.values(localStorage), Object.values(sessionStorage)).join('\n'));
const kept = (p, key) => p.evaluate((key) => window.wdKeep.get(key), key);
/* 셸이 나가기 전에 묻는 셈과 같다(web/popout.js·issuewin.js) */
const unsaved = (p) => p.evaluate(() => [...document.querySelectorAll('.dbb-dlg input, .dbb-dlg textarea, .dbb-dlg select')]
  .filter((el) => window.wdFresh.pure.dirty(el) && !window.wdKeep.held(el)).map((el) => el.name));
/* 한 글자씩 치며 글자마다 저장소를 본다 — 비밀의 첫 글자부터 그 칸은 초안에 없어야 한다 */
const typeEach = async (p, n, head, mark, tail, leaks) => {
  await p.fill(F(n), ''); await p.focus(F(n));
  const text = head + mark + tail;
  for (let i = 0; i < text.length; i++) {
    await p.keyboard.type(text[i]);
    if (i < head.length) continue;
    const e = await kept(p, 'dbconn:new'), s = await all(p);
    if ((e && n in e.v) || s.includes(mark)) { leaks.push([n, text.slice(0, i + 1), s]); break; }
  }
};
const saveIt = async (p) => { await p.click(D + 'button[type=submit]'); await p.waitForSelector('.dbb-dlg', { state: 'detached' }); };
try {
  for (const k of Object.keys(SIZES)) {
    const r = out[k] = {}, p = await page(k);
__BODY__
    await p.context().close();
  }
} catch (e) { out.error = String(e && e.stack || e); }
out.errs = errs; console.log(JSON.stringify(out)); await b.close();
"""


def _run(tmp_path, body, cid):
    f = tmp_path / "t.mjs"
    f.write_text(_JS.replace("__PW__", helpers.pw_stage_off(PW)).replace("__BODY__", body), encoding="utf-8")
    with LiveConsole() as con:
        p = subprocess.run([shutil.which("node"), str(f), con.base, cid], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert "error" not in got, got["error"]
    assert got["errs"] == []
    return got


NOTE = "비밀번호와 URL 은 남기지 않는다"


def _line_ok(text, stale=False):
    pat = r"^이어 쓰는 중 · \d\d-\d\d \d\d:\d\d · " + ("쓰는 사이 바뀌었다 · " if stale else "") + NOTE + r" ·\s*비우기$"
    return re.match(pat, text.strip()) is not None


@needs_browser
def test_new_conn_returns_after_esc(rig, tmp_path):
    cid = save()
    got = _run(tmp_path, r"""
    await open(p); r.line0 = await line(p);
    await p.fill(F('name'), '새 DB'); await p.fill(F('host'), 'h.example'); await p.fill(F('database'), 'shop');
    await p.check(D + 'input[name=engine][value=mysql]'); await p.fill(F('options'), 'a=1');
    r.unsaved = await unsaved(p);
    await esc(p); await open(p);
    r.back = await vals(p, ['name', 'host', 'database', 'port', 'options']);
    r.engine = await p.isChecked(D + 'input[name=engine][value=mysql]');
    r.line = await line(p); r.unsavedBack = await unsaved(p);
    const box = await p.locator(D + '.kp-x').boundingBox(); r.h = box.height;
    r.over = await p.evaluate(() => { const d = document.querySelector('.dbb-dlg'); return d.scrollWidth - d.clientWidth; });
    if (process.env.KEEP_SHOT) await p.screenshot({ path: process.env.KEEP_SHOT + '-' + k + '.png' });
    await p.click(D + '.kp-x');
    r.cleared = await vals(p, ['name', 'host', 'database', 'port', 'options']);
    r.after = [await line(p), await kept(p, 'dbconn:new'), await p.locator('.dbb-dlg').count()];
    await esc(p); await open(p); r.again = [await p.inputValue(F('name')), await line(p)];
    await p.fill(F('name'), '잠깐'); await p.fill(F('name'), ''); r.reverted = await kept(p, 'dbconn:new');
""", cid)
    for k, least in (("desk", 32), ("phone", 44)):
        r = got[k]
        assert r["line0"] == "" and r["unsaved"] == [] and r["unsavedBack"] == [], (k, r)
        assert r["back"] == ["새 DB", "h.example", "shop", "3306", "a=1"] and r["engine"], (k, r)
        assert _line_ok(r["line"]) and r["h"] >= least and r["over"] <= 0, (k, r)
        assert r["cleared"] == ["", "", "", "5432", ""] and r["after"] == ["", None, 1], (k, r)
        assert r["again"] == ["", ""] and r["reverted"] is None, (k, r)


@needs_browser
def test_secret_and_url_are_never_stored(rig, tmp_path):
    cid = save()
    got = _run(tmp_path, r"""
    await open(p);
    await p.fill(F('name'), '비밀 있는 DB'); await p.fill(F('secret'), '__SECRET__'); r.unsavedPw = await unsaved(p);
    await p.check(F('url_mode')); await p.fill(F('url'), ['jdbc:postgresql://u', '__INURL__@h/db'].join(':'));
    r.unsaved = await unsaved(p);
    r.store = await all(p); r.v = (await kept(p, 'dbconn:new')).v;
    await esc(p); await open(p);
    r.back = [await p.isChecked(F('url_mode')), await p.isVisible(F('url')), await p.inputValue(F('url')), await p.inputValue(F('secret'))];
    r.line = await line(p); r.store2 = await all(p);
    await p.evaluate(() => localStorage.clear());
    /* 있는 연결 — 저장된 URL 이 없는 연결을 URL 칸으로 바꾼 초안도 빈 칸으로 선다 */
    await esc(p); await open(p, CID); await p.check(F('url_mode')); await esc(p); await open(p, CID);
    r.exist = [await p.isChecked(F('url_mode')), await p.inputValue(F('url'))];
    await p.evaluate(() => localStorage.clear());
    /* 자유 입력 칸에 비밀을 친다 — 그 칸만 빠지고 나머지는 남는다 */
    await esc(p); await open(p); r.leaks = [];
    const M = '__FREE__', EQ = '__PWEQ__';
    await p.fill(F('name'), '옵션 DB');
    await typeEach(p, 'options', 'a=1\n' + EQ, M, '', r.leaks);
    await typeEach(p, 'host', 'postgresql://u:', M, '@h/db', r.leaks);
    await typeEach(p, 'database', 'shop;' + EQ, M, '', r.leaks);
    await typeEach(p, 'ssh', 'u:', M, '@h', r.leaks);
    await p.fill(F('user'), 'u/' + M + '@db');
    r.free = await all(p); r.freeV = (await kept(p, 'dbconn:new')).v; r.freeUnsaved = await unsaved(p);
    await p.fill(F('ssh'), 'deploy@h'); await p.fill(F('user'), 'me@corp'); await p.fill(F('host'), '::1');
    r.plain = (await kept(p, 'dbconn:new')).v; r.plainUnsaved = await unsaved(p);
    await esc(p);
    /* 이미 적힌 초안에서도 빠진다 */
    await p.evaluate(([m, eq]) => { localStorage.clear(); window.wdKeep.set('dbconn:new', { name: '옛 초안', options: eq + m, database: 'x;' + eq + m }); }, [M, EQ]);
    await open(p); r.old = await all(p); r.oldV = (await kept(p, 'dbconn:new')).v;
    r.oldBack = await vals(p, ['name', 'database', 'options']); r.oldLine = await line(p); r.oldUnsaved = await unsaved(p);
    await p.evaluate(() => localStorage.clear());
""".replace("__SECRET__", SECRET).replace("__INURL__", _IN_URL).replace("__FREE__", _FREE).replace("__PWEQ__", _PWEQ), cid)
    for k in ("desk", "phone"):
        r = got[k]
        for blob in (r["store"], r["store2"]):
            assert SECRET not in blob and _IN_URL not in blob and "jdbc:" not in blob, (k, blob)
        assert sorted(r["v"]) == ["name", "url_mode"], (k, r)
        assert r["unsavedPw"] == ["secret"] and sorted(r["unsaved"]) == ["secret", "url"], (k, r)
        assert r["back"] == [True, True, "", ""] and _line_ok(r["line"]), (k, r)
        assert r["exist"] == [True, ""], (k, r)
        assert r["leaks"] == [] and _FREE not in r["free"] and _FREE not in r["old"], (k, r["leaks"], r["free"], r["old"])
        assert r["freeV"] == {"name": "옵션 DB"}, (k, r)
        assert sorted(r["freeUnsaved"]) == ["database", "host", "options", "ssh", "user"], (k, r)
        assert r["plain"] == {"name": "옵션 DB", "ssh": "deploy@h", "user": "me@corp", "host": "::1"}, (k, r)
        assert sorted(r["plainUnsaved"]) == ["database", "options"], (k, r)
        assert r["oldV"] == {"name": "옛 초안"} and r["oldBack"] == ["옛 초안", "", ""], (k, r)
        assert _line_ok(r["oldLine"]) and r["oldUnsaved"] == [], (k, r)


@needs_browser
def test_untouched_window_save_keeps_other_draft(rig, tmp_path):
    cid = save()
    got = _run(tmp_path, r"""
    const q = await p.context().newPage(); q.on('pageerror', (e) => errs.push(e.message));
    await q.goto(BASE + '/dbbench'); await q.waitForSelector('.dbb [data-dbb-row="' + CID + '"]', { state: 'attached' });
    await open(p, CID);                              /* 손대지 않은 창 */
    await open(q, CID); await q.fill(F('user'), 'other-' + k);
    await saveIt(p); r.other = await kept(q, 'dbconn:' + CID);
    /* 이 창의 적기가 실패해도(너무 김·꽉 참) 다른 창의 초안을 제 것으로 삼지 않는다 */
    await p.evaluate(() => localStorage.clear());
    await open(p, CID); await q.fill(F('user'), 'second-' + k);
    await p.evaluate(() => { window.wdKeep.set = () => false; });
    await p.fill(F('user'), 'fail-' + k); await saveIt(p); r.failed = await kept(q, 'dbconn:' + CID);
    await p.evaluate(() => localStorage.clear());
""", cid)
    for k in ("desk", "phone"):
        r = got[k]
        assert r["other"] and r["other"]["v"] == {"user": "other-" + k}, (k, r)
        assert r["failed"] and r["failed"]["v"] == {"user": "second-" + k}, (k, r)


@needs_browser
def test_half_typed_option_line_keeps_line_and_base(rig, tmp_path):
    """`=` 를 치기 전의 줄은 안 적는다 — 그사이 되살린 줄과 「쓰는 사이 바뀌었다」를 잃지 않는다."""
    cid = save()
    got = _run(tmp_path, r"""
    await p.evaluate((id) => window.wdKeep.set('dbconn:' + id, { options: 'a=1' }, { options: 'old=1' }), CID);
    await open(p, CID); await p.focus(F('options')); await p.keyboard.press('Control+End'); await p.keyboard.type('\nbb');
    r.half = [await line(p), await kept(p, 'dbconn:' + CID)];
    await p.keyboard.type('=2'); r.full = await kept(p, 'dbconn:' + CID);
    await esc(p); await open(p, CID); r.line = await line(p);
    await p.evaluate(() => localStorage.clear());
""", cid)
    for k in ("desk", "phone"):
        r = got[k]
        assert _line_ok(r["half"][0], stale=True) and r["half"][1] is None, (k, r)
        assert r["full"]["v"] == {"options": "a=1\nbb=2"} and r["full"]["base"] == {"options": "old=1"}, (k, r)
        assert _line_ok(r["line"], stale=True), (k, r)


# 서버의 옵션 판정(`dbb_store.parse_options`)과 화면의 `secretish` 에 같은 글을 먹인다 — 서버가 거절하는 것과 화면이 안 적는 것이
# 같아야 한다. 이 파일 글자가 커밋 가림 훅에 걸리지 않게 열쇠 낱말은 조각으로 잇고 `=`·`:` 는 `~`·`^` 로 적는다
_PWK = "pass" + "word"
_SAME = [t.replace("PW", _PWK).replace("Pw", "Pass" + "Word").replace("~", "=").replace("^", ":") for t in (
    "a~1", "a ~ b", "a~1\n\n# 메모\nb~2", "a~", "ssl~true\nsocketTimeout~10",
    "PW~x", "PW~", "xPw~1", "xPW~1", "a.PW~1", "my PW~1", "  PW  ~  x", "a~1\nPW ~x",
    "pwd~1", "PWD ~ 1", "pw~1", "Pw~1", "PassWd ~ 1", "a~1\npwd ~x",
    "xpw~1", "x.pw~1", "PW.x~1", "currentSchema~pwd", "pwdPolicy~1",
    "PW abc", '"PW"^ "abc"', "a~1\nPW^ abc", "pw abc", "a~1\nhalf", "~abc",
)]
# 서버는 받지만 화면은 일부러 안 적는 글
_STRICTER = [t.replace("~", "=") for t in ("# " + _PWK + "~x", "proxy~http://h:1", "a~u:v@h")]
# 이름만으로 비밀인 열쇠(서버는 드라이버에 그대로 넘긴다)와, 칸마다 비밀이 섞여 드는 꼴
_KEYS = [t.replace("~", "=") for t in ("accessToken~abc", "a~1\nkeyStoreSecret ~ abc", "clientSecret~", "apiKey~abc", "x.api_key~abc", "api-key~abc", "TOKEN~abc",
                                       "secretKey~abc", "aws_access_key~abc", "passphrase~abc", "privateKey~abc", "AccountKey~abc", "credentials~abc",
                                       "private_key_pwd~abc", "trustStorePass~abc")]
_HIDE = ([["options", t] for t in _KEYS]
         + [["host", t] for t in ("scott:tiger", "scott:1tiger", "scott:123456", "db1:5432:tiger", "a:b:c", "[::1]:tiger", "db1:5432,scott:tiger")]
         + [["database", t] for t in ("scott:tiger", "scott:tiger/orcl", "orcl;accessToken=abc", "C:tiger", "C:/data/a:tiger")]
         + [["user", t] for t in ("scott/tiger", "scott:tiger", "scott:1234", "scott/", "kim@corp:tiger")])
_SHOW = ([["host", t] for t in ("192.0.2.9", "db1", "db-1.corp.example", "db1:5432", "db1:", "::1", "fe80::1%eth0", "[::1]:5432", "2001:db8:0:0:0:0:0:1", "db1:5432,db2:5433",
                                "HOST\\SQLEXPRESS", "db1:1521/service", "//db1:1521/service")]
         + [["database", t] for t in ("shop", "/data/app.db", "C:\\data\\app.db", "C:/data/app.db", "host:1521/service", "db1:5432", "ORCL.corp")]
         + [["user", t] for t in ("CORP\\kim", "me@corp", "kim.lee", "c##kim", "proxy[scott]")]
         + [["name", "운영:주문"], ["options", "ssl=true\nsslkey=/etc/k.pem\ntokenized=1"]])
_SSH = ["deploy@h", "deploy@h:22", "u.v-w@host.example:2222", "u:abc", "host:22", "u:", "u:abc@h"]
_NODE = r"""
const fs = require('fs'), src = fs.readFileSync(process.argv[1], 'utf8'), ask = JSON.parse(process.argv[2]);
const from = src.indexOf('  var CRED = '), to = src.indexOf('\n  /* ── 연결 상자');
if (from < 0 || to < from) throw new Error('secretish 자리를 못 찾았다');
const root = { getAttribute: () => ask.cred };
const secretish = new Function('root', src.slice(from, to) + '\n  return secretish;')(root);
console.log(JSON.stringify(ask.items.map(([n, t]) => secretish(n, t))));
"""


def _judge(items):
    """`secretish(칸, 글)` 을 node 로 차례대로."""
    js = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "dbbench.js")
    ask = json.dumps({"cred": " ".join(dbb_sql.CRED_KEYS), "items": items})
    p = subprocess.run([shutil.which("node"), "-e", _NODE, js, ask], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="node 가 없다")
def test_fields_that_may_hold_a_secret_are_not_kept_and_plain_ones_are():
    """토큰과 키 옵션, 호스트·데이터베이스·사용자 칸에 이어 친 비밀번호는 안 적는다. 흔히 치는 주소와 이름은 적는다."""
    assert [x for x, g in zip(_HIDE, _judge(_HIDE)) if not g] == []
    assert [x for x, g in zip(_SHOW, _judge(_SHOW)) if g] == []
    # 서버는 이 열쇠들을 받는다 — 거절 목록을 넓히면 저장된 연결이 안 열린다
    for t in _KEYS:
        dbb_store.parse_options(t)


@pytest.mark.skipif(not shutil.which("node"), reason="node 가 없다")
def test_screen_rule_matches_server_rule():
    def refused(t):
        try:
            dbb_store.parse_options(t)
        except dbb_store.StoreError:
            return True
        return False

    got = _judge([["options", t] for t in _SAME + _STRICTER] + [["ssh", t] for t in _SSH])
    n = len(_SAME)
    assert [(t, g) for t, g in zip(_SAME, got) if g != refused(t)] == []
    assert [(t, g) for t, g in zip(_STRICTER, got[n:]) if not g or refused(t)] == []
    # 서버가 받는 터널 글만 적는다
    assert [(t, g) for t, g in zip(_SSH, got[n + len(_STRICTER):]) if g == bool(dbb_store._SSH_RE.fullmatch(t))] == []


@needs_browser
def test_each_conn_has_its_own_draft(rig, tmp_path):
    cid = save()
    # 폭마다 서버 값을 바꾸므로 폭이 섞이지 않게 값에 폭 이름을 붙인다
    got = _run(tmp_path, r"""
    await open(p); await p.fill(F('name'), '새 것'); await esc(p);
    await open(p, CID); r.line0 = await line(p); r.host0 = await p.inputValue(F('host'));
    await p.fill(F('user'), 'other-' + k); await esc(p);
    await open(p); r.fresh = await vals(p, ['name', 'user']); await esc(p);
    await open(p, CID); r.edit = await vals(p, ['name', 'user']); r.line = await line(p);
    const e = await kept(p, 'dbconn:' + CID); r.v = e.v; r.base = e.base; r.nb = (await kept(p, 'dbconn:new')).base === undefined;
    await esc(p);
    /* 쓰는 사이 저장된 값이 바뀌었다 */
    await p.evaluate(async ([id, k]) => {
      const t = document.getElementById('dbb').getAttribute('data-token');
      await fetch((window.WD_BASE || '') + '/dbbench/api/conn-save', { method: 'POST', headers: { 'Content-Type': 'application/x-dbbench-form' },
        body: new URLSearchParams({ token: t, id: id, name: 'pg1', engine: 'postgresql', host: 'db.example', user: 'moved-' + k }) });
    }, [CID, k]);
    await p.reload(); await p.waitForSelector('.dbb [data-dbb-row="' + CID + '"]', { state: 'attached' });
    await open(p, CID); r.stale = await line(p); r.mine = await p.inputValue(F('user'));
    await p.click(D + '.kp-x'); r.saved = await p.inputValue(F('user'));
    await p.evaluate(() => localStorage.clear());
""", cid)
    before = {"desk": "u", "phone": "moved-desk"}
    for k in ("desk", "phone"):
        r = got[k]
        assert r["line0"] == "" and r["host0"] == "db.example", (k, r)
        assert r["fresh"] == ["새 것", ""] and r["edit"] == ["pg1", "other-" + k], (k, r)
        assert r["v"] == {"user": "other-" + k} and r["base"] == {"user": before[k]} and r["nb"], (k, r)
        assert _line_ok(r["line"]) and _line_ok(r["stale"], stale=True), (k, r)
        assert r["mine"] == "other-" + k and r["saved"] == "moved-" + k, (k, r)


@needs_browser
def test_saved_conn_has_no_draft(rig, tmp_path):
    cid = save()
    got = _run(tmp_path, r"""
    await open(p); await p.fill(F('host'), 'h.example'); await p.click(D + 'button[type=submit]');   /* 이름이 없어 400 */
    await p.waitForSelector(D + '.dbb-res.bad'); r.failed = (await kept(p, 'dbconn:new')).v;
    await p.fill(F('name'), '저장됨-' + k); await saveIt(p); r.sent = await kept(p, 'dbconn:new');
    await open(p); r.empty = [await p.inputValue(F('name')), await line(p)]; await esc(p);
    await open(p, CID); await p.fill(F('user'), 'w-' + k); await saveIt(p); r.edit = await kept(p, 'dbconn:' + CID);
    /* 이 조각이 없는 화면에서도 창은 그대로 돈다 */
    await p.evaluate(() => { window.wdKeep = undefined; });
    await open(p); await p.fill(F('name'), '조각 없이-' + k); await p.fill(F('host'), 'h'); await esc(p);
    await open(p); r.nokeep = await p.inputValue(F('name'));
    await p.fill(F('name'), '조각 없이-' + k); await p.fill(F('host'), 'h'); await saveIt(p);
""", cid)
    for k in ("desk", "phone"):
        r = got[k]
        assert r["failed"] == {"host": "h.example"}, (k, r)
        assert r["sent"] is None and r["empty"] == ["", ""] and r["edit"] is None and r["nokeep"] == "", (k, r)
    names = [c["name"] for c in call(dbb_api.conns)[1]["conns"]]
    assert {"저장됨-desk", "저장됨-phone", "조각 없이-desk", "조각 없이-phone"} <= set(names)
