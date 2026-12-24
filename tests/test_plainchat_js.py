"""web/plainchat.js 의 순수 판단(이슈 #20544) — 주소 짓기, 질의 잇기, 임시저장 꼴, 보내기 열쇠.

`tests/test_myreq_js.py` 와 같은 방식이다: node 에 최소 가짜 `window`·`document` 를 두고 실어 `wdPlain._p` 를 부른다(뿌리 `#pc` 가 없으면
화면 붙이기는 건너뛴다). node 가 없으면 건너뛴다."""
import json
import os
import shutil
import subprocess

import pytest

import defaults
import helpers
import plainchat
import plainpage
import tracker
import ui


def call(expr, pre=""):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — plainchat.js 동작 검사를 건너뛴다")
    js = ("var window={crypto:globalThis.crypto};var document={getElementById:function(){return null}};" + pre + "\n" + str(ui.PLAINCHAT_JS)
          + "\nvar P=window.wdPlain._p;\nconsole.log(JSON.stringify(" + expr + "));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_item_url_fills_only_the_number_slot():
    assert call("[P.itemUrl('/talk/0',12),P.itemUrl('/w0/0x/talk/0',7),P.itemUrl('/b/issues/0/talk?wdiw=1',20544)]") \
        == ["/talk/12", "/w0/0x/talk/7", "/b/issues/20544/talk?wdiw=1"]


def test_id_of_reads_back_the_path():
    assert call("[P.idOf('/b/talk/12','/b/talk/0'),P.idOf('/b/talk','/b/talk/0'),P.idOf('/b/talk/','/b/talk/0'),P.idOf('/b/talk/list','/b/talk/0')]") \
        == [12, 0, 0, 0]


def test_list_url_carries_only_the_peeked_repo():
    assert call("[P.listUrl('/talk/list',{q:'a b&',arch:true,before:'2026-12-18T10:00:00,5'},'?repo=all&q=old&session=x'),P.listUrl('/talk/list',{},'')]") \
        == ["/talk/list?q=a%20b%26&arch=1&before=2026-12-18T10%3A00%3A00%2C5&repo=all", "/talk/list"]


def test_keep_search_drops_what_belongs_to_one_chat():
    assert call("[P.keepSearch('?q=a&session=x&before=c&repo=all',false),P.keepSearch('?arch=1',false),P.keepSearch('',true)]") \
        == ["?q=a&repo=all", "", "?arch=1"]


def test_draft_round_trip_and_fourteen_days():
    day = 86400000
    assert call(f"[P.draftUnpack(P.draftPack({{t:'글',r:'edge',n:'abcd-1234'}},1000),1000+13*{day}),"
                f"P.draftUnpack(P.draftPack({{t:'글'}},1000),1001+14*{day}),P.draftUnpack('깨진',0),P.draftUnpack(null,0)]") \
        == [{"t": "글", "r": "edge", "n": "abcd-1234"}, None, None, None]


def test_draft_carries_file_names_and_model_only_when_present():
    """붙인 파일 이름 `f` 와 고른 모델 `m`·`e` 는 있을 때만 싣는다(이슈 #20544 판 7 고침) — 되살리지 못한 파일을 사람에게 말하는 근거다."""
    assert call("P.draftUnpack(P.draftPack({t:'글',n:'abcd-1234',f:['a.txt','b.log'],m:'sonnet',e:'high'},1),1)") \
        == {"t": "글", "r": "", "n": "abcd-1234", "f": ["a.txt", "b.log"], "m": "sonnet", "e": "high"}
    assert call("P.draftUnpack(P.draftPack({t:'글',e:'max'},1),1)") == {"t": "글", "r": "", "n": "", "m": "", "e": "max"}      # effort 만 골라도 남는다
    assert call("Object.keys(JSON.parse(P.draftPack({t:'글',f:[]},1))).join()") == "t,at,r,n"
    assert call("P.draftUnpack(JSON.stringify({t:'',at:1,f:[3,'',null,'x']}),1).f") == ["x"]


def test_draft_refuses_a_broken_key():
    assert call("P.draftUnpack(JSON.stringify({t:'글',at:1,n:'a b'}),1).n") == ""


def test_only_the_draft_of_the_sent_key_is_ours_to_erase():
    """새 대화의 임시저장 자리는 탭이 몇이든 하나다 — 보낸 열쇠와 다른 열쇠의 글은 다른 탭이 그 뒤에 쓴 것이라 안 지운다. 없거나 낡았으면 지킬 것이 없다."""
    raw = "P.draftPack({t:'다른 탭의 글',n:'key-of-tab-B'},1000)"
    assert call(f"[P.draftMine({raw},'key-of-tab-A',1000),P.draftMine({raw},'key-of-tab-B',1000),P.draftMine(null,'key-of-tab-A',1000),"
                f"P.draftMine({raw},'key-of-tab-A',1001+14*86400000)]") == [False, True, True, True]


@pytest.mark.parametrize("pre", ["", "window.crypto=undefined;"])
def test_nonce_is_what_the_server_takes(pre):
    a, b = call("[P.newNonce(),P.newNonce()]", pre)
    assert a != b and plainchat.NONCE_RE.fullmatch(a) and plainchat.NONCE_RE.fullmatch(b)


# ── 밖에서 온 시작(이슈 #20544 판단 3·47) — 화면 동작은 `tests/live/talk-start.mjs` 가 사본 콘솔에서 잰다 ─────────────

def test_arrive_takes_the_hash_and_the_session_storage_text_and_never_a_query():
    """`/talk#new`(빠른 액션·Shift+N)와 `sessionStorage['wd.talk.prefill']`(검색 창)만 받는다. 글을 주소 질의로 받지 않는다(접근 기록에 남는다)."""
    js = str(ui.PLAINCHAT_JS)
    block = js[js.index("function arrive()"):js.index("arrive();\n  window.wdPlain")]
    assert "sessionStorage.getItem('wd.talk.prefill')" in block and "sessionStorage.removeItem('wd.talk.prefill')" in block
    assert "location.hash === '#new'" in block and "URLSearchParams" not in block and "location.search)" not in block.replace("location.pathname + location.search)", "")
    assert "Date.now() - o.t < 120000" in block                              # 2분 지난 글은 버린다
    assert "repo && !setRepo(repo)" in block and "say(" in block            # 옮긴 글이 저장소를 실었으면 폴더를 맞추고, 못 맞추면 말한다(이슈 #20636)
    assert "fresh();" in block and "setSelectionRange" in block            # 새 대화 칸으로 가 커서를 글 끝에 둔다
    assert "submit" not in block and "requestSubmit" not in block and "sendBtn" not in block      # 보내지 않는다
    assert "addEventListener('hashchange'" in js                            # 이미 /talk 에 있을 때(빠른 액션·검색 창)도 같은 길


def test_search_window_hands_its_text_over_through_session_storage():
    """검색 창 바닥의 「새 대화로 보내기」 — 글이 있을 때만 서고, 글은 sessionStorage 로, 이동은 `/talk#new`(글 없는 주소)다."""
    import os
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "searchwin.js"), encoding="utf-8").read()
    assert 'data-act="talk-new" hidden>' in js and "새 대화로 보내기</button>" in js
    body = js[js.index("P.toTalk = function(){"):js.index("P.foot = function(){")]
    assert "sessionStorage.setItem('wd.talk.prefill', JSON.stringify({ t: Date.now(), q: q }))" in body and "this.leave('/talk#new', false)" in body
    assert "?q=" not in body and "encodeURIComponent" not in body and "\\?" not in body
    assert "tb.hidden = !this.st.q.trim()" in js and "k === 'talk-new'" in js
    # 폰 이력 칸(수리 2) — 틀 밖 문서는 그 칸 자리에서 옮겨(replace) 칸이 더 안 쌓이고, 틀 속(폰 단계 껍데기)은 종전 길이다
    assert "had && window.parent === window" in body and "location.replace(" in body and body.index("location.replace(") < body.index("this.leave('/talk#new', false)")


# ── 열면 고른 행이 보이는 자리(이슈 #20544 판단 56) — 사본 콘솔에서 재는 장면은 보고서의 「수리 1」 ─────────────────────

def test_selected_row_is_followed_until_the_person_scrolls():
    """첫 맞춤 한 번으로는 셸 배치·목록 갈아 끼우기·칸 크기 바뀜이 자리를 밀어 간다. 사람이 굴리기 전까지는 그때마다 다시 맞춘다."""
    js = str(ui.PLAINCHAT_JS)
    assert "var follow = true;" in js and "function settle() { if (follow) reveal(); }" in js
    assert "new ResizeObserver(settle).observe(rowsEl)" in js                          # 칸 크기가 바뀔 때
    put = js[js.index("function put(l, keep)"):js.index("/* keep=false 는")]
    assert "settle();" in put and put.index("settle();") > put.index("rowsEl.appendChild(l)")      # 목록을 갈아 끼운 뒤
    for ev in ("'wheel'", "'touchstart'", "'pointerdown'"):
        assert ev in js[js.index("var follow = true;"):js.index("function mark()")]       # 사람이 굴리면 그만
    assert "window.addEventListener('keydown', function () { follow = false; }, true)" in js
    pop = js[js.index("addEventListener('popstate'"):js.index("frame.addEventListener('load'")]
    assert "follow = true;" in pop and "reveal();" in pop                                # 뒤로·앞으로 가면 다시 따라간다


def test_rows_scroll_leaves_a_margin_around_the_revealed_row():
    """`scrollIntoView({block:'nearest'})` 는 여백이 0 이라 행 바닥이 칸 가장자리에 붙어 반올림 한 자락에 가려진다 — scroll-padding 이 막는다."""
    import os
    css = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "plainchat.css"), encoding="utf-8").read()
    rule = css[css.index("#pc .pc-rows{"):]
    rule = rule[:rule.index("}") + 1]
    assert "scroll-padding:8px 0 16px" in rule


def test_put_does_not_redeclare_the_stamp_name():
    js = str(ui.PLAINCHAT_JS)
    put = js[js.index("function put(l, keep)"):js.index("/* keep=false 는")]
    assert put.count("var at ") + put.count(", at = ") == 1 and "fidAt" in put          # data-at 와 초점 자리가 이름을 나눠 쓰지 않는다


def test_stale_from_is_cut_not_kept():
    """거둔 대화가 그새 다시 보내졌거나 되돌려져 서버가 409 로 거절하면(`from` 이 낡았다) 그 번호를 끊는다 — 안 끊으면 다음 보내기도 같은 `from` 이 실려 계속 409 라
    새 대화 칸이 막힌다(이슈 #20544, Task 11b 리뷰 I1). `from` 을 실은 요청의 409 만 해당한다 — 다른 거절(400·500)이나 `from` 없는 요청은 그대로 둔다."""
    assert call("[P.fromGone(409,5),P.fromGone(409,0),P.fromGone(400,5),P.fromGone(500,5),P.fromGone(200,5),P.fromGone(undefined,5)]") \
        == [True, False, False, False, False, False]


def test_an_open_chat_refetches_the_list_when_the_watched_repo_changes():
    """`/talk` 는 web/scope.js 가 본문째 다시 받고, `/talk/<번호>` 는 이 화면이 `wd:scope` 를 듣고 목록만 다시 받는다 — 둘이 겹쳐 받지 않는다."""
    js = str(ui.PLAINCHAT_JS)
    block = js[js.index("addEventListener('wd:scope'"):][:200]
    assert "if (!idOf(location.pathname, item)) return;" in block and "get(false)" in block
    assert call("[P.idOf('/talk','/talk/0'),P.idOf('/talk/12','/talk/0')]") == [0, 12]


# ── 번호 없는 행(관제소 밖에서 연 세션, 이슈 #20544 판 2) — 눌러 보는 동작은 사본 콘솔에서 브라우저로 쟀다 ─────────────

def _js():
    return str(ui.PLAINCHAT_JS)


def test_a_row_without_a_number_is_pressed_through_post_and_never_followed_as_a_link():
    """폰도 링크를 따라가지 않는다 — 단계 이동이 링크를 잇기 전에 `POST /talk/open` 으로 번호를 만들어야 한다. 그래서 폰 분기(`coarse()`) 앞이다."""
    js = _js()
    click = js[js.index("root.addEventListener('click'"):js.index("else if (t.hasAttribute('data-pc-new')) fresh();")]
    assert click.index("t.hasAttribute('data-sid')") < click.index("if (coarse() && !wide()) return;")
    assert "e.preventDefault(); adopt(t); return;" in click
    adopt = js[js.index("function adopt(a) {"):js.index("function older(btn) {")]
    assert "root.getAttribute('data-open')" in adopt and "&sid=' + encodeURIComponent(sid)" in adopt and "fe.token.value" in adopt
    assert "inflight[sid]" in adopt and "aria-busy" in adopt                           # 두 번 눌러도 한 번, 누르는 동안 행은 바쁘다
    assert adopt.index("if (born[sid])") < adopt.index("fetch(")                       # 번호를 받은 뒤 목록이 갈리기 전에 또 눌러도 다시 만들지 않는다
    assert adopt.index("open(+o.id)") < adopt.index("refresh();")                      # 받은 번호로 연 뒤 목록을 다시 받는다
    assert "nope(" in adopt and "removeAttribute('aria-busy')" in adopt               # 실패하면 까닭을 말하고 행은 그대로다
    assert "if (!(e && e.server)) refresh();" in adopt                                 # 서버가 안 된다고 하면 다시 안 읽는다 — 답을 못 받았을 때만


def test_the_filter_top_hit_and_the_selected_mark_do_not_take_a_row_without_a_number_for_zero():
    js = _js()
    assert "if (a.hasAttribute('data-sid')) adopt(a); else open(a.getAttribute('data-id'));" in js
    mark = js[js.index("function mark() {"):js.index("function show(id) {")]
    assert "if (i && i === sel)" in mark                                                # 번호 없는 행(0)이 「고른 것 없음」(0)과 같지 않다


def test_focus_and_place_survive_the_swap_when_a_row_gets_its_number():
    js = _js()
    assert "function rowKey(x)" in js and "born[sid]" in js
    put = js[js.index("function put(l, keep) {"):js.index("/* 계정 여유")]
    assert "rowKey(f)" in put and "rowFor(fid)" in put and "rowFor(a.id)" in put
    assert "adopting > 0" in js[js.index("function rowsBusy()"):js.index("function later()")]      # 누르는 동안 목록을 갈아 끼우지 않는다
    assert "adopt: adopt" in js


def test_the_failure_line_template_stands_above_the_list():
    html = plainpage._stale()
    assert '<template id="pc-nope">' in html and "data-pc-open-err" in html and "data-pc-why" in html


# ── 모델 판 — 진짜 브라우저 ──────────────────────────────────────────────────

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

_PANEL = r"""
import { chromium } from '__PW__';
const [BASE, KIND, DRAFT] = process.argv.slice(2), phone = KIND === 'phone', out = { errs: [] };
const b = await chromium.launch();
const c = await b.newContext(phone ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } : { viewport: { width: 1280, height: 832 } });
const p = await c.newPage(); p.setDefaultTimeout(15000);
p.on('pageerror', (e) => out.errs.push(String(e)));
let sent = null;
await c.route('**/talk/new', (r) => { sent = r.request().postData(); return r.fulfill({ status: 409, contentType: 'application/json', body: '{"ok":false,"error":"시험"}' }); });
if (DRAFT) await c.addInitScript((d) => { if (!localStorage.getItem('talk:draft:new')) localStorage.setItem('talk:draft:new', JSON.stringify({ t: '글', at: Date.now(), r: 'none', n: 'nonce-0001', ...JSON.parse(d) })); }, DRAFT);
const pan = p.locator(phone ? '.sheet .pc-pan' : '.pc-pan.pc-pop');
const hit = (l) => (phone ? l.tap() : l.click());
const open = async () => { if (phone) { await hit(p.locator('.pc-opt')); await hit(pan.locator('[data-pc-model]')); } else await hit(p.locator('.pc-fact[data-pc-model]')); await pan.locator('.pc-seg').waitFor(); };
const look = () => p.evaluate((sel) => { const d = document.querySelector(sel), q = (s) => [...d.querySelectorAll(s)], f = document.querySelector('[data-pc-form]');
  return { m: q('[data-model][aria-checked=true]').map((x) => x.dataset.model), e: q('[data-effort][aria-checked=true]').map((x) => x.dataset.effort), off: q('[data-effort]:disabled').map((x) => x.dataset.effort),
    note: q('[data-pc-note]')[0].textContent, form: [f.elements.model.value, f.elements.effort.value], line: document.querySelector('#pc-new [data-pc-v=model]').textContent, src: document.querySelector('#pc-new [data-pc-v=src]').textContent }; },
  phone ? '.sheet .pc-pan' : '.pc-pan.pc-pop');
const model = (m) => hit(pan.locator(`[data-model="${m}"]`)), effort = (e) => hit(pan.locator(`[data-effort="${e}"]`));
const send = async () => { sent = null; await p.locator('#pc-text').fill('글'); await hit(p.locator('[data-pc-send]')); await p.locator('[data-pc-msg]:not([hidden])').waitFor();
  const v = (k) => new RegExp(`name="${k}"\\r\\n\\r\\n([^\\r]*)`).exec(sent)[1]; return [v('model'), v('effort')]; };
const shut = async () => { await p.keyboard.press('Escape'); await pan.waitFor({ state: 'hidden' }); };
await p.goto(BASE + '/talk');
await p.locator('#pc-text').waitFor();
__SCENE__
await b.close();
console.log(JSON.stringify(out));
"""


def _panel(tmp_path, kind, scene, draft=None):
    js = tmp_path / "panel.mjs"
    js.write_text(_PANEL.replace("__PW__", helpers.pw_stage_off(PW)).replace("__SCENE__", scene), encoding="utf-8")
    with helpers.LiveConsole() as c:
        p = subprocess.run(["node", str(js), c.base, kind, json.dumps(draft) if draft else ""], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got.pop("errs") == []
    return got


@pytest.fixture
def setting():
    def put(**kv):
        conn = tracker.connect()
        try:
            for k, v in kv.items():
                defaults.put(conn, k.replace("__", "."), v)
        finally:
            conn.close()
    put(launch__model="opus", launch__effort="high")
    return put


@needs_browser
@pytest.mark.parametrize("kind", ["desk", "phone"])
def test_model_and_effort_are_picked_apart(tmp_path, setting, kind):
    """고르면 바로 적용되고 판은 열려 있다. 안 고른 쪽은 빈 글로 가고, 처음 값을 다시 고르면 빈 글로 돌아온다."""
    got = _panel(tmp_path, kind, """
      await open(); out.first = await look();
      await model('sonnet'); out.model = await look();
      await model('opus'); await effort('max'); out.effort = await look();
      await model('fable'); out.both = await look();
      await model('opus'); await effort('high'); out.back = await look();
      out.fits = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('.pc-seg')].every((s) => s.scrollWidth <= s.clientWidth));
      out.small = await pan.locator('button').evaluateAll((l) => Math.min(...l.map((x) => x.getBoundingClientRect().height)));
      await model('sonnet'); await shut(); out.sent = await send();
    """)
    assert got["first"] == {"m": ["opus"], "e": ["high"], "off": [], "note": "", "form": ["", ""], "line": "Opus · high", "src": "세션 발사 기본값"}
    assert got["model"] == {**got["first"], "m": ["sonnet"], "form": ["sonnet", ""], "line": "Sonnet · high", "src": "이 대화에만"}
    assert got["effort"] == {**got["first"], "e": ["max"], "form": ["", "max"], "line": "Opus · max", "src": "이 대화에만"}
    assert (got["both"]["form"], got["both"]["line"]) == (["fable", "max"], "Fable · max")
    assert got["back"] == got["first"]
    assert got["fits"] and got["small"] >= (44 if kind == "phone" else 32)
    assert got["sent"] == ["sonnet", ""]


@needs_browser
def test_effort_cells_by_keyboard(tmp_path, setting):
    """← → 는 옆 단계를 바로 고르고, ↑ ↓ 는 effort 칸을 한 자리로 친다. Esc 는 판을 닫고 단추로 돌아간다."""
    got = _panel(tmp_path, "desk", """
      const at = () => p.evaluate(() => { const a = document.activeElement; return a.dataset.model || a.dataset.effort || a.className; });
      await p.locator('.pc-fact[data-pc-model]').focus(); await p.keyboard.press('Enter'); await pan.waitFor(); out.at = [await at()];
      for (const k of ['ArrowUp', 'ArrowRight', 'ArrowRight', 'ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowDown', 'Enter']) { await p.keyboard.press(k); out.at.push(await at()); }
      out.end = await look();
      await p.keyboard.press('Escape'); await pan.waitFor({ state: 'detached' }); out.after = await at();
    """)
    assert got["at"] == ["opus", "high", "xhigh", "max", "low", "max", "opus", "sonnet", "sonnet"]
    assert got["end"]["form"] == ["sonnet", "max"] and "pc-fact" in got["after"]


@needs_browser
@pytest.mark.parametrize("draft,form", [({"m": "opus", "e": "max"}, ["opus", "max"]), ({"m": "gone", "e": "max"}, ["", "max"]),
                                        ({"m": "sonnet", "e": ""}, ["sonnet", ""]), ({"m": "", "e": "low"}, ["", "low"]), ({"m": "gone", "e": "huge"}, ["", ""])])
def test_draft_brings_model_and_effort_back_apart(tmp_path, setting, draft, form):
    """옛 임시저장의 짝도 되살아난다. 목록에서 사라진 쪽만 처음 값이다. 되살리기는 보내기 열쇠를 바꾸지 않는다."""
    got = _panel(tmp_path, "desk", "await open(); out.now = await look(); out.n = await p.evaluate(() => document.querySelector('[name=nonce]').value);", draft)
    assert got["now"]["form"] == form and got["n"] == "nonce-0001"
    assert (got["now"]["m"], got["now"]["e"]) == ([form[0] or "opus"], [form[1] or "high"])


@needs_browser
@pytest.mark.parametrize("kind", ["desk", "phone"])
def test_levels_the_model_does_not_take(tmp_path, setting, monkeypatch, kind):
    """안 받는 단계는 흐려지고 안내가 선다. 고른 값은 지우지 않아 다른 모델로 가면 그대로 선다. 기본 구동기가 안 받는 모델은 무엇으로 뜨는지 말한다."""
    helpers.fake_driver(monkeypatch, tmp_path)
    setting(driver__on="both", driver__default="api", launch__effort="max")
    got = _panel(tmp_path, kind, """
      await open(); out.first = await look();
      await model('fake-big'); out.big = await look();
      await model('opus'); out.opus = await look();
      out.fits = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
      await effort('low'); out.low = await look();
    """)
    off = ["medium", "high", "xhigh", "max"]                  # fake-small 은 low 만 받는다
    assert got["first"] == {"m": ["fake-small"], "e": ["low"], "off": off, "note": "", "form": ["", ""], "line": "fake-small · low", "src": "「API」 구동기 기본값"}
    assert got["big"] == {**got["first"], "m": ["fake-big"], "e": [], "off": ["medium", "xhigh", "max"], "note": "이 모델은 max 를 안 받아 high 로 돈다", "form": ["fake-big", ""],
                          "line": "fake-big · high", "src": "이 대화에만"}
    assert got["opus"]["note"] == "기본 구동기 API 가 이 모델을 안 받아 fake-small 로 뜬다. 이 모델은 max 를 안 받아 low 로 돈다"
    assert (got["opus"]["m"], got["opus"]["line"], got["fits"]) == (["opus"], "fake-small · low", True)
    assert (got["low"]["e"], got["low"]["form"], got["low"]["line"]) == (["low"], ["opus", "low"], "fake-small · low")


@needs_browser
def test_default_cell_when_the_setting_has_no_effort(tmp_path, setting):
    setting(launch__effort="-")
    got = _panel(tmp_path, "desk", "await open(); out.a = await look(); await effort('low'); out.b = await look(); await effort('-'); out.c = await look();")
    assert (got["a"]["e"], got["a"]["line"], got["b"]["form"]) == (["-"], "Opus", ["", "low"]) and got["c"] == got["a"]
    old = _panel(tmp_path, "desk", "await open(); out.a = await look();", {"m": "opus", "e": "-"})      # 옛 판은 「-」 를 그대로 적었다
    assert (old["a"]["form"], old["a"]["e"]) == (["opus", ""], ["-"])
