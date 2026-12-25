"""#703 — AI 분류기(spec §8). 제안이지 확정이 아니다.

앞 12개(candidates·parse_suggestion)와 `test_apply_writes_*` 넷은 태스크
브리프의 시나리오를 그대로 옮긴 것이다 — 다만 `test_apply_does_not_touch_updated`
는 두 군데를 고쳤다(주석에 이유를 적었다): ① `issue_log` 컬럼은 `note` 가
아니라 `text` 다(스키마 실측, tracker.py:156) ② `updated` 를 같은 초 안에서
비교하면 이를 밀어 버리는 돌연변이도 초록을 낸다 — 과거 리터럴로 박아 둔다.

`# ── 브리프 밖 ──` 표식 아래는 컨트롤러의 네 룰링을 코드로 읽다가 찾은 추가
경계·실행 층 검증이다 — 각자 이유를 docstring 에 적었고 report 에도 정리했다."""
import json
import os
import shlex
import sqlite3
import sys

import pytest

import claude_run
import defaults
import driver
import helpers
import issue_summary
import issue_triage
import tracker
from config import CLAUDE_BIN
from helpers import _REAL_ISSUE_TRIAGE_SPAWN


# ── candidates ──────────────────────────────────────────────────────────

def test_candidates_excludes_hold(conn):
    """hold 12건은 12/12 가 owner='' 라 조건만으로는 후보에 들어온다.

    이미 사람 차례로 서 있는 것을 분류해 봐야 판정 큐만 부푼다 —
    triage_chip 규칙 1 과 같은 논거다."""
    tracker.set_src("web", "t")
    try:
        held = tracker.create(conn, "보류 중", size="M", state="hold")
        opened = tracker.create(conn, "열린 것", size="M")
    finally:
        tracker.clear_src()
    ids = [r["id"] for r in issue_triage.candidates(conn)]
    assert opened in ids
    assert held not in ids


def test_candidates_excludes_already_owned(conn):
    tracker.set_src("web", "t")
    try:
        owned = tracker.create(conn, "위임됨", size="M", owner="claude")
        hinted = tracker.create(conn, "제안됨", size="M")
    finally:
        tracker.clear_src()
    tracker.set_owner_hint(conn, hinted, "claude")
    ids = [r["id"] for r in issue_triage.candidates(conn)]
    assert owned not in ids
    assert hinted not in ids


def test_candidates_excludes_idea(conn):
    tracker.set_src("web", "t")
    try:
        idea = tracker.create(conn, "생각거리", kind="idea")
    finally:
        tracker.clear_src()
    assert idea not in [r["id"] for r in issue_triage.candidates(conn)]


def test_candidates_respects_limit(conn):
    """회당 상한 15건. issue_summary 는 호출당 예산 0.50 · 타임아웃 180초라
    43건을 한 tick 에 밀어 넣으면 배치 하나가 수십 분을 물고 예산이 한 번에
    튄다. 나머지는 다음 tick 이 잡는다."""
    tracker.set_src("web", "t")
    try:
        for i in range(20):
            tracker.create(conn, f"이슈 {i}", size="M")
    finally:
        tracker.clear_src()
    assert len(issue_triage.candidates(conn)) == 15
    assert len(issue_triage.candidates(conn, limit=3)) == 3


# ── parse_suggestion ────────────────────────────────────────────────────

def test_parse_suggestion_reads_json():
    sug = issue_triage.parse_suggestion(
        '{"size": "L", "owner_hint": "claude", "deps": [367], "reason": "부모 머지 뒤"}')
    assert sug == {"size": "L", "owner_hint": "claude",
                   "deps": [367], "reason": "부모 머지 뒤"}


def test_parse_suggestion_tolerates_fenced_block():
    """모델이 ```json 울타리를 씌우는 일이 흔하다."""
    sug = issue_triage.parse_suggestion(
        '```json\n{"size": "S", "owner_hint": "me", "deps": [], "reason": "확인만"}\n```')
    assert sug["size"] == "S"


def test_parse_suggestion_rejects_bad_size():
    assert issue_triage.parse_suggestion(
        '{"size": "XL", "owner_hint": "me", "deps": [], "reason": ""}') is None


def test_parse_suggestion_rejects_bad_owner():
    assert issue_triage.parse_suggestion(
        '{"size": "S", "owner_hint": "bob", "deps": [], "reason": ""}') is None


def test_parse_suggestion_rejects_nonlist_deps():
    assert issue_triage.parse_suggestion(
        '{"size": "S", "owner_hint": "me", "deps": "367", "reason": ""}') is None


def test_parse_suggestion_rejects_garbage():
    assert issue_triage.parse_suggestion("모르겠습니다") is None


# ── 브리프 밖: parse_suggestion 경계 하나 더 ────────────────────────────

def test_parse_suggestion_rejects_bool_deps():
    """`isinstance(True, int)` 는 파이썬에서 참이다 — bool 을 안 뺀 `isinstance(x,
    int)` 만 쓰면 `"deps": [true]` 가 이슈 #1 을 가리키는 정수 1 로 둔갑해
    받아들여진다. `issue_summary._as_int` 가 이미 이 함정을 피하는 관용구
    (`isinstance(v, int) and not isinstance(v, bool)`)를 쓰고 있어 그대로
    맞춘다."""
    assert issue_triage.parse_suggestion(
        '{"size": "S", "owner_hint": "me", "deps": [true], "reason": ""}') is None


# ── apply ────────────────────────────────────────────────────────────────

def test_apply_writes_size_directly(conn):
    """size 는 틀려도 대가가 작다 — 정렬이 조금 어긋날 뿐이다."""
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "이슈", size="M")
    finally:
        tracker.clear_src()
    issue_triage.apply(conn, iid, {"size": "L", "owner_hint": "",
                                   "deps": [], "reason": "커 보인다"})
    assert tracker.get(conn, iid)["size"] == "L"


def test_apply_writes_owner_as_hint_not_owner(conn):
    """AI 제안을 확정으로 쓰지 마라 — owner_hint 가 그 경계다."""
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "이슈", size="M")
    finally:
        tracker.clear_src()
    issue_triage.apply(conn, iid, {"size": "M", "owner_hint": "claude",
                                   "deps": [], "reason": "루틴이다"})
    row = tracker.get(conn, iid)
    assert row["owner"] == ""
    assert row["owner_hint"] == "claude"


def test_apply_writes_deps_as_proposed(conn):
    """proposed=1 이라 칩을 안 막는다 — 승인 전에 자동 발사가 멎으면 안 된다."""
    tracker.set_src("web", "t")
    try:
        dep = tracker.create(conn, "선행", size="M")
        iid = tracker.create(conn, "후행", size="M")
    finally:
        tracker.clear_src()
    issue_triage.apply(conn, iid, {"size": "M", "owner_hint": "",
                                   "deps": [dep], "reason": "선행 필요"})
    row = conn.execute(
        "SELECT proposed FROM issue_dep WHERE issue_id=? AND dep_id=?",
        (iid, dep)).fetchone()
    assert row["proposed"] == 1


def test_apply_does_not_touch_updated(conn):
    """요약 작업과 같은 규약 — 분류가 이슈를 자기 자신보다 낡게 만들면 안 된다.

    다만 [분류 제안] 로그 한 줄은 남긴다(spec §8): 사람이 제안의 근거를
    그 자리에서 본다.

    **브리프와 다른 점 둘**(둘 다 이유를 여기 적는다 — 고치라고 지시받은
    게 아니라 실행하다 찾은 것이라 R 번호가 없다):
    ① `SELECT note FROM issue_log` → `SELECT text FROM issue_log`. 스키마
    (tracker.py:156)는 `issue_log(id, issue_id, at, text)` 다 — `note` 컬럼은
    없다. 브리프 원문대로면 이 단언 이전에 `OperationalError: no such
    column: note` 로 죽어 "돌연변이를 못 잡는 그물" 이 아니라 "애초에 못
    도는 테스트" 가 된다.
    ② `before` 를 같은 테스트 안에서 `_now()` 바로 뒤에 읽으면 `apply` 호출도
    같은 초 안에 끝나는 경우가 실무에서 흔하다 — `updated` 를 `_now()` 로
    미는 돌연변이를 심어도 두 타임스탬프가 초 단위로는 똑같아 이 테스트가
    초록을 낸다(권장 사항 실측). `updated` 를 과거 리터럴로 미리 고정해 두면
    돌연변이가 반드시 다른 값을 만든다."""
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "이슈", size="M")
    finally:
        tracker.clear_src()
    conn.execute("UPDATE issue SET updated=? WHERE id=?",
                 ("2020-01-01T00:00:00", iid))
    conn.commit()
    issue_triage.apply(conn, iid, {"size": "L", "owner_hint": "claude",
                                   "deps": [], "reason": "근거 한 줄"})
    assert tracker.get(conn, iid)["updated"] == "2020-01-01T00:00:00"
    logs = conn.execute(
        "SELECT text FROM issue_log WHERE issue_id=?", (iid,)).fetchall()
    assert any("[분류 제안]" in (r["text"] or "") for r in logs)


# ══════════════════════════════════════════════════════════════════════
# ── 브리프 밖 ── 여기부터는 태스크 브리프에 없던 테스트다. 컨트롤러의 네
# 룰링(R9~R12)을 실제 코드와 맞춰 읽다가 찾은 경계 셋과, 브리프가 손대지
# 않은 실행 층(build_argv·run_job·run_batch·_spawn)의 최소 안전망이다.
# 각 함수 docstring 이 "왜"를 적는다. report.md 「이탈」 절에 전부 정리했다.
# ══════════════════════════════════════════════════════════════════════

def test_apply_does_not_downgrade_a_confirmed_dep(conn):
    """`tracker.add_dep` 은 `INSERT OR IGNORE` 라 이미 있는 관계엔 손을 안
    댄다(성공이든 실패든 반환값 `None` 이 똑같다 — 새로 꽂았는지 이미
    있었는지를 그 반환값만으론 못 가른다). 원안대로 매번 무조건
    `UPDATE ... SET proposed=1` 을 얹으면, 사람이 이미 `proposed=0`(확정)
    으로 걸어 둔 선행을 AI 가 같은 dep_id 를 또 제안하는 순간 그 확정을
    도로 미확정으로 되돌린다 — candidates 와 apply 사이 최대 180초 틈에
    사람이 먼저 걸 수 있는 관계이므로 owner_hint 를 지키는 R11 과 같은
    경계다. `apply` 는 `add_dep` 호출 **전에** 관계가 이미 있었는지를 먼저
    보고, 있었으면 손대지 않는다."""
    tracker.set_src("web", "t")
    try:
        dep = tracker.create(conn, "선행", size="M")
        iid = tracker.create(conn, "후행", size="M")
    finally:
        tracker.clear_src()
    assert tracker.add_dep(conn, iid, dep) is None      # 사람이 이미 확정(기본 proposed=0)
    issue_triage.apply(conn, iid, {"size": "M", "owner_hint": "",
                                   "deps": [dep], "reason": "이미 걸림"})
    row = conn.execute(
        "SELECT proposed FROM issue_dep WHERE issue_id=? AND dep_id=?",
        (iid, dep)).fetchone()
    assert row["proposed"] == 0


def test_apply_logs_existing_dep_instead_of_falling_silent(conn):
    """리뷰 지적 — 다운그레이드 방지(위 테스트)는 관계 자체엔 안 손대는게
    맞지만, 그 dep 가 제안의 전부였으면 `parts` 가 비어 `[분류 제안] 없음`
    으로 로그가 접힌다. 사람이 그 줄만 보면 "분류기가 이 이슈를 아예 안
    봤다"로 오독한다 — 실제로는 이미 걸린 선행을 봤고 다시 확인해 준
    것이다. "이미 걸려 있음" 처럼 그 사실 자체를 남긴다(반려 entry 와
    같은 idiom, "없음" 으로 접히면 안 된다)."""
    tracker.set_src("web", "t")
    try:
        dep = tracker.create(conn, "선행", size="M")
        iid = tracker.create(conn, "후행", size="M")
    finally:
        tracker.clear_src()
    assert tracker.add_dep(conn, iid, dep) is None      # 사람이 이미 확정
    note = issue_triage.apply(conn, iid, {"size": "", "owner_hint": "",
                                          "deps": [dep], "reason": ""})
    assert "없음" not in note
    assert f"#{dep}" in note and "이미 걸려" in note
    logs = conn.execute(
        "SELECT text FROM issue_log WHERE issue_id=?", (iid,)).fetchall()
    assert any("이미 걸려" in (r["text"] or "") for r in logs)


def test_apply_logs_add_dep_rejection_reason(conn):
    """R10 의 뒷부분 — `add_dep` 이 거절해도(예: 대상이 이미 done) 그
    사유를 삼키지 않고 로그에 남긴다. 안 남기면 "왜 선행이 안 붙었지"를
    사람이 이슈 화면에서 못 캔다."""
    tracker.set_src("web", "t")
    try:
        dep = tracker.create(conn, "이미 끝남", size="S", state="done")
        iid = tracker.create(conn, "이슈", size="M")
    finally:
        tracker.clear_src()
    issue_triage.apply(conn, iid, {"size": "M", "owner_hint": "",
                                   "deps": [dep], "reason": ""})
    row = conn.execute(
        "SELECT proposed FROM issue_dep WHERE issue_id=? AND dep_id=?",
        (iid, dep)).fetchone()
    assert row is None
    logs = conn.execute(
        "SELECT text FROM issue_log WHERE issue_id=?", (iid,)).fetchall()
    assert any("이미 완료" in (r["text"] or "") for r in logs)


def test_apply_discards_whole_suggestion_when_owner_claimed_in_the_gap(conn):
    """R11 의 일반화 — `set_owner_hint`·`add_dep` 은 각자 자기 조건(owner
    비었나 등)을 다시 검증하지만, `size` 의 직접 UPDATE 엔 그런 보호가
    전혀 없다. candidates 선별과 apply 사이 최대 180초 틈에 사람이 먼저
    담당을 정했으면(owner_hint 를 거치지 않는 `tracker.update(owner="me")`
    도 포함) size 도 함께 버린다 — size 만 반영되면 "AI 가 이 이슈에 뭘
    했는지" 를 사람이 반쪽만 보게 된다."""
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "그새 채간 이슈", size="M")
    finally:
        tracker.clear_src()
    assert tracker.update(conn, iid, owner="me")
    issue_triage.apply(conn, iid, {"size": "L", "owner_hint": "claude",
                                   "deps": [], "reason": "이미 늦었다"})
    row = tracker.get(conn, iid)
    assert row["owner"] == "me"
    assert row["owner_hint"] == ""
    assert row["size"] == "M"


# ── 실행 층 — build_argv ────────────────────────────────────────────────

def test_build_argv_keeps_isolation_flags():
    """빈 문자열 인자(`--setting-sources ""`·`--tools ""`)가 ssh 원격 셸을
    지나며 사라지면 안 된다 — 사라지면 `--setting-sources` 가 다음 토큰을
    삼켜 사용자 설정·훅이 실린다(issue_summary.build_argv 문서의 실측,
    phone-say 워커 auto-sync 커밋 사고). `shlex.join` 뒤에도 플래그들이
    살아 있는지를 직접 잰다.

    `--max-budget-usd` 도 여기서 잰다(리뷰 지적) — 그물이 없던 자리였다.
    리뷰어가 그 줄 자체를 지웠더니 33건 전부 초록이었다: 상한 없는 AI
    호출이 매일 도는 타이머에 실리는데 스위트가 아무 말도 안 했다는 뜻이다.
    **`test_run_job_success_applies_suggestion_end_to_end` 는 이 자리를
    못 지킨다** — 그 테스트는 `seen["argv"] == issue_triage.build_argv(...)`
    로 "실제로 부른 argv" 를 "`build_argv` 가 지금 내는 argv" 와 비교한다.
    `build_argv` 자체가 바뀌면 비교 기준도 같이 바뀌므로, 함수가 스스로를
    상대로 검사하는 꼴이라 무엇을 내놓든 항상 통과한다 — 이 함수가 실제로
    무엇을 내는지 고정값과 비교하는 그물은 이 테스트 하나뿐이다."""
    argv = issue_triage.build_argv("sonnet")
    # 원격 명령 문자열을 shlex 로 되풀어, 빈 문자열 인자가 별도 토큰으로
    # 살아 있는지 직접 확인한다(합쳐진 문자열의 부분 문자열 매치로는
    # 안 된다 — "--setting-sources ''" 가 우연히 다른 자리에 있어도 통과해
    # 버린다).
    tokens = shlex.split(argv[-1])
    i = tokens.index("--setting-sources")
    assert tokens[i + 1] == ""
    j = tokens.index("--tools")
    assert tokens[j + 1] == ""
    k = tokens.index("--max-budget-usd")
    assert tokens[k + 1] == issue_summary.MAX_BUDGET_USD
    assert issue_triage.SYSTEM_PROMPT in tokens


def test_build_argv_rejects_unknown_model():
    with pytest.raises(ValueError):
        issue_triage.build_argv("gpt")


def test_build_argv_factory_is_unchanged():
    """새 칸을 안 건드린 관제소의 argv — 글자까지 고정한다."""
    argv = issue_triage.build_argv("sonnet", "-")
    assert argv[:-1] == claude_run.SSH and argv == issue_triage.build_argv("sonnet")
    assert shlex.split(argv[-1]) == [CLAUDE_BIN, "-p", "--model", "sonnet", "--output-format", "json",
                                     "--no-session-persistence", "--setting-sources", "", "--tools", "",
                                     "--max-budget-usd", "0.50", "--system-prompt", issue_triage.SYSTEM_PROMPT]


def test_build_argv_carries_chosen_model_and_effort():
    for model, usd in (("haiku", "0.50"), ("opus", "1"), ("fable", "2")):
        w = shlex.split(issue_triage.build_argv(model, "max")[-1])
        assert (w[w.index("--model") + 1], w[w.index("--effort") + 1], w[w.index("--max-budget-usd") + 1]) == (model, "max", usd)
    with pytest.raises(ValueError):
        issue_triage.build_argv("sonnet", "extreme")


@pytest.mark.parametrize("unreadable", [False, True])
def test_run_job_reads_settings_at_call(conn, monkeypatch, unreadable):
    defaults.put(conn, "triage.model", "fable")
    defaults.put(conn, "triage.effort", "high")
    if unreadable:
        real = defaults.get

        def get(c, key, user=None):
            if key.startswith("triage."):
                raise sqlite3.OperationalError("database is locked")
            return real(c, key, user)
        monkeypatch.setattr(defaults, "get", get)
    iid = tracker.create(conn, "분류 모델", size="M")
    seen = {}

    def fake(argv, stdin_text):
        seen["argv"] = argv
        return 0, _OK, ""
    issue_triage.run_job(iid, run=fake)
    assert seen["argv"] == issue_triage.build_argv(*(("sonnet",) if unreadable else ("fable", "high")))


# ── 실행 층 — run_job(단일 이슈: 스냅샷 → 호출 → 적용) ────────────────────

_OK = json.dumps({"type": "result", "subtype": "success", "is_error": False,
                  "result": '{"size": "M", "owner_hint": "claude", '
                            '"deps": [], "reason": "표식QX7"}',
                  "total_cost_usd": 0.01, "duration_ms": 900},
                 ensure_ascii=False)


def test_run_job_success_applies_suggestion_end_to_end(conn):
    """스냅샷(issue_summary.snapshot)·입력 조립(issue_summary.summary_input)·
    출력 파싱(issue_summary.parse_output) 을 그대로 재사용해 한 이슈를
    끝까지 돌린다 — "새 AI 호출 경로를 만들지 마라" 를 지키는지 실질로
    잰다."""
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "분류 대상", body="본문표식QX7", size="M")
    finally:
        tracker.clear_src()
    seen = {}

    def fake(argv, stdin_text):
        seen["argv"], seen["stdin"] = argv, stdin_text
        return 0, _OK, ""
    issue_triage.run_job(iid, run=fake)
    assert seen["argv"] == issue_triage.build_argv("sonnet")
    assert "본문표식QX7" in seen["stdin"]           # 입력은 stdin(issue_summary 그대로)
    row = tracker.get(conn, iid)
    assert row["size"] == "M" and row["owner_hint"] == "claude"


def test_run_job_stamps_batch_source_regardless_of_caller(conn, monkeypatch):
    """콘솔의 「지금 실행」(console.service) 갈래는 `WATCHDOG_BATCH_JOB` env
    를 안 심는다 — `batch.service` 만 심는다. env 유도에 기대면 콘솔 갈래로
    뜬 자식의 로그가 `_src_now()` 의 fallback(`direct`)으로 떨어져 화면에
    「⚠ 직접」 경고가 붙는다. `run_job` 이 `tracker.set_src` 를 직접 심으므로
    `WATCHDOG_BATCH_JOB` 이 없어도 로그의 src_kind 는 항상 'batch' 여야 한다.

    **env 는 지워서 전제를 만든다**(assert 로 걸지 않는다) — pytest 가 늘
    빈 env 에서 도는 게 아니다. 머지 큐 게이트는 `merge-worker.service` 의
    자식이라 `WATCHDOG_BATCH_JOB=merge-worker` 를 물려받는다(2026-09-23 큐
    490 이 이 전제 assert 하나로 red → 저장소 큐 정지, 이슈 #715)."""
    monkeypatch.delenv("WATCHDOG_BATCH_JOB", raising=False)
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "출처 확인", size="M")
    finally:
        tracker.clear_src()
    issue_triage.run_job(iid, run=lambda a, s: (0, _OK, ""))
    logs = tracker.logs(conn, iid)
    assert logs and logs[0]["src_kind"] == "batch"
    assert logs[0]["src_detail"] == "issue-triage"
    # run_job 이 끝난 뒤엔 스레드 로컬을 지워야 한다 — 안 지우면 그 스레드가
    # 처리하는 다음 이슈(테스트 프로세스라면 다음 테스트)가 엉뚱하게
    # 'batch' 출처를 물려받는다.
    assert tracker.src_kind_now() == ""


def test_run_job_logs_failure_when_ai_call_errors(conn):
    """R9 의 짝 — 실행이 실패해도 조용히 사라지면 안 된다. issue_summary 는
    error 행이 있지만 분류기엔 이력 표가 없으므로(브리프가 새로 만들지
    말라고 못박은 자리) `[분류 실패]` 로그 한 줄이 유일한 흔적이다(#477
    교훈과 같은 논거 — run_job 문서 참고)."""
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "실패할 분류", size="M")
    finally:
        tracker.clear_src()
    issue_triage.run_job(
        iid, run=lambda a, s: (1, "", "Not logged in"))
    logs = conn.execute(
        "SELECT text FROM issue_log WHERE issue_id=?", (iid,)).fetchall()
    assert any("[분류 실패]" in (r["text"] or "") for r in logs)
    assert tracker.get(conn, iid)["size"] == "M"     # 제안이 없으니 아무것도 안 바뀐다


def test_run_job_logs_failure_when_output_unparseable(conn):
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "헛소리 응답", size="M")
    finally:
        tracker.clear_src()
    garbage = json.dumps({"type": "result", "subtype": "success",
                          "is_error": False, "result": "모르겠습니다",
                          "total_cost_usd": 0.01, "duration_ms": 500})
    issue_triage.run_job(iid, run=lambda a, s: (0, garbage, ""))
    logs = conn.execute(
        "SELECT text FROM issue_log WHERE issue_id=?", (iid,)).fetchall()
    assert any("[분류 실패]" in (r["text"] or "") for r in logs)


def test_run_job_never_raises_on_unexpected_exception(conn):
    """issue_summary.run_job 의 '마지막 그물' 과 같은 계약 — 한 건의 죽음이
    `_run_all` 의 나머지 후보를 삼키면 안 된다."""
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "터짐", size="M")
    finally:
        tracker.clear_src()

    def crash(argv, stdin_text):
        raise OSError("ssh 를 못 찾았다")
    issue_triage.run_job(iid, run=crash)   # 여기서 안 죽으면 통과
    logs = conn.execute(
        "SELECT text FROM issue_log WHERE issue_id=?", (iid,)).fetchall()
    assert any("[분류 실패]" in (r["text"] or "") for r in logs)


def test_run_job_issue_vanished_does_not_call_run(conn):
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "사라짐", size="M")
    finally:
        tracker.clear_src()
    tracker.delete(conn, iid)
    issue_triage.run_job(iid, run=lambda a, s: pytest.fail("부르면 안 된다"))


# ── 실행 층 — run_batch/_spawn(스레드도 setsid+Popen 도 아닌 이유) ──
#
# `batch.py` 는 systemd 유닛에서 `Type=oneshot`+`KillMode=control-group`
# 이다(systemd/batch.service.in 실측) — `run_due()` 가 돌아오면 그 tick 의
# 파이썬 프로세스가 곧 끝나고, systemd 가 그 유닛의 cgroup 에 남은 프로세스를
# 전부 정리한다. 데몬 스레드(`issue_summary._spawn` 의 방식)는 그 즉시
# 죽고, `setsid`+`Popen`(`merge_queue.spawn_worker` 의 방식, 1차로 옮겼다가
# cgroup 실측 뒤 되돌렸다)도 **세션만 옮길 뿐 cgroup 은 못 벗어나** 결국
# 30초(TimeoutStopSec) 안에 같이 죽는다. 그래서 옛 `nightly.kick`(143 으로 옮겨
# #742 에서 걷었다)이 쓰던 처방 — `systemd-run --user --unit=… --collect` 로
# 호출자와 **별개의 유닛·cgroup** 을 새로 판다 — 을 그대로 옮겨 썼다.
# 자세한 근거(컨트롤러 룰링, 2026-09-20)는 issue_triage.py 모듈 머리말.

def test_run_batch_spawns_with_all_candidate_ids_and_returns_immediately(
        conn, _isolate_issue_triage):
    tracker.set_src("web", "t")
    try:
        a = tracker.create(conn, "이슈 A", size="M")
        b = tracker.create(conn, "이슈 B", size="M")
    finally:
        tracker.clear_src()
    ok, detail = issue_triage.run_batch()
    assert (ok, detail) == (True, "분류 2건 시작")
    assert _isolate_issue_triage == [[a, b]]


def test_run_batch_zero_candidates_does_not_spawn(conn, _isolate_issue_triage):
    ok, detail = issue_triage.run_batch()
    assert (ok, detail) == (True, "분류 0건 시작")
    assert _isolate_issue_triage == []


def test_run_batch_reports_failure_when_spawn_cannot_start(conn, monkeypatch):
    tracker.set_src("web", "t")
    try:
        tracker.create(conn, "이슈", size="M")
    finally:
        tracker.clear_src()

    def boom(ids):
        raise RuntimeError("자원 고갈")
    monkeypatch.setattr(issue_triage, "_spawn", boom)
    ok, detail = issue_triage.run_batch()
    assert ok is False
    assert "자원 고갈" in detail


class _CP:
    """`subprocess.CompletedProcess` 의 최소 흉내 — `_spawn` 은 `.returncode`·
    `.stdout`·`.stderr` 세 속성만 본다."""
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_real_spawn_uses_systemd_run_not_setsid(monkeypatch):
    """`_spawn` 의 진짜 구현 — 옛 `nightly.kick`(143 으로 옮겨 #742 에서 걷었다)과
    같은 처방(`systemd-run --user --collect`). 실제로 유닛을 띄우지는 않는다
    (`subprocess.run` 자체를 스텁해 호출 모양만 잰다). 컨트롤러 룰링
    (2026-09-20) — `setsid`+`Popen`(1차 처방)은 `batch.service` 의
    `KillMode=control-group` 에 걸려 cgroup 정리에 함께 죽는다(§7 report
    의 `systemctl --user show batch.service` 실측)."""
    monkeypatch.setattr(issue_triage.claude_run, "systemd_user_ok", lambda: True)
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        if argv[:3] == ["systemctl", "--user", "is-active"]:
            return _CP(stdout="inactive\n")     # 안 도는 중 — 기동을 계속한다
        return _CP()
    monkeypatch.setattr(issue_triage.subprocess, "run", fake_run)
    ok, detail = _REAL_ISSUE_TRIAGE_SPAWN([401, 402])
    assert ok is True
    spawn_argv = calls[-1]                       # 마지막 호출이 systemd-run 이어야 한다
    assert "systemd-run" in spawn_argv
    assert "--user" in spawn_argv
    assert "--collect" in spawn_argv
    assert f"--unit={issue_triage.UNIT}" in spawn_argv
    assert "setsid" not in spawn_argv
    # --wait 를 붙이면 유닛이 끝날 때까지 이 호출이 block 된다 — run_batch
    # 가 "즉시 반환" 이라는 계약을 어기게 된다.
    assert "--wait" not in spawn_argv
    assert sys.executable in spawn_argv
    assert os.path.abspath(issue_triage.__file__) in spawn_argv
    i = spawn_argv.index("--ids")
    assert spawn_argv[i + 1:] == ["401", "402"]
    assert any(a.startswith("--setenv=WATCHDOG_TRACKER_DB=") for a in spawn_argv)
    assert any(a.startswith("--working-directory=") for a in spawn_argv)
    assert any(a.startswith("--property=StandardOutput=append:") for a in spawn_argv)
    assert any(a.startswith("--property=StandardError=append:") for a in spawn_argv)


def test_real_spawn_hands_over_where_the_plugins_are(monkeypatch):
    """유닛은 환경을 안 물려받는다 — 자식이 플러그인을 못 찾으면 API 로 도는 관제소의 분류가 「구동기가 없다」로 멈춘다."""
    calls = []
    monkeypatch.setattr(issue_triage.claude_run, "systemd_user_ok", lambda: True)
    monkeypatch.setattr(issue_triage.subprocess, "run", lambda argv, **kw: calls.append(argv) or _CP(stdout="inactive\n"))
    monkeypatch.setenv("WATCHDOG_SITE", "/x/site.toml")
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", "/x/ext")
    monkeypatch.setenv("WATCHDOG_PLUGINS", "")          # 빈 값은 「하나도 안 켠다」라 그대로 넘긴다
    assert _REAL_ISSUE_TRIAGE_SPAWN([1])[0] is True
    assert {"--setenv=WATCHDOG_SITE=/x/site.toml", "--setenv=WATCHDOG_PLUGIN_PATH=/x/ext", "--setenv=WATCHDOG_PLUGINS="} <= set(calls[-1])


def test_real_spawn_skips_when_unit_already_active(monkeypatch):
    """콘솔의 「지금 실행」이 08:10 tick 과 겹치면 같은 유닛 이름으로 두 번
    뜨려다 "unit already exists" 로 죽는다 — 이미 도는 중이면 아예 새로
    안 띄운다(옛 `nightly.kick` 의 첫 검사와 같은 이유)."""
    monkeypatch.setattr(issue_triage.claude_run, "systemd_user_ok", lambda: True)
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return _CP(stdout="active\n")
    monkeypatch.setattr(issue_triage.subprocess, "run", fake_run)
    ok, detail = _REAL_ISSUE_TRIAGE_SPAWN([401])
    assert ok is False
    assert "이미 도는 중" in detail
    assert not any(a and a[0] == "systemd-run" for a in calls)   # 기동을 안 시도했다


def test_real_spawn_reports_nonzero_exit_as_failure(monkeypatch):
    monkeypatch.setattr(issue_triage.claude_run, "systemd_user_ok", lambda: True)
    def fake_run(argv, **kwargs):
        if argv[:3] == ["systemctl", "--user", "is-active"]:
            return _CP(stdout="inactive\n")
        if argv and argv[0] == "systemd-run":
            return _CP(returncode=1, stderr="Failed to start transient unit")
        return _CP()
    monkeypatch.setattr(issue_triage.subprocess, "run", fake_run)
    ok, detail = _REAL_ISSUE_TRIAGE_SPAWN([401])
    assert ok is False
    assert "실패" in detail


def test_main_ids_flag_processes_each_id(monkeypatch, tmp_path):
    """자식 프로세스의 진입점(`python3 issue_triage.py --ids 1 2 3`) —
    `_run_all` 로 위임하는지만 잰다. 실제 `__main__` 실행은 서브프로세스라
    여기서 직접 못 돌리므로, argv 파싱이 호출하는 함수만 스텁해서 잰다."""
    seen = []
    monkeypatch.setattr(issue_triage, "_run_all", lambda ids: seen.append(list(ids)))
    monkeypatch.setattr(issue_triage, "LOCK_PATH", str(tmp_path / "triage.lock"))
    monkeypatch.setattr(sys, "argv", ["issue_triage.py", "--ids", "5", "6"])
    issue_triage._main()
    assert seen == [[5, 6]]


# ── systemd 사용자 인스턴스가 없는 자리(이슈 #20097) ──
def test_spawn_without_systemd_detaches_instead_of_systemd_run(monkeypatch, tmp_path):
    """매니저 없는 자리에서는 `systemctl`·`systemd-run` 을 부르지 않고 머지 일꾼과 같은 떼어 띄우기로 간다."""
    import merge_queue
    monkeypatch.setattr(issue_triage.claude_run, "systemd_user_ok", lambda: False)
    monkeypatch.setattr(issue_triage, "LOCK_PATH", str(tmp_path / "triage.lock"))
    monkeypatch.setattr(issue_triage.subprocess, "run",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("systemctl 을 불렀다")))
    seen = []
    monkeypatch.setattr(merge_queue, "_spawn_detached",
                        lambda workdir, argv, **kw: seen.append((workdir, argv, kw)) or True)
    ok, detail = _REAL_ISSUE_TRIAGE_SPAWN([401, 402])
    assert ok is True and "떼어 띄움" in detail
    (workdir, argv, kw), = seen
    assert argv == [sys.executable, os.path.abspath(issue_triage.__file__), "--ids", "401", "402"]
    assert workdir == os.path.dirname(os.path.abspath(issue_triage.__file__))
    assert kw["log_path"] == issue_triage.LOG_PATH


def test_spawn_without_systemd_skips_while_child_holds_lock(monkeypatch, tmp_path):
    """앞 회차 자식이 잠금을 쥔 동안은 새로 안 띄운다 — 유닛 상태(`is-active`) 대신 이 잠금이 판별이다."""
    import merge_queue
    monkeypatch.setattr(issue_triage.claude_run, "systemd_user_ok", lambda: False)
    monkeypatch.setattr(issue_triage, "LOCK_PATH", str(tmp_path / "triage.lock"))
    monkeypatch.setattr(merge_queue, "_spawn_detached",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("띄웠다")))
    held = issue_triage._try_lock()
    try:
        ok, detail = _REAL_ISSUE_TRIAGE_SPAWN([401])
    finally:
        held.close()
    assert ok is False and "이미 도는 중" in detail


def test_main_exits_when_another_child_holds_lock(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(issue_triage, "_run_all", lambda ids: seen.append(list(ids)))
    monkeypatch.setattr(issue_triage, "LOCK_PATH", str(tmp_path / "triage.lock"))
    monkeypatch.setattr(sys, "argv", ["issue_triage.py", "--ids", "5"])
    held = issue_triage._try_lock()
    try:
        issue_triage._main()
    finally:
        held.close()
    assert seen == []


@pytest.mark.parametrize("effort,limit", [("-", 180), ("max", 360)])
def test_time_limit_follows_the_effort(conn, monkeypatch, effort, limit):
    iid = tracker.create(conn, "시한", size="M")
    defaults.put(conn, "triage.effort", effort)
    seen = []
    monkeypatch.setattr(issue_triage, "_run", lambda a, s, limit=None: seen.append(limit) or (1, "", "x"))
    issue_triage.run_job(iid)
    assert seen == [limit]


# ── 이 관제소의 사정으로 진 호출은 첫 건에서 멈춘다(이슈 #20690) ──
_REVOKED = json.dumps({"is_error": True, "result": "Failed to authenticate: OAuth token revoked. Please log in again or "
                       "contact your administrator."})
_WEEKLY = json.dumps({"is_error": True, "result": "You've hit your weekly limit · resets Dec 14, 2pm (Asia/Seoul)"})


@pytest.mark.parametrize("rc, out, word", [(1, _REVOKED, "OAuth token revoked"), (1, _WEEKLY, "weekly limit"),
                                           (255, "", "종료코드 255"), (127, "", "종료코드 127")],
                         ids=["login", "limit", "ssh", "no-claude"])
def test_run_all_stops_at_first_console_failure(conn, monkeypatch, rc, out, word):
    """이슈에는 한 줄도 안 남기고, 배치 이력에 실패 한 줄이 선다. 후보는 그대로 남아 다음 회차가 다시 고른다."""
    import batch
    batch.ensure_catalog_seed(conn, "2026-12-24T08:10:00")
    ids = [tracker.create(conn, f"이슈 {n}", size="M") for n in range(3)]
    before = conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0]
    calls = []
    monkeypatch.setattr(issue_triage, "_run", lambda a, s, limit=None: calls.append(1) or (rc, out, ""))
    issue_triage._run_all(ids)
    assert len(calls) == 1
    assert conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0] == before
    job = tracker.batch_job_by_key(conn, "issue-triage")
    (run,) = tracker.batch_runs(conn, job_id=job["id"])
    assert not run["ok"] and word in run["detail"] and "0건 하고 3건 남김" in run["detail"]
    assert set(ids) <= {r["id"] for r in issue_triage.candidates(conn)}


def test_run_all_goes_on_after_a_failure_of_one_issue(conn, monkeypatch):
    """못 읽은 출력이나 예산 초과는 그 이슈의 일이다 — 종전대로 그 이슈에 남기고 다음 이슈로 간다."""
    ids = [tracker.create(conn, f"이슈 {n}", size="M") for n in range(3)]
    outs = [(1, json.dumps({"is_error": True, "result": "", "subtype": "error_max_budget_usd"}), ""),
            (0, json.dumps({"result": "JSON 아님"}), ""), (0, _OK, "")]
    monkeypatch.setattr(issue_triage, "_run", lambda a, s, limit=None: outs.pop(0))
    issue_triage._run_all(ids)
    assert outs == []
    heads = [[r["text"][:7] for r in tracker.logs(conn, i) if r["text"].startswith("[분류")] for i in ids]
    assert heads == [["[분류 실패]"[:7]], ["[분류 실패]"[:7]], ["[분류 제안]"[:7]]]


# ── Claude 가 아닌 구동기로 분류한다(이슈 #20643) ──
_SUG = json.dumps({"size": "M", "owner_hint": "claude", "deps": [], "reason": "표식QX7"}, ensure_ascii=False)


@pytest.fixture
def api(conn, monkeypatch, tmp_path):
    """새 세션이 가짜 구동기로 가는 관제소. `_run` 은 conftest 가 막아 Claude 를 부르면 진다."""
    fake = helpers.fake_driver(monkeypatch, tmp_path)
    defaults.put(conn, "driver.on", "api")
    return fake


def _triage_runs(conn):
    return tracker.batch_runs(conn, job_id=tracker.batch_job_by_key(conn, "issue-triage")["id"])


def test_api_driver_gets_the_same_prompt_and_its_own_model(conn, api, monkeypatch):
    monkeypatch.setenv("FAKEDRV_SHORT", _SUG)
    defaults.put(conn, "triage.effort", "max")
    iid = tracker.create(conn, "분류 대상", body="본문표식QX7", size="M")
    text = issue_summary.summary_input(issue_summary.snapshot(conn, iid))[0]
    assert issue_triage.run_job(iid) == ""
    (got,) = api.shorts
    assert got == {"system": issue_triage.SYSTEM_PROMPT, "text": text, "what": "triage", "model": "fake-small", "effort": "low",
                   "timeout": 360}
    assert tracker.get(conn, iid)["owner_hint"] == "claude"


def test_api_failure_of_one_issue_stays_on_that_issue(conn, api, monkeypatch):
    monkeypatch.setenv("FAKEDRV_FAIL", "short")
    ids = [tracker.create(conn, f"이슈 {n}", size="M") for n in range(2)]
    issue_triage._run_all(ids)
    assert len(api.shorts) == 2
    for i in ids:
        assert [r["text"] for r in tracker.logs(conn, i) if r["text"].startswith("[분류")] == ["[분류 실패] 답이 길어 잘렸다"]


def test_api_stop_ends_the_round_and_leaves_issues_alone(conn, api, monkeypatch):
    import batch
    batch.ensure_catalog_seed(conn, "2026-12-24T08:10:00")
    monkeypatch.setenv("FAKEDRV_FAIL", "short-stop")
    ids = [tracker.create(conn, f"이슈 {n}", size="M") for n in range(3)]
    before = conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0]
    issue_triage._run_all(ids)
    assert len(api.shorts) == 1
    assert conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0] == before
    (run,) = _triage_runs(conn)
    assert not run["ok"] and "분류 멈춤 — 잔액이 없다 · 0건 하고 3건 남김" in run["detail"]


def test_missing_driver_stops_the_round_and_never_calls_claude(conn, monkeypatch):
    import batch
    batch.ensure_catalog_seed(conn, "2026-12-24T08:10:00")
    defaults.put(conn, "driver.on", "api")          # 플러그인은 꺼져 있다
    with pytest.raises(driver.Refused) as why:
        driver.pick(conn)
    ids = [tracker.create(conn, f"이슈 {n}", size="M") for n in range(2)]
    before = conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0]
    calls = []
    monkeypatch.setattr(issue_triage, "_run", lambda a, s, limit=None: calls.append(a) or (0, _OK, ""))
    issue_triage._run_all(ids)
    assert calls == [] and conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0] == before
    (run,) = _triage_runs(conn)
    assert str(why.value) in run["detail"] and "0건 하고 2건 남김" in run["detail"]


def test_claude_call_is_unchanged_with_an_api_driver_on(conn, api):
    defaults.put(conn, "driver.on", "both")
    defaults.put(conn, "triage.model", "haiku")
    iid = tracker.create(conn, "Claude 분류", size="M")
    text, seen = issue_summary.summary_input(issue_summary.snapshot(conn, iid))[0], []
    issue_triage.run_job(iid, run=lambda a, s: seen.append((a, s)) or (0, _OK, ""))
    assert seen == [(issue_triage.build_argv("haiku"), text)] and api.shorts == ()
