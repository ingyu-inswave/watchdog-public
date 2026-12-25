"""원장 읽기(이슈 #1024 spec 5.4·5.5) — SDD 진척 파일·인계 문서 표·git 인계 기록·사본·조정 원장."""
import os
import sqlite3
import subprocess

import pytest

import config
import tracker
import workledger

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "handoff")


def _fx(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def _sh(repo, *args, env=None):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                       timeout=30, env=env)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


# ── 인계 문서 표 ──
def test_handoff_987_real_table():
    lg = workledger.parse_handoff(_fx("987-ee1af97f17.md"), file="HANDOFF.md")
    assert [t.key for t in lg.tasks] == ["1~3", "4", "5", "6", "7", "8"]
    assert [t.state for t in lg.tasks] == ["d", "d", "d", "d", "t", "t"]
    assert lg.bad == ()                       # 뒤의 「| 항목 | K… |」 표는 태스크가 아니다


def test_handoff_905_bare_symbols():
    lg = workledger.parse_handoff(_fx("905-f6e7b0ebf5.md"))
    assert len(lg.tasks) == 10 and [t.state for t in lg.tasks[:3]] == ["d", "d", "d"]
    assert lg.tasks[-1].key == "12" and lg.tasks[-1].state == "t"


def test_handoff_1003_two_versions_parse():
    a = workledger.parse_handoff(_fx("1003-474817b5a.md"))
    b = workledger.parse_handoff(_fx("1003-c0425298c.md"))
    assert len(a.tasks) == 8 and len(b.tasks) == 8
    assert [t.key for t in b.tasks][3] == "정리 1/2"


def test_handoff_unknown_symbol_and_short_row_are_bad():
    text = ("| # | 태스크 | 상태 | 근거 |\n|---|---|---|---|\n"
            "| 1 | 하나 | ✅ 완료 | x |\n| 2 | 둘 | ❓ 모름 | y |\n| 3 | 셋 |\n")
    lg = workledger.parse_handoff(text, file="HANDOFF.md")
    assert [t.key for t in lg.tasks] == ["1"]
    assert [(f, n) for f, n, _ in lg.bad] == [("HANDOFF.md", 4), ("HANDOFF.md", 5)]


def test_handoff_without_table_is_empty():
    assert workledger.parse_handoff("# 인계\n표 없음\n") == workledger.Ledger((), (), "handoff")


def test_mark_mid_within_a_round():
    v1 = workledger.parse_handoff("| # | 태스크 | 상태 | x |\n|---|---|---|---|\n| 1 | a | ✅ | |\n| 2 | b | ⬜ | |\n")
    v2 = workledger.parse_handoff("| # | 태스크 | 상태 | x |\n|---|---|---|---|\n| 1 | a | ✅ | |\n"
                                  "| 정리 1/2 | 리뷰 미룸 | ✅ | |\n| 2 | b | 🔶 | |\n")
    got = workledger.mark_mid(v1, v2)
    assert [(t.key, t.mid, t.state) for t in got.tasks] == [("1", False, "d"), ("정리 1/2", True, "d"),
                                                          ("2", False, "c")]


# ── SDD 진척 파일 ──
SDD = """# SDD ledger — plan: tools/watchdog/plans/x.md (판 G, 이슈 #7)
Task 0: complete (2f3cd697e 펼침)
Preflight: 순서 1·2
- **Task 1: complete (commits ee463e9221..2b119208fc, review clean)**
Task 2: dispatched (BASE 16dcdba97)
Task 8 fix round 1: complete
Task 5 리뷰 중
"""
PLAN = "### Task 1: 자리\n### Task 2: 화면\n### Task 3: 문서\n### Task 8: 정리\n"


def test_sdd_states_and_names():
    lg = workledger.parse_sdd(SDD, PLAN, file="progress.md")
    by = {t.key: t for t in lg.tasks}
    assert lg.plan == "tools/watchdog/plans/x.md"
    assert by["1"].state == "d" and by["1"].commit == "2b119208fc" and by["1"].name == "자리"
    assert by["2"].state == "c" and by["3"].state == "t" and by["3"].name == "문서"
    assert by["8"].state == "c"               # 재시도 줄은 태스크 8 의 언급이지 완료가 아니다
    assert by["0"].state == "d"               # plan 에 없는 태스크도 줄로 남는다(이름은 「Task 0」)
    assert [(n, txt) for _f, n, txt in lg.bad] == [(7, "Task 5 리뷰 중")]


def test_sdd_without_plan_text_uses_task_numbers():
    lg = workledger.parse_sdd(SDD, "")
    assert {t.key: t.name for t in lg.tasks}["2"] == "Task 2"


# ── git 인계 기록 ──
@pytest.fixture
def handoff_repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "main")
    _sh(r, "config", "user.email", "t@t"); _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("a\n"); _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "checkout", "-b", "feat")
    (r / "HANDOFF.md").write_text("| # | 태스크 | 상태 | x |\n|---|---|---|---|\n| 1 | a | ⬜ | |\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "[#7] 인계 문서 — 절단")
    (r / "HANDOFF.md").write_text("| # | 태스크 | 상태 | x |\n|---|---|---|---|\n| 1 | a | ✅ | |\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "[#70] 남의 인계")
    _sh(r, "rm", "-q", "HANDOFF.md"); _sh(r, "commit", "-m", "[#7] 인계문 삭제")
    _sh(r, "checkout", "main"); _sh(r, "merge", "--no-ff", "-m", "merge feat", "feat")
    return r


def test_handoff_versions_full_history_and_issue_filter(handoff_repo):
    got = workledger.handoff_versions(str(handoff_repo), "main", 7)
    assert len(got) == 1                      # [#70] 은 남의 것, 삭제 커밋은 판이 없다
    sha, at, text = got[0]
    assert "| 1 | a | ⬜ |" in text and len(at) == 19


def test_handoffs_a_box_wrote_do_not_stand_in_an_issue(handoff_repo):
    """API 구동기가 상자에서 가져온 판이다(이슈 #20643). 제목은 상자가 지은 글이라 남의 이슈 번호를 적을 수 있다. 사람이 만든 `api/login` 은 남는다."""
    def save(ref, text):
        (handoff_repo / "HANDOFF.md").write_text(text)
        _sh(handoff_repo, "add", "HANDOFF.md")
        tree = _sh(handoff_repo, "write-tree").strip()
        sha = _sh(handoff_repo, "commit-tree", tree, "-p", "HEAD", "-m", "[#7] 인계").strip()
        _sh(handoff_repo, "update-ref", ref, sha)
    save("refs/handoff/api/0123abcd/feat", "상자가 쓴 판")
    save("refs/handoff/api/login", "사람이 쓴 판")
    texts = [t for _s, _a, t in workledger.handoff_versions(str(handoff_repo), "main", 7)]
    assert "사람이 쓴 판" in texts and "상자가 쓴 판" not in texts and len(texts) == 2


def test_handoff_versions_git_failure_raises(tmp_path):
    with pytest.raises(workledger.GitError):
        workledger.handoff_versions(str(tmp_path / "없는 저장소"), "main", 7)


def _count_git(monkeypatch):
    calls = []
    real = workledger._git

    def spy(repo, *args):
        calls.append(args[0])
        return real(repo, *args)
    monkeypatch.setattr(workledger, "_git", spy)
    return calls


def test_handoff_log_is_read_once_per_base_commit(handoff_repo, monkeypatch):
    """목록 첫 조립은 회차마다 이 함수를 부른다 — 같은 base 커밋이면 `git log` 는 한 번(spec 6.2·6.4)."""
    calls = _count_git(monkeypatch)
    workledger.handoff_versions(str(handoff_repo), "main", 7)
    workledger.handoff_versions(str(handoff_repo), "main", 70)
    assert calls.count("log") == 1


def test_handoff_log_rereads_when_base_moves(handoff_repo, monkeypatch):
    r = handoff_repo
    assert len(workledger.handoff_versions(str(r), "main", 7)) == 1
    (r / "HANDOFF.md").write_text("| # | 태스크 | 상태 | x |\n|---|---|---|---|\n| 1 | b | ⬜ | |\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "[#7] 인계 문서 — 둘째")
    got = workledger.handoff_versions(str(r), "main", 7)
    assert len(got) == 2 and "| 1 | b | ⬜ |" in got[-1][2]


def test_handoff_log_failure_is_not_cached(handoff_repo, monkeypatch):
    real = workledger._git
    fail = {"log": True}

    def flaky(repo, *args):
        if args[0] == "log" and fail["log"]:
            raise workledger.GitError("시간 초과")
        return real(repo, *args)
    monkeypatch.setattr(workledger, "_git", flaky)
    with pytest.raises(workledger.GitError):
        workledger.handoff_versions(str(handoff_repo), "main", 7)
    fail["log"] = False
    assert len(workledger.handoff_versions(str(handoff_repo), "main", 7)) == 1


def test_handoff_show_failure_is_not_deleted_file(handoff_repo, monkeypatch):
    """`git show <sha>:HANDOFF.md` 가 시간 초과 등으로 실패하면 「그 커밋이 판을 지웠다」가 아니다 —
    GitError 로 올려 회차가 notes 를 갖고 영구 캐시되지 않게 한다(spec 7). 지운 커밋만 조용히 건너뛴다."""
    real = workledger._git
    fail = {"show": True}

    def flaky(repo, *args):
        if args[0] == "show" and fail["show"]:
            raise workledger.GitError("TimeoutExpired: 시간 초과")
        return real(repo, *args)
    monkeypatch.setattr(workledger, "_git", flaky)
    with pytest.raises(workledger.GitError):
        workledger.handoff_versions(str(handoff_repo), "main", 7)
    fail["show"] = False
    assert len(workledger.handoff_versions(str(handoff_repo), "main", 7)) == 1   # 실패는 기억하지 않았다


# ── 인계 스냅숏 ref(이슈 #1136) — refs/handoff/<브랜치> 사슬, 브랜치에 커밋하지 않는다 ──
def _gin(repo, args, inp="", env=None):
    p = subprocess.run(["git", "-C", str(repo), *args], input=inp, capture_output=True, text=True,
                       timeout=30, env=env)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _when(iso):
    return {**os.environ, "GIT_COMMITTER_DATE": iso, "GIT_AUTHOR_DATE": iso,
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t"}


def _snap(repo, branch, text, subject, at):
    """계약의 판 하나 — 나무에 HANDOFF.md 하나, 첫 판은 부모 하나(브랜치 HEAD), 그 뒤는 (앞 판, 브랜치 HEAD)."""
    ref = f"refs/handoff/{branch}"
    blob = _gin(repo, ["hash-object", "-w", "--stdin"], text)
    tree = _gin(repo, ["mktree"], f"100644 blob {blob}\tHANDOFF.md\n")
    head = _gin(repo, ["rev-parse", branch])
    old = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "-q", ref],
                         capture_output=True, text=True).stdout.strip()
    parents = (["-p", old] if old else []) + ["-p", head]
    sha = _gin(repo, ["commit-tree", tree, *parents, "-m", subject], env=_when(at))
    _gin(repo, ["update-ref", "-m", "handoff save", ref, sha, old or "0" * 40])
    return sha


def _table(state, name="a"):
    return f"| # | 태스크 | 상태 | x |\n|---|---|---|---|\n| 1 | {name} | {state} | |\n"


@pytest.fixture
def ref_repo(tmp_path):
    """HANDOFF.md 를 한 번도 커밋하지 않은 브랜치 — 판은 refs/handoff/feat 에만 있다."""
    r = tmp_path / "refrepo"
    r.mkdir()
    _sh(r, "init", "-b", "main")
    _sh(r, "config", "user.email", "t@t"); _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("a\n"); _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "branch", "feat")
    return r


def test_handoff_versions_reads_ref_snapshots_only(ref_repo):
    r = ref_repo
    s1 = _snap(r, "feat", _table("⬜"), "[#7] 인계: 첫 판", "2026-10-12T10:00:00+09:00")
    _snap(r, "feat", _table("🔶"), "[#70] 인계: 남의 판", "2026-10-12T10:30:00+09:00")
    s3 = _snap(r, "feat", _table("✅"), "[#7] 인계: 셋째 판", "2026-10-12T11:00:00+09:00")
    got = workledger.handoff_versions(str(r), "main", 7)
    assert [g[0] for g in got] == [s1, s3]                    # [#70] 판은 거른다
    assert [g[1] for g in got] == ["2026-10-12T10:00:00", "2026-10-12T11:00:00"]
    assert "| 1 | a | ⬜ |" in got[0][2] and "| 1 | a | ✅ |" in got[1][2]
    (other,) = workledger.handoff_versions(str(r), "main", 70)
    assert "| 1 | a | 🔶 |" in other[2]


def test_ref_walk_never_descends_into_branch_commits(ref_repo):
    """옛 방식 인계 커밋이 브랜치에 있고 그 위에 판이 쌓였다 — ref 사슬은 첫 판(부모 하나)에서 멈춘다.
    브랜치 커밋은 base 에서 닿을 때(머지 뒤)만 옛 경로로 한 번 세고, 그 전에는 세지 않는다."""
    r = ref_repo
    _sh(r, "checkout", "-q", "feat")
    (r / "HANDOFF.md").write_text(_table("⬜", "옛"))
    _gin(r, ["add", "HANDOFF.md"])
    _gin(r, ["commit", "-q", "-m", "[#7] 인계 문서 — 옛 방식"], env=_when("2026-10-12T09:00:00+09:00"))
    legacy = _gin(r, ["rev-parse", "HEAD"])
    s1 = _snap(r, "feat", _table("🔶"), "[#7] 인계: 첫 판", "2026-10-12T10:00:00+09:00")
    s2 = _snap(r, "feat", _table("✅"), "[#7] 인계: 둘째 판", "2026-10-12T11:00:00+09:00")
    assert [g[0] for g in workledger.handoff_versions(str(r), "main", 7)] == [s1, s2]
    _sh(r, "checkout", "-q", "main")
    _gin(r, ["merge", "-q", "--no-ff", "-m", "merge feat", "feat"], env=_when("2026-10-12T12:00:00+09:00"))
    got = workledger.handoff_versions(str(r), "main", 7)
    assert [g[0] for g in got] == [legacy, s1, s2]           # 옛 판 + ref 판, 겹침 없이 시각 순
    assert "| 1 | 옛 | ⬜ |" in got[0][2]


def test_ref_and_legacy_same_sha_counted_once(ref_repo, monkeypatch):
    """두 원천이 같은 커밋을 내면(이론상) 한 번만 센다 — SHA 로 겹침을 지운다."""
    r = ref_repo
    s1 = _snap(r, "feat", _table("⬜"), "[#7] 인계: 첫 판", "2026-10-12T10:00:00+09:00")
    real = workledger._git

    def dup(repo, *args):
        out = real(repo, *args)
        if args[0] == "log" and "--full-history" in args:
            out += f"{s1}\t2026-10-12T10:00:00+09:00\t[#7] 인계: 첫 판\n"
        return out
    monkeypatch.setattr(workledger, "_git", dup)
    assert [g[0] for g in workledger.handoff_versions(str(r), "main", 7)] == [s1]


def test_new_snapshot_invalidates_memo(ref_repo, monkeypatch):
    """base 가 그대로여도 ref 끝이 바뀌면(새 판) 다시 읽는다. 바뀌지 않았으면 log 를 다시 돌리지 않는다."""
    r = ref_repo
    _snap(r, "feat", _table("⬜"), "[#7] 인계: 첫 판", "2026-10-12T10:00:00+09:00")
    calls = _count_git(monkeypatch)
    assert len(workledger.handoff_versions(str(r), "main", 7)) == 1
    assert len(workledger.handoff_versions(str(r), "main", 7)) == 1
    assert calls.count("log") == 2                            # ref 사슬 1 + 옛 경로 1, 두 번째 부름은 기억
    _snap(r, "feat", _table("✅"), "[#7] 인계: 둘째 판", "2026-10-12T11:00:00+09:00")
    got = workledger.handoff_versions(str(r), "main", 7)
    assert len(got) == 2 and "| 1 | a | ✅ |" in got[-1][2]
    assert calls.count("log") == 4


def test_snapshot_walk_is_bounded(ref_repo, monkeypatch):
    r = ref_repo
    for i in range(4):
        _snap(r, "feat", _table("⬜", f"n{i}"), "[#7] 인계: 판", f"2026-10-12T1{i}:00:00+09:00")
    monkeypatch.setattr(workledger, "SNAPSHOT_WALK_MAX", 2)
    got = workledger.handoff_versions(str(r), "main", 7)
    assert [g[2].split("| 1 | ")[1][:2] for g in got] == ["n2", "n3"]   # 끝에서 두 판만


def test_snapshot_chain_reads_in_chunks_and_reuses_cached_tail(ref_repo, monkeypatch):
    """사슬은 조각(SNAPSHOT_CHUNK)으로 끊어 읽고, 끝 sha 캐시를 이어 쓴다 — 새 판 하나면 ref 쪽 log 는 한 번(리뷰 Important 3)."""
    r = ref_repo
    monkeypatch.setattr(workledger, "SNAPSHOT_CHUNK", 2)
    for i in range(5):
        _snap(r, "feat", _table("⬜", f"n{i}"), "[#7] 인계: 판", f"2026-10-12T1{i}:00:00+09:00")
    got = workledger.handoff_versions(str(r), "main", 7)
    assert [g[2].split("| 1 | ")[1][:2] for g in got] == ["n0", "n1", "n2", "n3", "n4"]
    _snap(r, "feat", _table("✅", "n5"), "[#7] 인계: 판", "2026-10-12T15:00:00+09:00")
    seen = []
    real = workledger._git

    def spy(repo, *args):
        if args[0] == "log" and "--first-parent" in args:
            seen.append(args)
        return real(repo, *args)
    monkeypatch.setattr(workledger, "_git", spy)
    got = workledger.handoff_versions(str(r), "main", 7)
    assert [g[2].split("| 1 | ")[1][:2] for g in got] == ["n0", "n1", "n2", "n3", "n4", "n5"]
    assert len(seen) == 1                     # 새 끝 → 앞 판은 캐시에서 이었다


def test_broken_snapshot_ref_does_not_hide_other_versions(ref_repo, monkeypatch):
    """ref 하나를 못 읽어도 다른 ref 의 판은 나온다 — 그 결과는 기억하지 않아 다음 부름이 다시 읽는다."""
    r = ref_repo
    _snap(r, "feat", _table("⬜"), "[#7] 인계: 판", "2026-10-12T10:00:00+09:00")
    _gin(r, ["branch", "other"])
    _snap(r, "other", _table("✅"), "[#7] 인계: 다른 판", "2026-10-12T11:00:00+09:00")
    real = workledger._snapshot_lines
    other_tip = _gin(r, ["rev-parse", "refs/handoff/other"], "").strip()

    def flaky(repo, tip):
        if tip == other_tip:
            raise workledger.GitError("깨진 객체")
        return real(repo, tip)
    monkeypatch.setattr(workledger, "_snapshot_lines", flaky)
    assert len(workledger.handoff_versions(str(r), "main", 7)) == 1
    monkeypatch.setattr(workledger, "_snapshot_lines", real)
    assert len(workledger.handoff_versions(str(r), "main", 7)) == 2


def test_plan_text_missing_path_is_empty_but_failure_raises(handoff_repo, monkeypatch):
    assert workledger.plan_text(str(handoff_repo), "main", "없는/plan.md") == ""
    assert "a" in workledger.plan_text(str(handoff_repo), "main", "a.txt")
    real = workledger._git

    def slow(repo, *args):
        if args[0] == "show":
            raise workledger.GitError("TimeoutExpired: 시간 초과")
        return real(repo, *args)
    monkeypatch.setattr(workledger, "_git", slow)
    with pytest.raises(workledger.GitError):
        workledger.plan_text(str(handoff_repo), "main", "a.txt")


# ── 워크트리 찾기 ──
def test_worktrees_for_matches_exact_issue_number(handoff_repo, tmp_path, monkeypatch):
    r = handoff_repo
    for name, br in (("i7-thing", "b7"), ("i70-other", "b70"), ("i7x2", "b7x2")):
        _sh(r, "worktree", "add", "-b", br, str(tmp_path / "wts" / name))
    # edge 행은 플러그인이 넣는다 — 있는지에 기대지 않고 표를 통째로 갈아 끼운다.
    monkeypatch.setattr(config, "MERGE_REPOS", {"claude": {"path": str(r), "base": "main"},
                                                "edge": {"path": str(tmp_path / "없음"), "base": "develop"}})
    found, errs = workledger.worktrees_for(7)
    assert sorted(os.path.basename(p) for _k, p in found) == ["i7-thing", "i7x2"]
    assert len(errs) == 1                     # 없는 저장소는 사유로 남는다 — 「없음」이 아니다


def test_sdd_live_reads_progress(tmp_path):
    d = tmp_path / ".superpowers" / "sdd" / "p"
    d.mkdir(parents=True)
    (d / "progress.md").write_text("Task 1: complete\n")
    assert workledger.sdd_live(str(tmp_path)) == [(".superpowers/sdd/p/progress.md", "Task 1: complete\n")]


def test_sdd_copies_tolerates_db_without_table():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    assert workledger.sdd_copies(c, 7) == []


def test_sdd_copies_reads_latest_per_file():
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "사본", size="S")
        for body in ("Task 1: dispatched\n", "Task 1: complete\n"):
            tracker.ledger_copy_add(conn, issue_id=iid, repo="claude", branch="b", wt_path="/w",
                                    file_path=".superpowers/sdd/p/progress.md", content=body)
        got = workledger.sdd_copies(conn, iid)
    finally:
        conn.close()
    assert [g["content"] for g in got] == ["Task 1: complete\n"]


def test_coord_tasks_from_issue_body():
    import ledger
    body = (f"앞\n{ledger.BEGIN}\n{ledger.HEAD}\n"
            "| 조각 | 합격선 요약 | 의존 | 파일 영역 | 모델 | 상태 |\n|---|---|---|---|---|---|\n"
            "| #11 | 첫 조각 | — | claude:tools/a | opus·high | 머지 |\n"
            "| 안2 | 둘째 | #11 | claude:tools/b | opus·high | 계획 |\n"
            f"{ledger.END}\n")
    lg = workledger.coord_tasks(body)
    assert [(t.key, t.state) for t in lg.tasks] == [("#11", "d"), ("안2", "t")]


def test_shared_heads_asks_each_repo_once_and_sees_new_snapshots_next_time(handoff_repo, monkeypatch):
    """세션 목록 하나를 짓는 동안은 저장소의 지금 커밋과 인계 ref 표를 한 번만 묻고, 다음 목록은 새로 묻는다(이슈 #20668)."""
    asked, real = [], workledger._git

    def spy(repo_path, *args):
        asked.append(args[0])
        return real(repo_path, *args)
    monkeypatch.setattr(workledger, "_git", spy)
    alone = [workledger.handoff_versions(str(handoff_repo), "main", i) for i in (7, 70, 7)]
    assert asked.count("rev-parse") == asked.count("for-each-ref") == 3
    for _ in range(2):
        asked.clear()
        with workledger.shared_heads():
            assert [workledger.handoff_versions(str(handoff_repo), "main", i) for i in (7, 70, 7)] == alone
        assert asked.count("rev-parse") == asked.count("for-each-ref") == 1


def test_session_list_shares_heads():
    import sessionlist
    seen = []

    class Conn:
        def execute(self, *_a):
            seen.append(workledger._SHARE.heads)
            raise RuntimeError("여기까지")
    with pytest.raises(RuntimeError):
        sessionlist.list_rows_with_hidden(Conn())
    assert seen == [{}] and workledger._SHARE.heads is None       # 던지고 나와도 남지 않는다


# ── 상자에서 가져온 인계 판(이슈 #20643) ──

def _box_snap(repo, bg, text, subject="[#70] 상자가 지은 제목", at="2026-12-25T10:00:00+09:00", branch="feat"):
    return _snap_ref(repo, f"refs/handoff/api/{bg}/{branch}", text, subject, at)


def _snap_ref(repo, ref, text, subject, at, mode="100644"):
    """`ref` 에 판 하나 — `text` 가 bytes 면 그 바이트 그대로 싣는다."""
    p = subprocess.run(["git", "-C", str(repo), "hash-object", "-w", "--stdin"],
                       input=text if isinstance(text, bytes) else text.encode(), capture_output=True, timeout=30, check=True)
    tree = _gin(repo, ["mktree"], f"{mode} blob {p.stdout.decode().strip()}\tHANDOFF.md\n")
    sha = _gin(repo, ["commit-tree", tree, "-p", "HEAD", "-m", subject], env=_when(at))
    _gin(repo, ["update-ref", ref, sha])
    return sha


def test_a_bound_sessions_box_handoff_stands_whatever_its_title_says(handoff_repo):
    """ref 의 `<id8>` 은 관제소가 정한 자리다 — 붙은 세션의 판은 제목과 상관없이 그 이슈의 것이고, 안 붙은 세션의 판은 제목이 번호를 적어도 아니다."""
    _box_snap(handoff_repo, "0123abcd", "붙은 세션의 판")
    _box_snap(handoff_repo, "fedc9876", "안 붙은 세션의 판", subject="[#7] 남의 이슈를 적은 제목")
    repo = str(handoff_repo)
    plain = [t for _s, _a, t in workledger.handoff_versions(repo, "main", 7)]
    got = [t for _s, _a, t in workledger.handoff_versions(repo, "main", 7, boxed={"0123abcd"})]
    assert got == [*plain, "붙은 세션의 판"] or sorted(got) == sorted([*plain, "붙은 세션의 판"])
    assert not any("안 붙은" in t for t in plain + got)
    assert not any("세션의 판" in t for _s, _a, t in workledger.handoff_versions(repo, "main", 70))     # 제목이 적은 번호에도 안 선다


def test_box_handoffs_add_no_log_call_to_a_shared_list(handoff_repo, monkeypatch):
    """상자의 판이 새로 와도 저장소의 log 기억은 그대로고, 목록 한 번에서 `for-each-ref` 는 저장소마다 한 번이다(이슈 #20668)."""
    repo, calls, real = str(handoff_repo), [], workledger._git
    workledger.handoff_versions(repo, "main", 7)
    _box_snap(handoff_repo, "0123abcd", "붙은 세션의 판")
    workledger.handoff_versions(repo, "main", 7, boxed={"0123abcd"})            # 사슬과 판 글을 한 번 읽어 둔다
    monkeypatch.setattr(workledger, "_git", lambda r, *a: calls.append(a[0]) or real(r, *a))
    with workledger.shared_heads():
        for _ in range(3):
            assert any(t == "붙은 세션의 판" for _s, _a, t in workledger.handoff_versions(repo, "main", 7, boxed={"0123abcd"}))
    assert calls.count("for-each-ref") == 1 and calls.count("rev-parse") == 1
    assert "log" not in calls and "cat-file" not in calls


def test_box_tips_list_the_given_sessions_newest_first(handoff_repo, monkeypatch):
    _box_snap(handoff_repo, "0123abcd", "옛 판", at="2026-12-25T09:00:00+09:00")
    _box_snap(handoff_repo, "89abcdef", "새 판", at="2026-12-25T11:00:00+09:00", branch="api/x")
    _box_snap(handoff_repo, "fedc9876", "남의 판")
    repo = str(handoff_repo)
    got = workledger.box_tips(repo, {"0123abcd", "89abcdef"})
    assert [(bg, br, at, workledger.box_head(repo, sha)) for bg, br, sha, at in got] == [
        ("89abcdef", "api/x", "2026-12-25T11:00:00", ("새 판", 7)), ("0123abcd", "feat", "2026-12-25T09:00:00", ("옛 판", 7))]
    monkeypatch.setattr(workledger, "_git", lambda *a: pytest.fail("붙은 상자 세션이 없으면 git 을 안 부른다"))
    assert workledger.box_tips(repo, set()) == []


@pytest.mark.parametrize("text,mode", [(b"\xff\xfe binary", "100644"), ("/etc/passwd", "120000")], ids=["binary", "symlink"])
def test_an_unreadable_box_handoff_is_skipped_not_fatal(handoff_repo, text, mode):
    sha = _snap_ref(handoff_repo, "refs/handoff/api/0123abcd/feat", text, "[#7] x", "2026-12-25T10:00:00+09:00", mode=mode)
    repo = str(handoff_repo)
    assert len(workledger.handoff_versions(repo, "main", 7, boxed={"0123abcd"})) == 1
    assert workledger.box_head(repo, sha) is None and workledger.box_head(repo, sha) is None      # 둘째는 캐시다


@pytest.mark.parametrize("text", ["가" * 200_000, "x" * workledger.BOX_HANDOFF_MAX, "x" * (workledger.BOX_HANDOFF_MAX + 1)],
                         ids=["cut_in_a_letter", "just_fits", "one_over"])
def test_a_big_box_handoff_reads_its_head_and_says_the_whole_size(handoff_repo, text):
    """건너뛰지 않는다. 자른 자리가 글자 한가운데여도 읽힌다."""
    sha = _box_snap(handoff_repo, "0123abcd", text)
    head, size = workledger.box_head(str(handoff_repo), sha)
    assert size == len(text.encode()) and text.startswith(head)
    assert workledger.BOX_HANDOFF_MAX - 3 < len(head.encode()) <= workledger.BOX_HANDOFF_MAX
    assert workledger.box_head(str(handoff_repo), sha) == (head, size)


def test_the_ledger_walks_only_a_few_box_refs_and_versions(handoff_repo, monkeypatch):
    """상자가 ref 와 판을 많이 지어도 세션마다 `BOX_REFS_MAX`, ref 마다 `BOX_WALK_MAX` 까지다. 보통 ref 와 다른 세션의 몫은 줄지 않는다."""
    monkeypatch.setattr(workledger, "BOX_REFS_MAX", 2)
    monkeypatch.setattr(workledger, "BOX_WALK_MAX", 3)
    repo = str(handoff_repo)
    for n in range(4):
        _box_snap(handoff_repo, "0123abcd", f"많은 ref {n}", branch=f"b{n}")
    _box_snap(handoff_repo, "89abcdef", "다른 세션의 판")
    tip = ""
    for n in range(5):                         # `handoff-relay save` 의 사슬 — 앞 판이 부모 1, 그때 브랜치가 부모 2 다
        blob = _gin(handoff_repo, ["hash-object", "-w", "--stdin"], f"사슬 {n}")
        tree = _gin(handoff_repo, ["mktree"], f"100644 blob {blob}\tHANDOFF.md\n")
        tip = _gin(handoff_repo, ["commit-tree", tree, *(["-p", tip] if tip else []), "-p", "HEAD", "-m", "[#7] 사슬"],
                   env=_when(f"2026-12-25T1{n}:00:00+09:00"))
    _gin(handoff_repo, ["update-ref", "refs/handoff/api/aaaabbbb/feat", tip])
    _gin(handoff_repo, ["update-ref", "refs/handoff/feat", tip])
    texts = [t for _s, _a, t in workledger.handoff_versions(repo, "main", 7, boxed={"0123abcd", "89abcdef"})]
    assert sum(t.startswith("많은 ref") for t in texts) == 2 and "다른 세션의 판" in texts
    assert sum(t.startswith("사슬") for t in texts) == 5                                    # 보통 ref 의 상한은 그대로다
    _gin(handoff_repo, ["update-ref", "-d", "refs/handoff/feat"])
    texts = [t for _s, _a, t in workledger.handoff_versions(repo, "main", 7, boxed={"aaaabbbb"})]
    assert [t for t in texts if t.startswith("사슬")] == ["사슬 2", "사슬 3", "사슬 4"]          # 새것부터 센다
