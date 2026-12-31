"""큐 빨강 정지의 자동 해제(이슈 #1527 Task C5, 설계 6장) — 개인 모드만.

그물의 축: ① 정지가 그 정지를 건 이슈를 구조로 남긴다(`halt_meta_key` 의 JSON) ② 정지 중에도 그 이슈의 행만 집고,
다른 이슈의 행은 상태도 사유도 안 건드린 채 기다린다 ③ 그 행이 게이트 초록으로(또는 같은 트리 기록 재사용으로) 머지되면
정지와 meta 가 풀리고 같은 패스의 나머지 행이 이어서 돈다 ④ 그 행이 다시 빨강이고 기준 브랜치가 아직 의심되면(#20837) 정지는
그대로다. 그 요청 탓의 빨강이 `REPAIR_RED_LIMIT` 째면 수리 세션을 띄우지 않고 사람을 부른다 ⑤ 사람의 「정지 해제」가 meta 도 비운다 ⑥ 수리 안내.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import config  # noqa: E402
import defaults  # noqa: E402
import merge_queue  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import _sh, conn, repo  # noqa: E402,F401 — fixture·헬퍼 재사용
from test_merge_worker_ledger import SKIP, _commit_cli, _gate, _plans, led  # noqa: E402,F401

RED = "게이트 종료코드 1"


def _meta(conn, repo_key="edge"):
    raw = tracker.setting_get(conn, merge_worker.halt_meta_key(repo_key), "")
    return json.loads(raw) if raw else None


def _row(conn, iid, branch, state="approved", detail=""):
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    tracker.merge_req_mark(conn, rid, state, detail)
    return rid


def _branch(repo, name, fname):
    """develop 에서 갈라 한 파일을 더한 브랜치 — 겹치지 않게 파일 이름을 따로 받는다."""
    _sh(repo, "checkout", "-b", name, "develop")
    (repo / fname).write_text(f"{name}\n")
    _sh(repo, "add", fname)
    _sh(repo, "commit", "-m", f"{name} work")
    _sh(repo, "checkout", "develop")


def _halt_by(conn, iid, branch="b-red"):
    """그 이슈의 행 하나가 빨강으로 정지를 건 상태 — 그 행은 failed 다."""
    rid = _row(conn, iid, branch, state="failed", detail=RED)
    merge_worker._set_halt(conn, tracker.merge_req(conn, rid), RED)
    return rid


def _side_effects(monkeypatch):
    notes, launched = [], []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, msg, kind="merge_fail", dedup="", **_kw: notes.append((title, msg, kind)))
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda row, verdict, detail, worktree="": launched.append((row["id"], verdict)))
    return notes, launched


@pytest.fixture
def lock(tmp_path, monkeypatch):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))


# ── ① 정지가 이슈를 구조로 남긴다 ──────────────────────────────────────────────

def test_halt_records_meta_issue(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = _halt_by(conn, iid)
    text = tracker.setting_get(conn, merge_worker.HALT_KEY, "")
    assert f"큐 {rid} #{iid} b-red 게이트 red" in text, "정지 문안은 지금 그대로다"
    assert merge_worker.halt_meta_key("edge") == merge_worker.HALT_KEY + ".meta"
    assert merge_worker.halt_meta_key("claude") == merge_worker.halt_key("claude") + ".meta"
    assert _meta(conn) == {"issue": iid, "row": rid, "branch": "b-red", "reds": 1, "what": merge_worker.GATE_HALT}
    assert merge_worker._halt_issue(conn, "edge") == iid
    # 같은 이슈의 다음 빨강은 센다 — 원래 빨강 행(큐 id·브랜치)은 처음 것 그대로다
    r2 = _row(conn, iid, "b-fix", state="failed")
    merge_worker._set_halt(conn, tracker.merge_req(conn, r2), RED)
    assert _meta(conn) == {"issue": iid, "row": rid, "branch": "b-red", "reds": 2, "what": merge_worker.GATE_HALT}
    # 다른 이슈가 세우면 처음부터다
    other = tracker.create(conn, "다른 이슈", size="M")
    r3 = _row(conn, other, "b-other", state="failed")
    merge_worker._set_halt(conn, tracker.merge_req(conn, r3), RED)
    assert _meta(conn) == {"issue": other, "row": r3, "branch": "b-other", "reds": 1, "what": merge_worker.GATE_HALT}
    # 정지가 없으면(사람이 풀었다) 남은 meta 가 있어도 세지 않는다
    tracker.setting_set(conn, merge_worker.HALT_KEY, "")
    assert merge_worker._halt_issue(conn, "edge") is None
    merge_worker._set_halt(conn, tracker.merge_req(conn, r3), RED)
    assert _meta(conn)["reds"] == 1


# ── ② 정지 중엔 그 이슈의 행만 집는다 ──────────────────────────────────────────

def test_halted_repo_picks_same_issue_row_only(conn, lock, monkeypatch):
    mine = tracker.create(conn, "수리 이슈", size="M")
    other = tracker.create(conn, "다른 이슈", size="M")
    _halt_by(conn, mine)
    r_other = _row(conn, other, "b-other", detail="지난번 보류 사유")
    r_mine = _row(conn, mine, "b-fix")
    assert r_other < r_mine, "픽스처 전제 — 다른 이슈 행이 앞선다"
    seen = []

    def fake_process(rid, **_kw):
        seen.append(rid)
        tracker.merge_req_mark(tracker.connect(), rid, "failed", "충돌: 가짜")
        return False, "충돌: 가짜", "conflict"

    monkeypatch.setattr(merge_worker, "process", fake_process)
    out = merge_worker.drain(repo="edge")
    assert seen == [r_mine], f"정지를 건 이슈의 행만 집는다: {seen}"
    row = tracker.merge_req(conn, r_other)
    assert (row["state"], row["detail"]) == ("approved", "지난번 보류 사유"), "다른 이슈 행은 상태도 사유도 그대로다"
    assert out["stopped"] is True and "정지" in out.get("skipped", "")
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, ""), "충돌은 정지를 풀지 않는다"


def test_halt_without_meta_still_waits_for_human(conn, lock, monkeypatch):
    """meta 가 없는 옛 정지(배포 전 DB)는 어느 이슈의 것인지 모르니 지금처럼 아무것도 안 집는다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.setting_set(conn, merge_worker.HALT_KEY, f"2026-11-05T00:00:00 · 큐 1 #{iid} x 게이트 red — 1")
    _row(conn, iid, "b-fix")
    seen = []
    monkeypatch.setattr(merge_worker, "process", lambda rid, **_kw: seen.append(rid))
    merge_worker.drain(repo="edge")
    assert seen == []


# ── ③ 같은 이슈의 초록 머지가 정지를 푼다 ──────────────────────────────────────

def test_same_issue_green_merge_releases_halt(conn, repo, lock, monkeypatch):
    _branch(repo, "b-other", "o.txt")
    mine = tracker.create(conn, "수리 이슈", size="M")
    other = tracker.create(conn, "다른 이슈", size="M")
    r_red = _halt_by(conn, mine)
    r_other = _row(conn, other, "b-other")
    r_fix = _row(conn, mine, "feature")               # feature 는 base 를 담았다 — 그래도 게이트를 돈다
    gated = []
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: gated.append(b) or (True, "게이트 초록"))
    notes, launched = _side_effects(monkeypatch)
    out = merge_worker.drain(repo="edge")
    assert tracker.merge_req(conn, r_fix)["state"] == "merged"
    assert gated[0] == "feature", "정지를 풀 근거는 큐 게이트다 — base 를 담은 브랜치라도 건너뛰지 않는다"
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, "") == ""
    assert tracker.setting_get(conn, merge_worker.halt_meta_key("edge"), "") == ""
    [rel] = [n for n in notes if n[0] == "머지 큐 정지 자동 해제"]
    assert rel[2] == "merge"
    assert rel[1] == (f"자동 해제 — 수리 #{mine} 큐 {r_fix} 초록 · 원래 빨강 큐 {r_red} b-red: failed")
    texts = [e["text"] for e in tracker.logs(conn, mine)]
    assert any("자동 해제" in t and f"큐 {r_fix}" in t for t in texts), texts
    # 같은 패스의 나머지 행이 이어서 돈다
    assert tracker.merge_req(conn, r_other)["state"] == "merged", out
    assert out["merged"] == 2 and launched == []


def test_ledger_reuse_skip_counts_as_green_for_release(conn, repo, led, monkeypatch):
    """C3 의 기록 재사용(같은 트리 초록 기록)으로 게이트 없이 머지된 행도 정지를 푼다(설계 6장의 둘째 근거)."""
    _commit_cli(repo, on_feature_too=True)
    _plans(led, SKIP)
    gate = _gate(monkeypatch)
    notes, _launched = _side_effects(monkeypatch)
    mine = tracker.create(conn, "수리 이슈", size="M")
    _halt_by(conn, mine)
    r_fix = _row(conn, mine, "feature")
    ok, summary, verdict = merge_worker.process(r_fix)
    assert verdict == "ok", summary
    assert gate == [], "기록 재사용은 게이트를 안 돈다"
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, "") == ""
    assert [n[0] for n in notes].count("머지 큐 정지 자동 해제") == 1


def test_ledger_allow_skip_does_not_release(conn, repo, led, monkeypatch):
    """허용 목록 생략(`allow:`)으로 머지된 정지 이슈 행은 정지를 풀지 않는다(설계 6장, R13) — 그 트리는 아무도 돌지
    않았다. 머지 자체는 된다."""
    _commit_cli(repo, on_feature_too=True)
    base_tip = _sh(repo, "rev-parse", "develop")
    _plans(led, dict(SKIP, why="allow:" + base_tip[:10],
                     record=dict(SKIP["record"], tree=_sh(repo, "rev-parse", "develop^{tree}"))))
    gate = _gate(monkeypatch)
    notes, _launched = _side_effects(monkeypatch)
    mine = tracker.create(conn, "수리 이슈", size="M")
    _halt_by(conn, mine)
    halt = tracker.setting_get(conn, merge_worker.HALT_KEY, "")
    assert RED in halt
    r_fix = _row(conn, mine, "feature")
    ok, summary, verdict = merge_worker.process(r_fix)
    assert verdict == "ok", summary
    assert gate == [], "허용 목록 생략은 게이트를 안 돈다"
    assert tracker.merge_req(conn, r_fix)["state"] == "merged"
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, "") == halt, "정지는 그대로다"
    assert _meta(conn)["issue"] == mine
    assert "머지 큐 정지 자동 해제" not in [n[0] for n in notes]


def test_other_issue_green_does_not_release(conn, repo, monkeypatch):
    """정지 중 다른 이슈 행이 사람 버튼(`/merge/<id>/run`)으로 머지돼도 정지는 풀리지 않는다 — 해제는 이슈에 묶인다."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    notes, _launched = _side_effects(monkeypatch)
    mine = tracker.create(conn, "수리 이슈", size="M")
    other = tracker.create(conn, "다른 이슈", size="M")
    _halt_by(conn, mine)
    r_other = _row(conn, other, "feature")
    ok, summary, _v = merge_worker.process(r_other)
    assert ok, summary
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, "")
    assert _meta(conn)["issue"] == mine
    assert "머지 큐 정지 자동 해제" not in [n[0] for n in notes]


# ── ④ 다시 빨강이면 정지 유지 · 연속 상한 ──────────────────────────────────────

def test_same_issue_red_keeps_halt_and_counts(conn, repo, monkeypatch):
    monkeypatch.setattr(merge_worker, "base_is_merged", lambda repo_path, base, branch: False)
    monkeypatch.setattr(merge_worker, "run_gate", lambda spec, b, base, _rid=None, _msg=None: (False, RED))
    notes, launched = _side_effects(monkeypatch)
    defaults.put(conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    mine = tracker.create(conn, "수리 이슈", size="M")
    r_red = _halt_by(conn, mine)
    r_fix = _row(conn, mine, "feature")
    _ok, _s, verdict = merge_worker.process(r_fix)
    assert verdict == "gate_red"
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, "")
    assert _meta(conn) == {"issue": mine, "row": r_red, "branch": "b-red", "reds": 2, "what": merge_worker.GATE_HALT}
    assert launched == [(r_fix, "gate_red")], "상한 전이면 지금처럼 수리 세션을 띄운다"
    assert "머지 큐 정지 자동 해제" not in [n[0] for n in notes]


def test_third_red_stops_repair_launch(conn, repo, monkeypatch):
    defaults.put(conn, "gate.red_end", "notify")      # 상한에서 사람을 부르는 길을 잰다. 진단과 카드는 test_redfollow(#20837)
    for n in (1, 2):
        _branch(repo, f"b{n}", f"f{n}.txt")
    monkeypatch.setattr(merge_worker, "base_is_merged", lambda repo_path, base, branch: False)
    monkeypatch.setattr(merge_worker, "run_gate", lambda spec, b, base, _rid=None, _msg=None: (
        False, RED, {"text": "> Task :app:test\ncom.x.ATest > a() FAILED"}))      # 이름을 읽을 수 있는 빨강이라야 이 요청 탓으로 센다(#20837)
    notes, launched = _side_effects(monkeypatch)
    defaults.put(conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    defaults.put(conn, "gate.red_halt", "always")    # 기준 브랜치가 의심돼 선 빨강은 세 번에 안 든다(#20837)
    tracker.setting_set(conn, merge_worker.green_key("edge"), _sh(repo, "rev-parse", "develop"))
    mine = tracker.create(conn, "수리 이슈", size="M")
    rows = [_row(conn, mine, b) for b in ("feature", "b1", "b2")]
    assert merge_worker.REPAIR_RED_LIMIT == 3
    for rid in rows:
        _ok, _s, verdict = merge_worker.process(rid)
        assert verdict == "gate_red"
    assert [r for r, _v in launched] == rows[:2], "셋째 연속 빨강부터는 수리 세션을 띄우지 않는다"
    assert _meta(conn)["reds"] == 3
    stop = [n for n in notes if n[0] == "수리 연속 빨강"]
    assert stop == [("수리 연속 빨강", f"#{mine} 이 요청 탓으로 3회 졌다 — 사람 판단 필요", "merge_fail")]
    texts = [e["text"] for e in tracker.logs(conn, mine)]
    assert any(t.startswith("[머지 수리 미발사]") and f"큐 {rows[2]}" in t for t in texts), texts
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, ""), "정지는 그대로다"


# ── ⑤ 사람의 정지 해제 ───────────────────────────────────────────────────────

def test_manual_resume_clears_meta(conn):
    iid = tracker.create(conn, "이슈", size="M")
    _halt_by(conn, iid)
    assert _meta(conn)
    code, _body, _loc = merge_queue.handle_resume({})
    assert code == 200
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, "") == ""
    assert tracker.setting_get(conn, merge_worker.halt_meta_key("edge"), "") == ""


def test_register_reply_says_own_halt_row_is_picked(conn):
    """수리 세션이 재등록하면 응답이 「사람이 풀어야 밀린다」 고 말하면 안 된다 — 그 행은 정지 중에도 집힌다.
    다른 이슈의 등록은 지금 문안 그대로다(양 상태)."""
    mine = tracker.create(conn, "수리 이슈", size="M")
    other = tracker.create(conn, "다른 이슈", size="M")
    _halt_by(conn, mine)
    _code, text = merge_queue.handle_request_api(mine, "feature", "초록")
    assert "정지" in text and "저절로 풀린다" in text and "해제해야 밀린다" not in text
    _code, text = merge_queue.handle_request_api(other, "feature2", "초록")
    assert "해제해야 밀린다" in text


# ── ⑥ 수리 안내 ──────────────────────────────────────────────


def test_repair_prompt_mentions_auto_release(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = _row(conn, iid, "b-red", state="failed")
    prompt = merge_worker.repair_prompt(tracker.merge_req(conn, rid), "gate_red", RED)
    assert "수리했으면 같은 이슈 번호로 재등록해라" in prompt
    assert "그 행의 큐 게이트가 초록으로 머지되면 정지가 저절로 풀린다" in prompt
    assert "사람의 '정지 해제' 버튼도 그대로 있다" in prompt
    assert "재등록만으로는" not in prompt


def test_release_rechecks_halt_at_merge_time(conn, repo, monkeypatch):
    """게이트가 도는 사이 사람이 풀고 다른 이슈가 다시 세웠다 — 그 정지는 이 행의 초록으로 풀지 않는다."""
    mine = tracker.create(conn, "수리 이슈", size="M")
    other = tracker.create(conn, "다른 이슈", size="M")
    _halt_by(conn, mine)
    r_fix = _row(conn, mine, "feature")

    def gate(spec, b, base, _rid=None, _msg=None):
        c = tracker.connect()
        try:
            merge_queue.handle_resume({})
            _halt_by(c, other, branch="b-other-red")
        finally:
            c.close()
        return True, "게이트 초록"

    monkeypatch.setattr(merge_worker, "run_gate", gate)
    notes, _launched = _side_effects(monkeypatch)
    ok, summary, _v = merge_worker.process(r_fix)
    assert ok, summary
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, ""), "다른 이슈가 세운 정지는 그대로다"
    assert _meta(conn)["issue"] == other
    assert "머지 큐 정지 자동 해제" not in [n[0] for n in notes]


# ── 같은 패스의 메모리 정지(drain) ─────────────────────────────────────────────

def test_mid_pass_red_picks_same_issue_next_row(conn, lock, monkeypatch):
    """패스 중 gate_red 뒤 — 같은 이슈의 다음 행은 같은 패스에서 집히고, 다른 이슈의 행은 기다린다."""
    mine = tracker.create(conn, "수리 이슈", size="M")
    other = tracker.create(conn, "다른 이슈", size="M")
    r1 = _row(conn, mine, "b1")
    r_other = _row(conn, other, "b-other")
    r2 = _row(conn, mine, "b2")
    seen = []

    def fake_process(rid, **_kw):
        seen.append(rid)
        c = tracker.connect()
        try:
            if rid == r1:
                tracker.merge_req_mark(c, rid, "failed", RED)
                merge_worker._set_halt(c, tracker.merge_req(c, rid), RED)
                return False, RED, "gate_red"
            tracker.merge_req_mark(c, rid, "failed", "충돌: 가짜")
            return False, "충돌: 가짜", "conflict"
        finally:
            c.close()

    monkeypatch.setattr(merge_worker, "process", fake_process)
    merge_worker.drain(repo="edge")
    assert seen == [r1, r2], f"빨강 뒤 같은 이슈의 다음 행만 같은 패스에서 집는다: {seen}"
    assert tracker.merge_req(conn, r_other)["state"] == "approved"


def test_failed_halt_write_keeps_memory_halt(conn, repo, lock, monkeypatch):
    """`_set_halt` 의 DB 기록이 실패한 패스 — 같은 이슈 행이 게이트 없이 머지돼도(기록이 없으니 해제 근거도 아니다)
    메모리 정지는 그대로고, 다른 이슈의 행은 이 패스에서 머지되지 않는다. 메모리 정지를 푸는 것은 `_auto_release` 의
    실제 해제뿐이다 — DB 에 정지가 없다는 사실만으로 풀면 red 를 낸 저장소가 같은 패스에서 남의 행을 민다."""
    _branch(repo, "b-red", "r.txt")
    _branch(repo, "b-other", "o.txt")
    defaults.put(conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    mine = tracker.create(conn, "수리 이슈", size="M")
    other = tracker.create(conn, "다른 이슈", size="M")
    r_red = _row(conn, mine, "b-red")
    r_other = _row(conn, other, "b-other")
    r_same = _row(conn, mine, "feature")
    real_set = tracker.setting_set

    def failing_set(c, key, value):
        if key.startswith(merge_worker.HALT_KEY):
            raise merge_worker.sqlite3.Error("디스크 가득")
        return real_set(c, key, value)

    monkeypatch.setattr(tracker, "setting_set", failing_set)
    monkeypatch.setattr(merge_worker, "base_is_merged", lambda repo_path, base, branch: branch == "feature")
    gated = []

    def gate(spec, b, base, _rid=None, _msg=None):
        gated.append(b)
        return (False, RED) if b == "b-red" else (True, "게이트 초록")

    monkeypatch.setattr(merge_worker, "run_gate", gate)
    notes, _launched = _side_effects(monkeypatch)
    out = merge_worker.drain(repo="edge")
    assert tracker.merge_req(conn, r_red)["state"] == "failed"
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, "") == "", "픽스처 전제 — 정지 기록이 실패했다"
    assert tracker.merge_req(conn, r_same)["state"] == "merged", "같은 이슈 행은 집힌다(옛 규칙대로 게이트 없이)"
    assert gated == ["b-red"]
    assert tracker.merge_req(conn, r_other)["state"] == "approved", \
        "실제 해제가 없었으니 다른 이슈 행은 이 패스에서 머지되면 안 된다"
    assert "released" not in out
    assert "머지 큐 정지 자동 해제" not in [n[0] for n in notes]
