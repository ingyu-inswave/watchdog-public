"""라우트 표(`routes.py`, 이슈 #737) — 우선순위와 모호함 차단."""
import pytest

import routes
from routes import Registry, Route


def _pred(name, fn):
    fn.__name__ = name
    return fn


def test_exact_beats_prefix_beats_pred():
    reg = Registry([
        Route("POST", "pred", _pred("any_issue", lambda p: p.startswith("/issues/")),
              "h_pred"),
        Route("POST", "prefix", "/issues/", "h_prefix"),
        Route("POST", "exact", "/issues/merge", "h_exact"),
    ])
    assert reg.resolve("POST", "/issues/merge").handler == "h_exact"
    assert reg.resolve("POST", "/issues/7").handler == "h_prefix"
    assert reg.resolve("POST", "/nope") is None


def test_pred_only_when_nothing_else_matches():
    reg = Registry([
        Route("POST", "pred", _pred("close", lambda p: p.endswith("/close")), "h"),
    ])
    assert reg.resolve("POST", "/issues/7/close").handler == "h"
    assert reg.resolve("GET", "/issues/7/close") is None     # method 가 갈린다


def test_exact_duplicate_rejected():
    reg = Registry([Route("POST", "exact", "/op", "a")])
    with pytest.raises(ValueError, match="중복"):
        reg.add(Route("POST", "exact", "/op", "b"))
    reg.add(Route("GET", "exact", "/op", "c"))                # method 가 다르면 별개


@pytest.mark.parametrize("first,second", [
    ("/api/", "/api/issues/"),          # 짧은 쪽이 먼저
    ("/api/issues/", "/api/"),          # 긴 쪽이 먼저
    ("/api/", "/api/"),                 # 같은 접두
])
def test_overlapping_prefixes_rejected(first, second):
    """겹치는 접두 둘은 등록 순서가 곧 라우팅이 된다 — 등록에서 막는다."""
    reg = Registry([Route("POST", "prefix", first, "a")])
    with pytest.raises(ValueError, match="겹침"):
        reg.add(Route("POST", "prefix", second, "b"))


def test_disjoint_prefixes_coexist():
    reg = Registry([Route("POST", "prefix", "/api/issues/", "a"),
                    Route("POST", "prefix", "/api/decisions/", "b"),
                    Route("GET", "prefix", "/api/", "c")])
    assert reg.resolve("POST", "/api/decisions/3").handler == "b"
    assert reg.resolve("GET", "/api/issues/3").handler == "c"


def test_two_matching_preds_raise_instead_of_picking_first():
    reg = Registry([
        Route("POST", "pred", _pred("ends_close", lambda p: p.endswith("close")), "a"),
        Route("POST", "pred", _pred("has_issue", lambda p: "/issues/" in p), "b"),
    ])
    assert reg.resolve("POST", "/x/close").handler == "a"
    with pytest.raises(routes.AmbiguousRoute, match="ends_close, has_issue"):
        reg.resolve("POST", "/issues/7/close")


def test_same_pred_label_rejected():
    reg = Registry([Route("POST", "pred", _pred("p", lambda p: False), "a")])
    with pytest.raises(ValueError, match="술어 중복"):
        reg.add(Route("POST", "pred", _pred("p", lambda p: True), "b"))


@pytest.mark.parametrize("kw", [
    {"method": "PUT"}, {"kind": "regex"}, {"pattern": "no-slash"},
    {"auth": "cookie"}, {"body": "xml"}, {"resp": "xml"}, {"max_bytes": 0},
    {"handler": 3},
])
def test_route_meta_is_validated(kw):
    args = dict(method="POST", kind="exact", pattern="/x", handler="h")
    args.update(kw)
    with pytest.raises(ValueError):
        Route(**args)


def test_pred_pattern_must_be_callable():
    with pytest.raises(ValueError):
        Route("POST", "pred", "/x", "h")


def test_callable_max_bytes_is_read_at_lookup_time():
    box = {"n": 10}
    r = Route("POST", "exact", "/x", "h", max_bytes=lambda: box["n"])
    assert r.limit() == 10
    box["n"] = 20
    assert r.limit() == 20
    assert Route("POST", "exact", "/y", "h").limit() is None
    assert Route("POST", "exact", "/z", "h", max_bytes=7).limit() == 7
    box["n"] = 0
    with pytest.raises(ValueError):
        r.limit()


# ---- 콘솔 배선 — 표가 진짜 Handler 를 지나는지(이슈 #737 리뷰 반영) ----

def test_report_413_threshold_follows_module_constant(monkeypatch):
    """행의 상한은 import 시점에 얼지 않는다 — 옛 post_max_bytes 처럼 호출 시점에
    SOT 모듈 상수를 읽어야 테스트·운영이 그 상수를 바꿨을 때 413 문턱이 따라간다."""
    import console
    import issue_report
    from helpers import LiveConsole
    path = "/issues/7/report"
    # 문턱은 리포트 + 시안 묶음(이슈 #1216) 몫이다 — 두 상수를 바꾸면 그 합이 따라간다.
    monkeypatch.setattr(issue_report, "MAX_REPORT_BYTES", 100)
    monkeypatch.setattr(issue_report, "MAX_BUNDLE_BYTES", 0)
    limit = issue_report.max_upload_bytes()
    assert limit == 100 + 1024 * 1024
    assert console.post_max_bytes(path) == limit
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as lc:
        # 토큰 없이 찔러도 413 이 먼저다(본문 읽기·라우팅 앞) — 문턱만 잰다.
        over = lc.request("POST", path, {"Content-Length": str(limit + 1)})
        # 문턱 안도 본문 없이 선언만 한다 — 서버는 403 을 본문을 안 읽고 내고 닫으니,
        # 1 MiB 를 실제로 보내면 쓰는 도중 BrokenPipe 로 지는 경쟁이 생긴다(이슈 #1225 게이트 red).
        under = lc.request("POST", path, {"Content-Length": str(limit)})
    assert over[0] == 413, over
    assert under[0] == 403, under        # 문턱 안 → 표의 헤더 토큰 검사로 간다
    monkeypatch.setattr(issue_report, "MAX_REPORT_BYTES", 1000)
    assert console.post_max_bytes(path) == 1000 + 1024 * 1024


def test_get_table_route_code_body_and_none_contract(monkeypatch):
    """GET_ROUTES 는 아직 비어 있어 do_GET 의 표 갈래를 아무 라우트도 안 지난다 —
    임시 행을 꽂아 계약 두 갈래를 잰다: (code, body) 를 돌려주면 공통 _send(HTML),
    None 이면 핸들러가 이미 응답했으니 do_GET 은 아무것도 더 쓰지 않는다."""
    import console
    from helpers import LiveConsole
    seen = []

    def returns_pair(h, u, q):
        seen.append(("pair", u.path, q.get("a")))
        return 418, "<p>표-GET</p>"

    def replies_itself(h, u, q):
        seen.append(("self", u.path))
        h._send_plain(202, "직접 응답")
        return None

    reg = routes.Registry([
        Route("GET", "exact", "/__t737/pair", returns_pair),
        Route("GET", "prefix", "/__t737/self/", replies_itself),
    ])
    monkeypatch.setattr(console, "GET_ROUTES", reg)
    with LiveConsole() as lc:
        pair = lc.request("GET", "/__t737/pair?a=1")
        own = lc.request("GET", "/__t737/self/x")
        miss = lc.request("GET", "/__t737/nope")
    assert pair[0] == 418 and "표-GET" in pair[2]
    assert pair[1]["content-type"].startswith("text/html")
    assert own[0] == 202 and own[2] == "직접 응답"
    assert own[1]["content-type"].startswith("text/plain")
    assert miss[0] == 404                # 표 밖은 옛 사슬(폴백)이 받는다
    assert seen == [("pair", "/__t737/pair", ["1"]), ("self", "/__t737/self/x")]


def test_tool_auth_is_accepted():
    """`tool` — `Authorization: Bearer` 도구 토큰(이슈 #20434 판 2). 표는 재지 않고 핸들러가 잰다."""
    assert "tool" in routes.AUTHS
    r = Route("POST", "prefix", "/api/tool/", "h", auth="tool", body="json", resp="json")
    assert r.auth == "tool"
