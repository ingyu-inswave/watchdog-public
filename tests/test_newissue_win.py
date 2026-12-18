"""새 이슈 창(이슈 #20485 판 2 3-1) 작업 1 — 설정 셋, 조각 주소 `GET /issues/new?frag=1`, 보던 화면 줄.

설계서 `specs/2026-12-18-newissue-popup-design.md` 6·12·15절, 계획 작업 1."""
import pytest

import console
import defaults
import newissue
import people
import tracker
from helpers import LiveConsole

from test_newissue_2344 import DECL, _json, judged, no_launch, token  # noqa: F401 — 픽스처를 다시 쓴다


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _frag(**kw):
    return newissue.frag("TOK", {k: [v] for k, v in kw.items()})


# ── 설정 셋 ────────────────────────────────────────────────────────────────

def test_설정_셋은_화면_동작_카드의_사람_값이다():
    want = {"newissue.primary": ("select", "save"), "newissue.after_launch": ("select", "stay"), "newissue.where": ("bool", "1")}
    for key, (kind, dflt) in want.items():
        s = defaults.spec(key)
        assert (s.group, s.kind, s.default, s.scope) == ("ui", kind, dflt, "person"), key
        assert key in people.PERSON_KEYS
    assert [o for o, _ in defaults.spec("newissue.primary").options] == ["save", "launch"]
    assert [o for o, _ in defaults.spec("newissue.after_launch").options] == ["stay", "talk"]


def test_설정_화면에_세_라벨이_선다():
    import settings_page
    html = settings_page.render_page("T")
    for lb in ("새 이슈 창 — 채운 단추", "새 이슈 창 — 세션을 띄운 뒤", "새 이슈 창 — 보던 화면 함께 적기"):
        assert lb in html, lb


# ── 조각 ───────────────────────────────────────────────────────────────────

def test_조각은_창_표지와_담기만_채운_단추를_싣고_머리와_가림막이_없다():
    code, html = _frag(back="/merge")
    assert code == 200
    assert "data-ni-win" in html and 'data-ni-primary="save"' in html and 'data-ni-after="stay"' in html
    assert "ni-scrim" not in html and 'class="ni-h"' not in html
    bt = html[html.index("data-ni-bt>"):]
    i_go, i_save = bt.index('data-ni-act="launch"'), bt.index('data-ni-act="save"')
    assert i_go < i_save                                           # 채운 것(담기만)이 끝이다
    save = bt[bt.rindex("<button", 0, i_save):bt.index("</button>", i_save)]
    assert "pri" in save and 'aria-keyshortcuts="Control+Enter"' in save
    go = bt[bt.rindex("<button", 0, i_go):bt.index("</button>", i_go)]
    assert " pri" not in go and "play_circle" in go and "play_arrow" not in go
    assert "띄워도 이 화면에 머문다" in html and 'href="/settings#sec-g-launch"' in html and "data-ni-set" in html
    assert '<span class="ni-fh"> — 다듬어 담기 · 클로드에게 맡기고 담기</span>' in html


def test_보던_화면_줄은_이슈_목록과_채운_조각에_없다(monkeypatch):
    assert "data-ni-where" in _frag(back="/merge")[1]
    assert 'name="where_path"' in _frag(back="/merge")[1] and 'name="where_title"' in _frag(back="/merge")[1]
    assert "data-ni-where checked" in _frag(back="/merge")[1]                 # 공장값 켬
    for b in ("/issues", "/issues?view=made", "/issues?view=list#new"):
        assert "data-ni-where" not in _frag(back=b)[1], b
    import repos_page
    monkeypatch.setattr(repos_page, "judged", lambda: ([judged("aa", DECL)], {}))
    code, html = _frag(back="/repos", new="aa", **{"for": "decl"})
    assert code == 200 and "data-ni-where" not in html and "data-ni-preset" in html and "data-ni-win" in html


def test_모르는_채울_이름은_404_다(monkeypatch):
    import repos_page
    monkeypatch.setattr(repos_page, "judged", lambda: ([judged("aa", DECL)], {}))
    code, html = _frag(back="/repos", new="zz")
    assert code == 404 and newissue.FRAG_MISSING in html


def test_설정이_담고_세션_시작이면_그것이_채운_단추다(conn):
    tracker.setting_set(conn, "newissue.primary", "launch")
    tracker.setting_set(conn, "newissue.where", "0")
    tracker.setting_set(conn, "newissue.after_launch", "talk")
    _c, html = _frag(back="/merge")
    assert 'data-ni-primary="launch"' in html and 'data-ni-after="talk"' in html
    bt = html[html.index("data-ni-bt>"):]
    i_go, i_save = bt.index('data-ni-act="launch"'), bt.index('data-ni-act="save"')
    assert i_save < i_go
    go = bt[bt.rindex("<button", 0, i_go):bt.index("</button>", i_go)]
    assert "pri" in go and 'aria-keyshortcuts="Control+Enter"' in go
    assert "data-ni-where>" in html and "data-ni-where checked" not in html
    assert "뜨면 대화 면으로 간다" in html


def test_창_조각이_아니면_종전_폼_그대로다():
    """`win` 이 거짓인 쪽 폼은 바이트가 그대로다 — 지문 시험은 `test_newissue_2344.test_안_채운_판은_종전과_바이트까지_같다`."""
    html = newissue.sheet("TOK", "/issues", defaults.factory("launch"))
    assert "data-ni-win" not in html and "ni-where" not in html and "ni-set" not in html and "play_arrow" in html


# ── 보던 화면 한 줄 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("path,title,want", [
    ("/merge", "머지 큐", "보던 화면: 머지 큐 — /merge"),
    ("/merge?x=1", "", "보던 화면: /merge?x=1 — /merge?x=1"),
    ("merge", "머지 큐", ""),
    ("http://x/merge", "머지 큐", ""),
    ("/" + "a" * 300, "t", ""),
    ("/" + "a" * 299, "t", "보던 화면: t — /" + "a" * 299),
    ("/merge\n/x", "t", ""),
    ("/merge", "t\nx", ""),
    ("/merge", "가" * 121, ""),
    ("/merge", "가" * 120, "보던 화면: " + "가" * 120 + " — /merge"),
])
def test_where_line(path, title, want):
    assert newissue.where_line(path, title) == want


def test_보던_화면_칸을_실으면_본문_끝에_한_줄이_붙는다(token, conn, no_launch):  # noqa: F811
    with LiveConsole() as c:
        _st, r = _json(c, "/issues/new", [("text", "새 이슈 창 시험\n본문"), ("where_path", "/merge"), ("where_title", "머지 큐")])
        _st, r2 = _json(c, "/issues/new", [("text", "새 이슈 창 시험 둘")])
        _st, r3 = _json(c, "/issues/new", [("text", "새 이슈 창 시험 셋"), ("where_path", "merge"), ("where_title", "머지 큐")])
    assert tracker.get(conn, r["issue"])["body"] == "본문\n\n보던 화면: 머지 큐 — /merge"
    assert tracker.get(conn, r2["issue"])["body"] == ""
    assert tracker.get(conn, r3["issue"])["body"] == ""                 # 꼴이 틀리면 줄만 안 붙이고 담는다


# ── 주소 ───────────────────────────────────────────────────────────────────

def test_라우트_행이_조각_주소를_고른다():
    route = console.GET_ROUTES.resolve("GET", "/issues/new")
    assert route is not None and route.handler == "_get_issue_new"


def test_조각_주소는_no_store_이고_표지_없으면_이슈_화면으로_간다(token):  # noqa: F811
    with LiveConsole() as c:
        st, h, body = c.request("GET", "/issues/new?frag=1&back=/merge")
        st2, h2, _b = c.request("GET", "/issues/new")
    assert st == 200 and "data-ni-win" in body and h.get("cache-control") == "no-store"
    assert st2 == 302 and h2["location"].endswith("/issues#new")
