"""옮긴 설치 시험(이슈 #1054, 3단계 판 E — spec 9절 3행).

관제소가 「저장소 밖 아무 자리에 풀어도, 사이트 설정 없이, 남의 홈에서」 뜨는지를 잰다. 커밋된 트리
(`git archive HEAD`)를 저장소와 다른 임시 디렉터리에 풀고, 토큰 하나만 있는 임시 HOME 으로 콘솔을
자식 프로세스로 띄워 `/` 와 `/issues` 가 200 인지 본다. 작업 트리가 아니라 **커밋본**을 푸는 까닭은
게이트가 재는 것이 머지될 커밋이기 때문이다 — 커밋에 빠진 파일은 여기서 빨강이 된다.

- 환경은 빈 바탕에서 짓는다. 개발 머신의 `WATCHDOG_*`·`OPS_*`·`PYTHONPATH` 를 물려받으면 시험이
  머신마다 갈리고, 바깥 플러그인 경로가 새어 「트리 안 플러그인만」 이 아니게 된다.
- `WATCHDOG_SITE` 는 없는 파일이다 — site.toml 없는 첫 기동(중립 기본값)이 시험 대상이다.
- 바인드는 루프백 빈 포트, 인증서는 없다 — TLS 규칙(판 A)상 평문으로 떠야 한다.
- `claude`·`tmux`·`ssh` 는 실패하는 가짜를 PATH 앞에 둔다(`test_all_plugins_off.py` 와 같은 까닭 —
  콘솔의 뒷일이 진짜 세션·원격을 묻지 않게).
- 미리보기(:8100)는 포트가 상수라 루프백 8100 을 잡으려 한다. 이미 잡혀 있으면 콘솔은 미리보기 없이
  뜬다(`console.start_preview`) — 이 시험은 그 경우도 초록이다.
"""
import http.client
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import time

import pytest

from team_server import _hold_port

_WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 멈춘 콘솔을 끊는 시한이다. 죽은 콘솔은 `wait_ready` 가 바로 잡으므로 길게 두어도 빨강이 늦지 않다. 기동은 보통 4초지만
# CPU 를 1/4 만 받으면 40~50초라, 30초일 때는 바쁜 기계의 게이트가 졌다(이슈 #20858).
_START_TIMEOUT = 120.0


class _StartFailed(AssertionError):
    pass


def _git(*args, cwd=_WD):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=60)


def _repo_root_and_prefix():
    """(저장소 루트, 루트에서 이 관제소 디렉터리까지의 상대 경로). git 이 없으면 skip."""
    if shutil.which("git") is None:
        pytest.skip("git 이 없다 — 커밋된 트리를 풀 수 없다")
    p = _git("rev-parse", "--show-toplevel")
    if p.returncode != 0:
        pytest.skip("git 작업 트리 밖이다(배포 사본 등) — 커밋된 트리를 풀 수 없다")
    from helpers import in_work_checkout
    if not in_work_checkout():
        pytest.skip("작업 체크아웃이 아니다 — 커밋된 관제소 트리를 풀 저장소가 없다(다른 저장소 안에 푼 사본 등)")
    root = p.stdout.decode().strip()
    return root, os.path.relpath(os.path.realpath(_WD), os.path.realpath(root))


@pytest.fixture(scope="module")
def installed(tmp_path_factory):
    """커밋된 관제소 트리를 푼 디렉터리(그 안에 console.py). 모듈에서 한 번 푼다."""
    root, prefix = _repo_root_and_prefix()
    # 관제소 발행 트리와 같은 뺄 목록(`pubgate`) — 기록·라이브 캡처·프로젝트 플러그인은 실행에 안 쓰이고
    # 증거가 수만 inode 를 차지한다.
    from pubgate import archive_pathspec
    spec = archive_pathspec(prefix)
    p = subprocess.run(["git", "archive", "--format=tar", "HEAD", "--", *spec],
                       cwd=root, capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr.decode(errors="replace")[-2000:]
    dest = tmp_path_factory.mktemp("relocated") / "install"
    dest.mkdir()
    tar_path = dest.parent / "tree.tar"
    tar_path.write_bytes(p.stdout)
    with tarfile.open(tar_path) as tf:
        tf.extractall(dest, filter="data")
    tar_path.unlink()
    home_dir = dest / prefix
    assert (home_dir / "console.py").is_file(), sorted(os.listdir(dest))
    # 설치 위치가 저장소와 달라야 「옮긴」 설치다 — 저장소 안 경로를 몰래 쓰면 여기서 갈린다.
    real = os.path.realpath(home_dir)
    assert real != os.path.realpath(_WD)
    assert not real.startswith(os.path.realpath(root) + os.sep)
    return home_dir


@pytest.fixture
def port():
    """시험이 끝날 때까지 잡아 둔 포트. 고르고 바로 놓으면 콘솔이 묶기까지의 몇 초 사이에 다른 시험의 콘솔이 같은
    포트에 서고, 그 콘솔이 302·200 을 대신 답해 우리 로그만 빈 채 진다(이슈 #20858)."""
    with _hold_port() as s:
        yield s.getsockname()[1]


def _child_env(tmp, port, *, plugins=None, token=True, host="127.0.0.1"):
    """빈 바탕에서 지은 자식 환경. plugins: None 이면 `WATCHDOG_PLUGINS` 없음(트리 안 전부),
    문자열이면 그 값(빈 값 = 모두 끔)."""
    home = tmp / "home"
    home.mkdir()
    if token:
        wd = home / ".watchdog"
        wd.mkdir()
        tok = wd / "token"
        tok.write_text(os.urandom(16).hex() + "\n", encoding="utf-8")
        tok.chmod(0o600)
    fake = tmp / "fakebin"
    fake.mkdir()
    for name in ("claude", "tmux", "ssh"):
        f = fake / name
        f.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        f.chmod(0o755)
    env = {
        "HOME": str(home),
        "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH') or os.defpath}",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",   # 「console on …」 줄이 파일 버퍼에 갇히지 않게
        "WATCHDOG_SITE": str(tmp / "no-site" / "site.toml"),
        "XDG_RUNTIME_DIR": str(home),       # 사용자 systemd 없음 — 세션 조회가 진짜 scope 를 안 띄운다(이슈 #20710)
        "OPS_SVC_HOST": host,
        "OPS_SVC_PORT": str(port),
    }
    if os.environ.get("TMPDIR"):
        env["TMPDIR"] = os.environ["TMPDIR"]
    if plugins is not None:
        env["WATCHDOG_PLUGINS"] = plugins
    assert not os.path.exists(env["WATCHDOG_SITE"])
    return env


class _Console:
    """자식 콘솔 하나. `with` 를 나가면 반드시 내린다(terminate → 5초 뒤 kill)."""

    def __init__(self, install, tmp, env, port):
        self.port = port
        self.log = tmp / "console.log"
        self._log_f = open(self.log, "wb")
        # 유닛과 같은 꼴 — 절대 경로로 실행하고 작업 디렉터리는 HOME(유닛의 기본값)이다.
        self.proc = subprocess.Popen(
            [sys.executable, str(install / "console.py")], cwd=env["HOME"], env=env,
            stdin=subprocess.DEVNULL, stdout=self._log_f, stderr=subprocess.STDOUT)

    def tail(self, n=3000):
        try:
            return self.log.read_bytes()[-n:].decode("utf-8", "replace")
        except OSError:
            return ""

    def wait_ready(self, timeout=_START_TIMEOUT):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rc = self.proc.poll()
            if rc is not None:
                raise _StartFailed(f"콘솔이 기동 중 끝났다(rc={rc}):\n{self.tail()}")
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.5):
                    return
            except OSError:
                time.sleep(0.1)
        raise _StartFailed(f"콘솔이 {timeout:.0f}초 안에 포트를 안 열었다:\n{self.tail()}")

    def get(self, path):
        """(status, Location, 본문) — 302 를 따라가지 않는다."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            conn.request("GET", path)
            r = conn.getresponse()
            return r.status, r.getheader("Location"), r.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        self._log_f.close()


@pytest.mark.parametrize("plugins", [None, ""], ids=["all-on", "all-off"])
def test_relocated_install_serves_home_and_issues(installed, tmp_path, port, plugins):
    env = _child_env(tmp_path, port, plugins=plugins)
    with _Console(installed, tmp_path, env, port) as c:
        c.wait_ready()
        status, loc, body = c.get("/")
        # `/` 는 두 꼴 모두 첫 화면으로 302 한다 — 「지금」은 이슈 화면으로 합쳤다(#20145 판 2, 고르지 않았으면 이슈).
        assert status == 302 and (loc or "").endswith("/issues"), f"/ → {status} {loc}\n--- console ---\n{c.tail()}"
        status, _loc, body = c.get("/issues")
        assert status == 200, f"/issues → {status}\n{body[:500]}\n--- console ---\n{c.tail()}"
        assert "<html" in body.lower(), body[:500]
        assert c.proc.poll() is None, c.tail()
        # 인증서 없는 루프백은 평문으로 떠야 한다(TLS 규칙 — 판 A).
        assert f"console on http://127.0.0.1:{port}" in c.tail(20000), c.tail()


@pytest.mark.parametrize("case", ["no-token", "public-bind-no-cert"])
def test_relocated_install_detects_refused_start(installed, tmp_path, port, case):
    """기동을 거부하는 설치는 위 시험의 대기(`wait_ready`)가 빨강으로 잡는다 — 그물이 무는지 잰다.
    토큰이 없거나, 루프백 밖 바인드인데 인증서가 없으면 콘솔은 바인드 전에 끝난다. 루프백 밖 주소는
    문서용 예약 대역(192.0.2.0/24)이라 실제로 열릴 일이 없다."""
    if case == "no-token":
        env, needle = _child_env(tmp_path, port, token=False), "토큰"
    else:
        env, needle = _child_env(tmp_path, port, host="192.0.2.1"), "인증서"
    with _Console(installed, tmp_path, env, port) as c:
        with pytest.raises(_StartFailed) as ei:
            c.wait_ready()
    assert "기동 중 끝났다" in str(ei.value), str(ei.value)
    assert needle in str(ei.value), str(ei.value)
