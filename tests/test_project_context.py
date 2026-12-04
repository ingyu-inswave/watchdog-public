"""프로젝트 맥락 쌓기(이슈 #68 2항) — 최신이 위, 시각과 함께."""
import re

import projects
import tracker
from helpers import LiveConsole


# ── 순수 함수 ────────────────────────────────────────────────────────────

def test_new_context_goes_on_top():
    """아래로 쌓으면 최신을 보려고 매번 스크롤해야 한다 — 그게 이 판의 요건."""
    out = projects.prepend_context("옛 내용", "새 소식", "2026-08-18T14:30:00")
    assert out.index("새 소식") < out.index("옛 내용")


def test_context_carries_a_full_timestamp():
    """브리프는 발사 프롬프트로 **화면 밖에** 나간다 — 연도 없는 표기나 상대
    시간("2시간 전")은 그 자리에서 거짓이 된다(이슈 #64 결정)."""
    out = projects.prepend_context("", "새 소식", "2026-08-18T14:30:00")
    assert "## 2026-08-18 14:30" in out


def test_blank_context_leaves_brief_alone():
    """빈 제출이 시각 헤더만 쌓으면 브리프가 머리글 무덤이 된다."""
    assert projects.prepend_context("본문", "   ", "2026-08-18T14:30:00") == "본문"


def test_context_keeps_existing_text_verbatim():
    old = "## 2026-08-01 09:00\n지난 맥락\n\n## 2026-07-30 09:00\n더 옛것\n"
    out = projects.prepend_context(old, "새것", "2026-08-18T14:30:00")
    assert old.strip() in out
    assert out.count("## ") == 3


def test_two_adds_keep_newest_first():
    b = projects.prepend_context("", "첫째", "2026-08-01T09:00:00")
    b = projects.prepend_context(b, "둘째", "2026-08-02T09:00:00")
    assert b.index("둘째") < b.index("첫째")


# ── 저장 ────────────────────────────────────────────────────────────────

def _mk(brief=""):
    conn = tracker.connect()
    tracker.project_create(conn, "p1", "프로젝트")
    if brief:
        row = tracker.project_get(conn, "p1")
        tracker.brief_set(conn, row["id"], brief, note="바탕", author="test")
    conn.close()


def test_add_context_saves_and_leaves_a_revision():
    _mk("바탕")
    code, _body, loc = projects.handle_context_add(
        "p1", {"text": ["오늘 있었던 일"]})
    assert code == 200 and loc == "/projects/p1"
    conn = tracker.connect()
    row = tracker.project_get(conn, "p1")
    revs = tracker.project_revs(conn, row["id"])
    conn.close()
    assert row["brief"].index("오늘 있었던 일") < row["brief"].index("바탕")
    assert revs and "맥락" in revs[0]["note"]


def test_add_blank_context_does_not_make_a_revision():
    _mk("바탕")
    projects.handle_context_add("p1", {"text": ["  "]})
    conn = tracker.connect()
    row = tracker.project_get(conn, "p1")
    revs = tracker.project_revs(conn, row["id"])
    conn.close()
    assert row["brief"] == "바탕" and len(revs) == 1   # 바탕 판 하나뿐


def test_context_add_on_missing_project_is_404():
    code, _body, _loc = projects.handle_context_add("nope", {"text": ["x"]})
    assert code == 404


# ── 화면·라우트 ──────────────────────────────────────────────────────────

def test_brief_card_offers_the_context_box():
    _mk("바탕")
    html = projects.render_project_detail("tok", "p1")
    assert len(html) > 2000
    assert 'action="/projects/p1/context"' in html
    assert 'name="text"' in html


def test_context_route_is_wired(monkeypatch):
    """새 POST 액션은 라우트 분기에도 등재해야 한다 — 안 하면 404 로 조용히
    떨어진다(이슈 #55 가 남긴 trip-wire)."""
    _mk("바탕")
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, loc, _ = c.post("/projects/p1/context",
                              {"text": ["라우트로 들어온 맥락"]}, token="tok")
    assert code == 302 and loc == "/projects/p1"
    conn = tracker.connect()
    brief = tracker.project_get(conn, "p1")["brief"]
    conn.close()
    assert "라우트로 들어온 맥락" in brief
    assert re.search(r"## \d{4}-\d{2}-\d{2} \d{2}:\d{2}", brief)


# ── 쌓은 뒤에도 "무슨 프로젝트인가"가 남아야 한다(독립 리뷰 C1) ─────────────

def test_first_line_skips_the_timestamp_heading():
    """맥락을 쌓으면 브리프 첫 줄은 머리글이다 — 그걸 그대로 쓰면 목록도
    발사 프롬프트도 날짜 한 줄이 된다."""
    b = projects.prepend_context("관제소 개인 허브 — 이슈 트래커",
                                 "오늘 정한 것", "2026-08-18T14:30:00")
    assert projects._first_line(b) == "오늘 정한 것"


def test_launch_prompt_shows_content_not_the_heading():
    import issues
    _mk("관제소 개인 허브 — 이슈 트래커")
    projects.handle_context_add("p1", {"text": ["오늘 정한 것"]})
    conn = tracker.connect()
    pid = tracker.project_get(conn, "p1")["id"]
    iid = tracker.create(conn, "일감", size="M")
    tracker.set_issue_projects(conn, iid, [pid])
    row = tracker.get(conn, iid)
    conn.close()
    p = issues.session_prompt(row)
    assert "브리프 첫 줄: 오늘 정한 것" in p
    assert "브리프 첫 줄: ##" not in p


def test_project_row_shows_content_not_the_heading():
    _mk("관제소 개인 허브 — 이슈 트래커")
    projects.handle_context_add("p1", {"text": ["오늘 정한 것"]})
    html = projects.render_projects_page("tok")
    assert "오늘 정한 것" in html
    assert "## 2026" not in html


def test_brief_edit_pane_can_be_closed_again():
    _mk("바탕")
    html = projects.render_project_detail("tok", "p1")
    edit_pane = html[html.index('class="pane edit"'):]
    assert 'for="edittog-brief"' in edit_pane
    assert "읽기로</label>" in edit_pane
