"""진 요청은 기준 브랜치가 의심될 때만 줄을 세운다(이슈 #20837 판 2, 설계서 3.3).

그물의 축: ① 큐가 초록으로 잰 끝 위에서 진 요청은 저만 떨어지고 같은 패스가 다음 행을 민다 ② 끝을 초록으로 잰 기록이 없거나, 사이에 머지 없이
다른 이슈가 같은 시험으로 졌으면 선다 ③ 초록 기록은 정말 잰 커밋에만 남는다 ④ 선 줄의 빨강은 세 번 상한에 안 들고 여섯 번에는 든다
⑤ 이미 선 줄은 의심이 걷히면 풀리고, 패스 안의 정지와 DB 의 정지가 같다.

저장소는 진짜이고 게이트는 `test_merge_red_again` 의 가짜 스크립트다."""
import json
import sqlite3

import pytest

import config
import defaults
import gatefail
import merge_halts
import merge_queue
import merge_worker
import tracker
from test_merge_bundle import pack  # noqa: F401 — fixture 재사용
from test_merge_red_again import A, B, C, TASK, rig  # noqa: F401
from test_merge_worker import _sh, conn, repo  # noqa: F401
from test_merge_worker_line import line  # noqa: F401

NO_GREEN = "develop 의 끝을 초록으로 잰 기록이 없다"
STOP = " · 줄을 세운다: "


def _halt(rig):                                                    # noqa: F811
    return tracker.setting_get(rig.conn, merge_worker.halt_key("edge"), "")


def _green(rig, sha=None):                                         # noqa: F811
    """develop 의 지금 끝(또는 `sha`)을 초록으로 잰 것으로 적는다."""
    tracker.setting_set(rig.conn, merge_worker.green_key("edge"), sha or _tip(rig))


def _record(rig):                                                  # noqa: F811
    return tracker.setting_get(rig.conn, merge_worker.green_key("edge"), "")


def _tip(rig, ref="develop"):                                      # noqa: F811
    return _sh(rig.repo, "rev-parse", ref)


def _commit(rig, subject, name):                                   # noqa: F811
    (rig.repo / name).write_text(subject + "\n")
    _sh(rig.repo, "add", name)
    _sh(rig.repo, "commit", "-m", subject)


def _branch(rig, name):                                            # noqa: F811
    """develop 보다 하나 뒤진 브랜치 — 담으면 게이트를 건너뛴다."""
    _sh(rig.repo, "checkout", "-q", "-b", name, "develop~1")
    _commit(rig, name, f"{name}.txt")
    _sh(rig.repo, "checkout", "-q", "develop")


def _again(rig, rid, *tests, at=None, **more):                     # noqa: F811
    """한 번 지고 다시 선 요청으로 만든다 — 다음 빨강이 확정된 빨강이다."""
    said = "\n".join(["> Task :app:test", *(t if t.startswith("> Task ") or t == "?" else f"{t} FAILED" for t in tests)])
    cell = {"why": "게이트가 졌다", "tests": gatefail.failed(said), "at": at or tracker._now(), **more}
    tracker.merge_req_set_again(rig.conn, rid, json.dumps(cell, ensure_ascii=False))


def _last_red(rig, *tests, iid=None, first=()):                    # noqa: F811
    """확정된 빨강 한 판 → (큐 번호, verdict, 행의 글)."""
    rig.plan(list(tests))
    rid = rig.request(iid=iid)
    _again(rig, rid, *(first or tests))
    ok, summary, verdict = merge_worker.process(rid)
    row = rig.req(rid)
    assert (ok, row["state"], row["detail"]) == (False, "failed", summary)
    return rid, verdict, summary


# ── ① 초록으로 잰 끝 위에서 졌다 ─────────────────────────────────────────

def test_a_red_on_a_green_base_drops_only_itself(rig):             # noqa: F811
    """기록은 앞 머지가 스스로 남긴다. 진 요청 뒤의 행이 같은 패스에서 간다."""
    for name in ("first", "last"):
        _branch(rig, name)
    rig.plan([], [A], [A], [])
    rig.request("first")
    bad = rig.request()
    out = merge_worker.drain(repo="edge")
    assert (out["merged"], out["held"], out["stopped"]) == (1, 1, False), out
    last = rig.request("last")
    out = merge_worker.drain(repo="edge")
    assert (out["merged"], out["failed"], out["stopped"]) == (1, 1, False), out
    row = rig.req(bad)
    assert (row["state"], rig.req(last)["state"]) == ("failed", "merged") and not _halt(rig)
    assert row["detail"].endswith(merge_worker.NO_HALT_TAIL) and f"{merge_worker.MINE_HEAD}{A}" in row["detail"]
    (_row, verdict, detail), = rig.repairs
    assert (verdict, detail) == ("gate_red", row["detail"])


def test_only_auto_sync_in_between_keeps_the_record(rig):          # noqa: F811
    _green(rig)
    _commit(rig, "auto-sync: 메모", "s1.txt")
    _commit(rig, "auto-sync: 기록", "s2.txt")
    _rid, verdict, detail = _last_red(rig, A)
    assert verdict == "failed" and detail.endswith(merge_worker.NO_HALT_TAIL) and not _halt(rig)


def test_a_red_that_did_not_stop_the_line_is_not_counted_as_a_stop(rig):   # noqa: F811
    _green(rig)
    rid, _v, _d = _last_red(rig, A)
    red = {"gate_ok": 0}
    assert not merge_halts.is_halt(rig.req(rid), red, "")
    tracker.setting_set(rig.conn, merge_worker.green_key("edge"), "")
    rid, _v, _d = _last_red(rig, A)
    assert merge_halts.is_halt(rig.req(rid), red, "")


# ── ② 기준 브랜치가 의심된다 ─────────────────────────────────────────────

def test_without_a_record_the_line_stops(rig):                     # noqa: F811
    rid, verdict, detail = _last_red(rig, A, B)
    assert verdict == "gate_red" and detail.endswith(STOP + NO_GREEN)
    assert f"큐 {rid} " in _halt(rig) and len(rig.repairs) == 1
    assert not any(h in detail for h in merge_worker.OWN_HEADS) and A in detail and B in detail, "표지만 떼고 시험 이름은 남긴다"


@pytest.mark.parametrize("change", ["real", "mixed", "rewound", "unknown"])
def test_a_base_that_is_not_the_measured_one_stops_the_line(rig, change):   # noqa: F811
    if change == "rewound":
        _green(rig)
        _sh(rig.repo, "reset", "-q", "--hard", "develop~1")
        _commit(rig, "auto-sync: 다른 갈래", "s.txt")
    else:
        _green(rig, "0" * 40 if change == "unknown" else None)
        if change != "unknown":
            _commit(rig, "auto-sync: 메모", "s.txt")
            _commit(rig, "손으로 넣은 고침" if change == "real" else "고침 auto-sync", "r.txt")
    assert _last_red(rig, A)[1:] == ("gate_red", rig.repairs[0][2]) and rig.repairs[0][2].endswith(STOP + NO_GREEN)


@pytest.mark.parametrize("theirs,mine,stops", [
    ([A, B], [B, C], True), ([A], [B], False), ([TASK + " FAILED"], [TASK + " FAILED"], True)])
def test_two_issues_failing_the_same_test_stop_the_line(rig, theirs, mine, stops):   # noqa: F811
    _green(rig)
    other, verdict, _d = _last_red(rig, *theirs)
    assert verdict == "failed"
    rig.repairs.clear()
    _rid, verdict, detail = _last_red(rig, *mine)
    assert bool(_halt(rig)) is stops and verdict == ("gate_red" if stops else "failed")
    if stops:
        assert detail.endswith(f'{STOP}큐 {other}(#{rig.req(other)["issue_id"]})도 같은 시험으로 졌다')


def test_two_unreadable_runs_are_not_the_same_test(rig):           # noqa: F811
    """두 요청 다 한 판은 읽혔고(서로 다른 시험) 한 판은 못 읽혔다."""
    _green(rig)
    assert _last_red(rig, "?", first=[A])[1] == "failed"
    assert _last_red(rig, "?", first=[B])[1] == "failed" and not _halt(rig)


def test_a_request_waiting_for_its_second_run_counts_too(rig):     # noqa: F811
    _green(rig)
    _branch(rig, "other")
    other = rig.request("other")
    _again(rig, other, A)
    assert _last_red(rig, A)[1] == "gate_red" and f"큐 {other}(" in _halt(rig)


def test_a_test_failed_only_in_the_first_run_counts(rig):          # noqa: F811
    _green(rig)
    _last_red(rig, B, first=[A])
    assert _last_red(rig, C, first=[A])[1] == "gate_red"


def test_with_the_second_run_off_its_own_red_is_still_compared(rig):   # noqa: F811
    _green(rig)
    _last_red(rig, A)
    defaults.put(rig.conn, "gate.red_again", "off")
    rig.plan([A])
    assert merge_worker.process(rig.request())[2] == "gate_red"


@pytest.mark.parametrize("why", ["same issue", "merged since", "canceled", "other repo"])
def test_what_does_not_make_the_base_suspect(rig, why):            # noqa: F811
    _green(rig)
    other, _v, _d = _last_red(rig, A)
    iid = None
    if why == "same issue":
        iid = rig.req(other)["issue_id"]
    elif why == "merged since":
        rig.conn.execute("UPDATE merge_request SET updated='2026-01-01T00:00:00' WHERE id=?", (other,))
        done = tracker.merge_req_create(rig.conn, tracker.create(rig.conn, "사이", size="S"), "between", "초록")
        tracker.merge_req_mark(rig.conn, done, "merged", "abc")
    elif why == "canceled":
        tracker.merge_req_mark(rig.conn, other, "canceled", "")
    else:
        rig.conn.execute("UPDATE merge_request SET repo='claude' WHERE id=?", (other,))
    rig.conn.commit()
    assert _last_red(rig, A, iid=iid)[1] == "failed" and not _halt(rig)


def test_a_first_red_before_the_last_merge_is_old(rig):            # noqa: F811
    """머지 앞에서 지고 다시 서 있는 요청이다. 그 뒤의 기준 브랜치에서는 아직 안 졌다."""
    _green(rig)
    _branch(rig, "other")
    _again(rig, rig.request("other"), A, at="2026-01-01T00:00:00")
    done = tracker.merge_req_create(rig.conn, tracker.create(rig.conn, "사이", size="S"), "between", "초록")
    tracker.merge_req_mark(rig.conn, done, "merged", "abc")
    assert _last_red(rig, A)[1] == "failed"


def test_always_stops_the_line_and_still_counts_to_three(rig):     # noqa: F811
    defaults.put(rig.conn, "gate.red_end", "notify")      # 상한에서 사람을 부르는 길을 잰다. 진단과 카드는 test_redfollow(#20837)
    _green(rig)
    defaults.put(rig.conn, "gate.red_halt", "always")
    iid = tracker.create(rig.conn, "이슈", size="M")
    for _ in range(merge_worker.REPAIR_RED_LIMIT):
        _rid, verdict, detail = _last_red(rig, A, iid=iid)
        assert verdict == "gate_red" and detail.endswith(STOP + "설정이 늘 세운다") and merge_worker.MINE_HEAD in detail
    assert _halt(rig) and len(rig.repairs) == merge_worker.REPAIR_RED_LIMIT - 1
    assert [t for t, _m in rig.notes] == ["수리 연속 빨강"]


def test_always_does_not_blame_the_request_for_a_suspect_base(rig):   # noqa: F811
    """기록이 없는 끝에서 진 것은 설정이 「늘」이어도 그 요청 탓으로 세지 않는다."""
    defaults.put(rig.conn, "gate.red_halt", "always")
    _rid, verdict, detail = _last_red(rig, A)
    assert verdict == "gate_red" and detail.endswith("초록으로 잰 기록이 없다") and merge_worker.MINE_HEAD not in detail


def test_the_halt_text_keeps_why_it_stopped_however_long_the_red_is(rig):   # noqa: F811
    why = merge_worker.HALT_TAIL + "develop 의 끝을 초록으로 잰 기록이 없다"
    said = merge_worker._halt_brief("게이트 종료코드 1 — " + "긴이름" * 200 + why)
    assert len(said) == 200 and said.startswith("게이트 종료코드 1") and said.endswith(why)
    assert merge_worker._halt_brief("가" * 300) == "가" * 200


def test_an_unreadable_setting_is_the_factory_value(rig, monkeypatch):   # noqa: F811
    real = defaults.get

    def get(c, key):
        if key == "gate.red_halt":
            raise sqlite3.OperationalError("database is locked")
        return real(c, key)
    monkeypatch.setattr(defaults, "get", get)
    _green(rig)
    assert _last_red(rig, A)[1] == "failed"


# ── ③ 초록 기록 ──────────────────────────────────────────────────

def test_a_fast_forward_is_written_as_a_full_sha(rig):             # noqa: F811
    rig.plan([])
    assert merge_worker.process(rig.request())[0]
    assert _record(rig) == _tip(rig) and len(_record(rig)) == 40


@pytest.mark.parametrize("subject,detail,wrote", [("auto-sync: 메모", "", True), ("고침", "보류(2/3): 앞 사유", False)])
def test_a_three_way_merge_is_written_only_over_auto_sync(rig, monkeypatch, subject, detail, wrote):   # noqa: F811
    """둘째 것은 굶주림을 끊은 머지다 — 그 트리는 아무도 안 쟀다."""
    real = merge_worker.run_gate

    def gate(*a, **kw):
        out = real(*a, **kw)
        _commit(rig, subject, "in-between.txt")
        return out
    monkeypatch.setattr(merge_worker, "run_gate", gate)
    rig.plan([])
    rid = rig.request()
    tracker.merge_req_mark(rig.conn, rid, "approved", detail)
    reason = "게이트 도중 develop 가 움직였다 — 다시 게이트한다"
    assert merge_worker.process(rid, detail and f"보류(2/3): {reason}")[0], rig.req(rid)["detail"]
    assert _sh(rig.repo, "rev-parse", "develop^2") == _tip(rig, "feature")
    assert _record(rig) == (_tip(rig) if wrote else "")


@pytest.mark.parametrize("why", ["base in the branch", "allowed skip", "base already red", "quick"])
def test_a_merge_nobody_measured_leaves_the_record_alone(rig, monkeypatch, why):   # noqa: F811
    rig.plan([])
    if why == "base in the branch":
        _sh(rig.repo, "checkout", "-q", "feature")
        _sh(rig.repo, "merge", "--no-edit", "develop")
        _sh(rig.repo, "checkout", "-q", "develop")
    elif why == "quick":
        monkeypatch.setattr(merge_worker, "_gate_quick", lambda conn, rid, row, spec, *a, **kw: (
            *merge_worker.run_gate(merge_worker._spec(row), row["branch"], row["base"], rid, "m"), "짧은 점검 초록"))
        monkeypatch.setitem(config.MERGE_REPOS["edge"], "quick", {"cmd": ["true"], "marks": (), "timeout": 60})
    else:
        real, more = merge_worker.run_gate, {"skip": "allow"} if why == "allowed skip" else {"base_red": True}

        def gate(*a, **kw):
            ok, summary, gated = real(*a, **kw)
            return ok, summary, dict(gated, **more)
        monkeypatch.setattr(merge_worker, "run_gate", gate)
    _green(rig, "f" * 40)
    rid = rig.request()
    assert merge_worker.process(rid)[0], rig.req(rid)["detail"]
    assert _record(rig) == "f" * 40


def test_a_record_that_cannot_be_written_does_not_stop_the_merge(rig, monkeypatch):   # noqa: F811
    real = tracker.setting_set

    def put(c, key, value):
        if key == merge_worker.green_key("edge"):
            raise sqlite3.OperationalError("database is locked")
        return real(c, key, value)
    monkeypatch.setattr(tracker, "setting_set", put)
    rig.plan([])
    rid = rig.request()
    assert merge_worker.process(rid)[2] == "ok" and rig.req(rid)["state"] == "merged"


def test_a_bundle_writes_the_last_commit_it_put_on_the_base(pack):   # noqa: F811
    rids = pack.stand("one", "two")
    assert pack.run(rids[0])["merged"] == 2 and pack.sizes() == [2]
    assert tracker.setting_get(pack.conn, merge_worker.green_key("edge"), "") == pack.top()


# ── ④ 상한 ──────────────────────────────────────────────────────

def test_reds_that_stopped_the_line_count_only_to_six(rig):        # noqa: F811
    defaults.put(rig.conn, "gate.red_end", "notify")      # 상한에서 사람을 부르는 길을 잰다. 진단과 카드는 test_redfollow(#20837)
    iid = tracker.create(rig.conn, "이슈", size="M")
    for _ in range(merge_worker.STUCK_LIMIT):
        assert _last_red(rig, A, iid=iid)[1] == "gate_red"
    assert len(rig.repairs) == merge_worker.STUCK_LIMIT - 1 > merge_worker.REPAIR_RED_LIMIT
    assert [t for t, _m in rig.notes] == ["머지 연속 실패"]


def test_red_counts_starts_over_at_a_merge_whatever_the_order():
    def row(i, state, detail="", issue=7, repo_="edge"):           # 이름이 fixture 와 겹치지 않게
        return {"id": i, "issue_id": issue, "repo": repo_, "state": state, "detail": detail}
    own = f"게이트 종료코드 1 — {merge_worker.TWICE_HEAD}{A}"
    rows = [row(1, "failed", own), row(2, "merged"), row(3, "failed", own), row(4, "failed", f"게이트 — 진 시험: {A}{STOP}x"),
            row(5, "failed", own, issue=8), row(6, "failed", own, repo_="claude"), row(7, "canceled")]
    assert merge_worker.red_counts(rows, 7, "edge") == (1, 2) == merge_worker.red_counts(rows[::-1], 7, "edge")


@pytest.mark.parametrize("n,detail,stuck", [
    (3, merge_worker.MINE_HEAD + A, True), (2, merge_worker.MINE_HEAD + A, False), (5, f"진 시험: {A}", False), (6, f"진 시험: {A}", True),
    (3, f"{merge_worker.SYNC_HALT}: x", False)])
def test_the_screen_says_given_up_when_the_worker_gave_up(n, detail, stuck):
    """정지 기록의 `reds` 는 세지 않는다 — 워커가 수리를 그만 띄우는 판정과 같아야 한다."""
    rows = [{"id": i, "issue_id": 7, "repo": "edge", "state": "failed", "detail": detail} for i in range(n, 0, -1)]
    meta = {"issue": 7, "row": 1, "branch": "b", "reds": 9}
    rep = merge_queue.halt_repair(rows, {r["id"]: {"key": "repair_over"} for r in rows}, "edge", meta)
    assert (rep.get("stuck") == "reds") is stuck and rep["rid"] == n


# ── ⑤ 이미 선 줄 ──────────────────────────────────────────────────

def test_a_red_without_suspicion_lifts_its_own_halt(rig):          # noqa: F811
    """건너뛴 행이 같은 패스에서 이어 간다 — 메모리의 정지만 남으면 줄은 풀렸는데 이번 패스가 안 민다."""
    _branch(rig, "waiting")
    waiting = rig.request("waiting")
    rid = rig.request()
    merge_worker._set_halt(rig.conn, rig.req(rid), "앞 빨강")
    _again(rig, rid, A)
    _green(rig)
    rig.plan([A], [])
    out = merge_worker.drain(repo="edge")
    assert (out["failed"], out["merged"], out.get("released")) == (1, 1, ["edge"]), out
    assert [rig.req(r)["state"] for r in (rid, waiting)] == ["failed", "merged"]
    assert not _halt(rig) and not tracker.setting_get(rig.conn, merge_worker.halt_meta_key("edge"), "")
    assert len(rig.logs(rid, "[머지 큐 정지 자동 해제]")) == 1 and rig.notes == []


def test_a_suspect_red_keeps_the_halt_in_the_pass_and_in_the_db(rig):   # noqa: F811
    _branch(rig, "waiting")
    rid = rig.request()
    waiting = rig.request("waiting")
    _again(rig, rid, A)
    rig.plan([A], [])
    out = merge_worker.drain(repo="edge")
    assert (out["failed"], out["merged"], out["stopped"]) == (1, 0, True) and _halt(rig), out
    assert rig.req(waiting)["state"] == "approved"


@pytest.mark.parametrize("what", ["another issue", "unknown", "sync"])
def test_a_halt_this_red_cannot_explain_stays(rig, what):          # noqa: F811
    """사람이 정지 중에 직접 돌린 요청이다. 남이 세웠거나 따라 받기 충돌로 선 줄은 시험이 푸는 것이 아니다."""
    _green(rig)
    iid = tracker.create(rig.conn, "이슈", size="M")
    rid = rig.request(iid=iid if what == "sync" else None)
    merge_worker._set_halt(rig.conn, dict(rig.req(rid), issue_id=iid), "앞 정지",
                           merge_worker.SYNC_HALT if what == "sync" else merge_worker.GATE_HALT)
    if what == "unknown":
        tracker.setting_set(rig.conn, merge_worker.halt_meta_key("edge"), "")
    _again(rig, rid, A)
    rig.plan([A])
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "gate_red" and _halt(rig) and not summary.endswith(merge_worker.NO_HALT_TAIL)


# ── 수리 지시문 ──────────────────────────────────────────────────

def test_the_repair_prompt_says_whether_the_line_stopped(rig):     # noqa: F811
    _green(rig)
    rid, _v, detail = _last_red(rig, A)
    text = merge_worker.repair_prompt(rig.req(rid), "gate_red", detail)
    assert "큐는 계속 돈다" in text.replace(detail, "") and "정지" not in text and f"- 이번 판에서 진 시험: `{A}`" in text
    tracker.setting_set(rig.conn, merge_worker.green_key("edge"), "")
    rid, _v, detail = _last_red(rig, A)
    text = merge_worker.repair_prompt(rig.req(rid), "gate_red", detail)
    assert "큐가 정지했다" in text and "계속 돈다" not in text and "정지가 저절로 풀린다" in text


def test_unread_names_are_never_the_same_test():
    assert merge_worker._red_tests({"again": json.dumps({"tests": [list(gatefail.UNREAD)], "last": [["gradle", A]]})}) == {("gradle", A)}


# ── ⑥ 판정이 없는 빨강 ──────────────────────────────────────────────

def _three(rig):                                                   # noqa: F811
    """초록으로 잰 끝에 다른 이슈의 요청 셋 → 큐 번호들."""
    _branch(rig, "two")
    _branch(rig, "three")
    _green(rig)
    return [rig.request(b) for b in ("feature", "two", "three")]


def _drain_twice(rig, rids):                                       # noqa: F811
    """요청마다 한 번 더 돌 기회까지 두 패스 → 떨어진 요청들."""
    for _ in range(2):
        merge_worker.drain(repo="edge")
    return [r for r in rids if rig.req(r)["state"] == "failed"]


def test_a_worktree_that_cannot_be_made_fails_nobody(rig, monkeypatch):   # noqa: F811
    rids, real = _three(rig), merge_worker._git

    def git(path, *args, **kw):
        if args[:3] == ("worktree", "add", "--detach") and "_gate-" in args[3]:
            return 128, "", "fatal: No space left on device"
        return real(path, *args, **kw)
    monkeypatch.setattr(merge_worker, "_git", git)
    assert _drain_twice(rig, rids) == [] and not _halt(rig) and rig.repairs == [] and rig.calls() == 0
    for r in rids:
        assert rig.req(r)["detail"].startswith("보류(2/") and "워크트리를 못 만들었다" in rig.req(r)["detail"] and not rig.again(r)


@pytest.mark.parametrize("fault", ["missing", "timeout"])
def test_a_gate_without_a_verdict_stops_the_line_at_the_first(rig, monkeypatch, fault):   # noqa: F811
    spec = config.MERGE_REPOS["edge"]
    if fault == "missing":
        monkeypatch.setitem(spec, "gate", ["/no/such/gate"])
    else:
        monkeypatch.setitem(spec, "gate", ["sleep", "30"])
        monkeypatch.setitem(spec, "gate_timeout", 1)
    rids = _three(rig)
    assert _drain_twice(rig, rids) == rids[:1] and len(rig.repairs) == 1
    said = rig.req(rids[0])["detail"]
    assert said.endswith(STOP + "게이트가 판정을 내지 못했다") and not any(h in said for h in merge_worker.OWN_HEADS)
    assert f"큐 {rids[0]} " in _halt(rig)


def test_a_skip_check_that_cannot_run_stops_the_line(rig, monkeypatch):   # noqa: F811
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "skip_check",
                        {"cmd": ["/no/such/check"], "cwd": "", "marks": ("시험 : 실행됨",), "timeout": 60})
    _sh(rig.repo, "checkout", "-q", "feature")
    _sh(rig.repo, "merge", "--no-edit", "develop")
    _sh(rig.repo, "checkout", "-q", "develop")
    _green(rig)
    rid = rig.request()
    assert _drain_twice(rig, [rid]) == [rid] and _halt(rig) and rig.calls() == 0
    assert rig.req(rid)["detail"].endswith(STOP + "게이트가 판정을 내지 못했다")


def test_a_red_nobody_could_read_stops_the_line_at_the_first(rig):   # noqa: F811
    rig.plan(["?"])
    rids = _three(rig)
    assert _drain_twice(rig, rids) == rids[:1]
    said = rig.req(rids[0])["detail"]
    assert said.endswith(STOP + "진 시험 이름을 못 읽었다") and not any(h in said for h in merge_worker.OWN_HEADS)


@pytest.mark.parametrize("first,last", [("?", A), (A, "?"), (TASK + " FAILED", "?")])
def test_one_readable_run_is_enough(rig, first, last):             # noqa: F811
    _green(rig)
    _rid, verdict, detail = _last_red(rig, last, first=[first])
    assert verdict == "failed" and merge_worker.TWICE_HEAD in detail and not _halt(rig)


# ── ⑦ 한 판만 도는 설정 ──────────────────────────────────────────────

def test_with_the_second_run_off_the_second_issue_stops_the_line(rig):   # noqa: F811
    defaults.put(rig.conn, "gate.red_again", "off")
    rig.plan([A])
    rids = _three(rig)
    out = merge_worker.drain(repo="edge")
    assert (out["failed"], out["stopped"]) == (2, True), out
    assert [rig.req(r)["state"] for r in rids] == ["failed", "failed", "approved"]
    assert rig.req(rids[0])["detail"].endswith(merge_worker.NO_HALT_TAIL)
    assert rig.req(rids[1])["detail"].endswith(f'{STOP}큐 {rids[0]}(#{rig.req(rids[0])["issue_id"]})도 같은 시험으로 졌다')


# ── ⑧ 따라 받기 충돌로 선 줄 ──────────────────────────────────────────

@pytest.mark.parametrize("base", ["green", "unknown"])
def test_a_sync_halt_outlives_reds_and_falls_to_a_green_merge(rig, base):   # noqa: F811
    iid = tracker.create(rig.conn, "이슈", size="M")
    first = rig.request(iid=iid)
    merge_worker._set_halt(rig.conn, rig.req(first), "a.txt", merge_worker.SYNC_HALT)
    tracker.merge_req_mark(rig.conn, first, "failed", f"{merge_worker.SYNC_HALT}: a.txt")
    said = _halt(rig)
    if base == "green":
        _green(rig)
    for _ in range(2):
        assert _last_red(rig, A, iid=iid)[1] == "gate_red" and _halt(rig) == said
    rig.plan([])
    assert merge_worker.process(rig.request(iid=iid))[2] == "ok" and not _halt(rig)


def test_the_kind_of_a_halt_is_read_from_its_record(rig):          # noqa: F811
    """게이트 빨강의 글에 충돌이라는 말이 들어도 충돌로 선 줄이 아니다. 종류를 안 적은 옛 기록은 글로 읽는다."""
    row = rig.req(rig.request())
    merge_worker._set_halt(rig.conn, row, f"시험 {merge_worker.SYNC_HALT} — 이름")
    assert merge_worker._halt_stays(rig.conn, row) == ""
    merge_worker._set_halt(rig.conn, row, "a.txt", merge_worker.SYNC_HALT)
    assert f" {merge_worker.SYNC_HALT} — " in _halt(rig), "게이트로 선 줄에 충돌이 겹치면 충돌이 남는다"
    key = merge_worker.halt_meta_key("edge")
    meta = json.loads(tracker.setting_get(rig.conn, key, ""))
    assert meta.pop("what") == merge_worker.SYNC_HALT and meta["reds"] == 2
    tracker.setting_set(rig.conn, key, json.dumps(meta))
    assert merge_worker._halt_stays(rig.conn, row)
