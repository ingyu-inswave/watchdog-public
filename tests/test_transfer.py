"""전송 바이트 줄이기(이슈 #356) — 응답 gzip + 셸 자산 외부화의 그물.

두 가지를 잰다.
 ① **압축**: 클라이언트가 원할 때만, 줄일 값어치가 있는 형식·크기에만 걸린다.
 ② **외부화**: 셸 CSS·JS 가 내용주소 URL 로 나가고, 그 URL 이 실제로 열리며,
    재방문이 304 로 끝난다.

실측(2026-09-12 · 이 그물을 세운 판): 화면 한 장이 `/db` 190,234B ·
`/issues` 493,666B 였고 그중 183,6xx 가 **모든 화면이 똑같이 지고 가던 셸**이다.
gzip 만으로 -65.8%, 셸을 빼고 나면 `/db` 페이지는 2,095B 로 떨어진다."""
import gzip
import http.client
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import console  # noqa: E402
import ui  # noqa: E402
import view  # noqa: E402
from helpers import LiveConsole  # noqa: E402


def _raw(c, path, headers=None):
    """LiveConsole 에 **날 것의 헤더로** 묻는다 — urllib 은 Accept-Encoding 을
    제 마음대로 붙여 압축 협상을 못 재게 만든다."""
    port = c.srv.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request("GET", path, headers=headers or {})
    r = conn.getresponse()
    body = r.read()
    out = (r.status, dict(r.getheaders()), body)
    conn.close()
    return out


# ── ① 압축 협상 ─────────────────────────────────────────────────────────

def test_accepts_gzip_reads_q_values_not_just_the_word():
    """`gzip;q=0` 은 '보내지 마라'다 — 글자만 찾으면 거절을 수락으로 읽는다."""
    assert console.accepts_gzip("gzip")
    assert console.accepts_gzip("deflate, gzip;q=1.0")
    assert console.accepts_gzip("*")                     # 명시 항목 없으면 대타
    assert not console.accepts_gzip("gzip;q=0")
    assert not console.accepts_gzip("*;q=0")
    assert not console.accepts_gzip("identity")
    assert not console.accepts_gzip("br")
    assert not console.accepts_gzip("")
    assert not console.accepts_gzip(None)


def test_gzip_type_is_an_allowlist_and_streams_are_denied():
    assert console.gzip_type("text/html; charset=utf-8")
    assert console.gzip_type("application/json; charset=utf-8")
    assert console.gzip_type("text/css")
    # 이미 압축된 것을 다시 밀면 CPU 만 쓰고 되레 커진다.
    for t in ("font/woff2", "image/png", "audio/wav",
              "application/octet-stream", "application/zip"):
        assert not console.gzip_type(t), t
    # 스트림은 길이를 미리 못 정한다 — 압축기가 ping 을 물고 있으면 keepalive 가
    # 죽는다. `text/` 통짜 규칙이 이 갈래를 삼키지 않는지 고정한다.
    assert not console.gzip_type("text/event-stream")
    assert not console.gzip_type("text/event-stream; charset=utf-8")
    assert not console.gzip_type(None) and not console.gzip_type("")


def test_should_gzip_needs_all_three_conditions():
    """형식·크기·클라이언트 의사 셋 중 **하나만 되돌려도** 빨개져야 한다."""
    big, small = console.GZIP_MIN_BYTES, console.GZIP_MIN_BYTES - 1
    assert console.should_gzip("text/html", big, "gzip")
    assert not console.should_gzip("text/html", small, "gzip")   # 크기
    assert not console.should_gzip("font/woff2", big, "gzip")    # 형식
    assert not console.should_gzip("text/html", big, "identity")  # 의사


def test_html_goes_out_gzipped_and_round_trips():
    with LiveConsole() as c:
        s, h, b = _raw(c, "/settings", {"Accept-Encoding": "gzip"})
        assert s == 200 and h.get("Content-Encoding") == "gzip"
        html = gzip.decompress(b).decode()
        assert html.startswith("<!doctype html>")
        # 길이 헤더는 **나간 바이트**를 말해야 한다 — 원본 길이를 남기면
        # 클라이언트가 본문을 잘라 읽고 화면이 반쯤 온다.
        assert int(h["Content-Length"]) == len(b)
        s2, h2, b2 = _raw(c, "/settings")
        assert h2.get("Content-Encoding") is None
        assert len(b) < len(b2)                 # 압축이 실제로 줄였다
        assert b2.decode() == html              # 같은 화면


def test_vary_is_declared_even_when_the_client_refuses():
    """압축 여부와 무관하게 붙어야 한다 — 안 붙이면 중간 캐시가 gzip 응답을
    identity 만 받는 클라이언트에게 그대로 먹인다."""
    with LiveConsole() as c:
        for ae in ("gzip", "identity", ""):
            _s, h, _b = _raw(c, "/settings", {"Accept-Encoding": ae} if ae else {})
            assert h.get("Vary") == "Accept-Encoding", ae


def _vary_lines(c, path, headers):
    """`Vary` 줄을 **줄 단위로** — `dict(getheaders())` 는 두 줄을 하나로 덮어 중복을 못 본다."""
    port = c.srv.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request("GET", path, headers=headers)
    r = conn.getresponse()
    r.read()
    out = [v for k, v in r.getheaders() if k.lower() == "vary"]
    conn.close()
    return out


def test_html_and_fragments_through_send_are_no_store():
    """쪽 이동이 아닌 요청(머리 없음·`fetch` 의 `cors`)으로 `_send` 를 타는 화면·조각은 캐시에서 옛 값으로 다시 서지
    않는다(이슈 #20004 설계 2.1). `Sec-Fetch-*` 를 안 보내는 브라우저도 이 갈래다 — `Vary` 로 막는 길이 그런 브라우저에선
    안 열리므로 `no-store` 를 그대로 받는다(#20060 판 2). 자산은 그대로 immutable 이다
    (`test_assets_are_immutable_and_revalidate_to_304`)."""
    import next_view
    with LiveConsole() as c:
        for path in ("/settings", "/issues", next_view.PATH):
            for hdrs in ({}, {"Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"}):
                s, h, _b = _raw(c, path, dict(hdrs))
                assert s == 200, (path, hdrs)
                assert h.get("Cache-Control") == "no-store", (path, hdrs)
                assert _vary_lines(c, path, dict(hdrs)) == ["Accept-Encoding"], (path, hdrs)


def test_navigations_get_no_cache_and_one_vary_line():
    """쪽 이동(`Sec-Fetch-Mode: navigate`)은 문서든 패널 iframe 이든 `private, no-cache` + 세 낱말 `Vary` 한 줄
    (이슈 #20060 판 2) — 화면 자신의 `no-store` 가 뒤로가기 캐시를 막고 있었다. 패널 틀 하나라도 `no-store` 면
    문서 전체가 뒤로가기 캐시에서 빠지므로 iframe 도 같은 머리다. `Vary` 가 두 줄이면 중계·중간 캐시가 어느 줄을
    볼지 갈리므로 줄은 하나다. 값은 중계(`relayproto.response_headers`)가 글자 그대로 견주는 상수다."""
    import next_view
    import relayproto
    assert relayproto.NAV_CACHE == "private, no-cache"
    assert relayproto.NAV_VARY == "Accept-Encoding, Sec-Fetch-Mode, Sec-Fetch-Dest"
    with LiveConsole() as c:
        for path in ("/settings", "/issues", next_view.PATH):
            for dest in ("document", "iframe"):
                for ae in ("gzip", ""):
                    hdrs = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": dest}
                    if ae:
                        hdrs["Accept-Encoding"] = ae
                    s, h, _b = _raw(c, path, dict(hdrs))
                    assert s == 200, (path, hdrs)
                    assert h.get("Cache-Control") == relayproto.NAV_CACHE, (path, hdrs)
                    assert _vary_lines(c, path, dict(hdrs)) == [relayproto.NAV_VARY], (path, hdrs)


def test_post_form_results_stay_no_store_even_on_navigate():
    """순수 HTML 폼 제출도 `Sec-Fetch-Mode: navigate` 지만 결과 화면은 `no-store` 다(이슈 #20060 판 2 머지 전 리뷰).
    저장되면 뒤로 왔을 때 fresh.js 의 다시 받기가 「양식 다시 제출」로 번져 `/confirm` → `POST /op` 같은 hard 동작을
    다시 묻는다. 토큰 없는 `POST /op` 는 아무것도 실행하지 않고 `_send` 로 거절 화면을 낸다."""
    with LiveConsole() as c:
        port = c.srv.server_address[1]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        conn.request("POST", "/op", body="name=x&confirm=1",
                     headers={"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document",
                              "Content-Type": "application/x-www-form-urlencoded"})
        r = conn.getresponse()
        r.read()
        cc = r.getheader("Cache-Control")
        vary = [v for k, v in r.getheaders() if k.lower() == "vary"]
        status, ctype = r.status, r.getheader("Content-Type") or ""
        conn.close()
    assert ctype.startswith("text/html"), (status, ctype)
    assert cc == "no-store", (status, cc)
    assert vary == ["Accept-Encoding"], vary


# ── ② 셸 자산 외부화 ────────────────────────────────────────────────────

_REF = re.compile(r'(?:href|src)="(/assets/[^"]+)"')


def _refs(html):
    return sorted(set(_REF.findall(html)))


def test_page_no_longer_inlines_the_shell():
    """셸이 인라인으로 돌아오면 화면마다 184KB 를 다시 지고 간다."""
    html = ui.page("t", "<p>x</p>")
    assert "<style>" not in html
    # 셸 스크립트는 전부 외부다 — 그리기 전에 서야 하는 보기 설정 머리 인라인(이슈 #20317) 한 줄만 예외다
    assert "<script>" not in html.replace(view.boot_script(), "")
    assert ui.SHELL_CSS_URL in html and ui.SHELL_JS_URL in html
    # 본문은 셸이 빠진 만큼 작아야 한다(184KB → 6KB 대).
    assert len(html.encode()) < 20_000


def test_every_asset_reference_actually_resolves():
    """참조는 있는데 자산이 없으면 화면이 **스타일 없이** 뜬다 — 200 만 보는
    그물은 그걸 못 본다. 셸이 가리키는 이름을 전수로 열어 본다."""
    with LiveConsole() as c:
        for path in ("/settings", "/issues", "/keys"):     # `/` 는 첫 화면으로 302 한다(#20145 판 2)
            _s, _h, body = _raw(c, path)
            urls = _refs(body.decode("utf-8", "replace"))
            assert urls, path
            for u in urls:
                s, h, b = _raw(c, u, {"Accept-Encoding": "gzip"})
                assert s == 200, (path, u)
                assert len(b) > 0 and h.get("ETag"), (path, u)


def test_asset_name_carries_the_content_hash_not_a_hand_bumped_constant():
    """손으로 올리는 버전 상수는 **잊을 수 있는 게이트**라 낡은 셸이 1년짜리
    캐시에 갇힌다. 이름이 본문에서 나오는지 직접 확인한다."""
    import hashlib
    name = ui.SHELL_CSS_URL[len("/assets/"):]
    assert name.split(".")[1] == hashlib.sha256(ui.SHELL_CSS.encode()).hexdigest()[:12]
    got = ui.shell_asset(name)
    assert got is not None and got[0] == ui.SHELL_CSS.encode()


def test_shell_bundle_holds_every_script_the_page_used_to_inline():
    """묶음에서 조각이 빠져도 URL 은 그대로라 화면은 200 이다 — 무엇이 들었는지
    를 재야 그 갈래가 빨개진다."""
    js = ui.shell_asset(ui.SHELL_JS_URL[len("/assets/"):])[0].decode()
    for part in ui.SHELL_JS_PARTS:
        assert part in js
    # 조각이 조용히 빠지면 빨개진다(14번째 NAVFOLD_JS #717 · 판 G 가 CALDRAG_JS 를 google 플러그인으로 내 13
    # · 화면 마킹 MARK_JS #1120 으로 14 · 검색 창 SEARCH_JS·SEARCHWIN_JS #1409 로 16 · 늘 실리는 키 바탕 KBDBASE_JS #2345 로 17
    # · 끔에서도 사는 Ctrl+K PALETTE_JS 가 키 자산에서 옮겨 와 18 — #2345 판단 28
    # · 로드맵 끌기 TRACKDRAG_JS 가 로드맵과 함께 걷혀 17 — #2348 판 3 · 신선도 FRESH_JS #20004 로 18
    # · 화면 안 찾기 INFIND_JS #20007 판 2 로 19 · 알림 판 NOTEOVER_JS 와 「보던 화면으로」 NOTEBACK_JS #20043 으로 21
    # · 조수 누름 규칙 SECRETARY_JS #20111 판 3 으로 22 · 단계 뒤로 단추 STAGEBACK_JS #20200 판 1 로 23
    # · 조수 창 SECWIN_JS #20243 판 2 로 24 · 보기 값 저장소 VIEW_JS #20317 작업 3 으로 25
    # · 담당자 쪽 팀원 마킹 MARK_KEEPER_PART #20442 로 26 · 서랍·빠른 액션의 키 LAYERKEYS_JS 를 fab.js 에서 떼어 #20445 판 2 로 27
        # · 새 이슈 창 속 자산 주소 NEWISSUE_URL_PART #20485 판 2 로 28
        # · 폰 끝 단추의 조수·대화 바꾸기 PHONESLOT_JS #20544 로 29 · 폰 하단 줄의 고르개 NAVPICK_JS 와 칸으로 보기 바꾸기 NAVVIEWS_JS #20564 로 31
        # · 앱 다리 APPBRIDGE_JS #20594 로 32 · 쓰는 마크의 저장 MARK_STORE_JS #20568 로 33
        # · 하단 「검색」 칸의 두 단계 누름 FINDPRESS_JS #20619 로 34 · 뜬 것의 기록 칸 BACKLAYER_JS #20682 로 35
        # · 폰 ＋ 단추의 타워 부하 FABLOAD_JS #20679 로 36 · 쓰던 글을 남기는 KEEP_JS #20683 으로 37
        # · 폰 부하 띠 LOADSTRIP_JS #20769 로 38
        # · 비밀값으로 보여 막힌 알림 SECRETGATE_JS #20765 로 39
        # · 결정 카드의 볼 것을 제자리에서 펼치는 SEESEC_JS #20839 로 40 · 글 쓰는 중 신호 TYPING_JS #20877 로 41
        # · 터미널과 원격 데스크톱을 여는 길 TERMOPEN_PART #20898 로 42)
    assert len(ui.SHELL_JS_PARTS) == 42


def test_assets_are_immutable_and_revalidate_to_304():
    with LiveConsole() as c:
        url = ui.SHELL_CSS_URL
        s, h, b = _raw(c, url, {"Accept-Encoding": "gzip"})
        assert s == 200 and h.get("Content-Encoding") == "gzip"
        cc = h["Cache-Control"]
        assert "immutable" in cc and "max-age=31536000" in cc
        etag = h["ETag"]
        s2, h2, b2 = _raw(c, url, {"Accept-Encoding": "gzip",
                                   "If-None-Match": etag})
        assert s2 == 304 and b2 == b""
        # weak 표기로 되돌아와도 같은 판정이어야 한다(중간 캐시가 바꿔 보낸다).
        s3, _h3, b3 = _raw(c, url, {"If-None-Match": "W/" + etag})
        assert s3 == 304 and b3 == b""
        # 다른 ETag 면 본문이 온다 — 304 가 무조건 나가면 화면이 안 고쳐진다.
        s4, _h4, b4 = _raw(c, url, {"If-None-Match": '"deadbeef0000"'})
        assert s4 == 200 and len(b4) > 0


def test_a_304_repeats_the_vary_the_200_declared():
    """**304 는 200 이 냈을 헤더를 그대로 흉내내야 한다.**

    `Vary` 를 200 에만 붙이면 중간 캐시가 저장된 응답을 Accept-Encoding 과
    무관한 것으로 재검증하고, identity 만 받는 클라이언트에게 gzip 항목을
    그대로 먹인다 — `test_vary_is_declared_even_when_the_client_refuses` 가
    막으려던 바로 그 사고가 재방문 경로로 되돌아온다.

    **두 코드의 값이 같은지**를 잰다(있다/없다가 아니라). 압축 대상이 아닌
    woff2 는 200 에도 `Vary` 가 없으므로 304 에도 없어야 한다 — 무조건 붙이는
    쪽으로 기울면 이 그물이 그 드리프트도 잡는다."""
    with LiveConsole() as c:
        for url in (ui.SHELL_CSS_URL, "/assets/msr.woff2"):
            _s, h200, _b = _raw(c, url, {"Accept-Encoding": "gzip"})
            s304, h304, b304 = _raw(c, url, {"Accept-Encoding": "gzip",
                                             "If-None-Match": h200["ETag"]})
            assert s304 == 304 and b304 == b"", url
            assert h304.get("Vary") == h200.get("Vary"), url
        # 셸 CSS 쪽은 실제로 붙어 있어야 한다 — 양쪽이 나란히 비어도 위
        # 대조는 통과하므로 한 번은 값을 못박는다.
        _s, h, _b = _raw(c, ui.SHELL_CSS_URL, {"Accept-Encoding": "gzip"})
        assert h["Vary"] == "Accept-Encoding"


def test_font_is_served_without_recompression_and_can_304():
    with LiveConsole() as c:
        s, h, b = _raw(c, "/assets/msr.woff2", {"Accept-Encoding": "gzip"})
        assert s == 200 and h["Content-Type"] == "font/woff2"
        assert h.get("Content-Encoding") is None      # woff2 는 이미 압축이다
        s2, _h2, b2 = _raw(c, "/assets/msr.woff2",
                           {"If-None-Match": h["ETag"]})
        assert s2 == 304 and b2 == b""


def test_assets_route_is_an_allowlist_not_a_file_server():
    """이름이 목록에 없으면 경로를 **조립조차 안 한다** — 라우트가 디렉터리를
    서빙하기 시작하면 저장소 전체가 열린다."""
    assert console.asset_response("nope.css") is None
    assert console.asset_response("../console.py") is None
    assert console.asset_response("../../.watchdog/token") is None
    assert console.asset_response("") is None
    with LiveConsole() as c:
        for bad in ("/assets/console.py", "/assets/nope.css", "/assets/"):
            s, _h, _b = _raw(c, bad)
            assert s == 404, bad
