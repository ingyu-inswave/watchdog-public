"""이슈 출처 유도기(이슈 #619 단계 1) — `tracker.set_src`/`_src_now`/`create(src=)`.

「디버그」 #597·#598·#600 은 콘솔·CLI 를 안 거치고 `python3 -c "import tracker …"`
로 들어와, 화면이 "왜 등록됐는지"를 **아무것도** 못 보여 줬다. 여기서 재는 것은
그 사각이 이제 값으로 남는다는 것 하나다 — 유도가 무엇을 내든 `src_kind` 가 빈
행은 만들어지지 않는다.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tracker


def _conn(tmp_path):
    return tracker.connect(str(tmp_path / "src.db"))


@pytest.fixture(autouse=True)
def _clean_src():
    """스레드 값은 프로세스에 남는다 — 테스트 사이에 새지 않게 앞뒤로 지운다.
    pytest 는 한 스레드에서 도므로 격리가 자동이 아니다."""
    tracker.clear_src()
    yield
    tracker.clear_src()


@pytest.fixture(autouse=True)
def _no_ambient_env(monkeypatch):
    """**이 스위트를 돌리는 것 자체가 세션이다** — 실제로 환경에
    `CLAUDE_CODE_SESSION_ID` 가 들어 있어서, 지우지 않으면 `direct` 갈래를
    재는 테스트가 조용히 `session` 을 받고 초록이 된다(자기 환경이 픽스처를
    덮는 자리)."""
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("WATCHDOG_BATCH_JOB", raising=False)


# ── 컬럼 ────────────────────────────────────────────────────────────────

def test_migration_adds_three_columns(tmp_path):
    """`_MIGRATE_COLS` 관례로 붙는다 — ALTER 수기 금지의 그물."""
    c = _conn(tmp_path)
    cols = {r["name"] for r in c.execute("PRAGMA table_info(issue)")}
    assert {"src_kind", "src_detail", "src_session"} <= cols
    c.close()


def test_old_row_keeps_empty_src(tmp_path, monkeypatch):
    """이 칸이 없던 시절의 행은 빈 값이다 — 소급은 판 밖(사용자 결정
    "앞으로 것만")이라, 화면은 그 빈 값을 '출처 미상'으로 읽는다.

    옛 DB 는 `_MIGRATE_COLS` 에서 세 칸을 뺀 채로 만든다 — 세 칸이 정적
    SCHEMA 가 아니라 **마이그레이션 경로로만** 붙는다는 것까지 함께 잰다
    (`test_lineage` 의 gh_repo 와 같은 관례)."""
    p = str(tmp_path / "old.db")
    cols = dict(tracker._MIGRATE_COLS)
    cols["issue"] = tuple((c, d) for c, d in cols["issue"]
                          if not c.startswith("src_"))
    with monkeypatch.context() as mp:
        mp.setattr(tracker, "_MIGRATE_COLS", cols)
        old = tracker.connect(p)
        assert "src_kind" not in {r["name"]
                                  for r in old.execute("PRAGMA table_info(issue)")}
        old.execute("INSERT INTO issue(title,created,updated)"
                    " VALUES('옛 이슈','2026-01-01T00:00:00','2026-01-01T00:00:00')")
        old.commit()
        old.close()
    c = tracker.connect(p)
    row = c.execute("SELECT * FROM issue WHERE title='옛 이슈'").fetchone()
    assert (row["src_kind"], row["src_detail"], row["src_session"]) == ("", "", "")
    c.close()


# ── ① 맥락 없이 부르면 direct + 호출 자리 ───────────────────────────────

def test_bare_call_is_direct_with_call_site(tmp_path):
    """스레드 값도 env 도 없으면 `direct`, detail 엔 `파일:줄` **과** `cwd`.
    둘 중 하나만 있으면 `python3 -c` 인라인(`<string>`)에서 아무것도 못
    가리킨다 — 「디버그」 사고가 정확히 그 꼴이었다."""
    c = _conn(tmp_path)
    iid = tracker.create(c, "맥락 없는 등록", size="M")
    row = tracker.get(c, iid)
    assert row["src_kind"] == "direct"
    assert f"{__file__}:" in row["src_detail"]   # 이 줄이 호출 자리다
    assert f"cwd {os.getcwd()}" in row["src_detail"]
    assert row["src_session"] == ""
    c.close()


def test_inline_script_frame_is_recorded(tmp_path, monkeypatch):
    """프레임 파일명이 `<string>`(인라인 스크립트)이어도 cwd 가 남는다."""
    import traceback
    real = traceback.extract_stack

    def fake():
        st = real()
        st[-2] = traceback.FrameSummary("<string>", 1, "<module>")
        return st
    monkeypatch.setattr(tracker.traceback, "extract_stack", fake)
    c = _conn(tmp_path)
    iid = tracker.create(c, "인라인 등록", size="M")
    detail = tracker.get(c, iid)["src_detail"]
    assert "<string>:1" in detail and os.getcwd() in detail
    c.close()


# ── ② 스레드 값이 이긴다 ────────────────────────────────────────────────

def test_thread_local_wins_over_env(tmp_path, monkeypatch):
    """라우트가 심은 값이 정본이다 — env 유도는 그때 아예 안 돈다."""
    monkeypatch.setenv("WATCHDOG_BATCH_JOB", "issue_triage")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "deadbeef-1111-2222")
    tracker.set_src("web", "빠른등록 폼")
    c = _conn(tmp_path)
    iid = tracker.create(c, "폼 등록", size="M")
    row = tracker.get(c, iid)
    assert (row["src_kind"], row["src_detail"]) == ("web", "빠른등록 폼")
    c.close()


def test_clear_src_returns_to_inference(tmp_path):
    """`finally` 로 지우면 다음 호출은 다시 유도를 탄다 — 안 지우면 웹 라벨이
    같은 스레드의 뒤 호출에 묻어 간다."""
    tracker.set_src("web", "빠른등록 폼")
    tracker.clear_src()
    c = _conn(tmp_path)
    assert tracker.get(c, tracker.create(c, "그 다음", size="M"))["src_kind"] == "direct"
    c.close()


def test_set_src_rejects_unknown_kind():
    """허용 목록 밖은 'direct' 로 접는다 — 닫힌 어휘 밖 값이 화면 배지를
    빈칸으로 만들면 안 된다."""
    tracker.set_src("해킹", "x")
    assert tracker.src_kind_now() == "direct"


def test_session_is_inherited_unless_cleared(tmp_path):
    """CLI 가 헤더로 심은 세션을 라우트 라벨이 덮어 지우면, 화면 배지가
    '그 이슈를 만든 대화'로 못 간다 — session=None 은 승계다."""
    tracker.set_src("cli", "issue-followup", "9b8aebbc")
    tracker.set_src("child", "#612 인계 후속")           # 세션 안 넘김
    c = _conn(tmp_path)
    row = tracker.get(c, tracker.create(c, "후속", size="M"))
    assert (row["src_kind"], row["src_session"]) == ("child", "9b8aebbc")
    tracker.set_src("web", "폼", "")                      # 명시하면 지운다
    row2 = tracker.get(c, tracker.create(c, "폼 등록", size="M"))
    assert row2["src_session"] == ""
    c.close()


def test_session_id_is_trimmed_to_id8(tmp_path):
    """저장값은 bg id8 이다 — 전체 uuid 를 넘겨도 8자로 접는다."""
    tracker.set_src("cli", "issue-new", "9b8aebbc-1234-5678-9abc-def012345678")
    c = _conn(tmp_path)
    assert tracker.get(c, tracker.create(c, "x", size="M"))["src_session"] == "9b8aebbc"
    c.close()


# ── ③ 배치 env 가 두 번째 ───────────────────────────────────────────────

def test_batch_env_beats_session_env(tmp_path, monkeypatch):
    """`WATCHDOG_BATCH_JOB` 이 먼저다 — 배치는 세션 안에서 돌 수 있고, 그때
    갈래는 배치다(정상 경로라 화면 사각 표시에서 빠진다)."""
    monkeypatch.setenv("WATCHDOG_BATCH_JOB", "issue_triage")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "cafebabe-0000")
    c = _conn(tmp_path)
    row = tracker.get(c, tracker.create(c, "배치 등록", size="M"))
    assert row["src_kind"] == "batch"
    assert "tracker 직접 호출" in row["src_detail"]      # detail 은 늘 호출 자리
    c.close()


def test_session_env_is_the_debug_incident_lane(tmp_path, monkeypatch):
    """**「디버그」 사고를 잡는 자리가 여기다.** 세션 Bash 환경에는
    `CLAUDE_CODE_SESSION_ID` 가 실제로 들어 있어(서브에이전트도 부모 id 를
    물려받는다) `direct` 까지 안 내려가고 `session` 으로 잡힌다 — 세션 id 가
    박히므로 화면 배지가 그 대화로 바로 링크된다."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "a759a9f9-e892-2f5f-4")
    c = _conn(tmp_path)
    row = tracker.get(c, tracker.create(c, "디버그", size="M"))
    assert row["src_kind"] == "session"
    assert row["src_session"] == "a759a9f9"
    assert os.getcwd() in row["src_detail"]
    c.close()


# ── ④ 빈 src_kind 로 가는 길이 없다 (변이 주입) ─────────────────────────

def test_empty_kind_from_inference_is_filled(tmp_path, monkeypatch):
    """유도기가 빈 값을 내도 `create` 가 'direct' 로 메운다.

    변이 주입이다 — `_src_now` 를 빈 값으로 바꿔 놓고도 행이 빈 `src_kind`
    를 갖지 못하게 한다. 이 그물이 없으면 유도기 한 줄이 조용히 망가진 날
    화면의 사각 표시가 통째로 눈이 먼다."""
    monkeypatch.setattr(tracker, "_src_now", lambda: ("", "", ""))
    c = _conn(tmp_path)
    row = tracker.get(c, tracker.create(c, "빈 유도", size="M"))
    assert row["src_kind"] == "direct"
    c.close()


def test_empty_kind_from_explicit_src_is_filled(tmp_path):
    """명시 인자로 빈 값·허용 목록 밖을 넘겨도 마찬가지다."""
    c = _conn(tmp_path)
    for bad in (("", "무엇"), ("없는갈래", "무엇"), (None, None)):
        row = tracker.get(c, tracker.create(c, f"x{bad[0]!r}", src=bad, size="M"))
        assert row["src_kind"] == "direct"
    c.close()


def test_no_created_row_has_empty_src_kind(tmp_path, monkeypatch):
    """전수 단언 — 이 파일이 만든 어떤 경로로도 빈 `src_kind` 행은 없다."""
    c = _conn(tmp_path)
    tracker.create(c, "a", size="M")
    tracker.set_src("ingest", "메일 hong@example.com")
    tracker.create(c, "b", size="M")
    tracker.clear_src()
    tracker.create(c, "c", src=("batch", "배치 nightly"), size="M")
    monkeypatch.setattr(tracker, "_src_now", lambda: ("", "", ""))
    tracker.create(c, "d", size="M")
    kinds = [r["src_kind"] for r in c.execute("SELECT src_kind FROM issue")]
    assert kinds and all(k in tracker.SRC_KINDS for k in kinds)
    c.close()


# ── 명시 인자 ───────────────────────────────────────────────────────────

def test_explicit_src_beats_thread_and_env(tmp_path, monkeypatch):
    """`src=` 는 가장 가까운 사실이라 스레드 값도 이긴다 — ingest·배치·자식
    생성처럼 라우트 라벨과 다른 것이 진실인 자리가 그래서 쓴다."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "11112222-aaaa")
    tracker.set_src("web", "메모 화면")
    c = _conn(tmp_path)
    row = tracker.get(c, tracker.create(c, "메모 액션",
                                        src=("ingest", "메모 #M1"), size="M"))
    assert (row["src_kind"], row["src_detail"]) == ("ingest", "메모 #M1")
    c.close()


def test_explicit_src_three_tuple(tmp_path):
    c = _conn(tmp_path)
    row = tracker.get(c, tracker.create(
        c, "x", src=("cli", "issue-merge", "12345678"), size="M"))
    assert (row["src_kind"], row["src_detail"], row["src_session"]) == (
        "cli", "issue-merge", "12345678")
    c.close()


def test_detail_is_capped(tmp_path):
    """호출 자리 유도값은 경로 길이를 따라 길어진다 — 행이 무한정 커지지 않게
    자른다(사람이 읽는 한 줄이지 로그가 아니다)."""
    c = _conn(tmp_path)
    row = tracker.get(c, tracker.create(c, "x", src=("web", "가" * 5000), size="M"))
    assert len(row["src_detail"]) == tracker._SRC_DETAIL_MAX
    c.close()


# ── 짝 기록 src_mid(이슈 #20161 판 2) ─────────────────────────────────────

def test_src_mid_columns_exist(tmp_path):
    c = _conn(tmp_path)
    for table in ("issue", "issue_log"):
        cols = {r["name"]: r for r in c.execute(f"PRAGMA table_info({table})")}
        assert "src_mid" in cols and cols["src_mid"]["dflt_value"] == "''"
    c.close()


def test_create_and_add_log_store_src_mid(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "제목", size="S", src_mid="c0123abcd")
    lid = tracker.add_log(c, iid, "같은 이슈로 묶음", src_mid="c0123abce")
    assert c.execute("SELECT src_mid FROM issue WHERE id=?", (iid,)).fetchone()[0] == "c0123abcd"
    assert c.execute("SELECT src_mid FROM issue_log WHERE id=?", (lid,)).fetchone()[0] == "c0123abce"
    assert tracker.add_log(c, iid, "꼴 밖", src_mid="hello")
    assert c.execute("SELECT src_mid FROM issue_log ORDER BY id DESC").fetchone()[0] == ""
    other = tracker.create(c, "결정 답 때문", size="S", src_mid="dec-42")
    assert c.execute("SELECT src_mid FROM issue WHERE id=?", (other,)).fetchone()[0] == "dec-42"
    bad = tracker.create(c, "9자 mid", size="S", src_mid="c0123abcde")
    assert c.execute("SELECT src_mid FROM issue WHERE id=?", (bad,)).fetchone()[0] == ""
    c.close()


def test_create_does_not_read_the_planted_mid(tmp_path):
    """스레드에 심긴 짝 값은 핸들러가 골라 넘길 때만 적힌다 — 인계 후속의 부모 줄이 짝으로 잡히지 않게."""
    c = _conn(tmp_path)
    tracker.set_src_mid("c0123abcd")
    iid = tracker.create(c, "제목", size="S")
    tracker.add_log(c, iid, "줄")
    assert c.execute("SELECT src_mid FROM issue WHERE id=?", (iid,)).fetchone()[0] == ""
    assert c.execute("SELECT src_mid FROM issue_log WHERE issue_id=?", (iid,)).fetchone()[0] == ""
    c.close()


def test_set_src_mid_validates_and_clears():
    tracker.set_src_mid("dec-42")
    assert tracker.src_mid_now() == "dec-42"
    tracker.set_src_mid("c01")
    assert tracker.src_mid_now() == ""
    tracker.set_src_mid(None)
    assert tracker.src_mid_now() == ""
    tracker.set_src_mid("c0123abcd")
    tracker.clear_src()
    assert tracker.src_mid_now() == ""


def test_old_rows_keep_empty_src_mid(tmp_path, monkeypatch):
    """칸이 없던 옛 DB 의 행은 마이그레이션 뒤 빈 값이다(기록이 빠진 넘김의 사후 채우기는 판 밖)."""
    p = str(tmp_path / "old.db")
    cols = dict(tracker._MIGRATE_COLS)
    for t in ("issue", "issue_log"):
        cols[t] = tuple((c, d) for c, d in cols[t] if not c.startswith("src_"))
    with monkeypatch.context() as mp:
        mp.setattr(tracker, "_MIGRATE_COLS", cols)
        old = tracker.connect(p)
        for t in ("issue", "issue_log"):
            assert "src_mid" not in {r["name"] for r in old.execute(f"PRAGMA table_info({t})")}
        old.execute("INSERT INTO issue(title,created,updated)"
                    " VALUES('옛 이슈','2026-01-01T00:00:00','2026-01-01T00:00:00')")
        old.execute("INSERT INTO issue_log(issue_id,at,text) VALUES(1,'2026-01-01T00:00:00','옛 줄')")
        old.commit()
        old.close()
    c = tracker.connect(p)
    assert c.execute("SELECT src_mid FROM issue WHERE title='옛 이슈'").fetchone()[0] == ""
    assert c.execute("SELECT src_mid FROM issue_log WHERE text='옛 줄'").fetchone()[0] == ""
    c.close()
