"""정지 확인·인계 잠금·자동 발사 앞 가드(이슈 #841 spec 9.2·9.3)."""
import datetime as dt
import types

import pytest

import notify
import sessguard
import tracker
from helpers import write_session

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"
SID_B = "bbbbbbbb-1111-4222-8333-944455556666"
SID_Z = "zzzzzzzz-1111-4222-8333-944455556666"
SID_C = "cccccccc-1111-4222-8333-944455556666"
SID_D = "dddddddd-1111-4222-8333-944455556666"


@pytest.fixture
def reg(monkeypatch):
    alive = {}
    monkeypatch.setattr(sessguard, "proc_start", alive.get)
    return sessguard.root(), alive


class Stopper:
    """stop(bg) 가짜 — 부르면 기록하고, kill=True 면 그 pid 를 죽인다."""

    def __init__(self, alive, pids, said=True, kill=True):
        self.alive, self.pids, self.said, self.kill, self.calls = alive, pids, said, kill, []

    def __call__(self, bg):
        self.calls.append(bg)
        if self.kill:
            self.alive.pop(self.pids[bg], None)
        return self.said, ("stopped" if self.said else "No job matching")


def ticking_clock(step=5.0):
    """부를 때마다 `step` 초씩 가는 시계 — 대기 상한 테스트가 실제로 자지 않게 한다."""
    t = [0.0]

    def clock():
        t[0] += step
        return t[0]
    return clock


def started_plus(conn, seconds, iid=None):
    """열린 잠금(가장 오래된 것)이 시작하고 `seconds` 초 지난 시각 — `now=` 로 넘긴다."""
    t0 = dt.datetime.fromisoformat(tracker.leases_open(conn, iid)[0]["started"])
    return (t0 + dt.timedelta(seconds=seconds)).isoformat(timespec="seconds")


def _own(conn, *bgs):
    """관제소가 띄운 세션으로 원장(`bg_launch` — `tracker.owned_bg_ids` 의 정본)에 올린다. 잠금
    정리는 이런 옛 세대에만 정지를 보내고, 사람이 띄운 옛 세대에는 알림만 보낸다(PF-T4b)."""
    for bg in bgs:
        assert tracker.bg_launch_add(conn, bg, via="test")


def _new_gen_lives(reg, sid=SID_B, pid=12):
    """인계 잠금의 새 세대를 레지스트리에 산 것으로 둔다. 정지·알림은 새 세대가 살아 있을 때의
    규칙이다 — 새 세대가 120초가 지나도 없으면 잠금만 닫고 옛 세대는 그대로 둔다(fix round 1)."""
    root, alive = reg
    write_session(root, sid, pid=pid)
    alive[pid] = "100"


# ── stop_confirm ─────────────────────────────────────────────────────────

def test_stop_confirm_waits_until_the_registry_drops_it(reg):
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    stop = Stopper(alive, {"aaaaaaaa": 11})
    assert sessguard.stop_confirm("aaaaaaaa", stop=stop, sleep=lambda s: None) == (True, "정지 확인")
    assert stop.calls == ["aaaaaaaa"]


def test_stop_confirm_gives_up_after_the_wait(reg):
    """`clock` 이 부를 때마다 5초씩 가므로 셋째 확인에서 15초를 넘는다."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    stop = Stopper(alive, {"aaaaaaaa": 11}, kill=False)
    ok, why = sessguard.stop_confirm("aaaaaaaa", stop=stop, sleep=lambda s: None,
                                     clock=ticking_clock())
    assert not ok and "15초" in why


def test_stop_confirm_trusts_the_registry_over_the_output(reg):
    """`claude stop` 이 「No job」이라 해도 이미 사라졌으면 멈춘 것이다."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    stop = Stopper(alive, {"aaaaaaaa": 11}, said=False)       # alive 에 없다 = 이미 죽음
    assert sessguard.stop_confirm("aaaaaaaa", stop=stop, sleep=lambda s: None)[0] is True


def test_stop_confirm_fails_fast_when_stop_denies_and_it_lives(reg):
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    stop = Stopper(alive, {"aaaaaaaa": 11}, said=False, kill=False)
    ok, why = sessguard.stop_confirm("aaaaaaaa", stop=stop, sleep=lambda s: None)
    assert not ok and "멈췄다고 하지 않았다" in why


def test_stop_confirm_only_watches_its_own_session(reg):
    """다른 세션이 레지스트리에 남아 있어도, 멈추려던 세션이 사라졌으면 멈춘 것이다."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    write_session(root, SID_B, pid=12)
    alive[11] = alive[12] = "100"
    stop = Stopper(alive, {"aaaaaaaa": 11})
    assert sessguard.stop_confirm("aaaaaaaa", stop=stop, sleep=lambda s: None) == (True, "정지 확인")


def test_stop_confirm_treats_a_raising_stop_as_denied(reg):
    """ssh 시간 초과처럼 `stop` 이 예외를 던져도 밖으로 안 새고, 살아 있으면 못 멈춘 것이다."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"

    def boom(bg):
        raise TimeoutError("ssh timed out")
    ok, why = sessguard.stop_confirm("aaaaaaaa", stop=boom, sleep=lambda s: None)
    assert not ok and "멈췄다고 하지 않았다" in why and "ssh timed out" in why


def test_stop_confirm_refuses_when_the_registry_cannot_be_read():
    """못 물어봤으면 멈췄는지 모른다 — 멈춘 것으로 치지 않는다."""
    def boom():
        raise sessguard.RegistryError("읽기 실패")
    ok, why = sessguard.stop_confirm("aaaaaaaa", stop=lambda bg: (True, "stopped"),
                                     registry=boom, sleep=lambda s: None)
    assert not ok and "레지스트리" in why and "읽기 실패" in why


def test_stop_confirm_resolves_its_defaults_at_call_time(reg, monkeypatch):
    """대기 상한·`sleep`·시계는 `None` 으로 받고 부를 때 푼다 — 함수 기본 인자로 얼리면 테스트의
    monkeypatch 가 안 따라와서 실제로 15초를 잔다."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    slept = []
    monkeypatch.setattr(sessguard, "STOP_WAIT_S", 10)
    monkeypatch.setattr(sessguard, "time", types.SimpleNamespace(
        sleep=slept.append, monotonic=ticking_clock()))
    stop = Stopper(alive, {"aaaaaaaa": 11}, kill=False)
    ok, why = sessguard.stop_confirm("aaaaaaaa", stop=stop)
    assert not ok and "10초" in why and slept == [0.5]


def test_stop_confirm_with_no_wait_checks_once(reg):
    """`wait_s=0` 은 기본값으로 바뀌지 않고 「기다리지 않는다」다."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    slept = []
    stop = Stopper(alive, {"aaaaaaaa": 11}, kill=False)
    ok, why = sessguard.stop_confirm("aaaaaaaa", stop=stop, wait_s=0, sleep=slept.append,
                                     clock=ticking_clock())
    assert not ok and why.startswith("0초") and slept == []


# ── open_lease · resolve_leases ──────────────────────────────────────────

def test_open_lease_records_the_row_and_a_log_line(conn):
    iid = tracker.create(conn, "판", size="M")
    lid = sessguard.open_lease(conn, iid, "continue", "aaaaaaaa", "bbbbbbbb")
    [row] = tracker.leases_open(conn, iid)
    assert (row["id"], row["kind"], row["old_bg"], row["new_bg"]) == (
        lid, "continue", "aaaaaaaa", "bbbbbbbb")
    assert any("[인계 잠금] continue — aaaaaaaa → bbbbbbbb" in r["text"]
               for r in tracker.logs(conn, iid))


def test_resolve_closes_when_the_old_generation_is_gone(conn, reg):
    iid = tracker.create(conn, "판", size="M")
    assert sessguard.open_lease(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    assert sessguard.resolve_leases(conn) == [f"#{iid} 잠금 닫음"]
    assert tracker.leases_open(conn) == []
    assert any("[인계 잠금] 닫음" in r["text"] for r in tracker.logs(conn, iid))


def test_resolve_stops_after_120s_once_and_alerts_60s_after_the_stop_once(conn, reg):
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    iid = tracker.create(conn, "판", size="M")
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    _own(conn, "aaaaaaaa")                                       # 관제소가 띄운 옛 세대
    _new_gen_lives(reg)                                          # 새 세대 bbbbbbbb 도 산다

    def at(s):
        return started_plus(conn, s)
    stop = Stopper(alive, {"aaaaaaaa": 11}, kill=False)
    alerts = []
    kw = dict(stop=stop, alert=lambda L, why: alerts.append(why))
    assert sessguard.resolve_leases(conn, now=at(60), **kw) == []
    assert sessguard.resolve_leases(conn, now=at(121), **kw) == [f"#{iid} 옛 세대 aaaaaaaa 정지 보냄"]
    assert sessguard.resolve_leases(conn, now=at(150), **kw) == []           # 한 번만 보낸다
    # 정지 뒤 59초 — 알림의 잣대는 인계 시작 180초가 아니라 정지다
    assert sessguard.resolve_leases(conn, now=at(180), **kw) == []
    out = sessguard.resolve_leases(conn, now=at(181), **kw)                   # 정지 뒤 60초
    assert out == [f"#{iid} 사람에게 알림"] and len(alerts) == 1
    assert sessguard.resolve_leases(conn, now=at(400), **kw) == []           # 한 번만 알린다
    assert stop.calls == ["aaaaaaaa"] and tracker.leases_open(conn)            # 잠금은 둔다


def _stuck_lease(conn, reg):
    """관제소가 띄운 옛 세대 aaaaaaaa 가 정지를 받고도 안 죽는 인계 잠금 — (iid, 정지 가짜, 알림 기록,
    resolve 인자). 새 세대 bbbbbbbb(pid 12)는 산다."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    iid = tracker.create(conn, "판", size="M")
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    _own(conn, "aaaaaaaa")
    _new_gen_lives(reg)
    stop, alerts = Stopper(alive, {"aaaaaaaa": 11}, kill=False), []
    return iid, alive, stop, alerts, dict(stop=stop, alert=lambda L, why: alerts.append(why))


def test_resolve_sends_only_the_stop_when_the_first_cleanup_is_late(conn, reg):
    """첫 정리가 늦어 이미 180초를 넘었어도 그 라운드에는 정지만 보낸다 — 방금 정지를 보낸 세션을 두고
    「손으로 정지하라」고 사람을 부르지 않는다(5분 점검이면 첫 정리가 흔히 이 꼴이다)."""
    iid, alive, stop, alerts, kw = _stuck_lease(conn, reg)
    out = sessguard.resolve_leases(conn, now=started_plus(conn, 300), **kw)
    assert out == [f"#{iid} 옛 세대 aaaaaaaa 정지 보냄"]
    assert stop.calls == ["aaaaaaaa"] and alerts == []


def test_resolve_alerts_once_60s_after_the_stop_if_the_old_generation_lives(conn, reg):
    iid, alive, stop, alerts, kw = _stuck_lease(conn, reg)
    sessguard.resolve_leases(conn, now=started_plus(conn, 300), **kw)         # 정지만 보낸다
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 359), **kw) == []   # 정지 뒤 59초
    assert alerts == []
    out = sessguard.resolve_leases(conn, now=started_plus(conn, 360), **kw)           # 정지 뒤 60초
    assert out == [f"#{iid} 사람에게 알림"] and len(alerts) == 1
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 900), **kw) == []   # 한 번만 알린다
    assert stop.calls == ["aaaaaaaa"] and tracker.leases_open(conn)           # 정지도 한 번, 잠금은 둔다


def test_resolve_closes_without_alerting_when_the_stop_took(conn, reg):
    """정지가 먹어 옛 세대가 사라졌으면 60초가 지났어도 잠금만 닫고 사람을 부르지 않는다."""
    iid, alive, stop, alerts, kw = _stuck_lease(conn, reg)
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 300), **kw) == [
        f"#{iid} 옛 세대 aaaaaaaa 정지 보냄"]
    alive.pop(11)                                                            # 정지가 먹었다
    out = sessguard.resolve_leases(conn, now=started_plus(conn, 400), **kw)
    assert out == [f"#{iid} 잠금 닫음"] and alerts == [] and tracker.leases_open(conn) == []


def test_resolve_never_stops_an_old_generation_the_console_did_not_launch(conn, reg):
    """관제소가 띄우지 않은 옛 세대(사람 터미널 — `bin/issue-followup` 은 대화형 세션 id 를 caller 로
    보낸다)에는 정지를 보내지 않는다(spec 9.2). 잠금 시작 180초가 지나도 살아 있으면 사람에게 한 번
    알린다 — `stop_sent_at` 은 비운 채 `alerted_at` 만 찍고, 잠금은 둔다."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    iid = tracker.create(conn, "판", size="M")
    tracker.lease_add(conn, iid, "continue", "aaaaaaaa", "bbbbbbbb")    # aaaaaaaa: 원장에 없다
    _new_gen_lives(reg)
    stop, alerts = Stopper(alive, {"aaaaaaaa": 11}), []
    kw = dict(stop=stop, alert=lambda L, why: alerts.append(why))
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 121), **kw) == []   # 정지 없음
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 179), **kw) == []
    out = sessguard.resolve_leases(conn, now=started_plus(conn, 180), **kw)
    assert out == [f"#{iid} 사람에게 알림"]
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 900), **kw) == []   # 한 번만
    [L] = tracker.leases_open(conn)
    assert stop.calls == [] and L["stop_sent_at"] is None and L["alerted_at"]
    assert len(alerts) == 1 and "aaaaaaaa" in alerts[0] and "손으로 정지하라" in alerts[0]


def test_resolve_stops_only_the_old_generations_the_console_launched(conn, reg):
    """한 정리 안에서도 관제소가 띄운 옛 세대(원장 — `tracker.owned_bg_ids`)는 정지를 받고, 사람이
    띄운 옛 세대는 같은 나이여도 알림만 받는다."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    write_session(root, SID_B, pid=12)
    alive[11] = alive[12] = "100"
    iid = tracker.create(conn, "판", size="M")
    _own(conn, "aaaaaaaa")
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "cccccccc")       # 관제소가 띄운 옛 세대
    tracker.lease_add(conn, iid, "continue", "bbbbbbbb", "dddddddd")    # 사람 터미널
    _new_gen_lives(reg, SID_C, 13)
    _new_gen_lives(reg, SID_D, 14)
    stop, alerts = Stopper(alive, {"aaaaaaaa": 11, "bbbbbbbb": 12}, kill=False), []
    out = sessguard.resolve_leases(conn, stop=stop, now=started_plus(conn, 300),
                                   alert=lambda L, why: alerts.append(L["old_bg"]))
    assert out == [f"#{iid} 옛 세대 aaaaaaaa 정지 보냄", f"#{iid} 사람에게 알림"]
    assert stop.calls == ["aaaaaaaa"] and alerts == ["bbbbbbbb"]


def _coord_leases(conn, reg, n=3, owned=True):
    """조정자 세대 교체가 남기는 꼴 — 옛 세대 aaaaaaaa 하나가 열린 조정 이슈 n개에 coord 잠금을 하나씩 쥔다
    (새 세대 bbbbbbbb 는 산다). (이슈 번호들, 정지 가짜, 알림 받은 이슈들, resolve 인자)."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    if owned:
        _own(conn, "aaaaaaaa")
    _new_gen_lives(reg)
    iids = [tracker.create(conn, f"조정 {k}", size="L", tags="조정") for k in range(n)]
    for iid in iids:
        tracker.lease_add(conn, iid, "coord", "aaaaaaaa", "bbbbbbbb")
    stop, alerts = Stopper(alive, {"aaaaaaaa": 11}, kill=False), []
    return iids, stop, alerts, dict(stop=stop, alert=lambda L, why: alerts.append(L["issue_id"]))


def test_one_old_generation_holding_many_leases_gets_one_stop_and_one_alert(conn, reg):
    """PF-T3d — 세대 교체는 열린 조정 이슈마다 coord 잠금을 남겨 옛 세대 하나가 잠금을 여럿 쥔다. 정지와 알림은
    잠금이 아니라 옛 세대에 가는 것이라 한 정리에 옛 세대마다 한 번이고, 그 옛 세대의 잠금 전부에 표가 함께
    찍힌다 — 잠금마다 보내면 막힌 옛 조정자 하나에 알림이 N번 간다."""
    iids, stop, alerts, kw = _coord_leases(conn, reg)
    out = sessguard.resolve_leases(conn, now=started_plus(conn, 121), **kw)
    assert out == [f"#{iids[0]} 옛 세대 aaaaaaaa 정지 보냄"] and stop.calls == ["aaaaaaaa"]
    assert [bool(L["stop_sent_at"]) for L in tracker.leases_open(conn)] == [True] * 3
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 150), **kw) == []
    out = sessguard.resolve_leases(conn, now=started_plus(conn, 181), **kw)     # 정지 뒤 60초
    assert out == [f"#{iids[0]} 사람에게 알림"] and alerts == [iids[0]]
    assert [bool(L["alerted_at"]) for L in tracker.leases_open(conn)] == [True] * 3
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 900), **kw) == []
    assert stop.calls == ["aaaaaaaa"] and alerts == [iids[0]] and len(tracker.leases_open(conn)) == 3


def test_one_human_old_generation_holding_many_leases_gets_one_alert(conn, reg):
    """관제소 밖 옛 세대도 옛 세대 단위다 — 정지는 없고, 180초가 지나면 알림 한 번이 잠금 전부에 찍힌다."""
    iids, stop, alerts, kw = _coord_leases(conn, reg, owned=False)
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 179), **kw) == []
    out = sessguard.resolve_leases(conn, now=started_plus(conn, 181), **kw)
    assert out == [f"#{iids[0]} 사람에게 알림"] and alerts == [iids[0]] and stop.calls == []
    assert [(bool(L["alerted_at"]), L["stop_sent_at"]) for L in tracker.leases_open(conn)] \
        == [(True, None)] * 3
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 900), **kw) == []
    assert alerts == [iids[0]]


def test_an_issue_scoped_cleanup_stamps_the_old_generation_on_every_issue(conn, reg):
    """`check_start` 는 그 이슈의 잠금만 정리한다(`iid=`) — 거기서 보낸 정지·알림의 표도 같은 옛 세대의 다른
    이슈 잠금에 찍혀야 5분 점검이 같은 옛 세대에 또 보내지 않는다."""
    iids, stop, alerts, kw = _coord_leases(conn, reg)
    out = sessguard.resolve_leases(conn, iid=iids[1], now=started_plus(conn, 121), **kw)
    assert out == [f"#{iids[1]} 옛 세대 aaaaaaaa 정지 보냄"]
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 150), **kw) == []     # 전체 점검
    assert stop.calls == ["aaaaaaaa"]
    out = sessguard.resolve_leases(conn, iid=iids[2], now=started_plus(conn, 181), **kw)
    assert out == [f"#{iids[2]} 사람에게 알림"]
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 900), **kw) == []
    assert alerts == [iids[2]]


def test_each_old_generation_still_gets_its_own_stop(conn, reg):
    """묶음은 옛 세대마다다 — 같은 정리 안에서 다른 옛 세대의 잠금은 따로 정지를 받는다."""
    iids, stop, alerts, kw = _coord_leases(conn, reg, n=2)
    root, alive = reg
    write_session(root, SID_C, pid=13)
    alive[13] = "100"
    _own(conn, "cccccccc")
    other = tracker.create(conn, "남의 판", size="M")
    tracker.lease_add(conn, other, "relay", "cccccccc", "bbbbbbbb")
    stop.pids["cccccccc"] = 13
    out = sessguard.resolve_leases(conn, now=started_plus(conn, 121), **kw)
    assert out == [f"#{iids[0]} 옛 세대 aaaaaaaa 정지 보냄", f"#{other} 옛 세대 cccccccc 정지 보냄"]
    assert stop.calls == ["aaaaaaaa", "cccccccc"]


@pytest.mark.parametrize("origin", ["launch", "attach"], ids=["owned", "human"])
def test_resolve_closes_without_stopping_when_the_new_generation_never_came_up(conn, reg, origin):
    """새 세대가 120초가 지나도 레지스트리에 없으면(기동 중 죽음) 옛 세대를 끄지도 알리지도 않고 잠금만
    닫는다 — 끄면 그 이슈에 아무도 없다(handoff-relay 의 STOP-SKIPPED 와 같은 판단). 옛 세대가 관제소가
    띄운 것(launch)이든 사람이 붙인 것(attach)이든 같다. 120초 전에는 새 세대가 아직 뜨는 중일 수 있어
    둔다. 닫은 뒤에도 옛 세대는 그 이슈의 산 세션이라 다른 시작은 계속 거절된다."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"                                   # 옛 세대만 산다 — 새 세대 bbbbbbbb 는 없다
    iid = tracker.create(conn, "판", size="M")
    if origin == "launch":
        tracker.add_session(conn, iid, "lbl", SID_A, "aaaaaaaa")
    else:
        tracker.attach_session(conn, iid, "aaaaaaaa", {"sid": SID_A}, origin="attach")
    assert ("aaaaaaaa" in tracker.owned_bg_ids(conn)) == (origin == "launch")
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    stop, alerts = Stopper(alive, {"aaaaaaaa": 11}), []
    kw = dict(stop=stop, alert=lambda L, why: alerts.append(why))
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 119), **kw) == []
    out = sessguard.resolve_leases(conn, now=started_plus(conn, 120), **kw)
    assert out == [f"#{iid} 잠금 닫음(새 세대 없음)"]
    assert tracker.leases_open(conn) == [] and stop.calls == [] and alerts == [] and 11 in alive
    assert any("새 세대가 살아 있지 않아 잠금을 닫는다 — 옛 세대는 그대로" in r["text"]
               for r in tracker.logs(conn, iid))
    v = sessguard.check_start(conn, iid)
    assert not v.ok and "aaaaaaaa(쉬는 중)" in v.reason


def test_resolve_closes_without_alerting_when_the_new_generation_dies_after_the_stop(conn, reg):
    """정지를 보낸 뒤 새 세대가 죽었으면 60초가 지나도 사람을 부르지 않고 잠금만 닫는다."""
    iid, alive, stop, alerts, kw = _stuck_lease(conn, reg)
    assert sessguard.resolve_leases(conn, now=started_plus(conn, 121), **kw) == [
        f"#{iid} 옛 세대 aaaaaaaa 정지 보냄"]
    alive.pop(12)                                                  # 새 세대가 죽었다
    out = sessguard.resolve_leases(conn, now=started_plus(conn, 181), **kw)
    assert out == [f"#{iid} 잠금 닫음(새 세대 없음)"] and alerts == []
    assert stop.calls == ["aaaaaaaa"] and tracker.leases_open(conn) == []


def test_resolve_does_nothing_when_the_registry_fails(conn):
    tracker.lease_add(conn, tracker.create(conn, "판", size="M"), "relay",
                      "aaaaaaaa", "bbbbbbbb")

    def boom():
        raise sessguard.RegistryError("x")
    out = sessguard.resolve_leases(conn, registry=boom)
    assert out and "레지스트리" in out[0] and tracker.leases_open(conn)


def test_resolve_closes_an_overdue_lease_without_stopping_or_alerting(conn, reg):
    """옛 세대가 이미 없으면 얼마나 묵었든 닫기만 한다 — 없는 세션에 정지를 보내지 않는다."""
    iid = tracker.create(conn, "판", size="M")
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    stop, alerts = Stopper({}, {}), []
    out = sessguard.resolve_leases(conn, stop=stop, alert=lambda L, why: alerts.append(why),
                                   now=started_plus(conn, 400))
    assert out == [f"#{iid} 잠금 닫음"] and stop.calls == [] and alerts == []


def test_resolve_handles_each_lease_on_its_own(conn, reg):
    """열린 잠금이 여럿이면 각각 따로 본다 — 사라진 옛 세대의 잠금은 모두 닫고 산 쪽은 둔다."""
    root, alive = reg
    write_session(root, SID_B, pid=12)
    alive[12] = "100"                                            # bbbbbbbb 만 산다
    iid = tracker.create(conn, "판", size="M")
    for old, new in (("aaaaaaaa", "bbbbbbbb"), ("bbbbbbbb", "cccccccc"), ("dddddddd", "eeeeeeee")):
        tracker.lease_add(conn, iid, "relay", old, new)
    assert sessguard.resolve_leases(conn) == [f"#{iid} 잠금 닫음"] * 2
    assert [L["old_bg"] for L in tracker.leases_open(conn)] == ["bbbbbbbb"]


def test_resolve_scopes_to_the_issue(conn, reg):
    a = tracker.create(conn, "판 A", size="M")
    b = tracker.create(conn, "판 B", size="M")
    tracker.lease_add(conn, a, "relay", "aaaaaaaa", "bbbbbbbb")
    tracker.lease_add(conn, b, "relay", "cccccccc", "dddddddd")
    assert sessguard.resolve_leases(conn, iid=a) == [f"#{a} 잠금 닫음"]
    assert [L["issue_id"] for L in tracker.leases_open(conn)] == [b]


def test_resolve_swallows_a_failing_stop_and_a_failing_alert(conn, reg):
    """정지 ssh 가 죽어도 알림이 실패해도 정리는 끝까지 간다 — 한 번 찍은 표는 다시 보내지 않는다."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    iid = tracker.create(conn, "판", size="M")
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    _own(conn, "aaaaaaaa")
    _new_gen_lives(reg)
    calls = []

    def boom(*args):
        calls.append(args)
        raise OSError("ssh")
    out = sessguard.resolve_leases(conn, stop=boom, alert=boom, now=started_plus(conn, 181))
    assert len(out) == 1 and len(calls) == 1                                  # 정지 라운드 — 알림은 없다
    out = sessguard.resolve_leases(conn, stop=boom, alert=boom, now=started_plus(conn, 241))
    assert len(out) == 1 and len(calls) == 2                                  # 정지 뒤 60초 — 알림
    out = sessguard.resolve_leases(conn, stop=boom, alert=boom, now=started_plus(conn, 900))
    assert out == [] and len(calls) == 2


def test_the_default_alert_reaches_the_notification_ledger(conn, reg):
    """`alert=` 를 안 주면 `launch_blocked` 알림이 원장에 선다 — 알림 실패는 정리가 삼키므로
    기본 경로는 따로 잰다."""
    root, alive = reg
    write_session(root, SID_A, pid=11)
    alive[11] = "100"
    iid = tracker.create(conn, "판", size="M")
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    _own(conn, "aaaaaaaa")
    _new_gen_lives(reg)
    stop = Stopper(alive, {"aaaaaaaa": 11}, kill=False)
    sessguard.resolve_leases(conn, stop=stop, now=started_plus(conn, 121))     # 정지
    assert notify.recent(conn, kind="launch_blocked") == []
    sessguard.resolve_leases(conn, stop=stop, now=started_plus(conn, 181))     # 정지 뒤 60초 — 알림
    [row] = notify.recent(conn, kind="launch_blocked")
    assert row["issue_id"] == iid and f"#{iid}" in row["title"]
    assert row["url"].endswith(f"/issues/{iid}") and "aaaaaaaa" in row["body"]
    assert notify.row_lane(row) == "alert"            # 인계 잠금이 안 풀리는 것은 이상 갈래(이슈 #20415 판 3)


# ── check_start 의 잠금 정리 ─────────────────────────────────────────────

def test_check_start_resolves_the_issue_leases_first(conn, reg):
    """옛 세대가 이미 사라졌으면 잠금이 닫히고 시작이 통과한다."""
    iid = tracker.create(conn, "판", size="M")
    tracker.lease_add(conn, iid, "continue", "aaaaaaaa", "bbbbbbbb")
    assert sessguard.check_start(conn, iid).ok
    assert tracker.leases_open(conn, iid) == []


def test_check_start_hands_its_arguments_to_the_lease_cleanup(conn):
    """그 이슈의 잠금만, 받은 `registry`·`stop`·`alert`·`now` 로 정리한다."""
    iid = tracker.create(conn, "판", size="M")
    other = tracker.create(conn, "남의 판", size="M")
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    tracker.lease_add(conn, other, "relay", "cccccccc", "dddddddd")        # 옛 세대가 없다
    _own(conn, "aaaaaaaa")                                                  # 관제소가 띄운 옛 세대

    def rows():
        return [{"sid": SID_A, "bg": "aaaaaaaa", "pid": 11, "status": "idle", "sock": ""},
                {"sid": SID_B, "bg": "bbbbbbbb", "pid": 12, "status": "busy", "sock": ""}]  # 새 세대
    stop, alerts = Stopper({}, {}, kill=False), []
    v = sessguard.check_start(conn, iid, registry=rows, stop=stop, now=started_plus(conn, 121, iid))
    assert not v.ok and "인계 중" in v.reason and stop.calls == ["aaaaaaaa"]
    v = sessguard.check_start(conn, iid, registry=rows, stop=stop, now=started_plus(conn, 181, iid),
                              alert=lambda L, why: alerts.append(why))
    assert not v.ok and len(alerts) == 1 and stop.calls == ["aaaaaaaa"]
    assert [L["issue_id"] for L in tracker.leases_open(conn)] == [iid, other]  # 남의 잠금은 그대로


# ── clear_for_launch ─────────────────────────────────────────────────────

def _add_live(conn, reg, iid, sid, pid, status="idle", origin="launch"):
    """이슈에 세션 하나를 묶고 레지스트리에 산 것으로 둔다 — origin 이 launch 면 관제소가 띄운 것이다."""
    root, alive = reg
    if origin == "launch":
        tracker.add_session(conn, iid, "lbl", sid, sid[:8])
    else:
        tracker.attach_session(conn, iid, sid[:8], {"sid": sid}, origin=origin)
    write_session(root, sid, pid=pid, status=status)
    alive[pid] = "100"


def _bound_live(conn, reg, status="idle"):
    iid = tracker.create(conn, "판", size="M")
    _add_live(conn, reg, iid, SID_A, 11, status)
    return iid, reg[1]


def test_clear_for_launch_stops_an_idle_owned_session(conn, reg):
    iid, alive = _bound_live(conn, reg)
    stop = Stopper(alive, {"aaaaaaaa": 11})
    ok, why = sessguard.clear_for_launch(conn, iid, owned={"aaaaaaaa"}, stop=stop)
    assert ok and stop.calls == ["aaaaaaaa"]
    assert any("[정지 후 발사]" in r["text"] for r in tracker.logs(conn, iid))


def test_clear_for_launch_refuses_a_human_session(conn, reg):
    iid, alive = _bound_live(conn, reg)
    stop = Stopper(alive, {"aaaaaaaa": 11})
    ok, why = sessguard.clear_for_launch(conn, iid, owned=set(), stop=stop)
    assert not ok and stop.calls == [] and "쉬는 중" in why


def test_clear_for_launch_refuses_a_busy_session(conn, reg):
    iid, alive = _bound_live(conn, reg, status="busy")
    stop = Stopper(alive, {"aaaaaaaa": 11})
    ok, why = sessguard.clear_for_launch(conn, iid, owned={"aaaaaaaa"}, stop=stop)
    assert not ok and stop.calls == [] and "일하는 중" in why


def test_clear_for_launch_refuses_when_the_stop_does_not_take(conn, reg):
    iid, alive = _bound_live(conn, reg)
    stop = Stopper(alive, {"aaaaaaaa": 11}, kill=False)
    slept = []
    ok, why = sessguard.clear_for_launch(conn, iid, owned={"aaaaaaaa"}, stop=stop, wait_s=10,
                                         sleep=slept.append, clock=ticking_clock())
    assert not ok and "멈추지 못했다" in why
    assert "10초" in why and slept == [0.5]                    # 대기 인자가 정지 확인까지 넘어간다


def test_clear_for_launch_confirms_the_stop_in_the_registry_it_was_given(conn):
    """정지 확인도 받은 `registry` 로 한다 — 그 레지스트리에 아직 산 것으로 보이면 멈추지 못한 것이다."""
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "lbl", SID_A, "aaaaaaaa")

    def rows():
        return [{"sid": SID_A, "bg": "aaaaaaaa", "pid": 11, "status": "idle", "sock": ""}]
    stop = Stopper({}, {}, kill=False)
    ok, why = sessguard.clear_for_launch(conn, iid, owned={"aaaaaaaa"}, stop=stop, registry=rows,
                                         sleep=lambda s: None, clock=ticking_clock())
    assert not ok and "멈추지 못했다" in why and stop.calls == ["aaaaaaaa"]


def test_clear_for_launch_passes_an_issue_nobody_lives_on(conn, reg):
    iid = tracker.create(conn, "판", size="M")
    stop = Stopper({}, {})
    assert sessguard.clear_for_launch(conn, iid, stop=stop) == (True, "")
    assert stop.calls == []


def test_clear_for_launch_does_not_count_or_stop_the_caller(conn, reg):
    """호출한 세션 자신은 센 것도 정지할 것도 아니다(합격선 안 이어가기가 자기 이슈에 새 세대를 띄운다)."""
    iid, alive = _bound_live(conn, reg)
    stop = Stopper(alive, {"aaaaaaaa": 11})
    ok, why = sessguard.clear_for_launch(conn, iid, "aaaaaaaa", owned={"aaaaaaaa"}, stop=stop)
    assert (ok, why) == (True, "") and stop.calls == []


def test_clear_for_launch_refuses_while_a_lease_is_open(conn, reg):
    """인계 잠금이 열린 동안에는 옛 세대가 쉬는 관제소 세션이어도 정지해 지나가지 않는다 — 인계는
    잠금 정리의 몫이다."""
    iid, alive = _bound_live(conn, reg)
    tracker.lease_add(conn, iid, "continue", "aaaaaaaa", "bbbbbbbb")
    _new_gen_lives(reg)
    stop = Stopper(alive, {"aaaaaaaa": 11}, kill=False)
    ok, why = sessguard.clear_for_launch(conn, iid, owned={"aaaaaaaa"}, stop=stop)
    assert not ok and "인계 중" in why and stop.calls == []
    # 120초가 지나면 잠금 정리가 옛 세대 정지를 한 번 보낸다 — 그래도 이 호출은 거절이다
    ok, why = sessguard.clear_for_launch(conn, iid, owned={"aaaaaaaa"}, stop=stop,
                                         now=started_plus(conn, 121, iid))
    assert not ok and "인계 중" in why and stop.calls == ["aaaaaaaa"]


def test_clear_for_launch_refuses_when_the_registry_cannot_be_read(conn):
    iid = tracker.create(conn, "판", size="M")
    stop = Stopper({}, {})

    def boom():
        raise sessguard.RegistryError("읽기 실패")
    ok, why = sessguard.clear_for_launch(conn, iid, owned=set(), stop=stop, registry=boom)
    assert not ok and "레지스트리" in why and stop.calls == []


def test_clear_for_launch_stops_every_idle_owned_session(conn, reg):
    iid, alive = _bound_live(conn, reg)
    _add_live(conn, reg, iid, SID_B, 12)
    stop = Stopper(alive, {"aaaaaaaa": 11, "bbbbbbbb": 12})
    ok, why = sessguard.clear_for_launch(conn, iid, owned={"aaaaaaaa", "bbbbbbbb"}, stop=stop)
    assert ok and sorted(stop.calls) == ["aaaaaaaa", "bbbbbbbb"]
    log = next(r["text"] for r in tracker.logs(conn, iid) if "[정지 후 발사]" in r["text"])
    assert "aaaaaaaa" in log and "bbbbbbbb" in log


def test_clear_for_launch_stops_nothing_when_any_one_is_refused(conn, reg):
    """한 세션이라도 일하는 중이면 쉬는 다른 세션도 정지하지 않는다 — 거절할 거면 아무것도 건드리지 않는다."""
    iid, alive = _bound_live(conn, reg, status="busy")         # aaaaaaaa: 일하는 중, 먼저 묶임
    _add_live(conn, reg, iid, SID_B, 12)                       # bbbbbbbb: 쉬는 중, 나중에 묶여 먼저 센다
    stop = Stopper(alive, {"aaaaaaaa": 11, "bbbbbbbb": 12})
    ok, why = sessguard.clear_for_launch(conn, iid, owned={"aaaaaaaa", "bbbbbbbb"}, stop=stop)
    assert not ok and "일하는 중" in why and stop.calls == []


def test_clear_for_launch_asks_the_tracker_which_sessions_are_ours(conn, reg):
    """`owned` 를 안 주면 `tracker.owned_bg_ids` 가 가른다 — 관제소가 발사한 세션만 정지하고 지나간다."""
    iid, alive = _bound_live(conn, reg)                        # launch 로 묶인 쉬는 세션
    stop = Stopper(alive, {"aaaaaaaa": 11})
    assert sessguard.clear_for_launch(conn, iid, stop=stop) == (True, "stopped")
    assert stop.calls == ["aaaaaaaa"]
    human = tracker.create(conn, "사람 판", size="M")
    _add_live(conn, reg, human, SID_B, 12, origin="attach")    # 사람이 띄워 붙인 쉬는 세션
    ok, why = sessguard.clear_for_launch(conn, human, stop=stop)
    assert not ok and "쉬는 중" in why and stop.calls == ["aaaaaaaa"]


def test_clear_for_launch_refuses_when_a_session_matched_only_by_sid_outlives_the_stop(conn, reg):
    """정지 확인(`stop_confirm`)은 bg id 로만 본다. DB 의 bg id 와 레지스트리 jobId 가 어긋나
    sessionId 로만 이어진 산 세션은 그 확인이 「사라졌다」고 해도 살아 있다 — 정지 뒤
    `check_start` 를 다시 재서 거절한다."""
    root, alive = reg
    iid = tracker.create(conn, "판", size="M")
    # DB 의 bg id 는 zzzzzzzz 인데 레지스트리 jobId 는 aaaaaaaa 다(sessionId 는 같다)
    tracker.add_session(conn, iid, "lbl", SID_A, "zzzzzzzz")
    write_session(root, SID_A, pid=11)       # sessionId 로만 이어진 쉬는 세션 — 정지 뒤에도 산다
    write_session(root, SID_Z, pid=12)       # jobId 가 zzzzzzzz — `claude stop zzzzzzzz` 가 죽이는 쪽
    alive[11] = alive[12] = "100"
    stop = Stopper(alive, {"zzzzzzzz": 12})  # 정지는 성공을 말하고 그 pid 는 사라진다
    ok, why = sessguard.clear_for_launch(conn, iid, owned={"zzzzzzzz"}, stop=stop)
    assert not ok and "이 이슈에 산 세션이 있다" in why and "zzzzzzzz(쉬는 중)" in why
    assert stop.calls == ["zzzzzzzz"]
    logs = [r["text"] for r in tracker.logs(conn, iid) if "[정지 후 발사]" in r["text"]]
    assert logs == []                        # 거절인데 「정지 확인」을 남기지 않는다


def test_clear_for_launch_with_a_caller_stops_nobody_and_refuses_other_live_sessions(conn, reg):
    """호출한 세션이 있는 발사(합격선 안 이어가기 — 인계)는 호출자 자신만 살아 있을 때 허용한다(spec 9.3,
    9.2 표 relay 줄). 쉬는 관제소 세션이 따로 있어도 정지하지 않고 거절한다 — 정지 후 발사는 caller 가
    빈 자동 발사에만 쓴다."""
    iid, alive = _bound_live(conn, reg, status="busy")   # aaaaaaaa: 호출한 세션
    _add_live(conn, reg, iid, SID_B, 12)                 # bbbbbbbb: 쉬는 관제소 세션
    stop = Stopper(alive, {"bbbbbbbb": 12})
    owned = {"aaaaaaaa", "bbbbbbbb"}
    ok, why = sessguard.clear_for_launch(conn, iid, "aaaaaaaa", owned=owned, stop=stop)
    assert not ok and "이 이슈에 산 세션이 있다" in why and "bbbbbbbb(쉬는 중)" in why
    assert stop.calls == [] and 12 in alive              # 가짜 정지는 한 번도 안 불리고 bbbbbbbb 는 산다
    assert not any("[정지 후 발사]" in r["text"] for r in tracker.logs(conn, iid))


def test_clear_for_launch_with_a_caller_refuses_under_an_open_lease(conn, reg):
    """새 세대 bbbbbbbb 가 다음 인계를 시작해도 옛 세대 aaaaaaaa 가 안 멎었으면 「인계 중」 거절이다."""
    iid, alive = _bound_live(conn, reg)                  # aaaaaaaa: 옛 세대(쉬는 관제소 세션)
    _add_live(conn, reg, iid, SID_B, 12)                 # bbbbbbbb: 새 세대 — 호출자
    tracker.lease_add(conn, iid, "continue", "aaaaaaaa", "bbbbbbbb")
    stop = Stopper(alive, {"aaaaaaaa": 11, "bbbbbbbb": 12})
    owned = {"aaaaaaaa", "bbbbbbbb"}
    ok, why = sessguard.clear_for_launch(conn, iid, "bbbbbbbb", owned=owned, stop=stop)
    assert not ok and "인계 중" in why and stop.calls == []


def _handed_off_and_back(conn, reg, status="idle", kind="relay"):
    """닫힌 인계 잠금(aaaaaaaa → bbbbbbbb)의 옛 세대 aaaaaaaa 가 다시 살아 있다(이슈 #1384 — 데몬이 이어 깨웠다).
    bbbbbbbb 는 일하는 새 세대이자 다음 인계의 호출자다."""
    iid, alive = _bound_live(conn, reg, status=status)   # aaaaaaaa: 넘겨준 옛 세대
    _add_live(conn, reg, iid, SID_B, 12, status="busy", origin="inherit")
    tracker.lease_mark(conn, tracker.lease_add(conn, iid, kind, "aaaaaaaa", "bbbbbbbb"), "closed_at")
    return iid, alive


def test_clear_for_launch_with_a_caller_stops_a_handed_off_generation_that_came_back(conn, reg):
    """넘겨준 옛 세대가 쉬는 관제소 세션으로 되살아나 있으면 정지를 확인하고 인계를 통과시킨다(이슈 #1384).
    고치기 전에는 「산 세션이 있다」 거절이었고, 거절당한 세션은 사람이 올 때까지 기다렸다."""
    iid, alive = _handed_off_and_back(conn, reg)
    stop = Stopper(alive, {"aaaaaaaa": 11})
    ok, why = sessguard.clear_for_launch(conn, iid, "bbbbbbbb", owned={"aaaaaaaa", "bbbbbbbb"}, stop=stop)
    assert (ok, why) == (True, "stopped") and stop.calls == ["aaaaaaaa"] and 11 not in alive
    assert any("[정지 후 인계]" in r["text"] and "aaaaaaaa" in r["text"] for r in tracker.logs(conn, iid))


@pytest.mark.parametrize("status,owned,kind", [
    ("busy", {"aaaaaaaa", "bbbbbbbb"}, "relay"),    # 일하는 중이면 넘겨준 세대여도 멈추지 않는다
    ("idle", {"bbbbbbbb"}, "relay"),                # 사람이 띄운 세션은 자동으로 멈추지 않는다(spec 9.2)
    ("idle", {"aaaaaaaa", "bbbbbbbb"}, "coord"),    # 조정자 세대 교체는 이 예외 밖이다
])
def test_clear_for_launch_with_a_caller_keeps_refusing_outside_the_handed_off_exception(conn, reg, status,
                                                                                         owned, kind):
    iid, alive = _handed_off_and_back(conn, reg, status=status, kind=kind)
    stop = Stopper(alive, {"aaaaaaaa": 11})
    ok, why = sessguard.clear_for_launch(conn, iid, "bbbbbbbb", owned=owned, stop=stop)
    assert not ok and "이 이슈에 산 세션이 있다" in why and "aaaaaaaa" in why
    assert stop.calls == [] and 11 in alive


def test_clear_for_launch_with_a_caller_stops_nobody_when_a_never_handed_off_session_also_lives(conn, reg):
    """넘겨준 세대 말고 넘겨준 적 없는 쉬는 관제소 세션이 함께 살아 있으면 누구도 멈추지 않고 거절이다."""
    iid, alive = _handed_off_and_back(conn, reg)
    _add_live(conn, reg, iid, SID_C, 13)                 # cccccccc: 인계와 무관한 쉬는 관제소 세션
    stop = Stopper(alive, {"aaaaaaaa": 11, "cccccccc": 13})
    ok, why = sessguard.clear_for_launch(conn, iid, "bbbbbbbb",
                                         owned={"aaaaaaaa", "bbbbbbbb", "cccccccc"}, stop=stop)
    assert not ok and "cccccccc" in why and stop.calls == []


def test_clear_for_launch_budget_caps_the_wait_and_stops_sending_when_spent(conn, reg):
    """시간 예산(handoff-relay 허가 — relay-guard 가 15초에 끊는다)은 기다림을 남은 시간으로 자르고, 바닥나면
    남은 세션에 정지를 보내지 않고 거절한다(이슈 #1384 리뷰). 답이 끊기면 알림 없이 「못 물어봄」이 되기 때문이다."""
    iid, alive = _handed_off_and_back(conn, reg)
    tracker.lease_mark(conn, tracker.lease_add(conn, iid, "relay", "cccccccc", "bbbbbbbb"), "closed_at")
    _add_live(conn, reg, iid, SID_C, 13)                 # cccccccc: 앞 회차에 넘겨준 또 다른 옛 세대
    stop = Stopper(alive, {"aaaaaaaa": 11, "cccccccc": 13})    # 정지는 먹지만 시계가 6초씩 간다
    ok, why = sessguard.clear_for_launch(conn, iid, "bbbbbbbb", owned={"aaaaaaaa", "bbbbbbbb", "cccccccc"},
                                         stop=stop, budget_s=10, sleep=lambda s: None,
                                         clock=ticking_clock(step=6.0))
    assert not ok and len(stop.calls) == 1                # 첫 정지가 예산을 다 써 둘째에는 정지를 보내지 않는다
    assert "10초 안에 정지를 다 확인하지 못했다" in why


def test_clear_for_launch_refuses_when_a_handoff_starts_during_the_stop(conn, reg):
    """정지를 보내는 사이 다른 쪽이 인계를 시작해 잠금이 열렸으면, 정지가 확인돼도 다시 재서
    거절한다 — 거절 사유가 산 세션이 아니라 잠금이어도 같다."""
    iid, alive = _bound_live(conn, reg)                  # aaaaaaaa: 쉬는 관제소 세션
    write_session(reg[0], "dddddddd-1111-4222-8333-944455556666", pid=13)
    alive[13] = "100"                                    # dddddddd: 잠금의 옛 세대, 이 이슈 세션은 아니다

    class Racing(Stopper):
        def __call__(self, bg):
            out = super().__call__(bg)
            # 정지하는 사이 인계가 시작됐다
            tracker.lease_add(conn, iid, "relay", "dddddddd", "eeeeeeee")
            return out
    stop = Racing(alive, {"aaaaaaaa": 11})
    ok, why = sessguard.clear_for_launch(conn, iid, owned={"aaaaaaaa"}, stop=stop)
    assert not ok and "인계 중" in why and stop.calls == ["aaaaaaaa"]
    assert not any("[정지 후 발사]" in r["text"] for r in tracker.logs(conn, iid))
