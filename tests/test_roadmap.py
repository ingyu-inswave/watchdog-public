"""/roadmap (이슈 #35) — 순수 함수·tracker 확장·렌더 스모크.

spec: specs/2026-08-15-roadmap-design.md. DB 는 conftest 가 임시 파일로 격리.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import roadmap  # noqa: E402
import tracker  # noqa: E402


def _conn():
    return tracker.connect()


def _mk(conn, title, **kw):
    iid = tracker.create(conn, title, size="M")
    if kw:
        tracker.update(conn, iid, **kw)
    return iid


class TestMakeNext:
    def test_first_rank_is_1_when_no_ranks(self):
        conn = _conn()
        a = _mk(conn, "a")
        # create() 가 새 등록에 rank 를 주므로(이슈 #189 4항) '아무도 rank
        # 없음' 전제는 명시적으로 만든다.
        conn.execute("UPDATE issue SET rank=NULL")
        conn.commit()
        assert tracker.make_next(conn, a) is True
        assert tracker.get(conn, a)["rank"] == 1

    def test_goes_above_existing_min_rank(self):
        conn = _conn()
        a, b = _mk(conn, "a"), _mk(conn, "b")
        assert tracker.reorder(conn, [a, b]) is True  # a=1, b=2
        assert tracker.make_next(conn, b) is True
        assert tracker.get(conn, b)["rank"] == 0

    def test_rejects_done_hold_missing(self):
        conn = _conn()
        d = _mk(conn, "d", state="done")
        h = _mk(conn, "h", state="hold")
        assert tracker.make_next(conn, d) is False
        assert tracker.make_next(conn, h) is False
        assert tracker.make_next(conn, 9999) is False
        assert tracker.get(conn, d)["rank"] is None

    def test_chain_child_bumps_root_rank_too(self):
        # 독립 리뷰 I1 — /issues 접힌 목록은 root 의 rank 로 정렬이라, 자식에만
        # 주면 /roadmap 만 바뀌고 /issues 는 그대로인 어긋남이 된다.
        conn = _conn()
        other = _mk(conn, "other")
        assert tracker.reorder(conn, [other]) is True  # other=1
        root = _mk(conn, "root")
        tracker.update(conn, root, state="done")
        child = tracker.create(conn, "child", parent_id=root, size="M")
        assert tracker.make_next(conn, child) is True
        assert tracker.get(conn, child)["rank"] == 0
        assert tracker.get(conn, root)["rank"] == 0  # root 에도 같은 값
        rows = tracker.collapse_chains(conn, tracker.list_issues(conn))
        # 표시 행은 말단 미완(child, 스펙 A) — 정렬은 root rank 로 최상단.
        assert rows[0]["id"] == child

    def test_non_chain_touches_only_itself(self):
        # I1 수리의 반대면 — 사슬 아닌 이슈는 자기 rank 만 바뀐다
        conn = _conn()
        a, b = _mk(conn, "a"), _mk(conn, "b")
        conn.execute("UPDATE issue SET rank=NULL")   # 이슈 #189 4항 전제 정리
        conn.commit()
        assert tracker.make_next(conn, a) is True
        assert tracker.get(conn, a)["rank"] == 1
        assert tracker.get(conn, b)["rank"] is None

    def test_does_not_touch_updated(self):
        # updated 는 4주+ 정체 판정(is_stale) 근거 — 순서만 옮겼는데 리셋되면
        # 안 된다(reorder 와 같은 계약).
        conn = _conn()
        a = _mk(conn, "a")
        conn.execute("UPDATE issue SET updated='2020-01-01T00:00:00'"
                     " WHERE id=?", (a,))
        conn.commit()
        assert tracker.make_next(conn, a) is True
        assert tracker.get(conn, a)["updated"] == "2020-01-01T00:00:00"


class TestWindow:
    def test_default_starts_monday_minus_1w_spans_8w(self):
        # 2026-08-15 는 토요일 → 그 주 월요일 8-10, −1주 = 8-03
        s, e = roadmap.window("0", today="2026-08-15")
        assert s == datetime.date(2026, 8, 3)
        assert (e - s).days == 7 * roadmap.WEEKS

    def test_offset_and_garbage(self):
        s0, _ = roadmap.window("0", today="2026-08-15")
        s2, _ = roadmap.window("2", today="2026-08-15")
        assert (s2 - s0).days == 14
        sg, _ = roadmap.window("abc", today="2026-08-15")
        assert sg == s0  # 비정수는 0 취급

    def test_extreme_offset_clamped_not_overflow(self):
        # 리뷰 Minor — 극단 off 가 OverflowError 로 페이지를 오류 카드로 접었다
        s_big, _ = roadmap.window("999999999", today="2026-08-15")
        s_cap, _ = roadmap.window("1000", today="2026-08-15")
        assert s_big == s_cap
        s_neg, _ = roadmap.window("-999999999", today="2026-08-15")
        s_ncap, _ = roadmap.window("-1000", today="2026-08-15")
        assert s_neg == s_ncap


class TestPosPct:
    S = datetime.date(2026, 8, 3)
    E = datetime.date(2026, 9, 28)  # 8주

    def test_in_window(self):
        assert roadmap.pos_pct("2026-08-03", self.S, self.E) == 0.0
        mid = roadmap.pos_pct("2026-08-31", self.S, self.E)
        assert 49.9 < mid < 50.1

    def test_out_of_window_and_garbage_none(self):
        assert roadmap.pos_pct("2026-08-02", self.S, self.E) is None
        assert roadmap.pos_pct("2026-09-28", self.S, self.E) is None  # end 미포함
        assert roadmap.pos_pct("쓰레기", self.S, self.E) is None
        assert roadmap.pos_pct("", self.S, self.E) is None
        assert roadmap.pos_pct(None, self.S, self.E) is None


class TestBarPcts:
    S = datetime.date(2026, 8, 3)
    E = datetime.date(2026, 9, 28)  # 8주

    def test_spanning_bar_clamped_to_window(self):
        # 리뷰 Minor — 창을 가로지르는 긴 마일스톤이 통째로 사라지면 안 된다
        left, right = roadmap._bar_pcts("2026-07-01", "2026-12-01",
                                        self.S, self.E)
        assert (left, right) == (0.0, 100.0)

    def test_partial_overlap(self):
        left, right = roadmap._bar_pcts("2026-07-01", "2026-08-10",
                                        self.S, self.E)
        assert left == 0.0 and 12.4 < right < 12.6  # 7일/56일

    def test_no_overlap_or_garbage_none(self):
        assert roadmap._bar_pcts("2026-06-01", "2026-07-01",
                                 self.S, self.E) is None
        assert roadmap._bar_pcts("2026-10-01", "2026-11-01",
                                 self.S, self.E) is None
        assert roadmap._bar_pcts("쓰레기", "2026-08-10", self.S, self.E) is None
        assert roadmap._bar_pcts(None, "2026-08-10", self.S, self.E) is None
        assert roadmap._bar_pcts("2026-08-10", "2026-08-10",
                                 self.S, self.E) is None  # 역순·동일 거부


class TestNextIssue:
    def test_skips_hold_and_done_takes_first(self):
        rows = [{"state": "done"}, {"state": "hold"},
                {"state": "doing", "id": 7}, {"state": "open", "id": 8}]
        assert roadmap.next_issue(rows)["id"] == 7

    def test_empty(self):
        assert roadmap.next_issue([]) is None
        assert roadmap.next_issue([{"state": "hold"}]) is None


class TestUnassignedDated:
    def test_excludes_linked_dateless_done(self):
        conn = _conn()
        pid = tracker.project_create(conn, "p1", "P1")
        linked = _mk(conn, "linked", due="2026-09-01")
        assert tracker.set_issue_projects(conn, linked, [pid]) is True
        dateless = _mk(conn, "dateless")
        done = _mk(conn, "done", due="2026-09-01")
        tracker.update(conn, done, state="done")
        want = _mk(conn, "want", promised="2026-09-02")
        ids = [r["id"] for r in tracker.unassigned_dated_issues(conn)]
        assert want in ids
        assert linked not in ids and dateless not in ids and done not in ids

    def test_empty_string_date_is_not_dated(self):
        conn = _conn()
        a = _mk(conn, "a")
        conn.execute("UPDATE issue SET due='' WHERE id=?", (a,))
        conn.commit()
        assert a not in [r["id"] for r in tracker.unassigned_dated_issues(conn)]


class TestRenderPage:
    def test_empty_db_renders(self):
        html = roadmap.render_page("0")
        assert "로드맵" in html
        assert "진행 중 프로젝트가 없다" in html

    def test_lane_next_and_markers(self):
        conn = _conn()
        pid = tracker.project_create(conn, "p1", "프젝1")
        a = _mk(conn, "다음일감")
        assert tracker.set_issue_projects(conn, a, [pid]) is True
        today = tracker.today_str()
        assert tracker.milestone_add(conn, pid, "데모", today) is not None
        conn.close()
        html = roadmap.render_page("0")
        assert "프젝1" in html and "다음일감" in html
        assert 'class="ms"' in html          # 마일스톤 마커
        assert 'class="todayline"' in html   # 오늘 세로선
        assert "다음" in html and "arrow_right_alt" in html

    def test_hold_only_project_says_none(self):
        conn = _conn()
        pid = tracker.project_create(conn, "p2", "프젝2")
        h = _mk(conn, "보류중", state="hold")
        assert tracker.set_issue_projects(conn, h, [pid]) is True
        conn.close()
        assert "(없음)" in roadmap.render_page("0")

    def test_unassigned_lane_only_when_present(self):
        assert "프로젝트 없음" not in roadmap.render_page("0")
        conn = _conn()
        _mk(conn, "떠돌이", due=tracker.today_str())
        conn.close()
        assert "프로젝트 없음" in roadmap.render_page("0")

    def test_bad_milestone_date_isolated(self):
        # 마커 단위 격리 — 쓰레기 날짜가 화면을 죽이면 안 된다
        conn = _conn()
        pid = tracker.project_create(conn, "p3", "프젝3")
        conn.execute("INSERT INTO project_milestone(project_id,label,due)"
                     " VALUES(?,?,?)", (pid, "깨진일정", "not-a-date"))
        conn.commit()
        conn.close()
        html = roadmap.render_page("0")
        assert "프젝3" in html  # 레인은 산다


class TestWiring:
    def test_subnav_has_roadmap(self):
        import ui
        assert ("/roadmap", "로드맵") in [(p, l) for p, l, _ic
                                           in ui.SUBNAV["/issues"]]
        assert ui.GROUP.get("/roadmap") == "/issues"

    def test_safe_back_allows_roadmap(self):
        import issues
        assert issues.safe_back("/roadmap") == "/roadmap"

    def test_console_routes_roadmap(self):
        # 배선 소스 스캔 — do_GET 안 분기는 핸들러 테스트가 못 닿는다(리뷰 I1
        # 기법). 주석 줄은 걷어낸다 — 주석 언급이 assert 를 통과시키면 가짜다.
        import inspect
        import console
        src = "\n".join(l for l in inspect.getsource(console).splitlines()
                        if not l.strip().startswith("#"))
        assert '"/roadmap"' in src and "roadmap.render_page" in src


class TestHandleNext:
    def test_success_redirects_back(self):
        import issues
        conn = _conn()
        a = _mk(conn, "a")
        conn.execute("UPDATE issue SET rank=NULL")   # 이슈 #189 4항 전제 정리
        conn.commit()
        conn.close()
        code, body, loc = issues.handle_next(a, {"back": ["/roadmap"]})
        assert (code, loc) == (200, "/roadmap")
        conn = _conn()
        assert tracker.get(conn, a)["rank"] == 1

    def test_failure_is_a_page_not_redirect(self):
        # 302 로 접으면 "안 바뀐 순서"가 성공처럼 보인다
        import issues
        conn = _conn()
        d = _mk(conn, "d", state="done")
        conn.close()
        code, body, loc = issues.handle_next(d, {})
        assert loc == "" and "지정 못 함" in body

    def test_detail_shows_button_only_open_doing(self):
        import issues
        conn = _conn()
        a = _mk(conn, "열린것")
        d = _mk(conn, "끝난것", state="done")
        conn.close()
        _, html_open = issues.render_issue_detail("tok", a)
        _, html_done = issues.render_issue_detail("tok", d)
        assert f"/issues/{a}/next" in html_open
        assert f"/issues/{d}/next" not in html_done

    def test_parse_issue_path_accepts_next(self):
        # 라이브 404 실측(2026-08-15) — elif 배선·핸들러가 다 있어도
        # parse_issue_path 의 액션 화이트리스트에 빠지면 (None,"") → 404.
        # 핸들러 직접 호출·소스 스캔 둘 다 이 함수를 안 지나는 사각이었다.
        import console
        assert console.parse_issue_path("/issues/35/next") == (35, "next")
        # 반대면 — 기존 액션·거부 규칙은 그대로
        assert console.parse_issue_path("/issues/35/state") == (35, "state")
        assert console.parse_issue_path("/issues/35/nope") == (None, "")

    def test_console_post_next_routed_inside_token_guard(self):
        # else 폴백은 handle_update 라, elif 누락이면 next 폼에 없는
        # title/body/state 가 빈 값으로 덮어써진다(spec trip-wire). 그리고
        # "파일 어딘가"가 아니라 **_token_ok 블록 안**이어야 한다(독립 리뷰
        # I2 — 토큰 검사 밖으로 리팩토링돼도 초록이면 가짜 그물이다). do_POST
        # 를 최상위 분기 단위로 쪼개는 방식은 test_console 의
        # _post_routes_with_token_check 와 같은 기법.
        # 이슈 #737 — next 는 동작 표가 고른다: 표 호출이 토큰 검사 뒤이고,
        # 표가 next 를 handle_next 로 보내는지(실제로 불러) 잰다.
        from helpers import issue_action_dispatch, issue_actions_after_token_check
        assert issue_actions_after_token_check()
        assert issue_action_dispatch("next") == ["handle_next"]


# ── 로드맵의 이슈 참조 링크(이슈 #715 작업 6) ───────────────────────────
#
# 일정(마일스톤) 이름은 자유 문장이라 `#N` 이 산다. 막대 위 마커의 `title=`
# 속성은 그대로 둔다 — 속성 안에는 앵커를 넣을 수 없다.

def test_milestone_label_links_existing_refs_only():
    conn = _conn()
    iid = _mk(conn, "기준")
    gone = iid + 9999
    pid = tracker.project_create(conn, "proj-a", "프로젝트")
    tracker.set_issue_projects(conn, iid, [pid])
    tracker.milestone_add(conn, pid, f"1차 #{iid} · #{gone}",
                          tracker.today_str())
    conn.commit()
    conn.close()
    html = roadmap.render_page(token="tok")
    assert f'<a href="/issues/{iid}">#{iid}</a>' in html
    assert f"/issues/{gone}" not in html
    assert f"#{gone}" in html
