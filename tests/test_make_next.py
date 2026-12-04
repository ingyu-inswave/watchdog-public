"""다음으로 올리기(`tracker.make_next`·`issues.handle_next`, 이슈 #35) — 로드맵이 걷히며 옛 `test_roadmap.py` 에서 옮겼다(#2348 판 3).

DB 는 conftest 가 임시 파일로 격리.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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
        # 주면 「다음」만 바뀌고 /issues 는 그대로인 어긋남이 된다.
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


class TestHandleNext:
    def test_success_redirects_back(self):
        import issues
        conn = _conn()
        a = _mk(conn, "a")
        conn.execute("UPDATE issue SET rank=NULL")   # 이슈 #189 4항 전제 정리
        conn.commit()
        conn.close()
        code, body, loc = issues.handle_next(a, {"back": ["/plan"]})
        assert (code, loc) == (200, "/plan")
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
