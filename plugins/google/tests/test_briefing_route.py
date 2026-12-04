"""/briefing 라우트(이슈 #559 Task 3) — 경로 검증·바이트 그대로 서빙·목록·
경로 훑기 방어.

리포트 파일 경로는 **입력에서 만들지 않는다**. 날짜 형식은 nightly 와 같은
논거로 URL 정규식 안에 박아 두고(느슨하게 풀면 그 즉시 `..` 가 날짜 자리를
차지한다), 달력 실존은 `briefing_paths.valid_day` 가 `fromisoformat` 로 더
확인한다. 슬롯은 화이트리스트로만 비교한다 — `\\w+` 였다면 `etc` 도 통과한다.

날짜 픽스처는 전부 **오늘에서 역산한 상대값**이다(절대 날짜 금지 — 달력이
그 날에 닿으면 무관한 회귀가 난다). 형식 자체를 깨는 문자열(자릿수·구분자
결함)은 예외 — 영원히 무효라 달력이 닿을 일이 없다."""
import datetime
import os
import urllib.request

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다
import briefing_paths  # noqa: E402
import console  # noqa: E402,F401
import gscreens  # noqa: E402
import issue_report
import issue_report_view
from helpers import LiveConsole

_TODAY = datetime.date.today()
_DAY = (_TODAY - datetime.timedelta(days=3)).isoformat()
_BAD_CAL_DAY = f"{_TODAY.year}-02-30"          # 형식은 맞고 달력엔 없다


# ── ① briefing_paths.valid_day — 형식 + 달력 ────────────────────────────

def test_valid_day_format_and_calendar():
    assert briefing_paths.valid_day(_DAY) is True
    assert briefing_paths.valid_day(_BAD_CAL_DAY) is False   # 형식만 통과
    assert briefing_paths.valid_day("2026-13-01") is False
    assert briefing_paths.valid_day("2026-1-1") is False
    assert briefing_paths.valid_day("20260101") is False
    assert briefing_paths.valid_day("") is False
    assert briefing_paths.valid_day(None) is False


# ── ② gscreens.briefing_view_parts — 경로 파싱(파일을 열지 않는다) ───────

def test_briefing_view_parts_valid():
    assert gscreens.briefing_view_parts(f"/briefing/{_DAY}/open") == (_DAY, "open")
    assert gscreens.briefing_view_parts(f"/briefing/{_DAY}/close") == (_DAY, "close")


def test_briefing_view_parts_rejects_traversal_and_junk():
    for p in (
        "/briefing/../../etc/passwd",
        f"/briefing/{_DAY}/../x",
        f"/briefing/{_DAY}/..",
        f"/briefing/{_DAY}/",
        "/briefing/",
        "/briefing",
        f"/briefing/{_DAY}",
        f"/briefing/{_DAY}/x",
        f"/briefing/{_DAY}/etc",
        f"/briefing/{_DAY}/Close",     # 대소문자도 화이트리스트 밖
        f"/briefing/{_DAY}/OPEN",
        "/briefing/2026-8-6/open",     # 자릿수 결함 — 영원히 무효
        "/briefing/20260826/open",     # 구분자 없음 — 영원히 무효
        f"/briefing/{_DAY}.html/open",
        "/briefing/%2e%2e/open",
        f"/briefing/{_DAY}/%2e%2e",
        f"/briefing/{_BAD_CAL_DAY}/open",
        "", None,
    ):
        assert gscreens.briefing_view_parts(p) == (None, None), repr(p)


# ── ③ 라우트 — 진짜 소켓으로(LiveConsole, do_GET 분기를 지나며 잰다) ────

def test_route_404_when_missing():
    with LiveConsole() as c:
        st, _ = c.get(f"/briefing/{_DAY}/open")
    assert st == 404


def test_route_rejects_bad_slot_and_format():
    with LiveConsole() as c:
        for path in (f"/briefing/{_DAY}/Close",
                    f"/briefing/{_DAY}/etc",
                    f"/briefing/{_DAY}/..",
                    "/briefing/not-a-day/open",
                    f"/briefing/{_DAY}",
                    "/briefing/"):
            st, _ = c.get(path)
            assert st == 404, path


def test_route_rejects_calendar_invalid_date():
    with LiveConsole() as c:
        st, _ = c.get(f"/briefing/{_BAD_CAL_DAY}/open")
    assert st == 404


def test_route_serves_bytes_exactly_with_report_headers():
    """저장본 바이트를 다시 렌더하지 않는다(열람 때 viewport·복귀 줄만 얹는다,
    #760) + 헤더는 기존 리포트 보기와 **같은** 상수(REPORT_VIEW_HEADERS/REPORT_CSP)
    — 새 헤더 정책을 만들지 않는다는 전역 제약을 값으로 잰다."""
    p = briefing_paths.slot_dir(_DAY, "open")
    os.makedirs(p)
    payload = "<h1>marker-report</h1>\n체크 ✅ 원문 그대로".encode("utf-8")
    with open(briefing_paths.report_path(_DAY, "open"), "wb") as f:
        f.write(payload)
    with LiveConsole() as c:
        r = urllib.request.urlopen(c.base + f"/briefing/{_DAY}/open", timeout=10)
        try:
            assert r.status == 200
            body = r.read()
            hdrs = dict(r.headers)
        finally:
            r.close()
    # 다시 렌더하지 않는다 — 저장본 바이트는 통째로 남고, 열람 때 viewport·복귀 줄만
    # 얹는다(#760 G6-1·G6-2 — 이슈 리포트 바와 같은 주입). 디스크의 파일은 그대로다.
    assert body.endswith(payload)
    assert body == issue_report_view.with_stored_view(payload, gscreens.STORED_BACK["briefing"])
    assert hdrs.get("Content-Security-Policy") == issue_report.REPORT_CSP
    assert hdrs.get("X-Content-Type-Options") == "nosniff"


# ── ④ /briefing 목록 ─────────────────────────────────────────────────────

def test_list_empty_says_none_yet():
    """BRIEFING_DIR 이 아직 없어도(발행이 한 번도 안 돈 상태) 죽지 않는다."""
    with LiveConsole() as c:
        st, body = c.get("/briefing")
    assert st == 200
    assert "아직 없다" in body


def test_list_shows_newest_first_and_ignores_non_date_dirs():
    d0 = _TODAY.isoformat()
    d1 = (_TODAY - datetime.timedelta(days=1)).isoformat()
    d2 = (_TODAY - datetime.timedelta(days=2)).isoformat()
    for d in (d2, d0, d1):        # 일부러 순서를 흩어 만든다
        p = briefing_paths.slot_dir(d, "close")
        os.makedirs(p)
        with open(os.path.join(p, "report.html"), "w") as f:
            f.write("x")
    junk = os.path.join(briefing_paths.BRIEFING_DIR, "not-a-date")
    os.makedirs(junk)
    with open(os.path.join(junk, "report.html"), "w") as f:
        f.write("이름이 날짜가 아니라 안 잡혀야 한다")
    with LiveConsole() as c:
        st, body = c.get("/briefing")
    assert st == 200
    assert body.index(d0) < body.index(d1) < body.index(d2)
    assert "not-a-date" not in body


def test_list_caps_at_recent_window():
    """최근 14일치만 — 그보다 오래된 것은 목록 상한 밖이다."""
    days = [(_TODAY - datetime.timedelta(days=i)).isoformat() for i in range(16)]
    for d in days:
        p = briefing_paths.slot_dir(d, "open")
        os.makedirs(p)
        with open(os.path.join(p, "report.html"), "w") as f:
            f.write("x")
    with LiveConsole() as c:
        st, body = c.get("/briefing")
    assert st == 200
    for d in days[:14]:
        assert d in body, d
    for d in days[14:]:
        assert d not in body, d


# ── ⑤ 경로 훑기 방어 ─────────────────────────────────────────────────────

def test_traversal_defense_blocks_escape_via_dotdot_slot():
    """날짜는 유효하고 슬롯만 화이트리스트 밖(`..`)인 요청 — 슬롯
    화이트리스트가 실제로 막는지를 잰다.

    미끼는 BRIEFING_DIR 바로 밑(어떤 날짜 디렉터리에도 안 속하는 자리 —
    슬롯 화이트리스트가 없으면 `day/..` 하나로 닿는다) 하나뿐이다.
    `BRIEFING_DIR` 자체 바깥(형제 디렉터리)으로는 이 mutation으로 절대
    못 나간다 — day 자리가 URL 정규식(`\\d{4}-\\d{2}-\\d{2}`)으로 이미
    구조적으로 잠겨 있어서다(그 경계는 슬롯과 무관하게
    `test_briefing_view_parts_rejects_traversal_and_junk` 가 `..`·
    `../../etc/passwd` 로 따로 잰다). 그 미끼를 여기 같이 두면 "화이트
    리스트가 막았다"는 착각을 준다 — 실제로 화이트리스트가 막는 것만
    남긴다."""
    os.makedirs(briefing_paths.BRIEFING_DIR, exist_ok=True)
    with open(os.path.join(briefing_paths.BRIEFING_DIR, "report.html"),
              "w") as f:
        f.write("DECOY-INSIDE-ROOT")
    # `..` 가 실제로 걸을 수 있는 자리라야 한다 — day 디렉터리 자체가
    # 없으면 커널이 `_DAY` 컴포넌트에서 먼저 ENOENT 로 막혀, 화이트리스트가
    # 없어도 "우연히" 404 가 나서 이 그물이 무는지 못 잰다(실측: 이 디렉터리
    # 없이 슬롯 화이트리스트를 지워도 이 assert 는 계속 초록이었다).
    os.makedirs(os.path.join(briefing_paths.BRIEFING_DIR, _DAY))
    with LiveConsole() as c:
        st, body = c.get(f"/briefing/{_DAY}/..")
    assert st == 404
    assert "DECOY-INSIDE-ROOT" not in body
