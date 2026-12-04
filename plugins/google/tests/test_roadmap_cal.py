"""로드맵의 외부 일정 겹침(이슈 #37) — google 플러그인 `roadmap_cal` 몫(판 G #1022).

`tests/test_gantt_drag.py` 의 외부 일정 건을 옮겼다. 핵심 로드맵은 조각 자리 `roadmap.calendar` 로 카드
자리를 받고, 카드 본문은 플러그인 GET `/fragment/roadmap-cal` 이 낸다(옛 `console.fragment_response`
의 `roadmap-cal` 갈래). 단언은 옛 파일처럼 **마크업으로 짚는다**."""
import datetime
import json
import os

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import assist  # noqa: E402
import cache  # noqa: E402
import roadmap  # noqa: E402
import roadmap_cal  # noqa: E402
import tracker  # noqa: E402


def _frag(q, fresh):
    """플러그인 GET `/fragment/roadmap-cal` 의 페이지 함수 — (code, body). fresh 는 쿼리 `fresh=1` 로 탄다."""
    q = dict(q)
    if fresh:
        q["fresh"] = ["1"]
    code, body, _ctype = ghelpers.page_fn("GET", "/fragment/roadmap-cal")("/fragment/roadmap-cal", q)
    return code, body


class TestFreshPropagation:
    """'새로고침' 링크는 **fragment 경로까지** fresh 를 실어야 캐시를 건너뛴다
    (독립 리뷰 I1: 링크 모양만 맞고 아무 일도 안 하던 자리)."""

    def test_frag_slot_carries_fresh(self):
        html = roadmap.render_page("4", "", fresh=True)
        assert 'data-frag="/fragment/roadmap-cal?off=4&amp;fresh=1"' in html

    def test_frag_slot_plain_without_fresh(self):
        html = roadmap.render_page("4", "")
        assert 'data-frag="/fragment/roadmap-cal?off=4"' in html
        assert "fresh=1" not in html

    def test_route_passes_fresh_through(self, monkeypatch):
        got = {}
        monkeypatch.setattr(roadmap, "render_page",
                            lambda o="", t="", fresh=False: got.setdefault(
                                "fresh", fresh) or "x")
        monkeypatch.setattr(roadmap_cal, "fetch_cal", lambda s, e: [])
        # fragment 쪽 계약: fresh 를 그대로 cache.cached 로 넘긴다
        seen = {}
        monkeypatch.setattr(cache, "cached",
                            lambda n, f, fr=False: seen.setdefault("fresh", fr)
                            or ([], None, None, False))
        _frag({"off": ["0"]}, True)
        assert seen["fresh"] is True


class TestCalendarInvalidation:
    """일정 원본을 바꾼 쪽이 **창별 캐시까지** 비워야 한다(독립 리뷰 I2) —
    안 비우면 방금 지운 일정이 로드맵에 TTL 동안 ■ 로 남는다."""

    def test_invalidate_calendars_clears_window_keys(self):
        s0, _ = roadmap.window("0")
        s4, _ = roadmap.window("4")
        cache.save(roadmap_cal.cal_frag_key(s0), [{"when": "x"}])
        cache.save(roadmap_cal.cal_frag_key(s4), [{"when": "y"}])
        cache.save(assist.CAL3_FRAG, [{"when": "z"}])
        assist.invalidate_calendars()
        assert cache.load(roadmap_cal.cal_frag_key(s0), ttl=float("inf")) is None
        assert cache.load(roadmap_cal.cal_frag_key(s4), ttl=float("inf")) is None
        assert cache.load(assist.CAL3_FRAG, ttl=float("inf")) is None

    def test_prefix_leaves_other_keys_alone(self):
        cache.save("mail-recent", [{"a": 1}])
        cache.invalidate_prefix(roadmap_cal.cal_frag_key(roadmap.window("0")[0])[:12])
        assert cache.load("mail-recent") is not None

    def test_event_handlers_call_the_single_gateway(self):
        """생성·삭제 두 자리가 직접 invalidate 를 부르면 키가 늘 때 또 샌다."""
        src = open(assist.__file__, encoding="utf-8").read()
        assert src.count("invalidate_calendars()") >= 3   # 정의 1 + 호출 2
        assert "cache.invalidate(CAL3_FRAG)" in src
        # 그 호출은 창구 함수 **안**에만 남아야 한다
        assert src.count("cache.invalidate(CAL3_FRAG)") == 1


# ── ② 외부 일정(gcal) 겹침 ────────────────────────────────────────────────

class TestCalWindowKey:
    def test_key_carries_the_window(self):
        s0, _ = roadmap.window("0")
        s4, _ = roadmap.window("4")
        assert roadmap_cal.cal_frag_key(s0) != roadmap_cal.cal_frag_key(s4)
        assert s0.isoformat() in roadmap_cal.cal_frag_key(s0)

    def test_other_window_refetches(self, monkeypatch):
        """키에서 창을 빼면 ◀▶ 로 옮긴 창에 이전 창 일정이 그대로 나온다."""
        calls = []
        monkeypatch.setattr(roadmap_cal, "fetch_cal",
                            lambda s, e: (calls.append(s), [])[1])
        roadmap_cal.render_cal_fragment("0")
        roadmap_cal.render_cal_fragment("4")
        assert len(calls) == 2 and calls[0] != calls[1]
        # 같은 창 재방문은 캐시 히트
        roadmap_cal.render_cal_fragment("0")
        assert len(calls) == 2


class TestFetchCalArgv:
    def _argv(self, monkeypatch, off):
        got = {}

        def fake(argv):
            got["argv"] = argv
            return ""
        monkeypatch.setattr(assist, "_run", fake)
        start, end = roadmap.window(off)
        roadmap_cal.fetch_cal(start, end)
        return got["argv"], start, end

    def test_limit_is_generous_and_passed_through(self, monkeypatch):
        """8주 창이 상한에 걸리면 건수가 조용히 거짓이 된다 — 넉넉해야 한다."""
        assert roadmap_cal.CAL_LIMIT >= 100
        argv, _s, _e = self._argv(monkeypatch, "0")
        assert argv[argv.index("--limit") + 1] == str(roadmap_cal.CAL_LIMIT)

    def test_absolute_from_to_not_days(self, monkeypatch):
        argv, start, end = self._argv(monkeypatch, "0")
        assert "--days" not in argv
        assert argv[argv.index("--from") + 1] == start.isoformat()
        # --to 는 포함 경계, end 는 미포함 경계 — 하루 뺀다
        assert argv[argv.index("--to") + 1] == (
            end - datetime.timedelta(days=1)).isoformat()

    def test_past_window_queries_past_dates(self, monkeypatch):
        """`--days` 만 있는 줄 알고 접지 마라 — 음수 오프셋도 조회된다."""
        argv, start, _end = self._argv(monkeypatch, "-8")
        assert argv[argv.index("--from") + 1] == start.isoformat()
        assert start < datetime.date.today()


class TestGroupByDate:
    def test_reads_timed_and_allday(self):
        start, end = roadmap.window("0")
        today = tracker.today_str()
        rows = assist.parse_calendar(
            f"  [{today} 10:00 ~ 11:00] 회의\n"
            f"  [{today} (종일)] 휴가\n")
        day = roadmap.day_index(today, start, end)
        assert roadmap_cal.group_by_date(rows, start, end) == {day: ["회의", "휴가"]}

    def test_drops_out_of_window_and_garbage(self):
        start, end = roadmap.window("0")
        rows = [{"when": "1999-01-01 10:00 ~ 11:00", "title": "옛날"},
                {"when": "쓰레기", "title": "x"},
                {"when": "", "title": "y"},
                {}]
        assert roadmap_cal.group_by_date(rows, start, end) == {}


class TestCalFragment:
    def _render(self, monkeypatch, whens):
        monkeypatch.setattr(
            roadmap_cal, "fetch_cal",
            lambda s, e: [{"when": w, "title": t} for w, t in whens])
        return roadmap_cal.render_cal_fragment("0")

    def test_marker_markup_and_count(self, monkeypatch):
        today = tracker.today_str()
        html = self._render(monkeypatch, [
            (f"{today} 10:00 ~ 11:00", "회의"),
            (f"{today} (종일)", "휴가")])
        # 마커는 마크업으로 짚는다 — 제목 문자열은 title 속성에도 있다
        assert '<b class="cal"' in html
        assert '<span class="caln"' in html and ">2</span>" in html
        # 건수 알약은 **일정 수**(날짜 수 1 이 아니다)
        assert '<span class="pill idle">2</span>' in html
        assert "회의 / 휴가" in html

    def test_track_is_inside_lane_scope(self, monkeypatch):
        """트랙 CSS 는 전부 `.lane .track` 꼴의 하위 선택자다 — 이 클래스가
        없으면 position 이 안 걸려 마커가 왼쪽에 줄줄이 붙는다(라운드 1 실측:
        시간축이 무너진 채 카드는 멀쩡해 보였다)."""
        today = tracker.today_str()
        html = self._render(monkeypatch, [(f"{today} 10:00 ~ 11:00", "회의")])
        assert '<div class="lane"><div class="trackwrap">' in html

    def test_single_event_has_no_count_badge(self, monkeypatch):
        today = tracker.today_str()
        html = self._render(monkeypatch, [(f"{today} 10:00 ~ 11:00", "회의")])
        assert '<b class="cal"' in html and '<span class="caln"' not in html

    def test_first_element_is_the_card(self, monkeypatch):
        """ui.FRAG_JS 는 응답의 `firstElementChild` **하나만** 꽂는다 — 앞에
        <style> 을 붙이면 그게 카드 자리를 차지하고 카드가 사라진다(라이브
        실측). 다른 fragment 들과 같은 계약이다."""
        today = tracker.today_str()
        html = self._render(monkeypatch, [(f"{today} 10:00 ~ 11:00", "회의")])
        assert html.lstrip().startswith('<div class="card"')
        assert "<style>" not in html

    def test_empty_window_says_so(self, monkeypatch):
        html = self._render(monkeypatch, [])
        assert "이 기간엔 외부 일정이 없다" in html
        assert '<b class="cal"' not in html

    def test_cal_markers_are_not_draggable(self, monkeypatch):
        """남의 캘린더다 — 끌어서 고칠 수 있는 것처럼 보이면 안 된다."""
        today = tracker.today_str()
        html = self._render(monkeypatch, [(f"{today} 10:00 ~ 11:00", "회의")])
        # 속성 형태로 짚는다 — `_CSS` 선택자에도 `data-drag` 글자는 들어 있다
        assert 'data-drag="1"' not in html

    def test_refresh_link_keeps_the_window(self, monkeypatch):
        monkeypatch.setattr(roadmap_cal, "fetch_cal", lambda s, e: [])
        html = roadmap_cal.render_cal_fragment("4")
        assert "/roadmap?off=4&amp;fresh=1" in html
        assert "off=4?fresh=1" not in html

    def test_page_puts_the_frag_slot_under_the_nav(self):
        html = roadmap.render_page("4")
        assert 'data-frag="/fragment/roadmap-cal?off=4"' in html
        # 골격은 즉시 — 레인 렌더가 외부 I/O 를 기다리지 않는다
        assert html.index("rmnav") < html.index("roadmap-cal")

    def test_plugin_route_wired(self, monkeypatch):
        monkeypatch.setattr(roadmap_cal, "fetch_cal", lambda s, e: [])
        code, body = _frag({"off": ["4"]},
                                               False)
        assert code == 200 and "외부 일정" in body and "<html" not in body

    def test_fetch_failure_folds_to_alert_fragment(self, monkeypatch):
        monkeypatch.setattr(roadmap_cal, "fetch_cal", lambda s, e: (
            _ for _ in ()).throw(RuntimeError("gcal 죽음")))
        code, body = _frag({}, False)
        assert code == 200 and "gcal 죽음" in body and "<html" not in body

    def test_escapes_attacker_written_titles(self, monkeypatch):
        """**gcal 제목은 남이 보낸 회의 초대에서 온다** — 이 판이 새로 만든
        유일한 주입면이다(독립 리뷰 I3: 이 단언이 없어 `ui.esc` 를 지우는
        변이가 생존했다). title 속성이라 따옴표까지 막혀야 한다."""
        today = tracker.today_str()
        html = self._render(monkeypatch, [
            (f"{today} 10:00 ~ 11:00", '<img src=x onerror=alert(1)> "q" \'s\'')])
        # `onerror=alert(1)` 글자 자체는 남는다(이스케이프는 지우는 게 아니다)
        # — 위험한 건 `<` 와 `"` 다. 태그가 안 열리고 속성이 안 끊기면 안전하다.
        assert "<img" not in html
        assert "&lt;img src=x onerror=alert(1)&gt;" in html
        # title="..." 안이라 겹따옴표가 살아 있으면 속성이 거기서 끊긴다
        assert '"q"' not in html and "&quot;q&quot;" in html
        assert "&#x27;s&#x27;" in html

    def test_truncation_is_confessed(self, monkeypatch):
        """상한에 닿으면 실토한다 — 안 하면 건수 알약이 조용히 거짓이 된다."""
        today = tracker.today_str()
        monkeypatch.setattr(roadmap_cal, "CAL_LIMIT", 2)
        html = self._render(monkeypatch, [
            (f"{today} 10:00 ~ 11:00", "a"), (f"{today} 11:00 ~ 12:00", "b")])
        assert "상한 2건에서 잘렸다" in html

    def test_no_truncation_notice_below_limit(self, monkeypatch):
        today = tracker.today_str()
        html = self._render(monkeypatch, [(f"{today} 10:00 ~ 11:00", "a")])
        assert "잘렸다" not in html

    def test_stale_cache_is_labeled_not_silent(self, monkeypatch):
        """SWR — 만료값을 즉시 내되 '갱신 중'을 실토한다(cache.cached 계약)."""
        start, _ = roadmap.window("0")
        # ts 를 옛날로 박아 만료 상태를 만든다 — `cache.load` 의 ttl 기본값은
        # import 시점에 묶여 `cache.TTL_SEC` 를 monkeypatch 해도 안 바뀐다.
        os.makedirs(cache.CACHE_DIR, exist_ok=True)
        with open(cache._path(roadmap_cal.cal_frag_key(start)), "w",
                  encoding="utf-8") as f:
            json.dump({"ts": 0, "rows": []}, f)
        monkeypatch.setattr(roadmap_cal, "fetch_cal", lambda s, e: [])
        html = roadmap_cal.render_cal_fragment("0")
        assert "data-refetch=" in html and "갱신 중" in html
