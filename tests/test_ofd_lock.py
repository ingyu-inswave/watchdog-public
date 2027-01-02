"""여는 자리마다의 잠금(OFD) 상수가 없는 파이썬에서도 잠금이 된다(이슈 #20916) — 운영 콘솔은 따로 깐 파이썬으로 돌고, 그 `fcntl` 에는
`F_OFD_SETLK` 가 없다. 시험을 도는 시스템 파이썬에는 있어, 없는 것을 흉내 내지 않으면 안 드러난다."""
import fcntl
import os
import pathlib
import runpy

import pytest

import sessguard
import settleflip
import tracker
import wdhome


@pytest.fixture
def bare(monkeypatch, tmp_path):
    """그 상수가 없는 파이썬."""
    monkeypatch.delattr(fcntl, "F_OFD_SETLK", raising=False)
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))


def test_launch_lock_works_without_the_constant(bare):
    a = sessguard._launch_lock(7)
    try:
        assert a is not None and sessguard._launch_lock(7) is None      # 같은 프로세스에서 다시 열어도 막힌다
        b = sessguard._launch_lock(8)
        assert b is not None
        os.close(b)
    finally:
        os.close(a)
    c = sessguard._launch_lock(7)
    assert c is not None
    os.close(c)


def test_flip_lock_works_without_the_constant(bare):
    with settleflip._byte(7, 0) as mine, settleflip._byte(7, 0) as other, settleflip._byte(8, 0) as far:
        assert (mine, other, far) == (True, False, True)


def test_constant_without_the_name_is_the_kernels(bare):
    assert runpy.run_path(wdhome.__file__)["OFD_SETLK"] == wdhome.OFD_SETLK == 37


def test_no_module_reads_the_constant_from_fcntl():
    here = pathlib.Path(wdhome.__file__).parent
    files = [*here.glob("*.py"), *here.glob("server/*.py"), *here.glob("plugins/*/*.py")]
    assert [p.name for p in files if "fcntl.F_OFD" in p.read_text(encoding="utf-8")] == []
