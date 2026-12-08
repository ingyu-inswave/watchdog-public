"""`bin/show` 와 `POST /api/show/<동작>` — 보여 줄 대상을 등록·나열·끄는 세션 CLI(이슈 #20059 판 2).

콘솔은 `LiveConsole`(127.0.0.1:0)에, CLI 는 진짜 자식 프로세스로 돌린다. 허용 자리는 `tmp_path` 로 갈아 끼운다.
"""
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

import pytest

import config
import console
import showreg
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


def test_port_registration_keeps_path_and_query(lc, area):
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
        assert "0.0.0.0" in r.stderr                  # 127.0.0.1 에만 듣는다 — 사내 링크가 다른 기기에서 안 열린다(R-T11-2)
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=5)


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
