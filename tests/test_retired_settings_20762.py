"""이슈 #20762 — 걷은 설정 여섯과 옛 짜임 값의 저장된 행이 남아 있어도 설정 화면과 이슈 목록이 그대로 뜬다. 행은 지우지 않는다(읽는 곳이 없다)."""
import json

import pytest

import defaults
import flow
import flow_view
import people
import settings_page
import team_fixture
import teamset
import teamset_notes
import teamset_view
import tracker

GONE = ("issues.order_stall", "issues.order_urgent", "issues.order_human", "issues.order_age", "issues.next_n", "issues.next_at")
STALE = {"issues.order_stall": "fresh", "issues.order_urgent": "0", "issues.order_human": "0", "issues.order_age": "new",
         "issues.next_n": "5", "issues.next_at": "top", "issues.layout": "under"}


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _stale(c):
    for i, (k, v) in enumerate(STALE.items()):
        tracker.setting_set(c, k, v)
        tracker.setting_set(c, defaults.OWN_PREFIX + k, "1")
        tracker.setting_set(c, defaults.TEAM_PREFIX + k, json.dumps(
            {"value": v, "mode": "lock" if i % 2 else "default", "by": "minsu", "at": "2026-12-18T10:05:00", "seq": i + 1}))


def test_nothing_lists_the_six_any_more():
    known = {s.key for s in defaults.SPECS} | set(people.PERSON_KEYS) | set(teamset_notes.ASK)
    assert not known & set(GONE)


@pytest.mark.parametrize("admin", [False, True])
def test_stored_rows_team_defaults_and_locks_are_ignored(conn, monkeypatch, admin):
    team_fixture.joined(conn, login="me")
    monkeypatch.setattr(teamset, "can_set", lambda c: admin)
    monkeypatch.setattr(teamset_view, "_year", lambda: "2026")
    plain = settings_page.render_page("T")
    _stale(conn)
    page = settings_page.render_page("T")
    assert page.count('data-at="') == plain.count('data-at="')             # 칸이 늘지도 줄지도 않는다
    assert not any(k in page or k.replace(".", "_") in page for k in GONE)
    assert settings_page.handle_save({"launch_model": ["sonnet"]})[0] == 200
    assert tracker.setting_get(conn, "issues.order_age") == "new"          # 저장된 행은 그대로 둔다


def test_the_list_still_builds_and_ignores_the_order_rows(conn):
    _stale(conn)
    old, urgent = tracker.create(conn, "먼저 만든 것", size="S"), tracker.create(conn, "나중에 만든 급한 것", prio="high", size="S")
    rows = flow.build(conn)[0]
    assert [r["iid"] for r in rows if r["iid"] in (old, urgent)] == [urgent, old]      # 「급함 먼저」를 껐던 행을 읽지 않는다
    assert flow_view.layout_of(conn) == "list"                                       # 옛 짜임의 값(`under`)은 공장값이다
