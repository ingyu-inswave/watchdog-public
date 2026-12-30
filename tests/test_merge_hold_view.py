"""머지 큐 화면의 「관제소 배포를 멈춰 두었다」 한 자리(이슈 #20816) — `merge_rows_view.hold_line` 과 `merge_queue` 의 줄 자리."""
import datetime as dt

import pytest

import config
import deployhold
import merge_queue
import merge_rows_view as V
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _fresh_page_memos(monkeypatch):
    for name in ("_LAST_MARKS", "_LAST_UNC", "_LAST_LANEX"):
        monkeypatch.setattr(merge_queue, name, {})


@pytest.fixture(autouse=True)
def _console_lane(monkeypatch, tmp_path):
    """루트 conftest 의 가짜 머지 행 둘에 관제소 줄을 더한다."""
    monkeypatch.setitem(config.MERGE_REPOS, "watchdog", {**config.MERGE_REPOS["edge"], "path": str(tmp_path), "base": "main"})


def _held(state="running", **over):
    return {"rows": [3, 4, 5], "issues": [7, 8], "since": 0, "why": "바꾼 파일 <merge_worker.py>", "state": state, "fix": None, **over}


@pytest.mark.parametrize("by, said", [("#9", '<a href="/issues/9">#9</a> 의 탓이다'), ("a<b", "a&lt;b 의 탓이다")])
def test_hold_line_names_the_merge_that_broke_it(by, said):
    assert f"전체 시험이 빨강, {said}<span" in V.hold_line(_held("red", by=by))


def _merged(conn, repo="watchdog"):
    iid = tracker.create(conn, "위험한 머지", size="M")
    rid = tracker.merge_req_create(conn, iid, "i-1", "초록", repo=repo)
    assert rid
    conn.execute("UPDATE merge_request SET state='merged', updated=? WHERE id=?",
                 (dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), rid))
    conn.commit()
    return iid, rid


@pytest.mark.parametrize("state, fix, said, icon", [
    ("running", None, "main 전체 시험이나 발행이 도는 중", "k-wait"),
    ("asked", None, "전체 시험이 줄에서 기다린다", "k-wait"),
    ("red", 31, '전체 시험이 빨강, 탓한 머지를 못 찾았다 · 수리 이슈 <a href="/issues/31">#31</a>', "k-fail"),
    ("red", None, "전체 시험이 빨강, 탓한 머지를 못 찾았다", "k-fail"),
    ("stuck", None, "전체 시험을 못 쟀다, 급하면 <code>bin/deploy-console</code>", "k-fail"),
])
def test_hold_line_says_what_is_waiting_and_why(state, fix, said, icon):
    html = V.hold_line(_held(state, fix=fix))
    assert "<b>관제소 배포를 멈춰 두었다</b> · 머지 3건(" in html
    assert '<a href="/issues/7">#7</a>, <a href="/issues/8">#8</a>' in html
    assert f" · {said}<span" in html and icon in html
    assert '<span class="mq-hold-why">바꾼 파일 &lt;merge_worker.py&gt;</span>' in html
    assert ("수리 이슈" in html) is bool(fix)


def test_lane_section_carries_the_hold_below_the_rows(conn, monkeypatch):
    _merged(conn)
    monkeypatch.setattr(deployhold, "facts", lambda c: _held())
    block = merge_queue._hold_html(conn, None)
    for html in (merge_queue.render_page("T"), merge_queue.live_slot_html(conn, token="T")):      # 화면과 4초 조각
        assert html.index('class="mq-lanehead"') < html.index(block) and html.count('class="mq-hold"') == 1
    assert V.lanes_section([], foot=block).endswith(block + "</section>")


def test_nothing_is_drawn_without_a_hold(conn, monkeypatch):
    _merged(conn)
    assert deployhold.facts(conn) is None and 'class="mq-hold"' not in merge_queue.render_page("T")


def test_another_repos_lane_does_not_say_it(conn, monkeypatch):
    monkeypatch.setattr(deployhold, "facts", lambda c: _held())
    assert merge_queue._hold_html(conn, "edge") == ""
    assert merge_queue._hold_html(conn, "watchdog") == merge_queue._hold_html(conn, None) != ""


def test_unreadable_facts_do_not_break_the_page(conn, monkeypatch):
    _merged(conn)

    def boom(_c):
        raise RuntimeError("x")
    monkeypatch.setattr(deployhold, "facts", boom)
    html = merge_queue.render_page("T")
    assert 'data-sec="lanes"' in html and 'data-sec="done"' in html and 'class="mq-hold"' not in html


def test_the_real_facts_shape_is_what_is_drawn(conn, monkeypatch):
    """`deployhold.facts` 를 바꿔 끼우지 않고 — 칸에 적힌 머지와 막는 까닭만 정한다."""
    iid, rid = _merged(conn)
    tracker.setting_set(conn, deployhold.KEY, f'{{"rows": [{rid}], "since": 1}}')
    monkeypatch.setattr(deployhold, "why", lambda c, repo, spec: "바꾼 파일 merge_worker.py")
    html = merge_queue._hold_html(conn, None)
    assert f'머지 1건(<a href="/issues/{iid}">#{iid}</a>) · 전체 시험이 줄에서 기다린다' in html
