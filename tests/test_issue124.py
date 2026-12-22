"""프로젝트 브랜치 설정 + 이슈 목록 상태 구분(이슈 #124) — 항목별 계약.

한 판의 두 기능(1항 브랜치·5항 구획)이 같은 파일(issues.py·projects.py)을
만진다 — 서로를 깨는데 둘 다 초록일 수 있는 자리라 한 그물에 둔다(#68
브리프 durable, test_console70 과 같은 논거)."""
import issues
import projects
import tracker
import ui


def _conn():
    return tracker.connect()


# ── 1항: 프로젝트 브랜치 — 저장 ─────────────────────────────────────────

def test_project_branch_default_empty():
    """마이그레이션 컬럼 기본값 — 기존 프로젝트 행은 빈 브랜치로 태어난다."""
    conn = _conn()
    pid = tracker.project_create(conn, "pj", "프젝")
    assert tracker.project_get(conn, pid)["branch"] == ""


def test_project_update_branch_strip_and_clear():
    """app_id 와 같은 계약 — strip 저장, 빈 값 허용(지우기)."""
    conn = _conn()
    pid = tracker.project_create(conn, "pj", "프젝")
    assert tracker.project_update(conn, pid, branch=" develop ") is True
    assert tracker.project_get(conn, pid)["branch"] == "develop"
    assert tracker.project_update(conn, pid, branch="") is True
    assert tracker.project_get(conn, pid)["branch"] == ""


# ── 1항: 프로젝트 브랜치 — 화면 노출 ────────────────────────────────────

def test_project_edit_form_has_branch_input():
    conn = _conn()
    pid = tracker.project_create(conn, "pj", "프젝")
    tracker.project_update(conn, pid, branch="develop")
    conn.close()
    html = projects.render_project_detail("tok", "pj")
    assert 'name="branch"' in html
    assert 'value="develop"' in html


def test_project_edit_saves_branch():
    """폼 → handle_edit → DB 배선 — 입력칸만 있고 저장이 안 되면 화면 거짓."""
    conn = _conn()
    tracker.project_create(conn, "pj", "프젝")
    conn.close()
    projects.handle_edit("pj", {"name": ["프젝"], "state": ["active"],
                                "brief": ["b"], "branch": ["feature/x"]})
    conn = _conn()
    assert tracker.project_get(conn, "pj")["branch"] == "feature/x"


def test_project_detail_subtitle_shows_branch():
    conn = _conn()
    pid = tracker.project_create(conn, "pj", "프젝")
    tracker.project_update(conn, pid, branch="develop")
    conn.close()
    html = projects.render_project_detail("tok", "pj")
    assert "⎇ develop" in html


def test_issue_detail_shows_linked_project_branch():
    conn = _conn()
    pid = tracker.project_create(conn, "pj", "프젝")
    tracker.project_update(conn, pid, branch="develop")
    iid = tracker.create(conn, "일", size="M")
    tracker.set_issue_projects(conn, iid, [pid])
    conn.close()
    st, html = issues.render_issue_detail("tok", iid)
    assert st == 200
    assert "⎇ develop" in html


# ── 1항: 프로젝트 브랜치 — 발사 프롬프트 ────────────────────────────────

def test_session_prompt_injects_branch():
    """appId 와 같은 자리(프로젝트 절 meta) — 세션이 발사 시점에 어느
    브랜치인지 안다."""
    conn = _conn()
    pid = tracker.project_create(conn, "pj", "프젝")
    tracker.project_update(conn, pid, branch="develop")
    iid = tracker.create(conn, "일", size="M")
    tracker.set_issue_projects(conn, iid, [pid])
    row = tracker.get(conn, iid)
    conn.close()
    assert "브랜치: develop\n" in issues.session_prompt(row)


def test_session_prompt_empty_branch_no_line():
    """브랜치 빈 값이면 문구를 안 바꾼다 — 무프로젝트 바이트 동일 계약
    (test_projects)의 프로젝트판: 줄 자체를 생략한다."""
    conn = _conn()
    pid = tracker.project_create(conn, "pj", "프젝")
    iid = tracker.create(conn, "일", size="M")
    tracker.set_issue_projects(conn, iid, [pid])
    row = tracker.get(conn, iid)
    conn.close()
    assert "브랜치" not in issues.session_prompt(row)


# ── 5항: 구획 소제목 꼴 ─────────────────────────────────────────────────

def test_sections_css_rule_exists():
    """소제목 스타일 — 폰트에 없는 이름은 글자로 노출(#34)이라 아이콘은
    보유분만 쓰고, 스타일 규칙이 실제로 있어야 소제목이 행과 구분된다."""
    from helpers import css_rule
    assert css_rule(ui.CSS, ".rows .sect")
