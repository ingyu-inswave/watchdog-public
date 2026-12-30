"""#1963 판 2 Task 4 — 저녁 알림의 위임 처분 몫과 아침 풀기(설계 6.3·6.4·6.7, 둘로 나눈 것은 #20794).

하루 한 번 지난 「보낸」 알림 뒤의 위임 처분·거절·되돌림을 센 값으로 알림 하나에 싣는다. 보낸 경우에만 보류 중인
위임 이슈에 `[위임 보고]` 를 찍고, 보고 줄의 날짜가 오늘보다 앞선 이슈만 아침 작업이 두 표식을 떼어 푼다. 게이트에
막혀 못 보낸 날은 아무것도 찍지 않고 창(`dispose.last_digest` 의 `at`)도 그대로 둔다."""
import datetime
import json
import re

import pytest

import batch
import config
import disposition
import notifications
import notify
import tracker
from helpers import capture_notes

F = {"title": "로그 줄 오타", "body": "재현: 로그 한 줄", "why": "판 밖", "size": "S"}


@pytest.fixture(autouse=True)
def _clock_and_src(monkeypatch):
    """제품과 시험(`_t`)이 오늘 12:00 에 멈춘 한 시계를 읽는다 — 자정 앞뒤에 돌아도 몇 분 뒤가 다음 날이 되지 않는다(#20138)."""
    noon = datetime.date.today().isoformat() + "T12:00:00"
    monkeypatch.setattr(tracker, "_now", lambda: noon)
    monkeypatch.setattr(tracker, "today_str", lambda: noon[:10])
    tracker.clear_src()
    yield
    tracker.clear_src()


def _t(days=0, minutes=0):
    """멈춘 시계에서 민 `tracker._now()` 꼴 시각 — 로그 줄 `at` 도 그 시계로 찍힌다."""
    d = datetime.datetime.fromisoformat(tracker._now()) + datetime.timedelta(days=days, minutes=minutes)
    return d.strftime("%Y-%m-%dT%H:%M:%S")


class Emit:
    """`notify.emit_detail` 대역 — 부름을 모으고 정한 값을 돌려준다."""

    def __init__(self, ret=(True, "")):
        self.ret, self.calls = ret, []

    def __call__(self, kind, title, **kw):
        self.calls.append((kind, title, kw))
        return self.ret


def _act(conn, ob, kind, title, **extra):
    fields = dict(F, title=title, **extra)
    code, text = disposition.act(conn, kind, ob.iid, fields, ob.sid, agents=ob.agents, bin_="/wd/bin")
    return code, text


def _register(conn, ob, title):
    code, text = _act(conn, ob, "등록만", title)
    assert code == 200, text
    return int(re.search(r"등록만 #(\d+)", text).group(1))


def _reports(conn, iid=None):
    sql = "SELECT issue_id, text FROM issue_log WHERE text LIKE '[위임 보고]%'"
    rows = conn.execute(sql + (" AND issue_id=?" if iid else ""), (iid,) if iid else ()).fetchall()
    return [(r["issue_id"], r["text"]) for r in rows]


def _tags(conn, iid):
    return set((tracker.get(conn, iid)["tags"] or "").split(","))


def _last(conn):
    return json.loads(tracker.setting_get(conn, "dispose.last_digest") or "{}")


def test_digest_counts_by_kind_and_refusal_key(conn, origin_bound):
    _register(conn, origin_bound, "가 오타")
    assert _act(conn, origin_bound, "기록만", "나 관찰")[0] == 200
    assert _act(conn, origin_bound, "이어서", "다 한 줄")[0] == 200
    assert _act(conn, origin_bound, "등록만", "운영 설정 삭제")[0] == 409            # 위험
    assert _act(conn, origin_bound, "등록만", "가 오타")[0] == 409                  # 같은 일
    assert _act(conn, origin_bound, "이어서", "큰 일", size="M")[0] == 409          # 크기
    # 판 3 의 효과 줄 — 출처 dispose 로만 센다. 같은 줄머리를 cli 로 흉내 낸 것은 안 센다.
    tracker.add_log(conn, origin_bound.iid, "[위임 처분] 자가 승인 안3 → #9 「x」", src=("dispose", "자가 승인"))
    tracker.add_log(conn, origin_bound.iid, "[위임 처분] 등록만 #99 「흉내」", src=("cli", "issue-log"))
    d = disposition.digest(conn, _t(minutes=-5), _t())
    assert d["counts"] == {"이어서": 1, "등록만": 1, "기록만": 1, "자가 승인": 1}
    assert d["rejected"] == {"위험": 1, "같은 일": 1, "크기": 1}
    assert d["reversed"] == 0
    lines = d["body"].splitlines()
    assert lines[0] == "등록만 1 · 기록만 1 · 이어서 1 · 자가 승인 1"
    assert lines[1].startswith("거절 3(") and "위험 1" in lines[1] and "같은 일 1" in lines[1]
    assert lines[1].endswith("· 되돌림 0 · 풀림 0")
    assert any(f"#{origin_bound.iid} 등록만 #" in ln and "가 오타" in ln for ln in lines[2:])
    assert not any("흉내" in ln for ln in lines)
    # 창 밖(since 뒤로 민 경우)은 안 센다
    later = disposition.digest(conn, _t(minutes=5), _t(minutes=6))
    assert sum(later["counts"].values()) == 0 and later["rejected"] == {}


def test_sent_marks_held_issues_reported_once(conn, origin_bound):
    new = _register(conn, origin_bound, "가 오타")
    emit = Emit()
    ok, line = disposition.run_digest(conn, _t(), emit=emit)
    assert ok and line.endswith("· 보냄"), line
    today = _t()[:10]
    assert _reports(conn) == [(new, f"[위임 보고] {today} 「세션이 정한 것」 알림에 실었다")]
    kind, _title, kw = emit.calls[0]
    assert kind == "dispose" and kw["prio"] == 3 and kw["dedup"] == f"settled-{today}"
    assert kw["dedup_sent_only"] is True
    assert _last(conn)["sent"] is True
    # 같은 날 다시(새 처분이 있어 보낸다) — 이미 보고한 이슈를 다시 보고하지 않는다
    assert _act(conn, origin_bound, "기록만", "나 관찰")[0] == 200
    ok, _line = disposition.run_digest(conn, _t(minutes=1), emit=Emit())
    assert ok
    assert len(_reports(conn, new)) == 1
    assert {tracker.NO_LAUNCH_TAG, disposition.HOLD_TAG} <= _tags(conn, new)


def test_release_happens_on_a_later_day_only(conn, origin_bound):
    new = _register(conn, origin_bound, "가 오타")
    assert disposition.run_digest(conn, _t(), emit=Emit())[0]
    assert {tracker.NO_LAUNCH_TAG, disposition.HOLD_TAG} <= _tags(conn, new)
    ok, line = disposition.run_release(conn, _t(days=1))
    assert ok and "풀림 1" in line, line
    assert not ({tracker.NO_LAUNCH_TAG, disposition.HOLD_TAG} & _tags(conn, new))
    texts = [r["text"] for r in tracker.logs(conn, new)]
    assert "[위임 풀림] 저녁에 보고하고 하루가 지나 보통 재고로 돌린다" in texts
    # 다시 돌아도 두 번 풀지 않는다
    assert disposition.release(conn, _t(days=2)) == []


def test_release_skips_closed_issue(conn, origin_bound):
    """판 1 Minor(Task 4) — 사람이 이미 닫은 위임 이슈에는 `[위임 풀림]` 을 남기지 않는다."""
    new = _register(conn, origin_bound, "가 오타")
    assert disposition.run_digest(conn, _t(), emit=Emit())[0]
    tracker.update(conn, new, state="done", end_kind="완료")
    assert disposition.release(conn, _t(days=1)) == []
    assert not any(r["text"].startswith("[위임 풀림]") for r in tracker.logs(conn, new))


def test_rerun_same_day_does_not_release(conn, origin_bound):
    """Review Focus 1 — 배치 화면 「지금 실행」으로 같은 날 다시 돌아도 몇 분 전에 보고한 이슈를 풀지 않는다."""
    new = _register(conn, origin_bound, "가 오타")
    assert disposition.run_digest(conn, _t(), emit=Emit())[0]
    ok, line = disposition.run_release(conn, _t(minutes=3))
    assert ok and "풀림 0" in line, line
    assert disposition.release(conn, _t(minutes=4)) == []
    assert {tracker.NO_LAUNCH_TAG, disposition.HOLD_TAG} <= _tags(conn, new)


def test_blocked_send_keeps_window_and_marks_nothing(conn, origin_bound):
    """Review Focus 2 — 음소거·최소 중요도·조용시간으로 막힌 날은 「보고됨」도 풀기도 없고, 다음 실행이 다시 싣는다."""
    new = _register(conn, origin_bound, "가 오타")
    ok, line = disposition.run_digest(conn, _t(), emit=lambda *a, **k: (False, "mute"))
    assert ok and "못 보냄(mute)" in line
    assert not conn.execute("SELECT 1 FROM issue_log WHERE text LIKE '[위임 보고]%'").fetchone()
    last = _last(conn)
    assert last["sent"] is False and last["gate"] == "mute"
    # 다음 날 실행 — 풀지 않고(보고된 적 없다), 앞 실행의 효과 줄을 그대로 싣는다
    emit = Emit()
    ok, line = disposition.run_digest(conn, _t(days=1), emit=emit)
    assert ok and line.endswith("· 보냄") and "풀림 0" in line
    body = emit.calls[0][2]["body"]
    assert body.splitlines()[0].startswith("등록만 1 ")
    assert f"등록만 #{new}" in body
    assert len(_reports(conn, new)) == 1
    assert {tracker.NO_LAUNCH_TAG, disposition.HOLD_TAG} <= _tags(conn, new)


def test_blocked_send_keeps_previous_window_start(conn, origin_bound):
    """막힌 실행은 앞서 보낸 시각(`at`)을 그대로 둔다 — 덮으면 그 사이 처분이 다음 요약에서 빠진다."""
    _register(conn, origin_bound, "가 오타")
    first = _t(minutes=-1)
    assert disposition.run_digest(conn, first, emit=Emit())[0]
    assert _last(conn)["at"] == first
    assert _act(conn, origin_bound, "기록만", "나 관찰")[0] == 200
    assert disposition.run_digest(conn, _t(days=1), emit=lambda *a, **k: (False, "quiet"))[0]
    assert _last(conn)["at"] == first
    emit = Emit()
    assert disposition.run_digest(conn, _t(days=2), emit=emit)[0]
    assert "기록만 1" in emit.calls[0][2]["body"].splitlines()[0]


def test_send_failure_is_a_red_run(conn, origin_bound):
    new = _register(conn, origin_bound, "가 오타")
    ok, line = disposition.run_digest(conn, _t(), emit=lambda *a, **k: (False, ""))
    assert not ok and "발송 실패" in line
    assert _reports(conn, new) == []
    assert _last(conn)["sent"] is False and _last(conn)["gate"] == ""


def test_reversal_counts_manual_launch_and_early_drop_only(conn, origin_bound):
    launched = _register(conn, origin_bound, "가 손으로 띄움")
    dropped = _register(conn, origin_bound, "나 판정 안 함")
    finished = _register(conn, origin_bound, "다 완료로 닫음")
    late = _register(conn, origin_bound, "라 풀린 뒤 띄움")
    since = _t(minutes=-1)
    # 보류 중 사람이 손으로 띄움 — Task 3 의 되돌림 줄(사람 손이라 출처 web)
    tracker.add_log(conn, launched, disposition.REVERT_LINE, src=("web", "POST /issues/1/session"))
    # 착수 전 절단(판정 「안 함」)
    tracker.update(conn, dropped, state="done", end_kind="절단")
    # 완료로 닫음 — 정상 흐름
    tracker.update(conn, finished, state="doing")
    tracker.update(conn, finished, state="done", end_kind="완료")
    # 풀린 뒤(표식 없음) 띄워 일하다 절단 — 정상 흐름
    tracker.claim_issue_tag(conn, late, disposition.HOLD_TAG)
    tracker.update(conn, late, state="doing")
    tracker.update(conn, late, state="done", end_kind="절단")
    d = disposition.digest(conn, since, _t())
    assert d["reversed"] == 2


def test_report_line_from_cli_neither_hides_nor_releases(conn, origin_bound):
    """리뷰 반영 I2 — `[위임 보고]` 는 글자만으로 믿지 않는다. `issue-log` 로 흉내 낸 줄(출처 cli)은 보류 목록에서
    빼지도, 다음 날 풀게 하지도 못한다."""
    new = _register(conn, origin_bound, "가 오타")
    tracker.add_log(conn, new, f"[위임 보고] {_t(days=-1)[:10]} 「세션이 정한 것」 알림에 실었다", src=("cli", "issue-log"))
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=? AND text LIKE '[위임 보고]%'", (_t(days=-1), new))
    conn.commit()
    assert new in disposition._held_unreported(conn)
    assert disposition.release(conn, _t()) == []
    assert {tracker.NO_LAUNCH_TAG, disposition.HOLD_TAG} <= _tags(conn, new)


def test_release_and_revert_counts_trust_source_only(conn, origin_bound):
    """풀림은 배치(위임 처분 요약)가, 되돌림은 사람(web)이 쓴 줄만 센다 — 같은 글자를 cli 로 남겨도 안 센다."""
    since = _t(minutes=-1)
    o = origin_bound.iid
    tracker.add_log(conn, o, disposition.RELEASE_LINE, src=("cli", "issue-log"))
    tracker.add_log(conn, o, disposition.REVERT_LINE, src=("cli", "issue-log"))
    d = disposition.digest(conn, since, _t())
    assert d["released"] == 0 and d["reversed"] == 0
    tracker.add_log(conn, o, disposition.RELEASE_LINE, src=("batch", "위임 처분 요약"))
    tracker.add_log(conn, o, disposition.REVERT_LINE, src=("web", "판정 칸"))
    d = disposition.digest(conn, since, _t())
    assert d["released"] == 1 and d["reversed"] == 1


def test_digest_lines_carry_batch_source_and_source_is_restored(conn, origin_bound):
    """요약이 쓰는 보고·풀림 줄은 출처 batch 다(진입점이 무엇이든) — 끝나면 요청의 출처로 돌려놓는다."""
    new = _register(conn, origin_bound, "가 오타")
    tracker.set_src("web", "POST /batch/run")
    assert disposition.run_digest(conn, _t(), emit=Emit())[0]
    assert disposition.run_release(conn, _t(days=1))[0]
    kinds = {r["text"].split("]")[0] + "]": r["src_kind"] for r in conn.execute(
        "SELECT text, src_kind FROM issue_log WHERE issue_id=? AND (text LIKE '[위임 보고]%' OR text LIKE '[위임 풀림]%')",
        (new,))}
    assert kinds == {"[위임 보고]": "batch", "[위임 풀림]": "batch"}
    assert tracker.src_kind_now() == "web"


def test_reversal_drop_counts_only_within_seven_days_of_report(conn, origin_bound):
    new = _register(conn, origin_bound, "가 오래 둠")
    assert disposition.run_digest(conn, _t(), emit=Emit())[0]
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=? AND text LIKE '[위임 보고]%'", (_t(days=-8), new))
    conn.commit()
    tracker.update(conn, new, state="done", end_kind="절단")
    assert disposition.digest(conn, _t(minutes=-1), _t())["reversed"] == 0
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=? AND text LIKE '[위임 보고]%'", (_t(days=-6), new))
    conn.commit()
    assert disposition.digest(conn, _t(minutes=-1), _t())["reversed"] == 1


def test_nothing_to_report_sends_nothing(conn):
    emit = Emit()
    ok, line = disposition.run_digest(conn, _t(), emit=emit)
    assert ok and emit.calls == [] and "실을 것 없음" in line


def test_held_unreported_alone_is_reported(conn, origin_bound):
    """창 밖에서 만든 보류 이슈도(앞 실행이 하루 전 창만 봤다) 보고 안 됐으면 싣고 보고한다."""
    new = _register(conn, origin_bound, "가 오타")
    tracker.setting_set(conn, "dispose.last_digest", json.dumps({"at": _t(minutes=1), "sent": True}))
    d = disposition.digest(conn, _t(minutes=1), _t(minutes=2))
    assert d["held_unreported"] == [new]
    emit = Emit()
    assert disposition.run_digest(conn, _t(minutes=2), emit=emit)[0]
    assert emit.calls and len(_reports(conn, new)) == 1


def test_dispose_digest_still_reports_under_factory(conn, origin_bound, monkeypatch):
    """공장값 받는 방식에서도 요약이 나가 `[위임 보고]` 가 적힌다(#20415 판 2) — `dispose` 는 결과 갈래(조용히)라
    `emit_detail` 이 알림함만(`lane`)으로 막지 않는다. 기록 갈래였다면 보류 이슈가 영영 안 풀린다."""
    monkeypatch.setattr(notify, "_now", tracker._now)       # 조용시간에 돌아도 낮 12:00 으로 잰다
    sent = capture_notes(monkeypatch)
    new = _register(conn, origin_bound, "가 오타")
    ok, line = disposition._run_digest(conn, _t(), emit=None)
    assert ok and line.endswith("· 보냄"), line
    assert sent and sent[-1]["kind"] == "dispose" and sent[-1]["lane"] == "result"
    assert _reports(conn, new) == [(new, f"[위임 보고] {_t()[:10]} 「세션이 정한 것」 알림에 실었다")]


def test_url_opens_the_evening_it_announced(conn):
    d = disposition.digest(conn, _t(minutes=-1), _t())
    assert d["url"] == f"{config.OPS_SVC_BASE}/decisions?f=revert&day={_t()[:10]}"


def test_body_caps_effect_lines(conn, origin_bound):
    for i in range(23):
        tracker.add_log(conn, origin_bound.iid, f"[위임 처분] 기록만 「관찰 {i}」", src=("dispose", "기록만"))
    body = disposition.digest(conn, _t(minutes=-1), _t())["body"].splitlines()
    assert len([ln for ln in body if "기록만 「관찰" in ln]) == 20
    assert body[-1] == "(외 3건 — 목록 링크)"


def test_run_batch_uses_isolated_db(origin_bound, monkeypatch):
    monkeypatch.setattr(notify, "emit_detail", Emit())
    ok, line = disposition.run_batch()
    assert ok and line.startswith("정한 것 0 · 등록만 0 · 기록만 0 · 이어서 0 · 자가 승인 0")


def test_catalog_job_and_kind_registered():
    job = batch.CATALOG["dispose-digest"]
    assert job["action"] == "command" and job["run"] == "dispose_digest" and job["seed"] == [("*", "18:30")]
    assert job["name"] == "세션이 정한 것"
    assert batch.RUNNERS["dispose_digest"] is disposition.run_batch
    assert "dispose" in notify.KINDS and "dispose" not in notify.NOTICE_KINDS
    assert notifications.KIND_LABEL["dispose"] == "세션이 정한 것" and notifications.KNOWN_PRIO["dispose"] == 3
