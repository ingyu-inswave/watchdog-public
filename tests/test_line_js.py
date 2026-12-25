"""web/line.js — 머지 큐 맨 위 「무거운 시험 줄」의 누름·시트·키·새로 받은 뒤(이슈 #2669).

순수 함수 `window.esqLine`(`issueOf`·`next`·`follow`)은 node 로 부르고(`tests/test_mq_js.py` 와 같은 방식), 다른 스크립트와 맞닿는
자리(머지 큐 행에서 빠지기, 4초 받기의 `mine`, 싣는 차례)는 소스와 가짜 문서로 잰다. 주소로 온 도착은 받기 응답을 갈아 끼운 실제 브라우저로 잰다."""
import json
import subprocess

import helpers
import keytable
import line_view
import merge_band
import merge_queue
import ui
from helpers import LiveConsole
from test_decpanel_js import PW, needs_browser
from test_line_view import NOW, block, line_of
from test_merge_band import _BAND_HARNESS
from test_mq_js import _HARNESS, _node


def _call(expr):
    return _node(_HARNESS + str(ui.LINE_JS) + "\nvar L = window.esqLine;\nconsole.log(JSON.stringify(" + expr + "));")


# ── 순수 함수 ──────────────────────────────────────────────────────────────────

def test_issue_of_reads_only_the_line_hash():
    got = _call("['#line-2636', '#line', '#mq2636', '', '#line-', '#line-2636x', '#line-1234567890', 'line-2636', null].map(L.issueOf)")
    assert got == [2636, 0, 0, 0, 0, 0, 0, 0, 0]


def test_next_stops_at_both_ends():
    got = _call("[[0,'ArrowDown'],[0,'j'],[2,'ArrowDown'],[2,'k'],[2,'ArrowUp'],[0,'ArrowUp'],[-1,'ArrowDown'],[-1,'k']]"
                ".map(function(a){return L.next(['a','b','c'], a[0], a[1])})")
    assert got == [1, 1, 2, 1, 1, 0, 0, 0]
    assert _call("L.next([], -1, 'j')") == -1


_ROWS = [{"key": "ln-mq3246", "issues": [2675], "reqs": [3246, 3247]}, {"key": "ln-mq3248", "issues": [2680], "reqs": [3248]},
         {"key": "ln-1380", "issues": [2636], "reqs": []}]


def test_follow_same_key_first():
    prev = {"key": "ln-mq3248", "issues": [2680], "reqs": [3246, 3248]}
    assert _call(f"L.follow({json.dumps(prev)}, {json.dumps(_ROWS)}).key") == "ln-mq3248"
    assert _call(f"L.follow({json.dumps(dict(_ROWS[2], reqs=[]))}, {json.dumps(_ROWS)}).key") == "ln-1380"


def test_follow_goes_on_by_request_number():
    split = {"key": "ln-mq3240", "issues": [1, 2675, 2680], "reqs": [3240, 3248, 3246]}      # 첫 요청이 빠졌다 — 다음 요청이 선 행
    taken = {"key": "ln-mq3247", "issues": [2677], "reqs": [3247]}                           # 앞 행의 묶음에 탔다
    assert _call(f"[{json.dumps(split)},{json.dumps(taken)}].map(function(p){{return L.follow(p, {json.dumps(_ROWS)}).key}})") == [
        "ln-mq3248", "ln-mq3246"]


def test_follow_gives_up_when_the_test_is_gone():
    gone = {"key": "ln-1379", "issues": [2636], "reqs": []}            # 같은 이슈의 다른 시험으로 옮겨 가지 않는다
    assert _call(f"[L.follow({json.dumps(gone)}, {json.dumps(_ROWS)}), L.follow(null, []), L.follow({json.dumps(gone)}, [])]") == [
        None, None, None]


# ── 다른 스크립트와 맞닿는 자리 ─────────────────────────────────────────────────

def test_mq_leaves_the_line_rows_alone():
    src = ui.MQ_JS
    assert "!el.closest('.mq-line')" in src.split("function rows()", 1)[1].split("\n", 1)[0]
    click = src.split("closest('.mq .mq-item > .mq-row')", 1)[1].split("\n", 2)[1]
    assert "b.closest('.mq-line')" in click, click
    enter = src.split("a.matches('.mq .mq-item')", 1)[1].split("\n", 1)[0]
    assert "a.closest('.mq-line')" in enter, enter
    tidy = src.split("function tidy()", 1)[1].split("function landAbove", 1)[0]
    assert tidy.count("el.closest('.mq-line')") == 1, "겹친 id 숨기기가 시험 줄 행을 숨기면 안 된다"


def test_poll_sends_mine_only_for_an_address_mark():
    """서버는 0 아닌 `mine` 을 주소로 온 표시로 읽는다 — 서버가 스스로 고른 표시까지 되보내면 끝난 시험이 「지금 줄에 없다」가 된다."""
    harness = _BAND_HARNESS.replace("'data-mpk': 'queue'", "'data-mpk': K").replace("function run(search){", "function run(search, K, win){"
                                    ).replace(")({}, doc", ")(win, doc")
    got = _node(f"var SRC = {json.dumps(ui.MERGE_BAND_JS)};\n" + harness
                + "function asked(n){return {esqLine: {asked: function(){return n}}}}"
                  "console.log(JSON.stringify([run('', 'line', asked(2636)), run('', 'line', asked(0)), run('', 'line', {}),"
                  " run('', 'queue', asked(2636)), run('?repo=edge', 'line', asked(7))]));")
    assert got == [["/merge/bands?k=line&mine=2636"], ["/merge/bands?k=line"], ["/merge/bands?k=line"], ["/merge/bands?k=queue"],
                   ["/merge/bands?k=line&repo=edge&mine=7"]]


def test_a_new_pull_drops_the_answer_in_flight():
    """표시를 걸거나 풀면 곧바로 다시 받는다(`mp:pull`). 앞서 나간 받기의 답은 옛 표시라 버린다."""
    got = _node(f"var SRC = {json.dumps(ui.MERGE_BAND_JS)};\n" + r"""
var listeners = {}, answers = [], swapped = [], mine = 5;
var slot = {getAttribute: function(a){ return {'data-mpk': 'line', 'data-mpsrc': '/b', 'data-mppoll': '4'}[a] || null; },
            querySelectorAll: function(){ return []; }};
var doc = {visibilityState: 'visible', querySelectorAll: function(s){ return s === '.mp-slot[data-mpk]' ? [slot] : []; },
           createElement: function(){ return {set innerHTML(h){ swapped.push(h); }, content: {querySelectorAll: function(){ return []; }}}; },
           addEventListener: function(t, f){ listeners[t] = f; }, dispatchEvent: function(){}};
function fetch(u){ return new Promise(function(ok){ answers.push(function(t){ ok({ok: true, text: function(){ return t; }}); }); }); }
new Function('window', 'document', 'location', 'fetch', 'setInterval', SRC)(
  {esqLine: {asked: function(){ return mine; }}}, doc, {search: ''}, fetch, function(){});
listeners['mp:pull'](); mine = 0; listeners['mp:pull']();
answers[1]('new'); setTimeout(function(){ answers[0]('old'); setTimeout(function(){
  console.log(JSON.stringify([answers.length, swapped])); }, 5); }, 5);
""")
    assert got == [2, ["new"]]


def test_focus_in_the_line_does_not_freeze_its_refresh():
    body = ui.MERGE_BAND_JS.split("function focusAt(old)", 1)[1].split("\n  }", 1)[0]
    assert "window.esqLine&&old.getAttribute('data-mpk')==='line'" in body


def test_unread_word_matches_the_block():
    """「못 읽음」 블록에는 행이 없다 — 끝난 것으로 읽지 않게 스크립트가 머리 글로 가른다. 서버의 글과 같아야 한다."""
    assert '<span class="n num">못 읽음</span>' in line_view.block_html(None, now=0)
    assert "==='못 읽음'" in ui.LINE_JS


def test_page_loads_line_before_mq(monkeypatch):
    html = merge_queue.render_page("T")
    assert html.count(ui.LINE_JS) == 1
    assert html.index(ui.MERGE_BAND_JS) < html.index(ui.LINE_JS) < html.index(ui.MQ_JS)     # 펼친 높이를 되살린 뒤 판 자리를 잰다
    assert html.count(ui.LINE_JS) == 1 and ui.LINE_JS in merge_queue.render_page("T", show_all=True)
    monkeypatch.setattr(merge_queue, "lane_scope", lambda: "nolane")
    assert ui.LINE_JS in merge_queue.render_page("T")


def test_l_row_is_in_the_key_table():
    rows = [r for r in keytable.ROWS if "web/line.js" in r.by]
    assert [(r.keys, r.when, r.grp, r.where) for r in rows] == [(("l",), ".mq-line", "목록과 상세 칸", "머지 큐")]


# ── 주소로 온 도착 — 실제 브라우저, 받기 응답은 장면 busy 로 갈아 끼운다 ──────────────────────────────────

_LAND_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const [BASE, FILE] = process.argv.slice(2), F = JSON.parse(fs.readFileSync(FILE, 'utf8')), out = {};
const b = await chromium.launch(), wait = ms => new Promise(r => setTimeout(r, ms));
const DESK = { viewport: { width: 1280, height: 900 } }, PHONE = { viewport: { width: 390, height: 800 }, isMobile: true, hasTouch: true };
const st = pg => pg.evaluate(() => { const a = document.activeElement; return (a.closest('.mq-line .mq-item') || {}).id || a.tagName; });
const mine = pg => pg.evaluate(() => [...document.querySelectorAll('.is-mine')].map(e => e.id).join());
async function open(hash, delay, dev, first) {
  const ctx = await b.newContext(dev || DESK), pg = await ctx.newPage(); let n = 0;
  await pg.route('**/merge/bands*', async r => {
    const i = n++; if (!i) await wait(delay);
    const u = r.request().url();
    await r.fulfill({ contentType: 'text/html', body: !i && first ? F[first] : u.includes('mine=2636') ? F.mine : F.plain }).catch(() => {});
  });
  await pg.goto(BASE + '/merge' + hash); return pg;
}
const marked = pg => pg.waitForFunction(() => document.querySelector('.is-mine'), null, { timeout: 9000 }).then(() => wait(80));
const again = async pg => { await pg.evaluate(() => { window._old = document.querySelector('.mp-slot[data-mpk=line]'); document.dispatchEvent(new Event('mp:pull')); });
  await pg.waitForFunction(() => window._old !== document.querySelector('.mp-slot[data-mpk=line]'), null, { timeout: 9000 }); await wait(50); };
const jobs = {
  async normal() { const pg = await open('#line-2636', 900); await marked(pg); return st(pg); },
  async typing() {      // 늦은 답이 검색 칸의 초점을 뺏지 않고, 닫은 뒤에도 뒤늦게 끌고 가지 않는다
    const pg = await open('#line-2636', 2000); await pg.keyboard.press('Control+k'); await wait(400); await pg.keyboard.type('abc');
    await marked(pg); await pg.keyboard.type('def');
    const v = await pg.evaluate(() => document.activeElement.value);
    await pg.keyboard.press('Escape'); await pg.keyboard.press('Escape'); await wait(200); await again(pg);
    return [v, await st(pg) === 'ln-10', await mine(pg)]; },
  async overlay() {     // 누름 없이 열린 겹창(다른 스크립트가 연 것)도 덮지 않는다
    const pg = await open('#line-2636', 1500);
    await pg.evaluate(() => { const d = document.createElement('dialog'); d.innerHTML = '<input>'; document.body.append(d); d.showModal(); });
    await marked(pg); const on = await st(pg); await pg.evaluate(() => { const d = document.querySelector('dialog[open]'); d.close(); document.activeElement.blur(); }); await again(pg);
    return [on, await st(pg)]; },
  async wheel() { const pg = await open('#line-2636', 1500); await pg.mouse.move(700, 500); await pg.mouse.wheel(0, 40); await marked(pg); return [await st(pg), await mine(pg)]; },
  async pointer() { const pg = await open('#line-2636', 1500); await pg.mouse.click(700, 8); await marked(pg); return st(pg); },
  async unread() { const pg = await open('#line-2636', 50, DESK, 'unread'); await wait(600); const a = await st(pg); await again(pg); return [a, await st(pg)]; },
  async relink() {      // 머지 행을 고른 뒤 같은 이슈의 링크를 다시 누른다
    const pg = await open('#line-2636', 50); await marked(pg);
    await pg.evaluate(() => { history.replaceState(history.state, '', '#mq5'); const a = document.createElement('a'); a.href = '#line-2636'; a.id = 'relink'; a.textContent = 'x';
      document.querySelector('.mq-folds').append(a); document.activeElement.blur(); });
    const n = await st(pg); await pg.click('#relink'); await wait(500); return [n, await st(pg)]; },
  async sheet() {       // 시트를 닫아 돌아온 것은 새 도착이 아니다(mq.js 시트가 조각을 바꾼 채 뒤로)
    const pg = await open('#line-2636', 50, PHONE); await marked(pg); await pg.tap('#ln-mq3254 .ln-row'); await wait(450);
    await pg.evaluate(() => history.replaceState(history.state, '', '#mq5')); await pg.goBack(); await wait(900); return [await pg.evaluate(() => location.hash), await st(pg)]; },
  async queue() {       // 이 쪽에 그 요청의 행이 없다
    const url = pg => pg.evaluate(() => location.pathname + location.search + location.hash), r = [];
    let pg = await open('', 50); await wait(500); await pg.click('#ln-mq3254 .ln-row'); await pg.click('.ln-det a.ln-q'); await wait(900); r.push(await url(pg));
    pg = await open('', 50, PHONE); await wait(500); await pg.tap('#ln-mq3254 .ln-row'); await wait(450); await pg.tap('.sheet a.ln-q'); await wait(900); r.push(await url(pg));
    return r; },
};
await Promise.all(Object.entries(jobs).map(async ([k, f]) => { out[k] = await f().catch(e => String(e).slice(0, 300)); }));
await b.close(); console.log(JSON.stringify(out));
"""


@needs_browser
def test_landing_in_a_browser(tmp_path):
    """`#line-2636` — 답이 늦어도 그 행에 서되, 사람이 그 사이 다른 일을 시작했으면 끌고 가지 않는다. 표시는 남는다."""
    line = line_of("busy")

    def frag(inner):
        return '<div class="mp-batch">' + merge_band._line_wrap(inner, True, None) + "</div>"
    mark = block(line, mine=2636, asked=True)
    row = next(r for r in line["waiting"] if 2636 in r["issue_ids"])
    mark, plain = (h.replace(row["key"], "ln-10") for h in (mark, block(line)))      # 장면의 실행 번호 대신 고정 이름
    data = tmp_path / "frags.json"
    data.write_text(json.dumps({"mine": frag(mark), "plain": frag(plain), "unread": frag(line_view.block_html(None, now=NOW))}), encoding="utf-8")
    js = tmp_path / "land.mjs"
    js.write_text(_LAND_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as lc:
        p = subprocess.run(["node", str(js), lc.base, str(data)], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got == {
        "normal": "ln-10", "typing": ["abcdef", False, "ln-10"], "overlay": ["INPUT", "BODY"], "wheel": ["BODY", "ln-10"], "pointer": "BODY",
        "unread": ["BODY", "ln-10"], "relink": ["BODY", "ln-10"], "sheet": ["#line-2636", "ln-mq3254"],
        "queue": ["/merge?repo=all&all=1&at=3254#mq3254"] * 2}
