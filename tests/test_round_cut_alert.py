"""이슈 #20112 — 작업 중 사라진 회차(끊김 B3)를 폰 알림 한 번으로 알린다(`batch.alert_cut_rounds`). 시각은 지금에서 거꾸로 센다."""
import datetime
import json

import pytest

import batch
import claude_run
import notify
import sessguard
import tracker
from helpers import notices_to_phone


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def _host(tmp_path, monkeypatch):
    """잡 폴더는 임시 자리, 레지스트리는 빈 목록(읽었고 산 세션이 없다), 조용시간 없음."""
    monkeypatch.setattr(claude_run, "jobs_dir", lambda: str(tmp_path))
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    c = tracker.connect()
    tracker.setting_set(c, "notify.quiet_from", "00:00")
    tracker.setting_set(c, "notify.quiet_to", "00:00")
    c.close()


class Emit:
    def __init__(self, ret=(True, "")):
        self.ret, self.calls = ret, []

    def __call__(self, kind, title, **kw):
        self.calls.append((kind, title, kw))
        return self.ret


def _round(conn, tmp_path, iid, bg, quiet_min=90):
    """`quiet_min` 분 전에 작업 중 사라진 회차 하나."""
    tracker.add_session(conn, iid, "t", bg_id=bg)
    born = datetime.datetime.now() - datetime.timedelta(minutes=quiet_min + 10)
    conn.execute("UPDATE issue_session SET created=? WHERE bg_id=?", (born.strftime("%Y-%m-%dT%H:%M:%S"), bg))
    conn.commit()
    at = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=quiet_min)
    (tmp_path / bg).mkdir()
    (tmp_path / bg / "state.json").write_text(
        json.dumps({"state": "failed", "updatedAt": at.strftime("%Y-%m-%dT%H:%M:%S.000Z")}), encoding="utf-8")


def _cut(conn, tmp_path, bg, quiet_min=90, title="일"):
    iid = tracker.create(conn, title, size="S")
    tracker.update(conn, iid, state="doing")
    _round(conn, tmp_path, iid, bg, quiet_min)
    return iid


def test_one_cut_round_is_told_once(conn, tmp_path):
    iid, e = _cut(conn, tmp_path, "c0000001", title="메모리 일"), Emit()
    assert batch.alert_cut_rounds(emit_fn=e) == 1
    kind, title, kw = e.calls[0]
    assert kind == "launch_blocked" and f"#{iid}" in title and "메모리 일" in title and "사라" in title
    assert kw["issue_id"] == iid and kw["url"].endswith(f"/issues/{iid}") and "c0000001" in kw["body"]
    assert kw["lane"] == "alert" and kw["about"] == "" and kw["gist"]       # 한 건은 이슈 알림 — 이름은 손질이 짓는다(#20415 판 3)
    assert batch.alert_cut_rounds(emit_fn=e) == 0 and len(e.calls) == 1


def test_rounds_cut_together_make_one_alert(conn, tmp_path):
    """2026-12-08 15:21 은 한 번에 일곱이 사라졌다 — 폰은 한 번만 울리고 이슈는 다 적는다."""
    iids, e = [_cut(conn, tmp_path, f"c000000{i}", title=f"일 {i}") for i in range(7)], Emit()
    assert batch.alert_cut_rounds(emit_fn=e) == 7
    assert len(e.calls) == 1
    _kind, title, kw = e.calls[0]
    assert "7개" in title and all(f"#{i}" in kw["body"] for i in iids)
    assert kw["issue_id"] is None and kw["url"].endswith("/issues")
    assert kw["lane"] == "alert" and kw["about"] and "7개" in kw["gist"]     # 여럿이면 이슈 이름이 없어 about 을 준다
    assert batch.alert_cut_rounds(emit_fn=e) == 0 and len(e.calls) == 1


def test_next_cut_round_of_the_same_issue_is_told_again(conn, tmp_path):
    iid, e = _cut(conn, tmp_path, "c0000001", quiet_min=300), Emit()
    batch.alert_cut_rounds(emit_fn=e)
    _round(conn, tmp_path, iid, "c0000002", quiet_min=60)
    assert batch.alert_cut_rounds(emit_fn=e) == 1 and "c0000002" in e.calls[1][2]["body"]


def test_relaunched_issue_is_not_told(conn, tmp_path, monkeypatch):
    iid, e = _cut(conn, tmp_path, "c0000001"), Emit()
    monkeypatch.setattr(sessguard, "live_bound", lambda c, i, rows: i == iid)
    assert batch.alert_cut_rounds(emit_fn=e) == 0 and not e.calls


@pytest.mark.parametrize("state", ["hold", "done"])
def test_held_or_closed_issue_is_not_told(conn, tmp_path, state):
    iid, e = _cut(conn, tmp_path, "c0000001"), Emit()
    tracker.update(conn, iid, state=state)
    assert batch.alert_cut_rounds(emit_fn=e) == 0 and not e.calls


def test_nothing_is_told_when_the_registry_is_unreadable(conn, tmp_path, monkeypatch):
    _cut(conn, tmp_path, "c0000001")

    def boom(*a, **k):
        raise sessguard.RegistryError("못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", boom)
    e = Emit()
    assert batch.alert_cut_rounds(emit_fn=e) == 0 and not e.calls


@pytest.mark.parametrize("quiet_min, told", [(10, 0), (40, 1), (60 * 62, 1), (60 * 24 * 4, 0)])
def test_only_settled_and_recent_cuts_are_told(conn, tmp_path, quiet_min, told):
    """30분은 아직 손대는 중일 수 있고, 사흘 넘은 것은 매일 점검 몫이다 — 처음 켤 때 묵은 끊김이 울리지 않는다.
    금요일 밤에 꺼져 월요일에 켠 기계(62시간)는 알린다."""
    _cut(conn, tmp_path, "c0000001", quiet_min=quiet_min)
    e = Emit()
    assert batch.alert_cut_rounds(emit_fn=e) == told and len(e.calls) == told


def test_quiet_hours_wait_for_the_morning(conn, tmp_path):
    """밤에는 원장에도 안 남긴다 — 10분마다 막힌 행이 쌓이면 「밤사이 60건」이 된다. 조용시간 뒤 첫 tick 이 보낸다."""
    _cut(conn, tmp_path, "c0000001")
    now = datetime.datetime.now()
    tracker.setting_set(conn, "notify.quiet_from", (now - datetime.timedelta(minutes=30)).strftime("%H:%M"))
    tracker.setting_set(conn, "notify.quiet_to", (now + datetime.timedelta(minutes=30)).strftime("%H:%M"))
    e = Emit()
    assert batch.alert_cut_rounds(emit_fn=e) == 0 and not e.calls
    assert batch.alert_cut_rounds(now=(now + datetime.timedelta(hours=1)).isoformat(timespec="seconds"), emit_fn=e) == 1


def test_failed_send_is_retried_but_a_muted_one_is_not(conn, tmp_path):
    _cut(conn, tmp_path, "c0000001")
    down, muted = Emit((False, "")), Emit((False, "mute"))
    assert batch.alert_cut_rounds(emit_fn=down) == 0 and batch.alert_cut_rounds(emit_fn=down) == 0
    assert len(down.calls) == 2
    batch.alert_cut_rounds(emit_fn=muted)
    batch.alert_cut_rounds(emit_fn=muted)
    assert len(muted.calls) == 1


def test_real_ledger_gets_one_row(conn, tmp_path, monkeypatch):
    """진짜 `notify.emit_detail` 로 두 tick — 원장에 한 행(중복 행도 안 쌓인다)."""
    monkeypatch.setattr(notify, "_dispatch", lambda note: True)
    notices_to_phone()      # `launch_blocked` 는 기록 갈래다(#20415 판 2 — 공장값 알림함만)
    iid = _cut(conn, tmp_path, "c0000001")
    batch.alert_cut_rounds()
    batch.alert_cut_rounds()
    rows = conn.execute("SELECT kind, issue_id, sent FROM notification WHERE title LIKE '%사라%'").fetchall()
    assert [tuple(r) for r in rows] == [("launch_blocked", iid, 1)]


def test_tick_calls_it_after_the_launchers_and_before_the_sweep():
    """tick 진입점에 이어져 있다 — 자동 발사 뒤라 방금 다시 띄운 이슈를 안 알리고, 정리 앞이다."""
    with open(batch.__file__, encoding="utf-8") as f:
        main = f.read().split("if __name__ == \"__main__\":", 1)[1]
    assert main.index("fill_launch_queue(_now_arg)") < main.index("alert_cut_rounds(_now_arg)") < main.index("sweep_finished(_now_arg)")
