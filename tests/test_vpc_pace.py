"""가상 PC 시험의 초 재는 자(`vpc.Pace`)와 차례 — 가상 PC 없이 잰다(이슈 #20676)."""
import pathlib
import types

import pytest

import vpc


@pytest.fixture
def box(monkeypatch):
    """시계와 압력 기록을 손으로 돌리는 기계. `run(초, io=멎은 몫, cpu=기다린 몫)` 만큼 시간이 간다."""
    now, psi = [1000.0], {"io": 5.0, "cpu": 7.0}
    monkeypatch.setattr(vpc.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(vpc, "_psi", lambda: dict(psi))

    def run(sec, io=0.0, cpu=0.0):
        now[0] += sec
        psi["io"] += sec * io
        psi["cpu"] += sec * cpu
    monkeypatch.setattr(vpc.time, "sleep", lambda sec: run(1, *busy))
    busy = [0.0, 0.0]
    return types.SimpleNamespace(run=run, busy=busy)


@pytest.mark.parametrize("io, cpu, wide", [(0.05, 0.01, False), (0.4, 0, True), (0, 0.2, True)])
def test_the_limit_widens_only_while_the_machine_is_squeezed(box, io, cpu, wide):
    pace = vpc.Pace()
    box.run(20, io, cpu)
    assert pace.within(10, 10) and pace.within(16.6, 10) is wide and not pace.within(10 * vpc.SLACK + 1, 10)


def test_only_the_measured_span_counts(box):
    box.run(100, io=0.9)
    pace = vpc.Pace()
    box.run(20)
    assert not pace.within(11, 10)


@pytest.mark.parametrize("busy, sec", [((0.0, 0.0), 10), ((0.5, 0.0), 10 * vpc.SLACK)])
def test_wait_gives_up_later_on_a_squeezed_machine(box, busy, sec):
    box.busy[:] = busy
    began = vpc.time.monotonic()
    with pytest.raises(AssertionError, match="10초 안에 안 됐다: 서는 것"):
        vpc.wait(lambda: False, 10, "서는 것")
    assert sec < vpc.time.monotonic() - began <= sec + 1


def test_a_machine_without_the_record_keeps_the_limit(monkeypatch):
    def gone(*a, **k):
        raise FileNotFoundError
    monkeypatch.setattr("builtins.open", gone)
    assert vpc._psi() == {"io": 0.0, "cpu": 0.0}


def test_virtual_pcs_go_first_and_the_rest_keep_their_order(pytestconfig):
    root = pytestconfig.pluginmanager.get_plugin(str(pathlib.Path(__file__).resolve().parents[1] / "conftest.py"))
    items = [types.SimpleNamespace(path=pathlib.Path("tests") / n) for n in ("test_b.py", "test_vpc_door.py", "test_a.py", "test_vpc_home.py")]
    root.pytest_collection_modifyitems(items)
    assert [i.path.name for i in items] == ["test_vpc_door.py", "test_vpc_home.py", "test_b.py", "test_a.py"]
