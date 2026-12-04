"""판정 `/verdict` — 회차 단위 판정(이슈 #354).

지키는 것: ① 회차 경계는 `issue_commit.at` 이지 `recorded` 가 아니다(손으로
나중에 붙인 커밋이 남의 회차 성과로 둔갑하면 안 된다) ② 범위 diff 는 새 렌더
없이 `/git/<repo>/<a>^..<b>` 링크 하나 ③ 나란히 놓기는 기계 판정을 하지
않는다 ④ 판정 대기함은 사람이 손대야 다음이 있는 회차만 모은다 ⑤ `again` 은
`bin/issue-followup` 과 같은 계보·태그·프로젝트 승계를 탄다.
"""
import os
import re
import subprocess
import sys

import pytest

from helpers import OTHER_REPO_KEY, fake_sessions, known_other_repo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
import gitlog  # noqa: E402
import issue_file  # noqa: E402
import issue_file_view  # noqa: E402
import issue_report  # noqa: E402
import tracker  # noqa: E402
import verdict  # noqa: E402


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    p = str(tmp_path / "t.db")
    monkeypatch.setattr(tracker, "DB_PATH", p)
    c = tracker.connect(p)
    yield c
    c.close()


def _session(c, iid, created):
    c.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created,"
              " bg_id) VALUES (?,?,?,?,?)",
              (iid, f"t{created}", "", created, created[-8:]))
    c.commit()
    return c.execute("SELECT id FROM issue_session WHERE issue_id=?"
                     " ORDER BY id DESC LIMIT 1", (iid,)).fetchone()[0]


def _commit(c, iid, sha, at):
    tracker.commit_add(c, iid, sha, subject=f"s{sha}", at=at,
                       gh_repo="inswave/EdgeSquare")


# ── 회차 경계 (Task 6 Step 1) ────────────────────────────────────────────

def test_commits_split_by_session(conn):
    iid = tracker.create(conn, "이슈", size="M")
    s1 = _session(conn, iid, "2026-09-01T10:00:00+09:00")
    _commit(conn, iid, "aaaaaaa", "2026-09-01T11:00:00+09:00")
    s2 = _session(conn, iid, "2026-09-02T10:00:00+09:00")
    _commit(conn, iid, "bbbbbbb", "2026-09-02T11:00:00+09:00")
    _commit(conn, iid, "ccccccc", "2026-09-02T12:00:00+09:00")
    assert [r["sha"] for r in tracker.commits_in_session(conn, iid, s1)] == ["aaaaaaa"]
    assert [r["sha"] for r in tracker.commits_in_session(conn, iid, s2)] == [
        "bbbbbbb", "ccccccc"]


def test_commit_before_any_session_belongs_to_none(conn):
    """세션보다 먼저 기록된 커밋(사람이 손으로 붙인 것)은 어느 회차도 아니다 —
    회차 카드가 남의 일을 자기 성과로 보여 주면 판정이 거짓이 된다."""
    iid = tracker.create(conn, "이슈", size="M")
    _commit(conn, iid, "0000000", "2026-08-30T10:00:00+09:00")
    s1 = _session(conn, iid, "2026-09-01T10:00:00+09:00")
    assert tracker.commits_in_session(conn, iid, s1) == []


def test_single_round_commit_after_is_included(conn):
    """회차가 하나뿐이고 커밋이 그 뒤에 왔다 — 위 경계는 무한대라 그대로
    든다(경계 그물: 1회차 · 커밋이 회차보다 나중)."""
    iid = tracker.create(conn, "이슈", size="M")
    s1 = _session(conn, iid, "2026-09-01T10:00:00+09:00")
    _commit(conn, iid, "ddddddd", "2026-09-01T11:00:00+09:00")
    assert [r["sha"] for r in tracker.commits_in_session(conn, iid, s1)] == ["ddddddd"]


def test_range_url_single_commit_needs_no_repo(conn):
    """한 건은 범위가 아니라 그 커밋 뷰다 — 연속성 전제가 애초에 없어
    git 을 안 부른다(가짜 sha 로도 주소가 나온다)."""
    rows_one = [{"sha": "aaaaaaa", "gh_repo": "inswave/EdgeSquare"}]
    assert verdict.range_url(rows_one) == "/git/edge/aaaaaaa"


def test_range_url_many_is_verified_against_git(repo_linear):
    """연속인 회차에는 종전대로 `<first>^..<last>` 링크가 난다."""
    s1, s2, s3 = repo_linear
    rows = [{"sha": s2, "gh_repo": "inswave/EdgeSquare"},
            {"sha": s3, "gh_repo": "inswave/EdgeSquare"}]
    assert verdict.range_url(rows) == f"/git/edge/{s2}^..{s3}"


def test_range_url_unknown_repo_is_empty(conn):
    """모르는 슬러그는 링크 없음(fail-closed) — gitlog.GH_TO_KEY 의 관례."""
    assert verdict.range_url([{"sha": "aaaaaaa", "gh_repo": "who/what"}]) == ""


def test_range_url_mixed_repos_is_empty(conn, monkeypatch):
    """한 회차가 두 저장소를 만졌으면 한 범위로 못 묶는다 — 억지로 묶으면
    링크가 조용히 엉뚱한 저장소를 가리킨다. 두 슬러그 다 **아는** 것이라(혼자면 키가
    난다) 빈 값은 「모르는 저장소」가 아니라 섞임 때문이다."""
    other = known_other_repo(monkeypatch)
    assert verdict._repo_key([{"gh_repo": other}]) == OTHER_REPO_KEY
    assert verdict._repo_key([{"gh_repo": "inswave/EdgeSquare"}])
    rows = [{"sha": "aaaaaaa", "gh_repo": "inswave/EdgeSquare"},
            {"sha": "bbbbbbb", "gh_repo": other}]
    assert verdict.range_url(rows) == ""


def test_range_url_root_commit_uses_empty_tree(repo):
    """첫 커밋이 저장소 뿌리(부모 없음)면 `<first>^` 대신 git 의 빈
    트리(EMPTY_TREE)를 기준으로 쓴다(코드리뷰 Important-1) — 안 그러면
    `/git/<repo>/<first>^..<last>` 가 실재하는 커밋을 두고 404 "커밋을
    찾지 못했다"를 낸다. committed_paths 가 이미 겪은 문제와 같다."""
    s1, s2 = repo
    rows = [{"sha": s1, "gh_repo": "inswave/EdgeSquare"},
            {"sha": s2, "gh_repo": "inswave/EdgeSquare"}]
    assert verdict.range_url(rows) == f"/git/edge/{gitlog.EMPTY_TREE}..{s2}"


# ── 나란히 놓기(claimed_paths) — Task 6 Step 6 ───────────────────────────

def test_claimed_paths_extracts_dedupes_and_skips_assets():
    html = ('<p>수정: tracker.py, verdict.py, verdict.py 다시</p>'
            '<img src="shot.png"> report.css 는 리포트 자신의 자원.')
    assert verdict.claimed_paths(html) == ["tracker.py", "verdict.py"]


def test_claimed_paths_respects_limit():
    html = " ".join(f"file{i}.py" for i in range(50))
    assert len(verdict.claimed_paths(html, limit=5)) == 5


def test_claimed_paths_empty_report_is_empty_list():
    assert verdict.claimed_paths("") == []


# ── 나란히 놓기(committed_paths) — gitlog.name_status 재사용 ─────────────

_ENV = {**os.environ, "GIT_AUTHOR_NAME": "tester", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "tester", "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def _g(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          capture_output=True, text=True, env=_ENV).stdout.strip()


def _gcommit(path, msg, **files):
    for name, text in files.items():
        (path / name).write_text(text)
    _g(path, "add", "-A")
    _g(path, "commit", "-q", "-m", msg)
    return _g(path, "rev-parse", "HEAD")


@pytest.fixture
def repo_linear(tmp_path, monkeypatch):
    """main 에 3커밋 — 갈래도 머지도 없다. 회차 [c2, c3] 는 이력에서 연속이라
    `c2^..c3` 가 정확히 그 둘이다. 반환 [c1, c2, c3]."""
    path = tmp_path / "lin"
    path.mkdir()
    _g(path, "init", "-q", "-b", "main")
    c1 = _gcommit(path, "c1", **{"a.py": "1\n"})
    c2 = _gcommit(path, "c2", **{"b.py": "2\n"})
    c3 = _gcommit(path, "c3", **{"c.py": "3\n"})
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(path))
    return [c1, c2, c3]


@pytest.fixture
def repo_merge(tmp_path, monkeypatch):
    r"""**main 선병합**이 섞인 이력 — 이 저장소의 실제 관례다.

        c1 ── c2 ─────────── M ── c3     (main)
          \                 /
           s1 ── s2 ───────┘             (side)

    회차 커밋은 [c2, c3] 두 건뿐인데 `c2^..c3` 는 M·s1·s2 까지 다섯을 담는다.
    **옛 픽스처가 선형 2커밋이라 이 결함이 초록으로 지나갔다** — 머지를 하나
    넣는 것만으로 수리 전 코드가 RED 다. 반환 [c2, c3, s1, s2]."""
    path = tmp_path / "mg"
    path.mkdir()
    _g(path, "init", "-q", "-b", "main")
    _gcommit(path, "c1", **{"a.py": "1\n"})
    _g(path, "branch", "side")
    c2 = _gcommit(path, "c2", **{"b.py": "2\n"})
    _g(path, "checkout", "-q", "side")
    s1 = _gcommit(path, "s1", **{"x.py": "x\n"})
    s2 = _gcommit(path, "s2", **{"y.py": "y\n"})
    _g(path, "checkout", "-q", "main")
    _g(path, "merge", "-q", "--no-ff", "-m", "main 선병합", "side")
    c3 = _gcommit(path, "c3", **{"c.py": "3\n"})
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(path))
    return [c2, c3, s1, s2]


def test_range_url_is_empty_when_round_is_not_contiguous(repo_merge):
    """회차 밖 커밋이 섞이는 범위는 링크를 아예 안 낸다(코드리뷰 라운드 2,
    Critical-4). 라이브 사본 실측: 2건 이상인 회차 37개 중 33개가 어긋났고,
    최악은 카드가 2건이라 말하는 회차의 링크가 1143커밋·1657파일이었다.

    아무것도 안 보여 주는 편이 낫다 — spec §4.2 나란히 놓기는 리포트 신뢰가
    고르지 않아 세운 자리인데, 한쪽에 1657파일이 서면 사람은 리포트가
    축소보고했다고 읽는다."""
    c2, c3, _s1, _s2 = repo_merge
    rows = [{"sha": c2, "gh_repo": "inswave/EdgeSquare"},
            {"sha": c3, "gh_repo": "inswave/EdgeSquare"}]
    # 전제 확인 — 이 이력에서 `c2^..c3` 는 실제로 회차 밖 커밋을 담는다.
    # (수리 코드가 아니라 git 을 직접 물어본다 — 전제 확인이 수리에 기대면
    #  수리를 지운 변이가 "전제 오류"로 죽어 진짜 이유를 못 보여 준다.)
    raw = _g(config.MERGE_REPOS["edge"]["path"], "rev-list", f"{c2}^..{c3}")
    assert len(raw.splitlines()) == 5
    assert verdict.range_url(rows) == ""


def test_committed_paths_shares_the_same_gate(repo_merge):
    """링크만 막고 나란히 놓기를 열어 두면 화면이 계속 거짓말한다 — 카드는
    2건인데 "이 회차가 만진 파일" 이 옆 가지 파일까지 싣는다."""
    c2, c3, _s1, _s2 = repo_merge
    rows = [{"sha": c2, "gh_repo": "inswave/EdgeSquare"},
            {"sha": c3, "gh_repo": "inswave/EdgeSquare"}]
    assert verdict.committed_paths(rows) == []


def test_contiguous_round_still_gets_link_and_paths(repo_linear):
    """양 상태 매트릭스 — 관문이 **연속인 회차까지** 막으면 이 화면의 기능이
    통째로 죽는다(수리가 아니라 기능 삭제가 된다)."""
    _c1, c2, c3 = repo_linear
    rows = [{"sha": c2, "gh_repo": "inswave/EdgeSquare"},
            {"sha": c3, "gh_repo": "inswave/EdgeSquare"}]
    assert verdict.range_url(rows) == f"/git/edge/{c2}^..{c3}"
    assert verdict.committed_paths(rows) == ["b.py", "c.py"]


def test_round_card_falls_back_to_per_commit_cards(conn, repo_merge,
                                                   monkeypatch):
    """링크가 사라진 자리는 빈칸이 아니라 **커밋 한 건씩 카드**다 — 그
    개별 링크들은 각자 옳다(spec: 판정을 대신 내리지 않고 재료를 준다)."""
    c2, c3, _s1, _s2 = repo_merge
    iid = tracker.create(conn, "이슈", size="M")
    sid = _session(conn, iid, "2026-09-01T10:00:00+09:00")
    _commit(conn, iid, c2, "2026-09-01T11:00:00+09:00")
    _commit(conn, iid, c3, "2026-09-01T12:00:00+09:00")
    html = verdict.render_session_cards("tok", iid)
    assert f"/git/edge/{c2}^..{c3}" not in html
    assert f"/git/edge/{c2}" in html and f"/git/edge/{c3}" in html
    assert sid


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """main 에 2커밋 — 1번째가 a.py 를 만들고(**저장소의 첫 커밋, 부모 없음**),
    2번째가 a.py 는 안 건드리고 b.py 만 더한다(두 커밋의 diff 를 서로 다른
    값으로 갈라 두어야 "전체 범위" vs "한 건" 을 구분해 잴 수 있다).
    반환: [sha1, sha2]."""
    path = tmp_path / "repo"
    path.mkdir()
    _g(path, "init", "-q", "-b", "main")
    s1 = _gcommit(path, "first", **{"a.py": "one\n"})
    s2 = _gcommit(path, "second", **{"b.py": "b\n"})
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(path))
    return [s1, s2]


def test_committed_paths_returns_changed_files(repo):
    """범위 전체(첫 커밋 ~ 마지막 커밋) — 첫 커밋이 저장소의 뿌리라 부모가
    없다(EMPTY_TREE 기준 경로)."""
    s1, s2 = repo
    rows = [{"sha": s1, "gh_repo": "inswave/EdgeSquare"},
            {"sha": s2, "gh_repo": "inswave/EdgeSquare"}]
    assert verdict.committed_paths(rows) == ["a.py", "b.py"]


def test_committed_paths_single_commit(repo):
    """한 건이면 그 커밋 자신의 diff 만(부모가 있는 일반 경로) — 첫 커밋의
    a.py 는 안 나온다."""
    _s1, s2 = repo
    rows = [{"sha": s2, "gh_repo": "inswave/EdgeSquare"}]
    assert verdict.committed_paths(rows) == ["b.py"]


def test_committed_paths_unknown_repo_is_empty(repo):
    assert verdict.committed_paths(
        [{"sha": repo[0], "gh_repo": "who/what"}]) == []


def test_committed_paths_mixed_repos_is_empty(repo, monkeypatch):
    """두 슬러그 다 아는 저장소다 — 빈 목록은 섞임 때문이다(range_url 과 같은 관문)."""
    s1, s2 = repo
    other = known_other_repo(monkeypatch)
    assert verdict._repo_key([{"gh_repo": other}]) == OTHER_REPO_KEY
    rows = [{"sha": s1, "gh_repo": "inswave/EdgeSquare"},
            {"sha": s2, "gh_repo": other}]
    assert verdict.committed_paths(rows) == []


def test_committed_paths_unresolvable_sha_is_empty(repo):
    """가짜 sha — git 호출은 하되 실패하면 빈 목록(fail-closed), 크래시 아님."""
    rows = [{"sha": "aaaaaaa", "gh_repo": "inswave/EdgeSquare"}]
    assert verdict.committed_paths(rows) == []


# ── 회차 카드 렌더 ────────────────────────────────────────────────────

def test_render_session_cards_empty_without_sessions(conn):
    """회차가 없으면 빈 문자열 — 호출부가 종전 리포트·커밋 카드를 그린다
    (사람이 손으로 처리한 이슈까지 가리면 안 된다)."""
    iid = tracker.create(conn, "이슈", size="M")
    assert verdict.render_session_cards("tok", iid) == ""


def test_render_session_cards_one_round(conn):
    """회차 카드는 남고 **판정 버튼은 없다** — `/verdict/<sid>` POST 라우트를
    접었으므로(console.ABSORBED) 버튼만 남기면 눌러도 아무 일이 안 난다."""
    iid = tracker.create(conn, "이슈", size="M")
    _session(conn, iid, "2026-09-02T10:00:00+09:00")
    html = verdict.render_session_cards("tok", iid)
    assert "1회차" in html
    assert 'action="/verdict/' not in html
    # 버튼 **글자**를 재는 단언이라 화면 마크업만 본다 — 증적 카드가 업로드
    # 진행률 인라인 스크립트를 달고 오면서(이슈 #477 5항) 그 안의 한국어 안내
    # ("…다시 눌러라")가 걸렸다. 스크립트는 사람이 읽는 크롬이 아니다.
    chrome = re.sub(r"<script>.*?</script>", "", html, flags=re.S)
    assert "됐다" not in chrome and "다시" not in chrome


def test_render_session_cards_shows_orphan_commit_before_first_round(conn):
    """회차보다 먼저 기록된 커밋은 어느 회차 카드에도 안 들어가지만, 화면에서
    통째로 사라지면 안 된다(별도 "회차 이전 기록" 절에 남는다)."""
    iid = tracker.create(conn, "이슈", size="M")
    _commit(conn, iid, "0000000", "2026-08-30T10:00:00+09:00")
    _session(conn, iid, "2026-09-01T10:00:00+09:00")
    html = verdict.render_session_cards("tok", iid)
    assert "회차 이전 기록" in html
    assert "0000000" in html


def test_render_session_cards_two_rounds_numbered_oldest_first(conn):
    iid = tracker.create(conn, "이슈", size="M")
    _session(conn, iid, "2026-09-01T10:00:00+09:00")
    _session(conn, iid, "2026-09-02T10:00:00+09:00")
    html = verdict.render_session_cards("tok", iid)
    assert "2회차" in html and "1회차" in html
    # 새 회차(2회차)가 먼저 그려진다 — sessions_for 가 새것부터 낸다.
    assert html.index("2회차") < html.index("1회차")


# ── 판정 대기함 (Task 7) ──────────────────────────────────────────────

def test_pending_lists_unjudged_finished_only(conn):
    iid = tracker.create(conn, "이슈", size="M")
    s1 = _session(conn, iid, "2026-09-01T10:00:00+09:00")
    s2 = _session(conn, iid, "2026-09-02T10:00:00+09:00")
    conn.execute("UPDATE issue_session SET verdict='ok', verdict_at=?"
                 " WHERE id=?", ("2026-09-01T12:00:00+09:00", s1))
    conn.commit()
    ids = [r["id"] for r in tracker.pending_verdicts(conn)]
    assert s2 in ids and s1 not in ids


def test_pending_carries_issue_title(conn):
    iid = tracker.create(conn, "제목이 여기 실려야 한다", size="M")
    _session(conn, iid, "2026-09-02T10:00:00+09:00")
    assert tracker.pending_verdicts(conn)[0]["title"] == "제목이 여기 실려야 한다"


def test_pending_excludes_ideas(conn):
    """조각을 발사하면 승격되므로 인박스 조각이 여기 뜰 일은 없다 —
    그래도 뷰로 막아 둔다(발사 실패 되돌림과 경합하는 순간이 있다)."""
    idea = tracker.create(conn, "조각", kind="idea")
    _session(conn, idea, "2026-09-02T10:00:00+09:00")
    assert tracker.pending_verdicts(conn) == []


def test_render_page_empty_state(conn):
    assert "판정을 기다리는 회차가 없다" in verdict.render_page("tok")


def test_render_page_lists_pending_round_without_form(conn):
    """`render_page` 는 라우트를 잃었지만(화면 접힘) 함수는 남겼다 — 되살릴
    때 라우트만 다시 이으면 되게. 남은 동안에도 **폼은 안 그린다**: 받을
    POST 라우트가 없다."""
    iid = tracker.create(conn, "표시될 이슈", size="M")
    _session(conn, iid, "2026-09-02T10:00:00+09:00")
    html = verdict.render_page("tok")
    assert "표시될 이슈" in html
    assert f'href="/issues/{iid}"' in html
    assert 'action="/verdict/' not in html


def test_render_page_shows_range_link_when_commits_exist(conn):
    """대기함 한 줄에서도 커밋이 있으면 코드 보기 링크가 선다 — 상세로
    들어가지 않아도 회차 규모를 가늠할 수 있어야 대기함의 존재 이유가 산다."""
    iid = tracker.create(conn, "커밋 있는 이슈", size="M")
    _session(conn, iid, "2026-09-02T10:00:00+09:00")
    _commit(conn, iid, "eeeeeee", "2026-09-02T11:00:00+09:00")
    html = verdict.render_page("tok")
    assert "/git/edge/eeeeeee" in html


# 흡수는 **정확 일치**다(`console.py` 의 `elif u.path in ABSORBED`) — 그래서
# 접힌 키의 하위 경로 중 앞에 걸리는 접두 라우트가 있는 것은 살아 있다.
# `/ai/s/<id>` 가 그것이고, `test_ai_session_detail_survives` 가 "목록만 접고
# 상세는 남긴다" 를 명시 계약으로 못 박아 뒀다.
LIVE_SUBROUTES = ("/ai/s/",)


def test_no_render_points_at_a_folded_path(monkeypatch, conn):
    """**어떤 렌더도 `console.ABSORBED` 안의 경로로 폼·링크를 내지 않는다.**

    옛 계약은 됐다·다시가 한 `.btns` 줄을 나눠 갖는지(폰 390px 넘침, 이슈
    #354 라이브 결함)였다. 화면을 접으며 그 폼이 사라졌으니 계약을 뒤집는데,
    **"버튼 라벨이 없다"로 뒤집으면 그물이 약하다**(리뷰) — `<input
    type=submit value=됐다>` · `<button formaction=...>` · `<a class=btn
    href=/verdict/123>` · 라벨만 바꾼 재도입이 전부 빠져나가고, `<a href>` 는
    `test_no_screen_links_to_a_folded_path` 도 못 잡는다(그건 `ABSORBED` **키
    정확 일치**라 `/verdict/123` 은 안 걸린다).

    그래서 지키는 것을 진짜 불변식으로 올린다 — 나가는 주소가 접힌 경로면
    무엇이든 RED. 하위 경로도 잡되 **런타임 규칙과 같은 모양**으로 내린다
    (재리뷰 R2): 정확 일치는 무조건 RED, 하위 경로는 살아 있는 접두 라우트가
    없을 때만 RED. 안 그러면 그물이 흡수 라우팅보다 엄격해져 **일부러 살려 둔
    `/ai/s/<id>` 를 문다** — 그리고 그때의 "수리" 는 `_session_line` 의 「대화」
    링크를 떼는 쪽으로 기울기 쉽다(그 docstring 이 그 링크가 있어야 하는
    이유를 길게 적어 둔 자리다).

    **픽스처가 규칙만큼 중요하다**(재리뷰 R1·R2 둘 다 픽스처 구멍이었다) —
    규칙이 옳아도 그 가지를 도는 입력을 안 주면 그물은 조용히 통과한다.
    그래서 여기서 셋을 일부러 만든다: ① `claude_sid` 가 있는 회차(→ 「대화」
    링크가 실제로 렌더돼 R2 의 면제가 **검증된다**) ② 잘림이 나는 대기함
    (`_pending` 7건 · `n=3` → `_cut_notice` 가지) ③ relay 조각.
    **렌더 셋을 다 본다** — 셋째가 하필 폼을 그리는 유일한 함수다."""
    fake_sessions(monkeypatch)   # 세션 제공자 대역 — 관제소 레인엔 개인 mangru 가 없다
    import console
    iid = tracker.create(conn, "판정 대기 이슈", size="M")
    conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid,"
                 " created, bg_id) VALUES (?,?,?,?,?)",
                 (iid, "t1", "abc-123-uuid", "2026-09-02T10:00:00+09:00", "bg1"))
    conn.commit()
    _pending(conn, 7)
    rows = [{"name": "demo", "pending": True, "question": "물음",
             "old_answer": "", "expired": False}]
    cards = verdict.render_session_cards("tok", iid)
    waitroom = verdict.render_page("tok", n=3)
    # 픽스처가 의도한 가지를 실제로 탔는지 먼저 못 박는다 — 이걸 빼면 그물이
    # "아무것도 안 그린 html" 을 보고 초록을 낸다(그게 R1·R2 의 기제였다).
    assert f"/issues/{iid}/talk#s-bg1" in cards, "「대화」 링크 미렌더"     # 대화 면 그 회차 자리(이슈 #2245)
    assert "새것부터 3건만 그렸다" in waitroom, "잘림 안내 미렌더"
    for name, html in (("회차 카드", cards), ("대기함", waitroom),
                       ("relay 조각", verdict.render_relay_fragment("tok", rows))):
        for m in re.finditer(r'(?:href|action|formaction)="(/[^"?#]*)', html):
            hit = m.group(1)
            if hit.startswith(LIVE_SUBROUTES):
                continue
            assert not any(hit == f or hit.startswith(f + "/")
                           for f in console.ABSORBED), f"{name} → {hit}"


def test_backs_holds_no_folded_path():
    """`issues.BACKS` 에 접힌 경로가 들어 있으면 `safe_back` 이 그대로
    통과시켜 `POST → 302 접힌곳 → 302 최종` 으로 두 번 튄다(리뷰 I1).

    허용목록은 **살아 있는 화면만** 든다 — 흡수처를 최종 목적지로 직행시킨
    관례를 목록 한 줄이 뒤집으면 안 된다. 실제로 `/verdict` 가 접히며 그렇게
    남았고, 위 세 그물(`href` 정규식 · SUBNAV · ABSORBED 표 자신)이 전부
    이 자리를 못 봤다."""
    import console
    import issues
    assert not (set(issues.BACKS) & set(console.ABSORBED))


def test_render_page_excludes_round_with_live_bg_id(conn):
    """살아 있는 bg_id 는 대기함에서 뺀다 — session_event 조인이 죽은
    신호라(측정: 150회차 142개 bg_id 보유, join 0행) 조회 시점 실측으로
    바꿨다. 그저 도는 중인 회차는 사람이 손댈 이유가 없다.

    수리 라운드 1 — `live_bg_ids` 는 의존성 주입이다: `verdict.py` 는
    `dispatch` 를 더는 import 하지 않고, 호출자(console.py)가
    `live_agents()` 의 8초 캐시로 구한 집합을 인자로 넘긴다. 그래서
    여기서도 `dispatch.agents` 를 monkeypatch 하는 대신 인자를 직접 준다."""
    iid = tracker.create(conn, "도는 중", size="M")
    created = "2026-09-02T10:00:00+09:00"
    _session(conn, iid, created)
    live_bg_id = created[-8:]           # _session 헬퍼가 bg_id 로 쓰는 값
    html = verdict.render_page("tok", live_bg_ids={live_bg_id})
    assert "도는 중" not in html
    # **가려진 것과 없는 것은 다르다**(재리뷰 Important). 이 단언은 원래
    # "판정을 기다리는 회차가 없다" 였다 — 즉 이 테스트가 거짓 문구를 고정
    # 하고 있었고(`test_menu.py` 의 깨진 FAB 링크와 같은 모양), 그래서
    # `_cut_notice` 의 회귀가 초록으로 지나갔다. 약화가 아니라 **진짜 계약**
    # 으로 바꾼다: 그 회차는 목록에서 빠지되, 화면은 왜 비었는지 말한다.
    assert "판정을 기다리는 회차가 없다" not in html
    assert "1건은 아직 도는 세션이라 감췄다" in html


def test_render_page_shows_round_when_bg_id_not_live(conn):
    """bg_id 가 라이브 목록에 없으면(끝났든, 물어보다 멈췄든) 보인다."""
    iid = tracker.create(conn, "끝난 회차", size="M")
    _session(conn, iid, "2026-09-02T10:00:00+09:00")
    html = verdict.render_page("tok", live_bg_ids=set())
    assert "끝난 회차" in html


def test_render_page_does_not_filter_when_liveness_check_fails(conn):
    """`live_bg_ids=None`(호출자의 라이브 조회 자체가 실패했을 때 넘기는
    값)이면 거르지 않는다 — 모르면서 숨기는 필터는 사람이 봐야 할 회차를
    조용히 지운다(과다 노출이 더 안전하다). 예외를 None 으로 옮기는 책임은
    이제 console.py(호출자) 몫이다 — verdict.py 는 기본값 자체가 None 이라
    인자를 아예 안 줘도(디폴트 인자) 같은 결과다."""
    iid = tracker.create(conn, "조회 실패해도 보인다", size="M")
    _session(conn, iid, "2026-09-02T10:00:00+09:00")
    html = verdict.render_page("tok", live_bg_ids=None)
    assert "조회 실패해도 보인다" in html


def test_render_page_default_live_bg_ids_is_none_and_does_not_filter(conn):
    """`live_bg_ids` 를 아예 안 주면(디폴트) None 과 같다 — 기존 호출부
    (인자 없이 부르는 자리)가 그대로 안전한 기본 동작을 유지한다."""
    iid = tracker.create(conn, "인자 없이도 보인다", size="M")
    _session(conn, iid, "2026-09-02T10:00:00+09:00")
    html = verdict.render_page("tok")
    assert "인자 없이도 보인다" in html


# ── relay 흡수 — "답하고 재개" 폼이 대기함으로(이슈 #354 Task 9) ─────────
#
# **코드리뷰 라운드 2, Important-4**: 이 절은 이제 `render_page` 가 아니라
# 비동기 조각(`/fragment/verdict-relay`)이 그린다 — 재료가 캐시 없는 SSH
# 왕복이라 동기로 물으면 타워가 죽었을 때 판정 화면만 5~15초 멈춘다.
# 그래서 카드 내용을 재는 자리도 조각 렌더로 옮겼다(동작은 그대로다).

def test_relay_fragment_shows_wait_form():
    html = verdict.render_relay_fragment("tok", [
        {"name": "mytrack", "question": "이 방향이 맞나?", "old_answer": ""}])
    assert "mytrack" in html
    assert "이 방향이 맞나?" in html
    assert 'action="/pending"' in html
    assert 'name="track" value="mytrack"' in html
    assert "답하고 재개" in html


def test_relay_fragment_prefills_old_answer():
    html = verdict.render_relay_fragment("tok", [
        {"name": "t", "question": "q", "old_answer": "옛 답"}])
    assert ">옛 답</textarea>" in html


def test_relay_fragment_marks_expired_track():
    html = verdict.render_relay_fragment("tok", [
        {"name": "t", "question": "q", "old_answer": "", "expired": True}])
    assert "묵은 답 만료" in html


def test_relay_fragment_escapes_name_and_question():
    """트랙 이름·질문은 relay(원격) 유래라 이스케이프가 곧 방어선이다."""
    html = verdict.render_relay_fragment("tok", [
        {"name": "<b>x</b>", "question": "<script>evil()</script>",
         "old_answer": ""}])
    assert "<script>evil()</script>" not in html
    assert "<b>x</b>" not in html
    assert "&lt;script&gt;evil()&lt;/script&gt;" in html
    assert "&lt;b&gt;x&lt;/b&gt;" in html


def test_relay_fragment_shows_error_banner():
    """조회 자체가 실패하면 조각이 배너를 낸다 — 이슈 쪽 회차는 이미 그려져
    있으므로(부분 실패를 부분으로) 페이지는 멀쩡하다."""
    html = verdict.render_relay_fragment("tok", [], err="ssh 실패: 연결 거부")
    assert "relay 트랙 상태를 못 물어봤다" in html
    assert "ssh 실패: 연결 거부" in html


def test_relay_fragment_is_empty_when_nothing_waits():
    """대기도 오류도 없으면 빈 문자열 — 로더가 자리 표시 카드를 지운다
    (`ui.FRAG_JS` 의 `el.remove()`). 빈 상자를 남기면 화면에 늘 서 있는
    '없음' 카드가 되어 정작 대기가 생겼을 때 눈에 안 들어온다."""
    assert verdict.render_relay_fragment("tok", []) == ""


def test_relay_fragment_has_a_single_root_element():
    """`ui.FRAG_JS` 는 `t.content.firstElementChild` **하나만** 집어 간다 —
    카드를 나란히 내면 둘째부터 조용히 사라진다(트랙 2건 중 1건이 증발)."""
    import re as _re
    html = verdict.render_relay_fragment("tok", [
        {"name": "t1", "question": "q1", "old_answer": ""},
        {"name": "t2", "question": "q2", "old_answer": ""}])
    assert html.startswith("<div class=\"relaywait\"")
    assert html.endswith("</div>")
    # 루트가 하나인지: 여는 태그 수와 닫는 태그 수가 균형이면서 첫 태그가
    # 마지막에 닫힌다 — 파서 없이 재려고 두 트랙 이름이 모두 든 것만 함께 본다.
    assert "t1" in html and "t2" in html
    assert len(_re.findall(r'^<div class="relaywait"', html, _re.M)) == 1


def test_verdict_page_does_not_fetch_relay_synchronously():
    """페이지 골격에는 자리 표시만 있고 SSH 재료가 없다 — 조각 경로가
    보이면 그 왕복이 페이지 렌더 밖에 있다는 뜻이다."""
    html = verdict.render_page("tok")
    assert f'data-frag="{verdict.RELAY_FRAG}"' in html
    assert "물어보고 멈춘 판" in html


def test_verdict_page_empty_message_is_scoped_to_rounds(conn):
    """조각이 아직 안 붙은 순간에도 빈 문구가 거짓이 되면 안 된다 — 이 화면이
    말하는 '없다'는 **회차**에 대한 것이고, relay 자리는 위에 따로 있다."""
    html = verdict.render_page("tok")
    assert "판정을 기다리는 회차가 없다" in html
    assert f'data-frag="{verdict.RELAY_FRAG}"' in html


# ── 판정 전이 · again 후속 · 증적 표식 (Task 8) ──────────────────────────

def test_verdict_ok_records_time(conn):
    iid = tracker.create(conn, "이슈", size="M")
    sid = _session(conn, iid, "2026-09-02T10:00:00+09:00")
    code, _, _ = verdict.handle_verdict(sid, {"verdict": ["ok"], "note": ["됐다"]})
    assert code == 302
    r = conn.execute("SELECT verdict, verdict_at, verdict_note FROM issue_session"
                     " WHERE id=?", (sid,)).fetchone()
    assert r["verdict"] == "ok" and r["verdict_at"] and r["verdict_note"] == "됐다"


def test_verdict_rejects_unknown_value(conn):
    """허용 목록 밖은 400 — 모르는 글자가 저장되면 대기함 필터가 조용히
    그 회차를 영영 숨긴다(verdict<>'' 이니까)."""
    iid = tracker.create(conn, "이슈", size="M")
    sid = _session(conn, iid, "2026-09-02T10:00:00+09:00")
    code, _, _ = verdict.handle_verdict(sid, {"verdict": ["maybe"]})
    assert code == 400
    assert conn.execute("SELECT verdict FROM issue_session WHERE id=?",
                        (sid,)).fetchone()[0] == ""


def test_verdict_unknown_session_is_400(conn):
    """없는 회차 id — 404 갈래가 없는 이 함수 계약에선 400(요청 자체가
    처리 불가)이다."""
    code, _, _ = verdict.handle_verdict(999999, {"verdict": ["ok"]})
    assert code == 400


def test_again_creates_followup_child(conn):
    """다시 = 후속 이슈 하나. 계보(parent_id)로 이어야 "왜 또 하나"가 남는다."""
    iid = tracker.create(conn, "원 이슈", size="M")
    sid = _session(conn, iid, "2026-09-02T10:00:00+09:00")
    code, _, loc = verdict.handle_verdict(
        sid, {"verdict": ["again"], "note": ["증적이 없다"]})
    assert code == 302
    kids = [dict(r) for r in conn.execute(
        "SELECT * FROM issue WHERE parent_id=?", (iid,))]
    assert len(kids) == 1
    assert "증적이 없다" in kids[0]["body"]
    assert loc == f"/issues/{kids[0]['id']}"


def test_again_sends_to_the_list_when_the_number_does_not_check_out(
        conn, monkeypatch):
    """긁은 번호가 실존 확인을 못 넘기면 목록으로 보낸다(이슈 #715 최종 리뷰).

    후속 등록은 이미 사실이라 500("못 만들었다")은 거짓말이고, 없는 상세를
    여는 것보다 목록이 낫다."""
    iid = tracker.create(conn, "원 이슈", size="M")
    sid = _session(conn, iid, "2026-09-02T10:00:00+09:00")
    monkeypatch.setattr(verdict, "_known_issue_ids", lambda ids: set())
    code, _, loc = verdict.handle_verdict(sid, {"verdict": ["again"]})
    assert code == 302 and loc == "/issues"


def test_again_followup_inherits_tags_and_project(conn):
    """again 은 tracker.create 를 직접 부르지 않고 issues.handle_handoff_api
    를 태운다 — 계보만 잇고 태그·프로젝트를 안 승계하면 후속이 프로젝트
    밖으로 떨어진다(bin/issue-followup 계약, 코드리뷰 지시사항)."""
    iid = tracker.create(conn, "원 이슈", tags="ops,batch", size="M")
    pid = tracker.project_create(conn, "p1", "프로젝트 하나")
    assert tracker.set_issue_projects(conn, iid, [pid])
    sid = _session(conn, iid, "2026-09-02T10:00:00+09:00")
    code, _, loc = verdict.handle_verdict(sid, {"verdict": ["again"]})
    assert code == 302
    nid = int(loc.rsplit("/", 1)[-1])
    kid = tracker.get(conn, nid)
    assert set(kid["tags"].split(",")) == {"ops", "batch"}
    assert pid in [p["id"] for p in tracker.projects_of_issue(conn, nid)]


def test_verdict_ok_shows_result_not_form_in_round_card(conn):
    """이미 판정된 회차는 폼이 아니라 결과 문구를 보여준다(_verdict_form
    분기) — 재판정 폼이 남아 있으면 두 번째 제출이 verdict_at 만 바꿔
    "언제 판정했나"를 거짓말하게 된다."""
    iid = tracker.create(conn, "이슈", size="M")
    sid = _session(conn, iid, "2026-09-02T10:00:00+09:00")
    verdict.handle_verdict(sid, {"verdict": ["ok"], "note": ["문제없다"]})
    html = verdict.render_session_cards("tok", iid)
    assert "판정: 됐다" in html and "문제없다" in html
    assert f'action="/verdict/{sid}"' not in html


def test_migrate_adds_issue_file_evidence_column(conn):
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(issue_file)")}
    assert "evidence" in cols


def test_upload_marks_evidence_when_checked(conn):
    iid = tracker.create(conn, "이슈", size="M")
    code, _body, loc = issue_file_view.handle_upload(
        iid, {"evidence": ["1"]},
        [{"name": "file", "filename": "a.png", "data": b"x"}])
    assert code == 200 and loc == f"/issues/{iid}"
    assert tracker.files_for(conn, iid)[0]["evidence"] == 1


def test_upload_without_checkbox_is_not_evidence(conn):
    iid = tracker.create(conn, "이슈", size="M")
    issue_file_view.handle_upload(
        iid, {}, [{"name": "file", "filename": "ref.txt", "data": b"x"}])
    assert tracker.files_for(conn, iid)[0]["evidence"] == 0


def test_render_card_marks_evidence_files(conn):
    iid = tracker.create(conn, "이슈", size="M")
    issue_file_view.handle_upload(
        iid, {"evidence": ["1"]},
        [{"name": "file", "filename": "proof.png", "data": b"x"}])
    html = issue_file_view.render_card("tok", iid, tracker.files_for(conn, iid))
    assert "증적" in html


# ── 수리 라운드 1 — 재판정 가드 (코드리뷰 Critical) ───────────────────────

def test_again_resubmit_creates_no_second_followup(conn):
    """두 번째 제출(중복 클릭·재시도·다른 탭)은 후속을 또 만들지 않는다.
    첫 제출은 정상 302 로 후속을 만들고, 즉시 이어지는 두 번째 제출은
    거절돼야 한다 — 거절 없이 통과하면 같은 회차에서 후속이 둘 생기고,
    부모 세션이 auto_next=1 이면 같은 작업에 살아 있는 세션이 두 개
    뜬다(코드리뷰 재현: 1st→#2, 2nd→#3)."""
    iid = tracker.create(conn, "원 이슈", size="M")
    sid = _session(conn, iid, "2026-09-02T10:00:00+09:00")
    code1, _, loc1 = verdict.handle_verdict(sid, {"verdict": ["again"]})
    assert code1 == 302 and loc1
    code2, body2, loc2 = verdict.handle_verdict(sid, {"verdict": ["again"]})
    assert code2 == 409 and loc2 == ""
    assert "이미 판정됐다" in body2
    kids = [dict(r) for r in conn.execute(
        "SELECT * FROM issue WHERE parent_id=?", (iid,))]
    assert len(kids) == 1          # 두 번째 제출은 후속을 하나도 안 만든다


def test_ok_resubmit_is_rejected_and_does_not_overwrite_note(conn):
    """ok 재제출은 조용한 no-op 이 아니라 거절이고, 먼저 반영된
    verdict_note 를 덮어쓰지 않는다 — 오늘 코드는 이 UPDATE 에 조건이
    없어 두 번째 제출이 조용히 첫 메모를 지운다(코드리뷰 Critical)."""
    iid = tracker.create(conn, "이슈", size="M")
    sid = _session(conn, iid, "2026-09-02T10:00:00+09:00")
    code1, _, loc1 = verdict.handle_verdict(
        sid, {"verdict": ["ok"], "note": ["첫 판정"]})
    # 귀환 경로도 접힌 `/verdict` 가 아니라 살아 있는 화면이다 — 이 파일은
    # 죽은 코드에서도 접힌 경로를 안 겨눈다(verdict.py 머리말 3항).
    assert code1 == 302 and loc1 == "/issues"
    code2, body2, loc2 = verdict.handle_verdict(
        sid, {"verdict": ["ok"], "note": ["덮어쓰기 시도"]})
    assert code2 == 409 and loc2 == ""
    assert "이미 판정됐다" in body2
    row = conn.execute("SELECT verdict_note FROM issue_session WHERE id=?",
                       (sid,)).fetchone()
    assert row["verdict_note"] == "첫 판정"


# ── 수리 라운드 1 — render_session_cards 통합 (코드리뷰 Important-2) ─────

def test_render_session_cards_full_integration_all_five_elements(conn):
    """spec §4.4 다섯 요소(리포트·범위 diff·나란히 놓기 두 목록·증적·판정
    버튼)가 실제로 한 카드에 함께 뜨는지 — 지금까지의
    render_session_cards 테스트는 리포트·증적 파일 없이 diff·판정
    버튼만 지나갔다. 리포트 본문에 파일명을 심어 나란히 놓기까지 실물로
    돌린다."""
    iid = tracker.create(conn, "이슈", size="M")
    sid = _session(conn, iid, "2026-09-02T10:00:00+09:00")
    _commit(conn, iid, "fffffff", "2026-09-02T11:00:00+09:00")
    issue_report.save(conn, iid, "결과",
                      "<html><body>수정: verdict.py, tracker.py</body></html>"
                      .encode("utf-8"))
    fid = issue_file.save(conn, iid, "test-output.txt", b"3 passed")
    conn.execute("UPDATE issue_file SET evidence=1 WHERE id=?", (fid,))
    conn.commit()
    html = verdict.render_session_cards("tok", iid)
    assert "결과" in html                                        # ① 리포트
    assert 'href="/git/edge/fffffff"' in html                     # ② 범위 diff
    assert "리포트가 말한 파일" in html and "verdict.py" in html      # ③ 나란히 놓기(리포트 쪽)
    assert "이 회차가 만진 파일" in html                             # ③ 나란히 놓기(커밋 쪽)
    assert "test-output.txt" in html and "증적" in html             # ④ 증적
    assert f'action="/verdict/{sid}"' not in html              # ⑤ 판정 버튼은 접혔다


def test_render_session_cards_shows_orphan_report_before_first_round(conn):
    """회차보다 먼저 올라온 리포트도 커밋과 같은 방식으로 "회차 이전
    기록" 절에 남는다 — 이 경로는 지금까지 커밋만 검증했다(코드리뷰
    Important-2)."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = issue_report.save(conn, iid, "손으로 붙인 리포트", b"<html></html>")
    conn.execute("UPDATE issue_report SET created=? WHERE id=?",
                ("2026-08-30T10:00:00+09:00", rid))
    conn.commit()
    _session(conn, iid, "2026-09-01T10:00:00+09:00")
    html = verdict.render_session_cards("tok", iid)
    assert "회차 이전 기록" in html
    assert "손으로 붙인 리포트" in html


# ── 코드리뷰 라운드 2(2026-09-05) — Important-1: 조용한 절단 ──────────────
#
# 라이브 실측: 판정 대기 147건 · 반환 50건 · 렌더 50건 · **잘림 안내 0**.
# `created DESC` 라 오래된 97건은 새 50건을 다 판정하기 전엔 영원히 안 보인다.
# 저장소 자신의 관례를 어긴다(`tracker.undated_open_issues` docstring —
# "잘린 건수는 호출부가 말한다(조용한 절단 금지)").


def _pending(c, n, base="2026-09-0"):
    iid = tracker.create(c, "이슈", size="M")
    for i in range(n):
        _session(c, iid, f"2026-09-01T{i // 60:02d}:{i % 60:02d}:00+09:00")
    return iid


def test_pending_verdicts_count_sees_everything_the_limit_cut(conn):
    _pending(conn, 8)
    assert len(tracker.pending_verdicts(conn, limit=3)) == 3
    assert tracker.pending_verdicts_count(conn) == 8


def test_pending_verdicts_count_excludes_fragments(conn):
    """카운트도 `issue_task` 조인이라 조각 회차는 안 센다 — 목록과 숫자가
    갈리면 "더 있다"는 안내 자체가 거짓말이 된다."""
    _pending(conn, 2)
    idea = tracker.create(conn, "조각", kind="idea")
    _session(conn, idea, "2026-09-03T10:00:00+09:00")
    assert tracker.pending_verdicts_count(conn) == 2


def test_waitroom_says_how_many_it_cut(conn):
    _pending(conn, 7)
    html = verdict.render_page("tok", n=3)
    assert "새것부터 3건만 그렸다" in html
    assert "전체 7건" in html
    # 「더 보기」 링크는 화면이 접히며 걷었다(재리뷰 R1) — 갈 곳이 없다.
    # 조용한 절단 금지의 본체는 *건수를 말하는 것*이라 위 두 줄이 계약이고,
    # 링크 부재는 `test_no_render_points_at_a_folded_path` 가 따로 진다.
    # **부분문자열로 세지 마라** — 전체 페이지에는 조각 자리표시
    # `/fragment/verdict-relay` 가 있어 `"/verdict" in html` 이 그걸 문다.
    assert 'href="/verdict' not in html


def test_waitroom_is_silent_when_nothing_was_cut(conn):
    """양 상태 매트릭스 — 안 잘렸는데 안내를 띄우면 그 줄이 곧 배경이 되어
    정말 잘렸을 때 눈에 안 들어온다(`_tray_card` 와 같은 판단)."""
    _pending(conn, 2)
    html = verdict.render_page("tok", n=50)
    assert "만 그렸다" not in html
    assert "더 보기" not in html


def test_waitroom_says_how_many_the_live_filter_hid(conn):
    """라이브 필터가 감춘 줄도 화면에서 사라진 줄이다 — 사유가 다를 뿐이라
    같이 말한다."""
    iid = tracker.create(conn, "이슈", size="M")
    s1 = _session(conn, iid, "2026-09-01T10:00:00+09:00")
    _session(conn, iid, "2026-09-02T10:00:00+09:00")
    # `_session` 은 bg_id 를 created 꼬리 8자로 만든다 — 두 회차가 같은 값이
    # 되므로 여기서 갈라 준다(필터가 한 건만 먹는 상황을 재려는 테스트다).
    conn.execute("UPDATE issue_session SET bg_id='live0001' WHERE id=?", (s1,))
    conn.commit()
    html = verdict.render_page("tok", live_bg_ids={"live0001"})
    assert "1건은 아직 도는 세션이라 감췄다" in html
    assert "판정을 기다리는 회차가 없다" not in html


def test_waitroom_never_claims_empty_while_rounds_wait(conn):
    """**라이브 필터가 받아 온 줄을 전부 가려도** 화면이 "없다"고 말하면 안
    된다(재리뷰 Important). 첫 판은 `_cut_notice` 꼬리의
    `if shown or more else ""` 가 이미 만든 문구를 버렸고, `render_page` 는
    그 길로 "판정을 기다리는 회차가 없다"를 찍었다 — 회차가 실제로
    기다리는데. I1 이 없애려던 조용한 절단이 I1 의 수리 안에서 되살아난
    모양이다.

    **희귀 경로가 아니다**: 이슈 하나에 도는 세션 하나는 1인 운영의 평범한
    모양이고, 그때 대기함은 정확히 이 상태가 된다. 기존
    `test_waitroom_says_how_many_the_live_filter_hid` 는 **부분** 가림
    (2건 중 1건)만 재서 이걸 못 잡았다."""
    iid = tracker.create(conn, "이슈", size="M")
    s1 = _session(conn, iid, "2026-09-01T10:00:00+09:00")
    s2 = _session(conn, iid, "2026-09-02T10:00:00+09:00")
    conn.execute("UPDATE issue_session SET bg_id='live0001' WHERE id=?", (s1,))
    conn.execute("UPDATE issue_session SET bg_id='live0002' WHERE id=?", (s2,))
    conn.commit()
    assert tracker.pending_verdicts_count(conn) == 2       # 전제: 대기가 있다
    html = verdict.render_page("tok", live_bg_ids={"live0001", "live0002"})
    assert "2건은 아직 도는 세션이라 감췄다" in html
    assert "판정을 기다리는 회차가 없다" not in html
    assert "판정 대기는 있지만 지금 세울 회차가 없다" in html


def test_waitroom_says_empty_only_when_it_really_is(conn):
    """양 상태 매트릭스 — 진짜로 0건이면 종전 문구 그대로여야 한다. 위
    수리가 "없다"를 영영 못 쓰게 만들면 정반대 회귀다."""
    html = verdict.render_page("tok")
    assert "판정을 기다리는 회차가 없다" in html
    assert "지금 세울 회차가 없다" not in html
    assert "감췄다" not in html


def test_cut_notice_keeps_its_words_when_everything_is_hidden():
    """격리 재현 — 잘림이 없고(`total == fetched`) 가림이 전부인 조합에서
    문구가 살아 있어야 한다. 이 조합이 정확히 위 회귀의 씨앗이었다."""
    out = verdict._cut_notice(2, 2, 2, verdict.PAGE)
    assert "2건은 아직 도는 세션이라 감췄다" in out
    assert "더 보기" not in out          # 잘린 게 없으면 「더 보기」도 없다


def test_parse_n_clamps():
    assert verdict.parse_n("") == verdict.PAGE
    assert verdict.parse_n("abc") == verdict.PAGE
    assert verdict.parse_n("0") == verdict.PAGE
    assert verdict.parse_n("-5") == verdict.PAGE
    assert verdict.parse_n("120") == 120
    assert verdict.parse_n("999999") == verdict.MAX_N
