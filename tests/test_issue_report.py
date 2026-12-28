"""결과 리포트 보관·열람(이슈 #24) — 저장 계층·업로드 핸들러·카드 렌더·라우팅.

라이브 HTTP 왕복은 여기서 안 든다(배포 후 실증) — 여기 그물은 "리포트가 이슈
경계를 넘지 않는가 / 부분 상태를 남기지 않는가 / 렌더가 남의 문자열을 esc 하는가"다.
"""
import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import console
import issue_report
import issue_report_view
import issues
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _issue(conn, title="이슈"):
    return tracker.create(conn, title, size="M")


def test_save_read_roundtrip(conn):
    iid = _issue(conn)
    rid = issue_report.save(conn, iid, "리포트 하나", b"<html>hi</html>")
    assert issue_report.read(conn, iid, rid) == b"<html>hi</html>"
    rows = tracker.reports_for(conn, iid)
    assert len(rows) == 1
    assert rows[0]["title"] == "리포트 하나"
    assert rows[0]["bytes"] == len(b"<html>hi</html>")


def test_save_rejects_unknown_issue(conn):
    assert issue_report.save(conn, 999, "없는 이슈", b"x") is None


def test_read_refuses_other_issues_report(conn):
    """`/issues/<남의 id>/report/<rid>` 로는 못 읽는다 — rid 만 맞으면 열리면
    이슈 경계가 URL 조작 한 번에 무너진다.

    경계는 두 겹이다(조회 조건 + 파일이 이슈별 디렉터리에 있다는 사실). 이
    함수만으로는 **어느 겹이 지키는지 못 잰다** — 조회 조건을 지워도 파일이
    없어 None 이 나오므로 초록이다(변이 실측). 그래서 아래
    test_get_report_scoped_to_issue 가 조회 조건 자체를 따로 잰다."""
    a, b = _issue(conn, "A"), _issue(conn, "B")
    rid = issue_report.save(conn, a, "A 결과", b"secret")
    assert issue_report.read(conn, b, rid) is None
    assert issue_report.read(conn, a, rid) == b"secret"


def test_get_report_scoped_to_issue(conn):
    """메타 조회 자체가 issue_id 로 좁혀져 있어야 한다 — 목록·삭제·존재 판정이
    전부 이 함수를 거치므로, 여기서 새면 파일 경로 방어가 없는 경로(제목·크기
    노출, 남의 행 삭제 시도)가 열린다."""
    a, b = _issue(conn, "A"), _issue(conn, "B")
    rid = issue_report.save(conn, a, "A 결과", b"secret")
    assert tracker.get_report(conn, a, rid)["title"] == "A 결과"
    assert tracker.get_report(conn, b, rid) is None
    assert tracker.delete_report(conn, b, rid) is False
    assert tracker.reports_for(conn, a)          # 남의 이슈로는 못 지운다


def test_save_rolls_back_row_when_file_write_fails(conn, monkeypatch):
    """파일 쓰기가 깨지면 행도 남기지 않는다 — 남기면 목록에 '열 수 없는
    리포트'가 뜨고, 사용자는 그걸 누르며 404 를 만난다."""
    iid = _issue(conn)

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(issue_report.os, "makedirs", boom)
    with pytest.raises(OSError):
        issue_report.save(conn, iid, "실패할 리포트", b"x")
    assert tracker.reports_for(conn, iid) == []


def test_delete_removes_row_and_file(conn):
    iid = _issue(conn)
    rid = issue_report.save(conn, iid, "지울 것", b"x")
    p = issue_report.path_for(iid, rid)
    assert os.path.exists(p)
    assert issue_report.delete(conn, iid, rid) is True
    assert not os.path.exists(p)
    assert tracker.reports_for(conn, iid) == []
    assert issue_report.delete(conn, iid, rid) is False   # 두 번째는 없는 것


def test_delete_removes_row_even_if_file_already_gone(conn):
    """파일만 사라진 상태(수동 정리 등)에서도 행은 지워져야 한다 — 안 그러면
    목록에 영원히 열리지 않는 줄이 남는다."""
    iid = _issue(conn)
    rid = issue_report.save(conn, iid, "고아", b"x")
    os.remove(issue_report.path_for(iid, rid))
    assert issue_report.delete(conn, iid, rid) is True
    assert tracker.reports_for(conn, iid) == []


def test_issue_delete_clears_reports_rows_and_files(conn):
    """이슈를 지우면 리포트도 함께 사라진다(행·파일 둘 다)."""
    iid = _issue(conn)
    rid = issue_report.save(conn, iid, "딸린 리포트", b"x")
    p = issue_report.path_for(iid, rid)
    issues.handle_delete(iid, {"back": ["/issues"]})
    assert not os.path.exists(p)
    c2 = tracker.connect()
    try:
        assert tracker.reports_for(c2, iid) == []
    finally:
        c2.close()


def test_path_for_refuses_non_numeric_parts():
    """경로 조각은 정수 둘로만 만들어진다 — '../' 가 섞일 자리가 없다."""
    with pytest.raises(ValueError):
        issue_report.path_for("../../etc", 1)
    with pytest.raises(ValueError):
        issue_report.path_for(1, "x.html")


def test_handle_upload_returns_url(conn):
    iid = _issue(conn)
    code, text = issue_report_view.handle_upload(iid, "결과", b"<html>ok</html>")
    assert code == 200
    assert text.endswith(f"/issues/{iid}/report/1")
    assert text.startswith("http")


def test_handle_upload_rejects_empty_body(conn):
    iid = _issue(conn)
    code, text = issue_report_view.handle_upload(iid, "빈 것", b"")
    assert code == 400
    assert tracker.reports_for(conn, iid) == []


def test_handle_upload_unknown_issue_is_404():
    code, text = issue_report_view.handle_upload(4242, "없는 이슈", b"x")
    assert code == 404 and "4242" in text


def test_upload_title_defaults_when_missing(conn):
    iid = _issue(conn)
    issue_report_view.handle_upload(iid, "", b"x")
    assert tracker.reports_for(conn, iid)[0]["title"] == "결과 리포트"


def test_card_hidden_when_no_reports():
    """리포트가 없으면 카드 자체가 없다 — 빈 상자가 상세 맨 위를 차지하면
    본문이 한 화면 밀린다."""
    assert issue_report_view.render_card("TOK", 1, []) == ""


def test_card_escapes_title_and_links_to_report(conn):
    iid = _issue(conn)
    rid = issue_report.save(conn, iid, "<script>x</script> 결과", b"x" * 2048)
    html = issue_report_view.render_card("TOK", iid, tracker.reports_for(conn, iid))
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;" in html
    assert f'href="/issues/{iid}/report/{rid}"' in html
    assert "2KB" in html
    assert f'action="/issues/{iid}/report/{rid}/delete"' in html


def test_card_offers_download_link(conn):
    """제목 링크는 열기, 아래 줄은 내려받기 — 폰에서 제목을 누르려다 파일을
    받아 버리면 안 되므로 두 동작이 다른 자리에 있어야 한다."""
    iid = _issue(conn)
    rid = issue_report.save(conn, iid, "받을 것", b"x")
    html = issue_report_view.render_card("TOK", iid, tracker.reports_for(conn, iid))
    assert f'href="/issues/{iid}/report/{rid}?dl=1" download' in html
    assert f'href="/issues/{iid}/report/{rid}" target="_blank"' in html


def test_download_headers_only_when_asked():
    """`?dl=1` 일 때만 첨부다 — 평소 열람이 다운로드가 되면 리포트를 못 읽는다."""
    assert console.report_download_headers(24, 4, False) == ()
    hdrs = dict(console.report_download_headers(24, 4, True))
    assert hdrs["Content-Disposition"] == \
        'attachment; filename="issue24-report4.html"'


def _report_get_block():
    """do_GET 의 리포트 열람 블록 소스 — **주석 줄은 걷어낸다**.

    라우팅이 Handler 메서드 안이라 함수 단위로 못 부르므로 구조를 소스에서
    읽어 강제한다(test_console.py 의 _post_routes_with_token_check 와 같은 기법).
    주석을 안 걷으면 가짜 그물이 된다: 이 블록의 주석이 `REPORT_VIEW_HEADERS`
    를 이름으로 언급하고 있어, 헤더 방출 코드를 통째로 지워도 초록이었다
    (변이 실측 — deploy 게이트 마커 스캔이 주석을 빼는 것과 같은 이유)."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "console.py"), encoding="utf-8").read()
    blk = src.split('elif u.path.startswith("/issues/") and "/report/" in u.path:',
                    1)[1]
    blk = blk.split("\n            elif ", 1)[0]
    return "\n".join(l for l in blk.splitlines()
                     if not l.lstrip().startswith("#"))


def test_report_route_wires_download_and_security_headers():
    """**순수 함수만 재면 배선이 통째로 죽어도 초록이다**(리뷰 I1, 변이 실측:
    헤더 방출 3줄을 pass 로 바꿔도 · dl 판정을 True 로 고정해도 전체 통과).
    상수·판정식이 실제로 응답에 실리는지는 여기서만 잰다."""
    blk = _report_get_block()
    assert "REPORT_VIEW_HEADERS" in blk           # CSP·nosniff 방출
    assert "report_download_headers(" in blk      # 다운로드 헤더 배선
    # 조건이 사라지면 평소 열람이 통째로 다운로드가 된다 — 리포트를 못 읽는다.
    assert 'q.get("dl")' in blk and '== "1"' in blk


def test_download_filename_is_ascii_and_injection_proof():
    """두 정수는 int() 강제라 개행·따옴표가 헤더에 섞일 자리가 없다 —
    `send_header` 는 값에 CRLF 검사를 하지 않으므로 여기가 유일한 방벽이다."""
    name = dict(console.report_download_headers("7", "9", True))["Content-Disposition"]
    assert name.isascii() and "issue7-report9.html" in name
    for bad in ("7\r\nX-Evil: 1", '7"', "../7"):
        with pytest.raises(ValueError):
            console.report_download_headers(bad, 1, True)


def test_detail_page_shows_report_card(conn):
    iid = _issue(conn, "리포트 있는 이슈")
    issue_report.save(conn, iid, "붙인 결과", b"x")
    code, html = issues.render_issue_detail("TOK", iid)
    assert code == 200
    assert "결과 리포트" in html and "붙인 결과" in html


def test_size_label_units():
    assert issue_report_view._size_label(512) == "512B"
    assert issue_report_view._size_label(2048) == "2KB"
    assert issue_report_view._size_label(3 * 1024 * 1024) == "3.0MB"


# ── 라우팅 ────────────────────────────────────────────────────────────────

def test_parse_report_path_accepts_view_and_delete():
    assert console.parse_report_path("/issues/7/report/3") == (7, 3, "")
    assert console.parse_report_path("/issues/7/report/3/delete") == (7, 3, "delete")


def test_parse_report_path_rejects_junk():
    for p in ("/issues/7/report", "/issues/x/report/3", "/issues/7/report/x",
              "/issues/7/report/3/rerun", "/issues/7/report/3/delete/x",
              "/meetings/7/report/3", "/issues/7/report/../../etc"):
        assert console.parse_report_path(p) == (None, None, ""), p


def test_parse_report_path_survives_int_overflow_input():
    """isdecimal 을 통과하지만 int() 가 죽는 입력 — parse_issue_path 와 같은
    함정이다(4300 자리 초과). 500 이 아니라 404 로 떨어져야 한다."""
    assert console.parse_report_path("/issues/1/report/" + "9" * 5000) == (None, None, "")


def test_upload_path_gets_report_limit_not_form_limit():
    # 리포트 + 시안 묶음 한 벌(이슈 #1216) — 묶음 없는 업로드도 같은 문턱이다.
    assert console.post_max_bytes("/issues/24/report") == issue_report.max_upload_bytes()
    assert issue_report.max_upload_bytes() > issue_report.MAX_REPORT_BYTES + issue_report.MAX_BUNDLE_BYTES
    assert console.is_report_upload("/issues/24/report")
    # 변이 가드: 상한 완화가 이웃 경로로 새면 안 된다
    for p in ("/issues/24", "/issues/24/log", "/issues/24/report/1/delete",
              "/issues/new", "/memo"):
        assert console.post_max_bytes(p) == console.MAX_POST_BYTES, p
    # 회의록 업로드 상한은 meetings 플러그인의 행이 든다(판 E) — 플러그인 테스트
    # `test_upload_limit_comes_from_the_plugin_row` 가 잰다.


def test_report_view_headers_block_scripts():
    """기반 CSP(내려받기 `?dl=1` 응답이 그대로 쓰고, 열람 응답은 여기에 마킹 nonce 하나만 더한다 —
    `test_mark_windows.py`)는 스크립트를 막아야 한다 — 리포트가 콘솔과 같은 오리진에
    뜨므로, 스크립트가 살면 그것이 콘솔 페이지의 토큰을 긁어 hard op 를 부를 수
    있다. 이 단언이 없을 땐 CSP 를 `default-src *` 로 바꿔도 전체가 초록이었다."""
    hdrs = dict(console.REPORT_VIEW_HEADERS)
    assert hdrs["X-Content-Type-Options"] == "nosniff"
    csp = hdrs["Content-Security-Policy"]
    assert "default-src 'none'" in csp
    assert "form-action 'none'" in csp
    assert "script-src" not in csp          # 허용 지시자를 새로 열지 않았는지
    assert "sandbox" not in csp             # 링크 이동까지 죽는다(의도적 배제)


def test_report_view_ids_refuses_non_view_paths():
    """삭제 경로로 GET 하면 본문이 나오면 안 된다."""
    assert console.report_view_ids("/issues/1/report/2") == (1, 2)
    assert console.report_view_ids("/issues/1/report/2/delete") == (None, None)
    assert console.report_view_ids("/issues/1/report") == (None, None)
    assert console.report_view_ids("/issues/x/report/2") == (None, None)


def test_report_upload_auth_is_fail_closed(monkeypatch):
    """업로드 토큰은 헤더로 온다. 헤더가 없거나 틀리면 거부, 서버 토큰이 비어도
    거부(fail-closed) — 토큰 파일이 사라진 상태에서 열리면 안 된다."""
    import auth
    monkeypatch.setattr(console, "_read_token", lambda: "T")
    assert auth.header_ok({"X-Watchdog-Token": "T"}) is True
    assert auth.header_ok({}) is False
    assert auth.header_ok({"X-Watchdog-Token": "x"}) is False
    monkeypatch.setattr(console, "_read_token", lambda: "")
    assert auth.header_ok({"X-Watchdog-Token": "x"}) is False
    assert auth.header_ok({"X-Watchdog-Token": ""}) is False


def test_card_carries_csrf_token_on_delete_form():
    """삭제 폼에 토큰이 빠지면 버튼이 영구 403 이다 — 눌러 보기 전엔 안 보인다."""
    conn = tracker.connect()
    try:
        iid = _issue(conn)
        issue_report.save(conn, iid, "지울 것", b"x")
        html = issue_report_view.render_card("TOK123", iid, tracker.reports_for(conn, iid))
    finally:
        conn.close()
    assert 'name="token"' in html and "TOK123" in html


def test_delete_keeps_no_row_when_file_removal_fails(conn, monkeypatch):
    """파일 삭제가 실패해도 행은 사라진다 — 파일만 지워지고 행이 남으면 카드에
    누를 수 없는 줄이 남는다.

    **이 테스트는 순서를 재지 못한다**(옛 순서에서도 초록이다 — 변이 실측):
    파일 삭제 예외는 어느 순서에서든 삼켜지기 때문이다. 순서를 재는 것은 아래
    test_delete_leaves_file_when_db_delete_fails 다."""
    iid = _issue(conn)
    rid = issue_report.save(conn, iid, "지울 것", b"x")

    def boom(*a, **k):
        raise OSError("read-only fs")

    monkeypatch.setattr(issue_report.os, "remove", boom)
    assert issue_report.delete(conn, iid, rid) is True
    assert tracker.reports_for(conn, iid) == []


def test_delete_leaves_file_when_db_delete_fails(conn, monkeypatch):
    """DB 쓰기가 실패하면(writer 셋이 붙는 DB라 `database is locked` 는 실재한다)
    행도 파일도 남아야 한다 — 즉 **행을 먼저 지운다**. 반대 순서면 파일만
    사라지고 행이 남아, 카드에는 링크가 뜨는데 누르면 404 인 상태가 된다
    (save 가 롤백까지 넣어 막은 바로 그 상태, 리뷰 I3)."""
    iid = _issue(conn)
    rid = issue_report.save(conn, iid, "지울 것", b"x")
    p = issue_report.path_for(iid, rid)

    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(issue_report.tracker, "delete_report", boom)
    with pytest.raises(sqlite3.Error):
        issue_report.delete(conn, iid, rid)
    assert os.path.exists(p)                      # 파일이 먼저 사라지면 안 된다
    assert len(tracker.reports_for(conn, iid)) == 1


def test_saved_file_permissions_are_private(conn):
    """리포트엔 소스 diff 가 들어간다 — ~/.watchdog 의 다른 비밀값과 같은 권한."""
    iid = _issue(conn)
    rid = issue_report.save(conn, iid, "권한", b"x")
    assert oct(os.stat(issue_report.path_for(iid, rid)).st_mode)[-3:] == "600"
    assert oct(os.stat(os.path.dirname(
        issue_report.path_for(iid, rid))).st_mode)[-3:] == "700"


def test_issue_path_parser_knows_report_action():
    """catch-all(handle_update)로 흘러 제목·본문을 빈 값으로 덮어쓰지 않게,
    'report' 는 알려진 action 이어야 한다(log·session 과 같은 안전망)."""
    assert console.parse_issue_path("/issues/24/report") == (24, "report")


# ── 손글씨 조각 게이트(이슈 #238) ────────────────────────────────────────
# 08-27 밤부터 세션들이 diff-report 를 건너뛰고 1~5KB 손글씨 HTML 로 close
# 게이트만 통과시켰다. 마커 없는 HTML 은 사유 없인 거절, 사유는 제목에 박힌다.

_TOOL_HTML = (b'<!doctype html><html><head>'
              b'<meta name="generator" content="diff-report">'
              b'</head><body>r</body></html>')
_HAND_HTML = b'<h2>results</h2><p>hand-written fragment</p>'


def test_gate_passes_tool_output_untouched():
    ok, title = issue_report.gate_handmade(_TOOL_HTML, "", "1차 구현")
    assert ok and title == "1차 구현"


def test_gate_refuses_handmade_without_reason():
    ok, msg = issue_report.gate_handmade(_HAND_HTML, "", "1차 구현")
    assert not ok
    # 거절문이 곧 교육이다 — 절차(diff-report)와 두 범위 형태를 말해야 한다.
    assert "diff-report" in msg and "--plain" in msg
    # 도구 자리는 관제소 CLI 다 — claude-home 의 옛 자리를 적지 않는다(이슈 #2294 판 A, #1052 규칙).
    assert f"{issue_report.config.CLI_BIN}/watchdog diff-report" in msg and "~/.claude/tools" not in msg
    assert "develop..HEAD" in msg and "^..<" in msg


def test_gate_refuses_blank_reason_like_missing():
    ok, _ = issue_report.gate_handmade(_HAND_HTML, "   ", "t")
    assert not ok


def test_gate_lets_handmade_through_with_reason_stamped_in_title():
    ok, title = issue_report.gate_handmade(_HAND_HTML, "diff 없는 조사", "점검 결과")
    assert ok and title == "점검 결과 · 손글씨(diff 없는 조사)"


def test_gate_reason_without_title_builds_one():
    ok, title = issue_report.gate_handmade(_HAND_HTML, "diff 없는 조사", "")
    assert ok and title == "손글씨 리포트(diff 없는 조사)"


def test_gate_mark_matches_diff_report_output():
    """마커 문자열이 diff_report.py 가 실제로 박는 것과 같은지 — 한쪽만 바꾸면
    도구 산출물 전부가 손글씨로 오판된다(양쪽 상수 동기화 그물)."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "diff-report", "diff_report.py"),
        encoding="utf-8").read()
    assert issue_report.GENERATOR_MARK.decode() in src


# CLI(main) 수준 — 게이트 함수만이 아니라 인자 파싱·거절 지점을 실제 프로세스로
# 잰다. WATCHDOG_OPS 를 죽은 포트로 줘 네트워크 업로드는 절대 안 나간다 —
# "관제소에 닿지 못했다" 가 곧 게이트 통과의 증거다.
import subprocess

_CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "bin", "issue-report")


def _run_cli(tmp_path, html, *extra):
    f = tmp_path / "r.html"
    f.write_bytes(html)
    env = dict(os.environ, WATCHDOG_TOKEN="t",
               WATCHDOG_OPS="http://127.0.0.1:1")
    return subprocess.run([sys.executable, _CLI, "1", str(f), *extra],
                          capture_output=True, text=True, env=env)


def test_cli_refuses_handmade_before_any_network(tmp_path):
    r = _run_cli(tmp_path, _HAND_HTML, "제목")
    assert r.returncode == 1
    assert "도구 산출물이 아니다" in r.stderr
    assert "닿지 못했다" not in r.stderr, "거절이 네트워크 전에 서야 한다"


def test_cli_plain_equals_form_caught_as_format_error(tmp_path):
    """`--plain=사유` 는 위치 인자로 흘러 제목이 되고 '마커 없음' 오진을
    낳는다(#238 리뷰 Minor) — 형식 오류로 명시 거절해야 한다."""
    r = _run_cli(tmp_path, _HAND_HTML, "제목", "--plain=사유")
    assert r.returncode == 1 and "등호" in r.stderr


def test_cli_plain_with_reason_passes_gate(tmp_path):
    r = _run_cli(tmp_path, _HAND_HTML, "제목", "--plain", "diff 없는 조사")
    assert r.returncode == 1 and "닿지 못했다" in r.stderr


def test_cli_tool_output_passes_gate(tmp_path):
    r = _run_cli(tmp_path, _TOOL_HTML, "제목")
    assert r.returncode == 1 and "닿지 못했다" in r.stderr


@pytest.mark.parametrize("flag", ["--commit=abc1234", "--no-visible-change=이유"])
def test_cli_equals_forms_refused(tmp_path, flag):
    """`--x=값` 은 위치 인자로 흘러 제목이 된다 — `--plain=` 과 같이 형식 오류로 거절한다(요건 줄 9단계)."""
    r = _run_cli(tmp_path, _TOOL_HTML, "제목", flag)
    assert r.returncode == 1 and "등호" in r.stderr and "닿지 못했다" not in r.stderr


@pytest.mark.parametrize("extra", [("--commit",), ("--commit", "--assets"), ("--no-visible-change",),
                                   ("--no-visible-change", "   ")])
def test_cli_missing_values_refused(tmp_path, extra):
    r = _run_cli(tmp_path, _TOOL_HTML, "제목", *extra)
    assert r.returncode == 1 and "닿지 못했다" not in r.stderr


def _git_repo(path):
    """커밋 하나짜리 저장소 → 그 40자 sha. 파일 내용에 경로를 넣어 저장소마다 sha 가 갈린다."""
    path.mkdir()
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    (path / "a").write_text(str(path))
    subprocess.run(["git", "-C", str(path), "add", "a"], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-qm", "a"], check=True, env=env)
    return subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()


def test_cli_commit_and_reason_pass_to_network(tmp_path):
    sha = _git_repo(tmp_path / "repo")
    r = _run_cli(tmp_path, _TOOL_HTML, "제목", "--commit", sha[:7], "--repo", str(tmp_path / "repo"),
                 "--no-visible-change", "문서만")
    assert r.returncode == 1 and "닿지 못했다" in r.stderr


# --commit 이 저장소에 있는지(이슈 #1822) — 없는 sha 를 받으면 다음 회차 req-check base 가 그 값을 내고
# req-compare 가 「기준 커밋을 못 찾는다」로 거절한다.
def test_resolve_commit_expands_short_sha(tmp_path):
    sha = _git_repo(tmp_path / "repo")
    full, repo, why = issue_report.resolve_commit(sha[:11].upper(), [str(tmp_path / "repo")])
    assert (full, repo, why) == (sha, str(tmp_path / "repo"), "")


def test_resolve_commit_refuses_missing_sha_with_fix_command(tmp_path):
    sha = _git_repo(tmp_path / "repo")
    wrong = sha[:9] + ("0" if sha[9] != "0" else "1") + sha[10:11]   # #1818 처럼 한 글자가 틀린 11자리
    full, _repo, why = issue_report.resolve_commit(wrong, [str(tmp_path / "repo")])
    assert full == "" and "저장소에 없다" in why and str(tmp_path / "repo") in why
    assert "rev-parse HEAD" in why and "--repo" in why


@pytest.mark.parametrize("bad", ["HEAD", "main", "abc12", "g" * 40, "a" * 41])
def test_resolve_commit_refuses_non_hash_without_asking_git(tmp_path, bad):
    """HEAD·브랜치 이름은 rev-parse 가 풀지만 올리는 순간의 값이라 기록이 못 된다."""
    _git_repo(tmp_path / "repo")
    full, _repo, why = issue_report.resolve_commit(bad, [str(tmp_path / "repo")])
    assert full == "" and "커밋 해시" in why


def test_resolve_commit_skips_non_repos_and_finds_later_candidate(tmp_path):
    sha = _git_repo(tmp_path / "repo")
    (tmp_path / "plain").mkdir()
    other = tmp_path / "other"
    _git_repo(other)
    full, repo, _why = issue_report.resolve_commit(
        sha, [str(tmp_path / "nope"), str(tmp_path / "plain"), str(other), str(tmp_path / "repo")])
    assert (full, repo) == (sha, str(tmp_path / "repo"))
    _f, _r, why = issue_report.resolve_commit("1" * 40, [str(tmp_path / "plain"), str(other)])
    assert str(other) in why and str(tmp_path / "plain") not in why


def test_commit_repos_explicit_repo_is_the_only_candidate():
    assert issue_report.commit_repos("/x", "/cwd", "/assets") == ["/x"]
    assert issue_report.commit_repos("", "/cwd", "/cwd") == ["/cwd", issue_report.EDGESQUARE_MAIN]


def test_cli_refuses_missing_commit_before_network(tmp_path):
    _git_repo(tmp_path / "repo")
    r = _run_cli(tmp_path, _TOOL_HTML, "제목", "--commit", "1" * 40, "--repo", str(tmp_path / "repo"))
    assert r.returncode == 1 and "저장소에 없다" in r.stderr and "닿지 못했다" not in r.stderr


def test_cli_finds_commit_from_cwd_repo(tmp_path):
    sha = _git_repo(tmp_path / "repo")
    f = tmp_path / "r.html"
    f.write_bytes(_TOOL_HTML)
    env = dict(os.environ, WATCHDOG_TOKEN="t", WATCHDOG_OPS="http://127.0.0.1:1")
    r = subprocess.run([sys.executable, _CLI, "1", str(f), "제목", "--commit", sha[:8]],
                       capture_output=True, text=True, env=env, cwd=str(tmp_path / "repo"))
    assert r.returncode == 1 and "닿지 못했다" in r.stderr


def test_cli_repo_without_commit_refused(tmp_path):
    r = _run_cli(tmp_path, _TOOL_HTML, "제목", "--repo", str(tmp_path))
    assert r.returncode == 1 and "--commit 과 함께" in r.stderr


def test_cli_sends_full_sha_to_server(tmp_path):
    """짧은 sha 는 40자로 풀려 서버에 간다 — 다음 회차 비교 기준이 그 값이다."""
    import http.server
    import threading
    sha = _git_repo(tmp_path / "repo")
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"http://x/report/1")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.handle_request, daemon=True)
    t.start()
    f = tmp_path / "r.html"
    f.write_bytes(_TOOL_HTML)
    env = dict(os.environ, WATCHDOG_TOKEN="t", WATCHDOG_OPS=f"http://127.0.0.1:{srv.server_port}")
    r = subprocess.run([sys.executable, _CLI, "1", str(f), "제목", "--commit", sha[:7],
                        "--repo", str(tmp_path / "repo")], capture_output=True, text=True, env=env, timeout=30)
    t.join(5)
    srv.server_close()
    assert r.returncode == 0, r.stderr
    assert seen and f"commit={sha}" in seen[0]


# ── 폰 뒤로 단추(이슈 #20200 판 1 작업 3) ───────────────────────────────

def test_view_bar_has_stage_and_back_button():
    """리포트 열람 바 — 단계 3·부모는 이슈 정보. 뒤로 단추가 맨 앞이고 지금 링크는 그대로다."""
    bar = issue_report_view.view_bar(12, "t", "r")
    assert 'data-stage="3" data-parent="/issues/12"' in bar and 'data-stage-name="#12 리포트"' in bar
    first = re.search(r"<a\b[^>]*>", bar).group(0)
    assert 'class="stg-back"' in first and "data-stage-back" in first
    assert 'href="/issues/12"' in first and 'aria-label="뒤로 — #12 정보"' in first
    assert "<svg" in bar and "msr" not in bar                   # 아이콘 폰트가 없는 창 — 인라인 SVG
    assert "→ 관제소 이슈로" in bar                              # 지금 링크는 그대로
    assert "a.stg-back[data-stage-back]{display:none}" in bar and "pointer:coarse" in bar


def test_stage_attrs_and_back_button_under_relay_prefix(monkeypatch):
    """사외 길 접두 — 단추 href 는 접두를 달고 data-parent 는 접두 없는 앱 주소다."""
    import config
    monkeypatch.setattr(config, "base_path", lambda: "/watchdog/c/alice")
    bar = issue_report_view.view_bar(12, "t", "r")
    assert 'data-parent="/issues/12"' in bar
    assert 'class="stg-back" href="/watchdog/c/alice/issues/12"' in bar


def test_view_with_nonce_runs_stageback(conn):
    """nonce 가 있으면 뒤로 단추 스크립트가 같은 nonce 로 돈다(CSP 는 그대로 nonce 하나). 없으면 스크립트가 없다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = issue_report.save(conn, iid, "회차", b"<html><body>R</body></html>")
    data = issue_report.read(conn, iid, rid)
    withn = issue_report_view.with_view_bar(conn, iid, rid, data, nonce="n1").decode("utf-8")
    plain = issue_report_view.with_view_bar(conn, iid, rid, data).decode("utf-8")
    scripts = [s for s in re.findall(r'<script nonce="n1">(.*?)</script>', withn, re.S) if "wd.stage.names" in s]
    assert len(scripts) == 1
    assert "<script" not in plain and "data-stage-back" in plain


def test_view_opened_directly_boots_the_phone_shell(conn):
    """알림이나 링크로 바로 연 리포트도 폰 껍데기로 갈아탄다(이슈 #20769) — 안 그러면 이 문서에만 하단 줄과 부하 띠가 없다.
    부트는 본문과 다른 스크립트보다 앞이고, 서버가 싣지 않기로 한 요청(칸 문서, 끈 폰)과 내려받기에는 없다."""
    import ui
    iid = tracker.create(conn, "이슈", size="M")
    rid = issue_report.save(conn, iid, "회차", b"<html><body>R</body></html>")
    data = issue_report.read(conn, iid, rid)

    def view(on, nonce="n1"):
        ui.set_stage_boot(on)
        try:
            return issue_report_view.with_view_bar(conn, iid, rid, data, nonce=nonce).decode("utf-8")
        finally:
            ui.set_stage_boot(False)
    boot = f'<script nonce="n1">{ui.STAGEBOOT_JS}</script>'
    assert f"<body>{boot}" in view(True)
    assert boot not in view(False)
    assert "<script" not in view(True, nonce=None)
