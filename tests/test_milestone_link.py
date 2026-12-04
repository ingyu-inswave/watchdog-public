"""이슈↔마일스톤 연결(이슈 #36) — 저장 계약·불변식·잔여 건수·화면 반영.

spec: specs/2026-08-15-roadmap-followup-design.md. DB 는 conftest 가 격리한다.

불변식이 이 파일의 중심이다: **연결된 마일스톤의 프로젝트는 그 이슈에 연결돼
있어야 한다**. 깨지면 마일스톤 잔여 건수가 무관한 이슈를 세어, 화면이 "이
일정까지 n건 남았다"고 거짓말한다.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import issues  # noqa: E402
import projects  # noqa: E402
import roadmap  # noqa: E402
import tracker  # noqa: E402


def _d(days):
    """오늘 + days 의 ISO 날짜. **픽스처 날짜는 절대값으로 박지 마라**(이슈 #121,
    2026-09-01 실측) — "1차"=2026-09-01 로 박혀 있던 날, 달력이 그 날짜에
    도달하자 `today_str()` 로 만든 "임박" 과 같은 날이 돼 다음 일정 선택이
    동률로 1차에 가며 알약 단언이 빨강이 됐고, 이튿날부터는 1차가 과거가
    돼 "다음" 이 통째로 바뀐다. 오늘 기준으로 만들면 어느 날 돌려도 같다."""
    return (datetime.date.today() + datetime.timedelta(days=days)).isoformat()


M1_DUE = _d(7)    # 다음 일정 — 창(8주) 안, 오늘보다 뒤(오늘 날짜 일정과 동률 없음)
M2_DUE = _d(70)   # 창 밖(창 끝은 이번 주 월요일 + 7주) — 연결 0건 일정


def _fixture(conn, *, link=True):
    """프로젝트 1 + 마일스톤 2 + 이슈 1(기본은 프로젝트 연결까지)."""
    pid = tracker.project_create(conn, "p1", "프젝1")
    m1 = tracker.milestone_add(conn, pid, "1차", M1_DUE)
    m2 = tracker.milestone_add(conn, pid, "2차", M2_DUE)
    iid = tracker.create(conn, "일감", size="M")
    if link:
        assert tracker.set_issue_projects(conn, iid, [pid]) is True
    return pid, m1, m2, iid


class TestSetIssueMilestones:
    def test_links_and_replaces_whole(self):
        conn = tracker.connect()
        _pid, m1, m2, iid = _fixture(conn)
        assert tracker.set_issue_milestones(conn, iid, [m1]) is True
        assert [m["id"] for m in tracker.milestones_of_issue(conn, iid)] == [m1]
        # 전체 교체 — 두 번째 저장이 첫 연결을 남기지 않는다
        assert tracker.set_issue_milestones(conn, iid, [m2]) is True
        assert [m["id"] for m in tracker.milestones_of_issue(conn, iid)] == [m2]
        assert tracker.set_issue_milestones(conn, iid, []) is True
        assert tracker.milestones_of_issue(conn, iid) == []
        conn.close()

    def test_rejects_milestone_of_unlinked_project(self):
        """불변식의 핵심 — 프로젝트를 안 붙인 이슈엔 그 일정을 못 건다."""
        conn = tracker.connect()
        _pid, m1, _m2, iid = _fixture(conn, link=False)
        assert tracker.set_issue_milestones(conn, iid, [m1]) is False
        assert tracker.milestones_of_issue(conn, iid) == []
        conn.close()

    def test_rejects_garbage_and_missing_whole(self):
        conn = tracker.connect()
        _pid, m1, _m2, iid = _fixture(conn)
        assert tracker.set_issue_milestones(conn, iid, [m1]) is True
        # 한 값이라도 틀리면 통째 거부 — 부분 적용 금지(set_issue_projects 계약)
        assert tracker.set_issue_milestones(conn, iid, ["x"]) is False
        assert tracker.set_issue_milestones(conn, iid, [99999]) is False
        assert tracker.set_issue_milestones(conn, iid, [m1, 99999]) is False
        assert [m["id"] for m in tracker.milestones_of_issue(conn, iid)] == [m1]
        conn.close()

    def test_duplicate_ids_are_deduped_not_crashed(self):
        """중복 체크가 담긴 제출(조작·이중 클릭) — dedup 이 없으면
        IntegrityError 로 떨어져 '연결은 저장하지 못했다'가 뜬다(리뷰 부수)."""
        conn = tracker.connect()
        _pid, m1, _m2, iid = _fixture(conn)
        assert tracker.set_issue_milestones(conn, iid, [m1, m1, str(m1)]) is True
        assert [m["id"] for m in tracker.milestones_of_issue(conn, iid)] == [m1]
        conn.close()

    def test_form_pool_is_linked_projects_only(self):
        conn = tracker.connect()
        pid, m1, m2, iid = _fixture(conn)
        other = tracker.project_create(conn, "p2", "프젝2")
        tracker.milestone_add(conn, other, "남의일정", _d(11))
        pool = tracker.milestones_for_issue_form(conn, iid)
        assert [m["id"] for m in pool] == [m1, m2]
        assert all(m["project_id"] == pid for m in pool)
        conn.close()


class TestPrune:
    def test_unlinking_project_drops_its_milestone_links(self):
        conn = tracker.connect()
        _pid, m1, _m2, iid = _fixture(conn)
        assert tracker.set_issue_milestones(conn, iid, [m1]) is True
        assert tracker.set_issue_projects(conn, iid, []) is True
        assert tracker.milestones_of_issue(conn, iid) == []
        conn.close()

    def test_other_projects_links_survive_unlinking_one(self):
        conn = tracker.connect()
        pid, m1, _m2, iid = _fixture(conn)
        p2 = tracker.project_create(conn, "p2", "프젝2")
        m3 = tracker.milestone_add(conn, p2, "저쪽1차", _d(16))
        assert tracker.set_issue_projects(conn, iid, [pid, p2]) is True
        assert tracker.set_issue_milestones(conn, iid, [m1, m3]) is True
        assert tracker.set_issue_projects(conn, iid, [p2]) is True
        assert [m["id"] for m in tracker.milestones_of_issue(conn, iid)] == [m3]
        conn.close()

    def test_milestone_delete_drops_links(self):
        conn = tracker.connect()
        pid, m1, _m2, iid = _fixture(conn)
        assert tracker.set_issue_milestones(conn, iid, [m1]) is True
        assert tracker.milestone_delete(conn, pid, m1) is True
        # 연결 행을 **직접** 센다 — milestones_of_issue 는 project_milestone
        # 과 join 하므로 마일스톤 행이 지워진 순간 고아 연결이 남아 있어도
        # [] 를 낸다. 그것만 보면 프룬을 통째로 지워도 통과하는 vacuous
        # 단언이다(리뷰 I4, 변이로 확인 — 이슈 삭제 쪽과 같은 형태였다).
        assert conn.execute("SELECT COUNT(*) c FROM issue_milestone"
                            ).fetchone()["c"] == 0
        assert tracker.milestones_of_issue(conn, iid) == []
        conn.close()

    def test_project_delete_drops_links(self):
        conn = tracker.connect()
        pid, m1, _m2, iid = _fixture(conn)
        assert tracker.set_issue_milestones(conn, iid, [m1]) is True
        assert tracker.project_delete(conn, pid) is True
        assert tracker.milestones_of_issue(conn, iid) == []
        assert conn.execute("SELECT COUNT(*) c FROM issue_milestone"
                            ).fetchone()["c"] == 0
        conn.close()

    def test_issue_delete_drops_links(self):
        conn = tracker.connect()
        pid, m1, _m2, iid = _fixture(conn)
        assert tracker.set_issue_milestones(conn, iid, [m1]) is True
        assert tracker.delete(conn, iid) is True
        # 연결 행을 **직접** 센다 — milestone_open_counts 는 issue 행을 join
        # 하므로 고아 연결이 남아 있어도 {} 를 낸다. 그것만 보면 프룬을 통째로
        # 지워도 통과하는 vacuous 단언이다(리뷰 I4/M1, 변이로 확인).
        assert conn.execute("SELECT COUNT(*) c FROM issue_milestone"
                            ).fetchone()["c"] == 0
        assert tracker.milestone_open_counts(conn, pid) == {}
        conn.close()

    def test_delete_of_other_projects_milestone_keeps_its_links(self):
        """짝이 어긋난 삭제 제출(pid=A, mid=B 소유)이 B 의 연결을 건드리면 안
        된다 — 리뷰 C1(재현됨): 가드 없는 무조건 DELETE 는 False 를 반환하며
        다른 프로젝트의 살아 있는 연결을 전멸시켰다."""
        conn = tracker.connect()
        pa = tracker.project_create(conn, "pa", "A")
        pb = tracker.project_create(conn, "pb", "B")
        mb = tracker.milestone_add(conn, pb, "B1차", _d(7))
        iid = tracker.create(conn, "일감", size="M")
        assert tracker.set_issue_projects(conn, iid, [pb]) is True
        assert tracker.set_issue_milestones(conn, iid, [mb]) is True
        assert tracker.milestone_delete(conn, pa, mb) is False
        assert [m["id"] for m in tracker.milestones_of_issue(conn, iid)] == [mb]
        assert tracker.milestone_open_counts(conn, pb) == {mb: 1}
        conn.close()


class TestOpenCounts:
    def test_counts_open_only_and_omits_unlinked(self):
        conn = tracker.connect()
        pid, m1, _m2, iid = _fixture(conn)
        b = tracker.create(conn, "둘째", size="M")
        assert tracker.set_issue_projects(conn, b, [pid]) is True
        assert tracker.set_issue_milestones(conn, iid, [m1]) is True
        assert tracker.set_issue_milestones(conn, b, [m1]) is True
        assert tracker.milestone_open_counts(conn, pid) == {m1: 2}
        tracker.update(conn, b, state="done")
        # 완료는 잔여가 아니다. 연결 0건인 2차는 **키 자체가 없다**(0건과
        # '아직 안 엮음'을 화면이 구분해야 한다)
        assert tracker.milestone_open_counts(conn, pid) == {m1: 1}
        conn.close()

    def test_all_done_keeps_key_at_zero(self):
        """'다 끝냄'과 '아직 안 엮음'은 다른 상태다(spec 결정 5, 리뷰 I1).
        전자는 키가 0 으로 **남아야** 화면이 '잔여 0건'을 낼 수 있다."""
        conn = tracker.connect()
        pid, m1, m2, iid = _fixture(conn)
        assert tracker.set_issue_milestones(conn, iid, [m1]) is True
        tracker.update(conn, iid, state="done")
        counts = tracker.milestone_open_counts(conn, pid)
        assert counts == {m1: 0}          # 연결 있고 전부 완료 → 0 으로 남는다
        assert m2 not in counts           # 연결 0건 → 키 자체가 없다
        conn.close()

    def test_screens_tell_done_apart_from_unlinked(self):
        conn = tracker.connect()
        _pid, m1, _m2, iid = _fixture(conn)
        assert tracker.set_issue_milestones(conn, iid, [m1]) is True
        tracker.update(conn, iid, state="done")
        conn.close()
        html = projects.render_project_detail("t", "p1")
        # **알약을 세지 낱말을 세지 마라.** `html.count("잔여")` 로 셌더니 CSS·JS
        # 주석에 그 낱말이 들어간 날 가짜 빨강이 떴다(2026-08-21, 이슈 #149 —
        # 주석도 페이지에 실린다). "부재를 재는 그물은 데이터에 물든다"의
        # 처방 그대로, 범위를 **광고하는 자리**(렌더된 알약)로 좁힌다.
        assert '<span class="pill idle">잔여 0건</span>' in html   # 다 끝낸 1차
        assert html.count('">잔여 ') == 1   # 안 엮은 2차엔 아무것도 안 붙는다

    def test_scoped_to_project(self):
        conn = tracker.connect()
        pid, m1, _m2, iid = _fixture(conn)
        p2 = tracker.project_create(conn, "p2", "프젝2")
        assert tracker.set_issue_milestones(conn, iid, [m1]) is True
        assert tracker.milestone_open_counts(conn, p2) == {}
        conn.close()


class TestNextMilestoneOf:
    def test_pure_picks_first_not_past(self):
        ms = [{"id": 1, "due": "2026-01-01"}, {"id": 2, "due": "2026-09-01"},
              {"id": 3, "due": "2026-10-01"}]
        assert projects.next_milestone_of(ms, "2026-08-15")["id"] == 2
        assert projects.next_milestone_of(ms, "2026-09-01")["id"] == 2  # 당일
        assert projects.next_milestone_of(ms, "2026-11-01") is None
        assert projects.next_milestone_of([], "2026-08-15") is None


class TestScreens:
    def test_project_detail_shows_remaining(self):
        conn = tracker.connect()
        _pid, m1, _m2, iid = _fixture(conn)
        assert tracker.set_issue_milestones(conn, iid, [m1]) is True
        conn.close()
        html = projects.render_project_detail("t", "p1")
        assert "잔여 1건" in html
        # 연결 0건인 2차엔 안 붙는다
        assert "잔여 0건" not in html

    def test_issue_form_has_milestone_boxes_only_when_pool(self):
        conn = tracker.connect()
        _pid, _m1, _m2, iid = _fixture(conn, link=False)
        conn.close()
        _code, html = issues.render_issue_detail("t", iid)
        assert 'name="milestone_ids"' not in html
        conn = tracker.connect()
        assert tracker.set_issue_projects(
            conn, iid, [tracker.project_get(conn, "p1")["id"]]) is True
        conn.close()
        _code, html = issues.render_issue_detail("t", iid)
        assert 'name="milestone_ids"' in html and "1차" in html

    def test_update_roundtrip_and_detail_line(self):
        conn = tracker.connect()
        pid, m1, _m2, iid = _fixture(conn)
        conn.close()
        # 편집 폼은 프로젝트 체크박스를 늘 함께 싣는다 — 이 순서(프로젝트 먼저,
        # 일정 뒤)여야 같은 제출에서 방금 켠 프로젝트의 일정이 통과한다
        code, _body, loc = issues.handle_update(
            iid, {"title": ["일감"], "state": ["open"], "prio": ["normal"],
                  "project_ids": [str(pid)], "milestone_ids": [str(m1)],
                  "back": ["/issues"]})
        assert code == 200 and loc == "/issues"
        conn = tracker.connect()
        assert [m["id"] for m in tracker.milestones_of_issue(conn, iid)] == [m1]
        conn.close()
        _code, html = issues.render_issue_detail("t", iid)
        # 상세 **일정 줄**의 고유 마크업으로 짚는다 — `"1차" in html` 은 편집
        # 폼 체크박스 라벨이 같은 문자열을 내므로 줄을 통째로 지워도 통과한다
        # (리뷰 I4, 변이로 확인).
        assert f'일정 ◆ 1차 {M1_DUE}' in html

    def test_update_links_project_and_milestone_in_one_submit(self):
        """프로젝트를 지금 켜면서 그 일정을 함께 고른 제출도 통과해야 한다."""
        conn = tracker.connect()
        pid, m1, _m2, iid = _fixture(conn, link=False)
        conn.close()
        code, _body, loc = issues.handle_update(
            iid, {"title": ["일감"], "state": ["open"], "prio": ["normal"],
                  "project_ids": [str(pid)], "milestone_ids": [str(m1)],
                  "back": ["/issues"]})
        assert code == 200 and loc == "/issues"
        conn = tracker.connect()
        assert [m["id"] for m in tracker.milestones_of_issue(conn, iid)] == [m1]
        conn.close()

    def test_update_rejects_milestone_of_unlinked_project(self):
        """프로젝트 체크를 끄면서 그 일정을 함께 낸 제출 — 조용한 성공 금지."""
        conn = tracker.connect()
        _pid, m1, _m2, iid = _fixture(conn)
        conn.close()
        code, body, loc = issues.handle_update(
            iid, {"title": ["일감"], "state": ["open"], "prio": ["normal"],
                  "project_ids": [], "milestone_ids": [str(m1)],
                  "back": ["/issues"]})
        assert code == 200 and loc == ""
        assert "일정 연결은 저장하지 못했다" in body
        conn = tracker.connect()
        assert tracker.milestones_of_issue(conn, iid) == []
        conn.close()

    def test_both_link_failures_are_reported_together(self):
        """프로젝트 실패가 일정 실패를 가리면 안 된다(리뷰 I2, 재현됨) —
        예전엔 proj 분기가 먼저 return 해 일정 실패를 한 글자도 안 내면서
        '나머지 항목은 저장했다'고 말했다."""
        conn = tracker.connect()
        pid, m1, _m2, iid = _fixture(conn)
        assert tracker.set_issue_milestones(conn, iid, [m1]) is True
        # 사용자가 폼을 열어 둔 사이 다른 세션이 프로젝트를 통째로 지웠다
        # (issues.py 가 이미 인정하는 시나리오). 폼은 아직 P·M 을 담고 있다.
        assert tracker.project_delete(conn, pid) is True
        conn.close()
        code, body, loc = issues.handle_update(
            iid, {"title": ["일감"], "state": ["open"], "prio": ["normal"],
                  "project_ids": [str(pid)],       # 사라진 프로젝트 → proj 실패
                  "milestone_ids": [str(m1)],      # 사라진 일정   → 일정 실패
                  "back": ["/issues"]})
        assert code == 200 and loc == ""
        # 둘 다 이름이 나와야 한다 — "연결은 저장하지 못했다"만 보면 한쪽만
        # 낸 옛 판도 통과한다
        assert "프로젝트 · 일정 연결은 저장하지 못했다" in body


class TestRoadmapReuse:
    def test_lane_shows_remaining_pill(self):
        conn = tracker.connect()
        pid, _m1, _m2, iid = _fixture(conn)
        near = tracker.milestone_add(conn, pid, "임박", tracker.today_str())
        assert tracker.set_issue_milestones(conn, iid, [near]) is True
        conn.close()
        html = roadmap.render_page("0")
        # 두 자리를 **따로** 단언한다 — `'잔여 1건' in html` 하나로는 마커
        # title(`· 잔여 1건`)에 포함돼, 알약을 통째로 지워도 통과하는 vacuous
        # 단언이 된다(리뷰 I4, 변이로 확인).
        assert '<span class="pill idle">잔여 1건</span>' in html   # 알약
        assert '· 잔여 1건' in html                                # 마커 title
        assert "잔여 0건" not in html  # 창 밖 일정은 연결 0건 — 아무것도 안 붙음

    def test_next_link_carries_back(self):
        conn = tracker.connect()
        _fixture(conn)
        conn.close()
        assert "?back=/roadmap" in roadmap.render_page("0")

    def test_milestones_read_once_per_lane(self, monkeypatch):
        """레인당 milestones() 2회 조회 회수(이슈 #36 소소) — 회귀 방지."""
        conn = tracker.connect()
        _fixture(conn)
        conn.close()
        calls = []
        real = tracker.milestones
        monkeypatch.setattr(tracker, "milestones",
                            lambda c, p: (calls.append(p), real(c, p))[1])
        roadmap.render_page("0")
        assert len(calls) == 1


class TestBackParam:
    def test_detail_forms_use_given_back(self):
        conn = tracker.connect()
        iid = tracker.create(conn, "일감", size="M")
        conn.close()
        _code, html = issues.render_issue_detail("t", iid, back="/roadmap")
        assert 'value="/roadmap"' in html and 'value="/issues"' not in html

    def test_unknown_back_folds_to_issues(self):
        conn = tracker.connect()
        iid = tracker.create(conn, "일감", size="M")
        conn.close()
        _code, html = issues.render_issue_detail("t", iid,
                                                 back="https://evil.example")
        assert "evil.example" not in html and 'value="/issues"' in html

    def test_log_keeps_back_on_the_detail_url(self):
        """로그 한 줄이 복귀 경로를 지우면 안 된다 — 목적지는 여전히 그 이슈
        상세지만 `?back=` 을 달고 간다(리뷰 Minor)."""
        conn = tracker.connect()
        iid = tracker.create(conn, "일감", size="M")
        conn.close()
        _c, _b, loc = issues.handle_log(iid, {"text": ["결정"],
                                              "back": ["/roadmap"]})
        assert loc == f"/issues/{iid}?back=/roadmap"
        # 기본값(/issues)일 땐 군더더기를 안 붙인다
        _c, _b, loc = issues.handle_log(iid, {"text": ["결정2"]})
        assert loc == f"/issues/{iid}"

    def test_console_route_actually_passes_back(self):
        """실사용 경로(`/issues/<id>?back=`)의 배선 — 단위 테스트는
        render_issue_detail 을 직접 부르므로 console 배선을 지워도 통과한다
        (리뷰 I4, 변이로 확인). 라우팅이 Handler 메서드 안이라 소스로 강제한다
        (test_console 의 `_post_routes_with_token_check` 와 같은 기법)."""
        src = open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "console.py"), encoding="utf-8").read()
        call = src.split("issues.render_issue_detail(", 1)[1][:300]
        assert "back=" in call and 'q.get("back")' in call
