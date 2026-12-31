"""이 일 지켜보기(이슈 #20791) — 글 만들기 `face` 와 켜기·끄기·되돌리기·다시 켜기."""
import datetime as dt
import threading

import pytest

import defaults
import livewatch
import tracker
from livewatch import Facts, face

NOW = dt.datetime(2026, 12, 31, 9, 50, 0)


def at(hm):
    h, m = hm.split(":")
    return NOW.replace(hour=int(h), minute=int(m))


@pytest.fixture
def conn(tmp_path):
    c = tracker.connect(tmp_path / "t.db")
    yield c
    c.close()


def later(sec):
    return NOW + dt.timedelta(seconds=sec)


def ons(conn):
    return [r["issue_id"] for r in conn.execute("SELECT issue_id FROM live_watch WHERE state='on'")]


def row(conn, wid):
    return conn.execute("SELECT * FROM live_watch WHERE id=?", (wid,)).fetchone()


# ── face: decisions.md 4절 표 ──────────────────────────────────────────

STOP = ("stop", "그만 지켜보기")
N = "#20870 보내기 단추"

# 이름, (mood, step, 그 밖의 재료), 제목, 둘째 줄, 칩, 색, step, 단추, ends
TABLE = [
    ("설계", ("design", 1, dict(event="커밋", event_at=at("08:55"))),
     "설계 중 · 구현, 확인, 머지 남음", f"08:55 커밋 · {N}", "설계", "on", 1, STOP, False),
    ("구현", ("build", 2, dict(event="커밋", event_at=at("09:44"))),
     "구현 중 · 확인, 머지 남음", f"09:44 커밋 · {N}", "구현", "on", 2, STOP, False),
    ("확인", ("check", 3, dict(event="커밋", event_at=at("10:16"))),
     "확인 중 · 머지 남음", f"10:16 커밋 · {N}", "확인", "on", 3, STOP, False),
    ("머지", ("merge", 4, dict(event="머지 요청", event_at=at("10:30"))),
     "머지 중 · 이것만 남음", f"10:30 머지 요청 · {N}", "머지", "on", 4, STOP, False),
    ("머지가 짐", ("repair", 4, dict(event="시험이 짐", event_at=at("10:34"))),
     "머지 중 · 시험이 져서 고치는 중", f"10:34 시험이 짐 · {N}", "머지", "ask", 4, STOP, False),
    ("답 필요", ("ask", 2, dict(event="결정 1건", event_at=at("08:56"))),
     "답을 기다린다 · 구현에서", f"08:56 결정 1건 · {N}", "답 필요", "ask", 2, STOP, False),
    ("멈춤", ("stuck", 2, dict(event="세션이 끝남, 다시 띄울 차례", event_at=at("09:54"))),
     "멈췄다 · 구현에서", f"09:54 세션이 끝남, 다시 띄울 차례 · {N}", "멈춤", "bad", 2, STOP, False),
    ("멈춤(때 없음)", ("stuck", 2, dict(event="세션이 도는 PC 가 안 닿는다")),
     "멈췄다 · 구현에서", f"세션이 도는 PC 가 안 닿는다 · {N}", "멈춤", "bad", 2, STOP, False),
    ("쉬는 중", ("rest", 2, dict(event="계정 한도", event_at=at("09:54"), resume_at=at("12:00"))),
     "쉬는 중 · 12:00에 이어 간다", f"09:54 계정 한도 · {N}", "쉬는 중", "rest", 2, STOP, False),
    ("쉬는 중(때 모름)", ("rest", 2, dict(event="계정 한도", event_at=at("09:54"))),
     "쉬는 중 · 저절로 이어 간다", f"09:54 계정 한도 · {N}", "쉬는 중", "rest", 2, STOP, False),
    ("단계 모름", ("none", 0, dict(event="세션을 띄움", event_at=at("08:49"))),
     "일하는 중 · 단계를 아직 모른다", f"08:49 세션을 띄움 · {N}", "일 중", "on", 0, STOP, False),
    ("끝", ("landed", 4, dict(took_min=104, shipped=False)),
     "끝났다 · 머지까지 마침", f"1시간 44분 걸림 · 반영은 다음 배포 · {N}", "", "on", 5, ("", ""), True),
    ("끝(반영됨)", ("landed", 4, dict(took_min=104)),
     "끝났다 · 머지까지 마침", f"1시간 44분 걸림 · {N}", "", "on", 5, ("", ""), True),
    ("머지 없이 끝", ("nomerge", 2, dict(took_min=44)),
     "끝났다 · 머지할 것 없음", f"44분 걸림 · {N}", "", "on", 5, ("", ""), True),
    ("인계로 끝", ("handoff", 2, dict(took_min=104, next_id=20853)),
     "끝났다 · 남은 일은 다른 이슈로", f"1시간 44분 걸림 · #20853으로 이어짐 · {N}", "", "on", 5, ("", ""), True),
    ("안 하고 닫음", ("dropped", 2, dict(event="닫힘", event_at=at("10:34"))),
     "닫혔다 · 구현까지 하고 접음", f"10:34 닫힘 · {N}", "", "rest", 0, ("", ""), True),
    ("시간 다 됨", ("over", 2, dict(hours=12)),
     "시간이 다 됐다 · 일은 구현 중", f"12시간 지켜봄 · {N}", "", "rest", 0, ("more", "12시간 더"), True),
]


@pytest.mark.parametrize("case", TABLE, ids=[c[0] for c in TABLE])
def test_face_table(case):
    _, (mood, step, kw), title, body, chip, tone, out_step, act, ends = case
    f = face(Facts(20870, "보내기 단추", mood, step, **kw))
    assert (f.title, f.body, f.chip, f.tone, f.step, (f.act, f.act_t), f.ends) == (
        title, body, chip, tone, out_step, act, ends)
    assert f.mood == mood and len(f.chip) < 7 and f.acts == ()


def test_build_face():
    f = face(Facts(20870, "보내기 단추", "build", 2, event="커밋", event_at=at("09:44")))
    assert (f.title, f.body, f.chip, f.step, f.tone, f.act_t, f.ends) == (
        "구현 중 · 확인, 머지 남음", "09:44 커밋 · #20870 보내기 단추", "구현", 2, "on", "그만 지켜보기", False)


def test_ask_face_has_answer_button():
    f = face(Facts(7, "일", "ask", 2, event="결정 1건", event_at=at("08:56"), ask_url="/issues/7?dec=3"))
    assert f.title == "답을 기다린다 · 구현에서" and f.acts == (("답하기", "/issues/7?dec=3"),) and f.tone == "ask"


def test_pan_goes_first():
    f = face(Facts(7, "일", "build", 2, event="커밋", event_at=at("09:44"), pan=(2, 5)))
    assert f.body.startswith("판 2/5 · 09:44 커밋")
    assert not face(Facts(7, "일", "build", 2, pan=(1, 1))).body.startswith("판")


@pytest.mark.parametrize("mood", ["landed", "nomerge", "handoff", "dropped"])
def test_report_button_only_at_ends(mood):
    want = () if mood == "dropped" else (("리포트 보기", "/issues/7/report/31"),)
    assert face(Facts(7, "일", mood, 2, report=31)).acts == want
    assert face(Facts(7, "일", mood, 2)).acts == ()


@pytest.mark.parametrize("mood", ["ask", "stuck"])
def test_no_stage_drops_where(mood):
    assert face(Facts(7, "일", mood, 0)).title in ("답을 기다린다", "멈췄다")


def test_dropped_and_over_without_stage():
    assert face(Facts(7, "일", "dropped", 0)).title == "닫혔다 · 접음"
    assert face(Facts(7, "일", "over", 0)).title == "시간이 다 됐다"


def test_none_with_inherited_step_reads_as_that_step():
    f = face(Facts(7, "일", "none", 2))
    assert (f.title, f.chip, f.step, f.mood) == ("구현 중 · 확인, 머지 남음", "구현", 2, "none")


@pytest.mark.parametrize("mood,step,word", [
    ("design", 1, "설계 중"), ("build", 2, "구현 중"), ("check", 3, "확인 중"), ("merge", 4, "머지 중"),
    ("repair", 4, "머지 중"), ("ask", 2, "답 필요"), ("stuck", 2, "멈춤"), ("rest", 2, "쉬는 중"),
    ("none", 0, "일하는 중"), ("landed", 4, ""), ("over", 2, "")])
def test_word(mood, step, word):
    assert face(Facts(7, "일", mood, step)).word == word


@pytest.mark.parametrize("mins,text", [(0, "1분"), (60, "1시간"), (125, "2시간 5분")])
def test_took_text(mins, text):
    assert face(Facts(7, "일", "nomerge", 2, took_min=mins)).body == f"{text} 걸림 · #7 일"


@pytest.mark.parametrize("n,josa", [(20853, "으로"), (20851, "로"), (20850, "으로"), (20852, "로")])
def test_next_issue_josa(n, josa):
    assert f"#{n}{josa} 이어짐" in face(Facts(7, "일", "handoff", 2, next_id=n)).body


# ── 켜고 끄기 ──────────────────────────────────────────────────────────

def test_start_writes_row(conn):
    got = livewatch.start(conn, 7, NOW)
    r = livewatch.current(conn)
    assert got == {"id": r["id"], "swapped": 0}
    assert (r["issue_id"], r["began"], r["until"]) == (7, "2026-12-31T09:50:00", "2026-12-31T21:50:00")
    assert livewatch.of_issue(conn, 7)["id"] == r["id"] and livewatch.of_issue(conn, 8) is None


def test_start_again_keeps_row(conn):
    a = livewatch.start(conn, 7, NOW)
    b = livewatch.start(conn, 7, later(100))
    assert b == {"id": a["id"], "swapped": 0} and livewatch.current(conn)["until"] == "2026-12-31T21:50:00"


def test_only_one_on(conn):
    a = livewatch.start(conn, 7, NOW)
    b = livewatch.start(conn, 8, NOW)
    assert b["swapped"] == 7 and ons(conn) == [8]
    old = row(conn, a["id"])
    assert (old["state"], old["why"]) == ("off", "swap") and row(conn, b["id"])["prev"] == a["id"]


@pytest.mark.parametrize("hours", ["4", "8", "12", "24"])
def test_hours_setting(conn, hours):
    defaults.put(conn, "watch.hours", hours)
    livewatch.start(conn, 7, NOW)
    assert livewatch.current(conn)["until"] == (NOW + dt.timedelta(hours=int(hours))).isoformat()


def test_setting_defaults(conn):
    assert defaults.get(conn, "watch.hours") == "12" and defaults.get(conn, "watch.end_ring") == "ring"


def test_end_ring_setting(conn):
    assert livewatch.end_rings(conn) is True
    defaults.put(conn, "watch.end_ring", "quiet")
    assert livewatch.end_rings(conn) is False


def test_stop(conn):
    a = livewatch.start(conn, 7, NOW)
    assert livewatch.stop(conn, iid=8, why="page", now=NOW) is False
    assert livewatch.stop(conn, wid=a["id"] + 1, why="phone", now=NOW) is False
    assert livewatch.stop(conn, why="page", now=NOW) is False
    assert livewatch.stop(conn, wid=a["id"], why="phone", now=later(5)) is True
    r = row(conn, a["id"])
    assert (r["state"], r["why"], r["ended"]) == ("off", "phone", "2026-12-31T09:50:05")
    assert livewatch.stop(conn, wid=a["id"], why="phone", now=NOW) is False and livewatch.current(conn) is None


def test_undo_swap_brings_back_first(conn):
    livewatch.start(conn, 7, NOW)
    until = livewatch.current(conn)["until"]
    conn.execute("UPDATE live_watch SET mood='build', since='x', step=2, sent_print='p', sent_at='y'")
    conn.commit()
    livewatch.start(conn, 8, later(5))
    got = livewatch.undo(conn, 8, later(10))
    r = livewatch.current(conn)
    assert got == {"id": r["id"], "on": 7}
    assert (r["issue_id"], r["until"], r["mood"], r["since"], r["step"], r["sent_print"]) == (
        7, until, "build", "x", 2, "")
    assert livewatch.of_issue(conn, 8) is None


def test_undo_start_turns_off(conn):
    livewatch.start(conn, 7, NOW)
    assert livewatch.undo(conn, 7, later(10)) == {"id": 0, "on": 0}
    assert livewatch.current(conn) is None


def test_undo_stop_brings_back(conn):
    a = livewatch.start(conn, 7, NOW)
    livewatch.stop(conn, iid=7, why="page", now=later(100))
    got = livewatch.undo(conn, 7, later(160))
    r = livewatch.current(conn)
    assert got == {"id": r["id"], "on": 7} and r["id"] != a["id"] and r["until"] == "2026-12-31T21:50:00"


def test_second_undo_does_nothing(conn):
    """되돌리기를 두 번 눌러도(두 번 닿아도) 다시 안 뒤집힌다 — 켜기, 끄기, 바꾸기 셋 다."""
    livewatch.start(conn, 7, NOW)
    assert livewatch.undo(conn, 7, later(2))["on"] == 0
    assert livewatch.undo(conn, 7, later(3)) is None and ons(conn) == []

    livewatch.start(conn, 7, later(100))
    livewatch.stop(conn, iid=7, why="page", now=later(200))
    assert livewatch.undo(conn, 7, later(202))["on"] == 7
    assert livewatch.undo(conn, 7, later(203)) is None and ons(conn) == [7]

    livewatch.start(conn, 8, later(300))
    assert livewatch.undo(conn, 8, later(302))["on"] == 7
    assert livewatch.undo(conn, 8, later(303)) is None and ons(conn) == [7]
    assert livewatch.undo(conn, 7, later(304)) is None and ons(conn) == [7]


def test_revived_watch_can_be_stopped_and_undone(conn):
    livewatch.start(conn, 7, NOW)
    livewatch.stop(conn, iid=7, why="page", now=later(5))
    livewatch.undo(conn, 7, later(6))
    livewatch.stop(conn, iid=7, why="page", now=later(8))
    assert livewatch.undo(conn, 7, later(9))["on"] == 7


def test_undo_too_late(conn):
    livewatch.start(conn, 7, NOW)
    assert livewatch.undo(conn, 7, later(61)) is None and ons(conn) == [7]
    livewatch.stop(conn, iid=7, why="page", now=later(100))
    assert livewatch.undo(conn, 7, later(161)) is None and ons(conn) == []


def test_undo_only_page_stop(conn):
    livewatch.start(conn, 7, NOW)
    livewatch.stop(conn, iid=7, why="phone", now=NOW)
    assert livewatch.undo(conn, 7, later(1)) is None and ons(conn) == []
    assert livewatch.undo(conn, 99, NOW) is None


def test_undo_stop_leaves_newer_watch(conn):
    livewatch.start(conn, 7, NOW)
    livewatch.stop(conn, iid=7, why="page", now=NOW)
    livewatch.start(conn, 8, later(5))
    assert livewatch.undo(conn, 7, later(8)) is None and ons(conn) == [8]


def test_more_only_when_over(conn):
    a = livewatch.start(conn, 7, NOW)
    assert livewatch.more(conn, a["id"], NOW) is False      # on
    conn.execute("UPDATE live_watch SET state='over', why='time', rang_at='r', sent_print='p', sent_at='s', tries=2")
    conn.commit()
    later_ = NOW + dt.timedelta(hours=13)
    assert livewatch.more(conn, a["id"] + 1, later_) is False
    assert livewatch.more(conn, a["id"], later_) is True
    r = livewatch.current(conn)
    assert (r["id"], r["until"], r["why"], r["rang_at"], r["sent_print"], r["tries"]) == (
        a["id"], (later_ + dt.timedelta(hours=12)).isoformat(), "", "", "", 0)


def test_undo_after_more_leaves_old_issue_alone(conn):
    livewatch.start(conn, 7, NOW)
    b = livewatch.start(conn, 8, later(5))
    conn.execute("UPDATE live_watch SET state='over' WHERE id=?", (b["id"],))
    conn.commit()
    # 밀려난 #7 의 때가 아직 안 지났어도 「12시간 더」의 되돌리기가 #7 을 되살리지 않는다
    assert livewatch.more(conn, b["id"], later(600)) is True
    livewatch.undo(conn, 8, later(605))
    assert 7 not in ons(conn)


def test_two_starts_overlap(tmp_path, monkeypatch):
    """한 연결이 `on` 을 읽은 뒤 적기 전에 다른 연결이 켜도 둘 다 성공하고 나중 것 하나만 남는다(`_lock` 이 줄을 세운다)."""
    path, real, other, errs = tmp_path / "t.db", livewatch.current, [], []
    a = tracker.connect(path)

    def second():
        b = tracker.connect(path)
        try:
            livewatch.start(b, 8, NOW)
        except Exception as e:  # noqa: BLE001 — 스레드의 실패를 본 스레드가 본다
            errs.append(e)
        finally:
            b.close()

    def slow_current(conn):
        got = real(conn)
        if conn is a and not other:
            other.append(threading.Thread(target=second))
            other[0].start()
            other[0].join(0.5)          # 잠금이 없으면 이 사이에 둘째가 끝까지 간다
        return got

    monkeypatch.setattr(livewatch, "current", slow_current)
    livewatch.start(a, 7, NOW)
    other[0].join(30)
    assert errs == [] and ons(a) == [8]
    a.close()


def test_more_refused_when_other_on(conn):
    a = livewatch.start(conn, 7, NOW)
    conn.execute("UPDATE live_watch SET state='over'")
    conn.commit()
    livewatch.start(conn, 8, NOW)
    assert livewatch.more(conn, a["id"], NOW) is False and ons(conn) == [8]


def test_one_on_index(conn):
    livewatch.start(conn, 7, NOW)
    with pytest.raises(Exception, match="UNIQUE"):
        conn.execute("INSERT INTO live_watch(issue_id, began, until, state) VALUES(8, 'a', 'b', 'on')")
