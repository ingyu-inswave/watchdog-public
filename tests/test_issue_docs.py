"""이슈 상세 「이 판의 문서」 칸(이슈 #1331) — `issue_docs` 수집과 렌더.

축은 셋이다:
① 무엇을 문서로 세나 — 경로 규칙(`classify`), 지운 경로·나중에 지운 문서·인계 스냅샷(파일 1,000개 넘는
   커밋) 거르기, 이름 바꾸기. git 출력은 진짜 저장소로도, 손으로 만든 `-z` 출력으로도 잰다(1,000개 경계는
   파일 2천 개짜리 저장소를 세우는 대신 출력 문자열로 잰다).
② 칸이 무엇을 보이나 — 펴진 것은 최신 리포트 한 행뿐이고 나머지는 접힌 한 줄(수와 안 본 것, 이슈 #2309 판단 4),
   링크가 40자 SHA 를 담는지, 비면 안 그리는지, 사유가 있으면 0 이어도 서는지, 펴 둘 행 수, 회차, 머지 큐 입구 세 경우,
   사람 문자열 esc.
③ 이슈 상세에서 본문 카드보다 앞에 서고 옛 「결과 리포트」 단독 카드는 사라졌는지.
"""
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import commits
import config
import gitlog
import issue_docs
import issues
import tracker

SHA_A = "a" * 40
SHA_B = "b" * 40
SHA_C = "c" * 40


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                       text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _commit(repo, subject, when, write=(), remove=(), committed=None):
    """파일을 쓰고(`write`) 지운(`remove`) 커밋 하나 — 작성 시각을 박아 순서를 고정한다(`committed` 는 커밋 시각)."""
    for rel in write:
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"{subject}\n{rel}\n", encoding="utf-8")
    for rel in remove:
        _sh(repo, "rm", "-q", rel)
    _sh(repo, "add", "-A")
    env = dict(os.environ, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=committed or when)
    p = subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", subject],
                       capture_output=True, text=True, timeout=30, env=env)
    assert p.returncode == 0, p.stderr
    return _sh(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-q", "-b", "develop")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    _commit(r, "바탕", "2026-10-01T09:00:00+09:00", write=["README.md"])
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(r))
    return r


def _rec(sha, repo_key="edge"):
    """등록분 커밋 행 — `tracker.commits_for` 꼴에서 이 모듈이 읽는 칸만."""
    return {"sha": sha, "at": "", "subject": "[#9] x",
            "gh_repo": gitlog.KEY_TO_GH.get(repo_key, "")}


def _log(*entries):
    """손으로 만든 `git log -z --name-status --format=%x1e%H%x1f%aI%x1f%cI` 출력(커밋 시각은 작성 시각과 같게).
    entries = (sha, at, [(상태, 경로[, 새 경로])...])."""
    out = ""
    for sha, at, changes in entries:
        out += f"\x1e{sha}\x1f{at}\x1f{at}\x00\n"
        for ch in changes:
            out += "\x00".join(ch) + "\x00"
    return out


def _doc(path, at="2026-10-27T10:00:00+09:00", kind="문서", sha=SHA_A, new=True,
         repo="edge", merged=None, files=None):
    row = {"sha": sha, "at": at, "path": path, "kind": kind, "new": new,
           "repo": repo, "merged": merged}
    if files is not None:
        row["files"] = files
    return row


def _card(docs=(), reports=(), note="", sessions=(), merge_reqs=(), **kw):
    return issue_docs.render_card("TOK", 9, list(reports), list(docs), note,
                                  list(sessions), list(merge_reqs), **kw)


FOLD = '<details class="fold-inline"'          # 접이 — 행의 ⋯ 와 가른다(이슈 #20621)


def _sums(html):
    """접이 머리 글들 — 바깥 접이가 첫째다."""
    return [re.sub(r"<[^>]+>", "", x) for x in re.findall(r"<summary>(.*?)</summary>", html, flags=re.S)]


def _fold(html):
    """바깥 접이의 안쪽 — 리포트 행의 ⋯(`details.rowmenu`)는 접이가 아니다."""
    return html[html.index("</summary>", html.index(FOLD)):html.rindex("</details>")]


# ── ① 경로 규칙(시험 11) ─────────────────────────────────────────────────

@pytest.mark.parametrize("path,want", [
    ("docs/superpowers/specs/x.md", ("설계", None)),
    ("docs/superpowers/evidence/d/x.md", ("증적", "docs/superpowers/evidence/d")),
    ("docs/superpowers/evidence/d/sub/x.png", ("증적", "docs/superpowers/evidence/d")),
    ("evidence/top.txt", ("증적", "evidence")),
    ("specs/2026-10-27-a-mockups/a.png", None),
    ("specs/2026-10-27-a-mockups/decisions.md", ("설계", None)),   # UX 결정 기록(#1331 실행 중 결정)
    ("specs/2026-10-27-a-mockups/data.json", None),
    ("specs/2026-10-27-a-mockups/index.html", ("시안", None)),
    ("x/2026-a-mockup/p.HTM", ("시안", None)),
    ("CLAUDE.md", None),
    ("docs/CLAUDE.md", None),
    ("src/x.md", None),
    ("x/plans/p.md", ("계획", None)),
    ("x/plan/p.md", ("계획", None)),
    ("x/spec/p.md", ("설계", None)),
    ("docs/notes/n.md", ("문서", None)),
    ("Docs/Notes/n.MD", ("문서", None)),
    ("docs/notes/n.txt", None),
    ("docs/specs.md", ("문서", None)),            # 파일 이름은 폴더 조각이 아니다
])
def test_classify_table(path, want):
    assert issue_docs.classify(path) == want


# ── ① 거르기(시험 1·2·3·12) ──────────────────────────────────────────────

def test_snapshot_commit_over_1000_files_is_dropped_but_1000_stays():
    keep = [("A", "docs/notes/keep.md")] + [("A", f"src/f{i}.txt") for i in range(999)]
    drop = [("A", "docs/notes/drop.md")] + [("A", f"src/g{i}.txt") for i in range(1000)]
    assert len(keep) == 1000 and len(drop) == 1001
    rows = issue_docs._scan(_log((SHA_A, "2026-10-27T10:00:00+09:00", keep),
                                 (SHA_B, "2026-10-27T11:00:00+09:00", drop)))
    assert [r["path"] for r in rows] == ["docs/notes/keep.md"]


def test_rename_heavy_commit_counts_status_entries_not_expanded_changes():
    """이름 바꾸기 600건은 상태 항목 600 이다 — 펴 둔 길이(1,200)로 재면 정상 커밋이 잘린다."""
    ren = [("R100", "docs/notes/old.md", "docs/notes/moved.md")] + \
        [("R100", f"src/a{i}.txt", f"src/b{i}.txt") for i in range(599)]
    rows = issue_docs._scan(_log((SHA_A, "2026-10-27T10:00:00+09:00", ren)))
    assert [r["path"] for r in rows] == ["docs/notes/moved.md"]
    big = [("R100", "docs/notes/old2.md", "docs/notes/moved2.md")] + \
        [("M", f"src/c{i}.txt") for i in range(1000)]
    assert issue_docs._scan(_log((SHA_B, "2026-10-27T10:00:00+09:00", big))) == []


def test_copy_target_is_new():
    rows = issue_docs._scan(_log((SHA_A, "2026-10-27T10:00:00+09:00",
                                  [("C075", "docs/specs/a.md", "docs/specs/b.md")])))
    assert [(r["path"], r["new"]) for r in rows] == [("docs/specs/b.md", True)]


def test_same_author_second_breaks_tie_on_commit_time(repo, monkeypatch):
    """작성 시각이 같은 초인 A·D — 커밋 시각이 늦은 D 가 마지막이라 숨는다. sha 글자 순서와 무관하다."""
    t = "2026-10-27T10:00:00+09:00"
    a = _commit(repo, "[#9] 씀", t, write=["docs/notes/tie.md"], committed=t)
    d = _commit(repo, "[#9] 지움", t, remove=["docs/notes/tie.md"],
                committed="2026-10-27T10:00:05+09:00")
    assert issue_docs.collect(9, [_rec(a), _rec(d)], [], "")[0] == []
    # 출력 순서를 거꾸로 해도(넘긴 sha 순서가 바뀌어도) 같다.
    real = gitlog._run

    def reversed_order(path, *args, **kw):
        args = list(args)
        i = args.index("--")
        shas = args[i - 2:i][::-1]
        return real(path, *(args[:i - 2] + shas + args[i:]), **kw)
    monkeypatch.setattr(gitlog, "_run", reversed_order)
    monkeypatch.setattr(issue_docs, "RULES_VERSION", 999)       # 캐시를 피해 git 을 다시 친다
    assert issue_docs.collect(9, [_rec(a), _rec(d)], [], "")[0] == []


def test_korean_path_survives_git(repo):
    """`-z` 가 있는 이유 — 기본 출력은 한글 경로를 `"\355…"` 로 감싼다."""
    a = _commit(repo, "[#9] 한글", "2026-10-27T10:00:00+09:00",
                write=["docs/notes/설치 확인서.md", "evidence/2026-10-27-캡처/화면.png"])
    rows, note = issue_docs.collect(9, [_rec(a)], [], "")
    assert note == ""
    assert sorted(r["path"] for r in rows) == ["docs/notes/설치 확인서.md", "evidence/2026-10-27-캡처"]
    html = _card(rows)
    assert ">설치 확인서.md</div>" in html
    assert "/blob/docs/notes/%EC%84%A4%EC%B9%98%20%ED%99%95%EC%9D%B8%EC%84%9C.md" in html


def test_deleted_path_is_never_a_row():
    rows = issue_docs._scan(_log((SHA_A, "2026-10-27T10:00:00+09:00",
                                  [("D", "docs/notes/gone.md"), ("M", "docs/notes/kept.md")])))
    assert [r["path"] for r in rows] == ["docs/notes/kept.md"]


def test_doc_written_then_deleted_by_this_issue_is_hidden(repo):
    a = _commit(repo, "[#9] 씀", "2026-10-27T10:00:00+09:00", write=["docs/notes/tmp.md"])
    b = _commit(repo, "[#9] 지움", "2026-10-27T11:00:00+09:00", remove=["docs/notes/tmp.md"])
    rows, note = issue_docs.collect(9, [_rec(a), _rec(b)], [], "")
    assert rows == [] and note == ""
    # 지운 커밋이 이 이슈 것이 아니면(다른 이슈가 나중에 지웠다) 그대로 보인다 — 링크가 SHA 라 그 판은 열린다.
    rows, _ = issue_docs.collect(9, [_rec(a)], [], "")
    assert [r["path"] for r in rows] == ["docs/notes/tmp.md"]
    assert rows[0]["sha"] == a


def test_rename_shows_new_path_as_edit_and_add_anywhere_means_new():
    rows = issue_docs._scan(_log(
        (SHA_A, "2026-10-27T10:00:00+09:00", [("R100", "docs/notes/old.md", "docs/notes/new.md")]),
        (SHA_B, "2026-10-27T11:00:00+09:00", [("A", "docs/specs/s.md")]),
        (SHA_C, "2026-10-27T12:00:00+09:00", [("M", "docs/specs/s.md")]),
    ))
    by = {r["path"]: r for r in rows}
    assert set(by) == {"docs/notes/new.md", "docs/specs/s.md"}, "옛 경로는 보이지 않는다"
    assert by["docs/notes/new.md"]["new"] is False
    assert by["docs/specs/s.md"]["new"] is True, "A 가 하나라도 있으면 새로 씀(마지막이 M 이어도)"
    assert by["docs/specs/s.md"]["sha"] == SHA_C, "링크는 마지막으로 만진 커밋"
    html = _card([dict(by["docs/notes/new.md"], repo="edge", merged=None),
                  dict(by["docs/specs/s.md"], repo="edge", merged=None)])
    assert "고침" in html and "새로 씀" in html


def test_evidence_folder_groups_distinct_files_with_latest_commit():
    rows = issue_docs._scan(_log(
        (SHA_A, "2026-10-27T10:00:00+09:00", [("A", "evidence/2026-10-27-x/a.png"),
                                              ("A", "evidence/2026-10-27-x/b.png")]),
        (SHA_B, "2026-10-27T12:00:00+09:00", [("M", "evidence/2026-10-27-x/a.png"),
                                              ("A", "evidence/2026-10-27-x/README.md")]),
    ))
    assert len(rows) == 1
    ev = rows[0]
    assert ev["kind"] == "증적" and ev["path"] == "evidence/2026-10-27-x"
    assert ev["files"] == 3 and ev["sha"] == SHA_B


def test_collect_uses_one_git_call_per_repo_and_caches_by_sha_set(repo, monkeypatch):
    a = _commit(repo, "[#9] 씀", "2026-10-27T10:00:00+09:00", write=["docs/notes/a.md"])
    calls = []
    real = gitlog._run

    def spy(path, *args, **kw):
        calls.append(args)
        return real(path, *args, **kw)
    monkeypatch.setattr(gitlog, "_run", spy)
    issue_docs.collect(9, [_rec(a)], [], "")
    issue_docs.collect(9, [_rec(a)], [], "")
    assert len([c for c in calls if "log" in c]) == 1, "같은 sha 묶음은 캐시가 받는다"
    import cache
    names = os.listdir(cache.CACHE_DIR)
    assert any(n.startswith(f"issue-docs-v{issue_docs.RULES_VERSION}-edge-") for n in names), names


def test_unreadable_repo_folds_into_a_note_not_an_exception(tmp_path, monkeypatch):
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(tmp_path / "없는-저장소"))
    rows, note = issue_docs.collect(9, [_rec(SHA_A)], [], "")
    assert rows == []
    assert note.startswith("문서 목록이 불완전하다 — 못 읽은 저장소: ")
    assert "EdgeSquare(저장소 경로가 없다)" in note


def test_git_failure_is_not_cached_for_a_day(repo, monkeypatch):
    """실패를 하루짜리 캐시에 박으면 저장소가 돌아와도 하루 동안 「못 읽음」이다."""
    a = _commit(repo, "[#9] 씀", "2026-10-27T10:00:00+09:00", write=["docs/notes/a.md"])
    real = gitlog._run
    monkeypatch.setattr(gitlog, "_run", lambda *a_, **k: (128, "", "fatal: 깨짐"))
    _rows, note = issue_docs.collect(9, [_rec(a)], [], "")
    assert "fatal: 깨짐" in note
    monkeypatch.setattr(gitlog, "_run", real)
    rows, note = issue_docs.collect(9, [_rec(a)], [], "")
    assert note == "" and [r["path"] for r in rows] == ["docs/notes/a.md"]


def test_discover_note_is_carried_only_when_the_issue_has_commits():
    """`commits.issue_cards`·타임라인과 같은 규칙 — 커밋이 0 인 이슈마다 같은 경고를 띄우면 소음이다."""
    _rows, note = issue_docs.collect(9, [], [], "자동 수집이 불완전하다 — 못 읽은 저장소: X(y)")
    assert note == ""
    _rows, note = issue_docs.collect(9, [_rec(SHA_A, "nope")], [],
                                     "자동 수집이 불완전하다 — 못 읽은 저장소: X(y)")
    assert "X(y)" in note


def test_merged_flag_comes_from_discover_rows(repo):
    a = _commit(repo, "[#9] 씀", "2026-10-27T10:00:00+09:00", write=["docs/notes/a.md"])
    b = _commit(repo, "[#9] 또", "2026-10-27T11:00:00+09:00", write=["docs/notes/b.md"])
    found = [{"sha": a, "repo": "edge", "unmerged": False, "at": "", "subject": "[#9] 씀"},
             {"sha": b, "repo": "edge", "unmerged": True, "at": "", "subject": "[#9] 또"}]
    rows, _ = issue_docs.collect(9, [], found, "")
    by = {r["path"]: r for r in rows}
    assert by["docs/notes/a.md"]["merged"] is True
    assert by["docs/notes/b.md"]["merged"] is False
    assert [r["path"] for r in rows] == ["docs/notes/b.md", "docs/notes/a.md"], "늦은 것부터"
    rows, _ = issue_docs.collect(9, [_rec(a)], [], "")
    assert rows[0]["merged"] is None, "discover 가 못 찾은 커밋은 머지 여부를 모른다"


# ── ② 렌더 ─────────────────────────────────────────────────────────────

def test_common_and_duplicate_names_get_the_parent_folder():
    html = _card([
        _doc("specs/2026-10-27-a-mockups/index.html", kind="시안"),
        _doc("docs/a/notes/same.md"),
        _doc("docs/b/notes/same.md"),
        _doc("docs/notes/unique.md"),
    ])
    assert "2026-10-27-a-mockups/index.html</div>" in html
    assert ">notes/same.md</div>" in html
    assert ">unique.md</div>" in html


def test_link_carries_the_full_sha_even_from_a_short_recorded_sha(repo):
    a = _commit(repo, "[#9] 씀", "2026-10-27T10:00:00+09:00",
                write=["docs/superpowers/plans/p.md", "x-mockups/proto.html",
                       "evidence/2026-10-27-e/a.png"])
    rows, _ = issue_docs.collect(9, [_rec(a[:7])], [], "")
    html = _card(rows)
    assert f'/code/edge/{a}/blob/docs/superpowers/plans/p.md"' in html
    assert f'/code/edge/{a}/preview/x-mockups/proto.html"' in html
    assert f'/code/edge/{a}/tree/evidence/2026-10-27-e"' in html
    assert a[:7] + "/" not in html.replace(a, "")


def test_nothing_to_show_draws_nothing():
    assert _card() == ""


def test_note_draws_the_card_even_with_zero_rows():
    html = _card(note="문서 목록이 불완전하다 — 못 읽은 저장소: EdgeSquare(저장소 경로가 없다)")
    assert 'id="docs"' in html and "이 판의 문서" in html
    assert "<details" not in html and "커밋된 문서" not in html, "셀 것이 없으면 접이도 「0」도 없다"
    assert "warning" in html and "EdgeSquare(저장소 경로가 없다)" in html


def test_six_docs_show_five_and_fold_one():
    docs = [_doc(f"docs/notes/d{i}.md", at=f"2026-10-27T1{i}:00:00+09:00") for i in range(6)]
    html = _card(docs)
    head, outer, inner = html.split("<details")
    assert '<a class="row"' not in head and _sums(html)[0] == "커밋된 문서 6"
    assert outer.count('<a class="row"') == 5
    assert "문서 1건 더" in inner and inner.count('<a class="row"') == 1


def test_evidence_is_always_folded_and_not_counted_in_n():
    html = _card([_doc("docs/notes/a.md"),
                  _doc("evidence/2026-10-27-e", kind="증적", files=4)])
    assert "커밋된 문서 1" in html and "증적 폴더 1개" in html
    assert _sums(html) == ["커밋된 문서 1", "증적 폴더 1개"]
    ev = html[html.index("증적 폴더 1개"):]
    assert "파일 4" in ev and "2026-10-27-e" in ev


def test_only_evidence_is_named_by_its_folders():
    """문서는 없고 증적 폴더만 있으면 「커밋된 문서 0」 대신 폴더 수를 적고, 접이 안에 접이를 또 두지 않는다."""
    html = _card([_doc("evidence/2026-10-27-e", kind="증적", files=4, merged=False)])
    assert _sums(html) == ["증적 폴더 1"] and "커밋된 문서" not in html
    assert "파일 4" in _fold(html) and "EdgeSquare develop 머지 전" in _fold(html)


def test_round_label_only_with_two_or_more_rounds():
    doc = _doc("docs/notes/a.md", at="2026-10-27T20:08:17+09:00")
    one = [{"id": 1, "created": "2026-10-27T19:00:00"}]
    assert "회차" not in _card([doc], sessions=one)
    two = [{"id": 2, "created": "2026-10-27T20:00:00"}, {"id": 1, "created": "2026-10-27T19:00:00"}]
    assert "2회차" in _card([doc], sessions=two)
    early = _doc("docs/notes/b.md", at="2026-10-27T18:00:00+09:00")
    assert "회차" not in _card([early], sessions=two), "첫 회차보다 이른 행은 회차를 적지 않는다"


def test_round_uses_timeline_normalization_for_utc_times(monkeypatch):
    """`Z` 커밋 시각도 타임라인과 같은 회차에 든다 — 글자 비교면 11:30 을 15:00 앞(1회차)으로 읽는다."""
    import time
    monkeypatch.setenv("TZ", "Asia/Seoul")
    time.tzset()
    try:
        rounds = [{"id": 2, "created": "2026-10-27T15:00:00"}, {"id": 1, "created": "2026-10-27T10:00:00"}]
        html = _card([_doc("docs/notes/a.md", at="2026-10-27T11:30:00Z")], sessions=rounds)
        assert "2회차" in html and "1회차" not in html          # 11:30Z = 20:30 KST
    finally:
        monkeypatch.undo()
        time.tzset()


@pytest.mark.parametrize("state,href,word,ic", [
    ("waiting", "/merge#mq5", "승인 대기", "schedule"),
    ("running", "/merge#mq5", "진행 중", "progress_activity"),
    ("failed", "/merge#mq5", "실패", "warning"),
    ("merged", "/merge?all=1&at=5#mq5", "머지됨", "check_circle"),
    ("canceled", "/merge?all=1&at=5#mq5", "취소", "close"),
])
def test_merge_queue_entrance_links_by_state(state, href, word, ic):
    reqs = [{"id": 3, "repo": "edge", "state": "failed"}, {"id": 5, "repo": "edge", "state": state}]
    html = _card([_doc("docs/notes/a.md")], merge_reqs=reqs)
    head = html[:html.index("</div>")]
    assert f'href="{href}"' in head and f"머지 큐 5 {word}" in head and ic in head
    assert "mq3" not in html, "저장소마다 가장 최근 요청 하나"


def test_merge_queue_entrance_without_request():
    html = _card([_doc("docs/notes/a.md")])
    head = html[:html.index("</div>")]
    assert "머지 큐에 없음" in head and "/merge" not in head


def test_merge_fragment_per_repo_and_mixed_marks_rows():
    base = "EdgeSquare develop"
    assert f"{base} 반영" in _card([_doc("docs/notes/a.md", merged=True)])
    assert f"{base} 머지 전" in _card([_doc("docs/notes/a.md", merged=False)])
    mixed = _card([_doc("docs/notes/a.md", merged=True, at="2026-10-27T11:00:00+09:00"),
                   _doc("docs/notes/b.md", merged=False)])
    assert f"{base} 일부 머지 전" in mixed
    b_row = mixed[mixed.index(">b.md<"):]
    assert "<b>머지 전</b>" in b_row[:b_row.index("</a>")]
    assert "<b>머지 전</b>" not in _card([_doc("docs/notes/a.md", merged=False)])
    assert "반영" not in _card([_doc("docs/notes/a.md", merged=None)]), "모르면 조각 없음"


def test_two_repos_name_the_repo_on_each_row():
    html = _card([_doc("docs/notes/a.md", repo="edge", merged=True),
                  _doc("docs/notes/b.md", repo="claude", merged=False)])
    assert "EdgeSquare develop 반영" in html and "claude-home main 머지 전" in html
    b_row = html[html.index(">b.md<"):]
    assert "· claude-home" in b_row[:b_row.index("</a>")]
    one = _card([_doc("docs/notes/a.md", repo="edge")])
    a_row = one[one.index(">a.md<"):]
    assert "EdgeSquare" not in a_row[:a_row.index("</a>")], "저장소가 하나면 행에 적지 않는다"


_REPORTS = [{"id": 3, "title": "셋째", "created": "2026-10-27T12:00:00", "bytes": 10},
            {"id": 2, "title": "둘째", "created": "2026-10-27T11:00:00", "bytes": 10},
            {"id": 1, "title": "첫째", "created": "2026-10-27T10:00:00", "bytes": 10}]
_SEEN = "2026-10-28T00:00:00"                # 리포트가 다 나온 뒤에 연 적 있다


def test_only_the_latest_report_is_open():
    docs = [_doc(f"docs/notes/d{i}.md") for i in range(6)]
    html = _card(docs, reports=_REPORTS[:2], seen=_SEEN)
    assert "결과 리포트 2</span>" in html[:html.index("</div>")] and "이 판의 문서" not in html
    first = html[:html.index(FOLD)]
    assert "셋째" in first and "/issues/9/report/3" in first and first.count('class="row"') == 1
    assert _sums(html)[0] == "이전 리포트 1 · 커밋된 문서 6"
    fold = _fold(html)
    tag = re.search(FOLD + r"[^>]*>", html).group(0)
    assert 'data-keep-tab="docs"' in tag and " open" not in tag
    assert "data-fresh-ok" in tag, "지우기 폼이 든 접이를 펴 두어도 화면은 스스로 다시 받는다(web/fresh.js)"
    assert fold.index("둘째") < fold.index("커밋된 문서 6</div>") < fold.index("d0.md")      # 이전 리포트, 소제목, 문서 차례


def test_one_report_without_documents_has_no_fold():
    html = _card(reports=_REPORTS[:1])
    assert "결과 리포트 1</span>" in html and "커밋된 문서" not in html
    assert html.count("<details") == html.count('<details class="rowmenu"') == 1      # 접이는 없고 행의 ⋯ 만(이슈 #20621)


def test_documents_only_names_the_card_and_the_fold():
    html = _card([_doc("docs/notes/a.md"), _doc("docs/notes/b.md")])
    assert "이 판의 문서</span>" in html and "결과 리포트" not in html
    assert _sums(html) == ["커밋된 문서 2"]


@pytest.mark.parametrize("seen,tail", [
    ("2026-10-27T09:00:00", " · 안 본 것 2"), ("2026-10-27T10:30:00", " · 안 본 것 1"),
    ("2026-10-27T11:00:00", ""), (None, " · 안 본 것 2")])
def test_fold_counts_unseen_older_reports(seen, tail):
    """접힌 이전 리포트 가운데 마지막으로 연 뒤에 나온 것의 수 — 펴진 최신 리포트는 세지 않는다. 연 적 없으면 모두 안 본 것이다."""
    assert _sums(_card(reports=_REPORTS, seen=seen)) == ["이전 리포트 2" + tail]


def test_note_stays_outside_the_fold():
    html = _card([_doc("docs/notes/a.md")], note="못 읽은 저장소: X", reports=_REPORTS[:2])
    assert html.rindex("</details>") < html.index("못 읽은 저장소: X")


def test_human_strings_are_escaped():
    html = _card([_doc("docs/notes/a<b>.md")],
                 note="못 읽은 저장소: <script>x</script>")
    assert "<b>.md" not in html and "a&lt;b&gt;.md" in html
    assert "<script>x" not in html


# ── ③ 이슈 상세(시험 13) ─────────────────────────────────────────────────

def test_issue_detail_puts_the_card_above_the_body_and_absorbs_reports(monkeypatch):
    monkeypatch.setattr(commits, "discover", lambda iid: ([], ""))
    conn = tracker.connect()
    iid = tracker.create(conn, "문서 칸 이슈", size="M")
    tracker.add_report(conn, iid, "흡수된 결과", 10)
    conn.close()
    code, html = issues.render_issue_detail("T", iid, agents={})
    assert code == 200
    assert html.index('id="docs"') < html.index('class="card bodycard"')
    card = html[html.index('id="docs"'):html.index('class="card bodycard"')]
    assert "흡수된 결과" in card and "결과 리포트 1" in card
    assert "결과 리포트</span>" not in html, "옛 단독 카드는 없다"


def test_issue_detail_counts_unseen_from_before_this_view(monkeypatch):
    """상세가 넘기는 열람 시각은 이 쪽을 열기 **전** 값이다 — 그리는 일은 열람을 적지 않고, 콘솔이 응답을 만든 뒤에 적는다."""
    import next_action
    monkeypatch.setattr(commits, "discover", lambda iid: ([], ""))
    conn = tracker.connect()
    iid = tracker.create(conn, "안 본 리포트", size="M")
    for n, at in enumerate(("10:00:00", "11:00:00", "12:00:00")):
        rid = tracker.add_report(conn, iid, f"리포트 {n}", 10)
        conn.execute("UPDATE issue_report SET created=? WHERE id=?", (f"2026-10-27T{at}", rid))
    conn.commit()
    who = next_action.reader(conn)
    assert who is not None, "전제: 여는 사람이 있다"
    tracker.seen_set(conn, iid, who, "2026-10-27T10:30:00")

    def line():
        return _sums(issues.render_issue_detail("T", iid, agents={})[1].split('id="docs"', 1)[1])[0]
    assert line() == "이전 리포트 2 · 안 본 것 1"
    assert line() == "이전 리포트 2 · 안 본 것 1" and tracker.seen_get(conn, iid, who) == "2026-10-27T10:30:00"
    next_action.record_view(conn, iid)
    assert line() == "이전 리포트 2"
    conn.close()


def test_fold_heads_in_this_card_use_the_link_color():
    """결정 24 — 이 칸 안 접이 머리만 링크 색이다(셸 규칙은 회색). 크기·여백은 셸 그대로."""
    import ui
    from helpers import css_rule
    rule = css_rule(ui.CSS, ".issue-docs details.fold-inline>summary")
    assert "var(--accent)" in rule and "font-size" not in rule and "padding" not in rule


def test_only_hex_shas_reach_git(repo, monkeypatch):
    calls = []
    monkeypatch.setattr(gitlog, "_run", lambda path, *a, **k: calls.append(a) or (0, "", ""))
    issue_docs.collect(9, [_rec("--output=/tmp/x"), _rec("zz12345")], [], "")
    assert calls == [], "16진이 아닌 값은 git argv 에 오르지 않는다"
