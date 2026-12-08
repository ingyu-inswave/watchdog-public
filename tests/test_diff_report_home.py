"""diff-report 의 자리(이슈 #1052, 3단계 판 C Task 6) — 관제소 트리 안 `diff-report/`.

콘솔(`codeview`, `gitlog`)은 리포트 렌더 함수를 관제소 디렉터리의 `diff-report/` 에서 싣는다. 배포 사본도
그 자리를 함께 옮기므로, 저장소의 옛 자리(`<저장소>/tools/diff-report`)가 없는 머신에서도 `/code`·`/git`
diff 가 그려진다.

옛 자리는 디렉터리로 남고 추적 파일 열한 개가 새 자리를 가리키는 **파일** 심링크다. 디렉터리 심링크로 바꾸면
머지가 git 이 무시하는 `served/`(서빙 중인 리포트)와 `.run/` 을 말없이 지운다(계획 판 C 펼침 ⑥). 트리 밖
호출자(skills, agents, `tools/laptop-run`, `tools/relay`)는 옛 경로로 부르므로 하나라도 빠지면 끊긴다.
경로 값은 `tmp_path` 와 이 파일의 자리에서 짓는다.
"""
import os
import subprocess

import pytest
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))      # 관제소 디렉터리
SCRIPT = os.path.join(HERE, "bin", "deploy-console")
NEW = os.path.join(HERE, "diff-report")
# 옛 자리에 심링크로 있던 이름 — 전환(이슈 #2294 판 A 2단계)에서 대리 파일 셋만 남기고 지웠다.
OLD_NAMES = ("CLAUDE.md", "FIGURE.md", "LINKS.md", "PROOF.md", "RENDER.md", "capture", "capture.mjs",
             "diff_report.py", "proof", "proof.py", "serve")
# 그 가운데 부르는 셋은 심링크가 아니라 대리 파일이다(이슈 #2294 판 A, spec 3.5 ㄱ) — claude-home 이 관제소 트리를
# `wdtree` 규칙으로만 찾는다. 파이썬은 `wdfacade.load("<상대>", globals())`, 셸은 `"$T/<상대>"` 로 진짜 파일에 닿는다.
OLD_PROXIES = ("diff_report.py", "proof", "serve")


def _env_without_pythonpath(**extra):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(extra)
    return env


def test_codeview_loads_diff_report_from_tree(tmp_path):
    """임시 HOME(옛 홈 경로가 없다)에서도 `codeview.dr`·`gitlog.dr` 가 관제소 트리의 `diff-report/` 것이다.

    `codeview` 는 `gitlog` 를 먼저 싣고 `gitlog` 가 트리 안 자리를 `sys.path` 에 얹어 `diff_report` 를 싣는다 —
    그래서 실린 모듈의 파일만 재면 `codeview` 의 자리 식이 옛 홈 경로로 돌아가도 초록이다(머지 전 리뷰 M1).
    두 모듈 각각의 `DIFF_REPORT_DIR`(못 실었을 때 안내문이 적는 자리)도 잰다."""
    home = tmp_path / "home"
    home.mkdir()
    code = ("import os, sys; sys.path.insert(0, os.getcwd()); import config, codeview, gitlog; "
            "print(config.WD_DIR); print(codeview.dr and os.path.realpath(codeview.dr.__file__)); "
            "print(gitlog.dr and os.path.realpath(gitlog.dr.__file__)); "
            "print(codeview.DIFF_REPORT_DIR); print(gitlog.DIFF_REPORT_DIR)")
    r = subprocess.run([sys.executable, "-c", code], cwd=HERE, capture_output=True, text=True,
                       env=_env_without_pythonpath(HOME=str(home)), timeout=120)
    assert r.returncode == 0, r.stderr
    wd, cv, gl, cv_dir, gl_dir = r.stdout.splitlines()[-5:]
    tree = os.path.join(wd, "diff-report")
    assert cv_dir == tree, f"codeview 의 diff-report 자리가 관제소 트리 밖이다: {cv_dir}"
    assert gl_dir == tree, f"gitlog 의 diff-report 자리가 관제소 트리 밖이다: {gl_dir}"
    want = os.path.realpath(tree) + os.sep
    assert cv.startswith(want), f"codeview 가 트리 밖의 diff-report 를 실었다: {cv}"
    assert gl.startswith(want), f"gitlog 가 트리 밖의 diff-report 를 실었다: {gl}"


def test_old_diff_report_path_keeps_only_proxies():
    """옛 자리는 디렉터리이고(디렉터리 심링크 아님), 부르는 셋은 트리 안 진짜 파일로 넘기는 대리 파일이다. 나머지 이름의
    옛 심링크는 전환에서 지웠다(이슈 #2294 판 A 2단계) — 되살아나면 claude-home 이 지운 관제소 자리를 가리킨다.
    `CLAUDE.md` 는 심링크가 아니라 새 자리를 알려 주는 안내 문서다.
    옛 자리는 claude-home 의 관제소 트리 밖이다 — 작업 체크아웃 밖 사본(공개 레포)은 건너뛴다(`needs_claude_home` 규칙)."""
    from helpers import skip_without_claude_home
    OLD = str(skip_without_claude_home("tools", "diff-report"))
    assert os.path.isdir(OLD) and not os.path.islink(OLD), \
        "옛 자리는 실제 디렉터리여야 한다 — 디렉터리 심링크로 바뀌는 머지가 무시된 served/ 를 지운다"
    for name in OLD_PROXIES:
        p = os.path.join(OLD, name)
        assert os.path.isfile(p) and not os.path.islink(p), f"옛 자리의 {name} 는 대리 파일이어야 한다"
        text = open(p, encoding="utf-8").read()
        rel = f"diff-report/{name}"
        assert f'wdfacade.load("{rel}", globals())' in text or f'"$T/{rel}"' in text, \
            f"옛 자리의 {name} 가 트리 안 {rel} 로 넘기지 않는다"
        assert os.path.isfile(os.path.join(HERE, rel)), rel
    for name in OLD_NAMES:
        if name in OLD_PROXIES:
            continue
        assert not os.path.islink(os.path.join(OLD, name)), f"옛 자리의 {name} 심링크가 되살아났다"
    guide = os.path.join(OLD, "CLAUDE.md")
    assert os.path.isfile(guide) and "~/git/watchdog/diff-report/" in open(guide, encoding="utf-8").read()
    r = subprocess.run(["git", "-C", NEW, "ls-files", "."], capture_output=True, text=True, check=True)
    tracked = {line for line in r.stdout.splitlines() if line}
    non_test = {n for n in tracked if "/" not in n and not n.startswith("test_")
                and n not in ("pytest.ini", ".gitignore")}
    assert set(OLD_PROXIES) <= non_test, "대리 파일이 부르는 진짜 파일이 새 자리에서 빠졌다"


def _block(name):
    with open(SCRIPT, encoding="utf-8") as f:
        lines = f.read().splitlines()
    b = [i for i, s in enumerate(lines) if s.startswith(f"# >>> {name}")]
    e = [i for i, s in enumerate(lines) if s.startswith(f"# <<< {name}")]
    assert len(b) == 1 and len(e) == 1 and b[0] < e[0], f"{name} 블록의 표식이 한 쌍이어야 한다"
    return "\n".join(lines[b[0] + 1:e[0]])


def _run_blocks(src, dst):
    script = "set -euo pipefail\n" + _block("diff-report-list") + "\n" + _block("diff-report-copy") + "\n"
    return subprocess.run(["bash", "-c", script], cwd=src, capture_output=True, text=True,
                          env={**os.environ, "SRC": str(src), "DST": str(dst)})


def test_deploy_copies_diff_report(tmp_path):
    """배포는 `diff-report/*.py` 중 테스트가 아닌 것을 `$DST/diff-report/` 로 옮기고, 없으면 실패한다."""
    src, dst = tmp_path / "src", tmp_path / "dst"
    (src / "diff-report").mkdir(parents=True)
    dst.mkdir()
    for n in ("diff_report.py", "proof.py", "test_diff_report.py"):
        (src / "diff-report" / n).write_text(f"# {n}\n", encoding="utf-8")
    (src / "diff-report" / "capture").write_text("# 이 블록 밖 — capture 는 path-files-list 가 싣는다\n", encoding="utf-8")
    r = _run_blocks(src, dst)
    assert r.returncode == 0, r.stderr
    assert sorted(os.listdir(dst / "diff-report")) == ["diff_report.py", "proof.py"]
    assert (dst / "diff-report" / "proof.py").read_text(encoding="utf-8") == "# proof.py\n"

    empty, dst2 = tmp_path / "empty", tmp_path / "dst2"
    (empty / "diff-report").mkdir(parents=True)
    dst2.mkdir()
    r = _run_blocks(empty, dst2)
    assert r.returncode == 1 and "배포할 diff-report" in r.stderr, (r.returncode, r.stderr)


def test_deploy_counts_diff_report_drift_and_residue():
    """diff-report 만 고친 머지도 배포로 세고(드리프트), 배포 사본에만 남은 diff-report 모듈은 잔재로 본다."""
    with open(SCRIPT, encoding="utf-8") as f:
        body = "\n".join(s for s in f.read().splitlines() if not s.lstrip().startswith("#"))
    i = body.index('for f in "${drfiles[@]}" "${path_files[@]}"; do')
    assert body.index("changed=0") < i < body.index('if [ "$changed" -eq 0 ]')
    assert 'echo "갱신: $f"' in body[i:body.index("done", i)]
    residue = _block("residue-scan")
    assert '"$DST"/diff-report/*.py' in residue, "잔재 검사가 diff-report 자리를 안 본다"


def test_deploy_copies_diff_report_before_top_level_py():
    """diff-report/ 는 최상위 `*.py` 보다 먼저 옮긴다(web·plugins 와 같은 까닭, 머지 전 리뷰) — 둘 사이에서 멈추면
    새 `codeview`·`gitlog` 가 옛(또는 없는) diff-report 를 싣는다. 옛 콘솔 + 새 diff-report 는 무해하다."""
    with open(SCRIPT, encoding="utf-8") as f:
        body = "\n".join(s for s in f.read().splitlines() if not s.lstrip().startswith("#"))
    dr = body.index('cp -- "${drfiles[@]}" "$DST/diff-report/"')
    top = body.index('cp -- "${files[@]}" "${top_files[@]}" "$DST/"')
    assert body.index('if [ "$changed" -eq 0 ]') < dr < top


def test_diff_report_lane_does_not_load_console_conftest():
    """새 자리의 diff-report 레인은 제 `pytest.ini` 가 rootdir 이라 관제소 conftest 를 싣지 않고, 판 전 건수(449)
    이상을 모은다."""
    env = _env_without_pythonpath()
    r = subprocess.run([sys.executable, "-m", "pytest", "--co", "-q", "-p", "no:cacheprovider"],
                       cwd=NEW, capture_output=True, text=True, env=env, timeout=300)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    n = sum(1 for line in r.stdout.splitlines() if "::" in line)
    assert n >= 449, n
    r = subprocess.run([sys.executable, "-m", "pytest", "--fixtures", "-q", "-p", "no:cacheprovider",
                        "test_capture.py"], cwd=NEW, capture_output=True, text=True, env=env, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    for name in ("_reset_sitecfg", "_isolate_merge_push", "_isolate_ops_log"):
        assert name not in r.stdout, f"diff-report 레인이 관제소 conftest 의 {name} 를 실었다"


def test_serve_keeps_reports_under_watchdog_home(tmp_path):
    """`serve` 의 서빙 자리와 pidfile 은 홈 아래 `.watchdog/diff-report/` 다(결정 1103.15, 이슈 #1106) — 코드 트리
    안이 아니다. 임시 HOME 에서 빈 포트로 띄우고 같은 명령의 `--stop` 으로 끈다."""
    import socket
    home = tmp_path / "home"
    home.mkdir()
    report = tmp_path / "r.html"
    report.write_text("<p>시험</p>\n", encoding="utf-8")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = str(s.getsockname()[1])
    env = {k: v for k, v in os.environ.items() if k != "DIFF_REPORT_ROOT"}
    env.update(HOME=str(home), DIFF_REPORT_PORT=port)
    serve = os.path.join(NEW, "serve")
    r = subprocess.run(["bash", serve, str(report)], capture_output=True, text=True, env=env,
                       cwd=str(tmp_path), timeout=60)
    try:
        assert r.returncode == 0, r.stderr
        state = home / ".watchdog" / "diff-report"
        assert (state / "served" / "r.html").is_file()
        assert any((state / ".run").glob("*.pid"))
        assert f"READY diff-report {state / 'served'} " in r.stdout
        assert not os.path.exists(os.path.join(NEW, "served"))
    finally:
        _kill_servers(home)


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(port, name):
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/{name}", timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def _old_server(home, port):
    """옛 자리(홈 아래 .claude/tools/diff-report)의 서빙 중인 서버 — 리포트 하나, pidfile, 진짜 http.server."""
    import time
    old = home / ".claude" / "tools" / "diff-report"
    (old / "served").mkdir(parents=True)
    (old / ".run").mkdir()
    (old / "served" / "old.html").write_text("<p>지난 리포트</p>\n", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--directory",
                             str(old / "served")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (old / ".run" / f"{port}.pid").write_text(f"{proc.pid}\n", encoding="utf-8")
    end = time.monotonic() + 10
    while time.monotonic() < end:
        try:
            if _get(port, "old.html") == 200:
                return old, proc
        except OSError:
            pass
        time.sleep(0.1)
    proc.kill()
    raise AssertionError("옛 서버가 안 떴다")


def _kill_servers(home, *procs):
    """테스트가 띄웠을 수 있는 서버를 모두 끈다 — 손으로 띄운 가짜 옛 서버와, 두 자리(새 `.watchdog`·옛
    `.claude/tools/diff-report`)의 pidfile 이 가리키는 것 전부. `serve` 가 다른 포트로 비켜 띄운 서버도 그 포트의
    pidfile 로 잡힌다 — 실패하거나 변이를 넣은 실행이 http.server 를 남기지 않게(이슈 #1106 리뷰)."""
    import glob
    import signal
    for proc in procs:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
    for f in glob.glob(str(home / ".watchdog" / "diff-report" / ".run" / "*.pid")) + \
            glob.glob(str(home / ".claude" / "tools" / "diff-report" / ".run" / "*.pid")):
        try:
            os.kill(int(open(f, encoding="utf-8").read().strip()), signal.SIGTERM)
        except (OSError, ValueError):
            pass


def _serve_env(home, port):
    env = {k: v for k, v in os.environ.items() if k != "DIFF_REPORT_ROOT"}
    env.update(HOME=str(home), DIFF_REPORT_PORT=str(port))
    return env


def test_serve_takes_over_old_location_server(tmp_path):
    """옛 자리 서버가 떠 있는 머신에서 새 `serve` 는 그 서버를 끄고 **같은 포트**에서 새 자리를 띄운다 — 지난
    리포트 주소와 새 리포트 주소가 둘 다 200 이다(이슈 #1106 리뷰). 옛 디렉터리는 남고, `--stop` 이 새 서버를 끈다."""
    home = tmp_path / "home"
    port = _free_port()
    old, proc = _old_server(home, port)
    serve = os.path.join(NEW, "serve")
    env = _serve_env(home, port)
    new = tmp_path / "new.html"
    new.write_text("<p>새 리포트</p>\n", encoding="utf-8")
    try:
        r = subprocess.run(["bash", serve, str(new)], capture_output=True, text=True, env=env,
                           cwd=str(tmp_path), timeout=60)
        assert r.returncode == 0, r.stderr
        state = home / ".watchdog" / "diff-report"
        assert f"READY diff-report {state / 'served'} {port}" in r.stdout, r.stdout
        assert proc.wait(timeout=10) is not None            # 옛 서버는 꺼졌다
        assert _get(port, "old.html") == 200
        assert _get(port, "new.html") == 200
        assert (old / "served" / "old.html").is_file()      # 옛 자리는 지우지 않는다
        assert (state / "served" / "old.html").is_file()
        r = subprocess.run(["bash", serve, "--stop", "--port", str(port)], capture_output=True,
                           text=True, env=env, cwd=str(tmp_path), timeout=60)
        assert r.returncode == 0 and f"STOP diff-report port={port}" in r.stdout, r.stdout
    finally:
        _kill_servers(home, proc)


def test_serve_stop_reaches_old_location_server(tmp_path):
    """새 자리 pidfile 이 없어도 `--stop --port <옛 포트>` 가 옛 자리 서버를 끈다. 새 리포트를 덮어쓰지 않는다."""
    home = tmp_path / "home"
    port = _free_port()
    _old, proc = _old_server(home, port)
    serve = os.path.join(NEW, "serve")
    try:
        r = subprocess.run(["bash", serve, "--stop", "--port", str(port)], capture_output=True,
                           text=True, env=_serve_env(home, port), cwd=str(tmp_path), timeout=60)
        assert r.returncode == 0 and "옛 자리 서버" in r.stdout, r.stdout
        assert proc.wait(timeout=10) is not None
    finally:
        _kill_servers(home, proc)


def test_serve_ignores_old_pidfile_of_other_process(tmp_path):
    """옛 pidfile 의 pid 가 그 포트의 http.server 가 아니면(재사용된 pid) 건드리지 않는다."""
    home = tmp_path / "home"
    old = home / ".claude" / "tools" / "diff-report"
    (old / ".run").mkdir(parents=True)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    port = _free_port()
    (old / ".run" / f"{port}.pid").write_text(f"{other.pid}\n", encoding="utf-8")
    try:
        r = subprocess.run(["bash", os.path.join(NEW, "serve"), "--stop", "--port", str(port)],
                           capture_output=True, text=True, env=_serve_env(home, port),
                           cwd=str(tmp_path), timeout=60)
        assert "아무것도 하지 않는다" in r.stdout, r.stdout
        assert other.poll() is None
    finally:
        other.kill()


@pytest.mark.parametrize("rc, adopted", [(0, True), (3, False)])
def test_serve_adopts_dev_host_only_on_exit_zero(tmp_path, rc, adopted):
    """cwd 의 `bin/dev-host` 가 0 으로 끝날 때만 그 출력을 URL 호스트로 쓴다. 도달 슬롯이 없어 폴백값을 찍고 3 으로
    끝나면 그 출력을 버리고 wg0, localhost 순으로 내려간다 — 버리지 않으면 VPN 주소가 있어도 `localhost` URL 이
    나가 다른 기기에서 못 연다(이슈 #1372)."""
    home = tmp_path / "home"
    port = _free_port()
    proj = tmp_path / "proj"
    (proj / "bin").mkdir(parents=True)
    dev_host = proj / "bin" / "dev-host"
    dev_host.write_text(f"#!/bin/sh\necho fake-dev-host\nexit {rc}\n", encoding="utf-8")
    dev_host.chmod(0o755)
    page = tmp_path / "page.html"
    page.write_text("<p>리포트</p>\n", encoding="utf-8")
    try:
        r = subprocess.run(["bash", os.path.join(NEW, "serve"), str(page)], capture_output=True, text=True,
                           env=_serve_env(home, port), cwd=str(proj), timeout=60)
        assert r.returncode == 0, r.stderr
        url = [line for line in r.stdout.splitlines() if line.startswith("URL:")][0]
        assert (f"http://fake-dev-host:{port}/" in url) is adopted, url
    finally:
        _kill_servers(home)


def test_serve_prints_console_address_when_registered(tmp_path, monkeypatch):
    """콘솔이 닿으면 `serve` 가 같은 리포트를 `bin/show` 로 등록하고 끝에 `관제소: <주소>` 줄을 더한다(이슈 #20059 판 2).
    기존 `READY`·`URL:` 줄은 그대로다."""
    import re
    import config
    import console
    import showreg
    sys.path.insert(0, os.path.join(HERE, "tests"))
    from helpers import LiveConsole
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(showreg, "SERVED_ROOT", str(home / ".watchdog/diff-report/served"))
    monkeypatch.setattr(console, "_read_token", lambda: "serve-show-token")
    page = tmp_path / "r.html"
    page.write_text("<p>시험</p>\n", encoding="utf-8")
    port = _free_port()
    try:
        with LiveConsole() as lc:
            env = _serve_env(home, port)
            env.update(WATCHDOG_OPS=lc.base, WATCHDOG_TOKEN="serve-show-token")
            r = subprocess.run(["bash", os.path.join(NEW, "serve"), str(page)], capture_output=True, text=True,
                               env=env, cwd=str(tmp_path), timeout=60)
        assert r.returncode == 0, r.stderr
        lines = r.stdout.splitlines()
        assert lines[-1].startswith("관제소: "), r.stdout
        assert re.fullmatch(rf"관제소: {re.escape(config.OPS_SVC_BASE.rstrip('/'))}/show/[0-9a-f]{{32}}/r\.html",
                            lines[-1]), lines[-1]
        assert lines[-3].startswith("READY diff-report ") and lines[-2].startswith("URL:  "), r.stdout
    finally:
        _kill_servers(home)


def test_serve_without_console_keeps_old_output(tmp_path):
    """콘솔에 못 닿으면 `관제소:` 줄만 빠지고 종료 코드·`URL:` 줄은 지금 그대로다."""
    home = tmp_path / "home"
    home.mkdir()
    page = tmp_path / "r.html"
    page.write_text("<p>시험</p>\n", encoding="utf-8")
    port = _free_port()
    env = _serve_env(home, port)
    env.update(WATCHDOG_OPS="https://127.0.0.1:1", WATCHDOG_TOKEN="x")
    try:
        r = subprocess.run(["bash", os.path.join(NEW, "serve"), str(page)], capture_output=True, text=True,
                           env=env, cwd=str(tmp_path), timeout=60)
        assert r.returncode == 0, r.stderr
        assert any(line.startswith("URL:") for line in r.stdout.splitlines()), r.stdout
        assert "관제소:" not in r.stdout
    finally:
        _kill_servers(home)
