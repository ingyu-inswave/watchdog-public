"""「여기서 묻기」의 쓰던 물음(이슈 #20683, `web/herask.js`) — 서버가 받았다고 할 때까지 기기에 남고, 받아지면 다시 안 선다.

판은 진짜 콘솔의 문서 화면에서 열고 `/here/*` 의 답만 시험이 준다. 판의 움직임은 `tests/live/herask.mjs` 가 본다."""
from test_decpanel_js import needs_browser
from test_keep_js import _drive, token  # noqa: F401 — 브라우저 하네스와 콘솔 토큰

pytestmark = needs_browser

_JS = r"""
  const DOC = '/docs/console/icons.md', Q = '.ask-f input', turn = (q, o) => ({ kind: 'ask', q, m: '', h: '', x: '', w: '', none: false, state: 'run', src: [], ...o });
  const lines = (...l) => l.map((x) => JSON.stringify(x)).join('\n') + '\n';
  const READ = { name: '이 문서', here: '이 문서', part: false, items: [], missing: false }, wait = (ms) => new Promise((r) => setTimeout(r, ms));
  /* 가짜 서버 — 물음은 `S.asks` 에 쌓인다. `S.mode` 는 ask 의 답 꼴이고, 손에 든 답은 `S.go()` 가 보낸다. `S.has` 는 서버가 받은 표다 */
  const S = { mode: 'ok', asks: [], has: {}, held: [] };
  const begin = (n, q) => ({ t: 'begin', id: n, root: 7, turn: turn(q), read: READ, wait: 70000 }), end = [{ t: 'text', k: 'm', s: '답이다' }, { t: 'end', state: 'done', src: [], at: '2026-12-25T10:00:00' }];
  const LOGIN = { status: 200, contentType: 'text/html', body: '<h1>로그인</h1>' };
  const serve = async (ctx) => { await ctx.route('**/here/**', async (r) => { const u = new URL(r.request().url()), nd = (body) => r.fulfill({ status: 200, contentType: 'application/x-ndjson', body }).catch(() => {});
    if (/\/here\/list/.test(u.pathname)) return r.fulfill({ json: { here: '이 문서', mine: [], other: [] } });
    if (/\/here\/ask$/.test(u.pathname)) { const b = r.request().postDataJSON(), n = S.asks.push(b.q || b.quote), q = b.q || '뜻';
      if (S.mode === 'cap') return nd(lines({ t: 'fail', why: 'cap', text: '하루 몫을 다 썼다' }));
      if (S.mode === 'login') return r.fulfill(LOGIN);
      if (S.mode === 'hold') { await new Promise((go) => S.held.push(go)); if (S.mode === 'dead') return r.abort().catch(() => {}); if (S.mode === 'cut') return nd(lines({ t: 'fail', why: 'error', text: '못 물었다' })); }
      S.has[b.rid] = n; return nd(lines(begin(n, q), ...(S.mode === 'half' ? [] : end))); }
    const ref = u.pathname.split('/')[2], n = S.has[ref] || +ref;
    if (S.mode === 'half') { await new Promise((go) => S.held.push(go)); }
    if (!n) return nd(lines({ t: 'fail', why: 'gone', text: '물음이 콘솔에 닿지 않았다' }));
    return nd(lines({ t: 'thread', root: 7, quote: '', read: READ, old: false, turns: [turn('앞 물음', { id: n, m: '답이다', state: 'done' })], from: '', url: '', at: '2026-12-25T10:00:00' })); }); };
  const go = () => S.held.splice(0).forEach((f) => f());
  const show = async (p) => { await p.goto(BASE + DOC); await p.waitForFunction(() => window.wdHere); await p.evaluate(() => window.wdHere.home()); await p.waitForSelector(Q); await wait(500); };
  const fresh = async () => { S.mode = 'ok'; go(); Object.assign(S, { asks: [], has: {} }); const c = await b.newContext(DESK); await serve(c); const p = await tab(c, DOC); await show(p); return p; };
  const store = (p) => p.evaluate(() => window.wdKeep.names('ask-').map((n) => { const v = window.wdKeep.get(n).v; return v && v.q || v; }).sort());
  const ask = async (p, t) => { await p.fill(Q, t); await p.press(Q, 'Enter'); await wait(150); };
"""


def _run(tmp_path, js):
    return _drive(tmp_path, _JS + js)


def test_a_question_stays_until_the_server_says_it_has_it(token, tmp_path):  # noqa: F811
    """아직 답이 없으면 기기에 있고 받았다는 줄이 오면 없다. 거절(하루 몫)과 로그인 화면이면 남아, 새로 열면 칸에 다시 선다."""
    got = _run(tmp_path, r"""
      let p = await fresh(); S.mode = 'hold'; await ask(p, '이게 뭔가?'); out.wait = await store(p); S.mode = 'ok'; go(); await p.waitForFunction(() => !window.wdKeep.names('ask-').length); out.took = await store(p);
      await show(p); out.after = await p.inputValue(Q);
      for (const m of ['cap', 'login']) { p = await fresh(); S.mode = m; await ask(p, '못 간 물음은?'); await wait(300); const kept = await store(p); S.mode = 'ok'; await show(p); out[m] = [kept, await p.inputValue(Q)];
        await p.press(Q, 'Enter'); await p.waitForFunction(() => !window.wdKeep.names('ask-').length); await show(p); out[m].push(await p.inputValue(Q), S.asks); }
    """)
    assert got["wait"] == ["이게 뭔가?"] and got["took"] == [] and got["after"] == ""
    for m in ("cap", "login"):
        kept, back, again, asks = got[m]
        assert kept == ["못 간 물음은?"] and back == "못 간 물음은?" and again == "" and asks == ["못 간 물음은?"] * 2, (m, got[m])


def test_leaving_before_the_answer_asks_the_server_what_it_got(token, tmp_path):  # noqa: F811
    """받았다는 줄이 오기 전에 화면을 떠났다 — 서버가 그 물음을 받았으면 다시 안 서고, 못 받았으면 선다."""
    got = _run(tmp_path, r"""
      for (const got of [true, false]) { const p = await fresh(); S.mode = 'hold'; await ask(p, '떠나며 물은 것은?'); const rid = (await p.evaluate(() => window.wdKeep.names('ask-sent:')))[0].slice(9);
        S.mode = 'dead'; go(); await wait(50); S.mode = 'ok'; if (got) S.has[rid] = 1; await show(p); out[got] = [await p.inputValue(Q), await store(p)]; }
    """)
    assert got["true"] == ["", []] and got["false"][0] == "떠나며 물은 것은?" and got["false"][1] == ["떠나며 물은 것은?"]


def test_a_queued_question_stays_until_its_own_turn_and_newer_typing_wins(token, tmp_path):  # noqa: F811
    """앞 답이 도는 동안 줄 선 물음은 제 차례에 받아질 때까지 남는다. 그새 친 글은 따로 남고 덮이지 않는다. 앞 답이 못 왔으면 줄 선 물음은 칸으로
    돌아오되 친 글이 있으면 그 글을 두고 줄에 남는다."""
    got = _run(tmp_path, r"""
      let p = await fresh(); S.mode = 'half'; await ask(p, '첫 물음은?'); await wait(300);
      await ask(p, '둘째 물음은?'); out.queued = await store(p); await p.fill(Q, '셋째를 치는 중'); out.typed = await store(p);
      S.mode = 'ok'; go(); await p.waitForFunction(() => window.wdKeep.names('ask-').length === 1, null, { timeout: 15000 }); await wait(300);
      out.done = [S.asks, await store(p), await p.inputValue(Q)]; await show(p); out.home = await p.inputValue(Q);

      p = await fresh(); S.mode = 'hold'; await ask(p, '첫 물음은?'); await ask(p, '둘째 물음은?'); out.two = await store(p); await p.fill(Q, '셋째를 치는 중');
      S.held.splice(0); S.mode = 'ok'; out.three = await store(p); await show(p); out.first = await p.inputValue(Q);

      /* 앞 물음이 졌다 — 친 글이 없으면 줄 선 물음이 칸 몫이 되고, 있으면 줄에 남았다가 다시 물은 답 뒤에 묻는다 */
      for (const typed of ['', '셋째를 치는 중']) { p = await fresh(); S.mode = 'hold'; await ask(p, '첫 물음은?'); await ask(p, '둘째 물음은?'); if (typed) await p.fill(Q, typed); S.mode = 'cut'; go();
        await p.waitForSelector('[data-a=again]'); S.mode = 'ok'; const kept = await store(p); await p.click('[data-a=again]'); await wait(1200); out['cut' + (typed && 1)] = [kept, S.asks, await store(p), await p.inputValue(Q)]; }
    """)
    assert got["queued"] == ["둘째 물음은?"] and got["typed"] == ["둘째 물음은?", "셋째를 치는 중"]
    assert got["done"] == [["첫 물음은?", "둘째 물음은?"], ["셋째를 치는 중"], "셋째를 치는 중"] and got["home"] == ""
    assert got["two"] == ["둘째 물음은?", "첫 물음은?"] and got["three"] == ["둘째 물음은?", "셋째를 치는 중", "첫 물음은?"] and got["first"] == "셋째를 치는 중"
    assert got["cut"] == [["둘째 물음은?", "첫 물음은?"], ["첫 물음은?"] * 2, ["둘째 물음은?"], "둘째 물음은?"]
    assert got["cut1"] == [["둘째 물음은?", "셋째를 치는 중", "첫 물음은?"], ["첫 물음은?", "첫 물음은?", "둘째 물음은?"], ["셋째를 치는 중"], "셋째를 치는 중"]


def test_another_window_does_not_keep_a_question_that_went_through(token, tmp_path):  # noqa: F811
    """한 창이 보내는 동안 다른 창을 열면 아직 안 받아진 물음이 칸에 서지만, 받아지는 대로 그 칸도 비워진다. 그 창에서 고친 글은 남는다."""
    got = _run(tmp_path, r"""
      for (const edit of [false, true]) { const p = await fresh(); S.mode = 'hold'; await ask(p, '두 창에 걸친 물음은?'); const q = await tab(p.context(), DOC); await show(q); const seen = await q.inputValue(Q);
        if (edit) await q.fill(Q, '고친 물음은?'); S.mode = 'ok'; go(); await wait(1000); out[edit] = [seen, await q.inputValue(Q), await store(q)]; }
    """)
    assert got["false"] == ["두 창에 걸친 물음은?", "", []] and got["true"] == ["두 창에 걸친 물음은?", "고친 물음은?", ["고친 물음은?"]]
