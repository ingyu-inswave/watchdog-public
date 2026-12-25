"""pcwait — PC 자리를 기다리는 실행 읽기(이슈 #20631)."""
import time

import pytest

import pcs
import pcwait
import tracker

NOW = 1_800_000_000


def _run(rid, pc="lg", state="queued", ago=200, **over):
    at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - ago))
    return {"id": rid, "pc": pc, "state": state, "queued": at, "started": at if state == "running" else "", "issue_id": None,
            "caller": "session", "kind": "esq-test", "repo": "edge", **over}


def test_waits_carry_who_holds_the_pc():
    runs = [_run(1, state="running", issue_id=7), _run(2, pc="x1", state="running", issue_id=8),
            _run(3, caller="batch", kind="nightly-full"), _run(4, issue_id=9, ago=59)]
    a, b = pcwait.waits(runs, NOW)
    assert (a["id"], a["pc"], a["mins"], a["issue_id"], a["caller"], a["kind"], a["repo"]) == (
        3, "lg", 3, None, "batch", "nightly-full", "edge")
    assert [h["issue_id"] for h in a["holders"]] == [7]
    assert (pcwait.words(a), pcwait.words(b)) == ("lg 자리 기다림 · 3분", "lg 자리 기다림")
    assert (pcwait.doing(a), pcwait.doing(b)) == ("lg 자리 기다리는 중 · 3분", "lg 자리 기다리는 중")


def test_nameless_wait_counts_after_a_minute():
    """갓 뜬 실행은 PC 를 고르는 몇 초 동안 `queued`·빈 PC 다 — 기다림이라 하면 깜박인다."""
    assert pcwait.waits([_run(1, pc="", ago=59)], NOW) == []
    (w,) = pcwait.waits([_run(1, pc="", ago=180), _run(2, pc="", state="running")], NOW)
    assert pcwait.words(w) == "시험 자리 기다림 · 3분" and w["holders"] == []


def test_state_decides_not_leftovers():
    """`started`·`run_id` 는 앞 시도의 것이 남을 수 있다. 시각을 못 읽거나 앞날이면 0분이다."""
    (w,) = pcwait.waits([_run(1, started="2026-12-22T10:00:00", run_id="r1")], NOW)
    assert w["mins"] == 3
    assert [w["mins"] for w in pcwait.waits([_run(1, queued=""), _run(2, ago=-500)], NOW)] == [0, 0]


def test_by_issue_and_batch_pick_the_longest():
    ws = pcwait.waits([_run(1, ago=100, issue_id=5), _run(2, ago=400, issue_id=5), _run(3, caller="batch"),
                       _run(4, caller="batch", repo="watchdog", ago=900)], NOW)
    assert {k: v["id"] for k, v in pcwait.by_issue(ws).items()} == {5: 2}
    assert pcwait.batch_of(ws, "edge")["id"] == 3 and pcwait.batch_of(ws, "watchdog")["id"] == 4
    assert pcwait.batch_of(ws, "claude") is None and pcwait.batch_of([], "edge") is None


@pytest.mark.parametrize("age,n", [(0, 1), (pcs.RUN_STALE_S + 1, 0)])
def test_live_waits_drop_the_dead(age, n):
    conn = tracker.connect()
    try:
        rid = pcs.run_begin(conn, repo="edge", kind="esq-test", caller="session", label="t", sha="a" * 40, issue_id=5, now=NOW - 200)
        pcs.run_update(conn, rid, now=NOW - age, pc="lg")
        assert len(pcs.live_waits(conn, NOW)) == n
    finally:
        conn.close()


def test_phone_tail_keeps_only_the_wait():
    """폰 한 줄 꼬리(390)에 저장소와 게이트 이름까지 서면 기다리는 까닭이 잘린다 — 실제 `codestage` 글로 잰다."""
    import flow_view
    from test_codestage import E1, _gate, _req, _rf, NOW as AT
    import codestage
    for waiting in ("lg 자리 기다림 · 3분", "시험 자리 기다림"):
        det = codestage.judge(_req(1, 2, "edge", "merged", E1, updated="2026-12-05T17:00:00"), _rf(
            "edge", pre=frozenset({E1}), gate=_gate(running_since="2026-12-05T17:20:00", waiting=waiting)), AT)["det"]
        assert pcwait.gate_words(det) == waiting
        html, gone = flow_view._phone({"lead": "work"}, "why", det + " · 관제소 배포 전")
        assert f">{waiting}</span>" in html and not gone
    for other in ("lg 자리 기다림 · 3분", "EdgeSquare 17:20 시작", ""):
        assert pcwait.gate_words(other) == "" and flow_view._phone({"lead": "work"}, "why", other) == (None, False)


def test_phone_tail_keeps_only_the_place_in_the_line():
    """줄이 켜진 배치 게이트의 까닭(이슈 #2669) — 폰은 이슈 행 폰 꼴(「시험 N번째 · …」)만 남긴다."""
    assert pcwait.gate_words("EdgeSquare 배치 게이트가 시험 줄 4번째 · 11분째 · 관제소 배포 전") == "시험 4번째 · 11분째"
    assert pcwait.gate_words("EdgeSquare 배치 게이트가 시험 줄 2번째 · 2시간 5분째") == "시험 2번째 · 2시간 5분째"
    assert pcwait.gate_words("EdgeSquare 배치 게이트가 시험 줄 1번째 · 방금") == "시험 1번째 · 방금"
    assert pcwait.gate_words("EdgeSquare 배치 게이트가 시험 줄 멈춤 · 31분째") == "시험 줄 멈춤 · 31분째"
    assert pcwait.gate_words("시험 줄 4번째 · 11분째") == ""
