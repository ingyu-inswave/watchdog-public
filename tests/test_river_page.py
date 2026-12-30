"""#20806 「최근 2주」 화면의 주소와 쪽(`river_page`·`console`) — `/river` 와 `/river/data`.

두 주를 뽑는 규칙은 `tests/test_issuegraph.py` 가 재고, 여기는 주소를 지나온 답(상태·꼴·인자·접두·표)만 본다. 제목은 지어낸 것만 쓴다."""
import datetime
import html
import json
import re
import urllib.parse
import urllib.request

import pytest

import around_page
import config
import console
import defaults
import helpers
import issuegraph
import migrate
import relayproto
import repos
import river_page
import scope
import tracker
import ui
from helpers import LiveConsole, RELAY_PREFIX, relay_request

NOW = datetime.datetime(2026, 6, 30, 12, 0, 0)          # 「오늘」 — 지금의 두 주는 06-16..06-30 이다
TODAY = NOW.date()
TICKET = {relayproto.H_TICKET: "0123456789abcdef" * 2}


def _ago(days):
    return (TODAY - datetime.timedelta(days=days)).isoformat()


@pytest.fixture(autouse=True)
def _still(monkeypatch):
    """시계를 세우고, 한 시험이 읽어 둔 그림을 다음 시험이 쓰지 않게 비운다."""
    monkeypatch.setattr(river_page, "clock", lambda: NOW)
    around_page.forget()
    yield
    around_page.forget()


@pytest.fixture()
def lc():
    with LiveConsole() as c:
        yield c


def _born(conn, title="두 주 시험", ago=1, **cols):
    iid = tracker.create(conn, title, size="S", tags=cols.pop("tags", ""))
    cols["created"] = f"{_ago(ago)}T09:00:00"
    conn.execute(f"UPDATE issue SET {', '.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), iid))
    conn.commit()
    return iid


def _data(lc, query=""):
    code, body = lc.get("/river/data" + query)
    return code, json.loads(body)


def _ids(got):
    return [n["id"] for n in got["nodes"]]


def _first(page):
    return json.loads(re.search(r'<script type="application/json" id="rv-first">(.*?)</script>', page, re.S)[1])


def _cfg(page):
    return json.loads(html.unescape(re.search(r'id="rv-root"[^>]* data-cfg="([^"]*)"', page)[1]))


# ── 답의 꼴(계획서 「응답 꼴」) ───────────────────────────────────────

def test_current_window_answers_the_shape_of_the_plan(conn, lc):
    window = _born(conn, "창", ago=40, tags="조수", src_session="")
    old = _born(conn, "두 주 앞", ago=20)
    mine = _born(conn, "이번 것", ago=2, parent_id=window)
    code, got = _data(lc)
    assert code == 200
    assert set(got) == {"ok", "at", "from", "to", "now", "prev", "next", "scope", "big", "cut", "main", "rooms", "days", "nodes"}
    assert got["ok"] is True and got["at"] == "2026-06-30T12:00:00"
    assert (got["from"], got["to"], got["now"]) == (_ago(14), _ago(0), True)
    assert (got["prev"], got["next"]) == (_ago(28), None)
    assert (got["scope"], got["big"], got["cut"]) == ("", 12, 0)
    assert (got["main"], got["rooms"]) == (window, [window])
    assert len(got["days"]) == 15 and got["days"][12] == [_ago(2), 1, 0, 1]
    assert _ids(got) == [mine, window] and old not in _ids(got)
    assert set(got["nodes"][0]) == {"id", "t", "s", "b", "d", "n", "hub", "end", "up", "all", "left", "kids", "items", "side", "room"}


def test_no_earlier_issue_means_no_previous_window(conn, lc):
    _born(conn, ago=2)
    _code, got = _data(lc)
    assert got["prev"] is None and got["next"] is None


@pytest.mark.parametrize("back, later", [
    (28, "now"),                    # 바로 앞 두 주(`지금의 첫날 - 14`)의 뒤는 지금의 두 주다
    (42, _ago(28)),                 # 그 앞의 뒤는 날짜다
])
def test_past_window_says_how_to_come_forward(conn, lc, back, later):
    held = _born(conn, ago=back)
    code, got = _data(lc, f"?from={_ago(back)}")
    assert code == 200 and (got["from"], got["to"], got["now"]) == (_ago(back), _ago(back - 13), False)
    assert got["next"] == later and got["prev"] is None
    assert len(got["days"]) == 14 and _ids(got) == [held]


@pytest.mark.parametrize("start", ["", "abc", "2026-13-01", "12", "2027-01-01", "9999-12-31"])
def test_unreadable_or_future_start_is_the_current_window(conn, lc, start):
    _born(conn, ago=2)
    code, got = _data(lc, "?from=" + start)
    assert code == 200 and got["now"] is True and got["from"] == _ago(14), start


def test_big_follows_the_setting(conn, lc):
    defaults.put(conn, "river.big_min", "5")
    _code, got = _data(lc)
    assert got["big"] == 5


def test_big_setting_offers_four_sizes_and_starts_at_twelve():
    s = defaults.spec("river.big_min")
    assert [v for v, _label in s.options] == ["5", "8", "12", "20"] and s.default == "12"


def test_more_than_the_cap_is_cut_and_said_so(conn, lc, monkeypatch):
    for _ in range(3):
        _born(conn, ago=2)
    monkeypatch.setattr(river_page, "MOST", 2)
    _code, got = _data(lc)
    assert len(got["nodes"]) == 2 and got["cut"] == 1 and got["days"][12] == [_ago(2), 0, 3, 3]


def test_the_cap_is_a_thousand():
    assert river_page.MOST == 1000


# ── 그 이슈가 난 두 주(`with=`) ──────────────────────────────────────

def test_with_answers_the_window_the_issue_was_born_in(conn, lc):
    held = _born(conn, ago=30)
    code, got = _data(lc, f"?with={held}")
    assert code == 200 and got["from"] == _ago(42) and held in _ids(got)


@pytest.mark.parametrize("what", ["999999", "abc", "", "-3", "1" * 40, "1" * 5000],
                         ids=["없는 번호", "글자", "빈 값", "음수", "긴 번호", "아주 긴 번호"])
def test_with_of_no_issue_is_404(conn, lc, what):
    _born(conn, ago=2)
    assert _data(lc, "?with=" + what) == (404, {"ok": False, "why": "없는 이슈"})


def test_with_of_a_chat_is_404_without_reading_again(conn, lc, monkeypatch):
    chat = _born(conn, ago=2, kind=tracker.CHAT_KIND)
    loads, real = [], issuegraph.load
    monkeypatch.setattr(issuegraph, "load", lambda c: loads.append(1) or real(c))
    assert _data(lc, f"?with={chat}") == (404, {"ok": False, "why": "없는 이슈"})
    assert _data(lc, f"?with={chat}")[0] == 404
    assert len(loads) == 1                                  # 읽어 둔 그림에 있는 번호는 다시 읽지 않는다


def test_with_of_a_sealed_old_number_answers_the_new_one(conn, lc):
    new, old = _born(conn, ago=30), _born(conn, ago=2)
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, '2026-01-01T00:00:00')", (old, new))
    conn.commit()
    code, got = _data(lc, f"?with={old}")
    assert code == 200 and got["from"] == _ago(42) and _ids(got) == [new]


def test_with_of_an_issue_born_after_the_graph_was_read(conn, lc):
    _born(conn, ago=2)
    assert _data(lc)[0] == 200                              # 여기서 읽은 그림이 3초 남는다
    late = _born(conn, ago=30)
    code, got = _data(lc, f"?with={late}")
    assert code == 200 and late in _ids(got)


# ── 찾기 ─────────────────────────────────────────────────────────────

def test_find_leaves_out_windows_and_chats(conn, lc):
    hit = _born(conn, "배포 문서 고치기", ago=200)          # 두 주 밖도 찾는다
    _born(conn, "배포 문서 창", tags="조수")
    _born(conn, "배포 문서 대화", kind=tracker.CHAT_KIND)
    q = urllib.parse.quote("배포 문서")
    assert _data(lc, f"?find={q}") == (200, {"ok": True, "hits": [[hit, "배포 문서 고치기", "open"]]})
    assert _data(lc, "?find=") == (200, {"ok": True, "hits": []})           # 빈 글도 찾기다 — 두 주를 내지 않는다


# ── 보는 저장소 ──────────────────────────────────────────────────────

@pytest.fixture()
def _edge(conn):
    """고를 수 있는 저장소 하나를 등록한다 — 모르는 키는 잠시 보기가 안 선다."""
    repos.add(conn, "edge", github="own/edge", base="main")


def test_a_chosen_repo_narrows_the_window_and_the_find(conn, lc, _edge):
    edge = _born(conn, "가르기 에지", ago=2, tags="repo:edge")
    _born(conn, "가르기 다른 것", ago=2, tags="repo:other")
    code, got = _data(lc, "?repo=edge")
    assert code == 200 and got["scope"] == config.merge_repo("edge")["label"]
    assert _ids(got) == [edge] and got["days"][12] == [_ago(2), 0, 1, 1]
    q = urllib.parse.quote("가르기")
    assert [h[0] for h in _data(lc, f"?repo=edge&find={q}")[1]["hits"]] == [edge]
    assert len(_data(lc, f"?find={q}")[1]["hits"]) == 2


def test_the_repo_kept_in_the_cookie_narrows_page_json_and_find(conn, lc, _edge):
    edge = _born(conn, "가르기 에지", ago=2, tags="repo:edge")
    _born(conn, "가르기 다른 것", ago=2, tags="repo:other")
    kept = {"Cookie": f"{scope.cookie_name()}=edge"}

    def body(path):
        code, _loc, text = lc.get_raw(path, kept)
        assert code == 200, path
        return text

    label = config.merge_repo("edge")["label"]
    page = body("/river")
    assert _first(page)["scope"] == label and _ids(_first(page)) == [edge]
    assert _cfg(page)["data"] == "/river/data" and "data-peek-band" not in page      # 기억한 범위는 쿠키가 싣고, 띠는 잠시 보기 것이다
    got = json.loads(body("/river/data"))
    assert got["scope"] == label and _ids(got) == [edge]
    assert [h[0] for h in json.loads(body("/river/data?find=" + urllib.parse.quote("가르기")))["hits"]] == [edge]


def test_a_peek_stands_the_band_with_its_way_back(conn, lc, _edge):
    _born(conn, ago=2, tags="repo:edge")
    _code, page = lc.get("/river?repo=edge")
    band = re.search(r'<div class="pkband"[^>]*data-peek-band[^>]*>.*?</div>', page, re.S)[0]
    assert f'{config.merge_repo("edge")["label"]} 일을 이 화면에서만' in re.sub(r"<[^>]*>", "", band)
    assert 'data-scope-to="edge"' in band and 'href="/river"' in band            # 바꾸기와 돌아가기
    assert "data-peek-band" not in lc.get("/river")[1]


def test_the_page_of_a_peek_keeps_it_in_the_addresses(conn, lc, _edge):
    _born(conn, ago=2, tags="repo:edge")
    _code, page = lc.get("/river?repo=edge")
    cfg = _cfg(page)
    assert cfg["data"] == "/river/data?repo=edge"
    assert _first(page)["scope"] == config.merge_repo("edge")["label"]


# ── 쪽 ───────────────────────────────────────────────────────────────

def test_page_carries_the_first_window_and_the_addresses(conn, lc):
    me = _born(conn, "</script><b>가운데</b> <!--<script>", ago=2)
    code, page = lc.get("/river")
    assert code == 200
    first = _first(page)
    assert first["ok"] is True and _ids(first) == [me]
    assert first["nodes"][0]["t"] == "</script><b>가운데</b> <!--<script>"
    assert "<" not in re.search(r'id="rv-first">(.*?)</script>', page, re.S)[1]
    assert _cfg(page) == {"data": "/river/data", "issue": "/issues/{id}", "around": "/issues/{id}/around", "words": tracker.STATE_LABEL}
    assert re.search(r"<title>[^<]*· 이슈</title>", page) and "최근 2주를 읽는 중" in page
    assert re.search(r'aria-selected="true" href="/river" data-river-tab>최근 2주</a>', page)


def test_page_takes_the_start_from_the_address(conn, lc):
    held = _born(conn, ago=30)
    _code, page = lc.get(f"/river?from={_ago(42)}")
    assert _first(page)["from"] == _ago(42) and _ids(_first(page)) == [held]


def test_the_phone_shell_calls_this_screen_by_its_tab_name(conn, lc):
    """껍데기의 머리와, 여기서 연 이슈의 뒤로 단추가 읽는 이름이다. 제목대로 「이슈」면 목록으로 가는 단추와 못 가린다."""
    assert 'data-stage-name="최근 2주"' in lc.get("/river")[1]
    _code, slot = lc.get("/river?wdstage=1")
    assert 'data-stage-name="최근 2주"' in slot and 'data-stage-title="최근 2주"' in slot


def test_page_has_the_two_screen_actions_and_their_targets(conn, lc):
    _code, page = lc.get("/river")
    mount = page[page.index('id="rv-root"'):page.index('id="rv-first"')]
    assert re.findall(r'data-pact="(rv-[a-z]+)"><span[^>]*>[a-z_]+</span>([^<]+)<', mount) == [("rv-find", "이슈 찾기"), ("rv-fit", "전체 보기")]
    for target in ("rv-find", "rv-fit"):                        # 폰 ＋ 메뉴의 「이 화면」
        assert f'data-fab-pact="{target}"' in page, target


def test_page_loads_the_tab_row_fit_and_the_shared_base(conn, lc):
    _code, page = lc.get("/river")
    assert ui.TABROW_JS in page
    assert ui.GRAPHKIT_CSS_URL.split("?")[0] in page and ui.GRAPHKIT_JS_URL.split("?")[0] in page
    scripts = [page.index(url.split("?")[0]) for url in (ui.GRAPHKIT_JS_URL, ui.RIVER_LAYOUT_JS_URL, ui.RIVER_JS_URL)]
    assert scripts == sorted(scripts) and ui.RIVER_CSS_URL.split("?")[0] in page      # 화면은 바탕과 셈 뒤에 싣는다


def test_page_stands_without_the_tracker(conn, lc, monkeypatch, capsys):
    def broken(_conn):
        raise OSError("디스크")

    monkeypatch.setattr(issuegraph, "load", broken)
    code, page = lc.get("/river")
    assert code == 200 and _first(page) is None
    assert "디스크" in capsys.readouterr().err


def test_json_when_the_tracker_cannot_be_read(conn, lc, monkeypatch, capsys):
    def broken(_conn):
        raise OSError("디스크")

    monkeypatch.setattr(issuegraph, "load", broken)
    for query in ("", "?find=x", "?with=1", f"?from={_ago(28)}"):
        assert _data(lc, query) == (500, {"ok": False, "why": "최근 2주를 못 읽었다"}), query
    assert "디스크" in capsys.readouterr().err


def test_json_is_not_stored_and_leaves_no_audit_line(conn, tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    with LiveConsole() as c:
        with urllib.request.urlopen(c.base + "/river/data", timeout=10) as r:
            assert r.status == 200 and r.headers["Cache-Control"] == "no-store"
            assert r.headers["Content-Type"] == "application/json; charset=utf-8"
        c.get("/river")
        helpers.log_lines(str(log), 1)
    assert "/river/data" not in log.read_text() and "/river" in log.read_text()


# ── 접두·표 ──────────────────────────────────────────────────────────

def test_every_address_follows_the_base_path(conn, relay_srv):
    status, _h, body = relay_request(relay_srv, "GET", "/river")
    cfg = _cfg(body.decode())
    assert status == 200
    for key in ("data", "issue", "around"):
        assert cfg[key].startswith(RELAY_PREFIX + "/"), (key, cfg[key])


def test_one_screen_ticket_gets_no_titles(conn, relay_srv):
    _born(conn, "표로는 못 보는 제목", ago=2)
    for path in ("/river", "/river/data", "/river/data?find=%EC%A0%9C%EB%AA%A9"):
        status, _h, body = relay_request(relay_srv, "GET", path, TICKET, origin="https://relay.example")
        assert status == 404 and "표로는" not in body.decode(), path
    assert config.request_ticket() == ""
