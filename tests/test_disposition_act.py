"""#1963 판 2 Task 2 — 위임 처분의 효과(`disposition.act`)와 서버 길(`handle_api`·`POST /issues/<N>/dispose`).

검사를 통과하면 출처 `dispose` 를 심고 효과를 낸 뒤 요청의 출처로 되돌린다. 「등록만」은 띄우지 않을 새 이슈와
자체 결정·처리 줄을 한 요청에서 쓰고, 「기록만」은 자체 결정과 줄만, 「이어서」는 자체 결정과 줄만 쓰고 처리 줄은
세션이 고친 뒤 직접 쓴다(그때까지 닫기 게이트가 막는다)."""
import re

import pytest

import decisions
import disposition
import repo_state
import tracker
from helpers import new_issue

F = {"title": "로그 줄 오타", "body": "재현: 로그 한 줄", "why": "판 밖", "size": "S"}


def _act(conn, ob, kind, fields=None, **kw):
    return disposition.act(conn, kind, ob.iid, dict(fields or F), ob.sid, agents=ob.agents,
                           bin_="/wd/bin", **kw)


def _counts(conn):
    return (conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM issue_decision").fetchone()[0])


def _mine(conn, iid):
    return [d for d in tracker.decisions(conn, iid) if d["answered_by"] == "session-decided"]


def test_register_creates_held_issue_and_handles_its_own_decision(conn, origin_bound):
    o = origin_bound.iid
    code, text = disposition.act(conn, "등록만", o, {"title": "x 오타", "body": "재현…", "why": "판 밖", "size": "S"},
                                 origin_bound.sid, agents=origin_bound.agents)
    assert code == 200, text
    new = int(re.search(r"#(\d+)", text).group(1))
    row = tracker.get(conn, new)
    assert {tracker.NO_LAUNCH_TAG, "위임대기"} <= set(row["tags"].split(","))
    assert row["parent_id"] is None and row["src_kind"] == "dispose"
    assert row["owner"] == "" and row["size"] == "S" and row["body"] == "재현…"
    assert tracker.unregistered_register_answers(conn, o) == []           # 처리 줄을 같은 요청에서 썼다
    mine = _mine(conn, o)
    assert mine[-1]["title"].startswith("[판 밖 등록]")
    assert mine[-1]["title"] == "[판 밖 등록] x 오타"
    assert mine[-1]["answer"] == f"등록만 — {repo_state.josa(f'#{new}', '을', '를')} 띄우지 않고 위임 처분 요약에 싣는다"
    seq = mine[-1]["seq"]
    assert f"결정 {o}.{seq}" in text and "hold:no-launch·위임대기" in text
    texts = [r["text"] for r in tracker.logs(conn, o)]
    assert f"[판 밖 등록 처리] {o}.{seq} → #{new} (위임 처분)" in texts
    assert f"[위임 처분] 등록만 #{new} 「x 오타」" in texts
    assert [r["text"] for r in tracker.logs(conn, new)][-1] == f"[위임 등록] #{o} 에서 위임 처분으로 등록 — 판 밖"
    assert "wait:merge" not in row["tags"].split(",")
    assert disposition.count_today(conn, o) == 1


def test_register_self_decision_options(conn, origin_bound):
    code, text = _act(conn, origin_bound, "등록만")
    assert code == 200, text
    d = _mine(conn, origin_bound.iid)[-1]
    opts = tracker.decision_options(d)
    assert opts[0].startswith("등록만 — #") and opts[1:3] == ["이 판에서 이어서 고친다", "기록만 남긴다"]
    assert d["answer_opt"] == 1 and d["body"] == "판 밖"


def test_continue_blocks_close_until_handling_line(conn, origin_bound):
    o = origin_bound.iid
    code, text = disposition.act(conn, "이어서", o, {"title": "y", "why": "같은 파일 한 줄", "size": "S"},
                                 origin_bound.sid, agents=origin_bound.agents)
    assert code == 200, text
    seq = int(re.search(rf"결정 {o}\.(\d+)", text).group(1))
    assert [r["seq"] for r in tracker.unregistered_register_answers(conn, o)] == [seq]
    tracker.add_log(conn, o, f"[판 밖 등록 처리] {o}.{seq} → 이 판: abc1234")
    assert tracker.unregistered_register_answers(conn, o) == []


def test_continue_lines_and_hint(conn, origin_bound):
    o = origin_bound.iid
    n_before = _counts(conn)[0]
    code, text = _act(conn, origin_bound, "이어서", {"title": "y", "why": "같은 파일 한 줄"})   # 크기 없으면 S
    assert code == 200, text
    seq = _mine(conn, o)[-1]["seq"]
    assert _counts(conn)[0] == n_before                                         # 이슈를 만들지 않는다
    assert _mine(conn, o)[-1]["answer"] == "이 판에서 이어서 고친다 — 같은 파일 한 줄"
    texts = [r["text"] for r in tracker.logs(conn, o)]
    assert f"[위임 처분] 이어서 「y」 — 결정 {o}.{seq}" in texts
    assert not any(t.startswith("[판 밖 등록 처리]") for t in texts)
    assert f'고친 뒤: /wd/bin/issue-log {o} "[판 밖 등록 처리] {o}.{seq} → 이 판: <커밋>"' in text


def test_record_only_does_not_block_close(conn, origin_bound):
    o = origin_bound.iid
    n_before = _counts(conn)[0]
    code, text = _act(conn, origin_bound, "기록만", {"title": "z 관찰", "why": "리포트에 남겼다"})
    assert code == 200, text
    assert _counts(conn)[0] == n_before
    assert tracker.unregistered_register_answers(conn, o) == []
    assert _mine(conn, o)[-1]["answer"] == "기록만 남긴다 — 리포트에 남겼다"
    assert "[위임 처분] 기록만 「z 관찰」" in [r["text"] for r in tracker.logs(conn, o)]
    seq = _mine(conn, o)[-1]["seq"]
    assert f"결정 {o}.{seq}" in text


def test_record_only_covered(conn, origin_bound):
    o = origin_bound.iid
    other = new_issue(conn, "이미 맡은 이슈")
    code, text = _act(conn, origin_bound, "기록만", {"title": "z", "why": "같은 일", "covered": str(other)})
    assert code == 200, text
    assert _mine(conn, o)[-1]["answer"] == f"기록만 남긴다 — 같은 일 · #{other} 이 맡음"
    assert f"[위임 처분] 기록만 「z」 → #{other} 이 맡음" in [r["text"] for r in tracker.logs(conn, o)]


@pytest.mark.parametrize("case", ["missing", "done", "garbage"])
def test_record_only_covered_must_be_open(conn, origin_bound, case):
    covered = {"missing": "999999", "garbage": "x1"}.get(case)
    if case == "done":
        n = new_issue(conn, "닫힌 이슈")
        conn.execute("UPDATE issue SET state='done' WHERE id=?", (n,))
        conn.commit()
        covered = str(n)
    before = _counts(conn)
    logs_before = len(tracker.logs(conn, origin_bound.iid))
    code, text = _act(conn, origin_bound, "기록만", {"title": "z", "why": "w", "covered": covered})
    assert code == 400, text
    assert _counts(conn) == before and len(tracker.logs(conn, origin_bound.iid)) == logs_before


def _asked_register(conn, o, answer_opt=1):
    did = tracker.add_decision(conn, o, title="[판 밖 등록] 물은 발견", body="",
                               options=["후속 이슈로 등록만 해 둔다", "기록만 남긴다"])
    assert tracker.answer_decision(conn, did, answer="후속 이슈로 등록만 해 둔다", answer_opt=answer_opt, by="user")
    return tracker.get_decision(conn, did)["seq"]


def test_for_address_handles_the_asked_decision(conn, origin_bound):
    o = origin_bound.iid
    seq = _asked_register(conn, o)
    assert [r["seq"] for r in tracker.unregistered_register_answers(conn, o)] == [seq]
    code, text = _act(conn, origin_bound, "등록만", {**F, "for": f"{o}.{seq}"})
    assert code == 200, text
    new = int(re.search(r"#(\d+)", text).group(1))
    assert tracker.unregistered_register_answers(conn, o) == []
    assert f"[판 밖 등록 처리] {o}.{seq} → #{new} (위임 처분)" in [r["text"] for r in tracker.logs(conn, o)]


def test_for_address_record_only(conn, origin_bound):
    o = origin_bound.iid
    seq = _asked_register(conn, o)
    code, text = _act(conn, origin_bound, "기록만", {"title": "물은 발견", "why": "이미 리포트에", "for": f"{o}.{seq}"})
    assert code == 200, text
    assert tracker.unregistered_register_answers(conn, o) == []
    assert f"[판 밖 등록 처리] {o}.{seq} → 안 함: 기록만 — 이미 리포트에" in [r["text"] for r in tracker.logs(conn, o)]


@pytest.mark.parametrize("kind,addr", [("이어서", "{o}.{seq}"), ("등록만", "{other}.1"), ("등록만", "{o}.99"),
                                       ("기록만", "nope")])
def test_for_address_refusals_are_400_and_write_nothing(conn, origin_bound, kind, addr):
    o = origin_bound.iid
    seq = _asked_register(conn, o)
    other = new_issue(conn, "다른 이슈")
    tracker.add_decision(conn, other, title="t", body="")
    before = _counts(conn)
    logs_before = len(tracker.logs(conn, o))
    code, text = _act(conn, origin_bound, kind, {**F, "for": addr.format(o=o, seq=seq, other=other)})
    assert code == 400, text
    assert _counts(conn) == before and len(tracker.logs(conn, o)) == logs_before


def test_for_address_must_be_a_register_ask(conn, origin_bound):
    """`--for` 는 발견처의 판 밖 등록 물음(`tracker.REGISTER_ASK_RE`)만 가리킨다 — 다른 결정에 처리 줄을 달면 400·무변경."""
    o = origin_bound.iid
    other = tracker.add_decision(conn, o, title="배포 시각을 언제로 할까", body="", options=["오늘", "내일"])
    seq = tracker.get_decision(conn, other)["seq"]
    before = _counts(conn)
    logs_before = len(tracker.logs(conn, o))
    code, text = _act(conn, origin_bound, "등록만", {**F, "for": f"{o}.{seq}"})
    assert code == 400 and "판 밖 등록 물음이 아니다" in text, text
    assert _counts(conn) == before and len(tracker.logs(conn, o)) == logs_before


def test_register_takes_requirement_from_origin(conn, origin_bound):
    o = origin_bound.iid
    # 일반 이슈, 요건 없음 → None
    code, text = _act(conn, origin_bound, "등록만", {**F, "title": "첫째"})
    assert code == 200, text
    assert tracker.get(conn, int(re.search(r"#(\d+)", text).group(1)))["req_id"] is None
    # 일반 이슈가 요건에 달렸음 → 그 req_id
    req = new_issue(conn, "요건", is_req=1)
    conn.execute("UPDATE issue SET req_id=? WHERE id=?", (req, o))
    conn.commit()
    code, text = _act(conn, origin_bound, "등록만", {**F, "title": "둘째"})
    assert code == 200, text
    assert tracker.get(conn, int(re.search(r"#(\d+)", text).group(1)))["req_id"] == req
    # 발견처가 요건 자체 → 그 번호
    conn.execute("UPDATE issue SET req_id=NULL, is_req=1 WHERE id=?", (o,))
    conn.commit()
    code, text = _act(conn, origin_bound, "등록만", {**F, "title": "셋째"})
    assert code == 200, text
    assert tracker.get(conn, int(re.search(r"#(\d+)", text).group(1)))["req_id"] == o


def test_dep_flag_makes_origin_a_prerequisite(conn, origin_bound):
    o = origin_bound.iid
    code, text = _act(conn, origin_bound, "등록만", {**F, "dep": "1"})
    assert code == 200, text
    new = int(re.search(r"#(\d+)", text).group(1))
    assert o in {d["id"] for d in tracker.deps_of(conn, new)}
    code, text = _act(conn, origin_bound, "등록만", {**F, "title": "선행 없음"})
    new2 = int(re.search(r"#(\d+)", text).group(1))
    assert tracker.deps_of(conn, new2) == []


def test_refusal_creates_nothing(conn, origin_bound):
    before = _counts(conn)
    code, text = _act(conn, origin_bound, "등록만", {**F, "title": "운영 로그 정리"})
    assert code == 409 and "거절(위험)" in text and "결정으로 물어라" in text
    assert _counts(conn) == before
    assert tracker.logs(conn, origin_bound.iid)[0]["text"].startswith("[위임 거절] 등록만 「운영 로그 정리」 — 위험:")


@pytest.mark.parametrize("fields,kind", [
    ({**F, "title": ""}, "등록만"), ({**F, "why": " "}, "기록만"), ({**F, "size": "XL"}, "등록만"),
    ({**F, "size": ""}, "등록만"), (F, "모름")])
def test_bad_input_is_400_and_writes_nothing(conn, origin_bound, fields, kind):
    before = _counts(conn)
    logs_before = len(tracker.logs(conn, origin_bound.iid))
    code, text = _act(conn, origin_bound, kind, fields)
    assert code == 400, text
    assert _counts(conn) == before and len(tracker.logs(conn, origin_bound.iid)) == logs_before


def test_effect_lines_carry_dispose_source_and_source_is_restored(conn, origin_bound):
    o = origin_bound.iid
    tracker.set_src("cli", "issue-dispose", origin_bound.sid)
    try:
        before = tracker.src_kind_now()
        code, text = _act(conn, origin_bound, "등록만")
        assert code == 200, text
        assert tracker.src_kind_now() == before == "cli"
        assert tracker.src_planted()[1] == "issue-dispose"
    finally:
        tracker.clear_src()
    new = int(re.search(r"#(\d+)", text).group(1))
    head = [r for r in tracker.logs(conn, o) if r["text"].startswith("[위임 처분]")]
    assert [r["src_kind"] for r in head] == ["dispose"]
    assert head[0]["src_session"] == origin_bound.sid
    first = tracker.logs(conn, new)[-1]
    assert first["text"].startswith("[위임 등록]") and first["src_kind"] == "dispose"


def test_source_cleared_when_none_was_planted(conn, origin_bound):
    assert tracker.src_kind_now() == ""
    code, _text = _act(conn, origin_bound, "기록만")
    assert code == 200 and tracker.src_kind_now() == ""


def test_midway_failure_reports_partial_and_keeps_hold(conn, origin_bound, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("쾅")
    monkeypatch.setattr(decisions, "record_self_decision", boom)
    code, text = _act(conn, origin_bound, "등록만")
    assert code == 500 and "일부만 됐다" in text and "다시 부르지 마라" in text
    new = int(re.search(r"#(\d+)", text).group(1))
    assert {tracker.NO_LAUNCH_TAG, "위임대기"} <= set(tracker.get(conn, new)["tags"].split(","))
    assert tracker.src_kind_now() == ""


def test_handle_api_reads_form_and_closes_connection(conn, origin_bound):
    form = {"kind": ["기록만"], "title": ["관찰"], "why": ["리포트에"], "body": [""], "size": [""],
            "dep": [""], "covered": [""], "for": [""]}
    code, text = disposition.handle_api(origin_bound.iid, form, origin_bound.sid, agents=origin_bound.agents)
    assert code == 200, text
    assert _mine(conn, origin_bound.iid)[-1]["answer"] == "기록만 남긴다 — 리포트에"


def test_handle_api_unknown_session_is_refused(conn, origin_bound):
    code, text = disposition.handle_api(origin_bound.iid, {"kind": ["기록만"], "title": ["관찰"], "why": ["w"]},
                                        "", agents=origin_bound.agents)
    assert code == 409 and "거절(신원)" in text


def test_route_is_registered():
    import console
    assert console.parse_issue_path("/issues/7/dispose") == (7, "dispose")
    assert console.is_dispose_call("/issues/7/dispose")
    r = console.POST_ROUTES.resolve("POST", "/issues/7/dispose")
    assert r is not None and r.handler == "_post_dispose"
    assert (r.auth, r.body, r.resp) == ("header", "raw", "plain")


def test_route_runs_the_policy_through_the_live_console(conn, origin_bound, monkeypatch):
    """진짜 콘솔 처리기 — 헤더 토큰·출처 머리·urlencoded 본문을 받아 `handle_api` 로 넘기고 평문을 낸다."""
    import urllib.parse

    import console
    import issues
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(issues, "_launch_agents", lambda: origin_bound.agents)
    o = origin_bound.iid
    body = urllib.parse.urlencode({"kind": "기록만", "title": "관찰", "why": "리포트에"}).encode("utf-8")
    head = {"X-Watchdog-Token": "tok", "X-Watchdog-Src": "cli:issue-dispose",
            "X-Watchdog-Session": origin_bound.sid, "Content-Type": "application/x-www-form-urlencoded"}
    with LiveConsole() as c:
        status, headers, text = c.request("POST", f"/issues/{o}/dispose", head, body)
        status_bad, _h, _t = c.request("POST", f"/issues/{o}/dispose", {**head, "X-Watchdog-Token": "x"}, body)
        status_get, _h, _t = c.request("GET", f"/issues/{o}/dispose", {"X-Watchdog-Token": "tok"}, b"")
    assert status == 200 and headers["content-type"].startswith("text/plain"), text
    seq = _mine(conn, o)[-1]["seq"]
    assert f"결정 {o}.{seq}" in text and status_bad == 403 and status_get == 404
    line = [r for r in tracker.logs(conn, o) if r["text"].startswith("[위임 처분]")]
    assert [(r["src_kind"], r["src_session"]) for r in line] == [("dispose", origin_bound.sid)]


def test_handle_decided_still_works(conn):
    iid = new_issue(conn, "갈림길 이슈")
    code, err, loc = decisions.handle_decided(iid, {"title": ["리뷰로 방향을 틀었다"], "chose": ["큐를 좁힌다"],
                                                    "over": ["그대로 둔다"], "why": ["지적 1"], "step": ["리뷰"]})
    assert code == 200 and err == ""
    d = [r for r in tracker.decisions(conn, iid) if r["title"] == "리뷰로 방향을 틀었다"][-1]
    assert loc == f"/decisions?d={d['id']}"
    assert d["answered_by"] == "session-decided" and d["answer"] == "큐를 좁힌다" and d["answer_opt"] == 1
    assert d["step"] == "리뷰" and d["body"] == "지적 1" and d["state"] == "answered"
    assert tracker.decision_options(d)[:2] == ["큐를 좁힌다", "그대로 둔다"]
    assert tracker.logs(conn, iid)[0]["text"] == "[결정] 리뷰로 방향을 틀었다 → 큐를 좁힌다 (세션이 스스로 정했다)"


def test_record_self_decision_returns_id_and_seq_and_undoes_on_failure(conn, monkeypatch):
    iid = new_issue(conn, "자체 결정")
    did, seq = decisions.record_self_decision(conn, iid, title="갈림길", chose="이쪽", over=("저쪽",), why="근거")
    d = tracker.get_decision(conn, did)
    assert d["seq"] == seq and d["issue_id"] == iid and d["answered_by"] == "session-decided"
    n = _counts(conn)[1]
    monkeypatch.setattr(tracker, "answer_decision", lambda *a, **kw: False)
    with pytest.raises(Exception):
        decisions.record_self_decision(conn, iid, title="실패", chose="이쪽")
    assert _counts(conn)[1] == n                                              # 고아 open 행을 남기지 않는다



# ── 「등록만」의 저장소 태그(이슈 #2005) ─────────────────────────────────────────
# 새 이슈는 발견처의 `repo:` 를 잇는다. `--repo` 가 이긴다. 둘 다 없고 저장소가 둘 이상이면 400(아무것도 안 쓴다).

def _register(conn, ob, **extra):
    code, text = disposition.act(conn, "등록만", ob.iid, {**F, **extra}, ob.sid, agents=ob.agents)
    new = int(re.search(r"#(\d+)", text).group(1)) if code == 200 else None
    return code, text, new


def test_register_inherits_the_origin_repo_and_keeps_its_marks(conn, origin_bound):
    assert "repo:claude" in tracker.get(conn, origin_bound.iid)["tags"].split(",")
    code, text, new = _register(conn, origin_bound)
    assert code == 200, text
    tags = tracker.get(conn, new)["tags"].split(",")
    assert {tracker.NO_LAUNCH_TAG, "위임대기", "repo:claude"} <= set(tags)


def test_register_explicit_repo_wins(conn, origin_bound):
    code, text, new = _register(conn, origin_bound, repo="edge")
    assert code == 200, text
    tags = tracker.get(conn, new)["tags"].split(",")
    assert "repo:edge" in tags and "repo:claude" not in tags


def test_register_without_any_repo_is_refused_and_writes_nothing(conn, origin_bound):
    tracker.update(conn, origin_bound.iid, tags="")
    before = _counts(conn)
    logs = len(tracker.logs(conn, origin_bound.iid))
    code, text, _new = _register(conn, origin_bound)
    assert code == 400 and "--repo" in text and "저장소 키: edge · claude" in text, text
    assert _counts(conn) == before and len(tracker.logs(conn, origin_bound.iid)) == logs
    code, text, new = _register(conn, origin_bound, repo="claude")      # --repo 를 주면 통과
    assert code == 200, text
    assert "repo:claude" in tracker.get(conn, new)["tags"].split(",")


def test_register_unknown_repo_and_repo_on_other_kinds_are_input_errors(conn, origin_bound):
    code, text, _n = _register(conn, origin_bound, repo="nope")
    assert code == 400 and "nope" in text and "edge" in text
    code, text = disposition.act(conn, "기록만", origin_bound.iid, {**F, "repo": "edge"}, origin_bound.sid,
                                 agents=origin_bound.agents)
    assert code == 400 and "등록만" in text
