"""이슈 #1473 — 판 밖 등록 물음은 리포트 「당신이 할 일」이 아니라 관제소 결정으로, 답 없이 닫히기 전에 경고.

축은 넷이다: ① 등록 물음 판별 자(관제소 `tracker` 와 `diff-report` 가 같은 자) ② diff-report 가 `--next` 의
등록 물음을 거절 ③ 닫기 경로(CLI 409·폐기 응답·상태 폼·사이드바·드래그 되물음)가 등록 물음을 짚는다
④ 발사 지시문이 관제소 결정으로 물으라고 말한다. 각 게이트는 변이 방향(등록 물음이 아닌 결정은 종전대로)도 잰다.
"""
import importlib.util
import os

import pytest

import issues
import tracker

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _dr():
    spec = importlib.util.spec_from_file_location("diff_report_1473", os.path.join(WD, "diff-report", "diff_report.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def _report(conn, iid):
    conn.execute("INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)",
                 (iid, "결과 리포트", 1, "2026-11-05T00:00:00"))
    conn.commit()


REG = "[결정 필요] [판 밖 등록] 끊기 API 가 로그인 없이 불린다 — 1) 후속 이슈로 등록 2) 기록만 남긴다 · 기본값(답 없으면): 1"
PLAIN = "[결정 필요] 세트 신원 — 1) A 2) B · 기본값(답 없으면): 1"

# 회고 시안 B1 이 근거로 든 리포트 줄(답 없이 닫힌 등록 물음)과, 걸리면 안 되는 결정.
ASKS = ["[판 밖 결함] spec 10절 4건과 매달림 login() 응답 상한 없음 1건의 등록 여부를 정해 주세요(지금 등록 0건)",
        "[판 밖 발견] 매니저 SSE 끊김 INFO 로그가 관리자 JWT 를 찍는다 — 제품 수정 이슈로 등록할지 정해 주세요",
        "[판 밖 발견] 끊기 API 가 로그인 없이 불린다(infoUser/** permitAll) — 후속 등록 여부를 정해 주세요",
        REG,
        "[결정 필요] 판 밖 관찰 e 폰 시트 머리의 닫기 칸이 글자다 — 1) 이슈로 등록한다 2) 등록하지 않고 로그에 남긴다",
        "[결정 필요] 위 발견(세트 prefs 사내 IP)을 새 이슈로 등록할까 — 1) 등록만 2) 등록 안 함"]
NOT_ASKS = ["판 밖 발사 세션이 넘긴 후속도 곧바로 띄우나(머지 전 리뷰 I3)",
            "슬롯 2 를 띄워 화면을 보고 승인해 주세요", PLAIN,
            # 머지 전 리뷰가 실측한 오탐 — 머지 큐 「등록」, 이미 등록한 보고, 제품 어휘 「단말 등록」
            "머지 큐에 등록할지 정해 주세요", "머지 큐 등록 여부를 말해 주세요", "셋을 머지 큐에 등록할까",
            "판 밖 발견 #1501 로 등록·발사했다", "판 밖 티켓 3건 #698·#699·#700 은 등록만 했다",
            "단말 등록 여부를 슬롯 2 에서 확인한다"]


@pytest.mark.parametrize("text", ASKS)
def test_both_rulers_catch_register_asks(text):
    assert tracker.REGISTER_ASK_RE.search(text)
    assert _dr().REGISTER_ASK_RE.search(text)


@pytest.mark.parametrize("text", NOT_ASKS)
def test_both_rulers_skip_other_questions(text):
    assert not tracker.REGISTER_ASK_RE.search(text)
    assert not _dr().REGISTER_ASK_RE.search(text)


def test_rulers_are_the_same_pattern():
    """둘이 갈리면 리포트에서 막힌 물음이 결정으로 와도 닫기 경고가 못 알아본다."""
    assert tracker.REGISTER_ASK_RE.pattern == _dr().REGISTER_ASK_RE.pattern


# ── diff-report: --next 거절 ────────────────────────────────────────────

def test_next_with_register_ask_is_refused():
    dr = _dr()
    with pytest.raises(SystemExit) as e:
        dr.check_next_register_asks([("판 밖", ASKS[1])])
    assert "[판 밖 등록]" in str(e.value) and "issue-ask" in str(e.value) and "--register" in str(e.value)   # 이슈 #2373 — 칸별 등록으로 가르친다


def test_next_without_register_ask_passes():
    _dr().check_next_register_asks([("화면 확인", "슬롯 2 를 띄워 승인해 주세요")])


# ── 닫기 CLI ─────────────────────────────────────────────────────────────

def test_close_refusal_counts_register_asks(conn):
    iid = tracker.create(conn, "이슈", size="M")
    _report(conn, iid)
    issues.handle_log(iid, _form(text=REG, back=""))
    issues.handle_log(iid, _form(text=PLAIN, back=""))
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and "판 밖 등록 물음 1건" in text
    assert tracker.get(conn, iid)["state"] != "done"


def test_close_refusal_without_register_ask_is_unchanged(conn):
    iid = tracker.create(conn, "이슈", size="M")
    _report(conn, iid)
    issues.handle_log(iid, _form(text=PLAIN, back=""))
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and "판 밖 등록 물음" not in text


def test_drop_with_register_ask_warns_in_response(conn):
    iid = tracker.create(conn, "이슈", size="M")
    _report(conn, iid)
    issues.handle_log(iid, _form(text=REG, back=""))
    code, text = issues.handle_close_api(iid, "끝", drop_decisions="이미 아는 건", end="완료")
    assert code == 200 and tracker.get(conn, iid)["state"] == "done"
    assert "\nwarn: 판 밖 등록 물음 1건을 답 없이 폐기했다" in text


def test_drop_without_register_ask_has_no_warn(conn):
    iid = tracker.create(conn, "이슈", size="M")
    _report(conn, iid)
    issues.handle_log(iid, _form(text=PLAIN, back=""))
    code, text = issues.handle_close_api(iid, "끝", drop_decisions="무효", end="완료")
    assert code == 200 and "warn:" not in text


# ── 사람 닫기 경로 ───────────────────────────────────────────────────────

@pytest.mark.parametrize("action", ["state", "set"])
def test_human_done_warns_then_confirm_passes(conn, action):
    iid = tracker.create(conn, "이슈", size="M")
    issues.handle_log(iid, _form(text=REG, back=""))
    form = {"state": ["done"], "back": ["/issues"], "token": ["t"]}
    if action == "set":
        form["set"] = ["state"]
    handler = issues.handle_state if action == "state" else issues.handle_set
    code, body, loc = handler(iid, dict(form))
    assert code == 200 and loc == ""
    assert "판 밖 등록 물음 1건이 답 없이 남았다" in body and "그래도 완료" in body
    assert f'/issues/{iid}/{action}"' in body and 'name="confirm_register" value="1"' in body
    assert tracker.get(conn, iid)["state"] != "done"            # 경고는 아무것도 안 쓴다
    form["confirm_register"] = ["1"]
    code, _b, loc = handler(iid, form)
    assert loc and tracker.get(conn, iid)["state"] == "done"


@pytest.mark.parametrize("action", ["state", "set"])
def test_human_done_without_register_ask_is_unchanged(conn, action):
    """변이 방향 — 등록 물음이 아닌 결정은 사람의 완료를 세우지 않는다(#107 이래 게이트 밖)."""
    iid = tracker.create(conn, "이슈", size="M")
    issues.handle_log(iid, _form(text=PLAIN, back=""))
    form = {"state": ["done"], "back": ["/issues"]}
    if action == "set":
        form["set"] = ["state"]
    handler = issues.handle_state if action == "state" else issues.handle_set
    _c, _b, loc = handler(iid, form)
    assert loc and tracker.get(conn, iid)["state"] == "done"


def test_drag_confirm_names_register_asks(conn):
    iid = tracker.create(conn, "이슈", size="M")
    issues.handle_log(iid, _form(text=REG, back=""))
    code, msg = issues._bucket_gate(conn, iid, "done", False)
    assert code == 409 and msg.startswith("confirm:") and "판 밖 등록 물음 1건" in msg


# ── 발사 지시문 ──────────────────────────────────────────────────────────

def test_spawn_rule_asks_through_console_decision():
    for text in (issues._SPAWN_RULE, issues._SPAWN_FORBID):
        assert "[판 밖 등록]" in text and "종전" not in text
    assert "당신이 할 일" in issues._SPAWN_RULE


def test_resubmit_form_keeps_the_hidden_fields(conn):
    """「그래도 완료」는 같은 폼을 그대로 다시 보낸다 — 사이드바의 `set` 이름 칸과 back 이 빠지면 저장이 엇나간다."""
    iid = tracker.create(conn, "이슈", size="M")
    issues.handle_log(iid, _form(text=REG, back=""))
    _c, body, _l = issues.handle_set(iid, {"state": ["done"], "set": ["state"], "back": ["/issues?view=list"]})
    assert 'name="set" value="state"' in body and 'name="back" value="/issues?view=list"' in body
    assert 'name="token"' in body


def test_edit_form_done_warns_too(conn):
    """편집 폼의 완료도 사람 완료 경로다(머지 전 리뷰 I1) — 폼 주소는 `/issues/<id>` (끝 슬래시 없음)."""
    iid = tracker.create(conn, "이슈", size="M")
    issues.handle_log(iid, _form(text=REG, back=""))
    form = {"title": ["이슈"], "body": [""], "state": ["done"], "prio": ["normal"], "back": ["/issues"]}
    code, body, loc = issues.handle_update(iid, dict(form))
    assert loc == "" and "판 밖 등록 물음 1건" in body and f'/issues/{iid}" method="post"' in body
    assert tracker.get(conn, iid)["state"] != "done"
    form["confirm_register"] = ["1"]
    issues.handle_update(iid, form)
    assert tracker.get(conn, iid)["state"] == "done"


def test_followup_closing_parent_carries_register_asks(conn):
    """후속을 등록하며 부모를 닫으면 답 없는 등록 물음은 후속으로 간다 — 다른 결정은 종전대로 부모에 남는다."""
    iid = tracker.create(conn, "이슈", size="M")
    issues.handle_log(iid, _form(text=REG, back=""))
    issues.handle_log(iid, _form(text=PLAIN, back=""))
    issues.handle_followup(iid, {"title": ["후속 잔여"], "close_parent": ["1"]})
    kid = conn.execute("SELECT id FROM issue WHERE parent_id=?", (iid,)).fetchone()[0]
    assert tracker.get(conn, iid)["state"] == "done"
    assert [d["title"] for d in tracker.register_asks(tracker.unanswered_decisions(conn, kid))]
    left = tracker.unanswered_decisions(conn, iid)
    assert len(left) == 1 and not tracker.register_asks(left)


def test_decision_map_carries_body_for_verdict_confirm(conn):
    """판정 「안 함」 확인문은 본문으로 센다 — 제목만 보면 「[판 밖 발견] X」 제목의 등록 물음을 놓친다(리뷰 Minor)."""
    iid = tracker.create(conn, "이슈", size="M")
    issues.handle_log(iid, _form(text="[결정 필요] [판 밖 발견] 끊기 API 무인증 — 후속 등록 여부를 정해 주세요 1) 등록 2) 기록만", back=""))
    ds = tracker.open_decisions_map(conn, [iid])[iid]
    assert tracker.REGISTER_ASK_RE.search(ds[0]["body"])


def test_close_refusal_marks_carried_decisions(conn):
    """닫기 409 의 결정 줄은 다른 이슈에서 이월된 결정에 출처를 단다(이슈 #2006) — 이월 결정은 이 이슈 주제와
    무관할 수 있어, 그대로 `--drop-decisions` 로 닫으면 묻힌다(#294 에 딸려 온 #292 결정 실측)."""
    src = tracker.create(conn, "원 이슈", size="M")
    did = tracker.add_decision(conn, src, title="타워 DB 접근 경로", body=PLAIN)
    seq = conn.execute("SELECT seq FROM issue_decision WHERE id=?", (did,)).fetchone()[0]
    iid = tracker.create(conn, "이슈", size="M")
    _report(conn, iid)
    tracker.add_decision(conn, iid, title="타워 DB 접근 경로", body=PLAIN, carried_from=did)
    conn.commit()
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and f"(이월: #{src}.{seq})" in text
    assert "이월된 결정 1건" in text


def test_close_refusal_without_carried_decision_has_no_mark(conn):
    iid = tracker.create(conn, "이슈", size="M")
    _report(conn, iid)
    issues.handle_log(iid, _form(text=PLAIN, back=""))
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and "(이월:" not in text and "이월된 결정" not in text
