"""이슈 #1947 — 사슬 상태 판정(`chain_state.kind_of`·`broken_reason`·`live_ids`). 갈래 표(spec 5.1)의 순서 1~11 과
끊김 조건 B1·B2·B3 을 걸리는 경우와 안 걸리는 경우 한 쌍씩 잰다. 시각은 지금에서 거꾸로 센다(절대 날짜 금지)."""
import datetime
import json
import os
import re

import pytest

import chain_state
import claude_run
import sessguard
import tracker


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _ts(hours=0, days=0):
    d = datetime.datetime.now() - datetime.timedelta(hours=hours, days=days)
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def _day(delta):
    return (datetime.date.today() + datetime.timedelta(days=delta)).isoformat()


def _issue(conn, *, body="", tags="", state="open", session=False, session_age_h=1, title="사슬"):
    iid = tracker.create(conn, title, size="S", body=body, tags=tags)
    if state != "open":
        tracker.update(conn, iid, state=state)
    if session:
        _session(conn, iid, session_age_h)
    return iid


def _session(conn, iid, age_h, bg="b0000001"):
    sid = tracker.add_session(conn, iid, "t", bg_id=bg)
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=? AND bg_id=?", (_ts(age_h), iid, bg))
    conn.commit()
    return sid


def _log(conn, iid, text, age_h):
    lid = tracker.add_log(conn, iid, text)
    conn.execute("UPDATE issue_log SET at=? WHERE id=?", (_ts(age_h), lid))
    conn.commit()


def _merge(conn, iid, state, age_h=0):
    rid = tracker.merge_req_create(conn, iid, f"i{iid}-x", "초록")
    if state != "waiting":
        tracker.merge_req_mark(conn, rid, state)
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (_ts(age_h), rid))
    conn.commit()
    return rid


def _ledger():
    return ("머리 글\n<!-- 이정표:시작 -->\n## 판 장부\n크기: L\n판수: 2\n\n"
            "### 판 1/2 — 앞 판\n크기: M\n상태: 끝남\n\n"
            "### 판 2/2 — 뒤 판\n크기: M\n\n<!-- 이정표:끝 -->\n")


def _kind(conn, iid, live=frozenset(), **kw):
    return chain_state.kind_of(conn, tracker.get(conn, iid), live=None if live is None else set(live), **kw)


B1_BLOCKED = "[결정 재개 실패] launch-blocked: 프리플라이트 실패 — x: 경로 없음 (자원 복구 후 발사는 관제소에서)"


def test_fresh_issue_is_idle(conn):
    iid = tracker.create(conn, "새", size="S")
    k = chain_state.kind_of(conn, tracker.get(conn, iid), live=set())
    assert k["kind"] == "idle" and "안 띄움" in k["why"] and k["broken"] is None


def test_kinds_and_words_cover_each_other():
    assert set(chain_state.KIND_WORD) == set(chain_state.KINDS)
    assert chain_state.KIND_WORD["broken"] == "끊김" and chain_state.KIND_WORD["ask"] == "결정 기다림"


def test_unanswered_decision_wins_over_live(conn):          # #1745 꼴
    iid = _issue(conn, session=True)
    tracker.add_decision(conn, iid, title="q", body="b", options=["가", "나"])
    k = _kind(conn, iid, live={iid})
    assert k["kind"] == "ask" and f"{iid}.1" in k["why"] and "세션 살아 있음" in k["why"]


def test_live_session_is_run(conn):
    iid = _issue(conn, session=True)
    k = _kind(conn, iid, live={iid})
    assert k["kind"] == "run" and "b0000001" in k["why"] and k["broken"] is None


def test_open_merge_request_is_merge(conn):
    iid = _issue(conn, session=True)
    rid = _merge(conn, iid, "running")
    k = _kind(conn, iid)
    assert k["kind"] == "merge" and str(rid) in k["why"]


def test_dep_counts_only_confirmed_open(conn):
    pre = tracker.create(conn, "선행", size="S")
    iid = _issue(conn)
    assert tracker.add_dep(conn, iid, pre) is None
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=?", (iid,))
    conn.commit()
    assert _kind(conn, iid)["kind"] == "idle"
    conn.execute("UPDATE issue_dep SET proposed=0 WHERE issue_id=?", (iid,))
    conn.commit()
    k = _kind(conn, iid)
    assert k["kind"] == "dep" and f"#{pre}" in k["why"]
    tracker.update(conn, pre, state="done")
    assert _kind(conn, iid)["kind"] == "idle"


def test_archived_beats_broken_but_keeps_miss(conn):
    iid = _issue(conn, session=True, session_age_h=3)
    _log(conn, iid, B1_BLOCKED, 2)
    assert tracker.archive(conn, iid, _day(30))
    k = _kind(conn, iid)
    assert k["kind"] == "archived" and k["miss"] and "프리플라이트" in k["miss"]
    assert _day(30)[5:] in k["why"]


def test_archive_ended_is_not_archived(conn):
    iid = _issue(conn)
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", (tracker.today_str(), iid))
    conn.commit()
    assert _kind(conn, iid)["kind"] == "idle"


def test_b1_launch_blocked_after_last_session(conn):         # #1653 꼴
    iid = _issue(conn, tags="wait:merge,wait:decision", session=True, session_age_h=3)
    _log(conn, iid, B1_BLOCKED, 1)
    k = _kind(conn, iid)
    assert k["kind"] == "broken" and k["broken"]["code"] == "B1" and "프리플라이트" in k["miss"]
    assert k["broken"]["at"] and k["broken"]["why"]


def test_b1_cleared_by_later_session(conn):
    iid = _issue(conn, session=True, session_age_h=1)
    _log(conn, iid, B1_BLOCKED, 2)
    k = _kind(conn, iid)
    assert k["kind"] != "broken" and k["broken"] is None


def test_b1_ignores_plain_skip(conn):
    iid = _issue(conn, session=True, session_age_h=3)
    _log(conn, iid, "[발사 실패] launch-skipped: 띄우지 말라고 넘긴 판이다", 1)
    k = _kind(conn, iid)
    assert k["kind"] != "broken" and chain_state.broken_reason(conn, tracker.get(conn, iid), live=set()) is None


def test_b1_counts_backstop_skip(conn):
    iid = _issue(conn, session=True, session_age_h=3)
    _log(conn, iid, "[머지 재개 실패] launch-skipped: 사슬이 길어 폭주 백스톱에 걸렸다", 1)
    k = _kind(conn, iid)
    assert k["kind"] == "broken" and k["broken"]["code"] == "B1" and "백스톱" in k["miss"]


def test_b1_beats_wait_tag(conn):
    iid = _issue(conn, tags="wait:merge", session=True, session_age_h=3)
    _log(conn, iid, B1_BLOCKED, 1)
    assert _kind(conn, iid)["kind"] == "broken"


def test_b1_uses_last_matching_line(conn):
    iid = _issue(conn, session=True, session_age_h=3)
    _log(conn, iid, B1_BLOCKED, 2)
    _log(conn, iid, "[발사 실패] launch-failed: 마지막 줄", 1)
    assert "마지막 줄" in _kind(conn, iid)["miss"]


def test_b1_same_second_session_counts_as_resumed(conn):      # 거짓 경보보다 놓침이 낫다(spec 5.1)
    iid = _issue(conn)
    stamp = _ts(2)
    _log(conn, iid, B1_BLOCKED, 2)
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=?", (stamp, iid))
    sid = _session(conn, iid, 2)
    conn.execute("UPDATE issue_session SET created=? WHERE id=?", (stamp, sid))
    conn.commit()
    k = _kind(conn, iid)
    assert k["kind"] != "broken" and k["broken"] is None


def test_b2_same_second_session_counts_as_resumed(conn):
    iid = _issue(conn)
    rid = _merge(conn, iid, "merged", age_h=2)
    stamp = tracker.merge_reqs_for(conn, iid)[-1]["updated"]
    sid = _session(conn, iid, 2)
    conn.execute("UPDATE issue_session SET created=? WHERE id=?", (stamp, sid))
    conn.commit()
    k = _kind(conn, iid)
    assert k["kind"] != "broken" and k["broken"] is None


def test_b2_merged_then_open(conn):                          # #1866 꼴
    iid = _issue(conn, session=True, session_age_h=3)
    rid = _merge(conn, iid, "merged", age_h=1)
    k = _kind(conn, iid)
    assert k["kind"] == "broken" and k["broken"]["code"] == "B2" and str(rid) in k["why"]


def test_b2_not_when_later_session(conn):
    iid = _issue(conn, session=True, session_age_h=3)
    _merge(conn, iid, "merged", age_h=4)
    assert _kind(conn, iid)["kind"] == "idle"


def test_b2_not_when_open_request_remains(conn):
    iid = _issue(conn, session=True, session_age_h=3)
    _merge(conn, iid, "merged", age_h=2)
    _merge(conn, iid, "waiting", age_h=1)
    assert _kind(conn, iid)["kind"] == "merge"


def test_b2_not_when_ledger_has_pans_left(conn):
    iid = _issue(conn, body=_ledger(), session=True, session_age_h=3)
    _merge(conn, iid, "merged", age_h=1)
    k = _kind(conn, iid)
    assert k["kind"] == "idle" and k["broken"] is None


def test_b2_not_for_closed_issue(conn):
    iid = _issue(conn, session=True, session_age_h=3)
    _merge(conn, iid, "merged", age_h=1)
    tracker.update(conn, iid, state="done")
    assert chain_state.broken_reason(conn, tracker.get(conn, iid), live=set()) is None


def test_wait_push_is_wait_not_broken(conn):
    iid = _issue(conn, tags="wait:push", session=True, session_age_h=3)
    _merge(conn, iid, "merged", age_h=1)
    k = _kind(conn, iid)
    assert k["kind"] == "wait" and k["broken"] is None and "기다림" in k["why"]


def test_no_launch_tag_is_held(conn):
    iid = _issue(conn, tags=tracker.NO_LAUNCH_TAG)
    k = _kind(conn, iid)
    assert (k["kind"], k["word"], k["why"]) == ("held", "사람이 띄울 판", "띄울 때까지 안 뜬다")


def test_hold_state_is_held(conn):
    iid = _issue(conn, state="hold")
    k = _kind(conn, iid)
    assert k["kind"] == "held" and "보류 중" not in k["why"]


def test_human_hold_comes_before_every_broken(conn, tmp_path, monkeypatch):
    """사람 보류는 끊김보다 앞이다(이슈 #20018) — 사람이 멈춘 이슈에 「띄울 차례」라고 하지 않는다. 풀면 그 끊김이 드러난다."""
    b1 = _issue(conn, state="doing", session=True, session_age_h=3)
    _log(conn, b1, "[발사 실패] launch-failed: 슬롯 없음 — 사람 차례", 1)
    b2 = _issue(conn, state="doing", session=True, session_age_h=3)
    _merge(conn, b2, "merged", age_h=1)
    b3 = _issue(conn, state="doing")
    _session(conn, b3, 2, bg="b0000003")
    _job(tmp_path, monkeypatch, "b0000003", "working")
    close = _issue(conn, body=_pans(DONE), state="doing")
    manual = _issue(conn, tags=tracker.NO_LAUNCH_TAG)
    for iid, under in ((b1, "broken"), (b2, "broken"), (b3, "broken"), (close, "close"), (manual, "held")):
        was = tracker.get(conn, iid)["state"]
        assert _kind(conn, iid)["kind"] == under
        tracker.update(conn, iid, state="hold")
        for live in (frozenset(), None):
            k = _kind(conn, iid, live=live)
            assert (k["kind"], k["word"], k["broken"]) == ("held", "보류", None)
        assert chain_state.broken_reason(conn, tracker.get(conn, iid), live=set()) is None
        tracker.update(conn, iid, state=was)
        assert _kind(conn, iid)["kind"] == under


def test_what_comes_before_a_human_hold(conn):
    """답할 것, 도는 세션, 열린 머지, 미완 선행, 보관은 보류보다 먼저 말한다."""
    ask, run, merge, dep, arch = (_issue(conn) for _ in range(5))
    tracker.add_decision(conn, ask, title="q", body="b", options=["가", "나"])
    _merge(conn, merge, "waiting")
    tracker.add_dep(conn, dep, _issue(conn))
    tracker.archive(conn, arch, _day(30))
    for i in (ask, run, merge, dep, arch):
        tracker.update(conn, i, state="hold")
    assert [_kind(conn, i, live={run})["kind"] for i in (ask, run, merge, dep, arch)] == ["ask", "run", "merge", "dep", "archived"]


def test_old_machine_hold_with_b1_is_broken(conn):
    """옛 기다림 보류는 사람이 멈춘 것이 아니라 끊김이 그대로 드러난다."""
    iid = _issue(conn, state="hold", session=True, session_age_h=3)
    _ours(conn, iid)
    _log(conn, iid, "[발사 실패] launch-failed: 슬롯 없음 — 사람 차례", 1)
    k = _kind(conn, iid)
    assert k["kind"] == "broken" and "보류" not in k["why"]


def test_a_person_holding_again_after_an_old_machine_hold_is_a_human_hold(conn):      # facts F-10
    import batch
    iid = _issue(conn, body=_pans(_until(0)), state="hold")
    _ours(conn, iid)
    assert _kind(conn, iid)["kind"] == "resv"
    tracker.update(conn, iid, state="open")
    tracker.update(conn, iid, state="hold")                    # 사람이 열었다가 다시 멈췄다
    assert _kind(conn, iid)["kind"] == "held"
    _ok, line = batch.wake_waiting_pans(now=f"{_day(0)}T08:00:00", conn=conn)
    assert line.endswith("사람 보류라 안 깨움 1") and tracker.get(conn, iid)["state"] == "hold"


def _job(tmp_path, monkeypatch, bg, state):
    monkeypatch.setattr(claude_run, "jobs_dir", lambda: str(tmp_path))
    if state is not None:
        os.makedirs(tmp_path / bg, exist_ok=True)
        (tmp_path / bg / "state.json").write_text(json.dumps({"state": state}), encoding="utf-8")


def test_b3_cut_round(conn, tmp_path, monkeypatch):
    iid = _issue(conn, session=True, session_age_h=2)
    _job(tmp_path, monkeypatch, "b0000001", "working")
    k = _kind(conn, iid)
    assert k["kind"] == "broken" and k["broken"]["code"] == "B3"


def test_b3_not_without_job_folder(conn, tmp_path, monkeypatch):
    iid = _issue(conn, session=True, session_age_h=2)
    _job(tmp_path, monkeypatch, "b0000001", None)
    k = _kind(conn, iid)
    assert k["kind"] == "idle" and "세션 끝남" in k["why"]


def test_b3_not_when_state_json_corrupt(conn, tmp_path, monkeypatch):
    iid = _issue(conn, session=True, session_age_h=2)
    _job(tmp_path, monkeypatch, "b0000001", None)
    os.makedirs(tmp_path / "b0000001", exist_ok=True)
    (tmp_path / "b0000001" / "state.json").write_text("not json", encoding="utf-8")
    k = _kind(conn, iid)
    assert k["kind"] != "broken" and k["broken"] is None


@pytest.mark.parametrize("state", ["done", "stopped"])
def test_b3_not_when_round_ended_cleanly(conn, tmp_path, monkeypatch, state):
    iid = _issue(conn, session=True, session_age_h=2)
    _job(tmp_path, monkeypatch, "b0000001", state)
    assert _kind(conn, iid)["kind"] == "idle"


def test_b3_not_when_round_older_than_14_days(conn, tmp_path, monkeypatch):
    iid = _issue(conn, session=True, session_age_h=15 * 24)
    _job(tmp_path, monkeypatch, "b0000001", "working")
    assert _kind(conn, iid)["kind"] == "idle"


def test_b3_not_when_live(conn, tmp_path, monkeypatch):
    iid = _issue(conn, session=True, session_age_h=2)
    _job(tmp_path, monkeypatch, "b0000001", "working")
    assert chain_state.broken_reason(conn, tracker.get(conn, iid), live={iid}) is None


def test_registry_unknown_never_broken(conn, tmp_path, monkeypatch):
    iid = _issue(conn, session=True, session_age_h=3)
    _log(conn, iid, B1_BLOCKED, 1)
    _job(tmp_path, monkeypatch, "b0000001", "working")
    k = _kind(conn, iid, live=None)
    assert k["kind"] != "broken" and k["broken"] is None and "세션 확인 불가" in k["why"]
    assert chain_state.broken_reason(conn, tracker.get(conn, iid), live=None) is None


def test_registry_unknown_skips_run_not_ask(conn):
    iid = _issue(conn, session=True)
    assert _kind(conn, iid, live=None)["kind"] == "idle"
    tracker.add_decision(conn, iid, title="q", body="b", options=["가", "나"])
    k = _kind(conn, iid, live=None)
    assert k["kind"] == "ask" and k["why"].endswith("· 세션 확인 불가")


def test_kind_of_writes_nothing(conn):
    iid = _issue(conn, session=True, session_age_h=3)
    _log(conn, iid, B1_BLOCKED, 1)
    before = conn.total_changes
    _kind(conn, iid)
    assert conn.total_changes == before


def test_live_ids_reads_registry_once(conn, monkeypatch):
    a, b = _issue(conn, session=True), tracker.create(conn, "둘", size="S")
    calls = []
    monkeypatch.setattr(sessguard, "registry_rows", lambda *x, **k: calls.append(1) or [{"bg": "b0000001", "sid": "", "status": "idle"}])
    monkeypatch.setattr(sessguard, "live_bound", lambda c, i, rows: [{"bg": "b"}] if i == a else [])
    assert chain_state.live_ids(conn, [a, b]) == {a} and len(calls) == 1


def test_live_ids_none_when_registry_unreadable(conn, monkeypatch):
    def boom(*a, **k):
        raise sessguard.RegistryError("못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", boom)
    assert chain_state.live_ids(conn, [1, 2]) is None


# ------------------------------------------------------------ build · open_chains · restart_text · find_handoff

def _child(conn, parent, **kw):
    iid = _issue(conn, **kw)
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (parent, iid))
    conn.commit()
    return iid


def test_build_root_tail_and_mid(conn):
    a = _issue(conn); b = _child(conn, a); c = _child(conn, b)
    tracker.update(conn, a, state="done")
    r = chain_state.build(conn, b, live=set())
    assert r["root"]["id"] == a
    assert [m["id"] for m in r["members"]] == [a, b, c]
    assert [m["role"] for m in r["members"]] == ["root", "mid", "tail"]
    assert [m["depth"] for m in r["members"]] == [0, 1, 2]
    assert [o["id"] for o in r["open"]] == [c, b]                   # 꼬리 먼저
    assert [o["role"] for o in r["open"]] == ["tail", "mid"]
    assert next(m for m in r["members"] if m["id"] == b)["cur"] is True
    assert sum(m["cur"] for m in r["members"]) == 1
    assert r["done"] is False and r["live_unknown"] is False
    for o in r["open"]:
        assert set(o) == {"id", "title", "state", "role", "kind", "word", "why", "miss", "restart", "handoff", "next", "at", "refs"}
        assert o["word"] == chain_state.KIND_WORD[o["kind"]]


def test_build_at_is_the_break_time_only_for_broken_rows(conn):
    """끊긴 구성원의 `at` 은 끊긴 시각(B1 은 실패 줄 시각), 안 끊긴 구성원은 ''."""
    a = _issue(conn); b = _child(conn, a)
    tracker.update(conn, a, state="done")
    _log(conn, b, B1_BLOCKED, 1)
    r = chain_state.build(conn, b, live=set())
    o = r["open"][0]
    assert o["kind"] == "broken" and o["at"] == conn.execute("SELECT at FROM issue_log WHERE issue_id=?", (b,)).fetchone()[0]
    calm = chain_state.build(conn, _issue(conn), live=set())["open"][0]
    assert calm["kind"] == "idle" and calm["at"] == ""


def test_build_members_carry_the_end_kind(conn):
    a = _issue(conn); b = _child(conn, a); c = _child(conn, b)
    tracker.update(conn, a, state="done", end_kind="인계")
    tracker.update(conn, b, state="done")
    by = {m["id"]: m for m in chain_state.build(conn, c, live=set())["members"]}
    assert by[a]["end"] == "인계" and by[b]["end"] == "" and by[c]["end"] == ""


def test_build_missing_issue_is_none(conn):
    assert chain_state.build(conn, 987654, live=set()) is None


def test_single_issue_chain(conn):                                  # #1866 꼴 단독
    a = _issue(conn)
    r = chain_state.build(conn, a, live=set())
    assert r["root"]["id"] == a and [o["id"] for o in r["open"]] == [a]
    assert r["open"][0]["role"] == "tail" and r["members"][0]["role"] == "tail"


def test_branches_give_several_tails_in_id_order(conn):
    a = _issue(conn)
    b = _child(conn, a); c = _child(conn, a); d = _child(conn, b)
    r = chain_state.build(conn, a, live=set())
    assert [o["id"] for o in r["open"]] == [c, d, a, b]
    assert [o["role"] for o in r["open"]] == ["tail", "tail", "mid", "mid"]


def test_idea_ancestor_is_not_a_member(conn):
    idea = tracker.create(conn, "조각", kind="idea")
    a = _issue(conn)
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (idea, a))
    conn.commit()
    b = _child(conn, a)
    r = chain_state.build(conn, b, live=set())
    assert r["root"]["id"] == a and idea not in [m["id"] for m in r["members"]]
    assert [m["depth"] for m in r["members"]] == [0, 1]


def test_done_chain_has_no_open(conn):
    a = _issue(conn)
    tracker.update(conn, a, state="done")
    r = chain_state.build(conn, a, live=set())
    assert r["done"] is True and r["open"] == []
    assert r["members"][0]["role"] == "root"


def test_outside_child_is_marked(conn):
    a = _issue(conn)
    b = _child(conn, a, tags=tracker.OUTSIDE_TAG)
    c = _child(conn, a)
    r = chain_state.build(conn, a, live=set())
    by = {m["id"]: m for m in r["members"]}
    assert by[b]["outside"] is True and by[c]["outside"] is False and by[a]["outside"] is False


def test_build_live_sentinel_reads_registry_but_none_means_unknown(conn, monkeypatch):
    a = _issue(conn, session=True)
    calls = []
    monkeypatch.setattr(sessguard, "registry_rows", lambda *x, **k: calls.append(1) or [])
    r = chain_state.build(conn, a)                                  # live 생략 → 직접 읽는다
    assert len(calls) == 1 and r["live_unknown"] is False
    r = chain_state.build(conn, a, live=None)                       # 명시 None = 레지스트리 모름
    assert len(calls) == 1 and r["live_unknown"] is True
    assert r["open"][0]["why"].endswith("· 세션 확인 불가")


def test_build_unreadable_registry_sets_live_unknown(conn, monkeypatch):
    a = _issue(conn, session=True)

    def boom(*x, **k):
        raise sessguard.RegistryError("못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", boom)
    assert chain_state.build(conn, a)["live_unknown"] is True


# ------------------------------------------------------------ build(work=True) — 일 층(이슈 #20134 판 B)

def _came_from(conn, iid, origin):
    """손으로 넣는 `from_id` — 만들 때 규칙(`tracker._resolve_from`)을 거치지 않는다. 처음 쪽보다 늦게 생긴 꼴로 둔다."""
    conn.execute("UPDATE issue SET from_id=?, created=? WHERE id=?", (origin, _ts(1), iid))
    conn.execute("UPDATE issue SET created=? WHERE id=?", (_ts(10), origin))
    conn.commit()


BUILD_KEYS = {"root", "members", "open", "done", "live_unknown"}


def test_build_without_work_has_no_work_key(conn):
    a = _issue(conn)
    b = _issue(conn, session=True)
    _came_from(conn, b, a)
    assert set(chain_state.build(conn, a, live=set())) == BUILD_KEYS
    assert set(chain_state.build(conn, a, live=set(), work=False)) == BUILD_KEYS


def test_build_work_adds_blockers_from_from_id(conn):
    a = _issue(conn, state="done")
    b = _issue(conn, session=True)
    _came_from(conn, b, a)
    out = chain_state.build(conn, a, live=set(), work=True)
    assert set(out) == BUILD_KEYS | {"work"}
    assert [m["id"] for m in out["members"]] == [a] and out["open"] == [] and out["done"] is True   # 부모 칸 사슬은 그대로
    w = out["work"]
    assert w["first"]["id"] == a and w["blocking"] == [b] and w["left"] == []
    assert [o["id"] for o in w["open"]] == [b]
    o = w["open"][0]
    assert set(o) == {"id", "title", "state", "role", "kind", "word", "why", "miss", "restart", "handoff", "next", "at", "refs"}
    k = _kind(conn, b, live=set())                                       # 같은 `kind_of` 판정이다
    assert o["kind"] == k["kind"] == "idle" and (o["word"], o["why"]) == (k["word"], k["why"])
    assert o["restart"] == chain_state.LAUNCH_AGAIN.format(n=b)          # 세션이 있었다 → 다음 회차


def test_build_work_open_skips_parent_chain_and_keeps_left(conn):
    """부모 칸 사슬 안의 열린 것은 기존 `open` 에만 있고, 사슬 밖의 열린 막는 것 다음에 열린 남겨 둔 것이 선다."""
    a = _issue(conn)
    c = _child(conn, a)
    b = _issue(conn, session=True)
    d = _issue(conn)                                                     # 안 띄운 이어 생긴 것 → 남겨 둔 것
    _came_from(conn, b, a)
    _came_from(conn, d, a)
    out = chain_state.build(conn, a, live=set(), work=True)
    assert sorted(o["id"] for o in out["open"]) == [a, c]
    assert out["work"]["blocking"] == [a, c, b] and out["work"]["left"] == [d]
    assert [o["id"] for o in out["work"]["open"]] == [b, d]


def test_build_work_error_keeps_chain_keys(conn, monkeypatch):
    a = _issue(conn)
    b = _child(conn, a)
    plain = chain_state.build(conn, a, live=set())

    def boom(*x, **k):
        raise RuntimeError("일 계산\n터짐")
    monkeypatch.setattr(chain_state.workspan, "work_of", boom)
    out = chain_state.build(conn, a, live=set(), work=True)
    assert out["work"] == {"error": "RuntimeError: 일 계산 터짐"}
    assert {k: out[k] for k in BUILD_KEYS} == plain and [m["id"] for m in out["members"]] == [a, b]


@pytest.mark.parametrize("where", ["row", "next"])
def test_build_work_row_error_keeps_chain_keys(conn, monkeypatch, where):
    """사슬 밖 일 층 행(`_open_row`)이나 그 `next` 채우기가 터져도 `work` 만 실패 표지이고 기존 키는 work 없는 호출과 같다."""
    import now_model
    a = _issue(conn)
    c = _child(conn, a)
    b = _issue(conn, session=True)
    _came_from(conn, b, a)
    plain = chain_state.build(conn, a, live=set())
    if where == "row":
        real = chain_state._open_row

        def boom(conn_, r, *x, **k):
            if r["id"] == b:
                raise ValueError("행 터짐")
            return real(conn_, r, *x, **k)
        monkeypatch.setattr(chain_state, "_open_row", boom)
    else:
        real = now_model.next_pans

        def boom(conn_, iid, **k):
            if iid == b:
                raise ValueError("행 터짐")
            return real(conn_, iid, **k)
        monkeypatch.setattr(now_model, "next_pans", boom)
    out = chain_state.build(conn, a, live=set(), work=True)
    assert out["work"] == {"error": "ValueError: 행 터짐"}
    assert {k: out[k] for k in BUILD_KEYS} == plain and sorted(o["id"] for o in out["open"]) == [a, c]


def test_build_work_reads_registry_once(conn, monkeypatch):
    a = _issue(conn, state="done")
    b = _issue(conn, session=True)
    _came_from(conn, b, a)
    seen = []
    real = chain_state.live_ids
    monkeypatch.setattr(chain_state, "live_ids", lambda c, ids: seen.append(list(ids)) or real(c, ids))
    monkeypatch.setattr(sessguard, "registry_rows", lambda *x, **k: [])
    out = chain_state.build(conn, a, work=True)
    assert len(seen) == 1 and a in seen[0] and b in seen[0]
    assert out["live_unknown"] is False and out["work"]["open"][0]["id"] == b


def test_build_judges_mid_member_too(conn):                         # 열린 부모가 끊겼는데 자식이 열려 있어도 숨기지 않는다
    a = _issue(conn, session=True, session_age_h=3)
    _log(conn, a, B1_BLOCKED, 1)
    b = _child(conn, a)
    r = chain_state.build(conn, a, live=set())
    mid = next(o for o in r["open"] if o["id"] == a)
    assert mid["role"] == "mid" and mid["kind"] == "broken" and "launch-blocked" in mid["miss"]
    assert mid["restart"].startswith("막힌 원인부터 복구") and str(a) in mid["restart"]


def test_build_next_is_capped_at_three(conn, monkeypatch):
    import now_model
    a = _issue(conn)
    seen = []

    def fake(c, i, cap=20):                      # 진짜 next_pans 처럼 cap 을 지켜야 시험이 뜻을 가진다
        seen.append(cap)
        return [{"id": n, "title": "t", "auto": False} for n in range(5)][:cap]

    monkeypatch.setattr(now_model, "next_pans", fake)
    nxt = chain_state.build(conn, a, live=set())["open"][0]["next"]
    assert seen == [3] and [n["id"] for n in nxt] == [0, 1, 2]


def test_build_dep_row_names_the_real_predecessor(conn):
    pre = _issue(conn)
    a = _issue(conn)
    assert tracker.add_dep(conn, a, pre) is None
    o = next(o for o in chain_state.build(conn, a, live=set())["open"] if o["id"] == a)
    assert o["kind"] == "dep" and o["restart"] == f"선행 #{pre} 끝내기"
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=?", (a,))     # 제안만 된 선행은 막지 않는다
    conn.commit()
    o = next(o for o in chain_state.build(conn, a, live=set())["open"] if o["id"] == a)
    assert o["kind"] == "idle"


def test_idea_with_two_children_makes_two_chains(conn):
    idea = tracker.create(conn, "조각", kind="idea")
    a = _issue(conn); b = _issue(conn)
    conn.execute("UPDATE issue SET parent_id=? WHERE id IN (?, ?)", (idea, a, b))
    conn.commit()
    c = _child(conn, a)
    ra, rb = chain_state.build(conn, a, live=set()), chain_state.build(conn, b, live=set())
    assert [m["id"] for m in ra["members"]] == [a, c] and ra["root"]["id"] == a
    assert [m["id"] for m in rb["members"]] == [b] and rb["root"]["id"] == b
    assert [m["id"] for m in chain_state.build(conn, c, live=set())["members"]] == [a, c]
    res = chain_state.open_chains(conn, live=set())
    assert sorted(_chains_by_root(res)) == [a, b] and len(res) == 2
    assert [t["id"] for ch in res for t in ch["tails"] if ch["root"]["id"] == a] == [c]


def test_build_writes_nothing(conn):
    a = _issue(conn, session=True, session_age_h=3)
    _child(conn, a)
    conn.commit()
    before = conn.total_changes
    chain_state.build(conn, a, live=set())
    assert conn.total_changes == before


def test_restart_text_b1_and_handoff():
    k = {"kind": "broken", "broken": {"code": "B1"}}
    assert chain_state.restart_text(k, 7, had_session=True, handoff="") == "막힌 원인부터 복구 → 관제소에서 띄우기 (issue-launch 7)"
    assert chain_state.restart_text(k, 7, had_session=True, handoff="/x/HANDOFF.md").startswith("HANDOFF.md 부터 읽기 → ")
    assert chain_state.restart_text(k, 7, had_session=True, handoff="/x/HANDOFF.md").endswith("(issue-launch 7)")


def test_restart_text_matrix():
    def rt(kind, **kw):
        broken = kw.pop("broken", None)
        return chain_state.restart_text({"kind": kind, "broken": broken}, 7, had_session=kw.pop("had", True), handoff="")
    assert rt("broken", broken={"code": "B2"}) == '결과 리포트 뒤 닫기 (issue-close 7 "<요약>" --end 완료) — 다음 판이 있으면 닫기가 이어 띄운다'
    assert rt("broken", broken={"code": "B3"}) == "다음 회차 띄우기 (issue-launch 7)"
    assert rt("idle") == "다음 회차 띄우기 (issue-launch 7)"
    assert rt("idle", had=False) == "첫 회차 띄우기 (issue-launch 7)"
    assert rt("ask") == "결정에 답하기"
    assert rt("archived") == "보관 해제 뒤 다시 고르기"
    for kind in ("wait", "merge", "run", "held"):
        assert rt(kind) == ""
    # 선행 번호는 kind 딕셔너리의 why 에서 못 읽으니 dep 만 번호를 따로 받는다
    assert chain_state.restart_text({"kind": "dep", "broken": None, "deps": [3, 5]}, 7, had_session=False, handoff="") == "선행 #3 끝내기"


def test_restart_text_no_handoff_prefix_when_nothing_to_do():
    assert chain_state.restart_text({"kind": "run", "broken": None}, 7, had_session=True, handoff="/x/HANDOFF.md") == ""


def test_find_handoff(tmp_path, monkeypatch):
    import config
    repo = tmp_path / "repo"
    (repo / ".worktrees" / "i42-x").mkdir(parents=True)
    (repo / ".worktrees" / "i42-x" / "HANDOFF.md").write_text("h")
    (repo / ".worktrees" / "i4-y").mkdir()                          # 폴더는 있고 HANDOFF 는 없다
    (repo / ".claude" / "worktrees" / "i7_z").mkdir(parents=True)
    (repo / ".claude" / "worktrees" / "i7_z" / "HANDOFF.md").write_text("h")
    (repo / ".claude" / "worktrees" / "i77-q").mkdir()
    (repo / ".claude" / "worktrees" / "i77-q" / "HANDOFF.md").write_text("h")
    monkeypatch.setattr(config, "MERGE_REPOS", {"t": {"path": str(repo)}})
    assert chain_state.find_handoff(42) == str(repo / ".worktrees" / "i42-x" / "HANDOFF.md")
    assert chain_state.find_handoff(4) == ""                        # i42 가 4 로 안 잡힌다
    assert chain_state.find_handoff(7) == str(repo / ".claude" / "worktrees" / "i7_z" / "HANDOFF.md")
    assert chain_state.find_handoff(777) == ""
    monkeypatch.setattr(config, "MERGE_REPOS", {"t": {"path": str(tmp_path / "없음")}})
    assert chain_state.find_handoff(42) == ""


def test_find_handoff_picks_first_sorted_path(tmp_path, monkeypatch):
    import config
    repo = tmp_path / "repo"
    for sub in (".worktrees", ".claude/worktrees"):
        d = repo / sub / "i9-a"
        d.mkdir(parents=True)
        (d / "HANDOFF.md").write_text("h")
    monkeypatch.setattr(config, "MERGE_REPOS", {"t": {"path": str(repo)}})
    assert chain_state.find_handoff(9) == str(sorted([repo / ".worktrees" / "i9-a", repo / ".claude" / "worktrees" / "i9-a"])[0] / "HANDOFF.md")


def test_build_carries_handoff_into_restart(tmp_path, monkeypatch, conn):
    import config
    a = _issue(conn)
    d = tmp_path / "r" / ".worktrees" / f"i{a}-w"
    d.mkdir(parents=True)
    (d / "HANDOFF.md").write_text("h")
    monkeypatch.setattr(config, "MERGE_REPOS", {"t": {"path": str(tmp_path / "r")}})
    o = chain_state.build(conn, a, live=set())["open"][0]
    assert o["handoff"] == str(d / "HANDOFF.md")
    assert o["restart"] == f"HANDOFF.md 부터 읽기 → 첫 회차 띄우기 (issue-launch {a})"


def _chains_by_root(res):
    return [c["root"]["id"] for c in res]


def test_open_chains_sorts_broken_first(conn):
    idle = _issue(conn)
    ask = _issue(conn)
    tracker.add_decision(conn, ask, title="q", body="b", options=["가", "나"])
    brk = _issue(conn, session=True, session_age_h=3)
    _log(conn, brk, B1_BLOCKED, 1)
    other = _issue(conn, tags="hold:no-launch")                      # held → 나머지
    res = chain_state.open_chains(conn, live=set())
    assert _chains_by_root(res) == [brk, ask, idle, other]
    assert res[0]["tails"][0]["kind"] == "broken" and res[0]["broken_mid"] == []


def test_open_chains_same_kind_orders_tail_id_descending(conn):
    a, b, c = _issue(conn), _issue(conn), _issue(conn)
    assert _chains_by_root(chain_state.open_chains(conn, live=set())) == [c, b, a]


def test_open_chains_lists_broken_mid_and_skips_done(conn):
    a = _issue(conn, session=True, session_age_h=3)
    _log(conn, a, B1_BLOCKED, 1)
    b = _child(conn, a)
    done = _issue(conn)
    tracker.update(conn, done, state="done")
    res = chain_state.open_chains(conn, live=set())
    assert _chains_by_root(res) == [a]                               # 닫힌 사슬은 없다
    c = res[0]
    assert [t["id"] for t in c["tails"]] == [b] and [m["id"] for m in c["broken_mid"]] == [a]
    assert c["tails"][0]["role"] == "tail" and c["broken_mid"][0]["role"] == "mid"


def test_open_chains_includes_archived_only_chain(conn):
    a = _issue(conn)
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", (_day(5), a))
    conn.commit()
    res = chain_state.open_chains(conn, live=set())
    assert _chains_by_root(res) == [a] and res[0]["tails"][0]["kind"] == "archived"


def test_open_chains_reads_registry_once(conn, monkeypatch):
    a = _issue(conn, session=True)
    b = _child(conn, a)
    _issue(conn)
    _issue(conn)
    calls = []
    monkeypatch.setattr(sessguard, "registry_rows", lambda *x, **k: calls.append(1) or [])
    res = chain_state.open_chains(conn)
    assert len(calls) == 1 and len(res) == 3


def test_open_chains_explicit_none_means_unknown(conn, monkeypatch):
    _issue(conn, session=True)
    calls = []
    monkeypatch.setattr(sessguard, "registry_rows", lambda *x, **k: calls.append(1) or [])
    res = chain_state.open_chains(conn, live=None)
    assert calls == [] and res[0]["tails"][0]["why"].endswith("· 세션 확인 불가")


def test_chain_state_import_stays_light():
    import subprocess
    import sys
    out = subprocess.run([sys.executable, "-c",
                          "import sys; sys.path.insert(0,'.'); import pan_check, chain_state; "
                          "print('issues' in sys.modules, 'batch' in sys.modules, 'now_model' in sys.modules, 'flow' in sys.modules)"],
                         capture_output=True, text=True, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assert out.stdout.split() == ["False"] * 4, out.stderr


def test_open_chains_ranks_by_any_tail_or_broken_mid(conn):
    ask = _issue(conn)
    tracker.add_decision(conn, ask, title="q", body="b", options=["가", "나"])
    # 둘째 꼬리가 끊긴 사슬 — 첫 꼬리는 아직 안 띄웠다
    r1 = _issue(conn)
    _child(conn, r1)
    t2 = _child(conn, r1, session=True, session_age_h=3)
    _log(conn, t2, B1_BLOCKED, 1)
    # 끊긴 중간이 있는 사슬 — 꼬리는 아직 안 띄웠다
    r2 = _issue(conn, session=True, session_age_h=3)
    _log(conn, r2, B1_BLOCKED, 1)
    _child(conn, r2)
    res = chain_state.open_chains(conn, live=set())
    assert _chains_by_root(res) == [r2, r1, ask]                   # 둘 다 끊김 갈래, 큰 꼬리 id 먼저 · ask 는 뒤


# ---------------------------------------------------------------- #1955 — 리뷰 작은 결함 정리

@pytest.mark.parametrize("text", [
    "[머지 수리 보류] i9-x (큐 7 · 머지 실패(conflict)) — 이 이슈에 산 세션이 있다 — 산 세션이 끝나면 tick 이 다시 띄운다",
    "[머지 재개] 같은 이슈 — 넘긴 세션 b1234567 정지 예약 실패: timeout",
])
def test_b1_ignores_failure_word_that_is_not_a_launch_miss(conn, text):
    """다른 줄 제목·발사와 무관한 실패에 든 「실패」는 끊김이 아니다(#1955) — 맨 부분 문자열로 세면 거짓 끊김."""
    iid = _issue(conn, session=True, session_age_h=3)
    _log(conn, iid, text, 1)
    k = _kind(conn, iid)
    assert k["kind"] != "broken" and k["broken"] is None


@pytest.mark.parametrize("text", [
    "[머지 재개] 같은 이슈 — 산 세션 b1234567 전달 실패: 그 세션의 소켓을 못 찾았다",
    "[머지 재개] 같은 이슈 — 세션 확인 실패, 띄우지 않음: registry",
    "[push 재개 끔] 연속 3회 발사 실패 — `wait:push` 를 뗐다. 마지막 사유: x",
])
def test_b1_still_catches_launch_misses_without_launch_code(conn, text):
    iid = _issue(conn, session=True, session_age_h=3)
    _log(conn, iid, text, 1)
    assert _kind(conn, iid)["kind"] == "broken"


def test_b1_fail_words_are_what_the_writers_write():
    """B1 의 실패 말이 쓰는 쪽(batch) 줄 꼴과 같은지 — 낱말이 파일 어딘가에 있는지가 아니라 그 말을 남기는 줄 자체를 잰다
    (같은 낱말이 batch 의 다른 줄·주석에도 있어 낱말만 찾으면 쓰는 줄이 바뀌어도 초록이다). 쓰는 쪽이 문구를 바꾸면 B1 이 조용히
    끊김을 놓친다."""
    src = open(os.path.join(os.path.dirname(chain_state.__file__), "batch.py"), encoding="utf-8").read()
    writers = {
        "발사 실패": r'f"\[push 재개 끔\] 연속 \{PUSH_FAIL_OFF\}회 발사 실패',
        "전달 실패": r'f"\{live_head\} 산 세션 \{[^}]+\} 전달 실패',       # 기본 머리는 `SELF_RESUME_TAG`, 이슈 행의 예약만 제 머리다
        "세션 확인 실패": r'f"\{unknown_head\} 세션 확인 실패, 띄우지 않음',
    }
    for w in chain_state.B1_FAIL_WORDS:
        if w.startswith("launch-"):
            continue
        assert w in writers, f"{w} 를 남기는 줄의 꼴을 이 시험에 적어라"
        assert re.search(writers[w], src), w
    assert "실패" not in chain_state.B1_FAIL_WORDS


# ---------------------------------------------------------------- #1957 — B1 에 남은 두 꼴(쓰는 함수가 남긴 줄로 잰다)

BLOCKED_LINE = "launch-blocked: 프리플라이트 실패 — x: 경로 없음"


def _land(conn, monkeypatch, x):
    """머지 워커의 착지 뒤 재개를 그대로 돌린다 — 후속 발사는 막히고 알림은 보내지 않는다."""
    import issues
    import merge_worker
    import notify
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: BLOCKED_LINE)
    monkeypatch.setattr(notify, "emit", lambda *a, **k: None)
    merge_worker._resume_waiters(conn, {"id": 0, "issue_id": x, "branch": f"i{x}-land", "pan": 0, "base": "main"},
                                 "ddddddddd")


def test_b1_does_not_count_waiter_summary_on_merged_issue(conn, monkeypatch):
    """머지된 이슈 X 에 남는 대기 후속 요약 줄은 남(#Y)의 발사 실패다 — X 는 끊김이 아니고, 실패는 Y 쪽 줄로 Y 가 끊김이다."""
    x = _issue(conn, session=True, session_age_h=3)
    y = tracker.create(conn, "후속", size="S", parent_id=x, tags="wait:merge")
    _land(conn, monkeypatch, x)
    summary = [e["text"] for e in tracker.logs(conn, x) if e["text"].startswith("[머지 재개 실패]")]
    assert len(summary) == 1 and chain_state.B1_OTHERS_SUMMARY.match(summary[0]) and "launch-blocked" in summary[0]
    k = _kind(conn, x)
    assert k["kind"] != "broken" and k["broken"] is None
    ky = _kind(conn, y)
    assert ky["kind"] == "broken" and ky["broken"]["code"] == "B1" and "launch-blocked" in ky["broken"]["miss"]


def test_b1_still_counts_merged_issue_own_wake_failure(conn, monkeypatch):
    """X 자신의 깨우기 실패는 요약 줄을 빼도 제 줄(`SELF_RESUME_TAG`)로 여전히 끊김이다."""
    import batch
    x = _issue(conn, session=True, session_age_h=3)
    tracker.create(conn, "후속", size="S", parent_id=x, tags="wait:merge")
    _land(conn, monkeypatch, x)
    _log(conn, x, f"{batch.SELF_RESUME_TAG} 머지 ddddddddd 착지 · blocked — {BLOCKED_LINE}", 0)
    k = _kind(conn, x)
    assert k["kind"] == "broken" and k["broken"]["miss"].startswith(batch.SELF_RESUME_TAG)


def test_kind_of_dep_carries_deps_and_build_asks_once(conn, monkeypatch):
    first = _issue(conn)
    later = _issue(conn)
    tracker.add_dep(conn, later, first)
    assert _kind(conn, later)["deps"] == [first]
    calls = []
    real = tracker.open_blockers_map
    monkeypatch.setattr(tracker, "open_blockers_map", lambda c, ids: (calls.append(tuple(ids)), real(c, ids))[1])
    r = chain_state.build(conn, later, live=set())
    assert [c for c in calls if later in c] == [(later,)]
    assert next(o for o in r["open"] if o["id"] == later)["restart"] == f"선행 #{first} 끝내기"


def test_members_depth_starts_at_zero_under_idea(conn):
    idea = tracker.create(conn, "조각", kind="idea")
    a = tracker.create(conn, "A", size="S", parent_id=idea)
    a2 = tracker.create(conn, "A2", size="S", parent_id=a)
    tracker.create(conn, "B", size="S", parent_id=idea)
    rows = chain_state.members(conn, a2)
    assert [(r["id"], r["_depth"]) for r in rows] == [(a, 0), (a2, 1)]
    assert [m["id"] for m in chain_state.build(conn, a2, live=set())["members"]] == [a, a2]


# ---------------------------------------------------------------- #20018 — 예약·지난 예약·닫을 차례

def _pans(*states):
    """상태 글마다 판 하나인 장부 본문 — 빈 글은 손 안 댄 판."""
    n = len(states)
    return ("머리 글\n<!-- 이정표:시작 -->\n## 판 장부\n\n"
            + "".join(f"### 판 {k}/{n} — 판{k}\n크기: M\n" + (f"상태: {s}\n" if s else "") + "\n"
                      for k, s in enumerate(states, 1)) + "<!-- 이정표:끝 -->\n")


DONE = "끝남 abc1234"


def _until(delta, cond="이레 지켜보기"):
    return f"기다림 {_day(delta)} — {cond}"


def _ours(conn, iid):
    tracker.add_event(conn, "pan_wait_block", issue_id=iid)


@pytest.mark.parametrize("state", ["open", "doing", "hold"])
def test_reserved_issue_is_resv_in_any_state(conn, tmp_path, monkeypatch, state):      # #2294 꼴
    """머지가 착지했고 회차가 끊긴 꼴이어도 남은 판이 모두 기다림이면 예약이다."""
    iid = _issue(conn, body=_pans(DONE, _until(6)), state=state, session=True, session_age_h=3)
    _merge(conn, iid, "merged", age_h=2)
    _job(tmp_path, monkeypatch, "b0000001", "working")
    if state == "hold":
        _ours(conn, iid)
    for live in (frozenset(), None):                           # 앞날 예약은 세션 등록부를 못 읽어도 안다
        k = _kind(conn, iid, live=live)
        assert k["kind"] == "resv" and k["word"] == f"예약 {_day(6)[5:]}" and k["broken"] is None
        assert (k["resv"].at, k["resv"].pan, k["resv"].left) == (_day(6), 2, 1)
        assert k["short"] == "뜨면 먼저: 이레 지켜보기" and "판 2/2" in k["why"] and "보류" not in k["why"]


def test_reservation_says_which_target_has_not_come(conn):      # #20525 꼴(이슈 #20537)
    """조건 글에 깨울 대상이 있으면 목록 행의 짧은 까닭은 아직 안 온 대상이다. 산 세션이 남아 갈래가 run 이어도 같은 글을 싣는다."""
    other = _issue(conn)
    iid = _issue(conn, body=_pans(DONE, _until(6, f"긴 조건 글 [깨울 대상: #{other}]")), state="doing")
    k, run = _kind(conn, iid, live=frozenset()), _kind(conn, iid, live=frozenset({iid}))
    assert k["kind"] == "resv" and k["short"] == f"#{other} 닫힘 기다림" and "긴 조건 글" in k["why"]
    assert run["kind"] == "run" and run["short"] == "" and run["waits_on"] == k["waits_on"] == k["short"]


def test_human_hold_with_a_date_stays_held(conn):
    iid = _issue(conn, body=_pans(_until(6)), state="hold")
    k = _kind(conn, iid)
    assert k["kind"] == "held" and k["word"] == "보류" and k["resv"] is None
    assert k["why"] == f"보류 · {_day(6)[5:]} 예약 멈춤" and k["short"] == f"{_day(6)[5:]} 예약 멈춤"


def test_past_reservation(conn):
    missed = _issue(conn, body=_pans(_until(-3)), state="doing")
    k = _kind(conn, missed)
    assert k["kind"] == "past" and k["word"] == f"지난 예약 {_day(-3)[5:]}" and k["resv"].past
    assert k["short"] == k["resv"].why == "그때 안 떴다 · 막은 것이 풀리면 10분 안에 뜬다"     # 10분 tick 이 깨운다(이슈 #20485 3-2)
    stale = _issue(conn, body=_pans(_until(0)), state="doing")
    assert _kind(conn, stale)["kind"] == "resv"                # 오늘이고 아직 안 깨웠다
    _log(conn, stale, f"[판 깨움] 판 1 {_day(0)} — launched", 0)
    assert _kind(conn, stale)["kind"] == "past"
    assert _kind(conn, stale, live={stale})["kind"] == "run"


def test_past_and_close_need_the_registry(conn):
    for body in (_pans(_until(-3)), _pans(DONE)):
        k = _kind(conn, _issue(conn, body=body, state="doing"), live=None)
        assert k["kind"] == "idle" and k["why"].endswith("세션 확인 불가")
    ours = _issue(conn, body=_pans(_until(-3)), state="hold")      # 기계 보류는 이때도 사람 보류로 읽히지 않는다
    _ours(conn, ours)
    assert _kind(conn, ours, live=None)["kind"] == "idle"


def test_all_pans_finished_is_close(conn):                                 # #1520 꼴
    iid = _issue(conn, body=_pans(DONE, "안 함 1.1", DONE), state="hold", session=True, session_age_h=3)
    _ours(conn, iid)
    k = _kind(conn, iid)
    assert k["kind"] == "close" and k["word"] == "닫을 차례" and k["short"] == "3판 모두 끝남" and k["broken"] is None
    assert chain_state.row_text(k) == "닫을 차례 · 3판 모두 끝남"


def test_close_beats_b2_and_keeps_its_trace(conn):
    """머지 착지 뒤 안 닫힌 장부 이슈 — 갈래는 닫을 차례이고 B2 흔적은 아침 점검이 읽게 `broken` 에 남는다."""
    iid = _issue(conn, body=_pans(DONE), session=True, session_age_h=3)
    _merge(conn, iid, "merged", age_h=1)
    k = _kind(conn, iid)
    assert k["kind"] == "close" and k["broken"]["code"] == "B2"


def test_closed_issue_is_never_one_of_the_new_kinds(conn):
    for body in (_pans(DONE), _pans(_until(-3)), _pans(_until(3))):
        iid = _issue(conn, body=body)
        conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
        conn.commit()
        assert _kind(conn, iid)["kind"] == "idle"


def test_order_of_the_new_kinds(conn):
    """설계서 3절 표 — 결정, 선행, 보관, 사람이 띄울 판이 예약보다 앞이다. 남의 사건은 예약을 못 이긴다(아래 문과 같은 말)."""
    body = _pans(_until(6))
    ask = _issue(conn, body=body)
    tracker.add_decision(conn, ask, title="q", body="b", options=["가", "나"])
    dep = _issue(conn, body=body)
    tracker.add_dep(conn, dep, _issue(conn))
    arch = _issue(conn, body=body)
    tracker.archive(conn, arch, _day(30))
    manual = _issue(conn, body=body, tags=tracker.NO_LAUNCH_TAG)
    push = _issue(conn, body=body, tags="wait:push")
    assert [_kind(conn, i)["kind"] for i in (ask, dep, arch, manual, push)] == ["ask", "dep", "archived", "held", "resv"]
    k = _kind(conn, manual)
    assert k["word"] == "사람이 띄울 판" and k["resv"].at == _day(6)        # 그날이 와도 안 뜬다고 말할 재료


@pytest.mark.parametrize("day", [6, 0, -3])
@pytest.mark.parametrize("tags,own", [("wait:push", False), ("wait:merge", False), ("wait:merge", True),
                                      ("wait:merge,wait:push", False), ("wait:merge,wait:push", True)])
def test_event_wait_over_a_date_says_what_the_launch_gate_does(conn, day, tags, own):
    """화면이 「다음 push 뒤」라는데 문은 날짜까지 막으면 사람은 안 올 것을 기다린다. 앞날 예약이면 남의 사건은 문이 막으므로 날짜를
    말하고, 자기 머지를 기다린다고 건 것만 이긴다(「머지되면」). 지난 예약은 문이 사건을 안 막는다."""
    import issues
    import launchgate
    pre = _issue(conn)
    iid = _issue(conn, body=_pans(_until(day)), state="doing", tags=tags)
    assert tracker.add_dep(conn, iid, pre) is None
    tracker.update(conn, pre, state="done")                    # 선행은 끝났고 그 머지가 아직 열려 있다
    _merge(conn, pre, "waiting")
    if own:
        rid = _merge(conn, iid, "waiting")
        tracker.merge_req_mark(conn, rid, "failed")            # 수리 세션이 같은 브랜치를 다시 올렸다 — 자기 대기는 살아 있다
        assert tracker.merge_req_create(conn, _issue(conn), tracker.merge_req(conn, rid)["branch"], "초록")
        tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, detail=str(rid))
    _old(conn, iid, pre)
    k, row = _kind(conn, iid), tracker.get(conn, iid)
    assert launchgate.block(conn, row, by="own") is None
    if day < 0:
        assert launchgate.block(conn, row, by="event") is None and k["kind"] == "wait"
    elif own:
        assert (k["kind"], k["word"], k["wait"]["tag"]) == ("wait", "예약 · 머지되면", "wait:merge")
    else:
        assert launchgate.block(conn, row, by="event") == f"{_day(day)[5:]} 예약이다"
        assert k["kind"] == "resv" and "wait" not in k and k["resv"].at == _day(day)


def test_a_dead_self_merge_with_a_push_tag_still_says_the_date(conn):
    """자기 머지가 더는 안 오면 남은 push 태그는 예약을 못 이긴다 — 다음에 뜨는 때는 날짜다."""
    iid, _rid = _self_wait(conn, "failed")
    tracker.update(conn, iid, body=_pans(_until(6)), tags="wait:merge,wait:push")
    _old(conn, iid)
    assert _kind(conn, iid)["kind"] == "resv"


def test_reservation_made_after_the_launch_failure_skips_b1(conn):
    import pan_ledger
    iid = _issue(conn, body=_pans("진행"), state="doing", session=True, session_age_h=3)
    _log(conn, iid, B1_BLOCKED, 2)
    assert _kind(conn, iid)["kind"] == "broken"
    assert pan_ledger.apply(conn, iid, 1, _until(6))[0] == 200
    assert _kind(conn, iid)["kind"] == "resv"
    _log(conn, iid, B1_BLOCKED, 0)                                # 예약을 잡은 뒤 또 막혔다
    assert _kind(conn, iid)["kind"] == "broken"


def test_old_reservation_does_not_hide_b1(conn):
    iid = _issue(conn, body=_pans(_until(6)), state="doing", session=True, session_age_h=3)
    _log(conn, iid, B1_BLOCKED, 1)
    assert _kind(conn, iid)["kind"] == "broken"


def test_archived_reservation_has_no_cut_trace(conn, tmp_path, monkeypatch):
    iid = _issue(conn, body=_pans(_until(6)), session=True, session_age_h=2)
    _job(tmp_path, monkeypatch, "b0000001", "working")
    tracker.archive(conn, iid, _day(30))
    k = _kind(conn, iid)
    assert k["kind"] == "archived" and k["broken"] is None


# B3 유예 — 마지막 세션의 기록이 방금까지 움직였으면 끊김이 아니다(#20017 의 거짓 끊김)

def _z(minutes):
    at = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=minutes)
    return at.strftime("%Y-%m-%dT%H:%M:%S.000Z")


@pytest.mark.parametrize("state_min, line_min, want", [(5, None, "idle"), (90, None, "broken"), (90, 5, "idle"),
                                                       (90, 45, "broken"), (None, 5, "idle")])
def test_b3_waits_until_the_job_record_is_quiet(conn, tmp_path, monkeypatch, state_min, line_min, want):
    iid = _issue(conn, session=True, session_age_h=3)
    _job(tmp_path, monkeypatch, "b0000001", "working")
    st = {"state": "working"} | ({"updatedAt": _z(state_min)} if state_min is not None else {})
    (tmp_path / "b0000001" / "state.json").write_text(json.dumps(st), encoding="utf-8")
    if line_min is not None:
        (tmp_path / "b0000001" / "timeline.jsonl").write_text(
            json.dumps({"at": _z(line_min), "state": "working"}) + "\n", encoding="utf-8")
    assert _kind(conn, iid)["kind"] == want


# 기다리던 사건이 사라졌다(B4, 설계서 2절 끝) — 머지와 자리만 판정하고 push 는 안 본다

def _old(conn, *iids):
    """방금 생기거나 닫힌 꼴이 아니게 — 유예(`SETTLE_MIN`)를 지난 시각으로 민다."""
    for i in iids:
        conn.execute("UPDATE issue SET updated=?, done_at=CASE WHEN state='done' THEN ? END WHERE id=?",
                     (_ts(3), _ts(3), i))
    conn.commit()


def _self_wait(conn, state, age_h=3):
    import issues
    iid = _issue(conn, tags="wait:merge", session=True, session_age_h=5)
    rid = _merge(conn, iid, "waiting")
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, detail=str(rid))
    tracker.merge_req_mark(conn, rid, state)
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (_ts(age_h), rid))
    _old(conn, iid)
    return iid, rid


@pytest.mark.parametrize("state", ["failed", "canceled", "merged"])
def test_self_merge_that_will_not_come_is_broken(conn, state):
    iid, rid = _self_wait(conn, state)
    k = _kind(conn, iid)
    assert k["kind"] == "broken" and k["broken"]["code"] == "B4" and str(rid) in k["miss"]
    word = chain_state.B4_MERGE_STATE[state]
    assert chain_state.row_text(k) == f"띄울 차례 · 기다리던 머지가 안 옴 · 이 이슈 {word}"
    assert chain_state.ref_ids(k) == []                            # 자기 머지 — 링크할 남의 이슈가 없다
    assert _kind(conn, iid, live=None)["kind"] == "wait"
    fresh, _rid = _self_wait(conn, state, age_h=0)                 # 방금 끝난 요청 — 깨우기나 수리가 아직 손대는 중일 수 있다
    k = _kind(conn, fresh)
    assert k["kind"] == "wait" and k["word"] == "예약 · 머지되면"


def test_self_merge_reregistered_on_the_same_branch_is_still_waited(conn):
    iid, rid = _self_wait(conn, "failed")
    assert tracker.merge_req_create(conn, _issue(conn), tracker.merge_req(conn, rid)["branch"], "초록")
    assert _kind(conn, iid)["kind"] == "wait"


def test_self_wait_without_a_request_row_is_broken(conn):
    iid, rid = _self_wait(conn, "failed")
    conn.execute("DELETE FROM merge_request WHERE id=?", (rid,))
    conn.commit()
    assert _kind(conn, iid)["kind"] == "broken"


def test_others_merge_wait(conn):
    """남의 머지 — 대상(부모·확정 선행)이 모두 닫혔고 열린 머지가 없을 때만 끊김이다. 착지했어도 열린 대상은 다시 머지할 수 있다."""
    pre = _issue(conn)
    iid = _child(conn, pre, tags="wait:merge")
    _merge(conn, pre, "merged", age_h=3)
    _old(conn, iid, pre)
    k = _kind(conn, iid)
    assert k["kind"] == "wait" and k["word"] == f"예약 · #{pre} 머지되면" and k["wait"] == {"tag": "wait:merge", "ids": [pre]}
    tracker.update(conn, pre, state="done")
    assert _kind(conn, iid)["kind"] == "wait"                      # 방금 닫혔다
    _old(conn, iid, pre)
    k = _kind(conn, iid)
    assert k["kind"] == "broken" and k["broken"]["code"] == "B4" and f"#{pre}" in k["miss"]
    _merge(conn, pre, "waiting")
    assert _kind(conn, iid)["kind"] == "wait"


def test_merge_wait_with_nothing_to_wait_for(conn):
    iid = _issue(conn, tags="wait:merge")
    assert _kind(conn, iid)["kind"] == "wait"                      # 등록과 선행 반영이 HTTP 두 번이라 갓 만든 이슈는 대상이 없다
    _old(conn, iid)
    assert _kind(conn, iid)["kind"] == "broken"
    tracker.update(conn, iid, state="hold")
    _old(conn, iid)
    k = _kind(conn, iid)                                           # 보류인 동안은 사건이 와도 안 깨운다 — 예약도 끊김도 아니다
    assert k["kind"] == "held" and chain_state.row_text(k) == "보류 · 머지 예약 멈춤"


def test_leftover_wait_tag_on_our_hold_does_not_hide_the_date(conn):
    """날짜 기다림으로 세운 보류는 push 가 아니라 날짜가 깨운다 — 남은 대기 태그보다 날짜 예약이다."""
    iid = _issue(conn, body=_pans(_until(6)), state="hold", tags="wait:push")
    _ours(conn, iid)
    assert _kind(conn, iid)["kind"] == "resv"


@pytest.mark.parametrize("tag", tracker.SPAWN_TAGS)
def test_slot_wait(conn, tag):
    both = f"{tag},{tracker.WAIT_SLOT_TAG}"
    ok, owned = _issue(conn, tags=both), _issue(conn, tags=both)
    tracker.update(conn, owned, owner="me")
    untagged = _issue(conn, tags=tracker.WAIT_SLOT_TAG)
    ran = _issue(conn, tags=both, session=True, session_age_h=5)
    _old(conn, ok, owned, untagged, ran)
    assert [_kind(conn, i)["kind"] for i in (ok, owned, untagged, ran)] == ["wait", "broken", "broken", "broken"]
    assert _kind(conn, ok)["word"] == "예약 · 자리가 나면"
    assert chain_state.row_text(_kind(conn, ran)) == "띄울 차례 · 기다리던 자리가 안 옴"
    import batch
    assert [r["id"] for r in batch.slot_waiters(conn)] == [ok]     # 깨우는 쪽과 같은 잣대


def test_push_wait_is_never_judged_gone(conn):
    iid = _issue(conn, tags="wait:merge,wait:push")
    _old(conn, iid)
    k = _kind(conn, iid)
    assert k["kind"] == "wait" and k["word"] == "예약 · 다음 push 뒤"


def test_self_wait_event_names_match_the_writer():
    import issues
    assert ((chain_state.SELF_WAIT_EV, chain_state.SELF_WOKEN_EV, chain_state.CONFLICT_WAIT_EV)
            == (issues.SELF_WAIT_EV, issues.SELF_WOKEN_EV, issues.CONFLICT_WAIT_EV))


def test_waiting_for_anothers_request_after_my_own_failed(conn):
    """#2360 — 제 머지가 실패한 뒤 `merge-request --wait` 로 남의 요청을 기다린다. 나중에 건 대기가 지금 뜻이라 끊김이 아니다."""
    import batch
    import issues
    iid, _rid = _self_wait(conn, "failed")
    pre, other = _issue(conn), _issue(conn)
    rid = _merge(conn, pre, "running")
    for dep in (pre, other):
        tracker.update(conn, dep, state="done")
        assert tracker.add_dep(conn, iid, dep, allow_done=True) is None
    _merge(conn, other, "waiting")
    assert _kind(conn, iid)["kind"] == "broken"                    # 대기 사건을 남기기 전 — 제 머지 실패가 지금 뜻이다
    tracker.add_event(conn, issues.CONFLICT_WAIT_EV, issue_id=iid, detail=str(rid))
    _old(conn, iid)
    k = _kind(conn, iid)
    assert (k["kind"], k["wait"]["ids"]) == ("wait", [pre])        # 기다리는 요청의 이슈만 말한다
    assert [r["id"] for r in batch.merge_waiters(conn, pre, rid)[0]] == [iid] and not issues.self_merge_waiting(conn, iid)
    tracker.merge_req_mark(conn, rid, "failed")                    # 그 요청이 끝나면 남은 대상이 깨운다
    assert _kind(conn, iid)["wait"]["ids"] == [other]


@pytest.mark.parametrize("day,kind", [(6, "resv"), (-3, "past")])
@pytest.mark.parametrize("state", ["doing", "open"])
def test_date_wins_over_a_merge_that_will_not_come(conn, day, kind, state):
    """남은 판이 모두 기다림이면 낡은 wait:merge 가 남아도 날짜가 깨운다 — 보류일 때와 같은 답이다."""
    iid, rid = _self_wait(conn, "failed")
    tracker.update(conn, iid, body=_pans(_until(day)), state=state)
    for age in (0, 3):                                             # 방금 끝난 요청이어도 다음에 뜨는 때는 그 날짜다
        conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (_ts(age), rid))
        _old(conn, iid)
        assert _kind(conn, iid)["kind"] == kind
    assert chain_state.broken_reason(conn, tracker.get(conn, iid), live=set()) is None


def test_possible_self_merge_still_wins_over_the_date(conn):
    iid, rid = _self_wait(conn, "failed")
    tracker.update(conn, iid, body=_pans(_until(6)))
    assert tracker.merge_req_create(conn, _issue(conn), tracker.merge_req(conn, rid)["branch"], "초록")
    _old(conn, iid)
    assert _kind(conn, iid)["kind"] == "wait"                      # 설계 4절 — 자기 머지를 기다린다고 건 것이 이긴다
    assert chain_state.broken_reason(conn, tracker.get(conn, iid), live=set()) is None


# 낱말 표

def test_words_of_broken_codes(conn, tmp_path, monkeypatch):
    b1 = _issue(conn)
    _log(conn, b1, B1_BLOCKED, 1)
    b2 = _issue(conn, session=True, session_age_h=3)
    _merge(conn, b2, "merged", age_h=1)
    b3 = _issue(conn)
    _session(conn, b3, 2, bg="b0000003")
    _job(tmp_path, monkeypatch, "b0000003", "working")
    got = [_kind(conn, i) for i in (b1, b2, b3)]
    assert [chain_state.row_text(k) for k in got] == [
        "띄울 차례 · 자동 발사가 막힘", f"닫을지 정할 차례 · 머지됨 {got[1]['broken']['at'][5:10]}", "띄울 차례 · 회차가 끊김"]


def test_restart_text_of_the_new_kinds():
    def rt(kind, had=True, broken=None):
        return chain_state.restart_text({"kind": kind, "broken": broken}, 7, had_session=had, handoff="")
    assert rt("resv") == ""
    assert rt("past") == "다음 회차 띄우기 (issue-launch 7)" and rt("past", had=False) == "첫 회차 띄우기 (issue-launch 7)"
    assert rt("close") == '닫기 (issue-close 7 "<요약>" --end 완료)'
    assert rt("broken", had=False, broken={"code": "B4"}) == "첫 회차 띄우기 (issue-launch 7)"


def test_open_chains_rank_past_and_close_with_broken(conn):
    ask = _issue(conn)
    tracker.add_decision(conn, ask, title="q", body="b", options=["가", "나"])
    past = _issue(conn, body=_pans(_until(-3)))
    close = _issue(conn, body=_pans(DONE))                          # 열린 자식을 둔 중간 — 끊긴 중간처럼 숨기지 않는다
    kid = _child(conn, close)
    resv = _issue(conn, body=_pans(_until(3)))
    res = chain_state.open_chains(conn, live=set())
    assert _chains_by_root(res) == [close, past, ask, resv]
    assert [m["id"] for m in res[0]["broken_mid"]] == [close] and [t["id"] for t in res[0]["tails"]] == [kid]
    assert [t["word"] for t in res[3]["tails"]] == [f"예약 {_day(3)[5:]}"]


def _gone_deps(conn, n, states):
    """닫힌 선행 n 개를 기다리는 이슈 — states[i] 는 선행 i 의 마지막 머지 요청 상태(None 은 요청 없음)."""
    ups = [_issue(conn, title=f"앞 이슈 {i}", state="done") for i in range(n)]
    iid = _issue(conn, tags="wait:merge")
    for up, st in zip(ups, states):
        conn.execute("INSERT INTO issue_dep(issue_id, dep_id, created, proposed) VALUES (?,?,?,0)", (iid, up, _ts(6)))
        if st is not None:
            rid = _merge(conn, up, "waiting")
            tracker.merge_req_mark(conn, rid, st)
            conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (_ts(5), rid))
    conn.execute("UPDATE issue SET updated=?, done_at=CASE WHEN state='done' THEN ? END WHERE id IN (%s)"
                 % ",".join("?" * (n + 1)), (_ts(5), _ts(5), *ups, iid))
    conn.commit()
    return iid, ups


@pytest.mark.parametrize("state", ["merged", "failed", "canceled", None])
def test_gone_merge_names_the_awaited_issue_and_its_merge_state(conn, state):
    """이슈 #20094 — 「기다리던 머지가 안 옴」에 기다린 이슈 번호와 그 머지의 마지막 상태가 붙고, 번호는 링크 대상으로 실린다."""
    iid, (up,) = _gone_deps(conn, 1, [state])
    k = _kind(conn, iid)
    assert k["kind"] == "broken" and k["broken"]["code"] == "B4"
    assert chain_state.row_text(k) == f"띄울 차례 · 기다리던 머지가 안 옴 · #{up} {chain_state.B4_MERGE_STATE[state]}"
    assert chain_state.ref_ids(k) == [up]


def test_gone_merge_with_many_awaited_issues_names_the_first_and_counts_the_rest(conn):
    iid, ups = _gone_deps(conn, 3, ["merged", "failed", None])
    k = _kind(conn, iid)
    assert chain_state.row_text(k) == f"띄울 차례 · 기다리던 머지가 안 옴 · #{ups[0]} 머지됨 외 2"
    assert chain_state.ref_ids(k) == ups


def test_ref_ids_is_empty_outside_gone_merge(conn):
    assert chain_state.ref_ids({}) == [] and chain_state.ref_ids({"broken": None}) == []
    assert chain_state.ref_ids({"broken": {"code": "B1"}}) == []


def test_room_wait_beats_a_future_ledger_date(conn):
    """계정 여유 예약을 건 장부 이슈(이슈 #20485 3-2) — 앞날 기다림 판이 있어도 「예약 · 계정 여유가 돌아오면」이다."""
    iid = _issue(conn, body=_pans(_until(6)), tags="wait:acct")
    tracker.add_event(conn, tracker.ACCT_WAIT_EV, issue_id=iid,
                      detail=json.dumps({"by": "date", "wake": {"k": 1, "date": _day(6), "room": 1, "cond": ""}}))
    k = _kind(conn, iid)
    assert (k["kind"], k["word"]) == ("wait", "예약 · 계정 여유가 돌아오면")


def test_reservation_whose_failed_request_landed_again_says_the_condition(conn):      # #20757 꼴(이슈 #20762)
    """깨울 대상이던 머지 요청이 실패했어도 같은 가지의 뒤 요청이 착지했으면 실패를 말하지 않고, 기계가 읽는 표지도 글에 안 남긴다."""
    iid = _issue(conn, state="doing")
    old = _merge(conn, iid, "failed", age_h=3)
    tracker.update(conn, iid, body=_pans(DONE, _until(6, f"문이 배포됐다 [깨울 대상: 큐 {old}]")))
    k = _kind(conn, iid)
    assert k["short"] == f"큐 {old} 머지 실패" and k["left"] == {"failed": ("merge", old, 0), "wait": []}
    _merge(conn, iid, "merged", age_h=2)
    k = _kind(conn, iid)
    assert k["kind"] == "resv" and k["short"] == "뜨면 먼저: 문이 배포됐다" and k["left"] == {"failed": None, "wait": []}
