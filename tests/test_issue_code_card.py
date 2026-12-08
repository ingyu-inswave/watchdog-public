"""이슈 상세 「코드가 쓸 수 있기까지」 카드(이슈 #2415 Task 8, 시안 판단 25) — 머지 요청이 있는 이슈의 본문 열 맨 앞에
그 코드가 어디까지 왔는지(저장소마다 단계 목록·다음 걸음)를 한 장으로. 단계 셈은 `codestage_facts.for_issues` 를 대역으로
갈아 끼워 잰다(실제 git 판정은 `test_codestage_facts.py` 몫)."""
import datetime as dt
import re

import pytest

import codestage_facts
import codestage_view
import issues
import tracker


CARD_RE = r'<details class="card cd-card" id="code"[^>]*>(.*?)</details><!--/cd-card-->'


def _item(k, word, *, repo="watchdog", label="관제소", fix="", done=1, step="배포", end="배포 확인"):
    return {"repo": repo, "label": label, "rid": 7, "iid": 1, "k": k, "word": word, "det": f"{label} {word}",
            "fix": fix, "done": done, "n": 3, "end": end,
            "steps": [("ok", "머지 게이트", "큐 7", "2026-12-06T10:00:00"), (k, step, word, ""),
                      ("none", end, "", "")]}


def _stage(items, k="fail", word="배포 실패"):
    return {"k": k, "word": word, "det": "근거", "items": items, "worst": items[0] if items else None,
            "none": not items}


@pytest.fixture
def two_reqs(conn):
    iid = tracker.create(conn, "카드 이슈", size="M")
    assert tracker.merge_req_create(conn, iid, "worktree-a", "초록")
    assert tracker.merge_req_create(conn, iid, "worktree-b", "초록")
    return iid


def test_card_absent_without_requests(conn, monkeypatch):
    iid = tracker.create(conn, "요청 없는 이슈", size="M")
    called = []
    monkeypatch.setattr(codestage_facts, "for_issues", lambda *a, **k: called.append(1) or {})
    code, html = issues.render_issue_detail("T", iid, agents={})
    assert code == 200 and "코드가 쓸 수 있기까지" not in html and not called      # 요청 없으면 재지도 않는다


def test_card_shows_stage_and_pipes(two_reqs, monkeypatch):
    items = [_item("fail", "배포 실패", fix="deploy"),
             _item("wait", "push 대기", repo="edge", label="EdgeSquare", step="push", end="push")]
    seen = []

    def fake(conn, iids, now, **kw):
        seen.append(list(iids))
        return {two_reqs: _stage(items)}
    monkeypatch.setattr(codestage_facts, "for_issues", fake)
    _code, html = issues.render_issue_detail("T", two_reqs, agents={})
    assert seen == [[two_reqs]]
    m = re.search(CARD_RE, html, re.S)
    assert m, "카드 없음"
    card = m.group(1)
    head = re.search(r'<summary><span class="card-title">(.*?)</span></summary>', card, re.S).group(1)
    assert head.startswith('<span class="nw-ic st-bad">') and "warning" in head
    assert '코드가 쓸 수 있기까지 · <span class="nw-k st-bad">배포 실패</span>' in head
    assert card.count('<div class="cd-pipe">') == 2
    assert "관제소 · " in card and "EdgeSquare · " in card
    lines = re.search(r'<div class="cd-lines">(.*)', card, re.S).group(1)
    assert 'href="/issues/1"' in lines and "배포 기록 — 마지막 줄" in lines
    assert 'href="/merge#lane-edge"' in lines                    # push 기다림 → 머지 큐 그 줄


def test_card_is_first_in_main_column(two_reqs, monkeypatch):
    monkeypatch.setattr(codestage_facts, "for_issues",
                        lambda conn, iids, now, **kw: {two_reqs: _stage([_item("ok", "쓸 수 있음")], "ok", "쓸 수 있음")})
    _code, html = issues.render_issue_detail("T", two_reqs, agents={})
    main = html[html.index('<div class="id-main">') + len('<div class="id-main">'):]
    assert main.startswith('<details class="card cd-card" id="code"')         # 「이 판의 문서」 칸(있으면)보다도 앞


def test_card_failure_is_quiet(two_reqs, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("git 깨짐")
    monkeypatch.setattr(codestage_facts, "for_issues", boom)
    code, html = issues.render_issue_detail("T", two_reqs, agents={})
    assert code == 200 and "cd-card" not in html and '<div class="id-main">' in html


def test_card_html_without_items_says_no_request():
    """요청이 모두 취소된 이슈 — 단계 목록 없이 「… 이 이슈에는 머지 요청이 없다」 안내 한 줄(셀 단계 없음 갈래)."""
    st = {"k": "me", "word": "머지 요청 전", "det": "닫거나 다음 회차를 정할 차례", "items": [], "worst": None, "none": True}
    h = codestage_view.issue_card(st, dt.datetime(2026, 12, 6, 12, 0))
    assert "cd-pipe" not in h and "이 이슈에는 머지 요청이 없다" in h and "cd-lines" not in h


def test_card_with_real_facts(two_reqs):
    """대역 없이 — 머지 전 요청 둘(대기)이면 카드가 서고 단계 목록이 하나(같은 저장소는 가장 늦은 요청이 말한다, R14)."""
    code, html = issues.render_issue_detail("T", two_reqs, agents={})
    assert code == 200
    card = re.search(CARD_RE, html, re.S).group(1)
    assert codestage_view.CARD_TITLE in card and card.count('<div class="cd-pipe">') == 1


_NOW = dt.datetime(2026, 12, 6, 12, 0)


@pytest.mark.parametrize("k,word,opened", [("fail", "배포 실패", True), ("me", "승인 대기", True), ("ok", "쓸 수 있음", False),
                                           ("run", "머지 게이트", False), ("wait", "push 대기", False)])
def test_card_opens_only_when_a_person_must_act(k, word, opened):
    """실패와 내 차례만 펴 두고 그 밖에는 머리 한 줄이다(이슈 #2309). 펼침 기억은 단계마다 따로라, 「쓸 수 있음」일 때 접어 둔 것이
    실패를 덮지 않는다."""
    h = codestage_view.issue_card(_stage([_item(k, word)], k, word), _NOW)
    tag = re.match(r"<details[^>]*>", h).group(0)
    assert (" open" in tag) is opened and f'data-keep-tab="code-{k}"' in tag
    head = re.search(r"<summary>(.*?)</summary>", h, re.S).group(1)
    assert f"코드가 쓸 수 있기까지 · {word}" in re.sub(r"<[^>]+>", "", head)
    assert 'class="cd-pipe"' not in head and 'class="cd-pipe"' in h and h.endswith("</details><!--/cd-card-->")


def test_card_opens_when_any_repository_needs_a_person():
    items = [_item("run", "머지 게이트"), _item("me", "승인 대기", repo="edge", label="EdgeSquare")]
    assert " open>" in codestage_view.issue_card(_stage(items, "run", "머지 게이트"), _NOW).split("<summary>")[0]
