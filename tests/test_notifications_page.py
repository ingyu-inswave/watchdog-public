import config
import notifications
import notify
import tracker


def _seed(conn):
    notify.emit("batch", "배치 실패", body="job x", url="/batch",
                now="2026-08-21T12:00:00", conn=conn)
    notify.emit("cal_soon", "곧 시작: 회의", now="2026-08-21T12:01:00",
                conn=conn)


def test_page_lists_notifications():
    conn = tracker.connect()
    try:
        _seed(conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert "배치 실패" in html and "곧 시작: 회의" in html


def test_page_filters_by_kind():
    conn = tracker.connect()
    try:
        _seed(conn)
    finally:
        conn.close()
    html = notifications.render_page("tok", kind="cal_soon")
    assert "곧 시작: 회의" in html and "배치 실패" not in html


def test_page_shows_gate_reason():
    """왜 폰이 안 울렸는지가 화면에 있어야 설정을 고칠 수 있다."""
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.mute_kinds", "batch")
        notify.emit("batch", "막힌 알림", now="2026-08-21T12:00:00", conn=conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    # 설정의 받는 방식 「끔」과 같은 낱말이다(이슈 #20044) — 「끔」은 폼 보기에도 있으니 꼬리 낱말 자리로 잰다
    assert '<span class="nst">끔</span>' in html and "음소거" not in html


def test_page_escapes_title():
    conn = tracker.connect()
    try:
        notify.emit("batch", "<script>x</script>", now="2026-08-21T12:00:00",
                    conn=conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    # 화면 제목은 폰 꼴이라 맨 앞 기호(`<`)가 떨어진다(`notifshape.strip_lead`) — 남은 꺾쇠가 이스케이프되는지 본다
    assert "<script>x</script>" not in html and "script&gt;x&lt;/script&gt;" in html


def test_page_is_empty_without_rows():
    assert "없" in notifications.render_page("tok")


def test_page_subtitle_counts_unread():
    """수는 「답 필요·이상」 두 갈래의 안 읽은 것이다(이슈 #20415 판 2 — 옛 「미확인 요구」, 이슈 #534 를 갈래가 대신한다).
    그 수를 말하는 자리는 **머리 카드 하나**다(#760 G1-12) — 부제·카드 제목·알약이 같은 수를 세 번 세웠고, 부제는 이제
    켜진 거르기를 말한다. 결과·기록 갈래(곧 시작·배치 성공)는 안 센다."""
    conn = tracker.connect()
    try:
        _seed(conn)
        notify.emit("decision", "결정 필요", now="2026-08-21T12:02:00", conn=conn)
        notify.emit("merge_fail", "머지 빨강", now="2026-08-21T12:03:00", conn=conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert html.count("답 필요·이상 2건") == 1      # 머리 카드만
    assert "미확인" not in html


def test_handle_read_marks_and_redirects():
    conn = tracker.connect()
    try:
        _seed(conn)
        nid = conn.execute(
            "SELECT id FROM notification ORDER BY id").fetchone()[0]
    finally:
        conn.close()
    code, _body, loc = notifications.handle_read({"id": [str(nid)]})
    assert code == 200 and loc == "/batch"
    conn = tracker.connect()
    try:
        assert notify.unread_count(conn) == 1
    finally:
        conn.close()


def test_handle_read_all():
    conn = tracker.connect()
    try:
        _seed(conn)
    finally:
        conn.close()
    code, _body, loc = notifications.handle_read({"all": ["1"]})
    assert code == 200 and loc.startswith("/notifications?read=")      # 「되돌리기」 줄이 서는 표식(이슈 #20680)
    conn = tracker.connect()
    try:
        assert notify.unread_count(conn) == 0
    finally:
        conn.close()


def test_handle_read_empty_url_falls_back_to_list():
    """링크 없는 알림(digest 등)은 목록으로 — 빈 Location 은 302 를 깬다."""
    conn = tracker.connect()
    try:
        notify.emit("batch", "링크 없음", now="2026-08-21T12:00:00", conn=conn)
    finally:
        conn.close()
    conn = tracker.connect()
    try:
        nid = conn.execute("SELECT id FROM notification").fetchone()[0]
    finally:
        conn.close()
    _code, _body, loc = notifications.handle_read({"id": [str(nid)]})
    assert loc == "/notifications"


def test_handle_read_rejects_non_numeric_id():
    _code, _body, loc = notifications.handle_read({"id": ["../etc"]})
    assert loc == "/notifications"


def test_handle_pref_saves():
    code, _body, loc = notifications.handle_pref(
        {"quiet_from": ["23:00"], "quiet_to": ["08:00"], "min_prio": ["3"],
         "mute": ["batch", "merge"]})
    assert code == 200 and loc == "/notifications"
    conn = tracker.connect()
    try:
        pref = notify.load_pref(conn)
        assert pref["quiet_from"] == "23:00" and pref["min_prio"] == 3
        assert set(pref["mute_kinds"]) == {"batch", "merge"}
    finally:
        conn.close()


def test_handle_pref_rejects_bad_time_without_breaking_others():
    """설정 오류가 알림을 끊으면 안 된다 — 나쁜 값만 버리고 나머지는 저장한다."""
    notifications.handle_pref(
        {"quiet_from": ["25:99"], "quiet_to": ["08:00"], "min_prio": ["3"]})
    conn = tracker.connect()
    try:
        pref = notify.load_pref(conn)
        assert pref["quiet_from"] == "22:00"      # 기본값
        assert pref["quiet_to"] == "08:00"        # 저장됨
    finally:
        conn.close()


def test_handle_pref_drops_unknown_mute_kinds():
    """폼으로 아무 문자열이나 들어와도 KINDS 밖은 저장하지 않는다."""
    notifications.handle_pref({"mute": ["batch", "장난"]})
    conn = tracker.connect()
    try:
        assert notify.load_pref(conn)["mute_kinds"] == ("batch",)
    finally:
        conn.close()


def test_handle_pref_clearing_all_mutes_saves_empty():
    """체크를 전부 풀면 음소거가 실제로 비어야 한다(안 보내면 옛 값이 남는다)."""
    notifications.handle_pref({"mute": ["batch"]})
    notifications.handle_pref({})
    conn = tracker.connect()
    try:
        assert notify.load_pref(conn)["mute_kinds"] == ()
    finally:
        conn.close()


# ── 통지 보류·낮 묶음 설정 칸(이슈 #1231) ─────────────────────────────────

def test_pref_form_has_digest_at_and_no_phone_notice():
    """통지 폰 발송 칸은 받는 방식 표(이슈 #1236)의 「낮 묶음」이 대신한다 — 저장값은 그대로 기본으로 읽힌다."""
    html = notifications.render_page("tok")
    assert 'name="phone_notice"' not in html and 'name="digest_at"' in html
    assert 'value="12:00,18:00"' in html    # 기본 두 칸이 칸 값으로 보인다(자리표시 글자로는 안 된다)


def test_pref_absent_fields_keep_values():
    """폼에 없는 칸은 저장값을 덮지 않는다 — 옛 탭·`bin/console post` 가 조용시간만 보내도 통지 설정이 안 날아간다."""
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.phone_notice", "send")
        tracker.setting_set(conn, "notify.digest_at", "09:00")
    finally:
        conn.close()
    notifications.handle_pref({"quiet_from": ["22:00"]})
    conn = tracker.connect()
    try:
        pref = notify.load_pref(conn)
        assert pref["phone_notice"] == "send" and pref["digest_at"] == ("09:00",)
    finally:
        conn.close()


def test_pref_digest_at_is_normalized_by_the_load_parser():
    """읽는 쪽과 같은 파서로 다듬어 적는다. 못 읽는 조각이 섞이면 나머지만 적지 않고 거절한다 — 친 시각이 말없이 빠지지 않게(이슈 #20683)."""
    assert notifications.handle_pref({"digest_at": [" 18:00 ,,18:00"]})[0] == 200
    code, html, _to = notifications.handle_pref({"digest_at": ["12:00,9:5,bad"]})
    assert code == 400 and "「9:5」, 「bad」" in html
    conn = tracker.connect()
    try:
        assert tracker.setting_get(conn, "notify.digest_at", None) == "18:00"
    finally:
        conn.close()


def test_pref_digest_at_empty_turns_digest_off():
    """빈 칸은 「묶음 끔」으로 저장한다 — 없음(기본 두 칸)과 다르다."""
    notifications.handle_pref({"digest_at": [""]})
    conn = tracker.connect()
    try:
        assert tracker.setting_get(conn, "notify.digest_at", None) == ""
        assert notify.load_pref(conn)["digest_at"] == ()
    finally:
        conn.close()


def test_pref_digest_at_all_bad_keeps_stored_value():
    """쳤는데 한 칸도 못 살리면 저장값을 안 덮는다 — 오타 하나가 묶음을 끄면 안 된다."""
    notifications.handle_pref({"digest_at": ["09:00"]})
    notifications.handle_pref({"digest_at": ["bad,9:5"]})
    conn = tracker.connect()
    try:
        assert notify.load_pref(conn)["digest_at"] == ("09:00",)
    finally:
        conn.close()


def test_handle_pref_ignores_phone_notice():
    """통지 폰 발송 칸은 화면에 없다 — 옛 탭이 `phone_notice` 를 실어 보내도 저장하지 않는다(갈래가 그 몫을 맡는다)."""
    notifications.handle_pref({"phone_notice": ["send"]})
    conn = tracker.connect()
    try:
        assert tracker.setting_get(conn, "notify.phone_notice", None) is None
    finally:
        conn.close()


def test_inbox_only_and_burst_rows_say_why(monkeypatch):
    from helpers import capture_notes
    capture_notes(monkeypatch)              # 첫 결정이 닿아야(sent=1) 둘째가 몰림이 된다
    conn = tracker.connect()
    try:
        notify.emit("chain_done", "🏁 사슬 완주: #5", issue_id=5, now="2026-10-21T10:00:00", conn=conn)
        notify.emit("decision", "결정 A", issue_id=6, prio=4, now="2026-10-21T10:00:00", conn=conn)
        notify.emit("decision", "결정 B", issue_id=6, prio=4, now="2026-10-21T10:01:00", conn=conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    # 꼬리 줄의 회색 낱말(이슈 #2308 판 3 판단 7 — 옛 색 알약은 걷었다)
    # 기록 갈래 공장값은 알림함만(#20415 판 2 — 옛 「낮 묶음」 보류를 갈음)
    assert '<span class="nst">알림함만</span>' in html and '<span class="nst">몰림 묶음</span>' in html
    assert 'class="pill' not in html.split("<main", 1)[-1].split("알림 설정")[0]


# ── 오늘 화면 「나를 기다리는 것」 카드(이슈 #558 전 notify_card) 시험은 오늘 화면과 함께 걷었다(#2348 판 4) ──


def test_remind_prunes_old_notifications(monkeypatch):
    import remind
    conn = tracker.connect()
    try:
        conn.execute("INSERT INTO notification(at,kind,title)"
                     " VALUES('2026-01-01T00:00:00','batch','옛날')")
        conn.commit()
    finally:
        conn.close()
    monkeypatch.setattr(remind.notify, "emit", lambda *a, **kw: True)
    remind.main()
    conn = tracker.connect()
    try:
        assert conn.execute(
            "SELECT COUNT(*) c FROM notification").fetchone()["c"] == 0
    finally:
        conn.close()


# ── 라우트를 지나가는 왕복(독립 리뷰 C1) ────────────────────────────────
#
# 위의 단위 테스트들은 render_page/handle_* 를 **직접** 부른다 — do_GET/do_POST
# 의 분기를 한 줄도 안 지나므로, 라우트가 302 를 빠뜨려도 전부 초록이다.
# 실제로 그렇게 빠뜨렸고 화면 세 곳이 백지로 떨어졌다(2026-08-21 리뷰 실측).

from helpers import LiveConsole, capture_notes  # noqa: E402


def _one(url="/batch"):
    conn = tracker.connect()
    try:
        notify.emit("batch", "왕복", url=url, now="2026-08-21T12:00:00",
                    conn=conn)
        return conn.execute("SELECT id FROM notification").fetchone()[0]
    finally:
        conn.close()


def test_route_read_link_redirects_to_target():
    nid = _one("/batch")
    with LiveConsole() as c:
        code, loc, _ = c.get_raw(f"/notifications/read?id={nid}")
    assert code == 302 and loc == "/batch"


def test_route_read_link_falls_back_to_list_without_url():
    nid = _one("")
    with LiveConsole() as c:
        code, loc, _ = c.get_raw(f"/notifications/read?id={nid}")
    assert code == 302 and loc == "/notifications"


def test_route_read_link_with_bad_id_redirects_to_list():
    with LiveConsole() as c:
        code, loc, _ = c.get_raw("/notifications/read?id=../etc")
    assert code == 302 and loc == "/notifications"


def test_route_page_renders_through_do_get():
    _one()
    with LiveConsole() as c:
        code, html = c.get("/notifications")
    assert code == 200 and "왕복" in html


def test_route_page_kind_filter_passes_through():
    _one()
    with LiveConsole() as c:
        code, html = c.get("/notifications?kind=cal_soon")
    assert code == 200 and "왕복" not in html


def test_route_read_all_post_redirects(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    _one()
    with LiveConsole() as c:
        code, loc, _ = c.post("/notifications/read", {"all": "1"}, token="tok")
    assert code == 302 and loc.startswith("/notifications?read=")
    conn = tracker.connect()
    try:
        assert notify.unread_count(conn) == 0
    finally:
        conn.close()


def test_route_pref_post_redirects_and_saves(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, loc, _ = c.post("/notifications/pref",
                              {"quiet_from": "23:30", "quiet_to": "06:00"},
                              token="tok")
    assert code == 302 and loc == "/notifications"
    conn = tracker.connect()
    try:
        assert notify.load_pref(conn)["quiet_from"] == "23:30"
    finally:
        conn.close()


def test_route_pref_post_without_token_is_403(monkeypatch):
    """403 갈래가 302 로 새면 안 된다 — loc 잔값이 흘러나오는 고전적 결함."""
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, loc, _ = c.post("/notifications/pref", {"quiet_from": "23:30"})
    assert code == 403 and loc == ""
    conn = tracker.connect()
    try:
        assert notify.load_pref(conn)["quiet_from"] == "22:00"   # 안 바뀜
    finally:
        conn.close()


def test_route_read_post_without_token_is_403(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    _one()
    with LiveConsole() as c:
        code, loc, _ = c.post("/notifications/read", {"all": "1"})
    assert code == 403 and loc == ""
    conn = tracker.connect()
    try:
        assert notify.unread_count(conn) == 1                    # 안 읽힘
    finally:
        conn.close()


def test_read_link_rejects_offsite_location():
    """Location 은 DB 의 url 컬럼값 그대로 나간다 — 지금은 전부 내부 생성값이지만,
    구조로 닫아 둔다(외부 URL 이 한 번이라도 들어오면 열린 리다이렉트가 된다)."""
    conn = tracker.connect()
    try:
        conn.execute("INSERT INTO notification(at,kind,title,url)"
                     " VALUES('2026-08-21T12:00:00','batch','수상한',"
                     "'https://evil.example/x')")
        conn.commit()
        nid = conn.execute("SELECT id FROM notification").fetchone()[0]
    finally:
        conn.close()
    _code, _body, loc = notifications.handle_read({"id": [str(nid)]})
    assert loc == "/notifications"


def test_read_link_allows_console_absolute_url():
    """emit 호출부는 대개 OPS_SVC_BASE 를 붙인 절대 URL 을 넘긴다 — 그건 통과."""
    from config import OPS_SVC_BASE
    conn = tracker.connect()
    try:
        notify.emit("batch", "절대", url=f"{OPS_SVC_BASE}/issues/7",
                    now="2026-08-21T12:00:00", conn=conn)
        nid = conn.execute("SELECT id FROM notification").fetchone()[0]
    finally:
        conn.close()
    _code, _body, loc = notifications.handle_read({"id": [str(nid)]})
    assert loc == f"{OPS_SVC_BASE}/issues/7"


def test_read_link_rejects_protocol_relative():
    """`//evil.example` 는 슬래시로 시작하지만 사이트 밖이다."""
    conn = tracker.connect()
    try:
        conn.execute("INSERT INTO notification(at,kind,title,url)"
                     " VALUES('2026-08-21T12:00:00','batch','수상한',"
                     "'//evil.example/x')")
        conn.commit()
        nid = conn.execute("SELECT id FROM notification").fetchone()[0]
    finally:
        conn.close()
    _code, _body, loc = notifications.handle_read({"id": [str(nid)]})
    assert loc == "/notifications"


def test_pref_form_warns_when_settings_are_restrictive():
    """최소 중요도를 높이거나 다수를 음소거하면 화면이 그 사실을 말해야 한다 —
    알림이 안 오는 이유가 설정인 줄 모르면 사람이 장애로 오해한다."""
    notifications.handle_pref({"min_prio": ["5"]})
    assert "거의 모든 알림" in notifications.render_page("tok")


def test_remind_does_not_exit_nonzero_when_user_muted_it(monkeypatch):
    """사용자가 `마감`을 음소거하는 건 화면이 정상 제공하는 조작이다 —
    그걸 exit 1 로 내면 issue-remind.service 가 매일 08:30 실패로 남는다
    (독립 리뷰 I2)."""
    import remind
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.mute_kinds", "remind")
        tracker.create(conn, "오늘 마감", due=tracker.today_str(), size="M")
    finally:
        conn.close()
    remind.main()          # SystemExit 이 나면 이 줄에서 터진다
    conn = tracker.connect()
    try:
        row = conn.execute("SELECT gate FROM notification").fetchone()
        assert row["gate"] == "mute"
    finally:
        conn.close()


def test_remind_still_fails_loudly_when_ntfy_is_down(monkeypatch):
    """반대면 — 진짜 불통은 여전히 유닛 실패로 남아야 한다."""
    import remind
    conn = tracker.connect()
    try:
        tracker.create(conn, "오늘 마감", due=tracker.today_str(), size="M")
    finally:
        conn.close()
    capture_notes(monkeypatch, ok=False)
    import pytest as _pytest
    with _pytest.raises(SystemExit):
        remind.main()


def test_safe_loc_rejects_backslash_host():
    """`/\\host` 는 브라우저가 `//host` 로 정규화한다 — 슬래시로 시작해도 사이트 밖."""
    assert notifications._safe_loc("/\\evil.example") == "/notifications"
    assert notifications._safe_loc("//evil.example") == "/notifications"
    assert notifications._safe_loc("/issues/3") == "/issues/3"


# ── 배지는 요구만, 알림함 「모두」는 모든 갈래 (이슈 #534 → #2308 판 3) ───────────
#
# 2026-09-12 평가: 읽힘률이 무너졌는데 홈은 "미확인 596건"을 내밀고 있었다.
# 596 = 통지 292 + 요구 304(2026-09-13 라이브 실측). 처방은 배지에서 통지를 빼는 것이고 그것은 그대로다.
# 알림함 기본 목록은 #534 때 요구만 + 아래 접힌 통지 묶음이었는데, 결정 2308.1 답 3 이 「모두」(처음 열면 모든 갈래가
# 섞여 보인다)로 바꿨다 — 통지 묶음은 걷혔다.

def _seed_both(conn):
    notify.emit("merge", "머지 끝났다", now="2026-09-13T12:00:00", conn=conn)
    notify.emit("decision", "답이 필요하다", now="2026-09-13T12:01:00",
                conn=conn)


def test_page_all_lists_demands_and_notices_in_one_list():
    """결정 2308.1 답 3 — 처음 열면(「모두」) 요구와 통지가 한 목록에 새것 먼저 섞여 선다. 통지 묶음은 없다."""
    conn = tracker.connect()
    try:
        _seed_both(conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert 'id="notices"' not in html
    assert html.index("답이 필요하다") < html.index("머지 끝났다")      # 새것 먼저
    assert '<a class="chip on" aria-current="true" href="/notifications" data-keepq>' in html   # 「모두」 켜짐


def test_page_badge_counts_ask_and_alert_only():
    conn = tracker.connect()
    try:
        _seed_both(conn)
        notify.emit("merge", "또 머지", now="2026-09-13T12:02:00", conn=conn)
        notify.emit("watch_ok", "복구", now="2026-09-13T12:03:00", conn=conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert "답 필요·이상 1건" in html                     # 결정 하나 — 머지·복구(기록)는 안 센다
    assert 'data-wd-readall data-n="4"' in html          # 「모두 읽음」은 네 갈래 전부를 읽는다


def test_page_kind_filter_opens_a_notice_kind_in_full():
    """옛 즐겨찾기 `?kind=merge`(종류 하나)는 그대로 그 종류만 연다 — 통지 종류도 전부 볼 수 있다."""
    conn = tracker.connect()
    try:
        _seed_both(conn)
    finally:
        conn.close()
    html = notifications.render_page("tok", kind="merge")
    assert "머지 끝났다" in html and "답이 필요하다" not in html
    assert "머지 알림만 보는 중" in html


def test_page_is_not_empty_when_only_notices_exist():
    """요구가 0건이어도 통지가 있으면 "알림이 없다" 는 거짓말이다 — 「모두」가 통지를 함께 싣는다."""
    conn = tracker.connect()
    try:
        notify.emit("merge", "머지 끝났다", now="2026-09-13T12:00:00", conn=conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert "머지 끝났다" in html and notifications.EMPTY_ALL not in html


def test_kind_label_covers_every_notify_kind():
    """`notify.KINDS` 에서 파생한다(#559 cleanup 7번, 카탈로그 키 목록과는
    방향이 반대다) — 새 종류가 늘어도 라벨이 없으면 알림함에 원문자열이
    뜬다. `KIND_LABEL` 은 `.get(kind, kind)` 폴백이라 크래시는 안 나서
    이 그물 없이는 빠뜨려도 아무도 모른다."""
    missing = [k for k in notify.KINDS if k not in notifications.KIND_LABEL]
    assert missing == []


def test_row_time_is_human_not_iso_slice():
    """알림 시각이 `08-21T12:00` 원문 ISO 슬라이스로 떴다(이슈 #695 B, #64 위반)
    — `ui.ts` 로 낸다. 씨앗은 7일보다 오래라 절대 표기 `08-21 12:00` 이 된다."""
    conn = tracker.connect()
    try:
        _seed(conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert "08-21T12:00" not in html
    assert 'class="ts"' in html and "08-21 12:00" in html


# ── 이슈 참조 링크(이슈 #715 작업 3) ────────────────────────────────────
#
# 알림 제목·본문에 박힌 `#N` 이 글자로만 남아 있어, 「결정 필요: #123」 을 보고도
# 그 이슈로 한 번에 못 갔다. 1차 경로는 `notification.issue_id` 컬럼이고
# (제목은 행 링크 안이라 앵커를 겹쳐 넣을 수 없다), 본문 자유 텍스트는
# `ui.link_refs` 가 보조로 잇는다. 없는 이슈로는 링크하지 않는다.

import re as _re  # noqa: E402

_NESTED_A_RE = _re.compile(r"<a\b[^>]*>(?:(?!</a>).)*<a\b", _re.S)
# 태그를 글자로 적은 CSS·JS 주석이 겹친 앵커로 잡히지 않게 먼저 걷는다.
_CODE_BLOCK_RE = _re.compile(r"<style\b.*?</style>|<script\b.*?</script>",
                             _re.S | _re.I)


def test_row_links_issue_id_column():
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "붙은 이슈", size="M")
        notify.emit("decision", f"🧭 결정 필요: #{iid} 붙은 이슈",
                    issue_id=iid, now="2026-08-21T12:00:00", conn=conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert f'href="/issues/{iid}?back=/notifications"' in html


def test_row_does_not_link_missing_issue():
    """없는 곳으로 보내는 링크는 없느니만 못하다 — 지워진 이슈 번호는 글자로 남는다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "살아 있는 이슈", size="M")
        gone = iid + 9999
        notify.emit("decision", "🧭 결정 필요", issue_id=gone,
                    now="2026-08-21T12:00:00", conn=conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert f'href="/issues/{gone}' not in html


def test_row_body_refs_are_linked_only_when_they_exist():
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "실존", size="M")
        gone = iid + 9999
        notify.emit("batch", "배치 결과",
                    body=f"#{iid} 는 됐고 #{gone} 는 없다",
                    now="2026-08-21T12:00:00", conn=conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert f'<a href="/issues/{iid}">#{iid}</a>' in html
    assert f'/issues/{gone}' not in html
    assert f"#{gone}" in html          # 글자로는 남는다


def test_rows_have_no_nested_anchors():
    """행 본체가 링크인 자리에 앵커를 겹쳐 넣으면 브라우저가 바깥 링크를 끊는다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "붙은 이슈", size="M")
        notify.emit("decision", f"결정 필요: #{iid}", body=f"본문 #{iid}",
                    issue_id=iid, now="2026-08-21T12:00:00", conn=conn)
        notify.emit("merge", f"머지: #{iid}", issue_id=iid,
                    now="2026-08-21T12:01:00", conn=conn)
    finally:
        conn.close()
    html = _CODE_BLOCK_RE.sub("", notifications.render_page("tok"))
    assert _NESTED_A_RE.search(html) is None


def test_link_query_runs_once_per_page():
    """행마다 묻지 않는다 — 목록이 길수록 N+1 이다."""
    calls = []
    real = tracker.issue_meta_map
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "실존", size="M")
        for i in range(5):
            notify.emit("decision", f"결정 #{iid}", issue_id=iid,
                        now=f"2026-08-21T12:0{i}:00", conn=conn)
    finally:
        conn.close()

    def spy(c, ids):
        calls.append(sorted(ids))
        return real(c, ids)

    tracker.issue_meta_map = spy
    try:
        notifications.render_page("tok")
    finally:
        tracker.issue_meta_map = real
    assert len(calls) == 1


# ── 행 모양 되돌리기(이슈 #715 리뷰 1차 Important 2) ────────────────────
#
# 참조 링크를 심으며 본문 미리보기를 **별도 플렉스 줄**(`.nbody`)로 뺐는데,
# 그 `.nrow` 규칙이 `@media (max-width:700px)` 밖에 있어 **모든 화면 폭에서**
# 행 모양이 바뀌었다. 칩 링크는 `a.row` 안에 못 사니 `div.row > a.row-main`
# 쪼개기는 남기되, 본문은 종전 자리(시각 · 종류 · 본문)로 되돌린다.

def _one_row_page():
    """알림 한 건만 있는 페이지와 그 이슈 번호."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "붙은 이슈", size="M")
        notify.emit("decision", "결정 필요", body=f"본문 #{iid} 참조",
                    issue_id=iid, now="2026-08-21T12:00:00", conn=conn)
    finally:
        conn.close()
    return iid, notifications.render_page("tok")


def _first_detail(html):
    """첫 `.row-detail` 의 **안쪽**. 본문엔 `</div>` 가 안 들어간다
    (이스케이프된 글 + 앵커뿐)."""
    i = html.index('<div class="row-detail">') + len('<div class="row-detail">')
    return html[i:html.index("</div>", i)]


def test_body_preview_is_inline_in_the_detail_line():
    """요지는 `시각 · 종류 · 요지` 한 줄 안에 산다 — 제 줄을 받지 않는다. 묶음 밖 행은 요지의 `#N` 이 링크다(이슈 #20425)."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "붙은 이슈", size="M")
        notify.emit("decision", "결정 필요", body=f"본문 #{iid} 참조", now="2026-08-21T12:00:00", conn=conn)
    finally:
        conn.close()
    detail = _first_detail(notifications.render_page("tok"))
    assert "본문" in detail
    assert "·" in detail            # 시각 · 종류 · 요지
    assert f'<a href="/issues/{iid}">#{iid}</a>' in detail


def test_row_has_no_separate_body_element():
    """본문은 제 줄을 안 받는다 — 상세 줄 안에 산다(리뷰 1차 Important 2)."""
    _iid, html = _one_row_page()
    assert "nbody" not in html


def test_row_css_adds_no_layout_rule_outside_the_phone_query():
    """`.nrow`/`.nbody` 규칙이 남아 있으면 모든 폭에서 행이 바뀐다.

    `_CSS` 의 레이아웃 규칙은 `@media (max-width:700px)` 안에서 끝나야 한다 —
    그 블록을 닫는 `}}` 뒤에는 규칙이 없다."""
    css = notifications._CSS
    tail = css[css.index("}}") + 2:]
    assert tail == "</style>", f"폰 질의 밖에 규칙이 남았다: {tail!r}"


def test_issue_link_moves_from_the_detail_line_to_the_group_head():
    """`issue_id` 가 실존 이슈인 알림은 이슈별 묶음 안에 선다(#1327 2라운드) — 이슈 링크는 묶음 머리 한 곳이고,
    묶음 안 상세 줄은 같은 `#N` 을 되풀이하지 않는다."""
    iid, html = _one_row_page()
    i = html.index(f'data-iid="{iid}"')
    head = html[i:html.index('<div class="row nrow', i)]
    assert f'href="/issues/{iid}' in head
    assert f'?back=/notifications">#{iid}</a>' not in _first_detail(html)   # 본문의 `#N` 링크는 그대로 산다


def test_detail_line_is_a_sibling_of_the_row_link():
    """`.row-detail` 이 `a.row-main` **밖**이라야 본문 링크가 겹친 앵커가 안 된다."""
    _iid, html = _one_row_page()
    i = html.index('<a class="row-main"')
    assert html[i:].startswith(
        '<a class="row-main" href="/notifications/read?id=')
    anchor_end = html.index("</a>", i) + len("</a>")
    assert html[anchor_end:].startswith('<div class="row-detail">')


def test_row_carries_the_grid_modifier_class():
    """형제 배치를 세로로 세우는 것은 `.nrow` 격자뿐이다(리뷰 2차).

    이 저장소의 다른 화면은 `.row-detail` 을 앵커 **안**에 넣어 공용 CSS 가
    세로로 세워 준다. 이 화면만 형제라, 클래스가 빠지면 `.row` 의
    `display:flex` 가 제목과 본문 120자를 가로로 나란히 세운다."""
    _iid, html = _one_row_page()
    assert '<div class="row nrow' in html
    css = notifications._CSS
    assert ".row.nrow{display:grid" in css
    assert ".row.nrow>.row-detail{grid-area:2/2}" in css
    assert ".row.nrow>a.row-main{grid-area:1/2}" in css
    # 갈래 아이콘은 두 행에 걸쳐 왼쪽 가운데(이슈 #2308 판 3) — 옛 오른쪽 알약 열은 없다.
    assert ".row.nrow>.nic{grid-area:1/1/3/2;align-self:center" in css
    assert ".pill" not in css


def test_phone_rule_does_not_let_the_row_link_cover_the_detail_line():
    """ui.py 의 a.row-main{...} 중 `margin:-8px 0;padding:8px 0` 아래쪽 8px 넘침을
    이 행에서는 끊는다(선택자로 인용 — 줄 번호는 ui.py 가 바뀔 때마다 밀린다).

    안 끊으면 행 링크 상자가 상세 줄을 덮어 `#N` 링크의 탭을 가로챈다."""
    css = notifications._CSS
    phone = css[css.index("@media"):]
    assert ".row.nrow>a.row-main{margin:-8px 0 0;padding:8px 0 0}" in phone


def test_body_cut_inside_an_issue_number_links_nothing():
    """120자 컷이 `#1234` 를 `#123` 으로 자르면 그 조각은 **다른 실존 이슈**로
    간다(이슈 #715 최종 리뷰). 후보를 뽑는 자리와 화면에 내는 자리가 같은
    잘린 글이라, 자른 끝에 걸린 참조는 양쪽에서 함께 걷어야 한다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "실존 이슈", size="M")
        head = "#%d" % iid
        # 컷이 번호 한가운데를 지나게 — 온전한 번호는 `#<iid>0` 이고,
        # 120자에서 잘리면 화면엔 `#<iid>` 만 남는다.
        body = ("가" * (notifications.BODY_CHARS - len(head)) + head + "0 뒤")
        notify.emit("batch", "잘린 본문", body=body,
                    now="2026-08-21T12:00:00", conn=conn)
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert "/issues/%d" % iid not in html


def test_safe_loc_folds_legacy_http_console_urls(legacy_console_base):
    """전환 전에 쌓인 알림 URL 도 누르면 그 화면으로 간다(이슈 #732) — 옛 origin 을
    '외부'로 판정해 알림함으로 떨어뜨리지 않는다. 진짜 외부는 여전히 막는다."""
    old = legacy_console_base
    base = config.OPS_SVC_BASE.rstrip("/")
    assert notifications._safe_loc(old + "/issues/5") == base + "/issues/5"
    assert notifications._safe_loc("https://evil.example/x") == "/notifications"


# ── 종류별 받는 방식 표(이슈 #1236) ─────────────────────────────────────────

import html.parser as _hp  # noqa: E402


class _PrefForm(_hp.HTMLParser):
    """「알림 설정」 폼이 제출할 값 — 브라우저처럼 select 는 고른 option(없으면 첫 option)을 싣는다."""

    def __init__(self):
        super().__init__()
        self.fields, self.selects, self._sel, self._in = {}, {}, None, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and a.get("action", "").endswith("/notifications/pref"):
            self._in = True
        if not self._in:
            return
        if tag == "input" and a.get("type") in ("hidden", "text", "time", "number"):
            self.fields[a["name"]] = a.get("value", "")
        elif tag == "select":
            self._sel = a["name"]
            self.selects[self._sel] = []
        elif tag == "option" and self._sel:
            self.selects[self._sel].append((a.get("value", ""), "selected" in a))

    def handle_endtag(self, tag):
        if tag == "select":
            self._sel = None
        elif tag == "form":
            self._in = False

    def submit(self):
        out = dict(self.fields)
        for name, opts in self.selects.items():
            picked = [v for v, on in opts if on]
            out[name] = picked[0] if picked else opts[0][0]
        return out


def _form_of(html):
    p = _PrefForm()
    p.feed(html)
    return p


def test_deliver_table_has_a_row_per_kind_but_digest_self():
    p = _form_of(notifications.render_page("tok"))
    names = {n[3:] for n in p.selects if n.startswith("dl_")}
    assert names == set(notify.KINDS) - set(notify.DIGEST_SELF)
    assert "other" in names and "report_done" in names and "report_ask" in names
    for n, opts in p.selects.items():
        if n.startswith("dl_"):
            assert [v for v, _ in opts] == ["", "banner", "sound", "quiet", "digest", "off"]
    assert 'name="mute"' not in notifications.render_page("tok")     # 음소거 상자는 표가 대신한다


def test_deliver_choices_say_follow_lane_for_empty_value():
    assert notifications.DELIVER_CHOICES[0] == ("", "갈래대로")
    assert notifications.MODE_WORD == {"sound": "소리", "quiet": "조용히", "digest": "낮 묶음",
                                       "inbox": "알림함만", "banner": "배너", "off": "끔"}


def test_deliver_table_groups_by_lane_and_default_words():
    html = notifications.render_page("tok")
    heads = _re.findall(r'<tr class="dlv-g"><th[^>]*>([^<]+)</th>', html)
    assert heads == ["답 필요", "이상", "결과", "기록", "계정 한도(갈래 밖)"]
    assert "할 일(요구)" not in html
    # 종류는 자기 갈래 머리 아래에 선다
    assert html.index("scope=\"colgroup\">답 필요") < html.index("<td>결정</td>") < html.index("scope=\"colgroup\">이상") \
        < html.index("<td>머지 실패</td>") < html.index("scope=\"colgroup\">결과") < html.index("<td>완료 리포트</td>") \
        < html.index("scope=\"colgroup\">기록") < html.index("<td>머지</td>") < html.index("scope=\"colgroup\">계정 한도")
    assert '<td>결정</td><td class="meta">소리</td>' in html           # 답 필요 공장값
    assert '<td>완료 리포트</td><td class="meta">조용히</td>' in html     # 결과 공장값
    assert '<td>머지</td><td class="meta">알림함만</td>' in html         # 기록 공장값
    assert '<td>계정 한도</td><td class="meta">배너</td>' in html        # 계정 종류는 옛 중요도 말 그대로
    assert '<td>막힘 <span class="meta">(호출부가 갈래를 바꿈)</span></td>' in html
    assert '<td>배치 <span class="meta">(호출부가 갈래를 바꿈)</span></td>' in html
    assert '<td>결정 <span' not in html


def test_deliver_table_default_column_is_named_after_the_first_choice():
    """둘째 칸 머리는 첫 선택지(「갈래대로」)와 같은 말이다 — 그 칸이 「갈래대로 두면 오는 방식」이어서다."""
    html = notifications.render_page("tok")
    assert '<th scope="col">종류</th><th scope="col">갈래대로</th><th scope="col">받는 방식</th>' in html
    assert notifications.DELIVER_CHOICES[0] == ("", "갈래대로")


def test_deliver_default_word_follows_lane_pick_and_acct_follows_phone_notice():
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.lane.log", "digest")
        tracker.setting_set(conn, "notify.phone_notice", "send")
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert '<td>머지</td><td class="meta">낮 묶음</td>' in html          # 갈래 방식을 따른다
    assert '<td>계정 전환</td><td class="meta">중요도대로</td>' in html   # 계정 종류만 옛 `phone_notice`


def test_deliver_table_marks_override_that_differs_from_lane():
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.deliver", "report_done=digest,decision=sound")
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert '<td>완료 리포트 <span class="meta nst">갈래와 다름</span></td>' in html          # 흐린 글(종류 이름과 갈린다)
    assert html.count('nst">갈래와 다름') == 1                              # decision=sound 는 갈래(소리)와 같다


def test_lane_hint_follows_digest_at():
    """갈래 칸 도움말의 낮 묶음 시각은 설정 `digest_at` 을 따른다 — 고정 「12:00·18:00」 이 아니다."""
    assert "낮 묶음은 12:00·18:00에 한 장" in notifications.render_page("tok")      # 공장값
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.digest_at", "09:00,17:30")
    finally:
        conn.close()
    html = notifications.render_page("tok")
    assert "낮 묶음은 09:00·17:30에 한 장," in html and "12:00·18:00에 한 장" not in html
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.digest_at", "")                             # 묶음을 끈 사람
    finally:
        conn.close()
    assert "낮 묶음은 묶음 시각을 비워 꺼 둔 동안 안 돌고, 알림함만은" in notifications.render_page("tok")


def test_pref_form_has_four_lane_selects_with_factory_selected():
    html = notifications._pref_form("t", notify.load_pref(tracker.connect()))
    for l, v in notify.LANE_DEFAULT.items():
        sel = _re.search(rf'<select name="lane_{l}">(.*?)</select>', html, _re.S).group(1)      # 그 갈래의 select 하나만 잘라
        opts = _re.findall(r'<option value="(\w+)"( selected)?>', sel)
        assert [o for o, _s in opts] == list(notify.LANE_CHOICES[l])                           # 고를 수 있는 방식 그대로, 순서까지
        assert [o for o, on in opts if on] == [v]                                                # 공장값 하나만 고른 채
    assert "갈래별 받는 방식" in html and "알림함만은 폰에 안 간다" in html
    assert html.index("갈래별 받는 방식") < html.index("종류별 받는 방식")


def test_pref_form_lane_select_follows_saved_value():
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.lane.result", "digest")
    finally:
        conn.close()
    sub = _form_of(notifications.render_page("tok")).submit()
    assert sub["lane_result"] == "digest" and sub["lane_ask"] == "sound" and sub["lane_log"] == "inbox"


def test_handle_pref_saves_lanes_and_drops_bad_values():
    notifications.handle_pref({"lane_log": ["digest"], "lane_ask": ["digest"], "lane_alert": ["quiet"]})
    conn = tracker.connect()
    try:
        p = notify.load_pref(conn)
        assert p["lanes"]["log"] == "digest" and p["lanes"]["alert"] == "quiet"
        assert p["lanes"]["ask"] == "sound"           # 답 필요에는 낮 묶음이 없다 — 버린다
    finally:
        conn.close()


def test_handle_pref_without_lane_fields_keeps_saved_lanes():
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.lane.result", "inbox")
    finally:
        conn.close()
    notifications.handle_pref({"quiet_from": ["22:00"]})
    conn = tracker.connect()
    try:
        assert notify.load_pref(conn)["lanes"]["result"] == "inbox"
    finally:
        conn.close()


def test_deliver_table_preselects_explicit_and_old_mutes():
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.deliver", "spawn=digest,merge=banner")
        tracker.setting_set(conn, "notify.mute_kinds", "batch,ci")
    finally:
        conn.close()
    sub = _form_of(notifications.render_page("tok")).submit()
    assert sub["dl_spawn"] == "digest" and sub["dl_merge"] == "banner"
    assert sub["dl_batch"] == "off" and sub["dl_ci"] == "off"           # 옛 음소거는 「끔」으로 보인다
    assert sub["dl_decision"] == ""
    assert sub["deliver_form"] == "1"


def test_deliver_table_is_phone_safe_markup():
    """390px 폰에서 가로로 안 넘친다 — 고정 폭 세 열 표, 이름은 줄을 바꾼다. 가로 스크롤 상자를 두지 않는다."""
    html = notifications.render_page("tok")
    css = html[html.index(".dlv-t{"):]
    css = css[:css.index("</style>")]
    assert "width:100%" in css and "table-layout:fixed" in css and "overflow-wrap:anywhere" in css
    assert "min-width" not in css and "nowrap" not in css and "overflow-x" not in css
    assert '<col class="c-kind"><col class="c-def"><col>' in html
    assert 'aria-label="결정 받는 방식"' in html


def test_handle_pref_writes_deliver_and_clears_mutes():
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.mute_kinds", "batch,quiet_digest")
        tracker.setting_set(conn, "notify.phone_notice", "send")
    finally:
        conn.close()
    notifications.handle_pref({"deliver_form": ["1"], "dl_batch": ["off"], "dl_spawn": ["digest"],
                               "dl_merge": ["banner"], "dl_decision": [""], "dl_ci": ["loud"],
                               "dl_coord": ["off,merge=sound"], "dl_notice_digest": ["digest"]})
    conn = tracker.connect()
    try:
        assert tracker.setting_get(conn, "notify.deliver") == "merge=banner,batch=off,spawn=digest"
        pref = notify.load_pref(conn)
        # 표에 줄이 없는 묶음 알림의 음소거만 남는다 · 통지 폰 발송 저장값은 안 건드린다
        assert pref["mute_kinds"] == ("quiet_digest",) and pref["phone_notice"] == "send"
        assert notify.deliver_of("batch", pref) == "off"
    finally:
        conn.close()


def test_route_pref_round_trip_preserves_old_mutes(monkeypatch):
    """처음 저장은 옛 음소거를 그대로 「끔」으로 옮긴다 — 화면을 그대로 저장했는데 꺼 둔 알림이 되살아나면 안 된다."""
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.mute_kinds", "batch")
    finally:
        conn.close()
    sub = _form_of(notifications.render_page("tok")).submit()
    sub["dl_spawn"] = "digest"
    with LiveConsole() as c:
        code, loc, _ = c.post("/notifications/pref", sub, token="tok")
    assert code == 302 and loc == "/notifications"
    conn = tracker.connect()
    try:
        assert notify.load_pref(conn)["deliver"] == {"spawn": "digest", "batch": "off"}
        assert tracker.setting_get(conn, "notify.mute_kinds") == ""
    finally:
        conn.close()


# ---- 「시킨 말과 다르게」(이슈 #20836) — 결정처럼 울리지만 답할 것은 아니다 ----

def _said_off(conn, n=1):
    import json
    conn.execute("INSERT INTO notification(at, kind, title, body, prio, sent, refs) VALUES(?,?,?,?,?,1,?)",
                 (f"2026-08-21T12:0{n}:00", "said_off", f"게이트 {n}은 안 한다", "시킨 말과 다르게 · #7\n까닭", 4, json.dumps({})))
    conn.commit()


def test_said_off_row_does_not_ask_for_an_answer(conn):
    _said_off(conn)
    html = notifications.render_page("tok")
    row = html[html.index('class="row nrow'):].split("</div></div>")[0]
    assert "갈래: 답 필요" not in row and 'title="시킨 말과 다르게"' in row and ">undo<" in row
    assert 'data-lane="ask"' in row                         # 갈래(받는 방식과 거르기)는 그대로다


def test_said_off_is_not_counted_as_something_to_answer(conn):
    _said_off(conn)
    html = notifications.render_page("tok")
    assert "답 필요·이상 0건" in html and "그 밖 1건 안 읽음" in html and "결과·기록" not in html.split("data-wd-readall")[0].split("card-title")[-1]
    assert 'data-wd-readall data-n="1"' in html
    notify.emit("decision", "결정 필요", now="2026-08-21T12:08:00", conn=conn)
    assert "답 필요·이상 1건" in notifications.render_page("tok")
