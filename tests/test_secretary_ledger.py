"""비서 원장(이슈 #20111 설계 3.4) — 파서, 쓰기 API, 라우트, `bin/secretary-ledger`."""
import ast
import importlib.machinery
import importlib.util
import os
import socket
import subprocess

import pytest

import console
import issues
import secretary_ledger as sl
import tracker
from helpers import LiveConsole

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD = "| 받은 때 | 요청 | 상태 | 걸린 것 | 다음 |\n|---|---|---|---|---|\n"
GOOD = HEAD + """| 12-08 17:36 | 로그 정리 | 진행 | — | 남은 두 곳을 본다 |
| 12-08 18:02 | 화면 고치기 | 넘김 | #20115 | 닫히면 알린다 |
| 12-08 18:10 | 이름 고르기 | 답 대기 | 20111.3 | 답대로 바꾼다 |
| 12-08 19:00 | 사본 뜨기 | 배경 | secretary-rsync-home | 끝났는지 본다 |
| 12-08 09:00 | 메일 찾기 | 끝 | — | — |"""


# ── 파서 ────────────────────────────────────────────────────────────────

def test_header_only_table_is_valid_and_zero_open():
    rows, errs = sl.validate(sl.EMPTY)
    assert (rows, errs) == ([], []) and sl.open_count(rows) == 0


def test_good_table_reads_every_state():
    rows, errs = sl.validate(GOOD)
    assert errs == [] and tuple(r.state for r in rows) == sl.STATES
    assert rows[1] == sl.Row("12-08 18:02", "화면 고치기", "넘김", "#20115", "닫히면 알린다")
    assert sl.open_count(rows) == 4


@pytest.mark.parametrize("row,word", [
    ("| 12-08 | 요청 | 진행 | — | 다음 |", "받은 때"),           # 시각 없음
    ("| 13-08 17:36 | 요청 | 진행 | — | 다음 |", "받은 때"),
    ("| 12-08 24:00 | 요청 | 진행 | — | 다음 |", "받은 때"),
    ("| 12-08 17:36 |  | 진행 | — | 다음 |", "요청"),
    ("| 12-08 17:36 | 요청 | 대기 | — | 다음 |", "상태"),
    ("| 12-08 17:36 | 요청 | 넘김 | — | 다음 |", "#번호"),
    ("| 12-08 17:36 | 요청 | 넘김 | #0 | 다음 |", "#번호"),
    ("| 12-08 17:36 | 요청 | 넘김 | #20111.3 | 다음 |", "#번호"),        # 결정 번호는 띄운 이슈가 아니다
    ("| 12-08 17:36 | 요청 | 답 대기 | #20111 | 다음 |", "결정"),      # 20111.3 꼴이어야 한다
    ("| 12-08 17:36 | 요청 | 배경 | rsync | 다음 |", "secretary-"),
    ("| 12-08 17:36 | 요청 | 배경 | secretary- | 다음 |", "secretary-"),
    ("| 12-08 17:36 | 요청 | 배경 | my-secretary-rsync | 다음 |", "secretary-"),
    ("| 12-08 17:36 | 요청 | 진행 | — |  |", "다음"),
    ("| 12-08 17:36 | 요청 | 진행 | — | — |", "다음"),                # 「—」 는 없다는 뜻이다
    ("| 12-08 17:36 | 요청 | 진행 | — |", "칸"),
    (r"| 12-08 17:36 | 요청 | 진행 | — | 다음 \|", "칸"),              # 닫는 파이프가 이스케이프됐다
    ("| 12-08 17:36 | a | b | 진행 | — | 다음 |", "칸"),
    ("| 12-08 17:36 | 요청 <!-- 합격선:끝 --> | 진행 | — | 다음 |", "<!--"),
    ("12-08 17:36 | 요청 | 진행 | — | 다음 |", "표 밖 줄"),
    ("설명 글", "표 밖 줄"),
    (sl.HEAD, "표 밖 줄"),                                          # 머리는 맨 앞 한 줄만
])
def test_bad_row_names_line_and_column(row, word):
    _rows, errs = sl.validate(HEAD + row)
    assert errs and errs[0][0] == 3 and word in errs[0][1]


@pytest.mark.parametrize("state,ties", [
    ("넘김", "#20115, #20116"), ("넘김", "20111.3, #20115"), ("답 대기", "#20115, 20111.3"),
    ("배경", "#20115, secretary-rsync.service"),
])
def test_one_matching_tie_is_enough(state, ties):
    assert sl.validate(HEAD + f"| 12-08 17:36 | 요청 | {state} | {ties} | 본다 |")[1] == []


def test_done_row_needs_no_next_and_is_not_open():
    rows, errs = sl.validate(HEAD + "| 12-08 17:36 | 요청 | 끝 | — | — |")
    assert not errs and sl.open_count(rows) == 0


def test_escaped_pipe_stays_in_cell():
    rows, errs = sl.validate(HEAD + r"| 12-08 17:36 | a \| b | 진행 | — | 본다 |")
    assert not errs and rows[0].next == "본다"
    assert rows[0].ask == "a | b"


def test_missing_or_wrong_header():
    assert sl.validate("")[1] == sl.validate(None)[1] == [(0, "표가 없다 — 머리 줄과 구분 줄이 있어야 한다")]
    _r, errs = sl.validate(HEAD.replace("걸린 것", "의존"))
    assert errs[0][0] == 1 and "머리 줄" in errs[0][1]
    _r, errs = sl.validate(HEAD.replace("|---|---|---|---|---|", "|---|---|"))
    assert errs[0][0] == 2 and "구분 줄" in errs[0][1]


def test_line_numbers_are_the_files():
    """머리 줄과 빈 줄도 센다 — 오류의 줄 번호로 파일을 바로 고친다."""
    _r, errs = sl.validate(f"\n{sl.HEAD}\n\n{HEAD}| 12-08 | 요청 | 진행 | — | 다음 |")
    assert [n for n, _w in errs] == [6]


def test_size_limits():
    row = "| 12-08 17:36 | 요청 | 진행 | — | 다음 |\n"
    assert sl.validate(HEAD + row * 40)[1] == []
    assert any("40개까지" in w for _n, w in sl.validate(HEAD + row * 41)[1])
    table = HEAD + row.strip()
    exact = table.replace("요청 | 진행", "요청" + "가" * (6000 - len(table)) + " | 진행")
    assert len(exact) == 6000 and sl.validate(f"{sl.HEAD}\n\n{exact}\n")[1] == []      # 머리 줄은 안 센다
    assert any("6,000자" in w for _n, w in sl.validate(exact.replace("요청가", "요청가가"))[1])


def test_section_and_marker_pairs():
    body = f"앞\n{sl.BEGIN}\n{sl.HEAD}\n\n{GOOD}\n{sl.END}\n뒤"
    assert sl.section(body) == GOOD and sl.markers_ok(body)
    assert sl.section(body.replace("\n", "\r\n")).splitlines() == GOOD.splitlines()     # 브라우저 폼이 낸 CRLF 본문
    for plain in ("본문만", "", None):
        assert sl.section(plain) == "" and sl.markers_ok(plain)
    for broken in (f"앞\n{sl.BEGIN}\n뒤", f"앞\n{sl.END}", f"{sl.END}\n{sl.BEGIN}", body + "\n" + body):
        assert sl.section(broken) == "" and not sl.markers_ok(broken)


def test_is_secretary_compares_whole_tags():
    assert sl.is_secretary({"tags": "x,상시비서"})
    assert not sl.is_secretary({"tags": "상시비서아님,새비서"})
    assert not sl.is_secretary({"tags": None}) and not sl.is_secretary(None)


def test_module_imports_only_the_standard_library():
    """`issues` 가 이 모듈을 싣는다 — 콘솔 모듈을 물면 순환이 된다."""
    with open(os.path.join(ROOT, "secretary_ledger.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert names == {"datetime", "re", "typing"}


# ── 쓰기 API ────────────────────────────────────────────────────────────

@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _secretary(conn, body="설명"):
    return tracker.create(conn, "[상시 비서] 관제소", size="L", tags=sl.TAG, body=body)


def _ledger_logs(conn, iid):
    return [x["text"] for x in tracker.logs(conn, iid) if x["text"].startswith(sl.LOG_HEAD)]


def test_api_replaces_the_section_and_keeps_the_rest_of_the_body(conn):
    iid = _secretary(conn, "앞 글")
    assert issues.handle_secretary_ledger_api(iid, f"\n{sl.HEAD}\n\n{GOOD}\n") == (
        200, f"secretary-ledger #{iid} — 열린 일 4개")
    body = tracker.get(conn, iid)["body"]
    assert body.startswith("앞 글") and sl.section(body) == GOOD
    assert body.count(sl.HEAD) == 1
    before, after = "앞 글  \n\n\t끝 공백 \n", "\n\n뒤에 사람이 단 글  \n"
    tracker.update(conn, iid, body=before + body[body.index(sl.BEGIN):].rstrip("\n") + after)
    stored = tracker.get(conn, iid)["body"]
    head, tail = stored[:stored.index(sl.BEGIN)], stored[stored.index(sl.END) + len(sl.END):]
    assert issues.handle_secretary_ledger_api(iid, sl.EMPTY)[0] == 200
    body = tracker.get(conn, iid)["body"]
    assert body == f"{head}{sl.BEGIN}\n{sl.HEAD}\n\n{sl.EMPTY}\n{sl.END}{tail}"
    assert "끝 공백" in head and "뒤에 사람이 단 글" in tail
    assert sl.validate(sl.section(body)) == ([], [])


def test_api_logs_every_write_even_when_the_table_is_the_same(conn):
    """로그 줄이 원장 신선도의 근거다 — 바뀐 것이 없다는 확인도 갱신이다."""
    iid = _secretary(conn)
    for _ in range(2):
        assert issues.handle_secretary_ledger_api(iid, GOOD)[0] == 200
    assert _ledger_logs(conn, iid) == ["[비서 원장] 갱신 — 열린 일 4개"] * 2
    assert issues.handle_secretary_ledger_api(iid, sl.EMPTY) == (200, f"secretary-ledger #{iid} — 열린 일 0개")
    assert "[비서 원장] 갱신 — 열린 일 0개" in _ledger_logs(conn, iid)


@pytest.mark.parametrize("text,word", [
    ("", "비었다"), ("  \n ", "비었다"), (None, "비었다"),
    (f"{sl.BEGIN}\n{GOOD}", "마커"), (f"{GOOD}\n{sl.END}", "마커"),
    (GOOD.replace("| 진행 |", "| 대기 |"), "  3행: 상태"),
], ids=["empty", "blank", "none", "begin-marker", "end-marker", "format"])
def test_api_refuses_bad_text_and_writes_nothing(conn, text, word):
    iid = _secretary(conn)
    code, msg = issues.handle_secretary_ledger_api(iid, text)
    assert code == 400 and word in msg
    assert tracker.get(conn, iid)["body"] == "설명" and _ledger_logs(conn, iid) == []


def test_api_refuses_other_issues_and_unknown_ones(conn):
    assert issues.handle_secretary_ledger_api(999999, GOOD)[0] == 404
    for tags in ("", "새비서", "상시비서아님", tracker.COORD_TAG):
        iid = tracker.create(conn, f"일반 {tags}", size="M", tags=tags, body="그대로")
        code, msg = issues.handle_secretary_ledger_api(iid, GOOD)
        assert code == 400 and f"#{iid}" in msg and sl.TAG in msg
        assert tracker.get(conn, iid)["body"] == "그대로" and _ledger_logs(conn, iid) == []


def test_api_refuses_broken_markers_and_closed_issues(conn):
    broken = f"앞\n{sl.BEGIN}\n잘린 구획"
    iid = _secretary(conn, broken)
    code, msg = issues.handle_secretary_ledger_api(iid, GOOD)
    assert code == 409 and "마커" in msg and tracker.get(conn, iid)["body"] == broken
    tracker.update(conn, iid, body="그대로", state="done")
    code, msg = issues.handle_secretary_ledger_api(iid, GOOD)
    assert code == 409 and "닫힌 이슈" in msg and tracker.get(conn, iid)["body"] == "그대로"
    assert _ledger_logs(conn, iid) == []


def test_api_ignores_markers_quoted_in_prose(conn):
    """본문이 마커를 문장 안에서 인용해도 구획이 아니다 — 두 번째 쓰기까지 제 구획만 바꾼다."""
    quote = f"원장은 `{sl.BEGIN}` 와 `{sl.END}` 사이에 선다."
    iid = _secretary(conn, quote)
    for text in (GOOD, sl.EMPTY):
        assert issues.handle_secretary_ledger_api(iid, text)[0] == 200
        body = tracker.get(conn, iid)["body"]
        assert body.startswith(quote) and sl.section(body) == text.strip()


def test_other_sections_refuse_the_secretary_markers():
    """합격선·이정표 글에 비서 원장 표지 줄이 섞이면 본문에 엉뚱한 구획이 선다."""
    for m in (sl.BEGIN, sl.END):
        assert issues.marked_text(f"글\n{m}\n글", issues.SCOPE_BEGIN, issues.SCOPE_END)[1]


# ── 라우트(POST /issues/<id>/secretary-ledger) ──────────────────────────

@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


def test_route_shape():
    path = "/issues/12/secretary-ledger"
    assert console.parse_issue_path(path) == (12, "secretary-ledger")
    assert console.is_secretary_ledger_call(path) and not console.is_ledger_call(path)
    assert not console.is_secretary_ledger_call("/issues/12/ledger")
    assert "secretary-ledger" not in console.ISSUE_FORM_ACTIONS
    r = console.POST_ROUTES.resolve("POST", path)
    assert (r.auth, r.body, r.resp, r.label) == ("header", "raw", "plain", "/issues/<id>/secretary-ledger")


def test_route_writes_refuses_and_has_no_get(token, conn):
    iid = _secretary(conn)
    path = f"/issues/{iid}/secretary-ledger"
    with LiveConsole() as c:
        assert c.request("POST", path, {"X-Watchdog-Token": "wrong"}, GOOD.encode())[0] == 403
        assert c.get(path)[0] == 404
        status, _h, text = c.request("POST", path, {"X-Watchdog-Token": "tok"}, "설명 글".encode())
        assert status == 400 and "표 밖 줄" in text
        assert tracker.get(conn, iid)["body"] == "설명"
        status, headers, text = c.request("POST", path, {"X-Watchdog-Token": "tok"}, GOOD.encode())
    assert status == 200 and headers["content-type"].startswith("text/plain")
    assert text == f"secretary-ledger #{iid} — 열린 일 4개"
    assert sl.section(tracker.get(conn, iid)["body"]) == GOOD


def test_route_short_read_is_400_and_writes_nothing(token, conn):
    """행 경계에서 잘린 표는 그 자체로 형식이 맞다 — 막지 않으면 맡은 일이 말없이 빠진다."""
    iid = _secretary(conn)
    data = GOOD.encode()
    cut = data.index("\n| 12-08 18:10".encode())
    assert sl.validate(data[:cut].decode())[1] == []                # 이 시험의 전제
    with LiveConsole() as c:
        host, port = c.base.replace("http://", "").split(":")
        with socket.create_connection((host, int(port)), timeout=5) as s:
            s.sendall((f"POST /issues/{iid}/secretary-ledger HTTP/1.1\r\nHost: x\r\nX-Watchdog-Token: tok\r\n"
                       f"Content-Length: {len(data)}\r\n\r\n").encode() + data[:cut])
            s.shutdown(socket.SHUT_WR)
            resp = b"".join(iter(lambda: s.recv(65536), b"")).decode("utf-8", "replace")
    assert " 400 " in resp.splitlines()[0] and f"본문이 끊겼다: {cut}/{len(data)}B" in resp
    assert tracker.get(conn, iid)["body"] == "설명" and _ledger_logs(conn, iid) == []


# ── bin/secretary-ledger ────────────────────────────────────────────────

BIN = os.path.join(ROOT, "bin", "secretary-ledger")


@pytest.fixture
def cli(monkeypatch):
    """요청을 보내면 지는 CLI 모듈 — 인자·파일 거절이 요청 앞에서 끝나는지 잰다."""
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    loader = importlib.machinery.SourceFileLoader("secretary_ledger_cli", BIN)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("secretary_ledger_cli", loader))
    loader.exec_module(mod)

    def boom(*a, **k):
        raise AssertionError("요청을 보냈다")
    monkeypatch.setattr(mod, "cli_request", boom)
    return mod


@pytest.mark.parametrize("args", [
    [], ["7"], ["x", "--file", "a.md"], ["7", "--file"], ["7", "--out", "a.md"], ["7", "--file", "a.md", "extra"],
    ["²", "--file", "a.md"],
])
def test_cli_bad_usage_sends_nothing(cli, args):
    with pytest.raises(SystemExit) as e:
        cli.main(["secretary-ledger", *args])
    assert str(e.value.code) == "usage: secretary-ledger <이슈번호> --file <원장.md> [--day]"


def test_cli_unreadable_file_and_missing_token_send_nothing(cli, monkeypatch, tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_bytes(b"\xff\xfe\x00 not utf-8")
    for path in (tmp_path / "none.md", bad):
        with pytest.raises(SystemExit) as e:
            cli.main(["secretary-ledger", "7", "--file", str(path)])
        assert "못 읽었다" in str(e.value.code)
    ok = tmp_path / "ok.md"
    ok.write_text(GOOD, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_TOKEN", "")
    with pytest.raises(SystemExit) as e:
        cli.main(["secretary-ledger", "7", "--file", str(ok)])
    assert "토큰이 없다" in str(e.value.code)


def _run(argv, base, tmp_path):
    """스크립트를 직접 실행한다(셔뱅·실행 비트 포함). 토큰·주소·DB 를 env 로 줘 운영 관제소에 닿을 길을 막는다."""
    env = dict(os.environ, WATCHDOG_TOKEN="tok", WATCHDOG_OPS=base,
               WATCHDOG_TRACKER_DB=str(tmp_path / "cli-never-opened.db"))
    return subprocess.run([BIN, *argv], env=env, capture_output=True, text=True, timeout=60)


def test_script_writes_a_bom_file_through_the_real_console(token, conn, tmp_path):
    """BOM 이 남으면 첫 줄이 머리로 안 읽혀 서버가 엉뚱한 사유로 거절한다."""
    iid = _secretary(conn)
    f = tmp_path / "ledger.md"
    f.write_bytes(b"\xef\xbb\xbf" + f"{sl.HEAD}\n\n{GOOD}\n".encode())
    with LiveConsole() as c:
        p = _run([str(iid), "--file", str(f)], c.base, tmp_path)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == f"secretary-ledger #{iid} — 열린 일 4개"
    assert sl.section(tracker.get(conn, iid)["body"]) == GOOD
    log = [r for r in tracker.logs(conn, iid) if r["text"].startswith(sl.LOG_HEAD)]
    assert [r["src_kind"] for r in log] == ["cli"]                  # 출처 헤더가 서버까지 닿았다


def test_script_shows_every_row_error_and_exits_nonzero(token, conn, tmp_path):
    iid = _secretary(conn)
    f = tmp_path / "ledger.md"
    f.write_text(GOOD.replace("| 진행 |", "| 대기 |").replace("#20115", "—"), encoding="utf-8")
    with LiveConsole() as c:
        p = _run([str(iid), "--file", str(f)], c.base, tmp_path)
    assert p.returncode == 1 and p.stdout == ""
    assert p.stderr.startswith("기록하지 못했다 400: 원장 형식이 어긋났다")
    assert "  3행: " in p.stderr and "  4행: " in p.stderr
    assert tracker.get(conn, iid)["body"] == "설명"


def test_script_says_when_the_console_is_unreachable(tmp_path):
    f = tmp_path / "ledger.md"
    f.write_text(GOOD, encoding="utf-8")
    with socket.socket() as s:                                      # 듣지 않는 포트
        s.bind(("127.0.0.1", 0))
        p = _run(["7", "--file", str(f)], f"http://127.0.0.1:{s.getsockname()[1]}", tmp_path)
    assert p.returncode == 1 and "관제소에 닿지 못했다" in p.stderr


def test_blank_line_inside_the_table_is_refused():
    """표 안의 빈 줄은 그 아래 행을 표에서 떼어 놓는다. 표 앞뒤와 머리 뒤의 빈 줄은 된다."""
    row = "| 12-08 17:36 | 요청 | 진행 | — | 다음 |"
    for text, line in ((f"{HEAD}{row}\n  \n{row}\n", 4), (f"{HEAD}\n{row}\n", 3), (f"{sl.HEAD}\n\n{sl.EMPTY}\n\n{row}", 5)):
        errs = sl.validate(text)[1]
        assert [n for n, _why in errs] == [line] and "표 안에 빈 줄" in errs[0][1]
    assert sl.validate(f"\n{sl.HEAD}\n\n{HEAD}{row}\n\n")[1] == []


def test_leading_bom_is_dropped():
    """CLI 를 안 거치고 서버로 바로 온 BOM — 하나만 뗀다."""
    for text in (GOOD, f"{sl.HEAD}\n\n{GOOD}"):
        assert sl.validate("\ufeff" + text) == sl.validate(text) and sl.validate(text)[1] == []
        assert sl.table_text("\ufeff" + text) == sl.table_text(text)
    assert sl.validate("\ufeff\ufeff" + GOOD)[1] != []
