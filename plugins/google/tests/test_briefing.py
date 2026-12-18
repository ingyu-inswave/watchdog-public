"""briefing.collect 의 사실 수집 층(이슈 #559 Task 1) 그물.

**이 파일은 픽스처만 본다** — 살아 있는 `tracker.db`·실 저장소·실 휴일
가드를 타는 단언은 남이 커밋할 때마다 값이 달라진다. 아래 autouse
픽스처가 `REPOS`(빈 튜플)·`_run_holiday_guard`(평일 고정)·`HOLIDAYS_YAML`·
`WORKTREE_ARCHIVE_DIR`(전부 존재하지 않는 임시 경로)로 외부를 끊는다 —
개별 테스트는 필요한 것만 다시 monkeypatch 해 이 기본을 덮는다.

**출력 디렉터리(`facts.json` 이 눕는 자리)는 여기서 안 끊는다** — 그 경로
정본은 `briefing_paths.BRIEFING_DIR` 이고(Task 3, `briefing.py` 는 그
모듈을 통해서만 본다), `tests/conftest.py` 의 프로젝트 전역 autouse
(`_isolate_briefing_dir`)가 **모든** 테스트에서 그 값을 임시 디렉터리로
이미 돌린다. 여기서 한 번 더 끊으면 두 곳이 같은 상수를 각자 관리하게
되어 리뷰 Critical(라이브 오염)이 재발한 그 모양 그대로 돌아간다 —
`test_collect_never_touches_the_real_briefing_dir` 가 그 전제(conftest 가
정말 닿는지)를 직접 잰다.

**픽스처 날짜는 전부 `datetime.date.today()` 에서 역산한다** — 절대 날짜를
박으면 그 날짜가 달력에 도달하는 날 게이트가 저절로 빨개진다.
"""
import datetime as dt
import html
import json
import os
import re
import sys

import pytest

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다
import briefing  # noqa: E402
import briefing_paths  # noqa: E402
import config  # noqa: E402

# 태그 안의 이벤트 핸들러 속성 전부. `onclick=` 한 낱말만 재던 탐침은
# `onerror=`·`onmouseover=` 를 통과시켰다(4회차 리뷰 Minor).
_ON_ATTR_RE = re.compile(r"<[^>]+\son[a-z]+\s*=")
import notify  # noqa: E402
import tracker  # noqa: E402


@pytest.fixture()
def db(tmp_path, monkeypatch):
    """스키마가 선 임시 tracker DB — `recent.py` 테스트의 `conn` 픽스처와
    같은 계약. `briefing._connect_ro` 는 `tracker.DB_PATH` 를 호출 시점에
    읽으므로 이 monkeypatch 가 그대로 먹힌다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def _isolate_briefing_externals(tmp_path, monkeypatch):
    monkeypatch.setattr(briefing, "REPOS", ())
    # 스위트는 사이트 설정 없이 돈다 — 작성자가 비면 git 절을 안 모으므로 예시 작성자를 세운다(이슈 #1051).
    monkeypatch.setattr(briefing, "AUTHOR_FILTERS", ("--author=user@example.com",))
    monkeypatch.setattr(briefing, "_run_holiday_guard", lambda: (0, ""))
    monkeypatch.setattr(briefing, "HOLIDAYS_YAML",
                        str(tmp_path / "no-such-holidays.yaml"))
    monkeypatch.setattr(briefing, "WORKTREE_ARCHIVE_DIR",
                        str(tmp_path / "no-such-worktree-archive"))


# ── 산출물 경로 격리(리뷰 Critical — 라이브 ~/.watchdog/briefing/ 오염) ────
#
# `briefing.py` 가 한때 자기 `BRIEFING_DIR` 를 따로 선언해, 이 파일의 CLI
# 레벨 테스트들이 실제로 라이브 `~/.watchdog/briefing/2026-09-14/` 를
# 오염시켰다(실측: holiday.skip=true·모든 counts 0·가짜 merge 「i999-
# loose-end」가 실 파일에 남았다). 지금은 `briefing.facts_path` 가
# `briefing_paths.slot_dir` 위에 서므로, `tests/conftest.py` 의 프로젝트
# 전역 autouse(`_isolate_briefing_dir`)가 `briefing_paths.BRIEFING_DIR` 를
# 임시 경로로 돌리는 것만으로 이 모듈도 함께 격리된다 — **가정하지 않고
# 아래에서 직접 잰다**.

def test_briefing_paths_briefing_dir_is_isolated_by_shared_conftest_fixture():
    """`tests/isolate.py::_isolate_briefing_dir`(Task 3, 옛 루트 conftest 의 프로젝트 전역
    autouse)가 이 테스트가 돌기 **전에** 이미 `briefing_paths.BRIEFING_DIR`
    를 라이브 경로 밖으로 돌렸는지 — 이 파일이 스스로 patch 한 적이 없다는
    점이 핵심이다(그래서 이 단언이 통과하면 공유 픽스처가 닿는다는 뜻)."""
    real = os.path.expanduser("~/.watchdog/briefing")
    assert briefing_paths.BRIEFING_DIR != real
    assert briefing_paths.BRIEFING_DIR.startswith(os.sep)


def test_collect_never_writes_under_the_real_briefing_dir(db):
    """`collect()` 를 실제로 돌려, 쓴 파일이 격리된 임시 경로 아래 있고
    라이브 디렉터리는 이 호출로 항목이 한 개도 안 늘었는지 둘 다 잰다.
    통과하는 스위트만으로는 이 증거가 안 된다 — 옛 버전도 스위트는
    통과시키면서 라이브에 썼다(자기 `BRIEFING_DIR` 를 아무도 안
    monkeypatch 했으니 "격리됐다" 는 전제 자체가 거짓이었다)."""
    real = os.path.expanduser("~/.watchdog/briefing")
    before = set(os.listdir(real)) if os.path.isdir(real) else set()

    day = briefing.today()
    facts, skipped = briefing.collect("close", day)
    assert skipped is False

    written = briefing.facts_path(day, "close")
    assert written.startswith(briefing_paths.BRIEFING_DIR)
    assert not written.startswith(real)
    assert os.path.isfile(written)

    after = set(os.listdir(real)) if os.path.isdir(real) else set()
    assert after == before, "라이브 ~/.watchdog/briefing/ 에 새 항목이 생겼다"


def _monday_of_this_week():
    d = dt.date.today()
    return d - dt.timedelta(days=d.weekday())


# ── 근무일 헬퍼 ──────────────────────────────────────────────────────────

def test_previous_workday_from_monday_is_friday():
    monday = _monday_of_this_week()
    assert briefing.previous_workday(monday) == monday - dt.timedelta(days=3)


def test_previous_workday_skips_configured_holiday(tmp_path, monkeypatch):
    """금요일이 공휴일로 등록돼 있으면 목요일까지 더 간다."""
    monday = _monday_of_this_week()
    friday = monday - dt.timedelta(days=3)
    thursday = monday - dt.timedelta(days=4)
    yaml_path = tmp_path / "holidays.yaml"
    yaml_path.write_text(
        "holidays:\n  '%s': '테스트 공휴일'\n" % friday.isoformat(),
        encoding="utf-8")
    monkeypatch.setattr(briefing, "HOLIDAYS_YAML", str(yaml_path))
    assert briefing.previous_workday(monday) == thursday


# ── git 창 ────────────────────────────────────────────────────────────

def test_window_for_appends_midnight_to_both_ends():
    today_d = dt.date.today()
    since, until = briefing.window_for(today_d)
    assert since == "%sT00:00:00" % today_d.isoformat()
    assert until == "%sT00:00:00" % (today_d + dt.timedelta(days=1)).isoformat()


def test_repo_git_facts_passes_midnight_window_as_actual_git_args(
        tmp_path, monkeypatch):
    """만든 명령줄 인자 자체를 단언한다 — since/until 문자열이 그대로
    `--since=`/`--until=` 로 git 호출에 실린다."""
    calls = []

    def fake_git(path, *args, **kwargs):
        calls.append(args)
        if args[:2] == ("rev-parse", "--verify"):
            return 0, "cafef00d\n"
        return 0, ""
    monkeypatch.setattr(briefing, "_git", fake_git)

    since, until = briefing.window_for(dt.date.today())
    briefing._repo_git_facts(str(tmp_path), "develop", since, until, False)

    log_calls = [a for a in calls if a and a[0] == "log"]
    assert log_calls, calls
    assert ("--since=%s" % since) in log_calls[0]
    assert ("--until=%s" % until) in log_calls[0]


def test_repo_git_facts_excludes_auto_sync_and_sums_only_kept_commits(
        tmp_path, monkeypatch):
    sep = briefing._SEP
    log_out = "\n".join([
        "aaa1%s[#1] 진짜 커밋%s2026-01-01T09:00:00" % (sep, sep),
        "aaa2%sauto-sync(claude-home)%s2026-01-01T09:05:00" % (sep, sep),
        "aaa3%ssync tower: 코드 반영%s2026-01-01T09:10:00" % (sep, sep),
        "aaa4%s[#2] 또 진짜%s2026-01-01T09:15:00" % (sep, sep),
    ])
    shortstat_calls = []

    def fake_git(path, *args, **kwargs):
        if args[:2] == ("rev-parse", "--verify"):
            return 0, "cafef00d\n"
        if args[0] == "log" and "--no-walk" in args:
            shortstat_calls.append(args)
            return 0, " 1 file changed, 2 insertions(+), 1 deletion(-)\n"
        if args[0] == "log":
            return 0, log_out
        return 1, ""
    monkeypatch.setattr(briefing, "_git", fake_git)

    facts, kept_n = briefing._repo_git_facts(
        str(tmp_path), "main", "2026-01-01T00:00:00", "2026-01-02T00:00:00",
        exclude_auto_sync=True)

    assert kept_n == 2
    assert [c["sha"] for c in facts["commits"]] == ["aaa1", "aaa4"]
    assert facts["excluded_auto_sync"] == 2
    assert facts["files_changed"] == 1 and facts["insertions"] == 2
    # shortstat 은 남긴 두 sha 만 물었다 — 뺀 것은 안 들어간다.
    assert shortstat_calls, shortstat_calls
    assert "aaa1" in shortstat_calls[0] and "aaa4" in shortstat_calls[0]
    assert "aaa2" not in shortstat_calls[0] and "aaa3" not in shortstat_calls[0]


def test_missing_repo_dir_yields_error_not_crash(tmp_path, monkeypatch):
    missing = str(tmp_path / "does-not-exist")
    monkeypatch.setattr(briefing, "REPOS", (("Ghost", missing, "main"),))
    git, total = briefing._all_repo_git_facts(
        "2026-01-01T00:00:00", "2026-01-02T00:00:00")
    assert total == 0
    assert "error" in git["Ghost"]


# ── 휴일 가드 계약 ────────────────────────────────────────────────────────

def test_holiday_status_folds_only_on_rc1_with_skip_line(monkeypatch):
    monkeypatch.setattr(briefing, "_run_holiday_guard",
                        lambda: (1, "skip: 토요일 (주말)"))
    skip, reason, guard = briefing._holiday_status()
    assert (skip, reason, guard) == (True, "토요일 (주말)", "ok")


def test_holiday_status_does_not_fold_when_rc1_has_no_skip_line(monkeypatch):
    """rc 1 인데 `skip:` 줄이 없으면 스크립트가 깨진 것 — 접지 않는다."""
    monkeypatch.setattr(
        briefing, "_run_holiday_guard",
        lambda: (1, "Traceback (most recent call last):"))
    skip, _reason, guard = briefing._holiday_status()
    assert skip is False
    assert guard != "ok"


def test_holiday_status_does_not_fold_on_rc2_missing_file(monkeypatch):
    monkeypatch.setattr(briefing, "_run_holiday_guard", lambda: (2, ""))
    skip, _reason, guard = briefing._holiday_status()
    assert skip is False
    assert guard == "missing"


# ── done: session_event ─────────────────────────────────────────────────

def _at_in_window(since, hour="10:00:00"):
    return since[:10] + "T" + hour


def test_machine_opened_issue_is_flagged_and_counted_separately(db):
    day = briefing.today()
    since, _until = briefing.window_for(dt.date.fromisoformat(day))
    at = _at_in_window(since)

    machine_iid = tracker.create(
        db, "야간 풀테스트 실패 %s" % day[:10], tags="야간", size="M")
    human_iid = tracker.create(db, "사람이 닫은 이슈", size="M")
    for iid in (machine_iid, human_iid):
        db.execute(
            "INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
            " VALUES(?,?,?,?,?)", (at, "close", iid, "", ""))
    db.commit()

    facts, skipped = briefing.collect("close", day)
    assert skipped is False
    assert facts["counts"]["issues_closed"] == 2
    assert facts["counts"]["issues_closed_machine"] == 1
    by_id = {r["id"]: r for r in facts["done"]["issues_closed"]}
    assert by_id[machine_iid]["machine"] is True
    assert by_id[human_iid]["machine"] is False


def test_done_excludes_launch_attach_and_cleanup_events(db):
    """`recent.py:_rows` 와 같은 선택 — 시작·과정은 처리가 아니다."""
    day = briefing.today()
    since, _until = briefing.window_for(dt.date.fromisoformat(day))
    at = _at_in_window(since)
    iid = tracker.create(db, "발사만 된 이슈", size="M")
    for kind in ("launch", "auto_launch", "attach", "cleanup"):
        db.execute(
            "INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
            " VALUES(?,?,?,?,?)", (at, kind, iid, "", ""))
    db.commit()

    facts, _skipped = briefing.collect("close", day)
    assert facts["counts"]["issues_closed"] == 0
    assert facts["counts"]["reports"] == 0


def test_done_includes_reports_with_detail_text(db):
    day = briefing.today()
    since, _until = briefing.window_for(dt.date.fromisoformat(day))
    at = _at_in_window(since)
    iid = tracker.create(db, "리포트 대상 이슈", size="M")
    db.execute(
        "INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
        " VALUES(?,?,?,?,?)", (at, "report", iid, "", "결과: 통과"))
    db.commit()

    facts, _skipped = briefing.collect("close", day)
    assert facts["counts"]["reports"] == 1
    r = facts["done"]["reports"][0]
    assert r["id"] == iid and r["detail"] == "결과: 통과"


# ── --force 계약(리뷰 Important — 그물 0건이던 CLI 계약) ─────────────────

def test_force_proceeds_when_guard_says_fold_but_reports_true_verdict(
        db, monkeypatch):
    """`--force` 는 접기를 건너뛰지만 `holiday.skip` 은 가드의 진짜 판정을
    그대로 낸다 — 강행했다는 이유로 사실 자체를 거짓으로 접지 않는다.
    실제로 gather 를 탔는지는 `issues_closed` 로 가른다(접혔으면 항상 0인
    빈 스켈레톤이라, 1이 나오면 강행이 진짜로 done 을 채운 것이다)."""
    monkeypatch.setattr(briefing, "_run_holiday_guard",
                        lambda: (1, "skip: 토요일 (주말)"))
    day = briefing.today()
    since, _until = briefing.window_for(dt.date.fromisoformat(day))
    at = _at_in_window(since)
    iid = tracker.create(db, "강행 중 닫힌 이슈", size="M")
    db.execute(
        "INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
        " VALUES(?,?,?,?,?)", (at, "close", iid, "", ""))
    db.commit()

    facts, skipped = briefing.collect("close", day, force=True)

    assert skipped is False
    assert facts["holiday"] == {"skip": True, "reason": "토요일 (주말)",
                                "guard": "ok"}
    assert facts["counts"]["issues_closed"] == 1
    assert facts["folded"] is False


def test_without_force_the_same_guard_verdict_actually_folds(db, monkeypatch):
    """대조군 — 위 테스트와 같은 가드 응답·같은 픽스처인데 `force` 가
    없으면 진짜로 접혀 0이다. 이 대조가 있어야 위 테스트의 1이 "강행이
    가져온 것"이라고 말할 수 있다(대조가 없으면 원래부터 1이 나오는
    경로일 가능성을 못 배제한다)."""
    monkeypatch.setattr(briefing, "_run_holiday_guard",
                        lambda: (1, "skip: 토요일 (주말)"))
    day = briefing.today()
    since, _until = briefing.window_for(dt.date.fromisoformat(day))
    at = _at_in_window(since)
    iid = tracker.create(db, "접힌 날 닫힌 이슈", size="M")
    db.execute(
        "INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
        " VALUES(?,?,?,?,?)", (at, "close", iid, "", ""))
    db.commit()

    facts, skipped = briefing.collect("close", day, force=False)

    assert skipped is True
    assert facts["counts"] == {}
    assert facts["done"]["issues_closed"] == []


# ── counts vs 목록 상한 ──────────────────────────────────────────────────

def test_counts_reflect_full_total_beyond_the_20_item_list_cap(db):
    day = briefing.today()
    since, _until = briefing.window_for(dt.date.fromisoformat(day))
    base = dt.datetime.strptime(since, "%Y-%m-%dT%H:%M:%S")
    for i in range(25):
        at = (base + dt.timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%S")
        iid = tracker.create(db, "이슈 %d" % i, size="M")
        db.execute(
            "INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
            " VALUES(?,?,?,?,?)", (at, "close", iid, "", ""))
    db.commit()

    facts, _skipped = briefing.collect("close", day)
    assert len(facts["done"]["issues_closed"]) == briefing.LIST_CAP
    assert facts["counts"]["issues_closed"] == 25


# ── ahead: wait 태그 경계 ────────────────────────────────────────────────

def test_issues_waiting_matches_exact_tag_not_substring(db):
    wait_iid = tracker.create(db, "대기 이슈", tags="wait:merge", size="M")
    decoy_iid = tracker.create(db, "디코이", tags="wait:merge-later", size="M")
    rows = briefing._issues_waiting_rows(db)
    ids = {r["id"] for r in rows}
    assert wait_iid in ids
    assert decoy_iid not in ids


# ── open 슬롯 통합 ───────────────────────────────────────────────────────

def test_open_slot_ahead_sections_and_loose_ends(db):
    today_d = dt.date.today()
    day = today_d.isoformat()
    about_d = briefing.previous_workday(today_d)
    about = about_d.isoformat()

    due_iid = tracker.create(
        db, "기한 이슈", due=(today_d - dt.timedelta(days=1)).isoformat(), size="M")
    stale_iid = tracker.create(db, "정체 이슈", size="M")
    old_updated = "%sT09:00:00" % (
        today_d - dt.timedelta(days=tracker.STALE_DAYS + 5)).isoformat()
    db.execute("UPDATE issue SET updated=? WHERE id=?",
              (old_updated, stale_iid))
    wait_iid = tracker.create(db, "대기 이슈", tags="wait:merge", size="M")
    tracker.add_decision(db, wait_iid, title="계속할까?", body="")

    at = "%sT09:00:00" % about
    db.execute(
        "INSERT INTO merge_request(issue_id,repo,branch,base,green,state,"
        "detail,created,updated) VALUES(?,?,?,?,?,?,?,?,?)",
        (due_iid, "edge", "i999-loose-end", "develop", "초록", "failed",
         "게이트 red", at, at))
    job_cur = db.execute(
        "INSERT INTO batch_job(key,name,created,updated) VALUES(?,?,?,?)",
        ("test-job", "테스트 잡", at, at))
    db.execute(
        "INSERT INTO batch_run(job_id,at,slot,ok,detail) VALUES(?,?,?,?,?)",
        (job_cur.lastrowid, at, "09:00", 0, "실패했다"))
    db.commit()

    facts, skipped = briefing.collect("open", day)
    assert skipped is False
    ahead = facts["ahead"]
    due_row = next(r for r in ahead["issues_due"] if r["id"] == due_iid)
    # 스키마가 아니라 `issue_task` 원본 행 전체(제목 밖 이슈 body 등)가 새면
    # "id" 키는 우연히 같은 이름으로 남아 있어 `r["id"]==due_iid` 단언만으론
    # 못 잡는다 — 키 집합 자체를 확인한다.
    assert set(due_row) == {"id", "title", "due", "promised", "url"}
    assert any(r["id"] == stale_iid for r in ahead["issues_stale"])
    assert any(r["id"] == wait_iid for r in ahead["issues_waiting"])
    assert any(dd["issue"] == wait_iid
              for dd in ahead["loose_ends"]["decisions_open"])
    assert any(m["branch"] == "i999-loose-end"
              for m in ahead["loose_ends"]["merges_failed"])
    assert any(b["key"] == "test-job"
              for b in ahead["loose_ends"]["batch_failed"])


# ── 인계 워크트리 훑기 ────────────────────────────────────────────────────

def test_extract_first_action_prefers_explicit_line():
    text = "# H\n\n첫 액션: **Task 1** 시작\n\n## 다음 액션\n- 다른 것\n"
    assert briefing._extract_first_action(text) == "Task 1 시작"


def test_extract_first_action_falls_back_to_heading_bullet():
    text = "# H\n\n## 다음 액션\n\n- SDD Task 2 이어서\n- 그 다음\n"
    assert briefing._extract_first_action(text) == "SDD Task 2 이어서"


def test_extract_first_action_empty_when_neither_present():
    assert briefing._extract_first_action("# H\n\n아무 내용\n") == ""


def test_handoffs_for_repo_skips_main_checkout_and_reads_handoff(
        tmp_path, monkeypatch):
    main_block = ["worktree /main/checkout", "HEAD aaa",
                  "branch refs/heads/develop"]
    wt_path = tmp_path / "wt1"
    wt_path.mkdir()
    (wt_path / "HANDOFF.md").write_text("첫 액션: 재개 지점\n", encoding="utf-8")
    wt_block = ["worktree %s" % wt_path, "HEAD bbb",
                "branch refs/heads/feature-x"]
    # detached 워크트리(리뷰·머지 게이트용, git worktree add --detach) — 다른
    # 워크트리의 HANDOFF.md 사본을 들고 있어도 «개시»에 오르면 안 된다(G1 I-1).
    detached_path = tmp_path / "review-xyz"
    detached_path.mkdir()
    (detached_path / "HANDOFF.md").write_text("첫 액션: 가짜 인계문\n",
                                               encoding="utf-8")
    detached_block = ["worktree %s" % detached_path, "HEAD ccc", "detached"]
    porcelain = ("\n".join(main_block) + "\n\n" + "\n".join(wt_block) + "\n\n"
                + "\n".join(detached_block) + "\n")

    def fake_git(path, *args, **kwargs):
        assert args[:2] == ("worktree", "list")
        return 0, porcelain
    monkeypatch.setattr(briefing, "_git", fake_git)

    out = briefing._handoffs_for_repo("Test", str(tmp_path))
    assert len(out) == 1
    assert out[0]["branch"] == "feature-x"
    assert out[0]["first_action"] == "재개 지점"
    assert out[0]["worktree"] == "wt1"


def test_handoffs_for_repo_survives_non_utf8_handoff(tmp_path, monkeypatch):
    """`HANDOFF.md` 가 깨진 바이트를 담고 있어도 collect 전체가 죽으면 안
    된다(G1 Minor 1, Important 로 승격) — `errors="replace"` 로 읽고, 유효한
    「첫 액션」 줄은 그대로 뽑힌다."""
    wt_path = tmp_path / "wt1"
    wt_path.mkdir()
    (wt_path / "HANDOFF.md").write_bytes(
        "첫 액션: 재개 지점\n".encode("utf-8") + b"\xff\xfe\x00\xc0\xaf")
    wt_block = ["worktree %s" % wt_path, "HEAD bbb",
                "branch refs/heads/feature-x"]
    porcelain = ("\n".join(["worktree /main/checkout", "HEAD aaa",
                            "branch refs/heads/develop"])
                + "\n\n" + "\n".join(wt_block) + "\n")

    def fake_git(path, *args, **kwargs):
        return 0, porcelain
    monkeypatch.setattr(briefing, "_git", fake_git)

    out = briefing._handoffs_for_repo("Test", str(tmp_path))
    assert len(out) == 1
    assert out[0]["first_action"] == "재개 지점"


# ── CLI ──────────────────────────────────────────────────────────────────

def test_cli_collect_json_exits_zero_and_prints_schema(db, capsys):
    rc = briefing.main(["collect", "--slot", "close", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["schema"] == briefing.FACTS_SCHEMA


def test_cli_collect_prints_skip_line_and_exits_three(db, monkeypatch, capsys):
    monkeypatch.setattr(briefing, "_run_holiday_guard",
                        lambda: (1, "skip: 토요일 (주말)"))
    rc = briefing.main(["collect", "--slot", "close"])
    assert rc == 3
    assert capsys.readouterr().out.startswith("skip: ")


# ── publish: note.json 계약(task-2-brief.md §2) ─────────────────────────

def _write_note(day, slot, note):
    d = briefing_paths.slot_dir(day, slot)
    os.makedirs(d, exist_ok=True)
    with open(briefing.note_path(day, slot), "w", encoding="utf-8") as f:
        json.dump(note, f, ensure_ascii=False)


def _valid_note(**overrides):
    note = {"schema": 1, "verdict": "오늘은 조용했다.",
           "summary_lines": ["줄 하나"], "suggestions": [],
           "written_at": "2026-01-01T09:00:00"}
    note.update(overrides)
    return note


def test_load_note_rejects_verdict_over_200_chars_but_accepts_exactly_200():
    day = briefing.today()
    _write_note(day, "close", _valid_note(verdict="가" * 201))
    note, reason = briefing.load_note(day, "close")
    assert note is None
    assert reason  # 사유가 채워져 있다 — 「판단 없음」 접두는 리포트가 붙인다

    _write_note(day, "close", _valid_note(verdict="가" * 200))
    note2, reason2 = briefing.load_note(day, "close")
    assert note2 is not None
    assert note2["verdict"] == "가" * 200
    assert reason2 == ""


def test_load_note_ignores_unknown_keys_and_drops_only_the_bad_typed_key():
    day = briefing.today()
    note_raw = _valid_note(summary_lines="이건 리스트가 아니다")
    note_raw["extra_field_from_the_future"] = {"whatever": 1}
    _write_note(day, "open", note_raw)

    note, reason = briefing.load_note(day, "open")
    assert reason == ""
    assert note["verdict"] == "오늘은 조용했다."
    assert note["summary_lines"] == []          # 틀린 타입 → 그 키만 버려짐
    assert "extra_field_from_the_future" not in note


def test_note_suggestion_urls_are_filtered_to_ops_svc_base(db):
    """`suggestions[].url` 은 `config.OPS_SVC_BASE` 접두가 아니면 코드가
    빈 문자열로 버린다(`_clip_suggestions`, #559 cleanup 2번) — `_linked()`
    는 escape 만 하고 scheme 을 안 보므로 이 허용목록이 `javascript:` 같은
    값이 살아 있는 href 로 뜨는 것을 막는 유일한 방어선이다. «개시»(open)
    에서만 제안 카드가 뜬다."""
    day = briefing.today()
    good_url = briefing._issue_url(999)
    note = _valid_note(suggestions=[
        {"title": "나쁜1", "why": "", "url": "javascript:alert(1)"},
        {"title": "나쁜2", "why": "", "url": "/srv/u/.ssh/id_rsa"},
        {"title": "나쁜3", "why": "", "url": "http://example.com/x"},
        {"title": "좋은", "why": "", "url": good_url},
    ])
    _write_note(day, "open", note)

    facts, _skipped = briefing.collect("open", day)
    loaded, reason = briefing.load_note(day, "open")
    assert reason == ""
    urls = {s["title"]: s["url"] for s in loaded["suggestions"]}
    assert urls["나쁜1"] == urls["나쁜2"] == urls["나쁜3"] == ""
    assert urls["좋은"] == good_url

    html_out = briefing.render_report(facts, loaded, reason).decode("utf-8")
    assert 'href="javascript:' not in html_out
    assert 'href="/home' not in html_out
    assert 'href="http://example.com' not in html_out
    assert 'href="%s"' % html.escape(good_url) in html_out


# ── publish: render_report — 스크립트·이벤트핸들러 0, escape 그물 ────────

def test_render_report_never_emits_script_tag_or_onclick_attribute(db):
    """정상 픽스처로도 지켜야 하는 정적 규율(task-2-brief.md 전역 제약) —
    이 단언은 내가 쓰는 마크업 자체가 그 둘을 안 만든다는 뜻이다."""
    day = briefing.today()
    facts, _skipped = briefing.collect("close", day)
    note, reason = briefing.load_note(day, "close")
    html_out = briefing.render_report(facts, note, reason).decode("utf-8")
    assert "<script" not in html_out
    assert _ON_ATTR_RE.search(html_out) is None


def test_render_report_neutralizes_script_tag_in_hostile_commit_subject(
        db, monkeypatch, tmp_path):
    """이스케이프가 실제로 무는지 재는 자리 — 커밋 제목에 `<script>` 를 실어
    보내고, 렌더 결과에 그 태그가 살아 있지 않은지 잰다."""
    day = briefing.today()
    hostile = "<script>alert(1)</script>"
    sep = briefing._SEP
    at = "%sT09:00:00" % day

    def fake_git(path, *args, **kwargs):
        if args[:2] == ("rev-parse", "--verify"):
            return 0, "cafef00d\n"
        if args[0] == "log" and "--no-walk" in args:
            return 0, ""
        if args[0] == "log":
            return 0, "aaa1%s%s%s%s\n" % (sep, hostile, sep, at)
        return 1, ""
    monkeypatch.setattr(briefing, "_git", fake_git)
    monkeypatch.setattr(briefing, "REPOS",
                        (("Hostile", str(tmp_path), "main"),))

    facts, _skipped = briefing.collect("close", day)
    note, reason = briefing.load_note(day, "close")
    html_out = briefing.render_report(facts, note, reason).decode("utf-8")

    assert "<script" not in html_out
    assert html.escape(hostile) in html_out


def test_render_report_escapes_hostile_titles_amp_and_quotes(db):
    day = briefing.today()
    since, _until = briefing.window_for(dt.date.fromisoformat(day))
    at = _at_in_window(since)
    hostile = '<img src=x onerror=1> & "quoted"'
    iid = tracker.create(db, hostile, size="M")
    db.execute(
        "INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
        " VALUES(?,?,?,?,?)", (at, "close", iid, "", ""))
    db.commit()

    facts, _skipped = briefing.collect("close", day)
    note, reason = briefing.load_note(day, "close")
    html_out = briefing.render_report(facts, note, reason).decode("utf-8")

    assert "<img src=x onerror=1>" not in html_out
    assert html.escape(hostile) in html_out


# ── publish: 렌더 계약 나머지(§5) ─────────────────────────────────────────

def test_close_slot_render_has_no_suggestions_card(db):
    day = briefing.today()
    facts, _skipped = briefing.collect("close", day)
    note, reason = briefing.load_note(day, "close")
    html_out = briefing.render_report(facts, note, reason).decode("utf-8")
    assert "무엇부터 하나" not in html_out


def test_render_report_shows_nothing_measured_line_when_every_axis_is_zero(
        db):
    day = briefing.today()
    facts, skipped = briefing.collect("close", day)
    assert skipped is False
    assert not any(facts["counts"].values()), "이 테스트는 0 픽스처를 전제한다"
    note, reason = briefing.load_note(day, "close")
    html_out = briefing.render_report(facts, note, reason).decode("utf-8")
    assert "오늘 센 것이 없다" in html_out


# ── publish: CLI 통합 ────────────────────────────────────────────────────

def test_publish_rejects_malformed_day_before_touching_disk(capsys):
    """`_cmd_publish` 의 `briefing_paths.valid_day(day)` 가드(#559 cleanup
    4번) — 그 호출부를 지키는 그물이 없어서 리팩터링이 실수로 이 줄을
    지워도 못 잡았다. **rc==1 만으로는 이 가드를 못 잰다** — 가드를
    지워도 `../../etc` 는 `facts.json` 이 없다는 별도 분기가 똑같이 rc=1을
    내므로, 정확히 이 가드가 찍는 stderr 문구("날짜 형식 아님")까지 함께
    확인해야 한다. 그 결과 격리된 BRIEFING_DIR 자체가 안 생기는지(디렉터리
    조차 없다 = 어떤 파일도 안 쓰였다)도 잰다."""
    for bad_day in ("../../etc", "2026-13-99"):
        rc = briefing.main(["publish", "--slot", "close", "--day", bad_day,
                            "--no-notify"])
        err = capsys.readouterr().err
        assert rc == 1, bad_day
        assert "날짜 형식 아님" in err, (bad_day, err)
        assert not os.path.exists(briefing_paths.BRIEFING_DIR), bad_day


def test_publish_reports_no_verdict_reason_and_exits_zero_when_note_missing(
        db):
    day = briefing.today()
    briefing.collect("close", day)
    rc = briefing.main(["publish", "--slot", "close", "--day", day,
                        "--no-notify"])
    assert rc == 0
    report_html = open(briefing_paths.report_path(day, "close"),
                       encoding="utf-8").read()
    assert "판단 없음 — note.json 이 없다" in report_html


def test_publish_calls_notify_emit_detail_and_never_publish_publish_directly(
        db, monkeypatch):
    """publish 가 알림을 `notify.emit_detail` 로만 부른다는 것을 **가로채서**
    확인한다(§3 그물, `tests/test_notify_net.py` 의 소스 검사와는 다른 층)."""
    day = briefing.today()
    briefing.collect("close", day)

    calls = []

    def fake_emit_detail(kind, title, **kw):
        calls.append((kind, title, kw))
        return True, ""
    monkeypatch.setattr(notify, "emit_detail", fake_emit_detail)

    def boom(*a, **kw):
        raise AssertionError(
            "notify._dispatch 직접 호출됨 — notify.emit_detail 을 우회했다")
    monkeypatch.setattr(notify, "_dispatch", boom)

    rc = briefing.main(["publish", "--slot", "close", "--day", day])
    assert rc == 0
    assert len(calls) == 1
    kind, _title, kw = calls[0]
    assert kind == "briefing"
    assert kw.get("dedup") == "briefing-%s-close" % day


def test_publish_twice_same_slot_keeps_report_intact_and_exits_zero(db):
    """재실행이 report.html 을 append 해도 rc·doctype 머리만 보면 초록으로
    남는다(Task 2 리뷰 보너스 라운드가 실측) — 두 번째 실행 뒤 리포트가 첫
    실행과 바이트까지 같다는 것을 직접 단언해야 이름값을 한다.
    `render_report` 는 render 시각을 안 찍는다(`measured_at` 은 `collect`
    가 이미 facts.json 에 박아 둔 값을 그대로 읽을 뿐이라 재실행해도 안
    바뀐다) — 그래서 완전 동일성을 바로 잴 수 있다."""
    day = briefing.today()
    briefing.collect("close", day)

    rc1 = briefing.main(["publish", "--slot", "close", "--day", day,
                        "--no-notify"])
    report1 = open(briefing_paths.report_path(day, "close"),
                   encoding="utf-8").read()
    rc2 = briefing.main(["publish", "--slot", "close", "--day", day,
                        "--no-notify"])
    report2 = open(briefing_paths.report_path(day, "close"),
                   encoding="utf-8").read()

    assert (rc1, rc2) == (0, 0)
    assert report1.startswith("<!doctype html>")
    assert report2.startswith("<!doctype html>")
    assert report2 == report1
    assert report2.count("<!doctype html>") == 1


def test_publish_rerun_is_deduped_by_notify_ledger(db):
    """브리프의 「재실행이 안전해야 한다」 계약 — 같은 슬롯을 다시 돌려도
    알림은 두 번 울리지 않는다. `_isolate_sinks`(conftest 전역)가
    `notify._dispatch`(와 `publish` 를 직접 쓰는 길의 `publish.publish`)를
    네트워크 없는 스텁으로 바꿔 두므로 `--no-notify` 없이 돌려도 안전하다."""
    day = briefing.today()
    briefing.collect("close", day)

    rc1 = briefing.main(["publish", "--slot", "close", "--day", day])
    assert rc1 == 0
    rows = notify.recent(db, kind="briefing")
    assert len(rows) == 1 and rows[0]["gate"] == ""

    rc2 = briefing.main(["publish", "--slot", "close", "--day", day])
    assert rc2 == 0
    rows2 = notify.recent(db, kind="briefing")
    assert len(rows2) == 2
    assert rows2[0]["gate"] == "dedup"      # DESC 라 최신(두 번째 호출)이 [0]


def test_publish_after_gated_only_attempt_still_sends(db):
    """같은 날 같은 슬롯의 앞선 시도가 게이트에만 막혔다면(조용시간 등,
    `sent=0`) 정기 실행의 폰 알림까지 `dedup` 으로 접으면 안 된다(G1 I-2) —
    브리핑은 정해진 시각에 도착하는 것 자체가 값이다. `_daytime_notify_clock`
    (conftest 전역)이 `notify._now` 를 12:00 으로 고정하므로 이 publish 호출은
    조용시간 밖에서 게이트를 통과한다."""
    day = briefing.today()
    briefing.collect("close", day)
    dedup = "briefing-%s-close" % day
    db.execute(
        "INSERT INTO notification(at,kind,title,dedup,gate,sent)"
        " VALUES(?,?,?,?,?,?)",
        ("%sT07:00:00" % day, "briefing", "이전 수동 시도(조용시간)",
         dedup, "quiet", 0))
    db.commit()

    rc = briefing.main(["publish", "--slot", "close", "--day", day])
    assert rc == 0
    rows = notify.recent(db, kind="briefing")
    assert len(rows) == 2
    assert rows[0]["gate"] == ""            # DESC 라 [0] 이 방금 호출(정기)
    assert rows[0]["sent"] == 1


# ── schema 2: 경로 덮기(시안용)와 전역 격리(이슈 #602) ─────────────────

def test_briefing_dir_env_override_and_default():
    assert briefing_paths._dir_from_env(
        {"WATCHDOG_BRIEFING_DIR": "/scratch/briefing"}) == "/scratch/briefing"
    assert briefing_paths._dir_from_env({}) == os.path.expanduser(
        "~/.watchdog/briefing")


def test_memory_indexes_env_override_and_default():
    got = briefing._memory_indexes_from_env(
        {"WATCHDOG_MEMORY_INDEXES": "/a/MEMORY.md" + os.pathsep + "/b/MEMORY.md"})
    assert got == ("/a/MEMORY.md", "/b/MEMORY.md")
    default = briefing._memory_indexes_from_env({})
    assert len(default) == 2
    assert all(p.endswith("/memory/MEMORY.md") for p in default)


def test_memory_indexes_are_isolated_by_shared_conftest_fixture():
    """`tests/isolate.py::_isolate_briefing_memory_indexes` 가 이 테스트 전에 라이브
    메모리 색인을 끊었는지 — 이 파일은 스스로 patch 하지 않는다."""
    live_root = os.path.expanduser("~/.claude/projects")
    assert briefing.MEMORY_INDEXES
    assert not any(p.startswith(live_root) for p in briefing.MEMORY_INDEXES)


# ── schema 2 부품: 개시 창(D2), 끝난 정황(D3), 메모리 대기, 흐름 ─────────

def _write_json(day, slot, name, obj):
    d = briefing_paths.slot_dir(day, slot)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def _old(days):
    return (dt.datetime.now() - dt.timedelta(days=days)).strftime(
        "%Y-%m-%dT%H:%M:%S")


def _insert_mr(db, iid, branch, state, at, detail=""):
    db.execute(
        "INSERT INTO merge_request(issue_id,repo,branch,base,green,state,"
        "detail,created,updated) VALUES(?,?,?,?,?,?,?,?,?)",
        (iid, "edge", branch, "develop", "초록", state, detail, at, at))


def test_open_window_starts_at_previous_close_measured_at():
    today_d = dt.date.today()
    prev = briefing.previous_workday(today_d).isoformat()
    now = "%sT07:10:00" % today_d.isoformat()
    _write_json(prev, "close", "facts.json",
                {"schema": 2, "measured_at": "%sT19:00:40" % prev,
                 "folded": False})
    assert briefing.open_window(today_d, now) == (
        "%sT19:00:40" % prev, now, "prev_close")


def test_open_window_falls_back_to_previous_workday_midnight():
    """직전 마감 facts 가 없음, 접힘, 순서 뒤집힘, schema 1 접힘이면 직전
    근무일 00:00 부터 잰다."""
    today_d = dt.date.today()
    today_s = today_d.isoformat()
    prev = briefing.previous_workday(today_d).isoformat()
    now = "%sT07:10:00" % today_s
    want = ("%sT00:00:00" % prev, now, "prev_workday")
    assert briefing.open_window(today_d, now) == want
    _write_json(prev, "close", "facts.json",
                {"schema": 2, "measured_at": "%sT19:00:00" % prev,
                 "folded": True})
    assert briefing.open_window(today_d, now) == want
    _write_json(prev, "close", "facts.json",
                {"schema": 2, "measured_at": "%sT09:00:00" % today_s,
                 "folded": False})
    assert briefing.open_window(today_d, now) == want
    _write_json(prev, "close", "facts.json",
                {"schema": 1, "measured_at": "%sT19:00:00" % prev,
                 "holiday": {"skip": True}})
    assert briefing.open_window(today_d, now) == want


def test_looks_done_merged_request_excludes_issue_with_waiting_request(db):
    now = briefing._now()
    merged = tracker.create(db, "머지만 남은 이슈", size="M")
    both = tracker.create(db, "머지됐지만 대기 요청도 있음", size="M")
    _insert_mr(db, merged, "i1-a", "merged", now)
    _insert_mr(db, both, "i2-a", "merged", now)
    _insert_mr(db, both, "i2-b", "waiting", now)
    db.commit()
    got = briefing._looks_done(db, now)
    assert [r["id"] for r in got["merged_request"]] == [merged]


def test_looks_done_decisions_settled_needs_at_least_one_decision(db):
    now = briefing._now()
    settled = tracker.create(db, "결정 다 닫힘", size="M")
    still_open = tracker.create(db, "결정 하나 열림", size="M")
    tracker.create(db, "결정 0건", size="M")
    did = tracker.add_decision(db, settled, title="끝?", body="")
    tracker.set_decision_state(db, did, "answered")
    tracker.add_decision(db, still_open, title="아직?", body="")
    got = briefing._looks_done(db, now)
    assert [r["id"] for r in got["decisions_settled"]] == [settled]


def test_looks_done_no_trace_applies_seven_day_threshold_and_trace_tables(db):
    now = briefing._now()
    old_bare = tracker.create(db, "8일 전, 흔적 없음", size="M")
    young_bare = tracker.create(db, "6일 전, 흔적 없음", size="M")
    old_report = tracker.create(db, "8일 전, 리포트 있음", size="M")
    old_commit = tracker.create(db, "8일 전, 커밋 있음", size="M")
    old_session = tracker.create(db, "8일 전, 세션 있음", size="M")
    for iid, days in ((old_bare, 8), (young_bare, 6), (old_report, 8),
                      (old_commit, 8), (old_session, 8)):
        db.execute("UPDATE issue SET created=? WHERE id=?", (_old(days), iid))
    db.execute("INSERT INTO issue_report(issue_id,title,bytes,created)"
               " VALUES(?,?,?,?)", (old_report, "r", 1, now))
    db.execute("INSERT INTO issue_commit(issue_id,sha,subject,at,recorded)"
               " VALUES(?,?,?,?,?)", (old_commit, "abc", "s", now, now))
    db.execute("INSERT INTO issue_session(issue_id,tmux,created)"
               " VALUES(?,?,?)", (old_session, "t", now))
    db.commit()
    got = briefing._looks_done(db, now)
    assert [r["id"] for r in got["no_trace"]] == [old_bare]
    assert set(got["no_trace"][0]) == {"id", "title", "state", "created", "url"}


def _memory_index(tmp_path, monkeypatch, first_no=602, second_no=399):
    idx = tmp_path / "MEMORY.md"
    idx.write_text("\n".join([
        "- **[⏸ 일일 브리핑 2차 #%d](project_daily_briefing_559.md)**"
        " — `워크트리` HANDOFF.md" % first_no,
        "- [✅ AlphaBank 모듈 전달 #%d](project_alphabank.md)"
        " — 잔여=메일 발송·#%d 판정" % (second_no, second_no),
        "- [파일 이름 규칙](feedback_names.md) — 표시 없는 줄",
        "- ⏸ 링크 없는 줄",
    ]) + "\n", encoding="utf-8")
    monkeypatch.setattr(briefing, "MEMORY_INDEXES",
                        (str(idx), str(tmp_path / "missing.md")))


def test_memory_pending_parses_marked_lines_only(tmp_path, monkeypatch):
    _memory_index(tmp_path, monkeypatch)
    got = briefing._memory_pending(known={602})
    assert [g["file"] for g in got] == [
        "project_daily_briefing_559.md", "project_alphabank.md", ""]
    assert got[0]["text"] == "⏸ 일일 브리핑 2차 #602 — 워크트리 HANDOFF.md"
    assert got[0]["issues"] == [602]
    assert got[0]["url"] == briefing._issue_url(602)
    assert got[1]["issues"] == [399]
    assert got[2]["issues"] == [] and got[2]["url"] == ""


def test_memory_pending_url_only_for_issues_that_exist(db, tmp_path,
                                                       monkeypatch):
    """메모리 색인은 **사람이 쓰는 산문**이다 — 거기 적힌 번호가 살아 있다는
    보장이 없다(옮겨 적다 틀린 번호·지워진 이슈). 실존하는 번호만 URL 을
    얻고, 나머지는 번호로만 남는다(이슈 #715 리뷰 1차)."""
    live = tracker.create(db, "실존", size="M")
    db.commit()
    gone = live + 9999
    _memory_index(tmp_path, monkeypatch, first_no=live, second_no=gone)
    got = briefing._memory_pending()
    assert got[0]["url"] == briefing._issue_url(live)
    assert got[1]["issues"] == [gone] and got[1]["url"] == ""


def test_memory_pending_cut_inside_an_issue_number_links_nothing(db):
    """줄 자르기(200자)가 번호 한가운데를 지나면 남은 조각이 **다른 실존
    이슈**로 간다(이슈 #715 최종 리뷰). 여기 `url` 은 안 걸리지만, 리포트
    본문 전체를 지나는 `_link_issue_refs` 가 그 조각을 링크한다."""
    live = tracker.create(db, "실존", size="M")
    db.commit()
    head = "#%d" % live
    filler = "가" * (briefing._MEMORY_TEXT_MAX - len("⏸ ") - len(head))
    line = "- ⏸ %s%s0 — 잔여 있음" % (filler, head)
    entry = briefing._memory_pending_entry(line, {live})
    assert head not in entry["text"]
    body = briefing._memory_pending_table([entry], {live})
    assert "/issues/%d" % live not in briefing._link_issue_refs(body)


def test_memory_pending_table_anchors_the_bake_time_number():
    """앵커는 **굽는 시점에 살아 있는 번호**로 짓는다(이슈 #715 최종 리뷰).

    집계와 굽기 사이에 이슈가 지워지면 옛 `url` 은 죽은 링크다. 한 줄에 번호가
    둘일 때 "하나라도 살아 있으면 통과" 로 옛 url 을 그대로 두면, 죽은 A 를
    가리킨 채 B 의 생존으로 확인을 넘긴다."""
    entry = {"file": "x.md", "text": "판 이야기", "issues": [11, 22],
             "url": briefing._issue_url(11)}         # 집계 시점엔 11 이 살아 있었다
    html = briefing._memory_pending_table([entry], {22})
    assert briefing._issue_url(11) not in html
    assert briefing._issue_url(22) in html


def test_memory_pending_table_drops_the_anchor_when_nothing_survives():
    """양 상태 — 굽는 시점에 아무 번호도 안 남으면 앵커 자체가 없다."""
    entry = {"file": "x.md", "text": "판 이야기", "issues": [11],
             "url": briefing._issue_url(11)}
    html = briefing._memory_pending_table([entry], set())
    assert "<a href" not in html and "판 이야기" in html


def test_memory_pending_asks_the_tracker_once(db, tmp_path, monkeypatch):
    """줄마다 물으면 색인이 길수록 N+1 이다 — 조회는 한 번이다."""
    asked = []
    real = briefing._known_issue_ids
    monkeypatch.setattr(briefing, "_known_issue_ids",
                        lambda ids: (asked.append(1), real(ids))[1])
    _memory_index(tmp_path, monkeypatch)
    briefing._memory_pending()
    assert asked == [1]


def test_flow_counts_created_closed_same_day_and_net(db):
    today_s = briefing.today()
    since, until = briefing.window_for(dt.date.fromisoformat(today_s))
    inside = "%sT10:00:00" % today_s
    opened_today = tracker.create(db, "오늘 열림", size="M")
    opened_today2 = tracker.create(db, "오늘 또 열림", size="M")
    same_day = tracker.create(db, "오늘 열고 닫음", size="M")
    old_closed = tracker.create(db, "옛 이슈 오늘 닫음", size="M")
    old_open = tracker.create(db, "옛 이슈 열림", size="M")
    for iid, created in ((opened_today, inside), (opened_today2, inside),
                         (same_day, inside),
                         (old_closed, _old(3)), (old_open, _old(3))):
        db.execute("UPDATE issue SET created=? WHERE id=?", (created, iid))
    db.execute("UPDATE issue SET state='done', done_at=? WHERE id IN (?, ?)",
               (inside, same_day, old_closed))
    db.commit()
    assert briefing._flow(db, since, until) == {
        "created": 3, "closed": 2, "created_and_closed": 1, "net": 1,
        "open_now": 3}


def test_worktrees_archived_uses_meta_archived_at_inside_window(
        tmp_path, monkeypatch):
    today_d = dt.date.today()
    today_s = today_d.isoformat()
    prev = briefing.previous_workday(today_d).isoformat()
    root = tmp_path / "archive"
    for name, archived_at in (("%s-early" % prev, "%sT09:00:00" % prev),
                              ("%s-late" % prev, "%sT21:00:00" % prev),
                              ("%s-nometa" % today_s, None)):
        (root / name).mkdir(parents=True)
        if archived_at:
            (root / name / "meta.json").write_text(
                json.dumps({"archived_at": archived_at}), encoding="utf-8")
    monkeypatch.setattr(briefing, "WORKTREE_ARCHIVE_DIR", str(root))
    got = briefing._worktrees_archived(
        "%sT19:00:00" % prev, "%sT07:10:00" % today_s)
    assert [g["branch"] for g in got] == ["late", "nometa"]


# ── schema 2 연결: 두 슬롯 공통 측정(D1), 접힌 날, --at ─────────────────

def test_facts_schema_2_top_level_and_ahead_keys(db):
    facts, _ = briefing.collect("open", briefing.today())
    assert set(facts) == {
        "schema", "slot", "day", "about", "measured_at", "window", "holiday",
        "folded", "done", "ahead", "flow", "baseline", "baseline_status",
        "baseline_outside", "history", "history_days", "counts"}
    assert set(facts["ahead"]) == {
        "issues_due", "issues_stale", "issues_waiting", "handoffs",
        "loose_ends", "looks_done", "memory_pending", "untriaged_new"}
    assert facts["window"]["basis"] in ("prev_close", "prev_workday")


def test_close_slot_measures_ahead_and_counts_instead_of_zero_fill(
        db, monkeypatch):
    """1차 마감은 ahead 를 안 재고 counts 의 ahead 키를 0 으로 채웠고, 세션이
    그 0 을 「결정 대기 0」으로 인용했다(09-15 실측). 마감도 개시와 같게 잰다.
    **다섯 키를 다 재라** — 결정 하나만 단언하던 그물은 나머지 넷의 0 채움이
    돌아와도 초록이었다(4회차 리뷰 I-3, 변이로 실측)."""
    today_d = dt.date.today()
    iid = tracker.create(db, "결정 기다리는 이슈", size="M")
    tracker.add_decision(db, iid, title="계속할까?", body="")
    tracker.create(db, "기한 이슈",
                   due=(today_d - dt.timedelta(days=1)).isoformat(), size="M")
    stale_iid = tracker.create(db, "정체 이슈", size="M")
    db.execute("UPDATE issue SET updated=? WHERE id=?",
               ("%sT09:00:00" % (today_d - dt.timedelta(
                   days=tracker.STALE_DAYS + 5)).isoformat(), stale_iid))
    tracker.create(db, "대기 이슈", tags="wait:merge", size="M")
    db.commit()
    monkeypatch.setattr(briefing, "_all_handoffs", lambda: [
        {"repo": "claude", "worktree": "w", "branch": "b",
         "first_action": "첫 액션", "path": "/없는/경로"}])
    facts, skipped = briefing.collect("close", briefing.today())
    assert skipped is False
    assert facts["schema"] == 2 and facts["window"]["basis"] == "day"
    assert set(facts["ahead"]) == {
        "issues_due", "issues_stale", "issues_waiting", "handoffs",
        "loose_ends", "looks_done", "memory_pending", "untriaged_new"}
    assert [d["issue"] for d in
            facts["ahead"]["loose_ends"]["decisions_open"]] == [iid]
    assert {k: facts["counts"][k] for k in
            ("decisions_open", "issues_due", "issues_stale",
             "issues_waiting", "handoffs")} == {
        "decisions_open": 1, "issues_due": 1, "issues_stale": 1,
        "issues_waiting": 1, "handoffs": 1}


def test_folded_day_has_no_measured_counts(db, monkeypatch):
    monkeypatch.setattr(briefing, "_run_holiday_guard",
                        lambda: (1, "skip: 토요일 (주말)"))
    facts, skipped = briefing.collect("close", briefing.today())
    assert skipped is True and facts["folded"] is True
    assert facts["counts"] == {}
    assert facts["ahead"] is None and facts["flow"] is None


def test_open_slot_counts_overnight_batch_failure_after_previous_close(db):
    """09-15 실측 결함: 01:30·05:50 야간 실패가 08:10 개시에 0 으로 나왔다.
    직전 마감보다 앞선 실패는 그날 마감이 이미 보고했으니 안 센다."""
    today_s = briefing.today()
    prev = briefing.previous_workday(dt.date.fromisoformat(today_s)).isoformat()
    _write_json(prev, "close", "facts.json",
                {"schema": 2, "measured_at": "%sT19:00:00" % prev,
                 "folded": False})
    job = db.execute(
        "INSERT INTO batch_job(key,name,created,updated) VALUES(?,?,?,?)",
        ("nightly-x", "야간", "%sT00:00:00" % prev, "%sT00:00:00" % prev))
    for at, slot in (("%sT10:00:00" % prev, "before-close"),
                     ("%sT01:30:00" % today_s, "overnight")):
        db.execute("INSERT INTO batch_run(job_id,at,slot,ok,detail)"
                   " VALUES(?,?,?,?,?)", (job.lastrowid, at, slot, 0, "fail"))
    db.commit()
    facts, _ = briefing.collect("open", today_s, at="%sT07:10:00" % today_s)
    assert facts["window"] == {"since": "%sT19:00:00" % prev,
                               "until": "%sT07:10:00" % today_s,
                               "basis": "prev_close"}
    assert [b["slot"] for b in facts["done"]["batch_failed"]] == ["overnight"]
    assert facts["counts"]["batch_failed"] == 1


def test_collect_at_sets_measured_at_and_rejects_other_day(db):
    today_s = briefing.today()
    facts, _ = briefing.collect("close", today_s, at="%sT19:00:00" % today_s)
    assert facts["measured_at"] == "%sT19:00:00" % today_s
    yesterday = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    with pytest.raises(ValueError):
        briefing.collect("close", today_s, at="%sT19:00:00" % yesterday)
    with pytest.raises(ValueError):
        briefing.collect("close", today_s, at="%s 19:00" % today_s)


def test_cli_collect_accepts_at_and_rejects_bad_at(db, capsys):
    today_s = briefing.today()
    rc = briefing.main(["collect", "--slot", "close", "--day", today_s,
                        "--at", "%sT19:00:00" % today_s, "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["measured_at"] == "%sT19:00:00" % today_s
    rc = briefing.main(["collect", "--slot", "close", "--day", today_s,
                        "--at", "19:00"])
    assert rc == 1
    assert "--at" in capsys.readouterr().err


# ── note schema 2(이슈 #602) ────────────────────────────────────────────

def _facts_v2(**ahead):
    base = {"issues_due": [], "issues_stale": [], "issues_waiting": [],
            "handoffs": [], "memory_pending": [],
            "loose_ends": {"batch_failed": [], "merges_failed": [],
                           "decisions_open": []},
            "looks_done": {"merged_request": [], "decisions_settled": [],
                           "no_trace": []}}
    base.update(ahead)
    return {"schema": 2, "slot": "open", "ahead": base}


def _sugg(key, ref, **kw):
    s = {"title": "제안", "why": "왜", "basis": {"key": key, "ref": ref},
         "first_action": "첫 액션", "acceptance": "합격선 — 문서는 밖"}
    s.update(kw)
    return s


def test_load_note_v2_open_resolves_basis_and_takes_url_only_from_facts():
    day = briefing.today()
    url = briefing._issue_url(567)
    facts = _facts_v2(
        issues_waiting=[{"id": 567, "title": "대기", "tags": "wait:merge",
                         "url": url}],
        loose_ends={
            "batch_failed": [{"key": "nightly", "slot": "", "at": "",
                              "detail": ""}],
            "merges_failed": [],
            "decisions_open": [{"addr": "602.3", "issue": 602, "title": "결정",
                                "created": "", "url": briefing._issue_url(602)}]},
        handoffs=[{"repo": "claude-home", "worktree": "i602-x", "branch": "b",
                   "first_action": "재개", "path": "/nowhere"}])
    _write_note(day, "open", {"schema": 2, "verdict": "시작",
                              "first": "#567 확인", "suggestions": [
        _sugg("ahead.issues_waiting", 567, url="javascript:alert(1)"),
        _sugg("ahead.loose_ends.decisions_open", "602.3"),
        _sugg("ahead.handoffs", "i602-x"),
        _sugg("ahead.loose_ends.batch_failed", "nightly"),
        _sugg("ahead.issues_due", 999),
    ]})
    note, reason = briefing.load_note(day, "open", facts=facts)
    assert reason == "" and note["schema"] == 2 and note["first"] == "#567 확인"
    assert [(s["basis_ok"], s["url"]) for s in note["suggestions"]] == [
        (True, url), (True, briefing._issue_url(602)), (True, ""),
        (True, ""), (False, "")]
    assert note["suggestions"][0]["acceptance"] == "합격선 — 문서는 밖"


def test_load_note_v2_first_over_60_is_dropped_but_note_survives():
    day = briefing.today()
    _write_note(day, "open", {"schema": 2, "verdict": "시작",
                              "first": "가" * 61, "suggestions": []})
    note, reason = briefing.load_note(day, "open", facts=_facts_v2())
    assert reason == "" and note["first"] == ""


def test_load_note_v2_verdict_gate_still_drops_whole_note():
    day = briefing.today()
    _write_note(day, "close", {"schema": 2, "verdict": "가" * 201,
                               "threads": []})
    note, reason = briefing.load_note(day, "close")
    assert note is None and reason


def test_load_note_v2_close_clips_threads_and_keeps_int_issues():
    day = briefing.today()
    threads = [{"label": "라" * 50, "issues": [586, "574", True, 3.0],
                "happened": "가" * 250, "handled": "처리", "changed": None}
               for _ in range(8)]
    _write_note(day, "close", {"schema": 2, "verdict": "평가",
                               "threads": threads,
                               "baseline_note": "나" * 450})
    note, reason = briefing.load_note(day, "close")
    assert reason == ""
    assert len(note["threads"]) == briefing.NOTE_THREADS_MAX
    t = note["threads"][0]
    assert t["label"] == "라" * briefing.NOTE_LABEL_MAX
    assert t["issues"] == [586]
    assert len(t["happened"]) == briefing.NOTE_LINE_MAX and t["changed"] == ""
    assert len(note["baseline_note"]) == briefing.NOTE_BASELINE_MAX


def test_load_note_schema_1_still_reads_as_before():
    day = briefing.today()
    _write_note(day, "open", _valid_note())
    note, reason = briefing.load_note(day, "open")
    assert reason == "" and note["schema"] == 1
    assert note["summary_lines"] == ["줄 하나"]


def test_guide_names_every_basis_key_the_validator_accepts():
    """지침과 검증기는 한 파일에서 같이 바뀐다(spec §2.6) — 검증기가 받는 근거
    키가 지침 표에서 빠지면 세션은 그 근거를 못 쓴다."""
    text = briefing.guide_text("open", briefing.today())
    for key in briefing._BASIS_FIELDS:
        assert "`%s`" % key in text, key


def test_guide_cli_prints_note_path_for_the_slot(capsys):
    day = briefing.today()
    rc = briefing.main(["guide", "--slot", "close", "--day", day])
    out = capsys.readouterr().out
    assert rc == 0
    assert briefing.note_path(day, "close") in out
    assert "@NOTE_PATH@" not in out and "threads" in out
    rc = briefing.main(["guide", "--slot", "open", "--day", "../../etc"])
    assert rc == 1


# ── 날짜 너머: 줄기 이월과 아침 제안의 결말(이슈 #602) ──────────────────

def _write_open_facts(day, ahead):
    briefing._write_facts(day, "open", {"schema": 2, "slot": "open",
                                        "day": day, "ahead": ahead})


def test_history_reads_schema_2_close_threads_of_previous_workdays(db):
    today_d = dt.date.today()
    prev = briefing.previous_workday(today_d)
    prev2 = briefing.previous_workday(prev)
    _write_note(prev.isoformat(), "close", {"schema": 2, "verdict": "평가",
        "threads": [{"label": "SiteB 납품", "issues": [586], "happened": "a",
                     "handled": "b", "changed": "c"}]})
    _write_note(prev2.isoformat(), "close", _valid_note())
    facts, _ = briefing.collect("close", today_d.isoformat())
    assert facts["history_days"][:2] == [prev.isoformat(), prev2.isoformat()]
    assert len(facts["history_days"]) == briefing.HISTORY_DAYS
    assert facts["history"] == [{"date": prev.isoformat(),
                                 "label": "SiteB 납품", "issues": [586]}]


def test_baseline_judges_issue_suggestions(db):
    today_s = briefing.today()
    at = "%sT10:00:00" % today_s
    closed_iid = tracker.create(db, "오늘 닫힌 제안", size="M")
    progressed_iid = tracker.create(db, "리포트만 낸 제안", size="M")
    untouched_iid = tracker.create(db, "손 안 댄 제안", size="M")
    outside_iid = tracker.create(db, "제안 밖에서 닫힘", size="M")
    db.execute("UPDATE issue SET state='done', done_at=? WHERE id IN (?, ?)",
               (at, closed_iid, outside_iid))
    db.execute("INSERT INTO issue_report(issue_id,title,bytes,created)"
               " VALUES(?,?,?,?)", (progressed_iid, "r", 1, at))
    db.commit()
    rows = [{"id": i, "title": "t", "due": "", "promised": "",
             "url": briefing._issue_url(i)}
            for i in (closed_iid, progressed_iid, untouched_iid)]
    _write_open_facts(today_s, _facts_v2(issues_due=rows)["ahead"])
    _write_note(today_s, "open", {"schema": 2, "verdict": "시작", "suggestions": [
        _sugg("ahead.issues_due", closed_iid, title="A"),
        _sugg("ahead.issues_due", progressed_iid, title="B"),
        _sugg("ahead.issues_due", untouched_iid, title="C"),
        _sugg("ahead.issues_due", 99999, title="D")]})
    facts, _ = briefing.collect("close", today_s)
    assert facts["baseline_status"] == "ok"
    got = {i["title"]: (i["outcome"], i["evidence"]) for i in facts["baseline"]}
    assert got["A"] == ("closed", "닫힘 10:00")
    assert got["B"] == ("progressed", "리포트 1")
    assert got["C"] == ("untouched", "창 안에 흔적 없음")
    assert got["D"] == ("unknown", "근거 확인 안 됨")
    assert facts["baseline_outside"]["total"] == 1
    assert [r["id"] for r in facts["baseline_outside"]["issues"]] == [outside_iid]


def test_baseline_judges_handoff_suggestions(db, tmp_path):
    today_s = briefing.today()
    gone = tmp_path / "gone"
    edited = tmp_path / "edited"
    stale = tmp_path / "stale"
    removed = tmp_path / "removed"
    for p in (edited, stale, removed):
        p.mkdir()
    (edited / "HANDOFF.md").write_text("첫 액션: x\n", encoding="utf-8")
    (stale / "HANDOFF.md").write_text("첫 액션: y\n", encoding="utf-8")
    old = (dt.datetime.now() - dt.timedelta(days=3)).timestamp()
    os.utime(stale / "HANDOFF.md", (old, old))

    def hand(name, path):
        return {"repo": "r", "worktree": name, "branch": name,
                "first_action": "", "path": str(path)}
    _write_open_facts(today_s, _facts_v2(handoffs=[
        hand("gone", gone), hand("edited", edited), hand("stale", stale),
        hand("removed", removed)])["ahead"])
    _write_note(today_s, "open", {"schema": 2, "verdict": "시작", "suggestions": [
        _sugg("ahead.handoffs", n, title=n)
        for n in ("gone", "edited", "stale", "removed")]})
    facts, _ = briefing.collect("close", today_s)
    assert {i["title"]: i["outcome"] for i in facts["baseline"]} == {
        "gone": "closed", "edited": "progressed", "stale": "untouched",
        "removed": "progressed"}


def test_baseline_judges_failed_merge_and_leaves_unmeasurable_unknown(db):
    today_s = briefing.today()
    iid = tracker.create(db, "머지 실패였던 이슈", size="M")
    _insert_mr(db, iid, "i9-fix", "merged", "%sT11:00:00" % today_s)
    db.commit()

    def mf(branch):
        return {"id": iid, "branch": branch, "repo": "edge", "at": "",
                "detail": ""}
    _write_open_facts(today_s, _facts_v2(
        memory_pending=[{"file": "m.md", "text": "⏸ 줄", "issues": [],
                         "url": ""}],
        loose_ends={"batch_failed": [{"key": "nightly", "slot": "", "at": "",
                                      "detail": ""}],
                    "merges_failed": [mf("i9-fix"), mf("i9-other")],
                    "decisions_open": []})["ahead"])
    _write_note(today_s, "open", {"schema": 2, "verdict": "시작", "suggestions": [
        _sugg("ahead.loose_ends.merges_failed", "i9-fix", title="fix"),
        _sugg("ahead.loose_ends.merges_failed", "i9-other", title="other"),
        _sugg("ahead.memory_pending", "m.md", title="mem"),
        _sugg("ahead.loose_ends.batch_failed", "nightly", title="batch")]})
    facts, _ = briefing.collect("close", today_s)
    assert {i["title"]: i["outcome"] for i in facts["baseline"]} == {
        "fix": "closed", "other": "untouched", "mem": "unknown",
        "batch": "unknown"}


def test_baseline_memory_line_judges_every_issue_it_points_at(db):
    """메모리 줄은 이슈를 여럿 가리킨다 — 전부 닫혔을 때만 닫힘이다.
    첫 번호만 재던 3회차 결함: 줄이 #595(닫힘)·#608(열림)을 가리키자
    #608 을 기다리는 제안이 닫힘으로 나왔다."""
    today_s = briefing.today()
    at = "%sT10:00:00" % today_s
    done = tracker.create(db, "메모리 줄의 닫힌 이슈", size="M")
    left = tracker.create(db, "메모리 줄의 열린 이슈", size="M")
    both_a = tracker.create(db, "둘 다 닫힌 줄 1", size="M")
    both_b = tracker.create(db, "둘 다 닫힌 줄 2", size="M")
    outside_iid = tracker.create(db, "제안 밖에서 닫힘", size="M")
    db.execute("UPDATE issue SET state='done', done_at=? WHERE id IN"
               " (?, ?, ?, ?)", (at, done, both_a, both_b, outside_iid))
    db.execute("INSERT INTO issue_report(issue_id,title,bytes,created)"
               " VALUES(?,?,?,?)", (left, "r", 1, at))
    db.commit()

    def mem(name, issues):
        return {"file": name, "text": "⏸ 줄", "issues": issues, "url": ""}

    _write_open_facts(today_s, _facts_v2(memory_pending=[
        mem("a.md", [done, left]), mem("b.md", [both_a, both_b]),
        mem("c.md", [done])])["ahead"])
    _write_note(today_s, "open", {"schema": 2, "verdict": "시작", "suggestions": [
        _sugg("ahead.memory_pending", "a.md", title="A"),
        _sugg("ahead.memory_pending", "b.md", title="B"),
        _sugg("ahead.memory_pending", "c.md", title="C")]})
    facts, _ = briefing.collect("close", today_s)
    got = {i["title"]: (i["outcome"], i["evidence"]) for i in facts["baseline"]}
    assert got["A"] == ("progressed", "#%d 리포트 1" % left)
    assert got["B"] == ("closed", "#%d 닫힘 10:00 · 2건 모두 닫힘" % both_a)
    assert got["C"] == ("closed", "닫힘 10:00")
    assert [r["id"] for r in facts["baseline_outside"]["issues"]] == [
        outside_iid], "줄이 가리킨 닫힌 이슈는 제안 밖이 아니다"


def test_baseline_memory_line_with_some_closed_is_at_least_progressed(db):
    """닫힌 것을 아예 빼고 재면 여덟 중 일곱을 닫은 날 「손 안 댐」이 된다.
    창 안에 닫힌 것이 있으면 줄은 최소한 진척이다(4회차 리뷰 I-2)."""
    today_s = briefing.today()
    at = "%sT10:00:00" % today_s
    shut = tracker.create(db, "오늘 닫은 이슈", size="M")
    left = tracker.create(db, "흔적 없는 이슈", size="M")
    db.execute("UPDATE issue SET state='done', done_at=? WHERE id=?",
               (at, shut))
    db.commit()
    _write_open_facts(today_s, _facts_v2(memory_pending=[
        {"file": "a.md", "text": "⏸ 줄", "issues": [shut, left], "url": ""}
    ])["ahead"])
    _write_note(today_s, "open", {"schema": 2, "verdict": "시작",
                                  "suggestions": [
                                      _sugg("ahead.memory_pending", "a.md",
                                            title="A")]})
    facts, _ = briefing.collect("close", today_s)
    assert [(i["outcome"], i["evidence"]) for i in facts["baseline"]] == [
        ("progressed", "#%d 닫힘 10:00 · 남은 이슈 있음" % shut)]


def test_baseline_judges_answered_decision_as_closed(db):
    """사람이 결정에 답해도 이슈엔 자국이 안 남는다 — 이슈 흔적으로만 재면
    오늘 답한 결정이 「손 안 댐」으로 나온다(4회차 리뷰 I-1)."""
    today_s = briefing.today()
    answered = tracker.create(db, "답한 결정의 이슈", size="M")
    still = tracker.create(db, "아직 열린 결정의 이슈", size="M")
    tracker.add_decision(db, answered, title="할까?", body="")
    tracker.add_decision(db, still, title="이건?", body="")
    db.execute("UPDATE issue_decision SET state='answered', answered_at=?"
               " WHERE issue_id=?", ("%sT14:03:00" % today_s, answered))
    db.commit()
    rows = [{"addr": "%d.1" % i, "issue": i, "title": "t", "created": "",
             "url": briefing._issue_url(i)} for i in (answered, still)]
    _write_open_facts(today_s, _facts_v2(
        loose_ends={"batch_failed": [], "merges_failed": [],
                    "decisions_open": rows})["ahead"])
    _write_note(today_s, "open", {"schema": 2, "verdict": "시작",
                                  "suggestions": [
        _sugg("ahead.loose_ends.decisions_open", "%d.1" % answered, title="A"),
        _sugg("ahead.loose_ends.decisions_open", "%d.1" % still, title="B")]})
    facts, _ = briefing.collect("close", today_s)
    got = {i["title"]: (i["outcome"], i["evidence"]) for i in facts["baseline"]}
    assert got["A"] == ("closed", "결정에 답함 14:03")
    assert got["B"] == ("untouched", "창 안에 흔적 없음")


def test_baseline_status_without_open_note_and_with_schema_1_note(db):
    today_s = briefing.today()
    facts, _ = briefing.collect("close", today_s)
    assert (facts["baseline"], facts["baseline_status"]) == (None, "no_note")
    _write_note(today_s, "open", _valid_note(
        suggestions=[{"title": "옛 제안", "why": "", "url": ""}]))
    facts, _ = briefing.collect("close", today_s)
    assert facts["baseline_status"] == "schema1"
    assert facts["baseline"] == [{"title": "옛 제안", "basis": None,
                                  "outcome": "unknown",
                                  "evidence": "개시 note 가 schema 1 이다"}]


def test_open_slot_has_no_baseline(db):
    facts, _ = briefing.collect("open", briefing.today())
    assert facts["baseline"] is None and facts["baseline_outside"] is None
    assert facts["baseline_status"] is None


def test_resolve_basis_strips_hash_prefix_from_ref():
    """Task 4 리뷰 이연 Minor — `_resolve_basis` 가 `ref` 의 `#` 접두를 벗기는
    경로는 baseline 이 실사용하는데(세션이 `"#602"` 처럼 쓸 수 있다) 그물이
    없었다. `ahead.issues_due` 의 `id` 필드로 직접 잰다."""
    facts = _facts_v2(issues_due=[{"id": 602, "title": "t", "due": "",
                                   "promised": "",
                                   "url": briefing._issue_url(602)}])
    item = briefing._resolve_basis(facts, "ahead.issues_due", "#602")
    assert item is not None and item["id"] == 602


# ── 렌더 v2 와 알림 제목(이슈 #602) ─────────────────────────────────────

def _render(facts, day, slot):
    note, reason = briefing.load_note(day, slot, facts=facts)
    return briefing.render_report(facts, note, reason).decode("utf-8")


def test_basis_labels_cover_every_basis_key():
    assert set(briefing._BASIS_LABEL) == set(briefing._BASIS_FIELDS)


def test_open_v2_puts_user_actions_first_and_marks_unverified_basis(db):
    day = briefing.today()
    iid = tracker.create(db, "결정 기다림", size="M")
    tracker.add_decision(db, iid, title="계속?", body="")
    due = tracker.create(db, "기한 지남", due=(
        dt.date.today() - dt.timedelta(days=1)).isoformat(), size="M")
    facts, _ = briefing.collect("open", day)
    _write_note(day, "open", {"schema": 2, "verdict": "결정부터 푼다",
                              "first": "결정 답하기", "suggestions": [
        _sugg("ahead.issues_due", due, title="기한 이슈 처리"),
        _sugg("ahead.loose_ends.decisions_open", "%d.1" % iid,
              title="결정에 답하기"),
        _sugg("ahead.issues_due", 99999, title="없는 근거")]})
    out = _render(facts, day, "open")
    assert (out.index("너만 풀 수 있는 것") < out.index("결정에 답하기")
            < out.index("오늘 이 셋") < out.index("기한 이슈 처리"))
    assert "근거 확인 안 됨" in out
    assert 'href="%s"' % html.escape(briefing._issue_url(iid)) in out
    assert "첫 액션" in out and "합격선 초안" in out


def test_open_v2_draws_looks_done_candidates_even_without_note(db):
    day = briefing.today()
    iid = tracker.create(db, "머지만 남음", size="M")
    _insert_mr(db, iid, "i1-a", "merged", briefing._now())
    # 컨트롤러 판정 1 — `_overnight_block` 이 `done["merges"]`(`_merge_entry`
    # 가 DB `detail` 컬럼을 `sha` 키로 담는다)에서 실패 머지를 뽑아
    # `_merges_failed_table`(그 표는 `detail` 키를 읽는다)로 넘기면 내용 칸이
    # 늘 빈다 — 실패 머지의 내용 문구가 개시 페이지에 실제로 뜨는지 직접 잰다.
    # `since 5초 전`은 `collect()` 내부의 새 `_now()` 호출과 초 단위로 동시에
    # 찍혀 창 상한(`updated<until`, 배타)에서 잘리는 경합을 피한다.
    failed_iid = tracker.create(db, "머지 실패", size="M")
    _insert_mr(db, failed_iid, "i9-fail", "failed",
              (dt.datetime.now() - dt.timedelta(seconds=5)
               ).strftime("%Y-%m-%dT%H:%M:%S"), detail="빌드 실패: 테스트 낙제")
    db.commit()
    facts, _ = briefing.collect("open", day)
    out = _render(facts, day, "open")
    assert "판단 없음" in out
    assert "닫거나 접을 후보" in out and "머지된 요청이 있다" in out
    assert "간밤에 생긴 일" in out
    assert "빌드 실패: 테스트 낙제" in out


def test_close_v2_shows_baseline_threads_streak_and_flow(db):
    today_d = dt.date.today()
    day = today_d.isoformat()
    prev = briefing.previous_workday(today_d).isoformat()
    thread = {"label": "관제소 수리", "issues": [576],
              "happened": "비용 집계가 틀렸다", "handled": "relay 집계를 고쳤다",
              "changed": "빠진 몫 카드가 보인다"}
    _write_note(prev, "close", {"schema": 2, "verdict": "어제",
                                "threads": [thread]})
    opened = tracker.create(db, "오늘 열림", size="M")
    db.execute("UPDATE issue SET created=? WHERE id=?",
               ("%sT10:00:00" % day, opened))
    db.commit()
    facts, _ = briefing.collect("close", day)
    _write_note(day, "close", {"schema": 2, "verdict": "수리 판이 닫혀 간다",
                               "threads": [thread],
                               "baseline_note": "아침 기록이 없었다."})
    out = _render(facts, day, "close")
    assert (out.index("아침 제안의 결말") < out.index("<h2>줄기</h2>")
            < out.index("<h2>흐름</h2>"))
    assert "2일째" in out
    assert "아침 제안 기록이 없다" in out
    assert "순증" in out and "+1" in out


def test_schema_1_facts_and_note_render_with_the_legacy_layout():
    """09-14, 09-15 실물(schema 1)은 계속 1차 배치로 그려진다."""
    day = briefing.today()
    facts = {"schema": 1, "slot": "close", "day": day, "about": day,
             "measured_at": "%sT19:00:40" % day,
             "window": {"since": "%sT00:00:00" % day,
                        "until": "%sT00:00:00" % day},
             "holiday": {"skip": False, "reason": "", "guard": "ok"},
             "done": {"issues_closed": [], "reports": [], "merges": [],
                      "git": {}, "worktrees_archived": [], "batch_failed": []},
             "ahead": None,
             "counts": {"issues_closed": 3, "issues_closed_machine": 0,
                        "reports": 0, "merges": 0, "merges_failed": 0,
                        "commits": 0, "worktrees_archived": 0,
                        "batch_failed": 0}}
    _write_note(day, "close", _valid_note())
    out = _render(facts, day, "close")
    assert "무엇을 했나" in out and "오늘은 조용했다." in out


def test_v1_layout_survives_a_schema_2_note_without_summary_lines():
    """컨트롤러 판정 2 — facts 가 schema 1(1차 실물)인데 note.json 만 새 지침
    (schema 2)으로 다시 쓰이면(재발행 등) `render_report` 는 여전히 1차
    배치로 그린다. schema 2 note 에는 `summary_lines` 키가 아예 없으므로
    `note["summary_lines"]` 직접 첨자는 KeyError 를 낸다 — 죽지 않는지 잰다."""
    day = briefing.today()
    facts = {"schema": 1, "slot": "open", "day": day, "about": day,
             "measured_at": "%sT07:10:00" % day,
             "window": {"since": "%sT00:00:00" % day,
                        "until": "%sT07:10:00" % day},
             "holiday": {"skip": False, "reason": "", "guard": "ok"},
             "done": {"issues_closed": [], "reports": [], "merges": [],
                      "git": {}, "worktrees_archived": [], "batch_failed": []},
             "ahead": None,
             "counts": {"issues_closed": 0, "issues_closed_machine": 0,
                        "reports": 0, "merges": 0, "merges_failed": 0,
                        "commits": 0, "worktrees_archived": 0,
                        "batch_failed": 0}}
    _write_note(day, "open", {"schema": 2, "verdict": "새 지침으로 다시 씀",
                              "first": "", "suggestions": []})
    out = _render(facts, day, "open")
    assert "새 지침으로 다시 씀" in out
    assert "<script" not in out


def test_v2_escapes_session_written_strings_and_has_no_script(db):
    day = briefing.today()
    hostile = '<script>alert(1)</script><img src=x onerror=1>'
    facts, _ = briefing.collect("close", day)
    _write_note(day, "close", {"schema": 2, "verdict": hostile,
                               "baseline_note": hostile, "threads": [
        {"label": hostile[:40], "issues": [1], "happened": hostile,
         "handled": hostile, "changed": hostile}]})
    out = _render(facts, day, "close")
    assert "<script" not in out and "<img" not in out
    assert _ON_ATTR_RE.search(out) is None


def test_v2_escapes_open_slot_session_strings(db):
    """개시 칸의 제안·닫을 후보도 세션이 쓴 문자열을 담는다 — 마감만 재던
    그물은 개시 쪽 `_esc` 를 지워도 초록이었다(4회차 리뷰 Minor)."""
    day = briefing.today()
    hostile = '<script>alert(1)</script><img src=x onerror=1>'
    iid = tracker.create(db, hostile, size="M")
    db.execute("UPDATE issue SET state='done', done_at=? WHERE id=?",
               ("%sT10:00:00" % day, iid))
    db.commit()
    facts, _ = briefing.collect("open", day)
    _write_note(day, "open", {"schema": 2, "verdict": hostile,
                              "first": hostile, "suggestions": [
        {"title": hostile[:40], "why": hostile, "basis": {"key": "없음",
         "ref": hostile}, "first_action": hostile, "acceptance": hostile}]})
    out = _render(facts, day, "open")
    assert "<script" not in out and "<img" not in out
    assert _ON_ATTR_RE.search(out) is None


def test_report_declares_viewport_for_phone_in_both_slots(db):
    """알림을 눌러 폰으로 여는 페이지다 — 선언이 빠지면 980px 로 그려져
    글자가 40% 크기로 뜬다(#629)."""
    day = briefing.today()
    for slot in ("open", "close"):
        facts, _ = briefing.collect(slot, day)
        out = _render(facts, day, slot)
        assert '<meta name="viewport" content="width=device-width' in out


def test_table_of_three_or_more_columns_stacks_with_labels_on_phone():
    """3열 이상만 폰에서 카드로 쌓는다 — 2열(흐름·성과)은 390px 에 그대로
    들어가 쌓으면 길이만 두 배가 된다. 머리글은 셀마다 이스케이프해 싣고,
    머리글보다 많은 셀도 버리지 않는다."""
    wide = briefing._table(("제안", '근거 "&"', "결말"),
                           [("가", "", "닫힘", "넷째")])
    assert '<table class="st">' in wide
    assert '<td data-label="근거 &quot;&amp;&quot;"></td>' in wide
    assert '<td data-label="">넷째</td>' in wide
    assert "<thead>" in wide and "<tbody>" in wide

    narrow = briefing._table(("항목", "수"), [("열림", "3")])
    assert 'class="st"' not in narrow
    assert '<td data-label="수">3</td>' in narrow


def test_notification_titles_carry_first_or_verdict_not_counts(db):
    day = briefing.today()
    mmdd = day[5:]
    facts, _ = briefing.collect("open", day)
    note = {"schema": 2, "verdict": "결정부터", "first": "#567 라이브 확인",
            "suggestions": []}
    title, body = briefing._notification_text(facts, note)
    assert title == "개시 %s — #567 라이브 확인" % mmdd
    assert "어제" not in title and body.splitlines()[0] == "결정부터"
    note2 = dict(note, first="", suggestions=[
        {"title": "첫 제안", "basis": {}, "basis_ok": False}])
    assert briefing._notification_text(facts, note2)[0] == (
        "개시 %s — 첫 제안" % mmdd)
    assert briefing._notification_text(facts, None)[0] == (
        "개시 %s — 판단 없음" % mmdd)

    close_facts, _ = briefing.collect("close", day)
    title, body = briefing._notification_text(
        close_facts, {"schema": 2, "verdict": "가" * 120, "threads": []})
    assert title.startswith("마감 %s — " % mmdd)
    assert len(title) == briefing.TITLE_MAX and title.endswith("…")
    assert "순증" in body and len(body.splitlines()) <= 4


# ── 리포트 본문의 이슈 참조 링크(이슈 #715 작업 4) ──────────────────────
#
# 브리핑 화면은 **구운 파일을 그대로 서빙**한다 — 링크는 굽는 시점에 걸고,
# 지난 리포트는 안 바뀐다. 리포트 CSS 에는 `#1e88e5` 같은 색값이 있으므로
# 치환은 본문에만 건다(머리글·스타일은 안 지난다).

def test_report_links_existing_issue_ref_in_commit_subject(db, monkeypatch,
                                                           tmp_path):
    day = briefing.today()
    iid = tracker.create(db, "실존 이슈", size="M")
    gone = iid + 9999
    sep = briefing._SEP
    at = "%sT09:00:00" % day
    subject = "[#%d] 고침 — 후속 #%d" % (iid, gone)

    def fake_git(path, *args, **kwargs):
        if args[:2] == ("rev-parse", "--verify"):
            return 0, "cafef00d\n"
        if args[0] == "log" and "--no-walk" in args:
            return 0, ""
        if args[0] == "log":
            return 0, "aaa1%s%s%s%s\n" % (sep, subject, sep, at)
        return 1, ""
    monkeypatch.setattr(briefing, "_git", fake_git)
    monkeypatch.setattr(briefing, "REPOS", (("R", str(tmp_path), "main"),))

    facts, _skipped = briefing.collect("close", day)
    note, reason = briefing.load_note(day, "close")
    html_out = briefing.render_report(facts, note, reason).decode("utf-8")

    assert '<a href="/issues/%d">#%d</a>' % (iid, iid) in html_out
    assert '/issues/%d"' % gone not in html_out
    assert "#%d" % gone in html_out


def test_report_does_not_link_css_color_values(db):
    """리포트 CSS 의 `#1e88e5` 류는 이슈 번호가 아니다 — 본문만 지난다."""
    day = briefing.today()
    facts, _skipped = briefing.collect("close", day)
    note, reason = briefing.load_note(day, "close")
    html_out = briefing.render_report(facts, note, reason).decode("utf-8")
    style = html_out[html_out.index("<style>"):html_out.index("</style>")]
    assert "<a href=" not in style


def test_report_link_survives_unreadable_tracker_db(db, monkeypatch):
    """확인을 못 하면 아무것도 안 링크한다 — 리포트 자체는 그대로 구워진다."""
    day = briefing.today()
    facts, _skipped = briefing.collect("close", day)
    note, reason = briefing.load_note(day, "close")
    monkeypatch.setattr(briefing, "_connect_ro",
                        lambda: (_ for _ in ()).throw(RuntimeError("db")))
    html_out = briefing.render_report(facts, note, reason).decode("utf-8")
    assert "브리핑" in html_out


# ── #712 기한부 보관 — 「앞으로」는 가리고 「지나온」은 안 가린다 ─────────
# 브리핑은 두 얼굴이다. 앞 절(마감·정체·대기·닫을 후보)은 "무엇을 할까"라
# 보관분이 끼면 화면이 다시 그 일을 내민다. 뒤 절(흐름·닫힌 건수)은 "무엇이
# 있었나"라 가리면 지나간 총계가 조용히 갈린다.

def _archived(db, title, **kw):
    """오늘 이후까지 보관된 이슈 하나."""
    iid = tracker.create(db, title, size="M", **kw)
    until = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    assert tracker.archive(db, iid, until)
    return iid


def test_ahead_due_rows_hide_archived(db):
    day = dt.date.today().isoformat()
    live = tracker.create(db, "마감 임박", due=day, size="M")
    gone = _archived(db, "보관된 마감 임박", due=day)
    ids = {r["id"] for r in briefing._issues_due_rows(db, day)}
    assert live in ids and gone not in ids


def test_ahead_stale_rows_hide_archived(db):
    today_d = dt.date.today()
    live = tracker.create(db, "정체", size="M")
    gone = _archived(db, "보관된 정체")
    old = _old(tracker.STALE_DAYS + 5)
    for iid in (live, gone):
        db.execute("UPDATE issue SET updated=? WHERE id=?", (old, iid))
    db.commit()
    ids = {r["id"] for r in briefing._issues_stale_rows(db, today_d)}
    assert live in ids and gone not in ids


def test_ahead_waiting_rows_hide_archived(db):
    live = tracker.create(db, "머지 대기", tags="wait:merge", size="M")
    gone = _archived(db, "보관된 머지 대기", tags="wait:merge")
    ids = {r["id"] for r in briefing._issues_waiting_rows(db)}
    assert live in ids and gone not in ids


def test_looks_done_hides_archived(db):
    now = briefing._now()
    live = tracker.create(db, "흔적 없음", size="M")
    gone = _archived(db, "보관된 흔적 없음")
    for iid in (live, gone):
        db.execute("UPDATE issue SET created=? WHERE id=?", (_old(8), iid))
    db.commit()
    got = briefing._looks_done(db, now)
    ids = {r["id"] for r in got["no_trace"]}
    assert live in ids and gone not in ids


def test_velocity_counters_still_count_archived(db):
    """지나온 총계는 안 가린다 — 가리면 "9/15 는 30건을 닫고 41건이 열렸다"
    같은 실측이 보관 여부에 따라 달라진다."""
    since, until = "2000-01-01T00:00:00", "2999-01-01T00:00:00"
    _archived(db, "보관분")
    flow = briefing._flow(db, since, until)
    assert flow["created"] == 1 and flow["open_now"] == 1
    done = tracker.create(db, "닫고 보관", size="M")
    until_day = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    assert tracker.update(db, done, state="done")
    assert tracker.archive(db, done, until_day)
    assert done in [r["id"] for r in briefing._closed_in_window(db, since, until)]


def test_clip_suggestions_folds_legacy_http_console_urls(legacy_console_base):
    """schema 1 브리핑의 제안 링크 — 전환 전 note 의 옛 http URL 이 링크를 잃지 않는다(#732)."""
    old = legacy_console_base
    base = config.OPS_SVC_BASE.rstrip("/")
    out = briefing._clip_suggestions([
        {"title": "a", "url": old + "/issues/1"},
        {"title": "b", "url": "javascript:alert(1)"},
    ])
    assert [s["url"] for s in out] == [base + "/issues/1", ""]


# ── 「나」와 저장소에서 짓는 값(이슈 #1051) ─────────────────────────────────

def _briefing_child(tmp_path, site_text, code):
    """사이트 설정을 준 자식 프로세스에서 briefing 을 싣는다 — 상수는 import 때 정해진다."""
    import subprocess
    site = tmp_path / "site.toml"
    site.write_text(site_text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(site))
    p = subprocess.run([sys.executable, "-c", "import sys; sys.path[:0] = sys.argv[1:3]\n" + code,
                        ghelpers.PLUGIN_DIR, ghelpers.WD], env=env, capture_output=True, text=True,
                       timeout=120, cwd=str(tmp_path))
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_author_filters_from_me(tmp_path):
    got = _briefing_child(tmp_path, '[me]\nname = "사용자"\nemail = "user@example.com"\n',
                          "import json, briefing; print(json.dumps(briefing.AUTHOR_FILTERS))")
    assert got == ["--author=user@example.com", "--author=사용자"]
    got = _briefing_child(tmp_path, '[me]\nemail = "user@example.com"\n',
                          "import json, briefing; print(json.dumps(briefing.AUTHOR_FILTERS))")
    assert got == ["--author=user@example.com"]
    got = _briefing_child(tmp_path, "", "import json, briefing; print(json.dumps(briefing.AUTHOR_FILTERS))")
    assert got == []


def test_no_author_means_no_git_section(tmp_path, monkeypatch):
    """작성자를 모르면 git 활동을 안 모은다 — 필터 없는 `git log` 는 남의 커밋까지 센다."""
    calls = []
    monkeypatch.setattr(briefing, "_git", lambda *a, **k: calls.append(a) or (0, ""))
    monkeypatch.setattr(briefing, "REPOS", (("Repo", str(tmp_path), "main"),))
    monkeypatch.setattr(briefing, "AUTHOR_FILTERS", ())
    assert briefing._all_repo_git_facts("2026-01-01T00:00:00", "2026-01-02T00:00:00") == ({}, 0)
    assert calls == []


def test_memory_indexes_follow_repo_slugs(tmp_path):
    """메모리 색인 기본값은 `REPOS` 의 저장소 경로를 Claude 프로젝트 슬러그(절대경로의 영숫자 밖
    글자를 `-` 로)로 바꿔 짓는다."""
    got = _briefing_child(tmp_path, "", "import json, briefing\n"
                          "print(json.dumps([briefing.MEMORY_INDEXES, [r[1] for r in briefing.REPOS]]))")
    indexes, repo_paths = got
    home = str(tmp_path)
    want = []
    for p in repo_paths:
        slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.expanduser(p.replace("~", home, 1)))
        want.append(f"{home}/.claude/projects/{slug}/memory/MEMORY.md")
    assert indexes == want
    assert len(want) == 2


def test_open_decision_rows_skip_other_peoples_asks(tmp_path):
    """브리핑의 열린 결정에 남의 요청의 물음은 안 든다 — 받은 사람이 나이고 답을 기다릴 때만 든다(이슈 #20494 판 2, M-3)."""
    from ask_copy_fixture import apply_changes, console_at, send_changes
    changes = send_changes(5001, "alice", "bob", 2)
    alice, bob = console_at(tmp_path / "a.db", "alice"), console_at(tmp_path / "b.db", "bob")
    try:
        for c, me in ((alice, "alice"), (bob, "bob")):
            apply_changes(c, changes, me)
        assert briefing._decisions_open_rows(alice) == []
        assert [r["addr"] for r in briefing._decisions_open_rows(bob)] == ["5001.1", "5001.2"]
    finally:
        alice.close()
        bob.close()
