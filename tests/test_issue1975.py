"""이슈 #1975 — 받는 사람 점검을 합격선 승인 전으로: 승인 뒤 점검 결정 거절, 합격선 기록 경고, 발사 지시.

설계 `specs/2026-11-20-req-check-at-scope-1975-design.md` 6.8·6.9·6.10."""
import sqlite3

import issue_file
import issues
import requirement
import tracker

GOOD = '{"questions": [{"text": "q", "kind": "기능", "evidence": "e"}]}'.encode()
SCOPE = "A 를 한다\n- 밖: B 는 밖"
MODES = ("do", "design", "probe")
# 셋 다 결정 글 검사(`decisions.lint_decision`)를 지난다 — 계획 작성 때 재었다.
ASK = ("[결정 필요] 받는 사람 점검 기능 지적 — 받는 사람이 이 회차 결과물을 읽고 제품을 고쳐야 풀리는 물음을 냈다 — "
       "1) 백업 옵션이 없다: 이번 요건에서 고친다 — 요건에 단 이슈가 생긴다 / 문서에 안내로 남긴다 — 매뉴얼에 안내가 붙고 기능은 그대로다 / "
       "그대로 둔다 — 아무것도 바꾸지 않는다 (권장, 요건 기대 결과를 막지 않는다) · 2) 완료 표시가 없다: 이번 요건에서 고친다 — 요건에 단 이슈가 생긴다 "
       "(권장, 요건 기대 결과를 막는다) / 문서에 안내로 남긴다 — 매뉴얼에 안내가 붙고 기능은 그대로다 / 그대로 둔다 — 아무것도 바꾸지 않는다 · 기본값(답 없으면): 없음 — 기다린다")
APPROVAL = ("[결정 필요] 합격선 승인 — 이번 판은 백업 옵션 안내까지이고 재녹화는 밖이다. 받는 사람 점검 물음 2개를 녹였다(문서 1개는 할 일로, 그대로 둘 1개는 바로 앞 줄) — "
            "1) 이대로 승인 — 합격선을 기록하고 착수한다 (권장, 점검 물음을 다 녹였다) 2) 고칠 곳을 적는다 — 적은 대로 고쳐 다시 묻는다 · 기본값(답 없으면): 없음 — 기다린다")
REGISTER = ("[결정 필요] [판 밖 등록] 백업 옵션 안내 — 받는 사람 점검 지적에서 나온 판 밖 일이다 — "
            "1) 후속 이슈로 등록한다 — 새 이슈가 생긴다 (권장, 이 판 밖이다) 2) 등록하지 않는다 — 아무것도 안 남는다 · 기본값(답 없으면): 1")
INSTR_HEAD = "- 받는 사람 점검:"


def _db(fn):
    conn = tracker.connect()
    try:
        return fn(conn)
    finally:
        conn.close()


def _req_issue(body=""):
    def mk(conn):
        r = tracker.create(conn, "요건", size="S", is_req=1)
        return r, tracker.create(conn, "달림", size="M", req_id=r, body=body)
    return _db(mk)


def _plain_issue(body=""):
    return _db(lambda conn: tracker.create(conn, "요건 밖", size="M", body=body))


def _record(iid):
    _db(lambda conn: issue_file.save(conn, iid, requirement.CHECK_FILE, GOOD, note=requirement.CHECK_NOTE_BEFORE))


def _row(iid):
    return _db(lambda conn: tracker.get(conn, iid))


def _post_log(iid, text, kind="cli"):
    tracker.set_src(kind, "issue-log", "abcd1234")
    try:
        return issues.handle_log(iid, {"text": [text], "back": [""]})
    finally:
        tracker.clear_src()


def _counts(iid):
    return _db(lambda conn: (len(tracker.logs(conn, iid)), len(tracker.decisions(conn, iid))))


# ── 6.8 승인 뒤 점검 결정 거절 ─────────────────────────────────────────────

def test_check_titled_decision_refused_once_recorded():
    r, c = _req_issue()
    _record(c)
    before = _counts(c)
    status, body, loc = _post_log(c, ASK)
    assert (status, loc) == (422, "")
    assert body == issues.REQ_CHECK_REFUSAL.format(req=r)
    assert _counts(c) == before


def test_old_flow_issue_without_record_can_still_raise_check_decision():
    """배포 전에 뜬 세션(점검 기록 첨부 없음)은 합격선이 있어도 옛 절차대로 결정을 올린다(설계 6.8 끝 문단)."""
    _r, c = _req_issue(body=issues.apply_scope("", SCOPE))
    before = _counts(c)
    assert _post_log(c, ASK)[0] == 200
    assert _counts(c)[1] == before[1] + 1


def test_first_approval_passes_then_reapproval_refused():
    """제목 「합격선 승인」 결정은 배경에 점검을 말해도 합격선 기록 전에는 지나고, 기록 뒤 같은 꼴은 (나)로 막힌다."""
    _r, c = _req_issue()
    _record(c)
    assert _post_log(c, APPROVAL)[0] == 200
    assert issues.handle_scope_api(c, SCOPE)[0] == 200
    assert _post_log(c, APPROVAL)[0] == 422


def test_after_scope_any_mention_refused_but_web_and_plain_issue_pass():
    _r, c = _req_issue()
    _record(c)
    assert issues.handle_scope_api(c, SCOPE)[0] == 200
    assert _post_log(c, REGISTER)[0] == 422
    assert _post_log(c, REGISTER, "web")[0] == 200
    plain = _plain_issue(body=issues.apply_scope("", SCOPE))
    _record(plain)
    assert _post_log(plain, ASK)[0] == 200


# ── 6.9 합격선 기록 때 경고 ────────────────────────────────────────────────

def test_scope_warns_when_requirement_issue_has_no_check():
    r, c = _req_issue()
    status, text = issues.handle_scope_api(c, SCOPE)
    assert status == 200
    assert issues.REQ_CHECK_SCOPE_WARN.format(req=r) in text.splitlines()

    _r2, c2 = _req_issue()
    _record(c2)
    status, text = issues.handle_scope_api(c2, SCOPE)
    assert status == 200 and "받는 사람 점검 기록이 없다" not in text

    plain = _plain_issue()
    status, text = issues.handle_scope_api(plain, SCOPE)
    assert status == 200 and "받는 사람 점검 기록이 없다" not in text


# ── 6.10 발사 프롬프트 ─────────────────────────────────────────────────────

def test_launch_instr_by_scope_and_mode():
    r, c = _req_issue()
    row = _row(c)
    before = issues.REQ_CHECK_INSTR_BEFORE.format(req=r)
    for m in ("do", "design"):
        assert issues.session_prompt(row, m).count(before) == 1, m
    assert INSTR_HEAD not in issues.session_prompt(row, "probe")

    scoped = dict(row, body=issues.apply_scope(row["body"], SCOPE))
    assert issues.REQ_CHECK_INSTR_AFTER.format(req=r) in issues.session_prompt(scoped, "do")

    _record(c)
    assert INSTR_HEAD not in issues.session_prompt(_row(c), "do")


def test_launch_prompt_bytes_unchanged_outside_requirement():
    """요건 밖 이슈의 프롬프트는 바이트 그대로다 — 같은 행에서 요건만 떼어 견준다(`test_issue1215.py` 방식)."""
    r, c = _req_issue()
    row = _row(c)
    plain = dict(row, req_id=None)
    for m in MODES:
        assert (issues.session_prompt(row, m).replace(issues.REQ_CHECK_INSTR_BEFORE.format(req=r), "")
                == issues.session_prompt(plain, m)), m


def test_launch_prompt_survives_db_error(monkeypatch):
    _r, c = _req_issue()
    row = _row(c)

    def boom(conn, iid):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(requirement, "check_rounds", boom)
    p = issues.session_prompt(row, "do")
    assert p and INSTR_HEAD not in p
