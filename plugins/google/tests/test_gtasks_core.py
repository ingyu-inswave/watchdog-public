"""gtasks_core(순수 조정 로직) 테스트 — 구글 API 없이 diff 계산만 검증한다.

gtasks_core 는 google 플러그인의 gapi 디렉터리에 살지만(런타임이 google venv) 로직은
구글 의존이 없어 시스템 python 으로 여기(왓치독 스위트)에서 돈다.
"""
import os
import sys

# **경로는 이 파일 기준 상대다** — 옛 `os.path.expanduser("~/.claude/tools/
# gmail")` 은 워크트리 안에서 돌려도 **본 체크아웃**의 모듈을 물어, 워크트리
# 에서 고친 `gtasks_core` 를 한 줄도 안 재고 초록을 냈다(이슈 #354 코드리뷰
# Critical-1 수리 중 실측: 필터를 넣었는데 RED 가 안 떴다). 같은 저장소 안의
# 플러그인 안의 형제 디렉토리라 상대 해석이 워크트리·본 체크아웃 양쪽에서 다 맞는다.
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi"))
import gtasks_core as core  # noqa: E402
import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_real_notify(monkeypatch):
    """실패 op 는 기본으로 왓치독 notify 원장(→폰)을 부른다 — 테스트에선 그
    경로를 기록기로 바꿔 실 원장·ntfy 에 한 줄도 안 닿게 한다."""
    sent = []
    monkeypatch.setattr(core, "_emit", lambda *a, **k: sent.append((a, k)))
    return sent


def _issue(iid=1, title="제목", body="", state="open", due=None):
    return {"id": iid, "title": title, "body": body, "state": state, "due": due}


def _task(tid="t1", title="제목", notes="— 관제소 #1", status="needsAction",
          due=None):
    t = {"id": tid, "title": title, "notes": notes, "status": status}
    if due:
        t["due"] = due
    return t


# ---- desired_body ----

def test_desired_body_marker_only_when_body_empty():
    d = core.desired_body(_issue(iid=7, body=""))
    assert d["notes"] == "— 관제소 #7"


def test_desired_body_appends_marker_after_body():
    d = core.desired_body(_issue(iid=7, body="본문"))
    assert d["notes"] == "본문\n\n— 관제소 #7"


def test_desired_body_truncates_but_keeps_marker():
    d = core.desired_body(_issue(iid=7, body="가" * 9000))
    assert len(d["notes"]) <= 8192
    assert d["notes"].endswith("— 관제소 #7")


def test_desired_body_due_becomes_rfc3339_date():
    d = core.desired_body(_issue(due="2026-08-20"))
    assert d["due"] == "2026-08-20T00:00:00.000Z"


def test_desired_body_no_due_is_none_for_patch_clear():
    # patch 에서 None=null 이 due 를 지운다 — 키 자체가 빠지면 못 지운다.
    d = core.desired_body(_issue(due=None))
    assert "due" in d and d["due"] is None


def test_desired_body_done_maps_to_completed():
    assert core.desired_body(_issue(state="done"))["status"] == "completed"
    assert core.desired_body(_issue(state="hold"))["status"] == "needsAction"


def test_clean_insert_drops_none_values():
    assert "due" not in core.clean_insert({"title": "a", "due": None})


# ---- needs_patch ----

def test_needs_patch_false_when_identical():
    d = core.desired_body(_issue())
    assert core.needs_patch(d, _task()) is False


def test_needs_patch_true_on_title_change():
    d = core.desired_body(_issue(title="새 제목"))
    assert core.needs_patch(d, _task()) is True


def test_needs_patch_compares_due_by_date_part():
    # API 는 due 를 "…T00:00:00.000Z" 로 돌려준다 — 날짜부만 같으면 diff 아님.
    d = core.desired_body(_issue(due="2026-08-20"))
    assert core.needs_patch(d, _task(due="2026-08-20T00:00:00.000Z")) is False
    assert core.needs_patch(d, _task(due="2026-08-21T00:00:00.000Z")) is True


def test_needs_patch_true_when_user_checked_in_google():
    # 단방향의 귀결: 폰에서 체크해도 되돌린다(트래커가 진실).
    d = core.desired_body(_issue(state="open"))
    assert core.needs_patch(d, _task(status="completed")) is True


# ---- plan_ops ----

def test_plan_ops_unmapped_open_issue_inserted():
    ops = core.plan_ops([_issue()], {}, {})
    assert ops == [("insert", 1, core.desired_body(_issue()))]


def test_plan_ops_mapped_identical_noop():
    assert core.plan_ops([_issue()], {"t1": _task()}, {1: "t1"}) == []


def test_plan_ops_mapped_but_vanished_task_reinserted():
    # 구글에서 사용자가 task 를 지웠다 → 재생성(자가 치유).
    ops = core.plan_ops([_issue()], {}, {1: "t1"})
    assert ops[0][0] == "insert"


def test_plan_ops_done_with_mapping_patched_completed():
    done = _issue(state="done")
    ops = core.plan_ops([done], {"t1": _task(status="needsAction")}, {1: "t1"})
    assert ops == [("patch", 1, "t1", core.desired_body(done))]


def test_plan_ops_done_without_mapping_untouched():
    # 소급 등록 안 함(spec).
    assert core.plan_ops([_issue(state="done")], {}, {}) == []


def test_plan_ops_done_with_mapping_but_task_gone_unmaps():
    assert core.plan_ops([_issue(state="done")], {}, {1: "t1"}) == [("unmap", 1)]


def test_plan_ops_deleted_issue_deletes_task_and_unmaps():
    ops = core.plan_ops([], {"t1": _task()}, {1: "t1"})
    assert ops == [("delete", 1, "t1")]


def test_plan_ops_deleted_issue_task_already_gone_unmaps():
    assert core.plan_ops([], {}, {1: "t1"}) == [("unmap", 1)]


def test_plan_ops_foreign_task_untouched():
    # "관제소" 목록에 사용자가 직접 만든(매핑 없는) task 는 불간섭(spec).
    assert core.plan_ops([], {"tx": _task(tid="tx")}, {}) == []


# ---- 매핑 db ----

def test_map_roundtrip(tmp_path):
    conn = core.map_connect(str(tmp_path / "m.db"))
    core.map_set(conn, 1, "t1")
    core.map_set(conn, 1, "t2")          # 재매핑(재생성) 덮어쓰기
    assert core.map_load(conn) == {1: "t2"}
    core.map_unset(conn, 1)
    assert core.map_load(conn) == {}


def test_meta_roundtrip(tmp_path):
    conn = core.map_connect(str(tmp_path / "m.db"))
    assert core.meta_get(conn, "tasklist_id") is None
    core.meta_set(conn, "tasklist_id", "L1")
    core.meta_set(conn, "tasklist_id", "L2")
    assert core.meta_get(conn, "tasklist_id") == "L2"


# ---- 실행부(execute_ops·read_issues) ----

class _StubReq:
    def __init__(self, result=None, err=None):
        self._result, self._err = result, err

    def execute(self):
        if self._err:
            raise self._err
        return self._result


class _StubTasks:
    """googleapiclient service.tasks() 대역 — 호출 기록만 남긴다."""
    def __init__(self, fail_on=None):
        self.calls = []
        self._fail_on = fail_on or set()
        self._seq = 0
        self.patch_err = RuntimeError("400 invalid argument")

    def insert(self, tasklist, body):
        self.calls.append(("insert", tasklist, body))
        if "insert" in self._fail_on:
            return _StubReq(err=RuntimeError("quota"))
        self._seq += 1
        return _StubReq(result={"id": f"new{self._seq}"})

    def patch(self, tasklist, task, body):
        self.calls.append(("patch", tasklist, task, body))
        if "patch" in self._fail_on:
            return _StubReq(err=self.patch_err)
        return _StubReq(result={})

    def delete(self, tasklist, task):
        self.calls.append(("delete", tasklist, task))
        return _StubReq(result="")


class _StubService:
    def __init__(self, **kw):
        self._tasks = _StubTasks(**kw)

    def tasks(self):
        return self._tasks


def test_execute_ops_insert_records_mapping(tmp_path):
    conn = core.map_connect(str(tmp_path / "m.db"))
    svc = _StubService()
    ok, fail, skipped = core.execute_ops(
        svc, "L1", conn, [("insert", 1, {"title": "a", "due": None})])
    assert (ok, fail, skipped) == (1, 0, 0)
    assert core.map_load(conn) == {1: "new1"}
    # insert 는 None 값이 제거된 body 로 나가야 한다.
    assert svc.tasks().calls[0] == ("insert", "L1", {"title": "a"})


def test_execute_ops_delete_unmaps(tmp_path):
    conn = core.map_connect(str(tmp_path / "m.db"))
    core.map_set(conn, 1, "t1")
    ok, fail, _ = core.execute_ops(_StubService(), "L1", conn,
                                   [("delete", 1, "t1")])
    assert (ok, fail) == (1, 0)
    assert core.map_load(conn) == {}


def test_execute_ops_isolates_failures(tmp_path):
    # 한 건 실패가 사이클 전체를 못 죽인다(spec) — 뒤 op 는 계속 실행.
    conn = core.map_connect(str(tmp_path / "m.db"))
    core.map_set(conn, 2, "t2")
    svc = _StubService(fail_on={"insert"})
    ok, fail, _ = core.execute_ops(
        svc, "L1", conn,
        [("insert", 1, {"title": "a"}), ("patch", 2, "t2", {"title": "b"})],
        log=lambda *_: None)
    assert (ok, fail) == (1, 1)
    assert core.map_load(conn) == {2: "t2"}      # 실패한 insert 는 매핑 없음


def test_execute_ops_dry_run_calls_nothing(tmp_path):
    conn = core.map_connect(str(tmp_path / "m.db"))
    svc = _StubService()
    ok, fail, _ = core.execute_ops(svc, "L1", conn,
                                   [("insert", 1, {"title": "a"}),
                                    ("unmap", 1)], dry=True,
                                   log=lambda *_: None)
    assert (ok, fail) == (2, 0)
    assert svc.tasks().calls == []
    assert core.map_load(conn) == {}             # dry 는 매핑도 안 건드린다


def _tracker_db(tmp_path, rows=(("제목", "", "open", None, "normal"),)):
    """미러가 읽는 모양의 최소 tracker.db — `kind` 칸은 라이브 스키마 그대로다
    (`tracker._MIGRATE_COLS` 의 `kind TEXT NOT NULL DEFAULT 'normal'`)."""
    import sqlite3 as s
    db = str(tmp_path / "tracker.db")
    c = s.connect(db)
    c.execute("CREATE TABLE issue (id INTEGER PRIMARY KEY, title TEXT,"
              " body TEXT, state TEXT, due TEXT,"
              " kind TEXT NOT NULL DEFAULT 'normal')")
    for i, (title, body, state, due, kind) in enumerate(rows, 1):
        c.execute("INSERT INTO issue VALUES (?,?,?,?,?,?)",
                  (i, title, body, state, due, kind))
    c.commit(); c.close()
    return db


def test_read_issues_ro(tmp_path):
    rows = core.read_issues(_tracker_db(tmp_path))
    assert rows == [{"id": 1, "title": "제목", "body": "", "state": "open",
                     "due": None}]


def test_read_issues_excludes_fragments(tmp_path):
    """인박스 조각(kind='idea')은 미러 입력에 아예 안 들어간다 — 들어가면
    `desired_body` 가 제목·본문을 그대로 구글 할 일로 만들어 **폰까지**
    간다(이슈 #354 코드리뷰 Critical-1, 라이브에서 실제로 발생: id=358
    'Fragment A' 가 미러됐고 gtasks-map.db 에 매핑이 남아 있었다).

    인박스의 약속이 "이슈로 만들지 않고 던져 둔다"이므로, 조각이 할 일이
    되는 순간 그 약속이 가장 눈에 띄는 자리(사용자 폰)에서 깨진다."""
    db = _tracker_db(tmp_path, rows=(
        ("진짜 이슈", "본문", "open", None, "normal"),
        ("머릿속 조각", "아직 여물지 않았다", "open", None, "idea"),
        ("급한 이슈", "", "open", None, "urgent"),
    ))
    ids = [r["id"] for r in core.read_issues(db)]
    assert ids == [1, 3], "조각이 미러 입력에 실렸거나 실이슈가 빠졌다"


def test_leaked_fragment_is_deleted_on_next_cycle(tmp_path):
    """이미 새어 나간 조각은 손으로 안 지운다 — 필터가 들어간 다음 사이클에
    `plan_ops` 가 delete 를 낸다(매핑엔 있는데 트래커엔 없는 id).

    이 판정이 "구글 쪽 수동 정리 불필요"의 근거다."""
    db = _tracker_db(tmp_path, rows=(
        ("진짜 이슈", "", "open", None, "normal"),
        ("Fragment A", "", "open", None, "idea"),
    ))
    issues = core.read_issues(db)
    mapping = {1: "t-real", 2: "t-leaked"}       # 조각이 이미 미러된 상태
    tasks = {"t-real": _task(tid="t-real", title="진짜 이슈",
                             notes="— 관제소 #1"),
             "t-leaked": _task(tid="t-leaked", title="Fragment A",
                               notes="— 관제소 #2")}
    ops = core.plan_ops(issues, tasks, mapping)
    assert ("delete", 2, "t-leaked") in ops
    assert not [o for o in ops if o[1] == 1], "실이슈까지 건드리면 안 된다"


def test_leaked_fragment_already_gone_in_google_just_unmaps(tmp_path):
    """양 상태 매트릭스 — 구글 쪽 task 가 이미 없으면 delete 가 아니라
    unmap 이다(매핑만 정리). 어느 쪽이든 사람 손이 필요 없다."""
    db = _tracker_db(tmp_path, rows=(("Fragment A", "", "open", None, "idea"),))
    ops = core.plan_ops(core.read_issues(db), {}, {1: "t-gone"})
    assert ops == [("unmap", 1)]


def test_read_issues_missing_db_raises(tmp_path):
    import pytest as pt
    with pt.raises(Exception):
        core.read_issues(str(tmp_path / "no.db"))   # ro 는 파일을 만들지 않는다


# ---- notes 상한은 UTF-16 코드 유닛(#551) ----

def test_desired_body_limit_counts_utf16_units_not_code_points():
    """라이브 #466 재현: 8192 코드 포인트인데 BMP 밖 문자('📊', 서로게이트
    쌍) 하나로 UTF-16 8193 → 구글이 400 badRequest. 바이트는 상한이 아니다
    (#453 은 13,707 바이트로 통과). 상한은 UTF-16 단위로 재야 한다."""
    body = "📊" + "가" * 9000
    d = core.desired_body(_issue(iid=466, body=body))
    assert core._u16len(d["notes"]) <= 8192
    assert d["notes"].startswith("📊")
    assert d["notes"].endswith("— 관제소 #466")


def test_desired_body_truncation_never_splits_surrogate_pair():
    # 잘리는 경계에 BMP 밖 문자가 걸리면 그 문자를 통째로 버린다(반쪽 금지).
    marker = "— 관제소 #7"
    keep = 8192 - core._u16len(marker) - 2
    body = "가" * (keep - 1) + "📊" + "나" * 100      # 📊 가 keep 경계에 걸림
    d = core.desired_body(_issue(iid=7, body=body))
    text = d["notes"][:-(len(marker) + 2)]
    assert "📊" not in text and len(text) == keep - 1
    assert core._u16len(d["notes"]) <= 8192
    d["notes"].encode("utf-16-le")                   # 반쪽 서로게이트면 여기서 죽는다


def test_u16cut_exact_fit_keeps_pair():
    assert core._u16cut("a📊", 3) == "a📊"
    assert core._u16cut("a📊", 2) == "a"
    assert core._u16cut("abc", 5) == "abc"


def test_u16len_and_cut_survive_lone_surrogate():
    # 옛 len() 은 홀 서로게이트에 안 죽었다 — 길이 재기가 사이클을 죽이면 안 된다.
    lone = "a\ud83d" + "b" * 5
    assert core._u16len(lone) == 7 and core._u16cut(lone, 3) == "a\ud83db"


# ---- 격리(quarantine) — 영구 실패 레코드가 유닛을 빨갛게 못 물들인다(#551) ----
#
# 규칙: 같은 지문의 **4xx 가 QUARANTINE_AFTER(3) 회 연속**이어야 skip. 5xx·소켓
# 예외는 매 사이클 실패로 세고 절대 skip 하지 않는다(장애는 빨강이어야 한다).

class _Resp:
    def __init__(self, status):
        self.status = status


class _HttpErr(Exception):
    """googleapiclient.errors.HttpError 대역 — core 가 보는 건 .resp.status 뿐."""
    def __init__(self, status, msg="err"):
        super().__init__(f"<HttpError {status} {msg}>")
        self.resp = _Resp(status)


def _patch_op(iid=466, tid="t466", title="a"):
    return ("patch", iid, tid, {"title": title, "notes": "n",
                                "status": "completed", "due": None})


def _svc(err=None):
    svc = _StubService(fail_on={"patch"} if err else None)
    if err:
        svc.tasks().patch_err = err
    return svc


def _run(svc, conn, ops, now="t", notify=None):
    return core.execute_ops(svc, "L1", conn, ops, log=lambda *_: None, now=now,
                            notify=notify or (lambda *a, **k: None))


def test_http_status_and_permanent_classification():
    assert core.http_status(_HttpErr(400)) == 400
    assert core.http_status(RuntimeError("socket")) is None
    assert core.is_permanent(_HttpErr(400)) and core.is_permanent(_HttpErr(404))
    assert not core.is_permanent(_HttpErr(503))
    assert core.is_permanent(_HttpErr(429))          # 429 도 4xx — 지시대로 격리 자격
    assert not core.is_permanent(TimeoutError("t"))


def test_quarantine_first_4xx_is_strike_one_still_sent_and_failed(tmp_path):
    conn = core.map_connect(str(tmp_path / "m.db"))
    r = _run(_svc(_HttpErr(400)), conn, [_patch_op()], now="2026-09-14T15:00:00")
    assert r == (0, 1, 0) and core.exit_code(r) == 1
    q = core.quarantine_load(conn)[466]
    assert q["sig"] == core.op_sig(_patch_op())
    assert (q["count"], q["skips"], q["first_seen"]) == (1, 0, "2026-09-14T15:00:00")
    assert "400" in q["err"]


def test_quarantine_same_sig_skipped_not_sent_not_failed(tmp_path):
    """4xx 3연속(strike 1·2·3 은 전부 보내고 실패로 셈 → exit 1) 뒤 네 번째
    사이클부터 API 로 안 보내고 skipped 로만 센다 — fail=0, exit 0.
    이것이 #539/#551 의 요구다."""
    conn = core.map_connect(str(tmp_path / "m.db"))
    svc = _svc(_HttpErr(400))
    for i in range(3):
        r = _run(svc, conn, [_patch_op()], now=f"2026-09-14T15:0{i}:00")
        assert r == (0, 1, 0), f"strike {i + 1} 은 아직 보내고 실패로 센다"
        assert core.exit_code(r) == 1
    assert len(svc.tasks().calls) == 3
    lines = []
    r = core.execute_ops(svc, "L1", conn, [_patch_op()], log=lines.append,
                         now="2026-09-14T15:05:00",
                         notify=lambda *a, **k: None)
    assert r == (0, 0, 1) and core.exit_code(r) == 0
    assert len(svc.tasks().calls) == 3, "격리된 op 가 API 로 나갔다"
    assert lines == ["격리 skip issue=466 (4xx 3회·skip 0회,"
                     " since 2026-09-14T15:00:00)"]
    q = core.quarantine_load(conn)[466]
    assert (q["count"], q["skips"], q["last_seen"]) == (3, 1, "2026-09-14T15:05:00")


def test_transient_503_never_quarantined(tmp_path):
    """(a) 503 두 번 뒤 성공 — 한 번도 skip 되지 않고, 실패 사이클은 exit 1.
    5xx 는 우리 레코드 잘못이 아니라 strike 도 안 쌓인다."""
    conn = core.map_connect(str(tmp_path / "m.db"))
    svc = _svc(_HttpErr(503))
    for _ in range(2):
        r = _run(svc, conn, [_patch_op()])
        assert r == (0, 1, 0) and core.exit_code(r) == 1
    assert core.quarantine_load(conn) == {}, "5xx 가 격리 표에 올랐다"
    svc.tasks()._fail_on = set()
    assert _run(svc, conn, [_patch_op()]) == (1, 0, 0)
    assert len(svc.tasks().calls) == 3, "매 사이클 보냈어야 한다"


def test_transient_socket_error_never_quarantined_even_many_times(tmp_path):
    conn = core.map_connect(str(tmp_path / "m.db"))
    svc = _svc(RuntimeError("socket timeout"))
    for _ in range(5):
        assert _run(svc, conn, [_patch_op()]) == (0, 1, 0)
    assert len(svc.tasks().calls) == 5 and core.quarantine_load(conn) == {}


def test_quarantine_400_three_times_then_skipped(tmp_path):
    """(b) 400 ×3 → 셋째 사이클도 실패로 셈, 넷째부터 skip exit 0."""
    conn = core.map_connect(str(tmp_path / "m.db"))
    svc = _svc(_HttpErr(400))
    results = [_run(svc, conn, [_patch_op()]) for _ in range(4)]
    assert [r.fail for r in results] == [1, 1, 1, 0]
    assert [r.skipped for r in results] == [0, 0, 0, 1]
    assert [core.exit_code(r) for r in results] == [1, 1, 1, 0]


def test_quarantine_sig_change_resets_strikes(tmp_path):
    """(c) 400 ×2 뒤 내용 변경 → 카운터 리셋(새 지문 strike 1), 보내진다."""
    conn = core.map_connect(str(tmp_path / "m.db"))
    svc = _svc(_HttpErr(400))
    for _ in range(2):
        _run(svc, conn, [_patch_op()], now="t1")
    assert core.quarantine_load(conn)[466]["count"] == 2
    r = _run(svc, conn, [_patch_op(title="b")], now="t3")
    assert r == (0, 1, 0)
    q = core.quarantine_load(conn)[466]
    assert q["sig"] == core.op_sig(_patch_op(title="b"))
    assert (q["count"], q["skips"], q["first_seen"]) == (1, 0, "t3")
    assert len(svc.tasks().calls) == 3


def test_quarantine_changed_sig_is_retried_and_released_on_success(tmp_path):
    conn = core.map_connect(str(tmp_path / "m.db"))
    svc = _svc(_HttpErr(400))
    for _ in range(3):
        _run(svc, conn, [_patch_op()])
    assert _run(svc, conn, [_patch_op()]).skipped == 1        # 격리 확인
    svc.tasks()._fail_on = set()                              # 본문이 바뀌고 API 가 받아 줌
    lines = []
    r = core.execute_ops(svc, "L1", conn, [_patch_op(title="b")],
                         log=lines.append, notify=lambda *a, **k: None)
    assert r == (1, 0, 0)
    assert len(svc.tasks().calls) == 4, "변경된 op 는 보내야 한다"
    assert core.quarantine_load(conn) == {}
    assert any("격리 해제 issue=466" in ln for ln in lines)


def test_quarantine_released_when_no_op_needed(tmp_path):
    # 조정이 끝나(op 없음) 더는 문제가 아니면 행이 남지 않는다.
    conn = core.map_connect(str(tmp_path / "m.db"))
    _run(_svc(_HttpErr(400)), conn, [_patch_op()])
    r = _run(_StubService(), conn, [])
    assert r == (0, 0, 0) and core.quarantine_load(conn) == {}


def test_quarantine_skip_does_not_hide_other_new_failure(tmp_path):
    """격리의 존재 이유 — 466 이 조용해진 뒤 **다른** 레코드의 새 실패는
    여전히 빨강이다."""
    conn = core.map_connect(str(tmp_path / "m.db"))
    svc = _svc(_HttpErr(400))
    for _ in range(3):
        _run(svc, conn, [_patch_op()])
    r = _run(svc, conn, [_patch_op(), _patch_op(iid=470, tid="t470")])
    assert r == (0, 1, 1) and core.exit_code(r) == 1
    assert sorted(core.quarantine_load(conn)) == [466, 470]


def test_quarantine_dry_run_writes_nothing(tmp_path):
    conn = core.map_connect(str(tmp_path / "m.db"))
    svc = _svc(_HttpErr(400))
    for _ in range(3):
        _run(svc, conn, [_patch_op()], now="t1")
    lines = []
    r = core.execute_ops(svc, "L1", conn,
                         [_patch_op(), _patch_op(iid=470, tid="t470")],
                         dry=True, log=lines.append, now="t2",
                         notify=lambda *a, **k: None)
    assert r == (1, 0, 1)                    # dry: 격리 skip 은 보이고, 나머진 ok
    assert lines[0].startswith("[dry] 격리 skip issue=466")
    q = core.quarantine_load(conn)
    assert list(q) == [466]
    assert (q[466]["count"], q[466]["skips"], q[466]["last_seen"]) == (3, 0, "t1")


def test_quarantine_table_migrates_missing_skips_column(tmp_path):
    # 첫 판(43ad4828b)이 만든 표엔 skips 칸이 없다 — 열 때 붙인다.
    import sqlite3 as s
    db = str(tmp_path / "m.db")
    c = s.connect(db)
    c.execute("CREATE TABLE quarantine (iid INTEGER PRIMARY KEY, sig TEXT NOT NULL,"
              " err TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,"
              " count INTEGER NOT NULL)")
    c.execute("INSERT INTO quarantine VALUES (466,'s','e','t','t',3)")
    c.commit(); c.close()
    conn = core.map_connect(db)
    assert core.quarantine_load(conn)[466]["skips"] == 0


def test_quarantine_clear_and_drop(tmp_path):
    conn = core.map_connect(str(tmp_path / "m.db"))
    core.quarantine_put(conn, 1, "s", "e", "t")
    core.quarantine_put(conn, 2, "s", "e" * 2000, "t")
    assert len(core.quarantine_load(conn)[2]["err"]) == 500
    core.quarantine_drop(conn, 1)
    assert [r["iid"] for r in core.quarantine_list(conn)] == [2]
    assert core.quarantine_clear(conn) == 1
    assert core.quarantine_list(conn) == []


# ---- 실패 알림 — 보내서 실패한 건은 폰으로, skip 은 조용히 ----

def test_notify_fires_once_per_sent_failure_not_for_skip(tmp_path):
    conn = core.map_connect(str(tmp_path / "m.db"))
    svc = _svc(_HttpErr(400))
    sent = []
    rec = lambda iid, kind, sig, err: sent.append((iid, kind, sig))  # noqa: E731
    for _ in range(3):
        _run(svc, conn, [_patch_op()], notify=rec)
    assert sent == [(466, "patch", core.op_sig(_patch_op()))] * 3
    _run(svc, conn, [_patch_op()], notify=rec)               # 격리 skip
    assert len(sent) == 3, "skip 이 알림을 냈다"
    _run(svc, conn, [_patch_op(), _patch_op(iid=470, tid="t470")], notify=rec)
    assert sent[-1][0] == 470 and len(sent) == 4


def test_notify_failure_goes_through_watchdog_notify_with_dedup(monkeypatch):
    calls = []
    monkeypatch.setattr(core, "_emit",
                        lambda kind, title, **kw: calls.append((kind, title, kw)))
    sig = core.op_sig(_patch_op())
    core.notify_failure(466, "patch", sig, _HttpErr(400, "bad"))
    (kind, title, kw), = calls
    assert kind == "other" and "466" in title and "patch" in title
    assert kw["dedup"] == f"gtasks-fail:466:{sig[:12]}"
    assert kw["prio"] == 4 and "400" in kw["body"]


def test_notify_failure_swallows_emit_error(monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("ntfy down")
    monkeypatch.setattr(core, "_emit", boom)
    core.notify_failure(466, "patch", "s" * 40, RuntimeError("x"))   # 예외 안 남
    assert "알림 실패" in capsys.readouterr().err


def test_execute_ops_default_notify_uses_emit_and_cannot_break_sync(
        tmp_path, _no_real_notify):
    # 기본 notify 경로(인자 생략) 가 _emit 을 부른다 — 위 autouse 기록기로 확인.
    conn = core.map_connect(str(tmp_path / "m.db"))
    r = core.execute_ops(_svc(_HttpErr(400)), "L1", conn, [_patch_op()],
                         log=lambda *_: None)
    assert r == (0, 1, 0)
    assert len(_no_real_notify) == 1
    assert _no_real_notify[0][1]["dedup"].startswith("gtasks-fail:466:")


def test_summary_line_and_exit_code():
    r = core.OpsResult(ok=5, fail=0, skipped=1)
    assert core.summary_line(r, 6, 491, 466) == (
        "동기화: 작업 6건 성공 5 실패(신규) 0 격리 skip 1 (이슈 491, task 466)")
    assert core.exit_code(r) == 0
    assert core.exit_code(core.OpsResult(0, 1, 3)) == 1
