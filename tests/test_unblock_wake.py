"""이슈 #1763 — 선행이 풀린 `wait:merge` 이슈를 머지 없이 닫힌 선행 뒤에도 띄운다.

`wait:merge` 대기자는 선행의 머지 착지(`batch.resume_on_merge`)가 깨운다(이슈 #1184). 조사·점검처럼 코드 없이
닫히는 선행은 머지가 없어 깨울 사건이 오지 않았다 — 닫힘 꼬리 `issues._emit_unblocked` 가 해제 알림만 냈다.
고친 뒤: 머지 요청이 한 건도 없는 선행이 닫혀 마지막 선행이 풀리면 그 닫힘이 대기자를 띄운다. 머지 요청이 있는
선행(열림·실패)은 여기서 안 띄운다. 함께 `tracker.unblocked_by_done` 이 확정 선행만 센다(#736 2항), `issue-new`
가 `--dep` 만 받고 `wait:merge` 가 없으면 안내 한 줄을 낸다."""
import importlib.machinery
import importlib.util
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import issues
import notify
import tracker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def got(monkeypatch):
    """`_auto_launch` 가 받은 이슈 번호를 모으고(발사는 흉내만) 알림을 잡는다."""
    out = {"launched": [], "sent": [], "line": "launched · ab12cd34 (재개)"}
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: out["launched"].append((iid, kw)) or out["line"])
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: out["sent"].append((kind, title, kw.get("body", ""))))
    return out


def _close(conn, iid):
    """닫기 경로의 꼬리 — done 전이 뒤 해제 재료를 모아 `_emit_unblocked` 를 부른다(`handle_close_api` 와 같은 순서)."""
    assert tracker.update(conn, iid, state="done")
    unblocked = tracker.done_facts(conn, iid).unblocked
    conn.commit()
    if unblocked:
        issues._emit_unblocked(unblocked, iid)
    return unblocked


def _pair(conn, tags="wait:merge"):
    x = tracker.create(conn, "조사 판", size="S")
    w = tracker.create(conn, "뒤 판", size="M", tags=tags)
    assert tracker.add_dep(conn, w, x) is None
    conn.commit()
    return x, w


def _merge_req(conn, iid, state):
    conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated,head_sha,pan)"
                 " VALUES(?,?,?,?,?,?,'',?,?,'',0)",
                 (iid, "watchdog", f"i{iid}-x", "main", "초록", state, "2026-12-14T00:00:00", "2026-12-14T00:00:00"))
    conn.commit()


def _logs(conn, iid):
    return "\n".join(r["text"] for r in tracker.logs(conn, iid))


def test_no_merge_dep_close_launches_waiter(conn, got):
    """#1756 꼴의 사슬에서 앞 판이 코드 없이 닫혀도 뒤 판이 뜬다 — 로그 한 줄, 태그 떼기, 알림 본문."""
    x, w = _pair(conn)
    _close(conn, x)
    assert [iid for iid, _ in got["launched"]] == [w]
    assert got["launched"][0][1]["by"] == "event"
    assert "wait:merge" not in (tracker.get(conn, w)["tags"] or "")
    assert f"[선행 해제 발사] #{x} 완료 — launched · ab12cd34" in _logs(conn, w)
    assert [(k, b) for k, _, b in got["sent"]] == [("dep_unblocked", f"#{x} 완료로 선행이 전부 풀렸다 — 세션을 띄웠다")]


@pytest.mark.parametrize("state", ["waiting", "approved", "running", "merged", "failed", "canceled"])
def test_dep_with_merge_request_does_not_launch_at_close(conn, got, state):
    """머지 요청이 있는 선행은 닫힘이 깨우지 않는다 — 열린 요청은 착지가, 착지한 요청은 이미 깨웠고, 실패·취소는 코드가
    안 들어온 판이다."""
    x, w = _pair(conn)
    _merge_req(conn, x, state)
    _close(conn, x)
    assert got["launched"] == []
    assert "wait:merge" in tracker.get(conn, w)["tags"]
    assert [b for _, _, b in got["sent"]] == [f"#{x} 완료로 선행이 전부 풀렸다"]


def test_untagged_waiter_gets_notice_only(conn, got):
    """표식 없는 이슈는 지금처럼 알림만 받는다."""
    x, w = _pair(conn, tags="")
    _close(conn, x)
    assert got["launched"] == []
    assert len(got["sent"]) == 1
    assert "[선행 해제 발사" not in _logs(conn, w)


def test_waiter_behind_launch_gate_is_logged_not_launched(conn, got):
    """사람이 띄울 판(`hold:no-launch`)은 띄우지 않고 그 까닭을 남긴다 — 태그는 둔다."""
    x, w = _pair(conn, tags="wait:merge,hold:no-launch")
    _close(conn, x)
    assert got["launched"] == []
    assert f"[선행 해제 발사 안 함] #{x} 완료(머지 없음)" in _logs(conn, w)
    assert "wait:merge" in tracker.get(conn, w)["tags"]


def test_waiter_with_other_open_dep_waits(conn, got):
    """다른 확정 선행이 남았으면 풀린 것이 아니다 — 띄우지도 알리지도 않고, 남은 선행이 닫힐 때 다시 본다."""
    x, w = _pair(conn)
    y = tracker.create(conn, "다른 선행", size="S")
    assert tracker.add_dep(conn, w, y) is None
    conn.commit()
    _close(conn, x)
    assert got["launched"] == [] and got["sent"] == []
    _close(conn, y)
    assert [iid for iid, _ in got["launched"]] == [w]


def test_failed_launch_keeps_tag_and_logs(conn, got):
    """발사가 실패하면 태그를 두고 실패 줄을 남긴다 — 알림 본문은 띄웠다고 하지 않는다."""
    got["line"] = "launch-failed — ssh 끊김"
    x, w = _pair(conn)
    _close(conn, x)
    assert "wait:merge" in tracker.get(conn, w)["tags"]
    assert f"[선행 해제 발사 실패] #{x} 완료 — launch-failed" in _logs(conn, w)
    assert [b for _, _, b in got["sent"]] == [f"#{x} 완료로 선행이 전부 풀렸다"]


def test_wake_error_does_not_swallow_notice(conn, got, monkeypatch, capsys):
    """발사 쪽이 터져도 닫힘의 알림은 나간다 — journal 에 한 줄."""
    x, w = _pair(conn)

    def boom(*a, **kw):
        raise RuntimeError("터짐")
    monkeypatch.setattr(issues, "_wake_unblocked", boom)
    _close(conn, x)
    assert len(got["sent"]) == 1
    assert "선행 해제 발사 실패" in capsys.readouterr().err


# ── #736 2항: 해제 판정은 확정 선행만 센다 ──────────────────────────────

def test_proposed_dep_close_is_not_unblock(conn, got):
    """제안만 된 선행이 닫혀도 「풀렸다」가 아니다 — 알림도 발사도 없다."""
    x, w = _pair(conn)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?", (w, x))
    conn.commit()
    assert _close(conn, x) == []
    assert got["launched"] == [] and got["sent"] == []


def test_open_proposed_dep_does_not_hold_unblock(conn, got):
    """확정 선행이 닫혔고 제안 선행만 열려 있으면 풀렸다 — `open_blockers_map`(칩)과 같은 판정이다."""
    x, w = _pair(conn)
    p = tracker.create(conn, "제안 선행", size="S")
    assert tracker.add_dep(conn, w, p) is None
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?", (w, p))
    conn.commit()
    assert [i for i, _ in _close(conn, x)] == [w]
    assert tracker.open_blockers_map(conn, [w]) == {}


# ── issue-new 안내 한 줄 ─────────────────────────────────────────────

def _cli():
    path = os.path.join(ROOT, "bin", "issue-new")
    spec = importlib.util.spec_from_loader(
        "issue_new_cli_1763", importlib.machinery.SourceFileLoader("issue_new_cli_1763", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("deps,tags,owner,want", [
    ([1753], "", "", True),
    ([1753], "관제소,repo:watchdog", "claude", True),
    ([1753], "관제소, wait:merge", "", False),
    ([1753], "", "me", False),
    ([], "", "", False),
])
def test_dep_launch_hint(deps, tags, owner, want):
    hint = _cli().dep_launch_hint(deps, tags, owner)
    assert bool(hint) is want
    if want:
        assert "wait:merge" in hint


# ── 머지 전 리뷰 반영(Important 1~3) ─────────────────────────────────

@pytest.mark.parametrize("state", ["waiting", "approved", "running", "failed"])
def test_other_dep_closed_but_unlanded_waits_for_its_merge(conn, got, state):
    """다른 확정 선행이 닫혔지만 머지가 아직 착지 안 했으면 띄우지 않는다 — 태그를 두어 그 착지가 띄운다."""
    x, w = _pair(conn)
    y = tracker.create(conn, "코드 선행", size="S")
    assert tracker.add_dep(conn, w, y) is None
    conn.commit()
    _merge_req(conn, y, state)
    _close(conn, y)                       # 머지 큐 등록 직후 닫는 보통 흐름 — x 가 열려 있어 아직 안 풀린다
    _close(conn, x)
    assert got["launched"] == []
    assert "wait:merge" in tracker.get(conn, w)["tags"]
    assert f"#{y} 의 머지(큐 " in _logs(conn, w)


def test_other_dep_landed_does_not_hold(conn, got):
    """다른 선행의 머지가 이미 착지했으면 막지 않는다."""
    x, w = _pair(conn)
    y = tracker.create(conn, "코드 선행", size="S")
    assert tracker.add_dep(conn, w, y) is None
    conn.commit()
    _merge_req(conn, y, "merged")
    _close(conn, y)
    _close(conn, x)
    assert [iid for iid, _ in got["launched"]] == [w]


@pytest.mark.parametrize("end", ["인계", "절단"])
def test_handed_over_dep_does_not_launch(conn, got, end):
    """인계·절단으로 닫힌 선행은 일이 넘어갔거나 덜 끝난 판이라 띄우지 않고 까닭을 남긴다."""
    x, w = _pair(conn)
    assert tracker.update(conn, x, end_kind=end)
    _close(conn, x)
    assert got["launched"] == []
    assert f"#{x} 이 「{end}」로 닫혔다" in _logs(conn, w)
    assert "wait:merge" in tracker.get(conn, w)["tags"]


def test_one_close_launches_at_most_the_cap(conn, got):
    """한 닫힘이 띄우는 수는 머지 재개와 같은 상한까지 — 넘친 것은 태그를 두고 로그를 남긴다."""
    import batch
    x = tracker.create(conn, "조사 판", size="S")
    ws = [tracker.create(conn, f"뒤 판 {i}", size="S", tags="wait:merge") for i in range(batch.PUSH_RESUME_MAX + 1)]
    for w in ws:
        assert tracker.add_dep(conn, w, x) is None
    conn.commit()
    _close(conn, x)
    assert [iid for iid, _ in got["launched"]] == ws[:batch.PUSH_RESUME_MAX]
    assert "상한" in _logs(conn, ws[-1])
    assert "wait:merge" in tracker.get(conn, ws[-1])["tags"]
