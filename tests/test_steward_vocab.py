"""#914 Task 1 — 관리인 어휘: 출처 steward, 담당 게이트 예외, 선행 거절 사유, 알림 종류."""
import pytest

import console
import notifications
import notify
import tracker
from helpers import new_issue


@pytest.fixture(autouse=True)
def _clean_src():
    """스레드 출처는 프로세스에 남는다 — 테스트 사이에 새지 않게 앞뒤로 지운다."""
    tracker.clear_src()
    yield
    tracker.clear_src()


def test_steward_is_a_source_kind_with_a_label():
    assert "steward" in tracker.SRC_KINDS
    assert tracker.SRC_LABEL["steward"] == "이슈 정리자"
    assert "steward" not in tracker.SRC_BLIND
    assert tracker.OWNER_GATE_OPEN == ("web", "steward", "sync")   # sync 는 이슈 #2294 판 B 2.3


def test_steward_source_confirms_owner_claude_on_create(conn):
    tracker.set_src("steward", "launch")
    iid = tracker.create(conn, "관리인이 승인", size="S", owner="claude")
    row = tracker.get(conn, iid)
    assert row["owner"] == "claude" and row["owner_hint"] == ""


def test_steward_source_confirms_owner_claude_on_update(conn):
    iid = new_issue(conn, "미판정")
    tracker.set_src("steward", "launch")
    assert tracker.update(conn, iid, owner="claude")
    row = tracker.get(conn, iid)
    assert row["owner"] == "claude" and row["owner_hint"] == ""


@pytest.mark.parametrize("kind", ["cli", "session", "batch", "direct"])
def test_other_machine_sources_still_fold_into_a_proposal(conn, kind):
    iid = new_issue(conn, "미판정")
    tracker.set_src(kind, "x")
    tracker.update(conn, iid, owner="claude")
    row = tracker.get(conn, iid)
    assert row["owner"] == "" and row["owner_hint"] == "claude"


class _FakeReq:
    """`console.Handler._req_src` 가 읽는 두 칸(headers·path)만 가진 요청."""
    path = "/api/steward/launch"

    def __init__(self, src):
        self.headers = {"X-Watchdog-Src": src, "X-Watchdog-Session": ""}


@pytest.mark.parametrize("raw", ["steward", "cli:steward", "steward:launch", "web"])
def test_a_header_cannot_claim_the_steward_source(raw):
    kind, _detail, _sid = console.Handler._req_src(_FakeReq(raw))
    assert kind in ("cli", "web")


def test_dep_reject_reason_is_add_deps_verdict_without_writing(conn):
    a = new_issue(conn, "a")
    b = new_issue(conn, "b")
    assert tracker.dep_reject_reason(conn, a, a) == "자기 자신은 선행이 될 수 없다"
    assert tracker.dep_reject_reason(conn, a, 99999) == "없는 이슈다: #99999"
    assert tracker.dep_reject_reason(conn, 99999, a) == "없는 이슈다"
    assert tracker.dep_reject_reason(conn, a, b) is None
    assert tracker.deps_of(conn, a) == []
    assert tracker.add_dep(conn, a, b) is None
    assert "순환" in tracker.dep_reject_reason(conn, b, a)
    assert "순환" in tracker.add_dep(conn, b, a)
    c = new_issue(conn, "c")
    tracker.update(conn, c, state="done", end_kind="완료")
    assert "이미 완료" in tracker.dep_reject_reason(conn, a, c)


def test_steward_notice_is_a_demand_with_a_label():
    assert "steward" in notify.KINDS
    assert "steward" not in notify.NOTICE_KINDS
    assert notifications.KIND_LABEL["steward"] == "이슈 정리자"
