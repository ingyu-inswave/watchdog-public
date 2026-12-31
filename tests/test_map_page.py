"""#20806 판 3 「전체 지도」의 주소와 쪽(`map_page`·`console`) — `/map` 과 `/map/data`, 그리고 「지금 셈하기」가 지나는 길.

자리를 셈하는 규칙은 `tests/test_issuemap*.py` 가 재고, 여기는 주소를 지나온 답(상태·꼴·인자·접두·표)만 본다. 진짜 SQLite 와 진짜 `settle` 로
행을 적는다. 제목은 지어낸 것만 쓴다."""
import datetime
import html
import json
import pathlib
import re
import urllib.parse
import urllib.request

import pytest

import around_page
import auth
import batch
import config
import console
import helpers
import issuegraph
import issuemap
import issuemap_job
import map_page
import relayproto
import repos
import scope
import tracker
import ui
from helpers import LiveConsole, RELAY_PREFIX, relay_request

NOW = datetime.datetime(2026, 6, 30, 12, 0, 0)
TICKET = {relayproto.H_TICKET: "0123456789abcdef" * 2}


@pytest.fixture(autouse=True)
def _still(monkeypatch):
    """시계를 세우고, 한 시험이 읽어 둔 그림을 다음 시험이 쓰지 않게 비운다."""
    monkeypatch.setattr(map_page, "clock", lambda: NOW)
    monkeypatch.setattr(issuemap_job, "clock", lambda: NOW)
    around_page.forget()
    yield
    around_page.forget()


@pytest.fixture()
def lc():
    with LiveConsole() as c:
        yield c


def _ago(days):
    return (NOW - datetime.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def _issue(conn, title, *, ago=10, state="done", tags="", parent=None, body=""):
    iid = tracker.create(conn, title, size="S", tags=tags, parent_id=parent, body=body)
    done_at = _ago(ago - 1) if state == "done" else None
    conn.execute("UPDATE issue SET created=?, state=?, done_at=? WHERE id=?", (_ago(ago), state, done_at, iid))
    conn.commit()
    return iid


def _star(conn, word, count, *, tags="", ago=10):
    """첫 이슈 밑에 모두 달린 별 꼴 덩이 — 나누기가 한 곳으로 둔다. 다섯 번째마다 안 끝난 것(열림·진행·보류를 돌아가며)이다."""
    ids = []
    for n in range(count):
        state = ("open", "doing", "hold")[n // 5 % 3] if n % 5 == 4 else "done"
        ids.append(_issue(conn, f"{word} {word}{n % 4} 손보기 {n}", ago=ago, state=state, tags=tags, parent=ids[0] if n else None))
    return ids


def _world(conn):
    """큰 곳 둘(16·13), 작은 덩이(3), 이음 없는 남은 것과 끝난 것, 큰 창과 거기서 난 이슈."""
    big = _star(conn, "게이트", 16)
    other = _star(conn, "달력", 13)
    small = _star(conn, "우편", 5)
    lone = _issue(conn, "홀로 남은 일", state="open")
    alone = _issue(conn, "홀로 끝난 일")
    window = _issue(conn, "조수 창", state="open", tags="조수")
    born = _issue(conn, "창에서 난 일", state="doing", parent=window)
    said = _issue(conn, "창을 부른 일", state="open", body=f"#{window} 에서 본 것")
    return {"big": big, "other": other, "small": small, "lone": lone, "alone": alone, "window": window, "born": born, "said": said}


def _lay(conn, day="2026-06-30", least=12):
    g = issuegraph.load(conn)
    body = issuemap.settle(g, None, least)
    issuemap_job.write_day(conn, day, body, issuemap.words(g, body))
    around_page.forget()
    return body


def _rows_of(got):
    return {row[0]: row for row in got["n"]}


def _data(lc, query=""):
    code, body = lc.get("/map/data" + query)
    return code, json.loads(body)


def _pairs(flat, got):
    return [(got["n"][a][0], got["n"][b][0]) for a, b in zip(flat[::2], flat[1::2])]


def _open_by_sql(conn, tag=""):
    """큰 창이 아닌 안 끝난 이슈의 수 — 코드의 판정을 거치지 않고 센다."""
    return conn.execute("SELECT COUNT(*) FROM issue_live WHERE state<>'done' AND tags NOT LIKE '%조수%' AND tags LIKE ?",
                        (f"%{tag}%",)).fetchone()[0]


# ── 답의 꼴(계획서 「응답 꼴」) ───────────────────────────────────────

def test_the_answer_has_the_shape_of_the_plan(conn, lc):
    ids = _world(conn)
    body = _lay(conn)
    code, got = _data(lc)
    assert code == 200
    assert set(got) == {"ok", "at", "made", "scope", "day0", "size", "lone", "n", "e", "m", "p", "t"}
    assert got["ok"] is True and got["at"] == "2026-06-30T12:00:00" and got["made"] == "2026-06-30T12:00:00"
    assert (got["scope"], got["day0"], got["size"]) == ("", "2026-06-20", body["size"])
    assert got["lone"] == [round(v) for v in issuemap.corner(body)]
    rows = _rows_of(got)
    assert [row[0] for row in got["n"]] == sorted(rows)
    first = rows[ids["big"][0]]
    assert first[4] == 15 and first[5] == 0                          # 이웃 수, 상태(완료)
    assert first[6] == 0.5 and first[7] == 1.5                       # day0 자정부터의 날 수
    open_one = rows[ids["big"][4]]
    assert open_one[5] == 1 and open_one[7] is None
    assert {rows[ids["big"][9]][5], rows[ids["big"][14]][5]} == {2, 3}
    assert rows[ids["lone"]][3] == 0 and rows[ids["alone"]][3] == -1
    assert rows[ids["small"][4]][3] == 0 and rows[ids["small"][0]][3] == -1


def test_places_carry_the_name_and_the_size(conn, lc):
    ids = _world(conn)
    _lay(conn)
    code, got = _data(lc)
    rows = _rows_of(got)
    big, other = rows[ids["big"][0]][3], rows[ids["other"][0]][3]
    assert [(c, n) for c, _name, n in got["p"]] == [(big, 16), (other, 13)]
    assert all(" · " in name for _c, name, _n in got["p"])           # AI 이름이 없으면 낱말 이름
    assert issuemap_job.write_names(conn, {str(big): "게이트 손보기"}, "2026-06-30") == 1
    assert [name for c, name, _n in _data(lc)[1]["p"] if c == big] == ["게이트 손보기"]


@pytest.mark.parametrize("tag", ["", "repo:edge"])
def test_open_issues_over_places_and_loose_add_up_to_an_sql_count(conn, lc, tag):
    repos.add(conn, "edge", github="own/edge", base="main")
    _world(conn)
    _star(conn, "저장소", 14, tags="repo:edge")
    _issue(conn, "저장소의 홀로", state="open", tags="repo:edge")
    _lay(conn)
    code, got = _data(lc, "?repo=edge" if tag else "")
    named = {c for c, _name, _n in got["p"]}
    open_rows = [row for row in got["n"] if row[5]]
    assert all(row[3] in named or row[3] == 0 for row in open_rows)
    by_place = sum(sum(row[3] == c for row in open_rows) for c in named | {0})
    assert by_place == len(open_rows) == _open_by_sql(conn, tag) > 0


def test_an_issue_born_after_the_batch_gets_a_seat(conn, lc):
    ids = _world(conn)
    _lay(conn)
    child = _issue(conn, "배치 뒤에 난 것", ago=0, state="open", parent=ids["big"][0])
    single = _issue(conn, "배치 뒤의 홀로", ago=0, state="open")
    code, got = _data(lc)
    rows = _rows_of(got)
    assert rows[child][3] == rows[ids["big"][0]][3] and rows[single][3] == 0
    assert len({(row[1], row[2]) for row in got["n"]}) == len(got["n"])


def test_an_issue_closed_after_the_batch_changes_its_state_only(conn, lc):
    ids = _world(conn)
    _lay(conn)
    before = _rows_of(_data(lc)[1])[ids["big"][4]]
    conn.execute("UPDATE issue SET state='done', done_at=? WHERE id=?", (_ago(0), ids["big"][4]))
    conn.commit()
    around_page.forget()
    after = _rows_of(_data(lc)[1])[ids["big"][4]]
    assert after[:5] == before[:5] and (before[5], after[5]) == (1, 0) and after[7] is not None


def test_each_pair_stands_once_and_the_two_kinds_do_not_overlap(conn, lc):
    ids = _world(conn)
    a, b = ids["big"][1], ids["big"][2]
    conn.execute("UPDATE issue SET body=? WHERE id=?", (f"#{a} 과 함께", b))                    # 형제 둘의 언급
    conn.execute("UPDATE issue SET body=? WHERE id=?", (f"#{ids['big'][0]} 의 것", a))           # 부모를 또 부른다
    conn.commit()
    _lay(conn)
    code, got = _data(lc)
    firm, called = _pairs(got["e"], got), _pairs(got["m"], got)
    every = [frozenset(pair) for pair in firm + called]
    assert len(every) == len(set(every)) and all(len(pair) == 2 for pair in every)
    assert all(0 <= k < len(got["n"]) for k in got["e"] + got["m"]) and len(got["e"]) % 2 == len(got["m"]) % 2 == 0
    assert (a, b) in called and (ids["big"][0], a) in firm


def test_no_big_window_anywhere(conn, lc):
    ids = _world(conn)
    _lay(conn)
    window = ids["window"]
    code, got = _data(lc)
    assert window not in _rows_of(got) and str(window) not in got["t"]
    assert all(window not in pair for pair in _pairs(got["e"], got) + _pairs(got["m"], got))
    assert _rows_of(got)[ids["born"]][4] == 0                                                 # 큰 창은 이웃으로도 세지 않는다
    card = _data(lc, f"?i={ids['born']}")[1]
    assert card["near"] == []
    hub = _data(lc, f"?i={window}")[1]
    assert hub["node"]["id"] == window and hub["node"]["hub"] == 1
    assert hub["near"] == [[ids["born"], "창에서 난 일", "doing", 1], [ids["said"], "창을 부른 일", "open", 0]]


def test_one_issue_answers_the_dot_and_its_neighbours_with_titles(conn, lc):
    ids = _world(conn)
    first, second = ids["big"][0], ids["big"][1]
    code, got = _data(lc, f"?i={second}")                                                     # 행이 없어도 카드는 선다
    assert code == 200 and set(got) == {"ok", "node", "near"}
    assert got["node"] == issuegraph.node(issuegraph.load(conn), second)
    assert got["near"] == [[first, "게이트 게이트0 손보기 0", "done", 1]]


@pytest.mark.parametrize("query", ["?i=999999", "?i=abc", "?i=-1", "?i=" + "9" * 40, "?i=", "?titles=999999", "?titles=abc", "?titles="])
def test_an_unknown_issue_or_place_is_404(conn, lc, query):
    _world(conn)
    _lay(conn)
    assert _data(lc, query) == (404, {"ok": False, "why": "없는 이슈"}), query


def test_titles_come_for_open_issues_and_big_dots_only(conn, lc):
    ids = _world(conn)
    _lay(conn)
    code, got = _data(lc)
    rows = _rows_of(got)
    want = {str(i) for i, row in rows.items() if row[5] or row[4] >= 14}
    assert set(got["t"]) == want and str(ids["big"][0]) in want and str(ids["other"][0]) not in want     # 이웃 15 와 12
    assert got["t"][str(ids["lone"])] == "홀로 남은 일"


def test_titles_of_a_place_and_of_what_lies_outside(conn, lc):
    ids = _world(conn)
    _lay(conn)
    rows = _rows_of(_data(lc)[1])
    place = rows[ids["other"][0]][3]
    code, got = _data(lc, f"?titles={place}")
    assert code == 200 and set(got) == {"ok", "t"} and set(got["t"]) == {str(i) for i in ids["other"]}
    outside = _data(lc, "?titles=-1")[1]["t"]
    assert set(outside) == {str(i) for i, row in rows.items() if row[3] == -1} and str(ids["alone"]) in outside
    assert all(rows[int(i)][5] == 0 for i in outside)


def test_without_a_row_the_answer_points_at_the_run_of_the_batch(conn, lc):
    _world(conn)
    batch.ensure_catalog_jobs(conn)
    job = tracker.batch_job_by_key(conn, "map-layout")
    assert _data(lc) == (200, {"ok": True, "made": None, "run": f"/batch/{job['id']}/run"})
    assert _data(lc, "?titles=-1")[0] == 404
    tracker.batch_job_delete(conn, job["id"])
    assert _data(lc) == (200, {"ok": True, "made": None, "run": None})


def test_before_the_first_tick_the_job_row_is_made_like_the_batch_screen_does(conn, lc):
    """배포 직후나 새 설치에는 잡 행이 아직 없다. 사람이 지운 것처럼 말하지 않고 행을 세운다. 사람이 지운 뒤에는 안 돌아온다."""
    _world(conn)
    assert tracker.batch_job_by_key(conn, "map-layout") is None
    got = _data(lc)
    job = tracker.batch_job_by_key(conn, "map-layout")
    assert job and got == (200, {"ok": True, "made": None, "run": f"/batch/{job['id']}/run"})
    tracker.batch_job_delete(conn, job["id"])
    assert _data(lc) == (200, {"ok": True, "made": None, "run": None})
    assert tracker.batch_job_by_key(conn, "map-layout") is None


def test_a_failure_while_making_the_job_row_does_not_break_the_answer(conn, lc, monkeypatch, capsys):
    _world(conn)

    def broken(*_a, **_k):
        raise RuntimeError("잠겼다")

    monkeypatch.setattr(batch, "ensure_catalog_jobs", broken)
    assert _data(lc) == (200, {"ok": True, "made": None, "run": None})
    assert "잠겼다" in capsys.readouterr().err


def test_a_row_of_another_version_is_no_row(conn, lc):
    _world(conn)
    body = _lay(conn)
    conn.execute("UPDATE map_day SET body=?", (json.dumps({**body, "v": 0}),))
    conn.commit()
    assert _data(lc)[1]["made"] is None


def test_a_scope_without_issues_is_an_empty_map(conn, lc):
    repos.add(conn, "edge", github="own/edge", base="main")
    _world(conn)
    _lay(conn)
    code, got = _data(lc, "?repo=edge")
    assert code == 200 and got["made"] and got["scope"] == config.merge_repo("edge")["label"]
    assert (got["n"], got["e"], got["m"], got["p"], got["t"], got["day0"]) == ([], [], [], [], {}, "2026-06-30")


def test_a_chosen_repo_keeps_the_seats_and_the_sizes(conn, lc):
    repos.add(conn, "edge", github="own/edge", base="main")
    ids = _world(conn)
    conn.execute("UPDATE issue SET tags='repo:edge' WHERE id=?", (ids["big"][3],))
    conn.commit()
    _lay(conn)
    everything, narrowed = _data(lc)[1], _data(lc, "?repo=edge")[1]
    assert [row[0] for row in narrowed["n"]] == [ids["big"][3]]
    assert _rows_of(narrowed)[ids["big"][3]][1:4] == _rows_of(everything)[ids["big"][3]][1:4]
    assert [(c, n) for c, _name, n in narrowed["p"]] == [(c, n) for c, _name, n in everything["p"] if n == 16]


def test_find_covers_the_repo_and_the_big_windows(conn, lc):
    repos.add(conn, "edge", github="own/edge", base="main")
    inside = _issue(conn, "찾을 것 안", tags="repo:edge")
    _issue(conn, "찾을 것 밖")
    window = _issue(conn, "찾을 것 창", tags="조수")
    q = urllib.parse.quote("찾을 것")
    assert {hit[0] for hit in _data(lc, f"?repo=edge&find={q}")[1]["hits"]} == {inside, window}
    assert len(_data(lc, f"?find={q}")[1]["hits"]) == 3
    assert _data(lc, "?find=")[1] == {"ok": True, "hits": []}


def test_json_when_the_tracker_cannot_be_read(conn, lc, monkeypatch, capsys):
    _world(conn)
    _lay(conn)

    def broken(_conn):
        raise OSError("디스크")

    monkeypatch.setattr(issuegraph, "load", broken)
    around_page.forget()
    for query in ("", "?find=x", "?i=1", "?titles=-1"):
        assert _data(lc, query) == (500, {"ok": False, "why": "전체 지도를 못 읽었다"}), query
    assert "디스크" in capsys.readouterr().err


def test_json_is_not_stored_and_leaves_no_audit_line(conn, tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    with LiveConsole() as c:
        with urllib.request.urlopen(c.base + "/map/data", timeout=10) as r:
            assert r.status == 200 and r.headers["Cache-Control"] == "no-store"
            assert r.headers["Content-Type"] == "application/json; charset=utf-8"
        c.get("/map")
        helpers.log_lines(str(log), 1)
    assert "/map/data" not in log.read_text() and "/map" in log.read_text()


# ── 쪽 ───────────────────────────────────────────────────────────────

def _first(page):
    return json.loads(re.search(r'<script type="application/json" id="mp-first">(.*?)</script>', page, re.S)[1])


def _cfg(page):
    return json.loads(html.unescape(re.search(r'id="mp-root"[^>]* data-cfg="([^"]*)"', page)[1]))


def test_a_page_without_a_layout_works_without_script(conn, lc):
    """스크립트가 없어도 「지금 셈하기」는 눌린다. 다른 데서 먼저 돌리는 중(`raced=`)이거나 그 배치를 지웠으면 단추가 없다."""
    batch.ensure_catalog_jobs(conn)
    form = re.search(r'<form class="imap-msg" method="post" action="([^"]+)">(.*?)</form>', lc.get("/map")[1], re.S)
    assert form[1] == _data(lc)[1]["run"] and all(f'name="{name}"' in form[2] for name in ("token", "back", "confirm")) and "지금 셈하기" in form[2]
    running = lc.get("/map?raced=3")[1]
    assert 'class="imap-msg" method' not in running and "셈하는 중이다" in running
    tracker.batch_job_delete(conn, tracker.batch_job_by_key(conn, "map-layout")["id"])
    gone = lc.get("/map")[1]
    assert "배치 화면에서 다시 만든다" in gone and "지금 셈하기" not in gone


def test_page_carries_the_first_answer_and_the_addresses(conn, lc):
    me = _issue(conn, "</script><b>가운데</b> <!--<script>", state="open")
    _lay(conn)
    code, page = lc.get("/map")
    assert code == 200
    first = _first(page)
    assert first == _data(lc)[1] and first["t"][str(me)] == "</script><b>가운데</b> <!--<script>"
    assert "<" not in re.search(r'id="mp-first">(.*?)</script>', page, re.S)[1]
    assert _cfg(page) == {"data": "/map/data", "issue": "/issues/{id}", "around": "/issues/{id}/around", "batch": "/batch", "words": tracker.STATE_LABEL,
                          "token": auth.page_token(), "back": "/map"}
    assert re.search(r"<title>[^<]*· 이슈</title>", page)
    assert re.search(r'aria-selected="true" href="/map" data-map-tab>전체 지도</a>', page)
    assert re.search(r'href="/river" data-river-tab>최근 2주</a><a [^>]*data-map-tab', page)       # 일곱째, 최근 2주 다음


def test_page_loads_the_tab_row_fit_and_the_shared_base(conn, lc):
    _code, page = lc.get("/map")
    assert ui.TABROW_JS in page and ui.GRAPHKIT_CSS_URL.split("?")[0] in page and ui.MAP_CSS_URL.split("?")[0] in page
    scripts = [page.index(url.split("?")[0]) for url in (ui.GRAPHKIT_JS_URL, ui.MAP_LAYOUT_JS_URL, ui.MAP_JS_URL)]
    assert scripts == sorted(scripts)


def test_the_find_action_of_the_phone_menu_has_its_target(conn, lc):
    _code, page = lc.get("/map")
    assert 'data-pact="mp-find"' in page and 'data-fab-pact="mp-find"' in page


def test_the_phone_shell_calls_this_screen_by_its_tab_name(conn, lc):
    assert 'data-stage-name="전체 지도"' in lc.get("/map")[1]
    _code, slot = lc.get("/map?wdstage=1")
    assert 'data-stage-name="전체 지도"' in slot and 'data-stage-title="전체 지도"' in slot


def test_the_screen_follows_the_chosen_repo(conn, lc):
    assert "/map" in scope.FOLLOW
    repos.add(conn, "edge", github="own/edge", base="main")
    _code, page = lc.get("/map?repo=edge")
    assert _cfg(page)["data"] == "/map/data?repo=edge" and "data-peek-band" in page


def test_page_stands_without_the_tracker(conn, lc, monkeypatch, capsys):
    def broken(_conn):
        raise OSError("디스크")

    _lay(conn)
    monkeypatch.setattr(issuegraph, "load", broken)
    around_page.forget()
    code, page = lc.get("/map")
    assert code == 200 and _first(page) is None
    assert "디스크" in capsys.readouterr().err


# ── 접두·표 ──────────────────────────────────────────────────────────

def test_every_address_follows_the_base_path(conn, relay_srv):
    batch.ensure_catalog_jobs(conn)
    status, _h, body = relay_request(relay_srv, "GET", "/map")
    page = body.decode()
    cfg = _cfg(page)
    assert status == 200
    for key in ("data", "issue", "around"):
        assert cfg[key].startswith(RELAY_PREFIX + "/"), (key, cfg[key])
    assert cfg["back"] == "/map"                        # 폼의 `back` 은 접두 없는 앱 경로다(`batch.safe_back`)
    assert _first(page)["run"].startswith(RELAY_PREFIX + "/batch/")


def test_one_screen_ticket_gets_no_titles(conn, relay_srv):
    _issue(conn, "표로는 못 보는 제목", state="open")
    _lay(conn)
    for path in ("/map", "/map/data", "/map/data?find=%EC%A0%9C%EB%AA%A9", "/map/data?i=1", "/map/data?titles=-1"):
        status, _h, body = relay_request(relay_srv, "GET", path, TICKET, origin="https://relay.example")
        assert status == 404 and "표로는" not in body.decode(), path
    assert config.request_ticket() == ""


# ── 「지금 셈하기」 ─────────────────────────────────────────────────────

def test_the_map_is_a_place_the_run_form_may_return_to():
    assert batch.safe_back({"back": ["/map"]}) == map_page.PATH


@pytest.mark.parametrize("back", ["https://evil.example/map", "//evil.example/map", "//map", "/map/../x", "/map/", "/map/data", "/maps",
                                  "/map?x=1", "/map#x", "/map\"", "/map'", "/map\n", "/map\r\nX-Evil: 1", " /map", "map", "/MAP"])
def test_nothing_else_looks_like_the_map(back):
    assert batch.safe_back({"back": [back]}) == ""


def _run(lc, conn, **more):
    batch.ensure_catalog_jobs(conn)
    jid = tracker.batch_job_by_key(conn, "map-layout")["id"]
    return lc.post(f"/batch/{jid}/run", {"back": "/map", **more}, token=auth.page_token())


def test_the_confirm_step_keeps_the_way_back_to_the_map(conn, lc):
    code, _loc, page = _run(lc, conn)
    assert code == 200
    assert '<input type="hidden" name="back" value="/map">' in page and '<input type="hidden" name="confirm" value="1">' in page
    assert re.search(r'<a href="/map">← 그만두기</a>', page) and re.search(r"<title>[^<]*· 이슈</title>", page)


def test_a_run_comes_back_to_the_map_with_a_row_made(conn, lc):
    _world(conn)
    code, loc, _page = _run(lc, conn, confirm="1")
    assert (code, loc) == (302, "/map")
    around_page.forget()
    assert _data(lc)[1]["made"]


def test_a_failed_run_says_why_and_links_back_to_the_map(conn, lc, monkeypatch):
    monkeypatch.setitem(batch.RUNNERS, "map_layout", lambda: (False, "셈이 졌다"))
    code, _loc, page = _run(lc, conn, confirm="1")
    assert code == 200 and "실행 실패" in page and "셈이 졌다" in page
    assert '<a href="/map">← 전체 지도로 돌아가기</a>' in page and re.search(r"<title>[^<]*· 이슈</title>", page)


def _const(name, pattern):
    text = (pathlib.Path(map_page.__file__).parent / "web" / name).read_text(encoding="utf-8")
    return re.search(pattern, text).group(1)


def test_the_numbers_the_screen_shares_with_the_server_and_with_itself_do_not_drift():
    """첫 답에 제목을 싣는 끝난 이슈의 이웃 수는 화면이 전체 가까이에서 이름을 세우는 가장 큰 문턱과 같아야 한다. 어긋나면 제목 없는 이름 자리가
    선다. 남은 이슈의 제목이 서는 배율은 `map.js` 와 `map_layout.js` 가 함께 쓴다."""
    first = _const("map_layout.js", r"const leastWhole = z => z <= [\d.]+ \? Infinity : z < [\d.]+ \? (\d+)")
    assert int(first) == map_page.TITLE_AT
    assert _const("map.js", r"const CLOSE = ([\d.]+);") == _const("map_layout.js", r"const CLOSE = ([\d.]+);")
