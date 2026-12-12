"""옛 첫 화면 「지금」의 오른쪽 단 재료(이슈 #1214, 판 1 Task 3) — 결정·머지 수, push 대기(기다리지 않는 peek),
문제 있을 때만 서는 경고 줄(머지 정지 → 스냅숏 낡음 → 점검 실패 → 응답 없는 슬롯)."""
import pytest

import cache
import config
import issues
import merge_queue
import now_model
import plugin_registry
import recent
import tracker
from helpers import FAKE_MERGE_REPOS


def test_counts_zero_on_empty_db():
    s = now_model.side(tracker.connect(), None)
    assert (s["decisions"], s["merges"], s["problems"]) == (0, 0, [])


def test_counts_decisions_and_merges():
    c = tracker.connect(); iid = tracker.create(c, "결정", size="S")
    t = f"{tracker.DECISION_PREFIX} A 냐 B 냐"; issues.decision_from_log(c, iid, tracker.add_log(c, iid, t), t)
    repo = next(iter(FAKE_MERGE_REPOS))
    for st in ("waiting", "approved", "running", "merged"):
        rid = tracker.merge_req_create(c, iid, f"b-{st}", "초록")   # green 은 글(계획의 True 는 실제 시그니처와 다름)
        if rid is None:
            rid = tracker.merge_req_create(c, iid, f"b-{st}", "초록", repo=repo)
        c.execute("UPDATE merge_request SET state=? WHERE id=?", (st, rid))
    c.commit()
    s = now_model.side(c, None)
    assert (s["decisions"], s["merges"]) == (1, 3)


def test_push_peek_never_fetches(monkeypatch):
    monkeypatch.setattr(merge_queue, "push_pending", lambda repo: pytest.fail("동기 fetch"))
    monkeypatch.setattr(cache, "_refresh_async", lambda name, fetch: None)
    assert merge_queue.push_pending_peek("claude") == (None, "")


def test_push_peek_reads_cached_value(monkeypatch):
    monkeypatch.setattr(merge_queue, "push_pending", lambda repo: pytest.fail("동기 fetch"))
    cache.save("merge-push-pending-claude", [4, ""])
    assert merge_queue.push_pending_peek("claude") == (4, "")


def test_push_sum_or_unknown(monkeypatch):
    monkeypatch.setattr(merge_queue, "push_repos", lambda: ["a", "b"])
    monkeypatch.setattr(merge_queue, "push_pending_peek", lambda k: {"a": (3, ""), "b": (2, "")}[k])
    assert now_model.side(tracker.connect(), None)["push"] == 5
    monkeypatch.setattr(merge_queue, "push_pending_peek", lambda k: {"a": (3, ""), "b": (None, "")}[k])
    assert now_model.side(tracker.connect(), None)["push"] is None


def test_problems_only_when_broken(monkeypatch):
    monkeypatch.setattr(plugin_registry, "PROVIDERS", {"infra": object()})
    ts = 1_760_000_000
    good = {"ts": ts, "checks": [{"name": "ntfy", "ok": True}],
            "hosts": [{"label": "타워", "reachable": True, "slots": [{"slot": 2, "alive": True}]}]}
    assert now_model.side(tracker.connect(), good, now_ts=ts + 10)["problems"] == []
    bad = {"ts": ts, "checks": [{"name": "ntfy", "ok": False}, {"name": "disk", "ok": False}],
           "hosts": [{"label": "타워", "reachable": True, "slots": [{"slot": 2, "alive": False, "hung": True}]}]}
    words = [w for w, _h in now_model.side(tracker.connect(), bad, now_ts=ts + 10)["problems"]]
    assert words == ["점검 실패 — ntfy · disk", "슬롯 응답 없음 — 타워 슬롯 2"]


def test_stale_snapshot_is_one_line_and_hides_details(monkeypatch):
    monkeypatch.setattr(plugin_registry, "PROVIDERS", {"infra": object()})
    snap = {"ts": 1_760_000_000, "checks": [{"name": "ntfy", "ok": False}]}
    probs = now_model.side(tracker.connect(), snap, now_ts=1_760_000_000 + config.SNAPSHOT_STALE_SEC + 60)["problems"]
    assert [h for _w, h in probs] == ["/infra/check"] and probs[0][0].startswith("감시 스냅숏 낡음")


def test_missing_snapshot_with_provider(monkeypatch):
    monkeypatch.setattr(plugin_registry, "PROVIDERS", {"infra": object()})
    assert now_model.side(tracker.connect(), None)["problems"] == [("감시 스냅숏 없음", "/infra/check")]


def test_no_provider_no_snapshot_lines(monkeypatch):
    monkeypatch.setattr(plugin_registry, "PROVIDERS", {})
    assert now_model.side(tracker.connect(), None)["problems"] == []


def test_halted_repo_is_a_problem(monkeypatch):
    monkeypatch.setattr(recent, "merge_signal", lambda conn: (0, ["EdgeSquare"]))
    assert now_model.side(tracker.connect(), None)["problems"][0] == ("머지 큐 정지 — EdgeSquare", "/merge")


def test_side_drops_old_merge_title_fields_but_keeps_push_peek(monkeypatch):
    """#2415 리뷰 반영 5 — 옛 머지·push 한 행 제목 재료(승인 대기 수·머지 실패 이슈 수·마지막 머지 시각)는 아무도 안 읽어
    걷었다. push 엿보기는 남는다 — 그 부름이 `codestage_facts` 가 읽는 로컬 `origin/<base>` 의 백그라운드 fetch 를 건다."""
    peeked = []
    monkeypatch.setattr(merge_queue, "push_repos", lambda: ["a"])
    monkeypatch.setattr(merge_queue, "push_pending_peek", lambda k: peeked.append(k) or (0, ""))
    s = now_model.side(tracker.connect(), None)
    assert not {"approvals", "fails", "last_merge"} & set(s)
    assert peeked == ["a"]


def test_last_merge_is_one_max_query():
    """리뷰 Minor — 마지막 머지 시각은 머지됨 요청 전부를 dict 로 읽지 않고 `MAX` 한 번으로 잰다(값 뜻은 같다 — 빈 `updated` 는
    "" 로 세고, 머지됨이 없으면 "")."""
    c = tracker.connect(); iid = tracker.create(c, "머지", size="S")
    assert tracker.merge_last_merged_at(c) == ""
    for st, br, up in (("merged", "b1", "2026-12-04T08:00:00"), ("merged", "b2", ""),("failed", "b3", "2026-12-05T00:00:00")):
        rid = tracker.merge_req_create(c, iid, br, "초록") or tracker.merge_req_create(c, iid, br, "초록",
                                                                                     repo=next(iter(FAKE_MERGE_REPOS)))
        c.execute("UPDATE merge_request SET state=?, updated=? WHERE id=?", (st, up, rid))
    c.commit()
    assert tracker.merge_last_merged_at(c) == "2026-12-04T08:00:00"


def test_side_carries_repo_rows(monkeypatch):
    """#2415 Task 6 — 「머지·내보내기」 저장소 행 재료 `repos`(`codestage_facts.repo_rows`)와 끝 단계 전 이슈 제목
    `repo_titles`."""
    import codestage_facts
    c = tracker.connect()
    iid = tracker.create(c, "배치 이슈", size="S")
    rs = {"key": "edge", "label": "EdgeSquare", "k": "wait", "word": "배치 게이트 대기 1건", "det": "",
          "notyet": [{"iid": iid, "rid": 1}], "fails": [], "top": None, "run": [], "steps": ()}
    seen = {}

    def fake(conn, now):
        seen["now"] = now
        return [rs]

    monkeypatch.setattr(codestage_facts, "repo_rows", fake)
    s = now_model.side(c, None)
    assert s["repos"] == [rs] and s["repo_titles"] == {iid: "배치 이슈"} and seen["now"] is not None


def test_side_repo_rows_failure_is_value(monkeypatch):
    import codestage_facts

    def boom(conn, now):
        raise RuntimeError("git 터짐")

    monkeypatch.setattr(codestage_facts, "repo_rows", boom)
    s = now_model.side(tracker.connect(), None)
    assert isinstance(s["repos"], RuntimeError) and s["repo_titles"] == {} and s["decisions"] == 0
