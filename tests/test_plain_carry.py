"""대화 때의 결정은 어느 길로도 팀에 안 간다(이슈 #20544 판 1 Task 12 수리 1).

올리기가 아닌 길 — 후속 이슈로 넘긴 결정 — 을 잰다. 자식이 팀 이슈이거나 곧 올라갈 이슈면 닫기와 끌어 옮기기가 먼저 말하고,
개인 자식에게 넘긴 것은 그 자식을 올릴 때 빠진다."""
import datetime as dt
import json

import pytest

import issues
import plainchat
import teampromote
import teampush
import tracker
from test_plain_promote import AFTER, AT, BEFORE, T, _chat, _quiet, _ready, _stamp, conn, srv, team  # noqa: F401

WORD = "옛비밀"


def _ask(c, iid, word=WORD, at=BEFORE, title="물음", head=""):
    """열린 결정 하나를 로그 줄과 함께 `at` 에 → 결정 행 id."""
    lid = tracker.add_log(c, iid, f"{tracker.DECISION_PREFIX} {head}배경{word}", at=at)
    did = tracker.add_decision(c, iid, log_id=lid, title=f"{title}{word}", body=f"{head}배경{word}", options=[f"가{word}", "나"])
    _stamp(c, "issue_decision", did, at)
    return did


def _followup(c, iid, title="남은 일"):
    """세션이 치는 `issue-followup` 그대로 → 자식 번호."""
    code, text = issues.handle_handoff_api(iid, title, "남은 일을 한다", launch="0")
    assert code == 200, text
    return c.execute("SELECT MAX(id) FROM issue WHERE parent_id=?", (iid,)).fetchone()[0]


def _personal_kid(c, iid):
    """팀 조건이 아닌 개인 자식."""
    return tracker.create(c, "개인 후속", size="S", tags="repo:mine", parent_id=iid)


def _unsent(c, sent, word=WORD):
    teampush.push_once(c)
    raw = b"\n".join(sent)
    return word.encode() not in raw and json.dumps(word)[1:-1].encode() not in raw


@pytest.mark.parametrize("promoted", [True, False])
def test_close_does_not_hand_a_conversation_decision_to_a_team_child(team, promoted):  # noqa: F811
    c = team.conn
    iid = _chat(c)
    did = _ask(c, iid)
    if promoted:
        _ready(c, iid)
    kid = _followup(c, iid)
    assert plainchat._going_to_team(c, kid) or kid < iid       # 팀 서버가 준 번호다
    code, text = issues.handle_close_api(iid, "끝", no_report="시험", end="완료")
    assert code == 409 and f"issue-wait-decision {iid}" in text and "--drop-decisions" in text
    assert tracker.get(c, iid)["state"] != "done" and tracker.get_decision(c, did)["state"] == "open"
    assert not tracker.unanswered_decisions(c, kid) and _unsent(c, team.sent)
    # 거두면 닫힌다 — 그래도 안 간다
    code, text = issues.handle_close_api(iid, "끝", no_report="시험", end="완료", drop_decisions="필요 없다")
    assert code == 200, text
    assert tracker.get_decision(c, did)["state"] == "dropped" and _unsent(c, team.sent)


def test_drop_takes_only_the_conversation_decisions_and_carries_the_rest(team):  # noqa: F811
    """길 ③ 은 대화 때의 결정만 거둔다 — 이슈가 된 뒤에 올린 것은 팀 후속으로 그대로 간다."""
    c = team.conn
    iid = _chat(c)
    old = _ask(c, iid)
    _ready(c, iid)
    new = _ask(c, iid, word="새물음", at=AFTER)
    kid = _followup(c, iid)
    code, text = issues.handle_close_api(iid, "끝", no_report="시험", end="완료", drop_decisions="필요 없다")
    assert code == 200, text
    assert tracker.get_decision(c, old)["state"] == "dropped"
    assert not [d for d in tracker.unanswered_decisions(c, iid)]
    assert [d["title"] for d in tracker.unanswered_decisions(c, kid)] == ["물음새물음"]
    assert _unsent(c, team.sent)


def test_decision_made_as_an_issue_still_moves_to_the_team_child(team):  # noqa: F811
    c = team.conn
    iid = _chat(c)
    _ready(c, iid)
    _ask(c, iid, "새글자", AFTER)
    kid = _followup(c, iid)
    code, text = issues.handle_close_api(iid, "끝", no_report="시험", end="완료")
    assert code == 200 and f"decisions-carried: 1건 → #{kid}" in text
    assert not _unsent(c, team.sent, "새글자")


def test_child_waiting_to_go_up_counts_as_team(team):  # noqa: F811
    """팀 서버에 못 닿아 개인 번호로 만든 자식도 곧 올라간다."""
    c = team.conn
    iid = _chat(c)
    did = _ask(c, iid)
    _ready(c, iid)
    kid = _personal_kid(c, iid)
    c.execute("INSERT INTO team_pending(issue_id, at, op_id, body) VALUES(?, ?, 'x', '{}')", (kid, AT))
    c.commit()
    assert issues.handle_close_api(iid, "끝", no_report="시험", end="완료")[0] == 409
    assert issues._carry_decisions(c, iid, kid, tracker.unanswered_decisions(c, iid)) == 0    # 문턱을 안 지난 부름도
    assert tracker.get_decision(c, did)["state"] == "open" and not tracker.unanswered_decisions(c, kid)


def test_drag_to_done_asks_before_dropping_it(team):  # noqa: F811
    c = team.conn
    iid = _chat(c)
    old = _ask(c, iid)
    _ready(c, iid)
    new = _ask(c, iid, "새글자", AFTER)
    kid = _followup(c, iid)
    code, text = issues._bucket_gate(c, iid, "done", False)
    assert code == 409 and text.startswith("confirm:") and "팀" in text
    code, plan = issues._bucket_gate(c, iid, "done", True)
    assert code == 200 and issues._bucket_commit(c, iid, plan)[0] == 200
    assert tracker.get_decision(c, old)["state"] == "dropped" and tracker.get_decision(c, new)["state"] == "carried"
    assert [d["title"] for d in tracker.unanswered_decisions(c, kid)] == ["물음새글자"]
    assert _unsent(c, team.sent)


def test_followup_form_refuses_before_making_the_child(team):  # noqa: F811
    """후속 폼이 원 이슈를 함께 닫을 때 옮기는 등록 물음도 같다 — 자식을 만들기 전에 말한다."""
    c = team.conn
    iid = _chat(c)
    did = _ask(c, iid, head="[판 밖 등록] 이 발견을 이슈로 등록할까 ")
    _ready(c, iid)
    assert tracker.register_asks(tracker.unanswered_decisions(c, iid))
    before = c.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    form = {"title": ["남은 일"], "close_parent": ["1"], "size": ["S"]}
    _code, page, _loc = issues.handle_followup(iid, form)
    assert "대화 때" in page and c.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == before
    assert tracker.get(c, iid)["state"] != "done" and tracker.get_decision(c, did)["state"] == "open"
    _code, _page, loc = issues.handle_followup(iid, {**form, "close_parent": [""]})      # 원 이슈를 열어 두면 된다
    assert loc.startswith("/issues/") and _unsent(c, team.sent)


def test_personal_child_takes_it_but_never_sends_it(team):  # noqa: F811
    """개인 자식에게는 종전대로 넘긴다. 그 자식을 올리면 답을 받을 때까지 막고, 답을 받은 뒤에도 물음은 안 실린다. 손자도 같다."""
    c = team.conn
    iid = _chat(c)
    _ask(c, iid)
    _ready(c, iid)
    kid = _personal_kid(c, iid)
    code, text = issues.handle_close_api(iid, "끝", no_report="시험", end="완료")
    assert code == 200 and f"→ #{kid}" in text
    grand = _personal_kid(c, kid)
    assert issues._carry_decisions(c, kid, grand, tracker.unanswered_decisions(c, kid)) == 1
    own = _ask(c, grand, "새글자", AFTER)
    tracker.update(c, grand, tags="repo:edge")
    moved = next(d for d in tracker.unanswered_decisions(c, grand) if d["id"] != own)
    assert f"{grand}.{moved['seq']}" in teampromote.ask_refusal(c, grand)
    with pytest.raises(teampromote.TeamPromoteBroken):
        teampromote.promote(c, grand)
    assert tracker.answer_decision(c, moved["id"], answer=f"답{WORD}", answer_opt=1, by="user")
    tracker.add_log(c, grand, f"[결정] 물음{WORD} → 가")
    assert teampromote.ask_refusal(c, grand) == ""
    teampromote.promote(c, grand)
    assert _unsent(c, team.sent) and not _unsent(c, team.sent, "물음새글자")


def test_upload_waits_for_the_open_conversation_decision(team):  # noqa: F811
    c = team.conn
    iid = _chat(c)
    did = _ask(c, iid)
    _ready(c, iid)
    addr = f"{iid}.{tracker.get_decision(c, did)['seq']}"
    for why in (teampromote.ask_refusal(c, iid), teampromote.refusal(c, iid, confirmed=True, src=("web", "", ""), registry_rows=[])):
        assert addr in why and f"issue-wait-decision {iid}" in why and "거둔다" in why and WORD not in why
        assert len(why) < 300                                # `issue-promote-ask` 가 300자에서 자른다
    with pytest.raises(teampromote.TeamPromoteBroken):
        teampromote.promote(c, iid)
    assert not team.sent
    assert tracker.answer_decision(c, did, answer="나", answer_opt=2, by="user")
    _ask(c, iid, "새글자", AFTER)                              # 이슈가 된 뒤의 열린 결정은 막지 않는다
    assert teampromote.ask_refusal(c, iid) == ""


def test_forced_relay_brief_stays_home(team):  # noqa: F811
    """강제 이어달리기의 인계문은 관제소가 대화 글과 옛 기록을 모아 지은 줄이다 — 이슈가 된 뒤에 적혀도 안 올린다."""
    import forcerelay
    c = team.conn
    iid = _chat(c)
    _ready(c, iid)
    f = forcerelay.gather(c, iid, {"bg": "", "sid": ""}, tail=lambda p: [], path_for=lambda s: "", git=lambda *a: "",
                          handoff=lambda i: "", current=lambda i: None)
    got = forcerelay.build_brief({**f, "texts": []}, first_msg="")
    brief = got if isinstance(got, str) else got[0]
    issues._log_continue_body(c, iid, brief + f"\n{WORD}")
    issues._log_continue_body(c, iid, "세션이 쓴 인계문")
    texts = [r["text"] for r in dict(teampromote._children(c, iid))["log"]]
    assert "[잔여 본문] 세션이 쓴 인계문" in texts and not any(WORD in t for t in texts)


# ── 팀으로 올린 뒤 번호에서 강제 이어달리기 ─────────────────────────────────


def _utc(local):
    """지역 시각 글(`AT` 꼴) → 전사 `timestamp` 꼴(UTC, `Z`)."""
    return dt.datetime.fromisoformat(local).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _says(role, text, ts=None):
    row = {"type": role, "message": {"role": role, "content": [{"type": "text", "text": text}]}}
    return {**row, "timestamp": ts} if ts else row


def _relay_sent(team, iid, rows):
    """그 번호에서 강제 이어달리기 인계문을 짓고 `_launch` 가 남기는 대로 기록에 적은 뒤 팀 서버로 내보낸다 → (인계문, 나간 바이트)."""
    import forcerelay
    c = team.conn
    f = forcerelay.gather(c, iid, {"bg": "", "sid": "abcd1234"}, tail=lambda p: rows, path_for=lambda s: "/tmp/old.jsonl",
                          git=lambda *a: "", handoff=lambda i: "", current=lambda i: None)
    brief, _parts = forcerelay.build_brief(f, first_msg="")
    issues._log_continue_body(c, iid, brief)
    teampush.push_once(c)
    return brief, b"\n".join(team.sent)


def _talked(team):
    """대화를 이슈로 바꿔 팀에 올린 번호 → (옛 번호, 새 번호). 같은 세션이 새 번호에 묶인다."""
    c = team.conn
    iid = _chat(c)
    _ready(c, iid)
    return iid, teampromote.promote(c, iid)


def test_forced_relay_on_the_team_number_keeps_only_what_came_after(team):  # noqa: F811
    _old, new = _talked(team)
    rows = [_says("user", "대화옛글자 급여 파일", _utc(BEFORE)), _says("assistant", "대화옛답글자", _utc(BEFORE)),
            _says("user", "같은초글자", _utc(AT)),
            _says("user", "시각없음글자"),
            _says("user", "이슈새글자 로그인", _utc(AFTER)), _says("assistant", "이슈새답글자", _utc(AFTER))]
    brief, raw = _relay_sent(team, new, rows)
    for word in ("대화옛글자", "대화옛답글자", "같은초글자", "시각없음글자"):
        assert word not in brief and word.encode() not in raw, word
    for word in ("이슈새글자", "이슈새답글자"):
        assert word in brief and word.encode() in raw, word
    assert "/tmp/old.jsonl" in brief                           # 새 세션이 옛 대화를 읽을 자리는 남는다


def test_forced_relay_on_the_team_number_without_promotion_time_leaves_all_out(team):  # noqa: F811
    old, new = _talked(team)
    team.conn.execute("UPDATE plain_chat SET promoted_at='' WHERE issue_id=?", (old,))
    team.conn.commit()
    brief, raw = _relay_sent(team, new, [_says("user", "대화옛글자", _utc(BEFORE)), _says("user", "새글자", _utc(AFTER))])
    assert "대화옛글자" not in brief and "새글자" not in brief and "대화옛글자".encode() not in raw
    assert "/tmp/old.jsonl" in brief and "더 읽는 명령" in brief


def test_forced_relay_on_an_ordinary_team_issue_is_untouched(team):  # noqa: F811
    c = team.conn
    iid = tracker.create(c, "보통 팀 이슈", body="본문", size="S", tags="repo:edge")
    assert teampromote.promoted_from(c, iid) is None
    brief, raw = _relay_sent(team, iid, [_says("user", "옛시각글자", "2020-01-01T00:00:00.000Z"), _says("user", "시각없음글자")])
    assert "옛시각글자" in brief and "시각없음글자" in brief and "옛시각글자".encode() in raw


# ── 두 번 가는 글과 되돌리기 경합 ───────────────────────────────────────────


def test_launch_on_the_team_number_counts_as_told(team):  # noqa: F811
    c = team.conn
    iid = _chat(c)
    plainchat.promote(c, iid, "로그인 흰 화면 고침", body="하얗게 뜨던 것을 고쳤다", now=dt.datetime.fromisoformat(AT))
    new = teampromote.promote(c, iid)
    assert iid in plainchat.promote_due(c, T + dt.timedelta(hours=2))
    plainchat.launched(c, new)
    assert plainchat.get(c, iid)["promoted_told"] == 1


def test_undo_cannot_slip_into_a_rewrite(conn, monkeypatch):  # noqa: F811
    """`to_issue` 가 읽은 뒤 고치기 전에 사람이 되돌릴 틈이 없다 — 제목과 「건넸다」가 한 덩어리로 들어간다."""
    iid = _chat(conn, repo="mine")
    plainchat.promote(conn, iid, "첫 제목", now=dt.datetime.now())
    real, seen = tracker.update, []

    def update(c, n, **kw):
        other = tracker.connect()
        other.execute("PRAGMA busy_timeout=50")
        try:
            plainchat.unpromote(other, iid)
            seen.append("되돌렸다")
        except Exception as e:  # noqa: BLE001
            seen.append(type(e).__name__)
        finally:
            other.close()
        return real(c, n, **kw)
    monkeypatch.setattr(tracker, "update", update)
    plainchat.to_issue(conn, iid, "새 제목", "새 본문", told=True)
    monkeypatch.undo()
    row = plainchat.get(conn, iid)
    assert seen == ["OperationalError"]
    assert (row["kind"], row["title"], row["issue_body"], row["promoted_told"]) == ("normal", "새 제목", "새 본문", 1)
    with pytest.raises(plainchat.Refused):
        plainchat.unpromote(conn, iid)
