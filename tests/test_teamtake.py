"""팀 버전을 묻고 견주고 클론을 옮기는 `teamtake`(이슈 #20574 Task 1) — 진짜 git(임시 bare 저장소가 origin)과 `teamapi.call` 대역으로
잰다. 망에 닿지 않는다."""
import json
import os
import subprocess
import sys

import pytest

import config
import deploymark
import installjoin
import sitecfg
import teamapi
import teamtake
import updateinfo

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
OTHER = "f" * 40


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env={**env, **_GIT_ENV})
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


class Repos:
    """작업 저장소 → bare origin → 클론. 발행 r1·r2 가 있고 클론은 r2(main 위)에 있다."""

    def __init__(self, tmp):
        self.work, self.origin, self.clone = tmp / "work", tmp / "origin.git", tmp / "clone"
        self.work.mkdir()
        git(self.work, "init", "-q", "-b", "main")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True, capture_output=True)
        git(self.work, "remote", "add", "origin", str(self.origin))
        self.sha = {}
        self.publish(1)
        self.publish(2)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.clone)], check=True, capture_output=True)

    def publish(self, n, *, number=None, notes=None):
        (self.work / "release.json").write_text(json.dumps({"number": n if number is None else number, "compat": 1}))
        if notes is not None:
            (self.work / "release-notes.json").write_text(json.dumps(notes))
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "--allow-empty", "-m", f"관제소 발행 r{n}")
        git(self.work, "tag", "-a", f"r{n}", "-m", f"r{n}")
        git(self.work, "push", "-q", "origin", "main", f"refs/tags/r{n}")
        self.sha[n] = git(self.work, "rev-parse", "HEAD")
        return self.sha[n]

    def retag(self, n):
        """공개 저장소의 r<n> 을 다른 커밋으로 바꾼다 → 새 커밋."""
        git(self.work, "commit", "-q", "--allow-empty", "-m", "바꿔치기")
        git(self.work, "tag", "-f", "-a", f"r{n}", "-m", "again")
        git(self.work, "push", "-q", "-f", "origin", f"refs/tags/r{n}")
        return git(self.work, "rev-parse", "HEAD")

    def cut(self):
        git(self.clone, "remote", "set-url", "origin", str(self.origin) + ".gone")

    def head(self):
        return git(self.clone, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path):
    return Repos(tmp_path)


@pytest.fixture
def server(monkeypatch):
    """`teamapi.call` 대역 — `box["answer"]` 을 그대로 낸다."""
    box = {"answer": None, "calls": []}

    def call(method, path, **kw):
        box["calls"].append((method, path))
        if isinstance(box["answer"], Exception):
            raise box["answer"]
        return box["answer"]
    monkeypatch.setattr(teamapi, "call", call)
    return box


def me(release, commit=None, own=None, head="1.2"):
    return (200, {"login": "alice", "install": {"release": release, "commit": commit, "own": own or release}},
            {"x-watchdog-server-version": head})


# ── 묻기 ──────────────────────────────────────────────────────────────

def _ans(server="ok", error="", release=None, commit="", own=None):
    return {"server": server, "server_error": error, "release": release, "commit": commit, "own": own}


@pytest.mark.parametrize("answer, want", [
    (me(97, "a" * 40, 95), _ans(release=97, commit="a" * 40, own=95)),
    (me(97, None, 95), _ans(release=97, own=95)),
    (me(97, "abc", 95), _ans(release=97, own=95)),                                   # 40자가 아닌 커밋
    ((200, {"login": "a", "install": {"release": True, "commit": None, "own": 0}}, {}), _ans("none")),
    ((200, {"login": "a", "install": None}, {"x-watchdog-server-version": "1.0"}), _ans("none")),
    ((200, {"login": "a"}, {"x-watchdog-server-version": "1.95"}), _ans(release=95, own=95)),      # 옛 서버
    ((200, {"login": "a"}, {"x-watchdog-server-version": "1.0"}), _ans("none")),
    ((426, {"error": "version", "server_version": "2.98"}, {}), _ans(release=98, own=98)),
    ((401, {"error": "bad_token"}, {}), _ans("token")),
    ((401, {"error": "no_token"}, {}), _ans("token")),
])
def test_ask(server, answer, want):
    server["answer"] = answer
    assert teamtake.ask() == want
    assert server["calls"] == [("GET", "/me")]


@pytest.mark.parametrize("answer, why", [
    ((0, {"error": "net", "message": "[Errno -2] Name or service not known"}, {}),
     "팀 서버 이름을 찾지 못했다 — 사내망이나 VPN 연결을 본다"),
    ((0, {"error": "net", "message": "[Errno -3] Temporary failure in name resolution"}, {}),
     "팀 서버 이름을 찾지 못했다 — 사내망이나 VPN 연결을 본다"),
    ((0, {"error": "net", "message": "timed out"}, {}), "팀 서버가 제때 답하지 않았다"),
    ((0, {"error": "net", "message": "[Errno 111] Connection refused"}, {}), "팀 서버가 연결을 받지 않았다"),
    ((0, {"error": "net", "message": "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: certificate has expired"}, {}),
     "팀 서버의 인증서를 확인하지 못했다"),
    ((0, {"error": "net", "message": "첫 줄\n[Errno 113] No route to host"}, {}), "[Errno 113] No route to host"),
    ((503, b"<html>", {}), "팀 서버가 오류(503)로 답했다"),
    ((404, b"nope", {}), "그 주소에 팀 서버가 없다 — 사이트 설정의 팀 주소를 본다"),
    ((401, b"proxy", {}), "팀 서버가 오류(401)로 답했다"),                              # 앞단의 401 은 토큰 폐기가 아니다
    ((403, {"error": "x", "message": "막혔다"}, {}), "막혔다"),
    ((200, b"<html>login</html>", {}), "팀 서버의 답이 아니다 — 사이트 설정의 팀 주소를 본다"),
    ((200, {"hello": 1}, {}), "팀 서버의 답이 아니다 — 사이트 설정의 팀 주소를 본다"),
    (teamapi.NotConfigured("x"), "사이트 설정에 팀 서버 주소가 없다"),
    (ConnectionResetError("끊겼다"), "끊겼다"),
])
def test_ask_down_reasons(server, answer, why):
    server["answer"] = answer
    assert teamtake.ask() == _ans("down", why)


def test_ask_without_record_does_not_observe(server, monkeypatch):
    monkeypatch.setattr(teamapi, "_send", lambda m, p, **kw: me(5, OTHER))
    assert teamtake.ask(record=False)["release"] == 5 and server["calls"] == []


# ── 견주기 ────────────────────────────────────────────────────────────

def _probe(take, error="", public=""):
    return {"take": take, "take_error": error, "public_commit": public}


def test_probe_ok_and_unknown_commit(repos):
    sha = repos.publish(3)
    assert teamtake.probe(str(repos.clone), 3, sha) == _probe("ok")
    assert teamtake.probe(str(repos.clone), 3, "") == _probe("ok")
    assert repos.head() == repos.sha[2]                                   # HEAD 는 안 건드린다


def test_probe_missing(repos):
    assert teamtake.probe(str(repos.clone), 9, OTHER) == _probe("missing")


def test_probe_server_commit_differs(repos):
    sha = repos.publish(3)
    assert teamtake.probe(str(repos.clone), 3, OTHER) == _probe("mismatch", public=sha)


def test_probe_replaced_tag_is_mismatch(repos):
    old = repos.sha[2]
    new = repos.retag(2)
    assert teamtake.probe(str(repos.clone), 2, old) == _probe("mismatch", public=new)
    assert teamtake.probe(str(repos.clone), 2, "") == _probe("mismatch", public=new)


def test_probe_other_replaced_tag_does_not_matter(repos):
    repos.retag(1)
    sha = repos.publish(3)
    assert teamtake.probe(str(repos.clone), 3, sha) == _probe("ok")
    assert teamtake.probe(str(repos.clone), 9, "") == _probe("missing")       # rc 1 이어도 닿은 것이다


def test_probe_r1_is_not_r12(repos):
    """거절 줄의 번호는 글자 앞부분이 아니라 통째로 견준다."""
    sha = repos.publish(12)
    git(repos.clone, "fetch", "-q", "--tags", "origin")
    repos.retag(1)
    assert teamtake.probe(str(repos.clone), 12, sha) == _probe("ok")


def test_probe_retagged_on_the_same_commit_is_ok(repos):
    git(repos.work, "tag", "-f", "-a", "r2", "-m", "again")
    git(repos.work, "push", "-q", "-f", "origin", "refs/tags/r2")
    assert teamtake.probe(str(repos.clone), 2, repos.sha[2]) == _probe("ok")


def test_probe_unreachable_even_with_local_tag(repos):
    repos.cut()
    got = teamtake.probe(str(repos.clone), 2, repos.sha[2])
    assert got["take"] == "down" and got["take_error"] and got["public_commit"] == ""


@pytest.mark.parametrize("rc, err, why", [
    (128, "fatal: unable to access 'https://github.com/a/b/': Could not resolve host: github.com",
     "github.com 이름을 찾지 못했다 — 인터넷 연결을 본다"),
    (-1, "20초 안에 끝나지 않았다", "공개 저장소가 제때 답하지 않았다"),
    (128, "fatal: unable to access 'x': Failed to connect to github.com port 443: Connection timed out",
     "공개 저장소가 제때 답하지 않았다"),
    (128, "fatal: unable to access 'x': Failed to connect to github.com port 443 after 3 ms: Couldn't connect to server",
     "공개 저장소가 연결을 받지 않았다"),
    (1, "error: unable to write file: No space left on device\nfatal: x", "디스크가 가득 찼다 — 자리를 비운다"),
    (128, "fatal: https://u:pw" + "@" + "github.com/x 이상\n\nand the repository exists.", "fatal: https://github.com/x 이상"),
    (1, "", "까닭은 실행 로그에 있다"),
])
def test_probe_down_reasons(repos, monkeypatch, rc, err, why):
    monkeypatch.setattr(updateinfo, "_git", lambda *a, **k: (rc, "", err))
    assert teamtake.probe(str(repos.clone), 2, "") == _probe("down", why)


def test_fetch_only_is_silent(repos):
    repos.publish(3)
    assert teamtake.fetch_only(str(repos.clone)) is None
    assert git(repos.clone, "tag", "-l", "r3") == "r3"
    repos.cut()
    assert teamtake.fetch_only(str(repos.clone)) is None


# ── 옮기기 ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("on_branch", [True, False])
def test_take_moves_then_does_nothing(repos, on_branch):
    if not on_branch:
        git(repos.clone, "checkout", "-q", "--detach", "r1")
    sha = repos.publish(3)
    teamtake.fetch_only(str(repos.clone))
    assert teamtake.take(str(repos.clone), 3, sha) is True
    assert repos.head() == sha
    assert teamtake.take(str(repos.clone), 3, sha) is False


@pytest.mark.parametrize("on_branch", [True, False])
def test_take_goes_back_when_number_differs(repos, on_branch):
    if not on_branch:
        git(repos.clone, "checkout", "-q", "--detach", "r1")
    before = repos.head()
    sha = repos.publish(3, number=7)
    teamtake.fetch_only(str(repos.clone))
    with pytest.raises(installjoin.Fail, match="옮기기 전 자리로 되돌렸다") as e:
        teamtake.take(str(repos.clone), 3, sha)
    assert not isinstance(e.value, teamtake.Mismatch)
    assert repos.head() == before
    p = subprocess.run(["git", "-C", str(repos.clone), "symbolic-ref", "--short", "HEAD"], capture_output=True, text=True)
    assert p.stdout.strip() == ("main" if on_branch else "")


def test_take_mismatch_does_not_move(repos):
    repos.publish(3)
    teamtake.fetch_only(str(repos.clone))
    with pytest.raises(teamtake.Mismatch):
        teamtake.take(str(repos.clone), 3, OTHER)
    assert repos.head() == repos.sha[2]


def test_take_goes_back_when_head_is_not_the_checked_commit(repos, monkeypatch):
    """옮긴 뒤의 둘째 대조 — 번호가 같아도 HEAD 가 견준 커밋이 아니면 되돌린다."""
    before, sha = repos.head(), repos.publish(3)
    repos.publish(4, number=3)
    teamtake.fetch_only(str(repos.clone))
    real = installjoin._git
    monkeypatch.setattr(installjoin, "_git", lambda src, *a, **k: real(
        src, *("refs/tags/r4" if a[0] == "checkout" and x == "refs/tags/r3" else x for x in a), **k))
    with pytest.raises(installjoin.Fail, match="HEAD 가 .*옮기기 전 자리로 되돌렸다"):
        teamtake.take(str(repos.clone), 3, sha)
    assert repos.head() == before


def test_take_refuses_dirty_and_missing(repos):
    repos.publish(3)
    with pytest.raises(installjoin.Fail, match="r3"):                      # 아직 안 받은 태그
        teamtake.take(str(repos.clone), 3, "")
    teamtake.fetch_only(str(repos.clone))
    (repos.clone / "release.json").write_text("{}")
    with pytest.raises(installjoin.Fail, match="고친 파일"):
        teamtake.take(str(repos.clone), 3, "")
    assert repos.head() == repos.sha[2]


# ── `update`(손 명령의 팀 길) ──────────────────────────────────────────

@pytest.fixture
def site(tmp_path, monkeypatch, repos):
    """r2 를 깐 팀 관제소 — 배포 사본, 설치 기록(`channel` team), 팀 주소."""
    home, dst = tmp_path / "wdhome", tmp_path / "deploy"
    home.mkdir()
    dst.mkdir()
    (home / "install.json").write_text(json.dumps({"src": str(repos.clone), "channel": "team"}))
    (dst / "release.json").write_text(json.dumps({"number": 2, "compat": 1}))
    toml = tmp_path / "site.toml"
    toml.write_text(f'[team]\nurl = "https://team.example/watchdog"\n[paths]\ndeploy_dir = "{dst}"\n')
    monkeypatch.setenv("WATCHDOG_HOME", str(home))
    monkeypatch.setenv("WATCHDOG_SITE", str(toml))
    monkeypatch.setattr(config, "DEPLOY_DIR", str(dst))
    sitecfg.reset_for_tests()
    deploymark.reset_for_tests()
    yield dst
    deploymark.reset_for_tests()


def _update(repos, installed=2, dry=False):
    return teamtake.update(str(repos.clone), installed, dry)


def test_update_moves_to_team_version_not_public_latest(site, repos, server):
    sha = repos.publish(3)
    repos.publish(4)
    server["answer"] = me(3, sha)
    assert _update(repos) == (3, True)
    assert repos.head() == sha
    assert updateinfo.read_check()["latest"] == 3
    assert _update(repos) == (3, False)


def test_update_same_version_stays(site, repos, server, capsys):
    server["answer"] = me(2, repos.sha[2])
    assert _update(repos) == (2, False)
    assert "이미 r2" in capsys.readouterr().out


def test_update_never_lowers(site, repos, server):
    server["answer"] = me(1, repos.sha[1])
    assert _update(repos) == (2, False)
    assert repos.head() == repos.sha[2]


def test_update_brings_a_stray_clone_back_to_installed(site, repos, server):
    """클론만 앞선 자리(공개 최신)에 있으면 깔린 버전으로 — 팀 버전을 넘겨 깔지 않는다."""
    repos.publish(3)
    git(repos.clone, "pull", "-q", "--tags")
    server["answer"] = me(2, repos.sha[2])
    assert _update(repos) == (2, True)
    assert repos.head() == repos.sha[2]


@pytest.mark.parametrize("answer, say", [
    ((0, {"message": "timed out"}, {}), "팀 서버가 제때 답하지 않았다"),
    ((200, {"login": "a", "install": None}, {}), "팀 버전을 모른다"),
])
def test_update_unknown_team_version_keeps_installed(site, repos, server, capsys, answer, say):
    server["answer"] = answer
    assert _update(repos) == (2, False)
    assert say in capsys.readouterr().out


def test_update_uses_last_known_when_server_is_down(site, repos, server):
    sha = repos.publish(3)
    server["answer"] = me(3, sha)
    updateinfo.check_now()
    server["answer"] = (503, b"", {})
    assert _update(repos) == (3, True)


def test_update_fails(site, repos, server):
    server["answer"] = (401, {"error": "bad_token"}, {})
    with pytest.raises(installjoin.Fail, match="팀 연결이 끊겼다.*https://team.example/watchdog/install"):
        _update(repos)
    server["answer"] = me(9, OTHER)
    with pytest.raises(installjoin.Fail, match="r9.*그 발행이 없다"):
        _update(repos)
    repos.publish(3)
    server["answer"] = me(3, OTHER)
    with pytest.raises(teamtake.Mismatch, match="r3"):
        _update(repos)
    repos.cut()
    server["answer"] = me(3, repos.sha[3])
    with pytest.raises(installjoin.Fail, match="아직 받을 수 없다"):
        _update(repos)
    assert repos.head() == repos.sha[2]


def test_update_plain_folder_is_not_moved(site, repos, server, tmp_path, capsys):
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "release.json").write_text(json.dumps({"number": 2}))
    server["answer"] = me(3, OTHER)
    assert teamtake.update(str(plain), 2) == (2, False)
    assert "git 클론이 아니" in capsys.readouterr().out


def test_update_works_without_a_deploy_copy(site, repos, server):
    """배포 사본이 깨져 갈래를 못 정해도 손 명령은 돈다 — 멈춘 관제소를 되살리는 길이다."""
    os.remove(site / "release.json")
    sha = repos.publish(3)
    server["answer"] = me(3, sha)
    assert _update(repos, installed=0) == (3, True)


def test_update_dry_run_writes_nothing(site, repos, server, monkeypatch, capsys):
    sha = repos.publish(3)
    monkeypatch.setattr(teamapi, "_send", lambda m, p, **kw: me(3, sha))
    assert _update(repos, dry=True) == (3, False)
    assert "(dry-run) 클론을 r3 으로 옮기고" in capsys.readouterr().out
    assert server["calls"] == [] and not os.path.exists(updateinfo.state_dir())
    assert repos.head() == repos.sha[2] and git(repos.clone, "tag", "-l", "r3") == ""


def _cli(site, repos, answer, *args):
    """실제로 불리는 꼴(하위 프로세스, 결과는 fd 3). 서버만 대역이다 → (rc, 표준출력, 표준오류, fd 3)."""
    code = ("import sys, teamapi, teamtake\n"
            f"teamapi.call = lambda *a, **k: {answer!r}\n"
            "sys.exit(teamtake.main(sys.argv[1:]))\n")
    r, w = os.pipe()
    try:
        p = subprocess.run(["bash", "-c", f'exec "$@" 3>&{w}', "x", sys.executable, "-c", code, "update",
                            "--src", str(repos.clone), "--installed", "2", *args],
                           capture_output=True, text=True, cwd=WD, pass_fds=(w,), timeout=120)
    finally:
        os.close(w)
    with os.fdopen(r) as f:
        return p.returncode, p.stdout, p.stderr, f.read()


def test_cli_result_goes_to_fd3(site, repos):
    sha = repos.publish(3)
    rc, out, err, res = _cli(site, repos, me(3, sha))
    assert (rc, err, res) == (0, "", "3\t1\n"), err
    assert "클론을 r3 으로 옮겼다(전: r2)" in out
    assert _cli(site, repos, me(3, sha))[3] == "3\t0\n"


def test_cli_failure_is_the_last_line(site, repos):
    rc, _out, err, res = _cli(site, repos, (401, {"error": "bad_token"}, {}))
    assert rc == 1 and res == "" and err.strip().splitlines()[-1].startswith("실패: 팀 연결이 끊겼다")
