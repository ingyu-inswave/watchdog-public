"""설정 카드 「PC 에 붙기」(이슈 #20898 작업 8) — 카드의 꼴과 `POST /settings/term/<일>`.

길의 시험은 문을 세운 루프백 콘솔에 진짜 요청을 보낸다. 산 셸은 `termdoor` 의 대역이다 — 셸을 띄우지 않는다."""
import html
import json
import re
import time
import urllib.parse

import pytest

import config
import defaults
import devdoor
import findlist
import pcs
import relayproto
import settings_page
import term_view
import termdoor
import termhosts
import termkeys
import termset_view
from helpers import relay_request
from test_termkeys import GUEST, _ask_far, _db, clock, door, gate, stand, term  # noqa: F401 — 켜진 콘솔과 등록한 브라우저

NOW = time.time()
KEY = b"k" * 32
REGISTERED = devdoor.Device(1, "PC", "device")
PASSED = devdoor.Device(0, "통과", "pass")


@pytest.fixture
def shells(monkeypatch):
    """산 셸의 대역 — 줄을 더하면 그 셸이 돈다. 닫은 것은 `.ended` 에 남고, `.stuck` 에 든 PC 의 셸은 안 끝난다."""
    class Rows(list):
        ended, stuck = [], set()
    rows = Rows()
    rows.ended, rows.stuck = [], set()

    def gone(what, keep):
        rows.ended.append(what)
        left = sorted(r["pc"] for r in rows if not keep(r) and r["pc"] in rows.stuck)
        rows[:] = [r for r in rows if keep(r) or r["pc"] in left]
        return left
    monkeypatch.setattr(termdoor, "shells", lambda: [dict(r) for r in rows])
    monkeypatch.setattr(termdoor, "end_device", lambda d: gone(("device", d), lambda r: r["dev"] != d))
    monkeypatch.setattr(termdoor, "end_all", lambda why: gone(("all", why), lambda r: False))
    monkeypatch.setattr(termdoor, "end", lambda pc, why: gone((pc, why), lambda r: r["pc"] != pc) == [])
    return rows


def _shell(pc, dev=""):
    return {"pc": pc, "since": int(NOW) - 600, "dev": dev, "dev_label": "", "quiet": 120, "viewing": False}


@pytest.fixture
def lit(monkeypatch, shells):  # noqa: F811
    """켜진 기능과 켜진 문."""
    monkeypatch.setenv("WATCHDOG_TERM", "1")
    monkeypatch.setattr(devdoor, "can_stand", lambda: True)
    monkeypatch.setattr(devdoor, "active", lambda: True)
    monkeypatch.setattr(termkeys, "GATE", termkeys.Gate())
    _db(lambda c: defaults.put(c, "term.on", "1"))
    return shells


def _card(relay=False, me=REGISTERED, **kw):
    return termset_view.card("TOK", relay=relay, me=None if relay else me, label="Chrome · Linux", now=NOW, **kw)


def _seen(card):
    """태그와 감춘 것을 걷은 글 — 감춘 덩이는 `hidden` 이 붙은 요소째 뺀다."""
    out, depth, skip = [], 0, None
    for m in re.finditer(r"<(/?)([a-z0-9]+)([^>]*)>|([^<]+)", card):
        close, tag, attrs, text = m.groups()
        if text is not None:
            if skip is None:
                out.append(text)
        elif tag in ("input", "br", "hr", "img"):
            continue
        elif close:
            depth -= 1
            if skip == depth:
                skip = None
        else:
            if skip is None and re.search(r"\shidden(\s|$)", attrs):
                skip = depth
            depth += 1
    return " ".join(html.unescape(" ".join(out)).split())


def _rows(card):
    return re.findall(r'<li data-dev="(\d+)"', card)


def _save(name, **kw):
    _db(lambda c: termhosts.save(c, {"name": name, "kind": "linux", "host": name + ".lan", **kw}, NOW))


# ── 꺼졌을 때 ────────────────────────────────────────────────────────────────

def test_off_has_turn_on_and_one_line(shells, monkeypatch):
    monkeypatch.setattr(devdoor, "active", lambda: False)
    card = _card(me=None)
    seen = _seen(card)
    assert "꺼져 있다" in seen and 'data-post="on"' in card
    assert "켜도 허락한 기기에서만 터미널이 열린다" in seen
    for gone in ("터미널을 허락한 기기", "붙기만 하는 PC", "연 기록", "<select"):
        assert gone not in card
    assert term_view.LIMIT in html.unescape(card) and card.count(html.escape(term_view.LIMIT)) == 1


@pytest.mark.parametrize("relay,me,door_on,can", [
    (False, REGISTERED, True, True), (False, None, False, True), (False, PASSED, True, False), (False, None, True, False), (True, None, True, False),
    (True, None, False, False)])
def test_who_sees_turn_on(shells, monkeypatch, relay, me, door_on, can):
    monkeypatch.setattr(devdoor, "can_stand", lambda: True)
    monkeypatch.setattr(devdoor, "active", lambda: door_on)
    card = _card(relay=relay, me=me)
    assert ('data-post="on"' in card) is can
    assert ("켜는 것은 직접 주소로 연 관제소에서만 한다" in card) is relay
    assert ("직접 주소의 설정 열기" in card) is relay


def test_it_says_why_a_saved_on_is_still_off(shells, monkeypatch):
    """사본 DB 로 뜬 콘솔이나 암호를 못 쓰는 PC 에서는 켜도 꺼진 채다 — 단추를 되풀이해 누르게 두지 않는다."""
    monkeypatch.delenv("WATCHDOG_TERM", raising=False)
    _db(lambda c: defaults.put(c, "term.on", "1"))
    monkeypatch.setattr(termkeys, "on", lambda c: False)
    card = _card()
    assert 'data-post="on"' not in card and "사본 DB 로 뜬 관제소에서는 켜지지 않는다" in card
    monkeypatch.setattr(termset_view.termcrypt, "available", lambda: False)
    assert "libcrypto" in _card()


# ── 켜졌을 때 ────────────────────────────────────────────────────────────────

def test_on_has_four_blocks_and_the_limit(lit):
    seen = _seen(_card())
    at = [seen.index(t) for t in ("켜져 있다", "터미널을 허락한 기기", "붙기만 하는 PC", "도메인으로 연 화면에서", "연 기록")]
    assert at == sorted(at)
    assert "밖에서 쓸 폰은 사무실에 있을 때 허락해 둔다. " + term_view.LIMIT in seen
    assert "훔친" not in seen


def test_domain_cannot_allow_and_links_to_the_direct_address(lit, monkeypatch):
    monkeypatch.setattr(config, "OPS_SVC_BASE", "https://direct.example:8097")
    near, far = _card(), _card(relay=True)
    assert 'data-act="rx"' in near and "data-rx" in near and "도메인으로 연 화면이다" not in near
    assert 'data-act="rx"' not in far and "data-rx" not in far and "data-self" not in far
    assert "도메인으로 연 화면이다" in far and "watchdog term allow" in far
    link = re.search(r'<a [^>]*href="([^"]+)"[^>]*target="_blank"', far)[1]
    assert html.unescape(link) == "https://direct.example:8097/settings#sec-term"
    assert "://" not in link                                           # 도메인 길의 주소 바꿔 쓰기가 못 보는 꼴
    assert 'data-post="off"' in far and "<select" in far                # 끄기와 시간은 도메인에서도 된다


@pytest.mark.parametrize("me,door_on,why", [(None, False, "직접 주소의 문이 꺼져 있다"), (PASSED, True, "직접 주소의 문에 등록한 기기가 아니다")])
def test_direct_address_without_registration(lit, monkeypatch, me, door_on, why):
    monkeypatch.setattr(devdoor, "active", lambda: door_on)
    card = _card(me=me)
    assert "이 기기로는 허락하지 못한다" in card and why in card and "등록한 기기 보기" in card
    assert 'data-act="rx"' not in card and "data-self" not in card
    monkeypatch.setattr(devdoor, "can_stand", lambda: False)               # 문이 설 수 없는 관제소에는 가리킬 카드가 없다
    card = _card(me=None)
    assert "등록한 기기 보기" not in card and "watchdog term allow" in card


def test_device_rows_say_way_time_and_shell(lit):
    a = termkeys._add(KEY, "Chrome · Linux", "direct")
    b = termkeys._add(KEY, "Chrome · Linux", "domain")
    lit.append(_shell("lg", b["id"]))

    def log(c):
        i = termhosts.log_open(c, {"name": "tower"}, a["id"], a["label"], "direct", NOW - 3 * 3600)
        termhosts.log_close(c, i, "exit", NOW - 2 * 3600)
    _db(log)
    card = _card()
    one, two = re.findall(r'<li data-dev=.*?</li>', card, re.S)
    assert "Chrome · Linux" in _seen(one) and "직접 주소" in _seen(one) and "2시간 전 씀" in _seen(one) and "쥐고" not in _seen(one)
    assert "Chrome · Linux 2" in _seen(two) and "도메인" in _seen(two) and "lg 셸을 쥐고 있다" in _seen(two) and "2분 전 씀" in _seen(two)
    assert "지금 쥔 lg 셸과 거기서 돌던 것도 바로 끝난다" in two and "바로 끝난다" not in one
    assert "도메인으로 열고" in two and a["created"][:16].replace("T", " ") + " 에 허락한 기기다" in one
    assert "끊기" in _seen(one) and "허락을 끊는다" not in _seen(one)          # 확인은 눌러야 펴진다
    opened = _card(ask="drop:" + b["id"])
    assert "허락을 끊는다" in _seen(re.findall(r'<li data-dev=.*?</li>', opened, re.S)[1])


def test_names_are_escaped(lit):
    termkeys._add(KEY, "<b>x</b>", "domain")
    _save("box", memo='"><script>1</script>')
    card = _card()
    assert "<script>" not in card and "<b>x</b>" not in card


def test_off_asks_only_with_a_live_shell(lit):
    assert "바로 끝난다" not in _card()
    lit += [_shell("lg"), _shell("esq-143")]
    asked = _seen(_card(ask="off"))
    assert "끄면 지금 도는 셸 2개(lg, esq-143)와 거기서 돌던 것도 바로 끝난다." in asked
    assert "끄면 지금" not in _seen(_card())


def test_empty_list_is_not_drawn(lit):
    card = _card()
    block = card[card.index("붙기만 하는 PC"):card.index("도메인으로 연 화면에서")]
    assert "<ul" not in block and "아직 없다." in block
    _save("esq-143")
    block = _card()[card.index("붙기만 하는 PC"):]
    assert "<ul" in block and "아직 없다." not in block
    assert "<table" not in card and "연 적이 없다" in card


def test_registered_pcs_are_named_as_coming_by_themselves(lit, monkeypatch):
    monkeypatch.setattr(pcs, "current_board", lambda now=None: [{"name": "lg"}, {"name": "tower"}])
    assert "위 「PC」 카드에 등록한 lg 와 tower 는 저절로 선다." in _seen(_card())
    monkeypatch.setattr(pcs, "current_board", lambda now=None: [])
    assert "저절로 선다" not in _card()


def test_edit_form_shows_saved_values(lit):
    _save("win", kind="windows", host="win.lan", user="me", port="3390", memo="회의실")
    form = re.search(r'<form[^>]*data-for="win".*?</form>', _card(), re.S)[0]
    for name, value in (("old", "win"), ("name", "win"), ("host", "win.lan"), ("user", "me"), ("port", "3390"), ("memo", "회의실")):
        assert re.search(rf'<input[^>]*name="{name}"[^>]*value="{value}"', form), name
    assert re.search(r'value="windows"[^>]*checked', form) and not re.search(r'value="linux"[^>]*checked', form)
    new = re.search(r'<form[^>]*data-for="".*?</form>', _card(), re.S)[0]
    assert re.search(r'name="port"[^>]*value="22"', new) and re.search(r'value="linux"[^>]*checked', new)
    assert "비밀번호와 키는 여기서 받지 않는다" in new and "data-draft=" in new and "data-draft=" in form


def test_phone_shell_does_not_hide_the_forms(lit):
    """셸의 폰 규칙은 `[data-pc]`(PC 꼴에만 서는 것)를 감춘다. 카드가 그 이름을 쓰면 폰에서 「더하기」와 「고치기」를 눌러도 폼이 안 보인다."""
    with open("web/shell.css", encoding="utf-8") as f:
        assert "[data-pc]{display:none}" in f.read()          # 그 규칙이 사라지면 이 시험도 걷는다
    with open("web/termset.js", encoding="utf-8") as f:
        assert "data-pc" not in _card() + f.read()


def test_select_keeps_the_open_mark_of_the_shell():
    """`select` 의 펴는 표시는 셸이 배경 그림으로 그린다. 카드의 규칙이 `background` 줄임꼴로 덮으면 고르개가 글 칸처럼 보인다."""
    with open("web/termset.css", encoding="utf-8") as f:
        rules = re.findall(r"([^{}]*select[^{}]*)\{([^}]*)\}", f.read())
    assert rules and not [r for r in rules if re.search(r"background\s*:", r[1])]


def test_delete_says_the_shell_goes_too(lit):
    _save("esq-143")
    lit.append(_shell("esq-143"))
    seen = _seen(_card(ask="del:esq-143"))
    assert "esq-143 을 목록에서 지운다. 지금 도는 셸과 거기서 돌던 것도 바로 끝난다." in seen
    lit.clear()
    assert "esq-143 을 목록에서 지운다." in _seen(_card(ask="del:esq-143")) and "바로 끝난다" not in _card(ask="del:esq-143")


def test_log_is_folded_and_thirty_days(lit, monkeypatch):
    order = []
    monkeypatch.setattr(termdoor, "shells", lambda: order.append("shells") or [])
    real = termhosts.log_rows
    monkeypatch.setattr(termhosts, "log_rows", lambda *a, **k: order.append("rows") or real(*a, **k))

    def log(c):
        for pc, ago, took, why in (("old", 31 * 86400, 60, "exit"), ("lg", 7200, 4320, "idle"), ("tower", 600, 20, "user")):
            i = termhosts.log_open(c, {"name": pc}, "1", "Chrome · Linux", "domain", NOW - ago)
            termhosts.log_close(c, i, why, NOW - ago + took)
        termhosts.log_open(c, {"name": "box"}, "1", "폰", "direct", NOW - 300)
    _db(log)
    card = _card()
    fold = re.search(r"<details[^>]*>.*?</details>", card, re.S)[0]
    assert "<details open" not in card and "최근 30일" in fold and "old" not in _seen(fold)
    table = re.search(r"<table.*?</table>", fold, re.S)[0]
    lines = [_seen(r) for r in re.findall(r"<tr>.*?</tr>", table, re.S)]
    assert lines[0] == "언제 PC 기기 연 시간 끝난 까닭"
    assert "box" in lines[1] and "폰 · 직접 주소" in lines[1] and lines[1].endswith("아직 열려 있다")
    assert "tower" in lines[2] and "1분 안" in lines[2] and lines[2].endswith("사람이 끝냄")
    assert "1시간 12분" in lines[3] and "Chrome · Linux · 도메인" in lines[3] and lines[3].endswith("안 써서 닫음")
    assert order == ["shells", "rows"]                                 # 창 없이 끝난 셸이 열린 것으로 보이지 않게


def test_every_reason_has_words():
    import termhold
    assert set(termhold.WHYS) | {"unreach", "taken"} <= set(termset_view.WHY)


def test_selects_show_the_settings(lit):
    _db(lambda c: defaults.put(c, "term.domain", "0"))
    card = _card()
    assert re.findall(r'<select [^>]*name="([a-z_]+)"', card) == ["term_domain", "term_keep_min", "term_idle_min"]
    assert '<option value="0" selected>안 연다</option>' in card
    assert '<option value="30" selected>30분</option>' in card and '<option value="0">안 닫음</option>' in card


# ── 설정 화면 안에서 ─────────────────────────────────────────────────────────

def test_settings_stand_once_in_the_new_card(lit):
    page = settings_page.render_page("TOK")
    assert page.count('id="sec-term"') == 1 and "sec-g-term" not in page
    assert page.index('id="sec-pc"') < page.index('id="sec-term"') < page.index('id="sec-app"')
    assert page.index("</form>", page.index('class="set-form"')) < page.index('id="sec-term"')
    assert 'name="term_on"' not in page and page.count('name="term_domain"') == 1
    assert page.index('href="#sec-pc"') < page.index('href="#sec-term"') < page.index('href="#sec-app"')
    ids = [c[0] for c in settings_page.CARDS]
    assert ids.index("sec-term") == ids.index("sec-pc") + 1


def test_card_failure_stays_in_the_card(lit, monkeypatch):
    monkeypatch.setattr(termset_view, "card", lambda *a, **k: 1 / 0)
    page = settings_page.render_page("TOK")
    assert "못 읽었다: ZeroDivisionError" in page and 'id="sec-app"' in page


def test_search_finds_the_card_by_the_words_of_its_settings():
    rows = _db(lambda c: findlist.SOURCES["settings"].items(c))
    assert not [e for e in rows if e.at.startswith("term.")]
    row, = [e for e in rows if e.at == "sec-term"]
    for word in ("터미널", "창을 닫은 뒤", "안 쓰면 닫는"):
        assert findlist.norm(word) in " ".join(row.fields if hasattr(row, "fields") else row[3])


# ── 길 ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def act(term, shells):  # noqa: F811
    """`act(일, 칸들, far=False)` → (코드, 답)."""
    def go(action, far=False, cookie=None, token=None, headers=None, **form):
        form = {"token": term.page if token is None else token, **form}
        path = "/settings/term/" + action
        if far:
            code, _h, data = relay_request(term.srv, "POST", path, {"Content-Type": "application/x-www-form-urlencoded", **(headers or {})},
                                           urllib.parse.urlencode(form).encode())
            text = data.decode()
        else:
            r = term.door.post(path, form, headers, cookie=term.cookie if cookie is None else cookie)
            code, text = r.code, r.text
        return code, json.loads(text) if text.startswith("{") else text
    go.term, go.shells = term, shells
    return go


def _on():
    return _db(lambda c: defaults.get(c, "term.on"))


def _turn(value):
    _db(lambda c: defaults.put(c, "term.on", value))


def test_registered_browser_turns_it_on(act):
    _turn("0")
    code, out = act("on")
    assert code == 200 and _on() is True and "켜져 있다" in out["card"] and 'id="sec-term"' in out["card"] and " data-item " in out["card"]


def test_turning_on_is_refused_elsewhere(act, monkeypatch):
    """켜기는 허락과 같은 자리에서만 한다 — 화면에 단추가 없는 것으로는 모자라다."""
    _turn("0")
    passed = devdoor.pass_cookie(act.term.door.token_path.read_text().strip())
    passed = passed if isinstance(passed, str) else f'{passed["name"]}={passed["value"]}'
    assert act("on", far=True)[0] == 403 and _on() is False
    assert act("on", far=True, headers={"Cookie": act.term.cookie})[0] == 403 and _on() is False
    assert act("on", cookie=passed)[0] == 403 and _on() is False
    assert act("on", cookie="")[0] == 401 and _on() is False
    assert act("on", far=True, headers=GUEST)[0] in (403, 404) and _on() is False
    assert act("on", token="x")[0] == 403 and _on() is False

    def unknown():
        raise devdoor.DoorUnknown()
    monkeypatch.setattr(termset_view.devdoor, "active", unknown)
    assert termset_view.may_turn_on(False, None) is False


def test_without_the_door_the_direct_address_turns_it_on(stand, shells, monkeypatch):  # noqa: F811
    monkeypatch.setenv("WATCHDOG_TERM", "1")
    r = stand.post("/settings/term/on", {"token": stand.page_token})
    assert r.code == 200 and _on() is True


@pytest.mark.parametrize("marks", [{}, {"_live": "1"}, {"_form": "settings"}, {"_form": "settings", "_changed": "term_on"}])
def test_the_general_save_never_turns_it_on(act, marks):
    """일반 저장 길은 온 자리를 안 잰다. 그 길로 켤 수 있으면 도메인에서 켜는 것이 된다."""
    _turn("0")
    got = settings_page.handle_save({k: [v] for k, v in {"term_on": "1", **marks}.items()})
    assert _on() is False and (got[0] == 400) is ("_live" in marks)


def test_factory_undo_cannot_turn_it_on(act):
    import factory_view
    _turn("0")
    _db(lambda c: defaults.follow_team(c, "term.on"))
    for do in ("unfollow", "undo", "follow", "back"):
        code, _out = factory_view.handle({"do": [do], "act": [do], "kind": ["spec"], "key": ["term.on"], "value": ["1"]})
        assert code >= 400 and _on() is False, do


@pytest.mark.parametrize("do", ["set", "clear", "own", "follow", "see"])
def test_the_team_value_form_cannot_touch_it(act, do):
    """팀 값 폼의 길도 온 자리를 안 잰다 — 이 칸은 제 카드에서만 바뀐다."""
    import teamset_view
    _turn("0")
    code, out = teamset_view.handle({"act": [do], "key": ["term.on"], "value": ["1"], "term_on": ["1"]})
    assert code == 400 and "제 카드에서만" in out["msg"] and _on() is False


def _get(key):
    return _db(lambda c: defaults.get(c, key))


def _send(act, far, path, /, **form):
    """도메인이나 직접 주소에서 아무 길로나 보낸다 → 코드."""
    form = {"token": act.term.page, **form}
    if far:
        return relay_request(act.term.srv, "POST", path, {"Content-Type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode(form).encode())[0]
    return act.term.door.post(path, form, cookie=act.term.cookie).code


@pytest.mark.parametrize("far", [True, False])
def test_the_three_choices_save_from_the_domain(act, far):
    """시간 둘과 「안 연다」는 어디서나 된다."""
    for name, value, key, got in (("term_keep_min", "120", "term.keep_min", "120"), ("term_idle_min", "240", "term.idle_min", "240"),
                                  ("term_domain", "0", "term.domain", False)):
        assert _send(act, far, "/settings/save", _live="1", **{name: value}) == 204 and _get(key) == got


DOMAIN_WAYS = {"card": ("/settings/term/domain", lambda v: {"value": v}),
               "live": ("/settings/save", lambda v: {"_live": "1", "term_domain": v}),
               "form": ("/settings/save", lambda v: {"_form": "settings", "_changed": "term_domain", "term_domain": v}),
               # 공장값이 「연다」다 — 지금 내 값을 맞게 실으면 그 값을 지우고 공장값으로 간다
               "factory": ("/settings/factory", lambda v: {"act": "follow", "kind": "spec", "key": "term.domain", "value": "0" if v == "1" else "1"}),
               "team": ("/settings/team", lambda v: {"act": "follow" if v == "1" else "own", "key": "term.domain", "value": v})}


@pytest.mark.parametrize("far", [True, False], ids=["domain", "direct"])
@pytest.mark.parametrize("way", DOMAIN_WAYS)
def test_only_the_card_on_the_direct_address_opens_the_domain(act, way, far):
    """「안 연다」는 팀 서버 운영자와 같은 출처의 다른 앱을 막는 칸이다 — 그쪽이 도로 열 수 있으면 막은 것이 아니다."""
    path, form = DOMAIN_WAYS[way]
    _db(lambda c: defaults.put(c, "term.domain", "0"))
    code = _send(act, far, path, **form("1"))
    assert _get("term.domain") is (way == "card" and not far), code
    assert (code == 200) is (way == "card" and not far) or way == "form"
    _db(lambda c: defaults.put(c, "term.domain", "1"))
    _send(act, far, path, **form("0"))
    assert _get("term.domain") is (way not in ("card", "live")), "닫기는 카드와 바로 남기기로 어디서나 되고, 나머지 길은 이 칸을 안 만진다"


def test_opening_the_domain_needs_the_registered_browser(act, monkeypatch):
    _db(lambda c: defaults.put(c, "term.domain", "0"))
    passed = devdoor.pass_cookie(act.term.door.token_path.read_text().strip())
    passed = passed if isinstance(passed, str) else f'{passed["name"]}={passed["value"]}'
    code, out = act("domain", cookie=passed, value="1")
    assert code == 403 and "직접 주소" in out["error"] and _get("term.domain") is False
    assert act("domain", far=True, headers={"Cookie": act.term.cookie}, value="1")[0] == 403 and _get("term.domain") is False
    for odd in ("", "2", "on"):
        assert act("domain", value=odd)[0] == 400 and _get("term.domain") is False
    assert act("domain", cookie=passed, value="0")[0] == 200


def test_closed_domain_is_text_where_it_cannot_be_opened(lit, monkeypatch):
    """못 여는 자리에서는 지는 고르개 대신 글과 직접 주소 링크가 선다. 여는 자리에서는 고르개가 그대로 있다."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", "https://direct.example:8097")
    far = _card(relay=True)
    assert 'name="term_domain"' in far and "data-domain-ask" in far                       # 아직 열려 있다 — 닫기 전에 먼저 말한다
    assert "다시 여는 것은 직접 주소로 연 관제소에서만 한다" in far[far.index("data-domain-ask"):]
    assert "data-domain-ask" not in _card()
    _db(lambda c: defaults.put(c, "term.domain", "0"))
    far = _card(relay=True)
    row = far[far.index("도메인으로 연 화면에서</b>"):far.index("창을 닫은 뒤 셸을")]
    assert 'name="term_domain"' not in far and "<select" not in row and "안 연다" in row and "direct.example" in row
    assert re.findall(r'<select [^>]*name="([a-z_]+)"', far) == ["term_keep_min", "term_idle_min"]
    assert 'name="term_domain"' in _card()
    passed = _card(me=PASSED)                                                             # 직접 주소라도 등록한 기기가 아니면 못 연다
    assert 'name="term_domain"' not in passed and "등록한 기기 보기" in passed[passed.index("도메인으로 연 화면에서</b>"):]


@pytest.mark.parametrize("stuck", [True, False])
@pytest.mark.parametrize("action", ["off", "drop", "delete"])
def test_a_shell_that_did_not_end_is_said(act, action, stuck):
    """끝났는지 모르는 셸을 끝난 것으로 말하지 않는다. 끄기, 끊기, 지우기는 그대로 간다 — 되돌리면 도로 열린다."""
    dev = termkeys._add(KEY, "폰", "domain")["id"]
    _save("box")
    act.shells[:] = [_shell("box", dev), _shell("lg", dev)]
    if stuck:
        act.shells.stuck = {"box"}
    code, out = act(action, far=True, id=dev, name="box", held="box,lg")
    assert code == 200 and "card" in out
    if stuck:
        assert "box 셸이 끝났는지 확인하지 못했다" in out["error"] and "lg" not in out["error"]
    else:
        assert "error" not in out
    assert {"off": _on() is False, "drop": termkeys.devices() == [], "delete": _db(termhosts.links) == []}[action]


def test_off_tells_first_then_ends(act):
    act.term.near("open")
    act.shells.append(_shell("lg"))
    code, out = act("off", far=True)
    assert code == 200 and _on() is True and "끄면 지금 도는 셸 1개(lg)" in _seen(out["card"]) and act.shells.ended == []
    act.shells.append(_shell("esq-9"))                                  # 묻는 사이에 하나 더 열렸다 — 다시 묻는다
    code, out = act("off", far=True, held="lg")
    assert _on() is True and "2개(lg, esq-9)" in _seen(out["card"])
    code, out = act("off", far=True, held="lg,esq-9")
    assert code == 200 and _on() is False and "꺼져 있다" in out["card"] and ("all", "off") in act.shells.ended
    assert act.term.gate.state()["open"] is False                        # 다시 켰을 때 열린 받기가 남아 있지 않게


def test_off_without_shells_does_not_ask(act):
    assert act("off", far=True)[0] == 200 and _on() is False


def test_drop_a_device_with_its_shell(act):
    a = termkeys._add(KEY, "폰", "domain")
    act.shells.append(_shell("lg", a["id"]))
    code, out = act("drop", far=True, id=a["id"])
    assert code == 200 and termkeys.devices() and "지금 쥔 lg 셸" in _seen(out["card"])
    code, out = act("drop", far=True, id=a["id"], held="lg")
    assert code == 200 and termkeys.devices() == [] and act.shells.ended == [("device", a["id"])] and _rows(out["card"]) == []
    code, out = act("drop", id=a["id"])
    assert code == 404 and "이미 끊긴 기기다" in out["error"] and "card" in out


def test_save_edit_and_delete(act):
    code, out = act("save", far=True, name="esq-143", kind="linux", host="u@esq-143", user="", port="22", memo="")
    assert code == 200 and "esq-143" in out["card"]
    assert [r["user"] for r in _db(termhosts.links)] == ["u"]
    code, out = act("save", old="esq-143", name="esq-143", kind="windows", host="h", user="", port="", memo="m")
    assert code == 200 and [(r["kind"], r["port"]) for r in _db(termhosts.links)] == [("windows", 3389)]
    act.shells.append(_shell("esq-143"))
    code, out = act("delete", name="esq-143")
    assert _db(termhosts.links) and "지금 도는 셸" in _seen(out["card"])
    code, out = act("delete", name="esq-143", held="esq-143")
    assert code == 200 and _db(termhosts.links) == [] and act.shells.ended == [("esq-143", "user")]


def test_delete_never_ends_a_registered_pcs_shell(act):
    act.shells.append(_shell("lg"))
    code, _out = act("delete", name="lg", held="lg")
    assert code == 404 and act.shells.ended == []


def test_save_error_names_the_field_and_keeps_what_was_typed_out(act):
    code, out = act("save", name="Box!", kind="linux", host="h", user="", port="22", memo="")
    assert code == 400 and out["field"] == "name" and "영문 소문자" in out["error"] and "card" not in out and "Box!" not in json.dumps(out)


def test_look_gives_a_fresh_card(act):
    termkeys._add(KEY, "새 폰", "domain")
    code, out = act("look")
    assert code == 200 and "새 폰" in out["card"]


@pytest.mark.parametrize("action", ["off", "drop", "save", "delete", "look", "domain"])
def test_strangers_and_bad_tokens_are_refused(act, action):
    for who in (GUEST,):
        assert act(action, far=True, headers=who)[0] in (403, 404)
    assert act(action, far=True, token="x")[0] == 403
    assert act(action, cookie="", token="x")[0] == 401 and _on() is True


@pytest.mark.parametrize("mark", [relayproto.H_VIEWER, relayproto.H_GUEST])
@pytest.mark.parametrize("action", ["on", "off", "look"])
def test_the_form_itself_refuses_tickets_guests_and_viewers(act, monkeypatch, action, mark):
    """앞의 손님 막이(`_guest_refused`)가 느슨해져도 이 길은 스스로 거절한다 — 표나 보는 사람 머리 하나만 있어도 그렇다."""
    import console
    monkeypatch.setattr(console.Handler, "_guest_refused", lambda self, method: False)
    _turn("0" if action == "on" else "1")
    code, out = act(action, far=True, headers={mark: GUEST[mark]})
    assert code == 404 and out == {"error": "없는 주소다"} and _on() is (action != "on")


def test_the_form_itself_refuses_a_ticket(act, monkeypatch):
    """표로 온 쓰기는 길 표에서 먼저 막혀 여기까지 안 온다. 그래서 손잡이를 바로 불러 잰다."""
    import io
    import types

    import console
    sent, body = [], urllib.parse.urlencode({"token": act.term.page}).encode()
    me = types.SimpleNamespace(rfile=io.BytesIO(body), headers={}, client_address=("127.0.0.1", 1), _door_me=lambda: REGISTERED,
                               _send_json=lambda code, text: sent.append(code))
    monkeypatch.setattr(config, "any_ticket", lambda: "t")
    console.Handler._post_term_set(me, urllib.parse.urlparse("/settings/term/off"), len(body))
    assert sent == [404] and _on() is True


@pytest.mark.parametrize("action", ["drop", "save", "delete", "domain"])
def test_changes_need_the_feature_on(act, action):
    _save("keep")
    _turn("0")
    code, out = act(action, name="keep", id="1", kind="linux", host="h", port="", user="", memo="")
    assert code == 409 and "꺼져 있다" in out["card"] and len(_db(termhosts.links)) == 1


def test_open_gate_survives_a_reload(act):
    """허락하는 쪽이 화면을 새로 열어도 받기는 그대로 열려 있다 — 상자를 다시 편다."""
    def form(text):
        return "".join(re.findall(r"<form[^>]* data-rx[ >][^>]*>", text))

    def near():
        return form(act.term.door.get("/settings", cookie=act.term.cookie).text)
    assert near() and "data-rx-open" not in near()
    act.term.near("open")
    assert "data-rx-open" in near()
    assert form(relay_request(act.term.srv, "GET", "/settings")[2].decode()) == ""


def test_no_digits_or_keys_in_the_card(act):
    act.term.near("open")
    phone = _ask_far(act.term)
    page = act.term.door.get("/settings", cookie=act.term.cookie).text
    ok = phone.code not in re.sub(r'token" value="[^"]*"|data-token="[^"]*"', "", page[page.index('id="sec-term"'):page.index('id="sec-app"')])
    assert ok
