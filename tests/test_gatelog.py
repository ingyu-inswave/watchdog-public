"""게이트 출력 보존(spec 4-1) — 판정 로직은 그대로, 파일만 남긴다. 보관은 최신 KEEP 장:
머지 요청이 ≈13.5건/일이라 무기한이면 연 5천 장이 한 디렉터리에 쌓인다."""
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gatelog  # noqa: E402


@pytest.fixture
def mg(tmp_path, monkeypatch):
    monkeypatch.setattr(gatelog, "DIR", str(tmp_path / "mg"))
    return gatelog.DIR


def test_write_read_roundtrip(mg):
    assert gatelog.write(7, "out\nerr\n") is True
    assert gatelog.read(7) == "out\nerr\n"
    assert gatelog.exists(7) and not gatelog.exists(8)
    assert gatelog.read(8) is None
    assert gatelog.path(7) == os.path.join(mg, "7.log")


def test_prune_keeps_newest_ids(mg, monkeypatch):
    monkeypatch.setattr(gatelog, "KEEP", 3)
    for rid in (1, 5, 3, 9, 7):
        gatelog.write(rid, str(rid))
    assert sorted(int(n[:-4]) for n in os.listdir(mg)) == [5, 7, 9]


def test_prune_ignores_foreign_files(mg):
    gatelog.write(1, "x")
    with open(os.path.join(mg, "notes.txt"), "w") as f:
        f.write("사람이 둔 메모")
    with open(os.path.join(mg, "abc.log"), "w") as f:
        f.write("정수 이름이 아니다")
    assert gatelog.prune(keep=0) == 1
    assert sorted(os.listdir(mg)) == ["abc.log", "notes.txt"]


def test_write_keeps_the_log_it_just_wrote_even_outside_keep(mg, monkeypatch):
    """상위 KEEP 밖 옛 id 재실행 — 방금 쓴 로그가 prune 에 즉시 지워지면 안 된다."""
    monkeypatch.setattr(gatelog, "KEEP", 2)
    for rid in (10, 11, 12):
        assert gatelog.write(rid, f"log {rid}")
    assert not gatelog.exists(10)            # prune 은 여전히 돈다
    assert gatelog.write(1, "old id rerun")
    assert gatelog.read(1) == "old id rerun"  # 방금 쓴 것은 남는다
    assert gatelog.exists(12) and gatelog.exists(11)


def test_write_survives_missing_dir_parent_failure(tmp_path, monkeypatch):
    """로그를 못 써도 예외가 판정을 뚫지 않는다 — False 만 돌려준다."""
    blocker = tmp_path / "file-not-dir"
    blocker.write_text("x")
    monkeypatch.setattr(gatelog, "DIR", str(blocker / "mg"))
    assert gatelog.write(1, "x") is False


def test_dir_follows_env(tmp_path):
    """`WATCHDOG_GATE_LOG_DIR` 이 있으면 그 자리, 없으면 홈 아래 — 콘솔이 짓기 프로세스에 이 환경으로 넘긴다(이슈 #20120)."""
    def run(**extra):
        env = {k: v for k, v in os.environ.items() if k != "WATCHDOG_GATE_LOG_DIR"}
        env.update(HOME=str(tmp_path), **extra)
        return subprocess.run([sys.executable, "-c", "import gatelog; print(gatelog.DIR)"], env=env, check=True,
                              cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              capture_output=True, text=True).stdout.strip()
    assert run(WATCHDOG_GATE_LOG_DIR=str(tmp_path / "g")) == str(tmp_path / "g")
    assert run() == run(WATCHDOG_GATE_LOG_DIR="") == str(tmp_path / ".watchdog" / "merge-gate")
