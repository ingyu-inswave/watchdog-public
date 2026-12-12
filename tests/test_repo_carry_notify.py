"""머지 갈래 폰 알림이 저장소를 주소에 싣는다(이슈 #20179 판 6 작업 1, 계획 8절).

한 저장소 일을 가리키는 목록 주소는 머지 갈래 여섯 자리뿐이다 — 머지 실패·보류·경합·배포·push 실패(`merge_worker._notify`), 아무도 안
고치는 정지, 정지 자동 해제, 머지 대기, push 직접·지금 push. 여섯 자리가 `scope.list_url` 하나로 `/merge?repo=<낱말>` 을 잇고, 결정 알림
(`/decisions?d=`)은 주소를 안 바꾼다 — 서버(`decisions.focus_redirect`)가 받는 기기의 기억으로 여는 때 판정한다(판단 73).
"""
import datetime as dt

import pytest

import batch
import config
import merge_predict
import merge_queue
import merge_rows
import merge_worker
import notify
import repos
import scope
import teamrange
import tracker

BASE = config.OPS_SVC_BASE


@pytest.fixture
def sent(monkeypatch):
    """`notify.emit`·`emit_detail` 을 기록기로 — 어디로도 안 보낸다."""
    got = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: got.append((kind, title, kw)) or True)
    monkeypatch.setattr(notify, "emit_detail",
                        lambda kind, title, **kw: got.append((kind, title, kw)) or (True, ""))
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda *a, **k: None)
    return got


def _urls(got):
    return [kw.get("url") for _k, _t, kw in got]


# ── scope.list_url — 경계 ──────────────────────────────────────────────────────────────────────

def test_list_url_adds_the_word():
    assert scope.list_url(f"{BASE}/merge", "edge") == f"{BASE}/merge?repo=edge"


def test_list_url_joins_with_ampersand_when_a_query_exists():
    assert scope.list_url("/merge?raced=1", "edge") == "/merge?raced=1&repo=edge"


def test_list_url_none_key_is_the_none_word():
    assert scope.list_url("/merge", repos.NO_REPO) == "/merge?repo=none"


def test_list_url_leaves_the_address_alone_without_a_usable_key():
    for key in ("", None, "-", "all", "undecided", "a", "bad key!", 5):
        assert scope.list_url("/merge", key) == "/merge", key


def test_list_url_does_not_check_the_registry():
    """등록 밖 키도 낱말이 있으면 싣는다 — 받는 쪽(`scope.parse`)이 모르는 키를 전체로 접는다. 여기서 DB 를 열지 않는다."""
    assert scope.list_url("/merge", "no-such-repo") == "/merge?repo=no-such-repo"


# ── 머지 갈래 여섯 자리 ──────────────────────────────────────────────────────────────────────

def test_merge_worker_notify_carries_the_row_repo(sent):
    merge_worker._notify({"id": 1, "issue_id": 7, "branch": "b", "repo": "edge"}, "머지 실패", "빨강")
    assert _urls(sent) == [f"{BASE}/merge?repo=edge"]


def test_merge_worker_notify_empty_repo_row_carries_the_default_line_key(sent):
    merge_worker._notify({"id": 1, "issue_id": 7, "branch": "b", "repo": ""}, "머지 실패", "빨강")
    merge_worker._notify({"id": 2, "issue_id": 7, "branch": "b"}, "머지 보류", "대기")
    default = config.MERGE_REPO_DEFAULT
    assert default
    assert _urls(sent) == [f"{BASE}/merge?repo={default}"] * 2


def test_merge_worker_notify_keeps_every_other_field(sent):
    merge_worker._notify({"id": 3, "issue_id": 7, "branch": "b", "repo": "edge"}, "머지 실패", "빨강")
    kind, title, kw = sent[0]
    assert kind == "merge_fail" and title == "머지 실패: #7 b" and kw["issue_id"] == 7 and kw["prio"] == 4


def test_unrepaired_halt_carries_the_loop_repo(sent, monkeypatch):
    old = dt.datetime.now() - dt.timedelta(hours=6)
    meta = {"row": 0, "issue": 7, "branch": "b"}
    monkeypatch.setattr(merge_queue, "_halts", lambda c, keys=None: {"edge": "게이트 빨강"})
    monkeypatch.setattr(merge_worker, "_halt_meta", lambda c, k: meta)
    monkeypatch.setattr(notify, "gate_of", lambda *a, **k: "")
    monkeypatch.setattr(tracker, "merge_reqs", lambda c, **k: [])
    monkeypatch.setattr(merge_queue, "repair_map", lambda *a, **k: {})
    monkeypatch.setattr(merge_queue, "halt_since", lambda reason: old)
    monkeypatch.setattr(merge_rows, "halt_fixing", lambda facts, repo: None)
    monkeypatch.setattr(merge_queue, "halt_alert", lambda repo, m, rep, since="": ("halt-norepair:x", "머지 큐 정지", "안 고친다"))
    conn = tracker.connect()
    try:
        assert merge_worker.notify_unrepaired_halts(conn)["sent"] == ["halt-norepair:x"]
    finally:
        conn.close()
    assert _urls(sent) == [f"{BASE}/merge?repo=edge"]


def test_auto_release_carries_the_row_repo(sent, monkeypatch):
    meta = {"row": 0, "issue": 7, "branch": "b"}
    monkeypatch.setattr(merge_worker, "_halt_issue", lambda c, repo: 7)
    monkeypatch.setattr(merge_worker, "_halt_meta", lambda c, repo: meta)
    monkeypatch.setattr(merge_worker, "_log", lambda *a, **k: None)
    conn = tracker.connect()
    try:
        merge_worker._auto_release(conn, {"id": -1, "issue_id": 7, "branch": "b", "repo": "edge"}, "초록")
    finally:
        conn.close()
    assert _urls(sent) == [f"{BASE}/merge?repo=edge"]


def test_merge_wait_carries_the_registered_repo(sent, monkeypatch):
    monkeypatch.setattr(merge_predict, "branch_state", lambda path, br, **k: ("present", "0" * 40))
    monkeypatch.setattr(merge_predict, "for_request", lambda c, repo, spec, br, **k: ("0" * 40, {"status": "clean"}))
    monkeypatch.setattr(merge_queue, "_stale_prefix_refusal", lambda *a, **k: "")
    monkeypatch.setattr(repos, "merge_redirect", lambda c, repo: "")
    monkeypatch.setattr(teamrange, "joined", lambda c: False)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "머지 대기 알림 주소", size="S")
        conn.commit()
    finally:
        conn.close()
    code, _t = merge_queue.handle_request_api(iid, "rc-b", "초록", repo="edge")
    assert code == 200
    assert [u for (k, _t, kw), u in zip(sent, _urls(sent)) if k == "merge"] == [f"{BASE}/merge?repo=edge"]


def test_push_direct_and_now_carry_the_form_repo(sent, monkeypatch):
    form = {"repo": ["edge"], "confirm": ["1"], "token": ["x"]}
    monkeypatch.setattr(merge_queue, "push_pending", lambda repo: (0, ""))
    monkeypatch.setattr(merge_queue, "push_spec", lambda repo: {"how": "direct"})
    monkeypatch.setattr(merge_queue, "push_direct", lambda repo: (True, "pushed"))
    merge_queue.handle_push(form)
    monkeypatch.setattr(merge_queue, "push_spec", lambda repo: {"how": "batch", "job": "rc-push"})
    monkeypatch.setattr(batch, "catalog_job_id", lambda key: 1)
    monkeypatch.setattr(batch, "run_one", lambda *a, **k: (True, "launched"))
    monkeypatch.setattr(batch, "_push_now_prefix_line", lambda: "")
    merge_queue.handle_push(form)
    assert _urls(sent) == [f"{BASE}/merge?repo=edge"] * 2


# ── 결정 알림은 주소를 안 바꾼다 ────────────────────────────────────────────────────────────

def test_decision_notification_url_is_left_alone(sent):
    """서버(`decisions.focus_redirect`)가 받는 기기의 기억으로 여는 때 `repo=` 를 붙일지 판정한다(판단 73) — 알림 주소는 그대로다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "결정 알림 주소", size="S")
        did = tracker.add_decision(conn, iid, title="고르기", body="본문", options=["하나", "둘"])
        conn.commit()
    finally:
        conn.close()
    batch.push_new_decision(iid, did, "결정", "본문")
    assert _urls(sent) == [f"{BASE}/decisions?d={did}"]
    assert all("repo=" not in (kw.get("url") or "") for _k, _t, kw in sent)
