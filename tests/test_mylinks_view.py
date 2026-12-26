"""설정 화면의 「내 링크」·「켤 때 빠진 것」 카드와 그 길(이슈 #20434 판 1) — `mylinks_view`.

카드 HTML 은 함수로, 동작은 진짜 소켓(`LiveConsole`)과 `handle` 로 잰다. 포트 등록(`showreg.check_port`)은 대역이고 이름 풀이는
시험 밖이다 — 화면을 그리는 길이 이름을 풀거나 포트를 물으면 시험이 진다(`_no_wait`).
"""
import html as htmllib
import json
import os
import re
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import auth  # noqa: E402
import console  # noqa: E402
import mylinks  # noqa: E402
import mylinks_view  # noqa: E402
import plugin_registry  # noqa: E402
import settings_page  # noqa: E402
import showreg  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402

KEY = "a" * 32
EVIL = '<b>"x"&\'y\''


def _row(n, name="도구", url="http://127.0.0.1:8181/a", show=""):
    return {"id": f"my-0000000{n}", "name": name, "url": url, "show": show}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(mylinks_view, "_SEEN", {})
    monkeypatch.setattr(ui, "_DOMAIN", "https://wd.example.com")
    monkeypatch.setattr(ui, "_HK", ui._HK)

REAL_CHECK_PORT = showreg.check_port


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def ports(monkeypatch):
    """포트 등록 대역 — `refuse` 를 채우면 그 까닭으로 거절한다."""
    st = {"refuse": ""}

    def check(url):
        if st["refuse"]:
            raise showreg.Refused(st["refuse"])
        return re.match(r"https?://[^/?#]+", url).group(), "/w/a", 1
    monkeypatch.setattr(showreg, "check_port", check)
    monkeypatch.setattr(showreg, "check_live_cached", lambda row: "")
    return st


@pytest.fixture
def _no_wait(monkeypatch):
    """화면을 그리는 길에서 포트를 묻거나 이름을 풀면 진다."""
    def boom(*a, **kw):
        raise AssertionError(f"화면을 그리다 기다린다: {a}")
    monkeypatch.setattr(showreg, "check_live", boom)
    monkeypatch.setattr(showreg, "check_live_cached", boom)
    real = showreg.local_addrs

    def addrs(host):
        assert re.fullmatch(r"[0-9.]+|[0-9a-f:]*:[0-9a-f:]*|localhost", host), host
        return real(host)
    monkeypatch.setattr(showreg, "local_addrs", addrs)


def _text(html):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", "", html)))


def _plain(card):
    """주소의 사선을 글자로 되돌린 카드 — 도메인으로 연 화면에서도 쓴 대로 나가게 글자 참조로 적는다(`mylinks_view._as_is`)."""
    return card.replace("&#47;", "/")


def _do(action, **form):
    code, out = mylinks_view.handle(action, {"token": ["T"], **{k: [str(v)] for k, v in form.items()}})
    if out.get("card"):
        out["card"] = _plain(out["card"])
    return code, out


def _names(conn):
    return [r["name"] for r in mylinks.load(conn)]


def _li(card, rid):
    return re.search(rf'<li[^>]* data-id="{rid}">.*?</li>', card, re.S).group()


# ── 「내 링크」 카드 ──────────────────────────────────────────────────────────────────────────

def test_empty_list_opens_the_form(_no_wait):
    card = mylinks_view.links_card("T", [])
    assert card.startswith('<div class="card lkc lk" id="sec-links"') and 'data-token="T"' in card
    assert "<details" not in card and card.count("<form") == 1 and 'data-form="new"' in card
    assert "이미 쓰는 도구의 이름과 주소를 적으면" in card and ">그만<" not in card
    assert re.search(r'lk-wayf"[^>]* hidden>', card)                # 주소를 적기 전에는 「여는 길」이 없다
    assert re.search(r'name="via" value="1" checked', card)
    assert card.count("data-fresh-ignore") == 2 and "data-fresh-hold" not in card


def test_rows_are_folded_with_add_row_last(_no_wait):
    rows = [_row(1, "하나"), _row(2, "둘", "https://192.0.2.77/"), _row(3, "셋", show=KEY)]
    card = mylinks_view.links_card("T", rows)
    assert " open>" not in card and card.count('<details class="lk-d') == 4
    assert card.index(">셋<") < card.index("링크 더하기")
    one, two, three = (_li(card, r["id"]) for r in rows)
    assert "관제소 PC 에서만" in one and "관제소 PC 에서만" not in two + three       # 안 열리는 곳이 있을 때만 말한다
    assert 'href="http://127.0.0.1:8181/a"' in one and f'href="/show/{KEY}/a"' in three
    assert re.search(r'data-a="up"[^>]* disabled', one) and not re.search(r'data-a="down"[^>]* disabled', one)
    assert re.search(r'data-a="down"[^>]* disabled', three)
    # 적은 주소로 여는 안쪽 링크는 그 길이 골라져 있고, 바깥 링크는 처음 값(폰에서도 열기)이다
    assert re.search(r'value="0" checked', one) and re.search(r'value="1" checked', two) and re.search(r'value="1" checked', three)
    assert "<span>열어 보기</span>" in one                          # 밑줄은 글에만 긋는다
    assert 'data-a="up"' not in mylinks_view.links_card("T", rows[:1])


def test_named_host_waits_for_look(_no_wait):
    """이름 주소는 그리면서 풀지 않는다 — 모르는 채로 서고, 감춘 「여는 길」에는 저장된 쪽이 골라져 있다."""
    li = _li(mylinks_view.links_card("T", [_row(1, url="http://tower.lan:8181/")]), "my-00000001")
    assert 'class="lk-w"' not in li and re.search(r'lk-wayf"[^>]* hidden>', li) and re.search(r'value="0" checked', li)


def test_open_row_shows_typed_text_and_reasons():
    rows = [_row(1), _row(2, "둘", "https://a.example/")]
    card = mylinks_view.links_card("T", rows, open_id="my-00000001", form={"name": EVIL, "url": "x y", "via": True},
                                   errors={"name": "이름 까닭", "url": "주소 까닭", "way": "길 " + EVIL})
    li = _li(card, "my-00000001")
    assert '<details class="lk-d" name="lk" open>' in li and card.count(" open>") == 1
    assert f'value="{htmllib.escape(EVIL)}"' in li and 'value="x y"' in li
    assert li.count('aria-invalid="true"') == 2 and "이름 까닭" in li and "주소 까닭" in li
    assert htmllib.escape(EVIL) in li and EVIL not in card
    assert "data-fresh-hold" in li


def test_fix_button_carries_the_fixed_address():
    card = _plain(mylinks_view.links_card("T", [], form={"name": "위키", "url": "wiki.example.com", "via": True},
                                          errors={"url": "주소 앞에", "fix": "https://wiki.example.com"}))
    assert re.search(r'data-a="fix" data-u="https://wiki.example.com">https:// 붙이기<', card)


def test_all_texts_are_escaped(monkeypatch):
    monkeypatch.setattr(ui, "EXT_LINKS", [("team-admin", EVIL, "https://t.example/"), ("plug", EVIL, "https://p.example/")])
    card = mylinks_view.links_card("T" + EVIL, [_row(1, EVIL, "http://127.0.0.1:1/?" + EVIL)],
                                   note={"t": EVIL, "undo": (_row(2, EVIL), 0)})
    assert EVIL not in card and "<b>" not in card.replace("<b>폰에서도 열기", "").replace("<b>적은 주소", "")
    assert f"{EVIL}(팀 서버) · {EVIL}(플러그인)" in _text(card)
    undo = re.search(r'data-a="undo"[^>]* data-f="([^"]*)"', card).group(1)
    got = json.loads(htmllib.unescape(undo))
    assert json.loads(got["row"]) == _row(2, EVIL) and got["at"] == 0
    assert re.search(r'class="lk-note"[^>]*data-fresh-hold', card)        # 되돌리기가 서 있는 동안 스스로 다시 받지 않는다


def test_also_line_names_where_each_link_comes_from(monkeypatch):
    monkeypatch.setattr(mylinks_view.config, "SITE_LINKS", (("docs", "문서", "https://d.example/", ""),))
    monkeypatch.setattr(ui, "EXT_LINKS", [("my-00000001", "내 것", "https://m.example/"), ("docs", "문서", "https://d.example/"),
                                          ("team-admin", "팀 서버 관리", "https://t.example/"), ("esq", "포털", "https://p.example/")])
    monkeypatch.setattr(ui, "_MY_LINKS", (("my-00000001", "내 것", "https://m.example/"),))
    assert "함께 서는 것: 문서(사이트 설정) · 팀 서버 관리(팀 서버) · 포털(플러그인). 여기서는 못 고친다." in _text(
        mylinks_view.links_card("T", []))
    monkeypatch.setattr(ui, "EXT_LINKS", [])
    assert "함께 서는 것" not in mylinks_view.links_card("T", [])


def test_domain_off_says_so_first(monkeypatch):
    monkeypatch.setattr(ui, "_DOMAIN", "")
    card = mylinks_view.links_card("T", [_row(1, show=KEY)])
    assert "「도메인으로 열기」가 꺼져 있어 폰에서 안 열린다" in card and '<a href="#relay-card">켜러 가기</a>' in card
    assert "관제소 PC 에서만" in card                               # 거쳐 여는 링크도 지금은 이 PC 에서만이다


def test_menu_words_follow_the_menu_shape(monkeypatch):
    monkeypatch.setattr(ui, "folded", lambda: True)
    assert "메뉴의 「도구 모두」 안 「바로가기」에 이 차례로 선다" in mylinks_view.links_card("T", [_row(1)])
    monkeypatch.setattr(ui, "folded", lambda: False)
    assert "메뉴의 「바로가기」에 이 차례로 선다" in mylinks_view.links_card("T", [_row(1)])


@pytest.mark.parametrize("why, badge, text, again", [
    ("down", "도구 꺼짐", "지금 8181 에서 듣는 서버가 없다. 도구를 켜면 이 링크로 다시 열린다.", False),
    ("moved", "닫힘", "8181 을 다른 폴더의 프로그램이 쓰고 있어 닫았다. 지금 뜬 것이 이 도구가 맞으면 다시 잇는다.", True),
    ("gone", "닫힘", "이 링크의 포트 등록이 없어 닫았다. 도구를 띄운 뒤 다시 잇는다.", True),
    ("unsure", "닫힘", "포트 8181 의 프로그램이 답하지 않아 닫아 두었다. 도구가 답하는지 본 뒤 다시 잇는다.", True),
    ("console", "닫힘", "포트 8181 에서 관제소가 답해 닫았다. 도구의 주소가 맞는지 보고 고친다.", False),
    ("far", "닫힘", "이 주소가 지금은 이 PC 를 가리키지 않아 닫았다. 주소를 고친다.", False),
])
def test_closed_reasons(conn, ports, monkeypatch, why, badge, text, again):
    row = mylinks.add(conn, "도구", "http://127.0.0.1:8181/a", show=True)
    monkeypatch.setattr(showreg, "check_live_cached", lambda r: why)
    code, out = _do("look")
    got = out["rows"][row["id"]]
    assert code == 200 and _text(got["st"]).endswith(badge) and _text(got["why"].split("<button")[0]).endswith(text)
    assert ("다시 잇기" in got["why"]) is again
    assert got["here"] is True and got["loop"] is True
    # 한 번 안 상태는 다음에 그릴 때 바로 선다(묻지 않는다)
    li = _li(mylinks_view.links_card("T", [row]), row["id"])
    assert got["st"] in li and got["why"] in li
    # 주소나 열쇠가 바뀌면 옛 상태를 안 쓴다
    assert badge not in mylinks_view.links_card("T", [{**row, "url": "http://127.0.0.1:8181/b"}])


@pytest.mark.parametrize("port, josa", [("8182", "를"), ("8180", "을"), ("8185", "를"), ("8186", "을")])
def test_josa_follows_the_last_digit(port, josa):
    assert f"{port} {josa} 다른 폴더의" in _text(mylinks_view._why_html(_row(1, url=f"http://127.0.0.1:{port}/"), "moved"))


# ── 「켤 때 빠진 것」 카드 ────────────────────────────────────────────────────────────────────

def _skips(monkeypatch, rows, bad=()):
    monkeypatch.setattr(plugin_registry, "skipped_rows", lambda: list(rows))
    monkeypatch.setattr(ui, "SITE_LINK_BAD", list(bad))


def test_skipped_card_is_absent_when_nothing_to_say():
    assert mylinks_view.skipped_card("T") == ""


def test_skipped_card_rows(monkeypatch):
    _skips(monkeypatch, [("dbbench", "failed", "ModuleNotFoundError: " + EVIL), ("gitbench", "hung", "긴 글"), ("old", "again", "")],
           [(0, "", "", "links 는 [[links]] 표 목록이어야 한다"), (2, "위키" + EVIL, "wiki.example.com/" + EVIL, "wiki: URL 은"),
            (3, "문서 사본", "", "docs: id 가 이미 있다")])
    monkeypatch.setattr(plugin_registry, "REGISTER_LIMIT_SEC", 20)
    card = mylinks_view.skipped_card("T")
    assert card.startswith('<div class="card lkc sk" id="sec-skipped"') and EVIL not in card
    failed, hung, again, zero, wiki, docs = re.findall(r'<li class="sk-row.*?</li>', card, re.S)
    assert "플러그인 · 실패" in failed and EVIL in _text(failed) and "<button" not in failed
    assert "켜다가 20초 넘게 멈춰 있어 건너뛰었다. 플러그인 코드가 바뀌면 저절로 다시 켠다." in hung
    assert "다른 것을 고쳤으면" in hung and 'aria-label="gitbench 다시 켜기"' in hung
    assert "다시 켤 차례" in again and "또 멈추면 20초 뒤 한 번 더 빠진다" in again and "<button" not in again
    assert "0번째" not in card and "내 링크에 더하기" not in zero + docs
    assert "site.toml 링크 2번째 · 틀린 줄" in wiki and "wiki.example.com/" + EVIL in _text(wiki) and "내 링크에 더하기" in wiki
    f = json.loads(htmllib.unescape(re.search(r'data-a="take"[^>]* data-f="([^"]*)"', wiki).group(1)))
    assert f == {"name": "위키" + EVIL, "url": "wiki.example.com/" + EVIL}
    assert "<code>systemctl --user restart console</code>" in card and "에서 고친다" in card


def test_skipped_card_without_site_lines_has_no_file_line(monkeypatch):
    _skips(monkeypatch, [("gitbench", "hung", "")])
    assert "에서 고친다" not in mylinks_view.skipped_card("T")


# ── 설정 화면 ────────────────────────────────────────────────────────────────────────────────

def test_settings_page_places_both_cards(conn, monkeypatch, _no_wait):
    monkeypatch.setattr(showreg, "get", lambda *a: pytest.fail("그리면서 등록 표를 읽는다"))
    mylinks._write(conn, lambda rows: rows.extend([_row(1, show=KEY), _row(2, "이름 주소", "http://tower.lan:1/")]))
    page = settings_page.render_page("T")
    chips = re.findall(r'<a href="#([^"]+)" data-toc=', re.search(r'class="set-toc".*?</div>', page).group())
    assert chips[:2] == ["sec-menu", "sec-links"] and 'id="sec-skipped"' not in page
    assert page.index('id="sec-menu"') < page.index('id="sec-links"') < page.index('class="set-form"')
    assert ".lk-list{" in page and page.index(".lk-list{") < page.index('class="set"')
    _skips(monkeypatch, [("gitbench", "hung", "")])
    page = settings_page.render_page("T")
    chips = re.findall(r'<a href="#([^"]+)" data-toc=', re.search(r'class="set-toc".*?</div>', page).group())
    assert chips[:3] == ["sec-skipped", "sec-menu", "sec-links"]
    assert page.index('class="set-toc"') < page.index('id="sec-skipped"') < page.index('id="sec-menu"')


def test_read_failure_stays_in_its_own_card(monkeypatch):
    def boom(conn):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(mylinks, "load", boom)
    monkeypatch.setattr(plugin_registry, "skipped_rows", lambda: 1 / 0)
    page = settings_page.render_page("T")
    links = re.search(r'<div class="card lkc lk" id="sec-links".*?</p></div>', page, re.S).group()
    assert "내 링크를 못 읽었다: OperationalError" in links and 'data-a="reload"' in links and "<form" not in links
    assert "못 읽었다: ZeroDivisionError" in page and 'id="sec-skipped"' in page
    assert 'class="set-form"' in page and 'id="sec-keys"' in page


# ── 동작 ─────────────────────────────────────────────────────────────────────────────────────

def test_add_stores_and_answers_card_ext_focus(conn, ports):
    code, out = _do("add", name=" 위키 ", url="https://wiki.example.com/", via="1")
    assert code == 200 and set(out) == {"card", "ext", "focus", "say"}
    assert out["say"].startswith("「위키」 링크를 더했다")          # 명령 줄이 읽는 글 칸(`bin/mylink`)
    [row] = mylinks.load(conn)
    assert (row["name"], row["url"], row["show"]) == ("위키", "https://wiki.example.com/", "")     # 바깥 주소는 등록하지 않는다
    assert "「위키」 링크를 더했다" in out["card"] and 'class="lk-new"' in out["card"] and " open>" not in out["card"]
    assert out["focus"] == "#sec-links .lk-note"
    assert 'data-ext' in out["ext"] and ">위키</a>" in out["ext"]
    code, out = _do("add", name="녹화", url="http://127.0.0.1:8181/esq/", via="1")
    assert code == 200 and mylinks.load(conn)[1]["show"]
    code, out = _do("add", name="그대로", url="http://127.0.0.1:8182/", via="0")
    assert code == 200 and mylinks.load(conn)[2]["show"] == ""


def test_rejected_add_keeps_text_and_reasons(conn, ports):
    code, out = _do("add", name="", url="wiki.example.com:80/<b>", via="0")
    assert code == 400 and mylinks.load(conn) == []
    assert "이름을 적는다" in out["card"] and 'value="wiki.example.com:80/&lt;b&gt;"' in out["card"]
    assert "http:// 붙이기" in out["card"] and 'data-u="http://wiki.example.com:80/&lt;b&gt;"' in out["card"]
    assert re.search(r'value="0" checked', out["card"])
    assert out["focus"] == '#sec-links [data-form="new"] [aria-invalid]'
    assert set(out["errors"]) >= {"name", "url"} and "이름을 적는다" in out["errors"]["name"] and "say" not in out


def test_refused_port_says_what_to_do(conn, ports):
    ports["refuse"] = "8181 에서 듣는 서버가 없다"
    code, out = _do("add", name="도구", url="http://127.0.0.1:8181/", via="1")
    assert code == 400 and out["focus"] == '#sec-links [data-form="new"] .lk-wayf .lk-err'
    assert ("관제소를 거쳐 열 수 없다: 8181 에서 듣는 서버가 없다. 도구를 켜고 다시 누르거나, 「적은 주소 그대로 열기」로 바꿔 더한다."
            in _text(out["card"]))
    assert not re.search(r'lk-wayf"[^>]* hidden>', out["card"])
    with pytest.raises(showreg.Refused) as e:                                 # 포트 없는 주소 — 진짜 거절 글을 그대로 먹인다
        REAL_CHECK_PORT("http://localhost/")
    ports["refuse"] = str(e.value)
    out = _do("add", name="도구", url="http://localhost/", via="1")[1]
    assert "주소에 포트를 적어야 한다(http 는 :80, https 는 :443)" in _text(out["card"]) and "주소 꼴이 아니다" not in _text(out["card"])
    row = mylinks.add(conn, "도구", "http://127.0.0.1:8181/", show=False)
    ports["refuse"] = "내 계정의 프로세스가 아니다"
    code, out = _do("edit", id=row["id"], name="도구", url="http://127.0.0.1:8181/", via="1")
    assert code == 400 and "아니다. 「적은 주소 그대로 열기」로 바꿔 저장한다." in _text(_li(out["card"], row["id"]))
    code, out = _do("relink", id=row["id"])
    assert code == 400 and out["focus"] == f'#sec-links [data-form="{row["id"]}"] .lk-wayf .lk-err'


def test_limit_is_one_line_on_top(conn, ports, monkeypatch):
    monkeypatch.setattr(mylinks, "MAX", 1)
    mylinks.add(conn, "하나", "https://a.example/", show=False)
    code, out = _do("add", name="둘", url="https://b.example/", via="1")
    assert code == 400 and out["focus"] == "#sec-links .lk-note" and "링크는 1개까지 둔다" in out["card"]
    assert 'class="lk-note bad"' in out["card"] and 'value="https://b.example/"' in out["card"]


def test_edit_changes_the_row(conn, ports):
    row = mylinks.add(conn, "하나", "https://a.example/", show=False)
    code, out = _do("edit", id=row["id"], name="새 이름", url="http://127.0.0.1:8181/", via="1")
    [got] = mylinks.load(conn)
    assert code == 200 and got["id"] == row["id"] and got["name"] == "새 이름" and got["show"]
    assert "「새 이름」 링크를 고쳤다." in out["card"] and ">새 이름</a>" in out["ext"]


def _far(conn):
    """등록은 남았는데 주소가 이 PC 를 안 가리키는(`far`) 링크."""
    return mylinks.add(conn, "도구", "http://192.0.2.77:8181/", show=True)


def test_rename_of_a_far_link_keeps_its_registration(conn, ports):
    row = _far(conn)
    assert row["show"]
    code, out = _do("edit", id=row["id"], name="새 이름", url=row["url"], via="1")
    [got] = mylinks.load(conn)
    assert code == 200 and got["name"] == "새 이름" and got["show"] == row["show"]


def test_address_change_or_explicit_choice_drops_the_registration_of_a_far_link(conn, ports):
    row = _far(conn)
    code, _out = _do("edit", id=row["id"], name="도구", url="http://192.0.2.78:8181/", via="1")
    assert code == 200 and mylinks.load(conn)[0]["show"] == ""
    other = mylinks.add(conn, "둘", "http://192.0.2.79:8181/", show=True)
    code, _out = _do("edit", id=other["id"], name="둘", url=other["url"], via="0")
    assert code == 200 and mylinks.load(conn)[1]["show"] == ""


def test_edit_of_a_gone_link_moves_text_to_the_add_form(conn, ports):
    mylinks.add(conn, "남은 것", "https://a.example/", show=False)
    code, out = _do("edit", id="my-ffffffff", name="적던 것", url="https://b.example/", via="1")
    assert code == 400 and "이 링크가 없다" in out["card"] and _names(conn) == ["남은 것"]
    add = out["card"][out["card"].index('class="lk-d lk-add"'):]
    assert " open>" in add and 'value="적던 것"' in add


def test_remove_then_restore(conn, ports):
    rows = [mylinks.add(conn, n, f"https://{i}.example/", show=False) for i, n in enumerate(("하나", "둘", "셋"))]
    code, out = _do("remove", id=rows[1]["id"])
    assert code == 200 and _names(conn) == ["하나", "셋"] and "「둘」 링크를 지웠다. 메뉴에서도 빠졌다." in out["card"]
    f = json.loads(htmllib.unescape(re.search(r'data-a="undo"[^>]* data-f="([^"]*)"', out["card"]).group(1)))
    assert json.loads(f["row"]) == rows[1] and f["at"] == 1
    code, out = _do("restore", **f)
    assert code == 200 and mylinks.load(conn) == rows and "되돌렸다." in out["card"] and 'data-a="undo"' not in out["card"]
    code, out = _do("restore", **f)
    assert code == 400 and "이미 있다" in out["card"] and 'data-a="undo"' not in out["card"]
    assert _do("remove", id="my-ffffffff")[0] == 400


@pytest.mark.parametrize("row, at", [
    ("{", "0"), ("[]", "0"), ("null", "0"), ("[" * 100000, "0"), ('{"id": ["x"]}', "0"), ("", ""),
    (json.dumps(_row(1)), "x"), (json.dumps(_row(1)), ""), (json.dumps(_row(1)), "9" * 5000),
    (json.dumps(_row(1, url="javascript:alert(1)")), "0"), (json.dumps(_row(1, name="\ud800")), "0"),
])
def test_bad_restore_is_a_400(conn, row, at):
    code, out = _do("restore", row=row, at=at)
    assert code == 400 and "되돌릴 링크를 읽지 못했다" in out["card"] and mylinks.load(conn) == []
    json.dumps(out, ensure_ascii=False).encode("utf-8")


@pytest.mark.parametrize("at", ["-5", str(10 ** 30)])
def test_restore_clamps_the_place(conn, at):
    assert _do("restore", row=json.dumps(_row(1)), at=at)[0] == 200 and len(mylinks.load(conn)) == 1


def test_failed_restore_keeps_the_undo(conn, monkeypatch):
    mylinks.add(conn, "도구", "https://a.example/", show=False)        # 그사이 같은 이름을 더했다
    code, out = _do("restore", row=json.dumps(_row(1)), at="0")
    assert code == 400 and "같은 이름의 링크가 이미 있다" in out["card"] and 'data-a="undo"' in out["card"]


def test_move_keeps_the_row_open_and_focus(conn):
    rows = [mylinks.add(conn, n, f"https://{i}.example/", show=False) for i, n in enumerate(("하나", "둘", "셋"))]
    rid = rows[2]["id"]
    code, out = _do("move", id=rid, step="-1")
    assert code == 200 and _names(conn) == ["하나", "셋", "둘"] and " open>" in _li(out["card"], rid)
    assert out["focus"] == f'#sec-links li[data-id="{rid}"] [data-a="up"]'
    code, out = _do("move", id=rid, step="-1")
    assert out["focus"] == f'#sec-links li[data-id="{rid}"] [data-a="down"]'      # 맨 위라 「위로」가 잠겼다
    for bad in ("x", "", "2", "9" * 5000):
        assert _do("move", id=rid, step=bad)[0] == 400
    assert _do("move", id="my-ffffffff", step="1")[0] == 400 and _names(conn) == ["셋", "하나", "둘"]


def test_relink(conn, ports, monkeypatch):
    row = mylinks.add(conn, "도구", "http://127.0.0.1:8181/", show=True)
    monkeypatch.setattr(showreg, "check_live_cached", lambda r: "moved")
    _do("look")
    code, out = _do("relink", id=row["id"])
    assert code == 200 and "「도구」 링크를 다시 이었다." in out["card"] and "닫힘" not in out["card"]


def test_take_fills_the_add_form(conn):
    code, out = _do("take", name="위키", url="wiki.example.com/")
    assert code == 200 and mylinks.load(conn) == []
    assert 'value="위키"' in out["card"] and "붙이기" in out["card"]
    assert out["focus"] == '#sec-links [data-form="new"] input[name="url"]'
    mylinks.add(conn, "하나", "https://a.example/", show=False)
    add = _do("take", name="위키", url="https://w.example/")[1]["card"]
    assert " open>" in add[add.index('class="lk-d lk-add"'):]


def test_look_judges_one_address_and_reloads_the_card(conn, monkeypatch):
    assert _do("look", url="http://127.0.0.1:8181/") == (200, {"here": True, "loop": True})
    assert _do("look", url="https://192.0.2.77/") == (200, {"here": False, "loop": False})
    assert _do("look", url="") == (200, {"here": False, "loop": False})
    code, out = _do("look", card="1")
    assert code == 200 and out["focus"] == '#sec-links [data-form="new"] input[name="name"]'
    mylinks.add(conn, "하나", "https://a.example/", show=False)
    assert _do("look", card="1")[1]["focus"] == "#sec-links summary"


def test_look_reads_registrations_once_and_probes_in_workers(conn, ports, monkeypatch):
    """등록 읽기는 요청 스레드의 한 연결로 하고, 일꾼 스레드는 포트 묻기만 한다(링크마다 연결을 열지 않는다)."""
    import threading
    for n in range(4):
        mylinks.add(conn, f"도구{n}", f"http://127.0.0.1:818{n}/", show=True)
    opened, probed = [], []
    real = tracker.connect
    monkeypatch.setattr(tracker, "connect", lambda *a, **kw: (opened.append(threading.get_ident()), real(*a, **kw))[1])
    monkeypatch.setattr(showreg, "check_live_cached", lambda reg: probed.append(threading.get_ident()) or "")
    code, out = _do("look")
    assert code == 200 and len(out["rows"]) == 4
    assert opened == [threading.get_ident()]                 # 연결은 요청 스레드의 하나뿐
    assert len(probed) == 4 and threading.get_ident() not in probed


def test_look_keeps_an_unread_row_as_not_checked(conn, ports, monkeypatch):
    a = mylinks.add(conn, "하나", "http://127.0.0.1:8181/", show=True)
    b = mylinks.add(conn, "둘", "https://b.example/", show=False)
    real = showreg.get

    def get(c, key):
        if key == a["show"]:
            raise sqlite3.OperationalError("locked")
        return real(c, key)
    monkeypatch.setattr(showreg, "get", get)
    monkeypatch.setattr(mylinks, "here", lambda url: False)
    code, out = _do("look")
    assert code == 200 and set(out["rows"]) == {a["id"], b["id"]}
    got = out["rows"][a["id"]]
    assert got["unread"] is True and "확인 못 함" in got["st"] and "확인하지 못했다" in got["why"] and "data-a" not in got["why"]
    assert "unread" not in out["rows"][b["id"]] and a["id"] not in mylinks_view._SEEN
    monkeypatch.setattr(showreg, "check_live_cached", lambda reg: (_ for _ in ()).throw(OSError("x")))
    got = _do("look")[1]["rows"][a["id"]]                      # 포트 묻기가 터져도 열림으로 보이지 않는다
    assert got["unread"] is True and "확인 못 함" in got["st"]


def test_refusals_and_errors_are_alerts_and_successes_are_status(conn, ports):
    ok = _do("add", name="도구", url="https://a.example/", via="1")[1]["card"]
    assert 'class="lk-note" role="status"' in ok
    bad = _do("remove", id="my-ffffffff")[1]["card"]
    assert 'class="lk-note bad" role="alert"' in bad and 'role="status"' not in bad


def test_locked_db_keeps_the_typed_text(conn, ports, monkeypatch):
    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(mylinks, "_write", locked)
    code, out = _do("add", name="도구", url="https://a.example/", via="1")
    assert code == 503 and 'value="https://a.example/"' in out["card"] and "OperationalError" in out["card"]
    code, out = _do("restore", row=json.dumps(_row(1)), at="0")
    assert code == 503 and 'data-a="undo"' in out["card"]
    assert _do("move", id="my-00000001", step="1")[0] == 503 and _do("remove", id="my-00000001")[0] == 503
    monkeypatch.setattr(mylinks, "load", locked)
    code, out = _do("add", name="도구", url="https://a.example/", via="1")
    assert code == 503 and set(out) == {"error"} and "OperationalError" in out["error"]      # 카드도 못 그린다 — 스크립트가 지금 카드를 둔다


def test_release_turns_the_row_into_its_turn(tmp_path, monkeypatch):
    d = tmp_path / "plugins" / "hang"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))                        # 멈춘 기록의 자리
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", str(tmp_path / "plugins"))
    monkeypatch.setenv("WATCHDOG_PLUGINS", "hang")
    plugin_registry._hold("hang", str(d), plugin_registry.code_hash(str(d)), plugin_registry._held_path())
    assert "플러그인 · 멈춤" in mylinks_view.skipped_card("T")
    with monkeypatch.context() as m:
        m.setattr(plugin_registry, "release", lambda name: False)            # 기록 파일을 못 고쳤다
        code, out = _do("release", name="hang")
        assert code == 503 and "멈춘 기록을 못 지웠다" in out["card"] and out["focus"] == "#sec-skipped .lk-note"
    code, out = _do("release", name="hang")
    assert code == 200 and plugin_registry.held() == {} and "다시 켤 차례" in out["card"]
    assert out["focus"] == '#sec-skipped [data-p="hang"] .lk-st'
    assert _do("release", name="hang")[0] == 200                              # 두 번 눌러도 같은 답
    assert _do("release", name="nope")[0] == 400


def test_unexpected_exception_answers_500_json_and_logs(conn, ports, monkeypatch, capsys):
    def boom(*a, **kw):
        raise OSError("비밀 경로 /srv/x/secret")
    monkeypatch.setattr(mylinks, "add", boom)
    code, out = _do("add", name="도구", url="https://a.example/", via="1")
    assert code == 500 and set(out) == {"error"}
    assert "OSError" not in out["error"] and "secret" not in out["error"] and out["error"]
    err = capsys.readouterr().err
    assert "Traceback" in err and "OSError" in err and "secret" in err        # 자세한 것은 콘솔 로그로
    monkeypatch.setattr(mylinks_view, "_release", lambda form: (_ for _ in ()).throw(KeyError("k")))
    assert _do("release", name="x")[0] == 500


@pytest.mark.parametrize("exc", [KeyboardInterrupt, SystemExit])
def test_interrupts_are_not_swallowed(conn, monkeypatch, exc):
    monkeypatch.setattr(mylinks, "load", lambda c: (_ for _ in ()).throw(exc()))
    with pytest.raises(exc):
        _do("add", name="도구", url="https://a.example/", via="1")


def test_post_route_answers_500_json_when_handle_blows_up(monkeypatch):
    monkeypatch.setattr(mylinks_view, "handle", lambda action, form: (_ for _ in ()).throw(RuntimeError("비밀")))
    monkeypatch.setattr(console, "_read_token", lambda: "links-token")       # 토큰 파일이 없는 PC 에서도 같게(이슈 #20545)
    with LiveConsole() as lc:
        code, _loc, body = lc.post("/settings/links/add", {"name": "도구", "url": "https://a.example/"}, token=auth._shared_token())
    assert code == 500 and set(json.loads(body)) == {"error"} and "비밀" not in body


def test_unknown_action_is_404():
    assert _do("nope")[0] == 404


# ── 길 ───────────────────────────────────────────────────────────────────────────────────────

PATHS = [f"/settings/links/{a}" for a in ("add", "edit", "remove", "restore", "move", "relink", "look", "take")] + [
    "/settings/plugins/release"]


def test_every_route_needs_the_form_token(conn, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "links-token")       # 토큰 파일이 없는 PC 에서도 같게(이슈 #20545)
    with LiveConsole() as lc:
        for p in PATHS:
            for fields in ({}, {"token": "틀린 것"}):
                code, _loc, body = lc.post(p, {"name": "도구", "url": "https://a.example/", **fields})
                assert code == 403 and set(json.loads(body)) == {"error"}, p
        assert mylinks.load(conn) == []
        token = auth._shared_token()
        code, _loc, body = lc.post("/settings/links/add", {"name": "도구", "url": "https://a.example/", "via": "1"}, token=token)
        assert code == 200 and set(json.loads(body)) == {"card", "ext", "focus", "say"} and _names(conn) == ["도구"]
        code, _loc, body = lc.post("/settings/links/edit", {"id": mylinks.load(conn)[0]["id"], "name": "", "url": ""}, token=token)
        assert code == 400 and "이름을 적는다" in json.loads(body)["card"]        # 빈 칸도 값이다
        assert lc.post("/settings/links/nope", {}, token=token)[0] == 404


def test_every_posting_button_names_a_route(monkeypatch):
    """카드의 단추가 든 주소가 길 표에 있는 것뿐이다 — 스크립트는 이 주소로만 보낸다."""
    _skips(monkeypatch, [("gitbench", "hung", "")], [(2, "위키", "wiki.example.com", "까닭")])
    rows = [_row(1, show=KEY), _row(2, "둘")]
    mylinks_view._SEEN[rows[0]["id"]] = (rows[0]["url"], KEY, "moved", True, True, "")
    html = (mylinks_view.skipped_card("T") + mylinks_view.links_card("T", rows, note={"t": "지웠다", "undo": (_row(3), 0)})
            + mylinks_view.broken_card("T", OSError()))
    got = set(re.findall(r'(?:data-post|data-look|action)="([^"]+)"', html))
    assert got == set(PATHS)
    for a, f in re.findall(r'data-a="(\w+)" data-post="[^"]+" data-f="([^"]*)"', html):
        assert isinstance(json.loads(htmllib.unescape(f)), dict), a


def test_both_drawers_mark_the_links_section(monkeypatch):
    monkeypatch.setattr(ui, "EXT_LINKS", [("docs", "문서", "https://d.example/")])
    for fold in (False, True):
        if fold:
            ui.set_mine(("/issues",))
        assert ui.folded() is fold
        ext = ui.ext_html()
        assert ext.count("data-ext") == 2 and ext in ui.drawer("/issues") and ("tfold" in ext) is fold
    monkeypatch.setattr(ui, "EXT_LINKS", [])
    assert ui.ext_html() == "" and "data-ext" not in ui.drawer("/issues")
