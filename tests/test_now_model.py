"""첫 화면 「지금」 행 모델(이슈 #1214, 판 1 Task 2) — 카드 셋 가르기, 멈춘 시각, 「끝나면 →」 다음 판 걷기,
세션 상태를 아직 모르는 순간의 빈 카드(Review Focus 1)."""
import batch
import delegate_model
import now_model
import sessionlist
import tracker
from test_flow import NOW, _ago_iso, _done_round, _issue, _rows, _sess


def _mk(c, title, **kw):
    kw.setdefault("size", "S")
    return tracker.create(c, title, **kw)


def test_wait_merge_tag_matches_batch():
    assert now_model.WAIT_MERGE == batch.WAIT_MERGE_TAG


def test_next_pans_walks_children_in_order():
    c = tracker.connect()
    a = _mk(c, "판 1"); b = _mk(c, "[2/3] 판 2", parent_id=a, tags="wait:merge"); d = _mk(c, "[3/3] 판 3", parent_id=b, tags="wait:merge")
    assert now_model.next_pans(c, a) == [{"id": b, "title": "[2/3] 판 2", "auto": True},
                                         {"id": d, "title": "[3/3] 판 3", "auto": True}]


def test_next_pans_follows_confirmed_dependents_only():
    c = tracker.connect()
    a = _mk(c, "앞"); b = _mk(c, "뒤"); x = _mk(c, "제안만")
    tracker.add_dep(c, b, a)
    c.execute("INSERT INTO issue_dep(issue_id, dep_id, created, proposed) VALUES (?,?,?,1)", (x, a, "2026-10-20T00:00:00")); c.commit()
    assert [p["id"] for p in now_model.next_pans(c, a)] == [b] and now_model.next_pans(c, a)[0]["auto"] is False


def test_next_pans_skips_done_and_archived():
    c = tracker.connect()
    a = _mk(c, "앞"); b = _mk(c, "닫힘", parent_id=a); tracker.update(c, b, state="done")
    d = _mk(c, "보관", parent_id=a); assert tracker.archive(c, d, "2999-01-01")
    assert now_model.next_pans(c, a) == []


def test_next_pans_breaks_cycles():
    c = tracker.connect()
    a = _mk(c, "a"); b = _mk(c, "b", parent_id=a)
    c.execute("UPDATE issue SET parent_id=? WHERE id=?", (b, a)); c.commit()
    assert [p["id"] for p in now_model.next_pans(c, a)] == [b]


def test_next_pans_caps_long_chain():
    c = tracker.connect()
    prev = _mk(c, "0")
    for i in range(25):
        prev = _mk(c, str(i + 1), parent_id=prev)
    first = c.execute("SELECT MIN(id) FROM issue").fetchone()[0]
    assert len(now_model.next_pans(c, first)) == now_model.CHAIN_CAP


def test_last_sessions_takes_latest():
    c = tracker.connect(); a = _mk(c, "a")
    tracker.add_session(c, a, "t1"); tracker.add_session(c, a, "t2")
    got = now_model.last_sessions(c, [a, 999])
    assert set(got) == {a} and got[a] == c.execute("SELECT MAX(created) FROM issue_session").fetchone()[0]


def test_partition_buckets_and_stall_order():
    issues = [_issue(1, "doing"), _issue(2, "doing"), _issue(3, "doing"), _issue(4, "doing")]
    sess = [_sess(1, "work", "working", bg="11110000"), _sess(2, "wait", "card", bg="22220000"),
            _done_round(3, job_at=_ago_iso(days=12)), _done_round(4, bg="44440000", job_at=_ago_iso(hours=5))]
    got = now_model.partition(_rows(issues, sess), now=NOW, last_sess={}, updated={})
    assert [r["iid"] for r in got["run"]] == [1] and [r["iid"] for r in got["ask"]] == [2]
    assert [r["iid"] for r in got["stall"]] == [4, 3]                       # 최근에 멈춘 것 먼저(이슈 #20018 판단 16)
    assert got["stall"][1]["stall_min"] == 12 * 1440 and got["stall"][1]["stall_src"] == "round"


def test_partition_leaves_job_rows_out():
    """배치 세션과 자동 수리 이슈(`job`, 이슈 #20277)는 상태 표시줄 재료에 안 든다 — 그 잡 줄이 보인다."""
    issues = [_issue(1, "doing"), _issue(2, "doing", tags=tracker.REPAIR_TAG), _issue(3, "doing", tags=tracker.REPAIR_TAG)]
    sess = [_sess(1, "work", "working", bg="11110000"), _sess(2, "work", "working", bg="22220000"),
            _done_round(3, bg="33330000", job_at=_ago_iso(hours=5)),
            dict(_sess(None, "work", "working", bg="aaaa0000"), name="batch-edge-push"),
            dict(_sess(None, "wait", "ask", bg="bbbb0000", wait_min=3), name="batch-edge-push"),
            _sess(None, "work", "working", bg="cccc0000")]
    got = now_model.partition(_rows(issues, sess), now=NOW, last_sess={}, updated={})
    assert [r["iid"] for r in got["run"]] == [1] and got["stall"] == [] and got["ask"] == []
    assert [r["bg8"] for r in got["free"]] == ["cccc0000"]               # 손으로 띄운 이슈 없는 세션은 그대로


def test_partition_stall_time_falls_back_to_session_then_issue():
    rows = _rows([_issue(5, "doing"), _issue(6, "doing")], [])
    got = now_model.partition(rows, now=NOW, last_sess={5: _ago_iso(days=3)}, updated={6: _ago_iso(days=1)})
    by = {r["iid"]: r for r in got["stall"]}
    assert (by[5]["stall_src"], by[5]["stall_min"]) == ("session", 3 * 1440)
    assert by[6]["stall_src"] == "issue"


def test_build_hides_cards_while_sessions_pending(monkeypatch):
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), sessionlist.PENDING))
    c = tracker.connect(); tracker.update(c, _mk(c, "진행"), state="doing")
    m = now_model.build(c)
    # 모으는 중은 조용한 한 줄이다(spec §5, 눈 확인 라운드 1) — 세션 목록의 빨간 「모으는 중」 알림은 싣지 않는다
    assert m["sess"] == "pending" and m["stall"] == [] and m["run"] == [] and m["note"] == "" and m["now_of"] == {}


def test_build_hides_cards_when_sessions_failed(monkeypatch):
    note = sessionlist.pending_failed(2, "boom")
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), note))
    c = tracker.connect(); tracker.update(c, _mk(c, "진행"), state="doing")
    assert now_model.build(c)["sess"] == "failed" and now_model.build(c)["stall"] == []


def test_build_says_when_the_session_list_is_old(monkeypatch):
    """낡음은 「세션 목록 N분 전 값」 칩이 서는 때와 같다(이슈 #20026) — 칩과 점이 서로 다른 말을 하지 않게."""
    c = tracker.connect()
    for age, old in ((sessionlist.STALE_AFTER_S - 1, False), (sessionlist.STALE_AFTER_S, True)):
        note = sessionlist.stale_note(age, "")
        monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), note))
        m = now_model.build(c)
        assert (m["sess"], m["old"], "stalechip" in m["note"]) == ("ok", old, old)


def test_build_ok_attaches_next_to_run_rows(monkeypatch):
    c = tracker.connect()
    a = _mk(c, "도는 판"); tracker.update(c, a, state="doing"); b = _mk(c, "다음 판", parent_id=a, tags="wait:merge")
    srow = _sess(a, "work", "working")
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([srow], [], 0), ""))
    m = now_model.build(c, now=NOW)
    assert [r["iid"] for r in m["run"]] == [a] and m["run"][0]["next"] == [{"id": b, "title": "다음 판", "auto": True}]
    assert m["now_of"][a] == "run" and m["now_of"] == delegate_model.session_state(c, now=NOW)["now_of"]     # 맡길 거리의 세션 경계와 같다
