"""「내 링크」 저장값과 메뉴에 끼우기(이슈 #20434 판 1) — `mylinks` 가 `links.mine` 을 읽고 쓰고 `ui.EXT_LINKS` 앞에 세운다.

메뉴는 진짜 `ui.drawer` 로, 단축키는 진짜 `hotkeys` 로 잰다. 이름 풀이는 시험 밖(DNS)이라 이 파일에서는 숫자 주소와
`localhost` 만 풀린다. 포트를 묻는 자리(`showreg.check_port`)는 대역이고, 다른 폴더가 물려받는 시험 하나만 진짜 서버를 띄운다.
"""
import json
import os
import re
import socket
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config  # noqa: E402
import console  # noqa: E402
import hotkeys  # noqa: E402
import mylinks  # noqa: E402
import people  # noqa: E402
import showreg  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from test_showreg import _free_port, _serve, _stop  # noqa: E402

KEY_A, KEY_B = "a" * 32, "b" * 32


@pytest.fixture(autouse=True)
def _own_caches(monkeypatch):
    """단축키 캐시를 시험마다 되돌리고(링크 쪽은 루트 conftest 몫), 바깥 이름은 안 풀리게 한다."""
    monkeypatch.setattr(ui, "_HK", ui._HK)
    real = socket.getaddrinfo

    def no_dns(host, *a, **kw):
        if host == "localhost" or re.fullmatch(r"[0-9.]+|[0-9a-f:]*:[0-9a-f:]*", str(host)):
            return real(host, *a, **kw)
        raise socket.gaierror("시험에서는 이름을 풀지 않는다")
    monkeypatch.setattr(socket, "getaddrinfo", no_dns)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def ports(monkeypatch):
    """`showreg.check_port` 대역 — `{"cwd": 폴더}` 를 고치면 다음 등록이 그 폴더로 잰다. `refuse` 가 있으면 거절한다."""
    st = {"cwd": "/w/a", "refuse": "", "asked": []}

    def check(url):
        st["asked"].append(url)
        if st["refuse"]:
            raise showreg.Refused(st["refuse"])
        return re.match(r"https?://[^/?#]+", url).group(), st["cwd"], 1
    monkeypatch.setattr(showreg, "check_port", check)
    return st


def _put(conn, rows):
    people.pref_set(conn, mylinks.KEY, None, rows if isinstance(rows, str) else json.dumps(rows))


def _raw(conn):
    return people.pref_get(conn, mylinks.KEY, None, None)


def _names():
    return [label for _i, label, _u in ui.EXT_LINKS]


# ── 더하기와 거절 ────────────────────────────────────────────────────────────────────────────

def test_add_shows_in_drawer_without_restart(conn):
    row = mylinks.add(conn, "  우리 위키 ", " HTTPS://wiki.example.com/a?b=1&c=2 ", show=False)
    assert re.fullmatch(r"my-[0-9a-f]{8}", row["id"])
    assert row == {"id": row["id"], "name": "우리 위키", "url": "https://wiki.example.com/a?b=1&c=2", "show": ""}
    assert mylinks.load(conn) == [row]
    want = 'href="https://wiki.example.com/a?b=1&amp;c=2" target="_blank" rel="noopener" data-ext>우리 위키</a>'
    assert want in ui.drawer("/issues")
    ui.set_mine(("/issues",))                      # 접힌 메뉴(「도구 모두」)에도 선다
    assert want in ui.drawer("/issues")
    assert (ui.ext_key(row["id"]), "우리 위키", "바로가기") in hotkeys.slots()
    assert ui.hotkeys()[ui.ext_key(row["id"])] == ""


@pytest.mark.parametrize("name, url, word", [
    ("", "https://a.example/", "이름을 적는다"),
    (" ​ ", "https://a.example/", "이름을 적는다"),
    ("가" * 41, "https://a.example/", "40자까지"),
    ("줄\n바꿈", "https://a.example/", "쓸 수 없는 글자"),
    ("짝 없는 \ud800", "https://a.example/", "쓸 수 없는 글자"),
    ("뒤집힌\u202e글", "https://a.example/", "쓸 수 없는 글자"),     # 방향 제어 글자는 화면의 글 순서를 바꾼다
    ("가\u2066나", "https://a.example/", "쓸 수 없는 글자"),
    ("가\u200f나", "https://a.example/", "쓸 수 없는 글자"),
    ("있던 것", "https://a.example/", "같은 이름의 링크가 이미 있다"),
    ("새것", "", "주소를 적는다"),
    ("새것", "127.0.0.1:9999", "주소 앞에 http:// 나 https:// 가 있어야 한다"),
    ("새것", "javascript:alert(1)", "로 시작하는 주소만"),
    ("새것", "/issues", "로 시작하는 주소만"),
    ("새것", "https://a.example/\x01b", "쓸 수 없는 글자"),
    ("새것", "https://a.example/a b", "빈칸"),
    ("새것", "https://a.example/\ud800", "쓸 수 없는 글자"),
    ("새것", "http://", "주소 꼴이 아니다"),
    ("새것", "http://[bad/", "주소 꼴이 아니다"),
    ("새것", "http://a.example:99999/", "주소 꼴이 아니다"),
    ("새것", "http://a.example\\@b.example/", "주소 꼴이 아니다"),
    ("새것", "https://a\u200bb.example/", "주소 꼴이 아니다"),        # 서식 글자(Cf) — 브라우저가 지우거나 다른 호스트로 맞춘다
    ("새것", "https://a\u00adb.example/", "주소 꼴이 아니다"),
    ("새것", "https://a\u3002example/", "주소 꼴이 아니다"),         # 마침표로 맞춰지는 글자
    ("새것", "https://a\uff0eexample/", "주소 꼴이 아니다"),
    ("새것", "https://a\uff61example/", "주소 꼴이 아니다"),
    ("새것", "https://a.example/" + "x" * 2000, "2000자까지"),
    ("새것", "https://old.example/", "「있던 것」 링크가 이미 이 주소다"),
    ("새것", "https://site.example/", "「사이트 것」 링크가 이미 이 주소다"),
])
def test_add_refuses(conn, name, url, word):
    ui.add_ext_links([("zsite", "사이트 것", "https://site.example/", "")])
    mylinks.add(conn, "있던 것", "https://old.example/", show=False)
    raw, links = _raw(conn), list(ui.EXT_LINKS)
    with pytest.raises(ValueError, match=re.escape(word)) as e:
        mylinks.add(conn, name, url, show=False)
    assert "\n" not in str(e.value)
    assert _raw(conn) == raw and ui.EXT_LINKS == links


def test_zero_width_joiners_stay_allowed_in_names_and_path(conn):
    """ZWJ·ZWNJ 는 이모지·글자 이음에 쓰니 이름에서는 받는다. 주소의 길·질의 속 서식 글자는 호스트가 아니라 그대로다."""
    row = mylinks.add(conn, "👨\u200d👩 가족\u200c", "https://a.example/p\u200bq", show=False)
    assert row["name"] == "👨\u200d👩 가족\u200c" and mylinks.load(conn) == [row]


def test_add_refuses_twenty_first(conn):
    for i in range(mylinks.MAX):
        mylinks.add(conn, f"링크 {i}", f"https://a.example/{i}", show=False)
    raw = _raw(conn)
    with pytest.raises(ValueError, match="20개까지"):
        mylinks.add(conn, "하나 더", "https://a.example/more", show=False)
    assert _raw(conn) == raw and len(mylinks.load(conn)) == mylinks.MAX == 20
    mylinks.edit(conn, mylinks.load(conn)[0]["id"], "고친 이름", "https://a.example/0", show=False)     # 고치기는 된다


def test_problems_names_both_fields():
    got = mylinks.problems([], "", "javascript:x")
    assert set(got) == {"name", "url"}
    assert mylinks.problems([], "이름", "https://a.example/") == {}


def test_refused_registration_writes_nothing(conn, ports):
    ports["refuse"] = "9999 에서 듣는 서버가 없다"
    with pytest.raises(showreg.Refused, match="듣는 서버가 없다"):
        mylinks.add(conn, "도구", "http://127.0.0.1:9999/", show=True)
    assert _raw(conn) is None and "도구" not in _names()


def test_bad_input_is_refused_before_the_port_is_asked(conn, ports):
    with pytest.raises(ValueError, match="이름을 적는다"):
        mylinks.add(conn, "", "http://127.0.0.1:9999/", show=True)
    assert ports["asked"] == [] and showreg.list_rows(conn, tracker._now()) == []


def test_name_is_escaped_in_drawer(conn):
    mylinks.add(conn, "<b>굵게</b>", 'https://a.example/"><i>', show=False)
    html = ui.drawer("/issues")
    assert "&lt;b&gt;굵게&lt;/b&gt;" in html and "<b>굵게" not in html and '"><i>' not in html


def test_concurrent_adds_do_not_lose_each_other(monkeypatch):
    """읽고 고쳐 쓰는 사이가 벌어져도 서로의 링크를 덮지 않고, 메뉴 캐시도 마지막 저장값과 같다."""
    real = people.pref_set

    def slow(*a):
        time.sleep(0.03)
        real(*a)
    monkeypatch.setattr(people, "pref_set", slow)
    gate, errs, opening = threading.Barrier(6), [], threading.Lock()

    def run(i):
        with opening:                # 새 DB 파일을 여섯이 함께 만들면 여는 자리에서 잠긴다 — 여기서 재는 것은 쓰기다
            c = tracker.connect()
        try:
            gate.wait(timeout=20)
            mylinks.add(c, f"동시 {i}", f"https://a.example/{i}", show=False)
        except Exception as e:  # noqa: BLE001 — 스레드의 실패를 본 시험으로 옮긴다
            errs.append(e)
        finally:
            c.close()
    ths = [threading.Thread(target=run, args=(i,)) for i in range(6)]
    [t.start() for t in ths]
    [t.join(timeout=60) for t in ths]
    c = tracker.connect()
    try:
        rows = mylinks.load(c)
    finally:
        c.close()
    assert errs == [] and {r["name"] for r in rows} == {f"동시 {i}" for i in range(6)}
    assert [r[0] for r in ui.links_shell()] == [r["id"] for r in rows]


# ── 고치기·지우기·차례 ───────────────────────────────────────────────────────────────────────

def _give_letter(conn, row, ch):
    mapping, on = hotkeys.load(conn)
    hotkeys.save(conn, {**mapping, ui.ext_key(row["id"]): ch}, on, keep_empty=[p for p, c in mapping.items() if not c])


def _free_letter():
    return next(c for c in "0123456789;." if c not in ui.hotkeys().values() and c not in ui.HOTKEY_FIXED)


def test_edit_keeps_id_and_shortcut_letter(conn):
    row = mylinks.add(conn, "위키", "https://wiki.example.com/", show=False)
    ch = _free_letter()
    _give_letter(conn, row, ch)
    got = mylinks.edit(conn, row["id"], "새 위키", "https://wiki2.example.com/", show=False)
    assert got == {**row, "name": "새 위키", "url": "https://wiki2.example.com/"} and mylinks.load(conn) == [got]
    assert ui.hotkeys()[ui.ext_key(row["id"])] == ch
    assert f'href="https://wiki2.example.com/" target="_blank" rel="noopener" data-hk="{ch}" data-ext>새 위키<' in ui.drawer("/issues")
    assert mylinks.edit(conn, row["id"], "새 위키", "https://wiki2.example.com/", show=False) == got   # 제 이름·주소는 겹침이 아니다
    with pytest.raises(ValueError, match="이 링크가 없다"):
        mylinks.edit(conn, "my-00000000", "x", "https://x.example/", show=False)


def test_remove_frees_letter(conn):
    a = mylinks.add(conn, "하나", "https://a.example/1", show=False)
    b = mylinks.add(conn, "둘", "https://a.example/2", show=False)
    ch = _free_letter()
    _give_letter(conn, a, ch)
    assert mylinks.remove(conn, a["id"]) == a
    assert ui.ext_key(a["id"]) not in ui.hotkeys() and "하나" not in _names()
    _give_letter(conn, b, ch)                       # 겹침으로 거절되지 않는다
    assert ui.hotkeys()[ui.ext_key(b["id"])] == ch
    with pytest.raises(ValueError, match="이 링크가 없다"):
        mylinks.remove(conn, a["id"])


def test_move_and_restore_keep_id_and_place(conn):
    a, b, c = [mylinks.add(conn, n, f"https://a.example/{n}", show=False) for n in "abc"]
    mylinks.move(conn, c["id"], -1)
    assert mylinks.load(conn) == [a, c, b] and _names()[:3] == ["a", "c", "b"]
    mylinks.move(conn, a["id"], -1)                  # 끝에서는 그대로다
    mylinks.move(conn, b["id"], 1)
    assert mylinks.load(conn) == [a, c, b]
    gone = mylinks.remove(conn, c["id"])
    assert mylinks.restore(conn, gone, 1) == c
    assert mylinks.load(conn) == [a, c, b] and _names()[:3] == ["a", "c", "b"]
    with pytest.raises(ValueError, match="이미 있다"):
        mylinks.restore(conn, gone, 1)
    with pytest.raises(ValueError, match="되돌릴 링크"):
        mylinks.restore(conn, {"id": "code", "name": "x", "url": "https://x.example/", "show": ""}, 0)
    mylinks.remove(conn, c["id"])
    mylinks.restore(conn, gone, 99)                  # 그 사이 줄었으면 맨 끝
    assert mylinks.load(conn) == [a, b, c]


# ── 적재와 메뉴 ──────────────────────────────────────────────────────────────────────────────

def test_load_is_lenient(conn):
    ok = {"id": "my-00000001", "name": "멀쩡", "url": "https://a.example/", "show": ""}
    for raw in ("", "{", "[1]", "{}", "null", "[" * 100000):
        _put(conn, raw)
        assert mylinks.load(conn) == [] and mylinks.warm(conn) is True
    bad = [{**ok, "id": "my-00000002", "url": u} for u in (
        "https://a.example/\x01", "http://[bad/", "javascript:x", "/a\x01", "", None, 3, "https://a.example/\ud800",
        "http://a.example:99999/")]
    bad += [{**ok, "id": "code"}, {**ok, "id": None}, {**ok, "id": "my-00000003", "name": ""},
            {**ok, "id": "my-00000004", "name": "\ud800"}, {"id": "my-00000005"}, [], "x", None, {**ok, "name": "같은 id"}]
    _put(conn, [ok] + bad)
    assert mylinks.load(conn) == [ok]
    assert mylinks.warm(conn) is True
    ui.drawer("/issues").encode("utf-8")
    _put(conn, [{**ok, "show": "../x"}])             # 열쇠 꼴이 아니면 적은 주소로 연다
    assert mylinks.load(conn) == [ok]


def test_set_my_links_never_raises_and_skips_bad_rows():
    ui.add_ext_links([("zsite", "사이트 것", "https://site.example/", "")])
    before = list(ui.EXT_LINKS)
    good = ["my-00000001", "멀쩡", "/show/" + KEY_A + "/"]
    ui.set_my_links([None, 3, [], ["my-00000002", "x"], ["my-00000002", "x", "/a\x01"], ["my-00000002", 5, "/a"],
                     ["zsite", "겹친 id", "/a"], ["my-00000002", "\ud800", "/a"], good, good])
    assert ui.links_shell() == [good] and ui.EXT_LINKS == [tuple(good)] + before
    ui.drawer("/issues").encode("utf-8")
    ui.set_my_links(None)
    assert ui.EXT_LINKS == before and ui.links_shell() == []


def test_set_my_links_swaps_under_its_own_lock(monkeypatch):
    """`EXT_LINKS` 와 `_MY_LINKS` 를 가는 한 걸음은 부르는 쪽이 무엇이든 ui 안의 잠금 아래서 한다(그리는 스레드가 여럿)."""
    seen = []
    real = ui.config.link_problem

    def probe(*a):
        seen.append(ui._MY_LINKS_LOCK.locked())
        return real(*a)
    monkeypatch.setattr(ui.config, "link_problem", probe)
    ui.set_my_links([["my-00000001", "멀쩡", "/x"]])
    assert seen == [True]
    assert not ui._MY_LINKS_LOCK.locked()
    ui.set_my_links(())


def test_site_and_plugin_links_keep_their_order(conn):
    ui.add_ext_links([("zsite", "사이트 것", "https://site.example/", "")])
    others = list(ui.EXT_LINKS)
    a = mylinks.add(conn, "가", "https://a.example/1", show=False)
    b = mylinks.add(conn, "나", "https://a.example/2", show=False)
    assert [r[0] for r in ui.EXT_LINKS] == [a["id"], b["id"]] + [r[0] for r in others]
    ui.add_ext_links([("zplug", "플러그인 것", "https://plug.example/", "")])
    mylinks.remove(conn, a["id"])
    assert [r[0] for r in ui.EXT_LINKS] == [b["id"]] + [r[0] for r in others] + ["zplug"]


def test_warm_keeps_the_menu_when_db_fails(conn, monkeypatch):
    mylinks.add(conn, "위키", "https://wiki.example.com/", show=False)

    def boom(*a, **k):
        raise tracker.sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", boom)
    assert mylinks.warm() is False and "위키" in _names()


def test_prebuild_shell_carries_links(conn):
    """미리 짓기 프로세스는 콘솔의 캐시를 못 본다 — 셸 값으로 실려 가고, 링크가 바뀌면 지문이 바뀌어 다시 짓는다."""
    key = ("/issues", None, True, None)
    before = console.target_ctx(key)
    assert before["shell"]["links"] == []
    row = mylinks.add(conn, "위키", "https://wiki.example.com/", show=False)
    after = json.loads(json.dumps(console.target_ctx(key)))
    assert after["shell"]["links"] == [[row["id"], "위키", "https://wiki.example.com/"]]
    same_keys = {**after, "shell": {**after["shell"], "hk": before["shell"]["hk"]}, "dv": [1, 1]}
    before["dv"] = after["dv"] = [1, 1]
    assert None is not console._pb_state(before, 0, key) != console._pb_state(same_keys, 0, key)   # 링크만 달라도 바뀐다
    ui.set_my_links(())                              # 짓기 프로세스는 옛 메뉴를 들고 있다
    assert "위키</a>" not in console.render_target(key, after)[1]           # 콘솔 몫: 캐시를 안 건드린다
    assert 'href="https://wiki.example.com/"' in console.render_target(key, after, adopt_shell=True)[1]
    assert ui.EXT_LINKS[0] == (row["id"], "위키", "https://wiki.example.com/")
    assert "위키</a>" not in console.render_target(key, before, adopt_shell=True)[1]                # 지운 것도 따라온다


def test_console_start_and_worker_warm_links_before_letters(conn, monkeypatch):
    """기동 두 자리 모두 링크 칸을 먼저 세운다 — 뒤에 서면 사람이 준 글자를 「모르는 칸」으로 버린다."""
    import prebuild_worker
    row = mylinks.add(conn, "위키", "https://wiki.example.com/", show=False)
    ch = _free_letter()
    _give_letter(conn, row, ch)
    ui.set_my_links(())
    ui.set_hotkeys({}, True)
    prebuild_worker.warm()
    assert ui.hotkeys()[ui.ext_key(row["id"])] == ch and "위키" in _names()
    import inspect
    for fn in (console.main, prebuild_worker.warm):
        src = inspect.getsource(fn)
        assert 0 < src.index("mylinks.warm()") < src.index("hotkeys.warm()"), fn


# ── 관제소를 거쳐 열기 ──────────────────────────────────────────────────────────────────────

def test_show_link_href_is_console_path(conn, ports):
    row = mylinks.add(conn, "도구", "http://127.0.0.1:9999/board?x=1", show=True)
    assert showreg.get(conn, row["show"])["target"] == "http://127.0.0.1:9999"
    assert row["url"] == "http://127.0.0.1:9999/board?x=1"
    assert mylinks.href(row) == f"/show/{row['show']}/board?x=1"
    assert f'href="/show/{row["show"]}/board?x=1" target="_blank"' in ui.drawer("/issues")
    two = mylinks.add(conn, "도구 둘", "http://127.0.0.1:9999/한글", show=True)     # 같은 포트 — 열쇠는 하나, 경로는 저마다
    assert two["show"] == row["show"]
    assert [u for _i, _n, u in ui.links_shell()] == [f"/show/{row['show']}/board?x=1",
                                                     f"/show/{row['show']}/%ED%95%9C%EA%B8%80"]
    plain = mylinks.edit(conn, row["id"], "도구", row["url"], show=False)
    assert plain["show"] == "" and mylinks.href(plain) == row["url"]


def test_show_link_href_keeps_the_fragment(conn, ports):
    """해시 라우터 대시보드(`/#/board`)는 조각을 떼면 첫 쪽으로 떨어진다 — 콘솔을 거쳐도 조각은 남긴다."""
    one = mylinks.add(conn, "해시 앱", "http://127.0.0.1:9999/#/board", show=True)
    assert mylinks.href(one) == f"/show/{one['show']}/#/board"
    two = mylinks.add(conn, "질의와 조각", "http://127.0.0.1:9999/app?x=1#/보드", show=True)
    assert mylinks.href(two) == f"/show/{two['show']}/app?x=1#/%EB%B3%B4%EB%93%9C"
    three = mylinks.add(conn, "조각 없음", "http://127.0.0.1:9999/app?x=1", show=True)
    assert mylinks.href(three) == f"/show/{three['show']}/app?x=1" and "#" not in mylinks.href(three)
    four = mylinks.add(conn, "빈 조각", "http://127.0.0.1:9999/app#", show=True)
    assert "#" not in mylinks.href(four)
    plain = mylinks.edit(conn, one["id"], "해시 앱", one["url"], show=False)
    assert mylinks.href(plain) == "http://127.0.0.1:9999/#/board"


def test_edit_of_a_stopped_tool_keeps_its_registration(conn, ports):
    """이름이나 경로만 고치는데 꺼진 도구를 다시 물어 거절하지 않는다. 다른 포트로 바꾸면 묻는다."""
    row = mylinks.add(conn, "도구", "http://127.0.0.1:9999/", show=True)
    ports["refuse"] = "9999 에서 듣는 서버가 없다"
    got = mylinks.edit(conn, row["id"], "새 이름", "http://127.0.0.1:9999/b", show=True)
    assert (got["name"], got["show"]) == ("새 이름", row["show"])
    raw = _raw(conn)
    with pytest.raises(showreg.Refused):
        mylinks.edit(conn, row["id"], "새 이름", "http://127.0.0.1:9998/", show=True)
    showreg.off(conn, row["show"])                   # 등록이 없어졌으면 같은 포트라도 다시 묻는다
    with pytest.raises(showreg.Refused):
        mylinks.edit(conn, row["id"], "새 이름", "http://127.0.0.1:9999/b", show=True)
    assert _raw(conn) == raw


def test_edit_is_refused_when_the_registration_moved_meanwhile(conn, ports, monkeypatch):
    """등록을 그대로 쓰려던 사이 그 링크가 다른 포트로 바뀌었으면 쓰지 않는다 — 주소와 열쇠가 어긋난 링크를 남기지 않는다."""
    row = mylinks.add(conn, "도구", "http://127.0.0.1:9999/", show=True)
    real, first = mylinks._covers, []

    def covers(c, key, url):
        got = real(c, key, url)
        if not first:
            first.append(1)
            other = tracker.connect()
            try:
                mylinks.edit(other, row["id"], "도구", "http://127.0.0.1:9998/", show=True)
            finally:
                other.close()
        return got
    monkeypatch.setattr(mylinks, "_covers", covers)
    with pytest.raises(ValueError, match="그 사이 이 링크가 바뀌었다"):
        mylinks.edit(conn, row["id"], "새 이름", "http://127.0.0.1:9999/b", show=True)
    [left] = mylinks.load(conn)
    assert left["url"] == "http://127.0.0.1:9998/" and showreg.get(conn, left["show"])["target"] == "http://127.0.0.1:9998"


def test_state_and_relink(conn, ports, monkeypatch):
    a = mylinks.add(conn, "하나", "http://127.0.0.1:9999/1", show=True)
    b = mylinks.add(conn, "둘", "http://127.0.0.1:9999/2", show=True)
    plain = mylinks.add(conn, "그대로", "http://127.0.0.1:9999/3", show=False)
    for why, want in (("", ""), ("down", "down"), ("moved", "closed"), ("console", "closed"), ("unsure", "closed"),
                      ("far", "closed")):
        monkeypatch.setattr(showreg, "check_live_cached", lambda row, why=why: why)
        assert mylinks.state(conn, a) == want and mylinks.state(conn, plain) == ""
        assert mylinks.why(conn, a) == why and mylinks.why(conn, plain) == ""
    showreg.off(conn, a["show"])
    monkeypatch.setattr(showreg, "check_live_cached", lambda row: "")
    assert mylinks.state(conn, a) == "closed" and mylinks.why(conn, a) == "gone"
    got = mylinks.relink(conn, a["id"])
    assert got["show"] != a["show"] and got["id"] == a["id"] and mylinks.state(conn, got) == ""
    assert [r["show"] for r in mylinks.load(conn)] == [got["show"], got["show"], ""]     # 같은 등록을 쓰던 링크도 함께
    assert ui.links_shell()[1] == [b["id"], "둘", f"/show/{got['show']}/2"]


def test_purge_keeps_my_link_targets(conn):
    for key, port in ((KEY_A, 1), (KEY_B, 2)):
        conn.execute("INSERT INTO show(key, kind, target, workdir, created) VALUES(?,?,?,?,?)",
                     (key, "port", f"http://127.0.0.1:{port}", "/w", "2026-11-01T10:00:00"))
    _put(conn, [{"id": "my-00000001", "name": "도구", "url": "http://127.0.0.1:1/", "show": KEY_A}])
    assert mylinks.show_keys(conn) == {KEY_A}
    assert showreg.purge(conn, "2026-12-02T10:00:00") == 1
    assert showreg.get(conn, KEY_A) is not None and showreg.get(conn, KEY_B) is None
    _put(conn, "[]")
    assert showreg.purge(conn, "2026-12-02T10:00:00") == 1


def test_reregister_from_other_folder_updates_link(conn, tmp_path):
    """같은 포트를 다른 폴더의 프로그램이 다시 등록하면 옛 열쇠가 죽는다 — 링크는 새 열쇠를 따라간다(진짜 서버)."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    port, proc = _free_port(), None
    try:
        proc = _serve(port, a)
        row = mylinks.add(conn, "도구", f"http://127.0.0.1:{port}/x", show=True)
        assert mylinks.state(conn, row) == ""
        _stop(proc)
        proc = _serve(port, b)
        new, _existing = showreg.register(conn, f"http://127.0.0.1:{port}/", issue=None, title="", session="",
                                          now=tracker._now())
    finally:
        _stop(proc)
    assert new["replaced"] == row["show"] != new["key"]
    assert [r["show"] for r in mylinks.load(conn)] == [new["key"]]
    assert f'href="/show/{new["key"]}/x"' in ui.drawer("/issues")
    assert mylinks.swap_key(conn, KEY_A, KEY_B) == 0


# ── 주소 판정 ───────────────────────────────────────────────────────────────────────────────

def test_here():
    assert mylinks.here("http://127.0.0.1:9999/") and mylinks.here("http://[::1]:1/") and mylinks.here("http://LOCALHOST/")
    assert not mylinks.here("http://192.0.2.1/") and not mylinks.here("https://wiki.example.com/")
    assert not mylinks.here("") and not mylinks.here("http://[bad/")


def test_suggest():
    for url, want in (("127.0.0.1:9999", "http://127.0.0.1:9999"), (" localhost/a ", "http://localhost/a"),
                      ("wiki.example.com", "https://wiki.example.com"), ("wiki.example.com:8080/a", "http://wiki.example.com:8080/a"),
                      ("192.0.2.1/a", "http://192.0.2.1/a"), ("wiki", "http://wiki"),
                      ("javascript:x", ""), ("mailto:a@b.example", ""), ("ftp://a.example", ""), ("https://a.example", ""),
                      ("/issues", ""), ("a b", ""), ("a:b", ""), ("", "")):
        assert mylinks.suggest(url) == want, url


def test_stored_rows_pass_the_shared_link_check(conn):
    """메뉴가 쓰는 검사(`config.link_problem`)와 이 모듈의 검사가 갈리지 않는다 — 저장된 행은 늘 메뉴에 선다."""
    row = mylinks.add(conn, "위키", "https://user@위키.example:8443/가?나=다#라", show=False)
    assert config.link_problem(row["id"], row["name"], row["url"], "") == "" and "위키" in _names()


# ── 시험 격리 — 루트 conftest 가 새 전역을 되돌린다(이슈 #20434) ──────────────────────────────

def test_zz_isolation_a_dirties_the_globals():
    import plugin_registry
    plugin_registry.LAST_RESULTS.append("leak")
    plugin_registry._RELEASED.add("leak")
    ui.SITE_LINK_BAD.append((0, "leak", "", ""))


def test_zz_isolation_b_sees_them_restored():
    import plugin_registry
    assert "leak" not in plugin_registry.LAST_RESULTS and "leak" not in plugin_registry._RELEASED
    assert all(b[1] != "leak" for b in ui.SITE_LINK_BAD)
