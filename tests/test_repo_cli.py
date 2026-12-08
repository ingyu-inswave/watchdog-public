"""등록 CLI `bin/repo`(묶기 `bind` 포함) 와 `POST /api/repos/<동작>`(이슈 #1153 Task 9).

콘솔은 `LiveConsole`(진짜 소켓)로 띄우고 CLI 는 자식 프로세스로 돌린다 — 라이브 콘솔(8097)·진짜 토큰·
진짜 `~/.claude.json` 에 닿지 않도록 주소·토큰·HOME 을 임시 값으로 세운다."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import console  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402
from test_repos import MINIMAL, _git, _remote_with_manifest  # noqa: E402

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN_REPO = os.path.join(WD, "bin", "repo")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def live(monkeypatch, tmp_path):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    # 콘솔 스레드는 이 프로세스에서 돈다 — 폴더 신뢰를 임시 `.claude.json` 으로 돌린다.
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    with LiveConsole() as c:
        yield c


def _api(c, action, form, token="tok"):
    headers = {"Content-Type": "application/x-www-form-urlencoded", "X-Watchdog-Src": "cli:repo"}
    if token:
        headers["X-Watchdog-Token"] = token
    status, _h, text = c.request("POST", f"/api/repos/{action}",
                                 headers, urllib.parse.urlencode(form).encode("utf-8"))
    return status, json.loads(text)


def _cli(live, tmp_path, script, *args):
    env = dict(os.environ, WATCHDOG_OPS=live.base, WATCHDOG_TOKEN="tok", HOME=str(tmp_path),
               CLAUDE_CONFIG_DIR=str(tmp_path))
    return subprocess.run([sys.executable, script, *args], cwd=WD, env=env,
                          capture_output=True, text=True, timeout=120)


def _works(conn, kind):
    return [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind=?", (kind,))]


# ------------------------------------------------------------------ API

def test_api_add_list_show(conn):
    code, obj = repos.handle_api("add", {"key": ["r1"], "github": ["o/n"], "base": ["develop"],
                                         "label": ["하나"]})
    assert code == 200 and obj["repo"]["key"] == "r1"
    code, obj = repos.handle_api("list", {})
    assert code == 200 and [r["key"] for r in obj["repos"]] == ["r1"]
    code, obj = repos.handle_api("show", {"key": ["r1"]})
    assert code == 200 and obj["repo"]["base"] == "develop" and obj["repo"]["github"] == "o/n"
    assert obj["repo"]["manifest_path"] == repos.DEFAULT_MANIFEST
    assert repos.handle_api("show", {"key": ["없음"]})[0] == 400


def test_api_add_rejects_bad_key(conn):
    code, obj = repos.handle_api("add", {"key": ["Bad Key"], "github": ["o/n"], "base": ["develop"]})
    assert code == 400 and "error" in obj
    assert repos.rows(conn) == []
    # 중복·빈 base 도 400
    assert repos.handle_api("add", {"key": ["r1"], "github": ["o/n"], "base": ["d"]})[0] == 200
    assert repos.handle_api("add", {"key": ["r1"], "github": ["o/n"], "base": ["d"]})[0] == 400
    assert repos.handle_api("add", {"key": ["r2"], "github": ["o/n"], "base": [""]})[0] == 400


def test_api_disable_keeps_row(conn):
    repos.handle_api("add", {"key": ["r1"], "github": ["o/n"], "base": ["develop"]})
    assert repos.handle_api("disable", {"key": ["r1"]})[0] == 200
    code, obj = repos.handle_api("show", {"key": ["r1"]})
    assert code == 200 and obj["repo"]["enabled"] == 0
    assert repos.handle_api("enable", {"key": ["r1"]})[0] == 200
    assert repos.handle_api("show", {"key": ["r1"]})[1]["repo"]["enabled"] == 1
    assert repos.handle_api("disable", {"key": ["없음"]})[0] == 400


def test_api_check_runs_repo_probe_work(tmp_path, conn, monkeypatch):
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    (tmp_path / ".claude.json").write_text(json.dumps(
        {"projects": {str(clone): {"hasTrustDialogAccepted": True}}}), encoding="utf-8")
    repos.handle_api("add", {"key": ["r1"], "github": ["o/n"], "base": ["develop"]})
    assert repos.handle_api("bind", {"key": ["r1"], "executor_id": ["local"],
                                     "local_path": [str(clone)]})[0] == 200
    code, obj = repos.handle_api("check", {"key": ["r1"]})
    assert code == 200 and obj["manifest_ok"] == 1 and obj["trusted"] == 1
    assert "manifest_text" not in obj
    w = _works(conn, "repo_probe")
    assert len(w) == 1 and w[0]["state"] == "done"
    # 재기 몫이 DB 없이 쓸 값을 싣는다(이슈 #1159) — 쓰기는 기록 몫이 한다.
    assert json.loads(w[0]["payload"]) == {"repo_key": "r1", "local_path": str(clone),
                                           "base": "develop", "manifest_path": repos.DEFAULT_MANIFEST}
    assert repos.handle_api("check", {"key": ["없음"]})[0] == 400


def test_api_bind_carries_trusted_and_set_default(conn):
    import tracker as t
    t.project_create(conn, "proj", "프로젝트")
    repos.handle_api("add", {"key": ["r1"], "github": ["o/n"], "base": ["develop"],
                             "project": ["proj"]})
    assert repos.handle_api("bind", {"key": ["r1"], "local_path": ["/w/x"], "trusted": ["1"]})[0] == 200
    ex = repos.handle_api("show", {"key": ["r1"]})[1]["repo"]["executors"]
    assert [(e["executor_id"], e["local_path"], e["trusted"]) for e in ex] == [("local", "/w/x", 1)]
    assert repos.handle_api("bind", {"key": ["r1"], "local_path": ["/w/x"], "trusted": ["0"]})[0] == 200
    assert repos.handle_api("show", {"key": ["r1"]})[1]["repo"]["executors"][0]["trusted"] == 0
    assert repos.handle_api("bind", {"key": ["r1"], "local_path": ["/w/x"], "trusted": ["x"]})[0] == 400
    assert repos.handle_api("bind", {"key": ["없음"], "local_path": ["/w/x"]})[0] == 400
    assert repos.handle_api("set-default", {"project": ["proj"], "key": ["r1"]})[0] == 200
    assert t.project_get(conn, "proj")["default_repo"] == "r1"
    assert repos.handle_api("set-default", {"project": ["없는"], "key": ["r1"]})[0] == 400


def test_api_write_reloads_config_view(conn, monkeypatch):
    calls = []
    monkeypatch.setattr(repos.config, "repos_reload", lambda: calls.append(1))
    repos.handle_api("add", {"key": ["r1"], "github": ["o/n"], "base": ["develop"]})
    repos.handle_api("disable", {"key": ["r1"]})
    repos.handle_api("list", {})
    assert len(calls) == 2          # 읽기(list)는 다시 싣지 않는다


def test_api_route_unknown_action_and_token(live):
    assert _api(live, "nope", {})[0] == 404
    assert _api(live, "list", {}, token="")[0] == 403
    assert _api(live, "list", {}, token="wrong")[0] == 403
    status, obj = _api(live, "add", {"key": "r1", "github": "o/n", "base": "develop"})
    assert status == 200 and obj["repo"]["key"] == "r1"
    status, obj = _api(live, "add", {"key": "r1", "github": "o/n", "base": "develop"})
    assert status == 400 and "error" in obj


# ------------------------------------------------------------------ bin/repo

def test_bin_repo_roundtrip(live, tmp_path, conn):
    r = _cli(live, tmp_path, BIN_REPO, "add", "--key", "r1", "--github", "o/n", "--base", "develop")
    assert r.returncode == 0, r.stderr
    r = _cli(live, tmp_path, BIN_REPO, "add", "--key", "r1", "--github", "o/n", "--base", "develop")
    assert r.returncode == 1 and "이미 등록" in r.stderr
    r = _cli(live, tmp_path, BIN_REPO, "list")
    assert r.returncode == 0 and r.stdout.split("\t")[:2] == ["r1", "develop"]
    assert "경로 없음" in r.stdout
    r = _cli(live, tmp_path, BIN_REPO, "show", "r1")
    assert r.returncode == 0 and "o/n" in r.stdout
    r = _cli(live, tmp_path, BIN_REPO, "check", "r1")           # 경로 없음 → 선언 정상 아님
    assert r.returncode == 1 and "경로가 없다" in r.stdout
    r = _cli(live, tmp_path, BIN_REPO, "disable", "r1")
    assert r.returncode == 0
    assert "[꺼짐]" in _cli(live, tmp_path, BIN_REPO, "list").stdout
    assert _cli(live, tmp_path, BIN_REPO, "enable", "r1").returncode == 0
    tracker.project_create(conn, "proj", "프로젝트")
    r = _cli(live, tmp_path, BIN_REPO, "set-default", "--project", "proj", "r1")
    assert r.returncode == 0, r.stderr
    assert tracker.project_get(conn, "proj")["default_repo"] == "r1"
    assert _cli(live, tmp_path, BIN_REPO, "show", "없음").returncode == 1


def test_bin_repo_without_token_or_console_fails_cleanly(tmp_path):
    env = dict(os.environ, WATCHDOG_OPS="https://127.0.0.1:9", WATCHDOG_TOKEN="", HOME=str(tmp_path))
    r = subprocess.run([sys.executable, BIN_REPO, "list"], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "토큰" in r.stderr
    env["WATCHDOG_TOKEN"] = "tok"
    r = subprocess.run([sys.executable, BIN_REPO, "list"], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "닿지 못했다" in r.stderr


# ------------------------------------------------------------------ bin/repo bind

def _repo_mod():
    spec = importlib.util.spec_from_loader(
        "repo_cli", importlib.machinery.SourceFileLoader("repo_cli", BIN_REPO))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.parametrize("url", [
    "git@github.com:Org/Name.git", "https://github.com/Org/Name.git",
    "https://github.com/Org/Name", "ssh://git@github.com/Org/Name.git",
    "https://github.com/Org/Name.git/"])
def test_bind_github_of_forms(url):
    assert repos.github_of(url) == "org/name"


def test_bind_github_of_unknown():
    """`bin/repo` 는 사본을 두지 않고 `repos.github_of` 를 쓴다(이슈 #1159 Task 11)."""
    assert not hasattr(_repo_mod(), "github_of")
    for url in ("", "/srv/git/x.git", "https://gitlab.com/o/n.git", "git@github.com:onlyone"):
        assert repos.github_of(url) == ""


def test_repo_bind_matches_origin(live, tmp_path):
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    sub = clone / "deep" / "dir"
    sub.mkdir(parents=True)
    (tmp_path / ".claude.json").write_text(json.dumps(
        {"projects": {str(clone): {"hasTrustDialogAccepted": True}}}), encoding="utf-8")
    assert _api(live, "add", {"key": "r1", "github": "o/n", "base": "develop"})[0] == 200
    for url in ("git@github.com:o/n.git", "https://github.com/o/n.git", "https://github.com/o/n"):
        _git(clone, "remote", "set-url", "origin", url)
        # 하위 폴더에서 불러도 체크아웃 루트가 묶인다. 선언은 로컬 원격 추적 ref 에서 읽으니 url 이 가짜여도 된다.
        r = _cli(live, tmp_path, BIN_REPO, "bind", str(sub))
        assert r.returncode == 0, (url, r.stderr)
        assert "r1" in r.stdout and "선언 정상" in r.stdout and "신뢰 예" in r.stdout
    ex = _api(live, "show", {"key": "r1"})[1]["repo"]["executors"]
    assert [(e["executor_id"], e["local_path"], e["trusted"], e["manifest_ok"]) for e in ex] == [
        ("local", str(clone), 1, 1)]


def test_repo_bind_reports_untrusted(live, tmp_path):
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    assert _api(live, "add", {"key": "r1", "github": "o/n", "base": "develop"})[0] == 200
    _git(clone, "remote", "set-url", "origin", "git@github.com:o/n.git")
    r = _cli(live, tmp_path, BIN_REPO, "bind", str(clone))   # .claude.json 이 없다
    assert r.returncode == 0, r.stderr
    assert "신뢰 아니오" in r.stdout
    assert _api(live, "show", {"key": "r1"})[1]["repo"]["executors"][0]["trusted"] == 0


def test_repo_bind_unknown_remote_exits_1(live, tmp_path):
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    assert _api(live, "add", {"key": "r1", "github": "o/n", "base": "develop"})[0] == 200
    _git(clone, "remote", "set-url", "origin", "git@github.com:other/thing.git")
    r = _cli(live, tmp_path, BIN_REPO, "bind", str(clone))
    assert r.returncode == 1 and "등록된 저장소가 아니다" in r.stderr and "watchdog repo add" in r.stderr
    assert _api(live, "show", {"key": "r1"})[1]["repo"]["executors"] == []   # 아무것도 묶지 않았다


def test_repo_bind_not_a_checkout_and_usage(live, tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    r = _cli(live, tmp_path, BIN_REPO, "bind", str(plain))
    assert r.returncode == 1 and "체크아웃이 아니다" in r.stderr
    assert _cli(live, tmp_path, BIN_REPO, "bind").returncode == 2


def test_repo_bind_ambiguous_github_exits_1(live, tmp_path):
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    assert _api(live, "add", {"key": "ra", "github": "o/n", "base": "develop"})[0] == 200
    assert _api(live, "add", {"key": "rb", "github": "O/N", "base": "develop"})[0] == 200
    _git(clone, "remote", "set-url", "origin", "git@github.com:o/n.git")
    r = _cli(live, tmp_path, BIN_REPO, "bind", str(clone))
    assert r.returncode == 1 and "여럿" in r.stderr


def test_repo_bind_ignores_disabled_repo(live, tmp_path):
    """같은 github 로 꺼진 행과 켜진 행이 있으면 켜진 쪽에 묶인다. 꺼진 행만이면 켜라고 안내하고 1."""
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    _git(clone, "remote", "set-url", "origin", "git@github.com:o/n.git")
    assert _api(live, "add", {"key": "old", "github": "o/n", "base": "develop"})[0] == 200
    assert _api(live, "add", {"key": "new", "github": "o/n", "base": "develop"})[0] == 200
    assert _api(live, "disable", {"key": "old"})[0] == 200
    r = _cli(live, tmp_path, BIN_REPO, "bind", str(clone))
    assert r.returncode == 0, r.stderr
    assert "묶었다: new" in r.stdout
    assert _api(live, "show", {"key": "old"})[1]["repo"]["executors"] == []
    assert _api(live, "disable", {"key": "new"})[0] == 200
    r = _cli(live, tmp_path, BIN_REPO, "bind", str(clone))
    assert r.returncode == 1 and "repo enable" in r.stderr and "여럿" not in r.stderr



def test_repo_cli_redirect_set_and_clear(live, tmp_path, conn):
    """`bin/repo redirect <키> <주소>` 로 「머지 안 받음」을 걸고 `--clear` 로 푼다(이슈 #1165 A6)."""
    repos.add(conn, "r1", github="o/n", base="develop")
    r = _cli(live, tmp_path, BIN_REPO, "redirect", "r1", "https://team.example/watchdog")
    assert r.returncode == 0, r.stderr
    assert "https://team.example/watchdog" in r.stdout
    assert repos.merge_redirect(conn, "r1") == "https://team.example/watchdog"
    assert "머지 안 받음" in _cli(live, tmp_path, BIN_REPO, "show", "r1").stdout
    r = _cli(live, tmp_path, BIN_REPO, "redirect", "r1", "--clear")
    assert r.returncode == 0, r.stderr
    assert repos.merge_redirect(conn, "r1") == ""
    assert "머지 안 받음" not in _cli(live, tmp_path, BIN_REPO, "show", "r1").stdout
    # 주소도 --clear 도 없으면 인자 오류, 둘 다 주어도 인자 오류, 나쁜 주소는 관제소가 거절한다.
    assert _cli(live, tmp_path, BIN_REPO, "redirect", "r1").returncode == 2
    assert _cli(live, tmp_path, BIN_REPO, "redirect", "r1", "https://x/", "--clear").returncode == 2
    r = _cli(live, tmp_path, BIN_REPO, "redirect", "r1", "javascript:x")
    assert r.returncode == 1 and repos.merge_redirect(conn, "r1") == ""


def test_repo_bind_matches_non_github_origin(live, tmp_path):
    """GitHub 아닌 origin(로컬 맨 저장소)도 접은 정체성으로 맞춘다. 모르면 add 에 넣을 그 글을 알려 준다(이슈 #20089 작업 2)."""
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    bare = tmp_path / "remote" / "app.git"
    _git(clone, "remote", "set-url", "origin", str(bare))
    r = _cli(live, tmp_path, BIN_REPO, "bind", str(clone))
    assert r.returncode == 1 and f"--github {tmp_path / 'remote' / 'app'} " in r.stderr
    assert _api(live, "add", {"key": "app", "github": str(tmp_path / "remote" / "app"), "base": "develop"})[0] == 200
    r = _cli(live, tmp_path, BIN_REPO, "bind", str(clone))
    assert r.returncode == 0, r.stderr
    assert "묶었다: app" in r.stdout


def test_repo_bind_without_manifest_is_no_gate(live, tmp_path):
    """선언이 없는 체크아웃은 「선언 깨짐」이 아니라 「선언 없음 · 게이트 없음」이고 check 도 0 이다(이슈 #20089 작업 5)."""
    clone = _remote_with_manifest(tmp_path, MINIMAL, path="docs/other.toml")
    _git(clone, "remote", "set-url", "origin", "git@github.com:o/n.git")
    assert _api(live, "add", {"key": "r1", "github": "o/n", "base": "develop"})[0] == 200
    r = _cli(live, tmp_path, BIN_REPO, "bind", str(clone))
    assert r.returncode == 0, r.stderr
    assert "r1: 선언 없음 · 게이트 없음 · 신뢰 아니오" in r.stdout and "깨짐" not in r.stdout
    r = _cli(live, tmp_path, BIN_REPO, "check", "r1")
    assert r.returncode == 0 and "선언 없음" in r.stdout
    r = _cli(live, tmp_path, BIN_REPO, "list")
    assert "선언 없음" in r.stdout and "깨짐" not in r.stdout
