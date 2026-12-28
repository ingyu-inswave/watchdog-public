"""들고 있는 결정 답은 먼저 묻는다(이슈 #20765 설계 4.3) — 대화 카드(web/deccard.js)와 행 판(web/decpanel.js → web/swipe.js `defer`)을 진짜
콘솔과 브라우저로 잰다. 묻는 동안의 때를 고르는 시험은 `wdSecret.check` 를 대역으로 갈고, 나머지는 서버의 문과 알림을 그대로 쓴다.
`swipe.js` 만의 규칙은 tests/test_swipe_defer_js.py 가 잰다."""

import pytest

from test_decision_draft_js import _TWO, _seed, con  # noqa: F401  (con 은 픽스처)
from test_decpanel_js import needs_browser
from test_hold_js import ONE, _ROW, _drive, _state, shell_on  # noqa: F401  (shell_on 은 autouse 픽스처)

pytestmark = needs_browser

_SG = r"""
const checks = []; ctx.on('request', (r) => { if (/\/secret\/check/.test(r.url())) checks.push(r.url()); });
/* 값은 시험마다 새로 짓는다 — 넘긴 값은 서버(시험 프로세스)가 10분 기억한다 */
const SECRET = '시연 서버야\n' + 'pw' + 'd: demo-' + Math.random().toString(36).slice(2, 10) + '-Zx';
/* 묻는 때를 시험이 고른다 */
const stub = (f) => f.evaluate(() => { window.__sg = []; window.wdSecret.check = (u, b) => new Promise((r) => window.__sg.push({u: String(u), b: String(b), r})); });
const asks = (f) => f.evaluate(() => window.__sg.map((x) => [new URL(x.u, location.href).pathname, x.b.replace(/token=[^&]*&?/, '')]));
const tell = (f, i, a) => f.evaluate(([i, a]) => window.__sg[i].r(a), [i, a]);
const write = (f, t) => f.evaluate((t) => { const x = document.querySelector('#deccard [data-dc-text]'); x.value = t; x.dispatchEvent(new Event('input', { bubbles: true })); }, t);
const box = (f) => f.evaluate(() => { const x = document.querySelector('#deccard [data-dc-text]'); return x ? x.value : null; });
const lines = (f) => f.evaluate(() => document.querySelectorAll('.dc-out').length);
const undoLine = (f) => f.locator('.dc-out [data-dc-undo]').first().click();
const raw = () => open(TALK + '#dec-' + D[0], true);
/* 앱을 바꾸거나 화면이 꺼진 것 */
const seen = (p, v) => p.evaluate((v) => { Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => v }); Object.defineProperty(document, 'hidden', { configurable: true, get: () => v === 'hidden' }); document.dispatchEvent(new Event('visibilitychange')); }, v);
const notice = (f) => f.locator('dialog.secgate[open]');
const press = async (f, k) => { await sleep(600); await notice(f).locator(`[data-sg=${k}]`).click(); await notice(f).waitFor({ state: 'detached' }); };
"""


def _run(tmp_path, con, iid, ids, js, shell="desk"):  # noqa: F811
    return _drive(tmp_path, con, iid, ids, _SG + js + "\nout.checks = checks.length;", shell)


def test_card_asks_at_hold_start_only_for_typed_text(con, tmp_path):  # noqa: F811
    iid, ids = _seed(ONE)
    got = _run(tmp_path, con, iid, ids, r"""
      const p = await raw(); await stub(p);
      await answer(p, 1); out.button = await asks(p); await sleep(300); await undoLine(p);
      await write(p, 'hello'); await sleep(700); await p.locator('#deccard [data-dc-go]').first().click(); await sleep(300);
      out.typed = await asks(p); await undoLine(p);
    """)
    assert got["button"] == [] and got["posts"] == [], got
    assert [u for u, _b in got["typed"]] == [f"/decisions/{ids[0]}/answer"] and "text=hello" in got["typed"][0][1], got


def test_card_holds_until_told_and_edit_keeps_the_text(con, tmp_path):  # noqa: F811
    """시간이 다 돼도 답이 오기 전에는 안 나간다. 「고쳐 쓴다」는 되돌리기와 같고, 묻는 동안 되돌리면 늦게 온 답은 아무것도 안 한다."""
    iid, ids = _seed(ONE)
    got = _run(tmp_path, con, iid, ids, r"""
      const p = await raw(); await stub(p); await write(p, 'hello'); await answer(p, 1); await sleep(11000);
      out.mid = [posts.length, await lines(p)];
      await tell(p, 0, 'edit'); await sleep(500); out.edit = [posts.length, await lines(p), await box(p)];
      const again = async () => { await sleep(700); await p.locator('#deccard [data-dc-go]').first().click(); await p.waitForSelector('.dc-out [data-dc-undo]'); };
      await again(); await undoLine(p); await tell(p, 1, 'allow'); await sleep(11000); out.undone = [posts.length, await lines(p), await box(p)];
      await again(); await sleep(11000); out.wait = posts.length; await tell(p, 2, 'ok'); await sleep(1500);
    """)
    assert got["mid"] == [0, 1] and got["edit"] == [0, 0, "hello"] and got["undone"] == [0, 0, "hello"], got
    assert got["wait"] == 0 and len(got["posts"]) == 1 and _state(ids[0]) == ("answered", 1), got


def test_card_two_held_answers_are_settled_each_by_its_own(con, tmp_path):  # noqa: F811
    iid, ids = _seed(*_TWO)
    got = _run(tmp_path, con, iid, ids, r"""
      const p = await raw(); await stub(p);
      await write(p, 'first'); await one(p, D[0], 1); await sleep(600); await write(p, 'second'); await one(p, D[1], 1);
      out.asked = (await asks(p)).length;
      await tell(p, 0, 'edit'); await tell(p, 1, 'ok'); await sleep(500); out.lines = await lines(p); await sleep(11000);
    """)
    assert got["asked"] == 2 and got["lines"] == 1 and len(got["posts"]) == 1, got
    assert _state(ids[0])[0] == "open" and _state(ids[1])[0] == "answered", got


@pytest.mark.parametrize("shell", ["desk", "phone"])
def test_leaving_while_asking_goes_by_beacon_not_to_the_shell(con, tmp_path, shell):  # noqa: F811
    iid, ids = _seed(ONE)
    got = _run(tmp_path, con, iid, ids, r"""
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await stub(f); await write(f, 'hello'); await answer(f, 1);
      await go(p, '/inbox'); await sleep(1500); out.bar = await bar(p);
    """, shell)
    assert got["bar"] == "" and [x[0] for x in got["posts"]] == ["ping"] and _state(ids[0]) == ("answered", 1), got


def test_card_with_the_real_gate(con, tmp_path):  # noqa: F811
    """알림은 들고 있기 시작에 뜨고, 떠 있는 동안 시간이 다 돼도 안 나간다. 「고쳐 쓴다」면 글이 남고, 「그대로」면 나가서 저장된다."""
    iid, ids = _seed(ONE)
    got = _run(tmp_path, con, iid, ids, r"""
      const p = await raw(); await write(p, SECRET); await answer(p, 1);
      await notice(p).waitFor(); await sleep(11000); out.mid = posts.length;
      await press(p, 'edit'); await sleep(500); out.edit = [posts.length, await lines(p), await box(p) === SECRET];
      await sleep(700); await p.locator('#deccard [data-dc-go]').first().click(); await notice(p).waitFor(); await press(p, 'allow'); await sleep(11500);
    """)
    assert got["mid"] == 0 and got["edit"] == [0, 0, True], got
    assert len(got["posts"]) == 1 and got["checks"] == 2 and _state(ids[0]) == ("answered", 1), got


@pytest.mark.parametrize("pick", ["allow", "edit"])
def test_left_while_the_notice_is_up(con, tmp_path, pick):  # noqa: F811
    """알림이 뜬 채 다른 앱에 갔다 오면 그새 낸 답은 서버가 거절한 것이다. 「그대로」면 한 번 더 나가 저장되고(`/answer` 로 물은 승인이 `answers` 에도
    듣는다), 「고쳐 쓴다」면 결정은 열린 채 글이 카드에 남는다."""
    iid, ids = _seed(ONE)
    got = _run(tmp_path, con, iid, ids, r"""
      const p = await raw(); await write(p, SECRET); await answer(p, 1); await notice(p).waitFor();
      await seen(p, 'hidden'); await sleep(1500); out.n0 = posts.length; await seen(p, 'visible'); await sleep(1500);
      await press(p, '__PICK__'); await sleep(3000);
      out.after = [posts.length, await box(p) === SECRET, await notice(p).count()];
    """.replace("__PICK__", pick))
    assert got["n0"] == 1 and got["posts"][0][0] == "ping", got
    if pick == "allow":
        assert got["after"][0] == 2 and got["after"][2] == 0 and _state(ids[0]) == ("answered", 1), got
    else:
        assert got["after"] == [1, True, 0] and _state(ids[0])[0] == "open", got


@pytest.mark.parametrize("shell", ["desk", "phone"])
def test_row_panel_with_the_real_gate(con, tmp_path, shell):  # noqa: F811
    """행 판(swipe.js `defer`)도 같다. 글로 답하는 결정이라 보낼 글이 있다."""
    iid, ids = _seed("자리 — 어느 서버로 붙을지 적는다")
    got = _run(tmp_path, con, iid, ids, _ROW + r"""
      const q = await open('/issues'), s = await list(q); await board(s);
      const field = s.locator(`${BOX} [name="d${D[0]}_text"]`).first();
      await field.evaluate((x, t) => { x.value = t; x.dispatchEvent(new Event('input', { bubbles: true })); }, SECRET); await sleep(400);
      await tapRow(s); await notice(s).waitFor(); await sleep(11000); out.mid = posts.length;
      /* 폰의 시트는 보낼 때 접힌다(되돌리기 뒤와 같다) — 다시 연 판에 글이 있다 */
      await press(s, 'edit'); await sleep(700); if (W === 'phone') await board(s);
      out.edit = [posts.length, await field.evaluate((x, t) => x.value === t, SECRET), (await look(s)).inert];
      await tapRow(s); await notice(s).waitFor(); await press(s, 'allow'); await until(1); await sleep(1500);
    """, shell)
    assert got["mid"] == 0 and got["edit"] == [0, True, False], got
    assert len(got["posts"]) == 1 and got["checks"] == 2 and _state(ids[0])[0] == "answered", got


_FIELD = r"""
      const put = (s, i, t) => s.locator(`${BOX} [name="d${D[i]}_text"]`).first().evaluate((x, t) => { x.value = t; x.dispatchEvent(new Event('input', { bubbles: true })); }, t);
      const val = (s, i) => s.locator(`${BOX} [name="d${D[i]}_text"]`).first().evaluate((x) => x.value);
      const toast = (s) => s.evaluate(() => { const t = document.querySelector('.nx-toast'); return t ? t.textContent : ''; });
      const recent = (s) => s.evaluate(() => JSON.parse(sessionStorage.getItem('dlg-recent') || '[]').map((x) => x.dids));
      const away = async (s) => { await seen(s, 'hidden'); await sleep(1500); await seen(s, 'visible'); await sleep(1500); };
"""
_FREE = "자리 — 어느 서버로 붙을지 적는다"


@pytest.mark.parametrize("pick", ["edit", "allow"])
@pytest.mark.parametrize("shell", ["desk", "phone"])
def test_row_panel_left_while_the_notice_is_up(con, tmp_path, shell, pick):  # noqa: F811
    """행 판의 답이 막혀 알림이 뜬 채 다른 앱에 갔다 왔다. 「고쳐 쓴다」면 글이 돌아오고 고친 답이 나가 저장된다. 「그대로」면 한 번 더 나가 저장된다."""
    iid, ids = _seed(_FREE)
    got = _run(tmp_path, con, iid, ids, (_ROW + _FIELD + r"""
      const q = await open('/issues'), s = await list(q); await board(s); await put(s, 0, SECRET); await sleep(400);
      await tapRow(s); await notice(s).waitFor(); await away(s); out.n0 = posts.length; out.said = await toast(s);
      await press(s, '__PICK__'); await sleep(1200); out.toast = await toast(s);
      if ('__PICK__' === 'edit') {
        out.recent = await recent(s); if (W === 'phone') await board(s);
        out.back = [posts.length, await val(s, 0) === SECRET, (await look(s)).off, (await look(s)).inert];
        await put(s, 0, '시연 서버로 붙는다'); await sleep(400); await tapRow(s); if (W !== 'phone') { await sleep(700); await tapRow(s); }
      }
      await until(2); await sleep(3500); out.last = [await recent(s)];
    """).replace("__PICK__", pick), shell)
    assert got["n0"] == 1 and got["posts"][0][0] == "ping" and "이미 보냈다" in got["said"], got
    assert "이미 보냈다" not in got["toast"], got
    if pick == "edit":
        assert got["back"] == [1, True, False, False] and got["recent"] == [], got
    assert len(got["posts"]) == 2 and _state(ids[0])[0] == "answered" and got["last"] == [[[ids[0]]]], got


@pytest.mark.parametrize("bad", [0, 1])
@pytest.mark.parametrize("shell", ["desk", "phone"])
def test_row_panel_left_with_two_requests_opens_only_the_refused_one(con, tmp_path, shell, bad):  # noqa: F811
    """답이 길어 요청 둘로 나뉘었고 하나만 막혔다. 떠났다 와서 「고쳐 쓴다」면 막힌 결정만 다시 열리고, 저장된 결정은 답한 채다."""
    iid, ids = _seed(_FREE, "창구 — 누구에게 물을지 적는다")
    got = _run(tmp_path, con, iid, ids, (_ROW + _FIELD + r"""
      const q = await open('/issues'), s = await list(q), B = __BAD__; await board(s);
      await put(s, B, SECRET + '\n' + 'x '.repeat(100)); await put(s, 1 - B, 'y '.repeat(29700)); await sleep(500);
      await tapRow(s); await notice(s).waitFor(); await away(s); await sleep(500); out.n0 = posts.map((x) => x[0]);
      await press(s, 'edit'); await sleep(1500); if (W === 'phone') await board(s);
      out.kept = (await val(s, B)).startsWith(SECRET); out.one = await s.locator(`${BOX} fieldset.dp-d`).count();
      await put(s, B, '고친 답'); await sleep(400); await tapRow(s); if (W !== 'phone') { await sleep(700); await tapRow(s); } await until(3); await sleep(1500); out.sent = sent();
    """).replace("__BAD__", str(bad)), shell)
    assert len(got["n0"]) == 2 and got["kept"], got
    assert got["sent"] == {str(ids[bad]): 2, str(ids[1 - bad]): 1}, got
    assert [_state(d)[0] for d in ids] == ["answered", "answered"], got


def test_undone_while_asking_shows_no_notice(con, tmp_path):  # noqa: F811
    """묻는 요청이 나가 있는 동안 되돌렸다 — 거둔 답의 알림이 뜨지 않는다(대화 카드, 행 판)."""
    iid, ids = _seed(_FREE)
    got = _run(tmp_path, con, iid, ids, _ROW + _FIELD + r"""
      await ctx.route('**/secret/check*', async (r) => { await sleep(1500); await r.continue(); });
      const p = await raw(); await write(p, SECRET); await sleep(700); await p.locator('#deccard [data-dc-go]').first().click(); await p.waitForSelector('.dc-out [data-dc-undo]');
      await undoLine(p); await sleep(2500); out.card = await notice(p).count(); await p.close();
      const q = await open('/issues'), s = await list(q); await board(s); await put(s, 0, SECRET); await sleep(400); await tapRow(s); await sleep(200);
      await s.evaluate(() => [...document.querySelectorAll('.nx-toast button')].find((x) => x.textContent === '되돌리기').click()); await sleep(2500); out.row = await notice(s).count();
    """)
    assert got["checks"] == 2 and got["card"] == got["row"] == 0 and got["posts"] == [], got
