"""비밀값 카드가 결정 카드 네 자리(이슈 상세·결정 판·대화 카드·세션 단계)에 서는 꼴(이슈 #20726) — 값 넣는 화면으로 가는 링크만 있고
답하는 칸이 없다. 여기에는 값이 나오지 않는다."""
import json
import os
import re
import subprocess

import pytest

import decision_panel
import decisions
import secretask
import sessionsteps
import tracker
import ui
from test_deccard_2403 import conn, live  # noqa: F401 — fixture
from test_decision_minor_2403p3 import PW, needs_browser

WHY = "시험 DB 에 붙어 표를 센다"
FIELDS = ('name="text"', 'type="file"', "data-draft", "<textarea", 'type="radio"', 'type="text"', "답 고치기", "제안대로", 'name="opt"')


@pytest.fixture(autouse=True)
def src():
    tracker.set_src("web", "seed")
    yield
    tracker.clear_src()


def _seed(conn, *kinds):  # noqa: F811
    """kinds: `s` 비밀값 카드, `o` 보기 둘, `p` 제안이 있는 보기 둘, `f` 자유 글 → (이슈 번호, 결정 번호들)."""
    iid, ids = tracker.create(conn, "카드 이슈", size="S"), []
    for n, k in enumerate(kinds):
        ids.append(secretask.ask(conn, iid, f"DB_PW{n}", WHY) if k == "s" else
                   tracker.add_decision(conn, iid, title=f"물음{n}", body="배경", options=[] if k == "f" else ["가 안", "나 안"],
                                        default_opt=1 if k == "p" else None))
    conn.commit()
    return iid, ids


def _rows(conn, iid):  # noqa: F811
    return [r for r in tracker.decisions(conn, iid)]


def _step(row, state="w"):
    d = {k: row[k] for k in ("id", "seq", "title", "body", "state", "answered_by", "answer", "options")}
    return sessionsteps._decision_body({"decision": d, "state": state, "links": [], "i": 1}, {"token": "tok", "key": "k"})


def _panel(conn, iid, rows, **kw):  # noqa: F811
    issue = tracker.get(conn, iid)
    return (decision_panel.render("tok", issue, rows, prior={}, **kw), decision_panel.go(iid, rows),
            decision_panel.lines("tok", iid, rows))


def test_cards_have_link_and_no_text_field(conn):  # noqa: F811
    iid, (did,) = _seed(conn, "s")
    rows = _rows(conn, iid)
    issue = tracker.get(conn, iid)
    form, go, lines = _panel(conn, iid, rows)
    fform, fgo, _l = _panel(conn, iid, rows, flow=True)
    places = {"detail": decisions.decision_area("tok", iid, rows, on=True), "panel": form + go + lines, "flow": fform + fgo + lines,
              "talk": decision_panel.talk_card("tok", issue, rows), "step": _step(rows[0])}
    for k, h in places.items():
        assert len(re.findall(rf'<a class="[^"]*" href="/secret/{did}"[^>]*>값 넣기</a>', h)) == 1, k
        assert "비밀값 넣기: DB_PW0" in h and WHY in h and decisions.SECRET_NOTE in h, k
        assert tracker.SECRET_PUT_LABEL not in h and tracker.SECRET_NO_LABEL not in h, k
        assert not [f for f in FIELDS if f in h], k
        assert f"/decisions/{did}/answer" not in h, k
    for k in ("panel", "flow", "talk"):                 # 밀어 두기는 있던 자리에 남는다
        assert f"/decisions/{did}/defer" in places[k], k
    assert "<form" not in form and "<form" not in fform     # 폼이면 스크립트가 주 단추 없는 폼을 「이미 답했다」로 읽는다
    assert "data-wf-pri" in go and "data-dp-go" not in go and "보낼 답" not in form


def test_mixed_panel_counts_only_other_decisions(conn):  # noqa: F811
    iid, ids = _seed(conn, "o", "s", "o")
    form, go, lines = _panel(conn, iid, _rows(conn, iid))
    assert re.findall(r'<fieldset class="dp-d" data-did="(\d+)"', form) == [str(ids[0]), str(ids[2])]
    assert f'data-secret="{ids[1]}"' in form and f'href="/secret/{ids[1]}"' in form
    assert "답하기 (결정 2 중 0)" in go and "DB_PW1" not in form[form.index("data-send"):]
    assert "글·파일로 답하기" in lines
    # 답할 결정이 하나면 하나짜리 판이다 — 기본값을 미리 고르고 그대로 보낼 수 있다
    iid, ids = _seed(conn, "s", "p")
    form, go, _l = _panel(conn, iid, _rows(conn, iid))
    assert "제안대로 답하기" in go and " disabled" not in go and 'name="note"' in form
    # 밀어 둔 비밀값 카드가 곁에 있어도 답할 결정이 주 단추다
    tracker.defer_decision(conn, ids[0], True)
    assert "제안대로 답하기" in _panel(conn, iid, _rows(conn, iid))[1]


def test_parked_decision_is_not_preset_beside_a_live_secret(conn):  # noqa: F811
    """살아 있는 것이 비밀값 카드뿐이면 밀어 둔 결정의 기본값을 켜 두지 않는다 — 주 단추 한 번에 미뤄 둔 답이 나간다."""
    iid, ids = _seed(conn, "s", "p")
    tracker.defer_decision(conn, ids[1], True)
    form, go, _l = _panel(conn, iid, _rows(conn, iid), flow=True)
    assert " disabled" in go and " checked" not in form


def test_mixed_detail_and_talk_card(conn):  # noqa: F811
    iid, ids = _seed(conn, "s", "p", "p")
    rows = _rows(conn, iid)
    area = decisions.decision_area("tok", iid, rows, on=True)
    assert re.findall(r'name="d" value="(\d+):', area) == [str(ids[1]), str(ids[2])]
    card = decision_panel.talk_card("tok", tracker.get(conn, iid), rows)
    arts = {m[1]: m[0] for m in re.finditer(r'<article [^>]*data-did="(\d+)".*?</article>', card, re.S)}
    assert 'data-kind="secret"' in arts[str(ids[0])] and " hidden>" in arts[str(ids[0])].split("<div", 1)[0]
    assert not [f for f in FIELDS if f in arts[str(ids[0])]]
    assert "2건 중 0건 골랐다" in card and "제안대로 2건 고르기" in card and "남은 3건" in card


def test_answered_secret_has_no_way_to_change(conn):  # noqa: F811
    iid, (did, other) = _seed(conn, "s", "o")
    tracker.answer_decision(conn, did, answer=f"{tracker.SECRET_IN} — 시험", answer_opt=1, by="web")
    tracker.answer_decision(conn, other, answer="1) 가 안", answer_opt=1, by="web")
    conn.commit()
    rows = _rows(conn, iid)
    assert set(decisions.fixables(conn, rows)) == {other}
    row = next(r for r in rows if r["id"] == did)
    m = decision_panel.model(row)
    art = decision_panel._card_article("tok", iid, row, m, cur=True, rest="")
    for h in (art, _step(row, "d"), decisions._decision_row("tok", row, readonly=True)):
        assert tracker.SECRET_IN in h and "답 고치기" not in h and "/secret/" not in h


_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), O = 'https://wd.test', out = { errors: [] };
const b = await chromium.launch();
async function open(card) {
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } }), log = { posts: [], card };
  await ctx.route('**/*', async (route) => {
    const q = route.request(), u = new URL(q.url()), html = (body) => route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
    if (q.method() === 'POST') {
      log.posts.push([u.pathname, [...new URLSearchParams(q.postData())].filter((x) => x[0] === 'd').map((x) => x[1])]);
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: [], fail: [] }) });
    }
    return html(u.pathname.endsWith('/talk/deccard') ? log.card : P.page.replace('@CARD@', log.card));
  });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => out.errors.push(String(e)));
  await page.goto(O + '/issues/' + P.iid + '/talk#dec');
  await page.waitForSelector('#sessionchat.dc-on');
  /* 둘째 누름 막이(600ms)를 지난 다음부터 잰다 */
  const settle = () => page.waitForTimeout(700);
  await settle();
  const cur = () => page.evaluate(() => { const a = [...document.querySelectorAll('#deccard article.dc-d')].find((x) => !x.hidden && x.offsetParent);
    return a ? a.getAttribute('data-did') : ''; });
  /* 다른 곳에서 달라졌다 — 서버가 줄 카드를 바꾸고 흐름 조각이 온 것처럼 알린다 */
  const change = async (next, decs) => { log.card = next; await page.evaluate((d) => { const f = document.querySelector('.sc-frag'); f.setAttribute('data-decs', d);
    f.innerHTML = '<div class="sc-log">' + d.split(',').map((x) => '<a data-dec="' + x + '"></a>').join('') + '</div>';
    document.getElementById('sessionchat').dispatchEvent(new Event('tk:frag')); }, decs); await settle(); };
  return { page, log, settle, cur, change };
}
const file = (page, type) => page.evaluate((t) => {
  const dt = new DataTransfer(); dt.items.add(new File(['x'], 'a.png', { type: 'image/png' }));
  const el = document.querySelector('#deccard article.dc-d:not([hidden]) a') , o = { bubbles: true, cancelable: true };
  const e = t === 'paste' ? new ClipboardEvent('paste', { ...o, clipboardData: dt }) : new DragEvent('drop', { ...o, dataTransfer: dt });
  el.dispatchEvent(e); return document.querySelectorAll('.dc-tiles>*').length; }, type);
{ /* 비밀값 카드 하나 */
  const { page, log, settle, cur, change } = await open(P.lone);
  const r = out.lone = {};
  r.form = await page.isVisible('#say');
  for (const k of ['1', '2', 'd', 'Control+Enter']) { await page.keyboard.press(k); await settle(); }
  r.drop = await file(page, 'drop'); r.paste = await file(page, 'paste');
  r.cur = await cur(); r.open = await page.isVisible('#deccard'); r.say = await page.textContent('[data-dc-say]');
  await page.click('[data-dc-fold]'); await settle(); r.folded = await page.isVisible('#say');
  await page.click('.tk-dec'); await settle(); r.back = await page.isHidden('#say') && await cur() !== '';
  r.posts = log.posts.length;
  await change(P.mixed, P.ids.join(','));
  r.fields = await page.evaluate(() => document.querySelectorAll('.dc-ans [data-dc-text]').length);
  r.hiddenRow = await page.isHidden('.dc-row');
  await page.click('[data-dc-pg="1"]'); r.next = await cur(); r.row = await page.isVisible('.dc-row'); r.formGone = await page.isHidden('#say');
}
{ /* 넣고 돌아왔다 — 카드가 걷힌다 */
  const { page, change } = await open(P.lone);
  await change('', '');
  out.filled = { card: await page.locator('#deccard:visible').count(), form: await page.isVisible('#say') };
}
{ /* 섞인 카드 — 비밀값 장은 「다음」과 「보낼 답」에 들지 않는다. 물은 차례는 보기·비밀값·보기 */
  const { page, log, settle, cur, change } = await open(P.mixed);
  const r = out.mixed = {};
  r.first = await cur();
  await page.click('[data-dc-pg="1"]'); r.second = await cur();
  for (const k of ['1', 'd', 'Control+Enter']) { await page.keyboard.press(k); await settle(); }
  r.stay = await cur(); r.sum = await page.textContent('[data-dc-sum] .t');
  await page.click('[data-dc-pg="-1"]');
  await page.click('article:not([hidden]) .dc-opt >> nth=0'); await settle();
  if (await cur() === String(P.ids[0])) { await page.click('[data-dc-step]'); await settle(); }
  r.third = await cur();
  await page.click('article:not([hidden]) .dc-opt >> nth=0'); await settle();
  if (await page.isVisible('[data-dc-step]')) { await page.click('[data-dc-step]'); await settle(); }
  r.out = await page.textContent('[data-dc-rh]'); r.rest = await page.textContent('[data-dc-sv]');
  await page.click('[data-dc-sendall]'); await settle();
  r.after = await cur();
  await page.evaluate(() => document.querySelector('.dc-outs [data-dc-now]')?.click()); await settle();
  r.posts = log.posts;
  await change(P.done, P.ids.filter((x, i) => i !== 1).join(','));
  r.answered = await page.evaluate((d) => document.querySelector('article[data-did="' + d + '"]').getAttribute('data-state'), P.ids[1]);
}
console.log(JSON.stringify(out)); await b.close();
"""


@needs_browser
def test_talk_card_script(conn, live, tmp_path):  # noqa: F811
    iid, ids = _seed(conn, "o", "s", "o")
    issue, rows = tracker.get(conn, iid), _rows(conn, iid)

    def card(rs):
        return decision_panel.talk_card("tok", issue, rs)
    gone = [dict(r, state="answered", answer=tracker.SECRET_IN, answered_at="2030-01-01T00:00:00+09:00") if r["id"] == ids[1] else r for r in rows]
    page = ('<!doctype html><meta charset="utf-8"><style>[hidden]{display:none!important}' + ui.TALK_CSS + '</style>'
            f'<div id="sessionchat" class="talk" data-iid="{iid}"><div class="sc-frag" data-decs="{",".join(map(str, ids))}"></div>'
            '<div class="sc-dockwrap"><div class="sc-midslot"></div><div class="sc-decslot">@CARD@</div><a class="tk-dec" href="#dec" hidden>결정</a>'
            '<form class="sc-form"><textarea id="say"></textarea></form></div></div>'
            '<script>window._keyActs={used:function(){}}</script>'
            f'<script>{ui.DECSEND_JS}</script><script>{ui.DECCARD_JS}</script>')
    (tmp_path / "p.json").write_text(json.dumps({"iid": iid, "ids": ids, "page": page, "lone": card([rows[1]]), "mixed": card(rows),
                                                 "done": card(gone)}), encoding="utf-8")
    js = tmp_path / "t.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    a, s, c = map(str, ids)
    assert got["errors"] == []
    lone = got["lone"]
    assert not lone["form"] and lone["open"]      # 작성 줄이 바로 밑에 서 있으면 사람이 거기에 값을 친다 — 접어야 나온다
    assert lone["folded"] and lone["back"]
    assert lone["open"] and lone["cur"] == s and "남은 1건" in lone["say"]
    assert (lone["drop"], lone["paste"], lone["posts"]) == (0, 0, 0)
    assert lone["fields"] == 1 and lone["hiddenRow"] and lone["next"] == c and lone["row"] and lone["formGone"]
    assert got["filled"] == {"card": 0, "form": True}
    mix = got["mixed"]
    assert (mix["first"], mix["second"], mix["stay"], mix["third"]) == (a, s, s, c)
    assert mix["sum"] == "2건 중 0건 골랐다" and "2건" in mix["out"] and "값 넣는 화면에서 넣는다" in mix["rest"]
    assert mix["after"] == s and [x[1] for x in mix["posts"]] == [[a, c]]
    assert mix["answered"] == "answered"
