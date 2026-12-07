"""이슈 #20010 — 첫 화면. 내 메뉴 고치기 화면에서 따로 고른 화면(`menu.home`)으로, 관제소 주소(`/`)를 바깥에서 열면
(주소창·홈 화면 앱) 302 한다. 앱 안 링크(같은 출처)·질의 붙은 `/`·고르지 않음은 종전처럼 지금 화면이다."""
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import console  # noqa: E402
import mymenu  # noqa: E402
import mymenu_page  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402

OUTSIDE = {"Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate"}
INSIDE = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate"}
MINE = ("/issues", "/decisions", "/", "/merge")


@pytest.fixture(autouse=True)
def _restore(monkeypatch):
    for name in ("_MINE", "_HOME", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    monkeypatch.setattr(mymenu, "_PREV", None)
    monkeypatch.setattr(mymenu, "_PREV_HOME", "")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


# ── 첫 화면 경로 ──

def test_home_path_is_the_chosen_slot_not_the_first(monkeypatch):
    monkeypatch.setattr(ui, "_MINE", MINE)
    monkeypatch.setattr(ui, "_HOME", "/merge")
    assert ui.home_path() == "/merge"
    monkeypatch.setattr(ui, "_HOME", "")
    assert ui.home_path() == "/"                     # 고르지 않으면 차례와 무관하게 지금


def test_home_path_falls_back_when_not_standing(monkeypatch):
    monkeypatch.setattr(ui, "_HOME", "/merge")
    monkeypatch.setattr(ui, "_MINE", ("/issues",))   # 내 메뉴에서 빠졌다
    assert ui.home_path() == "/"
    monkeypatch.setattr(ui, "_HOME", "/zz-off")
    monkeypatch.setattr(ui, "_MINE", ("/zz-off", "/issues"))   # 꺼진 플러그인 화면
    assert ui.home_path() == "/"


# ── 저장 ──

def test_save_writes_home_and_cache(conn):
    mymenu.save(conn, list(MINE), "/decisions")
    assert mymenu.load_home(conn) == "/decisions" and ui.home_path() == "/decisions"
    mymenu.save(conn, list(MINE), "")
    assert mymenu.load_home(conn) == "" and ui.home_path() == "/"
    assert mymenu._PREV_HOME == "/decisions"         # 되돌리기가 돌려놓을 값


def test_save_refuses_home_outside_menu_and_writes_nothing(conn):
    mymenu.save(conn, list(MINE), "/merge")
    with pytest.raises(ValueError):
        mymenu.save(conn, ["/issues"], "/merge")
    assert mymenu.load(conn) == list(MINE) and mymenu.load_home(conn) == "/merge"


def test_save_without_home_keeps_it_only_while_in_menu(conn):
    mymenu.save(conn, list(MINE), "/merge")
    mymenu.save(conn, ["/merge", "/issues"])           # 칸 없음(옛 화면) — 남아 있으니 둔다
    assert mymenu.load_home(conn) == "/merge"
    mymenu.save(conn, ["/issues"])                      # 빠졌으니 푼다
    assert mymenu.load_home(conn) == ""


def test_warm_reads_home(conn):
    mymenu.save(conn, list(MINE), "/merge")
    ui.set_home("")
    assert mymenu.warm() and ui._HOME == "/merge"


def test_handle_save_reads_home_field(conn):
    form = {"p": list(MINE), "n": [str(len(MINE))], "home": ["/decisions"]}
    assert mymenu_page.handle_save(form) == (200, "ok")
    assert mymenu.load_home(conn) == "/decisions"
    form["home"] = ["/plan"]
    code, why = mymenu_page.handle_save(form)
    assert code == 400 and "첫 화면" in why


# ── 들어오는 길 ──

def _nav(site, ref=None, mode="navigate"):
    return {"Sec-Fetch-Site": site, "Sec-Fetch-Mode": mode, **({"Referer": ref} if ref else {})}


def test_entry_nav_is_every_page_move_not_from_inside_this_console():
    """이슈 #20025 — 안드로이드 홈 화면 바로가기는 `none` 이 아닐 수 있고, 팀 포털 「열기」는 같은 출처다. 앱 안 이동만 빼고 센다."""
    for site in ("none", "cross-site", "same-site"):
        assert console.entry_nav(_nav(site), "h:1", "") is True, site
    assert console.entry_nav(_nav("cross-site", "https://github.com/"), "h:1", "") is True
    # 같은 출처 — 이 관제소 화면에서 왔거나 Referer 를 안 남기는 화면(코드 미리보기)이면 앱 안이다
    assert console.entry_nav(_nav("same-origin", "https://h:1/issues"), "h:1", "") is False
    assert console.entry_nav(_nav("same-origin"), "h:1", "") is False
    # 사외 접두 — 포털(접두 밖)에서 넘어오면 바깥, 접두 안이면 앱 안
    assert console.entry_nav(_nav("same-origin", "https://h/w/"), "h", "/w/c/a") is True
    assert console.entry_nav(_nav("same-origin", "https://h/w/c/a/issues"), "h", "/w/c/a") is False
    assert console.entry_nav(_nav("same-origin", "https://h/w/c/a/"), "h", "/w/c/a") is False
    # 쪽 이동이 아니거나 머리가 없으면 아니다
    assert console.entry_nav(_nav("none", mode="cors"), "h:1", "") is False
    assert console.entry_nav({}, "h:1", "") is False


def test_root_redirects_outside_entry_to_home(monkeypatch):
    monkeypatch.setattr(ui, "_MINE", MINE)
    monkeypatch.setattr(ui, "_HOME", "/merge")
    with LiveConsole() as lc:
        for hdr in (OUTSIDE, _nav("cross-site")):        # 주소창, 안드로이드 바로가기·다른 앱
            st, loc, _b = lc.get_raw("/", headers=hdr)
            assert (st, loc) == (302, "/merge"), hdr
        assert lc.get_raw("/?open=1", headers=INSIDE)[:2] == (302, "/merge")   # 갈 곳 없는 알림을 눌렀다(sw.js)
        # 앱 안 「지금」 탭·머리 없는 요청·질의 붙은 `/` 는 지금 화면
        for path, hdr in (("/", INSIDE), ("/", None), ("/?added=3", OUTSIDE)):
            st, loc, body = lc.get_raw(path, headers=hdr)
            assert st == 200 and loc == "" and "<h1>지금" in body, (path, hdr)


def test_root_stays_now_when_not_chosen(monkeypatch):
    monkeypatch.setattr(ui, "_MINE", MINE)
    monkeypatch.setattr(ui, "_HOME", "")
    with LiveConsole() as lc:
        for path in ("/", "/?open=1"):
            st, loc, body = lc.get_raw(path, headers=OUTSIDE)
            assert st == 200 and loc == "" and "<h1>지금" in body, path


# ── 여는 길 기록(이슈 #20025) ──

def test_nav_mark_keeps_known_words_only():
    hdr = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-User": "?1", "Sec-CH-UA-Mobile": "?1"}
    assert console.nav_mark(hdr, "h:1", "") == "site:cross-site,mode:navigate,user:1,ref:-,reload:0,mobile:1"
    bad = console.nav_mark({"Sec-Fetch-Site": "x ua=headless", "Cache-Control": "max-age=0"}, "h:1", "")
    assert bad == "site:other,mode:-,user:0,ref:-,reload:1,mobile:0"
    for ref, base, want in (("https://h:1/issues?q=secret", "", "in"), ("https://o/issues", "", "out"), ("https://[", "", "out"),
                            ("https://h:1/w/c/a/issues", "/w/c/a", "in"), ("https://h:1/w/portal", "/w/c/a", "out")):
        got = console.nav_mark({"Referer": ref}, "h:1", base)
        assert f",ref:{want}," in got and "secret" not in got, ref


def test_root_log_line_carries_nav_tail_only_for_root(tmp_path, monkeypatch):
    log = tmp_path / "nav.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    with LiveConsole() as lc:
        lc.get_raw("/", headers=OUTSIDE)
        lc.get_raw("/favicon.ico", headers=OUTSIDE)
    root, other = log.read_text().splitlines()[:2]
    assert re.match(r"^\S+ \S+ GET / hdr_token=N -> 200 nav=site:none,mode:navigate,", root), root
    assert "nav=" not in other


# ── 고치기 화면 ──

def _page(monkeypatch, home):
    monkeypatch.setattr(ui, "_MINE", MINE)
    monkeypatch.setattr(ui, "_HOME", home)
    return mymenu_page.render_page("tok", {}, "/nonexistent-ops.log")


def _row(html, path):
    return re.search(r'<li class="mm-row[^"]*" data-p="%s".*?</li>' % re.escape(path), html, re.S).group(0)


def test_page_marks_home_row_and_line(monkeypatch):
    html = _page(monkeypatch, "/merge")
    assert 'data-home="/merge"' in html
    merge, issues = _row(html, "/merge"), _row(html, "/issues")
    assert '<span class="mm-homeb">' in merge and mymenu_page.HOME_OFF in merge
    assert '<span class="mm-homeb" hidden>' in issues and mymenu_page.HOME_ON in issues
    line = re.search(r'<p class="mm-home">.*?</p>', html, re.S).group(0)
    assert "머지 큐" in line and mymenu_page.HOME_TAIL_ON in line


def test_page_without_home_says_now(monkeypatch):
    html = _page(monkeypatch, "")
    assert 'data-home=""' in html and html.count('<span class="mm-homeb" hidden>') >= len(MINE)
    line = re.search(r'<p class="mm-home">.*?</p>', html, re.S).group(0)
    assert "<b class=\"mm-homen\">지금</b>" in line and mymenu_page.HOME_TAIL_OFF in line


def test_js_copy_and_body_agree_with_server():
    js = ui.MYMENU_JS
    for text in (mymenu_page.HOME_ON, mymenu_page.HOME_OFF, mymenu_page.HOME_TAIL_ON, mymenu_page.HOME_TAIL_OFF):
        assert text in js, text
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    src = ("var W = {}; (new Function('window', %s))(W); var M = W._mymenu;"
           "console.log(JSON.stringify([M.body('t',['/a','/b'],'/b'), M.body('t',['/a']), M.msgHome('머지 큐', true).short]))"
           % json.dumps(js))
    p = subprocess.run([node, "-e", src], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    with_home, without, msg = json.loads(p.stdout.strip().splitlines()[-1])
    assert with_home == "token=t&n=2&p=%2Fa&p=%2Fb&home=%2Fb" and "home" not in without
    assert msg == "머지 큐를 첫 화면으로"
