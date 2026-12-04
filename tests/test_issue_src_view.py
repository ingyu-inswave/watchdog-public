"""출처 화면(이슈 #619 단계 3) — 상세 머리 카드 한 줄과 목록 사각 표식.

단계 1·2 가 값을 남겼어도 화면이 안 읽으면 「디버그」 사고는 그대로 안 보인다.
여기서 재는 것은 셋이다: ① 출처가 **등록·수정과 같은 줄**에 서고 옛 `source_url`
줄이 따로 안 남는다 ② 옛 행은 '미상'이라고 **말한다**(빈칸이 아니다) ③ 세션
배지는 id8 을 **푼 뒤에만** 링크가 된다 — id8 을 URL 에 그대로 박으면 404 가
200+에러페이지로 마스킹돼 죽은 링크가 산 것처럼 보인다.
"""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import issues
import tracker
from helpers import fake_sessions, no_sessions


@pytest.fixture(autouse=True)
def _clean_src():
    tracker.clear_src()
    yield
    tracker.clear_src()


@pytest.fixture(autouse=True)
def _fake_sessions(monkeypatch):
    """세션 제공자를 **빈 대역**으로 꽂는다. 안 그러면 콘솔이 꽂은 제공자가 이 머신의
    색인을 읽어, 사는 기계마다 링크가 붙었다 말았다 한다. 테스트가 `refs` 에 id 를 더한다."""
    return fake_sessions(monkeypatch)


def _detail(iid):
    code, html = issues.render_issue_detail("tok", iid)
    assert code == 200
    return html


def _meta_lines(html):
    return re.findall(r'<p class="meta">(.*?)</p>', html, re.S)


# ── 한 줄 통합 ──────────────────────────────────────────────────────────

def test_src_rides_on_the_created_updated_line():
    conn = tracker.connect()
    iid = tracker.create(conn, title="한 줄", src=("web", "빠른등록", ""), size="M")
    conn.close()
    html = _detail(iid)
    line = [m for m in _meta_lines(html) if "등록 " in m and "수정 " in m]
    assert len(line) == 1, "등록·수정 줄이 하나여야 한다"
    assert "출처" in line[0] and "웹" in line[0]
    assert "빠른등록" in line[0]


def test_no_separate_source_paragraph():
    """옛 `source_url` 출처 줄(`<p class="meta">출처 …`)은 흡수됐다 —
    두 줄로 흩으면 '출처'라는 말이 화면에 둘이 되어 어느 쪽이 답인지 모른다."""
    conn = tracker.connect()
    iid = tracker.create(conn, title="원본 있음", source="회의록 2026-09-16",
                         source_url="/meetings/3", src=("ingest", "회의록 따오기", ""), size="M")
    conn.close()
    html = _detail(iid)
    assert not re.search(r'<p class="meta">\s*출처', html)
    line = [m for m in _meta_lines(html) if "등록 " in m][0]
    assert "출처" in line and "원본" in line
    assert 'href="/meetings/3"' in line


# ── 옛 행 ───────────────────────────────────────────────────────────────

def test_old_row_says_it_does_not_know():
    """소급 복원은 판 밖이라 옛 554건은 빈 `src_kind` 로 남는다. 빈칸으로
    두면 '출처 없음'(=직접 호출)과 구분이 안 되므로 **말로** 적는다."""
    conn = tracker.connect()
    iid = tracker.create(conn, title="옛 행", src=("web", "", ""), size="M")
    conn.execute("UPDATE issue SET src_kind='', src_detail='' WHERE id=?", (iid,))
    conn.commit()
    conn.close()
    line = [m for m in _meta_lines(_detail(iid)) if "등록 " in m][0]
    assert "미상" in line


# ── 세션 링크 ───────────────────────────────────────────────────────────

def test_session_badge_links_to_full_id_not_id8(_fake_sessions):
    """**이 판의 함정**: `src_session` 은 id8 인데 `/ai/s/claude-code/<sid>` 는
    전체 id 를 요구한다. 링크에 id8 이 그대로 박히면 안 된다."""
    full = "9b8aebbc-1111-4222-8333-444455556666"
    _fake_sessions.refs.append(full)
    conn = tracker.connect()
    iid = tracker.create(conn, title="세션 링크", src=("session", "직접 호출", "9b8aebbc"), size="M")
    conn.close()
    html = _detail(iid)
    assert f'href="/ai/s/claude-code/{full}"' in html
    assert 'href="/ai/s/claude-code/9b8aebbc"' not in html


def test_no_link_when_session_not_in_mangru(_fake_sessions):
    """mangru 가 아직 못 걷은 세션이면 링크를 안 건다 — 죽은 링크보다
    링크 없음이 정직하다(`livediff._session_href` 와 같은 계약)."""
    conn = tracker.connect()
    iid = tracker.create(conn, title="미수집", src=("session", "직접", "deadbeef"), size="M")
    conn.close()
    html = _detail(iid)
    assert "/ai/s/claude-code/" not in html
    assert "deadbeef" in html, "링크가 없어도 id8 은 배지에 보인다"


def test_ambiguous_prefix_gets_no_link(_fake_sessions):
    """id8 이 둘에 걸리면 엉뚱한 대화로 보내느니 링크를 뺀다(제공자가 '' 를 낸다)."""
    _fake_sessions.refs += ["cafe1234-aaaa-4000-8000-000000000001",
                            "cafe1234-bbbb-4000-8000-000000000002"]
    conn = tracker.connect()
    iid = tracker.create(conn, title="충돌", src=("session", "직접", "cafe1234"), size="M")
    conn.close()
    assert "/ai/s/claude-code/" not in _detail(iid)


def test_session_badge_without_provider_has_no_link(monkeypatch):
    """세션 제공자가 없으면(mangru 를 끈 설치) 배지는 링크 없이 id8 만 보인다 — 예전엔
    없는 화면으로 가는 404 링크가 될 자리였다."""
    no_sessions(monkeypatch)
    conn = tracker.connect()
    iid = tracker.create(conn, title="제공자 없음", src=("session", "직접", "9b8aebbc"), size="M")
    conn.close()
    html = _detail(iid)
    assert "/ai/s/" not in html
    assert "9b8aebbc" in html


# ── 목록 사각 점 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind,dot", [
    ("session", True), ("direct", True),
    ("web", False), ("cli", False), ("batch", False),
    ("ingest", False), ("child", False),
])
def test_list_marks_only_http_less_paths(kind, dot):
    conn = tracker.connect()
    tracker.create(conn, title=f"행 {kind}", src=(kind, "d", ""), size="M")
    conn.close()
    html = issues.render_issues_page("tok")
    assert ('class="srcdot"' in html) is dot


def test_list_does_not_mark_old_rows():
    """옛 행은 사각이 아니라 **모르는 것**이다 — 점을 찍으면 554건이 전부
    경고로 보여 진짜 사각이 묻힌다."""
    conn = tracker.connect()
    iid = tracker.create(conn, title="옛 행", src=("web", "", ""), size="M")
    conn.execute("UPDATE issue SET src_kind='' WHERE id=?", (iid,))
    conn.commit()
    conn.close()
    assert 'class="srcdot"' not in issues.render_issues_page("tok")


def test_blind_set_matches_the_comment():
    """`SRC_BLIND` 는 SRC_KINDS 의 부분집합이고 정상 경로를 안 담는다."""
    assert set(tracker.SRC_BLIND) <= set(tracker.SRC_KINDS)
    assert set(tracker.SRC_BLIND) == {"session", "direct"}
    assert set(tracker.SRC_LABEL) == set(tracker.SRC_KINDS)


# ── 로그 출처(단계 7) ───────────────────────────────────────────────────

def test_log_row_records_its_source():
    """`issue_log` 에는 행위자 칸이 **전혀** 없었다 — 사람이 화면에서 친 로그와
    세션이 `bin/issue-log` 로 남긴 로그가 DB 에서 구분되지 않았다."""
    conn = tracker.connect()
    iid = tracker.create(conn, title="로그 출처", src=("web", "", ""), size="M")
    tracker.set_src("web", "POST /issues/N/log")
    tracker.add_log(conn, iid, "사람이 친 줄")
    tracker.clear_src()
    tracker.add_log(conn, iid, "세션이 남긴 줄", src=("session", "bin/issue-log", "9b8aebbc"))
    rows = {r["text"]: r for r in tracker.logs(conn, iid)}
    conn.close()
    assert rows["사람이 친 줄"]["src_kind"] == "web"
    assert rows["세션이 남긴 줄"]["src_kind"] == "session"
    assert rows["세션이 남긴 줄"]["src_session"] == "9b8aebbc"


def test_log_src_never_empty():
    """빈 `src_kind` 로 **새** 로그 줄이 들어오는 길은 없다 — `create` 와 같은
    계약이다(빈 값이면 화면의 사각 표시가 읽을 것이 없다)."""
    conn = tracker.connect()
    iid = tracker.create(conn, title="빈 출처 금지", src=("web", "", ""), size="M")
    tracker.clear_src()
    tracker.add_log(conn, iid, "유도만으로 남긴 줄")
    got = tracker.logs(conn, iid)[0]["src_kind"]
    conn.close()
    assert got in tracker.SRC_KINDS and got


def test_log_badge_marks_blind_paths_only():
    conn = tracker.connect()
    iid = tracker.create(conn, title="배지", src=("web", "", ""), size="M")
    tracker.add_log(conn, iid, "정상 경로", src=("web", "폼", ""))
    tracker.add_log(conn, iid, "사각 경로", src=("session", "직접", "deadbeef"))
    conn.close()
    html = _detail(iid)
    assert html.count('class="logsrc"') == 2
    assert html.count('class="srcdot"') == 1, "경고 글리프는 사각 줄에만"
    assert "deadbeef" in html


def test_old_log_rows_get_no_badge():
    """로그는 이슈보다 훨씬 많다 — 모르는 줄마다 '미상' 을 달면 카드가 그
    말로 덮인다(머리 카드와 일부러 다르게 군다)."""
    conn = tracker.connect()
    iid = tracker.create(conn, title="옛 로그", src=("web", "", ""), size="M")
    lid = tracker.add_log(conn, iid, "옛날 줄")
    conn.execute("UPDATE issue_log SET src_kind='',src_detail='',src_session=''"
                 " WHERE id=?", (lid,))
    conn.commit()
    conn.close()
    html = _detail(iid)
    assert "옛날 줄" in html
    assert 'class="logsrc"' not in html
