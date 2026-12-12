"""세션 쪽 플러그인 배포(이슈 #1107, 5단계 판 C) — `deploy-console` 의 `claude-plugin` 블록.

스크립트 전체는 돌리지 않는다(배포 사본을 건드리고 상주 콘솔을 재시작한다) — `# >>> claude-plugin` 과
`# <<< claude-plugin` 사이를 떼어 임시 `SRC`(커밋 둘 있는 git 저장소)·`DST`·`HOME` 에서 돌린다. 진짜
`claude` 대신 PATH 앞에 둔 가짜가 argv 를 로그에 적고, `plugin marketplace list --json`·`plugin list --json`
을 상태 파일에서 답한다(`marketplace add`·`plugin install`·`plugin update` 는 그 상태를 바꾼다).
"""
import datetime
import json
import os
import shutil
import subprocess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPLOY = os.path.join(HERE, "bin", "deploy-console")

FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, os, sys
state = os.environ["FAKE_STATE"]
args = sys.argv[1:]
with open(os.path.join(state, "argv.log"), "a") as f:
    f.write(" ".join(args) + "\n")
if os.isatty(0):
    with open(os.path.join(state, "tty.log"), "a") as f:
        f.write(" ".join(args) + "\n")
mk = os.path.join(state, "marketplaces.json")
pl = os.path.join(state, "plugins.json")
def load(p):
    return json.load(open(p)) if os.path.exists(p) else []
def save(p, v):
    json.dump(v, open(p, "w"))
def dst_version():
    p = os.path.join(os.environ["FAKE_DST"], "claude-plugin", ".claude-plugin", "plugin.json")
    return json.load(open(p))["version"]
if args[:3] == ["plugin", "marketplace", "list"]:
    print(json.dumps(load(mk)))
elif args[:2] == ["plugin", "list"]:
    print(json.dumps(load(pl)))
elif args[:3] == ["plugin", "marketplace", "add"]:
    save(mk, [{"name": "watchdog", "source": "directory", "path": args[3]}])
elif args[:3] == ["plugin", "marketplace", "update"]:
    pass
elif args[:2] in (["plugin", "install"], ["plugin", "update"]):
    save(pl, [{"id": "watchdog@watchdog", "scope": "user", "version": dst_version()}])
else:
    sys.exit(3)
'''


def _lines():
    with open(DEPLOY, encoding="utf-8") as f:
        return f.read().splitlines()


def _block():
    lines = _lines()
    begin = [i for i, s in enumerate(lines) if s.startswith("# >>> claude-plugin")]
    end = [i for i, s in enumerate(lines) if s.startswith("# <<< claude-plugin")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], \
        "claude-plugin 블록의 표식이 한 쌍이어야 테스트가 그 블록을 뗀다"
    return "\n".join(lines[begin[0] + 1:end[0]])


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"})


def _src(tmp_path, version="0.0.0-dev"):
    """임시 원본 — 진짜 `claude-plugin/`·`.claude-plugin/` 사본에 지워져야 할 tests/·__pycache__ 를 얹고 커밋 둘.
    매니페스트 version 은 `version` 으로 맞춘다 — 기본은 원본 트리의 개발 표식(이 파일이 `bin/publish` 가 버전을
    찍은 발행본에서 돌아도 사용자 머신 길을 잰다), 찍힌 값이면 발행본 클론(팀원 `bin/install`) 길이다."""
    src = tmp_path / "src"
    src.mkdir()
    shutil.copytree(os.path.join(HERE, "claude-plugin"), src / "claude-plugin",
                    ignore=shutil.ignore_patterns("__pycache__", "tests"))
    _set_ver(src, version)
    shutil.copytree(os.path.join(HERE, ".claude-plugin"), src / ".claude-plugin")
    (src / "claude-plugin" / "tests").mkdir()
    (src / "claude-plugin" / "tests" / "test_x.py").write_text("x = 1\n", encoding="utf-8")
    (src / "claude-plugin" / "lib" / "__pycache__").mkdir()
    (src / "claude-plugin" / "lib" / "__pycache__" / "y.pyc").write_bytes(b"\0")
    _git(src, "init", "-q")
    _git(src, "add", ".")
    _git(src, "commit", "-qm", "one")
    (src / "README").write_text("r\n", encoding="utf-8")
    _git(src, "add", "README")
    _git(src, "commit", "-qm", "two")
    return src


def _set_ver(src, version):
    p = src / "claude-plugin" / ".claude-plugin" / "plugin.json"
    d = json.loads(p.read_text("utf-8"))
    d["version"] = version
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _path_without_claude():
    keep = [d for d in os.environ.get("PATH", "").split(os.pathsep)
            if d and not os.access(os.path.join(d, "claude"), os.X_OK)]
    return os.pathsep.join(keep)


def _setup(tmp_path, fake=True, version="0.0.0-dev"):
    src = _src(tmp_path, version)
    dst = tmp_path / "dst"
    dst.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    path = _path_without_claude()
    if fake:
        fbin = tmp_path / "fakebin"
        fbin.mkdir()
        (fbin / "claude").write_text(FAKE_CLAUDE, encoding="utf-8")
        (fbin / "claude").chmod(0o755)
        path = str(fbin) + os.pathsep + path
    return src, dst, home, state, path


def _run(src, dst, home, state, path, stdin=None):
    script = "set -euo pipefail\n" + _block() + "\n"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "OPS_SVC_"))}
    env.update(SRC=str(src), DST=str(dst), HOME=str(home), PATH=path,
               FAKE_STATE=str(state), FAKE_DST=str(dst))
    return subprocess.run(["bash", "-c", script], cwd=str(src), env=env, stdin=stdin,
                          capture_output=True, text=True, timeout=120)


def _calls(state):
    p = state / "argv.log"
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


def _mutating(calls):
    return [c for c in calls if not c.endswith("--json")]


def _ver(dst):
    return json.loads((dst / "claude-plugin" / ".claude-plugin" / "plugin.json").read_text("utf-8"))["version"]


def test_block_position():
    lines = _lines()
    first = lambda pred: next(i for i, s in enumerate(lines) if pred(s))  # noqa: E731
    begin = first(lambda s: s.startswith("# >>> claude-plugin"))
    end = first(lambda s: s.startswith("# <<< claude-plugin"))
    assert first(lambda s: s.startswith("# <<< watchdog-link")) < begin < end < first(lambda s: s == "changed=0")


def test_first_run_installs_then_idle_then_update(tmp_path):
    src, dst, home, state, path = _setup(tmp_path)
    want = f"0.{datetime.date.today():%Y%m%d}.2"
    src_json = src / "claude-plugin" / ".claude-plugin" / "plugin.json"

    r = _run(src, dst, home, state, path)                  # 첫 배포 — 복사·버전 찍기·등록·설치
    assert r.returncode == 0, r.stderr
    assert (dst / "claude-plugin" / "skills" / "session-report" / "SKILL.md").is_file()
    assert (dst / "claude-plugin" / "hooks" / "hooks.json").is_file()
    assert not (dst / "claude-plugin" / "tests").exists()
    assert not list(dst.joinpath("claude-plugin").rglob("__pycache__"))
    assert (dst / ".claude-plugin" / "marketplace.json").read_bytes() == \
        (src / ".claude-plugin" / "marketplace.json").read_bytes()
    assert _ver(dst) == want
    assert json.loads(src_json.read_text("utf-8"))["version"] == "0.0.0-dev", "원본의 plugin.json 은 그대로다"
    assert _mutating(_calls(state)) == [f"plugin marketplace add {dst}",
                                        "plugin install watchdog@watchdog --scope user"]
    assert f"버전 {want}" in r.stdout and "깔았다" in r.stdout
    assert not list(dst.glob("claude-plugin.*")), "옆자리 잔재가 남았다"

    (state / "argv.log").unlink()                          # 두 번째 — 바뀐 것 없으면 아무것도 안 한다
    before = sorted(p.stat().st_mtime_ns for p in dst.rglob("*"))
    r = _run(src, dst, home, state, path)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), (r.stdout, r.stderr)
    assert _mutating(_calls(state)) == []
    assert sorted(p.stat().st_mtime_ns for p in dst.rglob("*")) == before
    assert _ver(dst) == want

    skill = src / "claude-plugin" / "skills" / "session-report" / "SKILL.md"   # 내용 변경 → 새 버전·갱신
    skill.write_text(skill.read_text(encoding="utf-8") + "\n추가 줄\n", encoding="utf-8")
    _git(src, "commit", "-qam", "three")
    (state / "argv.log").unlink()
    r = _run(src, dst, home, state, path)
    assert r.returncode == 0, r.stderr
    new = f"0.{datetime.date.today():%Y%m%d}.3"
    assert _ver(dst) == new
    assert "추가 줄" in (dst / "claude-plugin" / "skills" / "session-report" / "SKILL.md").read_text("utf-8")
    assert _mutating(_calls(state)) == ["plugin marketplace update watchdog",
                                        "plugin update watchdog@watchdog --scope user"]
    assert f"{want} → {new}" in r.stdout


def test_runtime_pycache_in_placed_tree_is_not_a_change(tmp_path):
    """놓인 트리에 실행 중 생긴 lib/__pycache__ 는 바뀐 것이 아니다(이슈 #1984) — 경고도 「갱신」도 없다."""
    src, dst, home, state, path = _setup(tmp_path)
    r = _run(src, dst, home, state, path)
    assert r.returncode == 0, r.stderr
    want = _ver(dst)
    cache = dst / "claude-plugin" / "lib" / "__pycache__"
    cache.mkdir()
    (cache / "x.pyc").write_bytes(b"\0")                  # 세션이 배포본 lib 을 import 한 흔적
    (state / "argv.log").unlink()
    r = _run(src, dst, home, state, path)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), (r.stdout, r.stderr)
    assert _mutating(_calls(state)) == []
    assert _ver(dst) == want
    assert (cache / "x.pyc").is_file(), "같다고 봤으면 놓인 트리를 갈아 끼우지 않는다"


def test_published_source_version_is_used_as_is(tmp_path):
    """원본 버전이 개발 표식이 아니면(발행본 클론 — 팀원 `bin/install`) `bin/publish` 가 찍은 그 버전을 그대로 쓴다.
    클론 커밋 수로 다시 찍지 않는다. 내용이 같아도 버전이 바뀌면 놓고 갱신하고, 내용이 바뀌었는데 버전이 같으면
    주의를 찍는다(판 E #1109 리뷰)."""
    pub = "0.20261001.4242"
    src, dst, home, state, path = _setup(tmp_path, version=pub)
    r = _run(src, dst, home, state, path)
    assert r.returncode == 0, r.stderr
    assert _ver(dst) == pub and f"버전 {pub}" in r.stdout
    assert _mutating(_calls(state)) == [f"plugin marketplace add {dst}",
                                        "plugin install watchdog@watchdog --scope user"]

    (state / "argv.log").unlink()                          # 그대로면 아무것도 안 한다
    r = _run(src, dst, home, state, path)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), (r.stdout, r.stderr)

    newer = "0.20261002.4250"                              # 내용 그대로·버전만 바뀜 → 놓고 갱신
    _set_ver(src, newer)
    (state / "argv.log").unlink(missing_ok=True)
    r = _run(src, dst, home, state, path)
    assert r.returncode == 0, r.stderr
    assert _ver(dst) == newer and f"{pub} → {newer}" in r.stdout
    assert _mutating(_calls(state)) == ["plugin marketplace update watchdog",
                                        "plugin update watchdog@watchdog --scope user"]

    skill = src / "claude-plugin" / "skills" / "session-report" / "SKILL.md"   # 내용 바뀜·버전 같음 → 주의
    skill.write_text(skill.read_text(encoding="utf-8") + "\n추가 줄\n", encoding="utf-8")
    r = _run(src, dst, home, state, path)
    assert r.returncode == 0, r.stderr
    assert _ver(dst) == newer and "버전(" + newer + ")이 앞 배포와 같다" in r.stderr


def test_installed_version_behind_catches_up_without_copy(tmp_path):
    """내용은 그대로인데 설치본 버전이 배포 사본과 다르면(앞 배포의 등록이 실패) 등록만 따라잡는다."""
    src, dst, home, state, path = _setup(tmp_path)
    r = _run(src, dst, home, state, path)
    assert r.returncode == 0, r.stderr
    stamp = _ver(dst)
    (state / "plugins.json").write_text(
        json.dumps([{"id": "watchdog@watchdog", "scope": "user", "version": "0.20260101.1"}]), "utf-8")
    (state / "argv.log").unlink()
    r = _run(src, dst, home, state, path)
    assert r.returncode == 0, r.stderr
    assert _ver(dst) == stamp, "내용이 안 바뀌었으니 버전을 다시 찍지 않는다"
    assert "갱신: claude-plugin/" not in r.stdout
    assert _mutating(_calls(state)) == ["plugin marketplace update watchdog",
                                        "plugin update watchdog@watchdog --scope user"]
    assert f"0.20260101.1 → {stamp}" in r.stdout


def test_every_claude_call_goes_through_bounded_helper():
    """매달린 claude 가 배포를 붙잡지 않게 호출마다 시한과 강제 종료(`timeout -k`)가 붙고, 표준입력은
    `/dev/null` 이다 — 그 둘을 한 헬퍼에 모아 호출이 헬퍼만 거치는지 잰다."""
    block = _block()
    helper = [s for s in block.splitlines() if s.strip().startswith("_claude()")]
    assert len(helper) == 1, helper
    assert 'setsid -w timeout -k ' in helper[0] and '"$claude_bin" "$@" </dev/null' in helper[0], helper
    calls = [s for s in block.splitlines() if "_claude plugin" in s]
    assert len(calls) == 6, calls
    assert not [s for s in block.splitlines() if '"$claude_bin" plugin' in s], "헬퍼 밖 직접 호출이 남았다"


def test_claude_never_sees_the_terminal(tmp_path):
    """install 을 터미널에서 돌리면 `timeout` 이 claude 를 백그라운드 프로세스 그룹에 두어, claude 가
    터미널 stdin 을 건드리는 순간 SIGTTIN 으로 멈추고 시한이 지나도 안 죽는다(#1123 VM 실측). 그래서
    어떤 호출도 터미널 stdin 을 물려받지 않는다. pty 를 stdin 으로만 물리고 제어 터미널로 붙이지는 않으므로
    SIGTTIN 재현이 아니라 `isatty(0)` 대리 측정이다."""
    import pty
    src, dst, home, state, path = _setup(tmp_path)
    master, slave = pty.openpty()
    try:
        r = _run(src, dst, home, state, path, stdin=slave)
    finally:
        os.close(slave)
        os.close(master)
    assert r.returncode == 0, r.stderr
    assert len(_calls(state)) >= 3, "가짜 claude 가 불리지 않았다"
    assert not (state / "tty.log").exists(), (state / "tty.log").read_text("utf-8")


def test_marketplace_elsewhere_warns_and_leaves_it(tmp_path):
    src, dst, home, state, path = _setup(tmp_path)
    (state / "marketplaces.json").write_text(
        json.dumps([{"name": "watchdog", "source": "directory", "path": str(tmp_path / "other")}]), "utf-8")
    r = _run(src, dst, home, state, path)
    assert r.returncode == 0, r.stderr
    assert "다른 자리" in r.stderr
    assert _mutating(_calls(state)) == []
    assert (dst / "claude-plugin" / ".claude-plugin" / "plugin.json").is_file(), "복사는 한다"


def test_no_claude_warns_and_exits_zero(tmp_path):
    src, dst, home, state, path = _setup(tmp_path, fake=False)
    r = _run(src, dst, home, state, path)
    assert r.returncode == 0, r.stderr
    assert "claude 명령이 없다" in r.stderr
    assert (dst / "claude-plugin" / ".claude-plugin" / "plugin.json").is_file()
    assert _calls(state) == []


def test_home_local_bin_claude_is_used_when_not_on_path(tmp_path):
    src, dst, home, state, path = _setup(tmp_path, fake=False)
    lb = home / ".local" / "bin"
    lb.mkdir(parents=True)
    (lb / "claude").write_text(FAKE_CLAUDE, encoding="utf-8")
    (lb / "claude").chmod(0o755)
    r = _run(src, dst, home, state, path)
    assert r.returncode == 0, r.stderr
    assert _mutating(_calls(state)) == [f"plugin marketplace add {dst}",
                                        "plugin install watchdog@watchdog --scope user"]


def test_named_instance_copies_but_skips_register(tmp_path):
    """이름 있는 벌(이슈 #20204 판 2)은 배포 사본에 플러그인을 놓되 계정의 마켓·설치는 기본 벌 몫이라 건드리지 않는다."""
    src, dst, home, state, path = _setup(tmp_path)
    script = "set -euo pipefail\n" + _block() + "\n"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "OPS_SVC_"))}
    env.update(SRC=str(src), DST=str(dst), HOME=str(home), PATH=path, FAKE_STATE=str(state), FAKE_DST=str(dst),
               WD_INST="pub")
    r = subprocess.run(["bash", "-c", script], cwd=str(src), env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert (dst / "claude-plugin" / "skills" / "session-report" / "SKILL.md").is_file()
    assert (dst / ".claude-plugin" / "marketplace.json").is_file()
    calls = _calls(state)
    assert not [c for c in calls if c.startswith(("plugin marketplace", "plugin install", "plugin update"))], calls
    assert "건너뜀: 세션 쪽 플러그인 등록" in r.stdout and "pub" in r.stdout
