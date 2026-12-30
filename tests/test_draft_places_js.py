"""글 칸마다 쓰던 글이 남는지 진짜 브라우저로 잰다(이슈 #20683) — 이슈 기록, 본문 고치기, 발사 글, 팀원 요청 답, 예약, 규칙, 회의록 붙여넣기.

공통 규칙(되살리기, 받아짐, 비우기)은 `tests/test_keep_js.py` 가 재고, 여기는 화면마다 다른 것만 잰다 — 거절이 어떻게 돌아오나, 화면의 다른
스크립트가 되살린 값을 따르나. 자리가 빠졌는지는 `tests/test_draft_ratchet.py` 가 잰다."""
import json

import pytest

import dispatch
import issues
import next_view
import preflight
import sessguard
import tracker
import ui
from test_askcard import ask, bob, server_ask, srv  # noqa: F401 — 시험 팀 서버와 받은 요청
from test_decpanel_js import needs_browser
from test_keep_js import _drive, token  # noqa: F401 — 브라우저 하네스와 콘솔 토큰
from test_rules_js import screen, world  # noqa: F401 — 가짜 저장소 셋

pytestmark = needs_browser

BG = "def45678"


@pytest.fixture
def conn(token):  # noqa: F811
    c = tracker.connect()
    yield c
    c.close()


def _logs(conn, iid):
    return [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


# ── 이슈 기록 ──

def test_issue_log_text_survives_leaving_and_goes_once_sent(conn, tmp_path):
    """fetch 로 보내는 폼 — 떠났다 오면 글이 있고, 막히면 남고, 받아지면 없다. 이슈마다 따로다."""
    a, b = tracker.create(conn, "가 이슈", size="S"), tracker.create(conn, "나 이슈", size="S")
    got = _drive(tmp_path, r"""
      const L = 'form[data-draft^="issue-log:"] ', C = L + 'textarea';
      const show = async (p) => { await p.evaluate(() => { document.querySelector('details.logw').open = true; }); await p.waitForSelector(C, { state: 'visible' }); };
      for (const [k, o] of Object.entries(SIZES)) {
        const p = await open(o, '/issues/A'); await show(p); await p.fill(C, '기록 ' + k);
        await p.goto(BASE + '/issues/B'); const other = await p.inputValue(C);
        await p.goto(BASE + '/issues/A'); await show(p); const back = [await p.inputValue(C), await lines(p)];
        const box = await p.locator('.kp-line button').boundingBox();
        await p.route('**/issues/A/log', (r) => r.fulfill({ status: 422, contentType: 'text/html', body: '<p class="alert">안 된다</p>' }));
        await p.click(L + 'button[type=submit]'); await p.waitForTimeout(400); const refused = await kept(p, 'issue-log:A'); await p.unroute('**/issues/A/log');
        await moves(p, () => p.click(L + 'button[type=submit]'));
        out[k] = { other, back, refused, h: box.height, sent: [await p.inputValue(C), await kept(p, 'issue-log:A'), await lines(p)],
          over: await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth) };
      }
    """.replace("issues/A", f"issues/{a}").replace("issues/B", f"issues/{b}").replace("log:A", f"log:{a}"))
    for k, least in (("desk", 32), ("phone", 44)):
        r = got[k]
        assert r["other"] == "" and r["back"] == [f"기록 {k}", 1] and r["refused"] == {"text": f"기록 {k}"}, (k, r)
        assert r["sent"] == ["", None, 0] and r["h"] >= least and r["over"] <= 0, (k, r)
    assert [t for t in _logs(conn, a) if t.startswith("기록 ")] == ["기록 desk", "기록 phone"]


def test_edit_of_a_log_deleted_elsewhere_keeps_the_text(conn, tmp_path):
    """기록을 고치는 사이 다른 창에서 그 기록을 지웠다 — 저장은 거절이고 친 글이 그 화면과 기기에 남는다. 새 기록으로 적으면 초안은 없다.
    기록이 있으면 저장되고 초안은 없다."""
    iid = tracker.create(conn, "기록 이슈", size="S")
    ids = {k: [tracker.add_log(conn, iid, f"처음 {k} {n}") for n in range(2)] for k in ("desk", "phone")}
    got = _drive(tmp_path, r"""
      const IDS = __IDS__;
      for (const [k, o] of Object.entries(SIZES)) {
        const [dead, live] = IDS[k], r = out[k] = {}, F = (n) => `form[data-draft="log-edit:${n}"] `, at = (n) => `/issues/__I__?editlog=${n}`;
        const p = await open(o, at(dead)); await p.fill(F(dead) + 'textarea', '길게 고친 글 ' + k);
        const tok = await p.evaluate((f) => document.querySelector(f + '[name=token]').value, F(dead));
        await p.request.post(BASE + `/issues/__I__/log/${dead}/delete`, { form: { token: tok } });
        await moves(p, () => p.click(F(dead) + 'button[type=submit]')); await p.waitForTimeout(300);
        r.red = [await p.inputValue(F(dead) + 'textarea'), await kept(p, 'log-edit:' + dead), /저장하지 못했다/.test(await p.innerText('body'))];
        r.wide = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        await moves(p, () => p.click(F(dead) + 'button[type=submit]')); await p.waitForTimeout(300); r.anew = await kept(p, 'log-edit:' + dead);
        await p.goto(BASE + at(live)); await p.fill(F(live) + 'textarea', '제대로 고친 글 ' + k); await moves(p, () => p.click(F(live) + 'button[type=submit]')); await p.waitForTimeout(300); r.ok = await kept(p, 'log-edit:' + live);
      }
    """.replace("__IDS__", json.dumps(ids)).replace("__I__", str(iid)))
    for k in ("desk", "phone"):
        r = got[k]
        assert r["red"] == [f"길게 고친 글 {k}", {"text": f"길게 고친 글 {k}"}, True] and r["wide"] <= 0, (k, r)
        assert r["anew"] is None and r["ok"] is None, (k, r)
    assert sorted(_logs(conn, iid)) == sorted(f"{w} {k}" for k in ("desk", "phone") for w in ("길게 고친 글", "제대로 고친 글"))


# ── 본문 고치기 ──

def test_issue_body_edit_wins_over_a_body_that_moved_and_says_so(conn, tmp_path, monkeypatch):
    """고치는 사이 다른 세션이 본문을 바꿨다 — 쓰던 글이 서고 줄이 「쓰는 사이 바뀌었다」를 말한다. 비우면 지금 본문이고, 저장하면 초안이 없다."""
    iid = tracker.create(conn, "본문 이슈", body="처음 본문", size="S")
    real = issues.handle_state

    def move(i, form):      # 시험의 문 — 다른 세션이 본문을 바꾼 것으로 친다
        c = tracker.connect()
        tracker.update(c, i, body="남이 바꾼 본문")
        c.close()
        return real(i, form)
    monkeypatch.setattr(issues, "handle_state", move)
    got = _drive(tmp_path, r"""
      const F = 'form[data-draft="issue-edit:N"] ', C = F + 'textarea[name=body]', at = '/issues/N?edit=1';
      const show = (p) => p.waitForSelector(C, { state: 'visible' });
      const p = await open(DESK, at); await show(p); await p.fill(C, '내가 고친 본문'); await p.goto(BASE + at); await show(p);
      out.same = [await p.inputValue(C), await p.textContent('.kp-line')];
      await p.evaluate(async () => { const t = document.querySelector('form[data-draft="issue-edit:N"] [name=token]').value;
        await fetch('/issues/N/state', { method: 'POST', body: new URLSearchParams({ token: t, state: 'open' }) }); });
      await p.goto(BASE + at); await show(p); out.moved = [await p.inputValue(C), await p.textContent('.kp-line')];
      await p.click('.kp-x'); out.cleared = [await p.inputValue(C), await kept(p, 'issue-edit:N')];
      await p.fill(C, '저장할 본문'); await moves(p, () => p.click(F + 'button[type=submit]')); out.saved = await kept(p, 'issue-edit:N');
    """.replace("issues/N", f"issues/{iid}").replace("edit:N", f"edit:{iid}"))
    assert got["same"][0] == "내가 고친 본문" and "바뀌었다" not in got["same"][1]
    assert got["moved"][0] == "내가 고친 본문" and "쓰는 사이 바뀌었다" in got["moved"][1]
    assert got["cleared"] == ["남이 바꾼 본문", None] and got["saved"] is None
    assert tracker.get(conn, iid)["body"] == "저장할 본문"


# ── 발사 글 ──

@pytest.fixture
def launch(conn, monkeypatch):
    monkeypatch.setattr(sessguard, "proc_start", {}.get)
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(issues, "repo_facts", lambda conn, row, rows=None: (None, []))
    monkeypatch.setattr(dispatch, "run_claude", lambda prompt, seq, **kw: ("nm", 0, f"backgrounded · {BG}"))
    return tracker.create(conn, "발사 이슈", body="할 일", size="S")


_FOLD = r"""
  const F = 'form[data-draft="launch:N"] ', C = F + 'textarea[name=prompt]', GO = F + 'button[type=submit]';
  const show = async (p) => { await p.evaluate((f) => { for (let d = document.querySelector(f); d; d = d.parentElement) if (d.tagName === 'DETAILS') d.open = true; }, F); await p.waitForSelector(C, { state: 'visible' }); };
  const slips = (p) => p.evaluate(() => Object.keys(sessionStorage).filter((k) => k.startsWith('wd.launch.kept')).length);
"""


def _launch_js(js, iid):
    return (_FOLD + js).replace("launch:N", f"launch:{iid}").replace("issues/N", f"issues/{iid}")


def test_refused_quick_launch_keeps_the_prompt(launch, tmp_path, monkeypatch):
    """거절도 머리 줄로 돌려보내져(302) 받아짐처럼 보인다 — 고친 글이 남고, 떴으면 없다.
    접이는 높이 전환(`.lfold::details-content`)으로 열려 첫 프레임까지 속이 안 보인다 — 보임은 한 번 묻지 않고 기다린다(이슈 #20761)."""
    why = ["저장소를 못 정했다"]
    monkeypatch.setattr(issues, "_pick_on_launch", lambda conn, iid, form: why.pop() if why else "")
    got = _drive(tmp_path, _launch_js(r"""
      const p = await open(DESK, '/issues/N'); await show(p); await p.fill(C, '고친 발사 글');
      await moves(p, () => p.click(GO)); out.seen = await p.waitForSelector(C, { state: 'visible', timeout: 5000 }).then(() => true, () => false); await show(p); out.refused = [await p.evaluate(() => location.hash + location.search), await p.inputValue(C), await lines(p), await slips(p)];
      await moves(p, () => p.click(GO)); out.ok = [await p.evaluate(() => /launched=/.test(performance.getEntriesByType('navigation')[0].name)), await kept(p, 'launch:N'), await slips(p)];
    """, launch))
    assert got["seen"] is True, "되살린 글이 닫힌 접이 안에 있다"
    assert got["refused"] == ["#launch", "고친 발사 글", 1, 0]
    assert got["ok"] == [True, None, 0]


def test_launch_through_the_confirm_page_drops_the_prompt(launch, tmp_path, monkeypatch):
    """발사 전 확인 화면을 거치면 폼이 바뀐다 — 그만두고 돌아오면 글이 있고, 「그래도 띄우기」로 뜨면 없다."""
    down = [{"label": "h:1", "ok": False, "detail": "연결 거부"}]
    next_view._UNREACH.clear()
    monkeypatch.setattr(preflight, "extract_resources", lambda body: [{"kind": "tcp", "label": "h:1", "host": "h", "port": 1}])
    monkeypatch.setattr(preflight, "probe", lambda res, **kw: down)
    monkeypatch.setattr(preflight, "check_body", lambda b: (down, preflight.summary(down)))
    got = _drive(tmp_path, _launch_js(r"""
      /* 화면이 아직 못 그린 경고로 친다 — 조각이 곧 채우니 누름과 한 번에 비운다 */
      const press = (p) => moves(p, () => p.evaluate((f) => { document.querySelector(f + ' [name=pf_seen]').value = ''; document.querySelector(f + ' button[type=submit]').click(); }, F));
      const p = await open(DESK, '/issues/N'); await show(p); await p.fill(C, '확인 거칠 글'); await press(p); out.page = await kept(p, 'launch:N').then((v) => v && v.prompt);
      await p.goto(BASE + '/issues/N'); await show(p); out.back = await p.inputValue(C);
      await press(p);
      const f = p.locator('form[action$="/session"]').first(); await moves(p, () => f.locator('button[type=submit]').first().click());
      out.ok = [await p.evaluate(() => /launched=/.test(performance.getEntriesByType('navigation')[0].name)), await kept(p, 'launch:N'), await slips(p)];
    """, launch))
    assert got["page"] == "확인 거칠 글" and got["back"] == "확인 거칠 글"
    assert got["ok"] == [True, None, 0]


# ── 거절하며 다시 그린 폼 ──

def test_refused_answer_drawn_back_is_still_a_draft(srv, ask, token, tmp_path, monkeypatch):  # noqa: F811
    """팀원 요청 카드의 거절 화면은 친 글을 처음 값으로 그린다 — 그 화면을 떠나도 글이 남고, 거기서 다시 보내 받아지면 없다."""
    import askweb
    real, fails = askweb.local_hits, [1, 1]

    def hits(parts):
        if fails:
            fails.pop()
            raise RuntimeError("규칙을 못 읽었다")
        return real(parts)
    monkeypatch.setattr(askweb, "local_hits", hits)
    got = _drive(tmp_path, r"""
      const F = 'form[data-draft="ask:N"] ', A = F + '[name=a-1]', B = F + '[name=a-2]', GO = F + 'button[value=answer]', at = '/issues/N';
      const p = await open(DESK, at); await p.waitForSelector(A); await p.fill(A, '첫 답'); await p.check(F + '[name=o-2][value="1"]');
      await moves(p, () => p.click(GO));
      const look = async () => [await p.inputValue(A), await p.isChecked(F + '[name=o-2][value="1"]'), await kept(p, 'ask:N')];
      out.red = [await p.evaluate(() => location.pathname.endsWith('/ask-turn')), ...await look()];
      await p.goto(BASE + at); await p.waitForSelector(A); out.back = await look();
      await moves(p, () => p.click(GO)); await p.fill(A, '첫 답!'); await p.fill(A, '첫 답'); out.undone = await kept(p, 'ask:N');      /* 고쳤다 되돌려도 안 받아진 글이다 */
      await p.fill(A, '고친 답'); await moves(p, () => p.click(GO)); out.sent = await kept(p, 'ask:N');
    """.replace("ask:N", f"ask:{ask}").replace("issues/N", f"issues/{ask}"))
    v = {"a-1": "첫 답", "o-2": "1"}
    assert got["red"] == [True, "첫 답", True, v] and got["back"] == ["첫 답", True, v] and got["undone"] == v
    assert got["sent"] is None
    assert server_ask(srv, ask)["state"] == "answered"


def test_over_limit_brief_drawn_back_goes_when_saved(conn, tmp_path, monkeypatch):
    """브리프가 상한을 넘으면 편집 폼을 다시 그린다 — 거기서 줄여 저장하면 프로젝트 화면에 옛 초안이 안 선다. 저장 안 하고 떠나면 선다."""
    tracker.project_create(conn, "p1", "프로젝트")
    monkeypatch.setattr(tracker, "MAX_BRIEF_CHARS", 20)
    got = _drive(tmp_path, r"""
      const F = 'form[data-draft="project-brief:p1"] ', C = F + 'textarea[name=brief]', LONG = '긴브리프'.repeat(8), at = '/projects/p1';
      const show = async (p) => { await p.evaluate(() => { document.querySelector('#edittog-brief').checked = true; }); await p.waitForSelector(C, { state: 'visible' }); };
      const p = await open(DESK, at); await show(p); await p.fill(C, LONG); await moves(p, () => p.click(F + 'button[type=submit]'));
      out.red = await p.inputValue(C) === LONG; await p.goto(BASE + at); await show(p); out.back = [await p.inputValue(C) === LONG, await p.textContent(F + '.kp-line')];
      await moves(p, () => p.click(F + 'button[type=submit]')); await p.fill(C, '줄인 글'); await moves(p, () => p.click(F + 'button[type=submit]'));
      await show(p); out.saved = [await p.inputValue(C), await kept(p, 'project-brief:p1'), await lines(p)];
    """)
    assert got["red"] and got["back"][0] and "바뀌었다" not in got["back"][1]
    assert got["saved"] == ["줄인 글", None, 0]


def test_refused_project_edit_is_drawn_back_where_it_was(conn, tmp_path):
    """저장 못 하는 값(기술지원 주소의 꼴)도 그 자리에서 거절한다 — 까닭이 서고, 떠났다 돌아와도 친 글이 있고, 고쳐 보내면 저장된다."""
    tracker.project_create(conn, "p1", "프로젝트")
    got = _drive(tmp_path, r"""
      const F = 'form[data-draft="project-brief:p1"] ', C = F + 'textarea[name=brief]', U = F + '[name=support_url]', at = '/projects/p1';
      const show = async (p) => { await p.evaluate(() => { document.querySelector('#edittog-brief').checked = true; }); await p.waitForSelector(C, { state: 'visible' }); };
      const p = await open(DESK, at); await show(p); await p.fill(C, '고친 브리프'); await p.fill(U, 'ftp://x/1'); await moves(p, () => p.click(F + 'button[type=submit]'));
      out.red = [await p.inputValue(C), await p.inputValue(U), await p.textContent('.alert')];
      await p.goto(BASE + at); await show(p); out.back = await p.inputValue(C);
      await p.fill(U, 'https://x/1'); await moves(p, () => p.click(F + 'button[type=submit]')); await show(p); out.saved = [await p.inputValue(C), await kept(p, 'project-brief:p1')];
    """)
    assert got["red"][:2] == ["고친 브리프", "ftp://x/1"] and "기술지원" in got["red"][2]
    assert got["back"] == "고친 브리프" and got["saved"] == ["고친 브리프", None]


# ── 스스로 다시 받는 조각 ──

def test_a_polling_card_keeps_polling_over_a_draft(conn, tmp_path):
    """5초마다 다시 읽는 카드(`web/frag.js`) — 남긴 글이 있어도 계속 읽고, 갈아 끼운 뒤 글이 다시 선다. 남기지 않는 칸에 쓴 글은 지금처럼 막는다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK); let n = 0;
      const card = (i) => '<div class="card" id="pc" data-refetch="/pc" data-refetch-every="150" data-n="' + i + '"><form method="post" action="/none" data-draft="pc"><textarea name="t"></textarea></form>'
        + '<form><textarea name="raw"></textarea></form></div>';
      await p.route('**/pc', (r) => r.fulfill({ status: 200, contentType: 'text/html', body: card(++n) }));
      const at = () => p.evaluate(() => +document.querySelector('#pc').dataset.n), past = (k) => p.waitForFunction((k) => +document.querySelector('#pc').dataset.n >= k, k);
      await p.evaluate(() => { const d = document.createElement('div'); d.dataset.frag = '/pc'; d.id = 'pc'; const h = document.createElement('div'); h.appendChild(d); document.body.appendChild(h); window._fragScan(h); });
      await p.waitForSelector('#pc textarea'); await p.fill('#pc [name=t]', '쓰던 답'); await blur(p); await past(await at() + 2);
      out.kept = [await p.inputValue('#pc [name=t]'), await lines(p)];
      await p.fill('#pc [name=raw]', '안 남는 글'); await blur(p); await p.waitForTimeout(300); const s = await at(); await p.waitForTimeout(700); out.raw = [await at() - s, await p.inputValue('#pc [name=raw]')];
    """)
    assert got == {"kept": ["쓰던 답", 1], "raw": [0, "안 남는 글"]}


def test_a_polling_card_keeps_an_opened_fold_open(conn, tmp_path):
    """다시 받는 카드 안에서 편 접이는 갈아 끼운 뒤에도 펴져 있고 그 안의 글이 보인다. 펴지 않은 접이는 닫힌 채다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK); let n = 0;
      const fold = (t) => '<details class="ak-fold"><summary>' + t + '</summary><textarea name="' + t + '"></textarea></details>';
      const card = (i) => '<div class="card" id="pc" data-refetch="/pc" data-refetch-every="150" data-n="' + i + '"><form method="post" action="/none" data-draft="pc">'
        + (i > 3 ? fold('new') : '') + fold('a') + fold('b') + '</form></div>';      /* 접이가 앞에 하나 늘어도 제 접이를 찾는다 */
      await p.route('**/pc', (r) => r.fulfill({ status: 200, contentType: 'text/html', body: card(Math.min(++n, window_)) }));
      const past = (k) => p.waitForFunction((k) => +document.querySelector('#pc').dataset.n >= k, k);
      await p.evaluate(() => { const d = document.createElement('div'); d.dataset.frag = '/pc'; d.id = 'pc'; const h = document.createElement('div'); h.appendChild(d); document.body.appendChild(h); window._fragScan(h); });
      await p.waitForSelector('#pc summary'); await p.click('#pc summary:has-text("b")'); await p.fill('#pc [name=b]', '되물을 말');
      window_ = 99; await blur(p); await past(await p.evaluate(() => +document.querySelector('#pc').dataset.n) + 4);
      out.r = [await p.inputValue('#pc [name=b]'), await p.isVisible('#pc [name=b]'), await p.isVisible('#pc [name=a]'), await p.locator('#pc details').count()];
    """.replace("await open(DESK); let n = 0;", "await open(DESK); let n = 0, window_ = 3;"))
    assert got["r"] == ["되물을 말", True, False, 3]


def test_a_card_does_not_swap_under_someone_typing(conn, tmp_path):
    """답을 받아 오는 사이 치기 시작했으면 그 답으로 갈지 않는다(이슈 #20749) — 갈면 포커스가 빠져 뒷글자를 잃고, 영문이면 그 글자가 화면 단축키로 간다.
    고정 간격 카드도 처음 받는 조각도, 남기는 칸도 안 남기는 칸도 같다. 남기는 칸은 놓으면 다시 받고 글이 남는다."""
    got = _drive(tmp_path, r"""
      const card = (i, every, kept) => '<div class="card" id="pc"' + (every ? ' data-refetch="/pc" data-refetch-every="150"' : '') + ' data-n="' + i + '"><form method="post" action="/none"' + (kept ? ' data-draft="pc"' : '') + '><textarea name="t"></textarea></form></div>';
      const scene = async (every, kept) => {
        const p = await open(DESK); let n = 0, go = null; const at = p.url();
        /* 첫 카드 뒤의 답은 붙들었다가 글을 반쯤 친 때 놓는다 */
        await p.route('**/pc', async (r) => { const i = ++n; if (i === 1) await new Promise((f) => { go = f; }); await r.fulfill({ status: 200, contentType: 'text/html', body: card(i, every, kept) }); });
        await p.evaluate((h) => { const d = document.createElement('div'); d.innerHTML = h; d.firstChild.dataset.frag = '/pc'; document.body.appendChild(d); window._fragScan(d); }, card(0, every, kept));
        const T = '#pc [name=t]', num = () => p.evaluate(() => +document.querySelector('#pc').dataset.n);
        await p.click(T); await p.keyboard.type('abc'); while (!go) await p.waitForTimeout(20);
        const came = p.waitForResponse('**/pc'); go(); await (await came).finished(); await p.waitForTimeout(100); await p.keyboard.type('ghi');
        const r = [p.url() === at, await p.inputValue(T), await num()]; await blur(p);
        if (every && kept) { await p.waitForFunction(() => +document.querySelector('#pc').dataset.n >= 2); r.push(await p.inputValue(T)); }
        return r;
      };
      out.every = await scene(true, true); out.raw = await scene(true, false); out.once = await scene(false, false);
    """)
    assert got == {"every": [True, "abcghi", 0, "abcghi"], "raw": [True, "abcghi", 0], "once": [True, "abcghi", 0]}


def test_a_card_does_not_swap_under_a_press(conn, tmp_path):
    """누르고 떼는 사이 온 답으로 갈지 않는다(이슈 #20749) — 갈면 click 이 안 나 접이가 안 열린다. 떼면 다시 받고, 편 접이는 펴져 있다."""
    got = _drive(tmp_path, r"""
      const card = (i) => '<div class="card" id="pc" data-refetch="/pc" data-refetch-every="150" data-n="' + i + '"><details><summary>b</summary><p>속</p></details></div>';
      const p = await open(DESK); let n = 0, go = null; const num = () => p.evaluate(() => +document.querySelector('#pc').dataset.n), shown = () => p.evaluate(() => document.querySelector('#pc details').open);
      await p.route('**/pc', async (r) => { const i = ++n; if (i === 1) await new Promise((f) => { go = f; }); await r.fulfill({ status: 200, contentType: 'text/html', body: card(i) }); });
      await p.evaluate((h) => { const d = document.createElement('div'); d.innerHTML = h; d.firstChild.dataset.frag = '/pc'; document.body.appendChild(d); window._fragScan(d); }, card(0));
      while (!go) await p.waitForTimeout(20);
      const s = p.locator('#pc summary'); await s.scrollIntoViewIfNeeded(); const b = await s.boundingBox(); await p.mouse.move(b.x + 20, b.y + 8); await p.mouse.down();
      const came = p.waitForResponse('**/pc'); go(); await (await came).finished(); await p.waitForTimeout(100); const at = await num(); await p.mouse.up(); await p.waitForTimeout(50);
      out.r = [at, await shown()]; await p.waitForFunction(() => +document.querySelector('#pc').dataset.n >= 3); out.r.push(await shown());
    """)
    assert got["r"] == [0, True, True]


# ── 예약 창 ──

# 갓 뜬 콘솔의 첫 쪽에는 세션을 모으는 동안 「예약 띄우기」가 없다 — `a[data-resv]` 의 첫째는 그때 다시 챙길 날의 「날짜 잡기」다(이슈 #20816)
_BOOK = "const BOOK = 'a[data-resv][href*=\"/resv?\"]';"

def test_reservation_window_comes_back_with_what_was_picked(conn, tmp_path, monkeypatch):
    """예약 창을 닫았다 열면 고른 날과 글이 서고, 단추의 말도 그 날을 따른다. 걸리면 초안이 없다."""
    monkeypatch.setattr(issues, "repo_facts", lambda conn, row, rows=None: (None, []))
    iid = tracker.create(conn, "예약 이슈", size="S")
    got = _drive(tmp_path, _BOOK + r"""
      const W = 'dialog.rsv ', C = W + 'textarea[name=cond]', LAB = W + '[data-rs-lab]', key = 'resv:N';
      const go = async (p) => { await p.waitForSelector(BOOK, { state: 'attached' }); await p.evaluate((s) => { const a = document.querySelector(s); for (let d = a; d; d = d.parentElement) if (d.tagName === 'DETAILS') d.open = true; a.click(); }, BOOK); await p.waitForSelector(C); await p.waitForTimeout(400); };
      for (const [k, o] of Object.entries(SIZES)) {
        const p = await open(o, '/issues/N'); await go(p); const lab0 = await p.textContent(LAB);
        await p.click(W + 'label:has-text("한 주 뒤")'); await p.fill(C, '먼저 잴 것'); const lab = await p.textContent(LAB);
        await p.keyboard.press('Escape'); await p.waitForFunction(() => !document.querySelector('dialog.rsv').open); await p.waitForTimeout(300);
        await go(p); out[k] = { moved: lab !== lab0, same: await p.textContent(LAB) === lab, cond: await p.inputValue(C), lines: await p.locator(W + '.kp-line').count(),
          over: await p.evaluate(() => { const d = document.querySelector('dialog.rsv'); return d.scrollWidth - d.clientWidth; }) };
        if (k === 'desk') { await p.click(W + '.kp-x'); out.cleared = [await p.textContent(LAB) === lab0, await kept(p, key)]; }
        else { await p.click(W + '[data-rs-go]'); await p.waitForFunction((n) => !window.wdKeep.get(n), key); out.sent = await kept(p, key); }
      }
    """.replace("resv:N", f"resv:{iid}").replace("issues/N", f"issues/{iid}"))
    for k in ("desk", "phone"):
        assert got[k] == {"moved": True, "same": True, "cond": "먼저 잴 것", "lines": 1, "over": 0}, (k, got[k])
    assert got["cleared"] == [True, None] and got["sent"] is None


def test_reservation_window_opened_before_the_page_finished_loading_stays(conn, tmp_path, monkeypatch):
    """쪽이 다 실리기 전에 연 창은 실림이 끝날 때 오는 `pageshow` 가 닫지 않는다 — 그 처리기는 연 채 떠났다 돌아온 쪽의 것이다."""
    monkeypatch.setattr(issues, "repo_facts", lambda conn, row, rows=None: (None, []))
    iid = tracker.create(conn, "예약 이슈", size="S")
    got = _drive(tmp_path, _BOOK + r"""
      const p = await (await b.newContext(DESK)).newPage(); let go;
      await p.addInitScript(() => { window.addEventListener('pageshow', () => { window.__shown = 1; }); document.addEventListener('DOMContentLoaded', () => { const i = new Image(); i.src = '/late.png'; document.body.appendChild(i); }); });
      await p.route('**/late.png', async (r) => { await new Promise((q) => { go = q; }); await r.fulfill({ status: 404, body: '' }); });
      await p.goto(BASE + '/issues/N', { waitUntil: 'domcontentloaded' }); while (!go) await p.waitForTimeout(20);
      await p.waitForSelector(BOOK, { state: 'attached' }); await p.evaluate((s) => { const a = document.querySelector(s); for (let d = a; d; d = d.parentElement) if (d.tagName === 'DETAILS') d.open = true; a.click(); }, BOOK);
      await p.waitForSelector('dialog.rsv textarea[name=cond]'); out.early = await p.evaluate(() => !window.__shown);
      go(); await p.waitForFunction(() => window.__shown); await p.waitForTimeout(100);
      out.open = await p.evaluate(() => [document.querySelector('dialog.rsv').open, !!document.querySelector('dialog.rsv textarea[name=cond]')]);
    """.replace("issues/N", f"issues/{iid}"))
    assert got == {"early": True, "open": [True, True]}


# ── 규칙 화면 ──

def test_rules_form_comes_back_ready_and_goes_once_sent(screen, tmp_path):  # noqa: F811
    """새로 고쳐도 맡길 글이 서고 단추가 켜져 있다. 다른 저장소의 「규칙 추가」에는 안 따라간다. 서버가 받으면 초안이 없다."""
    got = _drive(tmp_path, r"""
      const P = '.rp-panel:not([hidden]) form[data-ru-fix] ', C = P + 'textarea', GO = P + '[data-ru-go]', at = '/rules?repo=bb';
      const show = async (p) => { await p.waitForFunction(() => window.wdRules && document.querySelector('[data-ru-open=entry-add]')); await p.evaluate(() => document.querySelector('[data-ru-open=entry-add]').click()); await p.waitForSelector(C); };
      const names = (p) => p.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith('wd.draft:')));
      const p = await open(DESK, at); await show(p); const off = await p.isDisabled(GO); await p.fill(C, '새 규칙 하나'); out.names = await names(p);
      await p.goto(BASE + at); await show(p); out.back = [off, await p.inputValue(C), await p.isDisabled(GO), await lines(p)];
      out.orig = await p.evaluate(() => document.querySelector('.rp-row[data-key=entry-add] form[data-ru-fix] textarea').value);
      await p.goto(BASE + '/rules?repo=aa'); await p.waitForFunction(() => window.wdRules); const e = await p.locator('[data-ru-open=entry-add]').count(); if (e) { await show(p); out.other = await p.inputValue(C); }
      await p.goto(BASE + at); await show(p); await p.click(P + '.kp-x'); out.cleared = [await p.inputValue(C), await p.isDisabled(GO), await names(p)];
      await p.fill(C, '맡길 규칙'); await p.click(GO); await p.waitForTimeout(700); await p.click(GO); await p.waitForFunction(() => document.querySelector('.ru-sent')); out.sent = await names(p);
    """)
    assert got["names"] == ["wd.draft::rule:bb:entry-add"] and got["back"] == [True, "새 규칙 하나", False, 1] and got["orig"] == "새 규칙 하나"
    assert got["other"] == "" and got["cleared"] == ["", True, []] and got["sent"] == []


def test_restored_rule_text_does_not_come_back_after_it_is_sent(screen, tmp_path):  # noqa: F811
    """되살린 글을 그대로 맡긴 뒤 목록 조각이 갈려도(`/rules/list` 다시 재기) 보낸 글이 새 폼에 서지 않는다."""
    got = _drive(tmp_path, r"""
      const P = '.rp-panel:not([hidden]) form[data-ru-fix] ', C = P + 'textarea', GO = P + '[data-ru-go]', at = '/rules?repo=bb', ORIG = '.rp-row[data-key=entry-add] form[data-ru-fix] textarea';
      const show = async (p) => { await p.waitForFunction(() => window.wdRules && document.querySelector('[data-ru-open=entry-add]')); await p.evaluate(() => document.querySelector('[data-ru-open=entry-add]').click()); await p.waitForSelector(C); };
      const p = await open(DESK, at); await show(p); await p.fill(C, '맡길 규칙'); await p.goto(BASE + at); await show(p); out.back = [await p.inputValue(C), await lines(p)];
      await p.click(GO); await p.waitForTimeout(700); await p.click(GO); await p.waitForFunction(() => document.querySelector('.ru-sent')); await p.waitForTimeout(200);
      await p.evaluate(async () => { const h = await (await fetch('/rules/list?repo=bb')).text(), t = document.createElement('template'); t.innerHTML = h.trim();
        document.querySelector('[data-ru-list]').replaceWith(t.content.querySelector('[data-ru-list]')); });
      await p.waitForTimeout(300); out.orig = await p.evaluate((s) => document.querySelector(s).value, ORIG); await show(p); out.panel = [await p.inputValue(C), await p.isDisabled(GO)];
    """)
    assert got == {"back": ["맡길 규칙", 1], "orig": "", "panel": ["", True]}


# ── 회의록 붙여넣기 ──

def test_pasted_transcript_survives_a_refusal(conn, tmp_path, monkeypatch):
    """붙여 넣은 전사 글 — 400 이면 돌아왔을 때 있고, 올라가면 없다."""
    import meetings
    real, no = meetings.handle_upload, [1]
    monkeypatch.setattr(meetings, "handle_upload", lambda form: (400, ui.page("회의록", ui.alert("못 받았다", "x", "")), None) if no and no.pop() else real(form))
    got = _drive(tmp_path, r"""
      const F = 'form[data-draft="meeting-paste"] ', C = F + 'textarea', at = '/meetings';
      const p = await open(DESK, at); await p.waitForSelector(C); await p.fill(C, '참석자 1: 안녕하세요'); await p.fill(F + '[name=title]', '주간');
      await moves(p, () => p.click(F + 'button[type=submit]')); await p.goto(BASE + at); await p.waitForSelector(C);
      out.back = [await p.inputValue(C), await p.inputValue(F + '[name=title]'), await lines(p)];
      await moves(p, () => p.click(F + 'button[type=submit]')); out.sent = await kept(p, 'meeting-paste');
    """)
    assert got == {"back": ["참석자 1: 안녕하세요", "주간", 1], "sent": None}
