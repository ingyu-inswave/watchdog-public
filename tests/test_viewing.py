"""대화 면을 보는 중이면 새 결정의 폰 알림을 미룬다(이슈 #20173) — `viewing` 의 표시·판정·미룸과 그것을 부르는 세 자리
(첫 결정 알림 `batch.push_new_decision`, 묶음 깨우기 `batch.wake_quiet_decisions`, 콘솔 `POST /issues/<id>/talk/seen`).

시각은 `now=` 로 준다(파일 공유·쓰기 간격). 미룸 타이머는 가짜(`timer_factory`)라 시험이 직접 울린다 — 진짜로 기다리지 않는다.
발송은 `notify._dispatch` 를 갈아 세기만 한다."""
import datetime
import json
import os
import types

import pytest

import batch
import console
import issues
import notify
import teamapply
import tracker
import viewing
from helpers import LiveConsole

DECISION = ("[결정 필요] 보는 중 시험 — 배경 한 줄 — 1) 가 — 가가 2) 나 — 나나 (권장, 이유) · "
            "기본값(답 없으면): 없음 — 기다린다")
NOON = datetime.date.today().isoformat() + "T12:00:00"


class _Timer:
    """`threading.Timer` 대역 — 걸린 것을 쌓기만 하고, 시험이 `ring()` 으로 울린다."""
    made = []

    def __init__(self, sec, fn):
        self.sec, self.fn, self.daemon, self.started, self.cancelled = sec, fn, False, False, False
        _Timer.made.append(self)

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def ring(self):
        self.fn()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    _Timer.made = []
    viewing.reset()
    monkeypatch.setattr(viewing, "timer_factory", _Timer)
    yield
    viewing.reset()


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(notify, "_dispatch", lambda note: (out.append(note["title"]), True)[1])
    # 조용시간 없음 — 시험이 언제 돌든 첫 알림이 게이트에 안 막힌다
    monkeypatch.setattr(notify, "load_pref",
                        lambda conn, user=None: dict(notify.DEFAULTS, quiet_from="00:00", quiet_to="00:00"))
    return out


@pytest.fixture
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _ledger(conn):
    return [(r["gate"], r["sent"]) for r in conn.execute(
        "SELECT gate, sent FROM notification WHERE kind='decision' ORDER BY id")]


def _left(monkeypatch):
    """화면을 떠났다 — 신선한 창을 음수로 두면 어느 표시도 보는 중이 아니다."""
    monkeypatch.setattr(viewing, "FRESH_SEC", -1)


# ── 표시와 판정 ───────────────────────────────────────────────────────────────

def test_mark_then_seen_within_fresh_window():
    assert viewing.seen(5, now=1000) is False
    viewing.mark(5, now=1000)
    assert viewing.seen(5, now=1030) is True
    assert viewing.seen(5, now=1031) is False
    assert viewing.seen(6, now=1000) is False           # 다른 이슈는 안 본다


def test_another_process_reads_the_file():
    """배치는 따로 도는 프로세스다 — 콘솔 메모리를 비워도(다른 프로세스 흉내) 파일로 본다."""
    viewing.mark(5, now=1000)
    assert os.path.dirname(viewing.path()) == os.path.dirname(tracker.DB_PATH)
    viewing.reset()
    assert viewing.seen(5, now=1010) is True
    assert viewing.seen(5, now=1031) is False


def test_file_is_written_at_most_once_per_gap():
    viewing.mark(5, now=1000)
    viewing.mark(5, now=1005)                            # 간격 안 — 메모리만
    assert json.load(open(viewing.path()))["5"] == 1000
    assert viewing.seen(5, now=1034) is True             # 메모리가 늦은 시각을 든다
    viewing.reset()
    assert viewing.seen(5, now=1034) is False            # 파일만 보면 1000 이다
    viewing.mark(5, now=1011)                            # 간격을 넘었다 — 파일에도
    assert json.load(open(viewing.path()))["5"] == 1011


def test_old_entries_are_pruned_and_a_broken_file_is_survived():
    with open(viewing.path(), "w") as f:
        json.dump({"9": 1000 - viewing.KEEP_SEC - 1, "8": 999}, f)
    viewing.mark(5, now=1000)
    assert json.load(open(viewing.path())) == {"8": 999, "5": 1000}
    with open(viewing.path(), "w") as f:
        f.write("{")
    viewing.reset()
    assert viewing.seen(5, now=1000) is False           # 못 읽으면 보는 중이 아니다(알림이 나가는 쪽)
    viewing.mark(5, now=1000)
    assert json.load(open(viewing.path())) == {"5": 1000}


# ── 미룸 ─────────────────────────────────────────────────────────────────────

def _decision(conn, title="보는 중 이슈"):
    iid = tracker.create(conn, title, size="S")
    did = tracker.add_decision(conn, iid, title="고를 것", body="b", options=["가", "나"])
    return iid, did


def test_defer_keeps_one_timer_rearms_while_seen_and_fires_after_leaving(conn, monkeypatch):
    iid, did = _decision(conn)
    fired = []
    viewing.mark(iid)
    assert viewing.defer(did, iid, lambda: fired.append(did)) is True
    assert viewing.defer(did, iid, lambda: fired.append("둘째")) is False
    assert len(_Timer.made) == 1 and _Timer.made[0].sec == viewing.RECHECK_SEC and _Timer.made[0].daemon
    _Timer.made[0].ring()                                # 아직 보는 중 — 다시 건다
    assert fired == [] and len(_Timer.made) == 2 and viewing.pending() == [did]
    _left(monkeypatch)
    _Timer.made[1].ring()
    assert fired == [did] and viewing.pending() == []


def test_defer_stops_when_answered_and_swallows_errors(conn, monkeypatch, capsys):
    iid, did = _decision(conn)
    fired = []
    viewing.defer(did, iid, lambda: fired.append(did))
    tracker.answer_decision(conn, did, answer="가", answer_opt=1, by="user")
    _left(monkeypatch)
    _Timer.made[0].ring()
    assert fired == [] and len(_Timer.made) == 1         # 답한 결정은 다시 걸지도 않는다
    _iid2, did2 = _decision(conn, "다른 이슈")
    viewing.defer(did2, _iid2, lambda: 1 / 0)
    _Timer.made[1].ring()                                # 타이머 스레드에서 던지지 않는다
    assert "[viewing]" in capsys.readouterr().err


def test_deferred_alert_is_dropped_when_the_issue_closes(conn, sent, monkeypatch):
    """보는 중에 미룬 결정 — 사람이 그 화면에서 이슈를 닫고 떠나면 닫힌 이슈 이름으로 폰에 가지 않는다(화면 폼 닫기는 결정을
    열린 채 둔다)."""
    iid = tracker.create(conn, "닫힐 이슈", size="S")
    viewing.mark(iid)
    issues.handle_log(iid, {"text": [DECISION], "back": [""]})
    did = tracker.decisions(conn, iid)[0]["id"]
    tracker.update(conn, iid, state="done")
    assert tracker.get_decision(conn, did)["state"] == "open"
    _left(monkeypatch)
    _Timer.made[-1].ring()
    assert sent == [] and _ledger(conn) == [("seen", 0)]
    assert tracker.get_decision(conn, did)["notified_at"] is None
    assert viewing.pending() == []


# ── 첫 결정 알림 ─────────────────────────────────────────────────────────────

def test_new_decision_while_viewing_waits_then_rings_once_after_leaving(conn, sent, monkeypatch):
    iid = tracker.create(conn, "보는 중 이슈", size="S")
    viewing.mark(iid)
    issues.handle_log(iid, {"text": [DECISION], "back": [""]})
    did = tracker.decisions(conn, iid)[0]["id"]
    assert sent == []
    assert _ledger(conn) == [("seen", 0)]               # 「왜 안 왔나」의 답 — 사유 `seen` 한 줄
    assert tracker.get_decision(conn, did)["notified_at"] is None   # 자동 확정 기한이 아직 안 돈다
    assert viewing.pending() == [did]
    viewing.mark(iid)
    _Timer.made[-1].ring()                               # 계속 보는 중 — 원장에 줄을 더 쌓지 않는다
    assert sent == [] and _ledger(conn) == [("seen", 0)]
    _left(monkeypatch)
    _Timer.made[-1].ring()
    assert len(sent) == 1 and sent[0].startswith(f"답 필요 · #{iid}")      # 꼴 손질(판 3) — 그림 글자 없는 갈래 머리
    assert _ledger(conn) == [("seen", 0), ("", 1)]
    assert tracker.get_decision(conn, did)["notified_at"]
    assert viewing.pending() == []


def test_new_decision_on_an_unviewed_issue_rings_at_once(conn, sent):
    seen_iid = tracker.create(conn, "보는 이슈", size="S")
    iid = tracker.create(conn, "안 보는 이슈", size="S")
    viewing.mark(seen_iid)
    issues.handle_log(iid, {"text": [DECISION], "back": [""]})
    assert len(sent) == 1 and _ledger(conn) == [("", 1)] and _Timer.made == []
    assert tracker.get_decision(conn, tracker.decisions(conn, iid)[0]["id"])["notified_at"]


def test_seen_gate_has_a_label_and_is_not_a_send_failure(conn, sent):
    """`seen` 줄은 알림함에 「보는 중」으로 서고, 발송 상태 띠(못 보낸 행)에 안 세고, 폰 상태 카드의 할 일(시스템 게이트)도 아니다."""
    import notifications
    import retract
    iid = tracker.create(conn, "보는 중 이슈", size="S")
    viewing.mark(iid)
    issues.handle_log(iid, {"text": [DECISION], "back": [""]})
    assert notifications.GATE_LABEL["seen"] == "보는 중"
    assert "seen" not in retract.SYSTEM_GATES
    assert conn.execute("SELECT COUNT(*) FROM notification WHERE sent=0 AND gate=''").fetchone()[0] == 0


def test_team_decision_alert_takes_the_same_path(conn, monkeypatch):
    iid, did = _decision(conn, "팀 결정 이슈")
    got = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: got.append(kw) or (True, ""))
    viewing.mark(iid)
    teamapply.run_after(conn, types.SimpleNamespace(after=[("notify_decision", "제목", "본문", iid, did)]))
    assert [kw.get("suppress") for kw in got] == ["seen"] and viewing.pending() == [did]
    assert tracker.get_decision(conn, did)["notified_at"] is None


# ── 묶음 깨우기 ──────────────────────────────────────────────────────────────

def test_wake_quiet_skips_a_viewed_issue_and_pushes_the_other(conn):
    seen_iid, seen_did = _decision(conn, "보는 이슈")
    iid, did = _decision(conn, "안 보는 이슈")
    viewing.mark(seen_iid)
    viewing.reset()                                      # 배치는 다른 프로세스다 — 파일로만 안다
    calls = []
    n = batch.wake_quiet_decisions(now=NOON, emit_fn=lambda kind, title, **kw: (calls.append(kw["issue_id"]), (True, ""))[1])
    assert n == 1 and calls == [iid]
    assert tracker.get_decision(conn, seen_did)["notified_at"] is None
    assert tracker.get_decision(conn, did)["notified_at"]


# ── 콘솔 신호 자리 ───────────────────────────────────────────────────────────

def test_seen_route_marks_without_the_db_and_needs_the_token(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    assert console.talk_seen("/issues/5/talk/seen") == 5
    assert console.talk_seen("/issues/5/talk/seen/x") is None and not console.is_talk_op("/issues/5/talk/seen")
    with LiveConsole() as c:
        code, _loc, body = c.post("/issues/5/talk/seen", {}, token="틀림")
        assert code == 403 and viewing.seen(5) is False
        monkeypatch.setattr(tracker, "connect", lambda *a, **k: (_ for _ in ()).throw(AssertionError("DB")))
        code, _loc, body = c.post("/issues/5/talk/seen", {}, token="tok")
    assert (code, body) == (204, "") and viewing.seen(5) is True
