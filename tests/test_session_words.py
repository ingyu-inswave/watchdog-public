"""#20731 — API 모델만 켠 관제소(`driver.on`=api)에는 Claude 가 없다.

이슈 화면의 「Claude」·「클로드」 글은 Claude 를 켠 관제소(claude·both)에서 한 글자도 바뀌지 않고,
API 만 켠 관제소에서는 「세션」 계열 글로 선다. 기록에 남는 글(`HINT_LABEL` 등)은 그대로다.
"""
import pytest

import defaults
import delegate_model as dm
import delegate_view as dv
import driver
import issue_vals
import issues
import newissue
import rowacts
import tracker
from test_driver_route import fake  # noqa: E402,F401 — API 구동기를 실은 관제소


@pytest.fixture(autouse=True)
def _loaded(fake):  # noqa: F811
    """구동기 플러그인이 없는 관제소는 설정을 안 보고 Claude 다(`driver.uses_claude`)."""


def _on(conn, on):
    defaults.put(conn, "driver.on", on)


def test_labels_follow_driver_and_keep_log_constants(conn):
    for on, word in (("claude", "클로드"), ("both", "클로드"), ("api", "세션")):
        _on(conn, on)
        assert tracker.owner_labels(conn)["claude"] == word
        assert tracker.hint_labels(conn)["claude"] == word
        assert issue_vals.word({"owner": "claude"}, "owner") == word
        assert dm.hint_label({"owner_hint": "claude"}) == word
        assert tracker.owner_labels(conn)["me"] == "직접"
    assert tracker.OWNER_LABEL["claude"] == "클로드"
    assert tracker.HINT_LABEL["claude"] == "클로드"


def test_issue_detail_owner_wording_follows_driver(conn):
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "이슈", size="M", owner="claude")
    finally:
        tracker.clear_src()
    for on, want in (("claude", "클로드"), ("api", "세션")):
        _on(conn, on)
        html = issues.render_issue_detail("tok", iid)[1]
        assert f'<span class="v" data-rk-part="owner-v">{want}</span>' in html
        assert f'<option value="claude" selected>{want}</option>' in html


def test_delegate_wording_follows_driver(conn, monkeypatch):
    monkeypatch.setattr(dv.repo_pick, "blocked", lambda st: "")
    monkeypatch.setattr(dv.repo_pick, "launch_line", lambda st: "")
    row = {"id": 1, "title": "이슈", "size": "S", "owner_hint": "claude", "prio": "normal", "age": 0,
           "owner": "", "tags": "", "created": "2026-12-30T00:00:00",
           "place": {"key": "aa", "picked": True, "to_team": False, "repo": {"name": "AA"}, "why": ""}}
    m = {"queue": [row], "chunks": [], "singles": [], "tidy": [], "other": [], "bundles": [],
         "counts": {"ready": 1, "tidy": 0, "other": 0, "total": 1}, "queue_n": 0, "active_n": 4,
         "archived_n": 0, "sess": "ok", "note": "", "at": None}
    for on, who, subj, abbr in (("claude", "클로드", "클로드가", "클로드: 클로드에게 맡길 일"),
                                ("api", "세션", "세션이", "세션: 세션에 맡길 일")):
        _on(conn, on)
        html = dv.render_list(m, token="T")
        assert abbr in html and f"{subj} 진행 중·보류 4건" in html
        assert f"({who}: " in html
        assert ("클로드" in html) is (on == "claude")
        assert ("세션 하나를 띄워 클로드에게 맡긴다" in html) is (on == "claude")


def _rows(n):
    return [{"id": i, "title": f"이슈 {i}", "size": "S", "owner_hint": "claude", "prio": "normal", "age": 0, "owner": "", "tags": "",
             "created": "2026-12-30T00:00:00", "place": {"key": "aa", "picked": True, "to_team": False, "repo": {"name": "AA"}, "why": ""}}
            for i in range(1, n + 1)]


def test_the_list_asks_once_however_many_rows(conn, monkeypatch):
    """행마다 물으면 200행에서 DB 를 천 번 넘게 연다."""
    monkeypatch.setattr(dv.repo_pick, "blocked", lambda st: "")
    monkeypatch.setattr(dv.repo_pick, "launch_line", lambda st: "")
    m = {"queue": [], "chunks": [], "tidy": [], "other": [], "bundles": [], "queue_n": 0, "active_n": 0, "archived_n": 0, "sess": "ok",
         "note": "", "at": None}
    asked, real = [], driver.enabled
    monkeypatch.setattr(driver, "enabled", lambda c=None: asked.append(1) or real(c))
    for n in (1, 30):
        asked.clear()
        html = dv.render_list({**m, "singles": _rows(n), "counts": {"ready": n, "tidy": 0, "other": 0, "total": n}}, token="T", more=True)
        assert html.count("분류 제안") >= n and len(asked) == 1
    _on(conn, "api")
    assert "클로드" not in dv.render_list({**m, "singles": _rows(2), "counts": {"ready": 2, "tidy": 0, "other": 0, "total": 2}}, token="T")


def test_rowacts_give_tip_follows_driver(conn):
    for on, want in (("claude", "클로드에게 맡긴다"), ("api", "세션 하나를 띄워 맡긴다")):
        _on(conn, on)
        html = rowacts.give_button(7)
        assert want in html
        assert ("클로드" in html) is (on == "claude")


def test_newissue_wording_follows_driver(conn):
    for on in ("claude", "api"):
        _on(conn, on)
        html = newissue.sheet("TOK", "/issues", defaults.factory("launch"))
        if on == "claude":
            assert "클로드에게 맡기고 담기" in html and newissue.REFINE_NOTE in html
            assert 'data-ni-agent' not in html
        else:
            assert "세션에 맡기고 담기" in html and newissue.REFINE_NOTE_SESSION in html
            assert "클로드" not in html and 'data-ni-agent="세션"' in html
    # 공장값 바꾸기 갈래의 안내 글도 같다
    _on(conn, "api")
    assert newissue.FACTORY_NOTE_SESSION in newissue.sheet(
        "TOK", "/issues", defaults.factory("launch"),
        preset={"factory": {}, "text": "", "judged": {}, "repo": None, "pc": False})


def test_settings_help_follows_driver(conn):
    """설정 칸의 도움말 — 다른 칸에 「클로드」를 새로 적으면 `defaults._HELP_SESSION` 에도 적는다."""
    for s in defaults.SPECS:
        assert defaults.help_of(s) == s.help
        assert "클로드" not in defaults.help_of(s, claude=False), s.key
    import settings_page
    for on in ("claude", "both", "api"):
        _on(conn, on)
        html = settings_page.render_page("T")
        html = html[1] if isinstance(html, tuple) else html
        assert ("「클로드에게」 버튼이" in html) is (on != "api")
        assert ("「세션에 맡기고 담기」 버튼이" in html) is (on == "api")
        assert ("담당을 클로드로 정한 이슈" in html) is (on != "api")
