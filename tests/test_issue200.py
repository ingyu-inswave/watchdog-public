"""owner 축 — 처리 주체(직접 vs 클로드 위임) 스키마·API(이슈 #200).

owner='' 미정 · 'me' 직접 · 'claude' 위임 큐 대상. owner_hint 는 확정과
별개인 분류 제안 칸이고, 큐 조회(claude_queue)는 그 칸을 절대 안 읽는다."""
import inspect
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _default_web_src():
    """이 파일의 owner='claude' 픽스처는 전부 사람이 이미 확정한 것으로
    취급한다(이슈 #200) — 이슈 #703 owner 게이트보다 먼저 쓰인 파일이다.
    게이트는 `tracker.set_src` 로 심은 스레드 값을 본다(`src=` 인자와
    무관) — 심어 두지 않으면 이 파일의 `tracker.create(..., owner="claude")`
    호출이 전부 "웹 아님"으로 접혀 owner='' 가 된다. 이 파일 어떤 테스트도
    cli 출처를 스스로 검증하지 않으므로(그건 tests/test_owner_gate.py 몫)
    기본값을 여기서 심어도 안전하다."""
    tracker.set_src("web", "test_issue200 기본값")
    yield
    tracker.clear_src()


# ------------------------------------------------------------- 1. 마이그레이션

def _old_issue_db(path):
    """owner·owner_hint 두 칸이 없던 시절의 issue 테이블(옛 DDL 그대로)."""
    c = sqlite3.connect(path)
    c.execute("""CREATE TABLE issue (
      id         INTEGER PRIMARY KEY AUTOINCREMENT,
      title      TEXT NOT NULL,
      body       TEXT NOT NULL DEFAULT '',
      state      TEXT NOT NULL DEFAULT 'open',
      prio       TEXT NOT NULL DEFAULT 'normal',
      tags       TEXT NOT NULL DEFAULT '',
      due        TEXT,
      today_on   TEXT,
      source     TEXT NOT NULL DEFAULT '',
      source_url TEXT NOT NULL DEFAULT '',
      created    TEXT NOT NULL,
      updated    TEXT NOT NULL,
      done_at    TEXT,
      kind       TEXT NOT NULL DEFAULT 'normal',
      requester  TEXT NOT NULL DEFAULT '',
      channel    TEXT NOT NULL DEFAULT '',
      promised   TEXT,
      size       TEXT,
      rank       INTEGER,
      parent_id  INTEGER,
      started_at TEXT,
      sched      TEXT NOT NULL DEFAULT '',
      plan_days  REAL,
      pinned     INTEGER NOT NULL DEFAULT 0,
      sessions   INTEGER
    )""")
    c.execute("INSERT INTO issue(title,body,state,prio,tags,created,updated)"
              " VALUES('옛 이슈','','open','normal','','2026-08-01T00:00:00',"
              "'2026-08-01T00:00:00')")
    c.commit()
    c.close()


def test_migration_adds_owner_columns(tmp_path):
    p = str(tmp_path / "old.db")
    _old_issue_db(p)
    conn = tracker.connect(p)
    try:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(issue)")}
        assert {"owner", "owner_hint"} <= cols
        row = conn.execute("SELECT owner, owner_hint FROM issue").fetchone()
        assert (row["owner"], row["owner_hint"]) == ("", "")
    finally:
        conn.close()

    # 재연결해도 에러 없이 멱등(duplicate column 을 삼키는 경로).
    conn2 = tracker.connect(p)
    try:
        cols2 = {r["name"] for r in conn2.execute("PRAGMA table_info(issue)")}
        assert {"owner", "owner_hint"} <= cols2
    finally:
        conn2.close()


# --------------------------------------------------------------- 2. update 의미

def test_update_owner_out_of_range_rejected(conn):
    iid = tracker.create(conn, "x", size="M")
    assert tracker.update(conn, iid, owner="x") is False
    assert tracker.get(conn, iid)["owner"] == ""


def test_update_owner_me_clears_hint(conn):
    iid = tracker.create(conn, "x", size="M")
    assert tracker.set_owner_hint(conn, iid, "claude") is None
    assert tracker.update(conn, iid, owner="me") is True
    row = tracker.get(conn, iid)
    assert row["owner"] == "me"
    assert row["owner_hint"] == ""


def test_update_owner_empty_keeps_hint(conn):
    """편집폼이 '미정 그대로'(owner='') 를 제출해도 대기 중 제안은 안 지운다."""
    iid = tracker.create(conn, "x", size="M")
    assert tracker.set_owner_hint(conn, iid, "claude") is None
    assert tracker.update(conn, iid, owner="") is True
    row = tracker.get(conn, iid)
    assert row["owner"] == ""
    assert row["owner_hint"] == "claude"


def test_owner_hint_not_editable():
    """owner_hint 쓰기는 set_owner_hint 한 경로뿐 — update() SQL 조립 대상이 아니다."""
    assert "owner_hint" not in tracker._EDITABLE
    assert "owner" in tracker._EDITABLE


# ----------------------------------------------------------- 3. set_owner_hint

def test_set_owner_hint_rejects_done_issue(conn):
    iid = tracker.create(conn, "x", state="done", size="M")
    result = tracker.set_owner_hint(conn, iid, "claude")
    assert isinstance(result, str)
    assert tracker.get(conn, iid)["owner_hint"] == ""


def test_set_owner_hint_rejects_already_owned(conn):
    iid = tracker.create(conn, "x", owner="me", size="M")
    result = tracker.set_owner_hint(conn, iid, "claude")
    assert isinstance(result, str)
    assert tracker.get(conn, iid)["owner_hint"] == ""


def test_set_owner_hint_does_not_touch_updated(conn):
    iid = tracker.create(conn, "x", size="M")
    before = tracker.get(conn, iid)["updated"]
    assert tracker.set_owner_hint(conn, iid, "claude") is None
    after = tracker.get(conn, iid)["updated"]
    assert before == after


def test_set_owner_hint_is_idempotent(conn):
    iid = tracker.create(conn, "x", size="M")
    assert tracker.set_owner_hint(conn, iid, "claude") is None
    assert tracker.set_owner_hint(conn, iid, "claude") is None
    assert tracker.get(conn, iid)["owner_hint"] == "claude"


# ------------------------------------------------- 4·5. claude_queue·hint_count

def _seed_owner_rows(conn):
    """claude_queue 순서·hint_count 공용 픽스처(브리프 §4).

    변이 3종을 각각 잡도록 짠 데이터다:
    - `owner='claude'` 조건이 빠지면 `hint_only`(owner='', hint='claude')가
      새어 들어온다.
    - `state='open'` 조건이 빠지면 `doing`(owner='claude', state='doing')이
      새어 들어온다.
    - `_ORDER` 가 빠지면 필터 통과 3행이 삽입순(rank2, high, rank1)으로
      나와, 기대순(rank1, rank2, high)과 달라진다."""
    rank2 = tracker.create(conn, "claude rank2", owner="claude", size="M")
    high = tracker.create(conn, "claude high 순번없음", owner="claude",
                          prio="high", size="M")
    rank1 = tracker.create(conn, "claude rank1", owner="claude", size="M")
    doing = tracker.create(conn, "claude 진행중", owner="claude", state="doing", size="M")
    done = tracker.create(conn, "claude 완료", owner="claude", state="done", size="M")
    hint_only = tracker.create(conn, "제안만", size="M")
    conn.execute("UPDATE issue SET rank=2 WHERE id=?", (rank2,))
    conn.execute("UPDATE issue SET rank=1 WHERE id=?", (rank1,))
    # create() 가 새 등록에 최상위 rank 를 주므로(이슈 #189 4항) '순번 없음'
    # 픽스처는 명시적으로 비워야 한다 — 안 비우면 high 가 음수 rank 로 맨
    # 앞에 서서 _ORDER 변이 검출 의도가 무너진다.
    conn.execute("UPDATE issue SET rank=NULL WHERE id=?", (high,))
    conn.commit()
    assert tracker.set_owner_hint(conn, hint_only, "claude") is None
    return {"rank2": rank2, "high": high, "rank1": rank1, "doing": doing,
            "done": done, "hint_only": hint_only}


def test_claude_queue_order_and_exclusions(conn):
    ids = _seed_owner_rows(conn)
    q = tracker.claude_queue(conn)
    assert [r["id"] for r in q] == [ids["rank1"], ids["rank2"], ids["high"]]


def test_hint_count(conn):
    ids = _seed_owner_rows(conn)
    assert ids  # 픽스처가 실제로 심겼다
    assert tracker.hint_count(conn) == 1


# ----------------------------------------------------------- 6. triage·backlog

def test_triage_excludes_claude_owned_and_queue_has_it(conn):
    iid = tracker.create(conn, "긴급-클로드", kind="urgent", owner="claude", size="M")
    tg = tracker.triage(conn)
    assert iid not in {r["id"] for r in tg["urgent"]}
    assert iid in {r["id"] for r in tracker.claude_queue(conn)}


def test_backlog_count_excludes_claude_owned(conn):
    before = tracker.backlog_count(conn)
    tracker.create(conn, "일반-클로드", kind="normal", owner="claude",
                   state="open", size="M")
    after = tracker.backlog_count(conn)
    assert after == before


def test_list_issues_owner_filter(conn):
    """API 표의 `list_issues owner` 행 — 'none'/'me'/'claude'/그 외·None."""
    none_issue = tracker.create(conn, "no owner", size="M")
    me_issue = tracker.create(conn, "me owner", owner="me", size="M")
    claude_issue = tracker.create(conn, "claude owner", owner="claude", size="M")
    all_ids = {none_issue, me_issue, claude_issue}

    assert {r["id"] for r in tracker.list_issues(conn, owner="none")} == \
        {none_issue}
    assert {r["id"] for r in tracker.list_issues(conn, owner="me")} == \
        {me_issue}
    assert {r["id"] for r in tracker.list_issues(conn, owner="claude")} == \
        {claude_issue}
    # 그 외 값·None 은 무시 — 필터 없이 전부 나온다.
    assert {r["id"] for r in tracker.list_issues(conn, owner="bogus")} == all_ids
    assert {r["id"] for r in tracker.list_issues(conn)} == all_ids


# --------------------------------------------------------------------- 7. create

def test_create_with_owner(conn):
    iid = tracker.create(conn, "x", owner="claude", size="M")
    assert tracker.get(conn, iid)["owner"] == "claude"


def test_create_owner_out_of_range_rejected(conn):
    assert tracker.create(conn, "x", owner="x", size="M") is None


# ── console: owner/owner-hint 액션 화이트리스트 선등재(허용목록이 첫 관문 —
# 여기 없으면 do_POST 분기도 폼 elif 도 영영 안 불린다. test_issue107.py:490
# 의 milestone/merge-request 패턴을 그대로 따른다. do_POST elif 는 Task 3·5
# 가 잇는다 — 지금은 화이트리스트만 있고 분기가 없어 이 두 액션의 POST 는
# else(handle_update) 로 떨어져 폼에 없는 title/body/state 를 빈 값으로
# 덮어쓴다. Task 3·5 전까지 `/issues/<id>/owner[-hint]` 로 POST 하면 안
# 된다.) ─────────────────────────────────────────────────────────────

def test_parse_issue_path_accepts_owner_actions():
    import console
    assert console.parse_issue_path("/issues/7/owner") == (7, "owner")
    assert console.parse_issue_path("/issues/7/owner-hint") == (7, "owner-hint")


def test_parse_issue_path_rejects_owner_extra_segment():
    import console
    assert console.parse_issue_path("/issues/7/owner/x") == (None, "")


# ═══════════════════════════════ Task 3 ══════════════════════════════════
# /issues 필터 축·상세 owner·제안 카드·빠른등록·console 분기.

import re  # noqa: E402

import issues  # noqa: E402
from helpers import LiveConsole  # noqa: E402


def _mk(conn, title="이슈", **kw):
    return tracker.create(conn, title, size=kw.pop("size", "M"), **kw)


# ------------------------------------------------------- 8. catch-all trip-wire

def test_owner_post_does_not_blank_title_body_live(monkeypatch):
    """trip-wire — catch-all elif 를 지우면 else(handle_update)가 owner 폼에
    없는 title/body 를 빈 값으로 덮어써 RED 가 되는 구성(이슈 #200)."""
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = tracker.connect()
    iid = _mk(conn, "제목보존대상", body="본문보존대상")
    conn.close()
    with LiveConsole() as c:
        st, loc, _b = c.post(f"/issues/{iid}/owner", {"owner": "claude"},
                             token="tok")
        assert st == 302 and loc == f"/issues/{iid}"
    conn = tracker.connect()
    row = tracker.get(conn, iid)
    conn.close()
    assert row["title"] == "제목보존대상"
    assert row["body"] == "본문보존대상"
    assert row["owner"] == "claude"


# ------------------------------------------------------- 9. 소스 스캔 wiring

def test_owner_action_wired_after_token_check():
    """do_POST 소스에서 owner 분기가 `auth.form_ok` 검사 뒤에 있음을 강제
    (tests/test_console.py:471 `_post_routes_with_token_check` 기법과 같은
    소스 스캔 논거 — 무토큰 실행을 막는 순서가 코드로 보장돼야 한다)."""
    # 이슈 #737 — owner 는 동작 표가 고른다. 표 호출이 토큰 검사 뒤이고,
    # 표가 owner 를 handle_owner 로 보내는지 둘로 나눠 잰다.
    from helpers import issue_action_dispatch, issue_actions_after_token_check
    assert issue_actions_after_token_check()
    assert issue_action_dispatch("owner") == ["handle_owner"]


# ------------------------------------------------------------------ 10. 칩

def test_filter_chips_owner_axis(conn):
    html = issues._filter_chips(conn, None, None, None, None, owner="claude")
    # ① owner 칩 3개 존재.
    assert '>직접</a>' in html
    assert '>클로드</a>' in html
    assert '>미정</a>' in html
    # ② 임의 state 칩(열림) href 에 owner=claude 보존.
    m = re.search(r'<a class="chip[^"]*" href="([^"]*state=open[^"]*)">',
                  html)
    assert m and "owner=claude" in m.group(1)
    # ③ "전체" 칩 off — owner 가 서 있으니 on 클래스가 없다.
    m_all = re.search(r'<a class="(chip[^"]*)" href="[^"]*">전체</a>', html)
    assert m_all and m_all.group(1) == "chip"


# --------------------------------------------------------------- 11. 검색폼

def test_filter_keeps_owner_in_the_list_body():
    # 검색 폼은 도구줄 거르기 칸이 대신한다(이슈 #2344 판단 34) — 칸은 지금 주소의 q 만 바꾸므로 owner 는 주소에 남고,
    # 몸통 조각의 칩이 owner 를 싣는다
    body = issues.render_issues_page("tok", owner="claude", q="x", frag=True)
    assert "owner=claude" in body


# ------------------------------------------------------------ 12. quick_form

def test_quick_form_has_to_claude_button_and_single_text_field():
    html = issues.quick_form("tok", "/issues")
    assert 'name="to_claude" value="1"' in html
    assert html.count('type="text"') == 1


# ------------------------------------------------------------ 13. handle_owner

def test_handle_owner_rejects_out_of_range_value():
    conn = tracker.connect()
    iid = _mk(conn)
    conn.close()
    code, body, loc = issues.handle_owner(iid, {"owner": ["bogus"],
                                                "back": ["/issues"]})
    assert code == 400
    assert loc == ""
    conn = tracker.connect()
    assert tracker.get(conn, iid)["owner"] == ""
    conn.close()


def test_handle_owner_me_and_claude_update_db_and_clear_hint():
    conn = tracker.connect()
    iid = _mk(conn)
    assert tracker.set_owner_hint(conn, iid, "claude") is None
    conn.close()
    code, body, loc = issues.handle_owner(iid, {"owner": ["claude"],
                                                "back": ["/issues"]})
    assert code == 200 and loc == f"/issues/{iid}"
    conn = tracker.connect()
    row = tracker.get(conn, iid)
    conn.close()
    assert row["owner"] == "claude"
    assert row["owner_hint"] == ""

    conn = tracker.connect()
    code, body, loc = issues.handle_owner(iid, {"owner": ["me"],
                                                "back": ["/issues"]})
    conn.close()
    assert code == 200 and loc == f"/issues/{iid}"
    conn = tracker.connect()
    assert tracker.get(conn, iid)["owner"] == "me"
    conn.close()


# ---------------------------------- 13b. 빠른등록 dedup 이 클로드에게 의도를 승격

def test_handle_create_dedup_hit_promotes_empty_owner_to_claude():
    """같은 제목 2연타(일반→클로드, 10초 안) — 행은 하나만 남고 두 번째
    제출의 owner 가 반영된다(접면 리뷰 Important)."""
    _, _, loc1 = issues.handle_create({"title": ["연타위임"], "back": ["/"]})
    _, _, loc2 = issues.handle_create({"title": ["연타위임"], "to_claude": ["1"],
                                       "back": ["/"]})
    assert loc1 == loc2
    conn = tracker.connect()
    rows = tracker.list_issues(conn)
    conn.close()
    assert len(rows) == 1
    assert rows[0]["owner"] == "claude"


def test_handle_create_dedup_hit_does_not_demote_claude_owner():
    """반대 순서(클로드→일반) — 이미 확정된 owner='claude' 를 재클릭이
    지우지 않는다(비어 있지 않은 쪽으로만 승격)."""
    issues.handle_create({"title": ["연타위임역순"], "to_claude": ["1"],
                          "back": ["/"]})
    issues.handle_create({"title": ["연타위임역순"], "back": ["/"]})
    conn = tracker.connect()
    rows = tracker.list_issues(conn)
    conn.close()
    assert len(rows) == 1
    assert rows[0]["owner"] == "claude"


# ------------------------------------------------------------- 14. 뱃지/알약

def test_issue_rows_claude_badge_and_hint_pill():
    conn = tracker.connect()
    claude_id = _mk(conn, "클로드확정", owner="claude")
    hint_id = _mk(conn, "제안뿐")
    assert tracker.set_owner_hint(conn, hint_id, "claude") is None
    rows = [tracker.get(conn, claude_id), tracker.get(conn, hint_id)]
    conn.close()
    html = issues.issue_rows(rows, "tok", "/issues")
    claude_row = html[html.index(f"#{claude_id} "):html.index(f"#{hint_id} ")]
    assert "send" in claude_row
    hint_row = html[html.index(f"#{hint_id} "):]
    # 알약이 **무엇을** 제안했는지까지 말한다(이슈 #710에서 넓혔다) —
    # 「안 함」 제안이 생기면서 "제안" 한 단어로는 claude 제안과 drop
    # 제안을 못 가르게 됐다. 이 줄이 재던 것(제안만 있는 행에 알약이 뜬다)은
    # 그대로다. **톤은 warn 이 아니라 idle 이다**(이슈 #712 태스크 C 진단 4)
    # — 제안은 기계의 추측이고 「N일 멈춤」은 시간 사실이라, 둘이 같은 warn
    # 으로 서면 사람이 추측을 사실로 읽는다. 색이 갈려야 그 둘이 갈린다.
    assert '<span class="pill idle">제안 클로드</span>' in hint_row
    assert '<span class="pill warn">제안 클로드</span>' not in hint_row
    assert "send" not in hint_row.split("row-detail")[1].split("</div>")[0]


# ------------------------------------------------------------ 15. 제안 카드

def test_propose_card_renders_only_when_hint_and_no_owner():
    conn = tracker.connect()
    iid = _mk(conn, "제안대상")
    assert tracker.set_owner_hint(conn, iid, "claude") is None
    conn.close()
    code, html = issues.render_issue_detail("tok", iid)
    assert code == 200
    assert "Claude 제안" in html
    assert f'action="/issues/{iid}/owner"' in html
    assert 'value="claude"' in html
    assert '>위임 확정</button>' in html
    assert '>직접 처리</button>' in html

    # 세션 카드 위 — 제안 카드가 세션 카드보다 앞선다.
    assert html.index("Claude 제안") < html.index("세션</span>")

    conn = tracker.connect()
    tracker.update(conn, iid, owner="claude")
    conn.close()
    code2, html2 = issues.render_issue_detail("tok", iid)
    assert code2 == 200
    assert "Claude 제안" not in html2


# ------------------------------------------------------- 16. today 위임 큐 카드
# 홈 위임 큐 카드(`test_delegation_card_*`·`test_today_page_includes_delegation_card`)는 google 플러그인
# `tests/test_issue200_google.py` 로 옮겼다(판 G).


# ------------------------------------- 16b. 진행중·보류 블랙홀 수리(접면 리뷰 Critical)

def test_claude_active_count_counts_doing_and_hold_only():
    conn = tracker.connect()
    try:
        tracker.create(conn, "진행중", owner="claude", state="doing", size="M")
        tracker.create(conn, "보류", owner="claude", state="hold", size="M")
        tracker.create(conn, "오픈", owner="claude", state="open", size="M")
        tracker.create(conn, "완료", owner="claude", state="done", size="M")
        tracker.create(conn, "직접진행중", owner="me", state="doing", size="M")
        assert tracker.claude_active_count(conn) == 2
    finally:
        conn.close()


# ═══════════════════════════════ Task 5 ══════════════════════════════════
# 분류 제안 생성기 — CLI·raw 분기·프롬프트·발사.

import importlib.machinery  # noqa: E402
import importlib.util  # noqa: E402
import urllib.error  # noqa: E402
import urllib.parse  # noqa: E402
import urllib.request  # noqa: E402

import dispatch  # noqa: E402

CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "bin", "issue-owner-hint")


def _cli_module():
    spec = importlib.util.spec_from_loader(
        "issue_owner_hint_cli",
        importlib.machinery.SourceFileLoader("issue_owner_hint_cli", CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------- 17. CLI 인자 검증

def test_cli_parse_args_rejects_non_numeric_issue():
    mod = _cli_module()
    assert mod.parse_args(["x", "이유"]) is None


def test_cli_parse_args_rejects_wrong_arity():
    mod = _cli_module()
    assert mod.parse_args(["7"]) is None
    assert mod.parse_args(["7", "이유", "여분"]) is None
    assert mod.parse_args([]) is None


def test_cli_parse_args_accepts_valid():
    mod = _cli_module()
    assert mod.parse_args(["7", "이유 한 줄"]) == (7, "이유 한 줄")


# --------------------------------------------------- 18. is_owner_hint_call

def test_is_owner_hint_call_positive_and_negative():
    import console
    assert console.is_owner_hint_call("/issues/7/owner-hint") is True
    assert console.is_owner_hint_call("/issues/7/owner") is False
    assert console.is_owner_hint_call("/issues/7/close") is False
    assert console.is_owner_hint_call("/issues/owner-hint") is False


# ------------------------------------------------------ 19. 소스 스캔 wiring

def _console_src():
    return open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "console.py"), encoding="utf-8").read()


def test_owner_hint_raw_branch_before_form_parsing():
    """merge-request 계약대로 폼 파싱(`urllib.parse.parse_qs(raw)`) 전에
    갈라져야 한다 — 아니면 아래 catch-all(else)로 새서 title/body 가 빈
    값으로 덮어써진다. 이제 라우트 표(이슈 #737)의 행이라, 행이 그 핸들러를
    가리키는지와 표 조회가 폼 파싱보다 앞인지 둘을 잰다."""
    import console
    route = console.POST_ROUTES.resolve("POST", "/issues/7/owner-hint")
    assert route is not None and route.handler == "_post_owner_hint"
    assert route.body == "none"
    body = _console_src().split("def _do_post", 1)[1]
    i_raw = body.index('POST_ROUTES.resolve("POST", u.path)')
    i_form = body.index('form = urllib.parse.parse_qs(raw)')
    assert i_raw < i_form


def test_owner_hint_raw_branch_checks_token_before_dispatch():
    """무토큰 실행을 막는 순서가 코드로 보장돼야 한다. 헤더 토큰은 라우트
    표(이슈 #737)가 핸들러 앞에서 한 자리로 잰다 — 행이 header 인지, 그리고
    표가 검사 뒤에만 핸들러를 부르는지(test_console
    `test_route_post_header_auth_runs_before_handler` 와 같은 순서)를 본다."""
    import console
    route = console.POST_ROUTES.resolve("POST", "/issues/7/owner-hint")
    assert route.auth == "header" and route.resp == "plain"
    handler = inspect.getsource(getattr(console.Handler, route.handler))
    assert "issues.handle_owner_hint_api" in handler
    runner = inspect.getsource(console.Handler._run_post_route)
    assert (runner.index("header_ok")
            < runner.index("self._route_fn(route)(u, length)"))


def test_owner_hint_call_in_413_plain_list():
    # 이슈 #737 — 413 형식은 이제 술어 나열이 아니라 라우트 표의 resp 한 칸
    # (post_resp_kind)이 고른다. 413 분기가 그 칸을 실제로 쓰는지는
    # test_route_error_shape 가 진짜 소켓으로 잰다(owner-hint 행 포함).
    import console
    assert console.post_resp_kind("/issues/7/owner-hint") == "plain"
    assert console.post_resp_kind("/issues/7/owner-hint/") == "plain"


# --------------------------------------------------------- 20. live raw 분기

def _raw_post(base, path, token=None):
    headers = {"X-Watchdog-Token": token} if token is not None else {}
    req = urllib.request.Request(base + path, data=b"", method="POST",
                                 headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def test_owner_hint_live_no_token_is_403(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = tracker.connect()
    iid = _mk(conn, "제안 대상")
    conn.close()
    with LiveConsole() as c:
        st, body = _raw_post(c.base, f"/issues/{iid}/owner-hint?why=x")
    assert st == 403
    assert "토큰 불일치" in body
    conn = tracker.connect()
    assert tracker.get(conn, iid)["owner_hint"] == ""
    conn.close()


def test_owner_hint_live_success_logs_and_leaves_owner_empty(monkeypatch):
    """성공은 hinted #id 평문 + 결정 로그 [위임 제안] 1행 — owner 는 여전히
    '' 다(즉시 큐 진입 금지, 설계 원칙 "제안은 발사를 일으키지 않는다")."""
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = tracker.connect()
    iid = _mk(conn, "제안 대상")
    conn.close()
    why = urllib.parse.quote("사람이 쓰기 귀찮은 반복 작업")
    with LiveConsole() as c:
        st, body = _raw_post(c.base, f"/issues/{iid}/owner-hint?why={why}",
                             token="tok")
    assert st == 200
    assert body.strip() == f"hinted #{iid}"
    conn = tracker.connect()
    row = tracker.get(conn, iid)
    logs = tracker.logs(conn, iid)
    conn.close()
    assert row["owner"] == ""
    assert row["owner_hint"] == "claude"
    hint_logs = [e for e in logs if e["text"].startswith("[위임 제안]")]
    assert len(hint_logs) == 1
    assert "사람이 쓰기 귀찮은 반복 작업" in hint_logs[0]["text"]


def test_owner_hint_live_done_issue_400(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = tracker.connect()
    iid = _mk(conn, "완료 이슈", state="done")
    conn.close()
    with LiveConsole() as c:
        st, body = _raw_post(c.base, f"/issues/{iid}/owner-hint?why=x",
                             token="tok")
    assert st == 400
    conn = tracker.connect()
    assert tracker.get(conn, iid)["owner_hint"] == ""
    conn.close()


# -------------------------------------------------- 21. owner_propose_prompt

def test_owner_propose_prompt_includes_ids_and_cli_path():
    conn = tracker.connect()
    a = _mk(conn, "미정 A", kind="urgent", tags="t1", size="S",
           body="본문 A")
    b = _mk(conn, "미정 B")
    rows = tracker.list_issues(conn, state="open", owner="none")
    conn.close()
    assert {r["id"] for r in rows} == {a, b}
    import prompt_pieces   # 세션이 받는 꼴 — 기계 자리표시는 실행기가 채운다(이슈 #1153)
    p = prompt_pieces.fill_machine(issues.owner_propose_prompt(rows))
    assert f"#{a} " in p and f"#{b} " in p
    assert "미정 A" in p and "미정 B" in p
    assert "본문 A" in p
    assert f"{config.CLI_BIN}/issue-owner-hint <id>" in p
    # 알림 줄은 조각 경유(결정 947.23) — 켠 조각이 무엇이든 그 줄이다
    assert prompt_pieces.fill_machine(prompt_pieces.notify_cmd("위임 제안 N건", alert=True)) in p


def test_owner_propose_prompt_caps_at_30_rows():
    conn = tracker.connect()
    ids = [_mk(conn, f"미정 {i}") for i in range(35)]
    rows = tracker.list_issues(conn, state="open", owner="none")
    conn.close()
    assert len(rows) == 35
    p = issues.owner_propose_prompt(rows)
    shown = [i for i in ids if f"#{i} " in p]
    assert len(shown) == issues.OWNER_PROPOSE_ROW_LIMIT
    assert "그 외 5건" in p


def test_owner_propose_prompt_truncates_body_at_300_chars():
    conn = tracker.connect()
    long_body = "가" * 500
    iid = _mk(conn, "긴 본문", body=long_body)
    rows = tracker.list_issues(conn, state="open", owner="none")
    conn.close()
    p = issues.owner_propose_prompt(rows)
    assert ("가" * 300) in p
    assert ("가" * 301) not in p
    assert f"#{iid} " in p


# -------------------------------------------------- 22. 발사 가드

def _patch_run_claude(monkeypatch, calls, rc=0):
    def fake(prompt, seq, cwd="~", model=None, once=False, **kw):
        calls.append({"prompt": prompt, "seq": seq, "cwd": cwd,
                      "model": model, "once": once})
        return ("name", rc, "out")
    monkeypatch.setattr(dispatch, "run_claude", fake)


def test_launch_owner_propose_fires_and_sets_guard(monkeypatch):
    calls = []
    _patch_run_claude(monkeypatch, calls)
    conn = tracker.connect()
    _mk(conn, "미정 이슈")
    rows = tracker.list_issues(conn, state="open", owner="none")
    assert issues._launch_owner_propose(conn, rows) is None
    assert len(calls) == 1
    assert calls[0]["once"] is True and calls[0]["model"] == "opus"
    assert tracker.setting_get(conn, "owner_propose_at", "") != ""
    conn.close()


def test_launch_owner_propose_guard_blocks_repeat_within_10min(monkeypatch):
    calls = []
    _patch_run_claude(monkeypatch, calls)
    conn = tracker.connect()
    _mk(conn, "미정 이슈")
    rows = tracker.list_issues(conn, state="open", owner="none")
    assert issues._launch_owner_propose(conn, rows) is None
    err = issues._launch_owner_propose(conn, rows)
    assert err and "이미" in err
    assert len(calls) == 1          # 두 번째 호출은 dispatch 를 안 탔다
    conn.close()


def test_launch_owner_propose_failure_leaves_guard_unset(monkeypatch):
    """실패는 사유로 돌아오고 가드가 안 남는다 — 남으면 실패한 발사를
    '진행 중'으로 오인해 10분간 재시도를 막는다(재해석과 같은 관용)."""
    calls = []
    _patch_run_claude(monkeypatch, calls, rc=1)
    conn = tracker.connect()
    _mk(conn, "미정 이슈")
    rows = tracker.list_issues(conn, state="open", owner="none")
    err = issues._launch_owner_propose(conn, rows)
    assert err and "발사하지 못했다" in err
    assert tracker.setting_get(conn, "owner_propose_at", "") == ""
    conn.close()


# ---------------------------------------------- 23. handle_owner_propose_launch

def test_handle_owner_propose_launch_alerts_when_zero_rows():
    code, body, loc = issues.handle_owner_propose_launch({})
    assert code == 200 and loc == ""
    assert "제안할 이슈가 없다" in body


def test_handle_owner_propose_launch_success_redirects(monkeypatch):
    calls = []
    _patch_run_claude(monkeypatch, calls)
    conn = tracker.connect()
    _mk(conn, "미정 이슈")
    conn.close()
    code, body, loc = issues.handle_owner_propose_launch({})
    assert loc == "/issues?owner=none"
    assert len(calls) == 1


# -------------------------------------------------------- 24. 발사 UI 카드

def test_owner_propose_launch_card_only_on_owner_none_screen():
    conn = tracker.connect()
    _mk(conn, "미정 이슈")
    conn.close()
    html_none = issues.render_issues_page("tok", owner="none")
    assert 'action="/issues/owner-propose-launch"' in html_none
    assert "클로드 위임 제안 받기" in html_none

    html_claude = issues.render_issues_page("tok", owner="claude")
    assert 'action="/issues/owner-propose-launch"' not in html_claude

    html_default = issues.render_issues_page("tok")
    assert 'action="/issues/owner-propose-launch"' not in html_default
