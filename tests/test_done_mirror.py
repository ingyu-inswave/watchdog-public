"""작업 탭 「끝남」 묶음의 줄(`flow_view.done_mirror`, 이슈 #20762) — 닫힌 시각만 보고, 제 행이 없는 닫힌 이슈도 든다. 끝남 탭에 서는 행도 잰다."""
import datetime as dt
import re

import pytest
from helpers import new_issue

import flow
import flow_view as fv
import issuegroup
import sessionlist as sl
import tracker

NOW = dt.datetime(2026, 12, 28, 9, 0)


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    c = tracker.connect()
    yield c
    c.close()


def _shut(conn, title, at, **kw):
    """`at`(「28 06:58」)에 닫힌 이슈 하나."""
    iid = new_issue(conn, title, **kw)
    tracker.update(conn, iid, state="done")
    conn.execute("UPDATE issue SET done_at=? WHERE id=?", (f"2026-12-{at.replace(' ', 'T')}:00", iid))
    conn.commit()
    return iid


def _rows(conn):
    return fv._build(NOW)[0]


def _mirror(conn, rows=None, **kw):
    return fv.done_mirror(conn, _rows(conn) if rows is None else rows, now=NOW, **kw)


def _ids(m):
    return [r["iid"] for r in m.rows]


def test_a_closed_issue_folded_into_an_open_chain_has_its_line(conn):
    """열린 이슈의 행에 접힌 닫힌 이슈도 제 시각에 선다. 행은 그것만 짓고, 그 줄은 다른 줄과 같이 그려진다."""
    old, new = _shut(conn, "먼저 끝난 것", "27 09:00"), _shut(conn, "늦게 끝난 것", "28 08:00")
    root = new_issue(conn, "열린 일", state="doing")
    kid = _shut(conn, "접힌 것", "27 20:00", parent_id=root)
    rows = _rows(conn)
    assert kid not in {r["iid"] for r in rows}
    m = _mirror(conn, rows)
    assert _ids(m) == [new, kid, old] and m.today == 1
    row = m.rows[1]
    assert (row["title"], row["closed"], issuegroup.group_of(row), issuegroup.when(row, "done", NOW).text) == ("접힌 것", True, "done", "어제 20:00")
    assert f"#{kid}" in fv.row_html(row, token="T", now=NOW)
    assert kid not in {r["iid"] for r in _rows(conn)}                      # 목록의 행은 그대로다


def test_every_closed_issue_of_a_closed_chain_has_its_own_time(conn):
    """모두 닫힌 사슬은 끝남 탭에서 한 행이고 시각이 가장 늦은 구성원의 것이다. 여기서는 이슈마다 제가 닫힌 때에 선다."""
    root = _shut(conn, "앞", "26 10:00")
    kid = _shut(conn, "뒤", "28 07:00", parent_id=root)
    mid = _shut(conn, "딴 일", "27 10:00")
    rows = _rows(conn)
    assert [r["iid"] for r in rows] == [root, mid]
    m = _mirror(conn, rows)
    assert _ids(m) == [kid, mid, root] and [r["done_at"][8:16] for r in m.rows] == ["28T07:00", "27T10:00", "26T10:00"]


def test_only_the_closing_time_counts_and_other_kinds_stay_out(conn):
    """고정, 자동 수리는 차례에 상관이 없다. 내가 할 일·조수·기술지원·열린 결정이 남은 것은 다른 데 선다."""
    pin = _shut(conn, "고정한 것", "25 10:00")
    conn.execute("UPDATE issue SET pinned=1 WHERE id=?", (pin,))
    fix = _shut(conn, "빨강", "28 02:00", tags=f"CI,{tracker.REPAIR_TAG}")
    for n, kw in enumerate(({"owner": "me"}, {"tags": "조수"}, {"tags": "임시조수"}, {"tags": "기술지원"})):
        _shut(conn, f"밖 {n}", "28 03:00", **kw)
    ask = _shut(conn, "물음이 남은 것", "28 04:00")
    tracker.add_decision(conn, ask, title="어느 쪽?", body="")
    conn.commit()
    rows = _rows(conn)
    m = _mirror(conn, rows)
    assert _ids(m) == [fix, pin] and m.today == 1
    # 자동 수리 이슈는 다섯 줄에만 선다 — 끝남 탭과 그 수에는 없다
    assert {r["iid"] for r in rows if fv.list_tab(r) == "done"} == {pin} and fv.tab_counts(rows)["done"]["n"] == 1
    assert ask in {r["iid"] for r in rows if fv.list_tab(r) == "work"}


def test_lines_past_the_cap_of_the_tab_and_of_one_repository(conn):
    """끝남 탭은 늦게 닫힌 `DONE_CAP` 건만 싣는다. 세 열 짜임은 더 보이고, 저장소를 고르면 다른 저장소에 밀려 잘린 것도 선다."""
    a = [_shut(conn, f"가 {n}", f"27 {n + 1:02d}:00", tags="repo:aa") for n in range(8)]
    b = [_shut(conn, f"나 {n}", f"28 {n + 1:02d}:00", tags="repo:bb") for n in range(6)]
    rows = _rows(conn)
    assert len([r for r in rows if fv.list_tab(r) == "done"]) == flow.DONE_CAP
    assert _ids(_mirror(conn, rows)) == b[:0:-1]
    assert _ids(_mirror(conn, rows, n=14)) == b[::-1] + a[::-1]
    m = _mirror(conn, rows, scope="aa")
    assert _ids(m) == a[:2:-1] and m.today == 0 and {r["repo"] for r in m.rows} == {"aa"}
    assert _mirror(conn, rows, scope="bb").today == 6


def test_unseen_reports_are_counted_over_closed_issues(conn, monkeypatch):
    """안 본 리포트 수는 같은 모집단의 닫힌 이슈만 센다 — 다섯 줄 밖의 것도. 지은 행에도 「안 본 리포트」가 선다."""
    import next_action
    root = new_issue(conn, "열린 일", state="doing")
    kid = _shut(conn, "접힌 것", "28 08:00", parent_id=root)
    far = _shut(conn, "먼저 끝난 것", "20 09:00")
    for n in range(5):
        _shut(conn, f"사이 {n}", f"27 1{n}:00")
    monkeypatch.setattr(next_action, "report_hits", lambda c, now, who, **k: [{"iid": i} for i in (root, kid, far)])
    m = _mirror(conn)
    assert m.unseen == 2 and _ids(m)[0] == kid and far not in _ids(m)
    assert issuegroup.fact(m.rows[0], "done").text == "안 본 리포트"
    monkeypatch.setattr(next_action, "report_hits", lambda *a, **k: 1 / 0)
    assert _mirror(conn).unseen == 0


def test_a_failed_merge_of_its_own_keeps_a_built_row_out_without_shortening(conn):
    """지어 보니 제 머지 실패가 남은 것은 빼고, 빠진 만큼 다음 것이 채운다."""
    root = new_issue(conn, "열린 일", state="doing")
    kids = [_shut(conn, f"접힌 {n}", f"27 1{n}:00", parent_id=root) for n in range(6)]
    tracker.merge_req_mark(conn, tracker.merge_req_create(conn, kids[-1], "b-x", "초록"), "failed", "게이트 종료코드 1")
    got = _ids(_mirror(conn))
    built = {r["iid"] for r in flow.closed_rows(conn, kids, now=NOW)}
    assert kids[-1] not in built and len(got) == 5 and set(got) <= built and got == sorted(built, reverse=True)[:5]


def test_the_done_tab_draws_pinned_and_unfinished_closed_issues(conn):
    """고정했거나 뒷일이 남은 닫힌 이슈도 끝남 탭에 한 번 선다 — 「이슈 없는 세션」 층에 섞이지 않는다. 작업 탭에는 그것을 비춘 접이 둘에만 있다."""
    pin = _shut(conn, "고정한 것", "27 10:00")
    conn.execute("UPDATE issue SET pinned=1 WHERE id=?", (pin,))
    root = _shut(conn, "먼저 닫힌 처음 이슈", "26 10:00")
    kid = new_issue(conn, "남은 일", state="doing", parent_id=root)
    tracker.add_session(conn, kid, "t", bg_id="aaaaaaaa", claude_sid="aaaaaaaa-1")
    conn.commit()
    rows = _rows(conn)
    assert {r["iid"] for r in rows if r.get("blocked")} == {root}
    work, done = (fv.render_list(rows, token="T", now=NOW, tab=k) for k in ("work", "done"))
    keys = lambda h: [int(i) for i in re.findall(r'data-nav-item data-key="issue-(\d+)"', h)]        # noqa: E731
    assert sorted(keys(done)) == sorted([pin, root])
    where = {k: keys(sec) for k, sec in re.findall(r'<section [^>]*id="wf-g-([a-z]+)"(.*?)</section>', work, re.S)}
    assert {k: v for k, v in where.items() if v} == {"fresh": [kid], "pins": [pin], "tail": [root]}
    assert "이슈 없는 세션" not in done


def test_a_filter_finds_every_line_that_stood_in_the_done_group(conn):
    """끝남 줄에 서 있던 이슈는 제 행이 없어도(접혔거나 끝남 탭의 상한에 잘렸거나) 번호와 제목으로 찾아진다. 이미 맞은 행이 품은 이슈는 되풀이하지 않는다."""
    lone, root = _shut(conn, "잘린 이슈", "28 08:00"), new_issue(conn, "열린 일", state="doing")
    kid = _shut(conn, "접힌 것", "27 20:00", parent_id=root)
    rows = [r for r in _rows(conn) if r["iid"] != lone]                   # 끝남 탭의 상한에 잘렸다
    m = _mirror(conn, rows)
    draw = lambda q: fv.render_list(rows, token="T", now=NOW, q=q, mirror=m)      # noqa: E731
    row = lambda i: f'data-key="issue-{i}"'                               # noqa: E731
    for q, there, gone in ((str(lone), [lone], [root, kid]), ("잘린", [lone], [root, kid]), ("접힌", [kid], [root, lone]), (str(kid), [root], [kid, lone])):
        h = draw(q)
        assert [h.count(row(i)) for i in there] == [1] and not any(row(i) in h for i in gone), q
    assert row(lone) not in fv.render_list(rows, token="T", now=NOW, q=str(lone))
