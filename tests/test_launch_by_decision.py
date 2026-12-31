"""보통 결정 카드의 사람 답을 대고 「위임대기」 이슈를 띄운다(이슈 #20724) — `issue-launch --decision`."""
import time
import urllib.parse

import pytest

import disposition
import issues
import launch_answer
import launchmode
import migrate
import phoneanswer
import tracker
from helpers import LiveConsole, new_issue
from test_launch_held_approve import CLI, FORM, TOKEN, _held, _logs, conn, ran  # noqa: F401 — 픽스처

SESSION = {"X-Watchdog-Caller": "session"}          # `bin/console post`


def _card(conn, home, title, *opts):
    tracker.set_src("cli", "issue-ask", "abcd1234")
    did = tracker.add_decision(conn, home, log_id=tracker.add_log(conn, home, "[결정 필요] " + title), title=title, body=title,
                               options=list(opts), default_opt=None, default_note="")
    tracker.clear_src()
    return did


def _post(path, hdrs=None, **fields):
    with LiveConsole() as c:
        code, _h, page = c.request("POST", path, headers={**FORM, **(hdrs or {})},
                                   body=urllib.parse.urlencode({"token": TOKEN, **fields}).encode())
    return code, page


def _answer(did, hdrs=None, **fields):
    code, page = _post(f"/decisions/{did}/answer", hdrs, **fields)
    assert code == 302, page


def _addr(conn, did):
    d = tracker.get_decision(conn, did)
    return f"{d['issue_id']}.{d['seq']}"


def _launch(conn, iid, did, reading=""):
    tracker.set_src("cli", "issue-launch", "abcd1234")
    try:
        code, page, loc = issues.handle_session_launch(iid, {
            "skip_perms": ["1"], "pf_force": ["1"], "decision": [_addr(conn, did) if isinstance(did, int) else did], "reading": [reading]})
    finally:
        tracker.clear_src()
    assert not conn.execute("SELECT 1 FROM launch_ok").fetchone()      # 떴든 아니든 남는 승인이 없다
    return code, page


def test_answer_launches_once_and_leaves_a_line(conn, ran):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 지금 띄울까", "띄운다 — 바로 세션이 뜬다 (권장, 작다)", "아직 두고 본다 — 요약을 기다린다")
    assert _launch(conn, a, did)[0] == 409 and ran == []                # 답하기 전
    _answer(did, opt="1")
    assert _launch(conn, a, did)[0] == 200 and len(ran) == 1
    row = tracker.get(conn, a)
    assert (row["state"], row["tags"]) == ("doing", "proj")
    assert _logs(conn, a).count(f"[띄우기 승인] 결정 {_addr(conn, did)} 로 세션이 띄웠다 — 답 「띄운다 — 바로 세션이 뜬다 (권장, 작다)」") == 1
    assert not any(t.startswith(disposition.REVERT_HEAD) for t in _logs(conn, a))
    tracker.update(conn, a, tags=f"proj,{disposition.HOLD_TAG}", state="open")
    code, page = _launch(conn, a, did)
    assert code == 409 and "이미 한 번 떴다" in page and len(ran) == 1


def test_without_decision_and_other_doors_stay_shut(conn, ran):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", "띄운다", "두지 않는다")
    _answer(did, opt="1")
    code, page = _launch(conn, a, "")
    assert code == 409 and "--decision" in page and "--approve launch" in page
    tracker.set_src("cli", "issue-set", "abcd1234")
    assert issues.handle_api_update(a, {"tags": ["proj"]})[0] == 409
    assert issues.handle_handoff_api(a, "잔여", "상세", bg="abcd1234")[0] == 409
    assert ran == []


def test_failed_launch_leaves_no_open_door(conn, monkeypatch):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", "띄운다", "안 띄운다")
    _answer(did, opt="1")
    monkeypatch.setattr(issues.dispatch, "run_claude", lambda *a, **kw: ("x", 1, "안 떴다"))
    assert _launch(conn, a, did)[0] == 502
    assert _launch(conn, a, "")[0] == 409 and disposition.is_held(tracker.get(conn, a))


@pytest.mark.parametrize("hdrs", [CLI, SESSION, {**CLI, **SESSION}])
def test_answers_a_session_put_in_are_refused(conn, ran, hdrs):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", "띄운다", "안 띄운다")
    _answer(did, hdrs, opt="1")
    assert tracker.get_decision(conn, did)["answered_by"] == "user"     # 이 칸으로는 못 가른다
    code, page = _launch(conn, a, did)
    assert code == 409 and "사람이 관제소 화면에서" in page and ran == []


@pytest.mark.parametrize("hdrs, ok", [({}, True), (SESSION, False)])
@pytest.mark.parametrize("bulk", ["answers", "accept-proposals"])
def test_bulk_answers_count_only_from_a_person(conn, ran, bulk, hdrs, ok):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", "띄운다", "안 띄운다")
    conn.execute("UPDATE issue_decision SET default_opt=1 WHERE id=?", (did,))
    conn.commit()
    fields = {"d": did, f"d{did}_opt": "1"} if bulk == "answers" else {"d": f"{did}:1"}
    _post(f"/issues/{home}/decisions/{bulk}", hdrs, **fields)
    assert tracker.get_decision(conn, did)["state"] == "answered"
    assert (_launch(conn, a, did)[0] == 200) == ok


def test_session_answer_after_reopen_does_not_borrow_the_persons_line(conn, ran):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", "띄운다", "안 띄운다")
    _answer(did, opt="2")
    tracker.reopen_decision(conn, did)
    _answer(did, SESSION, opt="1")
    assert _launch(conn, a, did)[0] == 409 and ran == []


def test_editing_or_deleting_the_line_never_helps(conn, ran):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", "띄운다", "안 띄운다")
    _answer(did, SESSION, opt="1")
    lid = conn.execute("SELECT id FROM issue_log WHERE text LIKE '[결정] %'").fetchone()[0]
    tracker.log_update(conn, home, lid, f"[결정] #{a} 을 띄울까 → 1) 띄운다 사람이 했다")
    assert _launch(conn, a, did)[0] == 409
    tracker.log_delete(conn, home, lid)
    assert _launch(conn, a, did)[0] == 409 and ran == []


OPTS_NO = ["띄울 필요 없다", "내가 직접 띄운다", "띄우기는 다음 주에", "안 띄운다", "띄우지 않는다", "머지되면 띄운다", "하나만 띄운다",
           "띄운다 — 다음 주에 세션이 뜬다", "지금 띄운다 — #1 이 닫힌 뒤에 띄운다", "나중에 띄운다", "그대로 둔다", "띄운다고 볼 수 없다",
           "띄운다 — #1 이 닫힌 뒤에 세션이 뜬다", "띄운다 — 머지가 끝나면 세션이 뜬다", "띄운다 — 오늘 밤 11시에 세션이 뜬다",
           "띄운다 — 월요일 아침에 뜬다", "띄운다 — 예약해 둔다", "띄운다 — 사람이 이슈 화면에서 누른다",
           "띄운다 (권장, #1 이 닫힌 뒤에)", "띄운다 (추천, 내일 아침에)", "지금 " * 20000 + "띄운다"]


@pytest.mark.parametrize("opt", OPTS_NO, ids=lambda o: o[:40])
def test_options_outside_the_fixed_shape_are_refused(conn, ran, opt):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", opt, "다른 길")
    _answer(did, opt="1")
    assert _launch(conn, a, did, "띄우라는 뜻")[0] == 409 and ran == []


@pytest.mark.parametrize("opt", ["띄운다", "지금 띄운다 — 세션이 뜬다", "네, 띄워도 된다", "이대로 띄운다 (권장, 작다)", "#{a}만 띄운다", "#{a} 을 지금 띄운다"])
def test_fixed_shapes_pass(conn, ran, opt):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", opt.replace("{a}", str(a)), "안 띄운다")
    _answer(did, opt="1")
    code, page = _launch(conn, a, did)
    assert code == 200, page


def test_only_the_issues_the_title_asks(conn, ran):  # noqa: F811
    home, a, b, bg = new_issue(conn, "조수"), _held(conn), _held(conn), _held(conn)
    both = _card(conn, home, f"#{a} 와 #{b} 를 띄울까", "둘 다 띄운다", f"#{a}만 띄운다", "띄운다", f"셋 다 띄운다 — #{bg} 도")
    conn.execute("UPDATE issue_decision SET body=? WHERE id=?", (f"#{bg} 을 보다가 나왔다", both))
    conn.commit()
    for opt, yes in (("1", [a, b]), ("2", [a]), ("3", []), ("4", [])):
        _answer(both, opt=opt)
        row = {n: tracker.get(conn, n) for n in (a, b, bg)}
        assert [n for n in row if not launch_answer.check(conn, row[n], _addr(conn, both))[2]] == yes, opt
        tracker.reopen_decision(conn, both)


@pytest.mark.parametrize("text, ok", [
    ("응 띄워줘", True), ("여유가 생기면 opus 로 띄워줘", True), ("좋아", True), ("담당을 클로드로 바꿔서 직접 띄워줘", True),
    ("안 띄워도 돼", False), ("띄우지 마", False), ("아직", False), ("내가 띄울게", False), ("다음 주에 띄워", False), ("필요 없어", False),
    *((w, False) for w in ("그대로 둬", "놔둬", "미루자", "아냐", "ㄴㄴ", "그만두자", "두고 보자", "직접 띄울게", "요약 뒤에 띄워", "이번 주말에 띄워", "#1 끝나면 띄워"))])
def test_written_answers_need_a_reading(conn, ran, text, ok):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", "띄운다", "안 띄운다")
    _answer(did, text=text)
    code, page = _launch(conn, a, did)
    assert code == 409 and ("확정하지 못하는 글" in page) == ok and ran == []
    assert _launch(conn, a, did, "띄우지 말라는 뜻")[0] == 409
    assert (_launch(conn, a, did, "지금 띄우라는 뜻")[0] == 200) == ok
    line = f"[띄우기 승인] 결정 {_addr(conn, did)} 로 세션이 띄웠다 — 답 「{text}」, 세션이 읽은 뜻 「지금 띄우라는 뜻」"
    assert _logs(conn, a).count(line) == ok


def test_note_beside_an_option_is_read_too(conn, ran):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", "띄운다", "안 띄운다")
    _answer(did, opt="1", text="내일부터")
    assert _launch(conn, a, did, "띄우라는 뜻")[0] == 409 and ran == []


def test_attachment_numbers_are_not_issue_numbers(conn, ran):  # noqa: F811
    import decisions
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, "등록해 둔 것을 띄울까", "본다", "안 띄운다")
    _answer(did, text="그림대로 띄워줘")
    tail = decisions.answer_files_suffix([("a.png", a, "/tmp/a.png")])
    conn.execute("UPDATE issue_decision SET answer=answer||? WHERE id=?", (tail, did))
    conn.commit()
    code, page = _launch(conn, a, did, "띄우라는 뜻")
    assert code == 409 and "제목에도 답에도 없다" in page and ran == []


@pytest.mark.parametrize("addr", ["7", "x.1", "99999.1", "1.99", "1." + "9" * 40, "².1"])
def test_bad_addresses_are_refused(conn, ran, addr):  # noqa: F811
    a = _held(conn)
    assert _launch(conn, a, addr)[0] == 409 and ran == []


def test_answer_older_than_the_issue_is_refused(conn, ran):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", "띄운다", "안 띄운다")
    _answer(did, opt="1")
    conn.execute("UPDATE issue SET created='2999-01-01T00:00:00' WHERE id=?", (a,))
    conn.commit()
    code, page = _launch(conn, a, did)
    assert code == 409 and "생기기 전" in page


@pytest.mark.parametrize("title, opt", [
    ("#{a} 만 빼고 나머지를 띄울까", "띄운다"), ("#{a} 은 두고 나머지를 모두 띄울까", "모두 띄운다"), ("#{a} 말고 새 이슈를 띄울까", "띄운다"),
    ("#{a} 이 끝나면 조사 세션을 띄울까", "띄운다"), ("#{a} 을 언제 띄울까", "띄운다"), ("#{a} 의 제목을 바꿀까", "띄운다"),
    ("머지되면 #{a} 을 띄울까", "띄운다"), ("#{a} 에서 나온 #{b} 을 띄울까", "띄운다"), ("#{a} 에서 나온 #{b} 을 띄울까", "모두 띄운다")])
def test_a_number_the_title_does_not_ask_to_launch_is_refused(conn, ran, title, opt):  # noqa: F811
    home, a, b = new_issue(conn, "조수"), _held(conn), _held(conn)
    did = _card(conn, home, title.replace("{a}", str(a)).replace("{b}", str(b)), opt, "안 띄운다")
    _answer(did, opt="1")
    assert _launch(conn, a, did, "띄우라는 뜻")[0] == 409 and ran == []


def test_long_effect_needs_a_reading_and_is_kept(conn, ran):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    opt = "지금 띄운다 — 작은 이슈 하나가 바로 떠서 화면을 고친다 (권장, 되돌리기 쉽다)"
    did = _card(conn, home, f"#{a} 을 지금 띄울까", opt, "안 띄운다")
    _answer(did, opt="1")
    assert "--reading" in _launch(conn, a, did)[1] and ran == []
    assert _launch(conn, a, did, "지금 띄우라는 뜻")[0] == 200
    assert any(opt in t and "읽은 뜻 「지금 띄우라는 뜻」" in t for t in _logs(conn, a))


@pytest.mark.parametrize("say", ["#{a} 빼고 다 띄워", "#{a} 은 두고 #{b} 만 띄워줘"])
@pytest.mark.parametrize("opt", ["", "1"])
def test_left_out_numbers_do_not_flip(conn, ran, say, opt):  # noqa: F811
    home, a, b = new_issue(conn, "조수"), _held(conn), _held(conn)
    did = _card(conn, home, f"#{a} 와 #{b} 를 띄울까", "둘 다 띄운다", "안 띄운다")
    _answer(did, text=say.replace("{a}", str(a)).replace("{b}", str(b)), **({"opt": opt} if opt else {}))
    assert _launch(conn, a, did, "띄우라는 뜻")[0] == 409 and ran == []


def test_bundle_answers_are_refused(conn, ran):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    body = f"[결정 필요] #{a} 을 띄울까 — 1) 합격선: 이대로 — 간다 / 고친다 — 다시 묻는다 · 2) 띄우기: 띄운다 — 뜬다 / 하지 말까 — 남는다 · 기본값(답 없으면): 없음 — 기다린다"
    did = _card(conn, home, f"#{a} 을 띄울까", "합격선", "띄우기")
    conn.execute("UPDATE issue_decision SET body=? WHERE id=?", (body, did))
    conn.commit()
    _answer(did, b0="0", b1="0")
    code, page = _launch(conn, a, did, "띄우라는 뜻")
    assert code == 409 and "묶은 카드" in page and ran == []


def test_open_door_is_only_for_its_own_request(conn, ran):  # noqa: F811
    """발사 도중 콘솔이 죽어 행이 남아도 결정을 대지 않은 발사는 막힌다."""
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", "띄운다", "안 띄운다")
    _answer(did, opt="1")
    launchmode.open_answer(conn, a, did, "답 「띄운다」")
    tracker.set_src("cli", "issue-launch", "abcd1234")
    assert issues.handle_session_launch(a, {"skip_perms": ["1"], "pf_force": ["1"]})[0] == 409 and ran == []
    assert _launch(conn, a, did)[0] == 200                              # 남은 행도 함께 치운다


@pytest.mark.parametrize("kind", ["보통", "승인 카드"])
def test_a_later_answer_takes_the_old_one_back(conn, ran, kind):  # noqa: F811
    from test_launch_held_approve import _ask
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _card(conn, home, f"#{a} 을 띄울까", "띄운다", "안 띄운다")
    _answer(did, opt="1")
    later = _card(conn, home, f"#{a} 을 지금 띄울까", "띄운다", "안 띄운다") if kind == "보통" else _ask(conn, home, a)
    _answer(later, opt="2", **({} if kind == "보통" else {"text": "아직"}))
    code, page = _launch(conn, a, did)
    assert code == 409 and "다시 답했다" in page and ran == []


def test_twin_titles_do_not_lend_a_bulk_line(conn, ran):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    mine, twin = (_card(conn, home, f"#{a} 을 띄울까", "띄운다", "안 띄운다") for _ in range(2))
    _answer(mine, SESSION, opt="1")
    _post(f"/issues/{home}/decisions/answers", **{"d": twin, f"d{twin}_opt": "1"})
    assert not launch_answer.by_person(conn, dict(tracker.get_decision(conn, mine)))


def _phone_answer(conn, did):
    """폰 알림의 1번 단추를 누르고 되돌릴 시간이 지났다."""
    row = tracker.get_decision(conn, did)
    code, obj = phoneanswer.hold(conn, 1, {"d": did, "k": phoneanswer.mark(row), "o": 1, "once": "phone-0001"})
    assert code == 200, obj
    assert phoneanswer.flush(now=time.time() + 11) == 1


def _phone_card(conn, home, a):
    did = _card(conn, home, f"#{a} 을 띄울까", "띄운다", "안 띄운다")
    conn.execute("UPDATE issue_decision SET default_opt=2 WHERE id=?", (did,))
    conn.commit()
    return did


def test_launch_by_phone_answer(conn, ran):  # noqa: F811
    """폰 알림에서 누른 답(이슈 #20790)은 사람 답이다."""
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _phone_card(conn, home, a)
    _phone_answer(conn, did)
    assert launch_answer.check(conn, tracker.get(conn, a), _addr(conn, did))[2] == ""
    assert _launch(conn, a, did)[0] == 200 and len(ran) == 1


def test_phone_answer_follows_a_renumbered_decision(conn, ran):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _phone_card(conn, home, a)
    _phone_answer(conn, did)
    conn.execute("UPDATE issue_log SET src_detail='폰 알림 답 1000000009' WHERE src_detail=?", (f"폰 알림 답 {did}",))
    conn.commit()
    d = dict(tracker.get_decision(conn, did))
    assert not launch_answer.by_person(conn, d)                         # 대응표에 없는 번호
    migrate.ensure_map(conn)
    migrate.map_put(conn, "decision", 1000000009, did)
    conn.commit()
    assert launch_answer.by_person(conn, d)


@pytest.mark.parametrize("src", [("cli", "폰 알림 답 {did}", ""), ("session", "폰 알림 답 {did}", "abcd1234"), ("web", "폰 알림 답 {did}", "abcd1234"),
                                 ("web", "폰 알림 답 {other}", ""), ("web", "폰 알림 답", ""), ("web", "폰 알림 답 {did} 번", "")])
def test_phone_answer_words_a_session_plants_are_refused(conn, ran, src):  # noqa: F811
    home, a = new_issue(conn, "조수"), _held(conn)
    did, other = _phone_card(conn, home, a), _phone_card(conn, home, a)
    assert tracker.answer_decision(conn, did, answer="1) 띄운다", answer_opt=1, by="user")
    title = tracker.get_decision(conn, did)["title"]
    tracker.add_log(conn, home, f"[결정] {title} → 1) 띄운다", src=(src[0], src[1].format(did=did, other=other), src[2]))
    assert not launch_answer.by_person(conn, dict(tracker.get_decision(conn, did)))
    assert "사람이 관제소 화면에서" in launch_answer.check(conn, tracker.get(conn, a), _addr(conn, did))[2]


def test_a_session_line_after_the_phone_line_is_refused(conn, ran):  # noqa: F811
    """폰으로 답한 뒤 세션이 그 결정에 다시 답을 넣었다 — 마지막 줄이 정한다."""
    home, a = new_issue(conn, "조수"), _held(conn)
    did = _phone_card(conn, home, a)
    _phone_answer(conn, did)
    _answer(did, SESSION, opt="1")
    assert not launch_answer.by_person(conn, dict(tracker.get_decision(conn, did)))
