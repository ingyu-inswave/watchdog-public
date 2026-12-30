"""이슈 본문의 절 주소와 「볼 것」(이슈 #20839) — 주소 짓기와 찾기, 카드 안에서 펼치는 조각, 결정을 올리기 전 검사, `issue-ask --see`.
화면의 동작(펴기·칠·없어진 절)은 tests/test_idhead_js.py `section` 장면과 하네스 tests/live/see-section.mjs 가 잰다."""
import importlib.machinery
import importlib.util
import os
import re

import pytest

import decisions
import issues
import issuesec
import migrate
import secretary_ledger
import tracker
from helpers import RELAY_PREFIX, LiveConsole, relay_request  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = ("머리말\n\n## 배경\n\n까닭이다.\n\n```\n## 울타리 안\n```\n\n## 보낼 글\n\n안녕하세요.\n\n### 덧붙이는 말\n\n주차는 두 대다.\n\n"
        "## docs\n\n겹치는 이름이다. [글](#보낼-글)\n\n## 보낼 글\n\n둘째다.\n")


@pytest.fixture()
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _issue(conn, body=BODY, **kw):
    return tracker.create(conn, kw.pop("title", "절 시험"), size="S", body=body, src=("web", "시험"), **kw)


# ── 주소 ───────────────────────────────────────────────────────────────────

def test_split_ends_at_the_next_heading_of_the_same_or_upper_level():
    got = [(s[0], s[1]) for s in issuesec.split(BODY)]
    assert got == [("배경", "sec-배경"), ("보낼 글", "sec-보낼-글"), ("덧붙이는 말", "sec-덧붙이는-말"), ("docs", "sec-docs"), ("보낼 글", "sec-보낼-글-1")]
    name, text = issuesec.text(BODY, "sec-보낼-글")
    assert name == "보낼 글" and text.startswith("안녕하세요.") and text.endswith("주차는 두 대다.")
    assert issuesec.text(BODY, "sec-덧붙이는-말")[1] == "주차는 두 대다."
    assert "울타리 안" in issuesec.text(BODY, "sec-배경")[1]
    assert issuesec.text(BODY, "sec-없음") is None and issuesec.split(None) == []


@pytest.mark.parametrize("said, want", [
    ("보낼 글", "sec-보낼-글"), ("보낼-글", "sec-보낼-글"), ("sec-보낼-글", "sec-보낼-글"), ("#보낼 글", "sec-보낼-글"), ("sec-보낼-글-1", "sec-보낼-글-1"),
    ("%EB%B3%B4%EB%82%BC-%EA%B8%80", "sec-보낼-글"), ("보낼", ""), ("", ""), ("!", ""), ("sec-보낸-글", "")])
def test_find_takes_the_name_or_the_address(said, want):
    assert issuesec.find(BODY, said) == want


def test_ref_reads_only_issue_pages_of_this_console(monkeypatch):
    monkeypatch.setattr(issuesec.config, "is_console", lambda s, h, p: h == "console.example")
    assert issuesec.ref("/issues/7#sec-%EB%B0%B0%EA%B2%BD") == (7, "sec-배경")
    assert issuesec.ref("/issues/7") == (7, "") and issuesec.ref("https://console.example/issues/7#a") == (7, "a")
    assert issuesec.ref("https://pc.example:8/issues/7", bases=("https://pc.example:8",)) == (7, "")
    for url in ("https://github.com/issues/7#a", "/issues/7/report/1#a", "/issues/7?back=/x#a", "/issues", "//evil/issues/7", "http://[x", None):
        assert issuesec.ref(url) is None, url


def test_body_headings_carry_ids_that_do_not_meet_the_page_ids(conn):
    html = issues.render_issue_detail("tok", _issue(conn))[1]
    assert '<h4 id="sec-보낼-글" data-lv="2">보낼 글</h4>' in html and '<h4 id="sec-docs" data-lv="2">docs</h4>' in html
    assert '<a href="#sec-보낼-글">글</a>' in html
    assert len(re.findall(r'id="docs"', html)) <= 1
    out = issuesec.body_html({"body": "[기록](#log12) [글](#sec-큰-절)\n\n#### 큰 절\n\n##### 작은 절\n"})
    assert "[기록](#log12)" in out and '<a href="#sec-큰-절">글</a>' in out          # 없는 절로는 링크를 걸지 않는다
    assert '<h6 id="sec-큰-절" data-lv="4">' in out and '<h6 id="sec-작은-절" data-lv="5">' in out


def test_ledger_heading_keeps_both_addresses():
    row = {"body": f"{secretary_ledger.HEAD}\n\n글\n"}
    assert secretary_ledger.anchored(issuesec.body_html(row)).count('<h4 id="ledger" data-sec="sec-조수-원장" data-lv="2">조수 원장</h4>') == 1


# ── 카드 ───────────────────────────────────────────────────────────────────

def test_card_opens_the_section_in_place_and_keeps_other_links():
    html = decisions.see_html([("보낼 글", "/issues/7#sec-보낼-글"), ("이슈", "/issues/7"), ("기록", "/issues/7#log3")])
    assert html.count("<details") == 1 and 'data-dsx="/issues/7/sec?at=sec-%EB%B3%B4%EB%82%BC-%EA%B8%80"' in html
    assert 'class="dsx-go" href="/issues/7#sec-보낼-글" target="_blank"' in html
    assert 'href="/issues/7" target="_blank"' in html and 'href="/issues/7#log3" target="_blank"' in html


def test_card_escapes_what_a_session_wrote():
    html = decisions.see_html([('<b>"x"', '/issues/7#sec-"><script>')])
    assert "<script>" not in html and "<b>&quot;" not in html and "&lt;b&gt;" in html


def test_section_reply(conn):
    iid = _issue(conn)
    with LiveConsole() as lc:
        code, body = lc.get(f"/issues/{iid}/sec?at=sec-%EB%B3%B4%EB%82%BC-%EA%B8%80")
        assert code == 200 and "안녕하세요." in body and "주차는 두 대다." in body and "둘째다." not in body and "까닭이다." not in body
        code, body = lc.get(f"/issues/{iid}/sec?at=sec-%EC%97%86%EB%8A%94-%EA%B2%83")
        assert code == 200 and "dsx-gone" in body and "「없는 것」 절이 지금 이슈 본문에 없다" in body
        assert lc.get("/issues/99999/sec?at=sec-x")[0] == 404
        assert "<script>" not in lc.get(f"/issues/{iid}/sec?at=%3Cscript%3E")[1]


def test_section_reply_follows_a_promoted_number(conn):
    new, old = _issue(conn), _issue(conn, body="봉한 글")
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, '2026-01-01T00:00:00')", (old, new))
    conn.commit()
    assert "안녕하세요." in issues.section_reply(old, "sec-보낼-글")[1]


# ── 올리기 전 검사 ─────────────────────────────────────────────────────────

def _ask(see):
    return (f"[결정 필요] 이 글을 보낼까 — 목적: 모임을 모두가 알게 한다 — 보낼 글을 본문에 적었고 되돌릴 수 없다 — 볼 것: 보낼 글 {see} — "
            "1) 보낸다 — 오늘 나간다 (권장, 다 정해졌다) 2) 고친다 — 다시 묻는다 · 기본값(답 없으면): 없음 — 기다린다")


def _check(iid, text):
    tracker.set_src("cli", "issue-ask", "abcd1234")
    try:
        return issues.handle_log_check(iid, {"text": [text]})
    finally:
        tracker.clear_src()


def test_server_refuses_a_section_that_is_not_there(conn):
    iid = _issue(conn)
    for see in (f"/issues/{iid}#sec-보낼-글", f"/issues/{iid}", f"/issues/{iid}#log3", "/issues/99999#sec-x", f"/issues/{iid}#docs"):
        assert _check(iid, _ask(see)) == (200, "ok"), see
    assert _check(iid, _ask(f"/issues/{iid}#Risks"))[0] == 422
    code, body = _check(iid, _ask(f"/issues/{iid}#sec-보낸-글"))
    assert code == 422 and "「보낸 글」 절이" in body and "「배경」, 「보낼 글」" in body
    code, body = _check(iid, _ask(f"/issues/{iid}#보낼-글"))
    assert code == 422 and f"/issues/{iid}#sec-보낼-글 로 적는다" in body


# ── issue-ask --see ────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def ask():
    path = os.path.join(ROOT, "bin", "issue-ask")
    loader = importlib.machinery.SourceFileLoader("issue_ask_20839", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("issue_ask_20839", loader))
    loader.exec_module(mod)
    return mod


def _items(ask, *see, body=BODY, why=""):
    return ask.section_items(list(see), ("tok", "https://ops.example"), read=lambda iid, resolved: (body, why))


def test_issue_ask_turns_a_section_name_into_its_address(ask):
    out, hints, warns = _items(ask, "보낼 글 => /issues/7#보낼 글", "글 => https://ops.example/issues/7#sec-보낼-글")
    assert out == ["보낼 글 => /issues/7#sec-보낼-글", "글 => https://ops.example/issues/7#sec-보낼-글"] and not hints and not warns


def test_issue_ask_joins_a_bare_issue_by_its_label(ask):
    out, hints, warns = _items(ask, "보낼 글 => /issues/7", "이슈 본문 => /issues/7", "기록 => /issues/7#log3", "문서 => /docs/a.md")
    assert out == ["보낼 글 => /issues/7#sec-보낼-글", "이슈 본문 => /issues/7", "기록 => /issues/7#log3", "문서 => /docs/a.md"]
    assert not hints and len(warns) == 1 and "그 절로 이었다" in warns[0]


def test_issue_ask_tells_before_posting_that_the_section_is_not_there(ask):
    for see in ("글 => /issues/7#보낸 글", "글 => /issues/7#보낸-글", "글 => /issues/7#sec-보낸-글",
                "글 => /issues/7#%EB%B3%B4%EB%82%B8-%EA%B8%80"):
        out, hints, _warns = _items(ask, see)
        assert out == [] and len(hints) == 1 and "「보낸 글」 절이 #7 본문에 없다" in hints[0] and "「보낼 글」" in hints[0], see
    assert len(_items(ask, "글 => /issues/7#Risks")[1]) == 1
    assert _items(ask, "리포트 => /issues/7#docs") == (["리포트 => /issues/7#docs"], [], [])        # 본문에 「## docs」 가 있어도 화면의 리포트 칸이다
    assert "머리글(`## …`)이 없다" in _items(ask, "글 => /issues/7#보낼 글", body="머리글 없는 글")[1][0]


def test_issue_ask_goes_on_when_the_body_cannot_be_read(ask):
    out, hints, warns = _items(ask, "글 => /issues/7#보낼 글", "글 => /issues/7", body=None, why="조회 실패 500")
    assert out == ["글 => /issues/7#sec-보낼-글", "글 => /issues/7"] and not hints and len(warns) == 1
