"""새 이슈 창의 쓰던 글이 이 기기에 남는다(이슈 #20683, `web/newdraft.js` · `web/newissue.js`).

폰 앱은 창을 바꾸면 탭 저장소를 잃는다. 같은 초안을 두 창이 볼 때의 규칙은 셋이다 — 사람이 손댄 창은 다른 창을 따르지 않는다, 손대지 않은 창은
따른다, 담은 창은 보낸 글과 같은 초안만 지운다. 파일은 저장하지 않고 수만 글과 함께 남긴다."""
import json

import pytest

import desk
import ui
from test_decpanel_js import needs_browser
from test_keep_js import _drive, token  # noqa: F401 — 픽스처

_PRE = r"""
const NT = '.secwin form.ni textarea[name=text]';
const up = async (p) => { await p.waitForFunction(() => window.wdSecWin && window.wdSecWin.newIssue);
  await p.evaluate(() => window.wdSecWin.newIssue({ how: 'key' })); await p.waitForSelector(NT); await p.waitForTimeout(150); return p; };
const win = async (ctx, path = '/issues') => up(await tab(ctx, path));
const text = (p) => p.inputValue(NT);
const put = async (p, t) => { await p.focus(NT); await p.keyboard.press('Control+End'); await p.keyboard.type(t); await p.waitForTimeout(150); };
const held = (p, k = 'wd-new-draft') => p.evaluate((k) => { const v = localStorage.getItem('wd.draft::' + k); return v && JSON.parse(v).v; }, k);
const attach = async (p, ...names) => { await p.setInputFiles('.secwin [data-ni-pick]', names.map((name) => ({ name, mimeType: 'text/plain', buffer: Buffer.from('x') }))); await p.waitForTimeout(100); };
const lost = (p) => p.evaluate(() => { const e = document.querySelector('.secwin [data-ni-lost]'); return e.hidden ? '' : e.textContent; });
const save = async (p) => { await p.click('.secwin [data-ni-act=save]'); await p.waitForSelector('.niw-toast'); await p.waitForTimeout(200); };
"""


@needs_browser
def test_a_replaced_window_gets_text_attachment_count_and_screen_back(token, tmp_path):
    got = _drive(tmp_path, _PRE + r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), p = await win(ctx, '/inbox');
        await put(p, '창이 바뀌어도 남을 글'); await attach(p, 'a.txt', 'b.txt'); await p.close();
        const q = await win(ctx, '/batch');
        out[k] = [await text(q), await lost(q), await q.textContent('.secwin [data-ni-where-line]')];
        await put(q, ' 더'); out[k].push(await lost(q));
      }
    """)
    for k in ("desk", "phone"):
        t, n, where, later = got[k]
        assert t == "창이 바뀌어도 남을 글" and n == later == "앞서 넣었던 첨부 2개는 다시 넣는다", (k, got[k])
        assert "/inbox" in where, (k, where)          # 글을 쓰기 시작한 화면이 글과 함께 온다


@needs_browser
def test_old_tab_draft_moves_once_and_14_days_is_the_limit(token, tmp_path):
    got = _drive(tmp_path, _PRE + r"""
      const ctx = await b.newContext(DESK), p = await tab(ctx, '/issues');
      await p.evaluate(() => { sessionStorage.setItem('wd-new-draft', '탭에 있던 글'); sessionStorage.setItem('wd-new-files', '1'); });
      await up(p); out.old = [await text(p), await lost(p), await held(p), await p.evaluate(() => Object.keys(sessionStorage).filter((k) => /^wd-new-(draft|files)/.test(k)))];
      await save(p); await up(p); out.after = [await text(p), await held(p)];
      await p.evaluate(() => localStorage.setItem('wd.draft::wd-new-draft', JSON.stringify({ v: '묵은 글', at: Date.now() - 15 * 86400000 })));
      out.stale = await text(await win(ctx));
      /* 이 기기에 다른 창의 초안이 이미 있으면 탭의 옛 글이 덮지 않고, 그 초안을 담은 뒤에 선다 */
      const c2 = await b.newContext(DESK), q = await tab(c2, '/issues');
      await q.evaluate(() => { sessionStorage.setItem('wd-new-draft', '이 탭의 옛 글'); window.wdKeep.set('wd-new-draft', '다른 창의 글'); });
      await up(q); out.both = [await text(q)]; await save(q); await up(q); out.both.push(await text(q));
    """)
    assert got["old"] == ["탭에 있던 글", "앞서 넣었던 첨부 1개는 다시 넣는다", "탭에 있던 글", []]
    assert got["after"] == ["", None] and got["stale"] == "" and got["both"] == ["다른 창의 글", "이 탭의 옛 글"]


@needs_browser
def test_a_touched_window_never_follows_and_an_untouched_one_does(token, tmp_path):
    got = _drive(tmp_path, _PRE + r"""
      const ctx = await b.newContext(DESK), a = await win(ctx), c = await win(ctx), d = await win(ctx);
      await put(a, '가'); out.empty = [await text(c), await text(d)];
      await put(c, '나'); out.two = [await text(a), await text(c), await text(d), await held(a)];
      await put(a, '다'); out.back = [await text(a), await text(c), await text(d), await held(a)];
      /* 손댄 창이 제 글을 비워도 다른 창이 적어 둔 초안은 남는다 */
      await c.fill(NT, ''); await c.waitForTimeout(150); out.wiped = [await text(a), await held(a)];
      /* 파일을 든 창은 글을 갈지 않는다 */
      await attach(d, 'x.txt'); await put(a, '라'); out.files = [await text(d), await held(a), await held(a, 'wd-new-files')];
    """)
    assert got["empty"] == ["가", "가"]
    assert got["two"] == ["가", "가나", "가나", "가나"]
    assert got["back"] == ["가다", "가나", "가다", "가다"]
    assert got["wiped"] == ["가다", "가다"]
    assert got["files"] == ["가다", "가다라", None]


@needs_browser
def test_a_successful_create_removes_only_the_text_it_sent(token, tmp_path):
    got = _drive(tmp_path, _PRE + r"""
      const ctx = await b.newContext(DESK), a = await win(ctx), c = await win(ctx);
      await put(a, '하나'); await attach(a, 'a.txt'); await save(a);
      out.same = [await held(a), await held(a, 'wd-new-files'), await held(a, 'wd-new-where'), await text(c)];
      /* 두 창이 다른 것을 쓴다 — 뒤에 쓴 쪽의 초안은 앞 창이 담아도 남는다 */
      await up(a); await put(a, '둘'); await put(c, '셋'); await save(a); out.other = [await held(c), await text(c)];
      /* 앞서 쓴 쪽의 글은 저장소에서 밀려났어도, 뒤에 쓴 창이 담고 나면 다시 적힌다 */
      const c2 = await b.newContext(DESK), e = await win(c2, '/inbox'), f = await win(c2, '/inbox');
      await f.fill(NT, '전혀'); await f.fill(NT, ''); await put(e, '먼저 쓴 글'); await f.fill(NT, '전혀 다른 글'); await save(f); out.back = [await held(e), await text(e)];
      /* 뒤에 쓴 창이 앞 창의 글을 받아 이어 쓰고 담았으면, 앞 창에 남은 앞부분은 다시 적히지 않는다 */
      const c3 = await b.newContext(DESK), g = await win(c3, '/inbox'), h = await win(c3, '/inbox');      /* 「보던 화면」이 있는 화면 — 담으면 딸린 열쇠도 함께 지워진다 */
      await put(g, '이어서'); await put(h, ' 쓴 글'); await save(h); out.grown = [await held(g), await text(g)];
      /* 파일을 붙이고 빼는 것으로도 다시 적히지 않는다 — 사람이 다시 칠 때까지 */
      await attach(g, 'a.txt'); out.grown.push(await held(g)); await g.click('.secwin [data-ni-rm]'); out.grown.push(await held(g)); await put(g, '!'); out.grown.push(await held(g));
      /* 가운데를 고쳐 담았으면 이어받은 것인지 딴 글인지 모른다 — 남긴다 */
      const c4 = await b.newContext(DESK), i = await win(c4, '/inbox'), j = await win(c4, '/inbox');
      await put(i, '첫 줄 오타'); await j.fill(NT, '첫째 줄 고침'); await j.waitForTimeout(150); await put(j, ' 더'); await save(j); out.fixed = [await held(i), await text(i)];
      /* 앞 창의 글을 다 지우고 딴 글을 담았다 — 앞 창을 닫아도 그 글이 남아 있다. 파일만 붙인 창의 글도 같다 */
      for (const only of [false, true]) {
        const c5 = await b.newContext(DESK); let k = await win(c5, '/inbox'); await put(k, '안 보낸 글');
        if (only) { await k.close(); k = await win(c5, '/inbox'); await attach(k, 'a.txt'); }
        const l = await win(c5, '/inbox'); await l.fill(NT, ''); await l.waitForTimeout(150); await put(l, '딴 글'); await save(l); await k.close();
        out['unsent' + only] = await text(await win(c5, '/inbox'));
      }
    """)
    assert got["same"] == [None, None, None, ""]
    assert got["other"] == ["둘셋", "둘셋"]
    assert got["back"] == ["먼저 쓴 글", "먼저 쓴 글"]
    assert got["grown"] == [None, "이어서", None, None, "이어서!"]
    assert got["fixed"] == ["첫 줄 오타", "첫 줄 오타"]
    assert got["unsentfalse"] == got["unsenttrue"] == "안 보낸 글"


@needs_browser
def test_pressing_save_does_not_push_out_what_another_window_wrote_later(token, tmp_path):
    """보내기를 누른 것과 파일을 넣은 것은 새 글이 아니다 — 저쪽 창이 닫혀 있으면 그 글을 다시 적을 곳이 없다."""
    got = _drive(tmp_path, _PRE + r"""
      const ctx = await b.newContext(DESK), a = await win(ctx), c = await win(ctx);
      await put(a, '앞 창의 글'); await c.fill(NT, '나중에 쓴 글'); await c.waitForTimeout(150); await c.close();
      await attach(a, 'a.txt'); out.file = [await held(a), await held(a, 'wd-new-files')];
      await save(a); out.sent = await held(a); out.next = await text(await win(ctx));
    """)
    assert got == {"file": ["나중에 쓴 글", None], "sent": "나중에 쓴 글", "next": "나중에 쓴 글"}


@needs_browser
def test_a_closed_window_does_not_bring_back_what_another_window_sent(token, tmp_path):
    got = _drive(tmp_path, _PRE + r"""
      const shut = async (p) => { await p.focus(NT); await p.keyboard.press('Escape'); await p.waitForFunction(() => !window.wdSecWin.isNewOpen()); };
      const ctx = await b.newContext(DESK), a = await win(ctx); await put(a, '한 번만 담을 글'); await shut(a);
      const c = await win(ctx); out.other = await text(c); await save(c); await up(a); out.again = await text(a);
      /* 다른 창이 닫아 둔 글을 이어 쓰면 따라가고, 담기면 함께 빈다 */
      await put(a, '닫아 둔 글'); await shut(a); await up(c); await put(c, ' 고침'); await save(c); await up(a); out.kept = [await text(a), await held(a)];
    """)
    assert got == {"other": "한 번만 담을 글", "again": "", "kept": ["", None]}


_HOLD = r"""
const marks = (p) => p.evaluate(() => { const m = document.querySelector('.secwin .ni-marks'); return m.hidden ? '' : m.textContent; });
/* 보내기를 붙잡아 둔다 — go('continue') 로 보내거나 go('abort') 로 끊는다 */
const hold = async (p) => { let go; await p.route('**/issues/new', async (r) => { if (r.request().method() !== 'POST') return r.fallback();
  const how = await new Promise((x) => { go = x; }); return r[how](); }); return (how) => go(how); };
const press = async (p) => { await p.click('.secwin [data-ni-act=save]'); await p.waitForTimeout(200); };
"""


@needs_browser
def test_the_text_is_locked_while_sending_and_other_windows_say_so(token, tmp_path):
    got = _drive(tmp_path, _PRE + _HOLD + r"""
      const ctx = await b.newContext(DESK), a = await win(ctx), c = await win(ctx), go = await hold(a);
      await put(a, '보낸 글'); await press(a);
      out.other = await marks(c); out.own = await marks(a);
      await a.evaluate((s) => document.querySelector(s).focus(), NT); await a.keyboard.type('덧붙임'); out.locked = await text(a);
      await a.evaluate(() => window.wdSecWin.newIssue({ how: 'key', text: '옮긴 물음' })); await a.waitForTimeout(300); out.during = await text(a);
      go('continue'); await a.waitForSelector('.niw-toast'); await a.waitForTimeout(200);
      out.after = [await marks(c), await held(a), await held(a, 'wd-new-sending')]; await up(a); out.shown = await text(a);
      /* 보내던 문서가 떠났다 — 옮겨 온 물음은 보낸 글에 붙지 않고, 그 글을 담은 뒤에 선다 */
      const c2 = await b.newContext(DESK), e = await win(c2); await hold(e); await put(e, '먼저 보낸 글'); await press(e);
      await e.evaluate(() => window.wdSecWin.newIssue({ how: 'key', text: '따로 설 물음' })); await e.waitForTimeout(300); await e.goto(BASE + '/inbox');
      const f = await win(c2); out.apart = [await text(f), await marks(f)]; await save(f); await up(f); out.apart.push(await text(f), await marks(f));
      /* 서버가 거절하면 다시 고칠 수 있다. 그사이 옮겨 온 물음이 까닭을 지우지 않는다 */
      const d = await win(await b.newContext(DESK));
      await d.route('**/issues/new', (r) => r.request().method() === 'POST' ? r.fulfill({ status: 400, json: { ok: false, why: '안 된다' } }) : r.fallback());
      await put(d, '거절될 글'); await press(d); await put(d, ' 고침'); out.refused = [await text(d), await held(d), await marks(d)];
      const g = await win(await b.newContext(DESK)); let no; await g.route('**/issues/new', async (r) => { if (r.request().method() !== 'POST') return r.fallback();
        await new Promise((x) => { no = x; }); return r.fulfill({ status: 400, json: { ok: false, why: '안 된다' } }); });
      await put(g, '거절'); await press(g); await g.evaluate(() => window.wdSecWin.newIssue({ how: 'key', text: '물음' })); await g.waitForTimeout(300); no(); await g.waitForTimeout(300);
      out.why = [await text(g), await g.textContent('.secwin [data-ni-alert]')];
    """)
    assert "다른 창에서 「보낸 글」을 담는 중이다" in got["other"] and "모른다" not in got["other"] and got["own"] == ""
    assert got["locked"] == got["during"] == "보낸 글"
    assert got["after"] == ["", "\n\n옮긴 물음", None] and got["shown"] == "\n\n옮긴 물음"
    assert got["refused"] == ["거절될 글 고침", "거절될 글 고침", ""]
    assert got["apart"][0] == "먼저 보낸 글" and "옮겨 온 글이 기다린다" in got["apart"][1]
    assert got["apart"][2] == "\n\n따로 설 물음" and "기다린다" not in got["apart"][3]
    assert got["why"][0] == "거절\n\n물음" and "안 된다" in got["why"][1]


@needs_browser
def test_a_moved_text_waits_while_another_window_has_a_draft(token, tmp_path):
    """옮겨 온 글은 저장된 초안이 없을 때만 새 초안이 된다 — 보내던 창이 들고 있든(`later`) 기기에서 기다리든(`wd-new-moved`) 같다."""
    got = _drive(tmp_path, _PRE + _HOLD + r"""
      const KM = 'wd-new-moved', end = async (c, k) => { out[k] = [await held(c), await held(c, KM)]; await save(c); await up(c); out[k].push(await text(c), await held(c, KM)); };
      const c1 = await b.newContext(DESK), a = await win(c1), c = await win(c1), go = await hold(a);
      await put(a, '보낸 글'); await press(a); await a.evaluate(() => window.wdSecWin.newIssue({ how: 'key', text: '물음' })); await a.waitForTimeout(200);
      await c.fill(NT, '다른 창의 초안'); await c.waitForTimeout(150); go('continue'); await a.waitForSelector('.niw-toast'); await a.waitForTimeout(200); await end(c, 'live');
      const c2 = await b.newContext(DESK), d = await win(c2), e = await win(c2);
      await d.evaluate((k) => window.wdKeep.set(k, '\n\n물음'), KM); await put(d, '먼저'); await e.fill(NT, '다른 창의 초안'); await e.waitForTimeout(150); await save(d); await end(e, 'kept');
    """)
    assert got["live"] == ["다른 창의 초안", "물음", "\n\n물음", None]
    assert got["kept"][0] == "다른 창의 초안" and got["kept"][1] and got["kept"][2].strip() == "물음" and got["kept"][3] is None


@needs_browser
def test_a_moved_text_does_not_overwrite_another_windows_draft(token, tmp_path):
    """손댄 창에 「여기서 묻기」가 바로 넣을 때도 같다 — 다른 창이 고친 초안을 밀어내지 않고 기기에서 기다린다."""
    got = _drive(tmp_path, _PRE + r"""
      const ctx = await b.newContext(DESK), a = await win(ctx, '/inbox'); await put(a, '앞 창의 글');
      const c = await win(ctx); await c.fill(NT, 'C 만의 안 보낸 글'); await c.waitForTimeout(150);
      const ask = (p) => p.evaluate(() => window.wdSecWin.newIssue({ how: 'ask', text: '코드 물음' }));
      await ask(a); await a.waitForTimeout(400); out.both = [await held(a), await held(a, 'wd-new-moved'), await text(a)];
      await a.close(); await c.close(); const d = await win(ctx); out.back = await text(d);
      /* 제 초안이면 종전대로 그 뒤에 잇는다 */
      await ask(d); await d.waitForTimeout(400); out.mine = await held(d);
    """)
    assert got["both"] == ["C 만의 안 보낸 글", "코드 물음", "앞 창의 글"]
    assert got["back"] == "C 만의 안 보낸 글" and got["mine"] == "C 만의 안 보낸 글\n\n코드 물음"


@needs_browser
def test_an_unanswered_send_says_so_until_an_answer_or_the_x(token, tmp_path):
    """답을 못 들었다 — 글이 14일 남으니 「담겼는지 모른다」도 같이 남아야 같은 것을 또 담지 않는다."""
    got = _drive(tmp_path, _PRE + _HOLD + r"""
      const WHY = '담겼는지 모른다', has = async (p) => (await marks(p)).includes(WHY);
      const age = (p, ms) => p.evaluate((ms) => { const K = window.wdKeep, l = JSON.parse(K.get('wd-new-sending').v); l.forEach((o) => { o.at -= ms; if (o.up) o.up -= ms; }); K.set('wd-new-sending', JSON.stringify(l)); }, ms);
      const ctx = await b.newContext(DESK), a = await win(ctx), go = await hold(a), c = await win(ctx);
      await put(a, '끊긴 글'); await press(a); go('abort'); await a.waitForSelector('.secwin [data-ni-act=resend]');
      out.net = [await has(c), await has(a)]; await a.close();
      const d = await win(ctx); out.back = [await text(d), await has(d)];
      await age(d, 13 * 86400000); const e = await win(ctx); out.old = await has(e);
      await age(d, 2 * 86400000); out.gone = await has(await win(ctx));
      await age(d, -15 * 86400000);
      /* 다시 보내 답을 받으면 걷힌다 */
      await save(d); out.answered = [await has(c), await held(d, 'wd-new-sending')];
      /* 같은 창이 다른 이슈를 담아도 앞의 것은 여전히 모른다 */
      const c4 = await b.newContext(DESK), j = await win(c4); const cut = await hold(j);
      await put(j, '첫 이슈'); await press(j); cut('abort'); await j.waitForSelector('.secwin [data-ni-act=resend]'); await j.focus(NT); await j.keyboard.press('Escape'); await up(j);
      await j.fill(NT, '둘째 이슈'); await press(j); cut('continue'); await j.waitForSelector('.niw-toast'); await j.waitForTimeout(200); await up(j); out.first = await marks(j);
      /* ✕ — 그 줄만 */
      await c.evaluate(() => window.wdKeep.set('wd-new-sending', JSON.stringify([{ at: Date.now() - 9000, title: '하나', up: 0 }, { at: Date.now() - 8000, title: '둘', up: 0 }])));
      const f = await win(ctx); await f.click('.secwin [data-ni-unsure-x]'); out.x = await marks(f); await f.click('.secwin [data-ni-unsure-x]'); out.none = [await marks(f), await held(f, 'wd-new-sending')];
      /* 보내던 문서가 떠나면 곧바로, 말없이 죽었으면 소식이 끊긴 뒤에 모른다고 한다 */
      const c2 = await b.newContext(DESK), g = await win(c2), h = await win(c2); await hold(g);
      await put(g, '떠난 글'); await press(g); out.live = await has(h); await g.goto(BASE + '/inbox'); await h.waitForTimeout(200); out.left = await has(h);
      const c3 = await b.newContext(DESK), i = await tab(c3, '/issues'); await i.evaluate(() => window.wdKeep.set('wd-new-sending', JSON.stringify([{ at: Date.now() - 100000, title: '죽은 창', up: Date.now() - 95000 }])));
      out.dead = await has(await up(i));
    """)
    assert got["net"] == [True, False]          # 보낸 창은 바닥 알림이 같은 말을 한다
    assert got["back"] == ["끊긴 글", True] and got["old"] is True and got["gone"] is False
    assert got["answered"] == [False, None]
    assert "「첫 이슈」이 담겼는지 모른다" in got["first"] and "「둘째 이슈」이 담겼는지" not in got["first"]
    assert "하나" not in got["x"] and "둘" in got["x"] and got["none"] == ["", None]
    assert [got["live"], got["left"], got["dead"]] == [False, True, True]


@needs_browser
@pytest.mark.parametrize("mode", ["tabs", "single"])
def test_the_desktop_shell_window_keeps_it_too(token, tmp_path, mode):
    ui.set_desk_window(mode)
    desk.PLAIN = False                 # conftest 가 시험이 끝나면 되돌린다
    got = _drive(tmp_path, _PRE + r"""
      const ctx = await b.newContext(DESK), p = await win(ctx);
      await put(p, '셸에서 쓴 글'); await p.close();
      const q = await win(ctx); out.shell = [await q.evaluate(() => document.body.className), await text(q)];
    """)
    assert got["shell"][0].startswith("desk") and got["shell"][1] == "셸에서 쓴 글"


def test_every_document_that_can_open_the_window_has_the_store():
    """셸 번들이 없는 문서 둘(데스크톱 셸, 「어디에 넣을까」)도 기기 저장소와 열쇠를 든다 — 하나라도 빠지면 그 창의 글만 탭에 남는다."""
    import share_page
    for html, first in ((desk.render_shell("/issues"), ui.SECWIN_JS_URL), (share_page.render_page("t"), ui.SHARE_JS_URL)):
        assert ui.KEEP_JS_URL in html and html.index(ui.KEEP_JS_URL) < html.index(first)
    assert ui.KEEP_JS in ui.SHELL_JS_PARTS and ui.NEWDRAFT_JS in ui.NEWISSUE_URL_PART
    for name in ("newissue.js", "herask.js", "share.js"):
        assert "'wd-new-draft" not in ui._web(name), name      # 열쇠는 web/newdraft.js 한 곳에만 있다


_NODE = """
var ls = %s, ss = %s;
function box(o){ return {getItem: function(k){ return k in o ? o[k] : null; }, setItem: function(k, v){ o[k] = String(v); }, removeItem: function(k){ delete o[k]; }}; }
var window = {sessionStorage: box(ss)};
if (ls) window.wdKeep = {get: function(k){ return k in ls ? {v: ls[k], at: 1} : null; }, set: function(k, v){ if (v.length > 20) return false; ls[k] = v; return true; }, del: function(k){ delete ls[k]; }};
(new Function('window', %s))(window);
var N = window.wdNewDraft;
console.log(JSON.stringify((function(){ %s })()));
"""


def _node(ls, ss, body):
    from test_newissue_win_js import _run
    return _run(_NODE % (json.dumps(ls), json.dumps(ss), json.dumps(ui.NEWDRAFT_JS), body))


def test_store_falls_back_to_the_tab_when_the_device_refuses():
    """너무 길어 기기가 못 받는 글은 탭에 둔다 — 기기에 남은 옛 글이 이기지 않는다. 다시 짧아지면 기기로 간다."""
    long = "가" * 30
    assert _node({"k": "옛 글"}, {}, f"N.set('k', '{long}'); var a = [N.get('k'), ls.k || null, ss.k]; N.set('k', '짧다'); return [a, N.get('k'), ls.k, ss.k || null];") \
        == [["가" * 30, None, "가" * 30], "짧다", "짧다", None]
    assert _node(None, {}, "N.set('k', '글'); var a = N.get('k'); N.set('k', ''); return [a, N.get('k'), Object.keys(ss)];") == ["글", None, []]


def test_text_from_another_screen_goes_after_the_draft():
    assert _node({}, {}, "N.add('물음'); N.add('또'); return N.get(N.TEXT);") == "\n\n물음\n\n또"
    assert _node({"wd-new-draft": "쓰던 글\n"}, {}, "N.add('물음'); return N.get(N.TEXT);") == "쓰던 글\n\n물음"


@needs_browser
def test_a_question_moved_without_the_window_lands_after_the_draft(token, tmp_path):
    """「여기서 묻기」에서 새 이슈로 옮기기 — 창 틀이 없는 문서는 초안에 적고 이슈 화면으로 간다. 쓰던 글을 덮지 않는다."""
    got = _drive(tmp_path, _PRE + r"""
      const ctx = await b.newContext(DESK), p = await tab(ctx, '/issues');
      await p.evaluate(() => { window.wdKeep.set('wd-new-draft', '쓰던 제목'); window.wdNewDraft.add('옮긴 물음'); });
      out.text = await text(await win(ctx));
    """)
    assert got["text"] == "쓰던 제목\n\n옮긴 물음"


@needs_browser
def test_the_share_document_shares_the_same_draft(token, tmp_path):
    """「어디에 넣을까」(`/app/share`) 위에 뜬 창도 같은 초안을 읽고 적는다."""
    got = _drive(tmp_path, _PRE + r"""
      const ctx = await b.newContext(PHONE), p = await win(ctx, '/app/share');
      await put(p, '공유 화면에서 쓴 글'); await p.close();
      out.next = await text(await win(ctx));
    """)
    assert got["next"] == "공유 화면에서 쓴 글"


@needs_browser
@pytest.mark.parametrize("base", ["", "/console"])
def test_a_question_moved_from_a_report_reaches_the_new_issue_draft(token, tmp_path, monkeypatch, base):
    """결과 리포트 열람은 셸도 창 틀도 없는 문서다 — 여기서 묻기의 「새 이슈로」는 늘 초안에 적고 떠난다. 진짜 조각(`mark_float`·`ask_float`)이
    콘솔 화면과 같은 열쇠에 적어야 한다."""
    import config
    monkeypatch.setattr(config, "BASE_PATH", base)
    html = "<!doctype html><meta charset=utf-8><body><p>리포트</p>" + ui.mark_float("n") + ui.ask_float("n", "r") + "</body>"
    got = _drive(tmp_path, f"const HTML = {json.dumps(html)}, NAME = {json.dumps('wd.draft:' + base + ':wd-new-draft')};" + r"""
      const p = await (await b.newContext(DESK)).newPage();
      await p.route('**/report-doc', (r) => r.fulfill({ contentType: 'text/html', headers: { 'Content-Security-Policy': "script-src 'nonce-n'" }, body: HTML }));
      await p.goto(BASE + '/report-doc');
      out.moved = await p.evaluate((n) => { window.wdNewDraft.add('옮긴 물음'); return JSON.parse(localStorage.getItem(n)).v; }, NAME);
    """)
    assert got["moved"] == "\n\n옮긴 물음"


@needs_browser
def test_a_customer_name_waits_behind_a_typed_draft(token, tmp_path):
    """고객 화면이 연 창은 제목이 고객 이름으로 시작하고, 쓰던 글이 있으면 그것이 이긴다. 넣어 준 이름만으로는 초안이 안 된다(이슈 #20796)."""
    import customer
    import tracker
    conn = tracker.connect()
    cid = customer.save(conn, 0, "가온물산", [])
    tracker.project_create(conn, "gaon", "가온물산 구축")
    conn.close()
    got = _drive(tmp_path, _PRE + """
      const ctx = await b.newContext(SIZES.desk);
      const from = async () => { const p = await tab(ctx, '/issues'); await p.route('**/issues/new?frag=1*', (r) => r.continue({ url: r.request().url() + '&customer=%d' })); return up(p); };
      const picked = (p) => p.evaluate(() => [document.querySelectorAll('.secwin form.ni input[name=project]:checked').length, !!document.querySelector('.secwin form.ni [data-ni-projects][open]')]);
      let p = await from(); out.first = [await text(p), await held(p)]; out.seeded = await picked(p);
      const off = (p) => p.evaluate(() => [...document.querySelectorAll('.secwin form.ni [data-ni-act=save]')].every((x) => x.disabled));
      out.bare = await off(p); await p.close();
      p = await from(); await put(p, '수량표'); out.typed = [await text(p), await held(p)]; out.ready = !await off(p); await p.evaluate(() => { const t = document.querySelector('.secwin form.ni textarea[name=text]'); t.value = '쓰던 글'; t.dispatchEvent(new Event('input', { bubbles: true })); }); await p.waitForTimeout(150); await p.close();
      p = await from(); out.again = await text(p); out.kept = await picked(p);
    """ % cid)
    assert got["first"] == ["가온물산 ", None]
    assert got["bare"] and got["ready"], "넣어 준 이름만으로는 못 담는다"
    assert got["typed"] == ["가온물산 수량표"] * 2 and got["again"] == "쓰던 글"
    assert got["seeded"] == [1, True] and got["kept"] == [0, False], "쓰던 글이 이기면 고객의 프로젝트도 안 고른다"
