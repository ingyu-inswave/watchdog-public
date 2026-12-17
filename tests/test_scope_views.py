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
import issues
import made_view
import repos
import scope
import tracker
import ui
import workspan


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


def _list_ids(html):
    return {int(n) for n in re.findall(r'data-key="issue-(\d+)"', html)}


def test_state_view_follows_shown_scope(db):
    """상태별 기본 화면 — 범위가 서면 그 범위의 이슈만 선다. 사슬 후속(r2)이 시작점(r1) 범위로 끌려오지 않는다(사슬을 새로 읽는 접기를
    범위에서는 안 한다)."""
    _conn, i = db
    assert {i["a"], i["b"], i["c"], i["tail"]} <= _list_ids(issues.render_issues_page("tok"))
    ui.set_scope("r1", None)
    got = _list_ids(issues.render_issues_page("tok"))
    assert i["a"] in got and not got & {i["b"], i["c"], i["tail"]}
    ui.set_scope("r1", "r2")
    got = _list_ids(issues.render_issues_page("tok"))
    assert {i["b"], i["tail"]} <= got and not got & {i["a"], i["c"]}
    ui.set_scope(None, None)
    assert {i["a"], i["b"], i["c"], i["tail"]} <= _list_ids(issues.render_issues_page("tok"))


def test_scoped_state_view_keeps_an_open_follow_up_whose_head_is_out_of_scope(db):
    """사슬 A(r1, 열림) → 후속 B(r2, 열림). 접으면 대표 행은 미완 가운데 작은 번호 A 라, 접은 뒤 범위로 거르면 r2 에서 B 까지 사라진다 —
    범위가 서면 팀·요건 거르기처럼 사슬을 접지 않는다. 범위가 없으면 종전대로 접혀 A 한 줄이다."""
    conn, _i = db
    a = tracker.create(conn, "사슬 앞 열림", size="S", tags="repo:r1")
    b = tracker.create(conn, "사슬 뒤 열림", size="S", tags="repo:r2")
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (a, b))
    conn.commit()
    got = _list_ids(issues.render_issues_page("tok"))
    assert a in got and b not in got                                       # 전체 — 접혀 대표 A 한 줄
    ui.set_scope("r2", None)
    got = _list_ids(issues.render_issues_page("tok"))
    assert b in got and a not in got
    ui.set_scope(None, "r1")
    got = _list_ids(issues.render_issues_page("tok"))
    assert a in got and b not in got


def test_state_view_filters_state_lists_and_fragment(db):
    _conn, i = db
    ui.set_scope("r2", None)
    done = _list_ids(issues.render_issues_page("tok", state="done"))
    assert i["root"] not in done
    frag = issues.render_issues_page("tok", frag=True)
    assert i["b"] in _list_ids(frag) and i["a"] not in _list_ids(frag)


def test_scoped_state_view_does_not_reorder(db):
    """드래그 차례 바꾸기는 필터 없는 기본 화면에서만 연다 — 범위로 거른 목록은 일부만 보여, 다시 매기면 안 보이는 이슈와 순번이 꼬인다."""
    assert " data-drag" in issues.render_issues_page("tok")
    ui.set_scope("r1", None)
    assert " data-drag" not in issues.render_issues_page("tok")


def test_state_view_done_count_follows_the_scope_and_link_carries_the_peek(db):
    """「완료」 줄의 수는 누르면 서는 만든 순 「끝남」의 수다 — 같은 범위로 센다. 기억한 범위는 그 화면도 따르고(쿠키), 잠시 보기는
    링크가 `repo=` 를 잇는다."""
    conn, i = db
    for extra in ("r2 끝 하나", "r2 끝 둘"):
        tracker.update(conn, tracker.create(conn, extra, size="S", tags="repo:r2"), state="done")
    pend = workspan.pending_ids(workspan.index(conn))
    every = tracker.made_count(conn, state="done", pend=pend)
    assert (every, len(pend)) == (2, 1) and tracker.made_count(conn, state="done", pend=pend, ids=repos.scope_ids(conn, "r2")) == 2
    assert "완료 <b>2</b> — " in _done_card(issues.render_issues_page("tok"))
    ui.set_scope("r2", None)
    assert "완료 <b>2</b> — " in _done_card(issues.render_issues_page("tok"))
    assert 'href="/issues?view=made&amp;state=done"' in _done_card(issues.render_issues_page("tok"))
    ui.set_scope(None, "r2")
    card = _done_card(issues.render_issues_page("tok"))
    assert "완료 <b>2</b> — " in card and 'href="/issues?view=made&amp;state=done&amp;repo=r2"' in card


def _done_card(html):
    return html[html.index('<div class="card iss-done"'):]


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
