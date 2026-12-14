"""달력 미러 — 표 생성·소유권 게이트·pull/push.

구글은 안 탄다. subprocess 경계는 주입으로 끊고, 이 파일은 **무엇을 보내고
무엇을 안 보내는지**만 잰다.
"""
import os
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다
import tracker  # noqa: E402


def test_cal_event_table_exists():
    conn = tracker.connect()
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(cal_event)")}
    assert {"id", "cal_id", "title", "start_at", "end_at", "allday",
            "location", "body", "category", "issue_id", "owned",
            "etag", "dirty", "deleted", "synced"} <= cols


def test_cal_settings_default_empty():
    conn = tracker.connect()
    assert tracker.setting_get(conn, "cal.work_id") == ""
    assert tracker.setting_get(conn, "cal.sync_token") == ""


import calsync  # noqa: E402


def _rec(eid="e1", owned=1, cal="cal-1", start="2026-08-25T10:00:00+09:00"):
    return {"id": eid, "cal_id": cal, "title": "일정", "start_at": start,
            "end_at": "2026-08-25T11:00:00+09:00", "allday": 0,
            "location": "", "body": "", "category": "", "issue_id": None,
            "owned": owned, "etag": '"a"'}


def test_upsert_then_read_back():
    conn = tracker.connect()
    calsync.upsert(conn, _rec())
    row = conn.execute("SELECT * FROM cal_event WHERE id='e1'").fetchone()
    assert row["title"] == "일정" and row["owned"] == 1


def test_upsert_is_idempotent_and_updates():
    conn = tracker.connect()
    calsync.upsert(conn, _rec())
    r2 = _rec(); r2["title"] = "바뀐 제목"
    calsync.upsert(conn, r2)
    rows = conn.execute("SELECT title FROM cal_event WHERE id='e1'").fetchall()
    assert len(rows) == 1 and rows[0]["title"] == "바뀐 제목"


def test_upsert_does_not_clear_dirty():
    """pull 이 dirty 를 지우면 아직 안 나간 로컬 변경이 증발한다."""
    conn = tracker.connect()
    calsync.upsert(conn, _rec())
    conn.execute("UPDATE cal_event SET dirty=1"); conn.commit()
    calsync.upsert(conn, _rec())
    assert conn.execute("SELECT dirty FROM cal_event WHERE id='e1'"
                        ).fetchone()["dirty"] == 1


def test_pending_push_excludes_not_owned():
    """구글 앱에서 사람이 만든 일정(owned=0)은 어떤 경로로도 push 되지 않는다."""
    conn = tracker.connect()
    calsync.upsert(conn, _rec(eid="mine", owned=1))
    calsync.upsert(conn, _rec(eid="theirs", owned=0))
    conn.execute("UPDATE cal_event SET dirty=1"); conn.commit()
    assert {r["id"] for r in calsync.pending_push(conn)} == {"mine"}


def test_pending_push_excludes_clean_rows():
    conn = tracker.connect()
    calsync.upsert(conn, _rec(eid="clean", owned=1))
    assert calsync.pending_push(conn) == []


def test_mark_local_move_refuses_not_owned():
    conn = tracker.connect()
    calsync.upsert(conn, _rec(eid="theirs", owned=0))
    ok = calsync.mark_local_move(conn, "theirs", "2026-08-26T10:00:00+09:00",
                                 "2026-08-26T11:00:00+09:00")
    row = conn.execute("SELECT * FROM cal_event WHERE id='theirs'").fetchone()
    assert ok is False
    assert row["start_at"] == "2026-08-25T10:00:00+09:00"   # 안 바뀌었다
    assert row["dirty"] == 0


def test_mark_local_move_marks_owned_dirty():
    conn = tracker.connect()
    calsync.upsert(conn, _rec(eid="mine", owned=1))
    ok = calsync.mark_local_move(conn, "mine", "2026-08-26T10:00:00+09:00",
                                 "2026-08-26T11:00:00+09:00")
    row = conn.execute("SELECT * FROM cal_event WHERE id='mine'").fetchone()
    assert ok is True
    assert row["start_at"] == "2026-08-26T10:00:00+09:00"
    assert row["dirty"] == 1


def test_mark_local_move_on_unknown_id_is_false():
    conn = tracker.connect()
    assert calsync.mark_local_move(conn, "없는id", "a", "b") is False


import json  # noqa: E402


def test_pull_upserts_records_from_gcal_json():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    payload = json.dumps([_rec(eid="g1"), _rec(eid="g2", owned=0)])

    def fake_run(argv):
        assert "--json" in argv, "미러는 사람용 출력을 파싱하지 않는다"
        assert "--cal" in argv and "cal-1" in argv
        return payload

    out = calsync.pull(conn, run=fake_run)
    assert out["upserted"] == 2
    assert {r["id"] for r in conn.execute("SELECT id FROM cal_event")} == {"g1", "g2"}


def test_pull_without_work_id_does_nothing():
    """전용 캘린더가 아직 없으면 조용히 0 — primary 로 폴백하면 개인 일정이
    미러에 섞이고, 그 뒤 push 경로가 그걸 우리 것으로 오인할 표면이 생긴다."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "")
    called = []
    out = calsync.pull(conn, run=lambda argv: called.append(argv) or "[]")
    assert out["upserted"] == 0 and called == []


def test_pull_preserves_dirty_rows():
    """로컬에서 옮겼는데 아직 안 나간 행을 pull 이 옛 값으로 되돌리면 안 된다."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="g1"))
    calsync.mark_local_move(conn, "g1", "2026-08-30T09:00:00+09:00",
                            "2026-08-30T10:00:00+09:00")
    calsync.pull(conn, run=lambda argv: json.dumps([_rec(eid="g1")]))
    row = conn.execute("SELECT * FROM cal_event WHERE id='g1'").fetchone()
    assert row["start_at"] == "2026-08-30T09:00:00+09:00"
    assert row["dirty"] == 1


def test_pull_survives_broken_json():
    """gcal 이 사람용 오류 문장을 stdout 으로 낼 수 있다 — 한 사이클이 죽어도
    다음 주기가 돌아야 한다."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    out = calsync.pull(conn, run=lambda argv: "없는 캘린더입니다")
    assert out["upserted"] == 0 and out.get("error")


def test_pull_survives_subprocess_failure():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")

    def boom(argv):
        raise RuntimeError("구글이 500 을 냈다")

    out = calsync.pull(conn, run=boom)
    assert out["upserted"] == 0 and "500" in out.get("error", "")


def test_push_sends_dirty_owned_and_clears_flag():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="mine", owned=1))
    calsync.mark_local_move(conn, "mine", "2026-08-30T09:00:00+09:00",
                            "2026-08-30T10:00:00+09:00")
    seen = []
    out = calsync.push(conn, run=lambda a: seen.append(a) or json.dumps(_rec()))
    assert out == {"pushed": 1, "failed": 0}
    assert conn.execute("SELECT dirty FROM cal_event WHERE id='mine'"
                        ).fetchone()["dirty"] == 0
    argv = seen[0]
    assert "update" in argv and "--cal" in argv and "cal-1" in argv
    assert "2026-08-30 09:00" in argv, "gcal update 의 시각 형식이 아니다"


def test_push_keeps_dirty_when_google_fails():
    """실패를 삼키고 dirty 를 지우면 변경이 조용히 증발한다 — 사용자는 옮긴
    일정이 다음 pull 에 되돌아오는 것만 보고 원인은 아무 데도 안 남는다."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="mine", owned=1))
    calsync.mark_local_move(conn, "mine", "2026-08-30T09:00:00+09:00",
                            "2026-08-30T10:00:00+09:00")

    def boom(argv):
        raise RuntimeError("구글이 500 을 냈다")

    assert calsync.push(conn, run=boom) == {"pushed": 0, "failed": 1}
    assert conn.execute("SELECT dirty FROM cal_event WHERE id='mine'"
                        ).fetchone()["dirty"] == 1


def test_push_never_touches_not_owned():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="theirs", owned=0))
    conn.execute("UPDATE cal_event SET dirty=1 WHERE id='theirs'"); conn.commit()
    calls = []
    out = calsync.push(conn, run=lambda a: calls.append(a) or "{}")
    assert out == {"pushed": 0, "failed": 0} and calls == []


def test_push_sends_allday_flag():
    """종일을 시각으로 보내면 구글이 400 을 내거나 날짜가 밀린다."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    r = _rec(eid="ad", owned=1); r["allday"] = 1
    r["start_at"], r["end_at"] = "2026-08-30", "2026-08-31"
    calsync.upsert(conn, r)
    conn.execute("UPDATE cal_event SET dirty=1 WHERE id='ad'"); conn.commit()
    seen = []
    calsync.push(conn, run=lambda a: seen.append(a) or json.dumps(_rec()))
    assert "--allday" in seen[0] and "2026-08-30" in seen[0]


def test_sync_runs_pull_then_push(monkeypatch):
    """순서가 뒤집히면 방금 민 변경을 이어지는 pull 이 서버의 옛 값으로 덮을
    창이 열린다(push 직후 반영엔 지연이 있다).

    `pull_personal` 도 함께 스텁한다 — 안 그러면 `run` 기본값이 `None` 으로
    떨어져 진짜 `_run` 이 진짜 `gcal.py` 를 셸아웃한다(리뷰 확인 — 이 구멍으로
    전체 스위트가 매번 개인 구글 캘린더를 실제로 읽고 있었다). 순서와
    `sync()` 반환의 `"personal"` 키를 함께 고정해, 세 호출 중 하나가
    빠지거나 자리가 바뀌면 이 테스트가 잡는다."""
    conn = tracker.connect()
    order = []
    monkeypatch.setattr(calsync, "pull",
                        lambda c, **k: order.append("pull") or {"upserted": 0})
    monkeypatch.setattr(calsync, "pull_personal",
                        lambda c, **k: order.append("personal") or {"upserted": 7,
                                                                    "gone": 0})
    monkeypatch.setattr(calsync, "push",
                        lambda c, **k: order.append("push") or {"pushed": 0,
                                                                "failed": 0})
    r = calsync.sync(conn)
    assert order == ["pull", "personal", "push"]
    assert r["personal"] == {"upserted": 7, "gone": 0}


# ---- 독립 리뷰 반영(I-2·I-3·I-4) ----

def test_push_does_not_send_title():
    """이동 push 가 제목을 보내면 폰에서 고친 제목이 미러의 옛 값으로 덮인다
    (dirty 행은 pull 이 건너뛰므로 미러엔 옛 제목이 남아 있다)."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="mine", owned=1))
    calsync.mark_local_move(conn, "mine", "2026-08-30T09:00:00+09:00",
                            "2026-08-30T10:00:00+09:00")
    seen = []
    calsync.push(conn, run=lambda a: seen.append(a) or json.dumps(_rec()))
    assert "--title" not in seen[0], "이동 push 가 제목을 되민다"


def test_push_skips_rows_from_another_calendar():
    """전용 캘린더가 바뀌면 옛 행이 옛 id 로 새 캘린더에 patch 되어 404 →
    dirty 유지 → 5분마다 영구 재시도가 된다."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-new")
    calsync.upsert(conn, _rec(eid="old", owned=1, cal="cal-old"))
    conn.execute("UPDATE cal_event SET dirty=1"); conn.commit()
    calls = []
    out = calsync.push(conn, run=lambda a: calls.append(a) or "{}")
    assert out == {"pushed": 0, "failed": 0} and calls == []


def test_push_still_sends_rows_of_the_current_calendar():
    """좁히기가 과해서 정상 행까지 막으면 안 된다(양 상태 확인)."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="cur", owned=1, cal="cal-1"))
    conn.execute("UPDATE cal_event SET dirty=1"); conn.commit()
    out = calsync.push(conn, run=lambda a: json.dumps(_rec()))
    assert out == {"pushed": 1, "failed": 0}


def test_pull_window_includes_the_past():
    """gcal list 의 time_min 은 오늘 00:00 이라 --from 없이는 과거가 통째로
    빠진다 — 월 뷰가 이번 달 앞부분을 그려야 한다."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    seen = []
    calsync.pull(conn, run=lambda a: seen.append(a) or "[]")
    assert "--from" in seen[0], "과거 창이 없다"
    import datetime as _d
    frm = _d.date.fromisoformat(seen[0][seen[0].index("--from") + 1])
    assert frm < _d.date.today(), "--from 이 과거가 아니다"


def _pull_with(conn, recs):
    """pull 을 주입 run 으로 돌린다 — 구글은 안 탄다."""
    import json as _json
    return calsync.pull(conn, run=lambda argv: _json.dumps(recs))


def test_원격에서_사라진_행은_삭제_표시된다():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    _pull_with(conn, [_rec(eid="g1", start=tracker.today_str() + "T10:00:00+09:00")])
    r = _pull_with(conn, [])
    assert r["gone"] == 1
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='g1'"
                        ).fetchone()["deleted"] == 1


def test_아직_안_나간_로컬_변경은_안_지운다():
    # dirty 인 행은 pull 응답에 없는 게 정상이다(로컬에서 막 만든 것) —
    # 지우면 사용자가 방금 만든 일정이 눈앞에서 사라진다.
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    _pull_with(conn, [_rec(eid="g1", start=tracker.today_str() + "T10:00:00+09:00")])
    conn.execute("UPDATE cal_event SET dirty=1 WHERE id='g1'")
    conn.commit()
    r = _pull_with(conn, [])
    assert r["gone"] == 0
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='g1'"
                        ).fetchone()["deleted"] == 0


def test_창_밖_행은_안_건드린다():
    # pull 창은 -45일 ~ +90일이다. 그 밖의 행이 응답에 없는 것은 '지워졌다' 가
    # 아니라 '안 물어봤다' 이다 — 이 둘을 뭉치면 옛 일정이 통째로 증발한다.
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="old", start="2020-01-01T10:00:00+09:00"))
    r = _pull_with(conn, [])
    assert r["gone"] == 0
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='old'"
                        ).fetchone()["deleted"] == 0


def test_다른_캘린더_행은_안_건드린다():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="p1", cal="personal@example.com", owned=0,
                              start=tracker.today_str() + "T10:00:00+09:00"))
    r = _pull_with(conn, [])
    assert r["gone"] == 0
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='p1'"
                        ).fetchone()["deleted"] == 0


def test_아직_한_번도_안_나간_로컬_생성분은_안_지운다():
    # `local:` id 는 구글에 아직 없다 — 응답에 없는 게 당연하다.
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="local:abc",
                              start=tracker.today_str() + "T10:00:00+09:00"))
    conn.execute("UPDATE cal_event SET dirty=0 WHERE id='local:abc'")
    conn.commit()
    assert _pull_with(conn, [])["gone"] == 0


def test_찢긴_응답은_쓸지_않는다():
    # gcal.py list 는 페이지네이션이 없다 — 창이 LIST_LIMIT 보다 많으면 응답이
    # 조용히 잘린다. 잘린 응답으로 쓸면, 잘려서 안 실렸을 뿐인 살아있는 행이
    # '지워졌다' 로 오판된다.
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="mirror-only",
                              start=tracker.today_str() + "T10:00:00+09:00"))
    capped_recs = [_rec(eid=f"cap{i}",
                        start=tracker.today_str() + "T10:00:00+09:00")
                   for i in range(calsync.LIST_LIMIT)]
    r = _pull_with(conn, capped_recs)
    assert r["capped"] is True
    assert r["gone"] == 0
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='mirror-only'"
                        ).fetchone()["deleted"] == 0


def test_복귀한_이벤트는_스스로_hidden_을_지운다():
    # 응답에 있다는 것 자체가 구글에 살아있다는 증거다 — 로컬 hidden 표시는
    # 낡은 것이니 다음 pull 이 되돌린다.
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="g1", start=tracker.today_str() + "T10:00:00+09:00"))
    conn.execute("UPDATE cal_event SET deleted=1, dirty=0 WHERE id='g1'")
    conn.commit()
    _pull_with(conn, [_rec(eid="g1", start=tracker.today_str() + "T10:00:00+09:00")])
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='g1'"
                        ).fetchone()["deleted"] == 0


def test_대기중_로컬_삭제는_되살아나지_않는다():
    # dirty=1 은 아직 안 나간 로컬 삭제 대기다. pull 은 dirty 행을 upsert 전에
    # 걸러내므로, 응답에 그 행이 있어도 되살리지 않는다.
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="g1", start=tracker.today_str() + "T10:00:00+09:00"))
    conn.execute("UPDATE cal_event SET deleted=1, dirty=1 WHERE id='g1'")
    conn.commit()
    _pull_with(conn, [_rec(eid="g1", start=tracker.today_str() + "T10:00:00+09:00")])
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='g1'"
                        ).fetchone()["deleted"] == 1


# --- Task 6: 개인 캘린더 겹쳐 읽기 --------------------------------------


def _pull_personal_with(conn, recs):
    """pull_personal 을 주입 run 으로 돌린다 — 구글은 안 탄다."""
    import json as _json
    return calsync.pull_personal(conn, run=lambda argv: _json.dumps(recs))


def test_겹쳐보기_기본은_켜짐이다():
    # spec 가정 7 권장값. 끄고 싶은 사람은 토글로 끈다.
    assert calsync.overlay_on(tracker.connect()) is True


def test_겹쳐보기를_끄면_개인_캘린더를_안_읽는다():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.overlay_personal", "0")
    calls = []
    r = calsync.pull_personal(conn, run=lambda a: (calls.append(a), "[]")[1])
    assert calls == [] and r["upserted"] == 0


def test_개인_일정은_owned_0_으로_들어온다():
    # 구글이 표식을 돌려줘도 0 이다 — 되돌릴 수 없는 쪽의 방벽을 표식 하나에
    # 기대지 않는다(spec: 개인 캘린더는 pull 전용).
    conn = tracker.connect()
    rec = _rec(eid="P1", cal="primary", owned=1,
               start=tracker.today_str() + "T10:00:00+09:00")
    _pull_personal_with(conn, [rec])
    row = conn.execute("SELECT owned, dirty FROM cal_event WHERE id='P1'"
                       ).fetchone()
    assert row["owned"] == 0 and row["dirty"] == 0


def test_개인_pull_은_cal_인자를_안_준다():
    # `--cal primary` 를 명시하면 쓰기 게이트 문구와 헷갈린다 — 읽기는 기본값이
    # 곧 primary 다(`_cal_id` 실측).
    conn = tracker.connect()
    seen = []
    calsync.pull_personal(conn, run=lambda a: (seen.append(a), "[]")[1])
    assert "--cal" not in seen[0] and "list" in seen[0]


def test_개인_pull은_LIST_LIMIT_상수를_쓴다():
    # 요청 크기와 찢김 판정이 같은 상수를 봐야 한다 — 하드코딩 "2500" 이면
    # LIST_LIMIT 을 고쳐도 요청은 안 바뀐다.
    conn = tracker.connect()
    seen = []
    calsync.pull_personal(conn, run=lambda a: (seen.append(a), "[]")[1])
    i = seen[0].index("--limit")
    assert seen[0][i + 1] == str(calsync.LIST_LIMIT)


def test_개인_행은_push_대상이_아니다():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    _pull_personal_with(conn, [_rec(eid="P1", cal="primary", owned=1,
                                    start=tracker.today_str() + "T10:00:00+09:00")])
    conn.execute("UPDATE cal_event SET dirty=1 WHERE id='P1'")
    conn.commit()
    assert [r["id"] for r in calsync.pending_push(conn, cal_id="cal-1")] == []


def test_개인_pull_실패는_사유를_돌려준다():
    conn = tracker.connect()

    def boom(argv):
        raise RuntimeError("scope 부족")

    r = calsync.pull_personal(conn, run=boom)
    assert r["upserted"] == 0 and "scope" in r["error"]


def test_개인_캘린더에서_사라진_일정은_deleted_1_이_된다():
    conn = tracker.connect()
    _pull_personal_with(conn, [_rec(eid="P1", cal="primary",
                                    start=tracker.today_str() + "T10:00:00+09:00")])
    r = _pull_personal_with(conn, [])
    assert r["gone"] == 1
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='P1'"
                        ).fetchone()["deleted"] == 1


def test_전용과_개인_스윕은_서로_안_건드린다():
    # `_sweep_gone` 추출 후에도 캘린더 가드가 살아있는지 — 한쪽 캘린더가
    # 응답에서 비어도 다른 캘린더 행은 안 건드린다(양방향).
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="W1", cal="cal-1", owned=1,
                              start=tracker.today_str() + "T10:00:00+09:00"))
    calsync.upsert(conn, _rec(eid="P1", cal="primary", owned=0,
                              start=tracker.today_str() + "T10:00:00+09:00"))

    # 전용 캘린더 pull 이 아무것도 못 받아도 개인 행(P1)은 안 지운다.
    _pull_with(conn, [])
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='P1'"
                        ).fetchone()["deleted"] == 0
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='W1'"
                        ).fetchone()["deleted"] == 1

    conn.execute("UPDATE cal_event SET deleted=0 WHERE id='W1'")
    conn.commit()

    # 개인 pull 이 아무것도 못 받아도 전용 캘린더 행(W1)은 안 지운다.
    _pull_personal_with(conn, [])
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='W1'"
                        ).fetchone()["deleted"] == 0
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='P1'"
                        ).fetchone()["deleted"] == 1


def test_개인_응답이_찢기면_스윕하지_않는다():
    # gcal.py list 는 페이지네이션이 없다 — 창이 LIST_LIMIT 보다 많으면 응답이
    # 조용히 잘린다. 잘린 응답으로 쓸면, 잘려서 안 실렸을 뿐인 살아있는 행이
    # '지워졌다' 로 오판된다(전용 캘린더의 `test_찢긴_응답은_쓸지_않는다` 와
    # 같은 그물 — `_sweep_gone` 이 공유되므로 개인 쪽도 같은 값을 봐야 한다).
    conn = tracker.connect()
    calsync.upsert(conn, _rec(eid="mirror-only", cal="primary", owned=0,
                              start=tracker.today_str() + "T10:00:00+09:00"))
    capped_recs = [_rec(eid=f"pcap{i}", cal="primary",
                        start=tracker.today_str() + "T10:00:00+09:00")
                   for i in range(calsync.LIST_LIMIT)]
    r = _pull_personal_with(conn, capped_recs)
    assert r["gone"] == 0
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='mirror-only'"
                        ).fetchone()["deleted"] == 0


def test_로컬_생성은_local_id_와_dirty_로_들어간다():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    eid = calsync.mark_local_new(conn, "새 일정",
                                 "2026-08-25T14:00:00+09:00",
                                 "2026-08-25T15:00:00+09:00")
    assert eid.startswith("local:")
    row = conn.execute("SELECT * FROM cal_event WHERE id=?", (eid,)).fetchone()
    assert row["owned"] == 1 and row["dirty"] == 1 and row["cal_id"] == "cal-1"


def test_전용_캘린더가_없으면_로컬_생성을_거절한다():
    # 목적지가 없는 채로 만들면 push 가 갈 곳이 없어 영구 dirty 가 된다.
    conn = tracker.connect()
    assert calsync.mark_local_new(conn, "x", "2026-08-25T14:00:00+09:00",
                                  "2026-08-25T15:00:00+09:00") == ""


def test_남의_일정은_삭제_표시도_안_된다():
    conn = tracker.connect()
    calsync.upsert(conn, _rec(eid="p1", owned=0))
    assert calsync.mark_local_delete(conn, "p1") is False
    assert conn.execute("SELECT deleted FROM cal_event WHERE id='p1'"
                        ).fetchone()["deleted"] == 0


def test_우리_일정은_삭제_표시되고_push_대기다():
    conn = tracker.connect()
    calsync.upsert(conn, _rec(eid="e1", owned=1))
    assert calsync.mark_local_delete(conn, "e1") is True
    row = conn.execute("SELECT * FROM cal_event WHERE id='e1'").fetchone()
    assert row["deleted"] == 1 and row["dirty"] == 1


def test_push_가_로컬_생성분을_create_로_보내고_id_를_바꿔_단다():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    eid = calsync.mark_local_new(conn, "새 일정",
                                 "2026-08-25T14:00:00+09:00",
                                 "2026-08-25T15:00:00+09:00")
    seen = []

    def run(argv):
        seen.append(argv)
        return ('{"id":"G9","cal_id":"cal-1","title":"새 일정",'
                '"start_at":"2026-08-25T14:00:00+09:00",'
                '"end_at":"2026-08-25T15:00:00+09:00","allday":0,'
                '"location":"","body":"","category":"","issue_id":null,'
                '"owned":1,"etag":""}')

    r = calsync.push(conn, run=run)
    assert r["pushed"] == 1
    assert "create" in seen[0] and "--cal" in seen[0]
    # **구글이 준 id 로 갈아 단다** — 안 바꾸면 다음 pull 이 같은 일정을 새 행으로
    # 또 넣어 화면에 두 개가 서고, Task 5 의 청소가 옛 로컬 행을 못 지운다.
    assert conn.execute("SELECT count(*) c FROM cal_event").fetchone()["c"] == 1
    row = conn.execute("SELECT id, dirty FROM cal_event").fetchone()
    assert row["id"] == "G9"
    assert row["dirty"] == 0, "갈아 단 새 행이 dirty 로 남으면 다음 push 가 또 create 를 보낸다"
    assert not conn.execute("SELECT 1 FROM cal_event WHERE id=?",
                            (eid,)).fetchone()


def test_push_가_삭제_표시된_행을_delete_로_보낸다():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, _rec(eid="e1", owned=1))
    calsync.mark_local_delete(conn, "e1")
    seen = []
    calsync.push(conn, run=lambda a: (seen.append(a), "{}")[1])
    assert "delete" in seen[0] and "--yes" in seen[0]
    # 성공하면 행 자체를 없앤다 — 유령을 남길 이유가 없다.
    assert not conn.execute("SELECT 1 FROM cal_event WHERE id='e1'").fetchone()


def test_push_실패는_dirty_로_남는다():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    eid = calsync.mark_local_new(conn, "새 일정",
                                 "2026-08-25T14:00:00+09:00",
                                 "2026-08-25T15:00:00+09:00")

    def boom(argv):
        raise RuntimeError("구글 400")

    r = calsync.push(conn, run=boom)
    assert r["failed"] == 1
    assert conn.execute("SELECT dirty FROM cal_event WHERE id=?",
                        (eid,)).fetchone()["dirty"] == 1


def test_local_id_삭제는_표시_대신_즉시_지운다():
    """구글이 아직 본 적 없는 id 를 delete 로 큐에 넣으면 404 → 영구 재시도가
    된다(리뷰 확인, 2026-08-24) — `local:` 은 표시가 아니라 행을 바로 없앤다."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    eid = calsync.mark_local_new(conn, "새 일정",
                                 "2026-08-25T14:00:00+09:00",
                                 "2026-08-25T15:00:00+09:00")
    assert calsync.mark_local_delete(conn, eid) is True
    assert not conn.execute("SELECT 1 FROM cal_event WHERE id=?",
                            (eid,)).fetchone()
    assert calsync.pending_push(conn, cal_id="cal-1") == []


def test_push_가_local_id_삭제_대기_행을_subprocess_없이_지운다():
    """이 수정 전에 이미 `local:` + `deleted=1` 로 큐에 박힌 옛 행을 위한
    안전망 — `mark_local_delete` 가 이제 이 조합을 새로 안 만들지만, 남아
    있는 행은 push 가 subprocess 호출 없이 풀어줘야 한다."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    eid = calsync.mark_local_new(conn, "새 일정",
                                 "2026-08-25T14:00:00+09:00",
                                 "2026-08-25T15:00:00+09:00")
    conn.execute("UPDATE cal_event SET deleted=1, dirty=1 WHERE id=?", (eid,))
    conn.commit()
    calls = []
    r = calsync.push(conn, run=lambda a: calls.append(a) or "{}")
    assert r["pushed"] == 1 and r["failed"] == 0
    assert calls == [], "구글이 모르는 id 로 subprocess 를 태우면 404 재시도만 만든다"
    assert not conn.execute("SELECT 1 FROM cal_event WHERE id=?",
                            (eid,)).fetchone()


# --- 독립 리뷰 C1 — calsync 가 만드는 argv 넷이 gcal.py 의 진짜 파서를 통과하나 ---
#
# `delete` 에 `--json` 을 실어 보내던 오탈(gcal.py 엔 그 서브커맨드에 그
# 플래그가 없다 — `gcal.py: error: unrecognized arguments: --json`)이 기존
# 테스트를 전부 통과하며 살아 있었다: 기존 그물은 죄다 `run` 을 주입해
# subprocess 경계를 끊었으므로, argv 의 **형태**가 실제 CLI 를 통과하는지는
# 아무도 안 쟀다. 여기서 진짜 argparse 파서(`gcal_core.build_parser` —
# 구글 의존이 없어 이 시스템 python3 스위트에서 그대로 import 된다, `gcal.py`
# 를 직접 import 하면 `google.auth` 가 없어 수집부터 깨진다)에 실제로 통과시켜
# 클래스를 닫는다. argv 는 이 파일의 다른 테스트처럼 손으로 다시 타이핑하지
# 않고 calsync 의 프로덕션 경로(pull/push)가 실제로 만든 것 그대로 쓴다 —
# 안 그러면 이 테스트 자체가 드리프트로 죽은 그물이 된다.
import sys as _sys  # noqa: E402

_GAPI_DIR = os.path.join(ghelpers.PLUGIN_DIR, "gapi")
if _GAPI_DIR not in _sys.path:
    _sys.path.insert(0, _GAPI_DIR)
import gcal_core  # noqa: E402


def _parses(argv):
    """calsync 가 만든 argv 에서 앞의 둘(python 경로·`gcal.py` 스크립트명)을
    떼고 나머지를 gcal.py 의 진짜 파서에 통과시킨다. 못 넘으면 argparse 가
    `SystemExit` 를 던진다 — 그게 곧 이 테스트의 실패다."""
    return gcal_core.build_parser().parse_args(argv[2:])


def test_calsync가_만드는_argv_넷_모두_gcal_파서를_통과한다():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")

    # list — pull()
    seen_list = []
    calsync.pull(conn, run=lambda a: seen_list.append(a) or "[]")
    assert _parses(seen_list[0]).command == "list"

    # create — push() 가 아직 구글이 모르는 `local:` 행을 내보내는 경로
    eid = calsync.mark_local_new(conn, "새 일정",
                                 "2026-08-25T14:00:00+09:00",
                                 "2026-08-25T15:00:00+09:00")
    seen_create = []
    calsync.push(conn, run=lambda a: seen_create.append(a) or
                json.dumps(_rec(eid="G1")))
    assert _parses(seen_create[0]).command == "create"

    # update — push() 의 이동 경로
    calsync.upsert(conn, _rec(eid="mine", owned=1))
    calsync.mark_local_move(conn, "mine", "2026-08-30T09:00:00+09:00",
                            "2026-08-30T10:00:00+09:00")
    seen_update = []
    calsync.push(conn, run=lambda a: seen_update.append(a) or json.dumps(_rec()))
    assert _parses(seen_update[0]).command == "update"

    # delete — push() 의 삭제 경로. **이게 이 테스트의 핵심이다** — 여기서
    # `--json` 이 남아 있으면 이 단언이 `SystemExit(2)` 로 실패한다.
    calsync.upsert(conn, _rec(eid="gone1", owned=1))
    calsync.mark_local_delete(conn, "gone1")
    seen_delete = []
    calsync.push(conn, run=lambda a: seen_delete.append(a) or "{}")
    assert _parses(seen_delete[0]).command == "delete"


# ---- #162 1·2: pull 경로 오프셋 정규화 · sqlite 실패는 한 행의 실패 ----

def test_upsert_normalizes_foreign_offset_to_kst():
    conn = tracker.connect()
    r = _rec(start="2026-08-25T01:00:00+00:00")
    r["end_at"] = "2026-08-25T02:30:00Z"
    calsync.upsert(conn, r)
    row = conn.execute("SELECT start_at, end_at FROM cal_event WHERE id='e1'").fetchone()
    # 해외 주최 초대가 `+00:00`/`Z` 로 와도 `_key` 가 자르는 앞 16자는 서울 벽시계다
    assert row["start_at"] == "2026-08-25T10:00:00+09:00"
    assert row["end_at"] == "2026-08-25T11:30:00+09:00"


def test_upsert_leaves_allday_and_kst_untouched():
    conn = tracker.connect()
    r = _rec(start="2026-08-25")
    r["end_at"] = "2026-08-26"
    calsync.upsert(conn, r)
    row = conn.execute("SELECT start_at, end_at FROM cal_event WHERE id='e1'").fetchone()
    assert (row["start_at"], row["end_at"]) == ("2026-08-25", "2026-08-26")
    calsync.upsert(conn, _rec(eid="e2", start="2026-08-25T10:00:00+09:00"))
    assert conn.execute("SELECT start_at FROM cal_event WHERE id='e2'").fetchone()[0] \
        == "2026-08-25T10:00:00+09:00"


def test_push_counts_sqlite_failure_as_one_row():
    import sqlite3
    real = tracker.connect()
    tracker.setting_set(real, "cal.work_id", "cal-1")
    calsync.upsert(real, _rec(eid="g1"))
    calsync.upsert(real, _rec(eid="g2"))
    real.execute("UPDATE cal_event SET dirty=1")
    real.commit()
    calls = {"n": 0}

    class Flaky:
        # sqlite3.Connection 은 속성 대입이 안 된다 — 얇은 프록시로 첫 UPDATE 만 깨뜨린다
        def __init__(self, c): self._c = c
        def execute(self, sql, *a, **k):
            if sql.startswith("UPDATE cal_event SET dirty=0") and calls["n"] == 0:
                calls["n"] += 1
                raise sqlite3.OperationalError("database is locked")
            return self._c.execute(sql, *a, **k)
        def __getattr__(self, n): return getattr(self._c, n)

    res = calsync.push(Flaky(real), run=lambda argv: "{}")
    assert res == {"pushed": 1, "failed": 1}


# ── 사이클 판정 — 실패를 실패로(이슈 #538·#551) ───────────────────────────
#
# `calsync.service` 는 oneshot 이라 exit 코드가 곧 유닛 상태다. 2026-09-02~13
# 열하루 동안 pull 이 HTTP 404 를 돌려줬는데도 `__main__` 이 dict 를 찍고 0 으로
# 끝나 systemd 는 매 사이클 `Finished` 를 적었다. 판정을 순수 함수로 뽑아 여기서
# 직접 잰다 — subprocess 를 안 타므로 `__main__` 의 exit 규칙은 이 함수의
# 반환이 비었나로 결정된다.

def test_cycle_failures_pull_error_is_a_failure():
    res = {"pull": {"upserted": 0, "full": False,
                    "error": "HttpError 404 when requesting ..."},
           "personal": {"upserted": 3, "gone": 0},
           "push": {"pushed": 0, "failed": 0}}
    bad = calsync.cycle_failures(res)
    assert bad and bad[0].startswith("pull: HttpError 404")


def test_cycle_failures_personal_error_is_a_failure():
    res = {"pull": {"upserted": 2, "full": True, "gone": 0, "capped": False},
           "personal": {"upserted": 0, "gone": 0, "error": "rc=2: boom"},
           "push": {"pushed": 0, "failed": 0}}
    assert calsync.cycle_failures(res) == ["personal: rc=2: boom"]


def test_cycle_failures_push_failed_rows_are_a_failure():
    res = {"pull": {"upserted": 2, "full": True, "gone": 0, "capped": False},
           "personal": {"upserted": 0, "gone": 0},
           "push": {"pushed": 1, "failed": 2}}
    bad = calsync.cycle_failures(res)
    assert len(bad) == 1 and bad[0].startswith("push: 2건")


def test_cycle_failures_unset_calendar_is_nothing_to_do_not_failure():
    """`cal.work_id` 미설정 — pull/push 가 error 키 없이 0 을 돌려준다. 할 일이
    없는 것이지 실패가 아니라 exit 0 이어야 한다(설정 전 매 5분 Failed 가 뜨면
    진짜 실패가 그 소음에 묻힌다)."""
    res = {"pull": {"upserted": 0, "full": False},
           "personal": {"upserted": 0, "gone": 0},
           "push": {"pushed": 0, "failed": 0}}
    assert calsync.cycle_failures(res) == []


def test_cycle_failures_clean_cycle_is_green():
    res = {"pull": {"upserted": 5, "full": True, "gone": 1, "capped": False},
           "personal": {"upserted": 7, "gone": 0},
           "push": {"pushed": 2, "failed": 0}}
    assert calsync.cycle_failures(res) == []


def test_main_exits_nonzero_when_cycle_failed(tmp_path):
    """`__main__` 이 판정을 실제로 exit 코드로 옮기나 — 순수 함수만 재면 그 한
    줄이 빠져도 초록이다. 모듈을 `runpy` 로 돌리되 `sync` 는 파일에서 갈아 끼운다
    (구글·DB 를 안 탄다)."""
    import runpy
    import sys as _sys
    src = open(calsync.__file__, encoding="utf-8").read()
    stub = ('\ndef sync(conn):\n    return {"pull": {"upserted": 0, "full": False,'
            ' "error": "HttpError 404"}, "personal": {"upserted": 0, "gone": 0},'
            ' "push": {"pushed": 0, "failed": 0}}\n\nif __name__ == "__main__":')
    src = src.replace('\nif __name__ == "__main__":', stub, 1)
    mod = tmp_path / "calsync_main_probe.py"
    mod.write_text(src, encoding="utf-8")
    argv0 = _sys.argv
    _sys.argv = [str(mod), "sync"]
    try:
        import pytest
        with pytest.raises(SystemExit) as ex:
            runpy.run_path(str(mod), run_name="__main__")
    finally:
        _sys.argv = argv0
    assert ex.value.code == 1


def test_alert_failures_emits_once_with_dedup_and_survives_notify_error():
    calls = []
    def emit(kind, title, **kw):
        calls.append((kind, title, kw))
        return True
    assert calsync.alert_failures([], emit=emit) is False
    assert calls == []
    assert calsync.alert_failures(["pull: HttpError 404 x"], emit=emit) is True
    kind, title, kw = calls[0]
    assert kind == "other" and "calsync" in title
    assert kw["dedup"].startswith("calsync-fail:pull: HttpError 404")
    assert kw["lane"] == "alert" and kw["about"] and kw["gist"]        # 주소 없는 기타 종류는 기록이라 이상 갈래로 올린다(#20415 판 3)
    # 알림이 죽어도 예외가 밖으로 안 나간다 — exit 1 은 호출자가 그대로 낸다
    def boom(*a, **k):
        raise RuntimeError("ntfy down")
    assert calsync.alert_failures(["push: 1건 실패"], emit=boom) is False
