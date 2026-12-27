"""배치 게이트의 회차가 집에서 관제소로 온다(이슈 #20676) — 요약은 모두, 빨간 레인의 로그는 최근 것만, `last.json` 은 맨 뒤."""
import json
import os
import shutil
import types

import pytest

import feeder
import mirror
from test_feeder import w  # noqa: F401

R = mirror.ROUNDS


class Gate:
    def __init__(self, w):  # noqa: F811
        self.w, self.top = w, w.tmp / "wd" / R
        self.top.mkdir()

    def round(self, name, red="", last=True, **files):
        d = self.top / name
        d.mkdir()
        lanes = [{"key": k, "status": "fail" if k == red else "pass", "log": str(d / f"{k}.log")} for k in ("unit", "it")]
        for k in ("unit", "it"):
            (d / f"{k}.log").write_text(f"{name} {k}\n" * 20_000)
        (d / "runner.log").write_text("x")
        (d / "split").mkdir()
        (d / "split" / "a.log").write_text("x")
        for k, v in files.items():
            (d / k.replace("__", "-").replace("_", ".")).write_text(v)
        (d / "summary.json").write_text(json.dumps({"head_sha": name, "lanes": lanes, "status": "fail" if red else "pass"}))
        if last:
            (self.top / "last.json").write_text(json.dumps({"out": str(d)}))
        return d

    def there(self):
        top = os.path.join(mirror.root(), "w1", R)
        return sorted(os.path.relpath(os.path.join(d, n), top) for d, _s, ns in os.walk(top) for n in ns)


@pytest.fixture
def g(w):  # noqa: F811
    g = Gate(w)
    w.feeder(loopback=False)
    return g


def test_only_what_the_check_reads_goes_up(g):
    g.round("2026-01-01-000001", red="it", reuse_json="{}", reuse__broken_txt="까닭")
    g.round("2026-01-02-000001")
    (g.top / "last-green.json").write_text('{"at": "2026-01-02"}')
    (g.top / "prewarm-taken.jsonl").write_text("{}")
    g.w.run(20)
    assert g.there() == ["2026-01-01-000001/it.log", "2026-01-01-000001/reuse-broken.txt", "2026-01-01-000001/reuse.json",
                         "2026-01-01-000001/summary.json", "2026-01-02-000001/summary.json", "last-green.json", "last.json", "seen.json"]
    assert g.w.got(f"{R}/2026-01-01-000001/it.log") == (g.top / "2026-01-01-000001" / "it.log").read_bytes()


@pytest.mark.parametrize("script, goes", [("REQUIRED_LANES=(unit)\n", False), ("REQUIRED_LANES=(unit it)\n", True), ("echo\n", True), (None, True)],
                         ids=["참고 레인", "요구 레인", "줄이 없다", "파일이 없다"])
def test_the_log_of_a_lane_that_does_not_block_stays(w, script, goes):  # noqa: F811
    g = Gate(w)
    g.round("2026-01-01-000001", red="it")
    (w.tmp / "repo" / "bin").mkdir(parents=True)
    if script:
        (w.tmp / "repo" / "bin" / "batch-gate").write_text(script)
    w.feeder(loopback=False, trees=types.SimpleNamespace(repos={"r": str(w.tmp / "repo")}, take=lambda: None, again=lambda: None))
    w.run(20)
    assert ("2026-01-01-000001/it.log" in g.there()) is goes and "last.json" in g.there() and w.wire.of("drop", R + "/*")


def test_last_goes_after_all_it_points_at(g):
    g.round("2026-01-01-000001")
    g.w.run(20)
    at = len(g.w.wire.log)
    g.round("2026-01-02-000001", red="it")
    g.w.run(20)
    puts = [h["f"] for h, _d in g.w.wire.log[at:] if h["feed"] == "put"]
    assert puts[-1] == f"{R}/last.json" and f"{R}/2026-01-02-000001/it.log" in puts
    assert json.loads(g.w.got(f"{R}/last.json"))["out"].endswith("2026-01-02-000001")


def test_a_refused_log_holds_last_and_the_time(g, monkeypatch):
    g.round("2026-01-01-000001")
    g.w.run(20)
    said = len(g.w.wire.of("drop", R + "/*"))
    monkeypatch.setattr(mirror, "gate_full", lambda n=0: "자리가 없다")
    g.round("2026-01-02-000001", red="it")
    g.w.run(60)
    assert json.loads(g.w.got(f"{R}/last.json"))["out"].endswith("2026-01-01-000001")
    assert len(g.w.wire.of("drop", R + "/*")) <= said + 1           # 새 회차를 보기 전의 것 하나까지
    monkeypatch.undo()
    monkeypatch.setenv("WATCHDOG_HOME", str(g.w.tmp / "wd"))
    g.w.run(120)
    assert json.loads(g.w.got(f"{R}/last.json"))["out"].endswith("2026-01-02-000001")


def test_the_time_is_told_again_and_a_pruned_round_goes(g):
    g.round("2026-01-01-000001", red="it")
    g.round("2026-01-02-000001")
    g.w.run(20)
    folder, age = mirror.rounds("w1")
    assert folder.endswith(R) and age < 60 and mirror.rounds("w9")[1] is None
    n = len(g.w.wire.of("drop", R + "/*"))
    g.w.run(65)
    assert n < len(g.w.wire.of("drop", R + "/*")) <= n + 3
    shutil.rmtree(g.top / "2026-01-01-000001")
    g.w.run(20)
    assert not os.path.exists(os.path.join(folder, "2026-01-01-000001"))


def test_a_round_pruned_while_cut_off_goes_too(g):
    g.round("2026-01-01-000001")
    g.round("2026-01-02-000001")
    g.w.run(20)
    shutil.rmtree(g.top / "2026-01-01-000001")
    g.w.again(loopback=False)
    g.w.run(20)
    assert not any(f.startswith("2026-01-01") for f in g.there())


def test_logs_beyond_the_window_go_and_the_summary_stays(g, monkeypatch):
    monkeypatch.setattr(feeder, "ROUND_LOGS", 2)
    g.round("2026-01-01-000001", red="it")
    g.w.run(20)
    assert "2026-01-01-000001/it.log" in g.there()
    g.round("2026-01-02-000001")
    g.round("2026-01-03-000001")
    g.w.run(20)
    assert [f for f in g.there() if f.startswith("2026-01-01")] == ["2026-01-01-000001/summary.json"]


def test_a_missing_folder_says_nothing(g):
    g.round("2026-01-01-000001")
    g.w.run(20)
    before, n = g.there(), len(g.w.wire.of("drop", R + "/*"))
    g.top.rename(g.top.with_name("moved"))
    g.w.run(60)
    assert g.there() == before and len(g.w.wire.of("drop", R + "/*")) == n


def test_old_rounds_are_opened_once(g, monkeypatch):
    for i in range(40):
        g.round(f"2026-01-01-{i:06d}")
    g.w.run(60)
    assert len([f for f in g.there() if f.endswith("summary.json")]) == 40
    assert len([r for r in g.w.f.files if r.startswith(R)]) == 1 + feeder.ROUND_HOT
    seen = []
    real = feeder.Feeder._one_round
    monkeypatch.setattr(feeder.Feeder, "_one_round", lambda self, top, n, logs, now: seen.append(n) or real(self, top, n, logs, now))
    g.w.run(10)
    assert set(seen) == {f"2026-01-01-{i:06d}" for i in (37, 38, 39)}


def test_bad_names_clear_nothing(w):  # noqa: F811
    sink = w.wire.sink
    sink.take({"feed": "put", "f": f"{R}/2026-1/summary.json", "at": 0, "size": 2, "mtime": 1}, b"{}")
    for bad in ({"keep": ["../x"], "logs": []}, {"keep": []}, {"keep": "x", "logs": []}):
        sink.take({"feed": "drop", "f": R + "/*"}, json.dumps(bad).encode())
    assert w.got(f"{R}/2026-1/summary.json") == b"{}" and mirror.rounds("w1")[1] is None


def test_this_pc_sends_none(w):  # noqa: F811
    Gate(w).round("2026-01-01-000001")
    w.feeder()
    w.run(20)
    assert not [h for h, _d in w.wire.log if R in str(h)]


def test_the_ledger_goes_and_unknown_repos_hold_the_time(w):  # noqa: F811
    g, trees = Gate(w), types.SimpleNamespace(repos=None, take=lambda: None, again=lambda: None)
    g.round("2026-01-01-000001")
    git = w.tmp / "repo" / ".git"
    git.mkdir(parents=True)
    (git / feeder.ROUND_LEDGER).write_text("a b pushed c\n")
    w.feeder(loopback=False, trees=trees)
    w.run(20)
    assert not w.wire.of("drop", R + "/*")                          # 원장이 있나 아직 모른다
    trees.repos = {"r": str(w.tmp / "repo")}
    w.run(20)
    assert w.wire.of("drop", R + "/*") and w.got(f"{R}/pushed-first.log") == b"a b pushed c\n"
