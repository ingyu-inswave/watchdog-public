"""#20134 판 B Task 7 — 「일 끝남」 알림(`workspan.notify_end`·`sweep`)과 「일 아직」 한 줄(`workspan.pending_line`).

규칙은 `specs/2026-12-10-work-span-design.md` 6절 「알림」 — 사람이 청한 일(구성원 둘 이상)의 마지막 막는 것이 닫히면 한 번,
같은 처음 이슈·같은 끝 시각이면 다시 안 보내고, 다시 열렸다 끝나면 「다시 끝남」이다. 종류 `work_done` 은 요구라 폰을
울린다(승인 20134.7 답 3). 발송은 `capture_notes` 기록기로 받는다(진짜 알림 금지). 시각은 지금에서 거꾸로 잰 상대값만 쓴다."""
import datetime

import notify
import tracker
import workspan
from helpers import capture_notes


def _ts(hours=0, minutes=0):
    d = datetime.datetime.now() - datetime.timedelta(hours=hours, minutes=minutes)
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def _issue(conn, title="x", *, age=10, came_from=None, src_kind="web"):
    """`age` 시간 전에 만든 이슈 — 출처는 기본 `web`(사람이 청한 일)."""
    iid = tracker.create(conn, title, size="S")
    conn.execute("UPDATE issue SET created=?, updated=?, from_id=? WHERE id=?", (_ts(age), _ts(age), came_from, iid))
    conn.execute("UPDATE issue SET src_kind=? WHERE id=?", (src_kind, iid))
    conn.commit()
    return iid


def _launch(conn, iid, age):
    bg = f"s{iid:07d}{int(age * 60)}"
    tracker.add_session(conn, iid, "t", bg_id=bg)
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=? AND bg_id=?", (_ts(age), iid, bg))
    conn.commit()


def _close(conn, iid, age=0.0):
    stamp = _ts(age)
    conn.execute("UPDATE issue SET state='done', done_at=?, updated=? WHERE id=?", (stamp, stamp, iid))
    conn.commit()
    return stamp


def _rows(conn):
    return conn.execute("SELECT kind, title, body, url, dedup, gate, sent, issue_id FROM notification"
                        " WHERE kind='work_done' ORDER BY id").fetchall()


def _three(conn):
    """처음 a(띄운 b 가 이어 생김) + 부모 칸 자식 c — 막는 것 셋."""
    a = _issue(conn, "처음 일", age=10)
    c = tracker.create(conn, "부모 칸 자식", size="S", parent_id=a)
    b = _issue(conn, "띄운 이어", age=8, came_from=a)
    _launch(conn, b, 7)
    return a, b, c


def test_work_done_once_per_end(conn, monkeypatch):
    sent = capture_notes(monkeypatch)
    a, b, c = _three(conn)
    _close(conn, a, 3)
    _close(conn, c, 2)
    assert workspan.notify_end(conn, a) is False                 # b 가 아직 막는다
    _close(conn, b, 0.05)
    assert workspan.notify_end(conn, b) is True
    assert workspan.notify_end(conn, c) is False                 # 같은 끝 — dedup
    assert workspan.sweep(conn) == []
    rows = _rows(conn)
    assert len(rows) == 1 and len(sent) == 1
    r = rows[0]
    assert r["title"] == f"#{a} 일 끝남" and r["issue_id"] == a and r["sent"] == 1
    assert r["url"].endswith(f"/issues/{a}#lineage")
    assert r["dedup"] == f"work_done:{a}:{workspan.work_of(conn, a)['start']}"       # 다시 열림 세대 — 처음 세대는 일 시작
    assert sent[0]["tags"] == ["checkered_flag"] and sent[0]["cls"] == "check"


def test_work_done_again_after_reopen(conn, monkeypatch):
    capture_notes(monkeypatch)
    a = _issue(conn, "처음", age=10)
    b = _issue(conn, "남겨 둔 것", age=8, came_from=a)          # 안 띄웠다 — 남겨 둔 것
    _close(conn, a, 5)
    assert workspan.notify_end(conn, a) is True
    _launch(conn, b, 4)                                          # 끝난 뒤 띄움 — 다시 열림
    assert workspan.work_of(conn, a)["end"] is None
    _close(conn, b, 1)
    assert workspan.notify_end(conn, b) is True
    rows = _rows(conn)
    assert [r["title"] for r in rows] == [f"#{a} 일 끝남", f"#{a} 일 다시 끝남"]
    assert rows[1]["dedup"] == f"work_done:{a}:{workspan.work_of(conn, a)['reopen']['at']}"


def test_work_done_skips_unrequested(conn, monkeypatch):
    sent = capture_notes(monkeypatch)
    a = _issue(conn, age=10, src_kind="cli")
    _issue(conn, age=8, came_from=a)
    _close(conn, a, 1)
    assert workspan.work_of(conn, a)["end"] and not workspan.work_of(conn, a)["requested"]
    assert workspan.notify_end(conn, a) is False
    assert _rows(conn) == [] and sent == []


def test_work_done_skips_single_issue(conn, monkeypatch):
    sent = capture_notes(monkeypatch)
    a = _issue(conn, age=10)
    _close(conn, a, 1)
    assert workspan.notify_end(conn, a) is False
    assert workspan.sweep(conn) == []
    assert _rows(conn) == [] and sent == []


def test_work_done_body_words(conn):
    a, b, c = _three(conn)
    _close(conn, a, 3)
    _close(conn, b, 1)
    _close(conn, c, 2)
    w = workspan.work_of(conn, a)
    s = w["start"]
    assert workspan.done_body(w) == f"처음 일 — {s[5:10]} {s[11:16]} 시작, 이슈 3건이 모두 닫혔다(마지막 #{b})"
    _issue(conn, "남겨 둔 것", age=6, came_from=a)              # 안 띄운 이어 — 열린 채라 수에서 빠진다
    w = workspan.work_of(conn, a)
    assert w["size"] == 4 and w["end"] and len(w["left"]) == 1
    assert workspan.done_body(w) == f"처음 일 — {s[5:10]} {s[11:16]} 시작, 이슈 3건이 모두 닫혔다(마지막 #{b})"


def test_work_done_reaches_phone():
    """요구 종류다 — 통지면 폰에 안 가고 배지에도 안 남는다(승인 20134.7 답 3). 결과 갈래라 공장값은 조용히 폰에
    간다(#20415 판 2 — 옛 「중요도대로」 빈 값을 갈음, 알림함만이 아니다)."""
    assert "work_done" in notify.KINDS
    assert notify.is_notice("work_done") is False
    assert notify.lane_of("work_done") == "result"
    assert notify.deliver_of("work_done", {"phone_notice": "hold"}) == "quiet"
    assert notify.phone_class("work_done", 3, explicit="", reply=False) == "check"


def test_pending_line(conn):
    a = _issue(conn, age=10)
    b = _issue(conn, age=8, came_from=a)
    _launch(conn, b, 7)
    w = workspan.work_of(conn, a)
    assert workspan.pending_line(w, a) == f"일 아직 — 막는 것 #{b}. 일이 끝나면 따로 알린다."
    assert workspan.pending_line(w, b) == f"일 아직 — 막는 것 #{a}. 일이 끝나면 따로 알린다."
    d = _issue(conn, age=6, came_from=a)
    _launch(conn, d, 5)
    w = workspan.work_of(conn, a)
    assert workspan.pending_line(w, a) == f"일 아직 — 막는 것 #{b}(외 1건). 일이 끝나면 따로 알린다."
    _close(conn, b, 1)
    _close(conn, d, 1)
    assert workspan.pending_line(workspan.work_of(conn, a), a) == ""      # 자신뿐
    assert workspan.pending_line(None, a) == "" and workspan.pending_line({"error": "x"}, a) == ""
    x = _issue(conn, age=10, src_kind="cli")                     # 사람이 청하지 않은 일 — 일 끝남이 안 오니 약속도 없다
    y = _issue(conn, age=8, came_from=x)
    _launch(conn, y, 7)
    w = workspan.work_of(conn, x)
    assert w["blocking"] == [x, y] and not w["requested"]
    assert workspan.pending_line(w, x) == ""


def test_sweep_catches_close_outside_handler(conn, monkeypatch):
    capture_notes(monkeypatch)
    a = _issue(conn, "처음", age=10)
    b = _issue(conn, age=8, came_from=a)
    _launch(conn, b, 7)
    _close(conn, a, 3)
    tracker.update(conn, b, state="done")                        # 닫기 처리기 밖의 닫기
    lines = workspan.sweep(conn)
    assert len(lines) == 1 and f"#{a}" in lines[0]
    assert workspan.sweep(conn) == []                            # 다음 회차 — 같은 끝
    assert [r["title"] for r in _rows(conn)] == [f"#{a} 일 끝남"]


def test_sweep_skips_work_that_ended_before_the_window(conn, monkeypatch):
    """오래전에 끝난 일의 남겨 둔 것을 지금 닫아도 「일 끝남」이 늦게 가지 않는다."""
    sent = capture_notes(monkeypatch)
    a = _issue(conn, age=10)
    b = _issue(conn, age=8, came_from=a)                         # 남겨 둔 것
    _close(conn, a, 5)
    _close(conn, b, 0.05)
    assert workspan.sweep(conn) == [] and sent == []


def test_report_done_body_leads_with_pending_line(conn, monkeypatch):
    """결과 리포트 알림은 본문 첫 줄에만 「일 아직」 문장을 넣는다 — 막는 것이 자신뿐이거나 일 계산이 터지면 지금 본문 그대로다."""
    import console
    a = _issue(conn, age=10)
    b = _issue(conn, age=8, came_from=a)
    _launch(conn, b, 7)
    body = console.Handler._report_done_body(a, "리포트 본문")
    first, rest = body.split("\n", 1)
    assert first == f"일 아직 — 막는 것 #{b}. 일이 끝나면 따로 알린다." and rest.endswith("리포트 본문")
    # 구성원 b 의 리포트에는 안 붙는다(판단 48 — 처음 이슈 리포트만). a 가 열려 막고 있어도 그렇다
    assert not console.Handler._report_done_body(b, "구성원 리포트").startswith("일 아직")
    lone = _issue(conn, age=5)
    assert not console.Handler._report_done_body(lone, "혼자").startswith("일 아직")

    def boom(*a, **kw):
        raise RuntimeError("일 층 고장")
    monkeypatch.setattr(workspan, "work_of", boom)
    assert not console.Handler._report_done_body(a, "리포트 본문").startswith("일 아직")


def test_repair_session_after_close_does_not_ring_twice(conn, monkeypatch):
    """닫힌 막는 것에 나중에 붙은 수리 세션(`origin='repair'`)이 닫힌 때를 늦춰 끝이 움직여도 「일 끝남」은 한 번이다 —
    dedup 열쇠가 끝 시각이 아니라 다시 열림 세대다(사본 실측: 끝이 창 안에서 움직인 대상 일 8건)."""
    import issues
    capture_notes(monkeypatch)
    a = _issue(conn, "처음", age=10)
    b = _issue(conn, age=8, came_from=a)
    _launch(conn, b, 7)
    _close(conn, a, 3)
    conn.execute("INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)", (b, "결과", 1, _ts(1)))
    conn.commit()
    code, _out = issues.handle_close_api(b, "끝", end="완료")
    assert code == 200 and len(_rows(conn)) == 1
    closed = _ts(minutes=10)                                     # 닫힘을 10분 앞으로 — 수리 세션이 그 뒤·창 안에 서게
    conn.execute("UPDATE issue SET done_at=?, updated=? WHERE id=?", (closed, closed, b))
    tracker.add_session(conn, b, "t", bg_id="rpr12345-aaaa", origin="repair")
    later = _ts(minutes=5)
    conn.execute("UPDATE issue_session SET created=? WHERE bg_id='rpr12345-aaaa'", (later,))
    conn.commit()
    w = workspan.work_of(conn, a)
    assert w["end"] == later and w["reopen"] is None              # 끝은 움직였고 다시 열림은 아니다
    assert workspan.sweep(conn) == []                            # 끝이 창 안에서 움직였어도 같은 세대
    assert len(_rows(conn)) == 1
