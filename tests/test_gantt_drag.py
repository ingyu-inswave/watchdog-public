"""간트 드래그 편집(이슈 #37). 외부 일정 겹침은 판 G 가 google 플러그인으로 옮겼다
(`plugins/google/tests/test_roadmap_cal.py`).

spec: specs/2026-08-15-roadmap-gantt-design.md. DB·캐시는 conftest 가 격리한다.

이 파일의 단언은 **마크업으로 짚는다**(문자열이 아니라 `data-drag`·`data-key`
같은 계약 속성). 이슈 #36 첫 판의 단언 4개가 화면 문자열만 짚어 vacuous 였고,
기능을 통째로 지워도 통과했다 — 같은 사고를 여기서 되밟지 않는다.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cache  # noqa: E402
import console  # noqa: E402
import issues  # noqa: E402
import projects  # noqa: E402
import roadmap  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import inline_assets  # noqa: E402


def _proj(conn, key="p1"):
    return tracker.project_create(conn, key, "프젝")


# ── ① 순수: 날짜 밀기 ──────────────────────────────────────────────────────

class TestShiftIso:
    def test_shifts_both_directions(self):
        assert tracker.shift_iso("2026-08-15", 3) == "2026-08-18"
        assert tracker.shift_iso("2026-08-15", -20) == "2026-07-26"
        assert tracker.shift_iso("2026-08-15", 0) == "2026-08-15"
        assert tracker.shift_iso(" 2026-08-15 ", 1) == "2026-08-16"

    def test_rejects_non_integer_delta(self):
        for bad in ("x", "", None, "1.5", "3일"):
            assert tracker.shift_iso("2026-08-15", bad) is None

    def test_clamps_range_not_page(self):
        """상한 밖은 거절 — 쓰기 경로라 '못 했다'가 정직한 답이다."""
        assert tracker.shift_iso("2026-08-15", tracker.MAX_SHIFT) is not None
        assert tracker.shift_iso("2026-08-15", tracker.MAX_SHIFT + 1) is None
        assert tracker.shift_iso("2026-08-15", -tracker.MAX_SHIFT - 1) is None

    def test_rejects_bad_date_and_overflow(self):
        for bad in ("쓰레기", "", None, "2026-13-01"):
            assert tracker.shift_iso(bad, 1) is None
        # date.max 를 넘겨도 예외가 아니라 None — 마커 하나가 화면을 못 접는다
        assert tracker.shift_iso("9999-12-31", 3000) is None


# ── ① 저장: 마일스톤 ───────────────────────────────────────────────────────

class TestMilestoneShift:
    def test_due_only_resizes_bar(self):
        conn = tracker.connect()
        pid = _proj(conn)
        mid = tracker.milestone_add(conn, pid, "1차", "2026-09-01",
                                    "2026-08-20")
        assert tracker.milestone_shift(conn, pid, mid, "due", 5) is True
        m = tracker.milestones(conn, pid)[0]
        assert (m["start"], m["due"]) == ("2026-08-20", "2026-09-06")
        conn.close()

    def test_due_without_start(self):
        conn = tracker.connect()
        pid = _proj(conn)
        mid = tracker.milestone_add(conn, pid, "1차", "2026-09-01")
        assert tracker.milestone_shift(conn, pid, mid, "due", -2) is True
        m = tracker.milestones(conn, pid)[0]
        assert m["start"] is None and m["due"] == "2026-08-30"
        conn.close()

    def test_due_cannot_cross_start(self):
        """`milestone_add` 가 요구하는 start<due 를 드래그가 깨면 안 된다."""
        conn = tracker.connect()
        pid = _proj(conn)
        mid = tracker.milestone_add(conn, pid, "1차", "2026-09-01",
                                    "2026-08-30")
        assert tracker.milestone_shift(conn, pid, mid, "due", -2) is False
        m = tracker.milestones(conn, pid)[0]
        assert (m["start"], m["due"]) == ("2026-08-30", "2026-09-01")
        conn.close()

    def test_span_moves_both_preserving_length(self):
        conn = tracker.connect()
        pid = _proj(conn)
        mid = tracker.milestone_add(conn, pid, "1차", "2026-09-01",
                                    "2026-08-20")
        assert tracker.milestone_shift(conn, pid, mid, "span", 7) is True
        m = tracker.milestones(conn, pid)[0]
        assert (m["start"], m["due"]) == ("2026-08-27", "2026-09-08")
        conn.close()

    def test_span_without_start_moves_due_only(self):
        conn = tracker.connect()
        pid = _proj(conn)
        mid = tracker.milestone_add(conn, pid, "1차", "2026-09-01")
        assert tracker.milestone_shift(conn, pid, mid, "span", 3) is True
        m = tracker.milestones(conn, pid)[0]
        assert m["start"] is None and m["due"] == "2026-09-04"
        conn.close()

    def test_mismatched_owner_touches_nothing(self):
        """`milestone_delete` C1 의 형제 결함 — 소유권 가드 뒤에 무조건 쓰기를
        두면 남의 프로젝트 일정이 밀린다."""
        conn = tracker.connect()
        a, b = _proj(conn, "pa"), _proj(conn, "pb")
        mb = tracker.milestone_add(conn, b, "B차", "2026-09-01")
        assert tracker.milestone_shift(conn, a, mb, "due", 5) is False
        assert tracker.milestones(conn, b)[0]["due"] == "2026-09-01"
        conn.close()

    def test_rejects_bad_field_delta_and_missing(self):
        conn = tracker.connect()
        pid = _proj(conn)
        mid = tracker.milestone_add(conn, pid, "1차", "2026-09-01")
        for field in ("start", "", None, "label"):
            assert tracker.milestone_shift(conn, pid, mid, field, 1) is False
        for bad in ("x", None, "", tracker.MAX_SHIFT + 1):
            assert tracker.milestone_shift(conn, pid, mid, "due", bad) is False
        assert tracker.milestone_shift(conn, pid, 99999, "due", 1) is False
        assert tracker.milestones(conn, pid)[0]["due"] == "2026-09-01"
        conn.close()

    def test_update_carries_the_ownership_guard(self):
        """소유권 가드를 **두 겹**으로 둔다 — SELECT 는 리팩터링에 밀려 옮겨질
        수 있고, 그 순간 WHERE 절이 마지막 방어선이 된다(리뷰 Minor,
        `milestone_delete` C1 이 정확히 그 자리에서 났다)."""
        src = open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "tracker.py"), encoding="utf-8").read()
        body = src[src.index("def milestone_shift("):]
        body = body[:body.index("\ndef ")]
        # SELECT 1 + UPDATE 2 — **세 문장 모두** 소유권을 건다
        assert body.count("UPDATE project_milestone") == 2
        assert body.count("WHERE id=? AND project_id=?") == 3
        # due 갈래는 소유하지 않은 start 를 되쓰지 않는다
        assert 'SET due=?"' in body

    def test_zero_delta_is_idempotent(self):
        conn = tracker.connect()
        pid = _proj(conn)
        mid = tracker.milestone_add(conn, pid, "1차", "2026-09-01",
                                    "2026-08-20")
        assert tracker.milestone_shift(conn, pid, mid, "due", 0) is True
        m = tracker.milestones(conn, pid)[0]
        assert (m["start"], m["due"]) == ("2026-08-20", "2026-09-01")
        conn.close()


class TestHandleMilestoneDate:
    def test_plain_ok_contract(self):
        conn = tracker.connect()
        pid = _proj(conn)
        mid = tracker.milestone_add(conn, pid, "1차", "2026-09-01")
        conn.close()
        code, body, loc = projects.handle_milestone_date(
            "p1", {"mid": [str(mid)], "field": ["due"], "delta": ["4"]})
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
                ({"mid": ["x"], "field": ["due"], "delta": ["1"]}, 400),
                ({"mid": [str(mid)], "field": ["nope"], "delta": ["1"]}, 400),
                ({"mid": ["99999"], "field": ["due"], "delta": ["1"]}, 400)):
            c, b, _ = projects.handle_milestone_date("p1", form)
            assert c == code and "<html" not in b and "<div" not in b
        c, b, _ = projects.handle_milestone_date(
            "없음", {"mid": [str(mid)], "field": ["due"], "delta": ["1"]})
        assert c == 404 and "<html" not in b


# ── ① 저장: 이슈 ───────────────────────────────────────────────────────────

class TestHandleIssueDate:
    def test_shifts_due_and_promised(self):
        conn = tracker.connect()
        iid = tracker.create(conn, "일감", size="M")
        tracker.update(conn, iid, due="2026-09-01", promised="2026-09-10")
        conn.close()
        assert issues.handle_date(
            iid, {"field": ["due"], "delta": ["2"]}) == (200, "ok", "")
        assert issues.handle_date(
            iid, {"field": ["promised"], "delta": ["-3"]}) == (200, "ok", "")
        conn = tracker.connect()
        row = tracker.get(conn, iid)
        assert row["due"] == "2026-09-03" and row["promised"] == "2026-09-07"
        conn.close()

    def test_does_not_wipe_title_body_state(self):
        """이슈 #35 trip-wire 의 반대편 — 드래그 저장이 다른 필드를 안 건드린다.
        (배선이 else 로 새면 handle_update 가 빈 값으로 덮는다 — 아래 배선 단언)"""
        conn = tracker.connect()
        iid = tracker.create(conn, "제목", body="본문", size="M")
        tracker.update(conn, iid, state="doing", due="2026-09-01")
        conn.close()
        assert issues.handle_date(iid, {"field": ["due"], "delta": ["1"]})[0] == 200
        conn = tracker.connect()
        row = tracker.get(conn, iid)
        assert (row["title"], row["body"], row["state"]) == ("제목", "본문", "doing")
        conn.close()

    def test_rejects_bad_field_missing_issue_and_empty_date(self):
        conn = tracker.connect()
        iid = tracker.create(conn, "일감", size="M")     # 날짜 없음
        conn.close()
        assert issues.handle_date(iid, {"field": ["title"], "delta": ["1"]})[0] == 400
        assert issues.handle_date(99999, {"field": ["due"], "delta": ["1"]})[0] == 404
        # 빈 날짜에 delta 를 더해 없던 마커를 지어내지 않는다
        assert issues.handle_date(iid, {"field": ["due"], "delta": ["1"]})[0] == 400
        conn = tracker.connect()
        assert tracker.get(conn, iid)["due"] is None
        conn.close()

    def test_rejects_non_integer_delta(self):
        conn = tracker.connect()
        iid = tracker.create(conn, "일감", size="M")
        tracker.update(conn, iid, due="2026-09-01")
        conn.close()
        assert issues.handle_date(iid, {"field": ["due"], "delta": ["x"]})[0] == 400
        conn = tracker.connect()
        assert tracker.get(conn, iid)["due"] == "2026-09-01"
        conn.close()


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


# ── ① 화면: 드래그 마크업 ──────────────────────────────────────────────────

class TestDragMarkup:
    def _render(self):
        conn = tracker.connect()
        pid = _proj(conn)
        today = tracker.today_str()
        mid = tracker.milestone_add(
            conn, pid, "1차", today,
            (datetime.date.fromisoformat(today)
             - datetime.timedelta(days=3)).isoformat())
        iid = tracker.create(conn, "일감", size="M")
        tracker.update(conn, iid, due=today, promised=today)
        assert tracker.set_issue_projects(conn, iid, [pid]) is True
        conn.close()
        return mid, iid, roadmap.render_page("0", "TOK")

    def test_track_carries_window_and_token(self):
        _mid, _iid, html = self._render()
        start, end = roadmap.window("0")
        assert f'data-start="{start.isoformat()}"' in html
        assert f'data-days="{(end - start).days}"' in html
        assert 'data-token="TOK"' in html

    def test_milestone_diamond_and_label_share_a_key(self):
        mid, _iid, html = self._render()
        assert (f'data-drag="1" data-url="/projects/p1/milestone/date"'
                f' data-field="due"') in html
        assert f'data-key="msdue{mid}" data-move="msdue{mid}"' in html
        assert f'data-mid="{mid}"' in html
        # 라벨은 ◆ 와 같은 key 라 함께 따라 움직인다
        assert f'<span class="mslabel" data-key="msdue{mid}"' in html

    def test_bar_moves_diamond_too(self):
        mid, _iid, html = self._render()
        assert 'data-field="span"' in html
        assert f'data-move="msspan{mid} msdue{mid}"' in html

    def test_diamond_grows_the_bar(self):
        """◆ 는 마감만 옮긴다 = 막대 리사이즈. 막대가 있을 때만 data-grow."""
        mid, _iid, html = self._render()
        assert f'data-move="msdue{mid}" data-mid="{mid}" data-grow="msspan{mid}"' \
            in html

    def test_no_grow_without_a_bar(self):
        conn = tracker.connect()
        pid = _proj(conn)
        mid = tracker.milestone_add(conn, pid, "점", tracker.today_str())
        conn.close()
        html = roadmap.render_page("0", "TOK")
        # 속성 형태로 짚는다 — TRACKDRAG_JS 주석에도 `data-grow` 글자가 있다
        assert f'data-key="msdue{mid}"' in html and ' data-grow="' not in html

    def test_issue_markers_point_at_issue_route(self):
        _mid, iid, html = self._render()
        assert (f'data-url="/issues/{iid}/date" data-field="promised"') in html
        assert (f'data-url="/issues/{iid}/date" data-field="due"') in html
        assert f'data-key="promised{iid}"' in html
        assert f'data-key="due{iid}"' in html

    def test_data_day_matches_pos_pct(self):
        """드래그 좌표와 렌더 좌표가 같은 자에서 나온다 — 갈리면 칩이 거짓말."""
        start, end = roadmap.window("0")
        today = tracker.today_str()
        day = roadmap.day_index(today, start, end)
        _mid, _iid, html = self._render()
        assert f'data-day="{day}"' in html
        assert roadmap.pos_pct(today, start, end) == day * 100.0 / (
            end - start).days

    def test_no_project_no_milestone_drag(self):
        """마일스톤 저장 경로는 프로젝트 key 를 요구한다 — 없으면 안 끌린다."""
        conn = tracker.connect()
        pid = _proj(conn)
        ms = tracker.milestones(conn, pid)
        ms = [{"id": 1, "label": "x", "start": None,
               "due": tracker.today_str()}]
        conn.close()
        start, end = roadmap.window("0")
        html = roadmap._track(ms, [], start, end)
        assert "◆" in html and "data-drag" not in html

    def test_unassigned_lane_issues_are_draggable(self):
        conn = tracker.connect()
        iid = tracker.create(conn, "무프로젝트", size="M")
        tracker.update(conn, iid, due=tracker.today_str())
        conn.close()
        html = roadmap.render_page("0", "TOK")
        assert "(프로젝트 없음)" in html
        assert f'data-url="/issues/{iid}/date" data-field="due"' in html

    def test_done_issue_has_no_marker(self):
        conn = tracker.connect()
        pid = _proj(conn)
        iid = tracker.create(conn, "끝난것", size="M")
        tracker.update(conn, iid, due=tracker.today_str(), state="done")
        assert tracker.set_issue_projects(conn, iid, [pid]) is True
        conn.close()
        assert f'data-url="/issues/{iid}/date"' not in roadmap.render_page("0")


class TestTrackDragJs:
    def test_page_ships_it(self):
        assert ui.TRACKDRAG_JS in inline_assets(ui.page("t", "b"))

    def test_noop_without_markers(self):
        """마커 없는 화면에서 document 리스너를 안 건다."""
        assert "if(!document.querySelector('[data-drag]'))return;" in ui.TRACKDRAG_JS

    def test_success_needs_status_and_ok_body(self):
        """이 앱은 오류도 200 HTML 로 낸다 — r.ok 만 보면 실패를 성공으로 읽는다."""
        assert "!r.ok||t.trim()!=='ok'" in ui.TRACKDRAG_JS

    def test_reloads_on_both_paths(self):
        assert ui.TRACKDRAG_JS.count("location.reload()") >= 2

    def test_sends_delta_not_absolute_date(self):
        assert "&delta=" in ui.TRACKDRAG_JS
        assert "Math.round((e.clientX-g.x0)/g.w)" in ui.TRACKDRAG_JS

    def test_primary_button_only(self):
        """우클릭이 드래그 상태로 들어가면 pointerup 이 안 와 상태가 영구히
        남고, 그 페이지에서 드래그가 통째로 막힌다(독립 리뷰 I4)."""
        assert "if(e.button||e.isPrimary===false)return;" in ui.TRACKDRAG_JS

    def test_has_abort_backstop(self):
        """탈출 경로가 pointerup 하나뿐이면 진입/탈출이 비대칭이다."""
        assert "function abort()" in ui.TRACKDRAG_JS
        assert "window.addEventListener('contextmenu',abort)" in ui.TRACKDRAG_JS
        assert "window.addEventListener('blur',abort)" in ui.TRACKDRAG_JS

    def test_bar_grows_with_due_marker(self):
        """막대의 오른쪽 끝이 곧 마감 — ◆ 를 끄는 동안 안 따라오면 거짓말."""
        assert "if(g.grow){" in ui.TRACKDRAG_JS
        assert "g.grow.style.width=Math.max(wpc,0)" in ui.TRACKDRAG_JS

    def test_alert_strips_tags(self):
        """403 등은 HTML 페이지로 온다 — 알림창에 태그 조각이 뜨면 안 된다."""
        assert "replace(/<[^>]*>/g,' ')" in ui.TRACKDRAG_JS

    def test_state_and_node_are_cleaned_on_drop(self):
        """칩 노드는 body 자식이라 정리를 빼면 드래그마다 영구히 쌓인다.
        **탈출 경로 둘(drop·abort) 모두** 정리해야 한다 — 하나만 두면 그쪽으로
        안 나가는 드래그가 노드를 남긴다."""
        assert ui.TRACKDRAG_JS.count("s.tip.remove();") == 2
        assert ui.TRACKDRAG_JS.count("classList.remove('dragging')") == 2

    def test_in_place_tap_sends_nothing(self):
        """제자리 탭이 POST 를 보내면 무의미한 쓰기가 3-writer 락 창을 넓힌다.
        판정이 뒤집히면 **진짜 드래그가 저장 안 되는** 반대 사고가 된다.

        이슈 #149 가 이 갈래에 `restore(s)` 를 붙였다(서버 식과 JS 식이 다른
        막대 폭이 탭 한 번에 조용히 어긋나던 자리) — 저장을 안 한다는 계약은
        그대로다."""
        assert "if(!s.delta){restore(s);return}" in ui.TRACKDRAG_JS

    def test_markers_follow_the_pointer(self):
        """드래그 중 마커가 안 움직이면 어디로 놓는지 알 수 없다."""
        assert "el.style.left=((+el.dataset.day+delta)*100/days)" in ui.TRACKDRAG_JS

    def test_capture_on_track_and_window_drop(self):
        """마커가 아니라 안정 노드에 capture, drop 은 window 에도 — REORDER 함정."""
        assert "track.setPointerCapture" in ui.TRACKDRAG_JS
        assert "window.addEventListener('pointerup',drop)" in ui.TRACKDRAG_JS
        assert "e.pointerId!==g.pid" in ui.TRACKDRAG_JS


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
        """`/roadmap?off=4?fresh=1` 이면 off 가 무시돼 새로고침이 창을 바꾼다."""
        out = ui.collected(0, "/roadmap?off=4")
        assert '"/roadmap?off=4&amp;fresh=1"' in out
        assert "off=4?fresh=1" not in out
