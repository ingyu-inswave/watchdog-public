"""트랜잭션 상태 기계(이슈 #20183 설계 5.1·5.2, 판 2 Task 5) — 진짜 `Bridge` 와 대역 다리(`dbb_fake.FakeProc`)로 잰다. JVM 을 띄우지 않는다."""
import datetime
import json
import os
import sys
import threading
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # dbb_fake
import dbb_bridge  # noqa: E402
import dbb_tx  # noqa: E402
from dbb_fake import FakeProc, fail, ok  # noqa: E402

CELL = {"kind": "cell", "schema": "s", "table": "t", "pk": {"ID": "7"}, "column": "A", "before": "old", "after": "new",
        "sql": None}
AUTO_1S = "자동 롤백했다 — 1초 동안 손대지 않아 반영 안 된 변경을 되돌렸다"


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class FakeDb:
    """연결마다 반영 대기를 쥐는 작은 가짜 다리 — 쓰기 op 참, commit·rollback 거짓, 응답마다 `tx_pending`.

    `hold_ops` 의 op 는 답을 미뤄 `held` 에 쌓고 `release(op, make)` 가 그때 답한다. `make[op]` 는 바로 답할 응답을 바꿔 끼운다.
    """

    def __init__(self):
        self.pending = {}
        self.hold_ops = set()
        self.make = {}
        self.held = []
        self.seen = []
        self.lock = threading.Lock()

    def answer(self, req) -> dict:
        cid, op = req.get("conn_id"), req["op"]
        if op == "update_row" or (op == "query" and req.get("kind") != "read"):
            self.pending[cid] = True
            resp = ok(req, count=1, sql="UPDATE t SET a = ?")
        elif op in ("commit", "rollback"):
            was = self.pending.get(cid, False)
            self.pending[cid] = False
            resp = ok(req, was_pending=was, **{("committed" if op == "commit" else "rolled_back"): was})
        elif op == "tx_state":
            resp = ok(req, pending=self.pending.get(cid, False))
        else:
            resp = ok(req)
        resp["tx_pending"] = self.pending.get(cid, False)
        return resp

    def handler(self, fake, req):
        op = req["op"]
        if op == "cancel":
            return []
        with self.lock:
            self.seen.append(req)
            if op in self.hold_ops:
                self.held.append((fake, req))
                return []
            make = self.make.pop(op, None)
        return [(0, make(req) if make else self.answer(req))]

    def has_held(self, op) -> bool:
        with self.lock:
            return any(r["op"] == op for _f, r in self.held)

    def release(self, op, make=None) -> dict:
        with self.lock:
            i = next(i for i, (_f, r) in enumerate(self.held) if r["op"] == op)
            fake, req = self.held.pop(i)
        fake._write(make(req) if make else self.answer(req))
        return req


def answer_with(base, tx_pending):
    """응답 꼴 하나에 `tx_pending` 을 박는다(`fail`·`ok` 는 늘 거짓이다)."""
    def make(req):
        resp = base(req)
        resp["tx_pending"] = tx_pending
        return resp
    return make


class Rig:
    def __init__(self, place, idle_ms=1000):
        self.db = FakeDb()
        self.fakes = []
        self.clock = Clock()
        self.place = place
        self.idle_ms = idle_ms
        self.bridge = dbb_bridge.Bridge(self.spawn, grace_ms=50, idle_every=0, problem=lambda engines: None,
                                        engines_ready=frozenset, hold=lambda: bool(self.tx.held()),
                                        on_late=lambda r: self.tx.on_late(r), on_dead=lambda: self.tx.on_dead())
        self.tx = self.new_tx()

    def new_tx(self):
        return dbb_tx.Tx(lambda: self.bridge, idle_ms=self.idle_ms, clock=self.clock, tick_every=0)

    def spawn(self):
        def answer(req):
            return self.db.handler(fake, req)
        self.db.pending.clear()                                      # 새 다리 프로세스 — 칸이 비었다
        fake = FakeProc(answer)
        self.fakes.append(fake)
        return fake

    def write(self, cid="c1", exec_ms=5000, change=CELL):
        return self.tx.call(cid, "update_row", exec_ms=exec_ms, write=True, change=dict(change))

    def pending_file(self):
        with open(os.path.join(self.place, dbb_tx.PENDING), encoding="utf-8") as f:
            return json.load(f)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    place = str(tmp_path / "dbb")
    monkeypatch.setenv("WATCHDOG_DBBENCH_DIR", place)
    r = Rig(place)
    yield r
    r.tx.stop()
    r.bridge.stop()


def _until(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.005)
    return pred()


def notices_until(tx, cid, n=1, timeout=3.0) -> list[str]:
    """`state` 가 알림을 꺼내므로 모으며 기다린다."""
    got = []

    def more():
        got.extend(x["text"] for x in tx.state(cid)["notices"])
        return len(got) >= n
    _until(more, timeout)
    return got


def in_thread(fn, *a, **kw):
    box = {}

    def run():
        try:
            box["resp"] = fn(*a, **kw)
        except BaseException as e:          # noqa: BLE001 — 시험이 꺼내 본다
            box["err"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, box


# ---------------------------------------------------------------- 반영 대기·자동 롤백


def test_pending_turns_on_with_write_and_off_with_commit(rig):
    resp = rig.write()
    assert resp["ok"] is True
    assert rig.tx.held() == {"c1"}
    st = rig.tx.state("c1")
    assert st["pending"] is True and st["unknown"] is False
    assert len(st["changes"]) == 1 and st["changes_total"] == 1
    assert st["changes"][0]["column"] == "A"
    assert st["changes"][0]["sql"] == "UPDATE t SET a = ?"          # 다리 결과로 채운다(판정 3)
    end = rig.tx.end("c1", "commit")
    assert end["result"]["was_pending"] is True and end["reason"] is None
    assert rig.tx.held() == set()
    st = rig.tx.state("c1")
    assert st["changes"] == [] and st["changes_total"] == 0 and st["pending"] is False


def test_query_change_keeps_route_sql(rig):
    rig.tx.call("c1", "query", exec_ms=5000, write=True, kind="write", change={"kind": "query", "sql": "UPDATE x"})
    assert rig.tx.state("c1")["changes"][0]["sql"] == "UPDATE x"


def test_idle_auto_rollback_and_time_left(rig):
    rig.write()
    rig.clock.t = 0.4
    assert abs(rig.tx.state("c1")["idle_ms_left"] - 600) <= 50
    rig.clock.t = 1.1
    assert rig.tx.tick() == ["c1"]
    assert _until(lambda: any(r["op"] == "rollback" for r in rig.db.seen), 1.0)
    assert notices_until(rig.tx, "c1") == [AUTO_1S]
    assert rig.tx.held() == set()
    assert rig.tx.state("c1")["notices"] == []                       # 한 번만 보인다
    rb = next(r for r in rig.db.seen if r["op"] == "rollback")
    assert rb["deadline"] - time.time() * 1000 > dbb_tx.SYNC_MS - 60_000


def test_auto_rollback_waits_while_busy(rig):
    rig.write()
    rig.db.hold_ops.add("schemas")
    t, box = in_thread(rig.tx.call, "c1", "schemas", exec_ms=5000, write=False)
    assert _until(lambda: rig.db.has_held("schemas"))
    rig.clock.t = 10.5
    assert rig.tx.tick() == []
    rig.db.release("schemas")
    t.join(3)
    assert box["resp"]["ok"] is True
    rig.clock.t = 11.4
    assert rig.tx.tick() == []                                       # 끝날 때 다시 걸었다
    rig.clock.t = 11.6
    assert rig.tx.tick() == ["c1"]


def test_internal_answers_do_not_rearm_clock(rig):
    rig.db.hold_ops |= {"update_row", "tx_state"}
    with pytest.raises(dbb_bridge.BridgeTimeout):
        rig.write(exec_ms=50)
    assert _until(lambda: rig.db.has_held("tx_state"))
    rig.clock.t = 0.9
    rig.db.release("tx_state", answer_with(lambda req: ok(req, pending=True), True))
    assert _until(lambda: rig.tx.state("c1")["unknown"] is False)
    assert rig.tx.held() == {"c1"}
    rig.clock.t = 1.0
    assert rig.tx.tick() == ["c1"]


def test_tick_skips_while_rolling(rig):
    rig.write()
    rig.db.hold_ops.add("rollback")
    rig.clock.t = 2
    assert rig.tx.tick() == ["c1"]
    assert _until(lambda: rig.db.has_held("rollback"))
    assert rig.tx.tick() == []
    rig.db.release("rollback")
    assert notices_until(rig.tx, "c1") == [AUTO_1S]


def test_failed_auto_rollback_rearms(rig):
    rig.write()
    rig.db.make["rollback"] = answer_with(lambda req: fail(req, "끊겼다"), True)
    rig.clock.t = 2
    assert rig.tx.tick() == ["c1"]
    assert _until(lambda: not rig.tx._conns["c1"].rolling)
    assert rig.tx.held() == {"c1"} and rig.tx.state("c1")["notices"] == []
    assert rig.tx.tick() == []
    rig.clock.t = 3.1
    assert rig.tx.tick() == ["c1"]


def test_idle_ms_env_reads_only_1000_or_more(monkeypatch):
    assert dbb_tx.idle_ms_from_env({"WATCHDOG_DBBENCH_IDLE_MS": "3000"}) == 3000
    for bad in ("999", "x", ""):
        assert dbb_tx.idle_ms_from_env({"WATCHDOG_DBBENCH_IDLE_MS": bad}) == 300_000
    assert dbb_tx.idle_ms_from_env({}) == 300_000
    monkeypatch.setenv("WATCHDOG_DBBENCH_IDLE_MS", "1000")
    assert dbb_tx.idle_ms_from_env() == 1000


def test_span_and_notice_texts():
    assert dbb_tx.span_text(300_000) == "5분"
    assert dbb_tx.span_text(3000) == "3초"
    assert dbb_tx.span_text(90_000) == "1분 30초"
    assert dbb_tx.auto_text(300_000, False) == "자동 롤백했다 — 5분 동안 손대지 않아 반영 안 된 변경을 되돌렸다"
    assert dbb_tx.auto_text(3000, True) == ("자동 롤백했다 — 3초 동안 손대지 않아 반영 안 된 변경을 되돌렸다"
                                            " · 앞 요청의 결과를 몰라 무엇이 되돌려졌는지는 확실하지 않다")
    assert dbb_tx.restart_text("2026-12-10T09:05:00") == "관제소가 다시 떠서 반영 안 된 변경이 롤백됐다(켜진 시각 2026-12-10 09:05)"


def test_changes_keep_last_max_and_count_all(rig, monkeypatch):
    monkeypatch.setattr(dbb_tx, "CHANGES_MAX", 3)
    for i in range(5):
        rig.write(change={**CELL, "after": str(i)})
    st = rig.tx.state("c1")
    assert [c["after"] for c in st["changes"]] == ["2", "3", "4"] and st["changes_total"] == 5


# ---------------------------------------------------------------- 시간 초과·모름·늦은 결과


def test_write_timeout_goes_unknown_then_tx_state_resolves(rig):
    rig.db.hold_ops |= {"update_row", "tx_state"}
    with pytest.raises(dbb_bridge.BridgeTimeout) as ei:
        rig.write(exec_ms=50)
    assert ei.value.unknown is True
    st = rig.tx.state("c1")
    assert st["unknown"] is True and st["unknown_since"]
    assert st["changes"][0]["unknown"] is True
    assert rig.tx.held() == {"c1"}
    assert _until(lambda: rig.db.has_held("tx_state"))
    sync = next(r for r in rig.db.seen if r["op"] == "tx_state")
    assert sync["deadline"] - time.time() * 1000 > dbb_tx.SYNC_MS - 60_000
    rig.db.release("update_row")                                     # 늦게 실행됐다(tx_pending:true)
    rig.db.release("tx_state")
    assert notices_until(rig.tx, "c1") == [dbb_tx.LATE_TEXT["done"]]
    assert _until(lambda: rig.tx.state("c1")["unknown"] is False)
    st = rig.tx.state("c1")
    assert st["pending"] is True and rig.tx.held() == {"c1"}
    assert "unknown" not in st["changes"][0]


def test_late_expired_is_not_run_and_value_kept(rig):
    rig.db.hold_ops |= {"update_row", "tx_state"}
    with pytest.raises(dbb_bridge.BridgeTimeout):
        rig.write(exec_ms=50)
    rig.db.release("update_row", answer_with(lambda req: fail(req, "기한이 지나 실행하지 않았다", expired=True), False))
    assert notices_until(rig.tx, "c1") == ["확인했다 — 앞 요청은 실행되지 않았다. 값은 그대로다"]
    assert rig.tx.state("c1")["changes"] == []
    assert rig.tx.held() == set()


def test_late_not_run_drops_only_that_change(rig):
    rig.write(change={**CELL, "after": "first"})
    rig.db.hold_ops |= {"update_row", "tx_state"}
    with pytest.raises(dbb_bridge.BridgeTimeout):
        rig.write(exec_ms=50, change={**CELL, "after": "second"})
    assert rig.tx.state("c1")["changes_total"] == 2
    rig.db.release("update_row", answer_with(lambda req: fail(req, "기한이 지나 실행하지 않았다", expired=True), True))
    assert notices_until(rig.tx, "c1") == [dbb_tx.LATE_TEXT["not-run"]]
    st = rig.tx.state("c1")
    assert [c["after"] for c in st["changes"]] == ["first"] and st["changes_total"] == 1
    assert rig.tx.held() == {"c1"}


def test_late_failure_carries_engine_text(rig):
    rig.write()
    rig.db.hold_ops |= {"update_row", "tx_state"}
    with pytest.raises(dbb_bridge.BridgeTimeout):
        rig.write(exec_ms=50)
    rig.db.release("update_row", answer_with(lambda req: fail(req, "ORA-00001 중복"), True))
    assert notices_until(rig.tx, "c1") == ["확인했다 — 앞 요청은 실패했다: ORA-00001 중복"]
    assert len(rig.tx.state("c1")["changes"]) == 1


def test_late_commit_is_committed_notice(rig, monkeypatch):
    rig.write()
    monkeypatch.setattr(dbb_tx, "TX_MS", 50)                         # end 는 부를 때 모듈 값을 읽는다
    rig.db.hold_ops |= {"commit", "tx_state"}
    with pytest.raises(dbb_bridge.BridgeTimeout) as ei:
        rig.tx.end("c1", "commit")
    assert ei.value.unknown is True
    rig.db.release("commit")
    got = notices_until(rig.tx, "c1")
    assert got == ["확인했다 — 늦게 온 커밋이 반영됐다"]
    assert rig.tx.held() == set()
    assert rig.tx.state("c1")["notices"] == []                       # auto·lost 알림 없음


def test_late_read_answer_is_silent(rig):
    rig.db.hold_ops.add("schemas")
    with pytest.raises(dbb_bridge.BridgeTimeout) as ei:
        rig.tx.call("c1", "schemas", exec_ms=50, write=False)
    assert ei.value.unknown is False
    rig.db.release("schemas")
    time.sleep(0.1)
    assert rig.tx.state("c1")["notices"] == [] and rig.tx.held() == set()


def test_older_answer_does_not_overwrite_newer_state(rig):
    rig.db.hold_ops |= {"update_row", "tx_state"}
    with pytest.raises(dbb_bridge.BridgeTimeout):
        rig.write(exec_ms=50)                                        # A
    end = rig.tx.end("c1", "commit")                                 # B — tx_pending:false
    assert end["ok"] is True
    assert rig.tx.held() == set()
    rig.db.release("update_row")                                     # A 의 늦은 답 — tx_pending:true
    notices_until(rig.tx, "c1")
    st = rig.tx.state("c1")
    assert st["pending"] is False and rig.tx.held() == set()


def test_engine_rollback_40xxx_clears_band(rig):
    rig.write()
    rig.db.make["update_row"] = answer_with(
        lambda req: fail(req, "deadlock", sql_state="40001", rolled_back=True), False)
    resp = rig.write()
    assert resp["ok"] is False
    assert rig.tx.held() == set()
    st = rig.tx.state("c1")
    assert [n["text"] for n in st["notices"]] == [dbb_tx.ENGINE_ROLLBACK_TEXT] and st["changes"] == []


def test_cell_undo_only_that_cell(rig):
    rig.write()
    rig.db.make["update_row"] = answer_with(lambda req: fail(req, "0행", undone="savepoint", count=0), True)
    resp = rig.write(change={**CELL, "after": "undone"})
    assert resp["ok"] is False and resp["error"]["undone"] == "savepoint"
    assert rig.tx.held() == {"c1"}
    st = rig.tx.state("c1")
    assert len(st["changes"]) == 1 and st["changes"][0]["after"] == "new" and st["notices"] == []


def test_savepoint_refusal_full_rollback_clears_band_not_cell_undo(rig):
    rig.write()
    rig.db.make["update_row"] = answer_with(
        lambda req: fail(req, "savepoint 를 못 써", undone="all", rolled_back=True, count=0), False)
    rig.write()
    assert rig.tx.held() == set()
    st = rig.tx.state("c1")
    assert [n["text"] for n in st["notices"]] == [dbb_tx.ENGINE_ROLLBACK_TEXT] and st["changes"] == []


def test_meta_carries_30s_deadline_and_silent_bridge_is_504(rig):
    before = time.time() * 1000
    rig.tx.call("c1", "schemas", exec_ms=30_000, write=False)
    req = next(r for r in rig.db.seen if r["op"] == "schemas")
    assert abs(req["deadline"] - before - 30_000) <= 2000
    rig.db.hold_ops.add("schemas")                                   # 답 없는 다리 — 30초를 기다리지 않게 짧은 기한으로 잰다
    with pytest.raises(dbb_bridge.BridgeTimeout) as ei:
        rig.tx.call("c1", "schemas", exec_ms=50, write=False)
    assert ei.value.unknown is False
    assert rig.tx.held() == set()
    assert not any(r["op"] == "tx_state" for r in rig.db.seen)


# ---------------------------------------------------------------- 다리 죽음·재시작


def test_bridge_death_rejects_inflight_write_as_unknown_and_marks_lost(rig):
    rig.write("c1")
    rig.db.hold_ops.add("update_row")
    t, box = in_thread(rig.write, "c2")
    assert _until(lambda: rig.db.has_held("update_row"))
    rig.fakes[-1].die()
    t.join(3)
    assert isinstance(box.get("err"), dbb_bridge.BridgeDead)
    assert box["err"].unknown is True
    assert rig.tx.held() == set()
    assert [n["text"] for n in rig.tx.state("c1")["notices"]] == [dbb_tx.LOST_TEXT]
    assert [n["text"] for n in rig.tx.state("c2")["notices"]] == [dbb_tx.LOST_TEXT + dbb_tx.UNCERTAIN_TAIL]
    assert rig.tx.state("c1")["changes"] == []
    assert rig.pending_file() == {}
    rig.db.hold_ops.clear()
    assert rig.tx.call("c1", "schemas", exec_ms=5000, write=False)["ok"] is True
    assert len(rig.fakes) == 2


def test_bridge_death_during_commit_on_held_conn_is_uncertain(rig):
    rig.write("c1")                                                  # 반영 대기
    rig.db.hold_ops.add("commit")
    t, box = in_thread(rig.tx.end, "c1", "commit")
    assert _until(lambda: rig.db.has_held("commit"))
    rig.fakes[-1].die()                                              # 커밋이 엔진에서 끝났는지 모른다(설계 5.2)
    t.join(3)
    assert isinstance(box.get("err"), dbb_bridge.BridgeDead) and box["err"].unknown is True
    assert [n["text"] for n in rig.tx.state("c1")["notices"]] == [dbb_tx.LOST_TEXT + dbb_tx.UNCERTAIN_TAIL]
    assert rig.tx.held() == set()


def test_dead_read_is_not_unknown(rig):
    rig.db.hold_ops.add("schemas")
    t, box = in_thread(rig.tx.call, "c1", "schemas", exec_ms=5000, write=False)
    assert _until(lambda: rig.db.has_held("schemas"))
    rig.fakes[-1].die()
    t.join(3)
    assert isinstance(box.get("err"), dbb_bridge.BridgeDead) and box["err"].unknown is False
    assert rig.tx.state("c1")["notices"] == []


def test_pending_file_tracks_held_and_restart_notice_once(rig):
    assert not os.path.exists(os.path.join(rig.place, dbb_tx.PENDING))   # 만들기만으로는 쓰지 않는다
    rig.write()
    data = rig.pending_file()
    assert list(data) == ["c1"]
    datetime.datetime.fromisoformat(data["c1"])
    assert os.stat(os.path.join(rig.place, dbb_tx.PENDING)).st_mode & 0o777 == 0o600
    rig.tx.end("c1", "commit")
    assert rig.pending_file() == {}
    with open(os.path.join(rig.place, dbb_tx.PENDING), "w", encoding="utf-8") as f:
        json.dump({"c9": "2026-12-10T09:05:00"}, f)
    tx2 = rig.new_tx()
    snap = tx2.snapshot()
    assert snap["conns"]["c9"]["notices"][0]["text"] == "관제소가 다시 떠서 반영 안 된 변경이 롤백됐다(켜진 시각 2026-12-10 09:05)"
    assert rig.pending_file() == {}
    assert "c9" not in tx2.snapshot()["conns"]
    assert tx2.end("c9", "commit")["reason"] == "lost"


def test_broken_pending_file_is_overwritten(rig):
    os.makedirs(rig.place)
    with open(os.path.join(rig.place, dbb_tx.PENDING), "w", encoding="utf-8") as f:
        f.write("{깨짐")
    tx2 = rig.new_tx()
    assert rig.pending_file() == {} and tx2.snapshot() == {"conns": {}}


def test_missing_dir_is_not_created_by_tx(tmp_path):
    place = str(tmp_path / "none")
    dbb_tx.Tx(lambda: None, idle_ms=1000, place=place, tick_every=0)
    assert not os.path.exists(place)


# ---------------------------------------------------------------- 알림 글(규칙 4·5)


def test_tx_end_notice_text_is_exact():
    assert dbb_tx.query_notice("tx-end", "commit", {}, True) == "앞선 변경 커밋됨"
    assert dbb_tx.query_notice("tx-end", "rollback", {}, True) == "앞선 변경 롤백됨"
    assert dbb_tx.query_notice("tx-end", "commit", {}, False) == ""
    assert dbb_tx.query_notice("tx-end", "commit", {"tx_pending": True}, True) == ""
    assert dbb_tx.query_notice("tx-end", "commit", {"tx_open": True}, True) == dbb_tx.STILL_OPEN_TEXT
    failed = {"message": "deferred FK violation", "rolled_back": True, "tx_pending": False}
    assert dbb_tx.query_notice("tx-end", "commit", failed, True) == ""            # 실패한 COMMIT 은 「커밋됨」이 아니다
    assert dbb_tx.query_notice("tx-end", "rollback", failed, True) == ""
    assert dbb_tx.query_notice("write", None, {"count": 1}, True) == ""


def test_ddl_and_autocommit_notice_texts():
    assert dbb_tx.query_notice("ddl-autocommit", None, {"count": 0}, False) == "엔진이 바로 커밋했다 — 롤백으로 되돌릴 수 없다"
    assert dbb_tx.query_notice("ddl-autocommit", None, {"count": 0}, True) == (
        "엔진이 바로 커밋했다 — 롤백으로 되돌릴 수 없다 · 앞선 반영 대기도 함께 커밋됐다")
    err = {"message": "exists", "rolled_back": False}
    assert dbb_tx.query_notice("ddl-autocommit", None, {**err, "committed_before": True}, True) == (
        "DDL 은 실패했지만 엔진이 앞선 변경을 이미 커밋했다")
    assert dbb_tx.query_notice("ddl-autocommit", None, {**err, "maybe_committed": True}, True) == (
        "DDL 이 실패했다 — 앞선 변경이 커밋됐는지 엔진이 알려 주지 않아 반영 대기로 둔다")
    assert dbb_tx.query_notice("ddl-autocommit", None, err, False) == ""          # 실패에 「바로 커밋」은 없다
    assert dbb_tx.query_notice("write", None, {"autocommit_reset": True}, False) == "autocommit 이 켜져 있어 다시 껐다"
    assert dbb_tx.query_notice("write", None, {"autocommit_reset": True, "committed_before": True}, True) == (
        "autocommit 이 켜져 있어 다시 껐다 — 앞선 반영 대기는 엔진이 커밋했다")


# ---------------------------------------------------------------- end·내부 롤백·잠금


def test_end_reports_reason_after_auto_rollback(rig):
    rig.write()
    rig.clock.t = 1.1
    assert rig.tx.tick() == ["c1"]
    assert _until(lambda: rig.tx.held() == set())
    rig.tx.state("c1")                                               # 화면이 알림을 먼저 꺼내도 reason 은 남는다
    assert rig.tx.end("c1", "commit")["reason"] == "auto-rollback"
    rig.write()                                                      # 다시 잡히면 지난 까닭은 지운다
    assert rig.tx.end("c1", "commit")["reason"] is None
    assert rig.tx.end("c1", "rollback")["reason"] == "nothing"
    rig.write()
    rig.fakes[-1].die()
    assert _until(lambda: rig.tx.held() == set())
    assert rig.tx.end("c1", "commit")["reason"] == "lost"
    assert rig.tx.end("c3", "commit")["reason"] == "nothing"


def test_rollback_quiet_clears_without_notice(rig):
    rig.write()
    assert rig.tx.rollback_quiet("c1") is True
    assert rig.tx.held() == set()
    st = rig.tx.state("c1")
    assert st["notices"] == [] and st["changes"] == []
    rig.db.make["rollback"] = answer_with(lambda req: fail(req, "끊겼다"), True)
    rig.write()
    assert rig.tx.rollback_quiet("c1") is False


def test_rollback_quiet_timeout_is_false(rig, monkeypatch):
    rig.write()
    monkeypatch.setattr(dbb_tx, "TX_MS", 50)
    rig.db.hold_ops.add("rollback")
    assert rig.tx.rollback_quiet("c1") is False
    assert rig.tx.held() == {"c1"}


def test_drop_forgets_connection(rig):
    rig.write()
    rig.tx.drop("c1")
    assert rig.tx.held() == set() and rig.pending_file() == {}
    assert rig.tx.snapshot() == {"conns": {}}


def test_snapshot_lists_held_and_noticed_plus_asked(rig):
    rig.write("c1")
    snap = rig.tx.snapshot("c5")
    assert set(snap["conns"]) == {"c1", "c5"}
    assert snap["conns"]["c5"] == {"pending": False, "unknown": False, "unknown_since": None, "idle_ms_left": None,
                                   "notices": [], "changes": [], "changes_total": 0}


def test_held_answers_without_the_lock(rig):
    """다리는 `_life` 를 쥔 채 `hold()` 를 부른다 — 잠금이 잡혀 있어도 바로 답해야 서로 막히지 않는다."""
    rig.write()
    got = []
    with rig.tx._lock:
        t = threading.Thread(target=lambda: got.append(rig.tx.held()), daemon=True)
        t.start()
        t.join(1)
    assert got == [{"c1"}]


def test_tick_thread_runs_and_stops(tmp_path):
    clock = Clock()
    seen = []

    class B:
        def call(self, op, **kw):
            seen.append(op)
            return {"id": 1, "ok": True, "result": {}, "tx_pending": False}
    tx = dbb_tx.Tx(lambda: B(), idle_ms=1000, clock=clock, place=str(tmp_path), tick_every=0.01)
    calls = []
    tx.tick = lambda now=None: calls.append(now) or []
    assert _until(lambda: len(calls) >= 2, 1.0)
    tx.stop()
    n = len(calls)
    time.sleep(0.05)
    assert len(calls) <= n + 1
