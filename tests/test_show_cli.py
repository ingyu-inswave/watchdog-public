"""`bin/show` 와 `POST /api/show/<동작>` — 보여 줄 대상을 등록·나열·끄는 세션 CLI(이슈 #20059 판 2).

콘솔은 `LiveConsole`(127.0.0.1:0)에, CLI 는 진짜 자식 프로세스로 돌린다. 허용 자리는 `tmp_path` 로 갈아 끼운다.
"""
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import pytest

import config
import console
import showreg
import teamapi
from helpers import LiveConsole, git_commit, git_tester

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "show-cli-token"


@pytest.fixture
def area(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git_tester(repo, "init", "-q", "-b", "main")
    git_commit(repo, "첫", **{"README": "x\n"})
    (repo / "docs").mkdir()
    (repo / "docs" / "index.html").write_text("<p>hi</p>", encoding="utf-8")
    monkeypatch.setattr(config, "MERGE_REPOS", {"r": {"path": str(repo)}})
    monkeypatch.setattr(showreg, "JOBS_ROOT", str(tmp_path / "jobs"))
    monkeypatch.setattr(showreg, "JOBS_ARCHIVE_ROOT", str(tmp_path / "jobs-archive"))
    monkeypatch.setattr(showreg, "PROOF_ROOT", str(tmp_path / "proof"))
    monkeypatch.setattr(showreg, "SERVED_ROOT", str(tmp_path / "served"))
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    return {"repo": repo, "docs": repo / "docs"}


@pytest.fixture
def lc(area):
    with LiveConsole() as c:
        yield c


def run_show(lc, *args, cwd=None):
    env = {**os.environ, "WATCHDOG_OPS": lc.base, "WATCHDOG_TOKEN": TOKEN}
    return subprocess.run([sys.executable, os.path.join(WD, "bin", "show"), *args], env=env, cwd=cwd or WD,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


def url_re():
    return rf"{re.escape(config.OPS_SVC_BASE.rstrip('/'))}/show/[0-9a-f]{{32}}/"


def test_register_prints_console_url_and_reuses_key(lc, area):
    a = run_show(lc, str(area["docs"]), "--issue", "7", "--title", "매뉴얼")
    assert a.returncode == 0, a.stderr
    assert re.fullmatch(url_re(), a.stdout.strip()), a.stdout
    assert "이미 등록" not in a.stderr
    b = run_show(lc, str(area["docs"]))
    assert b.returncode == 0, b.stderr
    assert b.stdout == a.stdout
    assert "이미 등록돼 있다" in b.stderr


def test_relative_path_is_resolved_against_cwd(lc, area):
    r = run_show(lc, "docs", cwd=str(area["repo"]))
    assert r.returncode == 0, r.stderr
    assert re.fullmatch(url_re(), r.stdout.strip()), r.stdout
    same = run_show(lc, str(area["docs"]))
    assert same.stdout == r.stdout


def test_refusal_is_rc1_with_reason(lc, area):
    r = run_show(lc, str(area["repo"]))
    assert r.returncode == 1
    assert "뿌리" in r.stderr
    assert r.stdout == ""


def test_bad_issue_number_is_refused(lc, area):
    r = run_show(lc, str(area["docs"]), "--issue", "x7")
    assert r.returncode == 2          # argparse 의 int 검사


def test_list_and_off(lc, area):
    key = run_show(lc, str(area["docs"]), "--issue", "7", "--title", "매뉴얼").stdout.strip().rstrip("/").rsplit("/", 1)[1]
    ls = run_show(lc, "--list")
    assert ls.returncode == 0, ls.stderr
    line = next(ln for ln in ls.stdout.splitlines() if ln.startswith(key))
    assert "folder" in line and "매뉴얼" in line and "#7" in line and str(area["docs"]) in line
    assert line.rstrip().endswith(f"/show/{key}/")
    off = run_show(lc, "--off", key)
    assert off.returncode == 0, off.stderr
    assert off.stdout.strip() == f"껐다 {key}"
    assert key not in run_show(lc, "--list").stdout
    again = run_show(lc, "--off", key)
    assert again.returncode == 1
    assert again.stderr.strip()


def test_usage_errors_are_rc2(lc):
    assert run_show(lc).returncode == 2
    assert run_show(lc, "--list", "--off", "x").returncode == 2


def test_port_registration_keeps_path_and_query(lc, area, monkeypatch):
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example/watchdog")
    import http.server
    import threading
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        port = srv.server_address[1]
        r = run_show(lc, f"http://127.0.0.1:{port}/a/b.html?x=1")
        # 이 시험 프로세스의 작업 폴더가 곧 서버의 작업 폴더라 등록은 통과한다
        assert r.returncode == 0, r.stderr
        assert re.fullmatch(url_re() + r"a/b\.html\?x=1", r.stdout.strip()), r.stdout
        assert run_show(lc, "--list").stdout.strip().endswith("/a/b.html?x=1")        # 목록도 등록한 첫 경로를 낸다(판 4)
        # 뿌리를 주면 뿌리를 낸다 — 두 줄 다. 목록은 기억한 첫 경로 그대로다(빈 값은 있던 값을 안 지운다)
        for root in (f"http://127.0.0.1:{port}/", f"http://127.0.0.1:{port}"):
            first, second = run_show(lc, root, "--share").stdout.splitlines()
            assert re.fullmatch(url_re(), first), first
            assert urllib.parse.parse_qs(second.partition("?")[2], keep_blank_values=True)["path"] == [""]
        assert run_show(lc, "--list").stdout.strip().endswith("/a/b.html?x=1")
        first, second = run_show(lc, f"http://127.0.0.1:{port}/c/d.html", "--share").stdout.splitlines()
        assert first.endswith("/c/d.html") and "path=c%2Fd.html" in second
        note = "관제소 주소로 낼 수 없는"
        for bad in ("a/../../../issues", "a%2Fb", "a%5Cb?x=1"):                       # 뿌리로 바뀌면 그렇다고 한 줄 알린다
            out = run_show(lc, f"http://127.0.0.1:{port}/{bad}")
            assert (out.returncode, out.stdout) == (0, first[:-len("c/d.html")] + "\n"), bad
            assert sum(note in ln for ln in out.stderr.splitlines()) == 1 and "0.0.0.0" in out.stderr, out.stderr
        for fine in ("", "/", "/?x=1", "/a/b.html?x=../y"):
            assert note not in run_show(lc, f"http://127.0.0.1:{port}{fine}").stderr, fine
        assert "0.0.0.0" in r.stderr                  # 127.0.0.1 에만 듣는다 — 사내 링크가 다른 기기에서 안 열린다(R-T11-2)
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=5)


SHARE_NOTE = "남에게 보이려면 사람이 둘째 주소에서 「허용」을 누른다 — 세션은 켜지 못한다"


def test_share_prints_the_confirm_address_on_the_second_line(lc, area, monkeypatch):
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example/watchdog")
    r = run_show(lc, str(area["docs"]), "--title", "매뉴얼", "--share")
    assert r.returncode == 0, r.stderr
    first, second = r.stdout.splitlines()
    assert re.fullmatch(url_re(), first)
    key = first.rstrip("/").rsplit("/", 1)[1]
    assert second == "https://team.example/watchdog/share?" + urllib.parse.urlencode({"key": key, "path": "", "name": "매뉴얼"})
    assert SHARE_NOTE in r.stderr.splitlines()
    plain = run_show(lc, str(area["docs"]))                 # `--share` 없이는 지금처럼 주소 한 줄이다
    assert plain.stdout.splitlines() == [first] and SHARE_NOTE not in plain.stderr


def test_share_without_team_server_keeps_the_first_line(lc, area, monkeypatch):
    monkeypatch.setattr(teamapi, "url", lambda: "")
    r = run_show(lc, str(area["docs"]), "--share")
    assert r.returncode == 0 and re.fullmatch(url_re(), r.stdout.strip()) and len(r.stdout.splitlines()) == 1
    assert "팀 서버" in r.stderr and SHARE_NOTE not in r.stderr


def test_share_of_a_file_name_the_portal_refuses_says_so(lc, area, monkeypatch):
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example/watchdog")
    (area["docs"] / "a\\b.html").write_text("x", encoding="utf-8")
    r = run_show(lc, str(area["docs"] / "a\\b.html"), "--share")
    assert r.returncode == 0 and r.stdout.strip().endswith("/a%5Cb.html") and len(r.stdout.splitlines()) == 1
    assert "포털이 받지 않는 이름" in r.stderr


def test_share_needs_a_target(lc):
    assert run_show(lc, "--list", "--share").returncode == 2
    assert run_show(lc, "--off", "x", "--share").returncode == 2


def test_api_needs_header_token(lc):
    req = urllib.request.Request(lc.base + "/api/show/list", data=b"", method="POST")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=10)
    assert e.value.code == 403
    assert e.value.headers.get_content_type() == "application/json"


def test_handle_api_unknown_action_is_404():
    assert showreg.handle_api("nope", {}, "")[0] == 404


def test_replaced_registration_line(monkeypatch, capsys):
    """다른 폴더에서 다시 등록해 열쇠가 바뀌었으면 「이미 등록돼 있다」가 아니라 바꿨다고 말한다(R-T11-1)."""
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("show_cli", os.path.join(WD, "bin", "show"))
    spec = importlib.util.spec_from_loader("show_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    monkeypatch.setattr(mod, "call", lambda action, form: (200, {"url": "https://c/show/k/", "existing": False,
                                                                  "replaced": True, "warn": "경고 한 줄"}))
    assert mod.main(["show", "http://127.0.0.1:9/"]) == 0
    out = capsys.readouterr()
    assert out.out.strip() == "https://c/show/k/"
    assert "다른 폴더" in out.err and "이미 등록" not in out.err and "경고 한 줄" in out.err
