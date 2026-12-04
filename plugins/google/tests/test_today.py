import datetime as dt
import time as _time
import os, sys
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다
from helpers import fake_infra  # noqa: E402
import pytest
import assist
import cache

# autouse fixture 가 갈아 끼우기 **전**의 진짜 함수 — argv 검사용
_REAL_FETCH_CALENDAR = assist.fetch_calendar
import tracker
import today as today_mod


@pytest.fixture(autouse=True)
def _tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """일정·메일은 외부 프로세스 — 테스트에서는 부르지 않는다.

    fragment 화(2026-08-14) 이후 페이지는 fetch 를 아예 안 부르지만, fragment
    렌더 테스트가 부르므로 유지한다. _run 도 막는다 — 페이지 렌더가 어떤
    경로로든 동기 subprocess 로 돌아가면(회귀) 여기서 바로 터진다."""
    monkeypatch.setattr(today_mod.assist, "fetch_calendar",
                        lambda: [{"when": "2026-08-11 14:00 ~ 15:00",
                                  "title": "본부장 회의", "place": ""}])
    monkeypatch.setattr(today_mod.assist, "fetch_mail",
                        lambda: [{"when": "", "frm": "a@b", "subject": "제목"}])
    monkeypatch.setattr(
        today_mod.assist, "_run",
        lambda argv: (_ for _ in ()).throw(
            AssertionError(f"동기 subprocess 호출 회귀: {argv}")))


def test_today_shows_quick_form_and_items():
    conn = tracker.connect()
    tracker.create(conn, "오늘 할 일", today_on=tracker.today_str(), size="M")
    tracker.create(conn, "나중 일", due="2999-12-31", size="M")
    conn.close()
    html = today_mod.render_today_page("TOK")
    assert "할 일 한 줄" in html          # 빠른등록 폼
    assert "오늘 다룰 이슈" in html
    assert "나중 일" not in html
    # 일정·메일은 동기로 그리지 않는다 — fragment 자리가 대신 선다(6.8초 회귀 방지).
    assert 'data-frag="/fragment/today-cal"' in html
    assert 'data-frag="/fragment/today-mail"' in html
    assert "본부장 회의" not in html


def test_quick_form_returns_to_today():
    """오늘 화면에서 담았는데 목록으로 튕기면 연속 등록이 끊긴다(이슈 #1214 부터 오늘 화면은 `/today`)."""
    html = today_mod.render_today_page("TOK")
    assert 'name="back" value="/today"' in html


def test_today_loads_swipe_engine_for_now_group_paging():
    """오늘은 「지금」 묶음 셋째 칩이다(이슈 #1229 Task 5) — 넘겨 들어온 화면에서 같은 손짓으로 맡길 거리로 돌아가려면 공통
    밀기 엔진이 실려야 하고, 서브탭 줄은 `data-subnav="/"` 다."""
    import ui
    html = today_mod.render_today_page("TOK")
    assert f"<script>{ui.SWIPE_JS}</script>" in html
    assert '<div class="chips" data-subnav="/">' in html


def test_page_renders_even_when_fetchers_die(monkeypatch):
    """일정·메일 수집이 다 죽어도 페이지 골격은 뜬다 — 동기 시절엔 IMAP 이
    매달리면 TIMEOUT 까지 화면 전체가 안 떴다(2026-08-14 실사용 '안 열릴 때도
    있음'). 페이지가 fetch 를 아예 안 부른다는 게 이 판의 핵심 계약이다.

    **죽는 대역만으로는 그 계약을 못 잰다.** 카드마다 `except Exception` 으로
    제 실패를 접으므로, 골격의 어느 카드 안에서 fetch 를 불러도 그 카드의 alert
    한 장이 되고 화면은 그대로 뜬다. 그래서 부른 흔적을 함께 센다(#568 리뷰)."""
    calls = []

    def boom(name):
        def dead():
            calls.append(name)
            raise RuntimeError("죽음")
        return dead
    monkeypatch.setattr(today_mod.assist, "fetch_calendar", boom("calendar"))
    monkeypatch.setattr(today_mod.assist, "fetch_mail", boom("mail"))
    conn = tracker.connect()
    tracker.create(conn, "살아있는 할 일", state="doing", size="M")
    conn.close()
    html = today_mod.render_today_page("TOK")
    assert calls == []
    assert "살아있는 할 일" in html
    assert "할 일 한 줄" in html


def test_cal_fragment_renders_and_escapes(monkeypatch):
    """일정 제목은 남이 만든 초대에서 온다 — 외부 유래 텍스트라 esc 가 방어선."""
    monkeypatch.setattr(today_mod.assist, "fetch_calendar",
                        lambda: [{"when": "10:00 ~ 11:00",
                                  "title": "<script>x</script>", "place": ""}])
    frag = today_mod.render_cal_fragment()
    assert "<script>x</script>" not in frag
    assert "&lt;script&gt;x&lt;/script&gt;" in frag
    assert "새로고침" in frag             # 수집 시각·강제 갱신 밑줄


def test_mail_fragment_shows_count_with_link():
    frag = today_mod.render_mail_fragment()
    assert "안 읽은 메일 1건" in frag
    assert 'href="/assist"' in frag


def test_fragments_serve_cache_within_ttl(monkeypatch):
    """TTL 안 재방문은 수집을 다시 부르지 않는다 — 재방문 왕복 제거가 캐시의
    존재 이유. 두 번째 렌더가 fetch 를 또 부르면 즉시 빨갛다."""
    calls = []

    def fetch():
        calls.append(1)
        return [{"when": "w", "title": "회의", "place": ""}]
    monkeypatch.setattr(today_mod.assist, "fetch_calendar", fetch)
    today_mod.render_cal_fragment()
    today_mod.render_cal_fragment()
    assert len(calls) == 1


def test_fresh_bypasses_cache(monkeypatch):
    """?fresh=1(새로고침 링크)은 캐시를 건너뛴다 — 안 그러면 '새로고침'이
    TTL 동안 아무것도 새로 안 가져오는 거짓 버튼이 된다."""
    calls = []

    def fetch():
        calls.append(1)
        return []
    monkeypatch.setattr(today_mod.assist, "fetch_calendar", fetch)
    today_mod.render_cal_fragment()
    today_mod.render_cal_fragment(fresh=True)
    assert len(calls) == 2


def test_fresh_page_propagates_to_fragment_paths():
    html = today_mod.render_today_page("TOK", fresh=True)
    assert 'data-frag="/fragment/today-cal?fresh=1"' in html
    assert 'data-frag="/fragment/today-mail?fresh=1"' in html


def test_added_renders_toast_linking_to_issue():
    """빠른등록 302 의 ?added=<id> — '담겼다' 피드백. 무피드백이 연타를 부르고
    연타가 중복 이슈를 만들었다(2026-08-14 실사용)."""
    html = today_mod.render_today_page("TOK", added=7)
    assert 'class="toast"' in html
    assert "#7" in html and 'href="/issues/7"' in html


def test_no_added_no_toast():
    assert 'class="toast"' not in today_mod.render_today_page("TOK")


def test_empty_today_shows_no_section_noise():
    """triage 재편(요청 접수 3/11) 이후: 할 일이 하나도 없으면 섹션 카드를 하나도
    안 그린다 — 긴급이 비는 게 정상 상태라 매 섹션마다 empty 문구를 채우면
    소음이 된다(spec '오늘 화면 카드 배치' 결정). 옛 `_todo_card`의 '무엇이
    여기 오는지 말해야 한다' 단일 카드 원칙을 4섹션 체제가 대체했다 — 다른
    카드(빠른등록·일정 자리)는 그대로 산다."""
    html = today_mod.render_today_page("TOK")
    assert "priority_high" not in html
    assert "lock_open" not in html
    assert "시작일 도달" not in html
    assert "오늘 다룰 이슈" not in html
    assert "나머지 대기" not in html
    assert "할 일 한 줄" in html          # 빠른등록은 산다
    assert 'data-frag="/fragment/today-cal"' in html   # 일정 자리도 산다


def test_no_meta_refresh():
    """입력 폼이 있는 화면에 자동 갱신을 켜면 타이핑이 날아간다."""
    assert 'http-equiv="refresh"' not in today_mod.render_today_page("TOK")


def test_todo_card_isolates_db_failure(monkeypatch):
    """DB 장애가 오늘 화면 전체를 접으면 안 된다 — 회의록만 격리하고 여기를 빼두면
    가장 자주 여는 화면이 캘린더·메일·빠른등록까지 통째로 사라진다(리뷰 2R Minor)."""
    def boom(*a, **kw):
        raise OSError("attempt to write a readonly database")
    monkeypatch.setattr(tracker, "connect", boom)
    html = today_mod.render_today_page("TOK")
    assert "readonly database" in html
    assert 'data-frag="/fragment/today-cal"' in html   # 일정 자리는 그대로
    assert "할 일 한 줄" in html          # 빠른등록도 산다


def test_triage_sections_render():
    conn = tracker.connect()      # autouse _tmp_db 픽스처가 DB_PATH 를 임시화(실측)
    tracker.create(conn, "급한것", kind="urgent", size="M")
    tracker.create(conn, "리뷰답", kind="unblock", requester="김책임", size="M")
    conn.close()
    html = today_mod.render_today_page("TOK")
    assert "priority_high" in html and "긴급" in html and "급한것" in html
    assert ("lock_open" in html
            and '<span class="msr" aria-hidden="true">person</span>김책임' in html)


def test_normal_backlog_one_liner():
    conn = tracker.connect()
    tracker.create(conn, "밀린 것", size="M")   # kind 기본 normal·open — 어느 섹션에도 안 든다
    conn.close()
    html = today_mod.render_today_page("TOK")
    assert "나머지 대기 1건" in html and "/issues?state=open" in html


def test_normal_backlog_excludes_rows_shown_in_today_section():
    """kind='normal' 이면서 오늘 마감인 행은 '✅ 오늘 다룰 이슈'에 뜨는 동시에
    '나머지 대기' 숫자에도 잡히면 안 된다(리뷰 Important — 중복 카운트).
    이 행 하나가 유일한 normal·open 행이라 제외 후 카운트는 0 — '나머지 대기'
    줄 자체가 통째로 생략된다."""
    conn = tracker.connect()
    tracker.create(conn, "오늘 마감", due=tracker.today_str(), size="M")
    conn.close()
    html = today_mod.render_today_page("TOK")
    assert "오늘 다룰 이슈" in html and "오늘 마감" in html
    assert "나머지 대기" not in html


def test_triage_section_order_is_urgent_unblock_dated_today():
    """카드 순서가 뒤섞이면 폰에서 급한 것부터 보이지 않는다 — urgent→unblock→
    dated→today 고정 순서를 잠근다(리뷰 Minor)."""
    conn = tracker.connect()
    tracker.create(conn, "긴급 항목", kind="urgent", size="M")
    tracker.create(conn, "차단해제 항목", kind="unblock", size="M")
    tracker.create(conn, "시작일 항목", kind="dated", due=tracker.today_str(), size="M")
    tracker.create(conn, "오늘 항목", due=tracker.today_str(), size="M")
    conn.close()
    html = today_mod.render_today_page("TOK")
    assert (html.index("priority_high") < html.index("lock_open")
            < html.index("시작일 도달") < html.index("오늘 다룰 이슈"))


# ── 일정 카드: 오늘 + 앞으로 3일 (이슈 #64 3항) ──────────────────────────

def test_day_label_names_today_tomorrow_and_keeps_the_date():
    """'내일'만 있으면 날짜를 머릿속에서 다시 세야 하고, 날짜만 있으면 그게
    내일인지 한눈에 안 들어온다 — 둘 다 낸다."""
    t = dt.date(2026, 8, 18)                    # 화요일
    assert today_mod.day_label("2026-08-18", t) == "오늘 · 08-18(화)"
    assert today_mod.day_label("2026-08-19", t) == "내일 · 08-19(수)"
    assert today_mod.day_label("2026-08-20", t) == "모레 · 08-20(목)"
    assert today_mod.day_label("2026-08-25", t) == "08-25(화)"
    assert today_mod.day_label("깨진값", t) == ""


def test_group_by_day_keeps_order_and_splits_on_date_change():
    rows = [{"when": "2026-08-18 10:00 ~ 11:00"},
            {"when": "2026-08-18 종일"},
            {"when": "2026-08-19 14:00 ~ 15:00"}]
    got = today_mod.group_by_day(rows, dt.date(2026, 8, 18))
    assert [(lab, len(g)) for lab, g in got] == [
        ("오늘 · 08-18(화)", 2), ("내일 · 08-19(수)", 1)]


def test_group_by_day_does_not_drop_rows_with_odd_when():
    """형식이 바뀌어도 일정이 화면에서 사라지지는 않게 — 소제목만 뺀다."""
    got = today_mod.group_by_day([{"when": "10:00 ~ 11:00"}], dt.date(2026, 8, 18))
    assert got == [("", [{"when": "10:00 ~ 11:00"}])]


def test_row_shows_only_the_time_since_the_date_moved_to_the_heading():
    assert today_mod._time_of("2026-08-18 14:00 ~ 15:00") == "14:00 ~ 15:00"
    assert today_mod._time_of("2026-08-18 종일") == "종일"
    assert today_mod._time_of("14:00 ~ 15:00") == "14:00 ~ 15:00"


def test_cal_fragment_carries_three_days_grouped(monkeypatch):
    """오늘 화면에서 '다가오는 일정'을 보려고 /assist 를 한 번 더 여는 마찰을
    없앤 판(이슈 #64 3항) — 오늘분만 그리면 회귀다."""
    today = tracker.today_str()
    tomorrow = (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat()
    monkeypatch.setattr(today_mod.assist, "fetch_calendar",
                        lambda: [{"when": f"{today} 10:00 ~ 11:00",
                                  "title": "오늘 회의", "place": ""},
                                 {"when": f"{tomorrow} 14:00 ~ 15:00",
                                  "title": "내일 회의", "place": ""}])
    frag = today_mod.render_cal_fragment(fresh=True)
    assert "오늘 회의" in frag and "내일 회의" in frag
    assert "오늘 ·" in frag and "내일 ·" in frag
    assert "daysep" in frag


def test_cal_fragment_shares_the_assist_cache_key(monkeypatch):
    """/ 와 /assist 가 같은 수집 한 번을 나눠 쓴다 — 키가 갈리면 gcal 왕복이
    화면 수만큼 늘어난다.

    **소스 텍스트를 뒤지면 안 된다**: 옛 판은 `inspect.getsource` 에서 키
    이름을 찾았는데 그 이름이 docstring 에도 있어, 코드를 다른 키로 되돌려도
    초록이었다(독립 리뷰 I-3 실측). /assist 캐시를 미리 채워 두고 **수집이
    다시 일어나면 실패**하게 해서 행동으로 잰다."""
    cache.save(assist.CAL3_FRAG, [{"when": "2026-08-18 10:00 ~ 11:00",
                                   "title": "assist 가 담아 둔 것", "place": ""}])
    monkeypatch.setattr(
        today_mod.assist, "fetch_calendar",
        lambda: pytest.fail("assist 캐시가 있는데 오늘 화면이 다시 수집했다"))
    assert "assist 가 담아 둔 것" in today_mod.render_cal_fragment()


def test_calendar_card_title_matches_the_actual_window(monkeypatch):
    """제목이 창보다 넓으면 없는 날을 '일정 없음'으로 읽게 된다(독립 리뷰 I-2).

    창(`--days`)과 제목을 **한 테스트에** 묶어 둘이 따로 못 움직이게 한다.
    `gcal list --days N` 은 오늘 00:00 부터 N 달력일이므로 N=3 이면 오늘·내일·
    모레다 — `day_label` 이 이름을 주는 범위와 정확히 같아야 한다."""
    seen = []

    def fake_run(argv):
        seen.append(argv)
        return ""
    monkeypatch.setattr(today_mod.assist, "fetch_calendar",
                        _REAL_FETCH_CALENDAR)
    monkeypatch.setattr(today_mod.assist, "_run", fake_run)
    frag = today_mod.render_cal_fragment(fresh=True)
    argv = seen[0]
    assert argv[argv.index("--days") + 1] == "3"
    assert "오늘·내일·모레" in frag
    assert "앞으로 3일" not in frag           # 오늘+3 = 나흘로 읽힌다
    t = dt.date(2026, 8, 18)
    named = [today_mod.day_label((t + dt.timedelta(days=n)).isoformat(), t)
             for n in range(4)]
    assert [n.split(" ·")[0] for n in named[:3]] == ["오늘", "내일", "모레"]
    assert named[3].startswith("08-21")       # 창 밖은 이름을 안 준다


# ── 브리핑 한 줄(이슈 #559 Task 3) ────────────────────────────────────────
# BRIEFING_DIR 격리는 google `tests/isolate.py` 의 `_isolate_briefing_dir`(옛 conftest autouse) 가
# nightly·docs_stale 과 같은 계약으로 이미 해 준다 — 여기서 다시 안 한다.

def test_briefing_line_hidden_when_no_report_today():
    """오늘치 브리핑이 하나도 없으면 그 한 줄이 아예 안 뜬다 — 빈 섹션은
    오늘 화면의 적이다(`waiting_card` 와 같은 규율)."""
    html = today_mod.render_today_page("TOK")
    assert "브리핑" not in html


def test_briefing_line_shows_link_when_report_exists_today():
    day = tracker.today_str()
    p = today_mod.briefing_paths.slot_dir(day, "open")
    os.makedirs(p)
    with open(os.path.join(p, "report.html"), "w") as f:
        f.write("<h1>x</h1>")
    html = today_mod.render_today_page("TOK")
    assert f'href="/briefing/{day}/open"' in html
    assert "개시" in html


def test_briefing_line_failure_does_not_break_page(monkeypatch):
    """브리핑 칸이 예외를 던져도 나머지 화면은 뜬다 — 카드 하나가 전체를
    죽이면 안 된다. 브리핑 칸 **앞**(빠른등록)과 **뒤**(같은 왼쪽 칸 끝의
    today-mail fragment)를 양쪽 다 잰다 — 앞만 재면 예외가 뒤쪽만 끊어도
    이 테스트는 초록으로 남는다."""
    def boom(day, slot):
        raise OSError("disk gone")
    monkeypatch.setattr(today_mod.briefing_paths, "report_path", boom)
    html = today_mod.render_today_page("TOK")
    assert "할 일 한 줄" in html
    assert "브리핑" not in html
    assert 'data-frag="/fragment/today-mail"' in html


# ── 상황판(이슈 #558) ──────────────────────────────────────────────────────

def _snap(ts_offset=0, checks=None):
    import time as _t
    return {"ts": _t.time() - ts_offset,
            "checks": checks if checks is not None
            else [{"name": "ntfy", "ok": True}, {"name": "disk", "ok": True}]}


def test_signal_strip_has_six_tiles_each_linking_to_its_screen(monkeypatch):
    """여섯 칸이 다 서고, 칸마다 그 값을 자세히 보는 화면으로 간다.

    칸이 조용히 빠지는 것이 이 띠의 가장 나쁜 고장이다 — 사람은 빠진 칸을
    '문제 없음'으로 읽지 '못 읽었음'으로 읽지 않는다."""
    fake_infra(monkeypatch)   # 현황 제공자 대역 — 관제소 레인엔 개인 home 이 없다
    html = today_mod.dash_tiles(snap=_snap())
    for href in ("/decisions", "/issues", "/infra", "/merge", "/live",
                 "/calendar"):
        assert f'href="{href}"' in html, href
    assert html.count('class="tile"') == 6


def test_strip_drops_the_check_tile_only_without_infra_provider(monkeypatch):
    """현황 제공자가 없는 콘솔(home 을 끈 설치)은 점검 칸을 빼고 다섯 칸을 낸다 — 감시가 없으니
    그 칸은 영영 `모름` 이고, `/infra` 도 같은 조건에서 점검 카드를 숨긴다. 제공자가 있으면 스냅숏이
    없어도 칸은 선다(감시가 아직 안 돈 것은 `모름` 이 맞다)."""
    import plugin_registry

    class P:
        def snapshot(self):
            return None
    monkeypatch.setitem(plugin_registry.PROVIDERS, "infra", P())
    for snap in (_snap(), None):
        html = today_mod.dash_tiles(snap=snap)
        assert 'href="/infra"' in html and html.count('class="tile"') == 6
    monkeypatch.delitem(plugin_registry.PROVIDERS, "infra")
    html = today_mod.dash_tiles(snap=None)
    assert 'href="/infra"' not in html and "감시 스냅샷" not in html
    assert html.count('class="tile"') == 5


def test_stale_snapshot_is_unknown_not_green(monkeypatch):
    """**이 판의 핵심 단언.** 감시가 멈춰 스냅샷이 낡으면 마지막 초록을 그대로
    그리면 안 된다 — 감시가 죽은 바로 그때 화면이 가장 안심시킨다.

    문턱은 감시 주기(`systemd/watchdog.timer.in` 의 OnUnitActiveSec=5min)에서
    나온다. 한 주기 지난 값은 여전히 정상이고, 두 주기를 놓치면 모름이다."""
    fake_infra(monkeypatch)   # 현황 제공자 대역 — 관제소 레인엔 개인 home 이 없다
    fresh = today_mod.dash_tiles(snap=_snap(60))
    assert "모두 정상" in fresh and "모름" not in fresh

    one_cycle = today_mod.dash_tiles(snap=_snap(330))
    assert "모두 정상" in one_cycle, "한 주기 지난 값까지 모름이면 늘 빨갛다"

    # **문턱을 상수에서 읽어 오지 않는다.** `_SNAP_STALE_SEC + 1` 로 재면 누가
    # 상수를 10억으로 바꿔도 테스트 입력이 함께 따라가 영원히 초록이다(실측:
    # 그 변이가 살아남았다). 절대 시각으로 재고, 상수 자체는 범위로 가둔다.
    stale = today_mod.dash_tiles(snap=_snap(3600))
    assert "모름" in stale
    assert "모두 정상" not in stale

    assert "모름" in today_mod.dash_tiles(snap=None)


def test_period_matches_the_timer_that_actually_writes_the_snapshot():
    """**값을 진짜 출처에 묶는다**(재리뷰 Imp 1).

    `/infra` 와 같은 값인지만 재면 둘 다 같은 상수에서 파생되므로, 그 상수를
    50분으로 바꾸는 변이가 스위트 전체를 통과한다(재리뷰 실측: 4,693건 중
    실패 목록이 바이트 단위로 동일했다). 그러면 감시가 죽어도 두 화면이
    사이좋게 50분 동안 「모두 정상」이라 말한다 — 이 판이 없애려던 고장을
    두 배로 하는 셈이다.

    스냅샷을 실제로 쓰는 것은 핵심 `systemd/watchdog.timer.in` 이다. 거기 적힌 주기와
    상수가 어긋나면 RED — 타이머를 10분으로 바꾸는 날 상수도 같이 고치게 된다."""
    import pathlib
    import re as _re
    import config
    unit = (pathlib.Path(ghelpers.WD)
            / "systemd" / "watchdog.timer.in").read_text(encoding="utf-8")
    m = _re.search(r"OnUnitActiveSec=(\d+)min", unit)
    assert m, "watchdog.timer 에서 주기를 못 읽었다 — 형식이 바뀌었나"
    assert config.WATCH_PERIOD_SEC == int(m.group(1)) * 60


def test_refetch_round_does_not_ask_the_session_again():
    """재조회 라운드는 일정을 기다리려고 도는 것이다 — 세션을 다시 물으면
    백오프(4·8·16초)가 음수 캐시 창(2초) 밖이라 라운드마다 새 ssh 가 되고,
    timeout 15초가 화면 하나에 다섯 번 붙는다(재리뷰 Imp 2)."""
    import console
    asked, peeked = [], []
    real_ask, real_peek = console._agents_or_none, console.peek_agents
    console._agents_or_none = lambda: (asked.append(1), ({}, ""))[1]
    console.peek_agents = lambda *a, **k: (peeked.append(1), ({}, 100))[1]
    try:
        ghelpers.fragment("dash-tiles", {}, False)
        assert (len(asked), len(peeked)) == (1, 0), "0라운드는 물어본다"
        html = ghelpers.fragment("dash-tiles", {"r": ["1"]}, False)[1]
        assert (len(asked), len(peeked)) == (1, 1), "재조회는 훔쳐만 본다"
        # **나이 배관까지 잰다**(5차 I3) — `sessions_age=age` 를 None 으로
        # 바꾸는 변이가 스위트 전체를 통과했다. 포맷터만 재는 테스트는
        # peek 이 나이를 상수로 거짓말해도 초록이다.
        assert "1분 전 수집" in _tile_of(html, "/live")
    finally:
        console._agents_or_none, console.peek_agents = real_ask, real_peek


def test_last_round_stops_pretending_to_check():
    """다음 라운드가 없는 응답이 `확인 중` 이라 말하면, gcal 이 죽은 날 그 칸이
    영원히 알아보는 척한다 — C1 이 세션 칸에서 고친 바로 그 거짓말이다
    (재리뷰 Imp 4)."""
    mid = today_mod.dash_tiles(snap=_snap(), agents={}, cal=None,
                               fragment=True, round_no=1)
    assert "확인 중" in _tile_of(mid, "/calendar")
    assert "data-refetch" in mid

    last = today_mod.dash_tiles(snap=_snap(), agents={}, cal=None,
                                fragment=True,
                                round_no=today_mod._REFETCH_MAX)
    assert "못 물어봄" in _tile_of(last, "/calendar")
    assert "확인 중" not in last
    assert "data-refetch" not in last, "더 안 올 건데 또 부르면 안 된다"


def test_stale_threshold_is_the_same_one_infra_uses():
    """**문턱은 한 벌이어야 한다.** 따로 적었더니 601~720초 창에서 `/infra` 는
    "낡음" 배너를 세우는데 첫 화면 타일만 초록이었다(리뷰 I1 실측) — 같은 파일
    하나를 보는 두 화면이 다른 진실을 말했다.

    범위로만 가두면(종전 `300 < x < 3600`) 문턱을 50분으로 바꾸는 변이가 그냥
    지나간다 — 그 값으로도 `_snap(330)` 은 초록, `_snap(3600)` 은 모름이라
    다른 단언도 전부 통과한다. 같은 값인지를 직접 잰다."""
    import console
    assert today_mod._SNAP_STALE_SEC == console.STALE_AFTER_SEC
    assert today_mod._SNAP_CYCLE_SEC == console.WATCH_PERIOD_SEC


def test_fragment_response_is_not_a_terminus():
    """**fragment 가 종착점이면 칸이 영원히 `…` 로 굳는다**(리뷰 C1).

    이 경로는 일정을 캐시에서 훔쳐보기만 하는데, 3분 넘게 쉰 뒤의 첫 방문에선
    그 캐시가 비어 있고 같은 순간 `/fragment/today-cal` 이 gcal 을 돌고 있다.
    이쪽이 먼저 끝나므로 다시 `…` 를 실어 오는데, 재조회 표식이 없으면 FRAG_JS
    는 거기서 멈춘다(성공 응답에서 FRAG_JS 가 보는 속성은 `data-refetch` 뿐)."""
    cold = today_mod.dash_tiles(snap=_snap(), agents={}, cal=None, fragment=True)
    assert f'data-refetch="{today_mod._DASH_FRAG}?r=1"' in cold

    warm = today_mod.dash_tiles(snap=_snap(), agents={}, cal=([], 5),
                                fragment=True)
    assert "data-refetch" not in warm, "다 따뜻한데 다시 받으면 띠가 깜빡인다"
    assert "data-frag" not in warm


def test_failed_session_query_does_not_say_it_is_checking():
    """'아직 안 물어봤다'와 '물어봤는데 실패했다'는 다른 말이다(리뷰 C1).
    후자에 `확인 중` 을 띄우면 알아보는 주체가 없는데 알아보는 척이 된다 —
    바로 아래 관제 카드는 "못 물어봤다"고 정직하게 말하는 그 순간에."""
    failed = today_mod.dash_tiles(snap=_snap(), agents=None, cal=([], 5),
                                  fragment=True, sessions="failed")
    assert "못 물어봄" in _tile_of(failed, "/live")
    assert "확인 중" not in _tile_of(failed, "/live")

    # **아직 안 물어본 것은 실패가 아니다** — 셋을 둘로 접으면 여기서 거짓이
    # 난다(3차 리뷰 C1). fragment 여부가 아니라 상태가 말을 정한다.
    unasked = today_mod.dash_tiles(snap=_snap(), agents=None, cal=([], 5))
    assert "확인 중" in _tile_of(unasked, "/live")
    # fragment 쪽은 **재조회가 실제로 나가는 입력**으로 재야 한다(5차 I2).
    mid = today_mod.dash_tiles(snap=_snap(), agents=None, cal=None,
                               fragment=True, sessions="unasked")
    assert "확인 중" in _tile_of(mid, "/live")


def test_recent_done_counts_issues_not_events():
    """한 이슈가 리포트하고 닫히는 것이 표준 경로라, 이벤트를 그대로 세면 같은
    이슈를 두 번 센다 — 실 DB 24시간 이벤트 32건이 이슈로는 18개였다(1.8배,
    리뷰 I3). 행이 있던 시절엔 사람이 두 줄을 눈으로 알아챘지만 수 하나만
    남으니 대조할 방법이 사라진다."""
    conn = tracker.connect()
    try:
        a = tracker.create(conn, "한 이슈", size="M")
        tracker.add_event(conn, "report", issue_id=a, detail="1차")
        tracker.add_event(conn, "close", issue_id=a)
        # **운영 모양으로 넣는다**(재리뷰 Imp 3). tracker 의 close·report 두
        # writer 는 `bg_id` 를 빈 문자열로 넣는다 — `"bg:"+bg_id` 를 키로 쓰면
        # 이 두 행이 같은 키가 되어 조용히 하나로 접힌다. 그걸 재려면 픽스처가
        # 운영이 실제로 만드는 모양이어야 하고, 이슈 없는 행이 **둘 이상**이어야
        # 한다(한 건이면 접혀도 수가 같아 아무것도 못 잰다).
        tracker.add_event(conn, "close", issue_id=None)
        tracker.add_event(conn, "close", issue_id=None)
    finally:
        conn.close()
    html = today_mod.render_sessions_fragment({})
    # 「최근 끝남」 줄만 잘라 본다 — 띠·다른 절까지 훑으면 나중에 "돌고 있음
    # 2건" 류가 붙는 날 거짓 RED 가 난다(3차 리뷰 Minor).
    i = html.index("최근 끝남")
    line = html[i:html.index("</p>", i)]
    assert "3건" in line, "이슈 1개 + 이슈 없는 행 2개 = 3"
    assert "4건" not in line, "이벤트(4)로 세면 안 된다"
    assert "2건" not in line, "이슈 없는 행을 하나로 접으면 안 된다"


def test_waiting_card_says_when_it_could_not_ask():
    """「내 차례」는 이제 이 카드밖에 없다 — ssh 가 죽은 동안 조용히 사라지면
    막힌 세션이 첫 화면에서 통째로 증발한다(리뷰 I5)."""
    card = today_mod.waiting_card(agents=None, asked=True)
    assert "못 물어봤다" in card
    assert 'class="frag-stub"' not in card, "못 물어본 것을 숨기면 안 된다"


def test_hint_line_is_not_printed_twice_on_one_screen():
    """분류 제안은 위임 큐 카드가 낸다 — 대기 카드에도 적으면 첫 화면 한 장에
    같은 문장이 두 번 뜬다(리뷰 I7). 이 판이 카드 두 장을 지운 근거가 바로
    "같은 사실을 두 곳에서 세지 않는다" 였다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "미정 이슈", size="M")
        tracker.set_owner_hint(conn, iid, "claude")
        # **카드가 실제로 그려지게 만든다.** 이게 없으면 `waiting_card()` 가
        # 기다리는 게 0이라 빈 문자열을 내고, "분류 제안이 없다"는 단언이
        # 아무것도 안 지킨다 — 그 줄을 도로 넣는 변이가 그냥 통과했다(실측).
        other = tracker.create(conn, "결정 있는 이슈", size="M")
        tracker.add_decision(conn, other, title="답 필요", body="b")
    finally:
        conn.close()
    card = today_mod.waiting_card()
    assert "나를 기다리는 것" in card, "빈 카드에서 재면 이 테스트는 가짜다"
    assert "분류 제안" not in card
    assert "분류 제안" in today_mod._delegation_card("TOK")
    assert today_mod.render_today_page("TOK").count("분류 제안") == 1


def test_tile_min_width_lets_the_ellipsis_fire():
    """`1fr` 은 `minmax(auto,1fr)` 이라 트랙 최소폭이 칸 내용의 min-content 다.
    `.s{white-space:nowrap}` 이 그걸 한 줄 통짜 폭으로 만들어, 점검이 둘 깨진
    날 390px 폰에서 104px 넘쳤다(리뷰 I4 실측) — ellipsis 는 발화조차 안 했다.
    `min-width:0` 이 그 자동 최소 크기를 0으로 내린다."""
    import ui
    i = ui.CSS.index(".tile{")
    assert "min-width:0" in ui.CSS[i:i + 700]


def test_failed_check_names_what_failed(monkeypatch):
    fake_infra(monkeypatch)   # 현황 제공자 대역 — 관제소 레인엔 개인 home 이 없다
    html = today_mod.dash_tiles(
        snap=_snap(10, [{"name": "ntfy", "ok": False},
                        {"name": "disk", "ok": True}]))
    assert "ntfy" in html and "실패" in html
    assert "모두 정상" not in html


def test_tile_colour_never_speaks_alone():
    """색이 붙은 칸은 반드시 낱말도 갖는다(ui.py 머리말의 접근성 원칙).
    다크모드·색약·흑백에서 색이 죽어도 판정이 남아야 한다."""
    import re
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "긴급 일", kind="urgent", size="M")
        tracker.add_decision(conn, iid, title="답 필요", body="b")
    finally:
        conn.close()
    # 초록만 도는 입력으로 재면 warn·bad 경로를 한 번도 안 훑는다(리뷰 Minor).
    # 긴급 이슈(bad)·열린 결정(warn)·점검 실패(bad)를 한 판에 함께 넣는다.
    html = today_mod.dash_tiles(
        snap=_snap(10, [{"name": "ntfy", "ok": False},
                        {"name": "disk", "ok": True}]))
    seen = set()
    for m in re.finditer(r'<div class="v (ok|warn|bad)">.*?</div>(.*?)</a>',
                         html, re.S):
        seen.add(m.group(1))
        assert '<div class="s">' in m.group(2), m.group(0)[:120]
    assert {"warn", "bad"} <= seen, f"색 경로를 다 안 훑었다: {seen}"


def test_waiting_card_is_silent_when_nothing_waits():
    """아무도 나를 안 기다리는 것이 정상 상태다 — 그때마다 '없다' 한 줄을
    그리면 이 카드가 소음이 된다(빈 섹션은 오늘 화면의 적이다)."""
    assert today_mod.waiting_card() == ""
    # 세션을 아직 모를 때만 자리를 남기는데, 그 자리는 **안 보인다**.
    stub = today_mod.waiting_card(frag="/fragment/today-waiting")
    assert 'class="frag-stub"' in stub
    assert 'data-frag="/fragment/today-waiting"' in stub
    assert "나를 기다리는 것" not in stub


def test_blocked_session_is_counted_in_exactly_one_place():
    """「내 차례」는 대기 카드로 이사했다. 관제 카드에 그대로 두면 같은 사실을
    두 군데서 따로 세게 되고, 둘이 갈리는 날 어느 쪽이 참인지 알 수 없다.
    묶음 근거는 agents state 가 아니라 잡 tempo 다(이슈 #1024)."""
    from helpers import write_job_state
    write_job_state("bbbb0001", {"tempo": "blocked"})
    agents = {"bbbb0001": {"id": "bbbb0001", "state": "blocked", "name": "막힌 세션"},
              "cccc0001": {"id": "cccc0001", "state": "working", "name": "도는 세션"}}
    card = today_mod.waiting_card(agents)
    assert "막힌 세션" in card and "도는 세션" not in card
    sess = today_mod.render_sessions_fragment(agents)
    assert "도는 세션" in sess and "막힌 세션" not in sess


def test_tile_counts_my_turn_with_the_same_verdict_as_the_card():
    """띠의 「내 차례 N건」은 대기 카드와 같은 판정(`sessionlist.bucket_bgs`)으로 센다
    (이슈 #1032). 질문 카드가 열려도 agents state 는 working 으로 남으므로(spec 1.3),
    state 로 세면 카드엔 서는 세션이 띠에선 0 이 된다 — 같은 화면이 두 수를 낸다."""
    from helpers import write_job_state
    write_job_state("dddd0001", {"tempo": "blocked"})
    agents = {"dddd0001": {"id": "dddd0001", "state": "working", "name": "질문 카드 연 세션"},
              "cccc0001": {"id": "cccc0001", "state": "working", "name": "도는 세션"}}
    cell = _tile_of(today_mod.dash_tiles(snap=_snap(), agents=agents, cal=([], 5),
                                         sessions="known"), "/live")
    assert "내 차례 1건" in cell, cell
    assert "질문 카드 연 세션" in today_mod.waiting_card(agents)
    # 거꾸로도: state 가 blocked 라도 판정이 wait 가 아니면 세지 않는다.
    stale = {"bbbb0001": {"id": "bbbb0001", "state": "blocked", "name": "x"}}
    assert "내 차례" not in _tile_of(today_mod.dash_tiles(
        snap=_snap(), agents=stale, cal=([], 5), sessions="known"), "/live")


def test_tile_says_it_could_not_count_when_the_verdict_fails(monkeypatch):
    """판정이 실패하면 「내 차례」를 0 이라 말하지 않는다 — 0 은 「아무도 안 기다린다」로
    읽힌다. 다른 칸은 그대로 산다(이 칸 하나만 접는다)."""
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(today_mod.recent, "live_partition", boom)
    agents = {"q1": {"id": "q1", "state": "working", "name": "x"}}
    html = today_mod.dash_tiles(snap=_snap(), agents=agents, cal=([], 5), sessions="known")
    assert "내 차례 못 셈" in _tile_of(html, "/live")
    assert "못 읽음" not in _tile_of(html, "/decisions")


def test_running_sessions_are_capped_and_the_rest_counted():
    """세션 목록이 폰 화면 절반(2221px 중 1059px)을 먹던 자리다 — 상위 몇 건만
    두고 나머지는 수로 말한다. 잘린 것을 수로도 안 말하면 실종이 된다."""
    n = today_mod._LIVE_ROWS_MAX + 2
    agents = {f"w{i}": {"id": f"w{i}", "state": "working", "name": f"세션{i}"}
              for i in range(n)}
    sess = today_mod.render_sessions_fragment(agents)
    assert sess.count('class="row"') == today_mod._LIVE_ROWS_MAX
    assert f"돌고 있음 {n}건" in sess
    assert "그 밖에 2건" in sess


def _tile_of(html, href):
    """href 로 가는 타일 한 칸만 잘라낸다. 띠 전체에서 낱말을 찾으면 **옆 칸이
    대신 통과시킨다** — `…` 는 세션 칸에도 일정 칸에도 뜨므로, 세션을 0으로
    접는 변이가 일정 칸의 `…` 덕에 살아남았다(실측).

    **먼저 띠로 좁힌다.** 페이지 전체를 넘기면 같은 href 가 드로어·서브탭에도
    있어서 내비 링크를 타일로 착각한다(실측 1회 낚였다)."""
    j = html.find('class="tiles sig"')
    if j >= 0:
        html = html[j:html.index("</div>", html.index("</a></div>", j))]
    i = html.index(f'href="{href}"')
    return html[i:html.index("</a>", i)]


def test_unknown_agents_is_not_zero_sessions():
    """조회 실패는 '세션 없음'이 아니다 — 0으로 그리면 돌고 있는 세션을 화면이
    없다고 말한다(리뷰 I2 계약)."""
    # 일정은 **아는 값**을 준다 — 그래야 모르는 칸이 세션 하나로 좁혀진다.
    html = today_mod.dash_tiles(snap=_snap(), agents=None, cal=([], 10))
    assert "…" in _tile_of(html, "/live")
    assert "…" not in _tile_of(html, "/calendar")
    known = today_mod.dash_tiles(snap=_snap(), agents={}, cal=([], 10))
    assert "…" not in _tile_of(known, "/live")
    assert "0" in _tile_of(known, "/live")


def test_page_never_collects_agents_or_calendar_synchronously():
    """골격은 11ms 다. 비싼 수집(ssh 0.5초·gcal)이 동기 경로로 새면 여기서
    드러난다 — `_no_network` fixture 가 assist._run 을 이미 막고 있고, 여기선
    캐시 조회조차 골격이 스스로 하지 않는다는 것(console 이 넣어 준다)을 잰다."""
    called = []
    monkey = today_mod.cache.load
    today_mod.cache.load = lambda *a, **k: called.append(a) or None
    try:
        today_mod.render_today_page("TOK")
    finally:
        today_mod.cache.load = monkey
    assert called == [], f"골격이 캐시를 직접 읽었다: {called}"


def test_session_cell_survives_the_whole_refetch_walk():
    """**라운드를 캐시 시계와 함께 걷는다.** 3차 리뷰 C1 이 여기서 나왔다 —
    종전 그물은 호출 횟수만 세거나(`test_refetch_round_does_not_ask...`) 성공한
    빈 dict 를 넣어(`agents={}`) 만료 갈래를 한 번도 안 밟았다. 그래서 변이
    22종과 스위트 4842 가 전부 초록인데 화면은 거짓말을 했다.

    백오프는 응답 +4·12·28초다. 표시용 지평이 그보다 좁으면 2라운드부터
    캐시가 비고, 조회는 성공했는데 화면이 `못 물어봄` 이라 말한다."""
    import console
    rows = {"a": {"id": "a", "state": "working", "name": "도는것"}}
    saved = dict(console._agents_cache)
    try:
        for age in (0.0, 4.0, 12.0, 28.0):
            console._agents_cache.update(
                {"rows": rows, "at": _time.time() - age, "gen": 0,
                 "err": None, "err_at": 0.0})
            rnd = {0.0: 0, 4.0: 1, 12.0: 2, 28.0: 3}[age]
            html = ghelpers.fragment(
                "dash-tiles", {"r": [str(rnd)]} if rnd else {}, False)[1]
            cell = _tile_of(html, "/live")
            assert "못 물어봄" not in cell, (
                f"캐시 {age}초 · {rnd}라운드에서 성공한 조회를 실패라 했다")
            assert "1" in cell
    finally:
        console._agents_cache.clear()
        console._agents_cache.update(saved)


def test_peek_horizon_outlasts_the_whole_backoff_window():
    """지평이 백오프 창보다 좁으면 위 테스트가 잡는 거짓이 **구조적으로**
    가능해진다. FRAG_JS 는 4·8·16초로 세 번 도니 총 28초다."""
    # 리터럴을 박으면 FRAG_JS 백오프가 바뀌는 날 안 따라온다(4차 리뷰 Minor).
    assert today_mod.DASH_AGENTS_MAX_AGE > today_mod._BACKOFF_TOTAL_SEC


def test_failed_first_round_does_not_heal_into_checking():
    """0라운드 조회가 실패하면 그 판정이 라운드를 타고 가야 한다. 음수 캐시는
    2초짜리라 4초 뒤 라운드까지 못 간다 — 안 실어 나르면 `못 물어봄` 이
    `확인 중` 으로 되살아나 없던 희망을 만든다."""
    import console
    saved = dict(console._agents_cache)
    real = console._agents_or_none
    console._agents_or_none = lambda: (None, "ssh 죽음")
    try:
        console._agents_cache.update({"rows": None, "at": 0.0, "gen": 0,
                                      "err": None, "err_at": 0.0})
        first = ghelpers.fragment("dash-tiles", {}, False)[1]
        assert "못 물어봄" in _tile_of(first, "/live")
        # **URL 전체로 잰다.** `"s=0" in ...` 은 구분자가 사라진 `?r=1s=0` 도
        # 통과시켰고(4차 리뷰 I2 변이 실측 생존), 그러면 `r` 이 비수치가 되어
        # 매 라운드가 0으로 접혀 라운드마다 새 ssh 를 탄다.
        assert f'data-refetch="{today_mod._DASH_FRAG}?r=1&amp;s=0"' in first

        later = ghelpers.fragment(
            "dash-tiles", {"r": ["2"], "s": ["0"]}, False)[1]
        assert "못 물어봄" in _tile_of(later, "/live")
        assert "확인 중" not in _tile_of(later, "/live")
    finally:
        console._agents_or_none = real
        console._agents_cache.clear()
        console._agents_cache.update(saved)


def test_skeleton_with_cold_calendar_says_checking_not_failed():
    """골격은 아무에게도 안 물어봤다 — 그 칸을 `못 물어봄` 이라 하면 거짓이다.
    지금은 `render_today_page` 가 `cal is None` 일 때 `data-frag` 를 다는
    불변식이 그걸 막는데, 그 줄을 정리하는 커밋 한 번에 무너진다(3차 리뷰 I1).
    불변식 자체를 여기서 고정한다."""
    html = today_mod.render_today_page("TOK")
    assert f'data-frag="{today_mod._DASH_FRAG}"' in html
    assert "확인 중" in _tile_of(html, "/calendar")
    assert "못 물어봄" not in html
    # **불변식에 기대지 않고 기본값 자체를 잰다.** 위 단언은 골격이 `frag` 를
    # 달아 주는 덕에 통과하므로, 그 줄을 정리하는 커밋은 못 잡는다.
    bare = today_mod.dash_tiles(snap=_snap(), agents={}, cal=None)
    assert "확인 중" in _tile_of(bare, "/calendar")
    assert "못 물어봄" not in bare


def test_failure_beats_a_warm_cache():
    """**실패는 캐시를 이긴다.** `live_agents` 의 실패 갈래는 `err` 만 심고
    `rows` 는 안 지우므로 실패 직전 캐시가 반드시 남아 있다. 그걸 그리면
    옵저버가 눈이 먼 사실이 화면에서 사라지고, 같은 화면의 「나를 기다리는 것」
    카드와 정면으로 모순한다 — 카드는 "못 물어봤다"고 말하는데 띠만 초록
    숫자를 낸다(4차 리뷰 Critical, 타워 락업 시나리오에서 재현)."""
    rows = {"a": {"id": "a", "state": "working", "name": "도는것"}}
    warm = today_mod.dash_tiles(snap=_snap(), agents=rows, cal=([], 5),
                                fragment=True, sessions="failed",
                                sessions_age=64)
    cell = _tile_of(warm, "/live")
    assert "못 물어봄" in cell
    assert "도는 중" not in cell and ">1<" not in cell

    # 같은 순간 대기 카드와 말이 맞아야 한다.
    card = today_mod.waiting_card(agents=None, asked=True)
    assert "못 물어봤다" in card


def test_unknown_state_falls_to_the_pessimistic_side():
    """모르는 값(오타·구형 bool)이 조용히 낙관으로 떨어지면 또 못 잡는다 —
    이 판의 결함이 전부 '어느 낱말이 뜨나'였다(4차 리뷰 Minor)."""
    for bad in (True, False, "", "checking", None):
        html = today_mod.dash_tiles(snap=_snap(), agents={"a": {"id": "a"}},
                                    cal=([], 5), fragment=True, sessions=bad)
        cell = _tile_of(html, "/live")
        assert "못 물어봄" in cell, bad
        # **문구는 중립이라야 한다.** 오타로 접힌 경우 관제 카드는 세션을
        # 정상으로 그리므로, 여기서 "조회가 실패했다"고 단언하면 한 화면 안에서
        # 또 모순한다 — 이 판이 고쳐 온 바로 그 모양이다(5차 Minor).
        assert "조회가 실패했다" not in cell, bad
    real = today_mod.dash_tiles(snap=_snap(), agents=None, cal=([], 5),
                                fragment=True, sessions="failed")
    assert "조회가 실패했다" in _tile_of(real, "/live"), "진짜 실패는 사유를 말한다"


def test_session_cell_confesses_its_age():
    """120초 지평을 쓰기로 했으면 100초 된 수를 지금 수처럼 그리면 안 된다.
    `_tile_checks` 가 스냅샷 나이를 tip 에 다는 것과 같은 계약(4차 리뷰)."""
    rows = {"a": {"id": "a", "state": "working", "name": "x"}}
    html = today_mod.dash_tiles(snap=_snap(), agents=rows, cal=([], 5),
                                sessions="known", sessions_age=100)
    assert "1분 전 수집" in _tile_of(html, "/live")


def test_terminal_round_does_not_freeze_on_checking_after_invalidate():
    """발사·종료·인계가 `invalidate_agents()` 를 부르면 걷는 도중 캐시가 빈다.
    그때 종착 라운드가 `확인 중` 으로 굳으면 아무도 다시 안 묻는데 알아보는
    척한다 — 일정 칸엔 이 계약의 테스트가 있었고 세션 칸엔 없었다(4차 I1).
    이 화면엔 자동 갱신이 없어 사람이 새로고침할 때까지 그대로다."""
    # **`cal` 을 차갑게 둔다.** 종전엔 `cal=([], 5)`(따뜻함)로 재서, 라운드와
    # 무관하게 재조회가 애초에 안 나가는 입력이었다 — 단언의 근거 문장("아직
    # 더 오면")이 거짓이었고, 그 틀린 답을 테스트가 못 박아 올바른 수리를
    # RED 로 만들었다(5차 리뷰 I2).
    last = today_mod.dash_tiles(snap=_snap(), agents=None, cal=None,
                                fragment=True, sessions="unasked",
                                round_no=today_mod._REFETCH_MAX)
    cell = _tile_of(last, "/live")
    assert "못 물어봄" in cell and "확인 중" not in cell
    assert "data-refetch" not in last, "상한을 진짜로 재려면 cal 이 차가워야 한다"

    mid = today_mod.dash_tiles(snap=_snap(), agents=None, cal=None,
                               fragment=True, sessions="unasked", round_no=1)
    assert "확인 중" in _tile_of(mid, "/live"), "아직 더 오면 확인 중이 참이다"
    assert "data-refetch" in mid

    # **일정이 따뜻해지면 루프가 거기서 끝난다** — 그게 이 루프의 정상 종료
    # 사유다. 라운드가 남아 있어도 세션 칸은 더 이상 알아보는 척하면 안 된다.
    warm = today_mod.dash_tiles(snap=_snap(), agents=None, cal=([], 5),
                                fragment=True, sessions="unasked", round_no=1)
    assert "data-refetch" not in warm
    assert "못 물어봄" in _tile_of(warm, "/live")
    assert "확인 중" not in _tile_of(warm, "/live")


def test_peek_agents_reports_the_age_it_found():
    """`peek_agents` 가 나이를 상수로 거짓말해도 종전 그물은 전부 초록이었다
    (5차 리뷰 I3 변이 실측 생존). 나이 자체를 여기서 잰다."""
    import console
    saved = dict(console._agents_cache)
    try:
        console._agents_cache.update(
            {"rows": {"a": {"id": "a"}}, "at": _time.time() - 100,
             "gen": 0, "err": None, "err_at": 0.0})
        rows, age = console.peek_agents(today_mod.DASH_AGENTS_MAX_AGE)
        assert rows is not None
        assert 95 <= age <= 105, age
        # 지평 밖이면 둘 다 None — 나이만 남기면 호출부가 헷갈린다.
        assert console.peek_agents(10) == (None, None)
    finally:
        console._agents_cache.clear()
        console._agents_cache.update(saved)


def test_skeleton_carries_the_age_through_the_real_route():
    """골격의 나이 배관(`agents_age=_peek[1]`)은 렌더 함수를 직접 부르는
    테스트가 한 줄도 안 지난다 — 라우트가 인자를 빠뜨려도 초록이다.
    실제 소켓으로 `/` 를 지나가며 잰다(helpers.LiveConsole 의 존재 이유)."""
    import console
    from helpers import LiveConsole
    saved = dict(console._agents_cache)
    try:
        console._agents_cache.update(
            {"rows": {"a": {"id": "a", "state": "working", "name": "x"}},
             "at": _time.time() - 2, "gen": 0, "err": None, "err_at": 0.0})
        with LiveConsole() as lc:
            code, html = lc.get("/today")
        assert code == 200
        # 나이가 안 실리면 tip 자체가 안 붙는다 — 존재로 가른다.
        assert '방금 수집' in _tile_of(html, "/live")
    finally:
        console._agents_cache.clear()
        console._agents_cache.update(saved)


def test_today_share_tile_is_not_named_todo():
    """신호 띠의 오늘 화면 네 절 칸은 「오늘 몫」이다(이슈 #2153) — 「할 일」은 사람 몫 일곱 갈래를 모은 `/todos` 의
    이름이라, 같은 이름이 다른 것을 세면 사람이 둘을 같은 수로 읽는다. 칸은 여전히 이슈 목록으로 가고 triage 수를 센다."""
    conn = tracker.connect()
    try:
        tracker.create(conn, "오늘 잡은 일", today_on=tracker.today_str(), size="M")
        tracker.create(conn, "긴급 일", kind="urgent", size="M")
        tracker.set_src("web", "test_today #2153")   # owner 게이트 — 사람이 정한 클로드 담당으로 심는다
        tracker.create(conn, "클로드 몫", today_on=tracker.today_str(), owner="claude", size="M")   # 위임 큐 몫이라 안 센다
    finally:
        tracker.clear_src()
        conn.close()
    html = today_mod.dash_tiles(snap=_snap())
    cell = _tile_of(html, "/issues")
    assert "오늘 몫" in cell and '<div class="v bad">2</div>' in cell and "긴급 1건" in cell
    j = html.find('class="tiles sig"')
    strip = html[j:]
    assert "할 일</div>" not in strip and 'href="/todos"' not in strip


def test_today_share_tile_plain_and_empty_and_calendar_word():
    """긴급이 없을 때 「오늘 몫」 칸의 작은 글은 「오늘 볼 이슈」, 0이면 「오늘 볼 이슈 없다」다. 바로 옆 일정 칸은
    「오늘 몫」이라 하지 않는다 — 칸 이름과 같은 말이 일정 수를 가리키면 둘을 같은 것으로 읽는다(이슈 #2153)."""
    empty = _tile_of(today_mod.dash_tiles(snap=_snap(), agents={}, cal=([], 5)), "/issues")
    assert "오늘 몫" in empty and "오늘 볼 이슈 없다" in empty
    conn = tracker.connect()
    try:
        tracker.create(conn, "오늘 잡은 일", today_on=tracker.today_str(), size="M")
    finally:
        conn.close()
    today = tracker.today_str()
    html = today_mod.dash_tiles(snap=_snap(), agents={},
                                cal=([{"when": f"{today} 10:00", "title": "회의"}], 5))
    plain = _tile_of(html, "/issues")
    assert '<div class="v">1</div>' in plain and '<div class="s">오늘 볼 이슈</div>' in plain
    cal = _tile_of(html, "/calendar")
    assert "오늘 일정" in cal and "오늘 몫" not in cal
