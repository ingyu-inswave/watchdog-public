"""UX 감사(이슈 #240 E3, γ 묶음) — /merge 이력 상한 · /notifications 머리
버튼·50건 페이징·칩 · /plan 「제외」 44px · /ai 기간 칩 · /projects 브리프
3줄 · `bin/console post` CLI.

감사 표(docs/ux-audit-2026-09.md)의 행 문구가 계약이다."""
import http.server
import importlib.machinery
import importlib.util
import io
import os
import sys
import threading
from contextlib import redirect_stdout

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import merge_queue  # noqa: E402
import notifications  # noqa: E402
import notify  # noqa: E402
import plan  # noqa: E402
import projects  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole, css_rule  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------- E3-15 /merge

def _seed_merges(n_closed, n_open=1):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "이슈", size="M")
        for i in range(n_closed):
            rid = tracker.merge_req_create(conn, iid, f"closed-{i:03d}", "초록")
            assert rid, i
            tracker.merge_req_mark(conn, rid, "merged")
        for i in range(n_open):
            assert tracker.merge_req_create(conn, iid, f"open-{i}", "초록")
    finally:
        conn.close()


def test_merge_default_shows_recent_closed_only():
    """종결 20건이면 기본 화면은 최근 15건 — 16번째(가장 오래된 쪽)는 없다.
    활성(waiting)은 개수와 무관하게 전부 있다."""
    _seed_merges(20)
    html = merge_queue.render_page("T")
    # id 내림차순이라 closed-019 가 가장 최근, closed-004 가 16번째다.
    assert "closed-019" in html and "closed-005" in html
    assert "closed-004" not in html and "closed-000" not in html
    assert "open-0" in html
    # 이슈 #2413 판 1 — 「종결 N건 더」가 오늘 끝남 맨 아래 「오늘 N건 더 · 전부 보기(M건)」로
    assert "오늘 5건 더 · 전부 보기(21건)" in html and 'href="/merge?all=1"' in html


def test_merge_all_shows_everything():
    _seed_merges(20)
    html = merge_queue.render_page("T", show_all=True)
    assert "closed-004" in html and "closed-000" in html
    assert "all=1" not in html and "최근만 보기" in html


def test_merge_no_link_when_nothing_hidden():
    """잘린 것이 없으면 「…건 더」는 없다 — 전부 보기 길(취소·옛 행)은 늘 남는다(이슈 #2413 판 1)."""
    _seed_merges(3)
    html = merge_queue.render_page("T")
    assert "건 더 · " not in html and "최근만 보기" not in html
    assert "전부 보기(4건)" in html


def test_merge_route_passes_all_param():
    _seed_merges(20)
    with LiveConsole() as c:
        _s, plain = c.get("/merge")
        _s, everything = c.get("/merge?all=1")
    assert "closed-004" not in plain and "closed-004" in everything


# ------------------------------------------------- E3-17 · E3-18 /notifications

def _seed_notifs(n, kind="batch"):
    conn = tracker.connect()
    try:
        for i in range(n):
            notify.emit(kind, f"알림 {i:03d}", now=f"2026-08-21T12:{i % 60:02d}:00",
                        conn=conn)
    finally:
        conn.close()


def _rows(html):
    return html.count('<a class="row')


def test_read_all_button_is_in_header_and_44px():
    _seed_notifs(3)
    html = notifications.render_page("tok")
    form = html.index('action="/notifications/read"')
    first_row = html.index('class="row')
    assert form < first_row, "「모두 읽음」은 목록 위 머리에 있어야 한다"
    # 44px 은 인라인이 아니라 공용 `.btn` 의 터치 하한(shell.css coarse 블록)이 준다 — 인라인 44px 은
    # 마우스 화면에서 혼자 큰 버튼이 됐다(#1077). 렌더 높이는 tests/live/layout.mjs [16] 이 폰 44·데스크탑 32 로 잰다.
    assert 'class="btn ghost wide"' in html[form:form + 400]
    assert "min-height:44px" not in html[form:form + 400]
    assert "미확인 요구 3건" in html
    # 302 계약은 종전 그대로(handle_read all=1 → /notifications).
    assert notifications.handle_read({"all": ["1"]}) == (200, "", "/notifications")


def test_read_all_button_absent_when_nothing_unread():
    _seed_notifs(2)
    conn = tracker.connect()
    try:
        notify.mark_all_read(conn)
    finally:
        conn.close()
    assert 'action="/notifications/read"' not in notifications.render_page("tok")


def test_default_page_is_50_rows_with_more_link():
    _seed_notifs(60)
    html = notifications.render_page("tok")
    assert _rows(html) == 50
    assert "알림 059" in html and "알림 009" not in html
    assert 'href="/notifications?n=100"' in html and "더 보기" in html


def test_more_param_extends_and_ends():
    _seed_notifs(60)
    html = notifications.render_page("tok", n=100)
    assert _rows(html) == 60 and "알림 009" in html and "알림 000" in html
    assert "더 보기(다음" not in html


def test_more_link_keeps_kind():
    _seed_notifs(60, kind="merge")
    html = notifications.render_page("tok", kind="merge")
    assert 'href="/notifications?n=100&amp;kind=merge"' in html


def test_parse_n_guard():
    assert notifications.parse_n("") == 50
    assert notifications.parse_n("abc") == 50
    assert notifications.parse_n("-5") == 50
    assert notifications.parse_n("100") == 100
    assert notifications.parse_n("999999") == notifications.MAX_N


def test_route_passes_n_param():
    _seed_notifs(60)
    with LiveConsole() as c:
        _s, plain = c.get("/notifications")
        _s, more = c.get("/notifications?n=100")
    assert _rows(plain) == 50 and _rows(more) == 60


def test_chips_are_five_plus_more_and_wrap_on_phone():
    """칩 21~33개를 한 줄 가로 스크롤로 두던 E3-18 은 이슈 #2308 판 3(판단 9·17)이 걷었다 — 칩은 「모두」+넷+「갈래 더」
    여섯이고 폰에서도 감싼다(두 줄, 잘림 0). 0건 종류를 숨기던 규칙도 없다 — 나머지 종류는 「갈래 더」 목록에 모두 남는다."""
    _seed_notifs(2, kind="batch")
    html = notifications.render_page("tok", kind="merge")
    chips = html[html.index('class="chips nchips"'):html.index('</div>', html.index('class="chips nchips"'))]
    assert 'value="batch"' in chips and 'value="nightly"' in chips    # 「갈래 더」 목록 — 0건 종류도 남는다
    assert 'value="merge" checked' in chips                          # 지금 보는 종류는 체크돼 있다
    assert "nowrap;overflow-x:auto" not in notifications._CSS
    assert ".nchips{position:relative;flex-wrap:wrap}" in notifications._CSS


# ------------------------------------------------------------- E3-19 /plan

def test_plan_exclude_button_44px_on_coarse_pointer():
    css = plan._CSS
    coarse = css[css.index("@media (pointer:coarse)"):]
    rule = coarse[:coarse.index("}\n}") + 1]
    assert ".rowact button{min-width:44px;min-height:44px" in rule
    # 110px(#780 T7-f, 리뷰 Minor 2) — ✋해제 버튼이 min-width:44px 를 글자가
    # 밀어 실측 48px 라 104px 판은 justify-content:flex-end 라 왼쪽으로 넘쳤다.
    assert ".rowact{width:110px;padding-left:8px}" in rule
    # 행 메뉴 ⋯ 도 터치에선 44px(#780 T7-b) — 데스크톱 26px 규칙은 그대로다.
    assert ".rowact .rowmenu>summary{min-width:44px;min-height:44px}" in rule
    assert ".rowact .rowmenu>summary{min-width:26px;min-height:26px}" in css
    # 문서 순서로 이긴다(특이도가 같다) — coarse 규칙이 데스크톱 26px 규칙보다
    # **뒤**에 있어야 터치에서 44px 가 이긴다(#780 T7-h, 리뷰 Minor 7 — 순서가
    # 뒤집히면 특이도가 같아 조용히 26px 로 되돌아간다, 실행 그물이 없었다).
    assert (css.index(".rowact .rowmenu>summary{min-width:26px;min-height:26px}")
            < css.index(".rowact .rowmenu>summary{min-width:44px;min-height:44px}"))
    # 데스크톱 밀도는 그대로다.
    assert "font-size:11.5px" in css_rule(css, ".rowact button")


# ---------------------------------------------------------- E3-21 /projects

def test_projects_brief_clamped_with_title(tmp_path):
    conn = tracker.connect()
    try:
        pid = tracker.project_create(conn, "long-brief", "긴 브리프")
        tracker.brief_set(conn, pid, "# 제목\n" + "아주 긴 문단 " * 80)
    finally:
        conn.close()
    html = projects.render_projects_page("tok")
    assert "-webkit-line-clamp:3" in html
    assert 'class="row-detail brief" title="아주 긴 문단' in html


# ------------------------------------------------------ E3-23 bin/console

def _load_cli():
    path = os.path.join(ROOT, "bin", "console")
    spec = importlib.util.spec_from_loader(
        "console_cli", importlib.machinery.SourceFileLoader("console_cli", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cli = _load_cli()


class _Stub:
    """토큰 있는 폼 POST 를 받아 302 를 내는 가짜 관제소. 무엇을 받았는지
    기록한다 — 네트워크 없이 요청 형태를 잰다."""

    def __init__(self, status=302, location="/issues/7", body="denied", ctype=""):
        self.seen = []
        stub = self
        payload = body.encode()

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                stub.seen.append({
                    "path": self.path, "body": self.rfile.read(n).decode(),
                    "hdr": self.headers.get("X-Watchdog-Token"),
                    "ctype": self.headers.get("Content-Type")})
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                if ctype:
                    self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *a):
                pass
        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        self.t = threading.Thread(target=self.srv.serve_forever,
                                  kwargs={"poll_interval": 0.05}, daemon=True)

    def __enter__(self):
        self.t.start()
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()
        self.srv.server_close()


def _run(argv):
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(["console"] + argv)
    return code, out.getvalue()


def test_cli_posts_form_with_token_and_prints_location(monkeypatch):
    monkeypatch.setenv("WATCHDOG_TOKEN", "sekrit")
    with _Stub() as s:
        monkeypatch.setenv("WATCHDOG_OPS", s.base)
        code, out = _run(["post", "/issues/7/sched", "mode=off", "back=/plan"])
    assert code == 0
    assert out.strip() == "302 Location: /issues/7"
    req = s.seen[0]
    assert req["path"] == "/issues/7/sched"
    assert req["body"] == "token=sekrit&mode=off&back=%2Fplan"
    assert req["hdr"] == "sekrit"
    assert req["ctype"] == "application/x-www-form-urlencoded"


def test_cli_repeated_keys_and_file_value(monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_TOKEN", "t")
    f = tmp_path / "body.txt"
    f.write_text("긴 본문\n", encoding="utf-8")
    with _Stub() as s:
        monkeypatch.setenv("WATCHDOG_OPS", s.base)
        code, _ = _run(["post", "/memo", "mute=batch", "mute=merge",
                        f"text=@{f}"])
    assert code == 0
    assert s.seen[0]["body"] == ("token=t&mute=batch&mute=merge"
                                 "&text=%EA%B8%B4+%EB%B3%B8%EB%AC%B8%0A")


def test_cli_exit_nonzero_on_4xx(monkeypatch, capsys):
    monkeypatch.setenv("WATCHDOG_TOKEN", "t")
    with _Stub(status=403, location="") as s:
        monkeypatch.setenv("WATCHDOG_OPS", s.base)
        code, out = _run(["post", "/issues/7/pin"])
    assert code == 1 and out == ""
    assert "실패 403" in capsys.readouterr().err
    assert len(s.seen) == 1


def test_cli_exit_nonzero_on_308(monkeypatch, capsys):
    """평문 포트의 308 은 실패다(이슈 #732 A1) — 콘솔은 302 만 내므로 308 은
    https 콘솔이 평문 포트로 잘못 갔다는 신호다. 코드와 Location 을 stderr
    에 낸다(4xx 는 head 를 내는 것과 다른 경로)."""
    monkeypatch.setenv("WATCHDOG_TOKEN", "t")
    with _Stub(status=308,
              location="https://192.0.2.8:8097/issues/7/pin") as s:
        monkeypatch.setenv("WATCHDOG_OPS", s.base)
        code, out = _run(["post", "/issues/7/pin"])
    assert code == 1 and out == ""
    err = capsys.readouterr().err
    assert "308" in err
    assert "https://192.0.2.8:8097/issues/7/pin" in err


def _post_200(monkeypatch, path, body, ctype):
    monkeypatch.setenv("WATCHDOG_TOKEN", "t")
    with _Stub(status=200, location="", body=body, ctype=ctype) as s:
        monkeypatch.setenv("WATCHDOG_OPS", s.base)
        return _run(["post", path])


def _preflight_html():
    """발사 전 확인 화면과 같은 꼴 — 본문 끝 재제출 폼이 `pf_force=1` 을 싣는다. 4KB 넘게
    채워 둔다(옛 CLI 는 본문 머리 4KB 만 읽어 끝의 폼을 못 봤다)."""
    import ui
    return ui.page("이슈 #1270 발사 전 확인",
                   '<div class="card"><div class="card-head"><span class="card-title">'
                   + ui.icon("hourglass_top") + ' 선행 미완</span></div>'
                   + '<p class="meta">' + "가" * 3000 + '</p></div>'
                   + '<div class="card"><form action="/issues/1270/session" method="post">'
                   + ui.hidden("token", "t") + ui.hidden("pf_force", "1") + '</form></div>')


def test_cli_html_200_is_not_acted_exit_3(monkeypatch, capsys):
    """POST 에 HTML 200 이 오면 성공이 아니다(이슈 #1271) — 폼 핸들러는 동작하면 302 를 내므로
    HTML 200 은 안내 화면이다. 2026-10-24 `/issues/1270/session` 이 「200」·종료코드 0 으로 찍혀
    세션이 떴다고 보고됐지만 프리플라이트 화면이었다. 화면 제목과 넘기는 칸을 stderr 에 낸다."""
    code, out = _post_200(monkeypatch, "/issues/1270/session", _preflight_html(),
                          "text/html; charset=utf-8")
    err = capsys.readouterr().err
    assert code == cli.NOT_ACTED == 3 and out == ""
    assert "동작하지 않았다" in err
    assert "이슈 #1270 발사 전 확인 — 선행 미완" in err and "hourglass_top" not in err
    assert "pf_force=1" in err


def _real_preflight(conn, monkeypatch, body, fail=False):
    """issues.py 가 실제로 그리는 발사 전 확인 화면 — CLI 가 읽는 카드 제목이 그 글과 같아야 한다."""
    import issues
    import preflight
    monkeypatch.setattr(preflight, "check_body", lambda b: (
        ([{"label": "ssh 192.0.2.99 (22)", "ok": False, "detail": "timed out"}], "timed out")
        if fail else ([], "")))
    iid = tracker.create(conn, "이슈", body=body, size="M")
    return issues._preflight_page(iid, tracker.get(conn, iid), {"token": ["t"]})


def test_cli_preflight_advice_only_says_resend_without_asking(conn, monkeypatch, capsys):
    """판 짜기 권고 카드뿐이면 묻지 말고 pf_force=1 로 다시 보내라고 지시한다(이슈 #1283) —
    「화면을 읽고」만 적었더니 #1270·#1282 세션이 그 권고에 멈춰 사용자에게 되물었다."""
    page = _real_preflight(conn, monkeypatch, "본문 한 줄")
    code, _ = _post_200(monkeypatch, "/issues/1282/session", page, "text/html; charset=utf-8")
    err = capsys.readouterr().err
    assert code == 3 and "판 짜기가 안 됐다" in err
    assert "사람에게 묻지 말고" in err and "pf_force=1" in err and "화면을 읽고" not in err


def test_cli_preflight_reachability_failure_says_hold(conn, monkeypatch, capsys):
    """도달성 실패가 섞이면 권고가 아니다 — 넘기지 말라고 한다(판 짜기 카드가 같이 떠도)."""
    page = _real_preflight(conn, monkeypatch, "ssh 192.0.2.99 확인", fail=True)
    code, _ = _post_200(monkeypatch, "/issues/9/session", page, "text/html; charset=utf-8")
    err = capsys.readouterr().err
    assert code == 3 and "넘기지 마라" in err and "사람에게 묻지 말고" not in err


def test_cli_html_200_reads_bypass_from_page_end(monkeypatch, capsys):
    """넘기는 칸은 화면 끝 재제출 폼에서 읽는다 — 경로별 기본이 없는 `/inbox/<id>/launch`(같은
    프리플라이트를 그린다)로 잰다. 본문 머리 4KB 만 읽으면 이 칸을 못 본다."""
    code, _ = _post_200(monkeypatch, "/inbox/5/launch", _preflight_html(), "text/html; charset=utf-8")
    assert code == 3 and "pf_force=1" in capsys.readouterr().err


def test_cli_html_200_confirm_page_hints_confirm(monkeypatch, capsys):
    """배치 「지금 실행」 확인 1단(`batch._confirm_page`)도 HTML 200 — 넘기는 칸은 `confirm=1`."""
    import batch
    page = batch._confirm_page("정말 지금 띄울까", "nightly 세션을 한 번 띄운다.",
                               "/batch/3/run", "t", "지금 실행")
    code, out = _post_200(monkeypatch, "/batch/3/run", page, "text/html; charset=utf-8")
    err = capsys.readouterr().err
    assert code == 3 and out == ""
    assert "정말 지금 띄울까 — nightly 세션을 한 번 띄운다." in err
    assert "confirm=1" in err


def test_cli_html_200_judged_by_body_head_without_ctype(monkeypatch, capsys):
    """Content-Type 이 없어도 본문 머리(`<!doctype`)로 HTML 을 잰다 — 넘기는 칸을 화면에서
    못 찾으면 경로별 기본(`/issues/<N>/session` → pf_force)으로 안내한다."""
    code, _ = _post_200(monkeypatch, "/issues/9/session",
                        "<!DOCTYPE html><title>관제소 · x</title><div class=\"card\">안내</div>", "")
    err = capsys.readouterr().err
    assert code == 3 and "화면: x — 안내" in err and "pf_force=1" in err


@pytest.mark.parametrize("body,ctype", [('{"ok": true}', "application/json"),
                                        ("ok", "text/plain; charset=utf-8")])
def test_cli_json_or_plain_200_is_success(monkeypatch, body, ctype):
    """결과를 본문으로 주는 끝점(`/api/…` JSON, `/issues/reorder` 평문)의 200 은 그대로 성공이다."""
    code, out = _post_200(monkeypatch, "/issues/reorder", body, ctype)
    assert code == 0 and out.strip() == "200"


@pytest.mark.parametrize("msg,want", [("실행됨: restart-slot\nok", 0), ("실패: restart-slot\nboom", 1)])
def test_cli_result_page_routes_print_result(monkeypatch, msg, want):
    """`/op` 는 결과를 HTML 200 화면으로 준다(`handle_op`) — 그 글이 결과이고 「실패」면 1."""
    import ui
    code, out = _post_200(monkeypatch, "/op", ui.message_page(msg), "text/html; charset=utf-8")
    assert code == want and out.strip() == "200 " + msg.split("\n")[0]


def test_cli_exit_1_on_404(monkeypatch, capsys):
    monkeypatch.setenv("WATCHDOG_TOKEN", "t")
    with _Stub(status=404, location="", body="<!doctype html>없는 주소",
               ctype="text/html; charset=utf-8") as s:
        monkeypatch.setenv("WATCHDOG_OPS", s.base)
        code, out = _run(["post", "/nope"])
    assert code == 1 and out == "" and "실패 404" in capsys.readouterr().err


def test_cli_dry_run_sends_nothing_and_masks_token(monkeypatch):
    monkeypatch.setenv("WATCHDOG_TOKEN", "sekrit")
    with _Stub() as s:
        monkeypatch.setenv("WATCHDOG_OPS", s.base)
        code, out = _run(["post", "/batch/3/run", "x=1", "--dry-run"])
    assert code == 0 and s.seen == []
    assert f"POST {s.base}/batch/3/run" in out
    assert "token=***&x=1" in out and "sekrit" not in out


def test_cli_rejects_bad_args():
    assert cli.parse_args(["get", "/x"])[3] == cli.USAGE
    assert "경로" in cli.parse_args(["post", "issues/1/pin"])[3]
    assert "경로" in cli.parse_args(["post", "//evil"])[3]
    assert "키=값" in cli.parse_args(["post", "/x", "novalue"])[3]
    assert "쓸 수 없는 키" in cli.parse_args(["post", "/x", "token=abc"])[3]
    assert cli.parse_args(["post", "/x", "--dry-run"])[2] is True


def test_cli_needs_token(monkeypatch):
    monkeypatch.setenv("WATCHDOG_TOKEN", "")
    monkeypatch.setenv("HOME", "/nonexistent")
    with pytest.raises(SystemExit) as e:
        cli.main(["console", "post", "/x"])
    assert "토큰" in str(e.value)
