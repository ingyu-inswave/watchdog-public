"""사람이 직접 띄운 세션의 자동 정리(이슈 #20055) — 일을 마치고 하루 조용하면 멈춘다.

관제소가 띄운 세션의 15분 유예는 `test_session_sweep.py` 가 잰다. 여기는 등록부 행을 손으로 넣는다."""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import config
import dispatch
import sessguard
import instowner
import tracker

# 진짜 함수 — 통합 시험이 `World` 의 대역을 걷고 다시 건다(대역은 fixture 가 건다).
_REAL_OWNED = tracker.owned_bg_ids
_REAL_FOREIGN = instowner.foreign_owned

BG = "aaaaaaaa"
T0 = dt.datetime.now().replace(microsecond=0)


def _at(hours):
    return (T0 + dt.timedelta(hours=hours)).isoformat(timespec="seconds")


class World:
    def __init__(self, path):
        self.path = path
        self.agents, self.regs, self.tmux, self.owned, self.stops = {}, {}, [], set(), []
        self.reg_fail = False
        self.foreign = set()        # 다른 벌 원장(이슈 #20204) — 예외 객체면 그것을 던진다

    def foreign_owned(self, days=7, home=None):
        if isinstance(self.foreign, Exception):
            raise self.foreign
        return set(self.foreign)

    def put(self, bg=BG, *, idle_h=-5, state="done", kind="background", **reg):
        self.agents[bg] = {"id": bg, "sid": bg + "-x", "name": f"이름 {bg}", "kind": kind, "cwd": "~",
                           "state": state, "status": ""}
        ms = int((T0 + dt.timedelta(hours=idle_h)).timestamp() * 1000)
        self.regs[bg] = {"bg": bg, "sid": bg + "-x", "status": "idle", "status_at": ms, "spare": False, **reg}

    def registry(self):
        if self.reg_fail:
            raise sessguard.RegistryError("못 읽음")
        return [dict(r) for r in self.regs.values()]

    def stop(self, bg):
        self.stops.append(bg)
        del self.agents[bg], self.regs[bg]
        return True, "stopped"

    def tick(self, hours):
        return batch.sweep_finished(_at(hours))

    def free(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)["free"]


@pytest.fixture
def w(tmp_path, monkeypatch):
    w = World(str(tmp_path / "sweep-state.json"))
    monkeypatch.setattr(batch, "SWEEP_STATE_PATH", w.path)
    monkeypatch.setattr(batch, "SWEEP_KEEP_DIR", str(tmp_path / "sweep-keep"))
    monkeypatch.setattr(dispatch, "agents", lambda: [dict(a) for a in w.agents.values()])
    monkeypatch.setattr(dispatch, "tmux_sessions", lambda: w.tmux)
    monkeypatch.setattr(dispatch, "stop_session", w.stop)
    monkeypatch.setattr(sessguard, "registry_rows", w.registry)
    monkeypatch.setattr(tracker, "owned_bg_ids", lambda conn, days=7: w.owned)
    # 다른 벌 원장은 진짜 HOME 의 벌 목록을 읽는다 — 시험은 대역으로 막는다(통합 시험만 진짜를 다시 건다)
    monkeypatch.setattr(instowner, "foreign_owned", w.foreign_owned)
    monkeypatch.setattr(config, "INSTANCE", "")
    return w


def _events():
    conn = tracker.connect()
    try:
        return [dict(r) for r in conn.execute("SELECT bg_id, detail FROM session_event WHERE kind='cleanup'")]
    finally:
        conn.close()


def test_stops_after_a_quiet_day_and_says_why(w):
    w.put()
    w.tick(0)
    w.tick(23.9)
    assert w.stops == []
    assert w.tick(24)[0] == 1 and w.stops == [BG]
    (ev,) = _events()
    assert ev["bg_id"] == BG and f"이름 {BG}" in ev["detail"]
    assert "직접 띄운 세션" in ev["detail"] and "24시간 동안 조용해서" in ev["detail"]


def test_first_tick_after_deploy_stops_nothing(w):
    """이미 며칠 쉰 세션도 처음 본 때부터 잰다 — 옛 박제(`seen` 만 있다)를 읽어도 같다."""
    with open(w.path, "w", encoding="utf-8") as f:
        json.dump({"seen": {BG: _at(-72)}}, f)
    w.put(idle_h=-72)
    w.tick(0)
    assert w.stops == [] and w.free() == {BG: _at(0)}


def test_work_between_ticks_restarts_the_day(w):
    """tick 은 두 번 다 `done` 을 봤지만 그 사이에 일하고 다시 끝났다."""
    w.put()
    w.tick(0)
    w.put(idle_h=20)
    w.tick(24)
    w.tick(43.9)
    assert w.stops == []
    w.tick(44)
    assert w.stops == [BG]


def test_work_seen_by_a_tick_restarts_the_day(w):
    w.put()
    w.tick(0)
    w.put(state="working", status="busy", idle_h=10)
    w.tick(10)
    assert w.free() == {}
    w.put(idle_h=11)
    w.tick(11)
    w.tick(34.9)
    assert w.stops == []
    w.tick(35)
    assert w.stops == [BG]


@pytest.mark.parametrize("kw", [
    {"state": "working"}, {"state": "blocked"}, {"state": ""}, {"kind": "interactive"},
    {"status": "busy"}, {"status": "waiting"}, {"status": "shell"}, {"status": ""},
    {"spare": True}, {"status_at": 0}])
def test_never_stops(w, kw):
    w.put(**kw)
    w.tick(0)
    w.tick(100)
    assert w.stops == [] and w.free() == {}


def test_no_registry_row_is_unknown(w):
    w.put()
    w.regs.clear()
    w.tick(0)
    w.tick(100)
    assert w.stops == []


def test_open_window_protects(w):
    w.put()
    w.tmux = [{"name": f"cc-{BG}", "created": "1", "attached": False}]
    w.tick(0)
    w.tick(100)
    assert w.stops == []


def test_keep_marker_protects(w):
    os.makedirs(batch.SWEEP_KEEP_DIR)
    open(os.path.join(batch.SWEEP_KEEP_DIR, BG), "w").close()
    w.put()
    w.tick(0)
    w.tick(100)
    assert w.stops == []


def test_keep_column_older_than_the_owned_window_still_protects(w):
    """관제소가 띄우고 살려 둔 세션이 7일이 지나 `owned_bg_ids` 에서 빠져도 살려 둠은 남는다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "살려 둠", size="M")
        tracker.add_session(conn, iid, "t", "", BG)
        conn.execute("UPDATE issue_session SET keep=1, created='2020-01-01T00:00:00' WHERE issue_id=?", (iid,))
        conn.commit()
    finally:
        conn.close()
    w.put()
    w.tick(0)
    w.tick(100)
    assert w.stops == []


def test_registry_failure_skips_only_the_direct_sessions(w):
    w.put()
    w.put("bbbbbbbb")
    w.owned = {"bbbbbbbb"}
    w.tick(0)
    w.reg_fail = True
    n, summary = w.tick(25)
    assert n == 1 and w.stops == ["bbbbbbbb"] and "등록부 조회 실패" in summary
    assert w.free() == {BG: _at(0)}
    w.reg_fail = False
    w.tick(25.2)
    assert w.stops == ["bbbbbbbb", BG]


def test_a_message_right_before_the_stop_saves_the_session(w, monkeypatch):
    w.put()
    w.tick(0)
    reads = []

    def registry():
        reads.append(1)
        if len(reads) == 2:
            w.regs[BG]["status"] = "busy"
        return w.registry()
    monkeypatch.setattr(sessguard, "registry_rows", registry)
    assert w.tick(25)[0] == 0 and w.stops == [] and len(reads) == 2


def test_the_two_clocks_do_not_mix(w):
    """관제소 세션이 되면 그때부터 15분을 잰다 — 직접 띄운 세션으로 잰 시간을 물려받지 않는다."""
    w.put()
    w.tick(0)
    w.owned = {BG}
    w.tick(10)
    assert w.stops == [] and w.free() == {}
    w.tick(10.3)
    assert w.stops == [BG] and _events()[0]["detail"] == f"자동 1개: {BG}"


# ---------- 여러 벌(이슈 #20204 판 3 작업 2) ----------

FOREIGN = "cccccccc"


def test_default_instance_leaves_other_instance_sessions(w):
    """① 기본 벌 — 다른 벌 원장에 든 하루 조용한 세션은 손 세션으로 치지 않는다. 손 세션은 그대로 꺼진다."""
    w.put()
    w.put(FOREIGN)
    w.foreign = {FOREIGN}
    w.tick(0)
    assert w.free() == {BG: _at(0)}
    n, summary = w.tick(25)
    assert n == 1 and w.stops == [BG] and "실패" not in summary
    w.tick(100)
    assert w.stops == [BG]


def test_default_instance_owner_error_skips_direct_sessions(w):
    """② 다른 벌 원장을 못 읽으면 손 세션 몫을 접는다 — 관제소 발사분은 그대로 15분 정리."""
    w.put()
    w.put("bbbbbbbb")
    w.owned = {"bbbbbbbb"}
    w.tick(0)
    w.foreign = instowner.OwnerError("pub: 깨진 DB")
    n, summary = w.tick(25)
    assert n == 1 and w.stops == ["bbbbbbbb"]
    assert "다른 벌 발사 이력 조회 실패 — 직접 띄운 세션은 건너뜀: pub: 깨진 DB" in summary
    assert w.free() == {BG: _at(0)}          # 박제는 그대로 — 다시 읽히면 잰 시간이 이어진다
    w.foreign = set()
    w.tick(25.2)
    assert w.stops == ["bbbbbbbb", BG]


def test_named_instance_never_sweeps_direct_sessions(w, monkeypatch):
    """③ 이름 있는 벌은 손 세션을 돌지 않는다(손 세션은 기본 벌 몫) — 실패 줄 없이. 이 벌 원장의 끝난 세션은 15분 정리."""
    monkeypatch.setattr(config, "INSTANCE", "pub")
    w.foreign = AssertionError("이름 있는 벌은 다른 벌 원장을 읽지 않는다")
    w.put()
    w.put("bbbbbbbb")
    w.owned = {"bbbbbbbb"}
    w.tick(0)
    w.tick(0.1)
    assert w.stops == []
    n, summary = w.tick(0.3)
    assert n == 1 and w.stops == ["bbbbbbbb"] and "실패" not in summary
    w.tick(100)
    assert w.stops == ["bbbbbbbb"]


def _ledger(path, ids):
    conn = tracker.connect(str(path))
    try:
        for bg in ids:
            conn.execute("INSERT INTO bg_launch(bg_id, at, via) VALUES (?,?,?)", (bg, tracker._now(), "test"))
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def two(tmp_path, monkeypatch, w):
    """진짜 `instowner.foreign_owned` — 가짜 HOME 의 벌 목록(`pub` → `<tmp>/pub-root`)과 pub 원장(FOREIGN).
    이 벌(기본 벌) 원장은 conftest 의 임시 `tracker.DB_PATH` 다."""
    home = tmp_path / "home"
    dflt = home / ".watchdog"
    dflt.mkdir(parents=True)
    (dflt / "site.toml").write_text("[console]\nport = 8097\n", encoding="utf-8")
    pub = tmp_path / "pub-root"
    pub.mkdir()
    lst = home / ".config" / "watchdog" / "instances.toml"
    lst.parent.mkdir(parents=True)
    lst.write_text(config.instances.dump({"pub": {"root": str(pub), "deploy_dir": str(tmp_path / "pub-dep"),
                                                   "port": 8098}}), encoding="utf-8")
    _ledger(pub / "tracker.db", [FOREIGN])
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("WATCHDOG_HOME", raising=False)
    monkeypatch.setattr(tracker, "owned_bg_ids", _REAL_OWNED)
    monkeypatch.setattr(instowner, "foreign_owned", _REAL_FOREIGN)
    return {"home": home, "pub": pub, "list": lst}


def test_real_foreign_owned_spares_pub_ledger(w, two):
    """통합 — 기본 벌 하루 정리가 pub DB 원장의 세션을 손 세션 후보에서 뺀다."""
    w.put()
    w.put(FOREIGN)
    w.tick(0)
    assert w.free() == {BG: _at(0)}
    n, summary = w.tick(25)
    assert n == 1 and w.stops == [BG] and "실패" not in summary
    assert sorted(os.listdir(two["pub"])) == ["tracker.db"]      # 다른 벌 DB 에 곁 파일을 안 만든다


def test_no_instance_list_is_unchanged(w, two):
    """④ 벌 목록이 없는 기본 벌 — 진짜 `foreign_owned` 가 빈 집합이라 지금처럼 하루 조용한 손 세션은 모두 꺼진다."""
    two["list"].unlink()
    w.put()
    w.put(FOREIGN)
    w.tick(0)
    n, summary = w.tick(25)
    assert n == 2 and sorted(w.stops) == sorted([BG, FOREIGN]) and summary == f"2개 정리({' '.join(w.stops)})"
