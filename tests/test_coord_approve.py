"""#1963 판 3 Task 7 — 이슈 조정자의 호출자 갈래와 자가 승인 길(`coord-approve`).

계획 승인(사람이 1번으로 답한 가장 최근 「계획 승인」 결정) 뒤 이슈 조정자는 원장 밖에서 나온 새 조각 `안k` 를 묻지
않고 만든다 — S·M 만, 위험 표지가 없을 때만, 하루 상한 안에서만. 만든 조각은 두 표식(`hold:no-launch`·`위임대기`)이
박혀 위임 처분 요약 뒤 보류 풀림 전에는 뜨지 않는다. 같은 이슈 조정자는 조정 이슈의 판 밖 발견을 「등록만」·「기록만」
으로 처분할 수 있지만 「이어서」는 못 한다(조정자는 코드를 고치지 않는다 — #841)."""
import importlib.machinery
import importlib.util
import io
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import pytest

import coord
import disposition
import issues
import ledger
import repo_state
import tracker

COORD_BG = "cccccccc"
TAUGHT = ('[결정 필요] 계획 승인 — 셋으로 나눈다 — 1) 이대로 승인 — 원장대로 하위 이슈를 띄운다 (권장, 이유) '
          '2) 고쳐서(무엇을) — 선택지 밖 답에 적은 대로 원장을 고치고 다시 묻는다 · 기본값(답 없으면): 없음 — 기다린다')
F = {"draft": "안3", "title": "로그 화면 정렬", "body": "로그 화면의 줄 순서를 시각순으로 맞춘다", "size": "M",
     "deps": "", "why": "계획 원장 합격선 안 — 로그 화면 하위 이슈의 남은 몫"}
TABLE_HEAD = ("| 조각 | 합격선 요약 | 의존 | 파일 영역 | 모델 | 상태 |\n"
              "|---|---|---|---|---|---|\n")


def _ask_plan(conn, cid):
    tracker.add_log(conn, cid, TAUGHT)
    lid = conn.execute("SELECT MAX(id) FROM issue_log WHERE issue_id=?", (cid,)).fetchone()[0]
    issues.decision_from_log(conn, cid, lid, TAUGHT)
    return tracker.decisions(conn, cid)[-1]["id"]


@pytest.fixture
def coord_issue(conn):
    """조정 이슈 하나와 그 이슈 조정자 칸(bg `cccccccc`)."""
    cid = tracker.create(conn, "큰 일", size="L", tags=tracker.COORD_TAG)
    tracker.coord_slot_set(conn, "", COORD_BG, 1)
    return cid


@pytest.fixture
def coord_ready(conn, coord_issue):
    """사람이 계획 승인에 1번(이대로 승인)으로 답한 조정 이슈."""
    did = _ask_plan(conn, coord_issue)
    tracker.answer_decision(conn, did, answer="이대로 승인", answer_opt=1, by="user")
    return coord_issue


def _approve(conn, cid, fields=None, sid=COORD_BG, **kw):
    return disposition.approve(conn, cid, dict(F if fields is None else fields), sid, bin_="/wd/bin", **kw)


def _counts(conn):
    return (conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM issue_decision").fetchone()[0])


def _last_log_id(conn):
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM issue_log").fetchone()[0]


def _logs_after(conn, iid, lid):
    """`lid` 뒤에 `iid` 에 붙은 줄 — 쓴 순서대로(`tracker.logs` 는 최근 것이 먼저다)."""
    return [r for r in reversed(tracker.logs(conn, iid)) if r["id"] > lid]


def _new_of(text):
    return int(re.search(r"→ #(\d+)", text).group(1))


# ── 계획 승인 인식 ─────────────────────────────────────────────────────

def test_plan_approved_reads_the_taught_line(conn, coord_issue):
    tracker.add_log(conn, coord_issue, TAUGHT)
    lid = conn.execute("SELECT MAX(id) FROM issue_log WHERE issue_id=?", (coord_issue,)).fetchone()[0]
    issues.decision_from_log(conn, coord_issue, lid, TAUGHT)
    assert not disposition.plan_approved(conn, coord_issue)
    did = tracker.decisions(conn, coord_issue)[-1]["id"]
    tracker.answer_decision(conn, did, answer="이대로 승인", answer_opt=1, by="user")
    assert disposition.plan_approved(conn, coord_issue)


def test_reasked_plan_is_not_approved(conn, coord_ready):
    """최근 「계획 승인」이 미응답(다시 묻는 중)이면 앞의 승인은 안 센다."""
    assert disposition.plan_approved(conn, coord_ready)
    _ask_plan(conn, coord_ready)
    assert not disposition.plan_approved(conn, coord_ready)


def test_default_auto_answer_is_not_approval(conn, coord_issue):
    did = _ask_plan(conn, coord_issue)
    tracker.answer_decision(conn, did, answer="이대로 승인", answer_opt=1, by="default-auto")
    assert not disposition.plan_approved(conn, coord_issue)


def test_option_two_and_other_issue_are_not_approval(conn, coord_issue):
    did = _ask_plan(conn, coord_issue)
    tracker.answer_decision(conn, did, answer="고쳐서 — 하위 이슈 둘을 합친다", answer_opt=2, by="user")
    assert not disposition.plan_approved(conn, coord_issue)
    other = tracker.create(conn, "다른 조정", size="L", tags=tracker.COORD_TAG)
    did = _ask_plan(conn, other)
    tracker.answer_decision(conn, did, answer="이대로 승인", answer_opt=1, by="user")
    assert disposition.plan_approved(conn, other) and not disposition.plan_approved(conn, coord_issue)


def test_session_relayed_user_answer_counts(conn, coord_issue):
    did = _ask_plan(conn, coord_issue)
    tracker.answer_decision(conn, did, answer="이대로 승인", answer_opt=1, by="user-via-session")
    assert disposition.plan_approved(conn, coord_issue)


# ── 자가 승인 효과 ─────────────────────────────────────────────────────

def test_approve_creates_held_fragment_and_self_decision(conn, coord_ready):
    cid = coord_ready
    code, text = _approve(conn, cid)
    assert code == 200, text
    new = _new_of(text)
    row = tracker.get(conn, new)
    assert row["parent_id"] == cid and coord.parent_coord(conn, new) == cid
    assert {tracker.NO_LAUNCH_TAG, disposition.HOLD_TAG} <= set(row["tags"].split(","))
    assert (row["size"], row["body"], row["title"], row["src_kind"]) == ("M", F["body"], F["title"], "dispose")
    mine = [d for d in tracker.decisions(conn, cid) if d["answered_by"] == "session-decided"]
    assert mine[-1]["title"] == "새 하위 이슈 안3 승인"
    assert mine[-1]["answer"] == f"이대로 — {repo_state.josa(f'#{new}', '을', '를')} 만들고 보류 풀림 뒤 띄운다" and mine[-1]["answer_opt"] == 1
    assert tracker.decision_options(mine[-1])[1:3] == ["고쳐서(무엇을)", "버린다"]
    assert mine[-1]["body"] == F["why"]
    line = [r for r in tracker.logs(conn, cid) if r["text"].startswith(disposition.HEAD)]
    assert [(r["text"], r["src_kind"], r["src_session"]) for r in line] == [
        (f"[위임 처분] 자가 승인 안3 → #{new} 「{F['title']}」", "dispose", COORD_BG)]
    assert disposition.count_today(conn, cid) == 1
    assert f"원장의 안3 를 #{new}·「대기」로" in text and f"/wd/bin/issue-scope {new}" in text
    assert "보류 풀림" in text and f"/wd/bin/coord-launch {new}" in text
    assert tracker.src_kind_now() == ""                          # 출처 dispose 를 걷었다
    assert disposition.plan_approved(conn, cid)                  # 자체 결정은 계획 승인이 아니다


def test_approve_inherits_the_coord_repo_tag(conn, coord_ready):
    """자가 승인 조각은 조정 이슈의 `repo:` 태그를 잇는다 — 없으면 아무 저장소 태그도 달지 않는다(이슈 #2005)."""
    cid = coord_ready
    code, text = _approve(conn, cid)
    assert code == 200, text
    assert not [t for t in tracker.get(conn, _new_of(text))["tags"].split(",") if t.startswith("repo:")]
    conn.execute("UPDATE issue SET tags=? WHERE id=?", (f"{tracker.COORD_TAG},repo:claude", cid))
    conn.commit()
    code, text = _approve(conn, cid, {**F, "draft": "안4", "title": "다른 하위 이슈"})
    assert code == 200, text
    assert "repo:claude" in tracker.get(conn, _new_of(text))["tags"].split(",")


def test_approve_does_not_touch_the_ledger(conn, coord_ready):
    body = issues._apply_marked("", ledger.BEGIN, ledger.END, ledger.HEAD,
                                TABLE_HEAD + "| 안3 | 로그 | — | claude-home:a | opus·high | 계획 |")
    tracker.update(conn, coord_ready, body=body)
    code, text = _approve(conn, coord_ready)
    assert code == 200, text
    assert tracker.get(conn, coord_ready)["body"] == body


def test_approve_adds_deps_and_inherits_requirement(conn, coord_ready):
    req = tracker.create(conn, "요건", size="S", is_req=1)
    conn.execute("UPDATE issue SET req_id=? WHERE id=?", (req, coord_ready))
    conn.commit()
    d1 = tracker.create(conn, "앞 하위 이슈 1", size="S", parent_id=coord_ready)
    d2 = tracker.create(conn, "앞 하위 이슈 2", size="S", parent_id=coord_ready)
    code, text = _approve(conn, coord_ready, {**F, "size": "S", "deps": f"{d1}, {d2}"})
    assert code == 200, text
    new = _new_of(text)
    assert sorted(d["id"] for d in tracker.deps_of(conn, new)) == [d1, d2]
    assert tracker.get(conn, new)["req_id"] == req


@pytest.mark.parametrize("case,key", [
    ("not_slot", "신원"), ("human", "신원"), ("no_slot", "신원"), ("no_plan", "계획 승인"),
    ("reasked", "계획 승인"), ("size_l", "크기"), ("risk", "위험"), ("risk_body", "위험"), ("risk_why", "위험"),
    ("risk_tag", "위험"), ("cap", "상한"), ("cap_all", "상한"), ("switch_off", "꺼짐"),
    ("not_coord", "발견처"), ("closed", "발견처")])
def test_approve_refusals(conn, coord_ready, case, key):
    cid, f, sid = coord_ready, dict(F), COORD_BG
    if case == "not_slot":
        sid = "bbbbbbbb"
    elif case == "human":
        sid = ""
    elif case == "no_slot":
        conn.execute("DELETE FROM coord_slot")
        conn.commit()
    elif case == "no_plan":
        cid = tracker.create(conn, "새 조정", size="L", tags=tracker.COORD_TAG)
    elif case == "reasked":
        _ask_plan(conn, cid)
    elif case == "size_l":
        f["size"] = "L"
    elif case == "risk":
        f["title"] = "배포 스크립트 정리"
    elif case == "risk_body":
        f["body"] = "운영 DB 를 본다"
    elif case == "risk_why":
        f["why"] = "고객 요청"
    elif case == "risk_tag":                     # 설계 6.2 검사 5 — 조정 이슈의 태그도 본다(판 1 리뷰 Minor)
        conn.execute("UPDATE issue SET tags=? WHERE id=?", (f"{tracker.COORD_TAG},Delivery", cid))
        conn.commit()
    elif case == "cap":
        for _ in range(4):
            tracker.add_log(conn, cid, f"{disposition.HEAD} 기록만 「x」", src=("dispose", "기록만", ""))
    elif case == "cap_all":
        tracker.setting_set(conn, "dispose.daily_cap", "5")
        other = tracker.create(conn, "다른 발견처", size="S")
        for _ in range(5):
            tracker.add_log(conn, other, f"{disposition.HEAD} 기록만 「x」", src=("dispose", "기록만", ""))
    elif case == "switch_off":
        tracker.setting_set(conn, "dispose.on", "0")
    elif case == "not_coord":
        cid = tracker.create(conn, "보통 이슈", size="S")
    elif case == "closed":
        conn.execute("UPDATE issue SET state='done' WHERE id=?", (cid,))
        conn.commit()
    before = _counts(conn)
    lid = _last_log_id(conn)
    code, text = _approve(conn, cid, f, sid)
    assert code == 409 and text.startswith(f"거절({key}): "), text
    assert _counts(conn) == before                                   # 아무것도 안 만들었다
    added = _logs_after(conn, cid, lid)
    reason = text[len(f"거절({key}): "):].removesuffix(" — 결정으로 물어라")
    assert [r["text"] for r in added] == [f"[위임 거절] 자가 승인 「{f['title']}」 — {key}: {reason}"]
    assert added[0]["src_kind"] != "dispose"
    assert disposition.count_today(conn, cid) == (4 if case == "cap" else 0)


def test_risk_word_refusal_names_the_fragment_text(conn, coord_ready):
    """자가 승인의 위험 낱말은 조각 글(제목·본문·근거)에서 찾는다 — 「발견 글」이라 하지 않는다(최종 리뷰 M4)."""
    code, text = _approve(conn, coord_ready, {**F, "title": "배포 스크립트 정리"})
    assert code == 409 and text.startswith("거절(위험): 하위 이슈 글에 위험 낱말 「배포」"), text
    key, why = disposition.check(conn, "등록만", coord_ready, {"title": "배포 스크립트 정리", "why": "w", "size": "S"},
                                 COORD_BG, agents={})
    assert key == "위험" and why == "발견 글에 위험 낱말 「배포」이 있다", why   # 판 2 위임 처분 글은 그대로


def test_refusal_order_identity_before_origin(conn, coord_ready):
    """검사 순서 — 신원이 발견처보다 앞이다(조정자가 아니면 조정 이슈인지도 따지지 않는다)."""
    plain = tracker.create(conn, "보통 이슈", size="S")
    code, text = _approve(conn, plain, sid="")
    assert code == 409 and text.startswith("거절(신원)"), text


@pytest.mark.parametrize("fields", [
    {**F, "draft": "3"}, {**F, "draft": "안0"}, {**F, "draft": "#3"}, {**F, "title": " "}, {**F, "why": ""},
    {**F, "size": "X"}, {**F, "size": ""}, {**F, "deps": "abc"}, {**F, "deps": "999999"}])
def test_bad_input_is_400_and_writes_nothing(conn, coord_ready, fields):
    before = _counts(conn)
    lid = _last_log_id(conn)
    code, text = _approve(conn, coord_ready, fields)
    assert code == 400, text
    assert _counts(conn) == before and _last_log_id(conn) == lid


def test_closed_dep_is_400(conn, coord_ready):
    d = tracker.create(conn, "닫힌 하위 이슈", size="S", parent_id=coord_ready)
    tracker.update(conn, d, state="done")
    code, text = _approve(conn, coord_ready, {**F, "deps": str(d)})
    assert code == 400 and f"#{d}" in text, text


def test_middle_failure_is_500_and_keeps_the_hold(conn, coord_ready, monkeypatch):
    import decisions

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(decisions, "record_self_decision", boom)
    code, text = _approve(conn, coord_ready)
    assert code == 500 and "일부만 됐다" in text and "다시 부르지 마라" in text
    new = int(re.search(r"#(\d+)", text).group(1))
    assert {tracker.NO_LAUNCH_TAG, disposition.HOLD_TAG} <= set(tracker.get(conn, new)["tags"].split(","))
    assert tracker.src_kind_now() == ""


# ── 같은 일 — 같은 안k 를 두 번 승인하지 않는다(최종 리뷰 I1) ─────────────

def _refused_same(conn, cid, fields, first):
    """두 번째 승인이 「같은 일」로 거절되고 첫 번호를 대며, 거절 줄 하나 말고는 아무것도 안 바뀌었나."""
    before = _counts(conn)
    lid = _last_log_id(conn)
    n_today = disposition.count_today(conn, cid)
    code, text = _approve(conn, cid, fields)
    assert code == 409 and text.startswith("거절(같은 일): "), text
    assert f"#{first}" in text and "결정으로 물어라" not in text, text
    assert _counts(conn) == before                                   # 새 조각도 결정도 없다
    added = _logs_after(conn, cid, lid)
    assert [r["text"] for r in added] == [
        f"[위임 거절] 자가 승인 「{fields['title']}」 — 같은 일: {text[len('거절(같은 일): '):]}"]
    assert _last_log_id(conn) == added[0]["id"]                      # 다른 이슈에도 줄이 없다
    assert disposition.count_today(conn, cid) == n_today
    return text


def _ledger_has(conn, cid, *iids):
    """원장에 `#번호` 「대기」 행을 쓴다 — 조정자가 응답대로 원장을 고친 상태."""
    rows = "\n".join(f"| #{n} | 하위 이슈 {n} | — | claude-home:a | opus·high | 대기 |" for n in iids)
    tracker.update(conn, cid, body=issues._apply_marked("", ledger.BEGIN, ledger.END, ledger.HEAD, TABLE_HEAD + rows))


def test_second_approval_of_same_draft_is_refused(conn, coord_ready):
    """응답을 잃었다 — 원장에 아직 #M 이 없다. 같은 안k·같은 제목 다시 부르기는 「같은 일」, 원장에 쓰라고 한다."""
    code, text = _approve(conn, coord_ready)
    assert code == 200, text
    first = _new_of(text)
    why = _refused_same(conn, coord_ready, dict(F), first)
    assert f"원장의 안3 를 #{first} 로 써라" in why, why


def test_same_draft_other_title_not_in_ledger_is_refused_by_the_effect_line(conn, coord_ready):
    """응답을 잃은 뒤(원장에 #M 이 아직 없다) 제목을 고쳐 다시 불러도 같은 안k 의 효과 줄이 막는다."""
    code, text = _approve(conn, coord_ready)
    assert code == 200, text
    first = _new_of(text)
    why = _refused_same(conn, coord_ready, {**F, "title": "로그 화면 정렬 다시"}, first)
    assert f"원장의 안3 를 #{first} 로 써라" in why, why


def test_reused_draft_label_after_ledger_written_is_allowed(conn, coord_ready):
    """안k 이름 재사용 — 첫 조각 #M 을 원장에 쓴 뒤(안3 은 원장에서 사라졌다) 다른 일에 안3 을 다시 쓰면 200 이다
    (라이브 조정 이슈 #862 가 몇 분 안에 안2 를 다시 썼다)."""
    code, text = _approve(conn, coord_ready)
    assert code == 200, text
    first = _new_of(text)
    _ledger_has(conn, coord_ready, first)
    code, text = _approve(conn, coord_ready, {**F, "title": "다른 일 B"})
    assert code == 200, text
    assert _new_of(text) != first


def test_same_title_other_draft_not_in_ledger_is_refused_by_the_open_child(conn, coord_ready):
    code, text = _approve(conn, coord_ready)
    assert code == 200, text
    first = _new_of(text)
    why = _refused_same(conn, coord_ready, {**F, "draft": "안4"}, first)
    assert f"원장의 안4 를 #{first} 로 써라" in why, why


def test_same_title_already_in_ledger_says_drop_the_duplicate(conn, coord_ready):
    """같은 제목의 열린 조각이 이미 원장 행이면 「안k 를 #N 로 써라」(원장 행 중복)가 아니라 겹친 안k 를 지우라고 한다."""
    code, text = _approve(conn, coord_ready)
    assert code == 200, text
    first = _new_of(text)
    _ledger_has(conn, coord_ready, first)
    for draft in ("안3", "안4"):
        why = _refused_same(conn, coord_ready, {**F, "draft": draft}, first)
        assert f"이미 원장의 #{first}" in why and f"원장에서 겹치는 {draft} 를 지워라" in why, why
        assert "로 써라" not in why, why


def test_same_work_comes_before_the_cap(conn, coord_ready):
    """「같은 일」은 상한보다 앞이다 — 마지막 상한 자리를 쓴 첫 승인의 응답을 잃고 다시 부르면 「상한」이 아니라 「같은 일」
    이다. 대조로 다른 일은 「상한」이다."""
    for _ in range(3):
        tracker.add_log(conn, coord_ready, f"{disposition.HEAD} 기록만 「x」", src=("dispose", "기록만", ""))
    code, text = _approve(conn, coord_ready)
    assert code == 200, text
    first = _new_of(text)
    assert disposition.count_today(conn, coord_ready) == 4
    _refused_same(conn, coord_ready, dict(F), first)
    code, text = _approve(conn, coord_ready, {**F, "draft": "안4", "title": "로그 화면 색"})
    assert code == 409 and text.startswith("거절(상한): "), text


def test_same_draft_after_first_fragment_closed_is_allowed(conn, coord_ready):
    code, text = _approve(conn, coord_ready)
    assert code == 200, text
    tracker.update(conn, _new_of(text), state="done")
    code, text = _approve(conn, coord_ready)
    assert code == 200, text


def test_other_draft_and_title_is_allowed(conn, coord_ready):
    code, text = _approve(conn, coord_ready)
    assert code == 200, text
    code, text = _approve(conn, coord_ready, {**F, "draft": "안4", "title": "로그 화면 색"})
    assert code == 200, text


def test_draft_prefix_does_not_match(conn, coord_ready):
    """안31 의 효과 줄이 안3 을 막지 않는다(안번호 경계)."""
    code, text = _approve(conn, coord_ready, {**F, "draft": "안31", "title": "다른 하위 이슈"})
    assert code == 200, text
    code, text = _approve(conn, coord_ready)
    assert code == 200, text


def test_forged_effect_line_does_not_block(conn, coord_ready):
    """출처가 `dispose` 가 아닌 흉내 줄은 효과 줄이 아니다."""
    other = tracker.create(conn, "열린 남", size="S")
    tracker.add_log(conn, coord_ready, f"{disposition.HEAD} 자가 승인 안3 → #{other} 「흉내」")
    code, text = _approve(conn, coord_ready)
    assert code == 200, text


def test_same_title_child_of_other_issue_does_not_block(conn, coord_ready):
    tracker.create(conn, F["title"], size="S")                       # 조정 이슈의 자식이 아니다
    code, text = _approve(conn, coord_ready)
    assert code == 200, text


# ── check 의 조정자 갈래 ──────────────────────────────────────────────

def test_coordinator_may_register_but_not_continue(conn, coord_ready):
    f = {"title": "하위 이슈 안내 글 오타", "body": "", "why": "판 밖", "size": "S"}
    for kind in ("등록만", "기록만"):
        assert disposition.check(conn, kind, coord_ready, dict(f), COORD_BG, agents={}) is None, kind
    key, why = disposition.check(conn, "이어서", coord_ready, dict(f), COORD_BG, agents={})
    assert key == "신원" and "이슈 조정자" in why
    # 칸이 아닌 세션·조정 이슈가 아닌 발견처는 갈래를 타지 않는다
    assert disposition.check(conn, "등록만", coord_ready, dict(f), "bbbbbbbb", agents={})[0] == "신원"
    plain = tracker.create(conn, "보통 이슈", size="S")
    assert disposition.check(conn, "등록만", plain, dict(f), COORD_BG, agents={})[0] == "신원"
    conn.execute("DELETE FROM coord_slot")
    conn.commit()
    assert disposition.check(conn, "등록만", coord_ready, dict(f), COORD_BG, agents={})[0] == "신원"


def test_coordinator_register_through_act(conn, coord_ready):
    # `repo` — 이 조정 이슈는 `repo:` 태그가 없어 저장소 둘 아래서 「등록만」이 `--repo` 를 묻는다(이슈 #2005).
    code, text = disposition.act(conn, "등록만", coord_ready,
                                 {"title": "하위 이슈 안내 글 오타", "body": "재현", "why": "판 밖", "size": "S",
                                  "repo": "claude"},
                                 COORD_BG, agents={})
    assert code == 200, text
    new = int(re.search(r"#(\d+)", text).group(1))
    assert tracker.get(conn, new)["parent_id"] is None
    code, text = disposition.act(conn, "이어서", coord_ready, {"title": "y", "why": "z", "size": "S"},
                                 COORD_BG, agents={})
    assert code == 409 and text.startswith("거절(신원)"), text


def test_empty_slot_bg_does_not_match_empty_sid(conn, coord_ready):
    conn.execute("UPDATE coord_slot SET bg_id='' WHERE id=1")
    conn.commit()
    assert disposition.check(conn, "기록만", coord_ready, {"title": "x", "why": "y"}, "", agents={})[0] == "신원"
    assert _approve(conn, coord_ready, sid="")[1].startswith("거절(신원)")


# ── 자가 승인 조각의 띄움 막기 ────────────────────────────────────────

def test_coord_launch_of_held_fragment_is_refused(conn, coord_ready, _isolate_dispatch_run_claude):
    """원장 「대기」 행과 합격선을 박은 조각이라 `launch_gate` 1~4단계는 지나간다 — 그래도 표식 때문에 409 다.

    거절하는 자리는 `launch_gate` 의 위임대기 단계다(Task 8 — `_auto_launch` 의 `hold:no-launch` 갈래보다 앞선다).
    대조로 두 표식을 떼면 같은 조각이 뜬다(거절의 원인이 표식 하나였다)."""
    code, text = _approve(conn, coord_ready)
    assert code == 200, text
    new = _new_of(text)
    tracker.update(conn, coord_ready, body=issues._apply_marked(
        "", ledger.BEGIN, ledger.END, ledger.HEAD,
        TABLE_HEAD + f"| #{new} | 로그 화면 | — | claude-home:a | opus·high | 대기 |"))
    tracker.update(conn, new, body=issues.apply_scope(tracker.get(conn, new)["body"], "로그 화면 정렬"))
    code, obj = issues.handle_coord_launch_api(new, COORD_BG)
    assert code == 409 and not obj["ok"], obj
    assert obj["msg"] == f"조정 하위 이슈 #{new} 은 위임 처분 요약 뒤에 풀린다 — 보류 풀림 사건이 오면 띄운다", obj
    assert _isolate_dispatch_run_claude == []
    tracker.claim_issue_tag(conn, new, disposition.HOLD_TAG)
    tracker.claim_issue_tag(conn, new, tracker.NO_LAUNCH_TAG)
    code, obj = issues.handle_coord_launch_api(new, COORD_BG)
    assert code == 200 and obj["ok"], obj
    assert len(_isolate_dispatch_run_claude) == 1


# ── 서버 길 ────────────────────────────────────────────────────────────

def test_handle_approve_api_reads_form(conn, coord_ready):
    form = {k: [v] for k, v in F.items()}
    code, text = disposition.handle_approve_api(coord_ready, form, COORD_BG)
    assert code == 200, text
    assert tracker.get(conn, _new_of(text))["parent_id"] == coord_ready


def test_handle_approve_api_human_is_refused(conn, coord_ready):
    code, text = disposition.handle_approve_api(coord_ready, {k: [v] for k, v in F.items()}, "")
    assert code == 409 and text.startswith("거절(신원)"), text


def test_route_is_registered():
    import console
    assert console.parse_issue_path("/issues/7/approve") == (7, "approve")
    assert console.is_approve_call("/issues/7/approve") and not console.is_approve_call("/issues/7/dispose")
    r = console.POST_ROUTES.resolve("POST", "/issues/7/approve")
    assert r is not None and r.handler == "_post_approve"
    assert (r.auth, r.body, r.resp) == ("header", "raw", "plain")


def test_route_runs_through_the_live_console(conn, coord_ready, monkeypatch):
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    body = urllib.parse.urlencode(F).encode("utf-8")
    head = {"X-Watchdog-Token": "tok", "X-Watchdog-Src": "cli:coord-approve",
            "X-Watchdog-Session": COORD_BG, "Content-Type": "application/x-www-form-urlencoded"}
    with LiveConsole() as c:
        status, headers, text = c.request("POST", f"/issues/{coord_ready}/approve", head, body)
        status_bad, _h, _t = c.request("POST", f"/issues/{coord_ready}/approve", {**head, "X-Watchdog-Token": "x"},
                                       body)
        status_get, _h, _t = c.request("GET", f"/issues/{coord_ready}/approve", {"X-Watchdog-Token": "tok"}, b"")
    assert status == 200 and headers["content-type"].startswith("text/plain"), text
    assert status_bad == 403 and status_get == 404
    line = [r for r in tracker.logs(conn, coord_ready) if r["text"].startswith(disposition.HEAD)]
    assert [(r["src_kind"], r["src_session"]) for r in line] == [("dispose", COORD_BG)]


# ── bin/coord-approve (가짜 관제소, `tests/test_issue_dispose_cli.py` 꼴) ──

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(HERE, "bin", "coord-approve")


def _load_cli():
    loader = importlib.machinery.SourceFileLoader("coord_approve_cli", CLI)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@pytest.fixture
def cli():
    return _load_cli()


def _fake_resp(text):
    class _R:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return text.encode("utf-8")
    return _R()


def _fake_console(monkeypatch, answer):
    seen = []

    class _Opener:
        def open(self, req, timeout=None):
            seen.append(req)
            return answer(req)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: _Opener())
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None, **kw: _Opener().open(req, timeout))
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "cccccccc-5678")
    return seen


def _http_error(req, code, text):
    return urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(text.encode("utf-8")))


def test_cli_posts_form_with_source_headers(cli, monkeypatch, capsys, tmp_path):
    body = tmp_path / "b.md"
    body.write_text("로그 화면 정렬\n", encoding="utf-8")
    seen = _fake_console(monkeypatch, lambda req: _fake_resp("자가 승인 안3 → #20 「로그 화면 정렬」"))
    rc = cli.main(["coord-approve", "7", "안3", "로그 화면 정렬", "--size", "M", "--body-file", str(body),
                   "--why", "합격선 안", "--dep", "11,12"])
    assert rc == 0
    assert capsys.readouterr().out.strip() == "자가 승인 안3 → #20 「로그 화면 정렬」"
    req, = seen
    assert req.full_url == "http://ops.example/issues/7/approve" and req.get_method() == "POST"
    assert dict(urllib.parse.parse_qsl(req.data.decode(), keep_blank_values=True)) == {
        "draft": "안3", "title": "로그 화면 정렬", "body": "로그 화면 정렬\n", "size": "M", "deps": "11,12",
        "why": "합격선 안"}
    assert req.get_header("X-watchdog-src") == "cli:coord-approve"
    assert req.get_header("X-watchdog-session") == "cccccccc"


def test_cli_size_l_goes_to_the_server(cli, monkeypatch, capsys, tmp_path):
    """L 은 인자 실수가 아니라 정책 거절이다 — 서버가 「크기」로 거절해 거절 줄이 요약에 실린다."""
    body = tmp_path / "b.md"
    body.write_text("x\n", encoding="utf-8")
    why = "거절(크기): 자가 승인은 S·M 만이다(받은 값 L) — 결정으로 물어라"
    seen = _fake_console(monkeypatch, lambda req: (_ for _ in ()).throw(_http_error(req, 409, why)))
    rc = cli.main(["coord-approve", "7", "안3", "큰 하위 이슈", "--size", "L", "--body-file", str(body), "--why", "w"])
    assert rc == 3 and capsys.readouterr().out.strip() == why and len(seen) == 1


@pytest.mark.parametrize("code", [400, 500])
def test_cli_other_errors_exit_1(cli, monkeypatch, capsys, tmp_path, code):
    body = tmp_path / "b.md"
    body.write_text("x\n", encoding="utf-8")
    _fake_console(monkeypatch, lambda req: (_ for _ in ()).throw(_http_error(req, code, "일부만 됐다: #20 생성")))
    assert cli.main(["coord-approve", "7", "안3", "t", "--size", "S", "--body-file", str(body), "--why", "w"]) == 1
    err = capsys.readouterr().err
    assert str(code) in err and "일부만 됐다" in err


@pytest.mark.parametrize("exc", [urllib.error.URLError("connection refused"), TimeoutError("timed out")])
def test_cli_transport_failure_says_it_may_have_applied(cli, monkeypatch, capsys, tmp_path, exc):
    """응답을 잃으면 승인이 이미 됐을 수 있다 — 다시 부르기 전에 조정 이슈 로그의 효과 줄을 보라고 한다(최종 리뷰 I1)."""
    body = tmp_path / "b.md"
    body.write_text("x\n", encoding="utf-8")
    seen = _fake_console(monkeypatch, lambda req: (_ for _ in ()).throw(exc))
    rc = cli.main(["coord-approve", "7", "안3", "t", "--size", "S", "--body-file", str(body), "--why", "w"])
    captured = capsys.readouterr()
    assert rc == 1 and len(seen) == 1 and captured.out == ""
    err = captured.err
    assert "관제소에 닿지 못했" in err and "이미 됐을 수 있다" in err, err
    assert "#7" in err and "[위임 처분] 자가 승인 안3" in err and "다시 부르" in err, err


@pytest.mark.parametrize("argv", [
    ["7", "안3", "제목", "--size", "S", "--why", "w"],                                  # 본문 파일 없음
    ["7", "안3", "제목", "--body-file", "{body}", "--why", "w"],                        # 크기 없음
    ["7", "안3", "제목", "--size", "S", "--body-file", "{body}"],                       # 근거 없음
    ["7", "안3", "제목", "--size", "S", "--body-file", "/nonexistent/b.md", "--why", "w"],
    ["7", "3", "제목", "--size", "S", "--body-file", "{body}", "--why", "w"],          # 안k 꼴 아님
    ["x7", "안3", "제목", "--size", "S", "--body-file", "{body}", "--why", "w"],
    ["7", "안3", "--size", "S", "--body-file", "{body}", "--why", "w"],                # 제목 없음
    ["7", "안3", "제목", "--size", "X", "--body-file", "{body}", "--why", "w"],
    ["7", "안3", "제목", "--size", "S", "--body-file", "{body}", "--why", "w", "--dep", "a,b"],
    ["7", "안3", "제목", "--size", "S", "--body-file", "{body}", "--why", "w", "--bogus"],
    ["7", "안3", "제목", "--size", "S", "--body-file", "{body}", "--why"]])
def test_cli_bad_args_send_nothing_and_exit_1(cli, monkeypatch, tmp_path, argv):
    body = tmp_path / "b.md"
    body.write_text("x\n", encoding="utf-8")
    seen = _fake_console(monkeypatch, lambda req: pytest.fail("인자 실수인데 요청을 보냈다"))
    assert cli.main(["coord-approve", *[a.format(body=body) for a in argv]]) == 1
    assert seen == []


def test_cli_help_sends_nothing(cli, monkeypatch, capsys):
    seen = _fake_console(monkeypatch, lambda req: pytest.fail("help 인데 요청을 보냈다"))
    assert cli.main(["coord-approve", "7", "안3", "--help"]) == 0
    out = capsys.readouterr().out
    assert seen == [] and "종료 코드" in out and "계획 승인" in out


def test_cli_real_process_exit_code_3(tmp_path):
    """진짜 프로세스 — 409 면 종료 코드 3, 거절 글은 표준 출력이다."""
    import http.server
    import threading
    why = "거절(계획 승인): 조정 이슈 #7 에 사람이 승인한 계획이 없다 — 결정으로 물어라"
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):                       # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            seen.append((self.path, self.headers.get("X-Watchdog-Src"), self.rfile.read(n).decode()))
            data = why.encode("utf-8")
            self.send_response(409)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    body = tmp_path / "b.md"
    body.write_text("x\n", encoding="utf-8")
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = dict(os.environ, WATCHDOG_OPS=f"http://127.0.0.1:{srv.server_port}", WATCHDOG_TOKEN="tok",
               WATCHDOG_SITE="/nonexistent/site.toml", WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"))
    try:
        p = subprocess.run([sys.executable, CLI, "7", "안3", "t", "--size", "S", "--body-file", str(body),
                            "--why", "w"], env=env, capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()
        srv.server_close()
    assert p.returncode == 3, (p.stdout, p.stderr)
    assert p.stdout.strip() == why
    assert [(path, src) for path, src, _b in seen] == [("/issues/7/approve", "cli:coord-approve")]
