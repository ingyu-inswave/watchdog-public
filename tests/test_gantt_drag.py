"""날짜 저장 POST 의 서버 계약 — `/issues/<id>/date`·`/projects/<key>/milestone/date` 는 절대 날짜만 받는다(delta 는 #2348 판 3 로 걷혔다).

DB·캐시는 conftest 가 격리한다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cache  # noqa: E402
import console  # noqa: E402
import issues  # noqa: E402
import projects  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402


def _proj(conn, key="p1"):
    return tracker.project_create(conn, key, "프젝")


# ── ① 저장: 마일스톤 ───────────────────────────────────────────────────────

class TestHandleMilestoneDate:
    def test_plain_ok_contract(self):
        conn = tracker.connect()
        pid = _proj(conn)
        mid = tracker.milestone_add(conn, pid, "1차", "2026-09-01")
        conn.close()
        code, body, loc = projects.handle_milestone_date(
            "p1", {"mid": [str(mid)], "field": ["due"], "date": ["2026-09-05"]})
        # fetch 전용 — HTML 페이지가 아니라 정확히 'ok'(REORDER 와 같은 계약)
        assert (code, body, loc) == (200, "ok", "")
        conn = tracker.connect()
        assert tracker.milestones(conn, pid)[0]["due"] == "2026-09-05"
        conn.close()

    def test_failures_are_plain_not_html(self):
        conn = tracker.connect()
        pid = _proj(conn)
        mid = tracker.milestone_add(conn, pid, "1차", "2026-09-01")
        conn.close()
        for form, code in (
                ({"mid": ["x"], "field": ["due"], "date": ["2026-09-05"]}, 400),
                ({"mid": [str(mid)], "field": ["nope"], "date": ["2026-09-05"]}, 400),
                ({"mid": ["99999"], "field": ["due"], "date": ["2026-09-05"]}, 400)):
            c, b, _ = projects.handle_milestone_date("p1", form)
            assert c == code and "<html" not in b and "<div" not in b
        c, b, _ = projects.handle_milestone_date(
            "없음", {"mid": [str(mid)], "field": ["due"], "date": ["2026-09-05"]})
        assert c == 404 and "<html" not in b


# ── ① 저장: 이슈 ───────────────────────────────────────────────────────────

class TestHandleIssueDate:
    def test_does_not_wipe_title_body_state(self):
        """이슈 #35 trip-wire 의 반대편 — 드래그 저장이 다른 필드를 안 건드린다.
        (배선이 else 로 새면 handle_update 가 빈 값으로 덮는다 — 아래 배선 단언)"""
        conn = tracker.connect()
        iid = tracker.create(conn, "제목", body="본문", size="M")
        tracker.update(conn, iid, state="doing", due="2026-09-01")
        conn.close()
        assert issues.handle_date(iid, {"field": ["due"], "date": ["2026-09-02"]})[0] == 200
        conn = tracker.connect()
        row = tracker.get(conn, iid)
        assert (row["title"], row["body"], row["state"]) == ("제목", "본문", "doing")
        conn.close()

    def test_rejects_bad_field_missing_issue_and_empty_date(self):
        conn = tracker.connect()
        iid = tracker.create(conn, "일감", size="M")     # 날짜 없음
        conn.close()
        assert issues.handle_date(iid, {"field": ["title"], "date": ["2026-09-05"]})[0] == 400
        assert issues.handle_date(99999, {"field": ["due"], "date": ["2026-09-05"]})[0] == 404
        conn = tracker.connect()
        assert tracker.get(conn, iid)["due"] is None
        conn.close()


class TestDeltaIsGone:
    """로드맵 끌기가 걷히며 상대 이동량(delta) 계약도 걷혔다(#2348 판 3) — `delta` 는 모르는 폼 키다."""

    def test_issue_date_delta_only_is_the_missing_date_400(self):
        conn = tracker.connect()
        iid = tracker.create(conn, "일감", size="M")
        tracker.update(conn, iid, due="2026-09-01")
        conn.close()
        miss = issues.handle_date(iid, {"field": ["due"]})
        assert miss == (400, "date·clear 중 하나가 필요하다", "")
        assert issues.handle_date(iid, {"field": ["due"], "delta": ["2"]}) == miss
        conn = tracker.connect()
        assert tracker.get(conn, iid)["due"] == "2026-09-01"
        conn.close()

    def test_issue_date_ignores_a_stray_delta_key(self):
        conn = tracker.connect()
        iid = tracker.create(conn, "일감", size="M")
        tracker.update(conn, iid, due="2026-09-01")
        conn.close()
        assert issues.handle_date(iid, {"field": ["due"], "date": ["2026-09-05"], "delta": ["3"]}) == (200, "ok", "")
        conn = tracker.connect()
        assert tracker.get(conn, iid)["due"] == "2026-09-05"
        conn.close()

    def test_milestone_date_delta_only_is_the_missing_date_400(self):
        conn = tracker.connect()
        pid = _proj(conn)
        mid = tracker.milestone_add(conn, pid, "1차", "2026-09-01")
        conn.close()
        miss = projects.handle_milestone_date("p1", {"mid": [str(mid)], "field": ["due"]})
        assert miss == (400, "date 가 필요하다", "")
        assert projects.handle_milestone_date("p1", {"mid": [str(mid)], "field": ["due"], "delta": ["4"]}) == miss
        conn = tracker.connect()
        assert tracker.milestones(conn, pid)[0]["due"] == "2026-09-01"
        conn.close()

    def test_shift_helpers_are_gone(self):
        assert not any(hasattr(tracker, n) for n in ("shift_iso", "milestone_shift", "MAX_SHIFT"))


class TestConsoleWiring:
    """배선이 빠지면 `/issues/<id>/date` 가 else(handle_update)로 새어 제목·
    본문·상태를 **빈 값으로 덮는다** — 이슈 #35 spec 이 못 박은 trip-wire."""

    def test_issue_date_has_explicit_elif_before_fallback(self):
        # 동작 표(이슈 #737)가 date 를 handle_date 로 보내고 catch-all
        # (handle_update)로 새지 않는다 — 실제로 불러 잰다.
        from helpers import issue_action_dispatch
        assert issue_action_dispatch("date") == ["handle_date"]
        assert console.parse_issue_path("/issues/7/date") == (7, "date")

    def test_milestone_date_wired(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "console.py"), encoding="utf-8").read()
        assert 'elif action == "milestone/date":' in src
        assert "projects.handle_milestone_date(" in src
        assert projects.parse_project_path("/projects/p1/milestone/date") == (
            "p1", "milestone/date")


class TestCacheSweep:
    def test_sweep_old_drops_stale_files_only(self):
        cache.save("old-one", [1])
        cache.save("new-one", [2])
        p = cache._path("old-one")
        os.utime(p, (0, 0))
        cache.sweep_old(max_age=86400)
        assert not os.path.exists(p)
        assert cache.load("new-one") is not None

    def test_console_sweeps_on_boot(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "console.py"), encoding="utf-8").read()
        assert "cache.sweep_old()" in src


class TestCollectedSeparator:
    def test_plain_path_keeps_question_mark(self):
        assert '"/assist?fresh=1"' in ui.collected(0, "/assist")

    def test_path_with_query_uses_ampersand(self):
        """`/plan?view=week&off=4?fresh=1` 이면 off 가 무시돼 새로고침이 창을 바꾼다."""
        out = ui.collected(0, "/plan?view=week&off=4")
        assert '"/plan?view=week&amp;off=4&amp;fresh=1"' in out
        assert "off=4?fresh=1" not in out
