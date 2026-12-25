"""공장값 바꾸기 이슈 글과 새 이슈 창의 채운 갈래(이슈 #20509 작업 2) — `factory_issue`, `newissue.factory_preset`·`frag`·
`handle_post`, `web/newissue.js` 의 보낼 칸과 `wd:issue-made`.

이슈 본문은 공개될 수 있는 글이라 비밀값과 잠긴 칸이 제목·본문에 서지 않는 것을 따로 잰다. 브라우저가 보내는 `factory` 칸은
믿지 않는 입력이다."""
import html as htmllib
import json
import re
import threading
from pathlib import Path

import pytest

import defaults
import factory_basket as fb
import factory_issue as fi
import issues
import newissue
import plugin_registry
import repos
import repos_page
import tracker
import ui
import updateinfo
from helpers import LiveConsole

from test_newissue_2344 import _count, _json, judged, no_launch, token  # noqa: F401 — 픽스처를 다시 쓴다
from test_newissue_win_js import _run

SAMPLE = Path(__file__).resolve().parents[1] / "specs/2026-12-21-20509-factory-values-mockups/issue-sample.md"
EFFORT, SIZE = "launch.effort", "issue.size"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _ui_caches(monkeypatch):
    monkeypatch.setattr(ui, "_NAMES", {})
    monkeypatch.setattr(ui, "_TOOLS", ((), frozenset(), {}, frozenset(), {}))
    monkeypatch.setattr(plugin_registry, "MENU_OWNER", {})
    monkeypatch.setattr(plugin_registry, "SETTING_OWNER", {})


@pytest.fixture
def pinned(monkeypatch):
    """시안 본보기의 공장값을 붙박는다 — 그 값을 올린 이슈로 고쳐도 글 모양 시험은 그대로다."""
    monkeypatch.setattr(defaults, "_BY_KEY", dict(defaults._BY_KEY))
    for key, value in ((EFFORT, "-"), (SIZE, "M")):
        defaults._BY_KEY[key] = defaults._BY_KEY[key]._replace(default=value)
    monkeypatch.setattr(ui, "factory_name", lambda p: {"/code": "코드", "/inbox": "인박스"}.get(p))


@pytest.fixture
def publisher(monkeypatch, tmp_path):
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: str(tmp_path))


@pytest.fixture
def repo(conn):
    key = updateinfo.repo_key()
    repos.add(conn, key, github=f"own/{key}", base="main", label="관제소")
    return key


def _item(kind="spec", key=EFFORT, new="high", old="-"):
    return {"kind": kind, "key": key, "old": old, "new": new, "at": "2026-12-22T10:00:00"}


SAMPLE_ITEMS = [_item(), _item(key=SIZE, new="S", old="M"), _item("name", "/code", "코드 보기", "코드"),
                _item("group", "/inbox", "받은 일", "챙기기")]
ONE = "공장값 바꾸기 — effort를 「effort high」로"
THREE = ONE + ", 크기를 「반나절」로, 메뉴 이름 「코드」를 「코드 보기」로"


# ── 제목 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("n,want", [(1, ONE), (2, ONE + ", 크기를 「반나절」로"), (3, THREE), (4, THREE + " 외 1건"),
                                    (5, THREE + " 외 2건")])
def test_제목은_셋까지_적는다(pinned, n, want):
    items = SAMPLE_ITEMS + [_item("name", "/code", "다른 이름", "코드")]
    assert fi.title(items[:n]) == want


@pytest.mark.parametrize("word,want", [("하루", "로"), ("반나절", "로"), ("받은 일", "로"), ("모음", "으로"), ("화면", "으로"),
                                       ("effort high", "로"), ("10", "으로"), ("21", "로"), ("main", "으로"), ("tool", "로"),
                                       ("「코드 보기」", "로"), ("", "로")])
def test_로와_으로(word, want):
    assert fi.ro(word) == want


def test_받침에_맞는_조사가_붙는다(pinned):
    assert fi.title([_item("name", "/code", "화면", "코드")]) == "공장값 바꾸기 — 메뉴 이름 「코드」를 「화면」으로"
    assert fi.title([_item("group", "/inbox", "모음", "챙기기")]) == "공장값 바꾸기 — 묶음 이름 「챙기기」를 「모음」으로"
    assert fi.title([_item("name", "/inbox", "받은 것", "인박스")]) == "공장값 바꾸기 — 메뉴 이름 「인박스」를 「받은 것」으로"


def test_제목의_값은_24자에서_자른다(pinned):
    assert fi.title([_item("name", "/code", "가" * 24)]).endswith(f"「{'가' * 24}」로")
    assert fi.title([_item("name", "/code", "가" * 25)]).endswith(f"「{'가' * 24}…」로")


def test_빈_목록은_빈_글이다(conn):
    assert fi.title([]) == "" and fi.text(conn, []) == ""


# ── 본문 ───────────────────────────────────────────────────────────────────

def _sample_lines():
    if not SAMPLE.exists():
        pytest.skip("specs/ 가 없는 트리(발행본) — 같은 커밋을 작업 체크아웃에서 쟀다")
    return SAMPLE.read_text(encoding="utf-8").rstrip("\n").split("\n")


def test_네_항목_본문은_본보기와_글자까지_같다(conn, pinned):
    got = fi.text(conn, SAMPLE_ITEMS).split("\n")
    assert got[0] == THREE + " 외 1건"
    assert got[1:] == _sample_lines()[1:]


SPEC_STEP = "3. 설정 칸: "
NAME_STEP = "메뉴와 묶음 이름: "
SPEC_TEST = "tests/test_defaults.py tests/test_teamset_notes.py"
MENU_TEST = "tests/test_menu_golden.py"


def test_설정만이면_이름_줄이_빠진다(conn, pinned):
    out = fi.text(conn, SAMPLE_ITEMS[:2])
    assert SPEC_STEP in out and NAME_STEP not in out and "\n4. " not in out
    assert SPEC_TEST in out and MENU_TEST not in out
    assert "issue.* 는 tracker.create" in out
    assert "issue.*" not in fi.text(conn, SAMPLE_ITEMS[:1])


def test_이름만이면_설정_줄이_빠지고_번호를_다시_매긴다(conn, pinned):
    out = fi.text(conn, SAMPLE_ITEMS[2:])
    assert "설정 칸:" not in out and f"\n3. {NAME_STEP}" in out and "\n4. " not in out
    assert MENU_TEST in out and SPEC_TEST not in out and "issue.*" not in out


def test_세로줄과_줄바꿈이_든_이름은_표를_깨지_않는다(conn, pinned):
    out = fi.text(conn, [_item("name", "/code", "가|나\n## 끼움")])
    row = next(x for x in out.split("\n") if x.startswith("| 메뉴 이름 |"))
    assert "가\\|나 ## 끼움" in row and len(re.findall(r"(?<!\\)\|", row)) == 6
    assert "\n## 끼움" not in out and "\n" not in fi.title([_item("name", "/code", "가\n나")])


def test_고칠_곳_다섯_갈래(monkeypatch):
    plugin_registry.SETTING_OWNER["fx.open"] = ("google", "/x/plugins/google")
    plugin_registry.MENU_OWNER["/in"] = ("meetings", "/x/plugins/meetings")
    assert fi.place("spec", EFFORT) == "defaults.py SPECS 의 default"
    assert fi.place("spec", "fx.open") == "plugins/google/ 의 Spec default"
    assert fi.place("group", "/inbox") == "ui.py NAV 의 이름"
    assert fi.place("name", "/in") == "plugins/meetings/plugin.py 의 reg.menu"
    assert fi.place("name", "/sessions") == "ui.py DRAWER_EXTRA 의 이름"
    assert fi.place("name", "/code") == "ui.py SUBNAV 의 이름"


def test_값_적는_꼴(pinned):
    assert fi.literal("spec", EFFORT, "-") == '"-" (effort 기본)'
    assert fi.literal("spec", "launch.ctx_max", "40").startswith("40 (")
    assert fi.literal("spec", "update.auto_check", "1") == '"1" (켬)'
    assert fi.literal("name", "/code", "코드 보기") == "코드 보기"


def test_비밀값과_잠긴_칸은_글에_서지_않는다(conn, pinned, monkeypatch):
    monkeypatch.setattr(defaults, "SPECS", defaults.SPECS)
    monkeypatch.setattr(defaults, "GROUPS", defaults.GROUPS)
    defaults.add_specs([(defaults.Spec("fx.token", "ui", "가짜 토큰", "", "secret", (), "sk-factory", re.compile(r".*")), None)])
    plugin_registry.SETTING_OWNER["fx.token"] = ("google", str(Path(plugin_registry.PLUGINS_DIR) / "google"))
    bad = [_item(key="fx.token", new="sk-SECRET"), _item(key="merge.auto", new="1"), _item(key="zz.none", new="zz-val")]
    assert fi.title(bad) == "" and fi.text(conn, bad) == ""
    out = fi.text(conn, bad + SAMPLE_ITEMS[:1])
    assert out.startswith(ONE + "\n")
    for word in ("sk-", "fx.token", "가짜 토큰", "merge.auto", "zz"):
        assert word not in out, word


# ── 새 이슈 창의 채운 조각 ──────────────────────────────────────────────────

def _basket(conn):
    defaults.put(conn, EFFORT, "high")
    fb.put(conn, "spec", EFFORT)


def _frag(**kw):
    q = dict({"factory": "1", "back": "/settings"}, **kw)
    return newissue.frag("TOK", {k: [v] for k, v in q.items()})


def _hidden(out, name):
    got = re.search(rf'<input type="hidden" name="{name}" value="([^"]*)">', out)
    return htmllib.unescape(got.group(1)) if got else None


def test_채운_조각은_글과_저장소와_factory_칸을_싣고_보던_화면은_꺼져_있다(conn, publisher, repo, monkeypatch):
    monkeypatch.setattr(repos_page, "judged", lambda: ([judged(repo)], {}))
    _basket(conn)
    code, out = _frag()
    assert code == 200
    assert 'data-ni-preset="factory/"' in out and "data-ni-home" not in out and 'name="home' not in out
    assert "data-ni-pc" not in out
    body = htmllib.unescape(re.search(r"<textarea[^>]*>([^<]*)</textarea>", out).group(1))
    assert body == fi.text(conn, fb.ready(conn)) and body.startswith(ONE + "\n")
    assert _hidden(out, "repo") == repo and '<details class="rk-fold"' not in out
    assert json.loads(_hidden(out, "factory")) == [["spec", EFFORT, "high"]]
    assert "data-ni-where>" in out and "data-ni-where checked" not in out
    assert newissue.frag("TOK", {"factory": ["1"], "back": ["/issues"]})[1].count("data-ni-where>") == 1


def test_공장값_창에는_다듬어_담기가_없고_보통_창에는_있다(conn, publisher, repo, monkeypatch):
    """다듬는 세션은 새 이슈를 만들고 원 이슈를 닫는다 — 올린 벌이 닫힌 이슈를 가리켜 같은 값을 또 올리게 된다."""
    monkeypatch.setattr(repos_page, "judged", lambda: ([judged(repo)], {}))
    _basket(conn)
    out = _frag()[1]
    assert "다듬" not in out and "refine" not in out and "클로드에게 맡기고 담기" in out and "처리 주체를 클로드로" in out
    for plain in (newissue.frag("TOK", {"back": ["/issues"]})[1], newissue.sheet("TOK", "/issues", defaults.factory("launch"))):
        assert 'name="refine" value="1" data-ni-act="refine">다듬어 담기' in plain and newissue.REFINE_NOTE in plain


def test_저장소가_등록돼_있지_않으면_고르게_한다(conn, publisher, monkeypatch):
    monkeypatch.setattr(repos_page, "judged", lambda: ([judged("aa")], {}))
    _basket(conn)
    code, out = _frag()
    assert code == 200 and '<details class="rk-fold"' in out and 'name="repo" value="aa"' in out
    assert "아직 등록하지 않은 저장소다" not in out


def test_factory_preset_은_올릴_것이_없으면_None(conn, repo):
    assert newissue.factory_preset(conn, []) is None
    _basket(conn)
    got = newissue.factory_preset(conn, [judged(repo)])
    assert set(got) == {"key", "want", "judged", "repo", "pc", "text", "factory"}
    assert (got["key"], got["want"], got["pc"], got["repo"]["key"]) == (repo, "factory", False, repo)


def test_빈_바구니와_발행하지_않는_관제소는_404(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(repos_page, "judged", lambda: ([], {}))
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: str(tmp_path))
    code, out = _frag()
    assert code == 404 and "올릴 것이 없다 — 설정 화면에서 다시 연다" in out
    _basket(conn)
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: "")
    code, out = _frag()
    assert code == 404 and newissue.FACTORY_EMPTY in out


# ── 담기 ───────────────────────────────────────────────────────────────────

def _post(extra, factory=None, files=()):
    fields = {"text": [ONE + "\n본문"], "fmt": ["json"], "back": ["/settings"]}
    fields.update({k: [v] for k, v in extra.items()})
    if factory is not None:
        fields["factory"] = [factory]
    return newissue.handle_post(fields, list(files))


def _cells(*items):
    return json.dumps([list(i) for i in items])


def test_크기가_S_이고_관제소_꼬리표가_붙고_바구니에서_옮긴다(conn, repo, no_launch):
    _basket(conn)
    code, out, _loc = _post({"repo": repo}, _cells(("spec", EFFORT, "high")))
    assert code == 200 and out["ok"]
    row = tracker.get(conn, out["issue"])
    assert row["size"] == "S" and f"repo:{repo}" in row["tags"].split(",")
    assert row["body"] == "본문"
    assert fb.load(conn) == []
    assert [(b["iid"], [(i["key"], i["new"]) for i in b["items"]]) for b in fb.load_filed(conn)] == \
        [(out["issue"], [(EFFORT, "high")])]


def test_창을_연_뒤_담은_항목은_바구니에_남는다(conn, repo, no_launch):
    _basket(conn)
    sent = _cells(("spec", EFFORT, "high"))
    defaults.put(conn, SIZE, "S")
    fb.put(conn, "spec", SIZE)
    defaults.put(conn, EFFORT, "low")
    fb.put(conn, "spec", EFFORT)
    _code, out, _loc = _post({"repo": repo}, sent)
    assert out["ok"]
    assert [(i["key"], i["new"]) for i in fb.load(conn)] == [(EFFORT, "low"), (SIZE, "S")]


@pytest.mark.parametrize("extra", [{"launch": "1"}, {"to_claude": "1"}])
def test_어느_단추로_담아도_적는다(conn, repo, monkeypatch, extra):
    class Got:
        launched, why, loc = False, "못 띄움", "/issues/1"
    monkeypatch.setattr(repos, "check_pick", lambda c, k: None)
    monkeypatch.setattr(issues, "launch_new", lambda c, iid, back="": Got())
    _basket(conn)
    _code, out, _loc = _post(dict(extra, repo=repo), _cells(("spec", EFFORT, "high")))
    assert [b["iid"] for b in fb.load_filed(conn)] == [out["issue"]]


@pytest.mark.parametrize("extra", [{}, {"launch": "1"}])
def test_다듬어_담기를_함께_실으면_거절한다(conn, repo, no_launch, extra):
    before = _count(conn)
    code, out, _loc = _post(dict(extra, repo=repo, refine="1"), _cells(("spec", EFFORT, "high")))
    assert code == 400 and out == {"ok": False, "why": "공장값을 올리는 이슈는 다듬어 담지 못한다 — 「담기만」으로 올린다"}
    assert _count(conn) == before and fb.load_filed(conn) == []


def test_이미_올린_값은_또_올리지_않고_번호를_말한다(conn, repo, no_launch):
    """창 둘에서 보냈거나, 답이 끊겨 다시 보냈다. 닫혔거나 값이 달라졌으면 다시 올린다."""
    _basket(conn)
    cells = _cells(("spec", EFFORT, "high"))
    iid = _post({"repo": repo}, cells)[1]["issue"]
    before = _count(conn)
    code, out, _loc = _post({"repo": repo}, cells)
    assert code == 409 and out == {"ok": False, "why": f"이미 이슈로 올렸다 #{iid}", "filed": iid} and _count(conn) == before
    code, page, _loc = newissue.handle_post({"text": [ONE], "repo": [repo], "factory": [cells]}, [])
    assert code == 409 and f'href="{ui.base()}/issues/{iid}"' in page and _count(conn) == before
    conn.execute("UPDATE issue SET title='앞 제목'")      # 같은 제목 10초 가드가 아니라 올린 벌이 가른다
    conn.commit()
    two = _post({"repo": repo}, _cells(("spec", EFFORT, "low")))[1]["issue"]
    assert two != iid
    conn.execute("UPDATE issue SET state='done', title='닫힌 제목'")
    conn.commit()
    assert _post({"repo": repo}, cells)[1]["issue"] not in (iid, two, None)


def test_일부만_올린_것이면_만든다(conn, repo, no_launch):
    """아직 안 올린 항목이 있으면 그 항목을 올릴 길을 막지 않는다."""
    iid = tracker.create(conn, "앞 이슈", size="S")
    fb.file(conn, iid, [["spec", EFFORT, "high"]])
    code, out, _loc = _post({"repo": repo}, _cells(("spec", EFFORT, "high"), ("spec", SIZE, "S")))
    assert code == 200 and out["ok"] and out["issue"] != iid


def test_동시에_보낸_둘_가운데_하나만_이슈가_된다(conn, repo, no_launch, monkeypatch):
    real, gate, got = issues.create_core, threading.Barrier(2), []

    def slow(*a, **k):
        try:
            gate.wait(1)                       # 자물쇠가 없으면 둘 다 여기까지 온다
        except threading.BrokenBarrierError:
            pass
        return real(*a, **k)
    monkeypatch.setattr(issues, "create_core", slow)
    monkeypatch.setattr(tracker, "recent_by_title", lambda *a, **k: None)
    before = _count(conn)
    ts = [threading.Thread(target=lambda: got.append(_post({"repo": repo}, _cells(("spec", EFFORT, "high"))))) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert sorted(c for c, _o, _l in got) == [200, 409] and _count(conn) == before + 1


def test_첨부가_실패해도_적는다(conn, repo, token, no_launch):
    _basket(conn)
    with LiveConsole() as c:
        st, r = _json(c, "/issues/new", [("text", "첨부 실패"), ("repo", repo), ("factory", _cells(("spec", EFFORT, "high")))],
                      [("files", "empty.txt", b"")])
    assert st == 200 and r["failed"] and not r["ok"]
    assert [b["iid"] for b in fb.load_filed(conn)] == [r["issue"]]


def test_적기가_실패해도_이슈는_남고_표준_오류에_한_줄(conn, repo, monkeypatch, capsys, no_launch):
    def boom(*_a):
        raise OSError("디스크")
    monkeypatch.setattr(fb, "file", boom)
    code, out, _loc = _post({"repo": repo}, _cells(("spec", EFFORT, "high")))
    assert code == 200 and out["ok"] and tracker.get(conn, out["issue"])
    assert "공장값" in capsys.readouterr().err


@pytest.mark.parametrize("raw", [
    "", "{", "null", "{}", "[]", '"spec"', "[1]", '["spec"]', '[["spec", "a"]]', '[["spec", "a", "b", "c"]]',
    '[["spec", "a", 1]]', '[["spec", "", "x"]]', '[["other", "a", "b"]]', '[["spec", "a", "b"], null]', "[" * 100000,
    json.dumps([["spec", "a", "b" * 200000]]),
])
def test_깨진_factory_칸이면_아무것도_안_만든다(conn, repo, raw, no_launch):
    before = _count(conn)
    code, out, _loc = _post({"repo": repo}, raw)
    assert code == 400 and out == {"ok": False, "why": "채운 글의 항목을 읽지 못했다 — 설정 화면에서 다시 연다"}
    assert _count(conn) == before and fb.load_filed(conn) == []


def test_factory_칸이_없으면_전과_같다(conn, repo, no_launch, monkeypatch):
    monkeypatch.setattr(fb, "file", lambda *a: pytest.fail("적지 않아야 한다"))
    _code, out, _loc = _post({"repo": repo})
    assert out["ok"] and tracker.get(conn, out["issue"])["size"] == defaults.load(conn, "issue")[SIZE]


def test_손으로_보낸_비밀값과_잠긴_칸은_적히지_않는다(conn, repo, no_launch):
    _code, out, _loc = _post({"repo": repo}, _cells(("spec", "merge.auto", "1")))
    assert out["ok"] and fb.load_filed(conn) == []


# ── 화면 스크립트 — 보낼 칸과 `wd:issue-made` ──────────────────────────────

_FAKE = r"""
var sent = [], events = [], store = {}, errors = [];
globalThis.FormData = function(){ var a = []; sent.push(a); this.append = function(k, v){ a.push([k, v]); }; };
function El(attrs, kids){
  var e = {innerHTML: '', textContent: '', value: '', defaultValue: '', listeners: {}, attrs: attrs || {}, kids: kids || null,
    getAttribute: function(k){ return k in this.attrs ? this.attrs[k] : null; },
    setAttribute: function(k, v){ this.attrs[k] = String(v); }, removeAttribute: function(k){ delete this.attrs[k]; },
    hasAttribute: function(k){ return k in this.attrs; },
    addEventListener: function(k, f){ (this.listeners[k] = this.listeners[k] || []).push(f); },
    querySelector: function(s){ return this.kids ? this.kids[s] || null : El(); },
    querySelectorAll: function(){ return []; }, closest: function(){ return null; }, contains: function(){ return false; },
    appendChild: function(){}, insertBefore: function(){}, insertAdjacentHTML: function(){}, focus: function(){},
    setSelectionRange: function(){}, classList: {toggle: function(){}}};
  return e;
}
var T = El(); T.value = '공장값 바꾸기\n본문';
var inputs = {token: 'TOK', back: '/settings', repo: 'watchdog', factory: '[["spec","launch.effort","high"]]'};
var kids = {'textarea[name=text]': T, 'input[name=token]': El(), 'input[name=back]': El(), '[data-ni-title]': El(), '[data-ni-n]': El(),
  '[data-ni-files]': El(), '[data-ni-pick]': El(), '[data-ni-alert]': El(), '[data-ni-bt]': El(), '[data-ni-steps]': El()};
kids['input[name=token]'].value = 'TOK'; kids['input[name=back]'].value = '/settings';
if (PRESET) kids['input[name=factory]'] = El();
var F = El({action: '/issues/new', 'data-max-file': '1000', 'data-max-total': '1000', 'data-max-n': '5'}, kids);
if (PRESET) F.attrs['data-ni-preset'] = 'factory/';
/* 보낼 칸 — 스크립트가 고른 선택자에 든 이름만 준다 */
F.querySelectorAll = function(s){
  if (s.indexOf('input[name=home_key]') < 0) return [];      /* 잠금 표시 따위의 다른 고르기 */
  return Object.keys(inputs).filter(function(n){
    if (n === 'factory' && !PRESET) return false;
    return s.indexOf('input[name=' + n + ']') >= 0 || s.indexOf('input[type=hidden][name=' + n + ']') >= 0;
  }).map(function(n){ return {name: n, value: inputs[n]}; });
};
var box = El({}, {'form.ni': F});
var doc = {addEventListener: function(){}, createElement: function(t){ return t === 'div' && !doc.made++ ? box : El(); },
  querySelector: function(){ return null; }, body: El(), made: 0};
var slot = El({}, {}); slot.appendChild = function(x){ x.parentNode = slot; };
var window = {document: doc, sessionStorage: {getItem: function(k){ return k in store ? store[k] : null; },
    setItem: function(k, v){ store[k] = v; }, removeItem: function(k){ delete store[k]; }},
  fetch: function(url, o){
    if (!o.method) return Promise.resolve({ok: true, status: 200, text: function(){ return Promise.resolve('frag'); }});
    return Promise.resolve({status: 200, json: function(){ return Promise.resolve(REPLY); }});
  }};
var screenDoc = {title: '설정', defaultView: {CustomEvent: function(type, o){ this.type = type; this.detail = o.detail; },
    location: {pathname: '/settings'}}, dispatchEvent: function(e){ events.push({type: e.type, detail: e.detail}); }};
var env = {base: '', back: function(){ return '/settings'; }, q: 'factory=1', close: function(){}, doc: doc};
var SCREEN = SCREEN_FN;
if (SCREEN) env.screen = SCREEN;
(new Function('window', 'document', SRC))(window, doc);
window.WdNewIssue.attach(slot, env);
setTimeout(function(){
  F.listeners.submit[0]({preventDefault: function(){}, submitter: ACT ? El({'data-ni-act': ACT}) : null});
  setTimeout(function(){
    var al = kids['[data-ni-alert]'], o = {sent: sent, events: events, alert: al.attrs['data-msg'] || '', loc: al.attrs['data-loc'] || '',
      buttons: kids['[data-ni-bt]'].innerHTML, text: [T.value]};
    window.WdNewIssue.onClose('x'); o.text.push(T.value); o.store = Object.keys(store);
    console.log(JSON.stringify(o));
    process.exit(0);
  }, 20);
}, 20);
"""


def _send(preset=True, reply=None, screen="function(){ return screenDoc; }", act=""):
    reply = {"ok": True, "issue": 77, "title": "공장값 바꾸기", "uploaded": [], "failed": []} if reply is None else reply
    js = (_FAKE.replace("SCREEN_FN", screen).replace("REPLY", json.dumps(reply))
          .replace("PRESET", "true" if preset else "false").replace("ACT", json.dumps(act)).replace("SRC)", json.dumps(ui.NEWDRAFT_JS + ui.NEWISSUE_JS) + ")"))
    return _run(js)


def test_채운_창은_factory_칸을_모아_보내고_사건을_한_번_쏜다():
    got = _send()
    assert len(got["sent"]) == 1
    fields = dict(got["sent"][0])
    assert json.loads(fields["factory"]) == [["spec", "launch.effort", "high"]] and fields["repo"] == "watchdog"
    assert got["events"][0] == {"type": "wd:issue-made", "detail": {"issue": 77, "factory": True}}
    assert [e["type"] for e in got["events"]] == ["wd:issue-made", "wd:issue-done"]


def test_보통_창은_factory_거짓으로_쏜다():
    got = _send(preset=False)
    assert "factory" not in dict(got["sent"][0])
    assert got["events"][0] == {"type": "wd:issue-made", "detail": {"issue": 77, "factory": False}}
    assert [e["type"] for e in got["events"]] == ["wd:issue-made", "wd:issue-done"]


def test_이미_올린_것이면_그_이슈로_가는_길을_세우고_화면에_알린다():
    got = _send(reply={"ok": False, "why": "이미 이슈로 올렸다 #77", "filed": 77})
    assert got["alert"] == "이미 이슈로 올렸다 #77" and got["loc"] == "/issues/77" and "이슈 열기" in got["buttons"]
    assert got["events"] == [{"type": "wd:issue-made", "detail": {"issue": 77, "factory": True}}]
    assert got["text"][0] and got["text"][1] == "" and "wd-new-draft" not in "".join(got["store"])      # 닫기 전에는 쓰던 글이 보이고 닫으면 비운다


def test_공장값_창은_다듬어_담기를_보내지_않는다():
    """옛 조각이 남아 단추가 있더라도 스크립트가 막는다."""
    assert _send(act="refine")["sent"] == []
    assert dict(_send(preset=False, act="refine")["sent"][0])["refine"] == "1"


def test_이슈가_안_생기면_사건이_없다():
    got = _send(reply={"ok": False, "why": "거절"})
    assert got["events"] == [] and got["alert"] == "거절"


@pytest.mark.parametrize("screen", ["null", "function(){ return null; }",
                                    "function(){ return {get defaultView(){ throw new Error('cross'); }}; }"])
def test_화면이_없거나_다른_출처면_조용히_넘긴다(screen):
    got = _send(screen=screen)
    assert got["events"] == [] and len(got["sent"]) == 1
