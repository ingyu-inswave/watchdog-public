"""폴더 신뢰가 없는 저장소를 화면이 띄울 모델로 답한다(이슈 #20731) — 신뢰는 Claude 의 것이라 「둘 다」 관제소에서 API 모델을 고른 이슈는 뜬다. 발사 자리는
이미 모델로 답하는데(`test_driver_model.test_folder_trust_is_asked_by_the_model`) 화면이 기본 구동기로 답하면 뜨는 이슈의 단추가 잠긴다."""
import re

import pytest

import delegate_model
import helpers
import inbox
import issue_vals
import issues
import newissue
import repo_pick
import repo_state
import repos
import tracker
from test_driver_model import API_MODEL, CLAUDE_MODEL, _set, world  # noqa: F401 — 픽스처
from test_driver_route import _no_claude, fake  # noqa: F401 — 픽스처

WHY = "세션 못 띄움 · 폴더 신뢰가 없다"
HINT = "API 모델을 고르면 뜬다"


@pytest.fixture
def w(world, monkeypatch, tmp_path):  # noqa: F811
    """등록한 저장소 `aa` 도, 중립 작업 폴더도 Claude 가 신뢰하지 않는다."""
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    repos.add(world.conn, "aa", github="o/aa", base="main")
    repos.bind(world.conn, "aa", "local", str(tmp_path))
    monkeypatch.setattr(newissue, "_PICK_MEMO", {"key": None, "at": 0.0, "val": None})
    return world


def _in(conn, model="", key="aa", **kw):
    iid = tracker.create(conn, "이슈", size="M", tags=f"repo:{key}" if key else "", **kw)
    if model:
        tracker.set_launch_preset(conn, iid, model=model)
    return iid


def _locked(html):
    return "disabled" in re.search(r'<button type="submit"[^>]*>[^<]*(?:<[^>]*>[^<]*)*?이 옵션으로 띄우기', html)[0]


def _fold(conn, iid):
    row = tracker.get(conn, iid)
    return issues.launch_fold("t", row, issues.manual_launch_opts(conn, iid), repo=issues.repo_facts(conn, row)[0])


@pytest.mark.parametrize("key", ["aa", repos.NO_REPO])
@pytest.mark.parametrize("default", ["claude", "api"])
def test_an_issue_answers_by_the_model_it_would_launch_with(w, default, key):
    conn = w.conn
    _set(conn, "both", default)
    api, claude = _in(conn, API_MODEL, key), _in(conn, CLAUDE_MODEL, key)
    st, judged = issues.repo_facts(conn, tracker.get(conn, api))
    assert repo_pick.blocked(st) == "" and all(j["can_launch"] for j in judged)
    st, _judged = issues.repo_facts(conn, tracker.get(conn, claude))
    assert repo_pick.blocked(st) == f"{WHY} · {HINT}"
    rows = [tracker.get(conn, i) for i in (api, claude)]
    rows = [dict(r) for r in rows]
    delegate_model.place(conn, rows)
    assert [bool(repo_pick.blocked(r["place"])) for r in rows] == [False, True]


def test_the_form_stays_open_when_another_model_would_launch(w):
    """Claude 모델이 정해진 이슈라도 폼에서 API 모델로 바꿔 띄울 수 있다. 까닭은 단추 옆에 남는다."""
    conn = w.conn
    _set(conn, "both")
    html = _fold(conn, _in(conn, CLAUDE_MODEL))
    assert not _locked(html) and "폴더 신뢰가 없다" in html and HINT in html
    assert not _locked(_fold(conn, _in(conn, API_MODEL))) and "폴더 신뢰" not in _fold(conn, _in(conn, API_MODEL))
    _set(conn, "claude")
    html = _fold(conn, _in(conn, CLAUDE_MODEL))
    assert _locked(html) and "폴더 신뢰가 없다" in html and HINT not in html


def _open_rows(html):
    return {v for v, rest in re.findall(r'<input type="radio" name="[^"]*" value="([^"]*)"([^>]*)>', html) if "disabled" not in rest}


@pytest.mark.parametrize("on, free", [("both", True), ("claude", False)])
def test_lists_let_the_repo_be_picked(w, on, free):
    """새 이슈 판, 이슈의 저장소 목록, 인박스의 띄우기 — 저장소를 못 고르면 API 모델로도 못 띄운다."""
    conn = w.conn
    _set(conn, on)
    judged, tails = newissue._pick_parts()
    html = newissue.pick_row(judged, tails)
    assert ("aa" in _open_rows(html), HINT in html, 'data-ib-line="aa"' in html) == (free, free, free) and "폴더 신뢰가 없다" in html
    iid = _in(conn, CLAUDE_MODEL)
    st, judged = issues.repo_facts(conn, tracker.get(conn, iid))
    assert ("aa" in _open_rows(repo_pick.form(st, judged, "t"))) is free
    assert ('data-key="aa"' in (panel := issue_vals._repo_panel("t", st, judged)) or f'"aa"' in panel) or not free
    fold, ok = inbox._repo_fold(conn, tracker.get(conn, _in(conn, CLAUDE_MODEL, kind="idea")))
    assert ok is free and "폴더 신뢰가 없다" in fold


def test_other_reasons_still_lock(w):
    """신뢰 말고 다른 까닭(꺼진 저장소)은 어느 모델로도 못 띄운다."""
    conn = w.conn
    _set(conn, "both")
    conn.execute("UPDATE repo SET enabled=0 WHERE key='aa'")
    conn.commit()
    j, = repo_state.judge_all(conn)
    assert not j["can_launch"] and j["other"] == ""
    light, = repo_pick.light_judged(conn)
    assert not light["can_launch"] and light["other"] == ""
    assert _locked(_fold(conn, _in(conn, API_MODEL)))
