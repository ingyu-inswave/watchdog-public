"""이슈 동작 표(이슈 #737 발견 5) — `/issues/<id>/<동작>` 이 handle_update 로 새지 않는다.

옛 폼 사슬은 맨 끝 else 가 handle_update 라, 끝 슬래시 하나로 제 갈래(`endswith`)를
비껴간 `/decided/`·`/wait-decision/` 가 제목·본문·태그·상태·우선순위를 폼에 없는
빈 값으로 덮어썼다(프로브 실측). 이 파일은 그 두 경로를 **진짜 소켓으로** 찔러
404 와 필드 무변경을 재고, 동작 표 자체의 계약(모르는 동작 → 404, handle_update 는
동작 없음 한 칸)을 잰다.
"""
import urllib.parse

import pytest

import console
import issues
import tracker
from helpers import LiveConsole

TOKEN = "action-map-token"
FORM_CT = {"Content-Type": "application/x-www-form-urlencoded"}
CORE = ("title", "body", "tags", "state", "prio")

# handle_update 가 받으면 덮어쓸 값을 일부러 싣는다 — 새면 바로 보인다.
CLOBBER = [("title", "덮어쓴 제목"), ("body", ""), ("tags", ""),
           ("state", "open"), ("prio", "normal")]
DECIDED = [("title", "갈림길"), ("chose", "A안"), ("why", "근거"), ("over", "B안")]
WAIT = [("on", "1"), ("by", "session"), ("back", "detail")]


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as lc:
        yield lc


def _issue():
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "원제목", body="원본문 — 지워지면 안 된다",
                             state="doing", prio="high", tags="alpha,beta",
                             size="M")
        assert iid
        # wait-decision 정상 경로는 열린 결정이 있어야 표식을 단다.
        tracker.add_decision(conn, iid, title="열린 결정", body="b",
                             options=["가", "나"])
        return iid
    finally:
        conn.close()


def _core(iid):
    conn = tracker.connect()
    try:
        row = tracker.get(conn, iid)
    finally:
        conn.close()
    return {k: row[k] for k in CORE}


def _post(lc, path, fields):
    body = urllib.parse.urlencode([("token", TOKEN)] + fields).encode()
    return lc.request("POST", path, FORM_CT, body)


@pytest.mark.parametrize("action,fields", [("decided", DECIDED),
                                           ("wait-decision", WAIT)])
def test_trailing_slash_action_is_404_and_leaves_fields(live, action, fields):
    iid = _issue()
    before = _core(iid)
    status, headers, _body = _post(live, f"/issues/{iid}/{action}/",
                                   fields + CLOBBER)
    assert status == 404, (status, headers.get("location"))
    assert _core(iid) == before


@pytest.mark.parametrize("action,fields", [("decided", DECIDED),
                                           ("wait-decision", WAIT)])
def test_exact_action_path_still_works(live, action, fields):
    """대조군 — 슬래시 없는 경로는 제 핸들러가 받는다(302) — 필드도 안 바뀐다."""
    iid = _issue()
    before = _core(iid)
    status, headers, _body = _post(live, f"/issues/{iid}/{action}", fields)
    assert status == 302, status
    assert _core(iid)["title"] == before["title"]
    assert _core(iid)["body"] == before["body"]


@pytest.mark.parametrize("suffix", ["/no-such-action", "/no-such-action/",
                                    "/decided/x", "/a/b/c"])
def test_unknown_or_extra_segment_is_404_and_leaves_fields(live, suffix):
    iid = _issue()
    before = _core(iid)
    status, _h, _b = _post(live, f"/issues/{iid}{suffix}", CLOBBER)
    assert status == 404
    assert _core(iid) == before


def test_plain_update_path_unchanged(live):
    """동작 없음(`/issues/<id>`)은 여전히 handle_update 다."""
    iid = _issue()
    status, _h, _b = _post(live, f"/issues/{iid}",
                           [("title", "고친 제목"), ("body", "고친 본문"),
                            ("state", "doing"), ("prio", "high")])
    assert status in (200, 302)
    assert _core(iid)["title"] == "고친 제목"


def test_actions_outside_the_table_never_reach_handle_update(monkeypatch):
    """허용목록(parse_issue_path)에 있지만 동작 표에 없는 동작 — decided·
    wait-decision(제 갈래가 정확한 경로만 받는다)과 본문 읽기 전 라우트 표가 받는
    CLI 동작들 — 은 폼 갈래로 떨어져도 404 다. handle_update 를 부르면 던진다."""
    def _boom(*a, **kw):
        raise AssertionError("handle_update 로 샜다")
    monkeypatch.setattr(issues, "handle_update", _boom)
    for action in ("decided", "wait-decision", "close", "handoff", "scope",
                   "milestone", "merge-request", "attach", "spawn", "ledger",
                   "no-such-action"):
        code, _body, loc = console.issue_form_action(7, action, {})
        assert (code, loc) == (404, ""), action


def test_handle_update_only_on_empty_action():
    assert [a for a, n in console.ISSUE_FORM_ACTIONS.items()
            if n == "handle_update"] == [""]


def test_table_names_real_handlers_and_allowlisted_actions():
    """표의 이름은 issues 의 진짜 함수고, 표의 동작은 허용목록을 지난다 — 한쪽만
    고치면 여기서 선다(허용목록에 없는 동작은 경로가 (None, '') 라 영영 404)."""
    for action, name in console.ISSUE_FORM_ACTIONS.items():
        assert callable(getattr(issues, name, None)), name
        path = "/issues/7" + (f"/{action}" if action else "")
        assert console.parse_issue_path(path) == (7, action), action
    for action in console.ISSUE_FORM_REFUSED:
        assert console.parse_issue_path(f"/issues/7/{action}") == (7, action)
    assert not set(console.ISSUE_FORM_ACTIONS) & set(console.ISSUE_FORM_REFUSED)
