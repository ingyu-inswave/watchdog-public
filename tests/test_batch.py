"""배치(스케줄) 골격(이슈 #68 5항) — 주기 업무 트리거.

판정 엔진은 스케줄 단위다(이슈 #146) — 잡 1행 : 스케줄 N행으로 갈라져
`is_due`/`slot_of`/`next_run`/`due_scheds` 가 전부 (job, sched, now) 를 받는다.
발사 경로(`_launch`/`run_one`/`run_due`)·화면(`render_page`)·핸들러
(`handle_schedule`→`handle_schedules` 등)는 Task 3~5 가 CATALOG 위에 새로
짓는다 — 이 파일은 그 전까지 **순수 판정 함수·CATALOG·안 바뀌는 라우트**
(토글·경로 파서·토큰 게이트)만 잰다.
"""
import datetime as _dt
import re
import subprocess

import batch
import notify
import tracker
import ui
from helpers import (LiveConsole, clocks_in, fake_job, fake_sessions,
                     mark_catalog_registered, no_sessions)

THU = "2026-08-20T08:31:00"      # 목요일 08:31
WED = "2026-08-19T08:31:00"      # 수요일


def _job(**kw):
    d = {"id": 1, "key": "k", "catalog_key": "cut-gate-effect", "name": "잡",
         "enabled": 1, "last_status": ""}
    d.update(kw)
    return d


def _sched(**kw):
    d = {"id": 10, "job_id": 1, "dow": "3", "at": "08:30", "enabled": 1,
         "last_run": None}
    d.update(kw)
    return d


# ── due 판정(순수) ───────────────────────────────────────────────────────

def test_due_on_the_right_weekday_after_the_hour():
    assert batch.is_due(_job(), _sched(), THU)


def test_not_due_on_another_weekday():
    assert not batch.is_due(_job(), _sched(), WED)


def test_not_due_before_the_hour():
    assert not batch.is_due(_job(), _sched(), "2026-08-20T08:29:00")


def test_not_due_twice_in_the_same_slot():
    """timer 가 10분마다 도니, 한 번 돈 슬롯을 또 돌면 목요일마다 세션이
    여섯 개씩 뜬다."""
    s = _sched(last_run=batch.slot_of(_sched(), THU))
    assert not batch.is_due(_job(), s, THU)


def test_due_again_next_week():
    s = _sched(last_run=batch.slot_of(_sched(), THU))
    assert batch.is_due(_job(), s, "2026-08-27T08:31:00")


def test_late_run_still_happens_same_day():
    """서버가 아침에 꺼져 있었다면 저녁에라도 돈다(systemd Persistent 과 같은 뜻)."""
    assert batch.is_due(_job(), _sched(), "2026-08-20T21:00:00")


def test_disabled_job_never_runs():
    assert not batch.is_due(_job(enabled=0), _sched(), THU)


def test_every_day_wildcard():
    assert batch.is_due(_job(), _sched(dow="*"), WED)


def test_multiple_weekdays():
    assert batch.is_due(_job(), _sched(dow="0,3"), "2026-08-17T09:00:00")  # 월
    assert not batch.is_due(_job(), _sched(dow="0,3"), "2026-08-18T09:00:00")


def test_next_run_is_the_upcoming_slot():
    scheds = [_sched()]
    assert batch.next_run(_job(), scheds, "2026-08-18T09:00:00") \
        == "2026-08-20 08:30"
    assert batch.next_run(_job(), scheds, THU) == "2026-08-27 08:30"  # 오늘 지남


def test_sibling_schedule_is_not_consumed_by_its_neighbor():
    """이 판 전체의 뿌리 — 09:00 을 소진해도 18:00 은 여전히 돌 차례다.

    잡 단위 last_run 이던 시절 이 단언이 거짓이었고, 그래서 push 가 잡 2벌로
    복제됐다."""
    job = _job(catalog_key="issue-steward")
    am = _sched(id=1, dow="0,1,2,3,4", at="09:00", last_run="2026-08-21 09:00")
    pm = _sched(id=2, dow="0,1,2,3,4", at="18:00")
    now = "2026-08-21T18:01:00"       # 금요일 18:01
    assert batch.is_due(job, am, now) is False
    assert batch.is_due(job, pm, now) is True


def test_disabled_schedule_does_not_run_even_if_job_is_on():
    job = _job()
    s = _sched(enabled=0)
    assert batch.is_due(job, s, THU) is False


def test_disabled_job_stops_all_its_schedules():
    job = _job(enabled=0)
    assert batch.is_due(job, _sched(), THU) is False


def test_next_run_takes_the_earliest_of_all_schedules():
    job = _job(catalog_key="issue-steward")
    scheds = [_sched(id=1, dow="0,1,2,3,4", at="18:00"),
              _sched(id=2, dow="0,1,2,3,4", at="09:00")]
    # 금요일 08:00 — 오늘 09:00 이 가장 이르다
    assert batch.next_run(job, scheds, "2026-08-21T08:00:00") \
        == "2026-08-21 09:00"
    # 금요일 09:30 — 오늘 18:00 이 가장 이르다
    assert batch.next_run(job, scheds, "2026-08-21T09:30:00") \
        == "2026-08-21 18:00"
    # 금요일 18:30 — 둘 다 지났으니 다음 평일(월) 09:00
    assert batch.next_run(job, scheds, "2026-08-21T18:30:00") \
        == "2026-08-24 09:00"


def test_due_scheds_returns_all_missed_slots_in_time_order():
    job = _job(catalog_key="issue-steward")
    scheds = [_sched(id=1, dow="0,1,2,3,4", at="09:00"),
              _sched(id=2, dow="0,1,2,3,4", at="18:00")]
    got = batch.due_scheds(job, scheds, "2026-08-21T18:05:00")
    assert [s["at"] for s in got] == ["09:00", "18:00"]


def test_dow_label_reads_a_string_not_a_job():
    assert batch.dow_label("*") == "매일"
    assert batch.dow_label("0,1,2,3,4") == "매주 월·화·수·목·금"
    assert batch.dow_label("") == "-"


# ── CATALOG(순수) ────────────────────────────────────────────────────────

# 주간보고 둘의 시각 쌍(`test_catalog_pairs_are_pinned`)은 그 잡과 함께 google 플러그인
# `tests/test_gjobs.py` 로 옮겼다(판 G 이사 커밋 3).


def test_catalog_payloads_do_not_carry_the_time():
    """payload 에 시각·요일 문구가 남으면 같은 일을 아침·저녁에 돌리려고
    잡을 2벌로 복제하던 이유(08-21 실측)가 되살아난다 — 발사기가
    `_prefix_line()` 으로 채운다(Task 3).

    **글자가 아니라 모양으로 본다**(독립 리뷰 W8). 옛 판은 `09:00`·`18:00`
    두 글자만 봐서, 야간 3종이 들고 온 `00:00`·`06:00` 은 애초에 그물 밖에
    있었다 — 그 payload 들에 시각이 섞여도 초록이었을 것이다. 새로 들어올
    시각을 그때마다 목록에 더하는 방식은 반드시 한 번 빠뜨린다."""
    # `command` 잡엔 payload 가 없다(절차를 코드가 진다). 검사 대상이 0 건이 되면
    # 이 그물은 아무것도 안 지키면서 초록을 내므로 그 사실을 함께 잰다.
    payloads = {k: v["payload"] for k, v in batch.CATALOG.items() if "payload" in v}
    assert payloads, "payload 를 가진 잡이 하나도 없다 — 이 그물이 죽었다"
    for key, p in payloads.items():
        assert clocks_in(p) == [], key


def test_all_catalog_seed_times_land_on_the_ten_minute_grid():
    """`batch.timer` 가 `OnCalendar=*:0/10` 이라 격자 밖 시각은 다음 tick 으로
    밀린다(`_AT_RE` 머리말 · 이슈 #406) — 화면이 말하는 시각과 실제로 도는
    시각이 갈리는 근본 원인이다.

    **`CATALOG` 전체**를 검사한다 — google 의 `test_catalog_pairs_are_pinned` 는
    주간보고 두 키의 *관계*만 보는 리터럴 검사라 새
    잡이 늘어도 자동으로 안 덮지만, 여기는 `batch.CATALOG` 를 직접 순회해서
    새 잡이 앞으로 늘 때도 그대로 물린다."""
    off_grid = [f"{key} {at}"
                for key, item in batch.CATALOG.items()
                for _dow, at in item.get("seed", ())
                if int(at.split(":")[1]) % 10 != 0]
    assert off_grid == [], f"10분 격자 밖 seed 시각: {off_grid}"


# ── 일일 브리핑 둘(이슈 #559 Task 4) — google 플러그인 `tests/test_gjobs.py` 로 옮겼다(판 G)


# ── 안 바뀌는 라우트(토글·경로 파서·토큰 게이트) ────────────────────────
#
# `handle_toggle`/`parse_batch_path` 는 스케줄 모델과 무관해 이 태스크에서
# 손대지 않았다(Task 5 브리프도 handle_toggle 을 "기존 유지"로 못 박는다) —
# 그래서 옛 테스트를 `tracker.batch_job_create` 로 갈아 그대로 지켰다.

def test_toggle_route_flips_enabled(monkeypatch):
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    conn.close()
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, loc, _ = c.post(f"/batch/{jid}/toggle", {}, token="tok")
    assert code == 302 and loc == "/batch"
    conn = tracker.connect()
    job = tracker.batch_job(conn, jid)
    conn.close()
    assert job["enabled"] == 0


def test_absurd_job_id_is_404_not_500():
    """isdecimal() 은 거름망일 뿐 — 5000자리 숫자는 int() 에서 ValueError 다
    (독립 리뷰 I8)."""
    assert batch.parse_batch_path("/batch/" + "9" * 5000 + "/run") == (None, "")


def test_batch_post_requires_the_token(monkeypatch):
    """콘솔의 유일한 무인 실행 경로의 유일한 인증이다 — 토큰 검사를 지워도
    통과였다(독립 리뷰 I2). 토큰 게이트는 `parse_batch_path`/핸들러 호출보다
    **먼저** 갈리므로(`console.py`), `/run` 의 실제 구현이 Task 5 로 넘어가
    있어도 이 게이트 자체는 지금 잰다 — 셋 다 막혀야 하고, 막히면 발사까지
    가지 않는다."""
    calls = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda p, seq, **kw: (calls.append(p) or ("l", 0, "")))
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    conn.close()
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        no_tok, _, _ = c.post(f"/batch/{jid}/run", {})
        bad_tok, _, _ = c.post(f"/batch/{jid}/run", {"token": ["틀림"]})
        bad_toggle, _, _ = c.post(f"/batch/{jid}/toggle", {"token": ["틀림"]})
    assert (no_tok, bad_tok, bad_toggle) == (403, 403, 403)
    assert not calls                            # 발사까지 가지 않았다


# ── 발사 경로(Task 3) ────────────────────────────────────────────────────

def test_prefix_line_carries_the_time_the_payload_no_longer_has():
    line = batch._prefix_line(_sched(dow="0,1,2,3,4", at="18:00"))
    assert "월·화·수·목·금" in line and "18:00" in line
    payloads = [v["payload"] for v in batch.CATALOG.values() if "payload" in v]
    assert payloads, "payload 를 가진 잡이 하나도 없다 — 이 그물이 죽었다"
    for p in payloads:
        assert "09:00" not in p and "18:00" not in p, \
            "payload 가 시각을 다시 들면 잡을 2벌로 복제할 이유가 되살아난다"


def test_launch_prepends_the_time_line_to_the_payload(monkeypatch):
    sent = {}

    def fake_run_claude(payload, seq=None, display=None, **kw):
        sent["payload"] = payload
        return ("l", 0, "bg_abc12345")

    monkeypatch.setattr(batch.dispatch, "run_claude", fake_run_claude)
    fake_job(monkeypatch, "fake-push")
    job = _job(catalog_key="fake-push", id=7, key="fake-push")
    ok, detail, consume = batch._launch(job, _sched(dow="*", at="18:00"))
    assert ok and consume
    assert sent["payload"].startswith("관제소 배치가 매일 18:00 에 띄운 세션이다.")
    # 컨트롤러 룰링 1 — `or "/weekly-report" not in payload` 는 항상 참이라
    # 아무것도 안 지킨다(or 로 묶인 단언은 어느 한쪽만 참이어도 통과한다).
    assert "가짜 잡 fake-push 의 지시문." in sent["payload"]


def test_launch_refuses_a_job_whose_catalog_entry_is_gone():
    job = _job(catalog_key="사라진키")
    ok, detail, consume = batch._launch(job, _sched())
    assert ok is False and consume is False
    assert "카탈로그" in detail


def test_run_due_fires_only_the_latest_of_overlapping_slots(tmp_path,
                                                            monkeypatch):
    """D8 — 아침을 놓친 채 저녁이 오면 세션이 두 벌 뜨면 안 된다.

    push 라면 게이트 빌드 두 개가 같은 트리를 두고 경합한다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    fake_job(monkeypatch, "fake-push")
    fired = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, seq=None, display=None, **kw:
                        (fired.append(payload), ("l", 0, "bg_zz"))[1])
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "fake-push", "fake-push", "push")
    tracker.batch_sched_add(conn, jid, "0,1,2,3,4", "09:00")
    tracker.batch_sched_add(conn, jid, "0,1,2,3,4", "18:00")
    conn.close()

    launched, failed = batch.run_due("2026-08-21T18:05:00")

    assert (launched, failed) == (1, 0), "겹친 두 슬롯이 각각 떴다"
    assert len(fired) == 1
    conn = tracker.connect()
    scheds = tracker.batch_schedules(conn, jid)
    assert all(s["last_run"] == "2026-08-21T18:05:00"[:10] + " " + s["at"]
               for s in scheds), "발사 안 한 09:00 도 소진 처리돼야 한다"
    details = [r["detail"] for r in tracker.batch_runs(conn, job_id=jid)]
    assert any("건너뜀" in d for d in details), \
        "건너뛴 슬롯이 기록에 없으면 조용한 미실행과 구분이 안 된다"
    assert tracker.batch_job(conn, jid)["last_status"] != "", \
        "실제 발사 결과는 last_status 에 남아야 한다"
    assert "건너뜀" not in tracker.batch_job(conn, jid)["last_status"], \
        "건너뜀이 카드의 마지막 결과를 덮으면 안 띄운 것을 띄웠다고 말한다"
    conn.close()


def test_run_due_skips_jobs_missing_from_the_catalog(tmp_path, monkeypatch):
    """필터가 지키는 건 "이번 틱의 (launched, failed) 개수" 가 아니라
    "그 잡을 아예 시도하지 않는다" 다(리뷰 재현) — 필터를 지우면 `_fire` 는
    불려서 `_launch` 안쪽 카탈로그 체크에 걸려 매 틱 (0, 1) 로 실패 잡히고,
    그게 10분마다 폰 push 로 무한 반복된다. `(0, 0)` 카운트만 재면 "필터가
    있어 조용히 건너뜀" 과 "필터가 없어 매번 시도·실패" 를 못 가른다 — 그래서
    카운트가 아니라 `_fire` 호출 자체를 잰다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda *a, **k: ("l", 0, "bg_zz"))
    attempted = []
    real_fire = batch._fire

    def spying_fire(conn, job, scheds, now, manual=False):
        attempted.append(job["key"])
        return real_fire(conn, job, scheds, now, manual=manual)

    monkeypatch.setattr(batch, "_fire", spying_fire)
    conn = tracker.connect()
    # 이 DB 의 잡은 아래 고아 하나뿐이다 — 자동 등록(이슈 #164)이 카탈로그
    # 전 항목을 함께 세우면 `attempted` 가 그 소음으로 채워져, 재려던 성질
    # (고아는 `_fire` 까지 안 간다)을 못 가른다.
    mark_catalog_registered(conn)
    jid = tracker.batch_job_create(conn, "orphan", "사라진키", "고아 잡")
    tracker.batch_sched_add(conn, jid, "*", "08:00")
    conn.close()

    assert batch.run_due("2026-08-21T09:00:00") == (0, 0)
    assert attempted == [], "카탈로그에 없는 잡은 _fire 까지 가면 안 된다"


def test_ensure_catalog_seed_never_overwrites_existing_jobs(tmp_path,
                                                            monkeypatch):
    """배포가 시드를 다시 쓰던 동작의 폐기 — 그게 override 칸이 생긴 이유다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    batch.ensure_catalog_seed(conn)
    first = len(tracker.batch_jobs(conn))
    scheds = tracker.batch_schedules(conn)
    tracker.batch_sched_set(conn, scheds[0]["id"], "1", "23:45")

    batch.ensure_catalog_seed(conn)

    assert len(tracker.batch_jobs(conn)) == first
    again = tracker.batch_schedules(conn)
    assert (again[0]["dow"], again[0]["at"]) == ("1", "23:45"), \
        "두 번째 호출이 사용자 편집분을 시드로 되돌렸다"
    conn.close()


def test_ensure_catalog_seed_seeds_a_fresh_db_exactly_once(tmp_path, monkeypatch):
    """신규 설치(잡 0개·마커 없음) — 콘솔이 쓸모 있으려면 최초 3개 잡이
    떠야 한다. 그리고 마커가 서야 다음 호출이 판정을 안 되풀이한다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()

    batch.ensure_catalog_seed(conn)

    jobs = tracker.batch_jobs(conn)
    assert len(jobs) == len([i for i in batch.CATALOG.values() if i.get("here", True)])
    assert tracker.setting_get(conn, batch.SEED_MARKER_KEY, "") == "1"
    conn.close()


def test_deleting_every_job_is_durable_render_page_does_not_reseed(
        tmp_path, monkeypatch):
    """사용자 결정(최종 리뷰 라운드) — 사람이 지운 잡은 안 돌아온다.

    옛 판정("잡이 0개면 심는다")은 삭제도 늘 참으로 만들어, 전부 지우고
    아무것도 안 해도 다음 tick 이 되살렸다 — 리뷰가 재현한 사고. `render_page`
    가 매 조회마다 `ensure_catalog_seed` 를 부르므로 여기가 가장 자주 지나는
    길이다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    batch.ensure_catalog_seed(conn)
    for job in tracker.batch_jobs(conn):
        tracker.batch_job_delete(conn, job["id"])
    conn.close()

    batch.render_page("t", now=THU)

    conn = tracker.connect()
    assert tracker.batch_jobs(conn) == [], "render_page 조회가 지운 잡을 되살렸다"
    conn.close()


def test_deleting_every_job_is_durable_run_due_does_not_reseed_or_launch(
        tmp_path, monkeypatch):
    """같은 사고를 timer 경로(`run_due`)로도 잰다 — 되살아난 잡의 시각이
    이미 지났으면 이 tick 이 바로 발사하는 것이 리뷰가 지목한 최악
    (~390MB 세션이 그 위에 얹힌다)이다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    fired = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, seq=None, display=None, **kw:
                        (fired.append(payload), ("l", 0, "bg_z"))[1])
    conn = tracker.connect()
    batch.ensure_catalog_seed(conn)
    for job in tracker.batch_jobs(conn):
        tracker.batch_job_delete(conn, job["id"])
    conn.close()

    # 평일 09:00 잡(issue-steward 등)의 시각이 이미 지난 시각 — 되살아났다면 이 한 틱이
    # 바로 발사했을 것이다.
    launched, failed = batch.run_due("2026-08-21T18:05:00")

    assert (launched, failed) == (0, 0)
    assert fired == [], "지운 잡이 되살아나 발사됐다"
    conn = tracker.connect()
    assert tracker.batch_jobs(conn) == []
    conn.close()


def test_existing_jobs_without_the_marker_are_not_reseeded(tmp_path,
                                                            monkeypatch):
    """오늘 운영 DB의 실제 모양 — 옛 방식(SEED)으로 이미 잡이 있지만 이번
    판이 새로 심은 마커는 아직 없다. 마커 부재를 "안 심었다" 로 오판하면
    이미 있는 잡과 카탈로그 키가 겹쳐 중복 잡이 생긴다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "cut-gate-effect", "cut-gate-effect",
                                   "주간 업무 보고 작성")
    tracker.batch_sched_add(conn, jid, "3", "08:30")
    # 마커 없음 — 배포 직후, 아직 ensure_catalog_seed 를 한 번도 안 지난
    # 운영 DB의 상태와 같다.

    batch.ensure_catalog_seed(conn)

    jobs = tracker.batch_jobs(conn)
    assert [j["catalog_key"] for j in jobs] == ["cut-gate-effect"], \
        "마커가 없다고 다시 심어 이미 있던 잡 옆에 중복이 생겼다"
    assert tracker.setting_get(conn, batch.SEED_MARKER_KEY, "") == "1", \
        "마커를 안 세우면 다음 호출이 같은 판정을 또 반복한다"
    conn.close()


def test_manual_run_not_due_does_not_consume_its_schedules_slot(monkeypatch):
    """컨트롤러 룰링 2 — Task 2 가 지운 옛 테스트가 지키던 성질을 새 형태로
    옮긴다. 화요일에 눌러 본 「지금 실행」이 목요일 08:30 슬롯을 태우면, 그
    슬롯은 이번 주 다시 안 온다 — 사람이 눌러 본 것 때문에 진짜 주간보고가
    목요일 아침에 영영 안 뜨면 안 된다(독립 리뷰 C2-a)."""
    sent = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, seq=None, display=None, **kw:
                        (sent.append(payload), ("l", 0, "bg_manual1"))[1])
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    tracker.batch_sched_add(conn, jid, "3", "08:30")   # 목요일 08:30 뿐
    conn.close()

    # 수요일 10:00 — 이 스케줄의 차례가 아니다.
    ok, detail = batch.run_one(jid, manual=True, now="2026-08-19T10:00:00")

    assert ok is True and sent, "차례가 아니어도 「지금 실행」은 발사해야 한다"
    conn = tracker.connect()
    sched = tracker.batch_schedules(conn, jid)[0]
    assert sched["last_run"] is None, "차례가 아닌 수동 실행이 슬롯을 태웠다"
    runs = tracker.batch_runs(conn, job_id=jid)
    assert len(runs) == 1 and "[수동]" in runs[0]["detail"]
    conn.close()


def test_manual_run_while_due_consumes_the_slot_so_the_tick_does_not_double_fire(
        monkeypatch):
    """반대쪽 갈래 — 차례일 때 누른 「지금 실행」은 슬롯을 태워야 한다.
    안 그러면 08:31 에 손으로 눌러 본 것과 08:40 tick 이 같은 보고서를
    두 세션으로 함께 만든다."""
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, seq=None, display=None, **kw:
                        ("l", 0, "bg_manual2"))
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    tracker.batch_sched_add(conn, jid, "3", "08:30")
    conn.close()

    # 목요일 08:31 — 이 스케줄의 차례다.
    ok, detail = batch.run_one(jid, manual=True, now="2026-08-20T08:31:00")
    assert ok is True

    conn = tracker.connect()
    scheds = tracker.batch_schedules(conn, jid)
    conn.close()
    assert scheds[0]["last_run"] == batch.slot_of(scheds[0], "2026-08-20T08:31:00")

    # 08:40 tick — 같은 슬롯을 또 태우면 안 된다.
    launched, failed = batch.run_due("2026-08-20T08:40:00")
    assert launched == 0 and failed == 0


def test_run_due_records_ssh_timeout_as_failure_but_still_consumes_the_slot(
        monkeypatch):
    """리뷰 라운드 1 Finding 1 — `dispatch.run_claude` 가 진짜로 던지는
    `subprocess.TimeoutExpired` 를 태워 `_launch` 의 실제 분기를 지나간다
    (내부 함수를 직접 부르지 않는다). 두 절반이 다 지켜져야 한다: 슬롯을
    안 태우면 다음 tick 이 같은 잡을 또 띄워 세션이 둘이 되고, 성공으로
    적으면 죽은 발사가 카드에서 멀쩡해 보인다(독립 리뷰 I10). 실패는 이
    시스템의 존재 이유인 폰 알림(`notify.emit`)까지 가야 한다 — 안 그러면
    "그 주 보고가 안 나갔다"가 몇 주씩 조용히 쌓인다(I3)."""
    def _raise(payload, seq=None, display=None, **kw):
        raise subprocess.TimeoutExpired(cmd=["ssh"], timeout=20)

    monkeypatch.setattr(batch.dispatch, "run_claude", _raise)
    notified = []
    monkeypatch.setattr(batch.notify, "emit",
                        lambda *a, **k: notified.append((a, k)))
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    tracker.batch_sched_add(conn, jid, "3", "08:30")
    conn.close()

    launched, failed = batch.run_due(THU)          # 목요일 08:31 — 차례다

    assert (launched, failed) == (0, 1)
    conn = tracker.connect()
    sched = tracker.batch_schedules(conn, jid)[0]
    assert sched["last_run"] == batch.slot_of(sched, THU), \
        "타임아웃이 슬롯을 안 태우면 다음 tick 이 같은 잡을 또 띄운다"
    run = tracker.batch_runs(conn, job_id=jid)[0]
    assert run["ok"] == 0, "타임아웃을 성공으로 적으면 죽은 발사가 멀쩡해 보인다"
    conn.close()
    assert notified, "실패가 폰 알림 경로(notify.emit)까지 안 갔다"


def test_batch_sched_claim_is_a_compare_and_swap(tmp_path, monkeypatch):
    """`tracker.batch_sched_claim` 단위 — 같은 상태를 두 번 읽은 두
    발사기를 흉내 낸다. 실제 스레드는 필요 없다: 같은 `prev_last_run` 을
    쥔 채 claim 을 두 번 부르면, 이긴 쪽만 rowcount>0 을 받고 진 쪽은
    아무것도 못 바꾼다 — claim 자체가 판정이라 이걸로 성질이 증명된다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    sid = tracker.batch_sched_add(conn, jid, "3", "08:30")

    # 두 발사기가 "아직 안 돈 슬롯"(last_run=None)을 똑같이 읽었다고
    # 가정한다 — 실제 TOCTOU 에서 둘 다 읽는 값이 이것이다.
    won = tracker.batch_sched_claim(conn, sid, None, "2026-08-20 08:30")
    lost = tracker.batch_sched_claim(conn, sid, None, "2026-08-20 08:30")

    assert won is True and lost is False
    sched = tracker.batch_schedules(conn, jid)[0]
    assert sched["last_run"] == "2026-08-20 08:30", \
        "이긴 쪽의 값이 최종 상태여야 한다"
    conn.close()


def test_fire_race_only_one_of_two_readers_launches(tmp_path, monkeypatch):
    """`_fire` 레벨 — 「지금 실행」과 tick 이 같은(아직 소진 안 된) 스케줄을
    각자 커넥션으로 읽은 뒤(TOCTOU 재현: 두 목록 다 소진 전 상태를 담는다)
    둘 다 `_fire` 를 타면, claim-before-launch 덕에 한쪽만 실제로
    `dispatch.run_claude` 까지 간다. claim 이 순서를 뒤집기 전에는 발사가
    슬롯 기록보다 먼저라 두 벌 다 떴다(리뷰 실측)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    tracker.batch_sched_add(conn, jid, "3", "08:30")
    job = tracker.batch_job(conn, jid)

    # 두 발사기가 각자 읽은 스냅샷 — 둘 다 아직 소진 전(last_run=None) 상태다.
    scheds_tick = tracker.batch_schedules(conn, jid)
    scheds_button = tracker.batch_schedules(conn, jid)

    launches = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, seq=None, display=None, **kw:
                        (launches.append(seq), ("l", 0, "bg_race"))[1])

    ok1, detail1 = batch._fire(conn, job, scheds_tick, THU)
    ok2, detail2 = batch._fire(conn, job, scheds_button, THU)

    assert len(launches) == 1, f"두 발사기가 모두 _launch 를 탔다: {launches}"
    # 이긴 쪽은 True, 진 쪽은 None + 선점 메시지.
    outcomes = sorted([ok1, ok2], key=lambda v: v is None)
    assert outcomes == [True, None]
    assert (detail1 if ok1 is None else detail2), \
        "진 쪽은 빈 문자열이 아니라 선점 메시지를 돌려줘야 run_one 이 " \
        "'차례가 아니다' 와 갈라 읽는다"
    runs = tracker.batch_runs(conn, job_id=jid)
    real_launches = [r for r in runs if "발사" in r["detail"]]
    assert len(real_launches) == 1, "batch_run 기록도 한 건만 남아야 한다"
    conn.close()


def test_fire_reverts_the_claim_when_the_launch_genuinely_fails(monkeypatch):
    """실패인데 소진 예정이 아니면(카탈로그가 사라진 잡처럼 `_launch` 가
    `consume=False` 를 돌려주는 경우) claim 으로 선점했던 값을 되돌려야
    한다 — 안 그러면 실패한 실행이 슬롯을 거짓으로 먹어 다음 tick 도 이
    스케줄을 건너뛴다."""
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "gone", "사라진키", "고아 잡")
    tracker.batch_sched_add(conn, jid, "3", "08:30")
    job = tracker.batch_job(conn, jid)
    scheds = tracker.batch_schedules(conn, jid)

    ok, detail = batch._fire(conn, job, scheds, THU)

    assert ok is False
    sched = tracker.batch_schedules(conn, jid)[0]
    assert sched["last_run"] is None, \
        "실패한(타임아웃 아닌) 발사가 슬롯을 소진 처리했다"
    conn.close()


def test_fire_records_a_red_command_as_failure_and_still_consumes(monkeypatch):
    """`ok` 계약(이슈 #551)의 `_fire` 끝 — 결과를 판정해 빨강을 본 command 러너는
    `batch_run.ok=0` 으로 남되 **슬롯은 소진된다**(되돌리면 다음 tick 이 같은 일을
    다시 시작한다). 같은 시각으로 다시 `_fire` 해도 due 가 비어 아무것도 안 한다.

    `_launch` 만 재면 `_fire` 가 그 값을 초록으로 접어 적어도 모른다. 이 계약을 처음
    잰 것은 야간 수거(143 으로 옮겨 #742 에서 걷었다)였고, 지금은 가짜 러너로 잰다."""
    calls = []
    monkeypatch.setitem(batch.CATALOG, "t-red", {
        "name": "빨강", "action": "command", "seed": [], "run": "t_red"})
    monkeypatch.setitem(batch.RUNNERS, "t_red", lambda: (
        calls.append(1) or (False, "판정 fail — 이슈 #77 (실패 2건)")))
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "t-red", "t-red", "빨강")
    sid = tracker.batch_sched_add(conn, jid, "*", "01:30")
    now = "2026-09-13T01:35:00"

    ok, detail = batch._fire(conn, tracker.batch_job(conn, jid),
                             tracker.batch_schedules(conn, jid), now)

    assert ok is False and detail.startswith("판정 fail — 이슈 #77")
    runs = tracker.batch_runs(conn, job_id=jid)
    assert len(runs) == 1 and int(runs[0]["ok"]) == 0
    assert tracker.batch_schedules(conn, jid)[0]["last_run"] == batch.slot_of(
        {"id": sid, "dow": "*", "at": "01:30"}, now)
    again = batch._fire(conn, tracker.batch_job(conn, jid),
                        tracker.batch_schedules(conn, jid), now)
    assert again == (None, "")
    assert calls == [1]
    conn.close()


def test_manual_not_due_run_does_not_claim_to_be_a_scheduled_run(monkeypatch):
    """리뷰 라운드 1 Finding 2(승격) — `_prefix_line` 은 화면 문구가 아니라
    발사된 세션이 읽고 행동 근거로 삼는 프롬프트 1행이다. 화요일에 손으로
    누른 「지금 실행」이 "관제소 배치가 매주 목요일 08:30 에 띄운 세션이다"
    라고 말하면, 세션이 거짓 전제로 시작한다 — `run_one` 이 차례 아닌
    갈래에서 임의로 고른 스케줄(`scheds[0]`)의 요일·시각을 사칭하면 안 된다."""
    sent = {}
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, seq=None, display=None, **kw:
                        (sent.setdefault("payload", payload),
                         ("l", 0, "bg_m3"))[1])
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    tracker.batch_sched_add(conn, jid, "3", "08:30")   # 목요일 08:30 뿐
    conn.close()

    ok, detail = batch.run_one(jid, manual=True, now=WED)   # 수요일 — 차례 아님

    assert ok is True
    assert sent["payload"].startswith(batch._manual_prefix_line())
    assert "목요일" not in sent["payload"], \
        "차례가 아닌데 임의로 고른 스케줄의 요일을 사칭했다"
    assert "08:30" not in sent["payload"]


def test_real_sinks_are_unreachable_from_tests():
    """`conftest._isolate_sinks` 가 살아 있는지 재는 trip-wire.

    이 그물이 없으면 **어떤** 테스트든 실패 경로를 지나는 순간 진짜 폰을
    울린다 — 2026-08-19 저녁에 20 건이 그렇게 나갔다. 발행은 되돌릴 수 없어
    사후 발견으로는 늦으므로, 격리 자체를 단언한다."""
    assert getattr(notify._dispatch, "__name__", "") == "<lambda>", (
        "conftest 의 발송처 격리가 빠졌다 — 테스트가 실 발송처로 발송한다")


# ── 화면 렌더(Task 4) ────────────────────────────────────────────────────

def test_card_summarises_multiple_schedules_in_one_line():
    job = _job(catalog_key="issue-steward", name="이슈 정리")
    scheds = [_sched(id=1, dow="0,1,2,3,4", at="09:00"),
              _sched(id=2, dow="0,1,2,3,4", at="18:00")]
    html = batch._job_card("t", job, scheds, [], "2026-08-21T08:00:00")
    assert "매주 월·화·수·목·금 09:00 · 18:00" in html, \
        "같은 요일의 두 시각은 한 줄로 접어야 카드가 안 길어진다"


def test_card_warns_when_the_catalog_entry_is_gone():
    job = _job(catalog_key="사라진키")
    html = batch._job_card("t", job, [_sched()], [], THU)
    assert "자동 발사 안 함" in html


def test_preset_chips_are_rendered_for_each_schedule_row():
    html = batch._sched_rows("t", _job(), [_sched(id=5, dow="0,1,2,3,4")])
    assert 'name="preset_5"' in html
    for _key, label in batch.PRESET_LABELS:
        assert f'>{label}<' in html
    assert 'value="weekday" selected' in html, \
        "월~금 스케줄은 '평일' 프리셋으로 되읽혀야 한다"


def test_new_job_form_offers_the_catalog():
    html = batch._new_job_card("t")
    for key, item in batch.CATALOG.items():
        assert f'value="{key}"' in html and item["name"] in html


def test_saved_banner_names_the_next_run_and_todays_verdict():
    job = _job(catalog_key="issue-steward")
    scheds = [_sched(id=1, dow="0,1,2,3,4", at="09:00",
                     last_run="2026-08-21 09:00"),
              _sched(id=2, dow="0,1,2,3,4", at="18:00")]
    html = batch._saved_banner(job, scheds, "2026-08-21T10:00:00")
    assert "저장" in html
    assert "2026-08-21 18:00" in html          # 다음 실행
    assert "09:00" in html and "건너" in html   # 오늘 몫 소진분


def test_render_page_shows_the_banner_only_for_the_saved_job(tmp_path,
                                                             monkeypatch):
    """`render_page` 의 `saved == job["id"]` 선택 배선 — `_saved_banner` 자체만 재면 아무도 그것을
    **호출하는지**는 안 잰다(리뷰 라운드 1 의 뮤테이션이 빠져나간 자리). 배너는 건강 줄 아래에 한 번,
    `saved` 로 지정한 잡의 이름과 함께 서고(이슈 #2310) 저장 직후가 아니면 안 선다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    mark_catalog_registered(conn)
    j1 = tracker.batch_job_create(conn, "a", "cut-gate-effect", "가잡")
    tracker.batch_sched_add(conn, j1, "3", "08:30")
    j2 = tracker.batch_job_create(conn, "b", "issue-steward", "나잡")
    tracker.batch_sched_add(conn, j2, "3", "08:35")
    conn.close()

    html = batch.render_page("t", now=THU, saved=j2)

    assert html.count("저장했다") == 1
    box = html[html.index("저장했다"):html.index('<div class="fbox-bar">')]
    assert "나잡" in box and "가잡" not in box, "지정 안 한 잡의 이름이 배너에 섰다"
    assert "저장했다" not in batch.render_page("t", now=THU), \
        "상시 노출되면 '저장 직후'라는 신호가 사라진다"


# ── Task 5: 핸들러 ────────────────────────────────────────────────────────

def test_saving_schedules_does_not_launch_a_session(tmp_path, monkeypatch):
    """저장 버튼이 '지금 실행' 을 겸하면 안 된다 — 주간보고 세션은 ~390MB 라
    타워 OOM 이력이 있다(독립 리뷰 I1)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    fired = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda *a, **k: (fired.append(1), ("l", 0, "bg"))[1])
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    sid = tracker.batch_sched_add(conn, jid, "3", "08:30")
    conn.close()
    # 금요일 10:00 에 '매일 09:00' 으로 옮긴다 — 오늘이 새로 대상 요일이 되고
    # 09:00 은 이미 지났다. 소진 이관이 없으면 다음 tick 이 그 자리에서 띄운다.
    form = {"sid": [str(sid)], f"preset_{sid}": ["daily"],
            f"at_{sid}": ["09:00"]}
    batch.handle_schedules(jid, form, now="2026-08-21T10:00:00")

    assert fired == [], "저장이 세션을 띄웠다"
    conn = tracker.connect()
    s = tracker.batch_schedules(conn, jid)[0]
    assert s["last_run"] == "2026-08-21 09:00", "오늘 몫이 소진 이관 안 됐다"
    conn.close()


def test_saving_a_future_time_leaves_today_alone(tmp_path, monkeypatch):
    """새 시각이 아직 안 왔으면 건드리지 않는다 — 과잉 이관은 '고쳤더니 그 주가
    통째로 빠지는' 정반대 사고다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    sid = tracker.batch_sched_add(conn, jid, "3", "08:30")
    conn.close()
    form = {"sid": [str(sid)], f"preset_{sid}": ["daily"],
            f"at_{sid}": ["23:00"]}
    batch.handle_schedules(jid, form, now="2026-08-21T10:00:00")
    conn = tracker.connect()
    assert tracker.batch_schedules(conn, jid)[0]["last_run"] is None
    conn.close()


def test_adding_and_deleting_rows_in_one_save(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "p", "cut-gate-effect", "push")
    sid = tracker.batch_sched_add(conn, jid, "0,1,2,3,4", "09:00")
    conn.close()
    form = {"sid": [str(sid)], f"preset_{sid}": ["weekday"],
            f"at_{sid}": ["09:00"], f"del_{sid}": ["1"],
            "new_preset": ["weekday"], "new_at": ["18:00"]}
    code, _body, loc = batch.handle_schedules(jid, form,
                                              now="2026-08-21T08:00:00")
    assert (code, loc) == (200, f"/batch?saved={jid}")
    conn = tracker.connect()
    rows = tracker.batch_schedules(conn, jid)
    assert [(r["dow"], r["at"]) for r in rows] == [("0,1,2,3,4", "18:00")]
    conn.close()


def test_custom_preset_reads_the_checkboxes():
    dow, at, err = batch.parse_sched_form(
        {"preset_9": ["custom"], "dow_9": ["1", "3"], "at_9": ["07:15"]}, 9)
    assert (dow, at, err) == ("1,3", "07:15", "")


def test_custom_preset_sorts_out_of_order_checkboxes():
    """컨트롤러 룰링 — `dow` 는 항상 정렬·중복제거된 형태로 저장한다.
    `_sched_summary` 가 같은 요일 문자열의 **정확 일치**로 두 시각을 한 줄로
    접으므로("3,1" 과 "1,3" 이 갈리면 그 잡만 접기가 조용히 멈춘다), 체크박스가
    문서 순서(3, 1)로 와도 저장되는 문자열은 "1,3" 이어야 한다."""
    dow, at, err = batch.parse_sched_form(
        {"preset_9": ["custom"], "dow_9": ["3", "1"], "at_9": ["07:15"]}, 9)
    assert (dow, at, err) == ("1,3", "07:15", "")


def test_custom_preset_with_no_day_is_rejected():
    dow, at, err = batch.parse_sched_form(
        {"preset_9": ["custom"], "at_9": ["07:15"]}, 9)
    assert dow is None and "요일" in err


def test_bad_time_is_rejected():
    dow, at, err = batch.parse_sched_form(
        {"preset_9": ["daily"], "at_9": ["25:99"]}, 9)
    assert at is None and "시각" in err


def test_new_job_derives_a_unique_key(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    fake_job(monkeypatch, "fake-push", {"name": "가짜 push", "action": "session",
                                         "seed": [], "payload": "p"})
    form = {"catalog_key": ["fake-push"], "name": [""],
            "new_preset": ["weekday"], "new_at": ["09:00"]}
    batch.handle_new(form)
    batch.handle_new(form)
    conn = tracker.connect()
    keys = sorted(j["key"] for j in tracker.batch_jobs(conn))
    assert keys == ["fake-push", "fake-push-2"], keys
    assert all(j["name"] == "가짜 push"
               for j in tracker.batch_jobs(conn))
    conn.close()


def test_new_job_rejects_a_key_outside_the_catalog(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    code, body, loc = batch.handle_new(
        {"catalog_key": ["아무거나"], "new_preset": ["daily"],
         "new_at": ["09:00"]})
    assert loc == "" and "카탈로그" in body
    conn = tracker.connect()
    assert tracker.batch_jobs(conn) == []
    conn.close()


def test_run_asks_for_confirmation_first(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    fired = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda *a, **k: (fired.append(1), ("l", 0, "bg"))[1])
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    tracker.batch_sched_add(conn, jid, "3", "08:30")
    conn.close()

    code, body, loc = batch.handle_run(jid, {"token": ["t"]})
    assert fired == [] and loc == "" and "정말" in body

    code, body, loc = batch.handle_run(jid, {"token": ["t"], "confirm": ["1"]})
    assert len(fired) == 1


def test_handle_run_genuine_launch_redirects_plainly(tmp_path, monkeypatch):
    """대조군 — 진짜 발사의 응답은 이번 수리로 안 바뀐다(재리뷰 지시:
    정상 케이스는 건드리지 말라는 제약을 그대로 잰다)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda *a, **k: ("l", 0, "bg_ok"))
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    tracker.batch_sched_add(conn, jid, "3", "08:30")
    conn.close()

    code, body, loc = batch.handle_run(
        jid, {"token": ["t"], "confirm": ["1"]})

    assert (code, body, loc) == (200, "", "/batch"),         "진짜 발사의 리다이렉트가 이번 수리로 바뀌면 안 된다"


def test_handle_run_lost_race_does_not_render_as_plain_success(tmp_path,
                                                                monkeypatch):
    """재리뷰 라운드 2 승격 — 슬롯을 다른 발사기에 뺏긴 「지금 실행」이
    `"/batch"`(진짜 발사와 똑같은 응답)로 리다이렉트되면 화면이 성공처럼
    보인다. 사람이 그걸 보고 다시 누르면 그땐 슬롯이 이미 소진돼 있어
    `run_one` 이 "차례가 아니다" 갈래로 떨어져 **진짜로 불필요한 세션**을
    하나 더 띄운다 — F2 가 막은 이중 발사가 사람 손을 거쳐 되살아나는
    경로다. 그래서 응답이 진짜 발사와 달라야 한다는 것 자체가 이 테스트의
    핵심이다.

    `batch.run_one` 을 직접 스텁해 레이스에서 진 상태를 결정적으로
    재현한다 — `_fire` 레벨의 실제 경합은 이미 다른 테스트가 잰다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    tracker.batch_sched_add(conn, jid, "3", "08:30")
    other = tracker.batch_job_create(conn, "ai", "issue-steward", "AI 보고")
    tracker.batch_sched_add(conn, other, "3", "08:35")
    conn.close()

    monkeypatch.setattr(
        batch, "run_one",
        lambda jid_, manual=True: (
            None, "다른 실행이 이 슬롯을 방금 먼저 처리했다"))

    code, body, loc = batch.handle_run(
        jid, {"token": ["t"], "confirm": ["1"]})

    assert loc != "/batch",         "진짜 발사와 같은 응답이면 화면에서 구분이 안 돼 재클릭을 부른다"
    assert loc == f"/batch?raced={jid}"

    # 그 리다이렉트 target 을 실제로 렌더해 이 잡 이름으로 배너가 뜨는지,
    # 다른 잡 이름으로는 안 뜨는지 확인한다(saved 배너와 같은 스코프 계약).
    html = batch.render_page("t", raced=jid)
    assert html.count("이미 처리됐다") == 1, "레이스 진 잡의 배너가 안 떴다"
    box = html[html.index("이미 처리됐다"):html.index('<div class="fbox-bar">')]
    assert "주간보고" in box and "AI 보고" not in box, "다른 잡 이름으로 배너가 샜다"

    # raced 파라미터 없이 렌더하면 안 뜬다 — 이 배너는 그
    # 리다이렉트 1회에만 유효하다.
    plain = batch.render_page("t")
    assert "이미 처리됐다" not in plain


def test_delete_asks_for_confirmation_first(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    tracker.batch_sched_add(conn, jid, "3", "08:30")
    conn.close()

    batch.handle_delete(jid, {"token": ["t"]})
    conn = tracker.connect()
    assert len(tracker.batch_jobs(conn)) == 1
    conn.close()

    batch.handle_delete(jid, {"token": ["t"], "confirm": ["1"]})
    conn = tracker.connect()
    assert tracker.batch_jobs(conn) == []
    assert tracker.batch_schedules(conn) == []
    conn.close()


def test_parse_batch_path_accepts_the_new_actions():
    assert batch.parse_batch_path("/batch/7/schedules") == (7, "schedules")
    assert batch.parse_batch_path("/batch/7/delete") == (7, "delete")
    assert batch.parse_batch_path("/batch/new") == (None, "")


# ── 리뷰 fix round 1 — Critical·Important ────────────────────────────────

def test_new_job_does_not_launch_a_session_when_the_time_already_passed(
        tmp_path, monkeypatch):
    """`handle_new` 도 `handle_schedules` 의 new_row 갈래와 같은 ② 소진을
    해야 한다 — 잡 만들기와 기존 잡에 스케줄 추가하기는 사용자 쪽에서 같은
    버튼 모양의 같은 행동이다(리뷰 승격, Critical). 평일 09:00 스케줄을
    평일 15:00 에 만들면, 소진 안 하면 다음 tick(≤10분)이 그 자리에서
    ~390MB 짜리 주간보고 세션을 띄운다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    fired = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda *a, **k: (fired.append(1), ("l", 0, "bg"))[1])
    form = {"catalog_key": ["cut-gate-effect"], "name": [""],
            "new_preset": ["weekday"], "new_at": ["09:00"]}
    # 2026-08-21 은 금요일(평일) — 15:00 은 09:00 을 이미 지났다.
    code, body, loc = batch.handle_new(form, now="2026-08-21T15:00:00")
    assert code == 200 and loc.startswith("/batch?saved=")

    conn = tracker.connect()
    jid = tracker.batch_jobs(conn)[0]["id"]
    sched = tracker.batch_schedules(conn, jid)[0]
    conn.close()
    assert sched["last_run"] == "2026-08-21 09:00", \
        "오늘 몫이 소진 이관 안 됐다"
    assert fired == [], "잡 생성 자체가 세션을 띄웠다"

    batch.run_due(now="2026-08-21T15:05:00")
    assert fired == [], "생성 직후 tick 이 세션을 띄웠다"


def test_saving_an_already_consumed_slot_to_a_new_time_does_not_refire(
        tmp_path, monkeypatch):
    """carry-today 갈래 ①(이미 소진한 슬롯을 시각 변경으로 되살리는 경우)
    핀 — 기존 두 테스트는 둘 다 `last_run=None` 인 스케줄만 써서 갈래 ②와
    '건드리지 않음' 경로만 재고 있었다(리뷰 승격, Important). 08:30 몫을
    이미 쓴 스케줄을 **같은 날** 09:00 으로 옮긴다. 저장 시각(08:35)은
    새 09:00 이 아직 안 와 `is_due` 는 False 다 — 갈래 ①(carried)만 단독으로
    켜지는 창이라, 손으로 짠 조건이 갈라지면 여기서만 잡힌다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    fired = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda *a, **k: (fired.append(1), ("l", 0, "bg"))[1])
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, "wr", "cut-gate-effect", "주간보고")
    sid = tracker.batch_sched_add(conn, jid, "3", "08:30",
                                  last_run="2026-08-20 08:30")
    conn.close()
    form = {"sid": [str(sid)], f"preset_{sid}": ["custom"],
            f"dow_{sid}": ["3"], f"at_{sid}": ["09:00"]}
    batch.handle_schedules(jid, form, now="2026-08-20T08:35:00")

    conn = tracker.connect()
    s = tracker.batch_schedules(conn, jid)[0]
    conn.close()
    assert s["last_run"] == "2026-08-20 09:00", "갈래 ① 이 소진 이관 안 됐다"

    batch.run_due(now="2026-08-20T09:05:00")
    assert fired == [], \
        "이미 소진된 슬롯이 시각을 옮긴 뒤 09:00 이 지나자 다시 떴다"


def test_launch_passes_bypass_and_trusted_cwd(monkeypatch, tmp_path):
    """배치 세션은 무인이다 — 권한 명시 bypass(이슈 #267). 안 넘기면 auto 모드 분류기가 `git status` 까지 막고 세션이
    조용히 선다. 저장소를 밝히지 않은 세션 잡은 등록 저장소가 있어도 중립 작업 폴더에서 뜬다(이슈 #20179)."""
    import config
    from helpers import launch_from_registry
    conn = tracker.connect()
    launch_from_registry(monkeypatch, conn, tmp_path)
    conn.close()
    cwd = config.NEUTRAL_DIR
    sent = {}

    def fake_run_claude(payload, seq=None, display=None, **kw):
        sent.update(kw)
        return ("l", 0, "backgrounded · abc12345 · x")

    monkeypatch.setattr(batch.dispatch, "run_claude", fake_run_claude)
    fake_job(monkeypatch, "fake-push")
    job = _job(catalog_key="fake-push", id=7, key="fake-push")
    ok, _detail, _consume = batch._launch(job, _sched(dow="*", at="18:00"))
    assert ok
    assert sent.get("skip_perms") is True
    assert sent.get("cwd") == cwd


# ── 세션 잡이 뜨는 저장소(이슈 #20179 판 1 작업 3) ─────────────────────────────
#
# 카탈로그 session 항목은 `repo` 칸으로 제 저장소를 밝힌다. 칸이 없거나 비면 「저장소 없음」(중립 작업 폴더)이다 — 사이트
# 기본 저장소로 떨어지지 않는다. 값이 함수면 부를 때 푼다(관제소 저장소 키는 등록 표를 읽어야 안다).

def test_session_repo_reads_the_catalog_field():
    import repos
    assert batch.session_repo({"action": "session", "repo": "edge"}) == "edge"
    assert batch.session_repo({"action": "session", "repo": lambda: "claude"}) == "claude"
    assert batch.session_repo({"action": "session", "repo": lambda: ""}) == repos.NO_REPO
    assert batch.session_repo({"action": "session", "repo": ""}) == repos.NO_REPO
    assert batch.session_repo({"action": "session"}) == repos.NO_REPO      # 바깥 플러그인이 밝히지 않은 잡


def test_core_session_jobs_launch_in_the_console_repo(monkeypatch):
    """관제소 일(정리자·효과 측정)은 관제소 저장소에서 뜬다 — 등록 표에서 못 찾으면 「저장소 없음」이다."""
    import config
    import repos
    core = sorted(k for k, i in batch.CATALOG.items() if i.get("action") == "session")
    assert core == ["cut-gate-effect", "issue-steward"]
    for key in core:
        assert batch.session_repo(batch.CATALOG[key]) == config.SELF_REPO[0] == "claude", key
    monkeypatch.setattr(config, "SELF_REPO", ("", ""))
    for key in core:
        assert batch.session_repo(batch.CATALOG[key]) == repos.NO_REPO, key


def test_every_in_tree_session_job_names_its_repo(tmp_path):
    """플러그인을 켠 카탈로그에서 센다 — 핵심과 관제소 트리 안 플러그인의 session 항목은 모두 `repo` 칸을 둔다. 바깥 플러그인
    (개인 플러그인 경로)은 밝히지 않아도 된다(「저장소 없음」으로 뜬다). 배치 timer 와 같은 길(`_ensure_plugin_jobs`)을
    새 프로세스에서 탄다 — 루트 conftest 가 표를 테스트마다 핵심 기준으로 돌린다."""
    import json
    import os
    import sys
    wd = os.path.dirname(os.path.abspath(batch.__file__))
    env = dict(os.environ, WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"))
    env.pop("WATCHDOG_PLUGINS", None)
    code = ("import batch,json,os,plugin_registry as p;batch._ensure_plugin_jobs()\n"
            "def own(i):\n"
            "    n=i.get('plugin')\n"
            "    return not n or os.path.isfile(os.path.join(p.PLUGINS_DIR,n,'plugin.py'))\n"
            "s={k:i for k,i in batch.CATALOG.items() if i.get('action')=='session' and own(i)}\n"
            "print(json.dumps({'all':sorted(s),'bare':sorted(k for k,i in s.items() if 'repo' not in i),\n"
            "  'from_plugins':sorted(k for k,i in s.items() if i.get('plugin')),\n"
            "  'failed':sorted(f'{n}/{k}' for n,k in p.HEADLESS_FAILED)}))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         timeout=60, cwd=wd, env=env)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    # 그물이 죽지 않았다 — `_ensure_plugin_jobs` 는 적재 실패를 삼키므로 실패 목록과 stderr 를 따로 보고, 플러그인이 낸 session
    # 항목이 실제로 실렸는지 센다(핵심 항목만으로 초록이 나면 이 시험은 아무것도 안 지킨다).
    assert got["failed"] == [] and "적재 실패" not in out.stderr and "등록 실패" not in out.stderr, (got, out.stderr)
    assert {"cut-gate-effect", "issue-steward"} <= set(got["all"]), got
    assert got["from_plugins"], f"플러그인이 낸 session 항목이 하나도 안 실렸다: {got}"
    assert got["bare"] == [], f"저장소를 밝히지 않은 session 항목: {got['bare']}"


def test_launch_starts_a_declared_job_in_its_repo(monkeypatch, tmp_path):
    """`repo` 를 밝힌 잡은 그 저장소에 묶인 폴더에서 뜬다(밝히지 않은 잡은 위 시험처럼 중립 작업 폴더)."""
    from helpers import FAKE_MERGE_REPO_DEFAULT, launch_from_registry
    conn = tracker.connect()
    path = launch_from_registry(monkeypatch, conn, tmp_path)
    conn.close()
    sent = {}
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, seq=None, display=None, **kw:
                        (sent.update(kw), ("l", 0, "backgrounded · abc12345 · x"))[1])
    fake_job(monkeypatch, "fake-edge", {"name": "가짜 edge", "action": "session", "repo": FAKE_MERGE_REPO_DEFAULT,
                                        "seed": [("*", "09:00")], "payload": "가짜."})
    ok, _detail, _consume = batch._launch(_job(catalog_key="fake-edge", id=7, key="fake-edge"),
                                          _sched(dow="*", at="18:00"))
    assert ok and sent.get("cwd") == path


# ── 발사 거절 때 세션 잡을 tick 마다 쏘지 않기(이슈 #1155 Task 10 리뷰 반영) ──────────
#
# 등록 저장소를 못 풀면(`repos.NoLaunchRepo`) 카탈로그 session 잡은 그 tick 에 띄우지 않고 슬롯도 건드리지
# 않는다 — 같은 날 고치면 그대로 돈다. 알림은 하루 하나(날짜 든 dedup 키)다. 옛 길(`_launch` 의 거절 →
# 슬롯 되돌림 → 다음 tick 에 또 due → 「배치 실패」)은 자정까지 10분마다 폰을 울렸다.

REFUSE_DAY = "2026-08-20"        # 목요일


def _refusal_world(monkeypatch, tmp_path):
    """진짜 발사 자리 판정 + 못 만드는 중립 작업 폴더(저장소를 밝히지 않은 세션 잡이 뜨는 자리, 이슈 #20179 — 자리에 파일이
    있다) + session 잡 하나·command 잡 하나(둘 다 08:30). `blocker` 를 지우면 고친 것이다."""
    import config
    import helpers
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    fake_job(monkeypatch, "fake-sess")
    fake_job(monkeypatch, "fake-cmd", {"name": "가짜 명령", "action": "command", "run": "fake-run",
                                       "seed": [("*", "08:30")]})
    ran = []
    monkeypatch.setitem(batch.RUNNERS, "fake-run", lambda: (ran.append(1), (True, "ok"))[1])
    fired = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, seq=None, display=None, **kw:
                        (fired.append(seq), ("l", 0, "backgrounded · abc12345 · x"))[1])
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    conn = tracker.connect()
    mark_catalog_registered(conn)
    helpers.launch_from_registry(monkeypatch, conn, checkout)
    sess = tracker.batch_job_create(conn, "fake-sess", "fake-sess", "가짜 세션")
    tracker.batch_sched_add(conn, sess, "*", "08:30")
    cmd = tracker.batch_job_create(conn, "fake-cmd", "fake-cmd", "가짜 명령")
    tracker.batch_sched_add(conn, cmd, "*", "08:30")
    conn.close()
    blocker = tmp_path / "blocker"
    blocker.write_text("", encoding="utf-8")             # 중립 폴더 자리의 부모가 파일이다 — 못 만든다
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(blocker / "no-repo"))
    return {"sess": sess, "cmd": cmd, "fired": fired, "ran": ran, "blocker": blocker}


def _last_run(jid):
    conn = tracker.connect()
    try:
        return [s["last_run"] for s in tracker.batch_schedules(conn, jid)]
    finally:
        conn.close()


def _ledger(title):
    """알림 원장 행 — 발송처 호출 수는 벽시계(조용시간)에 따라 갈리므로 원장으로 잰다."""
    conn = tracker.connect()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT body, dedup, gate FROM notification WHERE title=? ORDER BY id", (title,))]
    finally:
        conn.close()


def test_refused_session_job_waits_without_firing_or_spamming(monkeypatch, tmp_path):
    w = _refusal_world(monkeypatch, tmp_path)
    launched_keys = []
    real_launch = batch._launch
    monkeypatch.setattr(batch, "_launch", lambda job, *a, **kw: (launched_keys.append(job["key"]),
                                                                  real_launch(job, *a, **kw))[1])
    before = _last_run(w["sess"])
    for t in ("08:35", "08:45"):
        batch.run_due(f"{REFUSE_DAY}T{t}:00")
    assert w["fired"] == [] and "fake-sess" not in launched_keys
    assert _last_run(w["sess"]) == before, "거절된 세션 잡의 슬롯을 건드렸다 — 같은 날 고쳐도 안 돈다"
    rows = _ledger("배치 세션 발사 거절")
    assert len(rows) == 2, rows                         # tick 마다 한 번 적고
    assert rows[0]["dedup"] == rows[1]["dedup"] and REFUSE_DAY in rows[0]["dedup"], rows
    assert rows[0]["gate"] != "dedup" and rows[1]["gate"] == "dedup", rows   # 폰엔 하루 한 번
    assert "중립 작업 폴더를 못 만들었다" in rows[0]["body"]
    assert _ledger("배치 실패") == [], "거절이 「배치 실패」로 샌다"


def test_refused_session_job_fires_once_binding_is_fixed(monkeypatch, tmp_path):
    w = _refusal_world(monkeypatch, tmp_path)
    batch.run_due(f"{REFUSE_DAY}T08:35:00")
    assert w["fired"] == []
    w["blocker"].unlink()                               # 같은 날 고쳤다
    launched, failed = batch.run_due(f"{REFUSE_DAY}T08:45:00")
    assert w["fired"] and (launched, failed) == (1, 0)
    assert _last_run(w["sess"]) == [f"{REFUSE_DAY} 08:30"]
    assert len(_ledger("배치 세션 발사 거절")) == 1       # 고친 뒤 tick 은 거절 알림을 안 낸다


def test_non_session_job_still_fires_while_sessions_are_refused(monkeypatch, tmp_path):
    w = _refusal_world(monkeypatch, tmp_path)
    launched, failed = batch.run_due(f"{REFUSE_DAY}T08:35:00")
    assert w["ran"] == [1] and (launched, failed) == (1, 0)
    assert _last_run(w["cmd"]) == [f"{REFUSE_DAY} 08:30"]
    assert w["fired"] == []


def test_untrusted_neutral_folder_holds_only_the_repo_less_jobs(monkeypatch, tmp_path):
    """거절은 저장소별로 잰다(이슈 #20179) — 중립 작업 폴더의 신뢰가 없으면 「저장소 없음」 잡만 붙들고, `edge` 와 관제소
    저장소를 밝힌 잡은 제 폴더에서 뜬다. 붙든 까닭 글에 어느 저장소인지가 든다."""
    import config
    import helpers
    import repos
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    fired = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, seq=None, display=None, **kw:
                        (fired.append((seq, kw.get("cwd"))), ("l", 0, "backgrounded · abc12345 · x"))[1])
    fake_job(monkeypatch, "fake-none")
    fake_job(monkeypatch, "fake-edge", {"name": "가짜 edge", "action": "session", "repo": "edge",
                                        "seed": [("*", "08:30")], "payload": "가짜 edge."})
    fake_job(monkeypatch, "fake-self", {"name": "가짜 관제소", "action": "session",
                                        "repo": lambda: config.SELF_REPO[0],
                                        "seed": [("*", "08:30")], "payload": "가짜 관제소."})
    edge_dir, self_dir = tmp_path / "edge", tmp_path / "self"
    edge_dir.mkdir()
    self_dir.mkdir()
    conn = tracker.connect()
    mark_catalog_registered(conn)
    helpers.launch_from_registry(monkeypatch, conn, edge_dir, key="edge")
    helpers.launch_from_registry(monkeypatch, conn, self_dir, key="wdself")
    # 관제소 저장소 = wdself. tick 안의 등록 다시 읽기(`config.repos_reload`)가 꽂힌 값을 버리고 다시 재므로 재는 함수를 덮는다.
    monkeypatch.setattr(config, "_measure_self_repo", lambda: ("wdself", ""))
    monkeypatch.setattr(config, "SELF_REPO", ("wdself", ""))
    ids = {}
    for key in ("fake-none", "fake-edge", "fake-self"):
        ids[key] = tracker.batch_job_create(conn, key, key, key)
        tracker.batch_sched_add(conn, ids[key], "*", "08:30")
    conn.close()
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: path != config.NEUTRAL_DIR)
    launched, failed = batch.run_due(f"{REFUSE_DAY}T08:35:00")
    assert (launched, failed) == (2, 0)
    assert sorted(fired) == sorted([(ids["fake-edge"], str(edge_dir)), (ids["fake-self"], str(self_dir))])
    assert _last_run(ids["fake-none"]) == [None], "붙든 잡의 슬롯을 건드렸다"
    rows = _ledger("배치 세션 발사 거절")
    assert len(rows) == 1 and repos.NO_REPO_NAME in rows[0]["body"], rows
    assert "세션 잡 1개" in rows[0]["body"], rows


def test_a_second_refused_repo_on_the_same_day_still_notifies(monkeypatch, tmp_path):
    """거절 알림의 하루 한 번은 저장소 묶음마다다 — 아침에 「저장소 없음」이 거절돼 울린 뒤 같은 날 `edge` 까지 거절되면 그
    알림이 앞 알림의 dedup 에 묻히지 않는다. 같은 묶음이 다시 거절되면 그때는 묻힌다."""
    import config
    import helpers
    import repos
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, seq=None, display=None, **kw: ("l", 0, "backgrounded · abc12345 · x"))
    fake_job(monkeypatch, "fake-none")
    fake_job(monkeypatch, "fake-edge", {"name": "가짜 edge", "action": "session", "repo": "edge",
                                        "seed": [("*", "08:40")], "payload": "가짜 edge."})
    edge_dir = tmp_path / "edge"
    edge_dir.mkdir()
    conn = tracker.connect()
    mark_catalog_registered(conn)
    helpers.launch_from_registry(monkeypatch, conn, edge_dir, key="edge")
    for key, at in (("fake-none", "08:30"), ("fake-edge", "08:40")):
        tracker.batch_sched_add(conn, tracker.batch_job_create(conn, key, key, key), "*", at)
    conn.close()
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: path != config.NEUTRAL_DIR)
    batch.run_due(f"{REFUSE_DAY}T08:35:00")              # 저장소 없음만 거절
    edge_dir.rmdir()                                     # edge 체크아웃을 옮겼다
    batch.run_due(f"{REFUSE_DAY}T08:45:00")              # 저장소 없음 + edge 거절
    batch.run_due(f"{REFUSE_DAY}T08:55:00")              # 같은 묶음 다시
    rows = _ledger("배치 세션 발사 거절")
    assert len(rows) == 3, rows
    assert "edge" not in rows[0]["body"] and "edge" in rows[1]["body"], rows
    assert [r["gate"] == "dedup" for r in rows] == [False, False, True], rows
    assert rows[0]["dedup"] != rows[1]["dedup"] == rows[2]["dedup"], rows


def test_refusal_notice_lists_every_refused_repo_before_the_reasons(monkeypatch, tmp_path):
    """알림 본문은 400자에서 잘린다 — 거절된 저장소 이름은 모두 앞에 모으고 사유는 뒤에 싣는다(이슈 #20179).
    사유가 길어도 뒤쪽 저장소 이름이 잘려 나가지 않는다."""
    import config
    import helpers
    import repos
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, seq=None, display=None, **kw: ("l", 0, "backgrounded · abc12345 · x"))
    fake_job(monkeypatch, "fake-none")
    fake_job(monkeypatch, "fake-edge", {"name": "가짜 edge", "action": "session", "repo": "edge",
                                        "seed": [("*", "08:30")], "payload": "가짜 edge."})
    edge_dir = tmp_path / "edge"
    edge_dir.mkdir()
    conn = tracker.connect()
    mark_catalog_registered(conn)
    helpers.launch_from_registry(monkeypatch, conn, edge_dir, key="edge")
    for key in ("fake-none", "fake-edge"):
        tracker.batch_sched_add(conn, tracker.batch_job_create(conn, key, key, key), "*", "08:30")
    conn.close()
    edge_dir.rmdir()
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)

    def refuse(*, repo=None, kind="launch"):
        raise repos.NoLaunchRepo("긴 사유 " * 60)
    monkeypatch.setattr(batch.dispatch, "launch_place_open", refuse)
    batch.run_due(f"{REFUSE_DAY}T08:35:00")
    body = _ledger("배치 세션 발사 거절")[0]["body"]
    assert len(body) <= 400
    names = [repos.NO_REPO_NAME, "edge"]
    cut = body.index("긴 사유")
    assert all(n in body[:cut] for n in names), body
    assert all(body.count(n) == 1 for n in names), body      # 이름은 앞에 한 번만 — 사유 쪽에 되풀이하지 않는다


# ── 실행 이력의 참조 링크(이슈 #715 작업 5) ──────────────────────────────
#
# 「세션 abcd1234 발사」와 「#N」 이 글자로만 남아, 방금 뜬 세션도 이슈도 한
# 번에 못 열었다. 세션은 **세션 제공자가 풀어 줄 때만** 링크한다 — 없는 세션의
# 대화 링크는 404 가 200+에러페이지로 마스킹돼 죽은 링크가 된다. 제공자는
# `helpers.fake_sessions` 대역이다(핵심 테스트는 ai_sessions 를 import 하지 않는다).
# 앞자리 판정·연결 하나·질의 하나는 제공자 쪽 그물(`test_ai_sessions.py`)이 잰다.

def _job_with_run(conn, detail):
    jid = tracker.batch_job_create(conn, "a", "cut-gate-effect", "잡")
    sid = tracker.batch_sched_add(conn, jid, "3", "08:30")
    tracker.batch_mark_run(conn, jid, sid, "08:30", True, detail)
    return jid


def test_run_history_links_live_session(tmp_path, monkeypatch):
    full = "abcd1234-0000-4000-8000-00000000ffff"
    fake_sessions(monkeypatch, refs=[full])
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    mark_catalog_registered(conn)
    _job_with_run(conn, "세션 abcd1234 발사")
    conn.close()

    html = batch.render_page("t", now=THU)
    assert f'href="/ai/s/claude-code/{full}"' in html
    assert "abcd1234" in html


def test_run_history_leaves_dead_session_as_text(tmp_path, monkeypatch):
    """색인에 없는 세션은 링크하지 않는다 — 죽은 링크보다 글자가 정직하다."""
    fake_sessions(monkeypatch)
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    mark_catalog_registered(conn)
    _job_with_run(conn, "세션 deadbeef 발사")
    conn.close()

    html = batch.render_page("t", now=THU)
    assert "/ai/s/claude-code/" not in html
    assert "deadbeef" in html


def test_run_history_links_existing_issue_only(tmp_path, monkeypatch):
    fake_sessions(monkeypatch)
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    mark_catalog_registered(conn)
    iid = tracker.create(conn, "실존", size="M")
    gone = iid + 9999
    _job_with_run(conn, f"결정 재개: #{iid} / 없는 것 #{gone}")
    conn.close()

    html = batch.render_page("t", now=THU)
    assert f'<a href="/issues/{iid}">#{iid}</a>' in html
    assert f"/issues/{gone}" not in html
    assert f"#{gone}" in html


def test_detail_without_refs_links_nothing():
    """`refs` 를 안 받은 상세 줄은 **아무것도 안 건다**(이슈 #715 최종 리뷰).

    빈 dict 에서 `refs.get("issues")` 는 `None` 이고, `ui.link_refs` 는 그
    값을 "확인 안 함"으로 읽어 본문의 번호를 전부 링크한다 — 이 브랜치에
    남아 있던 유일한 fail-open 이었다. 정적 그물은 `None` 리터럴만 보므로
    이 호출(`Call` 의 반환값)은 그쪽에서 안 걸린다."""
    out = batch._detail_html("결정 재개: #12345")
    assert "/issues/" not in out
    assert "#12345" in out


def test_run_history_resolves_every_session_in_one_call(tmp_path, monkeypatch):
    """세션 확인은 **화면 한 장에 한 번**이다(이슈 #715 리뷰 1차 Important 1).

    앞자리마다 묻으면 그 수만큼 연결이 열린다 — `/batch` 는 카탈로그 잡 19개 ×
    이력 6행이라 수십 개가 되고, mangru 가 잠겨 있으면 거기에 2초 타임아웃이
    곱해진다. 그래서 중복을 없앤 앞자리를 `resolve_refs` 한 번에 넘긴다(그 한
    번이 연결 하나·질의 하나인지는 `test_ai_sessions.py` 가 잰다)."""
    fulls = [f"abcd123{i}-0000-4000-8000-00000000fff{i}" for i in range(3)]
    fake = fake_sessions(monkeypatch, refs=fulls)
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    mark_catalog_registered(conn)
    jid = tracker.batch_job_create(conn, "a", "cut-gate-effect", "잡")
    sid = tracker.batch_sched_add(conn, jid, "3", "08:30")
    for f in fulls + [fulls[0]]:          # 하나는 일부러 중복
        tracker.batch_mark_run(conn, jid, sid, "08:30", True,
                               f"세션 {f[:8]} 발사")
    conn.close()

    html = batch.render_page("t", now=THU)

    asked = [c for c in fake.calls if c[0] in ("resolve_refs", "resolve_ref")]
    assert asked == [("resolve_refs", sorted(f[:8] for f in fulls))], asked
    for f in fulls:
        assert f'href="/ai/s/claude-code/{f}"' in html


def test_run_history_without_provider_leaves_session_as_text(tmp_path, monkeypatch):
    """세션 제공자가 없으면(콘솔 밖, mangru 를 끈 설치) 발사 줄은 링크 없는 글자다."""
    no_sessions(monkeypatch)
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    mark_catalog_registered(conn)
    _job_with_run(conn, "세션 abcd1234 발사")
    conn.close()

    html = batch.render_page("t", now=THU)
    assert "/ai/s/" not in html
    assert "세션 abcd1234 발사" in html


# ── 세션 잡의 초록은 「발사함」(이슈 #2006) ──────────────────────────────
#
# 세션 잡의 ok 는 세션을 띄웠다는 기록뿐이다. edge-push 가 「성공」인데 origin/develop 이 안 움직인 날(세션이 게이트
# 빨강으로 push 를 보류) 사람이 origin 을 90분 들여다봤다 — 화면이 그 둘을 같은 말로 부르면 안 된다.

def _run(ok=1, detail="세션 abcd1234 발사", at="2026-08-20T08:30:00"):
    return {"at": at, "ok": ok, "detail": detail}


def test_run_label_session_job_says_launched_not_success():
    sess = _job(catalog_key="cut-gate-effect")
    cmd = _job(catalog_key="issue-triage")
    assert batch.is_session_job(sess) and not batch.is_session_job(cmd)
    assert batch.run_label(sess, 1, "세션 abcd1234 발사") == "발사함"
    assert batch.run_label(sess, 1, "[수동] 세션 abcd1234 발사\n모델 opus") == "발사함"
    assert batch.run_label(sess, 1, "발사(id 못 읽음)") == "발사함"
    assert batch.run_label(sess, 1, "[수동] 게이트 — 발사 안 함: 진행 중인 push 세션") == "건너뜀"
    assert batch.run_label(sess, 1, "건너뜀 — 18:00 스케줄에 흡수") == "건너뜀"
    assert batch.run_label(sess, 0, "발사 실패 rc=1: x") == "실패"
    assert batch.run_label(cmd, 1, "queued #3") == "성공"
    assert batch.run_label(cmd, 0, "queued #3") == "실패"
    # 저장소 `session` 작업은 카탈로그 밖이라 `is_session_job` 이 모른다 — 상세 첫 줄로 안다
    repo = _job(catalog_key="", repo_key="rk")
    assert batch.run_label(repo, 1, "세션 abcd1234 발사") == "발사함"
    assert batch.run_label(repo, 1, "종료 0") == "성공"


def _runs_html(html):
    return re.findall(r"<li [^>]*>(.*?)</li>", html, re.S)


def _tail_html(html):
    return html[html.index('<span class="bt-tail">'):html.index("</summary>")]


def test_session_job_card_says_launched_with_where_the_result_is():
    job = _job(catalog_key="cut-gate-effect")
    runs = [_run(), _run(at="2026-08-19T08:30:00"),
            _run(detail="게이트 — 발사 안 함: 조건 아님", at="2026-08-18T08:30:00"),
            _run(ok=0, detail="발사 실패 rc=1: x", at="2026-08-17T08:30:00")]
    html = batch._job_card("t", job, [_sched()], runs, THU)
    tail = _tail_html(html)
    assert "지난 발사 08-20 08:30" in tail and "성공" not in tail
    hist = _runs_html(html)
    assert ["발사함" in h for h in hist] == [True, True, False, False]
    assert f'title="{batch.SESSION_RESULT_NOTE}"' in hist[0]      # 결과가 어디 있는지 툴팁
    assert ">건너뜀<" in hist[2] and ">실패<" in hist[3]
    assert f'title="{batch.SKIP_NOTE}"' in hist[2]                # 건너뜀도 뜻을 툴팁으로(r3 판단 68)
    assert "성공" not in "".join(hist)


def test_run_marks_one_icon_one_meaning():
    """지난 실행 줄 아이콘(r3 판단 66) — 초록은 확인된 「성공」에만, 발사함·시작함은 회색 재생, 건너뜀은 회색 체크, 모름은 닿지 않음."""
    assert batch._RUN_MARK == {"실패": ("bad", "report_problem"), "건너뜀": ("idle", "check"), "모름": ("idle", "cloud_off"),
                               "시작함": ("idle", "play_circle"), batch.LAUNCHED_LABEL: ("idle", "play_circle")}
    assert batch.SKIP_NOTE.startswith("「건너뜀」은 예정대로 돌았지만 띄울 일이 없었다는 기록이다")


def test_command_job_card_keeps_success():
    job = _job(catalog_key="issue-triage")
    runs = [_run(detail="queued #3"), _run(detail="queued #2", at="2026-08-19T08:30:00")]
    html = batch._job_card("t", job, [_sched()], runs, THU)
    assert "지난 성공 08-20 08:30" in _tail_html(html) and "발사" not in _tail_html(html)
    assert batch.SESSION_RESULT_NOTE not in html
    assert all(">성공<" in h for h in _runs_html(html))


def test_batch_page_carries_session_result_note(tmp_path, monkeypatch):
    no_sessions(monkeypatch)
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    mark_catalog_registered(conn)
    _job_with_run(conn, "세션 abcd1234 발사")
    conn.close()

    html = batch.render_page("t", now=THU)
    assert f'<p class="meta">{batch.SESSION_RESULT_NOTE}</p><p class="meta">{batch.SKIP_NOTE}</p>' in html
    assert "발사함" in html and "안 띄움" not in html

# ── next_run_at — 다음 회차 시각(이슈 #2415 Task 3) ─────────────────────────

SAT_NIGHT = _dt.datetime(2026, 12, 5, 21, 18)      # 토요일 21:18


def _push_job(conn, key="fake-push", catalog_key="fake-push", repo_key=""):
    jid = tracker.batch_job_create(conn, key, catalog_key, "push", repo_key=repo_key)
    for at in ("06:20", "11:20", "17:20"):
        tracker.batch_sched_add(conn, jid, "0,1,2,3,4", at)
    return jid


def test_next_run_at_returns_datetime():
    conn = tracker.connect()
    try:
        _push_job(conn)
        assert batch.next_run_at(conn, "fake-push", SAT_NIGHT) == _dt.datetime(2026, 12, 7, 6, 20)
        # 평일 낮이면 그날 다음 회차
        assert batch.next_run_at(conn, "fake-push", _dt.datetime(2026, 12, 7, 9, 0)) \
            == _dt.datetime(2026, 12, 7, 11, 20)
    finally:
        conn.close()


def test_next_run_at_none_cases():
    """잡 행 없음 · 잡 꺼짐 · 켜진 스케줄 없음 — 셋 다 None(꼬리가 「None 예정」을 안 쓰게)."""
    conn = tracker.connect()
    try:
        assert batch.next_run_at(conn, "no-such-job", SAT_NIGHT) is None
        jid = _push_job(conn)
        tracker.batch_set_enabled(conn, jid, False)
        assert batch.next_run_at(conn, "fake-push", SAT_NIGHT) is None
        tracker.batch_set_enabled(conn, jid, True)
        conn.execute("UPDATE batch_schedule SET enabled=0 WHERE job_id=?", (jid,))
        conn.commit()
        assert batch.next_run_at(conn, "fake-push", SAT_NIGHT) is None
        # 스케줄이 하나도 없는 잡
        tracker.batch_job_create(conn, "bare", "bare", "빈 잡")
        assert batch.next_run_at(conn, "bare", SAT_NIGHT) is None
    finally:
        conn.close()


def test_next_run_at_finds_repo_job_by_key():
    """저장소 작업 행은 catalog_key 가 빈 값이다 — 잡 표 `key` 칸으로 찾는다."""
    conn = tracker.connect()
    try:
        _push_job(conn, key="repo.rk.prewarm", catalog_key="", repo_key="rk")
        assert batch.next_run_at(conn, "repo.rk.prewarm", SAT_NIGHT) == _dt.datetime(2026, 12, 7, 6, 20)
        assert batch.job_by_key(conn, "repo.rk.prewarm")["repo_key"] == "rk"
        assert batch.job_by_key(conn, "") is None
    finally:
        conn.close()


def test_merge_hook_last_reads_last_runs(conn, monkeypatch):
    """머지 뒤 훅의 마지막 실행(#2413 판 3) — 켜진 merge 잡만, 만든 순, 마지막 실행은 질의 한 번."""
    jid = tracker.batch_job_create(conn, "repo.watchdog.public-publish", "", "공개 발행", repo_key="watchdog",
                                   trigger="merge")
    tracker.batch_job_create(conn, "repo.watchdog.off-hook", "", "꺼진 훅", False, repo_key="watchdog",
                             trigger="merge")
    tracker.batch_job_create(conn, "repo.claude.deploy", "", "남의 훅", repo_key="claude", trigger="merge")
    tracker.batch_job_create(conn, "repo.watchdog.nightly", "", "스케줄 잡", repo_key="watchdog")
    tracker.batch_mark_run(conn, jid, None, "", False, "실패")
    tracker.batch_mark_run(conn, jid, None, "", True, "통과")
    last_at = conn.execute("SELECT at FROM batch_run WHERE job_id=? ORDER BY id DESC LIMIT 1", (jid,)).fetchone()[0]
    calls = {"n": 0}
    real = tracker.batch_last_runs

    def counting(c):
        calls["n"] += 1
        return real(c)
    monkeypatch.setattr(tracker, "batch_last_runs", counting)
    assert batch.merge_hook_last(conn, "watchdog") == [{"name": "공개 발행", "at": last_at, "ok": True}]
    assert calls["n"] == 1
    tracker.batch_job_create(conn, "repo.watchdog.second", "", "둘째 훅", repo_key="watchdog", trigger="merge")
    out = batch.merge_hook_last(conn, "watchdog")
    assert [x["name"] for x in out] == ["공개 발행", "둘째 훅"]
    assert out[1] == {"name": "둘째 훅", "at": None, "ok": None}
    assert batch.merge_hook_last(conn, "nope") == []


# ── 거르기 칸(이슈 #20007 판 4) ────────────────────────────────────────────

def test_batch_page_has_a_filter_box_tile_names_and_folds_the_rest(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    mark_catalog_registered(conn)
    tracker.batch_job_create(conn, "a", "cut-gate-effect", '가 <"잡">')
    tracker.batch_job_create(conn, "b", "issue-steward", "나잡")
    conn.close()
    with LiveConsole() as lc:                                   # 라우트가 주소 q 를 넘긴다
        code, html = lc.get("/batch?q=%20%3C%EA%B0%80%3E%20")
    assert code == 200
    body = html[html.index('<div class="fbox-bar">'):]
    inp = re.search(r"<input [^>]*data-wd-filter[^>]*>", body).group(0)
    assert 'value="&lt;가&gt;"' in inp and 'data-unit="배치"' in inp and 'placeholder="배치 이름 필터"' in inp
    assert 'data-wd-lst="[data-wd-tiles]"' in inp
    assert 'data-title="가 &lt;&quot;잡&quot;&gt;"' in body and 'data-title="나잡"' in body
    assert body.count('<span class="bt-name" data-wd-name ') == 2
    # 차례: 칸 → 묶음 뿌리 → 0건 줄 → 접는 절(새 잡 카드·설명 줄) → 공용 모듈 → 착지 모듈 → 화면 엔진
    marks = ['<div data-wd-tiles>', '<div class="fbox-zero" data-wd-fzero data-subj="배치가" hidden>',
             '<div data-wd-fhide><details class="card"><summary>새 잡 만들기', batch.SESSION_RESULT_NOTE,
             f'</div><script>{ui.FILTERBOX_JS}</script><script>{ui.LANDING_JS}</script><script>{ui.LISTFIND_JS}</script>']
    at = [body.index(m) for m in marks]
    assert at == sorted(at), at
    assert 'value=""' in re.search(r"<input [^>]*data-wd-filter[^>]*>", batch.render_page("t", now=THU)).group(0)


def test_repo_job_card_is_not_marked_as_never_firing():
    """저장소 선언 작업은 카탈로그에 없어도 `run_due` 가 띄운다 — 「자동 발사 안 함」은 카탈로그에서 사라진 잡에만 선다
    (이슈 #20121, 주기로 옮긴 공개 발행이 안 도는 것처럼 보였다)."""
    job = {"id": 1, "key": "repo.x.pub", "name": "공개 발행", "enabled": 1, "catalog_key": "", "repo_key": "x",
           "trigger": "schedule", "last_run": None, "last_status": "", "model": "", "effort": "", "payload": "",
           "action": "session"}
    now = "2026-12-08T23:00:00"
    assert "자동 발사 안 함" not in batch._job_card("t", job, [], [], now)
    assert "자동 발사 안 함" in batch._job_card("t", dict(job, key="gone", repo_key=""), [], [], now)
