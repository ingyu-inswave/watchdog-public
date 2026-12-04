"""1층 링크 배선(spec §1) — 목록에서 한 행동이 돌아올 자리는 **필터가 실린 현재 목록**이다.
`safe_back` 은 손대지 않는다(정확 일치가 `//host` 를 거른다) — 고치는 것은 호출부다."""
import os
import re
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import console  # noqa: E402
import dispatch  # noqa: E402
import issues  # noqa: E402
import tracker  # noqa: E402
from helpers import fake_sessions  # noqa: E402
import ui  # noqa: E402


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _backs(html):
    """페이지의 hidden `back` 값 전부 — 속성 순서에 안 기댄다."""
    return [re.search(r'value="([^"]*)"', tag).group(1)
            for tag in re.findall(r"<input[^>]*>", html) if 'name="back"' in tag]


def test_list_back_carries_filters_and_passes_safe_back():
    back = issues.list_back(state="doing", tag="console")
    assert back == "/issues?state=doing&tag=console"
    assert issues.safe_back(back) == back


def test_list_back_without_filters_is_list_view():
    """맨 `/issues` 는 작업 흐름이다(이슈 #1082) — 필터 없는 옛 목록의 복귀도 목록 보기에 머문다."""
    assert issues.list_back() == "/issues?view=list"
    assert issues.safe_back(issues.list_back()) == "/issues?view=list"


def test_list_back_encodes_space_as_percent20_not_plus():
    """spec §1-1 함정 — `safe_back` 의 쿼리 문자집합에 `+` 가 없다. 공백을 `+` 로 실으면
    통째로 `/issues` 로 접힌다. 변이: `quote_via` 를 지우면 이 테스트가 빨개진다."""
    back = issues.list_back(q="foo bar")
    assert "+" not in back and "q=foo%20bar" in back
    assert issues.safe_back(back) == back
    assert urllib.parse.parse_qs(back.partition("?")[2])["q"] == ["foo bar"]


def test_list_back_encodes_slash_in_values():
    back = issues.list_back(project="a/b")
    assert back == "/issues?project=a%2Fb" and issues.safe_back(back) == back


def test_list_back_flags_and_chrome():
    back = issues.list_back(expand=True, merge=True, owner="me", chrome=False)
    assert back == "/issues?expand=1&merge=1&owner=me&chrome=0"
    assert issues.safe_back(back) == back


@pytest.mark.parametrize("path", ["/search", "/code", "/merge", "/notifications"])
def test_backs_gained_four_screens(path):
    assert issues.safe_back(path) == path
    assert issues.safe_back(path + "?x=1") == path + "?x=1"


def test_backs_still_reject_open_redirect_and_deep_paths():
    assert issues.safe_back("//evil.example") == "/issues"
    assert issues.safe_back("/code/edge/main") == "/issues"     # 깊은 경로는 여전히 밖(spec 1-2)


def test_issue_rows_get_filtered_back(conn):
    """`render_issues_page` 가 hidden back **전부**에 현재 필터를 싣는다 — 종전엔
    `"/issues"` 하드코딩이었다(issues.py:698 빠른등록 폼 · 703·737 행 폼). 계획 초안은
    "행 폼에만 있다(0건 외부)" 고 적었으나 3세대 구현에서 빠른등록 폼의 hidden back 이 같은
    하드코딩으로 실측됐다 — 이 단언이 그것을 잡았다."""
    iid = tracker.create(conn, "콘솔 일", tags="console", size="M")
    tracker.update(conn, iid, state="doing")
    html = issues.render_issues_page("T", state="doing", tag="console")
    backs = _backs(html)
    assert backs, "행 폼이 한 개도 안 그려졌다"
    assert set(backs) == {"/issues?state=doing&amp;tag=console"}


def test_quick_create_returns_to_filtered_list_with_added(conn):
    """빠른등록의 302 도 필터를 실은 목록으로 돌아간다(spec 1-1 — 목록에서 한 행동). `added`
    는 토스트(`#N 담김 — 보기` 링크)로만 쓰이므로 필터에 가려져도 안전하다. `handle_create`
    는 `?added=<id>` 를 잇는데 back 에 이미 쿼리가 있으면 `&` 로 잇는다 — `?` 가 둘이면
    parse_qs 가 tag 값에 `?added=` 를 붙여 토스트도 필터도 깨진다."""
    code, _b, loc = issues.handle_create({"token": ["T"], "title": ["새 일"],
                                         "back": ["/issues?state=doing&tag=console"]})
    assert code == 200
    path, _s, qs = loc.partition("?")
    q = urllib.parse.parse_qs(qs)
    assert path == "/issues" and q["state"] == ["doing"] and q["tag"] == ["console"]
    assert q["added"] and q["added"][0].isdecimal()
    _c, _b, loc = issues.handle_create({"token": ["T"], "title": ["둘째"], "back": ["/issues"]})
    assert re.fullmatch(r"/issues\?added=\d+", loc)


def _srow(bg_id="abc12345", sid=""):
    return {"tmux": "sess-1", "bg_id": bg_id, "created": "2026-08-21T09:00:00",
            "claude_sid": sid, "model": "opus", "effort": "", "ctx_max": 70,
            "auto_next": 0, "notify": 0, "skip_perms": 0}


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def test_session_row_without_any_key_has_no_dead_ai_link():
    """spec 1-3 — `/ai?q=<제목>` 은 `/ai` 가 ABSORBED 로 302 되며 쿼리가 증발하는 죽은
    링크였다. bg 도 sid 도 없으면 대화 면에 갈 자리가 없어 링크를 내지 않는다(이슈 #2245)."""
    html = issues._session_row(1, "T", _srow(bg_id=""), {}, "", "이슈 제목")
    assert "/ai?q=" not in html and "대화</a>" not in html


def test_session_row_links_the_talk_face_at_that_round(monkeypatch):
    """세션 칸 「대화」는 그 이슈 대화 면의 그 회차 자리(`#s-<sid8>`, sid8 = bg 또는 sid 앞 8자)다 — 세션 제공자의 기록
    화면(`/ai/s/…`)이 아니다(이슈 #2245)."""
    fake_sessions(monkeypatch)   # 세션 제공자 대역 — 있어도 쓰지 않는지 잰다
    html = issues._session_row(1, "T", _srow(sid="s1"), {}, "", "이슈 제목")
    assert 'href="/issues/1/talk#s-abc12345"' in html and "/ai/s/" not in html
    html = issues._session_row(1, "T", _srow(bg_id="", sid="0123456789ab"), {}, "", "이슈 제목")
    assert 'href="/issues/1/talk#s-01234567"' in html


def test_no_link_dies_in_absorbed_redirect(conn):
    """spec 1-3 그물 — 302 를 따라간 **최종 URL** 에 쿼리가 남는가. `console.ABSORBED` 는
    정확 일치 경로를 쿼리 없이 302 하므로, 그 경로에 쿼리를 실은 링크는 전부 죽은 링크다
    (상태코드만 보는 점검은 이 결함을 통과시켰다 — issues.py 의 2026-08-14 주석)."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_session(conn, iid, "sess-1", "", "abc12345")
    _code, html = issues.render_issue_detail("T", iid, agents={}, ttyd_base="")
    for href in re.findall(r'href="([^"]*)"', html):
        path, sep, _query = href.partition("?")
        assert not (sep and path in console.ABSORBED), f"죽은 링크: {href}"


def test_launch_keeps_back(conn, monkeypatch):
    """spec 1-5 — 발사 뒤 상세로 가되 `back` 을 실어, 거기서 [다음으로]가 원래 목록으로
    돌아간다. `_LAUNCH_FORM_KEYS` 에 back 이 이미 실린다(issues.py:4206)."""
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: ("nm", 0, "backgrounded · def45678"))
    iid = tracker.create(conn, "이슈", size="M")
    code, _body, loc = issues.handle_session_launch(
        iid, _form(token="T", back="/issues?state=doing"))
    assert code == 200
    assert loc == f"/issues/{iid}?back=/issues%3Fstate%3Ddoing"


def test_launch_without_back_lands_on_detail_as_before(conn, monkeypatch):
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: ("nm", 0, "backgrounded · def45678"))
    iid = tracker.create(conn, "이슈", size="M")
    code, _body, loc = issues.handle_session_launch(iid, _form(token="T"))
    assert code == 200 and loc == f"/issues/{iid}"


def test_launch_back_is_folded_by_safe_back(conn, monkeypatch):
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: ("nm", 0, "backgrounded · def45678"))
    iid = tracker.create(conn, "이슈", size="M")
    _c, _b, loc = issues.handle_session_launch(
        iid, _form(token="T", back="//evil.example"))
    assert loc == f"/issues/{iid}"


def test_issue_rows_back_carries_chrome_off(conn):
    """spec §3 — 패널 안(chrome=0)에서 한 행동의 복귀도 chrome 없이 돌아온다."""
    tracker.create(conn, "일", size="M")
    ui.set_chrome(False)
    try:
        html = issues.render_issues_page("T")
    finally:
        ui.set_chrome(True)
    assert set(_backs(html)) == {"/issues?chrome=0"}
