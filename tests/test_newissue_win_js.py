"""새 이슈 창 속(이슈 #20485 판 2 3-1) 작업 3 — `web/newissue.js` 의 DOM 없는 조각과 못 받음 몸을 node 위에서 잰다.

설계서 `specs/2026-12-18-newissue-popup-design.md` 9·10·13절."""
import json
import shutil
import subprocess

import pytest

import ui


def _run(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — newissue.js 검사를 건너뛴다")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _pure(expr):
    return _run("var W = {}; (new Function('window', 'document', %s))(W, undefined);"
                "console.log(JSON.stringify(W.WdNewIssuePure.%s));" % (json.dumps(ui.NEWDRAFT_JS + ui.NEWISSUE_JS), expr))


R = {"issue": 42, "title": "가" * 45, "talk": "/issues/42/talk"}


@pytest.mark.parametrize("kind,n,where,line,href,label", [
    ("save", 0, False, "담았다 · 세션은 띄우지 않았다", "/issues/42", "열기"),
    ("save", 2, True, "담았다 · 세션은 띄우지 않았다 · 첨부 2 · 보던 화면 적음", "/issues/42", "열기"),
    ("launch", 0, False, "세션을 띄웠다 — 띄우기 기본값(opus · high)", "/issues/42/talk", "대화 열기"),
    ("waiting", 0, False, "담았다 · API 자리가 나면 세션을 띄운다", "/issues/42", "이슈 열기"),
    ("refine", 0, False, "담았다 · 다듬는 세션이 돈다. 다 다듬으면 원 이슈는 닫히고 새 이슈가 선다", "/issues/42", "열기"),
    ("toclaude", 0, False, "담았다 · 처리 주체를 클로드로 맡겼다", "/issues/42", "열기"),
    ("failclose", 3, False, "담겼다 — 파일 3개는 못 올렸고 세션은 띄우지 않았다", "/issues/42", "이슈 열기"),
])
def test_done_lines_second_line_is_never_cut(kind, n, where, line, href, label):
    got = _pure(f"doneLines({json.dumps(kind)}, {json.dumps(R)}, {n}, {json.dumps(where)}, 'opus · high')")
    assert got["line"] == line and "…" not in got["line"]
    assert (got["href"], got["label"]) == (href, label)
    assert got["head"] == "#42 「" + "가" * 40 + "…」"                      # 제목만 40자에서 자른다


def _expr(expr):
    """`P` 가 순수 조각인 식 하나."""
    return _run("var W = {}; (new Function('window', 'document', %s))(W, undefined); var P = W.WdNewIssuePure;"
                "console.log(JSON.stringify(%s));" % (json.dumps(ui.NEWDRAFT_JS + ui.NEWISSUE_JS), expr))


def test_done_lines_agent_word_follows_driver():
    got = _pure("doneLines('toclaude', %s, 0, false, '', '세션')" % json.dumps(R))
    assert got["line"] == "담았다 · 처리 주체를 세션으로 맡겼다"


def test_swap_ok_only_for_an_untouched_form():
    r = _expr("""[{text: '', files: 0, mode: 'edit'}, {text: '  ', files: 0, mode: 'edit'}, {text: '글', files: 0, mode: 'edit'},
      {text: '', files: 1, mode: 'edit'}, {text: '', files: 0, mode: 'edit', composing: true}, {text: '', files: 0, mode: 'sending'},
      {text: '', files: 0, mode: 'fail'}].map(P.swapOk)""")
    assert r == [True, True, False, False, False, False, False]


def test_mark_lifetime_is_one_hour():
    assert _expr("[P.sendsOf({at: 5, title: 'a'}, 9).length, P.sendsOf(null, 9), P.sendsOf([{at: 5}, null], 5 + 14 * 86400000), P.sending({up: 0}, 9), P.sending({up: 5}, 9), P.sending({up: 5}, 90005)]") \
        == [1, [], [], False, True, False]
    assert _expr("[P.grew('hello', 'hel'), P.grew('hel ', 'hel'), P.grew('다른 글', 'hel'), P.grew(null, 'hel')]") == [True, True, False, False]
    r = _expr("[P.fresh(1000, 1000), P.fresh(1000, 1000 + 3599999), P.fresh(1000, 1000 + 3600000), P.fresh(0, 5), P.fresh(2000, 1000), P.MARK_TTL_MS]")
    assert r == [True, True, False, False, False, 3600000]


def test_mid_name_keeps_last_12_in_the_window():
    head, tail = _pure("midName('Screenshot_20261202_213801_Chrome.jpg', 12)")
    assert tail == "1_Chrome.jpg" and head + tail == "Screenshot_20261202_213801_Chrome.jpg"


def test_fail_short_and_launch_now():
    assert _pure("failShort(7, 'launch')") == "#7 은 담겼고 세션은 아직 띄우지 않았다"
    assert "못 올린 파일은 위 첨부 줄에 있다" in _pure("failShort(7, 'save')")
    assert _pure("launchNow('세션은 설정의 띄우기 기본값(지금 opus · high)으로 뜨고')") == "opus · high"


_FAKE = r"""
var store = {'wd-new-draft': '앞서 쓰던 제목\n본문 <b>'};
function El(){ var e = {innerHTML: '', listeners: {}, addEventListener: function(k, f){ (this.listeners[k] = this.listeners[k] || []).push(f); },
  closest: function(){ return null; }, querySelector: function(){ return null; }, contains: function(){ return false; }}; return e; }
var slot = El();
var document = {addEventListener: function(){}, createElement: function(){ return El(); }, querySelector: function(){ return null; }, body: El()};
var window = {document: document, sessionStorage: {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = v; },
  removeItem: function(k){ delete store[k]; }}, FormData: function(){}, fetch: function(){ return Promise.reject(new Error('down')); }};
(new Function('window', 'document', SRC))(window, document);
window.WdNewIssue.attach(slot, {base: '', back: function(){ return '/merge'; }, q: '', close: function(){}, doc: document});
var first = slot.innerHTML;
setTimeout(function(){ console.log(JSON.stringify({first: first, after: slot.innerHTML})); }, 20);
"""


def test_attach_shows_loading_then_load_error_with_the_kept_draft():
    got = _run(_FAKE.replace("SRC", json.dumps(ui.NEWDRAFT_JS + ui.NEWISSUE_JS)))
    assert "새 이슈 창을 받는 중" in got["first"] and "progress_activity" in got["first"]
    after = got["after"]
    assert "새 이슈 양식을 받지 못했다 — 연결을 확인한다" in after
    assert "다시 받기" in after and "replay" in after and "글 복사" in after and "data-niw-reload" in after
    assert "앞서 쓰던 제목\n본문 &lt;b&gt;" in after and "readonly" in after
    assert "이슈 화면에서 열기" not in after                                   # 셋째 길은 걷었다(설계서 4절)


_LEFT = r"""
var asked = [];
function open(store, q, resp){
  return function(next){
    var slot = El();
    var document = {addEventListener: function(){}, createElement: function(){ return El(); }, querySelector: function(){ return null; }, body: El()};
    var window = {document: document, sessionStorage: {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = v; },
      removeItem: function(k){ delete store[k]; }}, FormData: function(){}, fetch: function(u){ asked.push(u.split('&').slice(2).join('&')); return resp(); }};
    (new Function('window', 'document', SRC))(window, document);
    window.WdNewIssue.attach(slot, {base: '', back: function(){ return '/x'; }, q: q, close: function(){}, doc: document});
    setTimeout(function(){ next(slot.innerHTML, store); }, 20);
  };
}
var down = function(){ return Promise.reject(new Error('down')); };
var gone = function(){ return Promise.resolve({ok: false, status: 404, text: function(){ return Promise.resolve(''); }}); };
var kept = function(){ return {'wd-new-left': JSON.stringify({q: 'new=shop', k: 'wd-new-draft:shop/:'}), 'wd-new-draft:shop/:': '저장소 창에서 쓰던 글'}; };
"""


def test_plain_open_returns_to_the_window_whose_draft_was_left():
    """「쓰던 글은 남겨 두었다 — 새 이슈로 다시 연다」가 빈 창을 열던 것(이슈 #20680 A20) — 글이 남은 창을 연다. 글이 없거나 다른 창을 청하면 그대로다."""
    head = _FAKE[:_FAKE.index("var slot = El();")]
    got = _run((head + _LEFT).replace("SRC", json.dumps(ui.NEWDRAFT_JS + ui.NEWISSUE_JS)) + r"""
      var empty = kept(); delete empty['wd-new-draft:shop/:'];
      open(kept(), '', down)(function(html){
        open(empty, '', down)(function(){
          open(kept(), 'new=other', down)(function(){
            open(kept(), '', gone)(function(h404, st){
              console.log(JSON.stringify({asked: asked, html: html, h404: h404, left: 'wd-new-left' in st}));
            }); }); }); });
    """)
    assert got["asked"] == ["new=shop", "", "new=other", "new=shop"]
    assert "저장소 창에서 쓰던 글" in got["html"]                                  # 못 받아도 쓰던 글은 보인다
    assert "저장소 창에서 쓰던 글" in got["h404"] and got["left"] is False         # 채울 것이 없어졌으면 다음엔 빈 창이다


def test_opening_from_a_phone_sheet_closes_the_sheet_first():
    """폰 저장소 판의 「새 이슈 맡기기」가 판 뒤에 창을 열던 것(이슈 #20680 A19)."""
    wire = ui.SECWIN_JS[ui.SECWIN_JS.index("function newWire("):]
    assert wire.index("a.closest('.sheet')") < wire.index("W.esqSheet.close('act')") < wire.index("openNew({origin: a")
