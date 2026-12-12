import os, re, subprocess, sys, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import tracker
import issues
import ui
from helpers import fake_sessions, inline_assets, launch_from_registry


@pytest.fixture(autouse=True)
def _tmp_db(tmp_path, monkeypatch):
    """라이브 ~/.watchdog/tracker.db 를 절대 건드리지 않는다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))


def test_safe_back_allows_only_known_paths():
    """돌아갈 곳을 폼이 정하되 임의 URL 이면 오픈 리다이렉트가 된다."""
    assert issues.safe_back("/") == "/"
    assert issues.safe_back("/issues") == "/issues"
    assert issues.safe_back("https://evil.example/x") == "/issues"
    assert issues.safe_back("") == "/issues"
    assert issues.safe_back("//evil.example") == "/issues"
    assert issues.safe_back(None) == "/issues"


def test_safe_back_calendar_query_keeps_window():
    """이슈 #189 8항 — 달력 완료/재개 토글이 창(view·off·src)을 유지한 채
    돌아온다. 쿼리는 경로가 BACKS 그대로일 때만, 문자 집합 안에서만 산다."""
    assert (issues.safe_back("/plan?view=week&off=2")
            == "/plan?view=week&off=2")
    assert (issues.safe_back("/plan?view=day&off=-3&src=issue%2Cdone")
            == "/plan?view=day&off=-3&src=issue%2Cdone")
    # 옛 달력 주소는 BACKS 에서 빠졌다(#2348 판 3) — 접힌 곳이라 이슈 목록으로 접힌다
    assert issues.safe_back("/calendar?view=week") == "/issues"
    # 경로가 BACKS 밖이면 쿼리가 있어도 접힌다
    assert issues.safe_back("/evil?x=1") == "/issues"
    # 문자 집합 밖(마크업·슬래시)은 접힌다 — 값 주입이 링크로 살지 못하게
    assert issues.safe_back('/plan?view="><script>') == "/issues"
    assert issues.safe_back("/plan?back=//evil.example") == "/issues"


def test_create_then_listed():
    code, _body, loc = issues.handle_create({"title": ["새 일"], "back": ["/"]})
    # 302 에 방금 담긴 id 를 싣는다 — 화면이 토스트로 '담겼다'를 말할 재료.
    assert (code, loc) == (200, "/?added=1")
    html = issues.render_issues_page("TOK")
    assert "새 일" in html


def test_create_double_tap_within_window_yields_one_row():
    """같은 제목 연타(10초 안)는 이슈를 한 건만 만든다 — 무피드백 시절 연타가
    중복 이슈를 만들던 실사용 결함(2026-08-14)의 서버측 최종선. 두 번째 제출도
    같은 id 의 added 로 302 — 사용자 눈엔 '한 번 담김'만 남는다."""
    _, _, loc1 = issues.handle_create({"title": ["연타"], "back": ["/"]})
    _, _, loc2 = issues.handle_create({"title": ["연타"], "back": ["/"]})
    assert loc1 == loc2 == "/?added=1"
    conn = tracker.connect()
    rows = tracker.list_issues(conn)
    conn.close()
    assert len(rows) == 1


def test_create_different_title_not_deduped():
    issues.handle_create({"title": ["일 하나"], "back": ["/"]})
    issues.handle_create({"title": ["일 둘"], "back": ["/"]})
    conn = tracker.connect()
    rows = tracker.list_issues(conn)
    conn.close()
    assert len(rows) == 2


def test_create_same_title_after_window_makes_new_row(monkeypatch):
    """가드 창(10초)이 지나면 같은 제목도 새 이슈다 — 창이 안 닫히면 같은 제목의
    정당한 재등록이 영영 막힌다."""
    issues.handle_create({"title": ["반복 업무"], "back": ["/"]})
    real_time = tracker.time.time
    monkeypatch.setattr(tracker.time, "time", lambda: real_time() + 11)
    _, _, loc = issues.handle_create({"title": ["반복 업무"], "back": ["/"]})
    assert loc == "/?added=2"
    conn = tracker.connect()
    rows = tracker.list_issues(conn)
    conn.close()
    assert len(rows) == 2


def test_issues_page_added_renders_toast():
    issues.handle_create({"title": ["토스트 확인"], "back": ["/issues"]})
    html = issues.render_issues_page("TOK", added=1)
    assert 'class="toast"' in html and 'href="/issues/1"' in html
    assert 'class="toast"' not in issues.render_issues_page("TOK")


def test_create_blank_title_no_row():
    issues.handle_create({"title": ["   "], "back": ["/issues"]})
    assert "아직 이슈가 없다" in issues.render_issues_page("TOK")


def test_title_is_escaped():
    """회의록 STT 를 거쳐 외부 발언이 제목에 들어온다 — 이스케이프가 토큰 방어선."""
    issues.handle_create({"title": ["<script>alert(1)</script>"],
                          "back": ["/issues"]})
    html = issues.render_issues_page("TOK")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_tag_chip_is_escaped():
    issues.handle_create({"title": ["x"], "tags": ["<img src=x onerror=1>"],
                          "back": ["/issues"]})
    html = issues.render_issues_page("TOK")
    assert "<img src=x" not in html


def test_detail_escapes_and_renders_body():
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", body="# 머리말\n\n본문 <b>x</b>", size="M")
    conn.close()
    code, html = issues.render_issue_detail("TOK", iid)
    assert code == 200
    # md_html 은 '#' 를 <h3> 로 낸다(2026-08-11 실측 — <h1> 아님)
    assert "<h3>머리말</h3>" in html
    assert "<b>x</b>" not in html      # 본문 안 HTML 은 escape-first 로 죽는다
    assert "&lt;b&gt;x&lt;/b&gt;" in html


def test_detail_404_for_missing():
    code, html = issues.render_issue_detail("TOK", 99999)
    assert code == 404
    assert "없는 이슈" in html


def test_state_change():
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    conn.close()
    code, _b, loc = issues.handle_state(iid, {"state": ["done"], "back": ["/"]})
    assert (code, loc) == (200, "/")
    conn = tracker.connect()
    assert tracker.get(conn, iid)["state"] == "done"
    conn.close()


def test_state_rejects_unknown_value():
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    conn.close()
    issues.handle_state(iid, {"state": ["deleted"], "back": ["/"]})
    conn = tracker.connect()
    assert tracker.get(conn, iid)["state"] == "open"
    conn.close()


def test_update_fields():
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    conn.close()
    issues.handle_update(iid, {"title": ["고친 제목"], "body": ["내용"],
                               "state": ["doing"], "prio": ["high"],
                               "tags": ["회의, 알파"], "due": ["2026-08-20"],
                               "today_on": [""], "back": ["/issues"]})
    conn = tracker.connect()
    got = tracker.get(conn, iid)
    conn.close()
    assert got["title"] == "고친 제목"
    assert got["tags"] == "회의,알파"
    assert got["due"] == "2026-08-20"
    assert got["today_on"] is None
    assert got["prio"] == "high"


def test_delete():
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    conn.close()
    code, _b, loc = issues.handle_delete(iid, {"back": ["/issues"]})
    assert (code, loc) == (200, "/issues")
    conn = tracker.connect()
    assert tracker.get(conn, iid) is None
    conn.close()


def test_filter_chips_reflect_selection():
    conn = tracker.connect()
    tracker.create(conn, "열린 것", size="M")
    tracker.create(conn, "진행 것", state="doing", size="M")
    conn.close()
    html = issues.render_issues_page("TOK", state="doing")
    assert "진행 것" in html
    assert "열린 것" not in html


def test_rows_carry_token_and_back():
    conn = tracker.connect()
    tracker.create(conn, "x", size="M")
    conn.close()
    html = issues.render_issues_page("TOK")
    assert 'value="TOK"' in html          # 상태 변경 폼에 서버 주입 토큰
    assert 'name="back" value="/issues?view=list"' in html   # 맨 /issues 는 작업 흐름(#1082)


def test_no_meta_refresh_on_list():
    conn = tracker.connect()
    tracker.create(conn, "x", size="M")
    conn.close()
    assert 'http-equiv="refresh"' not in issues.render_issues_page("TOK")


def test_blank_title_update_warns_instead_of_silent_302():
    """조용히 302 하면 사용자는 '고쳐졌다'고 믿는다 — 제목이 안 바뀐 걸 말해야 한다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "원래 제목", size="M")
    conn.close()
    code, body, loc = issues.handle_update(iid, {"title": [""], "body": ["새 본문"],
                                                 "state": ["open"], "prio": ["normal"],
                                                 "back": ["/issues"]})
    assert loc == ""                      # 302 로 삼키지 않는다
    assert "제목은 비울 수 없다" in body
    conn = tracker.connect()
    got = tracker.get(conn, iid)
    conn.close()
    assert got["title"] == "원래 제목"
    assert got["body"] == "새 본문"       # 나머지는 저장됐다


def test_rows_carry_token_and_back_in_state_form():
    """이전 판의 이 테스트는 quick_form 만으로 충족돼, 상태변경 폼에서 토큰·back 을
    통째로 빼도 초록이었다(리뷰 I4 변이로 실증). 행 렌더만 따로 검사한다."""
    rows = [{"id": 7, "title": "x", "state": "open", "prio": "normal",
             "tags": "", "due": None}]
    html = issues.issue_rows(rows, "TOK", "/")
    assert 'action="/issues/7/state"' in html
    assert 'name="token" value="TOK"' in html
    assert 'name="back" value="/"' in html


def test_detail_form_escapes_attribute_context():
    """value="…" 안에서 따옴표가 살아 있으면 속성이 닫히고 핸들러가 붙는다.

    본문 문맥과 방어선이 다르다 — 여기서 재는 것은 '문자열이 없는지'가 아니라
    '따옴표가 엔티티가 되어 속성을 못 닫는지'다(ui.esc 는 quote=True)."""
    conn = tracker.connect()
    iid = tracker.create(conn, 'x" onfocus=alert(1) autofocus="',
                         tags='y" onmouseover=alert(2) z="', size="M")
    conn.close()
    _code, html = issues.render_issue_detail("TOK", iid)
    assert 'value="x&quot; onfocus=alert(1) autofocus=&quot;"' in html
    assert 'value="y&quot; onmouseover=alert(2) z=&quot;"' in html
    assert 'autofocus=""' not in html          # 속성이 열리지 않았다


def test_detail_escapes_source_url_context():
    """출처 링크의 href 도 속성 문맥이다 — DB 를 cron·Claude 세션도 쓴다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "x", source='s" onclick=alert(1) z="',
                         source_url='/m" onclick=alert(2) z="', size="M")
    conn.close()
    _code, html = issues.render_issue_detail("TOK", iid)
    assert 'href="/m&quot; onclick=alert(2) z=&quot;"' in html
    assert '<a href="/m" onclick=' not in html


def test_filter_chip_urlencodes_tag():
    """태그에 & 나 # 이 있으면 날 문자열 링크는 끊긴다."""
    conn = tracker.connect()
    tracker.create(conn, "x", tags="a&b", size="M")
    conn.close()
    html = issues.render_issues_page("TOK")
    assert "tag=a%26b" in html


def _lock_db(monkeypatch):
    """DB 락을 흉내낸다 — 셋(콘솔·Claude 세션·cron)이 쓰는 구조의 실제 실패 모드."""
    import sqlite3 as _s

    def boom(*a, **kw):
        raise _s.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", boom)


def test_create_reports_db_lock_instead_of_500(monkeypatch):
    """락이 blanket except 로 500 이 되면 폰에서 친 입력이 302 도 없이 사라진다."""
    _lock_db(monkeypatch)
    _code, body, loc = issues.handle_create({"title": ["x"], "back": ["/"]})
    assert loc == ""
    assert "저장하지 못했다" in body and "database is locked" in body


def test_update_reports_db_lock(monkeypatch):
    _lock_db(monkeypatch)
    _code, body, loc = issues.handle_update(1, {"title": ["x"], "back": ["/"]})
    assert loc == "" and "저장하지 못했다" in body


def test_state_reports_db_lock(monkeypatch):
    _lock_db(monkeypatch)
    _code, body, loc = issues.handle_state(1, {"state": ["done"], "back": ["/"]})
    assert loc == "" and "저장하지 못했다" in body


def test_delete_reports_db_lock(monkeypatch):
    _lock_db(monkeypatch)
    _code, body, loc = issues.handle_delete(1, {"back": ["/"]})
    assert loc == "" and "저장하지 못했다" in body


def test_update_of_missing_issue_is_not_silent_302():
    """다른 세션이 지운 이슈를 저장하면 아무것도 안 써진다 — 302 는 성공과
    구분되지 않아 공들여 쓴 본문이 조용히 사라진다(리뷰 2R I-1)."""
    _code, body, loc = issues.handle_update(99999, {"title": ["x"],
                                                    "state": ["open"],
                                                    "prio": ["normal"],
                                                    "back": ["/issues"]})
    assert loc == ""
    assert "저장하지 못했다" in body
    assert "다른 세션이 지웠을 수 있다" in body


def test_update_with_bad_state_says_nothing_saved():
    """허용 목록 밖 state 면 update 가 전부 거부한다 — '나머지는 저장했다'는
    거짓말이 되면 안 된다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "원래", body="원래 본문", size="M")
    conn.close()
    _code, body, loc = issues.handle_update(iid, {"title": ["새 제목"],
                                                  "body": ["새 본문"],
                                                  "state": ["deleted"],
                                                  "prio": ["normal"],
                                                  "back": ["/issues"]})
    assert loc == "" and "저장하지 못했다" in body
    conn = tracker.connect()
    got = tracker.get(conn, iid)
    conn.close()
    assert got["body"] == "원래 본문"      # 실제로 아무것도 안 바뀌었다


def test_warning_pages_offer_a_way_out():
    """폰에서 경고 페이지가 막다른 길이면 하단 nav 로만 빠져나온다."""
    _code, body, _loc = issues.handle_update(99999, {"title": ["x"],
                                                     "state": ["open"],
                                                     "prio": ["normal"],
                                                     "back": ["/issues"]})
    assert 'href="/issues/99999"' in body


def test_source_url_must_be_internal_path():
    """esc 는 javascript: 를 못 막는다 — 스킴 자체를 거른다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "x", source="s",
                         source_url="javascript:alert(1)", size="M")
    conn.close()
    _code, html = issues.render_issue_detail("TOK", iid)
    assert "javascript:" not in html


def test_source_url_external_allowlist():
    conn = tracker.connect()
    ok = tracker.create(conn, "m", source="mail:<a@b>",
                        source_url="https://mail.google.com/mail/u/0/#search/x", size="M")
    bad = tracker.create(conn, "j", source="mail:<c@d>",
                         source_url="javascript:alert(1)", size="M")
    html_ok = issues.render_issue_detail("t", ok)[1]
    html_bad = issues.render_issue_detail("t", bad)[1]
    assert 'href="https://mail.google.com/' in html_ok
    assert 'href="javascript:' not in html_bad


def test_detail_form_has_new_fields():
    conn = tracker.connect()            # autouse _tmp_db 픽스처가 임시 DB 보장(실측)
    iid = tracker.create(conn, "x", kind="dated", promised="2026-08-20", size="M")
    code, html = issues.render_issue_detail("tok", iid)[:2]
    for name in ("kind", "requester", "channel", "promised", "size"):
        assert f'name="{name}"' in html
    assert 'name="promised" value="2026-08-20"' in html.replace("'", '"') or \
           'value="2026-08-20"' in html


def test_handle_log_appends_and_redirects():
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    code, body, loc = issues.handle_log(iid, {"text": ["팀장 확인"], "token": ["t"]})
    assert loc == f"/issues/{iid}"
    assert tracker.logs(conn, iid)[0]["text"] == "팀장 확인"
    code, body, loc = issues.handle_log(iid, {"text": ["  "], "token": ["t"]})
    assert loc == f"/issues/{iid}"      # 빈 로그는 무동작 302
    # 무동작이 "302 만 맞고 실제로는 뭔가 썼다"가 아님을 로그 개수로 확인한다 —
    # 리뷰 지적: loc 만 보면 빈 텍스트가 진짜 DB 를 안 건드렸는지는 증명 못 한다.
    logs = tracker.logs(conn, iid)
    assert len(logs) == 1 and logs[0]["text"] == "팀장 확인"


def test_kind_chip_filter_passthrough():
    conn = tracker.connect()
    tracker.create(conn, "급한", kind="urgent", size="M")
    tracker.create(conn, "보통", size="M")
    html = issues.render_issues_page("tok", kind="urgent")
    assert "급한" in html and "보통" not in html


def test_all_chip_not_active_when_kind_filter_set():
    """kind 필터가 걸리면 "전체" 칩은 꺼져야 한다 — 리뷰 지적(Important):
    `not state and not tag`만으로는 kind="urgent" 에서 "전체"와 "긴급"이
    동시에 `chip on`으로 뜬다. class 속성을 각 앵커별로 따로 떼어 확인한다
    (부분일치로는 긴급 칩의 'on'이 전체 칩 검사에도 우연히 걸릴 수 있다)."""
    conn = tracker.connect()
    tracker.create(conn, "급한", kind="urgent", size="M")
    html = issues.render_issues_page("tok", kind="urgent")
    all_chip = re.search(r'<a class="([^"]*)"[^>]*>(?:<span class="msr" aria-hidden="true">check</span>)?전체</a>', html)
    urgent_chip = re.search(r'<a class="([^"]*)"[^>]*>(?:<span class="msr" aria-hidden="true">check</span>)?긴급</a>', html)
    assert all_chip is not None and urgent_chip is not None
    assert "on" not in all_chip.group(1).split()
    assert "on" in urgent_chip.group(1).split()


# ── Task 7: 세션 발사(빌더·wrapper·카드·핸들러) ────────────────────────────

def test_session_prompt_contains_core_fields():
    conn = tracker.connect()
    iid = tracker.create(conn, "로그인 수정", body="본문", tags="SiteB",
                         kind="dated", due="2026-08-20", size="M")
    p = issues.session_prompt(tracker.get(conn, iid))
    for frag in (f"#{iid}", "로그인 수정", "본문", "SiteB", "기한", "2026-08-20",
                 f"/issues/{iid}"):
        assert frag in p


def test_session_prompt_dashes_for_missing_optional_fields():
    """spec 템플릿: 없는 값(태그·마감·약속일)은 '-'. 부류는 kind 기본값
    normal → KIND_LABEL['일반']."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목만", size="M")
    p = issues.session_prompt(tracker.get(conn, iid))
    conn.close()
    assert "부류: 일반" in p
    assert "태그: -" in p
    assert "마감: -" in p
    assert "약속일: -" in p


def test_session_prompt_injects_decision_logs_between_meta_and_instr():
    """발사 전 결정 로그가 프롬프트에 실린다(이슈 #10 복기) — 최근이 위,
    위치는 이슈 URL 줄과 지침 사이."""
    conn = tracker.connect()
    iid = tracker.create(conn, "일", body="본문", size="M")
    tracker.add_log(conn, iid, "처리 방향: A안으로 간다")
    tracker.add_log(conn, iid, "B안은 기각")
    row = tracker.get(conn, iid)
    conn.close()
    p = issues.session_prompt(row)
    assert "결정 로그(최근이 위)" in p
    assert "처리 방향: A안으로 간다" in p
    assert p.index("B안은 기각") < p.index("처리 방향: A안으로 간다")  # 최근이 위
    assert p.index(f"/issues/{iid}") < p.index("결정 로그") < p.index("## 지침")


def test_session_prompt_no_logs_keeps_prompt_unchanged():
    """로그 없는 이슈는 결정 로그 절 자체가 없다 — 종전 문구 보존은
    test_projects 의 바이트 동일 계약이 고정하고, 여기선 절 부재만 잰다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "일", body="본문", size="M")
    row = tracker.get(conn, iid)
    conn.close()
    assert "결정 로그" not in issues.session_prompt(row)


def test_session_prompt_logs_capped_with_remainder_count():
    conn = tracker.connect()
    iid = tracker.create(conn, "일", size="M")
    for i in range(issues.PROMPT_LOG_MAX + 2):
        tracker.add_log(conn, iid, f"결정 {i}")
    row = tracker.get(conn, iid)
    conn.close()
    p = issues.session_prompt(row)
    assert "(외 2건 — 이슈 페이지 참조)" in p
    assert "결정 0" not in p                      # 오래된 초과분은 빠진다
    assert f"결정 {issues.PROMPT_LOG_MAX + 1}" in p  # 최신은 실린다


def test_session_prompt_log_newlines_folded_to_spaces():
    """로그 텍스트의 개행이 불릿 행 구조를 깨지 않는다 — CLI 경유
    (issue-close 요약 등) 다줄 입력 방어."""
    conn = tracker.connect()
    iid = tracker.create(conn, "일", size="M")
    tracker.add_log(conn, iid, "첫 줄\n둘째 줄")
    row = tracker.get(conn, iid)
    conn.close()
    p = issues.session_prompt(row)
    assert "첫 줄 둘째 줄" in p


def test_detail_has_launch_card_prefilled_and_model_select():
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", body="본문", size="M")
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    assert 'name="prompt"' in html
    assert 'name="model"' in html
    assert f'action="/issues/{iid}/session"' in html
    assert f"관제소 이슈 #{iid}" in html        # session_prompt 기본값 프리필
    assert '<option value="opus" selected>' in html   # model 기본값 opus
    # effort select(이슈 #45) — 기본 '-'(지정 안 함), 값 목록은 CLI 계약에서 파생
    assert 'name="effort"' in html
    assert '<option value="-" selected>' in html
    assert '<option value="max">' in html
    # 권한 확인 생략 체크박스 — 기본 off(checked 가 아니어야 한다)
    assert 'name="skip_perms"' in html
    assert 'name="skip_perms" value="1" checked' not in html
    # 폰 알림 opt-in 체크박스(스펙 2026-08-17 D) — 기본 off
    assert 'name="notify"' in html
    assert 'name="notify" value="1" checked' not in html


def test_launch_form_has_notify_checkbox():
    conn = tracker.connect()
    iid = tracker.create(conn, "작업", size="M")
    row = tracker.get(conn, iid)
    html = issues.launch_fold("tok", row, issues.manual_launch_opts(conn, iid, row))   # 머리 줄 아래 접이(이슈 #1487)
    conn.close()
    assert 'name="notify"' in html


def test_detail_lists_prior_sessions_as_plain_text():
    """이번 task 는 이름·시각만 텍스트로 나열 — 링크·배지·send/kill 은 Task 8."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-run", "sid-abc")
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    assert "subexec-i1x1-run" in html


def test_detail_session_row_marks_skip_perms():
    """skip_perms 세션은 행에 ⚠ 표시가 뜬다(#45 리뷰 Minor — DB 박제만으로는
    위험 플래그로 도는 세션이 화면에서 안 보인다). 양 상태: 일반 발사엔 없다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", bg_id="deadbee1")
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    # 세션 칸 행만 본다 — 머리 줄 옵션 줄·접이도 같은 낱말을 쓴다(이슈 #1487 결정 23)
    details = re.findall(r'<div class="row-detail">.*?</div>', html)
    assert details and not any("권한 확인 생략" in d for d in details)
    conn = tracker.connect()
    tracker.add_session(conn, iid, "subexec-i1x2-b", bg_id="deadbee2",
                        skip_perms=1)
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    details = re.findall(r'<div class="row-detail">.*?</div>', html)
    assert any('<b class="danger">권한 확인 생략</b>' in d for d in details) and "⚠" not in "".join(details)


def test_detail_launch_card_empty_sessions_shows_placeholder():
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    assert "아직 띄운 세션이 없다" in html


def test_handle_session_launch_missing_issue_404():
    code, _body, loc = issues.handle_session_launch(99999, {"token": ["t"]})
    assert code == 404 and loc == ""


def test_handle_session_launch_success_records_session_and_redirects(monkeypatch, tmp_path):
    conn = tracker.connect()
    cwd = launch_from_registry(monkeypatch, conn, tmp_path)      # 발사 자리는 등록 저장소(이슈 #1155)
    iid = tracker.create(conn, "제목", body="본문", size="M", tags="repo:edge")  # 꼬리표 없는 이슈는 「안 정함」(이슈 #20179 판 2)
    conn.close()
    captured = {}
    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False, perm_mode=None, issue_id=None):
        captured.update(prompt=prompt, seq=seq, cwd=cwd, model=model,
                        once=once, display=display)
        return (f"subexec-{seq}-x", 0, f"backgrounded · 0a1b2c3{len(seq)} · x")
    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run_claude)
    # pf_force=1 — 본문만 있고 이정표가 없는 이슈는 프리플라이트 인터스티셜이
    # 먼저 뜬다(이슈 #107 5항). 이 테스트의 관심사는 발사 배선이라 지나간다.
    code, _body, loc = issues.handle_session_launch(
        iid, {"prompt": ["커스텀 프롬프트"], "model": ["sonnet"], "token": ["t"],
              "pf_force": ["1"]})
    assert (code, loc) == (200, f"/issues/{iid}")
    # 프롬프트 = 폼 입력 + 컨텍스트 예산·후속 인계 지침 꼬리(이슈 #30 — 발사
    # 시점에 옵션값으로 덧붙는다. 전문 일치 단언은 그래서 접두 일치로 바꿨다).
    assert captured["prompt"].startswith("커스텀 프롬프트")
    assert "## 예산\n- 컨텍스트 사용량이" in captured["prompt"]
    assert captured["seq"] == f"i{iid}x1"
    # display = "#N K회 <이슈 제목>" — claude agents 목록 노출 이름(발사 즉시 식별, 이슈 #1208).
    # seq 는 DB 라벨로만 남는다
    assert captured["display"] == f"#{iid} 1회 제목"
    assert captured["cwd"] == cwd
    assert captured["model"] == "sonnet"
    assert captured["once"] is False
    conn = tracker.connect()
    rows = tracker.sessions_for(conn, iid)
    conn.close()
    assert len(rows) == 1
    assert rows[0]["tmux"] == f"subexec-{captured['seq']}-x"
    # 실행 키는 발사 출력에서 읽은 bg id 다(uuid 를 미리 박던 방식 폐기)
    assert rows[0]["bg_id"] == "0a1b2c34"


def test_handle_session_launch_uses_session_prompt_when_form_blank(monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", body="본문", size="M")
    row = tracker.get(conn, iid)
    conn.close()
    captured = {}
    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False, perm_mode=None, issue_id=None):
        captured["prompt"] = prompt
        return (f"subexec-{seq}-x", 0, f"backgrounded · 0a1b2c3{len(seq)} · x")
    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run_claude)
    # pf_force=1 — 인터스티셜을 지나 발사 배선만 잰다(이슈 #107 5항).
    issues.handle_session_launch(iid, {"prompt": [""], "token": ["t"],
                                       "pf_force": ["1"]})
    # 기본 프롬프트 + 예산·인계 지침 꼬리(이슈 #30) — 접두는 종전과 동일해야 한다.
    assert captured["prompt"].startswith(issues.session_prompt(row))
    assert "## 예산\n- 컨텍스트 사용량이" in captured["prompt"]


def test_handle_session_launch_bad_model_falls_back_to_opus(monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    captured = {}
    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False, perm_mode=None, issue_id=None):
        captured["model"] = model
        return (f"subexec-{seq}-x", 0, f"backgrounded · 0a1b2c3{len(seq)} · x")
    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run_claude)
    issues.handle_session_launch(iid, {"model": ["gpt5"], "token": ["t"]})
    assert captured["model"] == "opus"


def test_handle_session_launch_dash_model_means_no_model_flag(monkeypatch):
    """model="-"(기본 모델)는 dispatch.run_claude(model=None) 으로 간다 —
    claude_run.build_argv 가 None 을 '-' 로 접어 --model 플래그를 안 붙인다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    captured = {}
    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False, perm_mode=None, issue_id=None):
        captured["model"] = model
        return (f"subexec-{seq}-x", 0, f"backgrounded · 0a1b2c3{len(seq)} · x")
    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run_claude)
    issues.handle_session_launch(iid, {"model": ["-"], "token": ["t"]})
    assert captured["model"] is None


def _capture_launch(monkeypatch, captured):
    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False, perm_mode=None, issue_id=None):
        captured.update(effort=effort, skip_perms=skip_perms,
                        perm_mode=perm_mode, prompt=prompt)
        return (f"subexec-{seq}-x", 0, f"backgrounded · 0a1b2c3{len(seq)} · x")
    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run_claude)


def test_handle_session_launch_effort_and_skip_perms_flow_and_record(monkeypatch):
    """effort·skip_perms(이슈 #45) — dispatch 로 흐르고 DB 에 박제된다(박제는
    후속 자동 이어발사의 승계 원본이라, 안 남기면 사슬이 옵션을 잃는다)."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    captured = {}
    _capture_launch(monkeypatch, captured)
    issues.handle_session_launch(
        iid, {"effort": ["xhigh"], "skip_perms": ["1"], "token": ["t"]})
    assert captured["effort"] == "xhigh"
    assert captured["skip_perms"] is True
    conn = tracker.connect()
    row = tracker.sessions_for(conn, iid)[0]
    conn.close()
    assert row["effort"] == "xhigh" and row["skip_perms"] == 1


def test_handle_session_launch_effort_defaults_and_bad_value(monkeypatch):
    """effort 미지정·허용 목록 밖 → None(플래그 없음). 발사가 값 검증 때문에
    막히면 안 된다(model 폴백과 같은 계약 — build_argv 의 ValueError 까지 못
    간다)."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    captured = {}
    _capture_launch(monkeypatch, captured)
    issues.handle_session_launch(iid, {"token": ["t"]})
    assert captured["effort"] is None
    captured.clear()
    _capture_launch(monkeypatch, captured)
    issues.handle_session_launch(iid, {"effort": ["ultra"], "token": ["t"]})
    assert captured["effort"] is None


def test_handle_session_launch_skip_perms_off_by_default(monkeypatch):
    """위험 플래그 양 상태 — 체크 안 하면(폼 키 자체가 안 온다) 반드시 꺼진다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    captured = {}
    _capture_launch(monkeypatch, captured)
    issues.handle_session_launch(iid, {"token": ["t"]})
    assert captured["skip_perms"] is False
    conn = tracker.connect()
    row = tracker.sessions_for(conn, iid)[0]
    conn.close()
    # '지정 안 함'의 저장 sentinel 은 ''(옛 행과 동일) — 폼의 '-' 는 add_session 이 접는다
    assert row["skip_perms"] == 0 and row["effort"] == ""


def test_handle_session_launch_perm_mode_plan_flow_record_and_prompt(monkeypatch):
    """권한 모드 plan(이슈 #197) — dispatch 로 흐르고 DB 에 박제되며, 프롬프트
    꼬리가 설계 전용 지침으로 바뀐다(구현 전제 꼬리가 그대로면 세션이 모드와
    지침 사이에서 헷갈린다). skip_perms 와 함께 오면 plan 이 이긴다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    captured = {}
    _capture_launch(monkeypatch, captured)
    issues.handle_session_launch(
        iid, {"perm_mode": ["plan"], "skip_perms": ["1"], "token": ["t"]})
    assert captured["perm_mode"] == "plan"
    assert captured["skip_perms"] is False
    assert "설계까지만" in captured["prompt"]
    assert "issue-followup" not in captured["prompt"]
    conn = tracker.connect()
    row = tracker.sessions_for(conn, iid)[0]
    conn.close()
    assert row["perm_mode"] == "plan" and row["skip_perms"] == 0
    _code, html = issues.render_issue_detail("tok", iid)
    assert "plan(설계만)" in html


def test_handle_session_launch_perm_mode_default_and_bad_value(monkeypatch):
    """양 상태 — 미지정('-'·키 없음)·허용 밖 값은 None(플래그 없음)이고 꼬리는
    구현 전제 그대로다. 발사가 값 검증 때문에 막히면 안 된다(effort 와 같은
    계약)."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    for form in ({"token": ["t"]}, {"perm_mode": ["-"], "token": ["t"]},
                 {"perm_mode": ["bypassPermissions"], "token": ["t"]}):
        captured = {}
        _capture_launch(monkeypatch, captured)
        issues.handle_session_launch(iid, form)
        assert captured["perm_mode"] is None, form
        assert "설계까지만" not in captured["prompt"]
    conn = tracker.connect()
    assert all(r["perm_mode"] == "" for r in tracker.sessions_for(conn, iid))
    conn.close()


def test_auto_launch_perm_mode_explicit_only_not_inherited(monkeypatch):
    """_auto_launch 의 perm_mode 는 **명시 인자**로만 들어온다(예약 발사). 부모
    세션 행(`last`)에 plan 이 박혀 있어도 승계하지 않는다 — plan 은 '이
    이슈는 설계까지만' 이라 후속·다음 판으로 번지면 사람이 구현하려고 연
    이슈가 설계 세션으로 뜬다(독립 리뷰). 양 상태를 한 테스트에서 본다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    monkeypatch.setattr(issues, "_launch_agents", lambda: [])
    last = {"ctx_max": 70, "model": "opus", "effort": "-", "skip_perms": 1,
            "perm_mode": "plan", "notify": 0}
    captured = {}
    _capture_launch(monkeypatch, captured)
    conn = tracker.connect()
    line = issues._auto_launch(conn, iid, last, auto_next=False,
                               why="예약 발사(t)", perm_mode="plan")
    row = tracker.sessions_for(conn, iid)[0]
    conn.close()
    assert line.startswith("launched"), line
    assert captured["perm_mode"] == "plan" and captured["skip_perms"] is False
    assert "설계까지만" in captured["prompt"]
    assert row["perm_mode"] == "plan" and row["skip_perms"] == 0
    captured = {}
    _capture_launch(monkeypatch, captured)
    conn = tracker.connect()
    line = issues._auto_launch(conn, iid, last, auto_next=False, why="이어발사")
    row = tracker.sessions_for(conn, iid)[0]      # 최신순 — 방금 뜬 행
    conn.close()
    assert line.startswith("launched"), line
    assert captured["perm_mode"] is None and captured["skip_perms"] is True
    assert "설계까지만" not in captured["prompt"]
    assert row["perm_mode"] == "" and row["skip_perms"] == 1


def test_followup_block_plan_tail_has_no_implementation_closing():
    """설계 전용 꼬리엔 구현 전제 마무리(후속 --wait-push·merge-request 등록·
    issue-close)가 없다 — 있으면 '후속 등록하지 마라' 와 같은 프롬프트 안에서
    충돌한다. 양 상태: 기본 꼬리엔 그 마무리가 그대로 있다."""
    plan = issues.followup_block(7, 70, False, perm_mode="plan")
    base = issues.followup_block(7, 70, False)
    assert "설계까지만" in plan and "issue-log 7" in plan
    # 로그 지시가 "승인을 요청하고 멈춰라" 보다 앞이다 — 뒤면 plan 모드의
    # 쓰기 Bash 가 승인 전에 막혀 로그가 안 남는다.
    assert plan.index("issue-log 7") < plan.index("그 다음 ExitPlanMode")
    for banned in ("--wait-push", "issue-followup", "merge-request 7"):
        assert banned not in plan, banned
        assert banned in base, banned


def test_handle_session_launch_notify_flow_and_record(monkeypatch):
    """폰 알림 opt-in(스펙 2026-08-17 D) — 명시 체크("1")만 켜지고 DB 에
    박제된다(승계 원본은 _auto_launch 쪽에서 별도 검증)."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    _capture_launch(monkeypatch, {})
    issues.handle_session_launch(iid, {"notify": ["1"], "token": ["t"]})
    conn = tracker.connect()
    row = tracker.sessions_for(conn, iid)[0]
    conn.close()
    assert row["notify"] == 1


def test_handle_session_launch_notify_off_by_default(monkeypatch):
    """양 상태 — 체크박스 자체가 안 오면(폼 키 없음) 반드시 꺼진다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    _capture_launch(monkeypatch, {})
    issues.handle_session_launch(iid, {"token": ["t"]})
    conn = tracker.connect()
    row = tracker.sessions_for(conn, iid)[0]
    conn.close()
    assert row["notify"] == 0


def test_handle_session_launch_seq_counts_prior_sessions(monkeypatch):
    """회차 = 그 이슈의 기존 issue_session 행 수 + 1 — 재발사도 이름이 안 겹친다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    seqs = []
    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False, perm_mode=None, issue_id=None):
        seqs.append(seq)
        return (f"subexec-{seq}-x", 0, f"backgrounded · 0a1b2c3{len(seq)} · x")
    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run_claude)
    issues.handle_session_launch(iid, {"token": ["t"]})
    issues.handle_session_launch(iid, {"token": ["t"]})
    assert seqs == [f"i{iid}x1", f"i{iid}x2"]


def test_handle_session_launch_exception_does_not_claim_outcome(monkeypatch):
    """launch 예외(TimeoutExpired 포함)는 302 로 삼키지 않고, '떴다'로도
    단언하지 않는다 — 떴는지 알 수 없는 상태를 그대로 말한다(meetings durable)."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    def boom(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="ssh", timeout=20)
    monkeypatch.setattr(issues.dispatch, "run_claude", boom)
    code, body, loc = issues.handle_session_launch(iid, {"token": ["t"]})
    assert loc == ""
    assert "발사를 확정하지 못했다" in body
    assert "세션이 떠 있을 수도 있다" in body
    conn = tracker.connect()
    assert tracker.sessions_for(conn, iid) == []
    conn.close()


def test_handle_session_launch_nonzero_rc_shows_alert_with_output(monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda *a, **kw: ("subexec-x", 1, "wrapper: command not found"))
    code, body, loc = issues.handle_session_launch(iid, {"token": ["t"]})
    assert loc == ""
    assert "발사 실패" in body
    assert "wrapper: command not found" in body
    conn = tracker.connect()
    assert tracker.sessions_for(conn, iid) == []
    conn.close()


def test_handle_session_launch_without_bg_id_is_not_success(monkeypatch):
    """발사 출력에 id 가 없으면(옛 wrapper 가 깔린 경우) 302 로 접지 않는다 —
    접으면 **아무도 못 멈추는 세션**이 '성공'으로 기록된다. 세션 행도 안 남긴다:
    조작할 수 없는 행은 목록에서 거짓 안심만 준다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda *a, **kw: ("subexec-x", 0, "session started"))
    code, body, loc = issues.handle_session_launch(iid, {"token": ["t"]})
    assert loc == "" and "세션 id 를 못 읽었다" in body
    assert "subexec-claude-run" in body          # 고칠 곳을 알려 준다
    conn = tracker.connect()
    assert tracker.sessions_for(conn, iid) == []
    conn.close()


def test_handle_session_launch_reports_db_lock(monkeypatch):
    """다른 handle_* 와 동일한 sqlite3.Error → _db_fail 패턴."""
    _lock_db(monkeypatch)
    _code, body, loc = issues.handle_session_launch(1, {"token": ["t"]})
    assert loc == "" and "저장하지 못했다" in body


def test_handle_session_launch_add_session_lock_after_success_is_honest(monkeypatch):
    """발사(rc=0)는 이미 끝난 뒤 add_session 이 락(3-writer 실측 실패 모드)으로
    죽으면, 세션은 떠 있는데 outer 의 _db_fail("아무것도 바뀌지 않았다")로
    접으면 거짓말이 되고 재발사 안내는 중복 세션을 만든다(리뷰 Important
    finding 1) — 정직한 문구·안내로 뜨는지 확인한다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda *a, **kw: ("subexec-x", 0, "backgrounded · 0a1b2c3d · x"))
    import sqlite3 as _s

    def boom(*a, **kw):
        raise _s.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "add_session", boom)
    code, body, loc = issues.handle_session_launch(iid, {"token": ["t"]})
    assert code == 500 and loc == ""
    assert "세션은 떴는데" in body
    assert "기록하지 못했다" in body
    assert "아무것도 바뀌지 않았다" not in body
    assert "/sessions" in body and "중복 세션" in body


# ── 세션 관측·개입(상태 뱃지·링크·종료) ──────────────────────────────────────
# 옛 `_fake_subprocess` 헬퍼는 지웠다 — 이 파일이 더는 subprocess 를 직접 안
# 때리고(종료는 dispatch.stop_session 경유), `issues.subprocess` import 자체가
# 이 판에서 사라졌다. 남겨 두면 다음에 쓰는 사람이 AttributeError 를 만난다.

def test_own_session_rejects_bad_id_even_if_recorded():
    """소유 판정은 두 겹이다 — DB 조회(sessions_for)만으로 판정하면 형식이
    깨진 레코드가 들어와도 통과한다. 정상 경로로는 안 생기는 값이지만 방어선
    자체를 직접 확인한다: 그 값이 그대로 ssh 경계를 넘기 때문이다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "라벨", "u", "; rm -rf ~")
    assert issues._own_session(conn, iid, "; rm -rf ~") is False
    conn.close()


def test_own_session_rejects_legacy_tmux_row():
    """bg_id 가 빈 옛 행(tmux 시절)은 조작 대상이 아니다 — 빈 문자열이 폼으로
    돌아와 '소속'으로 통과하면 다른 행의 빈 bg_id 와 구별되지 않는다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", "u")      # bg_id 없음
    assert issues._own_session(conn, iid, "") is False
    conn.close()


def test_session_kill_rejects_foreign_target(monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", "u", "0a1b2c3d")
    conn.close()
    calls = []
    monkeypatch.setattr(issues.dispatch, "stop_session",
                        lambda bid: calls.append(bid) or (True, "stopped"))
    code, body, loc = issues.handle_session_kill(
        iid, {"bg_id": ["ffffffff"], "token": ["t"]})
    assert calls == [] and "대상" in body


def test_session_kill_success_redirects(monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", "u", "0a1b2c3d")
    conn.close()
    calls = []
    monkeypatch.setattr(issues.dispatch, "stop_session",
                        lambda bid: calls.append(bid) or (True, "stopped 0a1b2c3d"))
    code, body, loc = issues.handle_session_kill(
        iid, {"bg_id": ["0a1b2c3d"], "token": ["t"]})
    assert calls == ["0a1b2c3d"] and loc == f"/issues/{iid}"


def test_session_kill_no_job_is_not_claimed_as_stopped(monkeypatch):
    """`claude stop` 은 없는 id 에도 rc=0 이라, 출력을 안 보면 '끝냈다'로
    보인다(실측). 그 경우 화면은 단언하지 않고 확인을 지시해야 한다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", "u", "0a1b2c3d")
    conn.close()
    monkeypatch.setattr(issues.dispatch, "stop_session",
                        lambda bid: (False, "No job matching '0a1b2c3d'."))
    code, body, loc = issues.handle_session_kill(
        iid, {"bg_id": ["0a1b2c3d"], "token": ["t"]})
    assert loc == ""
    assert "종료됐는지 알 수 없다" in body and "No job matching" in body


def test_session_kill_exception_shows_uncertain_alert(monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", "u", "0a1b2c3d")
    conn.close()

    def boom(bid):
        raise subprocess.TimeoutExpired(cmd="ssh", timeout=15)
    monkeypatch.setattr(issues.dispatch, "stop_session", boom)
    code, body, loc = issues.handle_session_kill(
        iid, {"bg_id": ["0a1b2c3d"], "token": ["t"]})
    assert loc == "" and "종료됐는지 알 수 없다" in body


def test_session_kill_reports_db_lock(monkeypatch):
    _lock_db(monkeypatch)
    _code, body, loc = issues.handle_session_kill(
        1, {"bg_id": ["0a1b2c3d"], "token": ["t"]})
    assert loc == "" and "저장하지 못했다" in body


def _agents(*pairs):
    """{bg id: agents 행} — state 만 다르게 만든다."""
    return {bid: {"id": bid, "sid": f"{bid}-x", "name": "n", "kind": "background",
                  "cwd": "/x", "state": st, "status": "idle", "pid": "1"}
            for bid, st in pairs}


def test_detail_badge_reflects_agent_state():
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-live", "u", "0a1b2c3d")
    tracker.add_session(conn, iid, "subexec-i1x2-dead", "u", "ffffffff")
    conn.close()
    _code, html = issues.render_issue_detail(
        "tok", iid, agents=_agents(("0a1b2c3d", "working")))
    # 뱃지는 그 세션 .row 의 끝에 있다(row-main 뒤 형제) — sessions_for 가
    # id DESC 라 등록 순서와 렌더 순서가 다를 수 있으므로, 행 단위로 잘라
    # 이름으로 찾아 순서 의존 없이 확인한다.
    # 행 경계는 정규식으로 자른다 — `class="row rowform"` 처럼 토큰이 더
    # 붙는 행이 있어 리터럴 `'<div class="row">'` 로는 안 갈린다(이슈 #707).
    parts = re.split(r'<div class="row[ "]', html)
    live_part = next(p for p in parts if "subexec-i1x1-live" in p)
    dead_part = next(p for p in parts if "subexec-i1x2-dead" in p)
    assert "실행중" in live_part
    assert "종료됨" in dead_part


def test_detail_blocked_state_is_not_shown_as_running():
    """blocked 는 '사람 차례'다 — 실행중과 같은 얼굴이면 답을 기다리는 세션을
    아무도 안 본다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", "u", "0a1b2c3d")
    conn.close()
    _code, html = issues.render_issue_detail(
        "tok", iid, agents=_agents(("0a1b2c3d", "blocked")))
    assert "입력 대기" in html and "실행중" not in html


def test_detail_badge_omitted_when_agents_none():
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", "u", "0a1b2c3d")
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)   # agents 기본값 None
    # 세션 칸의 뱃지만 잰다 — 머리 면 전환의 대화 탭 상태(이슈 #2245)는 대화 면과 같은 판단(기록이 없는 회차는 「종료됨」)이다
    card = html[html.index('<div class="card" id="sessions">'):]
    card = card[:card.index('<form ')]
    assert "subexec-i1x1-a" in card and "실행중" not in card and "종료됨" not in card


def test_detail_session_row_has_no_terminal_link():
    """세션 행에 웹 터미널 「터미널」·「답하기」 링크가 없다(이슈 #2395) — 물음에 걸린(blocked) 세션도."""
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", "u", "0a1b2c3d")
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid, agents=_agents(("0a1b2c3d", "blocked")))
    card = html[html.index('<div class="card" id="sessions">'):]
    card = card[:card.index('<form ')]
    assert "subexec-i1x1-a" in card and "terminal</span>" not in card and ":8098" not in card


def test_detail_legacy_tmux_row_has_no_controls():
    """bg_id 가 없는 옛 행은 기록으로만 남는다 — 종료를 그리면 절대
    동작하지 않는 버튼이 된다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", "u")
    conn.close()
    _code, html = issues.render_issue_detail(
        "tok", iid, agents={})
    assert f'action="/issues/{iid}/session/kill"' not in html
    assert ":8098/?arg=" not in html


def test_detail_transcript_link_sid_or_title_fallback(monkeypatch):
    fake_sessions(monkeypatch)   # 세션 제공자 대역 — 관제소 레인엔 개인 mangru 가 없다
    conn = tracker.connect()
    iid = tracker.create(conn, "제목 검색어", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", "sid-xyz", "0a1b2c3d")
    tracker.add_session(conn, iid, "subexec-i1x2-b", "", "ffffffff")
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    # 이슈 #2245: 세션 칸 「대화」는 세션 제공자의 기록 화면이 아니라 이 이슈 대화 면의 그 회차 자리다(bg 가 열쇠)
    assert "/ai/s/" not in html
    assert f'/issues/{iid}/talk#s-0a1b2c3d"' in html and f'/issues/{iid}/talk#s-ffffffff"' in html
    # spec 1-3(2026-09-06): 옛 `/ai?q=<제목>` 은 `/ai` 가 ABSORBED 로 302 되며 쿼리가 증발하는 죽은 링크였다.
    assert "/ai?q=" not in html


def test_detail_transcript_link_without_sid_uses_the_bg_key(monkeypatch):
    """발사 직후 agents 조회가 실패해 claude_sid 가 비었어도 대화 링크는 선다 — 대화 면 실의 열쇠가 bg 다(이슈 #2245).
    bg 도 sid 도 없는 옛 행은 링크가 없다."""
    fake_sessions(monkeypatch)   # 세션 제공자 대역 — 대화 링크가 제공자를 안 부르는지 함께 잰다
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "l1", "", "0a1b2c3d")     # sid 없음
    conn.close()
    _code, html = issues.render_issue_detail(
        "tok", iid, agents=_agents(("0a1b2c3d", "working")))
    assert f'/issues/{iid}/talk#s-0a1b2c3d"' in html and "/ai/s/" not in html


def test_detail_kill_form_targets_bg_id_with_confirm():
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "subexec-i1x1-a", "u", "0a1b2c3d")
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    assert f'action="/issues/{iid}/session/kill"' in html
    assert 'name="bg_id" value="0a1b2c3d"' in html
    # 한 줄 보내기는 tmux send-keys 였고, bg 세션엔 대응 명령이 없다 — 링크로 대체
    assert f'action="/issues/{iid}/session/send"' not in html
    kill_form_start = html.index(f'action="/issues/{iid}/session/kill"')
    assert 'onsubmit="return confirm(' in html[kill_form_start:kill_form_start + 200]


def test_edit_form_is_not_a_second_copy_of_the_body():
    """제목·본문이 읽기 카드와 입력칸에 두 번 나와 페이지가 길었다(이슈 #25 6항).
    그 답은 오래 `<details>` 접기였는데, 접기가 리포트·계보 카드 **뒤**에 있어
    한 줄 고치는 데 화면 두 판을 지나야 했다 — 이슈 #68 4항이 둘을 한 카드로
    합쳤다. 두 번 노출을 막는 몫은 이제 pane 토글이 진다(test_issue_edit_inline).
    여기서는 그 결과만 고정한다: 편집 폼은 본문 카드 안에 있고, 입력칸은 하나다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", body="본문", size="M")
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    i_form = html.index(f'<form action="/issues/{iid}" method="post">')
    i_card = html.index('class="card bodycard"')
    assert i_card < i_form < html.index("<!--/bodycard-->")
    assert html.count('name="body"') == 1
    assert "<summary>" not in html[i_card:i_form]


def test_issue_list_marks_running_session(monkeypatch):
    """목록에서 세션이 도는 건을 알아볼 수 있어야 한다(이슈 #25 5항).
    done 세션은 표식하지 않는다 — 늘 붙어 있으면 신호가 아니라 배경이 된다."""
    conn = tracker.connect()
    a = tracker.create(conn, "도는 건", size="M")
    b = tracker.create(conn, "끝난 건", size="M")
    c = tracker.create(conn, "세션 없는 건", size="M")
    tracker.add_session(conn, a, "l1", "u", "11111111")
    tracker.add_session(conn, b, "l2", "u", "22222222")
    conn.close()
    html = issues.render_issues_page(
        "tok", agents=_agents(("11111111", "working"), ("22222222", "done")))
    rows = {}
    for part in re.split(r'<div class="row[ "]', html)[1:]:
        for iid in (a, b, c):
            if f'/issues/{iid}" data-wd-name>#{iid} ' in part:
                rows[iid] = part
    assert "세션 실행중" in rows[a]
    assert "세션" not in rows[b].split("</div>")[3]
    assert "세션 실행중" not in rows[c]


def test_issue_list_prefers_blocked_over_working():
    """한 이슈에 세션이 여럿이면 '내 차례'인 쪽을 보여 준다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "두 세션", size="M")
    tracker.add_session(conn, iid, "l1", "u", "11111111")
    tracker.add_session(conn, iid, "l2", "u", "22222222")
    conn.close()
    html = issues.render_issues_page(
        "tok", agents=_agents(("11111111", "working"), ("22222222", "blocked")))
    assert "세션 입력 대기" in html and "세션 실행중" not in html


def test_issue_list_ignores_sessions_that_ended_blocked():
    """`claude agents` 는 막힌 채 끝난 세션도 `pid` 없이 `blocked` 로 준다(이슈 #20150) — 옛 회차의 그 행이 지금 일하는
    회차를 가리지 않고, 그 행만 있는 이슈에는 표식이 없고 산 세션으로도 안 세인다."""
    conn = tracker.connect()
    a = tracker.create(conn, "새 회차가 일한다", size="M")
    b = tracker.create(conn, "끝난 회차뿐이다", size="M")
    tracker.add_session(conn, a, "l1", "u", "11111111")
    tracker.add_session(conn, a, "l2", "u", "22222222")
    tracker.add_session(conn, b, "l3", "u", "33333333")
    ag = _agents(("11111111", "blocked"), ("22222222", "working"), ("33333333", "blocked"))
    ag["11111111"]["pid"] = ag["33333333"]["pid"] = ""          # `claude_run.parse_agents` 가 빈 pid 를 싣는 꼴
    assert issues._live_by_issue(conn, ag) == {a: "working"}
    assert issues.live_sessions_of(conn, a, ag) == [("22222222", "working")]
    assert issues.live_sessions_of(conn, b, ag) == []
    conn.close()
    html = issues.render_issues_page("tok", agents=ag)
    assert "세션 실행중" in html and "세션 입력 대기" not in html


def test_issue_list_closed_issue_has_no_session_mark():
    """닫힌 이슈의 지난 회차를 사람이 fleet 화면에서 열어 pid 가 섰다(이슈 #20158) — 닫힌 행에 세션 알약이 없고 세지도
    않는다. 같은 세션이 열린 이슈에도 걸렸으면 그 행은 그대로 선다."""
    conn = tracker.connect()
    done = tracker.create(conn, "닫힌 이슈", size="M")
    opn = tracker.create(conn, "열린 이슈", size="M")
    tracker.add_session(conn, done, "l1", "u", "11111111")
    tracker.add_session(conn, opn, "l2", "u", "22222222")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (done,))
    conn.commit()
    ag = _agents(("11111111", "blocked"), ("22222222", "working"))
    assert issues._live_by_issue(conn, ag) == {opn: "working"}
    conn.close()
    html = issues.render_issues_page("tok", state="done", agents=ag)
    assert f"#{done} " in html and "세션 입력 대기" not in html and "세션 실행중" not in html


def test_issue_list_without_agents_has_no_session_mark():
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    tracker.add_session(conn, iid, "l1", "u", "11111111")
    conn.close()
    assert "세션 실행중" not in issues.render_issues_page("tok")


def test_session_prompt_tells_how_to_close_the_issue():
    """작업을 마치면 이슈를 닫으라는 지시가 프롬프트에 있어야 한다(이슈 #25 3항)
    — 세션은 이 텍스트 말고는 닫는 방법을 알 길이 없다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    row = tracker.get(conn, iid)
    conn.close()
    p = issues.session_prompt(row)
    assert f"issue-close {iid}" in p
    assert "막혔거나" in p          # 미완이면 닫지 말라는 단서


def test_model_options_include_fable():
    """이슈 #25 4항 — 선택지와 서버 허용 목록은 한 자리에서 파생돼야 한다."""
    assert "fable" in issues.SESSION_MODELS
    assert dict(issues.SESSION_MODEL_OPTIONS)["fable"] == "fable"


def test_reorder_endpoint_contract():
    """fetch 전용 계약 — 성공 본문은 정확히 'ok'(JS 가 이 문자열로 판정),
    잘못된 ids 는 400. 다른 handle_* 처럼 HTML 페이지를 내지 않는다."""
    issues.handle_create({"title": ["a"], "back": ["/"]})
    issues.handle_create({"title": ["b"], "back": ["/"]})
    assert issues.handle_reorder({"ids": ["2,1"]}) == (200, "ok", "")
    conn = tracker.connect()
    ids = [r["id"] for r in tracker.list_issues(conn)]
    conn.close()
    assert ids == [2, 1]
    assert issues.handle_reorder({"ids": ["2,x"]}) == (400, "bad ids", "")
    assert issues.handle_reorder({"ids": [""]}) == (400, "bad ids", "")


def test_default_issues_page_has_drag_handles():
    """필터 없는 /issues 만 드래그가 열린다 — 컨테이너 표식 + 행 data-rid."""
    issues.handle_create({"title": ["a"], "back": ["/"]})
    html = issues.render_issues_page("TOK")
    assert 'data-reorder="1"' in html
    assert 'data-rid="1"' in html
    # 'drag-h' 부분 문자열은 전 페이지의 CSS·JS 에도 있어 가짜 통과가 된다 —
    # 손잡이 마크업 그 자체로 단언한다.
    assert '<span class="drag-h">' in html
    # page() 가 드래그 JS 를 실제로 싣는지도 고정 — 이 한 줄이 빠지면 손잡이가
    # 죽은 채 렌더돼도 위 단언들은 전부 초록이다(리뷰 Minor).
    assert ui.REORDER_JS in inline_assets(html)


def test_filtered_issues_page_has_no_drag():
    """일부만 보이는 목록의 재정렬은 안 보이는 이슈와 순번이 꼬인다 — 필터·검색
    중엔 컨테이너 표식 자체를 빼서 JS 가 발화하지 않는다."""
    issues.handle_create({"title": ["a"], "tags": ["t1"], "back": ["/"]})
    for kwargs in ({"state": "open"}, {"q": "a"}, {"kind": "normal"},
                   {"tag": "t1"}):
        html = issues.render_issues_page("TOK", **kwargs)
        # 'data-reorder' 부분 문자열은 모든 페이지의 REORDER_JS 본문에도 있다 —
        # 컨테이너 속성 형태와 행 표식으로만 단언해야 진짜를 잰다. 행 표식
        # 부재 단언이 헛돌지 않게 이슈엔 t1 태그를 달아 네 축 전부에서 행이
        # 실제로 그려지는 상태로 잰다.
        assert 'data-reorder="1"' not in html, kwargs
        assert 'data-rid=' not in html, kwargs
        assert 'row-name' in html, kwargs      # 행이 실제로 있다(공허 통과 방지)


def test_done_row_is_not_listed_and_never_gets_a_rank():
    """완료 행은 상태별에 싣지 않는다 — 「완료」 줄이 수와 만든 순 「끝남」 링크만 낸다(이슈 #2344 판단 35).
    그래서 완료 이슈는 rank 제출 목록(ids)에도, 끌 손잡이(data-sid)에도 없다 — rid 가 붙으면 재열림 때 낡은
    손순서로 부활한다(tracker.update 리뷰 I1). 고정 구획에 선 완료 행의 계약은 test_issue138 이 잰다."""
    issues.handle_create({"title": ["살아있음"], "back": ["/"]})
    issues.handle_create({"title": ["끝난 일"], "back": ["/"]})
    issues.handle_state(2, {"state": ["done"], "back": ["/issues"]})
    html = issues.render_issues_page("TOK")
    assert 'data-rid="1"' in html and 'data-sid="1"' in html
    assert 'data-sid="2"' not in html and 'data-rid="2"' not in html
    # rank 컨테이너는 하나뿐 — 「완료」 줄은 data-drop 으로만 표식된다.
    assert html.count('data-reorder="1"') == 1
    done_card = html[html.index('<div class="card iss-done" data-drop="done"'):]
    assert "완료 <b>1</b>" in done_card and "끝난 일" not in done_card


def test_filtered_done_card_has_no_handles_or_drop_mark():
    """드래그가 꺼진 화면(필터)에선 「완료」 줄도 조작판이 아니다 — 표식·빈 착지 칸 둘 다 없어야 JS 가 반쪽으로
    붙지 않는다."""
    issues.handle_create({"title": ["끝난 일"], "tags": ["t1"], "back": ["/"]})
    issues.handle_state(1, {"state": ["done"], "back": ["/issues"]})
    html = issues.render_issues_page("TOK", tag="t1")
    # 'data-drop="done"' 부분 문자열은 REORDER_JS 의 셀렉터에도 있다 —
    # 태그 형태로 센다(같은 파일 다른 테스트들이 쓰는 가짜 통과 방어).
    assert '<div class="card iss-done"><a ' in html       # 줄은 있다(공허 통과 방지)
    assert '<div class="card iss-done" data-drop="done"' not in html
    assert 'data-rid=' not in html and 'data-sid=' not in html


# ── 저장 뒤 어디로 (이슈 #64 1항) ────────────────────────────────────────

def test_save_stays_on_the_issue_when_stay_pressed():
    """한 이슈를 두세 번 고칠 때 매번 목록에서 다시 찾아 들어가야 했다 —
    '저장하고 계속' 은 back 을 상세 URL 에 실은 채 그 이슈로 돌아온다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "고칠 이슈", size="M")
    conn.close()
    _code, _body, loc = issues.handle_update(
        iid, {"title": ["고친 제목"], "state": ["open"], "prio": ["normal"],
              "back": ["/plan"], "stay": ["1"]})
    assert loc == f"/issues/{iid}?back=/plan&edit=1"


def test_save_without_stay_still_returns_to_the_list():
    """기존 갈래는 그대로다 — 새 버튼이 기본 동작을 바꾸면 안 된다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "고칠 이슈", size="M")
    conn.close()
    _code, _body, loc = issues.handle_update(
        iid, {"title": ["고친 제목"], "state": ["open"], "prio": ["normal"],
              "back": ["/plan"]})
    assert loc == "/plan"


def test_stay_does_not_smuggle_an_open_redirect():
    """back 은 허용목록을 지난 값만 상세 URL 에 실린다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "고칠 이슈", size="M")
    conn.close()
    _code, _body, loc = issues.handle_update(
        iid, {"title": ["t"], "state": ["open"], "prio": ["normal"],
              "back": ["//evil.example"], "stay": ["1"]})
    # back=/issues 는 URL 에 안 싣는다. edit=1 은 우리가 붙이는 값이라 무관.
    assert loc == f"/issues/{iid}?edit=1"


def test_edit_form_offers_both_save_buttons():
    conn = tracker.connect()
    iid = tracker.create(conn, "버튼 확인", size="M")
    conn.close()
    _code, html = issues.render_issue_detail("TOK", iid)
    assert "저장하고 목록으로" in html
    assert 'name="stay" value="1"' in html and "저장하고 계속" in html


# ── 상세 머리의 화면 입구(이슈 #715) ─────────────────────────────────────

def _branch_line(html):
    """머리 카드의 브랜치 줄 — 「코드」는 메뉴에도 있는 이름이라(이슈 #1119) 화면 전체가 아니라 이 줄에서 잰다."""
    import re
    m = re.search(r'<p class="meta">브랜치 .*?</p>', html)
    return m.group(0) if m else ""


def test_detail_links_to_the_change_view_of_its_branch(conn):
    """머지 요청이 있는 이슈는 그 브랜치의 변경 보기로 바로 간다 — 새 카드를
    만들지 않고 머리 카드 메타 줄에 붙는다."""
    import links
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "i715-work", "초록")
    _code, html = issues.render_issue_detail("tok", iid)
    assert "/code/edge/i715-work/changes?base=develop" in html
    assert links.CHANGES_LABEL in _branch_line(html)
    # 「관련」 묶음 카드를 새로 만들지 않는다(ESQD-141) — 카드 수는 그대로다.
    _c2, plain = issues.render_issue_detail(
        "tok", tracker.create(conn, "브랜치 없는 이슈", size="M"))
    assert html.count('<div class="card"') == plain.count('<div class="card"')


def test_detail_without_a_branch_shows_no_entry(conn):
    """브랜치가 안 정해지는 이슈엔 아무것도 안 찍는다."""
    import links
    iid = tracker.create(conn, "이슈", size="M")
    _code, html = issues.render_issue_detail("tok", iid)
    assert "/code/edge/" not in html
    assert _branch_line(html) == ""


def test_detail_links_to_the_watch_screen_when_one_worktree_holds_it(
        conn, tmp_path, monkeypatch):
    import config
    import links
    import livediff
    root = tmp_path / "edge"
    root.mkdir()
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(root))
    wt = livediff.WT("i715-work", str(root / ".worktrees" / "i715-work"),
                     str(root), "develop")
    monkeypatch.setattr(links, "branch_map_for",
                        lambda repo: {"i715-work": [wt.path]})
    monkeypatch.setattr(links, "worktree_index", lambda: {wt.slug: wt})
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "i715-work", "초록")
    _code, html = issues.render_issue_detail("tok", iid)
    assert "/live/i715-work" in html


def _hold_i715_work(tmp_path, monkeypatch):
    """`i715-work` 를 워크트리 하나가 잡고 있는 상태 — conftest 의
    `_no_live_worktree_probe` 가 맵과 허용목록을 **둘 다** 빈 값으로 쥐고
    있어 둘 다 되돌려야 관전 항목이 선다."""
    import config
    import links
    import livediff
    root = tmp_path / "edge"
    root.mkdir()
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(root))
    wt = livediff.WT("i715-work", str(root / ".worktrees" / "i715-work"),
                     str(root), "develop")
    monkeypatch.setattr(links, "branch_map_for",
                        lambda repo: {"i715-work": [wt.path]})
    monkeypatch.setattr(links, "worktree_index", lambda: {wt.slug: wt})


def test_detail_code_goes_to_the_merge_commit_when_merged(
        conn, tmp_path, monkeypatch):
    """머지된 요청의 「코드」는 범위 diff(빈 화면) 대신 머지 커밋으로 간다(이슈 #1119, spec 1113 §4.7).
    머지 큐 행과 같은 묶음이다(`links.branch_entries`). 관전은 워크트리가 살아 있는 동안 남는다 — 머지 뒤에도
    슬롯이 떠 못 지운 워크트리가 있고(이슈 #280), "왜 안 지워졌나" 를 보는 자리가 정확히 관전이다."""
    import links
    _hold_i715_work(tmp_path, monkeypatch)
    sha = "0123abcd" * 5
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i715-work", "초록")
    assert tracker.merge_req_mark(conn, rid, "merged", sha + " 머지 완료")
    _code, html = issues.render_issue_detail("tok", iid)
    line = _branch_line(html)
    assert "/code/edge/" not in html
    assert f'href="/git/edge/{sha}"' in line and links.CHANGES_LABEL in line
    assert "/live/i715-work" in line


def test_detail_merged_without_sha_has_no_code_link(conn, tmp_path, monkeypatch):
    """양 상태 — sha 를 모르는 머지 행(옛 행)엔 「코드」가 없다. 빈 범위 diff 로 보내지 않는다."""
    import links
    _hold_i715_work(tmp_path, monkeypatch)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i715-work", "초록")
    assert tracker.merge_req_mark(conn, rid, "merged", "")
    _code, html = issues.render_issue_detail("tok", iid)
    line = _branch_line(html)
    assert "/code/edge/" not in html and "/git/edge/" not in line
    assert links.CHANGES_LABEL not in line and "/live/i715-work" in line


def test_detail_keeps_both_entries_while_the_request_waits(
        conn, tmp_path, monkeypatch):
    """양 상태 — 아직 대기 중인 요청은 종전대로 둘 다 낸다."""
    import links
    _hold_i715_work(tmp_path, monkeypatch)
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "i715-work", "초록")
    _code, html = issues.render_issue_detail("tok", iid)
    assert links.CHANGES_LABEL in _branch_line(html)
    assert "/code/edge/i715-work/changes?base=develop" in html
    assert "/live/i715-work" in html


def test_detail_builds_the_branch_map_once(conn, monkeypatch):
    """상세 한 장에 브랜치 맵 조회는 한 번 — `git worktree list` 를 더 띄우지 않는다."""
    import links
    calls = []
    monkeypatch.setattr(links, "branch_map_for",
                        lambda repo: (calls.append(repo), {})[1])
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "i715-work", "초록")
    issues.render_issue_detail("tok", iid)
    assert calls == ["edge"]


def test_detail_lists_worktrees_once(conn, monkeypatch):
    """허용목록 조회도 상세 한 장에 한 번 — 빌더가 제 몸에서 풀지 않는다."""
    import links
    from helpers import _REAL_WORKTREE_INDEX
    listings = []
    monkeypatch.setattr(links, "branch_map_for", lambda repo: {})
    monkeypatch.setattr(links, "worktree_index", _REAL_WORKTREE_INDEX)
    monkeypatch.setattr(links.livediff, "worktrees",
                        lambda: (listings.append(1), {})[1])
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "i715-work", "초록")
    issues.render_issue_detail("tok", iid)
    assert listings == [1]


def _issue_folders(tmp_path, monkeypatch, iid, folders, branches):
    """이슈 번호 폴더(`i<N>-…`) 상태 — 폴더 맵·브랜치 맵·허용목록을 함께 돌린다(이슈 #1119 폴더 근거)."""
    import config
    import links
    import livediff
    root = tmp_path / "edge"
    root.mkdir(exist_ok=True)
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(root))
    paths = {name: str(root / ".worktrees" / name) for name in folders}
    monkeypatch.setattr(links, "folder_map_for",
                        lambda repo: {n: [p] for n, p in paths.items()} if repo == "edge" else {})
    monkeypatch.setattr(links, "branch_map_for",
                        lambda repo: {b: [paths[b]] for b in branches} if repo == "edge" else {})
    monkeypatch.setattr(links, "worktree_index",
                        lambda: {n: livediff.WT(n, p, str(root), "develop") for n, p in paths.items()})


def test_detail_of_an_issue_with_two_folders_has_no_worktree_shortcuts(
        conn, tmp_path, monkeypatch, code_server_base):
    """#893 꼴 — 요청도 커밋도 없고 폴더가 둘(브랜치 하나 + detached 하나)이면 폴더 근거를 버린다. 관전도
    code-server 도 없다(spec 1113 §7 판 4)."""
    iid = tracker.create(conn, "폴더 둘", size="M")
    _issue_folders(tmp_path, monkeypatch, iid, [f"i{iid}-admin-defects", f"i{iid}-before"],
                   [f"i{iid}-admin-defects"])
    _code, html = issues.render_issue_detail("tok", iid)
    assert _branch_line(html) == ""
    assert "/live/" not in html and "/o/" not in html


def test_detail_of_an_issue_with_one_folder_gets_all_three(
        conn, tmp_path, monkeypatch, code_server_base):
    """양 상태 — 폴더가 하나면 그 워크트리의 브랜치로 코드 · code-server · 관전이 선다. code-server 는 새 탭이다."""
    iid = tracker.create(conn, "폴더 하나", size="M")
    name = f"i{iid}-work"
    _issue_folders(tmp_path, monkeypatch, iid, [name], [name])
    _code, html = issues.render_issue_detail("tok", iid)
    line = _branch_line(html)
    assert f"/code/edge/{name}/changes" in line
    assert f'href="/o/{name}" target="_blank"' in line
    assert f"/live/{name}" in line
    assert line.index("/code/") < line.index("/o/") < line.index("/live/")


def test_log_edit_pencil_is_edit_note(conn):
    """기록 고치기 연필은 `edit_note` — `edit` 는 바로가기 code-server 몫이다(이슈 #1119, spec 1113 §4.7 4)."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_log(conn, iid, "기록 하나")
    _code, html = issues.render_issue_detail("tok", iid)
    import re
    pencil = re.search(r'<a class="logedit"[^>]*>(.*?)</a>', html)
    assert pencil and ">edit_note<" in pencil.group(1)


def test_session_display_chain_position_and_session_row_count():
    """이슈 #1208·#1225 — `#N R-k/n K회 제목`. 판 위치는 parent_id 사슬(출발점 포함), R 은 사슬 출발 이슈,
    회차는 그 이슈의 세션 행 수 + 1(이슈 #1994 — 커밋으로 붙은 세션도 센다, 콘솔 「N회차」와 같은 셈),
    제목 앞 손 표기 `[k/n]` 은 뗀다."""
    conn = tracker.connect()
    root = tracker.create(conn, "설계", size="S")
    mid = tracker.create(conn, "[2/3] 중계 v1 P3 구현: 파일 티켓", size="S", parent_id=root)
    tracker.create(conn, "끝 판", size="S", parent_id=mid)
    assert issues._session_display(conn, mid, "[2/3] 중계 v1 P3 구현: 파일 티켓") \
        == f"#{mid} {root}-2/3 1회 중계 v1 P3 구현: 파일 티켓"
    tracker.add_session(conn, mid, "s1", bg_id="aaaaaaa1")
    tracker.attach_session(conn, mid, "aaaaaaa2", {}, origin="inherit")    # 이어달리기 세대
    tracker.attach_session(conn, mid, "aaaaaaa3", {}, origin="commit")     # 커밋으로 붙은 세션도 센다(#1994)
    assert issues._session_display(conn, mid, "중계").startswith(f"#{mid} {root}-2/3 4회 ")
    # 제목의 손 표기가 사슬 셈과 다르면 손 표기가 이긴다 — 이슈 목록과 같은 번호를 말해야 한다
    # (실측 #1159: 제목 [8/14], 설계 판이 사슬 머리에 끼어 사슬 셈은 9/15)
    # 출발 번호는 손 표기가 이겨도 parent_id 사슬 뿌리다(실측 #1159 → 1151-8/14)
    assert issues._session_display(conn, mid, "[8/14] 팀 콘솔") == f"#{mid} {root}-8/14 4회 팀 콘솔"
    lone = tracker.create(conn, "[KB] 홀로 이슈", size="S")
    assert issues._session_display(conn, lone, "[KB] 홀로 이슈") == f"#{lone} 1회 [KB] 홀로 이슈"
    # 부모 없는 이슈의 손 표기 `[k/n]` — 자기가 출발점이다
    head = tracker.create(conn, "[1/3] 사슬 머리", size="S")
    assert issues._session_display(conn, head, "[1/3] 사슬 머리") == f"#{head} {head}-1/3 1회 사슬 머리"
    conn.close()


def test_launch_tail_says_work_on_a_branch_not_the_base(monkeypatch):
    """발사문 꼬리 「머지와 대기」 절이 기준 브랜치에 바로 커밋하지 말고 작업 브랜치(가능하면 워크트리)에서 일해
    머지 큐로 올리라고 말한다(이슈 #20089 발견 #8 — 세션 자리는 사람의 메인 체크아웃이라 진짜 claude 가 `main` 에
    바로 커밋할 수 있었다). 꼬리 세 갈래(기본·합격선·다음 판) 모두 한 번씩, 커밋하지 않는 갈래(조사·설계)엔 없다."""
    line = "기준 브랜치에 바로 커밋하지 마라"
    for kw in ({}, {"scope": "합격선"}, {"next_pan": 8}):
        tail = issues.followup_block(7, 70, True, **kw)
        assert tail.count(line) == 1, kw
        assert tail.index(line) < tail.index("/merge-request 7"), "착지 명령 앞에 선다"
    for kw in ({"mode": "probe"}, {"perm_mode": "plan"}):
        assert line not in issues.followup_block(7, 70, True, **kw), kw
