"""bin/deploy-console 의 옛 바이트코드 치우기(이슈 #20751) — 지우는 사이에 다른 프로세스가 `.pyc` 를 새로 써도 배포가 멈추지
않는가. `pycache-rm` 울타리를 떼어 임시 DST 에서 돌린다. 배포 사본은 감시 점검과 머지 워커가 늘 싣고 있어 이 경합이 진짜로 난다."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(HERE, "bin", "deploy-console"), encoding="utf-8") as _f:
    SRC_TEXT = _f.read()
SUBS = ("", "diff-report", "secret-scrub")

# 파이썬이 `.pyc` 를 쓰는 차례 그대로다 — 폴더를 만들고, 임시 이름에 쓰고, 이름을 바꾼다. 중간에 폴더가 사라지면 넘어간다.
WRITER = """
import os, sys
d = os.path.join(sys.argv[1], "__pycache__")
i = 0
while True:
    i += 1
    try:
        os.makedirs(d, exist_ok=True)
        p = f"{d}/m{os.getpid()}_{i % 300}.pyc"
        open(p + ".tmp", "w").close()
        os.replace(p + ".tmp", p)
    except OSError:
        pass
    if i == 300:
        print("ready", flush=True)
"""


def _block():
    lines = SRC_TEXT.splitlines()
    begin = [i for i, s in enumerate(lines) if s.startswith("# >>> pycache-rm")]
    end = [i for i, s in enumerate(lines) if s.startswith("# <<< pycache-rm")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], "pycache-rm 울타리가 한 쌍이어야 한다"
    return "\n".join(lines[begin[0] + 1:end[0]])


def _run(dst, body):
    return subprocess.run(["bash", "-c", "set -euo pipefail\n" + body], env={**os.environ, "DST": str(dst)},
                          capture_output=True, text=True, timeout=30)


def _old(dst):
    """세 자리에 옛 `.pyc` 를 놓고 그 경로들을 준다."""
    out = []
    for s in SUBS:
        d = dst / s / "__pycache__"
        d.mkdir(parents=True, exist_ok=True)
        (d / "old.pyc").write_text("old")
        out.append(d / "old.pyc")
    return out


@pytest.fixture
def writers(tmp_path):
    ps = [subprocess.Popen([sys.executable, "-c", WRITER, str(tmp_path)], stdout=subprocess.PIPE, text=True)
          for _ in range(4)]
    try:
        for p in ps:
            assert p.stdout.readline().strip() == "ready"
        yield ps
    finally:
        for p in ps:
            p.kill()
            p.wait()
            p.stdout.close()


def test_survives_pyc_written_while_clearing(tmp_path, writers):
    """쓰는 프로세스 넷 옆에서 50번 — 한 번도 안 멈추고, 옛 `.pyc` 는 매번 사라진다."""
    for n in range(50):
        olds = _old(tmp_path)
        r = _run(tmp_path, _block())
        assert r.returncode == 0, f"{n}번째: {r.stderr}"
        assert [str(p) for p in olds if p.exists()] == [], f"{n}번째: 옛 바이트코드가 남았다"
    assert all(p.poll() is None for p in writers), "쓰는 프로세스가 끝까지 살아 있어야 경합을 잰 것이다"


def test_clears_all_three_and_leaves_nothing_aside(tmp_path):
    _old(tmp_path)
    left = tmp_path / "__pycache__.old.1"       # 강제 종료된 앞 배포가 남긴 것
    left.mkdir()
    (left / "x.pyc").write_text("x")
    r = _run(tmp_path, _block())
    assert (r.returncode, r.stderr) == (0, "")
    assert [str(p) for p in tmp_path.rglob("__pycache__*")] == []


def test_nothing_to_clear_is_fine(tmp_path):
    """첫 배포 — 폴더가 하나도 없다."""
    r = _run(tmp_path, _block())
    assert (r.returncode, r.stderr) == (0, "")


@pytest.mark.skipif(os.geteuid() == 0, reason="root 는 권한을 무시한다")
def test_stops_when_old_bytecode_cannot_be_moved(tmp_path):
    """못 비키면 멈춘다 — 옛 `.pyc` 를 둔 채 새 코드로 재시작하지 않는다."""
    _old(tmp_path)
    tmp_path.chmod(0o555)
    try:
        r = _run(tmp_path, _block())
    finally:
        tmp_path.chmod(0o755)
    assert r.returncode == 1 and "못 비켰다" in r.stderr
