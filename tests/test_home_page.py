"""이슈 #20010 — 첫 화면. 내 메뉴 고치기 화면에서 따로 고른 화면(`menu.home`)으로, 관제소 주소(`/`)를 열면 302 한다.
#20145 판 2 부터 「지금」은 이슈 화면으로 합쳐 `/` 는 무엇이든 302 한다 — 고르지 않았으면 `/issues`, 담기 뒤 `?added=`·
머지 실패 행의 `?nx=` 는 `/issues` 로 옮겨 싣는다."""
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
from helpers import LiveConsole, log_lines  # noqa: E402

OUTSIDE = {"Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate"}
INSIDE = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate"}
MINE = ("/issues", "/decisions", "/docs", "/merge")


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
    assert ui.home_path() == "/issues"               # 고르지 않으면 차례와 무관하게 이슈


def test_home_path_falls_back_when_not_standing(monkeypatch):
    monkeypatch.setattr(ui, "_HOME", "/merge")
    monkeypatch.setattr(ui, "_MINE", ("/issues",))   # 내 메뉴에서 빠졌다
    assert ui.home_path() == "/issues"
    monkeypatch.setattr(ui, "_HOME", "/zz-off")
    monkeypatch.setattr(ui, "_MINE", ("/zz-off", "/issues"))   # 꺼진 플러그인 화면
    assert ui.home_path() == "/issues"


def test_home_path_never_returns_root(monkeypatch):
    """옛 「지금」(`/`)을 첫 화면으로 저장했어도 `/issues` 다 — `/` 로 돌려보내면 들머리 302 가 제자리를 돈다(#20145 판 2)."""
    monkeypatch.setattr(ui, "_MINE", ("/", "/issues"))
    monkeypatch.setattr(ui, "_HOME", "/")
    assert "/" not in {p for p, _l, _i in ui._mine_first()}  # `/` 는 메뉴 칸이 아니다 — 캐시에 남아도 서지 않는다
    assert ui.home_path() == "/issues"
    monkeypatch.setattr(ui, "_MINE", ("/issues",))           # 칸이 빠진 뒤에도 저장값은 `/` 로 남을 수 있다
    assert ui.home_path() == "/issues"


def test_root_saved_as_home_does_not_loop(monkeypatch):
    monkeypatch.setattr(ui, "_MINE", ("/", "/issues"))
    monkeypatch.setattr(ui, "_HOME", "/")
    with LiveConsole() as lc:
        assert lc.get_raw("/", headers=OUTSIDE)[:2] == (302, "/issues")


# ── 저장 ──

def test_save_writes_home_and_cache(conn):
    mymenu.save(conn, list(MINE), "/decisions")
    assert mymenu.load_home(conn) == "/decisions" and ui.home_path() == "/decisions"
    mymenu.save(conn, list(MINE), "")
    assert mymenu.load_home(conn) == "" and ui.home_path() == "/issues"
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


def test_save_refuses_root_as_home(conn):
    """옛 「지금」(`/`)은 메뉴에서 빠져 첫 화면으로 저장되지 않는다(#20145 판 2) — 내 메뉴에 넣지도 못한다."""
    mymenu.save(conn, list(MINE), "/merge")
    for paths in (list(MINE), ["/", "/issues"]):
        with pytest.raises(ValueError):
            mymenu.save(conn, paths, "/")
    assert mymenu.load(conn) == list(MINE) and mymenu.load_home(conn) == "/merge"


def test_stored_root_home_reads_as_none(conn):
    """앞 판에서 저장해 둔 첫 화면 `/` 는 읽을 때 빈 값(고르지 않음 — 이슈)이다."""
    tracker.setting_set(conn, mymenu.HOME_KEY, "/")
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


def test_root_redirects_to_home_from_anywhere(monkeypatch):
    """고른 첫 화면이 있으면 바깥에서 열든(주소창·바로가기) 앱 안에서 열든(#20145 판 2 — 「지금」 탭이 없다) 그리로 간다."""
    monkeypatch.setattr(ui, "_MINE", MINE)
    monkeypatch.setattr(ui, "_HOME", "/merge")
    with LiveConsole() as lc:
        for hdr in (OUTSIDE, _nav("cross-site"), INSIDE, None):
            st, loc, _b = lc.get_raw("/", headers=hdr)
            assert (st, loc) == (302, "/merge"), hdr
        assert lc.get_raw("/?open=1", headers=INSIDE)[:2] == (302, "/merge")   # 갈 곳 없는 알림을 눌렀다(sw.js)
        assert lc.get_raw("/?added=3", headers=OUTSIDE)[:2] == (302, "/issues?added=3")   # 담기 뒤 토스트는 이슈 화면 몫


def test_root_goes_to_issues_when_not_chosen(monkeypatch):
    monkeypatch.setattr(ui, "_MINE", MINE)
    monkeypatch.setattr(ui, "_HOME", "")
    with LiveConsole() as lc:
        for path, hdr in (("/", OUTSIDE), ("/?open=1", OUTSIDE), ("/", _nav("same-origin", lc.base + "/issues"))):
            st, loc, _b = lc.get_raw(path, headers=hdr)
            assert (st, loc) == (302, "/issues"), (path, hdr)


def test_root_carries_added_and_nx_to_issues(monkeypatch):
    """옛 「지금」의 표식 — 숫자 `added` 와 고정 낱말 `nx` 만 옮겨 싣는다(되울리지 않는다)."""
    monkeypatch.setattr(ui, "_MINE", MINE)
    monkeypatch.setattr(ui, "_HOME", "")
    with LiveConsole() as lc:
        for path, want in (("/?added=7", "/issues?added=7"), ("/?nx=retry", "/issues?nx=retry"),
                           ("/?nx=dismiss", "/issues?nx=dismiss"), ("/?nx=refused", "/issues?nx=refused"),
                           ("/?nx=evil", "/issues"), ("/?added=x1", "/issues")):
            assert lc.get_raw(path, headers=OUTSIDE)[:2] == (302, want), path


def test_root_keeps_slot_param(monkeypatch):
    """칸 모드(`wdslot=1`, #20088)의 `/` 는 이슈 칸으로 — 칸 표시를 잇는다(두 번 붙지 않는다)."""
    monkeypatch.setattr(ui, "_MINE", MINE)
    monkeypatch.setattr(ui, "_HOME", "")
    with LiveConsole() as lc:
        assert lc.get_raw("/?wdslot=1", headers=OUTSIDE)[:2] == (302, "/issues?wdslot=1")
        assert lc.get_raw("/?added=4&wdslot=1", headers=OUTSIDE)[:2] == (302, "/issues?added=4&wdslot=1")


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
        log_lines(str(log), 1)              # 줄은 응답 뒤에 선다 — 기다려야 차례가 선다(이슈 #20143)
        lc.get_raw("/favicon.ico", headers=OUTSIDE)
        log_lines(str(log), 2)
    root, other = log.read_text().splitlines()[:2]
    assert re.match(r"^\S+ \S+ GET / hdr_token=N -> 302 nav=site:none,mode:navigate,", root), root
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
    line = re.search(r'<p class="mm-home"[^>]*>.*?</p>', html, re.S).group(0)
    assert "머지 큐" in line and mymenu_page.HOME_TAIL_ON in line


def test_page_without_home_says_issues(monkeypatch):
    """고르지 않은 첫 화면은 이슈다(#20145 판 2 판단 23) — 이름은 `HOME_NONE` 하나, JS 는 줄의 `data-home-none` 을 읽는다."""
    assert mymenu_page.HOME_NONE == "이슈(고르지 않음)"
    html = _page(monkeypatch, "")
    assert 'data-home=""' in html and html.count('<span class="mm-homeb" hidden>') >= len(MINE)
    line = re.search(r'<p class="mm-home"[^>]*>.*?</p>', html, re.S).group(0)
    assert f'data-home-none="{mymenu_page.HOME_NONE}"' in line
    assert f'<b class="mm-homen">{mymenu_page.HOME_NONE}</b>' in line and mymenu_page.HOME_TAIL_OFF in line
    assert "지금" not in line


def test_page_root_home_is_not_a_home(monkeypatch):
    """저장된 첫 화면이 옛 「지금」(`/`)이면 고치기 화면도 `ui.home_path` 와 같이 고르지 않음으로 본다(#20145 판 2)."""
    monkeypatch.setattr(ui, "_MINE", ("/", *MINE))
    monkeypatch.setattr(ui, "_HOME", "/")
    html = mymenu_page.render_page("tok", {}, "/nonexistent-ops.log")
    assert 'data-home=""' in html
    assert f'<b class="mm-homen">{mymenu_page.HOME_NONE}</b>' in html


def test_js_copy_and_body_agree_with_server():
    js = ui.MYMENU_JS
    for text in (mymenu_page.HOME_ON, mymenu_page.HOME_OFF, mymenu_page.HOME_TAIL_ON, mymenu_page.HOME_TAIL_OFF):
        assert text in js, text
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    src = ("var W = {}; (new Function('window', %s))(W); var M = W._mymenu;"
           "console.log(JSON.stringify([M.body('t',['/a','/b'],'/b'), M.body('t',['/a']), M.msgHome('머지 큐', true).short,"
           " M.msgHome('', false).long]))"
           % json.dumps(js))
    p = subprocess.run([node, "-"], input=src, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    with_home, without, msg, off = json.loads(p.stdout.strip().splitlines()[-1])
    assert with_home == "token=t&n=2&p=%2Fa&p=%2Fb&home=%2Fb" and "home" not in without
    assert msg == "머지 큐를 첫 화면으로"
    # 첫 화면을 풀면 관제소 주소는 이슈 화면을 연다(#20145 판 2) — 「지금 화면」이 아니다
    assert "관제소 주소를 열면 이슈 화면이 뜬다" in off and "지금" not in off
    assert "data-home-none" in js and "'지금'" not in js
