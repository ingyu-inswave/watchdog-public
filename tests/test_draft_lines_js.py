"""한 줄 칸도 쓰던 글이 남는지 잰다(이슈 #20683) — 첨부 설명, 알림 설정, 닫는 까닭, 내 링크, 할 일 한 줄, 파일마다의 설명, 요건, 팀 값 판.

공통 규칙은 `tests/test_keep_js.py`, 긴 글 칸은 `tests/test_draft_places_js.py` 가 재고 여기는 거절이면 남고 받아지면 없는지만 자리마다 한 번 잰다.
빠진 자리는 `tests/test_draft_ratchet.py` 가, 두 폭의 걸음은 `tests/live/keep-draft.mjs` 가 잰다."""
import sqlite3

import issue_file_view
import issues
import notifications
import project_file
import tracker
from test_decpanel_js import needs_browser
from test_draft_places_js import conn  # noqa: F401 — 트래커 연결
from test_issue1473 import REG
from test_keep_js import _drive, token  # noqa: F401 — 브라우저 하네스와 콘솔 토큰


# ── 처리기 — 돌려보내면 받아진 것으로 읽혀 초안이 지워진다 ──

def test_note_of_a_file_deleted_elsewhere_is_refused_with_the_text(conn):  # noqa: F811
    iid = tracker.create(conn, "첨부 이슈", size="S")
    fid = tracker.add_file(conn, iid, "a.txt", 1)
    assert issue_file_view.handle_note(iid, fid, {"note": ["설명"]})[::2] == (200, f"/issues/{iid}#file{fid}")
    code, html, to = issue_file_view.handle_note(iid, fid + 1, {"note": ["<b>긴 설명"]})
    assert (code, to) == (404, "") and "적은 글: &lt;b&gt;긴 설명" in html
    tracker.project_create(conn, "P20683", "프로젝트")
    code, html, to = project_file.handle_note("P20683", 99, {"note": ["긴 설명"]})
    assert (code, to) == (404, "") and "적은 글: 긴 설명" in html


def test_unreadable_digest_time_is_refused_but_the_rest_is_saved(conn):  # noqa: F811
    form = {"quiet_from": ["21:15"], "quiet_to": ["07:00"], "digest_at": ["점심때"]}
    code, html, to = notifications.handle_pref(form)
    assert (code, to) == (400, "") and "점심때" in html
    assert tracker.setting_get(conn, "notify.quiet_from", None) == "21:15"
    assert notifications.handle_pref({**form, "digest_at": ["12:00"]})[::2] == (200, "/notifications")
    # 일부만 못 읽어도 거절이고, 못 읽은 것만 짚는다. 저장값은 그대로다
    code, html, to = notifications.handle_pref({**form, "quiet_from": ["22:15"], "digest_at": ["12:00,1800, 25:00"]})
    assert (code, to) == (400, "") and "「1800」, 「25:00」" in html and "「12:00" not in html
    assert tracker.setting_get(conn, "notify.digest_at", None) == "12:00" and tracker.setting_get(conn, "notify.quiet_from", None) == "22:15"
    # 끝에 남은 쉼표는 못 읽은 것이 아니다
    assert notifications.handle_pref({**form, "digest_at": ["12:00, 18:00,"]})[::2] == (200, "/notifications")
    assert tracker.setting_get(conn, "notify.digest_at", None) == "12:00,18:00"


@needs_browser
def test_followup_made_but_not_wrapped_up_lets_the_draft_go(conn, tmp_path, monkeypatch):  # noqa: F811
    """후속은 만들었고 마무리만 졌다 — 200 화면이지만 받아진 것이라 초안이 없다. 만들지 못한 거절이면 남는다."""
    iid = tracker.create(conn, "부모 이슈", size="S")

    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    real = tracker.add_log
    monkeypatch.setattr(tracker, "add_log", lambda c, i, text, *a, **kw: boom() if text.startswith(issues.HANDOFF_MOVED_PREFIX) else real(c, i, text, *a, **kw))
    made, refuse = tracker.create, [1]
    monkeypatch.setattr(tracker, "create", lambda *a, **kw: None if refuse and refuse.pop() else made(*a, **kw))
    got = _drive(tmp_path, r"""
      const p = await open(DESK, '/issues/_I_'), F = 'form[data-draft="followup:_I_"] ', K = 'followup:_I_';
      const go = async () => { await p.goto(BASE + '/issues/_I_'); await p.evaluate((f) => { for (let d = document.querySelector(f); d; d = d.parentElement) if (d.tagName === 'DETAILS') d.open = true; }, F.trim()); };
      const send = () => moves(p, () => p.evaluate((f) => document.querySelector(f).requestSubmit(), F.trim()));
      await go(); await p.evaluate((f) => { const t = document.querySelector(f); t.value = '남은 일'; t.dispatchEvent(new Event('input', { bubbles: true })); }, F + '[name=title]'); await send(); out.refused = [/만들지 못했다/.test(await p.innerText('body')), await kept(p, K)];
      await go(); out.back = await p.inputValue(F + '[name=title]'); await send(); await p.waitForTimeout(200);
      out.made = [/마무리만 실패했다/.test(await p.innerText('body')), await kept(p, K)];
    """.replace("_I_", str(iid)))
    assert got["refused"][0] and got["refused"][1]["title"] == "남은 일" and got["back"] == "남은 일"
    assert got["made"] == [True, None]


@needs_browser
def test_only_the_notes_of_uploaded_files_go(conn, tmp_path):  # noqa: F811
    """파일마다의 설명 — 올린 파일의 것만 지운다. 고르기를 바꾸거나 일부만 올라가도 안 올라간 파일의 설명은 남는다."""
    iid = tracker.create(conn, "첨부 이슈", size="S")
    got = _drive(tmp_path, r"""
      const p = await open(DESK, '/issues/_I_'), V = '.fnote-each input', K = 'file-notes:file-up:_I_';
      const go = async () => { await p.goto(BASE + '/issues/_I_'); await p.evaluate(() => { document.querySelector('form.upload-form').closest('details').open = true; }); };
      const pick = (...n) => p.setInputFiles('form.upload-form input[type=file]', n.map((name) => ({ name, mimeType: 'text/plain', buffer: Buffer.from(name === 'empty.txt' ? '' : 'x') })));
      const send = () => moves(p, () => p.click('form.upload-form button[type=submit]'));
      await go(); await pick('a.txt', 'b.txt'); await p.locator(V).nth(0).fill('가 설명'); await p.locator(V).nth(1).fill('나 설명');
      await pick('b.txt', 'c.txt'); await p.locator(V).nth(1).fill('다 설명'); out.typed = await kept(p, K);
      await send(); out.sent = await kept(p, K);
      await go(); await pick('a.txt'); await send(); out.one = await kept(p, K);
      await go(); await pick('d.txt', 'empty.txt'); await p.locator(V).nth(0).fill('라 설명'); await p.locator(V).nth(1).fill('빈 파일 설명');
      await p.click('form.upload-form button[type=submit]'); await p.waitForFunction(() => /empty\.txt/.test(document.body.innerText) && !document.querySelector('form.upload-form'), null, { timeout: 60000 }); out.part = await kept(p, K);
    """.replace("_I_", str(iid)))
    assert got["typed"] == {"a.txt": "가 설명", "b.txt": "나 설명", "c.txt": "다 설명"}
    assert got["sent"] == {"a.txt": "가 설명"} and got["one"] is None and got["part"] == {"empty.txt": "빈 파일 설명"}


# ── 브라우저 — 폼 ──

@needs_browser
def test_one_line_forms_keep_on_refusal_and_drop_once_taken(conn, tmp_path):  # noqa: F811
    """첨부 설명(그새 지워진 첨부), 알림 설정(못 읽는 시각), 닫는 까닭(경고 화면을 거쳐 닫힌다)."""
    iid, shut = tracker.create(conn, "첨부 이슈", size="S"), tracker.create(conn, "안 할 이슈", size="S")
    dead, live = tracker.add_file(conn, iid, "a.txt", 1), tracker.add_file(conn, iid, "b.txt", 1)
    conn.execute("UPDATE issue SET owner_hint='drop', owner='' WHERE id=?", (shut,))
    conn.commit()
    issues.handle_log(shut, {"text": [REG], "back": [""]})
    got = _drive(tmp_path, r"""
      const p = await open(DESK, '/issues/_I_'), N = (f) => `#fnote-${f} input[name=note]`, send = (f) => moves(p, () => p.click(`#fnote-${f} button[type=submit]`));
      const show = async (f) => { await p.goto(BASE + '/issues/_I_'); await p.evaluate((f) => { location.hash = '#fnote-' + f; }, f); await p.waitForSelector(N(f), { state: 'visible' }); };
      await show(_D_); await p.fill(N(_D_), '사라질 첨부의 설명');
      await p.evaluate(() => fetch('/issues/_I_/file/_D_/delete', { method: 'POST', body: new URLSearchParams({ token: document.querySelector('#fnote-_D_ [name=token]').value }) }));
      await send(_D_); out.gone = [await kept(p, 'file-note:_I_:_D_'), /그새 지워진 첨부다/.test(await p.innerText('body'))];
      await show(_L_); await p.fill(N(_L_), '남을 설명'); await show(_L_); out.back = [await p.inputValue(N(_L_)), await lines(p)]; await send(_L_); out.note = await kept(p, 'file-note:_I_:_L_');

      const A = 'form[data-draft=notify-pref] ', fold = async () => { await p.goto(BASE + '/notifications'); await p.evaluate((f) => { document.querySelector(f).closest('details').open = true; }, A.trim()); };
      const go = () => moves(p, () => p.click(A + 'button[type=submit]'));
      await fold(); await p.fill(A + '[name=digest_at]', '점심때'); await go(); await fold(); out.pref = [await p.inputValue(A + '[name=digest_at]'), await lines(p)];
      await p.fill(A + '[name=digest_at]', '12:30'); await go(); out.prefOk = await kept(p, 'notify-pref');

      const K = 'close-why:pr-why:_S_', C = `form[data-draft="${K}"] `, W = C + 'input[name=why]';
      const see = async () => { await p.goto(BASE + '/issues/_S_'); await p.evaluate((f) => { document.querySelector(f).closest('details').open = true; }, C.trim()); };
      await see(); await p.fill(W, '이미 고쳤다'); await moves(p, () => p.click(C + 'button[type=submit]'));
      out.warn = [/판 밖 등록 물음/.test(await p.innerText('body')), await p.inputValue(W), await kept(p, K)];
      await see(); out.why = await p.inputValue(W); await moves(p, () => p.click(C + 'button[type=submit]')); await moves(p, () => p.click(C + 'button[type=submit]')); out.closed = await kept(p, K);
    """.replace("_I_", str(iid)).replace("_D_", str(dead)).replace("_L_", str(live)).replace("_S_", str(shut)))
    assert got["gone"] == [{"note": "사라질 첨부의 설명"}, True] and got["back"] == ["남을 설명", 1] and got["note"] is None
    assert got["pref"] == ["점심때", 1] and got["prefOk"] is None
    assert got["warn"] == [True, "이미 고쳤다", {"why": "이미 고쳤다"}] and got["why"] == "이미 고쳤다" and got["closed"] is None
    assert tracker.get(conn, shut)["state"] == "done"
    assert any("이미 고쳤다" in r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (shut,)))
    assert tracker.get_file(conn, iid, live)["note"] == "남을 설명"


# ── 브라우저 — 스크립트가 보내는 칸 ──

@needs_browser
def test_scripted_lines_keep_on_refusal_and_drop_once_taken(conn, tmp_path):  # noqa: F811
    iid = tracker.create(conn, "요건 이슈", size="S")
    got = _drive(tmp_path, r"""
      const p = await open(DESK, '/settings'), all = (h) => p.evaluate((h) => window.wdKeep.names(h), h);
      const no = (r) => (r.request().method() === 'POST' ? r.abort() : r.continue()), cut = () => p.route('**/*', no), mend = () => p.unroute('**/*', no);
      /* 내 링크 — 서버의 거절은 카드를 갈아 끼운다 */
      const F = '[data-form=new] ', L = F + '[name=name]', U = F + '[name=url]', add = () => p.click(F + 'button[type=submit]');
      await p.fill(L, '내 도구'); await p.fill(U, '말이 안 되는 주소'); await add(); await p.waitForSelector(F + '.lk-err'); out.link = await kept(p, 'link:new');
      await p.goto(BASE + '/settings'); out.linkBack = [await p.isVisible(L), await p.inputValue(L), await p.locator(F + '.kp-line').count()];
      await p.fill(U, 'https://example.com/tool'); await add(); await p.waitForSelector('#sec-links li[data-id]'); out.linkOk = await all('link:');
      /* 할 일 한 줄 */
      const M = 'form[data-mol] [data-mol-text]';
      await p.goto(BASE + '/issues?t=mine'); await p.fill(M, '우유 사기'); await cut(); await p.press(M, 'Enter'); await p.waitForSelector('form[data-mol] [data-mol-err]:not([hidden])'); await mend();
      await p.goto(BASE + '/issues?t=mine'); out.mine = [await p.inputValue(M), await lines(p)]; await p.press(M, 'Enter'); await p.waitForFunction((m) => !document.querySelector(m).value, M); out.mineOk = await all('mine-line');
      /* 파일마다의 설명 — 폼이 아니라 파일 이름을 따른다 */
      const V = '.fnote-each input', pick = async () => { await p.goto(BASE + '/issues/_I_'); await p.evaluate(() => { document.querySelector('form.upload-form').closest('details').open = true; });
        await p.setInputFiles('form.upload-form input[type=file]', ['a.txt', 'b.txt'].map((name) => ({ name, mimeType: 'text/plain', buffer: Buffer.from('x') }))); await p.waitForSelector(V); };
      await pick(); await p.locator(V).nth(1).fill('둘째 설명'); await pick(); out.files = await p.locator(V).evaluateAll((l) => l.map((x) => x.value));
      await moves(p, () => p.click('form.upload-form button[type=submit]')); out.filesOk = await all('file-');
      /* 요건 달기 — JSON 거절 */
      const R = 'form[data-draft="req:_I_:attach"] ', req = async () => { await p.goto(BASE + '/issues/_I_'); await p.evaluate((f) => { for (let d = document.querySelector(f); d; d = d.parentElement) if (d.tagName === 'DETAILS') d.open = true; }, R.trim()); };
      const json = (body) => (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
      await req(); await p.fill(R + '[name=req]', '99999'); await p.route('**/req', json({ ok: false, error: '없는 이슈다' })); await p.click(R + 'button[type=submit]'); await p.waitForTimeout(300); out.req = await kept(p, 'req:_I_:attach');
      await p.unroute('**/req'); await p.route('**/req', json({ ok: true, msg: '달았다' })); await p.click(R + 'button[type=submit]'); await p.waitForFunction(() => !window.wdKeep.get('req:_I_:attach')); out.reqOk = await all('req:');
      /* 팀 값 판 — 이름을 준 판만 남긴다. 판을 새로 연 것과 새 문서가 같다 */
      const panel = (ok) => p.evaluate((ok) => window.wdTeamPanel.open({ keep: 'team-name:시험', title: '팀에 걸기', field: '<input type="text" id="tp-v" value="이슈">', facts: '', def: '', lock: '', value: '이슈', mode: 'default',
        button: () => ({ text: '걸기', off: false }), send: () => Promise.resolve(ok ? { ok: true } : { ok: false }), why: () => '안 된다', landed: () => {}, from: () => null, fall: () => document.body }), ok);
      await p.goto(BASE + '/settings/menu'); if (!await p.evaluate(() => !!window.wdTeamPanel)) await p.addScriptTag({ content: _TP_ });
      await panel(false); await p.fill('#tp-v', '업무표'); await p.click('[data-tp=submit]'); await p.waitForTimeout(300); out.team = await kept(p, 'team-name:시험');
      await p.goto(BASE + '/settings/menu'); if (!await p.evaluate(() => !!window.wdTeamPanel)) await p.addScriptTag({ content: _TP_ });
      await panel(true); out.teamBack = [await p.inputValue('#tp-v'), await p.locator('.tp-body .kp-line').count()]; await p.click('[data-tp=submit]'); await p.waitForTimeout(300); out.teamOk = await all('team-');
    """.replace("_I_", str(iid)).replace("_TP_", "(await import('node:fs')).readFileSync('web/teampanel.js', 'utf8')"))
    assert got["link"] == {"name": "내 도구", "url": "말이 안 되는 주소"} and got["linkBack"] == [True, "내 도구", 1] and got["linkOk"] == []
    assert got["mine"] == ["우유 사기", 1] and got["mineOk"] == []
    assert got["files"] == ["", "둘째 설명"] and got["filesOk"] == []
    assert [(r["name"], r["note"]) for r in tracker.files_for(conn, iid)] == [("b.txt", "둘째 설명"), ("a.txt", "")]
    assert got["req"] == {"req": "99999"} and got["reqOk"] == []
    assert got["team"] == {"value": "업무표", "mode": "default"} and got["teamBack"] == ["업무표", 1] and got["teamOk"] == []
