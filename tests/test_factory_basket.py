"""담은 공장값과 올린 벌, 담을 수 있는지의 판정(이슈 #20509 작업 1)."""
import json
import re

import pytest

import defaults
import factory_basket as fb
import migrate
import plugin_registry
import teamset_notes
import tracker
import ui
import updateinfo
from test_plugin_registry import FakeHost, _plugin

PLUGIN_LOCK = "담지 못한다 — 플러그인이 열지 않은 칸이다"
EFFORT = "launch.effort"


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


def _specs_copy(monkeypatch):
    """`defaults.add_specs`·칸 바꿔치기가 남지 않게 전역 셋을 시험마다 되돌린다."""
    monkeypatch.setattr(defaults, "SPECS", defaults.SPECS)
    monkeypatch.setattr(defaults, "_BY_KEY", dict(defaults._BY_KEY))
    monkeypatch.setattr(defaults, "GROUPS", defaults.GROUPS)


def _factory(monkeypatch, key, value):
    _specs_copy(monkeypatch)
    defaults._BY_KEY[key] = defaults._BY_KEY[key]._replace(default=value)


def _spec(key, kind="bool", team_ask=False):
    validate = (lambda raw: raw == "1") if kind == "bool" else re.compile(r".*")
    return defaults.Spec(key, "ui", "가짜 칸", "", kind, (), "1" if kind == "bool" else "", validate, "team", team_ask)


def _add(monkeypatch, spec, folder):
    """플러그인이 칸을 낸 것과 같은 상태 — 칸을 더하고 주인 폴더를 적는다."""
    _specs_copy(monkeypatch)
    defaults.add_specs([(spec, None)])
    plugin_registry.SETTING_OWNER[spec.key] = (folder.name, str(folder))


def _set(conn, key, value):
    defaults.put(conn, key, value)


def _raw(conn, key, value):
    tracker.setting_set(conn, key, value)


def _item(kind="spec", key=EFFORT, old="-", new="high"):
    return {"kind": kind, "key": key, "old": old, "new": new, "at": "2026-12-22T10:00:00"}


def _issue(conn, title="공장값"):
    return tracker.create(conn, title, size="S")


def _done(conn, iid):
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()


def _wire(items):
    return [[i["kind"], i["key"], i["new"]] for i in items]


# ---- 1. 까닭 표 ----

def test_why_covers_exactly_the_asked_keys():
    sets = [keys for _name, _text, keys in fb.WHY]
    union = frozenset().union(*sets)
    assert union == set(teamset_notes.ASK)
    assert sum(len(s) for s in sets) == len(union) == 59
    assert [len(s) for s in sets] == [10, 3, 9, 17, 5, 9, 4, 2]


def test_why_texts():
    assert [t for _n, t, _k in fb.WHY] == [
        "담지 못한다 — 사람이 안 누른 일이 저절로 돈다",
        "담지 못한다 — 세션이 묻지 않고 명령을 돌린다",
        "담지 못한다 — 세션이 승인 없이 어디까지 하는지 정한다",
        "담지 못한다 — 세션과 계정을 지키는 상한이다",
        "담지 못한다 — 남의 PC 에서 파일을 지운다",
        "담지 못한다 — 자료가 어디까지 나가는지 정한다",
        "담지 못한다 — 나만의 글이나 사람 이름이다",
        "담지 못한다 — 셸을 여는 권한이라 관제소마다 스스로 켠다",
    ]
    assert fb.locked_why("spec", "term.on") == fb.locked_why("spec", "term.domain") == fb.WHY[7][1]     # 이슈 #20898 — 공장값은 끔이다
    assert fb.locked_why("spec", "merge.auto") == fb.WHY[0][1]
    assert fb.locked_why("spec", "launch.high_open") == fb.WHY[3][1]
    assert fb.locked_why("spec", "launch.mode") == fb.WHY[2][1]


# ---- 2. 못 담는 칸 ----

def test_plain_cells_are_open():
    """칸 수는 박지 않는다(이슈 #20800) — 새 칸이 `ASK`·`PLAIN` 한 곳에 드는지는 `test_teamset_notes` 가, `ASK` 에서 빠지는지는 그 수가 잡는다."""
    assert teamset_notes.PLAIN
    for key in teamset_notes.PLAIN:
        assert fb.locked_why("spec", key) == "", key


def test_secret_and_unopened_plugin_cells_are_locked(monkeypatch, tmp_path):
    root = tmp_path / "plugins"
    monkeypatch.setattr(plugin_registry, "PLUGINS_DIR", str(root))
    opened, asked, unsaid = _spec("fx.open"), _spec("fx.asked", team_ask=True), _spec("fx.unsaid", team_ask=None)
    secret = _spec("fx.secret", kind="secret")
    for s in (opened, asked, unsaid, secret):
        _add(monkeypatch, s, root / "fx")
    assert fb.locked_why("spec", "fx.open") == ""
    for key in ("fx.asked", "fx.unsaid", "fx.secret"):
        assert fb.locked_why("spec", key) == PLUGIN_LOCK, key


@pytest.mark.parametrize("parts", [("ext", "mine"), ("plugins", "edgesquare"), ("plugins", "a", "deeper")])
def test_plugin_cell_outside_the_published_plugins_is_locked(monkeypatch, tmp_path, parts):
    monkeypatch.setattr(plugin_registry, "PLUGINS_DIR", str(tmp_path / "plugins"))
    _add(monkeypatch, _spec("fx.open"), tmp_path.joinpath(*parts))
    assert fb.locked_why("spec", "fx.open") == PLUGIN_LOCK


def test_non_core_cell_without_an_owner_is_locked(monkeypatch):
    _specs_copy(monkeypatch)
    defaults.add_specs([(_spec("fx.orphan"), None)])
    assert fb.locked_why("spec", "fx.orphan") == PLUGIN_LOCK


def test_screen_of_an_unpublished_plugin_is_locked(monkeypatch, tmp_path):
    monkeypatch.setattr(plugin_registry, "PLUGINS_DIR", str(tmp_path / "plugins"))
    plugin_registry.MENU_OWNER["/out"] = ("mine", str(tmp_path / "ext" / "mine"))
    plugin_registry.MENU_OWNER["/in"] = ("google", str(tmp_path / "plugins" / "google"))
    assert fb.locked_why("name", "/out") == "공개판에 없는 화면이다"
    assert fb.locked_why("name", "/in") == ""
    assert fb.locked_why("name", "/code") == ""
    assert fb.locked_why("group", "/inbox") == ""


def test_load_one_records_who_owns_menus_and_settings(monkeypatch, tmp_path):
    _specs_copy(monkeypatch)
    monkeypatch.setattr(plugin_registry, "PLUGINS_DIR", str(tmp_path / "plugins"))
    d = _plugin(tmp_path / "plugins", "owner509", (
        "import defaults\n"
        "def register(reg):\n"
        "    reg.menu('/inbox', '/owner509', '가짜', 'inbox', after=None, hotkey='')\n"
        "    reg.setting(defaults.Spec('owner509.on', 'ui', '가짜', '', 'bool', (), '1',\n"
        "                              lambda raw: raw == '1', 'team', False))\n"))
    res = plugin_registry.load_all(FakeHost().host(), plugins_dir=str(tmp_path / "plugins"), env={})
    assert [r.state for r in res if r.name == "owner509"] == ["loaded"]
    assert plugin_registry.MENU_OWNER["/owner509"] == ("owner509", str(d))
    assert plugin_registry.SETTING_OWNER["owner509.on"] == ("owner509", str(d))
    assert fb.locked_why("spec", "owner509.on") == ""


def test_a_secret_never_enters_the_basket(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(plugin_registry, "PLUGINS_DIR", str(tmp_path / "plugins"))
    _add(monkeypatch, _spec("fx.secret", kind="secret"), tmp_path / "plugins" / "fx")
    _set(conn, "fx.secret", "s3cr3t-value")
    with pytest.raises(fb.Refused) as e:
        fb.put(conn, "spec", "fx.secret")
    assert str(e.value) == PLUGIN_LOCK
    assert fb.file(conn, 1, [["spec", "fx.secret", "s3cr3t-value"]]) == 0
    assert fb.load(conn) == [] and fb.load_filed(conn) == []


# ---- 읽는 값 ----

def test_canon_and_values(conn):
    s = defaults.spec("image.cap")
    assert fb.canon(s, None) == "1500"
    assert fb.canon(s, "nope") == "1500"
    assert fb.canon(defaults.spec("launch.notify"), "1") == "1"
    assert fb.factory_of("spec", EFFORT) == "-"
    assert fb.current_of(conn, "spec", EFFORT) == "-"
    _set(conn, EFFORT, "high")
    assert fb.current_of(conn, "spec", EFFORT) == "high"
    assert fb.factory_of("spec", "no.such") is None and fb.current_of(conn, "spec", "no.such") is None
    assert fb.factory_of("name", "/code") == "코드"
    assert fb.factory_of("name", "/nowhere") is None and fb.current_of(conn, "name", "/nowhere") is None
    assert fb.factory_of("group", "/inbox") == "챙기기"
    assert fb.factory_of("group", "+1") is None


def test_shown_and_cell_name():
    assert fb.shown("spec", "launch.notify", "0") == "끔"
    assert fb.shown("name", "/code", "코드 보기") == "코드 보기"
    assert fb.cell_name("spec", EFFORT) == "세션 발사 기본값 · effort"
    assert fb.cell_name("name", "/code") == "메뉴 이름 · 코드"
    assert fb.cell_name("group", "/inbox") == "묶음 이름 · 챙기기"


# ---- 3·4. 담기 ----

def test_put_again_keeps_place_and_drop(conn):
    _set(conn, EFFORT, "high")
    _set(conn, "image.cap", "1000")
    fb.put(conn, "spec", EFFORT)
    fb.put(conn, "spec", "image.cap")
    first = fb.load(conn)
    assert [(i["key"], i["old"], i["new"]) for i in first] == [(EFFORT, "-", "high"), ("image.cap", "1500", "1000")]
    _set(conn, EFFORT, "low")
    got = fb.put(conn, "spec", EFFORT)
    after = fb.load(conn)
    assert len(after) == 2 and after[0] == got
    assert (after[0]["key"], after[0]["old"], after[0]["new"]) == (EFFORT, "-", "low")
    assert after[1] == first[1]
    assert fb.drop(conn, "spec", EFFORT) is True
    assert fb.drop(conn, "spec", EFFORT) is False
    assert [i["key"] for i in fb.load(conn)] == ["image.cap"]


def test_put_refuses_a_factory_value(conn):
    with pytest.raises(fb.Refused) as e:
        fb.put(conn, "spec", EFFORT)
    assert str(e.value) == "지금 값이 공장값과 같다" == e.value.why
    assert fb.why_not(conn, "spec", EFFORT) == "지금 값이 공장값과 같다"
    assert fb.load(conn) == []


def test_put_screen_and_group_names(conn, monkeypatch):
    monkeypatch.setattr(ui, "_NAMES", {"/code": "코드 보기"})
    monkeypatch.setattr(ui, "_TOOLS", ((("+1", ()),), frozenset(), {"/inbox": "받은 일", "+1": "내 묶음"}, frozenset(), {}))
    assert fb.current_of(conn, "name", "/code") == "코드 보기"
    assert fb.current_of(conn, "group", "/inbox") == "받은 일"
    assert fb.current_of(conn, "group", "/infra") == "시스템"
    fb.put(conn, "name", "/code")
    fb.put(conn, "group", "/inbox")
    assert [(i["kind"], i["key"], i["old"], i["new"]) for i in fb.load(conn)] == [
        ("name", "/code", "코드", "코드 보기"), ("group", "/inbox", "챙기기", "받은 일")]
    assert fb.factory_of("group", "+1") is None
    with pytest.raises(fb.Refused):
        fb.put(conn, "group", "+1")


# ---- 5. 담은 뒤 달라진 것 ----

def _one(conn, item):
    got = fb.notes(conn, item)
    assert len(got) == 1, got
    return got[0]


def test_note_cell_gone(conn):
    assert _one(conn, _item(key="no.such")) == fb.Note("이 칸은 없어졌다", False, "")
    assert _one(conn, _item(kind="name", key="/nowhere")) == fb.Note("이 칸은 없어졌다", False, "")


def test_note_choice_gone(conn):
    assert _one(conn, _item(new="zzz")) == fb.Note("이제 고를 수 없는 값이다", False, "")


def test_note_became_locked(conn):
    assert _one(conn, _item(key="merge.auto", old="0", new="1")) == fb.Note(fb.WHY[0][1], False, "")


def test_note_already_factory(conn, monkeypatch):
    _factory(monkeypatch, EFFORT, "high")
    assert _one(conn, _item()) == fb.Note("이미 공장값이다", False, "")


def test_note_factory_moved(conn, monkeypatch):
    _set(conn, EFFORT, "high")
    _factory(monkeypatch, EFFORT, "low")
    assert _one(conn, _item()) == fb.Note(f"담은 뒤 공장값이 바뀌었다 — 전 「{fb.shown('spec', EFFORT, '-')}」", True, "")


def test_note_current_moved(conn):
    _set(conn, EFFORT, "medium")
    assert _one(conn, _item()) == fb.Note(f"지금 값은 「{fb.shown('spec', EFFORT, 'medium')}」", True, "put")


def test_note_current_back_to_factory_has_no_button(conn):
    """지금 값이 공장값으로 돌아갔으면 다시 담을 수 없으니 단추를 안 세운다."""
    assert _one(conn, _item()) == fb.Note(f"지금 값은 「{fb.shown('spec', EFFORT, '-')}」", True, "")


def test_note_team_value_differs(conn):
    _set(conn, EFFORT, "high")
    _raw(conn, defaults.TEAM_PREFIX + EFFORT, json.dumps({"value": "low", "mode": "default"}))
    assert _one(conn, _item()) == fb.Note("팀원은 팀 기본값 「effort low」를 쓴다", True, "")


def test_no_note_when_nothing_changed(conn):
    _set(conn, EFFORT, "high")
    assert fb.notes(conn, _item()) == []


def test_ready_skips_items_that_will_not_be_filed(conn):
    _set(conn, EFFORT, "medium")
    _raw(conn, fb.BASKET_KEY, json.dumps([
        _item(),                                              # 지금 값이 달라졌다 — 올린다
        _item(key="no.such"),                                 # 없어진 칸 — 안 올린다
        _item(key="merge.auto", old="0", new="1"),            # 못 담는 칸 — 안 올린다
        _item(key="image.cap", old="1500", new="1500"),       # 이미 공장값 — 안 올린다
        _item(kind="name", key="/code", old="코드", new="코드 보기"),
    ]))
    ready = fb.ready(conn)
    assert len(ready) == 2
    assert [i["key"] for i in ready] == [EFFORT, "/code"]


# ---- 6. 올리기 ----

def test_file_keeps_what_changed_after_the_window_opened(conn, monkeypatch):
    _set(conn, EFFORT, "high")
    _set(conn, "image.cap", "1000")
    fb.put(conn, "spec", EFFORT)
    fb.put(conn, "spec", "image.cap")
    window = _wire(fb.load(conn))
    _set(conn, EFFORT, "low")
    fb.put(conn, "spec", EFFORT)
    iid = _issue(conn)
    assert fb.file(conn, iid, window) == 2
    once = (fb.load(conn), fb.load_filed(conn))
    assert [(i["key"], i["new"]) for i in once[0]] == [(EFFORT, "low")]
    assert fb.file(conn, iid, window) == 2
    assert (fb.load(conn), fb.load_filed(conn)) == once
    assert len(once[1]) == 1 and once[1][0]["iid"] == iid
    assert [(i["kind"], i["key"], i["old"], i["new"]) for i in once[1][0]["items"]] == [
        ("spec", EFFORT, "-", "high"), ("spec", "image.cap", "1500", "1000")]

    _factory(monkeypatch, EFFORT, "high")
    assert [i["key"] for i in fb.load_filed(conn)[0]["items"]] == ["image.cap"]
    assert fb.prune(conn) == 1
    assert [i["key"] for i in json.loads(tracker.setting_get(conn, fb.FILED_KEY))[0]["items"]] == ["image.cap"]
    assert fb.prune(conn) == 0
    _factory(monkeypatch, "image.cap", "1000")
    assert fb.load_filed(conn) == []
    assert fb.prune(conn) == 1
    assert json.loads(tracker.setting_get(conn, fb.FILED_KEY)) == []


def test_filed_newest_first_and_forget(conn):
    assert fb.file(conn, 11, [["spec", EFFORT, "high"]]) == 1
    assert fb.file(conn, 12, [["spec", EFFORT, "low"]]) == 1
    assert [b["iid"] for b in fb.load_filed(conn)] == [12, 11]
    assert fb.forget(conn, 11) is True
    assert fb.forget(conn, 11) is False
    assert [b["iid"] for b in fb.load_filed(conn)] == [12]


def test_file_ignores_malformed_entries(conn):
    assert fb.file(conn, 5, [["nope", "k", "v"], ["spec", EFFORT], ["spec", EFFORT, 3], "abc", None]) == 0
    assert fb.load_filed(conn) == []


# ---- 7. 닫힌 이슈 ----

def test_closed_issue_keeps_the_batch_and_allows_the_value_again(conn):
    _set(conn, EFFORT, "high")
    fb.put(conn, "spec", EFFORT)
    iid = _issue(conn)
    fb.file(conn, iid, _wire(fb.load(conn)))
    assert fb.closed(conn, iid) is False
    assert fb.why_not(conn, "spec", EFFORT) == f"이슈로 올렸다 #{iid}"
    with pytest.raises(fb.Refused):
        fb.put(conn, "spec", EFFORT)
    _done(conn, iid)
    assert fb.closed(conn, iid) is True
    assert fb.why_not(conn, "spec", EFFORT) == ""
    fb.put(conn, "spec", EFFORT)
    assert [b["iid"] for b in fb.load_filed(conn)] == [iid]
    assert fb.closed(conn, 999999) is True


def test_filed_open_needs_every_item_with_the_same_value(conn):
    one, two = (tracker.create(conn, t, size="S") for t in ("하나", "둘"))
    a, b = ["spec", EFFORT, "high"], ["spec", "issue.size", "S"]
    fb.file(conn, one, [a])
    assert fb.filed_open(conn, [a]) == [one] and fb.filed_open(conn, [a, b]) == []
    assert fb.filed_open(conn, [["spec", EFFORT, "low"]]) == [] and fb.filed_open(conn, []) == []
    fb.file(conn, two, [b])
    assert fb.filed_open(conn, [a, b]) == [two, one]
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (one,))
    conn.commit()
    assert fb.filed_open(conn, [a]) == [] and fb.filed_open(conn, [b]) == [two]


def test_sealed_number_reads_the_new_issue(conn):
    _set(conn, EFFORT, "high")
    old, new = _issue(conn, "옛"), _issue(conn, "새")
    fb.file(conn, old, [["spec", EFFORT, "high"]])
    _done(conn, old)
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map (kind, old_id, new_id, at) VALUES ('seal', ?, ?, 'x')", (old, new))
    conn.commit()
    assert fb.closed(conn, old) is False
    assert fb.why_not(conn, "spec", EFFORT) == f"이슈로 올렸다 #{new}"
    _done(conn, new)
    assert fb.closed(conn, old) is True


# ---- 8. 깨진 행 ----

@pytest.mark.parametrize("broken", ["{", "[1,", "{\"a\": 1}", "3", "null", ""])
def test_broken_rows_read_as_empty(conn, broken):
    _raw(conn, fb.BASKET_KEY, broken)
    _raw(conn, fb.FILED_KEY, broken)
    assert fb.load(conn) == [] and fb.load_filed(conn) == []
    assert fb.prune(conn) == 0
    _set(conn, EFFORT, "high")
    fb.put(conn, "spec", EFFORT)
    assert len(fb.load(conn)) == 1


def test_bad_entries_are_dropped(conn):
    good = _item()
    _raw(conn, fb.BASKET_KEY, json.dumps([good, dict(good, kind="zzz"), dict(good, new=3), dict(good, key=None), "x"]))
    assert fb.load(conn) == [good]
    pair = {"kind": "spec", "key": EFFORT, "old": "-", "new": "high"}
    _raw(conn, fb.FILED_KEY, json.dumps([
        {"iid": 1, "at": "a", "items": [pair, dict(pair, kind="zzz"), dict(pair, old=None)]},
        {"iid": "2", "at": "a", "items": [pair]}, {"iid": True, "at": "a", "items": [pair]},
        {"iid": 3, "at": "a", "items": []}, {"iid": 4, "items": [pair]}, 7]))
    assert fb.load_filed(conn) == [{"iid": 1, "at": "a", "items": [pair]}]


# ---- 발행 자리 ----

def test_publisher_and_missing_repo(monkeypatch, tmp_path):
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: "")
    assert fb.publisher() is False and fb.repo_missing() is False
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: str(tmp_path))
    assert fb.publisher() is True and fb.repo_missing() is False
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: str(tmp_path / "gone"))
    assert fb.publisher() is True and fb.repo_missing() is True


def test_file_skips_cells_that_do_not_exist(conn):
    """폼이 보낸 항목은 믿지 않는다 — 없는 칸, 없는 화면, 새 묶음은 올린 벌에 안 남는다."""
    assert fb.file(conn, 7, [["spec", "no.such", "1"], ["name", "/no-such", "가"], ["group", "+1", "나"]]) == 0
    assert fb.load_filed(conn) == []
