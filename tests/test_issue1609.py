"""이슈 #1609 — 「등록」으로 답한 판 밖 등록 물음이 등록 없이 닫히지 않게.

#1473 그물은 **답 없는** 등록 물음만 닫기에서 막았다. #1595·#1597 은 답(「1) 후속 이슈로 등록」)이 닫기
3~11분 전에 왔는데 세션이 결정을 다시 읽지 않고 닫았고, 게이트는 「답했음」만 봐서 지나갔다(갈래 ①).
그래서 닫기 게이트가 「등록」 답마다 그 결정 주소(`<이슈>.<번호>`)를 적은 `[판 밖 등록 처리]` 줄을 찾는다.

축: ① 「등록」 답 판별 자 ② 닫기 거절과 처리 줄 뒤 통과 ③ 변이 방향(기록만·등록 안 함·다른 결정·처리 줄의
주소 어긋남) ④ 발사 지시문이 처리 줄을 말한다.
"""
import json

import pytest

import issues
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def _report(conn, iid):
    conn.execute("INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)",
                 (iid, "결과 리포트", 1, "2026-11-10T00:00:00"))
    conn.commit()


REG = ("[결정 필요] [판 밖 등록] 배치 관리 다섯 절에 data-menu 가 없다 — 상자를 넣다 봤다 — "
       "1) 후속 이슈로 등록 — 메뉴 태깅 판이 뜬다 2) 기록만 남긴다 — 증거 폴더에만 남는다 · 기본값(답 없으면): 1 · 묻히면 안 된다")
PLAIN = "[결정 필요] 세트 신원 — 판 밖이 아니다 — 1) A — a 가 된다 2) B — b 가 된다 · 기본값(답 없으면): 1 · a 가 낫다"


def _ask(conn, iid, text=REG):
    issues.handle_log(iid, _form(text=text, back=""))
    return conn.execute("SELECT * FROM issue_decision WHERE issue_id=? ORDER BY seq DESC LIMIT 1",
                        (iid,)).fetchone()


def _answer(conn, d, opt, by="user"):
    opts = json.loads(d["options"])
    tracker.answer_decision(conn, d["id"], answer=f"{opt}) {opts[opt - 1]}", answer_opt=opt, by=by)


def _issue(conn):
    iid = tracker.create(conn, "상자 판", size="M")
    _report(conn, iid)
    return iid


# ── ① 판별 자 ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("ans", ["1) 후속 이슈로 등록 — 개정 판이 뜬다", "1) 등록만", "1) 둘 다 이슈로 등록",
                                 "798.2 = 등록.", "1) 영역별 묶음 4건으로 등록"])
def test_register_answer_is_caught(ans):
    assert tracker.is_register_answer(ans)


@pytest.mark.parametrize("ans", ["2) 기록만 남긴다 — 이슈가 닫히면 묻힌다", "2) 등록하지 않는다", "3) 등록 안 함",
                                 "2) 등록하지 않고 결과 리포트에만 적는다", "1) 마무리 판 #1598 로그에 넘긴다",
                                 "2) 등록 안 한다", "각각 등록/보류", "",
                                 "승인하되 머지 등록 전 /code-review low 한 번",
                                 # 보기 뒤 설명(— 뒤)의 「등록」은 답이 아니다
                                 "2) 기록만 남긴다 — 후속 이슈로 등록되지 않는다"])
def test_non_register_answer_is_skipped(ans):
    assert not tracker.is_register_answer(ans)


# ── ② 닫기 게이트 ──────────────────────────────────────────────────────

def test_close_refused_when_register_answer_has_no_followup(conn):
    """#1595 재현 — 답은 「등록」, 후속도 처리 줄도 없이 닫는다."""
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, 1)
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409, text
    assert f"{iid}.{d['seq']}" in text and "[판 밖 등록 처리]" in text
    assert "issue-new" in text and "issue-log" in text
    assert tracker.get(conn, iid)["state"] != "done"


def test_close_passes_after_registered_line(conn):
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, 1)
    kid = tracker.create(conn, "배치 관리 절 data-menu", size="S")
    issues.handle_log(iid, _form(text=f"[판 밖 등록 처리] {iid}.{d['seq']} → #{kid}", back=""))
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 200, text
    assert tracker.get(conn, iid)["state"] == "done"


def test_close_passes_after_not_registering_line(conn):
    """답을 받은 뒤 등록하지 않기로 했으면 사유 줄로 지난다 — 묻히지 않고 이유가 남는다."""
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, 1)
    issues.handle_log(iid, _form(text=f"[판 밖 등록 처리] {iid}.{d['seq']} → 안 함: #1603 이 같은 관찰을 덮는다",
                                 back=""))
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 200


def test_line_for_another_decision_does_not_count(conn):
    """주소가 다른(또는 앞자리만 같은) 처리 줄은 이 결정의 처리가 아니다."""
    iid = _issue(conn)
    d1 = _ask(conn, iid)
    d2 = _ask(conn, iid, REG.replace("data-menu", "data-menu 2"))
    _answer(conn, d1, 1)
    _answer(conn, d2, 1)
    issues.handle_log(iid, _form(text=f"[판 밖 등록 처리] {iid}.{d1['seq']}0 → #9", back=""))
    issues.handle_log(iid, _form(text=f"[판 밖 등록 처리] {iid}.{d1['seq']} → #9", back=""))
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and f"{iid}.{d2['seq']}" in text and f"{iid}.{d1['seq']} " not in text


def test_bare_number_answer_reads_the_option(conn):
    """「1.」 같은 맨 숫자 답은 보기 번호로 읽는다 — 결정 표 실측 9건이 이 꼴이었다."""
    iid = _issue(conn)
    d = _ask(conn, iid)
    tracker.answer_decision(conn, d["id"], answer="1.", answer_opt=1, by="user")
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 409


def test_default_answer_register_also_gated(conn):
    """기한 뒤 자동 확정으로 「등록」이 된 답도 같은 몫이다 — 누가 답했든 등록할 일은 남는다."""
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, 1, by="default-auto")
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 409


# ── ③ 변이 방향 — 종전대로 닫힌다 ──────────────────────────────────────

def test_record_only_answer_closes(conn):
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, 2)
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 200


def test_plain_decision_answer_closes(conn):
    iid = _issue(conn)
    d = _ask(conn, iid, PLAIN)
    _answer(conn, d, 1)
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 200


def test_reclose_of_done_issue_is_idempotent(conn):
    """이미 닫힌 이슈의 재호출은 게이트를 타지 않는다(리포트 게이트와 같은 멱등 계약)."""
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, 2)
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 200
    tracker.answer_decision(conn, d["id"], answer="1) 후속 이슈로 등록", answer_opt=1, by="user")
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 200


# ── ④ 발사 지시문 ──────────────────────────────────────────────────────

def test_spawn_texts_name_the_registered_line():
    for text in (issues._SPAWN_RULE, issues._SPAWN_FORBID):
        assert "[판 밖 등록 처리]" in text
