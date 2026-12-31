"""폰 하단 오른쪽 끝 단추 — 조수·대화·지원 바꾸기(이슈 #20544 Task 14, 지원과 다시 누르기는 이슈 #20564 Task 1). 정본은
specs/2026-12-18-plain-chat-20544-mockups/phone-slot/decisions.md 와 specs/2026-12-21-bottom-nav-20564-mockups/decisions.md 이다
(이름은 결정 20544.3 대로 「대화」, 끝 단추의 「지원」은 20564 판단 16).

서버 몫(설정, 첫 그림, `POST /talk/slot`, `/secretary/state` 의 `slot`)과 `web/phoneslot.js` 의 DOM 없는 판정을 잰다. 손짓과 화면은
tests/live/phone-slot.mjs 가 사본 콘솔에서 잰다."""
import json
import pathlib
import re
import subprocess

import pytest

import config
import console
import decisions
import defaults
import flow_view
import people
import phoneslot
import plainchat
import tracker
import ui

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = ROOT / "web" / "phoneslot.js"


@pytest.fixture(autouse=True)
def _slot_back():
    yield
    ui.set_phone_slot(None)
    ui.set_nav_retap(None)
    ui.set_nav_find(None)
    ui.set_fab(None, None, None, None)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    yield c
    c.close()


def _btn(v):
    ui.set_phone_slot(v)
    return ui.sec_html()


# ── 설정 ──

def test_setting_spec():
    s = defaults.spec("chat.phone_slot") if hasattr(defaults, "spec") else defaults._BY_KEY["chat.phone_slot"]
    assert (s.group, s.scope, s.default) == ("ui", "person", "secretary")       # 카드는 「화면·동작」(20564 판단 18) — 열쇠는 그대로
    assert s.label == "폰 하단 오른쪽 끝 단추"
    assert tuple(s.options) == (("secretary", "조수"), ("chat", "대화"), ("field", "지원"))
    assert s.help == "그 단추를 길게 눌러도 고른다. 여기에 없는 둘은 폰 메뉴의 「이슈」 아래에 선다. 데스크톱은 그대로다"
    assert ui.PHONE_SLOTS == ("secretary", "chat", "field")


def test_retap_setting_spec():
    """`nav.retap` 은 끝 단추 줄 바로 앞에 선다 — 같은 카드에서 둘이 이웃한다."""
    s = defaults.spec("nav.retap") if hasattr(defaults, "spec") else defaults._BY_KEY["nav.retap"]
    assert (s.group, s.scope, s.default) == ("ui", "person", "view")
    assert s.label == "켜진 하단 탭을 다시 누르면"
    assert tuple(s.options) == (("view", "화면 안 보기 바꾸기"), ("top", "맨 위로만"))
    assert s.help == "폰에서 켜진 하단 탭을 다시 누를 때. 목록을 내린 동안에는 어느 쪽이든 맨 위로 간다"
    ui_keys = defaults.keys("ui")
    assert ui_keys.index("nav.retap") + 1 == ui_keys.index("chat.phone_slot")
    assert "chat.phone_slot" not in defaults.keys("chat")
    assert "nav.retap" in people.PERSON_KEYS


# ── 첫 그림 ──

def test_secretary_is_the_factory_look():
    h = _btn(None)
    assert h == _btn("secretary") == _btn("bogus")
    tag = h[:h.index(">") + 1]
    assert 'href="/secretary"' in tag and 'role="button"' in tag and " data-sec " in tag and 'aria-pressed="false"' in tag
    assert 'data-slot="secretary"' in tag and 'aria-label="조수"' in tag
    assert 'aria-haspopup="menu"' in tag and 'aria-description="길게 누르면 조수·대화·지원 가운데 고른다"' in tag and 'draggable="false"' in tag
    assert "room_service" in h and '<span class="bn">조수</span>' in h


def test_chat_look_is_a_plain_link():
    h = _btn("chat")
    tag = h[:h.index(">") + 1]
    assert tag.startswith('<a class="secbtn" href="/talk"') and 'data-slot="chat"' in tag and 'aria-label="대화"' in tag
    assert 'aria-haspopup="menu"' in tag and 'aria-description="길게 누르면 조수·대화·지원 가운데 고른다"' in tag and 'draggable="false"' in tag
    # 조수 창을 여는 표지를 남기면 누름이 조수 창을 연다(8절)
    assert not re.search(r" data-sec[ >=]", tag) and "role=" not in tag and "aria-pressed" not in tag
    assert "chat_bubble" in h and '<span class="bn">대화</span>' in h and "room_service" not in h


def test_field_look_is_a_plain_link_to_field():
    """셋째 꼴 — `/field` 로 가는 보통 링크. 읽는 이름만 「지원(기술지원)」이고 단추 글은 「지원」이다(판단 16)."""
    h = _btn("field")
    tag = h[:h.index(">") + 1]
    assert tag.startswith('<a class="secbtn" href="/field"') and 'data-slot="field"' in tag and 'aria-label="지원(기술지원)"' in tag
    assert 'aria-haspopup="menu"' in tag and 'aria-description="길게 누르면 조수·대화·지원 가운데 고른다"' in tag and 'draggable="false"' in tag
    assert not re.search(r" data-sec[ >=]", tag) and "role=" not in tag and "aria-pressed" not in tag
    assert "support_agent" in h and '<span class="bn">지원</span>' in h and "room_service" not in h and "chat_bubble" not in h


def test_desktop_buttons_do_not_follow_the_slot():
    ui.set_phone_slot("secretary")
    a = ui.top_sec_html()
    ui.set_phone_slot("chat")
    assert ui.top_sec_html() == a


def test_prebuilt_screens_follow_the_slot():
    """미리 짓는 화면의 지문(`ctx["shell"]`)에 자리 값이 든다 — 안 들면 바꾼 뒤에도 옛 단추가 나간다."""
    ui.set_phone_slot("chat")
    assert console.target_ctx(("/issues", None))["shell"]["slot"] == "chat"
    ui.set_phone_slot("field")
    assert console.target_ctx(("/issues", None))["shell"]["slot"] == "field"
    ui.set_phone_slot(None)
    assert console.target_ctx(("/issues", None))["shell"]["slot"] == "secretary"


# ── 저장 ──

def test_save_slot(db):
    code, out = phoneslot.handle({"value": ["chat"]})
    assert code == 200 and out["ok"] is True and out["value"] == "chat" and out["at"] > 0
    assert defaults.get(db, "chat.phone_slot") == "chat" and ui.phone_slot() == "chat"
    assert people.pref_get(db, "chat.phone_slot", None, "") == "chat"


def test_save_field_slot(db):
    code, out = phoneslot.handle({"value": ["field"]})
    assert code == 200 and out["value"] == "field" and ui.phone_slot() == "field"
    assert defaults.get(db, "chat.phone_slot") == "field"


def test_locked_slot_is_409_and_writes_nothing(db):
    import json
    db.execute("INSERT INTO setting(key,value,updated) VALUES('team.srv.cs.chat.phone_slot', ?, 't')",
               (json.dumps({"value": "chat", "mode": "lock", "by": "a", "at": "t", "seq": 1}),))
    db.commit()
    code, out = phoneslot.handle({"value": ["field"]})
    assert (code, out) == (409, {"ok": False, "error": "팀이 잠갔다"})
    assert db.execute("SELECT 1 FROM setting WHERE key IN ('chat.phone_slot','team.own.chat.phone_slot')").fetchone() is None


def test_saved_slot_leaves_my_mark(db):
    phoneslot.handle({"value": ["secretary"]})                      # 공장값과 같아도 내가 고른 칸이다
    assert db.execute("SELECT value FROM setting WHERE key='team.own.chat.phone_slot'").fetchone()[0] == "1"


@pytest.mark.parametrize("form", [{}, {"value": [""]}, {"value": ["talk"]}, {"value": ["조수"]}, {"value": ["support"]}])
def test_unknown_value_is_refused(db, form):
    code, out = phoneslot.handle(form)
    assert code == 400 and out["ok"] is False and out["error"]
    assert defaults.get(db, "chat.phone_slot") == "secretary" and ui.phone_slot() == "secretary"


def test_route_is_its_own():
    """`/talk/<번호>/<동작>` 손잡이가 `/talk/slot` 을 먹지 않고, 토큰은 본문 필드로 잰다."""
    assert not plainchat.is_op_path("/talk/slot")
    hit = [r for r in console.POST_ROUTES.routes() if r.method == "POST" and r.name == "/talk/slot"]
    assert len(hit) == 1 and hit[0].auth == "field" and hit[0].handler == "_post_talk_slot"


def test_warm_reads_the_saved_value(db):
    tracker.setting_set(db, "chat.phone_slot", "chat")
    phoneslot.warm()
    assert ui.phone_slot() == "chat"


# ── 켜진 하단 탭을 다시 누르면(이슈 #20564) ──

def test_warm_reads_the_retap_and_the_cache_falls_back():
    ui.set_nav_retap("top")
    assert ui.nav_retap() == "top"
    ui.set_nav_retap("bogus")
    assert ui.nav_retap() == "view"          # 모르는 값은 공장값


def test_warm_loads_retap_from_the_db(db):
    tracker.setting_set(db, "nav.retap", "top")
    phoneslot.warm()
    assert ui.nav_retap() == "top"


def test_retap_is_in_nav_fingerprint_and_menu_ver():
    """`data-retap` 이 `<nav>` 에 서고, 바꾸면 짓기 지문과 메뉴 판이 함께 바뀐다 — 안 바뀌면 미리 지은 화면과 열린 껍데기가 옛 값을 쥔다."""
    ui.set_nav_retap("view")
    v_view = ui.menu_ver()
    assert console.target_ctx(("/issues", None))["shell"]["retap"] == "view"
    ui.set_nav_retap("top")
    assert console.target_ctx(("/issues", None))["shell"]["retap"] == "top"
    assert ui.menu_ver() != v_view and len(ui.menu_ver()) == 8
    assert 'data-retap="top"' in ui._team_nav("/issues")
    ui.set_nav_retap("view")
    assert 'data-retap="view"' in ui._team_nav("/issues")


def test_shell_adopt_takes_retap(monkeypatch):
    """짓기 프로세스 쪽 — ctx 의 `shell.retap` 을 캐시로 받는다(끝 단추 `slot` 과 같은 길)."""
    src = pathlib.Path(console.__file__).read_text(encoding="utf-8")
    assert 'ui.set_nav_retap(shell.get("retap"))' in src


# ── 하단 「검색」 칸을 누르면(이슈 #20619) ──

def test_nav_find_setting_spec():
    """`nav.find` 는 `nav.retap` 앞에 선다 — `nav.retap` 과 끝 단추 줄의 이웃은 그대로다."""
    s = defaults._BY_KEY["nav.find"]
    assert (s.group, s.scope, s.default, s.label) == ("ui", "person", "all", "하단 검색 칸을 누르면")
    assert tuple(s.options) == (("screen", "화면 필터 먼저"), ("all", "바로 통합 검색"))
    ui_keys = defaults.keys("ui")
    assert ui_keys.index("nav.find") + 5 == ui_keys.index("nav.retap")     # 사이 넷은 폰의 부하 설정(이슈 #20679·#20848)
    assert "nav.find" in people.PERSON_KEYS


def test_warm_loads_find_from_the_db(db):
    ui.set_nav_find("bogus")
    assert ui.nav_find() == "all"            # 모르는 값은 공장값(이슈 #20646)
    tracker.setting_set(db, "nav.find", "screen")
    phoneslot.warm()
    assert ui.nav_find() == "screen"         # 직접 고른 「화면 필터 먼저」는 그대로다


def test_find_is_in_nav_fingerprint_and_menu_ver():
    ui.set_nav_find("screen")
    v = ui.menu_ver()
    assert console.target_ctx(("/issues", None))["shell"]["find"] == "screen"
    assert 'data-find="screen"' in ui._team_nav("/issues")
    ui.set_nav_find("all")
    assert console.target_ctx(("/issues", None))["shell"]["find"] == "all"
    assert ui.menu_ver() != v and 'data-find="all"' in ui._team_nav("/issues")
    src = pathlib.Path(console.__file__).read_text(encoding="utf-8")
    assert 'ui.set_nav_find(shell.get("find"))' in src


# ── 폰의 부하 설정 넷(이슈 #20679, 띠 #20769, PC 여럿 #20848) ──

@pytest.mark.parametrize("key, kind, options, default, label", [
    ("fab.load", "select", (("top", "맨 위 띠"), ("bot", "맨 아래 띠"), ("both", "위아래 띠"), ("topfab", "맨 위 띠와 ＋ 단추의 고리"),
                            ("all", "세 군데 모두"), ("fab", "＋ 단추의 고리"), ("off", "보이지 않음")), "top", "폰의 부하 표시"),
    ("fab.pcs", "select", (("side", "PC 마다 나란히"), ("lay", "PC 마다 한 겹"), ("one", "관제소 PC 만")), "side", "PC 가 여럿일 때 부하 띠"),
    ("fab.breath", "bool", (), "1", "폰의 부하가 넘을 때 알리기"),
    ("fab.users", "select", (("1", "켬(넘었을 때)"), ("0", "끔")), "1", "＋ 판에 많이 쓰는 것")])
def test_fab_setting_spec(key, kind, options, default, label):
    s = defaults._BY_KEY[key]
    assert (s.group, s.scope, s.kind, s.default, s.label, tuple(s.options)) == ("ui", "person", kind, default, label, options)
    assert key in people.PERSON_KEYS


def test_fab_settings_stand_right_after_nav_find():
    ui_keys = defaults.keys("ui")
    at = ui_keys.index("nav.find")
    assert tuple(ui_keys[at + 1:at + 5]) == ("fab.load", "fab.pcs", "fab.breath", "fab.users")


def test_fab_pcs_description():
    assert defaults._BY_KEY["fab.pcs"].help == (
        "일을 받는 PC 가 둘 이상일 때 폰의 띠를 어떻게 나눌지. 나란히면 오른쪽 끝이, 겹이면 위가 관제소 PC 다. "
        "＋ 단추의 고리는 늘 관제소 PC 만 말한다")


def test_fab_unknown_values_fall_back_to_factory():
    factory = {"load": "top", "breath": "1", "users": "1", "pcs": "side"}
    ui.set_fab("bogus", "bogus", None, "bogus")
    assert ui.fab_shell() == factory
    ui.set_fab("off", False, "0", "one")
    assert ui.fab_shell() == {"load": "off", "breath": "0", "users": "0", "pcs": "one"}
    ui.set_fab("fab", True, "1")                       # 인자 셋이면 띠 꼴은 공장값
    assert ui.fab_shell() == {"load": "fab", "breath": "1", "users": "1", "pcs": "side"}


@pytest.mark.parametrize("value", ["side", "lay", "one"])
def test_fab_pcs_values_pass_set_fab_as_they_are(monkeypatch, value):
    monkeypatch.setattr(ui, "_FAB", ui.fab_shell())
    ui.set_fab("top", "1", "1", value)
    assert ui.fab_shell()["pcs"] == value and value in ui.FAB_PCS and ui.FAB_PCS[0] == "side"


@pytest.mark.parametrize("value", ["top", "bot", "both", "topfab", "all", "fab", "off"])
def test_fab_load_values_pass_set_fab_as_they_are(monkeypatch, value):
    monkeypatch.setattr(ui, "_FAB", ui.fab_shell())
    ui.set_fab(value, "1", "1")
    assert ui.fab_shell()["load"] == value and value in ui.FAB_LOADS


def test_loadstrip_is_two_hidden_strips_and_only_the_top_one_carries_the_settings(monkeypatch):
    monkeypatch.setattr(ui, "_FAB", ui.fab_shell())
    ui.set_fab("both", "0", "1", "lay")
    html = ui.loadstrip_html()
    top, bot = re.findall(r'<div class="loadstrip"[^>]*>', html)
    assert 'id="sg-load" data-at="top"' in top and 'data-load="both" data-breath="0" data-pcs="lay"' in top
    assert 'data-at="bot"' in bot and "data-load" not in bot and "data-breath" not in bot and "data-pcs" not in bot
    assert all(' hidden>' in t and 'role="img" aria-hidden="true"' in t for t in (top, bot))
    assert html.count("<i></i>") == 16 and html.count('<i class="ls1"></i><i class="ls2"></i>') == 2


def test_warm_loads_fab_from_the_db(db):
    phoneslot.warm()
    assert ui.fab_shell() == {"load": "top", "breath": "1", "users": "1", "pcs": "side"}
    for key, v in (("fab.load", "off"), ("fab.breath", "0"), ("fab.users", "0"), ("fab.pcs", "lay")):
        tracker.setting_set(db, key, v)
    phoneslot.warm()
    assert ui.fab_shell() == {"load": "off", "breath": "0", "users": "0", "pcs": "lay"}


def test_fab_rides_the_prebuild_ctx():
    ui.set_fab("fab", "0", "0", "lay")
    ctx = console.target_ctx(("/issues", None))
    assert ctx["shell"]["fab"] == {"load": "fab", "breath": "0", "users": "0", "pcs": "lay"}
    src = pathlib.Path(console.__file__).read_text(encoding="utf-8")
    assert 'ui.set_fab(fab.get("load"), fab.get("breath"), fab.get("users"), fab.get("pcs"))' in src


# ── 하단 칸의 보기 목록(이슈 #20564) ──

def _cell(html, path):
    return re.search(rf'<a href="{re.escape(ui.addr(path))}"[^>]*>', html).group(0)


def _views(tag):
    import html as _h
    m = re.search(r' data-views="([^"]*)"', tag)
    return json.loads(_h.unescape(m.group(1))) if m else None


def test_nav_cells_carry_views_in_the_canonical_order(monkeypatch):
    monkeypatch.setattr(ui, "first_tier", lambda: ("/issues", "/decisions", "/merge", "/sessions"))
    html = ui._team_nav("/issues")
    issues = _cell(html, "/issues")
    assert _views(issues) == [[ui.addr(href), name] for href, name in flow_view.NAV_VIEWS]
    assert [n for _a, n in _views(issues)] == ["작업", "만든 순"]                     # 상태별은 보기가 아니다(이슈 #20619)
    assert 'aria-description="길게 누르면 보기를 고른다"' in issues
    dec = _cell(html, "/decisions")
    assert _views(dec) == [[ui.addr("/decisions" + ("?f=" + v if v else "")), label] for v, label in decisions._FILTERS]
    assert [n for _a, n in _views(dec)] == ["열림", "세션이 정한 것", "만료", "전체"]
    # 보기 줄이 없는 칸은 아무것도 달지 않는다
    for p in ("/merge", "/sessions"):
        c = _cell(html, p)
        assert "data-views" not in c and "aria-description" not in c


def test_a_cell_without_two_views_or_with_a_failing_function_has_none(monkeypatch):
    monkeypatch.setattr(ui, "_NAV_VIEWS", {"/issues": (("/issues", "하나"),), "/decisions": lambda: 1 / 0,
                                           "/merge": lambda: [("/merge", "x"), ("/merge?v=2", "y")]})
    assert ui.nav_views("/issues") == [] and ui.nav_views("/decisions") == [] and ui.nav_views("/none") == []
    assert ui.nav_views("/merge") == [("/merge", "x"), ("/merge?v=2", "y")]
    monkeypatch.setattr(ui, "first_tier", lambda: ("/issues", "/decisions", "/merge", "/sessions"))
    html = ui._team_nav("/issues")
    assert "data-views" not in _cell(html, "/issues") and "data-views" not in _cell(html, "/decisions")
    assert _views(_cell(html, "/merge")) == [[ui.addr("/merge"), "x"], [ui.addr("/merge?v=2"), "y"]]


def test_views_addresses_take_the_prefix_like_the_href(monkeypatch):
    monkeypatch.setattr(ui, "first_tier", lambda: ("/issues", "/decisions", "/merge", "/sessions"))
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    html = ui._team_nav("/decisions")
    dec = _cell(html, "/decisions")
    assert f'href="{ui.addr("/decisions")}"' in dec
    assert ui.base() == "/wd" and all(a.startswith("/wd/decisions") for a, _n in _views(dec))


def test_plan_and_meetings_register_their_views(monkeypatch):
    import plan
    from plugins.meetings import meetings
    import plugin_registry
    with monkeypatch.context() as mp:
        mp.setattr(plugin_registry, "screen_views", lambda screen: [])
        assert ui.nav_views("/plan") == []           # 등록 보기가 없으면 간트 하나뿐이라 고를 보기가 아니다
    assert ui.nav_views("/plan")[-1] == ("/plan?view=gantt", "간트") and len(ui.nav_views("/plan")) >= 2
    assert ui.nav_views("/meetings") == [("/meetings", "확인 필요부터"), ("/meetings?sort=date", "날짜순")]
    assert plan._nav_views()[-1] == ("/plan?view=gantt", "간트")
    assert all("remember" not in a for a, _n in plan._nav_views())


def test_view_bar_marks_data_viewbar_and_decisions_chip_row_does_too():
    bar = ui.view_bar([("/x", "가", True, ""), ("/y", "나", False, "")])
    assert " data-viewbar " in bar and " data-tabs " in bar
    src = (ROOT / "decisions.py").read_text(encoding="utf-8")
    row = re.search(r'<div class="chips"([^>]*)>\{chips\}', src).group(1)
    assert "data-viewbar" in row and "data-tabs" not in row     # 데스크톱 ← → 가 읽는 표지는 결정 줄에 달지 않는다


def test_folded_menu_nav_is_unchanged_without_a_bundle_menu():
    """묶음 넷 메뉴의 `nav()` 는 바이트가 그대로다 — `data-retap` 은 접힌 메뉴의 `_team_nav` 에만 선다."""
    src = (ROOT / "ui.py").read_text(encoding="utf-8")
    body = src.split("def nav(active, solo=False):")[1].split("\ndef ")[0]
    assert "data-retap" not in body and "data-views" not in body


# ── 스크립트의 판정 ──

def _node(expr):
    src = f"global.window={{}};require({json.dumps(str(JS))});const P=window.wdSlotPure;console.log(JSON.stringify({expr}));"
    r = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_look_matches_the_mockup_table():
    keys = ("bn", "fill", "on", "cnt", "bad", "label", "cur")
    got = _node("[{},{wait:1},{wait:120},{fresh:true},{wait:2,fresh:true},{at:'conv',wait:1},{at:'list',fresh:true,back:'이슈'},{n:3,see:4}]"
                ".map(s=>P.look('chat',s))")
    assert [tuple(x[k] for k in keys) for x in got] == [
        ("대화", False, False, "", False, "대화", False),
        ("대화", False, False, "1", False, "대화 — 나를 기다림 1", False),
        ("대화", False, False, "99+", False, "대화 — 나를 기다림 120", False),
        ("새 답", True, False, "", False, "대화 — 새 답", False),
        ("대화", False, False, "2", False, "대화 — 나를 기다림 2", False),       # 표지는 하나만 선다
        ("대화", True, True, "", False, "대화 목록", False),
        ("대화", True, True, "", False, "돌아가기 · 이슈", True),
        ("대화", False, False, "", False, "대화", False)]                       # 남의 수는 안 그린다
    # 지원(#20564 판단 14·16) — 탈 난 창이 있으면 수 대신 문제 표지고, 이름은 「지원(기술지원)」으로 읽는다. 보는 동안은 감춘다
    got = _node("[{},{n:2,bad:0},{n:3,bad:1},{at:'list',n:3,bad:1}].map(s=>P.look('field',s))")
    assert [tuple(x[k] for k in keys) for x in got] == [
        ("지원", False, False, "", False, "지원(기술지원)", False),
        ("지원", False, False, "2", False, "지원(기술지원) — 손댈 창 2", False),
        ("지원", False, False, "", True, "지원(기술지원) — 손댈 창 3 · 문제 1", False),
        ("지원", True, True, "", False, "돌아가기 · 이슈", True)]


def test_choices_are_three_in_a_fixed_order_and_keep_count_and_trouble():
    """차례는 무엇이 단추에 있든 조수·대화·지원이다(판단 8). 단추와 달리 줄은 수와 문제를 함께 보인다(판단 14)."""
    got = _node("['secretary','chat','field'].map(k=>P.choices(k,{see:4,wait:0,fresh:true,n:3,bad:1}))")
    assert [[r["name"] for r in rows] for rows in got] == [["조수", "대화", "지원"]] * 3
    assert [[r["on"] for r in rows] for rows in got] == [[True, False, False], [False, True, False], [False, False, True]]
    sec, chat, field = got[0]
    assert (sec["n"], sec["tone"], sec["say"]) == (4, "see", "볼 것 4")
    assert chat["news"] and "n" not in chat
    assert (field["n"], field["bad"], field["say"]) == (3, 1, "손댈 창 3 · 문제 1")


def test_where_and_press():
    assert _node("['/talk','/talk/12','/talk/12/files','/issues','/talkx','/field'].map(p=>P.where(p,'chat'))") == ["list", "conv", "conv", "", "", ""]
    # 지원의 창은 보통 이슈 화면이라 주소로는 모른다 — 목록만 안다
    assert _node("['/field','/field/12','/issues/3','/talk'].map(p=>P.where(p,'field'))") == ["list", "", "", ""]
    # 조수 창이 열려 있으면 창부터 닫고, 이미 목록이면 창만 닫는다(#20544 판단 14). 연 뒤 600ms 안의 둘째 누름은 치지 않는다(판단 6)
    assert _node("[P.press('',false,9e9),P.press('conv',false,9e9),P.press('list',false,9e9),P.press('list',false,300),"
                 "P.press('',true,9e9),P.press('list',true,9e9),P.press('conv',true,9e9)]") == [
        {"go": "list"}, {"go": "list"}, {"go": "back"}, {}, {"close": True, "go": "list"}, {"close": True}, {"close": True}]
    # 고르개에서 고른 것이면 이미 보고 있는 목록에서 물러나지 않는다(#20564 판단 11)
    assert _node("[P.press('list',false,9e9,true),P.press('list',true,9e9,true),P.press('conv',true,9e9,true),P.press('',false,9e9,true)]") == [
        {}, {"close": True}, {"close": True, "go": "list"}, {"go": "list"}]


def test_a_save_cut_by_leaving_is_resumed_once():
    """끈 폰은 고르면 문서가 바뀐다 — 답을 못 듣고 떠난 저장은 새 문서가 15초 안에만, 서버가 아직 옛 값으로 그렸을 때만 이어받는다."""
    assert _node("[P.resume(null,1000,'secretary'),P.resume({k:'field',t:1000},2000,'secretary'),P.resume({k:'field',t:1000},2000,'field'),"
                 "P.resume({k:'field',t:1000},16001,'secretary'),P.resume({k:'x',t:1000},2000,'secretary')]") == ["", "field", "", "", ""]


def test_stale_answers_do_not_undo_a_switch():
    """저장하는 동안, 누르고 있는 동안, 그리고 저장보다 앞서 센 답의 자리 값은 버린다(8절, 판단 15)."""
    assert _node("[P.accept({at:10},{saving:true,saved:0}),P.accept({at:10},{holding:true,saved:0}),P.accept({at:10},{saved:11}),"
                 "P.accept({at:12},{saved:11})]") == [False, False, False, True]


def test_bundled_after_secwin_and_in_the_stage_shell():
    import stageshell
    parts = list(ui.SHELL_JS_PARTS)
    assert parts.index(ui.SECWIN_JS) < parts.index(ui.NAVPICK_JS) == parts.index(ui.NAVVIEWS_JS) - 1 == parts.index(ui.PHONESLOT_JS) - 2
    doc = stageshell.render_shell("/issues")
    assert 0 < doc.index(ui.NAVPICK_JS_URL) < doc.index(ui.NAVVIEWS_JS_URL) < doc.index(ui.PHONESLOT_JS_URL)
    # 길게 누르기는 한 곳이 받는다 — 조수 창 스크립트의 옛 손잡이(저장소 고르개)가 남으면 둘이 함께 돈다
    assert "data-sec-hold" not in ui.SECWIN_JS and "data-sec-hold" not in _btn(None)
    # 저장소 고르개의 새 자리는 조수 창 머리의 칩이다(판단 7) — 옛 정규식은 함수 뒤 어디든 `openPick(` 이 있으면 참이라 아무것도 못 잡았다.
    # 칩(`data-secwin-chip`)을 누르는 갈래가 고르개를 연다 — 같은 줄에 칩 선택자와 openPick 호출이 있다
    assert re.search(r"closest\('\[data-secwin-chip\]'\)\).*openPick\(", ui.SECWIN_JS)


# ── 취소는 길게 누르기가 아니다(이슈 #149) — 뜬 뒤의 손짓은 tests/test_navpick.py ──

_HOLD_HARNESS = r"""
// 가짜 문서 — 길게 누르기 배선(pointerdown·pointerup·pointercancel)과 고르개를 여는 부름, 저장(fetch)만 본다
const fetched = [], opened = [], on = {};
function el(){ const o = {attrs: {'data-slot': 'secretary'}, style: {setProperty(){}}, classList: {add(){}, remove(){}, toggle(){}, contains(){ return false; }},
  isConnected: true, hidden: false, textContent: '', offsetWidth: 0, className: '', children: [],
  getAttribute(k){ return k in this.attrs ? this.attrs[k] : null; }, setAttribute(k, v){ this.attrs[k] = v; }, removeAttribute(k){ delete this.attrs[k]; },
  querySelector(){ return el(); }, querySelectorAll(){ return []; }, closest(s){ return /secbtn/.test(s) ? btn : null; },
  appendChild(){}, remove(){}, addEventListener(){}, dispatchEvent(){} }; return o; }
const btn = el();
global.window = global; global.W = global;
global.document = {readyState: 'complete', body: {classList: {contains(){ return false; }}, appendChild(){}}, visibilityState: 'visible',
  querySelector(s){ return /secbtn/.test(s) ? btn : /data-token/.test(s) ? {getAttribute(){ return 't'; }} : null; },
  querySelectorAll(){ return []; }, getElementById(){ return null; }, createElement(){ return el(); }, addEventListener(){} };
global.addEventListener = (t, f) => { (on[t] = on[t] || []).push(f); };
global.dispatchEvent = () => true; global.Event = function(){};
global.matchMedia = () => ({matches: true});
global.requestAnimationFrame = f => setTimeout(f, 5);
global.location = {pathname: '/issues', search: '', hash: ''};
global.localStorage = {getItem(){ return null; }, setItem(){}}; global.sessionStorage = global.localStorage;
global.esqFeel = {K: {hold: 40, slop: 8, buzz: 1, note: 10, noteAct: 10, again: 600, eat: 450}};
global.fetch = (u, o) => { fetched.push(u); return Promise.resolve({ok: true, json: () => Promise.resolve({ok: true, at: 1})}); };
require(NAVPICK_PATH);                                      // 길게 누르기를 재는 일은 고르개 파일 몫이다 — 여는 부름만 엿듣는다
global.wdNavPick.open = o => { opened.push(o); return true; };
require(JS_PATH);
const fire = (t, o) => (on[t] || []).forEach(f => f(Object.assign({type: t, target: btn, button: 0, pointerId: 7, clientX: 5, clientY: 5}, o || {})));
const wait = ms => new Promise(r => setTimeout(r, ms));
let clicked = 0;
const click = () => { let stopped = false; (on.click || []).forEach(f => f({preventDefault(){}, stopImmediatePropagation(){ stopped = true; }})); return stopped; };
"""


def _hold(body):
    src = _HOLD_HARNESS.replace("NAVPICK_PATH", json.dumps(str(ROOT / "web" / "navpick.js"))).replace("JS_PATH", json.dumps(str(JS))) + "(async () => {" + body + "})().catch(e => { console.error(e); process.exit(1); });"
    r = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_a_cancelled_long_press_opens_nothing():
    """짝으로 잰다 — 끝까지 누르면 고르개가 누른 손가락을 받아 뜨고(양성 대조), 도중에 pointercancel 이 오거나 8px 넘게 움직이면 안 뜬다.
    뜨기만 해서는 저장하지 않는다. 취소 뒤에는 click 도 삼키지 않는다(누른 적 없는 것으로 돌아간다)."""
    kept = _hold("""
      fire('pointerdown'); await wait(120);
      const o = opened[0] || {}, b = fetched.length;
      console.log(JSON.stringify({n: opened.length, held: o.held, rows: (o.rows || []).map(r => r.key), fetched: b}));""")
    assert kept == {"n": 1, "held": {"id": 7, "x": 5, "y": 5}, "rows": ["secretary", "chat", "field"], "fetched": 0}
    cancelled = _hold("""
      fire('pointerdown'); await wait(10); fire('pointercancel'); await wait(120);
      console.log(JSON.stringify({n: opened.length, fetched: fetched.length, eaten: click(), slot: btn.getAttribute('data-slot')}));""")
    assert cancelled == {"n": 0, "fetched": 0, "eaten": False, "slot": "secretary"}
    # 움직여 취소하고 0.5초를 넘겨 떼면 아무 일도 없다 — 따라온 click 도 삼킨다
    moved = _hold("""
      fire('pointerdown'); fire('pointermove', {clientX: 20}); await wait(120); fire('pointerup', {clientX: 20});
      console.log(JSON.stringify({n: opened.length, fetched: fetched.length, eaten: click()}));""")
    assert moved == {"n": 0, "fetched": 0, "eaten": True}
    # 취소 뒤 새 누름은 다시 된다(누르던 기록이 남아 막지 않는다)
    again = _hold("""
      fire('pointerdown'); await wait(10); fire('pointercancel');
      fire('pointerdown'); await wait(120);
      console.log(JSON.stringify({n: opened.length}));""")
    assert again == {"n": 1}


def test_a_failed_save_puts_only_the_button_back():
    """고르면 단추가 먼저 바뀌고 저장이 나가며 화면도 바로 열린다. 저장이 안 되면 단추만 되돌리고 말한다(판단 12) — 껍데기에서 잰다.
    되는 저장을 짝으로 둔다. 끈 폰은 문서가 바뀌어 tests/live/phone-slot.mjs 가 잰다."""
    body = """
      let end; const went = [], shown = [];
      document.body.classList.contains = c => c === 'stage-shell';
      document.body.appendChild = e => shown.push(e.className);
      global.wdStageShell = {slot: k => went.push(k)};
      global.fetch = (u, o) => { fetched.push(o.body.get('value')); return new Promise((r, j) => { end = SAVED ? () => r({ok: true, json: () => Promise.resolve({ok: true, at: 5})}) : () => j(new Error('끊김')); }); };
      fire('pointerdown'); await wait(120);
      opened[0].pick('field');
      const now = btn.getAttribute('data-slot');
      end(); await wait(5);
      console.log(JSON.stringify({now, sent: fetched, went, after: btn.getAttribute('data-slot'), shown}));"""
    failed, saved = _hold(body.replace("SAVED", "false")), _hold(body.replace("SAVED", "true"))
    assert failed == {"now": "field", "sent": ["field"], "went": ["field"], "after": "secretary", "shown": ["slotnote"]}
    assert saved == {"now": "field", "sent": ["field"], "went": ["field"], "after": "field", "shown": []}


def test_a_pane_drawn_before_the_save_does_not_undo_the_pick():
    """껍데기에서 고르면 저장과 새 칸 싣기가 함께 떠난다 — 저장보다 먼저 그려진 칸은 옛 단추를 들고 온다(라이브에서 한 번 되돌아갔다).
    그 칸에는 껍데기가 제 값을 넣어 주고, 저장 뒤의 서버 답을 들은 칸(다른 폰이 바꿨다)의 값은 받는다."""
    assert _node("[P.newer(0,1000,{saved:5,doneAt:2000}),P.newer(0,2000,{saved:5,doneAt:2000}),P.newer(4,9000,{saved:5,doneAt:2000}),"
                 "P.newer(6,1000,{saved:5,doneAt:2000}),P.newer(0,1000,{saved:0,doneAt:0})]") == [False, True, False, True, True]
    got = _hold("""
      document.body.classList.contains = c => c === 'stage-shell';
      global.wdStageShell = {slot(){}};
      fire('pointerdown'); await wait(120); opened[0].pick('field'); await wait(20); fire('pointerup');
      let k = 'chat', at = 0; const puts = [];
      const pane = {performance: {timeOrigin: Date.now() - 1000}, wdSlot: {kind: () => k, heard: () => at, put: (v, t) => { puts.push([v, t]); k = v; }, marks: () => ({})}};
      window.wdSlot.mirror(pane, '/field', '이슈');
      const stale = btn.getAttribute('data-slot');
      k = 'chat'; at = 99; window.wdSlot.mirror(pane, '/field', '이슈');
      console.log(JSON.stringify({stale, puts, other: btn.getAttribute('data-slot')}));""")
    assert got == {"stale": "field", "puts": [["field", 1]], "other": "chat"}


# ── 팀이 잠근 끝 단추(이슈 #20575, 시안 12절) ──

def test_the_picker_is_plain_unless_the_team_locked():
    """안 잠겼으면 고르개는 종전 그대로(줄도 링크도 없다). 문서 뿌리 `data-team-lock` 에 칸이 있으면 지금 줄 말고는 못 고르게 하고 링크 줄을 단다."""
    probe = """
      document.documentElement = {getAttribute: k => k === 'data-team-lock' ? LOCKATTR : null};
      fire('pointerdown'); await wait(120);
      const o = opened[0];
      console.log(JSON.stringify({rows: o.rows.map(r => [r.key, !!r.on, !!r.off]), lock: o.lock || null}));"""
    plain = _hold(probe.replace("LOCKATTR", "null"))
    assert plain == {"rows": [["secretary", True, False], ["chat", False, False], ["field", False, False]], "lock": None}
    locked = _hold(probe.replace("LOCKATTR", json.dumps("chat.phone_slot")))
    assert locked["rows"] == [["secretary", True, False], ["chat", False, True], ["field", False, True]]
    assert locked["lock"] == {"text": "팀이 잠갔다 — 설정에서 보기", "href": "/settings?at=chat.phone_slot"}
    other = _hold(probe.replace("LOCKATTR", json.dumps("nav.retap")))
    assert other == plain


def test_a_409_save_says_locked_and_the_next_picker_shows_the_lock():
    """저장하는 사이 잠겼다(문서는 아직 모른다) — 단추만 되돌리고 같은 글로 말하고, 그 뒤 고르개는 잠긴 꼴로 뜬다."""
    got = _hold("""
      const spans = [], mk = document.createElement;
      document.createElement = t => { const o = mk(t); o.tag = t; if (t === 'span') spans.push(o); return o; };
      document.body.classList.contains = c => c === 'stage-shell';
      global.wdStageShell = {slot(){}};
      global.fetch = (u, o) => Promise.resolve({ok: false, status: 409, json: () => Promise.resolve({ok: false, error: '팀이 잠갔다'})});
      fire('pointerdown'); await wait(120); fire('pointerup');
      opened[0].pick('field'); await wait(20);
      fire('pointerdown'); await wait(120);
      const o = opened[opened.length - 1];
      console.log(JSON.stringify({after: btn.getAttribute('data-slot'), said: spans.map(s => s.textContent), off: o.rows.map(r => !!r.off), lock: !!o.lock}));""")
    assert got["after"] == "secretary" and "팀이 잠갔다 — 설정에서 보기" in got["said"]
    assert got["off"] == [False, True, True] and got["lock"] is True
