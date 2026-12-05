"""`/git/<repo>/<rev>` 커밋·범위 뷰(이슈 #331).

지키는 것 셋. ① rev 가 규약 밖이면 git 을 **아예 부르지 않는다**(옵션 주입
표면은 인자 검증 이전에 닫힌다). ② repo 는 레지스트리 키만 — 경로가 입력에서
오지 않는다. ③ 예산을 넘기면 자르되 **잘랐다고 말한다**.
"""
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
import gitlog  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402

# code-server 링크를 재는 파일 — 사이트 설정 없는 스위트(이슈 #1050)에서 주소를 세운다.
pytestmark = pytest.mark.usefixtures("code_server_base")

_ENV = {**os.environ, "GIT_AUTHOR_NAME": "tester", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "tester", "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def _g(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          capture_output=True, text=True, env=_ENV).stdout.strip()


def _commit(path, msg, **files):
    for name, text in files.items():
        (path / name).write_text(text)
    _g(path, "add", "-A")
    _g(path, "commit", "-q", "-m", msg)
    return _g(path, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """main 에 2커밋. 반환: (경로, [sha1, sha2])."""
    path = tmp_path / "repo"
    path.mkdir()
    _g(path, "init", "-q", "-b", "main")
    s1 = _commit(path, "[#12,#13] first", **{"a.txt": "one\n"})
    s2 = _commit(path, "second", **{"a.txt": "one\ntwo\n", "b.txt": "b\n"})
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(path))
    return path, [s1, s2]


BAD_REVS = ["", "-rf", "--output=x", "HEAD;ls", "a..b..c", "@{u}", "a b",
            "x" * 121, "../..", "HEAD:a.txt", "브랜치"]


def _forbid_git(monkeypatch):
    def boom(*a, **k):
        raise AssertionError(f"git 이 호출됐다: {a[0] if a else k}")
    monkeypatch.setattr(gitlog.subprocess, "run", boom)


@pytest.mark.parametrize("rev", BAD_REVS)
def test_bad_rev_never_calls_git(rev, repo, monkeypatch):
    _forbid_git(monkeypatch)
    code, body = gitlog.render_page("edge", rev)
    assert code == 404
    assert "허용되지 않는 rev" in body


def test_unknown_repo_key_is_404_without_git(repo, monkeypatch):
    _forbid_git(monkeypatch)
    code, body = gitlog.render_page("nope", "HEAD")
    assert code == 404 and "저장소 없음" in body


def test_unresolvable_rev_is_404(repo):
    code, body = gitlog.render_page("edge", "no-such-branch")
    assert code == 404 and "해석 안 됨" in body


def test_split_range():
    assert gitlog.split_range("a..b") == ("a", "b", "..")
    assert gitlog.split_range("a...b") == ("a", "b", "...")
    assert gitlog.split_range("abc") is None


def test_git_timeout_becomes_giterror_not_404(repo, monkeypatch):
    def boom(*a, **k):
        raise subprocess.TimeoutExpired(cmd="git", timeout=1)
    monkeypatch.setattr(gitlog.subprocess, "run", boom)
    with pytest.raises(gitlog.GitError) as ei:
        gitlog._git(str(repo[0]), "log")
    assert "안 끝났다" in str(ei.value)
    # resolve 도 타임아웃을 부재(404)로 뭉개지 않는다 — 화면은 "조회 실패"
    with pytest.raises(gitlog.GitError):
        gitlog.resolve(str(repo[0]), "main")


def test_single_commit_view(repo):
    path, (s1, s2) = repo
    code, body = gitlog.render_page("edge", s2)
    assert code == 200
    assert "second" in body and "tester" in body
    assert s2[:8] in body and f'title="{s2}' in body
    assert "a.txt" in body and "b.txt" in body
    assert 'class="l a"' in body                     # +two, +b
    assert "+1 −0" in body
    assert "8443" in body and "folder=" in body      # code-server 그래프 링크
    assert "openFile" in body                        # 파일 열기 링크


def test_single_commit_view_has_github_secondary_link(repo):
    """spec 3e.2 — 알려진 저장소(`GH_TO_KEY` 역방향)면 code-server 그래프
    옆에 GitHub permalink 도 함께 뜬다."""
    path, (s1, s2) = repo
    _, body = gitlog.render_page("edge", s2)
    assert f"github.com/inswave/EdgeSquare/commit/{s2}" in body


def test_issue_prefix_links_only_existing(repo):
    """커밋 제목의 이슈 참조는 **실존하는 번호만** 링크된다(이슈 #715).

    `known_of` 는 tracker 를 아는 호출부(console)가 넣는 확인 함수다. 여기선
    "12 만 있다" 고 답하게 해, 폐기된 13 이 링크에서 빠지는지 직접 잰다 —
    커밋 제목은 이력이라 안 고치므로 없는 이슈 번호가 그대로 남아 있다."""
    path, (s1, _) = repo
    _, body = gitlog.render_page("edge", s1, known_of=lambda ids: {12})
    assert 'href="/issues/12"' in body
    assert 'href="/issues/13"' not in body
    assert "#13" in body                    # 링크만 빠지고 글자는 남는다


def test_git_route_checks_issues_against_the_tracker(repo):
    """라우트를 지나가며 — 콘솔이 확인 함수를 실제로 넣는지 잰다.

    렌더 함수를 직접 부르는 그물은 `do_GET` 의 배선을 한 줄도 안 지나 인자가
    빠져도 초록이다(`helpers.LiveConsole` 주석과 같은 이유)."""
    path, _shas = repo
    conn = tracker.connect()
    try:
        n = tracker.create(conn, "실존 이슈", size="M")
    finally:
        conn.close()
    gone = n + 9999                          # 만든 적 없는 번호
    s = _commit(path, f"[#{n},#{gone}] 링크", **{"c.txt": "c\n"})
    with LiveConsole() as c:
        code, body = c.get(f"/git/edge/{s}")
    assert code == 200
    assert f'href="/issues/{n}"' in body
    assert f'href="/issues/{gone}"' not in body


def test_short_sha_and_branch_resolve(repo):
    path, (s1, s2) = repo
    assert gitlog.render_page("edge", s2[:8])[0] == 200
    assert gitlog.render_page("edge", "main")[0] == 200


def test_merge_commit_shows_branch_side_only(repo):
    path, (s1, s2) = repo
    _g(path, "checkout", "-q", "-b", "feat")
    _commit(path, "feat work", **{"c.txt": "c\n"})
    _g(path, "checkout", "-q", "main")
    _commit(path, "main moves", **{"d.txt": "d\n"})
    _g(path, "merge", "-q", "--no-ff", "-m", "merge feat", "feat")
    m = _g(path, "rev-parse", "HEAD")
    code, body = gitlog.render_page("edge", m)
    assert code == 200 and "머지 커밋" in body
    assert "c.txt" in body and "d.txt" not in body   # base(main) 대비 = 브랜치 쪽만


def test_root_commit_renders(repo):
    path, (s1, _) = repo
    code, body = gitlog.render_page("edge", s1)
    assert code == 200 and "a.txt" in body and 'class="l a"' in body


def test_file_budget_truncates_and_says_so(repo, monkeypatch):
    path, _ = repo
    big = "".join(f"line {i}\n" for i in range(700))
    s = _commit(path, "big", **{"big.txt": big})
    _, body = gitlog.render_page("edge", s)
    assert "잘림" in body
    # render_diff 의 shown 은 hunk 줄(`l h`)도 센다 — 추가 줄은 예산보다 조금 적다
    assert 590 <= body.count('class="l a"') <= gitlog.dr.MAX_FILE_LINES < 700


def test_max_files_caps_list_and_diff_cards(repo, monkeypatch):
    """3,864 파일 머지 커밋 실측(7.9MB·3,401 개 "본문 생략" 카드) 재현 —
    `MAX_FILES` 를 작게 줄이면 파일 카드·diff 카드 둘 다 잘려야 한다."""
    path, _ = repo
    monkeypatch.setattr(gitlog, "MAX_FILES", 2)
    s = _commit(path, "four files", **{f"f{i}.txt": f"{i}\n" for i in range(4)})
    _, body = gitlog.render_page("edge", s)
    assert "2+" in body
    assert "상한 2까지 표시" in body
    assert "f0.txt" in body and "f1.txt" in body
    assert "f2.txt" not in body and "f3.txt" not in body


def test_total_budget_collapses_omitted_files_into_one_line(repo, monkeypatch):
    """전체 예산을 넘겨 본문을 아예 안 읽은 파일은 카드 하나씩이 아니라
    꼬리 한 줄로 접힌다 — fold 카드 수가 파일 수보다 적어야 한다."""
    path, _ = repo
    monkeypatch.setattr(gitlog.dr, "MAX_TOTAL_LINES", 3)
    s = _commit(path, "three files", **{"g0.txt": "a\nb\n", "g1.txt": "c\nd\n",
                                        "g2.txt": "e\nf\n"})
    _, body = gitlog.render_page("edge", s)
    assert body.count("그 외") == 1
    assert body.count('id="f-') < 3


def test_rename_gets_R_status(repo):
    path, _ = repo
    _g(path, "mv", "b.txt", "bb.txt")
    s = _commit(path, "rename")
    _, body = gitlog.render_page("edge", s)
    assert "bb.txt" in body and ">R<" in body


def test_pure_rename_has_no_content_diff(repo):
    """옛 경로를 잃으면 순수 리네임(내용 불변)이 git diff 에서 리네임 짝을
    못 찾아 신규 파일 전체 추가로 렌더된다 — 파일 표는 +0 −0 인데 diff
    카드엔 초록 줄이 뜨는 모순(독립 리뷰 Important). 옛 경로를 pathspec 에
    함께 주면 git 이 `rename from/to` 로 내고 +/- 줄이 없다."""
    path, _ = repo
    _g(path, "mv", "b.txt", "bb.txt")
    s = _commit(path, "pure rename")
    _, body = gitlog.render_page("edge", s)
    start = body.index('id="f-bb.txt"')
    card = body[start:start + 2000]
    assert "rename from" in card
    assert 'class="l a"' not in card and 'class="l d"' not in card


def test_diff_css_present():
    import ui
    assert ".l.a{" in ui.CSS and ".l.d{" in ui.CSS and ".f>.tgl:checked~.fc" in ui.CSS


def test_range_view_lists_commits_and_union_of_files(repo):
    path, (s1, s2) = repo
    s3 = _commit(path, "third", **{"c.txt": "c\n"})
    for rev in (f"{s1}..{s3}", f"{s1}...{s3}", f"{s1[:8]}..main"):
        code, body = gitlog.render_page("edge", rev)
        assert code == 200, rev
        assert "second" in body and "third" in body
        assert f'href="/git/edge/{s1}"' not in body  # s1 not in range
        assert f'href="/git/edge/{s2}"' in body and f'href="/git/edge/{s3}"' in body
        assert "b.txt" in body and "c.txt" in body
        assert "커밋 2건" in body


def test_range_with_unknown_end_is_404(repo):
    path, (s1, _) = repo
    code, body = gitlog.render_page("edge", f"{s1}..nope")
    assert code == 404 and "해석 안 됨" in body


def test_range_commit_cap_says_more(repo, monkeypatch):
    path, (s1, _) = repo
    monkeypatch.setattr(gitlog, "LOG_MAX", 3)
    for i in range(5):
        _commit(path, f"c{i}", **{f"f{i}.txt": "x\n"})
    _, body = gitlog.render_page("edge", f"{s1}..main")
    assert "3+" in body and "3까지 표시" in body


def test_route_roundtrip(repo):
    from helpers import LiveConsole
    path, (s1, s2) = repo
    with LiveConsole() as c:
        st, body = c.get(f"/git/edge/{s2}")
        assert st == 200 and "second" in body
        st, body = c.get(f"/git/edge/{s1}..{s2}")
        assert st == 200 and "커밋 1건" in body
        st, body = c.get("/git/edge/-rf")
        assert st == 404
        st, body = c.get("/git/nope/HEAD")
        assert st == 404
        st, body = c.get("/git/edge/feature%2Fx")     # 인코딩된 '/' 도 rev 로
        assert st == 404 and "해석 안 됨" in body


def test_issue_commit_card_prefers_console_view():
    import commits
    rows = [{"sha": "a" * 40, "subject": "s", "gh_repo": "inswave/EdgeSquare", "source": "merge"},
            {"sha": "b" * 40, "subject": "t", "gh_repo": "", "source": "cli"},
            {"sha": "c" * 40, "subject": "u", "gh_repo": "other/repo", "source": "cli"}]
    html_ = commits.render_card(rows)
    assert f'href="/git/edge/{"a" * 40}"' in html_
    assert "github.com/inswave/EdgeSquare/commit/" in html_      # 보조 링크 유지
    assert f'/git/edge/{"b" * 40}' not in html_ and f'/git/' + "c" * 8 not in html_


def test_merge_queue_merged_row_links_sha():
    import merge_queue
    row = {"id": 1, "state": "merged", "branch": "feat", "base": "develop", "repo": "edge",
           "issue_id": 7, "created": "2026-09-04T10:00:00+09:00", "green": "esq-test",
           "detail": "0123456789abcdef0123456789abcdef01234567 --no-ff 머지"}
    html_ = merge_queue._req_detail("tok", row)
    assert 'href="/git/edge/0123456789abcdef0123456789abcdef01234567"' in html_
    row["detail"] = "타임아웃 — 사유"
    assert "/git/edge/" not in merge_queue._req_detail("tok", row)
    # `SHA_RE.match` 는 `$` 가 끝 개행 앞에서도 매칭돼 sha 뒤 개행을 통과시킨다
    # — `fullmatch` 로 막는다(독립 리뷰 Minor).
    row["detail"] = "0123456789abcdef0123456789abcdef01234567\n"
    assert "/git/edge/" not in merge_queue._req_detail("tok", row)


def test_dr_none_raises_giterror_with_diff_report_in_message(repo, monkeypatch):
    """diff-report 가 없는 머신에서도 뷰는 죽되(GitError), 형식이 맞는 sha
    요청은 git 을 부르기 전에 이 사유로 걸려야 한다 — 콘솔은 그대로
    '커밋 조회 실패: …' 로 보여준다(호출부 except Exception, console.py)."""
    path, (s1, _) = repo
    monkeypatch.setattr(gitlog, "dr", None)
    with pytest.raises(gitlog.GitError) as ei:
        gitlog.render_page("edge", s1)
    assert "diff-report" in str(ei.value)


def test_dr_none_bad_rev_still_404_without_git(repo, monkeypatch):
    """dr 부재와 무관하게 형식 밖 rev 는 그대로 404 — git 도 안 부른다."""
    monkeypatch.setattr(gitlog, "dr", None)
    _forbid_git(monkeypatch)
    code, body = gitlog.render_page("edge", "-rf")
    assert code == 404
    assert "허용되지 않는 rev" in body


def test_dr_none_entry_links_still_render(monkeypatch):
    """`commits.py`·`merge_queue.py` 는 `gitlog` 를 import 만 하지 렌더는 안
    부른다 — dr 이 없어도 이 두 입구의 `/git/...` 링크는 그대로 산다(머지
    워커가 diff-report 없는 머신에서도 뜨는 이유와 같다)."""
    monkeypatch.setattr(gitlog, "dr", None)
    import commits
    import merge_queue
    html_ = commits.render_card(
        [{"sha": "a" * 40, "subject": "s", "gh_repo": "inswave/EdgeSquare",
          "source": "merge"}])
    assert f'href="/git/edge/{"a" * 40}"' in html_
    row = {"id": 1, "state": "merged", "branch": "feat", "base": "develop",
           "repo": "edge", "issue_id": 7, "created": "2026-09-04T10:00:00+09:00",
           "green": "esq-test",
           "detail": "0123456789abcdef0123456789abcdef01234567 --no-ff 머지"}
    assert 'href="/git/edge/0123456789abcdef0123456789abcdef01234567"' \
        in merge_queue._req_detail("tok", row)


def test_file_card_path_links_to_code_blob(repo):
    path, (s1, s2) = repo
    code, body = gitlog.render_page("edge", s2)
    assert f"/code/edge/{s2}/blob/a.txt" in body and f"/code/edge/{s2}/blob/b.txt" in body
    assert 'href="#f-' in body                                          # diff 앵커는 남는다


# ── 코드리뷰 라운드 2 애드덤(2026-09-05) — 살아 있는 화면의 내비 홈 ────────


def test_nav_home_is_a_registered_path():
    """`active` 가 `ui.GROUP` 밖이면 하단 탭·서브탭이 **아무것도 안 켜진다**.

    옛 값 `"/work"` 는 이슈 #354 가 접으며 `GROUP` 에서 빠졌다 — 하필
    `/git/<repo>/<rev>` 는 판정 회차 카드의 「이 회차가 만진 코드」 링크가
    닿는 곳(판단이 딛는 근거)이라, 한 홉 앞 `/ai/s/<id>` 만 고치고 여기를
    두면 근거를 따라가는 사람이 연달아 켜짐→안 켜짐을 본다."""
    import ui
    assert gitlog.NAV_HOME in ui.GROUP
    src = open(gitlog.__file__, encoding="utf-8").read()
    assert 'active="/work"' not in src, "접힌 경로를 내비 홈으로 쓰는 자리가 남았다"


def test_commit_view_lights_the_code_tab(repo):
    """커밋 뷰는 코드 읽기 화면이다 — 진입점(판정·머지 큐·이슈 카드)이 여럿
    이라 링크하는 쪽으로 정하면 임의 선택이 된다. 주제로 고른다."""
    _path, (_s1, s2) = repo
    code, body = gitlog.render_page("edge", s2)
    assert code == 200
    assert '<a class="chip on" href="/code" aria-current="page">코드</a>' in body
    assert '<a class="chip on" href="/merge" aria-current="page">머지 큐</a>' not in body


def test_range_view_lights_the_code_tab(repo):
    _path, (s1, s2) = repo
    code, body = gitlog.render_page("edge", f"{s1}..{s2}")
    assert code == 200
    assert '<a class="chip on" href="/code" aria-current="page">코드</a>' in body


def test_missing_commit_page_also_lights_the_code_tab(repo):
    """404 도 화면이다 — 막다른 길에서 내비까지 죽으면 빠져나갈 길이 없다."""
    code, body = gitlog.render_page("edge", "0" * 40)
    assert code == 404
    assert '<a class="chip on" href="/code" aria-current="page">코드</a>' in body


# ── 변경분 목록 `changed_files`(이슈 #380 Task 5) ────────────────────────

def test_changed_files_excludes_deleted(repo):
    """스냅샷엔 그 ref 의 파일만 있다 — 삭제된 경로를 rg 인자로 넘기면
    'No such file' 로 rc 2 가 되어 검색 **전체**가 죽는다. 그래서
    `--diff-filter=d` 가 이 함수의 급소다."""
    path, _shas = repo
    _commit(path, "base", **{"keep.txt": "a\n", "gone.txt": "b\n"})
    base = _g(path, "rev-parse", "HEAD")
    _g(path, "rm", "-f", "gone.txt")
    _commit(path, "work", **{"keep.txt": "a2\n", "new.txt": "c\n"})
    got = gitlog.changed_files(str(path), base, "HEAD")
    assert "new.txt" in got and "keep.txt" in got
    assert "gone.txt" not in got


def test_gh_slug_from_merge_repo_row(tmp_path):
    """GitHub 슬러그는 머지 저장소 행의 `github` 키에서 온다(이슈 #1051). 키가 빈 행은 슬러그를
    몰라 링크가 없다(fail-closed). 행은 이 테스트의 임시 DB 에 등록한 둘이다(머지 행은 등록 표만 — P2 #1155
    Task 11). 자식 프로세스 — `GH_TO_KEY` 는 import 때 정해진다."""
    import json
    import repos
    from test_config_repos import MINIMAL, _remote_with_manifest
    conn = tracker.connect()
    try:
        for key, gh in (("withgh", "org/repo"), ("nogh", "")):
            (tmp_path / key).mkdir()
            clone = _remote_with_manifest(tmp_path / key, MINIMAL)
            repos.add(conn, key, github=gh, base="develop")
            repos.bind(conn, key, "local", str(clone))
            repos.probe(conn, key)
    finally:
        conn.close()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(tmp_path / "none.toml"), WATCHDOG_PLUGINS="",
               WATCHDOG_TRACKER_DB=str(tracker.DB_PATH))
    code = "import json, gitlog; print(json.dumps([gitlog.GH_TO_KEY, gitlog.KEY_TO_GH]))"
    p = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    gh_to_key, key_to_gh = json.loads(p.stdout.strip().splitlines()[-1])
    assert gh_to_key == {"org/repo": "withgh"}
    assert key_to_gh == {"withgh": "org/repo"}
