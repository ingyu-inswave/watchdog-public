"""팀으로 올린 이슈의 열린 결정은 팀 이슈 쪽 한 장만 남는다(이슈 #20431) — 진짜 서버(`ServerProc`)를 상대로.

올리기가 결정을 새 번호로 복사하고 옛 것을 열어 두어 같은 물음이 두 장 떴고, 남은 옛 것은 한 시간 뒤 기본값으로 확정되거나
만료됐다. 여기서 재는 것: 이월과 로그, 끊긴 뒤 다시 돌리기, 올리는 사이에 온 답, 옛 카드에 온 답(한 건·여러 건·제안대로·
밀어두기·알림 링크), 이미 남은 옛 결정의 정리."""
import json
import urllib.parse

import pytest

import batch
import decisions
import teampromote
import teamsync
import tracker
from helpers import LiveConsole
from team_server import ServerProc
from test_teampromote import TOKEN, _console, _srv_count


@pytest.fixture
def srv(tmp_path):
    s = ServerProc(tmp_path)
    yield s
    s.close()


@pytest.fixture
def conn(tmp_path, monkeypatch, srv):
    import console
    (tmp_path / "sessions").mkdir(exist_ok=True)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    c = _console(tmp_path, monkeypatch, srv)
    yield c
    c.close()


def _issue(conn, *, default=1, n=1):
    iid = tracker.create(conn, "올릴 일", body="본문", size="S")
    assert iid >= teampromote.migrate.PERSONAL_FIRST_ID      # 개인 이슈로 시작한다 — 태그를 달고 만들면 곧장 팀 이슈다
    dids = [tracker.add_decision(conn, iid, title=f"고를 것 {k}", body="", options=["가", "나"], default_opt=default)
            for k in range(n)]
    assert tracker.update(conn, iid, tags="repo:edge")       # 팀 조건을 얻었다
    return iid, dids


def _pair(conn, did):
    return tracker.get_decision(conn, did), tracker.get_decision(conn, teampromote._mapped(conn, "decision", did))


def _unsettled(conn, monkeypatch, **kw):
    """고치기 전에 올린 모습 — 봉했는데 옛 결정이 열린 채다."""
    iid, dids = _issue(conn, **kw)
    with monkeypatch.context() as m:
        m.setattr(teampromote, "settle_moved", lambda *a: 0)
        new = teampromote.promote(conn, iid)
    assert tracker.get_decision(conn, dids[0])["state"] == "open"
    return iid, dids, new


def test_open_decision_moves_once(conn, srv):
    iid, (did,) = _issue(conn)
    new = teampromote.promote(conn, iid)
    old, to = _pair(conn, did)
    assert (old["state"], old["carried_to"]) == ("carried", to["id"])
    assert (to["issue_id"], to["state"]) == (new, "open")
    assert [r["id"] for r in tracker.decisions(conn, state="open")] == [to["id"]]
    assert tracker.open_decision_counts(conn) == {new: 1}
    moved = [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith(teampromote.CARRIED_LOG)]
    assert moved == [f"[결정 이월] 열린 결정 1건을 팀 이슈 #{new} 로 옮겼다 — {iid}.1 → {new}.1"]
    # 다시 훑어도 안내 줄이 새 번호로 가지 않고 이월이 되풀이되지 않는다
    assert teampromote.rescan_recent(conn) == 0
    assert teampromote.settle_moved(conn, iid, new) == 0
    assert _srv_count(srv, "SELECT COUNT(*) FROM issue_log WHERE text LIKE '[결정 이월]%'") == 0


def test_deferred_stays_deferred(conn):
    iid, (did,) = _issue(conn)
    tracker.defer_decision(conn, did, True, at="2026-12-15T09:00:00")
    teampromote.promote(conn, iid)
    assert _pair(conn, did)[1]["deferred_at"] == "2026-12-15T09:00:00"


@pytest.mark.parametrize("answer_on", ["none", "old", "new"])
def test_break_before_seal_then_resume(conn, srv, monkeypatch, answer_on):
    """결정을 보낸 뒤 봉하기 전에 끊긴다 — 그 사이 어느 쪽 카드에 답했든 다시 돌리면 팀 쪽 한 장에 그 답이 있다."""
    iid, (did,) = _issue(conn)
    with monkeypatch.context() as m:
        m.setattr(teampromote.migrate, "seal_one",
                  lambda *a, **k: (_ for _ in ()).throw(teampromote.TeamPromoteBroken("끊김", "net")))
        with pytest.raises(teampromote.TeamPromoteBroken):
            teampromote.promote(conn, iid)
    old, to = _pair(conn, did)
    assert old["state"] == "open" and to["state"] == "open"
    if answer_on != "none":
        target = did if answer_on == "old" else to["id"]
        code, _b, _loc = decisions.handle_answer(target, {"opt": ["2"]})
        assert code == 200
        teamsync.run_cycle(conn)
    teampromote.promote(conn, iid)
    teamsync.run_cycle(conn)
    old, to = _pair(conn, did)
    assert old["state"] == ("answered" if answer_on == "old" else "carried")
    assert to["state"] == ("open" if answer_on == "none" else "answered")
    assert len(tracker.decisions(conn, state="open")) == (1 if answer_on == "none" else 0)
    if answer_on != "none":
        assert to["answer_opt"] == 2
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue_decision WHERE state='answered' AND answer_opt=2") == 1


def test_answer_between_send_and_seal_reaches_team(conn, srv, monkeypatch):
    iid, (did,) = _issue(conn)
    real = teampromote.migrate.seal_one

    def late(c, old_id, new_id, link, **kw):
        assert tracker.answer_decision(c, did, answer="1) 가", answer_opt=1, by="user")
        return real(c, old_id, new_id, link, **kw)
    monkeypatch.setattr(teampromote.migrate, "seal_one", late)
    teampromote.promote(conn, iid)
    teamsync.run_cycle(conn)
    assert _pair(conn, did)[1]["answer"] == "1) 가"
    assert _srv_count(srv, "SELECT COUNT(*) FROM issue_decision WHERE state='answered' AND answer='1) 가'") == 1


def test_old_card_answer_lands_on_team(conn, srv):
    iid, (did,) = _issue(conn)
    new = teampromote.promote(conn, iid)
    to = _pair(conn, did)[1]["id"]
    assert decisions.focus_redirect({"d": [str(did)]}) == f"/issues/{new}/talk#dec-{to}"     # 이미 나간 알림
    with LiveConsole() as c:
        code, loc, _p = c.post(f"/decisions/{did}/answer", {"opt": "2"}, token=TOKEN)
        assert code == 302 and loc.endswith(f"/decisions?d={to}")
        # 같은 답을 다시 누른 것은 받은 것으로, 다른 답은 덮지 않고 알린다
        assert c.post(f"/decisions/{did}/answer", {"opt": "2"}, token=TOKEN)[0] == 302
        code, _loc, page = c.post(f"/decisions/{did}/answer", {"opt": "1"}, token=TOKEN)
        assert code == 409 and f"{new}.1" in page
    old, row = _pair(conn, did)
    assert old["state"] == "carried" and (row["state"], row["answer_opt"]) == ("answered", 2)
    teamsync.run_cycle(conn)
    assert _srv_count(srv, "SELECT COUNT(*) FROM issue_decision WHERE state='answered' AND answer_opt=2") == 1
    assert any(r["text"].startswith("[결정] 고를 것 0") for r in tracker.logs(conn, new))


@pytest.mark.parametrize("state", ["open", "expired"])
def test_old_card_answer_when_old_row_left_behind(conn, monkeypatch, state):
    """고치기 전에 올려 옛 행이 열렸거나 이미 만료된 이슈도 답은 팀 쪽으로 간다."""
    _iid, (did,), _new = _unsettled(conn, monkeypatch)
    tracker.set_decision_state(conn, did, state)
    assert decisions.handle_answer(did, {"opt": ["1"]})[0] == 200
    old, to = _pair(conn, did)
    assert old["state"] == state and to["state"] == "answered"


@pytest.mark.parametrize("kind", ["answers", "accept-proposals"])
def test_old_page_bulk_answers_land_on_team(conn, monkeypatch, kind):
    iid, dids = _issue(conn, n=2)
    new = teampromote.promote(conn, iid)
    events = []
    monkeypatch.setattr(batch, "resume_on_decision",
                        lambda _c, i, **kw: (events.append((i, kw.get("dids"))), ("", ""))[1])
    form = ({"d": [str(d) for d in dids], **{f"d{d}_opt": "2" for d in dids}} if kind == "answers"
            else {"d": [f"{d}:1" for d in dids]})
    with LiveConsole() as c:
        code, _h, page = c.request("POST", f"/issues/{iid}/decisions/{kind}",
                                   body=urllib.parse.urlencode({"token": TOKEN, **form}, doseq=True).encode(),
                                   headers={"Content-Type": "application/x-www-form-urlencoded",
                                            "Accept": "application/json"})
    obj = json.loads(page)
    assert code == 200 and obj["ok"] == dids and obj["fail"] == [] and obj["open_left"] == 0      # 화면이 아는 옛 id 로 답한다
    tos = [_pair(conn, d)[1] for d in dids]
    assert [t["state"] for t in tos] == ["answered", "answered"]
    assert events == [(new, [t["id"] for t in tos])]


def test_old_card_defer_and_reopen(conn):
    iid, (did,) = _issue(conn)
    answered = tracker.add_decision(conn, iid, title="답한 것", body="", options=["가"])
    tracker.answer_decision(conn, answered, answer="가", answer_opt=1, by="default-auto")
    new = teampromote.promote(conn, iid)
    assert decisions.handle_defer(did, {"on": ["1"]})[0] == 200
    assert _pair(conn, did)[1]["deferred_at"]
    code, why, _loc = decisions.handle_reopen(answered, {})
    assert code == 409 and f"#{new}" in why
    assert tracker.get_decision(conn, answered)["state"] == "answered"


@pytest.mark.parametrize("notified", [True, False])
def test_sweep_carries_leftover_instead_of_confirming(conn, monkeypatch, notified):
    """이미 남은 옛 결정(20407.7 꼴) — 기한을 넘겼어도 확정도 만료도 아니고 이월이며, 팀 쪽은 그대로 열려 있다."""
    iid, dids, new = _unsettled(conn, monkeypatch, n=2)
    if notified:
        for d in dids:
            tracker.mark_decision_notified(conn, d, at="2026-12-01T00:00:00")
    assert batch.settle_closed_issue_decisions(now="2099-01-01T00:00:00") == (0, 0)
    for d in dids:
        old, to = _pair(conn, d)
        assert (old["state"], old["answer"], to["state"]) == ("carried", "", "open")
    texts = [r["text"] for r in tracker.logs(conn, iid)]
    assert not any(t.startswith(("[결정 만료]", "[기본값 적용]")) for t in texts)
    assert sum(t.startswith(teampromote.CARRIED_LOG) for t in texts) == 1


def test_settle_failure_does_not_break_promote(conn, monkeypatch):
    import sqlite3
    iid, (did,) = _issue(conn)

    def boom(*a):
        raise sqlite3.OperationalError("locked")
    with monkeypatch.context() as m:
        m.setattr(teampromote, "settle_moved", boom)
        new = teampromote.promote(conn, iid)
    assert new and _pair(conn, did)[0]["state"] == "open"
    teampromote.rescan_recent(conn)                      # 다음 바퀴가 맞춘다
    assert _pair(conn, did)[0]["state"] == "carried"


def test_open_card_keeps_old_ids_after_promote(conn):
    """올리기 전에 열어 둔 카드는 조각을 다시 받아도 고른 답을 잃지 않는다 — 팀 쪽 결정이 옛 id 로 오고, 열림 목록도 같다."""
    import talkview
    iid, dids = _issue(conn, n=2)
    teampromote.promote(conn, iid)
    code, html = talkview.render_deccard(TOKEN, iid, agents=[])
    assert code == 200 and all(f'data-did="{d}"' in html for d in dids)
    assert talkview.open_decs_attr(conn, iid) == f'data-decs="{dids[0]},{dids[1]}" '
    assert decisions.handle_answer(dids[0], {"opt": ["2"]})[0] == 200
    assert talkview.open_decs_attr(conn, iid) == f'data-decs="{dids[1]}" '
    assert decisions.handle_answer(dids[1], {"opt": ["2"]})[0] == 200
    assert talkview.render_deccard(TOKEN, iid, agents=[]) == (200, "")


def test_unjoined_console_card_is_unchanged():
    import talkview
    c = tracker.connect()
    try:
        iid = tracker.create(c, "혼자 일", size="S")
        did = tracker.add_decision(c, iid, title="고를 것", body="", options=["가", "나"])
        assert talkview._moved_rows(c, iid) is None
        assert talkview.open_decs_attr(c, iid) == f'data-decs="{did}" '
    finally:
        c.close()
