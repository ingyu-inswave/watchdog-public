"""#20794 Task 6 — 설정 카드 「묻지 않고 정하기」: 종류 다섯 줄의 두 비율, 저절로 꺼진 까닭, 저녁 알림의 시각, 저장."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import batch  # noqa: E402
import defaults  # noqa: E402
import settings_page  # noqa: E402
import settle  # noqa: E402
import tracker  # noqa: E402

AT = "2999-01-01T00:00:00"          # 30일 창과 켠 시각 뒤로 치는 때


def _conn():
    return tracker.connect()


def _with(fn):
    conn = _conn()
    try:
        return fn(conn)
    finally:
        conn.close()


def _make(conn, kind, mode, n, hit, *, start):
    """`asked` 는 `hit` 건이 권한 대로 답했고, `settled` 는 `hit` 건이 뒤집혔다(사람이 다 봤다)."""
    for i in range(n):
        did = start + i
        settle.record(conn, did, 1, kind, 1, mode, now=AT)
        if mode == "asked":
            settle.note_answer(conn, did, {0: 1 if i < hit else 2})
        else:
            if i < hit:
                settle.note_answer(conn, did, {0: 2})
            settle.mark_seen(conn, [did], now=AT)


def _page():
    return settings_page.render_page("tok")


def _card(html):
    i = html.index('id="sec-g-settle"')
    return html[i:re.compile(r'<div class="card[ "]').search(html, i).start()]


def _text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html)).strip()


def _row(card, kind):
    i = card.index(f'data-at="settle.{kind}"')
    end = card.find('<div class="field set-row', i)
    return card[i:end if end > 0 else len(card)]


def _ratios(card, kind):
    row = _row(card, kind)
    got = [re.search(rf'<span class="set-{c}"><span class="set-rl">(.*?)</span>(.*?)</span>', row) for c in ("ra", "rf")]
    return tuple(m[1] + m[2] for m in got)


def test_card_sits_right_above_delegation_and_has_the_sheet_anchor():
    html = _page()
    card_ids = re.findall(r'id="(sec-g-[a-z]+)"', html)
    assert card_ids.index("sec-g-dispose") == card_ids.index("sec-g-settle") + 1
    card = _card(html)
    assert '<span class="card-title">묻지 않고 정하기</span>' in card
    assert "켠 종류는 세션이 권하는 보기로 바로 정하고 저녁에 모아 보인다." in card


def test_lead_says_how_many_days_the_ratios_cover():
    lead = re.search(r'<p class="meta set-lead">(.*?)</p>', _card(_page()))[1]
    assert f"두 비율은 최근 {settle.RATE_DAYS}일 것이다." in lead


def test_team_view_names_the_two_ratios():
    """「팀이 정한 칸」 보기는 열 머리를 감추므로, 줄마다의 이름표는 그 보기가 아닐 때만 눈에서 걷는다."""
    with open(os.path.join(os.path.dirname(settings_page.__file__), "web", "settings.css"), encoding="utf-8") as f:
        css = f.read()
    assert ".set-main[data-team] :is(.set-th,.set-eve){display:none}" in css
    hides = [sel.strip() for sel, body in re.findall(r"([^{}]*\.set-rl)\{([^}]*)\}", css) if "clip-path" in body]
    assert len(hides) == 1 and hides[0].endswith(".set-main:not([data-team]) .set-rl")


def test_five_kinds_show_zero_and_off_words_on_the_first_day():
    card = _card(_page())
    assert [k for k in settle.KINDS if f'data-at="settle.{k}"' in card] == list(settle.KINDS)
    for kind, name in settle.KINDS.items():
        assert f">{name}</label>" in card, kind
    assert _ratios(card, "fork") == ("권한 대로 아직 0건", "뒤집힘 아직 0건")       # 켠 것(공장값)
    assert _ratios(card, "outside") == ("권한 대로 아직 0건", "뒤집힘 켜면 센다")    # 끈 것


def test_ratios_carry_their_denominators():
    def seed(conn):
        _make(conn, "fork", "asked", 34, 31, start=100)
        _make(conn, "fork", "settled", 34, 3, start=200)
        _make(conn, "launch", "asked", 18, 15, start=300)
    _with(seed)
    card = _card(_page())
    assert _ratios(card, "fork") == ("권한 대로 31 / 34건 (91%)", "뒤집힘 3 / 34건 (9%)")
    assert _ratios(card, "launch") == ("권한 대로 15 / 18건 (83%)", "뒤집힘 켜면 센다")


def test_half_percent_rounds_up():
    _with(lambda conn: _make(conn, "fork", "asked", 8, 5, start=100))        # 62.5
    assert _ratios(_card(_page()), "fork")[0] == "권한 대로 5 / 8건 (63%)"


def _braked(conn):
    defaults.put(conn, "settle.screen", "1")
    conn.commit()
    _make(conn, "screen", "settled", 8, 2, start=100)
    assert settle.brake(conn, "screen", now="2026-12-29T18:12:00")


def test_a_kind_switched_off_by_itself_says_when_and_why():
    _with(_braked)
    card = _card(_page())
    row = _row(card, "screen")
    assert "12-29 18:12 에 저절로 꺼짐 — 본 것 8건 가운데 2건을 뒤집었다. 켜면 새로 센다." in _text(row)
    assert "pause_circle" in row
    assert _ratios(card, "screen")[1] == "뒤집힘 2 / 8건 (25%)"
    assert "checked" not in row.split("set-r")[0]
    assert "저절로 꺼짐" not in _row(card, "method")


def test_saving_stamps_a_new_turned_on_time_and_drops_the_reason():
    _with(_braked)
    before = _with(lambda c: settle.turned_on(c, "screen"))
    _with(lambda c: tracker.setting_set(c, settle.ON_AT + "screen", "2000-01-01T00:00:00"))
    assert _with(lambda c: settle.turned_on(c, "method")) == ""
    settings_page.handle_save({"_form": ["settings"], "_changed": ["settle_screen,settle_method"],
                               "settle_screen": ["1"], "settle_method": ["1"]})
    assert _with(lambda c: settle.turned_on(c, "screen")) >= before
    assert _with(lambda c: settle.turned_on(c, "method")) != ""
    assert _with(lambda c: settle.off_why(c, "screen")) is None
    assert "저절로 꺼짐" not in _card(_page())


def test_a_single_row_redrawn_keeps_its_ratios():
    """팀 값과 공장값 단추는 칸 한 줄만 서버에서 다시 받는다(`row_html`) — 그 줄도 비율을 든다."""
    _with(lambda conn: _make(conn, "fork", "asked", 4, 3, start=100))
    row = _with(lambda c: settings_page.row_html(c, "settle.fork"))
    assert "3 / 4건 (75%)" in _text(row)
    assert row in _card(_page())


def test_brake_row_explains_the_rule():
    card = _card(_page())
    row = _row(card, "brake_pct")
    assert f"본 것이 {settle.BRAKE_MIN}건을 넘고 뒤집힌 비율이 이 값을 넘으면 그 종류를 끄고 다시 묻는다." in _text(row)
    assert f"최근 {settle.BRAKE_LAST}건만 센다." in _text(row)
    assert '<option value="20" selected>20퍼센트</option>' in row


def _evening():
    card = _card(_page())
    return card[card.index('class="set-eve"'):]


def _job(conn):
    batch.ensure_catalog_jobs(conn)
    return tracker.batch_job_by_key(conn, "dispose-digest")


def test_evening_line_shows_the_jobs_real_time_and_links_to_it():
    def move(conn):
        job = _job(conn)
        [s] = tracker.batch_schedules(conn, job["id"])
        tracker.batch_sched_set(conn, s["id"], "*", "20:15")
        return job["id"]
    jid = _with(move)
    eve = _evening()
    assert f'href="/batch?job={jid}#job-{jid}"' in eve and "배치 화면에서 시각 정하기" in eve
    assert "20:15 에 한 번 온다." in _text(eve)
    assert "18:30" not in eve


def test_evening_line_says_so_when_the_job_is_off():
    def off(conn):
        job = _job(conn)
        tracker.batch_set_enabled(conn, job["id"], False)
    _with(off)
    text = _text(_evening())
    assert "꺼져 있어 오지 않는다." in text and "에 한 번 온다" not in text


def test_evening_line_without_the_job():
    eve = _evening()
    assert 'href="/batch"' in eve
    assert "저녁 알림 작업이 없어 오지 않는다." in _text(eve)
