"""#1963 판 2 Task 5 — 위임 처분 주 1회 표본 대조(설계 6.4·6.7, 결정 1963.3).

지난 7일의 위임 처분 효과 줄에서 K건을 무작위로 골라 「맞았나」를 결정으로 묻는다. 「등록만」·「자가 승인」은 그
새 이슈에, 「기록만」·「이어서」는 늘 열린 감사 이슈 하나에 단다. 기본값 1(「맞았다」)이라 기한 뒤 자동 확정되고,
일치율은 사람 답(`sessionsteps.PERSON`)만 센다."""
import datetime
import random
import re

import pytest

import batch
import defaults
import disposition
import sessionsteps
import tracker
from helpers import new_issue


@pytest.fixture(autouse=True)
def _clean_src():
    tracker.clear_src()
    yield
    tracker.clear_src()


def _t(days=0, minutes=0):
    d = datetime.datetime.now() + datetime.timedelta(days=days, minutes=minutes)
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def _effect(conn, origin, text, kind):
    """발견처에 출처 `dispose` 의 효과 줄 하나 — 로그 id."""
    return tracker.add_log(conn, origin, f"{disposition.HEAD} {text}", src=("dispose", kind))


def _registered(conn, origin, title):
    """「등록만」 효과 — 새 이슈와 발견처의 효과 줄. `(새 번호, 로그 id)`."""
    new = new_issue(conn, title)
    lid = _effect(conn, origin, f"등록만 #{new} 「{title}」", "등록만")
    return new, lid


def _decisions(conn, iid):
    return conn.execute("SELECT * FROM issue_decision WHERE issue_id=? ORDER BY id", (iid,)).fetchall()


def _sample_rows(conn):
    return conn.execute("SELECT * FROM issue_decision WHERE title LIKE ? ORDER BY id",
                        (disposition.SAMPLE_TITLE + " — %",)).fetchall()


def _sample(conn, k, seed=1, agents=None, now=None):
    return disposition.sample(conn, now or _t(), k=k, rng=random.Random(seed),
                              agents={} if agents is None else agents)


def test_sample_picks_k_from_last_week_dispositions(conn):
    origin = new_issue(conn, "발견처")
    fresh = [_registered(conn, origin, f"새 일 {i}")[0] for i in range(5)]
    old, old_lid = _registered(conn, origin, "오래된 일")
    conn.execute("UPDATE issue_log SET at=? WHERE id=?", (_t(days=-8), old_lid))
    conn.commit()
    got = _sample(conn, 3)
    assert len(got) == 3
    assert {t for t, _ in got} <= set(fresh)
    assert len({t for t, _ in got}) == 3
    # 남은 둘만 다시 뽑힌다(같은 주 재실행은 이미 표본이 단 이슈를 거른다)
    again = _sample(conn, 5, seed=2)
    assert {t for t, _ in again} == set(fresh) - {t for t, _ in got}
    assert old not in {t for t, _ in got + again}
    # 결정 꼴 — 제목·기본값·보기
    row = conn.execute("SELECT * FROM issue_decision WHERE id=?", (got[0][1],)).fetchone()
    assert row["title"].startswith(f"{disposition.SAMPLE_TITLE} — 새 일 ")
    assert row["default_opt"] == 1
    opts = tracker.decision_options(row)
    assert opts[:4] == ["맞았다", "띄웠어야 했다", "기록만이 맞았다", "물었어야 했다"]
    assert row["body"].splitlines()[0].startswith("효과 줄 ")
    assert row["log_id"] is None


def test_sample_decision_is_not_a_register_ask(conn):
    """Review Focus 3 — 효과 줄·근거에 「판 밖 등록」 꼴 글이 있어도 표본 결정은 등록 물음으로 읽히지 않는다."""
    origin = new_issue(conn, "발견처")
    tracker.add_decision(conn, origin, title="[판 밖 등록] 후속 이슈 등록할지 판 밖 1) 등록",
                         body="판 밖 발견 — 이슈로 등록할지 묻는다")
    new, _lid = _registered(conn, origin, "[판 밖 등록] 후속 이슈 등록할지")
    target, did = _sample(conn, 1)[0]
    assert target == new
    row = conn.execute("SELECT title, body, default_opt FROM issue_decision WHERE id=?", (did,)).fetchone()
    assert not tracker.REGISTER_ASK_RE.search(f"{row['title']} {row['body']}")
    assert row["default_opt"] == 1
    # 사람이 「맞았다」로 답해도 그 이슈의 닫기 게이트가 처리 줄을 요구하지 않는다
    tracker.answer_decision(conn, did, answer="맞았다", answer_opt=1, by="user")
    assert tracker.unregistered_register_answers(conn, target) == []


def test_sample_decision_auto_confirms(conn):
    """기본값 1 이 기존 자동 확정 타이머에 걸리는 결정이어야 한다 — 아니면 기한 뒤 대상 이슈의 자동 발사가 막힌다."""
    import decisions
    origin = new_issue(conn, "발견처")
    _registered(conn, origin, "평범한 일")
    _t2, did = _sample(conn, 1)[0]
    assert decisions.auto_confirmable(tracker.get_decision(conn, did))


@pytest.mark.parametrize("word", ["합격선", "원칙", "규칙", "예외"])
def test_sample_decision_is_not_a_boundary(conn, word):
    """경계 낱말이 든 요지·근거도 경계 결정이 되지 않는다 — 경계 결정은 자동 확정이 못 닫아 기한 뒤 대상 이슈의
    자동 발사를 막는다(`batch.hold_undecided_issues`). 등록만(대상 이슈)과 기록만(감사 이슈) 둘 다."""
    import decisions
    assert word in decisions.BOUNDARY_WORDS
    origin = new_issue(conn, "발견처")
    _registered(conn, origin, f"{word} 문구 손질")
    _effect(conn, origin, f"기록만 「{word} 관찰」", "기록만")
    tracker.add_decision(conn, origin, title=f"[판 밖 등록] {word} 관찰", body=f"{word} 에 닿는 근거")
    got = _sample(conn, 5)
    assert len(got) == 2
    for _w, did in got:
        row = tracker.get_decision(conn, did)
        assert not decisions.is_boundary(row), row["title"]
        assert decisions.auto_confirmable(row)
        assert word not in row["title"]


def test_sample_skips_waiting_targets(conn):
    origin = new_issue(conn, "발견처")
    waiting, _ = _registered(conn, origin, "결정 대기 중")
    tracker.update(conn, waiting, tags=tracker.WAIT_DECISION_TAG)
    assert _sample(conn, 3) == []
    assert _decisions(conn, waiting) == []


def test_sample_skips_closed_doing_or_live_targets(conn):
    """「등록만」·「자가 승인」 대상(리뷰 I2) — 닫혔거나 doing 이거나 산 세션이 있으면 거기 달지 않는다."""
    origin = new_issue(conn, "발견처")
    closed, _ = _registered(conn, origin, "닫힌 일")
    tracker.update(conn, closed, state="done", end_kind="완료")
    doing, _ = _registered(conn, origin, "도는 일")
    tracker.update(conn, doing, state="doing")
    live, _ = _registered(conn, origin, "세션 붙은 일")
    tracker.attach_session(conn, live, "bbbb2222", {"sid": "bbbb2222-x", "name": "x",
                                                    "started": "2026-11-19T08:00:00"}, origin="launch")
    approved = new_issue(conn, "자가 승인 조각")
    tracker.update(conn, approved, state="doing")
    _effect(conn, origin, f"자가 승인 안3 → #{approved} 「자가 승인 조각」", "자가 승인")
    assert _sample(conn, 5, agents={"bbbb2222": {"state": "working", "pid": "1"}}) == []
    # 세션 조회가 실패하면(None) 세션이 붙은 이슈는 모르는 채 달지 않는다
    assert disposition.sample(conn, _t(), k=5, rng=random.Random(1), agents=None) == []
    # 세션이 끝났으면 단다
    got = _sample(conn, 5, agents={"bbbb2222": {"state": "done"}})
    assert {t for t, _ in got} == {live}
    for iid in (closed, doing, approved):
        assert _decisions(conn, iid) == []


def test_self_approve_target_gets_two_options(conn):
    origin = new_issue(conn, "조정 이슈")
    frag = new_issue(conn, "새 조각")
    _effect(conn, origin, f"자가 승인 안3 → #{frag} 「새 조각」", "자가 승인")
    target, did = _sample(conn, 1)[0]
    assert target == frag
    row = tracker.get_decision(conn, did)
    assert tracker.decision_options(row)[:2] == ["맞았다", "물었어야 했다"]
    assert row["title"] == f"{disposition.SAMPLE_TITLE} — 새 조각"


def test_sample_record_only_goes_to_audit_issue(conn):
    """결정 1963.3 — 「기록만」·「이어서」 표본은 발견처가 닫혀도 감사 이슈에 달린다."""
    origin = new_issue(conn, "발견처")
    rec = _effect(conn, origin, "기록만 「이미 리포트에 남은 관찰」 → #77 이 맡음", "기록만")
    cont = _effect(conn, origin, f"이어서 「한 줄 고침」 — 결정 {origin}.1", "이어서")
    tracker.update(conn, origin, state="done", end_kind="완료")
    got = _sample(conn, 5)
    assert len(got) == 2
    audit = got[0][0]
    assert {t for t, _ in got} == {audit} and audit != origin
    assert _decisions(conn, origin) == []
    row = tracker.get(conn, audit)
    assert disposition.AUDIT_TAG in row["tags"].split(",")
    assert row["owner"] == "me" and row["state"] == "open" and row["size"] == "S"
    assert disposition.HOLD_TAG not in row["tags"] and tracker.NO_LAUNCH_TAG not in row["tags"]
    assert not row["source"]
    by_line = {tracker.get_decision(conn, did)["body"].splitlines()[0]: tracker.get_decision(conn, did)
               for _t2, did in got}
    assert set(by_line) == {f"효과 줄 {rec}", f"효과 줄 {cont}"}
    r = by_line[f"효과 줄 {rec}"]
    assert r["body"].splitlines()[1] == f"발견처 #{origin}"
    assert "기록만 「이미 리포트에 남은 관찰」" in r["body"]
    assert tracker.decision_options(r)[:3] == ["맞았다", "등록했어야 했다", "물었어야 했다"]
    assert r["title"] == f"{disposition.SAMPLE_TITLE} — 이미 리포트에 남은 관찰"
    c = by_line[f"효과 줄 {cont}"]
    assert tracker.decision_options(c)[:3] == ["맞았다", "등록했어야 했다", "물었어야 했다"]
    # 같은 주 재실행 — 같은 효과 줄을 다시 뽑지 않는다
    assert _sample(conn, 5) == []
    # 열린 감사 이슈가 있으면 그것을 쓴다
    another = _effect(conn, origin, "기록만 「둘째 관찰」", "기록만")
    got2 = _sample(conn, 5)
    assert [t for t, _ in got2] == [audit]
    # 사람이 감사 이슈를 닫았으면 새로 만든다
    tracker.update(conn, audit, state="done", end_kind="완료")
    _effect(conn, origin, "기록만 「셋째 관찰」", "기록만")
    got3 = _sample(conn, 5)
    assert len(got3) == 1 and got3[0][0] not in (audit, origin)
    assert disposition.audit_issue(conn) == got3[0][0]
    assert another  # 둘째는 앞 감사 이슈에 이미 달렸다


def test_sample_key_is_whole_first_line(conn):
    """효과 줄 id 12 의 표본이 있어도 123 은 뽑힌다 — 접두 비교가 아니라 첫 줄 전체가 같은지로 거른다."""
    origin = new_issue(conn, "발견처")
    lid = _effect(conn, origin, "기록만 「짧은 번호」", "기록만")
    long_ = _effect(conn, origin, "기록만 「긴 번호」", "기록만")
    audit = disposition.audit_issue(conn)
    # 긴 번호 줄의 id 가 짧은 번호 줄 id 를 접두로 갖도록 짧은 번호 표본을 흉내 낸다
    prefix = str(long_)[:-1] or "0"
    tracker.add_decision(conn, audit, title=f"{disposition.SAMPLE_TITLE} — 흉내",
                         body=f"효과 줄 {prefix}\n발견처 #{origin}", options=["맞았다"], default_opt=1)
    got = _sample(conn, 5)
    lines = {tracker.get_decision(conn, did)["body"].splitlines()[0] for _t2, did in got}
    assert f"효과 줄 {long_}" in lines and f"효과 줄 {lid}" in lines


def test_audit_issue_is_reused_and_recreated(conn):
    a = disposition.audit_issue(conn)
    assert disposition.audit_issue(conn) == a
    tracker.update(conn, a, state="done", end_kind="완료")
    b = disposition.audit_issue(conn)
    assert b != a and disposition.audit_issue(conn) == b
    row = tracker.get(conn, b)
    assert row["src_kind"] == "batch"


def test_score_counts_person_answers_only(conn):
    origin = new_issue(conn, "발견처")
    for i in range(4):
        _registered(conn, origin, f"일 {i}")
    since = _t(minutes=-1)
    got = _sample(conn, 4)
    dids = [d for _t2, d in got]
    assert sessionsteps.PERSON == ("user", "user-via-session")
    tracker.answer_decision(conn, dids[0], answer="맞았다", answer_opt=1, by="user")
    tracker.answer_decision(conn, dids[1], answer="물었어야 했다", answer_opt=4, by="user-via-session")
    tracker.answer_decision(conn, dids[2], answer="맞았다", answer_opt=1, by="default-auto")
    assert disposition.sample_score(conn, since) == (4, 2, 1)
    assert disposition.sample_score(conn, _t(minutes=5)) == (0, 0, 0)


def test_digest_shows_sample_line(conn):
    origin = new_issue(conn, "발견처")
    _registered(conn, origin, "가")
    _registered(conn, origin, "나")
    d0 = disposition.digest(conn, _t(minutes=-1), _t())
    assert "표본 대조" not in d0["body"]
    got = _sample(conn, 2)
    tracker.answer_decision(conn, got[0][1], answer="맞았다", answer_opt=1, by="user")
    d = disposition.digest(conn, _t(minutes=-1), _t())
    assert "표본 대조 사람 답 1/2 · 일치 1" in d["body"].splitlines()


def test_k_zero_does_nothing(conn):
    origin = new_issue(conn, "발견처")
    _registered(conn, origin, "가")
    _effect(conn, origin, "기록만 「나」", "기록만")
    tracker.setting_set(conn, "dispose.sample_k", "0")
    assert defaults.get(conn, "dispose.sample_k") == 0
    ok, line = disposition.run_sample(conn, _t(), rng=random.Random(1), agents={})
    assert ok and "0건" in line
    assert _sample_rows(conn) == []
    assert not conn.execute("SELECT 1 FROM issue WHERE ','||tags||',' LIKE ?",
                            (f"%,{disposition.AUDIT_TAG},%",)).fetchone()


def test_run_sample_uses_setting_and_bundles_one_push(conn):
    origin = new_issue(conn, "발견처")
    for i in range(4):
        _registered(conn, origin, f"일 {i}")
    calls = []

    def emit(kind, title, **kw):
        calls.append((kind, title, kw))
        return True, ""
    ok, line = disposition.run_sample(conn, _t(), rng=random.Random(1), agents={}, emit=emit)
    assert ok and "3건" in line, line
    rows = _sample_rows(conn)
    assert len(rows) == 3
    assert len(calls) == 1 and calls[0][0] == "decision"
    assert all(r["notified_at"] for r in _sample_rows(conn))
    # 묶음 알림은 덮은 결정 번호를 판정 근거로 싣는다(이슈 #2355 — 해소된 알림 거두기가 읽는다)
    assert calls[0][2]["refs"] == {"decisions": [r["id"] for r in rows]}


def test_sample_spec_and_catalog(conn):
    assert defaults.get(conn, "dispose.sample_k") == 3
    spec = defaults.spec("dispose.sample_k")
    assert spec.group == "dispose" and spec.kind == "int"
    assert [v for v, _ in spec.options] == [0, 2, 3, 5]
    job = batch.CATALOG["dispose-sample"]
    assert job == {"name": "위임 처분 표본 대조", "action": "command", "run": "dispose_sample",
                   "where": "console", "seed": [("0", "10:10")]}
    assert batch.RUNNERS["dispose_sample"] is disposition.run_sample_batch
    assert re.fullmatch(r"\S+", disposition.AUDIT_TAG)
