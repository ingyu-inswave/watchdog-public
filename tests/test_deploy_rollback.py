"""bin/deploy-console 의 되돌리기(이슈 #20121) — 새 콘솔이 안 뜨면 직전 배포를 제자리에 놓고 5 로 끝나는가.

두 층이다. 앞쪽은 `rollback` 블록을 떼어 임시 자리에서 돌린다(끊긴 자리, 신호, 위험한 경로). 뒤쪽은 `test_deploy_console` 의 샌드박스(임시
HOME, 트리 사본)에서 확인 자리마다 끝까지 돌린다. 어느 쪽이든 `PATH` 맨 앞에 가짜 `systemctl`·`curl` 이 있고, 사용자 버스 주소를 없는
자리로 바꿔 진짜 사용자 systemd 에 닿지 않는다. 가짜 콘솔은 **마지막 재시작 때 배포 자리에 있던 console.py** 로 답을 가른다 — 그래서
되돌린 뒤의 답이 저절로 옛 콘솔의 답이 된다.
"""
import os
import shutil
import signal
import subprocess
import time

import pytest

from test_deploy_console import FAKE_CURL, _git_box, wd_template  # noqa: F401 — 픽스처 재사용

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(HERE, "bin", "deploy-console"), encoding="utf-8") as _f:
    SRC_TEXT = _f.read()

NO_BUS = {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/bus", "XDG_RUNTIME_DIR": "/nonexistent"}


def _block(name):
    lines = SRC_TEXT.splitlines()
    begin = [i for i, s in enumerate(lines) if s.startswith(f"# >>> {name}")]
    end = [i for i, s in enumerate(lines) if s.startswith(f"# <<< {name}")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], \
        f"{name} 블록의 표식이 한 쌍이어야 테스트가 그 블록을 뗀다"
    return "\n".join(lines[begin[0] + 1:end[0]])


def _tree(root):
    """자리 아래 파일 → 내용. `__pycache__` 는 뺀다(되돌릴 사본에 담지 않는다)."""
    out = {}
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d != "__pycache__"]
        for f in fns:
            p = os.path.join(dp, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = fh.read()
    return out


# ── 블록만 떼어 ─────────────────────────────────────────────────────────────────────

# console.py 에 DOWN 이 들어 있으면 답이 없다. HANG 이면 `--max-time` 만큼 붙들고 나서 답이 없다.
BENCH_SYSTEMCTL = '''#!/bin/sh
echo "systemctl $*" >> "$FAKE_DIR/calls"
case "$*" in
  *restart*) cp "$FAKE_DST/console.py" "$FAKE_DIR/running" 2>/dev/null
             [ ! -e "$FAKE_DIR/term-on-restart" ] || kill -TERM "$PPID"
             [ ! -e "$FAKE_DIR/restart-fails" ] || exit 1 ;;
esac
exit 0
'''
BENCH_CURL = '''#!/bin/bash
echo "curl ${*: -1}" >> "$FAKE_DIR/calls"
max=0; prev=""
for a in "$@"; do [ "$prev" != --max-time ] || max="$a"; prev="$a"; done
if grep -q HANG "$FAKE_DIR/running"; then sleep "$max"; printf 000; exit 28; fi
if grep -q DOWN "$FAKE_DIR/running"; then printf 000; exit 7; fi
printf 200
'''


class Bench:
    def __init__(self, tmp_path):
        self.home = tmp_path / "home"
        self.dst = self.home / "deploy"
        self.personal = self.home / "deploy-personal"
        self.mark = self.dst / "PENDING"
        self.fake = tmp_path / "fake"
        self.home.mkdir()
        self.fake.mkdir()
        for name, body in (("systemctl", BENCH_SYSTEMCTL), ("curl", BENCH_CURL)):
            (self.fake / name).write_text(body)
            (self.fake / name).chmod(0o755)

    def put(self, where, body, mark=None):
        """배포 자리 한 벌을 놓는다 — `where` 는 자리(또는 `.prev`), `body` 는 console.py 내용."""
        where.mkdir(exist_ok=True)
        (where / "sub").mkdir(exist_ok=True)
        (where / "console.py").write_text(body)
        (where / "sub" / "x").write_text(body)
        (where / "__pycache__").mkdir(exist_ok=True)
        (where / "__pycache__" / "x.pyc").write_text("x")
        if mark is not None:
            (where / "PENDING").write_text(mark)

    def run(self, body, *, env=None, pre="", **kw):
        script = ("set -euo pipefail\n" + pre
                  + 'DST="${T_DST-$HOME/deploy}"; PERSONAL_DST="${T_PDST-$HOME/deploy-personal}"; PERSONAL_SRC=/some/src\n'
                  + 'SERVICES=(console.service); base=https://gate.test:1\n'
                  + 'rb_mark="$DST/PENDING"; tmp_body="$HOME/body"; : > "$tmp_body"\n'
                  + _block("rollback") + "\n" + body + "\n")
        e = {**os.environ, **NO_BUS, "HOME": str(self.home), "PATH": f"{self.fake}:{os.environ['PATH']}",
             "FAKE_DIR": str(self.fake), "FAKE_DST": str(self.dst), "DEPLOY_UP_SEC": "3", **(env or {})}
        kw.setdefault("stderr", subprocess.PIPE)
        return subprocess.run(["bash", "-c", script], env=e, stdout=subprocess.PIPE, text=True, timeout=60,
                              cwd=str(self.home), **kw)

    def calls(self):
        p = self.fake / "calls"
        return p.read_text().splitlines() if p.exists() else []


# 배포가 하는 일의 줄임 — 표식을 놓고, 사본을 뜨고, 개인 쪽과 배포 자리를 새것으로 바꾼다
DEPLOY = ': >> "$rb_mark"; rb_keep || exit 1; rb_stage="파일 옮기기"; rb_arm || exit 1\n' \
         'mkdir -p "$PERSONAL_DST" "$DST"; echo "${NEW:-new}" > "$PERSONAL_DST/console.py"; echo "${NEW:-new}" > "$DST/console.py"\n'
LAST = "되돌림: {} — 직전 배포로 돌려놓았다"


@pytest.fixture
def bench(tmp_path):
    b = Bench(tmp_path)
    b.put(b.dst, "old")
    b.put(b.personal, "old")
    return b


def _is_old(b):
    for d in (b.dst, b.personal):
        assert (d / "console.py").read_text() == "old" and (d / "sub" / "x").read_text() == "old"
    assert b.mark.read_text() == ""          # 표식은 남되 비어 있다 — 성한 자리다


def test_failure_while_copying_rolls_back(bench):
    """`set -e` 로 조용히 끝나는 길도, 함수 안의 `exit 1` 도 되돌린다."""
    for n, bad in enumerate(("false", "f() { exit 1; }; f", 'cp /nonexistent "$DST/"')):
        r = bench.run(DEPLOY + bad + "\necho NOT-REACHED")
        assert r.returncode == 5 and "NOT-REACHED" not in r.stdout, r.stderr
        assert r.stderr.splitlines()[-1] == LAST.format("파일 옮기기")
        _is_old(bench)
        assert (bench.home / "deploy.bad" / "console.py").read_text() == "new\n"
        assert (bench.home / "deploy-personal.bad" / "console.py").read_text() == "new\n"
        assert not (bench.home / "deploy.prev").exists() and not (bench.home / "body").exists()
        assert sum("restart" in c for c in bench.calls()) == n + 1


def test_rolled_back_but_old_console_is_down_too(bench):
    bench.put(bench.dst, "old DOWN")
    r = bench.run(DEPLOY + "exit 1", env={"DEPLOY_UP_SEC": "2"})
    assert r.returncode == 1 and "되돌렸는데도 /infra 가 000" in r.stderr.splitlines()[-1], r.stderr
    assert "직전 배포로 돌려놓았다" not in r.stderr
    assert (bench.dst / "console.py").read_text() == "old DOWN"


def test_rolled_back_but_restart_fails(bench):
    """재시작이 지면 답하는 것이 아직 새 콘솔일 수 있다 — 200 이어도 되돌림으로 세지 않는다."""
    (bench.fake / "restart-fails").write_text("")
    r = bench.run(DEPLOY + "exit 1")
    assert r.returncode == 1 and "재시작이 실패했다" in r.stderr.splitlines()[-1], r.stderr


def test_first_install_has_nothing_to_roll_back(tmp_path):
    b = Bench(tmp_path)
    b.dst.mkdir()
    r = b.run(DEPLOY + "exit 1")
    assert r.returncode == 1 and r.stderr == "" and b.calls() == []
    assert sorted(p.name for p in b.home.iterdir()) == ["deploy", "deploy-personal"]
    # 진 첫 설치를 다시 쳐도 그 자리는 되돌릴 자리가 아니다 — 한 번도 뜬 적이 없다
    r = b.run(DEPLOY + "exit 1")
    assert r.returncode == 1 and "되돌리지 못한다" in r.stderr and b.calls() == []
    assert not (b.home / "deploy.prev").exists()


def test_personal_dir_that_did_not_exist_goes_away(bench):
    shutil.rmtree(bench.personal)
    bench.put(bench.home / "deploy-personal.prev", "ancient")      # 더 옛 배포가 남긴 사본이 되살아나지 않는다
    r = bench.run(DEPLOY + "exit 1")
    assert r.returncode == 5, r.stderr
    assert not bench.personal.exists() and (bench.home / "deploy-personal.bad").is_dir()
    assert (bench.dst / "console.py").read_text() == "old"


def test_leftover_prev_and_bad_are_replaced(bench):
    for n in ("deploy.prev", "deploy.bad", "deploy.prev.new", "deploy-personal.prev", "deploy-personal.bad"):
        bench.put(bench.home / n, "ancient")
        (bench.home / n / "only-ancient").write_text("")
    r = bench.run(DEPLOY + "rb_disarm")
    assert r.returncode == 0 and r.stderr == "", r.stderr
    for n in ("deploy", "deploy-personal"):
        prev = bench.home / f"{n}.prev"
        assert (prev / "console.py").read_text() == "old" and not (prev / "only-ancient").exists()
        assert not (prev / "__pycache__").exists()
        assert not (bench.home / f"{n}.bad").exists() and not (bench.home / f"{n}.prev.new").exists()
        assert (bench.home / n / "console.py").read_text() == "new\n"
    assert bench.calls() == []


def test_copy_failure_leaves_everything(bench):
    """사본을 못 뜨면 아무것도 옮기지 않는다 — 앞 배포의 `.prev` 도 그대로다."""
    bench.put(bench.home / "deploy.prev", "ancient")
    (bench.dst / "locked").write_text("x")
    (bench.dst / "locked").chmod(0)
    r = bench.run(DEPLOY)
    (bench.dst / "locked").chmod(0o600)
    assert r.returncode == 1 and "되돌릴 사본을 못 떴다" in r.stderr, r.stderr
    _is_old(bench)
    assert (bench.home / "deploy.prev" / "console.py").read_text() == "ancient"
    assert not (bench.home / "deploy.prev.new").exists() and not (bench.home / "deploy-personal.prev.new").exists()
    assert bench.calls() == []


# ── 강제 종료(SIGKILL)로 끊긴 자리에서 다음 배포 ──────────────────────────────────────

def _next_deploy_still_has_old(b):
    """끊긴 뒤의 다음 배포도 져서 되돌린다 — 마지막으로 성했던 배포가 돌아온다."""
    r = b.run(DEPLOY + "exit 1", env={"NEW": "newer"})
    assert r.returncode == 5, r.stderr
    _is_old(b)
    # 되돌린 자리는 성한 자리다 — 그다음 배포가 다시 사본을 뜨고 지나간다
    r = b.run(DEPLOY + "rb_disarm")
    assert r.returncode == 0 and r.stderr == "", r.stderr
    assert (b.home / "deploy.prev" / "console.py").read_text() == "old"


def test_killed_while_copying_keeps_the_good_copy(bench):
    r = bench.run(DEPLOY + "kill -9 $$")
    assert r.returncode == -signal.SIGKILL
    assert (bench.dst / "console.py").read_text() == "new\n" and bench.mark.read_text() != ""
    r = bench.run(': >> "$rb_mark"; rb_keep; kill -9 $$')      # 사본을 다루다 또 끊긴다
    assert "앞 배포가 도중에 끊겨" in r.stderr
    assert (bench.home / "deploy.prev" / "console.py").read_text() == "old"
    _next_deploy_still_has_old(bench)


def test_killed_while_taking_the_copy(bench):
    """`.prev` 라는 이름에는 다 된 사본만 놓인다 — 뜨다 끊긴 것은 다음 배포가 버린다."""
    bench.put(bench.home / "deploy.prev", "ancient")
    r = bench.run('_rb_copy() { mkdir "$2"; echo half > "$2/console.py"; kill -9 $$; }\n' + DEPLOY)
    assert r.returncode == -signal.SIGKILL
    assert (bench.home / "deploy.prev" / "console.py").read_text() == "ancient"
    _next_deploy_still_has_old(bench)


def test_killed_between_the_two_restores(bench):
    """개인 쪽만 되돌리고 끊겼다 — 배포 자리의 `.prev` 는 지키고, 이미 성한 개인 쪽은 다시 뜬다."""
    cut = ('eval "real_swap() $(declare -f _rb_swap | tail -n +2)"\n'
           '_rb_swap() { real_swap "$1"; kill -9 $$; }\n')
    r = bench.run(cut + DEPLOY + "exit 1")
    assert r.returncode == -signal.SIGKILL
    assert (bench.personal / "console.py").read_text() == "old" and (bench.dst / "console.py").read_text() == "new\n"
    _next_deploy_still_has_old(bench)


def test_killed_between_the_two_renames(bench):
    """배포 자리를 비키고 `.prev` 를 놓기 전에 끊겼다 — 다음 배포는 빈 자리를 첫 설치로 보지 않는다."""
    bench.put(bench.home / "deploy.prev", "old", mark="")
    bench.dst.rename(bench.home / "deploy.bad")
    bench.dst.mkdir()           # 다음 배포의 `mkdir -p "$DST"`
    _next_deploy_still_has_old(bench)


def test_restore_failure_puts_the_tree_back(bench):
    """`.prev` 를 못 놓으면 비킨 것을 도로 놓는다 — 배포 자리가 빈 채로 남지 않는다."""
    (bench.fake / "wrap.py").write_text(
        "import os, sys\ncode, real = sys.argv.pop(1), os.rename\n"
        "def rename(a, b):\n    if a.endswith('deploy.prev'):\n        raise OSError('안 된다')\n    real(a, b)\n"
        "os.rename = rename\nexec(code)\n", encoding="utf-8")
    r = bench.run(DEPLOY + 'python3() { command python3 "$FAKE_DIR/wrap.py" "${@:3}"; }\nexit 1')     # `-I -c` 를 떼고 코드부터
    assert r.returncode == 1 and "되돌리지 못했다" in r.stderr and "안 된다" in r.stderr, r.stderr
    assert (bench.dst / "console.py").read_text() == "new\n" and bench.mark.read_text() != ""
    assert (bench.home / "deploy.prev" / "console.py").read_text() == "old" and bench.calls() == []
    _next_deploy_still_has_old(bench)


# ── 신호와 시한 ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("sig", ["INT", "TERM", "HUP"])
def test_signal_rolls_back_and_is_ignored_meanwhile(bench, sig):
    (bench.fake / "term-on-restart").write_text("")      # 되돌리는 도중(재시작)에 TERM 이 또 온다
    r = bench.run(DEPLOY + f"kill -{sig} $$\necho NOT-REACHED")
    assert r.returncode == 5 and "NOT-REACHED" not in r.stdout, r.stderr
    assert r.stderr.splitlines()[-1] == LAST.format(f"파일 옮기기(신호 {sig})")
    _is_old(bench)


def test_signal_after_disarm_does_not_roll_back(bench):
    r = bench.run(DEPLOY + "rb_disarm; kill -TERM $$")
    assert r.returncode == -signal.SIGTERM and bench.calls() == []
    assert (bench.dst / "console.py").read_text() == "new\n"


def test_closed_output_does_not_stop_the_rollback(bench):
    """배포를 친 워커가 먼저 죽으면 쓸 곳이 없다 — 그래도 자리는 돌아온다."""
    rd, wr = os.pipe()
    os.close(rd)
    try:
        r = bench.run(DEPLOY + "exit 1", stderr=wr)
    finally:
        os.close(wr)
    assert r.returncode == 5
    _is_old(bench)


def test_console_that_accepts_but_never_answers(bench):
    """연결만 받고 답이 없는 콘솔 — 횟수(60회)가 아니라 시한이 끊고 되돌린다."""
    body = DEPLOY + 'systemctl --user restart "${SERVICES[@]}"\nrb_stage="/infra/check"\n' + _block("reach-gate") + "\necho NOT-REACHED"
    t0 = time.monotonic()
    r = bench.run(body, env={"NEW": "HANG", "DEPLOY_UP_SEC": "3"})
    took = time.monotonic() - t0
    assert r.returncode == 5 and "NOT-REACHED" not in r.stdout, r.stderr
    assert "실패: /infra/check 가 000" in r.stderr and r.stderr.splitlines()[-1] == LAST.format("/infra/check")
    assert took < 9, took           # 시한 3초 + 되돌리기. 시한 없이 한 번 물으면 10초다
    _is_old(bench)


# ── 위험한 자리 ─────────────────────────────────────────────────────────────────────

SPY = 'for c in rm mv cp python3 systemctl; do eval "$c() { echo \\"$c \\$*\\" >> \\"$FAKE_DIR/calls\\"; }"; done\n'


@pytest.mark.parametrize("dst", ["", "/", "//", "deploy", "<HOME>", "<HOME>/", "<HOME>/..", "<HOME>/x/../.."])
def test_unsafe_place_is_refused_before_touching(bench, dst):
    dst = dst.replace("<HOME>", str(bench.home))
    r = bench.run('rb_mark="$HOME/mark"; ' + SPY + "rb_keep || { trap - EXIT; exit 7; }", env={"T_DST": dst})
    assert r.returncode == 7 and "아무것도 옮기지 않았다" in r.stderr, r.stderr
    assert bench.calls() == []
    # 되돌리는 쪽도 저 혼자 거른다 — 사이에서 변수가 비어도 움직이지 않는다
    r = bench.run(SPY + 'rb_trees=("$DST"); rb_armed=1; exit 1', env={"T_DST": dst})
    assert r.returncode == 1 and "되돌리지 못했다" in r.stderr, r.stderr
    assert [c for c in bench.calls() if not c.startswith("rm -f -- ")] == []       # 임시 파일 하나만 지운다


@pytest.mark.parametrize("path", ["", "/", ".prev", "x.prev", "/.prev", "/.bad", "//.bad", "<HOME>", "<HOME>/.prev", "<HOME>/deploy"])
def test_rm_touches_only_its_own_names(bench, path):
    r = bench.run(SPY + '_rb_rm "$P" || { trap - EXIT; exit 7; }', env={"P": path.replace("<HOME>", str(bench.home))})
    assert r.returncode == 7 and "거절" in r.stderr and bench.calls() == []


# ── 샌드박스에서 끝까지 ───────────────────────────────────────────────────────────────

BASE = "https://192.0.2.8:8097"
SHA_OLD, SHA_NEW = "a" * 40, "b" * 40
BROKEN = "\n# BROKEN\n"
BOX_SYSTEMCTL = '''#!/bin/sh
echo "systemctl $*" >> "$FAKE_LOG"
run="$(dirname "$FAKE_LOG")/running"
case "$*" in
  *NeedDaemonReload*) echo no ;;
  *restart*) cp "$HOME/deploy/console.py" "$run" ;;
  *is-active*) ! { [ -e "$run.inactive" ] && grep -q '# BROKEN' "$run"; } || exit 3 ;;
esac
exit 0
'''
_LOAD = 'rules = json.load(open(os.environ["FAKE_RULES"]))\n'
assert _LOAD in FAKE_CURL
BOX_CURL = FAKE_CURL.replace(_LOAD, _LOAD + '''broken = rules.pop("broken", {})
with open(os.path.join(os.path.dirname(os.environ["FAKE_LOG"]), "running")) as f:
    if "# BROKEN" in f.read():
        rules.update(broken)
''')


@pytest.fixture(scope="module")
def deployed(tmp_path_factory, wd_template, tls_pki):  # noqa: F811
    """한 번 초록으로 배포된 샌드박스. 시험마다 `box` 가 이 상태로 되감는다."""
    box = _git_box(tmp_path_factory.mktemp("rollback"), wd_template, tls_pki)
    for name, body in (("systemctl", BOX_SYSTEMCTL), ("curl", BOX_CURL)):
        (box.fake / name).write_text(body)
    (box.personal / "marker.txt").write_text("old\n", encoding="utf-8")
    r = box.run("--published-sha", SHA_OLD, rules=box.rules(BASE), env_extra=NO_BUS)
    assert r.returncode == 0, r.stderr
    assert sorted(p.name for p in box.home.glob("deploy*")) == ["deploy", "deploy-personal"]     # 첫 설치는 사본이 없다
    box.shell_css = next(c.split(" ", 1)[1] for c in box.calls() if "/assets/shell." in c and c.endswith(".css"))
    shutil.copytree(box.home, box.root / "home.saved", symlinks=True)
    box.saved_src = (box.wd / "console.py").read_text(encoding="utf-8")
    return box


@pytest.fixture
def box(deployed):
    """직전 배포가 성한 샌드박스 + 새 원본(콘솔이 바뀌고 개인 쪽 파일 하나가 바뀌었다)."""
    b = deployed
    shutil.rmtree(b.home)
    shutil.copytree(b.root / "home.saved", b.home, symlinks=True)
    (b.root / "running.inactive").unlink(missing_ok=True)
    b.log.write_text("")
    (b.wd / "console.py").write_text(b.saved_src + BROKEN, encoding="utf-8")
    (b.personal / "marker.txt").write_text("new\n", encoding="utf-8")
    b.old = _tree(b.dst)
    yield b
    for p in b.personal.glob("locked"):
        p.unlink()


def _go(box, broken=None, *, env=None, **rules):
    r = box.rules(BASE)
    r.update(rules)
    r["broken"] = {u if "://" in u else BASE + u: v for u, v in (broken or {}).items()}
    # 확인 시한은 셸 자산까지 앞 단계 시간이 다 쌓인다 — 한가할 때 10초가 걸려 15초는 부하에 넘겼다(이슈 #20194).
    # 시한 만료를 재는 시험은 자기 값을 env 로 준다.
    return box.run("--published-sha", SHA_NEW, rules=r, env_extra={**NO_BUS, "DEPLOY_UP_SEC": "120", **(env or {})})


def _assert_rolled_back(box, r, stage):
    assert r.returncode == 5, r.stdout + r.stderr
    assert r.stderr.splitlines()[-1] == LAST.format(stage)
    now = _tree(box.dst)
    assert now.pop("DEPLOYED_FROM.pending") == b""          # 표식은 되돌린 자리 안에 남는다
    assert now == box.old                                   # DEPLOYED_FROM·PUBLISHED_SHA 까지 직전 배포의 것
    assert now["PUBLISHED_SHA"].decode().strip() == SHA_OLD
    assert (box.home / "deploy-personal" / "marker.txt").read_text() == "old\n"
    assert not (box.home / "deploy.prev").exists() and (box.home / "deploy.bad").is_dir()


@pytest.mark.parametrize("stage, broken, why", [
    ("서비스", {}, "console.service 가 뜨지 않았다"),
    ("/infra/check", {"/infra/check": [500, "", ""]}, "/infra/check 가 500"),
    ("/infra/check", {"/infra/check": [200, "조회 실패", ""]}, "/infra/check 가 대시보드를 못 그렸다"),
    ("/", {"/": [500, "", ""]}, "/ 가 500"),
    ("고정 자산", {"/assets/msr.woff2": [404, "", ""]}, "고정 자산이 404"),
    ("셸 자산", "<css>", "셸 자산이 404"),
])
def test_each_check_rolls_back(box, stage, broken, why):
    if stage == "서비스":
        (box.root / "running.inactive").write_text("")
    if broken == "<css>":
        broken = {box.shell_css: [404, "", ""]}
    r = _go(box, broken)
    assert f"실패: {why}" in r.stderr, r.stderr
    _assert_rolled_back(box, r, stage)
    assert "# BROKEN" in (box.home / "deploy.bad" / "console.py").read_text(encoding="utf-8")
    assert sum(c.startswith("systemctl") and " restart" in c for c in box.calls()) == 2
    assert [c for c in box.calls() if c.startswith("curl")][-1] == f"curl {BASE}/infra"


def test_rolled_back_deploy_is_tried_again(box):
    """되돌린 뒤 같은 원본으로 다시 치면 「변경 없음」이 아니다. 지면 또 되돌리고, 뜨면 표식과 `.bad` 가 없다."""
    broken = {"/infra/check": [500, "", ""]}
    for _ in range(2):
        r = _go(box, broken)
        assert "변경 없음" not in r.stdout
        _assert_rolled_back(box, r, "/infra/check")
    r = _go(box)
    assert r.returncode == 0 and r.stdout.splitlines()[-1].startswith("배포 완료"), r.stdout + r.stderr
    assert not (box.dst / "DEPLOYED_FROM.pending").exists() and not (box.home / "deploy.bad").exists()
    assert (box.dst / "PUBLISHED_SHA").read_text().strip() == SHA_NEW
    prev = _tree(box.home / "deploy.prev")
    assert prev.pop("DEPLOYED_FROM.pending") == b"" and prev == box.old
    assert (box.home / "deploy-personal.prev" / "marker.txt").read_text() == "old\n"


def test_marker_alone_is_enough_to_try_again(box):
    """되돌린 자리와 원본이 같아져도(그 머지를 되돌린 커밋) 남은 표식이 「변경 없음」을 막는다."""
    assert _go(box, {"/infra/check": [500, "", ""]}).returncode == 5
    (box.wd / "console.py").write_text(box.saved_src, encoding="utf-8")
    (box.personal / "marker.txt").write_text("old\n", encoding="utf-8")
    r = _go(box)
    assert r.returncode == 0 and "다시: 앞 배포가 끝까지 못 갔다" in r.stdout and "변경 없음" not in r.stdout, r.stdout


@pytest.mark.parametrize("url, answer, why", [
    ("http://192.0.2.8:8097/infra", [200, "", ""], "평문 /infra 가"),
    ("https://192.0.2.8:8100/", [0, "", ""], "미리보기(:8100)가 TLS 로 안 답한다"),
])
def test_old_link_and_preview_do_not_roll_back(box, url, answer, why):
    """콘솔은 떠 있다 — 지금처럼 1 이고 새 배포가 남는다. 그 자리는 다음 배포가 되돌릴 사본으로 삼는 성한 자리다."""
    r = _go(box, {url: answer})
    assert r.returncode == 1 and f"실패: {why}" in r.stderr.splitlines()[-1], r.stderr
    assert "되돌" not in r.stderr and not (box.home / "deploy.bad").exists()
    assert "# BROKEN" in (box.dst / "console.py").read_text(encoding="utf-8")
    assert (box.dst / "DEPLOYED_FROM.pending").read_text() == ""
    assert (box.dst / "DEPLOYED_FROM").read_bytes() == box.old["DEPLOYED_FROM"]
    assert sum(c.startswith("systemctl") and " restart" in c for c in box.calls()) == 1


def test_copy_failure_in_the_middle_rolls_back(box):
    """개인 묶음 복사(`swap_dir`)가 진다 — web/ 와 plugins/ 는 이미 새것이다."""
    (box.wd / "web" / "added.js").write_text("// new\n", encoding="utf-8")
    (box.personal / "locked").write_text("x")
    (box.personal / "locked").chmod(0)
    try:
        r = _go(box)
    finally:
        (box.wd / "web" / "added.js").unlink()
    assert "실패: deploy-personal/ 를 못 옮겼다" in r.stderr, r.stderr
    _assert_rolled_back(box, r, "파일 옮기기")
    assert (box.home / "deploy.bad" / "web" / "added.js").is_file()


def test_silent_copy_failure_rolls_back(box):
    """`cp` 가 져서 `set -e` 로 끝나는 길 — 스크립트는 `실패:` 줄을 안 찍는다."""
    gone = box.wd / "assets" / "LICENSE"
    body = gone.read_bytes()
    gone.unlink()
    try:
        r = _go(box)
    finally:
        gone.write_bytes(body)
    _assert_rolled_back(box, r, "파일 옮기기")


def test_no_copy_no_deploy(box):
    """되돌릴 사본을 못 뜨면 아무것도 옮기지 않고 재시작도 없다."""
    locked = box.dst / "locked"
    locked.write_text("x")
    locked.chmod(0)
    r = _go(box)
    locked.unlink()
    assert r.returncode == 1 and "되돌릴 사본을 못 떴다" in r.stderr.splitlines()[-1], r.stderr
    now = _tree(box.dst)
    now.pop("DEPLOYED_FROM.pending")
    assert now == box.old and not any("restart" in c for c in box.calls())


def test_slow_assets_hit_the_deadline(box):
    """하나씩은 답해도 확인 전체가 시한을 넘기면 진다 — 자산 34건이 저마다 느리면 5분이 넘는다."""
    curl = (box.fake / "curl").read_text()
    (box.fake / "curl").write_text(curl.replace("rule = rules.get(url)\n",
                                                "rule = rules.get(url)\nimport time\n"
                                                "if '/assets/' in url: time.sleep(1.2)\n"))
    try:
        r = _go(box, env={"DEPLOY_UP_SEC": "6"})
    finally:
        (box.fake / "curl").write_text(curl)
    assert "실패: 확인이 6초를 넘겼다" in r.stderr, r.stderr
    _assert_rolled_back(box, r, "고정 자산")


def test_rollback_order_in_the_script():
    """사본은 launcher 와 첫 파일보다 먼저 뜨고, 되돌리기는 셸 자산 뒤·308 앞에서 푼다."""
    at = [SRC_TEXT.index(s) for s in ('\n: >> "$deploy_pending"', "\nrb_keep || exit 1\n", "\n# >>> launcher-install",
                                      "\nrb_arm || exit 1\n", "\n# >>> web-swap", "\n# <<< shell-assets-gate",
                                      "\nrb_disarm\n", 'plain="http://')]
    assert at == sorted(at)
