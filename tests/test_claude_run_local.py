"""세션 발사의 로컬 길(`[claude] run_ssh = "local"`, 기본값) — 5단계 판 F 파일럿 실측.

팀 설치(`bin/install`)는 localhost ssh(sshd·키·known_hosts)도 `~/bin/` launcher 도 갖추지 않는다.
옛 기본값 `localhost` 로는 클린 머신의 세션 발사·조회가 「Host key verification failed」로 막혔다.
config 는 import 때 값을 받으므로 자식 프로세스에서 잰다.
"""
import base64
import json
import os
import shlex
import shutil
import subprocess
import sys

import pytest

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _env(tmp_path, site_text=None, **extra):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("WATCHDOG_CLAUDE_", "WATCHDOG_SITE"))}
    site = tmp_path / "site.toml"
    if site_text is not None:
        site.write_text(site_text, encoding="utf-8")
    env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(site), **extra)
    return env


def _values(tmp_path, site_text=None, **extra):
    code = ("import json, claude_run as cr\n"
            "argv, label = cr.build_argv('안녕 \"$(whoami)\"', 5, cwd='~/work')\n"
            "print(json.dumps({'ssh': cr.SSH, 'wrapper': cr.WRAPPER, 'argv': argv, 'label': label,\n"
            "                  'agents': cr.agents_argv()}))\n")
    p = subprocess.run([sys.executable, "-c", code], cwd=WD, env=_env(tmp_path, site_text, **extra),
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


real_scope = pytest.mark.real_systemd("로컬 발사의 접두를 진짜 scope 로 한 번 돌린다 — 명령은 tmp 의 가짜 wrapper 다")


def _runnable(argv, env):
    """systemd 사용자 인스턴스가 없는 자리(CI 컨테이너)는 scope 겹을 떼고 돌린다 — 재는 것은 그 뒤
    셸 겹의 join 의미다. scope 겹 자체는 아래 모양 단언과 파일럿 VM 실측이 잰다."""
    if argv[0] != "systemd-run":
        return argv          # 사용자 인스턴스가 없는 자리의 접두(이슈 #20089) — 이미 셸 겹부터다
    ok = subprocess.run(["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", "true"],
                        env=env, capture_output=True, timeout=30).returncode == 0 \
        if shutil.which("systemd-run") else False
    return argv if ok else argv[argv.index("--") + 1:]


def _with_user_systemd(tmp_path):
    """systemd 사용자 인스턴스가 있는 자리를 흉내 낸다 — PATH 의 `systemd-run` 과 매니저 개인 소켓 자리
    (`systemd_user_ok` 의 두 신호). 실제로 돌리지는 않으니 대역 내용은 상관없다."""
    stub = tmp_path / "sdbin"
    stub.mkdir()
    (stub / "systemd-run").write_text("#!/bin/sh\nexit 99\n", encoding="utf-8")
    (stub / "systemd-run").chmod(0o755)
    rt = tmp_path / "rt-yes"
    (rt / "systemd").mkdir(parents=True)
    (rt / "systemd" / "private").write_text("", encoding="utf-8")
    return {"PATH": f"{stub}:{os.environ.get('PATH', '')}", "XDG_RUNTIME_DIR": str(rt)}


def test_default_is_local_scoped_shell_and_cli_bin_wrapper(tmp_path):
    v = _values(tmp_path, None, **_with_user_systemd(tmp_path))
    assert "ssh" not in v["ssh"]
    # 호출 유닛의 cgroup 에서 떼어 낸다(콘솔 재시작에 세션이 같이 죽지 않게) — 그 다음이 셸 겹이다.
    assert v["ssh"][:4] == ["systemd-run", "--user", "--scope", "--quiet"]
    assert v["ssh"][v["ssh"].index("--") + 1:][:2] == ["bash", "-c"]
    wrapper = shlex.split(v["wrapper"])
    assert wrapper == [os.path.join(WD, "bin", "subexec-claude-run")]
    assert os.access(wrapper[0], os.X_OK), "로컬 기본 wrapper 는 CLI_BIN(기본 이 트리의 bin/) 사본이다"


def test_local_wrapper_follows_cli_bin(tmp_path):
    """배포 사본에 bin/ 이 없는 사이트도 맞는 자리 — `[paths] cli_bin` 을 따른다."""
    v = _values(tmp_path, '[paths]\ncli_bin = "~/cli"\n')
    assert shlex.split(v["wrapper"]) == [os.path.join(str(tmp_path), "cli", "subexec-claude-run")]


def test_ssh_target_keeps_home_bin_wrapper(tmp_path):
    """사용자 머신(site.toml 에 `run_ssh = "localhost"`)은 옛 길 그대로다."""
    v = _values(tmp_path, '[claude]\nrun_ssh = "localhost"\n')
    assert v["ssh"][0] == "ssh" and v["ssh"][-1] == "localhost"
    assert v["wrapper"] == "~/bin/subexec-claude-run"


def test_site_wrapper_overrides_default(tmp_path):
    v = _values(tmp_path, '[claude]\nwrapper = "/opt/x/run"\n')
    assert v["wrapper"] == "/opt/x/run"


@real_scope
def test_local_argv_runs_wrapper_with_ssh_semantics(tmp_path):
    """로컬 접두로 만든 argv 를 실제로 돌려, wrapper 가 ssh 때와 같은 인자를 받는지 잰다
    (`~` 는 HOME 으로 펴지고 b64 프롬프트는 깨지지 않는다)."""
    fake = tmp_path / "fake-wrapper"
    out = tmp_path / "got.json"
    fake.write_text("#!/usr/bin/env python3\nimport json, sys\n"
                    f"json.dump(sys.argv[1:], open({str(out)!r}, 'w'))\n", encoding="utf-8")
    fake.chmod(0o755)
    v = _values(tmp_path, None, WATCHDOG_CLAUDE_WRAPPER=str(fake))
    p = subprocess.run(_runnable(v["argv"], _env(tmp_path)), env=_env(tmp_path),
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    got = json.loads(out.read_text(encoding="utf-8"))
    assert got[0] == v["label"]
    assert base64.b64decode(got[1]).decode("utf-8") == '안녕 "$(whoami)"'
    assert got[2] == os.path.join(str(tmp_path), "work")
    assert got[3:] == ["-", "bg", "-", "-", "-", "-"]


@real_scope
def test_local_agents_query_runs_claude_bin(tmp_path):
    """콘솔의 세션 조회(`claude agents --json`)도 같은 접두로 돈다 — 파일럿에서 먼저 터진 자리."""
    fake = tmp_path / "fake-claude"
    fake.write_text("#!/bin/sh\necho \"$@\"\n", encoding="utf-8")
    fake.chmod(0o755)
    v = _values(tmp_path, None, WATCHDOG_CLAUDE_BIN=str(fake))
    p = subprocess.run(_runnable(v["agents"], _env(tmp_path)), env=_env(tmp_path),
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == "agents --json"


@real_scope
def test_local_ignores_profiles_and_puts_local_bin_on_path(tmp_path):
    """프로필은 읽지 않는다 — 출력이 조회 JSON 에 섞이거나(`bash -l` 첫 판) `exec` 가 명령을 rc=0 으로
    삼킨다(source 둘째 판). PATH 에는 `~/.local/bin` 이 앞에 선다(install 이 `watchdog` 을 까는 자리)."""
    for name in (".profile", ".bash_profile", ".bashrc"):
        (tmp_path / name).write_text('echo "Welcome"\nexec sh -c "exit 0"\n', encoding="utf-8")
    fake = tmp_path / "fake-claude"
    fake.write_text('#!/bin/sh\necho "$PATH" | cut -d: -f1\n', encoding="utf-8")
    fake.chmod(0o755)
    v = _values(tmp_path, None, WATCHDOG_CLAUDE_BIN=str(fake))
    p = subprocess.run(_runnable(v["agents"], _env(tmp_path)), env=_env(tmp_path),
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert p.stdout == os.path.join(str(tmp_path), ".local", "bin") + "\n"


def test_systemd_user_ok_needs_binary_and_manager_socket(tmp_path, monkeypatch):
    """판별(이슈 #20089) — `systemd-run` 이 PATH 에 있고 사용자 매니저 개인 소켓이 있어야 참이다."""
    import claude_run as cr
    rt = tmp_path / "rt"
    rt.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(rt))
    monkeypatch.setattr(cr.shutil, "which", lambda name: "/usr/bin/" + name)
    assert cr.systemd_user_ok() is False, "매니저 소켓이 없으면 사용자 인스턴스가 없다"
    (rt / "systemd").mkdir()
    (rt / "systemd" / "private").write_text("", encoding="utf-8")
    assert cr.systemd_user_ok() is True
    monkeypatch.setattr(cr.shutil, "which", lambda name: None)
    assert cr.systemd_user_ok() is False, "systemd-run 이 없으면 소켓이 있어도 못 쓴다"


def test_local_prefix_splits_on_user_systemd():
    """있는 자리는 scope 겹 + 셸 겹, 없는 자리는 셸 겹만 — 셸 겹(join 의미)은 둘이 같다."""
    import claude_run as cr
    yes, no = cr.local_prefix(True), cr.local_prefix(False)
    assert yes[:4] == ["systemd-run", "--user", "--scope", "--quiet"]
    assert no[:2] == ["bash", "-c"] and "systemd-run" not in no
    assert yes[yes.index("--") + 1:] == no


def test_no_user_systemd_launches_without_scope(tmp_path):
    """`--no-systemd` 설치(컨테이너·WSL)의 자리 — 사용자 매니저가 없으면 import 때 접두가 셸 겹부터고,
    그 접두로 조회가 실제로 돈다(옛 판은 `systemd-run` 없음으로 500, 이슈 #20089 발견 #2)."""
    fake = tmp_path / "fake-claude"
    fake.write_text("#!/bin/sh\necho \"$@\"\n", encoding="utf-8")
    fake.chmod(0o755)
    empty_rt = tmp_path / "rt-none"
    empty_rt.mkdir()
    v = _values(tmp_path, None, WATCHDOG_CLAUDE_BIN=str(fake), XDG_RUNTIME_DIR=str(empty_rt))
    assert v["ssh"][:2] == ["bash", "-c"] and "systemd-run" not in v["ssh"]
    p = subprocess.run(v["agents"], env=_env(tmp_path), capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == "agents --json"
