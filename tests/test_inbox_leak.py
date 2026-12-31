"""조각(kind='idea')이 이슈 화면에 새지 않는지 — 이 판의 안전판.

새는 경로가 하나라도 있으면 인박스는 "이슈를 안 만들고 던지는 자리"라는
약속을 못 지킨다. 사용자가 인박스를 쓰는 이유가 정확히 그것이다.
"""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import issues  # noqa: E402
import search  # noqa: E402
import tracker  # noqa: E402
from helpers import hidden_row_leaks, sync_index  # noqa: E402


@pytest.fixture()
def conn(tmp_path):
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _seed(c):
    """이슈 2건 + 조각 1건. 조각은 이슈 화면 어디에도 안 나와야 한다."""
    iid = tracker.create(c, "진짜 이슈", due=tracker.today_str(), size="M")
    tracker.create(c, "또 이슈", size="M")
    idea = tracker.create(c, "머릿속 조각", kind="idea")
    assert idea, "kind='idea' 가 KINDS 에 없다"
    return iid, idea


def test_idea_hidden_from_every_list(conn):
    """조회 표는 `helpers.hidden_row_reads` 가 든다 — 일반 대화(`test_plain_leak`)와 함께 쓴다."""
    assert hidden_row_leaks(conn, "idea") == ([], [])


def test_counts_exclude_ideas(conn):
    _, _ = _seed(conn)
    # _seed() 의 "진짜 이슈"는 due 가 있다 — 날짜 없는 실이슈는 "또 이슈"
    # 하나뿐이라 기대값은 1(조각은 due 유무와 무관하게 애초에 안 세인다).
    assert tracker.undated_open_count(conn) == 1


def test_view_exists_and_tracks_alter(conn):
    """VIEW 는 `SELECT *` 라 컬럼 추가를 자동으로 따라온다 — 재생성이 필요 없다."""
    cols_t = {r["name"] for r in conn.execute("PRAGMA table_info(issue)")}
    cols_v = {d[0] for d in conn.execute("SELECT * FROM issue_task LIMIT 0").description}
    assert cols_t == cols_v


def test_view_rejects_writes(conn):
    """뷰에 쓰려 하면 sqlite 가 막는다 — 오용이 조용히 지나가지 않는다."""
    import sqlite3
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("UPDATE issue_task SET title='x' WHERE id=1")


# ── 코드리뷰 라운드 1 수리 — `JOIN issue`·비유니크 `LIMIT 1` 사각(2026-09-05) ──
# 그물의 정규식이 `FROM issue`만 보고 `JOIN issue`를 못 보던 것(A)과, `LIMIT 1`을
# 필터 컬럼과 무관하게 통째로 면제하던 것(B) — 두 사각이 겹친 자리에서 조각이
# 샜다. 아래는 그 네 가지 실제 결함 + 공급 스윕이 추가로 잡은 두 건의 재현.

def test_fragment_log_hidden_from_search():
    """조각에 붙은 결정 로그가 검색에 새면 조각 텍스트가 검색으로 노출된다
    (Critical, search.py:_logs — LEFT JOIN issue 에 WHERE 가 아예 없었다). 1단계(이슈 #1382)부터 로그는
    색인기(`indexer._tracker_docs`)가 들이고 검색은 색인을 읽는다 — 같은 계약을 검색 결과로 잰다."""
    conn = tracker.connect()               # 색인기는 기본 자리(`tracker.DB_PATH`)를 읽는다
    idea = tracker.create(conn, "머릿속 조각", kind="idea")
    tracker.add_log(conn, idea, "비밀 스니펫 델타포스나인")
    conn.close()
    sync_index(["tracker"])
    assert search.search_all("델타포스나인")["결정 로그"] == []


def test_deleted_issue_log_still_shows_fallback():
    """양 상태 매트릭스 — 조각을 걷어내는 수리가 **진짜 삭제된 이슈**의
    "(지워진 이슈)" 폴백까지 함께 죽이면 회귀다. LEFT JOIN 이 그대로 살아
    있고 조건이 `kind` 로만 갈라야 두 상태가 다 산다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "곧 지울 이슈", size="M")
    tracker.add_log(conn, iid, "레트로그레이드포스텐 문구")
    tracker.delete(conn, iid)
    conn.close()
    sync_index(["tracker"])
    hits = search.search_all("레트로그레이드포스텐")["결정 로그"]
    # 로그 행은 제목 자리가 `#N 이슈 제목` 이다(#760 G1-6) — 폴백도 거기 선다
    assert hits and "(지워진 이슈)" in hits[0]["title"]


def test_open_child_ignores_fragment(conn):
    """부모 밑에 조각만 매달려 있으면 "열린 후속"이 없어야 한다 — 있으면
    완료 드래그·닫기의 결정 승계 409 게이트가 조용히 풀린다(Important 1,
    issues._open_child — `parent_id=?` + `LIMIT 1` 은 유니크 필터가 아니다)."""
    parent = tracker.create(conn, "부모 이슈", size="M")
    tracker.create(conn, "달린 조각", kind="idea", parent_id=parent)
    assert issues._open_child(conn, parent) is None


def test_preflight_no_unsplit_for_milestone_without_children(conn, monkeypatch):
    """판수 3·자식 없는 이정표 이슈 — 발사 전 확인이 「분할안 미실행」을 세우지 않는다(이슈 #1779: 판 장부는 한 이슈에서
    판마다 머지로 잇는다). 옛 판은 여기서 분할 카드와 `/split` 링크를 냈다(그 판정의 조각 사각은 Important 1 이었다)."""
    import preflight
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    parent = tracker.create(conn, "마일스톤 이슈", size="L",
                            body=issues.apply_milestone("본문", "크기: L\n판수: 3"))
    tracker.update(conn, parent, sessions=3)
    tracker.create(conn, "달린 조각", kind="idea", parent_id=parent)
    row = tracker.get(conn, parent)
    pf = issues.preflight_kinds(row, conn)
    assert "unsplit" not in pf and issues.preflight_shown(pf) == []
    assert issues._preflight_page(parent, row, {}) == ""       # 분할 카드·「분할 실행 확인」 링크 없이 통과


def test_recent_by_title_ignores_fragment(conn):
    """제목이 같은 조각이 있으면 중복등록 가드가 그걸 "이미 등록됨"으로
    오인한다 — 빠른등록이 `tracker.create()` 를 안 부르고 "담겼다" 토스트만
    내는데 실제로는 이슈가 안 생긴다(Important 2, tracker.recent_by_title)."""
    tracker.create(conn, "겹치는 제목", size="M")  # 다른 실이슈가 있어도
    tracker.create(conn, "겹치는 제목 조각용", kind="idea")
    assert tracker.recent_by_title(conn, "겹치는 제목 조각용") is None


def test_fragment_dependency_does_not_block_forever(conn):
    """issue_dep 의 선행이 조각이면 진짜 선행이 다 끝나도 영원히 안 풀리는
    유령 차단이 된다 — 그 차단은 어느 이슈 화면에서도 안 보여서 사람이 풀
    방법이 없다(공급 스윕, tracker.open_blockers_map/unblocked_by_done)."""
    real_blocker = tracker.create(conn, "진짜 선행", size="M")
    idea_blocker = tracker.create(conn, "조각 선행", kind="idea")
    blocked = tracker.create(conn, "막힌 이슈", size="M")
    assert tracker.add_dep(conn, blocked, real_blocker) is None
    assert tracker.add_dep(conn, blocked, idea_blocker) is None
    tracker.update(conn, real_blocker, state="done")
    # 조각은 선행으로 안 친다 — 남은 미완 선행이 0 이어야 완전히 풀린다.
    assert tracker.open_blockers_map(conn, [blocked]).get(blocked, []) == []
    assert blocked in [r["id"] for r in tracker.unblocked_by_done(conn, real_blocker)]


def test_fragment_does_not_inflate_milestone_open_count(conn):
    """마일스톤에 조각이 연결돼 있으면 "미완료 연결 이슈 수"가 부풀어
    화면 숫자와 그 아래 실제 행 목록이 어긋난다(공급 스윕,
    tracker.milestone_open_counts)."""
    pid = tracker.project_create(conn, "delta-nine", "델타나인 프로젝트")
    mid = tracker.milestone_add(conn, pid, "1차", "2099-01-01")
    idea = tracker.create(conn, "조각", kind="idea")
    assert tracker.set_issue_projects(conn, idea, [pid])
    assert tracker.set_issue_milestones(conn, idea, [mid])
    assert tracker.milestone_open_counts(conn, pid).get(mid, 0) == 0


def _wd_dir():
    """이 파일 → tests → 관제소 디렉터리. 이름으로 짓지 않는다 — 발행본은 디렉터리 이름이
    `watchdog` 이 아닐 수 있다."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _leak_scan_roots():
    """그물이 훑는 뿌리 — tracker.db 를 읽는 저장소의 뿌리 **전부**.

    새 도구가 tracker.db 를 읽기 시작하면 **여기에 등재하는 것이 등재
    의무다** — 빠뜨리면 그물이 그 도구를 원리적으로 못 본다(Critical-1 이
    정확히 그 모양이었다: `tools/gmail/` 이 범위 밖이라 5분 주기 미러가
    조각을 구글 할 일로 만들었다).

    판 F(이슈 #1021)에서 구글 도구가 `plugins/google/gapi/` 로 들어와 관제소 뿌리의
    재귀 걷기 안에 들었다. 그래서 `tools/gmail` 뿌리는 뺐다 — 남은 도구(gdrive 류)는
    tracker.db 를 읽지 않는다. 발행 트리(4단계)에서도 트리 밖 경로를 보지 않는다."""
    return [_wd_dir()]


def _leak_scan_files():
    """그물이 **실제로 열어 읽는** .py 경로 목록 = 그물의 도달 범위 자체다.

    뿌리와 스캔을 테스트 본문에서 꺼내 둔 이유는 하나 — 자기 점검
    (`test_leak_net_actually_reaches_the_gapi_dir`)이 소스의 글자가 아니라
    **이 함수가 돌려주는 것**을 잴 수 있어야 하기 때문이다.

    `tests/` 는 뺀다 — 누수를 증명하려면 표를 직접 봐야 하는 자리라
    (이 파일 자신이 그렇다) 넣으면 그물이 자기를 잡는다.

    기록 디렉터리(`specs/`·`plans/`·`evidence/`)도 뺀다 — 시안 측정 스크립트처럼 DB 사본을
    한 번 재는 기록물이라 이슈 화면에 이르는 길이 아니고, 발행 트리에도 안 실린다(이슈 #1345:
    `specs/…-1346-mockups/count.py` 가 걸려 main 이 red 였다)."""
    out = []
    for root in _leak_scan_roots():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames
                           if d not in ("__pycache__", "tests", "specs", "plans", "evidence",
                                        ".claude", ".worktrees")]      # 다른 세션의 워크트리(이슈 #20536)
            out += [os.path.join(dirpath, fn) for fn in sorted(filenames)
                    if fn.endswith(".py")]
    return out


def test_no_new_raw_list_queries():
    """`FROM issue`·`JOIN issue` 를 새로 치는 목록형 지점이 생기면 RED.

    단건(유니크 필터 `WHERE id=?`)·쓰기·마이그레이션은 표를 그대로 봐야
    하므로 뺀다. 새 목록형 조회는 `issue_task` 를 봐야 한다 — 이 표를
    늘리는 것으로 예외를 만들지 마라. 늘리는 순간 이 그물은 아무것도 안
    막는다.

    **코드리뷰 라운드 1 수리(2026-09-05) — 그물 자체의 사각 둘을 닫는다.**

    (A) 원래 정규식(`FROM issue\\b`)은 `LEFT/INNER JOIN issue i ON …` 을
    영영 못 본다 — `search.py:_logs()` 의 Critical 이 정확히 이 모양에
    숨어 있었다. `FROM`·`JOIN` 둘 다 잡되 `issue_task`·`issue_log`·
    `issue_project`·`issue_session`·`issue_file`·`issue_commit` 같은
    `issue_*` 표는 `(?!_)` 로 그대로 비껴간다.

    (B) `LIMIT 1` 을 필터 컬럼과 무관하게 통째로 면제하던 것은 `WHERE id=?`
    (유니크 키) 에만 맞는 논리를 `parent_id=?`·`title=?` 같은 **비유니크**
    필터에도 잘못 씌운 것이었다 — `_open_child`·`_preflight_page` 의
    unsplit 절·`recent_by_title` 세 곳(Important 1·1·2)이 전부 이 구멍에
    숨어 있었다. 이제 유니크 필터(`WHERE id=?`/`WHERE i.id=?`)만 면제한다.

    두 사각을 닫으며 새로 걸리는 자리는 대부분 함수를 고쳐 `issue_task` 를
    보게 하면 끝난다. 뷰로는 원리적으로 표현 못 하는 유일한 자리
    (`search.py:_logs()` — 아래 `allow` 항목 참조)만 세 번째 예외로 이름을
    올렸다. **텍스트 패턴(예: SQL 문 근처에 `kind <> 'idea'` 문구가
    있으면 통과)으로 면제하지 않는다** — 코드리뷰 라운드 2(2026-09-05)가
    지적한 사각: 그런 검사는 파싱도 바인딩 확인도 없어서, 그 문구를
    **인정하는 주석**(예: `# TODO: kind <> 'idea' 체크를 아직 안 걸었다`)
    만 옆에 적어도 그물이 통과시킨다 — 실제로는 아무것도 안 거르면서.
    `allow` 는 딱 다섯 항목(이슈 #703 Task 7 로 `issue_meta_map` 이 다섯
    번째로 늘었다), 전부 이름으로 지목된 특정 함수 하나씩이라 사람이
    각각을 눈으로 감사할 수 있다 — 텍스트 패턴은 아무도 감사할 수 없다.

    **코드리뷰 라운드 2 수리(2026-09-05) — 그물의 세 번째 사각: 범위.**
    옛 스캐너는 `os.listdir(tools/watchdog)` **최상위 한 겹**만 훑었다
    (65파일). 그래서 옛 자리 `tools/gmail/gtasks_core.py`(구글 할 일 미러, 이슈 #1030 에서 걷음)가 kind 필터 없이
    `FROM issue` 를 치는 것을 **원리적으로 못 봤다** — 프로젝트 CLAUDE.md
    는 그 모듈을 관제소 구성요소로 등재하고 테스트도 여기 왓치독 스위트에
    사는데도. 그 사각에서 조각이 5분 주기로 구글 할 일에 미러됐고 라이브
    에서 실제로 발생했다(Critical-1). 이제 **tracker.db 를 읽는 저장소의
    모든 뿌리**를 재귀로 훑는다(96파일).

    `tests/` 는 뺀다 — 누수를 **증명하려면** 표를 직접 봐야 하는 자리라
    (이 파일 자신이 그렇다) 넣으면 그물이 자기를 잡는다."""
    allow = {
        # 키는 **저장소 뿌리 기준 상대경로** — 파일명만 쓰면 뿌리가 둘
        # 이상일 때 같은 이름의 다른 파일에 면제가 새어 나간다.
        ("tools/watchdog/tracker.py", "_migrate"),   # 마이그레이션은 표 자체를 본다
        ("tools/watchdog/tracker.py", "list_ideas"),  # 뷰가 가리는 바로 그 행을 읽는 유일한 의도적 표 직독자
        # 삭제된 이슈(매치 없음, i.kind IS NULL)와 조각(매치 있고
        # kind='idea')을 갈라야 하는데 issue_task 로 LEFT JOIN 하면 둘 다
        # NULL 로 뭉개져 조각이 "(지워진 이슈)" 로 라벨만 바뀐 채 계속
        # 샌다 — 뷰가 원리적으로 표현 못 하는 유일한 자리(코드리뷰 라운드
        # 1·2). 옛 자리는 `search._logs` 였고, 이슈 #1382 부터 본문 색인기의 로그
        # 원천이 같은 계약으로 들인다(검색은 색인을 읽는다). 정확성은 자체 회귀
        # 테스트(test_fragment_log_hidden_from_search·test_deleted_issue_log_still_
        # shows_fallback, `test_indexer.py::test_idea_fragment_logs_are_not_indexed`)가 지킨다.
        ("tools/watchdog/indexer.py", "_tracker_docs"),
        # 이슈 #703 Task 7 — `_titles`(recent.py)가 예전에 id 마다 부르던
        # `tracker.get`(=`SELECT * FROM issue WHERE id=?`, 이 표를 직접
        # 봄)을 배치 조회로 옮긴 것뿐이다 — 동작을 그대로 유지했다.
        # `issue_task` 로 좁히면 조각(kind='idea')이 가리키는 이벤트의
        # 제목이 사라져 처리 사건 행이 "삭제됨"으로 잘못 그려진다
        # (회귀, 수리 아님 — 컨트롤러 판정, Task 7 리뷰가 실측으로 확인).
        # **주의**: 위 `_tracker_docs` 항목과 목적이 반대다 — 그쪽은 조각을 걸러 내려고 표를 직접 보고, 이 함수는 조각을
        # 통과시키려고 직접 본다. 유추 근거로 삼지 마라. 정확성은
        # `tests/test_end_kind_render.py::test_recent_shows_fragment_
        # title_not_deleted_via_raw_issue_table` 가 지킨다(조각 사건을 실제로
        # `recent._titles` 에 넣어 제목이 사는지 직접 잰다 — `test_recent.py` 는
        # kind='idea' 를 안 씀).
        ("tools/watchdog/tracker.py", "issue_meta_map"),
        # 이슈 #1165 A9 수정 — 옮기기 묶음의 「그날 최댓값」. 목록이 아니라 번호 공간의 최댓값(MAX)이고, 조각도 같은
        # AUTOINCREMENT 번호를 먹으므로 표 전체를 봐야 팀 콘솔 새 번호가 개인 콘솔의 조각 번호와 겹치지 않는다(spec 4.2
        # 「각 번호는 한 콘솔에만 산다」). 정확성은 `test_migrate_move.py::test_export_max_stays_below_personal_space`
        # 가 지킨다 — 조각을 마지막 번호로 두고 잰다.
        ("tools/watchdog/migrate.py", "_max_issue_id"),
        # 이슈 #1478 — 사람에게 남은 할 일 목록(`human_todo`)에 이슈 제목·상태를 붙이는 LEFT JOIN. 목록의 모집단은
        # `human_todo` 행이지 이슈가 아니라 조각이 새는 길이 아니고, 뷰로 붙이면 조각 이슈의 할 일이 「지워진 이슈」로
        # 그려진다. 정확성은 `test_human_todo.py::test_todo_on_idea_issue_keeps_its_title` 가 지킨다.
        ("tools/watchdog/tracker.py", "_todo_select"),
        # 이슈 #20787 — 위 목록의 접기 재료(메뉴 숫자·낮 묶음). 모집단이 `_todo_select` 와 같아야 수가 화면과 맞는다. 정확성은
        # `test_todos_model.py::test_menu_and_digest_count_front_only` 가 지킨다.
        ("tools/watchdog/tracker.py", "open_todo_facts"),
        # 이슈 #2245 — 대화 면 도장의 이력 재료 「후속 이슈 수」(`COUNT(*)·MAX(id) … WHERE parent_id=?`). 목록이 아니라
        # 바뀜 감지용 집계이고, 흐름의 「후속 등록」 줄은 `timeline.events` 가 `tracker.chain_of`(표 직접)로 조각까지
        # 그리므로 같은 모집단을 세야 그 줄이 설 때 도장이 움직인다. 정확성은 `test_talk_routes.py` 가 지킨다.
        ("tools/watchdog/talkview.py", "_history"),
        # 이슈 #2294 판 C 작업 11 — `watchdog team leave --purge` 가 세고 지울 팀 번호대 이슈 번호 전부. 목록 화면이 아니라
        # 팀 사본 지우기의 모집단이라 뷰가 가리는 조각 꼴 행도 들어야 한다(안 그러면 지운 뒤 팀 번호대에 행이 남아 다시
        # 합류가 어긋난다). 정확성은 `test_team_refused_leave.py::test_leave_purge_drop_unsent_deletes_rows_and_files` 가
        # 조각 꼴 팀 행을 두고 잰다.
        ("tools/watchdog/teamsync.py", "_team_issue_ids"),
        # 이슈 #2413 — 머지 큐 화면이 행마다 부르던 `tracker.get`(=`SELECT * FROM issue WHERE id=?`, 표 직접)을 묶음
        # 조회로 옮긴 것뿐이다(`issue_meta_map` 과 같은 사정). 목록의 모집단은 머지 요청 행이지 이슈가 아니라 조각이
        # 새는 길이 아니다. 정확성은 `test_tracker.py::test_issue_titles_batch` 가 지킨다.
        ("tools/watchdog/tracker.py", "issue_titles"),
        # 이슈 #20104 — 팀 서버 「사람」 지우기의 막음 검사(이 아이디를 담당·작성·닫은 이로 가리키는 이슈 수). 목록이
        # 아니라 참조 무결성 집계라 조각(kind='idea')도 세야 한다 — 뷰로 세면 조각만 가리키는 사람이 지워져 아이디가
        # 허공을 가리킨다. 정확성은 `test_server_auth.py::test_delete_blockers_count_idea_fragments` 가 지킨다.
        ("tools/watchdog/server/people_srv.py", "delete_blockers"),
        # 팀원 요청의 받은 것·보낸 것 — `ask` 행이 있는 이슈만 물려 읽어 인박스 글이 낄 자리가 없다(이슈 #20494)
        ("tools/watchdog/server/asks.py", "box_rows"),
        # 이슈 #20134 판 2 — 옛 행 `from_id` 채우기 계획. 목록 화면이 아니라 채우기의 모집단이라 뷰가 가리는 조각 꼴 행도 봐야
        # 한다(처음 쪽이 조각인지 가려내는 일이 이 질의의 몫이고, 만들 때 규칙 `tracker._resolve_from` 도 표를 직접 본다).
        # 정확성은 `test_workspan_backfill.py::test_backfill_skips_parent_and_hub` 가 지킨다.
        ("tools/watchdog/workspan.py", "backfill_plan"),
        # 이슈 #20259 판 A — 옛 행 「누가 바랐나」(`asker`) 채우기. 목록 화면이 아니라 칸을 붙인 기동이 한 번 도는 채우기의
        # 모집단이고(`_migrate` 가 부른다), `create` 가 조각에도 값을 적으므로 조각 꼴 행도 채워야 한다. 정확성은
        # `test_asker.py::test_fill_covers_idea_rows` 가 지킨다.
        ("tools/watchdog/tracker.py", "fill_asker"),
        # 이슈 #20289 판 1 — 「내 요청」 「보내기 전」 묶음(`myreq.unsent`)에 이슈 제목을 붙이는 LEFT JOIN. 모집단은 보내기 전
        # 글 행이지 이슈가 아니라 조각이 새는 길이 아니고(`_todo_select` 와 같은 사정), 뷰로 붙이면 조각 이슈에 둔 글이 제목
        # 없이 그려진다. 정확성은 `test_chatsched_flow.py::test_unsent_on_idea_issue_keeps_its_title` 가 지킨다.
        ("tools/watchdog/myreq.py", "unsent"),
        # 이슈 #20152 판 2 — 한 줄 담기 되돌리기의 막음 검사(「그새 후속이 붙었나」, `parent_id=?` 한 건 있나). 목록이 아니라
        # 지워도 되는지 재는 자리라 조각 꼴 후속도 붙은 것으로 세야 한다 — 뷰로 세면 조각만 달린 이슈를 지워 조각이 없는
        # 부모를 가리킨다. 정확성은 `test_mine_add.py::test_undo_refuses_followup` 가 조각 후속을 두고 잰다.
        ("tools/watchdog/mineadd.py", "_undo"),
        # 이슈 #20434 판 2 — 바깥 도구 문의 같은 열쇠 찾기(`source=?` 한 건). 목록이 아니라 유니크 색인(`source<>''`, 부류
        # 무관)에 부딪히지 않으려는 단건 조회라 조각으로 바뀐 도구 이슈도 봐야 한다. 정확성은
        # `test_tooldoor.py::test_same_key_after_issue_became_idea` 가 지킨다.
        ("tools/watchdog/tracker.py", "row_by_source_any_kind"),
        # 이슈 #20705 — 옮긴 글의 말풍선에 받는 대화의 이름을 붙이는 조인과, 그 이름이 바뀐 것을 아는 도장. 목록이 아니라 받는 쪽 글
        # 행(`fate_row`)이 가리키는 이슈를 번호로 짚어 이름만 읽는다. 뷰로 붙이면 그 이슈가 조각으로 바뀐 글이 「다른 대화로 옮겼다」로
        # 이름을 잃는다. 정확성은 `test_sentact_view.py` 의 옮긴 글 시험이 지킨다.
        ("tools/watchdog/sentact.py", "moved_all"),
        ("tools/watchdog/sessionchat.py", "links_stamp"),
        # 이슈 #20676 판 4 — 떴다는 답은 왔는데 회차가 안 선 띄우기. 목록이 아니라 일 행(`work`)이고, 이슈 표는 지운 이슈를 빼는 데만 본다. 뷰로 좁히면
        # 인박스 글에서 띄우다 죽은 세션이 회차로 안 선다. 정확성은 `test_far_launch.py::test_인박스_글에서_띄우다_죽은_것도_회차로_세운다` 가 지킨다.
        ("tools/watchdog/tracker.py", "loose_launches"),
        # 이슈 #20676 판 7 — 부르는 쪽이 이미 고른 번호들의 태그를 한 번에 읽는다(`sessguard._Page.kind`). 목록이 아니라 번호로 짚는 읽기라, 뷰로 좁히면
        # 인박스 글을 띄울 PC 를 저장소도 조수인지도 모른 채 고른다. 정확성은 `test_pcpick.py::test_저장소_키를_한_번에_읽어도_하나씩_물은_것과_같다` 가 지킨다.
        ("tools/watchdog/tracker.py", "tags_by_issue"),
        # 이슈 #20676 판 7 — 끊기거나 빼는 PC 에서 돌던 회차. 모집단은 세션 행(`issue_session`)이고 이슈 표는 끝난 것을 빼는 데만 본다. 뷰로 좁히면
        # 대화와 인박스 글의 세션이 그 PC 에 남는다. `_lost_slot` 은 조정자의 세션 번호 하나가 다른 이슈에도 묶였는지만 본다.
        ("tools/watchdog/pcmove.py", "_issues"),
        ("tools/watchdog/pcmove.py", "_lost_slot"),
        ("tools/watchdog/pcmove.py", "_live_rounds"),
        ("tools/watchdog/pcmove.py", "leave_all"),
        # 이슈 #20676 판 8 — 사본으로 켤 때의 번호 건너뛰기. 목록이 아니라 번호 공간의 바닥이라, 조각의 결정 번호도 겹치면 안 된다.
        ("tools/watchdog/hubturn.py", "skip"),
        # 이슈 #20676 판 8 — 부르는 쪽이 이미 고른 번호 가운데 일반 대화. 하나씩 물을 때(`tracker.get`)와 같은 표를 본다.
        ("tools/watchdog/sessguard.py", "talk"),
        # 위가 고른 번호의 차례, 옮긴 뒤 못 뜬 것, 갈 PC 마다 기다리는 수 — 위와 같은 모집단이라야 화면이 옮긴다고 한 조각의 세션도 옮긴다.
        # 정확성은 `test_last_fix_move.py` 의 조각 시험 셋이 지킨다.
        ("tools/watchdog/pcmove.py", "_in_turn"),
        ("tools/watchdog/pcmove.py", "_unstarted"),
        ("tools/watchdog/pcmove.py", "_target"),
    }
    bad = []
    for path in _leak_scan_files():
        # 키는 claude-home 꼴(`tools/watchdog/…`)로 짓는다 — 관제소 트리가 어디에 풀렸든(발행본은 디렉터리
        # 하나 `watchdog/` 뿐이다) 허용 목록과 같은 키가 된다(4단계 판 A).
        rel = os.path.join("tools", "watchdog",
                           os.path.relpath(path, _wd_dir()))
        lines = open(path, encoding="utf-8").read().split("\n")
        for i, ln in enumerate(lines):
            if not re.search(r"\b(?:FROM|JOIN) issue\b(?!_)", ln):
                continue
            ctx = " ".join(lines[i:i + 3])
            if re.search(r"WHERE id=\?|WHERE i\.id=\?", ctx):
                continue                     # 단건(유니크 필터)
            owner = "(module)"
            for j in range(i, -1, -1):
                m = re.match(r"^\s*def (\w+)", lines[j])
                if m:
                    owner = m.group(1)
                    break
            if (rel, owner) in allow:
                continue
            bad.append(f"{rel}:{i + 1} {owner}()")
    assert not bad, "목록형인데 issue_task 뷰를 안 본다:\n  " + "\n  ".join(bad)


def _view_readers(view):
    """`FROM <view>`·`JOIN <view>` 를 치는 `(파일, 함수)` — 관제소 뿌리 기준 경로."""
    out = set()
    for path in _leak_scan_files():
        lines = open(path, encoding="utf-8").read().split("\n")
        for i, ln in enumerate(lines):
            if re.search(rf"\b(?:FROM|JOIN) {view}\b", ln):
                owner = next((m.group(1) for j in range(i, -1, -1) if (m := re.match(r"^\s*def (\w+)", lines[j]))), "(module)")
                out.add((os.path.relpath(path, _wd_dir()), owner))
    return out


def test_live_view_readers_are_listed():
    """둘째 창 `issue_live`(조각만 뺀다, 이슈 #20544)를 읽는 함수는 여기 까닭과 함께 올린다. 일반 대화(`kind='chat'`)까지 보이는 창이라
    화면 목록이 읽으면 대화가 이슈로 샌다 — 위 그물은 `issue` 표 직독만 잡아 이 창을 그냥 지나친다. 올려도 되는 것은 대화 자신의
    길(세션에서 번호 찾기, 알림, 사용량, 기다리던 것 깨우기, 결정 카드)뿐이고, 정확성은 `tests/test_plain_alive.py` 가 잰다."""
    allow = {
        ("tracker.py", "issues_of_session"),       # 세션 → 번호. 깨우기 가드·인계·주 이슈가 모두 여기 기댄다
        ("tracker.py", "notify_sessions"),         # 막힌 대화 세션의 알림 대상
        ("tracker.py", "closed_bg_ids"),           # 열린 대화에 걸린 세션을 「닫힌 이슈의 세션」으로 끄지 않게
        ("tracker.py", "chat_bg_ids"),              # 정리자가 턴이 끝나 막힌 대화 세션을 가린다(이슈 이름 없이 세션 번호로만)
        ("usagecalc.py", "_session_rows"),         # 대화가 쓴 토큰을 그 번호에 붙인다
        ("tracker.py", "_not_chat"),               # 대화의 사건과 할 일을 「최근 처리」·사람 할 일에서 빼려고 읽는다
        ("batch.py", "merge_waiters"),             # 머지를 기다리는 대화
        ("batch.py", "retry_missed_wakes"),        # 그 깨우기를 못 전했을 때 다시 전하기
        ("batch.py", "notice_failed_merge_waits"), # 기다리던 머지가 실패했다고 알리기
        ("batch.py", "push_waiters"),              # push 를 기다리는 대화
        ("batch.py", "_held_rows"),                # 계정 여유에 막히거나 다른 PC 를 기다리며 맡긴 대화
        ("decisions.py", "render_page"),           # 대화가 올린 결정 카드의 제목과 재개 표식
        ("settled_page.py", "groups"),             # 저녁 한 장 — 대화의 세션이 정한 것의 제목과 닫힘
        ("decisions.py", "_scope_test"),           # 기록 보기가 보는 저장소의 대화 결정을 남긴다
        ("plainlist.py", "_rows"),                 # 대화 목록 — `plain_chat` 에 든 행만 조인한다
        ("plainlist.py", "_merge_failures"),       # 대화 목록 — 머지 실패를 대화(kind='chat')만 한 번에 읽는다
        ("plainoutside.py", "_number"),            # 밖에서 연 세션이 이미 붙은 번호 — 세션 하나의 번호만 읽는다
        ("issues.py", "handle_api_relay_facts"),   # 인계하는 대화 세션의 이름 재료 — 번호 하나만 읽는다
        ("plainchat.py", "_owners"),               # 기록 없는 세션을 띄웠을 수 있는 다른 대화 — kind='chat' 만 읽는다
        ("plainchat.py", "_own_live"),             # 대화를 지울 때 다른 이슈나 대화에도 붙은 세션은 끄지 않게 — 있는지만 읽는다(이슈 #20618)
        ("share_page.py", "_issues"),              # 공유로 온 파일을 넣을 대화 고르기(이슈 #20652) — 일반 대화도 고르는 자리다
        ("talkview.py", "_card_stamp"),            # 대화 안내 칸의 도장 — 그 대화 번호 하나만 읽는다
        # 이슈 둘레(#20806) — 이슈를 만든 큰 창이 일반 대화일 수 있어 대화까지 읽는다. 목록이 아니라 한 이슈에 이어진 것을 그린다
        ("issuegraph.py", "load"),                 # 둘레와 찾기가 보는 점 전부
        ("issuegraph.py", "_mentions"),            # 바뀐 이슈의 제목과 본문에서 `#번호`
        ("issuegraph.py", "_closure"),             # 들머리 판정 — 한 이슈 밑의 것
        ("issuegraph.py", "_links"),               # 들머리 판정 — 한 이슈에 달린 이슈
        ("issuegraph.py", "_lookup"),              # 들머리 판정 — 이웃이 있는 번호인지
        ("issuegraph.py", "_window_born"),         # 들머리 판정 — 큰 창의 세션에서 나온 이슈
        ("issuemap_names.py", "_sendable"),        # 지도에 선 이슈 가운데 제목을 모델에 보내도 되는 것 — 대화는 지도에 없다(큰 창으로 빠진다)
        ("around_page.py", "_exists"),             # 읽어 둔 뒤에 난 이슈인지 — 번호 하나만 묻는다
    }
    got = _view_readers("issue_live")
    assert got == allow, f"까닭 없이 읽는 곳 {sorted(got - allow)} · 이제 안 읽는 곳 {sorted(allow - got)}"


def test_leak_net_actually_reaches_the_gapi_dir():
    """그물이 구글 도구 디렉터리(`plugins/google/gapi/`, 판 F 전에는 `tools/gmail/`)를
    **실제로** 훑는지 자기 점검.

    Critical-1 의 구조적 원인은 결함이 아니라 **범위**였다 — 스캐너가 그
    디렉토리를 원리적으로 안 봤다. 위 테스트는 위반이 0이면 초록이라, 뿌리
    목록이 다시 좁아져도 초록으로 남는다. 그래서 "그 뿌리의 파일을 실제로
    읽었나"를 따로 잰다.

    **글자가 아니라 동작을 잰다**(재리뷰 Minor). 첫 판은 이 파일의 소스에서
    `os.path.join(tools, "gmail")` 이라는 **문자열**을 찾았다 — 뿌리에서
    gmail 을 빼면서 옆에 "제거함, #999 참고" 같은 주석만 남겨도 통과하는
    검사였다. 그건 이 브랜치를 이미 두 번 문 실패 모양 그대로다(`LIMIT 1`
    통짜 면제 → `kind <> 'idea'` 텍스트 면제). 이제 `_leak_scan_files()` 가
    **실제로 열어 읽는 경로 목록**을 받아 그 안에 gapi 아래 파일이 있는지
    본다 — 주석이 무엇을 말하든 뿌리를 좁히면 RED 다."""
    gapi = os.path.join(_wd_dir(), "plugins", "google", "gapi")
    assert os.path.isdir(gapi), gapi
    scanned = _leak_scan_files()
    reached = [p for p in scanned if p.startswith(gapi + os.sep)]
    assert reached, ("그물이 plugins/google/gapi/ 를 한 파일도 안 훑는다 — "
                     f"뿌리: {_leak_scan_roots()}")
