"""`/issues` 의 만든 순·상태별·사슬 보기가 보는 저장소로 걸러진다(이슈 #20179 판 4 작업 4, 판단 66 — `/issues` 모든 보기).

거르는 값은 `ui.shown_scope()` 다 — 잠시 보기(`?repo=`)가 이기고, 없으면 기기가 기억한 범위, 「전체」는 거르지 않는다. 조각 주소는 그 화면의
잠시 보기를 잇는다(사슬 조각은 서버가 그린 주소, 차례별·머지 띠·상태별 조각은 JS 가 지금 주소에서 — `test_flow_refresh_js.py`·
`test_merge_band.py`·`test_issuefind_js.py`).
차례별 보기의 거르기는 작업 5 몫이라 여기서 재지 않는다.
"""
import datetime as dt
import re

import pytest

import chain_view
import flow_view
import made_view
import repos
import scope
import tracker
import ui


@pytest.fixture(autouse=True)
def clean_scope():
    ui.clear_scope()
    yield
    ui.clear_scope()


@pytest.fixture
def db():
    """저장소 둘(r1·r2). 열린 이슈 — r1 하나, r2 하나, 「안 정함」 하나. 사슬 하나 — 끝난 시작점은 r1, 열린 후속은 r2."""
    conn = tracker.connect()
    for key in ("r1", "r2"):
        repos.add(conn, key, github=f"own/{key}", base="main")
    a = tracker.create(conn, "알파 일", size="S", tags="repo:r1")
    b = tracker.create(conn, "베타 일", size="S", tags="repo:r2")
    c = tracker.create(conn, "안 정한 일", size="S")
    root = tracker.create(conn, "사슬 시작", size="S", tags="repo:r1")
    tail = tracker.create(conn, "사슬 후속", size="S", tags="repo:r2")
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (root, tail))
    conn.execute("UPDATE issue SET state='done', done_at='2026-12-10T10:00:00', end_kind='인계' WHERE id=?", (root,))
    conn.commit()
    yield conn, {"a": a, "b": b, "c": c, "root": root, "tail": tail}
    conn.close()


def _made_ids():
    return {r["id"] for r in made_view.fetch(made_view.params({}))["rows"]}


def test_made_view_follows_shown_scope(db):
    _conn, i = db
    every = _made_ids()
    assert {i["a"], i["b"], i["c"], i["root"], i["tail"]} <= every
    ui.set_scope("r1", None)
    assert _made_ids() == {i["a"], i["root"]}
    got = made_view.fetch(made_view.params({}))
    assert got["total"] == 2 and got["chips"]["all"] == 2                 # 칩 수도 같은 범위에서 센다
    ui.set_scope("r1", "r2")                                              # 잠시 보기가 이긴다
    assert _made_ids() == {i["b"], i["tail"]}
    ui.set_scope("r1", scope.PEEK_ALL)                                    # 잠시 전체
    assert _made_ids() == every
    ui.set_scope("", None)                                                # 「안 정함」
    assert _made_ids() == {i["c"]}


def test_made_page_and_rows_fragment_are_filtered(db):
    _conn, i = db
    ui.set_scope(None, "r2")
    page = made_view.render_page({"view": ["made"]})
    code, frag = made_view.render_rows({"view": ["made"]})
    for h in (page, frag):
        assert f'/issues/{i["b"]}' in h and f'/issues/{i["a"]}"' not in h and f'/issues/{i["c"]}"' not in h


def _list_ids():
    """작업 탭이 싣는 이슈 — 행의 번호와 사슬 구성원 번호(`data-ids`)."""
    html = flow_view.render_page("tok")
    return {int(n) for ids in re.findall(r'data-key="issue-\d+" data-ids="([\d ]*)"', html) for n in ids.split()}


def test_work_tab_follows_shown_scope(db):
    """작업 탭 — 범위가 서면 그 범위의 이슈만 선다. 사슬 후속(r2)이 시작점(r1) 범위로 끌려오지 않는다."""
    _conn, i = db
    assert {i["a"], i["b"], i["c"], i["tail"]} <= _list_ids()
    ui.set_scope("r1", None)
    got = _list_ids()
    assert i["a"] in got and not got & {i["b"], i["c"], i["tail"]}
    ui.set_scope("r1", "r2")
    got = _list_ids()
    assert {i["b"], i["tail"]} <= got and not got & {i["a"], i["c"]}
    ui.set_scope(None, None)
    assert {i["a"], i["b"], i["c"], i["tail"]} <= _list_ids()


def test_scoped_work_tab_keeps_an_open_follow_up_whose_head_is_out_of_scope(db):
    """사슬 A(r1, 열림) → 후속 B(r2, 열림). 접은 뒤 범위로 거르다 r2 에서 B 까지 사라지면 안 된다(걷은 상태별이 범위에서 접지 않아
    지키던 것, ce84ef5c — 저장소 화면의 「이 저장소의 이슈 보기」가 이제 작업 탭으로 온다, 이슈 #20619)."""
    conn, _i = db
    a = tracker.create(conn, "사슬 앞 열림", size="S", tags="repo:r1")
    b = tracker.create(conn, "사슬 뒤 열림", size="S", tags="repo:r2")
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (a, b))
    conn.commit()
    assert {a, b} <= _list_ids()
    ui.set_scope("r2", None)
    assert b in _list_ids()
    ui.set_scope(None, "r1")
    assert a in _list_ids()


def _chain(conn, *tags, **kw):
    """앞 이슈를 부모로 잇는 사슬 — 꼬리표마다 이슈 하나."""
    ids = []
    for n, t in enumerate(tags):
        ids.append(tracker.create(conn, f"사슬 {n}", size="S", tags=t, **kw))
        if n:
            conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (ids[-2], ids[-1]))
    conn.commit()
    return ids


def _rows():
    """목록이 그리는 행 — 보는 저장소로 거른 것."""
    return flow_view.scoped(flow_view._build(None)[0])


def _of(rows, *ids):
    return {r["iid"]: set(r["member_ids"]) for r in rows if r["iid"] in ids}


def test_a_chain_folds_inside_one_repository_only(db):
    """저장소가 갈린 사슬은 저장소마다 한 행이다 — 그 저장소만 볼 때 서는 행은 그 저장소의 이슈 자신이고, 다른 저장소의 이슈는 끼지 않는다."""
    conn, _i = db
    a, b, c, d = _chain(conn, "repo:r1", "repo:r2", "repo:r1", "repo:r2")
    want = {a: {a, c}, b: {b, d}}
    assert _of(_rows(), a, b, c, d) == want                                # 「전체」 — 한 일이 두 행에 겹쳐 들지 않는다
    ui.set_scope("r1", None)
    assert _of(_rows(), a, b, c, d) == {a: want[a]}
    ui.set_scope("r2", None)
    assert _of(_rows(), a, b, c, d) == {b: want[b]}
    ui.set_scope("", None)
    assert not _of(_rows(), a, b, c, d)


def test_a_chain_in_one_repository_stays_one_row(db):
    conn, _i = db
    a, b = _chain(conn, "repo:r2", "repo:r2")
    assert _of(_rows(), a, b) == {a: {a, b}}
    ui.set_scope("r2", None)
    assert _of(_rows(), a, b) == {a: {a, b}}


def test_an_archived_follow_up_does_not_come_back_through_the_split(db):
    conn, _i = db
    a, b = _chain(conn, "repo:r1", "repo:r2")
    conn.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (b,))
    conn.commit()
    ui.set_scope("r2", None)
    assert not _of(_rows(), a, b)


def test_mine_tab_keeps_the_follow_up_of_the_scoped_repository(db):
    """「내가 할 일」(직접 이슈)도 같은 행에서 갈린다."""
    conn, _i = db
    tracker.set_src("web", "t")
    try:
        a, b = _chain(conn, "repo:r1", "repo:r2", owner="me")
    finally:
        tracker.clear_src()
    for key, iid in (("r1", a), ("r2", b)):
        ui.set_scope(key, None)
        assert {r["iid"]: flow_view.list_tab(r) for r in _rows() if r["iid"] in (a, b)} == {iid: "mine"}


def test_closed_members_of_a_split_chain_stand_as_before(db):
    """갈리는 것은 열린 구성원뿐이다. 열린 후속이 남은 닫힌 이슈는 갈리기 전처럼 제 행 하나로 「끝남」에 서고(접기 예외), 다 닫힌 사슬은
    시작점 한 행이다."""
    conn, _i = db
    a, b, c = _chain(conn, "repo:r1", "repo:r2", "repo:r2")
    tracker.update(conn, b, state="done", end_kind="완료")
    rows = [r for r in _rows() if r["iid"] in (a, b, c)]
    assert sorted((r["iid"], flow_view.list_tab(r)) for r in rows) == [(a, "work"), (b, "done"), (c, "work")]
    ui.set_scope("r2", None)
    assert {r["iid"] for r in _rows() if r["iid"] in (a, b, c)} == {b, c}
    ui.set_scope(None, None)
    for iid in (a, c):
        tracker.update(conn, iid, state="done", end_kind="완료")
    rows = [r for r in _rows() if r["iid"] in (a, b, c)]
    assert [(r["iid"], set(r["member_ids"]), flow_view.list_tab(r)) for r in rows] == [(a, {a, b, c}, "done")]


def test_counts_agree_with_the_rows_of_each_repository(db, monkeypatch):
    """탭 수·메뉴 셈(아래 띠와 첫 화면 배지가 읽는 `by`)·그려진 행이 저장소마다 같다 — 후속의 내 차례는 후속의 저장소에서만 센다."""
    import menucount
    import sessionlist
    conn, _i = db
    a, b = _chain(conn, "repo:r1", "repo:r2")
    tracker.add_issue_tag(conn, b, tracker.NO_LAUNCH_TAG)                  # 후속만 내 차례다(사람이 띄울 판)
    monkeypatch.setattr(sessionlist, "list_state", lambda stale: "ok")
    tally = menucount.issue_count(conn)
    assert sum(tally.by.values()) == tally.n
    seen = {}
    for key in ("r1", "r2", ""):
        ui.set_scope(key, None)
        rows = _rows()
        seen[key] = [r["iid"] for r in flow_view.counted_rows(rows)]
        assert flow_view.tab_counts(rows)["work"]["n"] == len(seen[key]) == tally.by.get(key, 0)
        assert flow_view.tab_counts(rows)["done"]["n"] == tally.done_by.get(key, 0)
    assert b in seen["r2"] and not {a, b} & set(seen["r1"])


def test_the_panel_of_a_split_follow_up_is_its_own(db):
    import flow
    conn, _i = db
    a, b = _chain(conn, "repo:r1", "repo:r2")
    for iid in (a, b):
        for exc in (True, False):
            row = flow.one(conn, iid, exc=exc)
            assert (row["iid"], set(row["member_ids"])) == (iid, {iid})


NOW = dt.datetime(2026, 12, 11, 9, 0)


def test_chain_fragment_follows_shown_scope(db):
    conn, i = db
    every = chain_view.render_fragment(conn=conn, live=set(), now=NOW)
    assert f'/issues/{i["tail"]}#lineage' in every and f'/issues/{i["a"]}#lineage' in every
    ui.set_scope("r2", None)
    h = chain_view.render_fragment(conn=conn, live=set(), now=NOW)
    assert f'/issues/{i["tail"]}#lineage' in h and f'/issues/{i["b"]}#lineage' in h
    assert f'/issues/{i["a"]}#lineage' not in h and f'/issues/{i["c"]}#lineage' not in h
    ui.set_scope("r2", "r1")
    h = chain_view.render_fragment(conn=conn, live=set(), now=NOW)
    assert f'/issues/{i["a"]}#lineage' in h and f'/issues/{i["tail"]}#lineage' not in h


def test_chain_page_fragment_url_carries_the_peek():
    """사슬 쪽은 골격만 그리고 목록은 조각이 채운다 — 잠시 보기면 조각 주소가 그 `repo=` 를 잇는다(쿠키는 저절로 실린다)."""
    assert 'data-frag="/issues/chains"' in chain_view.render_page()
    ui.set_scope("r1", None)
    assert 'data-frag="/issues/chains"' in chain_view.render_page()
    ui.set_scope("r1", "r2")
    assert 'data-frag="/issues/chains?repo=r2"' in chain_view.render_page()
    ui.set_scope("r1", scope.PEEK_ALL)
    assert 'data-frag="/issues/chains?repo=all"' in chain_view.render_page()
    ui.set_scope(None, "")
    assert 'data-frag="/issues/chains?repo=undecided"' in chain_view.render_page()


def test_with_peek():
    assert ui.with_peek("/x") == "/x"
    ui.set_scope("r1", "none")
    assert ui.with_peek("/x") == "/x?repo=none" and ui.with_peek("/x?a=1") == "/x?a=1&repo=none"
