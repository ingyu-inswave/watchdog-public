"""주소 하나(이슈 #20149 판 2) — 앱 이름, 직접 주소로 연 화면의 한 줄, 설정의 옮기는 차례.

지키는 것: 이름은 도메인 앱이 늘 「관제소」고 직접 앱은 켜져 있는 동안만 「관제소 (직접)」이다 · 켜고 끌 때마다, 중계 스레드가 스스로 끌 때도 다시
짓는다 · 한 줄은 켜져 있고 이어져 있고 직접 주소로 연 화면과 셸에만 한 번 선다 · 꺼진 콘솔의 화면은 전과 같다 · 옮기는 차례는 도메인이 열릴
때만 서고 알림 걸음은 플러그인이 낸다.
"""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

import config
import console
import desk
import plugin_registry
import relay_client
import settings_page
import teamapi
import tlsserve
import tracker
import ui
from helpers import RELAY_PREFIX, LiveConsole, relay_request, tree_py

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOKEN = "one-address-token"
TEAM = "https://out.example/watchdog"
D = TEAM + "/c/alice"
ORIGIN = "https://out.example"
DIRECT = "https://192.0.2.8:8097"
DESKTOP = {"Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate", "Sec-CH-UA-Mobile": "?0"}
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
NOTE = "이 주소는 예비 길이다 — 평소에는 도메인으로 연다"


class Client:
    state = "up"

    def status(self):
        return {"state": self.state, "since": 0, "outside_url": D if self.state == "up" else "", "reason": "", "next_try": None, "holder": ""}

    def wake(self):
        pass


@pytest.fixture
def dom(https_console_base, monkeypatch):
    """도메인 스위치 대역 — `set(True)` 로 DB 에 켜고 `ui` 캐시를 맞춘다. 끝나면 캐시를 비운다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(teamapi, "url", lambda: TEAM)
    monkeypatch.setattr(teamapi, "call", lambda *a, **k: (200, {"login": "alice"}, {}))
    monkeypatch.setattr(config, "OPS_SVC_BASE", DIRECT)
    monkeypatch.setattr(plugin_registry, "FRAGMENTS", {s: [] for s in plugin_registry.FRAGMENT_SLOTS})
    client = Client()
    monkeypatch.setattr(relay_client, "CLIENT", client)

    class Dom:
        cl = client

        def set(self, on):
            conn = tracker.connect()
            try:
                tracker.setting_set(conn, relay_client.K_ENABLED, "1" if on else "0")
                tracker.setting_set(conn, relay_client.K_OWNER, "Alice")
            finally:
                conn.close()
            console._domain_sync()
    yield Dom()
    ui.set_domain("")


@pytest.fixture
def srv():
    s = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    try:
        yield s
    finally:
        s.server_close()


def _relay(srv, path, headers=None):
    code, _h, body = relay_request(srv, "GET", path, headers, origin=ORIGIN)
    return code, body.decode()


def _manifest(page):
    name = re.search(r'<link rel="manifest" href="[^"]*/assets/([^"]+)"', page)[1]
    return json.loads(ui.shell_asset(name)[0])


# ── 앱 이름 ────────────────────────────────────────────────────────────────────

def test_app_names_in_the_four_states(dom, srv):
    """켬끔 × 직접·도메인. 이름 말고는 켬끔으로 갈리지 않는다(설치본이 둘이 되지 않게)."""
    with LiveConsole() as lc:
        off_direct, off_domain = _manifest(lc.get("/keys")[1]), _manifest(_relay(srv, "/keys")[1])
        dom.set(True)
        on_direct, on_domain = _manifest(lc.get("/keys")[1]), _manifest(_relay(srv, "/keys")[1])
    assert off_direct["name"] == off_direct["short_name"] == off_domain["name"] == on_domain["name"] == on_domain["short_name"] == "관제소"
    assert on_direct["name"] == on_direct["short_name"] == "관제소 (직접)"
    assert on_domain == off_domain and on_domain["id"] == on_domain["scope"] == on_domain["start_url"] == RELAY_PREFIX + "/"
    assert {**on_direct, "name": "", "short_name": ""} == {**off_direct, "name": "", "short_name": ""}


def test_name_follows_the_switch_on_off_on(dom):
    """설정 화면의 켜기·끄기가 곧바로 이름을 바꾸고, 같은 값이면 같은 자산으로 돌아온다."""
    plain = ui.MANIFEST_URL
    with LiveConsole() as lc:
        seen = []
        for path, form in (("/relay/on", {"confirm": "1", "login": "alice"}), ("/relay/off", {}),
                           ("/relay/on", {"confirm": "1", "login": "alice"})):
            assert lc.post(path, form, TOKEN)[0] == 303
            seen.append((ui.domain(), _manifest(lc.get("/keys")[1])["name"], ui.MANIFEST_URL))
    assert [s[:2] for s in seen] == [(D, "관제소 (직접)"), ("", "관제소"), (D, "관제소 (직접)")]
    assert seen[1][2] == plain and seen[0][2] == seen[2][2] != plain


def test_switch_turned_off_by_the_relay_thread_renames_too(dom):
    """토큰 주인이 바뀌면 중계 스레드가 스스로 끈다 — 콘솔이 건 고리로 이름과 한 줄이 함께 걷힌다."""
    dom.set(True)
    assert ui.MANIFEST["name"] == "관제소 (직접)"
    relay_client._turn_off()
    assert ui.domain() == "" and ui.MANIFEST["name"] == "관제소" and NOTE not in ui.page("x", "<p>b</p>")


def test_my_menu_change_keeps_the_direct_name(dom, monkeypatch):
    """manifest 를 짓는 값 둘(내 메뉴·도메인 주소)은 서로의 값을 잃지 않는다."""
    monkeypatch.setattr(ui, "_MINE", ui._MINE)
    dom.set(True)
    mine = ui._MINE
    ui.set_mine(("/issues", "/merge"))
    try:
        assert ui.MANIFEST["name"] == "관제소 (직접)" and [s["url"] for s in ui.MANIFEST["shortcuts"]] == ["/secretary", "/issues", "/merge"]
        ui.set_domain("")
        assert ui.MANIFEST["name"] == "관제소" and [s["url"] for s in ui.MANIFEST["shortcuts"]] == ["/secretary", "/issues", "/merge"]
    finally:
        ui.set_mine(mine)


def test_sync_failure_keeps_the_old_value(dom, monkeypatch, capsys):
    dom.set(True)
    monkeypatch.setattr(relay_client, "domain", lambda: 1 / 0)
    console._domain_sync()
    assert ui.domain() == D and "도메인 주소를 못 읽었다" in capsys.readouterr().err


# ── 한 줄 ─────────────────────────────────────────────────────────────────────

def test_note_stands_only_on_direct_while_the_domain_opens(dom, srv):
    with LiveConsole() as lc:
        assert NOTE not in lc.get("/keys")[1]                                   # 꺼짐
        dom.set(True)
        page = lc.get("/keys")[1]
        assert page.count(NOTE) == 1 and "이 화면을 도메인으로 열기</a>" in page and "data-dn-close" not in page and ">닫기</button>" not in page
        assert f'<a href="{D}/keys" data-dn-open="{D}" target="_blank" rel="noopener">' in page
        assert page.index(ui.DOMAINNOTE_JS_URL) < page.index('<link rel="stylesheet"')      # 링크 짓는 스크립트가 먼저 선다
        for q in ("?wdslot=1", "?chrome=0"):                                    # 칸과 패널
            assert "domnote" not in lc.get("/keys" + q)[1] and "domainnote" not in lc.get("/keys" + q)[1]
        assert "domnote" not in lc.post("/relay/on", {}, TOKEN)[2]              # POST 가 그린 화면(확인 화면)은 주소를 다시 못 연다
        assert NOTE in lc.get("/keys")[1]
        for st in ("down", "connecting", "waiting_grant"):                      # 켜져 있지만 안 열린다
            dom.cl.state = st
            assert "domnote" not in lc.get("/keys")[1]
        dom.cl.state = "up"
        code, page = _relay(srv, "/keys")                                       # 도메인으로 연 화면
        assert code == 200 and "domnote" not in page and "domainnote" not in page and "data-dn" not in page
        guest = _relay(srv, "/keys", {"X-Watchdog-Relay-Guest": "1"})[1]
        assert "domnote" not in guest and DIRECT not in guest


def test_note_sits_after_the_subtabs(dom):
    """`body > .top + .chips` 인접 계약 — 서브탭이 머리 바로 뒤에 남는다."""
    dom.set(True)
    page = ui.page("이슈", "<p>b</p>", active="/issues")
    assert re.search(r'</a></div><div class="chips[^>]*>.*?</div><div class="domnote"', page, re.S)


def test_screen_is_the_same_but_for_the_note(dom):
    """켠 화면에서 한 줄(머리 둘과 본문 하나)과 manifest 주소를 걷으면 끈 화면과 바이트까지 같다."""
    off, off_url = ui.page("이슈", "<p>b</p>", active="/issues"), ui.MANIFEST_URL
    off_shell = desk.render_shell("/issues", stamp=("b", "3"))
    dom.set(True)
    on = ui.page("이슈", "<p>b</p>", active="/issues")
    for part in ui.domain_note():
        assert part and on.count(part) == 1
        on = on.replace(part, "")
    assert on.replace(ui.MANIFEST_URL, off_url) == off
    shell = desk.render_shell("/issues", stamp=("b", "3"))
    js, css, note = ui.domain_note("/issues", "dbar domnote")
    for part in (js, css, f'<div id="desk-bars">{note}</div>'):
        assert shell.count(part) == 1
        shell = shell.replace(part, "")
    assert shell.replace(ui.MANIFEST_URL, off_url) == off_shell


def test_shell_has_the_note_once_and_drops_its_own_query(dom, srv):
    ui.set_desk_window("tabs")          # 셸을 잰다 — 시험의 기본은 셸 없음(루트 conftest `_plain_window`)
    desk.PLAIN = False                  # conftest 가 시험이 끝나면 되돌린다
    with LiveConsole() as lc:
        on = DESKTOP          # 켬 표지는 주소의 `desk=1` 이다(이슈 #20219)
        assert "desk-bars" not in lc.request("GET", "/issues", on)[2]
        dom.set(True)
        shell = lc.request("GET", "/issues?view=list&desk=1&q=a%26b", on)[2]
    assert shell.count(NOTE) == 1 and shell.index('id="desk-strip"') < shell.index(NOTE) < shell.index('id="desk-slots"')
    assert f'href="{D}/issues?view=list&amp;q=a%26b"' in shell
    code, page = _relay(srv, "/issues?desk=1", DESKTOP)
    assert code == 200 and 'id="desk-slots"' in page and "domnote" not in page and "desk-bars" not in page


def test_prebuilt_screen_carries_the_console_values(dom, monkeypatch):
    """짓기 프로세스에는 중계 스레드가 없다 — 콘솔이 잰 값을 ctx 로 받아 같은 화면을 짓고, 값이 바뀌면 지어 둔 것을 버린다."""
    for name in ("_MINE", "_HOME", "_DOMAIN_UP"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    key = ("/issues", None, True, None)
    off = console.target_ctx(key)
    dom.set(True)
    ctx = json.loads(json.dumps(console.target_ctx(key)))
    assert (ctx["shell"]["domain"], ctx["shell"]["domain_up"]) == (D, True)
    ctx["dv"] = off["dv"] = [1, 1]
    down = {**ctx, "shell": {**ctx["shell"], "domain_up": False}}
    assert len({console._pb_state(c, 0)[2] for c in (off, ctx, down)}) == 3
    monkeypatch.setattr(relay_client, "CLIENT", None)                           # 짓기 프로세스 꼴
    ui.set_domain("")
    assert NOTE in console.render_target(key, ctx, adopt_shell=True)[1] and ui.domain() == D
    assert NOTE not in console.render_target(key, down, adopt_shell=True)[1]
    assert NOTE not in console.render_target(key, off, adopt_shell=True)[1] and ui.domain() == ""


_NOTE_JS = r"""
const fs = require('fs'), vm = require('vm');
function run(loc, base) {
  const on = {}, attrs = {};
  const h = {toggleAttribute: (k, v) => { if (v) attrs[k] = ''; else delete attrs[k]; }, setAttribute: (k, v) => { attrs[k] = v; }};
  const win = {WD_BASE: base, addEventListener: (k, f) => { on['w' + k] = f; }};
  const box = {window: win, document: {documentElement: h, addEventListener: (k, f) => { on[k] = f; }}, location: new URL(loc)};
  vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), box);
  const a = {href: 'old', getAttribute: () => 'https://d/c/me'};
  return {on, attrs, a, link: {target: {closest: s => s.startsWith('a[') ? a : null}}};
}
const out = [];
for (const [loc, base] of [['https://x/issues?q=a%26b&desk=1&v=2#dec', undefined], ['https://x/w/o?desk=0', '/w'], ['https://x/w', '/w'], ['https://x/wider', '/w']]) {
  const r = run(loc, base); r.on.pointerdown(r.link); out.push(r.a.href);
}
console.log(JSON.stringify(out));
"""


def test_note_script_builds_the_address_when_pressed():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    p = subprocess.run([node, "-e", _NOTE_JS, str(ui._WEB_DIR) + "/domainnote.js"], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [
        "https://d/c/me/issues?q=a%26b&v=2#dec", "https://d/c/me/o", "https://d/c/me/", "https://d/c/me/wider"]


def test_note_has_no_close():
    """띠에 닫기와 그 기억이 없다(판단 9, 그물 4)."""
    js = (ROOT / "web" / "domainnote.js").read_text(encoding="utf-8")
    css = (ROOT / "web" / "domainnote.css").read_text(encoding="utf-8")
    assert "localStorage" not in js and "data-dn-close" not in js and "data-dn-off" not in js + css
    assert "data-dn-open" in js            # 링크 다시 짓기는 남는다


def test_relay_links_gone():
    """`relay.links` 가 설정 목록과 핵심 `.py` 에 없다(그물 2)."""
    import defaults
    assert "relay.links" not in {s.key for s in defaults.SPECS}
    skip = {"tests", ".claude", ".worktrees", "node_modules", ".git"}        # 절대 경로가 아니라 ROOT 기준 상대 경로로 가른다 — 워크트리 안에서도 살아 있게
    scanned = [p for p in tree_py(ROOT) if not skip & set(p.relative_to(ROOT).parts)]
    assert len(scanned) > 0
    hits = [str(p.relative_to(ROOT)) for p in scanned if "relay.links" in p.read_text(encoding="utf-8", errors="replace")]
    assert hits == []


# ── 설정의 옮기는 차례 ────────────────────────────────────────────────────────────

def _card(page):
    return re.search(r'<div class="card" id="relay-card"[^>]*>.*?(?=<div class="card")', page, re.S)[0]


def test_card_steps_in_the_four_states(dom, srv):
    got = []
    plugin_registry.FRAGMENTS["settings.domain"].append(("p", lambda domain, direct: got.append((domain, direct)) or "<li>알림 걸음</li>"))
    with LiveConsole() as lc:
        for page in (lc.get("/settings")[1], _relay(srv, "/settings")[1]):      # 꺼짐 — 차례가 없고 플러그인도 안 부른다
            assert "rl-steps" not in _card(page) and "예비 길" not in page and got == []
        dom.set(True)
        direct, domain = _card(lc.get("/settings")[1]), _card(_relay(srv, "/settings")[1])
        dom.cl.state = "down"
        assert "rl-steps" not in _card(lc.get("/settings")[1])                  # 안 열리는 주소로 옮기라고 하지 않는다
    assert got == [(D, True), (D, False)]
    for card in (direct, domain):
        assert f'<li><a href="{D}/" target="_blank" rel="noopener">도메인으로 열어 앱을 깐다</a>' in card
        assert card.index("앱을 깐다") < card.index("<li>알림 걸음</li>") and "도메인 주소로 바꾼다" not in card
        assert f"<code>{DIRECT}</code> 는 팀 서버가 꺼졌을 때 쓰는 예비 길이다" in card      # 도메인으로 연 화면에서도 쓴 대로
        assert "「관제소 (직접)」" in card and "사외" not in card


def test_card_without_the_plugin_has_no_address_step(dom):
    """플러그인 걸음이 없으면 걸음은 하나뿐이다 — 주소 설정 걸음과 칸은 없다."""
    dom.set(True)
    with LiveConsole() as lc:
        page = lc.get("/settings")[1]
    assert _card(page).count("<li>") == 1 and "도메인 주소로 바꾼다" not in page and "사람이 여는" not in page


def test_a_broken_plugin_step_leaves_the_core_steps(dom, capsys):
    plugin_registry.FRAGMENTS["settings.domain"].append(("bad", lambda **kw: 1 / 0))
    dom.set(True)
    html = settings_page._relay_card_live("TK")
    assert html.count("<li>") == 1 and "조각 실패: bad settings.domain" in capsys.readouterr().err
