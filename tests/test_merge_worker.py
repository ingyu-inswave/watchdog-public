"""머지 큐 자동 처리(이슈 #113) — 상태 확장·설정·큐 선택.

그물의 축: ① 자동/승인 모드가 등록 상태를 가르는가 ② 같은 브랜치가 큐에 두 번
쌓이지 않는가(자동 모드에서 등록이 곧 approved 라 waiting 만 보면 뚫린다)
③ 죽은 워커의 running 을 회수하는가.
"""
import json
import re
import os
import sqlite3
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
from helpers import _REAL_RUN_PUSH  # noqa: E402
from helpers import dev_ls_row, fake_dev_ls
import helpers  # noqa: E402

import config
import defaults  # noqa: E402
import gatelog  # noqa: E402
import merge_queue
import merge_worker
import notify
import tracker


@pytest.fixture(autouse=True)
def _seat(monkeypatch):
    """요청은 이 머신에서 차례를 받았다 — 줄에 서는 몫은 `test_merge_worker_line.py` 가 잰다."""
    helpers.take_seat(monkeypatch)


# conftest 의 autouse `_isolate_merge_worker_spawn` 이 merge_queue.spawn_worker
# 를 스텁으로 덮기 전, 수집 시점(모듈 로드)에 붙잡아 둔 진짜 구현 — setsid 호출
# 자체를 검증하는 테스트가 이걸로 되돌린다(conftest 의 _REAL_RUN_CLAUDE 와 같은
# 패턴).
_REAL_SPAWN_WORKER = merge_queue.spawn_worker


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                       text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def use_repo(monkeypatch, path, key="edge"):
    """그 저장소 키의 spec 경로를 임시 저장소로 돌린다.

    `merge_worker.REPO` 상수를 덮던 자리다(이슈 #170) — 워커는 이제 행의
    `repo` 키로 `config.MERGE_REPOS` 에서 경로를 얻으므로, 패치 지점도
    거기다. conftest 의 autouse 안전망이 **없는 경로**로 먼저 막아 두고,
    이 setitem 이 나중에 걸려 이긴다."""
    monkeypatch.setitem(config.MERGE_REPOS[key], "path", str(path))


def spec_of(key="edge"):
    """지금 등록된 spec 사본 — run_gate/gate_verdict 에 그대로 넘긴다."""
    return config.merge_repo(key)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """develop + feature(b.txt 를 더함) 임시 저장소."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "checkout", "-b", "feature")
    (r / "b.txt").write_text("feature\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "feature work")
    _sh(r, "checkout", "develop")
    use_repo(monkeypatch, r)
    return r


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def test_setting_roundtrip_and_default(conn):
    assert tracker.setting_get(conn, "merge.auto", "1") == "1"
    tracker.setting_set(conn, "merge.auto", "0")
    assert tracker.setting_get(conn, "merge.auto", "1") == "0"
    tracker.setting_set(conn, "merge.auto", "1")
    assert tracker.setting_get(conn, "merge.auto", "1") == "1"


def test_merge_req_claim_is_conditional_on_approved(conn):
    """merge_req_claim 의 compare-and-swap 계약 — approved 일 때만 running
    으로 바뀌고 True, 그 외 상태는 아무것도 안 바꾸고 False."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    # waiting 은 claim 대상이 아니다 — drain 은 애초에 이 상태를 안 읽지만,
    # 계약 자체는 여기서 독립적으로 고정한다.
    assert tracker.merge_req_claim(conn, rid) is False
    assert tracker.merge_req(conn, rid)["state"] == "waiting"
    tracker.merge_req_mark(conn, rid, "approved", "")
    assert tracker.merge_req_claim(conn, rid, "처리 중") is True
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "running" and row["detail"] == "처리 중"
    # 이미 running 인 걸 다시 claim 하면 실패 — 두 워커가 같은 행을 동시에
    # 집는 사고를 이 조건이 막는다.
    assert tracker.merge_req_claim(conn, rid) is False


def test_merge_states_accept_approved_and_running(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    assert tracker.merge_req_mark(conn, rid, "approved", "") is True
    assert tracker.merge_req_mark(conn, rid, "running", "게이트 중") is True
    assert tracker.merge_req_mark(conn, rid, "정체불명") is False


def test_duplicate_blocked_across_open_states(conn):
    """자동 모드는 등록이 곧 approved 라, waiting 만 보면 같은 브랜치가 두 번
    쌓인다. approved·running 도 열린 상태로 본다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    assert tracker.merge_req_create(conn, iid, "feature", "초록") is None
    tracker.merge_req_mark(conn, rid, "running", "")
    assert tracker.merge_req_create(conn, iid, "feature", "초록") is None
    # 종결 상태면 재등록이 열린다 — 재시도 경로가 막히면 안 된다
    tracker.merge_req_mark(conn, rid, "failed", "충돌")
    assert tracker.merge_req_create(conn, iid, "feature", "초록") is not None


def test_merge_req_next_is_fifo_over_approved_only(conn):
    iid = tracker.create(conn, "이슈", size="M")
    r1 = tracker.merge_req_create(conn, iid, "b1", "초록")
    r2 = tracker.merge_req_create(conn, iid, "b2", "초록")
    tracker.merge_req_mark(conn, r2, "approved", "")
    # r1 은 waiting 이라 안 잡힌다 — 승인 모드의 미승인 항목을 워커가 밀면 안 된다
    assert tracker.merge_req_next(conn)["id"] == r2
    tracker.merge_req_mark(conn, r1, "approved", "")
    assert tracker.merge_req_next(conn)["id"] == r1


def test_stale_running_cutoff_is_exclusive(conn):
    """29분은 안 건드리고 31분만 회수한다 — 경계에서 도는 워커를 뺏으면 안 된다."""
    import datetime as dt
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "running", "")
    fresh = (dt.datetime.now() - dt.timedelta(minutes=29)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (fresh, rid))
    conn.commit()
    assert tracker.merge_req_stale_running(conn, minutes=30) == []
    old = (dt.datetime.now() - dt.timedelta(minutes=31)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (old, rid))
    conn.commit()
    assert [r["id"] for r in tracker.merge_req_stale_running(conn, minutes=30)] == [rid]


def test_lock_is_exclusive(tmp_path, monkeypatch):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    first = merge_worker.acquire_lock("edge")
    assert first is not None
    assert merge_worker.acquire_lock("edge") is None, "두 번째는 못 잡아야 한다"
    first.close()
    second = merge_worker.acquire_lock("edge")
    assert second is not None, "놓으면 다시 잡힌다"
    second.close()


def test_reap_stale_running_returns_to_approved(conn, monkeypatch):
    import datetime as dt
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "running", "")
    old = (dt.datetime.now() - dt.timedelta(minutes=31)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (old, rid))
    conn.commit()
    assert merge_worker.reap_stale_running(conn, "edge") == 1
    assert tracker.merge_req(conn, rid)["state"] == "approved"


def test_drain_stops_on_gate_red_and_leaves_rest_approved(conn, monkeypatch,
                                                          tmp_path):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    # 뒤 항목은 **다른 이슈**다 — 같은 이슈의 행은 정지 중에도 집힌다(이슈 #1527, test_merge_halt_autorelease)
    other = tracker.create(conn, "다른 이슈", size="M")
    r1 = tracker.merge_req_create(conn, iid, "b1", "초록")
    r2 = tracker.merge_req_create(conn, other, "b2", "초록")
    for r in (r1, r2):
        tracker.merge_req_mark(conn, r, "approved", "")

    def fake_process(rid, **_kw):
        if rid == r1:
            return False, "게이트 red", "gate_red"
        return True, "머지", "ok"

    monkeypatch.setattr(merge_worker, "process", fake_process)
    result = merge_worker.drain(repo="edge")
    assert result["stopped"] is True
    assert tracker.merge_req(conn, r2)["state"] == "approved", \
        "게이트 red 는 큐를 세운다 — 뒤 항목은 그대로 남는다"


def test_drain_continues_past_conflict(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    r1 = tracker.merge_req_create(conn, iid, "b1", "초록")
    r2 = tracker.merge_req_create(conn, iid, "b2", "초록")
    for r in (r1, r2):
        tracker.merge_req_mark(conn, r, "approved", "")
    seen = []

    def fake_process(rid, **_kw):
        seen.append(rid)
        if rid == r1:
            tracker.merge_req_mark(tracker.connect(), rid, "failed", "충돌")
            return False, "충돌", "conflict"
        tracker.merge_req_mark(tracker.connect(), rid, "merged", "abc")
        return True, "머지", "ok"

    monkeypatch.setattr(merge_worker, "process", fake_process)
    result = merge_worker.drain(repo="edge")
    assert seen == [r1, r2], "충돌은 그 항목만 떨어뜨리고 다음으로 간다"
    assert result["stopped"] is False


def test_drain_notes_each_request_door_wait(conn, monkeypatch, tmp_path):
    """머지 요청 하나가 DB 문을 기다린 것을 끝이 무엇이든 `req` 와 함께 한 줄 남긴다. 문을 안 지난 요청은 안 남긴다
    (이슈 #20676). 기록이 던져도 머지는 그대로다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    reqs = [tracker.merge_req_create(conn, iid, b, "초록") for b in ("b1", "b2", "b3")]
    for r in reqs:
        tracker.merge_req_mark(conn, r, "approved", "")
    door = {"conns": 0, "stmts": 0, "wait": 0.0, "longest": 0.0, "reconnects": 0, "lost": 0}
    notes = []

    def fake_process(rid, **_kw):
        if rid != reqs[2]:
            door.update(conns=door["conns"] + 1, stmts=door["stmts"] + 7, wait=door["wait"] + 0.25,
                        lost=door["lost"] + (rid == reqs[0]))
        if rid == reqs[0]:
            raise OSError("죽는 요청")
        tracker.merge_req_mark(tracker.connect(), rid, "merged", "abc")
        return True, "머지", "ok"

    def note(name, row):
        notes.append((name, row))
        if len(notes) == 1:
            raise RuntimeError("기록 실패")

    monkeypatch.setattr(merge_worker, "process", fake_process)
    monkeypatch.setattr(merge_worker.dbdoor, "stats", lambda: dict(door))
    monkeypatch.setattr(merge_worker.dbdoor, "note", note)
    result = merge_worker.drain(repo="edge")
    assert (result["merged"], result["failed"]) == (2, 1) and "error" not in result
    assert notes == [("door-wait", {"req": reqs[0], "repo": "edge", "stmts": 7, "sec": 0.25, "conns": 1,
                                    "reconnects": 0, "lost": 1}),
                     ("door-wait", {"req": reqs[1], "repo": "edge", "stmts": 7, "sec": 0.25, "conns": 1,
                                    "reconnects": 0, "lost": 0})]


def test_tick_refuses_on_a_worker_pc_but_drain_does_not(monkeypatch):
    """5분 점검은 관제소 PC 만 돈다. `--drain` 은 작업자 PC 도 DB 문으로 돌린다(이슈 #20676)."""
    o = merge_worker.owner.Owner(False, 1, "tower", "")
    monkeypatch.setattr(merge_worker.owner, "state", lambda root=None: o)
    monkeypatch.setattr(merge_worker, "drain", lambda repo=None: {"merged": 0})
    monkeypatch.setattr(merge_worker, "deploy_running", lambda: False)
    with pytest.raises(SystemExit) as e:
        merge_worker.main(["--tick"])
    assert e.value.code == 3
    assert merge_worker.main(["--drain"]) == 0


def test_drain_holds_without_repick_and_moves_on(conn, monkeypatch, tmp_path):
    """held 는 같은 drain 패스 안에서 다시 집히면 안 되고, 다음 항목으로 넘어가야
    한다 — held 집합 + _next_after 스킵이 지키는 계약."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    r1 = tracker.merge_req_create(conn, iid, "b1", "초록")
    r2 = tracker.merge_req_create(conn, iid, "b2", "초록")
    for r in (r1, r2):
        tracker.merge_req_mark(conn, r, "approved", "")
    calls = []

    def fake_process(rid, **_kw):
        calls.append(rid)
        if rid == r1:
            # 실 구현(Task 5)처럼 held 항목은 approved 로 되돌린다 — 그래서
            # 같은 쿼리가 다시 이 행을 내놓는다(held 집합이 막아야 하는 지점).
            tracker.merge_req_mark(tracker.connect(), rid, "approved", "보류")
            return False, "보류", "held"
        tracker.merge_req_mark(tracker.connect(), rid, "merged", "abc")
        return True, "머지", "ok"

    monkeypatch.setattr(merge_worker, "process", fake_process)
    result = merge_worker.drain(repo="edge")
    assert calls.count(r1) == 1, "held 항목은 같은 drain 패스 안에서 다시 처리되면 안 된다"
    assert calls == [r1, r2], "held 다음엔 다음 approved 항목으로 넘어가야 한다"
    assert result["held"] == 1
    assert result["merged"] == 1
    assert tracker.merge_req(conn, r1)["state"] == "approved"


def test_drain_all_held_terminates_without_spinning_to_limit(conn, monkeypatch,
                                                              tmp_path):
    """전부 held 면 두 건만 처리하고 멈춰야 한다 — limit(기본 50)까지 도는 게
    아니다. held 집합이 없으면 같은 두 행을 limit 번 재방문하며 스핀한다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    r1 = tracker.merge_req_create(conn, iid, "b1", "초록")
    r2 = tracker.merge_req_create(conn, iid, "b2", "초록")
    for r in (r1, r2):
        tracker.merge_req_mark(conn, r, "approved", "")
    calls = []

    def fake_process(rid, **_kw):
        calls.append(rid)
        tracker.merge_req_mark(tracker.connect(), rid, "approved", "보류")
        return False, "보류", "held"

    monkeypatch.setattr(merge_worker, "process", fake_process)
    result = merge_worker.drain(limit=50, repo="edge")
    assert len(calls) == 2, \
        "전부 held 면 두 건만 처리하고 멈춰야 한다 — 콜 횟수가 limit 까지 안 늘어야 한다"
    assert result["held"] == 2
    assert result["stopped"] is False


def test_precheck_passes_with_unrelated_dirty_file(conn, repo):
    """머지가 안 건드리는 파일이 더러워도 통과한다 — dev-menus.json 이 상시
    수정 상태라, 미커밋 0 을 요구하면 자동 처리가 영영 안 돈다."""
    (repo / "unrelated.txt").write_text("작업 중\n")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    assert merge_worker.precheck(row) == (None, False)


def test_precheck_holds_when_unrelated_file_is_staged(conn, repo):
    """스테이지된 변경은 겹침과 무관하게 보류한다 — git merge 는 인덱스가
    HEAD 와 다르면 그 파일을 안 건드려도 거절한다(2026-09-05 큐 225: auto-sync
    의 `git add -A` 와 겹쳐 precheck 통과 후 머지가 죽고 수리 세션이 떴다)."""
    (repo / "unrelated.txt").write_text("작업 중\n")
    _sh(repo, "add", "unrelated.txt")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    reason, terminal = merge_worker.precheck(row)
    assert reason is not None and terminal is False
    assert "스테이지" in reason and "unrelated.txt" in reason
    # 커밋되면 풀린다 — held 의 전제("사람/시간이 정리하면 풀린다")가 참이다.
    _sh(repo, "commit", "-m", "정리")
    assert merge_worker.precheck(row) == (None, False)


def test_precheck_holds_when_dirty_file_overlaps_merge(conn, repo):
    """머지가 건드릴 파일이 더러우면 보류한다 — git 이 덮어쓸 수 있다."""
    (repo / "b.txt").write_text("내가 편집 중\n")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    reason, terminal = merge_worker.precheck(row)
    assert reason is not None and terminal is False
    assert "b.txt" in reason


def test_precheck_holds_when_non_ascii_dirty_file_overlaps_merge(conn, repo):
    """독립 리뷰 Critical 회귀 방지 — 한글 파일명은 기본 인용
    (core.quotepath)이 `status --porcelain`과 `diff --name-only`를 서로 다른
    문자열로 감싸(8진 이스케이프 + 큰따옴표) 교집합이 조용히 비었었다.
    `-z`로 raw UTF-8을 받아야 겹침을 잡는다. 이 테스트는 수정 전 코드에서
    먼저 돌려 실패를 확인했다(아래 report 참조)."""
    _sh(repo, "checkout", "feature")
    (repo / "한글파일.txt").write_text("추가\n")
    _sh(repo, "add", "한글파일.txt")
    _sh(repo, "commit", "-m", "한글 파일 추가")
    _sh(repo, "checkout", "develop")
    (repo / "한글파일.txt").write_text("develop 에서 편집 중\n")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    reason, _terminal = merge_worker.precheck(row)
    assert reason is not None, "한글 파일 겹침을 못 잡으면 미커밋을 덮어쓴다"
    assert "한글파일.txt" in reason, \
        "-z 없이 받으면 인용 어긋남으로 여기 도달하지 못하고 None 이 나온다"


def test_precheck_holds_when_untracked_dir_overlaps_merge(conn, repo):
    """실사고 회귀 방지(#150, 2026-08-21) — 브랜치가 디렉토리를 통째로 새로
    더하고 같은 이름의 파일이 메인 체크아웃에 미추적으로 앉아 있으면 `git
    merge` 는 "untracked working tree files would be overwritten" 로 그 자리에서
    죽는다. 그런데 `git status --porcelain` 은 기본(-unormal)이 **통째로
    미추적인 디렉토리를 `evi/` 한 줄로 접어** 내고 `merge_paths` 는
    `evi/README.md` 파일 경로를 내므로, 교집합이 조용히 비어 precheck 가
    통과시켰다(실사고: evidence/2026-08-21-latest-develop-slot/ 5개 파일).
    `-uall` 로 받아 디렉토리를 파일까지 펼쳐야 겹침이 잡힌다."""
    _sh(repo, "checkout", "feature")
    (repo / "evi").mkdir()
    (repo / "evi" / "README.md").write_text("증적\n")
    _sh(repo, "add", "evi/README.md")
    _sh(repo, "commit", "-m", "증적 디렉토리 추가")
    _sh(repo, "checkout", "develop")
    (repo / "evi").mkdir()
    (repo / "evi" / "README.md").write_text("증적\n")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    reason, terminal = merge_worker.precheck(row)
    assert reason is not None and terminal is False, \
        "미추적 디렉토리 겹침을 못 잡으면 머지가 그 자리에서 죽는다"
    assert "evi/README.md" in reason, \
        "-unormal 로 받으면 'evi/' 한 줄로 접혀 교집합이 비고 None 이 나온다"


def test_dirty_paths_includes_both_names_after_rename(repo):
    """rename 은 -z 에서 화살표(`R old -> new`)가 아니라 필드 두 개로 나뉜다
    — 실측(2026-08-20, git status --porcelain -z 로 실제 rename 파일을 만들어
    확인): 필드[0]=XY+새 경로, 필드[1]=원래 경로(접두 없음). old/new 둘 다
    dirty 로 잡히는지 회귀 방지."""
    _sh(repo, "mv", "a.txt", "a2.txt")
    paths, err = merge_worker.dirty_paths(str(repo))
    assert err is None
    assert {"a.txt", "a2.txt"} <= paths


def test_precheck_fails_closed_on_git_diff_error(conn, tmp_path, monkeypatch):
    """독립 리뷰 Important 회귀 방지 — rev-parse --verify 는 브랜치 존재만
    보고, diff --name-only 세 점은 공통 조상이 없으면(orphan 브랜치) rc=128
    로 죽는다(실측). dirty_paths/merge_paths 가 실패를 빈 집합으로 삼키면
    "겹침 없음"으로 오인해 안전장치가 그 자리에서 빠진다 — fail-closed 여야
    한다."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "checkout", "--orphan", "feature")
    _sh(r, "rm", "-rf", "-q", ".")
    (r / "b.txt").write_text("unrelated\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "unrelated history")
    _sh(r, "checkout", "develop")
    use_repo(monkeypatch, r)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    reason, terminal = merge_worker.precheck(row)
    assert reason is not None, "diff 실패를 통과로 삼키면 미커밋을 덮어쓴다"
    assert terminal is False, \
        "조회 실패는 일시적일 수 있다 — failed 로 내리면 다음 tick 의 회복 기회를 뺏는다"


# 2026-09-03 `bin/esq-test` 실제 출력 — gate_verdict 판정 그물의 원본.
# jsTest 줄은 2026-09-03 개정(무필터 실행이 vitest 화면 계약을 함께 돈다)부터 찍힌다.
GREEN_OUT = """
────────── esq-test 요약 ──────────
  JAVA_HOME : /srv/u/.jdks/jdk-17.0.20+8
  명령      : ./gradlew :webapp-manager:test :webapp-manager:jsTest -PrunTests -PappId=inswave
  종료코드  : 0
  test task : 실행됨
  warInitBuild : 실행됨 (appId overlay 가 classpath 에 실렸다)
  jsTest task : 실행됨
  JS 테스트 : Tests  2615 passed (2615) · node --test pass 41
───────────────────────────────────
"""

SKIPPED_OUT = GREEN_OUT.replace("test task : 실행됨", "test task : 안 돌았다")
NO_INIT_OUT = GREEN_OUT.replace(
    "warInitBuild : 실행됨 (appId overlay 가 classpath 에 실렸다)",
    "warInitBuild : 안 돌았다")
# jsTest 가 SKIPPED(-PskipJsTests·게이트 미전달)이거나 `--tests` 표적 실행이라 생략된 출력 —
# 둘 다 화면 계약을 안 본 것이라 머지 초록의 근거가 못 된다.
NO_JS_OUT = GREEN_OUT.replace("jsTest task : 실행됨", "jsTest task : 미실행 — SKIPPED")
OMIT_JS_OUT = GREEN_OUT.replace(
    "jsTest task : 실행됨", "jsTest task : 생략 (--tests 표적 실행 — 얹으려면 --js)")


def test_gate_verdict_needs_all_lines_and_zero_exit():
    assert merge_worker.gate_verdict(spec_of(), GREEN_OUT, 0)[0] is True
    # 종료코드만 0 이고 test 가 안 돈 경우 — gradle 이 SKIPPED 와 BUILD
    # SUCCESSFUL 을 함께 낸다. 초록으로 읽으면 그물이 통째로 사라진다.
    assert merge_worker.gate_verdict(spec_of(), SKIPPED_OUT, 0)[0] is False
    assert merge_worker.gate_verdict(spec_of(), NO_INIT_OUT, 0)[0] is False
    assert merge_worker.gate_verdict(spec_of(), GREEN_OUT, 1)[0] is False
    assert merge_worker.gate_verdict(spec_of(), "", 0)[0] is False


def test_gate_verdict_requires_jstest_ran():
    """jsTest 줄이 없거나 '미실행/생략' 이면 red — 화면 계약 불일치가 머지 뒤
    배치 push 게이트에서 처음 터지던 구멍(2026-08-31~09-03 RED 3건)을 막는 마크."""
    assert merge_worker.gate_verdict(spec_of(), NO_JS_OUT, 0)[0] is False
    assert merge_worker.gate_verdict(spec_of(), OMIT_JS_OUT, 0)[0] is False
    # 옛 esq-test(jsTest 줄 자체가 없음)로 돈 초록도 통과시키지 않는다.
    old = "\n".join(l for l in GREEN_OUT.splitlines() if "jsTest" not in l and "JS 테스트" not in l)
    ok, why = merge_worker.gate_verdict(spec_of(), old, 0)
    assert ok is False and "jsTest task : 실행됨" in why


def test_base_is_merged_detects_fresh_and_stale(repo):
    assert merge_worker.base_is_merged(str(repo), "develop", "feature") is True
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 가 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")
    assert merge_worker.base_is_merged(str(repo), "develop", "feature") is False, \
        "base 가 움직였으면 게이트가 필요하다"


def test_worktree_for_matches_full_slash_branch_and_not_suffix(repo, tmp_path):
    """실측(task-4-report.md): `git worktree list --porcelain` 은
    `branch refs/heads/feat/mode-classification` 처럼 풀네임을 낸다. 브리프
    원안(`rsplit("/", 1)[-1] == branch`)은 마지막 세그먼트만 비교해 —
    `mode-classification` 요청이 `feat/mode-classification` 워크트리에
    오매칭되고, `feat/mode-classification` 요청은 아예 매치가 안 된다.
    `refs/heads/` 접두만 벗기고 전체를 비교해야 한다."""
    _sh(repo, "branch", "feat/mode-classification")
    wt_path = tmp_path / "wt-slash"
    _sh(repo, "worktree", "add", str(wt_path), "feat/mode-classification")
    assert merge_worker._worktree_for(str(repo), "feat/mode-classification") == str(wt_path)
    assert merge_worker._worktree_for(str(repo), "mode-classification") is None, \
        "마지막 세그먼트만 비교하면 슬래시 브랜치 접미사에 오매칭된다"


def test_run_gate_conflict_aborts_and_cleans_temp_worktree(repo):
    """선병합 충돌 — abort 하고 (False, '충돌: …') 를 내며, run_gate 가 만든
    임시 워크트리는 실패 경로에서도 남지 않아야 한다."""
    _sh(repo, "checkout", "feature")
    (repo / "a.txt").write_text("feature 변경\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "feature edits a")
    _sh(repo, "checkout", "develop")
    (repo / "a.txt").write_text("develop 변경\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "develop edits a")

    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is False
    assert summary.startswith("충돌:"), \
        "Task 5 가 이 접두로 충돌과 게이트 red 를 가른다"
    temp = os.path.join(str(repo), ".worktrees", "_gate-feature")
    assert not os.path.exists(temp), "충돌 abort 후에도 임시 워크트리가 남았다"
    # 실 저장소 워크트리 목록에도 잔재가 없어야 한다(디렉터리 삭제만으론
    # git 이 등록을 안 지운다 — worktree remove 여야 한다).
    assert "_gate-feature" not in _sh(repo, "worktree", "list")


def test_run_gate_gate_red_cleans_up_temp_worktree(repo, monkeypatch):
    """선병합은 성공하고 게이트만 red 인 경우 — bin/esq-test 호출만 가짜로
    바꾸고 git 호출은 전부 실물로 통과시킨다(전역 subprocess.run 을 건드리는
    대신 특정 커맨드만 가로채 부작용을 좁힌다)."""
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if cmd == ["bin/esq-test"]:
            return subprocess.CompletedProcess(cmd, 1, stdout="게이트 실패\n",
                                               stderr="")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is False
    assert "종료코드 1" in summary
    temp = os.path.join(str(repo), ".worktrees", "_gate-feature")
    assert not os.path.exists(temp), "게이트 red 로 끝나도 임시 워크트리는 지워야 한다"


def test_run_gate_success_cleans_up_temp_worktree(repo, monkeypatch):
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if cmd == ["bin/esq-test"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=GREEN_OUT,
                                               stderr="")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is True
    temp = os.path.join(str(repo), ".worktrees", "_gate-feature")
    assert not os.path.exists(temp), "성공 경로에서도 임시 워크트리는 지워야 한다"


def test_run_gate_gate_timeout_cleans_up_temp_worktree_and_is_not_conflict(repo, monkeypatch):
    """게이트(bin/esq-test) 타임아웃 — 선병합 타임아웃과 다른 사유고, 충돌
    접두가 붙으면 안 된다(Task 5 가 접두로 충돌/red 를 가른다 — 게이트
    타임아웃은 develop 조합 자체가 의심스러운 red 계열이라 충돌처럼 그
    브랜치만 건너뛰면 안 된다)."""
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if cmd == ["bin/esq-test"]:
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 1))
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is False
    assert "타임아웃" in summary
    assert str(merge_worker.gate_budget(spec_of())) in summary, \
        "게이트 타임아웃은 그 저장소의 게이트 예산으로 보고해야 한다 — 60초 선병합 시간으로 오보고하면 안 된다"
    assert not summary.startswith("충돌:"), \
        "게이트 타임아웃은 충돌이 아니다 — 접두가 붙으면 Task 5가 그 브랜치만 건너뛰고 큐를 안 세운다"
    temp = os.path.join(str(repo), ".worktrees", "_gate-feature")
    assert not os.path.exists(temp), "타임아웃 경로에서도 임시 워크트리는 지워야 한다"


def test_run_gate_premerge_timeout_gets_conflict_prefix_and_right_duration(repo, monkeypatch):
    """독립 리뷰 Important(finding 3) 회귀 방지 — 선병합(60초)과 게이트
    (1200초) 타임아웃을 하나의 except 로 묶으면, 60초짜리 선병합 행이
    20분짜리 게이트 타임아웃으로 잘못 보고된다. 게다가 충돌 접두가 없으면
    Task 5가 이 브랜치 고유 문제를 게이트 red(큐 정지)로 잘못 분류한다."""
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if len(cmd) >= 5 and cmd[3:5] == ["merge", "--no-ff"]:
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 1))
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker.subprocess, "run", fake_run)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is False
    assert summary.startswith("충돌:"), \
        "선병합 타임아웃은 그 브랜치 고유 문제 — 충돌과 같은 계열로 다뤄야 한다"
    assert str(merge_worker.GIT_TIMEOUT_SEC) in summary, \
        "선병합 타임아웃은 GIT_TIMEOUT_SEC(60초)로 보고해야 한다 — 게이트 20분으로 오보고하면 안 된다"
    assert str(merge_worker.GATE_TIMEOUT_SEC) not in summary
    temp = os.path.join(str(repo), ".worktrees", "_gate-feature")
    assert not os.path.exists(temp), "선병합 타임아웃 경로에서도 임시 워크트리는 지워야 한다"


def test_run_gate_gate_red_leaves_branch_ref_unchanged(repo, monkeypatch):
    """Critical 회귀 방지 — linked worktree 는 저장소 refs 를 공유해서,
    브랜치를 체크아웃한 워크트리 안에서 선병합 커밋을 만들면 그 커밋이 곧장
    refs/heads/<branch> 를 전진시킨다. 게이트가 red 인데 브랜치가
    전진했다면, worktree remove 로 디렉터리를 지워도 커밋은 역사에 남고
    다음 시도의 base_is_merged 가 True 로 착각해 게이트를 통째로 건너뛴다
    — 이 함수가 막으려는 사고를 스스로 낸다. ref 는 rev-parse 로 직접
    확인한다(디렉터리 존재 여부로는 이 결함이 안 잡힌다)."""
    # 이 테스트가 의미 있으려면 base 가 branch 에 아직 없어야 한다 — repo
    # fixture 는 develop 이 이미 feature 의 조상이라(base_is_merged 초기값
    # True) 선병합이 "Already up to date." 로 실제 커밋을 안 만든다. develop
    # 을 전진시켜야 선병합이 진짜 커밋을 만들고, 이 테스트가 그 커밋의
    # 향방(ref 전진 여부)을 제대로 검증한다.
    (repo / "c.txt").write_text("base 가 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base advances")
    before = _sh(repo, "rev-parse", "feature")
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if cmd == ["bin/esq-test"]:
            return subprocess.CompletedProcess(cmd, 1, stdout="게이트 실패\n",
                                               stderr="")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is False
    after = _sh(repo, "rev-parse", "feature")
    assert after == before, \
        "게이트 red 인데 브랜치 ref 가 전진했다 — 다음 시도가 게이트를 건너뛴다"


def test_run_gate_green_builds_final_merge_on_base_and_leaves_branch(repo, monkeypatch):
    """그린 경로(이슈 #1137) — M 은 base 끝 위에 브랜치를 --no-ff 로 합친 최종 머지 커밋이다.
    첫 부모는 게이트를 시작할 때의 base 끝, 둘째는 브랜치 끝, 메시지는 넘긴 큐 머지 문구다.
    브랜치 ref 는 그대로다 — 브랜치 쪽에 「Merge branch 'develop' into feature」 가 안 생긴다."""
    # fixture 는 develop 이 이미 feature 의 조상이라 develop 을 전진시켜야 게이트 대상이 된다.
    (repo / "c.txt").write_text("base 가 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base advances")
    before = _sh(repo, "rev-parse", "feature")
    base_tip = _sh(repo, "rev-parse", "develop")
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if cmd == ["bin/esq-test"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=GREEN_OUT,
                                               stderr="")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    ok, summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop",
                                               None, "[#1] 머지: feature — 큐")
    assert ok is True, summary
    assert _sh(repo, "rev-parse", "feature") == before, "브랜치 ref 를 움직였다"
    assert _sh(repo, "rev-parse", "develop") == base_tip, "게이트가 base 를 움직였다"
    assert gated == {"merge": gated["merge"], "base": base_tip, "branch": before}
    parents = _sh(repo, "rev-list", "--parents", "-n", "1", gated["merge"]).split()
    assert parents[1:] == [base_tip, before]
    assert _sh(repo, "log", "-1", "--format=%s", gated["merge"]) == "[#1] 머지: feature — 큐"
    assert merge_worker.base_is_merged(str(repo), "develop", "feature") is False


def test_run_gate_does_not_touch_live_worktree_of_branch(repo, tmp_path, monkeypatch):
    """run_gate 는 항상 자신만의 detached 임시 워크트리에서 돈다 — 브랜치를
    들고 있는 라이브(개발자) 워크트리는 그 안에서 커맨드를 실행하지 않는다.
    ref 전진 자체는(그린 경로에서) 의도된 부작용이지만, 그 워크트리
    *디렉터리*에 쓰기·머지 커맨드가 실행돼선 안 된다."""
    # 이 테스트가 의미 있으려면 base 가 branch 에 아직 없어야 한다 — repo
    # fixture 는 develop 이 이미 feature 의 조상이라(base_is_merged 초기값
    # True) 선병합이 "Already up to date." 로 실제 커밋을 안 만든다. develop
    # 을 전진시켜야 선병합이 진짜 커밋을 만들고, 이 테스트가 그 커밋의
    # 향방(ref 전진 여부)을 제대로 검증한다.
    (repo / "c.txt").write_text("base 가 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base advances")
    live = tmp_path / "live-feature"
    _sh(repo, "worktree", "add", str(live), "feature")
    before = {p: (live / p).read_bytes() for p in os.listdir(live)
              if not p.startswith(".git")}

    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if cmd == ["bin/esq-test"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=GREEN_OUT,
                                               stderr="")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is True

    after = {p: (live / p).read_bytes() for p in os.listdir(live)
             if not p.startswith(".git")}
    assert after == before, "라이브 워크트리의 워킹 디렉터리 파일이 바뀌었다"

    priv = subprocess.run(["git", "-C", str(live), "rev-parse", "--git-dir"],
                          capture_output=True, text=True).stdout.strip()
    if not os.path.isabs(priv):
        priv = str(live / priv)
    assert not os.path.exists(os.path.join(priv, "MERGE_HEAD")), \
        "라이브 워크트리 안에서 merge 가 실행된 흔적(MERGE_HEAD)이 있다"


def test_run_gate_worktree_add_reported_failure_does_not_leak_registration(repo, monkeypatch):
    """Important 회귀 방지(finding 2) — 리뷰어가 재현: post-checkout 훅이
    실패해도 `git worktree add` 는 이미 등록·체크아웃을 마친 뒤 비영코드로
    죽을 수 있다. 임시 경로가 결정론적이라, 이 등록이 안 지워지면 다음
    시도부터 영구히 "already exists" 로 막힌다. 생성 단계를 finally 로
    감싸(또는 그에 준하게) 실패 보고에도 등록·디렉터리가 남지 않아야
    한다."""
    real_run = subprocess.run
    temp = os.path.join(str(repo), ".worktrees", "_gate-feature")

    def fake_run(cmd, *args, **kwargs):
        if "worktree" in cmd and "add" in cmd and "remove" not in cmd:
            # 실제로는 등록·체크아웃까지 성공시키되(훅이 그 뒤에 실패하는
            # 실제 상황을 재현), 호출자에게는 비영코드를 돌려준다.
            real_run(cmd, *args, **kwargs)
            return subprocess.CompletedProcess(
                cmd, 1, stdout="", stderr="post-checkout 훅 실패(재현)")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker.subprocess, "run", fake_run)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is False
    assert "워크트리를 못 만들었다" in summary

    assert not os.path.exists(temp), "실패 보고에도 워크트리 디렉터리가 남았다"
    assert "_gate-feature" not in _sh(repo, "worktree", "list"), \
        "실패 보고에도 워크트리 등록이 git 쪽에 남았다 — 다음 시도가 already exists 로 영구 봉쇄된다"


def _leave_locked_gate_registration(repo):
    """시간 초과로 죽은 `worktree add` 의 잔재를 만든다(이슈 #1980) — git 은 add 도중
    `.git/worktrees/<name>/locked` 에 `initializing` 을 써 두고, 죽으면 그 잠금이 남는다.
    정리 쪽 `rmtree` 가 디렉터리만 지우면 「디렉터리 없는 잠긴 등록」이 된다."""
    temp = os.path.join(str(repo), ".worktrees", "_gate-feature")
    _sh(repo, "worktree", "add", "--detach", temp, "develop")
    (repo / ".git" / "worktrees" / "_gate-feature" / "locked").write_text("initializing\n")
    import shutil
    shutil.rmtree(temp)
    assert "locked" in _sh(repo, "worktree", "list", "--porcelain")
    return temp


def test_run_gate_clears_locked_registration_left_by_killed_worktree_add(repo, monkeypatch):
    """이슈 #1980 — 잠긴 등록이 남아 있어도 다음 게이트는 워크트리를 만들고 돈다.
    `remove --force` 는 잠금에 막히고 `prune` 은 잠긴 등록을 안 지워, 고치기 전에는
    `… is a missing but locked worktree` 로 그 브랜치 게이트가 영영 막혔다."""
    _leave_locked_gate_registration(repo)
    monkeypatch.setattr(merge_worker, "_run_gate_cmd",
                        lambda cmd, *a, **kw: subprocess.CompletedProcess(cmd, 0, stdout=GREEN_OUT,
                                                                         stderr=""))
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is True, summary
    assert "_gate-feature" not in _sh(repo, "worktree", "list"), \
        "게이트가 끝난 뒤 잠긴 등록도, 새 등록도 남지 않는다"


def test_cleanup_temp_worktree_removes_only_the_locked_gate_registration(repo, tmp_path):
    """정리는 `_gate-<branch>` 고정 경로 하나만 친다 — 옆에 잠근 다른 워크트리는 그대로다."""
    temp = _leave_locked_gate_registration(repo)
    other = str(tmp_path / "other-wt")
    _sh(repo, "worktree", "add", "--detach", other, "develop")
    _sh(repo, "worktree", "lock", other, "--reason", "남의 작업")
    merge_worker._cleanup_temp_worktree(str(repo), temp)
    listed = _sh(repo, "worktree", "list", "--porcelain")
    assert "_gate-feature" not in listed
    assert other in listed and os.path.isdir(other), "남의 잠긴 워크트리는 건드리지 않는다"


def _time_out_worktree_add(monkeypatch):
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if "worktree" in cmd and "add" in cmd:
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 60))
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker.subprocess, "run", fake_run)


def test_run_gate_worktree_add_timeout_is_hold_not_red(repo, monkeypatch):
    """이슈 #1980 — 기계 부하로 `worktree add` 가 `GIT_TIMEOUT_SEC` 을 넘긴 것은 브랜치 결함이
    아니다. 빨강(접두 없음)으로 내면 저장소 큐가 정지하니 `보류:` 로 낸다."""
    _time_out_worktree_add(monkeypatch)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is False
    assert summary.startswith("보류:"), summary
    assert "워크트리" in summary and "timeout" in summary, summary


def test_process_worktree_add_timeout_keeps_row_approved(conn, repo, monkeypatch):
    """보류 갈래를 끝까지 탄다 — 행은 approved 로 돌아가 다음 tick 에 다시 집히고 큐는 안 선다."""
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")
    _time_out_worktree_add(monkeypatch)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (False, "held"), summary
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "approved"
    assert row["detail"].startswith("보류(1/3): 게이트용 워크트리"), row["detail"]


def test_precheck_rejects_wrong_head_and_missing_branch(conn, repo):
    """브리프 원안은 branch="없는브랜치" 를 썼는데, `tracker._BRANCH_RE` 가
    첫 글자를 ASCII 영숫자로 강제해(git argv 로 들어가는 값이라 옵션으로
    읽힐 여지를 좁힌 것 — tracker.py 주석) 그 값으로는 merge_req_create 가
    None 을 반환해 rid=None → tracker.merge_req(conn, None) 도 None → 아래서
    precheck(None) 이 row["base"] 에서 TypeError 로 죽는다(실측). 의도는
    '형식은 맞지만 git 에 실재하지 않는 브랜치' 이므로 ASCII 이름으로 바꿨다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "no-such-branch", "초록")
    assert "브랜치가 없다" in merge_worker.precheck(tracker.merge_req(conn, rid))[0]
    _sh(repo, "checkout", "feature")
    rid2 = tracker.merge_req_create(conn, iid, "feature2", "초록")
    _sh(repo, "branch", "feature2")
    reason, _t = merge_worker.precheck(tracker.merge_req(conn, rid2))
    assert "develop" in reason, "HEAD 가 base 가 아니면 거절한다"


# ── process: 머지 · 게이트 스킵/재실행 · held ────────────────────────────

def test_process_merges_no_ff_and_marks_merged(conn, repo, monkeypatch):
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "esq-test 초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert ok, summary
    assert verdict == "ok"
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "merged"
    log = _sh(repo, "log", "--oneline", "-1")
    assert "머지:" in log
    parents = _sh(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()
    assert len(parents) == 3, "--no-ff 라 부모가 둘이어야 한다"


def test_process_skips_gate_when_base_already_merged(conn, repo, monkeypatch):
    called = []
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: called.append(b) or (True, ""))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    merge_worker.process(rid)
    assert called == [], "base 를 이미 담은 브랜치엔 게이트를 안 돌린다"


def test_process_runs_gate_when_base_moved(conn, repo, monkeypatch):
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")
    called = []
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (called.append(b), (True, "초록"))[1])
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    merge_worker.process(rid)
    assert called == ["feature"], "base 가 움직였으면 게이트를 돌린다"


def test_process_merges_without_gate_when_repo_has_no_manifest(conn, repo, monkeypatch):
    """선언이 없는 저장소(게이트 명령이 빈 목록, 이슈 #20089 작업 5)는 base 가 움직였어도 게이트 없이 --no-ff 로 머지하고
    완료 줄에 「게이트 없음」을 남긴다."""
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "gate", [])
    monkeypatch.setattr(merge_worker, "run_gate", lambda *a, **k: pytest.fail("게이트를 돌렸다"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert ok and verdict == "ok", summary
    assert tracker.merge_req(conn, rid)["state"] == "merged"
    assert len(_sh(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()) == 3
    assert any("[머지 완료]" in r["text"] and merge_worker.NO_GATE_NOTE in r["text"] for r in tracker.logs(conn, iid))


def test_process_holds_on_overlap_and_keeps_approved(conn, repo, monkeypatch):
    (repo / "b.txt").write_text("편집 중\n")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "running", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "held"
    assert tracker.merge_req(conn, rid)["state"] == "approved", \
        "보류는 failed 가 아니다 — 사람이 정리하면 다음 tick 이 집는다"


# ── process: 입구 상태 문턱 · verdict 정합(독립 리뷰 round 1) ────────────

def test_process_second_call_refuses_instead_of_remerging(conn, repo,
                                                           monkeypatch):
    """재현(독립 리뷰 Important round 1): 문턱이 없으면 같은 rid 를 두 번
    태울 때 두 번째 호출이 base_is_merged 오판(머지 후엔 base 가 branch 를
    앞질러 있어 "base 가 움직였다"로 읽는다)으로 게이트를 다시 돌리려
    들고, 그 게이트가 일시 오류를 내면 이미 성공한 머지가 failed/gate_red
    로 뒤집힌다. 문턱이 있으면 두 번째 호출은 git 을 아예 안 만진다."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok1, _summary1, v1 = merge_worker.process(rid)
    assert ok1 and v1 == "ok"
    head_after_first = _sh(repo, "rev-parse", "HEAD")

    ok2, summary2, v2 = merge_worker.process(rid)
    assert not ok2
    assert v2 == "held", "성공 후 재처리는 큐를 세우거나 되돌리면 안 된다"
    assert "merged" in summary2
    assert _sh(repo, "rev-parse", "HEAD") == head_after_first, \
        "두 번째 호출은 git 을 전혀 건드리지 않아야 한다"
    assert tracker.merge_req(conn, rid)["state"] == "merged"


def test_process_refuses_waiting_state_with_held_verdict(conn):
    """waiting 은 사람이 승인 버튼으로 올려야 하는 상태다 — process() 가
    스스로 승격시키면 승인 게이트가 무의미해진다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok
    assert verdict == "held"
    assert "승인" in summary
    assert tracker.merge_req(conn, rid)["state"] == "waiting"


def test_process_refuses_terminal_states_with_held_verdict_untouched(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "merged", "abc123")
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok
    assert verdict == "held"
    assert "merged" in summary
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "merged" and row["detail"] == "abc123", \
        "종결 상태 거절은 기존 상태·사유를 안 건드려야 한다"


def test_process_missing_row_returns_non_ok_verdict(conn):
    """존재하지 않는 rid — ok=False 와 verdict="ok" 를 짝지으면 drain 이
    빈 처리를 머지로 오집계한다(독립 리뷰 Spec 결함 round 1)."""
    ok, summary, verdict = merge_worker.process(999999)
    assert not ok
    assert verdict != "ok"
    assert "없는" in summary


def test_process_verdict_is_conflict_when_gate_summary_prefixed(conn, repo,
                                                                 monkeypatch):
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (False, "충돌: 선병합 실패"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok
    assert verdict == "conflict"


def test_process_verdict_is_gate_red_when_gate_summary_unprefixed(conn, repo,
                                                                   monkeypatch):
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (False, "게이트 종료코드 1"))
    defaults.put(conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok
    assert verdict == "gate_red"


def test_drain_still_merges_after_lock_moved_to_merge_queue_run(conn, repo,
                                                                 monkeypatch,
                                                                 tmp_path):
    """회귀 확인(독립 리뷰 round 2) — 락 획득을 merge_queue.run 으로
    옮기고 process 에선 걷어냈다. drain 은 여전히 자기 루프 앞에서 락을
    쥐고 process 를 직접 부르므로(merge_queue.run 을 거치지 않는다) 이
    변경에 영향을 안 받아야 한다 — end-to-end 로 실제 머지까지 확인."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    result = merge_worker.drain(repo="edge")
    assert result["merged"] == 1
    assert result["stopped"] is False
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "merged"
    log = _sh(repo, "log", "--oneline", "-1")
    assert "머지:" in log


# ── repair_prompt · launch_repair · _notify (Task 6) ─────────────────────

def test_repair_prompt_forbids_touching_develop(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    for verdict in ("conflict", "gate_red"):
        p = merge_worker.repair_prompt(row, verdict, "상세")
        assert "develop" in p
        assert "merge-request" in p, "재등록 경로를 알려야 한다"
        assert "feature" in p
    assert "정지" in merge_worker.repair_prompt(row, "gate_red", "게이트 종료코드 1")
    assert "정지" not in merge_worker.repair_prompt(row, "conflict", "x"), \
        "conflict 는 큐를 안 세운다 — 세웠다고 말하면 안 된다"


def test_repair_prompt_includes_detail_text(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    p = merge_worker.repair_prompt(row, "conflict", "충돌한 파일: a.txt")
    assert "충돌한 파일: a.txt" in p


_CONFLICT_RUN_OLD = " 를 돌려 초록을 확인한 뒤 재등록해라"
_CONFLICT_TARGETED = ("바꾼 곳의 표적 시험을 돌린 뒤 재등록해라. "
                      "전체 시험은 큐가 머지 트리에서 한 번 돈다")


def test_conflict_prompt_ledger_repo_targeted(conn, monkeypatch):
    """기록 저장소(`gate_ledger`, 이슈 #1527)의 충돌 수리는 게이트 전체를 시키지 않는다 — 전체 시험은 큐가 머지
    트리에서 한 번 돈다. 세션에게는 바꾼 곳의 표적 시험만 시킨다."""
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "gate_ledger", True)
    iid = tracker.create(conn, "이슈", size="M")
    row = tracker.merge_req(conn, tracker.merge_req_create(conn, iid, "feature", "초록"))
    p = merge_worker.repair_prompt(row, "conflict", "상세")
    assert _CONFLICT_TARGETED in p
    assert _CONFLICT_RUN_OLD not in p
    assert "충돌 해결의 판단 근거를 이슈 로그에 한 줄 남겨라" in p


def test_conflict_prompt_other_repo_unchanged(conn, monkeypatch):
    """양 상태 — `gate_ledger` 가 없거나 거짓인 저장소의 충돌 문안은 한 글자도 안 바뀐다."""
    iid = tracker.create(conn, "이슈", size="M")
    edge = tracker.merge_req(conn, tracker.merge_req_create(conn, iid, "feature", "초록"))
    claude = tracker.merge_req(conn, tracker.merge_req_create(conn, iid, "feature2", "초록", repo="claude"))
    for row in (edge, claude):
        gate = merge_worker._gate_cmd(merge_worker._spec(row))
        p = merge_worker.repair_prompt(row, "conflict", "상세")
        assert f"`{gate}`{_CONFLICT_RUN_OLD}" in p, gate
        assert "표적 시험" not in p
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "gate_ledger", False)
    assert "표적 시험" not in merge_worker.repair_prompt(edge, "conflict", "상세")


def test_launch_repair_marks_only_after_result(conn, monkeypatch):
    """발사 실패는 상태를 안 바꾼다 — 발사 전에 손대면 실패 갈래에서 재개
    의사가 증발한다(2026-08-19 durable)."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    calls = []

    def boom(*a, **kw):
        raise OSError("발사 실패")

    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: "/tmp/wt-x")
    monkeypatch.setattr(merge_worker.dispatch, "run_claude", boom)
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda *a, **kw: calls.append(a))
    merge_worker.launch_repair(row, "conflict", "충돌 상세")
    assert calls, "발사가 실패해도 사람에게는 알린다"
    logs = tracker.logs(conn, iid)
    assert all("세션 발사" not in str(l["text"]) for l in logs), \
        "안 뜬 세션을 떴다고 적으면 안 된다"


# CLI 2.1.281+ 가 신뢰 안 된 폴더의 `--bg` 를 거절할 때 내는 글(2026-09-25
# 실측 — 경로만 바꿨다).
_TRUST_REFUSAL = ("Workspace not trusted. Run `claude` in "
                  "/srv/u/.claude/.claude/worktrees/feature once and accept "
                  "the trust prompt, then retry.\n")


def test_launch_repair_rc_nonzero_notifies_but_no_log(conn, monkeypatch):
    """예외는 안 났지만 rc!=0 — 이것도 '안 떴다'다. 로그에 흔적을 남기면
    안 된다. 알림에는 CLI 가 낸 거절 사유가 폰이 받는 200자 안에 실린다
    (이슈 #755 — 신뢰 거절은 rc 만으로는 원인을 모른다). 상세가 길어도
    사유가 잘리지 않아야 한다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    # 워크트리를 안 주면 발사 전 「워크트리 없음」 갈래로 새서 rc 갈래를 안 밟는다
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: "/tmp/wt-x")
    monkeypatch.setattr(merge_worker.dispatch, "run_claude",
                        lambda *a, **kw: ("name", 1, _TRUST_REFUSAL))
    calls = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda *a, **kw: calls.append(a))
    merge_worker.launch_repair(row, "gate_red", "게이트 red 상세 " * 20)
    assert len(calls) == 1, "rc!=0 이어도 사람에게는 알린다"
    assert "발사 실패(rc=1: Workspace not trusted." in calls[0][2][:200]
    logs = tracker.logs(conn, iid)
    assert logs == [], "안 뜬 세션을 로그에 남기면 안 된다"


def test_launch_repair_rc_nonzero_without_output_says_rc_only(conn,
                                                              monkeypatch):
    """출력이 비면 사유 자리를 비운다 — 빈 콜론을 남기지 않는다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: "/tmp/wt-x")
    monkeypatch.setattr(merge_worker.dispatch, "run_claude",
                        lambda *a, **kw: ("name", 2, " \n"))
    calls = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda *a, **kw: calls.append(a))
    merge_worker.launch_repair(row, "gate_red", "게이트 red 상세")
    assert calls[0][2] == "게이트 red 상세 / 수리 세션 발사 실패(rc=2) — 직접 봐야 한다"


def test_launch_repair_success_logs_bg_id_and_notifies(conn, monkeypatch):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: "/tmp/wt-x")  # #267: 워크트리 없으면 미발사
    monkeypatch.setattr(
        merge_worker.dispatch, "run_claude",
        lambda *a, **kw: ("merge-feature", 0,
                          "backgrounded · deadbeef · merge-feature"))
    calls = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda *a, **kw: calls.append(a))
    merge_worker.launch_repair(row, "conflict", "충돌 상세")
    assert calls, "성공해도 알린다 — 무슨 세션이 떴는지 사람이 알아야 한다"
    logs = tracker.logs(conn, iid)
    assert len(logs) == 1
    assert "머지 수리 발사" in logs[0]["text"]
    assert "deadbeef" in logs[0]["text"]
    assert row["branch"] in logs[0]["text"]


def test_launch_repair_success_without_bg_id_logs_fallback_text(conn,
                                                                 monkeypatch):
    """bg id 를 못 뽑아도(옛 wrapper 등) 로그는 남긴다 — 발사 자체는
    성공(rc=0)했으니까. 다만 id 를 모른다는 사실은 그대로 적는다."""
    iid = tracker.create(conn, "이슈", size="M")
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: "/tmp/wt-x")  # #267: 워크트리 없으면 미발사
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    monkeypatch.setattr(
        merge_worker.dispatch, "run_claude",
        lambda *a, **kw: ("merge-feature", 0, "이상한 출력"))
    monkeypatch.setattr(merge_worker, "_notify", lambda *a, **kw: None)
    merge_worker.launch_repair(row, "conflict", "충돌 상세")
    logs = tracker.logs(conn, iid)
    assert len(logs) == 1
    assert "id 못 읽음" in logs[0]["text"]


def test_launch_repair_calls_dispatch_with_prompt_and_seq(conn, monkeypatch):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: "/tmp/wt-x")  # #267: 워크트리 없으면 미발사
    captured = {}

    def fake_run_claude(prompt, seq, **kw):
        captured["prompt"] = prompt
        captured["seq"] = seq
        captured["kw"] = kw
        return ("n", 0, "backgrounded · cafefeed · n")

    monkeypatch.setattr(merge_worker.dispatch, "run_claude", fake_run_claude)
    monkeypatch.setattr(merge_worker, "_notify", lambda *a, **kw: None)
    merge_worker.launch_repair(row, "gate_red", "상세")
    assert captured["seq"] == row["id"]
    assert captured["prompt"] == merge_worker.repair_prompt(row, "gate_red",
                                                             "상세")
    assert captured["kw"]["display"] == f'merge-{row["id"]}-{row["branch"]}'      # 큐 번호가 든다(이슈 #1994)


def test_notify_builds_payload_and_swallows_publish_exception(conn,
                                                               monkeypatch):
    """`_notify` 는 폰이 안 울려도(발송이 던져도) 큐를 못 세운다."""
    captured = []

    def boom_dispatch(note):
        captured.append(note)
        raise RuntimeError("네트워크 끊김")

    monkeypatch.setattr(notify, "_dispatch", boom_dispatch)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    merge_worker._notify(row, "머지 보류", "겹침 있음")  # 예외가 새면 실패
    assert captured, "_dispatch 가 호출됐어야 한다"
    note = captured[0]
    # 보류도 사람이 풀어야 하는 요구라 기본 종류(`merge_fail`)로 폰에 간다(이슈 #1231)
    assert note["kind"] == "merge_fail"
    # 머지 갈래 알림은 그 행의 저장소를 싣고 열린다(이슈 #20179 판 6 — `scope.list_url`)
    assert note["url"] == f"{merge_worker.OPS_SVC_BASE}/merge?repo={row['repo']}"
    assert str(row["issue_id"]) in note["title"] + note["body"]
    assert row["branch"] in note["title"] + note["body"]    # 꼴 손질(판 3) — 옛 제목 글은 본문 요지로


def test_notify_default_kind_is_merge_fail(conn, monkeypatch):
    """머지 실패는 요구다(이슈 #1231) — 기본 종류가 통지(`merge`)면 폰 보류에 걸려 사람이 손볼 실패가
    원장에만 남는다. 끝났다는 통보만 호출부가 `merge` 를 명시한다."""
    kinds = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: kinds.append(kind) or True)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    merge_worker._notify(row, "머지 실패", "x")
    assert kinds == ["merge_fail"]
    assert notify.is_notice("merge") and not notify.is_notice("merge_fail")


def test_notify_merge_fail_is_banner_and_merge_notice_is_default_prio(conn, monkeypatch):
    """요구 `merge_fail` 은 prio 4 배너, 끝났다는 통지 `merge` 는 기본 3(이슈 #1231) — 우선순위가 종류를 따라간다."""
    seen = []
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: seen.append((kind, kw.get("prio", 3))) or True)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    merge_worker._notify(row, "머지 실패", "x")
    merge_worker._notify(row, "머지 완료", "x", kind="merge")
    assert seen == [("merge_fail", 4), ("merge", 3)]


def test_process_conflict_path_launches_repair_via_stub(conn, repo,
                                                         monkeypatch):
    """end-to-end: process() 가 conflict verdict 를 낼 때 launch_repair 가
    실제로 불려 로그·발사 둘 다 남는지 확인한다(자동 dispatch 스텁 사용)."""
    _sh(repo, "checkout", "develop")
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: "/tmp/wt-x")  # #267: 워크트리 없으면 미발사
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (False, "충돌: 선병합 실패"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok
    assert verdict == "conflict"
    logs = tracker.logs(conn, iid)
    texts = [l["text"] for l in logs]
    assert any("머지 실패" in t for t in texts)
    assert any("머지 수리 발사" in t for t in texts), \
        "기본 dispatch 스텁은 성공하므로 발사 로그가 남아야 한다"
def test_process_returns_computed_verdict_when_repair_bookkeeping_raises(
        conn, repo, monkeypatch):
    """launch_repair 의 발사-후 뒷정리(tracker.connect 등)가 터져도, process()
    가 이미 계산해 _mark·_log 까지 마친 verdict 는 그대로 돌려줘야 한다 —
    drain 이 그 verdict 로 conflict(다음 항목으로) vs gate_red(큐 정지) 를
    가른다(2026-08-20 독립 리뷰 Important, Task 6 fix round 1). dispatch.
    run_claude 는 conftest 의 전역 스텁이 rc=0 성공을 돌려주므로 launch_repair
    가 실제로 post-launch 블록까지 들어간다 — 그 안의 `tracker.connect()`
    세 번째 호출만 터뜨린다. 첫째는 process() 자신의 진입 connect 고(살려 둬야
    process 가 정상 시작한다), 둘째는 발사 **앞** 가드(이슈 #841)의 connect 다 —
    그것까지 터뜨리면 가드 실패 갈래(미발사)로 새서 이 테스트가 뒷정리를 안 잰다.
    가드 쪽 실패는 `test_guard_auto_launch.py` 가 잰다."""
    # feature 는 애초에 develop(base) 위에서 갈라져 base 를 이미 담고 있다 —
    # base 를 먼저 전진시켜야 base_is_merged() 가 False 를 내 게이트 경로
    # (mocked run_gate)를 실제로 타게 만든다(기존 conflict/gate_red 테스트와
    # 같은 패턴, test_process_verdict_is_conflict_when_gate_summary_prefixed 참조).
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (False, "충돌: 선병합 실패"))
    real_connect = tracker.connect
    calls = {"n": 0}

    def flaky_connect():
        calls["n"] += 1
        if calls["n"] <= 2:
            return real_connect()  # process() 의 진입 connect·발사 앞 가드 connect — 살린다
        raise sqlite3.OperationalError("db 잠김(뒷정리 단계 흉내)")

    monkeypatch.setattr(merge_worker.tracker, "connect", flaky_connect)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok
    assert verdict == "conflict", \
        "뒷정리가 터져도 process 는 이미 계산해둔 verdict 를 돌려줘야 한다"
    assert calls["n"] >= 3, "launch_repair 의 post-launch connect 까지 가야 이 테스트가 뭘 검증하는지 의미가 있다"


# ── _tree_check: 게이트 트리 ≠ 머지 트리 경고의 수신자(이슈 #579 태스크 2) ──
# 트리가 다를 때 경고를 누구에게 보내는가가 실측 병목이었다 — #123 만
# 응답했고 #385·#552 는 무응답으로 흘렀다. wait:merge 로 이어받을 자식이
# 있으면 그 자식이 다음 회차에 볼 로그로, 없으면 원 이슈의 자유답변형
# [결정 필요] 카드로 보낸다.

def test_tree_check_logs_open_waiting_child_and_skips_decision(conn, repo,
                                                                monkeypatch):
    """대기 중(open) wait:merge 자식이 있으면 그 자식 로그에 남기고 원
    이슈엔 결정 카드를 세우지 않는다 — 이어받을 사람이 이미 정해져 있다."""
    parent = tracker.create(conn, "부모", size="M")
    child = tracker.create(conn, "자식", tags="wait:merge", parent_id=parent, size="M")
    calls = []
    monkeypatch.setattr(notify, "emit_detail",
                        lambda *a, **kw: calls.append((a, kw)) or (True, ""))
    row = {"issue_id": parent, "base": "develop", "branch": "feature"}

    merge_worker._tree_check(conn, row, "abc1234", str(repo))

    parent_logs = [e["text"] for e in tracker.logs(conn, parent)]
    child_logs = [e["text"] for e in tracker.logs(conn, child)]
    # 원 이슈 줄은 종전 그대로다(컨트롤러 룰링 — 기록 연속성).
    assert parent_logs == [
        "[머지 확인] 게이트 트리 ≠ 머지 트리(abc1234) — 그 사이 develop 가 "
        "움직였다. 빠진 커밋의 영향을 확인해라"]
    assert child_logs == [
        f"[머지 확인] 선행 #{parent} 머지(abc1234) — 게이트 트리 ≠ 머지 "
        "트리, 그 사이 develop 가 움직였다. 빠진 커밋의 영향을 이 회차에서 "
        "확인해라"]
    assert tracker.decisions(conn, parent, state="open") == []
    assert calls == [], "자식이 있는 갈래는 알림을 새로 보내면 안 된다"


def test_tree_check_logs_hold_child_and_skips_decision(conn, repo,
                                                        monkeypatch):
    """hold 자식도 같다 — 사람이 세운 판이라 발사만 미루는 것이지 이어받을
    사람이 없는 게 아니다."""
    parent = tracker.create(conn, "부모", size="M")
    child = tracker.create(conn, "보류 자식", tags="wait:merge",
                           parent_id=parent, size="M")
    tracker.update(conn, child, state="hold")
    calls = []
    monkeypatch.setattr(notify, "emit_detail",
                        lambda *a, **kw: calls.append((a, kw)) or (True, ""))
    row = {"issue_id": parent, "base": "develop", "branch": "feature"}

    merge_worker._tree_check(conn, row, "abc1234", str(repo))

    child_logs = [e["text"] for e in tracker.logs(conn, child)]
    assert child_logs == [
        f"[머지 확인] 선행 #{parent} 머지(abc1234) — 게이트 트리 ≠ 머지 "
        "트리, 그 사이 develop 가 움직였다. 빠진 커밋의 영향을 이 회차에서 "
        "확인해라"]
    assert tracker.decisions(conn, parent, state="open") == []
    assert calls == []


def test_tree_check_no_children_opens_decision_and_notifies(conn, repo,
                                                             monkeypatch):
    """이어받을 wait:merge 후속이 없으면 원 이슈에 자유답변형 [결정 필요]
    카드를 세우고 폰 알림을 보낸다 — 선택지·기본값이 있으면 60분 자동
    확정이 붙으므로 둘 다 비어야 한다."""
    parent = tracker.create(conn, "이슈", size="M")
    calls = []
    monkeypatch.setattr(notify, "emit_detail",
                        lambda *a, **kw: calls.append((a, kw)) or (True, ""))
    row = {"issue_id": parent, "base": "develop", "branch": "feature"}

    merge_worker._tree_check(conn, row, "abc1234", str(repo))

    # tracker.logs 는 id DESC(최신 먼저) 다 — [결정 필요] 가 나중에(더 큰
    # id 로) 적혔으니 목록에서는 앞에 온다. 그래도 원 줄이 **먼저 적혔다**
    # 는 사실 자체(컨트롤러 룰링 — 기록 연속성)는 이 순서로 확인된다.
    parent_logs = [e["text"] for e in tracker.logs(conn, parent)]
    assert parent_logs == [
        "[결정 필요] 게이트 트리 ≠ 머지 트리(abc1234) — 그 사이 develop 가 "
        "움직였는데 이어받을 wait:merge 후속이 없다. 머지된 develop 에서 "
        "빠진 커밋의 영향을 확인하고 결과를 답해라",
        "[머지 확인] 게이트 트리 ≠ 머지 트리(abc1234) — 그 사이 develop 가 "
        "움직였다. 빠진 커밋의 영향을 확인해라"]
    decisions = tracker.decisions(conn, parent, state="open")
    assert len(decisions) == 1
    assert decisions[0]["body"] == (
        "[결정 필요] 게이트 트리 ≠ 머지 트리(abc1234) — 그 사이 develop 가 "
        "움직였는데 이어받을 wait:merge 후속이 없다. 머지된 develop 에서 "
        "빠진 커밋의 영향을 확인하고 결과를 답해라")
    assert decisions[0]["options"] == json.dumps([tracker.STATUS_QUO_LABEL], ensure_ascii=False)
    assert decisions[0]["default_opt"] is None
    assert calls and calls[0][0][0] == "decision"


def test_tree_check_same_tree_logs_nothing(conn, repo, monkeypatch):
    """게이트 트리 == 머지 트리면 아무것도 안 남는다 — 기존 동작 보존."""
    calls = []
    monkeypatch.setattr(notify, "emit_detail",
                        lambda *a, **kw: calls.append((a, kw)) or (True, ""))
    iid = tracker.create(conn, "이슈", size="M")
    row = {"issue_id": iid, "base": "develop", "branch": "develop"}

    merge_worker._tree_check(conn, row, "abc1234", str(repo))

    assert tracker.logs(conn, iid) == []
    assert tracker.decisions(conn, iid, state="open") == []
    assert calls == []


# ── auto-sync 만 끼어든 머지는 카드 대신 한 줄(이슈 #992) ──
# claude-home main 에는 세션 시작마다 auto-sync 커밋이 들어온다 — 결정 카드
# 32건 중 31건이 그 경우였다. 위 테스트들의 sha("abc1234")는 저장소에 없어
# 끼어든 커밋을 못 읽으므로 종전 갈래를 탄다. 여기는 진짜 머지 커밋을 만든다.

def _merge_after(repo, subjects):
    """repo 픽스처의 feature 를 develop 에 --no-ff 로 머지하되, 그 전에
    develop 에 `subjects` 제목의 커밋을 쌓는다(게이트 뒤 끼어든 커밋)."""
    for i, subj in enumerate(subjects):
        (repo / f"sync{i}.txt").write_text(subj + "\n")
        _sh(repo, "add", "."); _sh(repo, "commit", "-m", subj)
    _sh(repo, "merge", "--no-ff", "-m", "merge feature", "feature")
    return _sh(repo, "rev-parse", "--short", "HEAD")


def test_tree_check_autosync_only_logs_one_line_without_card(conn, repo,
                                                             monkeypatch):
    calls = []
    monkeypatch.setattr(notify, "emit_detail",
                        lambda *a, **kw: calls.append((a, kw)) or (True, ""))
    sha = _merge_after(repo, ["auto-sync(start) host-a: memory 2",
                              "auto-sync(start) host-a: projects 1"])
    iid = tracker.create(conn, "이슈", size="M")
    row = {"issue_id": iid, "base": "develop", "branch": "feature"}

    merge_worker._tree_check(conn, row, sha, str(repo))

    assert [e["text"] for e in tracker.logs(conn, iid)] == [
        f"[머지 확인] 게이트 트리 ≠ 머지 트리({sha}) — auto-sync 만 끼어듦 "
        "— 영향 없음(그 사이 develop 에 auto-sync 2건)"]
    assert tracker.decisions(conn, iid, state="open") == []
    assert calls == []


def test_tree_check_autosync_only_skips_child_log(conn, repo, monkeypatch):
    """이어받을 wait:merge 자식이 있어도 자식에게 넘길 것이 없다."""
    parent = tracker.create(conn, "부모", size="M")
    child = tracker.create(conn, "자식", tags="wait:merge", parent_id=parent,
                           size="M")
    sha = _merge_after(repo, ["auto-sync(start) host-a: memory 2"])
    row = {"issue_id": parent, "base": "develop", "branch": "feature"}

    merge_worker._tree_check(conn, row, sha, str(repo))

    assert tracker.logs(conn, child) == []
    assert len(tracker.logs(conn, parent)) == 1


def test_tree_check_mixed_interleave_keeps_card(conn, repo, monkeypatch):
    """auto-sync 가 아닌 커밋이 하나라도 섞이면 종전대로 카드를 세운다 —
    파일이 안 겹쳐도(sync1.txt 는 브랜치와 무관) 카드다(선택지 2 는 밖)."""
    calls = []
    monkeypatch.setattr(notify, "emit_detail",
                        lambda *a, **kw: calls.append((a, kw)) or (True, ""))
    sha = _merge_after(repo, ["auto-sync(start) host-a: memory 2",
                              "[#438] 사이트 대장 evidence 재생성"])
    iid = tracker.create(conn, "이슈", size="M")
    row = {"issue_id": iid, "base": "develop", "branch": "feature"}

    merge_worker._tree_check(conn, row, sha, str(repo))

    logs = [e["text"] for e in tracker.logs(conn, iid)]
    assert logs[-1] == (f"[머지 확인] 게이트 트리 ≠ 머지 트리({sha}) — 그 사이 "
                        "develop 가 움직였다. 빠진 커밋의 영향을 확인해라")
    assert len(tracker.decisions(conn, iid, state="open")) == 1
    assert calls and calls[0][0][0] == "decision"


def test_autosync_only_count_edges(repo):
    """제목이 auto-sync 로 **시작**해야 한다 — 가운데 든 것은 아니다. 머지
    커밋이 아니거나(부모 하나) 없는 sha 면 0."""
    assert merge_worker._autosync_only_count(str(repo), "deadbee") == 0
    assert merge_worker._autosync_only_count(str(repo), "HEAD") == 0
    sha = _merge_after(repo, ["merge main into auto-sync fix"])
    assert merge_worker._autosync_only_count(str(repo), sha) == 0


def test_archive_after_merge_backs_up_and_removes(conn, tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t"); _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "branch", "feature")
    wt = tmp_path / "wt"
    _sh(r, "worktree", "add", str(wt), "feature")
    (wt / "scratch.md").write_text("메모\n")
    fake_dev_ls(r)  # 슬롯 없음 — spec §4.2 점검은 확인이 안 되면 거절한다
    use_repo(monkeypatch, r)
    monkeypatch.setattr(merge_worker.worktree_archive, "ARCHIVE_DIR",
                        str(tmp_path / "arc"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    merge_worker.archive_after_merge(conn, row, "abc1234")
    arc = tmp_path / "arc"
    made = list(arc.iterdir())
    assert made, "백업 디렉토리가 생겨야 한다"
    assert (made[0] / "untracked" / "scratch.md").exists()
    assert not wt.exists(), "백업 후 워크트리를 제거한다"
    texts = [l["text"] for l in tracker.logs(conn, iid)]
    assert any("워크트리 정리" in t and "RESTORE.md" in t for t in texts), \
        "정리 로그에 브랜치명과 복원 경로가 남아야 한다"


def test_archive_after_merge_keeps_worktree_when_unsafe(conn, tmp_path,
                                                        monkeypatch):
    """안전 점검이 걸리면 백업만 하고 제거는 건너뛴다."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t"); _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "branch", "feature")
    wt = tmp_path / "wt"
    _sh(r, "worktree", "add", str(wt), "feature")
    (wt / "new.txt").write_text("미머지\n")
    _sh(wt, "add", "."); _sh(wt, "commit", "-m", "미머지 커밋")
    fake_dev_ls(r)
    use_repo(monkeypatch, r)
    monkeypatch.setattr(merge_worker.worktree_archive, "ARCHIVE_DIR",
                        str(tmp_path / "arc"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    merge_worker.archive_after_merge(conn, row, "abc1234")
    assert wt.exists(), "미머지 커밋이 있으면 안 지운다"
    # 양 상태 매트릭스 — 제거를 건너뛴 쪽만 보면 "애초에 백업도 안 된 것"과
    # 구분이 안 된다. 백업이 실제로 섰는지, 그리고 그 위치가 로그에 남아
    # 사람이 찾을 수 있는지까지 같이 확인한다.
    arc = tmp_path / "arc"
    made = list(arc.iterdir())
    assert made, "제거를 건너뛰어도 백업은 남아야 한다"
    texts = [l["text"] for l in tracker.logs(conn, iid)]
    assert any("워크트리 보관" in t and "미머지 커밋" in t for t in texts), \
        "보관 로그에 백업 경로와 거부 사유가 함께 남아야 한다"


def _landed_worktree(conn, tmp_path, monkeypatch, bg="bg1779"):
    """머지가 끝난(브랜치 끝 = develop) 깨끗한 워크트리와, 그 이슈에 묶인 세션 `bg` 하나(이슈 #1779 판 2).
    → (iid, row, wt). 레지스트리는 각 시험이 `sessguard.registry_rows` 로 대역한다."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t"); _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "branch", "feature")
    wt = tmp_path / "wt"
    _sh(r, "worktree", "add", str(wt), "feature")
    fake_dev_ls(r)
    use_repo(monkeypatch, r)
    monkeypatch.setattr(merge_worker.worktree_archive, "ARCHIVE_DIR",
                        str(tmp_path / "arc"))
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_session(conn, iid, "t", claude_sid=f"sid-{bg}", bg_id=bg)
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    return iid, tracker.merge_req(conn, rid), wt


def _registry(monkeypatch, rows):
    import sessguard
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: list(rows))


def _reg_row(bg, status="busy"):
    return {"sid": f"sid-{bg}", "bg": bg, "pid": 1, "status": status,
            "status_at": 0, "sock": f"/tmp/{bg}.sock"}


def test_live_session_keeps_worktree_at_landing(conn, tmp_path, monkeypatch):
    """그 이슈에 산 세션이 있으면 착지 때 워크트리를 지우지 않는다(사용자 승인 1779.4) — 백업은 선다.
    인계하고 멈추려는 세션(쉬는 중)도 산 세션이다. 로그는 첫 시도에만, 스윕(`retry=True`)은 반환값만."""
    iid, row, wt = _landed_worktree(conn, tmp_path, monkeypatch)
    _registry(monkeypatch, [_reg_row("bg1779", status="idle")])
    assert merge_worker.archive_after_merge(conn, row, "abc1234") == "kept: 산 세션"
    assert wt.exists(), "산 세션이 일하는 워크트리는 남긴다"
    assert list((tmp_path / "arc").iterdir()), "남겨도 백업은 선다"
    texts = [l["text"] for l in tracker.logs(conn, iid)]
    assert ("[워크트리 보관] feature — 산 세션 bg1779 이 이 이슈에서 일하는 중이라 제거를 "
            "미룬다(세션이 끝나면 정리 스윕이 지운다)") in texts, texts
    assert not any("워크트리 정리" in t for t in texts)
    before = len(texts)
    assert merge_worker.archive_after_merge(conn, row, "abc1234", retry=True) == "kept: 산 세션"
    assert wt.exists()
    assert len(tracker.logs(conn, iid)) == before, "스윕은 이슈 로그에 적지 않는다"


def test_sweep_removes_after_session_ends(conn, tmp_path, monkeypatch):
    """세션이 끝나면(빈 레지스트리) 지금의 정리 스윕(`retry=True`)이 같은 워크트리를 지운다."""
    iid, row, wt = _landed_worktree(conn, tmp_path, monkeypatch)
    _registry(monkeypatch, [_reg_row("bg1779")])
    assert merge_worker.archive_after_merge(conn, row, "abc1234") == "kept: 산 세션"
    _registry(monkeypatch, [])
    assert merge_worker.archive_after_merge(conn, row, "abc1234", retry=True) == "removed"
    assert not wt.exists()
    assert any("워크트리 정리" in l["text"] and "재시도로 제거" in l["text"]
               for l in tracker.logs(conn, iid))


def test_live_session_on_other_issue_does_not_keep(conn, tmp_path, monkeypatch):
    """남의 이슈에 묶인 세션은 이 이슈의 산 세션이 아니다 — 종전대로 지운다."""
    iid, row, wt = _landed_worktree(conn, tmp_path, monkeypatch)
    other = tracker.create(conn, "남", size="M")
    tracker.add_session(conn, other, "t", claude_sid="sid-other", bg_id="other")
    _registry(monkeypatch, [_reg_row("other")])
    assert merge_worker.archive_after_merge(conn, row, "abc1234") == "removed"
    assert not wt.exists()


def test_닿지_않는_PC_의_세션이_걸린_이슈의_워크트리는_남긴다(conn, tmp_path, monkeypatch):
    """그 세션이 도는지 모르는 것이지 없는 것이 아니다(이슈 #20676)."""
    import mirror
    iid, row, wt = _landed_worktree(conn, tmp_path, monkeypatch)
    conn.execute("UPDATE issue_session SET pc='w1' WHERE issue_id=?", (iid,))
    conn.commit()
    _registry(monkeypatch, [])
    monkeypatch.setattr(mirror, "live", lambda pc: mirror.Live(pc, [], 60, True, ""))
    assert merge_worker.archive_after_merge(conn, row, "abc1234") == "kept: 세션 확인 실패"
    assert wt.exists() and any("w1 이 닿지 않는다" in l["text"] for l in tracker.logs(conn, iid))
    monkeypatch.setattr(mirror, "live", lambda pc: mirror.Live(pc, [], 1, False, "b1"))
    assert merge_worker.archive_after_merge(conn, row, "abc1234", retry=True) == "removed"


def test_registry_error_keeps_worktree(conn, tmp_path, monkeypatch):
    """레지스트리를 못 읽으면 「없다」가 아니라 「못 물어봤다」다 — 지우지 않는다."""
    import sessguard
    iid, row, wt = _landed_worktree(conn, tmp_path, monkeypatch)

    def _broken(*a, **k):
        raise sessguard.RegistryError("폴더 없음")
    monkeypatch.setattr(sessguard, "registry_rows", _broken)
    assert merge_worker.archive_after_merge(conn, row, "abc1234") == "kept: 세션 확인 실패"
    assert wt.exists()
    texts = [l["text"] for l in tracker.logs(conn, iid)]
    # 머리는 산 세션 줄과 같은 브랜치 이름이다(백업 경로가 아니다)
    assert "[워크트리 보관] feature — 제거는 건너뛴다: 세션 확인 실패 — 폴더 없음" in texts, texts
    before = len(texts)
    assert merge_worker.archive_after_merge(conn, row, "abc1234", retry=True) == "kept: 세션 확인 실패"
    assert wt.exists()
    assert len(tracker.logs(conn, iid)) == before, "스윕은 이슈 로그에 적지 않는다"


def test_archive_after_merge_keeps_worktree_when_archive_fails(
        conn, tmp_path, monkeypatch):
    """백업 자체가 실패하면(OSError) 워크트리는 절대 지우지 않는다 —
    백업 없는 삭제는 이 기능이 없애려던 바로 그 부담을 되살린다. 로그엔
    워크트리 경로와, archive() 가 중간에 죽었을 때 partial 백업이 남을 수
    있는 archive-root 도 함께 실려야 한다(독립 리뷰 Minor 2건 — Finding 3·4:
    사람의 다음 행동은 그 워크트리를 들여다보는 것과, 혹시 반쯤 만들어진
    백업 디렉토리가 있는지 archive-root 를 훑는 것 둘 다다)."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t"); _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "branch", "feature")
    wt = tmp_path / "wt"
    _sh(r, "worktree", "add", str(wt), "feature")
    use_repo(monkeypatch, r)
    arc = tmp_path / "arc"
    monkeypatch.setattr(merge_worker.worktree_archive, "ARCHIVE_DIR", str(arc))

    def _boom(*a, **kw):
        raise OSError("디스크 꽉 참(흉내)")

    monkeypatch.setattr(merge_worker.worktree_archive, "archive", _boom)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    merge_worker.archive_after_merge(conn, row, "abc1234")
    assert wt.exists(), "백업이 실패하면 워크트리를 남긴다"
    texts = [l["text"] for l in tracker.logs(conn, iid)]
    assert any("워크트리 백업 실패" in t and str(wt) in t and str(arc) in t
               for t in texts), \
        "백업 실패 로그엔 워크트리 경로와 partial 백업이 남을 수 있는 " \
        "archive-root 를 함께 남겨야 한다"


def test_archive_after_merge_unexpected_exception_does_not_escape(
        conn, tmp_path, monkeypatch):
    """archive()·safe_to_remove() 밖에서(git 호출 자체 등) 예상 못한 예외가
    나도 process() 로 새면 안 된다 — 이미 성공 기록된 머지를 실패로 보이게
    만들면 재실행을 부른다(이 plan 에서 두 번 반복된 버그 클래스).

    독립 리뷰 Important(Finding 1) — archive() 가 이미 성공한 뒤(즉 백업이
    실제로 섰는데) 그 다음 단계에서 예외가 나면, 실패 로그에도 그 백업
    경로가 실려야 한다. 처음엔 "예상 못한 오류" 만 남기고 경로를 빼먹어,
    백업은 있는데 사람이 못 찾는 상태였다 — 이 assertion 이 그 결함
    재현이다."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t"); _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "branch", "feature")
    wt = tmp_path / "wt"
    _sh(r, "worktree", "add", str(wt), "feature")
    use_repo(monkeypatch, r)
    arc = tmp_path / "arc"
    monkeypatch.setattr(merge_worker.worktree_archive, "ARCHIVE_DIR", str(arc))

    def _boom(*a, **kw):
        raise RuntimeError("예상 못한 오류(흉내)")

    monkeypatch.setattr(merge_worker.worktree_archive, "safe_to_remove", _boom)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    merge_worker.archive_after_merge(conn, row, "abc1234")  # 예외가 안 나야 한다
    assert wt.exists(), "정리 단계 예외에도 워크트리를 남긴다"
    made = list(arc.iterdir())
    assert made, "safe_to_remove 가 터지기 전에 archive() 는 이미 성공했어야 한다"
    texts = [l["text"] for l in tracker.logs(conn, iid)]
    assert any("워크트리 정리 실패" in t and str(made[0]) in t for t in texts), \
        "백업이 이미 섰으면 예상 못한 예외 로그에도 그 경로가 실려야 한다"


def test_archive_after_merge_missing_row_keys_do_not_escape(
        conn, tmp_path, monkeypatch):
    """row 에 예상 키(issue_id 등)가 없는 방어적 상황에서, 예외 핸들러
    자신이 KeyError 를 내며 process() 로 새면 안 된다(독립 리뷰 Minor —
    Finding 2). `_log` 는 `sqlite3.Error` 만 삼키므로, 핸들러 안에서
    `row["issue_id"]` 를 다시 인덱싱하다 KeyError 가 나면 그건 이 except
    블록 밖으로 그대로 나간다 — `.get()` 으로 미리 뽑은 로컬만 쓰면 이
    경로 자체가 없어진다."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t"); _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "branch", "feature")
    wt = tmp_path / "wt"
    _sh(r, "worktree", "add", str(wt), "feature")
    use_repo(monkeypatch, r)
    monkeypatch.setattr(merge_worker.worktree_archive, "ARCHIVE_DIR",
                        str(tmp_path / "arc"))

    def _boom(*a, **kw):
        raise RuntimeError("예상 못한 오류(흉내)")

    monkeypatch.setattr(merge_worker.worktree_archive, "safe_to_remove", _boom)
    row = {"branch": "feature", "base": "develop"}  # issue_id 키 자체가 없다
    merge_worker.archive_after_merge(conn, row, "abc1234")  # 예외가 안 나야 한다
    assert wt.exists()


def test_archive_after_merge_worktree_survives_when_archive_raises_non_oserror(
        conn, tmp_path, monkeypatch):
    """archive() 가 OSError 가 아닌 예외(실제 TimeoutExpired 를 흉내)를 내면
    안쪽 `except OSError` 를 그냥 통과해 바깥 except 로 떨어진다 — 그 경로는
    `out` 이 끝내 채워지지 않는다. 워크트리는 남아야 하고, 로그엔
    archive-root 가 belt-and-braces 로 남아야 한다(독립 리뷰 round 2 —
    round 1 은 이 정확한 실패 지점을 놓쳤다: archive() 진입 직후 나는
    TimeoutExpired 는 OSError 가 아니라서 round 1 의 `except OSError` 로그도
    타지 않고, `out` 도 안 채워져 round 1 의 outer 로그(당시엔 archive-root
    언급이 없었다)도 정보가 비었다)."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t"); _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "branch", "feature")
    wt = tmp_path / "wt"
    _sh(r, "worktree", "add", str(wt), "feature")
    use_repo(monkeypatch, r)
    arc = tmp_path / "arc"
    monkeypatch.setattr(merge_worker.worktree_archive, "ARCHIVE_DIR", str(arc))

    def _boom(*a, **kw):
        raise RuntimeError("TimeoutExpired 흉내 — OSError 가 아니다")

    monkeypatch.setattr(merge_worker.worktree_archive, "archive", _boom)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    merge_worker.archive_after_merge(conn, row, "abc1234")  # 예외가 안 나야 한다
    assert wt.exists(), "archive() 가 OSError 아닌 예외로 실패해도 워크트리를 남긴다"
    texts = [l["text"] for l in tracker.logs(conn, iid)]
    assert any("워크트리 정리 실패" in t and str(arc) in t for t in texts), \
        "out 이 None 인 경로에서도 archive-root 를 belt-and-braces 로 남겨야 한다"


# ── 등록 경로 — 자동/승인 모드 (이슈 #113 태스크 9) ────────────────────

def test_register_auto_mode_approves_and_spawns(conn, monkeypatch):
    spawned = []
    monkeypatch.setattr(merge_queue, "spawn_worker",
                        lambda repo=None: spawned.append(repo) or True)
    tracker.setting_set(conn, "merge.auto", "1")
    iid = tracker.create(conn, "이슈", size="M")
    code, body = merge_queue.handle_request_api(iid, "feature", "초록")
    assert code == 200
    rows = tracker.merge_reqs(conn)
    assert rows[0]["state"] == "approved"
    assert spawned == ["edge"], "자동 모드는 등록 즉시 그 저장소 워커를 띄운다"
    assert "곧 처리" in body


def test_register_manual_mode_waits_and_does_not_spawn(conn, monkeypatch):
    spawned = []
    monkeypatch.setattr(merge_queue, "spawn_worker",
                        lambda repo=None: spawned.append(repo) or True)
    tracker.setting_set(conn, "merge.auto", "0")
    iid = tracker.create(conn, "이슈", size="M")
    code, body = merge_queue.handle_request_api(iid, "feature", "초록")
    assert code == 200
    assert tracker.merge_reqs(conn)[0]["state"] == "waiting"
    assert not spawned
    assert "/merge" in body, "승인 모드는 사람이 어디서 승인하는지 말해야 한다"


def test_register_survives_spawn_failure(conn, monkeypatch):
    """발사가 실패해도 등록은 남는다 — timer 가 회수한다."""
    def boom(repo=None):
        raise OSError("발사 실패")
    monkeypatch.setattr(merge_queue, "spawn_worker", boom)
    tracker.setting_set(conn, "merge.auto", "1")
    iid = tracker.create(conn, "이슈", size="M")
    code, _body = merge_queue.handle_request_api(iid, "feature", "초록")
    assert code == 200
    assert tracker.merge_reqs(conn)[0]["state"] == "approved"


def test_spawn_worker_launches_its_own_transient_unit(monkeypatch):
    """**`setsid` 가 아니라 `systemd-run` 이어야 한다**(이슈 #705).

    `setsid` 는 세션만 옮기고 cgroup 은 못 뗀다 — 그 자식은
    `console.service`(`KillMode=control-group`) 안에 남아, 머지 끝의
    `bin/deploy-console` 이 콘솔을 재시작하는 순간 **워커가 자기 배포에 죽는다**
    (배포 헬스체크·이슈 로그·`blocked` 알림이 통째로 안 돈다).

    conftest 의 autouse 격리가 `spawn_worker` 자체를 스텁으로 바꿔놓으므로
    진짜 구현으로 되돌린 뒤 `subprocess.run` 만 가짜로 막는다."""
    calls = []

    class _P:
        returncode = 0
        stdout = stderr = ""

    monkeypatch.setattr(merge_queue, "spawn_worker", _REAL_SPAWN_WORKER)
    monkeypatch.setattr(merge_queue.subprocess, "run",
                        lambda a, **kw: calls.append((a, kw)) or _P())
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", "/tmp/i705.db")
    assert merge_queue.spawn_worker("edge") is True
    argv, _kw = calls[0]
    assert argv[0] == "systemd-run", "cgroup 을 떼는 유일한 방법이다"
    assert "--user" in argv and "--collect" in argv
    assert "setsid" not in argv, "setsid 는 cgroup 을 못 뗀다"
    # 저장소마다 워커다(이슈 #1538) — 그 행의 저장소를 argv 로 넘긴다
    assert argv[-3:] == ["--drain", "--repo", "edge"] and argv[-4].endswith("merge_worker.py")
    # 환경 승계 — `systemd-run` 은 호출자 환경을 안 물려준다. 안 옮기면
    # 워커가 조용히 다른 DB 를 본다(테스트·개발 슬롯이 그 경로다).
    assert "--setenv=WATCHDOG_TRACKER_DB=/tmp/i705.db" in argv


def test_spawn_worker_does_not_fall_back_to_setsid(monkeypatch):
    """유닛 기동이 실패해도 옛 경로로 되돌아가면 안 된다 — 되돌아가면 방금
    닫은 창이 조용히 다시 열린다. 등록은 이미 사실이고 timer 가 회수한다."""
    class _P:
        returncode = 1
        stdout = stderr = "Failed to start transient service"

    monkeypatch.setattr(merge_queue, "spawn_worker", _REAL_SPAWN_WORKER)
    monkeypatch.setattr(merge_queue.subprocess, "run", lambda a, **kw: _P())
    monkeypatch.setattr(
        merge_queue.subprocess, "Popen",
        lambda *a, **kw: pytest.fail("Popen 폴백이 살아 있다 — cgroup 창이 다시 열린다"))
    assert merge_queue.spawn_worker("edge") is False


def test_spawn_worker_swallows_exec_failure(monkeypatch):
    """`systemd-run` 이 아예 없는 머신에서도 등록이 500 으로 죽으면 안 된다."""
    monkeypatch.setattr(merge_queue, "spawn_worker", _REAL_SPAWN_WORKER)

    def boom(*_a, **_kw):
        raise FileNotFoundError("systemd-run")

    monkeypatch.setattr(merge_queue.subprocess, "run", boom)
    assert merge_queue.spawn_worker("edge") is False


def test_tick_drains_when_approved_and_spawn_fails(conn, monkeypatch):
    """--tick 은 안전망이다 — approved 가 있으면 그 저장소 워커를 띄우고, 못 띄우면 그 자리에서
    drain 을 돌린다(이슈 #1538 — 회수는 drain 안, 그 저장소 락 아래다)."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "대기")

    drained = []
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: False)
    monkeypatch.setattr(merge_worker, "drain",
                        lambda *a, **kw: drained.append(kw.get("repo")) or {"merged": 1})
    monkeypatch.setattr(merge_worker.worktree_archive, "prune",
                        lambda days=30: 0)
    rc = merge_worker.main(["--tick"])
    assert rc == 0
    assert drained == ["edge"], "approved 가 있으면 그 저장소 drain 이 돌아야 한다"


def test_tick_skips_drain_when_nothing_approved(conn, monkeypatch):
    drained = []
    monkeypatch.setattr(merge_worker, "drain",
                        lambda *a, **kw: drained.append(1) or {"merged": 0})
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: pytest.fail("대기가 없는데 띄웠다"))
    monkeypatch.setattr(merge_worker.worktree_archive, "prune",
                        lambda days=30: 0)
    rc = merge_worker.main(["--tick"])
    assert rc == 0
    assert not drained, "대기가 없으면 drain 을 부를 이유가 없다"


def test_main_drain_and_usage(monkeypatch):
    monkeypatch.setattr(merge_worker, "drain", lambda *a, **kw: {"merged": 0})
    assert merge_worker.main(["--drain"]) == 0
    assert merge_worker.main([]) == 2


# ── 독립 리뷰 round 1 반영 (이슈 #113 태스크 9) ─────────────────────────

def test_tick_runs_prune_even_when_db_step_raises(monkeypatch, capsys):
    """세이프티 넷 단계는 서로 독립이어야 한다 — DB 조회가 sqlite3.Error 로
    죽어도 아카이브 정리는 그 자체로 DB 에 기대지 않으니 실행돼야 한다."""
    def _boom(*a, **kw):
        raise sqlite3.Error("database is locked")

    monkeypatch.setattr(merge_worker.tracker, "connect", _boom)
    pruned = []
    monkeypatch.setattr(merge_worker.worktree_archive, "prune",
                        lambda days=30: pruned.append(1) or 3)
    rc = merge_worker.main(["--tick"])
    assert rc == 0
    assert pruned, "DB 단계가 죽어도 prune 은 실행돼야 한다 — 순서만으로 건너뛰면 안 된다"
    out = capsys.readouterr().out
    assert "'pruned': 3" in out, "무엇을 했는지 보고에 남아야 한다"
    assert "db_error" in out and "database is locked" in out, \
        "무엇을 건너뛰었는지도 보고에 남아야 한다"


def test_tick_reports_prune_failure_without_losing_merge_result(monkeypatch, capsys):
    """반대 방향도 검증한다 — prune 이 죽어도 drain 결과는 보고에 남는다."""
    monkeypatch.setattr(merge_worker, "drain",
                        lambda *a, **kw: {"merged": 2})
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: False)   # 그 자리 drain 갈래

    def _has_approved(conn, minutes=30):
        return ["edge"]  # approved 가 있다고 판정 → drain 을 탄다

    monkeypatch.setattr(merge_worker.tracker, "merge_req_lanes", _has_approved)

    def _boom_prune(days=30):
        raise OSError("디스크 꽉 참")

    monkeypatch.setattr(merge_worker.worktree_archive, "prune", _boom_prune)
    rc = merge_worker.main(["--tick"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "'merged': 2" in out, "prune 실패가 앞서 얻은 drain 결과를 지우면 안 된다"
    assert "prune_error" in out and "디스크 꽉 참" in out


# ── 화면(/merge) 자동/승인 토글 · 승인·재시도(이슈 #113 Task 10) ─────────
#
# 그물의 축: ① 새 액션(approve/retry) 이 parse_merge_path 화이트리스트를 통과
# 하는가 — console.py 라우팅 등재를 빠뜨리면 조용히 404 로 떨어지는 함정을
# 2026-08-15·08-19 에 두 번 밟았다(브리프 명시) ② 승인·재시도가 허용 상태
# 밖에서는 화면으로 사유를 말하고 상태를 안 바꾸는가 ③ 화면이 자동/승인 모드와
# 새 상태 알약(진행 중·등록, 자동 차례)을 실제로 보여주는가.

def test_parse_merge_path_accepts_new_actions():
    for action in ("run", "cancel", "approve", "retry"):
        assert merge_queue.parse_merge_path(f"/merge/7/{action}") == (7, action)
    assert merge_queue.parse_merge_path("/merge/abc/run") == (None, "")
    assert merge_queue.parse_merge_path("/merge/7") == (None, "")
    # 컬렉션 수준 경로 — parse_merge_path 로 보내면 'auto' 가 비십진이라
    # 404 로 떨어진다(console.py 가 이 함수 앞에서 따로 잡아야 하는 이유).
    assert merge_queue.parse_merge_path("/merge/auto") == (None, "")
    # /merge/resume(정지 해제)도 같은 컬렉션 수준 경로다 — console.py 가
    # 이 함수 앞에서 잡는다.
    assert merge_queue.parse_merge_path("/merge/resume") == (None, "")


def test_approve_moves_waiting_to_approved(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    code, _body, loc = merge_queue.handle_approve(rid, {})
    assert code == 200 and loc == "/merge"
    assert tracker.merge_req(conn, rid)["state"] == "approved"


def test_approve_refuses_non_waiting(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "merged", "abc")
    code, body, loc = merge_queue.handle_approve(rid, {})
    assert code == 200 and loc == ""
    assert "승인" in body, "이미 끝난 걸 승인하면 화면으로 사유를 말한다"
    assert tracker.merge_req(conn, rid)["state"] == "merged", \
        "거절 경로는 이미 종결된 상태를 다시 안 건드린다"


def test_retry_moves_failed_to_approved(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌")
    code, _body, loc = merge_queue.handle_retry(rid, {})
    assert code == 200 and loc == "/merge"
    assert tracker.merge_req(conn, rid)["state"] == "approved"


def test_retry_refuses_non_failed(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    code, body, loc = merge_queue.handle_retry(rid, {})
    assert code == 200 and loc == ""
    assert "재시도" in body
    assert tracker.merge_req(conn, rid)["state"] == "waiting"


def test_approve_and_retry_wake_worker(conn, monkeypatch):
    """승인·재시도 성공은 spawn_worker 를 부른다 — 승인 모드에서 방금 승인한
    항목이 다음 timer tick 까지 기다리지 않게 한다. conftest 의 autouse
    스텁을 이 테스트 안에서 되돌려 호출 여부만 기록한다."""
    calls = []
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: calls.append(repo))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    merge_queue.handle_approve(rid, {})
    assert calls == ["edge"], "그 행 저장소의 워커를 깨운다(이슈 #1538)"
    rid2 = tracker.merge_req_create(conn, iid, "f2", "초록", repo="claude")
    tracker.merge_req_mark(conn, rid2, "failed", "충돌")
    merge_queue.handle_retry(rid2, {})
    assert calls == ["edge", "claude"]


def test_handle_cancel_accepts_waiting_and_approved(conn):
    """취소는 waiting 뿐 아니라 approved(워커가 아직 안 집은 대기 중)도
    받는다 — /merge 화면이 approved 카드에 취소 버튼을 낸다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    code, _body, loc = merge_queue.handle_cancel(rid, {})
    assert code == 200 and loc == "/merge"
    assert tracker.merge_req(conn, rid)["state"] == "canceled"


def test_handle_cancel_refuses_running(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "running", "처리 중")
    code, body, loc = merge_queue.handle_cancel(rid, {})
    assert code == 200 and loc == ""
    assert "취소" in body
    assert tracker.merge_req(conn, rid)["state"] == "running", \
        "워커가 락을 쥔 running 은 사람이 끼어들 수 없다"


def test_auto_toggle_flips_setting(conn):
    assert tracker.setting_get(conn, "merge.auto", "1") == "1"
    code, _body, loc = merge_queue.handle_auto_toggle({"to": ["0"]})
    assert code == 200 and loc == "/merge"
    assert tracker.setting_get(conn, "merge.auto", "1") == "0"
    code, _body, loc = merge_queue.handle_auto_toggle({"to": ["1"]})
    assert tracker.setting_get(conn, "merge.auto", "1") == "1"


def test_auto_toggle_marks_my_choice_and_refuses_when_the_team_locked_it(conn):
    merge_queue.handle_auto_toggle({"to": ["1"]})
    assert conn.execute("SELECT value FROM setting WHERE key='team.own.merge.auto'").fetchone()[0] == "1"
    conn.execute("INSERT INTO setting(key,value,updated) VALUES('team.srv.cs.merge.auto', ?, 't')",
                 (json.dumps({"value": "0", "mode": "lock", "by": "a", "at": "t", "seq": 1}),))
    conn.commit()
    code, body, loc = merge_queue.handle_auto_toggle({"to": ["1"]})
    assert code == 409 and loc == "" and "팀이 잠갔다" in body
    assert conn.execute("SELECT value FROM setting WHERE key='merge.auto'").fetchone()[0] == "1"     # 내 행은 그대로
    assert merge_queue._strip_queue(conn)[0] is False                                                 # 읽는 쪽은 잠금이 이긴다


def test_render_page_shows_auto_state_and_new_pills(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "running", "게이트 중")
    html = merge_queue.render_page("tok")
    assert "진행 중" in html
    assert "자동" in html, "자동/승인 상태를 화면이 말해야 한다"
    # running 카드는 사람이 끼어들 버튼이 없다 — approve/cancel/retry 폼이
    # 이 요청의 id 로는 안 걸려야 한다.
    assert f'/merge/{rid}/cancel' not in html
    assert f'/merge/{rid}/retry' not in html
    assert f'/merge/{rid}/approve' not in html


def test_render_page_waiting_card_offers_approve_and_cancel_not_run(conn):
    """waiting 카드는 승인·취소만 낸다 — #107 시절의 '머지 실행' 버튼은
    이제 이 화면에 없다(워커가 실행 주체다)."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    html = merge_queue.render_page("tok")
    assert "승인 대기" in html
    assert f'/merge/{rid}/approve' in html
    assert f'/merge/{rid}/cancel' in html
    assert f'/merge/{rid}/run' not in html
    assert "머지 실행" not in html


def test_render_page_approved_card_offers_only_cancel(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "자동 처리 대기")
    html = merge_queue.render_page("tok")
    assert "등록, 자동 차례" in html
    assert f'/merge/{rid}/cancel' in html
    assert f'/merge/{rid}/approve' not in html
    assert f'/merge/{rid}/retry' not in html


def test_render_page_failed_card_offers_only_retry(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌")
    html = merge_queue.render_page("tok")
    assert "실패" in html
    assert f'/merge/{rid}/retry' in html
    assert f'/merge/{rid}/cancel' not in html
    assert f'/merge/{rid}/approve' not in html


def test_render_page_merged_and_canceled_cards_have_no_buttons(conn):
    """종결 상태(merged/canceled)는 버튼이 하나도 없어야 한다 — if/elif
    분기를 읽어야만 알 수 있는 사실이라 독립 리뷰가 직접 렌더로 확인하라고
    지적했다(round 1 Minor). '<div class="btns">' 자체가 안 나오는지까지
    본다 — 빈 btns 문자열이면 그 wrapper 도 안 찍힌다(_req_detail 구현)."""
    iid = tracker.create(conn, "이슈", size="M")
    r_merged = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, r_merged, "merged", "abc123")
    r_canceled = tracker.merge_req_create(conn, iid, "f2", "초록")
    tracker.merge_req_mark(conn, r_canceled, "canceled", "사람이 취소")
    html = merge_queue.render_page("tok")
    for rid in (r_merged, r_canceled):
        assert f'/merge/{rid}/approve' not in html
        assert f'/merge/{rid}/cancel' not in html
        assert f'/merge/{rid}/retry' not in html
        assert f'/merge/{rid}/run' not in html


def test_render_page_subtitle_counts_approved_backlog(conn):
    """subtitle 이 승인 대기·진행 중만 세면 워커에게 넘어가 줄 서 있는
    approved 백로그가 알약을 스크롤해야만 보인다 — 폰 한눈에 안 잡히는
    사각이라 독립 리뷰가 지적했다(round 1 Minor). approved 건수가 subtitle
    문자열에 그대로 나와야 한다."""
    iid = tracker.create(conn, "이슈", size="M")
    for i in range(3):
        rid = tracker.merge_req_create(conn, iid, f"f{i}", "초록")
        tracker.merge_req_mark(conn, rid, "approved", "")
    html = merge_queue.render_page("tok")
    # 머리 부제는 걷었다(이슈 #2413 판단 2) — 백로그 수는 「도는 중 · 차례」 절 머리와 줄 행 「대기 N」이 말한다
    assert "도는 중 0 · 차례 3 · " in html
    assert '<span class="mq-tm num">대기 3</span>' in html


def test_render_page_auto_card_reflects_setting_both_ways(conn):
    """토글 카드 버튼 라벨이 현재 상태의 반대(다음 행동)를 말해야 한다 —
    폰에서 지금이 자동인지 승인인지, 누르면 뭐가 되는지 한눈에 읽혀야 한다."""
    html_on = merge_queue.render_page("tok")
    assert "자동 처리 켜짐" in html_on
    assert ">승인 대기로</button>" in html_on
    assert '/merge/auto' in html_on
    tracker.setting_set(conn, "merge.auto", "0")
    html_off = merge_queue.render_page("tok")
    assert "승인 대기 — 사람이 승인해야" in html_off
    assert ">자동 처리로</button>" in html_off


def test_render_page_auto_card_locked_by_the_team(conn):
    """잠기면(이슈 #20575) 머지 큐 화면의 자동/승인 토글도 꺼지고 설정 링크가 곁에 선다 — 안 잠겼으면 `disabled` 도 링크도 없다."""
    plain = merge_queue.render_page("tok")
    assert "disabled" not in plain.split("mq-status")[1].split("</form>")[0] and 'data-tlock="merge.auto"' not in plain
    conn.execute("INSERT OR REPLACE INTO setting(key,value,updated) VALUES('team.srv.cs.merge.auto', ?, 't')",
                 (json.dumps({"value": "0", "mode": "lock", "by": "a", "at": "t", "seq": 1}),))
    conn.commit()
    html = merge_queue.render_page("tok")
    assert "승인 대기 — 사람이 승인해야" in html                         # 잠근 값이 이긴다
    assert re.search(r'<button type="submit" class="btn ghost sm" disabled[^>]*>자동 처리로</button></form><a class="tlock"', html)
    assert 'href="/settings?at=merge.auto"' in html


def test_render_page_footer_no_longer_claims_human_executes(conn):
    """#107 시절 문구('실행 주체는 사람이다')는 이제 사실이 아니다 — 워커가
    실행하고 사람은 승인·취소·재시도만 한다. 남아 있으면 세션이 오지 않을
    사람 버튼을 기다린다(문서 드리프트 회귀 방지)."""
    html = merge_queue.render_page("tok")
    assert "실행 주체는 사람이다" not in html
    assert "워커가 순서대로" in html


def test_module_docstring_no_longer_claims_human_button_executes():
    assert "실행 주체는 사람 버튼이다" not in (merge_queue.__doc__ or "")
    assert "실행 주체는 워커다" in (merge_queue.__doc__ or "")


# ── approved 취소-집기 경합(이슈 #113 Task 10 독립 리뷰 round 1) ─────────
#
# Task 10 이 approved 를 취소 가능 상태로 열면서 drain() 의 기존
# read-then-write(merge_req_next 로 읽고 조건 없이 merge_req_mark 로
# running 을 찍는다)가 잠들어 있던 경합을 깨웠다: 콘솔 스레드는 워커
# flock 을 안 잡으므로, 워커가 approved 로 읽은 직후·running 으로 찍기
# 전에 그 행이 취소돼도 워커가 그냥 덮어쓰고 머지를 강행할 수 있었다.
# waiting 이 아니라 approved 를 취소 가능하게 연 것 자체가 새로 연 창이다
# — waiting 은 애초에 merge_req_next 후보가 아니었다.

def test_drain_skips_row_canceled_between_read_and_claim(conn, monkeypatch,
                                                          tmp_path, repo):
    """경합을 실제 주입 지점(merge_req_next 가 읽어서 돌려주는 순간과 claim
    사이)에서 재현한다 — claim 함수 자체를 몽키패치하면 그 함수가 아직
    없던 수정 전 코드에서는 애초에 테스트가 못 돈다(AttributeError). 읽기
    직후에 취소를 주입해야 수정 전/후 양쪽에서 같은 그물로 돈다: 수정 전
    코드는 이 취소를 무시하고 무조건 running 으로 덮어써 실제로 머지까지
    강행하고(재현 확인 — 아래 report 참조), 수정 후 코드는 merge_req_claim
    의 조건부 UPDATE(WHERE state='approved')가 rowcount=0 으로 실패해
    건너뛴다. repo 픽스처로 REPO 를 임시 저장소로 돌린다 — 수정 전 코드를
    이 테스트로 확인하는 동안 실제로 git merge 가 발생하므로(막히지 않은
    경합이므로 당연하다), 절대 실 EdgeSquare 체크아웃을 만지면 안 된다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature",
                                   "bin/esq-test 초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    real_next = tracker.merge_req_next
    fired = []

    def _next_then_cancel(c, repo=None):
        row = real_next(c, repo=repo)
        if row is not None and row["id"] == rid and not fired:
            fired.append(1)
            # merge_req_next 가 이 행을 approved 로 읽어 돌려준 바로 그
            # 찰나 — 콘솔의 취소 POST 가 여기서 끼어드는 것과 동일하다.
            tracker.merge_req_mark(conn, rid, "canceled", "사람이 취소")
        return row

    monkeypatch.setattr(tracker, "merge_req_next", _next_then_cancel)
    result = merge_worker.drain(repo="edge")
    assert tracker.merge_req(conn, rid)["state"] == "canceled",         "경합 창에서 취소된 행을 워커가 덮어쓰면 안 된다"
    assert result["merged"] == 0,         "취소된 행이 머지로 집계되면 안 된다 — 강행 머지의 증거"
    assert result["raced"] == 1


def test_drain_raced_row_does_not_spin_and_lets_next_row_through(
        conn, monkeypatch, tmp_path, repo):
    """경합으로 건너뛴 행이 같은 패스에서 다시 집히면 안 되고(무한 루프
    방지 — held 집합과 같은 성질), 뒤에 있는 정상 approved 행은 그대로
    처리돼야 한다(경합 방지가 큐 전체를 세우면 안 된다)."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    r1 = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, r1, "approved", "")
    real_claim = tracker.merge_req_claim
    calls = []

    def _claim_race_once(c, rid, detail="처리 중"):
        calls.append(rid)
        if rid == r1 and calls.count(r1) == 1:
            tracker.merge_req_mark(conn, r1, "canceled", "사람이 취소")
        return real_claim(c, rid, detail)

    monkeypatch.setattr(tracker, "merge_req_claim", _claim_race_once)
    result = merge_worker.drain(limit=50, repo="edge")
    assert calls.count(r1) == 1,         "건너뛴 행은 같은 drain 패스 안에서 다시 claim 을 시도하면 안 된다"
    assert result["raced"] == 1
    assert tracker.merge_req(conn, r1)["state"] == "canceled"


# ── 최종 전체 브랜치 리뷰 반영 (이슈 #113) ──────────────────────────────

def test_drain_survives_unexpected_process_exception_and_continues(
        conn, monkeypatch, tmp_path):
    """C1 재현 — `process` 가 예상 못 한 예외를 내면(게이트의 `bin/esq-test`
    가 없는 옛 base 브랜치에서 `FileNotFoundError`, 권한·fork 실패 등) 그
    예외가 `drain` 을 traceback 으로 죽인다. 그 행은 `running` 으로 남아
    30분 뒤 reaper 가 `approved` 로 되돌리고, id 가 가장 낮아 다음 tick 이
    또 먼저 집어 또 죽는다 — **영구 head-of-line 봉쇄**다. 알림도 없다
    (`spawn_worker` 가 stdout/stderr 를 DEVNULL 로 버린다).

    고친 뒤 계약: 그 행은 `failed` 로 찍히고, 사람에게 알리고, 큐는 다음
    항목으로 계속한다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    r1 = tracker.merge_req_create(conn, iid, "b1", "초록")
    r2 = tracker.merge_req_create(conn, iid, "b2", "초록")
    tracker.merge_req_mark(conn, r1, "approved", "")
    tracker.merge_req_mark(conn, r2, "approved", "")
    seen = []

    def _boom_then_ok(rid, **_kw):
        seen.append(rid)
        if rid == r1:
            raise FileNotFoundError(2, "No such file or directory",
                                    "bin/esq-test")
        tracker.merge_req_mark(tracker.connect(), rid, "merged", "abc1234")
        return True, "머지 완료", "ok"

    monkeypatch.setattr(merge_worker, "process", _boom_then_ok)
    notes = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, msg, **_kw: notes.append((title, msg)))
    result = merge_worker.drain(repo="edge")
    assert seen == [r1, r2], "예외 난 행 뒤의 항목도 처리돼야 한다"
    assert tracker.merge_req(conn, r1)["state"] == "failed", \
        "예외 난 행은 running 으로 방치되면 안 된다 — reaper 가 되살려 영구 봉쇄한다"
    assert tracker.merge_req(conn, r2)["state"] == "merged"
    assert result["failed"] == 1 and result["merged"] == 1
    assert notes and "FileNotFoundError" in notes[0][1], \
        "사람이 큐가 죽은 걸 알 길이 알림뿐이다(워커 출력은 DEVNULL)"
    assert result["stopped"] is False, \
        "예상 못 한 예외는 게이트 red 가 아니다 — 지속 정지로 큐를 세우지 않는다"


def _slow_hook(repo, name, seconds=6):
    """진짜 느린 git 훅을 깐다 — 타임아웃 kill 을 **재현**하기 위한 것이다.

    스텁으로 rc=124 만 흉내내면 git 이 디스크에 남기는 상태를 짓지 못한다.
    실제로 훅 도중 SIGKILL 을 당해야 `MERGE_HEAD`·HEAD 부모가 진짜 모양이
    된다 — 옛 테스트가 통과하면서 코드는 틀려 있던 이유가 그것이다."""
    hp = repo / ".git" / "hooks" / name
    hp.write_text(f"#!/bin/sh\nsleep {seconds}\nexit 0\n")
    hp.chmod(0o755)
    return hp


def test_process_merge_timeout_during_post_merge_hook_is_recorded_as_merged(
        conn, repo, monkeypatch):
    """C5 재현 — 그리고 **최종 리뷰 Fix A** 가 고친 그 재현.

    `git merge` 는 커밋을 쓴 뒤 post-merge 훅을 돌린다. 타임아웃이 훅 도중에
    git 을 죽이면 머지 커밋은 이미 develop 에 있는데 행은 `failed` 다. 사람이
    재시도하면 게이트 20분을 다시 돌고 `--no-ff` 를 또 걸어 **빈 머지 커밋이
    하나 더** 얹힌다.

    **픽스처가 진짜여야 한다**: 옛 판은 `_git` 을 대역으로 갈아 머지를 정상
    완료시킨 뒤 rc=124 를 돌려줬는데, 그러면 `MERGE_HEAD` 가 이미 지워진
    상태라 `MERGE_HEAD` 를 보던 옛 코드도 통과했다 — 틀린 코드를 통과시키는
    픽스처는 이 결함의 그물이 아니다. 2026-08-21 /tmp 실측(git 2.51.0):
    **git 은 `MERGE_HEAD` 를 post-merge 훅이 끝난 뒤에야 지운다** — 즉 이
    상황에서 `MERGE_HEAD` 는 남아 있고 머지는 성사돼 있다. 그래서 여기선
    진짜 `sleep` 훅 + 진짜 짧은 타임아웃으로 그 상태를 짓는다."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    monkeypatch.setattr(merge_worker, "GIT_TIMEOUT_SEC", 6)      # 2초면 바쁜 기계에서 커밋을 쓰기도 전에 끊긴다
    _slow_hook(repo, "post-merge", 20)
    repairs = []
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda row, verdict, detail: repairs.append(verdict))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", f"성사된 머지를 실패로 적으면 안 된다: {summary}"
    assert tracker.merge_req(conn, rid)["state"] == "merged"
    parents = _sh(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()
    assert len(parents) == 3, "머지 커밋은 이미 남아 있다"
    assert repairs == [], "성사된 머지에 수리 세션을 띄우면 안 된다"
    # 여기서 안 걷으면 **다음 항목이 큐를 막는다**(실측: 다음 git merge 가
    # `fatal: You have not concluded your merge (MERGE_HEAD exists).` rc=128).
    assert not (repo / ".git" / "MERGE_HEAD").exists(), \
        "성사로 접었으면 MERGE_HEAD 를 걷어야 큐가 다음 항목으로 간다"


def test_process_merge_timeout_during_commit_msg_hook_stays_failed(
        conn, repo, monkeypatch):
    """반대 상태의 **진짜 재현** — 커밋 *전* 훅에서 죽으면 성사가 아니다.

    머지 커밋은 산 폴더 밖에서 만들고 문구 훅도 거기서 돈다(이슈 #20748). commit-msg 훅 도중 kill 은 `MERGE_HEAD` 를 남기지
    않고 HEAD 도 머지 커밋이 아니다. 한쪽만 검증하면 "항상 merged 로 접는"
    정반대 회귀를 못 잡는다."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    monkeypatch.setattr(merge_worker, "GIT_TIMEOUT_SEC", 2)
    _slow_hook(repo, "commit-msg")
    repairs = []
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda row, verdict, detail: repairs.append(verdict))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok and verdict == "conflict", f"미성사인데 merged 로 접었다: {summary}"
    assert tracker.merge_req(conn, rid)["state"] == "failed"
    # `repo` 픽스처의 develop 끝은 **루트 커밋**이라 부모가 0개다(즉 이
    # 출력은 sha 한 토큰). 머지가 성사됐다면 sha + 부모 2 = 3 토큰이 된다.
    parents = _sh(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()
    assert len(parents) < 3, f"머지 커밋이 생기면 안 된다(토큰 {len(parents)}개)"
    assert _sh(repo, "log", "-1", "--pretty=%s") == "base", \
        "develop 의 끝이 그대로여야 한다"
    assert repairs == ["conflict"], "형제 갈래와 같게 수리 세션까지 가야 한다"


def test_next_item_is_not_wedged_after_a_timed_out_but_landed_merge(
        conn, repo, monkeypatch):
    """**wedge 회귀 그물**(최종 리뷰 Fix A).

    타임아웃 뒤 성사로 접기만 하고 `MERGE_HEAD` 를 안 걷으면 큐가 통째로
    선다 — 실측: 다음 `git merge` 가 `fatal: You have not concluded your
    merge (MERGE_HEAD exists).` rc=128 로 떨어진다. 오늘 미성사 갈래가 안
    막히는 건 거기 `--abort` 가 우연히 치워 주기 때문일 뿐이라, 성사 갈래는
    제 손으로 치워야 한다."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda row, verdict, detail: None)
    # 두 번째 항목이 될 브랜치를 미리 만든다.
    _sh(repo, "checkout", "-b", "feature2", "develop")
    (repo / "b2.txt").write_text("feature2\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "feature2 work")
    _sh(repo, "checkout", "develop")

    iid = tracker.create(conn, "이슈", size="M")
    r1 = tracker.merge_req_create(conn, iid, "feature", "초록")
    r2 = tracker.merge_req_create(conn, iid, "feature2", "초록")
    tracker.merge_req_mark(conn, r1, "approved", "")
    tracker.merge_req_mark(conn, r2, "approved", "")

    hook = _slow_hook(repo, "post-merge")
    monkeypatch.setattr(merge_worker, "GIT_TIMEOUT_SEC", 2)
    ok1, s1, v1 = merge_worker.process(r1)
    assert v1 == "ok", s1

    # 훅이 끝난 뒤(=슬롯 재기동 완료) 다음 항목을 민다.
    hook.unlink()
    monkeypatch.setattr(merge_worker, "GIT_TIMEOUT_SEC", 60)
    ok2, s2, v2 = merge_worker.process(r2)
    assert v2 == "ok", f"앞 항목의 타임아웃이 큐를 막으면 안 된다: {s2}"
    assert tracker.merge_req(conn, r2)["state"] == "merged"
    assert "feature2" in _sh(repo, "log", "-1", "--pretty=%s")


def test_process_merge_timeout_without_commit_stays_failed_and_repairs(
        conn, repo, monkeypatch):
    """반대 상태 — 타임아웃인데 머지가 **안 남았으면** 실패 그대로다.
    한쪽만 검증하면 '항상 merged 로 접는' 정반대 회귀를 못 잡는다."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    real_git = merge_worker._git

    def _git_timeout_before_merge(*args, **kw):
        if args[1:3] == ("merge", "--ff-only"):
            return 124, "", "git merge 가 60초 안에 안 끝났다(timeout)"
        return real_git(*args, **kw)

    monkeypatch.setattr(merge_worker, "_git", _git_timeout_before_merge)
    repairs = []
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda row, verdict, detail: repairs.append(verdict))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok and verdict == "conflict"
    assert tracker.merge_req(conn, rid)["state"] == "failed"
    assert repairs == ["conflict"], \
        "형제 갈래(rc != 0)와 같게 수리 세션까지 가야 한다"
    assert any("머지 실패" in l["text"] for l in tracker.logs(conn, iid)), \
        "형제 갈래와 같게 이슈 로그도 남아야 한다"


def test_gate_red_halt_persists_until_human_clears(conn, monkeypatch, tmp_path):
    """C3 — `drain` 의 `break` 만으로는 정지가 5분짜리 일시정지다(timer 5분 ·
    등록마다 spawn_worker · 승인/재시도마다 spawn_worker 셋이 큐를 다시
    깨운다). 사용자 결정(축 4)의 뜻은 "사람이 볼 때까지 멈춘다" 이므로
    정지는 프로세스보다 오래 가는 곳(setting KV)에 남아야 한다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    # 뒤 항목은 **다른 이슈**다 — 같은 이슈의 행은 정지 중에도 집힌다(이슈 #1527, test_merge_halt_autorelease)
    other = tracker.create(conn, "다른 이슈", size="M")
    r1 = tracker.merge_req_create(conn, iid, "b1", "초록")
    r2 = tracker.merge_req_create(conn, other, "b2", "초록")
    tracker.merge_req_mark(conn, r1, "approved", "")
    tracker.merge_req_mark(conn, r2, "approved", "")
    seen = []

    def fake_process(rid, **_kw):
        # **정지는 이제 `process` 가 건다**(최종 리뷰 Fix B) — verdict 를
        # 만드는 곳에 불변식을 뒀다. 그래야 `drain` 을 안 거치는 수동 경로
        # (`POST /merge/<id>/run`)도 같이 지켜진다. 이 대역은 그 계약을
        # 흉내낸다. "진짜 process 가 정말 거는가" 는 아래
        # `test_manual_run_route_also_halts_the_queue_on_gate_red` 와
        # `test_gate_red_through_drain_sets_halt_once_with_the_reason` 가
        # 실 구현으로 잡는다. 이 테스트가 보는 것은 그 다음 축이다 —
        # **걸린 정지가 재진입(timer·등록·승인)을 견디는가**.
        seen.append(rid)
        c = tracker.connect()
        try:
            merge_worker._set_halt(c, tracker.merge_req(c, rid),
                                   "게이트 종료코드 1")
        finally:
            c.close()
        return False, "게이트 종료코드 1", "gate_red"

    monkeypatch.setattr(merge_worker, "process", fake_process)
    first = merge_worker.drain(repo="edge")
    assert first["stopped"] is True and seen == [r1]
    halted = tracker.setting_get(conn, merge_worker.HALT_KEY, "")
    assert halted, "게이트 red 는 정지 플래그를 남겨야 한다"
    assert "b1" in halted and "게이트 red" in halted, \
        "무엇이 세웠는지 적혀야 사람이 무엇을 푸는지 안다"

    # 두 번째 drain — timer/등록/승인이 부르는 바로 그 재진입이다.
    second = merge_worker.drain(repo="edge")
    assert seen == [r1], "정지 중엔 다음 항목을 집으면 안 된다"
    assert second["stopped"] is True and "정지" in second["skipped"]
    assert tracker.merge_req(conn, r2)["state"] == "approved"

    # 사람이 화면에서 풀면 다시 돈다.
    merge_queue.handle_resume({})
    merge_worker.drain(repo="edge")
    assert seen == [r1, r2], "해제하면 큐가 다시 돌아야 한다"


def test_manual_run_route_also_halts_the_queue_on_gate_red(
        conn, repo, monkeypatch):
    """**최종 리뷰 Fix B** — 세 번째 거짓말이 살던 자리.

    `_set_halt` 는 `drain` 에만 있었는데 `gate_red` verdict 는 `process` 가
    만든다. `POST /merge/<id>/run`(수동 API 경로로 일부러 남겨 둔 진입점)은
    `drain` 을 안 거치고 `process` 로 곧장 간다. 그 경로에서 수리 세션은
    "이 실패로 머지 큐 전체가 정지했다 · `/merge` 에서 '정지 해제' 를
    눌러라" 라는 프롬프트를 받는데, `merge.halted` 는 비어 있어 배너도
    그 버튼도 렌더되지 않는다 — **사람을 없는 버튼으로 보낸다.**

    그래서 정지를 verdict 가 만들어지는 곳으로 옮겼고, `launch_repair`
    보다 **먼저** 걸어 프롬프트의 그 문장이 발사 시점에 참이게 했다."""
    monkeypatch.setattr(merge_worker, "base_is_merged",
                        lambda repo_path, base, branch: False)
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (False, "게이트 종료코드 1"))
    seen = []

    def fake_repair(row, verdict, detail):
        # 발사 시점의 정지 상태를 그대로 붙잡는다 — 순서가 뒤집히면 프롬프트가
        # 거짓말을 한 채 뜬다.
        c = tracker.connect()
        try:
            seen.append((tracker.setting_get(c, merge_worker.HALT_KEY, ""),
                         merge_worker.repair_prompt(row, verdict, detail)))
        finally:
            c.close()

    monkeypatch.setattr(merge_worker, "launch_repair", fake_repair)
    defaults.put(conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")

    # `handle_run` 이 부르는 바로 그 경로다(락까지 같이).
    ok, detail = merge_queue.run(rid)
    assert not ok, detail

    halted = tracker.setting_get(conn, merge_worker.HALT_KEY, "")
    assert halted, "수동 경로도 정지를 걸어야 한다 — 프롬프트가 그렇게 말한다"
    assert "feature" in halted and "게이트 red" in halted, \
        "무엇이 세웠는지 적혀야 사람이 무엇을 푸는지 안다"

    at_launch, prompt = seen[0]
    assert at_launch, \
        "수리 세션이 뜨는 시점에 이미 정지가 걸려 있어야 프롬프트가 참이다"
    assert "정지 해제" in prompt, "픽스처 전제 — 프롬프트는 그 버튼을 지목한다"
    # 프롬프트가 지목한 그 화면이 실제로 그 버튼을 낸다.
    assert "정지 해제" in merge_queue.render_page("tok")


def test_gate_red_through_drain_sets_halt_once_with_the_reason(
        conn, repo, monkeypatch, tmp_path):
    """자동 경로(drain)도 정지를 잃지 않고, **두 번 쓰지도 않는다**.

    정지를 `process` 로 옮기면서 `drain` 의 호출을 지웠다 — 둘 다 걸면
    사유 줄의 시각만 덮어써 "무엇이 세웠나" 가 두 번 적힌다. 여기선 실
    `process` 를 태워 정지가 정확히 한 번, 사유를 담고 걸리는지 본다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    monkeypatch.setattr(merge_worker, "base_is_merged",
                        lambda repo_path, base, branch: False)
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (False, "게이트 종료코드 1"))
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda row, verdict, detail: None)
    real_set = tracker.setting_set
    writes = []

    def counting_set(c, key, value):
        if key == merge_worker.HALT_KEY:
            writes.append(value)
        return real_set(c, key, value)

    monkeypatch.setattr(tracker, "setting_set", counting_set)
    defaults.put(conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    out = merge_worker.drain(repo="edge")
    assert out["stopped"] is True and out["failed"] == 1
    assert len(writes) == 1, f"정지는 한 번만 적혀야 한다: {writes}"
    assert "feature" in writes[0] and "게이트 종료코드 1" in writes[0]
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, "") == writes[0], \
        "drain 이 process 가 적은 사유를 덮어쓰면 안 된다"


def test_render_page_shouts_when_halted_and_offers_resume(conn):
    """잊힌 정지 = 아무 일도 안 하는 큐. 화면이 크게 말하지 않으면 아무도
    모른다(C3 ruling 의 '틀리면' 조항)."""
    tracker.setting_set(conn, merge_worker.HALT_KEY,
                        "2026-08-21T00:00:00 · #9 feature 게이트 red — 종료코드 1")
    html = merge_queue.render_page("tok")
    assert "정지" in html and "feature" in html
    assert '/merge/resume' in html, "해제 버튼이 있어야 한다"
    assert "alert" in html, "실패 상자로 띄워야 배너로 읽힌다"
    assert 'class="mq-item mq-lane halt" id="lane-edge"' in html, \
        "맨 위 줄 행이 「정지」로 선다(이슈 #2413 — 옛 부제 「⛔ … 정지됨」 자리)"
    tracker.setting_set(conn, merge_worker.HALT_KEY, "")
    clean = merge_queue.render_page("tok")
    assert '/merge/resume' not in clean, \
        "정지가 아닐 땐 해제 버튼이 없어야 한다(양 상태)"


def test_halted_page_does_not_contradict_its_own_banner(conn):
    """정지 중엔 화면의 **어느 구석도** "순서대로 민다" 고 말하면 안 된다.

    배너는 "아무것도 안 밀고 있다" 라고 크게 말하는데, 바로 아래 모드 카드가
    "등록되면 큐가 순서대로 민다", 하단 도움말이 "워커가 순서대로 머지까지
    한다", 승인 버튼이 "승인하면 워커가 순서대로 민다" 라고 하면 화면이
    두 말을 한다 — 사람은 배너보다 **버튼 옆 문구**를 믿는다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "feature", "초록")  # waiting = 승인 버튼
    tracker.setting_set(conn, "merge.auto", "1")

    tracker.setting_set(conn, merge_worker.HALT_KEY, "")
    normal = merge_queue.render_page("tok")
    # 픽스처 전제 — 평상시엔 세 문구가 다 있어야 대조가 의미 있다.
    assert "순서대로 민다" in normal   # 모드 카드 · 승인 확인
    assert "머지까지 한다" in normal   # 하단 도움말

    tracker.setting_set(conn, merge_worker.HALT_KEY,
                        "2026-08-21T00:00:00 · #9 feature 게이트 red — 종료코드 1")
    halted = merge_queue.render_page("tok")
    assert "순서대로 민다" not in halted, \
        "정지 중에 '민다' 고 말하는 자리가 남아 있다(모드 카드 · 승인 확인)"
    assert "머지까지 한다" not in halted, \
        "하단 도움말의 현재형 단언이 배너를 반박한다"
    assert "멈춰 있다" in halted, "도움말이 정지 사실을 말해야 한다"
    assert "정지" in halted
    tracker.setting_set(conn, merge_worker.HALT_KEY, "")


def test_resume_route_clears_halt_through_console(conn, monkeypatch):
    """새 POST 액션 3점 세트 — 라우팅 등재를 빠뜨리면 조용히 404 다."""
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    tracker.setting_set(conn, merge_worker.HALT_KEY, "정지 사유")
    with LiveConsole() as c:
        code, loc, _body = c.post("/merge/resume", {}, token="tok")
    assert code == 302 and loc == "/merge"
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, "") == ""


def test_register_tells_session_the_queue_is_halted(conn, monkeypatch):
    """등록 응답이 "곧 처리한다" 라고 말하면 세션은 손을 떼고 기다린다 —
    정지 중엔 그 문구가 거짓말이다(#107 이 고치려던 벽의 재발)."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.setting_set(conn, merge_worker.HALT_KEY,
                        "2026-08-21T00:00:00 · #8 other 게이트 red — 종료코드 1")
    code, text = merge_queue.handle_request_api(iid, "feature", "초록")
    assert code == 200
    assert "정지" in text and "곧 처리한다" not in text


def test_hold_notifies_once_then_stays_silent_until_reason_changes(
        conn, repo, monkeypatch, tmp_path):
    """C4 재현 — 보류된 행은 `approved` 로 남아 5분마다 다시 뽑힌다. 매번
    알리면 하루 288건이다(겹침의 단골이 상시 수정 상태인 `dev-menus.json`
    이라 가정이 아니다). 사유가 그대로면 침묵, 바뀌면 다시 알린다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    notes = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, msg, **_kw: notes.append(msg))
    # feature 가 c.txt 도 건드리게 해 둔다 — 나중에 "사유가 바뀌는" 상태를
    # 만들 재료다(머지 대상 경로가 둘이어야 겹침 목록이 달라진다).
    _sh(repo, "checkout", "feature")
    (repo / "c.txt").write_text("feature 의 c\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "feature c")
    _sh(repo, "checkout", "develop")

    (repo / "b.txt").write_text("편집 중\n")          # 머지 대상과 겹친다
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")

    merge_worker.drain(repo="edge")
    assert len(notes) == 1, "처음 보류는 알린다"
    assert tracker.merge_req(conn, rid)["state"] == "approved"
    merge_worker.drain(repo="edge")
    merge_worker.drain(repo="edge")
    assert len(notes) == 1, \
        "같은 사유의 반복 보류는 침묵해야 한다 — 5분마다 폰이 울리면 안 된다"

    (repo / "c.txt").write_text("이것도 편집 중\n")   # 겹치는 경로가 늘어난다
    merge_worker.drain(repo="edge")
    assert len(notes) == 2, "사유가 바뀌면 다시 알린다 — 입을 막는 게 목적이 아니다"
    assert "c.txt" in notes[1]


def test_cancel_is_conditional_and_does_not_lie_when_worker_took_it(conn):
    """C7 — 자동 모드에서 취소는 사람이 가진 유일한 브레이크다. 읽고 나서
    무조건 쓰면, 그 사이 워커가 집은 행에도 '취소' 를 덮어써 이슈 로그엔
    '큐에서 내림' 이 남고 머지는 그대로 된다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    real_req = tracker.merge_req

    def _worker_claims_between_read_and_write(c, r):
        row = real_req(c, r)
        # 읽기와 쓰기 사이에 워커가 집는다(별도 커넥션 — 진짜 경합 재현)
        tracker.merge_req_claim(tracker.connect(), r, "처리 중")
        return row

    import unittest.mock as _mock
    with _mock.patch.object(tracker, "merge_req",
                            _worker_claims_between_read_and_write):
        code, body, loc = merge_queue.handle_cancel(rid, {})
    assert loc == "", "취소가 안 됐으면 성공 리디렉션을 내면 안 된다"
    assert "취소하지 못했다" in body
    assert tracker.merge_req(conn, rid)["state"] == "running", \
        "워커가 집은 행을 취소가 덮으면 안 된다"
    texts = [l["text"] for l in tracker.logs(conn, iid)]
    assert not any("머지 취소" in t for t in texts), \
        "안 된 취소를 됐다고 적는 것이 이 결함의 본체였다"


def test_cancel_still_works_in_the_normal_case(conn):
    """양 상태 — 조건부로 바꾼 뒤에도 평범한 취소는 그대로 된다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    code, _body, loc = merge_queue.handle_cancel(rid, {})
    assert code == 200 and loc == "/merge"
    assert tracker.merge_req(conn, rid)["state"] == "canceled"
    assert any("머지 취소" in l["text"] for l in tracker.logs(conn, iid))


def test_run_gate_green_does_not_move_live_worktree_head(repo, tmp_path, monkeypatch,
                                                        capsys):
    """옛 C8 경고의 자리(이슈 #1137) — 예전 그린 경로는 update-ref 로 브랜치를 밀어 그
    브랜치를 연 워크트리의 HEAD 를 앞으로 옮겼고(거기 `git status` 에 머지가 가져온 파일이
    삭제로 떴다) 그래서 경고를 냈다. 이제 브랜치 ref 를 안 건드리므로 HEAD 도 경고도 없다."""
    live = tmp_path / "live-wt"
    _sh(repo, "worktree", "add", str(live), "feature")
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")
    head0 = _sh(live, "rev-parse", "HEAD")
    real_run = merge_worker.subprocess.run

    def fake_run(argv, **kw):
        if argv and argv[0] == "bin/esq-test":
            class _P:
                returncode = 0
                stdout = ("test task : 실행됨\njsTest task : 실행됨\n"
                          "warInitBuild : 실행됨\n")
                stderr = ""
            return _P()
        return real_run(argv, **kw)

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    ok, _summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok and gated
    assert _sh(live, "rev-parse", "HEAD") == head0
    assert _sh(live, "status", "--porcelain") == ""
    assert "라이브 워크트리" not in capsys.readouterr().err


def test_root_conftest_fails_closed_on_repo_and_lock_path():
    """C6 — 저장소 경로·`LOCK_PATH` 를 안 막은 테스트가 진짜 develop 에 머지를
    걸고 진짜 `bin/esq-test` 를 돌리는 길을 루트에서 끊는다. 이 테스트는
    개별 monkeypatch 를 하나도 안 하므로, 루트 픽스처가 없으면 여기서
    라이브 값이 그대로 보인다.

    **등록된 저장소를 전부 센다**(이슈 #170) — `merge_worker.REPO` 하나를
    보던 자리다. 한 키만 확인하면 다음에 늘어나는 저장소가 그대로 뚫리고,
    지금 목록의 `claude` 는 **이 저장소 자신**이라 안 막히면 테스트가 자기
    체크아웃에 머지를 건다."""
    # 격리 전 선언 그대로 — 가짜 행(`helpers.FAKE_MERGE_REPOS`). 머지 행은 등록 표에서만 오고 테스트의 등록
    # 표는 빈 임시 DB 라 이 둘만 선다(P2 #1155 Task 11 — 플러그인 행 퇴역).
    live = {key: row["path"] for key, row in helpers.FAKE_MERGE_REPOS.items()}
    live["claude"] = config.CLAUDE_HOME_PATH            # 이 저장소 자신 — 막혀야 하는 진짜 자리
    assert config.MERGE_REPOS, "등록 행이 0 이면 아래 그물이 아무것도 안 잰다(가짜 행이 안 섰다)"
    assert set(config.MERGE_REPOS) <= set(live), \
        "저장소가 늘었는데 이 그물이 안 따라왔다 — 새 키의 라이브 경로를 더해라"
    for key, live_path in live.items():
        if key not in config.MERGE_REPOS:
            continue
        path = config.merge_repo(key)["path"]
        assert path != live_path, f"{key} 가 라이브 경로를 그대로 본다"
        assert not os.path.exists(path), \
            "없는 경로여야 안 막은 테스트가 조용히 뭔가 하지 않고 시끄럽게 깨진다"
    assert merge_worker.LOCK_PATH != \
        os.path.expanduser("~/.watchdog/merge-worker.lock")
    # 저장소마다 락·배포 락의 자리(이슈 #1538)도 라이브 밖이다
    assert merge_worker.LOCK_DIR != os.path.expanduser("~/.watchdog")
    assert not merge_worker.lock_path("edge").startswith(os.path.expanduser("~/.watchdog") + os.sep)
    assert not merge_worker.deploy_lock_path().startswith(os.path.expanduser("~/.watchdog") + os.sep)


def test_gate_red_prompt_does_not_promise_requeue_restarts_the_queue(conn):
    """정지가 지속되면서 프롬프트의 '재등록이 큐를 다시 돌게 만든다' 가
    거짓이 됐다 — 세션이 재등록하고 손을 떼면 아무도 해제하지 않는다.
    (C3 수정이 만든 새 불일치를 같은 판에서 닫는다.)"""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    prompt = merge_worker.repair_prompt(row, "gate_red", "게이트 종료코드 1")
    assert "재등록이 큐를 다시 돌게" not in prompt
    assert "정지 해제" in prompt and "/merge" in prompt


# ── precheck 사유의 종류 — 재시도로 풀리나(held) 아니면 끝인가(failed) ────
#
# 이슈 #165 사각 1. precheck 의 모든 사유를 held 로 돌리던 옛 계약은 "사람이
# 정리하면 풀린다"를 전제한다. **브랜치 부재는 그 전제 밖이다** — 등록한 이슈가
# 이미 닫혔으면 아무도 안 풀어 approved 로 영구 잔류하고, 증상이 조용해서
# (봉쇄 없음·같은 사유 알림 억제) 눈에 안 띈다. 실사례가 큐 23 이고 3일 걸렸다.

def test_precheck_missing_branch_is_terminal(conn, repo):
    """브랜치가 없으면 종결 실패다 — 다시 집어봐야 같은 답이다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "no-such-branch", "초록")
    reason, terminal = merge_worker.precheck(tracker.merge_req(conn, rid))
    assert reason is not None and "브랜치가 없다" in reason
    assert terminal is True, "브랜치 부재를 held 로 두면 5분마다 영구 재시도한다"


def test_precheck_overlap_is_not_terminal(conn, repo):
    """양 상태의 반대쪽 — 미커밋 겹침은 사람이 정리하면 풀리므로 held 다.
    한쪽만 두면 '전부 failed' 라는 정반대 회귀를 못 잡는다(공리 1)."""
    (repo / "b.txt").write_text("내가 편집 중\n")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    reason, terminal = merge_worker.precheck(tracker.merge_req(conn, rid))
    assert reason is not None and "b.txt" in reason
    assert terminal is False, "겹침까지 failed 로 내리면 상시 수정 파일이 큐를 죽인다"


def test_precheck_wrong_head_is_not_terminal(conn, repo):
    """HEAD 가 base 밖인 것도 사람이 옮기면 풀린다 — held 유지."""
    _sh(repo, "checkout", "feature")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature2", "초록")
    _sh(repo, "branch", "feature2")
    reason, terminal = merge_worker.precheck(tracker.merge_req(conn, rid))
    assert reason is not None and "develop" in reason
    assert terminal is False


def test_precheck_pass_returns_no_reason(conn, repo):
    """통과는 (None, False) — 튜플 계약이라 호출부가 `if reason:` 으로
    갈라도 안전하다(튜플 자체는 항상 truthy 라 옛 호출부는 즉시 깨진다)."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    assert merge_worker.precheck(tracker.merge_req(conn, rid)) == (None, False)


def test_process_marks_failed_on_missing_branch(conn, repo):
    """종결 실패는 큐에서 내려간다 — approved 로 되돌리지 않는다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "no-such-branch", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok and verdict == "failed"
    assert "브랜치가 없다" in summary
    assert tracker.merge_req(conn, rid)["state"] == "failed", \
        "approved 로 남으면 5분마다 다시 집어 영구 잔류한다"


def test_process_terminal_failure_does_not_launch_repair(conn, repo,
                                                         monkeypatch):
    """수리 세션을 안 띄운다 — 브랜치가 없으면 워크트리에서 고칠 대상이
    없다. 충돌·게이트 red 와 갈리는 지점이다."""
    launched = []
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda *a, **kw: launched.append(a))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "no-such-branch", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    merge_worker.process(rid)
    assert launched == [], "고칠 브랜치가 없는데 세션을 띄우면 낭비다"


def test_process_terminal_failure_notifies_once(conn, repo, monkeypatch):
    """사람이 알아야 큐에서 사라진 이유를 안다 — held 의 중복 억제와 달리
    한 번 나고 끝이라 억제할 반복이 없다."""
    sent = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, msg, **_kw: sent.append(title))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "no-such-branch", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    merge_worker.process(rid)
    assert len(sent) == 1 and "보류" not in sent[0], \
        "종결 실패를 '보류'로 알리면 사람이 기다리면 풀리는 줄 안다"


def test_process_terminal_failure_logs_to_issue(conn, repo, monkeypatch):
    """이슈 로그에도 남는다 — 큐 화면만 보는 게 아니라 이슈에서도 추적된다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "no-such-branch", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    merge_worker.process(rid)
    assert any("브랜치가 없다" in e["text"] for e in tracker.logs(conn, iid))


def test_process_overlap_still_holds_as_approved(conn, repo):
    """반대쪽 — 겹침은 종전대로 approved 로 되돌아가 다음 tick 을 기다린다."""
    (repo / "b.txt").write_text("내가 편집 중\n")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok and verdict == "held"
    assert tracker.merge_req(conn, rid)["state"] == "approved"


def test_drain_continues_past_terminal_precheck_failure(conn, repo,
                                                        monkeypatch, tmp_path):
    """종결 실패는 큐를 세우지 않는다 — gate_red 와 갈리는 지점이다.
    그리고 held 와 달리 다음 패스에서 다시 집히지 않는다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    iid = tracker.create(conn, "이슈", size="M")
    ghost = tracker.merge_req_create(conn, iid, "no-such-branch", "초록")
    good = tracker.merge_req_create(conn, iid, "feature", "초록")
    for r in (ghost, good):
        tracker.merge_req_mark(conn, r, "approved", "")
    result = merge_worker.drain(repo="edge")
    assert result["stopped"] is False, "종결 실패로 큐를 세우면 안 된다"
    assert tracker.merge_req(conn, ghost)["state"] == "failed"
    assert tracker.merge_req(conn, good)["state"] == "merged", \
        "앞 항목의 종결 실패가 뒤 항목을 막으면 안 된다"


def test_precheck_branch_check_timeout_is_not_terminal(conn, repo, monkeypatch):
    """독립 리뷰 I2 — `rev-parse` 의 rc 를 뭉개면 일시적 실패가 영구 failed 로
    떨어진다. `_git` 타임아웃은 124 이고(`GIT_TIMEOUT_SEC`), 그건 다시 집으면
    달라질 수 있는 것이다."""
    real = merge_worker._git

    def fake_git(*args, **kw):
        if args[1:3] == ("rev-parse", "--verify"):
            return 124, "", "timeout"
        return real(*args, **kw)

    monkeypatch.setattr(merge_worker, "_git", fake_git)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    reason, terminal = merge_worker.precheck(tracker.merge_req(conn, rid))
    assert reason is not None and "rc=124" in reason
    assert terminal is False, "타임아웃을 종결로 내리면 회복 기회를 뺏는다"
    assert "이미 삭제됐는지" not in reason, \
        "안 지워진 브랜치에 '삭제됐는지 확인해라' 는 거짓 진단이다"


def test_precheck_branch_check_fatal_is_not_terminal(conn, repo, monkeypatch):
    """같은 이유로 128(그 밖의 fatal)도 held 다 — 진짜 부재만 1 이다."""
    real = merge_worker._git

    def fake_git(*args, **kw):
        if args[1:3] == ("rev-parse", "--verify"):
            return 128, "", "fatal: 어쩌고"
        return real(*args, **kw)

    monkeypatch.setattr(merge_worker, "_git", fake_git)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    reason, terminal = merge_worker.precheck(tracker.merge_req(conn, rid))
    assert reason is not None and "rc=128" in reason and terminal is False


def test_precheck_dirty_read_failure_is_not_terminal(conn, repo, monkeypatch):
    """독립 리뷰 Minor — `dirty_paths` 실패 갈래엔 terminal 단언이 없었다
    (`merge_paths` 쪽만 있었다). 조회 실패는 일시적일 수 있으므로 held 다."""
    monkeypatch.setattr(merge_worker, "dirty_paths",
                        lambda repo_path: (None, "status 실패"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    reason, terminal = merge_worker.precheck(tracker.merge_req(conn, rid))
    assert reason is not None and "미커밋 목록" in reason
    assert terminal is False


# ── 저장소를 1급으로 다루는 큐(이슈 #170) ──────────────────────────────
#
# 사고의 모양: `merge_worker.REPO` 가 EdgeSquare 로 못박혀 있어 claude-home
# 브랜치를 등록하면 워커가 EdgeSquare 에서 그 브랜치를 찾다 못 찾고 **항상**
# "브랜치가 없다"(terminal)로 내렸다 — 실측 큐 37 `i167-console-rail`.
# 알림은 "머지 실패" 라 말했지만 사람은 손으로 머지했고, 손 머지는 큐를
# 우회하므로 워크트리 백업이 통째로 빠졌다. 아래 그물이 그 두 결과를 각각
# 막는다.

CLAUDE_GREEN = ("[claude-test] pytest : 실행됨 · 2396 passed in 35.80s\n"
                "[claude-test] plugin-edgesquare : 실행됨 · 512 passed in 30.00s\n"
                "[claude-test] plugin-personal : 실행됨 · 140 passed in 20.00s\n"
                "[claude-test] hooks : 실행됨 · 5/5 파일 rc=0\n"
                "[claude-test] diff-report : 실행됨 · 303 passed in 23.12s\n"
                "[claude-test] laptop-run : 실행됨 · 88 passed in 40.00s\n"
                "[claude-test] pubgate : 실행됨 · 비밀 0 · 리터럴 0 · 고객사 0 in 30.00s\n"
                "[claude-test] 판정 : 초록\n")
# **diff-report 레인이 빠진 출력** — #731 전의 claude-test 가 정확히 이 모양이다.
# 게이트 워크트리는 base 를 먼저 병합하므로 머지 뒤엔 이 모양이 안 나와야 하고,
# 나온다면 그 레인이 안 돈 것이다.
CLAUDE_NO_DIFF_REPORT = ("[claude-test] pytest : 실행됨 · 2396 passed in 35.80s\n"
                         "[claude-test] hooks : 실행됨 · 5/5 파일 rc=0\n"
                         "[claude-test] 판정 : 초록\n")
# **훅 레인이 통째로 빠진 출력** — 옛 게이트(`pytest tests/` 직접 호출)가 정확히
# 이 모양이고, 종료코드는 0 이다. 이게 초록으로 읽히면 독립 리뷰 I4 가 되돌아온다.
CLAUDE_NO_HOOKS = ("[claude-test] pytest : 실행됨 · 2396 passed in 35.80s\n"
                   "[claude-test] 판정 : 초록\n")
# 수집 0건 — 래퍼가 pytest 레인을 실패로 찍으므로 마크가 빠진다.
CLAUDE_EMPTY = ("[claude-test] pytest : 실패 · 통과 건수를 못 읽었다 — "
                "수집 0건일 수 있다 · no tests ran in 0.01s\n"
                "[claude-test] hooks : 실행됨 · 5/5 파일 rc=0\n"
                "[claude-test] 판정 : RED\n")


@pytest.fixture
def claude_repo(tmp_path, monkeypatch):
    """main + feature 인 임시 claude-home 대역 저장소.

    `bin/dev-ls` 를 **일부러 안 심는다** — claude-home 엔 그 파일이 없고,
    그 부재가 곧 `slots=False` 갈래가 존재하는 이유다."""
    r = tmp_path / "claude-home"
    r.mkdir()
    _sh(r, "init", "-b", "main")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "checkout", "-b", "feature")
    (r / "b.txt").write_text("feature\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "feature work")
    _sh(r, "checkout", "main")
    use_repo(monkeypatch, r, key="claude")
    return r


def test_git_goes_to_the_repo_named_by_the_row(conn, repo, claude_repo,
                                               monkeypatch):
    """`_git` 은 **행이 말하는** 저장소로 간다 — 모듈 상수로 가지 않는다.

    두 저장소를 동시에 띄워 놓고 claude 행 하나를 태운다. 한 번이라도
    EdgeSquare 쪽으로 새면 그게 곧 조용한 교차 저장소 조작이다."""
    seen = []
    real = merge_worker._git

    def spy(path, *args):
        seen.append(path)
        return real(path, *args)

    monkeypatch.setattr(merge_worker, "_git", spy)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록", repo="claude")
    row = tracker.merge_req(conn, rid)
    assert (row["repo"], row["base"]) == ("claude", "main"), "픽스처 전제"
    assert merge_worker.precheck(row) == (None, False), \
        "claude 저장소의 main 위에서 feature 를 보는 것이니 통과해야 한다"
    assert seen, "그물 전제 — _git 이 실제로 불려야 한다"
    assert set(seen) == {str(claude_repo)}, \
        f"행의 저장소가 아닌 곳에 git 을 걸었다: {sorted(set(seen))}"


def test_branch_of_the_other_repo_is_not_found_here(conn, repo, claude_repo):
    """#37 의 정확한 재현 — 이름이 EdgeSquare 에만 있는 브랜치를 claude 행으로
    등록하면 claude 저장소에서 못 찾는 게 **맞다**. 반대로 그 브랜치를 edge
    행으로 등록하면 찾힌다. 두 상태를 함께 재야 "어느 저장소를 보는가" 가
    검증된다(한쪽만 보면 늘 실패/늘 성공하는 코드도 통과한다)."""
    _sh(repo, "branch", "only-in-edge")
    iid = tracker.create(conn, "이슈", size="M")

    rid_c = tracker.merge_req_create(conn, iid, "only-in-edge", "초록",
                                     repo="claude")
    reason, terminal = merge_worker.precheck(tracker.merge_req(conn, rid_c))
    assert reason and "브랜치가 없다" in reason and terminal is True

    rid_e = tracker.merge_req_create(conn, iid, "only-in-edge", "초록",
                                     repo="edge")
    assert merge_worker.precheck(tracker.merge_req(conn, rid_e)) == \
        (None, False), "같은 이름이 edge 에는 있다 — 거기선 통과해야 한다"


def test_unknown_repo_key_is_terminal_not_held(conn, repo, monkeypatch):
    """등록 목록 밖 저장소는 **terminal** 이다 — held 로 두면 안 된다.

    held 의 전제는 "사람이 체크아웃을 정리하면 풀린다" 인데 미등록 키엔 그
    사람이 없다. `config.MERGE_REPOS` 에 등재해야 풀리는 것이라, 5분마다
    다시 집어봐야 답이 같다 — 큐 23 이 3일 걸린 그 조용한 무한 재시도다.

    행은 DB 에서 직접 만든다: `merge_req_create` 는 모르는 키를 애초에
    거절하므로(fail-closed), 이 상태가 실제로 생기는 경로는 **레지스트리에서
    키가 빠진 뒤 남은 옛 행**이다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    conn.execute("UPDATE merge_request SET repo='nope' WHERE id=?", (rid,))
    conn.commit()
    row = tracker.merge_req(conn, rid)

    reason, terminal = merge_worker.precheck(row)
    assert reason and "모르는 저장소다: nope" in reason
    assert terminal is True, "미등록 키를 held 로 두면 5분마다 영구 재시도한다"
    assert "edge" in reason and "claude" in reason, \
        "무엇이 유효한 키인지 말해야 사람이 다시 안 물어본다"

    tracker.merge_req_mark(conn, rid, "approved", "")
    notes = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row_, title, msg, **_kw: notes.append(msg))
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (False, "failed")
    assert tracker.merge_req(conn, rid)["state"] == "failed", \
        "approved 로 되돌리면 큐가 같은 답을 영원히 다시 받는다"
    assert notes and "모르는 저장소다" in notes[0]


def test_gate_verdict_is_driven_by_the_repos_marks(repo):
    """초록의 뜻은 저장소마다 다르다 — 판정은 `spec["gate_marks"]` 가 쥔다."""
    edge, claude = spec_of("edge"), spec_of("claude")

    # edge 의 두 줄은 옛 판정 그대로다(이 판에서 뜻을 안 바꾼다).
    assert merge_worker.gate_verdict(edge, GREEN_OUT, 0)[0] is True
    assert merge_worker.gate_verdict(edge, CLAUDE_GREEN, 0)[0] is False, \
        "pytest 출력이 EdgeSquare 게이트를 통과하면 판정이 저장소를 안 본다"

    # claude 는 pytest 출력으로 초록이 된다 — 그게 이 판의 목적이다.
    assert merge_worker.gate_verdict(claude, CLAUDE_GREEN, 0)[0] is True
    assert merge_worker.gate_verdict(claude, GREEN_OUT, 0)[0] is False, \
        "gradle 요약엔 'passed' 가 없다 — 저장소를 바꿔 읽으면 안 된다"

    # **아무것도 수집 못 한 pytest 는 초록이 아니다.** 종료코드만 보는
    # 판정이면 여기서 뚫린다 — edge 의 `test SKIPPED` + `BUILD SUCCESSFUL`
    # 과 같은 종류의 거짓 초록이다.
    assert merge_worker.gate_verdict(claude, CLAUDE_EMPTY, 0)[0] is False
    assert merge_worker.gate_verdict(claude, CLAUDE_GREEN, 1)[0] is False

    # **레인 하나가 빠진 초록은 초록이 아니다**(독립 리뷰 I4) — 종료코드는
    # 0 이고 pytest 는 실제로 돌았지만, 훅 그물이 안 돌았다면 큐가 지키려던
    # 백업 가드가 검증되지 않은 채 머지된다.
    assert merge_worker.gate_verdict(claude, CLAUDE_NO_HOOKS, 0)[0] is False, \
        "훅 레인이 빠졌는데 초록이면 게이트 범위가 옛 판으로 되돌아간 것이다"
    # diff-report 레인도 같다(이슈 #731) — 관제소가 모듈로 싣는 도구의 그물이다.
    ok, summary = merge_worker.gate_verdict(claude, CLAUDE_NO_DIFF_REPORT, 0)
    assert ok is False and "diff-report : 실행됨" in summary, summary

    # 빈 튜플이면 종료코드만 본다(계약의 나머지 절반).
    bare = dict(claude, gate_marks=())
    assert merge_worker.gate_verdict(bare, CLAUDE_EMPTY, 0)[0] is True
    assert merge_worker.gate_verdict(bare, CLAUDE_GREEN, 1)[0] is False


def test_run_gate_runs_that_repos_gate_in_its_gate_cwd(claude_repo,
                                                       monkeypatch):
    """게이트 명령도, 그걸 돌릴 디렉토리도 spec 이 준다 — `bin/esq-test` 를
    박아 두면 claude-home 세션에서 없는 명령을 돌린다(그리고 그 실패는
    `FileNotFoundError` 라 큐가 통째로 죽는 부류였다)."""
    (claude_repo / "tools" / "watchdog").mkdir(parents=True)
    (claude_repo / "tools" / "watchdog" / "keep.txt").write_text("x\n")
    _sh(claude_repo, "add", "."); _sh(claude_repo, "commit", "-m", "tools")
    _sh(claude_repo, "checkout", "feature")
    _sh(claude_repo, "merge", "--no-ff", "main", "-m", "선병합")
    _sh(claude_repo, "checkout", "main")
    spec = spec_of("claude")
    real_run = subprocess.run
    seen = {}

    def fake_run(cmd, *args, **kwargs):
        if cmd == spec["gate"]:
            seen["cwd"] = kwargs.get("cwd")
            return subprocess.CompletedProcess(cmd, 0, stdout=CLAUDE_GREEN,
                                               stderr="")
        assert cmd[:1] != ["bin/esq-test"], "남의 저장소 게이트를 돌렸다"
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    ok, summary, _gated = merge_worker.run_gate(spec, "feature", "main", 1)
    assert ok is True, summary
    temp = os.path.join(str(claude_repo), ".worktrees", "_gate-feature")
    assert seen.get("cwd") == os.path.join(temp, "tools/watchdog"), \
        f'gate_cwd 를 안 탔다: {seen.get("cwd")}'


def test_run_gate_reds_when_the_gate_command_is_missing(claude_repo):
    """**게이트 명령이 없으면 red 다 — 크래시가 아니다.**

    안 잡으면 `FileNotFoundError` 가 `process` 를 뚫고 나가 `drain` 이 그 행을
    "예상 못 한 오류" 로 내린다: 사람이 원인을 못 읽고, 충돌·게이트 red 분류도
    못 탄다(2026-08-25 라이브 하네스 실측 — `gate` 를 `bin/claude-test` 로 바꾸자
    그 명령이 없는 저장소에서 곧장 재현됐다)."""
    (claude_repo / "tools" / "watchdog").mkdir(parents=True)
    (claude_repo / "tools" / "watchdog" / "keep.txt").write_text("x\n")
    _sh(claude_repo, "add", "."); _sh(claude_repo, "commit", "-m", "tools")
    _sh(claude_repo, "checkout", "feature")
    _sh(claude_repo, "merge", "--no-ff", "main", "-m", "선병합")
    _sh(claude_repo, "checkout", "main")
    spec = spec_of("claude")          # gate = ["bin/claude-test"] — 이 저장소엔 없다
    ok, summary, _gated = merge_worker.run_gate(spec, "feature", "main", 1)
    assert ok is False
    assert " ".join(spec["gate"]) in summary, "무엇을 못 돌렸는지 말해야 한다"
    assert "FileNotFoundError" in summary or "NotADirectory" in summary, summary


def test_archive_after_merge_skips_dev_ls_when_repo_has_no_slots(
        conn, tmp_path, claude_repo, monkeypatch):
    """`slots=False` 저장소에선 `bin/dev-ls` 를 **안 부른다**.

    `running_slot` 은 그 파일을 못 돌리면 "모르니 거절" 로 fail-closed 하는데,
    그 판단이 옳은 건 슬롯이 **있을 수 있는** 저장소에서다. 슬롯 개념이 없는
    저장소에선 거절이 상수가 돼 백업만 서고 제거는 영영 안 된다 — 없는
    위험을 막느라 큐가 워크트리를 못 치운다.

    호출 여부는 대역이 남기는 표식으로 잰다 — 결과(제거됨)만 보면 "빈 표를
    받아 통과했다" 와 "안 불렀다" 가 구별되지 않는다."""
    from helpers import fake_dev_ls
    fake_dev_ls(claude_repo)  # 심어 두고 **안 불리는지**를 잰다
    marker = tmp_path / "dev-ls-was-run"
    devls = claude_repo / "bin" / "dev-ls"
    devls.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 0\n")
    devls.chmod(0o755)
    wt = tmp_path / "wt-claude"
    _sh(claude_repo, "worktree", "add", str(wt), "feature")
    (wt / "scratch.md").write_text("메모\n")
    _sh(claude_repo, "checkout", "main")
    _sh(claude_repo, "merge", "--no-ff", "feature", "-m", "머지")
    monkeypatch.setattr(merge_worker.worktree_archive, "ARCHIVE_DIR",
                        str(tmp_path / "arc"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록", repo="claude")
    merge_worker.archive_after_merge(conn, tracker.merge_req(conn, rid),
                                     "abc1234")
    assert not marker.exists(), \
        "슬롯이 없는 저장소에서 bin/dev-ls 를 불렀다 — 그 저장소엔 없는 파일이다"
    assert list((tmp_path / "arc").iterdir()), "백업은 서야 한다"
    assert not wt.exists(), "안전 점검이 상수 거절이 되면 제거가 영영 안 된다"


def test_halt_key_keeps_the_legacy_name_for_the_default_repo():
    """기본 저장소는 옛 키 그대로다 — 살아있는 DB 의 정지를 이관하지 않아도
    되게. 키를 바꾸면 이미 걸린 정지가 조용히 풀린 것처럼 보인다."""
    assert merge_worker.halt_key("edge") == "merge.halted"
    assert merge_worker.halt_key(config.MERGE_REPO_DEFAULT) == \
        merge_worker.HALT_KEY
    assert merge_worker.halt_key("claude") == "merge.halted.claude"


def test_halt_is_per_repo_and_does_not_freeze_the_other(conn, monkeypatch,
                                                        tmp_path):
    """저장소별 정지 격리 — claude 가 정지 중이어도 edge 행은 머지된다.

    전역 정지로 두면 이 판이 **없던 결합**을 새로 만든다: 큐가 저장소를 다루기
    전엔 claude-home 이 아예 큐 밖이었으니, claude 게이트 red 가 EdgeSquare
    머지를 얼리는 건 회귀가 아니라 신규 결함이다.

    정지된 행을 **먼저** 놓는다(id 가 더 낮다) — 첫 정지 행에서 통째로 나가는
    구현이면 여기서 걸린다. 그리고 건너뛴 행의 **상태와 사유를 안 건드리는지**
    까지 잰다: approved 로 다시 찍으면 detail 이 덮여, 해제 뒤 사람이 볼 원래
    보류 사유가 사라진다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    tracker.setting_set(conn, merge_worker.halt_key("claude"),
                        "2026-08-25T00:00:00 · #9 x 게이트 red — 종료코드 1")
    iid = tracker.create(conn, "이슈", size="M")
    r_claude = tracker.merge_req_create(conn, iid, "b-claude", "초록",
                                        repo="claude")
    r_edge = tracker.merge_req_create(conn, iid, "b-edge", "초록")
    assert r_claude < r_edge, "픽스처 전제 — 정지된 저장소 행이 앞선다"
    tracker.merge_req_mark(conn, r_claude, "approved", "지난번 보류 사유")
    tracker.merge_req_mark(conn, r_edge, "approved", "")
    seen = []

    def fake_process(rid, **_kw):
        seen.append(rid)
        tracker.merge_req_mark(tracker.connect(), rid, "merged", "abc")
        return True, "머지", "ok"

    monkeypatch.setattr(merge_worker, "process", fake_process)
    # 줄이 저장소마다라(이슈 #1538) 두 저장소는 각자 drain 이다 — 정지는 그 저장소 줄만 세운다
    out = merge_worker.drain(repo="claude")
    edge_out = merge_worker.drain(repo="edge")

    assert seen == [r_edge], \
        f"정지된 저장소만 건너뛰고 나머지는 밀어야 한다: {seen}"
    assert edge_out["merged"] == 1 and edge_out["stopped"] is False
    claude_row = tracker.merge_req(conn, r_claude)
    assert claude_row["state"] == "approved"
    assert claude_row["detail"] == "지난번 보류 사유", \
        "건너뛰기는 상태도 사유도 안 건드린다"
    assert out["merged"] == 0
    assert out["stopped"] is True and "정지" in out.get("skipped", "")

    # 해제하면 그 저장소도 다시 돈다(양 상태).
    tracker.setting_set(conn, merge_worker.halt_key("claude"), "")
    merge_worker.drain(repo="claude")
    assert seen == [r_edge, r_claude]


def test_set_halt_marks_only_that_rows_repo(conn, repo, claude_repo):
    """정지를 거는 쪽도 저장소별이다 — 한쪽을 세우면 다른 쪽 키는 비어 있다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록", repo="claude")
    merge_worker._set_halt(conn, tracker.merge_req(conn, rid), "게이트 종료코드 1")
    assert tracker.setting_get(conn, merge_worker.halt_key("claude"), "")
    assert tracker.setting_get(conn, merge_worker.HALT_KEY, "") == "", \
        "claude 의 red 가 EdgeSquare 큐를 세우면 없던 결합을 만든 것이다"


def test_repair_prompt_tells_the_session_that_repos_own_gate(conn,
                                                             claude_repo):
    """수리 세션에게 **그 저장소에 있는** 명령을 시킨다 — `bin/esq-test` 를
    박아 두면 claude-home 세션이 없는 명령을 받고 무엇이 초록인지 스스로
    지어내게 된다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록", repo="claude")
    row = tracker.merge_req(conn, rid)
    p = merge_worker.repair_prompt(row, "conflict", "상세")
    assert "bin/esq-test" not in p, "그 저장소엔 없는 명령이다"
    # **spec 에서 조립된 값이어야 한다** — 리터럴을 기대하면 게이트 명령을
    # 바꿀 때마다 그물이 사실보다 늦는다(실제로 `bin/claude-test` 래퍼를
    # 들이면서 한 번 그랬다).
    assert " ".join(spec_of("claude")["gate"]) in p
    assert "cd tools/watchdog" in p, "게이트를 돌릴 위치까지 말해야 한다"
    assert "`main`" in p, "만지지 말라는 대상은 그 저장소의 base 다"


# ---- index.lock 경합 재시도(이슈 #121) ----

_LOCK_ERR = ("error: Unable to create '/x/.git/index.lock': File exists.\n"
             "error: could not write index\nfatal: Unable to write index.")


def _fake_git_lock_then_ok(fail_times):
    calls = []

    def fake(repo_path, *args):
        calls.append(args)
        if args[0] == "merge" and args[1] != "--abort":
            merges = [c for c in calls if c[0] == "merge" and c[1] != "--abort"]
            if len(merges) <= fail_times:
                return 128, "", _LOCK_ERR
            return 0, "Merge made by the 'ort' strategy.", ""
        return 1, "", "fatal: There is no merge to abort (MERGE_HEAD missing)."
    return fake, calls


def test_merge_retries_when_index_lock_is_busy(monkeypatch):
    fake, calls = _fake_git_lock_then_ok(fail_times=2)
    monkeypatch.setattr(merge_worker, "_git", fake)
    sleeps = []
    rc, out, err = merge_worker._git_merge_retrying_index_lock(
        "/x", "--no-ff", "feature", "-m", "m", sleep=sleeps.append)
    assert rc == 0, err
    merges = [c for c in calls if c[0] == "merge" and c[1] == "--no-ff"]
    aborts = [c for c in calls if c[:2] == ("merge", "--abort")]
    assert len(merges) == 3, "실패 2회 뒤 세 번째가 성공"
    assert len(aborts) == 2, "재시도마다 abort 로 MERGE_HEAD 잔재를 치운다"
    assert sleeps == [merge_worker.INDEX_LOCK_WAIT_SEC] * 2


def test_merge_gives_up_after_retries_and_returns_lock_error(monkeypatch):
    fake, calls = _fake_git_lock_then_ok(fail_times=99)
    monkeypatch.setattr(merge_worker, "_git", fake)
    rc, out, err = merge_worker._git_merge_retrying_index_lock(
        "/x", "--no-ff", "feature", "-m", "m", retries=3, sleep=lambda s: None)
    assert rc == 128 and "index.lock" in err
    merges = [c for c in calls if c[0] == "merge" and c[1] == "--no-ff"]
    assert len(merges) == 4, "최초 1회 + 재시도 3회"


def test_merge_does_not_retry_real_conflict(monkeypatch):
    calls = []

    def fake(repo_path, *args):
        calls.append(args)
        return 1, "CONFLICT (content): Merge conflict in a.txt", ""
    monkeypatch.setattr(merge_worker, "_git", fake)
    rc, out, err = merge_worker._git_merge_retrying_index_lock(
        "/x", "--no-ff", "feature", "-m", "m", sleep=lambda s: None)
    assert rc == 1
    assert calls == [("merge", "--no-ff", "feature", "-m", "m")], \
        "충돌은 재시도해도 같다 — 한 번만 건다"


def test_process_survives_transient_index_lock(conn, repo, monkeypatch):
    """process() 경로 통합: 첫 merge 가 index.lock 으로 죽어도 머지된다."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    real_git = merge_worker._git
    state = {"failed": False}

    def flaky(repo_path, *args, **kw):
        if args[:2] == ("merge", "--ff-only") and not state["failed"]:
            state["failed"] = True
            return 128, "", _LOCK_ERR
        return real_git(repo_path, *args, **kw)
    monkeypatch.setattr(merge_worker, "_git", flaky)
    monkeypatch.setattr(merge_worker, "INDEX_LOCK_WAIT_SEC", 0)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "esq-test 초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert ok, summary
    assert verdict == "ok"
    assert state["failed"], "가짜 lock 실패가 실제로 한 번 발동했어야 한다"
    parents = _sh(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()
    assert len(parents) == 3


def test_launch_repair_passes_bypass(conn, monkeypatch):
    """수리 세션은 무인이다 — 권한 명시 bypass(이슈 #267). 안 넘기면 auto
    분류기가 `bin/esq-test`·`git commit`·push 를 막아 사람에게 떠넘기고 끝난다
    (08-28 큐 91 실측)."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    sent = {}
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: "/tmp/wt-x")
    monkeypatch.setattr(merge_worker.dispatch, "run_claude",
                        lambda *a, **kw: (sent.update(kw)
                                          or ("lbl", 0, "backgrounded · abc12345 · x")))
    monkeypatch.setattr(merge_worker, "_notify", lambda *a, **kw: None)
    merge_worker.launch_repair(row, "conflict", "충돌 상세")
    assert sent.get("skip_perms") is True
    assert sent.get("cwd") == "/tmp/wt-x"


def test_launch_repair_without_worktree_does_not_launch(conn, monkeypatch):
    """워크트리가 없으면 발사하지 않고 알린다(이슈 #267 리뷰) — bypass 세션을
    미신뢰 홈에 세우는 폴백은 폐지. 양 상태: 위 테스트가 '있으면 발사'."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    launched = []
    notes = []
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: None)
    monkeypatch.setattr(merge_worker.dispatch, "run_claude",
                        lambda *a, **kw: launched.append(1) or ("lbl", 0, "x"))
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, msg, **_kw: notes.append(msg))
    merge_worker.launch_repair(row, "conflict", "충돌 상세")
    assert launched == []
    assert notes and "워크트리 없음" in notes[-1]


# ── 이슈 #280 — 머지됐는데 남은 워크트리 재시도 스윕 ───────────────────────


def _leftover_fixture(conn, tmp_path, monkeypatch):
    """merged 행 + 아직 남은 워크트리(슬롯이 떠 있어 첫 정리가 건너뛴 상태)."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t"); _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "checkout", "-b", "feature")
    (r / "b.txt").write_text("feat\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "feat")
    _sh(r, "checkout", "develop")
    wt = tmp_path / "wt"
    _sh(r, "worktree", "add", str(wt), "feature")
    (wt / "scratch.md").write_text("메모\n")
    _sh(r, "merge", "--no-ff", "feature", "-m", "merge feature")
    sha = _sh(r, "rev-parse", "--short", "HEAD")
    use_repo(monkeypatch, r)
    monkeypatch.setattr(merge_worker.worktree_archive, "ARCHIVE_DIR",
                        str(tmp_path / "arc"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "merged", sha)
    # 첫 정리: 슬롯이 떠 있어 백업만 서고 제거는 건너뛴다(로그 1줄)
    fake_dev_ls(r, dev_ls_row(wt, state="실행중", slot="2"))
    row = tracker.merge_req(conn, rid)
    assert merge_worker.archive_after_merge(conn, row, sha).startswith("kept")
    assert wt.exists()
    assert len(list((tmp_path / "arc").iterdir())) == 1
    # 1차 백업이 scratch.md 를 담았다 — 그 뒤 작업트리는 깨끗한 상태로 둔다
    # (재시도는 깨끗할 때만 백업을 재사용해 지운다, 리뷰 C1)
    (wt / "scratch.md").unlink()
    return r, wt, iid, rid


def _texts(conn, iid):
    return [l["text"] for l in tracker.logs(conn, iid)]


def test_sweep_leftover_retries_quietly_then_removes_when_slot_is_down(
        conn, tmp_path, monkeypatch):
    """슬롯이 떠 있는 동안은 **조용히** 건너뛰고(이슈 로그에 줄을 안 보탠다 —
    5분 tick 마다 같은 줄이 쌓이면 이슈 로그가 무너진다), 슬롯이 내려가면
    기존 백업을 **재사용**해 제거한다(백업 디렉토리가 늘지 않는다)."""
    r, wt, iid, _rid = _leftover_fixture(conn, tmp_path, monkeypatch)
    before = _texts(conn, iid)
    assert sum("워크트리 보관" in t for t in before) == 1

    out = merge_worker.sweep_leftover_worktrees(conn)
    assert out["kept"] == 1 and out["removed"] == 0
    assert any("dev 슬롯" in s for s in out["reasons"]), out
    assert wt.exists()
    assert _texts(conn, iid) == before, "재시도의 건너뜀은 이슈 로그에 안 남는다"

    fake_dev_ls(r)  # 슬롯이 내려갔다
    out = merge_worker.sweep_leftover_worktrees(conn)
    assert out["removed"] == 1, out
    assert not wt.exists()
    assert len(list((tmp_path / "arc").iterdir())) == 1, \
        "같은 시점 백업이 이미 있으면 다시 뜨지 않는다"
    after = _texts(conn, iid)
    assert any("워크트리 정리" in t and "재시도로 제거" in t for t in after)
    # 다음 tick 엔 워크트리가 없으니 아무것도 안 한다
    out = merge_worker.sweep_leftover_worktrees(conn)
    assert out["removed"] == 0 and out["kept"] == 0


def test_sweep_leftover_keeps_worktree_with_new_commits(conn, tmp_path,
                                                        monkeypatch):
    """머지 뒤 브랜치에 새 커밋이 얹혔으면 사람이 이어 쓰는 워크트리다 —
    슬롯이 없어도 손대지 않는다."""
    r, wt, iid, _rid = _leftover_fixture(conn, tmp_path, monkeypatch)
    (wt / "c.txt").write_text("more\n")
    _sh(wt, "add", "."); _sh(wt, "commit", "-m", "after merge")
    fake_dev_ls(r)
    before = _texts(conn, iid)
    out = merge_worker.sweep_leftover_worktrees(conn)
    assert out["kept_unmerged"] == 1 and out["removed"] == 0, out
    assert wt.exists()
    assert _texts(conn, iid) == before


def test_sweep_leftover_keeps_same_name_branch_recut_after_merge(
        conn, tmp_path, monkeypatch):
    """이슈 #1513 — 머지 뒤 옛 브랜치를 지우고 같은 이름으로 base 에서 다시 판 브랜치의
    워크트리는 옛 merged 행이 지우지 않는다. 새 끝은 base 의 조상이지만 그 행이 머지한
    커밋의 조상은 아니다. 양 상태: 위 `retries_quietly_then_removes` 가 「옛 브랜치 그대로면
    지운다」."""
    r, wt, iid, _rid = _leftover_fixture(conn, tmp_path, monkeypatch)
    fake_dev_ls(r)
    _sh(r, "worktree", "remove", str(wt), "--force")
    _sh(r, "branch", "-D", "feature")
    (r / "c.txt").write_text("다른 이슈 머지\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "other merge")
    _sh(r, "worktree", "add", "-b", "feature", str(wt), "develop")
    before = _texts(conn, iid)
    out = merge_worker.sweep_leftover_worktrees(conn)
    assert out["kept_unmerged"] == 1 and out["removed"] == 0, out
    assert wt.exists()
    assert _texts(conn, iid) == before


def test_sweep_leftover_keeps_when_merged_sha_unreadable(conn, tmp_path,
                                                         monkeypatch):
    """행에 머지 커밋을 못 읽으면(`?`) 잣대가 없으니 지우지 않는다(이슈 #1513)."""
    r, wt, _iid, rid = _leftover_fixture(conn, tmp_path, monkeypatch)
    fake_dev_ls(r)
    conn.execute("UPDATE merge_request SET detail=? WHERE id=?", ("? — 잼", rid))
    conn.commit()
    out = merge_worker.sweep_leftover_worktrees(conn)
    assert out["kept_unmerged"] == 1 and out["removed"] == 0, out
    assert wt.exists()


def test_sweep_leftover_ignores_rows_outside_window(conn, tmp_path,
                                                    monkeypatch):
    """창(`LEFTOVER_DAYS`) 밖의 행은 보지 않는다 — 표는 이력을 영구 보관하므로
    창이 없으면 반년 전 행까지 매 tick 저장소를 두드린다."""
    r, wt, _iid, rid = _leftover_fixture(conn, tmp_path, monkeypatch)
    fake_dev_ls(r)
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?",
                 ("2000-01-01T00:00:00", rid))
    conn.commit()
    out = merge_worker.sweep_leftover_worktrees(conn)
    assert out["removed"] == 0 and wt.exists()


def test_sweep_leftover_is_wired_into_tick(conn, tmp_path, monkeypatch, capsys):
    """`--tick` 보고에 `leftovers` 가 실린다 — 배선이 빠지면 함수는 있는데
    아무도 안 부르는 조용한 미실행이 된다."""
    r, wt, _iid, _rid = _leftover_fixture(conn, tmp_path, monkeypatch)
    fake_dev_ls(r)
    monkeypatch.setattr(merge_worker, "drain", lambda *a, **k: {"merged": 0})
    assert merge_worker.main(["--tick"]) == 0
    printed = capsys.readouterr().out
    assert "'leftovers'" in printed and "'removed': 1" in printed, printed
    assert not wt.exists()


def test_sweep_leftover_never_removes_dirty_worktree_on_reused_backup(
        conn, tmp_path, monkeypatch):
    """리뷰 C1(재현됨): 1차 백업은 깨끗한 시점에 섰고, 그 뒤 사람이 미커밋
    작업을 얹었다. sha 는 그대로라 백업 재사용 판정은 통과하는데 그 백업엔
    작업이 없다 — 여기서 `--force` 로 지우면 작업물이 어디에도 안 남는다.
    더러우면 지우지 않고, 재백업도 하지 않는다(tick 마다 늘어난다)."""
    r, wt, iid, _rid = _leftover_fixture(conn, tmp_path, monkeypatch)
    fake_dev_ls(r)  # 슬롯은 내려갔다
    (wt / "a.txt").write_text("아직 커밋 안 한 작업\n")
    out = merge_worker.sweep_leftover_worktrees(conn)
    assert out["removed"] == 0 and out["kept"] == 1, out
    assert any("미커밋" in s for s in out["reasons"]), out
    assert wt.exists()
    assert len(list((tmp_path / "arc").iterdir())) == 1, "재백업하지 않는다"
    # 더러워서 못 지운 사실은 사람 눈에 한 번은 닿아야 한다(리뷰 N1) — 단 한 번
    notes = [t for t in _texts(conn, iid) if "사람이 봐야 한다" in t]
    assert len(notes) == 1 and "미커밋" in notes[0], notes
    merge_worker.sweep_leftover_worktrees(conn)
    assert sum("사람이 봐야 한다" in t for t in _texts(conn, iid)) == 1
    # untracked 일반 파일도 같은 판정, 심볼릭 링크(CLAUDE.md 류)는 무시
    (wt / "a.txt").write_text("base\n")
    os.symlink("/etc/hostname", str(wt / "CLAUDE.md"))
    (wt / "notes.txt").write_text("메모\n")
    out = merge_worker.sweep_leftover_worktrees(conn)
    assert out["removed"] == 0 and any("untracked" in s for s in out["reasons"]), out
    (wt / "notes.txt").unlink()
    out = merge_worker.sweep_leftover_worktrees(conn)
    assert out["removed"] == 1, out
    assert not wt.exists()


def test_sweep_leftover_backs_up_fresh_when_first_backup_never_happened(
        conn, tmp_path, monkeypatch):
    """리뷰 I4 — i210·i212 의 갈래: 1차 백업이 죽어 백업 0 · 워크트리 잔존.
    재시도가 새로 백업하고(RESTORE.md 머리에 merged sha 만 실린다) 지운다."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t"); _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "checkout", "-b", "feature")
    (r / "b.txt").write_text("feat\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "feat")
    _sh(r, "checkout", "develop")
    wt = tmp_path / "wt"
    _sh(r, "worktree", "add", str(wt), "feature")
    _sh(r, "merge", "--no-ff", "feature", "-m", "merge feature")
    sha = _sh(r, "rev-parse", "--short", "HEAD")
    use_repo(monkeypatch, r)
    monkeypatch.setattr(merge_worker.worktree_archive, "ARCHIVE_DIR",
                        str(tmp_path / "arc"))
    fake_dev_ls(r)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    # 타임아웃 갈래의 detail 형식 — sha 뒤에 사유가 붙는다
    tracker.merge_req_mark(conn, rid, "merged",
                           f"{sha} — merge 명령은 타임아웃했지만 커밋은 남았다")
    out = merge_worker.sweep_leftover_worktrees(conn)
    assert out["removed"] == 1, out
    assert not wt.exists()
    made = list((tmp_path / "arc").iterdir())
    assert len(made) == 1
    restore = (made[0] / "RESTORE.md").read_text(encoding="utf-8")
    assert sha in restore and "타임아웃" not in restore
    texts = _texts(conn, iid)
    assert any("재시도로 제거" in t for t in texts)


def test_sweep_leftover_limit_counts_only_expensive_checks(conn, tmp_path,
                                                            monkeypatch):
    """리뷰 I2 — 상한은 `bin/dev-ls` 가 도는 검사에만 걸리고, 넘친 건수는
    `deferred` 로 보고된다."""
    r, wt, _iid, _rid = _leftover_fixture(conn, tmp_path, monkeypatch)
    fake_dev_ls(r)
    out = merge_worker.sweep_leftover_worktrees(conn, limit=0)
    assert out["deferred"] == 1 and out["removed"] == 0 and wt.exists(), out
    out = merge_worker.sweep_leftover_worktrees(conn, limit=1)
    assert out["removed"] == 1 and out["deferred"] == 0, out


def test_run_gate_saves_gate_output_for_rid(repo, monkeypatch, tmp_path):
    """spec 4-1 — 게이트 stdout+stderr 가 red 든 초록이든 `gatelog` 에 남는다."""
    monkeypatch.setattr(gatelog, "DIR", str(tmp_path / "mg"))
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if cmd == ["bin/esq-test"]:
            return subprocess.CompletedProcess(cmd, 1, stdout="빌드 시작\n",
                                               stderr="FAILED: 이유\n")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 42)
    assert ok is False and "종료코드 1" in summary
    assert gatelog.read(42) == "빌드 시작\nFAILED: 이유\n"


def test_run_gate_saves_timeout_partial_output(repo, monkeypatch, tmp_path):
    monkeypatch.setattr(gatelog, "DIR", str(tmp_path / "mg"))
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if cmd == ["bin/esq-test"]:
            raise subprocess.TimeoutExpired(cmd, 1, output=b"\xed\x95\x9c\xea\xb8\x80 \xff",
                                            stderr=None)
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 43)
    assert ok is False and "타임아웃" in summary
    assert gatelog.read(43) == "한글 �"


def test_process_passes_rid_to_run_gate(conn, repo, monkeypatch):
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    seen = []
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda *a: seen.append(a) or (True, "게이트 초록(종료코드 0)"))
    merge_worker.process(rid)
    assert seen and len(seen[0]) == 5, \
        "run_gate 가 (spec, branch, base, rid, 머지 메시지) 다섯 인자로 불려야 한다"
    assert seen[0][3] == rid
    assert seen[0][4].startswith(f"[#{iid}] 머지: feature — 관제소 머지 큐")


# ── 머지 뒤 상주 사본 배포(이슈 #705) ──────────────────────────────────────
#
# 그물의 축: ① 배포 spec 이 있는 저장소만 ② drain 패스당 저장소별 한 번
# ③ 머지가 0건이면 안 돈다 ④ 배포 실패가 큐를 안 세운다(그리고 그 알림이
# 배지에 남는 요구 종류다) ⑤ 배포는 워커 락 **안**에서 돈다. 섞인 버전의 워커가
# 뜨는 창은 락이 저장소마다가 된 뒤로 배포 락이 닫는다(이슈 #1538,
# `test_merge_lanes_1538.py`).


def _approve_claude(conn, branch):
    """claude-home 큐에 approved 행 하나. base 는 그 저장소 spec 의 main 이다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo="claude")
    assert rid is not None
    tracker.merge_req_mark(conn, rid, "approved", "")
    return iid, rid


def _stub_ok_process(monkeypatch, verdict="ok"):
    def fake_process(rid, **_kw):
        tracker.merge_req_mark(tracker.connect(), rid,
                               "merged" if verdict == "ok" else "failed", "x")
        return verdict == "ok", "요약", verdict
    monkeypatch.setattr(merge_worker, "process", fake_process)


def test_edge_has_no_deploy_spec(monkeypatch):
    """EdgeSquare 머지는 관제소 상주 사본을 낡게 만들지 않는다 — 키가 없어야
    한다. 있으면 edge 머지마다 콘솔이 재기동된다(fail-closed 의 반대편)."""
    assert merge_worker.deploy_spec(config.merge_repo("edge")) is None
    assert merge_worker.deploy_spec(config.merge_repo("claude")) is not None


def test_deploy_runs_once_per_pass_not_per_merge(conn, monkeypatch, tmp_path):
    """FIFO 로 2건을 소진해도 배포는 한 번 — 재기동이 머지 수만큼 나면 안 된다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    i1, _ = _approve_claude(conn, "i705-a")
    i2, _ = _approve_claude(conn, "i705-b")
    _stub_ok_process(monkeypatch)
    calls = []
    monkeypatch.setattr(merge_worker, "run_deploy",
                        lambda spec: calls.append(spec["label"]) or (0, "완료"))
    out = merge_worker.drain(repo="claude")
    assert out["merged"] == 2
    assert calls == ["claude-home"], "배포는 패스당 저장소별 한 번이다"
    assert out["deploy"]["claude"]["rc"] == 0
    # 머지된 **모든** 이슈가 자기 이슈에서 배포 여부를 읽을 수 있어야 한다 —
    # #703 의 발견 경로가 그물이 아니라 사용자 질문이었다.
    for iid in (i1, i2):
        assert any(r["text"].startswith("[배포]")
                   for r in tracker.logs(conn, iid)), f"#{iid} 에 배포 줄이 없다"


def test_deploy_skipped_for_repo_without_spec(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "edge-only", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    _stub_ok_process(monkeypatch)
    calls = []
    monkeypatch.setattr(merge_worker, "run_deploy",
                        lambda spec: calls.append(spec) or (0, ""))
    out = merge_worker.drain(repo="edge")
    assert out["merged"] == 1 and calls == []
    assert "deploy" not in out


def test_deploy_not_run_when_nothing_merged(conn, monkeypatch, tmp_path):
    """충돌로 아무것도 안 들어갔으면 상주 사본은 낡지 않았다 — 안 돈다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    _approve_claude(conn, "i705-c")
    _stub_ok_process(monkeypatch, verdict="conflict")
    calls = []
    monkeypatch.setattr(merge_worker, "run_deploy",
                        lambda spec: calls.append(spec) or (0, ""))
    out = merge_worker.drain(repo="claude")
    assert out["merged"] == 0 and calls == [] and "deploy" not in out


def test_deploy_failure_does_not_halt_queue(conn, monkeypatch, tmp_path):
    """배포 실패는 머지 실패가 아니다 — 머지는 이미 끝난 사실이라 큐를 세우면
    `deploy-console` 의 유닛 드리프트 게이트가 큐의 정지 사유가 된다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid, _ = _approve_claude(conn, "i705-d")
    _stub_ok_process(monkeypatch)
    monkeypatch.setattr(merge_worker, "run_deploy",
                        lambda spec: (1, "실패: 유닛이 저장소와 다르다"))
    sent = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, t, m, kind="merge", **_kw:
                        sent.append((kind, t, m)))
    out = merge_worker.drain(repo="claude")
    assert out["merged"] == 1
    assert out.get("failed", 0) == 0, \
        "배포 실패를 머지 실패로 세면 안 된다 — 화면·tick 보고가 성사된 머지를 실패로 센다"
    assert out["stopped"] is False, "배포 사유로 큐가 서면 안 된다"
    assert merge_worker._halt_reason(conn, "claude") == ""
    assert out["deploy"]["claude"]["rc"] == 1
    assert sent and sent[0][0] == "blocked", \
        "실패 알림은 요구 종류여야 배지에 남는다(merge 는 통지라 빠진다)"
    assert "bin/deploy-console" in sent[0][2], "손으로 칠 명령이 문구에 있어야 한다"
    assert any(r["text"].startswith("[배포 실패]")
               for r in tracker.logs(conn, iid))


def test_deploy_runs_inside_the_worker_lock(conn, monkeypatch, tmp_path):
    """배포 중에는 그 저장소 락이 잡혀 있어야 한다 — 같은 저장소 워커가 배포 도중 체크아웃을 만지지 않는다.

    `deploy-console` 은 배포 사본의 `*.py` 를 파일 단위로 덮으므로 그 창에 새
    워커가 뜨면 두 버전이 섞인 채 돈다. 다른 저장소 워커까지 막는 것은 배포 락이다(이슈 #1538)."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    _approve_claude(conn, "i705-e")
    _stub_ok_process(monkeypatch)
    seen = {}
    monkeypatch.setattr(
        merge_worker, "run_deploy",
        lambda spec: seen.update(free=merge_worker.acquire_lock("claude")) or (0, ""))
    merge_worker.drain(repo="claude")
    assert seen.get("free") is None, "배포 중에 락이 풀려 있으면 안 된다"


def test_deploy_error_does_not_eat_merge_report(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    _approve_claude(conn, "i705-f")
    _stub_ok_process(monkeypatch)

    def boom(_spec):
        raise RuntimeError("예상 못 한 것")

    monkeypatch.setattr(merge_worker, "run_deploy", boom)
    out = merge_worker.drain(repo="claude")
    assert out["merged"] == 1, "배포 사고가 머지 집계를 먹으면 안 된다"
    assert "RuntimeError" in out["deploy_error"]


def test_run_deploy_uses_repo_checkout_not_deployed_copy(monkeypatch,
                                                          tmp_path):
    """`bin/` 은 배포 대상이 아니라 배포 사본에 없다 — 저장소 사본의
    스크립트를 저장소 사본 cwd 에서 쳐야 한다."""
    seen = {}

    class R:
        returncode = 0
        stdout = "완료\n"
        stderr = ""

    def fake_run(argv, **kw):
        seen["argv"], seen["cwd"], seen["timeout"] = argv, kw["cwd"], kw["timeout"]
        return R()

    monkeypatch.setattr(merge_worker.subprocess, "run", fake_run)
    spec = config.merge_repo("claude")
    spec["path"] = str(tmp_path)
    rc, tail = merge_worker.run_deploy(spec)
    assert rc == 0 and "완료" in tail
    assert seen["cwd"] == os.path.join(str(tmp_path), "tools/watchdog")
    assert seen["argv"] == [os.path.join(str(tmp_path),
                                         "tools/watchdog", "bin/deploy-console")]
    assert seen["timeout"] == 300


def test_run_deploy_honours_spec_timeout_over_the_default(monkeypatch,
                                                           tmp_path):
    """기본값 300 과 **다른** 값으로 재야 `dep.get("timeout")` 이 산다 —
    같은 값으로 재면 그 조회를 통째로 지워도 초록이다(독립 리뷰 I4)."""
    seen = {}

    class R:
        returncode = 0
        stdout = stderr = ""

    monkeypatch.setattr(merge_worker.subprocess, "run",
                        lambda a, **kw: seen.update(kw) or R())
    spec = config.merge_repo("claude")
    spec["path"] = str(tmp_path)
    spec["deploy"]["timeout"] = 777
    merge_worker.run_deploy(spec)
    assert seen["timeout"] == 777


def test_run_deploy_runs_the_command_as_a_direct_child(tmp_path):
    """배포 명령은 워커의 자식으로 돈다 — `bin/deploy-console` 은 배포 락을 쥔 프로세스가 제 조상이면 락을 다시 잡지 않으므로,
    분리 실행으로 옮기면 워커가 쥔 락을 600초 기다리다 시한에 걸린다(이슈 #20167)."""
    tools = tmp_path / "tools" / "watchdog" / "bin"
    tools.mkdir(parents=True)
    script = tools / "deploy-console"
    script.write_text('#!/bin/sh\necho "ppid=$PPID"\n')
    script.chmod(0o755)
    spec = config.merge_repo("claude")
    spec["path"] = str(tmp_path)
    rc, tail = merge_worker.run_deploy(spec)
    assert rc == 0 and tail == f"ppid={os.getpid()}", tail


def test_run_deploy_adds_the_environment_of_the_spec(tmp_path):
    (tmp_path / "d").write_text('#!/bin/sh\necho "$WD_T_ENV $HOME"\n')
    (tmp_path / "d").chmod(0o755)
    spec = {"path": str(tmp_path), "deploy": {"cmd": ["d"]}}
    assert merge_worker.run_deploy({**spec, "env": {"WD_T_ENV": "실렸다"}}) == (0, f"실렸다 {os.environ['HOME']}")
    assert merge_worker.run_deploy(spec) == (0, os.environ["HOME"])


def test_run_deploy_timeout_becomes_rc_124(monkeypatch, tmp_path):
    """상한이 존재하는 이유가 이 갈래인데 그물 밖이었다(독립 리뷰 I3).

    `subprocess.run(timeout=)` 은 직계 자식(bash)만 죽이므로 하필 `cp` 구간에서
    끊기면 배포 사본이 반쯤 덮인 채 남는다 — `deploy-console` 머리말이
    배포 집합을 한 커밋·한 실행으로 옮겨야 부분 배포가 없어진다고 선언한 그
    상태다. 최소한 사람에게는 닿아야 한다."""
    def boom(*_a, **kw):
        raise subprocess.TimeoutExpired(cmd="deploy-console",
                                        timeout=kw.get("timeout", 0))

    monkeypatch.setattr(merge_worker.subprocess, "run", boom)
    spec = config.merge_repo("claude")
    spec["path"] = str(tmp_path)
    rc, tail = merge_worker.run_deploy(spec)
    assert rc == 124 and "시간 초과" in tail


def test_run_deploy_timeout_keeps_what_the_command_said(tmp_path):
    """시한에 걸려도 그때까지의 출력이 남는다(이슈 #20767) — 이슈 로그에 실리는 마지막 줄에 두 흐름의 끝 줄이 있어 어디서 멈췄는지 읽힌다."""
    tools = tmp_path / "tools" / "watchdog" / "bin"
    tools.mkdir(parents=True)
    script = tools / "deploy-console"
    script.write_text('#!/bin/sh\necho "첫 줄"\necho "끝나기를 기다린다"\necho "주의: 낡은 것" >&2\nexec sleep 60\n')
    script.chmod(0o755)
    spec = config.merge_repo("claude")
    spec["path"] = str(tmp_path)
    spec["deploy"]["timeout"] = 2
    rc, tail = merge_worker.run_deploy(spec)
    assert rc == 124 and "첫 줄" in tail, tail
    said = merge_worker._deploy_headline(rc, tail)
    assert said.startswith("시간 초과(2초)") and "끝나기를 기다린다" in said and "낡은 것" in said, said


def test_deploy_timeout_reaches_the_person_as_blocked(conn, monkeypatch,
                                                       tmp_path):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    _approve_claude(conn, "i705-g")
    _stub_ok_process(monkeypatch)
    monkeypatch.setattr(merge_worker, "run_deploy",
                        lambda spec: (124, "시간 초과(300초) — bin/deploy-console"))
    sent = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, t, m, kind="merge", **_kw: sent.append(kind))
    out = merge_worker.drain(repo="claude")
    assert out["deploy"]["claude"]["rc"] == 124
    assert sent == ["blocked"]


def test_run_deploy_swallows_exec_failure(monkeypatch, tmp_path):
    """배포 명령이 아예 못 뜨는 것도 rc 로 접는다 — 예외가 새면 drain 이 죽는다."""
    spec = config.merge_repo("claude")
    spec["path"] = str(tmp_path)          # bin/deploy-console 이 없는 경로
    rc, tail = merge_worker.run_deploy(spec)
    assert rc != 0 and tail


def test_run_deploy_keeps_the_tail_not_the_head(monkeypatch, tmp_path):
    """실패 사유는 마지막 줄에 온다 — 머리를 남기면 갱신 목록만 보인다."""
    class R:
        returncode = 1
        stdout = "".join(f"갱신: f{i}.py\n" for i in range(300))
        stderr = "실패: /infra 가 500\n"

    monkeypatch.setattr(merge_worker.subprocess, "run", lambda *a, **k: R())
    spec = config.merge_repo("claude")
    spec["path"] = str(tmp_path)
    rc, tail = merge_worker.run_deploy(spec)
    assert rc == 1 and len(tail) <= 600 and "실패: /infra 가 500" in tail


# ── 머지 뒤 자동 push(이슈 #777) ──────────────────────────────────────────
#
# 그물의 축: ① `push.after_merge` 가 켜진 저장소만(claude 켜짐·edge 꺼짐)
# ② drain 패스당 저장소별 한 번, 배포 **뒤** ③ 머지가 0건이면 안 돈다
# ④ push 실패가 큐를 안 세우고 요구 종류 알림으로 간다 — 배포 실패·예외와
# 서로 막지 않는다 ⑤ 진짜 git 으로: 원격이 앞서 있으면 봉합(pull·merge·
# force)하지 않는다(#477 원칙).


def test_after_merge_push_is_on_for_claude_only():
    """edge push 는 팀 채널 소음이라 하루 세 번 배치가 맡는다 — 켜지면 안 된다."""
    assert merge_worker.after_merge_push(config.merge_repo("claude")) is True
    assert merge_worker.after_merge_push(config.merge_repo("edge")) is False
    assert merge_worker.after_merge_push(None) is False


def test_after_merge_push_needs_direct_how():
    """`after_merge` 만 달리고 `how` 가 direct 가 아니면 안 민다(fail-closed)."""
    spec = config.merge_repo("edge")
    spec["push"] = dict(spec["push"], after_merge=True)
    assert merge_worker.after_merge_push(spec) is False


def test_push_runs_once_per_pass_after_deploy(conn, monkeypatch, tmp_path):
    """FIFO 로 2건을 소진해도 push 는 한 번이고, 상주 사본 반영이 먼저다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    i1, _ = _approve_claude(conn, "i777-a")
    i2, _ = _approve_claude(conn, "i777-b")
    _stub_ok_process(monkeypatch)
    order = []
    monkeypatch.setattr(merge_worker, "run_deploy",
                        lambda spec: order.append("deploy") or (0, "완료"))
    monkeypatch.setattr(merge_worker, "run_push",
                        lambda spec: order.append(("push", spec["base"]))
                        or (0, "   abc..def  main -> main"))
    out = merge_worker.drain(repo="claude")
    assert out["merged"] == 2
    assert order == ["deploy", ("push", "main")], "배포 뒤 저장소당 한 번 push"
    assert out["push"]["claude"]["rc"] == 0
    # 머지된 **모든** 이슈가 자기 이슈에서 원격 반영 여부를 읽을 수 있어야 한다.
    for iid in (i1, i2):
        assert any(r["text"].startswith("[push] claude → origin/main — rc=0")
                   for r in tracker.logs(conn, iid)), f"#{iid} 에 push 줄이 없다"


def test_push_skipped_for_edge_merge(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "edge-only", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    _stub_ok_process(monkeypatch)
    calls = []
    monkeypatch.setattr(merge_worker, "run_push",
                        lambda spec: calls.append(spec) or (0, ""))
    out = merge_worker.drain(repo="edge")
    assert out["merged"] == 1 and calls == [] and "push" not in out


def test_push_not_run_when_nothing_merged(conn, monkeypatch, tmp_path):
    """충돌로 아무것도 안 들어갔으면 올릴 머지도 없다 — 안 돈다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    _approve_claude(conn, "i777-c")
    _stub_ok_process(monkeypatch, verdict="conflict")
    calls = []
    monkeypatch.setattr(merge_worker, "run_push",
                        lambda spec: calls.append(spec) or (0, ""))
    out = merge_worker.drain(repo="claude")
    assert out["merged"] == 0 and calls == [] and "push" not in out


def test_push_failure_does_not_halt_queue(conn, monkeypatch, tmp_path):
    """push 실패는 머지 실패가 아니다 — 큐를 안 세우고 요구 종류로 한 번 알린다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid, _ = _approve_claude(conn, "i777-d")
    _stub_ok_process(monkeypatch)
    monkeypatch.setattr(merge_worker, "run_deploy", lambda spec: (0, "완료"))
    monkeypatch.setattr(
        merge_worker, "run_push",
        lambda spec: (1, " ! [rejected]        main -> main (fetch first)"))
    sent = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, t, m, kind="merge", **_kw:
                        sent.append((kind, t, m)))
    out = merge_worker.drain(repo="claude")
    assert out["merged"] == 1 and out.get("failed", 0) == 0
    assert out["stopped"] is False, "push 사유로 큐가 서면 안 된다"
    assert merge_worker._halt_reason(conn, "claude") == ""
    assert out["push"]["claude"]["rc"] == 1
    assert [k for k, _t, _m in sent] == ["blocked"], \
        "실패 알림은 한 건이고 요구 종류여야 배지에 남는다"
    assert "/merge 의 push" in sent[0][2], "사람이 칠 길이 문구에 있어야 한다"
    assert "rejected" in sent[0][2], "git 이 거절한 말이 그대로 실려야 한다"
    assert any(r["text"].startswith("[push 실패] claude")
               for r in tracker.logs(conn, iid))


def test_push_runs_even_when_deploy_fails(conn, monkeypatch, tmp_path):
    """상주 사본 반영과 원격에 올리는 것은 별개다 — 배포 실패가 push 를 막지 않는다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    _approve_claude(conn, "i777-e")
    _stub_ok_process(monkeypatch)
    monkeypatch.setattr(merge_worker, "run_deploy",
                        lambda spec: (1, "실패: 유닛이 저장소와 다르다"))
    calls = []
    monkeypatch.setattr(merge_worker, "run_push",
                        lambda spec: calls.append(spec["label"]) or (0, ""))
    out = merge_worker.drain(repo="claude")
    assert out["deploy"]["claude"]["rc"] == 1
    assert calls == ["claude-home"]


def test_push_runs_even_when_deploy_raises(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    _approve_claude(conn, "i777-f")
    _stub_ok_process(monkeypatch)

    def boom(_spec):
        raise RuntimeError("예상 못 한 것")

    calls = []
    monkeypatch.setattr(merge_worker, "run_deploy", boom)
    monkeypatch.setattr(merge_worker, "run_push",
                        lambda spec: calls.append(1) or (0, ""))
    out = merge_worker.drain(repo="claude")
    assert "RuntimeError" in out["deploy_error"] and calls == [1]


def test_push_error_does_not_eat_merge_report(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    _approve_claude(conn, "i777-g")
    _stub_ok_process(monkeypatch)

    def boom(_spec):
        raise RuntimeError("예상 못 한 것")

    monkeypatch.setattr(merge_worker, "run_deploy", lambda spec: (0, ""))
    monkeypatch.setattr(merge_worker, "run_push", boom)
    out = merge_worker.drain(repo="claude")
    assert out["merged"] == 1, "push 사고가 머지 집계를 먹으면 안 된다"
    assert "RuntimeError" in out["push_error"]


@pytest.mark.parametrize("key, note", [
    ("edge", "push 는 배치 규칙대로"),
    ("claude", "push 는 이 패스 끝에 자동(origin)"),
])
def test_merge_log_names_the_push_route(conn, repo, monkeypatch, key, note):
    """[머지 완료] 줄이 "배치 규칙대로" 로 박혀 있으면 머지 뒤 곧장 미는
    저장소에서 거짓말이 된다 — 저장소 축으로 갈라 적는다."""
    base = config.merge_repo(key)["base"]
    if base != "develop":
        # 사전 점검이 "메인 체크아웃은 base 에 있어야 한다" 를 요구한다.
        _sh(repo, "checkout", "-q", "-b", base, "develop")
    use_repo(monkeypatch, repo, key)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록", repo=key)
    tracker.merge_req_mark(conn, rid, "approved", "")
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda *a: (True, "게이트 초록(종료코드 0)"))
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", summary
    line = next(r["text"] for r in tracker.logs(conn, iid)
                if r["text"].startswith("[머지 완료]"))
    assert line.endswith(note)


def _origin_and_work(tmp_path):
    """원격(bare) 하나와 그 작업 클론 — claude-home 처럼 base 는 main."""
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    _sh(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    _sh(tmp_path, "clone", "-q", str(origin), str(work))
    _sh(work, "symbolic-ref", "HEAD", "refs/heads/main")
    _sh(work, "config", "user.email", "t@t")
    _sh(work, "config", "user.name", "t")
    (work / "a.txt").write_text("base\n")
    _sh(work, "add", "."); _sh(work, "commit", "-q", "-m", "base")
    _sh(work, "push", "-q", "origin", "main")
    return origin, work


def _commit(repo, name, body):
    (repo / name).write_text(body)
    _sh(repo, "add", "."); _sh(repo, "commit", "-q", "-m", name)


def test_run_push_moves_origin_for_real(tmp_path):
    """진짜 git 으로 — 로컬 base 의 머지 커밋이 원격 base 까지 간다."""
    origin, work = _origin_and_work(tmp_path)
    _commit(work, "m.txt", "merged\n")
    spec = config.merge_repo("claude")
    spec["path"] = str(work)
    rc, tail = _REAL_RUN_PUSH(spec)
    assert rc == 0, tail
    assert _sh(origin, "rev-parse", "main") == _sh(work, "rev-parse", "main")


def test_run_push_never_reconciles_a_non_fast_forward(tmp_path):
    """원격이 앞서 있으면 git 이 거절한 말을 돌려주고 끝난다 — pull·merge·force
    로 봉합하지 않는다. auto-sync 가 수시로 커밋하는 저장소라 조용한 자동
    병합은 사람이 못 본 충돌 해결을 만든다(#477)."""
    origin, work = _origin_and_work(tmp_path)
    other = tmp_path / "other"
    _sh(tmp_path, "clone", "-q", str(origin), str(other))
    _sh(other, "config", "user.email", "o@o")
    _sh(other, "config", "user.name", "o")
    _commit(other, "o.txt", "다른 기기\n")
    _sh(other, "push", "-q", "origin", "main")
    _commit(work, "m.txt", "merged\n")
    local_before = _sh(work, "rev-parse", "main")
    origin_before = _sh(origin, "rev-parse", "main")
    spec = config.merge_repo("claude")
    spec["path"] = str(work)
    rc, tail = _REAL_RUN_PUSH(spec)
    assert rc != 0 and "rejected" in tail, tail
    assert _sh(work, "rev-parse", "main") == local_before, \
        "로컬에 병합 커밋이 생기면 안 된다(pull·merge 금지)"
    assert _sh(origin, "rev-parse", "main") == origin_before, \
        "원격을 덮으면 안 된다(force 금지)"


def test_run_push_is_unattended_and_bounded(monkeypatch):
    """무인 실행이라 인증 프롬프트에 매달리지 않고, 상한 안에서 끝난다."""
    seen = {}

    class R:
        returncode = 0
        stdout = ""
        stderr = "  \n"

    def fake_run(argv, **kw):
        seen.update(argv=argv, env=kw.get("env"), timeout=kw.get("timeout"))
        return R()

    monkeypatch.setattr(merge_worker.subprocess, "run", fake_run)
    rc, tail = _REAL_RUN_PUSH(config.merge_repo("claude"))
    assert (rc, tail) == (0, "출력 없음"), "빈 출력을 그대로 올리면 '됐다는 건가' 가 된다"
    assert seen["argv"][-3:] == ["push", "origin", "main"]
    assert seen["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert seen["timeout"] == merge_worker.PUSH_TIMEOUT_SEC


def test_run_push_timeout_becomes_rc_124(monkeypatch):
    def fake_run(*_a, **_k):
        raise subprocess.TimeoutExpired(cmd="git push", timeout=1)

    monkeypatch.setattr(merge_worker.subprocess, "run", fake_run)
    rc, tail = _REAL_RUN_PUSH(config.merge_repo("claude"))
    assert rc == 124 and "시간 초과" in tail


# ── #705 이연 Minor 4건(이슈 #708) ─────────────────────────────────────────
#
# 그물의 축: ① 워커 유닛 기동 실패의 사유가 journal 에 남는다(침묵이 0번
# 라이브 판정의 사각이었다) ② 성공한 배포의 이슈 로그 한 줄이 stdout 요약으로
# 끝나고 stderr 경고는 건수로 붙는다 ③ 배포·push 실패 알림이 그 패스의 머지
# 전부를 이름으로 든다 ④ 워커 transient 유닛에 런타임 상한이 있다.


def test_spawn_worker_failure_reason_reaches_stderr(monkeypatch, capsys):
    """`capture_output` 이 삼킨 stderr 를 버리면 기동 실패가 침묵이 된다 —
    콘솔의 stderr 는 console.service journal 로 간다."""
    class _P:
        returncode = 1
        stdout = ""
        stderr = "Failed to connect to bus: No medium found\n"

    monkeypatch.setattr(merge_queue, "spawn_worker", _REAL_SPAWN_WORKER)
    monkeypatch.setattr(merge_queue.subprocess, "run", lambda a, **kw: _P())
    assert merge_queue.spawn_worker("edge") is False
    err = capsys.readouterr().err
    assert "rc=1" in err and "No medium found" in err, err


def test_spawn_worker_exec_failure_reason_reaches_stderr(monkeypatch, capsys):
    """`systemd-run` 자체가 없거나 30초에 걸려도 같은 자리에 사유가 남는다."""
    def boom(a, **kw):
        raise FileNotFoundError(2, "No such file or directory", "systemd-run")

    monkeypatch.setattr(merge_queue, "spawn_worker", _REAL_SPAWN_WORKER)
    monkeypatch.setattr(merge_queue.subprocess, "run", boom)
    assert merge_queue.spawn_worker("edge") is False
    assert "FileNotFoundError" in capsys.readouterr().err


def test_spawn_worker_success_is_silent(monkeypatch, capsys):
    """정상 기동마다 journal 에 줄을 남기면 실패 줄이 묻힌다."""
    class _P:
        returncode = 0
        stdout = ""
        stderr = "Running as unit: run-p1-i2.service\n"

    monkeypatch.setattr(merge_queue, "spawn_worker", _REAL_SPAWN_WORKER)
    monkeypatch.setattr(merge_queue.subprocess, "run", lambda a, **kw: _P())
    assert merge_queue.spawn_worker("edge") is True
    assert capsys.readouterr().err == ""


def test_spawn_worker_caps_unit_runtime(monkeypatch):
    """걸린 워커가 무한히 남지 않게 유닛 자체에 상한을 단다 — 값은
    `systemd/merge-worker.service.in` 의 `TimeoutStartSec` 과 같아야 두 진입점의
    안전망이 갈리지 않는다."""
    calls = []

    class _P:
        returncode = 0
        stdout = stderr = ""

    monkeypatch.setattr(merge_queue, "spawn_worker", _REAL_SPAWN_WORKER)
    monkeypatch.setattr(merge_queue.subprocess, "run",
                        lambda a, **kw: calls.append(a) or _P())
    merge_queue.spawn_worker("edge")
    argv = calls[0]
    opts = argv[:argv.index("--")]
    prop = f"--property=RuntimeMaxSec={merge_queue.WORKER_RUNTIME_MAX}"
    assert prop in opts, opts
    unit = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "systemd", "merge-worker.service.in")
    with open(unit, encoding="utf-8") as f:
        assert f"TimeoutStartSec={merge_queue.WORKER_RUNTIME_MAX}\n" in f.read()


def _deploy_proc(monkeypatch, rc, stdout, stderr):
    class R:
        returncode = rc

    R.stdout, R.stderr = stdout, stderr
    monkeypatch.setattr(merge_worker.subprocess, "run", lambda *a, **k: R())


def test_big_deploy_keeps_the_warning_and_leads_with_the_summary(monkeypatch,
                                                                  tmp_path):
    """`갱신:` 줄이 많은 큰 배포에서도 stderr 경고가 꼬리에 남고, 이슈 로그
    한 줄은 stdout 요약으로 시작한다. stderr 를 앞에 두면 꼬리 자르기에 경고가
    먼저 잘린다(리뷰가 짚은 반대쪽 회귀 — 머지 한 번에 .py 41개도 실측됐다)."""
    _deploy_proc(monkeypatch, 0,
                 "".join(f"갱신: module_{i:02d}.py\n" for i in range(40))
                 + "배포 완료 — 모듈 102개+assets, console.service 재시작\n",
                 "주의: 배포 사본에만 있음 — devshell.py, 지우지 않는다\n")
    spec = config.merge_repo("claude")
    spec["path"] = str(tmp_path)
    rc, tail = merge_worker.run_deploy(spec)
    assert rc == 0 and "주의: 배포 사본에만 있음" in tail, "경고를 버리면 안 된다"
    line = merge_worker._deploy_headline(rc, tail)
    assert line.startswith("배포 완료 — 모듈 102개"), line
    assert "주의 1건 — 배포 사본에만 있음" in line, line


def test_deploy_headline_failure_and_warning_only_keep_the_last_line():
    assert merge_worker._deploy_headline(1, "갱신: a.py\n실패: x") == "실패: x"
    # 요약 없이 경고뿐이면 옛 모양 그대로 — 같은 말을 두 번 싣지 않는다.
    assert merge_worker._deploy_headline(0, "주의: y") == "주의: y"
    assert merge_worker._deploy_headline(0, "") == ""


def test_deploy_log_line_leads_with_success_and_counts_warnings(conn, monkeypatch,
                                                                 tmp_path):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid, _ = _approve_claude(conn, "i708-a")
    _stub_ok_process(monkeypatch)
    monkeypatch.setattr(merge_worker, "run_deploy", lambda spec: (
        0, "갱신: a.py\n배포 완료 — 모듈 3개\n주의: 배포 사본에만 있음 — devshell.py"))
    merge_worker.drain(repo="claude")
    line = next(r["text"] for r in tracker.logs(conn, iid)
                if r["text"].startswith("[배포]"))
    assert line.startswith("[배포] claude — rc=0 · 배포 완료 — 모듈 3개"), line
    assert "주의 1건" in line and "devshell.py" in line, line


def test_deploy_log_line_without_warnings_has_no_warning_suffix(conn, monkeypatch,
                                                                 tmp_path):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid, _ = _approve_claude(conn, "i708-b")
    _stub_ok_process(monkeypatch)
    monkeypatch.setattr(merge_worker, "run_deploy",
                        lambda spec: (0, "갱신: a.py\n변경 없음 — 복사·재시작 생략"))
    merge_worker.drain(repo="claude")
    lines = [r["text"] for r in tracker.logs(conn, iid)
             if r["text"].startswith("[배포]")]
    assert lines == ["[배포] claude — rc=0 · 변경 없음 — 복사·재시작 생략"], lines


def test_deploy_failure_alert_names_every_merged_issue(conn, monkeypatch, tmp_path):
    """배포 실패는 그 패스 머지 전부의 공통 사건이다 — 알림은 한 건(사람이 칠
    명령이 하나다)이되 어느 이슈들의 머지인지를 전부 든다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iids = [_approve_claude(conn, f"i708-c{i}")[0] for i in range(3)]
    _stub_ok_process(monkeypatch)
    monkeypatch.setattr(merge_worker, "run_deploy",
                        lambda spec: (1, "실패: 유닛이 저장소와 다르다"))
    monkeypatch.setattr(merge_worker, "run_push", lambda spec: (0, "ok"))
    sent = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, t, m, kind="merge", **_kw: sent.append((t, m)))
    merge_worker.drain(repo="claude")
    deploy = [m for t, m in sent if t.startswith("배포 실패")]
    assert len(deploy) == 1, sent
    for iid in iids:
        assert f"#{iid}" in deploy[0], (iid, deploy[0])


def test_push_failure_alert_names_every_merged_issue(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iids = [_approve_claude(conn, f"i708-d{i}")[0] for i in range(2)]
    _stub_ok_process(monkeypatch)
    monkeypatch.setattr(merge_worker, "run_deploy", lambda spec: (0, "완료"))
    monkeypatch.setattr(merge_worker, "run_push",
                        lambda spec: (1, "! [rejected] main -> main (fetch first)"))
    sent = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, t, m, kind="merge", **_kw: sent.append((t, m)))
    merge_worker.drain(repo="claude")
    push = [m for t, m in sent if t.startswith("push 실패")]
    assert len(push) == 1, sent
    for iid in iids:
        assert f"#{iid}" in push[0], (iid, push[0])


def test_failure_alert_keeps_the_end_of_the_tail_within_the_body_cap():
    """머지가 많아 번호가 길어져도 꼬리의 **끝**(「고치기: …」)은 본문 상한 안에
    남는다 — `_notify` 가 앞에서부터 자르므로 끝이 먼저 잘린다."""
    rows = [{"issue_id": i} for i in range(711, 719)]
    tail = "갱신: a.py\n" * 20 + "      고치기: cp x ~/bin/subexec-claude-run"
    msg = merge_worker._with_tail(
        f"claude 머지 8건({merge_worker._merged_issue_refs(rows)})은 됐지만 "
        f"상주 사본 반영이 rc=1 로 실패했다 — 큐는 안 세웠다. 직접: bin/deploy-console · ",
        tail)
    assert len(msg) <= merge_worker.NOTIFY_BODY_MAX
    assert msg.endswith("고치기: cp x ~/bin/subexec-claude-run")
    assert "#715 외 3건" in msg


@pytest.mark.parametrize("state", ["broken", "off"])
def test_unseen_api_session_keeps_worktree(conn, request, tmp_path, monkeypatch, state):
    """켠 구동기가 깨져 있으면 그 이슈의 API 세션이 살았는지 모른다 — 지우지 않는다(이슈 #20632). 빼거나 끈 관제소는 종전대로."""
    iid, row, wt = _landed_worktree(conn, tmp_path, monkeypatch)
    conn.execute("UPDATE issue_session SET driver='api' WHERE issue_id=?", (iid,))
    conn.commit()
    _registry(monkeypatch, [])
    if state == "off":
        assert merge_worker.archive_after_merge(conn, row, "abc1234") == "removed"
        return
    helpers.broken_driver(monkeypatch, tmp_path)
    assert merge_worker.archive_after_merge(conn, row, "abc1234") == "kept: 세션 확인 실패"
    assert wt.exists()
    assert any("세션 확인 실패" in l["text"] and "부서짐" in l["text"] for l in tracker.logs(conn, iid))
