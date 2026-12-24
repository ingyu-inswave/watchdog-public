import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
import inbox  # noqa: E402
import tracker  # noqa: E402


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    p = str(tmp_path / "t.db")
    monkeypatch.setattr(tracker, "DB_PATH", p)
    c = tracker.connect(p)
    yield c
    c.close()


def test_first_line_becomes_title(conn):
    """첫 줄이 제목, 나머지가 본문 — 제목 칸을 따로 두지 않는 게 문턱 0 이다."""
    code, _, loc = inbox.handle_new({"text": ["ES 인덱스 정리 생각\n오래된 daily 인덱스\n보존기간부터"]})
    assert code == 302 and loc.startswith("/inbox")
    rows = tracker.list_ideas(conn)
    assert len(rows) == 1
    assert rows[0]["title"] == "ES 인덱스 정리 생각"
    assert "보존기간부터" in rows[0]["body"]
    assert rows[0]["kind"] == "idea"


def test_single_line_has_empty_body(conn):
    inbox.handle_new({"text": ["한 줄만"]})
    r = tracker.list_ideas(conn)[0]
    assert r["title"] == "한 줄만" and r["body"] == ""


def test_blank_is_rejected(conn):
    code, _, _ = inbox.handle_new({"text": ["   \n  "]})
    assert code == 400
    assert tracker.list_ideas(conn) == []


def test_page_escapes_text(conn):
    inbox.handle_new({"text": ["<script>alert(1)</script>"]})
    html = inbox.render_page("tok")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


# ── Task 3 — 기르기: 덧붙이기·묶기·gather ──────────────────────────────


def test_add_appends_and_keeps_order(conn):
    inbox.handle_new({"text": ["ES 인덱스 정리"]})
    iid = tracker.list_ideas(conn)[0]["id"]
    inbox.handle_add(iid, {"text": ["보존기간 90일?"]})
    inbox.handle_add(iid, {"text": ["daily 인덱스가 문제"]})
    logs = [r["text"] for r in conn.execute(
        "SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]
    assert logs == ["보존기간 90일?", "daily 인덱스가 문제"]


def test_group_moves_child_under_parent(conn):
    inbox.handle_new({"text": ["부모 생각"]})
    inbox.handle_new({"text": ["자식 생각"]})
    rows = tracker.list_ideas(conn)
    # list_ideas 는 새로 만들 때마다 더 작아지는 rank(create() 의 MIN-1
    # 관례)를 DESC 로 정렬한다 — 그 결과 "먼저 만든 것"이 앞에 온다(실측,
    # 2026-09-05). "최신이 앞"이 아니라 rows[0]은 실제로 "부모 생각"이다.
    # 아래 변수명은 그대로 두되(group() 은 대칭이라 이름이 뒤바뀌어도 단언은
    # 그대로 성립한다) 다음에 읽는 사람이 헷갈리지 않도록 적어 둔다.
    child, parent = rows[0]["id"], rows[1]["id"]
    code, _, _ = inbox.handle_group(parent, {"child": [str(child)]})
    assert code == 302
    top = [r["id"] for r in tracker.list_ideas(conn)]
    assert child not in top, "묶인 조각이 목록 최상위에 남아 있다"
    assert [r["id"] for r in tracker.list_ideas(conn, parent_id=parent)] == [child]


def test_group_rejects_non_idea(conn):
    """이슈를 조각 밑으로 넣으면 이슈가 인박스에 갇힌다 — 막는다."""
    inbox.handle_new({"text": ["부모 생각"]})
    parent = tracker.list_ideas(conn)[0]["id"]
    real = tracker.create(conn, "진짜 이슈", size="M")
    code, _, _ = inbox.handle_group(parent, {"child": [str(real)]})
    assert code == 400
    assert conn.execute("SELECT parent_id FROM issue WHERE id=?",
                        (real,)).fetchone()[0] is None


def test_group_rejects_cycle(conn):
    """A 밑에 B 를 묶은 뒤 B 밑에 A 를 또 묶으면 순환이다 — 거절하고 사유를
    사람이 읽게 보여준다(코드리뷰 수리 라운드 1, Critical-1). 순환이 그냥
    통과하면 발사 뒤 실이슈의 parent_id 가 조각을 가리켜, chain_root_id 가
    그 조각을 사슬 root 로 삼고 collapse_chains 가 실이슈를 조각 제목으로
    렌더한다 — 인박스의 존재 이유(이슈 화면엔 조각 텍스트가 안 새야 한다)
    가 정면으로 깨지는 경로다."""
    inbox.handle_new({"text": ["A"]})
    a = tracker.list_ideas(conn)[0]["id"]
    inbox.handle_new({"text": ["B"]})
    b = next(r["id"] for r in tracker.list_ideas(conn) if r["id"] != a)

    code, _, _ = inbox.handle_group(a, {"child": [str(b)]})
    assert code == 302
    code, html, _ = inbox.handle_group(b, {"child": [str(a)]})
    assert code == 400
    assert "순환" in html, "거절 사유가 사람 눈에 안 보인다"
    # 첫 묶기 결과가 그대로 살아 있어야 한다 — 거절이 기존 관계를 안 건드림
    assert tuple(conn.execute(
        "SELECT parent_id FROM issue WHERE id=?", (b,)).fetchone()) == (a,)
    assert tuple(conn.execute(
        "SELECT parent_id FROM issue WHERE id=?", (a,)).fetchone()) == (None,)


def test_gather_builds_prompt(conn):
    inbox.handle_new({"text": ["ES 인덱스 정리\n오래된 daily"]})
    iid = tracker.list_ideas(conn)[0]["id"]
    inbox.handle_add(iid, {"text": ["보존기간부터 정하자"]})
    inbox.handle_new({"text": ["곁가지 생각"]})
    # list_ideas(conn)[0] 가 "방금 만든 것"이라는 보장이 없다(바로 위 테스트의
    # 주석과 같은 이유) — 실측하면 오히려 iid 와 같은 값이 나와 group() 의
    # child==iid 가드에 걸려 400 이 되고 "곁가지 생각"이 프롬프트에 영영 안
    # 실린다. iid 가 아닌 쪽을 명시로 골라 순서 가정 자체를 없앤다.
    child = next(r["id"] for r in tracker.list_ideas(conn) if r["id"] != iid)
    inbox.handle_group(iid, {"child": [str(child)]})
    text = inbox.gather(conn, iid)
    for must in ("ES 인덱스 정리", "오래된 daily", "보존기간부터 정하자", "곁가지 생각"):
        assert must in text, f"프롬프트에 {must!r} 이 빠졌다"


def test_gather_walks_full_depth(conn):
    """직계 자식 한 단만 보던 원래 구현은 손자를 놓쳤다(코드리뷰 수리
    라운드 1, Critical-2) — 화면 묶기 셀렉트로 그대로 만들 수 있는 깊이라
    (B 를 A 밑에, C 를 B 밑에) 실사용에서 닿는다."""
    inbox.handle_new({"text": ["할아버지"]})
    a = tracker.list_ideas(conn)[0]["id"]
    inbox.handle_new({"text": ["아버지"]})
    b = next(r["id"] for r in tracker.list_ideas(conn) if r["id"] != a)
    inbox.handle_group(a, {"child": [str(b)]})
    inbox.handle_new({"text": ["손자"]})
    c = next(r["id"] for r in tracker.list_ideas(conn) if r["id"] not in (a, b))
    inbox.handle_group(b, {"child": [str(c)]})

    text = inbox.gather(conn, a)
    assert "손자" in text, "손자(2단 중첩)가 프롬프트에서 빠졌다"


def test_gather_does_not_hang_on_cyclic_data(conn):
    """handle_group 이 새 순환은 막아도(Critical-1) 이미 있던 데이터·다른
    진입경로(handle_group 을 안 거치는 raw 조작 등)로 생긴 순환은 있을 수
    있다 — gather 자체가 seen 가드 없이 재귀했다면 이런 순환에서 응답 없이
    걸린다(Critical-2). handle_group 의 새 가드를 일부러 우회해 순환을
    만든다."""
    inbox.handle_new({"text": ["A"]})
    a = tracker.list_ideas(conn)[0]["id"]
    inbox.handle_new({"text": ["B"]})
    b = next(r["id"] for r in tracker.list_ideas(conn) if r["id"] != a)
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (a, b))
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (b, a))
    conn.commit()

    text = inbox.gather(conn, a)   # seen 가드가 없으면 이 호출이 안 끝난다
    assert "A" in text and "B" in text


# ── Task 4 — 발사: 조각이 프롬프트, 발사가 승격 ─────────────────────────


def test_launch_promotes_and_passes_gathered_prompt(conn, monkeypatch):
    # `**kw` 는 장식이 아니다 — `inbox.handle_launch` 가 `preflight_origin` 을
    # 넘긴다(코드리뷰 라운드 2, Critical-3). 스텁이 그 인자를 안 받으면
    # TypeError 라, 이 파일의 목들이 실제 호출 계약을 그대로 따른다.
    seen = {}

    def fake_launch(iid, form, **kw):
        assert "preflight_origin" in kw, "인박스 문 표식이 안 넘어왔다"
        seen["iid"] = iid
        seen["prompt"] = (form.get("prompt") or [""])[0]
        return 302, "", f"/issues/{iid}"

    import issues
    monkeypatch.setattr(issues, "handle_session_launch", fake_launch)

    inbox.handle_new({"text": ["ES 인덱스 정리\n오래된 daily"]})
    iid = tracker.list_ideas(conn)[0]["id"]
    inbox.handle_add(iid, {"text": ["보존기간부터"]})

    code, _, loc = inbox.handle_launch(iid, {"model": ["opus"]})
    assert code == 302 and loc == f"/issues/{iid}"
    # 승격됐다 — 더는 조각이 아니다
    assert tracker.list_ideas(conn) == []
    assert conn.execute("SELECT kind FROM issue WHERE id=?",
                        (iid,)).fetchone()[0] == "normal"
    # 프롬프트에 쌓아 둔 것이 다 실렸다
    assert "보존기간부터" in seen["prompt"] and "오래된 daily" in seen["prompt"]


def test_launch_rejects_non_idea(conn):
    real = tracker.create(conn, "진짜 이슈", size="M")
    code, _, _ = inbox.handle_launch(real, {})
    assert code == 400


def test_launch_failure_does_not_leave_half_promoted(conn, monkeypatch):
    """발사가 실패하면 조각인 채로 남는다 — 승격만 되고 세션이 없는
    이슈가 목록에 남으면 사람이 그것을 '처리해야 할 일'로 읽는다.

    실측(issues.py:4404 handle_session_launch, 2026-09-05): rc!=0·타임아웃·
    세션 id 파싱 실패 같은 진짜 실패는 전부 code=200(화면 알림 페이지)으로
    접어 돌려주고 loc 만 비운다 — code>=400 이 아니다(그 코드는 '없는
    이슈' 404 같은 자리에만 쓰인다). 그래서 이 목(mock)도 실제 실패
    모양(200과 빈 loc)을 그대로 쓴다 — "승격부터 하고 code>=400 이면
    되돌린다"는 순서였다면 이 목에선 되돌리기 자체가 안 걸려 조각이
    영구히 승격된 채로 남는다(이 테스트가 그 회귀를 잡는다)."""
    import issues
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (200, "터졌다", ""))
    inbox.handle_new({"text": ["조각"]})
    iid = tracker.list_ideas(conn)[0]["id"]
    code, _, _ = inbox.handle_launch(iid, {})
    assert code == 200
    assert conn.execute("SELECT kind FROM issue WHERE id=?",
                        (iid,)).fetchone()[0] == "idea"


# ── Ruling T34-A(2026-09-05) — 묶인 자식은 부모 승격 시 최상위로 되돌아간다 ──
#
# 승격되는 건 발사한 조각 하나뿐이다. 자식을 부모 밑에 그대로 두면 부모가
# 이슈로 바뀐 뒤 자식은 /inbox 최상위(parent_id IS NULL)에서도 빠지고 이슈
# 화면에서도 kind='idea'라 안 보이는 고아가 된다 — 사람이 다시는 못 보고
# 못 치운다. 성공 경로에서만 detach 한다(실패 경로는 승격 자체가 없다).


def test_launch_detaches_children_to_top_level(conn, monkeypatch):
    import issues
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (302, "", f"/issues/{iid}"))

    inbox.handle_new({"text": ["부모 조각"]})
    parent = tracker.list_ideas(conn)[0]["id"]
    inbox.handle_new({"text": ["자식 조각"]})
    child = next(r["id"] for r in tracker.list_ideas(conn) if r["id"] != parent)
    inbox.handle_group(parent, {"child": [str(child)]})

    code, _, _ = inbox.handle_launch(parent, {})
    assert code == 302
    # 부모는 승격됐다
    assert conn.execute("SELECT kind FROM issue WHERE id=?",
                        (parent,)).fetchone()[0] == "normal"
    # 자식은 승격되지 않고 최상위 조각으로 돌아왔다 — 여전히 보이고 조각이다
    top = [r["id"] for r in tracker.list_ideas(conn)]
    assert child in top
    assert tuple(conn.execute(
        "SELECT kind, parent_id FROM issue WHERE id=?",
        (child,)).fetchone()) == ("idea", None)
    # 단일 UPDATE(WHERE parent_id=? AND kind='idea') 뒤 승격된 부모 밑에는
    # 조각 자식이 하나도 안 남는다(코드리뷰 수리 라운드 1, Important-1 —
    # 루프였을 때 중간 실패가 남길 수 있던 '일부만 detach' 상태의 반증).
    assert tracker.list_ideas(conn, parent_id=parent) == []
    # 사람이 몇 개가 왜 돌아왔는지 알 수 있다 — 새 UI 없이 기존 이슈 로그로
    logs = [r["text"] for r in tracker.logs(conn, parent)]
    assert any("1개" in t and "인박스로 돌려보냈다" in t for t in logs), logs


def test_launch_failure_keeps_children_attached(conn, monkeypatch):
    """실패 경로는 승격 자체가 없으므로(기존 계약) detach 도 없다 — 조각·
    자식 관계가 발사 시도 전과 그대로 남아야 한다."""
    import issues
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (200, "터졌다", ""))

    inbox.handle_new({"text": ["부모 조각"]})
    parent = tracker.list_ideas(conn)[0]["id"]
    inbox.handle_new({"text": ["자식 조각"]})
    child = next(r["id"] for r in tracker.list_ideas(conn) if r["id"] != parent)
    inbox.handle_group(parent, {"child": [str(child)]})

    code, _, _ = inbox.handle_launch(parent, {})
    assert code == 200
    assert conn.execute("SELECT kind FROM issue WHERE id=?",
                        (parent,)).fetchone()[0] == "idea"
    assert tuple(conn.execute(
        "SELECT kind, parent_id FROM issue WHERE id=?",
        (child,)).fetchone()) == ("idea", parent)


# ── 코드리뷰 수리 라운드 1(2026-09-05) — Important-1 ─────────────────────


def test_launch_post_launch_db_failure_is_reported_honestly(conn, monkeypatch):
    """발사 자체는 성공(loc 있음)했는데 그 뒤 쓰기(승격·detach·로그)가
    하나라도 실패하면 — 세션은 이미 떠서 도는 중인데 "발사 실패"라고
    읽히면 안 된다. issues.handle_session_launch 의 add_session 실패
    처리와 같은 관례를 따라 정직하게 "세션은 떴다"고 말해야 한다."""
    import issues

    def _boom(conn, iid):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (302, "", f"/issues/{iid}"))
    monkeypatch.setattr(tracker, "promote", _boom)

    inbox.handle_new({"text": ["조각"]})
    iid = tracker.list_ideas(conn)[0]["id"]
    code, html, loc = inbox.handle_launch(iid, {})
    assert code == 200 and loc == ""
    assert "발사 실패" not in html
    assert "세션" in html and "떴" in html


# ── 코드리뷰 라운드 2(2026-09-05) — Critical-2 ────────────────────────────
#
# T34-A 는 승격행의 *자식*만 떼어 냈고 승격행 **자신의** parent_id 는 그대로
# 뒀다. 다른 조각 밑에 묶인 조각을 발사하면(헤드라인 기능의 정상 동선:
# /inbox → 부모 → 자식 링크 → /inbox/<child> → 발사) `kind='normal'` 이 된
# 행이 여전히 조각을 가리키고, `chain_root_id`(WHERE id=? 단건 걷기 — 뷰가
# 원리적으로 못 가리는 자리)가 그 조각을 사슬 시작점으로 세워
# `collapse_chains` 가 **조각을 /issues 표시행으로** 그린다.


def test_launching_child_fragment_does_not_surface_parent_in_issues(
        conn, monkeypatch):
    """발사 뒤 /issues 표시행이 조각이면 안 된다 — 조각 rank 는 create() 가
    주는 가장 낮은 음수라 그 행이 목록 **맨 위**에 선다."""
    import issues
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (302, "", f"/issues/{iid}"))

    inbox.handle_new({"text": ["부모 조각"]})
    parent = tracker.list_ideas(conn)[0]["id"]
    inbox.handle_new({"text": ["자식 조각"]})
    child = next(r["id"] for r in tracker.list_ideas(conn) if r["id"] != parent)
    inbox.handle_group(parent, {"child": [str(child)]})

    code, _, _ = inbox.handle_launch(child, {})
    assert code == 302
    disp = tracker.collapse_chains(conn, tracker.list_issues(conn))
    assert [r["id"] for r in disp] == [child]
    assert all(r["kind"] != "idea" for r in disp), \
        [(r["id"], r["title"], r["kind"]) for r in disp]
    # 승격행이 더는 조각을 가리키지 않는다 — chain_root_id 가 조각을 사슬
    # 시작점으로 세울 재료 자체가 없어야 한다.
    assert conn.execute("SELECT parent_id FROM issue WHERE id=?",
                        (child,)).fetchone()[0] is None
    assert tracker.chain_root_id(conn, child) == child
    # 부모 조각은 인박스에 그대로 남는다(승격도 삭제도 아니다).
    assert parent in [r["id"] for r in tracker.list_ideas(conn)]


def test_launching_child_fragment_keeps_fragment_text_out_of_prompts(
        conn, monkeypatch):
    """가장 나쁜 파급 — `upstream_guidance` 가 조각의 결정 로그를 후속 세션
    프롬프트에 싣는다. 고리가 끊기면 실을 조상 자체가 없다."""
    import issues
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (302, "", f"/issues/{iid}"))

    inbox.handle_new({"text": ["부모 조각"]})
    parent = tracker.list_ideas(conn)[0]["id"]
    tracker.add_log(conn, parent, "처리방향 델타포스나인으로 간다")
    inbox.handle_new({"text": ["자식 조각"]})
    child = next(r["id"] for r in tracker.list_ideas(conn) if r["id"] != parent)
    inbox.handle_group(parent, {"child": [str(child)]})

    inbox.handle_launch(child, {})
    assert tracker.upstream_guidance(conn, child) == []
    assert tracker.ancestor_ids(conn, child) == []


def test_launch_keeps_real_issue_parent(conn, monkeypatch):
    """양 상태 매트릭스 — 조각이 **진짜 이슈** 밑에 달린 배치는 정당하다
    (test_open_child_ignores_fragment 이 실제로 그렇게 만든다). 승격이 그
    고리까지 끊으면 멀쩡한 계보를 지우는 정반대 회귀다."""
    import issues
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (302, "", f"/issues/{iid}"))

    real = tracker.create(conn, "진짜 부모 이슈", size="M")
    idea = tracker.create(conn, "달린 조각", kind="idea", parent_id=real)
    code, _, _ = inbox.handle_launch(idea, {})
    assert code == 302
    assert tuple(conn.execute("SELECT kind, parent_id FROM issue WHERE id=?",
                              (idea,)).fetchone()) == ("normal", real)


def test_launch_failure_keeps_fragment_parent(conn, monkeypatch):
    """실패 경로는 승격 자체가 없다 — 묶음도 그대로여야 한다(자식 detach 와
    같은 대칭)."""
    import issues
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (200, "터졌다", ""))

    inbox.handle_new({"text": ["부모 조각"]})
    parent = tracker.list_ideas(conn)[0]["id"]
    inbox.handle_new({"text": ["자식 조각"]})
    child = next(r["id"] for r in tracker.list_ideas(conn) if r["id"] != parent)
    inbox.handle_group(parent, {"child": [str(child)]})

    inbox.handle_launch(child, {})
    assert tuple(conn.execute("SELECT kind, parent_id FROM issue WHERE id=?",
                              (child,)).fetchone()) == ("idea", parent)


# ── 코드리뷰 라운드 2(2026-09-05) — Critical-3 ────────────────────────────
#
# `inbox.handle_launch` → `issues.handle_session_launch` 가 **발사 전에**
# 프리플라이트 화면(200)을 돌려줄 수 있는데, 그 화면의 「그대로 발사」가
# `/issues/<id>/session` 으로 재제출돼 `inbox.handle_launch` 를 안 탔다 —
# 승격은 그 함수 안에만 있으므로 `kind='idea'` 인 행에 세션·로그·리포트가
# 붙었고, `/verdict`(issue_task 조인)·`/issues`(뷰)·`/inbox`(세션 안 그림)
# 어디에서도 그 세션 산출물에 닿을 수 없었다.
#
# 방아쇠는 예외가 아니다: `missing_ms` 는 "본문 있는 조각" 전부라, 첫 줄=제목·
# 나머지=본문인 인박스에서 **두 줄 이상 던진 조각의 기본 경로**다.


def _ok_launch(monkeypatch, out="backgrounded · def45678"):
    import dispatch
    import issues
    import preflight
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    monkeypatch.setattr(issues, "_resolve_sid", lambda bg: f"sid-{bg}")
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: ("nm", 0, out))


def _two_line_fragment(conn):
    inbox.handle_new({"text": ["ES 인덱스 정리\n오래된 daily 인덱스를 걷는다"]})
    return tracker.list_ideas(conn)[0]["id"]


def test_preflight_from_inbox_resubmits_through_the_inbox_door(
        conn, monkeypatch):
    """두 줄 조각을 발사하면 프리플라이트가 뜨고, 그 화면의 모든 제출·이동이
    인박스 namespace 안에 있어야 한다 — `/issues/<id>/session` 이 하나라도
    남으면 그 버튼이 승격을 건너뛴다."""
    _ok_launch(monkeypatch)
    iid = _two_line_fragment(conn)
    code, html, loc = inbox.handle_launch(iid, {"token": ["T"]})
    assert (code, loc) == (200, "")
    assert "발사 전 확인" in html
    assert f'action="/inbox/{iid}/launch"' in html
    assert f'name="pf_force" value="1"' in html
    assert f"/issues/{iid}/session" not in html
    assert f"/issues/{iid}/milestone-launch" not in html
    assert f'href="/inbox/{iid}"' in html          # 막다른 길이 아니다
    # 아직 아무것도 안 벌어졌다 — 프리플라이트는 발사 **전**이다.
    assert tracker.get(conn, iid)["kind"] == "idea"
    assert tracker.sessions_for(conn, iid) == []


def test_two_line_fragment_launched_through_preflight_is_promoted(
        conn, monkeypatch):
    """「그래도 띄우기」 재제출(=pf_force=1 로 `/inbox/<id>/launch`)이 승격까지
    간다 — 결과가 `/verdict` 대기함에 실려야 판정이 그 회차에 닿는다."""
    _ok_launch(monkeypatch)
    iid = _two_line_fragment(conn)
    inbox.handle_launch(iid, {"token": ["T"]})              # 1차: 프리플라이트
    code, _html, loc = inbox.handle_launch(
        iid, {"token": ["T"], "pf_force": ["1"]})           # 2차: 그래도 띄우기
    assert loc == f"/issues/{iid}"
    row = tracker.get(conn, iid)
    assert (row["kind"], row["state"]) == ("normal", "doing")
    assert len(tracker.sessions_for(conn, iid)) == 1
    assert tracker.list_ideas(conn) == []
    assert iid in [r["id"] for r in tracker.list_issues(conn)]
    assert iid in [r["issue_id"] for r in tracker.pending_verdicts(conn)]


def test_failed_launch_after_preflight_leaves_no_orphan_session(
        conn, monkeypatch):
    """양 상태 매트릭스 — 프리플라이트를 지나 실제 발사가 **실패**하면
    조각인 채로 남고 세션도 없어야 한다(승격만 되고 세션이 없는 이슈도,
    세션만 있고 이슈가 아닌 조각도 안 만든다)."""
    import dispatch
    import issues
    import preflight
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: ("nm", 1, "boom"))
    iid = _two_line_fragment(conn)
    inbox.handle_launch(iid, {"token": ["T"]})
    code, html, loc = inbox.handle_launch(
        iid, {"token": ["T"], "pf_force": ["1"]})
    assert (code, loc) == (502, "")
    assert "발사 실패" in html
    assert tracker.get(conn, iid)["kind"] == "idea"
    assert tracker.sessions_for(conn, iid) == []
    assert iid in [r["id"] for r in tracker.list_ideas(conn)]


def test_issues_door_refuses_to_launch_a_fragment(conn, monkeypatch):
    """나머지 반쪽 — 이 수리 **전**에 열려 있던 프리플라이트 탭은 재제출
    주소가 `/issues/<id>/session` 이라 고친 문을 그대로 비껴간다. 그 문은
    조각을 거절해야 한다(`/issues` 관점에서 조각은 이슈가 아니다)."""
    import issues
    _ok_launch(monkeypatch)
    iid = _two_line_fragment(conn)
    code, html, loc = issues.handle_session_launch(
        iid, {"token": ["T"], "pf_force": ["1"]})
    assert (code, loc) == (404, "")
    assert "조각" in html
    assert tracker.get(conn, iid)["kind"] == "idea"
    assert tracker.sessions_for(conn, iid) == []


def test_issues_door_still_launches_real_issues(conn, monkeypatch):
    """양 상태 매트릭스 — 조각 거절이 **진짜 이슈**의 이슈 문 발사까지
    막으면 정반대 회귀다(`/issues` 발사 카드가 통째로 죽는다)."""
    import issues
    _ok_launch(monkeypatch)
    iid = tracker.create(conn, "진짜 이슈", body="본문", size="M")
    code, _html, loc = issues.handle_session_launch(
        iid, {"token": ["T"], "pf_force": ["1"]})
    assert loc == f"/issues/{iid}"
    assert len(tracker.sessions_for(conn, iid)) == 1


def test_issue_door_preflight_keeps_its_own_resubmit_address(conn, monkeypatch):
    """양 상태 매트릭스 — origin 을 안 주면 종전 그대로여야 한다."""
    import issues
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    iid = tracker.create(conn, "진짜 이슈", body="이정표 없는 본문", size="M")
    html = issues._preflight_page(iid, tracker.get(conn, iid), {"token": ["T"]})
    assert f'action="/issues/{iid}/session"' in html
    assert f'action="/issues/{iid}/milestone-launch"' in html
    assert f'href="/issues/{iid}"' in html
    assert "/inbox/" not in html


# ── 화면 마킹(이슈 #1120, #1113 설계 §9.5) — 마크가 조각, 묶음이 발사 ──────────


def _mark(**kw):
    """`web/mark.js` 가 보내는 payload 꼴 그대로(JSON 글)."""
    import json
    d = {"path": "/issues?state=open", "title": "이슈", "selector": "main > div.card:nth-child(2)",
         "excerpt": "열린 이슈 12건", "vw": 1280, "vh": 800,
         "rect": {"x": 10, "y": 20, "w": 300, "h": 40}, "memo": "여기 글자가 잘린다"}
    d.update(kw)
    return json.dumps(d, ensure_ascii=False)


def test_mark_becomes_fragment_with_screen_place_text_rect(conn):
    """마크 하나 = 조각 하나. 본문은 세션이 `capture shot` 인자로 옮겨 적는 꼴이다."""
    code, obj = inbox.handle_mark(_mark())
    assert code == 200 and obj["n"] == 1
    row = tracker.get(conn, obj["id"])
    assert row["kind"] == "idea" and row["title"] == "여기 글자가 잘린다"
    assert row["body"].split("\n") == [
        "화면: /issues?state=open (이슈) · 1280×800",
        "자리: main > div.card:nth-child(2)",
        "글: 「열린 이슈 12건」",
        "좌표: 10,20 · 300×40"]


def test_mark_memo_rest_lines_follow_the_mark_body(conn):
    _code, obj = inbox.handle_mark(_mark(memo="제목 줄\n자세한 설명"))
    row = tracker.get(conn, obj["id"])
    assert row["title"] == "제목 줄"
    assert row["body"].endswith("\n\n자세한 설명")


def test_whole_screen_mark_drops_excerpt_and_rect(conn):
    """선택자가 비면 화면 전체 마크 — 요소가 없으니 발췌·좌표도 안 싣는다."""
    _code, obj = inbox.handle_mark(_mark(selector=""))
    body = tracker.get(conn, obj["id"])["body"]
    assert "자리: (화면 전체)" in body
    assert "글:" not in body and "좌표:" not in body


def test_partial_rect_is_dropped_not_half_written(conn):
    _code, obj = inbox.handle_mark(_mark(rect={"x": 1, "y": 2}))
    assert "좌표:" not in tracker.get(conn, obj["id"])["body"]


def test_first_mark_opens_tagged_group_and_second_joins_it(conn):
    """묶음은 첫 마크가 만들고(태그 `화면마킹`), 다음 마크는 같은 묶음에 묶인다 —
    인박스 최상위엔 묶음 하나만 선다. 제목은 마크 수를 따라간다."""
    _c, a = inbox.handle_mark(_mark())
    _c, b = inbox.handle_mark(_mark(memo="두 번째"))
    assert a["group"] == b["group"] and b["n"] == 2
    gid = a["group"]
    g = tracker.get(conn, gid)
    assert inbox.MARK_TAG in g["tags"].split(",")
    assert g["title"] == "관제소 화면 마킹 2건"
    assert [r["id"] for r in tracker.list_ideas(conn)] == [gid]
    assert sorted(r["id"] for r in tracker.list_ideas(conn, parent_id=gid)) \
        == sorted([a["id"], b["id"]])
    assert inbox.mark_status() == {"group": gid, "n": 2, "shot": "crop", "cap": 12}


def test_marks_and_group_carry_the_console_repo_through_promote(conn):
    """화면 마킹은 관제소 화면에서 찍는다 — 묶음과 마크가 `repo:<MARK_REPO>` 를 단다(이슈 #2005). 승격(발사)
    뒤에도 태그가 남는다(`tracker.promote` 는 태그를 안 건드린다)."""
    import repos
    _c, a = inbox.handle_mark(_mark())
    tag = repos.REPO_TAG_PREFIX + config.SELF_REPO[0]
    assert config.SELF_REPO[0] == "claude"
    for iid in (a["group"], a["id"]):
        assert tag in tracker.get(conn, iid)["tags"].split(","), iid
    assert inbox.MARK_TAG in tracker.get(conn, a["group"])["tags"].split(",")
    assert tracker.promote(conn, a["group"]) and tracker.promote(conn, a["id"])
    for iid in (a["group"], a["id"]):
        assert repos.repo_key_for(conn, iid) == "claude"


def test_mark_repo_tag_follows_self_repo(conn, monkeypatch):
    """`repo:` 태그는 관제소가 든 저장소(`config.SELF_REPO[0]`)를 따른다 — 전환 뒤 포털의 관제소 요청이 옛 저장소에서
    뜨지 않게(이슈 #2294 판 A). 읽는 때마다 읽으므로 값이 바뀌면 다음 마크가 바뀐 키를 단다."""
    monkeypatch.setattr(config, "SELF_REPO", ("watchdog", ""))
    _c, a = inbox.handle_mark(_mark())
    for iid in (a["group"], a["id"]):
        assert "repo:watchdog" in tracker.get(conn, iid)["tags"].split(","), iid
    assert "repo:claude" not in tracker.get(conn, a["id"])["tags"]


def test_mark_adds_no_repo_tag_when_self_repo_is_unknown(conn, monkeypatch):
    """`SELF_REPO[0]` 이 빈 값(못 잰 것)이면 `repo:` 태그를 달지 않는다 — 빈 키 태그(`repo:`)를 남기지 않는다.
    묶음 표식 태그는 그대로고, 옛 묶음에 마크가 더 들어도 빈 태그를 덧붙이지 않는다."""
    monkeypatch.setattr(config, "SELF_REPO", ("", ""))
    gid = tracker.create(conn, "옛 묶음", kind="idea", tags=inbox.MARK_TAG, src=("web", "t"))
    _c, a = inbox.handle_mark(_mark())
    assert a["group"] == gid
    assert tracker.get(conn, gid)["tags"].split(",") == [inbox.MARK_TAG]
    assert not tracker.get(conn, a["id"])["tags"]
    assert "repo:" not in tracker.get(conn, a["id"])["tags"]


def test_old_untagged_mark_group_gets_the_repo_but_a_set_repo_is_kept(conn):
    """배포 전에 열린 묶음(태그 `화면마킹` 만)에 마크가 더 들면 묶음에도 `repo:` 를 단다 — 발사되는 것은 묶음이다.
    사람이 이미 단 `repo:` 는 덮지 않는다."""
    gid = tracker.create(conn, "옛 묶음", kind="idea", tags=inbox.MARK_TAG, src=("web", "t"))
    inbox.handle_mark(_mark())
    assert tracker.get(conn, gid)["tags"].split(",") == [inbox.MARK_TAG, "repo:claude"]
    tracker.update(conn, gid, tags=f"{inbox.MARK_TAG},repo:edge")
    inbox.handle_mark(_mark(memo="또"))
    assert tracker.get(conn, gid)["tags"].split(",") == [inbox.MARK_TAG, "repo:edge"]


def test_mark_status_without_group(conn):
    assert inbox.mark_status() == {"group": None, "n": 0, "shot": "crop", "cap": 12}


def test_plain_fragment_is_not_taken_as_mark_group(conn):
    """양 상태 매트릭스 — 태그 없는 조각은 제목이 같아도 묶음이 아니다."""
    inbox.handle_new({"text": ["관제소 화면 마킹 3건"]})
    _c, obj = inbox.handle_mark(_mark())
    # 새 묶음은 `repo:` 도 단다(이슈 #2005) — 여기서 재는 것은 「새 묶음이 섰다」다.
    assert tracker.get(conn, obj["group"])["tags"] == f"{inbox.MARK_TAG},repo:{config.SELF_REPO[0]}"
    assert len(tracker.list_ideas(conn)) == 2


@pytest.mark.parametrize("payload, why", [
    (_mark(memo="   "), "메모가 비었다"),
    (_mark(memo="x" * (inbox.MARK_MEMO_MAX + 1)), "자를 넘는다"),
    (_mark(path="//evil.example/x"), "관제소 경로가 아니다"),
    (_mark(path="https://evil.example/"), "관제소 경로가 아니다"),
    ("{not json", "마크 형식이 아니다"),
    ("[1, 2]", "마크 형식이 아니다"),
])
def test_bad_mark_is_400_and_leaves_nothing(conn, payload, why):
    code, obj = inbox.handle_mark(payload)
    assert code == 400 and why in obj["error"]
    assert tracker.list_ideas(conn) == []


def test_overlong_fields_are_clipped_not_rejected(conn):
    """선택자·발췌는 찍은 사람이 손쓸 수 없는 칸이라 자른다(거절하지 않는다)."""
    _c, obj = inbox.handle_mark(_mark(selector="a" * 1000, excerpt="b" * 500))
    body = tracker.get(conn, obj["id"])["body"]
    place = next(ln for ln in body.split("\n") if ln.startswith("자리: "))
    assert len(place) == len("자리: ") + 400 and place.endswith("…")
    assert "b" * 79 + "…" in body and "b" * 80 not in body


def test_gather_carries_selector_with_every_line_indented(conn):
    """발사 프롬프트 재료(gather)에 선택자가 실리고, 마크 본문의 둘째 줄부터도 들여쓰여
    다음 항목 머리와 섞이지 않는다."""
    _c, a = inbox.handle_mark(_mark())
    inbox.handle_mark(_mark(memo="두 번째", selector=""))
    text = inbox.gather(conn, a["group"])
    assert "  자리: main > div.card:nth-child(2)" in text
    assert "  좌표: 10,20 · 300×40" in text
    assert "  자리: (화면 전체)" in text
    for ln in text.split("\n"):
        assert not ln.startswith(("자리:", "글:", "좌표:", "화면:")), ln


def test_launching_mark_group_closes_marks_instead_of_returning_them(conn, monkeypatch):
    """마킹 묶음 발사 — 자식 마크는 최상위로 돌아가지 않고 닫힌다(parent_id 는 그대로).
    돌아오면 발사한 마크가 `/inbox` 에 다시 쌓인다."""
    import issues
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (302, "", f"/issues/{iid}"))
    _c, a = inbox.handle_mark(_mark())
    _c, b = inbox.handle_mark(_mark(memo="두 번째"))
    gid = a["group"]
    code, _, loc = inbox.handle_launch(gid, {})
    assert (code, loc) == (302, f"/issues/{gid}")
    assert tracker.get(conn, gid)["kind"] == "normal"
    for mid in (a["id"], b["id"]):
        r = tracker.get(conn, mid)
        assert (r["kind"], r["state"], r["parent_id"]) == ("idea", "done", gid)
    assert tracker.list_ideas(conn) == []
    logs = [r["text"] for r in tracker.logs(conn, gid)]
    assert any("마크 2개를 이슈 본문으로 옮기고 닫았다" in t for t in logs), logs
    # 다음 마크는 새 묶음을 연다 — 승격된 이슈에 더 붙지 않는다.
    assert inbox.mark_status() == {"group": None, "n": 0, "shot": "crop", "cap": 12}
    _c, c = inbox.handle_mark(_mark(memo="세 번째"))
    assert c["group"] != gid and c["n"] == 1


def test_mark_preamble_leads_the_launch_prompt(conn, monkeypatch):
    """마킹 묶음이 실제 발사 문(`handle_session_launch`)을 지나면 프롬프트 맨 앞에
    `capture shot` 머리말이 서고, 본문엔 선택자가 실린다."""
    import dispatch
    seen = []
    _ok_launch(monkeypatch)
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda prompt, *a, **kw: seen.append(prompt)
                        or ("nm", 0, "backgrounded · def45678"))
    _c, a = inbox.handle_mark(_mark())
    gid = a["group"]
    _code, _html, loc = inbox.handle_launch(gid, {"token": ["T"], "pf_force": ["1"]})
    assert loc == f"/issues/{gid}"
    assert len(seen) == 1
    assert seen[0].startswith("[화면 마킹]")
    assert seen[0].count("[화면 마킹]") == 1
    assert "capture shot" in seen[0].split("\n")[0]
    assert "main > div.card:nth-child(2)" in seen[0]
    assert "첨부 파일(참고자료" not in seen[0]      # 그림 없는 옛 마크 — 첨부 절이 없다(이슈 #20485 판 2)
    # 승격 뒤에도 태그가 남아 재발사 때 같은 머리말을 단다.
    assert inbox.mark_preamble(tracker.get(conn, gid)).startswith("[화면 마킹]")


_JPEG = b"\xff\xd8\xff\xe0" + b"j" * 32


def _pic_mark(memo="그림 마크"):
    """그림 하나 달린 마크(이슈 #20485 판 2)."""
    place = {"n": 1, "kind": "el", "selector": "main", "rect": {"x": 1, "y": 2, "w": 3, "h": 4}, "pic": "pic1"}
    return inbox.handle_mark(_mark(memo=memo, places=[place]), pics={"pic1": _JPEG})[1]


def test_first_launch_prompt_carries_mark_pictures(conn, monkeypatch):
    """그림 있는 마크 둘을 담고 띄우면 첫 발사 프롬프트에 첨부 절이 서고 묶음 이슈에 그림이 옮겨진다. 자식 첨부는 남는다."""
    import dispatch
    seen = []
    _ok_launch(monkeypatch)
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda prompt, *a, **kw: seen.append(prompt)
                        or ("nm", 0, "backgrounded · def45678"))
    a, b = _pic_mark(), _pic_mark("둘째")
    gid = a["group"]
    _code, _html, loc = inbox.handle_launch(gid, {"token": ["T"], "pf_force": ["1"]})
    assert loc == f"/issues/{gid}" and len(seen) == 1
    assert "첨부 파일(참고자료" in seen[0]
    assert sum(f"/issues/{gid}/file/" in ln for ln in seen[0].split("\n")) == 2
    assert f"mark-{a['id']}-1.jpg" in seen[0] and f"mark-{b['id']}-1.jpg" in seen[0]
    assert sorted(f["name"] for f in tracker.files_for(conn, gid)) == sorted([f"mark-{a['id']}-1.jpg", f"mark-{b['id']}-1.jpg"])
    assert len(tracker.files_for(conn, a["id"])) == 1 and len(tracker.files_for(conn, b["id"])) == 1


def test_promote_only_carries_mark_pictures(conn):
    a = _pic_mark()
    gid = a["group"]
    code, _, loc = inbox.handle_promote(gid, {})
    assert (code, loc) == (302, f"/issues/{gid}")
    assert [f["name"] for f in tracker.files_for(conn, gid)] == [f"mark-{a['id']}-1.jpg"]
    assert len(tracker.files_for(conn, a["id"])) == 1


def test_relaunch_from_issue_screen_lists_pictures(conn, monkeypatch):
    """이슈 화면에서 다시 띄우면 기본 프롬프트(`session_prompt`)의 첨부 절이 옮겨진 그림을 싣는다 — 두 벌이 되지 않는다."""
    import dispatch
    import issues
    seen = []
    _ok_launch(monkeypatch)
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda prompt, *a, **kw: seen.append(prompt)
                        or ("nm", 0, "backgrounded · def45678"))
    a = _pic_mark()
    gid = a["group"]
    inbox.handle_launch(gid, {"token": ["T"], "pf_force": ["1"]})
    issues.handle_session_launch(gid, {"token": ["T"], "pf_force": ["1"]})
    assert len(seen) == 2
    assert seen[1].count(f"/issues/{gid}/file/") == 1 and f"그림: mark-{a['id']}-1.jpg" in seen[1]
    assert len(tracker.files_for(conn, gid)) == 1


def test_plain_fragment_launch_has_no_mark_preamble(conn, monkeypatch):
    """양 상태 매트릭스 — 보통 조각 발사엔 머리말이 안 붙고 자식은 종전대로 돌아간다."""
    import dispatch
    seen = []
    _ok_launch(monkeypatch)
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda prompt, *a, **kw: seen.append(prompt)
                        or ("nm", 0, "backgrounded · def45678"))
    iid = _two_line_fragment(conn)
    inbox.handle_launch(iid, {"token": ["T"], "pf_force": ["1"]})
    assert len(seen) == 1 and "[화면 마킹]" not in seen[0]
    assert inbox.mark_preamble(tracker.get(conn, iid)) == ""


def test_mark_detail_escapes_and_keeps_lines(conn):
    """묶음 상세의 마크 행은 줄을 살리되 사람이 찍은 값은 전부 이스케이프한다
    (이 페이지에 ops 토큰이 실린다)."""
    _c, a = inbox.handle_mark(_mark(excerpt="<img src=x onerror=alert(1)>",
                                    selector="div[title=\"<b>\"]"))
    html = inbox.render_detail("tok", a["group"])
    assert "<img src=x" not in html and "&lt;img src=x" in html
    assert 'div[title="<b>"]' not in html
    assert 'class="row-detail markrow"' in html
    assert "<br>자리: " in html
    # 마크 하나 상세도 본문 줄바꿈을 살린다
    one = inbox.render_detail("tok", a["id"])
    assert "<br>글: 「&lt;img" in one


def test_relaunch_from_issue_screen_still_carries_the_marks(conn, monkeypatch):
    """#1120 리뷰 I1 — 첫 발사 뒤 마크는 닫힌다. 이슈 화면에서 다시 발사하면 프롬프트는
    `session_prompt(row)` 로 새로 만들어지므로, 마크 목록이 이슈 본문으로 옮겨져 있어야
    머리말이 가리킬 마크가 실린다."""
    import dispatch
    import issues
    seen = []
    _ok_launch(monkeypatch)
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda prompt, *a, **kw: seen.append(prompt)
                        or ("nm", 0, "backgrounded · def45678"))
    _c, a = inbox.handle_mark(_mark(selector="div.SELA"))
    inbox.handle_mark(_mark(selector="div.SELB", memo="둘째"))
    gid = a["group"]
    inbox.handle_launch(gid, {"token": ["T"], "pf_force": ["1"]})
    body = tracker.get(conn, gid)["body"]
    assert "자리: div.SELA" in body and "자리: div.SELB" in body
    issues.handle_session_launch(gid, {"token": ["T"], "pf_force": ["1"]})
    assert len(seen) == 2
    assert seen[1].startswith("[화면 마킹]") and seen[1].count("[화면 마킹]") == 1
    assert "div.SELA" in seen[1] and "div.SELB" in seen[1]


def test_shell_meaningful_chars_in_path_are_percent_encoded(conn):
    """머리말이 경로를 큰따옴표 안 `--url` 로 옮겨 적게 하므로 `$(…)`·백틱이 그대로 실리면
    명령 치환이 된다(#1120 리뷰)."""
    _c, obj = inbox.handle_mark(_mark(path="/search?q=$(touch x)`id`\\\"'"))
    head = tracker.get(conn, obj["id"])["body"].split("\n")[0]
    assert head.startswith("화면: /search?q=%24(touch%20x)%60id%60%5C%22%27 ")
    code, _o = inbox.handle_mark(_mark(path="/\\evil.example/x"))
    assert code == 200     # 역슬래시가 %5C 가 되어 `//` 꼴이 아니다 — 같은 콘솔 경로로 남는다


def test_toggle_carries_token_escaped_and_drops_it_when_empty(monkeypatch):
    """상단 바 토글은 토큰 출처가 있으면 `data-token` 을 이스케이프해 싣고, 비면 속성 자체가 없다
    (담기는 그때 403 으로 거절된다)."""
    import ui
    monkeypatch.setattr(ui, "_page_token", lambda: 'a"<b>')
    html = ui.page("t", "")
    assert 'class="topmark' in html
    assert 'data-token="a&quot;&lt;b&gt;"' in html and 'a"<b>' not in html
    monkeypatch.setattr(ui, "_page_token", lambda: "")
    assert "data-token" not in ui.page("t", "")


def test_mark_routes_enforce_token_and_answer_json(conn, monkeypatch):
    """#1120 리뷰 I2 — POST 는 토큰이 틀리면 403 이고 아무것도 안 만든다. 맞으면 알약 재료
    JSON. GET 은 같은 재료를 nosniff·no-store 로 낸다."""
    import json as _json
    import urllib.error
    import urllib.parse
    import urllib.request
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    body = lambda tok: urllib.parse.urlencode({"token": tok, "payload": _mark()}).encode()
    with LiveConsole() as c:
        for bad in ("", "bad"):
            try:
                urllib.request.urlopen(c.base + "/inbox/mark", data=body(bad))
                raise AssertionError("403 이어야 한다")
            except urllib.error.HTTPError as e:
                assert e.code == 403
        assert tracker.list_ideas(conn) == []
        with urllib.request.urlopen(c.base + "/inbox/mark", data=body("tok")) as r:
            obj = _json.loads(r.read())
        assert obj["n"] == 1 and obj["group"] and obj["id"]
        with urllib.request.urlopen(c.base + "/inbox/mark") as r:
            st = _json.loads(r.read())
            assert r.headers["X-Content-Type-Options"] == "nosniff"
            assert r.headers["Cache-Control"] == "no-store"
            assert r.headers["Content-Type"].startswith("application/json")
    assert st == {"group": obj["group"], "n": 1, "shot": "crop", "cap": 12}



def _multipart(fields, files):
    """(본문, Content-Type) — fields {이름: 글}, files [(칸 이름, 파일 이름, 바이트)]."""
    b = "----mk20485"
    out = []
    for k, v in fields.items():
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for name, fname, data in files:
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="{name}"; filename="{fname}"\r\n'
                   f'Content-Type: image/jpeg\r\n\r\n'.encode() + data + b"\r\n")
    out.append(f"--{b}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={b}"


def test_mark_route_takes_multipart_pictures(conn, monkeypatch):
    """자리 여럿(이슈 #20485 판 2) — 그림이 실리면 multipart 로 온다. JPEG 은 마크 행 첨부, PNG 는 그 자리만 그림 없음."""
    import json as _json
    import urllib.request
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    place = {"kind": "el", "selector": "main", "excerpt": "", "rect": {"x": 1, "y": 2, "w": 3, "h": 4}}
    payload = _mark(places=[{**place, "n": 1, "pic": "pic1"}, {**place, "n": 2, "pic": "pic2"}])
    jpeg = b"\xff\xd8\xff\xe0" + b"j" * 32
    png = b"\x89PNG\r\n\x1a\n" + b"p" * 32
    data, ct = _multipart({"token": "tok", "payload": payload},
                          [("pic1", "pic1.jpg", jpeg), ("pic2", "pic2.jpg", png)])
    with LiveConsole() as c:
        req = urllib.request.Request(c.base + "/inbox/mark", data=data, headers={"Content-Type": ct})
        with urllib.request.urlopen(req) as r:
            assert r.status == 200
            obj = _json.loads(r.read())
    body = tracker.get(conn, obj["id"])["body"]
    assert f"  그림: mark-{obj['id']}-1.jpg" in body.split("\n")
    assert "  그림 없음(찍지 못했다)" in body.split("\n")
    files = tracker.files_for(conn, obj["id"])
    assert [f["name"] for f in files] == [f"mark-{obj['id']}-1.jpg"]
    assert console.post_max_bytes("/inbox/mark", "application/x-www-form-urlencoded") == console.MAX_POST_BYTES
    assert console.post_max_bytes("/inbox/mark", ct) == inbox.MARK_MAX_POST


def test_mark_route_refuses_big_urlencoded(conn, monkeypatch):
    import urllib.error
    import urllib.parse
    import urllib.request
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    big = urllib.parse.urlencode({"token": "tok", "payload": "x" * (console.MAX_POST_BYTES + 10)}).encode()
    with LiveConsole() as c:
        try:
            urllib.request.urlopen(c.base + "/inbox/mark", data=big)
            raise AssertionError("413 이어야 한다")
        except urllib.error.HTTPError as e:
            assert e.code == 413
    assert tracker.list_ideas(conn) == []


# ── 이슈 #1444 — 조각 삭제 ─────────────────────────────────────────────


def _ids(conn):
    return {r[0] for r in conn.execute("SELECT id FROM issue")}


def test_delete_single_fragment(conn):
    inbox.handle_new({"text": ["버릴 생각"]})
    iid = tracker.list_ideas(conn)[0]["id"]
    code, _, loc = inbox.handle_delete(iid, {})
    assert (code, loc) == (302, "/inbox")
    assert tracker.list_ideas(conn) == []
    assert iid not in _ids(conn)


def test_delete_group_takes_children_down(conn):
    """묶음을 지우면 묶인 조각도 함께 — 남기면 인박스 최상위로 흩어진다(사용자 결정)."""
    inbox.handle_new({"text": ["부모"]})
    inbox.handle_new({"text": ["자식"]})
    inbox.handle_new({"text": ["손자"]})
    inbox.handle_new({"text": ["남을 것"]})
    by = {r["title"]: r["id"] for r in tracker.list_ideas(conn)}
    inbox.handle_group(by["부모"], {"child": [str(by["자식"])]})
    inbox.handle_group(by["자식"], {"child": [str(by["손자"])]})
    code, _, loc = inbox.handle_delete(by["부모"], {})
    assert (code, loc) == (302, "/inbox")
    assert [r["title"] for r in tracker.list_ideas(conn)] == ["남을 것"]
    assert _ids(conn) == {by["남을 것"]}


def test_delete_child_returns_to_parent_and_recounts_mark_group(conn):
    """마크 하나를 지우면 묶음 제목 「관제소 화면 마킹 N건」의 N 이 준다."""
    _c, a = inbox.handle_mark(_mark(memo="첫째"))
    inbox.handle_mark(_mark(memo="둘째"))
    gid = a["group"]
    assert tracker.get(conn, gid)["title"] == inbox.MARK_GROUP_TITLE.format(n=2)
    code, _, loc = inbox.handle_delete(a["id"], {})
    assert (code, loc) == (302, f"/inbox/{gid}")
    assert tracker.get(conn, gid)["title"] == inbox.MARK_GROUP_TITLE.format(n=1)
    assert inbox.mark_status() == {"group": gid, "n": 1, "shot": "crop", "cap": 12}


def test_delete_child_of_plain_fragment_keeps_parent_title(conn):
    inbox.handle_new({"text": ["부모"]})
    inbox.handle_new({"text": ["자식"]})
    by = {r["title"]: r["id"] for r in tracker.list_ideas(conn)}
    inbox.handle_group(by["부모"], {"child": [str(by["자식"])]})
    code, _, loc = inbox.handle_delete(by["자식"], {})
    assert (code, loc) == (302, f"/inbox/{by['부모']}")
    assert tracker.get(conn, by["부모"])["title"] == "부모"


def test_delete_refuses_real_issue(conn):
    """이슈는 인박스 경로로 못 지운다 — 이슈 삭제는 이슈 화면이 맡는다."""
    iid = tracker.create(conn, "진짜 이슈", size="M")
    code, html, loc = inbox.handle_delete(iid, {})
    assert code == 400 and loc == ""
    assert tracker.get(conn, iid) is not None


def test_delete_missing_goes_back_to_inbox(conn):
    """다른 탭에서 이미 지웠다 — 다시 그린 목록이 답이다."""
    assert inbox.handle_delete(999999, {})[::2] == (302, "/inbox")
    assert inbox.handle_delete("abc", {})[0] == 400


def test_delete_survives_existing_cycle(conn):
    """raw 조작으로 이미 생긴 순환이 있어도 끝나고 둘 다 지운다."""
    inbox.handle_new({"text": ["가"]})
    inbox.handle_new({"text": ["나"]})
    by = {r["title"]: r["id"] for r in tracker.list_ideas(conn)}
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (by["가"], by["나"]))
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (by["나"], by["가"]))
    conn.commit()
    code, _, _ = inbox.handle_delete(by["가"], {})
    assert code == 302
    assert _ids(conn) == set()


def test_delete_removes_files_only_for_deleted_rows(conn, monkeypatch):
    seen = []
    monkeypatch.setattr(inbox.issue_report, "delete_all_files", lambda i: seen.append(("r", i)))
    monkeypatch.setattr(inbox.issue_file, "delete_all_files", lambda i: seen.append(("f", i)))
    inbox.handle_new({"text": ["부모"]})
    inbox.handle_new({"text": ["자식"]})
    by = {r["title"]: r["id"] for r in tracker.list_ideas(conn)}
    inbox.handle_group(by["부모"], {"child": [str(by["자식"])]})
    inbox.handle_delete(by["부모"], {})
    assert sorted(seen) == sorted([(k, i) for i in by.values() for k in ("r", "f")])
    seen.clear()
    inbox.handle_delete(tracker.create(conn, "이슈", size="M"), {})
    assert seen == []


def test_detail_has_delete_button_with_child_count(conn):
    inbox.handle_new({"text": ["부모"]})
    inbox.handle_new({"text": ["자식"]})
    by = {r["title"]: r["id"] for r in tracker.list_ideas(conn)}
    leaf = inbox.render_detail("tok", by["자식"])
    assert f'/inbox/{by["자식"]}/delete' in leaf
    assert "함께 지워집니다" not in leaf
    assert "이 조각을 지운다" in leaf
    inbox.handle_group(by["부모"], {"child": [str(by["자식"])]})
    html = inbox.render_detail("tok", by["부모"])
    assert f'/inbox/{by["부모"]}/delete' in html
    assert "묶인 조각 1개도 함께 지워집니다" in html
    assert "이 조각과 묶인 조각 1개를 지운다" in html


def test_route_accepts_delete_action():
    import console
    assert console.parse_inbox_path("/inbox/7/delete") == (7, "delete")
    assert console.parse_inbox_path("/inbox/7/delete/x") == (None, "")


def test_launch_form_offers_the_models_of_every_driver_that_is_on(conn, monkeypatch, tmp_path):
    """발사 폼의 모델과 effort 는 이슈 발사 폼의 칸이다(이슈 #20644) — 켠 구동기의 것이 다 나온다."""
    import defaults
    import helpers
    inbox.handle_new({"text": ["조각"]})
    iid = tracker.list_ideas(conn)[0]["id"]
    before = inbox.render_detail("T", iid)
    assert ('<select name="model" data-mp-model="launch" data-mp-use="session">'
            '<option value="opus" selected>opus(기본)</option><option value="-">기본 모델</option>') in before
    helpers.fake_driver(monkeypatch, tmp_path)
    defaults.put(conn, "driver.on", "both")
    assert '<option value="fake-big">fake-big</option>' in inbox.render_detail("T", iid)


def test_launch_form_pairs_model_and_effort(conn):
    inbox.handle_new({"text": ["조각"]})
    iid = tracker.list_ideas(conn)[0]["id"]
    html = inbox.render_detail("T", iid)
    assert 'data-mp-model="launch"' in html and 'data-mp-effort="launch"' in html
    assert html.count('id="wd-models"') == 1
