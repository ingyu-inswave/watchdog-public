"""이슈 #142 — 관제소 개선요건 4종.

① 이슈 목록 행 메뉴(⋯ meatballs): 상태 전환·다음으로·고정을 상세 없이.
② 세션 예약 발사: 폼 launch_at → launch_sched 박제, batch tick 이 발사.
③ 댓글·결정 로그 통합: 다중행 입력 + 수정·삭제.
④ 메뉴 순서: 사용 빈도 실측 재배치(연관쌍 유지).
"""
import batch
import console
import issues
import tracker
import ui
from helpers import LiveConsole, inline_assets


def _conn():
    return tracker.connect()


def _mk(conn, title="이슈", **kw):
    return tracker.create(conn, title, size=kw.pop("size", "M"), **kw)


# ── ① 행 메뉴(⋯) ───────────────────────────────────────────────────────

def test_row_menu_states_next_pin():
    conn = _conn()
    iid = _mk(conn, "메뉴대상")
    conn.close()
    html = issues.render_issues_page("tok")
    assert '<details class="rowmenu">' in html
    assert "more_horiz" in html
    # 현재 상태(open)는 항목에서 빠지고 나머지 셋 + 다음으로 + 고정이 선다.
    assert f'action="/issues/{iid}/state"' in html
    assert 'value="doing"' in html and 'value="hold"' in html
    assert 'value="done"' in html
    menu = html[html.index('<details class="rowmenu">'):]
    menu = menu[:menu.index("</details>")]
    assert 'value="open"' not in menu
    assert f'action="/issues/{iid}/next"' in html
    assert f'action="/issues/{iid}/pin"' in html


def test_row_menu_done_row_offers_reopen_not_next():
    """완료 행 메뉴: 열림·진행·보류는 서고 [다음으로]는 없다(handle_next 가
    done 을 거절한다 — 거절될 항목은 안 낸다)."""
    conn = _conn()
    iid = _mk(conn, "끝난것")
    tracker.update(conn, iid, state="done")
    conn.close()
    # 완료 행은 「완료」 거르기에서 행으로 선다(기본 목록은 「완료」 줄 하나 — 이슈 #2344 판단 35)
    html = issues.render_issues_page("tok", state="done")
    menu = html[html.index('<details class="rowmenu">'):]
    menu = menu[:menu.index("</details>")]
    assert 'value="open"' in menu and 'value="doing"' in menu
    assert f'action="/issues/{iid}/next"' not in menu


def test_row_menu_absent_in_merge_mode():
    """병합 모드는 큰 <form> 안이라 메뉴의 <form> 이 중첩되면 HTML 위반 —
    체크박스만 남고 메뉴는 안 선다(전이 버튼과 같은 이유)."""
    conn = _conn()
    _mk(conn, "병합후보")
    conn.close()
    html = issues.render_issues_page("tok", merge=True)
    form_i = html.index('action="/issues/merge-launch"')
    form_end = html.index("</form>", form_i)
    assert '<details class="rowmenu">' not in html[form_i:form_end]


def test_row_menu_js_and_css_present():
    conn = _conn()
    _mk(conn, "행")
    conn.close()
    html = inline_assets(issues.render_issues_page("tok"))
    assert "window._rowmenu" in html          # 바깥 탭 닫기·하나만 열림
    assert ".rowmenu .rmenu{" in html         # 드롭다운 스타일


# ── ② 세션 예약 발사 ───────────────────────────────────────────────────

def _launch_form(prompt="", **kw):
    form = {"token": ["tok"], "prompt": [prompt],
            "model": ["opus"], "effort": ["-"], "ctx_max": ["70"]}
    for k, v in kw.items():
        form[k] = [v]
    return form


# 예약 발사 UI·핸들러(옛 test_schedule_*·test_fire_launch_scheds_*·
# test_launch_cancel_keeps_back·test_parse_issue_path_launch_cancel)는
# 이슈 #354 에서 기능 자체가 접혀 함께 걷어냈다 — 실사용 0행이라 issues.py
# 의 폼·분기(handle_launch_cancel 포함)와 batch.py 의 tick 호출을 뺐다
# (launch_sched 표·tracker.py CRUD 는 남겼다). 아래 test_cancel_scoped_to_issue
# 는 tracker.py 함수를 직접 재는 테스트라(UI 를 안 거친다) 그대로 남는다.


def test_cancel_scoped_to_issue():
    """다른 이슈 상세에서 온 sid 로는 취소가 안 된다 — lid/sid 는 전역
    일련번호라 이슈 경계를 안 걸면 남의 예약이 지워진다."""
    conn = _conn()
    a = _mk(conn, "갑")
    b = _mk(conn, "을")
    sid = tracker.launch_sched_add(conn, a, "2999-01-02T09:30")
    assert tracker.launch_sched_cancel(conn, b, sid) is False
    assert len(tracker.launch_scheds_pending(conn, a)) == 1
    conn.close()


def test_log_crlf_normalized_on_intake():
    conn = _conn()
    iid = _mk(conn, "댓글이슈")
    conn.close()
    issues.handle_log(iid, {"token": ["tok"],
                            "text": ["첫 줄\r\n둘째 줄"]})
    conn = _conn()
    assert tracker.logs(conn, iid)[0]["text"] == "첫 줄\n둘째 줄"
    lid = tracker.logs(conn, iid)[0]["id"]
    conn.close()
    issues.handle_log_edit(iid, lid, {"token": ["tok"],
                                      "text": ["고침\r\n두 줄"]})
    conn = _conn()
    assert tracker.logs(conn, iid)[0]["text"] == "고침\n두 줄"
    conn.close()


def test_immediate_launch_unaffected_without_launch_at(monkeypatch):
    """예약 발사가 접힌(이슈 #354) 뒤에도 즉시 발사 경로는 그대로다(회귀
    방지). 함수 이름은 옛 계약 시절 그대로 뒀다 — 여전히 "폼에 예약 관련
    필드가 없어도 발사가 된다"는 같은 회귀를 지킨다."""
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda *a, **kw: ("i9x1", 0, "backgrounded · abcd1234"))
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    conn = _conn()
    iid = _mk(conn, "즉시")
    conn.close()
    code, _b, loc = issues.handle_session_launch(iid, _launch_form())
    assert code == 200 and loc == f"/issues/{iid}"
    conn = _conn()
    assert tracker.launch_scheds_pending(conn, iid) == []
    assert len(tracker.sessions_for(conn, iid)) == 1
    conn.close()


# ── ③ 댓글·결정 로그 통합 ──────────────────────────────────────────────

def test_log_card_renamed_multiline_input_and_render():
    conn = _conn()
    iid = _mk(conn, "댓글이슈")
    tracker.add_log(conn, iid, "첫 줄\n둘째 줄")
    conn.close()
    code, html = issues.render_issue_detail("tok", iid)
    assert code == 200
    # 로그 목록은 시간순 타임라인으로 접혔고(이슈 #1081) 쓰는 자리는 작성칸 첫 탭이다
    assert 'aria-label="시간순 기록"' in html and "댓글·결정 기록" in html
    assert "첫 줄<br>둘째 줄" in html                 # 다중행 렌더
    add = html[html.index(f'action="/issues/{iid}/log"'):]
    assert "<textarea" in add[:add.index("</form>")]  # 입력도 다중행


def test_log_edit_form_and_update():
    conn = _conn()
    iid = _mk(conn, "댓글이슈")
    lid = tracker.add_log(conn, iid, "원문")
    conn.close()
    code, html = issues.render_issue_detail("tok", iid, editlog=lid)
    assert code == 200
    assert f'action="/issues/{iid}/log/{lid}/edit"' in html
    assert f'action="/issues/{iid}/log/{lid}/delete"' in html
    assert ">원문</textarea>" in html
    code, _b, loc = issues.handle_log_edit(
        iid, lid, {"token": ["tok"], "text": ["고친 글"]})
    assert loc == f"/issues/{iid}#log{lid}"
    conn = _conn()
    assert tracker.logs(conn, iid)[0]["text"] == "고친 글"
    conn.close()


def test_log_edit_empty_keeps_and_returns_to_form():
    conn = _conn()
    iid = _mk(conn, "댓글이슈")
    lid = tracker.add_log(conn, iid, "원문")
    conn.close()
    code, _b, loc = issues.handle_log_edit(
        iid, lid, {"token": ["tok"], "text": ["  "]})
    assert f"editlog={lid}" in loc                    # 삭제로 안 뭉갠다
    conn = _conn()
    assert tracker.logs(conn, iid)[0]["text"] == "원문"
    conn.close()


def test_log_delete_and_issue_scoping():
    conn = _conn()
    a = _mk(conn, "갑")
    b = _mk(conn, "을")
    lid = tracker.add_log(conn, a, "갑의 기록")
    # 다른 이슈 경계 — 을 상세에서 갑의 로그를 못 지운다.
    assert tracker.log_delete(conn, b, lid) is False
    assert tracker.log_update(conn, b, lid, "탈취") is False
    conn.close()
    code, _b2, loc = issues.handle_log_delete(a, lid, {"token": ["tok"]})
    assert loc == f"/issues/{a}"
    conn = _conn()
    assert tracker.logs(conn, a) == []
    conn.close()


def test_parse_log_path():
    assert console.parse_log_path("/issues/5/log/12/edit") == (5, 12, "edit")
    assert console.parse_log_path("/issues/5/log/12/delete") == (5, 12, "delete")
    assert console.parse_log_path("/issues/5/log/12") == (None, None, "")
    assert console.parse_log_path("/issues/5/log") == (None, None, "")
    assert console.parse_log_path("/issues/5/log/12/zap") == (None, None, "")
    assert console.parse_log_path("/issues/²/log/12/edit") == (None, None, "")
    assert console.parse_log_path("/issues/5/log/²/edit") == (None, None, "")


def test_routes_pass_through_live_console(monkeypatch):
    """라우트를 **지나가며** 잰다(LiveConsole 계약) — 파서만 재면 do_POST 의
    분기 누락(catch-all 이 handle_update 로 떨어져 title/body 를 빈 값으로
    덮어쓰는 사고 유형)이 초록으로 남는다.

    launch-cancel 경유 구간(옛 예약 취소 라우트)은 이슈 #354 에서 기능이
    접히며 뺐다 — `parse_issue_path` 허용목록에서도 빠져 이제 그 경로는
    (None, "") 이다(console.py 주석 참고)."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    iid = _mk(conn, "라우트대상")
    lid = tracker.add_log(conn, iid, "원문")
    conn.close()
    with LiveConsole() as c:
        st, loc, _b = c.post(f"/issues/{iid}/log/{lid}/edit",
                             {"text": "고침"}, token="tok")
        assert st == 302 and loc.endswith(f"#log{lid}")
        st, body = c.get(f"/issues/{iid}?editlog={lid}")
        assert st == 200 and f"/log/{lid}/delete" in body
        st, loc, _b = c.post(f"/issues/{iid}/log/{lid}/delete", {},
                             token="tok")
        assert st == 302
        # 토큰 없는 수정·삭제는 403 — 상태를 안 바꾼다.
        st, _loc, _b = c.post(f"/issues/{iid}/log/{lid}/edit",
                              {"text": "x"})
        assert st == 403
    conn = _conn()
    # delete 가 정말 지웠다.
    assert all(e["id"] != lid for e in tracker.logs(conn, iid))
    # 제목·본문이 빈 값으로 덮이지 않았다(catch-all trip-wire).
    assert tracker.get(conn, iid)["title"] == "라우트대상"
    conn.close()


# ── ④ 메뉴 순서 ────────────────────────────────────────────────────────

def test_subnav_frequency_order_with_pairs():
    """빈도 실측 순서(2026-08-27 ops.log) — 달력은 일정의 보기가 됐다(#2348 판 3) — 인접 계약은 풀렸다.
    첫 칸은 그룹 대표(NAV 경로).

    머지 큐·워크트리 인접 계약은 이슈 #354 에서 깨졌다 — `/work` 를 접으며
    사라졌다. 뒤이은 짝(머지 큐·판정)도 판정을 되접으며 사라졌다 — 지금
    머지 큐 뒤는 코드다(test_codeview 가 그 계약을 진다)."""
    paths = [p for p, _l, _ic in ui.SUBNAV["/issues"]]
    assert paths[0] == "/issues"
    assert "/calendar" not in paths      # 달력은 일정의 보기다(이슈 #2348 판 3)
    assert "/projects" not in paths      # 프로젝트는 메뉴 칸이 없다(이슈 #2348 판 2)
    assert "/sessions" not in paths      # 세션 목록은 서브탭 칸이 없다(이슈 #2417 판단 3·28)
    assert paths[1] == "/talk"           # 「대화」는 「이슈」 바로 뒤다(이슈 #20544 설계서)
    assert paths.index("/plan") == 3     # 기술지원은 「대화」 다음 칸이다(이슈 #20243 판단 5, #20544 로 한 칸 밀림)
    # 머지 큐·판정 짝은 판정을 되접으며 풀렸다 — 지금 짝은 머지 큐·코드다.
    assert "/roadmap" not in paths       # 로드맵은 걷혔다(이슈 #2348 판 3)
    # AI 세션·메모는 이슈 #354 에서 각각 판정·인박스로 흡수되며 빠졌고,
    # 그 판정마저 접혀 지금 AI 세션 목록은 이슈로 간다.
    m = [p for p, _l, _ic in ui.SUBNAV["/docs"]]
    assert m == ["/meetings", "/docs"]
