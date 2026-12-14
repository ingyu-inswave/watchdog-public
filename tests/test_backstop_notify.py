"""이슈 #20073 — 회차 백스톱에 걸려 멈추면 사람에게 알린다.

#2438 은 12회차 세션이 같은 이슈 이어가기를 백스톱에 걸린 채 쉬는 중으로 세 시간 서 있었다. 백스톱은 이슈 로그 한 줄만
남겼고(알림 없음), 이슈 머리 줄은 산 세션(쉬는 중) 갈래라 그 줄을 까닭으로 세우지 않았다. 둘을 잰다:
① 백스톱이 걸리면 「내가 할 일」 종류(`launch_blocked`) 알림이 한 번 간다 — 같은 회차 수로 다시 걸리면 되풀이하지 않는다.
② 이슈 머리 줄(쉬는 세션 갈래·띄울 차례 갈래)에 백스톱 까닭이 선다."""
import re

import issues
import next_view as nv
import notify
import tracker
from helpers import notices_to_phone

from test_next_view import (_head, _live, _ok_sessions, alive, conn)  # noqa: F401 — 픽스처 재사용


def _backstop_rows(c, iid):
    return [dict(r) for r in c.execute(
        "SELECT kind, title, url, prio, gate, dedup, refs FROM notification WHERE issue_id=? AND kind='launch_blocked'"
        " ORDER BY id", (iid,))]


def _rounds(c, iid, n):
    for _ in range(n):
        tracker.add_session(c, iid, "t", auto_next=1)
    c.commit()


def test_backstop_sends_a_todo_notification_once_per_round_count(conn):
    notices_to_phone()      # `launch_blocked` 는 기록 갈래 — 공장값 알림함만이면 dedup 앞에서 막힌다(#20415 판 2)
    iid = tracker.create(conn, "S 이슈", size="S")
    _rounds(conn, iid, issues.MAX_AUTO_CHAIN)
    line = issues.backstop_skip(conn, iid, issues.MAX_AUTO_CHAIN)
    assert line.startswith("launch-skipped: ")
    rows = _backstop_rows(conn, iid)
    assert len(rows) == 1, rows
    r = rows[0]
    assert r["kind"] == "launch_blocked" and "launch_blocked" not in notify.NOTICE_KINDS     # 「내가 할 일」 쪽
    assert notify.row_lane(r) == "alert"           # 스스로 멈춘 것은 이상 갈래(종류 기본은 기록 — 호출부가 올린다, #20415 판 3)
    assert f"#{iid}" in r["title"] and "백스톱" in r["title"]
    assert r["url"].endswith(f"/issues/{iid}") and r["prio"] >= 4
    # 같은 회차 수로 또 걸리면(머지 깨우기 재시도 등) 되풀이하지 않는다
    issues.backstop_skip(conn, iid, issues.MAX_AUTO_CHAIN)
    rows = _backstop_rows(conn, iid)
    assert [x["gate"] for x in rows][1:] == ["dedup"]
    # 사람이 한 회차를 더 띄운 뒤 그 회차가 또 걸리면 다시 알린다
    _rounds(conn, iid, 1)
    issues.backstop_skip(conn, iid, issues.MAX_AUTO_CHAIN + 1)
    rows = _backstop_rows(conn, iid)
    assert len([x for x in rows if x["gate"] != "dedup"]) == 2
    assert rows[-1]["gate"] not in ("backoff", "burst")     # 사람이 띄운 직후 또 걸려도 폰에 간다(재알림 간격·몰림에 안 막힌다)
    # 판 3 매일 점검이 세는 로그 머리는 그대로다
    assert sum(1 for r in tracker.logs(conn, iid) if r["text"].startswith(issues.BACKSTOP_TAG)) == 3


def test_backstop_on_continue_path_notifies(tmp_path, monkeypatch, conn):
    """세션이 같은 이슈 이어가기(`issue-followup`)를 부른 자리(#2438 이 걸린 길)에서도 알린다."""
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz")
    iid = tracker.create(conn, "판", body=issues.apply_scope("", "A 를 한다\n- 밖: B 는 밖"), size="M")
    _rounds(conn, iid, issues.MAX_AUTO_CHAIN)
    code, text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200 and "launch-skipped" in text
    assert len(_backstop_rows(conn, iid)) == 1


def _older_sessions(c, iid):
    """세션 행을 한 시간 앞으로 — 백스톱 줄은 그 세션이 이어가기를 부른 **뒤**에 남는다(같은 초면 까닭으로 안 친다)."""
    c.execute("UPDATE issue_session SET created=datetime(created, '-1 hour') WHERE issue_id=?", (iid,))
    c.execute("UPDATE issue_session SET created=replace(created, ' ', 'T') WHERE issue_id=?", (iid,))
    c.commit()


def _why(line):
    m = re.search(r'<p class="why">(.*?)</p>', line)
    return m.group(1) if m else ""


def test_idle_session_line_shows_the_backstop(conn, alive):  # noqa: F811
    """#2438 모양 — 쉬는 세션이 이어가기를 백스톱에 걸렸다. 머리 줄에 그 까닭이 선다."""
    a = tracker.create(conn, "쉬는 세션", size="S")
    _live(conn, alive, a, status="idle", mins=30)
    _older_sessions(conn, a)
    issues.backstop_skip(conn, a, 12)
    line, _fold = _head(conn, a)
    why = _why(line)
    assert issues.BACKSTOP_TAG in why and "발사는 관제소에서" in why, line
    assert "멈추고 다시 띄우기" in line


def test_idle_session_line_without_backstop_has_no_reason(conn, alive):  # noqa: F811
    a = tracker.create(conn, "쉬는 세션", size="S")
    _live(conn, alive, a, status="idle", mins=30)
    _older_sessions(conn, a)
    tracker.add_log(conn, a, "[재발사 차단] 산 세션이 있다")     # 쉬는 세션 갈래는 백스톱만 까닭으로 세운다
    line, _fold = _head(conn, a)
    assert _why(line) == ""


def test_backstop_line_is_an_auto_miss_reason():
    """세션이 끝난 뒤(띄울 차례 갈래)에도 백스톱 줄이 「자동 길이 띄우지 못했다」 까닭이 된다."""
    logs = [{"at": "2026-12-08T06:20:21",
             "text": f"{issues.BACKSTOP_TAG} 마지막 머지 착지 뒤 회차 12회 — 발사 안 함(발사는 관제소에서)"}]
    got = nv._miss_reason(logs, "2026-12-08T05:40:24")
    assert "자동 길이 띄우지 못했다" in got and issues.BACKSTOP_TAG in got
