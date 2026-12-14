"""자체 점검의 「받은 곳 모르는 인계」(이슈 #20416) — 끝난 이슈가 막힘으로 서는 갈래가 생기면 한 번, 풀리면 한 번."""
import selfcheck
import tracker
from helpers import capture_notes, new_issue, notices_to_phone

NOW = 2_000_000
TODAY = "2026-12-14"


def _lost(conn, text="[인계] 어디로 갔는지 안 적음"):
    iid = new_issue(conn, "넘긴 이슈")
    tracker.add_log(conn, iid, text)
    conn.execute("UPDATE issue SET state='done', end_kind='인계', done_at='2026-12-14T09:00:00' WHERE id=?", (iid,))
    conn.commit()
    return iid


def test_handoff_result_names_first_and_count():
    assert selfcheck.handoff_result([])["ok"] is True
    res = selfcheck.handoff_result([7, 9])
    assert res["ok"] is False and res["say"]["fail"].endswith("#7 외 1") and "--to 사람" in res["detail"]


def test_handoff_round_rings_once_then_recovers(conn, monkeypatch):
    notes = capture_notes(monkeypatch)
    notices_to_phone()
    st = {}
    rnd = lambda at: selfcheck.handoff_round(st, at, selfcheck._handoff_ids(TODAY))
    assert rnd(NOW)["ok"] is True and notes == []                                     # 첫 관찰이 정상이면 조용
    iid = _lost(conn)
    rnd(NOW + 300)
    rnd(NOW + 600)                                                                    # 그대로면 조용
    assert selfcheck.handoff_round(st, NOW + 700, None) is None                       # 못 잰 회차는 관찰 없음
    tracker.add_log(conn, iid, "[인계] (사람 몫으로 넘김)")
    rnd(NOW + 900)
    assert [n["title"] for n in notes] == [f"이상 · #{iid} 넘긴 이슈",      # 꼴 손질(판 3) — 옛 제목 글은 본문 요지로 갔다
                                          "기록 · 받은 곳 모르는 인계가 없어졌다"]
    assert notes[0]["url"].endswith(f"/issues/{iid}")
