"""대화의 폰 알림(`plainpush`, 이슈 #20544 판단 39) — 어떤 상태가 어느 갈래로 나가고, 언제 안 나가나.

알림은 `notify._dispatch` 를 기록기로 바꿔 note 로 잰다. 대화 자료(기록, 세션 목록 대역)는 `test_plainlist` 의 손잡이를 쓴다."""
import datetime as dt

import pytest

import defaults
import notify
import plainchat
import plainpush
import tick
import tracker
import transcript_data as td
import viewing
from helpers import capture_notes
from test_plainlist import NOW, _agent, _attach, _sid, _ask, _at, _card, _chat, _loc, _quiet, _turn, _utc, _write  # noqa: F401 — `_quiet` 는 autouse 픽스처다


@pytest.fixture
def conn():
    plainpush._tries.clear()
    plainpush._roster.update(failed_at=None, logged=False)
    viewing.reset()             # 앞 시험이 지금 시각으로 적은 「보는 중」은 `NOW` 보다 늦어 풀리지 않는다(이슈 #20900)
    c = tracker.connect()
    yield c
    c.close()
    viewing.reset()


@pytest.fixture
def sent(monkeypatch):
    return capture_notes(monkeypatch)


def _check(conn, agents=None, **kw):
    return plainpush.check(conn, agents={} if agents is None else agents, now=NOW, **kw)


def _lanes(sent):
    return [n["lane"] for n in sent]


def _pushed(conn, iid):
    return conn.execute("SELECT pushed_at FROM plain_chat WHERE issue_id=?", (iid,)).fetchone()[0]


# ── 갈래와 꼴 ───────────────────────────────────────────────────────────────

def test_answer_goes_to_result_lane_with_the_name_and_talk_address(conn, sent):
    iid, _sid = _chat(conn, "배포 순서를 정리해 줘 지금")
    _check(conn)
    assert len(sent) == 1 and _lanes(sent) == ["result"]
    note = sent[0]
    name = conn.execute("SELECT title FROM issue WHERE id=?", (iid,)).fetchone()[0]
    assert name in note["title"] and "#" not in note["title"] and "#" not in note["body"]
    assert note["url"].endswith(f"/talk/{iid}") and "/issues/" not in note["url"]
    assert note["slot"] == f"wd.chat.{iid}"
    assert note["body"].endswith("→ 대화")                     # 갈 곳 이름은 「관제소」가 아니라 「대화」다


@pytest.mark.parametrize("path", ["/talk", "/talk/7", "/talk/7#s-abcd1234"])
def test_talk_addresses_are_named_talk(path):
    import notifshape
    assert notifshape.place_of(path) == "대화"
    assert notifshape.place_of("/issues/7/talk") == "대화" and notifshape.place_of("/talkative") != "대화"


def test_every_lane_body_ends_with_the_talk_place(conn, sent):
    at = _at(minutes=10)
    a, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    b, _ = _chat(conn, rows=())
    plainchat._set(conn, b, fail_kind="trust", fail_text="폴더를 믿는지 물어서 멈췄다")
    _check(conn, agents=_agent((sid, "blocked")))
    assert sorted(_lanes(sent)) == ["alert", "ask"] and all(n["body"].endswith("→ 대화") for n in sent)


def test_same_answer_goes_once(conn, sent):
    iid, _sid = _chat(conn)
    _check(conn)
    _check(conn)
    _check(conn, agents=_agent(("x" * 8, "idle")))
    assert len(sent) == 1 and _pushed(conn, iid).startswith("done@")


def test_answer_after_a_subagent_is_told_once(conn, sent):
    """턴 끝 줄 뒤에 기록만 되는 알림(`td.recorded_note`)이 붙어도 답으로 보고, 같은 답을 두 번 보내지 않는다."""
    at = NOW - dt.timedelta(seconds=90)
    iid, sid = _chat(conn, at=at)
    _check(conn, _agent((sid, "done")))
    _write(sid, [*_turn("물음이다 여기에", at), *td.recorded_note("n1", _utc(at))], NOW - dt.timedelta(seconds=80))
    _check(conn, _agent((sid, "done")))
    assert _lanes(sent) == ["result"]
    _iid, sid = _chat(conn, at=at, rows=[*_turn("둘째", at), *td.recorded_note("n2", _utc(at))])
    _check(conn, _agent((sid, "done")))
    assert _lanes(sent) == ["result", "result"]


def test_new_answer_replaces_the_old_one_on_the_phone(conn, sent):
    """같은 대화의 새 답은 같은 표지다 — 폰이 앞 알림을 바꿔 쓴다."""
    at = _at(hours=2)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at))
    _check(conn)
    _write(sid, [*_turn("일", at), *_turn("또", _at(hours=1), say="두 번째 답")], _at(hours=1))
    _check(conn)
    assert len(sent) == 2 and sent[0]["slot"] == sent[1]["slot"] == f"wd.chat.{iid}"
    assert sent[1]["seq"] != sent[0]["seq"]


def test_question_goes_to_ask_lane_and_replaces_the_result(conn, sent):
    """세션 목록이 낡아 먼저 「새 답」으로 보였다가 물음으로 바뀐다 — 둘은 같은 표지라 뒤의 것이 앞의 것을 바꾼다."""
    at = _at(minutes=10)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    _check(conn)
    assert _lanes(sent) == ["result"]
    _check(conn, agents=_agent((sid, "blocked")))
    assert _lanes(sent) == ["result", "ask"]
    assert sent[0]["slot"] == sent[1]["slot"] == f"wd.chat.{iid}"
    assert sent[1]["url"].endswith(f"/talk/{iid}")
    _check(conn, agents=_agent((sid, "blocked")))
    assert len(sent) == 2


def test_card_question_goes_to_ask_lane(conn, sent):
    at = _at(minutes=10)
    iid, sid = _chat(conn, at=at, rows=_card(at))
    _check(conn, agents=_agent((sid, "working")))
    assert _lanes(sent) == ["ask"]


def test_failed_launch_goes_to_alert_lane_once(conn, sent):
    iid, _ = _chat(conn, rows=())
    plainchat._set(conn, iid, fail_kind="trust", fail_text="폴더를 믿는지 물어서 멈췄다")
    _check(conn)
    _check(conn)
    assert _lanes(sent) == ["alert"] and sent[0]["url"].endswith(f"/talk/{iid}")
    assert "폴더를 믿는지" in sent[0]["body"]
    # 고쳐서 다시 띄우다 또 막히면 새 사건이다
    plainchat._set(conn, iid, fail_kind="")
    _check(conn)
    plainchat._set(conn, iid, fail_kind="glitch", fail_text="세션이 제때 안 떴다")
    _check(conn)
    assert _lanes(sent) == ["alert", "alert"]


# ── 안 나가는 때 ────────────────────────────────────────────────────────────

def test_nothing_while_someone_is_viewing_it_and_the_answer_is_consumed(conn, sent):
    iid, _ = _chat(conn)
    viewing.mark(iid, now=NOW.timestamp())
    plainpush.check(conn, agents={}, now=NOW)
    assert sent == []
    plainpush.check(conn, agents={}, now=NOW + dt.timedelta(minutes=5))        # 떠난 뒤에도 그 답은 다시 알리지 않는다
    assert sent == []


def test_a_question_that_came_while_viewing_goes_out_once_after_they_left(conn, sent):
    """보는 동안 온 물음은 쓴 것으로 치지 않는다 — 답 없이 떠나면 한 번 간다. 답을 하고 떠나면 안 간다."""
    at = _at(minutes=10)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    viewing.mark(iid, now=NOW.timestamp())
    _check(conn, agents=_agent((sid, "blocked")))
    assert sent == [] and _pushed(conn, iid) == ""
    later = NOW + dt.timedelta(minutes=5)
    plainpush.check(conn, agents=_agent((sid, "blocked")), now=later)
    assert _lanes(sent) == ["ask"]
    plainpush.check(conn, agents=_agent((sid, "blocked")), now=later + dt.timedelta(minutes=5))
    assert _lanes(sent) == ["ask"]


def test_a_question_answered_while_viewing_never_goes_out(conn, sent):
    at = _at(minutes=10)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    viewing.mark(iid, now=NOW.timestamp())
    _check(conn, agents=_agent((sid, "blocked")))
    _write(sid, [*_turn("일", at, say="지울까?"), *_turn("예", _at(minutes=1), say="지웠다")], _at(minutes=1))
    plainpush.check(conn, agents={}, now=NOW + dt.timedelta(minutes=5))
    assert _lanes(sent) == ["result"]                                            # 물음은 안 가고 새 답은 결과 몫이다


def test_read_or_archived_answers_stay_quiet(conn, sent):
    a, _ = _chat(conn)
    b, _ = _chat(conn)
    _check(conn)                           # 둘 다 한 번 나간다
    sent.clear()
    c, _ = _chat(conn)
    plainchat.seen(conn, c, now=NOW)
    d, _ = _chat(conn)
    plainchat.archive(conn, d)
    _check(conn)
    assert sent == []


def test_answer_push_off_silences_only_the_result(conn, sent):
    tracker.setting_set(conn, "chat.answer_push", "0")
    at = _at(minutes=10)
    a, _ = _chat(conn)
    b, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    _check(conn, agents=_agent((sid, "blocked")))
    assert _lanes(sent) == ["ask"]
    tracker.setting_set(conn, "chat.answer_push", "1")
    _check(conn)
    assert _lanes(sent) == ["ask"]         # 끈 동안 지나간 답은 켠 뒤에도 안 보낸다


def test_nothing_for_a_chat_that_became_an_issue(conn, sent):
    iid, _ = _chat(conn)
    conn.execute("UPDATE issue SET kind='normal' WHERE id=?", (iid,))
    conn.commit()
    _check(conn)
    assert sent == []


def test_stopped_working_and_held_chats_send_nothing(conn, sent):
    at = _at(minutes=5)
    now_at = _at(seconds=10)
    working, _ = _chat(conn, at=now_at, rows=_turn("일", now_at, say="", end=False))
    stopped, _ = _chat(conn, at=at, rows=[*_turn("일", at, end=False), td.user("[Request interrupted by user]", ts=_utc(at))])
    held, _ = _chat(conn, rows=(), hold_at=_loc(at))
    _check(conn)
    assert sent == []
    turns = {i: conn.execute("SELECT turn FROM plain_chat WHERE issue_id=?", (i,)).fetchone()[0] for i in (working, stopped, held)}
    assert turns[held] == "" and turns[working] == "work" and turns[stopped] == "stopped"     # 가려진 것이 정말 그 상태다


def test_a_held_send_starts_then_its_answer_goes_out_as_a_result(conn, sent):
    """「여유가 돌아오면 보내기」 기다림은 안 나가고, 그 글이 시작한 일의 답은 결과 갈래로 나간다."""
    iid, _ = _chat(conn, rows=(), hold_at=_loc(_at(minutes=5)))
    _check(conn)
    assert sent == [] and _pushed(conn, iid) == ""
    sid = _sid()
    _attach(conn, iid, sid, _at(hours=1))
    _write(sid, _turn("일", _at(hours=1), say="시작해서 끝냈다"), _at(hours=1))
    plainchat._set(conn, iid, hold_at="")
    _check(conn)
    assert _lanes(sent) == ["result"] and sent[0]["slot"] == f"wd.chat.{iid}"


def test_an_open_decision_or_permission_is_left_to_their_own_push(conn, sent):
    """결정과 권한 요청은 제 알림이 있다 — 같은 물음을 또 울리지 않는다."""
    at = _at(minutes=10)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    _ask(conn, iid)
    _check(conn, agents=_agent((sid, "blocked")))
    assert [n for n in sent if n["lane"] == "ask"] == []


def test_result_waits_until_a_question_can_be_told_from_an_answer(conn, sent):
    """물음으로 끝난 턴은 한동안 「새 답」으로 보인다(세션 목록의 막힘은 기록이 75초 조용해진 뒤에야 믿는다) — 그동안은 결과를 아끼고,
    물음이면 결과 없이 물음 하나만 간다. 목록이 낡았거나 끝난 지 오래면 더 안 기다린다."""
    at = _at(seconds=30)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    plainpush.check(conn, agents={}, now=NOW)
    assert sent == [] and _pushed(conn, iid) == ""                      # 끝난 지 30초 — 아직 모른다
    late = NOW + dt.timedelta(seconds=60)
    plainpush.check(conn, agents=_agent((sid, "blocked")), now=late, agents_at=late.timestamp())
    assert _lanes(sent) == ["ask"]                                      # 결과 없이 물음 하나
    other = _at(seconds=100)
    j, _s = _chat(conn, at=other)
    plainpush.check(conn, agents={}, now=NOW, agents_at=other.timestamp() - 1)
    assert _lanes(sent) == ["ask"] and _pushed(conn, j) == ""           # 끝난 뒤에 모은 목록이 아직 없다
    plainpush.check(conn, agents={}, now=NOW + dt.timedelta(seconds=plainpush.HOLD_MAX_S), agents_at=other.timestamp() - 1)
    assert _lanes(sent) == ["ask", "result"]                            # 한도가 지나 더는 안 기다린다


def test_the_losing_side_of_the_claim_sends_nothing(conn, sent, monkeypatch):
    """두 프로세스가 같은 답을 동시에 보면 칸을 쥔 쪽만 보낸다 — 지는 쪽은 아무것도 안 보낸다."""
    iid, _ = _chat(conn)
    real = plainpush._claim
    other = tracker.connect()

    def lost(c, i, old, new):
        real(other, i, old, new)                    # 다른 프로세스가 먼저 쥔다
        return real(c, i, old, new)
    monkeypatch.setattr(plainpush, "_claim", lost)
    assert plainpush.check(conn, agents={}, now=NOW) == [] and sent == []
    other.close()
    assert _pushed(conn, iid).startswith("done@")
    monkeypatch.setattr(plainpush, "_claim", real)
    _check(conn)
    assert sent == []                               # 쥔 쪽이 보냈다고 치고 다시 안 보낸다


def _sink_down(monkeypatch):
    monkeypatch.setattr(notify, "_dispatch", lambda n: False)


def test_failed_question_and_alert_are_tried_again_next_round(conn, monkeypatch, capsys):
    at = _at(minutes=10)
    a, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    b, _ = _chat(conn, rows=())
    plainchat._set(conn, b, fail_kind="trust", fail_text="폴더를 믿는지 물어서 멈췄다")
    _sink_down(monkeypatch)
    _check(conn, agents=_agent((sid, "blocked")))
    assert _pushed(conn, a) == "" and _pushed(conn, b) == ""                     # 쥐었던 열쇠를 돌려놓는다
    sent = capture_notes(monkeypatch)
    _check(conn, agents=_agent((sid, "blocked")))
    assert sorted(_lanes(sent)) == ["alert", "ask"] and _pushed(conn, a).startswith("wait@")


def test_failed_result_is_tried_again_unless_it_is_old(conn, monkeypatch):
    fresh_at = _at(minutes=10)
    a, _ = _chat(conn, at=fresh_at)
    old_at = _at(minutes=45)
    b, _ = _chat(conn, at=old_at)
    _sink_down(monkeypatch)
    _check(conn)
    assert _pushed(conn, a) == "" and _pushed(conn, b).startswith("done@")      # 30분이 지난 결과는 포기한다


def test_a_dead_sink_does_not_make_endless_noise(conn, monkeypatch, capsys):
    iid, _ = _chat(conn, at=_at(minutes=10))
    _sink_down(monkeypatch)
    for _i in range(plainpush.RETRY_MAX + 5):
        _check(conn)
    err = capsys.readouterr().err
    assert err.count("알림 발송 실패") <= 1
    assert _pushed(conn, iid).startswith("done@")                                # 한도 뒤에는 그만 두드린다
    assert plainpush._tries == {}                                                # 포기한 열쇠의 횟수는 남기지 않는다
    n = conn.execute("SELECT COUNT(*) FROM notification WHERE issue_id=?", (iid,)).fetchone()[0]
    assert n <= plainpush.RETRY_MAX


def test_body_with_a_secret_is_not_sent_but_the_answer_is_announced(conn, sent):
    secret = "토큰은 ghp_" + "a1" * 18 + " 입니다"
    a, _ = _chat(conn, rows=_turn("일", _at(hours=1), say=secret))
    at = _at(minutes=10)
    b, sid = _chat(conn, at=at, rows=_turn("일", at, say="비밀번호는 " + secret + " 지울까?"))
    _check(conn, agents=_agent((sid, "blocked")))
    by = {n["lane"]: n for n in sent}
    assert "ghp_" not in str(sent) and "답이 왔다" in by["result"]["body"] and "물음이 있다" in by["ask"]["body"]


def test_one_failing_chat_does_not_stop_the_others(conn, sent, monkeypatch, capsys):
    a, _ = _chat(conn)
    b, _ = _chat(conn)
    real = notify.emit_detail

    def boom(kind, title, **kw):
        if kw.get("issue_id") == a:
            raise RuntimeError("발송 중 터졌다")
        return real(kind, title, **kw)

    monkeypatch.setattr(notify, "emit_detail", boom)
    plainpush.check(conn, agents={}, now=NOW)
    assert [n["slot"] for n in sent] == [f"wd.chat.{b}"]
    assert "발송 중 터졌다" in capsys.readouterr().err


def test_refresh_failure_does_not_stop_the_push(conn, sent, monkeypatch):
    iid, _ = _chat(conn)
    plainpush.plainlist.refresh(conn, agents={}, now=NOW)           # 턴을 먼저 적어 둔다
    monkeypatch.setattr(plainpush.plainlist, "refresh", lambda *a, **k: (_ for _ in ()).throw(OSError("기록을 못 읽었다")))
    _check(conn)
    assert len(sent) == 1


def test_ledger_row_has_the_dedup_and_the_same_address(conn, sent):
    iid, _ = _chat(conn)
    _check(conn)
    row = conn.execute("SELECT * FROM notification WHERE issue_id=? ORDER BY id DESC", (iid,)).fetchone()
    assert row["url"].endswith(f"/talk/{iid}") and row["dedup"].startswith(f"plainchat:{iid}:")


# ── 이슈에는 아무것도 안 나간다 ──────────────────────────────────────────────

def test_ordinary_issues_get_no_chat_push(conn, sent):
    """이 일 때문에 보통 이슈에 나가는 알림은 없다 — 대화가 아닌 이슈의 답·물음은 검사 대상이 아니다."""
    iid = tracker.create(conn, "보통 이슈 하나", size="S")
    sid = "ab" * 4 + "-1111-4222-8333-944455556666"
    tracker.add_session(conn, iid, "이름", sid, sid[:8])
    _write(sid, _turn("일", _at(hours=1), say="답이다"), _at(hours=1))
    before = conn.execute("SELECT COUNT(*) FROM notification").fetchone()[0]
    _check(conn, agents=_agent((sid, "blocked")))
    assert sent == [] and conn.execute("SELECT COUNT(*) FROM notification").fetchone()[0] == before
    assert plainpush.check(conn, agents={}, now=NOW) == []
    tick.check_plain_chats(conn, now=NOW, agents=_agent((sid, "blocked")))
    assert sent == []


def test_notify_text_for_an_ordinary_issue_keeps_its_number_and_address(conn, sent):
    iid = tracker.create(conn, "보통 이슈 둘", size="S")
    assert notify.emit_detail("blocked", f"⏸ 세션 막힘: #{iid} 보통 이슈 둘", url=f"{plainpush.config.OPS_SVC_BASE}/issues/{iid}",
                              prio=4, issue_id=iid, about="", gist="x", now=NOW.isoformat(), conn=conn)[0]
    assert f"#{iid}" in sent[0]["title"] and sent[0]["url"].endswith(f"/issues/{iid}") and "slot" in sent[0]
    assert not sent[0]["slot"].startswith("wd.chat.")


# ── 이미 가던 알림 ──────────────────────────────────────────────────────────

def test_existing_pushes_about_a_chat_show_its_name_and_talk_address(conn, sent):
    iid, _ = _chat(conn)
    name = conn.execute("SELECT title FROM issue WHERE id=?", (iid,)).fetchone()[0]
    base = plainpush.config.OPS_SVC_BASE
    assert notify.emit_detail("perm_ask", f"권한 요청: #{iid} {name}", url=f"{base}/issues/{iid}/talk#s-abcd1234", prio=4,
                              issue_id=iid, now=NOW.isoformat(), conn=conn)[0]
    note = sent[-1]
    assert name in note["title"] and f"#{iid}" not in note["title"] and f"#{iid}" not in note["body"]
    assert note["url"].endswith(f"/talk/{iid}#s-abcd1234")
    assert notify.emit_detail("blocked", "막힘", prio=4, issue_id=iid, now=NOW.isoformat(), conn=conn, dedup="b1", burst=False)[0]
    assert sent[-1]["url"].endswith(f"/talk/{iid}") and sent[-1]["slot"].startswith("n")


def test_session_watch_leaves_chats_to_the_chat_push(conn, monkeypatch, tmp_path):
    """세션 막힘·종료 알림은 대화를 안 다룬다 — 같은 물음이 둘로 가지 않게 한다. 보통 이슈는 그대로다."""
    chat, sid = _chat(conn)
    normal = tracker.create(conn, "보통 이슈 셋", size="S")
    tracker.add_session(conn, normal, "이름", "cd" * 4 + "-1111-4222-8333-944455556666", "cdcdcdcd")
    conn.execute("UPDATE issue_session SET notify=1")
    conn.commit()
    chat_bg = conn.execute("SELECT bg_id FROM issue_session WHERE issue_id=?", (chat,)).fetchone()[0]
    got = tick._notify_targets([chat_bg, "cdcdcdcd"])
    assert [t["issue_id"] for t in got] == [normal]


# ── 부르는 자리 ─────────────────────────────────────────────────────────────

def _loop_calls(monkeypatch, console):
    calls = []
    monkeypatch.setattr(console.work, "run_queued", lambda c: calls.append("run"))
    monkeypatch.setattr(console.tempsec, "sweep", lambda c: calls.append("sweep"))
    monkeypatch.setattr(console, "_plain_push_step", lambda c: calls.append("push"))
    waits = []

    def wait(sec):
        waits.append(sec)
        if len(waits) > 1:
            raise SystemExit
    with pytest.raises(SystemExit):
        console._local_queue_loop(wait=wait, interval=0)
    return calls


def test_console_loop_runs_the_push_step_every_round(conn, monkeypatch):
    import console
    assert _loop_calls(monkeypatch, console) == ["run", "sweep", "push"]


def test_console_step_uses_the_cached_roster_and_asks_nothing_without_a_candidate(conn, monkeypatch):
    """대화가 하나도 없거나 보낼 결과가 없으면 세션 목록을 새로 묻지 않는다(ssh 를 15초마다 띄우지 않는다)."""
    import console
    got, asked = [], []
    monkeypatch.setattr(plainpush, "check", lambda c, **kw: got.append(kw))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: ({"a": 1}, 30))
    monkeypatch.setattr(console, "live_agents", lambda force=False: asked.append(1) or {})
    console._plain_push_step(conn)
    assert got[0]["agents"] == {"a": 1} and 25 < dt.datetime.now().timestamp() - got[0]["agents_at"] < 40
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (None, None))
    console._plain_push_step(conn)
    assert got[1]["agents"] is None and callable(got[1]["fetch"])               # 묻는 길만 쥐여 준다
    assert asked == []


def test_roster_is_asked_only_for_a_result_candidate_and_only_once(conn, sent):
    """보낼 결과가 있을 때만 세션 목록을 새로 묻는다 — 없으면 아무것도 안 띄운다."""
    asked = []

    def fetch():
        asked.append(1)
        return {}
    plainpush.check(conn, agents=None, now=NOW, fetch=fetch)                     # 대화 없음
    assert asked == []
    a, _ = _chat(conn, at=_at(minutes=5))
    b, _ = _chat(conn, at=_at(minutes=5))
    plainpush.check(conn, agents=None, now=NOW, fetch=fetch)
    assert asked == [1] and len(sent) == 2                                       # 후보가 둘이어도 한 번만 묻는다
    plainpush.check(conn, agents=None, now=NOW, fetch=fetch)
    assert asked == [1]                                                          # 이미 알린 것은 후보가 아니다
    c, _ = _chat(conn, rows=_turn("일", _at(minutes=1), say="진행 중", end=False), at=_at(minutes=1))
    plainpush.check(conn, agents={}, now=NOW, fetch=fetch)                       # 목록을 아는데 낡지 않았다
    assert asked == [1]


def test_stale_roster_is_asked_again_when_a_result_waits_on_it(conn, sent):
    at = _at(seconds=100)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    asked = []

    def fetch():
        asked.append(1)
        return _agent((sid, "blocked"))
    plainpush.check(conn, agents={}, agents_at=at.timestamp() - 5, now=NOW, fetch=fetch)    # 목록이 턴이 끝나기 전 것이다
    assert asked == [1] and _lanes(sent) == ["ask"]


def test_unknown_roster_holds_the_result_and_a_question_goes_out_once_as_ask(conn, sent):
    """세션 목록을 모르는 동안은 결과가 안 나간다. 물음으로 끝난 턴은 목록이 오면 「답 필요」 하나로 나가고 결과가 먼저 가지 않는다."""
    at = _at(minutes=10)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    plainpush.check(conn, agents=None, now=NOW)                                  # 목록을 모르고 물을 길도 없다
    assert sent == [] and _pushed(conn, iid) == ""
    plainpush.check(conn, agents=None, now=NOW + dt.timedelta(minutes=15))      # 모르는 동안은 계속 아낀다(한도는 결과를 버리는 30분)
    assert sent == []
    plainpush.check(conn, agents=None, now=NOW, fetch=lambda: _agent((sid, "blocked")))
    assert _lanes(sent) == ["ask"] and _pushed(conn, iid).startswith("wait@")
    plainpush.check(conn, agents=None, now=NOW, fetch=lambda: _agent((sid, "blocked")))
    assert _lanes(sent) == ["ask"]


def test_roster_that_cannot_be_asked_sends_no_result(conn, sent, capsys):
    iid, _ = _chat(conn, at=_at(minutes=5))

    def boom():
        raise OSError("ssh 가 안 된다")
    assert plainpush.check(conn, agents=None, now=NOW, fetch=boom) == []
    assert sent == [] and _pushed(conn, iid) == "" and "ssh 가 안 된다" in capsys.readouterr().err


def test_a_plain_answer_goes_out_once_the_roster_is_known(conn, sent):
    iid, _ = _chat(conn, at=_at(minutes=5))
    plainpush.check(conn, agents=None, now=NOW, fetch=lambda: {})
    assert _lanes(sent) == ["result"]


def test_tick_check_asks_the_roster_itself_and_survives_it_failing(conn, sent, monkeypatch):
    import dispatch
    iid, _ = _chat(conn, at=_at(minutes=5))
    monkeypatch.setattr(dispatch, "agents", lambda: (_ for _ in ()).throw(OSError("ssh 가 안 된다")))
    assert tick.check_plain_chats(conn, now=NOW) == []            # 목록을 못 읽으면 결과는 안 나간다 — 물음일 수 있다
    assert sent == [] and _pushed(conn, iid) == ""
    monkeypatch.setattr(dispatch, "agents", lambda: {})
    assert tick.check_plain_chats(conn, now=NOW) == [iid] and _lanes(sent) == ["result"]


def test_a_roster_that_failed_is_not_asked_again_for_five_minutes_and_logged_once(conn, sent, capsys):
    """목록을 못 읽으면 5분 동안 다시 묻지 않고(고리마다 `claude agents` 를 띄우지 않는다), 실패가 이어지는 동안 로그는 한 줄이다."""
    iid, _ = _chat(conn, at=_at(minutes=5))
    asked = []

    def boom():
        asked.append(1)
        raise OSError("ssh 가 안 된다")
    for k in range(6):                                                           # 15초 고리 6번
        plainpush.check(conn, agents=None, now=NOW + dt.timedelta(seconds=15 * k), fetch=boom)
    assert asked == [1] and capsys.readouterr().err.count("ssh 가 안 된다") == 1
    plainpush.check(conn, agents=None, now=NOW + dt.timedelta(seconds=plainpush.ROSTER_RETRY_S + 1), fetch=boom)
    assert asked == [1, 1]                                                       # 5분이 지나면 다시 묻는다
    assert capsys.readouterr().err.count("ssh 가 안 된다") == 0                  # 실패가 이어지는 동안은 다시 안 적는다
    plainpush.check(conn, agents=None, now=NOW + dt.timedelta(seconds=plainpush.ROSTER_RETRY_S * 2 + 2), fetch=lambda: {})
    assert _lanes(sent) == ["result"]                                            # 목록이 돌아오면 이어서 나간다


def test_a_roster_that_recovers_logs_the_next_failure_again(conn, sent, capsys):
    a, _ = _chat(conn, at=_at(minutes=5))
    boom = lambda: (_ for _ in ()).throw(OSError("끊겼다"))                     # noqa: E731
    plainpush.check(conn, agents=None, now=NOW, fetch=boom)
    plainpush.check(conn, agents=None, now=NOW + dt.timedelta(seconds=400), fetch=lambda: {})
    assert _lanes(sent) == ["result"]
    capsys.readouterr()
    b, _ = _chat(conn, at=_at(minutes=5))
    plainpush.check(conn, agents=None, now=NOW + dt.timedelta(seconds=800), fetch=boom)
    assert capsys.readouterr().err.count("끊겼다") == 1


def test_a_result_left_unsent_while_the_roster_was_unknown_is_dropped_after_thirty_minutes(conn, sent):
    """목록을 모르는 채로 30분 넘게 못 나간 결과는 버린다 — 몇 시간 뒤 목록이 돌아와도 낡은 답이 울리지 않는다."""
    at = _at(minutes=40)
    iid, _ = _chat(conn, at=at)
    plainpush.check(conn, agents=None, now=NOW, fetch=lambda: (_ for _ in ()).throw(OSError("x")))
    assert sent == [] and _pushed(conn, iid).startswith("done@")                # 버렸다 — 같은 일로 쥔다
    plainpush.check(conn, agents=None, now=NOW + dt.timedelta(hours=3), fetch=lambda: {})
    assert sent == []
    later, _ = _chat(conn, at=NOW + dt.timedelta(hours=3, minutes=-5))           # 새 답은 목록이 돌아오면 나간다
    plainpush.check(conn, agents=None, now=NOW + dt.timedelta(hours=3), fetch=lambda: {})
    assert _lanes(sent) == ["result"]


def test_a_question_is_not_dropped_by_the_unknown_roster_limit(conn, sent):
    """묵은 결과도 목록을 한 번 물어 본다 — 물음이었다면 「답 필요」로 나간다."""
    at = _at(minutes=40)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    plainpush.check(conn, agents=None, now=NOW, fetch=lambda: _agent((sid, "blocked")))
    assert _lanes(sent) == ["ask"]


def test_a_question_dropped_as_a_result_still_goes_out_once_the_roster_shows_it(conn, sent):
    """목록을 못 읽어 결과로 버려진 턴이 나중에 목록에서 물음으로 드러나면 「답 필요」가 나간다."""
    at = _at(minutes=40)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    plainpush.check(conn, agents=None, now=NOW)
    assert sent == []
    plainpush.check(conn, agents=_agent((sid, "blocked")), now=NOW + dt.timedelta(seconds=5))
    assert _lanes(sent) == ["ask"]


def test_a_failed_merge_does_not_hide_the_question_push(conn, sent, monkeypatch):
    """머지 실패가 목록에선 「나를 기다림」이어도, 물음 알림은 따로 간다(머지 실패에는 따로 가는 물음 알림이 없다)."""
    import merge_queue
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    at = _at(minutes=10)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="다시 올릴까요?"))
    rid = tracker.merge_req_create(conn, iid, "wt-a", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "게이트 빨강")
    plainpush.check(conn, agents=_agent((sid, "blocked")), now=NOW)
    assert _lanes(sent) == ["ask"]


# ── 사람 터미널에 켜져 있는 세션(이슈 #20544 판 2, 판단 7) ──────────────────────────────

def _terminal(monkeypatch, sid, kind="interactive"):
    import sessguard
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [{"sid": sid, "bg": sid[:8], "kind": kind, "status": "idle", "spare": False,
                                                                       "pid": 1, "proc_start": "1", "sock": "", "cwd": "", "status_at": 0, "started_at": 0,
                                                                       "waiting_for": "", "name": ""}])


def _sent_from_console(conn, iid, sid, at):
    """관제소 화면에서 세션으로 보낸 글 한 줄 — 보낸 때는 `at`."""
    tracker.add_session_chat(conn, iid, sid, "c00000001", "socket", "여기서 보낸 글", [])
    conn.execute("UPDATE issue_session_chat SET created=? WHERE issue_id=? AND sid=?", (_loc(at), iid, sid))
    conn.commit()


def test_nothing_is_pushed_for_a_chat_that_a_human_sits_at_in_a_terminal(conn, sent, monkeypatch):
    iid, sid = _chat(conn, "터미널에서 친 글이다 여기")
    with monkeypatch.context() as mp:
        _terminal(mp, sid)
        _check(conn)
        assert sent == []
        assert _pushed(conn, iid)                      # 안 보낸 것도 알린 것으로 적는다 — 터미널을 닫은 뒤 지난 답이 뒤늦게 울리지 않는다
    _check(conn)
    assert sent == []


def test_a_question_in_a_terminal_chat_is_not_pushed_either(conn, sent, monkeypatch):
    at = _at(minutes=10)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    _terminal(monkeypatch, sid)
    _check(conn, agents=_agent((sid, "blocked")))
    assert sent == []


def test_a_background_session_chat_is_pushed_as_before(conn, sent, monkeypatch):
    iid, sid = _chat(conn, "백그라운드 세션이다 여기")
    _terminal(monkeypatch, sid, kind="bg")
    _check(conn)
    assert _lanes(sent) == ["result"]


def test_a_failed_launch_alert_is_still_pushed_for_a_terminal_chat(conn, sent, monkeypatch):
    """경보는 사람이 터미널 앞에 앉아 있어도 알 일이다 — 막는 것은 답과 물음뿐이다."""
    iid, sid = _chat(conn, "못 띄운 대화 여기", rows=())
    plainchat._set(conn, iid, fail_kind="glitch", fail_text="세션이 제때 안 떴다")
    _terminal(monkeypatch, sid or "ffffffff-1111-4222-8333-000000000000")
    _check(conn)
    assert _lanes(sent) == ["alert"]


def test_the_answer_to_a_text_sent_from_the_console_is_pushed(conn, sent, monkeypatch):
    """마지막 사람 글이 관제소에서 간 것이면 사람은 터미널을 보고 있지 않다 — 답은 폰에 간다."""
    at = _at(minutes=30)
    sid = _sid()
    iid, _ = _chat(conn, rows=())
    _attach(conn, iid, sid, _at(hours=2))
    typed, put, back = _at(hours=1), at, _at(minutes=20)
    rows = _turn("터미널에서 쳤다", typed) + [td.peer_turn("여기서 보낸 글", "pc1", ts=_utc(put)), td.answer("답했다.", ts=_utc(back)),
                                              td.turn_end(ts=_utc(back), uuid="e-pc1")]
    _write(sid, rows, back)
    _sent_from_console(conn, iid, sid, put)
    _terminal(monkeypatch, sid)
    _check(conn)
    assert _lanes(sent) == ["result"]


def test_a_text_typed_in_the_terminal_after_the_console_one_silences_the_answer(conn, sent, monkeypatch):
    sid = _sid()
    iid, _ = _chat(conn, rows=())
    _attach(conn, iid, sid, _at(hours=2))
    put, typed, back = _at(minutes=50), _at(minutes=30), _at(minutes=20)
    rows = [td.peer_turn("여기서 보낸 글", "pc1", ts=_utc(put)), td.answer("첫 답", ts=_utc(put)), td.turn_end(ts=_utc(put), uuid="e1")]
    rows += _turn("그 뒤 터미널에서 쳤다", typed) + [td.answer("둘째 답", ts=_utc(back))]
    _write(sid, rows, back)
    _sent_from_console(conn, iid, sid, put)
    _terminal(monkeypatch, sid)
    _check(conn)
    assert sent == []


def test_an_unreadable_registry_does_not_silence_the_push(conn, sent, monkeypatch):
    import sessguard
    iid, sid = _chat(conn, "등록부를 못 읽는다 여기")

    def broken(*a, **k):
        raise sessguard.RegistryError("읽을 수 없다")
    monkeypatch.setattr(sessguard, "registry_rows", broken)
    _check(conn)
    assert _lanes(sent) == ["result"]                # 알림이 한 번 더 가는 쪽이 덜 나쁘다
