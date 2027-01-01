"""PC 과부하 알림(이슈 #20886) — 오래갈 때와 메모리가 모자랄 때만 울린다. 표는 설계서 4.6, 글은 시안의 `vectors.json` `rings`."""
import datetime
import json
import os

import pytest

import config
import defaults
import glance
import notifications
import notify
import pushrules
import retract
import selfcheck
import state
import statusbar
import tracker
from helpers import capture_notes

NOW = 2_000_000
STEP = 300
HOT = {"load15_core": 1.62, "psi_mem60": 0.0, "mem_avail_pct": 40.0}
LOW = {"load15_core": 0.6, "psi_mem60": 0.0, "mem_avail_pct": 4.0}
BOTH = {"load15_core": 1.62, "psi_mem60": 0.0, "mem_avail_pct": 4.0}
COOL = {"load15_core": 0.2, "psi_mem60": 0.0, "mem_avail_pct": 50.0}
RINGS = [["이상 · PC 타워 과부하 2시간째", "15분 부하가 코어의 1.6배 · 메모리 60% 씀"],
         ["이상 · PC lg 메모리 96% 씀", "쓸 수 있는 메모리가 4% 남았다 · 15분 부하가 코어의 0.6배"]]      # 시안의 `vectors.json` `rings` 그대로. 발행본에는 `specs/` 가 없어 여기 적는다


def _pc(name, sample, *, ssh="", codes=(), reach=True):
    return {"name": name, "on_mode": "sometimes", "reach": reach, "ssh": ssh, "jobs": "run", "sample": sample,
            "reasons": [{"code": c, "text": c} for c in codes]}


class Rig:
    """5분 점검을 이어 부르며 보낸 것을 모은다. `ok=False` 면 발송이 진다."""

    def __init__(self, monkeypatch):
        self.st, self.t, self.out, self.ok, self.gate = {}, NOW, [], True, ""
        self.shown = True
        monkeypatch.setattr(glance, "shown", lambda conn: self.shown)
        monkeypatch.setattr(notify, "emit_detail", self._emit)

    def _emit(self, kind, title, **kw):
        gate = kw.get("suppress") or self.gate
        self.out.append({"kind": kind, "title": title, "t": self.t, "gate": gate, **kw})
        return self.ok and not gate, gate

    def go(self, *samples, name="lg", rows=None):
        for s in samples:
            self.t += STEP
            data = {"ts": self.t, "pcs": [_pc(name, s)] if rows is None else rows}
            selfcheck.pc_round(self.st, self.t, data)
        return self

    def rang(self):
        """폰에 보낸 제목(머리 그림 글자는 뗀다)."""
        return [n["title"][2:] for n in self.out if n["kind"] == "watch_fail" and n.get("suppress") != "brief"]

    def noted(self):
        return [n["title"][2:] for n in self.out if n.get("suppress") == "brief"]


@pytest.fixture
def rig(monkeypatch):
    return Rig(monkeypatch)


def _set(ring=None, hours=None):
    conn = tracker.connect()
    try:
        if ring:
            tracker.setting_set(conn, "pc.overload_ring", ring)
        if hours:
            tracker.setting_set(conn, "pc.overload_hours", str(hours))
    finally:
        conn.close()


BUSY, TWO, MEM = "PC lg 과부하", "PC lg 과부하 2시간째", "PC lg 메모리 96% 씀"


@pytest.mark.parametrize("ring,shown,over,after,low", [
    ("long", True, [], [TWO], [MEM]),
    ("long", False, [BUSY], [BUSY], [BUSY, MEM]),
    ("every", True, [BUSY], [BUSY], [BUSY, MEM]),
    ("off", True, [], [], []),
])
def test_ring_table(rig, ring, shown, over, after, low):
    """설계서 4.6 표의 네 줄 × 세 칸 — 넘은 때, 2시간이 찬 때, 넘은 뒤 메모리가 두 점검 모자란 때."""
    _set(ring)
    rig.shown = shown
    rig.go(HOT, HOT)
    assert rig.rang() == over and rig.noted() == ([] if over else [BUSY])
    st = json.loads(json.dumps(rig.st))                              # 여기서 둘로 갈린다
    rig.go(*[HOT] * 24)
    assert rig.rang() == after
    rig.st, rig.out = st, [n for n in rig.out if n["t"] <= NOW + 2 * STEP]
    rig.t = NOW + 2 * STEP
    rig.go(BOTH)
    assert rig.rang() == over                                        # 한 번은 아직 아니다
    rig.go(BOTH)
    assert rig.rang() == low


def test_rings_exactly_when_the_hours_are_up(rig):
    _set(hours=1)
    rig.go(*[HOT] * 13)                                               # 굳은 때부터 55분
    assert rig.rang() == []
    rig.go(HOT)
    assert rig.rang() == ["PC lg 과부하 1시간째"]


def test_rings_once_per_overload(rig):
    rig.go(*[HOT] * 74)
    assert rig.rang() == [TWO]


def test_cleared_then_again_counts_from_zero(rig):
    rig.go(*[HOT] * 20).go(COOL, COOL).go(*[HOT] * 25)
    assert rig.rang() == []
    rig.go(HOT)
    assert rig.rang() == [TWO]
    rig.go(COOL, COOL).go(*[HOT] * 26)
    assert rig.rang() == [TWO, TWO]                                   # 새 과부하는 새로 센다


def test_one_dip_is_not_clear(rig):
    rig.go(*[HOT] * 20).go(COOL).go(*[HOT] * 4)
    assert rig.rang() == []
    rig.go(HOT)
    assert rig.rang() == [TWO]


def test_dip_at_the_hour_waits_for_the_next_check(rig):
    rig.go(*[HOT] * 25).go(COOL)
    assert rig.rang() == []                                           # 내려간 값을 들고 「2시간째」라고 하지 않는다
    rig.go(HOT)
    assert rig.rang() == [TWO]


def test_memory_first_rings_memory_text(rig):
    rig.go(LOW, LOW)
    assert rig.rang() == [MEM] and rig.noted() == []
    for ring, shown in (("every", True), ("long", False)):
        _set(ring)
        rig.shown, rig.st, rig.out = shown, {}, []
        rig.go(LOW, LOW, LOW)
        assert rig.rang() == [MEM], ring                              # 처음부터 메모리 글로 한 번만


def test_memory_after_overload_changes_text(rig):
    rig.go(*[HOT] * 26).go(BOTH, BOTH, BOTH)
    assert rig.rang() == [TWO, MEM]
    a, b = [n["dedup"] for n in rig.out if n["kind"] == "watch_fail" and not n.get("suppress")]
    row = {"kind": "watch_fail", "id": 1, "issue_id": None, "title": "x"}
    assert a != b and pushrules.target({**row, "dedup": a}) == pushrules.target({**row, "dedup": b}) == (
        "watch_fail", "watch_fail:pc_busy:lg", None)                  # 폰에서는 뒤 장이 앞 장을 바꿔 쓴다


def test_no_hours_ring_while_memory_is_short(rig):
    rig.go(*[BOTH] * 40)
    assert rig.rang() == [MEM]


def test_overload_that_outlives_memory_still_rings(rig):
    """메모리 글은 메모리가 풀리면 거둔다 — 과부하가 이어지면 그 몫을 제때 울린다."""
    rig.go(BOTH, BOTH).go(*[HOT] * 40)
    assert rig.rang() == [MEM, TWO]
    rig.st, rig.out, rig.shown = {}, [], False
    rig.go(BOTH, BOTH).go(*[HOT] * 40)
    assert rig.rang() == [MEM, BUSY]
    _set("every")
    rig.st, rig.out = {}, []
    rig.go(HOT, HOT, BOTH, BOTH).go(*[HOT] * 40)
    assert rig.rang() == [BUSY, MEM]                                  # 과부하로 이미 울렸다


def test_clock_set_back_does_not_silence(rig):
    rig.go(HOT, HOT)
    rig.t -= 86400
    rig.go(*[HOT] * 26)
    assert rig.rang() == [TWO]


def test_memory_short_again_rings_again(rig):
    """앞 메모리 글은 풀려서 거뒀다 — 다시 모자라면 폰에 선 것이 없다."""
    rig.go(BOTH, BOTH, HOT, BOTH, BOTH)
    assert rig.rang() == [MEM]                                        # 한 점검만 벗어난 것은 풀림이 아니다
    rig.go(HOT, HOT, BOTH, BOTH)
    assert rig.rang() == [MEM, MEM]


def test_phone_leaving_midway_does_not_stay_silent(rig):
    rig.go(*[HOT] * 5)
    assert rig.rang() == []
    rig.shown = False
    rig.go(HOT, HOT)
    assert rig.rang() == [BUSY]


def test_gap_restarts_the_clock(rig):
    rig.go(*[HOT] * 20)
    rig.t += 20 * 60                                                  # 콘솔이 꺼져 있었다
    rig.go(HOT)
    assert rig.st["pc_busy:lg"]["since"] == rig.t
    rig.go(*[HOT] * 23)
    assert rig.rang() == []
    rig.go(HOT)
    assert rig.rang() == [TWO]


def test_unreachable_gap_restarts_the_clock_too(rig):
    rig.go(*[HOT] * 20).go(None, None, None, None)
    rig.go(HOT)                                                       # 셈은 다시 하나부터지만 못 본 동안은 여기서 안다
    assert rig.st["pc_busy:lg"]["since"] == rig.t


def test_short_gap_keeps_the_clock(rig):
    rig.go(*[HOT] * 20)
    since = rig.st["pc_busy:lg"]["since"]
    rig.t += 9 * 60
    rig.go(HOT)
    assert rig.st["pc_busy:lg"]["since"] == since


def test_gap_after_ringing_does_not_ring_again(rig):
    rig.go(*[HOT] * 26)
    rig.t += 3600
    rig.go(*[HOT] * 40)
    assert rig.rang() == [TWO]


def test_removed_pc_leaves_nothing(rig):
    rig.go(*[BOTH] * 3)
    rig.go(COOL, rows=[])
    assert not [k for k in (*rig.st, *rig.st["_streak"], *rig.st.get("_busy", {})) if "lg" in k]


def test_taken_out_pc_does_not_ring(rig):
    rig.go(*[HOT] * 20)
    rig.go(*[HOT] * 20, rows=[_pc("lg", HOT, codes=("off",))])
    assert rig.rang() == []


def test_overload_already_rung_by_the_old_version_is_not_rung_again(rig):
    rig.shown = False
    rig.st = {"pc_busy:lg": {"status": "fail", "since": NOW - 9000}, "_streak": {"pc_busy:lg": {"ok": False, "n": 2}}}
    rig.go(*[HOT] * 30)
    assert rig.rang() == [] and rig.noted() == []


def test_unreadable_phone_list_rings_as_before(rig, monkeypatch):
    def boom(conn):
        raise RuntimeError("no")
    monkeypatch.setattr(glance, "shown", boom)
    rig.go(HOT, HOT)
    assert rig.rang() == [BUSY]
    _set("off")
    assert selfcheck._busy_rule()[0] == "off"


def test_unreadable_settings_ring_as_before(rig, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no")
    monkeypatch.setattr(tracker, "connect", boom)
    rig.go(HOT, HOT)
    assert rig.rang() == [BUSY]


def test_other_pc_checks_unchanged(rig, monkeypatch):
    monkeypatch.setattr(statusbar, "box_name", lambda: "타워")
    down = {**_pc("tower", None, ssh="local", codes=("down",), reach=False), "on_mode": "always"}
    fix = {**_pc("x1", COOL, codes=("agent",)), "on_mode": "always"}
    full = {**_pc("lg", {**COOL, "home_size": 100 << 30, "home_free": 1 << 30}), "jobs": "session"}
    rig.go(COOL, COOL, rows=[down, fix, full])
    assert [(n["title"], n["body"]) for n in rig.out] == [
        ("🔴 PC tower 닿지 않음", "down"), ("🔴 PC x1 손볼 것", "agent"), ("🔴 PC lg 디스크 참", "lg 홈 디스크 99% · 남은 1GB")]
    assert all(not {"suppress", "refs", "dedup", "slot"} & set(n) for n in rig.out)


# ── 글 ───────────────────────────────────────────────────────────────────────────────────────

def _bodies(rig):
    return [(n["title"][2:], n["body"]) for n in rig.out if n["kind"] == "watch_fail"]


def test_ring_texts(monkeypatch):
    """폰에 서는 글 그대로 — 관제소 PC 는 등록 이름이 아니라 `box_name()` 이다."""
    sent = capture_notes(monkeypatch)
    monkeypatch.setattr(glance, "shown", lambda conn: True)
    monkeypatch.setattr(statusbar, "box_name", lambda: "타워")
    st, t = {}, NOW
    for _ in range(26):
        t += STEP
        selfcheck.pc_round(st, t, {"ts": t, "pcs": [_pc("tower", HOT, ssh="local"), _pc("lg", LOW)]})
    got = [[n["title"], n["body"].split("\n")[0]] for n in sent]
    assert sorted(got) == sorted(RINGS) and all(n["url"].endswith("/infra/pc") for n in sent)
    assert "pc_busy:tower" in st and "tower" in st["_busy"]           # 열쇠는 등록 이름 그대로


def test_waiting_text_and_every_title(rig):
    _set("every")
    wait = {"load15_core": 0.9, "psi_mem60": 30.0, "mem_avail_pct": 40.0}
    rig.go(wait, wait)
    assert _bodies(rig) == [(BUSY, "메모리를 기다리느라 늦다 · 15분 부하가 코어의 0.9배 · 메모리 60% 씀")]
    rig.st, rig.out = {}, []
    rig.go({"load15_core": 12.4}, {"load15_core": 12.4})
    assert _bodies(rig) == [(BUSY, "15분 부하가 코어의 12배")]          # 못 잰 메모리는 말하지 않는다


def test_recovery_uses_the_same_name(rig, monkeypatch):
    monkeypatch.setattr(statusbar, "box_name", lambda: "타워")
    for s in (HOT, HOT, COOL, COOL):
        rig.go(s, rows=[_pc("tower", s, ssh="local")])
    assert [n["title"] for n in rig.out if n["kind"] == "watch_ok"] == ["✅ PC 타워 과부하 풀림"]


# ── 알림함 행과 다시 보내기 ──────────────────────────────────────────────────────────────────

def _rows(where="1"):
    conn = tracker.connect()
    try:
        return [dict(r) for r in conn.execute(f"SELECT * FROM notification WHERE {where} ORDER BY id")]
    finally:
        conn.close()


@pytest.fixture
def real(monkeypatch):
    """원장까지 적는 판 — 발송만 기록기다."""
    monkeypatch.setattr(glance, "shown", lambda conn: True)

    class Real:
        st, t, ok, sent = {}, NOW, True, []

        def go(self, *samples):
            for s in samples:
                self.t += STEP
                selfcheck.pc_round(self.st, self.t, {"ts": self.t, "pcs": [_pc("lg", s)]})
    r = Real()
    r.st, r.sent = {}, []
    monkeypatch.setattr(notify, "_dispatch", lambda n: r.sent.append(n["title"]) or r.ok)
    return r


def test_short_overload_stays_in_the_inbox(real):
    real.go(HOT, HOT)
    row, = _rows()
    assert (row["gate"], row["sent"], row["title"]) == ("brief", 0, "🔴 PC lg 과부하") and real.sent == []
    assert notifications.GATE_LABEL["brief"] == "알림함만(과부하 설정)" and "brief" in notify.SUPPRESS_REASONS


def test_failed_publish_retries_three_times_one_row(real):
    real.ok = False
    real.go(*[HOT] * 40)
    assert len(real.sent) == 3 and len(_rows("gate=''")) == 1
    real.go(BOTH, BOTH, BOTH, BOTH, BOTH)                             # 메모리는 다른 소식이라 제 몫을 새로 센다
    assert len(real.sent) == 6 and len(_rows("gate=''")) == 2


def test_failed_publish_then_sent_stops(real):
    real.ok = False
    real.go(*[HOT] * 26)
    real.ok = True
    real.go(HOT, HOT, HOT)
    row, = _rows("gate=''")
    assert len(real.sent) == 2 and row["sent"] == 1


def test_quiet_hours_end_it(real, monkeypatch):
    monkeypatch.setattr(notify, "gate_of", lambda *a, **k: "quiet")
    real.go(*[HOT] * 30)
    assert real.sent == [] and [r["title"] for r in _rows("gate='quiet'")] == ["🔴 PC lg 과부하 2시간째"]
    monkeypatch.setattr(notify, "gate_of", lambda *a, **k: "")
    real.go(*[HOT] * 30)
    assert real.sent == []                                            # 아침에 따로 다시 안 울린다


# ── 거두기 ───────────────────────────────────────────────────────────────────────────────────

def _over(real, later=5):
    """상태 파일을 적고 `later` 초 뒤에 적힌 것으로 둔 다음, 폰에 나간 행마다 해소됐나."""
    state.save(config.SELFCHECK_STATE_PATH, real.st)
    at = datetime.datetime.fromisoformat(_rows()[-1]["at"]).timestamp() + later
    os.utime(config.SELFCHECK_STATE_PATH, (at, at))
    conn = tracker.connect()
    try:
        return {r["title"][2:]: retract.resolved(conn, r, notify._now(), {}) for r in _rows("kind='watch_fail' AND sent=1")}
    finally:
        conn.close()


def test_long_ring_is_cleared_when_over(real):
    real.go(*[HOT] * 26)
    assert _over(real) == {TWO: False}
    real.go(COOL)
    assert _over(real) == {TWO: False}
    real.go(COOL)
    assert _over(real) == {TWO: True}


def test_memory_ring_is_cleared_when_memory_ok(real):
    real.go(*[HOT] * 26)
    real.go(BOTH, BOTH)
    assert _over(real) == {TWO: False, MEM: False}
    real.go(HOT, HOT)
    assert _over(real) == {TWO: False, MEM: True}                     # 과부하는 이어진다
    real.go(COOL, COOL)
    assert _over(real) == {TWO: True, MEM: True}


def test_every_ring_stays(real):
    _set("every")
    real.go(HOT, HOT, COOL, COOL)
    assert _over(real) == {BUSY: False}


def test_ring_of_a_removed_pc_is_cleared(real):
    real.go(*[HOT] * 26)
    real.t += STEP
    selfcheck.pc_round(real.st, real.t, {"ts": real.t, "pcs": [_pc("x1", COOL)]})
    assert _over(real) == {TWO: True}


def test_state_older_than_the_ring_clears_nothing(real):
    """울린 그 점검의 상태가 파일에 적히기 전에는 모른다."""
    real.go(*[HOT] * 26)
    real.st = {"pc_busy:lg": {"status": "ok", "since": 1}}
    assert _over(real, later=0) == {TWO: False} and _over(real) == {TWO: True}
    with open(config.SELFCHECK_STATE_PATH, "w", encoding="utf-8") as f:
        f.write("{")
    conn = tracker.connect()
    try:
        assert retract.resolved(conn, _rows("sent=1")[0], notify._now(), {}) is False
    finally:
        conn.close()


# ── 설정 화면 ────────────────────────────────────────────────────────────────────────────────

def test_settings_rows(monkeypatch):
    import settings_page
    say = "한눈 알림에 PC 를 보이는 폰이 없어 지금은 넘을 때마다 울린다"
    conn = tracker.connect()
    try:
        assert defaults.get(conn, "pc.overload_ring") == "long" and defaults.get(conn, "pc.overload_hours") == "2"
        ring = settings_page.row_html(conn, "pc.overload_ring")
        assert "「오래갈 때만」이어도 메모리를 95% 넘게 쓰면 바로 울린다" in ring and say in ring            # 켠 폰이 없다
        assert " hidden" not in settings_page.row_html(conn, "pc.overload_hours").split(">", 1)[0]
        monkeypatch.setattr(glance, "shown", lambda conn: True)
        assert say not in settings_page.row_html(conn, "pc.overload_ring")
        monkeypatch.setattr(glance, "shown", lambda conn: False)
        for ring in ("every", "off"):
            tracker.setting_set(conn, "pc.overload_ring", ring)
            assert say not in settings_page.row_html(conn, "pc.overload_ring")
            assert " hidden" in settings_page.row_html(conn, "pc.overload_hours").split(">", 1)[0]
    finally:
        conn.close()
