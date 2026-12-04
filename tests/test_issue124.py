"""프로젝트 브랜치 설정 + 이슈 목록 상태 구분(이슈 #124) — 항목별 계약.

한 판의 두 기능(1항 브랜치·5항 구획)이 같은 파일(issues.py·projects.py)을
만진다 — 서로를 깨는데 둘 다 초록일 수 있는 자리라 한 그물에 둔다(#68
브리프 durable, test_console70 과 같은 논거)."""
import issues
import projects
import tracker
import ui

# 완료 접이 카드의 여는 마커 — 행 메뉴(⋯, 이슈 #142)도 <details> 라 "<details"
# 첫 글자만으로 자르면 미결 카드 안 행 메뉴에 걸린다. class 까지 잡아야
# 완료 카드 하나만 문다.
_DONE_CARD = '<details class="card"'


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


def test_project_row_shows_branch():
    conn = _conn()
    pid = tracker.project_create(conn, "pj", "프젝")
    tracker.project_update(conn, pid, branch="develop")
    conn.close()
    html = projects.render_projects_page("tok")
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


# ── 5항: 기본 목록 진행/대기 구획 ───────────────────────────────────────

def _live_card(html):
    """미결 카드 부분만 — 완료 접이(details)는 뒤에 선다(#70 1항 계약)."""
    return html[:html.index(_DONE_CARD)] if _DONE_CARD in html else html


def test_default_list_splits_doing_and_waiting():
    conn = _conn()
    o = tracker.create(conn, "열린일", size="M")
    d = tracker.create(conn, "진행중일", size="M")
    h = tracker.create(conn, "보류일", size="M")
    tracker.update(conn, d, state="doing")
    tracker.update(conn, h, state="hold")
    conn.close()
    live = _live_card(issues.render_issues_page("tok"))
    # 구획 소제목 2개(진행·대기) — doing 행은 진행 아래, open·hold 는 대기 아래.
    assert 'data-sect="doing"' in live and 'data-sect="wait"' in live
    i_doing = live.index('data-sect="doing"')
    i_wait = live.index('data-sect="wait"')
    assert i_doing < live.index("진행중일") < i_wait
    assert i_wait < live.index("열린일")
    assert i_wait < live.index("보류일")


def test_sections_empty_group_omitted_when_drag_off():
    """빈 구획은 소제목도 안 낸다 — 빈 제목만 있는 절 금지(_project_checks
    와 같은 논거). **드래그가 꺼진 화면에 한한다**(이슈 #138 이후): 켜진
    화면에선 빈 소제목이 착지 지점이라 자리를 번다(아래 테스트)."""
    conn = _conn()
    tracker.create(conn, "열린일", tags="t1", size="M")
    conn.close()
    live = _live_card(issues.render_issues_page("tok", tag="t1"))
    assert 'data-sect="doing"' not in live
    assert 'data-sect="wait"' in live


def test_pin_section_stays_topmost():
    """PIN 최상위(#70 8항) 유지 — 핀 행은 상태 무관 '고정' 구획으로 진행
    구획보다 위에 선다."""
    conn = _conn()
    tracker.create(conn, "진행중일", size="M")
    d = tracker.create(conn, "진행중일", size="M")
    tracker.update(conn, d, state="doing")
    p = tracker.create(conn, "핀열린일", size="M")
    tracker.set_pinned(conn, p, 1)
    conn.close()
    live = _live_card(issues.render_issues_page("tok"))
    assert live.index('data-sect="pin"') < live.index("핀열린일") \
        < live.index('data-sect="doing"')


def test_sections_share_single_reorder_container():
    """드래그 계약 — REORDER_JS 는 첫 [data-reorder] 하나만 발화한다. 구획을
    카드로 쪼개면 두 번째 구획의 드래그가 죽는다: 컨테이너는 하나여야 한다."""
    conn = _conn()
    o = tracker.create(conn, "열린일", size="M")
    d = tracker.create(conn, "진행중일", size="M")
    tracker.update(conn, d, state="doing")
    conn.close()
    html = issues.render_issues_page("tok")
    # 속성 형태로 센다 — REORDER_JS 본문의 '[data-reorder]' 셀렉터 문자열은
    # 컨테이너가 아니다.
    assert html.count('data-reorder="1"') == 1
    live = _live_card(html)
    # 두 구획 행 모두 손잡이(data-rid)를 가진다 — 전 구간 드래그 유지.
    # (속성 형태로 센다 — JS 본문의 '.row[data-rid]' 셀렉터는 행이 아니다.)
    assert live.count('data-rid="') == 2


def test_sections_apply_to_stateless_filtered_views_too():
    """구획 적용 범위는 완료 접이(#70 1항)와 같다 — state 없는 **모든** 보기
    (태그·검색·펼침·병합 포함). '기본 화면만'으로 좁히면 같은 미결 카드가
    화면마다 다른 꼴이 된다(독립 리뷰 Important — 의도를 테스트로 고정)."""
    conn = _conn()
    d = tracker.create(conn, "진행중일", tags="t1", size="M")
    tracker.update(conn, d, state="doing")
    tracker.create(conn, "열린일", tags="t1", size="M")
    conn.close()
    html = issues.render_issues_page("tok", tag="t1")
    assert 'data-sect="doing"' in html and 'data-sect="wait"' in html


def test_state_filter_view_has_no_sections():
    """상태 필터 보기는 구성원이 각자 상태로 나오는 평면 목록 — 구획을 얹으면
    '진행 필터에 대기 소제목' 같은 헛말이 선다."""
    conn = _conn()
    o = tracker.create(conn, "열린일", size="M")
    conn.close()
    html = issues.render_issues_page("tok", state="open")
    assert 'class="sect"' not in html


def test_sections_css_rule_exists():
    """소제목 스타일 — 폰트에 없는 이름은 글자로 노출(#34)이라 아이콘은
    보유분만 쓰고, 스타일 규칙이 실제로 있어야 소제목이 행과 구분된다."""
    from helpers import css_rule
    assert css_rule(ui.CSS, ".rows .sect")
